"""Convert the painted scene art into Kawari 320x200x16 data.

For each scene:
  * the 8:5 background is reduced to 320x200 (area averaging);
  * one 16-entry palette (6 bits per component, as the Kawari stores it) is
    chosen from the background plus the scene's sprites (weighted k-means in
    OKLab, so the choice follows perceived colour);
  * palette index 0 is the colour the scene's sprites need least: the blitter
    treats index 0 in a source as transparent, so sprites are mapped to
    indexes 1-15 only;
  * sprites are cut from the transparent sheets (one per grid cell), their
    alpha is thresholded (the sheets have soft, coloured fringes), and they
    are scaled to a target height in screen pixels.

Output, per scene, in assets/scenes/<scene>/:
  screen.bin    32,000 bytes, 160 per line, high nibble = left pixel
  palette.bin   64 bytes, R,G,B,0 per entry (0-63), as written to $D040-$D07F
  <sprite>.bin  rows of ceil(w/2) bytes, index 0 = transparent
  preview.png / preview-dither.png   the screen at 2x, in its palette
  sprites.png   the scene's sprites on a neutral checker, 3x
and assets/scenes/budget.json with sizes (raw and compressed).

Usage: python tools/convert_art.py [--dither] [scene ...]
"""
from pathlib import Path
import json
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / 'source_art'
OUT = ROOT / 'assets' / 'scenes'
W, H = 320, 200

SHEET_CHAR = ('Sprites/Commodore 64 Christmas sprite sheet.png', 4, 2)
SHEET_FX = ('Sprites/C64 Christmas Snow and Lights.png', 4, 3)

# name: (sheet, column, row)
SPRITES = {
    'sleigh':     (SHEET_CHAR, 0, 0), 'reindeer_a': (SHEET_CHAR, 1, 0),
    'reindeer_b': (SHEET_CHAR, 2, 0), 'present':    (SHEET_CHAR, 3, 0),
    'deer':       (SHEET_CHAR, 0, 1), 'locomotive': (SHEET_CHAR, 1, 1),
    'carriage':   (SHEET_CHAR, 2, 1), 'carolers':   (SHEET_CHAR, 3, 1),
    'snow_large': (SHEET_FX, 0, 0),   'snow_medium': (SHEET_FX, 1, 0),
    'snow_small': (SHEET_FX, 2, 0),   'smoke_a':    (SHEET_FX, 3, 0),
    'smoke_b':    (SHEET_FX, 0, 1),   'flame_large': (SHEET_FX, 1, 1),
    'flame_small': (SHEET_FX, 2, 1),  'glint':      (SHEET_FX, 3, 1),
    'ice_sparkle': (SHEET_FX, 0, 2),  'window_lit': (SHEET_FX, 1, 2),
    'bulb':       (SHEET_FX, 2, 2),   'branch':     (SHEET_FX, 3, 2),
}

# scene: (background, {sprite: height in screen pixels}); heights are first
# guesses from the backgrounds' proportions and are meant to be tuned
SCENES = {
    'village': ('Backgrounds/Snowy Village at Dusk.png',
                {'window_lit': 16, 'snow_large': 36, 'snow_medium': 24,
                 'snow_small': 16, 'smoke_a': 28, 'smoke_b': 30}),
    'living_room': ('Backgrounds/Cozy Christmas Room with Toy Railway.png',
                    {'flame_large': 30, 'flame_small': 22, 'glint': 16,
                     'locomotive': 20, 'carriage': 16}),
    'rooftops': ('Backgrounds/Moonlit Snowy Village Rooftops.png',
                 {'sleigh': 30, 'reindeer_a': 26, 'reindeer_b': 26, 'present': 18}),
    'woodland': ('Backgrounds/Moonlit Snowy Woodland Pond.png',
                 {'deer': 40, 'branch': 30, 'ice_sparkle': 16, 'glint': 16}),
    'square': ('Backgrounds/Snowy Village Christmas Square.png',
               {'carolers': 46, 'bulb': 14}),
    # the title uses the fixed palette from its draft (Title Screen/*.md);
    # index 0 is the ink colour, so its sprites use 1-15 as everywhere
    'title': ('../Title Screen/Vintage Commodore Christmas Toy Window.png',
              {'locomotive': 18, 'carriage': 15, 'glint': 13, 'snow_small': 7},
              ['131B2D', '202F4B', '344D71', '617FA4', 'A1B7C9', 'F6EBD1', '3A251F', '704536',
               'A36D45', '662930', 'A84639', 'CF5E48', '1D3B31', '3F6341', 'D58C3B', 'FFD27D']),
}

