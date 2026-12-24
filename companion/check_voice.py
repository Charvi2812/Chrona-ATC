"""Offline SAPI test. Render speech to a memory stream, never to the speakers."""
from unittest.mock import patch
import threading
import win32com.client
from speech_output import Speaker

real = win32com.client.Dispatch
finished=threading.Event()
sizes=[]
voices=[]


def factory(name,*args,**kwargs):
    voice=real(name,*args,**kwargs)
    if name=='SAPI.SpVoice':
        stream=real('SAPI.SpMemoryStream')
        fmt=real('SAPI.SpAudioFormat')
        fmt.Type=18
        stream.Format=fmt
        voice.AllowAudioOutputFormatChangesOnNextSet=False
        voice.AudioOutputStream=stream
        voices.append(stream)
    return voice


def receive(kind,turn,result):
    assert result
    sizes.append(len(voices[-1].GetData()))
    finished.set()


if __name__=='__main__':
    with patch.object(win32com.client,'Dispatch',factory):
        speaker=Speaker(receive)
        try:
            speaker.say(object(),'Here is your email draft. Should I send it?')
            assert finished.wait(15) and sizes[0]>8000,sizes
            print('PASS speech to memory',sizes[0])
            speaker.say(object(),'Test. '*100)
            speaker.stop_voice()
        finally:
            speaker.shutdown()
        assert not speaker.is_alive()
