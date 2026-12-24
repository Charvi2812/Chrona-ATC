"""Public distribution settings, verified speech assets and manual updates."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

import httpx
from models import MODELS, NAME, SHA, install_wake

VERSION = 'development'
REPO = ''
PRODUCTION = False
SPEECH = 'https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/'
ASSETS = [
    ('small/config.json',2370,'b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828'),
    ('small/tokenizer.json',2203239,'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab'),
    ('small/vocabulary.txt',459861,'34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'),
    ('small/model.bin',483546902,'3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671'),
    ('gigaspeech.tar.bz2',17626723,SHA),
]
TOTAL = sum(x[1] for x in ASSETS)


def configure():
    global VERSION, REPO, PRODUCTION
    if not getattr(sys,'frozen',False):
        return
    cfg=json.loads((Path(sys._MEIPASS)/'distribution.json').read_text(encoding='utf-8-sig'))
    if cfg['mode']=='development':
        return
    VERSION=cfg['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+',VERSION):
        raise ValueError('Invalid version')
    if cfg['mode']=='test':
        VERSION+='-test'
        os.environ.update(CHRONA_ASSISTANT_API='http://127.0.0.1:8000', CHRONA_WEB_ORIGIN='http://localhost:3000')
        return
    for name in ('CHRONA_WEB_ORIGIN','CHRONA_ASSISTANT_API'):
        if not re.fullmatch(r'https://(?:[a-z0-9-]+\.)+[a-z]{2,24}',cfg[name]):
            raise ValueError('Invalid release origin')
        os.environ[name]=cfg[name]
    REPO=cfg['repository']
    if not re.fullmatch(r'[\w-]+/[\w.-]+',REPO) or REPO.split('/')[1] in ('.','..'):
        raise ValueError('Invalid distribution repository')
    PRODUCTION=True


def latest():
    response=httpx.get('https://api.github.com/repos/'+REPO+'/releases/latest',timeout=10)
    response.raise_for_status()
    data=response.json()
    tag=data['tag_name'].removeprefix('v')
    if (re.fullmatch(r'\d+\.\d+\.\d+',tag) and
        any(a['name']=='Chrona-ATC-Setup.exe' for a in data['assets']) and
        tuple(map(int,tag.split('.')))>tuple(map(int,VERSION.split('.')))):
        return tag
    return ''


def valid(path, size, digest):
    if not path.is_file() or path.stat().st_size!=size:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()==digest


def download(client,url,path,size,digest,progress,stop):
    if valid(path,size,digest):
        progress(size)
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    partial=path.with_suffix(path.suffix+'.part')
    start=partial.stat().st_size if partial.exists() else 0
    if start>=size:
        if valid(partial,size,digest):
            partial.replace(path)
            progress(size)
            return
        partial.unlink()
        start=0
    headers={'Accept-Encoding':'identity'}
    if start:
        headers['Range']=f'bytes={start}-'
    with client.stream('GET',url,headers=headers) as response:
        response.raise_for_status()
        if response.status_code==200:
            start=0
        elif response.status_code!=206 or response.headers.get('content-range')!=f'bytes {start}-{size-1}/{size}':
            partial.unlink(missing_ok=True)
            raise ValueError('Unexpected response range')
        with partial.open('ab' if start else 'wb') as out:
            for chunk in response.iter_bytes(256*1024):
                if stop.is_set():
                    raise InterruptedError()
                start+=len(chunk)
                if start>size:
                    raise ValueError('Unexpected model size')
                out.write(chunk)
                progress(start)
    if not valid(partial,size,digest):
        if start>=size:
            partial.unlink(missing_ok=True)
        raise ValueError('Incomplete or corrupt download')
    partial.replace(path)


def prepare(progress,stop):
    def require_https(request):
        if request.url.scheme!='https':
            raise ValueError('Insecure model redirect')
    offset=0
    with httpx.Client(timeout=60,follow_redirects=True,event_hooks={'request':[require_https]}) as client:
        for filename,size,digest in ASSETS:
            url=(SPEECH+filename.split('/')[-1] if filename.startswith('small/') else
                 'https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/'+NAME+'.tar.bz2')
            download(client,url,MODELS/filename,size,digest,lambda n:progress(offset+n),stop)
            offset+=size
            if stop.is_set():
                raise InterruptedError()
    install_wake(offline=True)
    subprocess.run([sys.executable,'--check-models','--model','small'],check=True,
                   timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)


def setup():
    from PySide6.QtCore import QObject, Signal, Qt
    from PySide6.QtWidgets import QProgressDialog, QMessageBox
    class Events(QObject):
        progress=Signal(int)
        done=Signal(bool)
    while True:
        stop=threading.Event()
        dialog=QProgressDialog('Preparing local speech and wake words · 504 MB on first use',
                               'Cancel',0,TOTAL+1)
        dialog.setWindowTitle('Chrona ATC · Voice setup')
        dialog.setMinimumDuration(0)
        dialog.setWindowModality(Qt.ApplicationModal)
        events=Events()
        success=[]
        def update(value):
            dialog.setValue(value)
            if value==TOTAL:
                dialog.setLabelText('Checking Hey Chrona, Hey ATC and speech recognition…')
        def finish(ok):
            success.append(ok)
            dialog.accept()
        events.progress.connect(update,Qt.QueuedConnection)
        events.done.connect(finish,Qt.QueuedConnection)
        def worker():
            try:
                prepare(events.progress.emit,stop)
            except Exception:
                events.done.emit(False)
            else:
                events.done.emit(True)
        threading.Thread(target=worker,daemon=True).start()
        dialog.exec()
        stop.set()
        if not success or success[0]:
            return bool(success)
        if QMessageBox.warning(None,'Chrona ATC · Voice setup',
                'Models could not be downloaded, verified or loaded. Check internet access, free space and CPU compatibility. Retry resumes valid partial files.',
                QMessageBox.Retry|QMessageBox.Cancel)!=QMessageBox.Retry:
            return False
