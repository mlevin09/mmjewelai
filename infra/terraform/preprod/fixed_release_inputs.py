"""Prepare private preprod inputs and limit the fixed release plan to existing workloads."""

import hashlib
import json
import os
import re
import sys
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
    "engine", "approved", "profile_id", "endpoint", "model", "model_sha256",
    "runtime_build", "context_tokens", "auth_mode", "auth_env",
}
OPTIONAL_FIELDS = {
    **dict.fromkeys(("timeout_seconds", "temperature", "top_p", "min_p", "presence_penalty", "repeat_penalty"), (int, float)),
    **dict.fromkeys(("max_tokens", "reply_max_tokens", "max_response_bytes", "top_k", "seed", "max_attempts"), (int,)),
    **dict.fromkeys(("cache_prompt", "enable_thinking", "stream"), (bool,)),
}
UPDATE_ADDRESSES = {
    "google_cloud_run_v2_service.api",
    "google_cloud_run_v2_service.worker",
    "google_cloud_run_v2_service.web",
    "google_cloud_run_v2_job.migration",
    "google_cloud_run_v2_job.outbox",
    "google_cloud_run_v2_job.stale",
    "google_cloud_run_v2_job.reconcile",
    "google_cloud_run_v2_job.cleanup",
}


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
    for name in ("bearer_version", "ca_version", "release_receipt_pin_version", "release_operator_pin_version"):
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
    if set(conversation) != {"active_profile", "profiles"} or conversation["active_profile"] != "disabled":
        raise ValueError("startup profile must be disabled")
    profiles = conversation["profiles"]
    if type(profiles) is not list or len(profiles) != 1:
        raise ValueError("exactly one profile required")
    profile = profiles[0]
    if not isinstance(profile, dict) or not PROFILE_FIELDS <= profile.keys() <= PROFILE_FIELDS | OPTIONAL_FIELDS.keys():
        raise ValueError("profile fields")
    if (
        profile["engine"] != "llama_cpp"
        or profile["approved"] is not True
        or profile["endpoint"] != "https://10.90.0.61:8443/v1/chat/completions"
        or profile["auth_mode"] != "bearer_env"
        or profile["auth_env"] != "ST01_QWEN_FIXED_BEARER"
        or profile["profile_id"] != binding["profile_id"]
        or not matches(r"[a-z][a-z0-9_-]{0,63}", profile["profile_id"])
        or not all(matches(r"[A-Za-z0-9_./:+-]{1,100}", profile[k]) for k in ("model", "runtime_build"))
        or not matches(r"[0-9a-f]{64}", profile["model_sha256"])
        or type(profile["context_tokens"]) is not int
        or not 256 <= profile["context_tokens"] <= 131072
        or profile.get("stream", False) is not False
        or profile.get("max_attempts", 1) != 1
        or any(type(profile[key]) not in OPTIONAL_FIELDS[key] for key in profile.keys() - PROFILE_FIELDS)
        or not 64 <= profile.get("max_tokens", 512) < profile["context_tokens"]
        or profile.get("max_tokens", 512) > 1024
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
    with os.fdopen(os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as handle:
        handle.write(payload)
    print(digest(payload))


def plan_summary(plan, expected):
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
        if item["mode"] != "managed" or actions != ["update"] or item["address"] not in UPDATE_ADDRESSES:
            raise ValueError("unapproved Terraform resource action")
        summary.append({"address": item["address"], "actions": actions})
    return sorted(summary, key=lambda item: item["address"])


if __name__ == "__main__":
    try:
        if sys.argv[1] == "prepare":
            prepare(os.getenv("FIXED_QWEN_ENABLED", ""), os.getenv("FIXED_QWEN_INPUTS", ""), Path(sys.argv[2]))
        elif sys.argv[1] == "check-plan":
            with Path(sys.argv[2]).open() as handle:
                expected = json.load(handle)
            print(json.dumps(plan_summary(json.load(sys.stdin), expected), indent=2))
        else:
            raise ValueError("unknown command")
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        # The input, plan variables and exception values can contain private data.
        sys.exit("Protected fixed Qwen inputs or plan rejected")
