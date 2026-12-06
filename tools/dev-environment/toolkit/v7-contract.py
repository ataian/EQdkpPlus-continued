"""Recording checks for the portless launch and synthetic Portal model."""

from contextlib import redirect_stdout
from copy import deepcopy
import gzip
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree


def page_import(assets, checkout):
    helper = assets / "helpers/stressfrei"
    restore = runpy.run_path(str(helper / "restore.py"))
    fixture = runpy.run_path(str(helper / "synthetic.py"))
    compressed = gzip.compress(fixture["make"]("page", checkout).encode(), mtime=0)
    verified = restore["archive"](BytesIO(compressed), hashlib.sha256(compressed).hexdigest())
    sql = BytesIO()
    counts = restore["scan"](verified, sql.write)
    assert counts["eqdkp10_articles"] == counts["eqdkp10_article_categories"] == 1
    assert counts["eqdkp10_cronjobs"] > 0
    assert counts["eqdkp10_member_profilefields"] == 1, "dummy class profile field was not materialized"
    article, = [statement for statement in restore["statements"](verified)
                if statement.startswith(b"INSERT INTO `eqdkp10_articles` (")]
    assert article.endswith(b",'a:0:{}','a:0:{}','a:0:{}');"), "article lists were not serialized"
    style, = [statement for statement in restore["statements"](verified)
              if statement.startswith(b"INSERT INTO `eqdkp10_styles` (") and b" VALUES (1," in statement]
    assert b"'eqdkp_bfa'" in style and (checkout / "templates/eqdkp_bfa/index.tpl").is_file(), (
        "default style does not select the shipped layout"
    )
    assert counts["eqdkp10_styles"] == 1
    assert fixture["PAGE_MARKER"].encode() in sql.getvalue()
    assert b"UNIQUE (`calendar_events_id`, `member_id`)" in sql.getvalue()
    raid_members, = [statement for statement in restore["statements"](verified)
                     if statement.startswith(b"CREATE TABLE `eqdkp10_groups_raid_members`")]
    assert b"`member_id`" in raid_members and b"`user_id`" not in raid_members
    compressed = gzip.compress(fixture["make"]("raid", checkout, ("test-one", "test-two")).encode(), mtime=0)
    sql = BytesIO()
    counts = restore["scan"](compressed, sql.write)
    assert counts["eqdkp10_users"] == 2, "synthetic login accounts are missing"
    assert counts["eqdkp10_members"] == 3 and counts["eqdkp10_raidlogimport_zone"] == 1
    assert counts["eqdkp10_raids"] == counts["eqdkp10_raid_attendees"] == counts["eqdkp10_raidlogimport_cache"] == 0
    assert b'class=&quot;system-article&quot; title=&quot;calendar&quot;' in sql.getvalue()
    assert hashlib.md5(b"category6", usedforsecurity=False).hexdigest().encode() in sql.getvalue()
    assert b"('special_members','a:0:{}')" in sql.getvalue(), "missing supported special-character list"
    log = ElementTree.fromstring(fixture["raid_log"](1700000000))
    assert tuple(p.text for p in log.findall("raiddata/members/member/name")) == fixture["MEMBERS"][:2]


def model(assets):
    apache = (assets / "helpers/apache.conf").read_text()
    assert all(value not in apache for value in (
        "REQUEST_METHOD", "QUERY_STRING", "unset Cookie", "form-action", "default-src", "DirectoryIndex disabled",
    )), "Apache still overrides ordinary browser behavior"
    assert ".phase1-ready !-f" in apache and "Require all denied" in apache
    assert "repository" not in apache.partition("<DirectoryMatch")[2].partition("</DirectoryMatch>")[0], (
        "Apache replaces the Portal's extension staging denial"
    )
    repository = apache.partition('<Directory /var/www/html/data/@DATA_FOLDER@/repository>')[2]
    assert repository.partition("</Directory>")[0].strip() == "AllowOverride AuthConfig", (
        "extension staging must use the Portal-generated authorization file"
    )
    compose = json.loads((assets / "compose.yaml").read_text())
    services = compose["services"]
    assert not services["tools"].get("secrets"), "ordinary tools require absent Portal credentials"
    assert set(services) == {"tools", "portal-tools", "db", "portal"}
    assert services["portal-tools"]["networks"] == ["db"]
    assert set(services["portal-tools"]["secrets"]) == {"portal_app", "portal_import"}
    assert not services["portal-tools"].get("ports") and not services["portal-tools"].get("depends_on")
    assert set(compose["networks"]) == {"default", "api", "db"}
    assert compose["networks"]["default"]["driver"] == "bridge"
    assert not compose["networks"]["default"].get("internal")
    for service, network in (("tools", "api"), ("db", "db")):
        assert compose["networks"][network]["internal"] is True
        assert services[service]["networks"] == [network]
        assert not services[service].get("ports")
    assert set(services["portal"]["networks"]) == {"default", "api", "db"}
    assert services["portal"]["ports"] == [
        {"host_ip": "127.0.0.1", "published": "18083", "target": 80, "protocol": "tcp", "mode": "ingress"}
    ]
    for service in ("tools", "portal-tools", "portal"):
        workspace, = [mount for mount in services[service]["volumes"] if mount["target"] == "/workspace"]
        assert workspace["source"] == "${DEV_STRESSFREI_SOURCE:?launcher source projection required}", service
        assert workspace["read_only"] and not workspace["bind"]["create_host_path"], service
    for service in ("portal", "db"):
        guard, = [mount for mount in services[service]["volumes"]
                  if mount["target"] == "/opt/stressfrei-synthetic"]
        assert guard["source"].endswith("/portal-state/synthetic-runtime")
        assert guard["read_only"] is True and guard["bind"]["create_host_path"] is False
    settings = json.loads((assets / "dev.json").read_text())
    assert settings["services"] == ["portal"] and not settings.get("test_services")
    wrapper = assets / "helpers/smoke.py"
    with patch.object(os, "execv") as launch:
        runpy.run_path(str(wrapper))
        launch.assert_called_once_with("/bin/sh", ["/bin/sh", str(wrapper.with_name("controls.sh"))])


def operator(assets):
    helper = assets / "helpers/stressfrei"
    sys.path.insert(0, str(helper))
    ops = runpy.run_path(str(helper / "portal_ops.py"))
    settings = ops["settings"]()
    assert settings.get("cookie_path") == "/", "Portal only issues session cookies when cookie_path is populated"
    assert settings.get("notifications_last_cleanup") == settings["session_last_cleanup"] == "2147483647", (
        "synthetic article rendering would run notification cleanup"
    )
    compose = json.loads((assets / "compose.yaml").read_text())
    for key, network in compose["networks"].items():
        network["name"] = f'{ops["MODEL"]}_{key}'
    verify = ops["verify_resolved_networks"]
    verify(compose)
    for name in ("tools", "portal-tools", "db", "portal"):
        changed = deepcopy(compose)
        if name == "portal":
            changed["services"][name]["ports"][0]["host_ip"] = "0.0.0.0"
        else:
            changed["services"][name]["networks"].append("default")
        try:
            verify(changed)
        except ops["Rejected"]:
            pass
        else:
            raise AssertionError(f"unsafe {name} service was admitted")
    port = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18083"}]}
    verify_port = ops["verify_live_ports"]
    for effective, allowed in ((port, True), ({"80/tcp": None}, False)):
        evidence = StringIO()
        with redirect_stdout(evidence):
            try:
                verify_port("portal", {"HostConfig": {"PortBindings": port}, "NetworkSettings": {"Ports": effective}})
            except ops["Rejected"]:
                assert not allowed
            else:
                assert allowed
        assert f"HostConfig.PortBindings={json.dumps(port, sort_keys=True)}" in evidence.getvalue()
        assert f"NetworkSettings.Ports={json.dumps(effective, sort_keys=True)}" in evidence.getvalue()
    verify_listener = ops["verify_host_listener"]
    local = b"LISTEN 0 128 127.0.0.1:18083 0.0.0.0:*\n"
    wildcard = b"LISTEN 0 128 [::]:18083 [::]:*\n"
    for output, allowed in ((local, True), (local + wildcard, False), (b"", False)):
        with patch.dict(verify_listener.__globals__, run=lambda *args, **kwargs: output):
            try:
                verify_listener()
            except ops["Rejected"]:
                assert not allowed
            else:
                assert allowed
    cleanup_listener(ops, local, wildcard)
    cleanup_canary(ops)
    with TemporaryDirectory(prefix="stressfrei-empty-db-") as directory:
        db = Path(directory) / "db"
        db.mkdir(mode=0o700)
        with patch.object(subprocess, "run") as docker:
            empty_bind = type("Bound", (), {"docker": lambda *args: docker(*args)})()
            ops["clear_mapped_data"](empty_bind, db, "/var/lib/mysql", "absent.invalid/mariadb")
            docker.assert_not_called()
    try:
        ops["prepare"]("real")
    except ops["Rejected"] as error:
        assert str(error) == "v7 only permits a synthetic fixture"
    else:
        raise AssertionError("real preparation passed")
    restore = runpy.run_path(str(helper / "restore.py"))
    with TemporaryDirectory(prefix="v7-restore-guard-") as directory:
        state = Path(directory)
        (state / "mode").write_text("real\n")
        with patch.dict(restore["main"].__globals__, STATE=state):
            try:
                restore["main"]("import")
            except restore["Rejected"] as error:
                assert str(error) == "v7 only permits a synthetic fixture"
            else:
                raise AssertionError("real import passed")
    request = ops["verify_article"]
    good = f'<article class="article_content">{ops["PAGE_MARKER"]}</article>'.encode()
    for body, allowed in ((good, True), (b"<main>unrelated page</main>", False)):
        with patch("http.client.HTTPConnection") as connect:
            session = connect.return_value
            response = session.getresponse.return_value
            response.status = 200
            response.getheader.side_effect = lambda name, *_: "text/html" if name == "Content-Type" else None
            response.read1.side_effect = [body, b""]
            try:
                request("127.0.0.1", 18083, "1", ops["PAGE_MARKER"])
            except ValueError:
                assert not allowed
            else:
                assert allowed
            connect.assert_called_once_with("127.0.0.1", 18083, timeout=5)
            assert session.request.call_args.args == ("GET", "/index.php?a=1")
            session.close.assert_called_once()


