"""The five songs of the Christmas film: fresh three-voice arrangements of
traditional (public domain) tunes, for music/player.asm.

Each song is a melody, written as (note, length in sixteenths), plus one
chord per bar ('G C' = two chords, each half a bar). The bass and the third
voice are generated from the chords in the song's accompaniment style, so
every bar has exactly the right length.

A song may start with a pickup (notes before the first downbeat). The loop
must be whole bars: the pickup then completes the song's last bar when the
song wraps around, as in O Christmas Tree. A song may also have an intro
(whole bars, played once; the loop goes back to the bar after it).

Voice 1 is the melody, voice 2 the bass, voice 3 the accompaniment.

Instruments (Inst) are played by music/player.asm, which updates every
voice every frame (50 Hz):
  wave    a short program, one entry per frame: (waveform, note offset),
          or (waveform, ('abs', note)) for a fixed pitch (drums). After the
          last entry it jumps back to entry `loop` (default: the last one,
          i.e. hold). Fast offsets (0, 4, 7) make a one-voice chord.
  pw, pws, pwlo, pwhi
          pulse width, swept by pws each frame, bouncing between the high
          bytes pwlo and pwhi (the warm, moving "chorus" of SID pulses).
  vib     (delay frames, depth shift, half period): vibrato starting after
          the delay, depth = note frequency >> shift.
  flt     (start, fall, floor): the filter cutoff jumps to start when the
          note begins and falls by `fall` each frame (a plucked, "wah" bass).
          The song says which voices go through the filter.
  hr      hard restart: two frames before the voice's next note its
          envelope is cleared, so every note attacks the same way. Without
          it the gate is still dropped two frames before the next note.

Each step is one byte per voice: 0 = hold, 255 = rest, 1-15 = drum
(instrument 1-15, fixed pitch), 16-125 = note on the voice's instrument,
+128 = the same note on its alternative instrument. The player's stream
packs the steps into rows (see encode): only the voices with something new,
and a count of the empty steps that follow.
"""

PAL_CLOCK = 985248
HR_FRAMES = 2

CHORDS = {   # bass root, then the three accompaniment tones
    'C':  ('C3', 'E4', 'G4', 'C5'),
    'F':  ('F2', 'C4', 'F4', 'A4'),
    'G':  ('G2', 'D4', 'G4', 'B4'),
    'D':  ('D3', 'F#4', 'A4', 'D5'),
    'E':  ('E3', 'G#4', 'B4', 'E5'),
    'Am': ('A2', 'C4', 'E4', 'A4'),
    'Em': ('E3', 'E4', 'G4', 'B4'),
    'B':  ('B2', 'D#4', 'F#4', 'B4'),
}


def midi(name):
    if name == '-':
        return 255
    offsets = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
    n = 12 * (int(name[-1]) + 1) + offsets[name[0]]
    return n + (1 if '#' in name else 0) - (1 if name[1:2] == 'b' else 0)


def notes(text):
    """'G5:6 F5:2 E5:4' -> [('G5', 6), ('F5', 2), ('E5', 4)]."""
    out = []
    for item in text.split():
        n, d = item.split(':')
        out.append((n, int(d)))
    return out


def alt(seq):
    """The same notes, played on the voice's alternative instrument."""
    return [(n, d, True) for n, d in seq]


# --- instruments -----------------------------------------------------------
NOISE, PULSE, SAW, TRI = 0x80, 0x40, 0x20, 0x10


class Inst:
    def __init__(self, ad, sr, wave, loop=None, pw=0x800, pws=0, pwlo=2, pwhi=12,
                 vib=None, flt=None, hr=True):
        assert 1 <= len(wave) and all(w & 1 == 0 for w, _ in wave)
        self.ad, self.sr, self.wave = ad, sr, wave
        self.loop = len(wave) - 1 if loop is None else loop
        assert 0 <= self.loop < len(wave)
        assert 0 <= pw < 0x1000 and 0 <= pws < 128
        assert pws == 0 or 1 <= pwlo < pwhi <= 14
        self.pw, self.pws, self.pwlo, self.pwhi = pw, pws, pwlo, pwhi
        self.vib = vib          # (delay >= 1, shift 1-15, half period >= 1)
        if vib:
            assert vib[0] >= 1 and 1 <= vib[1] <= 15 and vib[2] >= 1
        self.flt = flt          # (start >= 1, fall, floor)
        self.hr = hr


