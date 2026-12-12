"""Stage, restore and release the owned PHP 7.4 Portal/SMF pair."""
import argparse
import base64
from contextlib import ExitStack
import fcntl
from html.parser import HTMLParser
import hashlib
import hmac
import http.client
import inspect
from io import BytesIO
from ipaddress import IPv4Network
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import time
from urllib.parse import urljoin, urlsplit

HERE = Path(__file__).resolve().parent
PROJECT = Path("/home/mariko/projects/stressfrei")
M0 = "ba8cec352da9e74d9f55138f51f781369a69f97a"
P0 = "462f8e2b15c680231141c5511dd2da9a4ee91a35"
CAPTURE = "088bc9d906e55e74362f37b69d718681dfb4879a"
RESERVED_PORTS = {18083, 18084, 18086}
SOURCE_EXCLUDED = (".github", "tools")
MUTABLE_WEB = ("eqdkp2/data", "forum/avatars", "forum/cache")
SOURCE_CONFIGS = ("config.php", "libraries/twitter/twitter.config.php", "data", "news")
TOOL_ASSETS = (
    "portal-smf-baseline",
    "helpers/stressfrei/restore.py",
    "toolkit/clone-contract.py",
    "toolkit/clone-lifecycle-contract.py",
)
DATADIR = "/var/lib/mysql"
DB_SOCKET = "/run/mysqld/mysqld.sock"
MAIL_SINK = "/usr/bin/tee /dev/null > /dev/null"
APACHE_SITE = "/etc/apache2/sites-enabled/000-default.conf"
APACHE_SITE_TARGET = "/etc/apache2/sites-available/000-default.conf"
PHP_INI = "/usr/local/etc/php/conf.d/zz-baseline.ini"
APP_PORTS = "/etc/apache2/ports.conf"
INGRESS_BINDS = {APACHE_SITE: ("apache.conf", False), "/opt/baseline": ("runtime", False)}
WEB_BINDS = {
    "ingress": INGRESS_BINDS,
    "app": INGRESS_BINDS | {
        PHP_INI: ("php.ini", False),
        APP_PORTS: ("app-ports.conf", False),
        "/var/www/html": ("web", False),
        "/var/www/html/eqdkp2/data": ("web/eqdkp2/data", True),
        "/var/www/html/forum/avatars": ("web/forum/avatars", True),
        "/var/www/html/forum/cache": ("web/forum/cache", True),
        "/var/www/forum-attachments": ("attachment-state", True),
    },
}
ARCHIVES = {
    "portaldb": ("stressfreisql6_2026-12-04_150830.sql.gz", "5174d1705407bc580066af16c01f0b77dbecce7cecee0c14bd038bfbf03e0b58", "eqdkp10_", 61),
    "forumdb": ("stressfreisql2_2026-12-04_155604.sql.gz", "3eb7f12e8d8e7d21d2e8aca64816e886ed2b4fdcd579069a9728288b71bf7bc8", "smf_", 63),
}
CAPTURES = {
    "smf-inventory-20261211.ymRGbBYb": "ce9d877f7f15d9e9483e93ffddb1e8c9ad86490f7701da24e07cc3963ba4d772",
    "smf-theme-settings.4I2ge2XN": "f1b8512114a91dafc11d511a520f712540abec4098480be9b0691f4518150909",
}
PROTECTED = {
    "portaldb": {"users", "groups_user", "groups_users", "auth_groups", "auth_users", "auth_options"},
    "forumdb": {"members", "membergroups", "permissions", "board_permissions", "boards"},
}
sys.path.insert(0, str(HERE.parent / "helpers/stressfrei"))
from restore import archive, row_count, scan, statements  # noqa: E402


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run(argv, data=None, *, env=None, operation=None):
    process = subprocess.run(argv, input=data, capture_output=True, env=env)
    require(process.returncode == 0, f"{operation or argv[0]} operation failed ({process.returncode})")
    return process.stdout


def git(checkout, *args, status=False):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    argv = ["git", "--no-replace-objects", "-C", str(checkout), *args]
    if status:
        return subprocess.run(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    return run(argv, env=env)


def select_source(checkout, revision):
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "source revision must be a full commit ID")
    require(checkout.is_absolute() and checkout.resolve() == checkout and checkout.is_dir()
            and checkout.stat().st_uid == os.geteuid(), "source checkout must be canonical and owner-controlled")
    require(git(checkout, "rev-parse", "--show-toplevel").decode().strip() == str(checkout),
            "source checkout must identify the Git root")
    require(git(checkout, "rev-parse", "--verify", "HEAD^{commit}").decode().strip() == revision,
            "source checkout HEAD differs from the selected commit")
    require(not git(checkout, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching"),
            "source checkout is dirty")
    require(all(line.startswith(b"H ") for line in git(checkout, "ls-files", "-v", "-z").split(b"\0") if line),
            "source checkout has hidden or unmerged paths")
    require(git(checkout, "merge-base", "--is-ancestor", M0, revision, status=True) == 0
            and P0.encode() not in git(checkout, "rev-list", revision).splitlines()
            and revision != CAPTURE, "source must be on the M0 reference line")
    require(not git(checkout, "ls-tree", revision, "--", *SOURCE_CONFIGS), "source contains local runtime inputs")


def export_tree(checkout, revision, destination, paths=()):
    tree = git(checkout, "ls-tree", "-rz", revision, "--", *paths)
    members = {}
    for entry in tree.rstrip(b"\0").split(b"\0"):
        meta, name = entry.split(b"\t", 1)
        mode, kind, blob = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), "source contains unsupported Git entries")
        members[os.fsdecode(name)] = blob.decode()
    archive = git(checkout, "archive", revision, "--", *paths)
    destination.mkdir()
    with tarfile.open(fileobj=BytesIO(archive)) as files:
        require(all(member.isdir() or member.isreg() for member in files.getmembers()),
                "source archive contains unsupported entries")
        files.extractall(destination, filter="data")
    actual = {}
    for path in destination.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            actual[path.relative_to(destination).as_posix()] = hashlib.sha1(
                f"blob {len(data)}\0".encode() + data).hexdigest()
    require(actual == members, "projected files differ from committed Git blobs")


def dc(*args, data=None):
    ENGINE.verify()
    return run(DOCKER + ["compose", "--env-file", "/dev/null", "-p", MODEL,
                         "-f", str(STATE / "compose.yaml"), *args],
               data, env=os.environ | {"BASELINE_PHP_IMAGE": IMAGE}, operation=f"Compose {args[0]}")


def private_json(name):
    path = STATE / name
    require(path.is_file() and path.resolve() == path and path.stat().st_uid == os.geteuid()
            and stat.S_IMODE(path.stat().st_mode) == 0o600, f"invalid private receipt: {name}")
    return json.loads(path.read_text())


def docker(*args, data=None):
    ENGINE.verify()
    return run(DOCKER + list(args), data, operation=f"engine {args[0]}")


STORAGE = ('test ! -L "$1" && test ! -L "$2" && test -d "$2" '
           '&& stat -c "%d:%i" "$1" "$2"')


def observe_target(db, *, allow_stopped=False):
    require(db in ARCHIVES, "unknown baseline database")
    container, details = service_details(db, include_stopped=allow_stopped)
    running = details["State"]["Running"]
    require((not running and allow_stopped) or details["State"].get("Health", {}).get("Status") == "healthy",
            "baseline database is unhealthy")
    require(not details["HostConfig"]["PortBindings"]
            and not any((details["NetworkSettings"]["Ports"] or {}).values())
            and set(details["NetworkSettings"]["Networks"]) == {f"{MODEL}_{db}"},
            "baseline database has an unexpected listener or network")
    mounts = {m["Destination"]: m for m in details["Mounts"]}
    require(len(details["Mounts"]) == len(mounts) == 2, "database has unexpected mounts")
    credentials = mounts.get("/run/secrets/local", {})
    require(credentials.get("Type") == "bind" and not credentials.get("RW", True)
            and credentials.get("Source") == str(STATE / "credentials" / db),
            "database credentials mount differs")
    mount = mounts.get(DATADIR, {})
    require(mount.get("Type") == "volume" and mount.get("RW") and mount.get("Name") == f"{MODEL}_{db}",
            "database volume mount differs")
    volume, = json.loads(docker("volume", "inspect", mount["Name"]))
    require(volume["Name"] == mount["Name"] and volume["Driver"] == "local"
            and volume["Mountpoint"] == mount["Source"]
            and volume["Labels"].get("com.docker.compose.project") == MODEL
            and volume["Labels"].get("com.docker.compose.volume") == db, "database volume ownership differs")
    require(docker("ps", "-aq", "--no-trunc", "--filter", f"volume={mount['Name']}").decode().splitlines() == [container],
            "database volume is shared")
    if running:
        arguments = ("exec", container, "sh")
    else:
        # Keep the private storage check independent of the stopped database process.
        arguments = ("run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "NET_RAW",
                     "--security-opt", "no-new-privileges:true", "--log-driver", "none",
                     "--mount", f"type=volume,source={mount['Name']},target={DATADIR},readonly",
                     "--entrypoint", "/bin/sh", IMAGE)
    storage = docker(*arguments, "-ec", STORAGE, "stat", DATADIR, f"{DATADIR}/{db}").decode().splitlines()
    require(len(storage) == 2 and all(re.fullmatch(r"[0-9]+:[0-9]+", path) for path in storage),
            "database storage identity unavailable")
    hostname = details["Config"]["Hostname"]
    require(hostname == container[:12], "database hostname differs from selected container")
    identity = dict(container=container, hostname=hostname, storage=storage,
                    volume=dict(name=volume["Name"], mountpoint=volume["Mountpoint"],
                                created=volume["CreatedAt"], driver=volume["Driver"]))
    return identity, running


def verified_target(db, *, allow_stopped=False):
    expected = private_json("db-admission.json")
    require(set(expected) == set(ARCHIVES), "database admission receipt differs")
    identity, running = observe_target(db, allow_stopped=allow_stopped)
    require(identity == expected[db], "selected database or storage identity changed")
    return identity, running


