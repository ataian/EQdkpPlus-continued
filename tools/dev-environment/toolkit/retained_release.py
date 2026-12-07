"""Install or roll back the logging correction on the retained pre-import clone."""

import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import stat
import subprocess
import sys
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import publication
from stage import digest, manifest, read_regular

CHECKPOINTS = ("isolation-approved", "canary-complete", "restore-attempted", "import-complete",
               "comparison-complete", "archive-counts-complete", "retained-db", "attendance-before.json")
RENDER_STAMPS = {"compose.yaml", "helpers/portal.sh", "helpers/stressfrei/portal_ops.py"}
PORTAL_LABEL = "org.stressfrei.candidate"


class GateError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise GateError(reason)


def private_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and path.resolve() == path and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700, "private directory ownership or mode changed")


def owned_file(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and path.resolve() == path and info.st_uid == os.geteuid(),
            "private file ownership or type changed")
    return info


def markers(ops, revision):
    return {
        ops.PRIVATE / "owner": (f"{revision}\n{ops.MODEL}\n", 0o600),
        ops.PRIVATE / "synthetic-runtime": (revision + "\n", 0o444),
        ops.CACHE / "safe-settings-complete": (revision, 0o600),
        ops.READY: (revision, 0o444),
    }


def check_markers(ops, current, other=None):
    alternatives = markers(ops, other) if other else {}
    released = os.path.lexists(ops.READY)
    for path, expected in markers(ops, current).items():
        if path == ops.READY and other and not released:
            continue
        info = owned_file(path)
        matches = path.read_text(), stat.S_IMODE(info.st_mode)
        require(matches == expected or (not released and matches == alternatives.get(path)),
                "unexpected retained release marker")


def replace_marker(path, text, mode):
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / "marker"
        staged.write_text(text)
        staged.chmod(mode)
        staged.replace(path)


def retained_snapshot(ops, bound, origin):
    private_directory(ops.PRIVATE)
    private_directory(ops.CACHE)
    credentials = ops.PRIVATE / "credentials"
    private_directory(credentials)
    db = bound.resources().get("db", {})
    require(db.get("State", {}).get("Running") and db["State"].get("Health", {}).get("Status") == "healthy",
            "retained database is unavailable")
    inode = bound.dc("exec", "-T", "db", "stat", "-c", "%d:%i", "/var/lib/mysql/" + ops.DATABASE).decode().strip()
    require(re.fullmatch(r"[a-f0-9]{64}", db["Id"]) and re.fullmatch(r"[0-9]+:[0-9]+", inode),
            "invalid retained database identity")
    for checkpoint in CHECKPOINTS:
        owned_file(ops.CACHE / checkpoint)
    entries = {name: (ops.CACHE / name).read_bytes() for name in CHECKPOINTS}
    require(entries["retained-db"] == f"{db['Id']}\n{inode}".encode()
            and entries["archive-counts-complete"] == origin.encode()
            and entries["canary-complete"] == origin.encode()
            and bound.sql("SELECT @@hostname;") == [entries["isolation-approved"].decode()],
            "database or original restore evidence differs")
    require([bound.sql(ops.RAID_ROWS), bound.sql(ops.ATTENDEE_ROWS)]
            == json.loads(entries["attendance-before.json"]), "raid or attendance differs from the pre-import baseline")
    private_files = {}
    for path in sorted([*(credentials.iterdir()), ops.PRIVATE / "web/config.php"]):
        info = owned_file(path)
        private_files[str(path.relative_to(ops.PRIVATE))] = [
            info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode,
        ]
    return {"checkpoints": {name: digest(value) for name, value in entries.items()},
            "files": digest(json.dumps(private_files, sort_keys=True).encode())}


def close_portal(ops, bound):
    ops.READY.unlink(missing_ok=True)
    if bound.resources().get("portal", {}).get("State", {}).get("Running"):
        bound.dc("stop", "--timeout", "10", "portal")
    require(not bound.resources().get("portal", {}).get("State", {}).get("Running"), "Portal is still running")
    ops.require_no_listener()
    print("Portal closed for the retained release")