# The filter settings in the instruments are for the 8580, whose cutoff is
# close to linear. The 6581's filter is much darker for the same value (and
# never quite closes), so the player uses a second set for it, made here.
# Measured in VICE (reSID): a sawtooth through the low-pass filter, the
# spectral centroid at each cutoff high byte 0, 8, ... 248 on both chips;
# this is, for each 8580 value, the 6581 value that sounds as bright. Real
# 6581s differ from chip to chip, so it is a good middle, not exact.
TO_6581 = [0, 24.3, 40.7, 50.4, 58.4, 67.2, 74.8, 81.7, 88.6, 95.3, 102.1, 108.7, 114.9,
           124.3, 131.9, 136.0, 140.4, 144.3, 148.4, 152.7, 156.9, 157.5, 162.0, 167.5,
           171.4, 174.7, 178.9, 182.8, 186.6, 192.4, 202.8, 205.7]


def cutoff_6581(v):
    k = min(v / 8, 31)
    i = min(int(k), 30)
    return min(255, round(TO_6581[i] + (TO_6581[i + 1] - TO_6581[i]) * (k - i)))


def filter_6581(flt):
    """(start, fall, floor) for the 6581 that sounds like flt on the 8580."""
    if not flt:
        return None
    start, fall, floor = flt
    s6, f6 = cutoff_6581(start), cutoff_6581(floor)
    fall6 = max(1, round(fall * (s6 - f6) / (start - floor))) if fall and start > floor else fall
    return (s6, fall6, f6)


def plain(wave, ad, sr, pw):
    """One waveform, nothing moving: the original film instruments."""
    return Inst(ad, sr, [(wave, 0)], pw=pw)


DRUMS = {   # fixed-pitch percussion, instruments 1-15
    # sleigh bells: bright noise flickering between pitches
    'jingle': Inst(0x03, 0x03, [(NOISE, ('abs', 100)), (NOISE, ('abs', 104)),
                                (NOISE, ('abs', 98)), (NOISE, ('abs', 106))], loop=0),
    'shake':  Inst(0x06, 0x06, [(NOISE, ('abs', 103)), (NOISE, ('abs', 98)),
                                (NOISE, ('abs', 106)), (NOISE, ('abs', 100))], loop=0),
}

# Jingle Bells
BELL_LEAD = Inst(0x09, 0xa9, [(PULSE, 12), (PULSE, 0)], pw=0x400, pws=0x28, pwlo=3, pwhi=11,
                 vib=(14, 6, 4))
SAW_LEAD = Inst(0x0a, 0xd9, [(SAW, 12), (SAW, 0)], pw=0x600,
                vib=(10, 6, 4))
PLUCK_BASS = Inst(0x07, 0x59, [(PULSE, 0)], pw=0x500, pws=0x18, pwlo=3, pwhi=9,
                  flt=(0x60, 3, 0x14))
CHORD_STAB = Inst(0x05, 0x05, [(PULSE, 0), (PULSE, 4), (PULSE, 7), (PULSE, 12)], loop=0,
                  pw=0x700, pws=0x40, pwlo=3, pwhi=12)

# Each song gets a character. Bright songs (Deck the Halls, Jingle Bells,
# We Wish You) are punchy: brass-like attacks, filtered pluck basses, hard
# restart. Soft, slow songs (O Christmas Tree, Silent Night) are mellow:
# triangle tones, gentle attacks, slow late vibrato, no hard restart and
# long releases, so the notes ring into each other.

