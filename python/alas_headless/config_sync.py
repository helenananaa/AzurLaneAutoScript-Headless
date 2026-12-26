"""Coordinate native ALAS config writes with live edits to the same profile."""

from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

PROTOCOL = "alas-config-lock/v1"


def replace_settings(temporary, destination, *, verify=None):
    """Like ALAS deploy.atomic, tolerate a Windows reader holding the old file.

    The caller retains its profile lock and cleans up the temporary file.
    A competing edit during a retry must still invalidate an autosave.
    """
    for attempt in range(5):
        if verify is not None:
            verify()
        try:
            os.replace(temporary, destination)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 4:
                raise
            time.sleep(0.05 * 2**attempt)


@contextmanager
def profile_lock(path: Path):
    """Lock a separate file because ALAS replaces the JSON inode on save."""
    lock = path.with_name("." + path.name + ".lock")
    if lock.resolve() != lock:
        raise ValueError("unexpected ALAS configuration lock path")
    with lock.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        # Closing the handle releases the lock, including on worker exit.
        yield


def _version(path):
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


@contextmanager
def sync_native_config(config_class, name: str, path: Path, *, suspended=None):
    """Cover every ALAS config instance, including campaign copies and reloads."""
    load = config_class.load
    save = config_class.save
    should_reload = config_class.should_reload

    def load_profile(config):
        result = load(config)
        from .console.task_fields import resolve_campaign_defaults
        from .task_priority import bind_priority

        resolve_campaign_defaults(config.data, getattr(config, "args", {}))
        bind_priority(config)
        return result

    def read(config):
        if config.config_name != name:
            return load(config)
        with profile_lock(path):
            result = load_profile(config)
            config._headless_version = _version(path)
            return result

    def write(config, mod_name="alas"):
        if config.config_name != name or mod_name != "alas" or not config.modified:
            return save(config, mod_name)
        with profile_lock(path):
            if getattr(config, "_headless_version", None) != _version(path):
                # ALAS load() overlays only its pending modified paths. Calling
                # save() on the stale full document would undo operator edits.
                load_profile(config)
            result = save(config, mod_name)
            config._headless_version = _version(path)
            return result

    def changed(config):
        if config.config_name == name and getattr(config, "_headless_version", None) != _version(path):
            # The upstream watcher rounds to seconds and can start after the
            # change. Return to its normal re-selection path in both cases.
            return True
        return should_reload(config)

    methods = ["load", "save", "should_reload"]
    if suspended is not None:
        get_next_task = config_class.get_next_task
        methods.append("get_next_task")

        def filtered_queue(config):
            if config.config_name != name or not suspended:
                return get_next_task(config)
            # The original queue builder already excludes unavailable commands.
            # Keep this run's suspensions separate from its per-pass skip set.
            previous = getattr(config, "_semantic_unavailable_tasks", set())
            config._semantic_unavailable_tasks = previous | suspended
            try:
                result = get_next_task(config)
                if any(t.command in suspended for t in config.pending_task + config.waiting_task):
                    raise RuntimeError("此 ALAS 版本无法排除已隔离的任务，已停止调度")
                return result
            finally:
                config._semantic_unavailable_tasks = previous

    originals = {key: vars(config_class).get(key) for key in methods}
    if suspended is not None:
        config_class.get_next_task = filtered_queue
    config_class.load, config_class.save, config_class.should_reload = read, write, changed
    try:
        yield
    finally:
        for key, method in originals.items():
            if method is None:
                delattr(config_class, key)
            else:
                setattr(config_class, key, method)


def lock_scheduler(stream, *, release=False):
    """Use the same nonblocking owner lock in the controller and native runner."""
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def endpoint_lock(serial):
    """Also exclude a second local installation with a different ALAS root."""
    if sys.platform.startswith("linux"):
        # Abstract Unix sockets are scoped to the network namespace and released on exit.
        import socket
        import hashlib

        from .console.files import ConsoleError
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as guard:
            try:
                guard.bind("\0alas-adb-" + hashlib.sha256(serial.encode()).hexdigest())
            except OSError as exc:
                raise ConsoleError("该设备已被其他 ALAS 实例占用。") from exc
            yield
        return
    if os.name != "nt":
        yield
        return
    import ctypes
    import hashlib
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    key = hashlib.sha256(serial.encode("utf-8")).hexdigest()
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, "Local\\ALAS-ADB-" + key)
    error = ctypes.get_last_error()
    if not handle:
        raise OSError(error, "cannot reserve ADB endpoint")
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            from .console.files import ConsoleError
            raise ConsoleError("该设备已被其他 ALAS 实例占用。")
        yield
    finally:
        kernel.CloseHandle(handle)
