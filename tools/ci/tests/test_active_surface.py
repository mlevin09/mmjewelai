"""Source-qualified current coverage never changes historical routing or gates."""

import copy
import functools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_impact

ROOT = Path(__file__).resolve().parents[3]
BASE = "23ebff2ca6bd732cd82d008ca095454d602d713f"
PRODUCT = "08f366a6805b73f73e3a0fc89d347a35c8465133"
CONFIG = json.loads((ROOT / "tools/ci/pr_routes.json").read_text())


NATIVE_BLOBS = functools.lru_cache(maxsize=None)(pr_impact.blob)


@pytest.fixture
def cached(monkeypatch):
    cached = NATIVE_BLOBS
    monkeypatch.setattr(pr_impact, "blob", cached)
    return cached


def test_current_surface_is_verified_and_preserves_direct_tests_and_gates(cached):
    path = "apps/api/src/jewelai_api/semantic_kb2.py"
    result = pr_impact.select(ROOT, [path], CONFIG, source_sha=PRODUCT, merge_base=BASE)
    assert result["blocked_reasons"] == []
    assert result["active_surface"]["status"] == "VERIFIED_SOURCE"
    assert result["needs_database"] and result["full_regression_required"]
    assert result["release_qualification"] == "REQUIRED_EXACT_RELEASE_SHA"
    targets = {t for group in result["suites"].values() for t in group["targets"]}
    assert "apps/api/tests/test_kb2_typed_ownership.py" in targets
    assert not any("test_keep_atomicity.py" in t for t in targets)
    assert any("test_kb2_cutover_invariants.py::test_kb2_staged_failure" in t for t in targets)
    # Direct changed test selection remains normal, outside surface substitution.
    path = "apps/api/tests/test_kb2_input_runtime.py"
    direct = pr_impact.select(ROOT, [path], CONFIG, source_sha=PRODUCT, merge_base=BASE)
    assert path in {t for g in direct["suites"].values() for t in g["targets"]}


@pytest.mark.parametrize(
    "path",
    [
        "apps/api/src/jewelai_api/kb2_continuation.py",
        "packages/domain/pyproject.toml",
        "infra/docker/api.Dockerfile.dockerignore",
        "data/rules/v2.0.0.json",
    ],
)
def test_current_source_or_shipping_drift_blocks_every_substitution(cached, monkeypatch, path):
    def drift(root, rev, filename):
        value = cached(root, rev, filename)
        if rev == PRODUCT and filename == path:
            return value + (
                "\ndef unreviewed_change():\n return True\n"
                if path.endswith(".py")
                else "\nUNREVIEWED\n"
            )
        return value

    monkeypatch.setattr(pr_impact, "blob", drift)
    _, receipt, errors = pr_impact.active_surface(
        ROOT, ["apps/api/src/jewelai_api/app.py"], CONFIG, source_sha=PRODUCT, merge_base=BASE
    )
    assert "unreviewed_active_surface_pin:" + path in errors
    assert receipt["status"] == "BLOCKED" and not receipt["component_substitutions"]


def test_unknown_delta_and_incomplete_invariant_map_fail_closed(cached):
    _, _, errors = pr_impact.active_surface(
        ROOT, ["data/unknown-runtime.json"], CONFIG, source_sha=PRODUCT, merge_base=BASE
    )
    assert "unreviewed_active_surface_delta:data/unknown-runtime.json" in errors
    broken = copy.deepcopy(CONFIG)
    broken["ownership"]["active_surfaces"][0]["components"]["state_safety"]["coverage"].pop()
    with pytest.raises(ValueError, match="incomplete_active_surface_coverage"):
        pr_impact.active_surface(
            ROOT, ["apps/api/src/jewelai_api/app.py"], broken, source_sha=PRODUCT, merge_base=BASE
        )


def test_historical_selection_and_ci_only_stay_unchanged(cached):
    old = copy.deepcopy(CONFIG)
    old["ownership"].pop("active_surfaces")
    path = "apps/api/src/jewelai_api/app.py"
    ancestor = "df4651f7dfc007c82f39b6b910409f1687c38477"
    results = []
    for c in [old, CONFIG]:
        out = pr_impact.select(ROOT, [path], c, source_sha=BASE, merge_base=ancestor)
        results.append(
            {k: v for k, v in out.items() if k not in {"config_sha256", "content_sha256"}}
        )
    assert results[0] == results[1]
    assert "active_surface" not in results[1]
    variants, receipt, errors = pr_impact.active_surface(
        ROOT, ["tools/ci/pr_impact.py"], CONFIG, source_sha=PRODUCT, merge_base=BASE
    )
    assert (variants, receipt, errors) == ({}, None, [])


