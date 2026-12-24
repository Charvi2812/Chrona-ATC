"""Smoke-test the real Windows event loop. No keystrokes, mic, account or audible playback."""
import ctypes
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
import wave

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QEvent
from assistant import Assistant,Logo,Turn


def run():
    app = QApplication([])
    from PySide6.QtMultimedia import QMediaDevices
    print('Audio available',not QMediaDevices.defaultAudioOutput().isNull())
    with patch('assistant.Audio.listen'), patch('assistant.Audio.recognize'), patch('assistant.Link.run'):
        logo=Logo()
        logo.setAttribute(Qt.WA_DontShowOnScreen)
        logo.card.setAttribute(Qt.WA_DontShowOnScreen)
        a=Assistant(logo)
        try:
            a.cfg={'speak':False}
            a.link.online=True
            a.handle('armed',None,(True,False))
            assert a.native.registered==3, 'Ctrl+F3 busy or session not unlocked'
            for expected in ('listening','hidden'):
                ctypes.windll.user32.PostMessageW(a.native.hwnd,0x312,7203,0)
                app.processEvents()
                assert logo.motion.state==expected
            a.trigger()
            turn=a.turn
            a.handle('processing',turn,None)
            a.suspend(True)
            assert turn.stopped.is_set() and not a.native.registered and not a.audio.armed
            a.handle('text',turn,'open notepad')
            assert logo.isHidden()
            a.suspend(False)
            a.handle('armed',None,(True,False))
            a.trigger()
            turn=a.turn
            a.handle('armed',None,(False,False))
            assert not a.armed and not a.native.registered and turn.stopped.is_set()
            a.handle('armed',None,(True,True))
            a.cfg={'allow':True,'speak':False}
            a.refresh()
            times=[]
            for label in ['HEY_CHRONA','HEY_ATC']*5:
                turn=Turn()
                start=time.perf_counter()
                a.event.emit('wake',turn,label)
                app.processEvents()
                assert logo.motion.state=='listening'
                times.append(1000*(time.perf_counter()-start))
                a.handle('processing',turn,None)
                a.handle('text',turn,'Explain supervised learning')
                assert a.title=='Explain supervised learning'
                a.handle('cloud',turn.id,('part','**Example**'))
                a.audio.cooldown=float('inf')
                a.handle('cloud',turn.id,('end',dict(text='**Example**',chat='a'*24,ask=True)))
                assert logo.card.isVisible() and a.audio.cooldown<float('inf')
            from PySide6.QtTest import QTest
            a.cancel()
            a.trigger()
            initial=a.turn
            a.handle('processing',initial,None)
            a.handle('cloud',initial.id,('end',dict(text='Send email?',chat='a'*24,mail='approve',ask=True,replyTo='b'*32)))
            assert not logo.windowFlags() & Qt.WindowTransparentForInput
            QTest.mouseClick(logo,Qt.LeftButton)
            assert a.turn is not initial and logo.motion.state=='listening'
            a.handle('processing',a.turn,None)
            a.handle('text',a.turn,'Yes.')
            packet=list(a.link.out.queue)[-1]
            assert packet['replyTo']=='b'*32 and packet['chat']=='a'*24
            a.handle('cloud',a.turn.id,('end',dict(text='Address?',chat='a'*24,mail='recipient',ask=True,replyTo='c'*32)))
            QTest.mouseClick(logo,Qt.LeftButton)
            a.handle('processing',a.turn,None)
            a.handle('text',a.turn,'alice at example dot org')
            assert 'alice@example.org' in logo.card.text and '8 seconds' in logo.card.text
            a.cancel()
            print('PASS logo click, scoped yes, address preview and cancel')
            print('Warm Qt event to visible state ms',round(min(times),2),round(max(times),2))
            a.cancel()
            print('PASS real registration, cancel, simulated lock, revocation, late result')
            with tempfile.TemporaryDirectory() as tmp:
                fixture = Path(tmp)/'Guzarish.wav'
                with wave.open(str(fixture),'wb') as sample:
                    sample.setparams((1,2,16000,0,'NONE','NONE'))
                    sample.writeframes(bytes(64000))
                a.handle('armed',None,(True,False))
                a.turn=Turn()
                a.finished=False
                a.music(a.turn,[fixture],'guzarish')
                print('Starting local media test',a.armed, a.turn.used)
                start=time.monotonic()
                while not a.finished and time.monotonic()-start<10:
                    a.handle('armed',None,(True,False))
                    app.processEvents()
                    time.sleep(.01)
                print('State',logo.motion.state, a.armed, a.player and a.player.position(),a.player and a.player.errorString())
                assert logo.motion.state=='done' and not logo.card.isVisible(),logo.motion.state
                print('PASS silent WAV playback confirmed by Qt and no success card')
                a.stop_music()
                app.sendPostedEvents(None,QEvent.DeferredDelete)
                app.processEvents()
        finally:
            a.shutdown()


if __name__=='__main__':
    run()
