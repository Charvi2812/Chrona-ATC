"""Login with Amazon. No customer token is used for catalog requests."""
import base64
import hashlib
import json
import os
import secrets
import time
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from amazon_catalog import configured as catalog_configured

SCOPE = 'profile:user_id'
TOKEN = 'https://api.amazon.com/auth/o2/token'
PROFILE = 'https://api.amazon.com/user/profile'


class LinkError(Exception):
    pass


def config():
    client, secret, redirect, key = (os.getenv('AMAZON_' + name, '').strip()
                                     for name in ('CLIENT_ID', 'CLIENT_SECRET', 'REDIRECT_URI', 'TOKEN_KEY'))
    try:
        url = urlsplit(redirect)
        if not client or not secret or url.scheme != 'https' or not url.hostname or url.username or url.password:
            return None
        if url.path != '/amazon/callback' or url.query or url.fragment or url.port == 0:
            return None
        return client, secret, redirect, Fernet(key.encode())
    except (TypeError, ValueError):
        return None


def status_for(user):
    link = user.get('amazon') or {}
    connected = bool(link.get('sealed'))
    return dict(configured=bool(config()), connected=connected, enabled=connected and bool(link.get('enabled')),
                expired=bool(link.get('expired')), catalog=catalog_configured() and link.get('limitedUntil', 0) < time.time(),
                account=link.get('suffix', ''))


