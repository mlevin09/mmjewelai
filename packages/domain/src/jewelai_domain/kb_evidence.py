"""Evidence-level qualification of the existing atomic KB assertion.

No source retrieval, professional inference or universal tolerance. Unrecorded
fragments/scopes are insufficient proof, even when a copied number matches.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

from .kb_contract import evaluate_profile, normalize_scope, normalize_value


def _text(value):
    return str(value).casefold().replace("−", "-").replace("–", "-").replace(",", ".")


def _numeric(text):
    match = re.match(r"\s*(\d+(?:\.\d+)?)(?:\s*(?:-|to)\s*(\d+(?:\.\d+)?))?", text)
    if not match:
        return None
    low, high = match.groups()
    uncertainty = re.search(r"±\s*(\d+(?:\.\d+)?)", text[match.end() :])
    if high:
        return {"min": low, "max": high}
    if uncertainty:
        radius = Decimal(uncertainty[1])
        return {"min": str(Decimal(low) - radius), "max": str(Decimal(low) + radius)}
    return {"num": low}


def _ground(claim, source):
    """Return the recorded source value for the exact assertion, or no proof.

    These are fragment grammars, not inferred domain facts. Tables represented only
    by a locator, omitted chart points and unrecorded prose equivalences fail closed.
    """
    attr, scope = claim["attribute_id"], claim["scope"]
    fragment = _text(source.get("fragment", ""))
    title = _text(source.get("title", ""))
    subject = claim["entity_id"].split(".")[-1].replace("_", " ")
    handled = (
        {"from_system", "from_value"}
        if attr.startswith("ring_size_") or attr == "karat_fineness_equivalent"
        else {"shape", "carat_weight", "reference"}
        if attr == "diameter_at_weight"
        else {"treatment"}
        if attr.startswith("care_")
        else set()
    )
    metadata = title + " " + fragment + " " + _text(source.get("url", ""))
    for key, value in scope.items():
        if key not in handled | {"legacy_k_id"} and _text(value).replace("_", "-") not in metadata:
            return None
    if attr == "density":
        grade = scope.get("alloy_grade", "")
        if (
            not grade
            or claim.get("entity_label") != grade
            or not claim["entity_id"].startswith("metal.alloy.")
            or not any(unit in fragment for unit in ("g/cm3", "g/cm³", "г/см3", "г/см³"))
        ):
            return None
        row = re.search(
            re.escape(_text(grade)) + r"\s*[:|—-]\s*(?:density|плотность)?\s*(\d+(?:\.\d+)?)",
            fragment,
        )
        return {"num": row[1]} if row else None
    if attr.startswith("ring_size_"):
        if (
            claim["entity_id"] != "measure.ring_size"
            or scope.get("from_system") != "RU_inner_diameter_mm"
        ):
            return None
        required = {
            "ring_size_us": ("11.63", "0.8128"),
            "ring_size_eu": ("iso", "inner circumference"),
            "ring_size_uk": ("uk", "40", "1.25"),
        }.get(attr)
        return {} if required and all(t in fragment for t in required) else None
    if attr == "diameter_at_weight":
        reference = _text(scope.get("reference", "")).replace("_", " ").split()
        if (
            claim["entity_id"] != "gem.diamond"
            or not reference
            or not all(t in metadata for t in reference)
        ):
            return None
        if (
            scope.get("shape") != "round"
            or "round" not in fragment
            or "approximate" not in fragment
        ):
            return None
        for weight, diameter in re.findall(
            r"(\d+(?:\.\d+)?)\s*ct\s*[-—]\s*(\d+(?:\.\d+)?)\s*mm", fragment
        ):
            if Decimal(weight) == Decimal(scope.get("carat_weight", "-1")):
                return {"num": diameter}
        return None
    if attr == "karat_fineness_equivalent":
        if (
            not claim["entity_id"].startswith("metal.gold")
            or scope.get("from_system") != "fineness_per_mille"
            or "gold" not in fragment
        ):
            return None
        match = re.search(
            r"(?:^|[; ])" + re.escape(scope.get("from_value", "")) + r"/(\d+)ct", fragment
        )
        return {"enum": "k" + match[1]} if match else None
    if attr == "mass_in_grams" and "metric carat" in fragment:
        match = re.search(r"=\s*(\d+(?:\.\d+)?)\s*mg", fragment)
        return {"num": str(Decimal(match[1]) / 1000)} if match else None
    if attr == "normative_statement":
        return (
            dict(claim["value"])
            if all(_text(v).strip() == fragment.strip() for v in claim["value"].values())
            else None
        )
    if not re.search(r"(?<!\w)" + re.escape(subject) + r"(?!\w)", title + " " + fragment):
        return None
    if attr.startswith("care_"):
        treatment = scope.get("treatment", "").replace("_", "-")
        method = attr.removeprefix("care_")
        for clause in fragment.split(";"):
            in_scope = (treatment and treatment in clause) or (
                not treatment
                and not any(t in clause for t in ("for ", "treated", "filled", " if "))
            )
            if in_scope and method in clause:
                source_value = claim.get("source_value") or claim["value"]
                value = source_value.get("enum", "").replace("_", " ")
                if value and value in clause:
                    return dict(source_value)
        return None
    anchors = {
        "refractive_index": r"\bri\b|refractive index",
        "specific_gravity": r"\bsg\b|specific gravity",
        "mohs_hardness": r"mohs|hardness",
        "dispersion": r"dispersion",
    }
    anchor = anchors.get(attr)
    if anchor:
        match = re.search(r"(?:" + anchor + r")\s*[:=]?\s*(.+?)(?:;|$)", fragment)
        return _numeric(match[1]) if match else None
    # Exact text equivalence must be recorded; a review label is not proof of new prose.
    if attr == "normative_statement":
        for value in claim["value"].values():
            if _text(value) in fragment:
                return dict(claim["value"])
    return None


def _precision_compatible(claim_value, source_value):
    def ends(value):
        if "num" in value:
            return [value["num"], value["num"]]
        return [value["min"], value["max"]]

    try:
        pairs = zip(ends(claim_value), ends(source_value), strict=True)
        for a, b in pairs:
            precision = min(
                max(0, -Decimal(a).as_tuple().exponent), max(0, -Decimal(b).as_tuple().exponent)
            )
            quantum = Decimal(1).scaleb(-precision)
            if Decimal(a).quantize(quantum, rounding=ROUND_HALF_UP) != Decimal(b).quantize(
                quantum, rounding=ROUND_HALF_UP
            ):
                return False
        return True
    except (KeyError, ArithmeticError, ValueError):
        return False


def qualify_evidence(claim, attribute, profile, sources):
    """Require full support and no material conflict across applicable evidence."""
    value = normalize_value(claim["value"], attribute["value_type"])
    scope, _ = normalize_scope(claim.get("scope", {}))
    semantic_scope = {k: v for k, v in scope.items() if k != "legacy_k_id"}
    outcomes = []
    numerical_sources = []
    for link in claim.get("evidence", ()):
        source_id = link.get("ev_revision_id", link.get("ev_id"))
        record = sources.get(source_id)
        role = link.get("role", "supports")
        classification, reason = "no_source", "source fragment or assertion scope is not recorded"
        grounded = (
            _ground(
                {**claim, "value": value, "scope": scope, "source_value": link.get("source_value")},
                record,
            )
            if record
            else None
        )
        covered, _ = normalize_scope(link.get("verified_scope", scope))
        if role == "contradicts":
            classification, reason = "conflict", "contradicting evidence is recorded"
        elif role not in ("supports", "context"):
            classification, reason = "no_source", "unknown evidence role"
        elif role == "context":
            classification, reason = "context_only", "declared context grants no proof"
        elif not all(covered.get(k) == v for k, v in semantic_scope.items()):
            classification, reason = "no_source", "evidence does not cover full assertion scope"
        elif grounded is not None:
            kinds = {
                "formula": {"derived"},
                "enum_match": {"exact", "derived"},
                "recorded_review": {"text"},
                "exact_number": {"exact", "derived"},
                "source_range": {"exact", "source_range"},
                "ordinal_scale": {"exact", "source_range"},
                "approximate_point": {"approximate"},
                "typical_range": {"source_range"},
            }
            if claim["value_kind"] not in kinds.get(profile["method"], set()):
                grounded = None
                outcomes.append(
                    {
                        "source": source_id,
                        "role": role,
                        "classification": "no_source",
                        "reason": "value kind is not supported by this source profile",
                    }
                )
                continue
            if any(k in grounded for k in ("num", "min")):
                numerical_sources.append(grounded)
            raw = link.get("source_value")
            if profile["method"] != "formula" and (
                raw is None
                or normalize_value(raw, attribute["value_type"])
                != normalize_value(grounded, attribute["value_type"])
            ):
                classification, reason = (
                    "conflict",
                    "linked source value differs from the recorded fragment",
                )
            else:
                classification, reason = evaluate_profile(
                    profile["method"],
                    profile["params"],
                    value,
                    claim["value_kind"],
                    grounded or raw,
                    scope,
                )
                if classification == "source_match" and profile["method"] in (
                    "exact_number",
                    "source_range",
                    "approximate_point",
                ):

                    def digits(values):
                        return max(
                            max(0, -Decimal(v).as_tuple().exponent)
                            for k, v in values.items()
                            if k in ("num", "min", "max")
                        )

                    if digits(claim["value"]) > digits(grounded):
                        classification, reason = (
                            "precision_context",
                            "source does not support the asserted extra precision",
                        )
                if (
                    classification == "mismatch"
                    and profile["method"] in ("source_range", "exact_number")
                    and _precision_compatible(claim["value"], grounded)
                ):
                    classification, reason = (
                        "precision_context",
                        "compatible recorded rounding; not independent full precision proof",
                    )
        outcomes.append(
            {"source": source_id, "role": role, "classification": classification, "reason": reason}
        )
    classes = [o["classification"] for o in outcomes if o["role"] != "context"]
    if any(
        not _precision_compatible(a, b)
        for i, a in enumerate(numerical_sources)
        for b in numerical_sources[i + 1 :]
    ):
        classes.append("conflict")
        outcomes.append(
            {
                "source": None,
                "role": "supports",
                "classification": "conflict",
                "reason": "supporting source values conflict at their recorded precision",
            }
        )
    if "source_match" in classes and all(
        c in ("source_match", "precision_context") for c in classes
    ):
        outcome = "source_match"
    elif any(c in ("mismatch", "conflict") for c in classes):
        outcome = "mismatch"
    else:
        outcome = "no_source"
    return {
        "outcome": outcome,
        "reason": "; ".join(o["reason"] for o in outcomes) or "no evidence linked",
        "evidence": outcomes,
    }
