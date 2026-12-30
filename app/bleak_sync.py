"""
bleak_sync.py — the real BLE engine for the Zero Flex desktop app.

Reuses the proven connection + Moyoung protocol from watch_sync.py, but
exposes coroutines the app can drive with a progress callback, and writes
to the same CSV files the app reads (engine.DAILY_CSV / HR_CSV / WORKOUT_CSV).

Safety: reads and sends only documented "safe" commands (time sync, read
history, buzz). It never writes firmware or settings that could brick the watch.
"""

import asyncio
import csv
import hashlib
import os
import struct
import time as _time
from datetime import date, datetime, timedelta

from bleak import BleakClient, BleakScanner

import engine


def _time_payload() -> bytes:
    """Moyoung time format: 4-byte Unix epoch (big-endian) + 1-byte timezone
    offset in hours. The laptop's own clock and timezone are used, so whatever
    your PC shows is what the watch gets."""
    now = datetime.now()
    epoch = int(now.timestamp())
    off_sec = -_time.altzone if (_time.daylight and _time.localtime().tm_isdst) else -_time.timezone
    tz_hours = off_sec // 3600
    return struct.pack(">I", epoch & 0xFFFFFFFF) + bytes([tz_hours & 0xFF])

def _saved_mac() -> str:
    """The watch address the user picked in Settings (empty until they do)."""
    try:
        return (engine.load_settings().get("watch_mac") or "").strip()
    except Exception:
        return ""


SVC_UUID    = "0000feea-0000-1000-8000-00805f9b34fb"
WRITE_UUID  = "0000fee2-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fee3-0000-1000-8000-00805f9b34fb"
STEPS_UUID  = "0000fee1-0000-1000-8000-00805f9b34fb"  # today's live step counter
BATT_CHAR   = "00002a19-0000-1000-8000-00805f9b34fb"

CMD_SYNC_TIME    = 0x31
CMD_SYNC_SLEEP   = 0x32   # documented Moyoung "sync sleep" (read history for a day)
CMD_SYNC_STEPS   = 0x33
CMD_LAST_WO_HR   = 0x34
CMD_BG_HR_5MIN   = 0x35
CMD_WORKOUT_LIST = 0xB2   # documented Moyoung "workout list" (read: sub-cmd 0x00)
CMD_SET_ALARM    = 0x11   # documented Moyoung "set alarms" (payload layout unconfirmed)
CMD_BUZZ         = 0x61

DAILY_CSV   = engine.DAILY_CSV
HR_CSV      = engine.HR_CSV
WORKOUT_CSV = engine.WORKOUT_CSV
SLEEP_CSV   = engine.SLEEP_CSV


def build_pkt(cmd: int, payload: bytes = b"") -> bytes:
    n = 5 + len(payload)
    return bytes([0xFE, 0xEA, (n >> 8) + 0x20, n & 0xFF, cmd]) + payload


def parse_pkt(data: bytes):
    if len(data) < 5 or data[0] != 0xFE or data[1] != 0xEA:
        return None
    n = ((data[2] - 0x20) << 8) | data[3]
    pay_len = max(0, min(n - 5, len(data) - 5))
    return {"cmd": data[4], "payload": data[5:5 + pay_len], "raw": bytes(data)}


class WatchSync:
    def __init__(self, mac: str = None):
        self.mac = (mac or _saved_mac()).strip()
        self.client = None
        self._rx = []
        self._notify_event = asyncio.Event()
        self.debug = []            # raw bytes seen this session (for decoding)
        self.sleep_logs = []       # nights decoded from the 0x33 detail packets

    def _on_notify(self, _handle, data: bytearray):
        pkt = parse_pkt(bytes(data))
        if pkt:
            self._rx.append(pkt)
            self._notify_event.set()

    async def connect(self, on_status=None):
        if not self.mac:
            raise ConnectionError(
                "No watch selected yet. Open Settings → Your watch, tap Scan, "
                "and pick your watch from the list."
            )
        device = None
        for attempt in range(1, 4):
            if on_status:
                on_status(f"Searching for watch (try {attempt}/3)…")
            device = await BleakScanner.find_device_by_address(self.mac, timeout=20.0)
            if device is not None:
                break
            if attempt < 3:
                await asyncio.sleep(3)
        if device is None:
            raise ConnectionError(
                "Can't find your watch. Make sure it's on, awake, close to the PC, "
                "and not connected to another app."
            )
        if on_status:
            on_status("Connecting…")
        self.client = BleakClient(device)
        await self.client.connect()
        if not self.client.is_connected:
            raise ConnectionError("Could not connect to the watch.")
        await self.client.start_notify(NOTIFY_UUID, self._on_notify)

    async def disconnect(self):
        try:
            if self.client and self.client.is_connected:
                await self.client.stop_notify(NOTIFY_UUID)
                await self.client.disconnect()
        except Exception:
            pass

    async def send(self, cmd: int, payload: bytes = b"") -> list:
        self._rx.clear()
        self._notify_event.clear()
        await self.client.write_gatt_char(WRITE_UUID, build_pkt(cmd, payload), response=False)
        packets = []
        loop = asyncio.get_event_loop()
        deadline = loop.time() + 4.0
        while loop.time() < deadline:
            try:
                await asyncio.wait_for(self._notify_event.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                if packets:
                    break
                continue
            self._notify_event.clear()
            while self._rx:
                packets.append(self._rx.pop(0))
            deadline = loop.time() + 1.5
        # Record raw bytes so we can verify/repair decoding without re-syncing.
        self.debug.append(f"cmd 0x{cmd:02x} payload={list(payload)}")
        for p in packets:
            self.debug.append(f"  <- 0x{p['cmd']:02x}  raw={p['raw'].hex() if 'raw' in p else ''}  payload={list(p['payload'])}")
        return packets

    async def read_battery(self) -> int:
        try:
            raw = await self.client.read_gatt_char(BATT_CHAR)
            return int(raw[0]) if raw else -1
        except Exception:
            return -1

    async def get_today_live(self):
        """Today's in-progress totals from the real-time step characteristic
        (fee1). The history command only returns completed past days, so this
        is the only source for 'today'."""
        try:
            raw = bytes(await self.client.read_gatt_char(STEPS_UUID))
        except Exception:
            return None
        self.debug.append(f"fee1 live raw={raw.hex()} bytes={list(raw)}")
        if len(raw) < 2:
            return None
        le = lambda a, n: int.from_bytes(raw[a:a + n], "little") if len(raw) >= a + n else 0
        # Observed Moyoung fee1 layout: steps(3) + distance_m(3) + calories(2), LE.
        steps = le(0, 3)
        distance_m = le(3, 3)
        calories = le(6, 2)
        if steps > 200000:
            return None
        return {
            "date": date.today().isoformat(),
            "steps": steps,
            "calories_kcal": calories,
            "distance_m": distance_m,
        }

    async def sync_time(self):
        # The watch applies the time but sends no acknowledgement packet,
        # so success = the write went through without error.
        await self.send(CMD_SYNC_TIME, _time_payload())
        return True

    async def get_steps_day(self, days_ago: int):
        pkts = await self.send(CMD_SYNC_STEPS, bytes([days_ago]))
        step_row = None
        for p in pkts:
            if p["cmd"] != CMD_SYNC_STEPS:
                continue
            pay = p["payload"]
            # Two packet shapes come back on the 0x33 channel:
            #   * 10 bytes  -> a day's step summary (index + 9 data bytes)
            #   * longer    -> a night's sleep log: index + (stage,hour,min) triples
            # Da Fit reads sleep from this same log (the dedicated 0x32 command is
            # empty on this firmware), so we decode both here.
            if len(pay) == 10:
                body = pay[1:]
                le = lambda off, n: int.from_bytes(bytes(body[off:off + n]), "little")
                steps = le(0, 3)
                if steps > 200000:          # implausible -> bad read, skip
                    continue
                step_row = {
                    "date": (date.today() - timedelta(days=days_ago)).isoformat(),
                    "steps": steps,
                    "distance_m": le(3, 3),
                    "calories_kcal": le(6, 2),
                }
            elif len(pay) >= 7 and (len(pay) - 1) % 3 == 0:
                night = self._parse_sleep_log(list(pay))
                if night:
                    self.sleep_logs.append(night)
        return step_row

    # Sleep-stage codes seen in the 0x33 detail log. deep/rem are a best guess
    # from the data; flip these two if Da Fit disagrees — it's a one-line change.
    SLEEP_STAGE = {0: "awake", 1: "light", 2: "deep", 3: "rem"}

    @classmethod
    def _parse_sleep_log(cls, pay):
        """Decode one night from a 0x33 detail packet.

        Layout: byte 0 = record index, then repeating (stage, hour, minute)
        triples marking each stage change. The clock wraps once past midnight.
        Returns stage totals in minutes, or None if it isn't a usable night.
        """
        body = pay[1:]
        pts = []
        for i in range(0, len(body) - 2, 3):
            stg, hh, mm = body[i], body[i + 1], body[i + 2]
            if stg not in cls.SLEEP_STAGE or hh > 23 or mm > 59:
                break
            pts.append((stg, hh, mm))
        if len(pts) < 3:
            return None
        # Absolute minutes, adding a day the first time the clock jumps backwards.
        absm, base, prev = [], 0, None
        for stg, hh, mm in pts:
            t = hh * 60 + mm
            if prev is not None and t < prev - 60:
                base += 1440
            prev = t
            absm.append((stg, t + base))
        totals = {"awake": 0, "light": 0, "deep": 0, "rem": 0}
        segs = []
        for j in range(len(absm) - 1):
            stg, t0 = absm[j]
            _, t1 = absm[j + 1]
            dur = max(0, t1 - t0)
            name = cls.SLEEP_STAGE[stg]
            totals[name] += dur
            if dur:
                segs.append({"stage": name, "minutes": dur})
        total = totals["light"] + totals["deep"] + totals["rem"]
        if total <= 0 or total > 20 * 60:
            return None
        return {
            "total_min": total,
            "deep_min": totals["deep"],
            "light_min": totals["light"],
            "rem_min": totals["rem"],
            "awake_min": totals["awake"],
            "segments": segs,
        }

    async def _get_steps_day_old(self, days_ago: int):
        pkts = await self.send(CMD_SYNC_STEPS, bytes([days_ago]))
        for p in pkts:
            if p["cmd"] != CMD_SYNC_STEPS:
                continue
            pay = p["payload"]
            # Byte 0 is the day index the watch echoes back (1,2,3…), NOT steps.
            # The real counters follow it, little-endian.
            body = pay[1:]

            def le(off: int, n: int) -> int:
                return int.from_bytes(body[off:off + n], "little") if len(body) >= off + n else 0

            return {
                "date": (date.today() - timedelta(days=days_ago)).isoformat(),
                "steps": le(0, 3),          # bytes 1-3
                "calories_kcal": le(3, 2),  # bytes 4-5
                "distance_m": le(5, 3),     # bytes 6-8
            }
        return None

    async def get_bg_hr(self) -> list:
        pkts = await self.send(CMD_BG_HR_5MIN)
        rows = []
        for p in pkts:
            if p["cmd"] != CMD_BG_HR_5MIN:
                continue
            pay = p["payload"]
            i = 0
            while i + 6 < len(pay):
                yr = (pay[i] << 8) | pay[i+1]; mo = pay[i+2]; dy = pay[i+3]
                hh = pay[i+4]; mm = pay[i+5]; bpm = pay[i+6]
                i += 7
                if bpm in (0, 0xFF):
                    continue
                try:
                    ts = datetime(yr, mo, dy, hh, mm).isoformat(sep=" ")
                except ValueError:
                    continue
                rows.append({"timestamp": ts, "hr_bpm": bpm, "type": "background"})
        return rows

    async def get_last_workout_hr(self) -> list:
        pkts = await self.send(CMD_LAST_WO_HR)
        rows = []
        for p in pkts:
            if p["cmd"] != CMD_LAST_WO_HR or len(p["payload"]) <= 5:
                continue
            pay = p["payload"]
            # Layout (confirmed from real data):
            #   byte 0      : flag
            #   byte 1      : start-minute marker
            #   byte 2      : month
            #   bytes 3-4   : year (little-endian, e.g. ea 07 = 2026)
            #   bytes 5..   : one heart-rate sample per minute of the workout
            mo = pay[2]
            yr = pay[3] | (pay[4] << 8)
            samples = [b for b in pay[5:] if 30 <= b <= 220]   # skip padding/0/0xFF
            n = len(samples)
            # The compact header doesn't carry the exact clock time, so anchor
            # the trace to the current sync time (samples ~1 min apart).
            base = datetime.now()
            for i, bpm in enumerate(samples):
                ts = (base - timedelta(minutes=(n - 1 - i))).isoformat(sep=" ", timespec="seconds")
                rows.append({"timestamp": ts, "hr_bpm": int(bpm), "type": "workout"})
        return rows

    async def buzz(self):
        await self.send(CMD_BUZZ)

    async def set_alarms(self, alarms):
        """EXPERIMENTAL: send alarms to the watch (command 0x11 is the documented
        'set alarms', but the exact payload layout isn't published, so this is a
        best-effort attempt). Safe: it only writes a settings command the watch
        expects — worst case the watch ignores it. Logs the reply."""
        body = bytearray([len(alarms) & 0xFF])
        for a in alarms:
            body += bytes([
                1 if a.get("on") else 0,
                int(a.get("repeat", 0)) & 0x7F,     # weekday bitmask (Mon..Sun)
                int(a.get("hour", 7)) & 0x1F,
                int(a.get("minute", 0)) & 0x3F,
            ])
        pkts = await self.send(CMD_SET_ALARM, bytes(body))
        self.debug.append(f"set-alarm sent payload={list(body)}")
        for p in pkts:
            self.debug.append(f"set-alarm <- 0x{p['cmd']:02x} raw={p['raw'].hex()}")
        return pkts

    async def read_workout_list(self):
        """SAFE read-only request for saved workout sessions (0xB2 sub-cmd 0x00).
        Logs the raw reply so the session format can be decoded later."""
        try:
            pkts = await self.send(CMD_WORKOUT_LIST, bytes([0x00]))
        except Exception as e:
            self.debug.append(f"workout-list error: {e}")
            return []
        if not pkts:
            self.debug.append("workout-list: no reply (watch may not support it)")
        for p in pkts:
            self.debug.append(f"workout-list <- 0x{p['cmd']:02x} raw={p['raw'].hex()}")
        return pkts


# ── CSV helpers ─────────────────────────────────────────────────────────────

def _load_keys(path, key):
    if not os.path.exists(path):
        return set()
    try:
        with open(path, newline="") as f:
            return {r[key] for r in csv.DictReader(f) if key in r}
    except OSError:
        return set()


def _append(path, rows, fields):
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def _to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


WORKOUT_FIELDS = ["when", "sig", "type", "icon", "duration_min",
                  "avg_hr", "max_hr", "steps", "distance_km", "calories"]


def _save_workout(hr_rows):
    """Build one workout session card from the last-workout HR trace and store it
    (deduped by a signature of the HR sequence, so re-syncing won't duplicate)."""
    bpms = [r["hr_bpm"] for r in hr_rows if r.get("hr_bpm")]
    if len(bpms) < 2:
        return False
    sig = hashlib.md5(",".join(map(str, bpms)).encode()).hexdigest()[:12]
    if sig in _load_keys(WORKOUT_CSV, "sig"):
        return False
    rec = {
        "when": hr_rows[0]["timestamp"],
        "sig": sig,
        "type": "Workout",
        "icon": "run",
        "duration_min": len(bpms),
        "avg_hr": round(sum(bpms) / len(bpms)),
        "max_hr": max(bpms),
        "steps": "",
        "distance_km": "",
        "calories": "",
    }
    _append(WORKOUT_CSV, [rec], WORKOUT_FIELDS)
    return True


SLEEP_FIELDS = ["date", "total_min", "deep_min", "light_min", "rem_min", "awake_min"]


def _upsert_sleep(path, rows_by_date):
    """Merge nights into the sleep CSV keyed by date; keep the richer record
    (more total minutes) so a partial read never clobbers a full night."""
    merged = {}
    if os.path.exists(path):
        try:
            with open(path, newline="") as f:
                for r in csv.DictReader(f):
                    if r.get("date"):
                        merged[r["date"]] = r
        except OSError:
            pass
    for d, row in rows_by_date.items():
        nt = _to_int(row.get("total_min"))
        if nt <= 0:
            continue
        old = merged.get(d)
        ot = _to_int(old.get("total_min")) if old else -1
        if old is None or nt >= ot:
            merged[d] = row
    ordered = sorted(merged.values(), key=lambda r: r.get("date", ""), reverse=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SLEEP_FIELDS)
        w.writeheader()
        for r in ordered:
            w.writerow({k: r.get(k, 0) for k in SLEEP_FIELDS})


def _upsert_daily(path, rows_by_date):
    """Merge day rows into the CSV keyed by date; keep the higher step count so
    a transient 0 never overwrites a real value. Rewrites the file, newest first."""
    fields = ["date", "steps", "calories_kcal", "distance_m"]
    merged = {}
    if os.path.exists(path):
        try:
            with open(path, newline="") as f:
                for r in csv.DictReader(f):
                    if r.get("date"):
                        merged[r["date"]] = r
        except OSError:
            pass
    CAP = 200000
    for d, row in rows_by_date.items():
        ns = _to_int(row.get("steps"))
        if ns <= 0 or ns > CAP:          # skip empty / garbage reads
            continue
        old = merged.get(d)
        os_ = _to_int(old.get("steps")) if old else -1
        # take the new value if there's no old, the old was garbage, or it grew
        if old is None or os_ > CAP or ns >= os_:
            merged[d] = row
    ordered = sorted(merged.values(), key=lambda r: r.get("date", ""), reverse=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in ordered:
            if _to_int(r.get("steps")) > CAP:   # drop any leftover garbage rows
                continue
            w.writerow({k: r.get(k, 0) for k in fields})


# ── Driven by the app (progress: callback(pct:int, label:str)) ───────────────

async def sync_all(progress=lambda p, l: None, days: int = 7) -> dict:
    watch = WatchSync()
    result = {"steps_days": 0, "hr_samples": 0, "battery": -1}
    try:
        progress(6, "Searching for watch…")
        await watch.connect(on_status=lambda s: progress(10, s))
        progress(22, "Connected")

        progress(28, "Setting the time…")
        await watch.sync_time()

        # Steps — completed past days (history) + today (live counter).
        rows_by_date = {}
        for i in range(1, days):   # i=0 is today; history returns 0 for it
            progress(30 + int(i / days * 22), "Reading steps…")
            row = await watch.get_steps_day(i)
            if row:
                rows_by_date[row["date"]] = row
        progress(54, "Reading today's steps…")
        today = await watch.get_today_live()
        if today:
            rows_by_date[today["date"]] = today
        if rows_by_date:
            _upsert_daily(DAILY_CSV, rows_by_date)
        result["steps_days"] = len(rows_by_date)

        # Sleep — the nights were decoded from the 0x33 detail packets during the
        # step loop above (watch.sleep_logs). They carry stage totals but no date,
        # so anchor them to the most recent nights, newest first (lower record
        # index = more recent), matching what Da Fit shows.
        progress(60, "Reading sleep…")
        sleep_by_date = {}
        for k, night in enumerate(watch.sleep_logs):
            d = (date.today() - timedelta(days=k + 1)).isoformat()
            night = dict(night, date=d)
            sleep_by_date[d] = night
        if sleep_by_date:
            _upsert_sleep(SLEEP_CSV, sleep_by_date)
        result["sleep_nights"] = len(sleep_by_date)

        # Heart rate — background + last workout
        progress(66, "Reading heart rate…")
        existing_hr = _load_keys(HR_CSV, "timestamp")
        bg = await watch.get_bg_hr()
        progress(82, "Reading workout heart rate…")
        wo = await watch.get_last_workout_hr()
        hr = bg + wo
        new_hr = [r for r in hr if r["timestamp"] not in existing_hr]
        if new_hr:
            _append(HR_CSV, new_hr, ["timestamp", "hr_bpm", "type"])
        result["hr_samples"] = len(new_hr)

        # Save the last workout as a session card (duration + HR from its trace).
        progress(88, "Saving workout…")
        if _save_workout(wo):
            result["workout_saved"] = True

        # Read-only probe of the documented workout-session list (logs raw bytes
        # so real sessions like football can be decoded next).
        progress(90, "Reading workouts…")
        await watch.read_workout_list()

        progress(92, "Reading battery…")
        result["battery"] = await watch.read_battery()

        progress(100, "Done")
        return result
    finally:
        await watch.disconnect()
        try:
            dbg = os.path.join(engine.DATA_DIR, "watch_debug.txt")
            with open(dbg, "w", encoding="utf-8") as f:
                f.write("\n".join(watch.debug))
        except OSError:
            pass


async def scan_watches(timeout: float = 8.0) -> list:
    """Scan for nearby Bluetooth LE devices so the user can pick their watch.

    Returns a list of {address, name, rssi, likely} sorted strongest-signal
    first. 'likely' flags devices whose advertised name looks like a watch
    (Moyoung/Da Fit watches often advertise a model-ish name). Read-only — it
    just listens for advertisements and connects to nothing.
    """
    found = {}
    try:
        devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    except Exception as e:
        raise ConnectionError(f"Bluetooth scan failed: {e}")
    HINTS = ("moy", "watch", "band", "fit", "zero", "fire", "boltt", "smart")
    for addr, (dev, adv) in devices.items():
        name = (getattr(adv, "local_name", None) or getattr(dev, "name", None) or "").strip()
        if not name:
            continue                      # unnamed noise — skip
        rssi = getattr(adv, "rssi", None)
        low = name.lower()
        found[addr] = {
            "address": addr,
            "name": name,
            "rssi": rssi if rssi is not None else -999,
            "likely": any(h in low for h in HINTS),
        }
    out = sorted(found.values(), key=lambda d: (not d["likely"], -d["rssi"]))
    return out


async def quick_connect() -> dict:
    """Connect, read battery, disconnect — used by the Connect button."""
    watch = WatchSync()
    try:
        await watch.connect()
        batt = await watch.read_battery()
        return {"ok": True, "battery": batt}
    finally:
        await watch.disconnect()


async def do_set_alarms(alarms) -> dict:
    """Connect and attempt to push alarms to the watch (experimental)."""
    watch = WatchSync()
    try:
        await watch.connect()
        pkts = await watch.set_alarms(alarms)
        ok = any(p["cmd"] == CMD_SET_ALARM for p in pkts)
        return {"ok": True, "acked": ok,
                "message": ("Alarms sent — check the watch's alarm list." if ok
                            else "Sent, but the watch didn't confirm. Saved in the app.")}
    finally:
        await watch.disconnect()


async def do_action(name: str) -> dict:
    watch = WatchSync()
    try:
        await watch.connect()
        if name == "buzz":
            await watch.buzz()
            return {"ok": True, "message": "Watch buzzed."}
        if name == "set_time":
            ok = await watch.sync_time()
            return {"ok": ok, "message": "Time synced." if ok else "No response from watch."}
        return {"ok": False, "message": f"'{name}' isn't available on this watch yet."}
    finally:
        await watch.disconnect()
