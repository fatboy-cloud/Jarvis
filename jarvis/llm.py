"""Conversation with the language model, streamed sentence by sentence.

provider = "grok"   -> xAI Grok through the local cloud bridge (bridge.py)
provider = "ollama" -> a local model in Ollama (the original fully offline setup)
"""
import collections
import logging
import re
import time

from . import localhttp
from .cloud import BridgeClient

log = logging.getLogger("jarvis.llm")

SENTENCE_END = re.compile(r"(?<=[.!?…])[\"')\]]?\s+|\n+")


class LLM:
    def __init__(self, cfg):
        c = cfg["llm"]
        self.provider = c.get("provider", "grok").lower()
        self.temperature = float(c["temperature"])
        self.max_tokens = int(c["max_tokens"])
        self.history = collections.deque(maxlen=int(c["history_turns"]) * 2)
        self.reset_after = float(c["history_reset_minutes"]) * 60
        self.last = 0.0
        if self.provider == "grok":
            self.model = cfg["grok"]["model"]
            self.bridge = BridgeClient(cfg)
        else:
            self.model = c["model"]
            self.url = localhttp.assert_local(c["url"].rstrip("/"))
            self.no_think = bool(c.get("disable_thinking", False))
            self.options = {"temperature": self.temperature, "num_predict": self.max_tokens,
                            "num_ctx": int(c["context_window"])}

    def available(self):
        return self.bridge.available() if self.provider == "grok" else localhttp.reachable(self.url)

    def warm(self):
        """Ollama: load the model into RAM and keep it there. Grok: nothing to do."""
        if self.provider != "ollama":
            return
        try:
            localhttp.send_json(self.url + "/api/generate",
                                {"model": self.model, "prompt": "", "keep_alive": -1}, timeout=300)
            log.info("model %s loaded", self.model)
        except Exception as exc:
            log.warning("could not preload %s: %s", self.model, exc)

    def forget(self):
        self.history.clear()

    def _pieces(self, messages):
        if self.provider == "grok":
            yield from self.bridge.chat_stream({
                "model": self.model, "messages": messages,
                "temperature": self.temperature, "max_tokens": self.max_tokens})
            return
        body = {"model": self.model, "messages": messages, "stream": True,
                "keep_alive": -1, "options": self.options}
        if self.no_think:
            body["think"] = False
        for msg in localhttp.stream_json_lines(self.url + "/api/chat", body):
            piece = (msg.get("message") or {}).get("content", "")
            if piece:
                yield piece
            if msg.get("done"):
                break

    def stream_reply(self, user_text, system):
        """Yield the reply one sentence at a time, as soon as each is complete."""
        if time.time() - self.last > self.reset_after:
            self.history.clear()
        messages = [{"role": "system", "content": system}, *self.history,
                    {"role": "user", "content": user_text}]
        full, buf, thinking = "", "", False
        for piece in self._pieces(messages):
            # drop any <think>...</think> block a reasoning model might emit
            if "<think>" in piece:
                thinking, piece = True, piece.split("<think>", 1)[0]
            if thinking:
                if "</think>" in piece:
                    thinking, piece = False, piece.split("</think>", 1)[1]
                else:
                    piece = ""
            full += piece
            buf += piece
            while True:
                m = SENTENCE_END.search(buf)
                if not m:
                    break
                sentence, buf = buf[:m.end()].strip(), buf[m.end():]
                if sentence:
                    yield sentence
        if buf.strip():
            yield buf.strip()
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": full.strip()})
        self.last = time.time()