def session_gate(db, hostname, *, restoring=False, empty=False):
    require(db in ARCHIVES and re.fullmatch(r"[a-f0-9]{12}", hostname), "invalid database session target")
    principal = "baseline_import" if restoring else "root"
    condition = (f"BINARY DATABASE()='{db}' AND BINARY CURRENT_USER()='{principal}@localhost' "
                 f"AND BINARY @@hostname='{hostname}' AND BINARY @@datadir='{DATADIR}/' "
                 "AND @@global.event_scheduler='OFF'")
    if empty:
        condition += " AND NOT EXISTS (SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE())"
    # A failed PREPARE aborts this client batch before any archive statement executes.
    return (f"SET @baseline_gate=IF({condition},'DO 0','invalid baseline target'); "
            "PREPARE baseline_gate FROM @baseline_gate; EXECUTE baseline_gate; DEALLOCATE PREPARE baseline_gate;\n").encode()


def sql(db, query=None, data=None, *, restoring=False):
    target, _ = verified_target(db)
    gate = session_gate(db, target["hostname"], restoring=restoring, empty=restoring)
    client = "import.cnf" if restoring else "client.cnf"
    payload = (query.rstrip().removesuffix(";") + ";").encode() if query is not None else data
    program = STORAGE + (' >/dev/null && test "$(stat -c "%d:%i" "$1")" = "$3" '
                         '&& test "$(stat -c "%d:%i" "$2")" = "$4" && shift 4 && exec "$@"')
    return docker("exec", "-i", target["container"], "sh", "-ec", program, "database",
                  DATADIR, f"{DATADIR}/{db}", *target["storage"],
                  "mariadb", f"--defaults-extra-file=/run/secrets/local/{client}",
                  "--protocol=socket", f"--socket={DB_SOCKET}", "--batch", "--skip-column-names", "--binary-mode",
                  "--local-infile=0", "--skip-reconnect", "--skip-force", db,
                  data=gate + payload + b"\n" + session_gate(db, target["hostname"], restoring=restoring)).decode().splitlines()


def save(path, data, mode=0o600):
    if isinstance(data, str):
        data = data.encode()
    with path.open("xb") as file:
        os.fchmod(file.fileno(), mode)
        file.write(data)


def publish(path, data, mode=0o600):
    with TemporaryDirectory(prefix=".publish-", dir=path.parent) as directory:
        staged = Path(directory) / path.name
        save(staged, data, mode)
        os.link(staged, path)


def capture_digest(root, exclude=()):
    require(root.resolve() == root and root.is_dir(), "input directory is missing or redirected")
    paths = []
    for current, directories, files in os.walk(root):
        current = Path(current)
        directories[:] = [name for name in directories if (current / name).relative_to(root).as_posix() not in exclude]
        require(all(not (current / name).is_symlink() for name in directories), "input contains a redirected directory")
        paths.extend(current / name for name in files if (current / name).relative_to(root).as_posix() not in exclude)
    digest = hashlib.sha256()
    for path in sorted(paths):
        require(not path.is_symlink() and path.is_file(), "input contains an unsupported file")
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def verify_lint_source(root, revision, digest):
    require(re.fullmatch(r"[a-f0-9]{40}", revision) and re.fullmatch(r"[a-f0-9]{64}", digest),
            "invalid lint source selection")
    require(capture_digest(root) == digest, "staged lint source differs from the selected committed tree")
    print(f"Committed lint source verified at {revision}.", flush=True)


def read_archives():
    compressed = {}
    for db, (name, pin, _, _) in ARCHIVES.items():
        path = PROJECT / "database" / name
        require(path.resolve() == path and path.is_file(), "approved SQL archive is missing or redirected")
        with path.open("rb") as source:
            compressed[db] = archive(source, pin)
    return compressed


def stage_portal(destination, selection):
    checkout = Path(selection["checkout"])
    select_source(checkout, selection["revision"])
    source = STATE / "image-launcher/helpers/source"
    require(capture_digest(source) == selection["source_sha256"], "staged source differs from the selected tree")
    shutil.copytree(source, destination,
                    ignore=lambda path, _: SOURCE_EXCLUDED if Path(path) == source else ())
    require(capture_digest(destination) == capture_digest(source, SOURCE_EXCLUDED),
            "staged Portal bytes differ from selected source")
    print(f"Portal committed files verified at {selection['revision']}.", flush=True)


def php_string(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"



def stage_launcher(selection, tooling):
    install = PROJECT / "dev"
    launcher = STATE / "image-launcher"
    cache = STATE / "image-cache"
    helpers = launcher / "helpers"
    helpers.mkdir(parents=True)
    cache.mkdir()
    for name in ("dev.sh", "helpers/dev-runner.py", "helpers/run-in-tools.sh"):
        shutil.copy2(install / name, launcher / name)
    shutil.copyfile(HERE / "Dockerfile", launcher / "Dockerfile")
    save(launcher / "Dockerfile.dockerignore", "**\n")
    binding = json.loads((install / "dev.json").read_text())["engine"]
    work = STATE / "tools-work"
    work.mkdir()
    source = helpers / "source"
    export_tree(Path(selection["checkout"]), selection["revision"], source)
    selection["source_sha256"] = capture_digest(source)
    operator = helpers / "operator"
    export_tree(tooling, selection["tooling"], operator,
                tuple(f"tools/dev-environment/{path}" for path in TOOL_ASSETS))
    selection["operator_sha256"] = capture_digest(operator)
    selection["engine"] = hashlib.sha256((install / "dev.json").read_bytes()).hexdigest()
    prefix = "/opt/project-dev/operator/tools/dev-environment"
    lint = ["/bin/sh", f"{prefix}/portal-smf-baseline/lint.sh", selection["revision"], selection["source_sha256"]]
    controls = ["python3", "-B", "-E", f"{prefix}/toolkit/clone-contract.py", "--baseline"]
    save(launcher / "dev.json", json.dumps(dict(
        engine=binding, services=[], cache_dir=str(cache),
        checkouts={"work": {"host_path": str(work), "mount": "/workspace"}},
        commands={verb: [{"checkout": "work", "workdir": ".", "argv": argv}]
                  for verb, argv in {
                      "check": lint,
                      "check-controls": lint + ["controls"],
                      "test": controls,
                  }.items()},
    )))
    mounts = [
        dict(type="bind", source=str(source), target=target, read_only=read_only, bind={"create_host_path": False})
        for source, target, read_only in ((helpers, "/opt/project-dev", True), (cache, "/opt/project-cache", False), (work, "/workspace", False))
    ]
    tools = dict(image="${DEV_TOOLS_IMAGE:?Run dev.sh}", user="${DEV_TOOLS_USER:?Run dev.sh}",
                 environment={"HOME": "/opt/project-cache"}, volumes=mounts)
    tools["networks"] = ["default"]
    subnet = select_instance(selection["port"], selection["subnet"])[4]
    network = {"internal": True, "ipam": {"config": [{"subnet": str(subnet)}]}}
    save(launcher / "compose.yaml", json.dumps({"services": {"tools": tools}, "networks": {"default": network}}))
    save(STATE / "selection.json", json.dumps(selection, indent=2))
    print("Private image launcher and committed source staged.", flush=True)

def web_addresses():
    return str(SUBNETS[1].network_address + 2), str(SUBNETS[1].network_address + 3)


def app_ports_config():
    app, _ = web_addresses()
    return f"Listen 127.0.0.1:80\nListen {app}:80\n".encode()


def apache_config():
    app, ingress = web_addresses()
    return ((HERE / "apache.conf").read_bytes().replace(b"@HOST@", HOST.encode())
            .replace(b"@APP_WEB@", app.encode()).replace(b"@INGRESS_WEB_RE@", re.escape(ingress).encode()))


def compose_config():
    result = (HERE / "compose.yaml").read_text().replace("@PORT@", str(PORT)).replace("@REVISION@", REVISION)
    for index, subnet in enumerate(SUBNETS):
        result = result.replace(f"@SUBNET_{index}@", str(subnet))
    app, ingress = web_addresses()
    return result.replace("@APP_WEB@", app).replace("@INGRESS_WEB@", ingress).encode()


MEDIA_SUFFIXES = {".avif", ".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".mp4", ".png", ".webm", ".webp"}


def approved_media(manifest, pin):
    require(manifest is not None and pin is not None and re.fullmatch(r"[a-f0-9]{64}", pin),
            "owner-approved media manifest and SHA-256 are required")
    require(manifest.is_absolute() and manifest.resolve() == manifest and manifest.is_file()
            and manifest.stat().st_uid == os.geteuid() and stat.S_IMODE(manifest.stat().st_mode) == 0o600,
            "media manifest must be an owner-only canonical file")
    contents = manifest.read_bytes()
    require(hashlib.sha256(contents).hexdigest() == pin, "approved media manifest digest differs")
    inventory = json.loads(contents)
    require(isinstance(inventory, dict) and inventory, "approved media manifest has no files")
    projection = {}
    groups = set()
    for name, digest in inventory.items():
        relative = Path(name)
        parts = relative.parts
        require(not relative.is_absolute() and relative.as_posix() == name
                and all(part not in {".", "..", "cache", "tmp", "eqdkp"} and not part.startswith(".") for part in parts)
                and isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest),
                "invalid approved media entry")
        if len(parts) >= 2 and parts[0] == "news":
            group, destinations = "news", [Path("web/eqdkp2") / relative]
        elif len(parts) >= 4 and parts[0] == "data" and re.fullmatch(r"[a-f0-9]{32}", parts[1]) and parts[2] in {
            "files", "mediacenter",
        }:
            group = parts[2]
            destination = Path("web/eqdkp2/data")
            native = hashlib.md5(b"eqdkp10_portaldb").hexdigest()
            destinations = [destination / Path(*parts[1:]), destination / native / Path(*parts[2:])]
        elif len(parts) >= 3 and parts[:2] == ("forum", "avatars"):
            group, destinations = "avatars", [Path("web") / relative]
        elif len(parts) >= 3 and parts[:2] == ("forum", "attachments"):
            group, destinations = "attachments", [Path("attachment-state") / Path(*parts[2:])]
        else:
            raise ValueError("approved media entry is outside the supported roots")
        require(group == "attachments" or relative.suffix.lower() in MEDIA_SUFFIXES,
                "approved web media entry is outside the inert file types")
        groups.add(group)
        for destination in set(destinations):
            require(destination.as_posix() not in projection, "approved media entries overlap")
            projection[destination.as_posix()] = (relative, digest)
    require(groups == {"news", "files", "mediacenter", "avatars", "attachments"}, "approved media roots are incomplete")
    return projection


def stage_media(projection):
    media = PROJECT / "media"
    for relative, (source, digest) in sorted(projection.items()):
        source = media / source
        require(source.resolve() == source and source.is_file(), "approved media file is missing or redirected")
        data = source.read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, "approved media bytes differ")
        destination = STATE / relative
        destination.parent.mkdir(exist_ok=True, parents=True)
        save(destination, data, 0o644)


