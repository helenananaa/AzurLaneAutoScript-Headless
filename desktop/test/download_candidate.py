"""Fetch a specific draft into a fresh hosted runner. No publish permission is used."""
import json
import os
import re
import subprocess
from pathlib import Path

from qualify import REPO, ROOT, digest, files, require


def main():
    ident, sha = os.environ["DRAFT_ID"], os.environ["SUMS_SHA"]
    require(re.fullmatch("[1-9][0-9]*", ident) and re.fullmatch("[a-f0-9]{64}", sha), "Bad candidate parameters")
    api = ["gh", "api"]
    base = "repos/" + REPO + "/releases/"
    doc = json.loads(subprocess.check_output([*api, base + ident]))
    ver = json.loads((ROOT / "desktop/package.json").read_bytes())["version"]
    require(doc["draft"] and doc["tag_name"] == "v" + ver and
            doc["target_commitish"] == os.environ["GITHUB_SHA"], "Wrong draft or commit")
    assets = {a["name"]: a["id"] for a in doc["assets"]}
    expect = ["SHA256SUMS", *files(ver)]
    require(set(assets) == set(expect), "Draft asset set differs")
    folder = Path(os.environ["RUNNER_TEMP"]) / "candidate"
    folder.mkdir()
    for name in expect:
        dest = folder / name
        with dest.open("xb") as out:
            subprocess.run([*api, base + "assets/" + str(int(assets[name])), "-H",
                            "Accept: application/octet-stream"], stdout=out, check=True)
        if name == "SHA256SUMS":
            require(digest(dest).hexdigest() == sha, "Wrong candidate")


if __name__ == "__main__":
    main()
