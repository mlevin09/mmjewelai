"""Protected preprod release operation; intentionally unavailable over the Studio API."""

import base64
import hashlib
import json
import os
import sys
from typing import Literal
from uuid import UUID

from jewelai_persistence.database import create_database_engine, create_session_factory
from jewelai_persistence.llm_control import LlmControlStore
from pydantic import BaseModel, ConfigDict, Field

from .conversation_profiles import _unique_object
from .llm_fixed import STARTUP_HASH, FixedProfile
from .settings import _platform_operator_ids


class ReleaseReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["activate", "rollback"]
    phase: Literal["fence", "finish"]
    operator: UUID
    revision: UUID
    transition: UUID
    binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    host_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_fence: int | None = Field(default=None, ge=1, strict=True)
    physical_quiescence_verified: Literal[True] | None = None
    prior_route_isolated: Literal[True] | None = None
    retired_credential_verified: Literal[True] | None = None
    endpoint_policy_verified: Literal[True] | None = None
    workload_transport_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    pending_receipts_reviewed: Literal[True] | None = None


def load_receipt(payload):
    expected = os.environ.get("LLM_FIXED_RELEASE_AUTHORIZATION_SHA256", "")
    if len(payload) > 16384 or hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("The protected release must authorize the exact receipt")
    receipt = ReleaseReceipt.model_validate_json(
        json.dumps(json.loads(payload, object_pairs_hook=_unique_object))
    )
    if receipt.operator not in _platform_operator_ids():
        raise ValueError("Existing authenticated platform release actor required")
    return receipt


def execute(store, fixed, receipt):
    if (
        receipt.binding_sha256 != fixed.binding_hash
        or receipt.host_sha256 != fixed.host_sha256
        or store.environment != "preprod"
    ):
        raise ValueError("Fixed Qwen release binding does not match")
    activate = receipt.operation == "activate"
    source, target = (
        (STARTUP_HASH, fixed.binding_hash) if activate else (fixed.binding_hash, STARTUP_HASH)
    )
    profile = fixed.config.profile_id if activate else None
    if receipt.phase == "fence":
        revision, fence = store.begin_fixed_handoff(
            revision=receipt.revision,
            source_hash=source,
            target_hash=target,
            target_profile=profile,
            operator=receipt.operator,
            transition_id=receipt.transition,
            credential_version=fixed.credential_version if activate else None,
        )
        return {"revision": str(revision), "fence": fence}
    if (
        receipt.expected_fence is None
        or receipt.physical_quiescence_verified is not True
        or receipt.prior_route_isolated is not True
        or receipt.pending_receipts_reviewed is not True
        or (
            activate
            and (
                receipt.endpoint_policy_verified is not True
                or receipt.workload_transport_sha256 != fixed.binding_hash
            )
        )
        or (not activate and receipt.retired_credential_verified is not True)
    ):
        raise ValueError("Independent transport, drain and pending receipt evidence required")
    revision = store.finish_fixed_handoff(
        revision=receipt.revision,
        fence=receipt.expected_fence,
        transition_id=receipt.transition,
        target_hash=target,
        target_profile=profile,
        operator=receipt.operator,
        quiesced=True,
    )
    return {"revision": str(revision), "fence": receipt.expected_fence}


def main():
    if sys.argv[1:] == ["migrate"]:
        os.execvp(
            "alembic", ["alembic", "-c", "packages/persistence/alembic.ini", "upgrade", "head"]
        )
    if (
        sys.argv[1:] != ["fixed-handoff"]
        or os.environ.get("JEWELAI_ENVIRONMENT") != "preprod"
        or os.environ.get("LLM_CONTROL_ENABLED") != "true"
    ):
        raise SystemExit("Expected the protected preprod release receipt")
    engine = None
    try:
        encoded = os.environ["LLM_FIXED_RELEASE_RECEIPT_B64"]
        if len(encoded) > 21848:
            raise ValueError("Fixed Qwen release receipt exceeds the bound")
        receipt = load_receipt(base64.b64decode(encoded, validate=True))
        fixed = FixedProfile.load(
            os.environ["ST01_CONVERSATION_PROFILES_JSON"],
            os.environ["LLM_FIXED_PROFILE_JSON"],
            environment="preprod",
            runtime=False,
        )
        database_url = os.environ["DATABASE_URL"]
        if not database_url.startswith("postgresql+psycopg://"):
            raise ValueError("Canonical PostgreSQL required")
        engine = create_database_engine(database_url)
        store = LlmControlStore(create_session_factory(engine), "preprod")
        print(json.dumps(execute(store, fixed, receipt)))
    except Exception as error:
        # Database or validation exceptions can include credentials or protected receipt data.
        raise SystemExit(f"Fixed Qwen release rejected ({type(error).__name__})") from None
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
