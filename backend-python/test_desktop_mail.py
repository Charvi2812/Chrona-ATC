"""Synthetic Gmail delivery only. Never read an actual mailbox or send a message."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock,patch
from uuid import uuid4

os.environ['CHRONO_LOCAL_DEMO_DB']='1'
import main
import test_amazon
from desktop_mail import mailbox
from voice_sessions import VoiceSessions
from fastapi import HTTPException


class Mail(unittest.TestCase):
    def setUp(self):
        f=self.fixture=test_amazon.ShoppingTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.device=dict(_id=uuid4().hex,owner=f.user['_id'],grant='test',enabled=True)
        main.db.assistant_devices.insert_one(self.device)
        self.select=dict(chat=f.chat,busy=False)
        self.send=AsyncMock(return_value=dict(ok=True,messageId='fixture'))
        self.sessions=VoiceSessions(main.db,main.chat_service,main.now,main.memories_from_message,self.send)
        self.enterContext(patch.object(main,'draft_email',AsyncMock(return_value={'email':'Subject: Meeting\n\nHello, see you at five.'})))
        self.enterContext(patch.object(main,'user_recall_context',side_effect=AssertionError('desktop inherited history')))
        self.connect()

    def connect(self,enabled=True):
        user=self.fixture.user
        main.users.update_one({'_id':user['_id']},{'$set':{'gmail':dict(email=user['email'],refreshToken='fixture') if enabled else {}}})

    def ask(self,text,prior=None):
        return asyncio.run(self.sessions.answer(self.device,uuid4().hex,text,self.select,AsyncMock(),lambda:True,
                                                reply_to=prior['replyTo'] if prior else ''))

    def draft(self):
        r=self.ask('Draft an email about our meeting at five')
        self.assertEqual(r['mail'],'approve')
        return r

    def test_no_sticky_draft(self):
        prior=self.draft()
        self.assertEqual(self.ask('What is a database?')['text'],'General answer')
        self.assertNotIn('meeting',str(self.fixture.model.call_args))
        self.assertEqual(self.ask('Last prompt, explain simply')['text'],'General answer')
        self.assertIn('database',str(self.fixture.model.call_args))
        self.assertNotIn('meeting',str(self.fixture.model.call_args))
        self.ask('Yes',prior)
        self.send.assert_not_called()

    def test_new_command_instead_of_yes(self):
        r=self.ask('What is machine learning?',self.draft())
        self.assertEqual(r['text'],'General answer')
        self.assertNotIn('meeting',str(self.fixture.model.call_args))
        self.send.assert_not_called()

    def test_approve_then_address_and_replay(self):
        draft=self.draft()
        step=self.ask('Yes.',draft)
        self.assertEqual(step['mail'],'recipient')
        self.send.assert_not_called()
        self.assertIn('sent to',self.ask('alice at example dot org',step)['text'])
        self.assertEqual(self.send.await_args.args[1:],('alice@example.org',draft['text'].split('\n\nShould')[0]))
        self.ask('alice@example.org',step)
        self.ask('Yes',draft)
        self.send.assert_awaited_once()

    def test_no_approval_no_send(self):
        draft=self.draft()
        self.ask('alice@example.org',draft)
        self.ask('No',draft)
        self.ask('Yes',draft)
        self.send.assert_not_called()
        for bad in ('John <a@example.org>','mail a@example.org','a@example.org\nBcc: other@example.org','a@a.co,b@b.co'):
            self.assertFalse(mailbox(bad))

    def test_invalid_address_does_not_duplicate_ticket(self):
        step=self.ask('yes',self.draft())
        retry=self.ask('alice@',step)
        self.assertEqual(retry['mail'],'recipient')
        self.ask('a@example.org',step)
        self.send.assert_not_called()
        self.ask('a@example.org',retry)
        self.send.assert_awaited_once()

    def test_disconnected_then_reconnect(self):
        self.connect(False)
        draft=self.draft()
        self.assertTrue(draft['connect'])
        step=self.ask('yes',draft)
        retry=self.ask('me@example.org',step)
        self.assertEqual(retry['target'],'gmail')
        self.send.assert_not_called()
        self.connect()
        self.ask('me@example.org',retry)
        self.send.assert_awaited_once()

    def test_expired_and_timeout(self):
        self.send.side_effect=HTTPException(409,'expired')
        step=self.ask('yes',self.draft())
        retry=self.ask('a@example.org',step)
        self.assertTrue(retry['connect'])
        self.send.side_effect=TimeoutError()
        self.assertIn('uncertain',self.ask('a@example.org',retry)['text'])
        self.ask('a@example.org',retry)
        self.assertEqual(self.send.await_count,2)

    def test_expired_reply_ref(self):
        r=self.draft()
        main.db.assistant_turns.update_one({'_id':self.device['_id']+':'+r['replyTo']},{'$set':{'expires':0}})
        self.assertNotIn('mail',self.ask('Yes',r))
        self.send.assert_not_called()
