"""Offline tests. No connections to the website or IndexNow."""
import io
import json
import unittest
from contextlib import ExitStack, redirect_stdout
from unittest.mock import patch

import indexnow_guides as ping


class IndexNowTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.log = io.StringIO()
        self.api = stack.enter_context(patch.object(ping, "HTTPSConnection")).return_value
        self.response = self.api.getresponse.return_value.__enter__.return_value
        self.response.status = 202
        self.key = "b" * 32
        self.path = "web/content/guides/vyvod-body.html"
        self.url = ping.HUB + "vyvod/"
        listed = [ping.HUB, self.url, ping.HUB + "unchanged/"]
        self.pages = {
            "/sitemap.xml": ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
                             "".join(f"<url><loc>{url}</loc></url>" for url in listed) + "</urlset>").encode(),
            "/guides/": f'<link rel="canonical" href="{ping.HUB}">'.encode(),
            "/guides/vyvod/": f'<link rel="canonical" href="{self.url}">'.encode(),
            f"/{self.key}.txt": self.key.encode(),
        }
        self.get = stack.enter_context(patch.object(ping, "get", side_effect=self.pages.__getitem__))
        stack.enter_context(redirect_stdout(self.log))

    def test_only_listed_changes_and_hub_no_key_logged(self):
        ping.notify([self.path, self.path, "web/content/guides/future-body.html"], self.key)
        method, path, data, _ = self.api.request.call_args.args
        self.assertEqual((method, path), ("POST", "/indexnow"))
        self.assertEqual(json.loads(data), {"key": self.key, "host": "labjournal.tech",
                                            "urlList": [self.url, ping.HUB]})
        self.assertIn("HTTP 202", self.log.getvalue())
        self.assertNotIn(self.key, self.log.getvalue())

    def test_no_changes_and_no_live_guides(self):
        ping.notify(["web/app.py", "web/content/guides/../admin-body.html"], self.key)
        self.get.assert_not_called()
        ping.notify(["web/content/guides/future-body.html"], self.key)
        self.get.assert_called_once_with("/sitemap.xml")
        self.api.request.assert_not_called()

    def test_missing_canonical_noindex_or_wrong_key(self):
        page = self.pages["/guides/vyvod/"]
        for html in (b"login", self.pages["/guides/"], page + b'<meta name="robots" content="noindex">'):
            self.pages["/guides/vyvod/"] = html
            ping.notify([self.path], self.key)
        self.pages["/guides/vyvod/"] = page
        self.pages[f"/{self.key}.txt"] = b"invalid"
        ping.notify([self.path], self.key)
        self.api.request.assert_not_called()

    def test_remote_rejection_only_warns(self):
        self.response.status = 429
        ping.notify([self.path], self.key)
        self.assertIn("::warning::IndexNow returned HTTP 429", self.log.getvalue())
