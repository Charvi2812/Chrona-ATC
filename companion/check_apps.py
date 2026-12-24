"""Manual opt-in smoke test. Isolated synthetic docs only, never upload or save frames."""
import os
from pathlib import Path
import subprocess
import tempfile
import uuid
import sys

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import win32com.client
import win32gui
from core import Turn
from screen_capture import target, native_frame, encode


def verify(name):
    for i in range(110):
        QTest.qWait(200)
        def focus(hwnd,_):
            if name in win32gui.GetWindowText(hwnd) and win32gui.IsWindowVisible(hwnd):
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass
        win32gui.EnumWindows(focus,None)
        expected=target()
        if expected and name in expected[3]:
            QTest.qWait(4500 if name.startswith('Code_') else 750)
            if expected!=target():
                continue
            img=native_frame(expected,Turn())
            assert encode([img])
            print('PASS',name.split('_')[0],img.size,flush=True)
            return expected[0]
    raise AssertionError('Synthetic target unavailable')


def run(kind,root):
    name=kind+'_'+uuid.uuid4().hex
    if kind=='Code':
        editor=Path(os.environ['LOCALAPPDATA'])/'Programs/Microsoft VS Code/Code.exe'
        test=root/(name+'.py')
        test.write_text('def square(x):\n    return x * x\n\nprint(square(7))\n')
        settings=root/'profile'/'User'
        settings.mkdir(parents=True,exist_ok=True)
        (settings/'settings.json').write_text('{"workbench.startupEditor":"none","window.title":"'+name+'","telemetry.telemetryLevel":"off"}')
        environment=os.environ.copy()
        environment.pop('ELECTRON_RUN_AS_NODE',None)
        proc=subprocess.Popen([str(editor),'--new-window','--disable-extensions','--skip-welcome','--skip-release-notes',
                               '--user-data-dir',str(root/'profile'),'--extensions-dir',str(root/'extensions'),str(test)],env=environment)
        try:
            verify(name)
        finally:
            def close_test(hwnd,_):
                if name in win32gui.GetWindowText(hwnd):
                    win32gui.PostMessage(hwnd,16,0,0)
            win32gui.EnumWindows(close_test,None)
    elif kind=='PowerShell':
        cmd="$Host.UI.RawUI.WindowTitle='"+name+"'; Write-Error 'Sample error: invalid argument'; Start-Sleep -Seconds 14"
        subprocess.Popen(['powershell.exe','-NoProfile','-Command',cmd],creationflags=subprocess.CREATE_NEW_CONSOLE)
        verify(name)
    elif kind=='Word':
        path=root/(name+'.txt')
        path.write_text('Algebra practice\nSolve x + 3 = 8\n')
        word=win32com.client.DispatchEx('Word.Application')
        doc=None
        try:
            doc=word.Documents.Open(str(path),ReadOnly=True,AddToRecentFiles=False)
            word.Visible=True
            doc.Activate()
            verify(name)
        finally:
            if doc is not None:
                doc.Close(False)
            if not word.Documents.Count:
                word.Quit()
    elif kind=='PowerPoint':
        ppt=win32com.client.Dispatch('PowerPoint.Application')
        doc=ppt.Presentations.Add(True)
        try:
            slide=doc.Slides.Add(1,1)
            slide.Shapes.Title.TextFrame.TextRange.Text='Synthetic slide on data structures'
            doc.SaveAs(str(root/(name+'.pptx')))
            doc.Windows(1).Activate()
            verify(name)
        finally:
            doc.Saved=True
            doc.Close()


if __name__=='__main__':
    app=QApplication([])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for kind in sys.argv[1:] or ['Word','PowerPoint','PowerShell','Code']:
            try:
                run(kind,Path(tmp))
            except Exception as error:
                print('FAIL',kind,type(error).__name__,str(error)[:80],flush=True)
