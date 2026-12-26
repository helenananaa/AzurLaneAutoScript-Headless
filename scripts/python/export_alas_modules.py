#!/usr/bin/env python3
"""Rebuild or check the disjoint ALAS module patches from an edited pinned checkout."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

if __package__:
    from .build_alas_patch_series import ROOT, SCHEMA, canonical_json
    from .verify_alas_patch_tree import pinned_upstream_commit
else:
    from build_alas_patch_series import ROOT, SCHEMA, canonical_json
    from verify_alas_patch_tree import pinned_upstream_commit

ALAS = Path("integration/alas")
SERIES = ALAS / "series"
HEADER = re.compile(rb"^diff --git a/([a-zA-Z0-9_./-]+) b/\1\n", re.MULTILINE)


def owners(root=ROOT):
    """Review ownership explicitly, including moves between modules on upstream updates."""
    data = json.loads((root / SERIES / "modules.json").read_text(encoding="utf-8"))
    result = {}
    if not isinstance(data, dict) or not data:
        raise ValueError("Expected non-empty ALAS module inventory")
    for group, paths in data.items():
        if not re.fullmatch(r"[a-z][a-z0-9-]*/[a-z][a-z0-9-]*", group):
            raise ValueError(f"Invalid ALAS patch module {group}")
        if not isinstance(paths, list) or not paths or sorted(paths) != paths:
            raise ValueError(f"Missing or unsorted ALAS paths for {group}")
        for path in paths:
            if not re.fullmatch(r"alas\.py|(?:module|campaign)/(?:\w+/)*\w+\.py", path, re.ASCII):
                raise ValueError(f"Invalid ALAS source path {path}")
            if path in result:
                raise ValueError(f"Multiple ALAS patch owners for {path}")
            result[path] = group
    return result


def split(diff, ownership):
    matches = list(HEADER.finditer(diff))
    if not matches or matches[0].start() or len(matches) != diff.count(b"diff --git "):
        raise ValueError("Unrecognized ALAS diff headers")
    chunks = {}
    for i, match in enumerate(matches):
        path = match[1].decode("ascii")
        end = matches[i + 1].start() if i + 1 < len(matches) else len(diff)
        part = diff[match.start():end]
        if path in chunks or not re.match(rb"index [0-9a-f]{40}\.\.[0-9a-f]{40} 100644\n--- a/", part[match.end()-match.start():]):
            raise ValueError(f"Expected a single text modification for {path}")
        chunks[path] = part
    if chunks.keys() != ownership.keys():
        raise ValueError(f"Review modules.json for changed paths: {sorted(chunks.keys() ^ ownership.keys())}")
    members = {}
    for path, group in ownership.items():
        key = SERIES / (group + ".patch")
        members[key] = members.get(key, b"") + chunks[path]
    return members


def export(source, *, write=False, root=ROOT):
    def git(*args):
        return subprocess.run(["git", "-C", str(source), *args], check=True, stdout=subprocess.PIPE).stdout

    commit = pinned_upstream_commit(root)
    if git("rev-parse", "HEAD").decode().strip() != commit:
        raise ValueError("ALAS checkout differs from the locked upstream")
    if git("ls-files", "--others", "--exclude-standard", "--", "*.py"):
        raise ValueError("Untracked ALAS source files cannot be exported")
    git("diff", "--check", commit, "--")
    diff = git("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--full-index", "--no-renames",
               "--diff-algorithm=myers", "--indent-heuristic", "--src-prefix=a/", "--dst-prefix=b/",
               "--unified=3", commit, "--")
    members = split(diff, owners(root))
    manifest = {
        "schema": SCHEMA, "upstream_commit": commit,
        "members": [
            {"order": i, "path": path.as_posix(), "sha256": hashlib.sha256(data).hexdigest()}
            for i, (path, data) in enumerate(members.items(), 1)
        ],
    }
    combined = b"".join(members.values())
    outputs = {
        **members,
        SERIES / "series.json": canonical_json(manifest).encode(),
        ALAS / "0001-semantic-oracle-hooks.patch": combined,
    }
    for path, data in outputs.items():
        target = root / path
        if not target.resolve().is_relative_to((root / ALAS).resolve()):
            raise ValueError(f"Patch output escaped integration/alas: {path}")
        if target.is_file() and target.read_bytes() == data:
            continue
        if not write:
            raise ValueError(f"Generated ALAS patch differs: {path}")
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
    return {"members": len(members), "files": len(HEADER.findall(diff)),
            "combined_sha256": hashlib.sha256(combined).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--write", action="store_true", help="Replace reviewed members, manifest and combined patch")
    args = parser.parse_args()
    print(canonical_json(export(args.source, write=args.write)), end="")
