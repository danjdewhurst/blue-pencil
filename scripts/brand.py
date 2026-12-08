"""Build the logo, banner, and social preview in assets/.

The SVGs have their text converted to outlines, so they render the same
everywhere without web fonts. Fonts are downloaded once from the Google Fonts
repository (all SIL Open Font License) into ~/.cache/blue-pencil/fonts.

    uv run --with fonttools==4.69.1 --with uharfbuzz==0.57.0 scripts/brand.py

The social preview PNG is rendered with headless Chrome, found on the PATH or
named by the CHROME environment variable.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
CACHE = Path.home() / ".cache" / "blue-pencil" / "fonts"
# Pinned to one commit of google/fonts, and checked, so a rebuild gives the
# same outlines.
FONT_BASE = "https://github.com/google/fonts/raw/1179807583d55291a13604e30b6affd988d08bb4/ofl/"
FONT_FILES = {
    "serif": ("instrumentserif/InstrumentSerif-Regular.ttf", {},
              "498efd461f6ddfcb7a111bf9a565709d2085d48201d501ead960d93e84ffbb88"),
    "serif-italic": ("instrumentserif/InstrumentSerif-Italic.ttf", {},
                     "08939b8bdf534afec24ae0ef5e03f948940cd9a8fe08e7fecbad040e62327385"),
    "hand": ("caveat/Caveat%5Bwght%5D.ttf", {"wght": 600},
             "0bdb6b660482d31531b3945849fba5916b3ef8695da7024a9e6b9ee3c4157988"),
    "sans": ("inter/Inter%5Bopsz,wght%5D.ttf", {"wght": 450, "opsz": 22},
             "29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031"),
    "mono": ("ibmplexmono/IBMPlexMono-Regular.ttf", {},
             "6a3412f058c7d8dfd9170c41e85ade48e5156ecb89356110ca57a0a27734af46"),
}

PAPER = "#F7F2E8"
PAPER_EDGE = "#E7DECC"
RULE = "#E3DACB"
INK = "#17191F"
MUTED = "#5C6070"
BLUE = "#2459D8"
BLUE_DEEP = "#173E9F"
BLUE_SOFT = "#DCE7FB"
WOOD = "#EBC796"
LEAD = "#0F2563"


class Font:
    def __init__(self, key: str) -> None:
        rel, axes, digest = FONT_FILES[key]
        path = CACHE / Path(rel.replace("%5B", "[").replace("%5D", "]")).name
        data = path.read_bytes() if path.exists() else b""
        if hashlib.sha256(data).hexdigest() != digest:
            with urllib.request.urlopen(FONT_BASE + rel, timeout=60) as resp:
                data = resp.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"{path.name}: download does not match its SHA-256")
            CACHE.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)
        tt = TTFont(io.BytesIO(data))
        if axes:
            tt = instancer.instantiateVariableFont(tt, axes)
        buf = io.BytesIO()
        tt.save(buf)
        self.tt = TTFont(io.BytesIO(buf.getvalue()))
        self.glyphs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.upem = self.tt["head"].unitsPerEm
        self.hb = hb.Font(hb.Face(buf.getvalue()))

    def shape(self, text: str):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf, {"kern": True, "liga": True})
        return buf.glyph_infos, buf.glyph_positions

    def width(self, text: str, size: float, tracking: float = 0) -> float:
        _, pos = self.shape(text)
        scale = size / self.upem
        return sum(p.x_advance for p in pos) * scale + tracking * size * len(pos)

    def path(self, text: str, x: float, y: float, size: float, tracking: float = 0) -> str:
        infos, pos = self.shape(text)
        scale = size / self.upem
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        cx = x
        for info, p in zip(infos, pos):
            name = self.order[info.codepoint]
            ox = cx + p.x_offset * scale
            oy = y - p.y_offset * scale
            self.glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, ox, oy)))
            cx += p.x_advance * scale + tracking * size
        return pen.getCommands()


FONTS: dict[str, Font] = {}


def font(key: str) -> Font:
    if key not in FONTS:
        FONTS[key] = Font(key)
    return FONTS[key]


def text(key, s, x, y, size, fill, tracking=0.0, anchor="start"):
    f = font(key)
    if anchor != "start":
        w = f.width(s, size, tracking)
        x -= w if anchor == "end" else w / 2
    return f'<path fill="{fill}" d="{f.path(s, x, y, size, tracking)}"/>'


def pencil(cx: float, cy: float, length: float, angle: float, body: str, facet: str, cap: str) -> str:
    """A pencil centred on (cx, cy), tip pointing along +x before rotation."""
    h = length * 0.2
    x0 = cx - length / 2
    tip = x0 + length
    cone = tip - h * 1.05
    lead = tip - h * 0.38
    half_lead = h / 2 * (tip - lead) / (tip - cone)
    y0, y1 = cy - h / 2, cy + h / 2
    cap_w = h * 0.55
    return f"""<g transform="rotate({angle} {cx} {cy})">
    <rect x="{x0}" y="{y0}" width="{cap_w + h * 0.3}" height="{h}" rx="{h * 0.22}" fill="{cap}"/>
    <rect x="{x0 + cap_w}" y="{y0}" width="{cone - x0 - cap_w}" height="{h}" fill="{body}"/>
    <path d="M{x0 + cap_w} {cy - h / 6}H{cone}M{x0 + cap_w} {cy + h / 6}H{cone}" stroke="{facet}" stroke-width="{h * 0.07}"/>
    <path d="M{cone} {y0}L{tip} {cy}L{cone} {y1}Z" fill="{WOOD}"/>
    <path d="M{lead} {cy - half_lead}L{tip} {cy}L{lead} {cy + half_lead}Z" fill="{LEAD}"/>
  </g>"""


def mark(size: float = 256, bg: bool = True) -> str:
    """The logo: a blue pencil that has just struck a word, on a rounded tile."""
    s = size / 256
    parts = []
    if bg:
        parts.append(
            f'<rect width="{size}" height="{size}" rx="{58 * s}" fill="url(#bp-tile)"/>'
        )
    # Three lines of "text", the middle one struck through by hand.
    for i, (x0, x1) in enumerate([(52, 204), (52, 172), (52, 122)]):
        y = (92 + i * 44) * s
        if i == 1:
            parts.append(
                f'<path d="M{x0 * s} {y}H{x1 * s}" stroke="#FFFFFF" stroke-opacity=".28" '
                f'stroke-width="{16 * s}" stroke-linecap="round"/>'
            )
            parts.append(
                f'<path d="M{(x0 - 6) * s} {y + 2 * s}C{90 * s} {y - 4 * s} {140 * s} {y + 5 * s} {(x1 + 14) * s} {y - 3 * s}" '
                f'fill="none" stroke="{PAPER}" stroke-width="{9 * s}" stroke-linecap="round"/>'
            )
        else:
            parts.append(
                f'<path d="M{x0 * s} {y}H{x1 * s}" stroke="#FFFFFF" stroke-opacity=".28" '
                f'stroke-width="{16 * s}" stroke-linecap="round"/>'
            )
    # The tip sits where the strike ends.
    parts.append(pencil(150 * s, 180 * s, 118 * s, -50, PAPER, "#C3D3F4", BLUE_DEEP))
    return "\n  ".join(parts)


DEFS = f"""<defs>
    <linearGradient id="bp-tile" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#2E66E6"/>
      <stop offset="1" stop-color="{BLUE_DEEP}"/>
    </linearGradient>
  </defs>"""


def svg(w: int, h: int, body: str, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'role="img" aria-label="{title}">\n  <title>{title}</title>\n  {DEFS}\n  {body}\n</svg>\n'
    )


def strike(x0: float, x1: float, y: float, w: float = 3.2, color: str = BLUE) -> str:
    mid = (x0 + x1) / 2
    return (
        f'<path d="M{x0 - 4:.1f} {y + 1.5:.1f}Q{mid:.1f} {y - 3:.1f} {x1 + 2:.1f} {y - 0.5:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round"/>'
    )


def manuscript(x: float, y: float, size: float, lead: float) -> tuple[str, float]:
    """Three lines of edited copy. Returns the SVG and the block's width."""
    f = font("serif")
    parts: list[str] = []
    width = 0.0

    def run(segments, ly):
        nonlocal width
        cx = x
        for seg, style in segments:
            w = f.width(seg, size)
            parts.append(text("serif", seg, cx, ly, size, MUTED if style == "cut" else INK))
            if style == "cut":
                parts.append(strike(cx, cx + w - f.width(" ", size) * (seg.endswith(" ")), ly - size * 0.28))
            cx += w
        width = max(width, cx - x)
        return cx

    hand = size * 1.02
    # Line 1: cut the puffery, keep the noun.
    ly = y
    run([("Our ", "keep"), ("groundbreaking ", "cut"), ("calendar now", "keep")], ly)
    gx = x + f.width("Our ", size)
    gw = f.width("groundbreaking", size)
    parts.append(text("hand", "shared", gx + gw / 2, ly - size * 0.95, hand, BLUE, anchor="middle"))
    # Line 2: the fact stays.
    ly += lead
    run([("syncs ", "keep"), ("seamlessly ", "cut"), ("in under 5 seconds.", "keep")], ly)
    # Line 3: an unsupported claim gets a query, not an invented source.
    ly += lead
    cx = run([("Trusted by ", "keep"), ("industry experts", "keep"), (".", "keep")], ly)
    ux0 = x + f.width("Trusted by ", size)
    ux1 = ux0 + f.width("industry experts", size)
    parts.append(
        f'<path d="M{ux0:.1f} {ly + size * 0.16:.1f}Q{(ux0 + ux1) / 2:.1f} {ly + size * 0.26:.1f} {ux1:.1f} {ly + size * 0.13:.1f}" '
        f'fill="none" stroke="{BLUE}" stroke-width="2.6" stroke-linecap="round"/>'
    )
    parts.append(text("hand", "who?", cx + size * 0.55, ly - size * 0.02, hand, BLUE))
    width = max(width, cx - x + size * 0.55 + font("hand").width("who?", hand))
    return "\n  ".join(parts), width


