"""Focused setup, mount and input controls using only disposable synthetic inputs."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import runpy
import shlex
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import portal_ops
from restore import Rejected

if __name__ == "__main__" and sys.argv[1:] == ["--native-cleanup-fixture"]:
    gate = shlex.quote(portal_ops.cleanup_session_gate("0123456789ab"))
    print("gate=" + gate)
    print(r'''
set -eu
test ! -e /tmp/.phase1-ready
test -S /workspace/fixture-socket/mariadb.sock
client() { mariadb --protocol=socket --socket=/workspace/fixture-socket/mariadb.sock --batch --skip-column-names --raw --skip-reconnect --skip-force "$@"; }
test "$(client -e 'SELECT @@skip_networking;')" = '1'
host=$(client -e 'SELECT @@hostname;')
printf '%s\n' "$host" | grep -Eq '^[a-f0-9]{12}$'
test "$host" != 0123456789ab
ordinary_gate=$(printf '%s' "$gate" | sed "s/0123456789ab/$host/")
for schema in portaldev wrong_target; do
    client -e "CREATE DATABASE IF NOT EXISTS $schema;"
    client "$schema" <<'SQL'
CREATE TABLE IF NOT EXISTS eqdkp10_styles SELECT 7+seq AS style_id FROM seq_1_to_9;
CREATE TABLE IF NOT EXISTS eqdkp10_portal SELECT seq AS id FROM seq_1_to_23;
CREATE TABLE IF NOT EXISTS cleanup_sentinel SELECT 7 AS value UNION ALL SELECT 19;
SQL
done
mutation='DELETE FROM cleanup_sentinel WHERE value=7;'
check_rejection() {
    if printf '%s\n' "$1" "$mutation" | client "$2" >/dev/null 2>/tmp/cleanup-admission-error; then
        exit 1
    fi
    grep -Eq '^ERROR 1064 ' /tmp/cleanup-admission-error
    test "$(client "$2" -e 'SELECT GROUP_CONCAT(value ORDER BY value) FROM cleanup_sentinel;')" = '7,19'
}
check_rejection "$ordinary_gate" wrong_target
check_rejection "$gate" portaldev
printf '%s\n' "$ordinary_gate" "$mutation" | client portaldev
test "$(client portaldev -e 'SELECT GROUP_CONCAT(value ORDER BY value) FROM cleanup_sentinel;')" = '19'
test "$(client wrong_target -e 'SELECT GROUP_CONCAT(value ORDER BY value) FROM cleanup_sentinel;')" = '7,19'
test ! -e /tmp/.phase1-ready
printf '%s\n' 'MariaDB rejected the wrong schema and server with sentinel rows unchanged. The ordinary gate admitted the synthetic write.'
''')
    sys.exit(0)

ASSETS = Path("/workspace/tools/dev-environment")


def rejects(operation, reason):
    try:
        operation()
    except Rejected as error:
        assert str(error) == reason
    else:
        raise AssertionError(reason)


def native_signin_contract(directory):
    cache = Path(directory)
    state = cache / "synthetic-persistence"
    ready = cache / ".phase1-ready"
    helper = ASSETS / "toolkit/prepared-auth-contract.php"

    def auth(action):
        subprocess.run(["php", helper, action, state], check=True)

    def sql(statement, *, container=None, schema="portaldev"):
        command = ["mariadb", "--no-defaults", "--protocol=socket", "--batch", "--skip-column-names",
                   "--raw", "--skip-reconnect", "--skip-force", "--socket=/workspace/fixture-socket/mariadb.sock", schema]
        result = subprocess.run(command, input=statement.encode(), capture_output=True, timeout=30)
        if result.returncode:
            assert b"ERROR 1064 " in result.stderr, result.stderr.decode()
            if b"invalid sign-in retirement preimage" in result.stderr:
                raise Rejected("native sign-in preimage refused fixture")
            raise Rejected("native sign-in gate refused fixture")
        return result.stdout.decode().splitlines()

    def seed(schema):
        for table in portal_ops.ACCOUNT_TABLES[1:] + ("eqdkp10_styles", "eqdkp10_portal",
                                                     "eqdkp10_portal_layouts"):
            sql(f"CREATE TABLE {table} (id INT) ENGINE=InnoDB; INSERT INTO {table} VALUES (7);", schema=schema)
        sql("CREATE TABLE eqdkp10_config (config_plugin TEXT, config_name TEXT, config_value TEXT) ENGINE=InnoDB; "
            "INSERT INTO eqdkp10_config VALUES ('core','auth_method','db'); "
            "CREATE TABLE eqdkp10_users (user_id INT, user_password TEXT, user_login_key TEXT) ENGINE=InnoDB; "
            "CREATE TABLE eqdkp10_sessions (id INT, payload INT) ENGINE=InnoDB; "
            "INSERT INTO eqdkp10_sessions VALUES (1,7),(2,7); "
            f"INSERT INTO eqdkp10_users VALUES (42, UNHEX('{account['user_password'].encode().hex()}'), "
            f"UNHEX('{account['user_login_key'].encode().hex()}'));", schema=schema)

    auth("seed")
    account, old_cookie = json.loads(state.read_text())
    assert sql("SELECT @@skip_networking;") == ["1"]
    hostname, = sql("SELECT @@hostname;")
    seed("portaldev")
    sql("CREATE DATABASE wrong_target;")
    seed("wrong_target")
    portal_ops.write(cache / "isolation-approved", hostname)
    identity = "a" * 64 + "\n12:34"
    bound = Mock(sql=Mock(side_effect=sql))
    original = portal_ops.account_rows_digest(bound, identity)
    pending = cache / portal_ops.SIGNIN_PENDING
    selector = "id=1"
    before = (identity, original, *portal_ops.signin_preimage(bound, identity, selector, original))
    sentinel = ("SELECT COUNT(*) FROM eqdkp10_users WHERE user_login_key<>''; "
                "SELECT GROUP_CONCAT(id ORDER BY id) FROM eqdkp10_sessions;")
    with patch.multiple(portal_ops, CACHE=cache, RESTORE=cache, READY=ready, RETAINED_PREPARED=True,
                        verify_database=Mock(return_value=identity), verify_prepared_receipts=Mock(return_value=original),
                        verify_prepared_layouts=Mock(),
                        verify_global_factor_setting=Mock(), verify_prepared_cleanup_totals=Mock()):
        operation = portal_ops.retire_prepared_signin
        wrong = Mock(sql=lambda statement, **kwargs: sql(statement, schema="wrong_target", **kwargs))
        rejects(lambda: operation(wrong, selector, 1, before), "native sign-in gate refused fixture")
        assert sql(sentinel, schema="wrong_target") == ["1", "1,2"]
        pending.unlink()
        for table, field, where, original_value in (
            ("eqdkp10_auth_users", "id", "", "7"),
            ("eqdkp10_sessions", "payload", " WHERE id=2", "7"),
            ("eqdkp10_sessions", "payload", " WHERE id=1", "7"),
            ("eqdkp10_users", "user_login_key", "", f"UNHEX('{account['user_login_key'].encode().hex()}')"),
        ):
            change = f"UPDATE {table} SET {field}="
            injected = "'synthetic changed fixture'" if field == "user_login_key" else "8"
            sql(change + injected + where + ";")
            before_attempt = sql(sentinel + f"SELECT HEX({field}) FROM {table}{where};")
            rejects(lambda: operation(bound, selector, 1, before), "native sign-in preimage refused fixture")
            assert sql(sentinel + f"SELECT HEX({field}) FROM {table}{where};") == before_attempt
            assert not ready.exists()
            pending.unlink()
            sql(change + original_value + where + ";")
        sql("CREATE TRIGGER change_protected BEFORE UPDATE ON eqdkp10_users "
            "FOR EACH ROW SET NEW.user_password='changed synthetic sentinel';")
        rejects(lambda: operation(bound, selector, 1, before), "native sign-in gate refused fixture")
        assert sql(sentinel + "SELECT HEX(user_password) FROM eqdkp10_users;") == [
            "1", "1,2", account["user_password"].encode().hex().upper()]
        rejects(lambda: portal_ops.recover_signin_retirement(bound, selector),
                "retirement did not complete or unrelated sessions changed; keep readiness closed")
        pending.unlink()
        sql("DROP TRIGGER change_protected;")
        assert operation(bound, selector, 1, before) == list(before[:3])
        assert sql(sentinel) == ["0", "2"]
        bound.sql.reset_mock()
        assert portal_ops.recover_signin_retirement(bound, selector) == list(before[:3])
        assert all("UPDATE" not in call.args[0] and "DELETE" not in call.args[0] for call in bound.sql.call_args_list)
        assert not ready.exists() and sql(sentinel, schema="wrong_target") == ["1", "1,2"]
        row = "SELECT CONCAT(HEX(user_password),CHAR(9),HEX(user_login_key)) FROM eqdkp10_users;"
        password, key = sql(row)[0].split("\t")
        account.update(user_password=bytes.fromhex(password).decode(), user_login_key=bytes.fromhex(key).decode())
        state.write_text(json.dumps([account, old_cookie]))
        auth("login")
        account, cookie = json.loads(state.read_text())
        key = account["user_login_key"].encode().hex()
        sql(f"UPDATE eqdkp10_users SET user_login_key=UNHEX('{key}') WHERE user_id=42;")
        pair = cache / "prepared-signin-retired"
        release = cache / "prepared-release"
        portal_ops.write(pair, "synthetic retirement proof")
        portal_ops.write(cache / "safe-settings-complete", portal_ops.CANDIDATE)
        with patch.multiple(portal_ops, SWITCH_ENABLED=False, signin_pair_receipt=Mock(return_value=pair),
                            prepared_release_receipt=Mock(return_value=release), safe_state=Mock(),
                            retire_prepared_signin=Mock(side_effect=AssertionError("restart invoked retirement"))):
            portal_ops.publish_checkpoint(release, portal_ops.prepared_release_proof())
            portal_ops.reopen(bound)
        assert ready.read_text() == portal_ops.CANDIDATE and sql(row)[0] == f"{password}\t{key.upper()}"
        account["user_login_key"] = bytes.fromhex(sql(row)[0].split("\t")[1]).decode()
        state.write_text(json.dumps([account, cookie]))
        auth("resume")
    print("Native retirement refused preimage drift and the wrong target, rolled back postcondition drift, and recovered read-only.")


if __name__ == "__main__" and sys.argv[1:] == ["--native-signin-fixture"]:
    with TemporaryDirectory() as native:
        native_signin_contract(native)
    sys.exit(0)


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
                        PREPARED_ACCOUNTS=False, RETAINED_PREPARED=False,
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
            REFERENCE=False, PREPARED_ACCOUNTS=False, RETAINED_PREPARED=False,
            require_owned=Mock(), require_candidate=Mock(), git=Mock(),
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

    def test_retained_start_refuses_database_drift_before_compose(self):
        container_id = "c" * 64
        signature = "d" * 64
        image = "sha256:" + "a" * 64
        db = {"Id": container_id, "Image": image, "Config": {"Labels": {"com.docker.compose.config-hash": signature}},
              "State": {"Running": False}}
        bound = Mock(resources=Mock(return_value={}), dc=Mock(return_value=f"db {signature}".encode()))
        schema = Mock(return_value=("12:33", "12:35"))
        model = {"services": {"portal": {
            "labels": {"org.stressfrei.candidate": self.previous},
            "volumes": [{"target": "/var/www/html", "source": str(self.web), "type": "bind", "read_only": True}],
        }}}
        (self.state / "owner").write_text(f"{self.previous}\nsynthetic\n")
        (self.state / "synthetic-runtime").write_text(f"{self.previous}\n")

        def dispatch():
            return start(self.state.parent, "synthetic", self.state.parent / self.previous, model,
                         ["recorded", "up", "portal"], {}, state=self.state,
                         operator={"require_selection": portal_ops.require_selection, "CANDIDATE": self.previous,
                                   "RETAINED_PREPARED": True,
                                   "start_enrolled_development": portal_ops.start_enrolled_development})

        with patch.multiple(portal_ops, RETAINED_PREPARED=True, Bound=Mock(return_value=bound),
                            stopped_storage_identity=schema,
                            database_checkpoint=Mock(return_value=container_id + "\n12:34")), \
                patch.object(start.__globals__["subprocess"], "call") as compose:
            for resources, resolved_image, reason in (
                ({}, image, "enrolled development database container is absent or replaced"),
                ({"db": dict(db, Id="e" * 64)}, image, "enrolled development database container is absent or replaced"),
                ({"db": db}, "sha256:" + "b" * 64, "enrolled development database image differs"),
                ({"db": db}, image, "stopped enrolled development schema differs"),
            ):
                bound.resources.return_value = resources
                bound.docker.return_value = resolved_image.encode()
                self.ready.write_text(self.previous)
                with self.assertRaisesRegex(Rejected, reason):
                    dispatch()
                self.assertFalse(self.ready.exists())
            self.assertTrue(all(call.args[0] != "start" for call in bound.docker.call_args_list))
            self.assertTrue(all(call.args[0] != "up" for call in bound.dc.call_args_list))
            schema.return_value = ("12:33", "12:34")

            def start_exact(*args):
                if args[0] == "start":
                    self.assertEqual(args, ("start", container_id))
                    with self.assertRaisesRegex(runner["Invalid"], "Portal lifecycle operation is already running"):
                        with runner["stressfrei_lifecycle"](self.state.parent, state=self.state):
                            self.fail("launcher released the lock before starting the enrolled DB")
                    db["State"] = {"Running": True, "Health": {"Status": "healthy"}}
                return image.encode()

            bound.docker.side_effect = start_exact
            self.assertEqual(dispatch(), 0)
            self.assertEqual(bound.dc.call_args.args,
                             ("up", "-d", "--no-build", "--no-deps", "--", "app", "portal"))
            compose.assert_not_called()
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
    identity = "a" * 64 + "\n12:34"
    original = "b" * 64
    ready = cache / "ready"
    for name in ("prepared-accounts-original", "prepared-accounts-cleanup", "prepared-accounts-started"):
        portal_ops.write(cache / name, original)
    portal_ops.write(cache / "prepared-cleanup-attempted", identity)
    portal_ops.write(cache / "safe-settings-complete", revision)
    portal_ops.write(cache / "retained-db", identity)
    receipt = cache / "prepared-signin-retired"
    with patch.multiple(portal_ops, create=True, RETAINED_PREPARED=True, PREPARED_ACCOUNTS=True,
                        CACHE=cache, READY=ready, PORT=18083, verify_database=Mock(return_value=identity),
                        signin_pair_receipt=Mock(return_value=receipt)):
        bound = Mock()
        rejects(lambda: portal_ops.verify_account_setup(bound), "prepared sign-in retirement is required")
        portal_ops.write(receipt, json.dumps({"18083": [identity, original, "c" * 64],
                                             "18084": ["d" * 64 + "\n12:35", original, "c" * 64]}))
        portal_ops.verify_account_setup(bound)
        bound.sql.assert_not_called()
        rejects(lambda: portal_ops.activate(bound), "retained prepared setup cannot replay activation")
        rejects(lambda: portal_ops.restore_snapshot("restore", Mock()), "retained prepared setup cannot replay restore")
    assert not ready.exists()
print("Retained account gate requires the one-time retirement receipt")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    ready = cache / "ready"
    portal_ops.write(cache / "safe-settings-complete", revision)
    with patch.multiple(portal_ops, PREPARED_ACCOUNTS=True, RETAINED_PREPARED=True, SWITCH_ENABLED=False,
                        CACHE=cache, READY=ready, verify_database=Mock(),
                        verify_prepared_layouts=Mock(), safe_state=Mock()):
        rejects(lambda: portal_ops.reopen(Mock()), "fresh closed-pair verification is required")
    assert not ready.exists()
print("A historical retirement receipt alone cannot publish first readiness")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    restore_state = cache / "restore"
    restore_state.mkdir()
    (restore_state / "comparison-complete").touch()
    portal_ops.write(cache / "archive-counts-complete", revision)
    server = "a" * 12
    portal_ops.write(restore_state / "isolation-approved", server)
    cron = cache / "core/cronjobs"
    cron.mkdir(parents=True)
    (cron / "daily_crontask.class.php").touch()
    bound = Mock(source=cache, sql=Mock(side_effect=[[server], ["1", "0"], ["1"], []]))
    ready = cache / "ready"
    cleanup = Mock()
    startup = Mock()
    with patch.multiple(portal_ops, create=True, PREPARED_ACCOUNTS=True, RETAINED_PREPARED=False, CACHE=cache,
                        RESTORE=restore_state, READY=ready, cleanup_prepared_archive=cleanup,
                        verify_prepared_startup=startup, verify_database=Mock(),
                        verify_prepared_layouts=Mock(), safe_state=Mock(), hide_external_widgets=Mock(),
                        retire_api_credentials=Mock(side_effect=AssertionError("prepared account keys were retired"))):
        portal_ops.activate(bound)
    cleanup.assert_called_once_with(bound)
    startup.assert_called_once_with(bound)
    assert "eqdkp10_users" not in bound.sql.call_args.args[0]
    assert "eqdkp10_sessions" not in bound.sql.call_args.args[0]
    assert ready.read_text() == revision
print("Prepared activation preserved imported accounts and ran cleanup and startup verification")

with TemporaryDirectory() as directory:
    cache = Path(directory)
    restore_state = cache / "restore"
    restore_state.mkdir()
    (restore_state / "comparison-complete").touch()
    portal_ops.write(cache / "archive-counts-complete", revision)
    portal_ops.write(restore_state / "isolation-approved", "a" * 12)
    cron = cache / "core/cronjobs"
    cron.mkdir(parents=True)
    (cron / "daily_crontask.class.php").touch()
    bound = Mock(source=cache, sql=Mock(side_effect=[["a" * 12], ["1", "0"], ["1"]]))
    steps = Mock()
    steps.retire.side_effect = Rejected("synthetic API failure")
    ready = cache / "ready"
    with patch.multiple(portal_ops, PREPARED_ACCOUNTS=False, RETAINED_PREPARED=False, CACHE=cache, READY=ready,
                        RESTORE=restore_state, verify_database=Mock(),
                        hide_external_widgets=steps.hide, retire_api_credentials=steps.retire):
        rejects(lambda: portal_ops.activate(bound), "synthetic API failure")
    assert [call[0] for call in steps.mock_calls] == ["hide", "retire"] and not ready.exists()
print("Default activation hides external widgets before API-key retirement")

class PreparedPublicationContract(unittest.TestCase):
    def exercise(self, failure):
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            restore_state = cache / "restore"
            restore_state.mkdir()
            (restore_state / "comparison-complete").touch()
            portal_ops.write(cache / "archive-counts-complete", revision)
            server = "a" * 12
            portal_ops.write(restore_state / "isolation-approved", server)
            cron = cache / "core/cronjobs"
            cron.mkdir(parents=True)
            (cron / "daily_crontask.class.php").touch()
            bound = Mock(source=cache, sql=Mock(side_effect=[[server], ["1", "0"], ["1"], []]))
            ready = cache / "ready"
            startup = Mock()
            layout = Mock(side_effect=Rejected("prepared layout references differ") if failure == "layout" else None)
            fchmod = portal_ops.os.fchmod
            create_stage = portal_ops.NamedTemporaryFile
            stages = 0

            def staged_mode(fd, mode):
                if failure == "mode" and mode == 0o444:
                    raise OSError("synthetic readiness mode failure")
                return fchmod(fd, mode)

            def stage(*args, **kwargs):
                nonlocal stages
                stages += 1
                staged = create_stage(*args, **kwargs)
                if failure == "write" and stages == 2:
                    write = staged.write

                    def partial_write(text):
                        write(text[:1])
                        raise OSError("synthetic readiness write failure")

                    staged.write = partial_write
                return staged

            with patch.multiple(portal_ops, create=True, PREPARED_ACCOUNTS=True, RETAINED_PREPARED=False, CACHE=cache,
                                RESTORE=restore_state, READY=ready, cleanup_prepared_archive=Mock(),
                                verify_prepared_startup=startup, verify_prepared_layouts=layout,
                                verify_database=Mock(), safe_state=Mock(), hide_external_widgets=Mock()), \
                    patch.object(portal_ops.os, "fchmod", staged_mode), \
                    patch.object(portal_ops, "NamedTemporaryFile", side_effect=stage):
                if failure == "layout":
                    rejects(lambda: portal_ops.activate(bound), "prepared layout references differ")
                else:
                    with self.assertRaisesRegex(OSError, f"synthetic readiness {failure} failure"):
                        portal_ops.activate(bound)
            startup.assert_called_once_with(bound)
            self.assertFalse(ready.exists(), "failed activation published readiness")

    def test_inherited_reference_drift_keeps_readiness_closed(self):
        self.exercise("layout")

    def test_readiness_mode_failure_keeps_readiness_closed(self):
        self.exercise("mode")

    def test_partial_readiness_write_keeps_readiness_closed(self):
        self.exercise("write")

    def test_reopen_rejects_layout_drift(self):
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            ready = cache / "ready"
            portal_ops.write(cache / "safe-settings-complete", revision)
            layout = Mock(side_effect=Rejected("prepared layout references differ"))
            with patch.multiple(portal_ops, PREPARED_ACCOUNTS=True, RETAINED_PREPARED=False, SWITCH_ENABLED=False, CACHE=cache,
                                READY=ready, verify_database=Mock(), verify_prepared_layouts=layout):
                rejects(lambda: portal_ops.reopen(Mock()), "prepared layout references differ")
            self.assertFalse(ready.exists())


prepared_publication = unittest.defaultTestLoader.loadTestsFromTestCase(PreparedPublicationContract)
assert unittest.TextTestRunner(verbosity=2).run(prepared_publication).wasSuccessful(), "prepared publication contracts failed"

def php_readback(*args, data):
    assert args[:5] == ("exec", "-T", "app", "php", "-n")
    return subprocess.check_output(args[3:], input=data, stderr=subprocess.DEVNULL)


inherited = b'a:1:{s:6:"middle";a:1:{i:0;i:63;}}'
bound = SimpleNamespace(dc=php_readback, sql=Mock())
bound.sql.side_effect = [["16"], ["3\t" + inherited.hex()]]
portal_ops.verify_prepared_layouts(bound)
assert "id NOT IN (34,42,47,65)" in bound.sql.call_args_list[0].args[0]
for modules, layouts in (
    (["16"], ["3\t" + inherited.replace(b"i:63", b"i:16").hex()]),
    (["16","63"], ["3\t" + inherited.hex()]),
    (["16"], ["3\t" + inherited.replace(b"i:0;", b"i:1;").hex()]),
    (["16"], ["3\t" + inherited.hex(), "4\t" + inherited.replace(b"i:63", b"i:34").hex()]),
    (["16"], ["3\t" + inherited.hex(), "4\t" + inherited.replace(b"i:63", b"i:99").hex()]),
):
    bound.sql.side_effect = [modules, layouts]
    rejects(lambda: portal_ops.verify_prepared_layouts(bound), "prepared layout references differ")
print("Prepared layout controls accepted the pinned occurrence and rejected removal, relocation and new references")

subprocess.run(["php", "-r", r'''
class gen_class { protected $root_path = "/workspace/"; }
require "/workspace/core/encrypt.class.php";
$original = new encrypt("synthetic-original-key");
$local = new encrypt("synthetic-local-key");
$factorRecord = serialize(["twofactor" => "synthetic-factor-data"]);
$stored = $original->encrypt($factorRecord);
if (unserialize($original->decrypt($stored), ["allowed_classes" => false]) !==
       ["twofactor" => "synthetic-factor-data"] ||
    @unserialize($local->decrypt($stored), ["allowed_classes" => false]) !== false) exit(1);
'''], check=True, stderr=subprocess.DEVNULL)
print("Synthetic factor record round-tripped with its original key and was unreadable with a different key")

with TemporaryDirectory() as directory:
    project = Path(directory)
    restore_state = project / "restore"
    restore_state.mkdir()
    (project / "database").mkdir()
    sql = "START TRANSACTION;\nDELETE FROM eqdkp10_styles WHERE style_id IN (5);\nCOMMIT;\n"
    (project / "database/delete-archivierte.sql").write_text(sql)
    ready = project / "ready"
    portal_ops.write(project / "archive-counts-complete", revision)
    portal_ops.write(restore_state / "comparison-complete", "")
    hostname = "a" * 12
    identity = f"{'a' * 64}\n12:34"
    original = "b" * 64
    portal_ops.write(restore_state / "isolation-approved", hostname)
    attempt = project / "prepared-cleanup-attempted"
    cleanup = project / "prepared-accounts-cleanup"

    def sql_on_target(batch, *, container):
        assert container == identity.splitlines()[0]
        assert batch.index("EXECUTE cleanup_gate") < batch.index(sql)
        assert f"BINARY @@hostname='{hostname}'" in batch
        assert "BINARY DATABASE()='portaldev'" in batch and "CURRENT_USER()='root@localhost'" in batch
        raise Rejected("required command failed")

    bound = Mock(sql=Mock(side_effect=sql_on_target))
    archive_counts = Mock(side_effect=Rejected("verified archive database or row counts differ"))
    accounts = Mock(return_value=(identity, original))
    with patch.multiple(portal_ops, PREPARED_ACCOUNTS=True, PROJECT=project, CACHE=project, RESTORE=restore_state,
                        READY=ready, CLEANUP_HASH=hashlib.sha256(sql.encode()).hexdigest(),
                        verify_original_accounts=accounts, verify_archived_counts=archive_counts,
                        verify_prepared_layouts=Mock()):
        ready.touch()
        rejects(lambda: portal_ops.cleanup_prepared_archive(bound), "prepared cleanup requires closed readiness")
        ready.unlink()
        rejects(lambda: portal_ops.cleanup_prepared_archive(bound), "verified archive database or row counts differ")
        bound.sql.assert_not_called()
        assert not attempt.exists()
        archive_counts.side_effect = None
        rejects(lambda: portal_ops.cleanup_prepared_archive(bound), "required command failed")
        assert attempt.exists() and not cleanup.exists() and not ready.exists()
        rejects(lambda: portal_ops.cleanup_prepared_archive(bound), "prepared cleanup was already attempted")
        bound.sql.assert_called_once()
print("Closed readiness and original DB admission required before cleanup. Failed write stayed single-use.")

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
    accounts = Mock(return_value="b" * 64)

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
                        PREPARED_ACCOUNTS=True, RETAINED_PREPARED=False, verify_archived_counts=archive_counts,
                        account_rows_digest=accounts):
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
        accounts.assert_not_called()
        archive_counts.side_effect = None
        portal_ops.restore_snapshot("verify-restore", worker)
        archive_counts.assert_called_with(bound, db_id, hostname)
        accounts.assert_called_once_with(bound, db_id)
        assert (cache / "prepared-accounts-original").read_text() == accounts.return_value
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
