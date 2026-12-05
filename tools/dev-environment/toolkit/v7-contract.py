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
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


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


def model(assets):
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


def runner_tools(normalized, runner):
    resolve = runner["validate_compose"]
    model = json.loads(normalized.read_text())
    tools = model["services"]["tools"]
    env = {"DEV_TOOLS_IMAGE": tools["image"], "DEV_TOOLS_USER": tools["user"]}
    scoped = model["services"]["portal-tools"]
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


if __name__ == "__main__":
    assets = Path(sys.argv[1]).resolve()
    model(assets)
    operator(assets)
    if len(sys.argv) > 2:
        runner_tools(Path(sys.argv[3]), runpy.run_path(sys.argv[2]))
    if len(sys.argv) > 4:
        page_import(assets, Path(sys.argv[4]))
    print("PASS: portless tools and opt-in Portal contract")
