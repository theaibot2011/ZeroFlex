"""
pack_face.py — build a MoYoung "Type C" watch-face .bin for the Zero Flex (240x284).

Two builders:
  background-only  (proven to render flawlessly)
  clock            (background + a live glass-style HH:MM clock)

Type C layout (little-endian header, 1900 bytes):
  0    fileID        u8   (0x81)
  1    dataCount     u8   (# of faceData entries used)
  2    blobCount     u8   (# of image blobs)
  3    faceNumber    u16
  5    faceData[39]  each 10 bytes: type u8, idx u8, x u16, y u16, w u16, h u16
  395  padding[5]
  400  offsets[250]  u32   (blob start, relative to end of header -> file pos 1900+offset)
  1400 sizes[250]    u16   (sizes[0] = animationFrames; blob sizes inferred from offsets)
  1900 blob data…

Digit groups: faceData type 0x40=H1, 0x41=H2, 0x43=M1, 0x44=M2. Each entry's idx
points to the first of 10 consecutive blobs (digits 0-9). To avoid any ugly
rectangle, each digit tile is the real background at that spot with the glass
glyph composited on top, so it blends seamlessly.

Usage:
    python pack_face.py                       # clock from purple_1.png -> face_clock.bin
    python pack_face.py background in.png out.bin
    python pack_face.py clock in.png out.bin
"""
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 240, 284

# ── clock geometry — 2x2 stack: HH on top, MM on bottom ──────────────────────
DIGIT_W, DIGIT_H = 60, 68
TOP_Y, BOT_Y = 62, 152
COL_X1, COL_X2 = 50, 130
# (type, x, y) for H1, H2, M1, M2
POSITIONS = [
    (0x40, COL_X1, TOP_Y),   # hour tens   (top-left)
    (0x41, COL_X2, TOP_Y),   # hour ones   (top-right)
    (0x43, COL_X1, BOT_Y),   # minute tens (bottom-left)
    (0x44, COL_X2, BOT_Y),   # minute ones (bottom-right)
]

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\Bahnschrift.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]


def load_font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def to_rgb565_be(img: Image.Image) -> bytes:
    img = img.convert("RGB")
    px = img.load()
    w, h = img.size
    out = bytearray(w * h * 2)
    i = 0
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            out[i] = (v >> 8) & 0xFF
            out[i + 1] = v & 0xFF
            i += 2
    return bytes(out)


def _rle565(img: Image.Image):
    """Type C RLE_LINE blob: marker 08 21, h end-of-row u16 offsets, then
    [hi, lo, count] runs per row. Returns bytes, or None if it doesn't fit
    the u16 constraints. Verified by round-trip before use."""
    img = img.convert("RGB")
    px = img.load()
    w, h = img.size
    rows = []
    for y in range(h):
        runs = bytearray()
        x = 0
        while x < w:
            r, g, b = px[x, y]
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            cnt = 1
            while x + cnt < w and cnt < 255:
                r2, g2, b2 = px[x + cnt, y]
                v2 = ((r2 >> 3) << 11) | ((g2 >> 2) << 5) | (b2 >> 3)
                if v2 != v:
                    break
                cnt += 1
            runs += bytes([(v >> 8) & 0xFF, v & 0xFF, cnt])
            x += cnt
        rows.append(bytes(runs))

    header_len = 2 + 2 * h
    pos = header_len
    offsets = []
    for rd in rows:
        pos += len(rd)
        if pos > 0xFFFF:
            return None            # too big for u16 offsets -> caller uses raw
        offsets.append(pos)
    blob = bytearray([0x08, 0x21])
    for o in offsets:
        blob += struct.pack("<H", o)
    for rd in rows:
        blob += rd
    return bytes(blob)


def _rle_ok(blob, img):
    """Decode an RLE blob and confirm it matches the raw pixels exactly."""
    w, h = img.size
    try:
        raw = to_rgb565_be(img)
        header_len = 2 + 2 * h
        offsets = [struct.unpack_from("<H", blob, 2 + 2 * r)[0] for r in range(h)]
        out = bytearray()
        start = header_len
        for r in range(h):
            end = offsets[r]
            i = start
            row = bytearray()
            while i < end:
                hi, lo, cnt = blob[i], blob[i + 1], blob[i + 2]
                row += bytes([hi, lo]) * cnt
                i += 3
            if len(row) != w * 2:
                return False
            out += row
            start = end
        return bytes(out) == raw
    except Exception:
        return False