def verify_initial_media():
    manifest = private_json("prepared.json")["initial_media"]
    roots = [STATE / "web" / relative for relative in MUTABLE_WEB] + [STATE / "attachment-state"]
    files = set()
    for root in roots:
        require(root.resolve() == root and root.is_dir(), "initial media root differs")
        for path in root.rglob("*"):
            require(not path.is_symlink() and (path.is_dir() or path.is_file()), "unexpected initial media entry")
            if path.is_file():
                files.add(path.relative_to(STATE).as_posix())
    require(files == set(manifest), "initial media file set differs")
    require(all(hashlib.sha256((STATE / name).read_bytes()).hexdigest() == digest for name, digest in manifest.items()),
            "initial media bytes differ")


def prepare(selection, manifest, media_pin):
    require(not (STATE / "compose.yaml").exists(), "baseline state already staged")
    launcher = STATE / "image-launcher"
    dockerfile = hashlib.sha256((HERE / "Dockerfile").read_bytes()).hexdigest()
    launcher_name = hashlib.sha256(os.fsencode(launcher)).hexdigest()[:24]
    require(docker("image", "inspect", "--format", "{{.Id}}", f"dev-{launcher_name}-tools:{dockerfile}")
            .decode().strip() == IMAGE, "image differs from the active staged launcher image")
    select_source(Path(selection["checkout"]), REVISION)
    captures = [PROJECT / ".local" / name for name in CAPTURES]
    for root, expected in zip(captures, CAPTURES.values()):
        require(capture_digest(root) == expected, "SMF input digest mismatch")
    for db, compressed in read_archives().items():
        scoped_archive(compressed, db)
    print("Both approved SQL streams passed scoped archive admission.", flush=True)
    projection = approved_media(manifest, media_pin)
    for directory in ("web", "runtime", "credentials"):
        (STATE / directory).mkdir()
        if directory != "credentials":
            (STATE / directory).chmod(0o755)
    portal, forum = (STATE / "web" / app for app in ("eqdkp2", "forum"))
    stage_portal(portal, selection)
    shutil.copytree(captures[0], forum)
    shutil.copytree(captures[1], forum / "Themes", dirs_exist_ok=True)
    require(b"$forum_version = 'SMF 2.0.19';" in (forum / "index.php").read_bytes(), "SMF version mismatch")
    for root in (portal / "data", forum / "avatars", forum / "cache", STATE / "attachment-state"):
        require(not root.exists(), "captured runtime contains a mutable media or cache root")
        root.mkdir()
    stage_media(projection)
    for root in (portal, forum, STATE / "attachment-state"):
        for path in [root, *root.rglob("*")]:
            if path.is_dir():
                path.chmod(0o755)
            elif not path.is_relative_to(portal):
                path.chmod(0o644)
    for root in (portal / "data", forum / "cache", forum / "avatars", STATE / "attachment-state"):
        for path in [root, *root.rglob("*")]:
            if path.is_dir():
                path.chmod(0o777)
    for db in ARCHIVES:
        credentials = STATE / "credentials" / db
        credentials.mkdir()
        root, password = secrets.token_hex(32), secrets.token_hex(32)
        save(credentials / "root", root)
        save(credentials / "app", password)
        save(credentials / "client.cnf", f"[client]\nuser=root\npassword={root}\n")
        save(credentials / "import.cnf", f"[client]\nuser=baseline_import\npassword={secrets.token_hex(32)}\n")
        save(STATE / f"{db}.env", f"MARIADB_DATABASE={db}\nMARIADB_ROOT_HOST=localhost\n"
             f"MARIADB_ROOT_PASSWORD_FILE=/run/secrets/local/root\nMARIADB_USER=baseline_app\n"
             "MARIADB_PASSWORD_FILE=/run/secrets/local/app\n")
    key = secrets.token_hex(32)
    config = dict(dbtype="mysqli", dbhost="portaldb", dbname="portaldb", dbuser="baseline_app",
                  dbpass=(STATE / "credentials/portaldb/app").read_text(), table_prefix="eqdkp10_",
                  encryptionKey=key, use_ftp="0")
    save(portal / "config.php", "<?php\n" + "".join(f"${k} = {php_string(v)};\n" for k, v in config.items())
         + "define('EQDKP_INSTALLED', true);\n", 0o444)
    settings_template = PROJECT / "upstream/forum/forum-2.0.19/Settings.php"
    require(settings_template.resolve() == settings_template and settings_template.is_file(),
            "approved SMF settings template is missing or redirected")
    original = settings_template.read_text()
    local_settings = dict(boardurl=ORIGIN + "/forum", webmaster_email="forum@baseline.invalid", db_type="mysqli",
                          db_server="forumdb", db_name="forumdb", db_user="baseline_app",
                          db_passwd=(STATE / "credentials/forumdb/app").read_text(), cookiename=FORUM_COOKIE, ssi_db_user="",
                          ssi_db_passwd="", db_prefix="smf_", boarddir="/var/www/html/forum",
                          sourcedir="/var/www/html/forum/Sources", cachedir="/var/www/html/forum/cache",
                          image_proxy_secret=secrets.token_hex(32), auth_secret=secrets.token_hex(32))
    keep = {"mtitle", "mmessage", "mbname", "language", "cookiename", "db_persist", "db_error_send",
            "db_character_set", "maintenance", "image_proxy_maxsize", "image_proxy_enabled"}
    original_settings = dict(re.findall(r"^\$([a-zA-Z0-9_]+)\s*=\s*((?:'(?:[^'\\]|\\.)*'|[0-9]+));", original, re.M))
    require(keep <= original_settings.keys(), "SMF local Settings template differs")
    expressions = {k: original_settings[k] for k in sorted(keep)} | {k: php_string(v) for k, v in local_settings.items()}
    save(forum / "Settings.php", "<?php\n" + "".join(f"${k} = {v};\n" for k, v in expressions.items())
         + "\n$db_last_error = 0;\n", 0o444)
    save(STATE / "compose.yaml", compose_config())
    save(STATE / "apache.conf", apache_config(), 0o444)
    save(STATE / "php.ini", (HERE / "php.ini").read_bytes(), 0o444)
    save(STATE / "app-ports.conf", app_ports_config(), 0o444)
    prepared = {
        "revision": REVISION, "image": IMAGE, "web_sha256": capture_digest(STATE / "web", MUTABLE_WEB),
        "media_manifest_sha256": media_pin,
        "initial_media": {name: digest for name, (_, digest) in projection.items()
                          if not name.startswith("web/eqdkp2/news/")},
    }
    save(STATE / "prepared.json", json.dumps(prepared, indent=2))
    print("Private Portal and SMF sources, Themes supplement and authorized media staged.", flush=True)


def archive_state(compressed, db):
    _, _, prefix, total = ARCHIVES[db]
    names = rb"`(" + prefix.encode() + rb"[a-z0-9_]+)`"
    create = re.compile(rb"CREATE TABLE " + names)
    insert = re.compile(rb"INSERT INTO " + names + rb" VALUES\s*")
    counts, protected = {}, {}
    escapes = {b"0": b"\0", b"b": b"\b", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"Z": b"\x1a"}
    def as_hex(value):
        if value == b"NULL":
            return "NULL"
        if value.startswith(b"'"):
            value = re.sub(rb"\\(.)|''", lambda m: escapes.get(m[1], m[1]) or b"'", value[1:-1], flags=re.S)
        return value.hex().upper()

    for statement in statements(compressed):
        if match := create.match(statement):
            table = match[1].decode()
            require(table not in counts, "duplicate table in source SQL")
            counts[table] = 0
            if table.removeprefix(prefix) in PROTECTED[db]:
                columns = re.findall(rb"^\s*`([a-z0-9_]+)`", statement, re.M)
                protected[table] = [columns, []]
        elif match := insert.match(statement):
            table = match[1].decode()
            visit = None
            if table in protected:
                columns, rows = protected[table]
                def visit(values):
                    require(len(values) == len(columns), "protected row has unexpected shape")
                    rows.append("\t".join(as_hex(v) for v in values))
            counts[table] += row_count(statement, match.end(), visit)
    require(len(counts) == total and len(protected) == len(PROTECTED[db]), "incomplete archive table inventory")
    return counts, protected



def peer_state():
    outputs = docker("ps", "--no-trunc", "--format", "{{.ID}} {{.Ports}}").decode().splitlines()
    peers = []
    for line in outputs:
        container, _, ports = line.partition(" ")
        if "->" not in ports or f"127.0.0.1:{PORT}->" in ports:
            continue
        stamp = docker("inspect", "--format", "{{.Id}} {{.State.Running}} {{.State.StartedAt}}", container)
        require(b" true " in stamp, "peer ingress identity changed during readback")
        peers.append(stamp.decode().strip())
    return sorted(peers)


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", PORT))


