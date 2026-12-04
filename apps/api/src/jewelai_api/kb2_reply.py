"""Revision-bound factual reply checks for the KB2-only initial turn."""

import re

from jewelai_domain.models import KnownValue
from jewelai_parser import parse_full_message
from jewelai_prompts.revision_projection import project_revision

from .conversation_model import UntrustedConversationDraft
from .semantic_kb2 import SemanticChangeV2, SourceSpan, associate_group, source_groups

REPLY_VERSION = "jewelai.us01.reply/2.0.0"


def brief(revision, runtime, locale):
    entries = project_revision(revision).specification_entries
    labels = []
    for entry in entries:
        if entry.applicability != "value":
            continue
        value = entry.value
        if isinstance(value, str) and value in runtime.lexicon:
            label = getattr(runtime.lexicon[value].canonical_terms, locale)
        elif isinstance(value, dict) and value.get("unit") == "karat":
            label = f"{value['value']:g}K"
        else:
            label = str(value)
        labels.append(f"{entry.concrete_target}: {label}")
    return (
        ("Сохранённые детали: " if locale == "ru" else "Saved details: ") + "; ".join(labels)
        if labels
        else (
            "Пока нет сохранённых деталей." if locale == "ru" else "No details have been saved yet."
        )
    )


def fallback(revision, outcomes, locale):
    saved = any(o.outcome == "SAVED" for o in outcomes)
    unresolved = any(o.outcome == "UNRESOLVED" for o in outcomes)
    if locale == "ru":
        return ("Сохранены принятые детали." if saved else "Сохранённые детали не изменились.") + (
            " Остальные указанные детали пока не сохранены."
            if unresolved
            else " Можно продолжить в любое время."
        )
    return ("The accepted details were saved." if saved else "Saved details are unchanged.") + (
        " Other mentioned details remain unresolved."
        if unresolved
        else " You can continue whenever you like."
    )


def check_reply(draft, *, revision, runtime, locale, outcomes, original_text, model_runtime):
    if (
        not isinstance(draft, UntrustedConversationDraft)
        or not draft.text.strip()
        or len(draft.text) > 2000
    ):
        raise ValueError("Invalid reply draft")
    if (
        draft.provider != model_runtime["provider"]
        or draft.model != model_runtime["model"]
        or draft.prompt_version != REPLY_VERSION
    ):
        raise ValueError("Reply runtime differs from admitted interpretation")
    text = draft.text
    if (locale == "ru" and not re.search(r"[А-Яа-яЁё]", text)) or (
        locale == "en" and re.search(r"[А-Яа-яЁё]", text)
    ):
        raise ValueError("Reply locale mismatch")
    if re.search(r"[?？]", text):
        # Only the governed ST-02 selector may admit a question; the initial
        # acknowledgment has no active question contract or write authority.
        raise ValueError("First-turn question requires governed clarification admission")
    if re.search(
        r"\b(?:generated|rendered|confirmed|locked|visualized)\b|подтвержд[её]н|заблокирован|сгенерирован|визуализирован",
        text,
        re.I,
    ):
        raise ValueError("Reply claims an action outside this turn")
    saved = any(o.outcome == "SAVED" for o in outcomes)
    if saved and (
        not re.search(r"\bsaved\b|сохран[её]н", text, re.I)
        or re.search(r"\b(?:not saved|never saved|maybe|might)\b|не\s+сохран|возможно", text, re.I)
    ):
        raise ValueError("Reply lacks a truthful positive save acknowledgement")
    if any(o.outcome == "UNRESOLVED" for o in outcomes) and re.search(
        r"\b(?:all|everything)\b.{0,30}\bsaved\b|\bsaved\b.{0,30}\b(?:all|everything)\b|вс[её].{0,20}сохран",
        text,
        re.I,
    ):
        raise ValueError("Reply claims unresolved details were saved")
    allowed = {
        e.value
        for e in project_revision(revision).specification_entries
        if isinstance(e.value, str)
    }
    groups = getattr(revision.design, "stone_groups", ())
    actual = []
    for group in groups:
        actual.append(
            {
                name: value.value
                for name in type(group.stones).model_fields
                if isinstance((value := getattr(group.stones, name)), KnownValue)
            }
        )
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        source_only = bool(
            re.search(r"mentioned|unresolved|not saved|упомян|не сохран|не определ", sentence, re.I)
        ) or sentence.rstrip().endswith("?")
        if not source_only and runtime.lexicon.uncommitted_mentions(sentence, locale, allowed):
            raise ValueError("Reply invents a published-domain mention")
        parsed = parse_full_message(sentence, locale=locale, dictionary=runtime.lexicon)
        for candidate in parsed.candidates:
            for value in candidate.normalized_values:
                if value not in allowed:
                    if not source_only:
                        raise ValueError("Reply invents an uncommitted domain value")
                    original = parse_full_message(
                        original_text, locale=locale, dictionary=runtime.lexicon
                    )
                    if not any(value in p.normalized_values for p in original.candidates):
                        raise ValueError("Reply invents a source-only domain value")
        if not source_only:
            recognized = source_groups(parsed, runtime.lexicon, sentence)
            for group in recognized:
                facts = {"material": group["material"].normalized_values[0]}
                if group["shape"]:
                    facts["shape"] = group["shape"].normalized_values[0]
                for candidate in parsed.candidates:
                    if (
                        candidate.target
                        and candidate.target.endswith(".cut")
                        and len(candidate.normalized_values) == 1
                    ):
                        change = SemanticChangeV2(
                            proposal_id="reply",
                            target="stone.cut",
                            value=candidate.normalized_values[0],
                            component="stone",
                            disposition="selection",
                            source_phrase=candidate.evidence.text,
                        )
                        associated = associate_group(
                            change,
                            SourceSpan.model_validate(candidate.evidence.model_dump(mode="json")),
                            recognized,
                            sentence,
                        )
                        if associated and associated["group_id"] == group["group_id"]:
                            facts["cut"] = candidate.normalized_values[0]
                if not any(
                    all(g.get(key) == value for key, value in facts.items()) for g in actual
                ):
                    # Existing explicitly located center/side fields remain valid too.
                    located = [
                        revision.design.center_stone,
                        *[g.stones for g in revision.design.side_stones],
                    ]
                    if not any(
                        all(
                            getattr(getattr(g, key), "value", None) == value
                            for key, value in facts.items()
                        )
                        for g in located
                    ):
                        raise ValueError("Reply associates properties with the wrong stone group")
        for number in re.finditer(r"\b\d+(?:[.,]\d+)?(?:\s*[kK])?\b", sentence):
            token = number.group()
            purity = revision.design.metal.purity
            if (
                token.lower().endswith("k")
                and isinstance(purity, KnownValue)
                and getattr(purity.value, "unit", None) == "karat"
                and float(token[:-1].strip().replace(",", ".")) == purity.value.value
            ):
                continue
            if source_only and token in original_text and sentence.rstrip().endswith("?"):
                continue
            raise ValueError("Reply invents an unchecked quantity or measurement")
    return draft.text
