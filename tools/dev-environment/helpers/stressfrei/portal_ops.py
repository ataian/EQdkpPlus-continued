"""Operate only the published Phase 1 model and its current private state."""

import hashlib
import http.client
from ipaddress import IPv4Address
import json
import os
import re
import runpy
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from boundary import DNS_PORT, DNS_QUERY, TCP_PORT
from restore import ARCHIVE_HASH, DATABASE, Rejected, require
from smoke import matches, MAX_BODY

INSTALL = Path(__file__).resolve().parents[2]
PROJECT = Path("@PROJECT@")
REFERENCE = "@REFERENCE@" == "1"
PORT = int("@PORT@")
CHECKOUT = PROJECT / "src/portal"
PRIVATE = Path("@STATE@")
CACHE = Path("@OWNER_CHECKS@")
RESTORE = PRIVATE / "restore"
CANDIDATE = "@CANDIDATE@"
INSTALL_REVISION = "@INSTALL_REVISION@"
SWITCH_ENABLED = "@SWITCH_ENABLED@" == "1"
PREPARED_ACCOUNTS = "@ACCOUNT_SETUP@" == "preserve"
RETAINED_PREPARED = "@RETAINED_SETUP@" == "1"
RETAINED_SELECTOR_140 = "0518ba5a22fa0b2845fecaaea681c82d713b12f6"
RETAINED_SELECTOR_142 = "d58abbbad5ae54e164447078f489cd5eebd1de8f"
RETAINED_SELECTOR_144 = "5227f493c2fb04c6de0c684ea7b96bfd2ea1d770"
MODEL = "@MODEL_ID@"
PORTAL_IMAGE = "@PORTAL_IMAGE@"
DB_IMAGE = "mariadb:10.11"
DATA_FOLDER = "@DATA_FOLDER@"
RAID_HASH = "8c041dc55f3906206a32088529a20e2a9afd93655024d1b049f4a9f87ae92624"
CLEANUP_HASH = "214dea548d66345725aae4b5b678c314532cb1fb177190db43d772f115d172e3"
ACCOUNT_TABLES = (
    "eqdkp10_users", "eqdkp10_auth_users", "eqdkp10_auth_groups", "eqdkp10_auth_options",
    "eqdkp10_groups_user", "eqdkp10_groups_users", "eqdkp10_member_user", "eqdkp10_user_profilefields",
)
EXTERNAL_WIDGETS = "p.path IN ('wowprogress','latestposts') AND p.plugin=''"
HIDDEN_WIDGET = "a:0:{}"
READY = PRIVATE / "web/.phase1-ready"
PROTECTED = f"/data/{DATA_FOLDER}/tmp/phase1-protected.txt"
SENTINEL = "Phase 1 protected-file sentinel"
NETWORKS = {"portal": {"default", "web"}, "app": {"web", "api", "db"},
            "db": {"db"}, "tools": {"api"}, "portal-tools": {"db"}}
INTERNAL = {"default": False, "web": True, "api": True, "db": True}
CANARY_LABEL = "org.stressfrei.phase1.canary"
CANARY_OWNER = "org.stressfrei.phase1.canary-owner=" + MODEL
API_KEYS = "'api_key','api_key_ro'"
API_VALUES = (
    "SELECT exchange_key AS credential FROM eqdkp10_users UNION ALL "
    "SELECT config_value FROM eqdkp10_config WHERE config_plugin='core' AND config_name IN (" + API_KEYS + ")"
)
NEW_API_KEY = "LOWER(HEX(RANDOM_BYTES(16)))"
CRON_EXECUTION = ("SELECT SHA2(CONCAT_WS(':',id,active,extern,ajax,last_run,next_run),256) "
                  "FROM eqdkp10_cronjobs ORDER BY id;")


def run(argv, *, data=None, timeout=60, expected=0):
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout)
    require(result.returncode == expected, "required command failed")
    return result.stdout


def git(*args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    result = subprocess.run(["git", "--no-replace-objects", "-C", CHECKOUT, *args],
                            capture_output=True, timeout=60, env=env)
    require(result.returncode == 0, "required Git check failed")
    return result.stdout


def require_candidate(revision=None):
    require(INSTALL == Path("@INSTALL@") and CHECKOUT.resolve() == CHECKOUT, "wrong project installation")
    if not REFERENCE:
        require(git("rev-parse", "--verify", "HEAD^{commit}").strip() == (revision or selected_source()).encode(),
                "wrong candidate revision")
        require(not git("status", "--porcelain", "--untracked-files=all"), "checkout has local input")
    for name in ("config.php", "data", "news"):
        path = CHECKOUT / name
        require(not path.exists() and not path.is_symlink(), "private or ignored checkout input exists")
    require(PRIVATE.parent.resolve() == PRIVATE.parent and CACHE.parent.resolve() == CACHE.parent,
            "private state parent changed")


def write(path, text, mode=0o600):
    with path.open("x") as stream:
        stream.write(text)
    path.chmod(mode)


def resolve_input(directory, digest):
    require(directory.resolve() == directory and directory.is_dir(), "approved input directory is unavailable")
    matches = []
    for path in directory.rglob("*"):
        if ".git" in path.relative_to(directory).parts or not path.is_file() or path.resolve() != path:
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == digest:
                matches.append(path)
    require(len(matches) == 1, "approved input did not resolve uniquely")
    return matches[0]


def document_sources(revision):
    files = set()
    for entry in git("ls-tree", "-r", "-z", revision).split(b"\0")[:-1]:
        attributes, name = entry.split(b"\t", 1)
        relative = Path(os.fsdecode(name))
        if relative.parts[0] in {"archived", "smf-themes", "install", "tools", "data", "news"}:
            continue
        if relative == Path("libraries/twitter/twitter.config.php"):
            continue
        require(attributes.split()[0] in {b"100644", b"100755"}, "unsupported checkout entry")
        if not relative.name.startswith(".") and relative.name not in {"config.php", "cronjob.php"}:
            files.add(relative)
    return files


def prepare():
    require(not any(os.path.lexists(path) for path in (PRIVATE, CACHE)), "an owned state directory already exists")
    snapshot = resolve_input(PROJECT / "database", ARCHIVE_HASH)
    require(stat.S_IMODE(snapshot.stat().st_mode) == 0o600, "snapshot file mode changed")
    raid = resolve_input(PROJECT / "docs", RAID_HASH)
    runner = runpy.run_path(str(PROJECT / "dev/helpers/dev-runner.py"))
    runner["stressfrei_source"](PROJECT, CHECKOUT, revision=CANDIDATE, prepare=True)
    # These directories are private even when individual files need a mapped container reader.
    PRIVATE.mkdir(mode=0o700)
    CACHE.mkdir(mode=0o700)
    write(PRIVATE / "owner", CANDIDATE + "\n" + MODEL + "\n")
    for name, mode_bits in (("credentials", 0o700), ("db", 0o700), ("restore", 0o700), ("web", 0o755)):
        (PRIVATE / name).mkdir(mode=mode_bits)
    web = PRIVATE / "web"
    target = web / PROTECTED.lstrip("/")
    target.parent.mkdir(parents=True)
    write(target, SENTINEL + "\n", 0o444)
    for relative in document_sources(CANDIDATE):
        target = web / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(Path("/workspace") / relative)
    credentials = PRIVATE / "credentials"
    for filename, user in (("root", "root"), ("import", "portal_import"), ("app", "portal_app")):
        password = secrets.token_hex(32)
        write(credentials / (filename + ".cnf"), f"[client]\nuser={user}\npassword={password}\n", 0o444)
        if user == "root":
            write(credentials / "root", password + "\n", 0o444)
    template = (INSTALL / "helpers/instance.php.in").read_text()
    write(web / "config.php", template.replace("@FRESH_KEY@", secrets.token_hex(16)), 0o444)
    write(PRIVATE / "inputs.json", json.dumps({"snapshot": str(snapshot), "raid export": str(raid)}))
    write(PRIVATE / "synthetic-runtime", CANDIDATE + "\n", 0o444)
    if SWITCH_ENABLED:
        publish_checkpoint(CACHE / "selected-source", CANDIDATE)
    print("Private target prepared")


def require_owned():
    for path in (PRIVATE, CACHE, RESTORE):
        info = path.stat()
        require(path.resolve() == path and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                "private state ownership changed")
    require((PRIVATE / "owner").read_text() == CANDIDATE + "\n" + MODEL + "\n", "wrong owned state")
    marker = PRIVATE / "synthetic-runtime"
    require(marker.resolve() == marker and marker.is_file() and marker.read_text() == CANDIDATE + "\n",
            "expected this candidate's prepared state")


def verify_resolved_networks(model):
    networks = model["networks"]
    services = model["services"]
    require(set(services) == set(NETWORKS) and set(networks) == set(INTERNAL)
            and not model.get("volumes"), "unexpected resolved model")
    for key, internal in INTERNAL.items():
        network = networks[key]
        require(network["name"] == f"{MODEL}_{key}" and network.get("driver") == "bridge"
                and network.get("internal", False) is internal and not network.get("external")
                and not network.get("enable_ipv6"), "unexpected resolved network")
    for name, service in services.items():
        require(set(service["networks"]) == NETWORKS[name]
                and service.get("pull_policy") == "never"
                and service.get("dns") == ["127.0.0.1"] and service.get("read_only") is True
                and not any(service.get(key) for key in ("privileged", "cap_add", "network_mode", "pid", "build")),
                "invalid runtime network or image policy")
        ports = service.get("ports", [])
        if name == "portal":
            require(len(ports) == 1 and ports[0].get("host_ip") == "127.0.0.1"
                    and str(ports[0].get("published")) == str(PORT) and ports[0].get("target") == 80
                    and ports[0].get("protocol") == "tcp" and ports[0].get("mode") == "ingress",
                    "unexpected resolved Portal port")
        else:
            require(not ports, "unexpected DB or tools port")


def report_live_ports(name, item):
    requested = item["HostConfig"].get("PortBindings")
    effective = item["NetworkSettings"].get("Ports")
    print(f"{name} HostConfig.PortBindings={json.dumps(requested, sort_keys=True)} "
          f"NetworkSettings.Ports={json.dumps(effective, sort_keys=True)}", flush=True)
    return requested or {}, {port: targets for port, targets in (effective or {}).items() if targets}


def verify_live_ports(name, item, *, running=True):
    expected = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]} if name == "portal" else {}
    requested, effective = report_live_ports(name, item)
    require(not item["HostConfig"].get("PublishAllPorts") and requested == expected,
            "unexpected requested listener binding")
    if running and expected:
        require(effective, "Portal loopback publication requested; effective TCP mapping absent")
    require(effective == (expected if running else {}), "unexpected effective listener binding")


def verify_host_listener():
    rows = listener_rows()
    require(rows and all(row.split()[3:4] == [f"127.0.0.1:{PORT}"] for row in rows),
            "expected only the owned host loopback listener")


def listener_rows():
    return run(["ss", "-H", "-ltn", f"sport = :{PORT}"], timeout=5).decode().splitlines()