def start_db():
    names = {f"{MODEL}_{name}" for name in (*ARCHIVES, "default", "web")}
    require(not docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={MODEL}").strip()
            and not (STATE / "db-admission.json").exists(), "baseline Compose project is already allocated")
    networks = docker("network", "ls", "--format", "{{.Name}}").decode().splitlines()
    volumes = docker("volume", "ls", "--format", "{{.Name}}").decode().splitlines()
    require(not names.intersection(networks + volumes), "baseline network or volume already exists")
    subnet = SUBNETS[0].supernet(new_prefix=25)
    for name in networks:
        details, = json.loads(docker("network", "inspect", name))
        require(all(not subnet.overlaps(IPv4Network(item["Subnet"]))
                    for item in details["IPAM"]["Config"] or [] if ":" not in item["Subnet"]),
                "baseline network allocation overlaps an existing network")
    for route in Path("/proc/net/route").read_text().splitlines()[1:]:
        _, destination, _, flags, _, _, _, mask, *_ = route.split()
        if int(flags, 16) & 1 and mask != "00000000":
            prefix = bin(int(mask, 16)).count("1")
            address = int.from_bytes(bytes.fromhex(destination), "little")
            require(not subnet.overlaps(IPv4Network((address, prefix))), "baseline network allocation overlaps a host route")
    available_port()
    peers = peer_state()
    dc("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "--", *ARCHIVES)
    targets = {db: observe_target(db)[0] for db in ARCHIVES}
    require(peer_state() == peers, "peer ingress identity changed during database startup")
    publish(STATE / "db-admission.json", json.dumps(targets))
    print("Two isolated healthy databases admitted.", flush=True)


def start_web():
    require(not os.path.lexists(STATE / "runtime/ready"), "web startup requires closed ingress")
    verify_targets()
    verify_staged_web()
    verify_initial_media()
    available_port()
    peers = peer_state()
    dc("up", "-d", "--no-build", "--", "app", "ingress")
    verify_networks()
    verify_held_http()
    require(peer_state() == peers, "peer ingress identity changed during held startup")
    print("Held startup verified: local origin 503, wrong Host 403.", flush=True)


def scoped_archive(compressed, db):
    counts, protected = archive_state(compressed, db)
    payload = BytesIO()
    require(scan(compressed, payload.write, prefix=ARCHIVES[db][2]) == counts,
            "scoped archive table or row inventory differs")
    session = b"SET SESSION sql_mode='NO_AUTO_VALUE_ON_ZERO'; SET time_zone='+00:00'; SET NAMES utf8mb4;\n"
    return counts, protected, session + payload.getvalue()


def admit_importer(db):
    password = (STATE / "credentials" / db / "import.cnf").read_text().splitlines()[-1].removeprefix("password=")
    require(re.fullmatch(r"[a-f0-9]{64}", password), "invalid private importer credential")
    principal = "'baseline_import'@'localhost'"
    sql(db, f"CREATE USER {principal} IDENTIFIED BY '{password}'; "
        f"GRANT CREATE, INSERT, SELECT ON `{db}`.* TO {principal}")
    grants = sql(db, f"SHOW GRANTS FOR {principal}")
    require(len(grants) == 2 and grants[0].startswith("GRANT USAGE ON *.* TO ")
            and "WITH GRANT OPTION" not in grants[0]
            and require_import_grant(db, grants[1]), "restore importer scope differs")


def require_import_grant(db, grant):
    return grant in {
        f"GRANT SELECT, INSERT, CREATE ON `{db}`.* TO `baseline_import`@`localhost`",
        f"GRANT SELECT, INSERT, CREATE ON `{db}`.* TO 'baseline_import'@'localhost'",
    }


def restore_pair():
    require(not (STATE / "restore-attempted").exists() and not os.path.lexists(STATE / "runtime/ready"),
            "restore is single-use and requires closed readiness")
    require(not (STATE / "pristine-verified.json").exists() and not dc("ps", "-q", "app").strip()
            and not dc("ps", "-q", "ingress").strip(), "restore requires isolated fresh targets")
    archives = read_archives()
    for db in ARCHIVES:
        require(not sql(db, "SHOW TABLES"), "fresh restore target is not empty")
    expected = {db: scoped_archive(compressed, db) for db, compressed in archives.items()}
    save(STATE / "restore-attempted", "Both fresh databases admitted.\n")
    for db, (counts, protected, payload) in expected.items():
        admit_importer(db)
        sql(db, data=payload, restoring=True)
        require(sorted(sql(db, "SHOW TABLES")) == sorted(counts), "restored table set differs")
        actual = sql(db, ";".join(f"SELECT COUNT(*) FROM `{table}`" for table in counts))
        require(actual == list(map(str, counts.values())), "restored exact row counts differ")
        for table, (columns, rows) in protected.items():
            clauses = ",".join(f"HEX(CAST(`{c.decode()}` AS BINARY))" for c in columns)
            actual = sql(db, f"SELECT {clauses} FROM `{table}`")
            require(sorted(actual) == sorted(rows), f"{db} source and restored account/permission rows differ in {table}")
        print(f"{db}: table set, exact row counts and protected account/permission rows matched.", flush=True)
    require(sql("forumdb", "SELECT value FROM smf_settings WHERE variable='smfVersion'") == ["2.0.7"],
            "restored smfVersion pin differs")
    read_archives()
    identities = {db: verified_target(db)[0]["container"] for db in ARCHIVES}
    save(STATE / "pristine-verified.json", json.dumps(identities))


def literal(value):
    return "CONVERT(0x" + value.encode().hex() + " USING utf8mb4)" if value else "''"


def set_portal(key, value, plugin="core"):
    return ("UPDATE eqdkp10_config SET config_value=" + literal(value)
            + " WHERE config_name=" + literal(key) + " AND config_plugin=" + literal(plugin) + ";")


def verify_targets(*, allow_stopped=False):
    identities = private_json("pristine-verified.json")
    require(set(identities) == set(ARCHIVES), "pristine restore receipt differs")
    admitted = {}
    for db, identity in identities.items():
        target, running = verified_target(db, allow_stopped=allow_stopped)
        require(target["container"] == identity, "restored DB identity changed")
        admitted[db] = (target["container"], running)
    return admitted


def portal_origin_config(origin):
    forum = origin + "/forum/"
    return {
        "cmsbridge_url": forum, "cmsbridge_reg_url": forum + "index.php?action=register",
        "cmsbridge_pwreset_url": forum + "index.php?action=reminder",
        "pk_latestposts_url": forum, "pm_recruitment_url": origin + "/eqdkp2/",
    }


def activate():
    require(not os.path.lexists(STATE / "runtime/ready") and not (STATE / "provision-plan.json").exists(),
            "activation is closed after provisioning starts")
    verify_targets()
    verify_networks()
    verify_release_files()
    verify_held_http()
    peers = peer_state()
    if (STATE / "activation-verified.json").exists():
        verify_activation_receipt()
        release(peers)
        return
    if (STATE / "activation-pending.json").exists():
        require(private_json("activation-pending.json") == operation_identity(), "pending activation target differs")
    else:
        verify_initial_media()
        publish(STATE / "activation-pending.json", json.dumps(operation_identity()))
    portal_url = ORIGIN + "/eqdkp2/"
    forum_url = ORIGIN + "/forum/"
    portal_config = {
        "server_path": "/eqdkp2/", "cookie_path": "/eqdkp2/", "cookie_domain": "",
        "cookie_name": f"stressfrei_{PORT}", "cmsbridge_sso_cookiedomain": "",
        "cmsbridge_sso_cookiename": FORUM_COOKIE, **portal_origin_config(ORIGIN),
        "admin_email": "portal@baseline.invalid",
        "lib_email_method": "mail", "lib_email_sendmail_path": MAIL_SINK,
        "lib_email_smtp_host": "", "lib_email_smtp_user": "", "lib_email_smtp_pw": "",
    }
    php_encrypt = r"""
    require '/var/www/html/eqdkp2/config.php';
    require '/var/www/html/eqdkp2/libraries/aes/AES.class.php';
    foreach (json_decode(stream_get_contents(STDIN), true) as $value) {
        echo AesCtr::encrypt($value, md5($encryptionKey), 256), "\n";
    }
    """
    private_bridge = ["forumdb", "forumdb", "baseline_app",
                      (STATE / "credentials/forumdb/app").read_text()]
    encrypted = dc("exec", "-T", "app", "php", "-r", php_encrypt,
                   data=json.dumps(private_bridge).encode()).decode().splitlines()
    require(len(encrypted) == len(private_bridge) and all(re.fullmatch(r"[a-zA-Z0-9+/=]+", v) for v in encrypted),
            "Portal bridge credential encoding failed")
    for name, value in zip(("host", "database", "user", "password"), encrypted):
        portal_config["cmsbridge_" + name] = value
        portal_config["pk_latestposts_db" + {"database": "name"}.get(name, name)] = value

    module_ids = sql("portaldb", "SELECT id FROM eqdkp10_portal WHERE path='latestposts'")
    require(len(module_ids) == 1 and module_ids[0].isdecimal(), "latest-posts module lookup failed")
    module = "pmod_" + module_ids[0]
    dedicated = sql("portaldb", "SELECT config_value FROM eqdkp10_config WHERE config_name='dbmode' AND config_plugin="
                    + literal(module)) == ["new"]
    widget_config = {key: value for key, value in zip(("dbhost", "dbname", "dbuser", "dbpassword"), encrypted)} if dedicated else {}
    sql("portaldb", "".join(set_portal(k, v) for k, v in portal_config.items())
        + "".join(set_portal(k, v, module) for k, v in widget_config.items())
        + set_portal("url", forum_url, module)
        + "UPDATE eqdkp10_links SET link_url=REGEXP_REPLACE(link_url,"
        "'^https?://(www[.])?stressfreigilde[.]de',"
        + literal(ORIGIN) + ") WHERE link_url REGEXP "
        "'^https?://(www[.])?stressfreigilde[.]de/(forum|eqdkp2?)(/|$)';"
        "UPDATE eqdkp10_links SET link_url=" + literal(forum_url)
        + " WHERE link_url=" + literal(forum_url.rstrip("/")) + ";")
    if dedicated:
        require(dict(line.split("\t", 1) for line in sql("portaldb",
                "SELECT config_name,config_value FROM eqdkp10_config WHERE config_plugin=" + literal(module)
                + " AND config_name IN ('dbhost','dbname','dbuser','dbpassword');")) == widget_config,
                "dedicated Latest Posts database settings differ")
    require(sql("portaldb", "SELECT config_name,config_value FROM eqdkp10_config WHERE config_plugin='core' "
                "AND config_name IN ('cmsbridge_active','cmsbridge_disable_sso','cmsbridge_notsamedb','cmsbridge_type') "
                "ORDER BY config_name") == ["cmsbridge_active\t1", "cmsbridge_disable_sso\t0",
                                            "cmsbridge_notsamedb\t1", "cmsbridge_type\tsmf2"],
            "restored bridge activation or mode differs")

    # Retain serialized theme and attachment data while translating each path value.
    relocate = r"""
    function relocate_value($value, $portal, $forum) {
        if (is_array($value)) {
            return array_map(function ($item) use ($portal, $forum) {
                return relocate_value($item, $portal, $forum);
            }, $value);
        }
        $map = [
            'https://stressfreigilde.de/forum/' => $forum,
            'https://stressfreigilde.de/forum' => rtrim($forum, '/'),
            'http://stressfreigilde.de/forum/' => $forum,
            'https://stressfreigilde.de/eqdkp2/' => $portal,
            'https://stressfreigilde.de/eqdkp/' => $portal,
        ];
        if (is_string($value) && strpos($value, '/httpdocs/forum/') !== false) {
            $local = substr($value, strpos($value, '/httpdocs/forum/') + strlen('/httpdocs/forum/'));
            if (strpos($local, 'attachments') === 0) {
                return '/var/www/forum-attachments' . substr($local, strlen('attachments'));
            }
            return '/var/www/html/forum/' . $local;
        }
        return is_string($value) ? strtr($value, $map) : $value;
    }
    $output = [];
    foreach (json_decode(stream_get_contents(STDIN), true) as $hex) {
        $raw = hex2bin($hex);
        $value = @unserialize($raw, ['allowed_classes' => false]);
        $output[] = bin2hex($value === false ? relocate_value($raw, $argv[1], $argv[2])
            : serialize(relocate_value($value, $argv[1], $argv[2])));
    }
    echo json_encode($output);
    """
    sources = sql("forumdb", "SELECT CONCAT('setting:',variable),HEX(value) FROM smf_settings "
                  "WHERE variable IN ('attachmentUploadDir','custom_avatar_dir','custom_avatar_url',"
                  "'avatar_directory','avatar_url','smileys_dir','smileys_url') UNION ALL "
                  "SELECT CONCAT('theme:',id_theme,':',variable),HEX(value) FROM smf_themes WHERE id_member=0 "
                  "AND variable IN ('theme_dir','theme_url','images_url','default_theme_url')")
    pairs = [row.split("\t") for row in sources]
    new_values = json.loads(dc("exec", "-T", "app", "php", "-r", relocate, "--", portal_url, forum_url,
                               data=json.dumps([val for _, val in pairs]).encode()))
    require(len(new_values) == len(pairs), "SMF localization readback differs")
    changed = []
    for (selector, old), new in zip(pairs, new_values):
        require(isinstance(new, str) and re.fullmatch(r"[a-f0-9]*", new), "invalid localized SMF setting")
        if new.upper() == old:
            continue
        if selector.startswith("setting:"):
            changed.append("UPDATE smf_settings SET value=UNHEX('" + new + "') WHERE variable="
                           + literal(selector.split(":")[1]) + ";")
        else:
            _, theme, variable = selector.split(":")
            require(theme.isdecimal(), "invalid SMF theme identity")
            changed.append(f"UPDATE smf_themes SET value=UNHEX('{new}') WHERE id_member=0 AND id_theme={theme}"
                           + " AND variable=" + literal(variable) + ";")
    changed.append("UPDATE smf_settings SET value=CASE variable WHEN 'smtp_host' THEN '' "
                   "WHEN 'smtp_username' THEN '' WHEN 'smtp_password' THEN '' "
                   "WHEN 'force_ssl' THEN '0' ELSE value END "
                   "WHERE variable IN ('smtp_host','smtp_username','smtp_password','force_ssl');")
    sql("forumdb", "START TRANSACTION;" + "".join(changed) + "COMMIT;")
    require(sql("forumdb", "SELECT value FROM smf_settings WHERE variable='smfVersion'") == ["2.0.7"],
            "forum settings version changed")
    cookie, = sql("portaldb", "SELECT config_value FROM eqdkp10_config WHERE config_plugin='core' "
                  "AND config_name='cmsbridge_sso_cookiename'")
    settings = (STATE / "web/forum/Settings.php").read_text()
    require(f"$cookiename = {php_string(cookie)};" in settings, "Portal and SMF SSO cookie names differ")
    release(peers, lambda: publish(STATE / "activation-verified.json", json.dumps(operation_identity())))
    print("Portal and Forum local endpoints configured with delivery contained.", flush=True)


def guest_request(path, host=None):
    client = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    try:
        client.request("GET", path, headers={"Host": HOST if host is None else host})
        response = client.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        client.close()



def service_details(service, *, include_stopped=False):
    selector = "-aq" if include_stopped else "-q"
    container = docker("ps", selector, "--no-trunc", "--filter", f"label=com.docker.compose.project={MODEL}",
                       "--filter", f"label=com.docker.compose.service={service}").decode().strip()
    require(re.fullmatch(r"[a-f0-9]{64}", container), "unexpected baseline service identity")
    document, = json.loads(docker("inspect", container))
    labels = document["Config"]["Labels"]
    require(document["Id"] == container and labels.get("com.docker.compose.project") == MODEL
            and labels.get("com.docker.compose.service") == service
            and labels.get("com.docker.compose.project.working_dir") == str(STATE)
            and labels.get("com.docker.compose.project.config_files") == str(STATE / "compose.yaml"),
            "baseline service is outside the selected state")
    return container, document


def verify_web_mounts(service, container, mounts, *, running=True):
    expected = WEB_BINDS[service]
    matches = {m["Destination"]: (m["Source"], m["RW"]) for m in mounts if m["Type"] == "bind"}
    require(matches == {path: (str(STATE / source), writable) for path, (source, writable) in expected.items()}
            and all(m["Type"] == "bind" or (m["Type"] == "tmpfs" and m["Destination"] in {"/run", "/tmp"})
                    for m in mounts)
            and len({m["Destination"] for m in mounts}) == len(mounts),
            f"{service} bind mounts differ")
    if running:
        identities = []
        for source, _ in expected.values():
            path = STATE / source
            require(path.resolve() == path, f"{service} bind source is redirected")
            metadata = path.stat()
            identities.append(f"{metadata.st_dev}:{metadata.st_ino}")
        # Apache enables the mounted site through the image's sites-enabled symlink.
        resolved = docker("exec", container, "readlink", "-e", "--", APACHE_SITE).decode().strip()
        require(resolved == APACHE_SITE_TARGET, f"{service} Apache site target differs")
        paths = [APACHE_SITE_TARGET if path == APACHE_SITE else path for path in expected]
        observed = docker("exec", container, "stat", "-c", "%d:%i", "--", *paths).decode().splitlines()
        require(observed == identities, f"{service} mounted paths differ")


def verify_peer_writes(services):
    owned = {item["Id"] for item in services.values()}
    writable = [Path(mount["Source"]).resolve() for item in services.values()
                for mount in item["Mounts"] if mount["Type"] in {"bind", "volume"} and mount["RW"]]
    peers = set(docker("ps", "-aq", "--no-trunc").decode().splitlines()) - owned
    if peers:
        mounts = docker("inspect", "--format", "{{json .Mounts}}", *sorted(peers)).decode().splitlines()
        for line in mounts:
            for mount in json.loads(line):
                if mount["Type"] in {"bind", "volume"}:
                    source = Path(mount["Source"]).resolve()
                    require(not any(source.is_relative_to(path) or path.is_relative_to(source) for path in writable),
                            "peer mount overlaps this instance's writable storage")


def verify_backend(services, *, ingress_stopped):
    app, ingress = web_addresses()
    network = MODEL + "_web"
    endpoints = services["app"]["NetworkSettings"]["Networks"]
    require(endpoints[network]["IPAddress"] == app, "app web address differs")
    if not ingress_stopped:
        require(services["ingress"]["NetworkSettings"]["Networks"][network]["IPAddress"] == ingress,
                "ingress web address differs")
    expected = sorted(socket.inet_aton(ip)[::-1].hex().upper() for ip in ("127.0.0.1", app))
    deadline = time.monotonic() + 10
    while True:
        sockets = []
        output = docker("exec", services["app"]["Id"], "cat", "/proc/net/tcp", "/proc/net/tcp6")
        for line in output.decode().splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[3] == "0A":
                address, port = fields[1].split(":")
                if port == "0050":
                    sockets.append(address)
        require(not set(sockets) - set(expected) and len(sockets) <= len(expected),
                "backend HTTP listener scope differs")
        if sorted(sockets) == expected:
            break
        require(time.monotonic() < deadline, "backend HTTP listeners did not become ready")
        time.sleep(0.2)
    connect = 'import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3).close()'
    if not ingress_stopped:
        docker("exec", services["ingress"]["Id"], "python3", "-I", "-c", connect, app, "80")
    for db in ARCHIVES:
        docker("exec", services["app"]["Id"], "python3", "-I", "-c", connect, db, "3306")
        address = endpoints[f"{MODEL}_{db}"]["IPAddress"]
        docker("exec", services[db]["Id"], "sh", "-ec",
               """test -x /bin/bash
               if timeout 4 /bin/bash -c 'exec 3<>/dev/tcp/"$1"/80' probe "$1"; then exit 1
               else test "$?" -eq 1; fi""", "scope", address)
    print("Backend allowed paths connected. Neither database network accepts backend HTTP.", flush=True)


def verify_networks(*, ingress_stopped=False):
    membership = {"default": set(), "web": set(), "portaldb": set(), "forumdb": set()}
    services = {}
    for service, networks in {
        "app": {"web", "portaldb", "forumdb"}, "ingress": {"default", "web"},
        "portaldb": {"portaldb"}, "forumdb": {"forumdb"},
    }.items():
        stopped = service == "ingress" and ingress_stopped
        container, document = service_details(service, include_stopped=stopped)
        services[service] = document
        if not stopped:
            for network in networks:
                membership[network].add(container)
        exposed = document["NetworkSettings"]["Ports"] or {}
        published = {p: b for p, b in exposed.items() if b}
        require(document["State"]["Running"] == (not stopped)
                and (stopped or set(document["NetworkSettings"]["Networks"]) == {MODEL + "_" + n for n in networks}),
                "scope or network membership differs")
        expected = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]} if service == "ingress" else {}
        require((document["HostConfig"]["PortBindings"] or {}) == expected and (stopped or published == expected),
                "effective published endpoints differ")
        require(not any(m["Type"] == "bind" and not Path(m["Source"]).is_relative_to(STATE) for m in document["Mounts"]),
                "baseline service has an out-of-scope bind")
        if service in WEB_BINDS:
            require(document["Image"] == IMAGE and document["HostConfig"]["ReadonlyRootfs"]
                    and document["Config"]["Labels"].get("org.stressfrei.revision") == REVISION,
                    "running PHP image, source revision or root mount differs")
            verify_web_mounts(service, container, document["Mounts"], running=not stopped)
    for (name, members), subnet in zip(membership.items(), SUBNETS):
        document, = json.loads(docker("network", "inspect", MODEL + "_" + name))
        labels = document["Labels"]
        require(labels.get("com.docker.compose.project") == MODEL and labels.get("com.docker.compose.network") == name
                and document["Driver"] == "bridge" and document["Internal"] == (name != "default")
                and not document["EnableIPv6"] and set(document["Containers"] or {}) == members
                and [item["Subnet"] for item in document["IPAM"]["Config"]] == [str(subnet)],
                "network ownership, peers or isolation differs")
    verify_backend(services, ingress_stopped=ingress_stopped)
    verify_peer_writes(services)
    if not ingress_stopped:
        print("Effective isolation matched: one loopback listener, portless DBs, no shared networks or writable mounts.",
              flush=True)


