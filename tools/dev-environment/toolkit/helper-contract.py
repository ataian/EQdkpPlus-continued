"""Rehearse publishing and rolling back the helper layout with the toolkit's recording fixture."""

import gzip
from io import BytesIO
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from publication import RETAINED, expected_files
from stage import digest, read_regular, require, verify_toolkit

# The import-isolation upgrade rehearsal retains the scope of the be0c135 checkpoint.
SCOPE = {"AGENTS.md", "dev.sh", "helpers/controls.sh", "helpers/boundary.py",
         "helpers/restore.py", "helpers/smoke.py"}
ADDED = {"helpers/stressfrei/" + name for name in
         ("boundary.py", "controls.py", "portal_ops.py", "restore.py", "smoke.py", "synthetic.py")}


def module_dispatch(helpers, name):
    """Load the selected module through its real entrypoint without running the live CLI."""
    load = runpy.run_module
    with patch.object(runpy, "run_module", side_effect=lambda module, **_: load(module)) as dispatch:
        runpy.run_path(str(helpers / (name + ".py")), run_name="__main__")
        dispatch.assert_called_once_with(name, run_name="__main__", alter_sys=True)
        require(str(helpers) not in sys.path, "launcher reintroduced the legacy helper directory")


def controls(fixture, root):
    helpers = fixture.helpers
    for name in ("restore", "smoke", "boundary"):
        module_dispatch(helpers, name)
    driver = runpy.run_path(str(helpers / "stressfrei/portal_ops.py"))
    require(driver["INSTALL"] == fixture.install, "operator helper resolved the wrong installation")
    require("/opt/project-dev/stressfrei/controls.py" in (helpers / "controls.sh").read_text(),
            "control command does not use isolated helpers")
    result = subprocess.run([sys.executable, "-B", "-E", "-S", helpers / "stressfrei/controls.py"],
                            env=fixture.env, capture_output=True, text=True, timeout=15)
    require(result.returncode == 0 and "Synthetic parser and HTTP classification controls passed" in result.stdout,
            f"isolated parser control failed: {result.stderr}")

    import restore

    state, source = root / "state", root / "synthetic"
    state.mkdir()
    source.mkdir()
    (state / "mode").write_text("synthetic\n")
    with patch.object(restore, "STATE", state), patch.object(restore, "tables") as query:
        try:
            restore.main("import")
        except restore.Rejected as error:
            require(str(error) == "isolation checkpoint is required", "unexpected restore gate")
        else:
            raise ValueError("restore accepted a missing isolation checkpoint")
        query.assert_not_called()
    require(not (state / "restore-attempted").exists(), "gate failure marked an import attempted")
    with patch.dict(driver["fixture"].__globals__, CACHE=state, PRIVATE=source):
        driver["fixture"]("good")
    compressed = (source / "synthetic.sql.gz").read_bytes()
    verified = restore.archive(BytesIO(compressed), (state / "synthetic-sha256").read_text().strip())
    require(restore.scan(verified) == {"eqdkp10_example": 2, "eqdkp10_empty": 0},
            "restore parser disagrees with the synthetic fixture producer")
    require(b"INSERT INTO" in gzip.decompress(verified), "synthetic fixture has no rows")


def rebase(render, destination, fixture, project):
    checkout = project / "src/portal"
    shutil.copytree(render, destination)
    for path in destination.rglob("*"):
        if path.is_file():
            payload = path.read_bytes().replace(str(checkout).encode(), str(fixture.app).encode())
            path.write_bytes(payload.replace(str(project).encode(), str(fixture.project).encode()))
    return destination


def rehearse(recording, previous_toolkit, toolkit, previous_render, render, project):
    verify_toolkit(previous_toolkit, corrected=True, isolated=False)
    verify_toolkit(toolkit, corrected=True)
    seam = runpy.run_path(str(recording))
    with TemporaryDirectory(prefix="e2-helpers-") as directory:
        root = Path(directory).resolve()
        fixture = seam["Fixture"](root)
        previous = rebase(previous_render, root / "old-render", fixture, project)
        candidate = rebase(render, root / "new-render", fixture, project)
        engine = root / "fixture-engine.json"
        engine.write_text(json.dumps(fixture.config["engine"]))
        shutil.rmtree(fixture.install)

        def install(kit, rendered, *args, status=0, legacy=False):
            # The prior launcher has no isolated startup flag. Rehearse it with safe-path mode.
            env = fixture.env | ({"PYTHONSAFEPATH": "1"} if legacy else {})
            result = subprocess.run([sys.executable, "-B", kit / "scripts/install.py", "--project", fixture.project,
                                     "--engine", engine, "--rendered", rendered, *args], env=env,
                                    capture_output=True, text=True, timeout=15)
            require(result.returncode == status, f"recording installer exited {result.returncode}: {result.stderr}")

        install(previous_toolkit, previous, legacy=True)
        settings = json.loads((candidate / "dev.json").read_text())
        expected = expected_files(toolkit, candidate, fixture.install, settings)
        before = {name: read_regular(fixture.install / name) for name in SCOPE | RETAINED}
        require({name for name in expected if not (fixture.install / name).exists()} == ADDED,
                "unexpected fresh helper scope")
        manifest = root / "before.json"
        manifest.write_text(json.dumps({"files": {name: digest(before[name][0]) for name in SCOPE}}))
        install(toolkit, candidate, status=2)
        require(all(read_regular(fixture.install / name) == files for name, files in before.items()),
                "unapproved upgrade changed installed files")
        install(toolkit, candidate, "--before", manifest)
        require(all(read_regular(fixture.install / name) == files for name, files in expected.items()),
                "published fixture differs from the render")
        require(all(read_regular(fixture.install / name) == before[name] for name in RETAINED),
                "upgrade discarded an existing helper")
        require(fixture.invoke("help", PYTHONPATH=str(fixture.helpers)).returncode == 0,
                "isolated launcher help failed with the legacy helper directory on PYTHONPATH")
        controls(fixture, root)
        unchanged_config = (fixture.install / "dev.json").read_bytes()
        manifest.write_text(json.dumps({"files": {name: digest(expected[name][0]) for name in SCOPE}}))
        rollback = root / "rollback-render"
        (rollback / "helpers").mkdir(parents=True)
        (rollback / "dev.json").write_bytes((previous / "dev.json").read_bytes())
        for name in SCOPE - {"dev.sh"}:
            path = rollback / name
            payload, mode = before[name]
            path.write_bytes(payload)
            path.chmod(mode)
        install(previous_toolkit, rollback, "--before", manifest, legacy=True)
        require(all(read_regular(fixture.install / name) == files for name, files in before.items())
                and (fixture.install / "dev.json").read_bytes() == unchanged_config,
                "rollback did not restore the checkpoint bytes")
        require(all(read_regular(fixture.install / name) == expected[name] for name in ADDED),
                "rollback changed a dormant helper")
        require(not fixture.calls("build", "up", "run"), "recording fixture attempted native execution")
    print("PASS: staged helper upgrade, restored checkpoint, retained-helper controls and synthetic restore gate")


if __name__ == "__main__":
    render = Path(sys.argv[5])
    if "v7 only permits a synthetic fixture" not in (render / "helpers/stressfrei/portal_ops.py").read_text():
        sys.exit("Historical helper contract requires the original synthetic-only upgrade render")
    rehearse(*(Path(value) for value in sys.argv[1:]))
