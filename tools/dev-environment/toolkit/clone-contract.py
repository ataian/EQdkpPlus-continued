"""Portless controls for the local Portal clone."""

import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import runpy
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import portal_ops
import restore
from restore import Rejected, scan

assert portal_ops.PRIVATE.name == "portal-state-php83", "development would reuse the retained Portal state"

schema = b"CREATE TABLE `eqdkp10_example` (`id` INT) ENGINE=InnoDB;\n"
directive = b"/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;\n"
emitted = BytesIO()
assert scan(gzip.compress(b"--\n-- fixture\n" + directive + schema), emitted.write) == {"eqdkp10_example": 0}
assert emitted.getvalue() == schema
try:
    scan(gzip.compress(schema + b"/*!40101 SET GLOBAL SQL_MODE='' */;\n"))
except Rejected:
    pass
else:
    raise AssertionError("restore accepted a global setting")
print("Clone dump syntax and session directive controls passed")

session_id = b"a" * 40
salt = b"synthetic-session-selector"
salt = b"fixture-salt"
source = gzip.compress(b"CREATE TABLE `eqdkp10_sessions` (\n  `session_id` CHAR(40),\n"
                       b"  `session_start` INT\n) ENGINE=InnoDB;\n"
                       b"INSERT INTO `eqdkp10_sessions` VALUES ('" + session_id + b"',123);\n")
def selector_identity(timestamp):
    return hashlib.sha256(salt + session_id.hex().upper().encode() + b":" + timestamp).hexdigest()


assert restore.imported_session_selectors(source, salt) == {selector_identity(b"123")}
assert selector_identity(b"124") not in restore.imported_session_selectors(source, salt)
print("Session retirement selects the source row identity without selecting a new row with different creation time")


def rejected(call, reason, *args):
    try:
        call(*args)
    except Rejected as error:
        assert str(error) == reason
    else:
        raise AssertionError(reason)


server = "0123456789ab"
address = "192.0.2.10"
with patch.object(restore.subprocess, "Popen") as process:
    mysql = process.return_value.__enter__.return_value
    mysql.wait.return_value = 0
    restore.stream_import(gzip.compress(schema), address, server)
    process.assert_called_once()
    assert {"--host=" + address, "--skip-reconnect", "--skip-force"} <= set(process.call_args.args[0])
    written = [call.args[0] for call in mysql.stdin.write.call_args_list]
    assert b"NOT EXISTS (SELECT 1 FROM information_schema.TABLES" in written[0]
    assert b"invalid restore target" in written[0] and server.encode() in written[0]
    assert schema.strip() in b"".join(written[1:-1])
    assert server.encode() in written[-1]
with patch.object(restore.subprocess, "run") as process:
    process.return_value = subprocess.CompletedProcess([], 0, b"eqdkp10_example\tBASE TABLE\nphase1-counts\n0\n")
    restore.compare({"eqdkp10_example": 0}, address, server)
    process.assert_called_once()
    sql = process.call_args.kwargs["input"]
    assert sql.count(server.encode()) == 2 and b"FROM information_schema.TABLES" in sql
    assert b"SELECT COUNT(*) FROM `eqdkp10_example`;" in sql
    process.return_value = subprocess.CompletedProcess([], 1)
    rejected(restore.compare, "target comparison query failed", {"eqdkp10_example": 0}, address, server)
with TemporaryDirectory() as directory:
    state = Path(directory)
    (state / "isolation-approved").write_text(server)
    expected = restore.EXPECTED | {f"eqdkp10_example{i}": 0 for i in range(58)}
    with patch.object(restore, "STATE", state), patch.object(restore, "archive"), \
            patch.object(restore, "scan", return_value=expected), \
            patch.object(restore, "stream_import", side_effect=Rejected("SQL client failed")) as stream:
        rejected(restore.main, "wrong approved server identity", "import", address, "ffffffffffff")
        rejected(restore.main, "expected one completed import", "compare", address, server)
        stream.assert_not_called()
        assert not (state / "restore-attempted").exists()
        rejected(restore.main, "SQL client failed", "import", address, server)
        assert (state / "restore-attempted").is_file()
        assert not (state / "import-complete").exists()
        rejected(restore.main, "restore already attempted for this target", "import", address, server)
        rejected(restore.main, "expected one completed import", "compare", address, server)
        assert not (state / "comparison-complete").exists()
