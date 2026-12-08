; Christmas Comes to Commodore -- film engine (Kawari 320x200x16).
; Copied to $0800 from the Magic Desk ROM by src/film-boot.asm and run there.
;
; Per scene (tables in build/film-data.asm, made by tools/build_film.py):
;   ROM: 64-byte palette, packed screen (to video RAM $0000), packed overlay
;   images (to video RAM $8000); RAM: up to T script threads and a song.
; A scene fades in from black, runs its threads, and fades out to black when
; a thread says so (or SPACE is pressed); then the next scene loads, in
; silence, and its song starts with it.
;
; Every frame (after the raster IRQ at line 251, below the picture; the
; music plays after the screen work, step 7):
;   1. palette tracks step (colour cycling: one entry written at once), the
;      fade steps, and the whole palette is written if the fade changed;
;   2. the script threads run their due commands (patches are queued);
;   3. each actor animates and moves and is clipped to its rectangle;
;   4. an actor is dirty if it appears, goes, moves or changes image, or lies
;      under a queued patch; anything overlapping a dirty actor is dirty too.
;      Only dirty actors are touched, so still actors cost nothing;
;   5. dirty actors drawn last frame are restored from their save buffers,
;      last slot first, so overlapping actors come back in the right order;
;   6. the queued patches are drawn on the background;
;   7. dirty actors are drawn: the screen under each is saved to its buffer
;      and the image drawn over it (index 0 transparent).
; Later slots are drawn in front of earlier ones. The work happens while the
; beam is in the lower border and the top lines, so objects are not caught
; half erased (build_film.py checks this with a model of the beam).
; Coordinates: actor X is screen x + 64 (16 bit), actor Y is screen y + 32.
; Save buffers: video RAM $C400 + slot*$600, 32 bytes (64 pixels) per line,
; up to 48 lines.

IRQ_LINE = 251
PQ = 16                        ; patches queued per frame at most
ptr = $fb
bank = $fd
left = $fe
mptr = $f0
tp = $f2
fp = $f4
cp = $f6
N = 10
T = 6
P = 8
BUF_STRIDE = 32
FADE_TAB = $7800               ; 17 x 64 bytes, made by make_fade
LUM_TAB = $7c40                ; 64 bytes: composite luma for Y 0-63 (comp_init)

.org $0800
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
    sta music_on
    lda #$0b
    sta $d011
    lda #$08
    sta $d016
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
    lda #$50
    sta $d037
    jsr make_fade
    jsr comp_init
    ; a raster IRQ at line 251, just below the picture (through the KERNAL
    ; vector), starts each frame's update, so the beam is in the border
    ; while the actors are redrawn
    lda #<irq
    sta $0314
    lda #>irq
    sta $0315
    lda #IRQ_LINE
    sta $d012
    lda #$ff
    sta $d019
    lda #1
    sta $d01a
    lda #0
    sta scene
    cli

load_scene:
    lda #$0b
    sta $d011
    lda #0
    sta music_on
    sta $d418
    ldx scene
    lda scene_bank,x
    sta bank
    sta $de00
    lda scene_lo,x
    sta ptr
    lda scene_hi,x
    sta ptr+1
    ldx #0
pal_copy:
    jsr read_byte
    sta pal_cur,x
    inx
    cpx #64
    bne pal_copy
    ; and each entry's colour id (composite tables comp_y/comp_ph/comp_am)
    ldx #0
pk_copy:
    jsr read_byte
    sta pal_k,x
    inx
    cpx #16
    bne pk_copy
    lda #0
    sta dst
    sta dst+1
    lda #<32000
    sta len
    lda #>32000
    sta len+1
    jsr unpack
    ldx scene
    lda #0
    sta dst
    lda #$80
    sta dst+1
    lda scene_ovl_lo,x
    sta len
    lda scene_ovl_hi,x
    sta len+1
    jsr unpack
    ; nothing running
    lda #0
    ldx #N-1
clear_actors:
    sta a_on,x
    sta d_on,x
    sta n_on,x
    sta dirty,x
    dex
    bpl clear_actors
    sta pq_n
    ldx #P-1
clear_tracks:
    sta p_on,x
    dex
    bpl clear_tracks
    sta end_flag
    sta fade_level
    sta fade_tick
    sta frame_count
    sta frame_count+1
    ; threads from the scene's table (high byte 0 = no thread)
    lda scene
    asl a
    sta t_px
    asl a
    clc
    adc t_px
    tay
    ldx #0
load_threads:
    lda #0
    sta th_wl,x
    sta th_wh,x
    lda scene_thread_lo,y
    sta th_lo,x
    lda scene_thread_hi,y
    sta th_hi,x
    sta th_on,x
    iny
    inx
    cpx #T
    bne load_threads
    ; black, then show the screen and fade in with the song
    lda #1
    sta pal_dirty
    jsr pal_write
    lda #1
    sta fade_dir
    lda #$1b
    sta $d011
    ldx scene
    lda scene_song,x
    sei
    jsr music_init
    lda #1
    sta music_on
    cli

main_loop:
    lda frame
wait_frame:
    cmp frame
    beq wait_frame
    jsr film_frame
    lda end_flag
    bne next_scene
    lda #$7f
    sta $dc00
    lda $dc01
    and #$10
    bne main_loop
    ; SPACE: fade out now
    lda fade_level
    beq main_loop
    lda fade_dir
    cmp #$ff
    beq main_loop
    lda #$ff
    sta fade_dir
    lda #0
    sta fade_tick
    jmp main_loop
