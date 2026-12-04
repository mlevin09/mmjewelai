#!/usr/bin/env python3
"""One opt-in, real preprod API journey; no fixtures, retries or provider configuration.

Use an existing authorized JEWELAI_BENCHMARK_TOKEN and explicit own synthetic IDs.
No mode means NOT_RUN, without reading credentials or contacting any service.
"""

import argparse
import copy
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx

ORIGIN = "https://api.preprod.jewellai.online"
PREPARATION_BASE_SHA = "4bc27fc1c4b9337e7033e0db31558c5241790ef1"
SHADE = "deep cornflower-blue"
INPUT_SHA256 = "3aa9f91a9e1cf886dd429780445068232a67cb1c5e1961e25e30e816a251d771"
ROOT = Path(__file__).resolve().parents[2]


class Failed(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Failed(code)


def allowed_origin(value):
    if value == ORIGIN:
        return value
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "http"
            and parsed.hostname == "127.0.0.1"
            and parsed.port is not None
            and 1 <= parsed.port <= 65535
            and value == f"http://127.0.0.1:{parsed.port}"
        ):
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Only exact preprod or http://127.0.0.1:<port> is allowed")


def record_target(args, report):
    require(
        isinstance(args.expected_sha, str)
        and re.fullmatch(r"[0-9a-f]{40}", args.expected_sha)
        and args.expected_sha != "0" * 40,
        "expected_tested_sha_required",
    )
    require(args.deployment_receipt is not None, "external_deployment_receipt_required")
    try:
        evidence = args.deployment_receipt.read_bytes()
    except OSError:
        raise Failed("external_deployment_receipt_unreadable") from None
    require(0 < len(evidence) <= 1048576, "external_deployment_receipt_invalid_size")
    report["expected_tested_sha"] = args.expected_sha
    report["external_deployment_receipt"] = {
        "sha256": hashlib.sha256(evidence).hexdigest(),
        "verification": "external_verification_required_not_attested_by_harness",
    }
    report["api_origin"] = args.api_origin


def verify_before_selection(before, after, canonical_revision, round_view):
    require(
        after["revision"] == before["revision"]
        and canonical_revision == before["revision"]
        and after["saved_details"] == before["saved_details"]
        and round_view["revision_id"] == before["revision"]["revision_id"],
        "write_before_send",
    )


def code(value):
    return (
        value if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", value) else None
    )


def diagnostic(receipt):
    evidence = receipt["evidence"]
    return {
        "meaning_origin": code(evidence.get("meaning_origin")),
        "meaning_failure_code": code(evidence.get("meaning_failure_code")),
        "reply_origin": code((receipt.get("delivered_reply") or {}).get("origin")),
        "reply_failure_code": code((receipt.get("delivered_reply") or {}).get("failure_code")),
        "candidate_reason_counts": dict(
            Counter(
                code(o.get("reason")) or "redacted_code" for o in evidence["candidate_outcomes"]
            )
        ),
        "candidate_outcome_counts": dict(
            Counter(
                o["outcome"]
                if o["outcome"] in {"SAVED", "KEPT", "UNRESOLVED", "NO_COMMIT"}
                else "redacted_code"
                for o in evidence["candidate_outcomes"]
            )
        ),
    }


def request(client, method, path, *, stage, body=None):
    try:
        response = (
            client.request(method, path, json=body)
            if body is not None
            else client.request(method, path)
        )
        require(response.status_code in {200, 201}, f"{stage}_http_{response.status_code}")
        return response.json()
    except (httpx.RequestError, ValueError):
        raise Failed(f"{stage}_transport_or_json") from None


def known(field):
    return (
        field.get("value")
        if isinstance(field, dict) and field.get("availability") == "value"
        else None
    )


