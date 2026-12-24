"""Interruptible, offline Windows speech on one COM apartment."""
import queue
import re
import threading


def spoken(text):
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)',r'\1',text)
    text = re.sub(r'https?://\S+|[*#|]+',' ',text)
    # Avoid speaking our own activation phrases into an open microphone.
    text = re.sub(r'\bhey[,\s]+(?=chron[aao]|a\.?\s*t\.?\s*c)', '', text, flags=re.I)
    return ' '.join(text.split())[:16000]


class Speaker(threading.Thread):
    def __init__(self,emit):
        super().__init__(daemon=True)
        self.requests=queue.Queue()
        self.emit=emit
        self.start()

    def say(self,turn,text):
        self.requests.put((turn,spoken(text)))

    def stop_voice(self):
        self.requests.put((None,''))

    def shutdown(self):
        self.requests.put(None)
        self.join(.7)

    def run(self):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        voice=None
        active=None
        try:
            while True:
                try:
                    command=self.requests.get(timeout=.08 if active else None)
                    while not self.requests.empty():
                        command=self.requests.get_nowait()
                except queue.Empty:
                    if voice and voice.WaitUntilDone(0):
                        self.emit('spoken',active,True)
                        active=None
                    continue
                if voice:
                    voice.Speak('',19)  # async, purge, literal text
                if command is None:
                    return
                active,text=command
                if active and text:
                    try:
                        if voice is None:
                            voice=win32com.client.Dispatch('SAPI.SpVoice')
                            voice.Rate=1
                            default=voice.Voice
                        # Roman Hinglish is best read by an Indian English voice.
                        voice.Voice=default
                        for wanted in (('4009','439') if getattr(active,'language','')=='hinglish' else ('4009','409')):
                            candidates=voice.GetVoices('Language='+wanted)
                            if candidates.Count:
                                voice.Voice=candidates.Item(0)
                                break
                        voice.Speak(text,19)
                    except Exception:
                        self.emit('spoken',active,False)
                        active=voice=None
        finally:
            voice=None
            pythoncom.CoUninitialize()
