"""One-shot, client-area-only Windows capture. Never read the desktop DC."""
import base64
import ctypes as c
from ctypes import wintypes as w
import io
import os
import time
import re

import win32gui
import win32process
from PIL import Image, ImageStat
from native import unlocked, user

user.GetWindowDisplayAffinity.argtypes = [w.HWND,c.POINTER(w.DWORD)]
user.SetWindowDisplayAffinity.argtypes = [w.HWND,w.DWORD]
user.PrintWindow.argtypes = [w.HWND,w.HDC,w.UINT]
gdi = c.WinDLL('gdi32')
for name, args, restype in [
    ('CreateCompatibleDC',[w.HDC],w.HDC), ('DeleteDC',[w.HDC],w.BOOL),
    ('CreateDIBSection',[w.HDC,c.c_void_p,w.UINT,c.POINTER(c.c_void_p),w.HANDLE,w.DWORD],w.HBITMAP),
    ('SelectObject',[w.HDC,w.HANDLE],w.HANDLE),('DeleteObject',[w.HANDLE],w.BOOL)]:
    f = getattr(gdi,name)
    f.argtypes, f.restype = args, restype

BLOCK = re.compile(r'chron[aā] (?:atc|assistant)|password|passkey|1password|bitwarden|keepass|lastpass|vault|incognito|inprivate|private browsing|banking|sign[ -]?in|log[ -]?in|checkout|payment|verification code|\botp\b|credential|security key|\.env\b|secret key|windows security',re.I)


class CaptureError(Exception):
    pass


def target():
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not unlocked() or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return None
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        cls = win32gui.GetClassName(hwnd)
        if pid==os.getpid() or cls in ('Progman','WorkerW','Shell_TrayWnd','Credential Dialog Xaml Host'):
            return None
        title = win32gui.GetWindowText(hwnd)
        if not title or BLOCK.search(title):
            return None
        affinity = w.DWORD()
        if not user.GetWindowDisplayAffinity(hwnd,c.byref(affinity)) or affinity.value:
            return None
        return hwnd,pid,cls,title
    except Exception:
        return None


def check(expected,turn):
    if turn.stopped.is_set() or not expected or target()!=expected:
        raise CaptureError('target')


def native_frame(expected,turn):
    check(expected,turn)
    hwnd = expected[0]
    # Qt is per-monitor DPI aware. A top-down DIB in client coordinates spans monitors
    # without sampling other windows, borders or any overlaid top-level windows.
    rect = win32gui.GetClientRect(hwnd)
    width,height = rect[2:]
    if min(width,height)<60 or width*height>32_000_000:
        raise CaptureError('size')
    header = (w.DWORD*10)(40,width,-height,0x200001,0,0,0,0,0,0)
    ptr = c.c_void_p()
    dc = gdi.CreateCompatibleDC(None)
    bmp = old = None
    try:
        if not dc:
            raise CaptureError('target')
        bmp = gdi.CreateDIBSection(dc,header,0,c.byref(ptr),None,0)
        if not bmp or not ptr:
            raise CaptureError('target')
        old = gdi.SelectObject(dc,bmp)
        check(expected,turn)
        if not old or not user.PrintWindow(hwnd,dc,3):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            raise CaptureError('protected')
        gdi.GdiFlush()
        check(expected,turn)
        if rect!=win32gui.GetClientRect(hwnd):
            raise CaptureError('target')
        return Image.frombytes('RGB',(width,height),c.string_at(ptr,width*height*4),'raw','BGRX')
    finally:
        if old:
            gdi.SelectObject(dc,old)
        if bmp:
            gdi.DeleteObject(bmp)
        if dc:
            gdi.DeleteDC(dc)


def encode(images):
    out, total = [], 0
    for image in images:
        if min(image.size)<40 or image.width*image.height>32_000_000:
            raise CaptureError('size')
        image.thumbnail((3000,3000),Image.Resampling.LANCZOS)
        sample = image.convert('L')
        if ImageStat.Stat(sample).stddev[0]<1.5:
            raise CaptureError('blank')
        buffer = io.BytesIO()
        image.convert('RGB').save(buffer,'JPEG',quality=94,subsampling=0)
        total += buffer.tell()
        if total>8*1024*1024 or len(out)>=8:
            raise CaptureError('size')
        out.append(base64.b64encode(buffer.getvalue()).decode('ascii'))
    if not out:
        raise CaptureError('blank')
    return out


def capture(expected, turn, full, browser):
    check(expected,turn)
    if full and browser and expected[2].startswith('Chrome_WidgetWin'):
        try:
            frames = browser.page(expected,turn)
            check(expected,turn)
            images=encode(frames)
            check(expected,turn)
            return dict(images=images,scope='page')
        except PermissionError:
            raise CaptureError('protected')
        except Exception:
            check(expected,turn)
    try:
        images = encode([native_frame(expected,turn)])
    except CaptureError as exc:
        if str(exc)!='blank':
            raise
        time.sleep(.22)
        images = encode([native_frame(expected,turn)])
    check(expected,turn)
    return dict(images=images,scope='visible')
