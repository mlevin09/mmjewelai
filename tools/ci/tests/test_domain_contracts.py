"""The Domain gate executes verified native coverage, never retired current writers."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import domain_contracts as gate

BASE = "a" * 40
HEAD = "b" * 40
TARGET = "packages/domain/tests/test_state_v1_2_neutral_groups.py"


def event(kind):
    if kind == "pull_request":
        return {"pull_request": {"base": {"ref": "jewelai-v2", "sha": BASE}, "head": {"sha": HEAD}}}
    return {"ref": "refs/heads/jewelai-v2", "before": BASE, "after": HEAD}


@pytest.mark.parametrize("kind", ["pull_request", "push"])
def test_exact_event_refs(kind):
    assert gate.event_refs(kind, event(kind)) == (BASE, HEAD)


@pytest.mark.parametrize("kind", ["pull_request", "push"])
def test_wrong_branch_and_missing_identity_fail_closed(kind):
    payload = event(kind)
    if kind == "pull_request":
        payload["pull_request"]["base"]["ref"] = "main"
    else:
        payload["ref"] = "refs/heads/main"
    with pytest.raises(ValueError, match="target_ref_mismatch"):
        gate.event_refs(kind, payload)
    payload = event(kind)
    if kind == "pull_request":
        payload["pull_request"]["head"]["sha"] = "0" * 40
    else:
        payload["after"] = "0" * 40
    with pytest.raises(ValueError, match="source_identity_missing"):
        gate.event_refs(kind, payload)


@pytest.fixture
def routing(tmp_path, monkeypatch):
    config = tmp_path / "tools/ci/pr_routes.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")
    marker = tmp_path / gate.KB2_MARKER
    marker.parent.mkdir(parents=True)
    marker.touch()
    manifest = {
        "blocked_reasons": [],
        "active_surface": {"status": "VERIFIED_SOURCE"},
        "suites": {"packages/domain": {"config": gate.DOMAIN_CONFIG, "targets": [TARGET]}},
    }
    monkeypatch.setattr(gate.subprocess, "check_output", lambda *a, **k: HEAD + "\n")
    monkeypatch.setattr(gate, "git_changes", lambda *a: (BASE, [TARGET]))
    monkeypatch.setattr(gate, "build_selection", lambda *a, **k: copy.deepcopy(manifest))
    validated = []
    monkeypatch.setattr(gate, "validate_selection", lambda m, r: validated.append(m))
    return tmp_path, manifest, validated


@pytest.mark.parametrize("kind", ["pull_request", "push"])
def test_current_routes_exact_validated_native_targets(routing, kind):
    root, manifest, validated = routing
    result, targets, mode = gate.selection(root, kind, event(kind))
    assert result == manifest and validated == [manifest]
    assert targets == [TARGET] and mode == "verified_current_domain"


def test_historical_tree_retains_complete_domain(routing):
    root, _, validated = routing
    (root / gate.KB2_MARKER).unlink()
    _, targets, mode = gate.selection(root, "push", event("push"))
    assert validated and targets == ["packages/domain/tests"]
    assert mode == "historical_complete_domain"


@pytest.mark.parametrize("failure", ["blocked", "unverified", "empty", "outside_domain"])
def test_unreviewed_or_empty_current_coverage_is_not_executed(routing, failure):
    root, manifest, _ = routing
    if failure == "blocked":
        manifest["blocked_reasons"] = ["unreviewed_active_surface_pin:example"]
    elif failure == "unverified":
        manifest["active_surface"] = {}
    elif failure == "empty":
        manifest["suites"] = {}
    else:
        manifest["suites"]["packages/domain"]["targets"] = ["apps/api/tests/test_example.py"]
    with pytest.raises(ValueError, match="domain_"):
        gate.selection(root, "push", event("push"))


def test_wrong_checkout_and_missing_history_abort_before_manifest(routing, monkeypatch):
    root, _, validated = routing
    monkeypatch.setattr(gate.subprocess, "check_output", lambda *a, **k: BASE)
    with pytest.raises(ValueError, match="checkout_ref_mismatch"):
        gate.selection(root, "push", event("push"))
    monkeypatch.setattr(gate.subprocess, "check_output", lambda *a, **k: HEAD)

    def missing(*args):
        raise subprocess.CalledProcessError(128, ["git", "merge-base"])

    monkeypatch.setattr(gate, "git_changes", missing)
    with pytest.raises(subprocess.CalledProcessError):
        gate.selection(root, "push", event("push"))
    assert validated == []


def test_cli_runs_native_pytest_only_after_validated_selection(tmp_path, monkeypatch):
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps(event("push")))
    output = tmp_path / "selection.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "domain_contracts.py",
            "--event-name",
            "push",
            "--event-path",
            str(payload),
            "--output",
            str(output),
        ],
    )
    monkeypatch.setattr(
        gate,
        "selection",
        lambda *a: ({"source_sha": HEAD, "merge_base": BASE}, [TARGET], "verified_current_domain"),
    )
    calls = []
    monkeypatch.setattr(gate.subprocess, "run", lambda command, **kw: calls.append((command, kw)))
    gate.main()
    assert calls == [
        (
            [sys.executable, "-m", "pytest", "-c", gate.DOMAIN_CONFIG, TARGET, "-q"],
            {"cwd": Path.cwd(), "check": True},
        )
    ]
    assert json.loads(output.read_text())["targets"] == [TARGET]