def digit_blob(img: Image.Image) -> bytes:
    """Compressed blob when it's valid and smaller, else raw."""
    rle = _rle565(img)
    if rle is not None and len(rle) < len(to_rgb565_be(img)) and _rle_ok(rle, img):
        return rle
    return to_rgb565_be(img)


def load_bg() -> Image.Image:
    return None  # set in builders


def glass_digit_tile(ch: str, bg_crop: Image.Image, font) -> Image.Image:
    """Composite one translucent 'liquid glass' glyph onto the background crop:
    see-through interior (the colorful background shows through) + a bright
    glass edge + soft glow and shadow for depth and legibility."""
    tile = bg_crop.convert("RGBA")
    d = ImageDraw.Draw(tile)
    bbox = d.textbbox((0, 0), ch, font=font, stroke_width=2)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    px = (DIGIT_W - tw) / 2 - bbox[0]
    py = (DIGIT_H - th) / 2 - bbox[1]

    # soft dark shadow (depth + legibility over bright areas)
    sh = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((px + 1, py + 3), ch, font=font, fill=(0, 0, 0, 130), stroke_width=2)
    sh = sh.filter(ImageFilter.GaussianBlur(4))
    tile = Image.alpha_composite(tile, sh)

    # cool outer glow
    gl = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).text((px, py), ch, font=font, fill=(200, 225, 255, 120))
    gl = gl.filter(ImageFilter.GaussianBlur(6))
    tile = Image.alpha_composite(tile, gl)

    # glass body: translucent fill (background shows through) + bright edge
    body = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(body).text((px, py), ch, font=font,
                              fill=(255, 255, 255, 115),
                              stroke_width=2, stroke_fill=(255, 255, 255, 220))
    tile = Image.alpha_composite(tile, body)

    # top sheen highlight offset up-left, for the glassy shine
    sheen = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(sheen).text((px - 1, py - 2), ch, font=font, fill=(255, 255, 255, 80))
    sheen = sheen.filter(ImageFilter.GaussianBlur(1))
    tile = Image.alpha_composite(tile, sheen)

    return tile.convert("RGB")


def _maxchan(r, g, b):
    return r if r >= g and r >= b else (g if g >= b else b)


def _alpha_key(crop):
    """RGB(A) crop -> RGBA with alpha from brightness; near-black -> transparent."""
    crop = crop.convert("RGBA")
    cpx = crop.load()
    cw, ch = crop.size
    for yy in range(ch):
        for xx in range(cw):
            r, g, b, _ = cpx[xx, yy]
            a = min(255, int(_maxchan(r, g, b) * 1.7))
            if a < 40:
                a = 0
            cpx[xx, yy] = (r, g, b, a)
    return crop.crop(crop.getbbox() or (0, 0, cw, ch))


