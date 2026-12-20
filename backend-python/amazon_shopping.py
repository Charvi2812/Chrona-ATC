"""Conversation-scoped Amazon tools for the existing /api/chat handler."""
import os
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError

from amazon_auth import LinkError, rate_limit, status_for, verify
from amazon_catalog import Catalog, Filters, Unavailable, configured, contains
from amazon_intent import parse

CONNECT = 'Connect your Amazon account to start searching for products directly through Chrona.'
DISABLED = 'Amazon Shopping is currently disabled. Enable it to continue shopping through Chrona.'
MANUAL = ('Give both product names and at least two matching specs for each. For example: '
          '“Compare A: HP Victus RTX 4050; i5 13th gen, 16 GB RAM, 512 GB SSD, 144 Hz, ₹90000 | '
          'B: HP Victus RTX 3050; i5 12th gen, 8 GB RAM, 512 GB SSD, 144 Hz, ₹75000”.')
TOOLS = {'search': 'amazon_search_products', 'refine': 'amazon_refine_search', 'details': 'amazon_get_product_details',
         'link': 'amazon_get_product_link', 'variations': 'amazon_get_variations', 'compare': 'amazon_compare_products',
         'manual': 'amazon_compare_products'}


def response(kind, reply, **fields):
    return {'intent': 'amazon', 'model': 'Amazon Shopping', 'reply': reply,
            'taskResult': {'type': 'amazon_' + kind, **fields}}


def restore_cards(doc):
    turns = {t['id']: t for t in doc.get('shopping', {}).get('turns', [])}
    messages = doc.get('messages', [])
    for m in messages:
        if m.get('role') != 'assistant' or not m.get('amazon'):
            continue
        ref = m['amazon']
        if ref in ('connect', 'enable', 'setup'):
            m['taskResult'] = {'type': 'amazon_connection_required', 'action': ref}
        elif ref in turns:
            turn = turns[ref]
            task = {'type': 'amazon_history', 'ids': turn['ids'], 'requestId': ref}
            if turn['filters']:
                task['url'] = Filters(**turn['filters']).link()
            m['taskResult'] = task
    return messages


def required(user):
    status = status_for(user)
    if not status['configured']:
        return response('connection_required', 'Configuration Required. Set up Login with Amazon on the Chrona server first.', action='setup')
    if status['expired']:
        return response('connection_required', 'Your Amazon authorization has expired. Please reconnect.', action='connect')
    if not status['connected']:
        return response('connection_required', CONNECT, action='connect')
    if not status['enabled']:
        return response('connection_required', DISABLED, action='enable')
    return None


def differences(names, text, recommend=True):
    recommendation = ''
    gaming = bool(re.search(r'gaming|games?', text, re.I))
    gaming_pick = None
    for unit, pattern, prefer_low in [
        ('price', r'₹\s*(\d+(?:\.\d+)?)', True),
        ('battery life', r'(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h\b)', False),
        ('RAM', r'(\d+)\s*gb\s*ram', False),
        ('storage', r'(\d+)\s*(?:gb|tb)\s*(?:ssd|storage|nvme)', False),
        ('refresh rate', r'(\d+)\s*hz', False)]:
        pair = [re.findall(pattern, n.replace(',', ''), re.I) for n in names]
        if not all(len(set(v)) == 1 for v in pair) or float(pair[0][0]) == float(pair[1][0]):
            continue
        winner = 1 if (float(pair[0][0]) > float(pair[1][0])) == prefer_low else 0
        recommendation += f' For {unit}, option {winner + 1} has the {"lower" if prefer_low else "higher"} figure ({pair[winner][0]} vs {pair[1-winner][0]}).'
        if unit == 'refresh rate':
            gaming_pick = winner + 1
    if gaming and recommend:
        recommendation += (f' For smoother motion, I’d pick option {gaming_pick} for its higher refresh rate, assuming similar graphics performance.'
                           if gaming_pick else ' I need more performance details to judge gaming suitability.')
    return recommendation


