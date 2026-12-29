#!/usr/bin/env python3
"""Build the README intro video.

Two cuts of one edit: an English-narration one and a Chinese-narration one.
Same scenes, same screenshots, same subtitles -- the narration language leads
in the subtitle card and the other follows it.

    python3 scripts/build-intro-video.py --lang en
    python3 scripts/build-intro-video.py --lang zh
    python3 scripts/build-intro-video.py --lang en --check

`--check` rebuilds and compares against the committed MP4, byte for byte.
It exits 1 on a mismatch. That is the point: a change to the narration, the
screenshots or the layout shows up as a failing check rather than as a
silently different video in the README.

## What is where

The narration and both subtitle languages live in `scripts/video/narration.json`
-- one entry per sentence, with the scene it plays over. That file is the
design: which scene, which headline, which screenshot, in what order.

The voice is Kokoro, through sherpa-onnx. The model is not in the repo (it is
large); it is downloaded to `~/.cache/culprit-video/` on first run:

    English   kokoro-en-v0_19         (~320 MB)
    Chinese   kokoro-multi-lang-v1_1  (~365 MB)

Both are needed for either cut: the English model ships without a lexicon and
the Chinese one carries every language's lexicon.

## Needs

    pip install pillow numpy sherpa-onnx fonttools
    ffmpeg

The CJK face is the system Simplified Chinese face. On Linux, point
`--cjk-font` at any CJK face.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
NARRATION = ROOT / "scripts" / "video" / "narration.json"
SHOTS = ROOT / "assets" / "screenshots"
VIDEO_DIR = ROOT / "assets" / "video"
CACHE = Path(os.environ.get("CULPRIT_VIDEO_CACHE", Path.home() / ".cache" / "culprit-video"))

W, H = 1920, 1080
FPS = 30
SR = 48000

# The palette, from DESIGN.md. Ink ground, card surface, hairline border,
# graphite text, and the one accent the mark wears.
INK = (11, 14, 19)
CARD = (21, 26, 35)
GRAPHITE = (43, 50, 59)
TEXT = (238, 241, 246)
MUTED = (166, 173, 185)
DIM = (110, 118, 130)
RED = (205, 76, 56)
AMBER = (245, 177, 61)
GREEN = (74, 207, 123)
BLUE = (89, 150, 247)

SERIF = ROOT / "assets" / "fonts" / "dm-serif-display-regular.ttf"
MONO_WOFF2 = ROOT / "frontend" / "public" / "fonts" / "geist-mono-variable.woff2"

MODELS = {
    # Both cuts use the multi-lang model. The English-only model ships
    # without a lexicon and its token list has no 'ᵊ', while every English
    # lexicon that exists uses it -- so the two cannot be mixed. The
    # multi-lang model carries the lexicon, the tokens and the voices that
    # go with each other.
    "en": {
        "asset": "kokoro-multi-lang-v1_1.tar.bz2",
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2",
        "dir": "kokoro-multi-lang-v1_1",
        "voice": 9,          # af_sarah
        "speed": 1.167,
    },
    "zh": {
        "asset": "kokoro-multi-lang-v1_1.tar.bz2",
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_1.tar.bz2",
        "dir": "kokoro-multi-lang-v1_1",
        "voice": 86,         # zf_086
        "speed": 1.35,
    },
}

# How long a scene runs past its narration, so the card does not snap when
# the scene changes.
TAIL = 0.17

# Where the card scenes start. The headline block sits above it; the cards
# are below, the way the film has always framed them.
CARD_TOP = 300


# ── the model cache ──────────────────────────────────────────────────────────
def model_dir(lang: str) -> Path:
    """Download and unpack the Kokoro model for `lang`, if it is not there.

    Both cuts use the same multi-lang model: it carries the lexicon, the
    tokens and the voices that belong together.
    """
    spec = MODELS[lang]
    target = CACHE / spec["dir"]
    if not (target.exists() and any(target.glob("*.onnx"))):
        _download_model(spec)
    return target


def _fetch(url: str, dest: Path, attempts: int = 4) -> None:
    """Download `url` to `dest`.

    Two things go wrong on a cold cache: some environments ship a Python
    whose CA store does not cover the release hosts, and the release host
    is slow enough that a single attempt times out. So: retry, and fall
    back to certifi's bundle on a certificate error.
    """
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            urllib.request.urlretrieve(url, dest)
            return
        except ssl.SSLCertVerificationError as exc:
            last = exc
            try:
                import certifi
            except ImportError:
                raise
            ctx = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(url, context=ctx) as resp, \
                    open(dest, "wb") as out:
                shutil.copyfileobj(resp, out)
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            dest.unlink(missing_ok=True)
            if attempt + 1 < attempts:
                time.sleep(5 * (attempt + 1))
    raise SystemExit(f"could not download {url}: {last}")


def _download_model(spec: dict) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / spec["dir"]
    if target.exists() and any(target.glob("*.onnx")):
        return
    archive = CACHE / spec["asset"]
    if not archive.exists():
        print(f"downloading {spec['asset']} ...", flush=True)
        _fetch(spec["url"], archive)
    print("unpacking ...", flush=True)
    with tarfile.open(archive, "r:bz2") as tf:
        tf.extractall(CACHE)
    archive.unlink(missing_ok=True)
    if not target.exists():
        raise SystemExit(f"model did not unpack to {target}")


# ── fonts ────────────────────────────────────────────────────────────────────
class Fonts:
    """The faces the card and the headlines are set in.

    Latin is the repo's own DM Serif Display (the wordmark's face) for the
    display lines and Geist Mono for the code-ish bits. CJK is the system
    Simplified Chinese face -- the video's Chinese line should look like the
    Chinese interface, not like a Latin face's ideographs.
    """

    # Simplified Chinese faces, in the order we prefer them. PingFang SC is
    # what the app falls back to on a modern macOS; Heiti SC is the older
    # face a macOS without PingFang still has.
    CJK_CANDIDATES = [
        # Songti first: the film's Chinese line is a serif, to match the Latin
        # headline. Heiti and PingFang are sans faces and read differently.
        ("/System/Library/Fonts/Supplemental/Songti.ttc", 6),   # Songti SC
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/System/Library/Fonts/STHeiti Medium.ttc", 1),   # Heiti SC
        ("/System/Library/Fonts/STHeiti Light.ttc", 1),    # Heiti SC Light
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/usr/share/fonts/truetype/arphic/uming.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ]

    def __init__(self, cjk: Path | None = None, cache: Path | None = None):
        self.display = ImageFont.truetype(str(SERIF), 46)
        self.display_sm = ImageFont.truetype(str(SERIF), 38)
        self.title = ImageFont.truetype(str(SERIF), 64)
        self.sub = ImageFont.truetype(str(SERIF), 27)
        self.body = ImageFont.truetype(str(SERIF), 23)
        mono = self._mono_ttf(cache)
        self.mono = ImageFont.truetype(str(mono), 19)
        self.mono_sm = ImageFont.truetype(str(mono), 23)
        cjk_path, cjk_index = self._pick_cjk(cjk)
        self.cjk = ImageFont.truetype(str(cjk_path), 35, index=cjk_index)
        self.cjk_sm = ImageFont.truetype(str(cjk_path), 35, index=cjk_index)
        self.cjk_body = ImageFont.truetype(str(cjk_path), 22, index=cjk_index)

    @staticmethod
    def _mono_ttf(cache: Path | None) -> Path:
        """Pillow cannot read woff2, and the repo ships the mono face as a
        woff2 (the webfont the frontend loads). Convert it once per build
        rather than committing a second copy of the font to the repo."""
        if not MONO_WOFF2.exists():
            raise SystemExit(f"missing mono font: {MONO_WOFF2}")
        out = (cache or ROOT / ".cache") / "geist-mono-variable.ttf"
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.exists():
            from fontTools.ttLib import TTFont
            font = TTFont(str(MONO_WOFF2))
            font.flavor = None
            font.save(str(out))
        return out

    @classmethod
    def _pick_cjk(cls, given: Path | None) -> tuple[Path, int]:
        if given:
            if not Path(given).exists():
                raise SystemExit(f"no CJK font at {given}")
            return Path(given), 0
        for path, index in cls.CJK_CANDIDATES:
            if Path(path).exists():
                return Path(path), index
        raise SystemExit(
            "no CJK font found; pass --cjk-font /path/to/font.ttc "
            "(need a Simplified Chinese face)"
        )


# ── drawing helpers ──────────────────────────────────────────────────────────
def wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    """Greedy wrap. CJK has no spaces, so break per character there."""
    lines: list[str] = []
    cur = ""
    for token in _tokens(text):
        trial = cur + token
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = token.lstrip()
    if cur:
        lines.append(cur)
    return lines


def _tokens(text: str) -> list[str]:
    """Split into wrap-atoms: words for Latin, single characters for CJK."""
    out: list[str] = []
    buf = ""
    for ch in text:
        if ord(ch) > 0x2E80:            # CJK and fullwidth punctuation
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
        elif ch == " ":
            buf += ch
            out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def gradient(size: tuple[int, int], stops) -> Image.Image:
    """A vertical gradient, the brand sweep."""
    w, h = size
    img = Image.new("RGB", (1, h))
    px = img.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        pos = t * (len(stops) - 1)
        i = min(int(pos), len(stops) - 2)
        f = pos - i
        c0, c1 = stops[i], stops[i + 1]
        px[0, y] = tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(3))
    return img.resize((w, h), Image.BILINEAR)


SWEEP = [(229, 72, 44), (224, 64, 127), (155, 77, 255), (58, 120, 255)]


def sweep_rule(width: int, height: int = 3) -> Image.Image:
    """The brand sweep as a horizontal rule, the way it runs under a headline."""
    img = Image.new("RGB", (width, 1))
    px = img.load()
    for x in range(width):
        t = x / max(width - 1, 1)
        pos = t * (len(SWEEP) - 1)
        i = min(int(pos), len(SWEEP) - 2)
        f = pos - i
        c0, c1 = SWEEP[i], SWEEP[i + 1]
        px[x, 0] = tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(3))
    return img.resize((width, height), Image.BILINEAR)


def ground() -> Image.Image:
    """The page ground: ink with a warm glow low and right."""
    base = Image.new("RGB", (W, H), INK)
    glow = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(glow)
    cx, cy, r = int(W * 0.86), int(H * 0.94), int(W * 0.55)
    for i in range(26, 0, -1):
        f = i / 26
        d.ellipse(
            [cx - r * f, cy - r * f, cx + r * f, cy + r * f],
            fill=tuple(int(INK[k] + (44 - INK[k]) * (1 - f) ** 2) for k in range(3)),
        )
    return Image.blend(base, glow, 0.5)


def mark(size: int = 120) -> Image.Image:
    """The brand mark: the C ring wearing the sweep, with the vermillion cell."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256
    m = 128 * s
    r_out, r_in = 112 * s, 72 * s
    d.ellipse([m - r_out, m - r_out, m + r_out, m + r_out], fill=(255, 255, 255, 255))
    d.ellipse([m - r_in, m - r_in, m + r_in, m + r_in], fill=(0, 0, 0, 0))
    d.rectangle([m + 48 * s, m - r_out, m + r_out, m + r_out], fill=(0, 0, 0, 0))
    ring = img.crop((0, 0, size, size))
    sweep = gradient((size, size), SWEEP)
    ring = Image.composite(sweep, Image.new("RGBA", (size, size), (0, 0, 0, 0)),
                           ring.split()[3])
    d2 = ImageDraw.Draw(ring)
    d2.rectangle([m + 48 * s, m - 32 * s, m + 112 * s, m + 32 * s],
                 fill=(229, 72, 44, 255))
    return ring


