; Scene slideshow: shows each converted scene (tools/convert_art.py) from the
; Magic Desk ROM. Copied to $C000 by src/slideshow-boot.asm and run there.
; Per scene, the ROM holds the 64-byte palette and then the packed screen
; (high bit = run of count+1 copies of the next byte, else count+1 literals),
; read through the $8000-$9FFF window with bank changes at $DE00.
; SPACE shows the next scene; each moves on by itself after 10 seconds.

ptr = $fb
bank = $fd
left = $fe

.org $c000
start:
    sei
    cld
    ldx #$ff
    txs
    lda #$37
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
    lda #$0b
    sta $d011
    ldx #0
unlock:
    lda magic,x
    sta $d03f
    inx
    cpx #4
    bne unlock
    lda #0
    sta $d038
    sta $d035
    sta $d036
    ; 320x200x16, bitmap at video RAM $0000
    lda #$50
    sta $d037
    lda #0
    sta scene

show:
    ldx scene
    lda scene_bank,x
    sta bank
    sta $de00
    lda scene_lo,x
    sta ptr
    lda scene_hi,x
    sta ptr+1
    ; blank while the new picture arrives
    lda #$0b
    sta $d011
    ldx #0
pal_copy:
    jsr read_byte
    sta palbuf,x
    inx
    cpx #64
    bne pal_copy
    ; screen through port 1 with auto-increment, from video RAM $0000
    lda #$01
    sta $d03f
    lda #0
    sta $d039
    sta $d03a
    sta count
    sta count+1
packet:
    jsr read_byte
    tax
    and #$7f
    clc
    adc #1
    sta left
    txa
    bmi run
literal:
    jsr read_byte
    sta $d03b
    jsr counted
    dec left
    bne literal
    jmp check
run:
    jsr read_byte
    sta value
run_loop:
    lda value
    sta $d03b
    jsr counted
    dec left
    bne run_loop
check:
    lda count+1
    cmp #$7d
    bcc packet
    ; palette through the register overlay ($40-$7F)
    lda #$21
    sta $d03f
    lda #$40
    sta $d039
    lda #0
    sta $d03a
    ldx #0
pal_out:
    lda palbuf,x
    sta $d03b
    inx
    cpx #64
    bne pal_out
    lda #0
    sta $d03f
    lda #$1b
    sta $d011

    lda #<500
    sta timer
    lda #>500
    sta timer+1
wait:
    jsr frame
    lda #$7f
    sta $dc00
    lda $dc01
    and #$10
    beq pressed
    lda timer
    bne dec_lo
    dec timer+1
dec_lo:
    dec timer
    lda timer
    ora timer+1
    bne wait
    jmp next
pressed:
    lda $dc01
    and #$10
    beq pressed
next:
    inc scene
    lda scene
    cmp #SCENE_COUNT
    bne go
    lda #0
    sta scene
go:
    jmp show

frame:
    lda $d012
    cmp #250
    bne frame
frame_end:
    lda $d012
    cmp #250
    beq frame_end
    rts

counted:
    inc count
    bne counted_done
    inc count+1
counted_done:
    rts

; next ROM byte into A (Y used; X kept)
read_byte:
    ldy #0
    lda (ptr),y
    inc ptr
    bne read_done
    inc ptr+1
    ldy ptr+1
    cpy #$a0
    bne read_done
    ldy #$80
    sty ptr+1
    inc bank
    ldy bank
    sty $de00
read_done:
    rts

magic:
.text "VIC2"
scene: .byte 0
value: .byte 0
count: .word 0
timer: .word 0
.include "build/slideshow-tables.asm"
palbuf:
