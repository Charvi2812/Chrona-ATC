"""Optional real offline model check. Synthesizes speech into RAM without a microphone."""
import numpy as np
import win32com.client
from audio import keyword, MODELS, WAKE_VOCABULARY
from faster_whisper import WhisperModel


def words(text, index=0, rate=0):
    voice = win32com.client.Dispatch('SAPI.SpVoice')
    voice.Rate = rate
    if index in ('HeeraM','RaviM'):
        token=win32com.client.Dispatch('SAPI.SpObjectToken')
        token.SetId('HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech_OneCore\\Voices\\Tokens\\MSTTS_V110_enIN_'+index)
        voice.Voice = token
    else:
        voice.Voice = voice.GetVoices().Item(index)
    memory = win32com.client.Dispatch('SAPI.SpMemoryStream')
    fmt = win32com.client.Dispatch('SAPI.SpAudioFormat')
    fmt.Type = 18  # SAFT16kHz16BitMono
    memory.Format = fmt
    voice.AllowAudioOutputFormatChangesOnNextSet = False
    voice.AudioOutputStream = memory
    voice.Speak(text)
    samples = np.frombuffer(bytes(memory.GetData()),dtype='<i2').astype('float32')/32768.
    return np.pad(samples,(3200,16000))


def spot(kws,pcm):
    stream = kws.create_stream()
    for i in range(0,len(pcm),320):
        stream.accept_waveform(16000,pcm[i:i+320])
        while kws.is_ready(stream):
            kws.decode_stream(stream)
            if label := kws.get_result(stream):
                return label, round(i/16000,2)


if __name__ == '__main__':
    import sys
    if '--india' in sys.argv:
        from core import trim,route
        kws=keyword(.12)
        model=WhisperModel(str(MODELS/'base'),device='cpu',compute_type='int8',local_files_only=True)
        for name in ('HeeraM','RaviM'):
            for text in ('Hey Chrona open Notepad','Hey A T C open Notepad','Hey ATC open Notepad',
                         'Hey Chrona Delhi ka weather batao','Hey ATC Amazon pe red hoodie search karo',
                         'Hey Chrona Notepad kholo','Hey Corona','Hey Siri','Hey eighty'):
                data=words(text,name)
                detection=spot(kws,data)
                transcription=' '.join(seg.text for seg in model.transcribe(data,initial_prompt=WAKE_VOCABULARY,beam_size=3,condition_on_previous_text=False,vad_filter=True)[0]) if detection else ''
                print(name,text,detection,ascii(transcription),route(trim(transcription,True))[0],flush=True)
        sys.exit()
    from time import perf_counter
    for threshold in (.12,.18):
        kws = keyword(threshold)
        rng = np.random.default_rng(22)
        for noisy in (False,True):
            hits=miss=fp=total=seconds=elapsed=0
            for voice in (0,1):
                for rate in (-2,0,2):
                    for prompt,label in [('Hey Chrona','HEY_CHRONA'),('Hey ATC','HEY_ATC'),
                            ('Hey A T C','HEY_ATC'),('Hey Corona',''),('Hey Krishna',''),('Hey Tony',''),
                            ('Hey Siri',''),('Hey eighty',''),('Open Notepad','')]:
                        data = words(prompt+' open Notepad',voice,rate)
                        if noisy:
                            data += rng.normal(0,np.sqrt(np.mean(data*data))*.1,len(data)).astype('float32')
                        start=perf_counter()
                        detected = spot(kws,data)
                        elapsed+=perf_counter()-start
                        seconds+=len(data)/16000
                        total+=1
                        if label:
                            if detected and detected[0]==label:
                                hits+=1
                            else:
                                miss+=1
                                print('Miss',voice,rate,prompt,detected)
                        elif detected:
                            fp+=1
                            print('False detection',voice,rate,prompt,detected)
            print('threshold',threshold,'noise',noisy,'hits',hits,'misses',miss,'false',fp,'total',total,'wall',round(elapsed,2),'audio',round(seconds,1),flush=True)