def expected_design(design, color="white"):
    require(known(design.get("jewelry_type")) == "earrings", "earrings_not_saved")
    metal = design.get("metal", {})
    require(known(metal.get("material")) == "gold", "gold_not_saved")
    require(known(metal.get("color")) == color, "metal_color_not_saved")
    require(known(metal.get("purity")) == {"value": 18.0, "unit": "karat"}, "typed_18k_not_saved")
    groups = design.get("stone_groups", [])
    require(
        len(groups) == 3 and len({g["group_id"] for g in groups}) == 3,
        "three_distinct_groups_required",
    )
    indexed = {
        (known(g["stones"].get("material")), known(g["stones"].get("shape"))): g for g in groups
    }
    require(
        set(indexed) == {("sapphire", "oval"), ("diamond", "round"), ("diamond", "pear")},
        "stone_association_mismatch",
    )
    require(
        known(indexed[("diamond", "round")]["stones"].get("cut")) == "brilliant",
        "round_brilliant_not_saved",
    )
    require(
        known(indexed[("sapphire", "oval")]["stones"].get("color")) == SHADE,
        "exact_sapphire_shade_not_saved",
    )
    require(
        not design.get("side_stones")
        and all(v is None for v in design.get("center_stone", {}).values()),
        "invented_stone_placement",
    )
    require(
        all(
            g.get("quantity") is None
            and g["stones"].get("dimensions") is None
            and g["stones"].get("weight") is None
            for g in groups
        ),
        "invented_stone_count_or_measurement",
    )
    require(
        design.get("product", {}).get("overall_dimensions") is None, "invented_product_dimensions"
    )


def unchanged_except(before, after, target):
    expected = copy.deepcopy(before)
    cursor, source = expected, after
    parts = target.split(".")
    for part in parts[:-1]:
        cursor, source = cursor[part], source[part]
    cursor[parts[-1]] = source[parts[-1]]
    require(expected == after, "unrelated_design_changed")


def identity(metadata):
    llm, kb = metadata["llm"], metadata["knowledge"]
    require(metadata["persistence_backend"] == "postgresql", "postgresql_required")
    require(kb["status"] == "published_qualified_read", "published_kb2_required")
    return {
        "provider": llm["serving_provider"],
        "model": llm["serving_model"],
        "profile": llm["serving_profile"],
        "release_id": kb["verified_release_id"],
        "checksum": kb["verified_checksum"],
        "policy_revision_ids": kb["policy_revision_ids"],
        "validation_profile_revision_ids": kb["validation_profile_revision_ids"],
    }


