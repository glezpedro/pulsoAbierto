"""The morning summary waits for the whole night, and corrects itself once if it went out with part of it."""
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

from app import db, hooks, telegram  # noqa: E402
from app.core import day_bounds, today_key  # noqa: E402


def rep(sleep_end, data_end, slept):
    tk = today_key()
    s, _ = day_bounds(tk)
    return {"metrics": {"dayKey": tk, "sleptMin": slept}, "sleep": {"start": s - 3600, "end": sleep_end},
            "hrTimeline": [{"ts": t, "avg": 60} for t in range(s - 3600, data_end + 1, 300)]}


class Morning(unittest.TestCase):
    def setUp(self):
        self.sent = []

        async def send(txt):
            self.sent.append(txt)
            return True
        self._send, self._text = telegram.send, telegram.today_text
        telegram.send = send
        telegram.today_text = lambda key=None: "resumen"
        tk = today_key()
        db.ex("DELETE FROM notified WHERE key LIKE ?", (f"morning%{tk}",))
        db.kv_set("morning_sent", {})
        self.s, _ = day_bounds(tk)

    def tearDown(self):
        telegram.send, telegram.today_text = self._send, self._text

    def run_(self, r):
        asyncio.run(hooks.after_analysis([r]))

    def test_waits_for_the_end_of_the_night(self):
        cut = self.s + 5 * 3600 + 49 * 60                 # download cut at 05:49: the data ends asleep
        self.run_(rep(cut, cut, 280))
        self.assertEqual(self.sent, [])
        wake = self.s + 8 * 3600 + 12 * 60
        self.run_(rep(wake, wake + 3 * 3600, 410))        # the rest arrives: woke 08:12, data until 11:12
        self.assertEqual(self.sent, ["resumen"])
        self.run_(rep(wake, wake + 4 * 3600, 410))        # later syncs: nothing new
        self.assertEqual(len(self.sent), 1)

    def test_correction_when_the_first_summary_was_short(self):
        wake1 = self.s + 5 * 3600 + 49 * 60
        self.run_(rep(wake1, wake1 + 30 * 60, 280))       # looked complete (30 min after), but it was not
        wake2 = self.s + 8 * 3600 + 12 * 60
        self.run_(rep(wake2, wake2 + 3600, 410))
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Corrección", self.sent[1])
        self.run_(rep(wake2, wake2 + 7200, 412))
        self.assertEqual(len(self.sent), 2)


if __name__ == "__main__":
    unittest.main()
