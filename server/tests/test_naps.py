"""«No era una siesta»: dismissing a detected nap, passing it to the analysis, and undoing it."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PULSO_DATA", tempfile.mkdtemp(prefix="pulso-test-"))
os.environ.setdefault("PULSO_ALLOWED_LOGINS", "yo@example.com")
os.environ.setdefault("PULSO_NO_BACKGROUND", "1")
sys.path.insert(0, str(ROOT / "server"))

from fastapi.testclient import TestClient  # noqa: E402

from app import analysis, db  # noqa: E402
from app.core import day_bounds, day_key  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}
S, _ = day_bounds("2025-03-10")
NAP = (S + 16 * 3600, S + 17 * 3600 + 12 * 60)            # 16:00–17:12


class Naps(unittest.TestCase):
    def setUp(self):
        db.kv_set("ignored_naps", [])
        self.analysed = []

        async def fake(key):
            self.analysed.append((key, analysis.ignored_naps(*(lambda s, e: (s - 8 * 3600, e))(*day_bounds(key)))))
            return {}
        self._orig = analysis.analyze_day
        analysis.analyze_day = fake

    def tearDown(self):
        analysis.analyze_day = self._orig

    def test_dismiss_and_restore(self):
        c = TestClient(app)
        r = c.post("/api/naps/dismiss", json={"start": NAP[0], "end": NAP[1]}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["day"], "2025-03-10")
        # the day is re-analysed right away with the nap passed as ignored
        self.assertEqual(self.analysed[-1], ("2025-03-10", [[NAP[0], NAP[1]]]))
        lst = c.get("/api/naps/dismissed", headers=H).json()
        self.assertEqual([(x["start"], x["day"]) for x in lst], [(NAP[0], "2025-03-10")])
        # the same nap again does not duplicate it
        c.post("/api/naps/dismiss", json={"start": NAP[0] + 60, "end": NAP[1]}, headers=H)
        self.assertEqual(len(c.get("/api/naps/dismissed", headers=H).json()), 1)
        # other days' analyses do not get it
        self.assertEqual(analysis.ignored_naps(S + 86400, S + 2 * 86400), [])
        # undo
        self.assertEqual(c.post("/api/naps/restore", json={"start": NAP[0] + 60}, headers=H).status_code, 200)
        self.assertEqual(c.get("/api/naps/dismissed", headers=H).json(), [])
        self.assertEqual(self.analysed[-1], ("2025-03-10", []))
        self.assertEqual(c.post("/api/naps/restore", json={"start": NAP[0]}, headers=H).status_code, 404)

    def test_rejects_bad_periods(self):
        c = TestClient(app)
        self.assertEqual(c.post("/api/naps/dismiss", json={"start": NAP[1], "end": NAP[0]}, headers=H).status_code, 400)
        self.assertEqual(c.post("/api/naps/dismiss", json={"start": NAP[0], "end": NAP[0] + 8 * 3600}, headers=H).status_code, 400)
        self.assertEqual(c.post("/api/naps/dismiss", json={}, headers=H).status_code, 400)
        self.assertEqual(day_key(NAP[0]), "2025-03-10")


if __name__ == "__main__":
    unittest.main()
