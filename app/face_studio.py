"""
face_studio.py — ready-made watch-face designs + build/preview helpers.

Each preset combines a background with an optional clock style. Backgrounds and
digit sheets live in app/faces/. build_bin() produces the uploadable .bin;
preview_dataurl() renders a PNG preview the app shows in the gallery.
"""
import base64
import contextlib
import os

from PIL import Image

import face_pack as fp

# Apple X-Large uses big digits that fill the screen (black bg compresses well).
LAYOUT_BIG = (104, 120, [(0x40, 14, 26), (0x41, 122, 26), (0x43, 14, 148), (0x44, 122, 148)])


@contextlib.contextmanager
def _layout(lay):
    if lay is None:
        yield
        return
    saved = (fp.DIGIT_W, fp.DIGIT_H, fp.POSITIONS)
    fp.DIGIT_W, fp.DIGIT_H, fp.POSITIONS = lay[0], lay[1], lay[2]
    try:
        yield
    finally:
        fp.DIGIT_W, fp.DIGIT_H, fp.POSITIONS = saved


def _layout_for(mode):
    return LAYOUT_BIG if mode == "apple" else None

HERE = os.path.dirname(os.path.abspath(__file__))
FACES_DIR = os.path.join(HERE, "faces")
USER_PHOTO = os.path.join(FACES_DIR, "_user_photo.png")

PRESETS = [
    {"id": "purple_glass", "label": "Purple Glass",  "bg": "liquid.png",  "sheet": "clear_digits.png", "mode": "sheet"},
    {"id": "apple_xl",     "label": "Apple X-Large",  "bg": "black",       "sheet": "apple_digits.png", "mode": "apple"},
    {"id": "flow",         "label": "Flow",           "bg": "flow_bg.png", "sheet": "clear_digits.png", "mode": "sheet"},
    {"id": "purple_plain", "label": "Purple",         "bg": "purple_1.png", "sheet": None,              "mode": "background"},
]


def _by_id(pid):
    if pid == "your_photo":
        return {"id": "your_photo", "label": "Your Photo",
                "bg": "_user_photo.png", "sheet": None, "mode": "background"}
    for p in PRESETS:
        if p["id"] == pid:
            return p
    raise KeyError(pid)


def _asset(name):
    return name if name == "black" else os.path.join(FACES_DIR, name)


def _bg_for(preset, photo_path=None):
    if photo_path and os.path.exists(photo_path):
        return photo_path
    return _asset(preset["bg"])


def build_bin(pid, out_path, photo_path=None):
    p = _by_id(pid)
    bg = _bg_for(p, photo_path)
    with _layout(_layout_for(p["mode"])):
        if p["mode"] == "apple":
            data = fp.build_clock_two_tone(bg, _asset(p["sheet"]))
        elif p["mode"] == "sheet":
            data = fp.build_clock_sheet(bg, _asset(p["sheet"]))
        else:
            data = fp.build_background(bg)
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path


def _preview_img(preset, time_str, photo_path=None):
    bg = _bg_for(preset, photo_path)
    out = os.path.join(FACES_DIR, "_preview.png")
    with _layout(_layout_for(preset["mode"])):
        if preset["mode"] == "apple":
            fp.preview_two_tone(bg, _asset(preset["sheet"]), time_str, out)
        elif preset["mode"] == "sheet":
            fp.preview_sheet(bg, _asset(preset["sheet"]), time_str, out)
        else:
            Image.open(bg).convert("RGB").resize((fp.W, fp.H), Image.LANCZOS).save(out)
    return out


