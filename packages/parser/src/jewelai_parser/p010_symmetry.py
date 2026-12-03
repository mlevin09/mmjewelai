"""Owner-approved T10-10 binding using existing evidence DTOs, not new parser targets.

Knowledge supplies the vocabulary/evidence; only explicit, locally scoped user
language supplies a value. Policy prose never executes. No canonical state writes.
"""

import re

from .full_message import _NEGATION as _REJECT

TARGET = "composition.symmetry_mode"
VALUE = "asymmetrical"
CONCEPT = "asymmetry"
CONTEXT = "jewelry_composition"
POLICIES = frozenset({"STYLE-10-02", "STYLE-10-06", "STYLE-10-07"})
SOURCE_SHA256 = "43cda0eddf6e33dc15a120ad8c0025ed047824f4a98d377726edee70587b6b64"

_PRODUCT = (
    r"\b(?:ring(?![- ]shaped)|jewel(?:ry|lery)(?:\s+(?:design|composition))?|"
    r"кольц\w*|ювелирн\w*\s+(?:украшени\w*|дизайн\w*|композиц\w*))"
)
_AFTER = re.compile(r"^\s+" + _PRODUCT + r"\b", re.I)
_BEFORE = re.compile(_PRODUCT + r"\s+(?:(?:is|be|should be|must be|будет|должно быть)\s+)?$", re.I)
_POST_PRODUCT = re.compile(
    r"(?:is|be|should|must|does|do|was|are|with|without|in|for|from|of|please|and|but|"
    r"не|без|с|из|будет|должно|нужно|ненужно|нежелательно)\b",
    re.I,
)
_UNCERTAIN = re.compile(
    r"\b(?:maybe|perhaps|possibly|consider|recommend\w*|suggest\w*|reject\w*|avoid|"
    r"if|whether|might|could|example|label|word|term|возможно|может|если|пример|термин|"
    r"рекоменд\w*|предлож\w*|отверг\w*|сомнева\w*|не\s+уверен\w*|нужно\s+ли|"
    r"doubt\w*|unsure|uncertain|not\s+sure)\b",
    re.I,
)
_PRESERVE = re.compile(r"\bне\s+выравнивай\s+его\b|\bdo\s+not\s+make\s+it\s+symmetrical\b", re.I)
_SYMMETRIC = re.compile(r"\b(?:symmetrical|symmetric|симметрич\w*)\b", re.I)
# Blocking evidence only: nominal references do not extend the approved positive binding.
_SYMMETRY_REFERENCE = re.compile(r"\b(?:asymmetr\w*|асимметр\w*)\b", re.I)
_NON_JEWELRY_CONTEXT = re.compile(r"\b(?:website|photograph\w*|сайт\w*|фотограф\w*)\b", re.I)
_SENTENCE_BOUNDARIES = ".!?;"
_INSTRUCTION_BOUNDARIES = _SENTENCE_BOUNDARIES + ",—–"
_INDEPENDENT_SEPARATOR = re.compile(r"\s*(?:,\s*(?:(?:and|и)\b\s*)?|[—–]\s*|(?:and|и)\b\s+)", re.I)
_OBJECT_PREFIX = re.compile(r"(?:no|without|без)\s+(?:(?:a|an|the)\s+)?", re.I)


def _bounds(text: str, start: int, end: int, separators: str) -> tuple[int, int]:
    edges = [
        i
        for i, mark in enumerate(text)
        if mark in separators
        and not (
            mark == "."
            and 0 < i < len(text) - 1
            and text[i - 1].isdigit()
            and text[i + 1].isdigit()
        )
    ]
    left = max((i for i in edges if i < start), default=-1) + 1
    right = min((i for i in edges if i >= end), default=len(text))
    return left, right


def _mask_spans(text: str, spans) -> str:
    """A same-length analysis view only; original text and offsets are untouched."""
    characters = list(text)
    for start, end in spans:
        characters[start:end] = " " * (end - start)
    return "".join(characters)


def _preservation_clauses(text: str):
    for match in _PRESERVE.finditer(text):
        left, right = _bounds(text, match.start(), match.end(), _INSTRUCTION_BOUNDARIES)
        if not text[left : match.start()].strip() and not text[match.end() : right].strip():
            yield match


def _scope_constraints(text: str, runtime, dictionary) -> list[dict]:
    """Re-derive operators/objects from the real lexical path, never supplied candidates.

    Dictionary objects (including multiword metal descriptions) and special
    constraints participate in the same scope analysis. An unbound tail remains
    evidence, not a newly invented prohibition or positive fact.
    """
    from .full_message import _classification_for, _lexical_candidates

    constraints = []
    dictionary_objects = {}
    for candidate in _lexical_candidates(text, dictionary, runtime):
        if candidate["semantic_subject"] is not None:
            constraints.append(candidate)
        elif candidate["classification"] == "prohibition" and candidate["target"] is not None:
            start, end = candidate["evidence"]["start"], candidate["evidence"]["end"]
            left, _ = _bounds(text, start, end, _SENTENCE_BOUNDARIES + ",")
            operators = tuple(_REJECT.finditer(text, left, start))
            if not operators:
                continue
            operator_start = operators[-1].start()
            previous = dictionary_objects.get(operator_start)
            if previous is None and not _OBJECT_PREFIX.fullmatch(text[operator_start:start]):
                # A later dictionary word does not prove that all intervening
                # language belongs to its object ("not what I want in gold").
                continue
            if previous is None or (
                end > previous["evidence"]["end"]
                and not text[previous["evidence"]["end"] : start].strip(" \t\r\n-")
            ):
                dictionary_objects[operator_start] = dict(
                    candidate,
                    semantic_subject=str(candidate["target"]),
                    evidence={"start": operator_start, "end": end},
                )
    constraints.extend(dictionary_objects.values())
    # An unknown first object cannot make a following comma-separated term
    # positive either. Keep its operator as an unclosed scope, without assigning
    # a semantic target or fabricating a prohibition for that object.
    preservation_spans = tuple(m.span() for m in _preservation_clauses(text))
    for operator in _REJECT.finditer(text):
        if not any(
            c["certainty"] == "explicit"
            and c["evidence"]["start"] <= operator.start() < c["evidence"]["end"]
            for c in constraints
        ) and not any(a <= operator.start() < b for a, b in preservation_spans):
            constraints.append(
                dict(
                    classification="prohibition",
                    certainty="explicit",
                    semantic_subject="constraint.unbound",
                    evidence={"start": operator.start(), "end": operator.end()},
                )
            )
    # A negative nominal mention of the property can conflict across statements,
    # but cannot create a canonical symmetry value or a new accepted instruction.
    for match in _SYMMETRY_REFERENCE.finditer(text):
        if _classification_for(text, match.start(), match.end()) == "prohibition":
            constraints.append(
                dict(
                    classification="prohibition",
                    certainty="explicit",
                    semantic_subject=TARGET,
                    evidence={"start": match.start(), "end": match.end()},
                )
            )
    return constraints


