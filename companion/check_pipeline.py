"""Exercise the real microphone pipeline with two offline SAPI fixtures, no device or actions."""
from unittest.mock import patch
import threading
import time
import numpy as np
from audio import Audio
from check_speech import words
from core import route


def verify(voice,phrase):
    clip = np.pad(words(phrase+' open Notepad',voice),(0,16000))
    done = threading.Event()
    ready = threading.Event()
    results = []
    events = []

    class Feed:
        def __init__(self,**kw):
            self.callback = kw['callback']
            self.closed = threading.Event()

        def __enter__(self):
            def samples():
                i = 0
                while not self.closed.wait(.02):
                    chunk = np.zeros((320,1),dtype='float32')
                    if ready.is_set() and i < len(clip):
                        data = clip[i:i+320]
                        chunk[:len(data),0] = data
                        i += 320
                    self.callback(chunk)
            threading.Thread(target=samples,daemon=True).start()
            return self

        def __exit__(self,*args):
            self.closed.set()

    def emit(kind, turn, data):
        if kind=='status':
            if data[0]=='speech' and 'CPU' in data[1]:
                ready.set()
            if 'unavailable' in data[1]:
                print(data)
            return
        events.append(kind)
        if kind in ('text','error','cancel'):
            results.append(route(data or ''))
            done.set()

    with patch('sounddevice.query_devices',return_value={'name':'SAPI fixture','default_samplerate':16000}), \
            patch('sounddevice.InputStream',Feed):
        audio = Audio(emit)
        try:
            audio.configure(True, True, {'model':'base','threshold':.12})
            assert done.wait(25), audio.notice
            print('Synthetic voice',voice,phrase,events,ascii(results))
            assert events==['wake','processing','text']
            return results==[('notepad','')]
        finally:
            audio.configure(False,False,{})
            audio.shutdown()


if __name__=='__main__':
    results=[]
    for voice in (0,1):
        for phrase in ('Hey Chrona','Hey ATC','Hey A T C'):
            results.append(verify(voice,phrase))
    assert all(results), results
