"""Explicit, single-use desktop replies. No model output can authorize sending."""
import asyncio
import hashlib
import desktop_language
import re
import time

from fastapi import HTTPException
import httpx

LAST = re.compile(r'\blast[\s-]+prompt\b|लास्ट\s+प्रॉम्प्ट',re.I)
YES = re.compile(r'(?:yes(?: please| send(?: it)?)?|haan|han|हाँ|हां|जी हाँ)',re.I)
NO = re.compile(r'no(?: thanks)?|cancel|stop|leave it|rehne do|nahi|नहीं|रहने दो',re.I)
ADDR = re.compile(r'[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',re.I)


def mailbox(text):
    value = text.strip().rstrip('.।').casefold()
    if '\n' in value or '\r' in value:
        return ''
    value = re.sub(r'\s+(?:at the rate|at sign|at|ऐट|एट)\s+','@',value)
    value = re.sub(r'\s+(dot|डॉट)\s+','.',value)
    value = re.sub(r'\s*([@.])\s*',r'\1',value)
    return value if len(value)<=254 and len(value.split('@')[0])<=64 and ADDR.fullmatch(value) else ''


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def connected(user):
    account = user.get('gmail') or {}
    return bool(account.get('refreshToken') and (account.get('email') or '').lower()==user['email'].lower())


def question(stage, user, *, draft='', prefix='', reconnect=False):
    connect = reconnect or not connected(user)
    if stage=='approve':
        prompt = 'Should I send this email? Click the logo and say Yes or No.'
    else:
        prompt = 'Who should receive it? Click the logo and say one email address, or enter it below. I’ll send the approved draft to that address.'
    if desktop_language.current.get()=='hinglish':
        prompt=('Ye email bhej du? Logo par click karke Yes ya No bolo.' if stage=='approve' else
                'Kisko bhejna hai? Logo par click karke ek email address bolo, ya neeche type karo.')
        if connect:
            prompt='Pehle apna Gmail account connect karo. '+prompt
    elif connect:
        prompt = 'Connect Gmail with your Chrona account first. '+prompt
    return dict(text=(draft+'\n\n' if draft else '')+prefix+prompt, mail=stage,
                connect=connect,ask=True,target='gmail' if connect else 'chat')


async def reply(db, device, doc, user, text, ref, turn, valid, deliver):
    # Only an explicit response to this device's exact last displayed draft qualifies.
    normalized=re.sub(r'[,!.?।]+','',text).strip()
    messages=doc.get('messages',[])
    draft=(messages[-1].get('taskResult',{}) if messages else {}).get('email','')
    selector={'_id':device['_id']+':'+ref, 'cid':doc['_id'],'owner':user['_id'],
              'grant':device['grant'],'revision':doc.get('revision',0),
              'expires':{'$gt':time.time()}, 'digest':digest(draft)}
    flow=await asyncio.to_thread(db.assistant_turns.find_one,selector)
    if not flow or not draft or not valid():
        return dict(text='This draft is no longer active. Please request a new draft.')
    stage=flow['stage']
    address=mailbox(text)
    cancel=NO.fullmatch(normalized)
    if not cancel:
        if stage=='approve' and not YES.fullmatch(normalized) and not address:
            return None
        if stage=='recipient' and not address and not re.search(r'@|\s(?:at|dot|एट|डॉट)\s',text,re.I) and not YES.fullmatch(normalized):
            return None
    # Atomic spend prevents replay even with a different turn ID or a second socket.
    used=await asyncio.to_thread(db.assistant_turns.update_one,selector,{'$unset':{'digest':''}})
    if not used.matched_count or not valid():
        return dict(text='This reply has expired. Check Gmail before trying again.')
    if cancel:
        return dict(text='Cancelled. No email was sent.')
    if stage=='approve' and not YES.fullmatch(normalized):
        return question('approve',user,draft=draft)
    if stage=='recipient' and not address:
        return question('recipient',user,prefix='I need one complete address. ')
    if stage=='approve' or not connected(user):
        return question('recipient',user)
    if not await asyncio.to_thread(db.conversations.count_documents,{'_id':doc['_id'],
            'userId':user['_id'],'revision':doc['revision']},limit=1) or not valid():
        return dict(text='The chat changed. Please review a new draft.')
    try:
        sent=await deliver(user,address,draft)
        if sent.get('ok') and sent.get('messageId'):
            return dict(text='Email sent to '+address+'.')
    except HTTPException as error:
        if error.status_code==409 or 'authorization' in str(error.detail).lower():
            return question('recipient',user,reconnect=True,prefix='Gmail access expired. ')
        return dict(text='Gmail did not accept this email. Check your sending permissions before trying again.',connect=True,target='gmail')
    except (httpx.HTTPError,ValueError,TimeoutError):
        pass
    return dict(text='Delivery is uncertain. Check Gmail Sent before retrying. I won’t resend automatically.')


async def arm(db,device,doc,turn,draft,result):
    if result.get('mail'):
        await asyncio.to_thread(db.assistant_turns.update_one,{'_id':device['_id']+':'+turn},
            {'$set':dict(owner=device['owner'],cid=doc['_id'],grant=device['grant'],
                         revision=result['revision'],digest=digest(draft),stage=result['mail'],
                         expires=time.time()+600)})
        result['replyTo']=turn
    return result
