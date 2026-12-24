"""No hardware capture or network in these regression tests."""
import unittest
from unittest.mock import patch,MagicMock
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PIL import Image
from assistant import Assistant,Logo
import screen_capture as cap
from dialogue import plan,language,acceptable,HI,EN


class Commands(unittest.TestCase):
    def test_languages(self):
        for cmd in ('Bhai mujhe DBMS mein normalization samjha de','Kya haal hai bhai?',
                    'इस पेज को समझाओ','Bro ye code run kyu nahi ho raha','Ab Hinglish mein samjha'):
            self.assertEqual(language(cmd),HI,cmd)
        for cmd in ('English mein bata','Explain that again','Explain artificial intelligence in simple words',
                    'Respond in Spanish','¿Qué hora es?','अंग्रेजी में बताओ'):
            self.assertEqual(language(cmd,HI),EN,cmd)
        self.assertEqual(language('Why?',HI),HI)
        self.assertTrue(acceptable('Use '+chr(96)+'नमस्ते'+chr(96)+' in code. x = π × r²',EN))
        for wrong in ['यह एक सवाल है','مرحبا','你好','Hola, cómo estás','Bonjour']:
            self.assertFalse(acceptable(wrong,HI))
            self.assertFalse(acceptable(wrong,EN))

    def test_requests(self):
        for text in ['analyse this page','Explain this screen','What am I looking at?',
                     'Read this screen and summarize it','Explain what is written here',
                     'Solve the question on my screen','Explain this code','Find the error in this code',
                     'Explain this diagram','Summarize this PDF page','Explain this presentation slide',
                     'Is page ko analyse kar','Bhai ye kya likha hua hai','Bhai ye question solve karde',
                     'Ye code samjha de','Isme error kya aa raha hai','Is diagram ko easy language mein samjha',
                     'Jo screen pe dikh raha hai usko explain kar','Is page ke short notes bana de',
                     'Is question ka 8 marks ka answer bana de','Ye website kis baare mein hai?',
                     'Ab naya page analyse kar','इस स्क्रीन पर क्या लिखा है','यह कोड समझा दो',
                     'Walk me through this graph','Explain this entire webpage']:
            self.assertEqual(plan(text)['action'],'capture',text)
        self.assertTrue(plan('Explain this entire webpage')['full'])
        self.assertEqual(plan('Is question ka 8 marks ka answer bana de')['length'],'8 marks')

    def test_negative(self):
        for text in ['hello','Hey Chrona','what is a screen','never analyze this page','what is code',
                     'how to analyse this screen','What is a PDF?','how does screen capture work?',
                     'What is the current weather?', 'write a program to read this screen',
                     'explain screen resolution','explain my screen time','Can you access my screen?',
                     'What does the phrase "read this screen" mean?', 'इस पेज को मत पढ़ो',
                     'Please explain how to take a screenshot','what is new in Python programming?',
                     'What is the current error rate of SSDs?', 'How can I read this PDF?', 'what is the current time window?']:
            self.assertNotEqual(plan(text)['action'],'capture',text)
        self.assertEqual(plan('Explain this')['action'],'clarify')

    def test_follow(self):
        for text in ['Iske important questions bana de','Bhai isko thoda aur easy karke samjha',
                     'Iska 8 marks ka answer bana de','English mein bata','Explain that again',
                     'Iska answer exam ke according bata','Ab Hinglish mein samjha','Thoda easy karke bata']:
            self.assertEqual(plan(text,True)['action'],'follow',text)

    def test_size_and_privacy(self):
        for img in [Image.new('RGB',(200,200),'black'),Image.new('RGB',(150,150),'white')]:
            with self.assertRaises(cap.CaptureError):
                cap.encode([img])
        for title in ['Windows Security','Sign In','My passwords','Checkout','Chrona ATC','API.env']:
            self.assertTrue(cap.BLOCK.search(title))
        with patch.object(cap,'target',return_value=(2,2,'test','test')),patch.object(cap.user,'PrintWindow') as native:
            from core import Turn
            with self.assertRaises(cap.CaptureError):
                cap.capture((1,2,'test','test'),Turn(),False,None)
            native.assert_not_called()

    def test_no_idle_or_unrelated_capture(self):
        app=QApplication.instance() or QApplication([])
        with patch('assistant.Audio') as audio,patch('assistant.Link') as link,patch('assistant.Native'), \
             patch('assistant.unlocked',return_value=True),patch('assistant.Speaker'),patch('assistant.run') as worker, \
             patch('assistant.screen_capture.target',return_value=(1,2,'test','test')):
            logo=Logo(True)
            for widget in (logo,logo.card):
                widget.setAttribute(Qt.WA_DontShowOnScreen)
            audio.return_value.level=0.
            audio.return_value.gain=1.
            audio.return_value.notice={}
            link.return_value.status={}
            link.return_value.online=False
            a=Assistant(logo)
            worker.reset_mock()
            try:
                a.link.online=True
                a.link.permission='test'
                a.link.scope='example'
                a.link.status={}
                a.audio.notice={}
                a.audio.level=0
                a.audio.gain=1
                a.cfg={'screenConsent':'test','speak':False}
                a.handle('armed',None,(True,True))
                a.trigger()
                worker.assert_not_called()
                a.handle('text',a.turn,'What is a database?')
                worker.assert_not_called()
                a.cancel()
                a.trigger()
                a.handle('text',a.turn,'Explain this screen')
                worker.assert_called_once()
                a.cancel()
                a.cfg['screenConsent']=None
                a.trigger()
                a.handle('text',a.turn,'Explain this screen')
                worker.assert_called_once()
            finally:
                a.shutdown()
