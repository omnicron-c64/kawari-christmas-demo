from pathlib import Path
import importlib.util
import json
import struct
import sys
from assemble import assemble
from art import PALETTE, generate
from formats import cartridge_image, disk_image

ROOT=Path(__file__).resolve().parents[1]


def compress(data):
    """Packet high bit=run; low 7 bits=count-1. Literals otherwise."""
    out=bytearray()
    i=0
    while i<len(data):
        run=1
        while i+run<len(data) and run<128 and data[i+run]==data[i]:
            run+=1
        if run>=3:
            out+=bytes([0x80|run-1,data[i]])
            i+=run
        else:
            start=i
            i+=1
            while i<len(data) and i-start<128:
                if i+2<len(data) and data[i]==data[i+1]==data[i+2]:
                    break
                i+=1
            out.append(i-start-1)
            out+=data[start:i]
    return bytes(out)


def byte_table(name,values):
    return name+':\n.byte '+','.join(f'${v:02x}' for v in values)+'\n'


def descriptor(name,w,h,src,stride,sx,sy,dx,dy,flags=0):
    return name+':\n.byte '+','.join(str(v) for v in [w,h,src&255,src>>8,stride,sx&255,sx>>8,sy,0,0,160,dx&255,dx>>8,dy,flags])+'\n'


def main():
    for folder in ('assets','build','music','src','tools','docs'):
        (ROOT/folder).mkdir(exist_ok=True)
    vram,atlas,end=generate(ROOT)
    compressed=compress(vram)
    (ROOT/'assets'/'vram.rle').write_bytes(compressed)
    source='; Generated asset addresses and blit descriptors. Rebuild to update.\n'
    source+=f'TRACK_SAVED = ${atlas["track"][0]:04x}\nTRACK_SCREEN = {162*160}\nTRACK_BYTES = {160*22}\n'
    source+=byte_table('fire_lo',[p&255 for p in atlas['fire']])
    source+=byte_table('fire_hi',[p>>8 for p in atlas['fire']])
    source+=byte_table('snow_lo',[p&255 for p in atlas['snow']])
    source+=byte_table('snow_hi',[p>>8 for p in atlas['snow']])
    source+=descriptor('fire_desc',56,36,atlas['fire'][0],28,0,0,38,98)
    source+=descriptor('snow_desc',72,72,atlas['snow'][0],36,0,0,126,42)
    source+=descriptor('track_desc',178,22,atlas['track'][0],160,126,0,126,162)
    source+=descriptor('train_desc',44,18,atlas['train'][0],22,0,0,126,162,8)
    rgb=[]
    for color in PALETTE:
        rgb += [round(v*63/255) for v in color]+[0]
    source+='palette:\n'
    for i in range(0,64,16):
        source+='.byte '+','.join(str(v) for v in rgb[i:i+16])+'\n'
    source+='bulb_palette:\n.byte 63,59,42,0,59,43,20,0,41,49,49,0,63,54,33,0\n'
    (ROOT/'assets'/'generated.asm').write_text(source)
    spec=importlib.util.spec_from_file_location('score',ROOT/'music'/'score.py')
    score_module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(score_module)
    score=score_module.generate(ROOT)
    start,program,symbols=assemble(ROOT/'src'/'main.asm',ROOT)
    assert start+len(program)<0xa000, 'Prototype must load below BASIC ROM'
    prg=struct.pack('<H',start)+program
    (ROOT/'build'/'christmas-pal.prg').write_bytes(prg)
    # Standard PSID v2NG: the same assembled music code can be auditioned alone.
    sid_header=b'PSID'+struct.pack('>HHHHHHHI',2,124,start,symbols['music_init'],symbols['music_tick'],1,1,0)
    sid_header+=b'O Christmas Tree - Kawari'.ljust(32,b'\0')
    sid_header+=b'Kawari Christmas Demo'.ljust(32,b'\0')
    sid_header+=b'2026 original arrangement'.ljust(32,b'\0')
    sid_header+=struct.pack('>HBBBB',0x34,0,0,0,0)
    assert len(sid_header)==124
    (ROOT/'build'/'o-christmas-tree.sid').write_bytes(sid_header+program[:symbols['asset_stream']-start])
    (ROOT/'build'/'christmas-pal.d64').write_bytes(disk_image(prg))
    pages=(len(program)+255)//256
    wrapper=ROOT/'build'/'cart-loader-build.asm'
    wrapper.write_text(f'PROGRAM_START = ${start:04x}\nPROGRAM_PAGES = {pages}\n.include "src/cart-loader.asm"\n')
    _,loader,_=assemble(wrapper,ROOT)
    assert len(loader)<256
    (ROOT/'build'/'cart-loader.bin').write_bytes(loader)
    wrapper=ROOT/'build'/'cartridge-build.asm'
    wrapper.write_text(f'LOADER_SIZE = {len(loader)}\n.include "src/cartridge.asm"\n')
    _,boot,_=assemble(wrapper,ROOT)
    crt=cartridge_image(boot,program.ljust(pages*256,b'\0'))
    (ROOT/'build'/'christmas-magicdesk.crt').write_bytes(crt)
    (ROOT/'build'/'symbols.json').write_text(json.dumps(symbols,indent=2,sort_keys=True)+'\n')
    (ROOT/'build'/'christmas.vs').write_text('\n'.join(f'al C:{v:04x} .{k}' for k,v in sorted(symbols.items()) if v>=0x0800)+'\n')
    manifest={'name':'Christmas Comes to Commodore','stage':'living-room prototype 0.1',
              'target':'PAL / Kawari 1.19 / Magic Desk', 'prg_load':start,'entry':0x0810,
              'prg_bytes':len(prg),'program_end':start+len(program),'compressed_vram_bytes':len(compressed),
              'vram_atlas_end':end,'atlas':atlas,'music_seconds':score['nominal_seconds'],
              'crt_bytes':len(crt),'d64_bytes':174848,
              'hardware_tested':False,'kawari_vice_tested':False}
    (ROOT/'build'/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'Built PRG ({len(prg):,} bytes), D64, Magic Desk CRT ({len(crt):,} bytes).')
    print(f'VRAM stream {len(compressed):,} bytes; atlas ends ${end:04x}; SID loop {score["nominal_seconds"]:.2f}s.')


if __name__=='__main__':
    main()
