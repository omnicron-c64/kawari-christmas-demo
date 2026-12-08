# Christmas Comes to Commodore

An animated Christmas film for the Commodore 64 with a
[VIC-II Kawari](https://github.com/randyrossi/vicii-kawari), made for the
[Kawari Chameleon64 core](https://github.com/omnicron-c64/kawari-chameleon64)
on the Turbo Chameleon 64. About five and a half minutes, PAL, in the
Kawari's 320×200 16-colour mode, on a 128 KB Magic Desk cartridge.

| Scene | Song |
|---|---|
| Title: a toy-shop window, a train, lights | God Rest Ye Merry Gentlemen |
| A village at dusk: chimney smoke, windows lighting up | Deck the Halls |
| The living room: the fire, a toy train round the tree | O Christmas Tree |
| The rooftops: Santa's sleigh drops presents down the chimneys | Jingle Bells |
| A moonlit woodland pond: a deer, sparkling ice | Silent Night |
| The village square: carolers | We Wish You a Merry Christmas |

The tunes are traditional; the arrangements are new, for three SID voices,
and the player picks filter settings for whichever SID it finds (6581 or
8580).

## Downloads

See the [releases](https://github.com/omnicron-c64/kawari-christmas-demo/releases):

* `christmas-film.crt`: the film. Needs a VIC-II Kawari: a real Kawari
  chip (RGB/DVI or composite out) or the Kawari Chameleon64 core v0.28 or
  later. Mount or flash as a Magic Desk cartridge and reset. SPACE skips
  to the next scene.
* `christmas-jukebox.d64` / `.prg`: the six songs on any C64, no Kawari
  needed. `LOAD"*",8` and `RUN`, keys 1-6. It shows which SID it found.
* `christmas-songs.sid`: the songs as a PSID file (6 subtunes).
* `kawari-info.prg`: prints what your Kawari reports (firmware, variant,
  capabilities, composite luma/phase/amplitude) and whether the film can
  set composite colours on it. `LOAD"KAWARI-INFO",8,1` and `RUN`.
* `christmas-film-vice.mp4`: the film recorded in a Kawari-enabled VICE
  (8580 SID).

## Building

Python 3.10 or later:

```
python -m pip install -r requirements.txt
python tools/build_songs.py      # songs: .sid, jukebox; player checked
python tools/build_film.py       # build/christmas-film.crt; every frame checked
```

There is no external assembler: `tools/assemble.py` is a small front end
for the py65 assembler. The builds check themselves in a 6502 model: the
music player register by register against a reference player, on both SID
models; the film frame by frame against the script, including a model of
the raster beam, so the build fails if an object could be caught half
drawn.

## Layout

| Where | What |
|---|---|
| `src/film.asm` | the film engine: scenes, actors, scripts, blitter, fades |
| `src/film-boot.asm` | Magic Desk start-up: copies the engine into RAM |
| `src/jukebox.asm` | the jukebox |
| `music/songs.py` | the arrangements and instruments |
| `music/player.asm` | the SID player |
| `tools/build_film.py` | the scenes' scripts, the CRT, and the frame-by-frame check |
| `tools/build_songs.py` | the songs, the jukebox, and the player check |
| `assets/scenes/` | the converted scenes (screen, palette, sprites) |
| `docs/FILM.md` | how the film engine and music work |
| `docs/TECHNICAL.md` | notes from the first prototype |

The earlier living-room prototype (`src/main.asm`, `tools/build.py`,
`music/score.py`) and the slideshow (`src/slideshow.asm`) are kept for
reference.

## Licence

GPL-3.0; see `LICENSE`. The carols themselves are public domain.
