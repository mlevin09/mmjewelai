"""Published KB2 binding and lexical view; no Knowledge 1.x package or fallback.

The lexical view is not a second knowledge source or permission grant. Explicit
user selections still require source/ownership proof and the canonical Matrix.
"""

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from jewelai_domain.clarification_state import StrictEvidenceModel, evidence_hash
from jewelai_domain.dictionary import (
    AmbiguousMatch,
    DictionaryCategory,
    DictionaryLocale,
    EntryLifecycle,
    LocalizedSynonyms,
    LocalizedText,
    MatchCandidate,
    MatchKind,
    ResolvedMatch,
    UnsupportedMatch,
    normalize_dictionary_text,
)
from jewelai_domain.kb_contract import KnowledgeKbError
from jewelai_domain.retired_knowledge import RetiredKnowledgeContract as RetiredKnowledgeContract
from pydantic import Field


class Kb2Binding(StrictEvidenceModel):
    contract_version: str = "jewelai.kb2.input-binding/1.0.0"
    release_id: str
    manifest_checksum: str
    policy_revision_ids: tuple[str, ...] = Field(min_length=1)
    validation_profile_revision_ids: tuple[str, ...] = Field(min_length=1)
    lexical_sha256: str


# Taxonomic lexical categories, not value approval or professional inference.
_ENTITY_CATEGORIES = {
    "jewelry_type": "jewelry_type",
    "product_type": "jewelry_type",
    "mineral": "gemstone_material",
    "variety": "gemstone_material",
    "gemstone": "gemstone_material",
    "stone_material": "gemstone_material",
    "shape": "stone_shape",
    "stone_shape": "stone_shape",
    "cut": "stone_cut",
    "stone_cut": "stone_cut",
    "setting": "stone_setting",
    "stone_setting": "stone_setting",
    "metal": "metal_material",
    "alloy_grade": "metal_material",
    "metal_color": "metal_color",
    "purity": "metal_purity",
    "unit": "metal_purity",
    "construction": "construction",
    "style": "style",
}


@dataclass(frozen=True)
class LexicalEntry:
    domain_id: str
    category: DictionaryCategory
    canonical_terms: LocalizedText
    synonyms: LocalizedSynonyms
    entity_id: str
    term_revision_ids: tuple[str, ...]
    lifecycle: EntryLifecycle = EntryLifecycle.ACTIVE
    replaced_by: str | None = None
    deprecated_aliases: tuple = ()


class PublishedLexicon(Mapping):
    """Existing Parser normalization interface backed by reviewed published terms."""

    def __init__(self, base, terms):
        self.artifact_version = base.artifact_version
        self.terms = tuple(terms)
        self._entries = dict(base)
        self.sources = {}
        grouped = {}
        for term in terms:
            if term["review_status"] in {"curated", "source_match"} and term["lang"] in {
                "en",
                "ru",
            }:
                grouped.setdefault(term["entity_id"], []).append(term)
        for entity, rows in sorted(grouped.items()):
            categories = {_ENTITY_CATEGORIES.get(row["entity_type"]) for row in rows}
            if len(categories) != 1 or None in categories:
                continue
            category = DictionaryCategory(categories.pop())
            existing = {
                match.candidate.domain_id
                for row in rows
                if (
                    match := base.normalize(row["text"], locale=row["lang"], category=category)
                ).outcome
                == "resolved"
            }
            preferred = [row for row in rows if row["lang"] == "en" and row["is_preferred"]]
            if len(existing) == 1:
                domain_id = existing.pop()
            elif not existing and len(preferred) == 1:
                domain_id = re.sub(
                    r"[^a-z0-9]+", "_", normalize_dictionary_text(preferred[0]["text"])
                ).strip("_")
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", domain_id):
                    continue
            else:
                continue
            old = self._entries.get(domain_id)
            if domain_id in self.sources and self.sources[domain_id] != entity:
                # Never collapse distinct published identities into one canonical value.
                self._entries.pop(domain_id, None)
                self.sources[domain_id] = None
                continue
            labels, synonyms = {}, {}
            for lang in ("en", "ru"):
                values = sorted({row["text"] for row in rows if row["lang"] == lang})
                chosen = [
                    row["text"] for row in rows if row["lang"] == lang and row["is_preferred"]
                ]
                label = (
                    getattr(old.canonical_terms, lang)
                    if old
                    else chosen[0]
                    if len(chosen) == 1
                    else values[0]
                    if values
                    else domain_id
                )
                labels[lang] = label
                synonyms[lang] = tuple(
                    value
                    for value in values
                    if normalize_dictionary_text(value) != normalize_dictionary_text(label)
                )
            self._entries[domain_id] = LexicalEntry(
                domain_id,
                category,
                LocalizedText(**labels),
                LocalizedSynonyms(**synonyms),
                entity,
                tuple(sorted(row["term_revision_id"] for row in rows)),
            )
            self.sources[domain_id] = entity
        self.content_hash = evidence_hash(
            dict(
                base_version=base.artifact_version,
                dictionary=[
                    entry.model_dump(mode="json")
                    for entry in sorted(base.values(), key=lambda entry: entry.domain_id)
                ],
                terms=terms,
            )
        )

    def uncommitted_mentions(self, text, locale, allowed):
        """Published terminology may reject a claim without authorizing its value.

        Include unreviewed terminology for recognition only. All bytes participate
        in lexical_sha256; this never adds it to normalization or option vocabulary.
        """
        identities = {self.sources.get(value) for value in allowed} - {None}
        rejected = []
        for term in self.terms:
            if term["lang"] != locale or not re.search(
                r"(?<!\w)" + re.escape(term["text"]) + r"(?!\w)", text, re.I
            ):
                continue
            match = self.normalize(term["text"], locale=locale)
            if term["entity_id"] in identities or (
                match.outcome == "resolved" and match.candidate.domain_id in allowed
            ):
                continue
            rejected.append(term["term_revision_id"])
        return tuple(rejected)

    def __getitem__(self, key):
        return self._entries[key]

    def __iter__(self):
        return iter(self._entries)

    def __len__(self):
        return len(self._entries)

    def normalize(self, term, *, locale, category=None):
        normalized = normalize_dictionary_text(term)
        requested = DictionaryCategory(category) if category is not None else None
        lang = DictionaryLocale(locale)
        candidates = []
        for entry in self.values():
            if requested is not None and entry.category != requested:
                continue
            canonical = entry.canonical_terms.for_locale(lang)
            if normalized == normalize_dictionary_text(canonical):
                kind = MatchKind.CANONICAL
            elif any(
                normalized == normalize_dictionary_text(s) for s in entry.synonyms.for_locale(lang)
            ):
                kind = MatchKind.SYNONYM
            else:
                continue
            candidates.append(
                MatchCandidate(
                    domain_id=entry.domain_id,
                    category=entry.category,
                    canonical_term=canonical,
                    matched_via=kind,
                    deprecated_input=False,
                    entry_deprecated=entry.lifecycle == EntryLifecycle.DEPRECATED,
                    replaced_by=entry.replaced_by,
                )
            )
        if not candidates:
            return UnsupportedMatch(
                reason="term_not_found",
                normalized_term=normalized,
                requested_locale=locale,
                locale=lang,
                category=requested,
            )
        if len(candidates) != 1:
            return AmbiguousMatch(
                normalized_term=normalized, locale=lang, candidates=tuple(candidates)
            )
        return ResolvedMatch(normalized_term=normalized, locale=lang, candidate=candidates[0])