print("Recorded MariaDB command order binds write admission and counts to their own sessions. Failed writes stay single-use.")

login = Path("/workspace/templates/base_template/login.html").read_text()
password_limit = int(re.search(r'name="password"[^>]+maxlength="([0-9]+)"', login)[1])
with TemporaryDirectory() as directory:
    private = Path(directory)
    credentials = private / "credentials"
    credentials.mkdir()
    ready = private / "ready"
    ready.touch()
    with patch.multiple(portal_ops, PRIVATE=private, READY=ready, PREPARED_ACCOUNTS=True):
        bound = Mock()
        for provision in (portal_ops.provision_importer, portal_ops.provision_member):
            rejected(provision, "prepared account mode does not provision users", bound)
        bound.sql.assert_not_called()
    with patch.multiple(portal_ops, PRIVATE=private, READY=ready, PREPARED_ACCOUNTS=False):
        portal_ops.provision_importer(Mock(sql=Mock(return_value=["2"])))
    browser = credentials / "browser.json"
    assert 0 < len(json.loads(browser.read_text())["password"]) <= password_limit, "importer password exceeds login field"
    assert browser.stat().st_mode & 0o777 == 0o600
print("Local importer credential fits the shipped login form")

assets = Path("/workspace/tools/dev-environment")
with TemporaryDirectory() as directory:
    subprocess.run(
        ["php", "-c", assets / "helpers/portal.ini", assets / "toolkit/logger-contract.php"],
        cwd=directory, stderr=subprocess.DEVNULL, check=True,
    )
with TemporaryDirectory() as directory:
    fixture = Path(directory)
    (fixture / "admin").mkdir()
    (fixture / "includes").mkdir()
    (fixture / "includes/common.php").write_text("<?php bootstrapItemsFixture();\n")
    subprocess.run(
        ["php", assets / "toolkit/raidlog-items-contract.php"],
        cwd=fixture / "admin", stderr=subprocess.DEVNULL, check=True,
    )
runpy.run_path(str(assets / "toolkit/retained-release-contract.py"))
runpy.run_path(str(assets / "toolkit/clone-lifecycle-contract.py"))

