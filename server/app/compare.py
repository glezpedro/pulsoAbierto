"""Comparisons: two periods side by side, and what goes with better or worse nights and mornings.

Day semantics (as stored by the engine): the night that ends on the morning of day D belongs to D
(bedtime, sleep, HRV, resting HR, recovery of D), and D's strain is what you did during D. So what
you do on D (training, habits, a nap) shows up in the metrics of D+1.
"""
from __future__ import annotations

import json
import math

from . import db
from .core import add_days, day_bounds, day_key, keys_between, local, today_key
from .reports import journal_catalog, mean, metrics_map

# key, label, unit, higher is better (None = neither), decimals, kind
METRICS = [
    ("recovery", "Recuperación", "%", True, 0, "num"),
    ("hrv", "VFC dormido", "ms", True, 0, "num"),
    ("rhr", "FC en reposo", "lpm", False, 0, "num"),
    ("resp", "Respiración", "rpm", None, 1, "num"),
    ("sleptMin", "Horas de sueño", "min", True, 0, "dur"),
    ("sleepScore", "Puntuación de sueño", "", True, 0, "num"),
    ("efficiency", "Eficiencia del sueño", "%", True, 0, "num"),
    ("deepMin", "Sueño profundo", "min", True, 0, "dur"),
    ("remMin", "Sueño REM", "min", True, 0, "dur"),
    ("wakeups", "Despertares", "", False, 1, "num"),
    ("bedtime", "Hora de acostarte", "", None, 0, "clock"),
    ("wakeTime", "Hora de levantarte", "", None, 0, "clock"),
    ("dayRestHR", "FC despierto en reposo", "lpm", False, 0, "num"),
    ("dayHRV", "VFC despierto en reposo", "ms", True, 0, "num"),
    ("strain", "Esfuerzo del día", "", None, 1, "num"),
    ("avgStress", "Estrés medio", "", False, 1, "num"),
    ("kcal", "Calorías", "kcal", None, 0, "num"),
    ("steps", "Pasos", "", True, 0, "num"),
]
LABEL = {m[0]: m for m in METRICS}


def clock_min(ts) -> float | None:
    """Clock time as minutes from midnight, continuous across it (23:30 → -30, 00:30 → 30)."""
    if not ts:
        return None
    d = local(ts)
    m = d.hour * 60 + d.minute
    return m - 1440 if m >= 15 * 60 else m


def _value(m: dict, key: str):
    v = m.get(key)
    if key in ("bedtime", "wakeTime"):
        return clock_min(v)
    return v if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)) else None


def _sd(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1))


def effect(a: list[float], b: list[float]) -> float | None:
    """Cohen's d (pooled SD) of a vs b: ~0.2 small, 0.5 medium, 0.8 large."""
    if len(a) < 2 or len(b) < 2:
        return None
    pooled = math.sqrt(((len(a) - 1) * _sd(a) ** 2 + (len(b) - 1) * _sd(b) ** 2) / (len(a) + len(b) - 2))
    if pooled == 0:
        return None
    return (mean(a) - mean(b)) / pooled


def _training(frm: str, to: str) -> dict:
    s, _ = day_bounds(frm)
    _, e = day_bounds(to)
    ws = db.q("SELECT start, end, sport, distance_km FROM workouts WHERE start >= ? AND start < ?", (s, e))
    days = {day_key(w["start"]) for w in ws}
    return {"sessions": len(ws), "minutes": round(sum((w["end"] - w["start"]) / 60 for w in ws)),
            "days": len(days), "km": round(sum(w["distance_km"] or 0 for w in ws), 1)}


def period(frm: str, to: str) -> dict:
    mm = metrics_map(frm, to)
    keys = keys_between(frm, to)
    out = {"from": frm, "to": to, "days": len(keys), "withData": len(mm), "metrics": {}, "training": _training(frm, to)}
    for key, *_ in METRICS:
        series = [{"day": k, "v": _value(mm[k], key) if k in mm else None} for k in keys]
        vals = [p["v"] for p in series if p["v"] is not None]
        out["metrics"][key] = {"mean": mean(vals) if vals else None, "n": len(vals), "sd": _sd(vals) if len(vals) > 1 else None,
                               "series": series}
    return out


