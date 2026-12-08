"""Execute assembled 6502 code and verify media containers locally.

This is a focused register model, not a substitute for Kawari VICE or hardware.
It catches upload corruption, descriptor mistakes, SID timing, and cartridge
bank-switch errors before testing the same artifacts in the full emulator.
"""
from pathlib import Path
import json
import struct
from py65.devices.mpu6502 import MPU

ROOT=Path(__file__).resolve().parents[1]


class Memory:
    def __init__(self, banks=None, kawari=True):
        self.ram=bytearray(65536)
        self.vram=bytearray(65536)
        self.overlay=bytearray(256)
        self.overlay[0x83]=1
        self.overlay[0x84]=19
        self.overlay[0x87]=0x89
        self.banks=banks
        self.bank=0
        self.cart=banks is not None
        self.kawari=kawari
        self.unlocked=False
        self.magic=[]
        self.blits=0
        self.dmas=0
        # blit timing: the CPU waits for each blit, which outputs 4 bytes a
        # cycle (VICE-Kawari: 32 blitter steps a cycle, 8 per output byte).
        # clock() gives the CPU cycle count; blit_extra adds the waits;
        # blit_log gets (start, end, first row, rows) for blits to the screen.
        self.clock=None
        self.blit_extra=0
        self.blit_log=[]
        self.palette_writes=0
        self.sid_writes=[]
        # A real Kawari fetches a port's read value when its address is set
        # (or after an auto increment), not when $D03B is read. Writing the
        # register at an unchanged address (no auto increment) leaves the
        # fetched value stale: the next read returns what was there before
        # the write. Modelled for the register overlay.
        self.stale=[None,None]

    def address(self,p):
        r=self.ram
        return (r[0xd039+3*p]|r[0xd03a+3*p]<<8)+r[0xd035+p] & 65535

    def advance(self,p):
        r=self.ram
        op=(r[0xd03f]>>(p*2))&3
        if op in (1,2):
            a=((r[0xd039+3*p]|r[0xd03a+3*p]<<8)+(1 if op==1 else -1))&65535
            r[0xd039+3*p]=a&255
            r[0xd03a+3*p]=a>>8
            self.stale[p]=None

    def __getitem__(self,a):
        if isinstance(a,slice):
            return [self[i] for i in range(a.start,a.stop,a.step or 1)]
        port=(self.ram[1]&self.ram[0]) | (~self.ram[0]&255)
        if self.cart and port&3==3 and 0x8000<=a<0xa000:
            return self.banks[self.bank][a-0x8000]
        if 0xd02f<=a<=0xd03f and not self.unlocked:
            return 255
        if a in (0xd03b,0xd03e) and self.unlocked:
            p=0 if a==0xd03b else 1
            addr=self.address(p)
            value=self.overlay[addr] if self.ram[0xd03f]&0x20 and addr<256 else self.vram[addr]
            if self.stale[p] is not None:
                value=self.stale[p]
            self.advance(p)
            return value
        return self.ram[a]

    def __setitem__(self,a,value):
        if isinstance(a,slice):
            self.ram[a]=bytes(value)
            return
        value&=255
        if a==0xde00:
            self.bank=value&127
            self.cart=self.banks is not None and not value&128
        if a==0xd03f:
            self.magic=(self.magic+[value])[-4:]
            if self.magic==list(b'VIC2') and self.kawari:
                self.unlocked=True
                self.ram[a]=0
                return
            if value&128:
                self.unlocked=False
        if 0xd400<=a<=0xd418:
            self.sid_writes.append((a,value))
        if a in (0xd035,0xd039,0xd03a):
            self.stale[0]=None
        elif a in (0xd036,0xd03c,0xd03d):
            self.stale[1]=None
        if a==0xd03b and self.unlocked:
            r=self.ram
            if r[0xd03f]&15==15:
                if value==1:
                    dst=r[0xd039]|r[0xd03a]<<8
                    src=r[0xd03c]|r[0xd03d]<<8
                    n=r[0xd035]|r[0xd036]<<8
                    self.vram[dst:dst+n]=self.vram[src:src+n]
                    r[0xd035]=r[0xd036]=0
                    self.dmas+=1
                elif value==32:
                    self.src=(r[0xd02f]<<8|r[0xd030],r[0xd031]<<8|r[0xd032],
                              r[0xd035]<<8|r[0xd036],r[0xd03d],r[0xd039]|r[0xd03a]<<8,r[0xd03c])
                elif value==64:
                    w,h,base,stride,x,y=self.src
                    dst=r[0xd035]<<8|r[0xd036]
                    ds=r[0xd03d]
                    dx=r[0xd039]|r[0xd03a]<<8
                    dy=r[0xd03c]
                    flags=r[0xd02f]
                    assert dx+w<=320 and dy+h<=200
                    for yy in range(h):
                        for xx in range(w):
                            sa=base+(y+yy)*stride+(x+xx)//2
                            assert 0<=sa<65536
                            color=(self.vram[sa]>>(0 if (x+xx)&1 else 4))&15
                            if flags&8 and color==flags>>4:
                                continue
                            da=dst+(dy+yy)*ds+(dx+xx)//2
                            shift=0 if (dx+xx)&1 else 4
                            self.vram[da]=(self.vram[da]&~(15<<shift))|color<<shift
                    r[0xd03d]=0
                    self.blits+=1
                    if self.clock is not None:
                        cost=(h*((dx&1)+w+1)//2+3)//4+4
                        start=self.clock()+self.blit_extra
                        self.blit_extra+=cost
                        if dst==0:
                            self.blit_log.append((start,start+cost,dy,h))
                else:
                    raise AssertionError(f'Unexpected DMA op {value}')
            else:
                addr=self.address(0)
                # A real Kawari 1.20 (MAINLH, kawari-info on a reporter's board)
                # does not auto increment after a write to the composite
                # luma/phase/amplitude registers ($A0-$CF): each one needs
                # its own address.
                comp=r[0xd03f]&32 and 0xa0<=addr<0xd0
                if r[0xd03f]&32 and addr<256:
                    assert not r[0xd03f]&64, 'Palette persistence unexpectedly enabled'
                    if (r[0xd03f]&3 in (0,3) or comp) and self.stale[0] is None:
                        self.stale[0]=self.overlay[addr]
                    self.overlay[addr]=value
                    self.palette_writes+=1
                else:
                    self.vram[addr]=value
                if not comp:
                    self.advance(0)
        self.ram[a]=value


def until(cpu, predicate, budget=1500000):
    for _ in range(budget):
        if predicate():
            return
        opcode=cpu.memory[cpu.pc]
        assert cpu.disassemble[opcode][0]!='???', f'Illegal opcode ${opcode:02x} at ${cpu.pc:04x}'
        cpu.step()
    raise AssertionError(f'Execution budget exceeded, PC=${cpu.pc:04x}')


def call(cpu,address):
    cpu.memory.ram[0x0200:0x0204]=bytes([0x20,address&255,address>>8,0xea])
    cpu.pc=0x0200
    until(cpu,lambda:cpu.pc==0x0203,10000)


def read_disk(image):
    sectors=[0]+[21]*17+[19]*7+[18]*6+[17]*5
    def offset(t,s):
        assert 1<=t<=35 and 0<=s<sectors[t]
        return (sum(sectors[1:t])+s)*256
    p=offset(18,1)
    assert image[p+2]==0x82
    t,s=image[p+3:p+5]
    result=bytearray()
    visited={(18,0),(18,1)}
    while t:
        assert (t,s) not in visited
        visited.add((t,s))
        p=offset(t,s)
        nt,ns=image[p:p+2]
        result+=image[p+2:p+256] if nt else image[p+2:p+1+ns]
        t,s=nt,ns
    for t in range(1,36):
        p=offset(18,0)+4*t
        free=[s for s in range(sectors[t]) if (t,s) not in visited]
        assert image[p]==len(free)
        for s in range(sectors[t]):
            assert bool(image[p+1+s//8] & (1<<(s%8))) == (s in free)
    return bytes(result)


def main():
    build=ROOT/'build'
    symbols=json.loads((build/'symbols.json').read_text())
    manifest=json.loads((build/'manifest.json').read_text())
    score=json.loads((ROOT/'music'/'score.json').read_text())
    prg=(build/'christmas-pal.prg').read_bytes()
    start=int.from_bytes(prg[:2],'little')
    assert start==0x0801
    assert prg[2:14]==bytes([0x0b,8,10,0,0x9e])+b'2064'+bytes(3)
    disk=(build/'christmas-pal.d64').read_bytes()
    assert len(disk)==174848
    assert read_disk(disk)==prg
    print('PASS: D64 chains, BAM, directory, exact PRG payload and BASIC entry')
    crt=(build/'christmas-magicdesk.crt').read_bytes()
    assert crt[:16]==b'C64 CARTRIDGE   '
    assert struct.unpack_from('>IHHBB',crt,16)==(64,0x0100,19,0,1)
    banks=[]
    pos=64
    while pos<len(crt):
        assert crt[pos:pos+4]==b'CHIP'
        length,kind,bank,address,size=struct.unpack_from('>IHHHH',crt,pos+4)
        assert (length,kind,bank,address,size)==(8208,0,len(banks),0x8000,8192)
        banks.append(crt[pos+16:pos+length])
        pos+=length
    assert not len(banks)&(len(banks)-1)
    mem=Memory(banks)
    cpu=MPU(memory=mem,pc=int.from_bytes(banks[0][:2],'little'))
    until(cpu,lambda:cpu.pc==0x0810)
    assert not mem.cart
    assert mem.ram[start:start+len(prg)-2]==prg[2:]
    print(f'PASS: Magic Desk cold start, {len(banks)} ROM banks, full RAM copy and cartridge disable')
    until(cpu,lambda:cpu.pc==symbols['main_loop'])
    expected=bytearray((ROOT/'assets'/'vram.bin').read_bytes())
    saved=manifest['atlas']['track'][0]
    expected[saved:saved+3520]=expected[25920:25920+3520]
    assert mem.vram==expected, '6502 decompressor or DMA copy corrupted VRAM'
    assert mem.dmas==1 and mem.palette_writes==64
    assert mem.ram[0xd037]==0x50
    print('PASS: assembled 6502 VRAM decompression, DMA direction, palette and hires setup')
    # Advance two complete score loops using the actual SID driver.
    cue=mem.ram[symbols['music_cue']]
    attacks=0
    for i in range(score['units']*score['frames_per_unit']*2):
        call(cpu,symbols['music_tick'])
        attacks+=mem.ram[symbols['music_cue']]!=cue
        cue=mem.ram[symbols['music_cue']]
    assert attacks==2*sum(0<n<255 for n in score['melody'])
    assert mem.ram[symbols['song_pos']]==0
    assert all(any(a==reg and value&1 for a,value in mem.sid_writes) for reg in (0xd404,0xd40b,0xd412))
    print(f'PASS: two complete music loops, {attacks} lead attacks, all three SID voices')
    # Exercise every animation phase and train low-byte wrap repeatedly.
    for frame in range(4,801,4):
        mem.ram[symbols['frame']]=frame&255
        call(cpu,symbols['animate'])
        x=mem.ram[symbols['train_desc']+11]|mem.ram[symbols['train_desc']+12]<<8
        assert 126<=x<=258
    assert mem.blits==700
    assert mem.vram[32000:]==expected[32000:], 'Animation corrupted the atlas'
    regions=[(38,98,56,36),(126,42,72,72),(126,162,178,22)]
    for y in range(200):
        for x in range(320):
            if any(rx<=x<rx+w and ry<=y<ry+h for rx,ry,w,h in regions):
                continue
            a=y*160+x//2
            shift=0 if x&1 else 4
            assert (mem.vram[a]>>shift)&15 == (expected[a]>>shift)&15, (x,y)
    print('PASS: 700 bounded blits, all fire/snow phases and three train circuits')
    # Same executable must fail cleanly on a stock VIC-II.
    stock=Memory(kawari=False)
    stock.ram[start:start+len(prg)-2]=prg[2:]
    cpu=MPU(memory=stock,pc=0x0810)
    until(cpu,lambda:cpu.pc==symbols['unsupported_stop'])
    assert stock.dmas==stock.blits==0
    print('PASS: stock-C64 compatibility message without hanging on DMA')
    report={'local_checks':'passed','checks':['D64 integrity','Magic Desk boot','6502 asset upload',
        'VRAM DMA','palette setup','two SID loops','700 animation blits','stock VIC-II message'],
        'scope':'py65 CPU and focused register model; full emulator and hardware results are separate'}
    (build/'verification.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
