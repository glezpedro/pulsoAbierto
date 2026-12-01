"""Import of a Strava data export (the .zip from strava.com › Ajustes › Mi cuenta › Descargar).

Only `activities.csv` and the files in `activities/` are read — the export also contains contacts,
messages, logins…, which are never opened. Each activity becomes a workout (source «strava») with its
GPS route and heart rate (from the GPX / FIT file), effort and HR zones computed like the strap's, and
the summary from the CSV (distance, time, elevation, calories). Idempotent by Strava activity id.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import math
import re
import struct
import zipfile
import xml.etree.ElementTree as ET

from . import db
from .core import day_key, hr_max, now, physio

SPORTS = {
    "carrera": "Carrera", "carrera virtual": "Carrera", "carrera por montaña": "Carrera", "run": "Carrera", "virtual run": "Carrera", "trail run": "Carrera",
    "bicicleta": "Ciclismo", "bicicleta virtual": "Ciclismo", "bicicleta de montaña": "Ciclismo", "ride": "Ciclismo", "virtual ride": "Ciclismo",
    "bicicleta eléctrica": "Ciclismo", "natación": "Natación", "swim": "Natación", "caminata": "Caminata", "walk": "Caminata",
    "senderismo": "Caminata", "hike": "Caminata", "entrenamiento con pesas": "Fuerza", "weight training": "Fuerza",
    "entrenamiento": "Entrenamiento", "workout": "Entrenamiento", "hiit": "HIIT", "crossfit": "HIIT", "remo": "Remo", "rowing": "Remo",
    "yoga": "Yoga", "elíptica": "Elíptica", "elliptical": "Elíptica", "golf": "Golf",
}
MONTHS = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sept": 9, "sep": 9, "oct": 10, "nov": 11, "dic": 12,
          "jan": 1, "apr": 4, "aug": 8, "dec": 12}
FIT_EPOCH = 631065600   # 1989-12-31 00:00 UTC


# ------------------------------------------------------------------ CSV

def _num(s: str | None) -> float | None:
    if s is None:
        return None
    s = s.strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(s: str) -> int | None:
    """«27 oct 2026, 16:26:20» or «Oct 27, 2026, 4:26:20 PM» (UTC in Strava exports) → unix."""
    s = s.strip().lower().replace(".", "")
    m = re.match(r"(\d{1,2}) (?:de )?(\w+)(?: de)? (\d{4}),? (\d{1,2}):(\d{2}):(\d{2})", s)
    if m:
        d, mon, y, hh, mm, ss = m.groups()
        mo = MONTHS.get(mon, MONTHS.get(mon[:3]))
        if mo:
            return int(dt.datetime(int(y), mo, int(d), int(hh), int(mm), int(ss), tzinfo=dt.timezone.utc).timestamp())
    m = re.match(r"(\w+) (\d{1,2}), (\d{4}),? (\d{1,2}):(\d{2}):(\d{2}) ?(am|pm)?", s)
    if m:
        mon, d, y, hh, mm, ss, ap = m.groups()
        mo = MONTHS.get(mon[:3])
        if mo:
            h = int(hh) % 12 + (12 if ap == "pm" else 0) if ap else int(hh)
            return int(dt.datetime(int(y), mo, int(d), h, int(mm), int(ss), tzinfo=dt.timezone.utc).timestamp())
    return None


def read_activities_csv(text: str) -> list[dict]:
    """Rows of activities.csv by column position (the header repeats names: the first «Distancia» is in km
    with a comma, the second in metres)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        return []
    h = [x.strip().lower() for x in rows[0]]

    def idx(*names, last=False):
        found = [i for i, x in enumerate(h) if x in names]
        return (found[-1] if last else found[0]) if found else None
    c = {
        "id": idx("id de actividad", "activity id"), "date": idx("fecha de la actividad", "activity date"),
        "name": idx("nombre de la actividad", "activity name"), "type": idx("tipo de actividad", "activity type"),
        "elapsed": idx("tiempo transcurrido", "elapsed time", last=True), "moving": idx("tiempo en movimiento", "moving time"),
        "dist_m": idx("distancia", "distance", last=True), "max_hr": idx("frecuencia cardiaca máxima", "max heart rate", last=True),
        "avg_hr": idx("frecuencia cardiaca promedio", "average heart rate"), "kcal": idx("calorías", "calories"),
        "elev": idx("desnivel positivo", "elevation gain"), "file": idx("nombre del archivo", "filename"),
        "effort": idx("esfuerzo relativo", "relative effort"),
    }
    out = []
    for r in rows[1:]:
        def v(k):
            i = c[k]
            return r[i].strip() if i is not None and i < len(r) else ""
        if not v("id"):
            continue
        out.append({"id": int(re.sub(r"\D", "", v("id")) or 0), "start": parse_date(v("date")), "name": v("name") or "Actividad",
                    "type": v("type"), "elapsed": _num(v("elapsed")), "moving": _num(v("moving")), "dist_m": _num(v("dist_m")),
                    "max_hr": _num(v("max_hr")), "avg_hr": _num(v("avg_hr")), "kcal": _num(v("kcal")), "elev": _num(v("elev")),
                    "file": v("file"), "effort": _num(v("effort"))})
    return out


