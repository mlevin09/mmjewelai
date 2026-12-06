"""Load a versioned, exact-release Qwen input from the protected preprod identity."""

import json
import os
import subprocess
import sys
from pathlib import Path

import fixed_release_inputs as release


PROJECT = "mmjewellai-preprod"
SECRET = "jewelai-preprod-qwen-deployment-input"
PUBLIC_PROFILE = "infra/terraform/preprod/qwen-public-profile.json"
PUBLIC_FIELDS = {
    "engine", "approved", "model", "runtime_build", "endpoint", "auth_mode", "auth_env",
}
PRIVATE_MODEL_FIELDS = {"profile_id", "model_sha256", "context_tokens"}


def exact_object(raw):
    return json.loads(raw, object_pairs_hook=release.unique_keys)


def combine(raw, public_raw, *, sha, observe):
    if len(raw) > 16000 or not release.matches(r"[a-f0-9]{40}", sha):
        raise ValueError("invalid protected input")
    envelope = exact_object(raw)
    if (
        set(envelope) != {"environment", "sha", "mode", "inputs"}
        or envelope["environment"] != "preprod"
        or envelope["sha"] != sha
        or envelope["mode"] != ("observe" if observe else "fixed")
    ):
        raise ValueError("input does not match the exact preprod release")
    inputs = envelope["inputs"]
    if observe:
        return release.canonical(inputs)

    public = exact_object(public_raw)
    if set(public) != {"environment", "profile"} or public["environment"] != "preprod":
        raise ValueError("invalid public preprod profile")
    profile = public["profile"]
    public_fields = (PUBLIC_FIELDS | release.NUMERIC_LIMITS.keys() | release.BOOL_FIELDS) - PRIVATE_MODEL_FIELDS
    if not PUBLIC_FIELDS <= profile.keys() <= public_fields:
        raise ValueError("private or unknown public profile field")
    if set(inputs) != {"fixed_qwen", "llm_platform_operator_ids", "model_pins"}:
        raise ValueError("unexpected protected field")
    pins = inputs.pop("model_pins")
    if set(pins) != PRIVATE_MODEL_FIELDS:
        raise ValueError("unexpected model pin")
    fixed = inputs["fixed_qwen"]
    if set(fixed) != release.FIXED_FIELDS - {"conversation"}:
        raise ValueError("unexpected protected fixed field")
    fixed["conversation"] = {"active_profile": "disabled", "profiles": [profile | pins]}
    return release.canonical(inputs)


def checked_output(args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=30)


def main(destination):
    enabled = os.getenv("FIXED_QWEN_ENABLED", "")
    version = os.getenv("QWEN_INPUT_VERSION", "")
    mode = os.environ["OBSERVE_QWEN_AUTHORITY"]
    if mode not in {"true", "false"}:
        raise ValueError("invalid observation mode")
    observe = mode == "true"
    if not observe and enabled in {"", "false"} and not version:
        release.prepare(enabled, "", destination)
        return
    if (
        os.environ["PROJECT_ID"] != PROJECT
        or os.environ["GITHUB_REF"] != "refs/heads/jewelai-v2"
        or os.environ["GITHUB_EVENT_NAME"] != "workflow_dispatch"
        or not release.matches(r"[1-9][0-9]{0,11}", version)
        or (enabled not in {"", "false"} if observe else enabled != "true")
    ):
        raise ValueError("invalid protected deployment context")
    sha = os.environ["GITHUB_SHA"]
    if (
        not release.matches(r"[a-f0-9]{40}", sha)
        or os.environ["DEPLOY_CONFIRM_SHA"] != sha
        or checked_output(["git", "rev-parse", "HEAD"]).strip().decode() != sha
    ):
        raise ValueError("checkout does not match protected release")
    public = b"" if observe else checked_output(["git", "show", f"{sha}:{PUBLIC_PROFILE}"])
    if len(public) > 4000:
        raise ValueError("public profile too large")
    raw = checked_output([
        "gcloud", "secrets", "versions", "access", version,
        f"--secret={SECRET}", f"--project={PROJECT}", "--quiet",
    ])
    release.prepare(enabled, combine(raw, public, sha=sha, observe=observe), destination, observe=observe)


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except (AttributeError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        sys.exit("Protected preprod Qwen input rejected or unavailable")