def reopen_portal(release, revision, recorded):
    ops, bound = release.operator(revision)
    require(retained_snapshot(ops, bound, release.old) == recorded, "retained state changed while Portal was closed")
    require(not os.path.lexists(ops.READY), "Portal readiness must be closed")
    current = markers(ops, revision)
    for path in (ops.PRIVATE / "owner", ops.PRIVATE / "synthetic-runtime"):
        replace_marker(path, *current[path])
    ops.require_owned()
    resolved = bound.inspect_model()
    ops.start_guard(ops.PROJECT, ops.MODEL, bound.source, resolved)
    bound.dc("up", "-d", "--no-deps", "--no-build", "--force-recreate", "--", "portal")
    bound.readback()
    require(bound.resources()["portal"]["Config"]["Labels"].get(PORTAL_LABEL) == revision,
            "running Portal revision differs")
    ops.safe_state(bound)
    ops.verify_closed()
    require(retained_snapshot(ops, bound, release.old) == recorded, "database or checkpoints changed before release")
    for path in (ops.CACHE / "safe-settings-complete", ops.READY):
        replace_marker(path, *current[path])
    print("Portal released with unchanged database and pre-import evidence")


def apply(release):
    require(not os.path.lexists(release.journal), "this bundle already recorded a transition")
    require(release.installed() == release.old, "application requires the original installation")
    release.verify_projection(release.new)
    ops, bound = release.operator(release.old)
    ops.require_owned()
    check_markers(ops, release.old)
    bound.readback()
    require(bound.resources()["portal"]["Config"]["Labels"].get(PORTAL_LABEL) == release.old,
            "original running Portal revision differs")
    ops.safe_state(bound)
    recorded = retained_snapshot(ops, bound, release.old)
    publication.write_json(release.journal, {"candidate": release.new, "state": recorded})
    close_portal(ops, bound)
    release.install(release.new)
    reopen_portal(release, release.new, recorded)


def rollback(release):
    owned_file(release.journal)
    journal = json.loads(release.journal.read_text())
    require(journal["candidate"] == release.new, "recovery record is for a different candidate")
    revision = release.installed()
    release.verify_projection(release.old)
    ops, bound = release.operator(revision)
    recorded = journal["state"]
    require(retained_snapshot(ops, bound, release.old) == recorded, "retained state changed before rollback")
    # A failed publication can leave the other revision in the closed markers.
    owner = (ops.PRIVATE / "owner").read_text().splitlines()[0]
    require(owner in {release.old, release.new}, "unknown retained owner")
    check_markers(ops, owner, release.old if owner == release.new else release.new)
    portal = bound.resources().get("portal")
    require(portal is None or portal["Config"]["Labels"].get(PORTAL_LABEL) in {release.old, release.new},
            "running Portal revision is outside the rollback scope")
    close_portal(ops, bound)
    if revision != release.old:
        release.install(release.old)
    reopen_portal(release, release.old, recorded)


def verify_release_scope(bundle, old, new):
    def files(root):
        return {str(path.relative_to(root)): read_regular(path) for path in root.rglob("*") if path.is_file()}

    prior = files(bundle / "rollback-render")
    candidate = files(bundle / "render")
    require(prior.keys() == candidate.keys(), "retained release changes the installed file set")
    for name, (payload, mode) in prior.items():
        if name == "AGENTS.md":
            continue
        if name in RENDER_STAMPS:
            payload = payload.replace(old.encode(), new.encode())
        if name == "helpers/portal.ini":
            require(b",error_log," in payload, "expected the original logging restriction")
            payload = payload.replace(b",error_log,", b",")
        require(candidate[name] == (payload, mode), "retained release contains an unrelated runtime change")
    require(manifest(bundle / "toolkit") == manifest(bundle / "rollback-toolkit"),
            "retained release changes the launcher toolkit")


