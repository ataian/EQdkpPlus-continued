"""Recording controls for the fixed B1 fixture and the E4 listener gate."""

import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path, PurePosixPath
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


def b1(runner, parser=None):
    scope = runner["package_workflow"].__globals__
    binding = {"context": "fixture-team", "endpoint": "unix:///fixture.sock", "builder": "fixture-team"}
    context = ["docker", "--context", binding["context"]]
    socket = ["docker", "--host", binding["endpoint"]]
    operations = []
    image = "sha256:" + "1" * 64

    class Engine:
        command = socket
        build_command = context
        builder = binding["builder"]
        rootless = True

        def __init__(self, value):
            assert value == binding

        def verify(self):
            pass

        def builder_env(self, path, env, *, credentials):
            assert not credentials
            scope["anonymous_client"](path)
            assert not (path / "buildx/instances").exists()
            return env | {"DOCKER_CONFIG": str(path)}

    def output(args, **kwargs):
        nonlocal run_id
        assert args[:3] == socket
        assert json.loads((Path(kwargs["env"]["DOCKER_CONFIG"]) / "config.json").read_bytes()) == {
            "auths": {"stressfrei.invalid": {}}}
        if "ps" in args:
            operations.append("ps")
            return "2" * 64
        if "inspect" in args:
            operations.append("inspect")
            return json.dumps([{"Id": "2" * 64, "Image": image, "State": {"Running": True},
                                "Config": {"User": "0:0", "Labels": {"com.docker.compose.project": run_id,
                                                                     "com.docker.compose.service": "app"}},
                                "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True,
                                               "Privileged": False, "LogConfig": {"Type": "none"}},
                                "NetworkSettings": {"Ports": {}, "Networks": {"none": {}}},
                                "Mounts": []}])
        assert "config" in args
        root = str(Path(args[args.index("-f") + 1]).parent)
        run_id = args[args.index("-p") + 1]
        model = json.loads(subprocess.check_output([parser, *args[4:]], text=True, timeout=15, env={
            "PATH": os.defpath, "HOME": str(fixture), "DOCKER_CONFIG": kwargs["env"]["DOCKER_CONFIG"],
            "DOCKER_HOST": f"unix://{fixture}/absent.sock",
        })) if parser else {"name": run_id, "services": {"app": {
            "build": {"context": root, "dockerfile": "Dockerfile", "network": "none"}, "network_mode": "none",
            "read_only": True, "user": "0:0", "pull_policy": "never", "logging": {"driver": "none"},
            "command": None, "entrypoint": None,
        }}}
        operations.append("config")
        if inject:
            model["services"]["app"].update(inject)
        return json.dumps(model)

    def run(args, **kwargs):
        if "build" in args:
            assert args[:3] == context and "--no-cache" in args
            assert json.loads((Path(kwargs["env"]["DOCKER_CONFIG"]) / "config.json").read_bytes()) == {
                "auths": {"stressfrei.invalid": {}}}
            operations.append("build")
        else:
            assert args[:3] == socket
            verb = next(item for item in ("up", "exec", "down") if item in args)
            if verb == "exec":
                assert args[-3:] == ["0:0", "app", "/synthetic/smoke.sh"]
            operations.append(verb)
        return 0

    def inspect(engine, tag, *, missing_ok=False):
        assert engine.command == socket
        if not tag.startswith("dev-package-"):
            operations.append("base")
            return runner["PACKAGE_BASE_ID"]
        operations.append("absent" if missing_ok else "image")
        return None if missing_ok else image

    def materialize(path, *args):
        files = runner["trusted_package_files"]() if "trusted_package_files" in runner else {
            "compose.yaml": ('{"services":{"app":{"build":"."}}}', 0o644),
            "Dockerfile": ("FROM scratch\n", 0o644), "smoke.sh": ("#!/bin/sh\n", 0o755),
        }
        for name, (payload, mode) in files.items():
            target = path / name
            target.write_text(payload)
            target.chmod(mode)
        if tamper:
            (path / ".dockerignore").write_text("*\n")

    with TemporaryDirectory(prefix="b1-") as directory:
        fixture = Path(directory).resolve()
        checkout = fixture / "package"
        checkout.mkdir()
        install = fixture / "dev"
        install.mkdir()
        spec = {"checkout": "app", "revision": "a" * 40, "compose": "compose.yaml",
                "smoke_argv": ["smoke.sh"], "timeout_seconds": 60}
        config = {"engine": binding, "package_test": spec, "services": [], "commands": {},
                  "cache_dir": str(fixture / ".local/dev-cache")}
        checkouts = {"app": (checkout, PurePosixPath("/workspace"))}
        replacements = dict(Engine=Engine, output=output, run_process=run, inspect_image=inspect,
                            materialize=materialize, package_settings=lambda *args: ([], {}))
        which = lambda name, **_: "/bin/sh" if name == "/bin/sh" else None
        with patch.dict(scope, replacements), patch.object(scope["shutil"], "which", side_effect=which):
            tamper = False
            run_id = None
            inject = {}
            if "trusted_package_files" in runner:
                status = runner["package_workflow"](config, checkouts, "test-package-preflight", install)
                assert status == 0 and operations == ["config", "base"]
                operations.clear()
                status = runner["package_workflow"](config, checkouts, "test-package", install)
            else:
                status = runner["package_workflow"](config, checkouts, "test-package")
            assert status == 0
            assert operations == ["config", "base", "absent", "build", "image", "up", "ps", "inspect", "exec", "down"]
            for key, value in (("command", ["sh"]), ("entrypoint", []), ("volumes", ["/private:/data"])):
                operations.clear()
                inject = {key: value}
                diagnostics = StringIO()
                with redirect_stderr(diagnostics):
                    try:
                        runner["package_workflow"](config, checkouts, "test-package-preflight", install)
                    except runner["Invalid"] as error:
                        assert str(error) == "resolved Compose differs from the fixed synthetic package"
                    else:
                        raise AssertionError(f"unsafe normalized Compose field admitted: {key}")
                assert diagnostics.getvalue().strip() == "dev.sh: package preflight stage: compose-config"
                assert operations == ["config"]
            operations.clear()
            inject = {}
            tamper = True
            try:
                runner["package_workflow"](config, checkouts, "test-package", install)
            except runner["Invalid"] as error:
                assert "fixed synthetic package" in str(error)
            else:
                raise AssertionError("an additional build-context file was admitted")
            assert not operations


