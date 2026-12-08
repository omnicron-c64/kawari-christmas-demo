"""Build build/christmas-film.crt: the film engine (src/film.asm) with its
six scenes, and check every frame of it in the 6502 model.

  title        Deck the Halls       toy-shop window: houses light, glint, train, snow
  village      Deck the Halls       chimney smoke, windows lighting up, flickering lamplight, snow
  living_room  O Christmas Tree     fire, toy train round the tree, ornament twinkles,
                                    candle and firelight flicker, snow at the window
  rooftops     Jingle Bells         Santa's sleigh flies over twice and drops presents down
                                    chimneys, smoke, twinkling stars, window lights, snow
  woodland     Silent Night         a deer comes to the pond and later leaves, the ice
                                    glimmers and sparkles, a branch sways and drops snow
  square       We Wish You a Merry  carolers walk in and sing, star and ornaments twinkle,
               Christmas            the tree's red baubles glow, lamplight, snow

Each scene fades in from black with its song and fades out on the song's
last note; the next scene loads in silence. After the square the film
starts again. SPACE skips to the next scene.

Run tools/convert_art.py (all scenes, and title) first.

The model run checks every frame against a reference made here: the
background (with patches applied when the script makes them), every active
actor clipped and drawn in slot order, and the palette (colour cycling and
fade) that should be in the Kawari's registers.
"""
from pathlib import Path
import importlib.util
import json
import math
import os
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from py65.devices.mpu6502 import MPU
from assemble import assemble
from convert_art import compress, components
from formats import cartridge_image
from verify import Memory, until

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / 'assets' / 'scenes'
BUILD = ROOT / 'build'
N, T, P = 10, 6, 8          # actor slots, script threads, palette tracks (film.asm)
OVERLAY, OVERLAY_END = 0x8000, 0xc400
BUF_W, BUF_H = 64, 48       # save buffer size in pixels
XB, YB = 64, 32             # actor coordinate bias
FADE = 32                   # frames to fade in or out
BUDGET = json.loads((SCENES / 'budget.json').read_text())


# --- images ---------------------------------------------------------------
def unpack(data, w, h):
    stride = (w + 1) // 2
    a = np.frombuffer(data, dtype=np.uint8).reshape(h, stride)
    idx = np.zeros((h, stride * 2), dtype=int)
    idx[:, 0::2] = a >> 4
    idx[:, 1::2] = a & 15
    return idx[:, :w]


def pack(idx):
    h, w = idx.shape
    if w % 2:
        idx = np.concatenate([idx, np.zeros((h, 1), dtype=int)], axis=1)
    return ((idx[:, 0::2] << 4) | idx[:, 1::2]).astype(np.uint8).tobytes()


def sprite(scene, name, mirror=False):
    info = BUDGET[scene]['sprites'][name]
    idx = unpack((SCENES / scene / f'{name}.bin').read_bytes(), info['w'], info['h'])
    return idx[:, ::-1] if mirror else idx


