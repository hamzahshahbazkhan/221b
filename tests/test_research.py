import json
import tempfile
import unittest
from pathlib import Path

from control.research import render, validate


CLASSES = [
    "wrap", "site-header", "site-title", "site-nav", "footer", "breadcrumbs",
    "article", "article-header", "meta", "tag", "tldr", "toc", "section",
    "sources", "source", "callout", "index-list", "index-item",
]
CSS = "\n".join(f".{name} {{}}" for name in CLASSES) + "\n"

BASE = """<!doctype html><html><head><title>{{title}}</title></head>
<body><header class="site-header"><a href="{{root}}index.html">Index</a></header>
<main class="wrap">{{content}}</main><footer class="footer">{{footer}}</footer></body></html>"""

INDEX = """<section class="article"><header class="article-header">
<h1>{{title}}</h1><p class="meta">{{meta}}</p></header>
{{categories}}<ul class="index-list">{{items}}</ul></section>"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / "assets").mkdir()
        (self.repo / "assets" / "style.css").write_text(CSS)
        (self.repo / "templates").mkdir()
        (self.repo / "templates" / "base.html").write_text(BASE)
        (self.repo / "templates" / "index.html").write_text(INDEX)
        (self.repo / "content").mkdir()

    def write_article(
        self,
        category="inbox",
        slug="note",
        words=300,
        citation="[1]",
        classes="article",
        extra="",
        meta_overrides=None,
        sources=None,
        toc="#s1",
        h2_id="s1",
    ):
        directory = self.repo / "content" / category
        directory.mkdir(parents=True, exist_ok=True)
        depth = category.count("/") + 2  # content/<category> is one level deeper
        css = "../" * depth + "assets/style.css"
        body = " ".join(["filler"] * words)
        html = f"""<!doctype html><html><head><title>T</title>
<link rel="stylesheet" href="{css}"></head><body>
<main class="wrap"><nav class="breadcrumbs">x</nav>
<article class="{classes}"><header class="article-header">
<h1>Title</h1><p class="meta">m</p></header>
<div class="tldr"><p>short</p></div>
<nav class="toc"><ol><li><a href="{toc}">S</a></li></ol></nav>
<section class="section"><h2 id="{h2_id}">Section</h2><p>{body} {citation}</p></section>
<section class="sources"><h2 id="sources">Sources</h2><ol>
<li class="source"><a href="https://example.com">E</a></li></ol></section>
</article></main></body></html>{extra}"""
        (directory / f"{slug}.html").write_text(html)
        meta = {
            "title": "Title",
            "summary": "Summary",
            "category": category,
            "slug": slug,
            "date": "2026-11-22",
            "words": words,
            "sources": sources if sources is not None else [{"title": "E", "url": "https://example.com"}],
        }
        if meta_overrides:
            meta.update(meta_overrides)
        (directory / f"{slug}.json").write_text(json.dumps(meta))
        return directory / f"{slug}.html"


class ValidateTests(Fixture):
    def test_a_good_article_passes(self):
        article = self.write_article()
        self.assertEqual(validate.validate_article(self.repo, article, "shallow"), [])

    def test_unknown_class_is_rejected(self):
        article = self.write_article(classes="article fancy-box")
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("unknown CSS classes" in p for p in problems))

    def test_script_tag_is_rejected(self):
        article = self.write_article(extra="<script>alert(1)</script>")
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("forbidden tags" in p for p in problems))

    def test_broken_toc_is_rejected(self):
        article = self.write_article(toc="#missing")
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("table of contents" in p for p in problems))

    def test_missing_h2_id_is_rejected(self):
        article = self.write_article(h2_id="")
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("every h2 needs an id" in p for p in problems))

    def test_citation_without_source_is_rejected(self):
        article = self.write_article(citation="[7]")
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("citations without a source" in p for p in problems))

    def test_category_mismatch_is_rejected(self):
        article = self.write_article(meta_overrides={"category": "elsewhere"})
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("does not match the directory" in p for p in problems))

    def test_slug_mismatch_is_rejected(self):
        article = self.write_article(meta_overrides={"slug": "other"})
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("slug does not match" in p for p in problems))

    def test_short_article_is_rejected(self):
        article = self.write_article(words=20)
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("outside the shallow range" in p for p in problems))

    def test_empty_sources_are_rejected(self):
        article = self.write_article(sources=[])
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("sources list" in p for p in problems))

    def test_insecure_source_url_is_rejected(self):
        article = self.write_article(sources=[{"title": "E", "url": "http://example.com"}])
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("https url" in p for p in problems))

    def test_missing_metadata_is_rejected(self):
        article = self.write_article()
        article.with_suffix(".json").unlink()
        problems = validate.validate_article(self.repo, article, "shallow")
        self.assertTrue(any("missing metadata" in p for p in problems))

    def test_unknown_level_is_rejected(self):
        article = self.write_article()
        self.assertEqual(
            validate.validate_article(self.repo, article, "enormous"),
            ["unknown level: enormous"],
        )


class RenderTests(Fixture):
    def test_indexes_are_written_for_every_level(self):
        self.write_article(category="hobby/cubing/f2l", slug="lookahead", words=300)
        written = render.build_indexes(self.repo)
        names = {path.relative_to(self.repo).as_posix() for path in written}
        self.assertEqual(
            names,
            {"index.html", "hobby/index.html", "hobby/cubing/index.html", "hobby/cubing/f2l/index.html"},
        )

    def test_root_index_links_to_the_article(self):
        self.write_article(category="hobby/cubing/f2l", slug="lookahead", words=300)
        render.build_indexes(self.repo)
        root = (self.repo / "index.html").read_text()
        self.assertIn('href="content/hobby/cubing/f2l/lookahead.html"', root)
        self.assertIn('href="hobby/index.html"', root)

    def test_category_index_uses_relative_links(self):
        self.write_article(category="hobby/cubing/f2l", slug="lookahead", words=300)
        render.build_indexes(self.repo)
        page = (self.repo / "hobby/cubing/f2l/index.html").read_text()
        self.assertIn('href="../../../content/hobby/cubing/f2l/lookahead.html"', page)
        self.assertIn('href="../../../index.html"', page)

    def test_intermediate_category_lists_its_child(self):
        self.write_article(category="hobby/cubing/f2l", slug="lookahead", words=300)
        self.write_article(category="hobby/chess", slug="openings", words=300)
        render.build_indexes(self.repo)
        page = (self.repo / "hobby/index.html").read_text()
        self.assertIn('href="../hobby/cubing/index.html"', page)
        self.assertIn('href="../hobby/chess/index.html"', page)
        self.assertIn('href="../content/hobby/cubing/f2l/lookahead.html"', page)

    def test_empty_site_still_renders(self):
        render.build_indexes(self.repo)
        self.assertIn("No notes yet", (self.repo / "index.html").read_text())


if __name__ == "__main__":
    unittest.main()