class Release:
    def __init__(self, project, bundle, binding):
        self.project = project
        self.bundle = bundle
        self.binding = binding
        self.old = publication.LOGGING_PRIOR
        self.new = publication.LOGGING_TARGET
        self.journal = bundle / "retained-release.json"
        private_directory(bundle)
        require(bundle.parent == project / ".local", "use a private bundle directly under the project local directory")
        require(stat.S_IMODE(owned_file(binding).st_mode) == 0o600, "use the private approved engine binding")
        self.digests = [manifest(bundle / name) for name in ("render", "toolkit", "rollback-render", "rollback-toolkit")]
        verify_release_scope(bundle, self.old, self.new)

    def verify_publication(self, verb):
        config, _ = read_regular(self.project / "dev/dev.json")
        binding, _ = read_regular(self.binding)
        require(json.loads(config)["engine"] == json.loads(binding), "approved engine binding differs")
        publication.main(verb, self.project, self.new, self.bundle, *self.digests, historical_logging=True)

    def verify_approvals(self):
        record = self.bundle / "before"
        private_directory(record)
        for name in ("approved-before.json", "rollback-before.json"):
            require(set(json.loads(read_regular(record / name)[0])) == {"files"}, "expected file-only publication approval")

    def verify_install(self, revision):
        verb = "readback" if revision == self.new else "rollback-readback"
        self.verify_publication(verb)

    def verify_projection(self, revision):
        runner = runpy.run_path(str(self.project / "dev/helpers/dev-runner.py"))
        try:
            source = runner["stressfrei_source"](self.project, self.project / "src/portal",
                                                revision=revision, prepare=False)
        except (runner["Invalid"], OSError, subprocess.SubprocessError) as error:
            raise GateError("exact source projection did not verify") from error
        require(source.is_dir(), "exact source projection is absent")

    def installed(self):
        guide = self.project / "dev/AGENTS.md"
        match = re.search(r"^Installed candidate `([a-f0-9]{40})`\.", guide.read_text(), re.M)
        require(match and match[1] in {self.old, self.new}, "installed guide has an unexpected revision")
        self.verify_install(match[1])
        return match[1]

    def operator(self, revision):
        root = self.project / "dev/helpers"
        sys.path.insert(0, str(root / "stressfrei"))
        try:
            ops = SimpleNamespace(**runpy.run_path(str(root / "stressfrei/portal_ops.py")))
        finally:
            sys.path.pop(0)
        require(ops.CANDIDATE == revision, "installed operator revision differs")
        ops.start_guard = runpy.run_path(str(root / "dev-runner.py"))["verify_stressfrei_start"]

        def verify_closed():
            connection = ops.http.client.HTTPConnection("127.0.0.1", 18083, timeout=5)
            try:
                connection.request("GET", "/")
                require(connection.getresponse().status == 403, "unverified Portal served application traffic")
            finally:
                connection.close()

        ops.verify_closed = verify_closed
        return ops, ops.Bound()

    def install(self, revision):
        rolling_back = revision == self.old
        toolkit, render, approval = (("rollback-toolkit", "rollback-render", "rollback-before.json") if rolling_back
                                     else ("toolkit", "render", "approved-before.json"))
        self.verify_install(self.new if rolling_back else self.old)
        print("Publishing the verified prior assets" if rolling_back else "Publishing the verified candidate assets", flush=True)
        result = subprocess.run(
            [sys.executable, "-B", self.bundle / toolkit / "scripts/install.py", "--project", self.project,
             "--engine", self.binding, "--rendered", self.bundle / render, "--before", self.bundle / "before" / approval],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
        )
        require(result.returncode == 0, f"staged installer exited {result.returncode} during retained release")
        self.verify_install(revision)


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def recover_prepared_publication(operators):
    dev, _ = operators[0]
    receipt = dev.prepared_release_receipt()
    pending = receipt.with_suffix(".recovering")
    committed = os.path.lexists(receipt)
    if os.path.lexists(pending):
        require(not committed and dev.read_checkpoint(pending) == dev.prepared_release_proof(),
                "pair recovery receipt differs")
    elif committed:
        dev.verify_prepared_release()
    else:
        return
    published = []
    for ops, bound in operators:
        if os.path.lexists(ops.READY):
            require(stat.S_IMODE(owned_file(ops.READY).st_mode) == 0o444
                    and ops.READY.read_text() == bound.revision, "committed readiness differs")
            published.append(ops.READY)
    if committed:
        receipt.rename(pending)
    # Withdraw ordinary reopen authorization before touching either live gate.
    sync_directory(receipt.parent)
    for path in published:
        path.unlink()
        sync_directory(path.parent)


