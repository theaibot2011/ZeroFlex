"""
engine.py — data layer for the Zero Flex desktop app.

Two sources:
  * Demo mode  -> realistic generated data so the UI always looks full.
  * Real mode  -> reads the CSV files produced by watch_sync.py
                  (and, in Step 2, drives the live BLE sync).

Everything here returns plain dicts/lists so pywebview can hand them
straight to JavaScript.
"""

import csv
import json
import math
import os
import random
from datetime import date, datetime, timedelta

# ── Where data lives ────────────────────────────────────────────────────────
# Your synced data (CSVs + settings) always lives in a stable per-user folder,
# ~/ZeroFlex, independent of where the source code sits. This keeps data in one
# place whether you run from source or a packaged build, and stops it from
# landing next to other projects' code. Override with the ZEROFLEX_DATA env var.
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ZEROFLEX_DATA") or os.path.join(
    os.path.expanduser("~"), "ZeroFlex")
os.makedirs(DATA_DIR, exist_ok=True)

DAILY_CSV    = os.path.join(DATA_DIR, "watch_daily.csv")
HR_CSV       = os.path.join(DATA_DIR, "watch_hr.csv")
WORKOUT_CSV  = os.path.join(DATA_DIR, "watch_workout.csv")
SLEEP_CSV    = os.path.join(DATA_DIR, "watch_sleep.csv")
SETTINGS_JSON= os.path.join(DATA_DIR, "watch_settings.json")

DEFAULT_SETTINGS = {
    "step_goal": 10000,
    "monthly_goal": 300000,
    "demo_mode": True,
    "theme": "midnight",
    "device_name": "My Zero Flex",
    "watch_mac": "",        # your watch's Bluetooth address (set in Settings → Your watch)
    "watch_model": "",      # optional label, e.g. "Zero Flex"
    "wrist": "left",
    "watch_face": "rings",
    "watch_photo": "",      # data-URL of an uploaded photo face

    # --- watch controls (saved here; sent to the watch over BLE in Step 2) ---
    # Notifications
    "notif_master": True, "notif_calls": True, "notif_sms": True,
    "notif_whatsapp": True, "notif_instagram": False, "notif_email": False,
    "notif_other": False,
    # Heart rate
    "hr_continuous": True, "hr_interval": 10,
    # Move reminder
    "move_reminder": True, "move_interval": 60,
    # Display
    "brightness": 70, "screen_timeout": 10, "raise_wake": True,
    # Sounds & haptics
    "vibration": 2, "hourly_chime": False,
    # Date & time
    "time_24h": True,
    # Do not disturb
    "dnd": False, "dnd_start": "22:00", "dnd_end": "07:00",
    # Weather & units
    "weather_push": True, "units": "metric",
    # Alarms (list of {time, on, label})
    "alarms": [{"time": "07:00", "on": True, "label": "Wake up"}],
}

# Watches this app is known to work with. All are Moyoung / "Da Fit" platform
# devices that speak the same BLE protocol (service 0xFEEA, "MOYOUNG-V2").
# Others on the same platform will very likely work too — this is just a guide.
SUPPORTED_MODELS = [
    {"name": "Zero Lifestyle — Zero Flex", "model": "MOY-LDB3",
     "note": "Fully tested: steps, HR, sleep, workouts, custom faces."},
    {"name": "Da Fit watches (generic)", "model": "Moyoung V2",
     "note": "Same protocol — most features expected to work."},
    {"name": "Other Moyoung-platform watches", "model": "MOY-*",
     "note": "If 'MOYOUNG-V2' shows up on scan, it should work."},
]


# Heart-rate zones (wrist wearable, no age input -> fixed bands, bpm)
HR_ZONES = [
    ("Rest",     0,   100, "#5BE8F0"),
    ("Fat burn", 100, 130, "#30D158"),
    ("Cardio",   130, 160, "#FF9F0A"),
    ("Peak",     160, 999, "#FF2D55"),
]


# ── Settings ────────────────────────────────────────────────────────────────

