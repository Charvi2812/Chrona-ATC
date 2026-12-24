"""After next build. Local test database, real Next proxy and browser, no real account."""
import json
import os
from pathlib import Path
from subprocess import Popen
import sys
import threading
import time
import uuid
from urllib.request import urlopen
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from playwright.sync_api import sync_playwright, expect
import uvicorn
from websockets.sync.client import connect

os.environ['CHRONO_LOCAL_DEMO_DB']='1'
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent/'backend-python'))
import main

URL='http://127.0.0.1:3188'
API='http://127.0.0.1:8189'


def check(browser):
    assert 'mongomock' in type(main.mongo).__module__
    async def safe(*args):
        return True
    async def master(messages, *args, emit=None, **kwargs):
        if emit:
            await emit('Supervised ')
            await emit('example')
        return json.dumps(dict(intent='general',reply='Supervised example')), 'fixture'
    main.prompt_is_safe = safe
    main.master_groq = master
    u={'email':'test@example.org','name':'Test'}
    main.users.insert_one(u)
    ctx=browser.new_context()
    session={'token':main.create_token(u),'user':dict(name='Test',onboardingCompleted=True)}
    ctx.add_init_script("localStorage.setItem('chronaSession',"+json.dumps(json.dumps(session))+")")
    page=ctx.new_page()
    def visit(tab):
        tab.goto(URL,wait_until='domcontentloaded')
        tab.locator('.composer').wait_for()
        tab.evaluate("document.querySelector('.skip')?.click()")
    visit(page)
    page.get_by_text('Settings',exact=True).click()
    expect(page.locator('.desktop-settings')).to_contain_text('No paired')
    private=Ed25519PrivateKey.generate()
    with connect(API.replace('http','ws')+'/api/assistant/device',proxy=None) as ws:
        c=json.loads(ws.recv())['challenge']
        ws.send(json.dumps(dict(public=private.public_key().public_bytes_raw().hex(),
            proof=private.sign(c.encode()).hex(),pair=True,name='Test PC')))
        code=json.loads(ws.recv())['code']
        page.evaluate("code=>location.hash='pair/'+code",code)
        expect(page.get_by_label('Pairing code')).to_have_value(code)
        page.get_by_text('Connect this device',exact=True).click()
        assert json.loads(ws.recv(timeout=15))['type']=='confirm'
        ws.send(json.dumps(dict(approve=code)))
        assert json.loads(ws.recv(timeout=10))['type']=='paired'
        states=[]
        replies=[]
        def collect():
            try:
                for msg in ws:
                    data=json.loads(msg)
                    if data['type'] in ('part','end','error'):
                        replies.append(data)
                    if data['type']=='state':
                        states.append((time.monotonic(),data['armed']))
                        ws.send(json.dumps(dict(type='status',state='Ready',mic='Closed',shortcut='Ctrl+F3')))
            except Exception:
                return
        threading.Thread(target=collect,daemon=True).start()

        def wait(value,timeout=16):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                if states and states[-1][1]==value:
                    return
                page.wait_for_timeout(250)
            raise AssertionError((value,states[-6:]))
        expect(page.locator('.desktop-settings')).to_contain_text('Test PC',timeout=15000)
        wait(True)
        page.get_by_text('New chat',exact=True).first.click()
        page.locator('.composer').wait_for()
        page.wait_for_timeout(1600)
        ws.send(json.dumps(dict(type='question',turn='1'*32,text='Explain supervised learning',source='desktop')))
        expect(page.locator('.chat-area')).to_contain_text('Supervised example',timeout=15000)
        assert [r['type'] for r in replies]==['part','part','end'],[r['type'] for r in replies]
        assert page.get_by_text('Supervised example',exact=True).count()==1
        print('PASS signed desktop stream to browser history')
        extra=ctx.new_page()
        visit(extra)
        start=len(states)
        page.reload(wait_until='domcontentloaded')
        page.locator('.composer').wait_for()
        extra.close()
        page.wait_for_timeout(8500)
        assert states[start:] and all(s for _,s in states[start:])
        page.evaluate("document.querySelector('.skip')?.click()")
        page.get_by_text('Settings',exact=True).click()
        page.get_by_label('Enable on this PC').click()
        wait(False)
        expect(page.get_by_label('Enable on this PC')).not_to_be_checked()
        page.get_by_label('Enable on this PC').click()
        wait(True)
        expect(page.get_by_label('Enable on this PC')).to_be_checked()
        page.goto('about:blank')
        wait(False)
        visit(page)
        wait(True)
        page.get_by_role('button',name='Log out').click()
        wait(False,5)
        print('PASS pairing, two tabs, reload, disable, re-enable, last tab, reconnect and logout')
    ctx.close()


