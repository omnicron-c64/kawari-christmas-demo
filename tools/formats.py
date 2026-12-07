"""Deterministic standard D64 and Magic Desk CRT writers."""
import struct


def disk_image(prg):
    sectors=[0]+[21]*17+[19]*7+[18]*6+[17]*5
    def offset(t,s):
        assert 1<=t<=35 and 0<=s<sectors[t]
        return (sum(sectors[1:t])+s)*256
    image=bytearray(174848)
    bam=offset(18,0)
    image[bam:bam+4]=bytes([18,1,0x41,0])
    used={(18,0),(18,1)}
    available=[(t,s) for t in range(1,36) if t!=18 for s in range(sectors[t])]
    blocks=(len(prg)+253)//254
    assert blocks<=len(available)
    chain=available[:blocks]
    for n,(t,s) in enumerate(chain):
        used.add((t,s))
        data=prg[n*254:(n+1)*254]
        pos=offset(t,s)
        image[pos:pos+2]=bytes(chain[n+1]) if n+1<blocks else bytes([0,len(data)+1])
        image[pos+2:pos+2+len(data)]=data
    directory=offset(18,1)
    image[directory:directory+2]=bytes([0,255])
    image[directory+2:directory+5]=bytes([0x82,*chain[0]])
    image[directory+5:directory+21]=b'CHRISTMAS'.ljust(16,b'\xa0')
    image[directory+30:directory+32]=struct.pack('<H',blocks)
    for t in range(1,36):
        free=[s for s in range(sectors[t]) if (t,s) not in used]
        p=bam+4*t
        image[p]=len(free)
        for s in free:
            image[p+1+s//8]|=1<<(s%8)
    image[bam+0x90:bam+0xa0]=b'KAWARI CHRISTMAS'.ljust(16,b'\xa0')
    image[bam+0xa0:bam+0xab]=b'\xa0\xa0KC\xa02A\xa0\xa0\xa0\xa0'
    return bytes(image)


def cartridge_image(boot, program):
    assert len(boot)<=8192
    banks=[boot.ljust(8192,b'\xff')]
    banks += [program[i:i+8192].ljust(8192,b'\xff') for i in range(0,len(program),8192)]
    # Real Magic Desk hardware decodes a power-of-two ROM size.
    while len(banks) & (len(banks)-1):
        banks.append(bytes([255])*8192)
    # Magic Desk hardware id 19, EXROM low, GAME high (8 KB cartridge).
    header=b'C64 CARTRIDGE   ' # 16-byte signature
    assert len(header)==16
    header+=struct.pack('>IHHBB',64,0x0100,19,0,1)+bytes(6)
    header+=b'KAWARI CHRISTMAS PROTOTYPE'.ljust(32,b'\0')
    assert len(header)==64
    result=bytearray(header)
    for n,data in enumerate(banks):
        result+=b'CHIP'+struct.pack('>IHHHH',16+8192,0,n,0x8000,8192)+data
    return bytes(result)
