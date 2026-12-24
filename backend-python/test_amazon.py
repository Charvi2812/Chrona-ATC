"""Authenticated /api/chat integration tests. No external calls or real database."""
import base64
import hashlib
import json
import os
import time
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from bson import ObjectId
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

os.environ['CHRONO_LOCAL_DEMO_DB'] = '1'
import main
import amazon_auth
import amazon_catalog as catalog
from amazon_intent import budget, normalized


def fixture_item(n, color='Black', cost=550, size='L'):
    asin = f'B{n:09}'
    return {'asin': asin, 'detailPageURL': 'https://www.amazon.in/dp/' + asin + '?tag=test-21',
            'itemInfo': {'title': {'displayValue': f'Fixture hoodie {n}'},
                         'productInfo': {'color': {'displayValue': color}, 'size': {'displayValue': size}},
                         'features': {'displayValues': ['UNTRUSTED CATALOG TEXT']}},
            'offersV2': {'listings': [{'availability': {'type': 'IN_STOCK'},
                        'price': {'money': {'amount': cost, 'currency': 'INR'}}}]}}


class ShoppingTests(unittest.TestCase):
    def setUp(self):
        assert main.mongo.__class__.__module__.startswith('mongomock')
        # These catalog fixtures reject external calls, including optional live review research.
        self.enterContext(patch.dict(os.environ, {
            'GROQ_API_KEY': '',
            'AMAZON_CLIENT_ID': 'testclient', 'AMAZON_CLIENT_SECRET': 'testsecret',
            'AMAZON_TOKEN_KEY': Fernet.generate_key().decode(),
            'AMAZON_REDIRECT_URI': 'https://localhost:3000/amazon/callback',
            'AMAZON_CREATORS_CREDENTIAL_ID': '', 'AMAZON_CREATORS_CREDENTIAL_VERSION': '3.2',
            'AMAZON_CREATORS_CREDENTIAL_SECRET': 'testapp', 'AMAZON_PARTNER_TAG': 'test-21',
            'AMAZON_MARKETPLACE': 'www.amazon.in', 'AMAZON_COMPARISON_APPROVED': '0'}))
        self.client = self.enterContext(TestClient(main.app))
        self.user, self.headers, self.chat = self.new_user()
        self.requests = []
        self.items = [fixture_item(i) for i in range(1, 7)]
        self.fail = 0
        self.revoked = False
        catalog._token = None
        catalog._next_call = 0
        self.enterContext(patch.object(catalog.asyncio, 'sleep', new=AsyncMock()))
        self.enterContext(patch.object(httpx.AsyncClient, 'request', new=self.provider))
        real_client = httpx.AsyncClient
        self.enterContext(patch.object(httpx, 'AsyncClient', lambda **kwargs: real_client(
            transport=httpx.MockTransport(lambda request: httpx.Response(500)), **kwargs)))
        self.model = self.enterContext(patch.object(main, 'master_groq', new=AsyncMock(return_value=(
            json.dumps({'intent': 'general', 'reply': 'General answer'}), 'test'))))
        self.enterContext(patch.object(main, 'prompt_is_safe', new=AsyncMock(return_value=True)))

    def new_user(self):
        user = {'_id': ObjectId(), 'name': 'Test', 'email': uuid4().hex + '@example.invalid', 'onboardingCompleted': True}
        main.users.insert_one(user)
        headers = {'Authorization': 'Bearer ' + main.create_token(user)}
        chat = self.client.post('/api/conversations', headers=headers).json()['id']
        return user, headers, chat

    async def provider(self, method, url, **kwargs):
        self.requests.append((url, kwargs))
        def reply(data, status=200):
            return httpx.Response(status, json=data, request=httpx.Request(method, url))
        if url == 'https://api.amazon.com/auth/o2/token':
            return reply({'access_token': 'private-token', 'refresh_token': 'private-refresh', 'expires_in': 3600})
        if url == 'https://api.amazon.com/user/profile':
            self.assertEqual(kwargs['headers']['Authorization'], 'Bearer private-token')
            return reply({'user_id': 'amzn1.account.sample'}, 401 if self.revoked else 200)
        if url == 'https://api.amazon.co.uk/auth/o2/token':
            self.assertEqual(kwargs['json']['scope'], 'creatorsapi::default')
            self.assertEqual(kwargs['json']['grant_type'], 'client_credentials')
            return reply({'access_token': 'app-token', 'expires_in': 3600})
        self.assertTrue(url.startswith('https://creatorsapi.amazon/catalog/v1/'), url)
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer app-token')
        self.assertEqual(kwargs['headers']['x-marketplace'], 'www.amazon.in')
        if self.fail:
            return reply({}, self.fail)
        if url.endswith('/searchItems'):
            return reply({'searchResult': {'items': self.items}})
        if url.endswith('/getItems'):
            return reply({'itemsResult': {'items': list(reversed(self.items))}})
        if url.endswith('/getVariations'):
            return reply({'variationsResult': {'items': self.items}})
        raise AssertionError(url)

    def post(self, path, body=None, headers=None):
        return self.client.post('/api/amazon/' + path, headers=headers or self.headers, json=body)

    def connect(self, enable=True, headers=None):
        url = self.post('connect', headers=headers).json()['url']
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['scope'], ['profile:user_id'])
        self.assertEqual(self.post('complete', {'state': params['state'][0], 'code': 'code'}, headers).status_code, 200)
        if enable:
            self.assertEqual(self.post('enable', {'enabled': True}, headers).status_code, 200)

    def ask(self, text, chat=None, headers=None, rid=None, status=200):
        response = self.client.post('/api/chat', headers=headers or self.headers, data={
            'conversationId': chat or self.chat, 'requestId': rid or uuid4().hex,
            'messages': json.dumps([{'role': 'user', 'content': text}])})
        self.assertEqual(response.status_code, status, response.text)
        self.assertNotIn('private-token', response.text)
        return response.json()

    def task(self, text, **kw):
        return self.ask(text, **kw)['taskResult']

    def full(self):
        os.environ['AMAZON_CREATORS_CREDENTIAL_ID'] = 'app-id'
        os.environ['AMAZON_COMPARISON_APPROVED'] = '1'

    def test_configuration_and_oauth(self):
        with patch.dict(os.environ, {'AMAZON_TOKEN_KEY': ''}):
            self.assertEqual(self.task('Find a hoodie on Amazon')['action'], 'setup')
            self.assertEqual(self.post('connect').status_code, 503)
        self.assertEqual(self.task('Find a hoodie on Amazon')['action'], 'connect')
        _, other, _ = self.new_user()
        state = parse_qs(urlsplit(self.post('connect').json()['url']).query)['state'][0]
        data = dict(code='sample', state=state)
        self.assertEqual(self.post('complete', data, other).status_code, 400)
        self.assertEqual(self.post('complete', data).status_code, 200)
        self.assertEqual(self.requests[0][1]['data']['redirect_uri'], os.environ['AMAZON_REDIRECT_URI'])
        self.assertEqual(self.post('complete', data).status_code, 400)
        self.assertNotIn('private-', str(main.users.find_one({'_id': self.user['_id']})))
        self.assertEqual(self.client.get('/api/amazon/status').status_code, 401)

    def test_local_popup_with_only_login_credentials(self):
        for key in list(os.environ):
            if key.startswith('AMAZON_CREATORS_') or key == 'AMAZON_PARTNER_TAG':
                del os.environ[key]
        local = dict(self.headers, Origin='http://localhost:3000')
        alias = dict(self.headers, Origin='http://127.0.0.1:3000')
        start = self.post('connect', headers=local).json()
        self.assertEqual(start['clientId'], 'testclient')
        self.assertNotIn('testsecret', str(start))
        options = start['options']
        self.assertEqual(options['scope'], 'profile:user_id')
        self.assertEqual(options['response_type'], 'code')
        self.assertNotIn('code_verifier', options)
        payload = dict(state=options['state'], code='sample')
        self.assertEqual(self.post('complete', payload, alias).status_code, 400)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.post('complete', payload, local).json(), {'connected': True, 'enabled': False})
        self.assertEqual(self.post('complete', payload, local).status_code, 400)
        exchange = self.requests[0][1]['data']
        self.assertNotIn('redirect_uri', exchange)
        challenge = hashlib.sha256(exchange['code_verifier'].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(challenge).decode().rstrip('='), options['code_challenge'])
        self.assertFalse(self.client.get('/api/amazon/status', headers=local).json()['catalog'])
        self.assertEqual(self.post('enable', {'enabled': True}, local).status_code, 200)
        self.assertEqual(self.task('Find me a red hoodie under ₹600')['type'], 'amazon_access_limited')
        self.assertTrue(self.task('Compare A: ₹900, 8 hours battery | B: ₹850, 6 hours battery')['manual'])
        self.assertEqual({url for url, _ in self.requests}, {amazon_auth.TOKEN, amazon_auth.PROFILE})
        self.assertIn('options', self.post('connect', headers=alias).json())

    def test_popup_only_on_local_dev_port(self):
        for origin in ('http://localhost:3001', 'http://localhost.evil.com:3000', 'http://example.com', 'null'):
            self.assertEqual(self.post('connect', headers=dict(self.headers, Origin=origin)).status_code, 400)
        with patch.dict(os.environ, {'AMAZON_REDIRECT_URI': 'https://app.example.org/amazon/callback'}):
            local = dict(self.headers, Origin='http://localhost:3000')
            self.assertEqual(self.post('connect', headers=local).status_code, 400)
            secure = dict(self.headers, Origin='https://app.example.org')
            self.assertIn('url', self.post('connect', headers=secure).json())

    def test_enable_disable_disconnect(self):
        self.connect(False)
        before = len(self.requests)
        self.assertEqual(self.task('Find me a hoodie on Amazon')['action'], 'enable')
        self.assertEqual(len(self.requests), before)
        self.post('enable', {'enabled': True})
        self.assertIn('url', self.task('Find me a hoodie on Amazon'))
        self.post('enable', {'enabled': False})
        before = len(self.requests)
        self.assertEqual(self.task('Black colour mein dikhao')['action'], 'enable')
        self.assertEqual(len(self.requests), before)
        self.client.delete('/api/amazon/disconnect', headers=self.headers)
        self.assertNotIn('amazon', main.users.find_one({'_id': self.user['_id']}))
        self.assertNotIn('shopping', main.conversations.find_one({'_id': ObjectId(self.chat)}))

    def test_budget(self):
        for text, value in [('under ₹600', 600), ('600 ke andar', 600), ('Maximum 600 rupees', 600),
                            ('1.5k', 1500), ('2k', 2000), ('1 lakh', 100000), ('Below 10 thousand', 10000),
                            ('around ₹2000', 2000), ('under ₹1,200.50', 1200.5)]:
            self.assertEqual(budget(normalized(text))['max_price'], int(value * 100), text)
        self.assertEqual(budget('between 500 and 1000'), dict(min_price=50000, max_price=100000, approximate=False))

    def test_limited_context_and_general_routing(self):
        self.connect()
        result = self.task('Amazon pe ₹600 ke andar red hoodie dikhao.')
        self.assertEqual(result['type'], 'amazon_access_limited')
        self.assertEqual(parse_qs(urlsplit(result['url']).query)['k'], ['red hoodie'])
        result = self.task('Black colour mein dikhao.')
        self.assertEqual(result['filters']['max_price'], 60000)
        self.assertEqual(result['filters']['color'], 'black')
        self.task('Budget 1000 kar do.')
        result = self.task('Sirf size L dikhao.')
        self.assertEqual(result['filters']['size'], 'L')
        self.assertEqual(result['filters']['max_price'], 100000)
        result = self.task('Ab wireless earbuds dikhao.')
        self.assertFalse(result['filters']['size'])
        self.assertFalse(result['filters']['max_price'])
        self.assertEqual(self.task('मुझे 600 रुपये के अंदर लाल हुडी दिखाओ')['filters']['color'], 'red')
        before = len(self.requests)
        self.assertEqual(self.ask('Explain a Python sorting algorithm')['reply'], 'General answer')
        self.assertEqual(len(self.requests), before)

    def test_order_filters_comparison_and_history(self):
        self.connect()
        self.full()
        self.items = [fixture_item(9, 'Red'), fixture_item(7, cost=601), fixture_item(8, size='M'), *self.items]
        data = self.task('Amazon pe black hoodie size L under ₹600 dikhao')
        self.assertEqual(self.requests[-1][1]['json']['maxPrice'], 60000)
        self.assertEqual([i['asin'] for i in data['products']], [fixture_item(i)['asin'] for i in range(1, 6)])
        result = self.task('Compare the first and third product.')
        self.assertEqual([i['asin'] for i in result['products']], ['B000000001', 'B000000003'])
        self.assertEqual(self.task('Second wali Amazon pe open karo')['products'][0]['asin'], 'B000000002')
        self.assertEqual(self.task('Same product black colour mein dikhao')['tool'], 'amazon_get_variations')
        self.assertNotIn('UNTRUSTED', str(main.conversations.find_one({'_id': ObjectId(self.chat)})))
        self.model.assert_not_called()

    def test_restricted_comparison_manual_and_malformed_links(self):
        self.connect()
        self.full()
        os.environ['AMAZON_COMPARISON_APPROVED'] = '0'
        self.assertIn('specifications', self.ask('Compare B000000001 and B000000002')['reply'])
        self.assertTrue(self.task('Compare A: ₹600, 8 h battery | B: ₹400, 9 h battery')['manual'])
        self.assertEqual(self.task('Compare https://amazon.in.attacker.invalid/dp/B000000001 and https://amazon.in/dp/B000000002')['type'], 'amazon_clarify')
        self.assertFalse(any('creatorsapi.amazon' in u for u, _ in self.requests))

    def test_duplicate_catalog_failure_and_revocation(self):
        self.connect()
        self.full()
        self.fail = 403
        self.assertEqual(self.task('show a red hoodie', rid='request-123')['type'], 'amazon_access_limited')
        before = len(self.requests)
        self.assertEqual(self.task('show a red hoodie', rid='request-123')['type'], 'amazon_error')
        self.assertEqual(len(self.requests), before)
        self.revoked = True
        self.assertEqual(self.task('show a red hoodie')['action'], 'connect')

    def test_isolation(self):
        self.connect()
        self.task('show a black hoodie under ₹600')
        _, other, chat = self.new_user()
        self.ask('show me a hoodie', headers=other, status=404)
        self.assertEqual(self.task('show me a hoodie', headers=other, chat=chat)['action'], 'connect')
        self.connect(headers=other)
        self.assertEqual(self.task('show earbuds', headers=other, chat=chat)['filters']['max_price'], 0)
        self.assertEqual(self.task('Budget 2000 kar do')['filters']['product'], 'hoodie')

    def test_real_login_history_and_model_boundary(self):
        credentials = {'name': 'History Test', 'email': uuid4().hex + '@example.invalid', 'password': uuid4().hex}
        registered = self.client.post('/api/auth/register', json=credentials).json()
        auth = {'Authorization': 'Bearer ' + registered['token']}
        chat = self.client.post('/api/conversations', headers=auth).json()['id']
        self.connect(headers=auth)
        self.full()
        question = 'Find me black hoodies under ₹600'
        search = self.ask(question, headers=auth, chat=chat)
        task = search['taskResult']
        rid = task['requestId']
        history = [{'role': 'user', 'text': question, 'amazon': rid},
                   {'role': 'assistant', 'text': search['reply'], 'amazon': rid, 'taskResult': task}]
        url = '/api/conversations/' + chat
        self.assertEqual(self.client.put(url, headers=auth, json={'messages': history}).status_code, 200)
        login = self.client.post('/api/auth/login', json=credentials).json()
        auth = {'Authorization': 'Bearer ' + login['token']}
        self.assertTrue(self.client.get('/api/amazon/status', headers=auth).json()['enabled'])
        saved = self.client.get(url, headers=auth).json()['messages'][-1]['taskResult']
        self.assertEqual(saved['ids'], [p['asin'] for p in task['products']])
        self.assertNotIn('products', saved)
        self.assertNotIn('Fixture hoodie', str(main.conversations.find_one({'_id': ObjectId(chat)})))
        self.ask('Explain Python classes', headers=auth, chat=chat)
        self.assertNotIn('UNTRUSTED', str(self.model.call_args))
        self.assertNotIn('Fixture hoodie', str(self.model.call_args))
        self.assertNotIn('private-token', str(self.model.call_args))
        self.assertEqual(self.task('Budget 1500 kar do', headers=auth, chat=chat)['filters']['color'], 'black')
        second = self.client.post('/api/conversations', headers=auth).json()['id']
        self.assertEqual(self.task('find wireless earbuds', headers=auth, chat=second)['filters']['max_price'], 0)

    def test_expired_token_refresh(self):
        self.connect()
        cfg = amazon_auth.config()
        uid = self.user['_id']
        link = main.users.find_one({'_id': uid})['amazon']
        tokens = json.loads(cfg[3].decrypt(link['sealed'].encode()))
        tokens['expires'] = time.time() - 10
        main.users.update_one({'_id': uid}, {'$set': {'amazon.sealed': cfg[3].encrypt(json.dumps(tokens).encode()).decode()}})
        self.task('search for a gaming mouse')
        self.assertEqual(self.requests[-2][1]['data']['grant_type'], 'refresh_token')

    def test_more_followups_and_no_cross_topic_comparison(self):
        self.connect()
        self.assertEqual(self.task('Mere liye 1500 ke andar wireless earbuds search karo')['filters']['max_price'], 150000)
        self.assertEqual(self.task('Isse thoda sasta dikhao')['filters']['sort'], 'cheapest')
        self.assertEqual(self.task('Same product black colour mein dikhao')['filters']['color'], 'black')
        self.assertEqual(self.ask('Compare photosynthesis and respiration')['reply'], 'General answer')
        self.assertEqual(self.task('Compare the first and third product')['type'], 'amazon_clarify')
        result = self.ask('Compare A: 8 GB RAM, 120 Hz, ₹5,000 | B: 4 GB RAM, 60 Hz, ₹4000')
        self.assertIn('option 2', result['reply'])
        self.assertIn('option 1', self.ask('Which one is better for gaming?')['reply'])

    def test_urls_names_and_rating_sort(self):
        self.connect()
        self.full()
        self.items[0]['itemInfo']['title']['displayValue'] = 'boAt Airdopes 141'
        self.items[1]['itemInfo']['title']['displayValue'] = 'Noise Buds VS104'
        pair = self.task('Compare boAt Airdopes 141 and Noise Buds VS104.')
        self.assertEqual(pair['type'], 'amazon_comparison')
        pair = self.task('Compare https://www.amazon.in/dp/B000000002 and https://amazon.in/gp/product/B000000001')
        self.assertEqual(pair['products'][0]['asin'], 'B000000002')
        self.task('Amazon pe sabse acchi rating wali black hoodie dikhao')
        self.assertEqual(self.requests[-1][1]['json']['sortBy'], 'AvgCustomerReviews')

    def test_model_typed_tool_and_strict_variant_check(self):
        self.connect()
        self.full()
        self.model.return_value = ('{"product":"coffee grinder","color":"red"}', 'test')
        result = self.task('Find a coffee grinder on Amazon under 2000')
        self.assertEqual(result['tool'], 'amazon_search_products')
        self.assertEqual(result['products'], [])
        self.assertIn('red coffee grinder', self.requests[-1][1]['json']['keywords'])
        self.assertNotIn('UNTRUSTED', str(self.model.call_args))

    def test_approval_and_rate_limit(self):
        self.connect()
        self.full()
        self.items = [fixture_item(1, cost=500), fixture_item(2, cost=600)]
        self.assertIn('Lowest Price Among Results', self.task('find black hoodies')['products'][0]['labels'])
        main.users.update_one({'_id': self.user['_id']}, {'$set': {'amazonRates.chat.count': 30}})
        self.ask('find black hoodies', status=429)
