"""Make resources/app.ico: navy rounded square (USAD / Pahina palette), white bold B, a gold dashed snip box in the corner.
Needs Pillow (build tool only, never shipped):  .venv\\Scripts\\python tools\\make_icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
NAVY, GOLD, WHITE = (0, 32, 96, 255), (255, 192, 0, 255), (255, 255, 255, 255)


def icon(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = lambda v: round(v * size)
    d.rounded_rectangle((s(.03), s(.03), size - s(.03), size - s(.03)), radius=s(.18), fill=NAVY)
    font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", s(.62))
    d.text((s(.46), s(.50)), "B", font=font, fill=WHITE, anchor="mm")
    # gold snip-box corners
    w = max(1, s(.045))
    a, b, L = s(.68), s(.92), s(.075)
    for x, y, dx, dy in ((a, a, 1, 1), (b, a, -1, 1), (a, b, 1, -1), (b, b, -1, -1)):
        d.line([(x, y), (x + dx * L, y)], fill=GOLD, width=w)
        d.line([(x, y), (x, y + dy * L)], fill=GOLD, width=w)
    return img


def main():
    out = ROOT / "resources" / "app.ico"
    icon(1024).save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    icon(256).save(ROOT / "_working" / "icon_preview.png")
    print(out)


if __name__ == "__main__":
    main()
