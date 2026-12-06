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
FROZEN = "ba8cec352da9e74d9f55138f51f781369a69f97a"


def git(checkout, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", "-C", checkout, *args], env=env)


def render(project, checkout, revision, destination, *, reference_port=None):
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
    image_model = "dev-" + hashlib.sha256(os.fsencode(install)).hexdigest()[:24]
    model_id = image_model + "-php83"
    state = project / ".local/portal-state-php83"
    checks = project / ".local/dev-cache/stressfrei-php83"
    portal_revision = revision
    port = 18083
    if reference_port is not None:
        assert 1024 <= reference_port <= 65535 and reference_port != port
        install = project / ".local/php83-main/runtime"
        assert destination == install
        model_id = "stressfrei-php83-main"
        state = project / ".local/portal-state-php83-main"
        checks = project / ".local/dev-cache/stressfrei-php83-main"
        portal_revision = FROZEN
        port = reference_port
    definition = git(checkout, "show", f"{revision}:{ASSET_ROOT}/Dockerfile")
    substitutions = {
        b"@PROJECT@": os.fsencode(project),
        b"@CHECKOUT@": os.fsencode(checkout),
        b"@INSTALL@": os.fsencode(install),
        b"@STATE@": os.fsencode(state),
        b"@OWNER_CHECKS@": os.fsencode(checks),
        b"@PORT@": str(port).encode(),
        b"@REFERENCE@": b"1" if reference_port is not None else b"0",
        b"@CANDIDATE@": portal_revision.encode(),
        b"@MODEL_ID@": model_id.encode(),
        b"@PORTAL_IMAGE@": image_model.encode() + b"-tools:" + hashlib.sha256(definition).hexdigest().encode(),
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
        if reference_port is not None and relative.name in {"dev.json", "AGENTS.md", "Dockerfile", "Dockerfile.dockerignore"}:
            continue
        assert kind == b"blob" and mode in (b"100644", b"100755")
        data = git(checkout, "cat-file", "blob", object_id.decode())
        for token, value in substitutions.items():
            data = data.replace(token, value)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if mode == b"100755" else 0o644)
    for name in (("compose.yaml",) if reference_port is not None else ("dev.json", "compose.yaml")):
        json.loads((destination / name).read_bytes())
    print("Installer render materialized")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("revision")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--reference-port", type=int)
    options = parser.parse_args()
    render(options.project, options.checkout, options.revision, options.destination, reference_port=options.reference_port)
