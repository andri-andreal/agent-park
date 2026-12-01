#!/usr/bin/env python3
"""Standalone terminal cat concepts. Does not import or change Agent Park.

python3 preview_cats.py
python3 preview_cats.py --animate
python3 preview_cats.py --image docs/cat-concepts.png  # optional: Pillow
"""

import argparse
import sys
import time


PALETTE = {
    '.': '#142128', 'o': '#f5a44b', 'l': '#ffd18a',
    's': '#bd652e', 'd': '#7c412b', 'c': '#ffe5ba',
    'p': '#e89a97', 'e': '#243039', 'w': '#fff3dd',
    'g': '#263e43', 'h': '#3c5960',
}
INK = '#bcced1'
BG = PALETTE['.']

# Each source pixel is rendered by a real terminal half-block cell.
SOFT = [
    '.....ll..........ll.......',
    '.....lol........lol.......',
    '.....lpolllllllopol.......',
    '.....looooooooooool.......',
    '....loolooooooolooos......',
    '....looeeooooeeooos......',
    '....looewooooewooos......',
    '....loocccpcccoooos......',
    '.....locccccc oooss......',
    '......sooccco ooss.......',
    '.......loooooooslll......',
    '.......looloooosooosl....',
    '......lloocccooosooosl...',
    '......loocccccooosooos...',
    '......loocccccooosooos.ll',
    '......loocccccooosoooslos',
    '......sooccccooossoooslos',
    '.......sooccooossooososs.',
    '.......lccsllccsssssoss..',
    '.......ccccccccssssss...',
    '.....gggggggggggggggg...',
    '.......gggggggggggg.....',
]
VOXEL = [
    '......ll.........ll......',
    '.....llol.......llol.....',
    '.....loollllllllsool.....',
    '.....llllllllllllssd.....',
    '....loooooooooooossd.....',
    '....loooooooooooossd.....',
    '....loeeoooooeeoossd.....',
    '....loewoooooewoossd.....',
    '....loccccpcccc o ssd....',
    '....locccccccccoossd.....',
    '....sooooooooooossdd.....',
    '.....ssssssssssssdd......',
    '.......llllllllllssd.....',
    '......looooooooossddd....',
    '......loocccoo o ssddd...',
    '......loocccoooossddd.ll.',
    '......loocccoooossddd.ls.',
    '......soocccoooossddd.ss.',
    '......lccssllccsssdddss..',
    '......cccsscccsssdddds...',
    '....gggggggggggggggggg...',
    '......gggggggggggggg.....',
]
SIDE = [
    '....ll......ll...........',
    '....lol....lol...........',
    '....lpollllpol...........',
    '...looooooooosl..........',
    '..looloooooloos..........',
    '..looeeoooeeoos..........',
    '..looewoooewoos..........',
    '..loccccpcccoos..........',
    '...loccccccoossllllll....',
    '....soooooooslooooooosl..',
    '.....ssoooossloooooooosl.',
    '......locccoooloooosooos.',
    '......locccooooolooosooos',
    '......looccooooooooosooos',
    '......sooooooooooooosooos',
    '.......soooossssoooosooos',
    '.......loos....loos..soss',
    '.......loos....loos..soss',
    '.......lccs....lccs.soss.',
    '.......cccs....cccssoss..',
    '.....ggggggggggggggggg...',
    '.......ggggggggggggg.....',
]


def sprite(rows, status='idle', tick=0):
    width = max(map(len, rows))
    pixels = [list(row.replace(' ', 'o').ljust(width, '.')) for row in rows]
    if status in ('sleep', 'work') or (status == 'idle' and tick % 8 == 7):
        for y, row in enumerate(pixels):
            for x, color in enumerate(row):
                if color == 'w':
                    pixels[y][x] = 'o'
    if status == 'wait' and tick % 2:
        pixels = pixels[2:-2] + [['.'] * width for _ in range(2)] + pixels[-2:]
    result = []
    for y in range(0, len(pixels), 2):
        result.append([
            ('▀', PALETTE[a], PALETTE[b])
            for a, b in zip(pixels[y], pixels[y + 1])
        ])
    return result


def label(text, width):
    return [(char, INK, BG) for char in text.ljust(width)]


def board(tick=0):
    width = 31
    result = [label('AGENT PARK / TERMINAL CAT CONCEPTS', width * 3),
              label('Actual Unicode half-blocks + terminal true color', width * 3),
              label('', width * 3)]
    groups = [
        [('A / SOFT PIXEL', SOFT, 'idle'), ('B / VOXEL', VOXEL, 'idle'),
         ('C / SIDE VIEW', SIDE, 'idle')],
        [('A / IDLE - eyes open', SOFT, 'idle'), ('A / WORK - focused eyes', SOFT, 'work'),
         ('A / WAIT - jump', SOFT, 'wait')],
    ]
    for group in groups:
        result.append(sum((label(title, width) for title, _, _ in group), []))
        result.append(label('', width * 3))
        images = [sprite(rows, status, tick) for _, rows, status in group]
        for y in range(len(images[0])):
            line = []
            for picture in images:
                line.extend(label('  ', 2))
                line.extend(picture[y])
                line.extend(label('', width - 2 - len(picture[y])))
            result.append(line)
        result.extend([label('', width * 3)] * 2)
    result.append(label('Concept preview only / main park unchanged / Ctrl+C exits animation', width * 3))
    return result


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def terminal(rows):
    output = []
    for row in rows:
        for char, fg, bg in row:
            output.append('\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm%s' % (*rgb(fg), *rgb(bg), char))
        output.append('\x1b[0m\n')
    return ''.join(output)


def save_image(rows, path):
    # Rasterize the same character cells as the terminal, without AI artwork.
    from PIL import Image, ImageDraw, ImageFont
    cell_w, cell_h, margin = 12, 24, 24
    image = Image.new('RGB', (max(map(len, rows)) * cell_w + margin * 2,
                              len(rows) * cell_h + margin * 2), BG)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/noto/NotoSansMono-Regular.ttf', 17)
    for y, row in enumerate(rows):
        for x, (char, fg, bg) in enumerate(row):
            px, py = margin + x * cell_w, margin + y * cell_h
            draw.rectangle((px, py, px + cell_w - 1, py + cell_h - 1), fill=bg)
            if char == '▀':
                draw.rectangle((px, py, px + cell_w - 1, py + cell_h // 2 - 1), fill=fg)
            elif char != ' ':
                draw.text((px, py), char, font=font, fill=fg)
    image.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--animate', action='store_true')
    parser.add_argument('--image', metavar='PATH')
    args = parser.parse_args()
    if args.image:
        save_image(board(1), args.image)
        return
    if not args.animate:
        print(terminal(board(1)), end='')
        return
    try:
        sys.stdout.write('\x1b[?1049h\x1b[?25l')
        tick = 0
        while True:
            sys.stdout.write('\x1b[H' + terminal(board(tick)))
            sys.stdout.flush()
            tick += 1
            time.sleep(0.35)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write('\x1b[0m\x1b[?25h\x1b[?1049l')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
