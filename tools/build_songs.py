"""Build the film's five songs (music/songs.py):

  build/christmas-songs.sid     PSID with five subtunes
  build/christmas-jukebox.prg   C64 program, keys 1-5 choose a song
  build/christmas-jukebox.d64   the same on a disk image

and play every song twice through in the 6502 model, checking every SID
register after every frame against a reference player written in Python
(Reference below), plus the note/bar/beat counters and the loop.

  python tools/build_songs.py [--wav N]   also writes build/song-N.wav
                                          (song N, 1-5) rendered by the
                                          reference player's registers
                                          (needs nothing but Python; a
                                          rough guide, not a SID emulation)
"""
from pathlib import Path
import importlib.util
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from py65.devices.mpu6502 import MPU
from assemble import assemble
from formats import disk_image
from verify import Memory, call

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
SID_START = 0x1000
VOICES = (0, 7, 14)


def load_songs():
    spec = importlib.util.spec_from_file_location('songs', ROOT / 'music' / 'songs.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def petscii(text):
    return [147 if c == '\f' else 13 if c == '\n' else ord(c.upper()) for c in text]


class Reference:
    """music/player.asm, step by step, in Python: .regs are the SID
    registers after each tick()."""

    def __init__(self, t, song_index, meta, filt=None):
        self.t, self.s, self.meta = t, t['songs'][song_index], meta
        self.filt = filt or (lambda flt: flt)      # the 6581's: songs.filter_6581
        self.regs = [0] * 25
        self.regs[0x17] = self.s['frs']
        self.regs[0x18] = self.s['mode']
        self.v = {x: dict(inst=0, note=0, wpos=0, gate=0, pw=0, pwd=0, vdl=0, vct=0,
                          vdir=0, val=0, dp=0) for x in VOICES}
        self.cut = self.fdec = self.fmin = 0
        self.ticks = 1
        self.row = 0
        self.cue = self.loops = 0
        self.bar = self.beat = 0
        self.ubar, self.ubeat = meta['pickup'], meta['pickup'] % meta['beat']

    def inst(self, i):
        return self.t['insts'][i]

    def peek(self):
        steps = self.s['steps']
        if self.row == len(steps):
            return self.s['loop'], True
        return self.row, False

    def tick(self):
        self.ticks -= 1
        if self.ticks == 0:
            self.step()
        elif self.ticks == 2:
            r, _ = self.peek()
            for col, x in enumerate(VOICES):
                b = self.s['steps'][r][col]
                if b in (0, 255):
                    continue
                self.v[x]['gate'] = 0
                if self.inst(self.v[x]['inst']).hr:
                    self.regs[x + 5] = self.regs[x + 6] = 0
        for x in VOICES:
            self.frame(x)
        if self.s['fon']:
            c = self.cut - self.fdec
            if c < 0 or c < self.fmin:
                c = self.fmin
            self.cut = c
            self.regs[0x16] = c

    def step(self):
        self.ticks = self.meta['speed']
        r, wrapped = self.peek()
        if wrapped:
            self.loops += 1
        for col, x in enumerate(VOICES):
            b = self.s['steps'][r][col]
            v = self.v[x]
            if b == 0:
                continue
            if b == 255:
                v['gate'] = 0
                continue
            if b < 16:
                v['inst'], v['note'] = b, 0
            else:
                v['note'] = b & 0x7f
                v['inst'] = (self.s['ib'] if b & 0x80 else self.s['ia'])[col]
            ins = self.inst(v['inst'])
            self.regs[x + 5], self.regs[x + 6] = ins.ad, ins.sr
            v['wpos'] = self.t['wstart'][v['inst']]
            v['pw'], v['pwd'] = ins.pw, 0
            v['vdir'] = v['val'] = 0
            v['gate'] = 1
            v['vdl'] = ins.vib[0] if ins.vib else 0
            if ins.vib:
                v['vct'] = (ins.vib[2] + 1) >> 1
                v['dp'] = self.t['freq'][v['note']] >> ins.vib[1]
            flt = self.filt(ins.flt)
            if flt and flt[0]:
                self.cut, self.fdec, self.fmin = flt
            if x == 0:
                self.cue += 1
        self.row = r + 1
        if self.ubar == 0:
            self.bar += 1
            self.ubar = self.meta['bar']
        self.ubar -= 1
        if self.ubeat == 0:
            self.beat += 1
            self.ubeat = self.meta['beat']
        self.ubeat -= 1

    def frame(self, x):
        v = self.v[x]
        wt = self.t['wt']
        y = v['wpos']
        while wt[y][0] == 0xff:
            y = wt[y][1]
        wave, note = wt[y]
        self.regs[x + 4] = wave | v['gate']
        v['wpos'] = (y + 1) & 255
        freq = self.t['freq']
        if note & 0x80:
            f = freq[note & 0x7f]
        else:
            f = (freq[(note + v['note']) & 255] + v['val']) & 0xffff
        self.regs[x], self.regs[x + 1] = f & 255, f >> 8
        ins = self.inst(v['inst'])
        if ins.pws:
            if v['pwd'] == 0:
                v['pw'] = (v['pw'] + ins.pws) & 0xffff
                if v['pw'] >> 8 >= ins.pwhi:
                    v['pwd'] = 1
            else:
                v['pw'] = (v['pw'] - ins.pws) & 0xffff
                if v['pw'] >> 8 < ins.pwlo:
                    v['pwd'] = 0
        self.regs[x + 2], self.regs[x + 3] = v['pw'] & 255, v['pw'] >> 8
        if not ins.vib:
            return
        if v['vdl']:
            v['vdl'] -= 1
            return
        if v['vdir'] == 0:
            v['val'] = (v['val'] + v['dp']) & 0xffff
        else:
            v['val'] = (v['val'] - v['dp']) & 0xffff
        v['vct'] = (v['vct'] - 1) & 255
        if v['vct'] == 0:
            v['vct'] = ins.vib[2]
            v['vdir'] ^= 1


def render_wav(path, frames, seconds_per_frame=0.02, rate=44100):
    """A rough listening guide from register snapshots: oscillators,
    linear ADSR, a one-pole low-pass where the filter is on. Not a SID."""
    import math
    import random
    import wave as wavmod
    rates = [2, 8, 16, 24, 38, 56, 68, 80, 100, 250, 500, 800, 1000, 3000, 5000, 8000]
    drates = [r * 3 for r in rates]
    out = bytearray()
    phase = [0.0] * 3
    env = [0.0] * 3
    stage = ['r'] * 3
    gate = [0] * 3
    noise = [0.0] * 3
    lp = 0.0
    rnd = random.Random(1)
    n = int(rate * seconds_per_frame)
    for regs in frames:
        for vi, x in enumerate(VOICES):
            g = regs[x + 4] & 1
            if g and not gate[vi]:
                stage[vi] = 'a'
            if not g and gate[vi]:
                stage[vi] = 'r'
            gate[vi] = g
        cutoff = regs[0x16] * 8 * 5.8 + 30
        alpha = 1 - math.exp(-2 * math.pi * cutoff / rate)
        res = regs[0x17] >> 4
        for _ in range(n):
            mix = filt = 0.0
            for vi, x in enumerate(VOICES):
                f = (regs[x] | regs[x + 1] << 8) * 985248 / 16777216
                wave = regs[x + 4]
                ad, sr = regs[x + 5], regs[x + 6]
                sus = (sr >> 4) / 15
                if stage[vi] == 'a':
                    env[vi] += 1 / (rates[ad >> 4] * rate / 1000)
                    if env[vi] >= 1:
                        env[vi], stage[vi] = 1, 'd'
                elif stage[vi] == 'd':
                    env[vi] = max(sus, env[vi] - 1 / (drates[ad & 15] * rate / 1000))
                else:
                    env[vi] = max(0.0, env[vi] - 1 / (drates[sr & 15] * rate / 1000))
                old = phase[vi]
                phase[vi] = (phase[vi] + f / rate) % 1
                pw = ((regs[x + 2] | regs[x + 3] << 8) & 0xfff) / 4096
                s, k = 0.0, 0
                if wave & 0x10:
                    s += 4 * abs(phase[vi] - 0.5) - 1
                    k += 1
                if wave & 0x20:
                    s += 2 * phase[vi] - 1
                    k += 1
                if wave & 0x40:
                    s += 1 if phase[vi] < pw else -1
                    k += 1
                if wave & 0x80:
                    if phase[vi] < old:
                        noise[vi] = rnd.uniform(-1, 1)
                    s += noise[vi]
                    k += 1
                s = (s / k if k else 0) * env[vi]
                if regs[0x17] & (1 << vi):
                    filt += s
                else:
                    mix += s
            lp += alpha * (filt * (1 + res / 15) - lp)
            sample = (mix + lp) * (regs[0x18] & 15) / 15 / 3
            out += struct.pack('<h', max(-32767, min(32767, int(sample * 26000))))
    with wavmod.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(out))


