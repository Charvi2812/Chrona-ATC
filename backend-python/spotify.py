"""User-operated Spotify Connect add-on. No agent, conversation or voice inputs."""
import asyncio
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
from typing import Literal
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

ACCOUNTS = 'https://accounts.spotify.com'
API = 'https://api.spotify.com/v1'
READ = 'user-read-playback-state'
WRITE = 'user-modify-playback-state'
FREE = 'Direct playback in Chrona requires Spotify Premium. You can still listen to this song directly on Spotify.'
RESTRICTED = 'Direct playback is currently unavailable for your account. You can continue listening on Spotify.'
MESSAGES = {
    'disconnected': 'Connect your Spotify account in Add-ons to get started.',
    'disabled': 'Enable Spotify in Add-ons to play music.',
    'expired': 'Your Spotify connection expired. Please reconnect Spotify.',
    'permissions': 'Reconnect Spotify and allow playback access to use these controls.',
    'no_device': 'Please open Spotify on your device to enable playback.',
    'not_ready': 'Spotify hasn’t connected yet. Check that the desktop app is signed in to the same Spotify account.',
    'device': 'This device cannot be controlled. Choose another device in Spotify and retry.',
    'limited': 'Spotify is busy. Please wait a moment before trying again.',
    'temporary': 'Spotify didn’t respond. Please try again shortly.',
    'free': FREE,
    'restricted': RESTRICTED,
    'unmatched': 'I couldn’t find an exact match. Try searching on Spotify.',
    'unsupported': 'That control is unavailable for this track or device.',
    'setup': 'Spotify isn’t set up on this server yet.',
}


class SpotifyError(Exception):
    def __init__(self, kind, delay=0):
        self.kind = kind
        self.delay = delay


