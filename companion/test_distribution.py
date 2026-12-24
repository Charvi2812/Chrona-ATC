import tempfile
import hashlib
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import distribution as d


class Distribution(unittest.TestCase):
    def test_resume_and_integrity(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        target=Path(root)/'model.bin'
        partial=Path(str(target)+'.part')
        partial.write_bytes(b'123')
        def handle(request):
            self.assertEqual(request.headers.get('range'),'bytes=3-')
            return httpx.Response(206,content=b'456',headers={'Content-Range':'bytes 3-5/6'})
        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            def run(digest):
                d.download(client,'https://example.org/model',target,6,digest,lambda n:None,threading.Event())
            with self.assertRaises(ValueError):
                run('wrong')
            self.assertFalse(target.exists())
            partial.write_bytes(b'123')
            run(hashlib.sha256(b'123456').hexdigest())
            self.assertEqual(target.read_bytes(),b'123456')
            run(hashlib.sha256(b'123456').hexdigest())

    @patch.object(d,'VERSION','1.0.0')
    @patch.object(d.httpx,'get')
    def test_update(self,get):
        for tag,expected in [('v1.2.1','1.2.1'),('v1.0.0',''),('v0.9.9',''),('v3.0.0.exe','')]:
            get.return_value.json.return_value=dict(tag_name=tag,assets=[{'name':'Chrona-ATC-Setup.exe'}])
            self.assertEqual(d.latest(),expected)