next_scene:
    inc scene
    lda scene
    cmp #SCENE_COUNT
    bne go_scene
    lda #0
    sta scene
go_scene:
    jmp load_scene

irq:
    lda #1
    sta $d019
    inc frame
    jmp $ea81

; --- one frame -------------------------------------------------------------
film_frame:
    ; palette first, while the beam is still in the lower border
    jsr pal_tracks
    jsr fade_step
    jsr pal_write
    ; the screen work for what the last frame prepared, all while the beam
    ; is below the picture or in the top lines
    lda #$0f
    sta $d03f
    ; restore the dirty ones, last slot first
    ldx #N-1
restore_loop:
    lda dirty,x
    beq restore_next
    lda d_on,x
    beq restore_next
    jsr restore_one
restore_next:
    dex
    bpl restore_loop
    jsr draw_patches
    ; and draw them, first slot first
    ldx #0
draw_loop:
    lda dirty,x
    beq draw_next
    lda n_on,x
    beq draw_next
    jsr draw_one
draw_next:
    inx
    cpx #N
    bne draw_loop
    ; the music, once the screen work is done
    lda music_on
    beq quiet
    jsr music_tick
quiet:
    ; then prepare the next frame while the picture is drawn (no screen
    ; writes): scripts (patches are queued), moves, placing, what changed
    lda #0
    sta pq_n
    jsr run_threads
    ldx #0
place_loop:
    lda #0
    sta n_on,x
    sta dirty,x
    sta done,x
    lda a_on,x
    beq place_next
    jsr move_one
    lda a_on,x
    beq place_next
    jsr place_one
place_next:
    inx
    cpx #N
    bne place_loop
    jsr find_dirty
    inc frame_count
    bne frame_done
    inc frame_count+1
frame_done:
    rts

; The blitter is programmed directly here (see blit for the order):
; size, source (base, stride, x, y), $20; destination, flags, $40.
; X = slot: put back the screen saved under it
restore_one:
    lda #$0f
    sta $d03f
    lda d_w,x
    sta $d030
    lda d_h,x
    sta $d032
    lda #0
    sta $d02f
    sta $d031
    sta $d036
    sta $d039
    sta $d03a
    sta $d03c
    sta d_on,x
    lda sbuf_hi,x
    sta $d035
    lda #BUF_STRIDE
    sta $d03d
    lda #$20
    sta $d03b
    lda #0
    sta $d036
    sta $d035
    sta $d02f
    lda #160
    sta $d03d
    lda d_xl,x
    sta $d039
    lda d_xh,x
    sta $d03a
    lda d_y,x
    sta $d03c
    lda #$40
    sta $d03b
    jmp blit_wait

; X = slot: animation, then (every per frames) one move: path segment or
; velocity, flips, end in X, wrap in Y
move_one:
    lda a_aper,x
    beq no_anim
    dec a_acnt,x
    bne no_anim
    lda a_aper,x
    and #$3f
    sta a_acnt,x
    lda a_aper,x
    bmi anim_seq
    lda a_alt,x
    eor #1
    sta a_alt,x
    jmp no_anim
; aper bit 7: frames img..img2 in turn; bit 6: hold on the last (restart on wrap)
anim_seq:
    lda a_img,x
    clc
    adc a_alt,x
    cmp a_img2,x
    bcc anim_next
    lda a_aper,x
    and #$40
    bne no_anim
    sta a_alt,x
    beq no_anim
anim_next:
    inc a_alt,x
no_anim:
    dec a_cnt,x
    beq do_move
    rts
do_move:
    lda a_per,x
    sta a_cnt,x
    lda a_ph,x
    beq no_path
    lda a_segn,x
    bne seg_ok
    lda a_pl,x
    sta cp
    lda a_ph,x
    sta cp+1
    ldy #0
    lda (cp),y
    bne seg_nz
    sta a_on,x
    rts
seg_nz:
    cmp #255
    bne seg_take
    ; path done: stand still from now on
    lda #0
    sta a_ph,x
    sta a_vx,x
    sta a_vy,x
    rts
seg_take:
    sta a_segn,x
    iny
    lda (cp),y
    sta a_vx,x
    iny
    lda (cp),y
    sta a_vy,x
    lda cp
    clc
    adc #3
    sta a_pl,x
    lda cp+1
    adc #0
    sta a_ph,x
seg_ok:
    dec a_segn,x
no_path:
    ldy #0
    lda a_vx,x
    bpl move_pos
    dey
move_pos:
    clc
    adc a_xl,x
    sta a_xl,x
    tya
    adc a_xh,x
    sta a_xh,x
    lda a_y,x
    clc
    adc a_vy,x
    sta a_y,x
    lda a_flipn,x
    beq no_flip
    dec a_fcnt,x
    bne no_flip
    sta a_fcnt,x
    lda a_flipm,x
    and #1
    beq no_flip_x
    lda #0
    sec
    sbc a_vx,x
    sta a_vx,x
no_flip_x:
    lda a_flipm,x
    and #2
    beq no_flip
    lda #0
    sec
    sbc a_vy,x
    sta a_vy,x
no_flip:
    lda a_endm,x
    beq no_end
    cmp #1
    bne end_below
    lda a_xl,x
    cmp a_endl,x
    lda a_xh,x
    sbc a_endh,x
    bcc no_end
    bcs actor_off
end_below:
    lda a_xl,x
    cmp a_endl,x
    lda a_xh,x
    sbc a_endh,x
    bcs no_end
