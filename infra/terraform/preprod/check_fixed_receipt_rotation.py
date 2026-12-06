"""Read-only review of a fixed Qwen receipt-mount rotation plan."""

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

from fixed_release_inputs import (
    COMPUTED_FIELDS,
    IMAGE_ROLE,
    canonical,
    matches,
    plan_summary,
)

MIGRATION = "google_cloud_run_v2_job.migration"
RECEIPT_VOLUME = "fixed-receipt-pin"
RECEIPT_SECRET = "jewelai-preprod-qwen-release-receipt-sha256"
IMAGE_ROOT = "europe-west1-docker.pkg.dev/mmjewellai-preprod/jewelai-preprod"
IMAGE_NAMES = {
    "api": "jewelai-api",
    "worker": "jewelai-generation-worker",
    "web": "jewelai-web",
}


def template(address, resource):
    (job_or_service,) = resource["template"]
    if address.startswith("google_cloud_run_v2_job."):
        (container_template,) = job_or_service["template"]
        return container_template
    return job_or_service


def receipt_item(resource, version):
    volumes = template(MIGRATION, resource)["volumes"]
    (volume,) = [v for v in volumes if v["name"] == RECEIPT_VOLUME]
    (secret,) = volume["secret"]
    (item,) = secret["items"]
    if secret["secret"] != RECEIPT_SECRET or item["path"] != "sha256" or item["version"] != version:
        raise ValueError("incorrect receipt mount")
    return item


def verify(plan, previous, proposed, images):
    if set(images) != set(IMAGE_NAMES):
        raise ValueError("missing reviewed image pin")
    for role, name in IMAGE_NAMES.items():
        pin = images[role]
        prefix = f"{IMAGE_ROOT}/{name}@"
        if (
            type(pin) is not str
            or not pin.startswith(prefix)
            or not matches(r"sha256:[a-f0-9]{64}", pin.removeprefix(prefix))
        ):
            raise ValueError("image is outside the pinned preprod registry")
        if plan["variables"][f"{role}_image"]["value"] != pin:
            raise ValueError("plan image input does not match reviewed digest")

    expected_keys = {"fixed_qwen", "llm_platform_operator_ids"}
    if set(previous) != expected_keys or set(proposed) != expected_keys:
        raise ValueError("exact protected inputs required")
    old = previous["fixed_qwen"]["release_receipt_pin_version"]
    new = proposed["fixed_qwen"]["release_receipt_pin_version"]
    if not all(matches(r"[1-9][0-9]{0,11}", v) for v in (old, new)) or int(new) <= int(old):
        raise ValueError("strictly newer numeric receipt version required")
    expected = deepcopy(previous)
    expected["fixed_qwen"]["release_receipt_pin_version"] = new
    if canonical(expected) != canonical(proposed):
        raise ValueError("another protected input changed")

    if (
        plan.get("complete") is not True
        or plan.get("resource_drift")
        or any(x["actions"] != ["no-op"] for x in plan.get("output_changes", {}).values())
    ):
        raise ValueError("incomplete plan, drift, or output changes")
    result = plan_summary(plan, proposed, images)
    if result != [{"address": MIGRATION, "actions": ["update"]}]:
        raise ValueError("expected exactly one migration job update")

    workloads = [r for r in plan["resource_changes"] if r["address"] in IMAGE_ROLE]
    if len(workloads) != len(IMAGE_ROLE) or {r["address"] for r in workloads} != set(IMAGE_ROLE):
        raise ValueError("missing or duplicate workload in full plan")
    for resource in workloads:
        address, change = resource["address"], resource["change"]
        for phase in ("before", "after"):
            (container,) = template(address, change[phase])["containers"]
            if container["image"] != images[IMAGE_ROLE[address]]:
                raise ValueError("workload image would change or differs from reviewed digest")
        if address == MIGRATION:
            before, after = (
                deepcopy({k: v for k, v in change[side].items() if k not in COMPUTED_FIELDS})
                for side in ("before", "after")
            )
            receipt_item(before, old)["version"] = new
            receipt_item(after, new)
            if canonical(before) != canonical(after):
                raise ValueError("migration configuration changed outside receipt mount version")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--proposed", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    args = parser.parse_args()
    try:
        previous, proposed, images = (
            json.loads(path.read_text()) for path in (args.previous, args.proposed, args.images)
        )
        print(json.dumps(verify(json.load(sys.stdin), previous, proposed, images), indent=2))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        raise SystemExit(f"Protected receipt rotation rejected ({type(exc).__name__})") from None


if __name__ == "__main__":
    main()
