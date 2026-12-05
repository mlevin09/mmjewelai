"""Exact cutoff/historical/hybrid CI guards; no model calls or parameter outcomes."""

import functools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact

ROOT = Path(__file__).resolve().parents[3]
BASE = "6a0c8c60c53ab1d955ef6f70148aff7f6b8128ff"
CUT = "f" * 40  # Explicit local source-tree test, never a runtime attestation.
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())
NATIVE = functools.lru_cache(maxsize=None)(pr_impact.blob)
PATH = "apps/api/src/jewelai_api/conversation_profiles.py"


@pytest.fixture
def local(monkeypatch):
    def source(root, revision, path):
        if revision == CUT:
            p = root / path
            return p.read_text() if p.exists() else ""
        return NATIVE(root, revision, path)

    monkeypatch.setattr(pr_impact, "blob", source)
    return source


def test_cutoff_exact_source_and_later_base_keep_real_guards(local):
    accepted = "e16b8da5979b28c61d6317779ce0d32e79afc2b9"
    for base in (BASE, accepted):
        variants, receipt, errors = pr_impact.active_surface(
            ROOT, [PATH], CONFIG, source_sha=accepted, merge_base=base
        )
        assert not errors and receipt["status"] == "VERIFIED_SOURCE"
        assert receipt["reviewed_transition"] == "pe-internal-text-source-cutoff-1.0.0"
        assert len(receipt["source_pairs"]) == 84  # original79 + exact5 control boundaries
        current = {t for v in variants.values() for g in v["coverage"] for t in g["tests"]}
        assert not any("test_gpt4o_" in t or "::test_openai_wire_" in t for t in current)
        assert any("test_external_profiles_rejected" in t for t in current)
        assert any("test_retired_wire_source_is_immutable" in t for t in current)


def test_cutoff_additional_control_pin_or_core_drift_blocks_all_substitutions(local, monkeypatch):
    accepted = "e16b8da5979b28c61d6317779ce0d32e79afc2b9"
    for path in (PATH, "apps/api/src/jewelai_api/semantic_kb2.py"):

        def drift(root, revision, filename, changed=path):
            value = local(root, revision, filename)
            if revision == accepted and filename == changed:
                value += "\ndef unreviewed_change():\n    return True\n"
            return value

        monkeypatch.setattr(pr_impact, "blob", drift)
        variants, receipt, errors = pr_impact.active_surface(
            ROOT, [PATH], CONFIG, source_sha=accepted, merge_base=BASE
        )
        assert errors and not variants and receipt["status"] == "BLOCKED"
        assert receipt["component_substitutions"] == {}


def test_cutoff_preserves_previous_reviewed_receipts_exactly(local):
    old = json.loads(NATIVE(ROOT, BASE, "tools/ci/pr_routes.json"))
    for source, base in (
        ("ac5b35b419d63282537a0d7dc9be62825de0d290", "23ebff2ca6bd732cd82d008ca095454d602d713f"),
        ("5de29d16e54c4bfd4ee5a4a858874cbf122c88e6", "4bc27fc1c4b9337e7033e0db31558c5241790ef1"),
    ):
        args = dict(source_sha=source, merge_base=base)
        path = "apps/api/src/jewelai_api/semantic_kb2.py"
        previous = pr_impact.active_surface(ROOT, [path], old, **args)
        current = pr_impact.active_surface(ROOT, [path], CONFIG, **args)
        assert current == previous and current[2] == []
    for key in ("sources", "resources"):
        assert CONFIG["ownership"][key][: len(old["ownership"][key])] == old["ownership"][key]
    for name, value in old["ownership"]["components"].items():
        assert CONFIG["ownership"]["components"][name] == value
