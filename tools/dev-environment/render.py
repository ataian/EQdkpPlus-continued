"""Materialize a committed functional-testing candidate for the existing installer."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ASSET_ROOT = "tools/dev-environment"
BASE = "a2dc5c1fcc5486c2a8d0871f58d1e48576cfce45"
ITEMS_FIX = "plugins/raidlogimport/includes/rli_item.class.php"
ITEMS_FIX_BLOB = b"fc5416e4a04e459803907e241c7cd6835df69068"
FROZEN = "ba8cec352da9e74d9f55138f51f781369a69f97a"
COMPARISON_PRODUCT = "e8174b83c0e1d39717360dbada16c842af302455"
PREPARED_ENROLLMENT = "36255d300f41e080df62acdec1d43aa49e9b08be"


def git(checkout, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", "-C", checkout, *args], env=env)


def render(project, checkout, revision, destination, *, reference_port=None, enrollment=None,
           prepared_accounts=False, retained_prepared=False):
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
    if not prepared_accounts and os.fsencode(ITEMS_FIX) in changed:
        assert git(checkout, "rev-parse", f"{revision}:{ITEMS_FIX}").strip() == ITEMS_FIX_BLOB
        changed.remove(os.fsencode(ITEMS_FIX))
    if retained_prepared:
        assert prepared_accounts
    if prepared_accounts:
        assert (reference_port == 18084 and enrollment is None
                or reference_port is None and enrollment == (PREPARED_ENROLLMENT if retained_prepared else revision))
        assert not git(checkout, "diff", "--name-only", COMPARISON_PRODUCT, revision,
                       "--", ".", f":(exclude){ASSET_ROOT}/")
    elif enrollment is None:
        assert changed and all(path.startswith(os.fsencode(ASSET_ROOT + "/")) for path in changed)
    else:
        assert reference_port is None and re.fullmatch(r"[0-9a-f]{40}", enrollment)
        assert git(checkout, "merge-base", enrollment, revision).decode().strip() == enrollment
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
        b"@ACCOUNT_SETUP@": b"preserve" if prepared_accounts else b"retire",
        b"@RETAINED_SETUP@": b"1" if retained_prepared else b"0",
        b"@CANDIDATE@": (enrollment or portal_revision).encode(),
        b"@LIVE_REVISION@": (b"${DEV_STRESSFREI_REVISION:?launcher revision required}"
                             if enrollment else portal_revision.encode()),
        b"@INSTALL_REVISION@": revision.encode(),
        b"@SWITCH_ENABLED@": b"1" if enrollment else b"0",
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
    for path in destination.rglob("*"):
        if path.is_dir():
            path.chmod(0o755)
    for name in (("compose.yaml",) if reference_port is not None else ("dev.json", "compose.yaml")):
        json.loads((destination / name).read_bytes())
    print("Installer render materialized")


def reference_render(project, checkout, revision, destination, port, *, prepared_accounts=False,
                     retained_prepared=False):
    parent = project / ".local/php83-main"
    assert destination == parent / "runtime" and port is not None
    assert parent.resolve() == parent and parent.parent.stat().st_uid == os.geteuid()
    parent.mkdir(mode=0o700, exist_ok=True)
    lock = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(lock)
        assert info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700
        fcntl.flock(lock, fcntl.LOCK_EX)
        with TemporaryDirectory(prefix="verify-", dir=parent) as temporary:
            staged = Path(temporary) / "render"
            mode = {"prepared_accounts": True} if prepared_accounts else {}
            if retained_prepared:
                mode["retained_prepared"] = True
            render(project, checkout, revision, staged, reference_port=port, **mode)
            if not os.path.lexists(destination):
                staged.rename(destination)
                return

            def tree(root):
                result = {}
                assert stat.S_IMODE(root.lstat().st_mode) == 0o700
                for path in (root, *root.rglob("*")):
                    info = path.lstat()
                    assert path.resolve() == path and info.st_uid == os.geteuid()
                    assert stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)
                    result[path.relative_to(root)] = (info.st_mode, path.read_bytes() if path.is_file() else None)
                return result

            assert tree(staged) == tree(destination), "existing reference render differs from the committed render"
            print("Matching reference render reused")
    finally:
        os.close(lock)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("revision")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--reference-port", type=int)
    parser.add_argument("--reuse-reference", action="store_true")
    parser.add_argument("--enrollment", help="existing development installation's state enrollment commit")
    parser.add_argument("--prepared-accounts", action="store_true", help="fresh Phase 6 comparison only")
    parser.add_argument("--retained-prepared", action="store_true", help="retain the enrolled Phase 6 comparison")
    options = parser.parse_args()
    if options.reuse_reference:
        assert options.enrollment is None
        reference_render(options.project, options.checkout, options.revision, options.destination, options.reference_port,
                         prepared_accounts=options.prepared_accounts, retained_prepared=options.retained_prepared)
    else:
        render(options.project, options.checkout, options.revision, options.destination,
               reference_port=options.reference_port, enrollment=options.enrollment,
               prepared_accounts=options.prepared_accounts, retained_prepared=options.retained_prepared)
