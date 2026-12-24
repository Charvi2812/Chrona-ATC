"""Single-worker presence hub. Only public device keys and hashed browser grants persist."""
import asyncio
import production
from screen_analysis import Session
from desktop_language import dialogue
from voice_sessions import excluded
from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import os
import re
import secrets
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

GRACE = 6
LEASE = 100


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Presence:
    tabs: set = field(default_factory=set)
    selections: dict = field(default_factory=dict)
    update: dict = field(default_factory=dict)
    until: float = 0

    def selected(self):
        items = [s for key,s in self.selections.items() if key in self.tabs and s['expires'] > time.time()]
        if not items:
            return None
        rank = max(s['rank'] for s in items)
        best = [s for s in items if s['rank']==rank]
        if len({(s['chat'],s['client']) for s in best})>1:
            return None
        return best[-1]

    enabled: bool = False
    wake: bool = False
    socket: object = None
    status: dict = field(default_factory=dict)
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    def live(self):
        return self.enabled and (bool(self.tabs) or time.monotonic() < self.until)

    def leave(self, tab):
        self.tabs.discard(tab)
        self.selections.pop(tab,None)
        if not self.tabs:
            self.until = time.monotonic() + GRACE
        self.changed.set()

    def clear(self):
        self.tabs.clear()
        self.selections.clear()
        self.update = {}
        self.until = 0
        self.changed.set()


class Pair(BaseModel):
    code: str = Field(pattern=r'^[A-F0-9]{10}$')


class Settings(BaseModel):
    enabled: bool | None = None
    wake: bool | None = None
    logout: bool = False
    unpair: bool = False


class Selection(BaseModel):
    client: str = Field(default='', max_length=48)
    chat: str = Field(default='', pattern=r'^(?:[0-9a-f]{24})?$')
    rank: int = Field(default=0,ge=0,le=9007199254740991)
    busy: bool = False


