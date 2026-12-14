"""Microphone capture, speech detection and playback.

The mic runs continuously at 16 kHz in 80 ms frames. Frames go into a queue
for the main loop and into a 10-second ring buffer, so that when the wake word
is heard we can grab whatever was said right after it ("Jarvis, what time is it").
"""
import collections
import logging
import queue
import time

import numpy as np
import sounddevice as sd

log = logging.getLogger("jarvis.audio")

RATE = 16000
FRAME = 1280  # 80 ms at 16 kHz


def level_db(x):
    return 20.0 * np.log10(float(np.sqrt(np.mean(np.square(x)))) + 1e-9)


def _device(name):
    return None if name in (None, "", "default") else name


class Mic:
    def __init__(self, cfg):
        a = cfg["audio"]
        self.gain = float(a["mic_gain"])
        self.channels = int(a["mic_channels"])
        self.index = int(a["mic_channel_index"])
        self.threshold = float(a["speech_threshold_db"])
        self.q = queue.Queue(maxsize=500)
        self.ring = collections.deque(maxlen=int(10 * RATE / FRAME))
        self.count = 0          # global index of the next sample
        self.noise_db = -60.0   # running estimate of the background level
        self.stream = sd.InputStream(
            samplerate=RATE, channels=self.channels, dtype="float32",
            blocksize=FRAME, device=_device(a["input_device"]), callback=self._callback)

    def _callback(self, indata, frames, t, status):
        mono = indata[:, self.index] * self.gain
        np.clip(mono, -1.0, 1.0, out=mono)
        try:
            self.q.put_nowait(mono.copy())
        except queue.Full:
            pass

    def start(self):
        self.stream.start()

    def stop(self):
        self.stream.stop()

    def read(self, timeout=0.5):
        """Next frame as (global_start_index, float32 array), or None on timeout."""
        try:
            frame = self.q.get(timeout=timeout)
        except queue.Empty:
            return None
        start = self.count
        self.count += len(frame)
        self.ring.append((start, frame))
        self._track_noise(frame)
        return start, frame

    def _track_noise(self, frame):
        d = level_db(frame)
        if d < self.noise_db:
            self.noise_db = 0.7 * self.noise_db + 0.3 * d      # fall quickly
        elif d < self.noise_db + self.threshold:
            self.noise_db = 0.98 * self.noise_db + 0.02 * d    # rise slowly, never on speech

    def is_speech(self, frame):
        return level_db(frame) > max(self.noise_db + self.threshold, -58.0)

    def since(self, sample_index):
        """Audio captured from sample_index up to now (from the ring buffer)."""
        parts = []
        for start, frame in self.ring:
            end = start + len(frame)
            if end <= sample_index:
                continue
            parts.append(frame[max(0, sample_index - start):])
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)

    def flush(self):
        """Throw away audio captured while Jarvis was talking (it heard himself)."""
        while True:
            try:
                frame = self.q.get_nowait()
            except queue.Empty:
                break
            self.count += len(frame)
        self.ring.clear()

    def voiced_frames(self, audio):
        n = len(audio) // FRAME
        return sum(1 for i in range(n) if self.is_speech(audio[i * FRAME:(i + 1) * FRAME]))


def record(mic, cfg, start_timeout, on_start=None):
    """Wait up to start_timeout seconds for speech, then record until a pause.

    Returns the float32 audio, or None if nobody spoke.
    """
    a = cfg["audio"]
    silence_needed = float(a["silence_seconds"])
    max_len = float(a["max_command_seconds"])
    frame_s = FRAME / RATE
    preroll = collections.deque(maxlen=4)
    frames, started, silence, voiced = [], False, 0.0, 0
    t0 = time.monotonic()
    while True:
        r = mic.read(0.3)
        if r is None:  # no audio arriving at all (mic stalled): never wait forever
            if not started and time.monotonic() - t0 > start_timeout:
                return None
            if started:
                silence += 0.3
                if silence >= silence_needed:
                    break
            continue
        _, frame = r
        speech = mic.is_speech(frame)
        if not started:
            preroll.append(frame)
            if speech:
                started, frames, voiced = True, list(preroll), 1
                if on_start:
                    on_start()
            elif time.monotonic() - t0 > start_timeout:
                return None
            continue
        frames.append(frame)
        if speech:
            silence = 0.0
            voiced += 1
        else:
            silence += frame_s
        if silence >= silence_needed or len(frames) * frame_s >= max_len:
            break
    if voiced < 3:  # a cough or a click, not a command
        return None
    return np.concatenate(frames)


class Player:
    """Plays float32 mono audio; reports loudness for the HUD while playing."""

    BLOCK = 1024

    def __init__(self, cfg, on_level=None):
        self.device = _device(cfg["audio"]["output_device"])
        self.volume = float(cfg["audio"]["volume"])
        self.on_level = on_level
        self.stream = None
        self.rate = None

    def open(self, rate):
        if self.stream is not None and self.rate == rate:
            return
        self.close()
        self.stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32",
                                      device=self.device, blocksize=self.BLOCK)
        self.stream.start()
        self.rate = rate

    def write(self, audio):
        for i in range(0, len(audio), self.BLOCK):
            chunk = (audio[i:i + self.BLOCK] * self.volume).astype(np.float32)
            self.stream.write(chunk.reshape(-1, 1))
            if self.on_level:
                self.on_level(float(np.sqrt(np.mean(np.square(chunk)))) / max(self.volume, 0.05))

    def pad(self, seconds):
        self.stream.write(np.zeros((int(self.rate * seconds), 1), np.float32))

    def close(self):
        if self.stream is not None:
            try:
                self.pad(0.15)  # let the last syllable finish before closing
                self.stream.stop()
                self.stream.close()
            except Exception:  # pragma: no cover - device went away
                log.exception("closing output stream")
            self.stream = None
            if self.on_level:
                self.on_level(0.0)

    def play(self, audio, rate):
        self.open(rate)
        try:
            self.write(audio)
        finally:
            self.close()