def lockup(draw: ImageDraw.ImageDraw, fonts: Fonts, x: int, y: int) -> None:
    """The wordmark: the mark, then 'Culprit' in the serif."""
    m = mark(40)
    draw._image.paste(m, (x, y), m)  # type: ignore[attr-defined]
    draw.text((x + 54, y - 2), "Culprit", font=fonts.display_sm, fill=TEXT)


# ── the subtitle card ────────────────────────────────────────────────────────
def subtitle_card(draw: ImageDraw.ImageDraw, fonts: Fonts, en: str, zh: str,
                  lead: str) -> None:
    """Draw the card: the narration language first, the other under it."""
    lead_is_en = lead == "en"
    first, second = (en, zh) if lead_is_en else (zh, en)
    f1 = fonts.sub if lead_is_en else fonts.cjk
    f2 = fonts.cjk if lead_is_en else fonts.sub

    inner = 1180
    lines1 = wrap(draw, first, f1, inner)
    lines2 = wrap(draw, second, f2, inner)

    lh1 = f1.size + 11
    lh2 = f2.size + 9
    h = 24 + len(lines1) * lh1 + len(lines2) * lh2 + 18
    y0 = H - 84 - h
    x0, x1 = (W - inner) // 2 - 30, (W + inner) // 2 + 30

    draw.rounded_rectangle([x0, y0, x1, H - 84], radius=16,
                           fill=(15, 19, 26), outline=GRAPHITE, width=2)

    y = y0 + 24
    for ln in lines1:
        tw = draw.textlength(ln, font=f1)
        draw.text(((W - tw) / 2, y), ln, font=f1, fill=TEXT)
        y += lh1
    for ln in lines2:
        tw = draw.textlength(ln, font=f2)
        draw.text(((W - tw) / 2, y), ln, font=f2, fill=MUTED)
        y += lh2