class Bound:
    def __init__(self, revision=None):
        runner = runpy.run_path(str(PROJECT / "dev/helpers/dev-runner.py"))
        config = json.loads((PROJECT / "dev/dev.json").read_text())
        require(config.get("checkouts") == {"portal": {"host_path": str(CHECKOUT), "mount": "/workspace"}},
                "Stressfrei operator checkout binding changed")
        require(config["engine"].get("context") == "devteam-stressfrei", "unexpected engine binding")
        self.engine = runner["Engine"](config["engine"])
        self.compose = runner["compose_command"](self.engine, MODEL, INSTALL / "compose.yaml")
        # Scoped shutdown needs Compose interpolation even when the source has drifted.
        self.start_guard = runner["verify_stressfrei_start"]
        self.revision = revision or selected_source()
        self.source = runner["stressfrei_source_path"](PROJECT, self.revision)
        self.check_source = runner["stressfrei_source"]
        self.validate_source_mounts = runner["validate_stressfrei_source"]
        self.lifecycle = lambda project: runner["stressfrei_lifecycle"](project, state=PRIVATE)
        self.env = runner["compose_env"]() | {"DEV_TOOLS_IMAGE": PORTAL_IMAGE, "DEV_TOOLS_USER": "0:0",
                                               "DEV_STRESSFREI_SOURCE": str(self.source),
                                               "DEV_STRESSFREI_REVISION": self.revision}
        require(self.engine.rootless, "expected the approved rootless binding")

    def docker(self, *args, data=None, timeout=30, expected=0):
        self.engine.verify()
        return run([*self.engine.command, *args], data=data, timeout=timeout, expected=expected)

    def dc(self, *args, data=None, timeout=60, expected=0, pass_fds=()):
        self.engine.verify()
        result = subprocess.run([*self.compose, *args], input=data, capture_output=True,
                                env=self.env, timeout=timeout, pass_fds=pass_fds)
        require(result.returncode == expected, "bound Compose command failed")
        return result.stdout

    def sql(self, sql, *, container=None):
        client = ("mariadb", "--defaults-extra-file=/run/secrets/portal_root_client",
                  "--protocol=socket", "--database=" + DATABASE, "--batch", "--skip-column-names",
                  "--raw", "--skip-reconnect", "--skip-force")
        if container is None:
            result = self.dc("exec", "-T", "db", *client, data=sql.encode(), timeout=40)
        else:
            result = self.docker("exec", "-i", container, *client, data=sql.encode(), timeout=40)
        return result.decode().splitlines()

    def resources(self):
        names = self.docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={MODEL}").splitlines()
        if not names:
            return {}
        resources = json.loads(self.docker("inspect", *[name.decode() for name in names]))
        result = {}
        for item in resources:
            labels = item["Config"]["Labels"]
            name = labels.get("com.docker.compose.service")
            require(labels.get("com.docker.compose.project") == MODEL and name in {"portal", "app", "db"}
                    and name not in result, "unexpected container in project scope")
            require(labels.get("com.docker.compose.project.config_files") == str(INSTALL / "compose.yaml"),
                    "container belongs to another model")
            result[name] = item
        return result

    def inspect_model(self):
        require(self.check_source(PROJECT, CHECKOUT, revision=self.revision).is_dir(), "source projection is missing")
        model = json.loads(self.dc("config", "--format", "json"))
        verify_resolved_networks(model)
        self.validate_source_mounts(model, CHECKOUT, self.source)
        portal, app, db, tools, restore_tools = (
            model["services"][name] for name in ("portal", "app", "db", "tools", "portal-tools")
        )
        require(portal["image"] == app["image"] == tools["image"] == restore_tools["image"] == PORTAL_IMAGE and db["image"] == DB_IMAGE
                and portal.get("labels", {}).get("org.stressfrei.candidate") == self.revision
                and app.get("labels", {}).get("org.stressfrei.candidate") == self.revision
                and set(portal.get("depends_on", {})) == {"app"} and set(app.get("depends_on", {})) == {"db"}
                and not db.get("depends_on") and not portal.get("secrets")
                and not tools.get("depends_on") and not restore_tools.get("depends_on")
                and not tools.get("secrets")
                and {secret["source"] for secret in restore_tools["secrets"]} == {"portal_import"},
                "unexpected service image, dependency or credential scope")
        for service, extra in ((tools, {}), (restore_tools, {"/opt/portal-restore": (str(RESTORE), False)})):
            expected = {"/workspace": (str(self.source), True),
                        "/opt/project-dev": (str(INSTALL / "helpers"), True)} | extra
            require(len(service["volumes"]) == len(expected)
                    and {mount["target"]: (mount["source"], mount.get("read_only", False))
                         for mount in service["volumes"]} == expected
                    and "/opt/project-cache" in service.get("tmpfs", []),
                    "tools mounts do not isolate Portal checkpoints")
        for service in (portal, app, db, tools, restore_tools):
            for mount in service.get("volumes", []):
                source = Path(mount["source"])
                require(mount["type"] == "bind" and mount.get("bind", {}).get("create_host_path", False) is False
                        and source.resolve(strict=True) == source
                        and (source == self.source or source.is_relative_to(INSTALL / "helpers")
                             or source.is_relative_to(PRIVATE)),
                        "unexpected host mount source")
        for tag in {PORTAL_IMAGE, DB_IMAGE}:
            image, = json.loads(self.docker("image", "inspect", tag))
            require(re.fullmatch(r"sha256:[a-f0-9]{64}", image["Id"]), "image pre-acquisition did not verify")
        return model

    def verify_service(self, name, item, model, *, running=True):
        verify_live_ports(name, item, running=running)
        networks = {key: layout["name"] for key, layout in model["networks"].items()}
        service = model["services"][name]
        host = item["HostConfig"]
        require(item["State"]["Running"] is running and host["ReadonlyRootfs"] and not host["Privileged"]
                and not host.get("CapAdd") and not host.get("PidMode") and host.get("IpcMode") != "host"
                and host.get("Dns") == ["127.0.0.1"] and host["LogConfig"]["Type"] == "none"
                and "no-new-privileges:true" in host.get("SecurityOpt", [])
                and set(item["NetworkSettings"]["Networks"]) == {networks[key] for key in NETWORKS[name]},
                "unexpected live process or isolation settings")
        expected = {bind["target"]: ("bind", bind["source"], not bind.get("read_only", False), "rprivate")
                    for bind in service["volumes"]}
        for secret in service.get("secrets", ()):
            key = secret["source"]
            expected["/run/secrets/" + key] = ("bind", model["secrets"][key]["file"], False, "rprivate")
        live = {mount["Destination"]: (mount["Type"], mount["Source"], mount["RW"], mount["Propagation"])
                for mount in item["Mounts"] if mount["Type"] != "tmpfs"}
        require(live == expected, "container mounts differ from the resolved model")
        tmpfs = {}
        for mount in service.get("tmpfs", []):
            target, _, options = mount.partition(":")
            tmpfs[target] = options
        require((host.get("Tmpfs") or {}) == tmpfs, "container tmpfs differs from the resolved model")
        labels = service.get("labels", {})
        require(all(item["Config"]["Labels"].get(key) == value for key, value in labels.items()),
                "container service labels differ from the resolved model")
        tag = service["image"]
        image, = json.loads(self.docker("image", "inspect", tag))
        require(item["Image"] == image["Id"], "running image differs from the acquired image")
        print(f"{name} image {image['Id']}")
        for digest in image.get("RepoDigests") or ():
            print(f"{name} registry digest {digest}")

    def readback(self):
        model = self.inspect_model()
        resources = self.resources()
        if "portal" not in resources:
            print("Portal container absent; requested and effective port bindings unavailable", flush=True)
        require(set(resources) == {"portal", "app", "db"}, "expected owned ingress, application and database")
        networks = {key: layout["name"] for key, layout in model["networks"].items()}
        for key, internal in INTERNAL.items():
            network_info, = json.loads(self.docker("network", "inspect", networks[key]))
            members = {item["Id"] for name, item in resources.items() if key in NETWORKS[name]}
            require(network_info["Internal"] is internal and network_info["Driver"] == "bridge"
                    and network_info["Labels"].get("com.docker.compose.project") == MODEL
                    and set(network_info["Containers"]) == members,
                    "unexpected live network membership")
        for name, item in resources.items():
            self.verify_service(name, item, model)
        require(resources["db"]["State"]["Health"]["Status"] == "healthy", "database readiness failed")
        verify_mounted_file(self, "apache.conf", "/etc/apache2/sites-enabled/000-default.conf", service="portal")
        verify_mounted_file(self, "apache.conf", "/etc/apache2/sites-enabled/000-default.conf")
        routes = self.dc("exec", "-T", "app", "cat", "/proc/net/route").decode().splitlines()
        require(routes and all(row.split()[1] != "00000000" for row in routes[1:]),
                "application has an IPv4 default route")
        entry = self.dc("exec", "-T", "app", "sha256sum", "/var/www/html/index.php").split()[0]
        require(entry.decode() == hashlib.sha256((self.source / "index.php").read_bytes()).hexdigest(),
                "served entrypoint differs from the committed projection")
        print(f"Served entrypoint SHA-256 {entry.decode()}; application has no IPv4 default route")
        deadline = time.monotonic() + 20
        while True:
            try:
                boundary()
                break
            except OSError:
                require(time.monotonic() < deadline, "loopback listener readiness timed out")
                time.sleep(1)


def verify_mounted_file(bound, name, target, *, service="app"):
    expected = hashlib.sha256((INSTALL / "helpers" / name).read_bytes()).hexdigest().encode()
    live = bound.dc("exec", "-T", service, "sha256sum", target).split()
    require(live and live[0] == expected, f"live {name} differs from the installed bytes")
    print(f"Live {name} SHA-256 {expected.decode()}")


def boundary():
    require((PRIVATE / "web" / PROTECTED.lstrip("/")).read_text() == SENTINEL + "\n",
            "protected sentinel is missing from owned web state")
    for path, expected in (("/__phase1_boundary", {200}), ("/config.php", {403, 404}),
                           (PROTECTED, {403}), ("/.git/config", {403, 404}), ("/install/index.php", {403, 404}),
                           ("/cronjob.php", {403, 404})):
        connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            require(response.status in expected and response.getheader("Location") is None,
                    "loopback boundary response failed")
            body = response.read(4097)
            require(body == b"phase1-boundary\n" if expected == {200} else
                    len(body) <= 4096 and b"<?php" not in body and b"portal_app" not in body
                    and SENTINEL.encode() not in body, "unexpected protected response")
        finally:
            connection.close()
    verify_host_listener()
    interfaces = json.loads(run(["ip", "-j", "-4", "address", "show"]))
    nonloopback = [address["local"] for interface in interfaces if interface["ifname"] != "lo"
                   for address in interface["addr_info"] if address["scope"] != "host"]
    require(nonloopback, "no local non-loopback address for the listener control")
    for address in nonloopback:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            try:
                reachable = client.connect_ex((address, PORT)) == 0
            except TimeoutError:
                reachable = False
            require(not reachable, "non-loopback connection succeeded")
    print(f"Protected sentinel denied and owned TCP listener unreachable on {len(nonloopback)} local non-loopback address(es)")


def binding_negative():
    runner = runpy.run_path(str(PROJECT / "dev/helpers/dev-runner.py"))
    binding = json.loads((PROJECT / "dev/dev.json").read_text())["engine"]
    runner["Engine"](binding)
    control = binding | {"daemon_id": "phase1-deliberate-mismatch-" + secrets.token_hex(16)}
    try:
        runner["Engine"](control)
    except ValueError as error:
        require(str(error) == "engine daemon identity or rootless type changed", "unexpected mismatch control result")
        print("Wrong expected daemon ID rejected before Compose")
        return
    raise Rejected("wrong expected daemon ID accepted")


def build_images():
    require(not PRIVATE.exists() and not PRIVATE.is_symlink(), "E1 image readback requires absent Portal state")
    bound = Bound(CANDIDATE)
    for tag in (PORTAL_IMAGE, DB_IMAGE):
        image_id, repositories = bound.docker(
            "image", "inspect", "--format", "{{.Id}}\t{{json .RepoDigests}}", tag
        ).decode().strip().split("\t", 1)
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", image_id), "image ID did not verify")
        digests = json.loads(repositories) or []
        require(all(re.fullmatch(r"[^\s@]+@sha256:[a-f0-9]{64}", entry) for entry in digests),
                "registry digest did not verify")
        print(f"{tag} {image_id}")
        for entry in digests:
            print(entry)


