"""Offline v4 regression controls. No engine command is executed."""

import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def binding_negatives(seam):
    with TemporaryDirectory(prefix="v4-bind-") as directory:
        fixture = seam["Fixture"](Path(directory).resolve())
        fixture.install_package()
        binding = fixture.config["engine"].copy()
        fixture.env["STUB_BUILDER_ENDPOINT"] = fixture.endpoint
        home = Path(fixture.env["HOME"]) / ".docker"
        instance = home / "buildx/instances/wrong"
        instance.parent.mkdir(parents=True)
        record = {"Name": "wrong", "Driver": "docker", "Nodes": [{"Name": "wrong", "Endpoint": fixture.endpoint}]}
        instance.write_text(json.dumps(record))
        for keys, diagnostic in (
            ({"context": "default", "builder": "default"}, "non-default named Context"),
            ({"builder": "wrong"}, "builder must match the bound Context"),
        ):
            fixture.config["engine"] = binding | keys
            fixture.configure()
            fixture.clear_calls()
            result = fixture.invoke("update", STUB_BUILDER_NAME=fixture.config["engine"]["builder"])
            require(result.returncode == 2 and diagnostic in result.stdout, "B2 did not reject at launcher startup")
            require(not fixture.calls(), "B2 attempted a client command")
            require(json.loads(instance.read_text()) == record, "B2 modified the builder store")


def package_route(runner, seam):
    with TemporaryDirectory(prefix="v4-package-") as directory:
        fixture = seam["Fixture"](Path(directory).resolve())
        binding = fixture.config["engine"]
        home = Path(fixture.env["HOME"]) / ".docker"
        home.mkdir()
        (home / "config.json").write_text(json.dumps({"auths": {"synthetic.invalid": {"auth": "fixture"}}}))
        checks = runner["package_workflow"].__globals__
        operations = []
        context_cmd = ["docker", "--context", binding["context"]]
        socket_cmd = ["docker", "--host", binding["endpoint"]]
        private = []

        def output(argv, **kwargs):
            if argv[:3] == ["docker", "context", "inspect"]:
                return binding["endpoint"]
            if "info" in argv and "--format" in argv:
                if argv[:3] == context_cmd:
                    operations.append("private-identity")
                return json.dumps({"ID": binding["daemon_id"], "SecurityOptions": ["name=rootless"]})
            if "buildx" in argv:
                operations.append("builder")
                private.append(Path(kwargs["env"]["DOCKER_CONFIG"]))
                return ("Name: fixture-team\nDriver: docker\nNodes:\n"
                        "Name: fixture-team\nEndpoint: fixture-team\nStatus: running\n")
            require(argv[:3] == socket_cmd and "config" in argv, "package config left the pinned socket")
            root = Path(argv[argv.index("-f") + 1]).parent
            operations.append("config")
            return json.dumps({"services": {"app": {"build": {"context": str(root)}}}})

        def materialize(root, *args):
            (root / "compose.yaml").write_text('{"services":{"app":{"build":"."}}}')
            (root / "Dockerfile").write_text("FROM scratch\n")
            (root / "smoke.sh").write_text("#!/bin/sh\nexit 0\n")
            (root / "smoke.sh").chmod(0o755)

        def process(argv, **kwargs):
            if "build" in argv:
                require(argv[:3] == context_cmd and "--no-cache" in argv, "B1 build did not use cold Context route")
                client = Path(kwargs["env"]["DOCKER_CONFIG"])
                require(private == [client], "package build changed its verified client")
                require(json.loads((client / "config.json").read_bytes()) == {"auths": {"stressfrei.invalid": {}}}, "package client received registry credentials")
                require(not any((client / "buildx/instances").glob("*")), "package builder created an instance")
                operations.append("build")
            elif "up" in argv or "down" in argv:
                require(argv[:3] == socket_cmd, "package runtime/cleanup left the pinned socket")
                operations.append("up" if "up" in argv else "down")
            else:
                require(argv[0] == "nsenter", "package client did not use the namespace")
                operations.append("smoke")
            return 0

        def image(engine, tag, *, missing_ok=False):
            require(engine.command == socket_cmd and tag.startswith("dev-package-") and tag.endswith("-app"),
                    "package image readback escaped the run identity")
            operations.append("image")
            return None if missing_ok else "sha256:" + "1" * 64

        spec = {"revision": "fixture", "compose": "compose.yaml", "smoke_argv": ["smoke.sh"], "timeout_seconds": 2}
        replacements = dict(output=output, package_settings=lambda *args: ([], {}),
                            private_namespace=lambda *args: (["nsenter"], []),
                            materialize=materialize, run_process=process, inspect_image=image)
        with patch.dict(os.environ, fixture.env, clear=True), patch.dict(checks, replacements), \
                patch.object(checks["shutil"], "which", return_value="/fixture"), \
                patch.object(checks["subprocess"], "run", return_value=SimpleNamespace(returncode=0)):
            status = runner["package_workflow"]({"engine": binding, "package_test": spec}, {}, "test-package")
        require(status == 0 and operations == ["config", "builder", "image",
                                              "build", "image", "up", "smoke", "down"],
                f"B1 package build/readback/cleanup order: {operations}")


