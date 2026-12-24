"""Local opt-in phrase templates. The microphone waveform is never written to disk."""
import io
import json
import time
from collections import deque

import numpy as np

from models import HOME

PROFILE = HOME / 'chrona-wake-v1.bin'
HOP = 320
WINDOW = np.hanning(HOP)
BINS = np.linspace(0,8000,257)
EDGES = 700*(np.exp(np.linspace(np.log(1+170/700),np.log(1+7200/700),32))-1)
BANK = np.array([np.maximum(0,np.minimum((BINS-a)/(b-a),(c-BINS)/(c-b)))
                 for a,b,c in zip(EDGES, EDGES[1:], EDGES[2:])])
DCT = np.cos(np.pi/30 * np.outer(np.arange(1,15),np.arange(30)+.5))
DCT[0]*=.45


def feature(frame):
    energy = np.abs(np.fft.rfft(frame*WINDOW,512))**2
    values = BANK @ energy
    vector = DCT @ np.log(values + np.max(values)*.0002 + 1e-11)
    return vector / max(np.linalg.norm(vector),.001)


def template(samples):
    frames=samples[:len(samples)//HOP*HOP].reshape(-1,HOP)
    rms=np.sqrt(np.mean(frames*frames,axis=1))
    threshold=max(.0004,np.percentile(rms,15)*3,np.percentile(rms,97)*.084)
    active=np.flatnonzero(rms>threshold)
    if len(active)<13 or not 16<=active[-1]-active[0]<=98:
        raise ValueError('Use one clear phrase in each round.')
    return np.stack([feature(f) for f in frames[active[0]:active[-1]+1]])


class Alignment:
    """Streaming subsequence DTW with bounded speech-rate variation."""
    def __init__(self,ref):
        self.ref=ref
        self.previous=self.before=np.ones(len(ref)+1)*1000
        self.previous[0]=0

    def advance(self,v):
        cost=1-np.sum(self.ref*v,axis=1)
        same=self.previous[:-1]+cost
        slower=self.before[:-1]+cost+.095
        faster=self.previous[:-2]+cost[:-1]+cost[1:]+.095
        best=np.minimum(same,slower)
        best[1:]=np.minimum(best[1:],faster)
        self.before,self.previous=self.previous,np.append(0.,best)
        return best[-1]/len(self.ref)


def distance(a,b):
    path=Alignment(a)
    return min(path.advance(row) for row in b)


class Match:
    def __init__(self,refs):
        self.paths=[Alignment(ref) for ref in refs]
        self.recent=deque(maxlen=7)
        self.buffer=np.empty(0,dtype=np.float32)
        self.silent=0
        pairs=[distance(a,b) for i,a in enumerate(refs) for j,b in enumerate(refs) if i!=j]
        mid=float(np.median(pairs))
        if not np.isfinite(mid) or mid>.42:
            raise ValueError('The samples differed too much. Try a quieter room.')
        self.threshold=min(.36,max(.17,mid*1.23+.018))

    def step(self,v):
        scores=[p.advance(v) for p in self.paths]
        self.recent.append(scores)
        best=np.min(self.recent,axis=0)
        return np.count_nonzero(best<self.threshold)>=2

    def feed(self,block):
        self.buffer=np.concatenate((self.buffer,block))
        while len(self.buffer)>=HOP:
            frame,self.buffer=self.buffer[:HOP],self.buffer[HOP:]
            if np.max(np.abs(frame)) < .0005:
                self.silent+=1
                if self.silent>10:
                    continue
            else:
                self.silent=0
            if self.step(feature(frame)):
                return True
        return False


def save(refs):
    import win32crypt
    stream=io.BytesIO()
    np.savez(stream,*(a.astype('float32') for a in refs))
    blob=win32crypt.CryptProtectData(stream.getvalue(),'Chrona wake calibration',None,None,None,1)
    HOME.mkdir(parents=True,exist_ok=True)
    tmp=PROFILE.with_suffix('.tmp')
    tmp.write_bytes(blob)
    tmp.replace(PROFILE)


def load():
    if not PROFILE.exists():
        return None
    import win32crypt
    raw=win32crypt.CryptUnprotectData(PROFILE.read_bytes(),None,None,None,1)[1]
    with np.load(io.BytesIO(raw),allow_pickle=False) as arrays:
        refs=[arrays[f'arr_{idx}'] for idx in range(3)]
    if any(a.ndim!=2 or a.shape[1]!=14 or not 16<=len(a)<=100 for a in refs):
        raise ValueError('Invalid calibration')
    return Match(refs)


def calibrator(config):
    import sounddevice as sd
    import soxr
    from native import unlocked
    from PySide6.QtCore import QTimer,Qt
    from PySide6.QtWidgets import QDialog,QLabel,QPushButton,QVBoxLayout

    class Calibration(QDialog):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('Chrona · local calibration')
            self.setWindowFlag(Qt.WindowStaysOnTopHint)
            self.setFixedSize(520,235)
            self.setStyleSheet('QDialog{background:#151c29} QLabel,QPushButton{color:white;font:17px Segoe UI} QPushButton{background:#293857;padding:8px}')
            layout=QVBoxLayout(self)
            self.label=QLabel('Say “Hey Chrona” once in each round.\nOnly the local pattern will be saved.\nNo audio is saved or uploaded.')
            self.label.setWordWrap(True)
            layout.addWidget(self.label)
            self.button=QPushButton('Start countdown')
            self.button.clicked.connect(self.start)
            layout.addWidget(self.button)
            self.timer=QTimer(self,interval=60)
            self.timer.timeout.connect(self.tick)
            self.stream=None
            self.result_text='Cancelled'
            self.chunks=[]
            self.finished.connect(self.stop)

        def start(self):
            if not unlocked() or not config.get('allow') or config.get('mute'):
                self.reject()
                return
            self.refs=[]
            self.button.hide()
            self.index=0
            self.start_time=time.monotonic()
            self.timer.start()

        def stop(self,*_):
            self.timer.stop()
            if self.stream is not None:
                self.stream.close()
                self.stream=None
            self.chunks.clear()

        def finish(self,text,success):
            self.stop()
            self.result_text=text
            self.label.setText(text)
            if success:
                QTimer.singleShot(3500,self.accept)
            else:
                self.button.setText('Try again')
                self.button.show()

        def tick(self):
            if not unlocked():
                self.reject()
                return
            elapsed=time.monotonic()-self.start_time
            step='Practice' if self.index<3 else 'Verification'
            try:
                if elapsed<3:
                    self.label.setText(f'{step} · {self.index+1} / 4\nGet ready in {3-int(elapsed)}…')
                    return
                if self.stream is None:
                    device=config.get('device')
                    info=sd.query_devices(device,'input')
                    if device is not None and config.get('deviceName') and info['name']!=config['deviceName']:
                        raise ValueError('Reselect your microphone first.')
                    self.rate=int(info['default_samplerate'])
                    self.stream=sd.InputStream(device=device,samplerate=self.rate,channels=1,dtype='float32',
                        callback=lambda data,*args:self.chunks.append(data[:,0].copy()))
                    self.stream.start()
                    self.start_time=time.monotonic()-3
                    elapsed=3
                if elapsed<6.4:
                    self.label.setText(f'{step} · {self.index+1} / 4\nSpeak now — Hey Chrona!\n{6.4-elapsed:.1f} seconds')
                    return
                self.stream.close()
                self.stream=None
                if not self.chunks:
                    raise ValueError('No microphone frames.')
                samples=soxr.resample(np.concatenate(self.chunks),self.rate,16000)
                self.chunks.clear()
                ref=template(samples)
                if self.index==3:
                    model=Match(self.refs)
                    if not model.feed(samples):
                        raise ValueError('Verification missed. Repeat at the same distance from the mic.')
                    save(self.refs)
                    self.finish('Hey Chrona detected in the fourth round. Local calibration saved.',True)
                    return
                self.refs.append(ref)
                self.start_time=time.monotonic()
                self.index+=1
            except ValueError as exc:
                self.finish(str(exc),False)
            except Exception as exc:
                self.finish('Check microphone access and retry. '+type(exc).__name__,False)
    return Calibration()


if __name__=='__main__':
    from PySide6.QtWidgets import QApplication
    app=QApplication([])
    dialog=calibrator(json.loads((HOME/'preferences.json').read_text(encoding='utf8')))
    dialog.exec()
    print(dialog.result_text)
