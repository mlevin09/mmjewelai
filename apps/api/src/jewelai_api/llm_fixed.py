"""One immutable preprod Qwen profile under the existing database authority."""

import hashlib
import json
import os
import re
import ssl
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from jewelai_persistence.llm_control import ControlUnavailable

from .conversation_profiles import _load_registry, _unique_object, describe_registry, select_profile
from .conversation_qwen import QwenConversationAdapter, QwenConversationConfig

BEARER_ENV = "ST01_QWEN_FIXED_BEARER"
STARTUP_HASH = describe_registry("[]", "disabled")["configuration_sha256"]


@dataclass
class FixedTransportOutcome:
    settled: bool = True

    def can_release(self):
        return self.settled


@dataclass(frozen=True)
class FixedProfile:
    config: QwenConversationConfig
    binding_hash: str
    ca_file: Path | None
    ca_sha256: str
    host_sha256: str
    credential_version: str

    @classmethod
    def load(cls, registry, raw, *, environment, environ=None, runtime=True):
        env = os.environ if environ is None else environ
        if environment != "preprod" or env.get("ST01_CONVERSATION_ACTIVE_PROFILE") != "disabled":
            raise ValueError("Fixed Qwen requires the disabled preprod startup selector")
        data = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(data, dict) or set(data) != {
            "profile_id",
            "epoch",
            "ca_sha256",
            "credential_version",
            "host_sha256",
        }:
            raise ValueError("Exact protected fixed Qwen binding required")
        if (
            any(type(v) is not str for v in data.values())
            or str(UUID(data["epoch"])) != data["epoch"]
            or not re.fullmatch(r"[1-9][0-9]{0,11}", data["credential_version"])
            or any(not re.fullmatch(r"[a-f0-9]{64}", data[k]) for k in ("ca_sha256", "host_sha256"))
        ):
            raise ValueError("Invalid fixed Qwen release identity")
        description = describe_registry(registry, data["profile_id"])
        config = _load_registry(registry)[data["profile_id"]][0]
        if len(description["profiles"]) != 1:
            raise ValueError("One approved fixed Qwen profile required")
        if (
            config.provider != "llama_cpp"
            or config.auth_mode != "bearer_env"
            or config.auth_env != BEARER_ENV
            or config.endpoint != "https://10.90.0.61:8443/v1/chat/completions"
        ):
            raise ValueError("Fixed Qwen requires verified private TLS and a pinned API credential")
        payload = {"mode": "fixed_qwen_v1", "registry": description["configuration_sha256"], **data}
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        ca_file = None
        if runtime:
            select_profile(registry, data["profile_id"], environment=env)
            ca_file = Path(env.get("LLM_RUNTIME_CA_FILE", ""))
            if (
                env.get("ST01_QWEN_FIXED_BEARER_VERSION") != data["credential_version"]
                or not ca_file.is_absolute()
                or not ca_file.is_file()
            ):
                raise ValueError(
                    "Fixed Qwen requires verified private TLS and a pinned API credential"
                )
        result = cls(
            config,
            digest,
            ca_file,
            data["ca_sha256"],
            data["host_sha256"],
            data["credential_version"],
        )
        if runtime:
            result.tls_context()
        return result

    def tls_context(self):
        if self.ca_file is None:
            raise ValueError("Fixed Qwen transport is available only to the API workload")
        ca = self.ca_file.read_bytes()
        if ca.count(b"-----BEGIN CERTIFICATE-----") != 1:
            raise ValueError("Fixed Qwen requires exactly one dedicated CA")
        if hashlib.sha256(ca).hexdigest() != self.ca_sha256:
            raise ValueError("Fixed Qwen CA pin mismatch")
        return ssl.create_default_context(cadata=ca.decode("ascii"))

    def client(self):
        return httpx.Client(
            timeout=self.config.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            verify=self.tls_context(),
        )

    def adapter(self, outcome):
        return QwenConversationAdapter(self.config, client=self.client(), transport_outcome=outcome)

    def verify_transport(self):
        """Verify TLS, exclusive model identity and bearer enforcement without inference."""
        parsed = urlsplit(self.config.endpoint)
        endpoint = f"https://{parsed.netloc}/v1/models"
        try:
            with self.client() as client:
                with client.stream("GET", endpoint) as unauthenticated:
                    if unauthenticated.status_code != 401:
                        raise ControlUnavailable("fixed_credential_not_enforced")
                headers = {"Authorization": "Bearer " + os.environ[BEARER_ENV]}
                with client.stream("GET", endpoint, headers=headers) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 16384:
                            raise ValueError("Fixed Qwen model metadata exceeds the bound")
                entries = json.loads(body)["data"]
                if len(entries) != 1 or entries[0]["id"] != self.config.model:
                    raise ControlUnavailable("fixed_serving_identity_mismatch")
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OSError):
            raise ControlUnavailable("fixed_transport_unverified") from None
