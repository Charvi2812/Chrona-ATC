"""Offline ASR policy and app-launch tests. No actual app or microphone."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock
import numpy as np
import dialogue
from core import route,Turn,trim
import windows_apps as apps
from transcription import prepare,transcribe

SAMPLE=np.random.default_rng(34).normal(0,.01,32000).astype('float32')


def result(text,language,probability=.9,logprob=-.28):
    return [SimpleNamespace(text=text,avg_logprob=logprob,no_speech_prob=.005)],SimpleNamespace(
        language=language,language_probability=probability)


class Voice(unittest.TestCase):
    def test_wake_with_pause_and_continuous(self):
        silence=np.zeros(6400,dtype='float32')
        wake=SAMPLE[:11000]*2
        samples=np.concatenate([silence,wake,silence,SAMPLE,silence])
        data,cut=prepare(samples,20000)
        self.assertTrue(cut)
        self.assertGreater(len(data),len(SAMPLE))
        self.assertLess(len(data),len(samples))
        self.assertFalse(prepare(SAMPLE,14000)[1])
        self.assertFalse(prepare(samples,0)[1])

    def test_silence_and_quiet(self):
        self.assertIsNone(prepare(np.zeros(16000))[0])
        sample,_=prepare(SAMPLE*.12)
        self.assertGreater(sample.std(),.025)
        self.assertLess(np.abs(sample).max(),1)
        self.assertIsNone(prepare(np.full(22000,np.nan))[0])

    def test_prefix(self):
        self.assertEqual(trim('Hange, Chrona. Aur bhai kaisa hai?',True),'Aur bhai kaisa hai?')
        self.assertEqual(trim('How is Chrona doing?',False),'How is Chrona doing?')

    def test_language(self):
        for text in ['Aur bhai kesa h?', 'Aur bhai kaisa hai?', 'और भाई कैसा है?', 'Bhai, open VS Code', 'Kaisa chal raha hai?']:
            self.assertEqual(dialogue.language(text),'hinglish')
        self.assertEqual(dialogue.language('Explain artificial intelligence in simple words'),'english')
        self.assertEqual(dialogue.language('Bhai, English mein bata'),'english')
        self.assertFalse(dialogue.acceptable('Hello! How can I help you today?', 'hinglish'))

    def test_recovery(self):
        mock=Mock()
        mock.transcribe.side_effect=[result('Hange, Chrona. Kase o merwaii','en',.4,-.9),
                                     result('Aur bhai kaisa hai?','hi')]
        turn=Turn()
        self.assertEqual(transcribe(mock,SAMPLE,turn,True),'Aur bhai kaisa hai?')
        self.assertEqual(turn.speech,'hi')
        self.assertEqual(mock.transcribe.call_args.kwargs['language'],'hi')
        self.assertEqual(mock.transcribe.call_args.kwargs['task'],'transcribe')

    def test_uncertain_actions(self):
        mock=Mock()
        mock.transcribe.side_effect=[result('something','en',.32,-1.1), result('Open Spotify','hi')]
        turn=Turn()
        transcribe(mock,SAMPLE,turn)
        self.assertTrue(turn.unclear)
        mock.reset_mock()
        turn.cancel()
        self.assertEqual(transcribe(mock,SAMPLE,turn),'')
        mock.transcribe.assert_not_called()

    def test_confident_single_pass(self):
        mock=Mock()
        mock.transcribe.return_value=result('Hey Chrona, explain cloud computing.','en')
        turn=Turn()
        self.assertEqual(transcribe(mock,SAMPLE,turn,True),'explain cloud computing.')
        self.assertEqual(mock.transcribe.call_count,1)
        self.assertEqual(turn.speech,'en')


class Apps(unittest.TestCase):
    def setUp(self):
        self.items=[apps.Application('Visual Studio Code','vscode.exe'),apps.Application('Spotify','spotify.exe'),
                    apps.Application('Google Chrome','chrome.exe'),apps.Application('Word','word.exe')]

    def test_explicit(self):
        for phrase,index in [('open VS Code',0),('Open V.S. Code',0),('Open Visual Studio Code',0),
                    ('please launch Spotify',1),('Spotify kholo',1),('Open Spotify app',1),
                    ('ओपन स्पॉटिफाई',1),('वी एस कोड खोल दो',0),('chrome khol do',2),
                    ('Bhai, Chrome open karo',2),('Open MS Word',3)]:
            cmd,name=route(phrase)
            if index==1:
                self.assertEqual(cmd,'note',phrase)
                continue
            self.assertEqual(cmd,'app',phrase)
            self.assertEqual(apps.resolve(name,self.items),[self.items[index]],phrase)

    def test_bare_and_conflict(self):
        c=apps.Catalog()
        c.apps=self.items
        self.assertTrue(c.bare('VS Code'))
        self.assertFalse(c.bare('Spotify'))
        self.assertFalse(c.bare('Word'))
        self.assertFalse(c.bare('explain VS Code'))
        self.assertFalse(c.bare('open Spotify and play'))
        self.items.append(apps.Application('Spotify','duplicate.exe'))
        self.assertFalse(c.bare('Spotify'))
        self.assertFalse(apps.resolve('Spotfy',self.items))
        self.assertIn('Spotify',apps.suggestions('Spotfy',self.items))

    def test_reject(self):
        for phrase in ['open Spotify and play a song','do not open Spotify','What is VS Code?',
                       'open https://example.com','open '+r'C:\foo.exe','Open Spotify --help',
                       'open calculator & shutdown','Spotify mat kholo','मत खोलो','play on Spotify',
                       'open profile','open settings','open agents','open uninstall tool',
                       'open spotify; echo hi','open powershell -Command test','open Notepad and run script']:
            cmd,name=route(phrase)
            self.assertFalse(cmd=='app' and apps.resolve(name,self.items),phrase)
            self.assertNotEqual(cmd,'notepad',phrase)

    def test_trusted_only(self):
        with patch('windows_apps.os.startfile') as start, patch('windows_apps.subprocess.Popen') as popen:
            for exe in ['http://host','foo.lnk',r'C:\tmp\bad.exe',r'C:\foo.exe /arg',r'\\remote\app.exe']:
                with self.assertRaises(ValueError):
                    apps.launch(apps.Application('Unsafe',exe))
            start.assert_not_called()
            popen.assert_not_called()
            app=apps.Application('Calculator',package='Microsoft.WindowsCalculator_8wekyb3d8bbwe!App')
            turn=Turn()
            self.assertTrue(turn.once(lambda:apps.launch(app)))
            self.assertFalse(turn.once(lambda:apps.launch(app)))
            start.assert_called_once_with('shell:AppsFolder\\'+app.package)
