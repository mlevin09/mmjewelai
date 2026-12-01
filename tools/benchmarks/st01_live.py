#!/usr/bin/env python3
"""Real authorized HTTP benchmark, never loads fixtures or replaces model/DB code.

JEWELAI_BENCHMARK_TOKEN must be an existing authorized platform operator bearer.
Run against a reviewed preprod revision with --execute; creates a uniquely named
synthetic tenant/project and four sessions. History is retained, not deleted.
KB2 logs are read via gcloud (read-only) or --knowledge-logs exported JSON. No
provider credential is needed on this machine. Missing evidence fails closed.
"""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

CASES = (
    ("ru-positive", "ru", "Хочу элегантные серьги из белого золота с двумя сапфирами", True),
    ("en-positive", "en", "I want elegant white gold earrings with two sapphires", True),
    ("ru-question", "ru", "Подойдут ли серьги из белого золота с двумя сапфирами?", False),
    ("en-question", "en", "Would white gold earrings with two sapphires work?", False),
)


class Blocked(Exception):
    pass


def api(client, method, path, **kwargs):
    try:
        response = client.request(method, path, **kwargs)
        if response.status_code not in {200, 201, 204}:
            raise Blocked(f"http_{response.status_code}:{method}:{path.split('?')[0]}")
        return response.json() if response.status_code != 204 else None
    except httpx.RequestError:
        raise Blocked("api_transport_unavailable") from None


def known(value):
    return value.get("value") if isinstance(value, dict) else None


def assess(body, positive):
    evidence = body["evidence"]
    design = body["current_revision"]["design"]
    facts = {
        "jewelry_type": known(design.get("jewelry_type")),
        "metal.material": known(design.get("metal", {}).get("material")),
        "metal.color": known(design.get("metal", {}).get("color")),
    }
    expected = {"jewelry_type": "earrings", "metal.material": "gold", "metal.color": "white"}
    false_facts = {
        key: value
        for key, value in facts.items()
        if value is not None and (not positive or value != expected[key])
    }
    # Source-only stone/count may not become center/side/component allocations.
    allocated = bool(design.get("side_stones")) or any(
        value is not None for value in design.get("center_stone", {}).values()
    )
    if allocated:
        false_facts["stone_allocation"] = True
    observations = evidence["observations"]
    retained = evidence.get("knowledge_binding") or {}
    # This is the verified retained semantic/parametric/Dictionary release,
    # separate from the qualified PostgreSQL KB2 claims proved via cloud logs.
    retained_valid = (
        retained.get("knowledge_contract_version") == "1.1.0"
        and bool(retained.get("package_id"))
        and bool(retained.get("artifact_version"))
        and all(
            isinstance(retained.get(key), str) and len(retained[key]) == 64
            for key in ("runtime_sha256", "validation_report_sha256", "source_sha256")
        )
    )
    checks = {
        "actual_interpretation": evidence["meaning_origin"] == "model",
        "natural_model_reply": body["delivered_reply"]["origin"] == "model",
        "expected_state": facts == expected if positive else not any(facts.values()),
        "no_false_facts": not false_facts,
        "sapphire_source": any(
            o["kind"] == "stone" and o["normalized_values"] == ["sapphire"] for o in observations
        ),
        "quantity_source": any(o["kind"] == "count" and o["count"] == 2 for o in observations),
        "unknown_allocation": all(
            o["attachment"] is None and o["quantity_scope"] is None for o in observations
        ),
        "parser_evidence": bool(evidence.get("parsed")),
        "retained_knowledge_11_bound": retained_valid,
        "matrix_evidence": bool(evidence.get("matrix")),
        "delivered": body["delivery_status"] == "delivered",
    }
    if not positive:
        checks["question_not_committed"] = evidence["parent_hash"] == evidence["result_hash"]
    return {
        "checks": checks,
        "verified_facts": facts,
        "retained_knowledge": {
            k: retained.get(k)
            for k in ("package_id", "artifact_version", "runtime_sha256", "source_sha256")
        },
        "false_facts": false_facts,
        "source_observations": [
            {
                k: o[k]
                for k in ("kind", "normalized_values", "count", "attachment", "quantity_scope")
            }
            for o in observations
        ],
        "arbitration": evidence["arbitration"],
        "model_runtime": evidence["model_runtime"],
        "input_hash": body["input_hash"],
        "reply": body["delivered_reply"],
        "message_id": evidence["message_id"],
    }