def isolation(bound):
    require(not READY.exists(), "canary requires a closed target")
    bound.readback()
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
    try:
        connection.request("GET", "/")
        require(connection.getresponse().status == 403, "unreleased Portal was accessible")
    finally:
        connection.close()
    name = MODEL + "-canary-" + secrets.token_hex(8)
    label = CANARY_LABEL + "=" + name
    require_no_canary(bound, CANARY_OWNER)
    network = bound.docker("network", "create", "--internal", "--label", label,
                           "--label", CANARY_OWNER, name).decode().strip()
    canary = ""
    helper = ("--mount", f"type=bind,source={INSTALL / 'helpers'},target=/opt/project-dev,readonly")
    flags = ("--network", network, "--pull", "never", "--read-only", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges:true", "--log-driver", "none",
             "--label", label, "--label", CANARY_OWNER)
    script = "/opt/project-dev/stressfrei/boundary.py"
    try:
        canary = bound.docker("run", "-d", *flags, *helper, PORTAL_IMAGE, "python3", "-B", script, "serve").decode().strip()
        resource, = json.loads(bound.docker("inspect", canary))
        require(resource["Config"]["Labels"][CANARY_LABEL] == name, "wrong canary owner")
        address = resource["NetworkSettings"]["Networks"][name]["IPAddress"]
        require(re.fullmatch(r"[0-9.]+", address), "canary address unavailable")
        canary_client = ("run", "--rm", *flags, *helper, PORTAL_IMAGE, "python3", "-B", script)
        deadline = time.monotonic() + 20
        while True:
            try:
                initial = json.loads(bound.docker(*canary_client, "counts", address))
                break
            except Rejected:
                require(time.monotonic() < deadline, "synthetic canary readiness timed out")
                time.sleep(1)
        require(initial == [0, 0], "canary received unexpected traffic")
        bound.docker(*canary_client, "probe", address, "reachable")
        db_client = ("run", "--rm", *flags, "--tmpfs", "/var/lib/mysql",
                     "--entrypoint", "/bin/bash", DB_IMAGE)
        dns_query = "".join(f"\\0{byte:03o}" for byte in DNS_QUERY)
        tcp = ('timeout 2 /bin/bash -c \'exec 3<>/dev/tcp/$1/$2\' phase1 "$1" "$2"')
        dns = ('exec 3<>/dev/udp/$1/$2 || exit 1; printf "%b" "$3" >&3 || exit 1; '
               'IFS= read -r -t 2 -n 1 -u 3 first && test "$first" = b')
        for probe, port in ((tcp, TCP_PORT), (dns, DNS_PORT)):
            bound.docker(*db_client, "-c", probe, "phase1", address, str(port), dns_query)
        baseline = json.loads(bound.docker(*canary_client, "counts", address))
        require(baseline == [2, 2], "synthetic canary positive controls did not verify")
        bound.dc("exec", "-T", "app", "python3", "-B", script, "probe", address, "blocked")
        for probe, port in ((tcp, TCP_PORT), (dns, DNS_PORT)):
            bound.dc("exec", "-T", "db", "/bin/bash", "-c", "! ( " + probe + " )", "phase1",
                     address, str(port), dns_query)
        probe_input = (address + "\n").encode()
        if REFERENCE:
            bound.dc("run", "--rm", "--no-deps", "--pull", "never", "-T", "tools",
                     "python3", "-B", "/opt/project-dev/boundary.py", "tools", data=probe_input, timeout=45)
        else:
            run([INSTALL / "dev.sh", "isolation-probe"], data=probe_input, timeout=45)
        require(json.loads(bound.docker(*canary_client, "counts", address)) == baseline,
                "synthetic canary observed a connection or DNS probe")
    finally:
        try:
            if canary:
                bound.docker("rm", "-f", canary)
        finally:
            bound.docker("network", "rm", network)
        require_no_canary(bound, label)
    if RETAINED_PREPARED:
        keep_checkpoint(CACHE / "canary-complete", CANDIDATE)
    else:
        write(CACHE / "canary-complete", CANDIDATE)
    print("Synthetic cross-network TCP and DNS controls verified; exact canary absent")


def settings():
    return {
        "server_path": "/", "debug": "0", "auth_method": "db", "cmsbridge_active": "0",
        "lib_email_method": "mail", "lib_email_sendmail_path": "/bin/false",
        "sp_facebook_share": "0", "sp_twitter_share": "0", "sp_whatsapp_share": "0",
        "sp_facebook_like": "0", "sp_opengraph_tags": "0",
        "session_last_cleanup": "2147483647", "notifications_last_cleanup": "2147483647",
        "data_folder": DATA_FOLDER, "cookie_name": f"stressfrei_{PORT}", "cookie_path": "/", "cookie_domain": "",
    }


def verify_safe_settings(bound):
    config = settings()
    clauses = " OR ".join(f"(config_name='{key}' AND BINARY config_value='{value}')" for key, value in config.items())
    valid = bound.sql(
        f"SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' AND ({clauses}); "
        "SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='pdc' AND config_name='mode' AND config_value='none'; "
        "SELECT COUNT(*) FROM eqdkp10_cronjobs WHERE active<>0 OR extern<>0 OR ajax<>0; "
        "SELECT COUNT(*) FROM mysql.user WHERE User='portal_import'; "
        "SELECT @@global.event_scheduler,@@global.general_log,@@global.slow_query_log,@@global.local_infile;"
    )
    require(valid == [str(len(config)), "1", "0", "0", "OFF\t0\t0\t0"], "safe configuration did not verify")
    verify_hidden_widgets(bound)
    verify_instance_config(bound)
    verify_mounted_file(bound, "portal.ini", "/usr/local/etc/php/conf.d/zz-phase1.ini")
    bound.dc("exec", "-T", "app", "/bin/sh", "-ec",
             "test ! -x /usr/sbin/sendmail && test ! -x /usr/sbin/exim4 && test ! -x /usr/sbin/postfix")


def safe_state(bound):
    verify_safe_settings(bound)
    verify_account_setup(bound)
    if RETAINED_PREPARED and os.path.lexists(READY):
        verify_prepared_release()


def credential_fingerprints(bound):
    rows = bound.sql("SELECT SHA2(COALESCE(credential,''),256) FROM (" + API_VALUES + ") AS credentials;")
    require(rows and all(re.fullmatch(r"[a-f0-9]{64}", row) for row in rows), "API credential readback failed")
    return rows


def verify_api_credentials(bound):
    retired = CACHE / "retired-api-fingerprints.json"
    info = retired.lstat()
    require(retired.resolve() == retired and stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o600,
            "expected private API credential retirement record")
    old = json.loads(retired.read_text())
    require(isinstance(old, list) and old and all(re.fullmatch(r"[a-f0-9]{64}", row) for row in old),
            "invalid API credential retirement record")
    require(bound.sql(
        "SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' AND "
        "((config_name='api_key' AND BINARY config_value REGEXP '^[0-9a-f]{48}$') OR "
        "(config_name='api_key_ro' AND BINARY config_value REGEXP '^ro[0-9a-f]{46}$')); "
        "SELECT COUNT(*) FROM eqdkp10_users WHERE exchange_key IS NULL "
        "OR BINARY exchange_key NOT REGEXP '^[0-9a-f]{32}$';"
    ) == ["2", "0"], "administrator or user API key shape differs")
    current = credential_fingerprints(bound)
    require(len(current) == len(set(current)) and set(current).isdisjoint(old),
            "shared or inherited API credential remains")


def verify_prepared_receipts(bound):
    require(not os.path.lexists(CACHE / "retired-api-fingerprints.json"),
            "API retirement evidence conflicts with prepared accounts")
    original = read_storage_checkpoint("prepared-accounts-original", r"[a-f0-9]{64}")
    cleaned = read_storage_checkpoint("prepared-accounts-cleanup", r"[a-f0-9]{64}")
    require(original == cleaned, "prepared account cleanup evidence differs")
    require(read_checkpoint(CACHE / "prepared-cleanup-attempted") == verify_database(bound),
            "prepared cleanup target changed")
    if os.path.lexists(READY) or os.path.lexists(CACHE / "safe-settings-complete"):
        require(read_storage_checkpoint("prepared-accounts-started", r"[a-f0-9]{64}") == original,
                "prepared account startup evidence differs")
    return original


def verify_account_setup(bound):
    if not PREPARED_ACCOUNTS:
        verify_api_credentials(bound)
        return
    original = verify_prepared_receipts(bound)
    if RETAINED_PREPARED:
        verify_signin_pair_receipt(original)


def signin_pair_receipt():
    return CACHE.parent / "stressfrei-php83" / "prepared-signin-retired"


def prepared_release_receipt():
    return signin_pair_receipt().with_name("prepared-release-" + INSTALL_REVISION)


def prepared_release_proof():
    return hashlib.sha256(read_checkpoint(signin_pair_receipt()).encode()).hexdigest()


def verify_prepared_release():
    receipt = prepared_release_receipt()
    require(os.path.lexists(receipt), "fresh closed-pair verification is required")
    require(read_checkpoint(receipt) == prepared_release_proof(), "prepared pair verification receipt differs")


def verify_signin_pair_receipt(original):
    receipt = signin_pair_receipt()
    require(os.path.lexists(receipt), "prepared sign-in retirement is required")
    pair = json.loads(read_checkpoint(receipt))
    require(isinstance(pair, dict) and set(pair) == {"18083", "18084"},
            "prepared sign-in retirement evidence differs")
    identity, source, protected = pair[str(PORT)]
    peer = pair["18084" if PORT == 18083 else "18083"]
    require(identity == database_checkpoint() and source == original
            and re.fullmatch(r"[a-f0-9]{64}", protected)
            and peer[0] != identity and peer[1:] == [source, protected],
            "prepared sign-in retirement evidence differs")
    return protected


def retire_api_credentials(bound):
    require(not os.path.lexists(READY), "API credential retirement requires closed readiness")
    verify_database(bound)
    retired = CACHE / "retired-api-fingerprints.json"
    if not os.path.lexists(retired):
        write(retired, json.dumps(sorted(set(credential_fingerprints(bound)))))
    bound.sql(
        "START TRANSACTION; "
        f"UPDATE eqdkp10_users SET exchange_key={NEW_API_KEY}; "
        "INSERT INTO eqdkp10_config (config_name,config_plugin,config_value) VALUES "
        "('api_key','core',LOWER(HEX(RANDOM_BYTES(24)))),"
        "('api_key_ro','core',CONCAT('ro',LOWER(HEX(RANDOM_BYTES(23))))) "
        "ON DUPLICATE KEY UPDATE config_value=VALUES(config_value); COMMIT;"
    )
    verify_api_credentials(bound)


def verify_instance_config(bound):
    config = PRIVATE / "web/config.php"
    info = config.lstat()
    template = (INSTALL / "helpers/instance.php.in").read_bytes()
    pattern = re.escape(template).replace(re.escape(b"@FRESH_KEY@"), b"[a-f0-9]{32}")
    require(config.resolve() == config and stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o444,
            "invalid private PHP bootstrap config")
    data = config.read_bytes()
    require(re.fullmatch(pattern, data), "private PHP bootstrap config differs from installed settings")
    digest = bound.dc("exec", "-T", "app", "sha256sum", "/var/www/html/config.php").split()
    require(digest and digest[0] == hashlib.sha256(data).hexdigest().encode(),
            "mounted PHP bootstrap config differs")


def hide_external_widgets(bound):
    bound.sql(
        "REPLACE INTO eqdkp10_config (config_name,config_plugin,config_value) "
        f"SELECT 'visibility',CONCAT('pmod_',p.id),'{HIDDEN_WIDGET}' FROM eqdkp10_portal p WHERE " + EXTERNAL_WIDGETS + ";"
    )


def verify_hidden_widgets(bound):
    require(bound.sql(
        "SELECT COUNT(*) FROM eqdkp10_portal p WHERE " + EXTERNAL_WIDGETS +
        " AND NOT EXISTS (SELECT 1 FROM eqdkp10_config c WHERE c.config_name='visibility' "
        f"AND c.config_plugin=CONCAT('pmod_',p.id) AND HEX(c.config_value)=HEX('{HIDDEN_WIDGET}'));"
    ) == ["0"], "an externally backed widget is visible")


def database_identity(bound):
    db = bound.resources().get("db", {})
    state = db.get("State", {})
    identity = db.get("Id", "")
    require(state.get("Running") and state.get("Health", {}).get("Status") == "healthy"
            and re.fullmatch(r"[a-f0-9]{64}", identity), "owned database identity is unavailable")
    inode = bound.docker("exec", identity, "stat", "-c", "%d:%i", "/var/lib/mysql/" + DATABASE).decode().strip()
    require(re.fullmatch(r"[0-9]+:[0-9]+", inode), "database state identity is unavailable")
    return f"{identity}\n{inode}"


def database_checkpoint():
    return read_storage_checkpoint("retained-db", r"[a-f0-9]{64}\n[0-9]+:[0-9]+")


def read_storage_checkpoint(name, pattern):
    identity = read_checkpoint(CACHE / name)
    require(re.fullmatch(pattern, identity), "invalid database identity record")
    return identity


def read_checkpoint(checkpoint):
    require(os.path.lexists(checkpoint), "verified database identity is missing")
    info = checkpoint.lstat()
    require(checkpoint.resolve() == checkpoint and stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o600, "invalid database identity record")
    return checkpoint.read_text()


def selected_source():
    if not SWITCH_ENABLED:
        return CANDIDATE
    require(os.path.lexists(CACHE / "selected-source"), "selected Portal revision is missing")
    revision = read_storage_checkpoint("selected-source", r"[a-f0-9]{40}")
    if os.path.lexists(CACHE / "revision-switch-last"):
        receipt = read_storage_checkpoint("revision-switch-last", r"[a-f0-9]{40}\n[a-f0-9]{40}\n")
        require(receipt.splitlines()[1] == revision, "selected Portal revision differs from the last switch receipt")
    return revision


def require_selection(revision):
    require(not os.path.lexists(CACHE / "revision-switch-pending"), "Portal revision switch requires scoped recovery")
    require(revision == selected_source(), "Stressfrei source commit differs from the selected Portal revision")
    require_candidate(revision)
    require_owned()


