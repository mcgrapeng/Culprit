"""
Build the before/after comparison image for the sidebar.

Two changes went into the sidebar in one go, and they are hard to talk about
separately in prose:

1. The labels lost their sans-serif face for a didone (Bodoni Moda).
2. The language switch moved into the rail, and the nav was renamed so each
   entry names one thing.

The Chinese row is where both show. Before, that column read `Pod` and
`Service` in Latin among Chinese labels — two scripts, two typefaces, one
list. After, it reads 容器组 and 服务 in one face throughout.

The image is two rows (English, Chinese) by two columns (before, after),
each cell a slice of the rail in the same hover state. Captured from two
real builds — `426e2586a` (before) and `master` (after) — with the same
fixtures, so the only difference in a cell is the sidebar.

Each cell is two strips with a break between them, because the rail's layout
puts the nav list at the top and the language switch at the foot of the
viewport, with a screen of empty space between. Drawing that empty space
out at full size would make the image twice as tall as its content; the
break marker says "there is nothing here" without claiming otherwise.

To regenerate, see the README's screenshot section: capture the rails from
both builds into /tmp/cmp-shots, then run this.
"""
from PIL import Image, ImageDraw, ImageFont

SRC = '/tmp/cmp-shots'
OUT = 'assets/screenshots/sidebar-before-after.jpeg'

SANS = '/System/Library/Fonts/Supplemental/Arial.ttf'
SANS_B = '/System/Library/Fonts/Supplemental/Arial Bold.ttf'

# Device-pixel crop boxes (captures are 2x). The expanded panel is 184 CSS
# px wide, so 368 device px is exactly its edge — one pixel more and the
# page behind it leaks into the cell.
RAIL_W = 368
NAV_STRIP = (96, 990)      # Overview → Favorites
BOT_STRIP = (1580, 1780)   # the language switch and the settings below it

PAD = 40
GAP = 26
ROW_GAP = 40
TITLE_H = 108
CAP_H = 100
BREAK_H = 34

BG = (12, 14, 18)
CELL_EDGE = (38, 42, 50)
FG = (238, 240, 244)
MUTED = (140, 148, 162)

CAPTIONS = {'en': 'English', 'zh': 'Chinese'}
COLS = [('before', 'Before'), ('after', 'After')]

# What each cell's labels actually say, per row.
NOTE = {
    ('en', 'before'): 'sans-serif labels, two names for one idea',
    ('en', 'after'): 'didone labels, one name per entry',
    ('zh', 'before'): 'Latin labels among Chinese',
    ('zh', 'after'): 'one face throughout',
}
BOT_NOTE = {
    ('before', 'en'): 'no language switch in the rail',
    ('after', 'en'): 'language switch in the rail',
    ('before', 'zh'): 'no language switch in the rail',
    ('after', 'zh'): 'language switch in the rail',
}


def font(path, size):
    return ImageFont.truetype(path, size)


def strips(name):
    """The two strips of one capture, as (nav, bottom) images."""
    im = Image.open(f'{SRC}/{name}.png')
    nav = im.crop((0, NAV_STRIP[0], RAIL_W, NAV_STRIP[1]))
    bot = im.crop((0, BOT_STRIP[0], RAIL_W, BOT_STRIP[1]))
    return nav, bot


def main():
    title_f = font(SANS_B, 34)
    col_f = font(SANS_B, 26)
    cap_f = font(SANS, 21)
    note_f = font(SANS, 19)
    small_f = font(SANS, 17)

    cells = {}
    for row in ('en', 'zh'):
        for key, _ in COLS:
            cells[(row, key)] = strips(f'{key}-open-{row}')

    nav_h = cells[('en', 'before')][0].height
    bot_h = cells[('en', 'before')][1].height
    cell_h = nav_h + BREAK_H + bot_h

    W = PAD * 2 + RAIL_W * 2 + GAP
    H = PAD * 2 + TITLE_H + (cell_h + CAP_H + ROW_GAP) * 2 - ROW_GAP

    canvas = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(canvas)

    d.text((PAD, PAD), 'The sidebar, before and after', font=title_f, fill=FG)
    d.text(
        (PAD, PAD + 46),
        'Bodoni Moda for the labels, the language switch in the rail, one name per entry.',
        font=small_f, fill=MUTED,
    )

    y = PAD + TITLE_H
    for row in ('en', 'zh'):
        for ci, (key, label) in enumerate(COLS):
            x = PAD + ci * (RAIL_W + GAP)
            nav, bot = cells[(row, key)]

            canvas.paste(nav, (x, y))
            canvas.paste(bot, (x, y + nav_h + BREAK_H))

            # Hairline around each cell so the columns read as separate
            # builds rather than one continuous screenshot.
            d.rectangle([x - 1, y - 1, x + RAIL_W, y + nav_h], outline=CELL_EDGE, width=1)
            d.rectangle(
                [x - 1, y + nav_h + BREAK_H - 1, x + RAIL_W, y + cell_h],
                outline=CELL_EDGE, width=1,
            )

            # The break: a dashed line where the empty space was cut out.
            by = y + nav_h + BREAK_H // 2
            for bx in range(x + 10, x + RAIL_W - 10, 18):
                d.line([bx, by, bx + 9, by], fill=(72, 78, 90), width=2)

            # Column heading, above the cell.
            d.text((x, y - 34), label, font=col_f, fill=FG if key == 'after' else MUTED)

            # Caption under the cell: what the language is, and what changed.
            cy = y + cell_h + 14
            d.text((x, cy), CAPTIONS[row], font=cap_f, fill=FG)
            d.text((x, cy + 26), NOTE[(row, key)], font=note_f, fill=MUTED)
            d.text((x, cy + 50), BOT_NOTE[(key, row)], font=note_f, fill=MUTED)

        y += cell_h + CAP_H + ROW_GAP

    canvas.convert('RGB').save(OUT, 'JPEG', quality=85, optimize=True)
    print('wrote', OUT, canvas.size)


if __name__ == '__main__':
    main()
