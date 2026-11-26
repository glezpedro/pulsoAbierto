"""Full backup zip: database (without secrets), samples and raw chunks, plus restore instructions."""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PULSO_DATA", tempfile.mkdtemp(prefix="pulso-test-"))
os.environ.setdefault("PULSO_ALLOWED_LOGINS", "yo@example.com")
os.environ.setdefault("PULSO_NO_BACKGROUND", "1")
sys.path.insert(0, str(ROOT / "server"))

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.config import DB_PATH, RAW_DIR, SAMPLES_DIR  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}


class Backup(unittest.TestCase):
    def test_zip_has_everything_but_secrets(self):
        db.kv_set("secret:telegram_token", "123:SECRETO")
        db.kv_set("strava", {"client_id": "42", "client_secret": "shh", "access_token": "tok", "refresh_token": "ref"})
        db.ex("INSERT OR REPLACE INTO journal(day_key, answers) VALUES(?, ?)", ("2025-01-01", '{"alcohol": 1}'))
        (SAMPLES_DIR / "2025-01-01.bin").write_bytes(b"\x01" * 100)
        (RAW_DIR / "7.bin").write_bytes(b"\xaa" * 50)
        c = TestClient(app)
        r = c.get("/api/export/backup.zip", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = set(z.namelist())
        self.assertTrue({"LEEME.txt", "pulso.db", "samples/2025-01-01.bin", "raw/7.bin"} <= names)
        self.assertIn("restaurar", z.read("LEEME.txt").decode().lower())
        with tempfile.NamedTemporaryFile(suffix=".db") as f:
            f.write(z.read("pulso.db"))
            f.flush()
            con = sqlite3.connect(f.name)
            self.assertEqual(con.execute("SELECT count(*) FROM kv WHERE key LIKE 'secret:%'").fetchone()[0], 0)
            strava = json.loads(con.execute("SELECT value FROM kv WHERE key='strava'").fetchone()[0])
            self.assertEqual(strava, {"client_id": "42"})
            self.assertEqual(con.execute("SELECT answers FROM journal WHERE day_key='2025-01-01'").fetchone()[0], '{"alcohol": 1}')
        self.assertEqual(db.kv_get("secret:telegram_token"), "123:SECRETO")
        st = c.get("/api/export/backup-status", headers=H).json()
        self.assertIsNotNone(st["lastDownload"])
        self.assertGreater(st["lastBytes"], 0)
        leftovers = [p for p in DB_PATH.parent.iterdir() if p.suffix in (".zip",) or (p.suffix == ".db" and p.name != "pulso.db")]
        self.assertEqual(leftovers, [])                                 # temporary files cleaned up

    def test_without_raw(self):
        r = TestClient(app).get("/api/export/backup.zip?raw=0", headers=H)
        self.assertFalse(any(n.startswith("raw/") for n in zipfile.ZipFile(io.BytesIO(r.content)).namelist()))


if __name__ == "__main__":
    unittest.main()
