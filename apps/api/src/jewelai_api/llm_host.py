"""Linux host-only driver for installed systemd llama.cpp units (ADR 0049).

Never imported by Studio composition. The trusted host manifest binds existing
units to exact argv and artifact digests; it installs/downloads nothing. Run with
visibility of all host processes/cgroups and permission for only these units.
"""

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .llm_controller import ControllerUnavailable, expected_identity

STOPPED = {"profile_id": None, "exclusive": True, "quiesced": True}


class HostProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    unit: str = Field(pattern=r"^jewelai-llm-[a-z0-9_-]+\.service$")
    executable: str
    runtime_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    model_path: str
    argv: list[str]

    def validate_config(self, config):
        if (
            not Path(self.executable).is_absolute()
            or not Path(self.model_path).is_absolute()
            or Path(self.executable).name != "llama-server"
            or not self.argv
            or self.argv[0] != self.executable
        ):
            raise ValueError("Absolute installed llama.cpp artifact paths required")
        # A single fixed loopback slot. No aliases/duplicate flags may override pins.
        required = {
            "--model": self.model_path,
            "--alias": config.model,
            "--ctx-size": str(config.context_tokens),
            "--parallel": "1",
            "--host": "127.0.0.1",
            "--port": "8080",
        }
        optional = {"--threads", "--threads-batch", "--n-gpu-layers", "--reasoning-budget"}
        flags = {"--no-webui", "--no-warmup", "--log-disable"}
        values = {}
        args = iter(self.argv[1:])
        for flag in args:
            if flag in values or flag not in required.keys() | optional | flags:
                raise ValueError("Unsupported or duplicate host argument")
            values[flag] = True if flag in flags else next(args, None)
            if flag in optional and not re.fullmatch(r"[0-9]{1,5}", values[flag] or ""):
                raise ValueError("Invalid numeric host argument")
        if any(values.get(k) != v for k, v in required.items()):
            raise ValueError("Host arguments do not match the pinned single slot")