def config():
    client = os.getenv('SPOTIFY_CLIENT_ID')
    secret = os.getenv('SPOTIFY_CLIENT_SECRET')
    redirect = os.getenv('SPOTIFY_REDIRECT_URI', '')
    url = urlsplit(redirect)
    if not client or not secret or not url.hostname or not (
        url.scheme == 'https' or (url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1'))
    ):
        return None
    try:
        cipher = Fernet(os.getenv('SPOTIFY_TOKEN_KEY', ''))
    except (TypeError, ValueError):
        return None
    return client, secret, redirect, cipher


def scopes():
    # Personal apps cannot access product. Request the private scope only if supported.
    return f'{READ} {WRITE}' + (' user-read-private' if os.getenv('SPOTIFY_PRIVATE_PROFILE') == '1' else '')


def failure(response):
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get('error', {}) if isinstance(body, dict) else {}
    reason = error.get('reason', '') if isinstance(error, dict) else error
    message = error.get('message', '') if isinstance(error, dict) else ''
    detail = f'{reason} {message}'.lower().replace('_', ' ')
    status = response.status_code
    if status == 429:
        delay = response.headers.get('Retry-After', '')
        return SpotifyError('limited', int(delay) if delay.isdecimal() else 30)
    if status == 401 or reason == 'invalid_grant':
        return SpotifyError('expired')
    if status >= 500:
        return SpotifyError('temporary')
    if 'scope' in detail or 'permission' in detail:
        return SpotifyError('permissions')
    if re.search(r'\bpremium(?: subscription| account)? (?:is )?required\b|\brequires (?:spotify )?premium\b', detail):
        return SpotifyError('free')
    if status == 404 or 'no active device' in detail or 'device not found' in detail:
        return SpotifyError('no_device')
    if 'device' in detail:
        return SpotifyError('device')
    if 'restriction violated' in detail or 'not supported' in detail:
        return SpotifyError('unsupported')
    return SpotifyError('restricted' if status == 403 else 'temporary')


async def exchange(http, settings, **form):
    client, secret, _, _ = settings
    response = await http.post(ACCOUNTS + '/api/token', auth=(client, secret), data=form)
    if response.is_error:
        raise failure(response)
    data = response.json()
    if not data.get('access_token'):
        raise SpotifyError('expired')
    return data


def seal(settings, user_id, data, previous=None):
    previous = previous or {}
    tokens = {
        'owner': str(user_id),
        'access': data['access_token'],
        'refresh': data.get('refresh_token') or previous.get('refresh'),
        'expires': time.time() + int(data['expires_in']),
        'scope': data.get('scope', previous.get('scope', scopes())),
    }
    return settings[3].encrypt(json.dumps(tokens).encode()).decode()


class Session:
    def __init__(self, http, settings, users, user):
        self.http, self.settings, self.users = http, settings, users
        self.id = user['_id']
        self.link = user.get('spotify') or {}
        if not self.link.get('tokens'):
            raise SpotifyError('disconnected')
        if not self.link.get('enabled'):
            raise SpotifyError('disabled')
        if not settings:
            raise SpotifyError('setup')
        try:
            self.tokens = json.loads(settings[3].decrypt(self.link['tokens'].encode()))
        except InvalidToken:
            raise SpotifyError('expired') from None
        if self.tokens['owner'] != str(self.id):
            raise SpotifyError('expired')
        wait = self.link.get('retryAt', 0) - time.time()
        if wait > 0:
            raise SpotifyError('limited', int(wait) + 1)

    def update(self, **fields):
        result = self.users.update_one(
            {'_id': self.id, 'spotify.tokens': self.link['tokens'], 'spotify.enabled': True},
            {'$set': {'spotify.' + key: val for key, val in fields.items()}})
        if not result.matched_count:
            raise SpotifyError('disconnected')
        self.link.update(fields)

    async def refresh(self):
        if not self.tokens.get('refresh'):
            raise SpotifyError('expired')
        data = await exchange(self.http, self.settings, grant_type='refresh_token', refresh_token=self.tokens['refresh'])
        value = seal(self.settings, self.id, data, self.tokens)
        self.update(tokens=value)
        self.tokens = json.loads(self.settings[3].decrypt(value.encode()))

    def check_enabled(self):
        if not self.users.count_documents(
            {'_id': self.id, 'spotify.tokens': self.link['tokens'], 'spotify.enabled': True}, limit=1
        ):
            raise SpotifyError('disconnected')

    async def call(self, method, path, **kwargs):
        # Only reads can safely be repeated after a timeout or a gateway error.
        try:
            return await self._request(method, path, **kwargs)
        except (httpx.TransportError, SpotifyError, ValueError) as exc:
            if method != 'GET' or (isinstance(exc, SpotifyError) and exc.kind != 'temporary'):
                raise
            await asyncio.sleep(0.35)
            return await self._request(method, path, **kwargs)

    async def _request(self, method, path, **kwargs):
        refreshed = self.tokens['expires'] <= time.time() + 30
        if refreshed:
            await self.refresh()
        for attempt in range(2):
            if method != 'GET':
                self.check_enabled()
            response = await self.http.request(method, API + path, **kwargs,
                headers={'Authorization': 'Bearer ' + self.tokens['access']})
            if response.status_code == 401 and not attempt and not refreshed:
                await self.refresh()
                continue
            if response.is_error:
                error = failure(response)
                # Only an explicit player denial starts the cooldown. Fallback links
                # must not push the next eligibility check further into the future.
                if error.kind == 'free' and path.startswith('/me/player'):
                    self.update(premiumRequiredUntil=time.time() + 900)
                raise error
            # Connect writes are asynchronous. The next playback read is authoritative.
            return response.json() if method == 'GET' and response.content.strip() else {}

    async def product(self):
        profile = await self.call('GET', '/me')
        product = (profile.get('product') or '').lower()
        if product in ('free', 'open'):
            return 'free'
        if product == 'premium':
            if self.link.get('premiumRequiredUntil'):
                self.update(premiumRequiredUntil=0)
            return 'premium'
        if self.link.get('premiumRequiredUntil', 0) > time.time():
            return 'free'
        return 'unknown'


def normalize(value):
    text = unicodedata.normalize('NFKC', value).casefold()
    # Keep combining marks in names and titles written in scripts such as Devanagari.
    return ' '.join(''.join(c if c.isalnum() or unicodedata.category(c).startswith('M') else ' ' for c in text).split())


def query_parts(command):
    text = re.sub(r'^play\s+', '', command.strip().rstrip('!'), flags=re.I)
    text = re.sub(r'\s+on spotify[.!]?$','', text, flags=re.I).strip(' ."“”')
    parts = re.split(r'\s+by\s+', text, maxsplit=1, flags=re.I)
    return parts[0].strip(' "“”'), parts[1].strip(' "“”') if len(parts) > 1 else ''


def track_info(item):
    track_id = item.get('id') or ''
    if not re.fullmatch('[a-zA-Z0-9]{22}', track_id) or item.get('type', 'track') != 'track':
        return None
    images = (item.get('album') or {}).get('images') or []
    artwork = next((i['url'] for i in images if i.get('url', '').startswith('https://i.scdn.co/')), '')
    return {'id': track_id, 'name': item['name'], 'artist': ', '.join(a['name'] for a in item['artists']),
            'artwork': artwork, 'explicit': bool(item.get('explicit')),
            'url': 'https://open.spotify.com/track/' + track_id}


async def search(session, title, artist, *, title_only=False):
    query = ' '.join(filter(None, [title, artist]))
    data = await session.call('GET', '/search', params={'q': query, 'type': 'track', 'limit': 10})
    matches = []
    for item in data.get('tracks', {}).get('items', []):
        if not item or item.get('is_playable') is False or item.get('is_local'):
            continue
        track = track_info(item)
        if not track:
            continue
        names = [normalize(a['name']) for a in item['artists']]
        name = normalize(track['name'])
        exact = name == normalize(title) and (not artist or normalize(artist) in names)
        if not title_only and not artist and any(normalize(title) == name + ' ' + a for a in names):
            exact = True
        if exact:
            return item, True
        # Allow a movie/album qualifier, but never substitute a different requested artist.
        base = re.split(r'\s+(?:\(|\[|[-–—] )', track['name'])[0]
        if title_only and not re.match(r'^\s*(?:[-–—]\s*)?[(\[]?From\s+', track['name'][len(base):], re.I):
            continue
        if normalize(base) == normalize(title) and (not artist or normalize(artist) in names):
            matches.append(item)
    return (matches[0], False) if matches else (None, False)


async def playback_body(session, item):
    """Start at this exact track with a continuation for Spotify's native Next."""
    uri = 'spotify:track:' + item['id']
    album = item.get('album') or {}
    number = item.get('track_number') or 0
    if (0 < number < (album.get('total_tracks') or 0)
            and re.fullmatch(r'[A-Za-z0-9]{22}', album.get('id') or '')):
        return {'context_uri': 'spotify:album:' + album['id'], 'offset': {'uri': uri}}

    # Singles and album closers have no following track. Build one bounded
    # play request rather than racing separate queue writes against Connect.
    uris = [uri]
    artist = item['artists'][0] if item.get('artists') else {}
    if not artist.get('name'):
        return {'uris': uris}
    try:
        data = await session.call('GET', '/search', params={
            'q': 'artist:"' + artist['name'].replace('"', '') + '"', 'type': 'track', 'limit': 10
        })
    except (httpx.TransportError, SpotifyError, ValueError) as exc:
        if isinstance(exc, SpotifyError) and exc.kind not in ('temporary', 'restricted'):
            raise
        return {'uris': uris}
    seen = {normalize(item['name'])}
    for other in (data.get('tracks') or {}).get('items') or []:
        if not other or other.get('is_local') or other.get('is_playable') is False or other.get('restrictions'):
            continue
        if not any(a.get('id') == artist['id'] if artist.get('id') else
                   normalize(a.get('name', '')) == normalize(artist['name']) for a in other.get('artists') or []):
            continue
        other_id = other.get('id') or ''
        if other.get('type', 'track') != 'track' or not re.fullmatch(r'[A-Za-z0-9]{22}', other_id):
            continue
        name = normalize(other.get('name') or '')
        if not name or name in seen or 'spotify:track:' + other_id in uris:
            continue
        seen.add(name)
        uris.append('spotify:track:' + other_id)
        if len(uris) == 6:
            break
    return {'uris': uris}


class Command(BaseModel):
    action: Literal['start', 'state', 'play', 'pause', 'previous', 'next', 'volume']
    query: str = Field(default='', max_length=200)
    titleOnly: bool = False
    waitForWeb: bool = False
    deviceId: str | None = Field(default=None, min_length=1, max_length=256)
    volume: int | None = Field(default=None, ge=0, le=100)


def card(state):
    device = state.get('device') or {}
    item = track_info(state.get('item') or {})
    if not item:
        raise SpotifyError('unsupported')
    playing = bool(state.get('is_playing'))
    actions_state = state.get('actions') or {}
    disallowed = actions_state.get('disallows', actions_state) or {}
    actions = {'pause': 'pausing'} if playing else {'play': 'resuming'}
    actions.update(previous='skipping_prev', next='skipping_next')
    controls = [k for k, flag in actions.items() if not disallowed.get(flag)]
    if device.get('supports_volume') and device.get('volume_percent') is not None:
        controls.append('volume')
    return dict(kind='player', track=item, playing=playing, controls=controls,
                volume=device.get('volume_percent'), url=item['url'])


def local_workspace(request):
    # Never start a desktop program on a hosted backend or for a remote workspace.
    loopback = {'127.0.0.1', '::1', '::ffff:127.0.0.1'}
    if not request.client or request.client.host not in loopback:
        return False
    if urlsplit(os.getenv('SPOTIFY_REDIRECT_URI', '')).hostname not in loopback:
        return False
    origins = {f'http://{host}:{port}' for host in ('localhost', '127.0.0.1', '[::1]') for port in (3000, 3001)}
    if request.headers.get('origin') not in origins:
        return False
    forwarded = request.headers.get('x-forwarded-for', request.client.host)
    return all(ip.strip() in loopback for ip in forwarded.split(','))


def open_spotify_desktop():
    # Launch only the installed client. Spotify Connect handles the actual song
    # using the requesting user's OAuth grant, never a shell command or UI keys.
    if os.name != 'nt':
        return False
    for root, relative in [('APPDATA', 'Spotify/Spotify.exe'),
                           ('LOCALAPPDATA', 'Microsoft/WindowsApps/Spotify.exe')]:
        directory = os.getenv(root)
        if not directory or not Path(directory).is_absolute():
            continue
        exe = Path(directory) / relative
        try:
            if exe.is_file():
                os.startfile(str(exe))
                return True
        except OSError:
            continue
    # Microsoft Store installs can register the protocol without an execution alias.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, 'spotify') as key:
            winreg.QueryValueEx(key, 'URL Protocol')
        os.startfile('spotify:')
        return True
    except (ImportError, OSError):
        return False


def open_spotify_web(track_id):
    # Local Windows only. Never open a URL supplied in a chat message.
    if os.name == 'nt' and re.fullmatch('[A-Za-z0-9]{22}', track_id):
        try:
            os.startfile('https://open.spotify.com/track/' + track_id)
            return True
        except OSError:
            pass
    return False


async def playback_device(session, requested=None, *, allow_default=False, after_launch=False):
    devices = (await session.call('GET', '/me/player/devices')).get('devices', [])
    available = [d for d in devices if not d.get('is_restricted') and (d.get('id') or d.get('is_active'))]
    if requested:
        # Only accept a device still available to this OAuth user.
        selected = next((d for d in available if d.get('id') == requested), None)
        if not selected:
            raise SpotifyError('device')
        return selected, []
    active = next((d for d in available if d.get('is_active')), None)
    if active:
        return active, []
    if len(available) == 1:
        return available[0], []
    if after_launch:
        computers = [d for d in available if d.get('type') == 'Computer']
        if len(computers) == 1:
            return computers[0], []
    if available:
        return None, [{'id': d['id'], 'name': d.get('name') or d.get('type') or 'Spotify device'}
                      for d in available]
    if any(d.get('is_restricted') for d in devices):
        raise SpotifyError('device')
    if allow_default:
        # Some accounts expose neither product nor devices. Let Spotify resolve
        # its default target and distinguish PREMIUM_REQUIRED from NO_ACTIVE_DEVICE.
        return {}, []
    raise SpotifyError('no_device')


async def send_control(session, method, path, **kwargs):
    # A lost response can mean Spotify already performed the action. Reconcile
    # via GET below, especially for skip commands that must never run twice.
    try:
        await session.call(method, path, **kwargs)
    except SpotifyError as exc:
        if exc.kind != 'temporary':
            raise
    except httpx.TransportError:
        pass


async def start_track(session, cmd, tier, item, local):
    async def play(device):
        params = {'device_id': device['id']} if device.get('id') else {}
        await send_control(session, 'PUT', '/me/player/play', params=params,
                           json=await playback_body(session, item))

    if not cmd.waitForWeb:
        try:
            device, choices = await playback_device(session, cmd.deviceId, allow_default=tier == 'unknown')
            if not choices:
                await play(device)
            return device, choices
        except SpotifyError as exc:
            if not local or cmd.deviceId or exc.kind != 'no_device':
                raise
            session.check_enabled()
            if not await asyncio.to_thread(open_spotify_desktop):
                if not await asyncio.to_thread(open_spotify_web, item['id']):
                    raise

    # The desktop client or Web Player takes a few seconds to register with Connect.
    # Poll discovery only, and never send a second untargeted play command.
    for delay in (1, 1, 2, 3, 4, 5):
        await asyncio.sleep(delay)
        session.check_enabled()
        try:
            device, choices = await playback_device(session, after_launch=True)
        except SpotifyError as exc:
            if exc.kind == 'no_device':
                continue
            raise
        if not choices:
            await play(device)
        return device, choices
    raise SpotifyError('not_ready')


async def operate(session, cmd, target, local=False):
    if cmd.action == 'start':
        title, artist = (cmd.query.strip(), '') if cmd.titleOnly else query_parts(cmd.query)
        if not normalize(title):
            raise HTTPException(400, 'Enter a song title.')
        query = ' '.join(filter(None, [title, artist]))
        target['url'] = 'https://open.spotify.com/search/' + quote(query, safe='')
    # The profile is advisory, not the playback state. Recheck it on a new
    # song and periodically, instead of making every pause and poll depend on it.
    if (cmd.action != 'start' and session.link.get('profileUntil', 0) > time.time()
            and session.link.get('premiumRequiredUntil', 0) <= time.time()):
        tier = 'unknown'
    else:
        tier = await session.product()
        if tier != 'free':
            session.update(profileUntil=time.time() + 120)
        elif session.link.get('profileUntil'):
            session.update(profileUntil=0)
    if cmd.action == 'start':
        try:
            item, exact = await search(session, title, artist, title_only=cmd.titleOnly)
            track = track_info(item) if item else None
        except (httpx.HTTPError, SpotifyError) as exc:
            if tier == 'free' and (isinstance(exc, httpx.HTTPError) or exc.kind in ('temporary', 'restricted')):
                raise SpotifyError('free') from exc
            raise
        if cmd.titleOnly and not track:
            return {'kind': 'not_music'}
        if exact or (track and (tier != 'free' or cmd.titleOnly)):
            target.update(track=track, url=track['url'])
        if tier != 'free' and not track:
            raise SpotifyError('unmatched')
    if tier == 'free':
        raise SpotifyError('free')
    if not {READ, WRITE}.issubset(session.tokens['scope'].split()):
        raise SpotifyError('permissions')

    if cmd.action == 'start':
        device, choices = await start_track(session, cmd, tier, item, local)
        if choices:
            return {'kind': 'choose_device', 'message': 'Where would you like to play this song?',
                    'devices': choices, 'track': track, 'url': track['url']}
    else:
        state = await session.call('GET', '/me/player')
        device = state.get('device') or {}
        if not device.get('is_active'):
            raise SpotifyError('no_device')
        if device.get('is_restricted'):
            raise SpotifyError('device')
        current = card(state)
        if cmd.action == 'state':
            return current
        target.update(track=current['track'], url=current['url'])
        if cmd.action not in current['controls']:
            raise SpotifyError('unsupported')
        params = {'device_id': device['id']} if device.get('id') else {}
        if cmd.action == 'volume':
            if cmd.volume is None:
                raise HTTPException(400, 'Choose a volume.')
            params['volume_percent'] = cmd.volume
        method = 'POST' if cmd.action in ('next', 'previous') else 'PUT'
        await send_control(session, method, '/me/player/' + cmd.action, params=params)

    # Connect commands are asynchronous. Only retry reads, never replay a command.
    delays = (0.25, 0.5, 1.0, 1.5) if cmd.action in ('next', 'previous') else (0.2, 0.5, 1.0)
    for delay in delays:
        await asyncio.sleep(delay)
        try:
            state = await session.call('GET', '/me/player')
        except (SpotifyError, httpx.TransportError, ValueError) as exc:
            if isinstance(exc, SpotifyError) and exc.kind != 'temporary':
                raise
            continue
        if not state or not state.get('item'):
            continue
        if (state.get('device') or {}).get('is_restricted'):
            raise SpotifyError('device')
        updated = card(state)
        actual_id = (state.get('device') or {}).get('id')
        if device.get('id') and actual_id and device['id'] != actual_id:
            continue
        if cmd.action == 'start':
            if not updated['playing'] or updated['track']['id'] != track['id']:
                continue
            updated['message'] = f"Now playing {updated['track']['name']} by {updated['track']['artist']} on Spotify."
        elif cmd.action in ('play', 'pause') and updated['playing'] != (cmd.action == 'play'):
            continue
        elif cmd.action in ('previous', 'next') and updated['track']['id'] == current['track']['id']:
            continue
        elif cmd.action == 'volume' and updated['volume'] != cmd.volume:
            continue
        return updated
    return {'kind': 'pending', 'message': 'Waiting for Spotify to confirm playback.', **target}


class Callback(BaseModel):
    state: str = Field(min_length=20, max_length=120)
    code: str = Field(min_length=1, max_length=2048)


class Enable(BaseModel):
    enabled: bool


def digest(state):
    return hashlib.sha256(state.encode()).hexdigest()


def spotify_router(current_user, users):
    router = APIRouter(prefix='/api/spotify')

    @router.get('/status')
    def status(response: Response, user=Depends(current_user)):
        response.headers['Cache-Control'] = 'no-store'
        link = user.get('spotify') or {}
        return {'configured': bool(config()), 'connected': bool(link.get('tokens')), 'enabled': bool(link.get('enabled'))}

    @router.post('/connect')
    def connect(user=Depends(current_user)):
        settings = config()
        if not settings:
            raise HTTPException(503, MESSAGES['setup'])
        client, _, redirect, _ = settings
        state = secrets.token_urlsafe(32)
        users.update_one({'_id': user['_id']}, {'$set': {'spotifyPending': {
            'state': digest(state), 'expires': time.time() + 600}}})
        return {'url': ACCOUNTS + '/authorize?' + urlencode({
            'client_id': client, 'response_type': 'code', 'scope': scopes(), 'redirect_uri': redirect,
            'state': state, 'show_dialog': 'true'})}

    @router.post('/complete')
    async def complete(payload: Callback, user=Depends(current_user)):
        settings = config()
        if not settings:
            raise HTTPException(503, MESSAGES['setup'])
        # Atomically claim this user's single-use request. Disconnect cancels pending exchanges.
        claim = secrets.token_hex(16)
        claimed = users.update_one({'_id': user['_id'], 'spotifyPending.state': digest(payload.state),
                                    'spotifyPending.expires': {'$gt': time.time()}},
                                   {'$set': {'spotifyPending': {'claim': claim}}})
        if not claimed.matched_count:
            raise HTTPException(400, 'Connection request expired. Please try again.')
        try:
            async with httpx.AsyncClient(timeout=12) as http:
                data = await exchange(http, settings, grant_type='authorization_code', code=payload.code,
                                      redirect_uri=settings[2])
            value = seal(settings, user['_id'], data)
        except (SpotifyError, httpx.HTTPError, ValueError, KeyError):
            raise HTTPException(400, 'Could not connect Spotify. Please try again.') from None
        saved = users.update_one({'_id': user['_id'], 'spotifyPending.claim': claim},
                                 {'$set': {'spotify': {'tokens': value, 'enabled': False}},
                                  '$unset': {'spotifyPending': ''}})
        if not saved.matched_count:
            raise HTTPException(409, 'Connection cancelled.')
        return {'connected': True, 'enabled': False}

    @router.post('/enable')
    def enable(payload: Enable, user=Depends(current_user)):
        result = users.update_one({'_id': user['_id'], 'spotify.tokens': {'$exists': True}},
                                  {'$set': {'spotify.enabled': payload.enabled}})
        if not result.matched_count:
            raise HTTPException(409, MESSAGES['disconnected'])
        return {'enabled': payload.enabled}

    @router.delete('/disconnect')
    def disconnect(user=Depends(current_user)):
        users.update_one({'_id': user['_id']}, {'$unset': {'spotify': '', 'spotifyPending': ''}})
        return {'connected': False, 'enabled': False}

    @router.post('/player')
    async def player(cmd: Command, request: Request, user=Depends(current_user)):
        target = {}
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                session = Session(http, config(), users, user)
                return await operate(session, cmd, target, local=local_workspace(request))
        except SpotifyError as exc:
            kind, delay = exc.kind, exc.delay
            if kind == 'limited' and delay and user.get('spotify', {}).get('tokens'):
                users.update_one({'_id': user['_id'], 'spotify.tokens': user['spotify']['tokens']},
                                 {'$max': {'spotify.retryAt': time.time() + delay}})
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            kind, delay = 'temporary', 0
        if cmd.titleOnly and 'track' not in target:
            return {'kind': 'not_music'}
        if kind not in ('free', 'restricted', 'unmatched', 'no_device', 'not_ready', 'device'):
            target = {}
        if kind == 'no_device' and cmd.action == 'start' and not cmd.waitForWeb and not cmd.deviceId and target.get('track'):
            target['waitForWeb'] = True
        return {'kind': kind, 'message': MESSAGES[kind], 'retryAfter': delay, **target}

    return router
