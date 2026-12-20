"""Run after npm run build. Uses only loopback and mocked Spotify responses."""
import json
from pathlib import Path
from subprocess import Popen
from time import sleep
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

ORIGIN = 'http://127.0.0.1:3189'
TRACK = {'name': 'Tum Hi Ho', 'artist': 'Arijit Singh', 'url': 'https://open.spotify.com/track/' + 'A' * 22}
STATE = 'oauth-test-state-0123456789'


def check(browser):
    page = browser.new_page(viewport={'width': 390, 'height': 800})
    page.set_default_timeout(15000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.add_init_script("""
      localStorage.setItem('chronaSession', JSON.stringify({token:'test',user:{name:'Example',onboardingCompleted:true}}));
      const original = window.open;
      window.open = function(url, ...args) {
        if (url.startsWith('https://open.spotify.com/')) { window.redirectAttempt = url; return null; }
        return original.call(this, url, ...args);
      };
    """)
    account = dict(connected=False, enabled=False, configured=True)
    replies = []
    actions = []

    def route_request(route):
        request = route.request
        if request.url.startswith('https://accounts.spotify.com/authorize'):
            return route.fulfill(content_type='text/html', body=f'<script>location.replace("{ORIGIN}/spotify/callback?code=test&state={STATE}")</script>')
        if not request.url.startswith(ORIGIN + '/'):
            return route.abort()
        if '/api/' not in request.url:
            return route.continue_()
        path = request.url.split('/api/')[-1]
        data = json.loads(request.post_data or '{}')
        if path == 'conversations':
            assert request.method == 'GET', 'Music commands must not create conversations'
            return route.fulfill(json={'conversations': []})
        if path == 'email/gmail/status':
            return route.fulfill(json={'connected': False})
        if path == 'amazon/status':
            return route.fulfill(json={'configured': False, 'connected': False, 'enabled': False})
        assert request.headers['authorization'] == 'Bearer test'
        if path == 'spotify/connect':
            return route.fulfill(json={'url': f'https://accounts.spotify.com/authorize?state={STATE}&redirect_uri={ORIGIN}/spotify/callback'})
        if path == 'spotify/complete':
            assert data == {'state': STATE, 'code': 'test'}
            account.update(connected=True)
        elif path == 'spotify/enable':
            account.update(enabled=data['enabled'])
        elif path == 'spotify/player':
            actions.append(data)
            return route.fulfill(json=replies.pop(0))
        elif path == 'spotify/disconnect':
            account.update(connected=False, enabled=False)
        else:
            assert path == 'spotify/status', path
        return route.fulfill(json=account)

    page.context.route('**/*', route_request)
    page.goto(ORIGIN, wait_until='domcontentloaded')
    page.locator('.spotify-launch').wait_for()
    page.evaluate("document.querySelector('.skip')?.click()")
    page.locator('.composer textarea').fill('Keep this draft')
    page.locator('.spotify-launch').click()
    addon = page.get_by_role('dialog')
    addon.get_by_text('Connect Spotify', exact=True).click()
    addon.get_by_label('Enable Spotify').click()
    expect(addon.get_by_label('Enable Spotify')).to_be_checked()
    query = addon.get_by_label('Song and artist')
    query.fill('Play Tum Hi Ho by Arijit Singh.')
    go = addon.get_by_role('button', name='Go', exact=True)
    replies.append(dict(kind='no_device', message='Please open Spotify on your device to enable playback.'))
    go.click()
    player = dict(kind='player', track=TRACK, url=TRACK['url'], playing=True, controls=['pause', 'previous', 'volume'], volume=45)
    replies.append(player)
    addon.get_by_text('Retry', exact=True).click()
    expect(addon.get_by_text('Playing', exact=True)).to_be_visible()
    expect(addon.get_by_text('Next', exact=True)).to_have_count(0)
    expect(addon.get_by_role('slider')).to_be_visible()
    replies.append(dict(player, playing=False, controls=['play']))
    addon.get_by_text('Pause', exact=True).click()
    expect(addon.get_by_text('Paused', exact=True)).to_be_visible()
    for kind in ('free', 'restricted'):
        page.evaluate('window.redirectAttempt = null')
        replies.append(dict(kind=kind, track=TRACK, url=TRACK['url'], message=kind))
        go.click()
        expect(addon.get_by_text(kind, exact=True)).to_be_visible()
        expect(addon.get_by_role('link', name='Open in Spotify')).to_have_attribute('href', TRACK['url'])
        expect(addon.locator('.spotify-actions')).to_have_count(0)
        assert page.evaluate('window.redirectAttempt') == TRACK['url']
        assert addon.evaluate('d => d.scrollWidth <= d.clientWidth')
    addon.get_by_label('Close add-ons').click()
    composer = page.locator('.composer textarea')
    expect(composer).to_have_value('Keep this draft')
    query_text = 'play tum hi ho by arijit singh'
    page.evaluate('window.redirectAttempt = null')
    replies.append(player)
    composer.fill(query_text)
    composer.press('Enter')
    inline = page.locator('.spotify-inline')
    expect(inline.get_by_text('Playing', exact=True)).to_be_visible()
    expect(inline.get_by_text('Open in Spotify')).to_have_count(0)
    expect(inline.get_by_text('Retry')).to_have_count(0)
    assert page.evaluate('window.redirectAttempt') is None
    replies.append(dict(kind='no_device', message='Please open Spotify on your device to enable playback.',
                        track=TRACK, url=TRACK['url']))
    composer.fill(query_text)
    composer.press('Enter')
    expect(inline.get_by_text('Open in Spotify')).to_have_attribute('href', TRACK['url'])
    assert page.evaluate('window.redirectAttempt') == TRACK['url']
    expect(composer).to_have_value('')
    expect(addon).to_have_count(0)
    assert actions[-1] == dict(action='start', query=query_text)
    replies.append(dict(kind='choose_device', devices=[dict(id='1', name='Laptop'), dict(id='2', name='Phone')]))
    inline.get_by_text('Retry').click()
    replies.append(player)
    inline.get_by_text('Laptop').click()
    expect(inline.get_by_text('Playing', exact=True)).to_be_visible()
    assert actions[-1] == dict(action='start', query=query_text, deviceId='1')
    assert inline.evaluate('d => d.scrollWidth <= d.clientWidth')
    expect(composer).to_be_in_viewport()
    replies.append(dict(player, playing=False, controls=['play']))
    inline.get_by_text('Pause', exact=True).click()
    expect(inline.get_by_text('Paused', exact=True)).to_be_visible()
    page.set_viewport_size({'width': 1280, 'height': 800})
    replies.append(dict(kind='free', track=TRACK, url=TRACK['url'], message='free'))
    composer.fill('Play Tum Hi Ho by Arijit Singh.')
    page.locator('.composer .send').click()
    expect(inline.get_by_text('Open in Spotify')).to_be_visible()
    expect(inline.locator('.spotify-actions')).to_have_count(0)
    page.locator('.spotify-launch').click()
    addon.get_by_text('Disconnect', exact=True).click()
    expect(addon.get_by_text('Connect Spotify', exact=True)).to_be_visible()
    addon.get_by_label('Close add-ons').click()
    replies.append(dict(kind='disconnected', message='Connect Spotify in Add-ons.'))
    composer.fill(query_text)
    composer.press('Enter')
    inline.get_by_text('Open Add-ons').click()
    expect(addon.get_by_text('Connect Spotify', exact=True)).to_be_visible()
    assert [a['action'] for a in actions] == ['start', 'start', 'pause', 'start', 'start',
                                               'start', 'start', 'start', 'start', 'pause', 'start', 'start']
    assert not errors, errors
    print('Spotify browser checks passed')


if __name__ == '__main__':
    server = Popen(['node', 'node_modules/next/dist/bin/next', 'start', '-H', '127.0.0.1', '-p', '3189'],
                   cwd=Path(__file__).resolve().parents[1])
    try:
        for _ in range(40):
            if server.poll() is not None:
                raise RuntimeError('Test server failed to start')
            try:
                with urlopen(ORIGIN, timeout=1):
                    break
            except OSError:
                sleep(0.25)
        with sync_playwright() as automation:
            chromium = automation.chromium.launch()
            check(chromium)
            chromium.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
