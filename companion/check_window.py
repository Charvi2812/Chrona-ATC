"""Opt-in hardware smoke test. Only the unique test window may be captured."""
import os
import subprocess
import sys
import time
import uuid
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import win32gui
from core import Turn
from overlay import Logo
import screen_capture as cap


def test():
    app=QApplication([])
    name='Synthetic '+uuid.uuid4().hex
    path=os.path.join(os.path.dirname(os.path.dirname(sys.executable)),'Scripts','python.exe')
    child=subprocess.Popen([sys._base_executable,'-B','-c',"""import sys
sys.path.insert(0,sys.argv[2])
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtCore import QTimer
import sys
app=QApplication([])
w=QLabel('  Algebra test    2 + 2 = ?')
w.setWindowTitle(sys.argv[1])
w.setStyleSheet('background:#23ae66; color:black; font-size:38px')
w.resize(740,380)
w.show()
w.raise_()
w.activateWindow()
QTimer.singleShot(15000,app.quit)
app.exec()""",name,os.path.join(sys.prefix,'Lib','site-packages')])
    try:
        for _ in range(50):
            QTest.qWait(100)
            hwnd=win32gui.FindWindow(None,name)
            if hwnd:
                try: win32gui.SetForegroundWindow(hwnd)
                except Exception: pass
                QTest.qWait(300)
                break
        expected=cap.target()
        print('fixture',bool(hwnd),'in focus',hwnd==win32gui.GetForegroundWindow(),'capture allowed',bool(expected),'pid matches',bool(expected and expected[1]==child.pid))
        assert expected and expected[3]==name and expected[1]==child.pid,'Test target unavailable'
        turn=Turn()
        img=cap.native_frame(expected,turn)
        assert img.getpixel((15,10))==(35,174,102), 'Unexpected test background'
        assert cap.encode([img])
        logo=Logo()
        logo.enter('processing')
        left,top=win32gui.ClientToScreen(hwnd,(0,0))
        logo.move(left+100,top+30)
        cap.user.SetWindowDisplayAffinity(int(logo.winId()),0x11)
        QTest.qWait(400)
        assert cap.native_frame(expected,turn).tobytes()==img.tobytes()
        print('PASS native synthetic window, overlay exclusion, physical pixels',img.size,'monitors',len(app.screens()))
        assert cap.capture(expected,turn,True,None)['scope']=='visible'
        child.terminate()
        child.wait(3)
        try:
            cap.native_frame(expected,turn)
            raise AssertionError('Unexpected target')
        except cap.CaptureError:
            print('PASS unavailable window fails closed')
        logo.dismiss()
    finally:
        if child.poll() is None:
            child.terminate()


if __name__=='__main__':
    test()
