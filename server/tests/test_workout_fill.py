"""Imported workouts without heart rate get effort/zones/kcal from the strap when the day is analysed."""
import asyncio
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

from app import analysis, db  # noqa: E402
from app.core import day_bounds  # noqa: E402


class FillWorkoutHR(unittest.TestCase):
    def test_fills_only_missing(self):
        key = "2026-03-10"
        s0, _ = day_bounds(key)
        db.ex("DELETE FROM workouts")
        db.ex("INSERT INTO workouts(uid, source, start, end, sport, name, created_at) VALUES('strong-a','strong',?,?,'Fuerza','Pierna',0)", (s0 + 17 * 3600, s0 + 18 * 3600))
        db.ex("INSERT INTO workouts(uid, source, start, end, sport, name, strain, created_at) VALUES('strong-b','strong',?,?,'Fuerza','Torso',9.5,0)", (s0 + 10 * 3600, s0 + 11 * 3600))
        calls = []

        async def fake_engine(cmd, payload, **kw):
            calls.append((cmd, payload["from"], payload["to"]))
            return {"strain": 11.2, "avgHR": 128, "maxHR": 171, "zoneSeconds": [0, 600, 1200, 900, 600, 300], "kcal": 410, "coveredSeconds": 3500}
        orig = analysis.engine
        analysis.engine = fake_engine
        try:
            asyncio.run(analysis.fill_workout_hr(key, 50))
        finally:
            analysis.engine = orig
        a = db.one("SELECT * FROM workouts WHERE uid='strong-a'")
        b = db.one("SELECT * FROM workouts WHERE uid='strong-b'")
        self.assertAlmostEqual(a["strain"], 11.2)
        self.assertEqual(a["avg_hr"], 128)
        self.assertAlmostEqual(a["kcal"], 410)
        self.assertAlmostEqual(b["strain"], 9.5)           # already had data: untouched
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
