"""Read-only KB2 qualification for SO, pending the ADR0048 durable binding gate.

This transient result is not a session binding or permission to commit. In particular,
it must not be put in the existing 1.x receipt or used to replay a historical turn.
"""

from dataclasses import dataclass

from jewelai_domain.dictionary import DictionaryLocale
from jewelai_domain.kb_contract import KnowledgeKbError
from jewelai_persistence.knowledge_kb import ClaimsResult, KnowledgeApi, ResolveResult

from .semantic_proposal import SemanticProposal, source_target_matches


@dataclass(frozen=True)
class FirstTurnKnowledge:
    """Request-local KB2 access, not a replacement for the retained 1.x receipt."""

    api: KnowledgeApi
    release_id: str | None
    expected_checksum: str | None = None

    def require_published(self):
        release = _published_release(self.api, self.release_id)
        if self.expected_checksum is not None and release["checksum"] != self.expected_checksum:
            raise KnowledgeKbError("payload_conflict", "KB2 configured checksum mismatch")
        return release

    def validate_sources(self, proposal, **kwargs):
        self.require_published()
        release, sources = read_first_turn_knowledge(self.api, self.release_id, proposal, **kwargs)
        # Consume the qualified evidence only as a read prerequisite. It cannot
        # add a fact, resolve stone ownership, or change recorded arbitration.
        for source in sources:
            if source.outcome != "qualified_read":
                continue  # Missing/ambiguous coverage is never replaced by KB1.
            if source.claims is None or any(
                claim.release_id != release["release_id"]
                or "prompt" not in claim.allowed_uses
                or not claim.evidence_revision_ids
                or claim.policy_revision_id not in release["policy_revision_ids"]
                for claim in source.claims.claims
            ):
                raise KnowledgeKbError("release_unavailable", "KB2 evidence is not qualified")
        return release, sources

    def diagnostics(self):
        result = {
            "configured_release_id": self.release_id,
            "configured_checksum": self.expected_checksum,
            "verified_release_id": None,
            "verified_checksum": None,
            "status": "unconfigured" if not self.release_id else "unverified",
        }
        try:
            release = self.require_published()
        except KnowledgeKbError as exc:
            return {**result, "failure_code": exc.code}
        return {
            **result,
            "status": "published_qualified_read",
            "verified_release_id": release["release_id"],
            "verified_checksum": release["checksum"],
            "policy_revision_ids": release["policy_revision_ids"],
            "validation_profile_revision_ids": release["validation_profile_revision_ids"],
        }


def source_diagnostics(release, sources):
    """Bounded identifiers only, no customer text/claim payload or new durable receipt."""
    return {
        "release_id": release["release_id"],
        "checksum": release["checksum"],
        "sources": [
            {
                "proposal_id": source.proposal_id,
                "outcome": source.outcome,
                "claims": [
                    {
                        "claim_id": claim.claim_id,
                        "revision_id": claim.revision_id,
                        "evidence_revision_ids": list(claim.evidence_revision_ids),
                        "policy_revision_id": claim.policy_revision_id,
                    }
                    for claim in (source.claims.claims if source.claims else ())
                ],
            }
            for source in sources
        ],
    }


def _published_release(api, release_id):
    if not release_id or release_id == "active":
        raise KnowledgeKbError("release_not_found", "an explicit KB2 release pin is required")
    release = api.get_release(release_id)
    if (
        release["release_id"] != release_id
        or release["contract_version"] != "2.0.0"
        or not release["available"]
        or not release["policy_revision_ids"]
        or not release["validation_profile_revision_ids"]
        or "prompt" not in release["supported_uses"]
    ):
        raise KnowledgeKbError("release_unavailable", "first-turn qualification requires KB2")
    return release


@dataclass(frozen=True)
class QualifiedSource:
    proposal_id: str
    outcome: str
    terms: ResolveResult | None = None
    claims: ClaimsResult | None = None


def read_first_turn_knowledge(
    api: KnowledgeApi,
    release_id: str,
    proposal: SemanticProposal,
    *,
    text,
    parsed,
    dictionary,
    locale,
):
    """Query a published KB2 pin for source-proved model proposals, without writes.

    Dictionary supplies lexical normalization, KB2 reviewed terminology supplies
    entity identity, and the pinned policy alone supplies prompt permissions.
    Parser agreement here permits retrieval, never a State write or allocation.
    Missing coverage remains explicit; an unpublished/missing pin fails closed.
    """
    release = _published_release(api, release_id)
    results = []
    for change in proposal.changes:
        phrase = (
            change.source_phrase
            if change.source_phrase is not None
            else (change.source.text if change.source is not None else None)
        )
        if phrase is None:
            results.append(QualifiedSource(change.proposal_id, "source_unresolved"))
            continue
        if change.source is not None:
            start, end = change.source.start, change.source.end
        elif text.count(phrase) == 1:
            start = text.index(phrase)
            end = start + len(phrase)
        else:
            results.append(QualifiedSource(change.proposal_id, "source_unresolved"))
            continue
        peers = tuple(
            p
            for p in (parsed.candidates if parsed else ())
            if source_target_matches(change.target, p.target)
            and p.evidence.start == start
            and p.evidence.end == end
            and p.evidence.text == phrase
        )
        if text[start:end] != phrase or not any(
            p.normalized_values == (str(change.value),) for p in peers
        ):
            results.append(QualifiedSource(change.proposal_id, "source_unresolved"))
            continue
        try:
            entry = dictionary[str(change.value)]
        except KeyError:
            # Some Parser-normalized IDs are supplied by pinned terminology,
            # not the bounded Dictionary seed. Use the independently evidenced
            # token only as a lookup key; KB2 must itself resolve a reviewed term.
            lookup, language = str(change.value), "en"
        else:
            lookup, language = entry.canonical_terms.for_locale(DictionaryLocale(locale)), locale
        try:
            terms = api.resolve_terms(lookup, release_id, lang=language)
        except KnowledgeKbError as exc:
            if exc.code != "unknown_entity":
                raise
            results.append(QualifiedSource(change.proposal_id, "no_coverage"))
            continue
        if terms.ambiguous or terms.unreviewed_only or terms.false_equivalent_warnings:
            results.append(QualifiedSource(change.proposal_id, "review_required", terms))
            continue
        entities = {c.entity_id for c in terms.candidates if c.review_status != "unreviewed"}
        if len(entities) != 1:
            results.append(QualifiedSource(change.proposal_id, "review_required", terms))
            continue
        try:
            claims = api.get_claims(entities.pop(), "prompt", release_id)
        except KnowledgeKbError as exc:
            if exc.code != "no_data":
                raise
            results.append(QualifiedSource(change.proposal_id, "no_coverage", terms))
            continue
        results.append(
            QualifiedSource(
                change.proposal_id,
                "qualified_read" if claims.claims else "no_coverage",
                terms,
                claims,
            )
        )
    return release, tuple(results)
