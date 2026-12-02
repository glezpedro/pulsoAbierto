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
        for k, *_ in reports.NEW_HABITS:
            db.kv_set(f"journal_added:{k}", 1)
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

class MealTimes(unittest.TestCase):
    def test_late_dinner_vs_early(self):
        import json
        from app import db, reports
        from app.core import add_days, day_bounds
        db.ex("DELETE FROM journal")
        db.ex("DELETE FROM days")
        base = "2025-05-01"
        for i in range(10):
            k = add_days(base, i)
            late = i % 2 == 0
            dinner = 23.5 if late else 20.5                  # 23:30 vs 20:30
            if i == 0:
                dinner = 24.5                                # 00:30 counts as later than 23:30
            db.ex("INSERT INTO journal(day_key, answers) VALUES(?, ?)", (k, json.dumps({"dinner_time": dinner, "lunch_time": 14.0})))
            nxt = add_days(k, 1)
            s, _ = day_bounds(nxt)
            db.ex("INSERT OR REPLACE INTO days(day_key, day_start, metrics, updated_at, samples) VALUES(?,?,?,0,1000)",
                  (nxt, s, json.dumps({"recovery": 45 if late else 75}), ))
        self.assertEqual(reports.clock_text(24.5), "00:30")
        h = next(x for x in reports.journal_catalog() if x["key"] == "dinner_time")
        self.assertEqual(h["kind"], "hora")
        label, flags = reports.habit_flags(h, [(r["day_key"], json.loads(r["answers"])) for r in db.q("SELECT * FROM journal")])
        self.assertIn("Cenar después de las", label)
        self.assertEqual(sum(flags.values()), 5)
        imp = {x["key"]: x for x in reports.journal_impact()}
        self.assertAlmostEqual(imp["dinner_time"]["delta"], -30, delta=0.1)
        self.assertNotIn("lunch_time", imp)                  # always at 14:00: nothing to compare

    def test_late_meal_replaced_once(self):
        from app import db, reports
        from app.core import settings
        s = settings()
        s["journalHabits"] = {"active": ["alcohol", "late_meal", "water"], "custom": []}
        db.kv_set("settings", s)
        for k, *_ in reports.NEW_HABITS:
            db.kv_set(f"journal_added:{k}", 1)
        for k in ("beer", "lunch_time", "dinner_time"):
            db.ex("DELETE FROM kv WHERE key=?", (f"journal_added:{k}",))
        self.assertEqual(reports.journal_config()["active"], ["alcohol", "beer", "lunch_time", "dinner_time", "water"])

    def test_study_day_goes_with_the_mind_habits(self):
        from app import db, reports
        from app.core import settings
        s = settings()
        s["journalHabits"] = {"active": ["alcohol", "work_stress", "sick"], "custom": []}
        db.kv_set("settings", s)
        for k, *_ in reports.NEW_HABITS:
            db.kv_set(f"journal_added:{k}", 1)
        db.ex("DELETE FROM kv WHERE key='journal_added:study_day'")
        self.assertEqual(reports.journal_config()["active"], ["alcohol", "work_stress", "study_day", "sick"])
        h = next(x for x in reports.journal_catalog() if x["key"] == "study_day")
        self.assertEqual((h["group"], h["label"]), ("Mente", "Día de estudio (más de 6 h)"))


if __name__ == "__main__":
    unittest.main()