@dataclass(frozen=True)
class Kb2Runtime:
    api: object
    binding: Kb2Binding
    lexicon: PublishedLexicon

    @classmethod
    def load(cls, knowledge, dictionary):
        if knowledge is None:
            raise KnowledgeKbError("release_not_found", "Published KB2 is not configured")
        release = knowledge.require_published()
        terms = knowledge.api.read_terminology(release["release_id"])
        lexicon = PublishedLexicon(dictionary, terms)
        binding = Kb2Binding(
            release_id=release["release_id"],
            manifest_checksum=release["checksum"],
            policy_revision_ids=tuple(release["policy_revision_ids"]),
            validation_profile_revision_ids=tuple(release["validation_profile_revision_ids"]),
            lexical_sha256=lexicon.content_hash,
        )
        return cls(knowledge.api, binding, lexicon)

    def qualify(self, value, *, locale, source_text=None):
        """Reviewed identity normalizes user input; claims retain their separate permission role."""
        try:
            entry = self.lexicon[value]
        except KeyError:
            entry = None
        lookup = (
            source_text
            if entry is None
            else entry.canonical_terms.for_locale(DictionaryLocale(locale))
        )
        if lookup is None:
            return dict(
                outcome="normalization_unavailable",
                lookup_performed=False,
                claim_coverage="not_looked_up",
            )
        try:
            terms = self.api.resolve_terms(lookup, self.binding.release_id, lang=locale)
        except KnowledgeKbError as exc:
            if exc.code != "unknown_entity":
                raise
            return dict(
                outcome="no_published_terminology",
                lookup_performed=True,
                terminology_coverage="no_published_term_coverage",
                claim_lookup_performed=False,
                claim_coverage="not_looked_up",
            )
        evidence = dict(
            terms=asdict(terms),
            lookup_performed=True,
            claim_lookup_performed=False,
            claim_coverage="not_looked_up",
        )
        if terms.ambiguous or terms.unreviewed_only or terms.false_equivalent_warnings:
            return dict(evidence, outcome="terminology_review_required")
        identities = {
            term.entity_id
            for term in terms.candidates
            if term.review_status in {"curated", "source_match"}
        }
        if len(identities) != 1:
            return dict(evidence, outcome="terminology_review_required")
        entity = identities.pop()
        if self.lexicon.sources.get(value) != entity:
            return dict(evidence, outcome="normalization_unavailable")
        try:
            claims = self.api.get_claims(entity, "prompt", self.binding.release_id)
        except KnowledgeKbError as exc:
            if exc.code != "no_data":
                raise
            claims = None
        # No universal professional-claim gate is invented for an explicit human choice.
        # Source/type/Matrix authority is evaluated separately; professional inference is absent.
        return dict(
            evidence,
            outcome="reviewed_user_normalization",
            entity_id=entity,
            claims=asdict(claims) if claims else None,
            claim_lookup_performed=True,
            claim_coverage="permitted" if claims and claims.claims else "no_prompt_claim_coverage",
        )
