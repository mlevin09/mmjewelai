"""Prepare private preprod inputs and limit the fixed release plan to existing workloads."""

import hashlib
import json
import os
import re
import sys
from copy import deepcopy
from pathlib import Path
from uuid import UUID

FIXED_FIELDS = {
    "conversation",
    "binding",
    "bearer_version",
    "ca_version",
    "release_receipt_pin_version",
    "release_operator_pin_version",
    "operator_allowlist_sha256",
}
PROFILE_FIELDS = {
    "engine",
    "approved",
    "profile_id",
    "endpoint",
    "model",
    "model_sha256",
    "runtime_build",
    "context_tokens",
    "auth_mode",
    "auth_env",
}
# Match the named Qwen runtime limits. The API parity test checks both validators.
NUMERIC_LIMITS = {
    "context_tokens": (int, 256, 131072),
    "timeout_seconds": (float, 0, 240),
    "max_tokens": (int, 64, 1024),
    "reply_max_tokens": (int, 64, 512),
    "max_response_bytes": (int, 1024, 65536),
    "temperature": (float, 0, 2),
    "top_p": (float, 0, 1),
    "top_k": (int, 0, 1000),
    "min_p": (float, 0, 1),
    "presence_penalty": (float, -2, 2),
    "repeat_penalty": (float, 0, 2),
    "seed": (int, 0, 2**31 - 1),
    "max_attempts": (int, 1, 1),
}
POSITIVE_FIELDS = {"timeout_seconds", "top_p", "repeat_penalty"}
BOOL_FIELDS = {"cache_prompt", "enable_thinking", "stream"}
IMAGE_ROLE = {
    "google_cloud_run_v2_service.api": "api",
    "google_cloud_run_v2_service.worker": "worker",
    "google_cloud_run_v2_service.web": "web",
    "google_cloud_run_v2_job.migration": "api",
    "google_cloud_run_v2_job.outbox": "api",
    "google_cloud_run_v2_job.stale": "worker",
    "google_cloud_run_v2_job.reconcile": "worker",
    "google_cloud_run_v2_job.cleanup": "worker",
}
# Read-only fields from the pinned Google provider's Cloud Run v2 schema.
COMPUTED_FIELDS = {
    "conditions",
    "create_time",
    "creator",
    "delete_time",
    "effective_annotations",
    "effective_labels",
    "etag",
    "execution_count",
    "expire_time",
    "generation",
    "last_modifier",
    "latest_created_execution",
    "latest_created_revision",
    "latest_ready_revision",
    "observed_generation",
    "reconciling",
    "terminal_condition",
    "terraform_labels",
    "traffic_statuses",
    "uid",
    "update_time",
    "uri",
    "urls",
}
FIXED_ENV = {
    "LLM_FIXED_PROFILE_JSON",
    "LLM_PLATFORM_OPERATOR_IDS_JSON",
    "ST01_CONVERSATION_PROFILES_JSON",
}
API_ENV = FIXED_ENV | {
    "LLM_RUNTIME_CA_FILE",
    "ST01_QWEN_FIXED_BEARER",
    "ST01_QWEN_FIXED_BEARER_VERSION",
}
API_VOLUMES = {"qwen-ca"}
MIGRATION_VOLUMES = {"fixed-receipt-pin", "fixed-operators-pin"}


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def valid_numeric_fields(profile):
    for key in profile.keys() & NUMERIC_LIMITS.keys():
        kind, minimum, maximum = NUMERIC_LIMITS[key]
        value = profile[key]
        types = (int, float) if kind is float else (int,)
        if (
            type(value) not in types
            or not minimum <= value <= maximum
            or (key in POSITIVE_FIELDS and value == 0)
        ):
            # A finite interval also rejects NaN, infinities and oversized integers.
            return False
    return profile.get("max_tokens", 512) < profile["context_tokens"]


