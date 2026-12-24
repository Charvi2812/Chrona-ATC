"""Inert Markdown and opt-in navigation. Never load document resources from chat."""
import os
import re
from urllib.parse import urlsplit

import httpx
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QTextDocument, QImage, QTextImageFormat
from PySide6.QtWidgets import QTextBrowser

IMAGES = {'m.media-amazon.com','images.ssl-images-amazon.com','images-eu.ssl-images-amazon.com'}
TOOLS = {'chat','image','resume','email','gmail','youtube','addons','profile','settings','agents','attach'}


def public_link(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
        return (parts.scheme=='https' and parts.netloc.casefold()==host and
                bool(re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,24}',host))
                and not re.search(r'spotify|spoti\.fi|localhost|\.(?:local|internal|test)$',host)
                and len(url)<=2048 and not re.search(r'[\s\\\x00-\x1f]',url))
    except ValueError:
        return False


def open_chat(chat,target):
    if not re.fullmatch(r'[a-f0-9]{24}',chat) or target not in TOOLS:
        return
    url = os.getenv('CHRONA_WEB_ORIGIN','http://localhost:3000').rstrip('/')
    if url not in ('http://localhost:3000','http://127.0.0.1:3000') and not (
            public_link(url) and not any(urlsplit(url)[2:])):
        return
    os.startfile(url+'/#assistant/'+chat+'/'+target)


def cell(value):
    if isinstance(value,list):
        value = ', '.join(map(str,value))
    return re.sub(r'[\r\n|<>!\[\]]',' ',str(value or '—'))[:650]


def structured(text, task):
    lines = [text]
    images = []
    def link(name,url):
        if url and public_link(url):
            lines.append(f'[{cell(name)}](<{url}>)')
    link('View results on Amazon',task.get('url'))
    for url in task.get('links',[]):
        link('View on Amazon',url)
    reviews = task.get('webComparison') or {}
    products = reviews.get('products') or task.get('products') or []
    if len(products)==2:
        a,b = products
        rows = ['| Specification | '+cell(a.get('name'))+' | '+cell(b.get('name'))+' |','|---|---|---|']
        for key in ('brand','price','rating','features','reviewSummary','strengths','weaknesses'):
            if a.get(key) or b.get(key):
                rows.append(f'| {key.replace("reviewSummary","Reviews").title()} | {cell(a.get(key))} | {cell(b.get(key))} |')
        lines.append('\n'.join(rows))
    for i,p in enumerate(products[:10],1):
        if len(products)!=2:
            lines.append('### '+cell(p.get('name')))
            lines.append(' · '.join(cell(p[k]) for k in ('brand','price','rating','features') if p.get(k)))
        link('View product '+str(i),p.get('url'))
        for source in p.get('sources',[])[:3]:
            link(str(i)+' · '+source.get('title','Source'),source.get('url'))
        url = p.get('image')
        if url and public_link(url) and urlsplit(url).hostname in IMAGES:
            images.append(url)
    if reviews.get('verdict'):
        lines.append('**Recommendation**  '+cell(reviews['verdict']))
    return '\n\n'.join(lines), images[:4]


def thumbnails(urls, turn, emit):
    with httpx.Client(timeout=4,trust_env=False,follow_redirects=False) as client:
        for url in urls:
            if turn.stopped.is_set():
                return
            if not public_link(url) or urlsplit(url).hostname not in IMAGES:
                continue
            try:
                with client.stream('GET',url) as res:
                    if res.status_code!=200 or res.headers.get('content-type','').split(';')[0] not in ('image/jpeg','image/png','image/webp'):
                        continue
                    body = bytearray()
                    for chunk in res.iter_bytes(16384):
                        body.extend(chunk)
                        if len(body)>750000 or turn.stopped.is_set():
                            break
                    else:
                        emit('thumbnail',turn,bytes(body))
            except httpx.HTTPError:
                continue


class Reader(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.anchorClicked.connect(self.follow)

    def loadResource(self,kind,url):
        return QImage()

    def follow(self,url):
        value = url.toString(QUrl.FullyEncoded)
        if public_link(value):
            try:
                os.startfile(value)
            except OSError:
                pass

    def render(self,text):
        # Embedded images in generated text never become resources.
        doc = self.document()
        features = QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML
        doc.setMarkdown(text.replace('![','['),features)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def thumbnail(self,raw):
        image = QImage.fromData(raw)
        if image.isNull():
            return
        image = image.scaled(78,78,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        key = 'chronaproduct:'+str(image.cacheKey())
        self.document().addResource(QTextDocument.ImageResource,QUrl(key),image)
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        fmt = QTextImageFormat()
        fmt.setName(key)
        cursor.insertImage(fmt)