actor_off:
    lda #0
    sta a_on,x
    rts
no_end:
    lda a_wrapm,x
    beq move_done
    cmp #1
    bne wrap_below
    lda a_y,x
    cmp a_wrap,x
    bcc move_done
    bcs do_wrap
wrap_below:
    lda a_y,x
    cmp a_wrap,x
    bcs move_done
do_wrap:
    lda a_top,x
    sta a_y,x
    lda a_aper,x
    and #$40
    beq move_done
    lda #0
    sta a_alt,x
    lda a_aper,x
    and #$3f
    sta a_acnt,x
move_done:
hidden:
    rts

; X = slot: clip to its rectangle; sets n_on and (if visible) the n_ rect,
; image and source offset
place_one:
    lda a_aper,x
    bpl img_pair
    lda a_img,x
    clc
    adc a_alt,x
    tay
    bcc img_first
img_pair:
    ldy a_img,x
    lda a_alt,x
    beq img_first
    ldy a_img2,x
img_first:
    sty t_img
    ; horizontal: left = max(X, cx0), right = min(X + w, cx1)
    lda a_xl,x
    clc
    adc img_w,y
    sta t_rl
    lda a_xh,x
    adc #0
    sta t_rh
    lda a_xl,x
    sta t_ll
    lda a_xh,x
    sta t_lh
    lda t_ll
    cmp a_cx0l,x
    lda t_lh
    sbc a_cx0h,x
    bcs left_ok
    lda a_cx0l,x
    sta t_ll
    lda a_cx0h,x
    sta t_lh
left_ok:
    lda t_rl
    cmp a_cx1l,x
    lda t_rh
    sbc a_cx1h,x
    bcc right_ok
    lda a_cx1l,x
    sta t_rl
    lda a_cx1h,x
    sta t_rh
right_ok:
    lda t_rl
    sec
    sbc t_ll
    sta t_w
    lda t_rh
    sbc t_lh
    bmi hidden2
    lda t_w
    beq hidden2
    ; vertical: top = max(Y, cy0), bottom = min(Y + h, cy1)
    lda a_y,x
    clc
    adc img_h,y
    sta t_b
    lda a_y,x
    cmp a_cy0,x
    bcs top_ok
    lda a_cy0,x
top_ok:
    sta t_t
    lda t_b
    cmp a_cy1,x
    bcc bottom_ok
    lda a_cy1,x
    sta t_b
bottom_ok:
    lda t_b
    sec
    sbc t_t
    bcc hidden2
    bne visible
hidden2:
    rts
visible:
    sta n_h,x
    lda t_ll
    sec
    sbc #64
    sta n_xl,x
    lda t_lh
    sbc #0
    sta n_xh,x
    lda t_t
    sec
    sbc #32
    sta n_y,x
    lda t_w
    sta n_w,x
    lda t_img
    sta n_img,x
    lda t_ll
    sec
    sbc a_xl,x
    sta n_sx,x
    lda t_t
    sec
    sbc a_y,x
    sta n_sy,x
    lda #1
    sta n_on,x
    rts

; X = slot (dirty, n_on): save the screen under its new place, draw it there
draw_one:
    lda #1
    sta d_on,x
    lda n_xl,x
    sta d_xl,x
    lda n_xh,x
    sta d_xh,x
    lda n_y,x
    sta d_y,x
    lda n_w,x
    sta d_w,x
    lda n_h,x
    sta d_h,x
    lda n_img,x
    sta d_img,x
    lda n_sx,x
    sta d_sx,x
    lda n_sy,x
    sta d_sy,x
    ; its box (worked out when it was made dirty), for overlap tests while
    ; it stays put
    lda n_bx0,x
    sta d_bx0,x
    lda n_bx1,x
    sta d_bx1,x
    lda n_by0,x
    sta d_by0,x
    lda n_by1,x
    sta d_by1,x
    ; save: screen -> buffer
    lda #$0f
    sta $d03f
    lda n_w,x
    sta $d030
    lda n_h,x
    sta $d032
    lda #0
    sta $d02f
    sta $d031
    sta $d036
    sta $d035
    lda #160
    sta $d03d
    lda d_xl,x
    sta $d039
    lda d_xh,x
    sta $d03a
    lda d_y,x
    sta $d03c
    lda #$20
    sta $d03b
    lda #0
    sta $d036
    sta $d039
    sta $d03a
    sta $d03c
    sta $d02f
    lda sbuf_hi,x
    sta $d035
    lda #BUF_STRIDE
    sta $d03d
    lda #$40
    sta $d03b
    jsr blit_wait
    ; draw: image -> screen, index 0 transparent (same size)
    lda n_w,x
    sta $d030
    lda n_h,x
    sta $d032
    ldy n_img,x
    lda img_lo,y
    sta $d036
    lda img_hi,y
    sta $d035
    lda img_st,y
    sta $d03d
    lda n_sx,x
    sta $d039
    lda #0
    sta $d03a
    sta $d02f
    lda n_sy,x
    sta $d03c
    lda #$20
    sta $d03b
    lda #0
    sta $d036
    sta $d035
    lda #160
    sta $d03d
    lda d_xl,x
    sta $d039
    lda d_xh,x
    sta $d03a
    lda d_y,x
    sta $d03c
    lda #8
    sta $d02f
    lda #$40
    sta $d03b
    jmp blit_wait

