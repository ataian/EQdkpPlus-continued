"""Brann-only B1/B2 and listener diagnosis on the verified installed binding."""

from http.client import HTTPException, HTTPResponse
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import socket
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from stage import digest, read_regular, require, verify_toolkit

PHP_ID = "sha256:756efec241056e1a8a55810456010a3742501629aaa889f76c98f9b0a2825ec3"
DB_ID = "sha256:aed943ea1f5904cc600bc1459fb25fe09b1a4cf76b6c1ef9a65af57a8b9f1738"
B2_DIAGNOSTIC = "Stressfrei builder must match the bound Context"


def run(argv, label, timeout=30):
    result = subprocess.run(argv, capture_output=True, timeout=timeout)
    require(result.returncode == 0, f"{label} exited {result.returncode}")
    return result.stdout


def image_snapshot(engine):
    engine.verify()
    return sorted(run(engine.command + ["image", "ls", "--all", "--digests", "--no-trunc",
                                        "--format", "{{.Repository}}:{{.Tag}} {{.Digest}} {{.ID}}"],
                      "bound image inventory").splitlines())


def image_ids(engine, php):
    engine.verify()
    ids = run(engine.command + ["image", "inspect", "--format", "{{.Id}}", php, "mariadb:10.11"],
              "retained image readback").decode().splitlines()
    require(ids == [PHP_ID, DB_ID], "retained image identities changed")


def instance_state(binding, wrong=None):
    store = Path.home() / ".docker/buildx/instances"
    names = [binding["builder"]] + ([wrong] if wrong else [])
    files = [store / name for name in names]
    require(not any(path.is_symlink() for path in files), "named Buildx instance is a symlink")
    return tuple(digest(path.read_bytes()) if path.is_file() else None for path in files)


def b2(engine, binding, toolkit, fixture):
    wrong = binding["context"] + "-b2-control"
    before = instance_state(binding, wrong)
    require(before[1] is None, "B2 mismatch alias already has an instance")
    images = image_snapshot(engine)
    builder = fixture / "docker"
    builder.mkdir(mode=0o700)
    engine.builder_env(builder, {"PATH": os.environ.get("PATH", os.defpath)}, credentials=False)
    print("B2 before: original named Buildx instance " + (f"SHA-256 {before[0]}" if before[0] else "absent"))
    dev = fixture / "dev"
    (dev / "helpers").mkdir(parents=True)
    cache = fixture / "cache"
    cache.mkdir()
    (dev / "dev.json").write_text(json.dumps({
        "engine": binding | {"builder": wrong}, "checkouts": {}, "commands": {}, "services": [], "cache_dir": str(cache),
    }))
    for source, target in (("dev.sh", "dev.sh"), ("dev-runner.py", "helpers/dev-runner.py")):
        shutil.copy2(toolkit / "scripts" / source, dev / target)
    command = [str(dev / "dev.sh"), "update"]
    result = subprocess.run(command, capture_output=True, timeout=30)
    require(result.returncode == 2 and result.stderr.decode().strip() == "dev.sh: " + B2_DIAGNOSTIC,
            f"B2 returned unexpected exit or diagnostic (exit {result.returncode})")
    require(image_snapshot(engine) == images and instance_state(binding, wrong) == before,
            "B2 image inventory or relevant Buildx state changed")
    print(shlex.join(command))
    print("B2 exit 2: " + B2_DIAGNOSTIC)
    print("B2 relevant Buildx instance state and image inventory unchanged; no image created")


def verify_clean(engine, run_id):
    engine.verify()
    for args in (["ps", "--all"], ["network", "ls"], ["volume", "ls"], ["image", "ls", "--all"]):
        require(not run(engine.command + [*args, "--quiet", "--filter",
                    f"label=com.docker.compose.project={run_id}"], "B1 scoped cleanup readback").strip(),
                f"B1 owned {args[0]} resource survives")
    require(not run(engine.command + ["image", "ls", "--quiet", "--filter", f"reference={run_id}-*"],
                    "B1 image-tag cleanup readback").strip(), "B1 run image tag survives")


def package_preflight(command):
    print(shlex.join(command), flush=True)
    result = subprocess.run(command, capture_output=True, timeout=90)
    stages = re.findall(rb"^dev.sh: package preflight stage: (fixture|archive|binding|compose-config|builder|base-image)$",
                        result.stderr, re.M)
    stage = stages[0].decode() if len(stages) == 1 else "unclassified stage"
    require(result.returncode == 0, f"B1 fixed package preflight exited {result.returncode} at {stage}")
    require(b"Package test preflight passed" in result.stdout.splitlines(), "B1 preflight success marker absent")
    print("B1 fixed package preflight exit 0")


def package_workload_stages(stderr):
    markers = re.findall(
        rb"^dev.sh: package workload stage: "
        rb"(fresh-tag|build|client-readback|image-readback|up|runtime-readback|smoke|cleanup-binding|cleanup)$",
        stderr, re.M,
    )
    return list(dict.fromkeys(marker.decode("ascii") for marker in markers))


def b1(engine, binding, toolkit, fixture, binding_file, php):
    supplied, mode = read_regular(binding_file)
    require(mode == 0o600 and json.loads(supplied) == binding, "B1 Maker input differs from verified binding")
    before = instance_state(binding)
    print("B1 before: original named Buildx instance " + (f"SHA-256 {before[0]}" if before[0] else "absent"),
          flush=True)
    runner = runpy.run_path(str(toolkit / "scripts/dev-runner.py"))
    require(runner["PACKAGE_BASE"] == php and runner["PACKAGE_BASE_ID"] == PHP_ID, "B1 base differs")
    checkout = fixture / "package"
    checkout.mkdir()
    files = runner["trusted_package_files"]()
    for name, (payload, mode) in files.items():
        path = checkout / name
        path.write_text(payload)
        path.chmod(mode)
    git = ["git", "-C", str(checkout)]
    run(git + ["init", "-q", "--template="], "B1 synthetic Git init")
    run(git + ["add", "--", *files], "B1 synthetic Git add")
    run(git + ["-c", "core.hooksPath=/dev/null", "-c", "user.name=Stressfrei fixture",
               "-c", "user.email=fixture@example.invalid", "commit", "-qm", "Synthetic package"], "B1 fixture commit")
    revision = run(git + ["rev-parse", "--verify", "HEAD"], "B1 fixture revision").decode().strip()
    render = fixture / "render"
    render.mkdir()
    install = fixture / "dev"
    settings = {
        "cache_dir": str(fixture / ".local/dev-cache"),
        "checkouts": {"app": {"host_path": str(checkout), "mount": "/workspace"}},
        "commands": {}, "services": [],
        "package_test": {"checkout": "app", "revision": revision, "compose": "compose.yaml",
                         "smoke_argv": ["smoke.sh"], "timeout_seconds": 60},
    }
    installer = toolkit / "scripts/install.py"
    render.joinpath("dev.json").write_text(json.dumps(settings))
    compose = runpy.run_path(str(installer))["starter_compose"](install, settings)
    render.joinpath("compose.yaml").write_text(compose)
    run([sys.executable, "-B", str(installer), "--project", str(fixture), "--engine", str(binding_file),
         "--rendered", str(render)], "B1 synthetic staged installer", timeout=60)
    launcher = install / "dev.sh"
    package_preflight([str(launcher), "test-package-preflight"])
    command = [str(launcher), "test-package"]
    print(shlex.join(command), flush=True)
    result = subprocess.run(command, capture_output=True, timeout=720)
    text = (result.stdout + result.stderr).decode(errors="replace")
    names = set(re.findall(r"^dev.sh: run (dev-package-[a-f0-9]{32})(?: |$)", text, re.M))
    print(f"B1 exact synthetic revision {revision}; exit {result.returncode}")
    if result.returncode:
        stages = package_workload_stages(result.stderr)
        print(f"B1 workload failure stages: {', '.join(stages) if stages else 'unclassified'}", flush=True)
    images = []
    if len(names) == 1:
        name, = names
        print(f"B1 run {name}")
        images = re.findall(rf"^dev.sh: package image {name}-app (sha256:[a-f0-9]{{64}})$", text, re.M)
        if len(images) == 1:
            print(f"B1 image recorded before teardown: {images[0]}", flush=True)
        verify_clean(engine, name)
    require(instance_state(binding) == before, "B1 changed the relevant original Buildx instance")
    require(result.returncode == 0 and len(names) == 1, "B1 launcher did not complete successfully")
    require(len(images) == 1 and "B1 synthetic package smoke passed" in text
            and "anonymous registry config verified" in text
            and "package app running with no published listener or mounts" in text,
            "B1 build image, credential-free client or smoke evidence missing")
    image_ids(engine, php)
    print(f"B1 package image {images[0]}; exact smoke and cleanup verified")
    print("B1 original named instance " + ("present" if before[0] is not None else "absent")
          + "; original state unchanged; private instance absent; anonymous registry config verified")


