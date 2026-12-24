"""Amazon India Creators API v3. Product data is returned to the UI only."""
import asyncio
import os
import re
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

MARKET = 'www.amazon.in'
TOKEN_HOST = {'3.1': 'api.amazon.com', '3.2': 'api.amazon.co.uk', '3.3': 'api.amazon.co.jp'}
RESOURCES = ['images.primary.medium', 'itemInfo.title', 'itemInfo.byLineInfo', 'itemInfo.features',
             'itemInfo.productInfo', 'itemInfo.technicalInfo', 'itemInfo.manufactureInfo',
             'offersV2.listings.price', 'offersV2.listings.availability', 'offersV2.listings.isBuyBoxWinner']
ASIN = re.compile(r'[A-Z0-9]{10}')
SORTS = {'highest_rated': 'AvgCustomerReviews', 'cheapest': 'Price:LowToHigh'}
_token = None
_next_call = 0.0
_lock = asyncio.Lock()


class Filters(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, str_max_length=100)
    product: str = ''
    category: str = ''
    color: str = ''
    size: str = ''
    material: str = ''
    brand: str = ''
    gender: str = ''
    specifications: str = ''
    priority: str = ''
    quantity: int = Field(1, ge=1, le=100)
    min_rating: float = Field(0, ge=0, le=5)
    min_price: int = Field(0, ge=0, le=10**10)
    max_price: int = Field(0, ge=0, le=10**10)
    approximate: bool = False
    sort: Literal['highest_rated', 'cheapest', 'relevance'] = 'relevance'

    def keywords(self):
        return ' '.join(dict.fromkeys(v for v in (self.brand, self.gender, self.color, self.material,
            self.product, self.size, self.specifications, self.priority) if v))

    def link(self):
        args = {'k': self.keywords()}
        if self.max_price:
            args['high-price'] = f'{self.max_price // self.quantity / 100:.2f}'
        if self.min_price:
            args['low-price'] = f'{self.min_price / self.quantity / 100:.2f}'
        if self.sort != 'relevance':
            args['s'] = 'review-rank' if self.sort == 'highest_rated' else 'price-asc-rank'
        return f'https://{MARKET}/s?' + urlencode(args)


def configured():
    return (os.getenv('AMAZON_CREATORS_CREDENTIAL_VERSION') in TOKEN_HOST and
            os.getenv('AMAZON_MARKETPLACE', MARKET) == MARKET and
            all(os.getenv('AMAZON_' + k, '').strip() for k in
                ['CREATORS_CREDENTIAL_ID', 'CREATORS_CREDENTIAL_SECRET', 'PARTNER_TAG']))


def product_id(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc.lower() not in (MARKET, 'amazon.in', 'm.amazon.in'):
            return None
        match = re.fullmatch(r'/(?:[^/]+/)?(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:/.*)?', parsed.path, re.I)
        return match[1].upper() if match else None
    except ValueError:
        return None


def paise(value):
    return int((Decimal(str(value)) * 100).to_integral_exact())


def norm(value):
    return ' '.join(re.sub(r'[^\w\u0900-\u097f]', ' ', value.casefold()).split())


def contains(text, value):
    return (' ' + norm(value) + ' ') in (' ' + norm(text) + ' ')


def product(item, filters=None):
    asin, url = item.get('asin'), item.get('detailPageURL', '')
    info = item.get('itemInfo') or {}
    name = (info.get('title') or {}).get('displayValue')
    if not asin or not name or product_id(url) != asin:
        return None
    image = ((((item.get('images') or {}).get('primary') or {}).get('medium') or {}).get('url') or '')
    if not re.match(r'https://(?:m\.media-amazon\.com|images(?:-eu)?\.ssl-images-amazon\.com)/', image):
        image = ''
    brand = (((info.get('byLineInfo') or {}).get('brand') or {}).get('displayValue') or '')
    features = [v for v in (info.get('features') or {}).get('displayValues', []) if isinstance(v, str)]
    specs = {}
    for area in ('productInfo', 'technicalInfo', 'manufactureInfo'):
        for key, field in (info.get(area) or {}).items():
            if isinstance(field, dict) and isinstance(field.get('displayValue'), (str, int, float)):
                specs[key] = str(field['displayValue'])
    for attr in item.get('variationAttributes') or []:
        if attr.get('name') in ('size_name', 'color_name'):
            specs[attr['name'].split('_')[0]] = attr.get('value', '')
    listings = (item.get('offersV2') or {}).get('listings') or []
    offer = next((v for v in listings if v.get('isBuyBoxWinner')), listings[0] if listings else {})
    price = offer.get('price') or {}
    money = price.get('money') or {}
    basis = (price.get('savingBasis') or {}).get('money') or {}
    cost = paise(money['amount']) if money.get('currency') == 'INR' and money.get('amount') else None
    original = paise(basis['amount']) if basis.get('currency') == 'INR' and basis.get('amount') else None
    availability = offer.get('availability') or {}
    reviews = item.get('customerReviews') or {}
    rating = reviews.get('starRating')
    if isinstance(rating, dict):
        rating = rating.get('value')
    if filters:
        f = filters
        if not cost or cost <= 0 or availability.get('type') in ('OUT_OF_STOCK', 'UNAVAILABLE'):
            return None
        total = cost * f.quantity
        if total < f.min_price or (f.max_price and total > f.max_price):
            return None
        if availability.get('maxOrderQuantity', f.quantity) < f.quantity or availability.get('minOrderQuantity', 1) > f.quantity:
            return None
        if f.min_rating and (rating is None or float(rating) < f.min_rating):
            return None
        if f.color and norm(specs.get('color', '')) != norm(f.color):
            return None
        sizes = {'small': 's', 'medium': 'm', 'large': 'l', 'extra large': 'xl'}
        size = norm(specs.get('size', ''))
        wanted = norm(f.size)
        if wanted and sizes.get(size, size) != sizes.get(wanted, wanted):
            return None
        if f.brand and not contains(brand or name, f.brand):
            return None
        description = ' '.join([name, *features, *specs.values()])
        if any(v and not contains(description, v) for v in (f.gender, f.material, *f.specifications.split())):
            return None
    return dict(asin=asin, url=url, image=image, name=name, brand=brand, price=cost,
                original=original, discount=(price.get('savings') or {}).get('percentage'),
                availability=availability.get('message') or availability.get('type'),
                rating=rating, ratings=reviews.get('count'), features=features, specs=specs)


class Unavailable(Exception):
    pass


class Catalog:
    def __init__(self, guard):
        self.guard = guard

    async def request(self, operation, **fields):
        global _token, _next_call
        if not configured():
            raise Unavailable()
        version = os.environ['AMAZON_CREATORS_CREDENTIAL_VERSION']
        client = os.environ['AMAZON_CREATORS_CREDENTIAL_ID']
        async with _lock, httpx.AsyncClient(timeout=10) as http:
            for attempt in range(2):
                self.guard()
                if not _token or _token[:2] != (client, version) or _token[2] <= time.monotonic():
                    auth = await http.post('https://' + TOKEN_HOST[version] + '/auth/o2/token', json={
                        'grant_type': 'client_credentials', 'scope': 'creatorsapi::default',
                        'client_id': client, 'client_secret': os.environ['AMAZON_CREATORS_CREDENTIAL_SECRET']})
                    auth.raise_for_status()
                    data = auth.json()
                    _token = (client, version, time.monotonic() + int(data['expires_in']) - 60, data['access_token'])
                delay = _next_call - time.monotonic()
                if delay > 2:
                    raise Unavailable()
                if delay > 0:
                    await asyncio.sleep(delay)
                self.guard()
                _next_call = time.monotonic() + 1.05
                response = await http.post('https://creatorsapi.amazon/catalog/v1/' + operation,
                    headers={'Authorization': 'Bearer ' + _token[3], 'x-marketplace': MARKET},
                    json={'marketplace': MARKET, 'partnerTag': os.environ['AMAZON_PARTNER_TAG'], **fields})
                if response.status_code == 401 and not attempt:
                    _token = None
                    continue
                if response.status_code == 429:
                    retry = response.headers.get('retry-after', '')
                    _next_call = time.monotonic() + (int(retry) if retry.isdecimal() else 30)
                response.raise_for_status()
                return response.json()

    async def items(self, operation, key, filters=None, **fields):
        data = await self.request(operation, resources=RESOURCES, **fields)
        if key not in data and data.get('errors'):
            if all(e.get('code') in ('NoResults', 'ItemsNotAccessible', 'ItemNotAccessible') for e in data['errors']):
                return []
            raise Unavailable()
        result = []
        for item in (data.get(key) or {}).get('items', []):
            try:
                p = product(item, filters)
            except (KeyError, AttributeError, ValueError, InvalidOperation, TypeError):
                continue
            if p and p['asin'] not in {v['asin'] for v in result}:
                result.append(p)
        return result

    async def search(self, f):
        args = dict(keywords=f.keywords(), itemCount=10, searchIndex='All')
        if f.max_price:
            args['maxPrice'] = f.max_price // f.quantity
        if f.min_price:
            args['minPrice'] = (f.min_price + f.quantity - 1) // f.quantity
        if f.brand:
            args['brand'] = f.brand
        if f.min_rating >= 1:
            args['minReviewsRating'] = min(4, int(f.min_rating))
        if f.sort in SORTS:
            args['sortBy'] = SORTS[f.sort]
        return (await self.items('searchItems', 'searchResult', f, **args))[:5]

    async def details(self, ids):
        if not 1 <= len(ids) <= 10 or not all(ASIN.fullmatch(i) for i in ids):
            raise ValueError()
        result = await self.items('getItems', 'itemsResult', itemIds=ids)
        by_id = {v['asin']: v for v in result}
        return [by_id[i] for i in ids if i in by_id]

    async def variations(self, asin, filters):
        if not ASIN.fullmatch(asin):
            raise ValueError()
        return (await self.items('getVariations', 'variationsResult', filters, asin=asin, variationCount=10))[:5]

    async def browse_nodes(self, ids):
        if not 1 <= len(ids) <= 10 or not all(re.fullmatch(r'\d{1,20}', i) for i in ids):
            raise ValueError()
        return await self.request('getBrowseNodes', browseNodeIds=ids, resources=['BrowseNodes.Ancestor'])
