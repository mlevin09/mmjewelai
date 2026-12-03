"""Deterministic Knowledge Library surface matcher with bounded RU morphology."""

import unicodedata
from enum import StrEnum
from typing import Literal

from jewelai_domain.knowledge_record_contracts import (
    CompiledLanguageMapping,
    ConceptId,
    MappingMode,
    MappingQuality,
)
from jewelai_domain.models import ImmutableModel
from jewelai_domain.retired_knowledge import retired_knowledge
from pydantic import Field


class KnowledgeMatchMethod(StrEnum):
    EXACT = "EXACT"
    RU_MORPHOLOGY = "RU_MORPHOLOGY"


class KnowledgeMatchCandidate(ImmutableModel):
    mapping_id: str
    concept_id: ConceptId
    canonical_term: str
    mapping_mode: MappingMode
    mapping_quality: MappingQuality
    context: str | None
    matched_surface: str
    match_method: KnowledgeMatchMethod


class ResolvedKnowledgeMatch(ImmutableModel):
    outcome: Literal["resolved"] = "resolved"
    normalized_input: str
    locale: Literal["en", "ru"]
    candidate: KnowledgeMatchCandidate


class AmbiguousKnowledgeMatch(ImmutableModel):
    outcome: Literal["ambiguous"] = "ambiguous"
    reason: Literal["multiple_candidates", "context_required", "declared_ambiguous"]
    normalized_input: str
    locale: Literal["en", "ru"]
    candidates: tuple[KnowledgeMatchCandidate, ...] = Field(min_length=1)


class UnsupportedKnowledgeMatch(ImmutableModel):
    outcome: Literal["unsupported"] = "unsupported"
    reason: Literal[
        "unsupported_locale",
        "term_not_found",
        "scope_no_match",
        "context_no_match",
    ]
    normalized_input: str
    requested_locale: str
    locale: Literal["en", "ru"] | None = None


type KnowledgeMatch = ResolvedKnowledgeMatch | AmbiguousKnowledgeMatch | UnsupportedKnowledgeMatch
type _IndexedMapping = tuple[CompiledLanguageMapping, str]


_RU_SUFFIXES = tuple(
    sorted(
        {
            "иями",
            "ями",
            "ами",
            "ого",
            "его",
            "ому",
            "ему",
            "ыми",
            "ими",
            "ую",
            "юю",
            "ою",
            "ею",
            "ая",
            "яя",
            "ое",
            "ее",
            "ые",
            "ие",
            "ый",
            "ий",
            "ой",
            "ей",
            "ых",
            "их",
            "ым",
            "им",
            "ом",
            "ем",
            "ах",
            "ях",
            "ам",
            "ям",
            "ов",
            "ев",
            "а",
            "я",
            "ы",
            "и",
            "у",
            "ю",
            "е",
            "о",
        },
        key=lambda item: (-len(item), item),
    )
)


def normalize_knowledge_text(value: str) -> str:
    """Apply the Knowledge Library's NFKC/case-fold/whitespace normalization."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _resolve_locale(locale: str) -> Literal["en", "ru"] | None:
    normalized = locale.strip().lower().replace("_", "-")
    base = normalized.split("-", maxsplit=1)[0]
    if base in {"en", "ru"}:
        return base
    return None


def _is_cyrillic_word(token: str) -> bool:
    letters = [char for char in token if char.isalpha()]
    return bool(letters) and all("а" <= char <= "я" or char == "ё" for char in letters)


def _ru_token_key(token: str) -> str:
    if not _is_cyrillic_word(token):
        return token
    for suffix in _RU_SUFFIXES:
        if token.endswith(suffix):
            stem = token[: -len(suffix)]
            if len(stem) >= 3:
                return stem
    return token


def ru_morphology_key(value: str) -> str:
    """Return a conservative inflection key; derivational changes are intentionally excluded."""
    normalized = normalize_knowledge_text(value)
    return " ".join(_ru_token_key(token) for token in normalized.split())


KnowledgeLibraryMatcher = retired_knowledge