def _slice_columns(im):
    """Slice one row image '0..9' into 10 tight RGBA glyphs."""
    w0, h0 = im.size
    px = im.load()
    col = [0] * w0
    for x in range(w0):
        s = 0
        for y in range(h0):
            r, g, b = px[x, y][:3]
            s += _maxchan(r, g, b)
        col[x] = s
    thr = max(col) * 0.10
    ink = [c > thr for c in col]

    segs = []
    x = 0
    bridge = max(2, w0 // 200)
    while x < w0:
        if ink[x]:
            start = x
            gap = 0
            while x < w0 and (ink[x] or gap < bridge):
                gap = 0 if ink[x] else gap + 1
                x += 1
            segs.append((start, x - gap))
        else:
            x += 1
    segs = [s for s in segs if s[1] - s[0] > w0 // 50]

    if len(segs) != 10:
        xs = [i for i, v in enumerate(ink) if v]
        lo, hi = (xs[0], xs[-1]) if xs else (0, w0)
        step = (hi - lo) / 10
        segs = [(int(lo + i * step), int(lo + (i + 1) * step)) for i in range(10)]

    return [_alpha_key(im.crop((max(0, x0 - 1), 0, min(w0, x1 + 1), h0))) for (x0, x1) in segs[:10]]


def _row_bands(im, n):
    """Find n horizontal bands of content (rows of digits) in a black image."""
    w0, h0 = im.size
    px = im.load()
    row = [0] * h0
    for y in range(h0):
        s = 0
        for x in range(w0):
            r, g, b = px[x, y][:3]
            s += _maxchan(r, g, b)
        row[y] = s
    thr = max(row) * 0.08
    ink = [c > thr for c in row]
    bands, y = [], 0
    while y < h0:
        if ink[y]:
            start = y
            while y < h0 and ink[y]:
                y += 1
            if y - start > h0 // 40:
                bands.append((start, y))
        else:
            y += 1
    return bands[:n]


def sheet_to_digits(sheet_path: str):
    """Single-row sheet -> 10 glyphs."""
    return _slice_columns(Image.open(sheet_path).convert("RGB"))


def slice_two_rows(sheet_path: str):
    """Two-row sheet (top + bottom color sets) -> (top10, bottom10)."""
    im = Image.open(sheet_path).convert("RGB")
    bands = _row_bands(im, 2)
    if len(bands) < 2:
        raise RuntimeError(f"Expected 2 rows of digits, found {len(bands)}.")
    pad = 6
    (t0, t1), (b0, b1) = bands[0], bands[1]
    top = _slice_columns(im.crop((0, max(0, t0 - pad), im.width, t1 + pad)))
    bot = _slice_columns(im.crop((0, max(0, b0 - pad), im.width, b1 + pad)))
    return top, bot


def place_digit(bg_crop: Image.Image, glyph: Image.Image, dw=None, dh=None) -> Image.Image:
    """Scale a glyph to fit the tile (preserve aspect), center it, composite."""
    dw = dw or DIGIT_W
    dh = dh or DIGIT_H
    tile = bg_crop.convert("RGBA")
    maxw, maxh = dw - 4, dh - 6
    gw, gh = glyph.size
    scale = min(maxw / gw, maxh / gh)
    nw, nh = max(1, int(gw * scale)), max(1, int(gh * scale))
    g = glyph.resize((nw, nh), Image.LANCZOS)
    ox, oy = (dw - nw) // 2, (dh - nh) // 2
    # soft shadow for legibility
    sh = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    sh.paste(g, (ox + 1, oy + 3), g)
    sh = sh.filter(ImageFilter.GaussianBlur(3))
    dark = Image.new("RGBA", tile.size, (0, 0, 0, 120))
    tile = Image.alpha_composite(tile, Image.composite(dark, Image.new("RGBA", tile.size, (0, 0, 0, 0)), sh.getchannel("A")))
    tile.alpha_composite(g, (ox, oy))
    return tile.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=1))


def _header(file_id, face_data, blob_count):
    hdr = bytearray(1900)
    hdr[0] = file_id
    hdr[1] = len(face_data)
    hdr[2] = blob_count
    struct.pack_into("<H", hdr, 3, 50001)
    off = 5
    for (t, idx, x, y, w, h) in face_data:
        hdr[off] = t
        hdr[off + 1] = idx
        struct.pack_into("<HHHH", hdr, off + 2, x, y, w, h)
        off += 10
    return hdr


def _assemble(hdr, blobs):
    # fill offset table (cumulative), sizes left 0
    pos = 0
    for i, b in enumerate(blobs):
        struct.pack_into("<I", hdr, 400 + i * 4, pos)
        pos += len(b)
    return bytes(hdr) + b"".join(blobs)


def build_background(png_path: str) -> bytes:
    bg = Image.open(png_path).convert("RGB").resize((W, H), Image.LANCZOS)
    blob = to_rgb565_be(bg)
    hdr = _header(0x81, [(0x01, 0, 0, 0, W, H)], 1)
    return _assemble(hdr, [blob])


