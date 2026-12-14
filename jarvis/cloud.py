"""Client for the local cloud bridge (see bridge.py).

The voice service can't reach the internet. When it needs Grok, it sends text
to the bridge on 127.0.0.1 and gets text or speech audio back.
"""
import io
import wave

import numpy as np

from . import localhttp

HEADERS = {"X-Jarvis": "1"}


class BridgeClient:
    def __init__(self, cfg):
        self.url = localhttp.assert_local(f"http://127.0.0.1:{int(cfg['bridge']['port'])}")

    def available(self):
        return localhttp.reachable(self.url)

    def get(self, path, timeout=15):
        return localhttp.get_json(self.url + path, timeout=timeout, headers=HEADERS)

    def chat_stream(self, body, timeout=90):
        """Yield pieces of Grok's reply as they arrive."""
        for msg in localhttp.stream_json_lines(self.url + "/chat", body, timeout=timeout,
                                               headers=HEADERS):
            if msg.get("error"):
                raise RuntimeError(msg["error"])
            if msg.get("done"):
                break
            if msg.get("content"):
                yield msg["content"]

    def tts(self, text, voice_id, speed=None, timeout=30):
        """Speech for one sentence as (float32 mono samples, sample rate)."""
        body = {"text": text, "voice_id": voice_id}
        if speed:
            body["speed"] = speed
        return decode_wav(localhttp.post_for_bytes(self.url + "/tts", body, timeout=timeout,
                                                   headers=HEADERS))


def decode_wav(data):
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        # streaming-style WAV with an unknown length: take everything after "data"
        i = data.find(b"data")
        if i < 0:
            raise ValueError("speech reply was not audio")
        rate = int.from_bytes(data[24:28], "little") if data[:4] == b"RIFF" else 24000
        width, channels, frames = 2, 1, data[i + 8:]
    if width != 2:
        raise ValueError(f"unexpected sample width {width}")
    pcm = np.frombuffer(frames[:len(frames) // 2 * 2], np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return pcm, rate
