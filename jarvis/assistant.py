"""The main loop: wake word -> listen -> understand -> answer -> speak."""
import logging
import queue
import threading
import time
from datetime import datetime

from . import audio, persona, sounds
from .hud_server import Hud
from .llm import LLM
from .skills import Reply, Skills
from .stt import STT
from .llm import SENTENCE_END
from .tts import TTS, clean_text
from . import wake as wake_mod

log = logging.getLogger("jarvis")

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Jarvis:
    def __init__(self, cfg):
        self.cfg = cfg
        self.title = cfg["user"]["title"]
        self.events = queue.Queue()
        t0 = time.monotonic()
        self.hud = Hud(cfg, on_command=lambda cmd, text: self.events.put((cmd, text)))
        self.player = audio.Player(cfg, on_level=self.hud.level)
        self.tts = TTS(cfg)
        log.info("voice ready (%.1fs)", time.monotonic() - t0)
        self.stt = STT(cfg)
        self.stt.warm()
        log.info("speech recognition ready (%.1fs)", time.monotonic() - t0)
        self.wake = wake_mod.create(cfg)
        log.info("wake word ready (%.1fs)", time.monotonic() - t0)
        self.llm = LLM(cfg)
        self.skills = Skills(cfg, player=self.player,
                             notify=lambda text: self.events.put(("say", text)))
        self.mic = audio.Mic(cfg)
        self.chimes = {
            "listening": sounds.listening(self.tts.rate),
            "done": sounds.done(self.tts.rate),
            "alarm": sounds.alarm(self.tts.rate),
        }

    # ================================================================== run
    def run(self):
        self.hud.start()
        threading.Thread(target=self.llm.warm, daemon=True, name="llm-warm").start()
        threading.Thread(target=self._alarm_clock, daemon=True, name="alarm").start()
        threading.Thread(target=self._refresh_hints, daemon=True, name="hints").start()
        self.mic.start()
        log.info("listening for '%s'", self.cfg["wake"]["word"])
        if self.cfg["hud"].get("announce_startup", True):
            self.say([persona.pick("Systems online.", f"Online and ready, {self.title}.",
                                   "All systems are up and running.")])
        self.hud.state("idle")
        while True:
            try:
                cmd, text = self.events.get_nowait()
                self._handle_event(cmd, text)
                continue
            except queue.Empty:
                pass
            r = self.mic.read(0.2)
            if r is None:
                continue
            end = self.wake.process(*r)
            if end is not None:
                self._on_wake(end)

    # ============================================================ listening
    def _on_wake(self, end_sample):
        tail = self.mic.since(end_sample)
        if self.mic.voiced_frames(tail) >= 4:
            # "Jarvis, what time is it?" said in one breath: the command is already here
            self.hud.state("thinking")
            text = self.stt.transcribe(tail)
        else:
            self.hud.state("listening")
            self.player.play(self.chimes["listening"], self.tts.rate)
            self.mic.flush()
            heard = audio.record(self.mic, self.cfg,
                                 float(self.cfg["audio"]["no_speech_timeout_seconds"]))
            if heard is None:
                return self._close(quiet=True)
            self.hud.state("thinking")
            text = self.stt.transcribe(heard)
        if not text:
            self.say([persona.pick(f"Sorry, {self.title}, I didn't catch that.",
                                   "I'm afraid I missed that.")])
            return self._close(quiet=True)
        self.converse(text)

    def converse(self, text, followup=None):
        followup = float(followup or self.cfg["audio"]["followup_seconds"])
        while text:
            if self.respond(text):
                break
            self.hud.state("listening", followup=True)
            heard = audio.record(self.mic, self.cfg, followup)
            if heard is None:
                break
            self.hud.state("thinking")
            text = self.stt.transcribe(heard)
        self._close()

    def _close(self, quiet=False):
        self.hud.state("idle")
        self.wake.reset()
        self.mic.flush()

    # ============================================================= thinking
    def respond(self, text):
        """Answer one request. Returns True if the conversation should end."""
        self.hud.user(text)
        self.hud.state("thinking")
        reply = self.skills.handle(text)
        if reply is not None:
            self.hud.show(reply.panels)
            self.say([reply.text])
            return reply.end
        self.say(self._llm_sentences(text))
        return False

    def _llm_sentences(self, text):
        try:
            system = persona.system_prompt(self.cfg, self.skills.facts())
            got_any = False
            for sentence in self.llm.stream_reply(text, system):
                got_any = True
                yield sentence
            if not got_any:
                yield f"I'm drawing a blank on that one, {self.title}."
        except Exception as exc:
            log.warning("LLM failed: %s", exc)
            yield (f"I'm afraid my reasoning core is offline at the moment, {self.title}. "
                   "I can still manage the basics.")

    # ============================================================= speaking
    def say(self, sentences):
        """Speak an iterable of sentences. Synthesis runs one sentence ahead of playback."""
        ready = queue.Queue(maxsize=3)

        def produce():
            try:
                for chunk in sentences:
                    # long replies (the briefing) start playing after the first sentence
                    for s in SENTENCE_END.split(chunk):
                        s = clean_text(s)
                        audio_ = self.tts.synth(s) if s else None
                        if audio_ is not None and len(audio_):
                            ready.put((s, audio_))
            except Exception:
                log.exception("speech synthesis failed")
            finally:
                ready.put(None)

        threading.Thread(target=produce, daemon=True, name="tts").start()
        spoken = []
        try:
            while True:
                try:
                    item = ready.get(timeout=0.05)
                except queue.Empty:
                    if self.player.stream is not None:
                        self.player.pad(0.05)  # keep the speaker fed while the next line renders
                    continue
                if item is None:
                    break
                sentence, clip = item
                if self.player.stream is None:
                    self.hud.state("speaking")
                    self.player.open(self.tts.rate)
                spoken.append(sentence)
                self.hud.jarvis(sentence)
                self.player.write(clip)
        finally:
            self.player.close()
            self.mic.flush()   # drop whatever the mic picked up of his own voice
            self.wake.reset()
        if spoken:
            log.info("said: %s", " ".join(spoken))

    # ============================================================== hints
    def _refresh_hints(self):
        """Keep speech recognition primed with your to-do items, markets and presets."""
        while True:
            try:
                self.stt.set_hints(self.skills.vocabulary())
            except Exception as exc:
                log.debug("hint refresh failed: %s", exc)
            time.sleep(300)

    # =============================================================== alarm
    def _alarm_clock(self):
        a = self.cfg["alarm"]
        fired_on = None
        while True:
            now = datetime.now()
            if (a.get("enabled") and now.strftime("%H:%M") == a["time"]
                    and DAYS[now.weekday()] in [d.lower()[:3] for d in a["days"]]
                    and fired_on != now.date()):
                fired_on = now.date()
                self.events.put(("alarm", ""))
            time.sleep(5)

    def _handle_event(self, cmd, text):
        if cmd in ("alarm", "briefing"):
            morning = cmd == "alarm"
            self.hud.state("alarm" if morning else "thinking")
            reply = self.skills.briefing(morning=morning)
            self.hud.show(reply.panels)
            if morning:
                self.player.play(self.chimes["alarm"], self.tts.rate)
            self.say([reply.text])
            window = float(self.cfg["alarm"]["listen_window_seconds"])
            self.hud.state("listening", followup=True, window=window)
            heard = audio.record(self.mic, self.cfg, window)
            if heard is None:
                return self._close()
            self.hud.state("thinking")
            self.converse(self.stt.transcribe(heard))
        elif cmd == "say" and text:
            self.say([text])
            self._close()
        elif cmd == "ask" and text:
            self.converse(text)


def run(cfg):
    Jarvis(cfg).run()


__all__ = ["Jarvis", "Reply", "run"]
