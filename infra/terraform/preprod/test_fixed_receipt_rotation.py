import json
import unittest
from copy import deepcopy

import check_fixed_receipt_rotation as rotation
import test_fixed_release_inputs as fixtures
from fixed_release_inputs import IMAGE_ROLE, validate


class RotationReviewTest(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.FixedReleaseInputsTest()
        fixture.setUp()
        self.previous = json.loads(validate(json.dumps(fixture.inputs)))
        self.next = deepcopy(self.previous)
        self.next["fixed_qwen"]["release_receipt_pin_version"] = "7"
        self.images = {
            role: f"{rotation.IMAGE_ROOT}/{name}@sha256:" + "a" * 64
            for role, name in rotation.IMAGE_NAMES.items()
        }
        self.plan = {
            "format_version": "1.2",
            "complete": True,
            "variables": {
                **{key: {"value": value} for key, value in self.next.items()},
                **{f"{key}_image": {"value": value} for key, value in self.images.items()},
            },
            "resource_changes": [],
        }
        for address, role in IMAGE_ROLE.items():
            model = {"containers": [{"image": self.images[role]}]}
            if address == rotation.MIGRATION:
                model["containers"][0].update(
                    command=["python", "-I", "-m", "jewelai_api.llm_fixed_release"],
                    args=["migrate"],
                )
                model["volumes"] = [
                    {
                        "name": rotation.RECEIPT_VOLUME,
                        "secret": [
                            {
                                "secret": rotation.RECEIPT_SECRET,
                                "items": [{"path": "sha256", "version": "5"}],
                            }
                        ],
                    }
                ]
            template = (
                {"template": [model]} if address.startswith("google_cloud_run_v2_job.") else model
            )
            before = {"template": [template]}
            after = deepcopy(before)
            change = {
                "actions": ["no-op"],
                "before": before,
                "after": after,
                "after_unknown": {},
            }
            if address == rotation.MIGRATION:
                rotation.receipt_item(after, "5")["version"] = "7"
                change["actions"] = ["update"]
                self.migration = change
            self.plan["resource_changes"].append(
                {"address": address, "mode": "managed", "change": change}
            )

    def verify(self):
        return rotation.verify(self.plan, self.previous, self.next, self.images)

    def test_accepts_only_numeric_mount_change_with_same_images(self):
        self.assertEqual(self.verify(), [{"address": rotation.MIGRATION, "actions": ["update"]}])

    def test_rejects_same_tag_with_different_digest(self):
        container = rotation.template(rotation.MIGRATION, self.migration["after"])["containers"][0]
        container["image"] = self.images["api"].replace("a" * 64, "b" * 64)
        with self.assertRaises(ValueError):
            self.verify()

    def test_rejects_unrelated_migration_setting(self):
        rotation.template(rotation.MIGRATION, self.migration["after"])["timeout"] = "10s"
        with self.assertRaises(ValueError):
            self.verify()

    def test_rejects_other_protected_input_delta(self):
        self.next["fixed_qwen"]["ca_version"] = "8"
        self.plan["variables"]["fixed_qwen"]["value"] = self.next["fixed_qwen"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_rejects_floating_or_nonincreasing_version(self):
        for value in ("latest", "4", "5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.next["fixed_qwen"]["release_receipt_pin_version"] = value
                self.verify()

    def test_rejects_partial_plan_drift_or_unknown_version(self):
        mutations = (
            {"complete": False},
            {"resource_drift": [{"address": "other"}]},
            {"output_changes": {"output": {"actions": ["update"]}}},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                rotation.verify(self.plan | mutation, self.previous, self.next, self.images)
        self.migration["after_unknown"] = {"template": True}
        with self.assertRaises(ValueError):
            self.verify()

    def test_rejects_wrong_receipt_secret_or_missing_workload(self):
        saved = deepcopy(self.migration["after"])
        rotation.template(rotation.MIGRATION, self.migration["after"])["volumes"][0]["secret"][0][
            "secret"
        ] = "wrong"
        with self.assertRaises(ValueError):
            self.verify()
        self.migration["after"] = saved
        self.plan["resource_changes"].pop(0)
        with self.assertRaises(ValueError):
            self.verify()
