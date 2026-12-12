"""Portless controls for the local Portal clone."""

import gzip
from io import BytesIO
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

if sys.argv[1:] == ["--baseline"]:
    assets = Path(__file__).resolve().parents[1]
    scope = runpy.run_path(str(assets / "portal-smf-baseline/baseline.py"))
    select = scope["select_source"]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        revision = "a" * 40
        git = Mock(side_effect=[str(root).encode(), revision.encode(), b"?? synthetic",
                                str(root).encode(), b"b" * 40])
        with patch.dict(select.__globals__, git=git):
            try:
                select(root, revision)
            except ValueError as error:
                assert str(error) == "source checkout is dirty"
            else:
                raise AssertionError("dirty source was admitted")
            try:
                select(root, revision)
            except ValueError as error:
                assert str(error) == "source checkout HEAD differs from the selected commit"
            else:
                raise AssertionError("wrong source revision was admitted")
            git.assert_called()
        clean = [str(root).encode(), revision.encode(), b"", b"H index.php\0", 0]
        with patch.dict(select.__globals__, git=Mock(side_effect=clean + [revision.encode(), b""])):
            select(root, revision)
        with patch.dict(select.__globals__, git=Mock(side_effect=clean + [scope["P0"].encode()])):
            try:
                select(root, revision)
            except ValueError as error:
                assert str(error) == "source must be on the M0 reference line"
            else:
                raise AssertionError("PHP 8.3 history was admitted")
        for port in (18083, 18084, 18086):
            try:
                scope["select_instance"](port, "10.214.87.0/24")
            except ValueError as error:
                assert str(error) == "reserved or invalid reference port"
            else:
                raise AssertionError("reserved port was admitted")
    from restore import row_count
    tuples = []
    assert row_count(b"(1,'synthetic'),(2,NULL);", 0, tuples.append) == 2
    assert tuples == [[b"1", b"'synthetic'"], [b"2", b"NULL"]]
    print("Baseline source selection and archive visitor controls passed", flush=True)
    runpy.run_path(str(assets / "toolkit/clone-lifecycle-contract.py"), run_name="baseline_contract")

import portal_ops
import restore
from restore import Rejected, scan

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
    with patch.multiple(portal_ops, PRIVATE=private, READY=ready, PREPARED_ACCOUNTS=True):
        bound = Mock()
        rejected(portal_ops.provision_importer, "prepared account mode does not provision users", bound)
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
