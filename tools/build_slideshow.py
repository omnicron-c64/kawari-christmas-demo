"""Build build/christmas-slideshow.crt: the converted scenes on a Magic Desk
cartridge, shown one after another, and check it in the 6502 model.

Run tools/convert_art.py first (and with --dither for any '-dither' entry).
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from py65.devices.mpu6502 import MPU
from assemble import assemble
from convert_art import compress
from formats import cartridge_image
from verify import Memory, until

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / 'assets' / 'scenes'
BUILD = ROOT / 'build'
# (scene folder, screen file)
SHOW = [('title', 'screen.bin'), ('village', 'screen.bin'), ('living_room', 'screen.bin'), ('rooftops', 'screen.bin'),
        ('woodland', 'screen.bin'), ('woodland', 'screen-dither.bin'), ('square', 'screen.bin')]


def main():
    blob = bytearray()
    starts = []
    for scene, screen in SHOW:
        starts.append(len(blob))
        blob += (SCENES / scene / 'palette.bin').read_bytes()
        blob += compress((SCENES / scene / screen).read_bytes())
    banks_used = 1 + (len(blob) + 8191) // 8192
    assert banks_used <= 64, 'Magic Desk holds 64 banks of 8 KB'

    def bank(o): return 1 + o // 8192
    def addr(o): return 0x8000 + o % 8192
    tables = f'SCENE_COUNT = {len(SHOW)}\n'
    tables += 'scene_bank:\n.byte ' + ','.join(str(bank(o)) for o in starts) + '\n'
    tables += 'scene_lo:\n.byte ' + ','.join(str(addr(o) & 255) for o in starts) + '\n'
    tables += 'scene_hi:\n.byte ' + ','.join(str(addr(o) >> 8) for o in starts) + '\n'
    (BUILD / 'slideshow-tables.asm').write_text(tables)

    start, viewer, symbols = assemble(ROOT / 'src' / 'slideshow.asm', ROOT)
    assert start == 0xc000 and symbols['palbuf'] + 64 <= 0xd000
    (BUILD / 'slideshow-viewer.bin').write_bytes(viewer)
    pages = (len(viewer) + 255) // 256
    wrapper = BUILD / 'slideshow-boot-build.asm'
    wrapper.write_text(f'VIEWER_PAGES = {pages}\n.include "src/slideshow-boot.asm"\n')
    _, boot, _ = assemble(wrapper, ROOT)
    assert len(boot) <= 8192
    crt = cartridge_image(boot, bytes(blob))
    (BUILD / 'christmas-slideshow.crt').write_bytes(crt)
    print(f'Slideshow CRT: {len(SHOW)} scenes, {len(blob):,} bytes of scene data in '
          f'{banks_used - 1} banks, viewer {len(viewer)} bytes, {len(crt):,} bytes')

    # run it: cold start from bank 0, every scene must arrive exactly
    banks = []
    p = 64
    while p < len(crt):
        size = int.from_bytes(crt[p + 4:p + 8], 'big') - 16
        banks.append(crt[p + 16:p + 16 + size])
        p += 16 + size
    mem = Memory(banks)
    cpu = MPU(memory=mem)
    cpu.pc = banks[0][0] | banks[0][1] << 8
    for n, (scene, screen) in enumerate(SHOW):
        if n:
            cpu.pc = symbols['next']
        until(cpu, lambda: cpu.pc == symbols['wait'], 30_000_000)
        want = (SCENES / scene / screen).read_bytes()
        pal = (SCENES / scene / 'palette.bin').read_bytes()
        assert bytes(mem.vram[:32000]) == want, f'{scene}/{screen}: video RAM differs'
        assert bytes(mem.overlay[0x40:0x80]) == pal, f'{scene}: palette differs'
        assert mem.ram[0xd011] == 0x1b and mem.ram[0xd037] == 0x50
        print(f'PASS: {scene} ({screen}) unpacked from bank {bank(starts[n])}: '
              f'32,000 bytes and palette exact')


if __name__ == '__main__':
    main()
