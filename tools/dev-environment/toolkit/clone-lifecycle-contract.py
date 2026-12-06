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
import unittest
from unittest.mock import Mock, patch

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


runner = runpy.run_path("/opt/project-dev/dev-runner.py")
start = runner["start_stressfrei"]
revision = portal_ops.CANDIDATE
with TemporaryDirectory() as directory:
    project = Path(directory)
    state = project / ".local/portal-state"
    state.mkdir(mode=0o700, parents=True)
    web = state / "web"
    web.mkdir()
    ready = web / ".phase1-ready"
    (state / "owner").write_text(f"{revision}\nsynthetic\n")
    (state / "synthetic-runtime").write_text(f"{revision}\n")
    cache = project / "cache"
    cache.mkdir()
    restore_state = state / "restore"
    restore_state.mkdir()
    (cache / "safe-settings-complete").write_text(revision)
    (cache / "canary-complete").write_text(revision)
    model = {"services": {"portal": {
        "labels": {"org.stressfrei.candidate": revision},
        "volumes": [{"target": "/var/www/html", "source": str(web), "type": "bind", "read_only": True}],
    }}}
    old_id = "a" * 64
    db = {"Id": old_id, "State": {"Running": True, "Health": {"Status": "healthy"}}}
    bound = Mock(resources=Mock(return_value={"db": db}), docker=Mock(return_value=b"12:34"),
                 sql=Mock(return_value=[old_id[:12]]))
    safe = Mock()
    with patch.multiple(portal_ops, CACHE=cache, RESTORE=restore_state, READY=ready, safe_state=safe, SWITCH_ENABLED=False,
                        restore_snapshot=Mock(side_effect=AssertionError("restart invoked restore"))):
        portal_ops.arm(bound)
        checkpoint = (cache / "retained-db").read_bytes()

        def compose_up(*args, **kwargs):
            assert not ready.exists(), "stale readiness survived until Compose up"
            try:
                with runner["stressfrei_lifecycle"](project):
                    raise AssertionError("parallel readiness operation acquired the startup lock")
            except runner["Invalid"] as error:
                assert str(error) == "Portal lifecycle operation is already running"
            return 0

        def start_portal():
            with patch.object(start.__globals__["subprocess"], "call", side_effect=compose_up):
                assert start(project, "synthetic", project / revision, model, ["recorded", "up"], {}) == 0
            assert not ready.exists()

        ready.write_text(revision)
        start_portal()
        db["Id"] = "b" * 64
        rejects(lambda: portal_ops.reopen(bound), "verified database identity differs")
        db["Id"] = old_id
        bound.docker.return_value = b"12:35"
        rejects(lambda: portal_ops.reopen(bound), "verified database identity differs")
        safe.assert_not_called()
        assert not ready.exists()
        bound.docker.return_value = b"12:34"
        portal_ops.reopen(bound)
        assert ready.read_text() == revision
        db["State"]["Running"] = False
        portal_ops.operate("stop", bound)
        assert not ready.exists()
        start_portal()
        db["State"]["Running"] = True
        portal_ops.reopen(bound)
        assert ready.read_text() == revision and (cache / "retained-db").read_bytes() == checkpoint
        assert (restore_state / "isolation-approved").read_text() == old_id[:12]
        assert not (restore_state / "restore-attempted").exists()
print("Recorded startup closed stale readiness. Healthy replacement and schema drift stayed closed. Same DB reopened without restore.")


