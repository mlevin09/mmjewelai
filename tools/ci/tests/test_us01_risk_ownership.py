"""PR206: bounded composition coverage, independent of mandatory direct test edits."""

import ast
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact
import pr_selection

ROOT = Path(__file__).resolve().parents[3]
BASE = "cf702764c53b011c5ac4e828b9e5ecb51736dc61"
SUBJECT = "46720ddc7fa4175e65c0eb29e0f3723a3e4c9143"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())


@pytest.fixture(scope="module")
def integrated_selection():
    _, paths = pr_selection.git_changes(ROOT, BASE, SUBJECT)
    return pr_selection.build_selection(ROOT, paths, CONFIG, source_sha=SUBJECT, merge_base=BASE)


def test_named_risk_map_covers_user_journey_and_private_safety():
    component = CONFIG["ownership"]["components"]["us01_semantic_turn"]
    coverage = component["risk_coverage"]
    assert set(coverage) == {
        "source_state_reload",
        "authority_cas_tenant_lock",
        "source_only_claims_uncertainty",
        "history_and_fallback",
        "semantic_source_ambiguity",
        "qwen_transport_identity",
        "model_context_authority",
        "private_profile_control",
        "published_kb2",
        "managed_identity_secret_control",
        "postgres_durability",
    }
    assert set(component["tests"]) == {t for tests in coverage.values() for t in tests}
    assert len(component["tests"]) == len(set(component["tests"]))
    required = {
        "source_state_reload": ["test_all_inputs_share_so_matrix_commit_reply_and_disk_restart"],
        "authority_cas_tenant_lock": [
            "test_bad_semantic_source_cannot_write_and_current_cas_tenant_guards",
            "test_existing_locked_value_cannot_be_replaced_by_meaning_or_reply",
            "test_rejected_precommit_read_is_atomic_and_delivery_failure_is_honest",
        ],
        "source_only_claims_uncertainty": [
            "test_p1a_save_assertion_order_negation_and_immutable_reload",
            "test_uncertainty_qualifies_only_its_property",
        ],
        "history_and_fallback": [
            "test_st01_failed_primary_interpretation_never_gets_model_success_label",
            "test_rehashed_current_source_or_delivery_tampering_is_rejected",
        ],
        "semantic_source_ambiguity": [
            "test_missing_or_repeated_quote_cannot_select_arbitrary_occurrence",
            "test_stone_source_contradiction_is_not_reported_as_allocation",
        ],
        "qwen_transport_identity": ["test_no_external_provider_metadata_or_credential_urls"],
        "model_context_authority": ["test_context_refuses_tampered_knowledge_binding"],
        "private_profile_control": [
            "test_pending_reply_cannot_cross_runtime_identity_then_recovers"
        ],
        "published_kb2": [
            "test_published_kb2_is_read_by_actual_first_turn",
            "test_missing_or_unpublished_kb2_fails_before_model_or_writes",
            "test_knowledge_permission_failure_cannot_fall_back_to_kb1",
        ],
        "managed_identity_secret_control": [
            "test_openai_wire_through_so_matrix_commit_reply_and_reload",
            "test_gpt4o_mini_rejects_unpinned_or_substituted_identity",
            "test_gpt4o_mini_logs_exact_identity_without_credentials_or_content",
        ],
        "postgres_durability": ["test_us01_actual_migration_network_outside_locks_and_write_once"],
    }
    for risk, names in required.items():
        assert set(names) <= {t.split("::")[1] for t in coverage[risk]}
    for tests in coverage.values():
        assert tests
        for target in tests:
            path, name = target.split("::")
            # Function nodes include ALL parameters, never guessed/generated case IDs.
            assert "[" not in name
            tree = ast.parse(pr_impact.blob(ROOT, SUBJECT, path))
            assert any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body)
    for mapping in CONFIG["ownership"]["sources"]:
        if "us01_semantic_turn" in mapping["components"]:
            assert "source_pair" in mapping, mapping["path"]
    # The full legacy algorithm owner is still used on direct implementation changes.
    legacy = next(
        m
        for m in CONFIG["ownership"]["sources"]
        if m["path"] == "apps/api/src/jewelai_api/first_turn.py"
    )
    assert legacy["components"] == ["st01_first_turn"]


def test_direct_changes_all_parameters_and_database_authorization_survive(integrated_selection):
    result = integrated_selection
    assert not result["blocked_reasons"]
    assert result["needs_database"] and result["full_regression_required"]
    targets = {t for suite in result["suites"].values() for t in suite["targets"]}
    assert (
        not {
            "apps/api/tests/test_natural_turn.py",
            "apps/api/tests/test_semantic_proposal.py",
            "apps/api/tests/test_first_turn.py",
            "apps/api/tests/test_first_turn_intent.py",
            "apps/api/tests/test_conversation_qwen.py",
        }
        & targets
    )
    for evidence in result["impact_evidence"].values():
        if evidence["kind"] == "test_declarations":
            for direct in evidence["targets"]:
                assert any(direct == t or direct.startswith(t + "::") for t in targets), direct
    assert {
        "packages/auth/tests",
        "packages/domain/tests/test_knowledge_kb_contract.py",
        "apps/api/tests/test_knowledge_kb_postgres.py",
        "apps/api/tests/test_knowledge_kb_corpus_postgres.py",
        "apps/api/tests/test_knowledge_kb_http_postgres.py",
        "apps/api/tests/test_knowledge_kb_remediation.py",
        "apps/api/tests/test_natural_turn_knowledge_postgres.py",
        "apps/api/tests/test_llm_admin_control_postgres.py",
        "apps/api/tests/test_api.py::test_me_membership_lifecycle_and_cross_tenant_authorization",
    } <= targets
    # Explicit current risk nodes must survive normalization or direct whole-module coverage.
    for target in CONFIG["ownership"]["components"]["us01_semantic_turn"]["tests"]:
        assert any(target == t or target.startswith(t + "::") for t in targets), target