def verify_prepared_model():
    require((STATE / "compose.yaml").resolve() == STATE / "compose.yaml"
            and (STATE / "compose.yaml").read_bytes() == compose_config(), "staged baseline Compose model differs")
    prepared = private_json("prepared.json")
    require(prepared.get("revision") == REVISION and prepared.get("image") == IMAGE,
            "staged revision or image identity differs")


def verify_staged_web():
    verify_prepared_model()
    require(capture_digest(STATE / "web", MUTABLE_WEB) == private_json("prepared.json")["web_sha256"],
            "staged read-only web tree differs from the prepared receipt")
    for relative, expected in (("apache.conf", apache_config()), ("app-ports.conf", app_ports_config()),
                               ("php.ini", (HERE / "php.ini").read_bytes())):
        path = STATE / relative
        require(path.resolve() == path and path.read_bytes() == expected, f"{relative} differs from candidate")


def verify_release_files():
    verify_staged_web()
    for service, destination, relative in (
        ("ingress", APACHE_SITE, "apache.conf"), ("app", APACHE_SITE, "apache.conf"),
        ("app", APP_PORTS, "app-ports.conf"), ("app", PHP_INI, "php.ini"),
    ):
        contents = (STATE / relative).read_bytes()
        observed = dc("exec", "-T", service, "sha256sum", destination).decode().split()
        require(observed and observed[0] == hashlib.sha256(contents).hexdigest(),
                f"{service} mounted config bytes differ")
    program = ("import hashlib, os, sys\nfrom pathlib import Path\n" + inspect.getsource(require)
               + inspect.getsource(capture_digest) + "\nprint(capture_digest(Path(sys.argv[1]), sys.argv[2:]))")
    observed = dc("exec", "-T", "app", "python3", "-I", "-B", "-c", program,
                  "/var/www/html", *MUTABLE_WEB).decode().strip()
    require(observed == private_json("prepared.json")["web_sha256"], "mounted read-only web bytes differ")
    print(f"Mounted read-only web tree verified for {REVISION}.", flush=True)


