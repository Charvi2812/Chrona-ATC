"""Local synthetic page in disposable browser profiles. No personal tabs or provider access."""
from pathlib import Path
import sys
import shutil
import json
import tempfile
import uuid
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import win32gui
from core import Turn
import screen_capture as cap
from page_bridge import Browser

sys.path.append(str(Path(sys.base_prefix)/'Lib'/'site-packages'))
from playwright.sync_api import sync_playwright


def test(p,channel):
    ext=Path(__file__).resolve().parent.parent/'page-extension'
    args=[f'--disable-extensions-except={ext}',f'--load-extension={ext}'] if channel=='chromium' else []
    name='Synthetic'+uuid.uuid4().hex
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        if channel=='chromium':
            # Simulate the activeTab grant only for the synthetic test origin.
            extension=Path(tmp)/'fixture-extension'
            shutil.copytree(ext,extension)
            manifest=extension/'manifest.json'
            settings=json.loads(manifest.read_text())
            settings['host_permissions']=['http://fixture.test/*']
            manifest.write_text(json.dumps(settings))
            args=[f'--disable-extensions-except={extension}',f'--load-extension={extension}']
        ctx=p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),headless=False,channel=channel,args=args,
                                                 viewport={'width':840,'height':600})
        try:
            tab=ctx.pages[0]
            html='<title>'+name+'</title><body style="background:#f0f7e2">'+(
                '<h1>Sample Algebra question</h1><p>2 + 2 = ?</p>'*55)+'</body>'
            ctx.route('**/*',lambda r:r.fulfill(status=200,content_type='text/html',body=html))
            tab.goto('http://fixture.test/')
            tab.bring_to_front()
            tab.evaluate('scrollTo(0,240)')
            QTest.qWait(600)
            def focus(hwnd,_):
                if win32gui.GetWindowText(hwnd).startswith(name):
                    try:
                        win32gui.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
            win32gui.EnumWindows(focus,None)
            QTest.qWait(350)
            expected=cap.target()
            assert expected and expected[3].startswith(name), 'Disposable browser is not focused'
            packet=cap.capture(expected,Turn(),False,None)
            assert packet['scope']=='visible'
            print(channel,'PASS visible browser window',flush=True)
            if channel!='chromium':
                import io
                from PIL import Image, ImageDraw
                page=Image.new('RGB',(720,980),'white')
                ImageDraw.Draw(page).text((60,90),'Sample PDF exercise   20 - 4 = ?',fill='black',font_size=30)
                pdf=io.BytesIO()
                page.save(pdf,'PDF')
                ctx.unroute('**/*')
                ctx.route('**/*',lambda r:r.fulfill(status=200,content_type='application/pdf',body=pdf.getvalue()))
                tab.goto('http://fixture.test/'+name+'.pdf')
                QTest.qWait(1900)
                expected=cap.target()
                assert expected and name in expected[3]
                assert cap.capture(expected,Turn(),False,None)['scope']=='visible'
                print(channel,'PASS generated PDF viewer window')
                return
            bridge=Browser()
            try:
                worker=ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event('serviceworker')
                status=worker.evaluate('''async key=>{const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});
                    return await new Promise(resolve=>connect(key,tab.id,resolve));}''',bridge.key)
                assert bridge.connected.locked(),status
                out=cap.capture(expected,Turn(),True,bridge)
                assert out['scope']=='page' and len(out['images'])>=2,'Unexpected visible fallback'
                assert tab.evaluate('scrollY')==240
                print('PASS actual MV3 worker, authenticated bridge, ordered tiles',len(out['images']),'scroll retained')
            finally:
                bridge.close()
        finally:
            ctx.close()


if __name__=='__main__':
    app=QApplication([])
    with sync_playwright() as p:
        for channel in ('chrome','msedge','chromium'):
            try:
                test(p,channel)
            except Exception as error:
                print(channel,'FAIL',type(error).__name__,str(error)[:140])
