"""One audited owner and one full-index diff per patched ALAS file."""
import hashlib
import json
from pathlib import Path
import re

import pytest

from scripts.python.build_alas_patch_series import (
    ROOT, AlasPatchSeriesError, check_materialized_blobs, validate_manifest,
)
from scripts.python.export_alas_modules import ALAS, SERIES, HEADER, owners, split

COMBINED = ROOT / ALAS / "0001-semantic-oracle-hooks.patch"


def test_modules_are_disjoint_and_match_the_complete_reviewed_surface():
    owner = owners()
    assert len(owner) == 149
    assert len(set(owner.values())) == 35
    assert set(name.split("/")[0] for name in owner.values()) == {
        "runtime", "base", "dock", "sortie", "activities", "opsi",
    }
    # No task may patch a device boundary or silently ship a second scheduler.
    assert {p for p, name in owner.items() if name == "runtime/device"} == {
        "module/base/base.py", "module/ocr/ocr.py", "module/device/device.py",
        "module/device/input.py", "module/device/control.py", "module/device/screenshot.py",
        "module/device/platform/platform_base.py",
    }
    assert owner["alas.py"] == "runtime/scheduler"
    assert owner["module/handler/login.py"] == "runtime/login"
    assert owner["module/eventstory/eventstory_base.py"] == "activities/events"
    assert owner["module/map/map_fleet_preparation.py"] == "sortie/map"
    assert not any("island" in p or "event_20260813_cn" in p for p in owner)
    actual = [match[1].decode("ascii") for match in HEADER.finditer(COMBINED.read_bytes())]
    assert len(actual) == len(set(actual))
    assert set(owner) == set(actual)


def test_exact_members_and_order_can_be_reconstructed_from_combined_patch():
    data = COMBINED.read_bytes()
    rebuilt = split(data, owners())
    _, members = validate_manifest(ROOT / SERIES / "series.json")
    assert list(rebuilt.items()) == [(Path(path), content) for _, path, _, _, content in members]
    assert set(rebuilt) == {file.relative_to(ROOT) for file in (ROOT / SERIES).rglob("*.patch")}
    assert b"".join(rebuilt.values()) == data


def test_module_export_rejects_unknown_duplicate_or_removed_source():
    data = COMBINED.read_bytes()
    first = next(HEADER.finditer(data))[1].decode()
    with pytest.raises(ValueError, match="Multiple|single text"):
        split(data + data, owners())
    for path in (first, "module/unreviewed.py"):
        mapping = owners()
        if path == first:
            del mapping[path]
        else:
            mapping[path] = "runtime/device"
        with pytest.raises(ValueError, match="modules.json"):
            split(data, mapping)
    with pytest.raises(ValueError, match="single text"):
        split(re.sub(rb"index [a-f0-9]{40}", b"index deadbeef", data, count=1), owners())


def test_every_index_names_the_exact_pristine_and_installed_blobs():
    from tests.alas_test_source import patched_alas_root, pinned_alas_root

    def blob(path):
        data = path.read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

    upstream = pinned_alas_root()
    patched = patched_alas_root()
    paths = {}
    for part in COMBINED.read_bytes().split(b"diff --git ")[1:]:
        line, index = part.splitlines()[:2]
        path = line.split()[0].decode()[2:]
        match = re.fullmatch(rb"index ([0-9a-f]{40})\.\.([0-9a-f]{40}) 100644", index)
        assert match, path
        assert tuple(x.decode() for x in match.groups()) == (blob(upstream / path), blob(patched / path)), path
        paths[path] = True
    assert paths.keys() == owners().keys()


def test_invalid_module_inventory_is_rejected(tmp_path):
    directory = tmp_path / SERIES
    directory.mkdir(parents=True)
    for entries in ({"../escape": ["alas.py"]}, {"runtime/device": ["../bad.py"]},
                    {"runtime/device": ["alas.py"], "other/task": ["alas.py"]}):
        (directory / "modules.json").write_text(json.dumps(entries), encoding="utf-8")
        with pytest.raises(ValueError):
            owners(tmp_path)


def test_exact_blob_check_detects_edits_to_an_already_patched_file(tmp_path):
    path = tmp_path / "alas.py"
    patch = tmp_path / "test.patch"
    data = b"print(1)\n"
    digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    diff = (f"diff --git a/alas.py b/alas.py\n"
            f"index {'0' * 40}..{digest} 100644\n"
            "--- a/alas.py\n+++ b/alas.py\n@@ -1 +1 @@\n-print(0)\n+print(1)\n").encode()
    patch.write_bytes(diff)
    path.write_bytes(data)
    assert check_materialized_blobs(tmp_path, patch) == 1
    path.write_bytes(b"print(2)\n")
    with pytest.raises(AlasPatchSeriesError, match="differs.*alas.py"):
        check_materialized_blobs(tmp_path, patch)
    path.write_bytes(data)
    patch.write_bytes(diff * 2)
    with pytest.raises(AlasPatchSeriesError, match="Duplicate"):
        check_materialized_blobs(tmp_path, patch)
    patch.write_bytes(diff.replace(digest.encode(), digest[:7].encode()))
    with pytest.raises(AlasPatchSeriesError, match="full-index"):
        check_materialized_blobs(tmp_path, patch)
