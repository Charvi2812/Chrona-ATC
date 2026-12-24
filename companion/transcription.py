"""Local multilingual transcription. No recordings, requests or action execution."""
from dataclasses import dataclass
import re
import numpy as np
import dialogue
from core import trim, route

RATE=16000
VOCAB='English, Hindi, Hinglish. Bhai, mujhe samjha de. Kya hai? DBMS, Python, SQL, VS Code, PDF.'
HINDI_PROMPT='Hindi aur English. Hinglish mein baat karte hain.'
REMAINDER=re.compile(r'\b(?:chron[aao]|krona|crona|hey atc)\b|क्रोना',re.I)


def prepare(pcm, marker=0):
    """When a real pause separates wake and command, discard the wake utterance.
    Never cut at a detector timestamp alone. Detections can lag continuous speech.
    """
    x=np.asarray(pcm,dtype=np.float32)
    if x.ndim!=1 or len(x)<1600 or not np.isfinite(x).all():
        return None,False
    x=x-float(x.mean())
    blocks=x[:len(x)//320*320].reshape(-1,320)
    rms=np.sqrt(np.mean(blocks*blocks,axis=1))
    peak=float(np.percentile(rms,98))
    if peak<.00025:
        return None,False
    floor=min(peak*.25,max(peak*.055,float(np.percentile(rms,15))*2.2))
    voiced=np.flatnonzero(rms>floor)
    if len(voiced)<5:
        return None,False
    start=max(0,voiced[0]-10)
    cut=False
    if marker:
        anchor=marker/320
        gaps=np.flatnonzero(np.diff(voiced)>=10)
        # Only split a short leading utterance near the keyword. Retain soft onsets.
        choices=[i for i in gaps if i>=8 and len(voiced)-i>=8 and
                 anchor-38<=voiced[i]<=anchor+7 and voiced[i+1]>=anchor-15]
        if choices:
            edge=min(choices,key=lambda i:abs(voiced[i]-anchor))
            start=max(voiced[edge]+1,voiced[edge+1]-8)
            cut=True
    x=x[start*320:(voiced[-1]+14)*320]
    # Keep relative consonant and vowel levels. A single peak-limited gain avoids
    # the changes in the microphone meter's sliding AGC during a command.
    scale=min(65.,.105/max(peak,1e-6),.965/max(float(np.max(np.abs(x))),1e-6))
    return np.pad(x*scale,(1600,3200)),cut


@dataclass
class Reading:
    text:str
    language:str
    probability:float
    logprob:float
    no_speech:float

    def score(self):
        plain=self.text.casefold()
        if not plain or self.no_speech>.85:
            return -10.
        value=self.logprob
        if self.language not in ('en','hi'):
            value-=.35
        if dialogue.HINDI.search(plain) and self.language=='hi':
            value+=.12
        if re.search(r'[\u0600-\u06ff\u3000-\u9fff]',plain):
            value-=.8
        if REMAINDER.search(plain) or re.search(r'\b(\w+)(?:[\s,.]+\1){2,}\b',plain):
            value-=.48
        if re.search(r'\b(?:subtitles by|amara\.org|thanks for watching|please subscribe)\b',plain):
            value-=.6
        return value


def transcribe(model,pcm,turn,wake=False,language=None):
    data,cut=prepare(pcm,getattr(turn,'wake_end',0) if wake else 0)
    if data is None or turn.stopped.is_set():
        return ''
    fixed=language if language in ('hi','en') else None
    prefix='Hey Chrona, Hey ATC. ' if wake and not cut else ''

    def decode(lang,prompt,vad):
        segments,info=model.transcribe(data,language=lang,task='transcribe',beam_size=5,
            temperature=0,condition_on_previous_text=False,initial_prompt=prefix+prompt,
            vad_filter=vad,vad_parameters=dict(threshold=.36,min_speech_duration_ms=125,
                                             min_silence_duration_ms=500,speech_pad_ms=300))
        segments=list(segments)
        if not segments:
            return Reading('',info.language,info.language_probability,-10.,1.)
        words=' '.join(seg.text.strip() for seg in segments)
        text=trim(words,wake)
        if text and text.casefold().rstrip(' .!') in (prompt.casefold().rstrip(' .!'),prefix.casefold().rstrip(' .!')):
            text=''
        return Reading(text,info.language,info.language_probability,
                       sum(seg.avg_logprob for seg in segments)/len(segments),
                       min(seg.no_speech_prob for seg in segments))

    first=decode(fixed,VOCAB,True)
    if not first.text:
        return ''
    readings=[first]
    weak=(first.score()<-.66 or first.language not in ('en','hi') or
          (first.probability<.48 and first.logprob<-.35))
    # Retry ambiguous short commands against the audio, never ask an LLM to
    # invent missing words. Keep explicit recognition-language choices.
    if weak and not turn.stopped.is_set() and len(data)<RATE*16:
        second=fixed or ('en' if first.language=='hi' and not dialogue.HINDI.search(first.text) else 'hi')
        readings.append(decode(second,HINDI_PROMPT if second=='hi' else 'English. VS Code, Microsoft Office.',False))
        if first.language not in ('hi','en') and not fixed and readings[-1].score()<-.48 and not turn.stopped.is_set():
            readings.append(decode('en','English. VS Code, Microsoft Office.',True))
    best=max(readings,key=Reading.score)
    turn.speech=best.language if (best is first and first.probability>.55) or dialogue.HINDI.search(best.text) else ''
    if turn.stopped.is_set():
        return ''
    # A speculative retry must not turn a question into an action or approval.
    if best is not first:
        action=route(best.text)
        if (action[0]!='question' or dialogue.plan(best.text)['action']=='capture' or
                re.fullmatch(r'yes|haan|हाँ|हां|send it',dialogue.normal(best.text)) or '@' in best.text):
            if dialogue.normal(first.text)!=dialogue.normal(best.text):
                turn.unclear=True
    if best.score()< -1.04 or best.no_speech>.75 or not best.text:
        turn.unclear=True
    if wake and REMAINDER.search(best.text[:22]) and best.logprob<-.6:
        turn.unclear=True
    if weak and not any(dialogue.HINDI.search(r.text) for r in readings) and best.score()<-.82:
        turn.unclear=True
    return best.text
