"""The strap never creates sessions by itself: only recorded, marked or imported ones exist; the ones it
auto-detected before are removed at startup."""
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
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}
T = 1795691160


class NoAutoWorkouts(unittest.TestCase):
    def test_detected_sessions_removed_at_startup(self):
        db.ex("INSERT INTO workouts(uid, source, start, end, sport, name) VALUES('strap-1', 'strap', ?, ?, 'Actividad', 'Actividad detectada')", (T, T + 2700))
        db.ex("INSERT INTO workouts(uid, source, start, end, sport, name) VALUES('manual-1', 'manual', ?, ?, 'Fuerza', 'Pierna')", (T, T + 2700))
        with TestClient(app):                      # runs the startup
            pass
        uids = {r["uid"] for r in db.q("SELECT uid FROM workouts")}
        self.assertNotIn("strap-1", uids)
        self.assertIn("manual-1", uids)

    def test_no_detection_code_left(self):
        self.assertFalse(hasattr(analysis, "upsert_activities"))

    def test_mark_a_session(self):
        c = TestClient(app)
        w = c.post("/api/workouts", json={"uid": f"manual-{T}", "source": "manual", "start": T + 9000, "end": T + 11700,
                                           "sport": "Fuerza", "name": "Fuerza"}, headers=H).json()
        self.assertEqual(w["source"], "manual")
        self.assertEqual(w["end"] - w["start"], 2700)


if __name__ == "__main__":
    unittest.main()
