"""KB2 cutover packaging and exact-plan fencing; no service or cloud access."""

import shutil
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_artifact_boot_needs_no_historical_knowledge(tmp_path):
    from jewelai_api.artifacts import load_runtime_artifacts
    from jewelai_api.settings import ArtifactVersions

    shutil.copytree(
        ROOT / "data",
        tmp_path / "data",
        ignore=shutil.ignore_patterns("knowledge", "knowledge-base", "knowledge-kb"),
    )
    artifacts = load_runtime_artifacts(tmp_path, ArtifactVersions(questions="2.0.0", rules="2.0.0"))
    assert artifacts.parametric_knowledge is None
    assert set(dict(artifacts.artifact_hashes)) == {"dictionary", "questions", "rules", "prompts"}


def test_build_manifests_omit_retired_loaders():
    domain = tomllib.loads((ROOT / "packages/domain/pyproject.toml").read_text())
    parser = tomllib.loads((ROOT / "packages/parser/pyproject.toml").read_text())
    api = tomllib.loads((ROOT / "apps/api/pyproject.toml").read_text())
    excluded = domain["tool"]["hatch"]["build"]["targets"]["wheel"]["exclude"]
    retired = {
        "knowledge_library",
        "knowledge_library_v1_1",
        "knowledge_activation",
        "knowledge_activation_v1_1",
        "knowledge_storage",
        "knowledge_storage_v1_1",
        "knowledge_qualification",
        "knowledge_qualification_v1_1",
        "knowledge_runtime",
        "knowledge_policy",
        "knowledge_preflight",
        "knowledge_base",
    }
    assert {f"src/jewelai_domain/{name}.py" for name in retired} <= set(excluded)
    assert (
        "src/jewelai_parser/knowledge_matcher.py"
        in (parser["tool"]["hatch"]["build"]["targets"]["wheel"]["exclude"])
    )
    assert (
        "src/jewelai_api/prompt_enrichment_runtime_v2.py"
        in api["tool"]["hatch"]["build"]["targets"]["wheel"]["exclude"]
    )


def test_api_image_does_not_bundle_legacy_knowledge():
    excluded = set((ROOT / "infra/docker/api.Dockerfile.dockerignore").read_text().splitlines())
    assert {"data/knowledge", "data/knowledge-base", "data/knowledge-kb"} <= excluded
    assert not (ROOT / "infra/docker/preprod-api-knowledge.Dockerfile").exists()
    workflow = (ROOT / ".github/workflows/deploy-preprod.yml").read_text()
    for legacy_dependency in (
        "fetch_preprod_release.py",
        "verify_preprod_integration.py",
        "preprod-api-knowledge.Dockerfile",
        ".preprod-knowledge-release",
        "PROMPT_ENRICHMENT_RELEASE_JSON",
    ):
        assert legacy_dependency not in workflow


def test_preprod_kb2_inputs_remain_exact_plan_bound():
    workflow = (ROOT / ".github/workflows/deploy-preprod.yml").read_text()
    hashes = workflow.split("$(printf '%s\\0' \\\n")[1:]
    assert len(hashes) == 2
    payloads = [part.split("| sha256sum | cut -d ' ' -f 1)", 1)[0] for part in hashes]
    assert payloads[0] == payloads[1]
    for key in ("first_turn_knowledge_release_id", "first_turn_knowledge_checksum"):
        assert f'"${{TF_VAR_{key}}}"' in payloads[0]
        declarations = [line for line in workflow.splitlines() if f"TF_VAR_{key}:" in line]
        assert len(declarations) == 2
        assert declarations[0] == declarations[1]
    assert workflow.count('"${GITHUB_REF}" = "refs/heads/jewelai-v2"') == 2
    assert workflow.count('"${DEPLOY_CONFIRM_SHA}" = "${GITHUB_SHA}"') == 2
    assert '"${actual_plan_sha256}" = "${EXPECTED_PLAN_SHA256}"' in workflow
    assert '"${actual_plan_generation}" = "${EXPECTED_PLAN_GENERATION}"' in workflow
    assert (
        '"${actual_deployment_config_sha256}" = "${EXPECTED_DEPLOYMENT_CONFIG_SHA256}"' in workflow
    )
    assert (
        "terraform -chdir=infra/terraform/preprod apply -input=false -auto-approve preprod.tfplan"
        in workflow
    )


def test_preprod_runtime_has_only_published_kb2_configuration():
    sources = "\n".join(
        (ROOT / f"infra/terraform/preprod/{name}.tf").read_text()
        for name in ("services", "locals", "variables")
    )
    assert "prompt_enrichment_release_json" not in sources
    assert "PROMPT_ENRICHMENT_KNOWLEDGE_" not in sources
    assert "PROMPT_ENRICHMENT_ACTIVE_RELEASE_PATH" not in sources
    # The existing completion policy is a native KB2 facility, not a legacy Knowledge loader.
    from jewelai_api.completion import load_registry

    _, marker, after = sources.partition('var.first_turn_knowledge_release_id != "" ? {')
    assert marker
    conditional, end, _ = after.partition("} : {})")
    assert end
    config = {
        key.strip(): value.strip()
        for line in conditional.splitlines()
        if "=" in line
        for key, value in [line.split("=", 1)]
    }
    assert sources.count("PROMPT_COMPLETION_ENABLED") == 1
    assert config["PROMPT_COMPLETION_ENABLED"] == '"true"'
    policy = "data/completion/preprod-no-defaults-1.0.0.json"
    assert config["PROMPT_COMPLETION_POLICY_PATH"] == f'"/app/{policy}"'
    pin = tomllib.loads("pin = " + config["PROMPT_COMPLETION_POLICY_SHA256"])["pin"]
    registry = load_registry(ROOT / policy, pin)
    assert registry.registry_id == "jewelai.completion.preprod.no-defaults"
    assert not registry.rules
    assert "FIRST_TURN_KNOWLEDGE_RELEASE_ID" in sources
    assert "FIRST_TURN_KNOWLEDGE_CHECKSUM" in sources
    assert "PROMPT_ENRICHMENT_ENABLED" in sources
    assert "QUESTION_ARTIFACT_VERSION" in sources
    assert "RULES_ARTIFACT_VERSION" in sources