def manual_comparison(names, text):
    sides = []
    for index, n in enumerate(names):
        pieces = [piece.strip() for piece in re.split(r'\s*[;|]\s*', n) if piece.strip()]
        name = pieces[0] if pieces else f'Product {"AB"[index]}'
        if re.match(r'^(?:₹|rs\.?\s*\d|inr\s*\d|\d+\s*(?:gb|tb|mah|hz|hours?|hrs?))', name, re.I):
            name = f'Product {"AB"[index]}'
        features = pieces[1:] or [n]
        sides.append({'name': name[:140], 'features': features, 'pros': [], 'cons': []})
    for label, pattern, prefer_low in [
        ('price', r'₹\s*(\d+(?:\.\d+)?)', True),
        ('battery life', r'(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h\b)', False),
        ('RAM', r'(\d+)\s*gb\s*ram', False),
        ('storage', r'(\d+)\s*(?:gb|tb)\s*(?:storage|ssd)', False),
        ('refresh rate', r'(\d+)\s*hz', False),
    ]:
        values = [re.findall(pattern, n.replace(',', ''), re.I) for n in names]
        if not all(len(set(v)) == 1 for v in values):
            continue
        numbers = [float(v[0]) for v in values]
        if numbers[0] == numbers[1]:
            continue
        winner = 0 if (numbers[0] < numbers[1]) == prefer_low else 1
        loser = 1 - winner
        sides[winner]['pros'].append(f'Better listed {label}: {values[winner][0]} vs {values[loser][0]}.')
        sides[loser]['cons'].append(f'Lower listed {label}: {values[loser][0]} vs {values[winner][0]}.')
    for side in sides:
        side['pros'].extend('Specified: ' + feature[:180] for feature in side['features'][:3])
        if not side['pros']:
            side['pros'].append('No comparable advantage was supplied.')
        if not side['cons']:
            side['cons'].append('No comparable drawback was supplied.')
    recommendation = differences(names, text)
    message = 'Based on the specs you supplied.'
    if recommendation:
        message += recommendation
    else:
        message += ' Add comparable price, RAM, storage, battery or display values for a stronger recommendation.'
    return response('comparison', message, products=sides, manual=True)


def listing_tradeoffs(items):
    for i, item in enumerate(items):
        other = items[1 - i]
        item['pros'], item['cons'] = [], []
        if item.get('price') is not None and other.get('price') is not None and item['price'] != other['price']:
            if item['price'] < other['price']:
                item['pros'].append(f'Lower current price than {other["name"]}.')
            else:
                item['cons'].append(f'Higher current price than {other["name"]}.')
        if item.get('rating') is not None and other.get('rating') is not None and item['rating'] != other['rating']:
            if float(item['rating']) > float(other['rating']):
                item['pros'].append(f'Higher Amazon rating ({item["rating"]} vs {other["rating"]}).')
            else:
                item['cons'].append(f'Lower Amazon rating ({item["rating"]} vs {other["rating"]}).')
        availability = str(item.get('availability') or '').lower()
        if any(word in availability for word in ('out of stock', 'unavailable', 'not available')):
            item['cons'].append('Amazon currently lists this item as unavailable.')
        elif 'in stock' in availability or availability == 'available':
            item['pros'].append('Currently listed as available on Amazon.')
        other_features = {feature.casefold() for feature in other.get('features', [])}
        for feature in item.get('features', [])[:3]:
            if feature.casefold() not in other_features:
                item['pros'].append('Amazon-listed feature: ' + feature[:180])
        if not item['pros']:
            item['pros'].append('No distinct advantage is verified by the available listing data.')
        if not item['cons']:
            item['cons'].append('No distinct drawback is verified by the available listing data.')


def limited(plan, ctx):
    if plan.op in ('search', 'refine', 'variations'):
        f = plan.filters
        ctx.update(filters=f.model_dump(), ids=[], selected=[], focus=None, previous=None, manual=[])
        price = f' with a {"target" if f.approximate else "maximum"} budget of ₹{f.max_price / 100:g}' if f.max_price else ''
        return response('access_limited', f'I’ve prepared an Amazon India search for {f.keywords()}{price}. '
                        'Please verify filters, prices and ratings on Amazon.', url=f.link(), filters=ctx['filters'])
    urls = ['https://www.amazon.in/dp/' + asin for asin in plan.ids]
    urls.extend('https://www.amazon.in/s?' + urlencode({'k': name}) for name in plan.names)
    if plan.op == 'compare':
        return response('access_limited', 'Live comparison is unavailable. ' + MANUAL, links=urls)
    return response('access_limited', 'I can’t verify the live listing. Check this product on Amazon.', links=urls)


