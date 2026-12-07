; Multi-song three-voice SID player for the Christmas film (music/songs.py).
; The including file defines mptr (2 zero-page bytes, used only inside a
; call; the player keeps its own position in m_ptr) and includes the
; generated tables (build/songs.asm) somewhere after this file.
;
;   music_init  A = song number. Finds out which SID this is (m_sid: 1 =
;               6581, 0 = 8580), silences it and starts the song.
;   music_tick  once per frame (50 Hz).
;
; Each note plays an instrument (see music/songs.py): every frame the
; player steps the instrument's wave program (waveform and pitch offset,
; for attack transients and one-voice chords), sweeps its pulse width,
; runs its vibrato, and lowers the filter cutoff after a filtered note.
; Two frames before a voice's next note its gate drops (and, with hard
; restart, its envelope is cleared), so every note starts cleanly.
;
; For the film: music_cue counts melody notes, music_bar and music_beat
; count downbeats and beats, music_loops counts passes through the song.

music_init:
    sta m_song
    jsr sid_detect
    ldx #24
    lda #0
mi_clear:
    sta $d400,x
    dex
    bpl mi_clear
    ldx #0
mi_state:
    sta v_inst,x
    inx
    cpx #v_end-v_inst
    bne mi_state
    sta m_cut
    sta m_fdec
    sta m_fmin
    lda m_song
    asl a
    adc m_song
    sta m_s3
    ldy m_song
    lda song_frs,y
    sta $d417
    lda song_fmode,y
    sta $d418
    lda song_fon,y
    sta m_fon
    lda song_speed,y
    sta m_speed
    lda song_beat,y
    sta m_beatlen
    lda song_bar,y
    sta m_barlen
    lda song_bar0,y
    sta m_ubar
    lda song_beat0,y
    sta m_ubeat
    lda song_lo,y
    sta m_ptr
    lda song_hi,y
    sta m_ptr+1
    lda #0
    sta m_wait
    sta music_cue
    sta music_bar
    sta music_beat
    sta music_loops
    lda #1
    sta m_ticks
    rts

; Which SID: voice 3 held at frequency $ffff by the test bit, then started
; as a sawtooth; reading oscillator 3 at once gives 3 on a 6581 and 2 on an
; 8580. Anything else means the VIC stole cycles in between: try again (up
; to 8 times; then assume an 8580). m_sid = 1 for a 6581, and m_fofs picks
; that chip's filter settings (the second half of the i_flt tables).
sid_detect:
    ldx #8
sd_try:
    lda #$ff
    sta $d412
    sta $d40e
    sta $d40f
    lda #$20
    sta $d412
    ldy $d41b
    tya
    and #$fe
    cmp #2
    beq sd_got
    dex
    bne sd_try
    ldy #2                  ; no clean reading: assume an 8580
sd_got:
    tya
    and #1
    sta m_sid
    beq sd_set              ; 8580: the first half of the tables
    lda #INST_COUNT
sd_set:
    sta m_fofs
    rts

music_tick:
    dec m_ticks
    bne mt_hr
    jsr m_step
    jmp mt_voices
mt_hr:
    lda m_ticks
    cmp #2
    bne mt_voices
    jsr m_hr
mt_voices:
    ldx #0
    jsr v_frame
    ldx #7
    jsr v_frame
    ldx #14
    jsr v_frame
    ; filter cutoff falls towards the floor
    lda m_fon
    beq mt_done
    lda m_cut
    sec
    sbc m_fdec
    bcc mt_floor
    cmp m_fmin
    bcs mt_cut
mt_floor:
    lda m_fmin
mt_cut:
    sta m_cut
    sta $d416
mt_done:
    rts

; the stream row at m_ptr into mptr (at the end marker: the loop point,
; and Z set)
m_row:
    lda m_ptr
    sta mptr
    lda m_ptr+1
    sta mptr+1
    ldy #0
    lda (mptr),y
    cmp #255
    bne mr_done
    ldy m_song
    lda song_lplo,y
    sta mptr
    lda song_lphi,y
    sta mptr+1
    lda #0                  ; Z set: the song wrapped
