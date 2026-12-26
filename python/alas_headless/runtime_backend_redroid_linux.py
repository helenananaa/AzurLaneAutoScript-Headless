"""Native Linux Docker transport. Recovery, readiness and ownership use the shared Project backend."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from .runtime_backend import BackendKind, RuntimeProbeResult
from .runtime_backend_adb import RuntimeBackendNotReady, RuntimeIdentityMismatch
from .runtime_backend_redroid_wsl import WslRedroidBackend


class LinuxRedroidBackend(WslRedroidBackend):
    container_prefix = "alas-redroid-linux-"

    def __init__(self, config, *args, **kwargs):
        if (config.distro != "Linux" or config.container_id != "alas-redroid-linux-" + config.project_instance
                or Path(config.userdata_path).name != config.project_instance + "-data"
                or config.host_class != "linux-docker" or config.unity_command_line != "-force-gfx-st"):
            raise ValueError("Linux Redroid identity mismatch")
        super().__init__(config, *args, **kwargs)

    def _wsl(self, label, *argv):
        # The parent defines all Docker/ADB queries. Only the host transport changes.
        if sys.platform != "linux":
            raise RuntimeBackendNotReady("linux-host-required")
        return self._command(label.replace("wsl-", "linux-"), argv)

    def probe_host(self):
        probe = super().probe_host()
        return RuntimeProbeResult(probe.available, BackendKind.REDROID,
                                  "ready" if probe.available else "linux-docker-unavailable",
                                  {"host_class": self.host_class, "container_engine": "linux-docker"})

    def _validate_image_and_container(self, *, starting=False):
        from .console.files import ConsoleError
        from .linux_kernel_config import verify
        info = super()._validate_image_and_container()
        if self.config.project_artifact_directory is None:
            descriptor = info.get("Config") or {}
            label = (descriptor.get("Labels") or {}).get("io.github.alas-headless.runtime")
            if (label not in ("redroid-wsl", "redroid-linux")
                    or descriptor.get("Image") != self.config.image_manifest_digest):
                raise RuntimeIdentityMismatch("linux-project-identity-changed")
        try:
            verify(info, Path(self.config.userdata_path), self.config.image_manifest_digest, starting=starting)
        except (OSError, ValueError, KeyError, TypeError, EOFError, ConsoleError) as exc:
            raise RuntimeIdentityMismatch("linux-kernel-config-mismatch") from exc
        return info

    def existing_project(self):
        self._validate_container_and_userdata()
        return {"initially_running": self._task_running(),
                "image_manifest_digest": self.config.image_manifest_digest}

    def _manager(self, label, action):
        # Never create, remove or recreate a container during an ordinary restart.
        info = self._validate_image_and_container(starting=action == "Start")
        identity = info.get("Id", "")
        if not re.fullmatch("[0-9a-f]{64}", identity):
            raise RuntimeIdentityMismatch("linux-container-id-unavailable")
        if action == "Start":
            self._clear_stale_transport()
            args = ("start", identity)
        elif action == "Stop":
            args = ("stop", "--timeout", "10", identity)
        else:
            raise ValueError("unknown Docker action")
        self._require_success(self._command(label, ("docker", "--host", "unix:///var/run/docker.sock", *args),
                                            timeout_seconds=100, mutating=True), "linux-container-action-failed")

    def qualification_plan(self, runtime_lock):
        plan = super().qualification_plan(runtime_lock)
        plan["container_engine"] = "linux-docker"
        plan["state_changes"] = [item.replace("wsl-docker", "linux-docker") for item in plan["state_changes"]]
        return plan
