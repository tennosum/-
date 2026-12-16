import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest

spec = importlib.util.spec_from_file_location(
    "preflight", Path(__file__).resolve().parent / "scripts" / "preflight.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "session.jsonl"
        self.log.write_text("\n".join(json.dumps(x) for x in [
            {"type": "compacted"},
            {"type": "event_msg", "payload": {"type": "context_compacted"}},
            {"type": "event_msg", "payload": {"type": "error", "message": "SECRET"}}
        ]) + "\n")

    def test_event_selector(self):
        self.assertEqual(p.scan(self.log, "event_msg.context_compacted")["compactions"], 1)

    def test_record_selector(self):
        self.assertEqual(p.scan(self.log, "compacted")["compactions"], 1)

    def test_verified(self):
        cfg = {"seats": [{"id": "A", "log": str(self.log),
                          "compact_event": "compacted", "selector_verified": True}]}
        self.assertEqual(p.overview(cfg)["seats"][0]["compactions"], 1)

    def test_unverified(self):
        cfg = {"seats": [{"id": "A", "log": str(self.log),
                          "compact_event": "compacted", "selector_verified": False}]}
        self.assertIsNone(p.overview(cfg)["seats"][0]["compactions"])

    def test_partial(self):
        self.log.write_text("{}\n{")
        self.assertIsNone(p.scan(self.log, "compacted")["compactions"])

    def test_threshold(self):
        self.log.write_text(json.dumps({"observed_at_epoch": int(time.time()), "compactions": 12}))
        cfg = {"seats": [{"id": "B", "adapter": "snapshot", "snapshot": str(self.log)}]}
        self.assertIn("threshold_reached", p.overview(cfg)["seats"][0]["flags"])

    def test_stale(self):
        self.log.write_text(json.dumps({"observed_at_epoch": 1, "compactions": 12}))
        self.assertIsNone(p.metadata(self.log, "compactions", 120)[0])


if __name__ == "__main__":
    unittest.main()
