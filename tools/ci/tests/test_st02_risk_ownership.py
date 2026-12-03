"""Exact ST-02 ownership adds coverage without authorizing unrelated source drift."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact
import pr_selection

ROOT = Path(__file__).resolve().parents[3]
BASE = "df4651f7dfc007c82f39b6b910409f1687c38477"
# Use an immutable ancestor of the release branch, never a developer-only Git object.
SUBJECT = "49ef2a71fc1bcba1a00076a4c43480a24d765d17"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())


def selection(config=CONFIG, paths=None):
    if paths is None:
        _, paths = pr_selection.git_changes(ROOT, BASE, SUBJECT)
    return pr_selection.build_selection(ROOT, paths, config, source_sha=SUBJECT, merge_base=BASE)


def test_exact_st02_candidate_has_complete_owners_and_preserved_baseline():
    subprocess.run(["git", "merge-base", "--is-ancestor", SUBJECT, "HEAD"], cwd=ROOT, check=True)
    result = selection()
    assert result["blocked_reasons"] == []
    assert result["needs_database"] and result["full_regression_required"]
    assert {
        "bootstrap",
        "authorization",
        "state_safety",
        "llm_control",
        "st02_adjacent_composition",
        "st02_clarification_round",
    } <= set(result["buckets"])
    targets = {t for suite in result["suites"].values() for t in suite["targets"]}
    assert {
        "apps/api/tests/test_st02_round.py",
        "apps/api/tests/test_st02_reuse.py",
        "apps/api/tests/test_st02_round_postgres.py",
        "apps/api/tests/test_st02_cutoff.py",
    } <= targets
    assert "apps/api/tests" not in targets
    component = CONFIG["ownership"]["components"]["st02_clarification_round"]
    assert set(component["tests"]) == {
        t for group in component["risk_coverage"].values() for t in group
    }
    for tests in component["risk_coverage"].values():
        assert tests
    historical = json.loads(pr_impact.blob(ROOT, BASE, "tools/ci/pr_routes.json"))
    for kind in ("sources", "resources"):
        assert (
            CONFIG["ownership"][kind][: len(historical["ownership"][kind])]
            == historical["ownership"][kind]
        )
    for name, spec in historical["ownership"]["components"].items():
        assert CONFIG["ownership"]["components"][name] == spec
    for key in set(historical) - {"ownership"}:
        assert CONFIG[key] == historical[key]


@pytest.mark.parametrize(
    "path",
    [
        "apps/api/src/jewelai_api/app.py",
        "apps/api/src/jewelai_api/settings.py",
        "apps/api/src/jewelai_api/llm_admin.py",
        "apps/api/src/jewelai_api/conversation_qwen.py",
        "apps/api/src/jewelai_api/conversation_openai.py",
        "apps/api/src/jewelai_api/clarification_round.py",
        "packages/persistence/src/jewelai_persistence/models.py",
        "packages/persistence/src/jewelai_persistence/clarification_rounds.py",
        "packages/persistence/migrations/versions/0026_clarification_round.py",
    ],
)
def test_later_unreviewed_source_does_not_inherit_st02_pair(monkeypatch, path):
    native = pr_impact.blob

    def drift(root, revision, filename):
        source = native(root, revision, filename)
        if revision == SUBJECT and filename == path:
            source += "\ndef unreviewed_extra_authority():\n    return True\n"
        return source

    monkeypatch.setattr(pr_impact, "blob", drift)
    assert (
        "shared_declaration_contract_changed:" + path in selection(paths=[path])["blocked_reasons"]
    )


def test_unknown_resource_and_missing_component_registration_fail_closed():
    assert selection(paths=["data/candidates/st02/unreviewed/catalog.json"])["blocked_reasons"]
    without = json.loads(json.dumps(CONFIG))
    without["ownership"]["sources"] = [
        m
        for m in without["ownership"]["sources"]
        if m["path"] != "apps/api/src/jewelai_api/clarification_policy.py"
    ]
    assert selection(config=without, paths=["apps/api/src/jewelai_api/clarification_policy.py"])[
        "blocked_reasons"
    ]


def test_st02_pair_narrowing_preserves_all_direct_and_adjacent_risks(monkeypatch):
    old = json.loads(pr_impact.blob(ROOT, SUBJECT, "tools/ci/pr_routes.json"))
    # No base/historical component or routing policy is rewritten.
    assert CONFIG["ownership"]["components"] == {
        **old["ownership"]["components"],
        "st02_adjacent_composition": CONFIG["ownership"]["components"]["st02_adjacent_composition"],
        "st02_admission_interpretation": CONFIG["ownership"]["components"][
            "st02_admission_interpretation"
        ],
    }
    prefix = CONFIG["ownership"]["sources"][: len(old["ownership"]["sources"])]
    for before, after in zip(old["ownership"]["sources"], prefix, strict=True):
        if "st02_clarification_round" in before["components"]:
            assert {k: v for k, v in before.items() if k != "components"} == {
                k: v for k, v in after.items() if k != "components"
            }
        else:
            assert before == after
    for key in ("resources", "test_support", "support_contract"):
        assert CONFIG["ownership"][key] == old["ownership"][key]
    result = selection()
    targets = {t for suite in result["suites"].values() for t in suite["targets"]}

    def covered(t):
        return any(t == chosen or t.startswith(chosen + "::") for chosen in targets)

    for t in old["ownership"]["components"]["st02_clarification_round"]["tests"]:
        assert covered(t), t
    assert covered(
        "apps/api/tests/test_llm_admin_control_postgres.py::test_llm_postgres_lifecycle_migration_and_immutable_audit"
    )
    assert "apps/api/tests/test_knowledge_kb_corpus_postgres.py" not in targets
    assert "apps/api/tests/test_f04_postgres.py" not in targets
    assert "apps/api/tests/test_first_turn_postgres.py" not in targets
    assert result["full_regression_required"] and result["needs_database"]

    # New-base follow-up is separately pinned; no old pair or broad owner is replaced.
    live = "9401affa0d4a89da198ead2890011535eb02d658"
    additions = CONFIG["ownership"]["sources"][len(old["ownership"]["sources"]) :]
    expected = {
        "apps/api/src/jewelai_api/clarification_round.py": ["ClarificationRounds.post"],
        "apps/api/src/jewelai_api/conversation_qwen.py": ["QwenConversationAdapter._request"],
    }
    assert len(additions) == len(expected)
    for entry in additions:
        path = entry["path"]
        assert entry["declarations"] == expected[path]
        assert entry["source_pair"] == [
            pr_impact.ast_hash(pr_impact.blob(ROOT, live, path)),
            pr_impact.ast_hash((ROOT / path).read_text()),
        ]
        assert entry["components"] == ["st02_admission_interpretation"]
    native = pr_impact.blob
    subject = "1" * 40

    def candidate_blob(root, revision, path):
        return (ROOT / path).read_text() if revision == subject else native(root, revision, path)

    monkeypatch.setattr(pr_impact, "blob", candidate_blob)
    selected = pr_selection.build_selection(
        ROOT, list(expected), CONFIG, source_sha=subject, merge_base=live
    )
    assert selected["blocked_reasons"] == []
    assert "st02_admission_interpretation" in selected["buckets"]

    def drift(root, revision, path):
        return candidate_blob(root, revision, path) + (
            "\ndef unrelated():\n    return True\n" if revision == subject else ""
        )

    monkeypatch.setattr(pr_impact, "blob", drift)
    blocked = pr_selection.build_selection(
        ROOT, list(expected), CONFIG, source_sha=subject, merge_base=live
    )
    assert all(
        "shared_declaration_contract_changed:" + p in blocked["blocked_reasons"] for p in expected
    )