def rate_limit(users, uid, name, limit):
    now = int(time.time() // 60)
    key = 'amazonRates.' + name
    users.update_one({'_id': uid, key + '.minute': {'$ne': now}},
                     {'$set': {key: {'minute': now, 'count': 0}}})
    if not users.update_one({'_id': uid, key + '.minute': now, key + '.count': {'$lt': limit}},
                            {'$inc': {key + '.count': 1}}).matched_count:
        raise HTTPException(429, 'Please wait a minute before trying Amazon again.')


async def exchange(http, cfg, **params):
    response = await http.post(TOKEN, data={'client_id': cfg[0], 'client_secret': cfg[1], **params})
    if response.status_code in (400, 401, 403):
        raise LinkError()
    response.raise_for_status()
    data = response.json()
    if not data.get('access_token') or SCOPE not in data.get('scope', SCOPE).split():
        raise LinkError()
    return {'access': data['access_token'], 'refresh': data.get('refresh_token'),
            'expires': time.time() + int(data['expires_in'])}


async def identity(http, token):
    response = await http.get(PROFILE, headers={'Authorization': 'Bearer ' + token})
    if response.status_code in (401, 403):
        raise LinkError()
    response.raise_for_status()
    value = response.json().get('user_id')
    if not isinstance(value, str) or not value:
        raise LinkError()
    return value


def seal(cfg, uid, data):
    return cfg[3].encrypt(json.dumps(dict(data, owner=str(uid))).encode()).decode()


async def verify(users, user, *, enabling=False):
    link = user.get('amazon') or {}
    cfg = config()
    if not cfg or not link.get('sealed') or link.get('expired') or not (enabling or link.get('enabled')):
        raise LinkError()
    uid = user['_id']
    selector = {'_id': uid, 'amazon.sealed': link['sealed']}
    try:
        tokens = json.loads(cfg[3].decrypt(link['sealed'].encode()))
        if tokens['owner'] != str(uid):
            raise LinkError()
        async with httpx.AsyncClient(timeout=8) as http:
            if tokens['expires'] <= time.time() + 60:
                if not tokens.get('refresh'):
                    raise LinkError()
                new = await exchange(http, cfg, grant_type='refresh_token', refresh_token=tokens['refresh'])
                new['refresh'] = new.get('refresh') or tokens['refresh']
                tokens.update(new)
                value = seal(cfg, uid, tokens)
                if not users.update_one(selector, {'$set': {'amazon.sealed': value}}).matched_count:
                    raise LinkError()
            if await identity(http, tokens['access']) != tokens['identity']:
                raise LinkError()
    except (InvalidToken, LinkError, KeyError, TypeError, ValueError):
        users.update_one({'_id': uid, 'amazon.generation': link['generation']},
                         {'$set': {'amazon.expired': True, 'amazon.enabled': False}})
        raise LinkError() from None


class Code(BaseModel):
    state: str = Field(min_length=32, max_length=100)
    code: str = Field(min_length=1, max_length=4096)


class Switch(BaseModel):
    enabled: bool


def digest(state):
    return hashlib.sha256(state.encode()).hexdigest()


def local_popup(origin, redirect):
    """Only the configured loopback dev port can use the HTTP SDK flow."""
    url = urlsplit(redirect)
    return (url.hostname in ('localhost', '127.0.0.1') and url.port is not None and
            origin in (f'http://localhost:{url.port}', f'http://127.0.0.1:{url.port}'))


def amazon_router(current_user, users, conversations):
    router = APIRouter(prefix='/api/amazon')

    @router.get('/status')
    def status(response: Response, user=Depends(current_user)):
        response.headers['Cache-Control'] = 'no-store'
        return status_for(user)

    @router.post('/connect')
    def connect(request: Request, response: Response, user=Depends(current_user)):
        cfg = config()
        if not cfg:
            raise HTTPException(503, 'Login with Amazon configuration required.')
        origin = request.headers.get('origin')
        sdk = local_popup(origin, cfg[2])
        if origin and not sdk and origin != cfg[2].removesuffix('/amazon/callback'):
            raise HTTPException(400, 'Open Chrona at the configured Amazon sign-in address.')
        response.headers['Cache-Control'] = 'no-store'
        rate_limit(users, user['_id'], 'connect', 8)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        users.update_one({'_id': user['_id']}, {'$set': {
            'amazonPending': {'state': digest(state), 'expires': time.time() + 600, 'origin': origin,
                              'sdk': sdk, 'verifier': cfg[3].encrypt(verifier.encode()).decode()}}})
        params = dict(scope=SCOPE, state=state, response_type='code',
                      code_challenge=challenge, code_challenge_method='S256')
        if sdk:
            return {'clientId': cfg[0], 'options': params}
        return {'url': 'https://www.amazon.com/ap/oa?' + urlencode(
            dict(params, client_id=cfg[0], redirect_uri=cfg[2]))}

    @router.post('/complete')
    async def complete(payload: Code, request: Request, user=Depends(current_user)):
        uid = user['_id']
        cfg = config()
        claim = secrets.token_hex(16)
        previous = cfg and users.find_one_and_update(
            {'_id': uid, 'amazonPending.state': digest(payload.state), 'amazonPending.expires': {'$gt': time.time()},
             'amazonPending.origin': request.headers.get('origin'), 'amazonPending.verifier': {'$exists': True}},
            {'$set': {'amazonPending': {'claim': claim}}}, projection={'amazonPending': 1})
        if not previous:
            raise HTTPException(400, 'Connection request expired. Try again.')
        try:
            pending = previous['amazonPending']
            params = {'code_verifier': cfg[3].decrypt(pending['verifier'].encode()).decode()}
            # Amazon's JavaScript SDK manages its own return URL.
            if not pending['sdk']:
                params['redirect_uri'] = cfg[2]
            async with httpx.AsyncClient(timeout=10) as http:
                tokens = await exchange(http, cfg, grant_type='authorization_code', code=payload.code, **params)
                tokens['identity'] = await identity(http, tokens['access'])
            link = {'enabled': False, 'generation': claim, 'sealed': seal(cfg, uid, tokens),
                    'connectedAt': time.time(), 'suffix': tokens['identity'][-4:]}
        except (LinkError, InvalidToken, httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HTTPException(400, 'Amazon connection failed. Try signing in again.') from None
        if not users.update_one({'_id': uid, 'amazonPending.claim': claim},
                                {'$set': {'amazon': link}, '$unset': {'amazonPending': ''}}).matched_count:
            raise HTTPException(409, 'Connection cancelled.')
        return {'connected': True, 'enabled': False}

    @router.post('/enable')
    async def enable(payload: Switch, user=Depends(current_user)):
        uid = user['_id']
        link = user.get('amazon') or {}
        if not link.get('sealed'):
            raise HTTPException(409, 'Connect Amazon first.')
        if payload.enabled:
            rate_limit(users, uid, 'enable', 10)
            try:
                await verify(users, user, enabling=True)
            except LinkError:
                raise HTTPException(409, 'Reconnect your Amazon account.') from None
            except httpx.HTTPError:
                raise HTTPException(503, 'Amazon is unavailable. Try again shortly.') from None
        if not users.update_one({'_id': uid, 'amazon.generation': link['generation']},
                                {'$set': {'amazon.enabled': payload.enabled, 'amazon.updatedAt': time.time(),
                                          'amazon.revision': secrets.token_hex(12)}}).matched_count:
            raise HTTPException(409, 'Amazon connection changed.')
        return {'enabled': payload.enabled}

    @router.delete('/disconnect')
    def disconnect(user=Depends(current_user)):
        uid = user['_id']
        users.update_one({'_id': uid}, {'$unset': {'amazon': '', 'amazonPending': ''}})
        conversations.update_many({'userId': uid}, {'$unset': {'shopping': '', 'amazonLock': '', 'amazonRequests': ''}})
        return {'connected': False, 'enabled': False}

    return router
