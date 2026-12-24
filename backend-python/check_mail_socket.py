"""Exercise the actual paired socket with local data and intercepted provider transports."""
import os
import sys
os.environ['CHRONO_LOCAL_DEMO_DB']='1'
os.environ.setdefault('GMAIL_OAUTH_CLIENT_SECRET','synthetic')
os.environ.setdefault('GMAIL_OAUTH_CLIENT_ID','synthetic')
os.environ.setdefault('GMAIL_OAUTH_REDIRECT_URI','http://localhost:8000/api/email/gmail/callback')
import hashlib
import json
import threading
import time
import uuid
from unittest.mock import AsyncMock,patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
from websockets.sync.client import connect
import uvicorn

import main
from companion_api import digest


def check():
    assert 'mongomock' in type(main.mongo).__module__
    session=dict(email='user@example.invalid',name='Example',
                 gmail=dict(email='user@example.invalid',refreshToken='local-test-only'))
    main.users.insert_one(session)
    key=Ed25519PrivateKey.generate()
    public=key.public_key().public_bytes_raw()
    identity=hashlib.sha256(public).hexdigest()
    main.db.assistant_devices.insert_one(dict(_id=identity,name='PC',owner=session['_id'],grant=digest('fixture'),enabled=True,wake=True))
    headers={'Authorization':'Bearer '+main.create_token(session),'X-Chrona-Device':'fixture'}
    requests=[]
    original=httpx.AsyncClient.request
    async def intercepted(self,method,url,**kwargs):
        if '--live-screen' in sys.argv and url.startswith('https://generativelanguage.googleapis.com/v1beta/models/'):
            return await original(self,method,url,**kwargs)
        assert url in ('https://oauth2.googleapis.com/token','https://gmail.googleapis.com/gmail/v1/users/me/messages/send')
        requests.append(url)
        return httpx.Response(200,json=dict(access_token='synthetic',id='receipt'))
    async def model(messages,*args,**kwargs):
        assert not any('Subject:' in item['content'] for item in messages)
        return json.dumps(dict(intent='general',reply='4')),'fixture'
    api='http://127.0.0.1:8191/api/'
    server=uvicorn.Server(uvicorn.Config(main.app,host='127.0.0.1',port=8191,log_level='critical'))
    runner=threading.Thread(target=server.run,daemon=True)
    runner.start()
    try:
        for _ in range(150):
            if server.started:break
            time.sleep(.05)
        assert server.started
        with httpx.Client(trust_env=False,headers=headers,timeout=10) as c, \
                patch.object(httpx.AsyncClient,'request',intercepted), \
                patch.object(main,'prompt_is_safe',AsyncMock(return_value=True)), \
                patch.object(main,'master_groq',model), \
                patch.object(main,'draft_email',AsyncMock(return_value=dict(email='Subject: Test\n\nHello!'))):
            chat=c.post(api+'conversations').json()['id']
            with c.stream('POST',api+'assistant/presence',json=dict(client='test-tab',chat=chat,rank=1)) as res:
                assert res.status_code==200
                lines=res.iter_lines()
                next(lines)
                with connect('ws://127.0.0.1:8191/api/assistant/device',proxy=None) as ws:
                    challenge=json.loads(ws.recv(timeout=5))['challenge']
                    ws.send(json.dumps(dict(public=public.hex(),proof=key.sign(challenge.encode()).hex())))
                    assert json.loads(ws.recv(timeout=5))['type']=='paired'
                    state=json.loads(ws.recv(timeout=5))
                    assert state['armed']
                    def ask(text,reply=None,screen=None):
                        ws.send(json.dumps(dict(type='question',source='desktop',turn=uuid.uuid4().hex,text=text,screen=screen,scope=state['scope'],
                                           chat=chat if reply else None,replyTo=reply and reply['replyTo'],input=bool(reply))))
                        while True:
                            event=json.loads(ws.recv(timeout=6))
                            if event['type']=='end':
                                return event
                            assert event['type'] in ('state','part')
                            if event['type']=='state':
                                ws.send(json.dumps(dict(type='status')))
                    first=ask('Draft an email to the team about Thursday')
                    assert first['mail']=='approve'
                    second=ask('Yes',first)
                    assert second['mail']=='recipient' and not requests
                    final=ask('alice at example dot org',second)
                    assert 'sent to alice@example.org' in final['text']
                    assert 'no longer active' in ask('bob@example.org',second)['text']
                    assert len(requests)==2
                    assert ask('What is two plus two?')['text']=='4'
                    assert len(c.get(api+'conversations/'+chat).json()['messages'])==4
                    from test_screen_analysis import fixture
                    from screen_analysis import solver
                    with patch.dict(os.environ,GEMINI_API_KEY='test'),patch.object(solver,'generate',
                            AsyncMock(return_value=('x = 7','fixture'))) as provider:
                        packet=dict(scope='visible',images=[fixture()])
                        assert ask('Solve this question',screen=packet)['analysis']
                        assert 'inlineData' in str(provider.await_args)
                        assert ask('Isko thoda aur easy karke samjha',screen=dict(scope='follow'))['analysis']
                        assert 'inlineData' not in str(provider.await_args)
                        assert not ask('Talk about weather',screen=packet).get('analysis')
                        assert provider.await_count==2
                        assert len(c.get(api+'conversations/'+chat).json()['messages'])==4
                        print('PASS paired image, follow-up without image, unrelated command rejected, no history write')
                    if '--live-screen' in sys.argv:
                        value=ask('Solve this question in two lines',screen=dict(scope='visible',images=[fixture()]))
                        print('Real Gemini, synthetic fixture via signed channel',ascii(value['text'][:240]))
                        assert value.get('analysis') and '7' in value['text']
                        value=ask('Isko thoda aur easy karke samjha',screen=dict(scope='follow'))
                        print('Text only follow-up',ascii(value['text'][:250]))
                        assert value.get('analysis') and value['language']=='hinglish'
                        assert len(c.get(api+'conversations/'+chat).json()['messages'])==4
                    print('PASS signed socket, consent, delivery transport intercepted once, replay rejected and new question isolated')
    finally:
        server.should_exit=True
        runner.join(3)


if __name__=='__main__':
    check()