def journey(client, args, report, headers):
    sid = str(args.session_id)
    path = f"/v1/sessions/{sid}/prompt-enrichment"

    def get(suffix, stage):
        return request(client, "GET", path + suffix, stage=stage)

    actual = identity(request(client, "GET", "/v1/admin/runtime", stage="runtime"))
    expected = {
        key: getattr(args, key)
        for key in ("provider", "model", "profile", "release_id", "checksum")
    }
    require(all(actual[k] == v and v for k, v in expected.items()), "runtime_pin_mismatch")
    require(
        actual["policy_revision_ids"] and actual["validation_profile_revision_ids"],
        "kb2_policy_profile_missing",
    )
    report["identities"] = actual
    session = request(client, "GET", f"/sessions/{sid}", stage="session")
    require(
        str(session["project_id"]) == str(args.project_id)
        and session["locale"] == "en"
        and session["role_id"] == "RR-C25",
        "synthetic_session_scope_mismatch",
    )
    revision = request(
        client,
        "GET",
        f"/sessions/{sid}/revisions/{session['current_revision_id']}",
        stage="initial_revision",
    )
    require(revision["revision"] == 1, "fresh_session_required")
    require(
        client.get(path + "/first-turn?turn_version=2.0.0").status_code == 404,
        "fresh_first_turn_receipt_required",
    )
    source = (ROOT / "apps/web/e2e/us01-browser.cjs").read_text()
    match = re.search(r'const PROFESSIONAL_REQUEST =\s*("(?:[^"\\]|\\.)*");', source)
    require(match is not None, "professional_request_source_missing")
    text = json.loads(match.group(1))
    require(
        hashlib.sha256(text.encode()).hexdigest() == INPUT_SHA256, "professional_request_changed"
    )
    report["input_sha256"] = INPUT_SHA256
    # Exactly one first-turn POST; never replay a failed/fallback first turn.
    first = request(
        client,
        "POST",
        path + "/first-turn",
        stage="first_turn",
        body={
            "schema_version": "2.0.0",
            "turn_id": str(uuid4()),
            "expected_revision_id": session["current_revision_id"],
            "original_text": text,
            "selections": [],
            "transcript": None,
        },
    )
    report["diagnostic"] = diagnostic(first)
    require(
        first["evidence"]["meaning_origin"] == "model"
        and first["delivery_status"] == "delivered"
        and (first.get("delivered_reply") or {}).get("origin") == "model"
        and any(o["outcome"] == "SAVED" for o in first["evidence"]["candidate_outcomes"]),
        "first_turn_fallback_or_zero_saved",
    )
    expected_design(first["current_revision"]["design"])
    runtime = first["evidence"]["model_runtime"]
    require(
        runtime["provider"] == actual["provider"]
        and runtime["model"] == actual["model"]
        and runtime["sampling"]["profile"] == actual["profile"],
        "retained_model_mismatch",
    )
    binding = first["evidence"]["knowledge_binding"]
    require(
        binding["release_id"] == actual["release_id"]
        and binding["manifest_checksum"] == actual["checksum"]
        and binding["policy_revision_ids"] == actual["policy_revision_ids"]
        and binding["validation_profile_revision_ids"] == actual["validation_profile_revision_ids"],
        "retained_kb2_mismatch",
    )
    require(get("/first-turn?turn_version=2.0.0", "first_read") == first, "first_read_mismatch")
    report["first_turn"] = "PASS_SERVER_VERIFIED_MODEL_REPLY_AND_STRUCTURED_STATE"

    def round_post(view, action, text="", option=None):
        result = request(
            client,
            "POST",
            path + "/clarification-round",
            stage="clarification",
            body={
                "schema_version": "1.0.0",
                "request_id": str(uuid4()),
                "expected_revision_id": view["revision_id"],
                "question_id": (view.get("question") or {}).get("id"),
                "action": action,
                "text": text,
                "option_id": option,
            },
        )
        require(
            result["delivery_status"] == "delivered"
            and (result.get("reply") or {}).get("origin") == "model",
            "clarification_fallback_or_pending",
        )
        return result

    view = get("/clarification-round", "clarification_read")
    admitted = round_post(view, "admit")
    require(
        admitted["revision_id"] == first["current_revision"]["revision_id"]
        and admitted["question"] is None,
        "irrelevant_initial_question_or_write",
    )
    before_uncertain = get("/state?workflow_version=4.0.0", "before_uncertain")
    # New explicit user concern: the original prompt does not justify a closure question.
    view = round_post(admitted, "send", "I haven't decided which closure to use.")
    question = view["question"]
    require(
        question is not None
        and question["target"] == "construction.earring.back_or_closure"
        and question["origin"] == "model",
        "relevant_closure_question_missing",
    )
    options = question["options"]
    selected = [o for o in options if o["id"].endswith(":screw_back")]
    require(
        len(selected) == 1 and len({o["id"] for o in options}) == len(options),
        "approved_screw_back_option_missing",
    )
    after_uncertain = get("/state?workflow_version=4.0.0", "after_uncertain")
    canonical_revision = request(
        client,
        "GET",
        f"/sessions/{sid}/revisions/{after_uncertain['revision']['revision_id']}",
        stage="before_send_revision",
    )
    verify_before_selection(
        before_uncertain,
        after_uncertain,
        canonical_revision,
        get("/clarification-round", "before_send"),
    )
    require(view["revision_id"] == before_uncertain["revision"]["revision_id"], "write_before_send")
    answered = round_post(view, "send", option=selected[0]["id"])
    require(
        answered["outcome"] == "APPLIED"
        and answered["state_changed"]
        and answered["question"] is None,
        "clarification_not_applied",
    )
    native = get("/state?workflow_version=4.0.0", "native_read")
    require(
        known(native["revision"]["design"]["construction"]["earring"]["back_or_closure"])
        == "screw_back",
        "closure_not_persisted",
    )
    expected_design(native["revision"]["design"])
    unchanged_except(
        first["current_revision"]["design"],
        native["revision"]["design"],
        "construction.earring.back_or_closure",
    )
    report["clarification"] = "PASS"
    before = native["revision"]["design"]
    require(native["capabilities"].get("correct"), "correction_capability_missing")
    result = request(
        client,
        "POST",
        path + "/corrections",
        stage="correction",
        body={
            "schema_version": "4.0.0",
            "request_id": str(uuid4()),
            "message_id": str(uuid4()),
            "expected_head": native["current_frame"],
            "source_mode": "inline-content/1.0.0",
            "content": "Change the metal color to yellow.",
        },
    )
    require(result["outcome"] == "APPLIED", "correction_not_applied")
    after = result["current_state"]
    expected_design(after["revision"]["design"], "yellow")
    unchanged_except(before, after["revision"]["design"], "metal.color")
    with httpx.Client(
        base_url=args.api_origin,
        headers=headers,
        timeout=65,
        follow_redirects=False,
        trust_env=False,
    ) as reload_client:
        reloaded = request(
            reload_client, "GET", path + "/state?workflow_version=4.0.0", stage="reload"
        )
        require(reloaded == after, "separate_authenticated_reload_mismatch")
        retained = request(
            reload_client,
            "GET",
            path + "/first-turn?turn_version=2.0.0",
            stage="retained_first_read",
        )
        require(
            retained["evidence"] == first["evidence"]
            and retained["delivered_reply"] == first["delivered_reply"],
            "first_receipt_changed",
        )
    require(
        identity(request(client, "GET", "/v1/admin/runtime", stage="runtime_after")) == actual,
        "runtime_changed",
    )
    report["correction_and_separate_reload"] = "PASS"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--diagnose", action="store_true")
    parser.add_argument("--api-origin", type=allowed_origin, default=ORIGIN)
    parser.add_argument("--expected-sha")
    parser.add_argument("--deployment-receipt", type=Path)
    parser.add_argument("--organization-id", type=UUID)
    parser.add_argument("--project-id", type=UUID)
    parser.add_argument("--session-id", type=UUID)
    parser.add_argument("--own-synthetic-session", action="store_true")
    for name in ("provider", "model", "profile", "release-id", "checksum"):
        parser.add_argument("--" + name)
    args = parser.parse_args()
    report = {
        "scenario": "ST01-ST02-real-api/1",
        "preparation_base_sha": PREPARATION_BASE_SHA,
        "status": "NOT_RUN",
    }
    if not (args.execute or args.diagnose):
        print(json.dumps(report))
        return
    try:
        require(
            args.own_synthetic_session and args.organization_id and args.session_id,
            "explicit_own_synthetic_scope_required",
        )
        require(
            not args.execute
            or args.project_id
            and all(
                getattr(args, k) for k in ("provider", "model", "profile", "release_id", "checksum")
            ),
            "execution_pins_and_project_required",
        )
        record_target(args, report)
        token = os.environ.get("JEWELAI_BENCHMARK_TOKEN", "")
        require(token and not any(c in token for c in "\r\n"), "authorized_bearer_missing")
        headers = {
            "Authorization": "Bearer " + token,
            "X-Organization-ID": str(args.organization_id),
        }
        report["status"] = "LIVE_API_ATTEMPT"
        with httpx.Client(
            base_url=args.api_origin,
            headers=headers,
            timeout=65,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            if args.diagnose:
                body = request(
                    client,
                    "GET",
                    f"/v1/sessions/{args.session_id}/prompt-enrichment/first-turn?turn_version=2.0.0",
                    stage="diagnostic",
                )
                report["diagnostic"] = diagnostic(body)
                report["status"] = "READ_ONLY_DIAGNOSTIC"
            else:
                journey(client, args, report, headers)
                report["status"] = "PASS_API_ONLY"
    except Failed as exc:
        report["status"], report["failure_code"] = (
            "BLOCKED_NOT_RUN" if report["status"] == "NOT_RUN" else "FAIL_CLOSED",
            str(exc),
        )
    except httpx.RequestError:
        report["status"], report["failure_code"] = "FAIL_CLOSED", "api_transport_unavailable"
    except (KeyError, TypeError, ValueError):
        report["status"], report["failure_code"] = "FAIL_CLOSED", "unexpected_api_contract"
    print(json.dumps(report, sort_keys=True))
    if report["status"] in {"FAIL_CLOSED", "BLOCKED_NOT_RUN"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