def compare(a: tuple[str, str], b: tuple[str, str]) -> dict:
    """Period A (usually the recent one) against period B (the reference)."""
    pa, pb = period(*a), period(*b)
    rows = []
    for key, label, unit, hib, dec, kind in METRICS:
        ma, mb = pa["metrics"][key], pb["metrics"][key]
        if ma["mean"] is None and mb["mean"] is None:
            continue
        delta = ma["mean"] - mb["mean"] if ma["mean"] is not None and mb["mean"] is not None else None
        va = [p["v"] for p in ma["series"] if p["v"] is not None]
        vb = [p["v"] for p in mb["series"] if p["v"] is not None]
        d = effect(va, vb)
        # «clear» change: a meaningful effect size with a few values on each side
        clear = d is not None and abs(d) >= 0.5 and len(va) >= 3 and len(vb) >= 3
        verdict = None
        if delta is not None and hib is not None and clear:
            verdict = "mejor" if (delta > 0) == hib else "peor"
        elif delta is not None and d is not None and len(va) >= 3 and len(vb) >= 3 and abs(d) < 0.2:
            verdict = "igual"
        rows.append({"key": key, "label": label, "unit": unit, "higherIsBetter": hib, "decimals": dec, "kind": kind,
                     "a": ma["mean"], "b": mb["mean"], "nA": ma["n"], "nB": mb["n"], "delta": delta,
                     "pct": (delta / mb["mean"] * 100) if delta is not None and mb["mean"] and kind == "num" else None,
                     "effect": d, "clear": clear, "verdict": verdict,
                     "seriesA": ma["series"], "seriesB": mb["series"]})
    better = [r["label"] for r in rows if r["verdict"] == "mejor"]
    worse = [r["label"] for r in rows if r["verdict"] == "peor"]
    return {"a": {k: pa[k] for k in ("from", "to", "days", "withData", "training")},
            "b": {k: pb[k] for k in ("from", "to", "days", "withData", "training")},
            "rows": rows, "better": better, "worse": worse}


def presets(today: str | None = None) -> dict:
    t = today or today_key()
    d = local(day_bounds(t)[0])
    monday = add_days(t, -d.weekday())
    first = t[:8] + "01"
    prev_first = add_days(first, -1)[:8] + "01"
    prev_last = add_days(first, -1)
    same_day_prev = min(add_days(prev_first, int(t[8:]) - 1), prev_last)
    return {
        "week": {"label": "Esta semana · la anterior", "a": [monday, t], "b": [add_days(monday, -7), add_days(t, -7)]},
        "7v28": {"label": "Últimos 7 días · tus 28 anteriores", "a": [add_days(t, -6), t], "b": [add_days(t, -34), add_days(t, -7)]},
        "month": {"label": "Este mes · el anterior (mismos días)", "a": [first, t], "b": [prev_first, same_day_prev]},
        "30v30": {"label": "Últimos 30 días · los 30 anteriores", "a": [add_days(t, -29), t], "b": [add_days(t, -59), add_days(t, -30)]},
    }


# ------------------------------------------------------------------ what goes with better or worse days

OUTCOMES = ["recovery", "hrv", "rhr", "sleptMin", "sleepScore", "deepMin", "efficiency"]


