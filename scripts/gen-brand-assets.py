#!/usr/bin/env python3
"""Generate Culprit's brand SVGs from one shared construction.

The mark has **one geometry and one paint**: a C-shaped ring wearing the
brand sweep — vermillion at the top, carried on to magenta, violet and blue —
with one vermillion square cell sitting in its aperture. Every surface
carries that same mark: the README header, the lockup, the avatar plate, the
favicon, and the app itself (`LogoMark.vue`).

Text is drawn as paths, never as `<text>` with a font stack: GitHub
sanitises repo-served SVG and will not load an external font, so a
`font-family` stack would silently fall back to whatever the viewer's
machine has. The wordmark and the tagline come from the two OFL faces in
`assets/fonts/`; the app's own Geist face stays where it is.

The generator also builds the app's self-hosted woff2 files from the OFL
source faces in `assets/fonts/` — the wordmark's and the sidebar menu's — so
`--check` covers them and a change to a source face cannot leave a stale
binary behind.

    python3 scripts/gen-brand-assets.py            # writes assets/*.svg
    python3 scripts/gen-brand-assets.py --check    # exits 1 if out of date

Needs `fonttools` + `brotli` (pip install fonttools brotli).
"""
from __future__ import annotations

import math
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

# The brand palette. Ink, paper, one vermillion, and the sweep the mark is
# painted with. The app UI keeps DESIGN.md's signal colours — the mark is
# the one place the brand's hues are allowed to show, and they are the same
# hues in every surface.
PAPER = "#F4F1EA"      # the paper — text on dark surfaces
RED = "#E5482C"        # the cell — the only accent
EDGE = "#3E4042"       # PAPER at 22% over INK, as a flat fill: a tile's
                       # hairline without a stroke

# The sweep: the vermillion the cell wears, carried on to magenta, violet and
# blue. One set of stops for every surface — the README plate, the app's
# header, the favicon. On paper the lightest step is 3.5:1 and on ink 4.9:1.
# That is graphic, not body copy.
SWEEP = ("#E5482C", "#E0407F", "#9B4DFF", "#3A78FF")

# ── the mark, as the app draws it ────────────────────────────────────────────
# A 256-unit box (the same numbers LogoMark.vue carries, so the two cannot
# drift). Ring: outer radius 112, stroke 40, cut by a vertical face 48 units
# right of centre. Cell: 64×64, its left edge on that face, its right edge on
# the ring's outer extent, centred on the horizontal axis. The mark's bounding
# box is 224×224 and centred in the box — 6.25% clear space on every side.
#
# This geometry is shared by both tiers. Only the paint differs.
MARK_VB = 256.0
M = MARK_VB / 2         # centre
RING_R = 112.0          # outer radius
RING_W = 40.0           # stroke
CUT_X = 176.0           # the cut: 48 right of centre
CELL = 64.0             # the culprit


def n(v: float) -> str:
    """A coordinate with at most two decimals and no trailing zeros — so the
    path the app's LogoMark.vue carries is byte-for-byte this one."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def ring_path() -> str:
    """The ring as one closed outline: outer arc counter-clockwise from the
    top of the cut to the bottom, the cut's lower face, inner arc back."""
    ro, ri = RING_R, RING_R - RING_W
    d = CUT_X - M
    yo, yi = math.sqrt(ro * ro - d * d), math.sqrt(ri * ri - d * d)
    return (
        f"M{n(CUT_X)} {n(M - yo)} A{n(ro)} {n(ro)} 0 1 0 {n(CUT_X)} {n(M + yo)} "
        f"L{n(CUT_X)} {n(M + yi)} A{n(ri)} {n(ri)} 0 1 1 {n(CUT_X)} {n(M - yi)} Z"
    )


RING_D = ring_path()


