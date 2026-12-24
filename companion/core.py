"""Local decisions only. No command is ever parsed from a network response."""
from dataclasses import dataclass, field
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import unicodedata
from urllib.parse import urlencode
import uuid
from models import HOME
from windows_apps import request as app_request, key as app_key, GROUPS


@dataclass
class Turn:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    stopped: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    used: bool = False

    def cancel(self):
        self.stopped.set()

    def once(self, call):
        with self.lock:
            if self.used or self.stopped.is_set():
                return False
            self.used = True
        if self.stopped.is_set():
            return False
        call()
        return True


def trim(text, wake):
    if wake:
        text = re.sub(r"^\s*(?:(?:hey|hay|hear|he|pay|ay|hei|h[a-z]{1,6}(?=,\s*(?:chron[ao]|krona|crona))|हे|है)[,\s]*)?(?:chron[ao]|kronah?|crona|cro na|kruna|ha(?:c|ch|k)rona|hey(?:c|ch|k)rona|क्रोना|क्रोणा|a[.\s-]*t[.\s-]*c|ए[.\s-]*टी[.\s-]*सी|एटीसी|eight c|t c|hac|hatc|htc|a[. -]*a[. -]*t[. -]*c)(?=\W|$)[\s,!.:।-]*", "", text, count=1, flags=re.I)
    return text.strip()


def route(text):
    text = ' '.join(unicodedata.normalize('NFKC',text).split()).strip(' .!।')
    s = text.casefold().replace('’',"'")
    name=app_request(text)
    if name=='notepad':
        return 'notepad',''
    if (name and GROUPS.get(app_key(name))=='spotify') or re.search(r's[\W_]*p[\W_]*o[\W_]*t[\W_]*i[\W_]*f[\W_]*y|spotify|spot[iy]fy|स्पॉटिफ|स्पोटिफ|spoti\.fi',s):
        return 'note','Spotify controls are available through the manual Spotify add-on.'
    if re.fullmatch(r'(?:please )?(?:cancel|stop|leave it|rehne do|rahne do|रहने दो|रुको|बस)',s):
        return 'stop', ''
    if not s:
        return 'cancel',''
    if name:
        return 'app',name
    if re.search(r'amazon|अमेज|अमेज़|compare|comparison|product|research|weather|news|आज|मौसम|rupees|under [₹\d]|₹|youtube|email|resume|summari[sz]e|screenshot|image|document|budget|shopping|https?://',s):
        return 'question',text
    if re.search(r"\b(?:don'?t|not|never|stop|cancel|no|mat|nahi|nahin)\b|मत |नहीं|नही ", s):
        return 'question',text
    if re.match(r'^(how|what|why|kaise|kya|when|where|explain|who)\b|^(क्या|कैसे|क्यों)',s) or re.search(r'कैसे|समझा|samjha|kaise|[?]$',s):
        return 'question',text
    if re.search(r'(?:https?:|www\.|[/\\;|<>&$\x60]|\b(?:powershell|cmd|bash|script|and then|also open|then run)\b)',s):
        return 'question',text
    s = re.sub(r'^please ', '', s)
    if re.match(r'^search ',s) and not s.startswith(('search google ','search the web for ')):
        return 'question',text
    if re.fullmatch(r'(?:open (?:windows )?no[td]e ?pad|(?:no[td]e ?pad|नोटपैड|नोट पैड),? (?:open karo|kholo|kolo|khol do|खोलो|खोल दो|ओपन करो))', s):
        return 'notepad',''
    match = re.fullmatch(r'(?:search(?: for)? |सर्च करो )(.+)',s) or re.fullmatch(
        r'(.+?)(?: ke (?:baare|bare) (?:mein|me)| के बारे में)? (?:search karo|सर्च करो|खोजो)',s)
    if match and len(match[1]) <= 180:
        return 'search',match[1]
    match = re.fullmatch(r'(?:play|प्ले) (.+?)(?: song| गाना)?',s) or re.fullmatch(
        r'(.+?)(?: gaana| gana| song| गाना)? (?:bajao|chala do|play karo|चलाओ|बजाओ|चला दो|प्ले करो)',s)
    if match:
        return 'music',match[1]
    return 'question',text


def launch(kind, query):
    if kind == 'notepad':
        import win32api
        app = Path(win32api.GetSystemDirectory())/'notepad.exe'
        process = subprocess.Popen([str(app)], shell=False)
        try:
            if process.wait(timeout=.45) != 0:
                raise OSError()
        except subprocess.TimeoutExpired:
            pass
    elif kind == 'search':
        os.startfile('https://www.google.com/search?'+urlencode({'q':query}))
    else:
        raise ValueError('Unsupported action')


def normalize(name):
    from unidecode import unidecode
    name = re.sub(r'[^a-z0-9]', '', unidecode(name).casefold())
    return re.sub(r'([aeiou])\1+',r'\1',name).replace('sh','s').replace('z','j')


def find_music(directory, query, stopped):
    import mutagen
    if not directory:
        return []
    root = Path(directory).resolve(strict=True)
    aliases = HOME/'aliases.json'
    alias = json.loads(aliases.read_text(encoding='utf8')) if aliases.exists() else {}
    wanted = normalize(alias.get(query.casefold(),query))
    if not wanted:
        return []
    matches, similar = [], []
    for path in root.rglob('*'):
        if stopped.is_set():
            return []
        if path.suffix.lower() not in ('.mp3','.wav','.flac','.m4a','.ogg','.opus') or not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            continue
        names = [path.stem, re.sub(r'^\d+[-. ]+', '', path.stem)]
        try:
            tags = mutagen.File(path, easy=True)
            if tags:
                names.extend(tags.get('title',[]))
        except (ValueError, OSError, mutagen.MutagenError):
            pass
        variants = [normalize(n) for n in names]
        if wanted in variants:
            matches.append(path)
        elif len(wanted) >= 5 and any(difflib.SequenceMatcher(None,wanted,n).ratio() >= .85 for n in variants):
            similar.append(path)
    return matches or similar
