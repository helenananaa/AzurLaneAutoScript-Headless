"""Android stores ANGLE selections as two parallel, device-wide CSV lists."""
from __future__ import annotations

import re

DRIVER = "angle_debug_package"
PACKAGES = "angle_gl_driver_selection_pkgs"
VALUES = "angle_gl_driver_selection_values"
DIALOG = "show_angle_in_use_dialog_box"


def entries(settings):
    names = (settings.get(PACKAGES) or "").split(",") if settings.get(PACKAGES) else []
    values = (settings.get(VALUES) or "").split(",") if settings.get(VALUES) else []
    if (len(names) != len(values) or len(set(names)) != len(names)
            or any(not re.fullmatch(r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", n) for n in names)
            or any(v not in ("angle", "native", "default") for v in values)):
        raise ValueError("Android 图形驱动列表不完整或存在重复项，请检查开发者选项。")
    return dict(zip(names, values))


def matches(settings, expected):
    try:
        return (settings.get(DRIVER) == expected[DRIVER] and settings.get(DIALOG) == expected[DIALOG]
                and entries(settings).get(expected[PACKAGES]) == "angle")
    except ValueError:
        return False


def _write(settings, routes):
    return {**settings, PACKAGES: ",".join(routes) or None, VALUES: ",".join(routes.values()) or None}


def enable(settings, expected):
    routes = entries(settings)
    if settings.get(DRIVER) not in ("", None, expected[DRIVER]):
        raise ValueError("已有其他 ANGLE 组件在使用，已保留原图形设置。")
    if "angle" in routes.values() and not settings.get(DRIVER):
        raise ValueError("其他应用正在使用系统 ANGLE，不能替换其驱动。")
    routes[expected[PACKAGES]] = "angle"
    return _write({**settings, DRIVER: expected[DRIVER], DIALOG: expected[DIALOG]}, routes)


def restore(settings, package, previous=None, baseline=None):
    """Undo the selected package only, even when clients are removed out of order."""
    routes = entries(settings)
    old = entries(previous or {}).get(package)
    if old and old != "angle":
        routes[package] = old
    else:
        routes.pop(package, None)
    result = _write(settings, routes)
    if "angle" not in routes.values():
        base = baseline or previous or {}
        result[DRIVER] = base.get(DRIVER)
        result[DIALOG] = base.get(DIALOG)
    return result
