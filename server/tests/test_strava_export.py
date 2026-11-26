"""Strava data export (.zip): Spanish activities.csv + FIT/GPX files → workouts with route, HR and effort."""
import gzip
import io
import os
import struct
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

from app import strava_export as se  # noqa: E402
from app.main import app  # noqa: E402

H = {"Tailscale-User-Login": os.environ["PULSO_ALLOWED_LOGINS"].split(",")[0].strip()}
T0 = 1761582380          # 2025-10-27 16:26:20 UTC
FIT_EPOCH = 631065600


def fit_file(start: int, n: int, compressed_every: int = 0) -> bytes:
    """A small FIT activity: «record» messages (global 20) with timestamp, lat/lon, altitude and HR,
    some of them with compressed-timestamp headers."""
    body = bytearray()
    # definition, local 0, little endian, global 20: 253 timestamp u32, 0 lat s32, 1 lon s32, 2 altitude u16, 3 hr u8
    body += bytes([0x40, 0, 0]) + struct.pack("<H", 20) + bytes([5, 253, 4, 0x86, 0, 4, 0x85, 1, 4, 0x85, 2, 2, 0x84, 3, 1, 2])
    # definition, local 1, same but without timestamp (for compressed headers)
    body += bytes([0x41, 0, 0]) + struct.pack("<H", 20) + bytes([4, 0, 4, 0x85, 1, 4, 0x85, 2, 2, 0x84, 3, 1, 2])
    semi = 2 ** 31 / 180
    for i in range(n):
        ts = start - FIT_EPOCH + i
        lat, lon = int((43.36 + i * 1e-5) * semi), int((-5.85 + i * 1e-5) * semi)
        alt = int((200 + i * 0.1 + 500) * 5)
        hr = 120 + i % 50
        if compressed_every and i % compressed_every and i > 0:
            body += bytes([0x80 | (1 << 5) | (ts & 0x1F)]) + struct.pack("<iiHB", lat, lon, alt, hr)
        else:
            body += bytes([0x00]) + struct.pack("<IiiHB", ts, lat, lon, alt, hr)
    header = struct.pack("<BBHI4sH", 14, 0x20, 2132, len(body), b".FIT", 0)
    return header + bytes(body) + b"\0\0"


def gpx_file(start: int, n: int) -> bytes:
    import datetime as dt
    pts = "".join(
        f'<trkpt lat="{40.41 + i * 1e-5:.6f}" lon="{-3.70:.6f}"><ele>{650 + i}</ele>'
        f'<time>{dt.datetime.fromtimestamp(start + i, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}</time>'
        f'<extensions><gpxtpx:TrackPointExtension><gpxtpx:hr>{100 + i % 40}</gpxtpx:hr></gpxtpx:TrackPointExtension></extensions></trkpt>'
        for i in range(n))
    return (f'<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" '
            f'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1"><trk><trkseg>{pts}</trkseg></trk></gpx>').encode()


CSV = ("ID de actividad,Fecha de la actividad,Nombre de la actividad,Tipo de actividad,Descripción de la actividad,"
       "Tiempo transcurrido,Distancia,Frecuencia cardiaca máxima,Esfuerzo relativo,Viajes,Equipamiento de la actividad,"
       "Nombre del archivo,Peso del deportista,Peso de la bicicleta,Tiempo transcurrido,Tiempo en movimiento,Distancia,"
       "Velocidad máxima,Desnivel positivo,Frecuencia cardiaca máxima,Frecuencia cardiaca promedio,Calorías\n"
       f'111,"27 oct 2025, 16:26:20",Rodaje suave,Carrera,,600,"1,20",170,20,false,,activities/111.fit.gz,,,600.0,590.0,1203.0,4.1,28.0,170.0,150.0,320.0\n'
       f'222,"28 oct 2025, 08:00:00",Rodillo,Bicicleta virtual,,900,"8,00",,,false,,activities/222.gpx,,,900.0,900.0,8000.0,,0,,,210\n'
       f'333,"29 oct 2025, 19:00:00",Piscina,Natación,,1800,"1,50",,,false,,,,,1800.0,1700.0,1500.0,,,,,300\n')


def export_zip() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("activities.csv", CSV)
        z.writestr("activities/111.fit.gz", gzip.compress(fit_file(T0, 600, compressed_every=3)))
        z.writestr("activities/222.gpx", gpx_file(T0 + 86400 - 30380, 900))
        z.writestr("messages.csv", "private,should,never,be,read\n")
    return b.getvalue()


class StravaExport(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(se.parse_date("27 oct 2025, 16:26:20"), T0)
        self.assertEqual(se.parse_date("27 sept 2025, 16:26:20"), T0 - 30 * 86400)
        self.assertEqual(se.parse_date("Oct 27, 2025, 4:26:20 PM"), T0)
        self.assertIsNone(se.parse_date("ayer"))

    def test_fit_decoder(self):
        pts = se.parse_fit(fit_file(T0, 100, compressed_every=4))
        self.assertEqual(len(pts), 100)
        self.assertEqual([p[0] for p in pts], list(range(T0, T0 + 100)))      # compressed timestamps resolved
        self.assertAlmostEqual(pts[10][1], 43.3601, places=4)
        self.assertAlmostEqual(pts[10][2], -5.8499, places=4)
        self.assertAlmostEqual(pts[10][3], 201, places=0)
        self.assertEqual(pts[10][4], 130)

    def test_csv_columns_with_repeated_names(self):
        a = se.read_activities_csv(CSV)
        self.assertEqual(len(a), 3)
        self.assertEqual(a[0]["dist_m"], 1203.0)           # the second «Distancia» (metres), not «1,20» km
        self.assertEqual(a[0]["elapsed"], 600.0)
        self.assertEqual(a[0]["avg_hr"], 150.0)
        self.assertEqual(a[1]["type"], "Bicicleta virtual")

    def test_import_zip_and_idempotent(self):
        c = TestClient(app)
        r = c.post("/api/strava/import-export", files={"file": ("export_1.zip", export_zip(), "application/zip")}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual((j["added"], j["withRoute"], j["withHR"]), (3, 2, 2))
        ws = {w["uid"]: w for w in c.get("/api/workouts?days=36500&source=strava", headers=H).json()}
        run, ride, swim = ws["strava-111"], ws["strava-222"], ws["strava-333"]
        self.assertEqual(run["sport"], "Carrera")
        self.assertEqual(run["start"], T0)
        self.assertAlmostEqual(run["distance_km"], 1.203)
        self.assertTrue(run["hasRoute"])
        self.assertGreater(run["strain"], 0)
        self.assertEqual(ride["sport"], "Ciclismo")
        self.assertTrue(ride["hasRoute"])
        self.assertEqual(swim["sport"], "Natación")
        self.assertFalse(swim["hasRoute"])
        self.assertEqual(swim["end"] - swim["start"], 1800)
        g = c.get("/api/workouts/strava-111/gpx", headers=H)
        self.assertEqual(g.text.count("<trkpt"), 600)
        again = c.post("/api/strava/import-export", files={"file": ("export_1.zip", export_zip(), "application/zip")}, headers=H).json()
        self.assertEqual(again["added"], 0)

    def test_rejects_other_files(self):
        c = TestClient(app)
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("algo.txt", "x")
        r = c.post("/api/strava/import-export", files={"file": ("x.zip", b.getvalue(), "application/zip")}, headers=H)
        self.assertEqual(r.status_code, 400)
        self.assertIn("activities.csv", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