def companion_router(current_user, devices, sessions):
    router = APIRouter(prefix='/api/assistant')
    pending, hubs = {}, {}
    attempts = {}

    def state(doc):
        return hubs.setdefault(doc['_id'], Presence(enabled=doc['enabled'], wake=doc['wake']))

    def grant(request: Request, user=Depends(current_user)):
        doc = devices.find_one({'owner':user['_id'], 'grant':digest(request.headers.get('x-chrona-device',''))})
        if not doc:
            raise HTTPException(403, 'Pair this browser again.')
        return doc

    @router.post('/pair')
    async def pair(body: Pair, user=Depends(current_user)):
        now = time.monotonic()
        attempts_for_user = attempts.setdefault(user['_id'],deque())
        while attempts_for_user and attempts_for_user[0] < now-60:
            attempts_for_user.popleft()
        if len(attempts_for_user) >= 15:
            raise HTTPException(429, 'Try again in a minute.')
        attempts_for_user.append(now)
        item = pending.pop(body.code, None)
        if not item or item[0] < now:
            raise HTTPException(400, 'Request a fresh code from the tray.')
        _, claim, result = item
        token = secrets.token_urlsafe(32)
        claim.set_result((user['_id'], user['email'], digest(token)))
        try:
            name = await asyncio.wait_for(result, 55)
        except TimeoutError:
            name = None
        if not name:
            raise HTTPException(403, 'Pairing was not approved on the PC.')
        return {'grant': token, 'name': name}

    @router.get('/devices')
    def list_devices(request: Request,user=Depends(current_user)):
        active=digest(request.headers.get('x-chrona-device',''))
        return [{'id':doc['_id'],'name':doc['name'],'current':doc['grant']==active}
                for doc in devices.find({'owner':user['_id']})]

    @router.delete('/devices/{identity}')
    async def revoke_device(identity:str,user=Depends(current_user)):
        doc=devices.find_one_and_delete({'_id':identity,'owner':user['_id']})
        if not doc:
            raise HTTPException(404,'Device not found.')
        hub=hubs.pop(identity,None)
        if hub:
            hub.enabled=False
            hub.clear()
            if hub.socket:
                await hub.socket.close(4003)
        return {'ok':True}

    @router.post('/settings')
    async def settings(body: Settings, doc=Depends(grant)):
        hub = state(doc)
        match = {'_id':doc['_id'], 'grant':doc['grant']}
        if body.unpair:
            hub.enabled = False
            hub.clear()
            devices.delete_one(match)
            hubs.pop(doc['_id'], None)
            if hub.socket:
                await hub.socket.close(4003)
        elif body.logout:
            hub.clear()
        else:
            changes = {k:v for k,v in [('enabled',body.enabled),('wake',body.wake)] if v is not None}
            if changes:
                devices.update_one(match, {'$set':changes})
                for key, value in changes.items():
                    setattr(hub, key, value)
                hub.changed.set()
        return {'ok': True}

    @router.post('/presence')
    async def presence(request: Request, selection: Selection = Selection(), doc=Depends(grant)):
        # current_user already verified this bearer. Cap the open lease at its expiry.
        claims=request.state.claims
        expires=claims['exp']
        hub = state(doc)
        tab = secrets.token_hex(12)

        async def events():
            end = time.monotonic()+LEASE
            if not await asyncio.to_thread(devices.count_documents,{'_id':doc['_id'],'grant':doc['grant'],'owner':doc['owner']},limit=1):
                return
            hub.tabs.add(tab)
            hub.selections[tab] = dict(selection.model_dump(),expires=expires)
            hub.changed.set()
            previous = None
            try:
                while tab in hub.tabs and time.monotonic() < end and time.time()<expires:
                    if await request.is_disconnected() or await asyncio.to_thread(sessions.db.revoked.find_one,{'_id':claims['sid']}):
                        break
                    status = dict(hub.status if hub.socket else {}, online=bool(hub.socket),
                                  name=doc['name'], enabled=hub.enabled, wake=hub.wake, desktopTurn=hub.update,
                                  provider='Chrona master configured' if os.getenv('GROQ_API_KEY') else 'Groq key missing')
                    yield (json.dumps(status) if previous != status else '') + '\n'
                    previous = status
                    await asyncio.sleep(2)
            finally:
                if tab in hub.tabs:
                    hub.leave(tab)
                    if not hub.tabs and time.time()>=expires:
                        hub.clear()
        return StreamingResponse(events(), media_type='application/x-ndjson',
                                 headers={'Cache-Control':'no-store', 'X-Accel-Buffering':'no'})

    async def enroll(ws, identity, name):
        code = secrets.token_hex(5).upper()
        loop = asyncio.get_running_loop()
        claim, result = loop.create_future(), loop.create_future()
        pending[code] = (time.monotonic()+120, claim, result)
        try:
            await ws.send_json({'type':'code', 'code':code})
            owner, email, token = await asyncio.wait_for(claim, 120)
            await ws.send_json({'type':'confirm', 'email':email, 'code':code})
            reply = await asyncio.wait_for(ws.receive_json(), 50)
            if reply != {'approve':code} or result.done():
                return None
            doc = dict(_id=identity, name=name, owner=owner, grant=token, enabled=True, wake=False)
            devices.insert_one(doc)
            result.set_result(name)
            return doc
        finally:
            pending.pop(code, None)
            if not result.done():
                result.set_result(None)

    @router.websocket('/device')
    async def device(ws: WebSocket):
        local = ws.client and ws.client.host in ('127.0.0.1','::1','testclient')
        if ws.headers.get('origin') or ((production.PRODUCTION or not local) and ws.url.scheme != 'wss'):
            await ws.close(1008)
            return
        await ws.accept()
        hub = task = None
        try:
            challenge = 'chrona-desktop-v1:'+secrets.token_hex(32)
            await ws.send_json({'challenge':challenge})
            data = await asyncio.wait_for(ws.receive_json(), 10)
            if len(str(data))>2048:
                return
            public = bytes.fromhex(data['public'])
            Ed25519PublicKey.from_public_bytes(public).verify(bytes.fromhex(data['proof']), challenge.encode())
            identity = hashlib.sha256(public).hexdigest()
            doc = await asyncio.to_thread(devices.find_one, {'_id': identity})
            if not doc:
                if data.get('pair') is not True:
                    await ws.send_json({'type':'unpaired'})
                    return
                name = re.sub(r'[^\w .-]', '', str(data.get('name','PC')))[:50] or 'PC'
                if len(pending)>=64:
                    return
                doc = await enroll(ws, identity, name)
                if not doc:
                    return
            hub = state(doc)
            if hub.socket is not None:
                await ws.close(4009)
                return
            hub.socket = ws
            seen = deque(maxlen=128)
            await ws.send_json({'type':'paired'})

            context = Session()
            salt = secrets.token_hex(16)

            def scope(selection):
                if not selection or selection['busy']:
                    return ''
                return digest(salt+json.dumps([selection['client'],selection['chat']]))

            async def answer(turn, text, selection, ref, explicit, packet, speech):
                def valid():
                    active = hub.selected()
                    return (hub.socket is ws and hub.live() and active and selection and not active['busy']
                            and active['client']==selection['client'] and active['chat']==selection['chat'])
                async def emit(part):
                    if not valid():
                        raise asyncio.CancelledError()
                    await ws.send_json(dict(type='part',turn=turn,text=part or '',reset=part is None))
                try:
                    async with asyncio.timeout(120):
                        if not valid():
                            raise ValueError()
                        await asyncio.to_thread(production.charge,sessions.db,doc['owner'])
                        if packet is not None:
                            await asyncio.to_thread(production.charge,sessions.db,doc['owner'],'IMAGE')
                        context.select(doc,selection)
                        lang=dialogue.language(text,context.language,speech)
                        if packet is not None:
                            if excluded(text) or ref or not isinstance(packet,dict):
                                raise ValueError()
                            result=await context.screen(sessions.db,doc,selection,text,packet,valid,lang)
                        else:
                            continuation=(not ref and not explicit and bool(context.language) and
                                          not context.previous and dialogue.plan(text,True)['action']=='follow')
                            context.clear()
                            result=await sessions.answer(doc,turn,text,selection,emit,valid,reply_to=ref,
                                                         explicit_input=explicit,lang=lang,continuation=continuation)
                            context.select(doc,selection)
                            context.language=lang
                            context.until=time.monotonic()+300
                    if result.get('chat'):
                        hub.update = dict(turn=turn,client=selection['client'],chat=result['chat'],revision=result['revision'])
                    if valid():
                        await ws.send_json(dict(type='end',turn=turn,**result))
                except asyncio.CancelledError:
                    if hub.socket is ws and hub.live() and not asyncio.current_task().cancelling():
                        await ws.send_json(dict(type='error',turn=turn))
                    raise
                except Exception:
                    if hub.socket is ws:
                        await ws.send_json(dict(type='error',turn=turn))

            last = time.monotonic()
            while hub.socket is ws:
                hub.changed.clear()
                if not hub.live() and task:
                    task.cancel()
                selected=hub.selected()
                if not selected or not hub.live() or time.monotonic()>=context.until:
                    context.clear()
                elif not task or task.done():
                    context.select(doc,selected)
                await ws.send_json(dict(type='state', scope=scope(selected), permission=digest('screen:'+doc['grant']), armed=hub.live(), wake=hub.wake, provider=bool(os.getenv('GROQ_API_KEY'))))
                deadline = time.monotonic()+2
                while not hub.changed.is_set() and time.monotonic() < deadline:
                    try:
                        event = await asyncio.wait_for(ws.receive_json(), .25)
                    except TimeoutError:
                        if time.monotonic()-last > 10:
                            return
                        continue
                    last = time.monotonic()
                    kind = event.get('type')
                    if kind == 'status':
                        hub.status = {k:str(event.get(k,''))[:160] for k in ('mic','shortcut','speech','state','wakeStatus','lastTrigger','level','engine','version')}
                    elif kind == 'forgetScreen':
                        if task:
                            task.cancel()
                        context.clear()
                    elif kind == 'cancel' and task:
                        task.cancel()
                    elif kind == 'revoke':
                        hub.enabled = False
                        hub.clear()
                        devices.delete_one({'_id':identity})
                        hubs.pop(identity, None)
                        return
                    elif kind == 'question' and event.get('source') == 'desktop' and hub.live():
                        turn = str(event.get('turn',''))
                        query = event.get('text')
                        if (not re.fullmatch('[a-f0-9]{32}',turn) or turn in seen or
                                not isinstance(query,str) or not 1 <= len(query.strip()) <= 2000):
                            continue
                        seen.append(turn)
                        if task:
                            task.cancel()
                        selected = hub.selected()
                        if event.get('chat') and (not selected or selected['chat']!=event['chat']):
                            await ws.send_json(dict(type='error',turn=turn))
                            continue
                        ref = event.get('replyTo') or ''
                        if ref and (not event.get('chat') or not re.fullmatch('[a-f0-9]{32}',str(ref))):
                            await ws.send_json(dict(type='error',turn=turn))
                            continue
                        packet=event.pop('screen',None)
                        if packet is not None and (not scope(selected) or event.get('scope')!=scope(selected)):
                            await ws.send_json(dict(type='error',turn=turn))
                            continue
                        speech='hi' if event.get('speech')=='hi' else ''
                        task=asyncio.create_task(answer(turn,query,selected,ref,event.get('input') is True and not ref,
                                                       packet,speech))
                        packet=None
        except (WebSocketDisconnect, TimeoutError, InvalidSignature, ValueError, KeyError,
                TypeError, AttributeError, RuntimeError):
            pass
        finally:
            if task:
                task.cancel()
            if hub and hub.socket is ws:
                hub.socket = None
                hub.status = {}
            try:
                await ws.close()
            except (RuntimeError, WebSocketDisconnect):
                pass
    return router
