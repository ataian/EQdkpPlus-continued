"""Consume one narrow MariaDB dump stream without persisting source data."""

import fcntl
import gzip
import hashlib
import io
from ipaddress import IPv4Address
import re
import subprocess
import sys
import zlib
from pathlib import Path

DATABASE = "portaldev"
ARCHIVE_HASH = "5174d1705407bc580066af16c01f0b77dbecce7cecee0c14bd038bfbf03e0b58"
STATE = Path("/opt/portal-restore")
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


def row_count(sql, start, visit=None):
    rows = 0
    while True:
        require(sql[start:start + 1] == b"(", "invalid INSERT tuple")
        start += 1
        values = [] if visit is not None else None
        while True:
            while start < len(sql) and sql[start] in b" \t\r\n":
                start += 1
            value = VALUE.match(sql, start)
            require(value, "unsupported INSERT value")
            if values is not None:
                values.append(value[0].rstrip())
            start = value.end()
            if sql[start:start + 1] != b",":
                break
            start += 1
        require(sql[start:start + 1] == b")", "invalid INSERT tuple")
        if visit is not None:
            visit(values)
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


def imported_session_selectors(compressed, salt):
    selectors = set()
    schema = None
    for sql in statements(compressed):
        create = CREATE.fullmatch(sql)
        if create and create[1] == b"eqdkp10_sessions":
            schema = re.findall(rb"^\s*`([a-z0-9_]+)`", create[2], re.M)
        insert = INSERT.match(sql)
        if not insert or insert[1] != b"eqdkp10_sessions":
            continue
        columns = re.findall(rb"`([a-z0-9_]+)`", insert[0])[1:] or schema
        require(columns and {b"session_id", b"session_start"} <= set(columns), "source session schema differs")
        identifier, started = columns.index(b"session_id"), columns.index(b"session_start")

        def remember(values):
            require(len(values) == len(columns), "source session row shape differs")
            session_id = values[identifier]
            start = values[started]
            require(re.fullmatch(rb"'[a-f0-9]{40}'", session_id) and re.fullmatch(rb"[0-9]+", start),
                    "unexpected source session identity format")
            # Match only the imported row identity. The values and selectors are never persisted.
            identity = salt + session_id[1:-1].hex().upper().encode() + b":" + start
            fingerprint = hashlib.sha256(identity).hexdigest()
            require(fingerprint not in selectors, "duplicate source session identity")
            selectors.add(fingerprint)

        row_count(sql, insert.end(), remember)
    require(selectors, "pinned source contains no session rows")
    return selectors


def original_auth_settings(compressed):
    settings = {}
    schema = None
    escapes = {b"0": b"\0", b"b": b"\b", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"Z": b"\x1a"}
    for sql in statements(compressed):
        create = CREATE.fullmatch(sql)
        if create and create[1] == b"eqdkp10_config":
            schema = re.findall(rb"^\s*`([a-z0-9_]+)`", create[2], re.M)
        insert = INSERT.match(sql)
        if not insert or insert[1] != b"eqdkp10_config":
            continue
        columns = re.findall(rb"`([a-z0-9_]+)`", insert[0])[1:] or schema
        require(columns and {b"config_name", b"config_plugin", b"config_value"} <= set(columns),
                "source authentication settings schema differs")
        key, plugin, value = (columns.index(name) for name in (b"config_name", b"config_plugin", b"config_value"))

        def remember(row):
            name = row[key][1:-1]
            if row[plugin] != b"'core'" or (name not in {b"auth_method", b"login_method"} and b"twofactor" not in name.lower()):
                return
            require(re.fullmatch(rb"[A-Za-z0-9_]+", name) and name not in settings,
                    "invalid or duplicate source authentication setting")
            raw = row[value]
            if raw == b"NULL":
                settings[name] = None
            else:
                require(re.fullmatch(QUOTED, raw), "unsupported source authentication setting encoding")
                settings[name] = re.sub(rb"\\(.)|''", lambda match: escapes.get(match[1], match[1]) or b"'",
                                        raw[1:-1], flags=re.S).hex().upper()

        row_count(sql, insert.end(), remember)
    require(schema is not None, "pinned source configuration schema is missing")
    return {name.decode(): value for name, value in settings.items()}


def client(address):
    return ["mariadb", "--defaults-extra-file=/run/secrets/portal_import",
            "--protocol=TCP", "--host=" + str(IPv4Address(address)), "--database=" + DATABASE, "--connect-timeout=3",
            "--default-character-set=utf8mb4", "--batch", "--skip-column-names", "--raw",
            "--binary-mode", "--local-infile=0", "--skip-reconnect", "--skip-force"]


TARGET_TABLES = "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"


def session_gate(hostname, *, empty=False):
    require(re.fullmatch(r"[a-f0-9]{12}", hostname), "invalid approved server identity")
    target = (f"BINARY DATABASE()='{DATABASE}' AND BINARY CURRENT_USER()='portal_import@%' "
              f"AND @@global.event_scheduler='OFF' AND BINARY @@hostname='{hostname}'")
    if empty:
        target += f" AND NOT EXISTS (SELECT 1 {TARGET_TABLES})"
    # A failed PREPARE aborts this batch before it can execute any subsequent statement.
    return (f"SET @phase1_gate=IF({target},'DO 0','invalid restore target'); "
            "PREPARE phase1_gate FROM @phase1_gate; EXECUTE phase1_gate; DEALLOCATE PREPARE phase1_gate;\n")


def stream_import(compressed, address, hostname):
    with subprocess.Popen(client(address), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            process.stdin.write(session_gate(hostname, empty=True).encode())
            process.stdin.write(b"SET SESSION sql_mode='NO_AUTO_VALUE_ON_ZERO'; SET time_zone='+00:00';\n")
            scan(compressed, process.stdin.write)
            process.stdin.write(session_gate(hostname).encode())
            process.stdin.close()
            require(process.wait(timeout=45) == 0, "SQL client failed")
        except BaseException:
            process.kill()
            process.wait()
            raise


def compare(expected, address, hostname):
    names = sorted(expected)
    sql = (session_gate(hostname)
           + f"SELECT TABLE_NAME,TABLE_TYPE {TARGET_TABLES} ORDER BY BINARY TABLE_NAME; "
           + "SELECT 'phase1-counts'; "
           + " ".join(f"SELECT COUNT(*) FROM `{table}`;" for table in names)
           + session_gate(hostname))
    result = subprocess.run(client(address), input=sql.encode(), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=35)
    require(result.returncode == 0, "target comparison query failed")
    rows = result.stdout.decode().splitlines()
    require(rows[:len(names) + 1] == [f"{name}\tBASE TABLE" for name in names] + ["phase1-counts"],
            "restored table set differs")
    require(rows[len(names) + 1:] == [str(expected[name]) for name in names], "restored row counts differ")


def main(action, address, hostname):
    checkpoint = STATE / "isolation-approved"
    require(checkpoint.is_file(), "isolation checkpoint is required")
    require(checkpoint.read_text() == hostname and re.fullmatch(r"[a-f0-9]{12}", hostname),
            "wrong approved server identity")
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
            # The write session checks the target before DDL. Keep failed attempts quarantined.
            attempt.touch(exist_ok=False)
            stream_import(compressed, address, hostname)
        else:
            compare(expected, address, hostname)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Rejected as error:
        print(f"Restore gate failed: {error}", file=sys.stderr)
        sys.exit(1)
    except (OSError, EOFError, ValueError, TypeError, zlib.error, UnicodeError, subprocess.SubprocessError):
        print("Restore gate failed: archive, target or tool error", file=sys.stderr)
        sys.exit(1)
