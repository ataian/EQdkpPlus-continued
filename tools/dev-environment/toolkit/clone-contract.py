"""Portless controls for the local Portal clone."""

import gzip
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
    with patch.object(portal_ops, "PRIVATE", private), patch.object(portal_ops, "READY", ready):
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

    incoming = calendar("incoming")
    received = json.loads(incoming.stdout)
    assert [
        (event["title"], event["start"], event["end"], event["allDay"])
        for event in received["events"]
    ] == [
        ("Málaga & a folded summary", "2026-10-03 12:30", "2026-10-03 14:15", False),
        ("All-day synthetic", "2026-10-30", "2026-11-01", True),
    ], f"Incoming calendar dates or text differ: {received}"
    assert received["version"] == "iCalcreator 2.40.10"
    assert not incoming.stderr, incoming.stderr

    native = calendar("native")
    events = json.loads(native.stdout)["events"]
    assert [event["url"] for event in events] == ["/calendarevent/Málaga synthetic appointment-45"]
    assert not native.stderr, native.stderr

    for mode in ("single", "exchange"):
        result = calendar(mode)
        lines = result.stdout.splitlines()
        assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
        assert lines.count("BEGIN:VEVENT") == 1
        assert "X-WR-TIMEZONE:Europe/Berlin" in lines and "TZID:Europe/Berlin" in lines
        assert "DTSTART:20261003T103000Z" in lines and "DTEND:20261003T121500Z" in lines
        assert "SUMMARY:Guild’s A & B" in lines
        assert any(line.startswith("DESCRIPTION:Synthetic note") for line in lines)
        assert any(line.startswith("UID:") and len(line) > 4 for line in lines)
        assert not result.stderr, result.stderr

    for mode, expected in (("exchange-denied", "Permission denied"),
                           ("single-denied", "Private event"), ("attendance-denied", "Private event")):
        denied = calendar(mode)
        assert denied.stdout == expected and not denied.stderr, (mode, denied.stdout, denied.stderr)

    appointments = calendar("exchange-appointments")
    assert [line for line in appointments.stdout.splitlines() if line.startswith("SUMMARY:")] == [
        "SUMMARY:Málaga synthetic appointment"
    ] and not appointments.stderr
    assert "DTSTART:20261029T230000Z" in appointments.stdout
    assert "DTEND:20261031T230000Z" in appointments.stdout
    uninvited = calendar("exchange-uninvited")
    assert uninvited.stdout.startswith("BEGIN:VCALENDAR")
    assert "BEGIN:VEVENT" not in uninvited.stdout and not uninvited.stderr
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
abstract class gen_class {}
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

if (VERSION_EXT !== '2.3.40' || VERSION_INT !== '2.3.40.0' ||
    $info->get_data([], [])['eqdkp']['version'] !== '' ||
    $roster->export()['eqdkp']['version'] !== '2.3') {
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
"""],
    check=True,
)