# ── scenes ───────────────────────────────────────────────────────────────────
# Each scene draws the picture behind the card. The headline block sits in the
# upper third; the picture occupies what is left. The card never overlaps the
# picture: the picture's bottom edge is the card's top edge minus a gutter.
#
# `kind` picks the layout:
#   "shot"    a screenshot of the app, cropped to its top band
#   "cards"   two side-by-side cards of the product's own facts
#   "list"    a screenshot with a bullet list beside it
#   "browser" a mock browser window (the evidence pack)
#   "code"    a code-ish block (the architecture)
#   "cover"   the wordmark, for the first and last scene
class Scene:
    def __init__(self, name: str, kind: str, head_en: str, head_zh: str,
                 shot: str | None = None, chrome: bool = True,
                 chip: str = "", chip_zh: str = ""):
        self.name = name
        self.kind = kind
        self.head_en = head_en
        self.head_zh = head_zh
        self.shot = shot
        self.chrome = chrome       # the wordmark in the top right
        self.chip = chip           # the label in the counter line
        self.chip_zh = chip_zh


# The layout of each scene, keyed by the id used in narration.json. The copy
# itself lives in narration.json, so the film and its script cannot drift.
SCENE_LAYOUT: dict[str, tuple[str, str | None]] = {
    "cover": ("cover", None),
    "verdict": ("cards", "diagnosis"),
    "overview": ("shot", "dashboard"),
    "logs": ("shot", "diagnosis"),
    "query": ("shot", "diagnosis"),
    "history": ("shot", "diagnosis"),
    "aggregate": ("shot", "aggregate-logs"),
    "checks": ("shot", "checks"),
    "changes": ("shot", "timeline"),
    "evidence": ("browser", None),
    "models": ("list", "disclosure"),
    "sending": ("shot", "disclosure"),
    "answer": ("shot", "diagnosis"),
    "mcp": ("cards", None),
    "signin": ("cards", None),
    "session": ("cards", None),
    "readonly": ("code", None),
    "languages": ("shot", "dashboard"),
    "a11y": ("shot", "palette"),
    "architecture": ("code", None),
    "closing": ("closing", None),
}


def scenes() -> list[Scene]:
    """The scene list, with its copy read from narration.json."""
    data = json.loads(NARRATION.read_text())
    out = []
    for s in data["scenes"]:
        kind, shot = SCENE_LAYOUT[s["id"]]
        out.append(Scene(
            s["id"], kind,
            s.get("headline", s.get("title", "")),
            s.get("zh", ""),
            shot=shot,
            chip=s.get("chip", ""),
            chip_zh=s.get("chip_zh", ""),
        ))
    return out


def shot_path(name: str, lang: str) -> Path:
    if lang == "zh":
        p = SHOTS / f"{name}-zh-dark.jpeg"
        if p.exists():
            return p
    return SHOTS / f"{name}-dark.jpeg"


def crop_shot(img: Image.Image, shot: Path, top: int, height: int,
              radius: int = 0, src_y: int = 159, src_x: int = 0) -> None:
    """Paste a slice of a screenshot, full width, at `top`.

    The app screenshots are 1440x900. The video shows them full-bleed at
    1920 wide, cut so the picture starts on the first content card -- the top
    bar and the page title stay above the cut, the way the film has always
    framed it.
    """
    with Image.open(shot) as src:
        src = src.convert("RGB")
        sw, sh = src.size
        band = src.crop((max(0, -src_x), src_y, sw, min(sh, src_y + height)))
        nw = W
        nh = int(band.height * nw / band.width)
        band = band.resize((nw, nh), Image.LANCZOS)
    img.paste(band, (src_x, top))


def draw_headline(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
                  scene: Scene, lang: str, index: int, total: int) -> int:
    """The scene counter and the headline block. Return the content top.

    The geometry matches the frame the film has always used: the counter sits
    at the top with a rule under the number, the headline is the serif line
    below it, and the other language rides underneath in the smaller face.
    """
    # the counter: 02 / 21 · THE VERDICT · 判定
    label = f"{index:02d} / {total:02d}"
    y = 78
    tw = draw.textlength(label, font=fonts.mono_sm)
    draw.text((98, y), label, font=fonts.mono_sm, fill=RED)
    # the rule under the number
    draw.line((98, y + 26, 98 + 28, y + 26), fill=RED, width=2)
    x = 98 + tw + 16
    draw.text((x, y), "·", font=fonts.mono_sm, fill=DIM)
    x += 16
    name_en = scene.chip
    draw.text((x, y), name_en, font=fonts.mono_sm, fill=RED)
    x += draw.textlength(name_en, font=fonts.mono_sm) + 16
    if scene.chip_zh:
        draw.text((x, y), scene.chip_zh, font=fonts.cjk_body, fill=RED)

    # the headline. In the frame the film has always used, the ink of the
    # headline starts at y=115; PIL draws from the ascender, so offset for it.
    y = 125
    head = scene.head_en if lang == "en" else scene.head_zh
    f_head = fonts.title if lang == "en" else fonts.cjk
    for ln in wrap(draw, head, f_head, 1180):
        draw.text((93, y), ln, font=f_head, fill=TEXT)
        y += f_head.size + 2
    # the other language's headline, smaller and dimmer
    other = scene.head_zh if lang == "en" else scene.head_en
    f_other = fonts.cjk_sm if lang == "en" else fonts.body
    for ln in wrap(draw, other, f_other, 1180):
        draw.text((93, y), ln, font=f_other, fill=MUTED)
        y += f_other.size + 4

    if scene.chrome:
        m = mark(40)
        img.paste(m, (W - 86 - 40, 40), m)
        draw.text((W - 86 - 40 - 14 - draw.textlength("Culprit", font=fonts.display_sm),
                   36), "Culprit", font=fonts.display_sm, fill=TEXT)

    # the brand sweep, running under the headline and into the picture
    rule = sweep_rule(660, 3)
    img.paste(rule, (0, 131))
    return 140


def panel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
          fill=CARD, outline=GRAPHITE, radius: int = 14, width: int = 2) -> None:
    draw.rounded_rectangle(list(box), radius=radius, fill=fill, outline=outline,
                           width=width)


def label(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, font,
          colour=TEXT) -> None:
    draw.text((x, y), text, font=font, fill=colour)


def render_frame(cue: dict, fonts: Fonts, lang: str, scene: Scene,
                 index: int, total: int) -> Image.Image:
    """One frame of one scene."""
    img = ground()
    draw = ImageDraw.Draw(img)

    if scene.kind == "cover":
        _cover(img, draw, fonts, lang, cue, scene)
    elif scene.kind == "closing":
        _closing(img, draw, fonts, lang, cue)
    else:
        top = draw_headline(img, draw, fonts, scene, lang, index, total)
        _scene_body(img, draw, fonts, scene, lang, top, cue)

    subtitle_card(draw, fonts, cue["en"], cue["zh"], lang)
    return img


