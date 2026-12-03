"""Pinned ST-02 applicability, relevance and Dictionary boundary."""

import json
import re
from pathlib import Path

from jewelai_domain.clarification_state import evidence_hash
from jewelai_domain.dictionary import (
    DictionaryBundle,
    DictionaryRegistry,
    normalize_dictionary_text,
)
from jewelai_domain.lock_protection import locked_ancestor, state_fields
from jewelai_domain.models import Unknown
from jewelai_domain.models_v1_1 import DesignV1_1
from jewelai_domain.revisions import RevisionConflict


class PilotBoundary(ValueError):
    """An unsupported pilot/integration boundary; never a successful save."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _normal(text):
    return normalize_dictionary_text(text).strip(" .!\t\r\n")


def _contains(text, term):
    return (
        re.search(
            r"(?<!\w)" + re.escape(normalize_dictionary_text(term)) + r"(?!\w)",
            normalize_dictionary_text(text),
        )
        is not None
    )


def source_span(change, text):
    """Use the existing semantic DTO's unique exact quote boundary, never model offsets alone."""
    from .semantic_proposal import SourceSpan

    span = change.source
    if span is not None:
        return span if text[span.start : span.end] == span.text else None
    if change.source_phrase is not None:
        hits = tuple(re.finditer(re.escape(change.source_phrase), text))
        if len(hits) == 1:
            hit = hits[0]
            return SourceSpan(start=hit.start(), end=hit.end(), text=hit.group())
    return None


def _leaf(revision, target):
    return state_fields(revision.design).get(tuple(target.split(".")))


class Candidate:
    """Explicit candidate data; existing Dictionary validation, no active artifact mutation."""

    def __init__(self, payload, base_dictionary, registry):
        self._payload_json = _json(payload)
        if payload["status"] != "ST02_BRANCH_CANDIDATE":
            raise PilotBoundary("Unrecognized ST-02 candidate status")
        self.version = payload["version"]
        self.content_hash = evidence_hash(payload)
        base = json.loads(base_dictionary.read_text())
        base["entries"].extend(payload["dictionary"])
        base["entries"].sort(key=lambda entry: (entry["category"], entry["domain_id"]))
        # This combined view exists only inside the explicitly constructed pilot.
        self.dictionary = DictionaryRegistry(DictionaryBundle.model_validate(base))
        if len({f["target"] for f in self.fields}) != len(self.fields):
            raise PilotBoundary("Duplicate candidate field")
        for field in self.fields:
            if field["target"] not in registry:
                raise PilotBoundary("Candidate target is absent from canonical registry")
            if field["required_for_actions"]:
                raise PilotBoundary("No action-specific blocker was approved for this pilot")
            if field["priority"] is not None and not field["priority_source"]:
                raise PilotBoundary("Relative priority requires a canonical source")
            if not field["options"] or len(set(field["options"])) != len(field["options"]):
                raise PilotBoundary("Field options must be unique governed IDs")
            for value in field["options"]:
                entry = self.dictionary[value]
                if entry.category != field["category"] or entry.lifecycle != "active":
                    raise PilotBoundary("Option category/lifecycle mismatch")

    @classmethod
    def load(cls, root):
        root = Path(root)
        payload = json.loads((root / "data/candidates/st02/1.1.0/catalog.json").read_text())
        registry = json.loads(
            (root / "specs/jewelry-design-schema/target-registry-v1.1.0.json").read_text()
        )
        # Registry layout is checked by collecting its actual target records.
        targets = set()

        def visit(value):
            if isinstance(value, dict):
                if "target" in value:
                    targets.add(value["target"])
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(registry)
        return cls(payload, root / "data/dictionary/v1.0.0.json", targets)

    @property
    def payload(self):
        return json.loads(self._payload_json)

    @property
    def fields(self):
        return tuple(self.payload["fields"])

    def options(self, field, locale):
        return [
            dict(
                option_id=f"{self.version}:{field['question_id']}:{value}",
                value=value,
                label=getattr(self.dictionary[value].canonical_terms, locale),
            )
            for value in field["options"]
        ]

    def select(self, revision, meaning, original_text, locale, suppressed=()):
        """Generic field selection: applicability + missingness + sourced relevance.

        No product, target or Story phrase branch belongs in this selector. A model
        target alone is insufficient: its exact source must match governed field
        relevance data. Existing accepted/protected facts are never questions.
        """
        if meaning.based_on_revision != revision.revision_id:
            raise RevisionConflict("Meaning is based on a different revision")
        fields = state_fields(DesignV1_1.model_validate(revision.design.model_dump()))
        eligible = []
        for field in self.fields:
            path = tuple(field["target"].split("."))
            current = fields.get(path)
            if path not in fields or field["target"] in suppressed:
                continue
            if current is not None and (not isinstance(current, Unknown) or current.confirmed):
                continue
            if locked_ancestor(fields, path) is not None:
                continue
            if any(
                getattr(_leaf(revision, key), "value", None) != value
                for key, value in field["applies_when"].items()
            ):
                continue
            sources = []
            for change in meaning.changes:
                span = source_span(change, original_text)
                if (
                    change.target != field["target"]
                    or change.component not in field["components"]
                    or span is None
                    or change.disposition not in {"uncertain", "question"}
                    or original_text[span.start : span.end] != span.text
                ):
                    continue
                if any(_contains(span.text, term) for term in field["relevance_terms"][locale]):
                    sources.append(span.model_dump(mode="json"))
            if sources:
                eligible.append((field, sources))
        if not eligible:
            return None
        if len(eligible) > 1:
            priorities = [f["priority"] for f, _ in eligible]
            if None in priorities or len(priorities) != len(set(priorities)):
                raise PilotBoundary("Multiple relevant fields need approved relative priority")
            eligible.sort(key=lambda item: item[0]["priority"], reverse=True)
        field, sources = eligible[0]
        return dict(
            question_id=field["question_id"],
            target=field["target"],
            rule_id=field["rule_id"],
            rule_version=field["rule_version"],
            candidate_version=self.version,
            candidate_hash=self.content_hash,
            text=field["question"][locale],
            options=self.options(field, locale),
            selected_option=None,
            source_spans=sources,
            optional=True,
        )

    def answer(self, field, text, locale):
        """Exact dictionary normalization shared by text and a selected option.

        Bounded whole-answer grammar rejects negation, alternatives, recommendations
        and mixed/unrelated edits instead of mining a convenient positive substring.
        """
        text = _normal(text)
        for prefix in self.payload["answer_prefixes"][locale]:
            if text.startswith(prefix + " "):
                text = text[len(prefix) + 1 :]
                break
        matches = self.dictionary.normalize(text, locale=locale, category=field["category"])
        values = {matches.candidate.domain_id} if hasattr(matches, "candidate") else set()
        if len(values) != 1 or not values <= set(field["options"]):
            return None
        return next(iter(values))