with TemporaryDirectory(prefix="stressfrei-calendar-contract-") as directory:
    fixture = Path(directory)
    (fixture / "libraries").symlink_to("/workspace/libraries")
    (fixture / "common.php").write_text("<?php require '/workspace/core/core.functions.php';\n")

    def calendar(mode):
        result = subprocess.run(
            ["php", "-d", "display_errors=stderr", assets / "toolkit/calendar-data-contract.php", mode],
            cwd=fixture, capture_output=True, text=True,
        )
        assert result.returncode == 0, (mode, result.stderr)
        return result

    cipher = calendar("legacy-cipher")
    assert cipher.stdout == "Calendar cipher preserved legacy wire bytes" and not cipher.stderr, cipher.stderr
    print(cipher.stdout)

    styles = calendar("exchange-styles")
    assert 'href="http://fixture.invalid/index.php?view=article&page=2&style=12">Málaga</a>' in styles.stdout
    assert not styles.stderr, styles.stderr
    print("Portal style chooser preserved the localized label and current page without PHP diagnostics")

    incoming = calendar("incoming")
    received = json.loads(incoming.stdout)
    assert [
        (event["title"], event["start"], event["end"], event["allDay"])
        for event in received["events"]
    ] == [
        ("Málaga & a folded summary", "2026-10-03 12:30", "2026-10-03 14:15", False),
        ("All-day synthetic", "2026-10-30 00:00", "2026-11-00 00:00", True),
    ], f"Incoming calendar dates or text differ: {received}"
    assert received["version"] == "iCalcreator 2.40.10"
    assert not incoming.stderr, incoming.stderr

    duration = calendar("incoming-duration")
    duration_events = {event["title"]: (event["start"], event["end"], event["allDay"])
                       for event in json.loads(duration.stdout)["events"]}
    assert duration_events["Duration without explicit end"] == ("2026-10-03 00:00", None, True), duration_events
    assert duration_events["Málaga & a folded summary"] == ("2026-10-03 12:30", "2026-10-03 14:15", False)
    assert not duration.stderr, duration.stderr
    print("Incoming duration-only event keeps the legacy all-day presentation beside its timed control")

    mixed = calendar("incoming-custom-zone")
    mixed_events = {event["title"]: (event["start"], event["end"], event["allDay"])
                    for event in json.loads(mixed.stdout)["events"]}
    note = received["events"][0]["note"]
    assert (note == "One<br />\nTwo &amp; three<br />\n&lt;four&gt;" and mixed_events == {
        "Feed-defined timezone": ("2026-10-02 09:00", "2026-10-02 10:00", False),
        "Málaga & a folded summary": ("2026-10-03 12:30", "2026-10-03 14:15", False),
        "All-day synthetic": ("2026-10-30 00:00", "2026-11-00 00:00", True),
    }), (note, mixed_events)
    assert not mixed.stderr, mixed.stderr

    raid_controls = {
        "appointment-form": "Native appointment form preserved its private fields, widgets and raid templates",
        "appointment-edit-saved": "Appointment edit invitation policy preserved",
        "appointment-edit-failed": "Appointment edit invitation policy preserved",
        "invited-raid-groups": "[false,true,false,false,true,true,true]",
        "attendee-writer": "Production attendee writer preserved status and native same-status edits with audited success and bounded rejection",
        "raid-logs": "Native raid log handler preserved audit-scoped rows and gated the event title",
        "moderator-add-unsigned": "Native moderator batch notified only the accepted attendance write",
    }
    raid_failures = {}
    for mode, expected in raid_controls.items():
        result = calendar(mode)
        if result.stderr or result.stdout != expected:
            raid_failures[mode] = (result.stdout, result.stderr)
    assert not raid_failures, raid_failures
    print(raid_controls["attendee-writer"])
    print(raid_controls["raid-logs"])
    print(raid_controls["moderator-add-unsigned"])

    signup_modes = ("signup-single", "signup-single-group", "signup-single-failed", "signup-bulk", "signup-bulk-mixed", "signup-bulk-failed",
                    "signup-single-private", "signup-bulk-private",
                    "signup-unlinked", "signup-outside-scope")
    signup_failures = {}
    for mode in signup_modes:
        result = subprocess.run(
            ["php", "-d", "display_errors=stderr", assets / "toolkit/calendar-data-contract.php", mode],
            cwd=fixture, capture_output=True, text=True,
        )
        expected = "Private event" if mode == "signup-single-private" else "Signup policy preserved"
        if result.returncode or result.stderr or result.stdout != expected:
            signup_failures[mode] = (result.stdout, result.stderr)
    assert not signup_failures, signup_failures
    print("Selected raid signup preserved ordinary writes and stopped denied cases at the policy boundary")

    for participant in ("attendee", "guest"):
        dragdrop = calendar(f"dragdrop-{participant}")
        is_guest = "true" if participant == "guest" else "false"
        expected = f"classid: 3  / attendeeid: 17 / is guest: {is_guest} / NEW role: 2 / NEW status: 1"
        assert dragdrop.stdout == expected and not dragdrop.stderr, (participant, dragdrop)
    raid_template = Path("/workspace/templates/base_template/calendar/viewcalraid.html").read_text()
    drop = raid_template.split("drop: function(event, ui) {", 1)[1].split("<!-- ENDIF -->", 1)[0]
    assert drop.index(".detach()") < drop.index("$.post(") < drop.index("movesuccessmsg")
    assert ".fail(" in drop and "moveerrormsg" in drop
    print("Native drag and drop preserves the inherited response and optimistic move")

    native = calendar("native")
    events = json.loads(native.stdout)["events"]
    assert [event["url"] for event in events] == ["/calendarevent/Málaga synthetic appointment-45"]
    assert not native.stderr, native.stderr

    raid_render = calendar("raid-render")
    assert raid_render.stdout == "Native raid rendering preserved status counts, member controls, character lookup and role icons"
    assert not raid_render.stderr, raid_render.stderr
    print(raid_render.stdout)

    negative_regressions = {
        "exchange-no-host": subprocess.run(
            ["php", "-d", "display_errors=stderr", assets / "toolkit/calendar-data-contract.php", "exchange-no-host"],
            cwd=fixture, capture_output=True, text=True,
        ),
        "offline-tooltip": subprocess.run(
            ["php", "-c", assets / "helpers/portal.ini", "-d", "log_errors=0", "-d", "display_errors=stderr",
             assets / "toolkit/calendar-data-contract.php", "offline-tooltip"],
            cwd=fixture, capture_output=True, text=True,
        ),
    }
    assert all(result.returncode == 0 for result in negative_regressions.values()), {
        mode: result.stderr for mode, result in negative_regressions.items() if result.returncode
    }
    tooltip = negative_regressions["offline-tooltip"]
    assert tooltip.stdout == "Offline raid tooltip used local data" and not tooltip.stderr
    print(tooltip.stdout)

    def event_uid(result):
        lines = result.stdout.splitlines()
        assert lines.count("BEGIN:VEVENT") == lines.count("END:VEVENT") == 1, lines
        event = lines[lines.index("BEGIN:VEVENT") + 1:lines.index("END:VEVENT")]
        uids = [line.removeprefix("UID:") for line in event if line.startswith("UID:")]
        assert len(uids) == 1 and not result.stderr, (uids, result.stderr)
        return uids[0]

    uids = {}
    for mode in ("single", "exchange", "single-group", "exchange-group", "single-no-host", "exchange-no-host"):
        result = negative_regressions.get(mode) or calendar(mode)
        lines = result.stdout.splitlines()
        assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
        assert lines.count("BEGIN:VEVENT") == 1
        assert "X-WR-TIMEZONE:Europe/Berlin" in lines and "TZID:Europe/Berlin" in lines
        assert "DTSTART:20261003T103000Z" in lines and "DTEND:20261003T121500Z" in lines
        assert "SUMMARY:Guild’s A & B" in lines
        assert any(line.startswith("DESCRIPTION:Synthetic note") for line in lines)
        assert "BEGIN:VALARM" not in lines
        uids[mode] = event_uid(result)
        assert not result.stderr, result.stderr
    for mode, prefix in (("single", "event"), ("exchange", "feed")):
        assert re.fullmatch(rf"{prefix}-42@[0-9a-f]{{32}}\.eqdkp\.invalid", uids[mode])
        assert uids[mode] == uids[f"{mode}-group"] == uids[f"{mode}-no-host"] == event_uid(calendar(mode))
    namespace = uids["exchange"].split("@")[1]
    assert uids["single"] == f"event-42@{namespace}"

    edited = calendar("exchange-edited")
    assert event_uid(edited) == uids["exchange"]
    assert "SUMMARY:Edited fixture raid" in edited.stdout and "DTSTART:20261003T113000Z" in edited.stdout
    other_installation = event_uid(calendar("exchange-other-installation"))
    assert re.fullmatch(r"feed-42@[0-9a-f]{32}\.eqdkp\.invalid", other_installation)
    assert other_installation != uids["exchange"]

    for mode, expected in (("exchange-denied", "Permission denied"),
                           ("single-denied", "Private event"),
                           ("attendance-calendar-denied", "Permission denied"), ("attendance-denied", "Private event")):
        denied = calendar(mode)
        assert denied.stdout == expected and not denied.stderr, (mode, denied.stdout, denied.stderr)

    for mode in ("attendance-dialog", "attendance-group"):
        dialog = calendar(mode)
        assert dialog.stdout == "Attendance dialog renders the shipped module choices without dispatch"
        assert not dialog.stderr, dialog.stderr
    print(dialog.stdout)
    print("Attendance dialog denies unreadable Calendar and private events without export data")

    appointments = calendar("exchange-appointments")
    assert [line for line in appointments.stdout.splitlines() if line.startswith("SUMMARY:")] == [
        "SUMMARY:Málaga synthetic appointment"
    ] and not appointments.stderr
    assert "DTSTART:20261029T230000Z" in appointments.stdout
    assert "DTEND:20261031T230000Z" in appointments.stdout
    assert event_uid(appointments) == f"feed-45@{namespace}"
    uninvited = calendar("exchange-uninvited")
    assert uninvited.stdout.startswith("BEGIN:VCALENDAR")
    assert "BEGIN:VEVENT" not in uninvited.stdout and not uninvited.stderr
    for mode in ("exchange-reminder", "exchange-cross-session", "exchange-fold"):
        result = calendar(mode)
        components = [part.split("END:VEVENT\n", 1)[0].splitlines()
                      for part in result.stdout.split("BEGIN:VEVENT\n")[1:]]
        assert len(components) == 1, (mode, len(components))
        event = components[0]
        assert event_uid(result) == uids["exchange"]
        alarm_at = event.index("BEGIN:VALARM")
        assert event[alarm_at:] == ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Guild’s A & B",
                                    "TRIGGER:-PT1H", "END:VALARM"]
        assert "SUMMARY:Guild’s A & B" in event[:alarm_at] and "Your status: Signed up" in result.stdout
        assert "DTSTART:20261003T103000Z" in event and "DTEND:20261003T121500Z" in event
        assert "Other private" not in result.stdout and not result.stderr, result.stderr
        if mode == "exchange-fold":
            description_at = next(index for index, line in enumerate(event) if line.startswith("DESCRIPTION:"))
            first, continuation = event[description_at:description_at + 2]
            assert 74 <= len(first.encode()) <= 75 and continuation == r" \n", (first, continuation)
            escaped_break = r"\n"
            assert first + continuation[1:] == (
                "DESCRIPTION:Synthetic note" + escaped_break + "Your status: Signed up" +
                escaped_break * 2 + "Signed up (1): Mara X" + escaped_break
            )
            assert "\x00" not in result.stdout
            print("Permitted exchange roster preserves its terminal newline at the fold boundary without PHP diagnostics")
    print("Permitted exchange feeds use stable event UIDs and nest the one-hour reminder in one VEVENT")
    print("Portal calendar entrypoints verified with an inert feed and synthetic roles")

