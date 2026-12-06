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
OBSERVER_ENV = "LLM_PREPROD_AUTHORITY_OBSERVER_ID"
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


def validate_observer(raw):
    if len(raw) > 512:
        raise ValueError("observer input size")
    approval = json.loads(raw, object_pairs_hook=unique_keys)
    if set(approval) != {"observer_id", "operator_allowlist_sha256"}:
        raise ValueError("observer input shape")
    observer = approval["observer_id"]
    if (
        str(UUID(observer)) != observer
        or digest(canonical([observer])) != approval["operator_allowlist_sha256"]
    ):
        raise ValueError("observer identity binding")
    return canonical({"qwen_authority_observer_id": observer})


def prepare(enabled, raw, destination, *, observe=False):
    if observe:
        if enabled not in {"", "false"} or not raw:
            raise ValueError("observation is separate from the fixed release")
        payload = validate_observer(raw)
    elif enabled in {"", "false"} and not raw:
        print("absent")
        return
    else:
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


def workload_fields(address, values, *, observe=False):
    # All fields outside these few named configuration paths must compare equal.
    fields = deepcopy({key: value for key, value in values.items() if key not in COMPUTED_FIELDS})
    (template,) = fields["template"]
    if address.startswith("google_cloud_run_v2_job."):
        (template,) = template["template"]
    (container,) = template["containers"]
    image = container.pop("image")
    if address == "google_cloud_run_v2_service.api":
        if observe:
            remove_named(container, "env", {OBSERVER_ENV})
        else:
            remove_named(container, "env", API_ENV | {OBSERVER_ENV})
            remove_named(container, "volume_mounts", API_VOLUMES)
            remove_named(template, "volumes", API_VOLUMES)
    if address == "google_cloud_run_v2_job.migration" and not observe:
        remove_named(
            container,
            "env",
            FIXED_ENV | {"LLM_CONTROL_ENABLED", "ST01_CONVERSATION_ACTIVE_PROFILE"},
        )
        remove_named(container, "volume_mounts", MIGRATION_VOLUMES)
        remove_named(template, "volumes", MIGRATION_VOLUMES)
        container.pop("command")
        container.pop("args")
    if not observe and address in {
        "google_cloud_run_v2_service.api",
        "google_cloud_run_v2_job.migration",
    }:
        for mount in container.get("volume_mounts", []):
            # The provider reports the existing Cloud SQL root mount as either
            # an empty string or null. Preserve every nonempty subdirectory.
            if (
                mount["name"] == "cloudsql"
                and mount["mount_path"] == "/cloudsql"
                and mount.get("sub_path") in (None, "")
            ):
                mount.pop("sub_path", None)
    return image, fields


def has_unknown(value):
    if isinstance(value, dict):
        return any(has_unknown(child) for child in value.values())
    if isinstance(value, list):
        return any(has_unknown(child) for child in value)
    return value is not False


def check_workload_change(address, change, images, *, observe=False):
    if address == "google_cloud_run_v2_service.api" and not observe:
        (container,) = change["after"]["template"][0]["containers"]
        if any(entry["name"] == OBSERVER_ENV for entry in container.get("env", [])):
            raise ValueError("ordinary fixed release cannot retain the bootstrap observer")
    unknown = {
        key: value for key, value in change["after_unknown"].items() if key not in COMPUTED_FIELDS
    }
    if has_unknown(unknown):
        raise ValueError("unknown Cloud Run configuration")
    _, before = workload_fields(address, change["before"], observe=observe)
    image, after = workload_fields(address, change["after"], observe=observe)
    if before != after:
        raise ValueError("unapproved Cloud Run configuration change")
    if not matches(r"[^@\s]+@sha256:[a-f0-9]{64}", image) or image != images[IMAGE_ROLE[address]]:
        raise ValueError("Cloud Run image does not match the protected release digest")
    if address == "google_cloud_run_v2_job.migration" and not observe:
        (container,) = change["after"]["template"][0]["template"][0]["containers"]
        if container["command"] != [
            "python",
            "-I",
            "-m",
            "jewelai_api.llm_fixed_release",
        ] or container["args"] != ["migrate"]:
            raise ValueError("migration job default must only run Alembic")


