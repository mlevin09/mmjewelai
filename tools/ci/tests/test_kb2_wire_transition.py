"""Atomic exact-source extension preserves the primary transition and fail-closed routing."""

import copy
import functools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact

ROOT = Path(__file__).resolve().parents[3]
BASE = "4bc27fc1c4b9337e7033e0db31558c5241790ef1"
SOURCE = "5de29d16e54c4bfd4ee5a4a858874cbf122c88e6"
HISTORICAL_BASE = "23ebff2ca6bd732cd82d008ca095454d602d713f"
HISTORICAL = "ac5b35b419d63282537a0d7dc9be62825de0d290"
PATH = "apps/api/src/jewelai_api/conversation_openai.py"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())
BLOBS = functools.lru_cache(maxsize=None)(pr_impact.blob)


@pytest.fixture
def cached(monkeypatch):
    monkeypatch.setattr(pr_impact, "blob", BLOBS)


def test_both_reviewed_transitions_preserve_exact_historical_receipt(cached):
    old = json.loads(BLOBS(ROOT, BASE, "tools/ci/pr_routes.json"))
    additions = CONFIG["ownership"]["sources"][len(old["ownership"]["sources"]) :]
    owners = [
        m
        for m in additions
        if m["path"] == PATH and m["components"] == ["st01_openai_kb2_strict_wire"]
    ]
    assert len(owners) == 1
    owner = owners[0]
    assert owner["path"] == PATH
    assert owner["declarations"] == pr_impact.changes(ROOT, BASE, SOURCE, PATH)
    assert "*" not in owner["declarations"]
    assert owner["source_pair"] == [
        pr_impact.ast_hash(BLOBS(ROOT, rev, PATH)) for rev in (BASE, SOURCE)
    ]
    assert owner["components"] == ["st01_openai_kb2_strict_wire"]
    previous = pr_impact.active_surface(
        ROOT, [PATH], old, source_sha=HISTORICAL, merge_base=HISTORICAL_BASE
    )
    retained = pr_impact.active_surface(
        ROOT, [PATH], CONFIG, source_sha=HISTORICAL, merge_base=HISTORICAL_BASE
    )
    assert retained == previous and retained[2] == []
    variants, receipt, errors = pr_impact.active_surface(
        ROOT, [PATH], CONFIG, source_sha=SOURCE, merge_base=BASE
    )
    assert errors == [] and variants
    assert receipt["status"] == "VERIFIED_SOURCE"
    assert receipt["reviewed_transition"] == "st01-openai-kb2-strict-1.0.1"


@pytest.mark.parametrize(
    "kind", ["unlisted_head", "hybrid_head", "hybrid_base", "cross_transition", "superseded_head"]
)
def test_wrong_or_hybrid_vectors_never_activate_substitutions(cached, monkeypatch, kind):
    def changed(root, revision, path):
        value = BLOBS(root, revision, path)
        if kind == "superseded_head" and revision == SOURCE and path == "apps/api/pyproject.toml":
            return BLOBS(root, "4385fb6f0fe54df7e09ceec409a008521dfd325f", path)
        if kind == "unlisted_head" and revision == SOURCE and path == PATH:
            return value + "\ndef unreviewed_wire():\n    return True\n"
        if path == "apps/api/src/jewelai_api/semantic_kb2.py" and (
            kind == "hybrid_head"
            and revision == SOURCE
            or kind == "hybrid_base"
            and revision == BASE
        ):
            return BLOBS(root, HISTORICAL_BASE, path)
        return value

    monkeypatch.setattr(pr_impact, "blob", changed)
    variants, receipt, errors = pr_impact.active_surface(
        ROOT,
        [PATH],
        CONFIG,
        source_sha=SOURCE,
        merge_base=HISTORICAL_BASE if kind == "cross_transition" else BASE,
    )
    assert errors and receipt["status"] == "BLOCKED" and variants == {}
    assert receipt["component_substitutions"] == {}


def test_ambiguous_approval_blocks_instead_of_picking_one(cached):
    config = copy.deepcopy(CONFIG)
    approvals = config["ownership"]["active_surfaces"][0]["reviewed_transitions"]
    approvals.append(dict(approvals[0], id="duplicate-approval"))
    variants, receipt, errors = pr_impact.active_surface(
        ROOT, [PATH], config, source_sha=SOURCE, merge_base=BASE
    )
    assert "ambiguous_active_transition" in errors
    assert variants == {} and receipt["status"] == "BLOCKED"


def test_later_base_and_unrelated_ownership_are_not_frozen_or_implicitly_authorized(cached):
    _, receipt, errors = pr_impact.active_surface(
        ROOT, [PATH], CONFIG, source_sha=SOURCE, merge_base=SOURCE
    )
    assert not errors and receipt["phase"] == "POST_CUTOVER"
    unknown = "data/unreviewed_runtime.json"
    result = pr_impact.select(ROOT, [unknown], CONFIG, source_sha=SOURCE, merge_base=SOURCE)
    assert result["blocked_reasons"] == ["unowned_executable_or_resource:" + unknown]
    old = json.loads(BLOBS(ROOT, BASE, "tools/ci/pr_routes.json"))
    for key in ("sources", "resources"):
        assert CONFIG["ownership"][key][: len(old["ownership"][key])] == old["ownership"][key]
    for name, component in old["ownership"]["components"].items():
        assert CONFIG["ownership"]["components"][name] == component