; --- which actors need redrawing ----------------------------------------------
; dirty: appears, goes, or changes place, size, image or source offset; then
; anything under a queued patch; then anything overlapping a dirty actor
; (boxes cover last frame's and this frame's rect, x in 2-pixel units)
find_dirty:
    ldx #N-1
change_loop:
    lda n_on,x
    cmp d_on,x
    bne mark_dirty
    lda n_on,x
    beq change_next
    lda n_xl,x
    cmp d_xl,x
    bne mark_dirty
    lda n_xh,x
    cmp d_xh,x
    bne mark_dirty
    lda n_y,x
    cmp d_y,x
    bne mark_dirty
    lda n_w,x
    cmp d_w,x
    bne mark_dirty
    lda n_h,x
    cmp d_h,x
    bne mark_dirty
    lda n_img,x
    cmp d_img,x
    bne mark_dirty
    lda n_sx,x
    cmp d_sx,x
    bne mark_dirty
    lda n_sy,x
    cmp d_sy,x
    beq change_next
mark_dirty:
    jsr make_dirty
change_next:
    dex
    bpl change_loop
    ; patches dirty the (still) actors they lie under
    lda #0
    sta t_pq
patch_mark:
    ldy t_pq
    cpy pq_n
    beq propagate
    ldx pq_img,y
    lda img_w,x
    sta b_w
    lda img_h,x
    sta b_h
    lda pq_xl,y
    sta b_xl
    lda pq_xh,y
    sta b_xh
    lda pq_y,y
    sta b_y
    jsr rect_box
    lda b_x0
    sta p_bx0
    lda b_x1
    sta p_bx1
    lda b_y0
    sta p_by0
    lda b_y1
    sta p_by1
    ldx #N-1
patch_slot:
    lda dirty,x
    bne patch_slot_next
    lda d_on,x
    beq patch_slot_next
    lda d_bx1,x
    cmp p_bx0
    bcc patch_slot_next
    lda p_bx1
    cmp d_bx0,x
    bcc patch_slot_next
    lda d_by1,x
    cmp p_by0
    bcc patch_slot_next
    lda p_by1
    cmp d_by0,x
    bcc patch_slot_next
    jsr make_dirty
