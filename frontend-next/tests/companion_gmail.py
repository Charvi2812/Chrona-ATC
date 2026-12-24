"""Run with Next dev on 3000. Every API and Google navigation is intercepted."""
import json
from playwright.sync_api import sync_playwright

def check(browser):
    chat='a'*24
    context=browser.new_context()
    session=json.dumps({'token':'fixture','user':{'name':'Example','onboardingCompleted':True}})
    context.add_init_script("if(location.hostname==='localhost'){localStorage.setItem('chronaSession',"+json.dumps(session)+");localStorage.setItem('chronaAssistantDevice','fixture')}")
    page=context.new_page()
    seen=[]
    def route(r):
        url=r.request.url
        if url.startswith('https://accounts.google.com/'):
            seen.append('google')
            return r.fulfill(content_type='text/html',body='<h1>Mock Gmail consent</h1>')
        if not url.startswith('http://localhost:3000/'):
            return r.abort()
        if '/api/' not in url:
            return r.continue_()
        assert r.request.headers.get('authorization')=='Bearer fixture'
        if url.endswith('/api/conversations/'+chat):
            seen.append('owned')
            return r.fulfill(json=dict(id=chat,messages=[],revision=1))
        if url.endswith('/api/email/gmail/connect'):
            seen.append('connect')
            return r.fulfill(json=dict(url='https://accounts.google.com/o/oauth2/v2/auth?state=fixture'))
        if url.endswith('/api/assistant/presence'):
            return r.fulfill(status=403,json={})
        return r.fulfill(json={})
    context.route('**/*',route)
    page.goto('http://localhost:3000/#assistant/'+chat+'/gmail',wait_until='domcontentloaded',timeout=60000)
    page.get_by_text('Mock Gmail consent').wait_for(timeout=20000)
    # Next dev StrictMode may replay the read-only effect before navigation.
    assert seen[:-2] and set(seen[:-2])=={'owned'} and seen[-2:]==['connect','google'],seen
    context.close()
    print('PASS Gmail signed-in browser handoff with provider intercepted')

if __name__=='__main__':
    with sync_playwright() as p:
        browser=p.chromium.launch()
        try:
            check(browser)
        finally:
            browser.close()