def test_extracted_guards_and_pg_gate_preserve_assertion_bodies():
    import ast

    def functions(path):
        return {
            n.name: n
            for n in ast.parse((ROOT / path).read_text()).body
            if isinstance(n, ast.FunctionDef)
        }

    def identity(node):
        return ast.dump(node, include_attributes=False)

    copied = functions("apps/api/tests/test_kb2_round_guards.py")
    for path, names in [
        (
            "apps/api/tests/test_st02_round.py",
            [
                "test_generic_selector_existing_field_priority_and_protection",
                "test_positive_commit_acknowledgement_guard",
                "test_closed_round_question_guard",
            ],
        ),
        (
            "apps/api/tests/test_st02_cutoff.py",
            [
                "gated",
                "test_old_session_hidden_before_round_read_write_replay_or_inference",
                "test_boundary_and_new_session_still_admit_and_reload",
                "test_cutoff_parser_rejects_missing_timezone_and_invalid_dates",
                "test_preprod_requires_cutoff_local_defaults_and_environment_binding",
            ],
        ),
    ]:
        original = functions(path)
        for name in names:
            assert identity(copied[name]) == identity(original[name])
    support = functions("apps/api/tests/kb2_postgres_support.py")
    for path, names in [
        (
            "apps/api/tests/test_generation_preparations_postgres.py",
            ["engine", "seed_checkpoint_session", "_schema_url", "retention_snapshot"],
        ),
        ("apps/api/tests/test_prompt_enrichment_http.py", ["_client"]),
    ]:
        original = functions(path)
        for name in names:
            assert identity(support[name]) == identity(original[name])


def test_support_pair_specific_owners_preserve_historical_and_reject_drift(monkeypatch, tmp_path):
    path = "apps/api/tests/shared.py"
    before = "def helper():\n return 1\n"
    old = "def helper():\n return 2\n"
    current = ["def helper():\n return 3\n"]
    contract = {
        path: dict(
            source_pair=[pr_impact.ast_hash(before), pr_impact.ast_hash(old)],
            additional_source_pairs=[[pr_impact.ast_hash(old), pr_impact.ast_hash(current[0])]],
            components=["migration"],
            additional_components=["roles", "state_safety"],
        )
    }
    monkeypatch.setattr(
        pr_impact,
        "blob",
        lambda root, rev, path: before if rev == "before" else old if rev == "old" else current[0],
    )
    assert pr_impact.test_changes(tmp_path, "before", "old", path, contract) == (
        [],
        ["migration"],
        [],
    )
    assert pr_impact.test_changes(tmp_path, "old", "new", path, contract) == (
        [],
        ["roles", "state_safety"],
        [],
    )
    current[0] += "\ndef unknown():\n return False\n"
    assert pr_impact.test_changes(tmp_path, "old", "new", path, contract)[2] == [
        "unreviewed_shared_test_support:" + path
    ]


def test_copied_provider_assertions_and_parameters_match_historical_controls():
    import ast

    def functions(path):
        return {
            n.name: n
            for n in ast.parse((ROOT / path).read_text()).body
            if isinstance(n, ast.FunctionDef)
        }

    current = functions("apps/api/tests/test_kb2_provider_guards.py")
    sources = {
        "apps/api/tests/test_conversation_openai.py": [
            "test_gpt4o_mini_rejects_unpinned_or_substituted_identity",
            "test_gpt4o_mini_logs_exact_identity_without_credentials_or_content",
            "test_bad_provider_result_is_sanitized_and_not_retried",
            "test_reject_unsupported_or_unbounded_configuration",
        ],
        "apps/api/tests/test_conversation_profiles.py": [
            "test_profile_configuration_fails_closed",
            "test_disabled_and_ambiguous_configuration",
            "test_read_only_registry_separates_config_from_health_and_never_acquires_secrets",
        ],
        "apps/api/tests/test_conversation_qwen.py": [
            "test_safe_status_single_attempt_no_body_or_redirect",
            "test_network_failure_never_exposes_exception",
            "test_incomplete_invalid_or_injected_output_fails_closed",
        ],
    }
    for path, names in sources.items():
        original = functions(path)
        for name in names:
            node = original[name]
            if "test_conversation_qwen" in path:
                for child in ast.walk(node):
                    if isinstance(child, ast.Name) and child.id == "config":
                        child.id = "qwen_config"
            assert ast.dump(current[name], include_attributes=False) == ast.dump(
                node, include_attributes=False
            )


