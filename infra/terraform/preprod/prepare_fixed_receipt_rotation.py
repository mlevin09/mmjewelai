"""Verify review inputs and live image identity for the protected rotation mode."""

import argparse
import json
import os
import subprocess
from copy import deepcopy
from pathlib import Path
from urllib.request import Request, urlopen

from check_fixed_receipt_rotation import IMAGE_NAMES, IMAGE_ROOT
from fixed_release_inputs import canonical, digest, matches, unique_keys

WORKFLOW_PATH = ".github/workflows/deploy-preprod.yml"
SERVICES = {
    "api": "jewelai-preprod-api",
    "worker": "jewelai-preprod-generation-worker",
    "web": "jewelai-preprod-web",
}


def review_inputs(raw, sha, proposed):
    approval = json.loads(raw, object_pairs_hook=unique_keys)
    if (
        set(approval)
        != {
            "commit",
            "previous_sha256",
            "previous_version",
            "release_commit",
            "release_run",
            "workloads",
        }
        or not matches(r"[a-f0-9]{40}", approval["release_commit"])
        or type(approval["release_run"]) is not int
        or approval["release_run"] <= 0
        or not matches(r"[a-f0-9]{40}", sha)
        or approval["commit"] != sha
        or set(approval["workloads"]) != set(SERVICES)
    ):
        raise ValueError("exact reviewed deployment identity required")
    previous = deepcopy(proposed)
    old, new = approval["previous_version"], proposed["fixed_qwen"]["release_receipt_pin_version"]
    if not all(matches(r"[1-9][0-9]{0,11}", value) for value in (old, new)) or int(new) <= int(old):
        raise ValueError("rotation needs an older reviewed numeric version")
    previous["fixed_qwen"]["release_receipt_pin_version"] = old
    if digest(canonical(previous)) != approval["previous_sha256"]:
        raise ValueError("other protected configuration changed")
    for role, value in approval["workloads"].items():
        if set(value) != {"configured", "resolved", "revision"}:
            raise ValueError("incomplete reviewed workload identity")
        prefix = f"{IMAGE_ROOT}/{IMAGE_NAMES[role]}@sha256:"
        if any(
            not matches(prefix + r"[a-f0-9]{64}", value[key]) or not value[key].startswith(prefix)
            for key in ("configured", "resolved")
        ) or not matches(SERVICES[role] + r"-[a-z0-9-]+", value["revision"]):
            raise ValueError("unreviewable image or revision reference")
    return approval, previous


def read_release(run_id):
    request = Request(
        f"https://api.github.com/repos/mlevin09/mmjewelai/actions/runs/{run_id}",
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def read_published_digest(tagged_image):
    return subprocess.check_output(
        [
            "gcloud",
            "artifacts",
            "docker",
            "images",
            "describe",
            tagged_image,
            "--project=mmjewellai-preprod",
            "--format=value(image_summary.digest)",
        ],
        stderr=subprocess.DEVNULL,
        timeout=40,
        text=True,
    ).strip()


def verify_release(approval, run, published_digest):
    if (
        run["id"] != approval["release_run"]
        or run["path"] != WORKFLOW_PATH
        or run["head_branch"] != "jewelai-v2"
        or run["head_sha"] != approval["release_commit"]
        or run["repository"]["full_name"] != "mlevin09/mmjewelai"
        or run["head_repository"]["full_name"] != "mlevin09/mmjewelai"
        or run["status"] != "completed"
        or run["conclusion"] != "success"
        or run["event"] not in {"push", "workflow_dispatch"}
    ):
        raise ValueError("approved preprod source release was not published")
    for role, name in IMAGE_NAMES.items():
        tagged = f"{IMAGE_ROOT}/{name}:{approval['release_commit']}"
        approved = approval["workloads"][role]["configured"]
        if published_digest(tagged) != approved.split("@", 1)[1]:
            raise ValueError("published source digest differs from review")


def read_resource(kind, name):
    return json.loads(
        subprocess.check_output(
            [
                "gcloud",
                "run",
                kind,
                "describe",
                name,
                "--project=mmjewellai-preprod",
                "--region=europe-west1",
                "--format=json",
            ],
            stderr=subprocess.DEVNULL,
            timeout=40,
        )
    )


def verify_live(approval, describe=read_resource):
    images = {}
    for role, service_name in SERVICES.items():
        expected = approval["workloads"][role]
        service = describe("services", service_name)
        status = service["status"]
        (traffic,) = status["traffic"]
        (configured,) = service["spec"]["template"]["spec"]["containers"]
        revision = expected["revision"]
        if (
            service["metadata"]["name"] != service_name
            or str(service["metadata"]["generation"]) != str(status["observedGeneration"])
            or status["latestCreatedRevisionName"] != revision
            or status["latestReadyRevisionName"] != revision
            or traffic["revisionName"] != revision
            or traffic["percent"] != 100
            or traffic.get("tag")
            or configured["image"] != expected["configured"]
        ):
            raise ValueError("deployed service differs from review")
        actual = describe("revisions", revision)
        (container,) = actual["spec"]["containers"]
        if (
            actual["metadata"]["name"] != revision
            or actual["metadata"]["labels"]["serving.knative.dev/service"] != service_name
            or actual["status"]["imageDigest"] != expected["resolved"]
            or container["image"] not in {expected["configured"], expected["resolved"]}
        ):
            raise ValueError("serving revision digest differs from review")
        images[role] = expected["configured"]
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory
    try:
        proposed = json.loads((directory / "preprod-fixed-qwen.tfvars.json").read_text())
        approval, previous = review_inputs(
            os.environ["FIXED_ROTATION_REVIEW"], os.environ["GITHUB_SHA"], proposed
        )
        verify_release(approval, read_release(approval["release_run"]), read_published_digest)
        images = verify_live(approval)
        for path, data in (
            ("preprod-fixed-rotation-previous.json", previous),
            ("preprod-fixed-rotation-images.json", images),
        ):
            with os.fdopen(
                os.open(directory / path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
            ) as handle:
                handle.write(canonical(data))
        print(digest(canonical(approval)))
    except (
        AttributeError,
        KeyError,
        OSError,
        ValueError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        raise SystemExit(
            f"Protected receipt rotation preparation rejected ({type(exc).__name__})"
        ) from None


if __name__ == "__main__":
    main()
