"""Classify bounded Portal HTTP responses."""

import re
from html.parser import HTMLParser

MAX_BODY = 2 * 1024 * 1024
BAD_BODY = re.compile(
    r"(?:location(?:\.href)?\s*=|<meta[^>]+http-equiv\s*=\s*['\"]?refresh)[^<>\n]*install/"
    r"|<h1[^>]*>\s*(?:fatal error|dbal exception|maintenance|wartungsmodus|access denied)\b",
    re.I,
)


def normalized(value):
    return " ".join(value.split())


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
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
        if not self.hidden and self.in_article:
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
    article = Page()
    article.feed(source)
    return marker in article.visible()
