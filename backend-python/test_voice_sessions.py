"""Shared service, fake accounts and isolated provider responses."""
import asyncio
import json
import os
import time
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

os.environ['CHRONO_LOCAL_DEMO_DB']='1'
import main
import test_amazon
from companion_api import Presence
from voice_sessions import VoiceSessions, excluded, streamed_reply


class Integration(unittest.TestCase):
    def setUp(self):
        if self._testMethodName=='test_deltas_and_fallback':
            return
        fixture = test_amazon.ShoppingTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.user = fixture.user
        self.device = {'_id':uuid4().hex,'owner':self.user['_id'],'enabled':True,'grant':'fixture'}
        main.db.assistant_devices.insert_one(self.device)
        self.selection = {'chat':fixture.chat,'busy':False}
        self.sessions = VoiceSessions(main.db,main.chat_service,main.now,main.memories_from_message)

    def ask(self,text,turn=None):
        return asyncio.run(self.sessions.answer(self.device,turn or uuid4().hex,text,self.selection,AsyncMock(),lambda:True))

    def test_parity_context_idempotency_and_conflict(self):
        r = self.fixture.ask('Explain supervised learning')
        uri = '/api/conversations/'+self.fixture.chat
        pair = [dict(role='user',text='Explain supervised learning'),dict(role='assistant',text=r['reply'])]
        def save(pair):
            return self.fixture.client.put(uri,headers=self.fixture.headers,json={'messages':pair,'revision':0}).json()
        self.assertEqual(save(pair)['revision'],1)
        turn = uuid4().hex
        self.assertEqual(self.ask('Last prompt, an example of that?',turn)['text'],r['reply'])
        self.assertIn('supervised learning',str(self.fixture.model.call_args))
        self.assertIn('already',self.ask('An example of that?',turn)['text'])
        self.assertTrue(save(pair)['reload'])
        messages = self.fixture.client.get(uri,headers=self.fixture.headers).json()['messages']
        self.assertEqual(len(messages),6)
        self.assertEqual(messages[2]['content'],'Last prompt, an example of that?')
        self.selection['chat']=self.fixture.new_user()[2]
        with self.assertRaises(ValueError):
            self.ask('different account')

    def test_gates_and_multi_step(self):
        self.assertEqual(self.ask('compare two Amazon products')['target'],'addons')
        self.fixture.connect(False)
        self.assertEqual(self.ask('Find a red hoodie on Amazon')['task']['action'],'enable')
        self.fixture.post('enable',{'enabled':True})
        self.assertIn('amazon.in',self.ask('search red hoodie under 600 rupees')['task']['url'])
        self.assertIn('first',self.ask('compare two Amazon products')['text'])
        self.assertIn('Amazon.in',self.ask('https://amazon.in.evil.test/dp/B000000001')['text'])
        self.assertIn('second',self.fixture.ask('https://www.amazon.in/dp/B000000001')['reply'])
        result={'products':[{'name':'A'},{'name':'B'}],'verdict':'Test result'}
        with patch('amazon_shopping.web_comparison',AsyncMock(return_value=result)) as compare:
            self.assertEqual(self.ask('https://www.amazon.in/dp/B000000002')['task']['webComparison'],result)
            compare.assert_awaited_once_with(['ASIN B000000001','ASIN B000000002'])
        self.ask('compare two products')
        self.assertIn('Cancelled',self.ask('rehne do')['text'])

    def test_only_manual_and_handoffs(self):
        with patch.object(main,'execute_desktop_action') as execute, patch.object(main,'deliver_gmail_email') as send:
            for q in ['Spotify','play on s p o t i f y','Open https://spoti.fi/abc','स्पॉटिफाई खोलो']:
                self.assertTrue(excluded(q))
                self.assertIn('manual',self.ask(q)['text'])
            self.assertIn('Approve',self.ask('open calculator')['text'])
            for q,target in [('check image','image'),('read document','attach'),('show profile','profile'),
                             ('open settings','settings'),('summarize YouTube','youtube'),('connect Gmail','gmail')]:
                self.assertEqual(self.ask(q)['target'],target)
            execute.assert_not_called()
            send.assert_not_called()
        with patch.object(main,'research',AsyncMock(return_value={'reply':'Results'})) as research:
            self.assertEqual(self.ask('Delhi ka weather batao')['text'],'Results')
            research.assert_awaited_once()

    def test_specialists(self):
        with patch.object(main,'summarize_youtube_url',AsyncMock(return_value={'summary':'Study notes'})):
            self.assertEqual(self.ask('Summarize https://youtu.be/ABCDEFGH123')['text'],'Study notes')
        self.assertEqual(self.ask('Analyze my resume')['target'],'resume')
        with patch.object(main,'draft_email',AsyncMock(return_value={'email':'Subject: Hi\n\nDear Lee,\nTest.'})):
            self.assertIn('Subject:',self.ask('Draft an email thanking Lee for the interview')['text'])

    def test_voice_plans_need_confirmation(self):
        from desktop_agent.security import permissions
        from desktop_agent.planner import create_plan
        ticket=permissions.issue('fixture',create_plan('open calculator'),force_confirmation=True)
        with self.assertRaises(PermissionError):
            permissions.take('fixture',ticket['taskId'],False)

    def test_invalid_model_json_uses_shared_text_fallback(self):
        self.fixture.model.side_effect=[ValueError('invalid JSON'),('Text only','fixture')]
        self.assertEqual(self.ask('Give me another example')['text'],'Text only')

    def test_selection_and_expiry(self):
        hub=Presence(enabled=True)
        for key in 'AB':
            hub.tabs.add(key)
            hub.selections[key]=dict(client=key,chat=key,rank=0,expires=time.time()+60)
        self.assertIsNone(hub.selected())
        hub.selections['B']['rank']=1
        self.assertEqual(hub.selected()['client'],'B')
        hub.selections['B']['expires']=1
        self.assertEqual(hub.selected()['client'],'A')
        hub.clear()
        self.assertIsNone(hub.selected())

    def test_deltas_and_fallback(self):
        chunks = ['{"intent":"general","reply":"Test ', 'message\\n','example"}']
        lines = ['data: '+json.dumps(dict(choices=[dict(delta=dict(content=c))])) for c in chunks]
        async def verify():
            emitted = []
            async def emit(delta):
                emitted.append(delta)
            transport=httpx.MockTransport(lambda request:httpx.Response(200,text='\n'.join(lines)))
            async with httpx.AsyncClient(transport=transport) as client:
                result=await streamed_reply(client,{'response_format':{}},'fixture',emit)
                self.assertEqual(''.join(emitted),json.loads(result)['reply'])
                self.assertGreater(len(emitted),1)
            with patch.object(main,'groq',AsyncMock(side_effect=[ValueError(),'backup'])):
                self.assertEqual((await main.master_groq([],emit=emit))[0],'backup')
                self.assertIsNone(emitted[-1])
        asyncio.run(verify())


if __name__=='__main__':
    unittest.main()
