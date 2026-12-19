#!/usr/bin/env python3
"""Generate Culprit's brand SVGs from one shared construction.

The mark has **one geometry and one paint**: one stroke traces a rounded
square C, its lower arm stops short of the right edge, and the last cell —
the culprit — sits there, detached, in vermillion. Flat fills, no gradients.
Every surface carries that same mark: the README header, the lockup, the
avatar plate, the favicon, and the app itself (`LogoMark.vue`).

Text is drawn as paths, never as `<text>` with a font stack: GitHub
sanitises repo-served SVG and will not load an external font, so a
`font-family` stack would silently fall back to whatever the viewer's
machine has. The wordmark and the tagline come from the two OFL faces in
`assets/fonts/`; the app's own Geist face stays where it is.

    python3 scripts/gen-brand-assets.py            # writes assets/*.svg
    python3 scripts/gen-brand-assets.py --check    # exits 1 if out of date

Needs `fonttools` + `brotli` (pip install fonttools brotli).
"""
from __future__ import annotations

import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
BRAND_FONTS = ROOT / "assets" / "fonts"
OUT = ROOT / "assets"

# The app's palette (DESIGN.md → Colors).
INK = "#0B0E13"        # cockpit-dark      — page ground, and the mark on light surfaces

# The app's secondary text on each ground — the README header's tagline
# (DESIGN.md → Colors). Both pass 4.5:1 on their own ground.
DIM = "#A6ADB9"        # cockpit-ink-dim   — secondary text on dark
DAY_DIM = "#4E4E56"    # daylight-ink-dim  — secondary text on light

# The brand palette. Ink, paper, one vermillion — nothing else. The app UI
# keeps DESIGN.md's signal colours; the mark's cell is the one place a brand
# hue shows, and it is the same hue on every surface.
PAPER = "#F4F1EA"      # the paper — the mark and text on dark surfaces
RED = "#E5482C"        # the cell — the only accent
EDGE = "#3E4042"       # PAPER at 22% over INK, as a flat fill: a tile's
                       # hairline without a stroke

# ── the mark, as the app draws it ────────────────────────────────────────────
# A 256-unit box (the same numbers LogoMark.vue carries, so the two cannot
# drift). One stroke 44 wide traces a rounded square 200 across: the C. Its
# outer corners are 72, its inner ones 28. The upper arm runs the full width;
# the lower arm stops 16 short of the right edge, and the last cell — the
# culprit — sits there, detached, as wide as the stroke. The mark's ink is
# 200×200 and centred in the box — 28 units of clear space on every side.
MARK_VB = 256.0
STROKE = 44.0           # the arm's width — and the cell's side
EXTENT = 200.0          # the mark's ink, both ways
INSET = 28.0            # clear space: (MARK_VB - EXTENT) / 2
RADIUS = 72.0           # outer corner radius; the inner one is RADIUS - STROKE
GAP = 16.0              # between the lower arm's end and the cell