def verify_delivery():
    settings = sql("portaldb", "SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' AND ("
                   "(config_name='lib_email_method' AND config_value NOT IN ('','mail','sendmail')) OR "
                   "(config_name IN ('lib_email_smtp_host','lib_email_smtp_user','lib_email_smtp_pw') AND COALESCE(config_value,'')<>'') OR "
                   "(config_name='lib_email_sendmail_path' AND COALESCE(config_value,'')<>" + literal(MAIL_SINK) + "));")
    require(settings == ["0"] and sql("portaldb", "SELECT COUNT(*) FROM eqdkp10_config WHERE config_plugin='core' "
            "AND config_name='lib_email_sendmail_path' AND config_value=" + literal(MAIL_SINK) + ";") == ["1"],
            "Portal mail destination differs")
    require(sql("forumdb", "SELECT COUNT(*) FROM smf_settings WHERE variable IN "
                "('smtp_host','smtp_username','smtp_password') AND COALESCE(value,'')<>'';") == ["0"],
            "forum SMTP destination differs")
    program = 'exit(ini_get("sendmail_path") === $argv[1] ? 0 : 1);'
    dc("exec", "-T", "app", "php", "-r", program, MAIL_SINK)
    routes = dc("exec", "-T", "app", "cat", "/proc/net/route").decode().splitlines()[1:]
    require(all(line.split()[1] != "00000000" for line in routes), "application IPv4 egress route present")
    print("Portal mail and SMF SMTP fallback direct to the local discard sink.", flush=True)


def verify_origin():
    core = portal_origin_config(ORIGIN) | {
        "cookie_domain": "", "cookie_name": f"stressfrei_{PORT}", "cookie_path": "/eqdkp2/",
        "cmsbridge_sso_cookiedomain": "", "cmsbridge_sso_cookiename": FORUM_COOKIE,
    }
    settings = sql("portaldb", "SELECT config_name,config_value FROM eqdkp10_config WHERE config_plugin='core' "
                   "AND config_name IN (" + ",".join(map(literal, core)) + ") ORDER BY config_name")
    require(settings == [f"{key}\t{core[key]}" for key in sorted(core)], "Portal local endpoints or cookies differ")
    settings = (STATE / "web/forum/Settings.php").read_text()
    require(f"$boardurl = {php_string(ORIGIN + '/forum')};" in settings
            and f"$cookiename = {php_string(FORUM_COOKIE)};" in settings, "Forum endpoint or cookie name differs")
    locations = (
        ("portaldb", "eqdkp10_links", "link_url", "1", "'^https?://(www[.])?stressfreigilde[.]de/(forum|eqdkp2?)(/|$)'"),
        ("forumdb", "smf_themes", "value", "id_member=0 AND variable IN ('theme_url','images_url')",
         "'^https?://(www[.])?stressfreigilde[.]de/'"),
    )
    for db, table, column, scope, pattern in locations:
        require(sql(db, f"SELECT COUNT(*) FROM {table} WHERE ({scope}) AND {column} REGEXP {pattern}") == ["0"],
                "inherited navigation or theme destination remains")


def adapt_localhost():
    require((STATE / "runtime/ready").is_file(), "local origin readback requires a released reference")
    smoke()
    receipt = {"candidate": REVISION, "origin": ORIGIN}
    if (STATE / "localhost-verified.json").exists():
        require(private_json("localhost-verified.json") == receipt, "local origin receipt differs")
    else:
        publish(STATE / "localhost-verified.json", json.dumps(receipt, indent=2))
    print("Exact localhost origin and instance cookie names verified.", flush=True)


def operation_identity():
    return {"revision": REVISION, "origin": ORIGIN}


def verify_activation_receipt():
    require(private_json("activation-verified.json") == operation_identity(), "activation receipt differs")


def provision_accounts():
    plan = private_json("provision-plan.json")
    accounts = plan["accounts"]
    require(plan["identity"] == operation_identity() and [account["role"] for account in accounts] == [
        "member", "raid-importer",
    ] and len({account["username"] for account in accounts}) == 2, "provision plan differs")
    return accounts


def team_records(accounts):
    records = []
    rehashed = []
    for account in accounts:
        name, password = account["username"], account["password"]
        selector = literal(name)
        portal = sql("portaldb", "SELECT u.user_id,u.user_password,g.group_id,u.user_active,u.user_email_confirmed "
                     "FROM eqdkp10_users u JOIN eqdkp10_groups_users g USING (user_id) "
                     "JOIN eqdkp10_groups_user d ON d.groups_user_id=g.group_id AND d.groups_user_default=1 "
                     "WHERE BINARY u.username=" + selector)
        # Native SMF logout rotates the cookie salt independently of the password digest.
        forum = sql("forumdb", "SELECT id_member,passwd,id_group,is_activated "
                    "FROM smf_members WHERE BINARY member_name=" + selector)
        grants = sql("portaldb", "SELECT o.auth_value,a.auth_setting FROM eqdkp10_auth_users a "
                     "JOIN eqdkp10_users u USING (user_id) LEFT JOIN eqdkp10_auth_options o USING (auth_id) "
                     "WHERE BINARY u.username=" + selector)
        require(len(portal) == len(forum) == 1, "disposable team records differ")
        portal_id, portal_hash, portal_group, active, confirmed = portal[0].split("\t")
        forum_id, forum_hash, group, activated = forum[0].split("\t")
        require(int(portal_group) > 2 and int(active) == 1 and int(confirmed) >= 0
                and activated == "1" and group == str(account["smf_group"]),
                "disposable team account access differs")
        expected = ["a_raid_upd\tY", "a_raidlogimport_dkp\tY"] if account["role"] == "raid-importer" else []
        require(sorted(grants) == expected, "disposable team importer access differs")
        require(hmac.compare_digest(forum_hash, hashlib.sha1((name.lower() + password).encode()).hexdigest()),
                "Forum disposable credential continuity differs")
        legacy = hashlib.sha512((name + password).encode()).hexdigest() + ":" + name
        if not hmac.compare_digest(portal_hash.encode(), legacy.encode()):
            rehashed.append([password, portal_hash])
        records.append([portal_id, portal_group, forum_id, group, expected])
    if rehashed:
        program = r"""
        foreach (json_decode(stream_get_contents(STDIN), true) as [$password, $hash]) {
            $algo = password_get_info($hash)['algoName'];
            if (!in_array($algo, ['bcrypt', 'argon2i', 'argon2id'], true) || !password_verify($password, $hash)) {
                echo '0';
                exit;
            }
        }
        echo '1';
        """
        app, running = verify_retained_web("app")
        require(running, "admitted app is stopped")
        require(docker("exec", "-i", app, "php", "-r", program, data=json.dumps(rehashed).encode()) == b"1",
                "Portal disposable credential continuity differs")
    return hashlib.sha256(json.dumps(records).encode()).hexdigest()