def mark_group(cx: float, cy: float, size: float, *, fill: str, cell: str = RED) -> str:
    """The mark as an SVG <g>, scaled so the 256-unit box becomes `size`.

    `fill` is a `url(#id)` pointing at the sweep — every surface paints the
    mark the same way. The parameter stays open so the geometry can be
    reused for a flat fill if a surface ever needs one.
    """
    s = size / MARK_VB
    return (
        f'<g transform="translate({n(cx - size / 2)} {n(cy - size / 2)}) scale({s:.5f})">'
        f'<path fill="{fill}" d="{RING_D}"/>'
        f'<rect x="{n(CUT_X)}" y="{n(M - CELL / 2)}" width="{n(CELL)}" height="{n(CELL)}" fill="{cell}"/>'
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


def sweep_def(gid: str, *, horizontal: bool = False) -> str:
    """The brand sweep as a gradient over the element's own bounding box.

    `objectBoundingBox`, not `userSpaceOnUse`: the mark is drawn inside a
    transformed group, and a user-space gradient would be measured in the
    group's coordinates instead of in the shape's.
    """
    stops = "".join(
        f'<stop offset="{i / (len(SWEEP) - 1)}" stop-color="{c}"/>'
        for i, c in enumerate(SWEEP)
    )
    if horizontal:
        return f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">{stops}</linearGradient>'
    return f'<linearGradient id="{gid}" x1="0.5" y1="0" x2="0.5" y2="1">{stops}</linearGradient>'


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
    as a `transform` on the element. The tagline is filled with a gradient
    over its own bounding box, and a transform on the element would put that
    box in the wrong coordinate space.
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

# The sidebar's face. Not a brand face — a *menu* face, kept beside the brand
# ones because it is the same kind of thing: an OFL source TTF with its
# licence, from which the app's woff2 is built.
MENU_FONT = BRAND_FONTS / "BodoniModa[opsz,wght].ttf"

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

# The Latin the app renders in the *menu* face. Wider than the wordmark's:
# the sidebar spells out whole words ("Overview", "Ingress & Storage",
# "What changed"), not just the product name and initials.
MENU_WEBFONT_CHARSET = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    " .,:;!?()[]{}'\"&@#%*+-=/<>_|~`^$"
    "·×÷±°µ"
)

# The optical size the menu face is **pinned** to.
#
# Bodoni Moda has an `opsz` axis (6–96). Left on `auto`, the browser sets it
# from the font-size — and at the sidebar's 14px that lands on `opsz 14`,
# whose hairlines are cut for 14pt display, not for 14 *pixels*. Measured in
# Chromium at 14px: `opsz 14` thins the hairline strokes to the point where
# "Overview" and "Ingress & Storage" lose their thin strokes against a dark
# ground, while `opsz 11` (the face's own text default) keeps them.
#
# So the axis is pinned to 11 here, in the *font*, rather than per element:
# one number, in one place, and no stylesheet rule to forget.
MENU_OPSZ = 11

# The source face's own `head` timestamps, pinned so the generated woff2 is
# byte-for-byte reproducible. fontTools would otherwise stamp the wall clock
# into `head.modified` and `--check` would never come out clean.
SOURCE_HEAD_TIMESTAMPS = (3642440244, 3654063773)

# The same, for the menu face. Instancing the `opsz` axis rewrites `head`, so
# these are captured from the *pinned* face rather than the source — but the
# source and the pinned instance carry the same values here, and pinning them
# keeps a second run of this script byte-identical.
MENU_HEAD_TIMESTAMPS = (3687256206, 3784785253)

WORD = "Culprit"
TAGLINE = "Name the culprit."

WORDMARK_TRACKING = -0.008
TAGLINE_TRACKING = 0.0
GLYPH = 224.0 / MARK_VB    # the mark's ink inside its 256-unit box

# Proportions, in the reference's terms: the mark and the wordmark are centred
# as one group, the tagline is centred beneath it.
MARK_PX = 132             # the mark's box in the header
WORD_CAP = 74             # the wordmark's cap height
TAG_X = 30                # the tagline's x-height
HEADER_GAP = 26           # between the mark and the wordmark
TAG_GAP = 34              # between the group and the tagline
HEADER_PAD = 40
HEADER_W = 1280


def gen_logo_mark() -> str:
    """256×256 plate — avatars, app icons, anywhere the mark stands alone."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256" '
        'role="img" aria-label="Culprit"><title>Culprit</title>'
        f'{tile(0, 0, 256, 56, 4)}'
        f'{sweep_def("mk")}'
        f'{mark_group(M, M, 176, fill="url(#mk)")}'
        "</svg>\n"
    )


def gen_logo_lockup() -> str:
    """Mark + wordmark on a dark plate, for places that want the name next to
    the symbol."""
    word_face = face(WORDMARK_FONT)
    h, pad, mark, gap = 140, 32, 92, 22
    size = WORD_CAP / word_face.cap_ratio
    w = text_width(WORD, face=word_face, size=size, tracking=WORDMARK_TRACKING)
    width = pad + mark + gap + w + pad
    word_d = text_path(
        WORD, face=word_face, size=size,
        x=pad + mark + gap, y=h / 2 + WORD_CAP / 2, tracking=WORDMARK_TRACKING,
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {h}" '
        f'width="{width:.0f}" height="{h}" role="img" aria-label="Culprit"><title>Culprit</title>'
        f'<rect width="{width:.0f}" height="{h}" fill="{INK}"/>'
        f'{sweep_def("mk")}'
        f'{mark_group(pad + mark / 2, h / 2, mark, fill="url(#mk)")}'
        f'<path fill="{PAPER}" d="{word_d}"/>'
        "</svg>\n"
    )


def gen_header(dark: bool) -> str:
    """The README hero: the painted mark and the wordmark centred as one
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

    word_d = text_path(
        WORD, face=word_face, size=word_size,
        x=x0 + glyph + HEADER_GAP, y=cy + WORD_CAP / 2, tracking=WORDMARK_TRACKING,
    )
    tag_d = text_path(
        TAGLINE, face=tag_face, size=tag_size,
        x=(HEADER_W - tag_w) / 2, y=top + MARK_PX + TAG_GAP + TAG_X, tracking=TAGLINE_TRACKING,
    )
    height = round(top + MARK_PX + TAG_GAP + TAG_X + tag_size * 0.28 + HEADER_PAD)

    fg = PAPER if dark else INK
    label = f"Culprit. {TAGLINE}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {HEADER_W} {height}" '
        f'width="{HEADER_W}" height="{height}" role="img" aria-label="{label}">'
        f'<title>{label}</title>'
        f'<rect width="{HEADER_W}" height="{height}" rx="28" fill="{INK if dark else PAPER}"/>'
        f'{sweep_def("mk")}'
        f'{sweep_def("tag", horizontal=True)}'
        f'{mark_group(x0 + glyph / 2, cy, MARK_PX, fill="url(#mk)")}'
        f'<path fill="{fg}" d="{word_d}"/>'
        f'<path fill="url(#tag)" d="{tag_d}"/>'
        "</svg>\n"
    )


