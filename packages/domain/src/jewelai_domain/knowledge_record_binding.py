"""Exact Knowledge version dispatch and immutable verified release identity.

No session, database, provider or activation authority lives here.
"""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import StringConstraints, model_validator

from .knowledge_record_activation import ActiveKnowledgeRuntime, ProductionValidationReport
from .knowledge_record_activation_v1_1 import (
    ActiveKnowledgeRuntimeV1_1,
    ProductionValidationReportV1_1,
)
from .knowledge_record_contracts import CompiledKnowledgeLibrary
from .knowledge_record_contracts_v1_1 import CompiledKnowledgeLibraryV1_1
from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

KnowledgeContractVersion = Literal["1.0.0", "1.1.0"]
AnyCompiledKnowledge = CompiledKnowledgeLibrary | CompiledKnowledgeLibraryV1_1
AnyActiveKnowledge = ActiveKnowledgeRuntime | ActiveKnowledgeRuntimeV1_1
AnyKnowledgeStore = object
AnyValidationReport = ProductionValidationReport | ProductionValidationReportV1_1


def knowledge_contract_version(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if not isinstance(value, dict):
        raise ValueError("Knowledge release must be a typed object or mapping")
    payload = value
    version = payload.get("contract_version")
    if version not in ("1.0.0", "1.1.0") or payload.get("schema_version") != version:
        raise ValueError("Knowledge contract/schema identity is missing or unsupported")
    return version


def validate_compiled_knowledge(value: object) -> AnyCompiledKnowledge:
    version = knowledge_contract_version(value)
    model = CompiledKnowledgeLibrary if version == "1.0.0" else CompiledKnowledgeLibraryV1_1
    return model.model_validate(value)


def digest(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


class KnowledgeReleaseBinding(ImmutableModel):
    binding_version: Literal["1.0.0"]
    knowledge_contract_version: KnowledgeContractVersion
    knowledge_schema_version: KnowledgeContractVersion
    package_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]+$")]
    artifact_version: Version
    runtime_sha256: str
    validation_report_sha256: str
    active_envelope_sha256: str
    source_sha256: str
    manifest_sha256: str
    content_hash: str

    @model_validator(mode="after")
    def validate_identity(self):
        if self.knowledge_contract_version != self.knowledge_schema_version:
            raise ValueError("Knowledge binding version mismatch")
        if any(
            len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
            for value in (
                self.runtime_sha256,
                self.validation_report_sha256,
                self.active_envelope_sha256,
                self.source_sha256,
                self.manifest_sha256,
                self.content_hash,
            )
        ):
            raise ValueError("Invalid Knowledge binding hash")
        if self.content_hash != digest(self.model_dump(mode="json", exclude={"content_hash"})):
            raise ValueError("Knowledge binding content hash mismatch")
        return self

    @property
    def release_identity(self):
        return (
            self.package_id,
            self.artifact_version,
            self.runtime_sha256,
            self.validation_report_sha256,
        )


knowledge_store = retired_knowledge
knowledge_store_version = retired_knowledge
bind_verified_release = retired_knowledge
validate_active_knowledge = retired_knowledge
