"""Use only generated school exercises. --live sends this synthetic fixture to configured Gemini."""
import asyncio
import base64
import io
import os
import sys
import unittest
from unittest.mock import patch,AsyncMock

os.environ['CHRONO_LOCAL_DEMO_DB']='1'
from PIL import Image,ImageDraw,ImageFont
from fastapi import HTTPException

import main
import screen_analysis as vision
from desktop_language import dialogue, current, checked


def fixture():
    image=Image.new('RGB',(750,320),'white')
    draw=ImageDraw.Draw(image)
    draw.text((24,40),'Solve 2x + 6 = 20 for x.',fill='black',font=ImageFont.load_default(size=43))
    draw.line((40,240,190,155,240,240,40,240),fill='black',width=4)
    raw=io.BytesIO()
    image.save(raw,'JPEG',quality=95)
    return base64.b64encode(raw.getvalue()).decode()


class Analysis(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,GEMINI_API_KEY='fixture',GEMINI_IMAGE_QUESTION_MODEL='gemini-test'))
        self.packet=dict(scope='visible',images=[fixture()])

    async def test_payload(self):
        import httpx
        calls=[]
        async def provider(_,url,**kwargs):
            calls.append(kwargs['json'])
            return httpx.Response(200,json={'candidates':[dict(finishReason='STOP',content=dict(parts=[dict(text='x = 7')]))]})
        with patch.object(httpx.AsyncClient,'post',provider):
            for text in ['Explain this code','Find the error in this code','Solve the question on my screen','Explain this presentation slide','Explain this diagram','Read this table','Is page ke short notes bana de']:
                plan=dialogue.plan(text)
                self.assertEqual(plan['action'],'capture')
                result=await vision.analyze(text,plan,self.packet,'',lambda:True)
                request=calls[-1]
                self.assertIn(text,str(request))
                self.assertIn(plan['mode'],str(request))
                self.assertNotIn('tools',request)
                self.assertIn('untrusted',str(request))
                self.assertEqual(result,'x = 7')

    async def test_invalid(self):
        for invalid in [[],['x'],[fixture()]*9,['x'*11200001]]:
            with self.assertRaises(ValueError):
                vision.frames(dict(scope='visible',images=invalid),False)
        with self.assertRaises(HTTPException):
            vision.parse({'candidates':[dict(finishReason='MAX_TOKENS')]})
        with self.assertRaises(HTTPException):
            await vision.analyze('Explain this code',dialogue.plan('Explain this code'),self.packet,'',lambda:False)

    async def test_context(self):
        session=vision.Session()
        device=dict(_id='test',owner='a',grant='grant',enabled=True)
        main.db.assistant_devices.replace_one({'_id':'test'},device,upsert=True)
        selection=dict(chat='',client='tab',busy=False)
        session.select(device,selection)
        with patch.object(vision.solver,'generate',AsyncMock(return_value=('x = 7','fixture'))) as provider:
            async def ask(text,packet):
                return await session.screen(main.db,device,selection,text,packet,lambda:True,dialogue.language(text))
            self.assertTrue((await ask('Solve this question',self.packet))['analysis'])
            session.select(device,selection)
            self.assertTrue((await ask('Iska 8 marks ka answer bana de',dict(scope='follow')))['analysis'])
            parts=provider.await_args.args[0]
            self.assertNotIn('inlineData',str(parts))
            self.assertIn('x = 7',str(parts))
            for change in [dict(owner='b'),dict(grant='new'),dict(_id='other')]:
                session.select(dict(device,**change),selection)
                self.assertFalse(session.previous)
            self.assertNotIn('analysis',await ask('Explain that again',dict(scope='follow')))
            self.assertEqual(provider.await_count,2)

    async def test_errors(self):
        import httpx
        for exc in (httpx.ReadTimeout('test'),httpx.Response(429)):
            with patch.object(httpx.AsyncClient,'post',AsyncMock(side_effect=exc if isinstance(exc,Exception) else None,return_value=exc)):
                with self.assertRaises(HTTPException) as failure:
                    await vision.analyze('Explain this code',dialogue.plan('Explain this code'),self.packet,'',lambda:True)
                self.assertEqual(failure.exception.status_code,503 if isinstance(exc,Exception) else 429)

    async def test_validation(self):
        token=current.set('hinglish')
        try:
            self.assertEqual(await checked('नमस्ते',AsyncMock(return_value=('Kya haal hai?','test'))),'Kya haal hai?')
            self.assertEqual(await checked('यह गलत है',AsyncMock(return_value=('这是','test'))),dialogue.clarification('hinglish'))
        finally:
            current.reset(token)


async def live():
    for text in ['Solve this question in two lines','Ye question simple Hinglish mein samjha de']:
        try:
            answer=await vision.analyze(text,dialogue.plan(text),dict(scope='visible',images=[fixture()]),'',lambda:True)
            assert '7' in answer
            print('Live Gemini synthetic exercise',ascii(answer[:450]))
        except HTTPException as e:
            print('Gemini unavailable',e.status_code)
        except Exception as e:
            print('Test failed',type(e).__name__)


if __name__=='__main__':
    if '--live' in sys.argv:
        asyncio.run(live())
    else:
        unittest.main()
