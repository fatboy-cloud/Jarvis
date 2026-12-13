"""Serves the projector HUD page and pushes live events to it (Server-Sent Events).

Bound to 127.0.0.1: only a browser on this Pi can open it. Events carry text
and state only; audio never leaves the voice process.
"""
import json
import logging
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import ROOT

log = logging.getLogger("jarvis.hud")
HUD_DIR = ROOT / "hud"


class Hud:
    def __init__(self, cfg, on_command=None):
        h = cfg["hud"]
        self.accent = h["accent"]
        self.on_command = on_command
        self.clients = set()
        self.lock = threading.Lock()
        self.current = {"type": "state", "state": "idle"}
        self.panels = None
        self._last_level = 0.0
        hud = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _local(self):
                return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    body = (HUD_DIR / "index.html").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/events":
                    hud._serve_events(self)
                else:
                    self.send_error(404)

            def do_POST(self):
                # Test hooks: curl -X POST http://127.0.0.1:8765/api/briefing
                if not self._local() or not hud.on_command:
                    return self.send_error(403)
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    body = {}
                cmd = self.path.rsplit("/", 1)[-1]
                if cmd not in ("briefing", "alarm", "say", "ask"):
                    return self.send_error(404)
                hud.on_command(cmd, body.get("text", ""))
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.server = ThreadingHTTPServer((h["host"], int(h["port"])), Handler)
        self.server.daemon_threads = True

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True, name="hud").start()
        log.info("HUD on http://%s:%s/", *self.server.server_address[:2])

    # ---------------------------------------------------------------- SSE
    def _serve_events(self, handler):
        q = queue.Queue(maxsize=200)
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Connection", "keep-alive")
        handler.end_headers()
        with self.lock:
            self.clients.add(q)
        try:
            self._write(handler, {"type": "config", "accent": self.accent})
            self._write(handler, self.current)
            if self.panels:
                self._write(handler, self.panels)
            while True:
                try:
                    msg = q.get(timeout=15)
                    self._write(handler, msg)
                except queue.Empty:
                    handler.wfile.write(b": ping\n\n")
                    handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with self.lock:
                self.clients.discard(q)

    @staticmethod
    def _write(handler, msg):
        handler.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
        handler.wfile.flush()

    def send(self, msg):
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass

    # ------------------------------------------------------------ helpers
    def state(self, state, **extra):
        self.current = {"type": "state", "state": state, **extra}
        self.send(self.current)

    def level(self, value):
        now = time.monotonic()
        if now - self._last_level < 0.04 and value > 0:
            return
        self._last_level = now
        self.send({"type": "level", "v": round(min(1.0, value * 4.0), 3)})

    def user(self, text):
        self.send({"type": "user", "text": text})

    def jarvis(self, text):
        self.send({"type": "jarvis", "text": text})

    def show(self, panels):
        if panels:
            self.panels = {"type": "panels", **panels}
            self.send(self.panels)

    def clear(self):
        self.panels = None
        self.send({"type": "clear"})