def _closing(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
             lang: str, cue: dict) -> None:
    """The last frame: the wordmark, the promise, and where to find it."""
    m = mark(96)
    img.paste(m, ((W - 96) // 2, 190), m)
    tw = draw.textlength("Culprit", font=fonts.display)
    draw.text(((W - tw) / 2, 320), "Culprit", font=fonts.display, fill=TEXT)

    tag = "Name the culprit." if lang == "en" else "指名道姓。"
    f_tag = fonts.sub if lang == "en" else fonts.cjk
    tw = draw.textlength(tag, font=f_tag)
    draw.text(((W - tw) / 2, 320 + fonts.display.size + 20), tag, font=f_tag,
              fill=MUTED)

    promises = [
        ("SELF-HOSTED", "自托管"), ("READ-ONLY", "只读"),
        ("NO LOCK-IN", "无锁定"),
    ]
    f_p = fonts.mono_sm if lang == "en" else fonts.cjk_body
    widths = [draw.textlength(p[0 if lang == "en" else 1], font=f_p) + 34
              for p in promises]
    total = sum(widths) + 18 * (len(promises) - 1)
    x = (W - total) / 2
    y = 560
    for p, w in zip(promises, widths):
        panel(draw, (x, y, x + w, y + 40), fill=(16, 21, 29), radius=20)
        t = p[0 if lang == "en" else 1]
        tw = draw.textlength(t, font=f_p)
        draw.text((x + (w - tw) / 2, y + 11), t, font=f_p, fill=MUTED)
        x += w + 18

    url = "github.com/mcgrapeng/Culprit"
    tw = draw.textlength(url, font=fonts.mono_sm)
    draw.text(((W - tw) / 2, 652), url, font=fonts.mono_sm, fill=DIM)


def _cover(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
           lang: str, cue: dict, scene: Scene) -> None:
    """The wordmark: mark, name, tagline, and the promises."""
    m = mark(96)
    img.paste(m, ((W - 96) // 2, 250), m)
    tw = draw.textlength("Culprit", font=fonts.display)
    draw.text(((W - tw) / 2, 386), "Culprit", font=fonts.display, fill=TEXT)

    tag = scene.head_en if lang == "en" else scene.head_zh
    f_tag = fonts.sub if lang == "en" else fonts.cjk
    tw = draw.textlength(tag, font=f_tag)
    draw.text(((W - tw) / 2, 386 + fonts.display.size + 26), tag, font=f_tag,
              fill=MUTED)

    promises = [
        ("SELF-HOSTED", "自托管"), ("READ-ONLY", "只读"),
        ("NO TELEMETRY", "无遥测"), ("APACHE-2.0", "Apache-2.0"),
    ]
    f_p = fonts.mono_sm if lang == "en" else fonts.cjk_body
    widths = [draw.textlength(p[0 if lang == "en" else 1], font=f_p) + 34
              for p in promises]
    total = sum(widths) + 18 * (len(promises) - 1)
    x = (W - total) / 2
    y = 560
    for p, w in zip(promises, widths):
        panel(draw, (x, y, x + w, y + 40), fill=(16, 21, 29), radius=20)
        t = p[0 if lang == "en" else 1]
        tw = draw.textlength(t, font=f_p)
        draw.text((x + (w - tw) / 2, y + 11), t, font=f_p, fill=MUTED)
        x += w + 18


def _scene_body(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
                scene: Scene, lang: str, top: int, cue: dict) -> None:
    """The picture part of a scene."""
    kind = scene.kind

    if kind == "shot":
        crop_shot(img, shot_path(scene.shot, lang), top, 760)

    elif kind == "cards":
        _fact_cards(img, draw, fonts, scene, lang, CARD_TOP, cue)

    elif kind == "list":
        crop_shot(img, shot_path(scene.shot, lang), top, 760)
        _model_list(draw, fonts, lang, top + 30)

    elif kind == "browser":
        _evidence_pack(img, draw, fonts, lang, top)

    elif kind == "code":
        _code_block(draw, fonts, lang, top, scene)


# The facts the verdict scene compares.
def _fact_cards(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
                scene: Scene, lang: str, top: int, cue: dict) -> None:
    if scene.name == "verdict":
        left = [
            ("WHAT THE API FIELD SAYS", "API 字段说"),
            ("status.phase:  Running", "status.phase：Running"),
            ("phase describes the pod,", "phase 描述的是 Pod，"),
            ("not the container.", "而不是容器。"),
        ]
        right = [
            ("WHAT CULPRIT SAYS", "Culprit 说"),
            ("Broken", "坏了"),
            ("CrashLoopBackOff", "CrashLoopBackOff"),
            ("21,320 restarts", "21,320 次重启"),
            ("OOMKilled · exit 137", "OOMKilled · exit 137"),
        ]
        cards = (left, right)
    elif scene.name == "mcp":
        left = [
            ("THE ENDPOINT", "这个端点"),
            ("POST /mcp", "POST /mcp"),
            ("Authorization: Bearer $API_TOKEN",
             "Authorization: Bearer $API_TOKEN"),
            ("Content-Type: application/json",
             "Content-Type: application/json"),
            ("read-only", "只读"),
        ]
        right = [
            ("13 tools", "13 个工具"),
            ("cluster_overview", "cluster_overview"),
            ("list_pods", "list_pods"),
            ("get_pod", "get_pod"),
            ("list_events", "list_events"),
            ("search_logs", "search_logs"),
            ("list_workloads", "list_workloads"),
            ("list_nodes", "list_nodes"),
        ]
        cards = (left, right)
    elif scene.name == "signin":
        left = [
            ("Culprit", "Culprit"),
            ("(search)", "（搜索）"),
        ]
        right = [
            ("THREE WAYS IN", "三种登录方式"),
            ("Cluster-native credentials", "kubeconfig · API server + token"),
            ("Teleport", "proxy address · account + password"),
            ("JumpServer plugin", "your JumpServer account · 6-digit MFA code"),
        ]
        cards = (left, right)
    elif scene.name == "session":
        left = [
            ("ONE SESSION", "一个会话"),
            ("kubeconfig", "kubeconfig"),
            ("client pool", "客户端连接池"),
            ("cached reads", "缓存读取"),
        ]
        right = [
            ("session ends · logout · TTL · MAX_SESSIONS",
             "会话结束 · 登出 · TTL · MAX_SESSIONS"),
        ]
        cards = (left, right)
    else:
        cards = ([""], [""])

    cw = 700
    gap = 60
    x0 = (W - cw * 2 - gap) // 2
    for ci, entries in enumerate(cards):
        x = x0 + ci * (cw + gap)
        if scene.name == "session":
            panel(draw, (x, top + 10, x + cw, top + 120))
            label(draw, x + 26, top + 26, entries[0][0], fonts.mono_sm, RED)
            for i, e in enumerate(entries[1:]):
                label(draw, x + 26 + i * 230, top + 62, e[0],
                      fonts.mono_sm if lang == "en" else fonts.cjk_body, TEXT)
            continue
        if scene.name == "signin":
            panel(draw, (x, top + 10, x + cw, top + 430))
            label(draw, x + 26, top + 40, entries[0][0], fonts.mono_sm, MUTED)
            label(draw, x + 26, top + 78, entries[1][0],
                  fonts.mono_sm if lang == "en" else fonts.cjk_body, DIM)
            # the three ways in, each with what it needs
            for i, e in enumerate(entries[2:]):
                y = top + 140 + i * 92
                label(draw, x + 26, y, e[0],
                      fonts.mono_sm if lang == "en" else fonts.cjk_body, TEXT)
                label(draw, x + 26, y + 30, e[1],
                      fonts.mono_sm if lang == "en" else fonts.cjk_body, DIM)
            continue
        n = len(entries)
        ch = 46 + n * 34
        # the highlighted card: the one the scene is arguing about
        hot = ci == 1 and scene.name == "verdict"
        if hot:
            panel(draw, (x, top + 10, x + cw, top + 10 + ch),
                  fill=(26, 14, 10), outline=RED, radius=14, width=2)
        else:
            panel(draw, (x, top + 10, x + cw, top + 10 + ch))
        label(draw, x + 26, top + 30, entries[0][0], fonts.mono_sm,
              RED if hot else MUTED)
        # the small rule under the header
        draw.line((x + 26, top + 56, x + 46, top + 56),
                  fill=RED if hot else DIM, width=2)
        for i, e in enumerate(entries[1:]):
            big = i == 0 and scene.name in ("verdict",)
            f = fonts.sub if big else (fonts.mono_sm if lang == "en" else fonts.cjk_body)
            c = TEXT if big else MUTED
            label(draw, x + 26, top + 62 + i * 34, e[0], f, c)

    # the scene's own footnote, below the cards
    note = SCENE_NOTE.get(scene.name)
    if note:
        en, zh = note
        f = fonts.body if lang == "en" else fonts.cjk_body
        label(draw, 92, top + 300, en if lang == "en" else zh, f, MUTED)


# The line under the cards, where the scene adds one detail the narration
# does not have room for.
SCENE_NOTE = {
    "verdict": (
        "One verdict function — pods · nodes · services · workloads · "
        "ingresses · PVCs · HPAs",
        "一个判定函数，覆盖 pods、nodes、services、workloads、ingresses、PVCs 与 HPAs。",
    ),
    "readonly": (
        "Favourites and settings are written to Culprit's own SQLite file — "
        "never to the cluster.",
        "收藏与设置写入 Culprit 自己的 SQLite 文件，绝不写回集群。",
    ),
}


def _model_list(draw: ImageDraw.ImageDraw, fonts: Fonts, lang: str, top: int) -> None:
    """The models list, beside the AI panel."""
    entries = [
        ("Anthropic Claude", "Anthropic Claude"),
        ("OpenAI GPT-4o", "OpenAI GPT-4o"),
        ("Ollama (local)", "Ollama（本地）"),
        ("any OpenAI-compatible", "任意 OpenAI 兼容端点"),
    ]
    x = 96
    for i, (en, zh) in enumerate(entries):
        y = top + i * 92
        panel(draw, (x, y, x + 620, y + 74))
        label(draw, x + 22, y + 16, en if lang == "en" else zh,
              fonts.mono_sm if lang == "en" else fonts.cjk_body, TEXT)
        label(draw, x + 22, y + 44, "gpt-4o · claude · gemini · qwen",
              fonts.mono_sm, DIM)


def _evidence_pack(img: Image.Image, draw: ImageDraw.ImageDraw, fonts: Fonts,
                   lang: str, top: int) -> None:
    """The evidence pack: a browser window with one file in it."""
    x0, x1 = 300, W - 300
    y0 = top + 10
    panel(draw, (x0, y0, x1, y0 + 300), fill=(17, 21, 29), radius=14)
    # the title bar with three dots
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d = 6
        cx = x0 + 24 + i * 20
        draw.ellipse([cx - d, y0 + 18 - d, cx + d, y0 + 18 + d], fill=c)
    name = "incident-webapp-2026-01-01.html"
    tw = draw.textlength(name, font=fonts.mono_sm)
    draw.text((x1 - 40 - tw, y0 + 10), name, font=fonts.mono_sm, fill=DIM)

    f = fonts.title if lang == "en" else fonts.cjk
    label(draw, x0 + 40, y0 + 62, "incident-webapp-2026-01-01.html", f, TEXT)

    cells = [("判定", "Verdict"), ("事件", "Events"), ("日志", "Logs"),
             ("检查器发现", "Checks"), ("数据源方向", "Sources")]
    cw = (x1 - x0 - 80) // len(cells)
    for i, (zh, en) in enumerate(cells):
        cx = x0 + 40 + i * cw
        panel(draw, (cx, y0 + 140, cx + cw - 14, y0 + 200),
              fill=(26, 32, 42), radius=10)
        label(draw, cx + 16, y0 + 154, zh if lang == "zh" else en,
              fonts.cjk_body if lang == "zh" else fonts.mono_sm, TEXT)

    tags = ["single file", "opens offline", "no scripts", "no external requests"]
    tx = x0 + 40
    for t in tags:
        tw = draw.textlength(t, font=fonts.mono_sm)
        label(draw, tx, y0 + 226, t, fonts.mono_sm, MUTED)
        tx += tw + 22


def _code_block(draw: ImageDraw.ImageDraw, fonts: Fonts, lang: str, top: int,
                scene: Scene) -> None:
    """The architecture table and the read-only rule."""
    if scene.name == "readonly":
        rows = [
            ("restart", "scale", "delete"),
        ]
        label(draw, 92, top + 130, "READ-ONLY", fonts.display, TEXT)
        x = 92
        for r in rows:
            for w in r:
                tw = draw.textlength(w, font=fonts.mono_sm)
                panel(draw, (x, top + 210, x + tw + 34, top + 252),
                      fill=(30, 22, 18), outline=(70, 45, 34), radius=10)
                label(draw, x + 17, top + 222, w, fonts.mono_sm, AMBER)
                # the write verbs are struck through
                draw.line((x + 15, top + 231, x + 17 + tw, top + 231),
                          fill=RED, width=3)
                x += tw + 34 + 16
        body = ("CI fails the build if a write call appears in backend/app.",
                "一旦 backend/app 里出现写调用，CI 就让构建失败。")
        label(draw, 92, top + 290, body[0] if lang == "en" else body[1],
              fonts.body if lang == "en" else fonts.cjk_body, MUTED)
        sub = ("The MCP tool list is scanned for write verbs as well.",
               "MCP 工具列表同样会被扫描写动词。")
        label(draw, 92, top + 326, sub[0] if lang == "en" else sub[1],
              fonts.body if lang == "en" else fonts.cjk_body, DIM)
        note = ("Favourites and settings are written to Culprit's own SQLite "
                "file — never to the cluster.",
                "收藏与设置写入 Culprit 自己的 SQLite 文件，绝不写回集群。")
        label(draw, 92, top + 362, note[0] if lang == "en" else note[1],
              fonts.body if lang == "en" else fonts.cjk_body, DIM)
        return

    rows = [
        ("Browser", "Vue 3 · Pinia · Router"),
        ("Interface", "FastAPI routers · SSE · MCP 13 tools"),
        ("Application", "use cases · declared ports"),
        ("Domain", "verdicts · checks · entities"),
        ("Infrastructure", "k8s pool · LiteLLM · SQLite · auth plugins"),
    ]
    x0, x1 = 92, W - 92
    for i, (a, b) in enumerate(rows):
        y = top + 120 + i * 74
        panel(draw, (x0, y, x1, y + 60), fill=(17, 21, 29), radius=10)
        label(draw, x0 + 22, y + 20, a,
              fonts.mono_sm if lang == "en" else fonts.cjk_body, TEXT)
        label(draw, x0 + 250, y + 20, b, fonts.mono_sm, MUTED)


# ── narration ────────────────────────────────────────────────────────────────
# The model's token vocabulary spells a diphthong with one symbol and keeps
# the length mark as its own token. Our lexicon is written in ordinary IPA,
# which is easier to read; this maps ours onto the model's spelling.
#
# The keys are the digraphs we write, the values the tokens the model knows.
_DIPHTHONGS = {
    "aɪ": "A",
    "aʊ": "W",
    "eɪ": "I",
    "əʊ": "O",
    "oʊ": "O",
    "ɔɪ": "Y",
    "ɪə": "I ə",
    "ʊə": "U ə",
    "eə": "E ə",
    "ʌə": "A ə",
}

# Affricates the model spells with its own symbol.
_AFFRICATES = {
    "dʒ": "ʤ",
    "tʃ": "ʧ",
}

# The model spells the voiced velar stop with a different symbol than the
# IPA we write it with.
_STOP_ALIASES = {
    "g": "ɡ",
}

# A glued stress mark or length mark ("tˈ", "lˈɑ") is split into its parts.
_GLUE = "ˈˌː"


def _normalise_phonemes(phonemes: list[str]) -> list[str]:
    """Translate our IPA spelling into the model's token vocabulary."""
    out: list[str] = []
    for p in phonemes:
        if p in _DIPHTHONGS:
            out.extend(_DIPHTHONGS[p].split())
            continue
        if p in _AFFRICATES:
            out.append(_AFFRICATES[p])
            continue
        # Split a run of symbols that are not tokens of their own.
        piece = ""
        for ch in p:
            if ch in _GLUE:
                if piece:
                    out.append(piece)
                    piece = ""
                out.append(ch)
            else:
                piece += ch
        if piece:
            out.append(piece)
    # A length mark is its own token, so "uː" becomes "u ː" and the vowel
    # before it keeps its own spelling.
    flat: list[str] = []
    for p in out:
        if p and p[-1] in _GLUE and len(p) > 1:
            flat.append(p[:-1])
            flat.append(p[-1])
        else:
            flat.append(p)
    return [_STOP_ALIASES.get(p, p) for p in flat]


def _merge_lexicons(base: Path, extra: Path, out: Path) -> Path:
    """Merge the model's own lexicon with our Latin additions.

    The model's Chinese lexicon has no Latin entries; ours has the product's
    own words in IPA. The TTS takes one lexicon, so they are concatenated.
    The base file wins on a duplicate key -- it is the model's own.

    Our file is written in ordinary IPA, which is easier to read and to keep
    correct by hand. The model's token vocabulary spells diphthongs with a
    single symbol and keeps the length mark separate, so ours is translated
    into that spelling on the way in.
    """
    seen: set[str] = set()
    lines: list[str] = []
    for path, ours in ((base, False), (extra, True)):
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith((";", "#")):
                continue
            parts = line.split()
            key = parts[0].lower()
            if ours:
                phonemes = _normalise_phonemes(parts[1:])
                if not phonemes:
                    continue
                line = " ".join([parts[0], *phonemes])
            if key in seen:
                continue
            seen.add(key)
            lines.append(line)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    return out


def _check_lexicon_coverage(cues: list[dict], lexicon: Path, lang: str) -> None:
    """Fail if a word in the narration is not in the lexicon.

    The synthesiser drops a word it cannot find, and it says so on stderr
    -- but the build carries on, so the word is simply missing from the
    narration. That is the worst kind of bug in a video: nothing looks
    broken, a sentence just comes out slightly wrong.

    So the words are checked here, before any audio is made, and a missing
    one stops the build.
    """
    have: set[str] = set()
    for line in lexicon.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith((";", "#")):
            continue
        have.add(line.split()[0].lower())

    missing: dict[str, list[str]] = {}
    for cue in cues:
        text = cue["en"] if lang == "en" else cue["zh"]
        for word in re.findall(r"[A-Za-z][A-Za-z0-9'-]*", text):
            if word.lower() not in have:
                missing.setdefault(word, []).append(cue["id"])
    if not missing:
        return
    lines = [f"  {word}  (in {', '.join(ids)})" for word, ids in sorted(missing.items())]
    raise SystemExit(
        "these words are not in the lexicon, so the synthesiser would drop "
        "them silently:\n" + "\n".join(lines) +
        "\nadd them to the lexicon file and build again"
    )


def synth(lang: str, cues: list[dict], out_dir: Path, work: Path) -> list[float]:
    """Synthesise every cue; return each one's length in seconds."""
    import sherpa_onnx

    spec = MODELS[lang]
    mdir = model_dir(lang)

    kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(mdir / "model.onnx"),
        voices=str(mdir / "voices.bin"),
        tokens=str(mdir / "tokens.txt"),
        data_dir=str(mdir / "espeak-ng-data"),
        dict_dir=str(mdir / "dict") if (mdir / "dict").exists() else "",
        lang="en-us" if lang == "en" else "zh",
    )
    # The Chinese lexicon that ships with the model covers Chinese only; the
    # Latin words mixed into the Chinese sentences come from our own file.
    # A lexicon *replaces* the built-in, so both are merged into one.
    if lang == "zh":
        merged = _merge_lexicons(
            mdir / "lexicon-zh.txt",
            ROOT / "scripts" / "video" / "lexicon-zh-latin.txt",
            work / "lexicon-zh-merged.txt",
        )
        kokoro.lexicon = str(merged)
    else:
        # The English model ships without a lexicon; the multi-lang model
        # carries the English one, so both are downloaded for an English cut.
        # The product's own words are not in it, so they are merged in too.
        #
        # The lexicon and the tokens must come from the same model: the
        # English model's token list has no 'ᵊ', while the multi-lang
        # model's lexicon uses it 15,000-odd times. Mixing them makes the
        # synthesiser skip every word that carries one. The token ids
        # differ between the two models as well, so the English cut uses
        # the multi-lang model's own lexicon AND its own tokens.
        merged = _merge_lexicons(
            CACHE / "kokoro-multi-lang-v1_1" / "lexicon-us-en.txt",
            ROOT / "scripts" / "video" / "lexicon-latin.txt",
            work / "lexicon-en-merged.txt",
        )
        kokoro.lexicon = str(merged)

    _check_lexicon_coverage(cues, Path(kokoro.lexicon), lang)

    # The rule files are the Chinese ones: they rewrite Chinese numerals and
    # dates before the lexicon is consulted. The English cut must not load
    # them -- they would rewrite the English text too.
    fsts = sorted(mdir.glob("*-zh.fst")) if lang == "zh" else []
    cfg = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            kokoro=kokoro,
            num_threads=4,
            debug=False,
            provider="cpu",
        ),
        rule_fsts=",".join(str(f) for f in fsts),
        max_num_sentences=1,
    )
    tts = sherpa_onnx.OfflineTts(cfg)

    out_dir.mkdir(parents=True, exist_ok=True)
    lengths = []
    for cue in cues:
        text = cue["en"] if lang == "en" else cue["zh"]
        audio = tts.generate(text, sid=spec["voice"], speed=spec["speed"])
        samples = audio.samples
        pcm = b"".join(
            int(max(-1.0, min(1.0, s)) * 32767).to_bytes(2, "little", signed=True)
            for s in samples
        )
        wav = out_dir / f"{cue['id']}.wav"
        _write_wav(wav, pcm, audio.sample_rate)
        lengths.append(len(pcm) / 2 / audio.sample_rate)
    return lengths


def _record_durations(cues: list[dict], lengths: list[float]) -> None:
    """Write the synthesised lengths back into the narration file.

    The durations in `narration.json` are what the scene plan is read
    from, so they have to be the lengths the synthesiser actually
    produced. A hand-edited number that no longer matches the audio
    makes the plan and the soundtrack disagree, and the video ends up
    with a subtitle that arrives after the line is already spoken.

    The two cuts are synthesised from different voices, so each has its
    own lengths; the file carries the English ones, which is what the
    plan is built from.
    """
    data = json.loads(NARRATION.read_text())
    by_id = {c["id"]: round(d, 2) for c, d in zip(cues, lengths)}
    changed = False
    for cue in data["cues"]:
        if cue["id"] in by_id and cue.get("dur") != by_id[cue["id"]]:
            cue["dur"] = by_id[cue["id"]]
            changed = True
    if changed:
        NARRATION.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _write_wav(path: Path, pcm: bytes, rate: int) -> None:
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


# ── rendering ────────────────────────────────────────────────────────────────
def build(lang: str, work: Path, cjk_font: Path | None) -> tuple[Path, list[Path]]:
    """Render every scene. Return the muxed file and the scene segments."""
    data = json.loads(NARRATION.read_text())
    cues_by_id = {c["id"]: c for c in data["cues"]}
    plan = [(sc, s["cues"]) for sc, s in zip(scenes(), data["scenes"])]
    all_cues = [cues_by_id[i] for _, ids in plan for i in ids]
    fonts = Fonts(cjk_font)

    lengths = synth(lang, all_cues, work / f"audio-{lang}", work)
    if lang == "en":
        _record_durations(all_cues, lengths)

    # Every scene is one segment. A scene with several cues runs for the sum
    # of its cues, each with its own tail.
    seg_plan: list[tuple[Scene, list[dict], float]] = []
    cue_spans: list[list[tuple[float, float]]] = []
    k = 0
    for scene, ids in plan:
        cues = [cues_by_id[i] for i in ids]
        dur = sum(lengths[k + j] for j in range(len(cues))) + TAIL * len(cues)
        spans = []
        acc = 0.0
        for j in range(len(cues)):
            spans.append((acc, acc + lengths[k + j]))
            acc += lengths[k + j] + TAIL
        seg_plan.append((scene, cues, dur))
        cue_spans.append(spans)
        k += len(cues)

    seg_dir = work / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = work / "frames"

    for i, ((scene, cues, dur), spans) in enumerate(zip(seg_plan, cue_spans)):
        nframes = int(round(dur * FPS))
        fdir = frames_dir / f"s{i:03d}"
        if fdir.exists():
            shutil.rmtree(fdir)
        fdir.mkdir(parents=True)
        for f in range(nframes):
            t = f / FPS
            cue = cues[-1]
            for (a, b), c in zip(spans, cues):
                if a <= t < b:
                    cue = c
                    break
            img = render_frame(cue, fonts, lang, scene, i + 1, len(seg_plan))
            img.save(fdir / f"f{f:05d}.png")
        seg = seg_dir / f"s{i:03d}.mp4"
        _encode(fdir, seg, work / f"audio-{lang}", cues, dur)
        print(f"segment {i + 1}/{len(seg_plan)} -> {seg.name} ({dur:.1f}s)", flush=True)

    out = work / (
        "culprit-intro.mp4" if lang == "en" else "culprit-intro-zh.mp4"
    )
    parts = sorted(seg_dir.glob("s*.mp4"))
    _mux(seg_dir, out, parts)
    loud = out.with_suffix(".loud.mp4")
    _normalise_loudness(out, loud, LOUDNESS[lang])
    loud.replace(out)
    print(f"wrote {out}")

    poster = _poster(lang, work, fonts, data)
    print(f"wrote {poster}")
    return out, parts


# The frame the README shows before anyone presses play. It is the scene
# that shows the most at a glance: the log viewer next to the panel that
# says what is about to leave the cluster.
POSTER_SCENE = "sending"


def _poster(lang: str, work: Path, fonts: Fonts, data: dict) -> Path:
    """Write the poster frame next to the video."""
    idx = next(i for i, s in enumerate(data["scenes"]) if s["id"] == POSTER_SCENE)
    scene = scenes()[idx]
    cue_id = data["scenes"][idx]["cues"][0]
    cue = next(c for c in data["cues"] if c["id"] == cue_id)
    img = render_frame(cue, fonts, lang, scene, idx + 1, len(data["scenes"]))
    out = VIDEO_DIR / (
        "culprit-intro-poster.jpg" if lang == "en"
        else "culprit-intro-zh-poster.jpg"
    )
    img.save(out, quality=90)
    return out


def _encode(fdir: Path, out: Path, audio_dir: Path, cues: list[dict],
            dur: float) -> None:
    """Encode one scene, with its cues' audio laid end to end."""
    args = ["ffmpeg", "-y", "-v", "error",
            "-framerate", str(FPS), "-i", str(fdir / "f%05d.png")]
    for c in cues:
        args += ["-i", str(audio_dir / f"{c['id']}.wav")]
    # Input 0 is the frame sequence; the cues' audio starts at input 1.
    # Each cue's audio is padded to its own length, then they are joined.
    first = 1
    parts = []
    for j, c in enumerate(cues):
        label = f"a{j}"
        parts.append(
            f"[{first + j}:a]apad,atrim=0:{dur:.3f},asetpts=N/SR/TB[{label}]"
        )
    if len(cues) > 1:
        filt = ";".join(parts) + ";" + "".join(f"[a{j}]" for j in range(len(cues)))
        filt += f"concat=n={len(cues)}:v=0:a=1[aout]"
    else:
        filt = parts[0] + ";[a0]anull[aout]"
    args += ["-filter_complex", filt, "-map", "0:v", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20",
             "-pix_fmt", "yuv420p", "-r", str(FPS),
             "-c:a", "aac", "-ar", str(SR), "-ac", "2", "-b:a", "192k",
             "-t", f"{dur:.3f}", "-movflags", "+faststart",
             str(out)]
    subprocess.run(args, check=True)


def _mux(seg_dir: Path, out: Path, parts: list[Path]) -> None:
    """Concatenate the segments into one file, at a spoken-word loudness.

    The synthesiser hands back audio at whatever level the model produces,
    which is far below what a browser will play at a sensible volume. The
    film is normalised to the loudness the published cut has always used:
    -14 LUFS for the English voice, -18 for the Chinese one, which sits
    lower in the mix because the Chinese voice carries more of the band.
    """
    listing = seg_dir / "concat.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(listing), "-c", "copy", str(out)],
        check=True,
    )


