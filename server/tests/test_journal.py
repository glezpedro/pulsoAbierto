"""Habit journal: catalogue, custom habits, counted habits and their effect on next-day recovery."""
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

from app import db  # noqa: E402
from app.core import add_days, day_bounds  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}


class Journal(unittest.TestCase):
    def setUp(self):
        db.ex("DELETE FROM journal")
        self.c = TestClient(app)

    def test_catalogue_and_custom(self):
        r = self.c.get("/api/journal/habits", headers=H).json()
        keys = {h["key"]: h for h in r["habits"]}
        self.assertEqual(keys["alcohol"]["kind"], "num")
        self.assertEqual(keys["alcohol"]["unit"], "copas")
        self.assertTrue(keys["creatine"]["active"])
        r = self.c.put("/api/journal/habits", json={"active": ["alcohol", "creatine", "nope"], "custom": [{"label": "Fútbol"}, {"label": "Ashwagandha", "kind": "num", "unit": "mg"}]}, headers=H).json()
        act = [h["key"] for h in r["habits"] if h["active"]]
        self.assertIn("alcohol", act)
        self.assertNotIn("nope", act)
        custom = [h for h in r["habits"] if h["custom"]]
        self.assertEqual([h["label"] for h in custom], ["Fútbol", "Ashwagandha"])
        self.assertEqual(custom[0]["key"], "c_futbol")
        self.assertEqual(custom[1]["kind"], "num")
        self.assertNotIn("c_futbol", act)      # added but not activated in this call

    def test_impact_with_counts(self):
        base = "2026-03-01"
        for i in range(8):
            k = add_days(base, i * 2)
            drinks = 3 if i % 2 else 0
            self.c.put(f"/api/journal/{k}", json={"answers": {"alcohol": drinks}, "notes": ""}, headers=H)
            nk = add_days(k, 1)
            s0, _ = day_bounds(nk)
            m = {"dayKey": nk, "recovery": 45 if drinks else 75}
            db.ex("INSERT OR REPLACE INTO days(day_key, day_start, metrics, updated_at, dirty, samples) VALUES(?,?,?,0,0,5000)", (nk, s0, json.dumps(m)))
        imp = {x["key"]: x for x in self.c.get("/api/journal/impact", headers=H).json()}
        self.assertAlmostEqual(imp["alcohol"]["delta"], -30)
        self.assertEqual(imp["alcohol"]["n"], 4)
        self.assertEqual(imp["alcohol"]["label"], "Copas")
        # habits not recorded on a day don't count as «no»
        self.assertNotIn("creatine", imp)



class NewHabits(unittest.TestCase):
    def test_beer_is_switched_on_once_next_to_drinks(self):
        from app import db, reports
        from app.core import settings
        s = settings()
        s["journalHabits"] = {"active": ["screens", "alcohol", "caffeine"], "custom": []}
        db.kv_set("settings", s)
        db.ex("DELETE FROM kv WHERE key='journal_added:beer'")
        self.assertEqual(reports.journal_config()["active"], ["screens", "alcohol", "beer", "caffeine"])
        labels = {h["key"]: h["label"] for h in reports.journal_catalog()}
        self.assertEqual(labels["beer"], "Cañas / cervezas")
        self.assertEqual(labels["late_caffeine"], "Cafeína después de las 17:00")
        # turned off by the user afterwards: it stays off
        s = settings()
        s["journalHabits"] = {"active": ["screens", "alcohol", "caffeine"], "custom": []}
        db.kv_set("settings", s)
        self.assertNotIn("beer", reports.journal_config()["active"])


if __name__ == "__main__":
    unittest.main()
