"""
app.py — desktop shell for the Zero Flex watch app.

Runs a local Python backend and shows an HTML/CSS/JS front end in a
native window via pywebview. The watch sync code stays the "engine";
this file is just the bridge + window.

Demo mode  -> sample data (sync is simulated).
Live mode  -> real BLE sync via bleak_sync (connect, pull, write CSV).
"""

import asyncio
import base64
import os
import sys
import threading
import time

import webview

import engine

try:
    import bleak_sync
    BLE_OK = True
except Exception as _e:          # bleak missing / blocked
    bleak_sync = None
    BLE_OK = False
    _BLE_ERR = str(_e)

try:
    import face_studio
    import face_ble
    FACE_OK = True
except Exception as _e:          # Pillow missing / asset issue
    face_studio = face_ble = None
    FACE_OK = False


def _web_dir() -> str:
    # Works both in dev and inside a PyInstaller one-file build.
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "web")


class Api:
    """Everything the JavaScript front end can call."""

    def __init__(self):
        self._settings = engine.load_settings()
        self._demo = bool(self._settings.get("demo_mode", True))
        self._sync = {"active": False, "pct": 0, "label": "", "done": False,
                      "error": ""}
        self._lock = threading.Lock()
        self._connected = False      # live BLE connection confirmed this session
        self._battery = -1
        self._face = {"active": False, "pct": 0, "label": "", "done": False, "error": ""}

    # -- mode ----------------------------------------------------------------
    def get_mode(self):
        return "demo" if self._demo else "real"

    def set_demo(self, demo: bool):
        self._demo = bool(demo)
        engine.save_settings({"demo_mode": self._demo})
        return self._snapshot()

    # -- data ----------------------------------------------------------------
    def snapshot(self):
        return self._snapshot()

    def _snapshot(self):
        snap = engine.full_snapshot(self._demo, connected=self._connected)
        # In live mode, surface the battery we last read over BLE.
        if not self._demo and self._battery >= 0:
            snap["device"]["battery"] = self._battery
        return snap

    def get_settings(self):
        return engine.load_settings()

    def save_settings(self, patch):
        self._settings = engine.save_settings(patch)
        if "demo_mode" in (patch or {}):
            self._demo = bool(patch["demo_mode"])
        return self._settings

    # -- sync (non-blocking) -------------------------------------------------
    def start_sync(self):
        with self._lock:
            if self._sync["active"]:
                return self._sync
            self._sync = {"active": True, "pct": 0, "label": "Starting…",
                          "done": False, "error": ""}
        t = threading.Thread(target=self._run_sync, daemon=True)
        t.start()
        return {"active": True}

    def sync_status(self):
        with self._lock:
            return dict(self._sync)

    def _set_sync(self, **kw):
        with self._lock:
            self._sync.update(kw)

    def _run_sync(self):
        if self._demo:
            self._run_demo_sync()
        else:
            self._run_real_sync()

    def _run_demo_sync(self):
        steps = [
            (8,  "Searching for watch…"),
            (22, "Connecting…"),
            (40, "Reading steps…"),
            (62, "Reading heart rate…"),
            (82, "Reading workouts…"),
            (100, "Done"),
        ]
        for pct, label in steps:
            time.sleep(0.6)
            self._set_sync(pct=pct, label=label)
        time.sleep(0.3)
        self._set_sync(active=False, done=True, label="Done")

    def _run_real_sync(self):
        if not BLE_OK:
            self._set_sync(active=False, done=True,
                           error="Bluetooth support isn't available on this PC.")
            return

        def progress(pct, label):
            self._set_sync(pct=pct, label=label)

        try:
            result = asyncio.run(bleak_sync.sync_all(progress))
            self._connected = True
            if result.get("battery", -1) >= 0:
                self._battery = result["battery"]
            note = (f"Saved {result.get('steps_days', 0)} day(s) of steps, "
                    f"{result.get('hr_samples', 0)} heart-rate points.")
            self._set_sync(active=False, done=True, label=note)
        except Exception as e:
            self._connected = False
            self._set_sync(active=False, done=True, error=str(e))

    # -- watch selection -----------------------------------------------------
    def scan_watches(self):
        """Scan for nearby BLE devices so the user can pick their watch."""
        if not BLE_OK:
            return {"ok": False, "message": "Bluetooth support isn't available on this PC."}
        try:
            devices = asyncio.run(bleak_sync.scan_watches())
            return {"ok": True, "devices": devices}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def set_watch(self, mac, model=""):
        """Save the chosen watch address (and optional label)."""
        mac = (mac or "").strip()
        self._settings = engine.save_settings({"watch_mac": mac, "watch_model": model or ""})
        self._connected = False
        self._battery = -1
        return {"ok": True, "settings": self._settings}

    # -- controls ------------------------------------------------------------
    def connect(self):
        if self._demo:
            return {"ok": True, "status": "demo"}
        if not BLE_OK:
            return {"ok": False, "status": "offline",
                    "message": "Bluetooth support isn't available on this PC."}
        try:
            r = asyncio.run(bleak_sync.quick_connect())
            self._connected = True
            if r.get("battery", -1) >= 0:
                self._battery = r["battery"]
            return {"ok": True, "status": "connected", "battery": self._battery}
        except Exception as e:
            self._connected = False
            return {"ok": False, "status": "offline", "message": str(e)}

    def buzz(self):
        return self.action("buzz")

    def set_time(self):
        return self.action("set_time")

    def action(self, name):
        labels = {
            "buzz": "Watch is buzzing — look at your wrist",
            "set_time": "Time synced with this PC",
        }
        if self._demo:
            time.sleep(0.3)
            return {"ok": True, "message": "Demo: " + labels.get(name, name) + "."}
        if not BLE_OK:
            return {"ok": False, "message": "Bluetooth support isn't available on this PC."}
        if name in ("buzz", "set_time"):
            try:
                r = asyncio.run(bleak_sync.do_action(name))
                if r.get("ok") and name in labels:
                    r["message"] = labels[name]
                return r
            except Exception as e:
                return {"ok": False, "message": str(e)}
        return {"ok": False, "message": f"'{name}' isn't available on this watch."}

    # -- watch-face photo ----------------------------------------------------
    def pick_watch_photo(self):
        """Open a file dialog, return the chosen image as a data-URL, and save it."""
        try:
            win = webview.windows[0]
            types = ('Image files (*.png;*.jpg;*.jpeg;*.webp;*.bmp)',)
            result = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                                            file_types=types)
        except Exception as e:
            return {"ok": False, "message": str(e)}
        if not result:
            return {"ok": False, "cancelled": True}
        path = result[0] if isinstance(result, (list, tuple)) else result
        try:
            with open(path, "rb") as f:
                raw = f.read()
            if len(raw) > 8 * 1024 * 1024:
                return {"ok": False, "message": "Image is too large (max 8 MB)."}
            ext = os.path.splitext(path)[1].lower().lstrip(".")
            mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png",
                    "webp": "webp", "bmp": "bmp"}.get(ext, "png")
            data_url = f"data:image/{mime};base64," + base64.b64encode(raw).decode()
        except OSError as e:
            return {"ok": False, "message": str(e)}
        engine.save_settings({"watch_photo": data_url, "watch_face": "photo"})
        return {"ok": True, "photo": data_url}

    # -- export --------------------------------------------------------------
    def export_csv(self):
        folder = engine.DATA_DIR
        try:
            if sys.platform == "win32":
                os.startfile(folder)  # opens Explorer at the data folder
            return {"ok": True, "path": folder}
        except OSError as e:
            return {"ok": False, "path": folder, "message": str(e)}

    # -- alarms (experimental) -----------------------------------------------
    def get_alarms(self):
        return engine.load_settings().get("alarms", [])

    def save_alarms(self, alarms):
        self._settings = engine.save_settings({"alarms": alarms or []})
        return {"ok": True}

    def send_alarms(self, alarms):
        self._settings = engine.save_settings({"alarms": alarms or []})
        if self._demo:
            return {"ok": True, "message": "Demo: alarms saved (would send to the watch)."}
        if not BLE_OK:
            return {"ok": False, "message": "Bluetooth support isn't available on this PC."}
        try:
            return asyncio.run(bleak_sync.do_set_alarms(alarms or []))
        except Exception as e:
            return {"ok": False, "message": str(e)}

    # -- watch faces ---------------------------------------------------------
    def faces_list(self):
        if not FACE_OK:
            return []
        try:
            photo = face_studio.USER_PHOTO
            return face_studio.list_presets(photo if os.path.exists(photo) else None)
        except Exception:
            return []

    def face_preview(self, pid):
        if not FACE_OK:
            return {"ok": False, "message": "Face tools unavailable."}
        try:
            photo = face_studio.USER_PHOTO if pid == "your_photo" else None
            return {"ok": True, "preview": face_studio.preview_dataurl(pid, "1009", photo)}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def face_pick_photo(self):
        """Pick an image to use as a watch-face background."""
        if not FACE_OK:
            return {"ok": False, "message": "Face tools unavailable."}
        try:
            win = webview.windows[0]
            types = ('Image files (*.png;*.jpg;*.jpeg;*.webp;*.bmp)',)
            res = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=types)
        except Exception as e:
            return {"ok": False, "message": str(e)}
        if not res:
            return {"ok": False, "cancelled": True}
        path = res[0] if isinstance(res, (list, tuple)) else res
        try:
            face_studio.save_user_photo(path)
            return {"ok": True, "preview": face_studio.preview_dataurl("your_photo")}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    # -- custom face builder -------------------------------------------------
    def faces_backgrounds(self):
        if not FACE_OK:
            return []
        try:
            return face_studio.list_backgrounds()
        except Exception:
            return []

    def face_custom_preview(self, opts):
        if not FACE_OK:
            return {"ok": False}
        try:
            return {"ok": True, "preview": face_studio.custom_preview(opts or {})}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def start_custom_upload(self, opts):
        with self._lock:
            if self._face["active"]:
                return self._face
            self._face = {"active": True, "pct": 0, "label": "Starting…", "done": False, "error": ""}
        threading.Thread(target=self._run_custom_upload, args=(opts or {},), daemon=True).start()
        return {"active": True}

    def _run_custom_upload(self, opts):
        if self._demo:
            for pct, label in [(12, "Building face…"), (45, "Sending…"), (80, "Sending…"), (100, "Done")]:
                time.sleep(0.5)
                self._set_face(pct=pct, label=label)
            self._set_face(active=False, done=True, label="Demo: face would be sent to the watch.")
            return
        if not FACE_OK or not BLE_OK:
            self._set_face(active=False, done=True, error="Bluetooth/face tools aren't available.")
            return
        try:
            self._set_face(pct=6, label="Building face…")
            out = os.path.join(engine.DATA_DIR, "_face_upload.bin")
            face_studio.build_custom_bin(opts, out)

            def prog(p, l):
                self._set_face(pct=p, label=l)

            slot = opts.get("slot", "a")
            asyncio.run(face_ble.upload_bin(out, prog, activate=True, slot=slot))
            self._connected = True
            try:
                img = face_studio.custom_preview(opts)
                if slot != "b":          # slot b isn't the active face
                    self._settings = engine.save_settings({"active_face_img": img})
            except Exception:
                pass
            msg = ("Face 2 saved ✓ — long-press the watch and swipe to it."
                   if slot == "b" else "Face sent to your watch ✓")
            self._set_face(active=False, done=True, label=msg)
        except Exception as e:
            self._set_face(active=False, done=True, error=str(e))

    def _set_face(self, **kw):
        with self._lock:
            self._face.update(kw)

    def face_status(self):
        with self._lock:
            return dict(self._face)

    def start_face_upload(self, pid):
        with self._lock:
            if self._face["active"]:
                return self._face
            self._face = {"active": True, "pct": 0, "label": "Starting…", "done": False, "error": ""}
        threading.Thread(target=self._run_face_upload, args=(pid,), daemon=True).start()
        return {"active": True}

    def _run_face_upload(self, pid):
        if self._demo:
            for pct, label in [(10, "Building face…"), (35, "Sending…"), (70, "Sending…"),
                               (95, "Applying…"), (100, "Done")]:
                time.sleep(0.5)
                self._set_face(pct=pct, label=label)
            self._set_face(active=False, done=True, label="Demo: face would be sent to the watch.")
            return
        if not FACE_OK:
            self._set_face(active=False, done=True, error="Face tools aren't available on this PC.")
            return
        if not BLE_OK:
            self._set_face(active=False, done=True, error="Bluetooth support isn't available on this PC.")
            return
        try:
            self._set_face(pct=6, label="Building face…")
            out = os.path.join(engine.DATA_DIR, "_face_upload.bin")
            photo = face_studio.USER_PHOTO if pid == "your_photo" else None
            face_studio.build_bin(pid, out, photo)

            def prog(p, l):
                self._set_face(pct=p, label=l)

            asyncio.run(face_ble.upload_bin(out, prog, activate=True))
            self._connected = True
            # Remember what we put on the watch so Home can mirror it.
            try:
                photo2 = face_studio.USER_PHOTO if pid == "your_photo" else None
                img = face_studio.preview_dataurl(pid, "1009", photo2)
                self._settings = engine.save_settings(
                    {"active_face_img": img, "active_face_id": pid, "watch_face": "sent"})
            except Exception:
                pass
            self._set_face(active=False, done=True, label="Face sent to your watch ✓")
        except Exception as e:
            self._set_face(active=False, done=True, error=str(e))


def main():
    api = Api()
    win = webview.create_window(
        title="Zero Flex",
        url=os.path.join(_web_dir(), "index.html"),
        js_api=api,
        width=1180,
        height=820,
        min_size=(420, 640),
        background_color="#0a0a0f",
        resizable=True,
    )
    # EdgeChromium (WebView2) ships on Windows 11 -> modern CSS works.
    webview.start(gui="edgechromium")


if __name__ == "__main__":
    main()