def build_clock(png_path: str) -> bytes:
    bg = Image.open(png_path).convert("RGB").resize((W, H), Image.LANCZOS)
    font = load_font(96)
    blobs = [to_rgb565_be(bg)]          # blob 0 = background

    face_data = [(0x01, 0, 0, 0, W, H)]
    idx = 1
    for (t, x, y) in POSITIONS:
        crop = bg.crop((x, y, x + DIGIT_W, y + DIGIT_H))
        for dnum in range(10):
            blobs.append(to_rgb565_be(glass_digit_tile(str(dnum), crop, font)))
        face_data.append((t, idx, x, y, DIGIT_W, DIGIT_H))
        idx += 10

    return _assemble(_header(0x81, face_data, len(blobs)), blobs)


def _clock_bg(png_path):
    return Image.open(png_path).convert("RGB").resize((W, H), Image.LANCZOS)


def build_clock_sheet(png_path: str, sheet_path: str) -> bytes:
    """Background + live 2x2 clock using digit glyphs sliced from a glass sheet."""
    bg = _clock_bg(png_path)
    glyphs = sheet_to_digits(sheet_path)
    if len(glyphs) < 10:
        raise RuntimeError(f"Only found {len(glyphs)} digits in the sheet.")

    blobs = [to_rgb565_be(bg)]
    face_data = [(0x01, 0, 0, 0, W, H)]
    idx = 1
    for (t, x, y) in POSITIONS:
        crop = bg.crop((x, y, x + DIGIT_W, y + DIGIT_H))
        for dnum in range(10):
            blobs.append(digit_blob(place_digit(crop, glyphs[dnum])))
        face_data.append((t, idx, x, y, DIGIT_W, DIGIT_H))
        idx += 10

    return _assemble(_header(0x81, face_data, len(blobs)), blobs)


def preview_sheet(png_path, sheet_path, time_str, out_png):
    bg = _clock_bg(png_path)
    glyphs = sheet_to_digits(sheet_path)
    for (t, x, y), ch in zip(POSITIONS, time_str):
        crop = bg.crop((x, y, x + DIGIT_W, y + DIGIT_H))
        bg.paste(place_digit(crop, glyphs[int(ch)]), (x, y))
    bg.save(out_png)


def _bg_or_black(spec):
    if str(spec).lower() == "black":
        return Image.new("RGB", (W, H), (0, 0, 0))
    return Image.open(spec).convert("RGB").resize((W, H), Image.LANCZOS)


def build_clock_two_tone(bg_spec, sheet_path):
    """2x2 Apple style: HH (top color row) on top, MM (bottom color row) below."""
    bg = _bg_or_black(bg_spec)
    top, bot = slice_two_rows(sheet_path)
    sets = [top, top, bot, bot]
    blobs = [to_rgb565_be(bg)]
    face_data = [(0x01, 0, 0, 0, W, H)]
    idx = 1
    for (t, x, y), gset in zip(POSITIONS, sets):
        crop = bg.crop((x, y, x + DIGIT_W, y + DIGIT_H))
        for d in range(10):
            blobs.append(digit_blob(place_digit(crop, gset[d])))
        face_data.append((t, idx, x, y, DIGIT_W, DIGIT_H))
        idx += 10
    return _assemble(_header(0x81, face_data, len(blobs)), blobs)


def preview_two_tone(bg_spec, sheet_path, time_str, out_png):
    bg = _bg_or_black(bg_spec)
    top, bot = slice_two_rows(sheet_path)
    sets = [top, top, bot, bot]
    for (t, x, y), gset, ch in zip(POSITIONS, sets, time_str):
        crop = bg.crop((x, y, x + DIGIT_W, y + DIGIT_H))
        bg.paste(place_digit(crop, gset[int(ch)]), (x, y))
    bg.save(out_png)


# ── Custom builder: any background + layout + digit style + color ────────────

