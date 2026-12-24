"""Run offline tests, or explicitly choose --mic for a local 30-second detection-only check."""
import argparse
from collections import deque
import json
import time

import numpy as np
from audio import Audio, RATE, keyword
from models import HOME
from phonetic import Phonetic, verify


def mic():
    config=json.loads((HOME/'preferences.json').read_text(encoding='utf8'))
    if not config.get('allow') or config.get('mute'):
        raise SystemExit('Enable local wake listening and unmute first.')
    def emit(kind,turn,data):
        if kind in ('tested','status'):
            print(kind,ascii(data),flush=True)
    audio=Audio(emit)
    try:
        audio.test_until=time.monotonic()+60
        audio.configure(True,True,config)
        until=time.monotonic()+30
        while time.monotonic()<until and not ('CPU' in audio.notice.get('speech','') and audio.notice.get('mic','').startswith('Open')):
            time.sleep(.1)
        if not audio.notice.get('mic','').startswith('Open'):
            raise SystemExit('No microphone frames')
        print('READY. Say Hey Chrona, Hey ATC, Hey A T C separately now.',flush=True)
        for sec in range(30):
            time.sleep(1)
            print(sec+1,'RMS',round(audio.level,5),flush=True)
    finally:
        audio.configure(False,False,{})
        audio.shutdown()


def guided():
    from PySide6.QtCore import QTimer,Qt
    from PySide6.QtWidgets import QApplication,QLabel
    config=json.loads((HOME/'preferences.json').read_text(encoding='utf8'))
    if not config.get('allow') or config.get('mute'):
        raise SystemExit('Enable local wake listening and unmute first.')
    app=QApplication([])
    label=QLabel('Preparing local wake test…')
    label.setWindowFlags(Qt.WindowStaysOnTopHint|Qt.Tool)
    label.setStyleSheet('QLabel{padding:25px;background:#151c29;color:white;font:18px Segoe UI}')
    label.setFixedSize(530,185)
    label.setWindowTitle('Chrona · local wake test')
    label.show()
    hits=[]
    def emit(kind,turn,data):
        if kind=='tested':
            hits.append(data)
            print('detected',data,flush=True)
    audio=Audio(emit)
    audio.test_until=float('inf')
    start=time.monotonic()
    active=False
    def tick():
        nonlocal active
        seconds=int(time.monotonic()-start)
        if seconds<5:
            label.setText(f'Mic test starts in {5-seconds} seconds.\nSay the phrase shown when the timer starts.')
            return
        if not active:
            active=True
            audio.configure(True,True,config)
        if seconds>=35:
            app.quit()
            return
        phrase=['Hey Chrona','Hey ATC','Hey A T C'][(seconds-5)//5%3]
        label.setText(f'Speak now — {phrase}\n{35-seconds}s remaining · Mic {audio.level:.4f} · Gain {audio.gain:.1f}×\nChrona {hits.count("HEY_CHRONA")}     ATC {hits.count("HEY_ATC")}')
    timer=QTimer(interval=125)
    timer.timeout.connect(tick)
    timer.start()
    try:
        app.exec()
    finally:
        audio.configure(False,False,{})
        audio.shutdown()
        print('peak',round(audio.raw_peak,6),'candidates',audio.candidates,'hits',hits)

def fixtures():
    from check_speech import words, WhisperModel, MODELS
    import soxr
    model=WhisperModel(str(MODELS/'base'),device='cpu',compute_type='int8',cpu_threads=3,local_files_only=True)
    kws=keyword(.25)
    phone=Phonetic(.25)
    for v in ('HeeraM','RaviM',0,1):
        for p in ('Hey Chrona','Hey ATC','Hey A T C','Hey Chrona what time is it','Hey ATC open Notepad','Hey Siri','Hey Corona','Hey eighty','Hey Tony'):
            data=soxr.resample(words(p,v),16000,44100)
            convert=soxr.ResampleStream(44100,16000,1,dtype='float32')
            pcm=np.concatenate([convert.resample_chunk(data[i:i+882]) for i in range(0,len(data),882)])
            noisy=pcm*.12+np.random.default_rng(7).normal(0,.003,len(pcm)).astype('float32')
            labels=[]
            for samples in [pcm,noisy]:
                phone.reset()
                stream=kws.create_stream()
                hist=deque(maxlen=105)
                pending=None
                label=None
                for i in range(0,len(samples),320):
                    frame=samples[i:i+320]
                    hist.append(frame)
                    stream.accept_waveform(RATE,frame)
                    while kws.is_ready(stream):
                        kws.decode_stream(stream)
                        label=kws.get_result(stream)
                        if label: break
                    if label: break
                    candidate=phone.feed(frame)
                    if candidate:
                        phone.reset()
                        if pending is None: pending=.32*RATE
                    if pending is not None:
                        pending-=len(frame)
                        if pending<=0:
                            pending=None
                            label=verify(model,np.concatenate(hist))
                            if label: break
                labels.append(label or '-')
            print(v,p,*labels,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--mic',action='store_true')
    parser.add_argument('--guided',action='store_true')
    args=parser.parse_args()
    if args.guided:
        guided()
    elif args.mic:
        mic()
    else:
        fixtures()
