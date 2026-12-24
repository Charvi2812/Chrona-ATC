"""Launch an exact installed Windows app. Speech never supplies a path or arguments."""
from dataclasses import dataclass
import difflib
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import unicodedata

# Alias groups match localized speech and Start-menu display names, not executable paths.
ALIASES = {
    'visualstudiocode': ('vscode','vscod','vscodes','we s code','vs coat','वी एस कोड','वीएस कोड','विजुअल स्टूडियो कोड'),
    'spotify': ('spot ify','स्पॉटिफाई','स्पोटिफाई','स्पॉटिफाइ','स्पॉटीफाई','स्पॉटिफ़ाई'),
    'googlechrome': ('chrome','गूगल क्रोम','क्रोम'),
    'microsoftedge': ('edge','एम एस एज','माइक्रोसॉफ्ट एज'),
    'mozillafirefox': ('firefox','फायरफॉक्स'),
    'whatsapp': ('whats app','व्हाट्सएप','व्हाट्सऐप'),
    'word': ('ms word','microsoft word','वर्ड'),
    'excel': ('ms excel','microsoft excel','एक्सेल'),
    'powerpoint': ('ms powerpoint','microsoft powerpoint','पावरपॉइंट'),
    'calculator': ('calc','कैलकुलेटर'),
    'notepad': ('note pad','नोटपैड','नोट पैड'),
    'fileexplorer': ('windows explorer','फाइल एक्सप्लोरर','फ़ाइल एक्सप्लोरर'),
    'windowsterminal': ('terminal','टर्मिनल'),
    'paint': ('ms paint','पेंट'),
    'microsoftteams': ('teams','ms teams'),
    'discord': ('डिस्कॉर्ड',),
    'zoomworkplace': ('zoom','zoom meetings'),
    'telegramdesktop': ('telegram','टेलीग्राम'),
    'photos': ('microsoft photos','windows photos'),
    'adobeacrobat': ('adobe reader','acrobat reader'),
}


def key(name):
    return re.sub(r'[\s.\-®™()]','',unicodedata.normalize('NFKC',name).casefold())


GROUPS={key(a):key(k) for k,aliases in ALIASES.items() for a in (*aliases,k)}
EXCLUDE=re.compile(r'(?i)\b(uninstall|remove|reset|repair|install|setup|shutdown|restart|log off|sign out|cleanup|format|recovery|update|upgrade|disable|delete|erase|admin|administrator|elevated)\b')
BAD_EXE={'rundll32','regsvr32','wscript','cscript','mshta','msiexec','shutdown','powershell_ise','uninstall','setup'}
UWP=re.compile(r'[\w.-]+_[a-zA-Z0-9]{13}![\w.-]+')
RESERVED={'settings','profile','agents','addons','gmailsettings','chrona','chronaatc','chat','myprofile'}
# No chained commands, quoted material, negation, protocols, filenames or flags.
UNSAFE=re.compile(r"\b(?:and|then|also|or|but|with|using|as|from|do not|not|don.t|never|stop|cancel|no|mat|nahi|nahin|nhi|aur|phir|bina|how|why|what|which|can|should|play|run|send|search|download|url|file named)\b|मत |नहीं|नही |और |फिर |चलाओ|बजाओ|[?!:;\\/<>'\x22|$%=&@\x60]|\.\.|--|\.[a-z][a-z0-9]{1,}\b",re.I)


def request(text):
    s=' '.join(unicodedata.normalize('NFKC',text).lower().split()).strip(' .!।')
    # Spoken initials (e.g. V.S. Code) frequently arrive punctuated.
    s=re.sub(r'\b([a-z])\.(?=\s*[a-z]\.|\s)',r'\1 ',s)
    s=re.sub(r'\b([a-z])\.(?=[a-z]{2,}\b)',r'\1 ',s)
    if UNSAFE.search(s) or EXCLUDE.search(s):
        return ''
    s=re.sub(r'^(?:(?:please|bhai|bro|yaar|भाई|प्लीज|ज़रा|zara|mere liye)[ ,]+)+','',s)
    s=re.sub(r'[, ]+(?:please|bhai|yaar|भाई)$','',s)
    match=re.fullmatch(r'(?:open|launch|start|ओपन|खोलो|लॉन्च)\s+(?:the )?(.+?)(?: app| application| ऐप)?',s)
    if not match:
        match=re.fullmatch(r'(.+?)(?: app| application| ऐप)?(?: ko| को)?[, ]+(?:kholo|khol ?(?:do|de|na)|open (?:karo|kar ?(?:do|de))|launch karo|खोलो|खोल (?:दो|दे)|ओपन (?:करो|कर दो|कर दे))',s)
    if not match:
        return ''
    name=match[1].strip(' ,')
    if key(name) in RESERVED or not re.fullmatch(r'[\w\u0900-\u097f][\w \u0900-\u097f+()#.-]{0,72}',name):
        return ''
    if key(name) in ('notepad','windowsnotepad','nodepad','नोटपैड'):
        return 'notepad'
    return name


