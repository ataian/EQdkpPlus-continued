"""Rehearse release and rollback with synthetic state and recorded service calls."""

import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent))
try:
    import retained_release
    from retained_release import PORTAL_LABEL, GateError, apply, markers, rollback, verify_release_scope
finally:
    sys.path.pop(0)

sys.path.insert(0, "/opt/project-dev/stressfrei")
try:
    import portal_ops
    from restore import Rejected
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

with TemporaryDirectory() as directory:
    root = Path(directory)
    receipt = root / "release"
    revision = Fixture.new
    operators = []
    for port in (18083, 18084):
        private = root / str(port)
        private.mkdir(mode=0o700)
        (private / "web/data").mkdir(parents=True)
        bound = Mock(revision=revision, sql=Mock(return_value=["0", "0"]))
        ops = Mock(PRIVATE=private, READY=private / "web/.phase1-ready", SIGNIN_KEYS="synthetic predicate",
                   prepared_release_receipt=Mock(return_value=receipt),
                   prepared_release_proof=Mock(return_value="synthetic receipt"),
                   read_checkpoint=portal_ops.read_checkpoint,
                   verify_database=Mock(return_value="verified fixture"),
                   verify_signin_pair_receipt=Mock(return_value="protected fixture"),
                   account_rows_digest=Mock(return_value="protected fixture"))
        operators.append((ops, bound))
    (dev, _), (ref, _) = operators
    original = {"auth_method": "6462"}
    for failed in (ref.verify_closed_runtime, ref.verify_original_auth_settings, ref.verify_prepared_cleanup_totals):
        failed.side_effect = GateError("synthetic pre-release drift")
        try:
            retained_release.verify_prepared_pair(operators, "synthetic selector", original, closed=True)
        except GateError as error:
            assert str(error) == "synthetic pre-release drift"
        else:
            raise AssertionError("drift would allow pair publication")
        failed.side_effect = None
        assert not any(path.exists() for path in (dev.READY, ref.READY, receipt))
    assert not dev.publish_checkpoint.called and not ref.publish_checkpoint.called
    retained_release.verify_prepared_pair(operators, "synthetic selector", original, closed=True)

    def publish(path, text, mode=0o600):
        path.write_text(text)
        path.chmod(mode)

    def verify_committed_receipt():
        with patch.multiple(portal_ops, prepared_release_receipt=dev.prepared_release_receipt,
                            prepared_release_proof=dev.prepared_release_proof):
            portal_ops.verify_prepared_release()

    dev.publish_checkpoint.side_effect = publish
    dev.verify_prepared_release.side_effect = verify_committed_receipt
    ref.publish_checkpoint.side_effect = OSError("synthetic reference publication failure")
    try:
        retained_release.publish_prepared_pair(operators)
    except OSError as error:
        assert str(error) == "synthetic reference publication failure"
    else:
        raise AssertionError("partial pair publication succeeded")
    assert not any(path.exists() for path in (dev.READY, ref.READY, receipt))
    ref.publish_checkpoint.side_effect = publish

    def refuse_receipt(path, text, mode=0o600):
        if path == receipt:
            raise OSError("synthetic pair commit failure")
        publish(path, text, mode)

    dev.publish_checkpoint.side_effect = refuse_receipt
    try:
        retained_release.publish_prepared_pair(operators)
    except OSError as error:
        assert str(error) == "synthetic pair commit failure"
    else:
        raise AssertionError("release succeeded without committing the receipt")
    assert not any(path.exists() for path in (dev.READY, ref.READY, receipt))
    dev.publish_checkpoint.side_effect = publish

    def reopen(ops, bound):
        with patch.multiple(portal_ops, READY=ops.READY, SWITCH_ENABLED=False, RETAINED_PREPARED=True,
                            selected_source=Mock(return_value=bound.revision), verify_closed_runtime=Mock(),
                            prepared_release_receipt=ops.prepared_release_receipt,
                            prepared_release_proof=ops.prepared_release_proof):
            portal_ops.reopen(bound)

    retained_release.publish_prepared_pair(operators)
    retained_release.recover_prepared_publication(operators)
    ref.account_rows_digest.return_value = "synthetic protected drift"
    try:
        retained_release.verify_prepared_pair(operators, "synthetic selector", original, closed=True)
    except GateError as error:
        assert str(error) == "protected account, factor or permission data differs"
    else:
        raise AssertionError("recovery accepted protected drift")
    failures = []
    for ops, bound in operators:
        try:
            reopen(ops, bound)
        except Rejected as error:
            assert str(error) == "fresh closed-pair verification is required"
        else:
            failures.append("ordinary reopen admitted after rejected pair recovery")
            ops.READY.unlink()
    assert not dev.READY.exists() and not ref.READY.exists()
    ref.account_rows_digest.return_value = "protected fixture"
    retained_release.verify_prepared_pair(operators, "synthetic selector", original, closed=True)
    link = os.link

    def interrupt_after_first_ready(source, target):
        link(source, target)
        if target == dev.READY:
            os._exit(23)

    child = os.fork()
    if child == 0:
        with patch.object(os, "link", side_effect=interrupt_after_first_ready):
            retained_release.publish_prepared_pair(operators)
        os._exit(24)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 23
    assert dev.READY.exists() and not ref.READY.exists()
    verify_committed_receipt()
    retained_release.recover_prepared_publication(operators)

    def verify_inventory(ops):
        with patch.multiple(portal_ops, PRIVATE=ops.PRIVATE, READY=ops.READY):
            portal_ops.verify_document_links(set())

    for ops, _ in operators:
        ops.verify_closed_runtime.side_effect = lambda bound, ops=ops: verify_inventory(ops)
    try:
        retained_release.verify_prepared_pair(operators, "synthetic selector", original, closed=True)
    except Rejected as error:
        failures.append(f"abrupt publication blocked fresh inventory checks: {error}")
    assert not failures, "; ".join(failures)
    retained_release.publish_prepared_pair(operators)
    assert dev.READY.read_text() == ref.READY.read_text() == revision
    for ops, bound in operators:
        ops.READY.unlink()
        reopen(ops, bound)
        assert ops.READY.read_text() == revision
    print("Abrupt publication reached fresh inventory checks. Rejected recovery blocked ordinary reopen until pair success")

