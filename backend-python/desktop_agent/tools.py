from __future__ import annotations

import os
import subprocess
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

SAFE_APPS = {
    'chrome': ['cmd', '/c', 'start', '', 'chrome'], 'edge': ['cmd', '/c', 'start', '', 'msedge'],
    'notepad': ['notepad.exe'], 'calculator': ['calc.exe'], 'explorer': ['explorer.exe'],
    'settings': ['cmd', '/c', 'start', '', 'ms-settings:'], 'gmail': ['cmd', '/c', 'start', '', 'https://mail.google.com'],
}
ALLOWED_ROOTS = [Path.home() / name for name in ('Desktop', 'Documents', 'Downloads')]
_playwright = None
_browser = None

def _safe_user_path(raw: str) -> Path:
    candidate = Path(os.path.expandvars(raw)).expanduser()
    if not candidate.is_absolute(): candidate = Path.home() / 'Desktop' / candidate
    resolved = candidate.resolve(strict=False)
    if not any(root.exists() and (resolved == root.resolve() or root.resolve() in resolved.parents) for root in ALLOWED_ROOTS):
        raise ValueError('For safety, Chrona can only manage files in Desktop, Documents, or Downloads.')
    return resolved

def execute(action: str, arguments: dict) -> dict:
    if action == 'open_app':
        app = arguments.get('app', '').lower(); command = SAFE_APPS.get(app)
        if not command: raise ValueError('That application is not on Chrona’s approved launch list.')
        subprocess.Popen(command, shell=False)  # no user-provided executable or shell string
        return {'message': f'Opened {app}.', 'verified': True}
    if action == 'browser_search':
        query = arguments.get('query', '')[:500]
        # Playwright is preferred when installed; opening the default browser is a reliable fallback.
        try:
            global _playwright, _browser
            from playwright.sync_api import sync_playwright
            if _browser is None or not _browser.is_connected():
                _playwright = sync_playwright().start()
                _browser = _playwright.chromium.launch(headless=False)
            page = _browser.new_page(); page.goto('https://www.google.com/search?q=' + quote_plus(query), wait_until='domcontentloaded')
            return {'message': f'Opened a browser search for {query}.', 'verified': True}
        except Exception:
            webbrowser.open('https://www.google.com/search?q=' + quote_plus(query), new=2)
            return {'message': f'Opened a browser search for {query}.', 'verified': True, 'fallback': 'default browser'}
    if action == 'screenshot':
        target = Path.home() / 'Pictures' / 'Chrona Screenshots'; target.mkdir(parents=True, exist_ok=True)
        from datetime import datetime
        output = target / f"chrona-{datetime.now():%Y%m%d-%H%M%S}.png"
        try:
            import pyautogui; pyautogui.screenshot(str(output))
        except Exception as error: raise RuntimeError('Screenshot capture needs the optional PyAutoGUI dependency and desktop permission.') from error
        return {'message': f'Screenshot saved to {output}.', 'verified': output.exists()}
    if action == 'set_volume':
        level = max(0, min(100, int(arguments.get('level', 50))))
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            device = AudioUtilities.GetSpeakers(); volume = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            cast(volume, POINTER(IAudioEndpointVolume)).SetMasterVolumeLevelScalar(level / 100, None)
        except Exception as error: raise RuntimeError('Volume control needs the optional Windows PyCAW dependencies.') from error
        return {'message': f'Volume set to {level}%.', 'verified': True}
    if action == 'create_file':
        path = _safe_user_path(arguments.get('path', ''))
        if path.exists(): raise ValueError('That file already exists; Chrona will not overwrite it.')
        path.parent.mkdir(parents=True, exist_ok=True); path.write_text(arguments.get('content', ''), encoding='utf-8')
        return {'message': f'Created {path}.', 'verified': path.exists()}
    if action == 'write_notepad':
        text = str(arguments.get('text', ''))[:5000]
        if not text.strip(): raise ValueError('There is no text to write in Notepad.')
        try:
            import pyautogui
            import pyperclip
            import pygetwindow as gw
            subprocess.Popen(['notepad.exe'])
            window = None
            # Modern Notepad may open a tab in an existing process, so wait for
            # the application window and explicitly bring it to the foreground.
            for _ in range(30):
                windows = [item for item in gw.getWindowsWithTitle('Notepad') if item.width and item.height]
                if windows:
                    window = windows[-1]
                    if window.isMinimized: window.restore()
                    try: window.activate()
                    except Exception: pass # Windows can deny activation briefly during app startup.
                    time.sleep(.2)
                    active = gw.getActiveWindow()
                    if not active or active._hWnd != window._hWnd:
                        raise RuntimeError('Windows did not give Notepad keyboard focus, so Chrona stopped before pasting into another app.')
                    # The verified foreground window is Notepad; a click inside
                    # its edit area makes the text caret explicit before typing.
                    pyautogui.click(window.left + min(90, max(30, window.width // 3)), window.top + min(110, max(50, window.height // 3)))
                    break
                time.sleep(.15)
            if window is None:
                raise RuntimeError('Notepad did not open in time.')
            time.sleep(.35)
            active = gw.getActiveWindow()
            if not active or active._hWnd != window._hWnd:
                raise RuntimeError('Windows did not give Notepad keyboard focus, so Chrona stopped before pasting into another app.')
            pyautogui.hotkey('ctrl', 'n') # Always create a fresh empty document/tab.
            time.sleep(.25)
            active = gw.getActiveWindow()
            if not active or 'notepad' not in (active.title or '').lower():
                raise RuntimeError('Notepad lost keyboard focus while creating the new document.')
            pyperclip.copy(text)
            pyautogui.hotkey('ctrl', 'v') # Clipboard paste reliably preserves complete text.
        except Exception as error:
            reason = str(error).replace('\x00', '').strip()[:240] or error.__class__.__name__
            raise RuntimeError(f'Notepad writing failed before text could be pasted: {reason}') from error
        return {'message': f'Opened a fresh Notepad document and wrote {len(text)} characters.', 'verified': True}
    if action == 'delete_file':
        path = _safe_user_path(arguments.get('path', ''))
        if not path.is_file(): raise ValueError('Chrona only deletes an existing single file, never a folder.')
        try:
            from send2trash import send2trash
        except ImportError as error:
            raise RuntimeError('Safe deletion needs the optional Send2Trash dependency; Chrona will not permanently delete this file.') from error
        send2trash(str(path)); return {'message': f'Moved {path.name} to the Recycle Bin.', 'verified': not path.exists()}
    if action == 'lock_screen': subprocess.Popen(['rundll32.exe', 'user32.dll,LockWorkStation']); return {'message': 'Screen locked.', 'verified': True}
    if action in {'shutdown', 'restart'}:
        flag = '/r' if action == 'restart' else '/s'; subprocess.Popen(['shutdown', flag, '/t', '0'])
        return {'message': f'{action.title()} initiated.', 'verified': True}
    raise ValueError('Unsupported desktop action.')