@dataclass(frozen=True)
class Application:
    name:str
    exe:str=''
    package:str=''


def eligible_exe(target):
    if not isinstance(target,str) or not re.fullmatch(r'[A-Za-z]:\\[^:"\r\n]+\.exe',target,re.I):
        return False
    path=Path(target)
    if '..' in path.parts or path.stem.lower() in BAD_EXE or EXCLUDE.search(path.stem):
        return False
    if any(p.casefold() in ('temp','tmp','downloads','$recycle.bin') for p in path.parts):
        return False
    import win32file
    return win32file.GetDriveType(path.anchor)==win32file.DRIVE_FIXED and path.is_file()


def installed():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    found=[]
    try:
        root=win32com.client.Dispatch('Shell.Application').NameSpace('shell:AppsFolder')
        for item in root.Items():
            try:
                # Some Win32 entries use a filename for their display name.
                # Never accept an extension/path as a spoken launch target.
                name=re.sub(r'(?i)\.exe$','',str(item.Name).strip()).replace('®','').strip()
                if not name or len(name)>95 or EXCLUDE.search(name):
                    continue
                identity=str(item.Path)
                if UWP.fullmatch(identity):
                    found.append(Application(name,package=identity))
                    continue
                target=item.ExtendedProperty('System.Link.TargetParsingPath') or identity
                if eligible_exe(target):
                    found.append(Application(name,exe=target))
            except (OSError,ValueError,pythoncom.com_error):
                continue
        # Explorer is a shell component and can be absent from AppsFolder.
        import win32api
        explorer=str(Path(win32api.GetWindowsDirectory())/'explorer.exe')
        if eligible_exe(explorer) and not any(key(a.name)=='fileexplorer' for a in found):
            found.append(Application('File Explorer',exe=explorer))
        return tuple(dict.fromkeys(found))
    finally:
        pythoncom.CoUninitialize()


def resolve(name, apps):
    want=key(name)
    if not want or want in RESERVED or GROUPS.get(want)=='spotify':
        return []
    direct=[a for a in apps if key(a.name)==want]
    matches=direct or [a for a in apps if GROUPS.get(key(a.name),key(a.name))==GROUPS.get(want,want)]
    return list({(a.exe.casefold(),a.package.casefold()):a for a in matches}.values())


def suggestions(name,apps):
    names={key(a.name):a.name for a in apps}
    q=key(name)
    near=[k for k in names if len(q)>2 and k.startswith(q)]
    near+=difflib.get_close_matches(q,names,n=3,cutoff=.76)
    return [names[k] for k in dict.fromkeys(near)][:3]


class Catalog:
    def __init__(self):
        self.apps=()
        self.updated=0
        self.lock=threading.Lock()

    def refresh(self):
        with self.lock:
            if self.apps and time.monotonic()-self.updated<120:
                return
            try:
                self.apps=installed()
                self.updated=time.monotonic()
            except Exception:
                self.apps=()

    def bare(self,text):
        # Only a whole, unambiguous app name. Common words stay conversational.
        text=text.strip(' .!।')
        if (not re.fullmatch(r'[\w \u0900-\u097f+()-]{2,70}',text) or UNSAFE.search(text)
                or key(text) in {'word','photos','edge','paint','clock','mail','news','weather','camera','help','maps','store','calendar','music','phone','terminal','teams','start','search','yes','no','settings','files','chat','people','tips','feedbackhub','code'}):
            return ''
        return text if len(resolve(text,self.apps))==1 else ''


def launch(app):
    if 'spotify' in (app.name+' '+app.exe+' '+app.package).casefold():
        raise ValueError('Use the manual Spotify add-on')
    if app.package and UWP.fullmatch(app.package):
        os.startfile('shell:AppsFolder\\'+app.package)
    elif eligible_exe(app.exe):
        env=os.environ.copy()
        env.pop('ELECTRON_RUN_AS_NODE',None)
        subprocess.Popen([app.exe],shell=False,cwd=str(Path(app.exe).parent),env=env)
    else:
        raise ValueError('Unavailable application')