def ruled(x0: float, x1: float, y0: float, y1: float, step: float) -> str:
    ys = []
    y = y0
    while y <= y1:
        ys.append(f"M{x0} {y:.1f}H{x1}")
        y += step
    return f'<path d="{"".join(ys)}" stroke="{RULE}" stroke-width="1"/>'


def wordmark(x: float, baseline: float, size: float) -> tuple[str, float]:
    f = font("serif")
    w1 = f.width("Blue ", size)
    parts = [
        text("serif", "Blue", x, baseline, size, BLUE),
        text("serif-italic", "Pencil", x + w1, baseline, size, INK),
    ]
    return "\n  ".join(parts), w1 + font("serif-italic").width("Pencil", size)


def tile(x: float, y: float, size: float) -> str:
    return f'<g transform="translate({x} {y})">\n  {mark(size)}\n  </g>'


TAGLINE = "An agent skill that edits prose so it reads clear, specific, and human."
TAGLINE_2 = "It cuts the habits. It keeps the facts."


def banner() -> str:
    w, h = 1280, 400
    body = [
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="28" fill="{PAPER}" stroke="{PAPER_EDGE}" stroke-width="2"/>',
        f'<path d="M96 2V{h - 2}" stroke="#E9B7B0" stroke-width="1.5"/>',
    ]
    body.append(tile(140, 92, 112))
    wm, _ = wordmark(276, 178, 104)
    body.append(wm)
    body.append(text("sans", TAGLINE, 142, 260, 21, MUTED))
    body.append(text("sans", TAGLINE_2, 142, 294, 21, MUTED))
    body.append(text("mono", "npx skills add danjdewhurst/blue-pencil", 142, 344, 17, BLUE_DEEP))
    lead = 54
    base = 156
    body.append(ruled(860, w - 2, base + 9, base + 9 + 2 * lead, lead))
    ms, _ = manuscript(870, base, 28, lead)
    body.append(ms)
    return svg(w, h, "\n  ".join(body), "Blue Pencil: an agent skill that edits prose")


