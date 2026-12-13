"""Text to speech with Piper (offline), plus the voice effect chain."""
import logging
import re

import numpy as np

from .config import resolve

log = logging.getLogger("jarvis.tts")


def make_room(rate, seconds=0.35, seed=7):
    """A short, dark synthetic room impulse response."""
    n = int(rate * seconds)
    t = np.arange(n) / rate
    ir = np.random.default_rng(seed).standard_normal(n) * np.exp(-t / 0.07)
    ir = np.convolve(ir, np.ones(8) / 8, mode="same")
    ir[:int(rate * 0.004)] = 0.0  # tiny pre-delay
    return (ir / np.sqrt(np.sum(ir ** 2))).astype(np.float32)


def _eq(f):
    f = np.maximum(f, 1.0)
    highpass = 1.0 / np.sqrt(1.0 + (140.0 / f) ** 4)                  # drop rumble below ~140 Hz
    mud_cut = 1.0 - 0.2 * np.exp(-0.5 * (np.log2(f / 350.0) / 0.7) ** 2)  # -2 dB around 350 Hz
    presence = 1.0 + 0.5 * np.exp(-0.5 * (np.log2(f / 3200.0) / 0.6) ** 2)  # +3.5 dB around 3.2 kHz
    return highpass * mud_cut * presence


def voice_fx(x, rate, room):
    """EQ for clarity, a light room, and a faint doubler for the synthetic sheen."""
    n = len(x) + len(room)
    size = 1 << (n - 1).bit_length()
    spec = np.fft.rfft(x, size)
    freqs = np.fft.rfftfreq(size, 1.0 / rate)
    dry = np.fft.irfft(spec * _eq(freqs), size)[:n]
    wet = np.fft.irfft(spec * np.fft.rfft(room, size), size)[:n]
    y = dry + 0.10 * wet
    d = int(0.011 * rate)
    y[d:] += 0.12 * dry[:-d]
    peak = float(np.max(np.abs(y))) or 1.0
    return (y * (0.89 / peak)).astype(np.float32)


_CLEAN = [
    (re.compile(r"[*_#`~>|]+"), ""),                       # markdown
    (re.compile(r"[\U0001F000-\U0001FAFF☀-➿]"), ""),  # emoji
    (re.compile(r"\s*\n+\s*"), " "),
    (re.compile(r"&"), " and "),
    (re.compile(r"%"), " percent"),
    (re.compile(r"\s{2,}"), " "),
]


def clean_text(text):
    for pattern, repl in _CLEAN:
        text = pattern.sub(repl, text)
    return text.strip()


class TTS:
    def __init__(self, cfg):
        from piper import PiperVoice

        t = cfg["tts"]
        path = resolve(t["voice"])
        self.voice = PiperVoice.load(str(path))
        self.rate = int(self.voice.config.sample_rate)
        self.length_scale = float(t["length_scale"])
        self.effects = bool(t["effects"])
        self.room = make_room(self.rate)
        self._syn_config = None
        if not hasattr(self.voice, "synthesize_stream_raw"):  # piper-tts 1.3+
            try:
                from piper import SynthesisConfig
                self._syn_config = SynthesisConfig(length_scale=self.length_scale)
            except Exception:
                log.warning("SynthesisConfig unavailable; using the voice's default speed")

    def synth(self, text):
        text = clean_text(text)
        if not text:
            return np.zeros(0, np.float32)
        v = self.voice
        if hasattr(v, "synthesize_stream_raw"):  # piper-tts 1.2
            raw = b"".join(v.synthesize_stream_raw(text, length_scale=self.length_scale))
            pcm = np.frombuffer(raw, np.int16)
        else:
            chunks = v.synthesize(text, syn_config=self._syn_config) if self._syn_config else v.synthesize(text)
            pcm = np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in chunks])
        audio = pcm.astype(np.float32) / 32768.0
        return voice_fx(audio, self.rate, self.room) if self.effects else audio
