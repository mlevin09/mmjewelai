"""Exact KB2 cutover ownership supplements, never erases, historical coverage."""

import copy
import functools
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact

ROOT = Path(__file__).resolve().parents[3]
BASE = "23ebff2ca6bd732cd82d008ca095454d602d713f"
PRODUCT = "08f366a6805b73f73e3a0fc89d347a35c8465133"
PINNED_PRODUCT = "ac5b35b419d63282537a0d7dc9be62825de0d290"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())


@pytest.fixture
def cached_blobs(monkeypatch):
    cached = functools.lru_cache(maxsize=None)(pr_impact.blob)
    monkeypatch.setattr(pr_impact, "blob", cached)
    return cached


def test_cutover_preserves_historical_prefixes_components_and_gates(cached_blobs):
    old = json.loads(cached_blobs(ROOT, PRODUCT, "tools/ci/pr_routes.json"))
    for key in ("sources", "resources"):
        assert CONFIG["ownership"][key][: len(old["ownership"][key])] == old["ownership"][key]
    for name, component in old["ownership"]["components"].items():
        assert CONFIG["ownership"]["components"][name] == component
    for path, contract in old["ownership"]["test_support"].items():
        current = CONFIG["ownership"]["test_support"][path]
        for key, value in contract.items():
            if key == "additional_source_pairs":
                assert current[key][: len(value)] == value
            else:
                assert current[key] == value
    assert {k: v for k, v in CONFIG.items() if k != "ownership"} == {
        k: v for k, v in old.items() if k != "ownership"
    }


def test_cutover_exact_declarations_and_fixture_pairs_are_owned(cached_blobs):
    old = json.loads(cached_blobs(ROOT, PRODUCT, "tools/ci/pr_routes.json"))
    additions = CONFIG["ownership"]["sources"][len(old["ownership"]["sources"]) :]
    # This invariant owns the original cutover's ten exact pairs. Later reviewed
    # transitions have independent guards; none may replace or alter this set.
    additions = [
        owner
        for owner in additions
        if owner.get("source_pair")
        == [pr_impact.ast_hash(cached_blobs(ROOT, rev, owner["path"])) for rev in (BASE, PRODUCT)]
    ]
    assert len(additions) == 10
    for owner in additions:
        assert owner["declarations"] == pr_impact.changes(ROOT, BASE, PRODUCT, owner["path"])
        assert "*" not in owner["declarations"]
        assert owner["source_pair"] == [
            pr_impact.ast_hash(cached_blobs(ROOT, rev, owner["path"])) for rev in (BASE, PRODUCT)
        ]
        selected = pr_impact.select(
            ROOT, [owner["path"]], CONFIG, source_sha=PINNED_PRODUCT, merge_base=BASE
        )
        assert selected["blocked_reasons"] == []
        # The current selector intentionally still holds historical safety nodes.
        assert "state_safety" in selected["buckets"]
    for name in ("first_turn_kb_fixtures", "kb2_story_fixtures", "kb2_http_support"):
        path = f"apps/api/tests/{name}.py"
        assert (
            pr_impact.test_changes(ROOT, BASE, PRODUCT, path, CONFIG["ownership"]["test_support"])[
                2
            ]
            == []
        )


def test_cutover_later_source_and_fixture_drift_are_rejected(cached_blobs, monkeypatch):
    path = "apps/api/src/jewelai_api/kb2_continuation.py"

    def future(root, revision, filename):
        source = cached_blobs(root, revision, filename)
        return (
            source + "\ndef unexpected_write():\n return True\n" if revision == PRODUCT else source
        )

    monkeypatch.setattr(pr_impact, "blob", future)
    result = pr_impact.select(ROOT, [path], CONFIG, source_sha=PRODUCT, merge_base=BASE)
    assert f"shared_declaration_contract_changed:{path}" in result["blocked_reasons"]
    assert f"unowned_declaration:{path}:unexpected_write" in result["blocked_reasons"]
    fixture = "apps/api/tests/kb2_http_support.py"
    assert pr_impact.test_changes(
        ROOT, BASE, PRODUCT, fixture, CONFIG["ownership"]["test_support"]
    )[2] == ["unreviewed_shared_test_support:" + fixture]
    unknown = "specs/first-turn/unknown-runtime-contract.json"
    unknown_result = pr_impact.select(ROOT, [unknown], CONFIG, source_sha=PRODUCT, merge_base=BASE)
    assert "unowned_executable_or_resource:" + unknown in unknown_result["blocked_reasons"]
    # The simulated future() mutates every HEAD blob, including pinned runtime
    # and governed resources. Both boundaries must remain fail-closed.
    assert unknown_result["active_surface"]["status"] == "BLOCKED"
    assert not unknown_result["active_surface"]["component_substitutions"]
    assert any(
        reason.startswith("unreviewed_active_surface_pin:")
        for reason in unknown_result["blocked_reasons"]
    )


def test_cutover_keeps_original_baseline_selection(cached_blobs):
    old = json.loads(cached_blobs(ROOT, PRODUCT, "tools/ci/pr_routes.json"))
    ancestor = "df4651f7dfc007c82f39b6b910409f1687c38477"
    paths = subprocess.check_output(
        ["git", "diff", "--name-only", ancestor, BASE], cwd=ROOT, text=True
    ).splitlines()
    results = []
    for config in (old, CONFIG):
        result = pr_impact.select(ROOT, paths, config, source_sha=BASE, merge_base=ancestor)
        result = copy.deepcopy(result)
        for key in ("config_sha256", "content_sha256"):
            result.pop(key)
        results.append(result)
    assert results[0] == results[1]
