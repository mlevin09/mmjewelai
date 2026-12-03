"""PR222 exact reply-composition ownership and fail-closed future edits."""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact
import pr_selection

ROOT = Path(__file__).resolve().parents[3]
BASE = "df4651f7dfc007c82f39b6b910409f1687c38477"
SUBJECT = "e2418a6434df6ee74c2d7054a793a945036f2487"
TARGET = "9401affa0d4a89da198ead2890011535eb02d658"
SOURCE = "apps/api/src/jewelai_api/natural_turn.py"
TESTS = "apps/api/tests/test_us01_professional_regression.py"
OWNER = "us01_reply_product_composition"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())


@pytest.mark.parametrize("paths", [[SOURCE], [TESTS], [SOURCE, TESTS]])
def test_exact_reply_pair_owns_native_positive_negative_and_state_safety(paths):
    # Source-only selection must own the regressions without relying on test edits.
    result = pr_selection.build_selection(ROOT, paths, CONFIG, source_sha=SUBJECT, merge_base=BASE)
    assert result["blocked_reasons"] == []
    targets = {t for suite in result["suites"].values() for t in suite["targets"]}
    assert TESTS in targets  # Complete module, including every RU/EN and safe/unsafe case.
    assert set(CONFIG["ownership"]["components"]["state_safety"]["tests"]) <= targets
    assert result["needs_database"] and result["full_regression_required"]
    if SOURCE in paths:
        assert result["impact_evidence"][SOURCE]["changed"] == ["checked_reply"]
        assert set(CONFIG["ownership"]["components"]["us01_semantic_turn"]["tests"]) <= targets
    if TESTS in paths:
        assert set(result["impact_evidence"][TESTS]["targets"]) == {
            TESTS + "::test_reported_product_composition_keeps_stone_claims_separate",
            TESTS + "::test_source_composition_model_delivery_and_professional_creation_reload",
        }
        assert set(result["impact_evidence"][TESTS]["contracts"]) == {OWNER, "state_safety"}
    assert "packages/domain/tests" not in targets and "apps/api/tests" not in targets


def test_actual_merge_base_and_changed_rewrite_test_are_owned():
    base, paths = pr_selection.git_changes(ROOT, TARGET, SUBJECT)
    assert base == BASE
    result = pr_selection.build_selection(ROOT, paths, CONFIG, source_sha=SUBJECT, merge_base=base)
    assert result["blocked_reasons"] == []
    assert (
        "apps/api/tests/test_openai_live_defects.py::"
        "test_ru_en_compound_meaning_validated_rewrite_and_immutable_reload"
    ) in result["suites"]["api"]["targets"]
    # The advanced target has the same reviewed input ASTs; it does not require US02 edits.
    for path in (SOURCE, TESTS):
        assert pr_impact.blob(ROOT, BASE, path) == pr_impact.blob(ROOT, TARGET, path)


@pytest.mark.parametrize(
    "path,revision,change,reason",
    [
        (SOURCE, SUBJECT, "body", "shared_declaration_contract_changed:"),
        (SOURCE, SUBJECT, "helper", "shared_declaration_contract_changed:"),
        (SOURCE, BASE, "helper", "shared_declaration_contract_changed:"),
        (TESTS, SUBJECT, "import", "unreviewed_test_helper_or_module_change:"),
        (TESTS, SUBJECT, "helper", "unreviewed_test_helper_or_module_change:"),
        (TESTS, BASE, "import", "unreviewed_test_helper_or_module_change:"),
        (TESTS, SUBJECT, "remove", "unreviewed_test_helper_or_module_change:"),
    ],
)
def test_reply_contract_rejects_unreviewed_source_or_test_drift(
    monkeypatch, path, revision, change, reason
):
    native = pr_impact.blob
    before = native(ROOT, revision, path)
    if change == "body":
        after = before.replace("claim_text = list(draft.text)", "claim_text = []")
    elif change == "import":
        after = before + "\nimport decimal\n"
    elif change == "remove":
        after = before[: before.index('@pytest.mark.parametrize("locale", ["ru", "en"])')]
    else:
        after = before + "\ndef unreviewed_helper():\n    return True\n"
    assert pr_impact.ast_hash(before) != pr_impact.ast_hash(after)
    monkeypatch.setattr(
        pr_impact,
        "blob",
        lambda root, rev, filename: (
            after if (rev, filename) == (revision, path) else native(root, rev, filename)
        ),
    )
    result = pr_selection.build_selection(ROOT, [path], CONFIG, source_sha=SUBJECT, merge_base=BASE)
    assert reason + path in result["blocked_reasons"]


def test_reply_pair_does_not_own_other_declarations_even_if_repinned(monkeypatch):
    native = pr_impact.blob
    after = native(ROOT, SUBJECT, SOURCE) + "\ndef unreviewed_helper():\n    return True\n"
    config = copy.deepcopy(CONFIG)
    contract = next(m for m in config["ownership"]["sources"] if OWNER in m["components"])
    assert contract["declarations"] == ["checked_reply"]
    contract["source_pair"][1] = pr_impact.ast_hash(after)
    monkeypatch.setattr(
        pr_impact,
        "blob",
        lambda root, rev, path: (
            after if (rev, path) == (SUBJECT, SOURCE) else native(root, rev, path)
        ),
    )
    result = pr_selection.build_selection(
        ROOT, [SOURCE], config, source_sha=SUBJECT, merge_base=BASE
    )
    assert "unowned_declaration:" + SOURCE + ":unreviewed_helper" in result["blocked_reasons"]


def test_reply_registration_preserves_all_prior_contracts_and_gates():
    previous = json.loads(pr_impact.blob(ROOT, SUBJECT, "tools/ci/pr_routes.json"))
    old, current = previous["ownership"], CONFIG["ownership"]
    assert {k: v for k, v in CONFIG.items() if k != "ownership"} == {
        k: v for k, v in previous.items() if k != "ownership"
    }
    for mapping in old["sources"]:
        assert mapping in current["sources"]
    for path, contract in old["test_support"].items():
        assert current["test_support"][path] == contract
    assert current["support_contract"] == old["support_contract"]
    assert current["components"]["state_safety"] == old["components"]["state_safety"]
    for path in (
        "tools/ci/pr_impact.py",
        "tools/ci/pr_checks.py",
        "tools/ci/pr_selection.py",
        ".github/workflows/runtime-api.yml",
        "apps/api/tests/disposable_postgres.py",
    ):
        assert (ROOT / path).read_text() == pr_impact.blob(ROOT, SUBJECT, path)