def main():
    songs = load_songs()
    source, streams = songs.assembly()
    t = songs.tables()
    BUILD.mkdir(exist_ok=True)
    (BUILD / 'songs.asm').write_text(source)

    menu = '\fCHRISTMAS COMES TO COMMODORE\n\n'
    menu += ''.join(f'  {i + 1}  {s["name"]}\n' for i, s in enumerate(songs.SONGS))
    menu += f'\nPRESS 1-{len(songs.SONGS)} TO CHOOSE A SONG\n'
    (BUILD / 'jukebox-text.asm').write_text(
        'jukebox_text:\n.byte ' + ','.join(str(v) for v in petscii(menu) + [0]) + '\n')

    # PSID: player and songs alone at $1000
    wrapper = BUILD / 'songs-sid-build.asm'
    wrapper.write_text(f'mptr = $fb\n.org ${SID_START:04x}\n'
                       '.include "music/player.asm"\n.include "build/songs.asm"\n')
    start, program, symbols = assemble(wrapper, ROOT)
    assert start == SID_START
    count = len(songs.SONGS)
    header = b'PSID' + struct.pack('>HHHHHHHI', 2, 124, start, symbols['music_init'],
                                   symbols['music_tick'], count, 1, 0)
    header += b'Christmas Comes to Commodore'.ljust(32, b'\0')
    header += b'Traditional, arr. Kawari Demo'.ljust(32, b'\0')
    header += b'2026 Kawari Christmas Demo'.ljust(32, b'\0')
    header += struct.pack('>HBBBB', 0x34, 0, 0, 0, 0)
    assert len(header) == 124
    (BUILD / 'christmas-songs.sid').write_bytes(header + program)

    # jukebox
    jstart, jprogram, jsymbols = assemble(ROOT / 'src' / 'jukebox.asm', ROOT)
    assert jstart == 0x0801 and jsymbols['entry'] == 0x0810
    assert jstart + len(jprogram) < 0xa000
    prg = struct.pack('<H', jstart) + jprogram
    (BUILD / 'christmas-jukebox.prg').write_bytes(prg)
    (BUILD / 'christmas-jukebox.d64').write_bytes(disk_image(prg))
    print(f'SID: {count} subtunes, {len(program):,} bytes at ${start:04x}; '
          f'jukebox PRG {len(prg):,} bytes')

    wav_song = None
    if '--wav' in sys.argv:
        wav_song = int(sys.argv[sys.argv.index('--wav') + 1]) - 1

    # play each song twice through, every register checked every frame
    checked = [r for x in VOICES for r in range(x, x + 7)] + [0x16, 0x17, 0x18]
    # what oscillator 3 reads during the SID check: 2 = 8580, 3 = 6581,
    # 0 = never a clean reading (the player must then assume an 8580)
    runs = [(n, chip) for n in range(len(songs.SONGS)) for chip in (2, 3)] + [(0, 0)]
    for n, chip in runs:
        song = songs.SONGS[n]
        steps = streams[n]
        mem = Memory(kawari=False)
        mem.ram[start:start + len(program)] = program
        mem.ram[0xd41b] = chip
        cpu = MPU(memory=mem)
        cpu.a = n
        call(cpu, symbols['music_init'])
        is6581 = chip == 3
        assert mem.ram[symbols['m_sid']] == is6581
        ref = Reference(t, n, song, songs.filter_6581 if is6581 else None)
        sym = lambda name: mem.ram[symbols[name]]
        frames, worst = 0, 0
        snapshots = []
        while sym('music_loops') < 2:
            c0 = cpu.processorCycles
            call(cpu, symbols['music_tick'])
            worst = max(worst, cpu.processorCycles - c0)
            ref.tick()
            frames += 1
            got = mem.ram[0xd400:0xd419]
            for r in checked:
                assert got[r] == ref.regs[r], \
                    f'{song["name"]} frame {frames}: ${0xd400 + r:04x} = ${got[r]:02x}, ' \
                    f'reference ${ref.regs[r]:02x}'
            assert sym('music_cue') == ref.cue & 255 and sym('music_bar') == ref.bar & 255
            assert sym('music_beat') == ref.beat & 255 and sym('music_loops') == ref.loops
            if n == wav_song and ref.loops < 1:
                snapshots.append(list(ref.regs))
            assert frames < 100_000
        length = len(steps)
        loop = t['songs'][n]['loop']
        played = length + (length - loop)       # intro once, then the loop
        notes_ = sum(1 for st in steps if st[0] not in (0, 255))
        assert frames == played * song['speed'] + 1, (frames, played)
        assert sym('music_bar') == played // song['bar'] + (1 if song['pickup'] == 0 else 0)
        sid = {2: '8580', 3: '6581', 0: 'unknown SID -> 8580'}[chip]
        print(f'PASS: {n + 1} {song["name"]} ({sid}): {length // song["bar"]} bars, '
              f'{notes_} melody notes, {length * song["speed"] / 50:.1f} s, looped twice, '
              f'every register exact every frame; slowest tick {worst} cycles')
        if n == wav_song and chip == 2:
            out = BUILD / f'song-{n + 1}.wav'
            render_wav(out, snapshots)
            print(f'  wrote {out.name} ({len(snapshots) / 50:.1f} s, rough preview)')


if __name__ == '__main__':
    main()
