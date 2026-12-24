"""Local integration with a fresh Linux mongod and TLS. No Atlas or cloud credentials."""
import concurrent.futures
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
import pymongo
import uvicorn
from websockets.sync.client import connect


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]


def run(root,dbport):
    os.environ.update(CHRONA_ENV='production',CHRONO_LOCAL_DEMO_DB='0',WEB_ORIGIN='https://site.example.org',
        GMAIL_OAUTH_CLIENT_ID='test',GMAIL_OAUTH_CLIENT_SECRET='test',GMAIL_OAUTH_REDIRECT_URI='https://api.example.org/api/email/gmail/callback',
        GEMINI_API_KEY='unused',GROQ_API_KEY='unused',GMAIL_TOKEN_KEY=Fernet.generate_key().decode(),JWT_SECRET=secrets.token_hex(32),
        MONGODB_URI='mongodb+srv://unused.example.org',MONGODB_DB='integration')
    client=pymongo.MongoClient('127.0.0.1',dbport,serverSelectionTimeoutMS=15000)
    client.admin.command('ping')
    with patch('pymongo.MongoClient',return_value=client):
        import main
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
                    '-addext','subjectAltName=IP:127.0.0.1','-keyout','local.key','-out','local.crt'],
                   cwd=root,check=True,stderr=subprocess.DEVNULL)
    p=port()
    crt=str(root/'local.crt')
    server=uvicorn.Server(uvicorn.Config(main.app,host='127.0.0.1',port=p,ssl_keyfile=str(root/'local.key'),
                              ssl_certfile=crt,access_log=False,log_level='warning'))
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    ctx=ssl.create_default_context(cafile=crt)
    try:
        for _ in range(200):
            if server.started: break
            time.sleep(.05)
        assert server.started
        with httpx.Client(verify=ctx,base_url=f'https://127.0.0.1:{p}',trust_env=False) as c:
            assert c.get('/healthz').status_code==200
            origin=os.environ['WEB_ORIGIN']
            for site,status in [(origin,200),('https://evil.example.org',400)]:
                assert c.options('/api/chat',headers={'Origin':site,'Access-Control-Request-Method':'POST',
                   'Access-Control-Request-Headers':'authorization,content-type'}).status_code==status
            def create(n):
                r=c.post('/api/auth/register',json=dict(email=f'user{n}@example.org',name='Tester',password='fictional'))
                h={'Authorization':'Bearer '+r.json()['token'],'Origin':origin}
                chat=c.post('/api/conversations',headers=h).json()['id']
                return h,chat
            from contextlib import contextmanager
            @contextmanager
            def sign(key,pair):
                with connect(f'wss://127.0.0.1:{p}/api/assistant/device',ssl=ctx,proxy=None,close_timeout=2) as ws:
                    challenge=json.loads(ws.recv(timeout=5))['challenge']
                    ws.send(json.dumps(dict(public=key.public_key().public_bytes_raw().hex(),
                                            proof=key.sign(challenge.encode()).hex(),pair=pair)))
                    yield ws
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                (a,chat),(b,other)=pool.map(create,[1,2])
                assert c.get('/api/conversations/'+chat,headers=b).status_code==404
                assert c.get('/api/conversations/'+other,headers=a).status_code==404
                for h in (a,b):
                    assert c.post('/api/desktop/tasks/execute',headers=h).status_code==403
                def pair(h):
                    key=Ed25519PrivateKey.generate()
                    with sign(key,True) as w:
                        code=json.loads(w.recv(timeout=5))['code']
                        grant=pool.submit(c.post,'/api/assistant/pair',headers=h,json={'code':code})
                        assert json.loads(w.recv(timeout=5))['code']==code
                        w.send(json.dumps(dict(approve=code)))
                        assert json.loads(w.recv(timeout=5))['type']=='paired'
                        return key,grant.result(timeout=8).json()['grant']
                (ka,ga),(kb,gb)=pool.map(pair,[a,b])
                time.sleep(.3)
                with sign(ka,False) as first,sign(kb,False) as second:
                    for ws in first,second:
                        assert json.loads(ws.recv(timeout=5))['type']=='paired'
                    for h,g,expected in [(a,gb,403),(b,ga,403),(a,ga,200),(b,gb,200)]:
                        headers={**h,'X-Chrona-Device':g}
                        assert c.post('/api/assistant/settings',headers=headers,json={'unpair':True}).status_code==expected
                with sign(ka,False) as ws:
                    assert json.loads(ws.recv(timeout=5))['type']=='unpaired'
            print('PASS Linux production mode, local MongoDB, HTTPS, CORS, simultaneous users, WSS, isolation, reconnect and revoke')
    finally:
        server.should_exit=True
        thread.join(10)


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder:
        dbport=port()
        proc=subprocess.Popen([os.environ.get('MONGOD','mongod'),'--dbpath',folder,'--port',str(dbport),
            '--bind_ip','127.0.0.1','--logpath',folder+'/mongo.log','--wiredTigerCacheSizeGB','0.25'])
        try:
            run(Path(folder),dbport)
        finally:
            proc.terminate()
            proc.wait(timeout=25)
