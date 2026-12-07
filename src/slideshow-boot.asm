; Magic Desk bank 0 for the scene slideshow: copy the viewer to $C000.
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
    lda #<viewer_image
    sta $fb
    lda #>viewer_image
    sta $fc
    lda #0
    sta $fd
    lda #$c0
    sta $fe
    ldx #VIEWER_PAGES
    ldy #0
copy:
    lda ($fb),y
    sta ($fd),y
    iny
    bne copy
    inc $fc
    inc $fe
    dex
    bne copy
    jmp $c000
viewer_image:
.incbin "build/slideshow-viewer.bin"
