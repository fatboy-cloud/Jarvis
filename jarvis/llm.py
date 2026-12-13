"""Conversation with a local Ollama model, streamed sentence by sentence."""
import collections
import logging
import re
import time

from . import localhttp

log = logging.getLogger("jarvis.llm")

SENTENCE_END = re.compile(r"(?<=[.!?…])[\"')\]]?\s+|\n+")


class LLM:
    def __init__(self, cfg):
        c = cfg["llm"]
        self.url = localhttp.assert_local(c["url"].rstrip("/"))
        self.model = c["model"]
        self.options = {
            "temperature": float(c["temperature"]),
            "num_predict": int(c["max_tokens"]),
            "num_ctx": int(c["context_window"]),
        }
        self.no_think = bool(c.get("disable_thinking", False))
        self.history = collections.deque(maxlen=int(c["history_turns"]) * 2)
        self.reset_after = float(c["history_reset_minutes"]) * 60
        self.last = 0.0

    def available(self):
        return localhttp.reachable(self.url)

    def warm(self):
        """Load the model into RAM and keep it there (no cold start at 7 a.m.)."""
        try:
            localhttp.send_json(self.url + "/api/generate",
                                {"model": self.model, "prompt": "", "keep_alive": -1}, timeout=300)
            log.info("model %s loaded", self.model)
        except Exception as exc:
            log.warning("could not preload %s: %s", self.model, exc)

    def forget(self):
        self.history.clear()

    def stream_reply(self, user_text, system):
        """Yield the reply one sentence at a time, as soon as each is complete."""
        if time.time() - self.last > self.reset_after:
            self.history.clear()
        messages = [{"role": "system", "content": system}, *self.history,
                    {"role": "user", "content": user_text}]
        body = {"model": self.model, "messages": messages, "stream": True,
                "keep_alive": -1, "options": self.options}
        if self.no_think:
            body["think"] = False
        full, buf, thinking = "", "", False
        for msg in localhttp.stream_json_lines(self.url + "/api/chat", body):
            piece = (msg.get("message") or {}).get("content", "")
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
            if msg.get("done"):
                break
        if buf.strip():
            yield buf.strip()
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": full.strip()})
        self.last = time.time()