# The loudness each cut is normalised to, in LUFS.
LOUDNESS = {"en": -14.0, "zh": -18.0}


def _normalise_loudness(src: Path, dst: Path, lufs: float) -> None:
    """Bring a finished file up to the published loudness."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src),
         "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11",
         "-c:v", "copy", "-c:a", "aac", "-ar", str(SR), "-ac", "2",
         "-b:a", "192k", "-movflags", "+faststart", str(dst)],
        check=True,
    )


# ── the claims the narration makes about the code ───────────────────────────
# The narration states three hard numbers. They are facts about the code,
# not copy: if the implementation changes, the narration has to change with
# it. This checks them, so the drift shows up as a failing check rather than
# as a video that quietly says something untrue.
#
#     python3 scripts/build-intro-video.py --verify-claims
#
# The numbers are spelled out in the narration in words, so the check looks
# for the wording rather than for a digit.
def _count_mcp_tools() -> int:
    src = (ROOT / "backend/app/interface/api/mcp/tools.py").read_text()
    return len(re.findall(r"^\s*Tool\($", src, re.M))


def _count_check_rules() -> int:
    """Count the rules the registry assembles, without importing the app."""
    registry = ROOT / "backend/app/domain/services/checks/registry.py"
    total = 0
    for module in ("rules_workload", "rules_network", "rules_cluster"):
        path = registry.parent / f"{module}.py"
        text = path.read_text()
        body = text.split("RULES", 1)[-1]
        total += len(re.findall(r"\bRule\(", body))
    return total


def _count_explained_terms() -> int:
    src = (ROOT / "frontend/src/lib/k8sTerms.ts").read_text().splitlines()
    start = next(i for i, l in enumerate(src)
                 if "EXPLAINED_TERMS" in l and "=" in l)
    terms: list[str] = []
    for line in src[start + 1:]:
        if line.strip().startswith("]"):
            break
        terms += re.findall(r"'([^']+)'", line)
    return len(terms)


CLAIMS = {
    # key: (the word the English narration uses, the Chinese wording,
    #       the number the code has to report)
    "thirteen": ("thirteen", "十三个工具", 13),
    "thirty eight": ("thirty eight", "三十八条确定性检查", 38),
    "forty one": ("forty one", "四十一个 Kubernetes 术语", 41),
}


def verify_claims() -> int:
    """Check that the narration's numbers still match the code."""
    data = json.loads(NARRATION.read_text())
    cues = data["cues"]
    spoken = " ".join(c["en"] + " " + c["zh"] for c in cues)

    actual = {
        "thirteen": _count_mcp_tools(),
        "thirty eight": _count_check_rules(),
        "forty one": _count_explained_terms(),
    }

    bad = 0
    lowered = spoken.lower()
    for key, count in actual.items():
        en_words, zh_words, expected = CLAIMS[key]
        if en_words.lower() not in lowered:
            print(f"DRIFT: the narration no longer says {en_words!r}")
            bad += 1
        if zh_words not in spoken:
            print(f"DRIFT: the narration no longer says {zh_words!r}")
            bad += 1
        if count != expected:
            print(f"DRIFT: the narration says {expected}, the code now has {count}")
            bad += 1
        print(f"  {en_words:>13}  narration={expected}  code={count}")
    if bad:
        print("\nThe narration has drifted from the code. "
              "Update scripts/video/narration.json, then rebuild.")
        return 1
    print("\nEvery number the narration states matches the code.")
    return 0


