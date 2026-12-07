"""Original, editable 320x200 pixel artwork and native Kawari animation atlas."""
import math
import random
from PIL import Image, ImageDraw

PALETTE = [
    (13, 17, 30), (28, 37, 57), (48, 64, 83), (88, 111, 123),
    (166, 197, 200), (239, 232, 203), (55, 34, 37), (91, 47, 42),
    (139, 73, 48), (192, 116, 58), (239, 174, 79), (255, 218, 132),
    (22, 56, 47), (39, 88, 61), (161, 48, 47), (255, 239, 168),
]
FIRE = (38, 98, 56, 36)
WINDOW = (126, 42, 72, 72)
TRACK = (126, 162, 178, 22)
FONT = {
    'A':['01110','10001','11111','10001','10001'], 'B':['11110','10001','11110','10001','11110'],
    'C':['01111','10000','10000','10000','01111'], 'D':['11110','10001','10001','10001','11110'],
    'E':['11111','10000','11110','10000','11111'], 'F':['11111','10000','11110','10000','10000'],
    'G':['01111','10000','10111','10001','01111'], 'H':['10001','10001','11111','10001','10001'],
    'I':['111','010','010','010','111'], 'J':['00111','00010','00010','10010','01100'],
    'K':['10001','10010','11100','10010','10001'], 'L':['10000','10000','10000','10000','11111'],
    'M':['10001','11011','10101','10001','10001'], 'N':['10001','11001','10101','10011','10001'],
    'O':['01110','10001','10001','10001','01110'], 'P':['11110','10001','11110','10000','10000'],
    'Q':['01110','10001','10001','10011','01111'], 'R':['11110','10001','11110','10010','10001'],
    'S':['01111','10000','01110','00001','11110'], 'T':['11111','00100','00100','00100','00100'],
    'U':['10001','10001','10001','10001','01110'], 'V':['10001','10001','10001','01010','00100'],
    'W':['10001','10001','10101','11011','10001'], 'X':['10001','01010','00100','01010','10001'],
    'Y':['10001','01010','00100','00100','00100'], 'Z':['11111','00010','00100','01000','11111'],
    ' ':['000','000','000','000','000'], '.':['0','0','0','0','1'],
}


def text(im, xy, message, color, spacing=1):
    d = ImageDraw.Draw(im)
    x, y = xy
    for ch in message.upper():
        pattern = FONT[ch]
        for yy, row in enumerate(pattern):
            for xx, bit in enumerate(row):
                if bit == '1':
                    d.point((x + xx, y + yy), fill=color)
        x += len(pattern[0]) + spacing


def width(message):
    return sum(len(FONT[c][0]) + 1 for c in message.upper()) - 1


def image(size, color=0):
    im = Image.new('P', size, color)
    im.putpalette([v for rgb in PALETTE for v in rgb] + [0] * (768 - 48))
    return im


def star(d, x, y, c, r=3):
    d.line((x-r,y,x+r,y), fill=c)
    d.line((x,y-r,x,y+r), fill=c)
    if r > 2:
        d.point((x-1,y-1),fill=c)
        d.point((x+1,y+1),fill=c)


