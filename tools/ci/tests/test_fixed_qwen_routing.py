"""Pin the fixed preprod transition without changing older routing decisions."""

import functools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact

ROOT = Path(__file__).resolve().parents[3]
BASE = "e16b8da5979b28c61d6317779ce0d32e79afc2b9"
CURRENT = "e" * 40
PATHS = (
    "apps/api/src/jewelai_api/app.py",
    "apps/api/src/jewelai_api/conversation_qwen.py",
    "apps/api/src/jewelai_api/llm_admin.py",
    "apps/api/src/jewelai_api/llm_fixed.py",
    "apps/api/src/jewelai_api/llm_fixed_release.py",
    "packages/persistence/src/jewelai_persistence/llm_control.py",
)
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())
BLOBS = functools.lru_cache(maxsize=None)(pr_impact.blob)


@pytest.fixture
def source_tree(monkeypatch):
    def source(root, revision, path):
        if revision == CURRENT:
            candidate = root / path
            return candidate.read_text() if candidate.exists() else ""
        return BLOBS(root, revision, path)

    monkeypatch.setattr(pr_impact, "blob", source)
    return source


def test_fixed_source_selects_guarded_postgres_and_keeps_full_gate(source_tree):
    plan = pr_impact.select(ROOT, PATHS, CONFIG, source_sha=CURRENT, merge_base=BASE)
    assert not plan["blocked_reasons"]
    assert plan["active_surface"]["reviewed_transition"] == "st01-st02-protected-fixed-qwen-1.0.0"
    targets = plan["suites"]["api"]["targets"]
    assert "apps/api/tests/test_llm_admin_control_postgres.py" in targets
    assert "apps/api/tests/test_llm_fixed.py" in targets
    assert plan["needs_database"] and plan["full_regression_required"]
    assert "llm_control" in plan["full_reasons"]


@pytest.mark.parametrize("module", PATHS[-3:])
def test_fixed_source_drift_blocks_substitutions(source_tree, monkeypatch, module):
    def drift(root, revision, path):
        text = source_tree(root, revision, path)
        if revision == CURRENT and path == module:
            text += "\nUNREVIEWED_CHANGE = True\n"
        return text

    monkeypatch.setattr(pr_impact, "blob", drift)
    variants, receipt, errors = pr_impact.active_surface(
        ROOT, PATHS, CONFIG, source_sha=CURRENT, merge_base=BASE
    )
    assert errors and receipt["status"] == "BLOCKED" and not variants


def test_fixed_source_preserves_prior_cutoff_and_historical_vectors(source_tree):
    previous = json.loads(BLOBS(ROOT, BASE, "tools/ci/pr_routes.json"))
    old_ownership, current_ownership = previous["ownership"], CONFIG["ownership"]
    for name in ("sources", "resources"):
        assert current_ownership[name][: len(old_ownership[name])] == old_ownership[name]
    assert current_ownership["components"] == old_ownership["components"]
    old_surface = old_ownership["active_surfaces"][0]
    new_surface = current_ownership["active_surfaces"][0]
    assert new_surface["pins"] == old_surface["pins"]
    assert new_surface["reviewed_transitions"][:-1] == old_surface["reviewed_transitions"]
    path = "apps/api/src/jewelai_api/app.py"
    args = {"source_sha": BASE, "merge_base": BASE}
    assert pr_impact.active_surface(ROOT, [path], CONFIG, **args) == pr_impact.active_surface(
        ROOT, [path], previous, **args
    )