def cleanup_listener(ops, local, wildcard):
    absent = ops["require_no_listener"]
    for output in (b"", local, wildcard, b"LISTEN 0 128 192.0.2.1:18083 0.0.0.0:*\n"):
        with patch.dict(absent.__globals__, run=lambda *args, **kwargs: output):
            try:
                absent()
            except ops["Rejected"]:
                assert output
            else:
                assert not output, "a host listener was missed"
    with patch.dict(absent.__globals__, run=lambda *args, **kwargs: denied(ops["Rejected"])):
        try:
            absent()
        except ops["Rejected"]:
            pass
        else:
            raise AssertionError("failed listener inventory was treated as absence")


def cleanup_canary(ops):
    for leftover in (None, "ps", "network"):
        class Bound:
            def resources(self):
                return {}

            def docker(self, *args):
                return b"owned-id\n" if args[0] == leftover and args[-1].startswith(
                    "label=org.stressfrei.phase1.canary-owner=") else b""

        try:
            ops["require_no_owned_resources"](Bound())
        except ops["Rejected"]:
            assert leftover
        else:
            assert not leftover, "a separately owned canary was missed"

    teardown = ops["teardown"]
    for leftover in (None, "ps", "network"):
        with TemporaryDirectory(prefix="stressfrei-teardown-recording-") as directory:
            private = Path(directory) / "portal-state"
            cache = Path(directory) / "portal-cache"
            private.mkdir()
            cache.mkdir()
            bound = Bound()
            steps = []
            bound.dc = lambda *args: steps.append(args[0])
            with patch.dict(teardown.__globals__, PRIVATE=private, CACHE=cache, READY=private / "ready",
                            require_no_listener=lambda: None, verify_private_mounts=lambda: None,
                            clear_mapped_data=lambda *args: None), redirect_stdout(StringIO()):
                try:
                    teardown(bound)
                except ops["Rejected"]:
                    assert leftover and private.is_dir() and cache.is_dir()
                else:
                    assert not leftover and not private.exists() and not cache.exists()
            assert steps == ["down"]


