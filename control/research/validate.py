"""Validation for generated research notes.

The worker refuses to publish anything that fails these checks. Every problem
is reported as a short sentence, so a failed job explains itself instead of
leaving a half-written page behind.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


LEVEL_WORDS = {
    "shallow": (250, 900),
    "deep": (850, 2300),
    "verydeep": (1900, 4300),
}

MAX_BYTES = 200_000
REQUIRED_META = {"title", "summary", "category", "slug", "date", "words", "sources"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
CLASS_RE = re.compile(r"\.([a-z][a-z0-9-]*)")
CITATION_RE = re.compile(r"\[(\d{1,2})\]")
FORBIDDEN_TAGS = {"script", "iframe", "form", "object", "embed"}
ALLOWED_TAGS = {
    "a", "article", "aside", "blockquote", "br", "code", "dd", "div", "dl", "dt",
    "em", "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "head", "header",
    "hr", "html", "li", "link", "main", "meta", "nav", "ol", "p", "pre", "section",
    "span", "strong", "sub", "sup", "table", "tbody", "td", "th", "thead", "time",
    "title", "tr", "ul", "body", "doctype", "caption", "col", "colgroup", "abbr",
    "cite", "q", "s", "small", "del", "ins", "kbd", "samp", "var", "mark", "u",
}


class _Scan(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: set[str] = set()
        self.classes: set[str] = set()
        self.inline_styles = 0
        self.h1 = 0
        self.h2_ids: list[str] = []
        self.toc_hrefs: list[str] = []
        self.text: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        self.tags.add(tag)
        if tag in ("script", "style"):
            self._skip += 1
        if "style" in attributes:
            self.inline_styles += 1
        for name in (attributes.get("class") or "").split():
            self.classes.add(name)
        if tag == "h1":
            self.h1 += 1
        if tag == "h2":
            self.h2_ids.append(attributes.get("id") or "")
        href = attributes.get("href") or ""
        if href.startswith("#"):
            self.toc_hrefs.append(href[1:])

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.text.append(data)


def allowed_classes(repo: Path) -> set[str]:
    css = repo / "assets" / "style.css"
    if not css.is_file():
        return set()
    return set(CLASS_RE.findall(css.read_text(encoding="utf-8")))


def _load_meta(path: Path, problems: list[str]) -> dict[str, Any]:
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        problems.append(f"{path.name} is not readable JSON: {exc}")
        return {}
    if not isinstance(meta, dict):
        problems.append(f"{path.name} must contain a JSON object")
        return {}
    missing = REQUIRED_META - meta.keys()
    if missing:
        problems.append(f"{path.name} is missing: {', '.join(sorted(missing))}")
    return meta


def validate_article(repo: Path, html_path: Path, level: str) -> list[str]:
    """Return a list of human-readable problems; empty means publishable."""

    problems: list[str] = []
    html_path = Path(html_path)
    meta_path = html_path.with_suffix(".json")

    if level not in LEVEL_WORDS:
        return [f"unknown level: {level}"]
    if not html_path.is_file():
        return [f"missing article: {html_path.name}"]
    if not meta_path.is_file():
        return [f"missing metadata: {meta_path.name}"]

    size = html_path.stat().st_size
    if size > MAX_BYTES:
        problems.append(f"article is {size} bytes, over the {MAX_BYTES} limit")

    meta = _load_meta(meta_path, problems)
    html = html_path.read_text(encoding="utf-8")

    scan = _Scan()
    scan.feed(html)
    scan.close()

    unknown = scan.classes - allowed_classes(repo)
    if unknown:
        problems.append(f"unknown CSS classes: {', '.join(sorted(unknown))}")
    if scan.inline_styles:
        problems.append("inline style attributes are not allowed")

    forbidden = scan.tags & FORBIDDEN_TAGS
    if forbidden:
        problems.append(f"forbidden tags: {', '.join(sorted(forbidden))}")
    unexpected = scan.tags - ALLOWED_TAGS - FORBIDDEN_TAGS
    if unexpected:
        problems.append(f"unexpected tags: {', '.join(sorted(unexpected))}")

    if scan.h1 != 1:
        problems.append(f"expected exactly one h1, found {scan.h1}")
    missing_ids = [index for index, value in enumerate(scan.h2_ids) if not value]
    if missing_ids:
        problems.append("every h2 needs an id")
    if len(set(scan.h2_ids)) != len(scan.h2_ids):
        problems.append("h2 ids must be unique")
    broken = [target for target in scan.toc_hrefs if target not in scan.h2_ids]
    if broken:
        problems.append(f"table of contents links to missing ids: {', '.join(broken)}")

    stylesheet = re.findall(r'<link[^>]*href="([^"]+\.css)"', html, re.I)
    if not stylesheet:
        problems.append("no stylesheet link found")
    else:
        resolved = (html_path.parent / stylesheet[0]).resolve()
        if not resolved.is_file():
            problems.append(f"stylesheet link does not resolve: {stylesheet[0]}")

    words = len(re.findall(r"\b[\w'-]+\b", " ".join(scan.text)))
    low, high = LEVEL_WORDS[level]
    if not low <= words <= high:
        problems.append(f"{words} words is outside the {level} range {low}-{high}")

    sources = meta.get("sources") if isinstance(meta, dict) else None
    if not isinstance(sources, list) or not sources:
        problems.append("meta.json needs a non-empty sources list")
        sources = []
    else:
        for position, source in enumerate(sources, start=1):
            if not isinstance(source, dict) or not source.get("title") or not str(
                source.get("url", "")
            ).startswith("https://"):
                problems.append(f"source {position} needs a title and an https url")

    cited = {int(value) for value in CITATION_RE.findall(" ".join(scan.text))}
    if sources:
        out_of_range = sorted(number for number in cited if not 1 <= number <= len(sources))
        if out_of_range:
            problems.append(
                f"citations without a source: {', '.join(str(n) for n in out_of_range)}"
            )
        if not cited:
            problems.append("no inline citations were found")

    if meta:
        category = meta.get("category")
        if category != html_path.parent.relative_to(repo / "content").as_posix():
            problems.append("meta.json category does not match the directory")
        if meta.get("slug") != html_path.stem:
            problems.append("meta.json slug does not match the file name")
        if not isinstance(meta.get("date"), str) or not DATE_RE.match(meta["date"]):
            problems.append("meta.json date must be YYYY-MM-DD")
        if not isinstance(meta.get("words"), int):
            problems.append("meta.json words must be an integer")
        if not str(meta.get("title", "")).strip():
            problems.append("meta.json title must not be empty")
        if not str(meta.get("summary", "")).strip():
            problems.append("meta.json summary must not be empty")

    return problems
