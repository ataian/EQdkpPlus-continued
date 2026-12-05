"""Consume one narrow MariaDB dump stream without persisting source data."""

import fcntl
import gzip
import hashlib
import io
import re
import subprocess
import sys
import zlib
from pathlib import Path

DATABASE = "portaldev"
ARCHIVE_HASH = "5174d1705407bc580066af16c01f0b77dbecce7cecee0c14bd038bfbf03e0b58"
STATE = Path("/opt/project-cache/stressfrei-phase1")
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_SQL = 256 * 1024 * 1024
MAX_STATEMENT = 32 * 1024 * 1024
NAME = rb"`(eqdkp10_[a-z][a-z0-9_]{0,53})`"
IDENTIFIER = rb"`[a-zA-Z0-9_]+`"
QUOTED = rb"'(?:[^'\\\x00]|\\[^\x00]|'')*'"
VALUE = re.compile(
    rb"(?:" + QUOTED + rb"|(?:0x[0-9A-Fa-f]+|[bBxX]'[0-9A-Fa-f]+')|"
    rb"(?:[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)|NULL)\s*",
    re.I,
)
INSERT = re.compile(rb"INSERT INTO " + NAME + rb"(?:\s*\(" + IDENTIFIER +
                    rb"(?:\s*,\s*" + IDENTIFIER + rb")*\))?\s+VALUES\s*", re.I)
CREATE = re.compile(
    rb"CREATE TABLE " + NAME + rb"\s*\((.*)\)\s+ENGINE=(?:InnoDB|MyISAM|Aria)"
    rb"(?:\s+(?:AUTO_INCREMENT=[0-9]+|(?:DEFAULT )?CHARSET=[A-Za-z0-9_]+|"
    rb"COLLATE=[A-Za-z0-9_]+|ROW_FORMAT=[A-Za-z]+|COMMENT=" + QUOTED + rb"))*\s*;",
    re.S | re.I,
)
CREATE_STRINGS = re.compile(QUOTED + rb"|`[a-zA-Z0-9_]+`")
CREATE_UNSAFE = re.compile(
    rb"[./;#@\\:]|--|\b(?:SELECT|REFERENCES|CONNECT|PARTITION|TABLESPACE|DIRECTORY|"
    rb"DEFINER|INFILE|OUTFILE|DUMPFILE|LOAD_FILE|LIKE|FEDERATED|UNION|GENERATED)\b",
    re.I,
)
DROP = re.compile(rb"DROP TABLE IF EXISTS " + NAME + rb"\s*;", re.I)
TABLE_DIRECTIVE = re.compile(
    rb"(?:LOCK TABLES " + NAME + rb" WRITE;|/\*![0-9]{5,6} ALTER TABLE " + NAME +
    rb" (?:DISABLE|ENABLE) KEYS \*/;)", re.I
)
SET_DIRECTIVE = re.compile(
    rb"/\*![0-9]{5,6} SET (?:"
    rb"@OLD_(?:CHARACTER_SET_CLIENT|CHARACTER_SET_RESULTS|COLLATION_CONNECTION|TIME_ZONE|"
    rb"UNIQUE_CHECKS|FOREIGN_KEY_CHECKS|SQL_MODE|SQL_NOTES|SQL_QUOTE_SHOW_CREATE)=@@(?:SESSION\.)?"
    rb"(?:CHARACTER_SET_CLIENT|CHARACTER_SET_RESULTS|COLLATION_CONNECTION|TIME_ZONE|"
    rb"UNIQUE_CHECKS|FOREIGN_KEY_CHECKS|SQL_MODE|SQL_NOTES|SQL_QUOTE_SHOW_CREATE)"
    rb"(?:,\s*(?:(?:UNIQUE_CHECKS|FOREIGN_KEY_CHECKS|SQL_NOTES|SQL_QUOTE_SHOW_CREATE)=[01]|"
    rb"SQL_MODE='NO_AUTO_VALUE_ON_ZERO'))?|"
    rb"@saved_cs_client\s*=\s*@@character_set_client|"
    rb"(?:CHARACTER_SET_CLIENT|CHARACTER_SET_RESULTS|COLLATION_CONNECTION|TIME_ZONE|"
    rb"UNIQUE_CHECKS|FOREIGN_KEY_CHECKS|SQL_MODE|SQL_NOTES|SQL_QUOTE_SHOW_CREATE)"
    rb"\s*=\s*@(?:OLD_[A-Z_]+|saved_cs_client)|"
    rb"NAMES utf8mb4|TIME_ZONE='\+00:00'|SQL_MODE='NO_AUTO_VALUE_ON_ZERO'|"
    rb"character_set_client\s*=\s*utf8mb4"
    rb")\s*\*/;", re.I
)
SANDBOX = b"/*M!999999\\- enable the sandbox mode */"
EXPECTED = {"eqdkp10_styles": 9, "eqdkp10_portal": 23, "eqdkp10_users": 53}