FONT_BOLD = [r"C:\Windows\Fonts\seguibl.ttf", r"C:\Windows\Fonts\ariblk.ttf",
             r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
FONT_THIN = [r"C:\Windows\Fonts\segoeuisl.ttf", r"C:\Windows\Fonts\segoeui.ttf",
             r"C:\Windows\Fonts\arial.ttf"]


def _rgba(hexc):
    hexc = str(hexc).lstrip("#")
    if len(hexc) != 6:
        hexc = "ffffff"
    return (int(hexc[0:2], 16), int(hexc[2:4], 16), int(hexc[4:6], 16), 255)


def _font_w(weight, size):
    for p in (FONT_THIN if weight == "thin" else FONT_BOLD):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def font_digit_tile(ch, bg_crop, dw, dh, color, weight):
    # Render at 2x and downscale (supersample) for crisp, HD-looking edges.
    SS = 2
    w2, h2 = dw * SS, dh * SS
    tile = bg_crop.convert("RGBA").resize((w2, h2), Image.LANCZOS)
    d = ImageDraw.Draw(tile)
    size = int(h2 * 1.0)
    bb = (0, 0, w2, h2)
    while size > 10:
        f = _font_w(weight, size)
        bb = d.textbbox((0, 0), ch, font=f)
        if (bb[2] - bb[0]) <= w2 - 6 and (bb[3] - bb[1]) <= h2 - 6:
            break
        size -= 4
    px = (w2 - (bb[2] - bb[0])) / 2 - bb[0]
    py = (h2 - (bb[3] - bb[1])) / 2 - bb[1]
    # soft shadow for depth / legibility
    sh = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((px + 2, py + 4), ch, font=f, fill=(0, 0, 0, 150))
    tile = Image.alpha_composite(tile, sh.filter(ImageFilter.GaussianBlur(6)))
    fg = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    ImageDraw.Draw(fg).text((px, py), ch, font=f, fill=_rgba(color))
    tile = Image.alpha_composite(tile, fg)
    out = tile.resize((dw, dh), Image.LANCZOS).convert("RGB")
    return out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=90, threshold=1))


