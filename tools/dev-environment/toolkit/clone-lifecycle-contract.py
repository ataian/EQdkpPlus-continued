"""Focused setup, mount and input controls using only disposable synthetic inputs."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import portal_ops
from restore import Rejected

ASSETS = Path("/workspace/tools/dev-environment")


def rejects(operation, reason):
    try:
        operation()
    except Rejected as error:
        assert str(error) == reason
    else:
        raise AssertionError(reason)


with sqlite3.connect(":memory:") as db:
    db.create_function("CONCAT", 2, lambda prefix, identifier: prefix + str(identifier))
    db.executescript(
        "CREATE TABLE eqdkp10_portal (id INTEGER PRIMARY KEY, path TEXT, plugin TEXT);"
        "INSERT INTO eqdkp10_portal VALUES (1,'wowprogress',''),(2,'latestposts',''),"
        "(3,'welcome',''),(4,'latestposts','other');"
        "CREATE TABLE eqdkp10_config (config_plugin TEXT, config_name TEXT, config_value TEXT,"
        "PRIMARY KEY (config_plugin,config_name));"
        "INSERT INTO eqdkp10_config VALUES ('pmod_2','visibility','old'),('pmod_2','other','keep'),"
        "('pmod_3','visibility','welcome'),('pmod_4','visibility','other');"
    )

    def sql(statement):
        return [str(row[0]) for row in db.execute(statement)]

    bound = SimpleNamespace(sql=sql)
    rejects(lambda: portal_ops.verify_hidden_widgets(bound), "an externally backed widget is visible")
    portal_ops.hide_external_widgets(bound)
    portal_ops.verify_hidden_widgets(bound)
    assert db.execute("SELECT * FROM eqdkp10_config ORDER BY config_plugin,config_name").fetchall() == [
        ("pmod_1", "visibility", "a:0:{}"), ("pmod_2", "other", "keep"),
        ("pmod_2", "visibility", "a:0:{}"), ("pmod_3", "visibility", "welcome"),
        ("pmod_4", "visibility", "other"),
    ]
print("Widget activation and readback hide only the two externally backed built-in widgets")

with TemporaryDirectory() as directory:
    project = Path(directory)
    source_dir = project / "docs"
    source_dir.mkdir()
    source = source_dir / "fixture.xml"
    payload = b"<raid/>\n"
    source.write_bytes(payload)
    state = project / "state"
    state.mkdir(mode=0o700)
    ready = state / "ready"
    ready.write_text(portal_ops.CANDIDATE)
    with patch.multiple(portal_ops, PROJECT=project, PRIVATE=state, READY=ready,
                        RAID_HASH=hashlib.sha256(payload).hexdigest()):
        portal_ops.verified_raid_export()
        checked = state / "approved-raid.xml"
        assert checked.read_bytes() == payload and checked.stat().st_mode & 0o777 == 0o400
        portal_ops.verified_raid_export()
        (source_dir / "duplicate.xml").write_bytes(payload)
        rejects(portal_ops.verified_raid_export, "approved input did not resolve uniquely")
        (source_dir / "duplicate.xml").unlink()
        source.write_bytes(b"<changed/>")
        rejects(portal_ops.verified_raid_export, "approved input did not resolve uniquely")
        source.write_bytes(payload)
        checked.chmod(0o600)
        checked.write_bytes(b"<changed/>")
        checked.chmod(0o400)
        rejects(portal_ops.verified_raid_export, "private raid export checksum mismatch")
print("Exact raid bytes, uniqueness and changed-source and changed-copy controls passed")

mounts = {}
for line in Path("/proc/self/mountinfo").read_text().splitlines():
    before, after = line.split(" - ", 1)
    mounts[before.split()[4]] = after.split()[0]
assert mounts.get("/opt/project-cache") == "tmpfs", "routine tools cache is not ephemeral"
assert "/opt/portal-restore" not in mounts and not Path("/opt/project-cache/stressfrei-phase1").exists()
with TemporaryDirectory(dir="/opt/project-cache") as directory:
    (Path(directory) / "probe").write_text("synthetic")
print("Running tools have a writable ephemeral cache and no restore checkpoint mount")

runner = runpy.run_path("/opt/project-dev/dev-runner.py")
validate = runner["validate_compose"]
with TemporaryDirectory() as directory:
    project = Path(directory)
    source = project / ".local/portal-source" / ("a" * 40)
    helpers = project / "dev/helpers"
    cache = project / ".local/dev-cache"
    raw = (ASSETS / "compose.yaml").read_text().replace("@PROJECT@", str(project)).replace(
        "${DEV_STRESSFREI_SOURCE:?launcher source projection required}", str(source))
    model = json.loads(raw)
    env = {"DEV_TOOLS_IMAGE": "test-tools", "DEV_TOOLS_USER": "0:0"}
    for name in ("tools", "portal-tools"):
        model["services"][name] |= {"image": "test-tools", "user": "0:0"}
    model["services"]["portal-tools"]["secrets"] = [{"source": "portal_import", "target": "/run/secrets/portal_import"}]
    declared = {runner["HELPERS"]: (helpers, True), runner["CACHE"]: (cache, False),
                runner["PurePosixPath"]("/workspace"): (source, True)}

    def model_check(shape):
        with patch.dict(validate.__globals__, output=lambda *args, **kwargs: json.dumps(shape)):
            validate(["recording"], env, declared, ["portal"], stressfrei=True)

    model_check(model)
    for service in ("tools", "portal-tools"):
        drift = deepcopy(model)
        drift["services"][service]["volumes"].append(
            {"type": "bind", "source": str(cache), "target": "/opt/project-cache"}
        )
        try:
            model_check(drift)
        except runner["Invalid"] as error:
            assert "bind exactly" in str(error)
        else:
            raise AssertionError("an ordinary tools cache exposed private clone artifacts")
print("Launcher admitted dedicated restore checkpoints and rejected shared cache exposure in both tools services")

guide = (ASSETS / "AGENTS.md").read_text().split("## Default local Portal setup", 1)[1]
journey = guide.split("```sh\n", 1)[1].split("```", 1)[0].replace(
    "launcher=@PROJECT@/dev/dev.sh", "launcher=record_start")
recorder = """
python3() { printf '%s\\n' "$4"; }
record_start() { printf '%s\\n' start; return "$START_STATUS"; }
"""
for start_status, expected in (
    (0, ["prepare", "before-start", "start", "isolation", "arm", "restore", "verify-restore", "activate", "smoke"]),
    (3, ["prepare", "before-start", "start", "start-readback"]),
):
    run = subprocess.run(["/bin/sh"], input=recorder + journey, text=True, capture_output=True,
                         env={"START_STATUS": str(start_status)}, timeout=5)
    assert run.returncode == start_status and run.stdout.splitlines() == expected
print("Default guide drives the exact clone lifecycle and preserves the start-failure gate")
