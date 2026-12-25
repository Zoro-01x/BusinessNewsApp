import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.cloud_ingest import _phase_log_line


class IngestionPhaseLogTests(unittest.TestCase):
    def test_phase_log_is_one_structured_line_with_all_boundaries(self):
        expected = {
            "process_start": 0,
            "imports_done": 12,
            "db_connected": 34,
            "schema_init_done": 56,
            "sources_selected": 78,
            "ingestion_pass_start": 80,
            "ingestion_pass_end": 210,
            "upgrade_phase_start": 180,
            "upgrade_phase_end": 205,
            "process_exit": 215,
        }
        line = _phase_log_line(expected)
        self.assertTrue(line.startswith("INGESTION_PHASE_TIMING "))
        self.assertEqual(line.count("\n"), 0)
        payload = json.loads(line.removeprefix("INGESTION_PHASE_TIMING "))
        self.assertEqual(payload, {"phase_ms": expected})
        self.assertEqual(set(payload["phase_ms"]), set(expected))

    def test_unreached_phase_is_explicitly_null(self):
        line = _phase_log_line({"process_start": 0, "db_connected": None})
        payload = json.loads(line.removeprefix("INGESTION_PHASE_TIMING "))
        self.assertIsNone(payload["phase_ms"]["db_connected"])


if __name__ == "__main__":
    unittest.main()
