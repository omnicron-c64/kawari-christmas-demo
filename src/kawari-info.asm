; kawari-info: prints what a VIC-II Kawari reports about itself, for
; working out why the film's colours are wrong on a given board.
; LOAD"KAWARI-INFO",8 : RUN
;   firmware version, variant name, capability bits (decoded), the composite
;   black level / burst and the 16 luma, phase and amplitude values, and
;   whether the luma registers take a write (one is changed and put back),
;   which is what the film (v1.2) checks. The decoded capability bits follow
;   the documented order; firmware may not (see docs/FILM.md).
CHROUT = $ffd2
zp = $fb

.org $0801
    .byte $0b,$08,$0a,$00,$9e,$32,$30,$36,$31,$00,$00,$00   ; 10 SYS2061
start:
    lda #$93                   ; clear screen
    jsr CHROUT
    ldx #0
unlock:
    lda magic,x
    sta $d03f
    inx
    cpx #4
    bne unlock
    lda #$20                   ; register overlay, no auto increment
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    ; is it a Kawari at all? the version register reads back 1 or more
    lda #<t_title
    ldy #>t_title
    jsr print
    lda #<t_ver
    ldy #>t_ver
    jsr print
    lda #$83
    jsr reg
    sta ver_maj
    jsr dec
    lda #46
    jsr CHROUT
    lda #$84
    jsr reg
    jsr dec
    lda ver_maj
    bne is_kawari
    lda #<t_none
    ldy #>t_none
    jsr print
    jmp finish
is_kawari:
    lda #<t_var
    ldy #>t_var
    jsr print
    ldx #$90
var_loop:
    txa
    jsr reg
    beq var_done
    jsr CHROUT
    inx
    cpx #$a0
    bne var_loop
var_done:
    lda #<t_caps
    ldy #>t_caps
    jsr print
    lda #$87
    jsr reg
    sta caps
    jsr hex
    lda #32
    jsr CHROUT
    lda #$88
    jsr reg
    jsr hex
    ; decoded
    lda #<t_rgb
    ldy #>t_rgb
    ldx #$01
    jsr bit_line
    lda #<t_dvi
    ldy #>t_dvi
    ldx #$02
    jsr bit_line
    lda #<t_comp
    ldy #>t_comp
    ldx #$04
    jsr bit_line
    lda #<t_pal
    ldy #>t_pal
    ldx #$08
    jsr bit_line
    lda #<t_luma
    ldy #>t_luma
    ldx #$10
    jsr bit_line
    lda #<t_hires
    ldy #>t_hires
    ldx #$80
    jsr bit_line
    ; composite levels
    lda #<t_black
    ldy #>t_black
    jsr print
    lda #$80
    jsr reg
    jsr hex
    lda #<t_burst
    ldy #>t_burst
    jsr print
    lda #$81
    jsr reg
    jsr hex
    lda #<t_lu
    ldy #>t_lu
    jsr print
    lda #$a0
    jsr row
    lda #<t_ph
    ldy #>t_ph
    jsr print
    lda #$b0
    jsr row
    lda #<t_am
    ldy #>t_am
    jsr print
    lda #$c0
    jsr row
    ; write test on luma 15: flip bit 0, read back, put it back
    lda #<t_wr
    ldy #>t_wr
    jsr print
    lda #$af
    jsr reg
    sta old
    eor #1
    sta new
    lda #$af
    sta $d039
    lda new
    sta $d03b
    lda #$af
    jsr reg
    sta got
    lda #$af
    sta $d039
    lda old
    sta $d03b
    lda got
    cmp new
    php
    bne wr_no
    lda #<t_yes
    ldy #>t_yes
    jsr print
    jmp verdict
wr_no:
    lda #<t_no
    ldy #>t_no
    jsr print
verdict:
    ; the film (v1.2) sets composite colours wherever the write test passes
    lda #<t_film
    ldy #>t_film
    jsr print
    plp
    beq v_yes
    lda #<t_no
    ldy #>t_no
    jsr print
    jmp finish
v_yes:
    lda #<t_yes
    ldy #>t_yes
    jsr print
finish:
    lda #13
    jsr CHROUT
    rts

; A = overlay register: its value in A (X, Y kept)
reg:
    sta $d039
    lda $d03b
    rts

; A = first register: 16 values in hex, 8 to a line
row:
    sta first
    ldx #0
row_loop:
    txa
    and #7
    bne row_sp
    lda #13
    jsr CHROUT
    lda #32
    jsr CHROUT
row_sp:
    lda #32
    jsr CHROUT
    txa
    clc
    adc first
    jsr reg
    jsr hex
    inx
    cpx #16
    bne row_loop
    rts

; A/Y = label, X = cap bit: "label yes/no"
bit_line:
    stx mask
    jsr print
    lda caps
    and mask
    bne bl_yes
    lda #<t_no
    ldy #>t_no
    jmp print
bl_yes:
    lda #<t_yes
    ldy #>t_yes
    jmp print

; A = 0-99, printed as two decimal digits (X kept)
dec:
    ldy #48
dec_tens:
    cmp #10
    bcc dec_ones
    sbc #10
    iny
    bne dec_tens
dec_ones:
    pha
    tya
    jsr CHROUT
    pla
    clc
    adc #48
    jmp CHROUT

; A = byte, printed as two hex digits (X, Y kept)
hex:
    pha
    lsr a
    lsr a
    lsr a
    lsr a
    jsr nyb
    pla
    and #15
nyb:
    cmp #10
    bcc nyb_d
    adc #6                     ; carry set: +7 to 'a'
nyb_d:
    adc #48
    jmp CHROUT

; A/Y = zero-terminated text (X kept)
print:
    sta zp
    sty zp+1
    txa
    pha
    ldy #0
pr_loop:
    lda (zp),y
    beq pr_done
    jsr CHROUT
    iny
    bne pr_loop
pr_done:
    pla
    tax
    rts

magic: .text "VIC2"
ver_maj: .byte 0
caps: .byte 0
mask: .byte 0
first: .byte 0
old: .byte 0
new: .byte 0
got: .byte 0
; texts: upper case ASCII is upper case PETSCII
t_title: .text "KAWARI INFO"
.byte 13,0
t_ver: .text "FIRMWARE "
.byte 0
t_none: .byte 13
.text "NO KAWARI FOUND (OR EXTRA REGISTERS"
.byte 13
.text "LOCKED BY THE JUMPER)"
.byte 13,0
t_var: .text "   VARIANT "
.byte 0
t_caps: .byte 13
.text "CAPS (AS DOCUMENTED) "
.byte 0
t_rgb: .byte 13
.text "  ANALOG RGB  "
.byte 0
t_dvi: .text "   DVI "
.byte 0
t_comp: .byte 13
.text "  COMPOSITE   "
.byte 0
t_pal: .text "   RGB PALETTE "
.byte 0
t_luma: .byte 13
.text "  LUMA/CHROMA "
.byte 0
t_hires: .text "   HIRES "
.byte 0
t_black: .byte 13
.text "BLACK LEVEL "
.byte 0
t_burst: .text "  BURST "
.byte 0
t_lu: .byte 13
.text "LUMA"
.byte 0
t_ph: .byte 13
.text "PHASE"
.byte 0
t_am: .byte 13
.text "AMPLITUDE"
.byte 0
t_wr: .byte 13
.text "LUMA REGISTERS WRITABLE: "
.byte 0
t_film: .byte 13
.text "FILM V1.2 SETS COMPOSITE COLOURS: "
.byte 0
t_yes: .text "YES"
.byte 0
t_no: .text "NO"
.byte 0