def n(v: float) -> str:
    """A coordinate with at most two decimals and no trailing zeros — so the
    path the app's LogoMark.vue carries is byte-for-byte this one."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def track_path() -> str:
    """The C as one closed outline: from the upper arm's tip down the outside
    and round both outer corners, along the lower arm to where it stops, then
    back up the inside."""
    x0, y0 = INSET, INSET
    x1, y1 = INSET + EXTENT, INSET + EXTENT
    ri = RADIUS - STROKE
    xo = x1 - STROKE - GAP
    return (
        f"M{n(x1)} {n(y0)} H{n(x0 + RADIUS)} A{n(RADIUS)} {n(RADIUS)} 0 0 0 {n(x0)} {n(y0 + RADIUS)} "
        f"V{n(y1 - RADIUS)} A{n(RADIUS)} {n(RADIUS)} 0 0 0 {n(x0 + RADIUS)} {n(y1)} H{n(xo)} V{n(y1 - STROKE)} "
        f"H{n(x0 + RADIUS)} A{n(ri)} {n(ri)} 0 0 1 {n(x0 + STROKE)} {n(y1 - RADIUS)} V{n(y0 + RADIUS)} "
        f"A{n(ri)} {n(ri)} 0 0 1 {n(x0 + RADIUS)} {n(y0 + STROKE)} H{n(x1)} Z"
    )


TRACK_D = track_path()
CELL_X = INSET + EXTENT - STROKE   # the cell's left edge: the box's right edge less its own side
CELL_Y = INSET + EXTENT - STROKE


def mark_group(cx: float, cy: float, size: float, *, fill: str, cell: str = RED) -> str:
    """The mark as an SVG <g>, scaled so the 256-unit box becomes `size`.

    `fill` is the C's colour: ink on paper, paper on ink, and `currentColor`
    in the app, where the mark follows the theme. The cell is always the
    vermillion.
    """
    s = size / MARK_VB
    return (
        f'<g transform="translate({n(cx - size / 2)} {n(cy - size / 2)}) scale({s:.5f})">'
        f'<path fill="{fill}" d="{TRACK_D}"/>'
        f'<rect x="{n(CELL_X)}" y="{n(CELL_Y)}" width="{n(STROKE)}" height="{n(STROKE)}" fill="{cell}"/>'
        "</g>"
    )


def tile(x: float, y: float, size: float, radius: float, edge: float) -> str:
    """A rounded plate with a hairline edge, as two flat fills. Without the
    edge a dark plate disappears into any dark surface."""
    return (
        f'<rect x="{n(x)}" y="{n(y)}" width="{n(size)}" height="{n(size)}" rx="{n(radius)}" fill="{EDGE}"/>'
        f'<rect x="{n(x + edge)}" y="{n(y + edge)}" width="{n(size - 2 * edge)}" height="{n(size - 2 * edge)}" '
        f'rx="{n(radius - edge)}" fill="{INK}"/>'
    )


# ── text as paths ────────────────────────────────────────────────────────────
_faces: dict[Path, "Face"] = {}


class Face:
    """A font plus the two metrics the logo work needs.

    A wordmark is sized against its cap height and a tagline against its
    x-height — both as a fraction of the em — because that is what the eye
    compares, not the em.
    """

    def __init__(self, path: Path) -> None:
        font = TTFont(str(path))
        self.font = font
        self.upm = font["head"].unitsPerEm
        os2 = font["OS/2"]
        self.cap = os2.sCapHeight or round(0.7 * self.upm)
        self.xh = getattr(os2, "sxHeight", 0) or round(0.5 * self.upm)
        self.glyphs = font.getGlyphSet()
        self.cmap = font.getBestCmap()
        self.hmtx = font["hmtx"]

    @property
    def cap_ratio(self) -> float:
        return self.cap / self.upm

    @property
    def x_ratio(self) -> float:
        return self.xh / self.upm


def face(path: Path) -> Face:
    if path not in _faces:
        _faces[path] = Face(path)
    return _faces[path]


def rounded(n: float) -> str:
    """A coordinate with at most two decimals and no trailing zeros.

    A scaled copy of the font's own outlines is fractional everywhere, and
    SVGPathPen writes every digit: the header grows by 40 KB and nobody can
    read it. Rounding a control point moves the curve by at most a hundredth
    of a pixel, which is under the size of the pixels it is drawn on.
    """
    s = f"{n:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def text_path(text: str, *, face: Face, size: float,
              x: float, y: float, tracking: float = 0.0) -> str:
    """`text` as one <path>, baseline at `y`, starting at `x`.

    `tracking` is in em (CSS letter-spacing semantics): extra advance after
    every glyph, including the last — which is what the browser does, so the
    optical right edge matches a CSS-rendered wordmark.

    Each glyph is drawn through a TransformPen that carries the running pen
    position; drawing them all into one pen without it would stack every
    glyph on the origin.

    The scale and the flip are **baked into the coordinates** rather than left
    as a `transform` on the element: the path is then the whole story, in
    the SVG's own user space, and nothing downstream has to undo a transform
    to know where a letter is.
    """
    upm = face.upm
    scale = size / upm
    pen = SVGPathPen(face.glyphs, ntos=rounded)
    cursor = 0.0
    for ch in text:
        gname = face.cmap.get(ord(ch))
        if gname is None:
            continue
        face.glyphs[gname].draw(
            TransformPen(pen, (scale, 0, 0, -scale, x + cursor * scale, y))
        )
        cursor += face.hmtx[gname][0] + tracking * upm
    return pen.getCommands()


def text_width(text: str, *, face: Face, size: float, tracking: float = 0.0) -> float:
    """Advance width of `text` in px, matching `text_path`'s layout."""
    upm = face.upm
    scale = size / upm
    w = 0.0
    for ch in text:
        gname = face.cmap.get(ord(ch))
        if gname is None:
            continue
        w += (face.hmtx[gname][0] + tracking * upm) * scale
    return w


# ── assets ───────────────────────────────────────────────────────────────────
# The brand's two faces live beside the brand assets, in `assets/fonts/`,
# with their OFL texts. The app's own Geist face stays where it is: the app
# has no brand typography.
WORDMARK_FONT = BRAND_FONTS / "dm-serif-display-regular.ttf"
TAGLINE_FONT = BRAND_FONTS / "kaushan-script-regular.ttf"

# The Latin the app renders in the wordmark face: the wordmark itself, the
# Latin capitals and digits (K8s terms, counts), and the punctuation that
# appears next to them.
WORDMARK_WEBFONT_CHARSET = (
    "Culprit"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    " .,:;!?()[]{}'\"&@#%*+-=/<>_|~`^$"
)

# The source face's own `head` timestamps, pinned so the generated woff2 is
# byte-for-byte reproducible. fontTools would otherwise stamp the wall clock
# into `head.modified` and `--check` would never come out clean.
SOURCE_HEAD_TIMESTAMPS = (3642440244, 3654063773)

WORD = "Culprit"
TAGLINE = "Name the culprit."

WORDMARK_TRACKING = -0.008
TAGLINE_TRACKING = 0.0
GLYPH = EXTENT / MARK_VB   # the mark's ink inside its 256-unit box

# Proportions, in the reference's terms: the mark and the wordmark are centred
# as one group, the tagline is centred beneath it.
MARK_PX = 148             # the mark's box in the header
WORD_CAP = 74             # the wordmark's cap height
TAG_X = 30                # the tagline's x-height
HEADER_GAP = 26           # between the mark and the wordmark
TAG_GAP = 42              # between the mark's ink and the tagline's x-height
HEADER_PAD = 40
HEADER_W = 1280


def gen_logo_mark() -> str:
    """256×256 plate — avatars, app icons, anywhere the mark stands alone."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256" '
        'role="img" aria-label="Culprit"><title>Culprit</title>'
        f'{tile(0, 0, 256, 56, 4)}'
        f'{mark_group(MARK_VB / 2, MARK_VB / 2, 198, fill=PAPER)}'
        "</svg>\n"
    )


def gen_logo_lockup() -> str:
    """Mark + wordmark on a dark plate, for places that want the name next to
    the symbol."""
    word_face = face(WORDMARK_FONT)
    h, pad, mark, gap = 140, 32, 104, 28
    ink = mark * GLYPH      # the mark's ink is narrower than its box; pad and gap measure ink
    size = WORD_CAP / word_face.cap_ratio
    w = text_width(WORD, face=word_face, size=size, tracking=WORDMARK_TRACKING)
    width = pad + ink + gap + w + pad
    word_d = text_path(
        WORD, face=word_face, size=size,
        x=pad + ink + gap, y=h / 2 + WORD_CAP / 2, tracking=WORDMARK_TRACKING,
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {h}" '
        f'width="{width:.0f}" height="{h}" role="img" aria-label="Culprit"><title>Culprit</title>'
        f'<rect width="{width:.0f}" height="{h}" fill="{INK}"/>'
        f'{mark_group(pad + ink / 2, h / 2, mark, fill=PAPER)}'
        f'<path fill="{PAPER}" d="{word_d}"/>'
        "</svg>\n"
    )


def gen_header(dark: bool) -> str:
    """The README hero: the mark and the wordmark centred as one
    group, the tagline centred beneath, on its own plate.

    The plate is not decoration. GitHub's theme is a site setting, while
    `<picture>` chooses on the browser's `prefers-color-scheme`, and the two
    are independent: a dark GitHub on a light OS gets the light header. With
    a plate under each, all four combinations are legible. The old banner
    carried one for the same reason.
    """
    word_face = face(WORDMARK_FONT)
    tag_face = face(TAGLINE_FONT)

    word_size = WORD_CAP / word_face.cap_ratio
    tag_size = TAG_X / tag_face.x_ratio
    word_w = text_width(WORD, face=word_face, size=word_size, tracking=WORDMARK_TRACKING)
    tag_w = text_width(TAGLINE, face=tag_face, size=tag_size, tracking=TAGLINE_TRACKING)

    glyph = MARK_PX * GLYPH
    group_w = glyph + HEADER_GAP + word_w
    x0 = (HEADER_W - group_w) / 2
    top = HEADER_PAD
    cy = top + MARK_PX / 2
    ink_bottom = cy + glyph / 2   # the box is taller than the ink; the tagline hangs off the ink

    word_d = text_path(
        WORD, face=word_face, size=word_size,
        x=x0 + glyph + HEADER_GAP, y=cy + WORD_CAP / 2, tracking=WORDMARK_TRACKING,
    )
    tag_d = text_path(
        TAGLINE, face=tag_face, size=tag_size,
        x=(HEADER_W - tag_w) / 2, y=ink_bottom + TAG_GAP + TAG_X, tracking=TAGLINE_TRACKING,
    )
    height = round(ink_bottom + TAG_GAP + TAG_X + tag_size * 0.28 + HEADER_PAD)

    fg = PAPER if dark else INK
    dim = DIM if dark else DAY_DIM
    label = f"Culprit. {TAGLINE}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {HEADER_W} {height}" '
        f'width="{HEADER_W}" height="{height}" role="img" aria-label="{label}">'
        f'<title>{label}</title>'
        f'<rect width="{HEADER_W}" height="{height}" rx="28" fill="{INK if dark else PAPER}"/>'
        f'{mark_group(x0 + glyph / 2, cy, MARK_PX, fill=fg)}'
        f'<path fill="{fg}" d="{word_d}"/>'
        f'<path fill="{dim}" d="{tag_d}"/>'
        "</svg>\n"
    )


def gen_readme_header_light() -> str:
    return gen_header(dark=False)


def gen_readme_header_dark() -> str:
    return gen_header(dark=True)


def gen_favicon() -> str:
    """frontend/public/logo.svg — the browser tab.

    The same flat mark as every other surface, on a plate.
    """
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32" '
        'role="img" aria-label="Culprit"><title>Culprit</title>'
        f'{tile(0, 0, 32, 7, 0.75)}'
        f'{mark_group(16, 16, 27, fill=PAPER)}'
        "</svg>\n"
    )


def gen_wordmark_webfont() -> bytes:
    """frontend/public/fonts/dm-serif-display-regular.woff2 — the wordmark face
    as the app serves it.

    The app renders its wordmark in text, not as an SVG path, so it needs the
    font itself. It is **self-hosted** like the rest of the app's type (the
    product runs on 内网 with no CDN), so the woff2 is built here rather than
    hand-placed: `--check` then covers it, and a change to the source face
    cannot leave a stale binary behind.

    Subset, not the whole face: the app's Latin text is the wordmark and a
    few K8s terms. The Reserved Font Name is `Source` and this font does not
    use it — the family stays `DM Serif Display`, and the OFL's copyright
    line (which mentions the reserved name) is kept verbatim in the name
    table, as the licence requires.
    """
    from fontTools.subset import Options, Subsetter

    font = TTFont(str(WORDMARK_FONT))
    opts = Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.name_legacy = True
    opts.notdef_outline = True
    opts.recalc_bounds = True
    opts.drop_tables = []
    opts.hinting = True
    opts.desubroutinize = False
    opts.glyph_names = False
    opts.retain_gids = False

    subsetter = Subsetter(options=opts)
    subsetter.populate(text=WORDMARK_WEBFONT_CHARSET)
    subsetter.subset(font)

    font.flavor = "woff2"
    import io

    # `head.modified` is the wall clock: fontTools stamps it at compile time
    # unless `recalcTimestamp` is off. Two runs of this script would then
    # produce different bytes and `--check` would never come out clean. Pin
    # the timestamps to the source face's own values and turn the stamp off.
    font.recalcTimestamp = False
    font["head"].created = SOURCE_HEAD_TIMESTAMPS[0]
    font["head"].modified = SOURCE_HEAD_TIMESTAMPS[1]

    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


ASSETS = {
    "logo-mark.svg": gen_logo_mark,
    "logo-lockup.svg": gen_logo_lockup,
    "readme-header-light.svg": gen_readme_header_light,
    "readme-header-dark.svg": gen_readme_header_dark,
}

# Same construction, one file that lives with the app.
EXTRA = {
    ROOT / "frontend" / "public" / "logo.svg": gen_favicon,
    ROOT / "frontend" / "public" / "fonts" / "dm-serif-display-regular.woff2": gen_wordmark_webfont,
}


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for name, fn in ASSETS.items():
        path = OUT / name
        new = fn()
        if check:
            old = path.read_text() if path.exists() else ""
            if old != new:
                stale.append(name)
        else:
            path.write_text(new)
            print(f"wrote {path.relative_to(ROOT)} ({len(new)} bytes)")
    for path, fn in EXTRA.items():
        new = fn()
        if isinstance(new, str):
            new_bytes = new.encode()
        else:
            new_bytes = new
        if check:
            old = path.read_bytes() if path.exists() else b""
            if old != new_bytes:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(new_bytes)
            print(f"wrote {path.relative_to(ROOT)} ({len(new_bytes)} bytes)")
    if check:
        if stale:
            print("out of date:", ", ".join(stale), file=sys.stderr)
            return 1
        print("brand assets up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
