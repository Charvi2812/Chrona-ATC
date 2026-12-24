"""Exercise the real Next components and FastAPI router using an isolated mock MongoDB."""
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend-python'))
from test_amazon import ShoppingTests

ORIGIN = 'https://localhost:3000'
NEXT = os.getenv('TEST_NEXT_ORIGIN', 'http://127.0.0.1:3000')


def check(t, browser, origin=ORIGIN):
    context = browser.new_context(viewport={'width': 1200, 'height': 850})
    page = context.new_page()
    page.set_default_timeout(16000)
    session = dict(token=t.headers['Authorization'].split()[1], user={'name': 'Test', 'onboardingCompleted': True})
    context.add_init_script(f"if (location.origin === '{origin}') localStorage.setItem('chronaSession', " +
                            json.dumps(json.dumps(session)) + ");")
    failures = []
    page.on('pageerror', lambda error: failures.append(str(error)))

    def route_request(route):
        r = route.request
        if r.url == 'https://assets.loginwithamazon.com/sdk/na/login1.js':
            assert origin.startswith('http://')
            return route.fulfill(content_type='application/javascript', body="""
                window.amazon = { Login: {
                    setClientId(id) { if (id !== 'testclient') throw Error('Unexpected client'); },
                    authorize(options, done) {
                        if (!options.popup || options.response_type !== 'code' || !options.pkce ||
                            !options.code_challenge || options.scope !== 'profile:user_id') throw Error('Bad options');
                        window.finishAmazon = state => done({code:'fixture', state:state || options.state});
                    }
                }};
                window.onAmazonLoginReady();
            """)
        if r.url.startswith('https://www.amazon.com/ap/oa?'):
            state = parse_qs(urlsplit(r.url).query)['state'][0]
            return route.fulfill(content_type='text/html', body=f'<script>location.replace("{ORIGIN}/amazon/callback?code=fixture&state={state}")</script>')
        if not r.url.startswith(origin + '/'):
            return route.abort()
        path = r.url[len(origin):]
        if path.startswith('/api/'):
            headers = {k: v for k, v in r.headers.items() if k in ('authorization', 'content-type', 'origin')}
            response = t.client.request(r.method, path, content=r.post_data_buffer, headers=headers)
            if response.status_code >= 400:
                failures.append((path, response.status_code))
            return route.fulfill(status=response.status_code, json=response.json())
        return route.fulfill(response=route.fetch(url=NEXT + path))

    context.route('**/*', route_request)
    def enter():
        page.goto(origin, wait_until='domcontentloaded')
        page.locator('.spotify-launch').wait_for()
        page.evaluate("document.querySelector('.skip')?.click()")

    def send(text):
        page.locator('.composer textarea').fill(text)
        page.locator('.composer .send').click()
        expect(page.locator('.composer textarea')).to_have_value('')
        expect(page.locator('.composer .send')).to_be_enabled()

    def last():
        return page.locator('.amazon-chat').last

    enter()
    if origin.startswith('http://'):
        page.locator('.spotify-launch').click()
        dialog = page.get_by_role('dialog')
        expect(dialog.get_by_text('Limited Access', exact=False)).to_be_visible()
        expect(dialog.get_by_text(origin, exact=True)).to_be_visible()
        connect = dialog.get_by_text('Connect Amazon', exact=True)
        connect.click()
        cancel = dialog.get_by_text('Cancel sign-in')
        cancel.click()
        page.evaluate('window.finishAmazon()')
        expect(connect).to_be_enabled()
        connect.click()
        expect(cancel).to_be_visible()
        page.evaluate("window.finishAmazon('wrong-state')")
        expect(dialog.get_by_role('alert')).to_contain_text('did not finish')
        assert not t.requests
        connect.click()
        expect(cancel).to_be_visible()
        page.evaluate('window.finishAmazon()')
        enabled = dialog.get_by_label('Enable Amazon Shopping')
        expect(enabled).to_be_visible()
        expect(enabled).not_to_be_checked()
        enabled.click()
        expect(enabled).to_be_checked()
        dialog.get_by_label('Return to chat').click()
        send('Amazon pe ₹600 ke andar red hoodie dikhao.')
        expect(last().get_by_text('Search on Amazon')).to_be_visible()
        send('Black colour mein dikhao.')
        link = last().get_by_text('Search on Amazon').get_attribute('href')
        assert 'black+hoodie' in link and '600.00' in link
        send('Compare A: ₹900, 8 hours battery | B: ₹850, 6 hours battery')
        expect(last().locator('table')).to_contain_text('8 hours battery')
        assert all(url.startswith('https://api.amazon.com/') for url, _ in t.requests)
        page.locator('.spotify-launch').click()
        dialog.get_by_text('Disconnect Amazon', exact=True).click()
        expect(dialog.get_by_text('Not Connected')).to_be_visible()
        dialog.get_by_label('Return to chat').click()
        send('Amazon pe earbuds dikhao.')
        page.evaluate("""Object.defineProperty(navigator, 'userActivation', {value:{isActive:false}})""")
        last().get_by_text('Connect Amazon', exact=True).click()
        last().get_by_text('Open sign-in window').click()
        page.evaluate('window.finishAmazon()')
        last().get_by_text('Enable Amazon Shopping', exact=True).click()
        expect(last().get_by_text('Search on Amazon')).to_be_visible()
        page.locator('.spotify-launch').click()
        dialog.get_by_text('Disconnect Amazon', exact=True).click()
        expect(dialog.get_by_text('Not Connected')).to_be_visible()
        assert not failures, failures
        print('Local Amazon popup and limited chat checks passed')
        context.close()
        return
    send('Amazon pe ₹600 ke andar red hoodie dikhao.')
    last().get_by_text('Connect Amazon', exact=True).click()
    last().get_by_text('Enable Amazon Shopping', exact=True).click()
    expect(last().get_by_text('Search on Amazon')).to_be_visible()
    send('Black colour mein dikhao.')
    link = last().get_by_text('Search on Amazon').get_attribute('href')
    assert 'black+hoodie' in link and '600.00' in link
    page.locator('.spotify-launch').click()
    dialog = page.get_by_role('dialog')
    dialog.get_by_label('Enable Amazon Shopping').click()
    expect(dialog.get_by_label('Enable Amazon Shopping')).not_to_be_checked()
    dialog.get_by_label('Return to chat').click()
    before = len(t.requests)
    send('Budget 1000 kar do.')
    expect(last().get_by_text('Enable Amazon Shopping')).to_be_visible()
    assert len(t.requests) == before
    t.full()
    last().get_by_text('Enable Amazon Shopping').click()
    expect(last().locator('article')).to_have_count(5)
    last().get_by_text('Add to Compare').nth(0).click()
    last().get_by_text('Add to Compare').nth(1).click()
    last().get_by_text('Compare selected').click()
    expect(last().locator('table')).to_contain_text('Fixture hoodie 3')
    send('Compare the first and third product.')
    expect(last().locator('table')).to_contain_text('Fixture hoodie 1')
    expect(last().locator('table')).to_contain_text('Fixture hoodie 3')
    page.set_viewport_size({'width': 390, 'height': 820})
    assert last().evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    send('Explain Python functions')
    expect(page.locator('.message.assistant').last).to_contain_text('General answer')
    page.set_viewport_size({'width': 1200, 'height': 850})
    enter()
    page.locator('.history button').first.click()
    expect(page.locator('.amazon-chat').first).to_be_attached()
    page.set_viewport_size({'width': 390, 'height': 820})
    send('Sirf size L dikhao.')
    expect(last().locator('article')).to_have_count(5)
    assert last().evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    page.locator('.spotify-launch').click()
    dialog.get_by_text('Disconnect Amazon', exact=True).click()
    expect(dialog.get_by_text('Not Connected')).to_be_visible()
    assert not failures, failures
    print('Amazon browser + FastAPI shopping checks passed')
    context.close()


if __name__ == '__main__':
    t = ShoppingTests()
    try:
        t.setUp()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            check(t, browser, 'http://localhost:3000')
            t.requests.clear()
            check(t, browser)
            browser.close()
    finally:
        t.doCleanups()
