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
                    "profiles": [
                        {
                            "profile_id": "synthetic-qwen",
                            "engine": "llama_cpp",
                            "approved": True,
                            "endpoint": "https://10.90.0.61:8443/v1/chat/completions",
                            "model": "synthetic-qwen",
                            "model_sha256": "a" * 64,
                            "runtime_build": "synthetic-build",
                            "context_tokens": 2048,
                            "auth_mode": "bearer_env",
                            "auth_env": "ST01_QWEN_FIXED_BEARER",
                        }
                    ],
                },
                "binding": {
                    "profile_id": "synthetic-qwen",
                    "credential_version": "3",
                    "epoch": "00000000-0000-4000-8000-000000000002",
                    "ca_sha256": "b" * 64,
                    "host_sha256": "c" * 64,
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
            self.assertNotEqual(
                hashes[0], release.digest(release.validate(json.dumps(self.inputs)))
            )

    def test_rejects_duplicate_keys_extra_payloads_and_mismatched_binding(self):
        raw = json.dumps(self.inputs)
        for invalid in (
            raw.replace('"bearer_version": "3"', '"bearer_version": "latest"'),
            raw.replace('"credential_version": "3"', '"credential_version": "7"'),
            raw.replace('"approved": true', '"approved": true, "approved": true'),
            raw.replace(
                '"auth_mode": "bearer_env"', '"auth_mode": "bearer_env", "secret": "synthetic"'
            ),
            raw.replace('"active_profile": "disabled"', '"active_profile": "synthetic-qwen"'),
            raw.replace("10.90.0.61", "10.90.0.62"),
            raw.replace(
                "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000003"
            ),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                release.validate(invalid)

    def plan(self, changes):
        expected = json.loads(release.validate(json.dumps(self.inputs)))
        return expected, {
            "format_version": "1.2",
            "complete": True,
            "variables": {key: {"value": value} for key, value in expected.items()},
            "resource_changes": changes,
        }

    def api_change(self):
        service = {
            "ingress": "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER",
            "default_uri_disabled": True,
            "template": [
                {
                    "service_account": "api-test@example.invalid",
                    "vpc_access": [{"network_interfaces": [{"subnetwork": "synthetic-caller"}]}],
                    "containers": [
                        {
                            "image": "example.invalid/api@sha256:" + "0" * 64,
                            "env": [
                                {
                                    "name": "DATABASE_URL",
                                    "value_source": [
                                        {
                                            "secret_key_ref": [
                                                {
                                                    "secret": "synthetic-database",
                                                    "version": "latest",
                                                },
                                            ]
                                        }
                                    ],
                                }
                            ],
                            "volume_mounts": [{"name": "cloudsql", "mount_path": "/cloudsql"}],
                        }
                    ],
                    "volumes": [{"name": "cloudsql"}],
                }
            ],
        }
        after = deepcopy(service)
        after["template"][0]["containers"][0]["image"] = self.images()["api"]
        after["template"][0]["containers"][0]["env"].append(
            {"name": "LLM_FIXED_PROFILE_JSON", "value": "synthetic"}
        )
        after["template"][0]["volumes"].append({"name": "qwen-ca"})
        return {
            "address": "google_cloud_run_v2_service.api",
            "mode": "managed",
            "change": {
                "actions": ["update"],
                "before": service,
                "after": after,
                "after_unknown": {"latest_ready_revision": True, "template": [{}]},
            },
        }

    @staticmethod
    def images():
        return {"api": "example.invalid/api@sha256:" + "a" * 64}

    def test_only_summarizes_allowed_existing_workload_updates(self):
        api = self.api_change()
        data = {"address": "data.fixture", "mode": "data", "change": {"actions": ["read"]}}
        expected, plan = self.plan([api, data])
        self.assertEqual(
            release.plan_summary(plan, expected, self.images()),
            [{"address": api["address"], "actions": ["update"]}],
        )
        superseded = deepcopy(expected)
        superseded["fixed_qwen"]["ca_version"] = "8"
        with self.assertRaisesRegex(ValueError, "protected inputs"):
            release.plan_summary(plan, superseded, self.images())
        with self.assertRaisesRegex(ValueError, "release digest"):
            release.plan_summary(plan, expected, {"api": "wrong"})

    def test_rejects_unrelated_updates_create_replace_import_and_incomplete_plan(self):
        api = self.api_change()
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
                release.plan_summary(plan, expected, self.images())
        expected, plan = self.plan([api])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            release.plan_summary({**plan, "complete": False}, expected, self.images())

    def test_rejects_api_ingress_identity_network_or_unrelated_env_changes(self):
        api = self.api_change()

        def changed(after):
            resource = deepcopy(api)
            resource["change"]["after"] = after
            return self.plan([resource])

        after = api["change"]["after"]
        template = after["template"][0]
        env = template["containers"][0]["env"]
        alternatives = [
            {**after, "ingress": "INGRESS_TRAFFIC_ALL"},
            {**after, "default_uri_disabled": False},
            {**after, "template": [{**template, "service_account": "different@example.invalid"}]},
            {**after, "template": [{**template, "vpc_access": []}]},
            {
                **after,
                "template": [
                    {
                        **template,
                        "containers": [
                            {**template["containers"][0], "env": env[1:]},
                        ],
                    }
                ],
            },
        ]
        for resource_after in alternatives:
            with (
                self.subTest(after=resource_after),
                self.assertRaisesRegex(ValueError, "configuration change"),
            ):
                expected, plan = changed(resource_after)
                release.plan_summary(plan, expected, self.images())
        api["change"]["after_unknown"]["template"] = [{"vpc_access": True}]
        expected, plan = self.plan([api])
        with self.assertRaisesRegex(ValueError, "unknown Cloud Run"):
            release.plan_summary(plan, expected, self.images())

    def test_rejects_invalid_numeric_inputs_before_creating_file(self):
        fields = {
            "timeout_seconds": (0, 241, True, float("inf"), float("nan")),
            "reply_max_tokens": (10, 513),
            "top_p": (0, 2),
            "seed": (-1, 2**31),
            "max_response_bytes": (1023, 65537),
            "temperature": (-0.1, 2.1),
            "repeat_penalty": (0, 3),
            "context_tokens": (255, 131073),
            "stream": (True,),
            "max_attempts": (2,),
        }
        for key, invalid_values in fields.items():
            for value in invalid_values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    payload = deepcopy(self.inputs)
                    payload["fixed_qwen"]["conversation"]["profiles"][0][key] = value
                    release.validate(json.dumps(payload))

    def migration_change(self):
        before = {
            "template": [
                {
                    "template": [
                        {
                            "service_account": "migration@example.invalid",
                            "containers": [
                                {
                                    "image": "example.invalid/api@sha256:" + "0" * 64,
                                    "command": ["alembic"],
                                    "args": ["upgrade", "head"],
                                    "volume_mounts": [
                                        {"name": "cloudsql", "mount_path": "/cloudsql"}
                                    ],
                                }
                            ],
                        }
                    ]
                }
            ]
        }
        after = deepcopy(before)
        template = after["template"][0]["template"][0]
        template["volumes"] = [{"name": "fixed-receipt-pin"}, {"name": "fixed-operators-pin"}]
        template["containers"][0].update(
            {
                "image": self.images()["api"],
                "command": ["python", "-I", "-m", "jewelai_api.llm_fixed_release"],
                "args": ["migrate"],
                "volume_mounts": [
                    {"name": "cloudsql", "mount_path": "/cloudsql"},
                    {"name": "fixed-receipt-pin"},
                    {"name": "fixed-operators-pin"},
                ],
            }
        )
        return {
            "address": "google_cloud_run_v2_job.migration",
            "mode": "managed",
            "change": {
                "actions": ["update"],
                "before": before,
                "after": after,
                "after_unknown": {},
            },
        }

    @staticmethod
    def first_container(resource, side):
        template = resource["change"][side]["template"][0]
        if resource["address"].startswith("google_cloud_run_v2_job."):
            template = template["template"][0]
        return template["containers"][0]

    def test_migration_allows_only_the_fixed_default_command_and_named_pins(self):
        resource = self.migration_change()
        address, change = resource["address"], resource["change"]
        release.check_workload_change(address, change, self.images())
        self.first_container(resource, "after")["args"] = ["fixed-handoff"]
        with self.assertRaisesRegex(ValueError, "only run Alembic"):
            release.check_workload_change(address, change, self.images())

    def test_fixed_cloudsql_root_mount_accepts_provider_empty_or_null_sub_path(self):
        for resource in (self.api_change(), self.migration_change()):
            mounts = [
                self.first_container(resource, side)["volume_mounts"][0]
                for side in ("before", "after")
            ]
            for after in ({"sub_path": None}, {}):
                with self.subTest(workload=resource["address"], after=after):
                    mounts[0]["sub_path"] = ""
                    mounts[1].pop("sub_path", None)
                    mounts[1].update(after)
                    expected, plan = self.plan([resource])
                    self.assertEqual(
                        release.plan_summary(plan, expected, self.images()),
                        [{"address": resource["address"], "actions": ["update"]}],
                    )
                    self.assertEqual(mounts[0]["sub_path"], "")
                    self.assertEqual(mounts[1].get("sub_path"), None)

    def test_fixed_cloudsql_root_mount_still_rejects_subdirectories_and_other_changes(self):
        for original in (self.api_change(), self.migration_change()):
            for field, value in (
                ("sub_path", "different-directory"),
                ("mount_path", "/other"),
                ("name", "other"),
                ("new_mount", {"name": "unexpected", "mount_path": "/unexpected"}),
                ("unrelated_config", "/different-working-directory"),
            ):
                resource = deepcopy(original)
                before = self.first_container(resource, "before")["volume_mounts"]
                after = self.first_container(resource, "after")
                before[0]["sub_path"] = ""
                after["volume_mounts"][0]["sub_path"] = None
                if field == "new_mount":
                    after["volume_mounts"].append(value)
                elif field == "unrelated_config":
                    after["working_dir"] = value
                else:
                    after["volume_mounts"][0][field] = value
                with self.subTest(workload=resource["address"], field=field):
                    expected, plan = self.plan([resource])
                    with self.assertRaisesRegex(ValueError, "unapproved Cloud Run configuration"):
                        release.plan_summary(plan, expected, self.images())

    def test_empty_sub_path_is_not_normalized_for_other_mounts_or_workloads(self):
        for offset in ("other_name", "other_path", "worker", "observation"):
            resource = self.api_change()
            for side, sub_path in (("before", ""), ("after", None)):
                container = self.first_container(resource, side)
                mount = container["volume_mounts"][0]
                mount["sub_path"] = sub_path
                if offset == "other_name":
                    mount["name"] = "unrelated"
                elif offset == "other_path":
                    mount["mount_path"] = "/some-other-path"
                elif offset == "worker":
                    # Same canonical cloudsql mount, but a different workload.
                    container["env"] = []
                    resource["change"][side]["template"][0]["volumes"] = [{"name": "cloudsql"}]
            image_role = "api"
            if offset == "worker":
                resource["address"] = "google_cloud_run_v2_service.worker"
                image_role = "worker"
            elif offset == "observation":
                self.first_container(resource, "after")["env"] = deepcopy(
                    self.first_container(resource, "before")["env"]
                )
                resource["change"]["after"]["template"][0]["volumes"] = [{"name": "cloudsql"}]
            with self.subTest(offset=offset):
                with self.assertRaisesRegex(ValueError, "unapproved Cloud Run configuration"):
                    release.check_workload_change(
                        resource["address"],
                        resource["change"],
                        {image_role: self.images()["api"]},
                        observe=offset == "observation",
                    )

    def test_observation_inputs_accept_one_exact_preprod_principal(self):
        actor = "00000000-0000-4000-8000-000000000001"
        raw = json.dumps(
            {
                "observer_id": actor,
                "operator_allowlist_sha256": release.digest(release.canonical([actor])),
            }
        )
        for changed in (raw.replace("0001", "0002"), json.dumps(self.inputs), ""):
            with self.subTest(changed=changed), self.assertRaises((TypeError, ValueError)):
                release.validate_observer(changed)
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            path = Path(directory) / "inputs.json"
            with self.assertRaisesRegex(ValueError, "separate from"):
                release.prepare("true", raw, path, observe=True)
            release.prepare("false", raw, path, observe=True)
            self.assertEqual(json.loads(path.read_text()), {"qwen_authority_observer_id": actor})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_observation_plan_stages_readback_only(self):
        actor = "00000000-0000-4000-8000-000000000001"
        api = self.api_change()
        change = api["change"]
        before = change["before"]["template"][0]
        prior = before["containers"][0]
        prior["env"] += [
            {"name": name, "value": value}
            for name, value in {
                "JEWELAI_ENVIRONMENT": "preprod",
                "LLM_CONTROL_ENABLED": "true",
                "ST01_CONVERSATION_ACTIVE_PROFILE": "disabled",
                "ST01_CONVERSATION_PROFILES_JSON": "[]",
                "LLM_PLATFORM_OPERATOR_IDS_JSON": "[]",
            }.items()
        ]
        change["after"] = deepcopy(change["before"])
        staged = change["after"]["template"][0]["containers"][0]
        staged["image"] = self.images()["api"]
        observer = {"name": release.OBSERVER_ENV, "value": actor, "value_source": []}
        staged["env"].append(observer)
        images = self.images() | {
            "web": "example.invalid/web@sha256:" + "b" * 64,
            "worker": "example.invalid/worker@sha256:" + "c" * 64,
        }
        expected = {"qwen_authority_observer_id": actor}
        plan = {
            "format_version": "1.2",
            "complete": True,
            "variables": {
                key: {"value": value}
                for key, value in {
                    **expected,
                    **{f"{role}_image": image for role, image in images.items()},
                    "fixed_qwen": None,
                    "llm_platform_operator_ids": [],
                    "llm_control_enabled": True,
                }.items()
            },
            "resource_changes": [api],
        }
        self.assertEqual(
            release.plan_summary(plan, expected, images, observe=True),
            [
                {"address": "google_cloud_run_v2_service.api", "actions": ["update"]},
            ],
        )
        with self.assertRaisesRegex(ValueError, "cannot retain"):
            release.plan_summary(plan, expected, images)
        original_image = plan["variables"]["worker_image"]["value"]
        plan["variables"]["worker_image"]["value"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "disabled baseline"):
            release.plan_summary(plan, expected, images, observe=True)
        plan["variables"]["worker_image"]["value"] = original_image
        observer["value"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "principal delta"):
            release.plan_summary(plan, expected, images, observe=True)
        observer["value"] = actor
        staged["env"].append({"name": "LLM_FIXED_PROFILE_JSON", "value": "{}"})
        with self.assertRaisesRegex(ValueError, "no serving authority"):
            release.plan_summary(plan, expected, images, observe=True)
        staged["env"].pop()
        plan["variables"]["llm_platform_operator_ids"]["value"] = [actor]
        with self.assertRaisesRegex(ValueError, "disabled baseline"):
            release.plan_summary(plan, expected, images, observe=True)
        plan["variables"]["llm_platform_operator_ids"]["value"] = []
        plan["resource_changes"].append(
            {
                "address": "google_cloud_run_v2_job.migration",
                "mode": "managed",
                "change": {
                    "actions": ["update"],
                    "before": prior,
                    "after": staged,
                    "after_unknown": {},
                },
            }
        )
        job_change = plan["resource_changes"][-1]["change"]
        job_change["before"] = {
            "template": [
                {
                    "template": [
                        {
                            "containers": [
                                {
                                    "image": self.images()["api"],
                                    "command": ["alembic"],
                                    "args": ["upgrade", "head"],
                                }
                            ]
                        }
                    ]
                }
            ]
        }
        job_change["after"] = deepcopy(job_change["before"])
        job_change["after"]["template"][0]["template"][0]["containers"][0]["args"] = [
            "fixed-handoff"
        ]
        with self.assertRaisesRegex(ValueError, "unapproved Cloud Run configuration"):
            release.plan_summary(plan, expected, images, observe=True)

    def test_observation_refresh_only_ignores_verified_provider_metadata(self):
        def refresh(address, before, after):
            return {
                "address": address,
                "change": {"actions": ["update"], "before": before, "after": after},
            }

        drift = [
            refresh(
                "google_cloud_run_v2_job.outbox", {"execution_count": 1}, {"execution_count": 2}
            ),
            refresh(
                "google_compute_firewall.qwen_caller_deny_egress[0]",
                {"source_ranges": None, "priority": 900},
                {"source_ranges": [], "priority": 900},
            ),
            refresh(
                "google_compute_address.qwen_caller_ipv4[0]",
                {"labels": None, "users": []},
                {
                    "labels": {},
                    "users": [
                        "https://www.googleapis.com/compute/v1/projects/mmjewellai-preprod/zones/europe-west1-b/instances/jewelai-llm-lab",
                    ],
                },
            ),
            refresh(
                "google_sql_database_instance.production",
                {"settings": [{"version": 4, "tier": "same-tier"}]},
                {"settings": [{"version": 5, "tier": "same-tier"}]},
            ),
        ]
        release.verify_observation_refresh(drift)
        for index, field, value in (
            (0, "template", ["changed"]),
            (1, "source_ranges", ["0.0.0.0/0"]),
            (
                2,
                "users",
                [
                    "https://www.googleapis.com/compute/v1/projects/other/zones/europe-west1-b/instances/jewelai-llm-lab"
                ],
            ),
            (3, "settings", [{"version": 5, "tier": "different-tier"}]),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                changed = deepcopy(drift)
                changed[index]["change"]["after"][field] = value
                release.verify_observation_refresh(changed)