mr_done:
    rts

; two frames before a step: drop the gate of every voice that gets a new
; note (and clear its envelope if its instrument wants a hard restart)
m_hr:
    lda m_wait
    bne mh_done             ; the next step is an empty one
    jsr m_row
    ldy #0
    lda (mptr),y
    sta m_flags
    iny
    ldx #0
mh_voice:
    lsr m_flags
    bcc mh_next
    lda (mptr),y
    iny
    cmp #255
    beq mh_next
    lda #0
    sta v_gate,x
    sty m_yi
    ldy v_inst,x
    lda i_hr,y
    beq mh_keep
    lda #0
    sta $d405,x
    sta $d406,x
mh_keep:
    ldy m_yi
mh_next:
    txa
    clc
    adc #7
    tax
    cpx #21
    bne mh_voice
mh_done:
    rts

; The stream is rows: a flag byte (bits 0-2: which voices have a byte
; following, voice 1 first; bits 3-7: how many empty steps follow the
; row), then those bytes. 255 ends the song.
m_step:
    lda m_speed
    sta m_ticks
    lda m_wait
    beq ms_row
    dec m_wait
    jmp ms_count
ms_row:
    jsr m_row
    bne ms_play
    inc music_loops
ms_play:
    ldy #0
    lda (mptr),y
    sta m_flags
    lsr a
    lsr a
    lsr a
    sta m_wait
    lda #1
    sta m_yi
    lda #0
    sta m_col
    tax
ms_voice:
    lsr m_flags
    bcc ms_next
    ldy m_yi
    lda (mptr),y
    inc m_yi
    jsr m_voice
ms_next:
    txa
    clc
    adc #7
    tax
    inc m_col
    lda m_col
    cmp #3
    bne ms_voice
    lda mptr
    clc
    adc m_yi
    sta m_ptr
    lda mptr+1
    adc #0
    sta m_ptr+1
ms_count:
    ; downbeats and beats
    lda m_ubar
    bne ms_bar
    inc music_bar
    lda m_barlen
    sta m_ubar
ms_bar:
    dec m_ubar
    lda m_ubeat
    bne ms_beat
    inc music_beat
    lda m_beatlen
    sta m_ubeat
ms_beat:
    dec m_ubeat
    rts

; A = the voice's stream byte (not 0), X = SID voice offset (0, 7, 14),
; m_col = voice number (0-2)
m_voice:
    cmp #255
    bne mv_note
    lda #0
    sta v_gate,x
    rts
mv_note:
    cmp #16
    bcs mv_pitched
    sta v_inst,x
    lda #0
    sta v_note,x
    jmp mv_start
mv_pitched:
    pha
    and #$7f
    sta v_note,x
    lda m_s3
    clc
    adc m_col
    tay
    pla
    bmi mv_alt
    lda song_ia,y
    jmp mv_set
mv_alt:
    lda song_ib,y
mv_set:
    sta v_inst,x
mv_start:
    ldy v_inst,x
    lda i_ad,y
    sta $d405,x
    lda i_sr,y
    sta $d406,x
    lda i_wt,y
    sta v_wpos,x
    lda i_pwl,y
    sta v_pwl,x
    lda i_pwh,y
    sta v_pwh,x
    lda #0
    sta v_pwd,x
    sta v_vdir,x
    sta v_val,x
    sta v_vah,x
    lda #1
    sta v_gate,x
    lda i_vdel,y
    sta v_vdl,x
    beq mv_novib
    ; vibrato: half a period up first, so it swings around the note;
    ; depth = the note's frequency >> shift
    lda i_vsp,y
    clc
    adc #1
    lsr a
    sta v_vct,x
    lda i_vsh,y
    sta m_t2
    ldy v_note,x
    lda freq_lo,y
    sta m_t
    lda freq_hi,y
