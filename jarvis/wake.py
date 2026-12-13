"""Wake word detection, fully offline.

Default engine: Vosk with a two-word grammar ("jarvis" or anything else), so it
listens for the single word "Jarvis" with no training needed. Vosk only commits
to a word at the end of an utterance, which lets "Jarvis, what time is it?"
work in one breath: we know where "Jarvis" ended and take the rest as the command.
"""
import json
import logging

import numpy as np

from .audio import RATE
from .config import resolve

log = logging.getLogger("jarvis.wake")


class VoskWake:
    def __init__(self, cfg):
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        w = cfg["wake"]
        self.word = w["word"].strip().lower()
        self.min_conf = float(w["min_confidence"])
        self.model = Model(str(resolve(w["vosk_model"])))
        self._Recognizer = KaldiRecognizer
        self.grammar = json.dumps([self.word, "[unk]"])
        self.rec = None
        self.base = 0

    def reset(self):
        self.rec = None

    def process(self, start, frame):
        """Feed one frame. Returns the sample index where the wake word ended, or None."""
        if self.rec is None:
            self.rec = self._Recognizer(self.model, RATE, self.grammar)
            self.rec.SetWords(True)
            self.base = start
        pcm = (frame * 32767).astype(np.int16).tobytes()
        if not self.rec.AcceptWaveform(pcm):
            return None
        result = json.loads(self.rec.Result())
        for word in result.get("result", []):
            if word.get("word") == self.word:
                conf = float(word.get("conf", 0))
                if conf >= self.min_conf:
                    log.info("wake word (confidence %.2f)", conf)
                    self.rec = None
                    return self.base + int(float(word["end"]) * RATE)
                log.debug("ignored wake word with confidence %.2f", conf)
        return None


class OpenWakeWord:
    """Optional: a custom openWakeWord model (e.g. one you trained for 'Jarvis')."""

    def __init__(self, cfg):
        from openwakeword.model import Model

        w = cfg["wake"]
        path = str(resolve(w["openwakeword_model"]))
        framework = "onnx" if path.endswith(".onnx") else "tflite"
        self.model = Model(wakeword_models=[path], inference_framework=framework)
        self.threshold = float(w["openwakeword_threshold"])

    def reset(self):
        self.model.reset()

    def process(self, start, frame):
        scores = self.model.predict((frame * 32767).astype(np.int16))
        if scores and max(scores.values()) >= self.threshold:
            log.info("wake word (score %.2f)", max(scores.values()))
            self.model.reset()
            return start + len(frame)
        return None


def create(cfg):
    engine = cfg["wake"]["engine"].lower()
    if engine == "openwakeword":
        return OpenWakeWord(cfg)
    return VoskWake(cfg)
