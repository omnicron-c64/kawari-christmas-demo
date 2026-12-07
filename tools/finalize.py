"""Import emulator evidence and make a playable preview from its SID recording."""
from pathlib import Path
import hashlib
import json
import shutil
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[1]


def main():
    build=ROOT/'build'
    captures=build/'captures'
    results=json.loads((captures/'vice-results.json').read_text())
    assert {r['media'] for r in results}=={'prg','d64','crt'}
    assert all(r['passed'] for r in results)
    checksums={line.split()[1]:line.split()[0] for line in (captures/'media-sha256.txt').read_text().splitlines()}
    for name,digest in checksums.items():
        assert hashlib.sha256((build/name).read_bytes()).hexdigest()==digest, name
    for result in results:
        name='christmas-magicdesk.crt' if result['media']=='crt' else f'christmas-pal.{result["media"]}'
        assert result['sha256']==checksums[name], f'Stale emulator run: {name}'
    audio_results=json.loads((captures/'vice-audio-results.json').read_text())
    assert audio_results[0]['passed'] and audio_results[0]['audio_valid']
    assert audio_results[0]['sha256']==checksums['christmas-pal.prg'], 'Stale audio recording'
    with wave.open(str(captures/'vice-prg.wav'),'rb') as source:
        assert source.getnchannels()==1 and source.getsampwidth()==2
        rate=source.getframerate()
        samples=np.frombuffer(source.readframes(source.getnframes()),dtype='<i2')
    windows=samples[:len(samples)//441*441].astype(np.float64).reshape(-1,441)
    energy=windows.std(axis=1)
    active=np.flatnonzero(energy>100)
    assert len(active)>1000, 'Recording contains too little SID audio'
    # Ignore the brief power-on click: require sustained musical activity.
    sustained=np.flatnonzero(np.convolve((energy>100).astype(int),np.ones(10),mode='valid')>=6)
    onset=active[active>=sustained[0]][0]
    start=max(0,int(onset)*441-int(rate*.05))
    loop_seconds=json.loads((ROOT/'music'/'score.json').read_text())['nominal_seconds']
    end=min(len(samples),start+int(rate*loop_seconds))
    trimmed=samples[start:end]
    assert len(trimmed)>rate*(loop_seconds-2)
    assert np.max(np.abs(trimmed.astype(np.int32)))<32767, 'SID recording clips'
    with wave.open(str(build/'o-christmas-tree-preview.wav'),'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(trimmed.tobytes())
    manifest=json.loads((build/'manifest.json').read_text())
    manifest['kawari_vice_tested']=True
    manifest['vice_revision']=(captures/'vice-revision.txt').read_text().strip()
    manifest['tested_sha256']=checksums
    manifest['audio_preview_seconds']=len(trimmed)/rate
    (build/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    shutil.copy2(captures/'vice-results.json',build/'vice-results.json')
    shutil.copy2(captures/'vice-prg-b.png',build/'vice-prg-b.png')
    report={'source':'Kawari VICE reSID recording','sample_rate':rate,'channels':1,
            'preview_seconds':len(trimmed)/rate,'trimmed_leading_seconds':start/rate,
            'rms':float(np.sqrt(np.mean(trimmed.astype(np.float64)**2))),
            'peak':int(np.max(np.abs(trimmed.astype(np.int32)))),'clipped_samples':0}
    (build/'audio-verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f'Imported three passing emulator runs; SID preview {len(trimmed)/rate:.2f}s, peak {report["peak"]}/32767.')


if __name__=='__main__':
    main()
