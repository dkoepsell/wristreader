"""Generate the watch fonts (BMFont .fnt + .png, no anti-aliasing) for each screen size.

    pip install pillow
    python tools/genfonts.py            # all sizes listed in SIZES
    python tools/genfonts.py 218        # one more round size: makes resources-round-218x218

Fonts are rendered from DejaVu (free license, bundled with most Linux systems; set DEJAVU
to its folder elsewhere). Sizes are designed for a 176-pixel screen and scaled.
"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CHARS = [chr(c) for c in range(32, 127)] + list("°·↑↓▲▼♥✉")
def make(ttf, px, name, out):
    f = ImageFont.truetype(ttf, px)
    asc, desc = f.getmetrics()
    line = asc + desc
    glyphs = []
    for ch in CHARS:
        if ch != " " and f.getmask(ch).getbbox() is None:
            continue
        adv = round(f.getlength(ch))
        im = Image.new("1", (adv + 4, line + 2), 0)
        d = ImageDraw.Draw(im); d.fontmode = "1"
        d.text((1, 0), ch, font=f, fill=1)
        bb = im.getbbox() or (0, 0, 1, 1)
        glyphs.append((ch, im.crop(bb), bb[0] - 1, bb[1], adv))
    W = 256; x = y = 0; rowh = 0; placed = []
    for ch, g, xo, yo, adv in glyphs:
        if x + g.width + 1 > W: x = 0; y += rowh + 1; rowh = 0
        placed.append((ch, x, y, g, xo, yo, adv)); x += g.width + 1; rowh = max(rowh, g.height)
    H = 1
    while H < y + rowh + 1: H *= 2
    sheet = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for ch, gx, gy, g, *_ in placed:
        sheet.paste(Image.new("RGBA", g.size, (255, 255, 255, 255)), (gx, gy), g.convert("L"))
    sheet.save(f"{out}/{name}.png")
    with open(f"{out}/{name}.fnt", "w") as fh:
        fh.write(f'info face="{name}" size={px} bold=0 italic=0 charset="" unicode=1 stretchH=100 smooth=0 aa=1 padding=0,0,0,0 spacing=1,1\n')
        fh.write(f"common lineHeight={line} base={asc} scaleW={W} scaleH={H} pages=1 packed=0\n")
        fh.write(f'page id=0 file="{name}.png"\nchars count={len(placed)}\n')
        for ch, gx, gy, g, xo, yo, adv in placed:
            fh.write(f"char id={ord(ch)} x={gx} y={gy} width={g.width} height={g.height} xoffset={xo} yoffset={yo} xadvance={adv} page=0 chnl=15\n")
    missing = [c for c in CHARS if c not in {p[0] for p in placed}]
    print(name, "line", line, "glyphs", len(placed), "missing", missing)


DEJAVU = os.environ.get("DEJAVU", "/usr/share/fonts/truetype/dejavu/")
FONTS = [  # id, file, typeface, size at 176 pixels
    ("Small", "small", "DejaVuSans.ttf", 9),
    ("Read", "readsans", "DejaVuSans.ttf", 14),
    ("ReadBold", "readbold", "DejaVuSans-Bold.ttf", 14),
    ("Mid", "mid", "DejaVuSansCondensed-Bold.ttf", 20),
    ("Word", "word", "DejaVuSansCondensed-Bold.ttf", 26),
    ("WordReg", "wordreg", "DejaVuSansCondensed.ttf", 26),
]
# (folder, screen height). "resources" is the 176-pixel Instinct 3 set every other size
# falls back to; the others are picked by Connect IQ for round screens of that size.
SIZES = [("resources", 176)] + [(f"resources-round-{n}x{n}", n) for n in (240, 260, 280, 390, 416, 454)]


def build(folder: str, h: int) -> None:
    out = Path(__file__).resolve().parent.parent / folder / "fonts"
    out.mkdir(parents=True, exist_ok=True)
    k = h / 176 * (0.9 if h >= 360 else 1.0)       # high-density screens: a little smaller
    xml = ["<fonts>"]
    for fid, name, face, px in FONTS:
        make(DEJAVU + face, max(px, round(px * k)), name, str(out))
        xml.append(f'    <font id="{fid}" filename="{name}.fnt" antialias="false"/>')
    xml.append("</fonts>")
    (out / "fonts.xml").write_text("\n".join(xml) + "\n")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        n = int(sys.argv[1])
        build(f"resources-round-{n}x{n}", n)
    else:
        for folder, h in SIZES:
            build(folder, h)
