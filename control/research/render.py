"""Regenerate the root and category index pages from article metadata.

Indexes are derived, never written by the agent: the site stays consistent even
if a page is hand-edited, and a lost index is one function call away.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any


SITE_TITLE = "Research notes"
FOOTER = "Written and published from a private homelab. Sources are listed with each note."


def load_articles(repo: Path) -> list[dict[str, Any]]:
    """Read every ``content/**/*.json`` that has a matching HTML file."""

    articles: list[dict[str, Any]] = []
    content = repo / "content"
    if not content.is_dir():
        return articles
    for meta_path in sorted(content.rglob("*.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        if not meta_path.with_suffix(".html").is_file():
            continue
        articles.append(meta)
    articles.sort(key=lambda item: (str(item.get("date", "")), str(item.get("title", ""))), reverse=True)
    return articles


def _categories(categories: set[str]) -> set[str]:
    """Expand ``a/b/c`` into ``a``, ``a/b`` and ``a/b/c``."""

    expanded: set[str] = set()
    for category in categories:
        parts = category.split("/")
        for index in range(1, len(parts) + 1):
            expanded.add("/".join(parts[:index]))
    return expanded


def _page(repo: Path, title: str, description: str, root: str, body: str) -> str:
    base = (repo / "templates" / "base.html").read_text(encoding="utf-8")
    return (
        base.replace("{{site_title}}", SITE_TITLE)
        .replace("{{title}}", escape(title))
        .replace("{{description}}", escape(description))
        .replace("{{root}}", root)
        .replace("{{footer}}", FOOTER)
        .replace("{{content}}", body)
    )


def _item(article: dict[str, Any], prefix: str) -> str:
    category = str(article.get("category", ""))
    slug = str(article.get("slug", ""))
    href = f"{prefix}content/{category}/{slug}.html"
    date = escape(str(article.get("date", "")))
    return (
        '<li class="index-item">'
        f'<h2><a href="{escape(href)}">{escape(str(article.get("title", "")))}</a></h2>'
        f"<p>{escape(str(article.get('summary', '')))}</p>"
        f'<p class="meta"><time datetime="{date}">{date}</time> '
        f'<a class="tag" href="{prefix}{escape(category)}/index.html">{escape(category)}</a></p>'
        "</li>"
    )


def _index_body(
    repo: Path,
    title: str,
    meta: str,
    subcategories: list[str],
    prefix: str,
    articles: list[dict[str, Any]],
) -> str:
    template = (repo / "templates" / "index.html").read_text(encoding="utf-8")

    categories_html = ""
    if subcategories:
        links = "".join(
            f'<li><a href="{prefix}{escape(path)}/index.html">{escape(path.split("/")[-1])}</a></li>'
            for path in sorted(subcategories)
        )
        categories_html = (
            '<nav class="toc" aria-label="Categories">'
            "<strong>Categories</strong>"
            f"<ol>{links}</ol></nav>"
        )

    items_html = "".join(_item(article, prefix) for article in articles)
    if not items_html:
        items_html = '<li class="index-item"><p>No notes yet.</p></li>'

    return (
        template.replace("{{title}}", escape(title))
        .replace("{{meta}}", escape(meta))
        .replace("{{categories}}", categories_html)
        .replace("{{items}}", items_html)
    )


def build_indexes(repo: Path) -> list[Path]:
    """Rewrite the root and every category index; return the written paths."""

    articles = load_articles(repo)
    categories = _categories({str(article.get("category", "")) for article in articles})
    written: list[Path] = []

    def write(relative: str, title: str, meta: str, subcategories: list[str], subset: list[dict[str, Any]]) -> None:
        depth = 0 if relative == "." else relative.count("/") + 1
        prefix = "../" * depth
        body = _index_body(repo, title, meta, subcategories, prefix, subset)
        description = f"Notes under {title}." if relative != "." else "All notes, grouped by category."
        html = _page(repo, title, description, prefix, body)
        target = repo / relative / "index.html" if relative != "." else repo / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
        written.append(target)

    write(".", SITE_TITLE, f"{len(articles)} notes", sorted({c.split('/')[0] for c in categories}), articles)

    for category in sorted(categories):
        depth = category.count("/") + 1
        children = sorted(
            candidate
            for candidate in categories
            if candidate.startswith(category + "/") and candidate.count("/") == depth
        )
        subset = [a for a in articles if str(a.get("category", "")).startswith(category + "/") or a.get("category") == category]
        write(category, category, f"{len(subset)} notes", children, subset)

    return written
