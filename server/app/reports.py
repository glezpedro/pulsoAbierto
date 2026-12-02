"""Aggregations: training load series, weekly reports, records, insights, habit impact."""
import json
import math
import statistics as st

from . import db
from .core import add_days, day_key, keys_between, local, now, today_key, week_days, week_key

K_STRAIN = 90.0


def mean(x):
    x = [v for v in x if v is not None]
    return sum(x) / len(x) if x else None


def sd(x):
    x = [v for v in x if v is not None]
    return st.stdev(x) if len(x) > 1 else None


def pearson(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    xs, ys = zip(*pairs)
    mx, my = mean(xs), mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in pairs)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def slope(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    mx, my = mean([p[0] for p in pairs]), mean([p[1] for p in pairs])
    den = sum((x - mx) ** 2 for x, _ in pairs)
    return sum((x - mx) * (y - my) for x, y in pairs) / den if den else None


def load_from_strain(s):
    s = min(max(s or 0, 0), 20.99)
    return -K_STRAIN * math.log(1 - s / 21)


def metrics_map(a: str, b: str) -> dict[str, dict]:
    rows = db.q("SELECT day_key, metrics FROM days WHERE day_key BETWEEN ? AND ? AND samples > 0", (a, b))
    return {r["day_key"]: json.loads(r["metrics"]) for r in rows}


def metrics_list(a: str, b: str) -> list[dict]:
    m = metrics_map(a, b)
    return [m.get(k) or {"dayKey": k} for k in keys_between(a, b)]


def reports_map(a: str, b: str) -> dict[str, dict]:
    rows = db.q("SELECT day_key, report FROM days WHERE day_key BETWEEN ? AND ? AND report IS NOT NULL", (a, b))
    return {r["day_key"]: json.loads(r["report"]) for r in rows}

# ------------------------------------------------------------------ load

def load_series(days: int = 120) -> list[dict]:
    end = today_key()
    start = add_days(end, -(days + 42))
    ms = metrics_list(start, end)
    acute = chronic = None
    a7, a28 = 2 / 8, 2 / 29
    out = []
    loads = []
    with_data = 0
    for m in ms:
        if m.get("strain") is None and not with_data:
            continue                      # skip the empty period before the first synced day
        if m.get("strain") is not None:
            with_data += 1
        l = load_from_strain(m.get("strain"))
        loads.append(l)
        acute = l if acute is None else a7 * l + (1 - a7) * acute
        chronic = l if chronic is None else a28 * l + (1 - a28) * chronic
        last7 = loads[-7:]
        mono = None
        if len(last7) >= 5 and (s := sd(last7)) and s > 0:
            mono = mean(last7) / s
        out.append({"day": m["dayKey"], "strain": m.get("strain"), "load": l, "acute": acute, "chronic": chronic,
                    # ACWR needs a stable chronic base: ≥ 21 days with data
                    "acwr": acute / chronic if chronic and chronic > 5 and with_data >= 21 else None,
                    "monotony": mono, "weekly": sum(last7), "fosterStrain": (sum(last7) * mono) if mono else None,
                    "recovery": m.get("recovery"), "kcal": m.get("kcal")})
    return out[-days:]


def load_status(acwr):
    if acwr is None:
        return "Calibrando (necesita 3 semanas de datos)"
    if acwr > 1.5:
        return "Sobrecarga: riesgo elevado"
    if acwr > 1.3:
        return "Carga alta: vigila la recuperación"
    if acwr >= 0.8:
        return "Zona óptima"
    return "Desentrenamiento: puedes cargar más"

# ------------------------------------------------------------------ weekly

def _bed_minutes(ts):
    if not ts:
        return None
    d = local(ts)
    m = d.hour * 60 + d.minute
    return m - 1440 if m > 18 * 60 else m   # minutes relative to midnight (negative = before)


def weekly_report(wkey: str) -> dict:
    days = week_days(wkey)
    prev = week_days(week_key(add_days(days[0], -1)))
    mm = metrics_map(days[0], days[-1])
    pm = metrics_map(prev[0], prev[-1])
    reps = reports_map(days[0], days[-1])
    cur = [mm.get(k) for k in days]
    pre = [pm.get(k) for k in prev]

    def avg(lst, f):
        return mean([x.get(f) for x in lst if x])

    keys = [("recovery", True), ("strain", None), ("hrv", True), ("rhr", False), ("resp", None), ("sleptMin", True),
            ("sleepScore", True), ("sleepPerformance", True), ("deepMin", True), ("remMin", True), ("avgStress", False),
            ("kcal", None), ("steps", True), ("spo2", True)]
    kpis = {k: {"cur": avg(cur, k), "prev": avg(pre, k), "higherIsBetter": hb} for k, hb in keys}

    valid = [x for x in cur if x]
    recs = [x.get("recovery") for x in valid if x.get("recovery") is not None]
    bands = {"green": sum(1 for r in recs if r >= 67), "yellow": sum(1 for r in recs if 34 <= r < 67),
             "red": sum(1 for r in recs if r < 34)}
    need = sum((x.get("sleepNeedMin") or 0) for x in valid if x.get("sleptMin") is not None)
    slept = sum((x.get("sleptMin") or 0) for x in valid if x.get("sleptMin") is not None)
    beds = [_bed_minutes(x.get("bedtime")) for x in valid]
    wakes = [_bed_minutes(x.get("wakeTime")) for x in valid]
    zones = [0] * 6
    for r in reps.values():
        for i, v in enumerate((r.get("strain") or {}).get("zoneSeconds", [])[:6]):
            zones[i] += v
    from .core import day_bounds
    ws, _ = day_bounds(days[0])
    _, we = day_bounds(days[-1])
    workouts = [dict(r) for r in db.q("SELECT uid, source, start, end, sport, name, strain, avg_hr, kcal, distance_km, strong FROM workouts WHERE start >= ? AND start < ? ORDER BY start", (ws, we))]
    volume = 0.0
    sets = 0
    for w in workouts:
        if w.get("strong"):
            sw = json.loads(w["strong"])
            for s in sw.get("sets", []):
                if (s.get("setType") or "").upper() != "W":
                    volume += (s.get("weightKg") or 0) * (s.get("reps") or 0)
                    sets += 1
        w.pop("strong", None)
    load = {x["day"]: x for x in load_series(60)}
    end_load = load.get(days[-1]) or (list(load.values())[-1] if load else {})
    best = max(valid, key=lambda x: x.get("recovery") or -1, default=None)
    worst = min(valid, key=lambda x: x.get("recovery") if x.get("recovery") is not None else 999, default=None)
    journal = db.q("SELECT day_key, answers FROM journal WHERE day_key BETWEEN ? AND ?", (days[0], days[-1]))
    habits: dict[str, int] = {}
    for j in journal:
        for k, v in json.loads(j["answers"]).items():
            if v:
                habits[k] = habits.get(k, 0) + 1
    return {
        "week": wkey, "days": days, "daily": [x or {"dayKey": k} for x, k in zip(cur, days)],
        "kpis": kpis, "recoveryBands": bands,
        "sleep": {"needMin": need, "sleptMin": slept, "debtMin": max(0, need - slept),
                  "bedtimeSD": sd(beds), "wakeSD": sd(wakes), "avgBed": mean(beds), "avgWake": mean(wakes)},
        "training": {"workouts": workouts, "count": len(workouts), "strongVolumeKg": volume, "strongSets": sets,
                     "totalStrain": sum((x.get("strain") or 0) for x in valid),
                     "totalKcal": sum((x.get("kcal") or 0) for x in valid), "zones": zones,
                     "distanceKm": sum((w.get("distance_km") or 0) for w in workouts)},
        "load": {"acwr": end_load.get("acwr"), "acute": end_load.get("acute"), "chronic": end_load.get("chronic"),
                 "monotony": end_load.get("monotony"), "status": load_status(end_load.get("acwr"))},
        "best": best and {"day": best["dayKey"], "recovery": best.get("recovery")},
        "worst": worst and {"day": worst["dayKey"], "recovery": worst.get("recovery")},
        "habits": habits, "daysWithData": len(valid),
        "hrvSlope": slope(list(range(7)), [x.get("hrv") if x else None for x in cur]),
    }

# ------------------------------------------------------------------ records & insights

RECORD_DEFS = [
    ("hrv", "VFC más alta", max, "ms"), ("rhr", "FC en reposo más baja", min, "lpm"),
    ("recovery", "Mejor recuperación", max, "%"), ("strain", "Mayor esfuerzo", max, ""),
    ("sleepScore", "Mejor puntuación de sueño", max, ""), ("sleptMin", "Noche más larga", max, "min"),
    ("deepMin", "Más sueño profundo", max, "min"), ("kcal", "Más calorías", max, "kcal"),
    ("steps", "Más pasos", max, ""),
]


def records() -> list[dict]:
    rows = db.q("SELECT day_key, metrics FROM days WHERE samples > 0")
    ms = [json.loads(r["metrics"]) for r in rows]
    out = []
    for key, label, fn, unit in RECORD_DEFS:
        vals = [(m.get(key), m["dayKey"]) for m in ms if m.get(key) is not None]
        if vals:
            v, d = fn(vals, key=lambda t: t[0])
            out.append({"key": key, "label": label, "value": v, "day": d, "unit": unit})
    return out


def insights(days: int = 90) -> list[str]:
    ms = [m for m in metrics_list(add_days(today_key(), -days), today_key()) if m.get("recovery") is not None or m.get("strain") is not None]
    out = []
    pairs = [(m["sleptMin"] / 60, m["recovery"]) for m in ms if m.get("sleptMin") and m.get("recovery") is not None]
    if len(pairs) >= 10:
        s = slope([p[0] for p in pairs], [p[1] for p in pairs])
        if s and s > 1:
            out.append(f"Cada hora extra de sueño se asocia con +{s:.0f} puntos de recuperación.")
    late = [m["recovery"] for m in ms if m.get("bedtime") and m.get("recovery") is not None and 0.5 <= (local(m["bedtime"]).hour + local(m["bedtime"]).minute / 60) < 12]
    early = [m["recovery"] for m in ms if m.get("bedtime") and m.get("recovery") is not None and local(m["bedtime"]).hour >= 18]
    if len(late) >= 3 and len(early) >= 3 and mean(early) - mean(late) > 5:
        out.append(f"Acostarte antes de las 00:30 te da de media {mean(early) - mean(late):.0f} puntos más de recuperación.")
    hrvs = [m.get("hrv") for m in ms if m.get("hrv")]
    if len(hrvs) >= 14:
        last7, prevv, s = mean(hrvs[-7:]), mean(hrvs[:-7]), sd(hrvs) or 1
        if last7 - prevv > 0.5 * s:
            out.append("Tu VFC media de la última semana está por encima de tu normal: buena adaptación.")
        if prevv - last7 > 0.5 * s:
            out.append("Tu VFC lleva una semana por debajo de lo normal: revisa carga, sueño y estrés.")
    st_next = [(ms[i].get("strain"), ms[i + 1].get("recovery")) for i in range(len(ms) - 1)]
    r = pearson([a for a, _ in st_next], [b for _, b in st_next])
    if r is not None and len(st_next) >= 14 and r < -0.3:
        out.append(f"Los días de mucho esfuerzo bajan tu recuperación del día siguiente (r = {r:.2f}).")
    ls = load_series(30)
    if ls and ls[-1].get("acwr"):
        out.append(f"Carga: {load_status(ls[-1]['acwr']).lower()} (ACWR {ls[-1]['acwr']:.2f}).")
    stress = [m.get("avgStress") for m in ms[-7:] if m.get("avgStress") is not None]
    if stress and mean(stress) > 1.5:
        out.append("Tu estrés medio de la última semana es alto: prueba la respiración guiada a diario.")
    return out


# Catálogo del diario de hábitos: (clave, nombre corto, grupo, icono, tipo, unidad, «sienta bien» True/False/None).
# Tipo "si" = sí/no; "num" = cantidad (0 = no). Las claves antiguas se conservan para no perder lo ya anotado.
JOURNAL_GROUPS = ["Descanso", "Comida y bebida", "Entreno y cuerpo", "Mente", "Salud"]
JOURNAL_HABITS = [
    ("screens", "Pantallas en la cama", "Descanso", "watch", "si", "", False),
    ("reading", "Leer antes de dormir", "Descanso", "book", "si", "", True),
    ("nap", "Siesta", "Descanso", "sun", "si", "", None),
    ("party", "Salir / trasnochar", "Descanso", "sleep", "si", "", False),
    ("sunlight", "Luz solar por la mañana", "Descanso", "sun", "si", "", True),
    ("magnesium", "Suplemento para dormir", "Descanso", "drop", "si", "", True),
    ("alcohol", "Copas", "Comida y bebida", "drop", "num", "copas", False),
    ("beer", "Cañas / cervezas", "Comida y bebida", "drop", "num", "cañas", False),
    ("caffeine", "Cafés", "Comida y bebida", "flame", "num", "tazas", None),
    ("late_caffeine", "Cafeína después de las 17:00", "Comida y bebida", "flame", "si", "", False),
    ("lunch_time", "Hora de comida", "Comida y bebida", "clock", "hora", "", None),
    ("dinner_time", "Hora de cena", "Comida y bebida", "clock", "hora", "", None),
    ("late_meal", "Cena copiosa o tarde", "Comida y bebida", "flame", "si", "", False),
    ("junk", "Comida basura", "Comida y bebida", "flame", "si", "", False),
    ("water", "Agua", "Comida y bebida", "drop", "num", "litros", True),
    ("protein", "Proteína suficiente", "Comida y bebida", "dumbbell", "si", "", True),
    ("hard_training", "Entreno duro", "Entreno y cuerpo", "dumbbell", "si", "", None),
    ("rest_day", "Día de descanso", "Entreno y cuerpo", "leaf", "si", "", True),
    ("late_workout", "Entreno después de las 20:00", "Entreno y cuerpo", "bolt", "si", "", False),
    ("stretching", "Estiramientos / movilidad", "Entreno y cuerpo", "body", "si", "", True),
    ("creatine", "Creatina", "Entreno y cuerpo", "drop", "si", "", None),
    ("sauna", "Sauna o baño caliente", "Entreno y cuerpo", "temp", "si", "", True),
    ("cold", "Ducha fría / hielo", "Entreno y cuerpo", "temp", "si", "", None),
    ("work_stress", "Día estresante", "Mente", "mind", "si", "", False),
    ("study_day", "Día de estudio (más de 6 h)", "Mente", "book", "si", "", None),
    ("meditation", "Meditación / respiración", "Mente", "wind", "si", "", True),
    ("social", "Tiempo con gente", "Mente", "user", "si", "", True),
    ("sick", "Enfermo", "Salud", "heart", "si", "", False),
    ("travel", "Viaje", "Salud", "plane", "si", "", None),
    ("medication", "Medicación", "Salud", "drop", "si", "", None),
]
JOURNAL_DEFAULT_ACTIVE = ["alcohol", "beer", "caffeine", "lunch_time", "dinner_time", "screens", "party", "hard_training", "rest_day",
                          "creatine", "stretching", "work_stress", "study_day", "water", "sick"]


# Habits added after the user chose theirs: (new habit, shown after, habit it replaces). Applied once.
# Times («hora») are stored as decimal hours; after midnight counts on from 24 (00:30 → 24.5).
NEW_HABITS = [("beer", "alcohol", None), ("lunch_time", "late_meal", None), ("dinner_time", "lunch_time", "late_meal"),
              ("study_day", "work_stress", None)]


def journal_config() -> dict:
    """Active habits and the user's own ones (settings.journalHabits)."""
    from .core import settings
    cfg = settings().get("journalHabits") or {}
    custom = [c for c in (cfg.get("custom") or []) if c.get("key") and c.get("label")]
    keys = {h[0] for h in JOURNAL_HABITS} | {c["key"] for c in custom}
    active = [k for k in (cfg.get("active") or JOURNAL_DEFAULT_ACTIVE) if k in keys]
    # habits added after the user chose theirs: switched on once, next to their sibling (they can turn them off)
    for new, after, replaces in NEW_HABITS:
        flag = f"journal_added:{new}"
        if cfg.get("active") and new not in active and not db.kv_get(flag):
            active.insert(active.index(after) + 1 if after in active else len(active), new)
            if replaces in active:
                active.remove(replaces)
            s = settings()
            s["journalHabits"] = {**cfg, "active": active}
            db.kv_set("settings", s)
            db.kv_set(flag, 1)
    return {"active": active, "custom": custom}


def journal_catalog() -> list[dict]:
    cfg = journal_config()
    out = [{"key": k, "label": l, "group": g, "icon": i, "kind": t, "unit": u, "good": good, "custom": False}
           for k, l, g, i, t, u, good in JOURNAL_HABITS]
    out += [{"key": c["key"], "label": c["label"], "group": "Mis hábitos", "icon": c.get("icon") or "star", "kind": c.get("kind") or "si",
             "unit": c.get("unit") or "", "good": None, "custom": True} for c in cfg["custom"]]
    for h in out:
        h["active"] = h["key"] in cfg["active"]
    return out


def clock_text(h: float) -> str:
    m = round((h % 24) * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def time_split(values: list[float]) -> float | None:
    """Where «early» ends and «late» begins for a time habit: the median of the recorded times."""
    vals = sorted(v for v in values if isinstance(v, (int, float)) and v > 0)
    return st.median(vals) if len(vals) >= 6 else None


def habit_flags(h: dict, entries: list[tuple[str, dict]]) -> tuple[str, dict[str, bool]]:
    """Per day: did the habit happen (or, for a time, was it later than usual)? And the label to show."""
    key = h["key"]
    answered = [(day, ans[key]) for day, ans in entries if key in ans and ans[key] is not None]
    if h.get("kind") == "hora":
        cut = time_split([v for _, v in answered])
        if cut is None:
            return h["label"], {}
        what = {"lunch_time": "Comer", "dinner_time": "Cenar"}.get(key, h["label"])
        return f"{what} después de las {clock_text(cut)} (tu hora mediana)", {d: v > cut for d, v in answered if v and v > 0}
    return h["label"], {d: (v or 0) > 0 for d, v in answered}


def journal_impact() -> list[dict]:
    """Next-morning recovery on days with vs without each habit (≥ 3 days of each). Times compare later
    than usual against earlier than usual."""
    rec = {r["day_key"]: json.loads(r["metrics"]).get("recovery") for r in db.q("SELECT day_key, metrics FROM days WHERE samples > 0")}
    entries = [(e["day_key"], json.loads(e["answers"])) for e in db.q("SELECT day_key, answers FROM journal")]
    out = []
    for h in journal_catalog():
        key = h["key"]
        label, flags = habit_flags(h, entries)
        yes, no = [], []
        for day, flag in flags.items():
            r = rec.get(add_days(day, 1))
            if r is None:
                continue
            (yes if flag else no).append(r)
        if len(yes) >= 3 and len(no) >= 3:
            out.append({"key": key, "label": label, "delta": mean(yes) - mean(no), "n": len(yes), "nNo": len(no)})
    return sorted(out, key=lambda x: -abs(x["delta"]))


# ------------------------------------------------------------------ training calendar & fitness (ATL/CTL/TSB)

def _load_estimate(w: dict) -> float:
    """Load of a session without heart rate (e.g. an old Strong workout): ~0.9 per minute, the load of a
    moderate gym session with the strap (60 min ≈ strain 9–10). Cardio a bit higher."""
    minutes = max(0, (w["end"] - w["start"]) / 60)
    per_min = 1.2 if (w.get("sport") or "") in ("Carrera", "Ciclismo", "HIIT", "Correr", "Run", "Ride") else 0.9
    return min(300.0, minutes * per_min)


def daily_loads(frm: str, to: str) -> dict[str, dict]:
    """Per day: training load and where it comes from. Days with strap data use the day's strain
    (it already contains its workouts); other days add up the estimated load of their sessions."""
    ms = metrics_map(frm, to)
    s0, _ = day_bounds_key(frm)
    _, e1 = day_bounds_key(to)
    ws = [dict(r) for r in db.q("SELECT uid, source, start, end, sport, name, strain FROM workouts WHERE start >= ? AND start < ? ORDER BY start", (s0, e1))]
    out: dict[str, dict] = {k: {"load": 0.0, "estimated": False, "workouts": []} for k in keys_between(frm, to)}
    for w in ws:
        k = day_key(w["start"])
        if k in out:
            out[k]["workouts"].append(w)
    for k, d in out.items():
        strain = (ms.get(k) or {}).get("strain")
        if strain is not None:
            d["load"] = load_from_strain(strain)
            d["strain"] = strain
        elif d["workouts"]:
            d["load"] = sum(load_from_strain(w["strain"]) if w["strain"] is not None else _load_estimate(w) for w in d["workouts"])
            d["estimated"] = any(w["strain"] is None for w in d["workouts"])
    return out


def day_bounds_key(key: str):
    from .core import day_bounds
    return day_bounds(key)


def fitness(days: int = 180) -> dict:
    """ATL (fatigue, 7-day time constant), CTL (fitness, 42 days) and TSB (form = CTL − ATL of the day
    before), the impulse-response model of Banister as used by TrainingPeaks / intervals.icu. The
    model starts 120 days earlier so the first values shown are already settled."""
    to = today_key()
    warm = 120
    frm = add_days(to, -(days + warm) + 1)
    loads = daily_loads(frm, to)
    atl = ctl = 0.0
    series = []
    for i, k in enumerate(keys_between(frm, to)):
        d = loads[k]
        tsb = ctl - atl
        atl += (d["load"] - atl) / 7
        ctl += (d["load"] - ctl) / 42
        if i >= warm:
            series.append({"day": k, "load": round(d["load"], 1), "estimated": d["estimated"], "atl": round(atl, 1), "ctl": round(ctl, 1), "tsb": round(tsb, 1)})
    last = series[-1] if series else None
    state = None
    if last and last["ctl"] > 3:
        t = last["tsb"]
        state = ("Muy fresco: buen momento para un test o una competición" if t > 15 else
                 "Fresco: puedes cargar más" if t > 5 else
                 "Equilibrado" if t > -10 else
                 "Cargando: estás construyendo forma" if t > -30 else
                 "Sobrecarga: conviene descansar")
    return {"series": series, "state": state}


def calendar(month: str) -> dict:
    """Training calendar of a month (YYYY-MM): sessions per day and monthly summary."""
    import calendar as _cal
    y, m = (int(x) for x in month.split("-"))
    frm = f"{y:04d}-{m:02d}-01"
    to = f"{y:04d}-{m:02d}-{_cal.monthrange(y, m)[1]:02d}"
    loads = daily_loads(frm, to)
    days = []
    for k in keys_between(frm, to):
        d = loads[k]
        days.append({"day": k, "load": round(d["load"], 1), "estimated": d["estimated"], "strain": d.get("strain"),
                     "workouts": [{"uid": w["uid"], "name": w["name"], "sport": w["sport"], "source": w["source"], "start": w["start"],
                                   "minutes": round((w["end"] - w["start"]) / 60), "strain": w["strain"]} for w in d["workouts"]]})
    trained = [d for d in days if d["workouts"]]
    # current streak of weeks with ≥ 1 session, counted back from this month's last week with data
    weeks = {}
    for d in trained:
        wk = week_key(d["day"])
        weeks[wk] = weeks.get(wk, 0) + 1
    minutes = sum(w["minutes"] for d in trained for w in d["workouts"])
    nweeks = len({week_key(k) for k in keys_between(frm, min(to, today_key()))}) or 1
    return {"month": month, "days": days, "summary": {"sessions": sum(len(d["workouts"]) for d in trained), "daysTrained": len(trained),
            "minutes": minutes, "perWeek": round(sum(len(d["workouts"]) for d in trained) / nweeks, 1)}}
