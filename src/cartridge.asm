; Magic Desk cold-start header at $8000; bank 0 contains this bootstrap.
; Copy the bank switcher to $0200 before switching away from its ROM bank.
.org $8000
.word cold_start
.word cold_start
.byte $c3,$c2,$cd,$38,$30
cold_start:
    sei
    cld
    ldx #$ff
    txs
    ; At cold reset the DDR is still inputs. Set the output latch first:
    ; enabling DDR outputs first can bank out this very ROM mid-instruction.
    lda #$37
    sta $01
    lda #$2f
    sta $00
    lda #$7f
    sta $dc0d
    sta $dd0d
    lda $dc0d
    lda $dd0d
    lda #0
    sta $d01a
    sta $d011
    ldx #0
copy_loader:
    lda loader_image,x
    sta $0200,x
    inx
    cpx #LOADER_SIZE
    bne copy_loader
    jmp $0200
loader_image:
.incbin "build/cart-loader.bin"
