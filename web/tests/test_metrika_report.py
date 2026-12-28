import os
import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

from services.metrika_report import daily_comparison


DAY = date(2026, 12, 27)


class MetrikaComparisonTests(unittest.TestCase):
    def compare(self, *results):
        self.requests = []
        responses = iter(results)

        def handle(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.scheme, "https")
            self.assertEqual(request.url.host, "api-metrika.yandex.net")
            self.assertEqual(request.headers["Authorization"], "OAuth sample-token")
            self.assertNotIn("sample-token", str(request.url))
            self.requests.append(request)
            result = next(responses)
            if isinstance(result, Exception):
                raise result
            return result if isinstance(result, httpx.Response) else httpx.Response(200, json=result)

        original = httpx.Client

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            self.assertLessEqual(kwargs["timeout"].read, 5)
            return original(transport=httpx.MockTransport(handle), **kwargs)

        with patch.dict(os.environ, {"YANDEX_METRIKA_TOKEN": "sample-token"}), \
                patch("services.metrika_report.httpx.Client", side_effect=client):
            report = daily_comparison(DAY)
        self.assertNotIn("sample-token", str(report))
        return report

    def test_no_credentials_leaves_comparison_unknown_but_provides_day_links(self):
        with patch.dict(os.environ, {"YANDEX_METRIKA_TOKEN": ""}), \
                patch("services.metrika_report.httpx.Client") as client:
            report = daily_comparison(DAY)
            client.assert_not_called()
        self.assertEqual(report["status"], "not_configured")
        self.assertIsNone(report["users"])
        for name, path in (("metrika_url", "/stat/traffic"), ("webvisor_url", "/stat/visor")):
            url = urlsplit(report[name])
            self.assertEqual(url.netloc, "metrika.yandex.ru")
            self.assertEqual(url.path, path)
            self.assertEqual(parse_qs(url.query), {"id": ["114213599"], "period": ["2026-12-27:2026-12-27"]})

    def test_separate_robot_filter_and_aggregate_requests(self):
        report = self.compare(
            {"totals": [23.0, 40.0, 41.75]},
            {"totals": [12]},
            {"counter": {"code_options": {"visor": 1}}},
        )
        self.assertEqual(report["status"], "ok")
        self.assertEqual((report["users"], report["visits"], report["avg_visit_seconds"]), (23, 40, 41.75))
        self.assertEqual(report["robot_visits"], 12)
        self.assertIs(report["webvisor_enabled"], True)
        main, bots, counter = self.requests
        for request in (main, bots):
            self.assertEqual(request.url.path, "/stat/v1/data")
            self.assertEqual(request.url.params["timezone"], "+03:00")
            self.assertEqual(request.url.params["date1"], DAY.isoformat())
            self.assertEqual(request.url.params["date2"], DAY.isoformat())
            self.assertEqual(request.url.params["ids"], "114213599")
            self.assertEqual(request.url.params["accuracy"], "full")
        self.assertEqual(main.url.params["filters"], "ym:s:isRobot=='No'")
        self.assertEqual(main.url.params["metrics"], "ym:s:users,ym:s:visits,ym:s:avgVisitDurationSeconds")
        self.assertNotIn("filters", bots.url.params)
        self.assertEqual(bots.url.params["metrics"], "ym:s:robotVisits")
        self.assertEqual(counter.url.path, "/management/v1/counter/114213599")

    def test_zero_visits_and_hidden_robot_metric(self):
        report = self.compare(
            {"totals": [0, 0, 0]}, {"totals": [None]}, {"counter": {"code_options": {"visor": 0}}},
        )
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["users"], 0)
        self.assertIsNone(report["avg_visit_seconds"])
        self.assertIsNone(report["robot_visits"])
        self.assertIs(report["webvisor_enabled"], False)

    def test_optional_checks_cannot_invalidate_main_totals(self):
        report = self.compare({"totals": [9, 19, 0]}, httpx.ReadTimeout("timeout"), httpx.Response(403))
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["avg_visit_seconds"], 0)
        self.assertIsNone(report["robot_visits"])
        self.assertIsNone(report["webvisor_enabled"])

    def test_errors_are_distinct_from_zero_and_do_not_follow_redirects(self):
        for value in (
            {"totals": [1, 1, 1], "sampled": True}, {"totals": [None, None, None]},
            {"totals": [-1, 1, 0]}, {"totals": []}, httpx.Response(200, content=b"not json"),
            httpx.Response(302, headers={"location": "https://example.org/"}),
            httpx.Response(429), httpx.ConnectTimeout("timeout"),
        ):
            with self.subTest(value=value):
                report = self.compare(value)
                self.assertEqual(report["status"], "unavailable")
                self.assertIsNone(report["users"])
                self.assertEqual(len(self.requests), 1)
        for status in (401, 403):
            self.assertEqual(self.compare(httpx.Response(status))["status"], "forbidden")
