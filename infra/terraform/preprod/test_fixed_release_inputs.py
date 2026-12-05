import contextlib
import hashlib
import io
import json
import stat
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import fixed_release_inputs as release


class FixedReleaseInputsTest(unittest.TestCase):
    def setUp(self):
        operators = ["00000000-0000-4000-8000-000000000001"]
        self.inputs = {
            "llm_platform_operator_ids": operators,
            "fixed_qwen": {
                "operator_allowlist_sha256": release.digest(release.canonical(operators)),
                "bearer_version": "3",
                "ca_version": "4",
                "release_receipt_pin_version": "5",
                "release_operator_pin_version": "6",
                "conversation": {
                    "active_profile": "disabled",
                    "profiles": [{
                        "profile_id": "synthetic-qwen", "engine": "llama_cpp", "approved": True,
                        "endpoint": "https://10.90.0.61:8443/v1/chat/completions",
                        "model": "synthetic-qwen", "model_sha256": "a" * 64,
                        "runtime_build": "synthetic-build", "context_tokens": 2048,
                        "auth_mode": "bearer_env", "auth_env": "ST01_QWEN_FIXED_BEARER",
                    }],
                },
                "binding": {
                    "profile_id": "synthetic-qwen", "credential_version": "3",
                    "epoch": "00000000-0000-4000-8000-000000000002",
                    "ca_sha256": "b" * 64, "host_sha256": "c" * 64,
                },
            },
        }

    def test_disabled_creates_no_file_and_partial_or_inconsistent_input_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "private.tfvars.json"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                release.prepare("", "", dest)
            self.assertEqual(output.getvalue(), "absent\n")
            for enabled, raw in [("true", ""), ("", "{}"), ("false", "{}"), ("TRUE", "")]:
                with self.subTest(enabled=enabled, raw=raw), self.assertRaises(ValueError):
                    release.prepare(enabled, raw, dest)
            self.assertFalse(dest.exists())

    def test_prepare_writes_private_canonical_file_and_only_outputs_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            hashes = []
            for i, kwargs in enumerate(({}, {"sort_keys": True, "indent": 2})):
                dest = Path(tmp) / f"private-{i}.tfvars.json"
                raw = json.dumps(self.inputs, **kwargs)
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    release.prepare("true", raw, dest)
                hashes.append(output.getvalue().strip())
                self.assertEqual(hashes[-1], hashlib.sha256(dest.read_bytes()).hexdigest())
                self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            self.assertEqual(hashes[0], hashes[1])
            self.inputs["fixed_qwen"]["release_receipt_pin_version"] = "7"
            self.assertNotEqual(hashes[0], release.digest(release.validate(json.dumps(self.inputs))))

    def test_rejects_duplicate_keys_extra_payloads_and_mismatched_binding(self):
        raw = json.dumps(self.inputs)
        for invalid in (
            raw.replace('"bearer_version": "3"', '"bearer_version": "latest"'),
            raw.replace('"credential_version": "3"', '"credential_version": "7"'),
            raw.replace('"approved": true', '"approved": true, "approved": true'),
            raw.replace('"auth_mode": "bearer_env"', '"auth_mode": "bearer_env", "secret": "synthetic"'),
            raw.replace('"active_profile": "disabled"', '"active_profile": "synthetic-qwen"'),
            raw.replace('10.90.0.61', '10.90.0.62'),
            raw.replace('00000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000003'),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                release.validate(invalid)

    def plan(self, changes):
        expected = json.loads(release.validate(json.dumps(self.inputs)))
        return expected, {
            "format_version": "1.2", "complete": True,
            "variables": {key: {"value": value} for key, value in expected.items()},
            "resource_changes": changes,
        }

    def test_only_summarizes_allowed_existing_workload_updates(self):
        api = {"address": "google_cloud_run_v2_service.api", "mode": "managed",
               "change": {"actions": ["update"], "after": {"private": "synthetic"}}}
        data = {"address": "data.fixture", "mode": "data", "change": {"actions": ["read"]}}
        expected, plan = self.plan([api, data])
        self.assertEqual(release.plan_summary(plan, expected), [{"address": api["address"], "actions": ["update"]}])
        superseded = deepcopy(expected)
        superseded["fixed_qwen"]["ca_version"] = "8"
        with self.assertRaisesRegex(ValueError, "protected inputs"):
            release.plan_summary(plan, superseded)

    def test_rejects_unrelated_updates_create_replace_import_and_incomplete_plan(self):
        api = {"address": "google_cloud_run_v2_service.api", "mode": "managed",
               "change": {"actions": ["update"]}}
        for resource in (
            {**api, "address": "google_identity_platform_config.preprod"},
            {**api, "address": "google_monitoring_dashboard.production"},
            {**api, "change": {"actions": ["create"]}},
            {**api, "change": {"actions": ["delete", "create"]}},
            {**api, "change": {"actions": ["no-op"], "importing": {"id": "synthetic"}}},
            {**api, "previous_address": "google_cloud_run_v2_service.old"},
        ):
            with self.subTest(resource=resource), self.assertRaises(ValueError):
                expected, plan = self.plan([resource])
                release.plan_summary(plan, expected)
        expected, plan = self.plan([api])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            release.plan_summary({**plan, "complete": False}, expected)