class Rejected(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def archive(source, expected):
    compressed = source.read(MAX_ARCHIVE + 1)
    require(len(compressed) <= MAX_ARCHIVE, "archive exceeds the input limit")
    require(hashlib.sha256(compressed).hexdigest() == expected, "archive checksum mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        expanded = 0
        while chunk := stream.read(1024 * 1024):
            expanded += len(chunk)
            require(expanded <= MAX_SQL, "archive exceeds the expansion limit")
    require(expanded > 0, "archive is empty")
    return compressed


def statements(compressed):
    pending = bytearray()
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        while line := stream.readline(MAX_STATEMENT + 1):
            require(len(pending) + len(line) <= MAX_STATEMENT, "statement exceeds the input limit")
            if not pending and (not line.strip() or line.rstrip() == b"--" or line.startswith((b"-- ", b"#"))):
                continue
            if not pending and line.strip() == SANDBOX:
                continue
            pending.extend(line)
            if pending.rstrip().endswith(b";"):
                yield bytes(pending).strip()
                pending.clear()
    require(not pending, "SQL stream ended with an unfinished statement")


def row_count(sql, start):
    rows = 0
    while True:
        require(sql[start:start + 1] == b"(", "invalid INSERT tuple")
        start += 1
        while True:
            while start < len(sql) and sql[start] in b" \t\r\n":
                start += 1
            value = VALUE.match(sql, start)
            require(value, "unsupported INSERT value")
            start = value.end()
            if sql[start:start + 1] != b",":
                break
            start += 1
        require(sql[start:start + 1] == b")", "invalid INSERT tuple")
        rows += 1
        start += 1
        while start < len(sql) and sql[start] in b" \t\r\n":
            start += 1
        if start == len(sql) - 1 and sql[start] == 59:
            return rows
        require(sql[start:start + 1] == b",", "unexpected INSERT suffix")
        start += 1
        while start < len(sql) and sql[start] in b" \t\r\n":
            start += 1


def scan(compressed, emit=None):
    counts = {}
    for sql in statements(compressed):
        if match := CREATE.fullmatch(sql):
            name = match[1].decode()
            code = CREATE_STRINGS.sub(b" ", match[2])
            code = re.sub(rb"(?<![a-zA-Z0-9_])[0-9]+\.[0-9]+(?![a-zA-Z0-9_])", b"0", code)
            require(name not in counts and not CREATE_UNSAFE.search(code), "unsupported CREATE form")
            counts[name] = 0
        elif match := INSERT.match(sql):
            name = match[1].decode()
            require(name in counts, "INSERT targets an undeclared table")
            counts[name] += row_count(sql, match.end())
        elif (DROP.fullmatch(sql) or TABLE_DIRECTIVE.fullmatch(sql) or SET_DIRECTIVE.fullmatch(sql)
              or sql == b"UNLOCK TABLES;"):
            # Omit source drops, locks, key changes and session directives on the empty target.
            continue
        else:
            raise Rejected("unsupported or out-of-scope SQL statement")
        if emit is not None:
            emit(sql + b"\n")
    require(counts, "SQL stream contains no tables")
    return counts


def client(account="import"):
    return ["mariadb", f"--defaults-extra-file=/run/secrets/portal_{account}",
            "--protocol=TCP", "--host=db", "--database=" + DATABASE, "--connect-timeout=3",
            "--default-character-set=utf8mb4", "--batch", "--skip-column-names", "--raw",
            "--binary-mode", "--local-infile=0", "--skip-reconnect"]


def query(sql, account="import"):
    result = subprocess.run(client(account), input=sql.encode(), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=35)
    require(result.returncode == 0, "target query failed")
    return result.stdout.decode().splitlines()


def tables(hostname):
    rows = query("SELECT DATABASE(), CURRENT_USER(), @@event_scheduler, @@hostname; "
                 "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
                 "WHERE TABLE_SCHEMA = DATABASE();")
    require(rows and rows[0] == DATABASE + "\tportal_import@%\tOFF\t" + hostname,
            "wrong database, importer or approved server")
    names = []
    for row in rows[1:]:
        require(re.fullmatch(r"eqdkp10_[a-z][a-z0-9_]{0,53}\tBASE TABLE", row), "unexpected target object")
        names.append(row.split("\t")[0])
    return set(names)


def stream_import(compressed):
    with subprocess.Popen(client(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            process.stdin.write(b"SET SESSION sql_mode='NO_AUTO_VALUE_ON_ZERO'; SET time_zone='+00:00';\n")
            scan(compressed, process.stdin.write)
            process.stdin.close()
            require(process.wait(timeout=45) == 0, "SQL client failed")
        except BaseException:
            process.kill()
            process.wait()
            raise


def compare(expected, hostname):
    require(set(expected) == tables(hostname), "restored table set differs")
    sql = " ".join(f"SELECT COUNT(*) FROM `{table}`;" for table in sorted(expected))
    require(query(sql) == [str(expected[table]) for table in sorted(expected)], "restored row counts differ")


def main(action):
    checkpoint = STATE / "isolation-approved"
    require(checkpoint.is_file(), "isolation checkpoint is required")
    hostname = checkpoint.read_text().strip()
    require(re.fullmatch(r"[a-f0-9]{12}", hostname), "invalid approved server identity")
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        attempt = STATE / "restore-attempted"
        imported = STATE / "import-complete"
        compared = STATE / "comparison-complete"
        if action == "import":
            require(not attempt.exists(), "restore already attempted for this target")
        else:
            require(action == "compare", "unsupported restore action")
            require(attempt.is_file() and imported.is_file() and not compared.exists(),
                    "expected one completed import")
        compressed = archive(sys.stdin.buffer, ARCHIVE_HASH)
        expected = scan(compressed)
        require(len(expected) == 61 and all(expected.get(name) == count for name, count in EXPECTED.items()),
                "source differs from the documented table or row totals")
        if action == "import":
            require(not tables(hostname), "target is not empty")
            # An interrupted or failed write remains quarantined, including DDL.
            attempt.touch(exist_ok=False)
            stream_import(compressed)
            imported.touch(exist_ok=False)
            print("Restore stream completed")
        else:
            compare(expected, hostname)
            compared.touch(exist_ok=False)
            print("Restore matched 61 tables and all row totals, including styles 9, portal modules 23 and users 53")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Rejected as error:
        print(f"Restore gate failed: {error}", file=sys.stderr)
        sys.exit(1)
    except (OSError, EOFError, zlib.error, UnicodeError, subprocess.SubprocessError):
        print("Restore gate failed: archive, target or tool error", file=sys.stderr)
        sys.exit(1)
