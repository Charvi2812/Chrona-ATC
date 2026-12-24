"""One PortAudio input. All PCM stays in bounded, process-local buffers."""
from collections import deque
from queue import Queue, Empty, Full
import threading
import time

import numpy as np
from models import KWS, MODELS, default_model
from core import Turn
from transcription import transcribe
from phonetic import Phonetic, verify

RATE = 16000
WAKE_VOCABULARY = 'Hey Chrona, Hey ATC. Hinglish, English, Hindi. Notepad, Amazon, Delhi, weather.'


def keyword(threshold):
    import sherpa_onnx
    files = {k:str(KWS/(k+'.onnx')) for k in ('encoder','decoder','joiner')}
    files.update(tokens=str(KWS/'tokens.txt'), keywords_file=str(KWS/'keywords.txt'))
    if not all(KWS.joinpath(name).is_file() for name in files.values()):
        raise FileNotFoundError()
    vocab = {s.rsplit(' ',1)[0] for s in (KWS/'tokens.txt').read_text(encoding='utf8').splitlines()}
    labels = set()
    for line in (KWS/'keywords.txt').read_text(encoding='utf8').splitlines():
        *pieces, label = line.split()
        if not pieces or not set(pieces) <= vocab:
            raise ValueError('Incompatible wake vocabulary')
        labels.add(label)
    if labels != {'@HEY_CHRONA','@HEY_ATC'}:
        raise ValueError('Regenerate both keywords')
    return sherpa_onnx.KeywordSpotter(**files, num_threads=1, keywords_score=1.5,
        keywords_threshold=threshold, num_trailing_blanks=1)


class InputGain:
    # Fast attack for loud frames, slow release between syllables. Limit
    # background amplification using the quietest recent microphone levels.
    def __init__(self):
        self.envelope = 0.
        self.noise = .0001
        self.multiplier = 1.
        self.history = deque(maxlen=150)
        self.frames = 0

    def process(self,frame):
        rms = float(np.sqrt(np.mean(frame*frame)))
        self.envelope = max(rms, self.envelope*.987)
        self.history.append(rms)
        self.frames += 1
        if self.frames % 12 == 0:
            self.noise = float(np.percentile(self.history,10))
        self.multiplier = max(1., min(36., .085/max(self.envelope,1e-6),
                                     .003/max(self.noise,1e-6)))
        return np.clip(frame*self.multiplier,-1.,1.)


class Endpoint:
    def __init__(self, settings):
        self.limit = RATE * settings.get('maxSeconds',25)
        self.wait = RATE * settings.get('timeout',5)
        self.threshold = settings.get('floor',.009)
        self.pause = RATE*settings.get('silenceMs',1000)/1000
        self.total = self.silent = self.voiced = 0

    def feed(self, frame):
        self.total += len(frame)
        if np.sqrt(np.mean(frame*frame)) >= self.threshold:
            self.voiced += len(frame)
            self.silent = 0
        else:
            self.silent += len(frame)
        if self.voiced >= .1*RATE:
            if self.silent >= self.pause or self.total >= self.limit:
                return 'speech'
        elif self.total >= self.wait:
            return 'silence'


