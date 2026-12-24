"""Google authorization code flow shared by sign-in and same-account Gmail linking."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
import secrets
from urllib.parse import urlencode

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

SEND = 'https://www.googleapis.com/auth/gmail.send'
CALLBACK = '/api/email/gmail/callback'
ID = 'GMAIL_OAUTH_CLIENT_ID'
SECRET = 'GMAIL_OAUTH_CLIENT_SECRET'
URI = 'GMAIL_OAUTH_REDIRECT_URI'
PREFIX = 'enc1:'
localsites = {f'http://{host}:{port}' for host in ('localhost','127.0.0.1') for port in (3000,3001)}


def now():
    return datetime.now(timezone.utc)


def ready():
    return all(os.getenv(k) for k in (ID,SECRET,URI))


def cipher():
    key=os.getenv('GMAIL_TOKEN_KEY')
    if not key and os.getenv('CHRONA_ENV')!='production':
        # Existing developer installs have a unique OAuth secret. Domain separate local storage.
        secret=os.environ[SECRET].encode()
        key=base64.urlsafe_b64encode(hmac.digest(secret,b'chrona/local/gmail/v1','sha256'))
    return Fernet(key)


def encrypt(subject,token):
    return PREFIX+cipher().encrypt(json.dumps([subject,token]).encode()).decode()


def decrypt(subject,value):
    if not value.startswith(PREFIX):
        raise InvalidToken()
    owner,token=json.loads(cipher().decrypt(value[len(PREFIX):].encode()))
    if owner!=subject:
        raise InvalidToken()
    return token


def migrate(users):
    for user in users.find({'gmail.refreshToken':{'$type':'string'}},{'gmail.refreshToken':1}):
        value=user['gmail']['refreshToken']
        if value and not value.startswith(PREFIX):
            users.update_one({'_id':user['_id'],'gmail.refreshToken':value},
                             {'$set':{'gmail.refreshToken':encrypt(str(user['_id']),value)}})


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Start(BaseModel):
    challenge: str = Field(pattern='^[0-9a-f]{64}$')
    origin: str = Field(max_length=256)


class Ticket(BaseModel):
    ticket: str = Field(pattern=r'^[a-zA-Z0-9_-]{43}$')


class Finish(Ticket):
    proof: str = Field(pattern='^[0-9a-f]{64}$')


async def exchange(code,flow):
    async with httpx.AsyncClient(timeout=20) as client:
        response=await client.post('https://oauth2.googleapis.com/token',data={
            'client_id':os.environ[ID], 'client_secret':os.environ[SECRET],
            'code':code,'redirect_uri':os.environ[URI], 'code_verifier':flow['verifier'],
            'grant_type':'authorization_code'})
        response.raise_for_status()
        tokens=response.json()
        keys=await client.get('https://www.googleapis.com/oauth2/v3/certs')
        keys.raise_for_status()
    encoded=tokens['id_token']
    kid=jwt.get_unverified_header(encoded)['kid']
    key=jwt.PyJWKSet.from_dict(keys.json())[kid].key
    claims=jwt.decode(encoded,key,algorithms=['RS256'],audience=os.environ[ID],
        issuer=['https://accounts.google.com','accounts.google.com'],
        options={'require':['sub','exp','iat','aud','iss','nonce','email']})
    if (claims['nonce']!=flow['nonce'] or claims.get('email_verified') is not True or
            claims.get('azp',os.environ[ID])!=os.environ[ID] or not claims['sub']):
        raise ValueError('Unverified identity')
    email=claims['email'].strip().lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email):
        raise ValueError('Invalid email')
    result={'sub':claims['sub'],'email':email,'name':(claims.get('name') or email.split('@')[0])[:100]}
    if SEND in tokens.get('scope','').split() and tokens.get('refresh_token'):
        result['grant']=encrypt(claims['sub'],tokens['refresh_token'])
    return result


def save_link(users,user,identity):
    if user['email'].lower()!=identity['email'] or user.get('googleSub',identity['sub'])!=identity['sub']:
        raise ValueError('Account mismatch')
    changes={'googleSub':identity['sub']}
    if identity.get('grant'):
        token=decrypt(identity['sub'],identity['grant'])
        changes['gmail']=dict(refreshToken=encrypt(str(user['_id']),token),email=user['email'],connectedAt=now())
    result=users.update_one({'_id':user['_id'],'email':user['email'],
                             'googleSub':{'$in':[None,identity['sub']]}},{'$set':changes})
    if not result.matched_count:
        raise ValueError('Stale login')
    return bool(changes.get('gmail') or (user.get('gmail') or {}).get('refreshToken'))


def google_router(db,current_user,create_token,public_user):
    router=APIRouter()
    flows=db.google_flows
    users=db.users

    def begin(**info):
        if not ready():
            raise HTTPException(503,'Google sign-in has not been configured.')
        state=secrets.token_urlsafe(32)
        nonce=secrets.token_urlsafe(32)
        verifier=secrets.token_urlsafe(48)
        flows.insert_one(dict(_id=digest(state),nonce=nonce,verifier=verifier,
                              expires=now()+timedelta(minutes=10),**info))
        query=urlencode(dict(client_id=os.environ[ID],redirect_uri=os.environ[URI],
            response_type='code',state=state,nonce=nonce,scope='openid email profile '+SEND,
            access_type='offline',prompt='consent select_account',code_challenge_method='S256',
            code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')))
        return {'url':'https://accounts.google.com/o/oauth2/v2/auth?'+query}

    @router.post('/api/auth/google/start')
    def start(payload:Start):
        sites={os.environ['WEB_ORIGIN']} if os.getenv('CHRONA_ENV')=='production' else localsites
        if payload.origin not in sites:
            raise HTTPException(400,'Open Chrona at the configured website address.')
        return begin(origin=payload.origin,challenge=payload.challenge)

    @router.get('/api/email/gmail/connect')
    def connect(request: Request,user=Depends(current_user)):
        site=os.environ['WEB_ORIGIN'] if os.getenv('CHRONA_ENV')=='production' else request.headers.get('x-chrona-site','http://localhost:3000')
        if os.getenv('CHRONA_ENV')!='production' and site not in localsites:
            raise HTTPException(400,'Open Chrona on its configured origin.')
        return begin(owner=user['_id'],session=request.state.claims['sid'],site=site)

    @router.post('/api/email/gmail/complete')
    def complete(payload:Ticket,request:Request,user=Depends(current_user)):
        grant=flows.find_one_and_delete({'_id':digest(payload.ticket),'owner':user['_id'],
            'session':request.state.claims['sid'],'expires':{'$gt':now()},'identity':{'$exists':True}})
        if not grant:
            raise HTTPException(403,'Please connect Gmail from the original signed-in browser.')
        try:
            save_link(users,user,grant['identity'])
        except (DuplicateKeyError,InvalidToken,ValueError):
            raise HTTPException(409,'Select the same Google account as your Chrona email.')
        return {'connected':True}

    @router.get(CALLBACK)
    async def callback(code:str='',state:str='',error:str=''):
        headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}
        flow=flows.find_one_and_delete({'_id':digest(state),'expires':{'$gt':now()},'nonce':{'$exists':True}})
        message='Google authorization expired or was cancelled. Close this tab and try again.'
        try:
            if not flow or not code or error:
                raise ValueError()
            identity=await exchange(code,flow)
            if 'owner' in flow:
                user=users.find_one({'_id':flow['owner']})
                if not user or not identity.get('grant') or user['email'].lower()!=identity['email']:
                    message='Choose the same account as your Chrona email and allow Gmail sending.'
                    raise ValueError()
                ticket=secrets.token_urlsafe(32)
                flows.insert_one(dict(_id=digest(ticket),expires=now()+timedelta(minutes=2),
                    owner=flow['owner'],session=flow['session'],identity=identity))
                return RedirectResponse(flow['site']+'/gmail/link#'+ticket,303,headers=headers)
            else:
                ticket=secrets.token_urlsafe(32)
                flows.insert_one(dict(_id=digest(ticket),expires=now()+timedelta(minutes=2),
                                       challenge=flow['challenge'],identity=identity))
                return RedirectResponse(flow['origin']+'/#google/'+ticket,303,headers=headers)
        except (ValueError,TypeError,KeyError,jwt.PyJWTError,httpx.HTTPError,DuplicateKeyError,InvalidToken):
            if flow and 'origin' in flow:
                return RedirectResponse(flow['origin']+'/#google/cancel',303,headers=headers)
        return HTMLResponse('<body style="background:#101312;color:white;padding:3rem;font:18px system-ui">'+message+'</body>',headers=headers)

    @router.post('/api/auth/google/finish')
    def finish(payload:Finish):
        flow=flows.find_one_and_delete({'_id':digest(payload.ticket),'challenge':digest(payload.proof),
                                         'expires':{'$gt':now()},'identity':{'$exists':True}})
        if not flow:
            raise HTTPException(400,'Sign-in expired. Continue with Google again in this tab.')
        identity=flow['identity']
        user=users.find_one({'googleSub':identity['sub']})
        try:
            if not user:
                user=dict(name=identity['name'],email=identity['email'],googleSub=identity['sub'],
                          memories=[],onboardingCompleted=False,createdAt=now())
                users.insert_one(user)
            connected=save_link(users,user,identity)
        except (DuplicateKeyError,ValueError,InvalidToken):
            raise HTTPException(409,'Account already exists or changed. Sign in with your password, then connect the same Google account in Settings.')
        return {'token':create_token(user),'user':public_user(user),'gmailConnected':connected}
    return router
