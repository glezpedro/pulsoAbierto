"""Shared helpers: time/day math, settings & profile, engine calls, sample storage."""
import asyncio
import datetime as dt
import json
import os
import time
from typing import Any

from . import db
from .config import ENGINE, SAMPLES_DIR, TZ, ENV_ANTHROPIC_KEY, ENV_TELEGRAM_CHAT_ID, ENV_TELEGRAM_TOKEN

# ---------------------------------------------------------------- time

def now() -> int:
    return int(time.time())


def local(ts: int | float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, TZ)


def day_key(ts: int | float) -> str:
    return local(ts).strftime("%Y-%m-%d")


def day_bounds(key: str) -> tuple[int, int]:
    d = dt.date.fromisoformat(key)
    # build both ends from calendar dates so DST days are 23 h / 25 h long
    start = dt.datetime(d.year, d.month, d.day, tzinfo=TZ)
    nd = d + dt.timedelta(days=1)
    end = dt.datetime(nd.year, nd.month, nd.day, tzinfo=TZ)
    return int(start.timestamp()), int(end.timestamp())


def today_key() -> str:
    return day_key(now())


def add_days(key: str, n: int) -> str:
    d = dt.date.fromisoformat(key) + dt.timedelta(days=n)
    return d.isoformat()


def week_key(key: str) -> str:
    d = dt.date.fromisoformat(key)
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_days(wkey: str) -> list[str]:
    y, w = wkey.split("-W")
    monday = dt.date.fromisocalendar(int(y), int(w), 1)
    return [(monday + dt.timedelta(days=i)).isoformat() for i in range(7)]


def keys_between(a: str, b: str) -> list[str]:
    out, k = [], a
    while k <= b:
        out.append(k)
        k = add_days(k, 1)
    return out

# ---------------------------------------------------------------- settings

DEFAULT_PROFILE = {
    "name": "", "birthDate": "1995-01-01", "sex": "male", "heightCm": 178.0, "weightKg": 75.0,
    "maxHROverride": None, "sleepNeedHours": 7.75, "wakeTime": "07:00", "goal": "",
}

DEFAULT_SETTINGS = {
    "claudeModel": "claude-opus-5-5",
    "autoDailyAnalysis": True,
    "autoWeeklyAI": True,
    "notifyMorning": True,
    "notifyBedtime": True,
    "notifyWeekly": True,
    "notifyNoSync": True,
    "notifyBattery": True,
    "notifyWorkouts": True,
    "notifyStrava": True,
    "weeklyDay": 0,              # 0 = lunes (informe de la semana anterior)
    "weeklyTime": "08:30",
    "showSpO2": False,
    "strongUnit": "kg",
    "stravaAutoUpload": False,
    "smartAlarm": False,
    "alarmWindow": 30,
    "alarmAt": None,             # unix time of the alarm programmed on the strap (None = none)
    "alarmRangAt": None,
    "alarmCleared": None,
    "alarmSchedule": None,
    "journalHabits": None,       # {"active": [claves], "custom": [{"key","label","kind","unit"}]} — diario de hábitos       # {"time": "07:00", "days": [1..7] (1 = lunes)} → Pulso programa la siguiente al conectar        # last alarm removed/rung, so a stale GET_ALARM reply doesn't bring it back         # unix time the strap reported the alarm went off
    # Second-hand strap: records older than this unix time are downloaded (so the strap frees its
    # memory through the normal acknowledgement) but discarded instead of stored. None = keep all.
    "ignoreBefore": None,
}


def profile() -> dict:
    p = dict(DEFAULT_PROFILE)
    p.update(db.kv_get("profile", {}) or {})
    return p


def settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    s.update(db.kv_get("settings", {}) or {})
    return s


def secret(name: str) -> str:
    v = db.kv_get(f"secret:{name}", "") or ""
    if not v:
        v = {"anthropic": ENV_ANTHROPIC_KEY, "telegram_token": ENV_TELEGRAM_TOKEN,
             "telegram_chat": ENV_TELEGRAM_CHAT_ID}.get(name, "")
    return v


def age(p: dict) -> int:
    try:
        b = dt.date.fromisoformat(p.get("birthDate") or "1995-01-01")
    except ValueError:
        return 30
    t = dt.date.today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def physio(p: dict | None = None) -> dict:
    p = p or profile()
    out = {"sex": p.get("sex", "male"), "age": age(p), "weightKg": float(p.get("weightKg") or 75),
           "heightCm": float(p.get("heightCm") or 178), "sleepNeedBaseHours": float(p.get("sleepNeedHours") or 7.75)}
    if p.get("maxHROverride"):
        out["maxHROverride"] = int(p["maxHROverride"])
    return out


def hr_max(p: dict | None = None) -> float:
    p = p or profile()
    return float(p.get("maxHROverride") or round(208 - 0.7 * age(p)))


def bmr(p: dict | None = None) -> float:
    p = p or profile()
    base = 10 * float(p.get("weightKg") or 75) + 6.25 * float(p.get("heightCm") or 178) - 5 * age(p)
    return base + 5 if p.get("sex") == "male" else base - 161


def next_wake(after: int | None = None) -> int:
    s = profile().get("wakeTime") or "07:00"
    h, m = (int(x) for x in s.split(":"))
    a = local(after or now())
    w = a.replace(hour=h, minute=m, second=0, microsecond=0)
    if w <= a:
        w = w + dt.timedelta(days=1)
    return int(w.timestamp())

