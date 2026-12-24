"""All Google transports mocked. Verify real RSA signatures, PKCE and browser binding."""
import asyncio
from datetime import datetime, timezone
import os
import secrets
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

os.environ['CHRONO_LOCAL_DEMO_DB']='1'
import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from fastapi.testclient import TestClient
import main
import google_auth as google


class Google(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,GMAIL_OAUTH_CLIENT_ID='id',GMAIL_OAUTH_CLIENT_SECRET='secret',
            GMAIL_OAUTH_REDIRECT_URI='http://localhost:8000/api/email/gmail/callback',
            GMAIL_TOKEN_KEY=Fernet.generate_key().decode()))
        main.users.delete_many({})
        self.c=self.enterContext(TestClient(main.app))
        self.proof=secrets.token_hex(32)
        self.key=generate_private_key(public_exponent=65537,key_size=2048)
        self.email='fixture@example.org'
        self.scope=google.SEND

    def begin(self,headers=None):
        if headers:
            result=self.c.get('/api/email/gmail/connect',headers=headers)
        else:
            result=self.c.post('/api/auth/google/start',json={'challenge':google.digest(self.proof),'origin':'http://localhost:3000'})
        query=parse_qs(urlsplit(result.json()['url']).query)
        self.assertIn('S256',query['code_challenge_method'])
        self.assertIn(google.SEND,query['scope'][0])
        self.nonce=query['nonce'][0]
        self.params=dict(state=query['state'][0],code='fixture')

    async def provider(self,method,url,**kwargs):
        if url.endswith('/token'):
            ts=int(datetime.now(timezone.utc).timestamp())
            claims=dict(iss='https://accounts.google.com',aud='id',iat=ts,exp=ts+120,sub='subject',
                        nonce=self.nonce,email=self.email,email_verified=True,name='Test User')
            payload=dict(id_token=jwt.encode(claims,self.key,algorithm='RS256',headers={'kid':'k'}),
                         scope=self.scope,refresh_token='private-value')
        else:
            assert url.endswith('/certs')
            jwk=jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(),as_dict=True)
            payload={'keys':[dict(jwk,kid='k',alg='RS256')]}
        return httpx.Response(200,request=httpx.Request(method,url),json=payload)

    def callback(self):
        with patch.object(httpx.AsyncClient,'request',self.provider):
            return self.c.get(google.CALLBACK,params=self.params,follow_redirects=False)

    def finish(self):
        ticket=self.callback().headers['location'].split('/')[-1]
        url='/api/auth/google/finish'
        self.assertEqual(self.c.post(url,json=dict(proof='0'*64,ticket=ticket)).status_code,400)
        args=dict(proof=self.proof,ticket=ticket)
        response=self.c.post(url,json=args)
        self.assertEqual(self.c.post(url,json=args).status_code,400)
        return response

    def test_single_use_encryption_and_revocation(self):
        self.begin()
        response=self.finish()
        self.assertEqual(response.status_code,200,response.text)
        data=response.json()
        self.assertTrue(data['gmailConnected'])
        self.assertNotIn('private-value',response.text)
        doc=main.users.find_one({'email':self.email})
        token=doc['gmail']['refreshToken']
        self.assertEqual(google.decrypt(str(doc['_id']),token),'private-value')
        with self.assertRaises(InvalidToken):
            google.decrypt('different',token)
        self.assertNotIn('location',self.callback().headers)
        headers={'Authorization':'Bearer '+data['token']}
        self.assertTrue(self.c.get('/api/email/gmail/status',headers=headers).json()['connected'])
        self.assertEqual(self.c.post('/api/auth/login',json=dict(email=self.email,password='password')).status_code,401)
        self.assertEqual(self.c.post('/api/auth/refresh',headers=headers).status_code,200)
        self.assertEqual(self.c.post('/api/auth/logout',headers=headers).status_code,200)
        self.assertEqual(self.c.get('/api/conversations',headers=headers).status_code,401)

    def test_denied_scope_and_wrong_nonce(self):
        self.begin()
        self.nonce='wrong'
        self.assertTrue(self.callback().headers['location'].endswith('/cancel'))
        self.assertEqual(main.users.count_documents({}),0)
        self.scope='openid email'
        self.begin()
        self.assertFalse(self.finish().json()['gmailConnected'])
        self.assertNotIn('gmail',main.users.find_one())

    def test_existing_password_requires_link(self):
        user=self.c.post('/api/auth/register',json=dict(name='Test',email=self.email,password='dummy-fixture')).json()
        self.begin()
        self.assertEqual(self.finish().status_code,409)
        headers={'Authorization':'Bearer '+user['token']}
        self.begin(headers)
        self.email='other@example.org'
        self.callback()
        self.assertNotIn('googleSub',main.users.find_one())
        self.email='fixture@example.org'
        self.begin(headers)
        url=self.callback().headers['location']
        self.assertIn('/gmail/link#',url)
        ticket={'ticket':url.split('#')[1]}
        other={'Authorization':'Bearer '+main.create_token(main.users.find_one())}
        link='/api/email/gmail/complete'
        self.assertEqual(self.c.post(link,json=ticket,headers=other).status_code,403)
        self.assertNotIn('gmail',main.users.find_one())
        self.assertTrue(self.c.post(link,json=ticket,headers=headers).json()['connected'])
        self.assertEqual(self.c.post(link,json=ticket,headers=headers).status_code,403)
        self.begin()
        self.assertEqual(self.finish().json()['user']['id'],user['user']['id'])

    def test_google_signin_sends_only_after_approval(self):
        self.begin()
        token=self.finish().json()['token']
        headers={'Authorization':'Bearer '+token}
        for text in ("please don't send", "yes, do not send it", "send it later", "yes, edit it first", "No"):
            self.assertFalse(main.confirms_email_send(text))
        self.assertTrue(main.confirms_email_send('Yes, send it!'))
        payload={'recipient':'friend@example.org','draft':'Subject: Demo\n\nSynthetic text'}
        calls=[]
        async def intercepted(client,url,**kwargs):
            calls.append(url)
            if url=='https://oauth2.googleapis.com/token':
                self.assertEqual(kwargs['data']['refresh_token'],'private-value')
                return httpx.Response(200,json={'access_token':'fake'})
            self.assertEqual(url,'https://gmail.googleapis.com/gmail/v1/users/me/messages/send')
            self.assertEqual(kwargs['headers']['Authorization'],'Bearer fake')
            return httpx.Response(200,json={'id':'intercepted'})
        with patch.object(httpx.AsyncClient,'post',intercepted):
            self.assertEqual(self.c.post('/api/email/send',headers=headers,json=payload).status_code,403)
            self.assertFalse(calls)
            response=self.c.post('/api/email/send',headers=headers,json=dict(payload,confirmed=True))
            self.assertEqual(response.json()['messageId'],'intercepted')
            self.assertEqual(len(calls),2)

    def test_limits_and_protection(self):
        for path in main.production.AI:
            self.assertEqual(self.c.post(path).status_code,401)
        with patch.dict(os.environ,AI_PER_MINUTE='1'):
            main.production.charge(main.db,self.proof)
            with self.assertRaises(main.HTTPException) as e:
                main.production.charge(main.db,self.proof)
            self.assertEqual(e.exception.status_code,429)
        self.assertEqual(self.c.post('/api/chat',headers={'content-length':'30000000'}).status_code,413)
        self.assertEqual(self.c.post('/api/auth/google/start',json={'challenge':self.proof,'origin':'https://outside.invalid'}).status_code,400)
