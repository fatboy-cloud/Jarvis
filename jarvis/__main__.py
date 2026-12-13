"""Command line entry point.

    python -m jarvis              run the assistant (what the service does)
    python -m jarvis --check      check models, Ollama, dashboard and audio
    python -m jarvis --devices    list audio devices
    python -m jarvis --test-mic   live microphone level meter (tune mic_gain)
    python -m jarvis --test-wake  say "Jarvis" and watch it detect you
    python -m jarvis --say "..."  speak a sentence in Jarvis's voice
    python -m jarvis --ask "..."  answer a typed question out loud (skills + LLM)
    python -m jarvis --briefing   run the morning briefing now
"""
import argparse
import logging
import sys
import time

from . import config


def check(cfg):
    from . import localhttp
    ok = True

    def line(good, label, detail=""):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else '!!'}] {label}" + (f"  ({detail})" if detail else ""))

    print(f"Config: {cfg['_file']}")
    for key, label in (("wake.vosk_model", "Vosk wake word model"), ("stt.model", "Whisper model"),
                       ("tts.voice", "Piper voice")):
        section, name = key.split(".")
        p = config.resolve(cfg[section][name])
        line(p.exists(), label, str(p))
    llm_url = cfg["llm"]["url"]
    up = localhttp.reachable(llm_url)
    line(up, "Ollama reachable on this machine", llm_url)
    if up:
        try:
            tags = localhttp.get_json(llm_url.rstrip("/") + "/api/tags")
            names = [m["name"] for m in tags.get("models", [])]
            want = cfg["llm"]["model"]
            line(any(n == want or n.split(":")[0] == want for n in names), f"model {want} pulled",
                 ", ".join(names) or "none")
        except Exception as exc:
            line(False, "Ollama model list", str(exc))
    dash = cfg["dashboard"]["url"]
    line(localhttp.reachable(dash), "Home dashboard reachable", dash)
    try:
        import sounddevice as sd
        sd.query_devices(kind="input")
        sd.query_devices(kind="output")
        line(True, "Audio input and output present")
    except Exception as exc:
        line(False, "Audio devices", str(exc))
    print("All good." if ok else "Some checks failed (see above).")
    return 0 if ok else 1


def test_mic(cfg, seconds=20):
    from .audio import Mic, level_db
    mic = Mic(cfg)
    mic.start()
    print("Speak normally, then stay quiet. Ctrl+C to stop.\n")
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            r = mic.read(1.0)
            if r is None:
                print("no audio arriving from the microphone!")
                continue
            d = level_db(r[1])
            bar = "#" * max(0, int((d + 70) / 1.5))
            peak = float(abs(r[1]).max())
            tag = "SPEECH" if mic.is_speech(r[1]) else "      "
            print(f"\r{d:6.1f} dB  noise {mic.noise_db:6.1f}  peak {peak:4.2f} {tag} {bar:<46}",
                  end="", flush=True)
    except KeyboardInterrupt:
        pass
    print("\n\nAim for speech around -30 to -15 dB with peaks below 0.9 "
          "and silence 15 dB or more below that. Adjust audio.mic_gain to suit.")


def test_wake(cfg):
    from . import wake
    from .audio import Mic
    w = wake.create(cfg)
    mic = Mic(cfg)
    mic.start()
    print(f"Say '{cfg['wake']['word']}' now and then. Ctrl+C to stop.")
    try:
        while True:
            r = mic.read(1.0)
            if r and w.process(*r) is not None:
                print(time.strftime("%H:%M:%S"), "-> wake word detected")
    except KeyboardInterrupt:
        pass


def speak(cfg, text):
    from .audio import Player
    from .tts import TTS
    tts = TTS(cfg)
    t0 = time.monotonic()
    clip = tts.synth(text)
    print(f"synthesised {len(clip) / tts.rate:.1f}s of speech in {time.monotonic() - t0:.2f}s")
    Player(cfg).play(clip, tts.rate)


def ask(cfg, text):
    from .assistant import Jarvis
    j = Jarvis.__new__(Jarvis)  # light setup: no mic, wake word or STT needed
    from .audio import Player
    from .hud_server import Hud
    from .llm import LLM
    from .skills import Skills
    from .tts import TTS
    j.cfg, j.title = cfg, cfg["user"]["title"]
    j.hud = Hud.__new__(Hud)
    for name in ("state", "level", "user", "jarvis", "show", "clear", "send"):
        setattr(j.hud, name, lambda *a, **k: None)
    j.player = Player(cfg)
    j.tts, j.llm = TTS(cfg), LLM(cfg)
    j.skills = Skills(cfg, player=j.player)

    class _NoMic:
        def flush(self):
            pass

    class _NoWake:
        def reset(self):
            pass

    j.mic, j.wake = _NoMic(), _NoWake()
    if text == "__briefing__":
        reply = j.skills.briefing(morning=True)
        print(reply.text)
        j.say([reply.text])
    else:
        j.respond(text)


def main(argv=None):
    p = argparse.ArgumentParser(prog="jarvis", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config")
    p.add_argument("--check", action="store_true")
    p.add_argument("--devices", action="store_true")
    p.add_argument("--test-mic", action="store_true")
    p.add_argument("--test-wake", action="store_true")
    p.add_argument("--say")
    p.add_argument("--ask")
    p.add_argument("--briefing", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    cfg = config.load(args.config)
    if args.check:
        return check(cfg)
    if args.devices:
        import sounddevice as sd
        print(sd.query_devices())
        return 0
    if args.test_mic:
        return test_mic(cfg)
    if args.test_wake:
        return test_wake(cfg)
    if args.say:
        return speak(cfg, args.say)
    if args.ask:
        return ask(cfg, args.ask)
    if args.briefing:
        return ask(cfg, "__briefing__")
    from .assistant import run
    run(cfg)


if __name__ == "__main__":
    sys.exit(main())