def operator(helper):
    with TemporaryDirectory(prefix="v5-listener-") as directory:
        root = Path(directory)
        state = root / "rootlesskit"
        state.mkdir(mode=0o700)
        parent, daemon = root / "parent", root / "daemon"
        parent.mkdir()
        (parent / "ns").mkdir()
        (daemon / "ns").mkdir(parents=True)
        (parent / "ns/net").symlink_to("/proc/self/ns/net")
        (daemon / "ns/net").touch()
        engine = SimpleNamespace(verify=lambda: None, rootless=True, socket=root / "docker.sock", command=["docker"])
        runner = {"socket_peer": lambda endpoint, _: parent if endpoint.name == "api.sock" else daemon,
                  "process_ancestors": lambda _: {parent.name}}
        probe = helper["listener"]
        scope = probe.__globals__
        def capture(*extra):
            args = ["rootlesskit", "--port-driver=none", "--net", "slirp4netns", "--pidns", *extra,
                    "--", "/synthetic/dockerd", "--publish=child-argument"]
            (parent / "cmdline").write_bytes(("\0".join(args) + "\0").encode())
            output = StringIO()
            with redirect_stdout(output):
                probe(engine, runner)
            return output.getvalue()

        with patch.dict(scope, run=lambda argv, *_: b"28.3.3 fixture" if "version" in argv else b""):
            result = capture()
            assert "port driver none" in result and "namespace True" in result and "listening False" in result
            for flags, kind in ((["-p", "sensitive-fixture"], "-p"),
                                (["--publish=sensitive-fixture"], "--publish"),
                                (["--detach-netns"], "--detach-netns")):
                try:
                    capture(*flags)
                except ValueError as error:
                    assert str(error) == f"unexpected RootlessKit option: {kind}"
                else:
                    raise AssertionError(f"forbidden {kind} option passed")

    evidence = helper["package_preflight"]
    result = subprocess.CompletedProcess([], 2, b"", b"dev.sh: package preflight stage: compose-config\n"
                                                     b"sensitive-fixture\n")
    output = StringIO()
    with patch.object(subprocess, "run", return_value=result), redirect_stdout(output):
        try:
            evidence(["/synthetic/dev.sh", "test-package-preflight"])
        except ValueError as error:
            assert str(error) == "B1 fixed package preflight exited 2 at compose-config"
        else:
            raise AssertionError("B1 rejected preflight passed")
    assert "sensitive-fixture" not in output.getvalue()


