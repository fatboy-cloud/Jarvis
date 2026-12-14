# Jarvis

An offline, Jarvis-style voice assistant and alarm clock for a Raspberry Pi 5.
It runs alongside the [home dashboard](https://github.com/fatboy-cloud/claude-dashboard)
on the same Pi, wakes you every morning with a spoken briefing, and answers
whenever you say **"Jarvis"**. A projector shows a HUD while he talks.

Everything (wake word, speech recognition, the language model and the voice)
runs on the Pi. The microphone can't reach the internet.

## How it works

```
INMP441 mic ─I2S─▶ wake word "Jarvis" (Vosk) ─▶ speech to text (faster-whisper)
                                                     │
                           built-in skills ◀─────────┤ (time, weather, to-dos,
                           (instant, exact)          │  printer, fish feeder,
                                                     │  markets, volume)
                                                     ▼
                                    local LLM (Ollama, qwen2.5:1.5b) for everything else
                                                     │
MAX98357A amp ◀─I2S─ British voice + effects (Piper) ◀┘ ──▶ projector HUD (127.0.0.1:8765)
```

* **One breath or two:** "Jarvis, what's the weather?" works in one go; or say
  "Jarvis", wait for the chime, then ask.
* **Follow-ups:** after answering, he listens for 8 seconds for a follow-up without
  the wake word. "That will be all" ends the conversation.
* **Morning alarm:** at the set time he plays a chime, greets you with the time,
  date, weather, to-do list, printer and fish feeder status and (on weekdays) the markets, then
  listens for 30 seconds without needing the wake word.
* **Data** comes from the dashboard's own API on `127.0.0.1:8080`, so Jarvis
  never fetches anything from the internet himself. He can also add items to
  your to-do list and tick them off.

## Privacy

| Guarantee | How |
|---|---|
| The process that hears the mic has no internet | `jarvis.service` runs with `IPAddressDeny=any`, `IPAddressAllow=localhost` (enforced by the kernel) |
| Only Jarvis can open the mic | udev rule gives the capture device to the `jarvis` account only and drops desktop access |
| Browsers can't see the mic | The I2S card is hidden from PipeWire/WirePlumber; the HUD browser also runs with `--deny-permission-prompts` |
| The language model is local | Ollama is bound to `127.0.0.1:11434`; Jarvis's code also refuses any non-loopback URL |
| Audio is never stored or sent | Audio is held in RAM only (a 10-second ring buffer) and only text goes to the HUD |

`sudo bash scripts/privacy-check.sh` tests all of this on the real Pi,
including a live test that the kernel blocks internet access for the sandbox.

Only `install.sh` uses the internet, to download packages and models once.

## Wiring

Both boards share the Pi's I2S clock lines.

| Signal | Pi 5 pin | INMP441 | MAX98357A |
|---|---|---|---|
| Power | pin 1 (3.3V) / pin 2 (5V) | VDD → **3.3V only** | Vin → 5V |
| Ground | pin 6 | GND | GND |
| Bit clock | GPIO18 (pin 12) | SCK | BCLK |
| Word select | GPIO19 (pin 35) | WS | LRC |
| Data in | GPIO20 (pin 38) | SD | — |
| Data out | GPIO21 (pin 40) | — | DIN |
| Channel | — | L/R → GND | GAIN unconnected (9 dB) |

The projector goes on the second micro-HDMI port (HDMI-A-2); the dashboard
stays on the first.

## Install

```bash
# 1. Get the code (it must live in /opt/jarvis)
sudo git clone https://github.com/<you>/jarvis /opt/jarvis
cd /opt/jarvis

# 2. Enable the I2S mic and amp, turn off HDMI audio, then reboot
sudo bash scripts/setup-audio.sh
sudo reboot

# 3. Prove the hardware works (you should hear yourself back)
bash scripts/test-audio.sh

# 4. Install everything (packages, models, Ollama, service) and reboot
sudo bash scripts/install.sh
sudo nano config.toml        # alarm time, how he addresses you, etc.
sudo reboot

# 5. Check and tune
jarvis --check               # models, Ollama, dashboard, audio
jarvis --test-mic            # live level meter: tune audio.mic_gain
jarvis --test-wake           # say "Jarvis" and watch it detect you
jarvis --say "Good evening, sir."

# 6. Put the HUD on the projector (as your normal user, not sudo)
bash scripts/setup-hud.sh

# 7. Verify the privacy guarantees
sudo bash scripts/privacy-check.sh
```

After a config change: `sudo systemctl restart jarvis`. Logs: `journalctl -u jarvis -f`.

## Things to try

* "Jarvis, what time is it?" / "What's the date?"
* "What's the weather?" / "Will it rain tomorrow?" / "Do I need a coat?"
* "What's on my list?" / "Add filament to my list" / "Remind me to call the garage"
* "Mark feed the fish as done"
* "How's the printer doing?"
* "Have the fish been fed?" / "How much fish food is left?" / "When's the next feeding?"
* "Preheat the printer for PLA" (any preset saved in Fluidd; "preheat the printer" asks which) / "Cool down the printer"
* "Home the printer" / "Level the gantry" (he tells you when it's finished)
* "Cancel the print" / "Turn off the printer" (he asks you to say yes first)
* "How are the markets?" / "What's Bitcoin at?"
* "Brief me" (the full morning rundown, any time)
* "Louder" / "Volume 6" / "Status report"
* Anything else goes to the local model: "Jarvis, how long should I let epoxy cure?"
* "That will be all"

Test hooks (from the Pi itself):
`curl -X POST http://127.0.0.1:8765/api/alarm` runs the full alarm now;
`.../api/briefing` runs the briefing without the chime.

## Tuning

| Problem | Fix |
|---|---|
| Wakes up on his own | Raise `wake.min_confidence` (e.g. 0.9) |
| Ignores "Jarvis" | Lower `wake.min_confidence`, raise `audio.mic_gain`, check `--test-mic` |
| Cuts you off mid-sentence | Raise `audio.silence_seconds` |
| Hears background noise as speech | Raise `audio.speech_threshold_db` |
| Voice | Set `tts.voice` to `models/piper/en_GB-northern_english_male-medium.onnx` to compare; `tts.length_scale` sets the pace |
| Smarter answers | `llm.model = "qwen2.5:3b"` (`ollama pull qwen2.5:3b`). Slower: roughly 2-5 words a second |
| HUD colour | `hud.accent` |

## Things to check on the first run

These depend on your exact OS version, so they are tested rather than assumed:

1. **Sound card overlay:** `googlevoicehat-soundcard` is the standard overlay for
   this mic + amp pair. `test-audio.sh` shows whether it works on your Pi 5.
2. **Wake word:** Vosk's small English model must contain the word "jarvis".
   If `--test-wake` never fires even with good mic levels, set `wake.engine =
   "openwakeword"` with a custom model (train one with the openWakeWord Colab
   notebook, put it in `models/`, uncomment `openwakeword` in requirements.txt).
3. **Projector window:** `setup-hud.sh` adds a labwc window rule to send the
   HUD to `HDMI-A-2`. If it opens on the dashboard screen instead, run
   `wlr-randr` to see the output names and `bash scripts/setup-hud.sh <name>`.

## Layout

```
jarvis/        the voice service (python -m jarvis)
  assistant.py   main loop: wake → listen → answer → speak, alarm clock
  audio.py       mic capture, speech detection, playback
  wake.py        wake word (Vosk, or optional openWakeWord)
  stt.py         faster-whisper speech recognition
  tts.py         Piper voice + effects chain
  llm.py         Ollama chat, streamed sentence by sentence
  skills.py      built-in commands using the dashboard API
  persona.py     personality prompt and spoken-English helpers
  hud_server.py  HUD page + live events
hud/index.html the projector HUD (open with ?demo to preview)
scripts/       setup, install, HUD and privacy check
system/        systemd, ALSA, udev and WirePlumber files
```