# Deck the Halls: brass lead (a saw blat into a sweeping pulse), bouncy
# filtered bass, harpsichord-like narrow-pulse arpeggios; the last verse on
# a brighter lead
DECK_BRASS = Inst(0x28, 0xa9, [(SAW, 0), (SAW, 0), (PULSE, 0)], pw=0x300, pws=0x30,
                  pwlo=2, pwhi=10, vib=(16, 6, 4))
DECK_BRIGHT = Inst(0x08, 0xb9, [(PULSE, 12), (PULSE, 0)], pw=0x600, pws=0x50, pwlo=3, pwhi=12,
                   vib=(12, 6, 4))
DECK_BASS = Inst(0x08, 0x69, [(PULSE, 0)], pw=0x400, pws=0x10, pwlo=3, pwhi=8,
                 flt=(0x50, 2, 0x18))
HARPSICHORD = Inst(0x05, 0x45, [(PULSE, 12), (PULSE, 0)], pw=0x200, pws=0x20, pwlo=1, pwhi=6)

# O Christmas Tree (mellow): soft triangle lead that sings late, round
# triangle bass, music-box chimes an octave up that ring on
TREE_LEAD = Inst(0x1a, 0x8b, [(TRI, 0)], vib=(20, 7, 6), hr=False)
TREE_BASS = Inst(0x0a, 0x7a, [(TRI, 0)], hr=False)
MUSIC_BOX = Inst(0x09, 0x09, [(TRI, 12)], hr=False)

# Silent Night (the softest): slow-attack triangle lead with slow vibrato,
# soft triangle bass, a dark filtered pulse harp rocking underneath
NIGHT_LEAD = Inst(0x3a, 0xac, [(TRI, 0)], vib=(18, 7, 7), hr=False)
NIGHT_BASS = Inst(0x2a, 0x8b, [(TRI, 0)], hr=False)
NIGHT_HARP = Inst(0x09, 0x0a, [(PULSE, 0)], pw=0x800, pws=0x10, pwlo=4, pwhi=11,
                  flt=(0x38, 1, 0x20), hr=False)

# We Wish You: brass lead, filtered pluck bass, "oom-pah-pah" chord stabs
# (a major or minor arpeggio); the last verse brighter
WISH_BRASS = Inst(0x29, 0xa9, [(SAW, 0), (PULSE, 0)], pw=0x500, pws=0x38, pwlo=3, pwhi=11,
                  vib=(14, 6, 4))
WISH_BRIGHT = Inst(0x08, 0xb9, [(PULSE, 12), (PULSE, 0)], pw=0x700, pws=0x60, pwlo=2, pwhi=13,
                   vib=(10, 6, 4))
WISH_BASS = Inst(0x07, 0x59, [(PULSE, 0)], pw=0x500, pws=0x18, pwlo=3, pwhi=9,
                 flt=(0x58, 3, 0x18))
STAB_MAJOR = Inst(0x06, 0x06, [(PULSE, 0), (PULSE, 4), (PULSE, 7)], loop=0,
                  pw=0x600, pws=0x30, pwlo=3, pwhi=11)
STAB_MINOR = Inst(0x06, 0x06, [(PULSE, 0), (PULSE, 3), (PULSE, 7)], loop=0,
                  pw=0x600, pws=0x30, pwlo=3, pwhi=11)

# God Rest Ye Merry Gentlemen (title; minor, stately but warm): a warm
# slow-sweeping pulse lead, a softly filtered bass, plucked triangle harp
CAROL_LEAD = Inst(0x1a, 0xa9, [(PULSE, 0)], pw=0x300, pws=0x20, pwlo=2, pwhi=9,
                  vib=(16, 7, 5))
CAROL_BASS = Inst(0x09, 0x79, [(PULSE, 0)], pw=0x400, pws=0x0c, pwlo=3, pwhi=7,
                  flt=(0x48, 1, 0x20))
CAROL_HARP = Inst(0x08, 0x08, [(PULSE, 0), (TRI, 0)], pw=0x800, hr=False)


