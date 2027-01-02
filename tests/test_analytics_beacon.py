"""Regression tests for the Cloudflare Web Analytics beacon (shell v49).

The beacon must stay on both public HTML pages, and the CSP served by
functions/[[path]].js must keep allowing the beacon script and its
data endpoint, or analytics silently stops reporting.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "c3aa1336a55243a0a162ff5f548a25b8"
BEACON_SRC = "https://static.cloudflareinsights.com/beacon.min.js"


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class AnalyticsBeaconTest(unittest.TestCase):
    def assert_beacon(self, rel):
        html = read(rel)
        scripts = re.findall(r"<script\b[^>]*cloudflareinsights[^>]*>", html)
        self.assertEqual(len(scripts), 1, f"{rel}: expected exactly one beacon script")
        tag = scripts[0]
        self.assertIn(f'src="{BEACON_SRC}"', tag)
        self.assertIn("defer", tag)
        self.assertIn("data-cf-beacon", tag)
        self.assertIn(TOKEN, tag)

    def test_beacon_on_app_page(self):
        self.assert_beacon("frontend/index.html")

    def test_beacon_on_about_page(self):
        self.assert_beacon("frontend/about.html")

    def test_csp_allows_beacon_script_and_connect(self):
        fn = read("functions/[[path]].js")
        script_src = re.search(r'"script-src ([^"]*)"', fn)
        self.assertIsNotNone(script_src, "script-src directive missing")
        self.assertIn("https://static.cloudflareinsights.com", script_src.group(1))
        connect_src = re.search(r'"connect-src ([^"]*)"', fn)
        self.assertIsNotNone(connect_src, "connect-src directive missing")
        self.assertTrue(
            "https://cloudflareinsights.com" in connect_src.group(1)
            or "https:" in connect_src.group(1).split(),
            "connect-src must allow https://cloudflareinsights.com",
        )

    def test_shell_version_bumped_to_v49(self):
        for rel in ("frontend/index.html", "frontend/about.html"):
            html = read(rel)
            self.assertIn("?v=49", html, rel)
            self.assertNotIn("?v=48", html, rel)
        sw = read("frontend/sw.js")
        self.assertIn("wordds-shell-v49", sw)
        self.assertNotIn("v48", sw)


if __name__ == "__main__":
    unittest.main()
