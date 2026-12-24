"""Standalone smoke with the test EXE. Downloads only public speech files to a fresh cache."""
from pathlib import Path
import os
import sys

exe=Path('dist/ChronaAssistant/ChronaAssistant.exe').resolve(strict=True)
root=Path('build/download-test').resolve()
root.mkdir(exist_ok=True)
os.environ['LOCALAPPDATA']=str(root)
import distribution
import threading

if __name__=='__main__':
    sys.executable=str(exe)
    progress=[]
    def report(n):
        if not progress or n//50000000!=progress[-1]//50000000:
            print(n,flush=True)
        progress.append(n)
    distribution.prepare(report,threading.Event())
    assert progress[-1]==distribution.TOTAL
    print('Verified downloads and model startup')