def _dataurl(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def preview_dataurl(pid, time_str="1009", photo_path=None):
    return _dataurl(_preview_img(_by_id(pid), time_str, photo_path))


def save_user_photo(src_path):
    Image.open(src_path).convert("RGB").save(USER_PHOTO)
    return USER_PHOTO


# ── Custom face builder ──────────────────────────────────────────────────────
BACKGROUNDS = [
    {"id": "liquid", "label": "Aurora", "file": "liquid.png"},
    {"id": "flow",   "label": "Flow",   "file": "flow_bg.png"},
    {"id": "purple", "label": "Violet", "file": "purple_1.png"},
    {"id": "grape",  "label": "Grape",  "file": "bg_grape.png"},
    {"id": "ocean",  "label": "Ocean",  "file": "bg_ocean.png"},
    {"id": "teal",   "label": "Mint",   "file": "bg_teal.png"},
    {"id": "forest", "label": "Forest", "file": "bg_forest.png"},
    {"id": "sunset", "label": "Sunset", "file": "bg_sunset.png"},
    {"id": "ember",  "label": "Ember",  "file": "bg_ember.png"},
    {"id": "rose",   "label": "Rose",   "file": "bg_rose.png"},
    {"id": "gold",   "label": "Gold",   "file": "bg_gold.png"},
    {"id": "mono",   "label": "Slate",  "file": "bg_mono.png"},
    {"id": "navy",     "label": "Navy",     "file": "bg_navy.png"},
    {"id": "charcoal", "label": "Charcoal", "file": "bg_charcoal.png"},
    {"id": "plum",     "label": "Plum",     "file": "bg_plum.png"},
    {"id": "black",  "label": "Black",  "file": None},
]


def _darken(img, level):
    """level 0 none, 1 medium, 2 strong — dims the background so digits pop."""
    try:
        lv = int(level)
    except (TypeError, ValueError):
        lv = 0
    if lv <= 0:
        return img
    factor = 0.62 if lv == 1 else 0.4
    return Image.eval(img.convert("RGB"), lambda p: int(p * factor))


def _bg_image(bg_id):
    if bg_id == "photo":
        return Image.open(USER_PHOTO).convert("RGB").resize((fp.W, fp.H), Image.LANCZOS)
    if bg_id == "black":
        return Image.new("RGB", (fp.W, fp.H), (0, 0, 0))
    f = next((b["file"] for b in BACKGROUNDS if b["id"] == bg_id), "liquid.png")
    return Image.open(os.path.join(FACES_DIR, f)).convert("RGB").resize((fp.W, fp.H), Image.LANCZOS)


def _glyphs_for(style):
    if style == "glass":
        return fp.sheet_to_digits(os.path.join(FACES_DIR, "clear_digits.png"))
    if style == "apple":
        return fp.slice_two_rows(os.path.join(FACES_DIR, "apple_digits.png"))
    return None


def list_backgrounds():
    out = []
    items = list(BACKGROUNDS)
    if os.path.exists(USER_PHOTO):
        items.append({"id": "photo", "label": "My Photo", "file": None})
    for b in items:
        thumb = _bg_image(b["id"]).resize((80, 94), Image.LANCZOS)
        p = os.path.join(FACES_DIR, "_bgthumb.png")
        thumb.save(p)
        out.append({"id": b["id"], "label": b["label"], "thumb": _dataurl(p)})
    return out


def custom_preview(opts):
    bg = _darken(_bg_image(opts.get("bg", "liquid")), opts.get("darken", 0))
    glyphs = _glyphs_for(opts.get("style"))
    img = fp.preview_custom(bg, opts.get("layout", "stack"), opts.get("style", "rounded"),
                            opts.get("color", "#FFFFFF"), glyphs, opts.get("time", "1009"),
                            color2=opts.get("color2", "#FF5A5A"))
    out = os.path.join(FACES_DIR, "_preview.png")
    img.save(out)
    return _dataurl(out)


def build_custom_bin(opts, out_path):
    bg = _darken(_bg_image(opts.get("bg", "liquid")), opts.get("darken", 0))
    glyphs = _glyphs_for(opts.get("style"))
    data = fp.build_custom(bg, opts.get("layout", "stack"), opts.get("style", "rounded"),
                           opts.get("color", "#FFFFFF"), glyphs, color2=opts.get("color2", "#FF5A5A"))
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path


def list_presets(photo_path=None):
    """Gallery items: id, label, and a rendered thumbnail data-URL."""
    out = []
    has_photo = photo_path and os.path.exists(photo_path)
    for p in PRESETS:
        out.append({"id": p["id"], "label": p["label"],
                    "thumb": preview_dataurl(p["id"], "1009")})
    if has_photo:
        out.append({"id": "your_photo", "label": "Your Photo", "thumb": _dataurl(
            _preview_img({"mode": "background", "bg": "_user_photo.png"}, "1009", photo_path))})
    return out