def _negative_object_scopes(text: str, constraints: list[dict]):
    """Prove closure of the ENTIRE negative object scope, not its first match.

    A tail can contain only complete existing instructions with their own
    operator, separated as independent clauses. Bare objects (known or unknown),
    alternatives, incomplete lists and arbitrary words cannot prove closure.
    This never invents a prohibition for an unbound list member.
    """
    from .full_message import _assertion_breaks

    instructions = [
        (c["evidence"]["start"], c["evidence"]["end"])
        for c in constraints
        if c["certainty"] == "explicit"
        and c["semantic_subject"] is not None
        and c["classification"] in {"prohibition", "preservation"}
    ]
    instructions.extend(m.span() for m in _preservation_clauses(text))
    for candidate in constraints:
        if not (
            candidate["classification"] == "prohibition"
            and candidate["certainty"] == "explicit"
            and candidate["semantic_subject"] is not None
        ):
            continue
        start, end = candidate["evidence"]["start"], candidate["evidence"]["end"]
        _, stop = _bounds(text, start, end, _SENTENCE_BOUNDARIES)
        stop = min((a for a, _ in _assertion_breaks(text) if end <= a < stop), default=stop)
        cursor = end
        closed = candidate["semantic_subject"] != "constraint.unbound"
        while text[cursor:stop].strip():
            separator = _INDEPENDENT_SEPARATOR.match(text, cursor, stop)
            if separator is None:
                closed = False
                break
            cursor = separator.end()
            next_end = max(
                (b for a, b in instructions if a == cursor and b <= stop), default=cursor
            )
            if next_end == cursor:
                closed = False
                break
            cursor = next_end
        yield candidate, stop, closed


def _property_scoped_text(text: str, anchor_end: int, scopes) -> str:
    # A preceding negative may govern the assertion too; do not erase it.
    return _mask_spans(
        text,
        (
            (c["evidence"]["start"], c["evidence"]["end"])
            for c, _, closed in scopes
            if closed and c["semantic_subject"] != TARGET and c["evidence"]["start"] >= anchor_end
        ),
    )


def _statement(text: str, start: int, end: int) -> str:
    left, right = _bounds(text, start, end, _SENTENCE_BOUNDARIES)
    return text[left:right]


def defer_shared_negative_candidates(
    text: str, runtime, candidates: list[dict], *, dictionary
) -> list[dict]:
    """Retain matched terms in unclosed tails without accepting them as facts."""
    # Language polarity is independent of catalog membership. Only the actual
    # symmetry value binding below requires the approved P0-10 release evidence.
    constraints = _scope_constraints(text, runtime, dictionary)
    ranges = [
        (c["evidence"]["end"], stop)
        for c, stop, closed in _negative_object_scopes(text, constraints)
        if not closed
    ]
    result = []
    for candidate in candidates:
        start, end = candidate["evidence"]["start"], candidate["evidence"]["end"]
        if candidate["classification"] in {"requirement", "preference"} and any(
            a < end and start < b for a, b in ranges
        ):
            candidate = dict(
                candidate,
                certainty="ambiguous",
                parser_update=None,
                application="structured_evidence_only",
                detail=(candidate.get("detail") or "")
                + " Unclosed negative object scope; term retained, not applied.",
            )
        result.append(candidate)
    return result


def _preservation_instructions(text: str, property_view: str):
    """Only complete approved instruction clauses are exempt from rejection.

    Embedded/negated mentions of the same words do not receive the exemption.
    Original offsets remain unchanged for downstream provenance.
    """
    for match in _preservation_clauses(text):
        sentence_left, sentence_right = _bounds(
            text, match.start(), match.end(), _SENTENCE_BOUNDARIES
        )
        surrounding = (
            property_view[sentence_left : match.start()]
            + property_view[match.end() : sentence_right]
        )
        if (
            not _REJECT.search(surrounding)
            and not _UNCERTAIN.search(surrounding)
            and not _NON_JEWELRY_CONTEXT.search(surrounding)
            and text[sentence_right : sentence_right + 1] != "?"
        ):
            yield match


def has_p010_binding(runtime) -> bool:
    return False


def symmetry_evidence(text: str, runtime, *, dictionary) -> list[dict]:
    return []


def verified_symmetry_candidate(candidate, parsed, runtime, *, dictionary) -> bool:
    return False