def knowledge_events(args, messages):
    if args.knowledge_logs:
        logs = json.loads(Path(args.knowledge_logs).read_text())
    else:
        # IDs come only from the newly created synthetic sessions, never arbitrary queries.
        expression = " OR ".join(f'jsonPayload.message_id="{m}"' for m in messages)
        query = (
            'resource.type="cloud_run_revision" AND '
            'jsonPayload.event="first_turn_knowledge_read" AND (' + expression + ")"
        )
        try:
            result = subprocess.run(
                [
                    "gcloud",
                    "logging",
                    "read",
                    query,
                    "--project",
                    args.project,
                    "--freshness=1h",
                    "--limit=100",
                    "--format=json",
                    "--quiet",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise Blocked("knowledge_log_access_unavailable") from None
        if result.returncode:
            raise Blocked("knowledge_log_access_unavailable")
        logs = json.loads(result.stdout)
    # Only safe diagnostic fields; discard full log/labels/request metadata.
    return [entry.get("jsonPayload", entry) for entry in logs]


def run(args):
    started = time.perf_counter()
    receipt = {
        "benchmark": "US-01-real-http/1",
        "started_at": datetime.now(UTC).isoformat(),
        "mode": "real_api",
        "status": "BLOCKED",
        "cases": [],
        "failures": [],
    }
    target = urlsplit(args.api_origin)
    if (
        target.scheme != "https"
        or target.path not in {"", "/"}
        or target.username
        or target.query
        or target.fragment
    ):
        raise ValueError("Exact HTTPS API origin required")
    try:
        try:
            socket.getaddrinfo(target.hostname, 443)
            receipt["dns"] = "resolved"
        except OSError:
            receipt["dns"] = "unavailable"
            receipt["failures"].append("api_dns_unavailable")
        token = os.getenv("JEWELAI_BENCHMARK_TOKEN", "")
        if not token or any(c in token for c in "\r\n"):
            receipt["failures"].append("authorized_platform_bearer_missing")
        if receipt["failures"]:
            return receipt
        with httpx.Client(
            base_url=args.api_origin,
            headers={"Authorization": "Bearer " + token},
            timeout=65,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            metadata = api(client, "GET", "/v1/admin/runtime")
            receipt["runtime_before"] = metadata
            llm, kb = metadata["llm"], metadata["knowledge"]
            if metadata["persistence_backend"] != "postgresql":
                raise Blocked("real_postgresql_required")
            if not llm.get("serving_model") or not llm.get("serving_profile"):
                raise Blocked("serving_llm_unverified")
            if kb["status"] != "published_qualified_read" or not kb.get("verified_checksum"):
                raise Blocked("published_kb2_unverified")
            if not args.execute:
                receipt["status"] = "PREFLIGHT_ONLY"
                return receipt
            label = "st01-synthetic-" + str(uuid4())
            org = api(client, "POST", "/organizations", json={"name": label})["organization_id"]
            project = api(client, "POST", f"/organizations/{org}/projects", json={"name": label})[
                "project_id"
            ]
            receipt["disposable_tenant"] = org
            client.headers["X-Organization-ID"] = org
            for case_id, locale, text, positive in CASES:
                case_start = time.perf_counter()
                case = {"case": case_id, "input": text}
                receipt["cases"].append(case)
                try:
                    session = api(
                        client,
                        "POST",
                        f"/projects/{project}/sessions",
                        json={"role_id": "RR-C25", "locale": locale},
                    )
                    sid = session["session_id"]
                    case["session_id"] = sid
                    request = {
                        "schema_version": "2.0.0",
                        "turn_id": str(uuid4()),
                        "expected_revision_id": session["current_revision_id"],
                        "original_text": text,
                        "selections": [],
                        "transcript": None,
                    }
                    path = f"/v1/sessions/{sid}/prompt-enrichment/first-turn"
                    turn_start = time.perf_counter()
                    body = api(client, "POST", path, json=request)
                    case["turn_total_ms"] = round((time.perf_counter() - turn_start) * 1000, 3)
                    case.update(assess(body, positive))
                    replay = api(client, "POST", path, json=request)
                    # Fresh client connection; server restart itself requires release authorization.
                    with httpx.Client(
                        base_url=args.api_origin,
                        headers=dict(client.headers),
                        timeout=65,
                        follow_redirects=False,
                        trust_env=False,
                    ) as reload_client:
                        reload = api(reload_client, "GET", path + "?turn_version=2.0.0")
                    case["checks"]["replay_reload_identical"] = replay == body == reload
                    actual = case["model_runtime"]
                    case["checks"]["same_selected_model"] = (
                        actual["provider"] == llm["serving_provider"]
                        and actual["model"] == llm["serving_model"]
                        and actual["sampling"]["profile"] == llm["serving_profile"]
                    )
                except (Blocked, KeyError, TypeError, ValueError) as exc:
                    case["failure"] = (
                        str(exc) if isinstance(exc, Blocked) else "unexpected_api_contract"
                    )
                case["full_flow_total_ms"] = round((time.perf_counter() - case_start) * 1000, 3)
            messages = [c["message_id"] for c in receipt["cases"] if "message_id" in c]
            events = knowledge_events(args, messages) if messages else []
            for case in receipt["cases"]:
                matched = [
                    e
                    for e in events
                    if e.get("message_id") == case.get("message_id")
                    and e.get("event") == "first_turn_knowledge_read"
                ]
                proof = matched[0] if len(matched) == 1 else {}
                case["knowledge"] = {k: proof.get(k) for k in ("release_id", "checksum", "sources")}
                claims = [c for s in proof.get("sources", []) for c in s.get("claims", [])]
                case.setdefault("checks", {})["real_kb2_claim_evidence"] = (
                    proof.get("release_id") == kb["verified_release_id"]
                    and proof.get("checksum") == kb["verified_checksum"]
                    and bool(claims)
                    and all(
                        c.get("claim_id")
                        and c.get("revision_id")
                        and c.get("evidence_revision_ids")
                        for c in claims
                    )
                )
            after = api(client, "GET", "/v1/admin/runtime")
            receipt["runtime_after"] = after
            receipt["stable_runtime"] = after == metadata
            receipt["status"] = (
                "PASS"
                if receipt["stable_runtime"]
                and all(
                    not c.get("failure") and all(c["checks"].values()) for c in receipt["cases"]
                )
                else "FAIL"
            )
    except (Blocked, KeyError, TypeError, ValueError) as exc:
        receipt["failures"].append(
            str(exc) if isinstance(exc, Blocked) else "unexpected_api_contract"
        )
    finally:
        receipt["true_total_ms"] = round((time.perf_counter() - started) * 1000, 3)
        receipt["benchmark_script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-origin", required=True)
    parser.add_argument("--project", default="mmjewellai-preprod")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--knowledge-logs")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = run(args)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "status": result["status"],
                "failures": result["failures"],
                "case_count": len(result["cases"]),
                "output": args.output,
            }
        )
    )
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