# --- the songs -----------------------------------------------------------
DECK_A = notes('G5:6 F5:2 E5:4 D5:4  C5:4 D5:4 E5:4 C5:4  '
               'D5:2 E5:2 F5:2 D5:2 E5:6 D5:2  C5:4 B4:4 C5:8')
DECK_B = notes('D5:6 E5:2 F5:4 D5:4  E5:6 F5:2 G5:4 D5:4  '
               'E5:2 F#5:2 G5:4 A5:2 B5:2 C6:4  B5:4 A5:4 G5:8')

TREE_BODY = notes('C5:3 C5:1 C5:4 D5:4  E5:3 E5:1 E5:6 E5:2  D5:2 E5:2 F5:4 B4:4')

JINGLE_1 = notes('E5:4 E5:4 E5:8  E5:4 E5:4 E5:8  E5:4 G5:4 C5:6 D5:2  E5:16')
JINGLE_2 = notes('F5:4 F5:4 F5:6 F5:2  F5:4 E5:4 E5:4 E5:2 E5:2  '
                 'E5:4 D5:4 D5:4 E5:4  D5:8 G5:8')
JINGLE_3 = notes('F5:4 F5:4 F5:6 F5:2  F5:4 E5:4 E5:4 E5:2 E5:2  '
                 'G5:4 G5:4 F5:4 D5:4  C5:16')

SILENT = notes('G5:6 A5:2 G5:4  E5:12  G5:6 A5:2 G5:4  E5:12  '
               'D6:8 D6:4  B5:12  C6:8 C6:4  G5:12  '
               'A5:8 A5:4  C6:6 B5:2 A5:4  G5:6 A5:2 G5:4  E5:12  '
               'A5:8 A5:4  C6:6 B5:2 A5:4  G5:6 A5:2 G5:4  E5:12  '
               'D6:8 D6:4  F6:6 D6:2 B5:4  C6:12  E6:12  '
               'C6:6 G5:2 E5:4  G5:6 F5:2 D5:4  C5:12  -:12')

WISH_VERSE = notes('C5:4 C5:2 D5:2 C5:2 B4:2  A4:4 A4:4 A4:4  '
                   'D5:4 D5:2 E5:2 D5:2 C5:2  B4:4 G4:4 G4:4  '
                   'E5:4 E5:2 F5:2 E5:2 D5:2  C5:4 A4:4 G4:2 G4:2  A4:4 D5:4 B4:4')
CAROL_A = notes('E4:4 B4:4 B4:4 A4:4  G4:4 F#4:4 E4:4 D4:4  E4:4 F#4:4 G4:4 A4:4')
CAROL = (CAROL_A + notes('B4:12 E4:4') + CAROL_A + notes('B4:12 B4:4')
         + notes('C5:4 A4:4 B4:4 C5:4  D5:4 E5:4 B4:4 A4:4  G4:4 E4:4 F#4:4 G4:4  A4:8 G4:4 A4:4  '
                 'B4:8 C5:4 B4:4  B4:4 A4:4 G4:4 F#4:4  E4:8 G4:2 F#4:2 E4:4  A4:8 G4:4 A4:4  '
                 'B4:4 C5:4 D5:4 E5:4  B4:4 A4:4 G4:4 F#4:4  E4:12'))

WISH_REFRAIN = notes('C5:4 C5:4 C5:4  B4:8 B4:4  C5:4 B4:4 A4:4  G4:8 D5:4  '
                     'E5:4 D5:4 C5:4  G5:4 G4:4 G4:4  A4:4 D5:4 B4:4')

