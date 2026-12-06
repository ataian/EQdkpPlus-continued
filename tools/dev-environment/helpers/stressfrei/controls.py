import csv
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import runpy
import subprocess

from restore import Rejected, archive, scan, statements
from smoke import matches
from synthetic import DUMMY_CLASSDATA_HASH, make

schema = b"CREATE TABLE `eqdkp10_example` (`id` INT,`value` TEXT) ENGINE=InnoDB;\n"
empty = b"CREATE TABLE `eqdkp10_empty` (`id` INT) ENGINE=InnoDB;\n"
extended = rb"INSERT INTO `eqdkp10_example` VALUES (1,'escaped \' quote and (,)'),(2,'two '' quotes');"
compressed = gzip.compress(schema + empty + extended + b"\n")
digest = hashlib.sha256(compressed).hexdigest()


def rejects(call, *args):
    try:
        call(*args)
    except (Rejected, EOFError):
        return
    raise AssertionError("invalid input was accepted")


def fixture_row(rows, table):
    prefix = f"INSERT INTO `eqdkp10_{table}` (".encode()
    row, = (statement for statement in rows if statement.startswith(prefix))
    columns, values = row[len(prefix):].decode().removesuffix(");").split(") VALUES (", 1)
    return dict(zip((column.strip().strip("`") for column in columns.split(",")),
                    next(csv.reader([values], quotechar="'", strict=True)), strict=True))


assert scan(archive(BytesIO(compressed), digest)) == {"eqdkp10_example": 2, "eqdkp10_empty": 0}
rejects(archive, BytesIO(compressed), "0" * 64)
truncated = compressed[:-4]
rejects(archive, BytesIO(truncated), hashlib.sha256(truncated).hexdigest())
rejects(scan, gzip.compress(schema + b"USE wrong;\n"))
rejects(scan, gzip.compress(schema + b"INSERT INTO `eqdkp10_example` VALUES (1,"))
marker = "A synthetic article marker"
good = b'<article class="article_content">A synthetic article marker</article>'
assert matches(200, None, "text/html", good, marker)
assert not matches(200, None, "text/html", b"<main>A synthetic article marker</main>", marker)
assert not matches(200, None, "text/html", good + b"<script>window.location.href='install/index.php';</script>", marker)
assert not matches(200, "/install/", "text/html", good, marker)
assert not matches(503, None, "text/html", good, marker)
print("Synthetic parser and HTTP classification controls passed")
runpy.run_path("/workspace/tools/dev-environment/toolkit/clone-contract.py")
subprocess.run(
    ["php", "/workspace/tools/dev-environment/toolkit/game-class-contract.php", DUMMY_CLASSDATA_HASH],
    check=True,
)
rows = list(statements(gzip.compress(make("page", Path("/workspace")).encode())))
article = fixture_row(rows, "articles")
category = fixture_row(rows, "article_categories")
subprocess.run(
    ["php", "/workspace/tools/dev-environment/toolkit/article-data-contract.php"],
    input=json.dumps({"article": article, "category": category}), text=True, check=True,
)
subprocess.run(
    ["php", "/workspace/tools/dev-environment/toolkit/layout-contract.php", fixture_row(rows, "styles")["template_path"]],
    check=True,
)
