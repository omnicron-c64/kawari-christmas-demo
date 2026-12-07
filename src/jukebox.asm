; Christmas jukebox: plays the five film songs (music/songs.py) on a stock
; C64. Keys 1-6 choose a song; '>' marks the one playing.

mptr = $fb

.org $0801
.word $080b
.word 10
.byte $9e
.text "2064"
.byte 0
.word 0
.org $0810
entry:
    lda #<jukebox_text
    ldy #>jukebox_text
    jsr $ab1e
    sei
    lda #$7f
    sta $dc0d
    lda $dc0d
    lda #0
choose:
    sta current
    jsr music_init
    ; which SID the player found (screen row 11)
    ldy #0
    lda m_sid
    beq show_sid
    ldy #8
show_sid:
    ldx #0
show_char:
    lda sid_names,y
    sta $05b8,x
    iny
    inx
    cpx #8
    bne show_char
    ; mark the playing song (menu rows 2-6, column 0)
    ldx #0
    ldy #0
mark:
    lda #$20
    cpx current
    bne mark_put
    lda #$3e
mark_put:
    sta $0450,y
    tya
    clc
    adc #40
    tay
    inx
    cpx #SONG_COUNT
    bne mark
loop:
    lda $d012
    cmp #250
    bne loop
    jsr music_tick
wait_line:
    lda $d012
    cmp #250
    beq wait_line
    jsr $ff9f
    jsr $ffe4
    cmp #$31
    bcc loop
    cmp #$31+SONG_COUNT
    bcs loop
    sec
    sbc #$31
    jmp choose

current: .byte 0
sid_names:                  ; screen codes: "SID 8580", "SID 6581"
.byte 19,9,4,32,56,53,56,48
.byte 19,9,4,32,54,53,56,49

.include "music/player.asm"
.include "build/songs.asm"
.include "build/jukebox-text.asm"