SONGS = [
    dict(name='Deck the Halls', scene='village', bar=16, beat=4, speed=7,
         style='march', pickup=0,
         melody=DECK_A + DECK_A + DECK_B + alt(DECK_A),
         chords=['C', 'C', 'G C', 'G C'] * 2 + ['G', 'C G', 'D G', 'D G'] + ['C', 'C', 'G C', 'G C'],
         voices=[DECK_BRASS, DECK_BASS, HARPSICHORD],
         alts=[DECK_BRIGHT, None, None],
         filter=dict(voices=0b010, res=0x8, mode=0x10)),
    dict(name='O Christmas Tree', scene='living_room', bar=12, beat=4, speed=8,
         style='tree', pickup=4,
         melody=notes('G4:4') + TREE_BODY + notes('D5:4 C5:4 G4:4') + TREE_BODY
                + notes('D5:4 C5:4 G5:2 G5:2')
                + notes('E5:4 A5:6 G5:2  G5:4 F5:6 F5:2  F5:2 D5:2 G5:6 F5:2  F5:4 E5:4 G4:4')
                + TREE_BODY + notes('D5:4 C5:8  -:8'),
         chords=['C', 'C', 'G', 'C'] * 2 + ['C', 'G', 'G', 'C'] + ['C', 'C', 'G', 'C'] + ['C'],
         voices=[TREE_LEAD, TREE_BASS, MUSIC_BOX]),
    # sleigh bells on the beat, a plucked filtered bass, chord stabs on the
    # off-beats, a pulse lead that sings on long notes; a two-bar intro, and
    # the second half on a brighter lead
    dict(name='Jingle Bells', scene='rooftops', bar=16, beat=4, speed=6,
         style='sleigh', pickup=0, intro=2,
         melody=notes('-:16  -:8 G4:2 A4:2 B4:2 D5:2')
                + JINGLE_1 + JINGLE_2 + alt(JINGLE_1) + alt(JINGLE_3),
         chords=['C', 'G'] + ['C', 'C', 'C', 'C', 'F', 'C', 'D', 'G',
                              'C', 'C', 'C', 'C', 'F', 'C', 'G', 'C'],
         voices=[BELL_LEAD, PLUCK_BASS, CHORD_STAB],
         alts=[SAW_LEAD, None, None],
         filter=dict(voices=0b010, res=0xa, mode=0x10)),
    dict(name='Silent Night', scene='woodland', bar=12, beat=6, speed=9,
         style='lullaby', pickup=0,
         melody=SILENT,
         chords=['C'] * 4 + ['G', 'G', 'C', 'C', 'F', 'F', 'C', 'C', 'F', 'F', 'C', 'C',
                             'G', 'G', 'C', 'C', 'C', 'G', 'C', 'C'],
         voices=[NIGHT_LEAD, NIGHT_BASS, NIGHT_HARP],
         filter=dict(voices=0b100, res=0x3, mode=0x10)),
    dict(name='We Wish You a Merry Christmas', scene='square', bar=12, beat=4, speed=6,
         style='waltz', pickup=4,
         melody=notes('G4:4') + WISH_VERSE + notes('C5:8 G4:4') + WISH_REFRAIN
                + notes('C5:8 G4:4') + alt(WISH_VERSE) + alt(notes('C5:8')),
         chords=['C', 'F', 'D', 'G', 'E', 'Am', 'F G', 'C'] + ['C', 'G', 'Am', 'G', 'C', 'C', 'F G', 'C']
                + ['C', 'F', 'D', 'G', 'E', 'Am', 'F G', 'C'],
         voices=[WISH_BRASS, WISH_BASS, STAB_MAJOR],
         alts=[WISH_BRIGHT, None, STAB_MINOR],
         filter=dict(voices=0b010, res=0x8, mode=0x10)),
    # the title: the traditional tune (one verse, E minor), harmonised here
    dict(name='God Rest Ye Merry Gentlemen', scene='title', bar=16, beat=4, speed=6,
         style='march', pickup=4,
         melody=notes('E4:4') + CAROL,
         chords=['Em B', 'Em G', 'Em Am', 'G', 'Em B', 'Em G', 'Em Am', 'B',
                 'Am G', 'G D', 'Em D', 'D', 'G', 'Am B', 'Em', 'D', 'G C', 'G B', 'Em'],
         voices=[CAROL_LEAD, CAROL_BASS, CAROL_HARP],
         filter=dict(voices=0b010, res=0x6, mode=0x10)),
]


