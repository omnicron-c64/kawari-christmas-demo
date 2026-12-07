# Prototype architecture

## Display and animation

The visible bitmap is at VRAM $0000, 160 bytes per line, high nibble first.
Mode $D037=$50 selects 320x200x16 with badlines suppressed. The bitmap is
32,000 bytes; the next 768 bytes are padding. The animation atlas starts at
$8000. Generated addresses are in `assets/generated.asm` and `build/manifest.json`.

Four 56x36 fireplace frames use 4,032 bytes; eight 72x72 window frames use
20,736 bytes; the 44x18 train uses 396 bytes. A 3,520-byte saved strip contains
22 complete screen scanlines for train-background restoration. The atlas ends
at $F00C, leaving 4,084 bytes of VRAM unused.

The initial 64 KB VRAM image is packet-compressed. A 6510 decoder writes it
through the auto-increment port before starting music. This avoids DRAM DMA's
CIA-selected 16 KB bank restriction. A real VRAM-to-VRAM DMA copy then saves
the track background. Port A is the DMA destination; port B is the source,
matching the hardware implementation (some older documentation examples reverse
the names).

The fireplace and train update every fourth PAL frame, nominally 12.5 fps.
Snow updates every eighth frame, nominally 6.25 fps. An update restores the
train's background strip and draws the train with color zero transparent.
All blits wait for $D03D to clear before reusing the command registers.

Work begins after raster line 250. A worst-case update blits 56x36 + 72x72 +
178x22 + 44x18 = 11,908 pixels. This is deliberately modest for the SDRAM-backed
Chameleon core. It needs confirmation on that core under real playback.

## Main RAM

| Range | Use |
| --- | --- |
| $0200-$024E | Magic Desk RAM loader; not used by normal playback |
| $0801-$080C | BASIC `10 SYS2064` stub |
| $0810 onward | Engine, descriptors, palettes, SID code and score tables |
| $2000 onward | Compressed VRAM stream |
| $F5-$FF | Engine zero-page state |
| $FFFA-$FFFF | NMI/reset/IRQ vectors, with KERNAL banked out |

The prototype loads below $A000. The startup maps RAM with I/O visible using
$01=$35. CIA IRQ masks are disabled, and a raster IRQ runs the SID driver.
The IRQ saves A/X/Y and touches no Kawari command registers; mainline blits and
palette writes can therefore be interrupted safely. DMA IRQ is not enabled.

Magic Desk bank zero contains the CBM80 header and bootstrap. ROM banks 1 onward
contain the same program bytes as the PRG. The bootstrap first sets the 6510
port output latch, then its DDR: reversing this order at cold reset can bank
out the cartridge before its next instruction. A loader at $0200 switches 8 KB
banks and copies full pages into RAM, then disables the cartridge via $DE00=$80.
The CRT includes eight banks (a conventional power-of-two 64 KB ROM).

## Music

The raster interrupt calls `music_tick` once per frame. The score is in 3/4
and one step is a sixteenth note of 8 frames (a quarter note is 32 frames,
nominal 93.75 BPM at 50 Hz), so the dotted-eighth/sixteenth figures of the tune
are exact. Every bar is 12 steps: the bass plays on beats 1 and 3 and the
arpeggio moves every eighth note. The quarter-note pickup at the start is the
last beat of the loop's final (rest) bar, so the bars stay aligned across the
wrap. The loop is 204 steps (17 bars), nominally 32.64 seconds. Actual PAL raster rate is
slightly higher than 50 Hz. A score cursor drives all three voices and advances
the tree-light cue on melody attacks. Future scene changes should use this
musical position rather than independent wall-clock delays.

Voice 1: pulse melody; voice 2: triangle bass; voice 3: quiet pulse arpeggio.
The filter is disabled for predictable playback across 6581/8580 variants.
Gate is lowered for one video frame before each attack. The SID file exports
the exact assembled init/play routines used by the demo.

## Emulator setup

Debian test directory: `/root/kawari-christmas-test` on the user-provided host.
Kawari VICE revision: `f89e63e6540980057910ccf7a61007b1e98b527d`.
The build uses the headless frontend, PNG support and the reSID WAV recorder.

The fork's headless frontend never calls `video_canvas_render`, where dynamic
palettes normally refresh. An unmodified headless screenshot can therefore
retain an unrelated old palette even though the program writes the right RGB
values. `tools/vice-headless-palette.patch` refreshes a dirty palette at the start
of `raster_screenshot`. This changes capture handling only; no demo palette or
Kawari hardware behavior is changed to accommodate it.

For raw RGB-style captures, the test uses filter 0, saturation/contrast/brightness/
tint 1000 and gamma 2800 (neutral for the PAL renderer). Standard CRT-like VICE
defaults otherwise brighten and saturate the intended RGB values.

Kawari VICE's raw PNG is 704x272 including borders. In this PAL setup, the
320x200 mode occupies 640x200 output samples at (33,35). The presentation PNG
selects one sample per native pixel and enlarges with nearest-neighbor scaling.
The actual captured colors are retained. The validation compares all static
source pixels, excluding the three animated rectangles and palette-cycled bulbs.

Build prerequisites used on Debian include GCC/G++, make, flex, bison, dos2unix,
xa65, pkg-config, libpng-dev, zlib1g-dev, texinfo and file. Configuration:

```sh
./configure --enable-headlessui --disable-pdf-docs --without-alsa --without-pulse
make -C src -j8 ACLOCAL=true AUTOCONF=true AUTOMAKE=true AUTOHEADER=true
```

The `true` overrides keep the checkout's generated autotools files, avoiding
an unnecessary dependency on its original Automake version. After applying the
palette patch to a built tree, rebuild `src/raster` and then relink `src/x64sc`.
Building only the top-level x64sc target does not rebuild subdirectory libraries.

Run `test_vice.py` with `--vice`, `--data` and `--build` absolute/relative paths.
It installs conditional breakpoints, captures two animation states, and waits
for the song cursor to wrap before quitting. VICE reuses checkpoint IDs after
deletion; the script accounts for this. The disk test allows enough cycles for
a full stock-1541 load plus the complete song. No fastloader is required.

Audio recording is a separate `--media prg --record-audio` pass at normal speed.
This fork does not flush WAV samples in warp mode. Its dummy sound device also
leaves the channel count at zero, so the recording pass sends raw playback PCM
to `/dev/null` via the file sound driver and records a mono WAV with reSID.
The delivered preview removes leading silence, retaining the actual samples.

## Acceptance still needed on hardware

Confirm correct cold cartridge start; visual alignment and palette; smooth fire,
snow and train; stable SID tempo; repeated loops; and no timing disturbance
under normal operation. USB debug polling should stay off during playback, as
noted in the core's documentation. Do not interpret an emulator pass as a
physical-board compatibility claim.
