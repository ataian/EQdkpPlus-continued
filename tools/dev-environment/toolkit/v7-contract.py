"""Recording checks for the portless launch and synthetic Portal model."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


def model(assets):
    compose = json.loads((assets / "compose.yaml").read_text())
    services = compose["services"]
    assert set(services) == {"tools", "db", "portal"}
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
    compose = json.loads((assets / "compose.yaml").read_text())
    for key, network in compose["networks"].items():
        network["name"] = f'{ops["MODEL"]}_{key}'
    verify = ops["verify_resolved_networks"]
    verify(compose)
    for name in ("tools", "db", "portal"):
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


if __name__ == "__main__":
    assets = Path(sys.argv[1]).resolve()
    model(assets)
    operator(assets)
    print("PASS: v7 portless tools and opt-in Portal contract")