# ------------------------------------------------------------------ GPX / FIT

def parse_gpx(data: bytes) -> list[list]:
    """[[t, lat, lon, ele, hr], …] from a GPX track (heart rate from Garmin TrackPointExtension)."""
    pts = []
    root = ET.fromstring(data)
    for el in root.iter():
        if not el.tag.endswith("trkpt"):
            continue
        lat, lon = float(el.get("lat")), float(el.get("lon"))
        t = ele = hr = None
        for ch in el.iter():
            tag = ch.tag.rsplit("}", 1)[-1]
            if tag == "time" and ch.text:
                t = int(dt.datetime.fromisoformat(ch.text.strip().replace("Z", "+00:00")).timestamp())
            elif tag == "ele" and ch.text:
                ele = float(ch.text)
            elif tag == "hr" and ch.text:
                hr = float(ch.text)
        if t is not None:
            pts.append([t, lat, lon, ele, hr])
    return pts


def parse_fit(data: bytes) -> list[list]:
    """Minimal FIT decoder for «record» messages (global 20): timestamp, position, altitude, heart rate.
    Handles normal and compressed-timestamp headers, both byte orders and developer fields."""
    if len(data) < 12 or data[8:12] != b".FIT":
        raise ValueError("no es un archivo FIT")
    hsize = data[0]
    end = hsize + struct.unpack_from("<I", data, 4)[0]
    pos = hsize
    defs: dict[int, dict] = {}
    last_ts = None
    pts = []
    while pos < min(end, len(data)):
        rh = data[pos]
        pos += 1
        if rh & 0x80:                                   # compressed timestamp header
            local = (rh >> 5) & 0x03
            offset = rh & 0x1F
            d = defs.get(local)
            if d is None:
                raise ValueError("FIT: mensaje sin definición")
            if last_ts is not None:
                ts = (last_ts & ~0x1F) + offset
                if offset < (last_ts & 0x1F):
                    ts += 0x20
                last_ts = ts
            rec, pos = _fit_fields(data, pos, d)
            if d["global"] == 20:
                rec.setdefault(253, last_ts)
                _fit_point(rec, pts)
            continue
        local = rh & 0x0F
        if rh & 0x40:                                   # definition message
            arch = data[pos + 1]
            endian = ">" if arch == 1 else "<"
            gnum = struct.unpack_from(endian + "H", data, pos + 2)[0]
            nf = data[pos + 4]
            pos += 5
            fields = []
            for _ in range(nf):
                fields.append((data[pos], data[pos + 1], data[pos + 2]))
                pos += 3
            dev = 0
            if rh & 0x20:
                ndev = data[pos]
                pos += 1
                dev = sum(data[pos + 3 * i + 1] for i in range(ndev))
                pos += 3 * ndev
            defs[local] = {"global": gnum, "endian": endian, "fields": fields, "dev": dev}
        else:
            d = defs.get(local)
            if d is None:
                raise ValueError("FIT: mensaje sin definición")
            rec, pos = _fit_fields(data, pos, d)
            if 253 in rec and rec[253] is not None:
                last_ts = rec[253]
            if d["global"] == 20:
                _fit_point(rec, pts)
    return pts