mv_shift:
    lsr a
    ror m_t
    dec m_t2
    bne mv_shift
    sta v_dph,x
    lda m_t
    sta v_dpl,x
    ldy v_inst,x
mv_novib:
    tya                     ; this SID's filter settings
    clc
    adc m_fofs
    tay
    lda i_flt,y
    beq mv_cue
    sta m_cut
    lda i_fdec,y
    sta m_fdec
    lda i_fmin,y
    sta m_fmin
mv_cue:
    cpx #0
    bne mv_done
    inc music_cue
mv_done:
    rts

; X = SID voice offset: one frame of the voice's instrument
v_frame:
    ldy v_wpos,x
vf_read:
    lda wt_wave,y
    cmp #$ff
    bne vf_wave
    lda wt_note,y
    tay
    jmp vf_read
vf_wave:
    ora v_gate,x
    sta $d404,x
    tya
    sta v_wpos,x
    inc v_wpos,x
    lda wt_note,y
    bmi vf_abs
    clc
    adc v_note,x
    tay
    lda freq_lo,y
    clc
    adc v_val,x
    sta $d400,x
    lda freq_hi,y
    adc v_vah,x
    sta $d401,x
    jmp vf_pulse
vf_abs:
    and #$7f
    tay
    lda freq_lo,y
    sta $d400,x
    lda freq_hi,y
    sta $d401,x
vf_pulse:
    ldy v_inst,x
    lda i_pws,y
    beq vf_pwout
    lda v_pwd,x
    bne vf_pwdown
    lda v_pwl,x
    clc
    adc i_pws,y
    sta v_pwl,x
    lda v_pwh,x
    adc #0
    sta v_pwh,x
    cmp i_pwhi,y
    bcc vf_pwout
    inc v_pwd,x
    jmp vf_pwout
vf_pwdown:
    lda v_pwl,x
    sec
    sbc i_pws,y
    sta v_pwl,x
    lda v_pwh,x
    sbc #0
    sta v_pwh,x
    cmp i_pwlo,y
    bcs vf_pwout
    dec v_pwd,x
vf_pwout:
    lda v_pwl,x
    sta $d402,x
    lda v_pwh,x
    sta $d403,x
    lda i_vdel,y
    beq vf_done
    lda v_vdl,x
    beq vf_vrun
    dec v_vdl,x
vf_done:
    rts
vf_vrun:
    lda v_vdir,x
    bne vf_vdown
    lda v_val,x
    clc
    adc v_dpl,x
    sta v_val,x
    lda v_vah,x
    adc v_dph,x
    sta v_vah,x
    jmp vf_vcount
vf_vdown:
    lda v_val,x
    sec
    sbc v_dpl,x
    sta v_val,x
    lda v_vah,x
    sbc v_dph,x
    sta v_vah,x
vf_vcount:
    dec v_vct,x
    bne vf_done
    lda i_vsp,y
    sta v_vct,x
    lda v_vdir,x
    eor #1
    sta v_vdir,x
    rts

music_cue: .byte 0
music_bar: .byte 0
music_beat: .byte 0
music_loops: .byte 0
m_song: .byte 0
m_s3: .byte 0
m_speed: .byte 0
m_ticks: .byte 0
m_beatlen: .byte 0
m_barlen: .byte 0
m_ubar: .byte 0
m_ubeat: .byte 0
m_ptr: .word 0
m_col: .byte 0
m_sid: .byte 0
m_fofs: .byte 0
m_wait: .byte 0
m_flags: .byte 0
m_yi: .byte 0
m_t: .byte 0
m_t2: .byte 0
m_fon: .byte 0
m_cut: .byte 0
m_fdec: .byte 0
m_fmin: .byte 0
; per voice, indexed by the SID voice offset (0, 7, 14)
v_inst: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_note: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_wpos: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_gate: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_pwl: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_pwh: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_pwd: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_vdl: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_vct: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_vdir: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_val: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_vah: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_dpl: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_dph: .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
v_end:
