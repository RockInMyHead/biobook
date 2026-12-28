"""Check discovery and the actual rendered pages with an isolated SQLite database."""
import contextlib
from datetime import date
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient


class ConclusionGuides(unittest.TestCase):
    HUB = "vyvod-laboratornoy-raboty"
    SLUGS = {HUB, HUB + "-po-fizike", HUB + "-po-himii", HUB + "-po-biologii",
             "vyvod-po-tablice-i-grafiku", "vyvod-esli-gipoteza-ne-podtverdilas"}
    SITE = "https://labjournal.tech"
    KEY = "ab12" * 8

    @classmethod
    def setUpClass(cls):
        web = Path(__file__).resolve().parents[1]
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.addClassCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        Path("data").mkdir()
        Path("data/indexnow_key.txt").write_text(cls.KEY, encoding="ascii")
        sys.path.insert(0, str(web))
        cls.addClassCleanup(sys.path.remove, str(web))
        env = patch.dict(os.environ, {
            "BASE_PATH": "", "SITE_ORIGIN": cls.SITE, "TG_BOT_TOKEN": "", "DAILY_REPORT_ENABLED": "0",
            "NOTEBOOKS_PATH": str(Path.cwd() / "notebooks"),
            "EXPERIMENT_FILES_DIR": str(Path.cwd() / "attachments"),
        })
        env.start()
        cls.addClassCleanup(env.stop)
        today = patch("guide_publish.guide_publish_today", return_value=date(2026, 12, 28))
        today.start()
        cls.addClassCleanup(today.stop)
        spec = importlib.util.spec_from_file_location("conclusion_test_app", web / "app.py")
        cls.module = importlib.util.module_from_spec(spec)
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(cls.module)
        cls.addClassCleanup(cls.module.engine.dispose)
        cls.client = TestClient(cls.module.app, base_url=cls.SITE, follow_redirects=False,
                                headers={"user-agent": "LabJournal-IndexNowBot/1.0"})
        cls.addClassCleanup(cls.client.close)

    def public(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        self.assertNotIn("noindex", response.headers.get("X-Robots-Tag", "").lower(), path)
        return response.text

    def test_discovery(self):
        sitemap = ET.fromstring(self.public("/sitemap.xml"))
        listed = [n.text for n in sitemap.findall("{*}url/{*}loc")]
        hub = BeautifulSoup(self.public("/guides/"), "html.parser")
        full, compact = self.public("/llms-full.txt"), self.public("/llms.txt")
        for slug in self.SLUGS:
            path = f"/guides/{slug}/"
            url = self.SITE + path
            self.assertEqual(listed.count(url), 1, slug)
            self.assertIsNotNone(hub.find("a", href=path), slug)
            self.assertIn(url, full)
            self.assertIn(url, compact)

    def test_articles_and_visible_schema(self):
        titles = set()
        descriptions = set()
        for slug in self.SLUGS:
            with self.subTest(slug=slug):
                path = f"/guides/{slug}/"
                page = BeautifulSoup(self.public(path), "html.parser")
                url = self.SITE + path
                self.assertEqual([n["href"] for n in page.select('link[rel="canonical"]')], [url])
                self.assertEqual(page.select_one('meta[property="og:url"]')["content"], url)
                self.assertNotIn("noindex", page.select_one('meta[name="robots"]')["content"])
                self.assertEqual(len(page.select("h1")), 1)
                titles.add(page.title.get_text())
                descriptions.add(page.select_one('meta[name="description"]')["content"])
                graph = json.loads(page.select_one('script[type="application/ld+json"]').string)["@graph"]
                nodes = {n["@type"]: n for n in graph}
                article = nodes["Article"]
                self.assertEqual(article["headline"], page.h1.get_text())
                self.assertEqual(article["url"], url)
                self.assertEqual(article["articleSection"], "Вывод лабораторной работы")
                self.assertEqual(article["description"], page.select_one('meta[name="description"]')["content"])
                self.assertEqual(self.client.get(article["image"]).status_code, 200)
                self.assertEqual([c["name"] for c in nodes["BreadcrumbList"]["itemListElement"]],
                                 [c.get_text(strip=True) for c in page.select("nav.crumbs li")])
                faq = nodes["FAQPage"]["mainEntity"]
                self.assertGreaterEqual(len(faq), 2)
                self.assertEqual([(q["name"], q["acceptedAnswer"]["text"]) for q in faq],
                                 [(d.summary.get_text(), d.p.get_text()) for d in page.select("article details")])
                hrefs = {a["href"] for a in page.select("article a[href]")}
                for other in self.SLUGS - {slug}:
                    self.assertIn(f"/guides/{other}/", {urlsplit(h).path for h in hrefs})
                self.assertTrue(any(h.startswith("https://") for h in hrefs))
                for link in hrefs:
                    ref = urlsplit(link)
                    if ref.netloc:
                        continue
                    target = BeautifulSoup(self.public(ref.path), "html.parser") if ref.path else page
                    if ref.fragment:
                        self.assertIsNotNone(target.find(id=ref.fragment), link)
                self.assertEqual(page.select_one("[data-guide-photo]")["href"], "/#photoDrop")
        self.assertEqual(len(titles), len(self.SLUGS))
        self.assertEqual(len(descriptions), len(self.SLUGS))
        self.assertIsNotNone(BeautifulSoup(self.public("/"), "html.parser").select_one("#photoDrop #choosePhoto"))

    def test_only_the_verification_file_is_public(self):
        url = "/" + self.KEY + ".txt"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, self.KEY)
        self.assertIn("noindex", response.headers.get("X-Robots-Tag", ""))
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.client.get("/" + "f" * 32 + ".txt").status_code, 404)
        self.assertNotIn(self.KEY, self.public("/sitemap.xml"))
        self.assertNotIn(self.KEY, self.public("/llms-full.txt"))
        with patch.object(self.module, "BASE_PATH", "/demo"):
            self.assertEqual(self.module._indexnow_key(), "")