def teardown(operator, *, remainder=False):
    with TemporaryDirectory(prefix="v4-clean-") as directory:
        root = Path(directory)
        private, cache = root / "state", root / "cache"
        db = private / "db"
        db.mkdir(parents=True)
        db.chmod(0)
        cache.mkdir()
        (cache / "mode").write_text("synthetic\n")
        scope = operator["teardown"].__globals__

        class Bound:
            def resources(self):
                return {}

            def dc(self, *args):
                require(args[0] in {"run", "down"}, "unexpected Compose cleanup call")

            def docker(self, *args):
                if args[0] == "run":
                    require("--network" in args and args[args.index("--network") + 1] == "none"
                            and "chown 0:0" in args[-3], "cleanup left the mapped directory owner in place")
                    db.chmod(0o700)
                return b""

        with patch.dict(scope, PRIVATE=private, CACHE=cache, READY=private / "ready"), \
                patch.object(scope["socket"].socket, "connect_ex", return_value=111), \
                patch.object(scope["http"].client.HTTPConnection, "connect", side_effect=ConnectionRefusedError):
            try:
                if remainder:
                    for path in (private, db, cache):
                        path.chmod(0o700)
                    identities = [f"{path.stat().st_dev}:{path.stat().st_ino}" for path in (private, db, cache)]
                    db.chmod(0)
                    try:
                        operator["teardown_synthetic_remainder"](Bound(), identities)
                    except operator["Rejected"] as error:
                        require("identity or mode changed" in str(error), "incorrect remainder drift diagnostic")
                    else:
                        raise AssertionError("remainder mode drift was accepted")
                    db.chmod(0o700)
                    operator["teardown_synthetic_remainder"](Bound(), identities)
                else:
                    operator["teardown"](Bound())
            finally:
                if db.exists():
                    db.chmod(0o700)
        require(not private.exists() and not cache.exists(), "scoped state removal remained incomplete")


def socket_mount(compose_path):
    model = json.loads(compose_path.read_bytes())
    db = model["services"]["db"]
    require(db["read_only"] is True and db["logging"]["driver"] == "none", "database boundary drift")
    require("/run" not in db["tmpfs"] and any(path.split(":")[0] == "/run/mysqld" for path in db["tmpfs"]),
            "whole /run tmpfs hides the image's MariaDB socket directory")


if __name__ == "__main__":
    mode, recording, runner, operator, compose = sys.argv[1:]
    if mode in {"b1", "b2"}:
        seam = runpy.run_path(recording)
        if mode == "b1":
            package_route(runpy.run_path(runner), seam)
        else:
            binding_negatives(seam)
    elif mode == "db":
        socket_mount(Path(compose))
    elif mode == "teardown":
        sys.path.insert(0, str(Path(operator).parent))
        helper = runpy.run_path(operator)
        teardown(helper)
        teardown(helper, remainder=True)
    else:
        raise ValueError("unrecognized contract")
    print(f"PASS: {mode} recording contract")
