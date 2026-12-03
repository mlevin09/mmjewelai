"""Frozen historical record types only; no Knowledge1 loading or execution."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .knowledge_record_activation import (
    REQUIRED_PRODUCTION_VALIDATION_CHECKS,
    ProductionValidationCheck,
    ProductionValidationStatus,
    ValidationOutcome,
)
from .knowledge_record_contracts_v1_1 import (
    KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1,
    KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1,
    CompiledKnowledgeLibraryV1_1,
)
from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ProductionValidationReportV1_1(ImmutableModel):
    contract_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1
    schema_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1
    package_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]+$")]
    artifact_version: Version
    runtime_sha256: Sha256
    checks: Annotated[tuple[ProductionValidationCheck, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_checks(self):
        check_ids = [check.name for check in self.checks]
        if len(set(check_ids)) != len(check_ids):
            raise ValueError("production validation check IDs must be unique")
        return self

    @property
    def status(self) -> ProductionValidationStatus:
        required = set(REQUIRED_PRODUCTION_VALIDATION_CHECKS)
        present = {check.name.value for check in self.checks}
        if not required.issubset(present):
            return ProductionValidationStatus.INCOMPLETE
        if any(check.outcome != ValidationOutcome.PASS for check in self.checks):
            return ProductionValidationStatus.BLOCKED
        return ProductionValidationStatus.ELIGIBLE

    def canonical_json(self) -> str:
        payload = self.model_dump(mode="json")
        payload["checks"] = sorted(payload["checks"], key=lambda check: check["name"])
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class ActiveKnowledgeRuntimeV1_1(ImmutableModel):
    contract_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1
    schema_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1
    package_id: str
    artifact_version: Version
    runtime_sha256: Sha256
    validation_report_sha256: Sha256
    lifecycle_status: Literal["ACTIVE"] = "ACTIVE"
    active_for_production: Literal[True] = True
    compiled_runtime: CompiledKnowledgeLibraryV1_1

    @model_validator(mode="after")
    def validate_runtime_identity(self):
        runtime = self.compiled_runtime
        if (
            self.package_id != runtime.package_id
            or self.artifact_version != runtime.artifact_version
            or self.runtime_sha256 != runtime.sha256
        ):
            raise ValueError("ACTIVE release identity must match its compiled runtime")
        if runtime.active_for_production is not False:
            raise ValueError("compiler-owned runtime must remain non-ACTIVE")
        return self


validate_for_production_v1_1 = retired_knowledge
promote_knowledge_runtime_v1_1 = retired_knowledge