def validate(raw):
    if len(raw) > 16000:
        raise ValueError("input size")
    inputs = json.loads(raw, object_pairs_hook=unique_keys)
    if set(inputs) != {"fixed_qwen", "llm_platform_operator_ids"}:
        raise ValueError("input shape")
    fixed = inputs["fixed_qwen"]
    operators = inputs["llm_platform_operator_ids"]
    if set(fixed) != FIXED_FIELDS or type(operators) is not list or len(operators) != 1:
        raise ValueError("fixed release shape")
    if str(UUID(operators[0])) != operators[0]:
        raise ValueError("operator identity format")
    if digest(canonical(operators)) != fixed["operator_allowlist_sha256"]:
        raise ValueError("operator digest mismatch")
    for name in (
        "bearer_version",
        "ca_version",
        "release_receipt_pin_version",
        "release_operator_pin_version",
    ):
        if not matches(r"[1-9][0-9]{0,11}", fixed[name]):
            raise ValueError("numeric version required")
    binding = fixed["binding"]
    if set(binding) != {"profile_id", "epoch", "ca_sha256", "host_sha256", "credential_version"}:
        raise ValueError("binding shape")
    if (
        str(UUID(binding["epoch"])) != binding["epoch"]
        or binding["credential_version"] != fixed["bearer_version"]
        or not all(matches(r"[0-9a-f]{64}", binding[key]) for key in ("ca_sha256", "host_sha256"))
    ):
        raise ValueError("binding pins")
    conversation = fixed["conversation"]
    if (
        set(conversation) != {"active_profile", "profiles"}
        or conversation["active_profile"] != "disabled"
    ):
        raise ValueError("startup profile must be disabled")
    profiles = conversation["profiles"]
    if type(profiles) is not list or len(profiles) != 1:
        raise ValueError("exactly one profile required")
    profile = profiles[0]
    if (
        not isinstance(profile, dict)
        or not PROFILE_FIELDS
        <= profile.keys()
        <= PROFILE_FIELDS | NUMERIC_LIMITS.keys() | BOOL_FIELDS
    ):
        raise ValueError("profile fields")
    if (
        profile["engine"] != "llama_cpp"
        or profile["approved"] is not True
        or profile["endpoint"] != "https://10.90.0.61:8443/v1/chat/completions"
        or profile["auth_mode"] != "bearer_env"
        or profile["auth_env"] != "ST01_QWEN_FIXED_BEARER"
        or profile["profile_id"] != binding["profile_id"]
        or not matches(r"[a-z][a-z0-9_-]{0,63}", profile["profile_id"])
        or not all(
            matches(r"[A-Za-z0-9_./:+-]{1,100}", profile[k]) for k in ("model", "runtime_build")
        )
        or not matches(r"[0-9a-f]{64}", profile["model_sha256"])
        or profile.get("stream", False) is not False
        or any(type(profile[key]) is not bool for key in profile.keys() & BOOL_FIELDS)
        or not valid_numeric_fields(profile)
    ):
        raise ValueError("profile binding")
    fixed["binding_json"] = canonical(fixed.pop("binding"))
    fixed["conversation_json"] = canonical(fixed.pop("conversation"))
    return canonical(inputs)


