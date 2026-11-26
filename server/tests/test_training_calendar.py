"""Training calendar and the fitness / fatigue / form model (CTL / ATL / TSB)."""
import json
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

from app import db, reports  # noqa: E402
from app.core import add_days, day_bounds, today_key  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}


class TrainingCalendar(unittest.TestCase):
    def setUp(self):
        db.ex("DELETE FROM workouts")
        db.ex("DELETE FROM days")

    def add(self, key, hour, minutes, strain=None, name="Pierna"):
        s0, _ = day_bounds(key)
        st = s0 + hour * 3600
        db.ex("INSERT INTO workouts(uid, source, start, end, sport, name, strain, created_at) VALUES(?,?,?,?,?,?,?,0)",
              (f"t-{st}", "strong", st, st + minutes * 60, "Fuerza", name, strain))

    def test_month(self):
        self.add("2026-03-02", 18, 60)
        self.add("2026-03-02", 20, 30, name="Core")
        self.add("2026-03-05", 18, 90)
        c = TestClient(app).get("/api/training/calendar?month=2026-03", headers=H).json()
        self.assertEqual(len(c["days"]), 31)
        d2 = next(d for d in c["days"] if d["day"] == "2026-03-02")
        self.assertEqual(len(d2["workouts"]), 2)
        self.assertTrue(d2["estimated"])
        self.assertAlmostEqual(d2["load"], 0.9 * 90, places=1)
        self.assertEqual(c["summary"]["sessions"], 3)
        self.assertEqual(c["summary"]["daysTrained"], 2)
        self.assertEqual(c["summary"]["minutes"], 180)

    def test_strap_day_uses_strain(self):
        k = add_days(today_key(), -1)
        self.add(k, 18, 60)
        s0, _ = day_bounds(k)
        db.ex("INSERT INTO days(day_key, day_start, metrics, updated_at, dirty, samples) VALUES(?,?,?,0,0,5000)", (k, s0, json.dumps({"dayKey": k, "strain": 14.0})))
        d = reports.daily_loads(k, k)[k]
        self.assertFalse(d["estimated"])
        self.assertAlmostEqual(d["load"], reports.load_from_strain(14.0))

    def test_fitness_model(self):
        # 6 weeks training every other day, then a 10-day break: fatigue drops faster than fitness → form rises
        t = today_key()
        for i in range(10, 52, 2):
            self.add(add_days(t, -i), 18, 60)
        f = TestClient(app).get("/api/training/fitness?days=60", headers=H).json()
        s = f["series"]
        self.assertEqual(len(s), 60)
        peak_atl = max(x["atl"] for x in s)
        last = s[-1]
        self.assertLess(last["atl"], peak_atl * 0.4)           # fatigue gone after the break
        self.assertGreater(last["ctl"], last["atl"])           # fitness lasts longer
        self.assertGreater(last["tsb"], 0)                     # fresh
        self.assertIsNotNone(f["state"])


if __name__ == "__main__":
    unittest.main()
