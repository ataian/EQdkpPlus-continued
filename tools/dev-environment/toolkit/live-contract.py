"""Brann-only synthetic B1/B2 and MariaDB socket probes on the installed binding."""

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import stat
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


def b1(engine, binding, toolkit, fixture, binding_file, php):
    for tool in ("rootlessctl", "nsenter", "setpriv"):
        require(shutil.which(tool), f"B1 unverified: approved {tool} unavailable on PATH")
    supplied, mode = read_regular(binding_file)
    require(mode == 0o600 and json.loads(supplied) == binding, "B1 Maker input differs from verified binding")
    before = instance_state(binding)
    checkout = fixture / "package"
    checkout.mkdir()
    (checkout / "compose.yaml").write_text(json.dumps({"services": {
        "app": {"build": ".", "ports": ["127.0.0.1:18765:8000"]},
    }}))
    (checkout / "Dockerfile").write_text(
        f"FROM {php}\nCOPY value.txt /synthetic/value.txt\n"
        'ENTRYPOINT ["php","-S","0.0.0.0:8000","-t","/synthetic"]\n'
    )
    (checkout / "value.txt").write_text("phase1-package\n")
    smoke = checkout / "smoke.sh"
    smoke.write_text("""#!/bin/sh
set -eu
attempt=0
while [ "$attempt" -lt 15 ]; do
    if value=$(/usr/bin/curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:18765/value.txt); then
        test "$value" = phase1-package
        printf '%s\n' 'B1 synthetic package smoke passed'
        exit 0
    fi
    attempt=$((attempt + 1))
    sleep 1
done
exit 1
""")
    smoke.chmod(0o755)
    git = ["git", "-C", str(checkout)]
    run(git + ["init", "-q", "--template="], "B1 synthetic Git init")
    run(git + ["add", "--", "compose.yaml", "Dockerfile", "value.txt", "smoke.sh"], "B1 synthetic Git add")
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
    preflight = [str(launcher), "test-package-preflight"]
    print(shlex.join(preflight), flush=True)
    run(preflight, "B1 private namespace preflight", timeout=60)
    print("B1 private namespace preflight exit 0")
    command = [str(launcher), "test-package"]
    result = subprocess.run(command, capture_output=True, timeout=600)
    text = (result.stdout + result.stderr).decode(errors="replace")
    names = set(re.findall(r"^dev.sh: run (dev-package-[a-f0-9]{32})(?: |$)", text, re.M))
    print(shlex.join(command))
    print(f"B1 exact synthetic revision {revision}; exit {result.returncode}")
    if len(names) == 1:
        name, = names
        print(f"B1 run {name}")
        verify_clean(engine, name)
    require(result.returncode == 0 and len(names) == 1, "B1 launcher did not complete successfully")
    images = re.findall(rf"^dev.sh: package image {name}-app (sha256:[a-f0-9]{{64}})$", text, re.M)
    require(len(images) == 1 and "B1 synthetic package smoke passed" in text
            and "anonymous registry config verified" in text,
            "B1 build image, credential-free client or smoke evidence missing")
    require(instance_state(binding) == before, "B1 changed the relevant original Buildx instance")
    image_ids(engine, php)
    print(f"B1 package image {images[0]}; exact smoke and cleanup verified")
    print("B1 original named instance " + ("present" if before[0] is not None else "absent")
          + "; original state unchanged; private instance absent; anonymous registry config verified")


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
    verify_toolkit(toolkit, corrected=True, v4=True)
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
    if action == "b1":
        require(shutil.which("rootlessctl"), "B1 unverified: approved rootlessctl unavailable on PATH")
    engine = runpy.run_path(str(install / "helpers/dev-runner.py"))["Engine"](binding)
    php = json.loads(read_regular(bundle / "render/compose.yaml")[0])["services"]["portal"]["image"]
    image_ids(engine, php)
    print(f"Candidate {portal_commit}; runner SHA-256 {digest(read_regular(install / 'helpers/dev-runner.py')[0])}")
    print("Verified named Context-backed builder on the installed rootless binding")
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
        require(action in {"b1", "b2", "db-socket"}, "expected b1, b2 or db-socket")
        main(action, Path(project), Path(bundle), Path(binding_file))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Operator evidence gate failed: {error}")