def runner_tools(normalized, runner):
    resolve = runner["validate_compose"]
    model = json.loads(normalized.read_text())
    tools = model["services"]["tools"]
    env = {"DEV_TOOLS_IMAGE": tools["image"], "DEV_TOOLS_USER": tools["user"]}
    scoped = model["services"]["portal-tools"]
    start_guard = runner.get("verify_stressfrei_start")
    assert start_guard, "launcher start lacks a committed source/state guard"
    with TemporaryDirectory(prefix="stressfrei-start-recording-") as directory:
        project = Path(directory).resolve()
        state = project / ".local/portal-state"
        state.mkdir(mode=0o700, parents=True)
        (state / "web").mkdir()
        candidate = "a" * 40
        different = "b" * 40
        marker, ready = state / "synthetic-runtime", state / "web/.phase1-ready"
        (state / "owner").write_text(candidate + "\nrecording-model\n")
        start_model = deepcopy(model)
        start_model["services"]["portal"]["labels"] = {"org.stressfrei.candidate": candidate}
        for revision, owned, readiness, allowed in (
            (different, candidate, candidate, False), (candidate, different, None, False),
            (candidate, candidate, different, False), (candidate, candidate, None, True),
            (candidate, candidate, candidate, True),
        ):
            marker.write_text(owned + "\n")
            ready.unlink(missing_ok=True)
            if readiness:
                ready.write_text(readiness)
            try:
                start_guard(project, "recording-model", project / revision, start_model)
            except runner["Invalid"]:
                assert not allowed
            else:
                assert allowed, "mixed source and state admitted to start"
    mounts = {Path(item["target"]): (Path(item["source"]), item.get("read_only", False))
              for item in tools["volumes"]}

    def check(value, diagnostic=None):
        with patch.dict(resolve.__globals__, output=lambda *args, **kwargs: json.dumps(value)):
            try:
                resolve(["fixture"], env, mounts, ["portal"])
            except runner["Invalid"] as error:
                assert diagnostic and diagnostic in str(error), str(error)
            else:
                assert diagnostic is None, f"guard did not fail: {diagnostic}"

    check(model)
    drift = deepcopy(model)
    drift["services"]["tools"]["secrets"] = scoped["secrets"]
    check(drift, "ordinary tools must be credential-free")
    drift = deepcopy(model)
    drift["services"]["portal-tools"]["networks"] = ["default"]
    check(drift, "owned internal DB bridge")
    drift = deepcopy(model)
    drift["secrets"]["portal_app"]["file"] = "/outside/app.cnf"
    check(drift, "secret path differs")
    for override in ({"environment": "WRONG_CREDENTIAL"}, {"external": True}):
        drift = deepcopy(model)
        drift["secrets"]["portal_app"].update(override)
        check(drift, "secret path differs")
    for override in (
        {"source": "portal_root"},
        {"target": "/run/secrets/portal_root"},
        {"target": "portal_app"},
        {"uid": "1"},
        {"gid": "1"},
        {"mode": 0o400},
    ):
        drift = deepcopy(model)
        drift["services"]["portal-tools"]["secrets"][0].update(override)
        check(drift, "exact synthetic secret mounts")
    drift = deepcopy(model)
    drift["services"]["portal"]["depends_on"]["portal-tools"] = {"condition": "service_started"}
    check(drift, "invalid development service dependency: portal-tools")


