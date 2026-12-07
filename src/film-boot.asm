; Magic Desk bank 0 for the film: set up the CIAs (KERNAL IOINIT, so the
; keyboard can be read), then copy the engine to $0800 and start it.
; The engine image starts at $8100 and runs on into the following banks, so
; the copy loop runs from RAM ($0340): it switches banks under itself.
.org $8000
.word cold_start
.word cold_start
.byte $c3,$c2,$cd,$38,$30
cold_start:
    sei
    cld
    ldx #$ff
    txs
    ; output latch before DDR (see cartridge.asm)
    lda #$37
    sta $01
    lda #$2f
    sta $00
    jsr $fda3
    lda #$37
    sta $01
    ldx #copier_end-copier
put_copier:
    lda copier-1,x
    sta $033f,x
    dex
    bne put_copier
    lda #$00
    sta $fb
    lda #$81
    sta $fc
    lda #0
    sta $fd
    sta $02
    lda #$08
    sta $fe
    ldx #FILM_PAGES
    jmp $0340
; position independent: runs at $0340
copier:
    ldy #0
copy_byte:
    lda ($fb),y
    sta ($fd),y
    iny
    bne copy_byte
    inc $fe
    inc $fc
    lda $fc
    cmp #$a0
    bne same_bank
    lda #$80
    sta $fc
    inc $02
    lda $02
    sta $de00
same_bank:
    dex
    bne copier
    lda #0
    sta $de00
    jmp $0800
copier_end:
.org $8100
film_image:
.incbin "build/film-engine.bin"