def gen_readme_header_light() -> str:
    return gen_header(dark=False)


def gen_readme_header_dark() -> str:
    return gen_header(dark=True)


def gen_favicon() -> str:
    """frontend/public/logo.svg — the browser tab.

    The same painted mark as every other surface, on a plate. A 16px tab is
    small, but the sweep survives it: four stops over the ring's own
    bounding box still read as four at that size, and a flat mark would be
    the one surface carrying an identity the app itself no longer uses.
    """
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32" '
        'role="img" aria-label="Culprit"><title>Culprit</title>'
        f'{tile(0, 0, 32, 7, 0.75)}'
        f'{sweep_def("mk")}'
        f'{mark_group(16, 16, 24, fill="url(#mk)")}'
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


def gen_menu_webfont() -> bytes:
    """frontend/public/fonts/bodoni-moda-menu.woff2 — the sidebar's face.

    Bodoni Moda is the face the reference implementation (FreeHand) uses for
    its wordmark: a didone — high stroke contrast, hairline serifs, ball
    terminals. The sidebar is where a reader looks least often and reads most
    mechanically, so it is the one place a display face can earn its keep
    without getting in the way of the log stage.

    Two things about this font are not cosmetic:

    **The `opsz` axis is pinned, not left on `auto`.** Left on `auto`, the
    browser derives it from the font-size, and at the sidebar's 14px that is
    `opsz 14` — hairlines cut for 14pt display, which at 14 *pixels* are
    one subpixel wide and drop out against the dark ground. Pinning the axis
    to 11 (the face's own text default) keeps them. Pinning happens in the
    font rather than per element so there is no stylesheet rule to forget.

    **The `wght` axis stays live.** Pinning one axis must not collapse the
    other — the sidebar needs 400 for resting labels and 600 for the current
    one, and a static instance would mean two files.

    Subset to Latin, like the wordmark face: this face carries the sidebar's
    *Latin* labels only. The Chinese labels fall back to Songti SC (see the
    `font-menu` stack in tailwind.config.js), so shipping CJK glyphs here
    would be dead weight — this face has none to ship.
    """
    import io

    from fontTools.subset import Options, Subsetter
    from fontTools.varLib import instancer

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

    # **Subset first, then pin `opsz`.** The order matters: instancing the
    # `opsz` axis rewrites `gvar`, and the rewrite drops the entries for
    # glyphs that have no variation on that axis — leaving `gvar` shorter
    # than the glyph order. fontTools' subsetter then indexes `gvar` by the
    # full glyph order and dies with `KeyError: 'plus'`.
    #
    # Subsetting the un-instanced font first keeps `gvar` consistent, and
    # pinning afterwards is a no-op on the axes we kept.
    font = TTFont(str(MENU_FONT))
    subsetter = Subsetter(options=opts)
    subsetter.populate(text=MENU_WEBFONT_CHARSET)
    subsetter.subset(font)

    # Pin the optical size, keep the weight axis.
    font = instancer.instantiateVariableFont(
        font,
        {"opsz": MENU_OPSZ},
        inplace=False,
        updateFontNames=False,
    )

    font.flavor = "woff2"

    # Same reproducibility contract as the wordmark face: pin the timestamps
    # to the source face's own values so two runs produce identical bytes.
    font.recalcTimestamp = False
    font["head"].created = MENU_HEAD_TIMESTAMPS[0]
    font["head"].modified = MENU_HEAD_TIMESTAMPS[1]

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
    ROOT / "frontend" / "public" / "fonts" / "bodoni-moda-menu.woff2": gen_menu_webfont,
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
