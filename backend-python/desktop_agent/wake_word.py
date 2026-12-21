"""Optional, local wake-word listener used by the Electron companion service.

Install the ``voice`` extra and set OPENWAKEWORD_MODEL_PATH. It intentionally
does nothing when those optional dependencies are absent, rather than silently
streaming microphone audio to a cloud provider.
"""
from __future__ import annotations
import os
import queue

class WakeWordListener:
    def __init__(self, on_detected): self.on_detected, self.running = on_detected, False
    def start(self) -> None:
        try:
            import numpy as np, sounddevice as sd
            from openwakeword.model import Model
        except ImportError as error:
            raise RuntimeError('Wake word is optional: install requirements-desktop.txt first.') from error
        model_path = os.getenv('OPENWAKEWORD_MODEL_PATH')
        if not model_path: raise RuntimeError('Set OPENWAKEWORD_MODEL_PATH to a locally trained “Hey Chrona” model.')
        model, frames, self.running = Model(wakeword_models=[model_path]), queue.Queue(), True
        def callback(indata, *_): frames.put(indata.copy())
        with sd.InputStream(samplerate=16000, channels=1, dtype='int16', callback=callback):
            while self.running:
                prediction = model.predict(frames.get().reshape(-1))
                if max(prediction.values(), default=0) >= .5: self.on_detected()
    def stop(self) -> None: self.running = False
