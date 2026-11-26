"""Comparar: two periods side by side and what goes with better or worse nights."""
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

from app import compare, db  # noqa: E402
from app.core import add_days, day_bounds  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}
T = "2025-06-30"


def seed():
    db.ex("DELETE FROM days")
    db.ex("DELETE FROM workouts")
    for i in range(60):
        k = add_days(T, -i)
        s, _ = day_bounds(k)
        hard = i % 4 == 1                       # hard day → the next morning is worse
        after_hard = i % 4 == 0
        recent = i < 7
        m = {"dayKey": k, "dayStart": s, "recovery": 60 + (i % 3) - (15 if after_hard else 0) + (10 if recent else 0),
             "hrv": 90 + (i % 5) - (20 if after_hard else 0), "rhr": 46 + (i % 2), "sleptMin": 450 + (i % 7) * 3,
             "strain": 16 if hard else 8, "bedtime": s - 3600 + (i % 3) * 600, "wakeTime": s + 7 * 3600}
        db.ex("INSERT INTO days(day_key, day_start, metrics, updated_at, samples) VALUES(?,?,?,0,1000)", (k, s, json.dumps(m)))
        if hard:
            db.ex("INSERT INTO workouts(uid, source, start, end, sport, name, distance_km) VALUES(?,?,?,?,?,?,?)",
                  (f"w{i}", "manual", s + 18 * 3600, s + 19 * 3600, "Carrera", "Carrera", 8.0))


class Compare(unittest.TestCase):
    def setUp(self):
        seed()

    def test_periods(self):
        p = compare.presets(T)
        r = compare.compare(tuple(p["7v28"]["a"]), tuple(p["7v28"]["b"]))
        rows = {x["key"]: x for x in r["rows"]}
        self.assertEqual(r["a"]["withData"], 7)
        self.assertGreater(rows["recovery"]["delta"], 5)
        self.assertEqual(rows["recovery"]["verdict"], "mejor")
        self.assertIn("Recuperación", r["better"])
        self.assertEqual(rows["bedtime"]["kind"], "clock")
        self.assertLess(rows["bedtime"]["a"], 0)                  # before midnight → negative minutes
        self.assertEqual(r["b"]["training"]["km"], 56.0)          # 7 runs of 8 km in the 28 days before

    def test_clock_crosses_midnight(self):
        s, _ = day_bounds(T)
        self.assertEqual(compare.clock_min(s - 1800), -30)
        self.assertEqual(compare.clock_min(s + 1800), 30)

    def test_influences_find_hard_training(self):
        inf = compare.influences(60, T)
        hard = next(f for f in inf["factors"] if f["key"] == "hard")
        self.assertFalse(hard["pending"])
        rec = next(o for o in hard["outcomes"] if o["key"] == "recovery")
        self.assertLess(rec["delta"], -10)
        self.assertFalse(rec["good"])
        self.assertLess(rec["effect"], -0.8)

    def test_api(self):
        c = TestClient(app)
        r = c.get("/api/compare?preset=week", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIn("week", r.json()["presets"])
        r = c.get(f"/api/compare?a={add_days(T, -6)}:{T}&b={add_days(T, -13)}:{add_days(T, -7)}", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["label"])
        self.assertEqual(c.get("/api/compare?a=2025-01-10:2025-01-01&b=2025-01-01:2025-01-02", headers=H).status_code, 400)
        self.assertEqual(c.get("/api/compare?a=nada&b=2025-01-01:2025-01-02", headers=H).status_code, 400)
        self.assertEqual(c.get("/api/influences?days=60", headers=H).status_code, 200)


if __name__ == "__main__":
    unittest.main()