class Audio:
    def __init__(self, emit):
        self.emit = emit
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.config = {}
        self.armed = self.wake = False
        self.capture = None
        self.cooldown = 0
        self.restart = threading.Event()
        self.tasks = Queue(1)
        self.model = self.loaded = None
        self.default=default_model()
        self.calibrate = False
        self.notice = {}
        self.spotter = self.params = self.phones = None
        self.test_until = self.level = self.raw_peak = self.candidates = 0
        self.gain = 1.
        self.workers = [threading.Thread(target=t, daemon=True) for t in (self.listen,self.recognize)]
        for worker in self.workers:
            worker.start()

    def pause_for_input(self):
        with self.lock:
            self.cooldown = float('inf')
            self.restart.set()

    def resume(self):
        with self.lock:
            if self.cooldown == float('inf'):
                self.cooldown = time.monotonic()+.6
                self.restart.set()

    def shutdown(self):
        self.stop.set()
        self.restart.set()
        for worker in self.workers:
            worker.join(.65)

    def status(self, key, value):
        if self.notice.get(key) != value:
            self.notice[key] = value
            self.emit('status',None,(key,value))

    def configure(self, armed, wake, config):
        with self.lock:
            if (self.armed,self.wake,self.config) != (armed,wake,config):
                self.restart.set()
            if self.wake and not wake and not self.capture:
                self.notice.pop('wakeStatus',None)
            self.armed,self.wake,self.config = armed,wake,dict(config)
            if not armed or not wake:
                self.test_until = 0
            if not armed:
                self.cooldown = 0
                self.calibrate = False
                if self.capture:
                    self.capture.cancel()
                    self.capture = None

    def begin(self, turn):
        with self.lock:
            self.capture = turn
            self.test_until = 0
            self.calibrate = False
            # Reuse the listening microphone for the shortcut to retain first syllables.
            if not self.wake or not self.notice.get('wakeStatus','').startswith('Listening'):
                self.restart.set()

    def cancel(self):
        with self.lock:
            if self.capture:
                self.capture.cancel()
            self.capture = None
            self.calibrate = False
            self.test_until = 0
            self.cooldown = time.monotonic()+.65
            self.restart.set()

    def listen(self):
        while not self.stop.is_set():
            self.restart.clear()
            if not self.armed or not (self.wake or self.capture or self.calibrate) or (
                    not self.capture and not self.calibrate and time.monotonic()<self.cooldown):
                self.level = 0
                self.status('mic','Closed')
                self.status('wakeStatus','Paused' if self.armed and self.wake else 'Wake off')
                self.restart.wait(.2)
                continue
            try:
                self.stream()
            except Exception:
                if self.restart.is_set():
                    continue
                self.level = 0
                self.status('wakeStatus','Input failed · retrying')
                self.status('mic','Input unavailable. Check Windows access and device.')
                with self.lock:
                    failed_turn = self.capture
                    self.capture = None
                    self.cooldown = time.monotonic()+.6
                if failed_turn:
                    self.emit('error',failed_turn,'Check Windows microphone permission and input device.')
                self.calibrate = False
                self.restart.wait(4)

    def stream(self):
        import sounddevice as sd
        import soxr
        cfg = self.config
        kws = None
        phone = personal = None
        pending = None
        checked = None
        next_check = 0.
        if self.wake and not self.capture and not self.calibrate:
            try:
                params = (cfg.get('threshold',.18), (KWS/'keywords.txt').stat().st_mtime_ns)
                if self.params != params:
                    self.spotter = keyword(params[0])
                    self.params = params
                kws = self.spotter
                spot = kws.create_stream()
                try:
                    if not self.phones or self.phone_threshold != params[0]:
                        self.phones = Phonetic(params[0])
                        self.phone_threshold = params[0]
                    else:
                        self.phones.reset()
                    phone = self.phones
                    self.status('detectors','Sherpa + phonetic verification')
                except Exception:
                    self.status('detectors','Sherpa only · run Setup-Assistant')
                try:
                    from personal_wake import load
                    personal=load()
                    if personal:
                        self.status('detectors',self.notice['detectors']+' + personal Chrona')
                except Exception:
                    self.status('detectors',self.notice['detectors']+' · recalibrate Chrona')
            except Exception:
                self.status('wakeStatus','Wake model unavailable. Use the shortcut.')
                self.status('mic','Closed')
                self.restart.wait(15)
                return
        device = cfg.get('device')
        self.status('wakeStatus','Starting' if kws else 'Capturing command or calibration')
        if cfg.get('deviceName') and device is not None:
            # Windows can renumber devices on reconnect. Never silently use a different one.
            inputs = sd.query_devices()
            matches = [i for i,d in enumerate(inputs) if d['max_input_channels'] and d['name']==cfg['deviceName']]
            if device not in matches:
                if len(matches)!=1:
                    raise OSError('Reselect microphone')
                device = matches[0]
        info = sd.query_devices(device, 'input')
        rate = int(info['default_samplerate'])
        converter = soxr.ResampleStream(rate,RATE,1,dtype='float32')
        buf = Queue(32)

        def callback(data,*_):
            try:
                buf.put_nowait(data[:,0].copy())
            except Full:
                pass

        history, samples = deque(maxlen=160), []
        raw_history=deque(maxlen=120)
        levels = deque(maxlen=140)
        wake = False
        turn = self.capture
        end = Endpoint(cfg)
        gain = InputGain()
        if self.restart.is_set() or not self.armed:
            return
        with sd.InputStream(samplerate=rate, device=device, blocksize=rate//50,
                            channels=1,dtype='float32',callback=callback):
            self.status('mic', 'Open · '+info['name']+' · '+str(rate)+' Hz')
            last_frame = time.monotonic()
            while self.armed and not self.restart.is_set() and not self.stop.is_set():
                try:
                    data = buf.get(timeout=.09)
                    last_frame = time.monotonic()
                except Empty:
                    if time.monotonic()-last_frame > 1.5:
                        raise OSError('No microphone frames')
                    continue
                frame = converter.resample_chunk(data)
                if not len(frame):
                    continue
                self.raw_peak=max(self.raw_peak,float(np.sqrt(np.mean(frame*frame))))
                # Sherpa uses spectral features. Keep its gain constant across
                # syllables. The endpoint, phonetic verifier and Whisper keep AGC.
                keyword_frame=np.clip(frame*4,-1.,1.) if kws and not turn else None
                raw=frame
                frame=gain.process(frame)
                if not turn and self.capture and not self.restart.is_set():
                    turn=self.capture
                    samples=list(raw_history)[-7:]
                    self.status('wakeStatus','Capturing command')
                self.gain=gain.multiplier
                self.level = max(self.level*.94,float(np.sqrt(np.mean(frame*frame))))
                if self.calibrate:
                    samples.append(float(np.sqrt(np.mean(frame*frame))))
                    if len(samples) >= 80:
                        self.calibrate = False
                        self.emit('floor',None,float(np.clip(np.percentile(samples,90)*3,.003,.08)))
                        return
                elif turn:
                    if turn.stopped.is_set():
                        return
                    samples.append(raw)
                    result = end.feed(frame)
                    if result:
                        with self.lock:
                            if self.capture is not turn or turn.stopped.is_set():
                                return
                            self.capture = None
                            self.cooldown = float('inf')
                        if result == 'silence' and not wake:
                            self.emit('cancel',turn,None)
                        else:
                            self.emit('processing',turn,None)
                            try:
                                self.tasks.put_nowait((turn,np.concatenate(samples),wake))
                            except Full:
                                self.emit('error',turn,'Speech model is busy. Try again shortly.')
                        return
                elif kws:
                    self.status('wakeStatus','Listening locally · Hey Chrona + Hey ATC')
                    raw_history.append(raw)
                    history.append(frame)
                    levels.append(float(np.sqrt(np.mean(frame*frame))))
                    label = None
                    spot.accept_waveform(RATE,keyword_frame)
                    while kws.is_ready(spot):
                        kws.decode_stream(spot)
                        label = kws.get_result(spot)
                        if label:
                            break
                    if personal and personal.feed(frame):
                        label='HEY_CHRONA'
                    if phone and not label:
                        candidate = phone.feed(frame)
                        if candidate:
                            self.candidates+=1
                            phone.reset()
                            if pending is None and checked is None and time.monotonic()>=next_check:
                                pending = .32*RATE
                        if pending is not None:
                            pending -= len(frame)
                            if pending<=0:
                                pending = None
                                recent = list(levels)[-80:]
                                if self.model and self.tasks.empty() and sum(level>.006 for level in recent)>=9:
                                    next_check = time.monotonic()+2.0
                                    checked = Queue(1)
                                    try:
                                        clip=np.concatenate(history)[-int(2.1*RATE):]
                                        self.tasks.put_nowait((None,clip,checked))
                                    except Full:
                                        checked = None
                        if checked is not None and not checked.empty():
                            label = checked.get_nowait()
                            checked = None
                    if label not in ('HEY_CHRONA','HEY_ATC'):
                        continue
                    if time.monotonic() < self.test_until:
                        self.emit('tested',None,label)
                        self.restart.wait(.65)
                        return
                    with self.lock:
                        if self.capture or not self.armed or self.restart.is_set():
                            return
                        self.capture = turn = Turn()
                    samples = list(raw_history)
                    turn.wake_end=sum(map(len,samples))
                    wake = True
                    self.status('wakeStatus','Capturing command')
                    if len(levels)>40:
                        end.threshold = max(end.threshold,min(.045,float(np.percentile(levels,15))*2.4))
                    self.emit('wake',turn,label)

    def recognize(self):
        failed = None
        while not self.stop.is_set():
            size = self.config.get('model') or self.default
            if self.armed and self.loaded != size and failed != size:
                self.status('speech','Loading '+size)
                try:
                    from faster_whisper import WhisperModel
                    self.loaded = None
                    self.model = WhisperModel(str(MODELS/size),device='cpu',compute_type='int8',
                                              cpu_threads=5,local_files_only=True)
                    self.loaded = size
                    self.status('speech',size+' · local CPU')
                except Exception:
                    failed = size
                    self.status('speech','Install '+size+' weights and restart.')
            try:
                turn, pcm, wake = self.tasks.get(timeout=.4)
            except Empty:
                continue
            if turn is None:
                try:
                    label = verify(self.model,pcm) if self.armed and self.wake and not self.capture else None
                except Exception:
                    label = None
                wake.put_nowait(label)
                del pcm
                continue
            try:
                if turn.stopped.is_set():
                    continue
                if size != self.loaded:
                    raise ValueError()
                text=transcribe(self.model,pcm,turn,wake,self.config.get('language'))
                if not turn.stopped.is_set():
                    self.emit('text',turn,text)
            except Exception:
                self.emit('error',turn,'Speech input failed. Check the local Whisper model.')
            finally:
                del pcm
