; Christmas Comes to Commodore -- PAL Kawari 1.19 living-room prototype.
; All Kawari DMA/blitter register use follows the hardware register interface.
; IRQ only touches SID and RAM, so it can safely interrupt a blit/upload.
; Main engine is independent of KERNAL after entry. Reset exits the demo.

stream = $f7
remaining = $f9
run_value = $fa
pages = $fb
frame = $fc
last_frame = $fd
song_pos = $fe
ticks = $ff

.org $0801
.word $080b
.word 10
.byte $9e
.text "2064"
.byte 0
.word 0
.org $0810
entry:
    sei
    cld
    ldx #$ff
    txs
    lda #$35
    sta $01
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d
    lda #0
    sta $d01a
    sta $d015
    sta $d020
    sta $d021
    sta $d011
    lda #$08
    sta $d016
    ; Disable CIA2 timers to avoid pending RESTORE/NMI surprises.
    lda #0
    sta $dd0e
    sta $dd0f
    lda #<nmi
    sta $fffa
    lda #>nmi
    sta $fffb
    lda #<irq
    sta $fffe
    lda #>irq
    sta $ffff
    ; Unlock twice: harmless on Kawari, accommodates early Chameleon builds.
    ldy #2
unlock:
    ldx #0
unlock_byte:
    lda magic,x
    sta $d03f
    inx
    cpx #4
    bne unlock_byte
    dey
    bne unlock
    lda #$20
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    lda #$83
    sta $d039
    lda $d03b
    cmp #1
    bne unsupported_jump
    lda #$84
    sta $d039
    lda $d03b
    cmp #19
    bcc unsupported_jump
    ; HIRES_MODES capability = bit 7 (value $80).
    lda #$87
    sta $d039
    lda $d03b
    and #$80
    beq unsupported_jump
    jmp hardware_ok
unsupported_jump:
    jmp unsupported
hardware_ok:
    lda #0
    sta $d038
    ; Select packed 320x200x16, leaving HIRES ENABLE clear during upload.
    lda #$40
    sta $d037
    ; Upload 64 KB with a compact PackBits-style stream, no DRAM DMA bank trap.
    lda #<asset_stream
    sta stream
    lda #>asset_stream
    sta stream+1
    lda #0
    sta pages
    sta remaining
    sta $d035
    sta $d039
    sta $d03a
    lda #1
    sta $d03f
decode_packet:
    jsr read_stream
    tax
    and #$7f
    clc
    adc #1
    sta remaining
    txa
    bmi decode_run
decode_literal:
    jsr read_stream
    jsr emit
    dec remaining
    bne decode_literal
    jmp decode_check
decode_run:
    jsr read_stream
    sta run_value
decode_run_loop:
    lda run_value
    jsr emit
    dec remaining
    bne decode_run_loop
decode_check:
    lda upload_done
    beq decode_packet
    ; Save the rail strip in the upper VRAM using real VRAM-to-VRAM DMA.
    ; Port A = destination, port B = source (some old doc examples swap these).
    lda #$0f
    sta $d03f
    lda #<TRACK_SAVED
    sta $d039
    lda #>TRACK_SAVED
    sta $d03a
    lda #<TRACK_SCREEN
    sta $d03c
    lda #>TRACK_SCREEN
    sta $d03d
    ; Store full scanlines, not a packed crop; restore blits use stride 160.
    lda #<TRACK_BYTES
    sta $d035
    lda #>TRACK_BYTES
    sta $d036
    lda #1
    sta $d03b
    jsr wait_dma
    jsr install_palette
    jsr music_init
    lda #$50
    sta $d037
    lda #$1b
    sta $d011
    lda #$fa
    sta $d012
    lda #$ff
    sta $d019
    lda #1
    sta $d01a
    cli
main_loop:
    lda frame
    cmp last_frame
    beq main_loop
    sta last_frame
    and #3
    bne main_loop
    jsr animate
    jmp main_loop

