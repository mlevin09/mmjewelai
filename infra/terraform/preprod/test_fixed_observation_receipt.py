import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta

from observation_plan_receipt import IMAGE_NAMES, IMAGE_ROOT, WORKFLOW_PATH, approved_outputs


class ObservationReceiptTest(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        repo = {"id": 1373425115, "full_name": "mlevin09/mmjewelai"}
        self.now = datetime(2026, 12, 6, 7, tzinfo=UTC)
        self.run = {
            "id": 123456,
            "run_attempt": 1,
            "head_sha": self.sha,
            "head_branch": "jewelai-v2",
            "path": WORKFLOW_PATH,
            "event": "workflow_dispatch",
            "repository": repo,
            "head_repository": repo,
            "status": "completed",
            "conclusion": "success",
            "created_at": (self.now - timedelta(hours=1)).isoformat(),
        }
        self.receipt = {
            "source_sha": self.sha,
            "preflight_run": "123456",
            "preflight_attempt": "1",
            "generation": "345678",
            "plan_sha256": "b" * 64,
            "configuration_sha256": "c" * 64,
            "images": {
                role: f"{IMAGE_ROOT}/{name}@sha256:" + "d" * 64
                for role, name in IMAGE_NAMES.items()
            },
        }
        self.env = {
            "GITHUB_REPOSITORY": repo["full_name"],
            "GITHUB_REPOSITORY_ID": str(repo["id"]),
            "GITHUB_REF": "refs/heads/jewelai-v2",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_SHA": self.sha,
            "GITHUB_RUN_ID": "123457",
            "OBSERVE_QWEN_AUTHORITY": "true",
            "ROTATE_FIXED_RECEIPT": "false",
            "APPLY_REVIEWED_OBSERVATION": "true",
            "STATE_BUCKET": "approved-test-bucket",
        }
        self.jobs = [
            {"name": "plan", "conclusion": "success"},
            {"name": "apply", "conclusion": "skipped"},
        ]

    def verify(self, **overrides):
        options = {
            "receipt": self.receipt,
            "env": self.env,
            "read_run": lambda _: self.run,
            "read_jobs": lambda *_: self.jobs,
            "read_image": lambda image: image.split("@")[1],
            "now": self.now,
        }
        return approved_outputs(**(options | overrides))

    def test_replays_exact_generation_checksums_and_image_refs(self):
        outputs = self.verify()
        self.assertEqual(outputs["plan_generation"], "345678")
        self.assertEqual(outputs["plan_sha256"], self.receipt["plan_sha256"])
        self.assertEqual(outputs["deployment_config_sha256"], self.receipt["configuration_sha256"])
        self.assertEqual(
            outputs["plan_object"],
            f"gs://approved-test-bucket/deployment-plans/preprod/1373425115/123456/1/{self.sha}/preprod.tfplan",
        )
        for role, image in self.receipt["images"].items():
            self.assertEqual(outputs[f"{role}_image"], image)
        self.assertEqual(
            outputs["observation_plan_expires_at"],
            int((self.now + timedelta(hours=23)).timestamp()),
        )

    def test_refuses_nonprotected_same_run_and_incompatible_mode(self):
        for change in (
            {"APPLY_REVIEWED_OBSERVATION": "false"},
            {"OBSERVE_QWEN_AUTHORITY": "false"},
            {"ROTATE_FIXED_RECEIPT": "true"},
            {"GITHUB_REF": "refs/heads/codex/draft"},
            {"GITHUB_EVENT_NAME": "push"},
            {"GITHUB_RUN_ID": "123456"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(env=self.env | change)

    def test_refuses_unverified_image_or_plan_reference(self):
        for change in (
            {"source_sha": "b" * 40},
            {"preflight_run": "123456/../../other"},
            {"generation": ""},
            {"plan_sha256": "bad"},
            {"images": self.receipt["images"] | {"api": f"{IMAGE_ROOT}/jewelai-api:mutable"}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(receipt=self.receipt | change)
        with self.assertRaisesRegex(ValueError, "image unavailable"):
            self.verify(read_image=lambda _: "sha256:" + "e" * 64)

    def test_refuses_attempt_that_reached_apply_or_is_stale_or_wrong_sha(self):
        for change in (
            {"head_sha": "b" * 40},
            {"run_attempt": 2},
            {"created_at": (self.now - timedelta(days=1)).isoformat()},
            {"conclusion": "failure"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                changed_run = self.run | change
                self.verify(read_run=lambda _, run=changed_run: run)
        jobs = deepcopy(self.jobs)
        jobs[1]["conclusion"] = "success"
        with self.assertRaisesRegex(ValueError, "must have skipped apply"):
            self.verify(read_jobs=lambda *_: jobs)
