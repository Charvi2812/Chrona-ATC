import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage,QPainter
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from audio import Endpoint
from core import Turn,route,find_music,trim
from overlay import Motion, Logo, paint_logo
from channel import endpoint,local_answer


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_only_explicit_local_actions(self):
        for text in ['open Notepad!','notepad kholo','नोटपैड खोलो','Open Note Pad']:
            self.assertEqual(route(text)[0],'notepad')
        for text in ['how do I open Notepad?', "don't open Notepad", 'notepad mat kholo',
                     'open c:/note.exe','search a;shutdown','open notepad then run cmd',
                     'Play song on Spotify','Spotify par song bajao','open https://example.com','Hello there']:
            self.assertNotIn(route(text)[0],('music','search','notepad'))
        self.assertEqual(route('Delhi ke baare mein search karo'),('search','delhi'))
        self.assertEqual(route('Play Guzarish song'),('music','guzarish'))
        self.assertEqual(route('डेडलॉक क्या है?')[0],'question')
        self.assertEqual(route('Deadlock easy language mein samjha do')[0],'question')

    def test_silence_and_continuous_command(self):
        gate = Endpoint({})
        quiet = np.zeros(320,dtype='float32')
        for i in range(250):
            result = gate.feed(quiet)
        self.assertEqual(result,'silence')
        gate = Endpoint({})
        for i in range(30):
            gate.feed(quiet+.06)
        for i in range(49):
            self.assertIsNone(gate.feed(quiet))
        self.assertEqual(gate.feed(quiet),'speech')
        self.assertEqual(trim('Hey Chrona, open Notepad',True),'open Notepad')
        self.assertEqual(trim('open Notepad',True),'open Notepad')
        self.assertEqual(trim('Hey Chrona!',True),'')

    def test_rich_answer_and_navigation(self):
        from answer_view import public_link,structured
        self.assertTrue(public_link('https://www.amazon.in/dp/B000000001'))
        for bad in ('javascript:alert(1)','https://127.0.0.1','https://a.example@evil.org/',
                    'https://open.spotify.com/','file:///C:/example','spotify:track:id'):
            self.assertFalse(public_link(bad))
        text,images=structured('## Title\n<script>1</script>',dict(products=[
            dict(name='One',price=42,image='https://m.media-amazon.com/images/test.jpg'),
            dict(name='Two',price=50,image='https://localhost/test.jpg')]))
        self.assertEqual(len(images),1)
        logo=Logo(True)
        logo.answer('Question',text,choices=[('Add input',lambda:None)])
        reader=logo.card.reader
        self.assertIn('<table',reader.document().toHtml())
        self.assertNotIn('<script>',reader.document().toHtml())
        self.assertLessEqual(logo.card.width(),logo.card.area.width())
        logo.card.pin.click()
        logo.card.remaining=.01
        logo.card.expire()
        self.assertTrue(logo.card.isVisible())
        logo.dismiss()

    def test_dual_commands(self):
        for prefix in ('Hey A. T. C.','Hey ATC','हे ए टी सी','Hey Chrona','HAC'):
            self.assertEqual(route(trim(prefix+', Open Notepad',True))[0],'notepad')
        for text in ('Delhi ka weather batao','Amazon pe 600 rupees ke andar red hoodie search karo',
                     'search red hoodie under 600 rupees','write a python script','draft an email'):
            self.assertEqual(route(text)[0],'question')
        for text in ('Cancel','Stop','leave it','rehne do'):
            self.assertEqual(route(text)[0],'stop')
        self.assertEqual(route('open Spotify')[0],'note')
        for text in ('s p o t i f y','play on Spotify','https://spoti.fi/x'):
            self.assertEqual(route(text)[0],'note')

    def test_input_failure_reconnect(self):
        from audio import Audio
        available=threading.Event()
        errors=[]
        def sink(kind,turn,data):
            if kind=='status' and data[0]=='mic':
                if 'unavailable' in data[1]:
                    errors.append(True)
                if data[1].startswith('Open'):
                    available.set()
        class Virtual:
            def __init__(self,**kwargs): pass
            def __enter__(self): return self
            def __exit__(self,*args): pass
        with patch('audio.keyword') as load, patch.object(Audio,'recognize'), \
             patch('sounddevice.InputStream',Virtual),patch('sounddevice.query_devices',
                side_effect=[OSError('disconnected'),dict(default_samplerate=44100,name='Fixture')]):
            audio=Audio(sink)
            try:
                audio.configure(True,True,{})
                self.assertTrue(available.wait(7),audio.notice)
                self.assertEqual(errors,[True])
                load.assert_called_once()
            finally:
                audio.configure(False,False,{})
                audio.shutdown()

    def test_card_buttons_and_auto_dismiss(self):
        from PySide6.QtWidgets import QPushButton
        logo=Logo(True)
        logo.setAttribute(Qt.WA_DontShowOnScreen)
        card=logo.card
        logo.answer('Question','**Answer**')
        buttons={b.text():b for b in card.findChildren(QPushButton)}
        with patch.object(QApplication,'clipboard') as clipboard:
            buttons['Copy'].click()
            clipboard.return_value.setText.assert_called_once_with('**Answer**')
        buttons['×'].click()
        self.assertFalse(card.isVisible())
        logo.answer('Question','Answer')
        with patch.object(card,'underMouse',return_value=False),patch.object(card,'isActiveWindow',return_value=False):
            card.remaining=.01
            card.expire()
        self.assertFalse(card.isVisible())

    def test_spoken_initials(self):
        from phonetic import wake_label
        for phrase in ('Hey A T C','A-T-C','Hey ATC!','Hey, ATC open Notepad'):
            self.assertEqual(wake_label(phrase),'HEY_ATC')
        for phrase in ('watch this','catch','the match','hey eighty','Hey Tony','Hey Siri'):
            self.assertIsNone(wake_label(phrase))

    def test_input_gain(self):
        from audio import InputGain,Endpoint
        gain=InputGain()
        gate=Endpoint({'floor':.0097})
        for _ in range(40):
            gate.feed(gain.process(np.full(320,.00001,dtype='float32')))
        self.assertEqual(gate.voiced,0)
        for _ in range(15):
            gate.feed(gain.process(np.full(320,.002,dtype='float32')))
        self.assertGreater(gate.voiced,1500)
        self.assertLessEqual(abs(gain.process(np.ones(320,dtype='float32'))).max(),1)
        for _ in range(55):
            result=gate.feed(gain.process(np.full(320,.00001,dtype='float32')))
        self.assertEqual(result,'speech')

    def test_rearm_and_configurable_silence(self):
        from audio import Audio
        import time
        with patch.object(Audio,'listen'), patch.object(Audio,'recognize'):
            audio=Audio(lambda *_:None)
            audio.cooldown=float('inf')
            audio.resume()
            self.assertLess(audio.cooldown,time.monotonic()+1)
            audio.shutdown()
        end=Endpoint({'silenceMs':400})
        end.feed(np.ones(3200,dtype='float32'))
        self.assertEqual(end.feed(np.zeros(6400,dtype='float32')),'speech')

    def test_music_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as d:
            with patch('core.HOME',Path(d)):
                for n in (1,2):
                    (Path(d)/f'{n} - Guzarish.mp3').touch()
                self.assertEqual(len(find_music(d,'guzaarish',threading.Event())),2)
                self.assertFalse(find_music(d,'xyz',threading.Event()))

    def test_atomic(self):
        launched = []
        turn = Turn()
        threads = [threading.Thread(target=turn.once,args=(lambda:launched.append(True),)) for _ in range(20)]
        for job in threads:
            job.start()
        for job in threads:
            job.join()
        self.assertEqual(launched,[True])
        turn = Turn()
        turn.cancel()
        self.assertFalse(turn.once(lambda:launched.append(False)))

    def test_direction_and_settle(self):
        m=Motion()
        m.enter('listening',0)
        for n in range(1,61):
            m.advance(n/60)
        before=m.angle
        self.assertAlmostEqual(m.speed,155,places=1)
        m.enter('processing',1)
        self.assertEqual(m.angle,before)
        m.advance(1.016)
        self.assertGreater(m.angle,before)
        for n in range(2,61):
            m.advance(1+n/60)
        self.assertAlmostEqual(m.speed,-224,places=1)
        m.enter('answer',2)
        m.advance(2.231)
        self.assertEqual(m.angle,0)
        m.reduced=True
        m.enter('processing',3)
        m.advance(4)
        self.assertEqual(m.angle,0)

    def test_render(self):
        logo=Logo()
        self.assertEqual(hashlib.sha256(Path(__file__).with_name('CHRONA.webp').read_bytes()).hexdigest(),
                         '5db33bef9cdc63214f14f9f5565025d43c8ec5fdf0aae1d28c9012fbfd705c82')
        def frame(angle,background,art):
            canvas=QImage(132,132,QImage.Format_ARGB32)
            canvas.fill(background)
            with QPainter(canvas) as p:
                paint_logo(p,logo.image,angle,art=art)
            return np.frombuffer(canvas.bits(),dtype=np.uint8).reshape(132,132,4).copy()
        for bg in (0xfffafafa,0xff101012):
            back=frame(0,bg,False)
            for angle in (0,30,90,145,180,233,270,330):
                self.assertTrue(np.array_equal(back,frame(angle,bg,False)))
                y,x=np.where((back!=frame(angle,bg,True)).any(2))
                self.assertGreater(len(x),600)
                self.assertGreater(min(x.min(),y.min()),5)
                self.assertLess(max(x.max(),y.max()),126)
                self.assertLess(abs((x.min()+x.max())/2-66),4)
                self.assertLess(abs((y.min()+y.max())/2-66),4)
        logo.enter('listening')
        self.assertFalse(logo.card.isVisible())
        logo.enter('processing')
        self.assertFalse(logo.card.isVisible())
        logo.enter('done')
        logo.motion.start-=.61
        logo.tick()
        self.assertFalse(logo.isVisible())
        self.assertFalse(logo.card.isVisible())
        logo.answer('Test','Short.')
        logo.motion.start-=.3
        logo.tick()
        self.assertEqual(logo.motion.angle,0)
        self.assertTrue(logo.card.isVisible())
        logo.answer('Test','Long text '*500)
        self.assertLessEqual(logo.card.height_goal,logo.card.area.height()*.55)
        logo.dismiss()
        self.assertFalse(logo.timer.isActive())

    def test_no_insecure_remote(self):
        with patch.dict(os.environ,CHRONA_ASSISTANT_API='http://other.example'):
            with self.assertRaises(ValueError): endpoint()

    def test_model_is_text_only(self):
        with patch('channel.httpx.Client') as client:
            response = client.return_value.__enter__.return_value.stream.return_value.__enter__.return_value
            response.iter_lines.return_value=['{"message":{"content":"open Notepad"},"done":true}']
            events=[]
            local_answer(Turn(),'Explain this',lambda k,t,v:events.append((k,v)))
            self.assertEqual(events,[('part','open Notepad'),('end',None)])
            response.iter_lines.return_value=['invalid']
            with self.assertRaises(ValueError):
                local_answer(Turn(),'Explain',lambda *_:None)
            response.iter_lines.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):
                local_answer(Turn(),'Explain',lambda *_:None)
