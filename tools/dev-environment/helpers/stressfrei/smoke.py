"""One application-principal query and one bounded GET on the runtime network."""

import html
import http.client
import re
import sys
import time
from html.parser import HTMLParser

from restore import DATABASE, Rejected, query, require

MAX_BODY = 2 * 1024 * 1024
BAD_BODY = re.compile(
    r"(?:location(?:\.href)?\s*=|<meta[^>]+http-equiv\s*=\s*['\"]?refresh)[^<>\n]*install/"
    r"|<h1[^>]*>\s*(?:fatal error|dbal exception|maintenance|wartungsmodus|access denied)\b",
    re.I,
)


def normalized(value):
    return " ".join(value.split())


class Page(HTMLParser):
    def __init__(self, article_only):
        super().__init__(convert_charrefs=True)
        self.article_only = article_only
        self.in_article = False
        self.hidden = False
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden = True
        if tag == "article" and "article_content" in (dict(attrs).get("class") or "").split():
            self.in_article = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"}:
            self.hidden = False
        if tag == "article":
            self.in_article = False

    def handle_data(self, data):
        if not self.hidden and (not self.article_only or self.in_article):
            self.text.append(data)

    def visible(self):
        return normalized(" ".join(self.text))


def matches(status, location, content_type, body, marker):
    if (status != 200 or location is not None or not content_type.lower().startswith("text/html")
            or len(body) > MAX_BODY):
        return False
    source = body.decode("utf-8", errors="replace")
    if BAD_BODY.search(source):
        return False
    article = Page(article_only=True)
    article.feed(source)
    return marker in article.visible()


def select_article():
    rows = query(
        "SELECT DATABASE(), CURRENT_USER(); "
        "SELECT a.id, HEX(a.text) FROM eqdkp10_articles a JOIN eqdkp10_article_categories c "
        "ON c.id=a.category WHERE a.published=1 AND c.published=1 "
        "AND (a.show_from='' OR a.show_from <= UNIX_TIMESTAMP()) "
        "AND (a.show_to='' OR a.show_to >= UNIX_TIMESTAMP()) "
        "AND OCTET_LENGTH(a.text) BETWEEN 24 AND 32768 AND a.previewimage='' "
        "ORDER BY (c.id=1) DESC, a.id LIMIT 24;",
        account="app",
    )
    require(rows and rows[0] == DATABASE + "\tportal_app@%", "wrong database or portal principal")
    for record in rows[1:]:
        article_id, _, body = record.partition("\t")
        require(re.fullmatch(r"[1-9][0-9]{0,9}", article_id) and body, "unexpected article lookup result")
        source = html.unescape(bytes.fromhex(body).decode("utf-8"))
        if re.search(r"<(?:img|iframe|video|audio|object|embed)\b|\[(?:img|media|youtube)\b", source, re.I):
            continue
        page = Page(article_only=False)
        page.feed(source)
        marker = page.visible()[:120]
        if len(marker) >= 24 and len(marker.split()) >= 4:
            return article_id, marker
    raise Rejected("no bounded article marker available")


def verify_article(host, port, article, marker):
    connection = http.client.HTTPConnection(host, port, timeout=5)
    try:
        # Keep the application origin identical to the only published endpoint.
        connection.request("GET", "/index.php?a=" + article, headers={
            "Host": "127.0.0.1:18083", "User-Agent": "Stressfrei Phase 1", "Accept-Encoding": "identity",
        })
        result = connection.getresponse()
        deadline = time.monotonic() + 10
        body = bytearray()
        while len(body) <= MAX_BODY:
            require(time.monotonic() < deadline, "HTTP read exceeded its deadline")
            chunk = result.read1(min(65536, MAX_BODY + 1 - len(body)))
            if not chunk:
                break
            body.extend(chunk)
        require(matches(result.status, result.getheader("Location"), result.getheader("Content-Type", ""),
                        body, marker), "expected article response did not match")
    finally:
        connection.close()


def smoke():
    article, marker = select_article()
    verify_article("portal", 80, article, marker)
    print("Portal principal and record-backed page verified")


if __name__ == "__main__":
    try:
        smoke()
    except (OSError, ValueError, UnicodeError, http.client.HTTPException):
        print("Portal smoke failed", file=sys.stderr)
        sys.exit(1)
