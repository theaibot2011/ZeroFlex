"""
slotfind.py — find your watch's second custom face slot (SAFE).

It writes a bright, clearly-labelled test image (showing a hex code like "70")
to each candidate slot, WITHOUT switching to it, so your current face stays put.
Only real custom slots accept the write; built-in faces reject it, so this does
not disturb your built-in faces. Afterwards you long-press the watch, swipe
through your faces, and tell me which hex label landed on your Da Fit face (#9).

Run with the watch awake and close:
    python slotfind.py
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont

import face_pack as fp
import face_ble

CANDIDATES = [0x6E, 0x6F, 0x70, 0x71, 0x72, 0x73]   # 0x74 is your Apple Peach — skipped
COLORS = [(10, 120, 255), (255, 80, 120), (40, 200, 120),
          (255, 180, 40), (170, 90, 240), (0, 200, 220)]


def _font(sz):
    for p in (r"C:\Windows\Fonts\ariblk.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
        try:
            return ImageFont.truetype(p, sz)
        except OSError:
            pass
    return ImageFont.load_default()


def test_bin(slot, color):
    img = Image.new("RGB", (fp.W, fp.H), color)
    d = ImageDraw.Draw(img)
    f = _font(96)
    txt = f"{slot:02X}"
    bb = d.textbbox((0, 0), txt, font=f)
    d.text(((fp.W - (bb[2] - bb[0])) / 2, (fp.H - (bb[3] - bb[1])) / 2 - bb[1]),
           txt, font=f, fill=(255, 255, 255))
    return fp.build_custom(img, layout="none")


async def main():
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_slottest.bin")
    accepted = []
    print("Keep the watch awake and close. Trying candidate slots…\n")
    for i, slot in enumerate(CANDIDATES):
        with open(tmp, "wb") as fo:
            fo.write(test_bin(slot, COLORS[i % len(COLORS)]))
        print(f"  slot 0x{slot:02X} … ", end="", flush=True)
        try:
            await face_ble.upload_bin(tmp, activate=False, slot=slot, ready_timeout=6.0)
            print("ACCEPTED  (wrote a face labelled '%02X')" % slot)
            accepted.append(slot)
        except Exception as e:
            print("rejected (%s)" % type(e).__name__)
        await asyncio.sleep(1.0)
    print("\nWritable custom slots found:", [f"0x{s:02X}" for s in accepted] or "none")
    print(">> Now LONG-PRESS the watch, swipe through your faces, and tell me:")
    print("   which hex label (e.g. '70') shows up on your Da Fit face (#9)?")


if __name__ == "__main__":
    asyncio.run(main())
