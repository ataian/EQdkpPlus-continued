"""Capture scoped rollback inputs and verify installation without reading the Maker binding file."""

import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys

from stage import digest, manifest, read_regular, require, verify_toolkit

SCOPE = {
    "AGENTS.md", "compose.yaml", "helpers/check.sh", "helpers/portal.sh", "helpers/smoke.py",
    "helpers/stressfrei/portal_ops.py", "helpers/stressfrei/restore.py",
    "helpers/stressfrei/smoke.py", "helpers/stressfrei/synthetic.py",
}
RETAINED = {"helpers/" + name for name in ("operator.py", "controls.py", "synthetic.py")}
CHECKPOINT = "942f4ad22addf47db9c8e4653448feddaf7cd46c"
CHECKPOINT_SHA = "3f72ad7dd72858699c70af4c0473b2b549b81d8837890980be6e70d169ec2f36"


def expected_files(toolkit, render, target, settings):
    installer = runpy.run_path(str(toolkit / "scripts/install.py"))
    files = {relative: read_regular(toolkit / "scripts" / source)
             for relative, source in installer["SCRIPTS"].items()}
    files |= {relative: read_regular(render / relative) for relative in installer["RENDERED"]}
    files["toolchain.md"] = (read_regular(toolkit / "references/toolchain.md")[0], 0o644)
    guide, _ = read_regular(render / "AGENTS.md")
    files["AGENTS.md"] = (installer["guide"](target, settings, guide).encode(), 0o644)
    for path in (render / "helpers").rglob("*"):
        if not path.is_dir():
            relative = str(path.relative_to(render))
            require(relative not in files, "render collides with reserved toolkit path")
            files[relative] = read_regular(path)
    return files


def write_json(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def verify_pointer(checkout, target):
    pointer = "For containerized builds, checks and tests, read [the dev guide](../../dev/AGENTS.md)."
    content = read_regular(checkout / "AGENTS.md")[0].decode()
    require(content.count(pointer) == 1 and (checkout / "../../dev/AGENTS.md").resolve() == target / "AGENTS.md",
            "installed guide pointer differs")


def scope_hash(files, scope):
    return digest("".join(f"{digest(files[name][0])}  {name}\n" for name in sorted(scope)).encode())


def main(verb, project, commit, bundle, render_sha, toolkit_sha):
    require(bundle.resolve() == bundle and bundle.stat().st_uid == os.geteuid()
            and stat.S_IMODE(bundle.stat().st_mode) == 0o700, "expected a private artifact directory")
    render, toolkit, record = (bundle / name for name in ("render", "toolkit", "before"))
    require(manifest(render) == render_sha and manifest(toolkit) == toolkit_sha, "verified artifact digest differs")
    verify_toolkit(toolkit, corrected=True, v5_canonical=True)
    checkout, target = project / "src/portal", project / "dev"

    def git(*args):
        return subprocess.check_output(["git", "-C", checkout, *args]).decode().strip()

    require(project.resolve() == project and target.resolve() == target and target.is_dir()
            and git("rev-parse", "--show-toplevel") == str(checkout)
            and git("rev-parse", "HEAD") == commit and git("rev-parse", "HEAD^") == CHECKPOINT
            and git("branch", "--show-current") == "dev/portal-environment"
            and not git("status", "--porcelain", "--untracked-files=all"),
            "candidate checkout or install location differs")
    verify_pointer(checkout, target)
    source_config, _ = read_regular(render / "dev.json")
    settings = json.loads(source_config)
    require("engine" not in settings, "render contains an engine binding")
    installed_config, installed_mode = read_regular(target / "dev.json")
    current = json.loads(installed_config)
    require("engine" in current, "installed configuration has no engine binding")
    del current["engine"]
    require(current == settings, "installed project configuration differs from the render")
    identity = {
        "commit": commit, "render_sha256": render_sha, "toolkit_sha256": toolkit_sha,
        "installed_config_sha256": digest(installed_config), "installed_config_mode": installed_mode,
        "retained": {name: scope_hash({name: read_regular(target / name)}, {name}) for name in sorted(RETAINED)},
    }
    expected = expected_files(toolkit, render, target, settings)
    current_files = {name: read_regular(target / name) for name in expected
                     if (target / name).exists() or (target / name).is_symlink()}
    changed = {name for name in current_files if current_files[name] != expected[name]}
    missing = expected.keys() - current_files.keys()

    if verb == "capture":
        require(changed == SCOPE and not missing
                and all(current_files[name][1] == expected[name][1] for name in SCOPE),
                "installer replacement scope differs")
        require(scope_hash(current_files, SCOPE) == CHECKPOINT_SHA,
                "installed checkpoint differs from the approved replacement scope")
        record.mkdir(mode=0o700)
        rollback = record / "rollback-render"
        (rollback / "helpers/stressfrei").mkdir(parents=True)
        (rollback / "dev.json").write_bytes(source_config)
        for name in sorted(SCOPE):
            payload, mode = current_files[name]
            path = rollback / name
            path.write_bytes(payload)
            path.chmod(mode)
        write_json(record / "approved-before.json", {"files": {name: digest(current_files[name][0]) for name in sorted(SCOPE)}})
        write_json(record / "rollback-before.json", {"files": {name: digest(expected[name][0]) for name in sorted(SCOPE)}})
        write_json(record / "identity.json", identity)
        print(f"Scoped before-state SHA-256 {scope_hash(current_files, SCOPE)}")
    elif verb == "readback":
        require(not changed and not missing, "installed bytes or modes differ from the approved render and corrected toolkit")
        require(json.loads(read_regular(record / "identity.json")[0]) == identity,
                "candidate or opaque installed configuration changed across publication")
        print(f"Installed replacement scope SHA-256 {scope_hash(current_files, SCOPE)}")
        print("Installed launcher, unchanged configuration and resolving guide pointer verified")
    else:
        raise ValueError("expected capture or readback")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        verb, project, commit, bundle, render_sha, toolkit_sha = sys.argv[1:]
        main(verb, Path(project), commit, Path(bundle), render_sha, toolkit_sha)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Publication readback failed: {error}")
