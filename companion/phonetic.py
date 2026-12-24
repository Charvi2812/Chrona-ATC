"""Independent offline phoneme search. Inputs and recognized labels never leave this thread."""
from pathlib import Path
import numpy as np


class Phonetic:
    def __init__(self, threshold=.18):
        from pocketsphinx import Decoder
        root = Path(__file__).parent
        self.engine = Decoder(lm=None, dict=str(root/'wake.dict'), kws=str(root/'wake.list'),
                              kws_threshold=10**(-min(45,max(7,35*.25/threshold))),
                              samprate=16000, loglevel='ERROR', kws_delay=5)
        self.reset()

    def reset(self):
        if hasattr(self,'frames'):
            self.engine.end_utt()
        self.engine.start_utt()
        self.frames = 0

    def feed(self, frame):
        self.engine.process_raw((np.clip(frame,-1.,1.)*32767).astype('<i2').tobytes(),False,False)
        self.frames += len(frame)
        if self.frames>16000*40 and np.max(np.abs(frame))<.02:
            self.reset()
            return
        hyp = self.engine.hyp()
        if hyp is not None:
            text = hyp.hypstr.lower()
            if 'chrona' in text:
                return 'HEY_CHRONA'
            if 'atc' in text:
                return 'HEY_ATC'


def wake_label(text):
    import re
    # Require whole spoken tokens. In particular, 'watch', 'match' and
    # 'catch' must never count as the initials ATC.
    words = re.sub('[^a-z0-9]+',' ',text.casefold()).strip()
    if re.search(r'\b(?:hey |hi |hay |he )?(?:chrona|krona|crona|kruna|krohna)\b',words):
        return 'HEY_CHRONA'
    if re.search(r'\b(?:(?:hey|hi|hay|he|here|a) )?(?:a ?t ?c|hatc|aatc)\b|\bhey htc\b',words):
        return 'HEY_ATC'


def verify(model, samples):
    """Only a phonetic hit can request this short, local wake check."""
    import re
    words,_=model.transcribe(samples,language='en',beam_size=1,without_timestamps=True,
            condition_on_previous_text=False,max_new_tokens=14)
    text=' '.join(s.text for s in words).lower()
    label=wake_label(text)
    if label:
        return label
    phrase=re.sub('[^a-z0-9]','',text)
    if not phrase.startswith(('hey','hay','hi','he','ay','aa','takea')):
        return None
    if re.search(r'corona|heyeighty|hey80|heysiri|heytony|heyeddie|heyad$|heykrishna|watch|match|catch',phrase):
        return None
    # A second, vocabulary-biased decode is useful for proper nouns. Never
    # accept it in place of an explicit similar-sounding negative above.
    if not phrase or 'baby' in phrase or 'eight' in phrase or phrase in ('a','heylee'):
        return None
    words,_=model.transcribe(samples,language='en',beam_size=1,without_timestamps=True,
            condition_on_previous_text=False,initial_prompt='Chrona, ATC.',max_new_tokens=12)
    return wake_label(' '.join(s.text for s in words))