async def results(plan, ctx, catalog, text):
    f = plan.filters
    if plan.op == 'manual':
        ctx.update(manual=plan.names, selected=[])
        if configured() and os.getenv('AMAZON_COMPARISON_APPROVED') == '1':
            titles = [re.split(r'\s*[;|]\s*', name, maxsplit=1)[0].strip() for name in plan.names]
            matched = []
            for title in titles:
                hits = await catalog.search(Filters(product=title[:100]))
                query_words = set(re.findall(r'[a-z0-9]+', title.casefold()))
                hit = next((item for item in hits if contains(item['name'], title)), None)
                if not hit and len(query_words) >= 2:
                    hit = max(hits, key=lambda item: len(query_words & set(re.findall(r'[a-z0-9]+', item['name'].casefold()))) /
                              len(query_words), default=None)
                    if hit and len(query_words & set(re.findall(r'[a-z0-9]+', hit['name'].casefold()))) / len(query_words) < 0.6:
                        hit = None
                if not hit:
                    matched = []
                    break
                matched.append(hit['asin'])
            if len(matched) == 2 and matched[0] != matched[1]:
                items = await catalog.details(matched)
                if len(items) == 2:
                    for item, supplied in zip(items, plan.names):
                        parts = re.split(r'\s*[;|]\s*', supplied, maxsplit=1)
                        if len(parts) > 1 and parts[1].strip():
                            item['features'] = [*item.get('features', []), 'User-supplied specs: ' + parts[1].strip()[:500]]
                    listing_tradeoffs(items)
                    return response('comparison', 'Compared the supplied specs with the available Amazon listing data.',
                                    products=items, asOf=datetime.now(timezone.utc).isoformat(), category='')
        return manual_comparison(plan.names, text)
    if plan.op == 'clarify':
        return response('clarify', plan.question)
    if plan.op == 'blocked':
        return response('clarify', 'I can find and compare products. Please complete purchases yourself on Amazon.')
    if not configured():
        return limited(plan, ctx)
    stamp = datetime.now(timezone.utc).isoformat()
    if plan.op in ('search', 'refine', 'variations'):
        items = await (catalog.variations(plan.ids[0], f) if plan.op == 'variations' else catalog.search(f))
        ids = [p['asin'] for p in items]
        if items and os.getenv('AMAZON_COMPARISON_APPROVED') == '1':
            for attr, choose, label in [('price', min, 'Lowest Price Among Results'),
                                        ('rating', max, 'Highest Rated Among Results')]:
                if len(items) > 1 and all(isinstance(p[attr], (float, int)) for p in items):
                    best = choose(p[attr] for p in items)
                    if sum(p[attr] == best for p in items) == 1:
                        next(p for p in items if p[attr] == best).setdefault('labels', []).append(label)
        ctx.update(filters=f.model_dump(), ids=ids, selected=[], manual=[], previous=None,
                   focus=ids[0] if len(ids) == 1 else None)
        message = ('Here are matching Amazon India listings.' if items else
                   'I couldn’t verify a match for all your filters. Would you like to change the budget or filters?')
        if f.min_rating or f.sort == 'highest_rated':
            message += ' I requested Amazon’s review filters. Check the current ratings on Amazon.'
        return response('product_results', message, products=items, url=f.link(), filters=ctx['filters'], asOf=stamp)
    if plan.op == 'compare':
        if os.getenv('AMAZON_COMPARISON_APPROVED') != '1':
            return limited(plan, ctx)
        ids = plan.ids.copy()
        for name in plan.names:
            hits = await catalog.search(Filters(product=name[:100]))
            hit = next((p for p in hits if contains(p['name'], name)), None)
            if not hit:
                return response('clarify', 'I couldn’t verify both product names. Please send two Amazon.in product links.')
            ids.append(hit['asin'])
        if len(set(ids)) != 2:
            return response('clarify', 'Please choose two different products.')
        items = await catalog.details(ids)
        if len(items) != 2:
            return response('clarify', 'One listing is unavailable. Please select two current products.')
        listing_tradeoffs(items)
        ctx.update(selected=ids, manual=[])
        budget = ctx.get('filters', {}).get('max_price') if set(ids).issubset(ctx.get('ids', [])) else None
        message = 'Here are the two current listings side by side.'
        if all(p['price'] for p in items) and items[0]['price'] != items[1]['price']:
            cheaper = int(items[1]['price'] < items[0]['price'])
            if budget and items[cheaper]['price'] > budget:
                message += ' Both exceed the saved budget.'
            else:
                message += f' For the lower price, choose option {cheaper + 1}.'
        message += differences([' '.join(p['features']) for p in items], text,
                               not budget or all(p['price'] and p['price'] <= budget for p in items))
        return response('comparison', message, products=items, asOf=stamp,
                        category=ctx.get('filters', {}).get('category', ''))
    items = await catalog.details(plan.ids)
    if not items:
        return response('clarify', 'That listing is unavailable. Would you like to try another?')
    ctx.update(previous=ctx.get('focus'), focus=plan.ids[0])
    return response('product_details', 'Use View on Amazon to open this listing.', products=items, asOf=stamp)