_FIT_FMT = {1: ("b", 0x7F), 2: ("B", 0xFF), 0x83: ("h", 0x7FFF), 0x84: ("H", 0xFFFF), 0x85: ("i", 0x7FFFFFFF),
            0x86: ("I", 0xFFFFFFFF), 0x8C: ("I", 0xFFFFFFFF), 0x8B: ("H", 0xFFFF), 0x0A: ("B", 0x00), 0x0D: ("B", 0xFF)}


def _fit_fields(data: bytes, pos: int, d: dict):
    rec = {}
    for num, size, base in d["fields"]:
        fmt = _FIT_FMT.get(base)
        if fmt and struct.calcsize(fmt[0]) == size:
            v = struct.unpack_from(d["endian"] + fmt[0], data, pos)[0]
            rec[num] = None if v == fmt[1] and base != 0x0A else v
        pos += size
    pos += d["dev"]
    return rec, pos


def _fit_point(rec: dict, pts: list) -> None:
    ts = rec.get(253)
    if ts is None:
        return
    lat, lon = rec.get(0), rec.get(1)
    deg = 180 / 2 ** 31
    alt = rec.get(78) if rec.get(78) is not None else rec.get(2)
    pts.append([ts + FIT_EPOCH, lat * deg if lat is not None else None, lon * deg if lon is not None else None,
                alt / 5 - 500 if alt is not None else None, float(rec[3]) if rec.get(3) else None])


def read_track(name: str, raw: bytes) -> list[list]:
    if name.endswith(".gz"):
        raw = gzip.decompress(raw)
        name = name[:-3]
    if name.endswith(".fit"):
        return parse_fit(raw)
    if name.endswith(".gpx"):
        return parse_gpx(raw)
    return []        # .tcx and others: summary only


# ------------------------------------------------------------------ effort from heart rate

def effort(points: list[list], rhr: float) -> dict | None:
    """Strain (0–21), zones and averages from a heart-rate stream, with the same faded Banister TRIMP
    as the strap analysis."""
    hrs = [(p[0], p[4]) for p in points if p[4]]
    if len(hrs) < 30:
        return None
    ph = physio()
    mx = hr_max()
    female = ph.get("sex") == "female"
    load = 0.0
    zones = [0.0] * 6
    for (t0, h0), (t1, _) in zip(hrs, hrs[1:]):
        dtm = max(0, min(10, t1 - t0))
        hrr = max(0.0, min(1.2, (h0 - rhr) / max(20, mx - rhr)))
        if hrr > 0.1:
            w = 0.86 * math.exp(1.67 * hrr) if female else 0.64 * math.exp(1.92 * hrr)
            load += hrr * w * min(1, (hrr - 0.1) / 0.2) ** 2 * dtm / 60
        p = h0 / mx
        zones[0 if p < 0.5 else 1 if p < 0.6 else 2 if p < 0.7 else 3 if p < 0.8 else 4 if p < 0.9 else 5] += dtm
    vals = [h for _, h in hrs]
    return {"strain": 21 * (1 - math.exp(-load / 90)), "avg": sum(vals) / len(vals), "max": max(vals), "zones": [round(z) for z in zones]}


# ------------------------------------------------------------------ import

def _rhr() -> float:
    r = db.one("SELECT metrics FROM days WHERE samples > 0 ORDER BY day_key DESC LIMIT 1")
    m = json.loads(r["metrics"]) if r else {}
    return m.get("rhr") or m.get("dayRestHR") or 60


