"""Build build/kawari-info.prg (src/kawari-info.asm): prints what a VIC-II
Kawari reports about itself (firmware, variant, capabilities, composite
luma/phase/amplitude), to find out why colours look wrong on a board.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assemble import assemble

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'


def main():
    BUILD.mkdir(exist_ok=True)
    start, code, sym = assemble(ROOT / 'src' / 'kawari-info.asm', ROOT)
    assert start == 0x0801 and sym['start'] == 2061
    out = BUILD / 'kawari-info.prg'
    out.write_bytes(bytes([start & 255, start >> 8]) + bytes(code))
    print(f'{out.name}: {len(code) + 2} bytes')


if __name__ == '__main__':
    main()
