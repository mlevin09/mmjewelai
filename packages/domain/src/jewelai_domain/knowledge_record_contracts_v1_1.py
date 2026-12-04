"""Frozen historical record types only; no Knowledge1 loading or execution."""

import hashlib
import json
import unicodedata
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .knowledge_record_contracts import (
    Claim,
    CompiledClaim,
    CompiledDomainKnowledge,
    CompiledLanguageMapping,
    CompiledSource,
    DomainKnowledge,
    LanguageMapping,
    Lifecycle,
    Source,
)
from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1 = "1.1.0"
KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1 = "1.1.0"

RecordId = Annotated[str, StringConstraints(min_length=1)]
PolicyTargetV1_1 = Annotated[
    str,
    StringConstraints(
        pattern=(
            r"^[a-z][a-z0-9_]*(?:\.(?:[a-z][a-z0-9_]*|"
            r"\{group_id\}|\{component_id\}|\{element_id\}))*$"
        )
    ),
]


class KnowledgeLibraryV1_1ValidationError(ValueError):
    """Raised when a v1.1 bundle cannot safely compile."""


class PolicyV1_1(ImmutableModel):
    policy_id: RecordId
    target: PolicyTargetV1_1
    effect: Annotated[str, StringConstraints(min_length=1)]
    source_kind: Literal["DOMAIN_KNOWLEDGE", "INTERNAL_PRODUCT_DECISION"]
    source_refs: tuple[RecordId, ...] = Field(min_length=1)
    lifecycle_status: Lifecycle

    @model_validator(mode="after")
    def validate_source_refs(self):
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValueError("policy source_refs must be unique")
        return self


class KnowledgeLibraryBundleV1_1(ImmutableModel):
    contract_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1
    package_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]+$")]
    artifact_version: Version | None = None
    sources: tuple[Source, ...]
    claims: tuple[Claim, ...]
    domain_knowledge: tuple[DomainKnowledge, ...]
    language_mappings: tuple[LanguageMapping, ...]
    policies: tuple[PolicyV1_1, ...]


class CompiledPolicyV1_1(ImmutableModel):
    policy_id: RecordId
    target: PolicyTargetV1_1
    effect: str
    source_kind: Literal["DOMAIN_KNOWLEDGE", "INTERNAL_PRODUCT_DECISION"]
    source_refs: tuple[RecordId, ...]
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledKnowledgeLibraryV1_1(ImmutableModel):
    contract_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1
    schema_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1
    package_id: str
    artifact_version: Version
    active_for_production: Literal[False] = False
    sources: tuple[CompiledSource, ...]
    claims: tuple[CompiledClaim, ...]
    domain_knowledge: tuple[CompiledDomainKnowledge, ...]
    language_mappings: tuple[CompiledLanguageMapping, ...]
    policies: tuple[CompiledPolicyV1_1, ...]

    def canonical_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class CompilationManifestV1_1(ImmutableModel):
    contract_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION_V1_1
    schema_version: Literal["1.1.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION_V1_1
    package_id: str
    artifact_version: Version
    active_for_production: Literal[False] = False
    runtime_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    source_count: int
    claim_count: int
    domain_count: int
    language_mapping_count: int
    policy_count: int


def _normalize_surface(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _unique_ids(records, attribute: str, label: str) -> None:
    values = [getattr(record, attribute) for record in records]
    if len(set(values)) != len(values):
        raise KnowledgeLibraryV1_1ValidationError(f"duplicate {label} IDs")


def _record_id_attribute(record) -> str:
    for attribute in ("source_id", "claim_id", "concept_id", "mapping_id", "policy_id"):
        if hasattr(record, attribute):
            return attribute
    raise TypeError(f"unsupported record type: {type(record)!r}")


def _reject_runtime_lifecycle(records, label: str) -> None:
    forbidden = [
        getattr(record, _record_id_attribute(record))
        for record in records
        if record.lifecycle_status in {Lifecycle.COMPILED, Lifecycle.ACTIVE}
    ]
    if forbidden:
        raise KnowledgeLibraryV1_1ValidationError(
            f"{label} input contains runtime lifecycle COMPILED/ACTIVE: {sorted(forbidden)}"
        )


KnowledgeLibraryRegistryV1_1 = retired_knowledge
validate_knowledge_library_v1_1 = retired_knowledge
load_knowledge_library_v1_1 = retired_knowledge
compile_knowledge_library_v1_1 = retired_knowledge