# The whole-tree launcher check selects *.php. These shipped examples and the
# environment template contain PHP but use non-runtime filename extensions.
alternate_php = (
    Path("/workspace/config.php.example"),
    *sorted(Path("/workspace/libraries/elfinder/php").glob("connector*.php-dist")),
    Path("/workspace/libraries/twitter/twitter.config.php.example"),
    assets / "helpers/instance.php.in",
)
for path in alternate_php:
    subprocess.run(["php", "-l", str(path)], check=True, stdout=subprocess.DEVNULL)
print(f"Lint passed for {len(alternate_php)} PHP example and template sources outside the *.php inventory")

subprocess.run(
    ["php", "-r", r"""
define('EQDKP_INC', true);
abstract class gen_class { public function __destruct() {} }
require '/workspace/core/constants.php';
require '/workspace/core/core.functions.php';
require '/workspace/core/exchange/data.php';
require '/workspace/core/data_export.class.php';

$metadata = new class {
    public bool $token = false;
    public function getIsApiTokenRequest(): bool { return $this->token; }
    public function get($name, $field = '') { return $field === 'id_list' ? [] : ''; }
    public function get_page_settings(): array { return ['table_presets' => []]; }
    public function get_eqdkp_base_layout(): string { return ''; }
    public function sort($list): array { return $list; }
};
$info = new class($metadata) extends exchange_data {
    public $pex, $config;
    public function __construct($metadata) { $this->pex = $this->config = $metadata; }
};
$roster = new class($metadata) extends content_export {
    public $pdh, $config;
    public function __construct($metadata) { $this->pdh = $this->config = $metadata; }
};

if (VERSION_EXT !== '3.0.0' || VERSION_INT !== '3.0.0.0' ||
    $info->get_data([], [])['eqdkp']['version'] !== '' ||
    $roster->export()['eqdkp']['version'] !== '3.0') {
    throw new LogicException('Portal version or public export format changed');
}
$metadata->token = true;
if ($info->get_data([], [])['eqdkp']['version'] !== VERSION_EXT ||
    $roster->export(blnIsAPITokenRequest: true)['eqdkp']['version'] !== VERSION_EXT) {
    throw new LogicException('Token-authenticated version exports disagree');
}
foreach (glob('/workspace/plugins/*/*_plugin_class.php') as $plugin) {
    preg_match_all("/'plus_version'\\s*=>\\s*'([^']+)'/", file_get_contents($plugin), $requirements);
    if (!$requirements[1]) {
        throw new LogicException('Missing plugin version declaration in the shipped inventory');
    }
    foreach ($requirements[1] as $required) {
        if (compareVersion('2.3.39.0', $required) < 0 || compareVersion(VERSION_INT, $required) < 0) {
            throw new LogicException('A shipped plugin minimum does not admit both versions');
        }
    }
}
echo "Portal version exports and shipped plugin version comparisons passed\n";

define('NO_CONFIG_CACHE', true);
abstract class pdh_w_generic extends gen_class { public $db, $pdh; }
require '/workspace/core/config.class.php';
require '/workspace/core/data_handler/includes/modules/write/repository/pdh_w_repository.class.php';

$db = new class {
    public $stored = '2.3.39.0';
    public $entries = ['synthetic repository entry'];
    public $deletes = 0;
    public $failure = '';
    public $lastQuery = '';
    private $snapshot;

    public function fieldInformation($table) { return ['engine' => 'InnoDB']; }
    public function fetchAssoc() { return $this->stored === null ? null : ['config_value' => $this->stored]; }
    public function prepare($sql) {
        $this->lastQuery = $sql;
        return $this;
    }
    public function execute(...$args) {
        if (str_starts_with($this->lastQuery, 'REPLACE INTO __config') ||
            str_starts_with($this->lastQuery, 'INSERT INTO __config')) {
            if ($this->failure === 'version') return false;
            $this->stored = $args[0];
            return true;
        }
        throw new LogicException('Unexpected version write in fixture');
    }
    public function query($sql) {
        if (str_starts_with($sql, 'SELECT config_value FROM __config')) {
            if (!str_ends_with($sql, 'FOR UPDATE') || $this->snapshot === null) {
                throw new LogicException('Version read did not lock the row');
            }
            return $this;
        }
        if (str_starts_with($sql, 'TRUNCATE TABLE __repository')) return false;
        switch ($sql) {
            case 'START TRANSACTION':
                $this->snapshot = [$this->stored, $this->entries, $this->deletes];
                return true;
            case 'DELETE FROM __repository':
                if ($this->failure === 'delete') return false;
                if ($this->snapshot === null) throw new LogicException('Reset ran outside the transaction');
                $this->entries = [];
                ++$this->deletes;
                return true;
            case 'COMMIT':
                if ($this->failure === 'commit') return false;
                $this->snapshot = null;
                return true;
            case 'ROLLBACK':
                [$this->stored, $this->entries, $this->deletes] = $this->snapshot;
                $this->snapshot = null;
                return true;
        }
        throw new LogicException('Unexpected repository command in fixture');
    }
};
$writer = new pdh_w_repository();
$pdh = new class($writer) {
    public $events = [];
    public function __construct(private $writer) {}
    public function put($module, $method, $args = []) {
        if ($module !== 'repository') throw new LogicException('Unexpected fixture write module');
        return $this->writer->$method(...$args);
    }
    public function enqueue_hook($hook) { $this->events[] = $hook; }
};
$writer->db = $db;
$writer->pdh = $pdh;
$config = new class($db, $pdh) extends config {
    public $db, $pdh;
    public function __construct($db, $pdh) {
        $this->db = $db;
        $this->pdh = $pdh;
        $this->config = ['plus_version' => '2.3.39.0', 'server_path' => '/', 'cookie_name' => 'fixture'];
    }
};
foreach (['delete', 'version', 'commit'] as $failure) {
    $db->failure = $failure;
    if ($config->advanceCoreVersion(VERSION_INT) || $db->stored !== '2.3.39.0' ||
        $db->entries !== ['synthetic repository entry'] || $db->deletes !== 0 ||
        $pdh->events || $config->get_cached('plus_version') !== '2.3.39.0') {
        throw new LogicException("Failed $failure did not preserve the old version and repository");
    }
}
$db->failure = '';
if (!$config->advanceCoreVersion(VERSION_INT) || $db->stored !== VERSION_INT || $db->entries ||
    $db->deletes !== 1 || $pdh->events !== ['repository_update'] ||
    $config->get_cached('plus_version') !== VERSION_INT ||
    !$config->advanceCoreVersion(VERSION_INT) || $db->deletes !== 1 ||
    $pdh->events !== ['repository_update']) {
    throw new LogicException('Version and repository did not advance once together');
}
$db->stored = null;
$db->entries = ['synthetic repository entry'];
if (!$config->advanceCoreVersion(VERSION_INT) || $db->stored !== VERSION_INT || $db->entries ||
    $db->deletes !== 2 || $pdh->events !== ['repository_update', 'repository_update']) {
    throw new LogicException('Missing core version row failed to initialize');
}
echo "Repository reset and core version transaction passed with synthetic restricted SQL rights
";

"""],
    check=True,
)