read_stream:
    ldy #0
    lda (stream),y
    inc stream
    bne read_stream_done
    inc stream+1
read_stream_done:
    rts
emit:
    sta $d03b
    inc emitted_lo
    bne emit_done
    inc pages
    bne emit_done
    inc upload_done
emit_done:
    rts
wait_dma:
    lda $d035
    ora $d036
    bne wait_dma
    rts
install_palette:
    ; Volatile RGB palette only: persistence bit stays clear throughout.
    lda #$21
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    lda #$40
    sta $d039
    ldx #0
palette_loop:
    lda palette,x
    sta $d03b
    inx
    cpx #64
    bne palette_loop
    lda #$0f
    sta $d03f
    rts

; Generic blit reads a 15-byte descriptor at (blit_ptr),Y.
; w,h,src base LE,src stride,src x LE,src y,dst base LE,dst stride,
; dst x LE,dst y,flags. All waits allow the raster SID IRQ to run.
blit_ptr = $f5
blit:
    lda #$0f
    sta $d03f
    ldy #0
    lda (blit_ptr),y
    sta $d030
    iny
    lda (blit_ptr),y
    sta $d032
    lda #0
    sta $d02f
    sta $d031
    iny
    lda (blit_ptr),y
    sta $d036
    iny
    lda (blit_ptr),y
    sta $d035
    iny
    lda (blit_ptr),y
    sta $d03d
    iny
    lda (blit_ptr),y
    sta $d039
    iny
    lda (blit_ptr),y
    sta $d03a
    iny
    lda (blit_ptr),y
    sta $d03c
    lda #$20
    sta $d03b
    iny
    lda (blit_ptr),y
    sta $d036
    iny
    lda (blit_ptr),y
    sta $d035
    iny
    lda (blit_ptr),y
    sta $d03d
    iny
    lda (blit_ptr),y
    sta $d039
    iny
    lda (blit_ptr),y
    sta $d03a
    iny
    lda (blit_ptr),y
    sta $d03c
    iny
    lda (blit_ptr),y
    sta $d02f
    lda #$40
    sta $d03b
wait_blit:
    lda $d03d
    bne wait_blit
    rts

animate:
    ; Fireplace at 12.5 fps; snow at 6.25 fps.
    lda frame
    lsr a
    lsr a
    and #3
    tax
    lda fire_lo,x
    sta fire_desc+2
    lda fire_hi,x
    sta fire_desc+3
    lda #<fire_desc
    sta blit_ptr
    lda #>fire_desc
    sta blit_ptr+1
    jsr blit
    lda frame
    and #7
    bne snow_done
    lda frame
    lsr a
    lsr a
    lsr a
    and #7
    tax
    lda snow_lo,x
    sta snow_desc+2
    lda snow_hi,x
    sta snow_desc+3
    lda #<snow_desc
    sta blit_ptr
    lda #>snow_desc
    sta blit_ptr+1
    jsr blit
snow_done:
    ; Restore a saved strip, then draw the train with index zero transparent.
    lda #<track_desc
    sta blit_ptr
    lda #>track_desc
    sta blit_ptr+1
    jsr blit
    inc train_desc+11
    inc train_desc+11
    lda train_desc+11
    cmp #4
    bne train_carry_done
    lda train_desc+12
    beq train_carry_done
    lda #126
    sta train_desc+11
    lda #0
    sta train_desc+12
train_carry_done:
    ; X is allowed to cross 255, so handle the low-byte wrap explicitly.
    lda train_desc+11
    bne train_no_wrap
    inc train_desc+12
train_no_wrap:
    lda #<train_desc
    sta blit_ptr
    lda #>train_desc
    sta blit_ptr+1
    jsr blit
    ; Palette entry 15 is reserved for tree bulbs and responds to note attacks.
    lda #$21
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    lda #$7c
    sta $d039
    lda music_cue
    and #3
    asl a
    asl a
    tax
    ldy #3