def rootless_info(api, parent):
    require(api.resolve() == api and stat.S_ISSOCK(api.stat().st_mode), "unexpected RootlessKit API socket")
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(5)
            connection.connect(str(api))
            peer, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            require(str(peer) == parent.name and uid == os.geteuid(), "RootlessKit API peer changed")
            connection.sendall(b"GET /v1/info HTTP/1.1\r\nHost: rootlesskit\r\nConnection: close\r\n\r\n")
            with HTTPResponse(connection) as response:
                response.begin()
                require(response.status == 200 and response.getheader("Content-Type", "").split(";")[0]
                        == "application/json", "RootlessKit info response was not JSON success")
                body = response.read(8193)
                require(len(body) <= 8192, "RootlessKit info response exceeded bound")
    except (OSError, HTTPException):
        raise ValueError("RootlessKit info request failed") from None
    try:
        return json.loads(body)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("invalid RootlessKit info JSON") from None


def listener(engine, runner):
    engine.verify()
    require(engine.rootless, "listener diagnosis requires the bound rootless daemon")
    daemon = runner["socket_peer"](engine.socket, "dockerd")
    state = engine.socket.parent / "rootlesskit"
    require(state.resolve() == state and state.stat().st_uid == os.geteuid()
            and state.stat().st_mode & 0o077 == 0, "private RootlessKit state did not verify")
    parent = runner["socket_peer"](state / "api.sock", "rootlesskit")
    require(parent.name in runner["process_ancestors"](daemon),
            "RootlessKit API peer is not in the bound daemon's process tree")
    with (parent / "cmdline").open("rb") as command_line:
        payload = command_line.read(65537)
    require(len(payload) <= 65536 and payload.endswith(b"\0"), "RootlessKit command line unavailable")
    argv = payload[:-1].decode(errors="replace").split("\0")[1:]
    if "--" in argv:
        argv = argv[:argv.index("--")]
    flags = {arg.partition("=")[0] for arg in argv}
    for label, spellings in (("-p", {"-p", "--p"}), ("--publish", {"-publish", "--publish"})):
        require(flags.isdisjoint(spellings), f"unexpected RootlessKit option: {label}")
    detach = [arg.partition("=")[2] if "=" in arg else "true" for arg in argv
              if arg.partition("=")[0] in {"-detach-netns", "--detach-netns"}]
    require(len(detach) <= 1, "ambiguous RootlessKit detach-netns options")
    booleans = {"1": True, "t": True, "T": True, "true": True, "TRUE": True, "True": True,
                "0": False, "f": False, "F": False, "false": False, "FALSE": False, "False": False}
    require(not detach or detach[0] in booleans, "unrecognized RootlessKit detach-netns value")
    detach_enabled = bool(detach) and booleans[detach[0]]

    def option(key, default):
        spellings = {key, key[1:]}
        values = [arg.partition("=")[2] if "=" in arg else argv[i + 1]
                  for i, arg in enumerate(argv) if arg.partition("=")[0] in spellings]
        require(len(values) <= 1, "ambiguous RootlessKit startup flags")
        return values[0] if values else default

    driver = option("--port-driver", "none")
    network = option("--net", "host")
    require(driver in {"none", "builtin", "slirp4netns", "implicit", "pesto", "gvisor-tap-vsock"}
            and network in {"host", "none", "slirp4netns", "pasta", "vpnkit", "lxc-user-nic", "gvisor-tap-vsock"},
            "unrecognized RootlessKit driver classification")
    info = rootless_info(state / "api.sock", parent)
    require(isinstance(info, dict) and info.get("stateDir") == str(state)
            and re.fullmatch(r"1\.[0-9]+\.[0-9]+", str(info.get("apiVersion"))),
            "RootlessKit API state directory or version differs")
    child_pid = info.get("childPID")
    require(type(child_pid) is int and child_pid > 1, "invalid RootlessKit API child identity")
    child = Path("/proc") / str(child_pid)
    require(parent.name in runner["process_ancestors"](child)
            and (child == daemon or child.name in runner["process_ancestors"](daemon)),
            "RootlessKit API child does not own the bound daemon process tree")
    net_info, port_info = info.get("networkDriver"), info.get("portDriver")
    expected_ports = {None, "implicit"} if driver == "implicit" and network == "pasta" else {driver}
    if driver == "none":
        expected_ports.add(None)
    require((net_info is None or isinstance(net_info, dict)) and (port_info is None or isinstance(port_info, dict))
            and (net_info.get("driver") if net_info is not None else "host") == network
            and (port_info.get("driver") if port_info is not None else None) in expected_ports,
            "RootlessKit driver readback disagrees with startup selection")
    private = (daemon / "ns/net").stat()
    physical = Path("/proc/self/ns/net").stat()
    parent_net = (parent / "ns/net").stat()
    require((parent_net.st_dev, parent_net.st_ino) == (physical.st_dev, physical.st_ino),
            "operator listener probe is outside the RootlessKit parent network")
    split = (private.st_dev, private.st_ino) != (physical.st_dev, physical.st_ino)
    detached_state = "not requested"
    if detach_enabled:
        descriptor = child / "root" / state.relative_to("/") / "netns"
        try:
            detached = descriptor.stat()
        except OSError:
            detached_state = "unverified"
        else:
            detached_state = ("matches daemon" if (detached.st_dev, detached.st_ino) ==
                              (private.st_dev, private.st_ino) else "differs from daemon")
    version = run(engine.command + ["version", "--format", "{{.Server.Version}} {{.Server.GitCommit}}"],
                  "bound server version").decode().strip()
    require(re.fullmatch(r"[0-9A-Za-z.+~-]+ [0-9A-Za-z.+~-]+", version), "unknown server version or revision")
    listening = bool(run(["ss", "-H", "-ltn", "sport = :18083"], "host listener readback").strip())
    engine.verify()
    print(f"E4 bound Docker server version/revision {version}")
    print(f"E4 verified RootlessKit network driver {network}; port driver {driver}; "
          f"separate daemon network namespace {split}; host TCP 18083 listening {listening}")
    print(f"E4 RootlessKit detach-netns effective flag {detach_enabled}; detached state {detached_state}")
    require(not detach, "unexpected RootlessKit option: --detach-netns")