def smoke_frames(scene, img, n=6, grow=0.45, seed=1):
    """A puff that swells, curls and thins away: n frames of the same size,
    bottom-centred. Pixels go in a fixed order (outer and dark ones first,
    with noise), so each frame only loses pixels - no flicker."""
    h, w = img.shape
    W, H = int(np.ceil(w * (1 + grow))), int(np.ceil(h * (1 + grow)))
    lum = palette8(scene).sum(axis=1)
    dark = np.isin(img, [c for c in range(1, 16) if lum[c] < 0.45 * lum.max()])
    rng = np.random.default_rng(seed)
    # clumpy noise (3-pixel cells, smoothed) so it frays into wisps, not grit
    coarse = rng.random((H // 3 + 2, W // 3 + 2)).repeat(3, 0).repeat(3, 1)[:H, :W]
    k3 = np.pad(coarse, 1, mode='edge')
    noise = sum(k3[dy:dy + H, dx:dx + W] for dy in range(3) for dx in range(3)) / 9
    noise = 0.75 * (noise - noise.min()) / (noise.max() - noise.min()) + 0.25 * rng.random((H, W))
    out = []
    for k in range(n):
        t = k / (n - 1)
        s = 1 + grow * t
        sw, sh = max(1, round(w * s)), max(1, round(h * s))
        ys = np.minimum((np.arange(sh) / s).astype(int), h - 1)
        xs = np.minimum((np.arange(sw) / s).astype(int), w - 1)
        big, bdark = img[ys][:, xs], dark[ys][:, xs]
        frame = np.zeros((H, W), dtype=int)
        x0, y0 = (W - sw) // 2, H - sh
        for r in range(sh):
            dx = round(2 * t * math.sin(r / 3.5 + 1.3 * k))
            row, rd = big[r].copy(), bdark[r]
            if k >= 2:
                row[rd] = 0                      # the outline goes as it thins
            for c in range(sw):
                xx = x0 + c + dx
                if row[c] and 0 <= xx < W:
                    frame[y0 + r, xx] = row[c]
        if k:
            yy, xx = np.nonzero(frame)
            cy, cx = yy.mean(), xx.mean()
            d = np.hypot((yy - cy) / H, (xx - cx) / W) * 2.2
            rank = 0.5 * noise[yy, xx] + 0.5 * (1 - np.minimum(d, 1))
            gone = rank < 0.9 * t ** 1.5
            frame[yy[gone], xx[gone]] = 0
        out.append(frame)
    return out


def walk_frames(img, top, split, stride=2):
    """Four walking poses from a standing sprite: legs (rows from top down)
    scissor - the legs left of split one way, those right of it the other."""
    h, w = img.shape

    def pose(d):
        f = img.copy()
        f[top:] = 0
        for r in range(top, h):
            sh = round(d * (r - top + 1) / (h - top))
            for c in range(w):
                v = img[r, c]
                if not v:
                    continue
                cc = c + (sh if c >= split else -sh)
                if 0 <= cc < w and not f[r, cc]:
                    f[r, cc] = v
        return f
    return [img.copy(), pose(stride), img.copy(), pose(-stride)]


def pad(img, w, h, align='bottom'):
    """Centre horizontally; align bottom (or top) in a w x h transparent box."""
    out = np.zeros((h, w), dtype=int)
    ih, iw = img.shape
    x = (w - iw) // 2
    y = h - ih if align == 'bottom' else 0
    out[y:y + ih, x:x + iw] = img
    return out


def background(scene):
    return unpack((SCENES / scene / 'screen.bin').read_bytes(), 320, 200)


def palette8(scene):
    p = np.frombuffer((SCENES / scene / 'palette.bin').read_bytes(), dtype=np.uint8)
    p = p.reshape(16, 4)[:, :3].astype(int)
    return (p << 2) | (p >> 4)


def palette6(scene):
    return np.frombuffer((SCENES / scene / 'palette.bin').read_bytes(),
                         dtype=np.uint8).reshape(16, 4)[:, :3].astype(int)


# --- composite (luma/chroma) colours -----------------------------------------
# A composite-only Kawari takes its colours from the luma ($A0-$AF), phase
# ($B0-$BF) and amplitude ($C0-$CF) registers, not from the RGB palette, so
# every colour the film uses gets those values too. The mapping was fitted
# to the stock 6569R3/6567R8 tables against Kawari's default RGB palette:
# phase is the YUV hue angle (0-255 = 0-360 degrees), amplitude about 50 x
# the UV length, and luma rises from the board's black level like Y^0.45.
LUMA_GAMMA, AMP_SCALE = 0.45, 50
LUM_G = [round(255 * (y / 63) ** LUMA_GAMMA) for y in range(64)]   # film.asm lum_g


def composite(rgb6):
    """6-bit RGB -> (Y 0-63, phase 0-255, amplitude 0-15)."""
    r, g, b = (v / 63 for v in rgb6)
    y = 0.299 * r + 0.587 * g + 0.114 * b
    u, v = 0.492 * (b - y), 0.877 * (r - y)
    amp = min(15, round(AMP_SCALE * math.hypot(u, v)))
    phase = round(math.degrees(math.atan2(v, u)) * 256 / 360) % 256 if amp else 0
    return round(63 * y), phase, amp


def lum_table(black):
    """film.asm comp_init: LUM_TAB[y] = black + ((63 - black) * lum_g[y] + 128) >> 8."""
    return [black + (((63 - black) * g + 128) >> 8) for g in LUM_G]


COMP_IDS = {}       # 6-bit RGB -> colour id (index into comp_y/comp_ph/comp_am)


def comp_id(rgb6):
    key = tuple(int(v) for v in rgb6)
    if key not in COMP_IDS:
        COMP_IDS[key] = len(COMP_IDS)
        assert len(COMP_IDS) <= 256, 'more than 256 distinct colours'
    return COMP_IDS[key]


def nearest_index(scene, rgb):
    p = palette8(scene)
    return int(np.argmin(((p - np.array(rgb)) ** 2).sum(1)))


def flake(colour, size):
    if size == 3:
        return np.array([[0, colour, 0], [colour, colour, colour], [0, colour, 0]])
    if size == 4:
        return np.array([[0, colour, colour, 0], [colour] * 4, [colour] * 4, [0, colour, colour, 0]])
    return np.full((2, 2), colour)


def shade(rgb6, d):
    return tuple(int(min(63, max(0, v + d))) for v in rgb6)


# --- scripts ----------------------------------------------------------------
class Thread:
    """Commands at absolute frames from the scene start; WAITs are inserted.
    loop=period repeats the whole thread every period frames."""

    def __init__(self, loop=None, start=0):
        self.cmds, self.loop, self.start = [], loop, start

    def at(self, t, *op):
        assert t >= 0
        self.cmds.append((t, op))

    def program(self):
        ops, now = [], 0
        if self.start:
            ops.append(('wait', self.start))
        ops.append(('mark',))          # a loop jumps back here, after the delay
        for t, op in sorted(self.cmds, key=lambda c: c[0]):
            if t > now:
                ops.append(('wait', t - now))
                now = t
            ops.append(op)
        if self.loop:
            assert self.loop > now
            ops.append(('wait', self.loop - now))
            ops.append(('jump',))
        else:
            ops.append(('halt',))
        return ops


def actor(slot, img, x, y, img2=None, aper=0, vx=0, vy=0, per=1, flipn=0, flipm=0,
          end=None, wrap=None, path=None, clip=(0, 0, 320, 200), frames=None, hold=False):
    """end = ('ge'|'lt', x): off once X passes it; wrap = ('ge'|'lt', y, top).
    frames = n: play images img..img+n-1 every aper frames (cycling, or with
    hold=True stopping on the last until the actor wraps)."""
    if frames:
        assert 1 <= aper < 64 and img2 is None
        img2 = img + frames - 1
        aper |= 0x80 | (0x40 if hold else 0)
    X, Y = x + XB, y + YB
    assert 0 <= X < 65536 and 0 <= Y < 256, (x, y)
    endm, endx = 0, 0
    if end:
        endm, endx = {'ge': 1, 'lt': 2}[end[0]], end[1] + XB
    wrapm, wy, top = 0, 0, 0
    if wrap:
        wrapm, wy, top = {'ge': 1, 'lt': 2}[wrap[0]], wrap[1] + YB, wrap[2] + YB
    cx0, cy0, cx1, cy1 = clip
    f = [img, img if img2 is None else img2, aper, X & 255, X >> 8, Y, vx & 255, vy & 255,
         per, flipn, flipm, endx & 255, endx >> 8, endm, wy, top, wrapm,
         f'<{path}' if path else 0, f'>{path}' if path else 0,
         (cx0 + XB) & 255, (cx0 + XB) >> 8, (cx1 + XB) & 255, (cx1 + XB) >> 8, cy0 + YB, cy1 + YB]
    for v in f:
        assert isinstance(v, str) or 0 <= v < 256, f
    return ('actor', slot, f)


def path_from_points(points, finish='hold'):
    """Moves between successive (x, y) points, run-length coded (n, vx, vy)."""
    segs = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        d = (x1 - x0, y1 - y0)
        assert -128 <= d[0] < 128 and -128 <= d[1] < 128
        if segs and segs[-1][1:] == d and segs[-1][0] < 254:
            segs[-1][0] += 1
        else:
            segs.append([1, *d])
    out = []
    for n, dx, dy in segs:
        out += [n, dx & 255, dy & 255]
    out.append(255 if finish == 'hold' else 0)
    return out


class Film:
    def __init__(self):
        self.images = []          # (name, index array)
        self.paths = {}           # label: bytes
        self.scenes = []

    def image(self, name, idx):
        idx = np.asarray(idx, dtype=int)
        self.images.append((name, idx))
        return len(self.images) - 1

    def frames(self, name, imgs):
        """Register consecutive images; returns (first index, count)."""
        first = len(self.images)
        for i, im in enumerate(imgs):
            self.image(f'{name}{i}', im)
        return first, len(imgs)

    def path(self, data):
        label = f'path{len(self.paths)}'
        self.paths[label] = data
        return label


# --- helpers for finding things in the pictures ---------------------------------
def blobs(screen, indexes, box, size=(4, 40), dims=(2, 8), fill=0.5):
    x0, y0, x1, y1 = box
    region = np.isin(screen[y0:y1, x0:x1], indexes)
    lab, sizes = components(region)
    out = []
    for n, s in enumerate(sizes, 1):
        if not size[0] <= s <= size[1]:
            continue
        ys, xs = np.nonzero(lab == n)
        w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        if dims[0] <= w <= dims[1] and dims[0] <= h <= dims[1] and s >= fill * w * h:
            out.append((int(x0 + xs.mean()), int(y0 + ys.mean())))
    return out


def spread(points, count, min_dist):
    out = []
    for p in points:
        if all(math.dist(p, q) >= min_dist for q in out):
            out.append(p)
        if len(out) == count:
            break
    return out


def interior(screen, index, box, margin):
    x0, y0, x1, y1 = box
    m = screen == index
    ok = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            if m[y - margin:y + margin + 1, x - margin:x + margin + 1].all():
                ok.append((x, y))
    return ok


def snowfall(th, film, scene, slots, flakes, speed=3, sway=6, seed=0):
    """Falling snow: flakes = [(x, y, image)], wrapping from below the picture
    to just above it, swaying sideways."""
    for k, (slot, (x, y, img)) in enumerate(zip(slots, flakes)):
        h = film.images[img][1].shape[0]
        # staggered starts, so the flakes do not all move on the same frame
        th.at(k, *actor(slot, img, x, y, vx=1 if k % 2 else -1, vy=1, per=speed + k % 2,
                        flipn=sway, flipm=1, wrap=('ge', 200, -h)))


# --- the scenes ----------------------------------------------------------------
def window_patches(screen):
    """The title's three toy houses' windows, (x, y, dark image, lit image)."""
    houses = [(24, 70), (74, 100), (101, 136)]   # x 71-73: shadow between houses
    y0, y1 = 110, 163
    region = screen[y0:y1, :]
    lab, sizes = components(region == 6)          # wood-shadow window panes
    patches = []
    for hx0, hx1 in houses:
        lit = region.copy()
        panes = np.zeros_like(region, dtype=bool)
        boxes = []
        for n, size in enumerate(sizes, 1):
            ys, xs = np.nonzero(lab == n)
            # windows sit in the walls (below the roofs) and above the doors
            if (size >= 4 and ys.min() + y0 >= 128 and ys.max() + y0 < 157
                    and hx0 <= xs.min() and xs.max() <= hx1):
                panes |= lab == n
                boxes.append((xs.min(), xs.max() + 1, ys.min(), ys.max() + 1))
        assert boxes, f'no windows found in house {hx0}-{hx1}'
        for bx0, bx1, by0, by1 in boxes:          # frame and mullions
            lit[by0 - 1:by1 + 1, bx0 - 1:bx1 + 1] = 6
        inner = panes.copy()
        inner[1:-1, 1:-1] = (panes[1:-1, 1:-1] & panes[:-2, 1:-1] & panes[2:, 1:-1]
                             & panes[1:-1, :-2] & panes[1:-1, 2:])
        inner[0, :] = inner[-1, :] = False
        inner[:, 0] = inner[:, -1] = False
        lit[panes] = 15          # pale gold
        lit[inner] = 5           # cream centre
        bx0 = min(b[0] for b in boxes) - 1
        bx1 = max(b[1] for b in boxes) + 1
        by0 = min(b[2] for b in boxes) - 1
        by1 = max(b[3] for b in boxes) + 1
        patches.append((int(bx0), int(by0 + y0), region[by0:by1, bx0:bx1].copy(),
                        lit[by0:by1, bx0:bx1]))
    return patches


def title(film):
    unit, length = 7, 256 * 7
    th = Thread()
    loco = film.image('t-loco', sprite('title', 'locomotive'))
    car = film.image('t-car', sprite('title', 'carriage'))
    glint = film.image('t-glint', sprite('title', 'glint'))
    f3 = film.image('t-flake3', flake(5, 3))
    f2 = film.image('t-flake2', flake(5, 2))
    flakes = [(30, 10, f3), (85, 120, f2), (140, 60, f3), (200, 170, f2), (250, 35, f3), (300, 95, f2)]
    for n, (x, y, img) in enumerate(flakes):
        th.at(0, *actor(4 + n, img, x, y, vy=1, per=(4, 3, 5, 4, 3, 5)[n], wrap=('ge', 200, -3)))
    # houses light one by one on notes of the opening phrase, each lamp
    # catching with a flicker: on, off, on
    for (x, y, dark, lit), u in zip(window_patches(background('title')), (6, 12, 20)):
        li, di = film.image('t-lit', lit), film.image('t-dark', dark)
        t = u * unit
        th.at(t, 'patch', li, x, y)
        th.at(t + 4, 'patch', di, x, y)
        th.at(t + 7, 'patch', li, x, y)
    th.at(16 * unit, *actor(2, glint, 36, 54, vx=8, end=('ge', 284)))
    glass = (19, 0, 301, 200)
    for bar in (2, 8):
        t = bar * 16 * unit
        th.at(t, *actor(0, loco, 19 - 23, 176 - 18, vx=1, end=('ge', 301), clip=glass))
        th.at(t, *actor(1, car, 19 - 23 - 22, 176 - 15, vx=1, end=('ge', 301), clip=glass))
    th.at(length - FADE, 'fade')
    return dict(name='title', song=5, length=length, threads=[th])


def village(film):
    scene, unit, length = 'village', 7, 256 * 7
    scr = background(scene)
    main = Thread()
    sa = film.frames('v-smoke-a', smoke_frames(scene, sprite(scene, 'smoke_a'), 7, seed=1))
    sb = film.frames('v-smoke-b', smoke_frames(scene, sprite(scene, 'smoke_b'), 7, seed=2))
    # smoke: two puffs per chimney, half a cycle apart, from behind the cap;
    # each swells and frays away as it rises, then starts again at the cap
    slot = 0
    for cx, top in ((110, 52), (225, 75), (301, 35)):
        for k, (img, n) in enumerate((sa, sb)):
            h, w = film.images[img][1].shape
            h = min(h, YB - 1)                  # (gone by then; Y is 8-bit)
            cycle = 3 * (top + h)
            # each puff moves every 3rd frame: give the six puffs three
            # different phases, so only two move (and are redrawn) at once
            t0 = k * cycle // 2
            t0 += (slot - t0) % 3
            main.at(t0, *actor(slot, img, cx - w // 2, top, vx=1, vy=-1, per=3,
                                           flipn=5, flipm=1, wrap=('lt', -h, top),
                                           clip=(0, 0, 320, top), frames=n,
                                           aper=min(63, cycle // n), hold=True))
            slot += 1
    cream = nearest_index(scene, (248, 240, 225))
    # (the sheet's snowflake clusters have dark outlines that read as specks
    # at this size, so plain flakes)
    f3 = film.image('v-flake3', flake(cream, 3))
    f2 = film.image('v-flake2', flake(cream, 2))
    snowfall(main, film, scene, (6, 7, 8, 9),
             [(60, 20, f3), (250, 120, f2), (150, 70, f3), (20, 150, f2)], speed=3)
    # dark windows light up, a group on each of bars 2, 4, 6 and 8
    lit_colour = 4
    lab, sizes = components(scr == 10)
    groups = [(0, 95), (95, 150), (150, 250), (250, 320)]
    for g, (gx0, gx1) in enumerate(groups):
        mask = np.zeros_like(scr, dtype=bool)
        for n, s in enumerate(sizes, 1):
            if not 3 <= s <= 60:
                continue
            ys, xs = np.nonzero(lab == n)
            w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
            if (w <= 10 and h <= 14 and s >= 0.5 * w * h and gx0 <= xs.min() and xs.max() < gx1
                    and 80 <= ys.min() and ys.max() < 175):
                mask |= lab == n
        ys, xs = np.nonzero(mask)
        if not len(ys):
            continue
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        lit = scr[y0:y1, x0:x1].copy()
        lit[mask[y0:y1, x0:x1]] = lit_colour
        li = film.image(f'v-lit{g}', lit)
        di = film.image(f'v-dark{g}', scr[y0:y1, x0:x1].copy())
        t = (1 + 2 * g) * 16 * unit
        main.at(t, 'patch', li, int(x0), int(y0))
        main.at(t + 3, 'patch', di, int(x0), int(y0))
        main.at(t + 6, 'patch', li, int(x0), int(y0))
    # lamplight flickers gently in every lit window
    base = palette6(scene)[lit_colour]
    main.at(0, 'pal', 0, lit_colour, 4,
            [shade(base, d) for d in (0, 2, 1, -1, 2, 0, -2, 1)])
    main.at(length - FADE, 'fade')
    return dict(name=scene, song=0, length=length, threads=[main])


def living_room(film):
    scene, unit = 'living_room', 8
    length = 2 * 204 * unit
    scr = background(scene)
    main = Thread()
    # fire: two flames, each flickering between a large and a small shape
    fl = sprite(scene, 'flame_large')
    fs = sprite(scene, 'flame_small')
    w = max(fl.shape[1], fs.shape[1])
    h = max(fl.shape[0], fs.shape[0])
    big, small = film.image('l-flame-l', pad(fl, w, h)), film.image('l-flame-s', pad(fs, w, h))
    bigm = film.image('l-flame-lm', pad(fl[:, ::-1], w, h))
    smallm = film.image('l-flame-sm', pad(fs[:, ::-1], w, h))
    hearth = (25, 90, 83, 137)
    main.at(0, *actor(4, big, 27, 131 - h, img2=smallm, aper=5, clip=hearth))
    main.at(0, *actor(5, small, 50, 133 - h, img2=bigm, aper=7, clip=hearth))
    # the toy train round the tree: along the front of the oval to the right,
    # then back along the far side (behind the tree and its skirt) to the left
    cx, cy, rx, ry = 152, 164, 112, 18
    loco_r = sprite(scene, 'locomotive')
    car_r = sprite(scene, 'carriage')
    trains = []
    for name, img_r in (('loco', loco_r), ('car', car_r)):
        ih, iw = img_r.shape
        right = film.image(f'l-{name}-r', img_r)
        left = film.image(f'l-{name}-l', img_r[:, ::-1])
        xs = list(range(cx - rx, cx + rx + 1))
        front = [(x - iw // 2, round(cy + ry * math.sqrt(max(0, 1 - ((x - cx) / rx) ** 2))) - ih + 2)
                 for x in xs]
        back = [(x - iw // 2, round(cy - ry * math.sqrt(max(0, 1 - ((x - cx) / rx) ** 2))) - ih + 2)
                for x in reversed(xs)]
        trains.append((right, left, front, back, iw))
    lap = 2 * (2 * rx + 1)
    for k, (right, left, front, back, iw) in enumerate(trains):
        th = Thread(loop=lap, start=0 if k == 0 else 26)
        pf = film.path(path_from_points(front))
        pb = film.path(path_from_points(back))
        floor = (0, 0, 272, 200)                     # the armchair hides the far right
        th.at(0, *actor(k, right, *front[0], path=pf, clip=floor))
        th.at(2 * rx + 1, 'stop', k)
        # behind the tree: drawn in two parts, either side of the skirt
        th.at(2 * rx + 1, *actor(k, left, *back[0], path=pb, clip=(0, 0, 142, 200)))
        th.at(2 * rx + 1, *actor(k + 2, left, *back[0], path=pb, clip=(235, 0, 272, 200)))
        th.at(lap - 1, 'stop', k + 2)
        trains[k] = th
    # ornaments twinkle one after another
    glint = film.image('l-glint', sprite(scene, 'glint'))
    orn = []
    for idx in ([1], [13], [0]):              # red, gold and silver baubles
        orn += blobs(scr, idx, (148, 25, 228, 125), size=(6, 120), dims=(3, 13), fill=0.5)
    orn = spread(sorted(orn, key=lambda p: (p[0] * 7 + p[1] * 13) % 97), 8, 14)
    tw = Thread(loop=24 * len(orn))
    for i, (x, y) in enumerate(orn):
        tw.at(24 * i, *actor(6, glint, x - 8, y - 8))
        tw.at(24 * i + 10, 'stop', 6)
    # snow beyond the window
    cream = nearest_index(scene, (248, 240, 225))
    f2 = film.image('l-flake2', flake(cream, 2))
    glass = (246, 28, 299, 92)
    for k, (x, y) in enumerate(((258, 40), (284, 70))):
        main.at(0, *actor(7 + k, f2, x, y, vx=1, vy=1, per=4 + k, flipn=3, flipm=1,
                          wrap=('ge', 92, 26), clip=glass))
    # candlelight and garland gold flicker; the firelight moves on the walls
    p = palette6(scene)
    main.at(0, 'pal', 0, 13, 3, [shade(p[13], d) for d in (0, 3, 1, -2, 2, -1, 3, 0, -3)])
    main.at(0, 'pal', 1, 7, 5, [shade(p[7], d) for d in (0, 1, 0, -1, 1, 2, 0, -1)])
    main.at(length - FADE, 'fade')
    return dict(name=scene, song=1, length=length, threads=[main, trains[0], trains[1], tw])


def rooftops(film):
    scene, unit = 'rooftops', 6
    length = 2 * 256 * unit
    scr = background(scene)
    main = Thread()
    sl = sprite(scene, 'sleigh')
    ra, rb = sprite(scene, 'reindeer_a'), sprite(scene, 'reindeer_b')
    rw = max(ra.shape[1], rb.shape[1])
    rh = max(ra.shape[0], rb.shape[0])
    sleigh_r, sleigh_l = film.image('r-sleigh-r', sl), film.image('r-sleigh-l', sl[:, ::-1])
    deer = {}
    for d in ('r', 'l'):
        a, b = (ra, rb) if d == 'r' else (ra[:, ::-1], rb[:, ::-1])
        deer[d] = (film.image(f'r-deer-a{d}', pad(a, rw, rh)), film.image(f'r-deer-b{d}', pad(b, rw, rh)))
    present = film.image('r-present', sprite(scene, 'present'))
    chimneys = [(39, 97), (161, 98), (283, 101)]
    # two fly-bys: left to right high on bar 3, right to left on bar 19,
    # each dropping a present down a chimney
    # 3 pixels every 2 frames; the bob and the legs at half their old pace
    speed, per = 3, 2
    for t0, d, y, chim in ((2 * 16 * unit, 'r', 30, 1), (18 * 16 * unit, 'l', 22, 0)):
        step = 1 if d == 'r' else -1
        # the lead reindeer first, each member entering at the edge as the
        # team reaches it (so they all start just off screen)
        team = [(deer[d][1], deer[d][0], rw, y - 2, 0),
                (deer[d][0], deer[d][1], rw, y - 4, rw + 4),
                (sleigh_r if d == 'r' else sleigh_l, None, 32, y, 2 * rw + 6)]
        for k, (img, img2, w, ty, behind) in enumerate(team):
            ts = t0 + per * round(behind / speed)
            x = -w if d == 'r' else 320
            kw = dict(img2=img2, aper=8) if img2 is not None else {}
            # slots 7-9, drawn after (in front of) the smoke in 3-5
            main.at(ts, *actor(9 - k, img, x, ty, vx=step * speed, vy=1, per=per, flipn=4,
                               flipm=2, end=('ge', 322) if d == 'r' else ('lt', -40), **kw))
            if img2 is None:
                sleigh_t, sleigh_x = ts, x
        # the present leaves the sleigh above the chimney and falls in,
        # drifting on with the sleigh
        ccx, ctop = chimneys[chim]
        py = y + 8
        fall = (ctop - py) // 2
        drop_x = ccx - 8 - step * fall
        # the sleigh's n-th move (n from 1) happens on frame ts + per*n - 1
        t_drop = sleigh_t + per * (abs(drop_x - (sleigh_x + 8)) // speed) - 1
        main.at(t_drop, *actor(6, present, drop_x, py, vx=step, vy=2, clip=(0, 0, 320, ctop)))
        main.at(t_drop + fall + 12, 'stop', 6)
    # smoke from the three chimneys
    sa = film.frames('r-smoke-a', smoke_frames(scene, sprite(scene, 'smoke_a'), 7, seed=3))
    sb = film.frames('r-smoke-b', smoke_frames(scene, sprite(scene, 'smoke_b'), 7, seed=4))
    for k, ((cx, top), (img, n)) in enumerate(zip(chimneys, (sa, sb, sa))):
        h, w = film.images[img][1].shape
        h = min(h, YB - 1)
        cycle = 3 * (top + h)
        main.at(k * 90 + k, *actor(3 + k, img, cx - w // 2, top, vx=1, vy=-1, per=3, flipn=4, flipm=1,
                               wrap=('lt', -h, top), clip=(0, 0, 320, top), frames=n,
                               aper=min(63, cycle // n), hold=True))
    cream = nearest_index(scene, (248, 240, 225))
    f3 = film.image('r-flake3', flake(cream, 3))
    f2 = film.image('r-flake2', flake(cream, 2))
    # the flakes take the first slots, so they are redrawn first, before the
    # beam reaches the top of the sky (they pass behind the smoke and team)
    snowfall(main, film, scene, (0, 1, 2), [(80, 10, f3), (200, 90, f2), (290, 40, f3)], speed=2)
    # stars twinkle in the sky (not near the moon)
    sky = [p for p in interior(scr, 3, (8, 6, 312, 82), 2)
           if not (232 <= p[0] <= 308 and p[1] <= 70)]
    rng = np.random.default_rng(7)
    rng.shuffle(sky)
    stars = spread(sky, 12, 30)
    dim = nearest_index(scene, (125, 158, 195))
    bright = film.image('r-star', np.array([[3, cream, 3], [cream, cream, cream], [3, cream, 3]]))
    faint = film.image('r-star-dim', np.array([[3, 3, 3], [3, dim, 3], [3, 3, 3]]))
    period = 150
    for x, y in stars:
        main.at(0, 'patch', bright, x - 1, y - 1)
    st = Thread(loop=period)
    for i, (x, y) in enumerate(stars):
        t = (i * 37) % (period - 20) + 1
        st.at(t, 'patch', faint, x - 1, y - 1)
        st.at(t + 6 + i % 4 * 3, 'patch', bright, x - 1, y - 1)
    # warm lamplight in the windows
    p = palette6(scene)
    main.at(0, 'pal', 0, 0, 4, [shade(p[0], d) for d in (0, 2, 1, -1, 2, 0, -2, 1)])
    main.at(length - FADE, 'fade')
    return dict(name=scene, song=2, length=length, threads=[main, st])


def woodland(film):
    scene, unit = 'woodland', 9
    length = 288 * unit
    scr = background(scene)
    main = Thread()
    deer_r = sprite(scene, 'deer')
    dr, dl = film.image('w-deer-r', deer_r), film.image('w-deer-l', deer_r[:, ::-1])
    walk = walk_frames(deer_r, 26, 12, 3)
    wr = film.frames('w-walk-r', walk)
    wl = film.frames('w-walk-l', [f[:, ::-1] for f in walk])
    gait = dict(aper=8)
    # the deer walks in from the right on bar 3, stops by the pond, and goes
    # back the way it came on bar 18
    y0, stop_x = 112, 234
    walk_in = []
    for i, x in enumerate(range(322, stop_x - 1, -1)):
        walk_in.append((x, y0 - (1 if i % 8 in (2, 3, 4, 5) else 0)))
    walk_in[-1] = (stop_x, y0)
    pin = film.path(path_from_points(walk_in))
    t_in = 2 * 12 * unit
    main.at(t_in, *actor(0, wl[0], *walk_in[0], per=2, path=pin, frames=wl[1], **gait))
    # standing still by the pond once the path is done
    t_still = t_in + 2 * (len(walk_in) - 1) + 2
    main.at(t_still, 'stop', 0)
    main.at(t_still, *actor(0, dl, stop_x, y0))
    t_turn = 17 * 12 * unit
    walk_out = [(stop_x + i, y0 - (1 if i % 8 in (2, 3, 4, 5) else 0)) for i in range(0, 92)]
    pout = film.path(path_from_points(walk_out, finish='off'))
    main.at(t_turn, 'stop', 0)
    main.at(t_turn, *actor(0, dr, stop_x, y0))
    main.at(t_turn + 40, *actor(0, wr[0], stop_x, y0, per=2, path=pout, frames=wr[1], **gait))
    # a snowy branch sways in the top corner and now and then drops snow
    br = film.image('w-branch', sprite(scene, 'branch', mirror=True))
    main.at(0, *actor(1, br, 288, -6, vx=1, per=24, flipn=2, flipm=1))
    cream = nearest_index(scene, (248, 240, 225))
    clump = film.image('w-clump', flake(cream, 4))
    for t in (5 * 12 * unit, 11 * 12 * unit, 20 * 12 * unit):
        main.at(t, *actor(9, clump, 300, 10, vy=2, end=None, wrap=None))
        main.at(t + 100, 'stop', 9)
    # the ice glimmers and sparkles
    pond = interior(scr, 0, (30, 105, 200, 150), 3)
    rng = np.random.default_rng(3)
    rng.shuffle(pond)
    spots = spread(pond, 10, 18)
    spark = film.image('w-sparkle', sprite(scene, 'ice_sparkle'))
    glint = film.image('w-glint', sprite(scene, 'glint'))
    sp = Thread(loop=40 * len(spots))
    for i, (x, y) in enumerate(spots):
        img, w, h = (spark, 40, 16) if i % 2 else (glint, 16, 16)
        sp.at(40 * i, *actor(2 + i % 2, img, x - w // 2, y - h // 2))
        sp.at(40 * i + 14, 'stop', 2 + i % 2)
    p = palette6(scene)
    main.at(0, 'pal', 0, 0, 10, [shade(p[0], d) for d in (0, 1, 2, 1, 0, -1, 0, 1, 3, 1)])
    f3 = film.image('w-flake3', flake(cream, 3))
    f2 = film.image('w-flake2', flake(cream, 2))
    snowfall(main, film, scene, (4, 5, 6, 7, 8),
             [(40, 30, f3), (120, 140, f2), (180, 10, f3), (240, 90, f2), (300, 160, f3)],
             speed=4, sway=8)
    main.at(length - FADE, 'fade')
    return dict(name=scene, song=3, length=length, threads=[main, sp])


def square(film):
    scene, unit = 'square', 6
    length = 2 * 288 * unit
    scr = background(scene)
    main = Thread()
    car = sprite(scene, 'carolers')
    ci = film.image('s-carolers', car)
    # the carolers come in from the left on bar 2 and sing by the tree,
    # bobbing on every beat
    y0, stop_x = 196 - car.shape[0], 92
    walk = [(x, y0 - (1 if (x // 3) % 2 else 0)) for x in range(-car.shape[1], stop_x + 1)]
    walk[-1] = (stop_x, y0)
    pw = film.path(path_from_points(walk))
    t_in = 4 * unit + 12 * unit
    main.at(t_in, *actor(0, ci, *walk[0], per=2, path=pw))
    beat = 4 * unit
    t_sing = t_in + 2 * (len(walk) - 1) + 2
    t_sing += (-t_sing) % beat                   # on a beat
    main.at(t_sing, *actor(0, ci, stop_x, y0, vy=1, per=beat // 2, flipn=1, flipm=2))
    # the star on top twinkles, and the ornaments one after another
    glint = film.image('s-glint', sprite(scene, 'glint'))
    star = Thread(loop=96)
    star.at(0, *actor(1, glint, 160 - 6, 21 - 6))
    star.at(18, 'stop', 1)
    orn = blobs(scr, [6, 4], (108, 40, 212, 150), size=(6, 40), dims=(3, 8), fill=0.55)
    orn = spread(sorted(orn, key=lambda p: (p[0] * 7 + p[1] * 13) % 89), 8, 16)
    tw = Thread(loop=30 * len(orn), start=12)
    for i, (x, y) in enumerate(orn):
        tw.at(30 * i, *actor(2, glint, x - 6, y - 6))
        tw.at(30 * i + 10, 'stop', 2)
    # red baubles glow, lamplight flickers
    p = palette6(scene)
    main.at(0, 'pal', 0, 6, 6, [shade(p[6], d) for d in (0, 2, 4, 6, 4, 2, 0, -2)])
    main.at(0, 'pal', 1, 4, 4, [shade(p[4], d) for d in (0, 2, 1, -1, 2, 0, -2, 1)])
    cream = nearest_index(scene, (248, 240, 225))
    f3 = film.image('s-flake3', flake(cream, 3))
    f2 = film.image('s-flake2', flake(cream, 2))
    snowfall(main, film, scene, (3, 4, 5, 6, 7, 8),
             [(30, 20, f3), (90, 120, f2), (150, 60, f3), (210, 160, f2), (260, 30, f3), (305, 100, f2)],
             speed=3)
    main.at(length - FADE, 'fade')
    return dict(name=scene, song=4, length=length, threads=[main, star, tw])


# --- build ---------------------------------------------------------------------
def op_bytes(op, label):
    kind = op[0]
    if kind == 'halt':
        return [0]
    if kind == 'patch':
        _, img, x, y = op
        return [1, img, x & 255, x >> 8, y]
    if kind == 'actor':
        return [2, op[1]] + op[2]
    if kind == 'stop':
        return [3, op[1]]
    if kind == 'fade':
        return [4]
    if kind == 'mark':
        return []
    if kind == 'jump':
        return [5, f'<{label}_loop', f'>{label}_loop']
    if kind == 'wait':
        assert 0 < op[1] < 65536
        return [6, op[1] & 255, op[1] >> 8]
    if kind == 'pal':
        _, track, idx, per, colours = op
        return [7, track, idx, per, len(colours)] + \
            [v for c in colours for v in list(c) + [comp_id(c)]]
    raise ValueError(kind)


def main():
    spec = importlib.util.spec_from_file_location('songs', ROOT / 'music' / 'songs.py')
    songs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(songs)
    BUILD.mkdir(exist_ok=True)
    (BUILD / 'songs.asm').write_text(songs.assembly()[0])

    film = Film()
    scenes = []
    for make in (title, village, living_room, rooftops, woodland, square):
        first = len(film.images)
        sc = make(film)
        sc['images'] = list(range(first, len(film.images)))
        assert len(sc['threads']) <= T
        scenes.append(sc)

    # programs, and checks on what the engine can hold
    for si, sc in enumerate(scenes):
        sc['programs'] = [th.program() for th in sc['threads']]
        for prog in sc['programs']:
            for op in prog:
                if op[0] == 'actor':
                    first, last = op[2][0], op[2][1]
                    seq = range(first, last + 1) if op[2][2] & 0x80 else (first, last)
                    for img in seq:
                        h, w = film.images[img][1].shape
                        assert w <= BUF_W and h <= BUF_H, f'{film.images[img][0]} too big'
                    assert 0 <= op[1] < N
                if op[0] == 'pal':
                    assert op[1] < P and len(op[4]) <= 62      # 5 + 4n bytes
                    for c in op[4]:
                        comp_id(c)

    # ROM stream: boot + engine (from bank 0), then per scene palette, packed
    # screen and packed overlay
    blob = bytearray()
    starts, ovl_len, addr = [], [], {}
    for sc in scenes:
        ovl = bytearray()
        seen = {}                     # identical images share one copy
        for i in sc['images']:
            im = film.images[i][1]
            data = pack(im)
            key = (im.shape, data)
            if key not in seen:
                seen[key] = OVERLAY + len(ovl)
                ovl += data
            addr[i] = seen[key]
        assert OVERLAY + len(ovl) <= OVERLAY_END, f'{sc["name"]}: overlay images too large'
        starts.append(len(blob))
        blob += (SCENES / sc['name'] / 'palette.bin').read_bytes()
        blob += bytes(comp_id(c) for c in palette6(sc['name']))   # -> pal_k
        blob += compress((SCENES / sc['name'] / 'screen.bin').read_bytes())
        blob += compress(bytes(ovl))
        ovl_len.append(len(ovl))

    def write_data(engine_end):
        base = engine_end
        def bank(o): return (base + o) // 8192
        def rom(o): return 0x8000 + (base + o) % 8192
        t = [f'SCENE_COUNT = {len(scenes)}']
        def table(name, values):
            t.append(f'{name}:')
            for o in range(0, len(values), 24):
                t.append('.byte ' + ','.join(str(v) for v in values[o:o + 24]))
        table('scene_bank', [bank(o) for o in starts])
        table('scene_lo', [rom(o) & 255 for o in starts])
        table('scene_hi', [rom(o) >> 8 for o in starts])
        table('scene_ovl_lo', [v & 255 for v in ovl_len])
        table('scene_ovl_hi', [v >> 8 for v in ovl_len])
        table('scene_song', [sc['song'] for sc in scenes])
        lo, hi = [], []
        for si, sc in enumerate(scenes):
            for k in range(T):
                if k < len(sc['programs']):
                    lo.append(f'<s{si}t{k}')
                    hi.append(f'>s{si}t{k}')
                else:
                    lo.append(0)
                    hi.append(0)
        table('scene_thread_lo', lo)
        table('scene_thread_hi', hi)
        imgs = [im for _, im in film.images]
        table('img_w', [im.shape[1] for im in imgs])
        table('img_h', [im.shape[0] for im in imgs])
        table('img_lo', [addr[i] & 255 for i in range(len(imgs))])
        table('img_hi', [addr[i] >> 8 for i in range(len(imgs))])
        table('img_st', [(im.shape[1] + 1) // 2 for im in imgs])
        # the fade table itself, (v * level + 8) / 16, is made at start-up in
        # RAM at FADE_TAB (film.asm make_fade)
        table('fade_lo', [f'<(FADE_TAB+{64 * l})' for l in range(17)])
        table('fade_hi', [f'>(FADE_TAB+{64 * l})' for l in range(17)])
        comps = [composite(c) for c in COMP_IDS]
        table('comp_y', [c[0] for c in comps])
        table('comp_ph', [c[1] for c in comps])
        table('comp_am', [c[2] for c in comps])
        table('lum_g', LUM_G)
        for si, sc in enumerate(scenes):
            for k, prog in enumerate(sc['programs']):
                label = f's{si}t{k}'
                t.append(f'{label}:')
                for op in prog:
                    if op[0] == 'mark':
                        t.append(f'{label}_loop:')
                    else:
                        t.append('.byte ' + ','.join(str(v) for v in op_bytes(op, label)))
        for label, data in film.paths.items():
            table(label, data)
        (BUILD / 'film-data.asm').write_text('\n'.join(t) + '\n')

    # the engine's size decides where the scene data starts: settle it
    engine_end = 0x100
    for _ in range(4):
        write_data(engine_end)
        start, engine, sym = assemble(ROOT / 'src' / 'film.asm', ROOT)
        new_end = 0x100 + ((len(engine) + 255) // 256) * 256
        if new_end == engine_end:
            break
        engine_end = new_end
    assert start == 0x0800 and start + len(engine) <= sym['FADE_TAB']
    assert sym['FADE_TAB'] + 17 * 64 <= sym['LUM_TAB'] and sym['LUM_TAB'] + 64 <= 0x8000
    (BUILD / 'film-engine.bin').write_bytes(engine)
    pages = (len(engine) + 255) // 256
    wrapper = BUILD / 'film-boot-build.asm'
    wrapper.write_text(f'FILM_PAGES = {pages}\n.include "src/film-boot.asm"\n')
    _, boot, bsym = assemble(wrapper, ROOT)
    assert bsym['film_image'] == 0x8100 and bsym['copier_end'] - bsym['copier'] < 0x40
    stream = bytes(boot).ljust(engine_end, b'\xff') + bytes(blob)
    assert len(stream) <= 16 * 8192, f'{len(stream) - 16 * 8192} bytes over a 128K cartridge'
    crt = cartridge_image(stream[:8192], stream[8192:])
    (BUILD / 'christmas-film.crt').write_bytes(crt)
    total = sum(sc['length'] for sc in scenes)
    print(f'Film CRT: {len(scenes)} scenes, {total / 50:.0f} s, engine {len(engine):,} bytes, '
          f'{len(blob):,} bytes of scene data, {len(crt):,} bytes')
    verify(crt, sym, scenes, film, addr, '--quick' in sys.argv)


# --- check in the 6502 model ------------------------------------------------
IRQ_LINE, PQ = 251, 16     # film.asm
MODEL_BLACK = 0x19         # 6569R3 composite black level
LINE_CYCLES, FRAME_LINES, TOP_LINE = 63, 312, 51
IRQ_ENTRY = 90             # cycles from the raster IRQ to film_frame (KERNAL entry,
                           # the IRQ, the exit and the wait loop; generous)


def beam_check(log, t_irq):
    """Screen rows whose update straddles the moment the beam draws them:
    such a row shows part old, part new (an object half erased). Returns the
    sorted list of those rows (one line of margin either side)."""
    first, last = {}, {}
    for start, end, y, h in log:
        for r in range(y, y + h):
            first[r] = min(first.get(r, start), start)
            last[r] = max(last.get(r, end), end)
    bad = []
    for r in first:
        lines = (TOP_LINE + r - IRQ_LINE) % FRAME_LINES
        scan = t_irq + lines * LINE_CYCLES + 30
        if first[r] - LINE_CYCLES < scan < last[r] + LINE_CYCLES:
            bad.append(r)
    return sorted(bad)


PROFILE = None   # (sorted [(address, label)], {label: cycles}) when profiling


def run(cpu, address, budget):
    cpu.memory.ram[0x0200:0x0204] = bytes([0x20, address & 255, address >> 8, 0xea])
    cpu.pc = 0x0200
    n = 0
    mem = cpu.memory
    while cpu.pc != 0x0203:
        if PROFILE:
            import bisect
            labels, acc = PROFILE
            i = bisect.bisect_right(labels, (cpu.pc, '~')) - 1
            name = labels[i][1] if i >= 0 else '?'
            c0 = cpu.processorCycles + mem.blit_extra
        cpu.step()
        if PROFILE:
            acc[name] = acc.get(name, 0) + cpu.processorCycles + mem.blit_extra - c0
        n += 1
        assert n < budget, f'budget exceeded at ${cpu.pc:04x}'


def screen_of(mem):
    return unpack(bytes(mem.vram[:32000]), 320, 200)


class Expected:
    """The scene as the script says it should be: background patches,
    palette tracks and the fade, run the way film.asm runs them."""

    def __init__(self, sc, film):
        self.film = film
        self.bg = background(sc['name'])
        self.pal = [list(c) + [0] for c in palette6(sc['name'])]
        self.threads = [dict(prog=p, pc=0, wait=0, on=True) for p in sc['programs']]
        self.tracks = {}
        self.level, self.dir, self.tick = 0, 1, 0
        self.end = False
        self.written = [0] * 64
        self.lum = lum_table(MODEL_BLACK)
        self.comp = [0] * 48                               # overlay $A0-$CF
        for i in range(16):                                # written black at load
            self.comp_entry(i, 0)
        self.dirty = False

    def comp_entry(self, idx, level):
        y, ph, am = composite(self.pal[idx][:3])
        fade = lambda v: (v * level + 8) // 16
        self.comp[idx], self.comp[16 + idx], self.comp[32 + idx] = self.lum[fade(y)], ph, fade(am)

    def set_colour(self, idx, rgb):
        self.pal[idx][:3] = rgb
        if self.dir == 0 and self.level == 16:
            self.written[4 * idx:4 * idx + 3] = list(rgb)      # written at once
            self.comp_entry(idx, 16)
        else:
            self.dirty = True

    def frame(self):
        # palette first: tracks, fade, then the whole palette if needed
        for track in sorted(self.tracks, reverse=True):
            tr = self.tracks[track]
            tr['cnt'] -= 1
            if tr['cnt'] == 0:
                tr['cnt'] = tr['per']
                tr['step'] = (tr['step'] + 1) % len(tr['colours'])
                self.set_colour(tr['idx'], tr['colours'][tr['step']])
        if self.dir:
            self.tick += 1
            if not self.tick & 1:
                self.level += self.dir
                self.dirty = True
                if self.level == 0:
                    self.dir, self.end = 0, True
                elif self.level == 16:
                    self.dir = 0
        if self.dirty:
            self.written = [(v * self.level + 8) // 16 for c in self.pal for v in c]
            for i in range(16):
                self.comp_entry(i, self.level)
            self.dirty = False
        for th in self.threads:
            if not th['on']:
                continue
            if th['wait']:
                th['wait'] -= 1
                if th['wait']:
                    continue
            while True:
                op = th['prog'][th['pc']]
                th['pc'] += 1
                kind = op[0]
                if kind == 'halt':
                    th['on'] = False
                    break
                if kind == 'wait':
                    th['wait'] = op[1]
                    break
                if kind == 'jump':
                    th['pc'] = th['prog'].index(('mark',))
                elif kind == 'mark':
                    pass
                elif kind == 'patch':
                    _, img, x, y = op
                    im = self.film.images[img][1]
                    self.bg[y:y + im.shape[0], x:x + im.shape[1]] = im
                elif kind == 'fade':
                    self.dir, self.tick = -1, 0
                elif kind == 'pal':
                    _, track, idx, per, colours = op
                    self.tracks[track] = dict(idx=idx, per=per, cnt=per, step=0, colours=colours)
                    self.set_colour(idx, colours[0])


def verify(crt, sym, scenes, film, addr, quick):
    banks = []
    p = 64
    while p < len(crt):
        size = int.from_bytes(crt[p + 4:p + 8], 'big') - 16
        banks.append(crt[p + 16:p + 16 + size])
        p += 16 + size
    mem = Memory(banks)
    mem.ram[0xfda3] = 0x60              # KERNAL IOINIT: not needed in the model
    # a board with composite out and configurable luma/chroma, PAL black level,
    # so the composite path runs (and is timed) in every frame checked
    mem.overlay[0x87] |= 0x14
    mem.overlay[0x80] = MODEL_BLACK
    cpu = MPU(memory=mem)
    mem.clock = lambda: cpu.processorCycles
    all_hits = []
    cpu.pc = banks[0][0] | banks[0][1] << 8
    until(cpu, lambda: cpu.pc == sym['wait_frame'], 60_000_000)
    R = lambda name, i=0: mem.ram[sym[name] + i]
    sheets = []
    t_start = time.time()
    # FILM_DUMP=scene:first:end saves the model's frames (RGB) for comparing
    # with an emulator recording
    dump = os.environ.get('FILM_DUMP')
    if dump:
        name, a, b = dump.split(':')
        dump = (name, int(a), int(b))
    dumped = []
    for si, sc in enumerate(scenes):
        if si:
            cpu.pc = sym['next_scene']
            until(cpu, lambda: cpu.pc == sym['wait_frame'], 60_000_000)
        assert R('scene') == si
        exp = Expected(sc, film)
        assert (screen_of(mem) == exp.bg).all(), f'{sc["name"]}: background differs after loading'
        for i in sc['images']:
            im = film.images[i][1]
            st = (im.shape[1] + 1) // 2
            got = bytes(mem.vram[addr[i]:addr[i] + st * im.shape[0]])
            assert got == pack(im), f'{sc["name"]}: overlay image {film.images[i][0]} differs'
        assert list(mem.overlay[0x40:0x80]) == [0] * 64, 'scene not black before fading in'
        assert list(mem.overlay[0xa0:0xb0]) == [MODEL_BLACK] * 16 and \
            list(mem.overlay[0xc0:0xd0]) == [0] * 16, 'composite not black before fading in'
        assert mem.ram[0xd418] & 0x0f == 0x0f and R('music_on') == 1
        snaps, seen_slots, max_cycles = [], set(), 0
        frames = sc['length'] + 1
        snap_at = {int(frames * f) for f in (0.12, 0.3, 0.55, 0.8)}
        f = 0
        placed = [(0,)] * N             # nothing placed before the first frame
        beam_hits, worst_line = [], 0
        global PROFILE
        PROFILE = None
        if os.environ.get('FILM_PROFILE') == sc['name']:
            PROFILE = (sorted((a, k) for k, a in sym.items() if 0x0800 <= a < 0x8000), {})
        while True:
            mem.blit_log.clear()
            t_irq = cpu.processorCycles + mem.blit_extra - IRQ_ENTRY
            c0 = cpu.processorCycles + mem.blit_extra
            run(cpu, sym['film_frame'], 1_000_000)
            t_end = cpu.processorCycles + mem.blit_extra
            max_cycles = max(max_cycles, t_end - c0)
            worst_line = max(worst_line, (t_end - t_irq) // LINE_CYCLES)
            rows = beam_check(mem.blit_log, t_irq)
            if rows:
                beam_hits.append((f, rows))
                if os.environ.get('FILM_BEAMDEBUG'):
                    print(f'      {sc["name"]} frame {f}: blits (start, end, row, rows) after the IRQ:',
                          [(s - t_irq, e - t_irq, y, h) for s, e, y, h in mem.blit_log])
            assert R('pq_n') <= PQ, f'{sc["name"]} frame {f}: {R("pq_n")} patches queued'
            # the frame draws what the last one prepared: the screen shows the
            # background as it was before this frame's scripts ran
            bg_shown = exp.bg.copy()
            exp.frame()
            assert list(mem.overlay[0x40:0x80]) == exp.written, \
                f'{sc["name"]} frame {f}: palette differs'
            assert list(mem.overlay[0xa0:0xd0]) == exp.comp, \
                f'{sc["name"]} frame {f}: composite palette differs'
            # what is drawn now is exactly what was placed last frame
            drawn = [(R('d_on', s), R('d_xl', s) | R('d_xh', s) << 8, R('d_y', s), R('d_w', s),
                      R('d_h', s), R('d_img', s), R('d_sx', s), R('d_sy', s)) if R('d_on', s)
                     else (0,) for s in range(N)]
            assert drawn == placed, f'{sc["name"]} frame {f}: drawn state is not last placement'
            # this frame's placement for the next, worked out from the actor fields
            placed = []
            for s in range(N):
                if not R('a_on', s):
                    placed.append((0,))
                    continue
                if R('a_aper', s) & 0x80:
                    img_i = R('a_img', s) + R('a_alt', s)
                    assert img_i <= R('a_img2', s), f'{sc["name"]} frame {f}: slot {s} frame overrun'
                else:
                    img_i = R('a_img2', s) if R('a_alt', s) else R('a_img', s)
                img = film.images[img_i][1]
                X = R('a_xl', s) | R('a_xh', s) << 8
                Y = R('a_y', s)
                cx0 = R('a_cx0l', s) | R('a_cx0h', s) << 8
                cx1 = R('a_cx1l', s) | R('a_cx1h', s) << 8
                l, r = max(X, cx0), min(X + img.shape[1], cx1)
                tp, bt = max(Y, R('a_cy0', s)), min(Y + img.shape[0], R('a_cy1', s))
                if r <= l or bt <= tp:
                    placed.append((0,))
                    continue
                seen_slots.add(s)
                placed.append((1, l - XB, tp - YB, r - l, bt - tp, img_i, l - X, tp - Y))
            got = [(R('n_on', s), R('n_xl', s) | R('n_xh', s) << 8, R('n_y', s), R('n_w', s),
                    R('n_h', s), R('n_img', s), R('n_sx', s), R('n_sy', s)) if R('n_on', s)
                   else (0,) for s in range(N)]
            assert got == placed, f'{sc["name"]} frame {f}: placement {got} != {placed}'
            check = not quick or f % 25 == 0 or f in snap_at
            if check:
                want = bg_shown
                for d_ in drawn:
                    if not d_[0]:
                        continue
                    _, x, y, w, h, img_i, sx, sy = d_
                    part = film.images[img_i][1][sy:sy + h, sx:sx + w]
                    view = want[y:y + h, x:x + w]
                    view[part != 0] = part[part != 0]
                scr = screen_of(mem)
                if not (scr == want).all():
                    ys, xs = np.nonzero(scr != want)
                    raise AssertionError(f'{sc["name"]} frame {f}: {len(ys)} pixels differ, '
                                         f'first at ({xs[0]}, {ys[0]})')
                in_dump = dump and dump[0] in (sc['name'], 'all') and dump[1] <= f < dump[2]
                if f in snap_at or in_dump:
                    pal = np.array(exp.written).reshape(16, 4)[:, :3]
                    pal8 = (pal << 2) | (pal >> 4)
                    rgb = pal8[scr].astype(np.uint8)
                    if f in snap_at:
                        snaps.append(rgb)
                    if in_dump:
                        dumped.append(rgb)
            assert bool(R('end_flag')) == exp.end, f'{sc["name"]} frame {f}: end flag'
            if exp.end:
                break
            f += 1
            assert f <= frames + FADE, f'{sc["name"]}: did not end'
        if dumped:
            np.save(BUILD / f'model-{sc["name"]}-{dump[1]}.npy', np.stack(dumped))
            dumped.clear()
        if PROFILE:
            total = sum(PROFILE[1].values())
            print(f'      profile, cycles per frame ({f + 1} frames):')
            for k, v in sorted(PROFILE[1].items(), key=lambda kv: -kv[1])[:22]:
                print(f'        {k:16s} {v / (f + 1):8.0f}  {100 * v / total:4.1f}%')
            PROFILE = None
        end_line = (IRQ_LINE + worst_line) % 312
        print(f'PASS: {sc["name"]}: {f + 1} frames ({(f + 1) / 50:.1f} s) '
              f'{"spot-checked" if quick else "every frame exact"}, palette exact every frame, '
              f'actor slots used {sorted(seen_slots)}, worst frame {max_cycles:,} cycles '
              f'(done by raster line {end_line}), beam caught an update in {len(beam_hits)} frames')
        for fh, rows in beam_hits[:6]:
            print(f'      frame {fh}: rows {rows[0]}-{rows[-1]}')
        all_hits.extend((sc['name'], fh) for fh, _ in beam_hits)
        # the whole frame's work must end before the next IRQ, or a frame is lost
        assert worst_line < FRAME_LINES - 8, f'{sc["name"]}: a frame overruns ({worst_line} lines)'
        sheet = np.concatenate([np.concatenate(snaps[i:i + 2], axis=1)
                                for i in range(0, len(snaps), 2)], axis=0)
        Image.fromarray(sheet).resize((sheet.shape[1] * 2, sheet.shape[0] * 2),
                                      Image.Resampling.NEAREST).save(BUILD / f'film-{sc["name"]}-frames.png')
    print(f'      model run took {time.time() - t_start:.0f} s; '
          f'frames where the beam catches an update: {len(all_hits)}')
    assert not all_hits, 'the beam catches an update (objects would flicker)'


if __name__ == '__main__':
    main()