with TemporaryDirectory() as directory:
    operators = []
    for port in (18083, 18084):
        state = Path(directory) / str(port)
        state.mkdir()
        proof = [str(port), "source receipt", "protected aggregate"]
        ops = Mock(PORT=port, READY=state / "ready", CACHE=state, SIGNIN_PENDING="pending",
                   plan_signin_retirement=Mock(return_value=tuple(proof + ["session aggregate"])),
                   recover_signin_retirement=Mock(return_value=proof))

        def mutate(*args, state=state, proof=proof):
            (state / "pending").touch()
            return proof

        ops.retire_prepared_signin.side_effect = mutate
        operators.append((ops, Mock()))
    (dev, _), (ref, _) = operators
    mutate_reference = ref.retire_prepared_signin.side_effect
    ref.retire_prepared_signin.side_effect = GateError("synthetic interruption after first commit")
    try:
        retained_release.retire_prepared_pair(operators, "synthetic selector", 1, {})
    except GateError as error:
        assert str(error) == "synthetic interruption after first commit"
    else:
        raise AssertionError("interrupted retirement returned a pair receipt")
    ref.retire_prepared_signin.side_effect = mutate_reference
    pair = retained_release.retire_prepared_pair(operators, "synthetic selector", 1, {})
    dev.retire_prepared_signin.assert_called_once()
    dev.recover_signin_retirement.assert_called_once()
    assert set(pair) == {"18083", "18084"} and not dev.READY.exists() and not ref.READY.exists()
    print("Interrupted pair retirement recovered the committed target without replay and left both gates closed")