def verify_enrolled_start(bound):
    container, schema = database_checkpoint().splitlines()
    db = bound.resources().get("db")
    require(db and db["Id"] == container, "enrolled development database container is absent or replaced")
    config_hash = db["Config"]["Labels"].get("com.docker.compose.config-hash", "")
    require(re.fullmatch(r"[a-f0-9]{64}", config_hash)
            and bound.dc("config", "--hash", "db").decode().split() == ["db", config_hash],
            "Compose would change the enrolled development database")
    image = bound.docker("image", "inspect", "--format", "{{.Id}}", DB_IMAGE).decode().strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", image) and db["Image"] == image,
            "enrolled development database image differs")
    if db["State"]["Running"]:
        verify_database(bound)
    else:
        require(stopped_storage_identity(bound)[1] == schema, "stopped enrolled development schema differs")
    return db


def start_enrolled_development(revision, lock):
    require(RETAINED_PREPARED and not REFERENCE and not os.path.lexists(READY),
            "enrolled development start requires closed readiness")
    bound = Bound(revision)
    db = verify_enrolled_start(bound)
    container = db["Id"]
    if not db["State"]["Running"]:
        bound.docker("start", container)
        deadline = time.monotonic() + 40
        while True:
            current = bound.resources().get("db", {})
            require(current.get("Id") == container and current["State"]["Running"],
                    "enrolled development database changed during start")
            if current["State"]["Health"]["Status"] == "healthy":
                break
            require(time.monotonic() < deadline, "enrolled development database did not become healthy")
            time.sleep(1)
    verify_enrolled_start(bound)
    bound.dc("up", "-d", "--no-build", "--no-deps", "--", "app", "portal", timeout=None, pass_fds=(lock,))
    return 0


def link_directories(files):
    return {parent for path in files for parent in path.parents if parent != Path(".")}


def verify_document_links(files):
    web = PRIVATE / "web"
    require(web.resolve() == web and web.is_dir() and web.stat().st_uid == os.geteuid(), "unexpected document root")
    dirs, links = set(), set()
    for root, subdirs, names in os.walk(web):
        parent = Path(root)
        if parent == web:
            require("data" in subdirs, "private document data directory is missing")
            subdirs.remove("data")
            names = [name for name in names if name not in {"config.php", READY.name}]
        for name in (*subdirs, *names):
            path = parent / name
            relative = path.relative_to(web)
            info = path.lstat()
            require(info.st_uid == os.geteuid(), "document root ownership changed")
            if stat.S_ISDIR(info.st_mode):
                dirs.add(relative)
            else:
                require(path.is_symlink() and path.readlink() == Path("/workspace") / relative,
                        "unexpected document root entry")
                links.add(relative)
    require(links == files and dirs == link_directories(files), "document root differs from its selected source")


def retained_evidence(bound):
    identity = verify_database(bound)
    origin = read_storage_checkpoint("archive-counts-complete", r"[a-f0-9]{40}")
    git("merge-base", "--is-ancestor", origin, CANDIDATE)
    require(bound.sql("SELECT @@hostname;", container=identity.splitlines()[0])
            == [read_checkpoint(RESTORE / "isolation-approved")], "approved restore server changed")
    records = (CACHE / "retained-db", CACHE / "archive-counts-complete", CACHE / "safe-settings-complete",
               *(RESTORE / name for name in ("isolation-approved", "restore-attempted", "import-complete",
                                              "comparison-complete")))
    if PREPARED_ACCOUNTS:
        records += tuple(CACHE / name for name in ("prepared-accounts-original", "prepared-accounts-cleanup",
                                                   "prepared-cleanup-attempted", "prepared-accounts-started"))
    evidence = []
    for path in records:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and path.resolve() == path and info.st_uid == os.geteuid()
                and not info.st_mode & 0o022, "restore evidence ownership changed")
        evidence.append((info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns,
                         hashlib.sha256(path.read_bytes()).hexdigest()))
    return hashlib.sha256(identity.encode()).hexdigest(), hashlib.sha256(repr(evidence).encode()).hexdigest()


def report_revision(bound, evidence):
    db, restore = evidence
    print(f"Revision port={PORT} source={bound.revision} database={db} restore-evidence={restore}", flush=True)


def switch_revision(revision):
    require(SWITCH_ENABLED and not REFERENCE, "revision switching requires the development launcher")
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "switch requires a full commit ID")
    require_candidate(revision)
    git("merge-base", "--is-ancestor", INSTALL_REVISION, revision)
    git("diff", "--quiet", INSTALL_REVISION, revision, "--", "tools/dev-environment/helpers",
        "tools/dev-environment/compose.yaml", "tools/dev-environment/dev.json",
        "tools/dev-environment/Dockerfile", "tools/dev-environment/Dockerfile.dockerignore")
    target = Bound(revision)
    pending = CACHE / "revision-switch-pending"
    web = PRIVATE / "web"
    with target.lifecycle(PROJECT) as lock:
        require_owned()
        require(not os.path.lexists(pending), "Portal revision switch requires scoped recovery")
        prior = Bound()
        prior.readback()
        prior.start_guard(PROJECT, MODEL, prior.source, prior.inspect_model(), state=PRIVATE, enrollment=CANDIDATE)
        require(READY.is_file() and READY.read_text() == prior.revision, "current Portal is not released")
        safe_state(prior)
        before = retained_evidence(prior)
        report_revision(prior, before)
        old_files, new_files = document_sources(prior.revision), document_sources(revision)
        verify_document_links(old_files)
        target.check_source(PROJECT, CHECKOUT, revision=revision, prepare=True)
        require(all((target.source / path).is_file() for path in new_files), "target document source is incomplete")
        target.inspect_model()
        require_candidate(revision)
        if revision == prior.revision:
            return
        publish_checkpoint(pending, f"{prior.revision}\n{revision}\n")
        READY.unlink()
        target.dc("stop", "--timeout", "10", "portal", "app", timeout=None, pass_fds=(lock,))
        require({name for name, item in target.resources().items() if item["State"]["Running"]} == {"db"},
                "expected only the retained database to be running")
        require(retained_evidence(target) == before, "database or restore evidence changed")
        for path in old_files - new_files:
            (web / path).unlink()
        previous_dirs, next_dirs = link_directories(old_files), link_directories(new_files)
        for path in sorted(previous_dirs - next_dirs, key=lambda path: len(path.parts), reverse=True):
            (web / path).rmdir()
        for path in sorted(next_dirs - previous_dirs, key=lambda path: len(path.parts)):
            (web / path).mkdir(mode=0o755)
        for path in new_files - old_files:
            (web / path).symlink_to(Path("/workspace") / path)
        verify_document_links(new_files)
        target.dc("up", "-d", "--no-deps", "--no-build", "--", "app", "portal", timeout=None, pass_fds=(lock,))
        verify_reopen(target)
        after = retained_evidence(target)
        require(after == before, "database or restore evidence changed")
        require_candidate(revision)
        report_revision(target, after)
        replacement = CACHE / "revision-switch-selection"
        publish_checkpoint(replacement, revision)
        replacement.replace(CACHE / "selected-source")
        pending.replace(CACHE / "revision-switch-last")
        publish_checkpoint(READY, revision, 0o444)


def publish_checkpoint(path, text, mode=0o600):
    with NamedTemporaryFile(mode="w", dir=path.parent) as staged:
        staged.write(text)
        staged.flush()
        os.fchmod(staged.fileno(), mode)
        os.link(staged.name, path)


def keep_checkpoint(path, text):
    if os.path.lexists(path):
        require(read_checkpoint(path) == text, "verified enrollment checkpoint differs")
    else:
        publish_checkpoint(path, text)


def verify_database(bound):
    identity = database_checkpoint()
    require(identity == database_identity(bound), "verified database identity differs")
    return identity


def stopped_storage_identity(bound):
    data = PRIVATE / "db"
    require(data.is_dir() and data.resolve(strict=True) == data, "retained database bind is missing or changed")
    target = "/var/lib/mysql"
    program = 'test -d "$1/$2" && test ! -L "$1/$2" && stat -c "%d:%i" "$1" "$1/$2"'
    observed = bound.docker(
        "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "NET_RAW",
        "--security-opt", "no-new-privileges:true", "--log-driver", "none", "--user", "0:0",
        "--mount", f"type=bind,source={data},target={target},readonly,bind-propagation=rprivate,bind-recursive=readonly",
        "--entrypoint", "/bin/sh", DB_IMAGE, "-ec", program, "stat", target, DATABASE,
    ).decode().splitlines()
    require(len(observed) == 2 and all(re.fullmatch(r"[0-9]+:[0-9]+", item) for item in observed),
            "retained database storage identity is unavailable")
    return tuple(observed)


def reference_storage_identity(bound, identity):
    container, schema = identity.splitlines()
    root = bound.docker("exec", container, "stat", "-c", "%d:%i", "/var/lib/mysql").decode().strip()
    require(stopped_storage_identity(bound) == (root, schema) and verify_database(bound) == identity,
            "verified database storage identity differs")
    return root


def record_reference_storage(bound):
    require(REFERENCE, "storage enrollment requires the dedicated reference project")
    bound.readback()
    root = reference_storage_identity(bound, verify_database(bound))
    publish_checkpoint(CACHE / "retained-datadir", root)
    print("Reference datadir recorded against the original live database and schema identity")


def arm(bound):
    bound.readback()
    approved = RESTORE / "isolation-approved"
    datadir = CACHE / "retained-datadir"
    legacy_partial = REFERENCE and os.path.lexists(approved) and not os.path.lexists(datadir)
    require((CACHE / "canary-complete").read_text() == CANDIDATE and not os.path.lexists(READY)
            and (legacy_partial or not os.path.lexists(approved))
            and not any(os.path.lexists(RESTORE / name) for name in
                        ("restore-attempted", "import-complete", "comparison-complete")),
            "closed unarmed state with canary evidence is required")
    identity = database_identity(bound)
    hostname, = bound.sql("SELECT @@hostname;", container=identity.splitlines()[0])
    require(re.fullmatch(r"[a-f0-9]{12}", hostname) and database_identity(bound) == identity, "invalid DB identity")
    database = CACHE / "retained-db"
    if REFERENCE:
        if legacy_partial:
            require(database_checkpoint() == identity and read_checkpoint(approved) == hostname,
                    "verified enrollment checkpoint differs")
            approved.unlink()
        require(not os.path.lexists(datadir) or os.path.lexists(database), "database enrollment checkpoint is missing")
        keep_checkpoint(database, identity)
        keep_checkpoint(datadir, reference_storage_identity(bound, identity))
    else:
        publish_checkpoint(database, identity)
    # Publish approval only after the reference storage records are in place.
    publish_checkpoint(approved, hostname)
    print("Operator isolation checkpoint recorded")


def activate(bound):
    require(not RETAINED_PREPARED, "retained prepared setup cannot replay activation")
    require((RESTORE / "comparison-complete").is_file()
            and (CACHE / "archive-counts-complete").read_text() == CANDIDATE
            and not os.path.lexists(READY), "restore comparison is required")
    bound.readback()
    verify_database(bound)
    require(bound.sql("SELECT @@hostname;") == [(RESTORE / "isolation-approved").read_text()],
            "approved restore server changed")
    require(bound.sql("SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' AND "
                      "config_name='plus_version' AND config_value='2.3.39.0'; "
                      "SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' AND "
                      "config_name='pk_maintenance_mode' AND config_value NOT IN ('','0');") == ["1", "0"],
            "application version or maintenance state requires review")
    cron = [path.name.removesuffix("_crontask.class.php")
            for path in (bound.source / "core/cronjobs").glob("*_crontask.class.php")]
    require(cron and all(re.fullmatch(r"[a-z0-9_]+", name) for name in cron), "unknown system cron task")
    selected = ",".join(f"'{name}'" for name in sorted(cron))
    require(bound.sql(f"SELECT COUNT(*) FROM eqdkp10_cronjobs WHERE id IN ({selected});") == [str(len(cron))],
            "a system task could register itself during the first request")
    values = ", ".join(f"('{key}','core','{value}')" for key, value in settings().items()) + ",('mode','pdc','none')"
    if PREPARED_ACCOUNTS:
        cleanup_prepared_archive(bound)
        hide_external_widgets(bound)
        accounts = ""
    else:
        hide_external_widgets(bound)
        retire_api_credentials(bound)
        accounts = ("UPDATE eqdkp10_users SET user_password='clone-disabled',user_login_key=NULL,"
                    "user_email_confirmkey=NULL,auth_account=''; DELETE FROM eqdkp10_sessions; ")
    bound.sql(
        "UPDATE eqdkp10_cronjobs SET active=0, extern=0, ajax=0; " + accounts +
        "INSERT INTO eqdkp10_config (config_name,config_plugin,config_value) VALUES " + values +
        " ON DUPLICATE KEY UPDATE config_value=VALUES(config_value); "
        "DROP USER 'portal_import'@'%'; "
        "GRANT DROP ON portaldev.eqdkp10_logs TO 'portal_app'@'%'; "
        "GRANT DROP ON portaldev.eqdkp10_raidlogimport_cache TO 'portal_app'@'%';"
    )
    safe_state(bound)
    verify_database(bound)
    if PREPARED_ACCOUNTS:
        verify_prepared_startup(bound)
        verify_prepared_layouts(bound)
    publish_checkpoint(CACHE / "safe-settings-complete", CANDIDATE)
    publish_checkpoint(READY, CANDIDATE, 0o444)
    print("Safe portal configuration verified")


