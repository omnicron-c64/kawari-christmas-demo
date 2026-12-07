"""Present an actual Kawari VICE capture at the source art's pixel proportions.

Kawari VICE captures two output samples per 320-mode pixel horizontally.
This changes only crop/scale; the PNG's actual captured colors are retained.
"""
from pathlib import Path
import json
import numpy as np
from PIL import Image
from art import PALETTE

ROOT=Path(__file__).resolve().parents[1]


def main():
    capture=Image.open(ROOT/'build'/'vice-prg-b.png').convert('RGB')
    reference=Image.open(ROOT/'assets'/'living-room.png')
    shot=np.asarray(capture).astype(np.int32)
    expected=np.asarray(reference)
    colors=np.asarray(PALETTE,dtype=np.int32)
    # Nearest palette index is used only for validation; no recoloring occurs.
    actual=((shot[:,:,None,:]-colors[None,None,:,:])**2).sum(axis=3).argmin(axis=2)
    mask=np.ones((200,320),dtype=bool)
    for x,y,w,h in [(38,98,56,36),(126,42,72,72),(126,162,178,22)]:
        mask[y:y+h,x:x+w]=False
    mask[expected==15]=False
    best=(-1,None)
    for y in range(25,46):
        for x in range(24,41):
            sampled=actual[y:y+200,x:x+640:2]
            if sampled.shape!=expected.shape:
                continue
            fraction=float((sampled[mask]==expected[mask]).mean())
            if fraction>best[0]:
                best=(fraction,(x,y))
    fraction,(x,y)=best
    assert fraction>0.995, f'Captured artwork differs from source: {fraction:.3%}'
    crop=capture.crop((x,y,x+640,y+200))
    # One sample per native pixel, then integer nearest-neighbor enlargement.
    native=Image.fromarray(np.asarray(crop)[:,::2,:])
    native.resize((960,600),Image.Resampling.NEAREST).save(ROOT/'build'/'vice-living-room.png')
    report={'source':'vice-prg-b.png','output':'vice-living-room.png',
            'crop_origin':[x,y],'horizontal_samples_per_pixel':2,
            'unchanged_artwork_match':fraction,'colors':'unchanged actual emulator capture'}
    (ROOT/'build'/'capture-comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f'Actual capture matches {fraction:.3%} of nonanimated source pixels. Crop: {x},{y}.')


if __name__=='__main__':
    main()