# --- accompaniment -------------------------------------------------------
def accompaniment(style, bar_len, beat, pos, chord_names):
    """(bass, third voice) for one step: pos = units since the downbeat.
    A note is a MIDI number (0 = nothing new); ('drum', name) is a drum."""
    halves = chord_names.split()
    seg_len = bar_len // len(halves)
    seg = min(pos // seg_len, len(halves) - 1)
    chord = CHORDS[halves[seg]]
    root = midi(chord[0])
    tones = [midi(t) for t in chord[1:]]
    at = pos - seg * seg_len          # units since this chord started
    bass = arp = 0
    if style in ('march', 'tree'):
        # root on 1, fifth on 3 (in a two-chord bar each half starts on its root)
        if at == 0:
            bass = root
        elif len(halves) == 1 and pos == 8:
            bass = root + 7
        if pos % 2 == 0:
            cycle = [0, 1, 2, 1] if style == 'march' else [0, 1, 2]
            arp = tones[cycle[(pos // 2) % len(cycle)]]
    elif style == 'polka':
        # bass on every beat, root and fifth; chord stabs on the off-beats
        if pos % 4 == 0:
            bass = root if (pos // 4) % 2 == 0 else root + 7
        if pos % 4 == 2:
            arp = tones[1 + (pos // 4) % 2]
    elif style == 'sleigh':
        # bass bouncing root, fifth, octave, fifth on the beats; sleigh bells
        # on the beats (a longer shake on 2 and 4), a chord stab on each off-beat
        if at % 4 == 0:
            bass = root + [0, 7, 12, 7][(at // 4) % 4]
        if pos % 8 == 0:
            arp = ('drum', 'jingle')
        elif pos % 4 == 0:
            arp = ('drum', 'shake')
        elif pos % 2 == 0:
            arp = 60 + root % 12
    elif style == 'lullaby':
        # 6/8: root on the first dotted beat, fifth on the second; rocking eighths
        if pos == 0:
            bass = root
        elif pos == 6:
            bass = root + 7
        if pos % 2 == 0:
            arp = tones[[0, 1, 2, 1, 2, 1][pos // 2]]
    elif style == 'waltz':
        # oom-pah-pah: bass on 1, a chord stab on 2 and 3 (on the voice's
        # alternative instrument, the minor arpeggio, for a minor chord)
        if at == 0:
            bass = root
        if pos in (4, 8):
            arp = 60 + root % 12 + (0x80 if halves[seg].endswith('m') else 0)
    else:
        raise ValueError(style)
    return bass, arp


class Bank:
    """Every instrument of every song, numbered for the player: 0 is
    silence, then the drums (1-15, named by number in the stream), then the
    pitched instruments (named by the song's per-voice tables)."""

    def __init__(self):
        self.insts = [Inst(0, 0, [(0, 0)], pw=0)]
        self.drum_id = {}
        for name, inst in DRUMS.items():
            self.drum_id[name] = len(self.insts)
            self.insts.append(inst)
        assert len(self.drum_id) <= 15
        self.first_pitched = len(self.insts)

    def id(self, inst):
        if inst is None:
            return 0
        for i, have in enumerate(self.insts):
            if i >= self.first_pitched and have is inst:
                return i
        self.insts.append(inst)
        assert len(self.insts) <= 128
        return len(self.insts) - 1

    def wave_table(self):
        """(wave byte, note byte) entries and each instrument's start. Entry 0
        is silence; a wave byte of $ff jumps to the entry in the note byte."""
        table, start = [(0, 0), (0xff, 0)], []
        seen = {}
        for inst in self.insts:
            if id(inst) in seen:
                start.append(seen[id(inst)])
                continue
            s = len(table)
            for wf, note in inst.wave:
                if isinstance(note, tuple):
                    assert note[0] == 'abs' and 0 <= note[1] < 128
                    table.append((wf, 0x80 | note[1]))
                else:
                    assert 0 <= note < 64
                    table.append((wf, note))
            table.append((0xff, s + inst.loop))
            seen[id(inst)] = s
            start.append(s)
        assert len(table) <= 255
        return table, start


def build(song, bank):
    """The step stream: one (voice 1, voice 2, voice 3) byte triple per step."""
    melody = []
    for entry in song['melody']:
        name, length = entry[:2]
        n = midi(name)
        if n != 255 and len(entry) > 2 and entry[2]:
            n |= 0x80
        melody += [n] + [0] * (length - 1)
    n = len(melody)
    bar, pickup = song['bar'], song['pickup']
    assert n % bar == 0, f"{song['name']}: {n} steps is not whole bars of {bar}"
    bars = n // bar
    assert len(song['chords']) == bars, f"{song['name']}: {len(song['chords'])} chords for {bars} bars"
    for c in song['chords']:
        for h in c.split():
            assert h in CHORDS, h
        assert bar % len(c.split()) == 0
    alts = song.get('alts', [None] * 3)

    def code(value, voice):
        if isinstance(value, tuple):
            assert value[0] == 'drum'
            return bank.drum_id[value[1]]
        if value in (0, 255):
            return value
        note = value & 0x7f
        assert 16 <= note <= 125, f"{song['name']}: note {note} out of range"
        if value & 0x80:
            assert alts[voice], f"{song['name']}: voice {voice + 1} has no alternative instrument"
        return value

    steps = []
    for u in range(n):
        pos = (u - pickup) % n
        b, a = accompaniment(song['style'], bar, song['beat'], pos % bar, song['chords'][pos // bar])
        steps.append((code(melody[u], 0), code(b, 1), code(a, 2)))
    return steps


def encode(steps, loop):
    """Pack the steps into rows for the player: a flag byte (bits 0-2: which
    voices have a byte following; bits 3-7: empty steps after the row, up to
    30), then those bytes; 255 ends the song. A row starts at the loop point.
    Returns (bytes, offset of the loop point)."""
    out, loop_off, i, n = [], None, 0, len(steps)
    while i < n:
        j = i + 1
        while j < n and j != loop and steps[j] == (0, 0, 0) and j - i - 1 < 30:
            j += 1
        if i == loop:
            loop_off = len(out)
        st = steps[i]
        out.append(sum(1 << v for v in range(3) if st[v]) | (j - i - 1) << 3)
        out += [b for b in st if b]
        i = j
    out.append(255)
    assert loop_off is not None
    # decode it again: the player must see exactly these steps
    back, p = [], 0
    while out[p] != 255:
        f = out[p]
        p += 1
        row = []
        for v in range(3):
            if f >> v & 1:
                row.append(out[p])
                p += 1
            else:
                row.append(0)
        back.append(tuple(row))
        back += [(0, 0, 0)] * (f >> 3)
    assert back == steps
    return out, loop_off


def frequencies():
    return [min(65535, round(440 * 2 ** ((n - 69) / 12) * 16777216 / PAL_CLOCK)) for n in range(128)]


def tables():
    """Everything the player reads, as Python lists (also used by the
    reference player in tools/build_songs.py)."""
    bank = Bank()
    songs = []
    for s in SONGS:
        alts = s.get('alts', [None] * 3)
        ia = [bank.id(v) for v in s['voices']]
        ib = [bank.id(v) for v in alts]
        steps = build(s, bank)
        intro = s.get('intro', 0)
        loop = intro * s['bar']
        assert loop < len(steps)
        assert s['speed'] > HR_FRAMES
        f = s.get('filter')
        frs = (f['res'] << 4 | f['voices']) if f else 0
        mode = (f['mode'] if f else 0) | 0x0f
        songs.append(dict(steps=steps, loop=loop, ia=ia, ib=ib, frs=frs, mode=mode,
                          fon=1 if f else 0))
        if f:
            assert any(bank.insts[i].flt for i in ia + ib if i), f"{s['name']}: filter, no envelope"
    wt, wstart = bank.wave_table()
    freq = frequencies()
    for i, inst in enumerate(bank.insts):
        offs = [n for _, n in inst.wave if not isinstance(n, tuple)]
        if i >= bank.first_pitched and offs:
            for s in songs:
                for st in s['steps']:
                    for v, b in enumerate(st):
                        if b >= 16 and b not in (254, 255) and \
                                (s['ib'][v] if b & 0x80 else s['ia'][v]) == i:
                            assert (b & 0x7f) + max(offs) < 128
    return dict(songs=songs, insts=bank.insts, wt=wt, wstart=wstart, freq=freq)


def assembly():
    """Tables for music/player.asm."""
    t = tables()
    songs, insts = t['songs'], t['insts']
    lines = [f'SONG_COUNT = {len(SONGS)}']

    def table(name, values):
        lines.append(f'{name}:')
        values = list(values)
        for off in range(0, len(values), 32):
            lines.append('.byte ' + ','.join(str(v) for v in values[off:off + 32]))
    table('song_lo', [f'<song{i}' for i in range(len(SONGS))])
    table('song_hi', [f'>song{i}' for i in range(len(SONGS))])
    loop_off = [encode(s['steps'], s['loop'])[1] for s in songs]
    table('song_lplo', [f'<song{i}+{o}' for i, o in enumerate(loop_off)])
    table('song_lphi', [f'>song{i}+{o}' for i, o in enumerate(loop_off)])
    table('song_speed', [s['speed'] for s in SONGS])
    table('song_beat', [s['beat'] for s in SONGS])
    table('song_bar', [s['bar'] for s in SONGS])
    table('song_bar0', [s['pickup'] for s in SONGS])
    table('song_beat0', [s['pickup'] % s['beat'] for s in SONGS])
    table('song_frs', [s['frs'] for s in songs])
    table('song_fmode', [s['mode'] for s in songs])
    table('song_fon', [s['fon'] for s in songs])
    table('song_ia', [i for s in songs for i in s['ia']])
    table('song_ib', [i for s in songs for i in s['ib']])
    table('i_ad', [i.ad for i in insts])
    table('i_sr', [i.sr for i in insts])
    table('i_wt', t['wstart'])
    table('i_pwl', [i.pw & 255 for i in insts])
    table('i_pwh', [i.pw >> 8 for i in insts])
    table('i_pws', [i.pws for i in insts])
    table('i_pwlo', [i.pwlo for i in insts])
    table('i_pwhi', [i.pwhi for i in insts])
    table('i_vdel', [i.vib[0] if i.vib else 0 for i in insts])
    table('i_vsh', [i.vib[1] if i.vib else 0 for i in insts])
    table('i_vsp', [i.vib[2] if i.vib else 0 for i in insts])
    # filter settings: the 8580's, then the 6581's (player: m_fofs)
    lines.append(f'INST_COUNT = {len(insts)}')
    both = [i.flt for i in insts] + [filter_6581(i.flt) for i in insts]
    table('i_flt', [f[0] if f else 0 for f in both])
    table('i_fdec', [f[1] if f else 0 for f in both])
    table('i_fmin', [f[2] if f else 0 for f in both])
    table('i_hr', [1 if i.hr else 0 for i in insts])
    table('wt_wave', [w for w, _ in t['wt']])
    table('wt_note', [n for _, n in t['wt']])
    for i, s in enumerate(songs):
        lines.append(f'song{i}:  ; {SONGS[i]["name"]}')
        flat = encode(s['steps'], s['loop'])[0]
        for off in range(0, len(flat), 24):
            lines.append('.byte ' + ','.join(str(v) for v in flat[off:off + 24]))
    f = t['freq']
    table('freq_lo', [v & 255 for v in f])
    table('freq_hi', [v >> 8 for v in f])
    return '\n'.join(lines) + '\n', [s['steps'] for s in songs]
