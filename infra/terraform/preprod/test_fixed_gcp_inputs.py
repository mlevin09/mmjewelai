import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import fixed_release_inputs as release
import load_fixed_gcp_inputs as loader


SHA = "a" * 40
OPERATOR = "00000000-0000-4000-8000-000000000001"
PROFILE_PATH = Path(__file__).with_name("qwen-public-profile.json")
WORKFLOW_PATH = Path(__file__).resolve().parents[3] / ".github/workflows/deploy-preprod.yml"


class FixedGcpInputsTest(unittest.TestCase):
    def setUp(self):
        self.public = PROFILE_PATH.read_bytes()
        self.fixed = {
            "environment": "preprod",
            "sha": SHA,
            "mode": "fixed",
            "inputs": {
                "llm_platform_operator_ids": [OPERATOR],
                "model_pins": {
                    "profile_id": "synthetic-qwen",
                    "model_sha256": "a" * 64,
                    "context_tokens": 2048,
                },
                "fixed_qwen": {
                    "operator_allowlist_sha256": release.digest(release.canonical([OPERATOR])),
                    "bearer_version": "3",
                    "ca_version": "4",
                    "release_receipt_pin_version": "5",
                    "release_operator_pin_version": "6",
                    "binding": {
                        "profile_id": "synthetic-qwen",
                        "credential_version": "3",
                        "epoch": "00000000-0000-4000-8000-000000000002",
                        "ca_sha256": "b" * 64,
                        "host_sha256": "c" * 64,
                    },
                },
            },
        }
        self.env = {
            "FIXED_QWEN_ENABLED": "true",
            "QWEN_INPUT_VERSION": "7",
            "OBSERVE_QWEN_AUTHORITY": "false",
            "PROJECT_ID": loader.PROJECT,
            "GITHUB_REF": "refs/heads/jewelai-v2",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_SHA": SHA,
            "DEPLOY_CONFIRM_SHA": SHA,
        }

    def load(self, value, public=None, observe=False):
        return loader.combine(
            json.dumps(value), self.public if public is None else public, sha=SHA, observe=observe
        )

    def test_committed_profile_composes_with_private_pins(self):
        prepared = json.loads(release.validate(self.load(self.fixed)))
        self.assertEqual(prepared["llm_platform_operator_ids"], [OPERATOR])
        self.assertEqual(prepared["fixed_qwen"]["release_operator_pin_version"], "6")
        self.assertEqual(prepared["fixed_qwen"]["release_receipt_pin_version"], "5")
        conversation = json.loads(prepared["fixed_qwen"]["conversation_json"])
        self.assertEqual(conversation["active_profile"], "disabled")
        self.assertEqual(conversation["profiles"][0]["model"], "qwen3-1.7b-q4_k_m")

    def test_wrong_scope_mode_and_commit_are_rejected(self):
        for field, wrong in (("environment", "prod"), ("sha", "b" * 40), ("mode", "observe")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.load(self.fixed | {field: wrong})

    def test_public_profile_cannot_add_private_fields(self):
        for field in ("operator_id", "bearer", "binding", "model_sha256", "context_tokens"):
            public = json.loads(self.public)
            public["profile"][field] = "synthetic"
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.load(self.fixed, json.dumps(public))

    def test_unbound_operator_is_rejected_by_existing_validator(self):
        inputs = deepcopy(self.fixed)
        inputs["inputs"]["fixed_qwen"]["operator_allowlist_sha256"] = "4" * 64
        with self.assertRaises(ValueError):
            release.validate(self.load(inputs))

    def test_observation_uses_existing_observer_validation_only(self):
        approved = {
            "environment": "preprod", "sha": SHA, "mode": "observe",
            "inputs": {"observer_id": OPERATOR,
                       "operator_allowlist_sha256": release.digest(release.canonical([OPERATOR]))},
        }
        self.assertEqual(json.loads(release.validate_observer(self.load(approved, b"", True))),
                         {"qwen_authority_observer_id": OPERATOR})
        approved["inputs"]["llm_platform_operator_ids"] = [OPERATOR]
        with self.assertRaises(ValueError):
            release.validate_observer(self.load(approved, b"", True))

    def test_numeric_version_and_branch_guards_run_before_cloud_access(self):
        for key, value in (
            ("QWEN_INPUT_VERSION", "latest"), ("QWEN_INPUT_VERSION", ""),
            ("PROJECT_ID", "mmjewellai"), ("GITHUB_REF", "refs/heads/pull"),
            ("GITHUB_EVENT_NAME", "push"),
        ):
            with self.subTest(key=key, value=value), patch.dict(loader.os.environ, self.env | {key: value}, clear=True):
                with patch.object(loader, "checked_output") as command, self.assertRaises(ValueError):
                    loader.main(Path("unused"))
                command.assert_not_called()

    def test_disabled_path_never_loads_gcp_input(self):
        with patch.dict(loader.os.environ, {"OBSERVE_QWEN_AUTHORITY": "false"}, clear=True):
            with patch.object(loader, "checked_output") as command, contextlib.redirect_stdout(io.StringIO()) as out:
                loader.main(Path("unused"))
            command.assert_not_called()
            self.assertEqual(out.getvalue(), "absent\n")

    def test_exact_checkout_and_gcp_version_feed_identical_plan_and_apply_inputs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(loader.os.environ, self.env, clear=True):
            paths = [Path(tmp) / name for name in ("plan.json", "apply.json")]
            outputs = []
            for path in paths:
                with patch.object(loader, "checked_output", side_effect=[
                    SHA.encode(), self.public, json.dumps(self.fixed).encode(),
                ]) as command, contextlib.redirect_stdout(io.StringIO()) as out:
                    loader.main(path)
                self.assertEqual(command.call_args_list[1].args[0], ["git", "show", f"{SHA}:{loader.PUBLIC_PROFILE}"])
                private_call = command.call_args_list[2].args[0]
                self.assertEqual(private_call[:5], ["gcloud", "secrets", "versions", "access", "7"])
                self.assertIn(f"--secret={loader.SECRET}", private_call)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(OPERATOR, out.getvalue())
                outputs.append(out.getvalue())
            self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
            self.assertEqual(outputs[0], outputs[1])

    def test_wrong_checkout_never_reaches_gcp(self):
        with patch.dict(loader.os.environ, self.env, clear=True):
            with patch.object(loader, "checked_output", return_value=b"wrong") as command:
                with self.assertRaises(ValueError):
                    loader.main(Path("unused"))
                command.assert_called_once_with(["git", "rev-parse", "HEAD"])

    def test_both_workflow_jobs_authenticate_and_bind_the_version(self):
        workflow = WORKFLOW_PATH.read_text()
        self.assertNotIn("secrets.PREPROD_FIXED_QWEN_INPUTS", workflow)
        for job in workflow.split("    steps:\n")[1:]:
            self.assertLess(job.index("uses: google-github-actions/auth@v2"),
                            job.index("load_fixed_gcp_inputs.py"))
            self.assertIn('"${rotation_review_sha256}" "${QWEN_INPUT_VERSION}"', job)
