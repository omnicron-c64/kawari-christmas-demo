"""Fresh three-voice arrangement of the traditional tune O Tannenbaum.

Pitch/duration transcription, not a downloaded SID recording. The tune is in
3/4. One unit = a sixteenth note, 8 PAL frames, so a quarter note is 32 frames
(93.75 quarter notes/minute at nominal 50 Hz) and a bar is 12 units.
0 means hold; 255 means rest. Chord tones are newly arranged here.

The song starts with the quarter-note pickup (G4) on beat 3; the bass and the
arpeggio count bars from the downbeat after it. The loop ends with a bar
whose last beat is that pickup, so every bar of the loop, including the one
across the wrap, is a full 3/4 bar.
"""
import json

PAL_CLOCK = 985248
FRAMES_PER_UNIT = 8
BAR = 12          # units per 3/4 bar
PICKUP = 4        # the quarter-note pickup before the first bar


def midi(name):
    if name == '-':
        return 255
    offsets = {'C':0,'D':2,'E':4,'F':5,'G':7,'A':9,'B':11}
    return 12*(int(name[-1])+1)+offsets[name[0]]+(1 if '#' in name else 0)


def generate(root):
    # First strain, bars 1-3 (each 12 units): "O Tannenbaum, o Tannenbaum,
    # wie treu sind deine ..." with the dotted-eighth/sixteenth figures.
    a_body = [('C5',3),('C5',1),('C5',4),('D5',4),
              ('E5',3),('E5',1),('E5',6),('E5',2),
              ('D5',2),('E5',2),('F5',4),('B4',4)]
    # Bar 4 of the strain ends with the pickup of what follows.
    to_a = [('D5',4),('C5',4),('G4',4)]           # pickup G4 into the strain again
    to_b = [('D5',4),('C5',4),('G5',2),('G5',2)]  # two eighths into the middle strain
    # Middle strain, four bars; its last bar ends with the pickup into the strain.
    b = [('E5',4),('A5',6),('G5',2),
         ('G5',4),('F5',6),('F5',2),
         ('F5',2),('D5',2),('G5',6),('F5',2),
         ('F5',4),('E5',4),('G4',4)]
    # Ending: D, C held to the end of the bar, then a bar of rest whose third
    # beat is the pickup at the start of the loop.
    ending = [('D5',4),('C5',8),('-',BAR-PICKUP)]
    sections = [('pickup',[('G4',PICKUP)]),
                ('A1',a_body+to_a),('A2',a_body+to_b),('B',b),('A3',a_body+ending)]
    melody = []
    phrase_starts = []
    for _, notes in sections:
        phrase_starts.append(len(melody))
        for name, duration in notes:
            melody += [midi(name)] + [0]*(duration-1)
    length = len(melody)
    # the pickup at the start is the last beat of the final bar (across the wrap)
    assert length % BAR == 0, 'the loop must be whole 3/4 bars'
    bars = length // BAR

    # One chord per bar, counted from the downbeat after the pickup.
    harmony = (['C','C','G','C'] +              # A1
               ['C','C','G','C'] +              # A2
               ['C','G','G','C'] +              # B
               ['C','C','G','C'] +              # A3
               ['C'])                           # rest bar (ends with the pickup)
    assert len(harmony) == bars
    chords = {'C':('C3','E4','G4','C5'),'G':('G2','D4','G4','B4')}
    bass = []
    arp = []
    for u in range(length):
        pos = (u - PICKUP) % (bars*BAR)          # units since the first downbeat
        chord = chords[harmony[pos // BAR]]
        beat_unit = pos % BAR
        # bass: root on beat 1, fifth below the middle G on beat 3
        bass.append(midi(chord[0]) if beat_unit == 0 else
                    midi(chord[2])-12 if beat_unit == 8 else 0)
        # arpeggio: a new chord tone every eighth note, three per half bar
        if beat_unit % 2 == 0:
            arp.append(midi(chord[1 + (beat_unit//2) % 3]))
        else:
            arp.append(0)
    assert len(melody) == len(bass) == len(arp) < 256
    frequencies=[round(440*2**((n-69)/12)*16777216/PAL_CLOCK) for n in range(128)]

    def table(name,values):
        lines=[name+':']
        for off in range(0,len(values),16):
            lines.append('.byte '+','.join(f'${v&255:02x}' for v in values[off:off+16]))
        return '\n'.join(lines)

    source=f'SONG_LENGTH = {len(melody)}\nMUSIC_SPEED = {FRAMES_PER_UNIT}\n'
    source += '\n'.join([table('melody',melody),table('bass',bass),table('arpeggio',arp),
                         table('freq_lo',frequencies),table('freq_hi',[v>>8 for v in frequencies])])+'\n'
    (root/'music'/'generated.asm').write_text(source)
    score={'title':'O Christmas Tree / O Tannenbaum','frames_per_unit':FRAMES_PER_UNIT,
           'unit':'sixteenth note','time_signature':'3/4','bars':bars,
           'nominal_bpm':50*60/(4*FRAMES_PER_UNIT),'units':len(melody),
           'nominal_seconds':len(melody)*FRAMES_PER_UNIT/50,
           'phrase_starts':phrase_starts,'melody':melody,'bass':bass,'arpeggio':arp}
    (root/'music'/'score.json').write_text(json.dumps(score,indent=2)+'\n')
    return score
