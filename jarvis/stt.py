"""Speech to text with faster-whisper, loaded from a local folder (no downloads)."""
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

    def warm(self):
        self.transcribe(np.zeros(16000, np.float32))

    def transcribe(self, audio):
        if audio is None or len(audio) < 1600:
            return ""
        segments, _ = self.model.transcribe(
            audio, language="en", beam_size=1, vad_filter=False,
            condition_on_previous_text=False, without_timestamps=True)
        parts = []
        for seg in segments:
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8:
                continue
            parts.append(seg.text.strip())
        text = " ".join(parts).strip()
        bare = re.sub(r"[^a-z0-9 .]+", "", text.lower()).strip(" .")
        if bare in HALLUCINATIONS:
            return ""
        log.info("heard: %s", text)
        return text
