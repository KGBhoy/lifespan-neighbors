"""Checks on the data and on the built site. Run: python -m unittest discover tests"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build  # noqa: E402


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links, self.ids = [], set()
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.ids.add(attrs.get("id"))
        self.links += [v for k, v in attrs.items() if k in ("href", "src") and v]


class AgeMath(unittest.TestCase):
    def test_age_parts(self):
        for born, died, want in [
            ((1950, 6, 15), (2000, 6, 14), (49, 365)), ((1950, 6, 15), (2000, 6, 15), (50, 0)),
            ((1904, 2, 29), (1905, 2, 28), (1, 0)), ((1904, 2, 29), (1908, 2, 28), (3, 365)),
            ((1904, 2, 29), (1908, 2, 29), (4, 0)), ((1950, 12, 31), (2000, 1, 1), (49, 1)),
        ]:
            self.assertEqual(build.age_parts(date(*born), date(*died)), want, (born, died))


class Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.people = build.load_people()

    def test_people(self):
        self.assertGreaterEqual(len(self.people), 20000)
        self.assertEqual(len({p["q"] for p in self.people}), len(self.people), "duplicate people")
        for p in self.people:
            self.assertTrue(p["n"] and p["w"] and p["age"] >= 0 and p["b"] >= "1800", p["q"])
        names = {p["n"] for p in self.people}
        self.assertLessEqual({"Albert Einstein", "Charles Darwin", "Marie Curie", "Freddie Mercury"}, names)

    def test_known_cases_are_filed_correctly(self):
        by_name = {p["n"]: p for p in self.people}
        for name, field in {"Winston Churchill": "politics", "James A. Garfield": "politics",
                            "Albert Einstein": "science", "Victor Hugo": "writing"}.items():
            self.assertEqual(by_name[name]["f"], field, name)
        for name in ("Adolf Hitler", "Kurt Cobain", "John Lennon", "Emmett Till"):
            self.assertTrue(by_name[name]["hidden"], name)

    def test_late_starters(self):
        self.assertGreaterEqual(len(build.load_late_starters()), 40)


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        build.DIST = cls.dist = Path(cls.tmp.name) / "dist"
        os.environ["SITE_URL"] = "https://site.example"
        build.main()
        cls.pages = {p: Links(p.read_text(encoding="utf-8")) for p in cls.dist.rglob("*.html")}
        cls.site = json.loads((cls.dist / "data" / "site.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_internal_links_resolve(self):
        for page, parsed in self.pages.items():
            for link in parsed.links:
                url = urlsplit(link)
                if url.scheme:
                    self.assertEqual(url.scheme, "https", link)
                    if url.netloc != "site.example":
                        continue
                if url.path.startswith("/"):
                    target = self.dist / url.path.lstrip("/")
                else:
                    target = (page.parent / url.path) if url.path else page
                if target.is_dir():
                    target = target / "index.html"
                self.assertTrue(target.is_file(), f"{page.relative_to(self.dist)} links to missing {link}")
                if url.fragment:
                    ids = Links(target.read_text(encoding="utf-8")).ids
                    self.assertIn(url.fragment, ids, link)

    def test_every_age_page(self):
        self.assertGreater(len(self.site["pages"]), 70)
        for age in self.site["pages"]:
            text = (self.dist / "died-at" / str(age) / "index.html").read_text(encoding="utf-8")
            self.assertIn(f"<title>Famous people who died at {age}</title>", text)
            self.assertTrue((self.dist / "share" / f"{age}.png").is_file())
            before_details = text.split("<details>")[0]
            self.assertNotIn('class="tag"', before_details, f"sensitive person shown openly at {age}")

    def test_age_files_match_counts(self):
        for age, count in enumerate(self.site["counts"]["all"]):
            rows = json.loads((self.dist / "data" / "age" / f"{age}.json").read_text(encoding="utf-8"))
            self.assertEqual(len(rows), count, age)
            self.assertTrue(all(age * 365.25 - 2 < r["days"] < (age + 1) * 365.25 + 2 for r in rows), age)

    def test_home_opens_on_late_starters(self):
        text = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'id="tab-(\w+)"[^>]*aria-selected="true"', text), ["late"])
        self.assertEqual(re.findall(r'role="tabpanel" id="panel-(\w+)"[^>]* hidden>', text), ["younger", "older"])

    def test_404_page_uses_the_base_path(self):
        code = ("import build,sys;from pathlib import Path;build.DIST=Path(sys.argv[1])/'dist';"
                "build.share_image=lambda *a:None;build.main()")
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "BASE_PATH": "/some-repo"}
            subprocess.run([sys.executable, "-c", code, tmp], cwd=ROOT, env=env, check=True, capture_output=True)
            links = Links((Path(tmp) / "dist" / "404.html").read_text(encoding="utf-8")).links
        local = [link for link in links if not link.startswith("https:")]
        self.assertTrue(local and all(link.startswith("/some-repo/") for link in local), local)

    def test_nothing_loads_from_other_sites(self):
        for page in self.pages:
            text = page.read_text(encoding="utf-8")
            self.assertFalse(re.search(r'<(?:script|img|iframe)[^>]+src="https?:', text), page)
            self.assertFalse(re.search(r'rel="stylesheet" href="https?:', text), page)

    def test_preview_build_is_not_indexed(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = ("import build,sys;from pathlib import Path;build.DIST=Path(sys.argv[1])/'dist';"
                    "build.share_image=lambda *a:None;build.main()")
            env = {**os.environ, "SITE_URL": ""}
            subprocess.run([sys.executable, "-c", code, tmp], cwd=ROOT, env=env, check=True, capture_output=True)
            home = (Path(tmp) / "dist" / "index.html").read_text(encoding="utf-8")
            self.assertIn('name="robots" content="noindex"', home)
            self.assertFalse((Path(tmp) / "dist" / "sitemap.xml").exists())
        self.assertNotIn("noindex", (self.dist / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