def test_only_unchanged_historical_matrices_leave_baseline(integrated_selection):
    targets = {t for s in integrated_selection["suites"].values() for t in s["targets"]}
    omitted = {}
    for name in ("natural_turn", "first_turn", "first_turn_intent"):
        path = f"apps/api/tests/test_{name}.py"
        before = pr_impact.units(pr_impact.blob(ROOT, BASE, path))
        after = pr_impact.units(pr_impact.blob(ROOT, SUBJECT, path))
        omitted[name] = {
            n for n in after if n.startswith("test_") and path + "::" + n not in targets
        }
        assert omitted[name]
        for function in omitted[name]:
            assert before[function] == after[function], (path, function)
    # These old pure grammar/lexical matrices have no changed implementation.
    for path, names in {
        "apps/api/src/jewelai_api/natural_turn.py": ["_checked_saved_assertions"],
        "apps/api/src/jewelai_api/first_turn.py": ["creation_facts", "creation_design"],
    }.items():
        before = pr_impact.units(pr_impact.blob(ROOT, BASE, path))
        after = pr_impact.units(pr_impact.blob(ROOT, SUBJECT, path))
        for name in names:
            assert before[name] == after[name]
    assert {
        "test_p1a_unsupported_save_assertions_fail_independently_of_order",
        "test_p1a_scoped_and_negative_save_assertions_keep_their_governor",
    } <= omitted["natural_turn"]
    assert (
        "test_p1a_save_assertion_order_negation_and_immutable_reload" not in omitted["natural_turn"]
    )


def test_unreviewed_semantic_source_cannot_inherit_smaller_baseline(monkeypatch):
    native = pr_impact.blob
    for path, change in (
        ("apps/api/src/jewelai_api/natural_turn.py", "existing"),
        ("apps/api/src/jewelai_api/natural_turn.py", "new"),
        ("apps/api/src/jewelai_api/semantic_proposal.py", "new"),
        ("apps/api/src/jewelai_api/conversation_qwen.py", "new"),
        ("apps/api/src/jewelai_api/conversation_profiles.py", "new"),
    ):

        def drift(root, revision, filename, path=path, change=change):
            source = native(root, revision, filename)
            if revision == SUBJECT and filename == path:
                source = (
                    source.replace(
                        "def _checked_saved_assertions(text):",
                        "def _checked_saved_assertions(text):\n    return True",
                    )
                    if change == "existing"
                    else source + "\ndef unreviewed():\n    return 1\n"
                )
            return source

        monkeypatch.setattr(pr_impact, "blob", drift)
        result = pr_selection.build_selection(
            ROOT, [path], CONFIG, source_sha=SUBJECT, merge_base=BASE
        )
        assert "shared_declaration_contract_changed:" + path in result["blocked_reasons"]


def test_unreviewed_owning_fixtures_still_block(monkeypatch):
    native = pr_impact.blob
    for path in (
        "apps/api/tests/test_natural_turn.py",
        "apps/api/tests/conftest.py",
        "apps/api/tests/first_turn_kb_fixtures.py",
        "apps/api/tests/test_conversation_qwen.py",
    ):

        def drift(root, revision, filename):
            source = native(root, revision, filename)
            return (
                source + "\ndef unreviewed_fixture():\n    return 1\n"
                if revision == SUBJECT
                else source
            )

        monkeypatch.setattr(pr_impact, "blob", drift)
        result = pr_selection.build_selection(
            ROOT, [path], CONFIG, source_sha=SUBJECT, merge_base=BASE
        )
        assert any(
            path in reason and "unreviewed" in reason for reason in result["blocked_reasons"]
        )


def test_changed_historical_test_function_is_not_filtered_by_baseline(monkeypatch):
    path = "apps/api/tests/test_natural_turn.py"
    before = pr_impact.blob(ROOT, SUBJECT, path)
    name = "test_p1a_scoped_and_negative_save_assertions_keep_their_governor"
    after = before.replace(f"def {name}(text):", f"def {name}(text):\n    assert text")
    assert after != before
    monkeypatch.setattr(
        pr_impact, "blob", lambda root, revision, path: before if revision == BASE else after
    )
    result = pr_selection.build_selection(ROOT, [path], CONFIG, source_sha=SUBJECT, merge_base=BASE)
    assert not result["blocked_reasons"]
    assert path + "::" + name in result["suites"]["api"]["targets"]


def test_historical_source_pairs_and_standard_gate_are_preserved():
    previous = json.loads(pr_impact.blob(ROOT, SUBJECT, "tools/ci/pr_routes.json"))["ownership"]
    for old in previous["sources"]:
        if "source_pair" not in old:
            continue
        current = next(
            m
            for m in CONFIG["ownership"]["sources"]
            if m["path"] == old["path"] and m["declarations"] == old["declarations"]
        )
        assert current["source_pair"] == old["source_pair"]
        assert current.get("additional_source_pairs", []) == old.get("additional_source_pairs", [])
    # Additive reviews may register new modules; every historical approval stays exact.
    for path, contract in previous["test_support"].items():
        assert CONFIG["ownership"]["test_support"][path] == contract
    # Routing changes neither the native runner nor required workflow/DB/qualification gates.
    for path in (
        "tools/ci/pr_checks.py",
        "tools/ci/pr_impact.py",
        "tools/ci/api_timings.py",
        ".github/workflows/runtime-api.yml",
        "apps/api/tests/disposable_postgres.py",
    ):
        assert (ROOT / path).read_text() == pr_impact.blob(ROOT, SUBJECT, path)