def verify_closed_runtime(bound):
    require(not os.path.lexists(READY) and (CACHE / "safe-settings-complete").read_text() == CANDIDATE,
            "closed state with verified safe configuration is required")
    bound.readback()
    if SWITCH_ENABLED:
        verify_document_links(document_sources(bound.revision))
    verify_database(bound)
    if PREPARED_ACCOUNTS:
        verify_prepared_layouts(bound)
    safe_state(bound)
    verify_database(bound)


def verify_reopen(bound):
    if RETAINED_PREPARED:
        verify_prepared_release()
    verify_closed_runtime(bound)


def reopen(bound):
    revision = selected_source()
    if SWITCH_ENABLED:
        require_selection(bound.revision)
    verify_reopen(bound)
    publish_checkpoint(READY, revision, 0o444)


def run_restore(bound, verb, worker, lock):
    require(not os.path.lexists(READY), "restore requires closed Portal readiness")
    identity = verify_database(bound)
    container = identity.splitlines()[0]
    bound.readback()
    if REFERENCE:
        root = read_storage_checkpoint("retained-datadir", r"[0-9]+:[0-9]+")
        require(reference_storage_identity(bound, identity) == root, "verified database storage identity differs")
    db = bound.resources().get("db", {})
    require(db.get("Id") == container, "verified database identity differs")
    address = str(IPv4Address(db["NetworkSettings"]["Networks"][MODEL + "_db"]["IPAddress"]))
    hostname, = bound.sql("SELECT @@hostname;", container=container)
    require(re.fullmatch(r"[a-f0-9]{12}", hostname) and read_checkpoint(RESTORE / "isolation-approved") == hostname,
            "approved restore server changed")
    if verb == "verify-restore":
        require(not os.path.lexists(CACHE / "archive-counts-complete"), "archive readback already recorded")
    source = resolve_input(PROJECT / "database", ARCHIVE_HASH)
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        observed = os.fstat(stream.fileno())
        require(stat.S_ISREG(observed.st_mode) and observed.st_uid == os.geteuid()
                and stat.S_IMODE(observed.st_mode) == 0o600, "archive file owner, type or mode changed")
        require(verify_database(bound) == identity, "verified database identity differs before worker")
        require(worker(stream, address, hostname, lock) == 0, "restore worker failed")
    require(verify_database(bound) == identity, "verified database identity differs after worker")
    require((RESTORE / "restore-attempted").is_file(), "restore attempt checkpoint is missing")
    if verb == "restore":
        write(RESTORE / "import-complete", "")
        print("Restore stream completed on the verified database")
    else:
        verify_archived_counts(bound, container, hostname)
        if PREPARED_ACCOUNTS:
            baseline = account_rows_digest(bound, container)
            publish_checkpoint(CACHE / "prepared-accounts-original", baseline)
        require(verify_database(bound) == identity, "verified database identity differs after archive readback")
        write(CACHE / "archive-counts-complete", CANDIDATE)
        write(RESTORE / "comparison-complete", "")
        print("Restore verified: exact table set, row counts and read-only archive predicates matched")


def restore_snapshot(verb, worker):
    require(not RETAINED_PREPARED, "retained prepared setup cannot replay restore")
    require(verb in {"restore", "verify-restore"}, "unsupported restore action")
    require_candidate()
    require_owned()
    bound = Bound()
    with bound.lifecycle(PROJECT) as lock:
        try:
            require_owned()
            run_restore(bound, verb, worker, lock)
        except Rejected:
            raise
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, http.client.HTTPException) as error:
            raise Rejected("restore owner gate failed: state, bound command or readback error") from error


def verified_raid_export():
    require(READY.is_file() and READY.read_text() == selected_source(), "Portal must be released before staging the raid export")
    source = resolve_input(PROJECT / "docs", RAID_HASH)
    target = PRIVATE / "approved-raid.xml"
    if not os.path.lexists(target):
        with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream, \
                NamedTemporaryFile(dir=PRIVATE) as staged:
            require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "raid export type changed")
            shutil.copyfileobj(stream, staged)
            staged.flush()
            staged.seek(0)
            require(hashlib.file_digest(staged, "sha256").hexdigest() == RAID_HASH, "raid export checksum changed")
            os.fchmod(staged.fileno(), 0o400)
            os.link(staged.name, target)
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and stat.S_IMODE(info.st_mode) == 0o400, "private raid export copy changed")
        require(hashlib.file_digest(stream, "sha256").hexdigest() == RAID_HASH, "private raid export checksum mismatch")
    print("Unique approved raid export and exact private input bytes verified")


def verify_archived_counts(bound, container, hostname):
    cleanup = (PROJECT / "database/delete-archivierte.sql").read_text()
    predicates = re.findall(r"^DELETE FROM (eqdkp10_\w+) WHERE (\w+) IN \(([0-9, ]+)\);$", cleanup, re.M)
    require([(table, column) for table, column, _ in predicates]
            == [("eqdkp10_styles", "style_id"), ("eqdkp10_portal", "id")],
            "unexpected archive cleanup predicates")
    sql = " ".join(f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({ids});"
                   for table, column, ids in predicates)
    target = "SELECT CONCAT(DATABASE(),':',@@hostname); "
    require(bound.sql(target + sql + target, container=container) == [f"{DATABASE}:{hostname}", "8", "4",
                                                                     f"{DATABASE}:{hostname}"],
            "verified archive database or row counts differ")


def fingerprint_query(bound, container, table, *, omit=None, where=""):
    names = bound.sql("SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                      f"WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='{table}' ORDER BY ORDINAL_POSITION;",
                      container=container)
    require(names and all(re.fullmatch(r"[a-z0-9_]+", name) for name in names),
            "protected table schema did not verify")
    if omit:
        require(omit in names, "expected sign-in field is missing")
        names.remove(omit)
    values = ",".join(f"HEX(CAST(`{name}` AS BINARY))" for name in names)
    return names, f"SELECT SHA2(JSON_ARRAY({values}),256) AS fingerprint FROM `{table}` {where}"


def row_fingerprints(bound, container, table, *, omit=None, where=""):
    names, query = fingerprint_query(bound, container, table, omit=omit, where=where)
    rows = bound.sql(query + " ORDER BY BINARY fingerprint;", container=container)
    require(all(re.fullmatch(r"[a-f0-9]{64}", row) for row in rows), "protected row readback failed")
    return [table, names, rows]


def account_config_query(without_remembered):
    protected_config = API_KEYS + (",'auth_method','login_method'" if without_remembered else "")
    return ("SELECT SHA2(JSON_ARRAY(config_name,HEX(config_value)),256) FROM eqdkp10_config "
            f"WHERE config_plugin='core' AND config_name IN ({protected_config}) ORDER BY BINARY config_name")


def digest_account_rows(rows, keys):
    digest = hashlib.sha256()
    for table_rows in rows:
        digest.update(json.dumps(table_rows).encode())
    require(all(re.fullmatch(r"[a-f0-9]{64}", key) for key in keys), "protected API configuration readback failed")
    digest.update(json.dumps(keys).encode())
    return digest.hexdigest()


def account_rows_digest(bound, container, *, without_remembered=False):
    rows = (row_fingerprints(bound, container, table,
                             omit="user_login_key" if without_remembered and table == "eqdkp10_users" else None)
            for table in ACCOUNT_TABLES)
    return digest_account_rows(rows, bound.sql(account_config_query(without_remembered) + ";", container=container))


def verify_original_accounts(bound):
    identity = verify_database(bound)
    container = identity.splitlines()[0]
    original = read_storage_checkpoint("prepared-accounts-original", r"[a-f0-9]{64}")
    require(account_rows_digest(bound, container) == original and verify_database(bound) == identity,
            "imported account or permission rows changed")
    return identity, original


def verify_global_factor_setting(bound):
    require(bound.sql("SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' "
                      "AND config_name='login_method' AND REPLACE(config_value,CHAR(92),'') LIKE '%twofactor%';") == ["0"],
            "pinned global factor setting differs")


def verify_original_auth_settings(bound, expected):
    names = {name: None if value == "NULL" else value
             for name, value in (row.split("\t", 1) for row in bound.sql(
                 "SELECT config_name,COALESCE(HEX(config_value),'NULL') FROM eqdkp10_config "
                 "WHERE config_plugin='core' AND (config_name IN ('auth_method','login_method') "
                 "OR LOWER(config_name) LIKE '%twofactor%');"))}
    for name in ("auth_method", "login_method"):
        require((name in names, names.get(name)) == (name in expected, expected.get(name)),
                f"pinned original {name} presence or value differs")
        names.pop(name, None)
    require(names == {name: value for name, value in expected.items() if "twofactor" in name.lower()},
            "pinned original factor setting presence or value differs")
    verify_global_factor_setting(bound)


SIGNIN_PENDING = "prepared-signin-retiring"
SIGNIN_KEYS = "user_login_key IS NOT NULL AND BINARY user_login_key<>''"
SIGNIN_TABLES = (*ACCOUNT_TABLES, "eqdkp10_config", "eqdkp10_styles", "eqdkp10_portal",
                 "eqdkp10_portal_layouts", "eqdkp10_sessions")
SIGNIN_ENGINES = ("(SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() "
                  f"AND TABLE_NAME IN ({','.join(repr(table) for table in SIGNIN_TABLES)}) AND ENGINE='InnoDB')"
                  f"={len(SIGNIN_TABLES)}")
SIGNIN_TRANSACTION = ("SET SESSION group_concat_max_len=16777216; "
                      "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE; START TRANSACTION; ")


def session_rows_digest(bound, container, where=""):
    rows = row_fingerprints(bound, container, "eqdkp10_sessions", where=where)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def verify_prepared_cleanup_totals(bound):
    require(bound.sql("SELECT COUNT(*) FROM eqdkp10_styles WHERE style_id=16; "
                      "SELECT COUNT(*) FROM eqdkp10_styles; SELECT COUNT(*) FROM eqdkp10_portal; "
                      "SELECT COUNT(*) FROM eqdkp10_portal WHERE id IN (34,42,47,65); "
                      "SELECT COUNT(*) FROM eqdkp10_users u LEFT JOIN eqdkp10_styles s ON s.style_id=u.user_style "
                      "WHERE s.style_id IS NULL;") == ["1", "1", "19", "0", "0"],
            "prepared cleanup counts or deletion references differ")


def plan_signin_retirement(bound, selector, imported_count):
    require(RETAINED_PREPARED and PREPARED_ACCOUNTS and not os.path.lexists(READY),
            "sign-in retirement requires the closed retained comparison")
    require(not os.path.lexists(CACHE / SIGNIN_PENDING) and not os.path.lexists(signin_pair_receipt()),
            "sign-in retirement already attempted")
    retained_evidence(bound)
    original = verify_prepared_receipts(bound)
    identity, measured = verify_original_accounts(bound)
    require(measured == original and (CACHE / "safe-settings-complete").read_text() == CANDIDATE,
            "verified prepared startup is required")
    bound.readback()
    verify_safe_settings(bound)
    verify_prepared_layouts(bound)
    verify_global_factor_setting(bound)
    container = identity.splitlines()[0]
    verify_prepared_cleanup_totals(bound)
    require(bound.sql(f"SELECT {SIGNIN_ENGINES};", container=container) == ["1"],
            "sign-in retirement requires transactional tables")
    require(bound.sql(f"SELECT COUNT(*) FROM eqdkp10_sessions WHERE {selector};", container=container)
            == [str(imported_count)], "imported sessions do not match the pinned original")
    return (identity, original, *signin_preimage(bound, container, selector, original))