def import_export(src) -> dict:
    """Imports a Strava export: the .zip (bytes or a seekable file, so a big export never has to fit in
    memory) or just activities.csv. Returns counts and a message."""
    files: dict[str, bytes] = {}
    if isinstance(src, (bytes, bytearray)):
        src = io.BytesIO(src)
    head = src.read(4)
    src.seek(0)
    if head[:2] == b"PK":
        try:
            z = zipfile.ZipFile(src)
        except zipfile.BadZipFile:
            raise ValueError("El .zip está dañado o incompleto: vuelve a descargarlo de Strava.")
        names = z.namelist()
        csv_name = next((n for n in names if n.rsplit("/", 1)[-1] == "activities.csv"), None)
        if not csv_name:
            raise ValueError("El .zip no contiene activities.csv: ¿es la exportación de Strava?")
        prefix = csv_name[: -len("activities.csv")]
        text = z.read(csv_name).decode("utf-8-sig", errors="replace")
        for n in names:            # only activity files, never the rest of the export
            if n.startswith(prefix + "activities/") and not n.endswith("/"):
                files[n[len(prefix):]] = z.read(n)
    else:
        text = src.read().decode("utf-8-sig", errors="replace")
    acts = read_activities_csv(text)
    if not acts:
        raise ValueError("No se encontraron actividades en activities.csv.")
    rhr = _rhr()
    added = updated = with_route = with_hr = 0
    days: set[str] = set()
    for a in acts:
        pts: list[list] = []
        raw = files.get(a["file"]) if a["file"] else None
        if raw:
            try:
                pts = read_track(a["file"], raw)
            except Exception:
                pts = []
        start = pts[0][0] if pts else a["start"]
        if not start:
            continue
        elapsed = a["elapsed"] or (pts[-1][0] - pts[0][0] if len(pts) > 1 else 0) or 1800
        end = int(start + elapsed)
        route = [[p[0], round(p[1], 6), round(p[2], 6), round(p[3], 1) if p[3] is not None else None, p[4]] for p in pts if p[1] is not None and p[2] is not None]
        if len(route) > 25000:
            step = math.ceil(len(route) / 25000)
            route = route[::step]
        eff = effort(pts, rhr) if pts else None
        sport = SPORTS.get(a["type"].strip().lower(), a["type"] or "Entrenamiento")
        uid = f"strava-{a['id']}"
        avg = eff["avg"] if eff else a["avg_hr"]
        mxh = eff["max"] if eff else a["max_hr"]
        dist = (a["dist_m"] / 1000) if a["dist_m"] else None
        notes = f"Strava · desnivel +{a['elev']:.0f} m" if a["elev"] else "Strava"
        existing = db.one("SELECT uid, route FROM workouts WHERE uid=? OR strava_id=?", (uid, a["id"]))
        if existing:
            if route and not existing["route"]:
                db.ex("UPDATE workouts SET route=? WHERE uid=?", (json.dumps(route), existing["uid"]))
                updated += 1
            continue
        # a session the strap detected at the same time is replaced by this one (keeping its strain if ours has none)
        strap_strain = None
        for o in db.q("SELECT * FROM workouts WHERE source='strap' AND start < ? AND end > ?", (end + 900, start - 900)):
            strap_strain = strap_strain or o["strain"]
            db.ex("DELETE FROM workouts WHERE uid=?", (o["uid"],))
        strain = eff["strain"] if eff else strap_strain
        db.ex("""INSERT INTO workouts(uid, source, start, end, sport, name, strain, avg_hr, max_hr, kcal, distance_km, notes, zones, route, strava_id, created_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (uid, "strava", int(start), end, sport, a["name"], strain, avg, mxh, a["kcal"], dist, notes,
               json.dumps(eff["zones"]) if eff else "[]", json.dumps(route) if route else None, a["id"], now()))
        added += 1
        days.add(day_key(start))
        with_route += bool(route)
        with_hr += bool(eff)
    msg = (f"Strava: {added} actividades nuevas de {len(acts)}" + (f" ({with_route} con ruta, {with_hr} con frecuencia cardiaca)" if added else "")
           + (f" · {updated} rutas añadidas a actividades que ya estaban" if updated else "") + ".")
    return {"added": added, "updated": updated, "total": len(acts), "withRoute": with_route, "withHR": with_hr, "days": sorted(days), "message": msg}
