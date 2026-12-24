"""Outbound-only channel. It accepts presence settings and answer text, never commands."""
import hashlib
import dialogue
import json
import os
import queue
import random
import socket
import threading
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
import win32cred
import pywintypes
from websockets.sync.client import connect


def endpoint():
    api = os.environ.get('CHRONA_ASSISTANT_API','http://127.0.0.1:8000').rstrip('/')
    url = urlsplit(api)
    if (not url.hostname or url.username or url.password or url.query or url.fragment or url.path or
            not (url.scheme == 'https' or (url.scheme == 'http' and url.hostname in ('127.0.0.1','::1','localhost')))):
        raise ValueError('Configure HTTPS or loopback HTTP')
    return api.replace('http','ws',1)+'/api/assistant/device'


def key(create):
    name = 'ChronaATC-Assistant-'+hashlib.sha256(endpoint().encode()).hexdigest()[:20]
    try:
        blob = win32cred.CredRead(name,win32cred.CRED_TYPE_GENERIC)['CredentialBlob']
        secret = bytes.fromhex(blob.decode('utf-16-le') if isinstance(blob,bytes) else blob)
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise
        if not create:
            return None
        secret = Ed25519PrivateKey.generate().private_bytes_raw()
        win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC,TargetName=name,UserName='Chrona',
            CredentialBlob=secret.hex(),Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE),0)
    return Ed25519PrivateKey.from_private_bytes(secret)


class Link(threading.Thread):
    def __init__(self,emit):
        super().__init__(daemon=True)
        self.emit = emit
        self.stop = threading.Event()
        self.pair = threading.Event()
        self.status = {}
        self.out = queue.Queue()
        self.approve = queue.Queue()
        self.online = False
        self.provider = False
        self.scope = self.permission = ''

    def run(self):
        delay=1
        while not self.stop.is_set():
            try:
                private = key(self.pair.is_set())
                if not private:
                    self.pair.wait(2)
                    continue
                with connect(endpoint(),open_timeout=75, close_timeout=1, ping_interval=10,
                             proxy=None, max_size=262144) as ws:
                    self.session(ws, private)
            except Exception:
                self.emit('network',None,'Connection interrupted. Retrying securely…')
            finally:
                if self.online:
                    delay=1
                    self.online = False
                    self.emit('armed',None,(False,False))
                while not self.out.empty():
                    self.out.get_nowait()
            if self.pair.is_set():
                self.stop.wait(1)
            else:
                self.pair.wait(random.uniform(delay/2,delay))
            delay=min(45,delay*2) if not self.pair.is_set() else 2

    def session(self,ws,private):
        challenge = json.loads(ws.recv(timeout=6))['challenge']
        if not challenge.startswith('chrona-desktop-v1:'):
            return
        pairing = self.pair.is_set()
        self.pair.clear()
        def send(**data):
            ws.send(json.dumps(data))
        send(public=private.public_key().public_bytes_raw().hex(),proof=private.sign(challenge.encode()).hex(),
             name=socket.gethostname(),pair=pairing)
        last = time.monotonic()
        while not self.stop.is_set():
            while not self.out.empty():
                packet = self.out.get_nowait()
                cancelled=packet.pop('_cancelled',None)
                if self.online and not (cancelled and cancelled.is_set()) and ('screen' not in packet or packet.get('scope')==self.scope):
                    send(**packet)
                packet=None
            if self.pair.is_set() and not self.online:
                return
            try:
                msg = json.loads(ws.recv(timeout=.15))
            except TimeoutError:
                if time.monotonic()-last > (7 if self.online else 130):
                    return
                continue
            kind = msg.get('type')
            if kind == 'code':
                self.emit('code',None,msg['code'])
            elif kind == 'confirm':
                self.emit('confirm',None,msg)
                until = time.monotonic()+47
                while time.monotonic()<until:
                    try:
                        code, yes = self.approve.get(timeout=.3)
                        if code == msg['code']:
                            send(approve=code if yes else '')
                            break
                    except queue.Empty:
                        pass
                else:
                    return
            elif kind == 'unpaired':
                self.emit('network',None,'Unpaired · choose Pair browser')
                while not self.stop.is_set() and not self.pair.wait(1):
                    pass
                return
            elif kind == 'paired':
                self.online = True
                self.emit('network',None,'Paired')
            elif kind == 'state' and self.online:
                last = time.monotonic()
                self.permission=msg.get('permission','')
                self.scope = msg.get('scope','')
                self.provider = bool(msg.get('provider'))
                self.emit('armed',None,(msg.get('armed') is True,msg.get('wake') is True))
                send(type='status',**self.status.copy())
            elif self.online and kind in ('part','end','error'):
                self.emit('cloud',msg.get('turn'),(kind,msg if kind=='end' else None if msg.get('reset') else msg.get('text','')))


def local_answer(turn, question, emit):
    model = os.getenv('CHRONA_OLLAMA_MODEL','qwen2.5:3b')
    if ':' in model and 'cloud' in model.lower():
        raise ValueError()
    lang=getattr(turn,'language',dialogue.language(question))
    messages = [dict(role='system', content='Plain text. You cannot execute actions.'+dialogue.instruction(lang)),
                dict(role='user',content=question)]
    size = 0
    pieces = []
    with httpx.Client(trust_env=False,timeout=55) as client:
        with client.stream('POST','http://127.0.0.1:11434/api/chat',
            json=dict(model=model,messages=messages,stream=True,options={'num_predict':1024})) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if turn.stopped.is_set():
                    return
                part = json.loads(line)
                chunk = part['message']['content']
                if not isinstance(chunk,str) or size+len(chunk)>16000:
                    raise ValueError()
                if chunk:
                    size += len(chunk)
                    pieces.append(chunk)
                if part.get('done') and size:
                    answer=''.join(pieces)
                    emit('part',turn,answer if dialogue.acceptable(answer,lang) else dialogue.clarification(lang))
                    emit('end',turn,None)
                    return
    raise ValueError()
