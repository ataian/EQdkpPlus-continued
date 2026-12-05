"""Rehearse release and rollback with synthetic state and recorded service calls."""

import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
try:
    import retained_release
    from retained_release import PORTAL_LABEL, GateError, apply, markers, rollback, verify_release_scope
finally:
    sys.path.pop(0)

runner = runpy.run_path("/opt/project-dev/dev-runner.py")
MODEL = "recorded-project"
DB_ID = "c" * 64
DB_HOST = "c" * 12
INODE = "123:456"


class Fixture:
    old, new = "a" * 40, "b" * 40

    def __init__(self, project, *, candidate_projection=True):
        self.project = project
        self.checkout = project / "src/portal"
        self.checkout.mkdir(parents=True)
        self.candidate_projection = candidate_projection
        if candidate_projection:
            for revision in (self.old, self.new):
                (project / revision).mkdir()
        self.private = project / ".local/portal-state"
        self.cache = project / ".local/dev-cache/stressfrei-phase1"
        self.journal = project / "synthetic-release.json"
        self.ready = self.private / "web/.phase1-ready"
        self.revision = self.portal = self.old
        self.running = True
        self.db_id = DB_ID
        self.calls = []
        self.raids = ["synthetic raid"]
        self.fail_settings = False
        for path in (self.private, self.cache, self.private / "credentials", self.ready.parent):
            path.mkdir(mode=0o700, parents=True)
        for name, value in {
            "isolation-approved": DB_HOST, "canary-complete": self.old, "restore-attempted": "",
            "import-complete": "", "comparison-complete": "", "archive-counts-complete": self.old,
            "retained-db": f"{DB_ID}\n{INODE}", "attendance-before.json": json.dumps([self.raids, []]),
        }.items():
            (self.cache / name).write_text(value)
        (self.private / "web/config.php").write_text("synthetic application config")
        (self.private / "credentials/fixture").write_text("synthetic account state")
        self.original = {path: path.read_bytes() for path in self.cache.iterdir()}
        ops, _ = self.operator(self.old)
        for path, (value, mode) in markers(ops, self.old).items():
            path.write_text(value)
            path.chmod(mode)

    def installed(self):
        return self.revision

    def install(self, revision):
        assert not self.running and not self.ready.exists()
        self.calls.append(("install", revision))
        self.revision = revision

    def operator(self, revision):
        assert self.revision == revision

        def require_owned():
            assert (self.private / "owner").read_text() == f"{revision}\n{MODEL}\n"
            assert (self.private / "synthetic-runtime").read_text() == revision + "\n"

        def safe_state(bound):
            assert bound is self
            if self.fail_settings and self.revision == self.new:
                raise GateError("synthetic PHP readback failure")

        def verify_closed():
            assert not self.ready.exists() and self.running

        def no_listener():
            assert not self.running

        return SimpleNamespace(
            PRIVATE=self.private, CACHE=self.cache, READY=self.ready, MODEL=MODEL, PROJECT=self.project,
            CHECKOUT=self.checkout,
            DATABASE="portaldev", RAID_ROWS="raid probe", ATTENDEE_ROWS="attendance probe",
            require_owned=require_owned, safe_state=safe_state, verify_closed=verify_closed,
            require_no_listener=no_listener, start_guard=runner["verify_stressfrei_start"],
        ), self

    @property
    def source(self):
        return self.project / self.revision

    def inspect_model(self):
        return {"services": {"portal": {"labels": {PORTAL_LABEL: self.revision}}}}

    def verify_projection(self, revision):
        if not self.candidate_projection:
            verify = runner["stressfrei_source"]
            # Only record Git's checkout identity. The real guard sees the missing projection.
            with patch.dict(verify.__globals__, output=lambda *args, **kwargs: str(self.checkout)):
                source = verify(self.project, self.checkout, revision=revision, prepare=False)
        else:
            source = self.project / revision
        retained_release.require(source.is_dir(), "exact source projection is absent")

    def resources(self):
        return {
            "db": {"Id": self.db_id, "State": {"Running": True, "Health": {"Status": "healthy"}}},
            "portal": {"State": {"Running": self.running}, "Config": {"Labels": {PORTAL_LABEL: self.portal}}},
        }

    def dc(self, *args):
        if args == ("exec", "-T", "db", "stat", "-c", "%d:%i", "/var/lib/mysql/portaldev"):
            return INODE.encode()
        assert not self.ready.exists()
        self.calls.append(args)
        if args == ("stop", "--timeout", "10", "portal"):
            self.running = False
        else:
            assert args == ("up", "-d", "--no-deps", "--no-build", "--force-recreate", "--", "portal")
            self.portal = self.revision
            self.running = True

    def readback(self):
        assert self.running and self.portal == self.revision

    def sql(self, sql):
        return {"SELECT @@hostname;": [DB_HOST], "raid probe": self.raids, "attendance probe": []}[sql]

    def assert_released(self, revision):
        assert self.revision == self.portal == revision and self.running
        assert self.ready.read_text() == revision
        assert {path: path.read_bytes() for path in self.original} == self.original
        assert self.db_id == DB_ID
        assert (self.private / "credentials/fixture").read_text() == "synthetic account state"


