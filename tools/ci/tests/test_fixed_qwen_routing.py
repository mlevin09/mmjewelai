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


def test_fixed_source_selects_guarded_postgres_and_keeps_full_gate():
    historical = "27f02000740b525dc8315feb54c5ff500578fa24"
    plan = pr_impact.select(ROOT, PATHS, CONFIG, source_sha=historical, merge_base=BASE)
    assert not plan["blocked_reasons"]
    assert plan["active_surface"]["reviewed_transition"] == "st01-st02-protected-fixed-qwen-1.0.0"
    targets = plan["suites"]["api"]["targets"]
    assert "apps/api/tests/test_llm_admin_control_postgres.py" in targets
    assert "apps/api/tests/test_llm_fixed.py" in targets
    assert plan["needs_database"] and plan["full_regression_required"]
    assert "llm_control" in plan["full_reasons"]


@pytest.mark.parametrize("module", PATHS[-3:])
def test_fixed_source_drift_blocks_substitutions(monkeypatch, module):
    historical = "27f02000740b525dc8315feb54c5ff500578fa24"

    def drift(root, revision, path):
        text = BLOBS(root, historical if revision == CURRENT else revision, path)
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
    assert {
        name: current_ownership["components"][name] for name in old_ownership["components"]
    } == (old_ownership["components"])
    old_surface = old_ownership["active_surfaces"][0]
    new_surface = current_ownership["active_surfaces"][0]
    assert new_surface["pins"] == old_surface["pins"]
    assert (
        new_surface["reviewed_transitions"][: len(old_surface["reviewed_transitions"])]
        == old_surface["reviewed_transitions"]
    )
    path = "apps/api/src/jewelai_api/app.py"
    args = {"source_sha": BASE, "merge_base": BASE}
    assert pr_impact.active_surface(ROOT, [path], CONFIG, **args) == pr_impact.active_surface(
        ROOT, [path], previous, **args
    )


def test_same_core_successor_preserves_old_and_new_proof_and_rejects_mixed_pins(monkeypatch):
    base = "3ab95b2d8eb7fdf536054bb384887fe12d6901f0"
    head = "2b43ea81baaed88dd31a5f5c0015d4ade4d1a2c5"
    changed = list(PATHS[-2:])
    for revision, expected in (
        (base, "st01-st02-protected-fixed-qwen-1.0.0"),
        (head, "st01-st02-retired-registry-fence-1.0.0"),
    ):
        _, receipt, errors = pr_impact.active_surface(
            ROOT, changed, CONFIG, source_sha=revision, merge_base=revision
        )
        assert not errors and receipt["reviewed_transition"] == expected

    result = pr_impact.select(ROOT, changed, CONFIG, source_sha=head, merge_base=base)
    assert not result["blocked_reasons"]
    assert result["needs_database"] and result["full_regression_required"]
    assert "apps/api/tests/test_llm_admin_control_postgres.py" in result["suites"]["api"]["targets"]

    def mixed(root, revision, path):
        if revision == head and path == changed[0]:
            return BLOBS(root, base, path)
        return BLOBS(root, revision, path)

    monkeypatch.setattr(pr_impact, "blob", mixed)
    for merge_base in (base, head):
        variants, receipt, errors = pr_impact.active_surface(
            ROOT, changed, CONFIG, source_sha=head, merge_base=merge_base
        )
        assert errors and not variants and receipt["status"] == "BLOCKED"


def test_operator_transport_diagnostic_owns_only_the_exact_get_boundary(source_tree, monkeypatch):
    base = "7f18da2f00fd0aa8c7f88ee66ec84492ec2d8cce"
    app = "apps/api/src/jewelai_api/app.py"
    result = pr_impact.select(ROOT, [app], CONFIG, source_sha=CURRENT, merge_base=base)
    assert not result["blocked_reasons"]
    assert (
        result["active_surface"]["reviewed_transition"]
        == "preprod-fixed-qwen-operator-transport-1.0.0"
    )
    targets = set(result["suites"]["api"]["targets"])
    assert "apps/api/tests/test_llm_admin_control.py::test_fixed_runtime_metadata" in targets
    metadata_test = (
        "apps/api/tests/test_llm_fixed.py"
        "::test_fixed_transport_proof_uses_only_authenticated_model_metadata"
    )
    assert metadata_test in targets
    assert result["needs_database"]  # Existing cross-component State safety guard.
    assert not result["full_regression_required"]
    assert all("::" in target for target in targets)

    def drift(root, revision, path):
        content = source_tree(root, revision, path)
        if revision == CURRENT and path == app:
            return content + "\nUNREVIEWED_CHANGE = True\n"
        return content

    monkeypatch.setattr(pr_impact, "blob", drift)
    modified = pr_impact.select(ROOT, [app], CONFIG, source_sha=CURRENT, merge_base=base)
    assert f"shared_declaration_contract_changed:{app}" in modified["blocked_reasons"]