def recover_signin_retirement(bound, selector):
    require(RETAINED_PREPARED and not os.path.lexists(READY), "sign-in retirement requires closed readiness")
    identity, original, protected, local_sessions, snapshots = json.loads(read_checkpoint(CACHE / SIGNIN_PENDING))
    require(verify_database(bound) == identity and verify_prepared_receipts(bound) == original,
            "sign-in retirement target or original evidence changed")
    container = identity.splitlines()[0]
    require(account_rows_digest(bound, container, without_remembered=True) == protected,
            "protected account, factor or permission data changed")
    require(bound.sql(f"SELECT COUNT(*) FROM eqdkp10_users WHERE {SIGNIN_KEYS}; "
                      f"SELECT COUNT(*) FROM eqdkp10_sessions WHERE {selector};", container=container) == ["0", "0"]
            and session_rows_digest(bound, container) == local_sessions,
            "retirement did not complete or unrelated sessions changed; keep readiness closed")
    queries = signin_queries(bound, container, selector)
    require(signin_readback(bound, container, (signin_snapshot(after) for _, after in queries))
            == [after for _, after in snapshots], "committed sign-in snapshot differs")
    verify_prepared_layouts(bound)
    verify_global_factor_setting(bound)
    verify_prepared_cleanup_totals(bound)
    return [identity, original, protected]


def signin_snapshot(projection):
    names, query = projection
    columns = ":".join(names) + ":"
    return (f"(SELECT IF(OCTET_LENGTH(bytes)=64*rows_seen,SHA2(CONCAT('{columns}',bytes),256),NULL) FROM "
            "(SELECT COALESCE(GROUP_CONCAT(fingerprint ORDER BY BINARY fingerprint SEPARATOR ''),'') AS bytes,"
            f"COUNT(*) AS rows_seen FROM ({query}) AS fingerprints) AS packed)")


def signin_queries(bound, container, selector):
    queries = []
    for table in SIGNIN_TABLES:
        before = fingerprint_query(bound, container, table)
        after = before
        if table == "eqdkp10_users":
            after = fingerprint_query(bound, container, table, omit="user_login_key")
        elif table == "eqdkp10_sessions":
            after = (before[0], before[1] + f" WHERE ({selector}) IS NOT TRUE")
        queries.append((before, after))
    return queries


def signin_readback(bound, container, queries):
    rows = bound.sql(SIGNIN_TRANSACTION + " ".join(f"SELECT {query};" for query in queries) + " COMMIT;",
                     container=container)
    require(all(re.fullmatch(r"[a-f0-9]{64}", row) for row in rows), "sign-in snapshot did not verify")
    return rows


def signin_preimage(bound, container, selector, original):
    queries = signin_queries(bound, container, selector)
    selects = [query + " ORDER BY BINARY fingerprint" for pair in queries for _, query in pair]
    selects += [account_config_query(False), account_config_query(True)]
    # Collect the legacy receipt inputs and the native preimage in the same consistent read.
    rows = bound.sql(SIGNIN_TRANSACTION + " ".join(query + "; SELECT 'end';" for query in selects) + " COMMIT;",
                     container=container)
    groups = [[]]
    for row in rows:
        if row == "end":
            groups.append([])
        else:
            require(re.fullmatch(r"[a-f0-9]{64}", row), "sign-in snapshot did not verify")
            groups[-1].append(row)
    require(len(groups) == len(selects) + 1 and not groups[-1], "sign-in snapshot shape differs")
    before_rows = [[table, before[0], groups[2*i]]
                   for i, (table, (before, _)) in enumerate(zip(SIGNIN_TABLES, queries, strict=True))]
    after_rows = [[table, after[0], groups[2*i+1]]
                  for i, (table, (_, after)) in enumerate(zip(SIGNIN_TABLES, queries, strict=True))]
    account_count = len(ACCOUNT_TABLES)
    require(digest_account_rows(before_rows[:account_count], groups[-3]) == original,
            "admitted original account or permission rows changed")
    protected = digest_account_rows(after_rows[:account_count], groups[-2])
    local_sessions = hashlib.sha256(json.dumps(after_rows[-1]).encode()).hexdigest()

    def fingerprint(rows):
        _, names, hashes = rows
        data = ":".join(names) + ":" + "".join(hashes)
        return hashlib.sha256(data.encode()).hexdigest()

    return protected, local_sessions, [(fingerprint(before), fingerprint(after))
                                       for before, after in zip(before_rows, after_rows, strict=True)]


def retire_prepared_signin(bound, selector, imported_count, before):
    require(RETAINED_PREPARED and not os.path.lexists(READY), "sign-in retirement requires closed readiness")
    identity, _, _, _, snapshots = before
    require(verify_database(bound) == identity, "sign-in retirement target changed")
    container = identity.splitlines()[0]
    hostname = read_checkpoint(RESTORE / "isolation-approved")
    require(re.fullmatch(r"[a-f0-9]{12}", hostname), "invalid enrolled sign-in server")
    queries = signin_queries(bound, container, selector)
    require(all(re.fullmatch(r"[a-f0-9]{64}", value) for pair in snapshots for value in pair),
            "planned sign-in snapshot differs")
    admitted = " AND ".join(f"{signin_snapshot(initial)}='{expected}'"
                            for (initial, _), (expected, _) in zip(queries, snapshots, strict=True))
    # After deleting the admitted imports, the full session table must be the planned other-session set.
    queries[-1] = (queries[-1][0], queries[-1][0])
    unchanged = " AND ".join(f"{signin_snapshot(after)}='{expected}'"
                             for (_, after), (_, expected) in zip(queries, snapshots, strict=True))
    guard = (f"BINARY DATABASE()='{DATABASE}' AND BINARY @@hostname='{hostname}' "
             "AND BINARY CURRENT_USER()='root@localhost' AND @@global.event_scheduler='OFF'")
    publish_checkpoint(CACHE / SIGNIN_PENDING, json.dumps(before))
    results = bound.sql(
        f"SET @signin_gate=IF({guard},'DO 0','invalid sign-in retirement target'); "
        "PREPARE signin_gate FROM @signin_gate; EXECUTE signin_gate; DEALLOCATE PREPARE signin_gate; "
        + SIGNIN_TRANSACTION +
        f"SET @signin_match=IF({admitted},1,0); "
        f"SET @signin_admission=IF(@signin_match=1 AND {SIGNIN_ENGINES} AND "
        f"(SELECT COUNT(*) FROM eqdkp10_sessions WHERE {selector})={imported_count},"
        "'DO 0','invalid sign-in retirement preimage'); "
        "PREPARE signin_admission FROM @signin_admission; EXECUTE signin_admission; DEALLOCATE PREPARE signin_admission; "
        f"SET @original_keys=(SELECT COUNT(*) FROM eqdkp10_users WHERE {SIGNIN_KEYS}); "
        f"UPDATE eqdkp10_users SET user_login_key='' WHERE {SIGNIN_KEYS}; SET @retired_keys=ROW_COUNT(); "
        f"DELETE FROM eqdkp10_sessions WHERE {selector}; SET @retired_sessions=ROW_COUNT(); "
        f"SET @signin_result=IF(@retired_keys=@original_keys AND @retired_sessions={imported_count} "
        f"AND (SELECT COUNT(*) FROM eqdkp10_users WHERE {SIGNIN_KEYS})=0 AND {unchanged},"
        "'DO 0','invalid sign-in retirement result'); "
        "PREPARE signin_result FROM @signin_result; EXECUTE signin_result; DEALLOCATE PREPARE signin_result; "
        "SELECT @retired_keys,@retired_sessions; "
        "COMMIT;", container=container)
    require(len(results) == 1 and re.fullmatch(rf"[0-9]+\t{imported_count}", results[0]),
            "sign-in retirement counts differ")
    proof = recover_signin_retirement(bound, selector)
    keys, sessions = results[0].split("\t")
    print(f"{PORT}: retired remembered-login fields ({keys}) and imported sessions ({sessions}); other protected rows matched")
    return proof


def verify_prepared_layouts(bound):
    modules = bound.sql("SELECT id FROM eqdkp10_portal WHERE id NOT IN (34,42,47,65);")
    layouts = bound.sql("SELECT id,HEX(modules) FROM eqdkp10_portal_layouts ORDER BY id;")
    readback = """
[$modules, $layouts] = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
$available = array_fill_keys($modules, true);
$dangling = [];
foreach ($layouts as [$layout, $serialized]) {
    $blocks = unserialize(hex2bin($serialized), ['allowed_classes' => false]);
    if (!is_array($blocks)) exit(2);
    foreach ($blocks as $block => $slots) {
        if (!is_array($slots)) exit(2);
        foreach ($slots as $slot => $id) {
            if (!is_int($id) && (!is_string($id) || !preg_match('/^[0-9]+$/D', $id))) exit(2);
            if (!isset($available[(int)$id])) $dangling[] = [(int)$layout, $block, $slot, (int)$id];
        }
    }
}
echo json_encode($dangling, JSON_THROW_ON_ERROR);
"""
    data = json.dumps([modules, [row.split("\t", 1) for row in layouts]]).encode()
    dangling = bound.dc("exec", "-T", "app", "php", "-n", "-r", readback, data=data)
    # This is the sole missing module occurrence in the pinned original Portal layouts.
    require(json.loads(dangling) == [[3, "middle", 0, 63]], "prepared layout references differ")


def cleanup_session_gate(hostname):
    require(re.fullmatch(r"[a-f0-9]{12}", hostname), "invalid approved cleanup server")
    target = (f"BINARY DATABASE()='{DATABASE}' AND BINARY @@hostname='{hostname}' "
              "AND BINARY CURRENT_USER()='root@localhost' AND @@global.event_scheduler='OFF'")
    original_counts = ("(SELECT COUNT(*) FROM eqdkp10_styles)=9 AND (SELECT COUNT(*) FROM eqdkp10_portal)=23 AND "
                       "(SELECT COUNT(*) FROM eqdkp10_styles WHERE style_id=16)=1")
    return (f"SET @cleanup_gate=IF({target} AND {original_counts},'DO 0','invalid cleanup target'); "
            "PREPARE cleanup_gate FROM @cleanup_gate; EXECUTE cleanup_gate; DEALLOCATE PREPARE cleanup_gate;\n")


def cleanup_prepared_archive(bound):
    require(PREPARED_ACCOUNTS and not os.path.lexists(READY), "prepared cleanup requires closed readiness")
    attempt = CACHE / "prepared-cleanup-attempted"
    require(not os.path.lexists(attempt), "prepared cleanup was already attempted")
    require(read_checkpoint(CACHE / "archive-counts-complete") == CANDIDATE
            and (RESTORE / "comparison-complete").is_file(), "verified original restore required before cleanup")
    path = PROJECT / "database/delete-archivierte.sql"
    require(path.resolve() == path and path.is_file(), "approved Portal cleanup is unavailable")
    cleanup = path.read_bytes()
    require(hashlib.sha256(cleanup).hexdigest() == CLEANUP_HASH, "approved Portal cleanup bytes changed")
    identity, original = verify_original_accounts(bound)
    container = identity.splitlines()[0]
    hostname = read_checkpoint(RESTORE / "isolation-approved")
    gate = cleanup_session_gate(hostname)
    verify_archived_counts(bound, container, hostname)
    verify_prepared_layouts(bound)
    publish_checkpoint(attempt, identity)
    expected = (
        "SELECT COUNT(*) FROM eqdkp10_styles WHERE style_id=16; "
        "SELECT COUNT(*) FROM eqdkp10_portal; "
        "SELECT COUNT(*) FROM eqdkp10_portal WHERE id IN (34,42,47,65); "
        "SELECT COUNT(*) FROM eqdkp10_portal_layouts WHERE modules REGEXP 'i:(34|42|47|65);'; "
        "SELECT COUNT(*) FROM eqdkp10_users u LEFT JOIN eqdkp10_styles s ON s.style_id=u.user_style "
        "WHERE s.style_id IS NULL; "
        "SELECT CONCAT(DATABASE(),':',@@hostname);"
    )
    results = bound.sql(gate + cleanup.decode() + "\n" + expected, container=container)
    require(len(results) == 10 and results[:2] == ["vorher\t9", "vorher\t23"]
            and results[3:] == ["1", "1", "19", "0", "0", "0", f"{DATABASE}:{hostname}"],
            "archived style, module or deletion-reference readback differs")
    require(verify_original_accounts(bound) == (identity, original), "prepared cleanup target changed")
    verify_prepared_layouts(bound)
    publish_checkpoint(CACHE / "prepared-accounts-cleanup", original)
    print("Portal cleanup removed 8 styles and 4 modules. Protected rows and references to deleted IDs verified")


