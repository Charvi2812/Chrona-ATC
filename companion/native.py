"""Session-scoped native controls. No keyboard hooks or shell command input."""
import ctypes
from ctypes import wintypes as w
from pathlib import Path
import subprocess
import sys
import winreg

import win32api
import win32event
import win32ts
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

user = ctypes.WinDLL('user32',use_last_error=True)
user.RegisterHotKey.argtypes = [w.HWND,ctypes.c_int,w.UINT,w.UINT]
user.UnregisterHotKey.argtypes = [w.HWND,ctypes.c_int]
user.OpenInputDesktop.restype = w.HANDLE
user.CloseDesktop.argtypes = [w.HANDLE]
KEY_ID = 7203
RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'


def primary():
    handle = win32event.CreateMutex(None,False,r'Local\ChronaATC.Assistant.1')
    return None if win32api.GetLastError()==183 else handle


def unlocked():
    desk = user.OpenInputDesktop(0,False,0x0100)
    if not desk:
        return False
    user.CloseDesktop(desk)
    return True


def login(enable=None):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_READ | (winreg.KEY_SET_VALUE if enable is not None else 0)) as key:
        try:
            existing = winreg.QueryValueEx(key,'ChronaAssistant')[0]
        except FileNotFoundError:
            existing = ''
        if enable is None:
            return bool(existing)
        if enable:
            args = [sys.executable] if getattr(sys,'frozen',False) else [
                str(Path(sys.executable).with_name('pythonw.exe')),str(Path(__file__).with_name('assistant.py'))]
            winreg.SetValueEx(key,'ChronaAssistant',0,winreg.REG_SZ,subprocess.list2cmdline(args))
        elif existing:
            winreg.DeleteValue(key,'ChronaAssistant')


def accessibility():
    animated = w.BOOL(1)
    user.SystemParametersInfoW(0x1042,0,ctypes.byref(animated),0)
    class Contrast(ctypes.Structure):
        _fields_ = [('size',w.UINT),('flags',w.DWORD),('scheme',w.LPWSTR)]
    hc = Contrast()
    hc.size = ctypes.sizeof(Contrast)
    user.SystemParametersInfoW(0x42,hc.size,ctypes.byref(hc),0)
    return not animated.value, bool(hc.flags & 1)


class Native(QWidget):
    pressed = Signal()
    suspended = Signal(bool)

    def __init__(self):
        super().__init__()
        self.registered = None
        self.hwnd = int(self.winId())
        win32ts.WTSRegisterSessionNotification(self.hwnd,win32ts.NOTIFY_FOR_THIS_SESSION)

    def shortcut(self,number):
        if self.registered == number:
            return True
        if self.registered:
            user.UnregisterHotKey(self.hwnd, KEY_ID)
            self.registered = None
        if number:
            if number not in range(1,13) or not user.RegisterHotKey(self.hwnd, KEY_ID,0x4000|2,0x70+number-1):
                return False
            self.registered = number
        return True

    def shutdown(self):
        self.shortcut(None)
        win32ts.WTSUnRegisterSessionNotification(self.hwnd)

    def nativeEvent(self,kind,message):
        msg = w.MSG.from_address(int(message))
        if msg.message == 0x312 and msg.wParam == KEY_ID and self.registered:
            self.pressed.emit()
            return True,0
        if msg.message == 0x2b1:  # WM_WTSSESSION_CHANGE
            if msg.wParam in (2,4,6,7):
                self.suspended.emit(True)
            elif msg.wParam in (1,3,8):
                self.suspended.emit(False)
        if msg.message == 0x218 and msg.wParam in (4,7,18):
            self.suspended.emit(msg.wParam == 4)
        return False,0
