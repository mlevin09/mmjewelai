"""Frozen historical record types only; no Knowledge1 loading or execution."""

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .knowledge_record_contracts import (
    KNOWLEDGE_LIBRARY_CONTRACT_VERSION,
    KNOWLEDGE_LIBRARY_SCHEMA_VERSION,
    CompiledKnowledgeLibrary,
)
from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class KnowledgeActivationError(ValueError):
    """Raised when a compiled Knowledge Library runtime is not eligible for ACTIVE promotion."""


class ProductionValidationStatus(StrEnum):
    INCOMPLETE = "INCOMPLETE"
    BLOCKED = "BLOCKED"
    ELIGIBLE = "ELIGIBLE"


class ValidationOutcome(StrEnum):
    PASS = "PASS"
    EXPECTED_GAP = "EXPECTED_GAP"
    FAIL = "FAIL"


class ProductionValidationCheckId(StrEnum):
    COMPILER_CONTRACT = "compiler_contract"
    PROVENANCE_INTEGRITY = "provenance_integrity"
    LANGUAGE_MATCHER = "language_matcher"
    RUNTIME_POLICY = "runtime_policy"
    PROMPT_ENRICHMENT = "prompt_enrichment_integration"
    BEHAVIORAL_REGRESSION = "behavioral_regression"


REQUIRED_PRODUCTION_VALIDATION_CHECKS = tuple(check.value for check in ProductionValidationCheckId)
_REQUIRED_PRODUCTION_CHECKS = frozenset(ProductionValidationCheckId)


class ProductionValidationCheck(ImmutableModel):
    name: ProductionValidationCheckId
    outcome: ValidationOutcome
    evidence_ref: Annotated[str, StringConstraints(min_length=1)]
    details: str | None = None


class ProductionValidationReport(ImmutableModel):
    contract_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION
    schema_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION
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
        present = {check.name for check in self.checks}
        if not _REQUIRED_PRODUCTION_CHECKS.issubset(present):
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


class ActiveKnowledgeRuntime(ImmutableModel):
    """Immutable activation envelope; the compiler-owned runtime remains COMPILED."""

    contract_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION
    schema_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION
    package_id: str
    artifact_version: Version
    runtime_sha256: Sha256
    validation_report_sha256: Sha256
    lifecycle_status: Literal["ACTIVE"] = "ACTIVE"
    active_for_production: Literal[True] = True
    compiled_runtime: CompiledKnowledgeLibrary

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


validate_for_production = retired_knowledge
promote_knowledge_runtime = retired_knowledge