def db_socket(engine):
    engine.verify()
    for mount, expected in (("/run", 1), ("/run/mysqld:mode=0700", 0)):
        result = subprocess.run(engine.command + ["run", "--rm", "--pull", "never", "--network", "none",
                                "--read-only", "--log-driver", "none", "--tmpfs", "/var/lib/mysql",
                                "--tmpfs", mount, "--entrypoint", "/bin/sh", "mariadb:10.11",
                                "-ec", "test -d /run/mysqld && test -w /run/mysqld"],
                                capture_output=True, timeout=30)
        require(result.returncode == expected, f"MariaDB socket directory probe {mount} exited {result.returncode}")
        print(f"MariaDB {mount} socket directory probe exit {result.returncode}")


def main(action, project, bundle, binding_file):
    require(bundle.resolve() == bundle and bundle.stat().st_uid == os.geteuid()
            and stat.S_IMODE(bundle.stat().st_mode) == 0o700, "expected private handoff directory")
    toolkit, install = bundle / "toolkit", project / "dev"
    verify_toolkit(toolkit, corrected=True, v5_canonical=True)
    require(read_regular(install / "helpers/dev-runner.py") == read_regular(toolkit / "scripts/dev-runner.py"),
            "installed runner differs from the verified candidate")
    config = json.loads(read_regular(install / "dev.json")[0])
    binding = config["engine"]
    readback = json.loads(read_regular(bundle / "before/identity.json")[0])
    require(digest(read_regular(install / "dev.json")[0]) == readback["installed_config_sha256"],
            "installed binding or configuration changed")
    portal_commit = run(["git", "-C", str(project / "src/portal"), "rev-parse", "--verify", "HEAD"],
                        "Portal revision readback").decode().strip()
    require(portal_commit == readback["commit"], "Portal candidate differs from the verified installation")
    runner = runpy.run_path(str(install / "helpers/dev-runner.py"))
    engine = runner["Engine"](binding)
    php = json.loads(read_regular(bundle / "render/compose.yaml")[0])["services"]["portal"]["image"]
    image_ids(engine, php)
    print(f"Candidate {portal_commit}; runner SHA-256 {digest(read_regular(install / 'helpers/dev-runner.py')[0])}")
    print("Verified installed rootless binding and matching Context/builder names")
    if action == "listener":
        listener(engine, runner)
        return
    if action == "db-socket":
        db_socket(engine)
        return
    with TemporaryDirectory(prefix=action + "-", dir=bundle) as directory:
        fixture = Path(directory)
        if action == "b1":
            b1(engine, binding, toolkit, fixture, binding_file, php)
        elif action == "b2":
            b2(engine, binding, toolkit, fixture)
        else:
            raise ValueError("expected b1, b2 or db-socket")
    image_ids(engine, php)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        action, project, bundle, binding_file = sys.argv[1:]
        require(action in {"b1", "b2", "db-socket", "listener"}, "expected b1, b2, db-socket or listener")
        main(action, Path(project), Path(bundle), Path(binding_file))
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        sys.exit(f"Operator evidence gate failed: {error}")
