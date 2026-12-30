"""Generate icon.ico (and icon.png) — a minimal white Z on a liquid-glass gradient."""
import os
from PIL import Image, ImageDraw

S = 256
TOP = (124, 58, 230)     # violet
BOT = (47, 107, 255)     # blue


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def gradient(size, top, bot):
    g = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(g)
    for y in range(size):
        t = y / (size - 1)
        d.line([(0, y), (size, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    return g


def build():
    base = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg = gradient(S, TOP, BOT).convert("RGBA")
    base.paste(bg, (0, 0), rounded_mask(S, 58))

    # subtle top gloss
    gloss = Image.new("L", (S, S), 0)
    ImageDraw.Draw(gloss).ellipse([20, -120, S - 20, 110], fill=60)
    base.alpha_composite(Image.composite(Image.new("RGBA", (S, S), (255, 255, 255, 255)),
                                         Image.new("RGBA", (S, S), (255, 255, 255, 0)), gloss))

    d = ImageDraw.Draw(base)
    white = (255, 255, 255, 255)
    bar = 44                       # thick bars
    xL, xR = 56, 200
    yT, yB = 66, 190
    r = 12
    # bold diagonal (top-right -> bottom-left); bars drawn over its ends
    d.line([(xR - bar // 2, yT + bar // 2), (xL + bar // 2, yB - bar // 2)],
           fill=white, width=bar)
    d.rounded_rectangle([xL, yT, xR, yT + bar], radius=r, fill=white)      # top bar
    d.rounded_rectangle([xL, yB - bar, xR, yB], radius=r, fill=white)      # bottom bar

    here = os.path.dirname(os.path.abspath(__file__))
    base.save(os.path.join(here, "icon.png"))
    base.save(os.path.join(here, "icon.ico"),
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote icon.ico and icon.png")


if __name__ == "__main__":
    build()