def test_later_base_uses_current_safety_without_freezing_unrelated_owned_changes(
    cached, monkeypatch
):
    future = "f" * 40
    path = "apps/api/src/jewelai_api/role_selection.py"

    def later(root, revision, filename):
        original = cached(root, PRODUCT, filename)
        if revision == future and filename == path:
            return original + "\ndef future_owned_role_sentinel():\n return True\n"
        return original

    monkeypatch.setattr(pr_impact, "blob", later)
    result = pr_impact.select(ROOT, [path], CONFIG, source_sha=future, merge_base=PRODUCT)
    assert result["active_surface"]["phase"] == "POST_CUTOVER"
    assert result["active_surface"]["status"] == "VERIFIED_SOURCE"
    assert result["blocked_reasons"] == []
    assert {"roles", "state_safety"} <= set(result["buckets"])
    assert result["needs_database"] and result["full_regression_required"]
    targets = {t for g in result["suites"].values() for t in g["targets"]}
    assert "apps/api/tests/test_current_roles.py" in targets
    assert not any("test_keep_atomicity.py" in target for target in targets)
    unknown = "apps/api/src/jewelai_api/unreviewed_later_scope.py"
    result = pr_impact.select(ROOT, [unknown], CONFIG, source_sha=future, merge_base=PRODUCT)
    assert "unowned_executable_or_resource:" + unknown in result["blocked_reasons"]

    # The same future base may not inherit permission to change the KB2 core.
    def drift(root, revision, filename):
        value = later(root, revision, filename)
        if revision == future and filename == "apps/api/src/jewelai_api/kb2_continuation.py":
            return value + "\ndef unreviewed_core():\n return True\n"
        return value

    monkeypatch.setattr(pr_impact, "blob", drift)
    result = pr_impact.select(
        ROOT,
        ["apps/api/src/jewelai_api/kb2_continuation.py"],
        CONFIG,
        source_sha=future,
        merge_base=PRODUCT,
    )
    assert (
        "unreviewed_active_surface_pin:apps/api/src/jewelai_api/kb2_continuation.py"
        in result["blocked_reasons"]
    )
    assert result["active_surface"]["status"] == "BLOCKED"
    assert result["active_surface"]["component_substitutions"] == {}


def test_later_backend_tests_get_current_safety_but_ci_stays_ci_only(cached, monkeypatch):
    future = "e" * 40
    monkeypatch.setattr(pr_impact, "blob", lambda root, revision, path: cached(root, PRODUCT, path))
    variants, receipt, errors = pr_impact.active_surface(
        ROOT,
        ["apps/api/tests/test_kb2_stories_http.py"],
        CONFIG,
        source_sha=future,
        merge_base=PRODUCT,
    )
    assert variants and not errors and receipt["phase"] == "POST_CUTOVER"
    assert pr_impact.active_surface(
        ROOT,
        ["tools/ci/tests/test_active_surface.py"],
        CONFIG,
        source_sha=future,
        merge_base=PRODUCT,
    ) == ({}, None, [])


def test_narrow_inherited_targets_do_not_exempt_direct_test_additions(cached):
    profile = CONFIG["ownership"]["active_surfaces"][0]
    for variant in profile["components"].values():
        for group in variant["coverage"]:
            for target in group["tests"]:
                if target.startswith(("packages/domain/tests/", "packages/parser/tests/")):
                    if target != "packages/domain/tests/test_state_v1_2_neutral_groups.py":
                        assert "::" in target
    changed = "apps/api/tests/test_kb2_model_wire.py"
    # Even if no inherited owner names a new test module, its actual changed
    # declarations remain mandatory; selection must not hide this scope floor.
    candidate = copy.deepcopy(CONFIG)
    for variant in candidate["ownership"]["active_surfaces"][0]["components"].values():
        for group in variant["coverage"]:
            group["tests"] = [target for target in group["tests"] if target != changed]
    result = pr_impact.select(
        ROOT,
        [changed],
        candidate,
        source_sha=PRODUCT,
        merge_base=BASE,
    )
    assert changed in {target for group in result["suites"].values() for target in group["targets"]}
