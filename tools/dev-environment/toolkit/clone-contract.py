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
with patch.object(restore, "query", return_value=["portaldev\tportal_import@%\tOFF\tffffffffffff"]):
    rejected(restore.tables, "wrong database, importer or approved server", server)
with TemporaryDirectory() as directory:
    state = Path(directory)
    (state / "isolation-approved").write_text(server)
    expected = restore.EXPECTED | {f"eqdkp10_example{i}": 0 for i in range(58)}
    with patch.object(restore, "STATE", state), patch.object(restore, "archive"), \
            patch.object(restore, "scan", return_value=expected), patch.object(restore, "tables") as tables, \
            patch.object(restore, "stream_import", side_effect=Rejected("SQL client failed")) as stream:
        rejected(restore.main, "expected one completed import", "compare")
        tables.return_value = {"eqdkp10_example"}
        rejected(restore.main, "target is not empty", "import")
        stream.assert_not_called()
        assert not (state / "restore-attempted").exists()
        tables.return_value = set()
        rejected(restore.main, "SQL client failed", "import")
        assert (state / "restore-attempted").is_file()
        assert not (state / "import-complete").exists()
        rejected(restore.main, "restore already attempted for this target", "import")
        rejected(restore.main, "expected one completed import", "compare")
        assert not (state / "comparison-complete").exists()
print("Wrong-server, nonempty-target and incomplete-import controls passed")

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
runpy.run_path(str(assets / "toolkit/retained-release-contract.py"))
runpy.run_path(str(assets / "toolkit/clone-lifecycle-contract.py"))
