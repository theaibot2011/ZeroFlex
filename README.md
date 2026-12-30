# Zero Flex — Desktop Companion

A Windows desktop companion app for the **Zero Lifestyle "Zero Flex"** smartwatch
(Moyoung / Da Fit platform, firmware `MOY-LDB3`), built to work **over Bluetooth LE
with no phone**. It pulls your health data off the watch and lets you design and
upload custom watch faces straight from your PC.

Built with Python + [pywebview](https://pywebview.flowrl.com/) (an HTML/JS UI in a
native window) and [bleak](https://github.com/hbldh/bleak) for Bluetooth LE.

> **Safety note:** this app only ever **reads** data and sends a small set of
> documented, safe Moyoung commands (time sync, read history, buzz, face upload to
> the custom slots). It **never flashes firmware** and never writes settings that
> could brick the watch.

## Features

- **Dashboard** — today's steps, calories, distance, heart rate, and activity rings.
- **Steps** — daily/weekly totals, goal progress, and a monthly goal tracker.
- **Heart rate** — background HR trace, zones, and per-day resting/average.
- **Sleep** — deep / light / REM / awake breakdown per night and a weekly chart,
  decoded from the watch's own activity log (the dedicated sleep command is empty
  on this firmware, so sleep is read from the `0x33` detail packets — the same way
  the Da Fit app does it).
- **Workouts** — saved sessions with duration and heart-rate summary.
- **Watch Faces** — a full face builder (backgrounds, clock layout, digit style,
  colour, darken) that renders a Type-C face binary and uploads it to the watch's
  custom face slots over BLE. Supports two custom slots.
- **Demo mode** — realistic sample data so the UI is explorable without a watch.

## The Moyoung BLE protocol (what was reverse-engineered)

Frames are `FE EA <size_hi> <size_lo> <cmd> <payload…>`. Service `0xFEEA`:

| Char / cmd | Meaning |
|---|---|
| `0xFEE1` | live step counter (read) |
| `0xFEE2` | command write |
| `0xFEE3` | notifications |
| `0x31` | set time (Unix epoch BE + timezone byte) |
| `0x33` | step history **and** sleep detail log |
| `0x34` / `0x35` | workout / background heart rate |
| `0x61` | buzz |
| `0x74` / `0x6E` | custom face-upload slots |

Sleep is encoded inside the `0x33` detail packets as `(stage, hour, minute)`
transitions across the night (`stage`: 0 = awake, 1 = light, 2 = deep, 3 = REM).

## Setup

```bash
pip install -r requirements.txt
python app/app.py
```

Requires Windows 10/11 with Bluetooth LE. The UI uses the Edge WebView2 runtime
(bundled with current Windows).

### Using it with YOUR watch

No file editing needed — pick your watch inside the app:

1. Launch the app, go to **Settings → Your watch**.
2. Tap **Scan**. Nearby Bluetooth devices appear (likely watches are flagged).
3. Click yours to select it — the address is saved to your local settings.
   (Or paste the MAC directly into the field and hit **Save**.)

Settings also lists the **supported watch models**. Any Moyoung / Da Fit
platform watch that advertises `MOYOUNG-V2` should work.

## Data & privacy

Your synced data is written to CSV/JSON files **next to the app** and is **not**
part of this repository (see `.gitignore`). Nothing is sent anywhere online.

## Project layout

```
app/
  app.py           # pywebview entry point + JS↔Python API
  engine.py        # data layer (CSV readers, demo data, dashboard rollups)
  bleak_sync.py    # BLE sync engine (steps, HR, sleep, time, battery)
  face_pack.py     # Type-C watch-face binary builder
  face_studio.py   # face builder presets, backgrounds, rendering
  face_ble.py      # watch-face upload over BLE
  slotfind.py      # safe custom-slot finder
  make_icon.py     # app icon generator
  web/             # HTML/CSS/JS UI
  faces/           # face background & digit assets
```

## Disclaimer

Not affiliated with Zero Lifestyle, Moyoung, or Da Fit. Built by reverse-engineering
the BLE protocol for personal use. Use at your own risk.