# ── entry ────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", choices=["en", "zh"])
    ap.add_argument("--check", action="store_true",
                    help="rebuild and compare against the committed file")
    ap.add_argument("--verify-claims", action="store_true",
                    help="check the narration's numbers against the code")
    ap.add_argument("--work", type=Path, default=Path("/tmp/culprit-video-build"))
    ap.add_argument("--cjk-font", type=Path, default=None,
                    help="a CJK face for the Chinese line (default: the system one)")
    args = ap.parse_args()

    if args.verify_claims:
        return verify_claims()

    if not args.lang:
        ap.error("--lang is required unless --verify-claims is given")

    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is not on PATH")

    work = args.work / args.lang
    work.mkdir(parents=True, exist_ok=True)

    built, _ = build(args.lang, work, args.cjk_font)
    committed = VIDEO_DIR / (
        "culprit-intro.mp4" if args.lang == "en" else "culprit-intro-zh.mp4"
    )

    if args.check:
        if not committed.exists():
            print(f"OUT OF DATE: {committed} is missing")
            return 1
        same = built.read_bytes() == committed.read_bytes()
        if same:
            print(f"up to date: {committed.name} matches the rebuild")
            return 0
        print(f"OUT OF DATE: {committed.name} differs from the rebuild")
        print(f"  committed  {committed.stat().st_size} bytes")
        print(f"  rebuilt    {built.stat().st_size} bytes")
        return 1

    shutil.copyfile(built, committed)
    print(f"wrote {committed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