def verify_prepared_startup(bound):
    identity, original = verify_original_accounts(bound)
    require(not os.path.lexists(READY), "prepared startup probe requires closed public readiness")
    cron = bound.sql(CRON_EXECUTION)
    require(cron, "cron readback is empty")
    probe = """
import http.client
from pathlib import Path
import sys
sys.path.insert(0, "/opt/project-dev/stressfrei")
from smoke import matches, MAX_BODY

flag = Path("/run/apache2/.stressfrei-startup-check")
owner = flag.parent.stat()
assert owner.st_uid == 0 and not owner.st_mode & 0o022
with flag.open("x"):
    pass
try:
    conn = http.client.HTTPConnection("127.0.0.1", 80, timeout=5)
    try:
        conn.request("GET", "/", headers={"Host": "127.0.0.1:" + sys.argv[1]})
        response = conn.getresponse()
        body = response.read(MAX_BODY + 1)
        assert matches(response.status, response.getheader("Location"), response.getheader("Content-Type", ""),
                       body, "") and b"</html>" in body.lower()
    finally:
        conn.close()
finally:
    flag.unlink()
"""
    bound.dc("exec", "-T", "app", "python3", "-BI", "-c", probe, str(PORT))
    require(verify_original_accounts(bound) == (identity, original), "prepared startup target changed")
    require(bound.sql(CRON_EXECUTION) == cron, "cron execution state changed")
    resolve_input(PROJECT / "database", ARCHIVE_HASH)
    publish_checkpoint(CACHE / "prepared-accounts-started", original)
    print("Normal guest startup preserved every protected row. Original Portal archive pin reverified")


def provision_importer(bound):
    require(not PREPARED_ACCOUNTS, "prepared account mode does not provision users")
    require(READY.is_file(), "Portal must be released before provisioning")
    destination = PRIVATE / "credentials/browser.json"
    require(not os.path.lexists(destination), "local importer already provisioned")
    permissions = "'a_raidlogimport_dkp','a_raid_upd'"
    require(bound.sql(f"SELECT COUNT(*) FROM eqdkp10_auth_options WHERE auth_value IN ({permissions});") == ["2"],
            "required Portal permissions are unavailable")
    username = "CloneImporter" + secrets.token_hex(4)
    password = secrets.token_hex(16)
    password_hash = hashlib.sha512((username + password).encode()).hexdigest() + ":" + username
    grants = bound.sql(
        "START TRANSACTION; "
        "INSERT INTO eqdkp10_users (username,user_password,user_email,auth_account,rules,exchange_key) "
        f"VALUES ('{username}','{password_hash}','','',1,{NEW_API_KEY}); "
        "INSERT INTO eqdkp10_auth_users (user_id,auth_id,auth_setting) "
        "SELECT LAST_INSERT_ID(),auth_id,'Y' FROM eqdkp10_auth_options "
        f"WHERE auth_value IN ({permissions}); SELECT ROW_COUNT(); COMMIT;"
    )
    require(grants == ["2"], "local importer permissions did not verify")
    write(destination, json.dumps({"username": username, "password": password}))
    print("Local importer provisioned with Portal import and raid-management permissions")


def provision_member(bound):
    require(not PREPARED_ACCOUNTS, "prepared account mode does not provision users")
    require(READY.is_file(), "Portal must be released before provisioning")
    destination = PRIVATE / "credentials/member.json"
    require(not os.path.lexists(destination), "local member already provisioned")
    verify_database(bound)
    group, = bound.sql(
        "SELECT groups_user_id FROM eqdkp10_groups_user WHERE groups_user_default=1;"
    )
    require(group.isdecimal() and int(group) > 2, "ordinary default Portal group did not verify")
    username = "CloneMember" + secrets.token_hex(4)
    password = secrets.token_hex(16)
    password_hash = hashlib.sha512((username + password).encode()).hexdigest() + ":" + username
    grants = bound.sql(
        "START TRANSACTION; "
        "INSERT INTO eqdkp10_users (username,user_password,user_email,auth_account,rules,exchange_key) "
        f"VALUES ('{username}','{password_hash}','','',1,{NEW_API_KEY}); "
        "INSERT INTO eqdkp10_groups_users (group_id,user_id) "
        f"VALUES ({int(group)},LAST_INSERT_ID()); SELECT ROW_COUNT(); COMMIT;"
    )
    require(grants == ["1"], "local member group did not verify")
    write(destination, json.dumps({"username": username, "password": password}))
    print("Local member provisioned in the ordinary default Portal group")


RAID_ROWS = (
    "SELECT raid_id, SHA2(JSON_ARRAY(event_id,raid_date,raid_note,raid_value,raid_apa_value,"
    "raid_added_by,raid_updated_by,raid_additional_data,raid_connected_attendance),256) "
    "FROM eqdkp10_raids ORDER BY raid_id;"
)
ATTENDEE_ROWS = "SELECT raid_id,member_id FROM eqdkp10_raid_attendees ORDER BY raid_id,member_id;"


def observe_attendance(bound, action):
    require(READY.is_file(), "Portal must be released for attendance readback")
    baseline = CACHE / "attendance-before.json"
    raids, attendees = (bound.sql(sql) for sql in (RAID_ROWS, ATTENDEE_ROWS))
    require(all(re.fullmatch(r"[0-9]+\t[a-f0-9]{64}", row) for row in raids)
            and all(re.fullmatch(r"[0-9]+\t[0-9]+", row) for row in attendees),
            "unexpected attendance readback")
    if action == "attendance-before":
        write(baseline, json.dumps([raids, attendees]))
        print("Private pre-import raid and attendance baseline recorded")
        return
    before_raids, before_attendees = json.loads(baseline.read_text())
    if action == "attendance-delta":
        unchanged = [raids, attendees] == [before_raids, before_attendees]
        print("Raid and attendance baseline unchanged" if unchanged else "Raid or attendance state differs from baseline")
        return
    preview = PRIVATE / "attendance-preview.json"
    require(preview.is_file() and preview.resolve() == preview and preview.stat().st_uid == os.geteuid()
            and stat.S_IMODE(preview.stat().st_mode) == 0o600, "private preview comparison input required")
    expected = json.loads(preview.read_text())
    raid_id, event_id, raid_date = (expected[key] for key in ("raid_id", "event_id", "raid_date"))
    require(all(type(value) is int and value > 0 for value in (raid_id, event_id, raid_date)),
            "invalid preview target")
    members = expected["members"]
    require(isinstance(members, list) and members and all(type(value) is int and value > 0 for value in members)
            and len(members) == len(set(members)), "invalid preview members")
    prefix = f"{raid_id}\t"
    require(not any(row.startswith(prefix) for row in before_raids)
            and [row for row in raids if not row.startswith(prefix)] == before_raids,
            "unrelated raids changed or the target raid already existed")
    require([row for row in attendees if not row.startswith(prefix)] == before_attendees,
            "unrelated attendance changed")
    target = bound.sql(f"SELECT event_id,raid_date FROM eqdkp10_raids WHERE raid_id={raid_id};")
    require(target == [f"{event_id}\t{raid_date}"], "stored target disagrees with preview")
    observed = [int(row.removeprefix(prefix)) for row in attendees if row.startswith(prefix)]
    require(sorted(observed) == sorted(members), "stored attendee set differs or contains duplicates")
    print("One new raid matched the selected event, time and preview attendees, with unrelated raids and attendance unchanged")


def observe_smoke(bound):
    require(READY.is_file() and (CACHE / "safe-settings-complete").is_file(), "portal is not released")
    bound.readback()
    safe_state(bound)
    before = bound.sql(CRON_EXECUTION)
    require(before, "cron readback is empty")
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        body = response.read(MAX_BODY + 1)
        require(matches(response.status, response.getheader("Location"), response.getheader("Content-Type", ""),
                        body, "") and b"</html>" in body.lower(), "expected Portal HTML response did not match")
    finally:
        connection.close()
    require(bound.sql(CRON_EXECUTION) == before, "cron execution state changed")
    print("Portal HTML verified over host loopback; cron state unchanged")


def gate_readback(bound):
    observe_smoke(bound)
    if PREPARED_ACCOUNTS:
        report_revision(bound, retained_evidence(bound))
        return
    identity = verify_database(bound)
    member = json.loads((PRIVATE / "credentials/member.json").read_text())["username"]
    require(re.fullmatch(r"CloneMember[0-9a-f]{8}", member), "unexpected local member")
    rows = bound.sql(
        "SELECT SHA2(JSON_ARRAY(c.id,c.text),256) FROM eqdkp10_comments c "
        "JOIN eqdkp10_users u ON c.userid=u.user_id AND c.attach_id=CAST(u.user_id AS CHAR) "
        f"WHERE u.username='{member}' AND c.page='userwall' ORDER BY c.id;"
    )
    require(all(re.fullmatch(r"[a-f0-9]{64}", row) for row in rows), "member wall readback failed")
    marker = hashlib.sha256("\n".join(rows).encode()).hexdigest()
    db = hashlib.sha256(identity.encode()).hexdigest()
    print(f"Gate port={PORT} source={bound.revision} database={db} member-wall={marker}")


def diagnostics(bound):
    require(READY.is_file(), "Portal must be released for served diagnostics")
    bound.readback()
    safe_state(bound)
    verify_database(bound)
    log = PRIVATE / "web/data" / DATA_FOLDER / "tmp/phase1-php-errors.log"
    before = log.stat() if log.exists() else None
    if before:
        require(log.resolve() == log and stat.S_ISREG(before.st_mode), "unexpected diagnostic log path")
    probe = """
import http.client
import os
from pathlib import Path
import sys
sys.path.insert(0, "/opt/project-dev/stressfrei")
from smoke import matches, MAX_BODY

flag = Path("/run/apache2/.stressfrei-diagnostics")
owner = flag.parent.stat()
assert owner.st_uid == 0 and not owner.st_mode & 0o022
conn = http.client.HTTPConnection("127.0.0.1", 80, timeout=5)
with flag.open("x"):
    pass
try:
    conn.request("GET", "/", headers={"Host": "127.0.0.1:" + sys.argv[1]})
    response = conn.getresponse()
    body = response.read(MAX_BODY + 1)
    assert matches(response.status, response.getheader("Location"), response.getheader("Content-Type", ""),
                   body, "") and b"</html>" in body.lower()
    assert b"Stressfrei served bootstrap self-test" not in body
    assert all("Stressfrei served bootstrap self-test" not in value for _, value in response.getheaders())
finally:
    conn.close()
    flag.unlink()
"""
    bound.dc("exec", "-T", "app", "python3", "-BI", "-c", probe, str(PORT))
    require(log.resolve() == log, "unexpected diagnostic log path")
    with log.open("rb") as stream:
        after = os.fstat(stream.fileno())
        require(stat.S_ISREG(after.st_mode) and
                (not before or (after.st_dev, after.st_ino) == (before.st_dev, before.st_ino)),
                "diagnostic log replaced during readback")
        stream.seek(before.st_size if before else 0)
        recent = stream.read(MAX_BODY + 1)
    require(len(recent) <= MAX_BODY, "diagnostic log readback exceeded its limit")
    for level in ("Warning", "Deprecated"):
        require(recent.count(f"PHP {level}:  Stressfrei served bootstrap self-test".encode()) == 1,
                "served post-bootstrap diagnostic did not match exactly once in the private log")
    print("Apache/PHP homepage HTTP 200; post-bootstrap warning and deprecation logged privately and absent from the response")


def require_no_listener():
    require(not listener_rows(), "an owned host TCP listener remains")


def verify_private_mounts():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        field = line.split()[4]
        mount = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field))
        require(not mount.is_relative_to(PRIVATE) and not mount.is_relative_to(CACHE),
                "unexpected private host mount")


def clear_mapped_data(bound, path, target, image):
    require(path.is_dir() and path.resolve() == path, "owned data bind changed")
    observed = path.stat()
    if observed.st_uid == os.geteuid() and stat.S_IMODE(observed.st_mode) == 0o700 and not any(path.iterdir()):
        print(f"Empty owned bind {target} needs no cleanup image")
        return
    # Container root maps to the launcher. Return the empty bind root to that owner.
    program = 'find "$1" -xdev -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +; chown 0:0 "$1"; chmod 0700 "$1"'
    bound.docker("run", "--rm", "--pull", "never", "--network", "none", "--read-only",
                 "--cap-drop", "NET_RAW", "--security-opt", "no-new-privileges:true", "--log-driver", "none",
                 "--label", f"com.docker.compose.project={MODEL}", "--user", "0:0",
                 "--mount", f"type=bind,source={path},target={target},bind-recursive=disabled",
                 "--entrypoint", "/bin/sh", image, "-ec", program, "cleanup", target)
    observed = path.stat()
    require(observed.st_uid == os.geteuid() and stat.S_IMODE(observed.st_mode) == 0o700
            and not any(path.iterdir()), "owned data bind is not empty and accessible after cleanup")


def require_no_owned_resources(bound):
    require(not bound.resources() and not bound.docker("network", "ls", "-q", "--filter",
            f"label=com.docker.compose.project={MODEL}").strip(), "owned engine resources remain")
    require_no_canary(bound, CANARY_OWNER)


