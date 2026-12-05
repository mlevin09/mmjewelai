"""Retired text execution remains distinct from the unchanged image gateways."""

import ast

from conftest import ROOT


def test_image_worker_does_not_import_prompt_enrichment_text_clients():
    for folder in (
        "workers/generation/src",
        "packages/model_gateway_openai/src",
        "packages/model_gateway_google/src",
    ):
        paths = list((ROOT / folder).rglob("*.py"))
        assert paths
        for path in paths:
            tree = ast.parse(path.read_text())
            imports = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
            assert not any(
                "conversation_openai" in name
                or "text_understanding_google" in name
                or name.startswith("jewelai_api")
                for name in imports
            )
    assert not (ROOT / "apps/api/src/jewelai_api/conversation_openai.py").exists()
