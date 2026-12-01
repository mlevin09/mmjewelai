"""Explicit startup-only composition over the existing ConversationModel protocol.

This is deployment configuration, not a catalog, user selector or State authority.
Only approved registered profiles may be selected. No model or secret is invented.
"""

import hashlib
import json
import os
from dataclasses import asdict, fields

from .conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from .conversation_qwen import QwenConversationAdapter, QwenConversationConfig

ADAPTERS = {
    "llama_cpp": QwenConversationAdapter,
    "qwen": QwenConversationAdapter,
    "openai": OpenAIConversationAdapter,
}


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate conversational configuration key")
        value[key] = item
    return value


def _load_registry(raw):
    try:
        rows = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(rows, list) or len(rows) > 16:
            raise ValueError
        registry = {}
        local_required = {
            "profile_id",
            "endpoint",
            "model",
            "model_sha256",
            "runtime_build",
            "context_tokens",
        }
        for row in rows:
            if not isinstance(row, dict) or row.get("engine") not in {"llama_cpp", "openai"}:
                raise ValueError
            config_type = (
                OpenAIConversationConfig if row["engine"] == "openai" else QwenConversationConfig
            )
            allowed = {f.name for f in fields(config_type)} - {"provider"}
            required = {"profile_id", "model"} if row["engine"] == "openai" else local_required
            if set(row) - allowed - {"engine", "approved"}:
                raise ValueError
            if not required <= set(row):
                raise ValueError
            if type(row.get("approved")) is not bool:
                raise ValueError
            config = config_type(
                **{k: v for k, v in row.items() if k in allowed}, provider=row["engine"]
            )
            if config.profile_id in registry:
                raise ValueError
            registry[config.profile_id] = (config, row["approved"])
        return registry
    except (TypeError, KeyError, ValueError):
        raise ValueError("Invalid conversational registry") from None


def _selected(registry, active):
    if active == "disabled":
        return None
    try:
        config, approved = registry[active]
        if not approved:
            raise ValueError
        return config
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid, missing or unauthorized conversational profile") from None


def select_profile(raw, active, *, environment=None):
    environment = os.environ if environment is None else environment
    try:
        config = _selected(_load_registry(raw), active)
        if config is not None and config.auth_mode == "bearer_env":
            secret = environment.get(config.auth_env, "")
            if not secret or any(c in secret for c in "\r\n"):
                raise ValueError
        return config
    except (TypeError, KeyError, ValueError):
        raise ValueError("Invalid, missing or unauthorized conversational profile") from None


def describe_registry(raw, active):
    """Non-secret startup configuration evidence, NOT an operational Admin snapshot.

    Does not acquire credentials, probe endpoints, start a model or mutate selection.
    Its fingerprint describes immutable deployment configuration, not a durable CAS
    revision. Unknown health/serving/quality is deliberately not guessed from selection.
    Only a future platform-authorized caller may expose configuration metadata.
    """
    registry = _load_registry(raw)
    config = _selected(registry, active)
    canonical = {
        "selected_profile": active,
        "profiles": [
            {"config": asdict(c), "approved": approved}
            for _, (c, approved) in sorted(registry.items())
        ],
    }
    return {
        "configuration_sha256": hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest(),
        "selected_profile": config.profile_id if config is not None else "disabled",
        "serving_profile": None,
        "profiles": [
            {
                "profile_id": key,
                "provider": c.provider,
                "model": c.model,
                "approved": approved,
                "status": "unknown",
            }
            for key, (c, approved) in sorted(registry.items())
        ],
    }


def compose_conversation_model(config):
    if config is None:
        return None
    try:
        adapter = ADAPTERS[config.provider]
    except KeyError:
        raise ValueError("Unsupported conversational engine") from None
    return adapter(config)