def _factors(days: list[str], mm: dict) -> list[dict]:
    """Each factor: label, and per day D either True/False (or None = unknown) plus which outcomes it
    can sensibly explain. «next» = it happens on D and shows the night/morning after (D+1); «same» = it
    is part of D's own night (bedtime) and shows in D."""
    s, _ = day_bounds(days[0])
    _, e = day_bounds(days[-1])
    by_day: dict[str, list] = {}
    for w in db.q("SELECT start, end, strain FROM workouts WHERE start >= ? AND start < ?", (s, e)):
        by_day.setdefault(day_key(w["start"]), []).append(w)
    f = []
    strain = {k: mm[k].get("strain") for k in days if k in mm and mm[k].get("strain") is not None}
    f.append({"key": "hard", "label": "Entrenar fuerte (esfuerzo 14 o más)", "group": "Entreno", "when": "next",
              "day": {k: v >= 14 for k, v in strain.items()}})
    f.append({"key": "trained", "label": "Entrenar (cualquier sesión)", "group": "Entreno", "when": "next",
              "day": {k: bool(by_day.get(k)) for k in days if k in mm or by_day.get(k)}})
    late = {}
    for k in days:
        ws = by_day.get(k)
        if ws:
            late[k] = any(local(w["end"]).hour >= 20 or local(w["end"]).hour < 4 for w in ws)
        elif k in mm:
            late[k] = False
    f.append({"key": "lateWorkout", "label": "Entrenar después de las 20:00", "group": "Entreno", "when": "next", "day": late})
    f.append({"key": "nap", "label": "Echarte una siesta (más de 20 min)", "group": "Sueño", "when": "next",
              "day": {k: (mm[k].get("napMin") or 0) > 20 for k in days if k in mm}})
    bed = {k: clock_min(mm[k].get("bedtime")) for k in days if k in mm and mm[k].get("bedtime")}
    f.append({"key": "lateBed", "label": "Acostarte después de las 00:30", "group": "Sueño", "when": "same",
              "day": {k: v > 30 for k, v in bed.items()}, "skip": {"sleptMin"}})
    f.append({"key": "shortSleep", "label": "Dormir menos de 7 h", "group": "Sueño", "when": "same",
              "day": {k: mm[k]["sleptMin"] < 420 for k in days if k in mm and mm[k].get("sleptMin")},
              "skip": {"sleptMin", "sleepScore", "deepMin", "efficiency"}})
    stress = {k: mm[k].get("avgStress") for k in days if k in mm and mm[k].get("avgStress") is not None}
    f.append({"key": "stress", "label": "Día con estrés alto (media de 1,5 o más sobre 3)", "group": "Día", "when": "next",
              "day": {k: v >= 1.5 for k, v in stress.items()}})
    # habits from the journal (only days where each one was actually answered)
    entries = {r["day_key"]: json.loads(r["answers"]) for r in db.q("SELECT day_key, answers FROM journal WHERE day_key BETWEEN ? AND ?", (days[0], days[-1]))}
    for h in journal_catalog():
        day = {k: (ans.get(h["key"]) or 0) > 0 for k, ans in entries.items() if h["key"] in ans}
        if day:
            label = h["label"]
            f.append({"key": f"habit:{h['key']}", "label": label, "group": "Hábitos", "when": "next", "day": day,
                      "good": h.get("good")})
    return f


def influences(days_back: int = 120, today: str | None = None) -> dict:
    t = today or today_key()
    frm = add_days(t, -days_back)
    days = keys_between(frm, t)
    mm = metrics_map(add_days(frm, -1), add_days(t, 1))
    out = []
    for fac in _factors(days, mm):
        res = []
        for o in OUTCOMES:
            if o in fac.get("skip", ()):
                continue
            yes, no = [], []
            for k, flag in fac["day"].items():
                if flag is None:
                    continue
                target = add_days(k, 1) if fac["when"] == "next" else k
                v = (mm.get(target) or {}).get(o)
                if v is None:
                    continue
                (yes if flag else no).append(v)
            if len(yes) < 3 or len(no) < 3:
                continue
            d = effect(yes, no)
            if d is None:
                continue
            _, label, unit, hib, dec, kind = LABEL[o]
            delta = mean(yes) - mean(no)
            res.append({"key": o, "label": label, "unit": unit, "decimals": dec, "kind": kind, "higherIsBetter": hib,
                        "yes": mean(yes), "no": mean(no), "delta": delta, "effect": d, "n": len(yes), "nNo": len(no),
                        "good": (delta > 0) == hib if hib is not None else None})
        if not res:
            n_yes = sum(1 for v in fac["day"].values() if v)
            n_no = sum(1 for v in fac["day"].values() if v is False)
            out.append({"key": fac["key"], "label": fac["label"], "group": fac["group"], "outcomes": [], "pending": True,
                        "n": n_yes, "nNo": n_no, "strength": 0})
            continue
        res.sort(key=lambda r: -abs(r["effect"]))
        strength = abs(res[0]["effect"])
        out.append({"key": fac["key"], "label": fac["label"], "group": fac["group"], "when": fac["when"], "outcomes": res,
                    "n": res[0]["n"], "nNo": res[0]["nNo"], "strength": strength, "pending": False})
    out.sort(key=lambda x: (x["pending"], -x["strength"]))
    return {"from": frm, "to": t, "factors": out, "days": len(mm)}
