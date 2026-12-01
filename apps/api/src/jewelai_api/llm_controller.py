"""Separate profile-only controller boundary; no shell/Compute authority in Studio."""

import fcntl
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import Lock

import httpx

from .conversation_profiles import _load_registry, describe_registry


def configuration_hash(config):
    return hashlib.sha256(
        json.dumps(asdict(config), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ControllerUnavailable(RuntimeError):
    pass


class ControllerLoadFailed(ControllerUnavailable):
    """A known failed start followed by verified physical quiescence."""


class ManagedRuntimeController:
    """Existing host integration supplies a trusted driver with stop_all/start/inspect.

    stop_all must wait for actual quiescence, not merely revoke an admission token.
    Persistent fencing and a cross-process file lock serialize every physical change.
    No arbitrary command/parameters accepted from an API caller.
    """

    def __init__(self, registry, driver, ledger, *, environment):
        self.registry = _load_registry(registry)
        self.registry_hash = describe_registry(registry, "disabled")["configuration_sha256"]
        self.environment = environment
        self.driver, self.path, self.lock = driver, Path(ledger), Lock()

    def inspect(self):
        observed = self.driver.inspect()
        if observed == {"profile_id": None, "exclusive": True, "quiesced": True}:
            return observed
        if any(
            approved and config.provider != "openai" and observed == expected_identity(config)
            for config, approved in self.registry.values()
        ):
            return observed
        raise ControllerUnavailable("identity_unverified")

    def _stop(self):
        if self.driver.stop_all() is not True or self.inspect() != {
            "profile_id": None,
            "exclusive": True,
            "quiesced": True,
        }:
            raise ControllerUnavailable("quiescence_unverified")

    @contextmanager
    def exclusive(self):
        """Serialize inference and lifecycle across both host services, without queues."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.lock.acquire(timeout=0.1):
            raise ControllerUnavailable("runtime_busy")
        try:
            with self.path.with_suffix(".lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ControllerUnavailable("runtime_busy") from None
                yield
        finally:
            self.lock.release()

    def infer(self, binding, payload):
        """Accept only the exact completed fence and profile, including A→B→A."""
        with self.exclusive():
            previous = json.loads(self.path.read_text()) if self.path.exists() else {}
            if (
                not previous.get("complete")
                or previous.get("profile_id") is None
                or binding
                != {k: previous[k] for k in ("environment", "fence", "profile_id", "registry_hash")}
                or binding["registry_hash"] != self.registry_hash
            ):
                raise ControllerUnavailable("inference_fenced")
            config, approved = self.registry[binding["profile_id"]]
            if not approved or self.inspect() != expected_identity(config):
                raise ControllerUnavailable("identity_unverified")
            # Only the existing bounded adapter wire is forwarded to the fixed slot.
            if (
                not isinstance(payload, dict)
                or set(payload)
                != {
                    "model",
                    "messages",
                    "max_tokens",
                    "stream",
                    "chat_template_kwargs",
                    "response_format",
                    *config.sampling_parameters(),
                }
                or payload["model"] != config.model
                or payload["stream"] is not False
                or type(payload["max_tokens"]) is not int
                or payload["max_tokens"] not in {config.max_tokens, config.reply_max_tokens}
                or payload["chat_template_kwargs"] != {"enable_thinking": config.enable_thinking}
                or any(payload[k] != v for k, v in config.sampling_parameters().items())
            ):
                raise ControllerUnavailable("inference_configuration_mismatch")
            body = self.driver.infer(config, payload)
            if self.inspect() != expected_identity(config):
                raise ControllerUnavailable("identity_unverified")
            result = json.loads(body)
            if result.get("model") != config.model:
                raise ControllerUnavailable("identity_unverified")
            return body

    def apply(self, environment, fence, transition_id, profile_id, registry_hash):
        from uuid import UUID

        if (
            environment != self.environment
            or type(fence) is not int
            or fence < 1
            or registry_hash != self.registry_hash
        ):
            raise ControllerUnavailable("controller_binding_mismatch")
        UUID(transition_id)
        with self.exclusive():
            previous = json.loads(self.path.read_text()) if self.path.exists() else {}
            if previous and (
                fence < previous["fence"]
                or fence == previous["fence"]
                and (
                    transition_id != previous["transition_id"]
                    or environment != previous["environment"]
                    or profile_id != previous["profile_id"]
                    or registry_hash != previous["registry_hash"]
                )
            ):
                raise ControllerUnavailable("stale_controller_fence")
            identity = dict(
                environment=environment,
                fence=fence,
                transition_id=transition_id,
                profile_id=profile_id,
                registry_hash=registry_hash,
            )
            if previous.get("load_failed") and all(previous[k] == v for k, v in identity.items()):
                self._stop()
                raise ControllerLoadFailed("model_load_failed")
            if previous.get("complete") and all(previous[k] == v for k, v in identity.items()):
                observed = self.driver.inspect()
                if observed == previous["result"]:
                    return observed
            config = None
            if profile_id is not None:
                config, approved = self.registry[profile_id]
                if not approved or config.provider == "openai":
                    raise ControllerUnavailable("unapproved_profile")
            # Durable intent before effects. A crash always repeats stop/verify first.
            self._save({**identity, "complete": False})
            self._stop()
            result = {"profile_id": None, "exclusive": True, "quiesced": True}
            if config:
                try:
                    self.driver.start(config)
                    result = self.driver.inspect()
                    if result != expected_identity(config):
                        raise ControllerUnavailable("identity_unverified")
                except Exception:
                    # A known failed load must not be automatically retried by recovery.
                    self._save({**identity, "complete": False, "load_failed": True})
                    self._stop()
                    raise ControllerLoadFailed("model_load_failed") from None
            self._save({**identity, "complete": True, "result": result})
            return result

    def _save(self, value):
        fd, name = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(value, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)


def expected_identity(config):
    return dict(
        profile_id=config.profile_id,
        model_sha256=config.model_sha256,
        runtime_build=config.runtime_build,
        configuration_sha256=configuration_hash(config),
        exclusive=True,
        quiesced=True,
    )


class HttpsRuntimeController:
    """Private authenticated controller client. Gateway deployment is a separate gate.

    Only environment/fence/transition/profile IDs and registry digest cross this
    boundary. The controller resolves its OWN trusted profile registry and verifies
    lifecycle effects. Credentials differ from inference credentials.
    """

    def __init__(self, endpoint, audience, *, client=None):
        import ipaddress
        from urllib.parse import urlsplit

        u = urlsplit(endpoint)
        address = ipaddress.ip_address(u.hostname or "")
        if (
            u.scheme != "https"
            or not address.is_private
            or address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or u.path
            or u.query
            or u.fragment
            or u.username
            or u.password
            or audience != endpoint
        ):
            raise ValueError("Private exact controller HTTPS origin/audience required")
        self.endpoint, self.audience = endpoint, audience
        from .conversation_qwen import runtime_tls_context

        self.client = client or httpx.Client(
            timeout=5, follow_redirects=False, trust_env=False, verify=runtime_tls_context()
        )

    def _call(self, method, path, payload=None):
        from google.auth.transport.requests import Request
        from google.oauth2.id_token import fetch_id_token

        request = Request()

        def bounded_request(*args, **kwargs):
            kwargs["timeout"] = 5
            return request(*args, **kwargs)

        try:
            token = fetch_id_token(bounded_request, self.audience)
            deadline = time.monotonic() + 5
            with self.client.stream(
                method,
                self.endpoint + path,
                json=payload,
                headers={"Authorization": "Bearer " + token},
                timeout=5,
                follow_redirects=False,
            ) as r:
                status = r.status_code
                data = bytearray()
                for chunk in r.iter_bytes():
                    data.extend(chunk)
                    if len(data) > 4096 or time.monotonic() > deadline:
                        raise ControllerUnavailable("controller_unavailable")
            result = json.loads(data)
            if status == 503 and result == {"error": "model_load_failed", "stopped": True}:
                raise ControllerLoadFailed("model_load_failed")
            if status != 200 or not isinstance(result, dict):
                raise ValueError
            return result
        except ControllerLoadFailed:
            raise
        except Exception:
            raise ControllerUnavailable("controller_unavailable") from None

    def inspect(self):
        return self._call("GET", "/internal/llm/status")

    def apply(self, environment, fence, transition_id, profile_id, registry_hash):
        return self._call(
            "POST",
            "/internal/llm/activate",
            dict(
                environment=environment,
                fence=fence,
                transition_id=transition_id,
                profile_id=profile_id,
                registry_hash=registry_hash,
            ),
        )