def winter(frame):
    im = image((72,72), 1)
    d = ImageDraw.Draw(im)
    d.rectangle((0,40,71,71), fill=2)
    d.polygon([(0,57),(22,46),(41,53),(71,42),(71,71),(0,71)],fill=4)
    d.polygon([(0,63),(27,60),(54,65),(71,61),(71,71),(0,71)],fill=5)
    d.ellipse((48,6,59,17),fill=5)
    d.ellipse((45,4,55,14),fill=1)
    for x,y,h in [(9,41,22),(62,40,24),(18,47,15)]:
        d.rectangle((x-1,y,x+1,y+8),fill=6)
        d.polygon([(x,y-h),(x-8,y),(x+8,y)],fill=12)
        d.line((x,y-h,x-7,y-2),fill=4)
    d.rectangle((29,40,49,55),fill=7)
    d.polygon([(25,41),(39,29),(54,41)],fill=5)
    d.polygon([(29,40),(39,33),(49,40)],fill=6)
    d.rectangle((32,44,36,48),fill=10)
    d.rectangle((43,44,47,48),fill=11)
    d.rectangle((38,49,41,55),fill=6)
    rng = random.Random(6402)
    for i in range(36):
        x = (rng.randrange(72) + (frame//2)*(1+i%2)) % 72
        y = (rng.randrange(72) + frame*(1+i%3)) % 72
        d.point((x,y),fill=5 if i%3 else 4)
        if i%7 == 0:
            d.point((x,min(71,y+1)),fill=4)
    # Frame and mullions are part of every frame, so snow stays behind glass.
    d.rectangle((0,0,71,71),outline=10,width=2)
    d.line((35,1,35,70),fill=8,width=3)
    d.line((1,35,70,35),fill=8,width=3)
    d.line((37,2,37,69),fill=11)
    d.line((2,37,69,37),fill=10)
    return im


def fire(frame):
    im = image((56,36),0)
    d = ImageDraw.Draw(im)
    d.ellipse((-5,8,59,42), fill=6)
    d.ellipse((4,15,51,39), fill=7)
    for i,(x,h) in enumerate([(8,15),(17,25),(26,19),(35,29),(44,18)]):
        h += [0,3,-2,1][(frame+i)%4]
        d.polygon([(x-5,31),(x-7,24),(x-2,36-h),(x+1,32-h),(x+7,27),(x+4,33)],fill=8)
        d.polygon([(x-3,31),(x-4,25),(x,39-h),(x+4,28),(x+2,33)],fill=10)
        d.polygon([(x-1,31),(x,47-h),(x+2,31)],fill=11)
    d.line((6,32,47,34),fill=6,width=4)
    d.line((12,34,44,30),fill=8,width=3)
    d.line((15,33,40,30),fill=9)
    for x in range(7,50,7):
        d.point((x,34),fill=10)
    for x in (6,18,37,48):
        d.line((x,30,x,35),fill=0)
    return im


def train():
    im = image((44,18))
    d = ImageDraw.Draw(im)
    d.rectangle((1,7,14,13),fill=14)
    d.rectangle((2,5,13,7),fill=10)
    d.rectangle((6,5,8,12),fill=11)
    d.rectangle((16,10,18,11),fill=9)
    d.rectangle((19,6,33,12),fill=13)
    d.rectangle((20,4,23,8),fill=10)
    d.rectangle((29,1,39,12),fill=14)
    d.rectangle((28,0,40,2),fill=10)
    d.rectangle((31,4,36,7),fill=5)
    d.rectangle((18,12,41,14),fill=9)
    d.polygon([(40,10),(43,14),(40,14)],fill=10)
    for x in (4,12,22,30,38):
        d.ellipse((x-2,12,x+2,16),fill=0)
        d.point((x,14),fill=11)
    return im


def room():
    im = image((320,200),6)
    d = ImageDraw.Draw(im)
    # Decorative walnut walls, wallpaper, and moulding.
    d.rectangle((0,0,319,142),fill=7)
    d.rectangle((6,5,313,141),outline=9)
    d.rectangle((10,9,309,138),outline=8)
    for y in range(30,137,12):
        for x in range(18,310,12):
            d.point((x,y),fill=8)
            d.line((x-1,y+2,x+1,y+2),fill=6)
    d.rectangle((0,139,319,145),fill=6)
    d.line((0,139,319,139),fill=9)
    d.line((0,142,319,142),fill=8)
    d.rectangle((0,146,319,199),fill=8)
    for y in (150,160,173,190):
        d.line((0,y,319,y),fill=7)
    for i in range(6):
        x = i*68-40
        d.line((x,146,x-35,199),fill=6)
        d.line((x+1,147,x-34,199),fill=9)
    # Header ornament and lettering.
    title = 'CHRISTMAS COMES TO COMMODORE'
    d.rectangle((14,12,305,28),fill=6)
    d.line((18,28,301,28),fill=9)
    text(im, ((320-width(title))//2,18), title,11)
    star(d,25,20,10,3)
    star(d,295,20,10,3)
    # Hearth and brick chimney.
    d.rectangle((23,45,109,137),fill=6)
    d.rectangle((28,46,104,134),fill=8)
    for y in range(48,134,9):
        d.line((29,y,103,y),fill=7)
        for x in range(29+(9 if y%2 else 0),104,18):
            d.line((x,y,x,y+8),fill=7)
            d.line((x+1,y+1,x+14,y+1),fill=9)
    d.rectangle((35,91,97,134),fill=6)
    d.pieslice((35,77,97,115),180,360,fill=6)
    d.rectangle((38,98,93,133),fill=0)
    d.rectangle((19,135,112,140),fill=6)
    d.line((19,135,112,135),fill=10)
    d.rectangle((19,75,113,80),fill=6)
    d.rectangle((17,72,114,75),fill=10)
    d.line((20,73,111,73),fill=11)
    # Clock, candles and evergreen mantle.
    d.rectangle((51,47,79,70),fill=6)
    d.ellipse((54,43,76,65),fill=9)
    d.ellipse((57,46,73,62),fill=11)
    d.line((65,49,65,54,70,57),fill=6)
    for x in range(23,111,4):
        d.polygon([(x,77),(x+6,80),(x+2,84),(x-4,81)],fill=12 if x%3 else 13)
    for x in (28,99):
        d.rectangle((x,61,x+3,70),fill=5)
        d.point((x+1,59),fill=11)
    for x in (40,88):
        d.line((x,80,x,88),fill=9)
        d.polygon([(x-3,85),(x+3,85),(x+3,96),(x-1,99),(x-7,99),(x-7,95),(x-3,94)],fill=14)
        d.rectangle((x-4,84,x+3,87),fill=5)
    # Window alcove and draped velvet curtains.
    d.rectangle((119,35,205,119),fill=6)
    d.rectangle((123,39,201,116),fill=9)
    im.paste(winter(0),(126,42))
    d.rectangle((120,115,204,119),fill=10)
    d.line((122,116,202,116),fill=11)
    for left,right in ((116,128),(197,210)):
        d.polygon([(left,35),(right,35),(right-2,59),(left+6,83),(left+2,111),(left-3,111)],fill=14)
        d.line((left+2,38,left+4,75,left,108),fill=7,width=2)
        d.line((left+5,82,left+10,83),fill=10,width=2)
    d.rectangle((115,33,211,36),fill=10)
    # Tree shadow and branches: irregular, layered, with individual needles.
    d.ellipse((211,140,311,159),fill=6)
    d.rectangle((261,126,267,148),fill=7)
    rng = random.Random(1225)
    for cy,half in ((71,18),(88,27),(107,35),(130,43),(146,48)):
        top = cy-35
        d.polygon([(264,top),(264-half,cy),(253,cy-3),(264+half,cy),(275,cy+2)],fill=12)
        d.polygon([(264,top+4),(264-half+4,cy-4),(260,cy-8),(264+half-7,cy-3)],fill=13)
        for j in range(50):
            yy=rng.randrange(top+7,cy)
            span=max(1,int(half*(yy-top)/(cy-top)))
            xx=264+rng.randrange(-span,span+1)
            d.line((xx,yy,xx-2,yy+2),fill=12 if j%3 else 13)
    # Gold ribbon and baubles.
    for y,half in ((66,13),(84,23),(104,32),(127,41)):
        points=[]
        for dx in range(-half,half+1):
            points.append((264+dx,y+int(6*math.cos(dx/half*math.pi/2))))
        d.line(points,fill=10)
    for x,y,c in [(256,66,14),(271,78,11),(249,88,14),(283,99,10),(264,109,14),
                  (239,120,10),(286,126,14),(257,135,11),(277,143,14),(265,55,11)]:
        d.ellipse((x-2,y-2,x+2,y+2),fill=c)
        d.point((x-1,y-1),fill=5)
    for x,y in [(261,62),(274,88),(251,100),(279,113),(235,134),(293,140),(266,126)]:
        star(d,x,y,15,2)
    d.polygon([(264,34),(266,40),(273,40),(268,44),(270,51),(264,47),(258,51),(260,44),(255,40),(262,40)],fill=10)
    star(d,264,42,15,4)
    # Presents, ribbons and bows.
    for x,y,w,h,c in [(229,145,21,13,14),(272,146,24,12,9),(249,151,18,10,13),(294,151,14,9,14)]:
        d.rectangle((x,y,x+w,y+h),fill=6)
        d.rectangle((x+1,y+1,x+w-1,y+h-1),fill=c)
        d.line((x+w//2,y,x+w//2,y+h),fill=11,width=2)
        d.line((x+1,y+4,x+w-1,y+4),fill=10)
        d.line((x+w//2,y,x+w//2-4,y-3,x+w//2-6,y-1,x+w//2,y),fill=11)
    # Rug, rails and a curled sleeping cat.
    d.ellipse((18,148,111,184),fill=6)
    d.ellipse((21,150,108,181),fill=14)
    d.ellipse((26,153,103,178),outline=10,width=2)
    d.ellipse((35,157,94,174),outline=7)
    d.ellipse((50,157,77,172),fill=8)
    d.ellipse((55,158,76,169),fill=9)
    d.ellipse((46,157,58,168),fill=9)
    d.polygon([(47,159),(47,154),(51,158),(55,154),(57,161)],fill=9)
    d.line((48,163,51,164,54,163),fill=6)
    d.arc((59,159,78,171),0,280,fill=7,width=2)
    d.rectangle((126,162,303,183),fill=8)
    for x in range(128,304,6):
        d.line((x,177,x,181),fill=6,width=2)
    d.line((126,177,303,177),fill=3)
    d.line((126,181,303,181),fill=10)
    # Small book and mug on a low table.
    d.rectangle((126,134,194,138),fill=10)
    d.rectangle((129,139,132,152),fill=6)
    d.rectangle((189,139,192,152),fill=6)
    d.polygon([(137,130),(158,128),(159,133),(137,134)],fill=14)
    d.line((139,132,156,130),fill=5)
    d.rectangle((174,124,182,132),fill=5)
    d.arc((180,125,187,131),270,90,fill=5,width=2)
    d.line((176,120,178,118,176,115),fill=3)
    # Footer stays part of the scene, away from the moving train.
    d.rectangle((0,189,319,199),fill=6)
    greeting='MAY YOUR DAYS BE MERRY AND BRIGHT'
    text(im,((320-width(greeting))//2,192),greeting,10)
    im.paste(fire(0),(38,98))
    return im


def packed(im):
    pixels = bytes(im.getdata())
    assert len(pixels)%2 == 0 and max(pixels)<16
    return bytes((pixels[i]<<4)|pixels[i+1] for i in range(0,len(pixels),2))


def generate(root):
    assets=root/'assets'
    assets.mkdir(exist_ok=True)
    base=room()
    base.save(assets/'living-room.png')
    vram=bytearray(65536)
    vram[:32000]=packed(base)
    cursor=0x8000
    atlas={}
    for name,frames in [('fire',[fire(i) for i in range(4)]),('snow',[winter(i) for i in range(8)]),('train',[train()])]:
        atlas[name]=[]
        for frame in frames:
            data=packed(frame)
            atlas[name].append(cursor)
            vram[cursor:cursor+len(data)]=data
            cursor+=len(data)
    # Saved train strip is populated on the C64 with a real VRAM block copy.
    atlas['track']=[cursor]
    cursor+=160*22
    assert cursor<=65536, f'Atlas exceeds VRAM: {cursor}'
    (assets/'vram.bin').write_bytes(vram)
    previews=[]
    for n in range(64):
        frame=base.copy()
        frame.paste(fire(n%4),(38,98))
        frame.paste(winter((n//2)%8),(126,42))
        t=train()
        frame.paste(t,(126+(n*2)%134,162),t.point(lambda p:255 if p else 0,'1'))
        pal=PALETTE.copy()
        pal[15]=[(255,239,168),(239,174,79),(166,197,200),(255,218,132)][n%4]
        frame.putpalette([v for rgb in pal for v in rgb]+[0]*(768-48))
        previews.append(frame.resize((960,600),Image.Resampling.NEAREST).convert('RGB'))
    previews[0].save(root/'build'/'living-room-preview.gif',save_all=True,append_images=previews[1:],duration=80,loop=0,optimize=False)
    base.resize((960,600),Image.Resampling.NEAREST).save(root/'build'/'living-room-preview.png')
    return bytes(vram),atlas,cursor
