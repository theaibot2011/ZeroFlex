"""
face_ble.py — upload a custom watch-face .bin to the watch over BLE.

Implements the MoYoung/Da Fit face-upload protocol. Writes only to the custom
face slot; never touches firmware. Verifies the watch reports MOYOUNG-V2 first.
Driven with a progress callback so the app can show a bar.
"""
import asyncio
import struct

from bleak import BleakClient, BleakScanner

import engine


def _watch_mac() -> str:
    """The watch address the user picked in Settings."""
    try:
        return (engine.load_settings().get("watch_mac") or "").strip()
    except Exception:
        return ""


CU_SEND   = "0000fee2-0000-1000-8000-00805f9b34fb"
CU_FILE   = "0000fee6-0000-1000-8000-00805f9b34fb"
CU_NOTIFY = "0000fee3-0000-1000-8000-00805f9b34fb"
CU_MANUF  = "00002a29-0000-1000-8000-00805f9b34fb"
CHUNK = 244

START    = bytes([0xFE, 0xEA, 0x20, 0x09, 0x74])
READYHDR = bytes([0xFE, 0xEA, 0x20, 0x07, 0x74])
DONEHDR  = bytes([0xFE, 0xEA, 0x20, 0x09, 0x74])
FINALIZE = bytes([0xFE, 0xEA, 0x20, 0x09, 0x74, 0x00, 0x00, 0x00, 0x00])
ACTIVATE = bytes([0xFE, 0xEA, 0x20, 0x06, 0x19, 0x0D])
SWITCH_B = bytes([0xFE, 0xEA, 0x20, 0x06, 0x19, 0x01])


# Two custom face slots the watch exposes: slot "a" = file 0x74 (face #13),
# slot "b" = file 0x6e (face #6). Uploading to different slots keeps both faces.
# slot "a" = file 0x74, auto-switches to face #13 (our Apple Peach slot).
# slot "b" = file 0x6e (confirmed custom slot) — face number for auto-switch is
# unknown on this watch, so face_num is None and the user swipes to it manually.
SLOTS = {"a": (0x74, 0x0D), "b": (0x6E, None)}


async def upload_bin(path, progress=lambda p, l: None, activate=True, slot="a", ready_timeout=15.0):
    if isinstance(slot, int):
        file_byte, face_num = slot & 0xFF, None
    else:
        file_byte, face_num = SLOTS.get(slot, SLOTS["a"])
    start    = bytes([0xFE, 0xEA, 0x20, 0x09, file_byte])
    readyhdr = bytes([0xFE, 0xEA, 0x20, 0x07, file_byte])
    donehdr  = bytes([0xFE, 0xEA, 0x20, 0x09, file_byte])
    finalize = bytes([0xFE, 0xEA, 0x20, 0x09, file_byte, 0x00, 0x00, 0x00, 0x00])

    with open(path, "rb") as f:
        data = f.read()
    fsize = len(data)
    total_chunks = max(1, (fsize + CHUNK - 1) // CHUNK)

    q = asyncio.Queue()

    def on_notify(_h, d):
        q.put_nowait(bytes(d))

    mac = _watch_mac()
    if not mac:
        raise ConnectionError(
            "No watch selected yet. Open Settings → Your watch, tap Scan, "
            "and pick your watch from the list."
        )
    progress(4, "Searching for watch…")
    dev = None
    for attempt in range(1, 4):
        dev = await BleakScanner.find_device_by_address(mac, timeout=20.0)
        if dev:
            break
        await asyncio.sleep(3)
    if not dev:
        raise ConnectionError("Can't find your watch. Wake it and keep it close.")

    client = BleakClient(dev)
    await client.connect()
    try:
        progress(10, "Connected")
        manuf = (await client.read_gatt_char(CU_MANUF)).decode("utf-8", "ignore").upper()
        if "MOYOUNG" not in manuf:
            raise RuntimeError("This doesn't look like a MoYoung watch; aborting for safety.")

        await client.start_notify(CU_NOTIFY, on_notify)
        progress(14, "Sending face…")
        await client.write_gatt_char(CU_SEND, start + struct.pack(">I", fsize), response=False)

        sent = 0
        first = True
        while True:
            try:
                n = await asyncio.wait_for(q.get(), timeout=(ready_timeout if first else 15.0))
            except asyncio.TimeoutError:
                raise TimeoutError("Watch stopped responding during the transfer.")
            first = False
            if len(n) < 5:
                continue
            head = n[:5]
            if head == readyhdr and len(n) >= 7:
                idx = struct.unpack(">H", n[5:7])[0]
                piece = data[idx * CHUNK: idx * CHUNK + CHUNK]
                if not piece:
                    break
                await client.write_gatt_char(CU_FILE, piece, response=False)
                sent += 1
                progress(14 + int(sent / total_chunks * 78), "Sending face…")
            elif head == donehdr and len(n) >= 9:
                break

        await client.write_gatt_char(CU_SEND, finalize, response=False)
        if activate and face_num is not None:
            progress(96, "Applying…")
            activate_cmd = bytes([0xFE, 0xEA, 0x20, 0x06, 0x19, face_num])
            await asyncio.sleep(0.5)
            await client.write_gatt_char(CU_SEND, SWITCH_B, response=False)
            await asyncio.sleep(1.0)
            await client.write_gatt_char(CU_SEND, activate_cmd, response=False)
        progress(100, "Done")
        await asyncio.sleep(0.8)
        return {"ok": True}
    finally:
        try:
            await client.stop_notify(CU_NOTIFY)
        except Exception:
            pass
        await client.disconnect()