bulb_loop:
    lda bulb_palette,x
    sta $d03b
    inx
    dey
    bne bulb_loop
    lda #$0f
    sta $d03f
    rts

irq:
    pha
    txa
    pha
    tya
    pha
    lda #1
    sta $d019
    inc frame
    jsr music_tick
    pla
    tay
    pla
    tax
    pla
nmi:
    rti

music_init:
    lda #0
    sta frame
    sta last_frame
    sta song_pos
    sta music_cue
    sta lead_gate
    sta bass_gate
    sta arp_gate
    ldx #$18
sid_clear:
    sta $d400,x
    dex
    bpl sid_clear
    lda #$0f
    sta $d418
    ; Pulse lead, triangle bass, soft pulse arpeggio. No filter dependency.
    lda #$08
    sta $d403
    lda #$04
    sta $d411
    lda #$09
    sta $d405
    lda #$69
    sta $d406
    lda #$08
    sta $d40c
    lda #$89
    sta $d40d
    lda #$06
    sta $d413
    lda #$28
    sta $d414
    lda #1
    sta ticks
    rts
music_tick:
    dec ticks
    beq music_step
    lda ticks
    cmp #MUSIC_SPEED-1
    bne music_tick_end
    lda lead_gate
    sta $d404
    lda bass_gate
    sta $d40b
    lda arp_gate
    sta $d412
music_tick_end:
    rts
music_step:
    lda #MUSIC_SPEED
    sta ticks
    ldx song_pos
    lda melody,x
    beq lead_hold
    cmp #$ff
    beq lead_rest
    tay
    lda freq_lo,y
    sta $d400
    lda freq_hi,y
    sta $d401
    lda #$40
    sta $d404
    lda #$41
    sta lead_gate
    inc music_cue
    jmp lead_hold
lead_rest:
    lda #$40
    sta $d404
    sta lead_gate
lead_hold:
    lda bass,x
    beq bass_hold
    cmp #$ff
    beq bass_rest
    tay
    lda freq_lo,y
    sta $d407
    lda freq_hi,y
    sta $d408
    lda #$10
    sta $d40b
    lda #$11
    sta bass_gate
    jmp bass_hold
bass_rest:
    lda #$10
    sta $d40b
    sta bass_gate
bass_hold:
    lda arpeggio,x
    beq arp_hold
    cmp #$ff
    beq arp_rest
    tay
    lda freq_lo,y
    sta $d40e
    lda freq_hi,y
    sta $d40f
    lda #$40
    sta $d412
    lda #$41
    sta arp_gate
    jmp arp_hold
arp_rest:
    lda #$40
    sta $d412
    sta arp_gate
arp_hold:
    inc song_pos
    lda song_pos
    cmp #SONG_LENGTH
    bne music_step_end
    lda #0
    sta song_pos
music_step_end:
    rts

unsupported:
    ; Friendly stock-C64 screen rather than an endless DMA wait without Kawari.
    lda #$80
    sta $d03f
    lda #$1b
    sta $d011
    lda #$14
    sta $d018
    lda #$08
    sta $d016
    ldx #0
unsupported_clear:
    lda #32
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $0700,x
    lda #1
    sta $d800,x
    sta $d900,x
    sta $da00,x
    sta $db00,x
    inx
    bne unsupported_clear
    ldx #0
unsupported_text:
    lda error_text,x
    beq unsupported_stop
    and #$3f
    sta $05e1,x
    inx
    bne unsupported_text
unsupported_stop:
    jmp unsupported_stop
error_text:
    .text "KAWARI 1.19 HIRES REQUIRED"
    .byte 0
magic:
    .text "VIC2"
emitted_lo: .byte 0
upload_done: .byte 0
music_cue: .byte 0
lead_gate: .byte 0
bass_gate: .byte 0
arp_gate: .byte 0

.include "assets/generated.asm"
.include "music/generated.asm"
.org $2000
asset_stream:
.incbin "assets/vram.rle"