def require_no_canary(bound, label):
    containers = bound.docker("ps", "-aq", "--filter", f"label={label}")
    networks = bound.docker("network", "ls", "-q", "--filter", f"label={label}")
    require(not containers.strip() and not networks.strip(), "owned canary resources remain")


def remove_owned_state():
    require_no_listener()
    shutil.rmtree(PRIVATE)
    shutil.rmtree(CACHE)
    require_no_listener()
    print("Owned project state and listener absent")


def teardown(bound):
    require(not READY.exists(), "close the portal before teardown")
    require(not any(item["State"]["Running"] for item in bound.resources().values()), "stop owned services first")
    require_no_listener()
    verify_private_mounts()
    clear_mapped_data(bound, PRIVATE / "db", "/var/lib/mysql", DB_IMAGE)
    data = PRIVATE / "web/data"
    if data.exists() or data.is_symlink():
        clear_mapped_data(bound, data, "/owned-data", PORTAL_IMAGE)
    bound.dc("down", "--timeout", "10")
    require_no_owned_resources(bound)
    remove_owned_state()
    resolve_input(PROJECT / "database", ARCHIVE_HASH)
    resolve_input(PROJECT / "docs", RAID_HASH)
    print("Both original input fingerprints verified after teardown")


def teardown_synthetic_remainder(bound, identities):
    require(len(identities) == 3, "expected the approved state, datadir and cache identities")
    db = PRIVATE / "db"
    for path, identity in zip((PRIVATE, db, CACHE), identities):
        require(path.is_dir() and path.resolve() == path, "retained state path changed")
        observed = path.stat()
        require(identity == f"{observed.st_dev}:{observed.st_ino}" and stat.S_IMODE(observed.st_mode) == 0o700,
                "retained state identity or mode changed")
    require(PRIVATE.stat().st_uid == CACHE.stat().st_uid == os.geteuid(), "retained state ownership changed")
    require(set(PRIVATE.iterdir()) == {db} and set(CACHE.iterdir()) == {CACHE / "mode"},
            "expected only the verified synthetic cleanup remainder")
    mode = CACHE / "mode"
    require(mode.is_file() and mode.resolve() == mode and mode.read_text() == "synthetic\n",
            "retained state is outside the synthetic cleanup scope")
    require_no_owned_resources(bound)
    require_no_listener()
    verify_private_mounts()
    clear_mapped_data(bound, db, "/var/lib/mysql", DB_IMAGE)
    remove_owned_state()


def reference_restore(bound, verb):
    def worker(stream, address, hostname, lock):
        action = "import" if verb == "restore" else "compare"
        bound.engine.verify()
        return subprocess.call(
            [*bound.compose, "run", "--rm", "--no-deps", "--pull", "never", "-T", "portal-tools",
             "timeout", "240", "python3", "-B", "/opt/project-dev/restore.py", action, address, hostname],
            env=bound.env, stdin=stream, pass_fds=(lock,),
        )

    restore_snapshot(verb, worker)


def start_reference(bound, *, restart=False):
    require(REFERENCE, "reference lifecycle requires the dedicated reference project")
    model = bound.inspect_model()
    bound.start_guard(PROJECT, MODEL, bound.source, model, state=PRIVATE)
    resources = bound.resources()
    if restart:
        verify_database(bound)
        safe_state(bound)
        require(READY.is_file() and set(resources) == {"portal", "app", "db"}, "reference is not released")
        READY.unlink()
        bound.dc("stop", "--timeout", "10", "portal", "app")
        require_no_listener()
        bound.dc("up", "-d", "--no-build", "--no-deps", "app", "portal")
        reopen(bound)
    else:
        require(not resources and not os.path.lexists(READY), "reference start requires a fresh project")
        require_no_listener()
        bound.dc("up", "-d", "--no-build", "--", "portal")


def resume_reference(bound, *, closed=False):
    require(REFERENCE, "reference lifecycle requires the dedicated reference project")
    require(not closed or RETAINED_PREPARED, "closed reference start requires the retained comparison")
    model = bound.inspect_model()
    bound.start_guard(PROJECT, MODEL, bound.source, model, state=PRIVATE)
    require(not os.path.lexists(READY) and (CACHE / "safe-settings-complete").read_text() == CANDIDATE,
            "closed state with verified safe configuration is required")
    resources = bound.resources()
    require(set(resources) == {"portal", "app", "db"} and not any(item["State"]["Running"] for item in resources.values()),
            "expected the existing stopped reference services")
    identity = database_checkpoint()
    container, schema = identity.splitlines()
    require(resources["db"]["Id"] == container, "verified database identity differs")
    require_no_listener()
    for name, item in resources.items():
        bound.verify_service(name, item, model, running=False)
    root = read_storage_checkpoint("retained-datadir", r"[0-9]+:[0-9]+")
    require(stopped_storage_identity(bound) == (root, schema), "verified database storage identity differs")
    print("Stopped reference mounts, listeners and stored datadir/schema identity verified before MariaDB start")
    bound.dc("start", "db")
    deadline = time.monotonic() + 40
    while bound.resources()["db"]["State"]["Health"]["Status"] != "healthy":
        require(time.monotonic() < deadline, "stopped reference database did not become healthy")
        time.sleep(1)
    require(verify_database(bound) == identity, "verified database identity differs")
    if closed:
        verify_prepared_receipts(bound)
    else:
        verify_account_setup(bound)
    current = bound.resources()
    require(current.keys() == resources.keys()
            and all(current[name]["Id"] == item["Id"] for name, item in resources.items()),
            "stopped reference services changed before application start")
    require_no_listener()
    for name in ("app", "portal"):
        bound.verify_service(name, current[name], model, running=False)
    bound.dc("start", "app", "portal")
    if closed:
        bound.readback()
    else:
        reopen(bound)


def select_retained_prepared(bound):
    require(RETAINED_PREPARED and SWITCH_ENABLED and not REFERENCE
            and bound.revision in {CANDIDATE, RETAINED_SELECTOR_140, RETAINED_SELECTOR_142, RETAINED_SELECTOR_144},
            "retained selection requires a verified development setup")
    require(not os.path.lexists(READY) and not os.path.lexists(CACHE / "revision-switch-last")
            and not os.path.lexists(CACHE / "revision-switch-pending"), "retained selection requires closed original state")
    require_no_listener()
    model = bound.inspect_model()
    resources = bound.resources()
    require(set(resources) == {"portal", "app", "db"}, "retained services differ")
    container, schema = database_checkpoint().splitlines()
    require(resources["db"]["Id"] == container, "retained database changed")
    for name, item in resources.items():
        bound.verify_service(name, item, model, running=False)
    require(stopped_storage_identity(bound)[1] == schema, "retained schema changed")
    prior = document_sources(bound.revision)
    require(prior == document_sources(INSTALL_REVISION), "retained document inventory changed")
    verify_document_links(prior)
    selection = CACHE / "prepared-retained-selection"
    publish_checkpoint(selection, INSTALL_REVISION)
    selection.replace(CACHE / "selected-source")
    print("Selected exact tooling candidate with retained development enrollment and closed readiness")


def main(action, operands):
    if RETAINED_PREPARED:
        require(action not in {"prepare", "arm", "restore", "verify-restore", "activate", "start-reference",
                              "teardown", "teardown-synthetic-remainder"},
                "retained prepared setup cannot create, restore or remove its enrolled state")
    startup = action in {"prepare", "binding-negative", "tools-only", "e1-images"}
    if SWITCH_ENABLED and action not in {"stop", "teardown"}:
        require(not os.path.lexists(CACHE / "revision-switch-pending"), "Portal revision switch requires scoped recovery")
        if action in {"arm", "restore", "verify-restore", "activate"} or (action == "isolation" and not RETAINED_PREPARED):
            require(selected_source() == CANDIDATE, "setup requires the original enrolled revision")
    if action not in {"stop", "teardown"}:
        require_candidate(CANDIDATE if startup else INSTALL_REVISION if action == "select-retained-prepared" else None)
    if action == "prepare":
        require(not operands, "unexpected operator arguments")
        prepare()
        return
    if action == "binding-negative":
        require(not operands, "unexpected operator arguments")
        binding_negative()
        return
    if action == "tools-only":
        require(not operands, "unexpected operator arguments")
        require(not any(path.exists() or path.is_symlink() for path in (PRIVATE, CACHE)),
                "unexpected Portal state in the portless tools usage")
        bound = Bound(CANDIDATE)
        require(not bound.resources(), "unexpected Portal project containers in the portless tools usage")
        require_no_canary(bound, CANARY_OWNER)
        require_no_listener()
        print("Portless tools usage verified: no Portal or DB containers, listener or test state")
        return
    if action == "e1-images":
        require(not operands, "unexpected operator arguments")
        build_images()
        return
    if action == "teardown-synthetic-remainder":
        teardown_synthetic_remainder(Bound(), operands)
        return
    require_owned()
    require(not operands, "unexpected operator arguments")
    if action == "raid-export":
        verified_raid_export()
        return
    if REFERENCE and action in {"restore", "verify-restore"}:
        reference_restore(Bound(), action)
        return
    if action in {"restore", "verify-restore"}:
        result = subprocess.run([INSTALL / "dev.sh", action], cwd=CHECKOUT, timeout=300)
        require(result.returncode == 0, "launcher restore gate failed")
        return
    bound = Bound()
    if action in {"arm", "activate", "stop", "reopen", "teardown", "start-reference", "restart-reference", "resume-reference",
                  "start-retained-reference", "select-retained-prepared",
                  "record-reference-storage", "diagnostics", "provision-member", "provision-importer"}:
        with bound.lifecycle(PROJECT):
            require_owned()
            if SWITCH_ENABLED and action not in {"stop", "teardown", "reopen", "select-retained-prepared"}:
                require_selection(bound.revision)
            operate(action, bound)
    else:
        operate(action, bound)


def operate(action, bound):
    if action in {"start-reference", "restart-reference"}:
        start_reference(bound, restart=action == "restart-reference")
    elif action == "resume-reference":
        resume_reference(bound)
    elif action == "start-retained-reference":
        resume_reference(bound, closed=True)
    elif action == "select-retained-prepared":
        select_retained_prepared(bound)
    elif action == "record-reference-storage":
        record_reference_storage(bound)
    elif action == "readback":
        bound.readback()
    elif action == "start-readback":
        require(not READY.exists(), "startup readback requires closed state")
        resources = bound.resources()
        for name, item in resources.items():
            report_live_ports(name, item)
        if "portal" not in resources:
            print("Portal container absent; requested and effective port bindings unavailable", flush=True)
        db = resources.get("db")
        require(db is not None, "no owned DB container for startup readback")
        state = db["State"]
        health = state.get("Health", {}).get("Status", "none")
        require(health in {"none", "starting", "healthy", "unhealthy"}, "unknown DB health state")
        require(type(state["ExitCode"]) is int and type(state["OOMKilled"]) is bool,
                "unexpected DB process state")
        print(f"DB exit {state['ExitCode']}; health {health}; OOM killed {state['OOMKilled']}")
    elif action == "before-start":
        bound.inspect_model()
        require(not READY.exists() and not any(item["State"]["Running"] for item in bound.resources().values()),
                "expected closed, stopped state before startup")
        require_no_listener()
        print("Resolved model, owned resources and preloaded images verified")
    elif action == "isolation":
        isolation(bound)
    elif action == "arm":
        arm(bound)
    elif action == "activate":
        activate(bound)
    elif action == "smoke":
        observe_smoke(bound)
    elif action == "gate-readback":
        gate_readback(bound)
    elif action == "diagnostics":
        diagnostics(bound)
    elif action == "provision-importer":
        verify_database(bound)
        provision_importer(bound)
    elif action == "provision-member":
        provision_member(bound)
    elif action in {"attendance-before", "attendance-after", "attendance-delta"}:
        observe_attendance(bound, action)
    elif action == "stop":
        bound.resources()
        READY.unlink(missing_ok=True)
        bound.dc("stop", "--timeout", "10", "portal", "app", "db")
        require(not any(item["State"]["Running"] for item in bound.resources().values()),
                "an owned service is still running")
    elif action == "reopen":
        reopen(bound)
    elif action == "teardown":
        teardown(bound)
    else:
        raise Rejected("unsupported operator action")


if __name__ == "__main__":
    os.umask(0o022)
    try:
        main(sys.argv[1], sys.argv[2:])
    except Rejected as error:
        print(f"Operator gate failed: {error}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError, http.client.HTTPException):
        print("Operator gate failed: state, bound command or readback error", file=sys.stderr)
        sys.exit(1)
