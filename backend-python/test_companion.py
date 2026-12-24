"""Authenticated desktop tests, isolated from actual users and devices."""
import concurrent.futures
import os
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

os.environ['CHRONO_LOCAL_DEMO_DB'] = '1'
import main
from companion_api import Presence


class Desktop(unittest.TestCase):
    def setUp(self):
        assert 'mongomock' in type(main.mongo).__module__
        self.client = self.enterContext(TestClient(main.app))
        self.key = Ed25519PrivateKey.generate()
        self.docs = main.db.assistant_devices
        self.docs.delete_many({})
        self.users = []
        for n in ('a','b'):
            doc = dict(email=n+'@example.org',name=n)
            main.users.delete_many({'email':doc['email']})
            main.users.insert_one(doc)
            self.users.append({'Authorization':'Bearer '+main.create_token(doc)})

    def sign(self,ws):
        challenge = ws.receive_json()['challenge']
        return dict(public=self.key.public_key().public_bytes_raw().hex(),
                    proof=self.key.sign(challenge.encode()).hex(),pair=True,name='Test PC')

    def test_renewal_and_grace(self):
        hub = Presence(enabled=True,tabs={'a','b'})
        hub.leave('a')
        self.assertTrue(hub.live())
        hub.leave('b')
        self.assertTrue(hub.live())
        with patch('companion_api.time.monotonic',return_value=time.monotonic()+10):
            self.assertFalse(hub.live())
        hub.tabs.add('new')
        self.assertTrue(hub.live())
        hub.clear()
        self.assertFalse(hub.live())

    def test_auth_pair_replay_and_revocation(self):
        post = self.client.post
        path = '/api/assistant/'
        self.assertEqual(post(path+'presence').status_code,401)
        with self.client.websocket_connect(path+'device') as ws:
            signature = self.sign(ws)
            ws.send_json(signature)
            code = ws.receive_json()['code']
            with concurrent.futures.ThreadPoolExecutor(1) as worker:
                result = worker.submit(post,path+'pair',json={'code':code},headers=self.users[0])
                self.assertEqual(ws.receive_json()['email'],'a@example.org')
                ws.send_json(dict(approve=code))
                token = result.result(timeout=5).json()['grant']
            self.assertEqual(ws.receive_json()['type'],'paired')
            self.assertFalse(ws.receive_json()['armed'])
            self.assertEqual(post(path+'pair',json={'code':code},headers=self.users[1]).status_code,400)
            a,b = [dict(h,**{'X-Chrona-Device':token}) for h in self.users]
            for headers in [b,self.users[0]]:
                self.assertEqual(post(path+'settings',headers=headers,json={'enabled':True}).status_code,403)
            device=self.client.get(path+'devices',headers=a).json()[0]
            self.assertTrue(device['current'])
            self.assertEqual(self.client.get(path+'devices',headers=b).json(),[])
            self.assertEqual(self.client.delete(path+'devices/'+device['id'],headers=b).status_code,404)
            self.assertEqual(post(path+'settings',headers=a,json={'enabled':False}).status_code,200)
            self.assertFalse(ws.receive_json()['armed'])
            self.assertEqual(post(path+'settings',headers=a,json={'unpair':True}).status_code,200)
            self.assertEqual(post(path+'presence',headers=a).status_code,403)
        with self.client.websocket_connect(path+'device') as ws:
            ws.receive_json()
            ws.send_json(signature)
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()

    def test_no_browser_socket(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('/api/assistant/device',headers={'Origin':'https://example.org'}):
                pass