def google_browser(browser):
    from urllib.parse import urlsplit,parse_qs,urlencode
    from unittest.mock import patch,AsyncMock
    import google_auth
    ctx=browser.new_context()
    page=ctx.new_page()
    with patch.dict(os.environ,GMAIL_OAUTH_CLIENT_ID='fake',GMAIL_OAUTH_CLIENT_SECRET='fake',
                    GMAIL_OAUTH_REDIRECT_URI=API+google_auth.CALLBACK), \
         patch.object(google_auth,'localsites',{URL}):
        identity=dict(sub='test-subject',email='oauth@example.org',name='Demo',grant=google_auth.encrypt('test-subject','dummy'))
        with patch.object(google_auth,'exchange',AsyncMock(return_value=identity)):
            def intercept(route):
                params=parse_qs(urlsplit(route.request.url).query)
                route.fulfill(status=302,headers={'Location':API+google_auth.CALLBACK+'?'+urlencode(
                    {'code':'synthetic','state':params['state'][0]})})
            page.route('https://accounts.google.com/**',intercept)
            page.goto(URL)
            page.evaluate("document.querySelector('.skip')?.click()")
            expect(page.locator('.login-card .google-login')).to_be_visible()
            page.get_by_text('Create an account',exact=True).click()
            page.locator('.signup-card .google-login').click()
            page.wait_for_function("()=>JSON.parse(localStorage.getItem('chronaSession'))?.gmailConnected===true")
            assert page.evaluate("()=>JSON.parse(localStorage.getItem('chronaSession')).user.email")=='oauth@example.org'
            print('PASS browser signup via Google and Gmail auto-link (mock Google)')
            page.evaluate('''async () => {
                const headers={Authorization:'Bearer '+JSON.parse(localStorage.getItem('chronaSession')).token};
                await fetch('/api/email/gmail',{method:'DELETE',headers});
                const r=await fetch('/api/email/gmail/connect',{headers});
                if (!r.ok) throw new Error('Link initiation failed '+r.status+' '+(await r.json()).detail);
                location.assign((await r.json()).url);
            }''')
            page.get_by_text('Gmail connected. You can close this tab.').wait_for(timeout=15000)
            print('PASS same-session Gmail reconnect (mock Google)')
    ctx.close()


if __name__=='__main__':
    server=uvicorn.Server(uvicorn.Config(main.app,host='127.0.0.1',port=8189,log_level='warning'))
    threading.Thread(target=server.run,daemon=True).start()
    nextjs=Popen(['node','node_modules/next/dist/bin/next','start','-H','127.0.0.1','-p','3188'],
                 cwd=ROOT,env=dict(os.environ,FASTAPI_URL=API))
    try:
        for i in range(100):
            if nextjs.poll() is not None:
                raise RuntimeError('Next startup failed')
            try:
                with urlopen(URL,timeout=2):
                    break
            except OSError:
                time.sleep(.25)
        with sync_playwright() as p:
            browser=p.chromium.launch()
            google_browser(browser)
            check(browser)
            browser.close()
    finally:
        server.should_exit=True
        nextjs.terminate()
        nextjs.wait(timeout=15)