def social() -> str:
    w, h = 1280, 640
    lead = 56
    base = 412
    body = [
        f'<rect width="{w}" height="{h}" fill="{PAPER}"/>',
        ruled(0, w, base + 10 - 6 * lead, base + 10 + 3 * lead, lead),
        f'<path d="M120 0V{h}" stroke="#E9B7B0" stroke-width="2"/>',
    ]
    body.append(tile(176, 68, 124))
    wm, _ = wordmark(330, base - 4 * lead, 120)
    body.append(wm)
    body.append(text("sans", TAGLINE, 180, base - 3 * lead, 27, MUTED))
    body.append(text("sans", TAGLINE_2, 180, base - 2 * lead, 27, MUTED))
    ms, _ = manuscript(180, base, 32, lead)
    body.append(ms)
    body.append(text("mono", "github.com/danjdewhurst/blue-pencil", w - 72, base + 3 * lead, 20, BLUE_DEEP, anchor="end"))
    return svg(w, h, "\n  ".join(body), "Blue Pencil: an agent skill that edits prose")


def logo() -> str:
    return svg(256, 256, mark(256), "Blue Pencil")


def find_chrome() -> str | None:
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def render(svg_path: Path, png_path: Path, w: int, h: int, scale: int = 1) -> None:
    chrome = find_chrome()
    if not chrome:
        raise SystemExit(f"{png_path.name}: no Chrome found; set CHROME to its path")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(
            "<!doctype html><style>html,body{margin:0;background:transparent}"
            f"img{{display:block;width:{w}px;height:{h}px}}</style>"
            f'<img src="{svg_path.resolve().as_uri()}">'
        )
        subprocess.run(
            [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
             "--default-background-color=00000000", f"--force-device-scale-factor={scale}",
             f"--window-size={w},{h}", f"--screenshot={png_path}", page.as_uri()],
            check=True, capture_output=True, timeout=60,
        )
    print(f"wrote {png_path}")


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    outputs = {"logo.svg": logo(), "banner.svg": banner(), "social-preview.svg": social()}
    for name, content in outputs.items():
        (ASSETS / name).write_text(content)
        print(f"wrote assets/{name}")
    skill_assets = ROOT / "skills" / "blue-pencil" / "assets"
    skill_assets.mkdir(exist_ok=True)
    (skill_assets / "icon.svg").write_text(outputs["logo.svg"])
    print("wrote skills/blue-pencil/assets/icon.svg")
    render(ASSETS / "social-preview.svg", ASSETS / "social-preview.png", 1280, 640)


if __name__ == "__main__":
    main()
