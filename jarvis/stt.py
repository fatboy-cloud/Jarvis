"""Speech to text with faster-whisper, on the Pi, loaded from a local folder (no downloads).

Accuracy helpers:
  * beam search (several candidate readings instead of the first guess)
  * word hints: names Whisper is likely to hear (your to-do items, the markets,
    printer words) so it spells them right instead of guessing
"""
import inspect
import logging
import re

import numpy as np

from .config import resolve

log = logging.getLogger("jarvis.stt")

# Whisper sometimes "hears" these in noise or silence.
HALLUCINATIONS = {
    "", "you", "thank you", "thanks for watching", "thank you for watching",
    "bye", "so", "okay", "the end", "subtitles by the amara.org community",
}


class STT:
    def __init__(self, cfg):
        from faster_whisper import WhisperModel

        s = cfg["stt"]
        self.model = WhisperModel(str(resolve(s["model"])), device="cpu",
                                  compute_type=s["compute_type"], cpu_threads=int(s["threads"]),
                                  local_files_only=True)
        self.beam = max(1, int(s.get("beam_size", 5)))
        self.base_hints = [h for h in s.get("hints", []) if h]
        self.extra_hints = []
        self.use_hints = bool(s.get("use_hints", True))
        self._hotwords = "hotwords" in inspect.signature(self.model.transcribe).parameters

    def set_hints(self, words):
        """Extra words to listen for (refreshed from the dashboard every few minutes)."""
        self.extra_hints = [w for w in words if w][:40]

    def _hint_text(self):
        seen, out = set(), []
        for w in self.base_hints + self.extra_hints:
            k = w.lower()
            if k not in seen:
                seen.add(k)
                out.append(w)
        return ", ".join(out)

    def warm(self):
        self.transcribe(np.zeros(16000, np.float32))

    def transcribe(self, audio):
        if audio is None or len(audio) < 1600:
            return ""
        kwargs = dict(language="en", beam_size=self.beam, vad_filter=False,
                      condition_on_previous_text=False, without_timestamps=True)
        hints = self._hint_text() if self.use_hints else ""
        if hints:
            kwargs["hotwords" if self._hotwords else "initial_prompt"] = hints
        segments, _ = self.model.transcribe(audio, **kwargs)
        parts = []
        for seg in segments:
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8:
                continue
            parts.append(seg.text.strip())
        text = " ".join(parts).strip()
        bare = re.sub(r"[^a-z0-9 .]+", "", text.lower()).strip(" .")
        if bare in HALLUCINATIONS:
            return ""
        if hints:
            hint_set = {h.strip().lower() for h in hints.split(",")}
            chunks = [c.strip(" .").lower() for c in text.split(",")]
            if len(chunks) >= 3 and all(c in hint_set for c in chunks):
                return ""  # it echoed the hint list back (happens on near-silence)
        log.info("heard: %s", text)
        return text