def listener(helper):
    requested = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18083"}]}

    def item(name, bindings, ports):
        return {"Id": name, "State": {"Running": True, "Health": {"Status": "healthy"}},
                "Image": "sha256:" + "1" * 64, "Mounts": [],
                "HostConfig": {"ReadonlyRootfs": True, "Privileged": False, "PortBindings": bindings,
                               "Dns": ["127.0.0.1"], "LogConfig": {"Type": "none"},
                               "SecurityOpt": ["no-new-privileges:true"]},
                "NetworkSettings": {"Ports": ports, "Networks": {"fixture": {}}}}

    bound = object.__new__(helper["Bound"])
    services = {name: {"volumes": [], "secrets": [], "image": "retained"} for name in ("portal", "db")}
    bound.inspect_model = lambda: {"services": services, "networks": {"runtime": {"name": "fixture"}}}
    bound.resources = lambda: {"portal": item("portal", requested, {"80/tcp": None}),
                               "db": item("db", {}, {"3306/tcp": None})}
    bound.docker = lambda kind, *_: json.dumps([{
        "Internal": True, "Driver": "bridge", "Containers": {"portal": {}, "db": {}},
        "Labels": {"com.docker.compose.project": helper["MODEL"]},
    } if kind == "network" else {"Id": "sha256:" + "1" * 64}])
    scope = bound.readback.__globals__

    def reject_http():
        raise AssertionError("absent mapping reached HTTP")

    with patch.dict(scope, boundary=reject_http):
        try:
            bound.readback()
        except helper["Rejected"] as error:
            assert str(error) == "Portal loopback publication requested; effective TCP mapping absent", str(error)
        else:
            raise AssertionError("requested binding without effective mapping passed")

    verify = helper["verify_live_ports"]
    for name, request, effective in (
        ("portal", requested, {"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "18083"}]}),
        ("portal", {}, requested),
        ("db", requested, {}),
    ):
        try:
            verify(name, {"HostConfig": {"PortBindings": request}, "NetworkSettings": {"Ports": effective}})
        except helper["Rejected"]:
            pass
        else:
            raise AssertionError("unexpected requested/effective publication passed")
    verify("portal", {"HostConfig": {"PortBindings": requested}, "NetworkSettings": {"Ports": requested}})
    verify("db", {"HostConfig": {"PortBindings": {}}, "NetworkSettings": {"Ports": {"3306/tcp": None}}})
    bound.resources = lambda: {"portal": item("portal", requested, requested),
                               "db": item("db", {}, {"3306/tcp": None})}
    with patch.object(scope["http"].client.HTTPConnection, "request", side_effect=ConnectionRefusedError), \
            patch.object(scope["time"], "monotonic", side_effect=[0, 21]):
        try:
            bound.readback()
        except helper["Rejected"] as error:
            assert str(error) == "loopback listener readiness timed out"
        else:
            raise AssertionError("effective mapping without a reachable listener passed")


if __name__ == "__main__":
    mode, operand, *options = sys.argv[1:]
    if mode == "b1":
        b1(runpy.run_path(operand), *options)
    elif mode == "operator":
        operator(runpy.run_path(operand))
    elif mode == "listener":
        sys.path.insert(0, str(Path(operand).parent))
        listener(runpy.run_path(operand))
    else:
        raise ValueError("unrecognized recording control")
    print(f"PASS: {mode} recording contract")