# sprites a scene borrows from another scene's set for the film; they are
# mapped to the scene's palette but take no part in choosing it, so the
# scene's colours stay exactly as they were
EXTRA = {
    'rooftops': {'smoke_a': 22, 'smoke_b': 24},
    'square': {'glint': 13},
}

SPRITE_WEIGHT = 0.25  # the scene's sprites, together, against the background
CHROMA_BOOST = 2.0     # extra weight for saturated colours (0 = by area only)


# --- colour ---------------------------------------------------------------
def srgb_to_lin(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def oklab(rgb):
    l = srgb_to_lin(np.asarray(rgb, dtype=np.float64))
    m = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                  [0.2119034982, 0.6806995451, 0.1073969566],
                  [0.0883024619, 0.2817188376, 0.6299787005]])
    lms = np.cbrt(l @ m.T)
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    return lms @ m2.T


def to6(rgb8):
    return np.clip(np.round(np.asarray(rgb8) * 63 / 255), 0, 63).astype(int)


def from6(rgb6):
    # how the core shows it: 6 bits widened by repeating the top bits
    v = np.asarray(rgb6, dtype=int)
    return (v << 2) | (v >> 4)


def kmeans(points, weights, k=16, iters=40, seed=1):
    rng = np.random.default_rng(seed)
    p = weights / weights.sum()
    centers = [points[rng.choice(len(points), p=p)]]
    for _ in range(1, k):                       # k-means++ start
        d = np.min(((points[:, None, :] - np.array(centers)[None]) ** 2).sum(-1), axis=1)
        q = d * weights
        centers.append(points[rng.choice(len(points), p=q / q.sum())])
    c = np.array(centers)
    for _ in range(iters):
        lab = np.argmin(((points[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
        for j in range(k):
            sel = lab == j
            if sel.any():
                c[j] = np.average(points[sel], axis=0, weights=weights[sel])
    return c


# --- sprites --------------------------------------------------------------
_sheets = {}


def sprite_rgba(name):
    (path, cols, rows), cx, cy = SPRITES[name]
    if path not in _sheets:
        _sheets[path] = Image.open(ART / path).convert('RGBA')
    sheet = _sheets[path]
    cw, ch = sheet.width / cols, sheet.height / rows
    cell = sheet.crop((round(cx * cw), round(cy * ch), round((cx + 1) * cw), round((cy + 1) * ch)))
    a = np.asarray(cell)[:, :, 3]
    mask = a >= 160
    # Pieces of a neighbouring sprite reach into some cells: drop every piece
    # that touches the cell's edge, unless it is the largest (the sprite).
    lab, sizes = components(mask)
    big = int(np.argmax(sizes)) + 1
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    drop = [l for l in edge if l != big]
    keep = mask & ~np.isin(lab, drop)
    ys, xs = np.nonzero(keep)
    box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    arr = np.asarray(cell).copy()
    arr[~keep, 3] = 0
    return Image.fromarray(arr).crop(box)


def components(mask):
    """4-connected pieces of a boolean mask: (labels, sizes)."""
    from collections import deque
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    sizes = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if lab[y0, x0]:
            continue
        n = len(sizes) + 1
        lab[y0, x0] = n
        q = deque([(y0, x0)])
        count = 0
        while q:
            y, x = q.popleft()
            count += 1
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not lab[yy, xx]:
                    lab[yy, xx] = n
                    q.append((yy, xx))
        sizes.append(count)
    return lab, np.array(sizes)


def scaled_sprite(name, height):
    img = sprite_rgba(name)
    w = max(1, round(img.width * height / img.height))
    small = img.resize((w, height), Image.Resampling.BOX)   # premultiplied in Pillow
    arr = np.asarray(small).astype(np.float64)
    # small sprites keep fainter edge pixels, or their thin lines break up
    opaque = arr[:, :, 3] >= (64 if height < 20 else 128)
    return arr[:, :, :3], opaque


# --- conversion -----------------------------------------------------------
def nearest(lab_pixels, lab_palette):
    return np.argmin(((lab_pixels[:, None, :] - lab_palette[None]) ** 2).sum(-1), axis=1)


def dither(rgb, pal8, allowed):
    """Floyd-Steinberg in linear light, onto the allowed palette entries."""
    h, w, _ = rgb.shape
    lin = srgb_to_lin(rgb.astype(np.float64))
    plin = srgb_to_lin(pal8.astype(np.float64))
    plab = oklab(pal8)
    out = np.zeros((h, w), dtype=int)
    for y in range(h):
        for x in range(w):
            c = np.clip(lin[y, x], 0, 1)
            c8 = np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055) * 255
            lab = oklab(c8[None])[0]
            i = allowed[np.argmin(((plab[allowed] - lab) ** 2).sum(-1))]
            out[y, x] = i
            e = c - plin[i]
            if x + 1 < w: lin[y, x + 1] += e * 7 / 16
            if y + 1 < h:
                if x > 0: lin[y + 1, x - 1] += e * 3 / 16
                lin[y + 1, x] += e * 5 / 16
                if x + 1 < w: lin[y + 1, x + 1] += e * 1 / 16
    return out


def pack(idx):
    h, w = idx.shape
    if w % 2:
        idx = np.concatenate([idx, np.zeros((h, 1), dtype=idx.dtype)], axis=1)
    return ((idx[:, 0::2] << 4) | idx[:, 1::2]).astype(np.uint8).tobytes()


def compress(data):
    """The demo's stream format: high bit = run (count-1 in low bits), else literals."""
    out = bytearray()
    i = 0
    while i < len(data):
        run = 1
        while i + run < len(data) and run < 128 and data[i + run] == data[i]:
            run += 1
        if run >= 3:
            out += bytes([0x80 | run - 1, data[i]])
            i += run
        else:
            start = i
            i += 1
            while i < len(data) and i - start < 128:
                if i + 2 < len(data) and data[i] == data[i + 1] == data[i + 2]:
                    break
                i += 1
            out.append(i - start - 1)
            out += data[start:i]
    return bytes(out)


def checker(w, h, s):
    yy, xx = np.mgrid[0:h, 0:w]
    v = np.where(((yy // (4 * s)) + (xx // (4 * s))) % 2, 96, 128)
    return np.stack([v, v, v], -1).astype(np.uint8)


def convert(scene, use_dither):
    bg_path, wanted, *fixed = SCENES[scene]
    bg = Image.open(ART / bg_path).convert('RGB').resize((W, H), Image.Resampling.BOX)
    bg_rgb = np.asarray(bg).astype(np.float64)
    sprites = {n: scaled_sprite(n, h) for n, h in wanted.items()}

    bg_px = bg_rgb.reshape(-1, 3)
    sp_px = np.concatenate([rgb[op] for rgb, op in sprites.values()])
    if fixed:
        pal6 = to6([[int(h[i:i + 2], 16) for i in (0, 2, 4)] for h in fixed[0]])
        pal8 = from6(pal6)
        plab = oklab(pal8)
    else:
        pal6, pal8, plab = choose_palette(bg_px, sp_px)
    sprites.update({n: scaled_sprite(n, h) for n, h in EXTRA.get(scene, {}).items()})

    allowed_bg = np.arange(16)
    if use_dither:
        idx = dither(bg_rgb, pal8, allowed_bg)
    else:
        idx = nearest(oklab(bg_px), plab).reshape(H, W)
    return write_scene(scene, use_dither, idx, pal6, pal8, plab, sprites)


def choose_palette(bg_px, sp_px):
    pts = np.concatenate([bg_px, sp_px])
    wts = np.concatenate([np.ones(len(bg_px)),
                          np.full(len(sp_px), SPRITE_WEIGHT * len(bg_px) / max(1, len(sp_px)))])
    lab = oklab(pts)
    # strongly coloured accents (red houses, berries, bulbs) are small but
    # catch the eye: weight by chroma so they keep a palette entry
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    wts = wts * (1 + CHROMA_BOOST * chroma / 0.1)
    # k-means on unique colours (weights summed) keeps it quick
    key = np.round(lab * 400).astype(np.int64)
    _, inv = np.unique(key[:, 0] * 10**8 + key[:, 1] * 10**4 + key[:, 2], return_inverse=True)
    uw = np.bincount(inv, weights=wts)
    ulab = np.zeros((len(uw), 3))
    np.add.at(ulab, inv, lab * wts[:, None])
    ulab /= uw[:, None]
    centers_lab = kmeans(ulab, uw)
    # back to RGB: the weighted mean RGB of each cluster's members
    member = nearest(lab, centers_lab)
    pal8 = np.array([np.average(pts[member == j], axis=0, weights=wts[member == j])
                     if (member == j).any() else [0, 0, 0] for j in range(16)])
    pal6 = to6(pal8)
    pal8 = from6(pal6)                             # what the screen will show
    plab = oklab(pal8)

    # index 0: the entry the sprites use least (ties: least used overall)
    sp_use = np.bincount(nearest(oklab(sp_px), plab), minlength=16)
    all_use = np.bincount(nearest(oklab(bg_px), plab), minlength=16)
    zero = min(range(16), key=lambda j: (sp_use[j], all_use[j]))
    order = [zero] + [j for j in range(16) if j != zero]
    return pal6[order], pal8[order], plab[order]


def write_scene(scene, use_dither, idx, pal6, pal8, plab, sprites):
    d = OUT / scene
    d.mkdir(parents=True, exist_ok=True)
    screen = pack(idx)
    assert len(screen) == 32000
    (d / ('screen-dither.bin' if use_dither else 'screen.bin')).write_bytes(screen)
    (d / 'palette.bin').write_bytes(bytes(int(v) for e in pal6 for v in (*e, 0)))
    Image.fromarray(pal8[idx].astype(np.uint8)).resize((W * 2, H * 2), Image.Resampling.NEAREST) \
        .save(d / ('preview-dither.png' if use_dither else 'preview.png'))

    # sprites onto entries 1-15
    info = {}
    tiles = []
    for n, (rgb, op) in sprites.items():
        h, w = op.shape
        si = np.zeros((h, w), dtype=int)
        if op.any():
            si[op] = 1 + nearest(oklab(rgb[op]), plab[1:])
        data = pack(si)
        (d / f'{n}.bin').write_bytes(data)
        info[n] = {'w': w, 'h': h, 'stride': (w + 1) // 2, 'bytes': len(data)}
        img = checker(w * 3, h * 3, 3)
        big = np.kron(si, np.ones((3, 3), dtype=int))
        img[big > 0] = pal8[big[big > 0]]
        tiles.append(img)
    # contact sheet
    tw = sum(t.shape[1] for t in tiles) + 8 * (len(tiles) + 1)
    th = max(t.shape[0] for t in tiles) + 16
    sheet = np.full((th, tw, 3), 48, dtype=np.uint8)
    x = 8
    for t in tiles:
        sheet[8:8 + t.shape[0], x:x + t.shape[1]] = t
        x += t.shape[1] + 8
    Image.fromarray(sheet).save(d / 'sprites.png')

    return {'screen_bytes': 32000, 'screen_compressed': len(compress(screen)),
            'colours_used': int(len(np.unique(idx))),
            'palette_rgb6': pal6.tolist(), 'sprites': info,
            'sprite_bytes': sum(v['bytes'] for v in info.values())}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    use_dither = '--dither' in sys.argv
    scenes = args or list(SCENES)
    OUT.mkdir(parents=True, exist_ok=True)
    budget_path = OUT / 'budget.json'
    budget = json.loads(budget_path.read_text()) if budget_path.exists() else {}
    for s in scenes:
        r = convert(s, use_dither)
        key = s + ('-dither' if use_dither else '')
        budget[key] = r
        print(f'{key:20s} screen {r["screen_compressed"]:6,} bytes packed, '
              f'{r["colours_used"]} colours, {len(r["sprites"])} sprites {r["sprite_bytes"]:,} bytes')
    budget_path.write_text(json.dumps(budget, indent=2) + '\n')


if __name__ == '__main__':
    main()
