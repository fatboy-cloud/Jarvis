"""Jarvis cloud bridge: the only part of Jarvis that talks to the internet.

    python -m jarvis.bridge        (run by jarvis-bridge.service)

It runs as its own account with no access to any audio device. The voice
service (which hears the microphone but has no internet) sends it *text* over
127.0.0.1; the bridge forwards that text to xAI and returns either Grok's reply
or the spoken audio for a sentence. The xAI API key lives only here.

Endpoints (127.0.0.1 only, and only with the X-Jarvis header, which a web page
cannot add without a CORS preflight this server never answers):
    POST /chat    {model, messages, temperature, max_tokens} -> NDJSON {"content"} ... {"done"}
    POST /tts     {text, voice_id, speed}                     -> audio/wav (24 kHz mono)
    GET  /voices  built-in and custom voices
    GET  /models  models on your xAI account
    GET  /health  {"ok": true, "key": bool}
"""
import json
import logging
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

log = logging.getLogger("jarvis.bridge")

API = "https://api.x.ai/v1"   # the only host the bridge ever contacts
HEADER = "X-Jarvis"
TTS_RATE = 24000


def read_key(path):
    key = os.environ.get("XAI_API_KEY", "").strip()
    if key:
        return key
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


class Bridge:
    def __init__(self, cfg):
        b = cfg["bridge"]
        self.key_file = b["key_file"]
        self.port = int(b["port"])
        self.timeout = float(b["timeout_seconds"])

    def api(self, method, path, body=None):
        key = read_key(self.key_file)
        if not key:
            raise RuntimeError("no xAI API key set (run: sudo jarvis-set-key)")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
            "User-Agent": "jarvis-bridge/1"})
        return urllib.request.urlopen(req, timeout=self.timeout)

    def serve(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # never log what was said

            def _allowed(self):
                return (self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
                        and self.headers.get(HEADER) == "1")

            def _json(self, obj, status=200):
                body = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")

            def _fail(self, exc):
                if isinstance(exc, urllib.error.HTTPError):
                    detail = exc.read()[:300].decode("utf-8", "replace")
                    msg = f"xAI error {exc.code}: {detail}"
                else:
                    msg = str(exc)
                log.warning(msg)
                self._json({"error": msg}, 502)

            def do_GET(self):
                if not self._allowed():
                    return self.send_error(403)
                if self.path == "/health":
                    return self._json({"ok": True, "key": bool(read_key(bridge.key_file))})
                try:
                    if self.path == "/models":
                        with bridge.api("GET", "/models") as r:
                            return self._json(json.load(r))
                    if self.path == "/voices":
                        out = {"builtin": [], "custom": []}
                        with bridge.api("GET", "/tts/voices") as r:
                            out["builtin"] = json.load(r)
                        try:
                            with bridge.api("GET", "/custom-voices") as r:
                                out["custom"] = json.load(r)
                        except Exception as exc:  # custom voices may not be enabled
                            out["custom_error"] = str(exc)
                        return self._json(out)
                except Exception as exc:
                    return self._fail(exc)
                self.send_error(404)

            def do_POST(self):
                if not self._allowed():
                    return self.send_error(403)
                try:
                    body = self._body()
                    if self.path == "/chat":
                        return self._chat(body)
                    if self.path == "/tts":
                        return self._tts(body)
                except Exception as exc:
                    return self._fail(exc)
                self.send_error(404)

            def _chat(self, body):
                req = {"model": body["model"], "messages": body["messages"], "stream": True}
                for k in ("temperature", "max_tokens"):
                    if k in body:
                        req[k] = body[k]
                resp = bridge.api("POST", "/chat/completions", req)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()   # HTTP/1.0: the reply ends when the connection closes
                with resp:
                    for raw in resp:
                        line = raw.strip()
                        if not line.startswith(b"data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == b"[DONE]":
                            break
                        try:
                            choice = json.loads(payload)["choices"][0]
                        except (ValueError, KeyError, IndexError):
                            continue
                        text = (choice.get("delta") or {}).get("content")
                        if text:
                            self.wfile.write(json.dumps({"content": text}).encode() + b"\n")
                            self.wfile.flush()
                self.wfile.write(b'{"done": true}\n')

            def _tts(self, body):
                req = {"text": body["text"][:4000], "voice_id": body.get("voice_id") or "rex",
                       "language": body.get("language", "en"),
                       "output_format": {"codec": "wav", "sample_rate": TTS_RATE}}
                if body.get("speed"):
                    req["speed"] = float(body["speed"])
                with bridge.api("POST", "/tts", req) as r:
                    audio = r.read()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(audio)))
                self.end_headers()
                self.wfile.write(audio)

        server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        server.daemon_threads = True
        log.info("bridge on 127.0.0.1:%d -> %s (key %s)", self.port, API,
                 "present" if read_key(self.key_file) else "MISSING")
        server.serve_forever()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    Bridge(config.load(sys.argv[1] if len(sys.argv) > 1 else None)).serve()


if __name__ == "__main__":
    main()