def publish_prepared_pair(operators):
    dev, _ = operators[0]
    receipt = dev.prepared_release_receipt()
    pending = receipt.with_suffix(".recovering")
    files = [(ops, ops.READY, bound.revision, 0o444) for ops, bound in operators]
    require(not any(os.path.lexists(path) for _, path, _, _ in files), "both Portals must be closed")
    require(not os.path.lexists(receipt), "pair release must be withdrawn before fresh publication")
    with ExitStack() as staging:
        staged = []
        for ops, path, value, mode in files:
            directory = staging.enter_context(TemporaryDirectory(dir=ops.PRIVATE))
            checkpoint = Path(directory) / path.name
            ops.publish_checkpoint(checkpoint, value, mode)
            staged.append((checkpoint, path))
        if os.path.lexists(pending):
            require(dev.read_checkpoint(pending) == dev.prepared_release_proof(), "pair recovery receipt differs")
            pending.rename(receipt)
        else:
            dev.publish_checkpoint(receipt, dev.prepared_release_proof())
        dev.verify_prepared_release()
        with receipt.open("rb") as stream:
            os.fsync(stream.fileno())
        sync_directory(receipt.parent)
        # A visible gate always has a committed pair receipt, even if the second link never runs.
        for checkpoint, path in staged:
            os.link(checkpoint, path)


def verify_prepared_pair(operators, selector, original_settings, *, closed):
    for ops, bound in operators:
        if closed:
            ops.verify_closed_runtime(bound)
        else:
            bound.readback()
            ops.safe_state(bound)
            ops.verify_prepared_layouts(bound)
        ops.verify_original_auth_settings(bound, original_settings)
        ops.verify_prepared_cleanup_totals(bound)
        container = ops.verify_database(bound).splitlines()[0]
        protected = ops.verify_signin_pair_receipt(ops.verify_prepared_receipts(bound))
        require(ops.account_rows_digest(bound, container, without_remembered=True) == protected,
                "protected account, factor or permission data differs")
        require(bound.sql(f"SELECT COUNT(*) FROM eqdkp10_users WHERE {ops.SIGNIN_KEYS}; "
                          f"SELECT COUNT(*) FROM eqdkp10_sessions WHERE {selector};",
                          container=container) == ["0", "0"], "prepared sign-in readback differs")
        ops.report_revision(bound, ops.retained_evidence(bound))


def retire_prepared_pair(operators, selector, imported_count, original_settings):
    proofs = []
    for ops, bound in operators:
        ops.verify_original_auth_settings(bound, original_settings)
        pending = os.path.lexists(ops.CACHE / ops.SIGNIN_PENDING)
        proof = (ops.recover_signin_retirement(bound, selector) if pending
                 else ops.plan_signin_retirement(bound, selector, imported_count))
        proofs.append(proof)
    require(proofs[0][0] != proofs[1][0] and tuple(proofs[0][1:3]) == tuple(proofs[1][1:3]),
            "retained targets or original protected rows differ")
    return {str(ops.PORT): (proof if len(proof) == 3 else
                            ops.retire_prepared_signin(bound, selector, imported_count, proof))
            for (ops, bound), proof in zip(operators, proofs, strict=True)}