async def shopping_chat(users, conversations, user, conversation_id, request_id, text, master):
    uid = user['_id']
    if not conversation_id:
        return None
    if not ObjectId.is_valid(conversation_id):
        raise HTTPException(404, 'Chat not found.')
    owner = {'_id': ObjectId(conversation_id), 'userId': uid}
    doc = conversations.find_one(owner, {'shopping': 1, 'amazonRequests': 1})
    if doc is None:
        raise HTTPException(404, 'Chat not found.')
    if request_id and request_id in doc.get('amazonRequests', []):
        return response('error', 'This Amazon request has already been processed.')
    link = user.get('amazon') or {}
    ctx = doc.get('shopping', {})
    if ctx.get('generation') != link.get('generation'):
        ctx = {}
    try:
        plan = await parse(text, ctx, master)
    except (ValidationError, ValueError, ArithmeticError):
        return response('clarify', 'Please check the product name, size and budget and try again.')
    if not plan:
        return None
    gate = required(user)
    if gate:
        return gate
    rid = request_id or secrets.token_hex(16)
    if not re.fullmatch('[a-zA-Z0-9_-]{8,80}', rid):
        raise HTTPException(400, 'Invalid shopping request.')
    rate_limit(users, uid, 'chat', 30)
    if not conversations.update_one({**owner, 'amazonRequests': {'$ne': rid},
            '$or': [{'amazonLock': {'$exists': False}}, {'amazonLock.until': {'$lt': time.time()}}]},
            {'$set': {'amazonLock': {'id': rid, 'until': time.time() + 90}},
             '$push': {'amazonRequests': {'$each': [rid], '$slice': -80}}}).matched_count:
        return response('error', 'This request is already processed or another Amazon request is in progress.')
    locked = {**owner, 'amazonLock.id': rid}
    selector = {'_id': uid, 'amazon.generation': link['generation'], 'amazon.enabled': True,
                'amazon.revision': link.get('revision')}

    def guard():
        if not users.count_documents(selector, limit=1) or not conversations.count_documents(locked, limit=1):
            raise LinkError()

    try:
        guard()
        await verify(users, user)
        guard()
        try:
            if not status_for(user)['catalog'] and plan.op in ('search', 'refine', 'variations', 'details', 'link', 'compare'):
                answer = limited(plan, ctx)
            else:
                answer = await results(plan, ctx, Catalog(guard), text)
        except (Unavailable, httpx.HTTPError, KeyError, ValueError, AttributeError, TypeError):
            users.update_one(selector, {'$set': {'amazon.limitedUntil': time.time() + 60}})
            answer = limited(plan, ctx)
        guard()
        ctx['generation'] = link['generation']
        task = answer['taskResult']
        task['tool'] = TOOLS.get(plan.op)
        task['requestId'] = rid
        # Persist user filters and ordered ASINs only. Never persist catalog copy,
        # images, offer data or API responses in the transcript or memory.
        turn = {'id': rid, 'ids': [p['asin'] for p in task.get('products', []) if p.get('asin')],
                'filters': task.get('filters'), 'type': task['type']}
        ctx['turns'] = [*ctx.get('turns', [])[-49:], turn]
        if not conversations.update_one(locked, {'$set': {'shopping': ctx}}).matched_count:
            raise LinkError()
        return answer
    except LinkError:
        return required(users.find_one({'_id': uid}) or {}) or response('error', 'The Amazon connection changed. Please retry.')
    except httpx.HTTPError:
        return response('error', 'I couldn’t verify your Amazon connection. Try again shortly.')
    finally:
        conversations.update_one(locked, {'$unset': {'amazonLock': ''}})