PROVISION_PENDING = "provision-write-pending.json"


def verify_provision_settled():
    require(not os.path.lexists(STATE / PROVISION_PENDING), "provisioning mutation has not settled")


def provision_write(db, query):
    pending = STATE / PROVISION_PENDING
    publish(pending, json.dumps({"identity": operation_identity(), "database": db}))
    sql(db, query)
    pending.unlink()


def verify_provision():
    verify_provision_settled()
    expected = private_json("provision-verified.json")
    require(expected == {"identity": operation_identity(), "records": team_records(provision_accounts())},
            "disposable team records differ from the provision checkpoint")


def hold_gate():
    ready = STATE / "runtime/ready"
    require(ready.parent.resolve() == ready.parent and ready.parent.stat().st_uid == os.geteuid(),
            "readiness directory differs")
    ready.unlink(missing_ok=True)


def close_ingress():
    hold_gate()
    ingress, running = verify_retained_web("ingress")
    if running:
        docker("stop", "--time", "10", ingress)
    return ingress


def verify_retained_web(service):
    container, details = service_details(service, include_stopped=True)
    require(details["Image"] == IMAGE and details["HostConfig"]["ReadonlyRootfs"]
            and details["Config"]["Labels"].get("org.stressfrei.revision") == REVISION,
            "retained app or ingress identity differs")
    for source, _ in WEB_BINDS[service].values():
        path = STATE / source
        require(path.resolve(strict=True) == path, "retained web bind source differs")
    bindings = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]} if service == "ingress" else {}
    networks = {"default", "web"} if service == "ingress" else {"web", "portaldb", "forumdb"}
    require((details["HostConfig"]["PortBindings"] or {}) == bindings
            and set(details["NetworkSettings"]["Networks"]) == {f"{MODEL}_{network}" for network in networks},
            "retained web listener or networks differ")
    verify_web_mounts(service, container, details["Mounts"], running=details["State"]["Running"])
    return container, details["State"]["Running"]


def stop():
    close_ingress()
    verify_staged_web()
    targets = verify_targets(allow_stopped=True)
    app, running = verify_retained_web("app")
    if running:
        docker("stop", "--time", "10", app)
    for container, running in targets.values():
        if running:
            docker("stop", "--time", "10", container)
    print("Owned baseline services stopped. Storage and receipts preserved.", flush=True)


def restart():
    ingress = close_ingress()
    verify_staged_web()
    admitted = verify_targets(allow_stopped=True)
    app, app_running = verify_retained_web("app")
    peers = peer_state()
    targets = []
    for container, running in admitted.values():
        targets.append(container)
        docker("restart", "--time", "10", container) if running else docker("start", container)
    deadline = time.monotonic() + 90
    while docker("inspect", "--format", "{{.State.Health.Status}}", *targets).decode().splitlines() != [
        "healthy",
    ] * len(ARCHIVES):
        require(time.monotonic() < deadline, "retained databases did not become healthy")
        time.sleep(2)
    verify_targets()
    activated = (STATE / "activation-verified.json").exists()
    provisioned = (STATE / "provision-verified.json").exists()
    if provisioned:
        verify_activation_receipt()
    docker("restart", "--time", "10", app) if app_running else docker("start", app)
    docker("start", ingress)
    if not provisioned:
        verify_networks()
        verify_held_http()
        print("Recovered held services. Reconcile " + ("provision" if activated else "activate") + " before release.",
              flush=True)
        return
    release(peers, verify_provision)
    print("Both disposable team records persisted across restart.", flush=True)


def verify_held_http():
    deadline = time.monotonic() + 10
    while True:
        try:
            require(guest_request("/")[0] == 503, "ordinary ingress is not held")
            break
        except (ConnectionError, http.client.RemoteDisconnected):
            require(time.monotonic() < deadline, "held ingress did not start")
            time.sleep(0.2)
    require(all(guest_request(path)[0] == 503 for path in ("/eqdkp2/", "/forum/")), "ordinary ingress is not held")
    verify_host_denial()


def verify_host_denial():
    require(guest_request("/", "other.invalid")[0] == 403, "unexpected origin accepted")
    require(guest_request("/", f"127.0.0.1:{PORT}")[0] == 403, "literal IP Host accepted")


def backend_guest_request(path):
    # Reach Apache over the app container's own loopback while ingress is held.
    program = r'''
    $context = stream_context_create(['http' => ['header' => "Host: " . $argv[2],
        'follow_location' => 0, 'ignore_errors' => true, 'timeout' => 10]]);
    $body = file_get_contents('http://127.0.0.1' . $argv[1], false, $context);
    if ($body === false) exit(1);
    echo json_encode([$http_response_header, base64_encode($body)]);
    '''
    lines, body = json.loads(dc("exec", "-T", "app", "php", "-r", program, path, HOST))
    return int(lines[0].split()[1]), dict(line.split(": ", 1) for line in lines[1:] if ": " in line), base64.b64decode(body)


def release(peers, finish=None):
    ready = STATE / "runtime/ready"
    require(not os.path.lexists(ready), "release verification requires closed ingress")
    verify_targets()
    verify_networks()
    verify_release_files()
    verify_delivery()
    verify_origin()
    verify_held_http()
    smoke_routes(backend_guest_request)
    require(peer_state() == peers, "retained peer ingress identity changed")
    if finish is not None:
        finish()
    publish(ready, "verified\n", 0o444)
    try:
        smoke_routes(guest_request)
    except BaseException:
        hold_gate()
        raise


def smoke():
    verify_targets()
    verify_networks()
    verify_release_files()
    verify_delivery()
    verify_origin()
    verify_host_denial()
    smoke_routes(guest_request)


def smoke_routes(request):
    tests = {
        "/eqdkp2/": b"eqdkp",
        "/eqdkp2/index.php/Login/": b"password",
        "/forum/": b"smf",
        "/forum/index.php?action=login": b"password",
    }
    code, headers, _ = request("/")
    require(code == 302 and urljoin(ORIGIN, headers.get("Location", "")) == ORIGIN + "/eqdkp2/",
            "root did not route to the local Portal")
    class Navigation(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links = []
            self.frame = None
            self.post = None
            self.login_actions = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "a" and attrs.get("href"):
                self.links.append(urlsplit(urljoin(ORIGIN + "/eqdkp2/", attrs["href"])))
            if tag == "iframe" and attrs.get("id") == "boardframe":
                self.frame = attrs.get("src")
            if tag == "form":
                self.post = (attrs.get("action") or "") if (attrs.get("method") or "").lower() == "post" else None
            if tag == "input" and (attrs.get("type") or "").lower() == "password" and self.post is not None:
                self.login_actions.append(self.post)

        def handle_endtag(self, tag):
            if tag == "form":
                self.post = None

    documents = {}
    for path, anchor in tests.items():
        code, headers, body = request(path)
        require(code == 200 and b"</html>" in body.lower() and anchor in body.lower(), f"guest route failed: {path} (HTTP {code})")
        require(headers.get("X-Stressfrei-PHP") == "PHP/7.4.33", f"served PHP version did not verify: {path}")
        documents[path] = Navigation()
        documents[path].feed(body.decode("utf-8", "replace"))
        print(f"{path} HTTP {code}, PHP 7.4.33", flush=True)

    for path, prefix in (("/eqdkp2/index.php/Login/", "/eqdkp2/"), ("/forum/index.php?action=login", "/forum/")):
        actions = [urlsplit(urljoin(ORIGIN + path, action)) for action in documents[path].login_actions]
        require(any(action.scheme == "http" and action.netloc == HOST and action.path.startswith(prefix)
                    and (prefix != "/forum/" or "action=login2" in re.split("[&;]", action.query))
                    for action in actions), f"ordinary same-origin password POST form missing: {path}")
    navigation = documents["/eqdkp2/"]
    link = next((link for link in navigation.links
                 if link.scheme == "http" and link.netloc == HOST and "/external/forum-" in link.path.lower()), None)
    require(link is not None, "ordinary Portal forum link is missing")
    code, _, frame = request(link.path)
    navigation.feed(frame.decode("utf-8", "replace"))
    require(code == 200 and navigation.frame == ORIGIN + "/forum/", "Portal forum wrapper points outside this origin")
    require(sql("forumdb", "SELECT value FROM smf_settings WHERE variable='smfVersion'") == ["2.0.7"],
            "forum settings version changed after HTTP startup")
    read_archives()
    require(b"$forum_version = 'SMF 2.0.19';" in (STATE / "web/forum/index.php").read_bytes(),
            "SMF 2.0.19 entrypoint differs")
    print("Native SMF 2.0.19 startup, local password forms and Forum wrapper verified.", flush=True)



def provision():
    verify_activation_receipt()
    verify_targets()
    verify_networks()
    verify_release_files()
    peers = peer_state()
    hold_gate()
    verify_provision_settled()
    verify_held_http()
    destination = STATE / "credentials/team-vault-handoff.json"
    verified = STATE / "provision-verified.json"
    plan = STATE / "provision-plan.json"
    if verified.exists():
        verify_provision()
    require(not destination.exists() or verified.exists(), "provision checkpoint missing for existing handoff")
    if not plan.exists():
        accounts = []
        admission, = sql("portaldb", "SELECT config_value FROM eqdkp10_config WHERE config_plugin='core' "
                         "AND config_name='cmsbridge_groups'")
        require(re.fullmatch(r"[0-9]+(?:,[0-9]+)*", admission), "unsupported bridge group mapping")
        forum_group, = sql("forumdb",
                           f"SELECT g.id_group FROM smf_membergroups g WHERE g.id_group IN ({admission}) "
                           "AND g.id_group>2 AND g.min_posts=-1 AND NOT EXISTS ("
                           " SELECT 1 FROM smf_permissions p WHERE p.id_group=g.id_group AND p.add_deny=1 "
                           " AND (p.permission='admin_forum' OR p.permission='moderate_forum' OR p.permission LIKE 'manage%'))"
                           " AND EXISTS (SELECT 1 FROM smf_boards b WHERE FIND_IN_SET(g.id_group,b.member_groups)>0 "
                           " AND FIND_IN_SET(-1,b.member_groups)=0) ORDER BY g.id_group LIMIT 1")
        require(forum_group.isdecimal(), "no existing ordinary role matches the bridge and restricted board")
        for role in ("member", "raid-importer"):
            accounts.append(dict(role=role, username="Baseline" + secrets.token_hex(5), password=secrets.token_urlsafe(27),
                                 smf_group=int(forum_group), smf_salt=secrets.token_hex(2)))
        publish(plan, json.dumps({"identity": operation_identity(), "accounts": accounts}, indent=2))
    accounts = provision_accounts()
    if not verified.exists():
        group, = sql("portaldb", "SELECT groups_user_id FROM eqdkp10_groups_user WHERE groups_user_default=1")
        require(group.isdecimal() and int(group) > 2, "ordinary default Portal group did not verify")
        permissions = "'a_raidlogimport_dkp','a_raid_upd'"
        require(sql("portaldb", f"SELECT COUNT(*) FROM eqdkp10_auth_options WHERE auth_value IN ({permissions})") == ["2"],
                "required importer permissions are unavailable")
        for record in accounts:
            name, password, forum_group, salt = (record[k] for k in ("username", "password", "smf_group", "smf_salt"))
            email = name.lower() + "@baseline.invalid"
            smf_hash = hashlib.sha1((name.lower() + password).encode()).hexdigest()
            portal_hash = hashlib.sha512((name + password).encode()).hexdigest() + ":" + name
            forum_exists = sql("forumdb", "SELECT COUNT(*) FROM smf_members WHERE member_name=" + literal(name))
            if forum_exists == ["0"]:
                provision_write("forumdb", "START TRANSACTION; INSERT INTO smf_members "
                    "(member_name,real_name,passwd,password_salt,email_address,date_registered,is_activated,id_group,"
                    "buddy_list,message_labels,openid_uri,signature,ignore_boards) VALUES ("
                    f"{literal(name)},{literal(name)},{literal(smf_hash)},{literal(salt)},{literal(email)},"
                    f"UNIX_TIMESTAMP(),1,{forum_group},'','','','','');"
                    "UPDATE smf_settings SET value=CAST(value AS UNSIGNED)+1 WHERE variable='totalMembers'; COMMIT;")
            require(sql("forumdb", "SELECT COUNT(*) FROM smf_members WHERE member_name=" + literal(name)
                        + f" AND passwd={literal(smf_hash)} AND password_salt={literal(salt)} AND id_group={forum_group} "
                        + "AND is_activated=1") == ["1"], "new forum account did not verify")
            portal_exists = sql("portaldb", "SELECT COUNT(*) FROM eqdkp10_users WHERE username=" + literal(name))
            is_importer = record["role"] == "raid-importer"
            if portal_exists == ["0"]:
                grants = (f"INSERT INTO eqdkp10_auth_users (user_id,auth_id,auth_setting) "
                          f"SELECT @new_user,auth_id,'Y' FROM eqdkp10_auth_options WHERE auth_value IN ({permissions});"
                          if is_importer else "")
                provision_write("portaldb", "START TRANSACTION; INSERT INTO eqdkp10_users "
                    "(username,user_password,user_email,auth_account,rules,exchange_key) VALUES "
                    f"({literal(name)},{literal(portal_hash)},'','',1,{literal(secrets.token_hex(16))});"
                    f"SET @new_user=LAST_INSERT_ID(); INSERT INTO eqdkp10_groups_users (group_id,user_id) VALUES "
                    f"({group},@new_user); {grants} COMMIT;")
            require(sql("portaldb", "SELECT COUNT(*) FROM eqdkp10_users u JOIN eqdkp10_groups_users g "
                        "ON u.user_id=g.user_id WHERE u.username=" + literal(name)
                        + f" AND u.user_password={literal(portal_hash)} AND g.group_id={group}") == ["1"],
                    "new Portal account did not verify")
            require(sql("portaldb", "SELECT COUNT(*) FROM eqdkp10_auth_users a JOIN eqdkp10_users u USING (user_id) "
                        "JOIN eqdkp10_auth_options o USING (auth_id) WHERE u.username=" + literal(name)
                        + f" AND o.auth_value IN ({permissions}) AND a.auth_setting='Y'") == ["2" if is_importer else "0"],
                    "Portal importer grant set did not verify")
    require(peer_state() == peers, "peer ingress identity changed during provisioning")
    read_archives()
    if not verified.exists():
        publish(verified, json.dumps({"identity": operation_identity(), "records": team_records(accounts)}))
    handoff = dict(origin=ORIGIN, portal=ORIGIN+"/eqdkp2/", forum=ORIGIN+"/forum/",
                   accounts=[{k: row[k] for k in ("role", "username", "password")} for row in accounts])
    if destination.exists():
        require(private_json("credentials/team-vault-handoff.json") == handoff, "existing handoff differs")
    else:
        publish(destination, json.dumps(handoff, indent=2))
    release(peers, verify_provision)
    print("Both paired team accounts and importer-only grants verified. Peer listener identities matched.", flush=True)


def select_instance(port, subnet):
    require(1024 <= port <= 65535 and port not in RESERVED_PORTS, "reserved or invalid reference port")
    network = IPv4Network(subnet)
    require(network.prefixlen == 24 and network.subnet_of(IPv4Network("10.0.0.0/8")),
            "reference network allocation must be a private 10/8 IPv4 /24")
    return list(network.subnets(new_prefix=27))


def main():
    global STATE, IMAGE, DOCKER, ENGINE, MODEL, HOST, ORIGIN, PORT, REVISION, SUBNETS, FORUM_COOKIE
    actions = {
        "start-db": start_db, "restore": restore_pair, "start-web": start_web, "activate": activate,
        "smoke": smoke, "provision": provision, "adapt-localhost": adapt_localhost, "restart": restart, "stop": stop,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage-launcher", "prepare", *actions))
    parser.add_argument("state")
    parser.add_argument("image", nargs="?")
    parser.add_argument("--checkout", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--port", type=int)
    parser.add_argument("--subnet")
    parser.add_argument("--media-manifest", type=Path)
    parser.add_argument("--media-manifest-sha256")
    args = parser.parse_args()
    require(args.action == "prepare" or not (args.media_manifest or args.media_manifest_sha256),
            "media manifest is only accepted for prepare")
    STATE = Path(args.state)
    require(STATE.resolve(strict=True) == STATE and STATE.parent == PROJECT / ".local"
            and re.fullmatch(r"portal-smf-reference\.[A-Za-z0-9]+", STATE.name)
            and STATE.is_dir() and STATE.stat().st_uid == os.geteuid()
            and stat.S_IMODE(STATE.stat().st_mode) == 0o700, "expected owned reference state under project .local")
    MODEL = "stressfrei-portal-smf-" + hashlib.sha256(os.fsencode(STATE)).hexdigest()[:16]
    install = PROJECT / "dev"
    binding = json.loads((install / "dev.json").read_text())["engine"]
    require(binding["context"] == "devteam-stressfrei" and binding["rootless"], "unexpected engine binding")
    runner = runpy.run_path(str(install / "helpers/dev-runner.py"))
    ENGINE = runner["Engine"](binding)
    DOCKER = ENGINE.command
    os.umask(0o077)
    locks = [STATE / "lifecycle.lock"]
    if args.action in {"start-db", "start-web"}:
        locks.append(STATE.parent / ".portal-smf-reference.lock")
    with ExitStack() as stack:
        for path in locks:
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            lock = stack.enter_context(os.fdopen(fd, "rb"))
            metadata = os.fstat(fd)
            require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == os.geteuid()
                    and stat.S_IMODE(metadata.st_mode) == 0o600, "invalid baseline lifecycle lock")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "stage-launcher":
            require(args.image is None and None not in (args.checkout, args.revision, args.port, args.subnet),
                    "staging requires an exact checkout, revision, port and network allocation")
            select_instance(args.port, args.subnet)
            select_source(args.checkout, args.revision)
            tooling = HERE.parents[2]
            commit = git(tooling, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
            select_source(tooling, commit)
            selection = {"checkout": str(args.checkout), "revision": args.revision, "tooling": commit,
                         "port": args.port, "subnet": args.subnet, "state": STATE.name, "model": MODEL}
            stage_launcher(selection, tooling)
            return

        require(not any((args.checkout, args.revision, args.port, args.subnet))
                and args.image is not None and re.fullmatch(r"sha256:[a-f0-9]{64}", args.image),
                "expected the staged selection and an immutable image ID")
        IMAGE = args.image
        selection = private_json("selection.json")
        operator = STATE / "image-launcher/helpers/operator"
        require(HERE == operator / "tools/dev-environment/portal-smf-baseline"
                and selection["state"] == STATE.name and selection["model"] == MODEL
                and capture_digest(operator) == selection["operator_sha256"]
                and hashlib.sha256((install / "dev.json").read_bytes()).hexdigest() == selection["engine"],
                "staged operator, state or engine binding differs")
        PORT, REVISION = selection["port"], selection["revision"]
        SUBNETS = select_instance(PORT, selection["subnet"])
        HOST = f"localhost:{PORT}"
        ORIGIN = "http://" + HOST
        FORUM_COOKIE = f"stressfrei_smf_{PORT}"
        if args.action == "prepare":
            prepare(selection, args.media_manifest, args.media_manifest_sha256)
        else:
            if args.action != "restart":
                verify_prepared_model()
            actions[args.action]()


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        print(f"Baseline stopped: local filesystem or listener operation failed ({error.errno})", file=sys.stderr)
        sys.exit(1)
    except (ValueError, KeyError) as error:
        print(f"Baseline stopped: {error}", file=sys.stderr)
        sys.exit(1)
