"""Text to speech: Grok voices (including a cloned custom voice) or Piper, plus the effect chain.

engine = "grok"  -> xAI text to speech through the local cloud bridge. If the
                    internet or xAI is down, Jarvis falls back to Piper so he
                    never goes silent.
engine = "piper" -> fully offline Piper voice (the original setup).
"""
import logging
import re
import time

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


def resample(x, src, dst):
    if src == dst or not len(x):
        return x.astype(np.float32)
    n = int(round(len(x) * dst / src))
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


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


class Piper:
    def __init__(self, cfg):
        from piper import PiperVoice

        t = cfg["tts"]
        self.voice = PiperVoice.load(str(resolve(t["voice"])))
        self.rate = int(self.voice.config.sample_rate)
        self.length_scale = float(t["length_scale"])
        self._syn_config = None
        if not hasattr(self.voice, "synthesize_stream_raw"):  # piper-tts 1.3+
            try:
                from piper import SynthesisConfig
                self._syn_config = SynthesisConfig(length_scale=self.length_scale)
            except Exception:
                log.warning("SynthesisConfig unavailable; using the voice's default speed")

    def synth(self, text):
        v = self.voice
        if hasattr(v, "synthesize_stream_raw"):  # piper-tts 1.2
            raw = b"".join(v.synthesize_stream_raw(text, length_scale=self.length_scale))
            pcm = np.frombuffer(raw, np.int16)
        else:
            chunks = v.synthesize(text, syn_config=self._syn_config) if self._syn_config else v.synthesize(text)
            pcm = np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in chunks])
        return pcm.astype(np.float32) / 32768.0, self.rate


class GrokVoice:
    RATE = 24000

    def __init__(self, cfg, voice_id=None):
        from .cloud import BridgeClient

        t = cfg["tts"]
        self.bridge = BridgeClient(cfg)
        self.voice_id = voice_id or t["grok_voice"]
        self.speed = float(t["grok_speed"])
        self.rate = self.RATE

    def synth(self, text):
        return self.bridge.tts(text, self.voice_id, self.speed, timeout=10)


class TTS:
    """Turns a sentence into float32 audio at self.rate, with the Jarvis effect chain."""

    def __init__(self, cfg, voice_id=None):
        t = cfg["tts"]
        self.engine = t.get("engine", "grok").lower()
        self.effects = bool(t["effects"])
        self.primary = GrokVoice(cfg, voice_id) if self.engine == "grok" else None
        self.backup = None
        try:
            self.backup = Piper(cfg)  # offline voice: main voice for "piper", fallback for "grok"
        except Exception as exc:
            if self.primary is None:
                raise
            log.warning("Piper fallback voice unavailable: %s", exc)
        if self.primary is None:
            self.primary, self.backup = self.backup, None
        self.rate = self.primary.rate
        self.room = make_room(self.rate)
        self._down_until = 0.0   # after a failure, skip the cloud voice for a minute

    def synth(self, text):
        text = clean_text(text)
        if not text:
            return np.zeros(0, np.float32)
        use_backup = self.backup is not None and time.monotonic() < self._down_until
        if not use_backup:
            try:
                audio, rate = self.primary.synth(text)
            except Exception as exc:
                if self.backup is None:
                    raise
                log.warning("Grok voice unavailable (%s); using the offline voice for a minute", exc)
                self._down_until = time.monotonic() + 60
                use_backup = True
        if use_backup:
            audio, rate = self.backup.synth(text)
        audio = resample(audio, rate, self.rate)
        return voice_fx(audio, self.rate, self.room) if self.effects and len(audio) else audio
