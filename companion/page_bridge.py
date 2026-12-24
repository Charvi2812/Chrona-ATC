"""Optional, explicitly paired Chromium tab. No remote commands or polling for pixels."""
import base64
import hashlib
import hmac
import io
import json
import queue
import re
import secrets
import threading
import time

from PIL import Image
from websockets.sync.server import serve
from screen_capture import check, CaptureError


class Browser:
    def __init__(self):
        self.key = secrets.token_hex(16)
        self.pending = queue.Queue(1)
        self.connected = threading.Lock()
        self.server = serve(self.client,'127.0.0.1',17647,
            origins=[re.compile(r'chrome-extension://[a-p]{32}')],compression=None,
            max_size=12*1024*1024,close_timeout=1)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def close(self):
        self.key = ''
        self.server.shutdown()

    def client(self,ws):
        challenge = secrets.token_hex(24)
        ws.send(challenge)
        mac = hmac.new(self.key.encode(),challenge.encode(),'sha256').hexdigest()
        if not self.key or not hmac.compare_digest(ws.recv(timeout=4),mac) or not self.connected.acquire(False):
            return
        try:
            ws.send('ready')
            while self.key:
                try:
                    target,turn,reply,until = self.pending.get(timeout=5)
                except queue.Empty:
                    if not ws.ping().wait(2):
                        return
                    ws.send('keepalive')
                    continue
                try:
                    check(target,turn)
                    if time.monotonic()>=until:
                        raise CaptureError('timeout')
                    ws.send(json.dumps({'title':target[3]}))
                    data = json.loads(ws.recv(timeout=12))
                    if data=='sensitive':
                        reply.put('sensitive')
                    else:
                        reply.put(data)
                except Exception:
                    reply.put(None)
                    return
        finally:
            self.connected.release()

    def page(self,target,turn):
        if not self.connected.locked():
            raise CaptureError('unavailable')
        reply = queue.SimpleQueue()
        until = time.monotonic()+13
        self.pending.put_nowait((target,turn,reply,until))
        while True:
            check(target,turn)
            try:
                data = reply.get(timeout=.15)
                break
            except queue.Empty:
                if time.monotonic()>=until:
                    raise CaptureError('timeout')
        if data=='sensitive':
            raise PermissionError()
        if not isinstance(data,list) or not 1<=len(data)<=8:
            raise CaptureError('size')
        pixels = 0
        for frame in data:
            with Image.open(io.BytesIO(base64.b64decode(frame,validate=True)),formats=['JPEG']) as img:
                pixels += img.width*img.height
                if pixels>32_000_000:
                    raise CaptureError('size')
                yield img
