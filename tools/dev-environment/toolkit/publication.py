"""Verify the scoped local install and its rollback inputs."""

import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

from stage import (
    CLONE_READINESS_RUNNER, CLONE_RESTORE_RUNNER, CLONE_REVIEW_RUNNER, FUNCTIONAL_RUNNER, PHP83_STATE_RUNNER,
    PHP83_TOOLS_RUNNER, RETAINED_START_RUNNER, REVISION_SWITCH_RUNNER, RUNNER,
    digest, manifest, read_regular, require, verify_toolkit,
)

RETAINED = {"helpers/" + name for name in ("operator.py", "controls.py", "synthetic.py")}
LOGGING_PRIOR = "f85beacecbbd1cddf30cc926c7321069dc053f64"
LOGGING_TARGET = "76f5ded1858c1a999e785b058eaa0c1919e4267b"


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


def main(verb, project, commit, bundle, render_sha, toolkit_sha, rollback_sha, rollback_toolkit_sha,
         *, historical_logging=False, enrollment=None, prepared_accounts=False, retained_prepared=False):
    require(bundle.resolve() == bundle and bundle.stat().st_uid == os.geteuid()
            and stat.S_IMODE(bundle.stat().st_mode) == 0o700, "expected a private artifact directory")
    render, toolkit, previous, record = (bundle / name for name in ("render", "toolkit", "rollback-render", "before"))
    previous_toolkit = bundle / "rollback-toolkit"
    require(manifest(render) == render_sha and manifest(toolkit) == toolkit_sha
            and manifest(previous) == rollback_sha and manifest(previous_toolkit) == rollback_toolkit_sha,
            "verified artifact digest differs")
    if historical_logging:
        require(commit == LOGGING_TARGET, "unexpected historical logging target")
        verify_toolkit(toolkit, corrected=True, functional=True)
        verify_toolkit(previous_toolkit, corrected=True, functional=True)
    else:
        verify_toolkit(toolkit, corrected=True, php83_tools=True, revision_switch=enrollment is not None,
                       retained_start=retained_prepared)
        prior_runner = digest(read_regular(previous_toolkit / RUNNER)[0])
        verify_toolkit(previous_toolkit, corrected=True, review2=True, functional=prior_runner == FUNCTIONAL_RUNNER,
                       clone_review=prior_runner == CLONE_REVIEW_RUNNER,
                       clone_readiness=prior_runner == CLONE_READINESS_RUNNER, clone_restore=prior_runner == CLONE_RESTORE_RUNNER,
                       php83_state=prior_runner == PHP83_STATE_RUNNER, php83_tools=prior_runner == PHP83_TOOLS_RUNNER,
                       revision_switch=prior_runner == REVISION_SWITCH_RUNNER,
                       retained_start=prior_runner == RETAINED_START_RUNNER)
    checkout, target = project / "src/portal", project / "dev"

    def git(*args):
        return subprocess.check_output(["git", "-C", checkout, *args]).decode().strip()

    require(project.resolve() == project and target.resolve() == target and target.is_dir()
            and git("rev-parse", "--show-toplevel") == str(checkout)
            and git("branch", "--show-current") in {"dev/php83-security", "dev/portal-functional-testing", "dev/portal-clone-testing", ""}
            and not git("status", "--porcelain", "--untracked-files=all"),
            "candidate checkout or install location differs")
    if historical_logging:
        git("merge-base", "--is-ancestor", LOGGING_TARGET, "HEAD")
    else:
        require(git("rev-parse", "--verify", "HEAD^{commit}") == commit, "candidate checkout differs")
    verify_pointer(checkout, target)
    with TemporaryDirectory(prefix="verify-render-", dir=bundle) as tmp:
        canonical = Path(tmp) / "render"
        renderer = runpy.run_path(str(Path(__file__).resolve().parents[1] / "render.py"))
        renderer["render"](project, checkout, commit, canonical, enrollment=enrollment,
                           prepared_accounts=prepared_accounts, retained_prepared=retained_prepared)
        require(manifest(canonical) == render_sha, "render differs from committed candidate")
        if historical_logging:
            canonical_prior = Path(tmp) / "rollback-render"
            renderer["render"](project, checkout, LOGGING_PRIOR, canonical_prior)
            require(manifest(canonical_prior) == rollback_sha, "render differs from committed logging prior")
    source_config, _ = read_regular(render / "dev.json")
    settings = json.loads(source_config)
    require("engine" not in settings, "render contains an engine binding")
    installed_config, installed_mode = read_regular(target / "dev.json")
    current = json.loads(installed_config)
    require("engine" in current, "installed configuration has no engine binding")
    del current["engine"]
    require(current == settings, "installed project configuration differs from the render")
    require(json.loads(read_regular(previous / "dev.json")[0]) == settings, "rollback project configuration differs")
    identity = {
        "commit": commit, "render_sha256": render_sha, "toolkit_sha256": toolkit_sha, "rollback_sha256": rollback_sha,
        "rollback_toolkit_sha256": rollback_toolkit_sha,
        "installed_config_sha256": digest(installed_config), "installed_config_mode": installed_mode,
        "retained": {name: scope_hash({name: read_regular(target / name)}, {name}) for name in sorted(RETAINED)},
    }
    if enrollment is not None:
        identity["state_enrollment"] = enrollment
    expected = expected_files(toolkit, render, target, settings)
    rollback = expected_files(previous_toolkit, previous, target, settings)
    require(expected.keys() == rollback.keys(), "installer replacement scope differs")
    current_files = {name: read_regular(target / name) for name in expected}
    scope = {name for name in expected if expected[name] != rollback[name]}
    require(all(expected[name][1] == rollback[name][1] for name in scope), "replacement file mode differs")

    if verb == "capture":
        require(current_files == rollback, "installed bytes or modes differ from the approved before-state")
        record.mkdir(mode=0o700)
        write_json(record / "approved-before.json", {"files": {name: digest(rollback[name][0]) for name in sorted(scope)}})
        write_json(record / "rollback-before.json", {"files": {name: digest(expected[name][0]) for name in sorted(scope)}})
        write_json(record / "identity.json", identity)
        print(f"Scoped before-state SHA-256 {scope_hash(current_files, scope)}")
    elif verb in {"readback", "rollback-readback"}:
        require(current_files == (expected if verb == "readback" else rollback),
                "installed bytes or modes differ from the approved render and corrected toolkit")
        require(json.loads(read_regular(record / "identity.json")[0]) == identity,
                "candidate or opaque installed configuration changed across installation")
        print(f"Installed replacement scope SHA-256 {scope_hash(current_files, scope)}")
        print("Installed launcher, unchanged configuration and resolving guide pointer verified")
    else:
        raise ValueError("expected capture, readback or rollback-readback")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        args = sys.argv[1:]
        prepared_accounts = "--prepared-accounts" in args
        if prepared_accounts:
            args.remove("--prepared-accounts")
        retained_prepared = "--retained-prepared" in args
        if retained_prepared:
            args.remove("--retained-prepared")
        enrollment = None
        if args[-2:-1] == ["--enrollment"]:
            enrollment = args[-1]
            args = args[:-2]
        verb, project, commit, bundle, render_sha, toolkit_sha, rollback_sha, rollback_toolkit_sha = args
        main(verb, Path(project), commit, Path(bundle), render_sha, toolkit_sha, rollback_sha, rollback_toolkit_sha,
             enrollment=enrollment, prepared_accounts=prepared_accounts, retained_prepared=retained_prepared)
    except (AssertionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Local install readback failed: {error}")
