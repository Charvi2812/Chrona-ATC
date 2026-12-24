"""Four local shortcut-style trials. No network, persistence or app launch."""
import json
import sys
import re
import time
from queue import SimpleQueue
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QApplication,QLabel
from audio import Audio
from core import Turn,route
from models import HOME
from dialogue import language,normal
from windows_apps import GROUPS,key

LINES=('Aur bhai kaisa hai?', 'Explain artificial intelligence in simple words.',
       'Open VS Code', 'Open Spotify')


def match(index,text):
    line=re.sub(r'[,?.!।]','',normal(text))
    cmd,app=route(text)
    if index==0:
        return (language(text)=='hinglish' and bool(re.search('bhai|भाई',line))
                and bool(re.search('kaisa|kaise|kesa|kese|कैस',line)))
    if index==1:
        return language(text)=='english' and all(w in line for w in ['explain','artificial intelligence','simple words'])
    return cmd=='app' and GROUPS.get(key(app))==('visualstudiocode' if index==2 else 'spotify')


def compare(model,pcm,turn,wake,language_hint):
    """Compare independent local decodes without printing the recognized words."""
    from transcription import transcribe,prepare,VOCAB
    answer=transcribe(model,pcm,turn,wake,language_hint)
    data,_=prepare(pcm)
    if data is None:
        return ''
    def measure(name,text,prob=None):
        words=normal(text)
        # Compare semantic slots to the guided prompt for diagnostics only.
        scores=[bool(re.search(pattern,words)) for pattern in (
            r'\b(?:aur|or|aurr|our)\b|और|ओर|اور',
            r'\b(?:bhai|bhay|bhaai|bhayi|bai)\b|भाई|भाइ|भाई|بھائی',
            r'\b(?:kaisa|kesa|kase|kaesa|kaise|kese|kaisaa|kaysa)\b|कैस|केस|کیس',
            r'\b(?:hai|h|hein|he|ho|hey)\b|है|हे|हो|ہے')]
        print(name,'slot scores',list(map(int,scores)),'confidence',prob,flush=True)
    measure('production',answer)
    for i,(lang,prompt) in enumerate([
        ('hi','यह बातचीत हिन्दी और English में है।'),
        ('hi','Hindi aur English. Hinglish mein baat karte hain.'),
        ('en','English and Hinglish. Aap, bhai, mujhe, samjha, haan, achha.'),
        (None,None),
        ('hi',None),
    ]):
        if turn.stopped.is_set():
            return ''
        segments,_=model.transcribe(data,task='transcribe',language=lang,beam_size=5,temperature=0,
                        initial_prompt=prompt,vad_filter=False,condition_on_previous_text=False)
        segments=list(segments)
        text=' '.join(s.text for s in segments)
        measure('alternative '+str(i+1),text,round(max((s.avg_logprob for s in segments),default=-10.),3))
    return answer


def main():
    single='--greeting' in sys.argv
    lines=LINES[:1] if single else LINES
    if single:
        import audio
        audio.transcribe=compare
    app=QApplication([])
    window=QLabel('Preparing local speech test…')
    window.setWindowFlags(Qt.WindowStaysOnTopHint|Qt.Tool)
    window.setWindowTitle('Chrona · local transcription test')
    window.setTextFormat(Qt.PlainText)
    window.setFixedSize(640,245)
    window.setWordWrap(True)
    window.setStyleSheet('QLabel{padding:25px;background:#151c29;color:white;font:19px Segoe UI}')
    window.show()
    config=json.loads((HOME/'preferences.json').read_text(encoding='utf8'))
    config.update(timeout=6,maxSeconds=7)
    inbox=SimpleQueue()
    local=Audio(lambda *args:inbox.put(args))
    config['language']=None
    local.configure(True,False,config)
    stage='load'
    when=time.monotonic()
    turn=None
    index=0
    passed=0

    def tick():
        nonlocal when,stage,turn,index,passed
        now=time.monotonic()
        age=now-when
        while not inbox.empty():
            kind,ref,data=inbox.get()
            if kind=='status' or not turn or ref is not turn:
                continue
            if kind=='processing':
                stage='decode'
                when=now
                window.setText('Comparing local transcriptions…   Mic closed.' if single else 'Checking locally…   Mic closed.')
            elif kind in ('cancel','text','error'):
                text=data if kind=='text' else ''
                ok=match(index,text) and not getattr(turn,'unclear',False)
                passed+=int(ok)
                print('Trial',index+1,'match',ok,'speech',bool(text),'lang',language(text) if text else '-',
                      'uncertain',getattr(turn,'unclear',False),'peak',round(local.raw_peak,5),flush=True)
                local.raw_peak=0.
                window.setText(('Matched' if ok else 'Missed')+'   ·   '+str(index+1)+f'/{len(lines)}\n\n'+(text or 'No clear speech detected.'))
                stage='review'
                when=now
                turn=None
                return
        if stage=='load':
            if 'CPU' in local.notice.get('speech',''):
                stage='wait'
                when=now
            elif age>45 or 'Install' in local.notice.get('speech',''):
                print('Model load failed')
                app.quit()
        elif stage=='wait':
            countdown=(8 if index==0 else 3)-int(age)
            window.setText(f'Local test {index+1}/{len(lines)}    ·    Speak in {countdown}s\n\n{LINES[index]}\n\nNo wake word. No recording saved or shared.')
            if countdown<=0:
                turn=Turn()
                local.begin(turn)
                stage='listen'
                when=now
        elif stage=='listen':
            if local.notice.get('mic','').startswith('Open'):
                window.setText(f'Speak now   ·   {index+1}/{len(lines)}\n\n{LINES[index]}\n\nMic level {local.level:.3f}')
            if age>11:
                inbox.put(('error',turn,None))
        elif stage=='review' and age>2.6:
            index+=1
            when=now
            if index==len(lines):
                stage='done'
                window.setText(f'{passed}/{len(lines)} matched. Mic closed.\nNo commands executed.')
            else:
                stage='wait'
        elif stage=='decode' and age>(115 if single else 35):
            inbox.put(('error',turn,None))
        elif stage=='done' and age>3:
            app.quit()

    timer=QTimer(interval=100)
    timer.timeout.connect(tick)
    timer.start()
    try:
        app.exec()
    finally:
        local.configure(False,False,{})
        local.shutdown()


if __name__=='__main__':
    main()
