"""Frozen historical record types only; no Knowledge1 loading or execution."""

import hashlib
import json
import unicodedata
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .models import ImmutableModel, Version
from .retired_knowledge import retired_knowledge

KNOWLEDGE_LIBRARY_CONTRACT_VERSION = "1.0.0"
KNOWLEDGE_LIBRARY_SCHEMA_VERSION = "1.0.0"

ConceptId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]*$")]
RecordId = Annotated[str, StringConstraints(min_length=1)]
PolicyTarget = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*(?:\.(?:[a-z][a-z0-9_]*|\{group_id\}))*$"),
]


class KnowledgeLibraryValidationError(ValueError):
    """Raised when a bundle cannot safely compile under the frozen contract."""


class Lifecycle(StrEnum):
    DRAFT = "DRAFT"
    REVIEWED = "REVIEWED"
    COMPILED = "COMPILED"
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"
    REJECTED = "REJECTED"


class SourceType(StrEnum):
    STANDARD = "STANDARD"
    OFFICIAL_BODY = "OFFICIAL_BODY"
    PROFESSIONAL_EDUCATION = "PROFESSIONAL_EDUCATION"
    TECHNICAL_MANUFACTURER = "TECHNICAL_MANUFACTURER"
    RETAIL_SECONDARY = "RETAIL_SECONDARY"
    INTERNAL_DECISION = "INTERNAL_DECISION"
    STRUCTURAL_SCHEMA = "STRUCTURAL_SCHEMA"


class EvidenceTier(StrEnum):
    PRIMARY = "PRIMARY"
    SECONDARY = "SECONDARY"
    CORROBORATIVE = "CORROBORATIVE"
    INTERNAL = "INTERNAL"
    STRUCTURAL = "STRUCTURAL"


class EvidenceStrength(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    STRUCTURAL = "STRUCTURAL"


class MappingMode(StrEnum):
    DIRECT = "DIRECT"
    CONTEXTUAL = "CONTEXTUAL"
    INPUT_ONLY = "INPUT_ONLY"
    AMBIGUOUS = "AMBIGUOUS"


class MappingQuality(StrEnum):
    EXACT = "EXACT"
    PREFERRED = "PREFERRED"
    CONTEXT_DEPENDENT = "CONTEXT_DEPENDENT"
    APPROXIMATE = "APPROXIMATE"
    NO_DIRECT_EQUIVALENT = "NO_DIRECT_EQUIVALENT"


class Source(ImmutableModel):
    source_id: RecordId
    title: Annotated[str, StringConstraints(min_length=1)]
    source_type: SourceType
    uri: str | None = None
    language: Literal["en", "ru", "mixed", "not_applicable"] | None = None
    jurisdiction: str | None = None
    evidence_tier: EvidenceTier
    lifecycle_status: Lifecycle


class Claim(ImmutableModel):
    claim_id: RecordId
    statement: Annotated[str, StringConstraints(min_length=1)]
    source_id: RecordId
    supporting_source_ids: tuple[RecordId, ...] = ()
    evidence_strength: EvidenceStrength
    scope: str | None = None
    lifecycle_status: Lifecycle

    @model_validator(mode="after")
    def validate_supporting_sources(self):
        if len(set(self.supporting_source_ids)) != len(self.supporting_source_ids):
            raise ValueError("supporting_source_ids must be unique")
        if self.source_id in self.supporting_source_ids:
            raise ValueError("primary source cannot also be a supporting source")
        return self


class Relationship(ImmutableModel):
    type: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
    target_id: ConceptId


class DomainKnowledge(ImmutableModel):
    concept_id: ConceptId
    kind: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
    parent_id: ConceptId | None = None
    relationships: tuple[Relationship, ...] = ()
    claim_ids: tuple[RecordId, ...]
    structural_schema: bool
    lifecycle_status: Lifecycle

    @model_validator(mode="after")
    def validate_evidence_shape(self):
        if len(set(self.claim_ids)) != len(self.claim_ids):
            raise ValueError("claim_ids must be unique")
        if not self.structural_schema and not self.claim_ids:
            raise ValueError("non-structural domain knowledge requires at least one claim")
        return self


class LanguageMapping(ImmutableModel):
    mapping_id: RecordId
    concept_id: ConceptId
    locale: Literal["en", "ru"]
    canonical_term: Annotated[str, StringConstraints(min_length=1)]
    aliases: tuple[Annotated[str, StringConstraints(min_length=1)], ...] = ()
    mapping_mode: MappingMode
    mapping_quality: MappingQuality
    context: str | None = None
    lifecycle_status: Lifecycle

    @model_validator(mode="after")
    def validate_aliases(self):
        normalized = [_normalize_surface(self.canonical_term)]
        normalized.extend(_normalize_surface(alias) for alias in self.aliases)
        if len(set(normalized)) != len(normalized):
            raise ValueError("language mapping surfaces must be unique after normalization")
        return self


class Policy(ImmutableModel):
    policy_id: RecordId
    target: PolicyTarget
    effect: Annotated[str, StringConstraints(min_length=1)]
    source_kind: Literal["DOMAIN_KNOWLEDGE", "INTERNAL_PRODUCT_DECISION"]
    source_refs: tuple[RecordId, ...] = Field(min_length=1)
    lifecycle_status: Lifecycle

    @model_validator(mode="after")
    def validate_source_refs(self):
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValueError("policy source_refs must be unique")
        return self


class KnowledgeLibraryBundle(ImmutableModel):
    contract_version: Literal["1.0.0"]
    package_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]+$")]
    artifact_version: Version | None = None
    sources: tuple[Source, ...]
    claims: tuple[Claim, ...]
    domain_knowledge: tuple[DomainKnowledge, ...]
    language_mappings: tuple[LanguageMapping, ...]
    policies: tuple[Policy, ...]