def verify_observation_refresh(drift):
    """Allow only observed provider metadata refreshes, never a configuration delta."""
    qwen_address = "google_compute_address.qwen_caller_ipv4[0]"
    qwen_firewalls = {
        "google_compute_firewall.qwen_caller_deny_egress[0]",
        "google_compute_firewall.qwen_caller_deny_ingress[0]",
    }
    empty_firewall_fields = {
        "source_ranges",
        "source_service_accounts",
        "source_tags",
        "target_service_accounts",
    }
    for item in drift:
        address = item["address"]
        change = item["change"]
        if change["actions"] != ["update"]:
            raise ValueError("unexpected observation refresh action")
        before, after = (deepcopy(change[side]) for side in ("before", "after"))
        if address in IMAGE_ROLE and address.startswith("google_cloud_run_v2_job."):
            for values in (before, after):
                values.pop("execution_count", None)
                values.pop("latest_created_execution", None)
        elif address == qwen_address:
            vm = "/projects/mmjewellai-preprod/zones/europe-west1-b/instances/jewelai-llm-lab"
            users = after.get("users", [])
            if len(users) != 1 or not users[0].endswith(vm):
                raise ValueError("unexpected Qwen address attachment")
            for values in (before, after):
                values.pop("users", None)
                if values.get("labels") in (None, {}):
                    values.pop("labels", None)
        elif address in qwen_firewalls:
            for values in (before, after):
                for name in empty_firewall_fields:
                    if values.get(name) in (None, []):
                        values.pop(name, None)
        elif address == "google_sql_database_instance.production":
            for values in (before, after):
                values.pop("available_maintenance_versions", None)
                (settings,) = values["settings"]
                settings.pop("version", None)
        if before != after:
            raise ValueError("configuration drift in observation plan")


def verify_observation(plan, expected, images):
    variables = plan["variables"]
    if (
        set(expected) != {"qwen_authority_observer_id"}
        or variables["fixed_qwen"]["value"] is not None
        or any(
            variables[f"{role}_image"]["value"] != images[role] for role in ("api", "web", "worker")
        )
        or variables["llm_platform_operator_ids"]["value"] != []
        or variables["llm_control_enabled"]["value"] is not True
        or plan.get("complete") is not True
        or any(v["actions"] != ["no-op"] for v in plan.get("output_changes", {}).values())
    ):
        raise ValueError("observation must use the disabled baseline")
    verify_observation_refresh(plan.get("resource_drift", []))
    api = "google_cloud_run_v2_service.api"
    (change,) = [item["change"] for item in plan["resource_changes"] if item["address"] == api]
    if change["actions"] != ["update"]:
        raise ValueError("observation requires an exact API update")
    values = []
    for side in ("before", "after"):
        (container,) = change[side]["template"][0]["containers"]
        env = container.get("env", [])
        config = {entry["name"]: entry for entry in env}
        if len(config) != len(env) or config.keys() & {
            "LLM_FIXED_PROFILE_JSON",
            "ST01_QWEN_FIXED_BEARER",
            "LLM_CONTROLLER_ENDPOINT",
        }:
            raise ValueError("observation must have no serving authority")
        if any(
            config[name]["value"] != value
            for name, value in {
                "JEWELAI_ENVIRONMENT": "preprod",
                "LLM_CONTROL_ENABLED": "true",
                "ST01_CONVERSATION_ACTIVE_PROFILE": "disabled",
                "ST01_CONVERSATION_PROFILES_JSON": "[]",
                "LLM_PLATFORM_OPERATOR_IDS_JSON": "[]",
            }.items()
        ):
            raise ValueError("observation must retain the disabled API configuration")
        values.append(config.get(OBSERVER_ENV))
    if values != [None, {"name": OBSERVER_ENV, "value": expected["qwen_authority_observer_id"]}]:
        after = values[1]
        # The provider may serialize unconfigured value_source as an empty block.
        if (
            values[0] is not None
            or not after
            or after.get("value_source") != []
            or {key: value for key, value in after.items() if key != "value_source"}
            != {"name": OBSERVER_ENV, "value": expected["qwen_authority_observer_id"]}
        ):
            raise ValueError("unapproved observation principal delta")


def plan_summary(plan, expected, images, *, observe=False):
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
    if observe:
        verify_observation(plan, expected, images)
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
        check_workload_change(item["address"], change, images, observe=observe)
        summary.append({"address": item["address"], "actions": actions})
    return sorted(summary, key=lambda item: item["address"])


if __name__ == "__main__":
    try:
        mode = os.getenv("OBSERVE_QWEN_AUTHORITY", "false")
        if mode not in {"true", "false"}:
            raise ValueError("invalid observation mode")
        observe = mode == "true"
        if sys.argv[1] == "prepare":
            prepare(
                os.getenv("FIXED_QWEN_ENABLED", ""),
                os.getenv("FIXED_QWEN_INPUTS", ""),
                Path(sys.argv[2]),
                observe=observe,
            )
        elif sys.argv[1] == "check-plan":
            with Path(sys.argv[2]).open() as handle:
                expected = json.load(handle)
            images = {role: os.environ[f"TF_VAR_{role}_image"] for role in ("api", "web", "worker")}
            print(
                json.dumps(
                    plan_summary(json.load(sys.stdin), expected, images, observe=observe), indent=2
                )
            )
        else:
            raise ValueError("unknown command")
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        # The input, plan variables and exception values can contain private data.
        sys.exit("Protected fixed Qwen inputs or plan rejected")
