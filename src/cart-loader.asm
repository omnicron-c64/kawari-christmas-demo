; Executed in RAM, remains visible across all Magic Desk bank changes.
cart_src = $f7
cart_dst = $f9
.org $0200
loader_start:
    lda #1
    sta cart_bank
    lda #0
    sta cart_src
    lda #$80
    sta cart_src+1
    lda #<PROGRAM_START
    sta cart_dst
    lda #>PROGRAM_START
    sta cart_dst+1
    lda #PROGRAM_PAGES
    sta cart_pages
    lda cart_bank
    sta $de00
    ldy #0
copy_page:
    lda (cart_src),y
    sta (cart_dst),y
    iny
    bne copy_page
    inc cart_dst+1
    inc cart_src+1
    lda cart_src+1
    cmp #$a0
    bne same_bank
    lda #$80
    sta cart_src+1
    inc cart_bank
    lda cart_bank
    sta $de00
same_bank:
    dec cart_pages
    bne copy_page
    ; Disable cartridge before starting the shared engine.
    lda #$80
    sta $de00
    jmp $0810
cart_bank: .byte 0
cart_pages: .byte 0