def prepared_pair(project, bundle, binding, action):
    private_directory(bundle)
    require(bundle.parent == project / ".local" and stat.S_IMODE(owned_file(binding).st_mode) == 0o600,
            "expected the private staged comparison bundle and binding")
    checkout = project / "src/portal"
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "--verify", "HEAD"]).decode().strip()
    renderer = runpy.run_path(str(Path(__file__).resolve().parents[1] / "render.py"))
    names = ("render", "toolkit", "rollback-render", "rollback-toolkit")
    publication.main("readback", project, revision, bundle, *(manifest(bundle / name) for name in names),
                     enrollment=renderer["PREPARED_ENROLLMENT"], prepared_accounts=True, retained_prepared=True)
    require(json.loads(read_regular(project / "dev/dev.json")[0])["engine"]
            == json.loads(read_regular(binding)[0]), "retained engine binding differs")
    reference = project / ".local/php83-main/runtime"
    with TemporaryDirectory(dir=bundle) as directory:
        canonical = Path(directory) / "reference"
        renderer["render"](project, checkout, revision, canonical, reference_port=18084,
                           prepared_accounts=True, retained_prepared=True)
        require(manifest(canonical) == manifest(reference) == manifest(bundle / "reference"),
                "installed reference differs from the staged comparison")

    operators = []
    for runtime in (project / "dev", reference):
        helper = runtime / "helpers/stressfrei/portal_ops.py"
        sys.path.insert(0, str(helper.parent))
        try:
            ops = SimpleNamespace(**runpy.run_path(str(helper)))
        finally:
            sys.path.pop(0)
        require(ops.RETAINED_PREPARED and ops.INSTALL_REVISION == revision,
                "installed comparison operator revision differs")
        ops.require_candidate()
        operators.append((ops, ops.Bound()))
    (dev, _), (ref, _) = operators
    require(dev.PORT == 18083 and ref.PORT == 18084 and dev.PRIVATE != ref.PRIVATE
            and dev.CACHE != ref.CACHE and dev.signin_pair_receipt() == ref.signin_pair_receipt(),
            "retained comparison scope differs")

    with ExitStack() as locks:
        for ops, bound in operators:
            locks.enter_context(bound.lifecycle(project))
            ops.require_owned()
            if not ops.REFERENCE:
                ops.require_selection(bound.revision)
        source = dev.resolve_input(project / "database", dev.ARCHIVE_HASH)
        worker = runpy.run_path(str(project / "dev/helpers/stressfrei/restore.py"))
        with source.open("rb") as stream:
            compressed = worker["archive"](stream, dev.ARCHIVE_HASH)
        original_settings = worker["original_auth_settings"](compressed)
        salt = secrets.token_hex(16)
        imported = worker["imported_session_selectors"](compressed, salt.encode())
        literals = ",".join(f"'{value}'" for value in sorted(imported))
        selector = f"SHA2(CONCAT('{salt}',HEX(session_id),':',session_start),256) IN ({literals})"
        if action == "release-prepared-pair":
            recover_prepared_publication(operators)
        if action != "readback-prepared-pair":
            require(not any(os.path.lexists(ops.READY) for ops, _ in operators), "both Portals must be closed")
            for ops, _ in operators:
                connection = http.client.HTTPConnection("127.0.0.1", ops.PORT, timeout=5)
                try:
                    connection.request("GET", "/")
                    require(connection.getresponse().status == 403, "retained public readiness must be closed")
                finally:
                    connection.close()
        if action == "retire-prepared-pair":
            require(not os.path.lexists(dev.signin_pair_receipt()), "sign-in retirement already recorded")
            pair = retire_prepared_pair(operators, selector, len(imported), original_settings)
            dev.resolve_input(project / "database", dev.ARCHIVE_HASH)
            dev.publish_checkpoint(dev.signin_pair_receipt(), json.dumps(pair))
            print("Both one-time retirements verified while closed. Original Portal archive pin reverified")
        else:
            release = action == "release-prepared-pair"
            verify_prepared_pair(operators, selector, original_settings, closed=release)
            dev.resolve_input(project / "database", dev.ARCHIVE_HASH)
            if release:
                publish_prepared_pair(operators)
            print("Both retained databases, protected rows, exact global authentication and factor settings, sign-in retirement, layouts and cleanup verified")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        verb, bundle, binding = sys.argv[1:]
        project = Path(__file__).resolve().parents[5]
        if verb in {"retire-prepared-pair", "readback-prepared-pair", "release-prepared-pair"}:
            prepared_pair(project, Path(bundle), Path(binding), verb)
            sys.exit(0)
        require(verb in {"capture", "apply", "rollback"}, "unknown retained release action")
        release = Release(project, Path(bundle), Path(binding))
        if verb == "capture":
            release.verify_publication("capture")
        else:
            release.verify_approvals()
            cache = project / ".local/dev-cache/stressfrei-phase1"
            private_directory(cache)
            lock = cache / "lock"
            owned_file(lock)
            with lock.open("r") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                (apply if verb == "apply" else rollback)(release)
    except GateError as error:
        sys.exit(f"Retained release stopped: {error}")
    except (OSError, ValueError, AssertionError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Retained release stopped during verification or execution ({type(error).__name__})")
