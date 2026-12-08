# Christmas Comes to Commodore — the film

`build/christmas-film.crt` (Magic Desk, 128 KB) plays the whole film on a
Kawari (Turbo Chameleon core v0.28 or later), about 5 minutes 20 seconds,
then starts again. SPACE fades out and skips to the next scene.

| Scene | Song | What moves |
|---|---|---|
| title | God Rest Ye Merry Gentlemen | the toy houses' windows light (with a flicker), a glint crosses "Christmas", the train passes twice, snow |
| village | Deck the Halls | smoke from three chimneys, dark windows light up house by house, lamplight flickers, snow |
| living room | O Christmas Tree (twice) | the fire, the toy train round the tree (behind the tree on the far side), baubles twinkle, candle/garland gold and firelight on the walls flicker, snow beyond the window |
| rooftops | Jingle Bells (twice) | Santa's sleigh and reindeer fly over twice and drop presents down chimneys, chimney smoke, twinkling stars, window light, snow |
| woodland | Silent Night | a deer comes to the pond and later leaves, the ice glimmers (colour cycling) and sparkles, a branch sways and drops snow, gentle snow |
| square | We Wish You a Merry Christmas (twice) | the carolers walk in and sing (bobbing on the beat), the star and baubles twinkle, the red baubles glow, lamplight flickers, snow |

Each scene fades in from black with its song and fades out on the song's
last note; the next scene loads (about a second) in silence.

## Building

```
python tools/build_songs.py            # songs: .sid, jukebox, player checked
python tools/build_film.py             # CRT + every frame checked in the 6502 model
python tools/build_film.py --quick     # same, pictures spot-checked every 25 frames
```

The converted scenes are in `assets/scenes/`. `tools/convert_art.py` made
them from the original full-size paintings, which are not in this
repository.

`build_film.py` also writes `build/film-<scene>-frames.png`, four frames of
each scene as the model drew them.

## Engine (src/film.asm)

* Boot (bank 0) copies the engine to $0800; the engine image runs on into
  bank 1 and later, so the copy loop runs from $0340.
* Per scene the ROM holds the palette, the packed screen (to video RAM
  $0000) and the packed overlay images (to $8000). Save buffers for the
  actors are at $C400 + slot × $600 (64 × 48 pixels each).
* 10 actor slots. Each actor: one or two images (alternating every *aper*
  frames) or a run of frames (played in turn, or held on the last until
  the actor wraps), a position, a velocity applied every *per* frames,
  optional flips (sway / bob), an end position, a wrap in Y, an optional
  path (run-length moves, then stop or hold) and a clip rectangle. Later
  slots are in front.
* 6 script threads per scene: PATCH (copy an image into the background),
  ACTOR, STOP, FADEOUT, JUMP, WAIT, PALETTE (cycle one palette entry
  through a list of colours), PALSTOP.
* A raster IRQ at line 251, just below the picture, starts each frame.
  The music player (music/player.asm) runs once the screen work is done.
* Each frame is pipelined so the screen is only written while the beam is
  in the lower border and top lines: first the palette, then the actors
  the last frame marked dirty are restored (last slot first), queued
  patches drawn, and dirty actors saved under and drawn (first slot first).
  Then, while the picture is displayed, the next frame is prepared without
  touching the screen: scripts, moves, clipping, and what changed. An actor
  is dirty if it appears, goes, moves or changes image, lies under a
  patch, or overlaps a dirty actor; still actors cost nothing.
* Small actors that reach the top of the picture (snow) should take low
  slots, so they are redrawn first.
* Composite out. A Kawari's composite video doesn't use the RGB palette
  ($40-$7F); it uses the luma ($A0-$AF), phase ($B0-$BF) and amplitude
  ($C0-$CF) registers. Where those registers take a write, the engine
  writes them too, alongside every RGB write
  (load, fades, colour cycling). `build_film.py` gives each colour an id;
  the per-scene palette is followed by 16 ids, and PALETTE track steps
  are R, G, B, id. For each id it emits Y (0-63), phase (the YUV hue
  angle, 0-255) and amplitude (about 50 × the UV length, at most 15).
  This mapping was fitted to the stock 6569R3/6567R8 tables against
  Kawari's default RGB palette. At start-up the engine reads the board's
  black level ($80) and builds a luma table from it up to 63, following
  Y^0.45. Fades scale Y and amplitude; phase is unchanged. The film tests
  whether the registers work (it changes luma 15, reads it back and puts
  it back) rather than trusting CAP_LO bit 4 (configurable luma/chroma).
  Kawari firmware never sets that bit: its board configs define
  `CONFIGURABLE_LUMAS`, but the bit tests `CONFIGURABLE_LUMA`. v1.1 checked
  the bit and so never set composite colours on a real board. Where the
  registers exist but there is no composite out, the writes do nothing.
  The read-back must set the address again first: a Kawari fetches a
  port's read value when the address is set (or after an auto increment),
  so reading straight after a write returns the old value. v1.2 didn't do
  this, so its test failed on real boards (VICE passes either way). The
  model in `tools/verify.py` now reads the register overlay the same way.
  Kawari 1.20 also does not auto increment after a write to $A0-$CF
  (kawari-info on a MAINLH board: all 48 values of one auto-increment run
  landed on $A0). v1.3 relied on the auto increment, so on real boards
  every composite value went to colour 0's luma and the picture kept the
  stock colours. Since v1.4 each composite register is written at its own
  address, and the model doesn't auto increment there either.

## Checks

* `build_film.py` times the blitter as VICE-Kawari does (4 output bytes a
  cycle, the CPU waiting) and checks every frame that no screen row is
  being updated while the beam draws it (an object caught half erased
  would flicker), and that a frame's work ends before the next IRQ. The
  build fails otherwise. The slowest frame ends by raster line 220.
* A headless VICE-Kawari build (with `tools/vice-headless-palette.patch`,
  plus a local change to save every frame as a PNG) matched the model frame for frame; its
  saved frames show palette steps one frame early, as it converts colours
  when it saves.

## Music (music/songs.py, music/player.asm)

* Six songs, all traditional and public domain, in new three-voice
  arrangements. Each note plays an instrument: a per-frame wave program
  (attack transients, one-voice chord arpeggios, drums), pulse-width
  sweeps, delayed vibrato, a falling filter cutoff, hard restart. Bright
  songs are voiced punchy, soft ones mellow.
* The player finds out whether the SID is a 6581 or an 8580 and uses
  filter settings made for that chip (the 6581 values come from a
  brightness curve measured in VICE).
* `tools/build_songs.py` checks the 6502 player against a reference player
  in Python: every SID register, every frame, both chips, two loops.
* Moves by odd pixels (everything here moves by 1 pixel).
* The colour-cycling strength (window light, pond, firelight) is a matter
  of taste; each is one line in `tools/build_film.py`.