def guide_journey(assets):
    guide = (assets / "AGENTS.md").read_text().split("## Optional synthetic Portal", 1)[1]
    journey = guide.split("```sh\n", 1)[1].split("```", 1)[0].replace(
        "launcher=@PROJECT@/dev/dev.sh", "launcher=record_start")
    recorder = """
python3() {
    printf '%s\\n' "$4"
    case "$4" in
        before-start) return "$BEFORE";;
        isolation) printf '%s\\n' 'requested and effective bindings'; return "$ISOLATION";;
        synthetic-start-readback) printf '%s\\n' 'Portal bindings unavailable'; return 6;;
        stop) return "$STOP";;
    esac
}
record_start() { printf '%s\\n' start; return "$START"; }
"""
    setup = ["prepare", "before-start"]
    isolated = ["start", "isolation", "requested and effective bindings"]
    for before, start, isolation, stop, status, trace in (
        (0, 0, 0, 0, 0, isolated + ["arm", "fixture", "restore", "verify-restore", "activate", "smoke"]),
        (0, 0, 5, 0, 5, isolated + ["stop", "teardown"]),
        (0, 3, 0, 7, 3, ["start", "synthetic-start-readback", "Portal bindings unavailable", "stop", "teardown"]),
        (4, 0, 0, 0, 4, ["stop", "teardown"]),
    ):
        result = subprocess.run(["/bin/sh"], input=recorder + journey, text=True, capture_output=True,
                                env=os.environ | {"BEFORE": str(before), "START": str(start), "ISOLATION": str(isolation),
                                                  "STOP": str(stop)})
        assert result.returncode == status and result.stdout.splitlines() == setup + trace, (
            f"guide start {start}, isolation {isolation}: exit {result.returncode}, trace {result.stdout.splitlines()}"
        )
    print("PASS: guide gates and same-run failure cleanup")


def source_cleanup(assets, runner, project, checkout, revision):
    helper = assets / "helpers/stressfrei"
    sys.path.insert(0, str(helper))
    try:
        ops = runpy.run_path(str(helper / "portal_ops.py"))
    finally:
        sys.path.pop(0)
    install, private, cache = (project / name for name in ("dev", "synthetic-state", "synthetic-cache"))
    install.mkdir()
    (install / "dev.json").write_text(json.dumps({
        "checkouts": {"portal": {"host_path": str(checkout), "mount": "/workspace"}}, "engine": {},
    }))
    private.mkdir(mode=0o700)
    cache.mkdir(mode=0o700)
    (private / "owner").write_text(revision + "\n" + ops["MODEL"] + "\n")
    (private / "synthetic-runtime").write_text(revision + "\n")
    (cache / "mode").write_text("synthetic\n")
    boundary = ops["Bound"]
    stub = runner | {"Engine": lambda config: type("BoundEngine", (), {
        "rootless": True, "command": ["recording-engine"],
    })()}
    with patch.dict(ops["main"].__globals__, PROJECT=project, CHECKOUT=checkout, INSTALL=install,
                    CANDIDATE=revision, PRIVATE=private, CACHE=cache, READY=private / "ready",
                    require_no_listener=lambda: None, verify_private_mounts=lambda: None,
                    clear_mapped_data=lambda *args: None), patch.object(runpy, "run_path", return_value=stub), \
            patch.object(boundary, "resources", return_value={}), patch.object(boundary, "docker", return_value=b""), \
            patch.object(boundary, "dc") as compose, redirect_stdout(StringIO()):
        try:
            boundary().inspect_model()
        except runner["Invalid"]:
            pass
        else:
            raise AssertionError("Portal accepted the drifted source")
        compose.assert_not_called()
        ops["main"]("stop", [])
        ops["main"]("teardown", [])
        assert [call.args[0] for call in compose.call_args_list] == ["stop", "down"]
    assert not private.exists() and not cache.exists()


