"""Run on Debian next to the build artifacts, using the Kawari VICE fork.

Example:
  python3 test_vice.py --vice ./vice/src/x64sc --data ./vice/data --build .
Creates emulator logs and PNG captures for PRG, D64, and CRT.
Use --media prg --record-audio for a separate real-time WAV recording.
"""
import argparse
import json
from pathlib import Path
import subprocess
import wave
import hashlib


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--vice',required=True)
    parser.add_argument('--data',required=True)
    parser.add_argument('--build',required=True)
    parser.add_argument('--score',help='Score JSON; defaults to ../music/score.json relative to build')
    parser.add_argument('--media',nargs='+',choices=('prg','d64','crt'),default=['prg','d64','crt'])
    parser.add_argument('--record-audio',action='store_true',help='Record at real-time speed; VICE warp skips audio flushes')
    args=parser.parse_args()
    build=Path(args.build).resolve()
    data=Path(args.data).resolve()
    vice=Path(args.vice).resolve()
    symbols=json.loads((build/'symbols.json').read_text())
    score_path=Path(args.score).resolve() if args.score else build.parent/'music'/'score.json'
    loop_seconds=json.loads(score_path.read_text())['nominal_seconds']
    results=[]
    for media in args.media:
        prefix=build/f'vice-{media}'
        instructions=[]
        if media=='prg':
            instructions += [f'load "{build / "christmas-pal.prg"}" 0',
                             f'break ${symbols["main_loop"]:04x} if @ram:$fc == $20',
                             'g $0810']
        else:
            # The breakpoint is installed at reset before normal cartridge or
            # disk autostart. This verifies the distribution loader too.
            instructions += [f'break ${symbols["main_loop"]:04x} if @ram:$fc == $20','x']
        instructions += [f'screenshot "{prefix}-a.png" 2','r','m $f5 $ff',
                         f'm ${symbols["music_cue"]:04x} ${symbols["arp_gate"]:04x}',
                         'delete 1',
                         f'break ${symbols["main_loop"]:04x} if @ram:$fc == $80','x',
                         f'screenshot "{prefix}-b.png" 2','r','m $f5 $ff','delete 1',
                         # Wait until the next first step begins, so the final
                         # step's full duration is included in the recording.
                         f'break ${symbols["music_step"]:04x} if @ram:$fe == $00','x',
                         f'screenshot "{prefix}-loop.png" 2','r','m $f5 $ff','quit']
        script=Path(str(prefix)+'.mon')
        script.write_text('\n'.join(instructions)+'\n')
        # The fork's dummy driver has no init callback and leaves output
        # channels at zero. Raw PCM to /dev/null initializes audio correctly.
        cmd=[str(vice),'-default','-pal','+warp' if args.record_audio else '-warp','-sounddev','fs','-soundarg','/dev/null','-soundoutput','1',
             '-soundrecdev','wav','-soundrecarg',str(prefix)+'.wav','-soundrate','22050',
             '-directory',str(data),
             '-VICIIfilter','0','-VICIIsaturation','1000','-VICIIcontrast','1000',
             '-VICIIbrightness','1000','-VICIIgamma','2800','-VICIItint','1000',
             '-moncommands',str(script),'-initbreak','ready' if media=='prg' else 'reset',
             '-limitcycles','160000000']
        if not args.record_audio:
            cmd+=['+sound']
        if media=='d64':
            cmd += ['-autostart',str(build/'christmas-pal.d64')]
        elif media=='crt':
            cmd += ['-cartcrt',str(build/'christmas-magicdesk.crt')]
        log=Path(str(prefix)+'.log')
        with log.open('w') as output:
            completed=subprocess.run(cmd,stdout=output,stderr=subprocess.STDOUT,timeout=180)
        captures=[Path(str(prefix)+suffix) for suffix in ('-a.png','-b.png','-loop.png')]
        try:
            with wave.open(str(prefix)+'.wav') as audio:
                audio_seconds=audio.getnframes()/audio.getframerate()
                audio_valid=audio.getnchannels()==1 and audio_seconds>loop_seconds-1
        except (wave.Error,EOFError,FileNotFoundError):
            audio_seconds=0
            audio_valid=False
        log_text=log.read_text()
        passed=(completed.returncode==0 and 'not a valid checkpoint' not in log_text
                and log_text.count('Monitor playback command: screenshot')==3
                and all(p.exists() and p.stat().st_size>1000 for p in captures)
                and (audio_valid or not args.record_audio))
        media_file=build/('christmas-magicdesk.crt' if media=='crt' else f'christmas-pal.{media}')
        results.append({'media':media,'exit_code':completed.returncode,
                        'captures_complete':all(p.exists() for p in captures),
                        'sha256':hashlib.sha256(media_file.read_bytes()).hexdigest(),
                        'audio_requested':args.record_audio,
                        'audio_seconds':audio_seconds,'audio_valid':audio_valid,'passed':passed})
        print(json.dumps(results[-1]),flush=True)
        if not passed:
            print(log.read_text()[-10000:],flush=True)
            break
    results_name='vice-audio-results.json' if args.record_audio else 'vice-results.json'
    (build/results_name).write_text(json.dumps(results,indent=2)+'\n')
    if len(results)!=len(args.media) or not all(r['passed'] for r in results):
        raise SystemExit(1)


if __name__=='__main__':
    main()