def rejected(action, fixture, reason):
    try:
        action(fixture)
    except GateError as error:
        assert str(error) == reason
    else:
        raise AssertionError(reason)


with TemporaryDirectory() as directory:
    fixture = Fixture(Path(directory), candidate_projection=False)
    rejected(apply, fixture, "exact source projection is absent")
    assert not fixture.journal.exists() and fixture.calls == []
    fixture.journal.write_text(json.dumps({"candidate": fixture.new, "state": {}}))
    rejected(rollback, fixture, "exact source projection is absent")
    assert fixture.calls == []
    fixture.assert_released(fixture.old)
    print("Absent release and rollback projections rejected before publication or Portal interruption")


with TemporaryDirectory() as directory:
    fixture = Fixture(Path(directory))
    try:
        runner["verify_stressfrei_start"](
            fixture.project, MODEL, fixture.project / fixture.new,
            {"services": {"portal": {"labels": {PORTAL_LABEL: fixture.new}}}},
        )
    except runner["Invalid"] as error:
        assert str(error) == "Stressfrei Portal state differs at owner"
    else:
        raise AssertionError("Startup accepted mismatched retained ownership")
    apply(fixture)
    fixture.assert_released(fixture.new)
    rollback(fixture)
    fixture.assert_released(fixture.old)
    assert [call[0] for call in fixture.calls] == ["stop", "install", "up", "stop", "install", "up"]
    print("Recorded Portal-only release and rollback preserved DB identity, checkpoints and account state")

with TemporaryDirectory() as directory:
    fixture = Fixture(Path(directory))
    fixture.fail_settings = True
    rejected(apply, fixture, "synthetic PHP readback failure")
    assert not fixture.ready.exists()
    rollback(fixture)
    fixture.assert_released(fixture.old)
    print("Recorded failed PHP readback kept readiness closed and rolled back safely")

with TemporaryDirectory() as directory:
    fixture = Fixture(Path(directory))
    replace = retained_release.replace_marker

    def interrupt(path, text, mode):
        if path.name == "synthetic-runtime":
            raise GateError("synthetic marker interruption")
        replace(path, text, mode)

    with patch.object(retained_release, "replace_marker", side_effect=interrupt):
        rejected(apply, fixture, "synthetic marker interruption")
    assert not fixture.ready.exists()
    rollback(fixture)
    fixture.assert_released(fixture.old)
    print("Recorded interrupted revision stamp update recovered the prior closed release")

with TemporaryDirectory() as directory:
    fixture = Fixture(Path(directory))
    fixture.raids = ["unexpected change"]
    rejected(apply, fixture, "raid or attendance differs from the pre-import baseline")
    assert fixture.calls == [] and fixture.ready.read_text() == fixture.old
    fixture.raids = ["synthetic raid"]
    fixture.db_id = "d" * 64
    rejected(apply, fixture, "database or original restore evidence differs")
    assert fixture.calls == [] and fixture.ready.read_text() == fixture.old
    print("Recorded attendance and database drift failed before publication or interruption")

with TemporaryDirectory() as directory:
    bundle = Path(directory)
    for render, toolkit, ini in (
        ("rollback-render", "rollback-toolkit", "disable_functions=exec,error_log,curl_exec"),
        ("render", "toolkit", "disable_functions=exec,curl_exec"),
    ):
        (bundle / toolkit).mkdir()
        helpers = bundle / render / "helpers"
        helpers.mkdir(parents=True)
        (helpers / "portal.ini").write_text(ini)
    verify_release_scope(bundle, Fixture.old, Fixture.new)
    (bundle / "render/helpers/portal.ini").write_text("disable_functions=exec")
    try:
        verify_release_scope(bundle, Fixture.old, Fixture.new)
    except GateError as error:
        assert str(error) == "retained release contains an unrelated runtime change"
    else:
        raise AssertionError("unrelated PHP permission change accepted")
    print("Retained release scope rejected unrelated PHP permission changes")