def _geom(layout, dw, dh):
    if layout == "row":
        gx, colon = 5, 20
        total = 4 * dw + 3 * gx + colon
        x0 = max(0, (W - total) // 2)
        y = max(0, (H - dh) // 2)
        h2 = x0 + dw + gx
        colx = x0 + 2 * dw + gx
        m1 = colx + colon + gx
        m2 = m1 + dw + gx
        pos = [(0x40, x0, y), (0x41, h2, y), (0x43, m1, y), (0x44, m2, y)]
        return pos, (colx + (colon - 8) // 2, y)
    gx, gy = 12, 8
    x0 = max(0, (W - (2 * dw + gx)) // 2)
    y0 = max(0, (H - (2 * dh + gy)) // 2)
    pos = [(0x40, x0, y0), (0x41, x0 + dw + gx, y0),
           (0x43, x0, y0 + dh + gy), (0x44, x0 + dw + gx, y0 + dh + gy)]
    return pos, None


def _draw_group_frames(img, pos, dw, dh):
    """Rounded-rectangle tiles behind the hour pair and the minute pair
    (the Apple 'X-Large' look)."""
    d = ImageDraw.Draw(img, "RGBA")
    pad_x, pad_y = 11, 9
    for g in (pos[0:2], pos[2:4]):
        x0 = g[0][1] - pad_x
        y0 = g[0][2] - pad_y
        x1 = g[1][1] + dw + pad_x
        y1 = g[1][2] + dh + pad_y
        r = max(14, min(30, (y1 - y0) // 3))
        d.rounded_rectangle([x0, y0, x1, y1], radius=r,
                            fill=(26, 26, 31, 255), outline=(62, 62, 70, 255), width=2)


def _draw_colon(img, colon, dh, color):
    cx, cy = colon[0], colon[1] + dh // 2
    d = ImageDraw.Draw(img)
    for off in (-dh // 5, dh // 5):
        d.ellipse([cx, cy + off - 4, cx + 8, cy + off + 4], fill=_rgba(color)[:3])


def _glyph_set(glyphs, i):
    """Pick the glyph list for position i. glyphs may be None, a single list,
    or a (top, bottom) tuple for two-tone styles (hours=top, minutes=bottom)."""
    if glyphs is None:
        return None
    if isinstance(glyphs, tuple):
        return glyphs[0] if i < 2 else glyphs[1]
    return glyphs


def _digit_tile(ch, crop, dw, dh, style, color, gset):
    if gset:
        return place_digit(crop, gset[int(ch)], dw, dh)
    return font_digit_tile(ch, crop, dw, dh, color, "thin" if style == "thin" else "bold")


def _base_size(layout):
    return (114, 132) if layout == "stack" else (50, 88)


def _pos_color(style, i, color, color2):
    # 'duo' = hours (i<2) in color, minutes (i>=2) in color2
    if style == "duo" and i >= 2:
        return color2 or color
    return color


def build_custom(bg, layout="stack", style="rounded", color="#FFFFFF", glyphs=None, color2=None):
    """bg is a PIL image (already 240x284). Returns the .bin bytes, shrinking the
    digits if needed so the file fits the watch's custom-face slot."""
    if layout == "none":
        return _assemble(_header(0x81, [(0x01, 0, 0, 0, W, H)], 1), [to_rgb565_be(bg)])
    bw, bh = _base_size(layout)
    data = None
    for sc in (1.0, 0.82, 0.68, 0.55, 0.45):
        dw, dh = int(bw * sc), int(bh * sc)
        img = bg.copy()
        pos, colon = _geom(layout, dw, dh)
        if colon is not None:
            _draw_colon(img, colon, dh, color2 if style == "duo" else color)
        blobs = [to_rgb565_be(img)]
        face_data = [(0x01, 0, 0, 0, W, H)]
        idx = 1
        for i, (t, x, y) in enumerate(pos):
            crop = img.crop((x, y, x + dw, y + dh))
            gset = _glyph_set(glyphs, i)
            col = _pos_color(style, i, color, color2)
            for n in range(10):
                blobs.append(digit_blob(_digit_tile(str(n), crop, dw, dh, style, col, gset)))
            face_data.append((t, idx, x, y, dw, dh))
            idx += 10
        data = _assemble(_header(0x81, face_data, len(blobs)), blobs)
        if len(data) <= 520000:
            break
    return data


def preview_custom(bg, layout="stack", style="rounded", color="#FFFFFF", glyphs=None, time_str="1009", color2=None):
    img = bg.copy()
    if layout == "none":
        return img
    dw, dh = _base_size(layout)
    pos, colon = _geom(layout, dw, dh)
    if colon is not None:
        _draw_colon(img, colon, dh, color2 if style == "duo" else color)
    for i, ((t, x, y), ch) in enumerate(zip(pos, time_str)):
        crop = img.crop((x, y, x + dw, y + dh))
        col = _pos_color(style, i, color, color2)
        img.paste(_digit_tile(ch, crop, dw, dh, style, col, _glyph_set(glyphs, i)), (x, y))
    return img


def main():
    args = sys.argv[1:]
    if args and args[0] == "apple":
        bg = args[1]
        sheet = args[2]
        out = args[3] if len(args) > 3 else "face_clock.bin"
        data = build_clock_two_tone(bg, sheet)
        with open(out, "wb") as f:
            f.write(data)
        print(f"wrote {out}: {len(data)} bytes  (apple 2x2 two-tone, bg={bg})")
        return
    if args and args[0] == "sheet":
        bgp = args[1]
        sheet = args[2]
        out = args[3] if len(args) > 3 else "face_clock.bin"
        data = build_clock_sheet(bgp, sheet)
        with open(out, "wb") as f:
            f.write(data)
        print(f"wrote {out}: {len(data)} bytes  (sheet clock, bg={bgp})")
        return

    mode = args[0] if args and args[0] in ("background", "clock") else "clock"
    rest = [a for a in args if a not in ("background", "clock")]
    inp = rest[0] if len(rest) > 0 else r"C:\Users\mmsoo\watch_faces\purple_1.png"
    out = rest[1] if len(rest) > 1 else ("face_clock.bin" if mode == "clock" else "face_purple.bin")

    data = build_clock(inp) if mode == "clock" else build_background(inp)
    with open(out, "wb") as f:
        f.write(data)
    print(f"wrote {out}: {len(data)} bytes  (mode={mode}, from {inp})")


if __name__ == "__main__":
    main()