class RetainedSwitchContract(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.state = root / "state"
        self.state.mkdir(mode=0o700)
        self.cache = root / "cache"
        self.cache.mkdir(mode=0o700)
        self.web = self.state / "web"
        (self.web / "data").mkdir(parents=True)
        self.ready = self.web / ".phase1-ready"
        self.selection = self.cache / "selected-source"
        self.pending = self.cache / "revision-switch-pending"
        self.previous, self.target = revision, "a" * 40
        self.files = {Path("index.php"), Path("other.php")}
        for path in self.files:
            (self.web / path).symlink_to(Path("/workspace") / path)
        self.enterContext(patch.multiple(
            portal_ops, PRIVATE=self.state, CACHE=self.cache, READY=self.ready, SWITCH_ENABLED=True,
            REFERENCE=False, require_owned=Mock(), require_candidate=Mock(), git=Mock(),
            document_sources=Mock(return_value=self.files), safe_state=Mock(), verify_database=Mock(),
        ))
        portal_ops.publish_checkpoint(self.selection, self.previous)
        (self.cache / "safe-settings-complete").write_text(self.previous)

    def test_missing_selector_at_enrollment_blocks_start_and_reopen(self):
        self.selection.unlink()
        model = {"services": {"portal": {
            "labels": {"org.stressfrei.candidate": self.previous},
            "volumes": [{"target": "/var/www/html", "source": str(self.web), "type": "bind", "read_only": True}],
        }}}
        (self.state / "owner").write_text(f"{self.previous}\nsynthetic\n")
        (self.state / "synthetic-runtime").write_text(f"{self.previous}\n")
        operator = {"require_selection": portal_ops.require_selection, "CANDIDATE": self.previous}
        with patch.object(start.__globals__["subprocess"], "call", return_value=0) as compose:
            with self.assertRaisesRegex(Rejected, "selected Portal revision is missing"):
                start(self.state.parent, "synthetic", self.state.parent / self.previous, model,
                      ["recorded", "up"], {}, state=self.state, operator=operator)
            compose.assert_not_called()
        with self.assertRaisesRegex(Rejected, "selected Portal revision is missing"):
            portal_ops.reopen(Mock(revision=self.previous))
        self.assertFalse(self.ready.exists())

    def test_non_entrypoint_link_drift_blocks_reopen(self):
        path = self.web / "other.php"
        path.unlink()
        path.symlink_to("/workspace/index.php")
        bound = Mock(revision=self.previous)
        with self.assertRaisesRegex(Rejected, "unexpected document root entry"):
            portal_ops.reopen(bound)
        self.assertFalse(self.ready.exists())
        path.unlink()
        path.symlink_to("/workspace/other.php")
        portal_ops.reopen(bound)
        self.assertEqual(self.ready.read_text(), self.previous)

    def exercise_switch(self, *, reject_report=False, admission_error=None):
        self.ready.write_text(self.previous)
        prior = Mock(revision=self.previous)
        target = Mock(revision=self.target, source=self.cache / self.target, env={}, compose=["recorded"])
        target.source.mkdir()
        for path in self.files:
            (target.source / path).touch()
        target.lifecycle = lambda project: runner["stressfrei_lifecycle"](project, state=self.state)
        target.resources.return_value = {"db": {"State": {"Running": True}}}
        dc = portal_ops.Bound.dc
        target.dc = lambda *args, **kwargs: dc(target, *args, **kwargs)

        def report(bound, evidence):
            if bound is target and reject_report:
                raise Rejected("final evidence output failed")

        with patch.multiple(portal_ops, Bound=Mock(side_effect=[target, prior]),
                            retained_evidence=Mock(return_value=("db", "restore")), report_revision=report), \
                patch.object(portal_ops.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"")) as compose:
            if admission_error:
                with self.assertRaises(admission_error):
                    portal_ops.switch_revision(self.target)
                compose.assert_not_called()
            elif reject_report:
                with self.assertRaisesRegex(Rejected, "final evidence output failed"):
                    portal_ops.switch_revision(self.target)
            else:
                portal_ops.switch_revision(self.target)
                descriptors = [call.kwargs.get("pass_fds", ()) for call in compose.call_args_list]
                self.assertEqual(len(descriptors), 2)
                self.assertEqual(len(descriptors[0]), 1)
                self.assertEqual(descriptors[0], descriptors[1])

    def test_receipt_write_failure_keeps_previous_portal_ready(self):
        with patch.object(portal_ops, "publish_checkpoint", side_effect=OSError("receipt write failed")):
            self.exercise_switch(admission_error=OSError)
        self.assertEqual(self.ready.read_text(), self.previous)
        self.assertEqual(self.selection.read_text(), self.previous)
        self.assertFalse(self.pending.exists())

    def test_interruption_at_readiness_removal_keeps_admission_receipt(self):
        unlink = Path.unlink

        def interrupt_after_removal(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path == self.ready:
                raise KeyboardInterrupt

        with patch.object(Path, "unlink", interrupt_after_removal):
            self.exercise_switch(admission_error=KeyboardInterrupt)
        self.assertFalse(self.ready.exists())
        self.assertEqual(self.selection.read_text(), self.previous)
        self.assertTrue(self.pending.is_file(), "readiness closed before the recovery receipt was published")
        self.assertEqual(self.pending.read_text(), f"{self.previous}\n{self.target}\n")

    def test_final_evidence_failure_keeps_receipt_and_readiness_closed(self):
        self.exercise_switch(reject_report=True)
        self.assertFalse(self.ready.exists())
        self.assertEqual(self.pending.read_text(), f"{self.previous}\n{self.target}\n")

    def test_mutation_inherits_lock_and_releases_with_receipt(self):
        self.exercise_switch()
        self.assertFalse(self.pending.exists())
        self.assertEqual((self.cache / "revision-switch-last").read_text(), f"{self.previous}\n{self.target}\n")
        self.assertEqual(portal_ops.selected_source(), self.target)
        self.assertEqual(self.ready.read_text(), self.target)
        self.ready.unlink()
        self.selection.write_text(self.previous)
        with self.assertRaisesRegex(Rejected, "selected Portal revision differs from the last switch receipt"):
            portal_ops.require_selection(self.previous)


retained_switch = unittest.defaultTestLoader.loadTestsFromTestCase(RetainedSwitchContract)
assert unittest.TextTestRunner(verbosity=2).run(retained_switch).wasSuccessful(), "retained switch contracts failed"

with TemporaryDirectory() as directory:
    ready = Path(directory) / "ready"
    ready.touch()
    bound = Mock(resources=Mock(side_effect=Rejected("unexpected container in project scope")))
    with patch.object(portal_ops, "READY", ready):
        rejects(lambda: portal_ops.operate("stop", bound), "unexpected container in project scope")
    assert ready.is_file(), "rejected stop removed readiness"
    bound.dc.assert_not_called()
print("Rejected stop preserved readiness and issued no Compose stop")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    inherited, first, second = "a" * 64, "b" * 64, "c" * 64
    with patch.object(portal_ops, "CACHE", cache):
        portal_ops.write(cache / "retired-api-fingerprints.json", json.dumps([inherited]))
        for observed in ([first, inherited], [first, first]):
            bound = Mock(sql=Mock(side_effect=[["2", "0"], observed]))
            rejects(lambda: portal_ops.verify_api_credentials(bound), "shared or inherited API credential remains")
        bound = Mock(sql=Mock(side_effect=[["2", "0"], [first, second]]))
        portal_ops.verify_api_credentials(bound)
print("API retirement invariant rejected retained and shared fingerprints")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    ready = cache / "ready"
    portal_ops.write(cache / "safe-settings-complete", revision)
    portal_ops.write(cache / "retained-db", "a" * 64 + "\n12:34")
    resources = {name: {"Id": "b" * 64, "State": {"Running": False}} for name in ("app", "portal", "db")}
    bound = Mock(resources=Mock(return_value=resources))
    with patch.multiple(portal_ops, CACHE=cache, READY=ready, REFERENCE=True):
        rejects(lambda: portal_ops.resume_reference(bound), "verified database identity differs")
    assert not ready.exists()
    bound.dc.assert_not_called()
print("Reference resume rejected a stopped replacement database before Compose start")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    ready = cache / "ready"
    portal_ops.write(cache / "safe-settings-complete", revision)
    portal_ops.write(cache / "retained-db", "a" * 64 + "\n12:34")
    portal_ops.write(cache / "retained-datadir", "12:33")
    resources = {name: {"Id": "a" * 64, "State": {"Running": False}} for name in ("app", "portal", "db")}
    bound = Mock(resources=Mock(return_value=resources),
                 dc=Mock(side_effect=AssertionError("Compose start reached before rejecting storage drift")))
    with patch.multiple(portal_ops, CACHE=cache, READY=ready, REFERENCE=True), \
            patch.object(portal_ops, "require_no_listener"), \
            patch.object(portal_ops, "stopped_storage_identity", return_value=("12:33", "12:99"), create=True):
        rejects(lambda: portal_ops.resume_reference(bound), "verified database storage identity differs")
    assert not ready.exists()
    bound.dc.assert_not_called()
print("Reference resume rejected same-container schema drift before any Compose start")

reference_render = runpy.run_path(str(ASSETS / "render.py"))["reference_render"]
with TemporaryDirectory() as directory:
    project = Path(directory)
    (project / ".local").mkdir()
    state = project / ".local/portal-state-php83-main"
    state.mkdir()
    sentinel = state / "owned-state"
    sentinel.write_text("unchanged")
    target = project / ".local/php83-main/runtime"

    def fake_render(project, checkout, revision, staged, *, reference_port):
        assert reference_port == 18084
        staged.mkdir(mode=0o700)
        (staged / "helpers").mkdir(mode=0o700)
        (staged / "helpers").chmod(0o755)
        (staged / "compose.yaml").write_text(revision)

    with patch.dict(reference_render.__globals__, render=fake_render):
        reference_render(project, project / "src/portal", revision, target, 18084)
        inode = target.stat().st_ino
        reference_render(project, project / "src/portal", revision, target, 18084)
        assert target.stat().st_ino == inode
        try:
            reference_render(project, project / "src/portal", "different", target, 18084)
        except AssertionError as error:
            assert str(error) == "existing reference render differs from the committed render"
        else:
            raise AssertionError("mismatched render was accepted")
    assert sentinel.read_text() == "unchanged" and (target / "compose.yaml").read_text() == revision
print("Reference fresh-path control created, reused and refused drift without disturbing retained state")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    restore = cache / "restore"
    restore.mkdir()
    ready = cache / "ready"
    portal_ops.write(cache / "canary-complete", revision)
    db_id = "a" * 64
    identity = f"{db_id}\n20:30"
    observed = Mock(return_value=identity)
    probe = Mock(side_effect=Rejected("synthetic enrollment failed"))
    db = {"Id": db_id, "NetworkSettings": {"Networks": {"recorded_db": {"IPAddress": "192.0.2.10"}}}}
    bound = Mock(sql=Mock(return_value=[db_id[:12]]), docker=Mock(return_value=b"20:29"),
                 resources=Mock(return_value={"db": db}))
    source = cache / "synthetic-archive"
    portal_ops.write(source, "synthetic")
    resolve = Mock(return_value=source)
    worker = Mock(return_value=0)
    with patch.multiple(portal_ops, CACHE=cache, RESTORE=restore, READY=ready, REFERENCE=True, MODEL="recorded",
                        database_identity=observed, stopped_storage_identity=probe, resolve_input=resolve):
        rejects(lambda: portal_ops.arm(bound), "synthetic enrollment failed")
        assert not (restore / "isolation-approved").exists(), "failed enrollment published restore approval"
        assert not (cache / "retained-datadir").exists() and not ready.exists()
        recorded = (cache / "retained-db").stat().st_ino

        probe.side_effect = None
        probe.return_value = "20:29", "20:30"
        portal_ops.arm(bound)
        assert (restore / "isolation-approved").read_text() == db_id[:12]
        assert (cache / "retained-db").stat().st_ino == recorded

        # Model a pre-fix partial arm in the disposable fixture.
        (cache / "retained-datadir").unlink()
        for verb in ("restore", "verify-restore"):
            rejects(lambda: portal_ops.run_restore(bound, verb, worker, 3), "verified database identity is missing")
        resolve.assert_not_called()
        worker.assert_not_called()
        observed.return_value = "b" * 64 + "\n20:30"
        rejects(lambda: portal_ops.arm(bound), "verified enrollment checkpoint differs")
        observed.return_value = identity

        def verify_before_approval(_bound):
            assert not (restore / "isolation-approved").exists()
            return "20:29", "20:30"

        probe.side_effect = verify_before_approval
        portal_ops.arm(bound)
        assert (cache / "retained-db").stat().st_ino == recorded
        assert (cache / "retained-datadir").read_text() == "20:29"
        assert (restore / "isolation-approved").read_text() == db_id[:12] and not ready.exists()
        probe.side_effect = None
        probe.return_value = "20:99", "20:30"
        rejects(lambda: portal_ops.run_restore(bound, "restore", worker, 3), "verified database storage identity differs")
        resolve.assert_not_called()
        worker.assert_not_called()

        def recorded_restore(stream, address, hostname, lock):
            assert stream.read() == b"synthetic"
            assert (address, hostname, lock) == ("192.0.2.10", db_id[:12], 3)
            (restore / "restore-attempted").touch()
            return 0

        probe.return_value = "20:29", "20:30"
        worker.side_effect = recorded_restore
        portal_ops.run_restore(bound, "restore", worker, 3)
        worker.assert_called_once()
        assert (restore / "import-complete").is_file() and not ready.exists()
        rejects(lambda: portal_ops.arm(bound), "closed unarmed state with canary evidence is required")
print("Reference enrollment failure refused both restore verbs, rejected target drift, and retried on the same DB before worker admission")

with TemporaryDirectory() as directory:
    project = Path(directory)
    state = project / ".local/portal-state"
    state.mkdir(mode=0o700, parents=True)
    restore_state = state / "restore"
    restore_state.mkdir()
    cache = project / "cache"
    cache.mkdir()
    db_id = "a" * 64
    hostname = db_id[:12]
    archive = project / "fixture"
    archive.write_bytes(b"synthetic")
    archive.chmod(0o600)
    portal_ops.write(cache / "retained-db", f"{db_id}\n20:30")
    portal_ops.write(restore_state / "isolation-approved", hostname)
    db = {"Id": db_id, "State": {"Running": True, "Health": {"Status": "healthy"}},
          "NetworkSettings": {"Networks": {"recorded_db": {"IPAddress": "192.0.2.10"}}}}
    bound = Mock(resources=Mock(return_value={"db": db}), docker=Mock(return_value=b"20:30"),
                 sql=Mock(return_value=[hostname]), lifecycle=runner["stressfrei_lifecycle"])
    archive_counts = Mock(side_effect=Rejected("archive readback failed"))

    def worker(stream, address, server, lock):
        assert stream.read() == b"synthetic" and (address, server) == ("192.0.2.10", hostname)
        assert lock >= 0
        try:
            with bound.lifecycle(project):
                raise AssertionError("restore released the lifecycle lock during work")
        except runner["Invalid"] as error:
            assert str(error) == "Portal lifecycle operation is already running"
        return 0

    with patch.multiple(portal_ops, PROJECT=project, CACHE=cache, RESTORE=restore_state,
                        READY=state / "ready", MODEL="recorded", Bound=Mock(return_value=bound),
                        require_candidate=Mock(), require_owned=Mock(), resolve_input=Mock(return_value=archive),
                        verify_archived_counts=archive_counts):
        (restore_state / "restore-attempted").touch()
        (restore_state / "import-complete").touch()

        def replaced(stream, address, server, lock):
            worker(stream, address, server, lock)
            bound.docker.return_value = b"20:31"
            return 0

        rejects(lambda: portal_ops.restore_snapshot("verify-restore", replaced), "verified database identity differs")
        archive_counts.assert_not_called()
        bound.docker.return_value = b"20:30"
        rejects(lambda: portal_ops.restore_snapshot("verify-restore", worker), "archive readback failed")
        assert not (restore_state / "comparison-complete").exists() and not (cache / "archive-counts-complete").exists()
        archive_counts.side_effect = None
        portal_ops.restore_snapshot("verify-restore", worker)
        archive_counts.assert_called_with(bound, db_id, hostname)
        assert (restore_state / "comparison-complete").is_file()
        assert (cache / "archive-counts-complete").read_text() == portal_ops.CANDIDATE
print("Recorded owner dispatch held the lifecycle lock. DB drift and failed archive counts blocked full comparison.")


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
    with patch.multiple(portal_ops, PROJECT=project, PRIVATE=state, READY=ready, SWITCH_ENABLED=False,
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
    raw = (ASSETS / "compose.yaml").read_text().replace("@INSTALL@", str(project / "dev")).replace(
        "@STATE@", str(project / ".local/portal-state-php83")).replace("@PORT@", "18083").replace(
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
    "launcher=@PROJECT@/dev/dev.sh", "launcher=record_launcher")
recorder = """
python3() { printf '%s\\n' "$4"; }
record_launcher() {
    printf '%s\\n' "$1"
    case "$1" in
        start) return "$START_STATUS" ;;
        restore|verify-restore) return 0 ;;
        *) return 1 ;;
    esac
}
"""
for start_status, expected in (
    (0, ["prepare", "before-start", "start", "isolation", "arm", "restore", "verify-restore", "activate", "smoke"]),
    (3, ["prepare", "before-start", "start", "start-readback"]),
):
    run = subprocess.run(["/bin/sh"], input=recorder + journey, text=True, capture_output=True,
                         env={"START_STATUS": str(start_status)}, timeout=5)
    assert run.returncode == start_status and run.stdout.splitlines() == expected
print("Default guide drives the exact clone lifecycle and preserves the start-failure gate")

release_guide = guide.split("## Retained release for the logging correction", 1)[1]
postcheck = release_guide.split("```sh\n(\n", 1)[1].split("```", 1)[0]
recorder = """
git() {
    case "$3" in
        branch) printf '%s\\n' dev/portal-clone-testing ;;
        rev-parse) printf '%s\\n' procedure-revision ;;
        switch) printf 'switch %s\\n' "${5:-$4}" >&2 ;;
        *) return 1 ;;
    esac
}
python3() {
    printf '%s\\n' "$4" >&2
    case "$4" in
        apply|smoke) return 0 ;;
        attendance-delta) printf '%s\\n' "$ATTENDANCE_RESULT"; return "$ATTENDANCE_STATUS" ;;
        *) return 1 ;;
    esac
}
"""
unchanged = "Raid and attendance baseline unchanged"
drift = "Raid or attendance state differs from baseline"
error = "Retained release postchecks could not confirm an unchanged baseline"
trace = [
    "apply", "switch 76f5ded1858c1a999e785b058eaa0c1919e4267b", "smoke", "attendance-delta",
    "switch dev/portal-clone-testing",
]
for result, status, expected_status, expected_message in (
    (unchanged, 0, 0, unchanged),
    (drift, 0, 3, drift),
    (unchanged, 1, 1, error),
    ("Unexpected attendance output", 0, 1, error),
):
    run = subprocess.run(
        ["/bin/sh"], input=recorder + "(\n" + postcheck, text=True, capture_output=True, timeout=5,
        env={"ATTENDANCE_RESULT": result, "ATTENDANCE_STATUS": str(status)},
    )
    assert run.returncode == expected_status
    assert run.stdout.splitlines() == ([] if expected_status else [expected_message])
    assert run.stderr.splitlines() == (trace + [expected_message] if expected_status else trace)
print("Historical postchecks require positive attendance evidence and distinguish drift from check errors")
