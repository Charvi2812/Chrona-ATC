"""Offline contract tests for the authenticated Spotify routes."""
import json
import os
import unittest
from unittest.mock import patch, AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import mongomock
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import spotify

TRACK = {'id': 'A' * 22, 'name': 'Tum Hi Ho', 'artists': [{'name': 'Arijit Singh'}],
         'album': {'images': [{'url': 'https://i.scdn.co/image/example'}]}}
DEVICE = {'id': 'player', 'is_active': True, 'supports_volume': True, 'volume_percent': 50}
SONG = 'Play Tum Hi Ho by Arijit Singh.'
PLAYER = '/v1/me/player'


class SpotifyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            'SPOTIFY_CLIENT_ID': 'client', 'SPOTIFY_CLIENT_SECRET': 'secret',
            'SPOTIFY_TOKEN_KEY': Fernet.generate_key().decode(),
            'SPOTIFY_REDIRECT_URI': 'http://127.0.0.1:3000/spotify/callback',
            'SPOTIFY_PRIVATE_PROFILE': '0'}))
        self.users = mongomock.MongoClient().db.users
        self.users.insert_many([{'_id': 'one'}, {'_id': 'two'}])
        self.calls = []
        self.profile = {'product': 'premium'}
        self.tracks = [dict(TRACK, name='Tum Hi Ho (Remix)', id='B' * 22), TRACK]
        self.devices = [DEVICE]
        self.state = {'device': DEVICE, 'item': TRACK, 'is_playing': True}
        self.errors = {}
        self.launch = self.enterContext(patch.object(spotify, 'open_spotify_desktop', return_value=True))
        self.web = self.enterContext(patch.object(spotify, 'open_spotify_web', return_value=False))
        def current_user(request: Request):
            return self.users.find_one({'_id': request.headers.get('X-User', 'one')})
        app = FastAPI()
        app.include_router(spotify.spotify_router(current_user, self.users))
        async def loopback(scope, receive, send):
            if scope['type'] == 'http':
                scope['client'] = ('127.0.0.1', 39999)
            await app(scope, receive, send)
        self.client = self.enterContext(TestClient(loopback))
        factory = httpx.AsyncClient
        self.enterContext(patch.object(httpx, 'AsyncClient',
            lambda **kw: factory(transport=httpx.MockTransport(self.spotify), **kw)))
        self.enterContext(patch.object(spotify.asyncio, 'sleep', new=AsyncMock()))
        self.link()

    def spotify(self, request):
        path = request.url.path
        self.calls.append(request)
        if path == '/api/token':
            return httpx.Response(200, json={'access_token': 'new', 'expires_in': 3600, 'refresh_token': 'new-refresh'})
        if path in self.errors:
            error = self.errors[path]
            if callable(error):
                return error(request)
            return error
        if path == '/v1/me':
            return httpx.Response(200, json=self.profile)
        if path == '/v1/search':
            return httpx.Response(200, json={'tracks': {'items': self.tracks}})
        if path == PLAYER + '/devices':
            return httpx.Response(200, json={'devices': self.devices})
        if path == PLAYER:
            return httpx.Response(200, json=self.state)
        self.assertIn(request.method, ('POST', 'PUT'))
        return httpx.Response(204)

    def link(self, scope=None):
        data = {'access_token': 'one-token', 'expires_in': 3600, 'refresh_token': 'refresh'}
        if scope is not None:
            data['scope'] = scope
        self.users.update_one({'_id': 'one'}, {'$set': {'spotify': {
            'enabled': True, 'tokens': spotify.seal(spotify.config(), 'one', data)}}})

    def play(self, action='start', user='one', query=SONG, **more):
        return self.client.post('/api/spotify/player', headers={'X-User': user},
                                json=dict(action=action, query=query, **more)).json()

    def writes(self):
        return [r for r in self.calls if r.method != 'GET' and r.url.host == 'api.spotify.com']

    def test_oauth_bound_to_user_single_use_and_explicit_enable(self):
        self.client.delete('/api/spotify/disconnect')
        auth = self.client.post('/api/spotify/connect').json()
        params = parse_qs(urlsplit(auth['url']).query)
        self.assertNotIn('user-read-private', params['scope'][0])
        payload = {'state': params['state'][0], 'code': 'test-code'}
        path = '/api/spotify/complete'
        self.assertEqual(self.client.post(path, headers={'X-User': 'two'}, json=payload).status_code, 400)
        self.assertEqual(self.client.post(path, json=payload).status_code, 200)
        self.assertEqual(self.client.post(path, json=payload).status_code, 400)
        self.assertNotIn('new-refresh', str(self.users.find_one({'_id': 'one'})))
        self.assertEqual(self.play()['kind'], 'disabled')
        self.client.post('/api/spotify/enable', json={'enabled': True})
        self.assertEqual(self.play()['kind'], 'player')
        self.assertEqual(self.writes()[0].headers['authorization'], 'Bearer new')
        self.client.delete('/api/spotify/disconnect')
        self.assertNotIn('spotify', self.users.find_one({'_id': 'one'}))

    def test_disconnected_and_cross_account(self):
        self.assertEqual(self.play(user='two')['kind'], 'disconnected')
        link = self.users.find_one({'_id': 'one'})['spotify']
        self.users.update_one({'_id': 'two'}, {'$set': {'spotify': link}})
        self.assertEqual(self.play(user='two')['kind'], 'expired')
        self.assertFalse(self.calls)

    def test_premium_and_unknown_success(self):
        for profile in ({'product': 'premium'}, {}):
            self.profile = profile
            result = self.play()
            self.assertEqual(result['message'], 'Now playing Tum Hi Ho by Arijit Singh on Spotify.')
            self.assertEqual(result['controls'], ['pause', 'previous', 'next', 'volume'])
            self.assertEqual(self.writes()[-1].url.params['device_id'], 'player')
            self.assertIn(TRACK['id'], self.writes()[-1].content.decode())

    def test_successful_write_alone_does_not_claim_playback(self):
        self.state['is_playing'] = False
        self.assertEqual(self.play()['kind'], 'pending')
        self.assertEqual(len(self.writes()), 1)

    def test_guzarish_album_offset_then_single_next_with_connect_delay(self):
        song = dict(TRACK, name='Guzarish', album={'id': 'X' * 22, 'total_tracks': 4}, track_number=2)
        self.tracks = [dict(song, id='R' * 22, name='Guzarish (Remix)'), song]
        self.state['item'] = song
        for query, bare in [('Play Guzarish', False), ('Guzarish', True)]:
            result = self.play(query=query, titleOnly=bare)
            self.assertEqual(result['track']['name'], 'Guzarish')
            self.assertEqual(json.loads(self.writes()[-1].content), {
                'context_uri': 'spotify:album:' + 'X' * 22, 'offset': {'uri': 'spotify:track:' + song['id']}})
        following = dict(song, id='C' * 22, name='Another song')
        states = iter([self.state, self.state, dict(self.state, item=following, device=dict(DEVICE, id='other')),
                       dict(self.state, item=following)])
        self.errors[PLAYER] = lambda request: httpx.Response(200, json=next(states))
        result = self.play('next')
        self.assertEqual(result['track']['id'], following['id'])
        self.assertEqual([r.url.path for r in self.writes()].count(PLAYER + '/next'), 1)

    def test_single_and_album_closer_continue_with_distinct_playable_artist_tracks(self):
        song = dict(TRACK, name='Guzarish', artists=[{'id': 'artist', 'name': 'Satinder Sartaaj'}])
        following = dict(song, id='N' * 22, name='Another title')
        for size in (1, 8):
            song.update(album={'id': 'X' * 22, 'total_tracks': size}, track_number=size)
            self.state['item'] = song
            self.tracks = [song, dict(song, id='D' * 22), dict(following, id='E' * 22, is_playable=False),
                           dict(TRACK, id='F' * 22), following, dict(following, id='M' * 22)]
            self.assertEqual(self.play(query='Guzarish', titleOnly=True)['kind'], 'player')
            self.assertEqual(json.loads(self.writes()[-1].content), {
                'uris': ['spotify:track:' + song['id'], 'spotify:track:' + following['id']]})
        self.assertEqual([r.url.params['q'] for r in self.calls if r.url.path == '/v1/search'],
                         ['Guzarish', 'artist:"Satinder Sartaaj"'] * 2)

    def test_title_qualifiers_and_unconfirmed_next(self):
        self.tracks = [dict(TRACK, name='Guzarish - From "Movie"')]
        self.state['item'] = self.tracks[0]
        self.assertEqual(self.play(query='Guzarish', titleOnly=True)['kind'], 'player')
        self.assertEqual(self.play('next')['kind'], 'pending')
        self.assertEqual([r.url.path for r in self.writes()], [PLAYER + '/play', PLAYER + '/next'])

    def test_title_without_artist_or_prefix(self):
        self.assertEqual(self.play(query='tum hi ho', titleOnly=True)['kind'], 'player')
        self.assertEqual(self.play(query='Play Tum Hi Ho')['kind'], 'player')
        self.assertEqual(self.play(query='Tum Hi Ho')['kind'], 'player')
        self.tracks = [dict(TRACK, name='Tum Hi Ho (Remix)')]
        self.assertEqual(self.play(query='Tum Hi Ho', titleOnly=True), {'kind': 'not_music'})
        self.assertEqual(self.play(query='Random conversation', titleOnly=True), {'kind': 'not_music'})
        self.assertEqual(self.play(query='Tum Hi Ho', titleOnly=True, user='two'), {'kind': 'not_music'})
        self.assertEqual(len(self.writes()), 3)
        self.tracks = [dict(TRACK, name='Tum Hi Ho (From "Aashiqui 2")')]
        self.assertEqual(self.play(query='Tum Hi Ho', titleOnly=True)['kind'], 'player')
        self.profile = {'product': 'free'}
        self.tracks = [TRACK]
        self.assertEqual(self.play(query='Tum Hi Ho', titleOnly=True)['kind'], 'free')
        self.assertEqual(len(self.writes()), 4)

    def test_temporary_read_and_lost_response_do_not_repeat_controls(self):
        self.play()
        self.calls.clear()
        self.errors['/v1/me'] = httpx.Response(503)
        def transient(request):
            del self.errors[PLAYER]
            raise httpx.ReadTimeout('temporary')
        self.errors[PLAYER] = transient
        self.assertEqual(self.play('state')['kind'], 'player')
        self.assertEqual([r.url.path for r in self.calls], [PLAYER, PLAYER])
        def lost_response(request):
            self.state['is_playing'] = False
            raise httpx.ReadTimeout('response lost')
        self.errors[PLAYER + '/pause'] = lost_response
        self.assertFalse(self.play('pause')['playing'])
        def skipped(request):
            self.state['item'] = dict(TRACK, id='C' * 22, name='Another track')
            return httpx.Response(502)
        self.errors[PLAYER + '/next'] = skipped
        self.assertEqual(self.play('next')['track']['name'], 'Another track')
        self.assertEqual([r.url.path for r in self.writes()], [PLAYER + '/pause', PLAYER + '/next'])

    def test_local_web_player_launch_without_desktop(self):
        self.client.headers['origin'] = 'http://localhost:3000'
        self.devices = []
        self.launch.return_value = False
        def register(track_id):
            self.devices = [dict(DEVICE, type='Computer', name='Web Player', is_active=False)]
            return True
        self.web.side_effect = register
        self.assertEqual(self.play(query='Tum Hi Ho', titleOnly=True)['kind'], 'player')
        self.launch.assert_called_once_with()
        self.web.assert_called_once_with(TRACK['id'])
        self.assertEqual(len(self.writes()), 1)

    def test_browser_handoff_only_discovers_before_playing(self):
        self.devices = []
        self.assertTrue(self.play()['waitForWeb'])
        self.assertFalse(self.writes())
        self.devices = [dict(DEVICE, is_active=False, type='Computer'),
                        dict(DEVICE, id='mobile', is_active=False, type='Smartphone')]
        self.assertEqual(self.play(waitForWeb=True)['kind'], 'player')
        self.assertEqual(self.writes()[0].url.params['device_id'], 'player')
        self.assertEqual(len(self.writes()), 1)
        self.web.assert_not_called()
        self.launch.assert_not_called()

    def test_free_exact_then_upgrade(self):
        self.profile = {'product': 'free'}
        result = self.play()
        self.assertEqual(result['message'], spotify.FREE)
        self.assertEqual(result['url'], 'https://open.spotify.com/track/' + TRACK['id'])
        self.assertNotIn('controls', result)
        self.assertFalse(any(PLAYER in r.url.path for r in self.calls))
        self.profile = {'product': 'premium'}
        self.assertEqual(self.play()['kind'], 'player')

    def test_free_non_match_encoded(self):
        self.profile = {'product': 'open'}
        result = self.play(query='Play A/B & You by AC/DC')
        self.assertEqual(result['url'], 'https://open.spotify.com/search/A%2FB%20%26%20You%20AC%2FDC')
        self.assertNotIn('track', result)
        self.assertFalse(self.writes())

    def test_unknown_explicit_premium_error_is_remembered(self):
        self.profile = {}
        self.errors[PLAYER + '/play'] = httpx.Response(403, json={'error': {'reason': 'PREMIUM_REQUIRED'}})
        self.assertEqual(self.play()['kind'], 'free')
        self.assertEqual(self.play()['kind'], 'free')
        self.assertEqual(len(self.writes()), 1)
        self.errors.clear()
        self.users.update_one({'_id': 'one'}, {'$set': {'spotify.premiumRequiredUntil': 1}})
        self.assertEqual(self.play()['kind'], 'player')

    def test_free_search_blocked_or_downgraded_during_playback(self):
        self.profile = {'product': 'free'}
        self.errors['/v1/search'] = httpx.Response(403)
        self.assertEqual(self.play()['url'], 'https://open.spotify.com/search/Tum%20Hi%20Ho%20Arijit%20Singh')
        self.assertEqual(self.play('state')['kind'], 'free')
        self.assertEqual(self.play('pause')['kind'], 'free')
        self.assertFalse(any(PLAYER in r.url.path for r in self.calls))

    def test_missing_device_after_discovery_and_restricted_device(self):
        self.errors[PLAYER + '/play'] = httpx.Response(404, json={'error': {'reason': 'NO_ACTIVE_DEVICE'}})
        self.assertEqual(self.play()['kind'], 'no_device')
        self.devices = [dict(DEVICE, is_restricted=True)]
        self.assertEqual(self.play()['kind'], 'device')
        self.assertEqual(len(self.writes()), 1)

    def test_unconfigured_and_disabled_never_use_developer_credentials(self):
        with patch.dict(os.environ, {'SPOTIFY_CLIENT_ID': '', 'SPOTIFY_ACCESS_TOKEN': 'unusable'}):
            self.assertFalse(self.client.get('/api/spotify/status').json()['configured'])
            self.assertEqual(self.play()['kind'], 'setup')
        self.client.post('/api/spotify/enable', json={'enabled': False})
        self.assertEqual(self.play()['kind'], 'disabled')
        self.assertFalse(self.calls)

    def test_no_device_and_retry(self):
        self.devices = []
        result = self.play()
        self.assertEqual(result['message'], 'Please open Spotify on your device to enable playback.')
        self.assertTrue(result['url'].endswith(TRACK['id']))
        self.assertFalse(self.writes())
        self.launch.assert_not_called()
        self.devices = [DEVICE]
        self.assertEqual(self.play()['kind'], 'player')

    def test_local_command_opens_once_then_plays_after_discovery(self):
        self.client.headers.update({'origin': 'http://localhost:3000', 'x-forwarded-for': '::1'})
        self.devices = []
        async def register_after_delay(delay):
            if len([r for r in self.calls if r.url.path.endswith('/devices')]) == 3:
                self.devices = [dict(DEVICE, is_active=False)]
        with patch.object(spotify.asyncio, 'sleep', side_effect=register_after_delay):
            result = self.play()
        self.assertEqual(result['kind'], 'player')
        self.launch.assert_called_once_with()
        self.assertEqual(len(self.writes()), 1)
        self.assertEqual(self.writes()[0].url.params['device_id'], 'player')
        self.assertIn(TRACK['id'], self.writes()[0].content.decode())

    def test_local_unknown_recovers_from_missing_default_target(self):
        self.client.headers['origin'] = 'http://127.0.0.1:3000'
        self.profile = {}
        self.devices = []
        self.errors[PLAYER + '/play'] = httpx.Response(404, json={'error': {'reason': 'NO_ACTIVE_DEVICE'}})
        def launch():
            self.errors.clear()
            self.devices = [DEVICE]
            return True
        self.launch.side_effect = launch
        self.assertEqual(self.play()['kind'], 'player')
        self.launch.assert_called_once_with()
        self.assertEqual(len(self.writes()), 2)
        self.assertNotIn('device_id', self.writes()[0].url.params)
        self.assertEqual(self.writes()[1].url.params['device_id'], 'player')

    def test_wait_is_bounded_and_does_not_claim_success(self):
        self.client.headers['origin'] = 'http://localhost:3000'
        self.devices = []
        self.assertEqual(self.play()['kind'], 'not_ready')
        self.launch.assert_called_once_with()
        self.assertEqual(len([r for r in self.calls if r.url.path.endswith('/devices')]), 7)
        self.assertFalse(self.writes())

    def test_local_launch_requires_eligible_user_start_and_local_origin(self):
        self.client.headers['origin'] = 'https://remote.example'
        self.devices = []
        self.assertEqual(self.play()['kind'], 'no_device')
        self.client.headers.update({'origin': 'http://localhost:3000', 'x-forwarded-for': '192.0.2.5, 127.0.0.1'})
        self.assertEqual(self.play()['kind'], 'no_device')
        del self.client.headers['x-forwarded-for']
        self.assertEqual(self.play(user='two')['kind'], 'disconnected')
        self.state = {}
        self.assertEqual(self.play('state')['kind'], 'no_device')
        self.profile = {'product': 'free'}
        self.assertEqual(self.play()['kind'], 'free')
        self.profile = {}
        self.errors[PLAYER + '/play'] = httpx.Response(403, json={'error': {'reason': 'PREMIUM_REQUIRED'}})
        self.assertEqual(self.play()['kind'], 'free')
        self.launch.assert_not_called()

    def test_disconnect_while_waiting_cancels_start(self):
        self.client.headers['origin'] = 'http://localhost:3000'
        self.devices = []
        def disconnect():
            self.users.update_one({'_id': 'one'}, {'$unset': {'spotify': ''}})
            self.devices = [DEVICE]
            return True
        self.launch.side_effect = disconnect
        self.assertEqual(self.play()['kind'], 'disconnected')
        self.assertFalse(self.writes())

    def test_single_idle_device_and_active_priority(self):
        idle = dict(DEVICE, is_active=False, id='idle')
        self.devices = [idle, dict(DEVICE, is_restricted=True)]
        self.state['device'] = dict(DEVICE, id='idle')
        self.assertEqual(self.play()['kind'], 'player')
        self.assertEqual(self.writes()[-1].url.params['device_id'], 'idle')
        self.devices = [idle, DEVICE]
        self.state['device'] = DEVICE
        self.assertEqual(self.play()['kind'], 'player')
        self.assertEqual(self.writes()[-1].url.params['device_id'], 'player')

    def test_choose_idle_device_and_recheck_ownership(self):
        self.devices = [dict(DEVICE, is_active=False, id=name, name=name) for name in ['Phone', 'Laptop']]
        result = self.play()
        self.assertEqual(result['kind'], 'choose_device')
        self.assertEqual([d['name'] for d in result['devices']], ['Phone', 'Laptop'])
        self.assertEqual(self.play(deviceId='other')['kind'], 'device')
        self.assertFalse(self.writes())
        self.state['device'] = dict(DEVICE, id='Phone')
        self.assertEqual(self.play(deviceId='Phone')['kind'], 'player')
        self.assertEqual(self.writes()[0].url.params['device_id'], 'Phone')

    def test_wrong_device_cannot_confirm_start(self):
        self.state['device'] = dict(DEVICE, id='different')
        self.assertEqual(self.play()['kind'], 'pending')
        self.assertEqual(len(self.writes()), 1)

    def test_unknown_empty_devices_can_reveal_free_account(self):
        self.devices = []
        self.profile = {}
        self.errors[PLAYER + '/play'] = httpx.Response(403, json={'error': {'reason': 'PREMIUM_REQUIRED'}})
        self.assertEqual(self.play()['kind'], 'free')
        self.assertEqual(self.play()['kind'], 'free')
        self.assertEqual(len(self.writes()), 1)
        self.assertNotIn('device_id', self.writes()[0].url.params)

    def test_unknown_default_device_not_available(self):
        self.profile = {}
        self.devices = []
        self.errors[PLAYER + '/play'] = httpx.Response(404, json={'error': {'reason': 'NO_ACTIVE_DEVICE'}})
        result = self.play()
        self.assertEqual(result['kind'], 'no_device')
        self.assertTrue(result['url'].endswith(TRACK['id']))
        self.assertEqual(len(self.writes()), 1)

    def test_restricted_and_scope_errors(self):
        self.errors[PLAYER + '/play'] = httpx.Response(403, text='User not registered')
        result = self.play()
        self.assertEqual(result['message'], spotify.RESTRICTED)
        self.assertTrue(result['url'].endswith(TRACK['id']))
        self.errors['/v1/me'] = httpx.Response(403, json={'error': {'message': 'Insufficient client scope'}})
        self.assertEqual(self.play()['kind'], 'permissions')
        self.errors.clear()
        self.link(spotify.READ)
        self.assertEqual(self.play()['kind'], 'permissions')

    def test_developer_block_before_search(self):
        self.errors['/v1/me'] = httpx.Response(403)
        result = self.play()
        self.assertEqual(result['kind'], 'restricted')
        self.assertTrue(result['url'].endswith('Tum%20Hi%20Ho%20Arijit%20Singh'))
        self.assertFalse(self.writes())

    def test_refresh_once_and_rate_limit(self):
        self.errors['/v1/me'] = httpx.Response(401)
        self.assertEqual(self.play()['kind'], 'expired')
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[-1].headers['authorization'], 'Bearer new')
        self.errors['/v1/me'] = httpx.Response(429, headers={'Retry-After': '45'})
        self.assertEqual(self.play()['retryAfter'], 45)
        self.assertEqual(self.play()['kind'], 'limited')
        self.assertEqual(len(self.calls), 4)

    def test_supported_controls_only(self):
        self.state.update(actions={'disallows': {'skipping_next': True}}, device=dict(DEVICE, supports_volume=False))
        self.assertEqual(self.play('state')['controls'], ['pause', 'previous'])
        self.assertEqual(self.play('next')['kind'], 'unsupported')
        self.assertFalse(self.writes())
        self.state = dict(device=DEVICE, item=TRACK, is_playing=True)
        for action in ['pause', 'next', 'previous', 'volume', 'play']:
            self.state['is_playing'] = action != 'play'
            self.play(action, volume=45)
            request = self.writes()[-1]
            self.assertEqual(request.url.path, PLAYER + '/' + action)
            self.assertEqual(request.method, 'POST' if action in ('previous', 'next') else 'PUT')
            if action == 'volume':
                self.assertEqual(request.url.params['volume_percent'], '45')
