"""Read-only qualification of explicitly selected Knowledge Library releases."""

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import StringConstraints, model_validator

from .knowledge_record_activation import (
    ProductionValidationStatus,
    Sha256,
)
from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

KNOWLEDGE_RELEASE_QUALIFICATION_VERSION = "1.0.0"

PackageId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]+$")]
SourceCommit = Annotated[
    str,
    StringConstraints(min_length=7, max_length=64, pattern=r"^[0-9a-f]+$"),
]


class KnowledgeReleaseQualificationStatus(StrEnum):
    QUALIFIED = "QUALIFIED"
    BLOCKED = "BLOCKED"
    NOT_EVALUATED = "NOT_EVALUATED"


class KnowledgeReleaseCandidateKind(StrEnum):
    PRODUCTION_INTENDED = "PRODUCTION_INTENDED"
    SYNTHETIC = "SYNTHETIC"


class KnowledgeReleaseQualificationBlockerCode(StrEnum):
    CANDIDATE_NOT_SUPPLIED = "candidate_not_supplied"
    CANDIDATE_INVALID = "candidate_invalid"
    ACTIVE_ENVELOPE_MISSING = "active_envelope_missing"
    ACTIVE_ENVELOPE_INVALID = "active_envelope_invalid"
    VALIDATION_REPORT_MISSING = "validation_report_missing"
    VALIDATION_REPORT_INVALID = "validation_report_invalid"
    VALIDATION_GATE_BLOCKED = "validation_gate_blocked"
    RUNTIME_VERIFICATION_FAILED = "runtime_verification_failed"


class KnowledgeReleaseCandidateSelection(ImmutableModel):
    package_id: PackageId
    artifact_version: Version
    kind: KnowledgeReleaseCandidateKind = KnowledgeReleaseCandidateKind.PRODUCTION_INTENDED


class KnowledgeReleaseQualificationBlocker(ImmutableModel):
    code: KnowledgeReleaseQualificationBlockerCode
    detail: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class KnowledgeReleaseQualification(ImmutableModel):
    qualification_contract_version: Literal["1.0.0"] = KNOWLEDGE_RELEASE_QUALIFICATION_VERSION
    status: KnowledgeReleaseQualificationStatus
    candidate_kind: KnowledgeReleaseCandidateKind | None = None
    package_id: str | None = None
    artifact_version: str | None = None
    runtime_sha256: Sha256 | None = None
    validation_report_sha256: Sha256 | None = None
    validation_gate_status: ProductionValidationStatus | None = None
    runtime_loader_compatible: bool = False
    source_commit: SourceCommit | None = None
    blockers: tuple[KnowledgeReleaseQualificationBlocker, ...] = ()
    qualification_sha256: Sha256

    @model_validator(mode="after")
    def validate_result(self):
        payload = self.model_dump(mode="json", exclude={"qualification_sha256"})
        if self.qualification_sha256 != _hash(payload):
            raise ValueError("knowledge release qualification hash mismatch")
        if self.status == KnowledgeReleaseQualificationStatus.QUALIFIED:
            if self.blockers:
                raise ValueError("qualified release cannot contain blockers")
            if not self.runtime_loader_compatible:
                raise ValueError("qualified release must be runtime-load compatible")
            if self.validation_gate_status != ProductionValidationStatus.ELIGIBLE:
                raise ValueError("qualified release must have eligible validation evidence")
            if not all(
                (
                    self.candidate_kind,
                    self.package_id,
                    self.artifact_version,
                    self.runtime_sha256,
                    self.validation_report_sha256,
                )
            ):
                raise ValueError("qualified release identity must be complete")
        elif not self.blockers:
            raise ValueError("non-qualified release must explain why it did not qualify")
        return self

    def canonical_json(self) -> str:
        return _canonical_json(self.model_dump(mode="json"))


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


qualify_knowledge_release = retired_knowledge
qualify_knowledge_release_v1_1 = retired_knowledge