patch_slot_next:
    dex
    bpl patch_slot
    inc t_pq
    jmp patch_mark
    ; spread: each dirty actor (once) dirties the still actors it overlaps
    ; (a still actor's box is its drawn box)
propagate:
    lda #0
    sta t_changed
    ldx #0
prop_x:
    lda dirty,x
    beq prop_x_next
    lda done,x
    bne prop_x_next
    lda #1
    sta done,x
    ldy #0
prop_y:
    lda dirty,y
    bne prop_y_next
    lda d_on,y
    beq prop_y_next
    lda d_bx1,y
    cmp u_x0,x
    bcc prop_y_next
    lda u_x1,x
    cmp d_bx0,y
    bcc prop_y_next
    lda d_by1,y
    cmp u_y0,x
    bcc prop_y_next
    lda u_y1,x
    cmp d_by0,y
    bcc prop_y_next
    stx t_x
    tya
    tax
    jsr make_dirty
    ldx t_x
    lda #1
    sta t_changed
prop_y_next:
    iny
    cpy #N
    bne prop_y
prop_x_next:
    inx
    cpx #N
    bne prop_x
    lda t_changed
    bne propagate
    rts

; X = slot: mark it dirty; its box (u_) covers where it was and where it goes
make_dirty:
    lda #1
    sta dirty,x
    lda #0
    sta u_live,x
    lda d_on,x
    beq make_new
    lda d_bx0,x
    sta b_x0
    lda d_bx1,x
    sta b_x1
    lda d_by0,x
    sta b_y0
    lda d_by1,x
    sta b_y1
    jsr box_merge
make_new:
    lda n_on,x
    beq made
    lda n_xl,x
    sta b_xl
    lda n_xh,x
    sta b_xh
    lda n_y,x
    sta b_y
    lda n_w,x
    sta b_w
    lda n_h,x
    sta b_h
    jsr rect_box
    lda b_x0
    sta n_bx0,x
    lda b_x1
    sta n_bx1,x
    lda b_y0
    sta n_by0,x
    lda b_y1
    sta n_by1,x
    jsr box_merge
made:
    rts

; b_xl/b_xh (screen x), b_y, b_w, b_h -> inclusive box b_x0..b_x1 (2-pixel
; units), b_y0..b_y1
rect_box:
    lda b_xh
    lsr
    lda b_xl
    ror
    sta b_x0
    lda b_xl
    clc
    adc b_w
    sta t_bl
    lda b_xh
    adc #0
    sta t_bh
    lda t_bl
    sec
    sbc #1
    sta t_bl
    lda t_bh
    sbc #0
    lsr
    lda t_bl
    ror
    sta b_x1
    lda b_y
    sta b_y0
    clc
    adc b_h
    sec
    sbc #1
    sta b_y1
    rts

; X = slot: grow its box (u_) to take in b_
box_merge:
    lda u_live,x
    bne merge
    lda #1
    sta u_live,x
    lda b_x0
    sta u_x0,x
    lda b_x1
    sta u_x1,x
    lda b_y0
    sta u_y0,x
    lda b_y1
    sta u_y1,x
    rts
merge:
    lda b_x0
    cmp u_x0,x
    bcs merge_x1
    sta u_x0,x
merge_x1:
    lda u_x1,x
    cmp b_x1
    bcs merge_y0
    lda b_x1
    sta u_x1,x
merge_y0:
    lda b_y0
    cmp u_y0,x
    bcs merge_y1
    sta u_y0,x
merge_y1:
    lda u_y1,x
    cmp b_y1
    bcs merged
    lda b_y1
    sta u_y1,x
merged:
    rts

; the patches queued by the threads this frame, onto the background
draw_patches:
    lda #0
    sta t_pq
patch_loop:
    ldy t_pq
    cpy pq_n
    beq patches_done
    ldx pq_img,y
    lda img_w,x
    sta desc+0
    lda img_h,x
    sta desc+1
    lda img_lo,x
    sta desc+2
    lda img_hi,x
    sta desc+3
    lda img_st,x
    sta desc+4
    lda #0
    sta desc+5
    sta desc+6
    sta desc+7
    sta desc+8
    sta desc+9
    sta desc+14
    lda #160
    sta desc+10
    lda pq_xl,y
    sta desc+11
    lda pq_xh,y
    sta desc+12
    lda pq_y,y
    sta desc+13
    jsr blit
    inc t_pq
    jmp patch_loop
patches_done:
    rts

; --- script threads ---------------------------------------------------------
; commands: 0 HALT; 1 PATCH img, x (word), y; 2 ACTOR slot, 25 fields (the
; order of the a_ tables); 3 STOP slot; 4 FADEOUT; 5 JUMP address;
; 6 WAIT frames (word): go on that many frames later;
; 7 PALETTE track, index, period, n, n x (R, G, B): cycle an entry; 8 PALSTOP track
run_threads:
    ldx #0
thread_loop:
    lda th_on,x
    beq thread_next
    lda th_wl,x
    ora th_wh,x
    beq thread_run
    lda th_wl,x
    bne wait_lo
    dec th_wh,x
wait_lo:
    dec th_wl,x
    lda th_wl,x
    ora th_wh,x
    bne thread_next
thread_run:
    stx th_cur
    lda th_lo,x
    sta tp
    lda th_hi,x
    sta tp+1
    jsr exec
    ldx th_cur
    lda tp
    sta th_lo,x
    lda tp+1
    sta th_hi,x
thread_next:
    inx
    cpx #T
    bne thread_loop
    rts

exec:
    ldy #0
    lda (tp),y
    asl a
    tax
    lda op_table+1,x
    pha
    lda op_table,x
    pha
    rts
op_table:
.word op_halt-1, op_patch-1, op_actor-1, op_stop-1, op_fade-1, op_jump-1, op_wait-1, op_pal-1, op_palstop-1

advance:
    clc
    adc tp
    sta tp
    bcc exec
    inc tp+1
    jmp exec

op_halt:
    ldx th_cur
    lda #0
    sta th_on,x
    rts

op_wait:
    ldx th_cur
    iny
    lda (tp),y
    sta th_wl,x
    iny
    lda (tp),y
    sta th_wh,x
    lda tp
    clc
    adc #3
    sta tp
    bcc wait_done
    inc tp+1
wait_done:
    rts

op_jump:
    iny
    lda (tp),y
    pha
    iny
    lda (tp),y
    sta tp+1
    pla
    sta tp
    jmp exec

op_fade:
    lda #$ff
    sta fade_dir
    lda #0
    sta fade_tick
    lda #1
    jmp advance

; queued: drawn after the dirty actors are restored (build_film.py makes
; sure no frame queues more than PQ)
op_patch:
    ldx pq_n
    iny
    lda (tp),y
    sta pq_img,x
    iny
    lda (tp),y
    sta pq_xl,x
    iny
    lda (tp),y
    sta pq_xh,x
    iny
    lda (tp),y
    sta pq_y,x
    inc pq_n
    lda #5
    jmp advance

op_actor:
    iny
    lda (tp),y
    sta t_slot
    tax
    iny
actor_field:
    lda (tp),y
    sta a_img,x
    txa
    clc
    adc #N
    tax
    iny
    cpy #27
    bne actor_field
    ldx t_slot
    lda a_per,x
    sta a_cnt,x
    lda a_aper,x
    and #$3f
    sta a_acnt,x
    lda a_flipn,x
    sta a_fcnt,x
    lda a_pathl,x
    sta a_pl,x
    lda a_pathh,x
    sta a_ph,x
    lda #0
    sta a_alt,x
    sta a_segn,x
    lda #1
    sta a_on,x
    lda #27
    jmp advance

op_stop:
    iny
    lda (tp),y
    tax
    lda #0
    sta a_on,x
    lda #2
    jmp advance

op_pal:
    iny
    lda (tp),y
    tax
    iny
    lda (tp),y
    sta p_idx,x
    iny
    lda (tp),y
    sta p_per,x
    sta p_cnt,x
    iny
    lda (tp),y
    sta p_n,x
    lda tp
    clc
    adc #5
    sta p_lo,x
    lda tp+1
    adc #0
    sta p_hi,x
    lda #0
    sta p_step,x
    lda #1
    sta p_on,x
    jsr pal_apply
    ; length 5 + 4n (R, G, B, colour id)
    lda p_n,x
    asl a
    asl a
    clc
    adc #5
    jmp advance

op_palstop:
    iny
    lda (tp),y
    tax
    lda #0
    sta p_on,x
    lda #2
    jmp advance

; --- palette ------------------------------------------------------------------
; X = track: its current colour into pal_cur (X kept)
pal_apply:
    stx t_px
    lda p_lo,x
    sta cp
    lda p_hi,x
    sta cp+1
    lda p_step,x
    asl a
    asl a
    tay
    lda p_idx,x
    sta t_ci
    asl a
    asl a
    tax
    lda (cp),y
    sta pal_cur,x
    iny
    lda (cp),y
    sta pal_cur+1,x
    iny
    lda (cp),y
    sta pal_cur+2,x
    iny
    lda (cp),y
    ldy t_ci
    sta pal_k,y
    ; not fading: write just this entry; else the whole palette next frame
    lda fade_dir
    bne apply_later
    lda fade_level
    cmp #16
    bne apply_later
    lda #$21
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    txa
    clc
    adc #$40
    sta $d039
    lda pal_cur,x
    sta $d03b
    lda pal_cur+1,x
    sta $d03b
    lda pal_cur+2,x
    sta $d03b
    ; and its luma, phase and amplitude for composite out
    lda comp_on
    beq applied
    ldy t_ci
    ldx pal_k,y
    tya
    clc
    adc #$a0
    sta $d039
    ldy comp_y,x
    lda LUM_TAB,y
    sta $d03b
    lda t_ci
    clc
    adc #$b0
    sta $d039
    lda comp_ph,x
    sta $d03b
    lda t_ci
    clc
    adc #$c0
    sta $d039
    lda comp_am,x
    sta $d03b
applied:
    ldx t_px
    rts
apply_later:
    lda #1
    sta pal_dirty
    ldx t_px
    rts

pal_tracks:
    ldx #P-1
track_loop:
    lda p_on,x
    beq track_next
    dec p_cnt,x
    bne track_next
    lda p_per,x
    sta p_cnt,x
    inc p_step,x
    lda p_step,x
    cmp p_n,x
    bcc track_set
    lda #0
    sta p_step,x
track_set:
    jsr pal_apply
track_next:
    dex
    bpl track_loop
    rts

; one fade level every second frame; at 0 (fading out) the scene ends
fade_step:
    lda fade_dir
    beq fade_done
    inc fade_tick
    lda fade_tick
    and #1
    bne fade_done
    lda fade_level
    clc
    adc fade_dir
    sta fade_level
    lda #1
    sta pal_dirty
    lda fade_level
    beq faded_out
    cmp #16
    bne fade_done
    lda #0
    sta fade_dir
    rts
faded_out:
    lda #0
    sta fade_dir
    lda #1
    sta end_flag
fade_done:
    rts

; the palette at the fade level, through the register overlay ($40-$7F)
pal_write:
    lda pal_dirty
    bne pw_go
    rts
pw_go:
    lda #0
    sta pal_dirty
    ldx fade_level
    lda fade_lo,x
    sta fp
    lda fade_hi,x
    sta fp+1
    lda #$21
    sta $d03f
    lda #0
    sta $d035
    sta $d03a
    lda #$40
    sta $d039
    ldx #0
pal_loop:
    ldy pal_cur,x
    lda (fp),y
    sta $d03b
    inx
    cpx #64
    bne pal_loop
    ; composite out: luma ($A0-$AF), phase ($B0-) and amplitude ($C0-).
    ; Kawari 1.20 does not auto increment after these registers are
    ; written, so each one gets its own address.
    lda comp_on
    beq pal_written
    ldx #0
pw_luma:
    txa
    ora #$a0
    sta $d039
    ldy pal_k,x
    lda comp_y,y
    tay
    lda (fp),y
    tay
    lda LUM_TAB,y
    sta $d03b
    inx
    cpx #16
    bne pw_luma
    ldx #0
pw_phase:
    txa
    ora #$b0
    sta $d039
    ldy pal_k,x
    lda comp_ph,y
    sta $d03b
    inx
    cpx #16
    bne pw_phase
    ldx #0
pw_amp:
    txa
    ora #$c0
    sta $d039
    ldy pal_k,x
    lda comp_am,y
    tay
    lda (fp),y
    sta $d03b
    inx
    cpx #16
    bne pw_amp
pal_written:
    rts

; --- composite out ------------------------------------------------------------
; Only where the luma registers take a write. CAP_LO bit 4 (configurable
; luma/chroma) can't be trusted: Kawari firmware never sets it (the board
; configs define CONFIGURABLE_LUMAS, the capability bit tests
; CONFIGURABLE_LUMA). So luma 15 is changed, read back and put back.
; The luma table runs from the board's own black level up to 63:
;   LUM_TAB[y] = black + ((63 - black) * lum_g[y] + 128) >> 8
; (a black level outside 8-47 is taken as the 6569R3's $19)
comp_init:
    lda #0
    sta comp_on
    lda #$20                   ; overlay on, no auto increment
    sta $d03f
    lda #0
    sta $d03a
    lda #$af                   ; LUMA 15
    sta $d039
    lda $d03b
    sta m_a
    eor #$01
    sta m_lo
    sta $d03b
    ; a Kawari fetches the read value when the address is set, so set it
    ; again: reading straight after the write returns the old value
    lda #$af
    sta $d039
    lda $d03b
    cmp m_lo
    php
    lda m_a
    sta $d03b
    plp
    bne ci_done
    lda #$80                   ; BLACK_LEVEL
    sta $d039
    lda $d03b
    and #$3f
    cmp #8
    bcc ci_bl_default
    cmp #48
    bcc ci_bl
ci_bl_default:
    lda #$19
ci_bl:
    sta comp_bl
    lda #63
    sec
    sbc comp_bl
    sta comp_rng
    ldx #0
ci_loop:
    lda lum_g,x
    ; A * comp_rng, rounded high byte
    sta m_a
    lda #0
    ldy #8
ci_mul:
    lsr m_a
    bcc ci_skip
    clc
    adc comp_rng
ci_skip:
    ror a
    ror m_lo
    dey
    bne ci_mul
    bit m_lo
    bpl ci_round
    clc
    adc #1
ci_round:
    clc
    adc comp_bl
    sta LUM_TAB,x
    inx
    cpx #64
    bne ci_loop
    lda #1
    sta comp_on
ci_done:
    rts
comp_on: .byte 0
comp_bl: .byte 0
comp_rng: .byte 0
m_a: .byte 0
m_lo: .byte 0
t_ci: .byte 0
pal_k: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0

; --- Kawari blitter: copy desc's rectangle ------------------------------
; desc: w, h, src base (lo, hi), src stride, src x (lo, hi), src y,
;       dst base (lo, hi), dst stride, dst x (lo, hi), dst y, flags
blit:
    lda #$0f
    sta $d03f
    lda desc+0
    sta $d030
    lda desc+1
    sta $d032
    lda #0
    sta $d02f
    sta $d031
    lda desc+2
    sta $d036
    lda desc+3
    sta $d035
    lda desc+4
    sta $d03d
    lda desc+5
    sta $d039
    lda desc+6
    sta $d03a
    lda desc+7
    sta $d03c
    lda #$20
    sta $d03b
    lda desc+8
    sta $d036
    lda desc+9
    sta $d035
    lda desc+10
    sta $d03d
    lda desc+11
    sta $d039
    lda desc+12
    sta $d03a
    lda desc+13
    sta $d03c
    lda desc+14
    sta $d02f
    lda #$40
    sta $d03b
blit_wait:
    lda $d03d
    bne blit_wait
    rts

; --- loading ---------------------------------------------------------------
; packed stream from ROM to video RAM at dst, len bytes
; (high bit = run of count+1 copies of the next byte, else count+1 literals)
unpack:
    lda #$01
    sta $d03f
    lda #0
    sta $d035
    sta $d036
    lda dst
    sta $d039
    lda dst+1
    sta $d03a
packet:
    lda len
    ora len+1
    beq unpack_done
    jsr read_byte
    tax
    and #$7f
    clc
    adc #1
    sta left
    lda len
    sec
    sbc left
    sta len
    lda len+1
    sbc #0
    sta len+1
    txa
    bmi run
literal:
    jsr read_byte
    sta $d03b
    dec left
    bne literal
    jmp packet
run:
    jsr read_byte
    ldx left
run_loop:
    sta $d03b
    dex
    bne run_loop
    jmp packet
unpack_done:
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

; the fade table: for each level 0-16, the 64 palette values (0-63) scaled
; by level/16, rounded: (v * level + 8) / 16. Made once, at start-up.
make_fade:
    lda #<FADE_TAB
    sta fp
    lda #>FADE_TAB
    sta fp+1
    ldx #0
mf_level:
    stx mf_l
    lda #8
    sta mf_acc
    lda #0
    sta mf_acc+1
    tay
mf_value:
    ; (acc >> 4): acc is at most 63 * 16 + 8, so 10 bits
    lda mf_acc+1
    asl a
    asl a
    asl a
    asl a
    sta mf_t
    lda mf_acc
    lsr a
    lsr a
    lsr a
    lsr a
    ora mf_t
    sta (fp),y
    lda mf_acc
    clc
    adc mf_l
    sta mf_acc
    lda mf_acc+1
    adc #0
    sta mf_acc+1
    iny
    cpy #64
    bne mf_value
    lda fp
    clc
    adc #64
    sta fp
    lda fp+1
    adc #0
    sta fp+1
    inx
    cpx #17
    bne mf_level
    rts
mf_l: .byte 0
mf_t: .byte 0
mf_acc: .word 0

magic:
.text "VIC2"
scene: .byte 0
frame: .byte 0
music_on: .byte 0
end_flag: .byte 0
dst: .word 0
len: .word 0
frame_count: .word 0
fade_level: .byte 0
fade_dir: .byte 0
fade_tick: .byte 0
pal_dirty: .byte 0
desc: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
t_ll: .byte 0
t_lh: .byte 0
t_rl: .byte 0
t_rh: .byte 0
t_w: .byte 0
t_h: .byte 0
t_t: .byte 0
t_b: .byte 0
t_slot: .byte 0
t_img: .byte 0
t_px: .byte 0
th_cur: .byte 0
sbuf_hi: .byte $c4,$ca,$d0,$d6,$dc,$e2,$e8,$ee,$f4,$fa
th_on: .byte 0,0,0,0,0,0
th_lo: .byte 0,0,0,0,0,0
th_hi: .byte 0,0,0,0,0,0
th_wl: .byte 0,0,0,0,0,0
th_wh: .byte 0,0,0,0,0,0
p_on: .byte 0,0,0,0,0,0,0,0
p_idx: .byte 0,0,0,0,0,0,0,0
p_per: .byte 0,0,0,0,0,0,0,0
p_n: .byte 0,0,0,0,0,0,0,0
p_lo: .byte 0,0,0,0,0,0,0,0
p_hi: .byte 0,0,0,0,0,0,0,0
p_cnt: .byte 0,0,0,0,0,0,0,0
p_step: .byte 0,0,0,0,0,0,0,0
; actor fields, in script order (each table N bytes, consecutive)
a_img: .byte 0,0,0,0,0,0,0,0,0,0
a_img2: .byte 0,0,0,0,0,0,0,0,0,0
a_aper: .byte 0,0,0,0,0,0,0,0,0,0
a_xl: .byte 0,0,0,0,0,0,0,0,0,0
a_xh: .byte 0,0,0,0,0,0,0,0,0,0
a_y: .byte 0,0,0,0,0,0,0,0,0,0
a_vx: .byte 0,0,0,0,0,0,0,0,0,0
a_vy: .byte 0,0,0,0,0,0,0,0,0,0
a_per: .byte 0,0,0,0,0,0,0,0,0,0
a_flipn: .byte 0,0,0,0,0,0,0,0,0,0
a_flipm: .byte 0,0,0,0,0,0,0,0,0,0
a_endl: .byte 0,0,0,0,0,0,0,0,0,0
a_endh: .byte 0,0,0,0,0,0,0,0,0,0
a_endm: .byte 0,0,0,0,0,0,0,0,0,0
a_wrap: .byte 0,0,0,0,0,0,0,0,0,0
a_top: .byte 0,0,0,0,0,0,0,0,0,0
a_wrapm: .byte 0,0,0,0,0,0,0,0,0,0
a_pathl: .byte 0,0,0,0,0,0,0,0,0,0
a_pathh: .byte 0,0,0,0,0,0,0,0,0,0
a_cx0l: .byte 0,0,0,0,0,0,0,0,0,0
a_cx0h: .byte 0,0,0,0,0,0,0,0,0,0
a_cx1l: .byte 0,0,0,0,0,0,0,0,0,0
a_cx1h: .byte 0,0,0,0,0,0,0,0,0,0
a_cy0: .byte 0,0,0,0,0,0,0,0,0,0
a_cy1: .byte 0,0,0,0,0,0,0,0,0,0
; actor state
a_on: .byte 0,0,0,0,0,0,0,0,0,0
a_cnt: .byte 0,0,0,0,0,0,0,0,0,0
a_acnt: .byte 0,0,0,0,0,0,0,0,0,0
a_alt: .byte 0,0,0,0,0,0,0,0,0,0
a_fcnt: .byte 0,0,0,0,0,0,0,0,0,0
a_segn: .byte 0,0,0,0,0,0,0,0,0,0
a_pl: .byte 0,0,0,0,0,0,0,0,0,0
a_ph: .byte 0,0,0,0,0,0,0,0,0,0
d_on: .byte 0,0,0,0,0,0,0,0,0,0
d_xl: .byte 0,0,0,0,0,0,0,0,0,0
d_xh: .byte 0,0,0,0,0,0,0,0,0,0
d_y: .byte 0,0,0,0,0,0,0,0,0,0
d_w: .byte 0,0,0,0,0,0,0,0,0,0
d_h: .byte 0,0,0,0,0,0,0,0,0,0
d_img: .byte 0,0,0,0,0,0,0,0,0,0
d_sx: .byte 0,0,0,0,0,0,0,0,0,0
d_sy: .byte 0,0,0,0,0,0,0,0,0,0
; this frame's placement
n_on: .byte 0,0,0,0,0,0,0,0,0,0
n_xl: .byte 0,0,0,0,0,0,0,0,0,0
n_xh: .byte 0,0,0,0,0,0,0,0,0,0
n_y: .byte 0,0,0,0,0,0,0,0,0,0
n_w: .byte 0,0,0,0,0,0,0,0,0,0
n_h: .byte 0,0,0,0,0,0,0,0,0,0
n_img: .byte 0,0,0,0,0,0,0,0,0,0
n_sx: .byte 0,0,0,0,0,0,0,0,0,0
n_sy: .byte 0,0,0,0,0,0,0,0,0,0
d_bx0: .byte 0,0,0,0,0,0,0,0,0,0
d_bx1: .byte 0,0,0,0,0,0,0,0,0,0
d_by0: .byte 0,0,0,0,0,0,0,0,0,0
d_by1: .byte 0,0,0,0,0,0,0,0,0,0
n_bx0: .byte 0,0,0,0,0,0,0,0,0,0
n_bx1: .byte 0,0,0,0,0,0,0,0,0,0
n_by0: .byte 0,0,0,0,0,0,0,0,0,0
n_by1: .byte 0,0,0,0,0,0,0,0,0,0
p_bx0: .byte 0
p_bx1: .byte 0
p_by0: .byte 0
p_by1: .byte 0
t_x: .byte 0
dirty: .byte 0,0,0,0,0,0,0,0,0,0
done: .byte 0,0,0,0,0,0,0,0,0,0
u_live: .byte 0,0,0,0,0,0,0,0,0,0
u_x0: .byte 0,0,0,0,0,0,0,0,0,0
u_x1: .byte 0,0,0,0,0,0,0,0,0,0
u_y0: .byte 0,0,0,0,0,0,0,0,0,0
u_y1: .byte 0,0,0,0,0,0,0,0,0,0
b_xl: .byte 0
b_xh: .byte 0
b_y: .byte 0
b_w: .byte 0
b_h: .byte 0
b_x0: .byte 0
b_x1: .byte 0
b_y0: .byte 0
b_y1: .byte 0
t_bl: .byte 0
t_bh: .byte 0
t_pq: .byte 0
t_changed: .byte 0
pq_n: .byte 0
pq_img: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
pq_xl: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
pq_xh: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
pq_y: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
pal_cur: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
.byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0

.include "music/player.asm"
.include "build/songs.asm"
.include "build/film-data.asm"
