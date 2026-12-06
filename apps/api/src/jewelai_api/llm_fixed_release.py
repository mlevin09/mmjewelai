"""Protected preprod release operation; intentionally unavailable over the Studio API."""

import base64
import hashlib
import hmac
import json
import os
import re
import sys
from pathlib import Path
from typing import Literal
from uuid import UUID

from jewelai_persistence.database import create_database_engine, create_session_factory
from jewelai_persistence.llm_control import LlmControlStore
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import make_url

from .conversation_profiles import _unique_object
from .llm_fixed import STARTUP_HASH, FixedProfile
from .settings import _platform_operator_ids

RECEIPT_PIN = Path("/etc/jewelai/fixed-release/receipt/sha256")
OPERATORS_PIN = Path("/etc/jewelai/fixed-release/operators/sha256")
DATABASE_SOCKET = "/cloudsql/mmjewellai-preprod:europe-west1:jewelai-preprod-postgres"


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
    retired_registry_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    retired_profile: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")


def read_pin(path):
    try:
        with path.open("rb") as handle:
            pin = handle.read(66)
    except OSError:
        raise ValueError("Protected fixed release pin is unavailable") from None
    if not re.fullmatch(rb"[a-f0-9]{64}\n?", pin):
        raise ValueError("Invalid protected fixed release pin")
    return pin.rstrip(b"\n")


def load_receipt(payload):
    if len(payload) > 16384 or not hmac.compare_digest(
        hashlib.sha256(payload).hexdigest().encode("ascii"), read_pin(RECEIPT_PIN)
    ):
        raise ValueError("The protected release must authorize the exact receipt")
    operators = _platform_operator_ids()
    actor_list = json.dumps([str(id_) for id_ in operators], separators=(",", ":")).encode("ascii")
    if len(operators) != 1 or not hmac.compare_digest(
        hashlib.sha256(actor_list).hexdigest().encode("ascii"), read_pin(OPERATORS_PIN)
    ):
        raise ValueError("The platform operator does not match the independently protected pin")
    receipt = ReleaseReceipt.model_validate_json(
        json.dumps(json.loads(payload, object_pairs_hook=_unique_object))
    )
    if receipt.operator != operators[0]:
        raise ValueError("Existing authenticated platform release actor required")
    return receipt


def canonical_database_url(raw):
    url = make_url(raw)
    if (
        url.drivername != "postgresql+psycopg"
        or url.username != "jewelai_app"
        or url.host is not None
        or url.port is not None
        or url.database != "jewelai"
        or url.query != {"host": DATABASE_SOCKET}
    ):
        raise ValueError("Canonical preprod Cloud SQL socket required")
    return raw


def execute(store, fixed, receipt, *, receipt_sha256=None, recover=False):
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
    retired = receipt.retired_profile
    if retired is not None or receipt.retired_registry_sha256 is not None:
        if (
            not activate
            or receipt.phase != "fence"
            or retired is None
            or receipt.retired_registry_sha256 in (None, STARTUP_HASH, target)
            or receipt.prior_route_isolated is not True
            or receipt.physical_quiescence_verified is not True
            or receipt.pending_receipts_reviewed is not True
            or receipt_sha256 is None
        ):
            raise ValueError("Reviewed retired registry, exact source and drain evidence required")
        source = receipt.retired_registry_sha256
    if recover:
        if receipt.phase != "fence" or receipt_sha256 is None:
            raise ValueError("Original protected fence receipt required")
        revision, fence = store.recover_fixed_handoff(
            revision=receipt.revision,
            target_hash=target,
            target_profile=profile,
            operator=receipt.operator,
            transition_id=receipt.transition,
            credential_version=fixed.credential_version,
            receipt_sha256=receipt_sha256,
            retired_profile=retired,
        )
        return {"revision": str(revision), "fence": fence}
    if receipt.phase == "fence":
        revision, fence = store.begin_fixed_handoff(
            revision=receipt.revision,
            source_hash=source,
            target_hash=target,
            target_profile=profile,
            operator=receipt.operator,
            transition_id=receipt.transition,
            credential_version=fixed.credential_version if activate else None,
            receipt_sha256=receipt_sha256,
            retired_profile=retired,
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
        sys.argv[1:] not in (["fixed-handoff"], ["recover-fixed-fence"])
        or os.environ.get("JEWELAI_ENVIRONMENT") != "preprod"
        or os.environ.get("LLM_CONTROL_ENABLED") != "true"
    ):
        raise SystemExit("Expected the protected preprod release receipt")
    engine = None
    try:
        encoded = os.environ["LLM_FIXED_RELEASE_RECEIPT_B64"]
        if len(encoded) > 21848:
            raise ValueError("Fixed Qwen release receipt exceeds the bound")
        payload = base64.b64decode(encoded, validate=True)
        receipt = load_receipt(payload)
        fixed = FixedProfile.load(
            os.environ["ST01_CONVERSATION_PROFILES_JSON"],
            os.environ["LLM_FIXED_PROFILE_JSON"],
            environment="preprod",
            runtime=False,
        )
        database_url = canonical_database_url(os.environ["DATABASE_URL"])
        engine = create_database_engine(database_url)
        store = LlmControlStore(create_session_factory(engine), "preprod")
        acknowledgement = execute(
            store,
            fixed,
            receipt,
            receipt_sha256=hashlib.sha256(payload).hexdigest(),
            recover=sys.argv[1:] == ["recover-fixed-fence"],
        )
        print(json.dumps(acknowledgement))
    except Exception as error:
        # Database or validation exceptions can include credentials or protected receipt data.
        raise SystemExit(f"Fixed Qwen release rejected ({type(error).__name__})") from None
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
