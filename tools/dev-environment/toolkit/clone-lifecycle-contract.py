"""Focused setup, mount and input controls using only disposable synthetic inputs."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import runpy
import sqlite3
import unittest
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

if __name__ == "baseline_contract":
    class BaselineAdmissionContract(unittest.TestCase):
        def setUp(self):
            source = Path(__file__).resolve().parents[1] / "portal-smf-baseline/baseline.py"
            self.baseline = runpy.run_path(str(source))["start_web"].__globals__

        def test_backend_ports_exclude_both_database_interfaces(self):
            from ipaddress import IPv4Network
            baseline = self.baseline
            baseline["SUBNETS"] = list(IPv4Network("10.214.93.0/24").subnets(new_prefix=27))
            self.assertEqual(baseline["app_ports_config"](), b"Listen 127.0.0.1:80\nListen 10.214.93.34:80\n")
            baseline["MODEL"] = "synthetic"
            baseline["docker"] = Mock(return_value=b"0: 00000000:0050 00000000:0000 0A\n")
            services = {
                "app": {"Id": "synthetic", "NetworkSettings": {"Networks": {
                    "synthetic_web": {"IPAddress": "10.214.93.34"},
                }}},
            }
            with self.assertRaisesRegex(ValueError, "backend HTTP listener scope differs"):
                baseline["verify_backend"](services, ingress_stopped=True)

        def test_native_apache_fixture_holds_failed_backend(self):
            import http.client
            import socket
            import time
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                root = Path(directory)
                root.chmod(0o755)
                readiness = root / "ready"
                mime_types = root / "mime.types"
                mime_types.write_text("text/plain txt\n")
                with socket.socket() as first, socket.socket() as second:
                    first.bind(("127.0.0.1", 0))
                    second.bind(("127.0.0.3", 0))
                    app_port, ingress_port = first.getsockname()[1], second.getsockname()[1]
                baseline.update(HOST=f"localhost:{ingress_port}", web_addresses=lambda: ("127.0.0.2", "127.0.0.3"))
                site = baseline["apache_config"]().decode().replace("/opt/baseline/ready", str(readiness))
                site = site.replace("http://127.0.0.2/", f"http://127.0.0.2:{app_port}/")

                def start(name, port, listeners, flags):
                    config = root / (name + ".conf")
                    log = root / (name + ".log")
                    rendered = site.replace("*:80", f"*:{port}").replace("/dev/null", str(log))
                    config.write_text('ServerRoot "/etc/apache2"\nIncludeOptional mods-enabled/*.load\n'
                                      'User www-data\nGroup www-data\n'
                                      f'ErrorLog "{log}"\nDefaultRuntimeDir "{root}"\nTypesConfig "{mime_types}"\n'
                                      f'PidFile "{root / (name + ".pid")}"\n' + listeners + rendered)
                    return subprocess.Popen(["apache2", "-f", config, "-DFOREGROUND", *flags],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)

                def response(address, port, host):
                    client = http.client.HTTPConnection(address, port, timeout=1)
                    try:
                        client.request("GET", "/", headers={"Host": host})
                        return client.getresponse().status
                    finally:
                        client.close()

                def wait_for(process, address, port, host, status):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and process.poll() is None:
                        try:
                            self.assertEqual(response(address, port, host), status)
                            return
                        except ConnectionError:
                            time.sleep(0.1)
                    if process.poll() is not None:
                        message = process.stderr.read().decode(errors="replace").replace(str(root), "[fixture]")
                        logs = " ".join(path.read_text(errors="replace") for path in root.glob("*.log"))
                        self.fail(f"synthetic Apache exited ({process.returncode}): "
                                  + (message + logs).replace(str(root), "[fixture]").strip())
                    self.fail("synthetic Apache route did not become ready")

                app = start("app", app_port, baseline["app_ports_config"]().decode().replace(":80", f":{app_port}"), ())
                ingress = None
                try:
                    wait_for(app, "127.0.0.2", app_port, baseline["HOST"], 302)
                    with self.assertRaises(ConnectionRefusedError):
                        socket.create_connection(("127.0.0.4", app_port), 1)
                    ingress = start("ingress", ingress_port, f"Listen 127.0.0.3:{ingress_port}\n", ("-D", "BASELINE_INGRESS"))
                    wait_for(ingress, "127.0.0.3", ingress_port, baseline["HOST"], 503)
                    self.assertEqual(response("127.0.0.3", ingress_port, f"127.0.0.3:{ingress_port}"), 403)
                    readiness.touch()
                    self.assertEqual(response("127.0.0.3", ingress_port, baseline["HOST"]), 302)
                    readiness.unlink()
                    app.terminate()
                    app.wait(timeout=5)
                    self.assertEqual(response("127.0.0.3", ingress_port, baseline["HOST"]), 503)
                finally:
                    for process in (ingress, app):
                        if process is not None and process.poll() is None:
                            process.terminate()
                            process.wait(timeout=5)
                        if process is not None:
                            process.stderr.close()

        def test_peer_bind_overlap_rejected_after_nonoverlap_control(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                root = Path(directory)
                own = root / "owned"
                sibling = root / "separate"
                services = {"app": {"Id": "app", "Mounts": [
                    {"Type": "bind", "Source": str(own), "RW": True},
                ]}}
                source = sibling

                def docker(*args):
                    if args[0] == "ps":
                        return b"app\npeer\n"
                    return json.dumps([{"Type": "bind", "Source": str(source), "RW": True}]).encode()

                baseline["docker"] = docker
                baseline["verify_peer_writes"](services)
                source = own / "overlap"
                with self.assertRaisesRegex(ValueError, "peer mount overlaps"):
                    baseline["verify_peer_writes"](services)

        def test_media_admission_requires_owner_pin_and_rejects_cache_paths(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "owner-approved media manifest"):
                    baseline["approved_media"](None, None)
                manifest = Path(directory) / "manifest.json"
                payload = json.dumps({"data/" + "a" * 32 + "/files/cache/fixture.png": "b" * 64}).encode()
                manifest.write_bytes(payload)
                manifest.chmod(0o600)
                with self.assertRaisesRegex(ValueError, "invalid approved media entry"):
                    baseline["approved_media"](manifest, hashlib.sha256(payload).hexdigest())

        def test_archive_payload_keeps_both_dumps_in_scope(self):
            import gzip
            from io import BytesIO
            baseline = self.baseline
            scan = baseline["scan"]
            for prefix in ("eqdkp10_", "smf_"):
                name = (prefix + "fixture").encode()
                schema = b"CREATE TABLE `" + name + b"` (`id` INT) ENGINE=InnoDB;\n"
                row = b"INSERT INTO `" + name + b"` VALUES (7);\n"
                drop = b"DROP TABLE IF EXISTS `" + name + b"`;\n"
                output = BytesIO()
                charset = b"/*!40101 SET NAMES utf8 */;\n"
                self.assertEqual(scan(gzip.compress(charset + drop + schema + row), output.write, prefix=prefix),
                                 {name.decode(): 1})
                self.assertEqual(output.getvalue(), schema + row)
            self.assertTrue(baseline["require_import_grant"](
                "forumdb", "GRANT SELECT, INSERT, CREATE ON `forumdb`.* TO `baseline_import`@`localhost`"))
            self.assertFalse(baseline["require_import_grant"](
                "portaldb", "GRANT SELECT, INSERT, CREATE ON `forumdb`.* TO `baseline_import`@`localhost`"))

        def test_missing_staged_files_never_starts_web(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                ready = Path(directory) / "runtime/ready"
                dc = Mock()
                baseline.update(STATE=Path(directory), verify_targets=Mock(), dc=dc,
                                verify_staged_web=Mock(side_effect=ValueError("staged input missing")))
                with self.assertRaisesRegex(ValueError, "staged input missing"):
                    baseline["start_web"]()
                dc.assert_not_called()
                self.assertFalse(ready.exists())

        def test_restore_client_pins_container_storage_and_session(self):
            baseline = self.baseline
            target = {"container": "a" * 64, "hostname": "a" * 12, "storage": ["4:1", "4:2"]}
            docker = Mock(return_value=b"")
            baseline.update(verified_target=lambda _: (target, True), docker=docker)
            baseline["sql"]("portaldb", data=b"-- synthetic archive marker\n", restoring=True)
            args, kwargs = docker.call_args
            self.assertEqual(args[:3], ("exec", "-i", target["container"]))
            self.assertIn("4:2", args)
            self.assertIn("--skip-reconnect", args)
            self.assertIn("--defaults-extra-file=/run/secrets/local/import.cnf", args)
            gate, archive = kwargs["data"].split(b"-- synthetic archive marker")
            self.assertIn(b"NOT EXISTS", gate)
            self.assertIn(b"baseline_import@localhost", gate)
            self.assertIn(b"baseline_import@localhost", archive)
            self.assertIn(b"BINARY @@hostname='aaaaaaaaaaaa'", gate)
            self.assertIn(b"EXECUTE baseline_gate", gate)
            self.assertIn(b"EXECUTE baseline_gate", archive)

        def test_selected_storage_drift_is_rejected(self):
            baseline = self.baseline
            original = {"container": "a" * 64, "storage": ["4:1", "4:2"]}
            baseline.update(private_json=lambda _: {"portaldb": original, "forumdb": {}},
                            observe_target=lambda _, **kwargs: (original | {"storage": ["4:1", "4:3"]}, True))
            with self.assertRaisesRegex(ValueError, "storage identity changed"):
                baseline["verified_target"]("portaldb")

        def test_restart_holds_before_rejecting_storage_drift(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                ready = state / "runtime/ready"
                ready.parent.mkdir()
                ready.touch()
                docker = Mock()

                def reject_storage(*, allow_stopped):
                    self.assertTrue(allow_stopped)
                    self.assertFalse(ready.exists())
                    docker.assert_called_once_with("stop", "--time", "10", "a" * 64)
                    raise ValueError("storage drift")

                baseline.update(STATE=state, verify_staged_web=Mock(), verify_targets=reject_storage,
                                verify_retained_web=Mock(return_value=("a" * 64, True)), docker=docker)
                with self.assertRaisesRegex(ValueError, "storage drift"):
                    baseline["restart"]()
                self.assertFalse(ready.exists())

        def test_recovery_requires_both_account_records_without_handoff(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                baseline.update(STATE=state, ORIGIN="http://localhost:18091", REVISION="a" * 40,
                                team_records=Mock(return_value="both synthetic records"))
                identity = baseline["operation_identity"]()
                for name, receipt in (
                    ("provision-verified.json", {"identity": identity, "records": "both synthetic records"}),
                    ("provision-plan.json", {"identity": identity, "accounts": [
                        {"username": "SyntheticOne", "role": "member"},
                        {"username": "SyntheticTwo", "role": "raid-importer"},
                    ]}),
                ):
                    baseline["publish"](state / name, json.dumps(receipt))
                baseline["verify_provision"]()
                baseline["team_records"].return_value = "one missing record"
                with self.assertRaisesRegex(ValueError, "disposable team records differ"):
                    baseline["verify_provision"]()

        def test_restart_starts_owned_stopped_ids_and_reconciles_pending_provision(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                (state / "activation-verified.json").touch()
                (state / "provision-plan.json").touch()
                observed = Mock(return_value=b"healthy\nhealthy\n")
                release = Mock()
                admitted = {"portaldb": ("admitted-portal", False), "forumdb": ("admitted-forum", True)}
                web = Mock(side_effect=lambda name: ("admitted-" + name, False))
                baseline.update(STATE=state, verify_staged_web=Mock(),
                                verify_targets=Mock(return_value=admitted), verify_retained_web=web,
                                peer_state=lambda: [], service_details=Mock(side_effect=AssertionError("second lookup")),
                                docker=observed, verify_networks=Mock(), verify_held_http=Mock(), release=release,
                                verify_activation_receipt=Mock(), verify_provision=Mock())
                (state / "runtime").mkdir()
                baseline["restart"]()
                self.assertEqual([call.args for call in observed.call_args_list if call.args[0] != "inspect"], [
                    ("start", "admitted-portal"), ("restart", "--time", "10", "admitted-forum"),
                    ("start", "admitted-app"), ("start", "admitted-ingress"),
                ])
                self.assertEqual([call.args for call in web.call_args_list], [("ingress",), ("app",)])
                self.assertEqual(baseline["verify_targets"].call_args_list[0].kwargs, {"allow_stopped": True})
                release.assert_not_called()
                baseline["verify_held_http"].assert_called_once()
                (state / "provision-verified.json").touch()
                baseline["restart"]()
                release.assert_called_once_with([], baseline["verify_provision"])
                observed.reset_mock()
                baseline["stop"]()
                observed.assert_called_once_with("stop", "--time", "10", "admitted-forum")

        def test_preserve_identity_across_portal_rehash_and_forum_logout(self):
            baseline = self.baseline
            names = ("SyntheticOne", "SyntheticTwo")
            accounts = [
                {"username": name, "password": f"synthetic-{idx}", "role": role, "smf_group": 7, "smf_salt": "1a2b"}
                for idx, (name, role) in enumerate(zip(names, ("member", "raid-importer")))
            ]
            hashes = [hashlib.sha512((a["username"] + a["password"]).encode()).hexdigest() + ":" + a["username"]
                      for a in accounts]
            ids = [31, 32]
            access = [[], ["a_raid_upd\tY", "a_raidlogimport_dkp\tY"]]
            forum_rows = [
                [str(41 + idx), hashlib.sha1((a["username"].lower() + a["password"]).encode()).hexdigest(),
                 "7", "1", a["smf_salt"]]
                for idx, a in enumerate(accounts)
            ]

            def read(db, query):
                self.assertTrue(query.startswith("SELECT "))
                idx = next(i for i, name in enumerate(names) if baseline["literal"](name) in query)
                if db == "forumdb":
                    row = forum_rows[idx]
                    return ["\t".join(row if "password_salt" in query else row[:-1])] if row else []
                if query.startswith("SELECT u.user_id"):
                    return [f"{ids[idx]}\t{hashes[idx]}\t3\t1\t1"] if ids[idx] else []
                return access[idx]

            def php_exec(*args, data):
                self.assertEqual(args[:5], ("exec", "-i", "admitted-app", "php", "-r"))
                return subprocess.run(["php", "-r", args[-1]], input=data, capture_output=True, check=True).stdout

            baseline.update(sql=read, docker=php_exec, verify_retained_web=lambda _: ("admitted-app", True))
            expected = baseline["team_records"](accounts)
            legacy = hashes[0]
            hashes[0] = subprocess.run(
                ["php", "-r", "echo password_hash(stream_get_contents(STDIN), PASSWORD_BCRYPT);"],
                input=accounts[0]["password"].encode(), capture_output=True, check=True,
            ).stdout.decode()
            self.assertEqual(baseline["team_records"](accounts), expected)
            hashes[0] = legacy
            forum_rows[0][-1] = "3c4d"
            self.assertEqual(baseline["team_records"](accounts), expected)

            forum = forum_rows[0][:]
            forum_rows[0][0] = "78"
            self.assertNotEqual(baseline["team_records"](accounts), expected)
            forum_rows[0] = []
            with self.assertRaisesRegex(ValueError, "disposable team records differ"):
                baseline["team_records"](accounts)
            forum_rows[0] = forum[:]
            forum_rows[0][2] = "8"
            with self.assertRaisesRegex(ValueError, "access"):
                baseline["team_records"](accounts)
            forum_rows[0] = forum[:]
            forum_rows[0][1] = forum_rows[1][1]
            with self.assertRaisesRegex(ValueError, "Forum disposable credential continuity differs"):
                baseline["team_records"](accounts)
            forum_rows[0] = forum

            ids[0] = 77
            self.assertNotEqual(baseline["team_records"](accounts), expected)
            ids[0] = 0
            with self.assertRaisesRegex(ValueError, "disposable team records differ"):
                baseline["team_records"](accounts)
            ids[0] = 31
            access[1] = []
            with self.assertRaisesRegex(ValueError, "access"):
                baseline["team_records"](accounts)
            access[1] = ["a_raid_upd\tY", "a_raidlogimport_dkp\tY"]
            hashes[0] = hashes[1]
            with self.assertRaisesRegex(ValueError, "credential"):
                baseline["team_records"](accounts)

        def test_lint_source_requires_exact_staged_files(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                root = Path(directory)
                entry = root / "synthetic.php"
                entry.write_text("<?php echo 1;")
                digest = baseline["capture_digest"](root)
                verify = baseline["verify_lint_source"]
                verify(root, "a" * 40, digest)
                entry.write_text("<?php echo 2;")
                with self.assertRaisesRegex(ValueError, "staged lint source differs"):
                    verify(root, "a" * 40, digest)
                entry.unlink()
                with self.assertRaisesRegex(ValueError, "staged lint source differs"):
                    verify(root, "a" * 40, digest)

        def test_provision_write_clears_only_after_settlement(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                pending = state / "provision-write-pending.json"

                def execute(db, statement):
                    self.assertTrue(pending.is_file())

                baseline.update(STATE=state, operation_identity=lambda: {}, sql=execute)
                baseline["provision_write"]("portaldb", "synthetic successful mutation")
                self.assertFalse(pending.exists())
                baseline["sql"] = Mock(side_effect=ValueError("synthetic connection interrupted"))
                with self.assertRaisesRegex(ValueError, "connection interrupted"):
                    baseline["provision_write"]("forumdb", "synthetic interrupted mutation")
                self.assertTrue(pending.is_file())
                with self.assertRaises(FileExistsError):
                    baseline["provision_write"]("forumdb", "second synthetic mutation")
                baseline["sql"].assert_called_once()

        def test_interrupted_provision_refuses_another_mutation(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                (state / "credentials").mkdir()
                (state / "provision-plan.json").touch()
                (state / "provision-write-pending.json").touch()
                ready = state / "runtime/ready"
                ready.parent.mkdir()
                ready.touch()
                sql = Mock()
                baseline.update(STATE=state, verify_activation_receipt=Mock(), verify_targets=Mock(),
                                verify_networks=Mock(), verify_release_files=Mock(), peer_state=lambda: [],
                                verify_held_http=Mock(), sql=sql,
                                provision_accounts=Mock(side_effect=AssertionError("unsettled write was retried")))
                with self.assertRaisesRegex(ValueError, "provisioning mutation has not settled"):
                    baseline["provision"]()
                sql.assert_not_called()
                self.assertFalse(ready.exists())

        def test_first_host_ingress_failure_withdraws_readiness(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                ready = state / "runtime/ready"
                ready.parent.mkdir()
                calls = []
                def routes(request):
                    calls.append(request)
                    if request is baseline["guest_request"]:
                        self.assertTrue(ready.is_file())
                        raise ValueError("first host smoke failed")
                baseline.update(STATE=state, verify_targets=Mock(), verify_networks=Mock(), verify_release_files=Mock(),
                                verify_delivery=Mock(), verify_origin=Mock(), verify_held_http=Mock(), peer_state=lambda: [],
                                smoke_routes=routes)
                with self.assertRaisesRegex(ValueError, "first host smoke failed"):
                    baseline["release"]([])
                self.assertEqual(calls, [baseline["backend_guest_request"], baseline["guest_request"]])
                self.assertFalse(ready.exists())

        def test_release_remains_held_on_backend_failure(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                state = Path(directory)
                ready = state / "runtime/ready"
                ready.parent.mkdir()
                baseline.update(STATE=state, verify_targets=Mock(), verify_networks=Mock(), verify_release_files=Mock(),
                                verify_delivery=Mock(), verify_origin=Mock(), verify_held_http=Mock(),
                                smoke_routes=Mock(side_effect=ValueError("backend failed")))
                with self.assertRaisesRegex(ValueError, "backend failed"):
                    baseline["release"]([])
                self.assertFalse(ready.exists())

        def test_release_mounts_reject_wrong_source_and_stale_bind(self):
            baseline = self.baseline
            with TemporaryDirectory() as directory:
                root = Path(directory)
                model = baseline["WEB_BINDS"]["ingress"]
                mounts, identities = [], []
                for destination, (relative, writable) in model.items():
                    source = root / relative
                    source.touch()
                    info = source.stat()
                    identities.append(f"{info.st_dev}:{info.st_ino}")
                    mounts.append({"Type": "bind", "Destination": destination, "Source": str(source), "RW": writable})
                target = baseline["APACHE_SITE_TARGET"]
                observed = "\n".join(identities).encode() + b"\n"
                docker = Mock(side_effect=lambda *args: (target + "\n").encode() if args[2] == "readlink" else observed)
                baseline.update(STATE=root, docker=docker)
                verify = baseline["verify_web_mounts"]
                verify("ingress", "a" * 64, mounts)
                wrong = deepcopy(mounts)
                wrong[0]["Source"] = str(root / "different-file")
                with self.assertRaisesRegex(ValueError, "bind mounts differ"):
                    verify("ingress", "a" * 64, wrong)
                observed = b"1:2\n1:3\n"
                with self.assertRaisesRegex(ValueError, "mounted paths differ"):
                    verify("ingress", "a" * 64, mounts)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(BaselineAdmissionContract)
    assert unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful(), "baseline admission contracts failed"
    raise SystemExit(0)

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
    with patch.multiple(portal_ops, CACHE=cache, RESTORE=restore_state, READY=ready, safe_state=safe,
                        SWITCH_ENABLED=False, PREPARED_ACCOUNTS=False, RETAINED_PREPARED=False,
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
                        SWITCH_ENABLED=False, PREPARED_ACCOUNTS=False, RETAINED_PREPARED=False,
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
    raw = (ASSETS / "compose.yaml").read_text().replace("@PROJECT@", str(project)).replace(
        "${DEV_STRESSFREI_SOURCE:?launcher source projection required}", str(source))
    model = json.loads(raw.replace("/.local/portal-state/", "/.local/portal-state-php83/"))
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
