"""One process per Render service. Shared quota counters live in MongoDB."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
import os
import re
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
import google_auth

PRODUCTION=os.getenv('CHRONA_ENV')=='production'
ORIGINS=[os.getenv('WEB_ORIGIN','')] if PRODUCTION else list(google_auth.localsites)
AI={'/api/'+path for path in ('chat','classify-image','analyze','draft-email','youtube-summary','voice/transcribe','email/send')}
PUBLIC={'/api/health','/healthz',google_auth.CALLBACK,'/api/auth/register','/api/auth/login',
        '/api/auth/google/start','/api/auth/google/finish'}

def database():
    if PRODUCTION:
        if (os.getenv('CHRONO_LOCAL_DEMO_DB')=='1' or len(os.getenv('JWT_SECRET',''))<32 or
            not os.getenv('MONGODB_URI','').startswith('mongodb+srv://') or
            not re.fullmatch(r'https://(?:[a-z0-9-]+\.)+[a-z]{2,24}',ORIGINS[0])):
            raise RuntimeError('Check WEB_ORIGIN, Atlas URI, JWT_SECRET and demo mode')
        if not google_auth.ready() or not all(os.getenv(key) for key in ('GMAIL_TOKEN_KEY','GEMINI_API_KEY','GROQ_API_KEY')):
            raise RuntimeError('Configure Gmail OAuth, encryption, Gemini and Groq keys')
        google_auth.cipher()
        if google_auth.ready() and not re.fullmatch(r'https://[a-z0-9.-]+/api/email/gmail/callback',os.environ[google_auth.URI]):
            raise RuntimeError('Gmail callback must use HTTPS on the API host')
        for name,path in [('SPOTIFY','/spotify/callback'),('AMAZON','/amazon/callback')]:
            if os.getenv(name+'_CLIENT_ID') and os.getenv(name+'_REDIRECT_URI')!=ORIGINS[0]+path:
                raise RuntimeError('Check '+name+'_REDIRECT_URI')
        logging.getLogger('httpx').setLevel(logging.WARNING)
        logging.getLogger('httpcore').setLevel(logging.WARNING)
    if os.getenv('CHRONO_LOCAL_DEMO_DB')=='1':
        import mongomock
        return mongomock.MongoClient()
    return MongoClient(os.getenv('MONGODB_URI','mongodb://127.0.0.1:27017'),
                       serverSelectionTimeoutMS=10000 if PRODUCTION else 3000,
                       connectTimeoutMS=8000,socketTimeoutMS=20000,maxPoolSize=12,
                       maxIdleTimeMS=60000,waitQueueTimeoutMS=5000,retryWrites=True,retryReads=True,
                       **({'tls':True} if PRODUCTION else {}))


def indexes(db):
    db.command('ping')
    db.users.create_index('email',unique=True)
    db.users.create_index('googleSub',unique=True,sparse=True)
    db.conversations.create_index([('userId',1),('updatedAt',-1)])
    db.assistant_turns.create_index('at',expireAfterSeconds=86400)
    db.assistant_devices.create_index('owner')
    for table in ('google_flows','quota','revoked'):
        db[table].create_index('expires',expireAfterSeconds=0)
    if PRODUCTION or google_auth.ready():
        google_auth.migrate(db.users)


def lifecycle(db):
    @asynccontextmanager
    async def lifespan(app):
        try:
            await asyncio.to_thread(indexes,db)
            logging.getLogger('uvicorn.error').info('Chrona database ready')
        except PyMongoError:
            if PRODUCTION:
                raise RuntimeError('Database startup failed. Check Atlas access and unique indexes.') from None
            logging.warning('Local database unavailable. Check the connection and restart.')
        try:
            yield
        finally:
            db.client.close()
    return lifespan


def charge(db,owner,kind='AI'):
    now=datetime.now(timezone.utc)
    for seconds,default in ((60,12 if kind=='AI' else 4),(86400,150 if kind=='AI' else 25)):
        unit='MINUTE' if seconds==60 else 'DAY'
        limit=int(os.getenv(f'{kind}_PER_{unit}',default))
        key=f'{kind}:{owner}:{seconds}:{int(now.timestamp())//seconds}'
        try:
            db.quota.update_one({'_id':key,'count':{'$lt':limit}},
                 {'$inc':{'count':1},'$setOnInsert':{'expires':now+timedelta(seconds=seconds*2)}},upsert=True)
        except DuplicateKeyError:
            raise HTTPException(429,'Usage limit reached. Please try again later.')


class Guard:
    def __init__(self,app,current_user,db):
        self.app,self.current_user,self.db=app,current_user,db
        self.auth=deque()
        self.active=0

    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method']=='OPTIONS':
            return await self.app(scope,receive,send)
        request=Request(scope)
        path=scope['path'].rstrip('/')
        async def fail(code,message):
            await JSONResponse({'detail':message},status_code=code)(scope,receive,send)
        if PRODUCTION and request.headers.get('origin') not in [None,*ORIGINS] and path!=google_auth.CALLBACK:
            return await fail(403,'Open the official Chrona website.')
        if PRODUCTION and path.startswith('/api/desktop/'):
            return await fail(403,'Use the Windows companion for local actions.')
        if request.method in ('POST','PUT','PATCH'):
            maximum=(26 if path=='/api/voice/transcribe' else 12 if path in AI else 4 if path.startswith('/api/conversations/') else 1)*1024**2
            length=request.headers.get('content-length','')
            if not length.isdecimal() or len(length)>10 or int(length)>maximum or 'transfer-encoding' in request.headers:
                return await fail(413,'A bounded upload within the size limit is required.')
        expensive=path in AI
        try:
            if path in PUBLIC and path.startswith('/api/auth/'):
                t=time.monotonic()
                while self.auth and self.auth[0]<t-60:
                    self.auth.popleft()
                if len(self.auth)>=90:
                    return await fail(429,'Too many sign-in attempts. Try again in a minute.')
                self.auth.append(t)
            if path not in PUBLIC and path.startswith('/api/'):
                user=await asyncio.to_thread(self.current_user,request)
                request.state.account=user
                if expensive:
                    await asyncio.to_thread(charge,self.db,user['_id'])
                    if path=='/api/classify-image':
                        await asyncio.to_thread(charge,self.db,user['_id'],'IMAGE')
        except HTTPException as exc:
            return await fail(exc.status_code,exc.detail)
        except PyMongoError:
            return await fail(503,'Database temporarily unavailable.')
        if expensive and self.active>=int(os.getenv('MAX_AI_REQUESTS','3')):
            return await fail(429,'Chrona is busy. Please retry shortly.')
        self.active+=int(expensive)
        try:
            await self.app(scope,receive,send)
        finally:
            self.active-=int(expensive)