class CompiledSource(ImmutableModel):
    source_id: RecordId
    title: str
    source_type: SourceType
    evidence_tier: EvidenceTier
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledClaim(ImmutableModel):
    claim_id: RecordId
    statement: str
    source_id: RecordId
    supporting_source_ids: tuple[RecordId, ...]
    evidence_strength: EvidenceStrength
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledDomainKnowledge(ImmutableModel):
    concept_id: ConceptId
    kind: str
    parent_id: ConceptId | None
    relationships: tuple[Relationship, ...]
    claim_ids: tuple[RecordId, ...]
    structural_schema: bool
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledLanguageMapping(ImmutableModel):
    mapping_id: RecordId
    concept_id: ConceptId
    locale: Literal["en", "ru"]
    canonical_term: str
    aliases: tuple[str, ...]
    mapping_mode: MappingMode
    mapping_quality: MappingQuality
    context: str | None
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledPolicy(ImmutableModel):
    policy_id: RecordId
    target: PolicyTarget
    effect: str
    source_kind: Literal["DOMAIN_KNOWLEDGE", "INTERNAL_PRODUCT_DECISION"]
    source_refs: tuple[RecordId, ...]
    lifecycle_status: Literal["COMPILED"] = "COMPILED"


class CompiledKnowledgeLibrary(ImmutableModel):
    contract_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION
    schema_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION
    package_id: str
    artifact_version: Version
    active_for_production: Literal[False] = False
    sources: tuple[CompiledSource, ...]
    claims: tuple[CompiledClaim, ...]
    domain_knowledge: tuple[CompiledDomainKnowledge, ...]
    language_mappings: tuple[CompiledLanguageMapping, ...]
    policies: tuple[CompiledPolicy, ...]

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


class CompilationManifest(ImmutableModel):
    contract_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_CONTRACT_VERSION
    schema_version: Literal["1.0.0"] = KNOWLEDGE_LIBRARY_SCHEMA_VERSION
    package_id: str
    artifact_version: Version
    active_for_production: Literal[False] = False
    runtime_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    source_count: int
    claim_count: int
    domain_count: int
    language_mapping_count: int
    policy_count: int


_SCALAR_POLICY_TARGETS = frozenset(
    {
        "jewelry_type",
        "metal.material",
        "metal.color",
        "metal.purity",
        "metal.finish",
        "center_stone.material",
        "center_stone.shape",
        "center_stone.cut",
        "center_stone.weight",
        "center_stone.dimensions",
        "center_stone.color",
        "center_stone.setting",
        "center_stone.orientation",
        "construction.shank",
        "construction.gallery",
        "construction.basket",
        "construction.clasp",
        "construction.setting_height",
        "construction.shank_width",
        "construction.thickness",
        "style",
    }
)
_COLLECTION_POLICY_TARGETS = frozenset(
    {
        "side_stones.{group_id}.stones.material",
        "side_stones.{group_id}.stones.shape",
        "side_stones.{group_id}.stones.cut",
        "side_stones.{group_id}.stones.weight",
        "side_stones.{group_id}.stones.dimensions",
        "side_stones.{group_id}.stones.color",
        "side_stones.{group_id}.stones.setting",
        "side_stones.{group_id}.stones.orientation",
        "side_stones.{group_id}.quantity",
    }
)
_ALLOWED_POLICY_TARGETS = _SCALAR_POLICY_TARGETS | _COLLECTION_POLICY_TARGETS


def _normalize_surface(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _unique_ids(records, attribute: str, label: str) -> None:
    values = [getattr(record, attribute) for record in records]
    if len(set(values)) != len(values):
        raise KnowledgeLibraryValidationError(f"duplicate {label} IDs")


def _reject_runtime_lifecycle(records, label: str) -> None:
    forbidden = [
        getattr(record, _record_id_attribute(record))
        for record in records
        if record.lifecycle_status in {Lifecycle.COMPILED, Lifecycle.ACTIVE}
    ]
    if forbidden:
        raise KnowledgeLibraryValidationError(
            f"{label} input contains runtime lifecycle COMPILED/ACTIVE: {sorted(forbidden)}"
        )


def _record_id_attribute(record) -> str:
    for attribute in ("source_id", "claim_id", "concept_id", "mapping_id", "policy_id"):
        if hasattr(record, attribute):
            return attribute
    raise TypeError(f"unsupported record type: {type(record)!r}")


KnowledgeLibraryRegistry = retired_knowledge
validate_knowledge_library = retired_knowledge
load_knowledge_library = retired_knowledge
compile_knowledge_library = retired_knowledge