# ---------------------------------------------------------------- engine

class EngineError(RuntimeError):
    pass


_engine_sem = asyncio.Semaphore(max(1, (os.cpu_count() or 2) - 1))


async def engine(cmd: str, payload: dict, timeout: float = 120) -> Any:
    async with _engine_sem:
        proc = await asyncio.create_subprocess_exec(
            ENGINE, cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps(payload).encode()), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise EngineError(f"{cmd}: timeout")
    if proc.returncode != 0:
        raise EngineError(err.decode(errors="replace").strip() or f"{cmd} failed")
    return json.loads(out.decode() or "null")

# ---------------------------------------------------------------- samples

SAMPLE_SIZE = 32


_ts_cache: dict[int, set[int]] = {}


def reset_sample_cache() -> None:
    """Call after sample files are rewritten or deleted outside append_samples_detail."""
    _ts_cache.clear()


def _day_ts(day: int) -> set[int]:
    """Timestamps already stored for a UTC day (cached; kept up to date by append_samples_detail)."""
    s = _ts_cache.get(day)
    if s is None:
        s = set()
        p = SAMPLES_DIR / f"{day}.bin"
        if p.exists():
            b = p.read_bytes()
            s = {int.from_bytes(b[o:o + 4], "little") for o in range(0, len(b) - len(b) % 32, 32)}
        if len(_ts_cache) > 40:
            _ts_cache.clear()
        _ts_cache[day] = s
    return s


def remove_samples(ts_list) -> dict[int, int]:
    """Deletes the stored samples of exactly these seconds (used to repair records that were decoded
    with a wrong layout). Rewrites each affected day file atomically. Returns {day: removed}."""
    by_day: dict[int, set[int]] = {}
    for t in ts_list:
        t = int(t)
        by_day.setdefault(t // 86400, set()).add(t)
    out = {}
    for day, kill in by_day.items():
        p = SAMPLES_DIR / f"{day}.bin"
        if not p.exists():
            continue
        b = p.read_bytes()
        keep, removed = [], 0
        for o in range(0, len(b) - len(b) % SAMPLE_SIZE, SAMPLE_SIZE):
            if int.from_bytes(b[o:o + 4], "little") in kill:
                removed += 1
            else:
                keep.append(b[o:o + SAMPLE_SIZE])
        if removed:
            tmp = p.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                f.write(b"".join(keep))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
            _ts_cache.pop(day, None)
        out[day] = removed
    return out


def append_samples_detail(blob: bytes, replace: bool = False) -> dict:
    """Appends raw 32-byte encoded samples and says exactly what happened to each record.

    Returns {received, stored, first, last, reasons: {invalid, future, beforeFilter, duplicate}}. Discarded
    records are never silently lost: the caller keeps the raw chunk they came from. A record whose second
    is already stored (the strap re-sent a chunk) is not written again, so `stored` counts only new data.
    With replace=True the stored samples of those same seconds are overwritten instead (repairs)."""
    if len(blob) % SAMPLE_SIZE:
        raise ValueError("tamaño de bloque inválido")
    n = len(blob) // SAMPLE_SIZE
    reasons = {"invalid": 0, "future": 0, "beforeFilter": 0, "duplicate": 0}
    out = {"received": n, "stored": 0, "first": 0, "last": 0, "reasons": reasons}
    if n == 0:
        return out
    if replace:
        remove_samples(int.from_bytes(blob[i * 32:i * 32 + 4], "little") for i in range(n))
    by_day: dict[int, list[bytes]] = {}
    first, last = 1 << 62, 0
    cutoff = int(settings().get("ignoreBefore") or 0)
    limit = now() + 86400
    for i in range(n):
        rec = blob[i * 32:(i + 1) * 32]
        ts = int.from_bytes(rec[0:4], "little")
        if ts < 1_500_000_000:
            reasons["invalid"] += 1
            continue
        if ts > limit:
            reasons["future"] += 1
            continue
        if ts < cutoff:
            reasons["beforeFilter"] += 1
            continue
        seen = _day_ts(ts // 86400)
        if ts in seen:                      # this second is already stored (the strap re-sent a chunk)
            reasons["duplicate"] += 1
            continue
        seen.add(ts)
        first, last = min(first, ts), max(last, ts)
        by_day.setdefault(ts // 86400, []).append(rec)
    for day, recs in by_day.items():
        with open(SAMPLES_DIR / f"{day}.bin", "ab") as f:
            f.write(b"".join(recs))
            f.flush()
            os.fsync(f.fileno())
    if last:
        out.update(stored=sum(len(v) for v in by_day.values()), first=first, last=last)
    return out


def append_samples(blob: bytes) -> tuple[int, int, int]:
    """Appends raw 32-byte encoded samples. Returns (count, first_ts, last_ts)."""
    d = append_samples_detail(blob)
    return d["stored"], d["first"], d["last"]


def sample_stats() -> dict:
    files = sorted(int(p.stem) for p in SAMPLES_DIR.glob("*.bin") if p.stem.isdigit())
    size = sum((SAMPLES_DIR / f"{d}.bin").stat().st_size for d in files)
    return {"files": len(files), "bytes": size, "firstDay": files[0] if files else None, "lastDay": files[-1] if files else None}


def has_samples_for(key: str) -> bool:
    s, e = day_bounds(key)
    for d in range((s - 8 * 3600) // 86400, (e - 1) // 86400 + 1):
        if (SAMPLES_DIR / f"{d}.bin").exists():
            return True
    return False