class SystemdRuntimeDriver:
    def __init__(self, registry, manifest, *, runner=subprocess.run, client=None):
        # The same deployment registry may also contain managed vendor routes.
        # Physical manifest/exclusivity still covers every LOCAL profile exactly.
        registry = {key: value for key, value in registry.items() if value[0].provider != "openai"}
        self.profiles = {key: HostProfile.model_validate(row) for key, row in manifest.items()}
        if set(self.profiles) != set(registry) or not self.profiles:
            raise ValueError("Host manifest must cover the exact registry")
        if len({p.unit for p in self.profiles.values()}) != len(self.profiles):
            raise ValueError("Each profile needs a distinct installed unit")
        for key, profile in self.profiles.items():
            profile.validate_config(registry[key][0])
        self.registry, self.runner = registry, runner
        self.client = client or httpx.Client(trust_env=False, follow_redirects=False, timeout=2)
        self.proc = Path("/proc")
        self.cgroups = Path("/sys/fs/cgroup")
        self._digests = {}
        self._builds = {}

    def _systemctl(self, *args):
        try:
            result = self.runner(
                ["/usr/bin/systemctl", *args],
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            )
            return result.stdout
        except (OSError, subprocess.SubprocessError):
            raise ControllerUnavailable("host_command_failed") from None

    def _units(self):
        result = {}
        for key, p in self.profiles.items():
            raw = self._systemctl(
                "show", p.unit, "--property=LoadState,ActiveState,SubState,MainPID,ControlGroup"
            )
            fields = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
            if fields.get("LoadState") != "loaded":
                raise ControllerUnavailable("host_unit_missing")
            result[key] = fields
        return result

    def _workers(self):
        if not (self.proc / "self").exists():
            raise ControllerUnavailable("linux_host_required")
        workers = set()
        for entry in self.proc.iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                comm = (entry / "comm").read_text().strip()
                exe = (entry / "exe").readlink()
                if comm == "llama-server" or exe.name == "llama-server":
                    workers.add(int(entry.name))
            except FileNotFoundError:
                continue  # Exited process or a kernel thread without an executable.
            except PermissionError:
                raise ControllerUnavailable("host_process_visibility_required") from None
        return workers

    def _digest(self, path):
        path = Path(path)
        stat = path.stat()
        key = (
            str(path),
            stat.st_dev,
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
        )
        if key not in self._digests:
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if path.stat() != stat:
                raise ControllerUnavailable("artifact_changed")
            self._digests[key] = digest
        return self._digests[key]

    def _build(self, profile):
        digest = self._digest(profile.executable)
        if digest != profile.runtime_sha256:
            raise ControllerUnavailable("host_artifact_mismatch")
        if digest not in self._builds:
            try:
                result = self.runner(
                    [profile.executable, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=True,
                )
                version = result.stdout + result.stderr
                match = re.search(r"\bbuild\s+(\d+)\b", version)
                if not match:
                    raise ValueError
                self._builds[digest] = "b" + match[1]
            except (OSError, ValueError, subprocess.SubprocessError):
                raise ControllerUnavailable("runtime_build_unverified") from None
        return self._builds[digest]

    def _listeners(self):
        listeners = []
        for family in ("tcp", "tcp6"):
            for line in (self.proc / "net" / family).read_text().splitlines()[1:]:
                fields = line.split()
                if fields[3] == "0A" and fields[1].endswith(":1F90"):
                    listeners.append((fields[1], fields[9]))
        return listeners

    def _owns_listener(self, pid):
        listeners = self._listeners()
        if len(listeners) != 1 or listeners[0][0] != "0100007F:1F90":
            return False
        target = "socket:[" + listeners[0][1] + "]"
        return any(str(fd.readlink()) == target for fd in (self.proc / str(pid) / "fd").iterdir())

    def _json(self, path):
        return json.loads(self._request("GET", path, limit=65536))

    def _request(self, method, path, *, payload=None, timeout=2, limit=65536):
        deadline = time.monotonic() + timeout
        with self.client.stream(
            method,
            "http://127.0.0.1:8080" + path,
            json=payload,
            timeout=timeout,
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise ControllerUnavailable("host_upstream_unavailable")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > limit or time.monotonic() > deadline:
                    raise ControllerUnavailable("host_response_limit")
            return bytes(body)

    def inspect(self):
        try:
            units, workers = self._units(), self._workers()
            running = [(key, row) for key, row in units.items() if row["ActiveState"] == "active"]
            if (
                not running
                and not workers
                and not self._listeners()
                and all(
                    row["ActiveState"] in {"inactive", "failed"}
                    and row["MainPID"] == "0"
                    and not row.get("ControlGroup")
                    for row in units.values()
                )
            ):
                return dict(STOPPED)
            if len(running) != 1:
                raise ValueError
            key, row = running[0]
            p, config = self.profiles[key], self.registry[key][0]
            pid = int(row["MainPID"])
            group = row["ControlGroup"]
            if (
                row["SubState"] != "running"
                or workers != {pid}
                or not group.startswith("/system.slice/")
                or ".." in group.split("/")
                or any(
                    other["ActiveState"] not in {"inactive", "failed"}
                    or other["MainPID"] != "0"
                    or other.get("ControlGroup")
                    for k, other in units.items()
                    if k != key
                )
            ):
                raise ValueError
            # Recursively check cgroups: an expired lease/empty parent is not shutdown.
            members = set()
            for file in (self.cgroups / group.lstrip("/")).rglob("cgroup.procs"):
                members.update(int(n) for n in file.read_text().split())
            process = self.proc / str(pid)
            argv = (process / "cmdline").read_bytes().rstrip(b"\0").decode().split("\0")
            if (
                members != {pid}
                or argv != p.argv
                or (process / "exe").resolve() != Path(p.executable).resolve()
                or self._digest(process / "exe") != p.runtime_sha256
                or self._digest(p.model_path) != config.model_sha256
                or self._build(p) != config.runtime_build
                or not self._owns_listener(pid)
            ):
                raise ValueError
            # Check the inode actually mmap'ed, not merely a replacement at its old path.
            model_stat = Path(p.model_path).stat()
            import os

            device = f"{os.major(model_stat.st_dev):02x}:{os.minor(model_stat.st_dev):02x}"
            if not any(
                parts[3:5] == [device, str(model_stat.st_ino)]
                for line in (process / "maps").read_text().splitlines()
                if len(parts := line.split(maxsplit=5)) >= 5
            ):
                raise ValueError
            if self._json("/health") != {"status": "ok"}:
                raise ValueError
            models = self._json("/v1/models")["data"]
            if len(models) != 1 or models[0]["id"] != config.model:
                raise ValueError
            if self._workers() != {pid} or self._units() != units:
                raise ValueError
            return expected_identity(config)
        except ControllerUnavailable:
            raise
        except (OSError, ValueError, KeyError, IndexError, TypeError, httpx.HTTPError):
            raise ControllerUnavailable("host_identity_unverified") from None

    def stop_all(self):
        # systemctl stop waits for the unit's cgroup shutdown. Verify independently.
        self._systemctl("stop", *sorted(p.unit for p in self.profiles.values()))
        return self.inspect() == STOPPED

    def start(self, config):
        key = config.profile_id
        if self.registry[key] != (config, True) or self.inspect() != STOPPED:
            raise ControllerUnavailable("host_start_fenced")
        p = self.profiles[key]
        if (
            self._digest(p.executable) != p.runtime_sha256
            or self._digest(p.model_path) != config.model_sha256
            or self._build(p) != config.runtime_build
        ):
            raise ControllerUnavailable("host_artifact_mismatch")
        self._systemctl("start", p.unit)
        deadline = time.monotonic() + 60
        while True:
            try:
                if self.inspect() == expected_identity(config):
                    return
            except ControllerUnavailable:
                if time.monotonic() >= deadline:
                    raise
            time.sleep(0.2)

    def infer(self, config, payload):
        return self._request(
            "POST",
            "/v1/chat/completions",
            payload=payload,
            timeout=config.timeout_seconds,
            limit=config.max_response_bytes,
        )
