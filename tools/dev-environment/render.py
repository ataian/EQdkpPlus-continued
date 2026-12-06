"""Materialize a committed functional-testing candidate for the existing installer."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ASSET_ROOT = "tools/dev-environment"
BASE = "a2dc5c1fcc5486c2a8d0871f58d1e48576cfce45"
ITEMS_FIX = "plugins/raidlogimport/includes/rli_item.class.php"
ITEMS_FIX_BLOB = b"fc5416e4a04e459803907e241c7cd6835df69068"


def git(checkout, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", "-C", checkout, *args], env=env)


def render(project, checkout, revision, destination):
    assert project.resolve(strict=True) == project
    assert checkout.resolve(strict=True) == checkout == project / "src/portal"
    assert git(checkout, "rev-parse", "--show-toplevel").decode().strip() == str(checkout)
    assert re.fullmatch(r"[0-9a-f]{40}", revision)
    assert git(checkout, "rev-parse", "--verify", revision + "^{commit}").decode().strip() == revision
    assert git(checkout, "merge-base", BASE, revision).decode().strip() == BASE
    assert not destination.exists() and not destination.is_symlink()
    assert destination.parent.resolve(strict=True) == destination.parent
    assert destination.parent.stat().st_uid == os.geteuid()
    assert destination.parent.stat().st_mode & 0o077 == 0
    assert not any(c in str(project) for c in '"\\$\n\r')
    changed = git(checkout, "diff", "--name-only", "-z", BASE, revision).split(b"\0")[:-1]
    if os.fsencode(ITEMS_FIX) in changed:
        assert git(checkout, "rev-parse", f"{revision}:{ITEMS_FIX}").strip() == ITEMS_FIX_BLOB
        changed.remove(os.fsencode(ITEMS_FIX))
    assert changed and all(path.startswith(os.fsencode(ASSET_ROOT + "/")) for path in changed)
    install = project / "dev"
    definition = git(checkout, "show", f"{revision}:{ASSET_ROOT}/Dockerfile")
    model_id = "dev-" + hashlib.sha256(os.fsencode(install)).hexdigest()[:24]
    substitutions = {
        b"@PROJECT@": os.fsencode(project),
        b"@CHECKOUT@": os.fsencode(checkout),
        b"@CANDIDATE@": revision.encode(),
        b"@MODEL_ID@": model_id.encode(),
        b"@PORTAL_IMAGE@": model_id.encode() + b"-tools:" + hashlib.sha256(definition).hexdigest().encode(),
        b"@DATA_FOLDER@": hashlib.md5(b"eqdkp10_portaldev", usedforsecurity=False).hexdigest().encode(),
    }
    destination.mkdir(mode=0o700)
    for line in git(checkout, "ls-tree", "-r", "-z", revision, "--", ASSET_ROOT).split(b"\0"):
        if not line:
            continue
        metadata, raw_path = line.split(b"\t", 1)
        mode, kind, object_id = metadata.split()
        relative = Path(os.fsdecode(raw_path)).relative_to(ASSET_ROOT)
        if relative == Path("render.py") or relative.parts[0] == "toolkit":
            continue
        assert kind == b"blob" and mode in (b"100644", b"100755")
        data = git(checkout, "cat-file", "blob", object_id.decode())
        for token, value in substitutions.items():
            data = data.replace(token, value)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if mode == b"100755" else 0o644)
    for name in ("dev.json", "compose.yaml"):
        json.loads((destination / name).read_bytes())
    print("Installer render materialized")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("revision")
    parser.add_argument("destination", type=Path)
    options = parser.parse_args()
    render(options.project, options.checkout, options.revision, options.destination)