def source_projection(assets, runner):
    with TemporaryDirectory(prefix="stressfrei-source-recording-") as directory:
        project = Path(directory)
        checkout = project / "src/portal"
        checkout.mkdir(parents=True)
        (project / ".local").mkdir()
        git = ["git", "-C", str(checkout)]

        def commit():
            subprocess.run(git + ["add", "."], check=True)
            subprocess.run(git + ["-c", "user.name=Sentinel", "-c", "user.email=sentinel@example.invalid",
                                  "commit", "-qm", "Synthetic source sentinel"], check=True)

        subprocess.run(git + ["init", "-q"], check=True)
        credential = Path("libraries/twitter/twitter.config.php")
        (checkout / ".gitignore").write_text(f"/{credential}\n")
        sentinel = checkout / credential
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("synthetic instance credential sentinel\n")
        committed = "<?php return 1;\n"
        (checkout / "index.php").write_text(committed)
        commit()
        select = runner["stressfrei_source"]
        first = select(project, checkout, prepare=True)
        assert not (first / credential).exists() and (first / "index.php").is_file()
        subprocess.run(git + ["add", "-f", str(credential)], check=True)
        commit()
        mask = os.umask(0o077)
        try:
            projected = select(project, checkout, prepare=True)
        finally:
            os.umask(mask)
        assert first != projected and not (projected / credential).exists()
        assert sentinel.is_file() and (projected / "index.php").is_file()
        assert projected.stat().st_mode & 0o777 == 0o755
        assert projected.parent.stat().st_mode & 0o777 == 0o700
        cached_php = projected / "index.php"
        original_inode = cached_php.stat().st_ino
        assert select(project, checkout, prepare=True) == projected
        assert cached_php.stat().st_ino == original_inode and cached_php.read_text() == committed
        cached_php.write_text("<?php return 2;\n")
        try:
            select(project, checkout, prepare=True)
        except runner["Invalid"]:
            pass
        else:
            raise AssertionError("same-length drift in cached PHP was accepted")
        source_cleanup(assets, runner, project, checkout, projected.name)
        assert cached_php.read_text() == "<?php return 2;\n"
        cached_php.write_text(committed)
        compose = json.loads((assets / "compose.yaml").read_text().replace(
            "${DEV_STRESSFREI_SOURCE:?launcher source projection required}", str(projected)
        ).replace("@PROJECT@", str(project)))
        verify = runner["validate_stressfrei_source"]
        verify(compose, checkout, projected)
        for service in ("tools", "portal-tools", "portal"):
            drift = deepcopy(compose)
            mount = next(item for item in drift["services"][service]["volumes"] if item["target"] == "/workspace")
            for field, value in (("source", str(checkout)), ("read_only", False)):
                altered = dict(mount)
                mount[field] = value
                try:
                    verify(drift, checkout, projected)
                except runner["Invalid"]:
                    mount.update(altered)
                else:
                    raise AssertionError(f"{service} accepted changed source {field}")
        (projected / credential).parent.mkdir(parents=True, exist_ok=True)
        (projected / credential).touch()
        try:
            select(project, checkout)
        except runner["Invalid"]:
            pass
        else:
            raise AssertionError("an altered projection was accepted")
    print("PASS: valid cache reused; PHP drift rejected with cleanup available; credential and bind controls passed")


def denied(error):
    raise error("inventory denied")


def source_lint(assets):
    with TemporaryDirectory(prefix="stressfrei-lint-recording-") as directory:
        root = Path(directory)
        checkout = root / "checkout"
        sentinel = checkout / "libraries/twitter/twitter.config.php"
        inherited = checkout / "libraries/icalcreator/iCalcreator.class.php"
        for path in (sentinel, inherited):
            path.parent.mkdir(parents=True)
            path.write_text("disposable lint fixture\n")
        recorder = root / "php"
        recorder.write_text('#!/bin/sh\n[ "$1" = -l ] || exit 0\nprintf "%s\\n" "$2" >> "$RECORD"\n'
                            'case "$2" in */iCalcreator.class.php) exit 1;; esac\n')
        recorder.chmod(0o700)
        record = root / "record"
        result = subprocess.run(["/bin/sh", assets / "helpers/check.sh"], cwd=checkout,
                                env=os.environ | {"PATH": f'{root}:{os.environ["PATH"]}', "RECORD": str(record)},
                                capture_output=True)
        assert result.returncode == 1 and b"./libraries/icalcreator/iCalcreator.class.php" in result.stderr
        assert record.read_text().splitlines() == ["./libraries/icalcreator/iCalcreator.class.php"], (
            "the disposable credential sentinel was selected for lint"
        )


if __name__ == "__main__":
    assets = Path(sys.argv[1]).resolve()
    if "## Optional synthetic Portal\n" not in (assets / "AGENTS.md").read_text():
        sys.exit("Historical v7 contract requires the original optional-synthetic Portal assets")
    guide_journey(assets)
    model(assets)
    operator(assets)
    source_lint(assets)
    if len(sys.argv) > 2:
        runner = runpy.run_path(sys.argv[2])
        runner_tools(Path(sys.argv[3]), runner)
        source_projection(assets, runner)
    if len(sys.argv) > 4:
        page_import(assets, Path(sys.argv[4]))
    print("PASS: portless tools and opt-in Portal contract")
