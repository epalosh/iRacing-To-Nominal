"""Generate assets\\iracing_nominal.ico from the app's data-bars mark.

Renders the monochrome ascending-bars brand mark (matching the dashboard
BrandMark / favicon) on a rounded dark tile at several sizes and packs them into
a single multi-resolution .ico for the desktop-shortcut / window icon. Uses
Pillow (the app is Qt-free). Re-run if you change the mark.

    .venv\\Scripts\\python.exe scripts\\make_icon.py
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

SIZES = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]

TILE = (21, 24, 28, 255)   # #15181c — near-black, matches the app accent
BARS = (255, 255, 255, 255)  # white bars read on any wallpaper

# Mark geometry from the SVG (viewBox 24): four ascending bars, baseline y=23.
#   (x, y_top), each 4 wide, bottom = 23
_BARS = [(0, 15), (6, 11), (12, 6), (18, 0)]
_MARK_W = 22.0   # rightmost bar ends at x=22
_MARK_H = 23.0


def _render(size: int) -> Image.Image:
    ss = size * 4  # supersample for clean edges, then downscale
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded dark tile.
    d.rounded_rectangle([0, 0, ss - 1, ss - 1], radius=int(ss * 0.22), fill=TILE)

    # Center the mark with padding.
    pad = ss * 0.26
    box = ss - 2 * pad
    scale = box / _MARK_H
    ox = (ss - _MARK_W * scale) / 2
    oy = pad
    for bx, byt in _BARS:
        x0 = ox + bx * scale
        y0 = oy + byt * scale
        x1 = x0 + 4 * scale
        y1 = oy + _MARK_H * scale
        d.rectangle([x0, y0, x1, y1], fill=BARS)

    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    base = _render(256)
    out_dir = Path(__file__).resolve().parents[1] / "assets"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "iracing_nominal.ico"
    base.save(out_path, format="ICO", sizes=SIZES)
    print("Wrote", out_path, f"({out_path.stat().st_size:,} bytes, sizes {[s[0] for s in SIZES]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
