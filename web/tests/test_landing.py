"""Checks for the public Jinja page without starting the application or a database."""
import json
from pathlib import Path
import unittest
from types import SimpleNamespace

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, StrictUndefined


WEB = Path(__file__).resolve().parents[1]


def landing(*, prefix="", user="", demo=False, **context):
    env = Environment(loader=FileSystemLoader(WEB / "templates"), autoescape=True, undefined=StrictUndefined)
    html = env.get_template("index.html").render(
        **context,
        base_path=prefix,
        site_origin="https://example.org",
        legal_base_url="https://example.org",
        demo_mode=demo,
        landing_user=user,
        session_user=user,
        start_path=prefix + ("/dashboard" if demo else "/login?mode=register"),
        welcome_trial_days=30,
        faq_landing=[{"question": "Сколько стоит журнал?", "answer": "Есть бесплатный тариф."}],
    )
    return BeautifulSoup(html, "html.parser")


class LandingPageTests(unittest.TestCase):
    def test_navigation_and_examples(self):
        page = landing()
        ids = [tag["id"] for tag in page.select("[id]")]
        self.assertEqual(len(ids), len(set(ids)))
        for link in page.select('a[href^="#"]'):
            self.assertIn(link["href"][1:], ids)
        for control in page.select("[aria-controls]"):
            self.assertIn(control["aria-controls"], ids)
        self.assertEqual(9, len(page.select('[role="tab"]')))
        self.assertEqual(1, len(page.select('[role="tabpanel"]:not([hidden])')))
        self.assertEqual("study-chemistry", page.select_one('[role="tab"][aria-selected="true"]')["aria-controls"])
        self.assertEqual(4, len(page.select(".journal-step")))
        self.assertEqual(3, len(page.select(".lj-chat-options button")))
        schema = json.loads(page.select_one('script[type="application/ld+json"]').string)
        faq = next(item for item in schema["@graph"] if item["@type"] == "FAQPage")
        self.assertEqual(page.select_one("#faq summary").text, faq["mainEntity"][0]["name"])

    def test_assets_and_downloads_under_base_path(self):
        prefix = "/bio-notebook"
        page = landing(prefix=prefix)
        self.assertNotIn("figma.com/api/", str(page))
        for tag in page.select('main [src], link[rel="stylesheet"], script[src], a[download]'):
            url = tag.get("src") or tag.get("href")
            self.assertTrue(url.startswith(prefix + "/static/"), url)
            self.assertGreater((WEB / url[len(prefix) + 1:].split("?", 1)[0]).stat().st_size, 0)
        self.assertEqual({".docx", ".pdf"}, {Path(a["href"]).suffix for a in page.select("a[download]")})

    def test_activity_requires_visit_token_and_respects_prefix_and_demo(self):
        request = SimpleNamespace(state=SimpleNamespace(visit_token="abcd" * 8))
        page = landing(prefix="/bio-notebook", request=request)
        scripts = page.select('script[src*="visit-activity.js"]')
        self.assertEqual(1, len(scripts))
        self.assertEqual("/bio-notebook/api/visits/activity", scripts[0]["data-endpoint"])
        self.assertEqual(request.state.visit_token, scripts[0]["data-token"])
        self.assertIsNone(landing().select_one('script[src*="visit-activity.js"]'))
        self.assertIsNone(landing(demo=True, request=request).select_one('script[src*="visit-activity.js"]'))

    def test_account_and_demo_navigation(self):
        demo = landing(prefix="/demo", demo=True)
        self.assertIsNotNone(demo.select_one("#heroNav"))
        self.assertIsNone(demo.select_one('#ceny, a[href$="#ceny"]'))
        self.assertEqual("/demo/dashboard", demo.select_one("#photoPreview .lj-button")["href"])
        page = landing(user="student")
        self.assertEqual("/dashboard?user=student", page.select_one(".lj-account a")["href"])
        self.assertEqual("/login?mode=register", landing().select_one(".lj-account .lj-signup")["href"])