def prepare(enabled, raw, destination):
    if enabled in {"", "false"} and not raw:
        print("absent")
        return
    if enabled != "true" or not raw:
        raise ValueError("input and enable flag must be provided together")
    payload = validate(raw)
    with os.fdopen(
        os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as handle:
        handle.write(payload)
    print(digest(payload))


def remove_named(block, key, allowed):
    block[key] = sorted(
        (entry for entry in block.get(key, []) if entry["name"] not in allowed),
        key=lambda entry: entry["name"],
    )


def workload_fields(address, values):
    # All fields outside these few named configuration paths must compare equal.
    fields = deepcopy({key: value for key, value in values.items() if key not in COMPUTED_FIELDS})
    (template,) = fields["template"]
    if address.startswith("google_cloud_run_v2_job."):
        (template,) = template["template"]
    (container,) = template["containers"]
    image = container.pop("image")
    if address == "google_cloud_run_v2_service.api":
        remove_named(container, "env", API_ENV)
        remove_named(container, "volume_mounts", API_VOLUMES)
        remove_named(template, "volumes", API_VOLUMES)
    if address == "google_cloud_run_v2_job.migration":
        remove_named(
            container,
            "env",
            FIXED_ENV | {"LLM_CONTROL_ENABLED", "ST01_CONVERSATION_ACTIVE_PROFILE"},
        )
        remove_named(container, "volume_mounts", MIGRATION_VOLUMES)
        remove_named(template, "volumes", MIGRATION_VOLUMES)
        container.pop("command")
        container.pop("args")
    return image, fields


def has_unknown(value):
    if isinstance(value, dict):
        return any(has_unknown(child) for child in value.values())
    if isinstance(value, list):
        return any(has_unknown(child) for child in value)
    return value is not False


def check_workload_change(address, change, images):
    unknown = {
        key: value for key, value in change["after_unknown"].items() if key not in COMPUTED_FIELDS
    }
    if has_unknown(unknown):
        raise ValueError("unknown Cloud Run configuration")
    _, before = workload_fields(address, change["before"])
    image, after = workload_fields(address, change["after"])
    if before != after:
        raise ValueError("unapproved Cloud Run configuration change")
    if not matches(r"[^@\s]+@sha256:[a-f0-9]{64}", image) or image != images[IMAGE_ROLE[address]]:
        raise ValueError("Cloud Run image does not match the protected release digest")
    if address == "google_cloud_run_v2_job.migration":
        (container,) = change["after"]["template"][0]["template"][0]["containers"]
        if container["command"] != [
            "python",
            "-I",
            "-m",
            "jewelai_api.llm_fixed_release",
        ] or container["args"] != ["migrate"]:
            raise ValueError("migration job default must only run Alembic")


def plan_summary(plan, expected, images):
    if (
        not matches(r"1\.[0-9]+", plan.get("format_version"))
        or plan.get("errored", False)
        or plan.get("complete") is False
        or plan.get("deferred_changes")
        or plan.get("action_invocations")
        or type(plan.get("resource_changes")) is not list
    ):
        raise ValueError("incomplete or unsupported Terraform plan")
    effective = {key: plan["variables"][key]["value"] for key in expected}
    if canonical(effective) != canonical(expected):
        raise ValueError("saved plan does not contain the protected inputs")
    summary = []
    for item in plan["resource_changes"]:
        change = item["change"]
        actions = change["actions"]
        if item.get("previous_address") or item.get("deposed") or change.get("importing"):
            raise ValueError("unapproved Terraform state operation")
        if actions == ["no-op"] or (item["mode"] == "data" and actions == ["read"]):
            continue
        if item["mode"] != "managed" or actions != ["update"] or item["address"] not in IMAGE_ROLE:
            raise ValueError("unapproved Terraform resource action")
        check_workload_change(item["address"], change, images)
        summary.append({"address": item["address"], "actions": actions})
    return sorted(summary, key=lambda item: item["address"])


if __name__ == "__main__":
    try:
        if sys.argv[1] == "prepare":
            prepare(
                os.getenv("FIXED_QWEN_ENABLED", ""),
                os.getenv("FIXED_QWEN_INPUTS", ""),
                Path(sys.argv[2]),
            )
        elif sys.argv[1] == "check-plan":
            with Path(sys.argv[2]).open() as handle:
                expected = json.load(handle)
            images = {role: os.environ[f"TF_VAR_{role}_image"] for role in ("api", "web", "worker")}
            print(json.dumps(plan_summary(json.load(sys.stdin), expected, images), indent=2))
        else:
            raise ValueError("unknown command")
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        # The input, plan variables and exception values can contain private data.
        sys.exit("Protected fixed Qwen inputs or plan rejected")