def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_JSON) as f:
            s.update(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return s


def save_settings(patch: dict) -> dict:
    s = load_settings()
    s.update(patch or {})
    try:
        with open(SETTINGS_JSON, "w") as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass
    return s


# ── CSV readers (real mode) ─────────────────────────────────────────────────

def _read_csv(path: str) -> list:
    if not os.path.exists(path):
        return []
    try:
        with open(path, newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def real_steps_week() -> list:
    """Last 7 calendar days of steps, oldest first, gaps filled with 0."""
    rows = {r["date"]: r for r in _read_csv(DAILY_CSV) if r.get("date")}
    out = []
    for i in range(6, -1, -1):
        d = (date.today() - timedelta(days=i)).isoformat()
        r = rows.get(d)
        out.append({
            "date": d,
            "steps": int(r["steps"]) if r and r.get("steps") else 0,
            "calories": int(r["calories_kcal"]) if r and r.get("calories_kcal") else 0,
            "distance": int(r["distance_m"]) if r and r.get("distance_m") else 0,
        })
    return out


def real_hr_series() -> list:
    """Most recent day of HR samples as [{t: 'HH:MM', bpm: int}]."""
    rows = _read_csv(HR_CSV)
    if not rows:
        return []
    # Keep only the latest calendar day present in the file.
    def day_of(r):
        ts = r.get("timestamp", "")
        return ts.split(" ")[0] if " " in ts else ts.split("T")[0]
    last_day = max((day_of(r) for r in rows if r.get("timestamp")), default="")
    out = []
    for r in rows:
        if not r.get("timestamp") or day_of(r) != last_day:
            continue
        ts = r["timestamp"].replace("T", " ")
        hhmm = ts.split(" ")[1][:5] if " " in ts else ts[:5]
        try:
            out.append({"t": hhmm, "bpm": int(r["hr_bpm"])})
        except (ValueError, KeyError):
            continue
    out.sort(key=lambda x: x["t"])
    return out


def real_workouts() -> list:
    return _read_csv(WORKOUT_CSV)


def real_sleep_week() -> list:
    """Last 7 nights of sleep, oldest first, gaps filled with 0.
    Each entry: minutes of deep / light / rem / awake and the total."""
    rows = {r["date"]: r for r in _read_csv(SLEEP_CSV) if r.get("date")}
    out = []
    for i in range(6, -1, -1):
        d = (date.today() - timedelta(days=i)).isoformat()
        r = rows.get(d)
        g = lambda k: int(r[k]) if r and r.get(k) else 0
        out.append({
            "date": d,
            "total": g("total_min"),
            "deep": g("deep_min"),
            "light": g("light_min"),
            "rem": g("rem_min"),
            "awake": g("awake_min"),
        })
    return out


def _sleep_stats(week: list) -> dict:
    nights = [d for d in week if d["total"] > 0]
    if not nights:
        return {"last_total": 0, "last_deep": 0, "last_light": 0, "last_rem": 0,
                "last_awake": 0, "avg_total": 0, "nights": 0, "last_date": ""}
    last = nights[-1]
    return {
        "last_total": last["total"],
        "last_deep": last["deep"],
        "last_light": last["light"],
        "last_rem": last["rem"],
        "last_awake": last["awake"],
        "avg_total": round(sum(n["total"] for n in nights) / len(nights)),
        "nights": len(nights),
        "last_date": last["date"],
    }


def real_hr_week() -> list:
    """Per-day resting (min) and average HR for the last 7 days."""
    rows = _read_csv(HR_CSV)
    buckets = {}
    for r in rows:
        ts = r.get("timestamp", "")
        day = ts.split(" ")[0].split("T")[0] if ts else ""
        try:
            bpm = int(r["hr_bpm"])
        except (ValueError, KeyError):
            continue
        buckets.setdefault(day, []).append(bpm)
    out = []
    for i in range(6, -1, -1):
        d = (date.today() - timedelta(days=i)).isoformat()
        vals = buckets.get(d, [])
        out.append({
            "date": d,
            "resting": min(vals) if vals else 0,
            "avg": round(sum(vals) / len(vals)) if vals else 0,
        })
    return out


# ── Demo data (demo mode) ───────────────────────────────────────────────────

def _seeded(seed_extra=0):
    # Stable per-day seed so the demo looks the same within a day but evolves.
    return random.Random(date.today().toordinal() * 100 + seed_extra)


def demo_steps_week() -> list:
    rng = _seeded(1)
    out = []
    for i in range(6, -1, -1):
        d = date.today() - timedelta(days=i)
        base = rng.randint(6200, 13400)
        if d.weekday() >= 5:          # weekends a bit higher
            base += rng.randint(800, 2600)
        if i == 0:                    # today: partial
            base = int(base * rng.uniform(0.35, 0.8))
        out.append({
            "date": d.isoformat(),
            "steps": base,
            "calories": int(base * rng.uniform(0.03, 0.05)),
            "distance": int(base * rng.uniform(0.65, 0.8)),
        })
    return out


def demo_hr_series() -> list:
    """A believable full-day HR curve at 5-minute resolution (demo always looks full)."""
    rng = _seeded(2)
    out = []
    for m in range(0, 24 * 60, 5):
        hour = m / 60.0
        base = 60 + 16 * math.sin((hour - 6) / 24 * 2 * math.pi)
        if 7.4 <= hour <= 8.4:        # morning commute walk
            base += 34 * math.exp(-((hour - 7.9) ** 2) / 0.10)
        if 12.2 <= hour <= 13.0:      # lunch walk
            base += 30 * math.exp(-((hour - 12.6) ** 2) / 0.06)
        if 17.7 <= hour <= 19.0:      # evening workout
            base += 78 * math.exp(-((hour - 18.3) ** 2) / 0.09)
        bpm = int(max(50, base + rng.uniform(-4, 4)))
        out.append({"t": f"{m // 60:02d}:{m % 60:02d}", "bpm": bpm})
    return out


def demo_hr_week() -> list:
    rng = _seeded(4)
    out = []
    for i in range(6, -1, -1):
        d = date.today() - timedelta(days=i)
        resting = rng.randint(46, 56)
        avg = resting + rng.randint(12, 26)
        out.append({"date": d.isoformat(), "resting": resting, "avg": avg})
    return out


def demo_sleep_week() -> list:
    rng = _seeded(5)
    out = []
    for i in range(6, -1, -1):
        d = date.today() - timedelta(days=i)
        total = rng.randint(360, 465)          # 6h–7h45
        deep = int(total * rng.uniform(0.18, 0.26))
        rem = int(total * rng.uniform(0.18, 0.24))
        awake = rng.randint(8, 28)
        light = total - deep - rem
        out.append({"date": d.isoformat(), "total": total, "deep": deep,
                    "light": light, "rem": rem, "awake": awake})
    return out


def demo_workouts() -> list:
    rng = _seeded(3)
    today = date.today()
    sessions = [
        {"type": "Running",  "icon": "run",      "days_ago": 0,
         "duration_min": 32, "avg_hr": 148, "max_hr": 171, "steps": 4120,
         "calories": 286, "distance_km": 4.6},
        {"type": "Football", "icon": "football",  "days_ago": 2,
         "duration_min": 74, "avg_hr": 156, "max_hr": 184, "steps": 7850,
         "calories": 712, "distance_km": 6.9},
        {"type": "Walk",     "icon": "walk",      "days_ago": 3,
         "duration_min": 51, "avg_hr": 103, "max_hr": 122, "steps": 5600,
         "calories": 198, "distance_km": 4.1},
        {"type": "Running",  "icon": "run",       "days_ago": 5,
         "duration_min": 27, "avg_hr": 151, "max_hr": 169, "steps": 3480,
         "calories": 242, "distance_km": 3.8},
    ]
    for s in sessions:
        d = today - timedelta(days=s["days_ago"])
        hh = rng.randint(6, 20)
        s["when"] = f"{d.isoformat()} {hh:02d}:{rng.randint(0,59):02d}"
        s["date"] = d.isoformat()
    return sessions


# ── Dashboard rollup ────────────────────────────────────────────────────────

def build_dashboard(demo: bool, step_goal: int) -> dict:
    week = demo_steps_week() if demo else real_steps_week()
    hr   = demo_hr_series()  if demo else real_hr_series()
    today = week[-1] if week else {"steps": 0, "calories": 0, "distance": 0}

    hr_vals = [p["bpm"] for p in hr] if hr else []
    resting = min(hr_vals) if hr_vals else 0
    avg_hr  = round(sum(hr_vals) / len(hr_vals)) if hr_vals else 0
    max_hr  = max(hr_vals) if hr_vals else 0

    # Three rings (0..1 each):
    steps_ring = min(1.0, today["steps"] / step_goal) if step_goal else 0
    # "Heart zone" ring: minutes with hr in an active zone vs a 30-min goal.
    active_pts = [v for v in hr_vals if v >= 110]
    hr_ring    = min(1.0, (len(active_pts) * 5) / 30.0)      # 5 min per sample
    # "Activity" ring: calories vs a 500 kcal goal.
    act_ring   = min(1.0, today["calories"] / 500.0)

    if demo:
        battery = 72
        last_sync = (datetime.now() - timedelta(minutes=8)).isoformat(timespec="seconds")
    else:
        battery = -1
        last_sync = _last_sync_stamp()

    return {
        "today_steps": today["steps"],
        "today_calories": today["calories"],
        "today_distance": today["distance"],
        "step_goal": step_goal,
        "resting_hr": resting,
        "avg_hr": avg_hr,
        "max_hr": max_hr,
        "battery": battery,
        "last_sync": last_sync,
        "rings": {"steps": steps_ring, "heart": hr_ring, "activity": act_ring},
    }


def steps_week_stats(week: list, goal: int) -> dict:
    """Apple-style weekly rollup for the Steps screen."""
    steps = [d["steps"] for d in week]
    # "Daily average" excludes today (partial) if there are earlier days.
    past = steps[:-1] if len(steps) > 1 else steps
    avg = round(sum(past) / len(past)) if past else 0
    total = sum(steps)
    dist_km = round(sum(d["distance"] for d in week) / 1000.0, 1)
    cals = sum(d["calories"] for d in week)
    active_days = sum(1 for s in steps if s >= goal)
    best = max(week, key=lambda d: d["steps"]) if week else {"steps": 0, "date": ""}
    best_day = ""
    if best["date"]:
        best_day = datetime.fromisoformat(best["date"]).strftime("%a")
    return {
        "daily_avg": avg,
        "total": total,
        "distance_km": dist_km,
        "calories": cals,
        "active_days": active_days,
        "best_steps": best["steps"],
        "best_day": best_day,
        "vs_avg": (steps[-1] - avg) if avg else 0,
    }


def month_progress(demo: bool, week: list, goal: int) -> dict:
    """Steps accumulated so far this calendar month vs the monthly goal."""
    today = date.today()
    ym = today.strftime("%Y-%m")
    if demo:
        # Extrapolate a believable month from the weekly average.
        past = [d["steps"] for d in week[:-1]] or [d["steps"] for d in week]
        daily_avg = sum(past) / len(past) if past else 9000
        total = int(daily_avg * today.day * random.Random(today.month).uniform(0.9, 1.05))
    else:
        total = 0
        for r in _read_csv(DAILY_CSV):
            if r.get("date", "").startswith(ym):
                try:
                    total += int(r.get("steps", 0))
                except ValueError:
                    pass
    return {
        "total": total,
        "goal": goal,
        "day": today.day,
        "month_name": today.strftime("%B"),
    }


def hr_zones(series: list) -> list:
    """Minutes spent in each HR zone (each sample ~5 min)."""
    counts = [0] * len(HR_ZONES)
    for p in series:
        bpm = p.get("bpm", 0)
        for i, (_n, lo, hi, _c) in enumerate(HR_ZONES):
            if lo <= bpm < hi:
                counts[i] += 1
                break
    return [
        {"name": z[0], "minutes": counts[i] * 5, "color": z[3]}
        for i, z in enumerate(HR_ZONES)
    ]


def _last_sync_stamp() -> str:
    try:
        ts = os.path.getmtime(DAILY_CSV)
        return datetime.fromtimestamp(ts).isoformat(timespec="seconds")
    except OSError:
        return ""


# ── Snapshot used by the UI on load / refresh ───────────────────────────────

def full_snapshot(demo: bool, connected: bool = False) -> dict:
    s = load_settings()
    goal = int(s.get("step_goal", 10000))
    week = demo_steps_week() if demo else real_steps_week()
    hr   = demo_hr_series()  if demo else real_hr_series()
    sleep_week = demo_sleep_week() if demo else real_sleep_week()
    dash = build_dashboard(demo, goal)

    if demo:
        status, battery = "demo", 72
    elif connected:
        status, battery = "connected", dash["battery"]
    else:
        status, battery = "offline", dash["battery"]

    device = {
        "name": s.get("device_name", "Zero Flex"),
        "status": status,              # demo | connected | offline
        "battery": battery,
        "mac": s.get("watch_mac", ""),
        "model": s.get("watch_model") or "Moyoung V2",
        "firmware": "",
        "last_sync": dash["last_sync"],
    }

    return {
        "mode": "demo" if demo else "real",
        "settings": s,
        "device": device,
        "supported_models": SUPPORTED_MODELS,
        "dashboard": dash,
        "hr": hr,
        "hr_week": demo_hr_week() if demo else real_hr_week(),
        "hr_zones": hr_zones(hr),
        "steps_week": week,
        "steps_stats": steps_week_stats(week, goal),
        "sleep_week": sleep_week,
        "sleep_stats": _sleep_stats(sleep_week),
        "month": month_progress(demo, week, int(s.get("monthly_goal", 300000))),
        "workouts": demo_workouts() if demo else real_workouts(),
    }
