"""Deterministic-fix planning for the bounded Phase 3 Turso cleanup."""
import importlib.util
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().parent.parent / relative
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cleanup = _load("cleanup_phase3_gate", "scripts/cleanup_phase3_gate.py")

CLEAN_SUMMARY = (
    "The RBI warned banks that growing dependence on a handful of AI vendors "
    "could expose multiple lenders to simultaneous disruptions and operational "
    "failures across critical systems in the coming financial year ahead."
)


class PlanFixesTests(unittest.TestCase):
    def test_clean_story_needs_no_fixes(self):
        self.assertEqual(cleanup.plan_fixes(CLEAN_SUMMARY, "https://example.com/a.jpg"), [])

    def test_breadcrumb_leak_is_stripped(self):
        fixes = dict(cleanup.plan_fixes("Home / Markets / Business / " + CLEAN_SUMMARY, ""))
        self.assertIn("summary_strip", fixes)
        self.assertTrue(fixes["summary_strip"].startswith("The RBI warned banks"))

    def test_http_image_upgraded(self):
        fixes = dict(cleanup.plan_fixes(CLEAN_SUMMARY, "http://example.com/a.jpg"))
        self.assertEqual(fixes.get("image_https"), "https://example.com/a.jpg")

    def test_https_image_untouched(self):
        fixes = cleanup.plan_fixes(CLEAN_SUMMARY, "https://example.com/a.jpg")
        self.assertNotIn("image_https", dict(fixes))

    def test_empty_summary_never_planned(self):
        fixes = cleanup.plan_fixes("Home / Markets /", "http://example.com/a.jpg")
        self.assertNotIn("summary_strip", dict(fixes))
        self.assertIn("image_https", dict(fixes))


if __name__ == "__main__":
    unittest.main()
