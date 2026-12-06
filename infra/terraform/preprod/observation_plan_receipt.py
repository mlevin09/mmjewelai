"""Create a sanitized observation-plan receipt and recover a separately approved saved plan."""

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from check_fixed_receipt_rotation import IMAGE_NAMES, IMAGE_ROOT
from fixed_release_inputs import canonical, matches, unique_keys
from prepare_fixed_receipt_rotation import WORKFLOW_PATH, read_published_digest, read_release

RECEIPT_FIELDS = {
    "source_sha",
    "preflight_run",
    "preflight_attempt",
    "generation",
    "plan_sha256",
    "configuration_sha256",
    "images",
}


def validate(receipt, source_sha):
    if (
        set(receipt) != RECEIPT_FIELDS
        or not matches(r"[0-9a-f]{40}", source_sha)
        or receipt["source_sha"] != source_sha
        or not all(
            matches(r"[1-9][0-9]{0,19}", receipt[name])
            for name in ("preflight_run", "preflight_attempt", "generation")
        )
        or not all(
            matches(r"[a-f0-9]{64}", receipt[name])
            for name in ("plan_sha256", "configuration_sha256")
        )
        or set(receipt["images"]) != set(IMAGE_NAMES)
    ):
        raise ValueError("exact observation receipt required")
    for role, name in IMAGE_NAMES.items():
        prefix = f"{IMAGE_ROOT}/{name}@"
        image = receipt["images"][role]
        if not image.startswith(prefix) or not matches(
            r"sha256:[0-9a-f]{64}", image.removeprefix(prefix)
        ):
            raise ValueError("unreviewed observation image")


def read_attempt_jobs(run_id, attempt):
    req = Request(
        f"https://api.github.com/repos/mlevin09/mmjewelai/actions/runs/{run_id}/attempts/{attempt}/jobs",
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urlopen(req, timeout=20) as response:
        return json.load(response)["jobs"]


def approved_outputs(receipt, *, env, read_run, read_jobs, read_image, now):
    sha = env["GITHUB_SHA"]
    validate(receipt, sha)
    if (
        env["GITHUB_EVENT_NAME"] != "workflow_dispatch"
        or env["GITHUB_REF"] != "refs/heads/jewelai-v2"
        or env["GITHUB_REPOSITORY"] != "mlevin09/mmjewelai"
        or env["OBSERVE_QWEN_AUTHORITY"] != "true"
        or env["ROTATE_FIXED_RECEIPT"] != "false"
        or env["APPLY_REVIEWED_OBSERVATION"] != "true"
        or receipt["preflight_run"] == env["GITHUB_RUN_ID"]
    ):
        raise ValueError("observation requires a separate protected apply dispatch")
    run_id, attempt = int(receipt["preflight_run"]), int(receipt["preflight_attempt"])
    run = read_run(run_id)
    started = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
    age = now - started
    if (
        run["id"] != run_id
        or run["run_attempt"] != attempt
        or run["head_sha"] != sha
        or run["head_branch"] != "jewelai-v2"
        or run["event"] != "workflow_dispatch"
        or run["path"] != WORKFLOW_PATH
        or run["repository"]["full_name"] != env["GITHUB_REPOSITORY"]
        or str(run["repository"]["id"]) != env["GITHUB_REPOSITORY_ID"]
        or run["head_repository"]["full_name"] != env["GITHUB_REPOSITORY"]
        or run["status"] != "completed"
        or run["conclusion"] != "success"
        or not timedelta(0) <= age < timedelta(days=1)
    ):
        raise ValueError("stale or mismatched preflight run")
    jobs = read_jobs(run_id, attempt)
    if len(jobs) != 2 or {j["name"]: j["conclusion"] for j in jobs} != {
        "plan": "success",
        "apply": "skipped",
    }:
        raise ValueError("reviewed attempt must have skipped apply")
    for image in receipt["images"].values():
        if read_image(image) != image.split("@", 1)[1]:
            raise ValueError("reviewed immutable image unavailable")

    bucket, repo_id = env["STATE_BUCKET"], env["GITHUB_REPOSITORY_ID"]
    if not matches(r"[a-z0-9][a-z0-9.-]+", bucket) or not matches(r"[0-9]+", repo_id):
        raise ValueError("unapproved observation storage context")
    return {
        "plan_object": (
            f"gs://{bucket}/deployment-plans/preprod/{repo_id}/"
            f"{run_id}/{attempt}/{sha}/preprod.tfplan"
        ),
        "plan_sha256": receipt["plan_sha256"],
        "plan_generation": receipt["generation"],
        "deployment_config_sha256": receipt["configuration_sha256"],
        "observation_plan_expires_at": int((started + timedelta(days=1)).timestamp()),
        **{f"{role}_image": image for role, image in receipt["images"].items()},
    }


def main():
    command = sys.argv[1]
    if command == "emit":
        _, _, generation, plan_hash, config_hash, destination = sys.argv
        env = os.environ
        receipt = {
            "source_sha": env["GITHUB_SHA"],
            "preflight_run": env["GITHUB_RUN_ID"],
            "preflight_attempt": env["GITHUB_RUN_ATTEMPT"],
            "generation": generation,
            "plan_sha256": plan_hash,
            "configuration_sha256": config_hash,
            "images": {role: env[f"TF_VAR_{role}_image"] for role in IMAGE_NAMES},
        }
        validate(receipt, env["GITHUB_SHA"])
        Path(destination).write_text(canonical(receipt) + "\n")
        return
    if command == "replay":
        raw = os.environ["OBSERVATION_PLAN_APPROVAL"]
        if len(raw) > 8192:
            raise ValueError("observation review receipt exceeds bound")
        receipt = json.loads(raw, object_pairs_hook=unique_keys)
        outputs = approved_outputs(
            receipt,
            env=os.environ,
            read_run=read_release,
            read_jobs=read_attempt_jobs,
            read_image=read_published_digest,
            now=datetime.now(UTC),
        )
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as file:
            for key, value in outputs.items():
                file.write(f"{key}={value}\n")
        return
    raise ValueError("invalid observation receipt command")


if __name__ == "__main__":
    try:
        main()
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        sys.exit("Protected observation plan receipt rejected")
