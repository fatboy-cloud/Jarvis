# Jarvis

A Jarvis-style voice assistant and alarm clock for a Raspberry Pi 5, powered by Grok.
It runs alongside the [home dashboard](https://github.com/fatboy-cloud/claude-dashboard)
on the same Pi, wakes you every morning with a spoken briefing, and answers
whenever you say **"Jarvis"**. A projector shows a HUD while he talks.

The wake word and speech recognition run on the Pi, so **your voice never leaves
the house**. Only the *text* of what you asked goes to Grok, through a separate
"cloud bridge" that has no access to the microphone. Jarvis can speak in any Grok
voice, including one cloned from a recording you make.

The original fully offline version (Ollama + Piper) is kept on the
[`offline-v1`](https://github.com/fatboy-cloud/Jarvis/tree/offline-v1) branch, and the same code still runs fully
offline with `provider = "ollama"` and `engine = "piper"` in `config.toml`.

## How it works

```
           ┌──────────── jarvis.service: hears the mic, NO internet ────────────┐
INMP441 ─I2S─▶ wake word "Jarvis" (Vosk) ─▶ speech to text (distil-whisper, on the Pi)
           │                                           │
           │                 built-in skills ◀─────────┤ (time, weather, to-dos, printer,
           │                 (instant, exact)          │  fish feeder, markets, volume)
           │                                           ▼  text only
MAX98357A ◀┼── voice + effects ◀── audio ──┐    127.0.0.1:8766
           │   (Piper if offline)          │           │
           └───────────────────────────────┼───────────┼─────────▶ projector HUD
                                           │           ▼
           ┌──── jarvis-bridge.service: internet, NO audio devices, holds the API key ────┐
           │      Grok chat (grok-4.20-non-reasoning)  +  Grok text to speech (your voice) │
           └──────────────────────────────────────────────────────────────────────────────┘
```

* **One breath or two:** "Jarvis, what's the weather?" works in one go; or say
  "Jarvis", wait for the chime, then ask.
* **Follow-ups:** after answering, he listens for 8 seconds for a follow-up without
  the wake word. "That will be all" ends the conversation.
* **Morning alarm:** at the set time he plays a chime, greets you with the time,
  date, weather, to-do list, printer and fish feeder status and (on weekdays) the markets, then
  listens for 30 seconds without needing the wake word.
* **Data** comes from the dashboard's own API on `127.0.0.1:8080`. He can also add items to
  your to-do list and tick them off.
* **If the internet drops,** the built-in skills keep working, he speaks in the
  offline Piper voice, and tells you his reasoning core is unavailable for anything else.

## Privacy

| Guarantee | How |
|---|---|
| The process that hears the mic has no internet | `jarvis.service` runs with `IPAddressDeny=any`, `IPAddressAllow=localhost` (enforced by the kernel) |
| Only Jarvis can open the mic | udev rule gives the capture device to the `jarvis` account only and drops desktop access |
| Browsers can't see the mic | The I2S card is hidden from PipeWire/WirePlumber; the HUD browser also runs with `--deny-permission-prompts` |
| Your voice never leaves the Pi | Wake word and speech recognition run locally; Jarvis's code refuses any non-loopback URL |
| Only text goes online | The cloud bridge accepts text only, runs as its own account with `PrivateDevices=yes` (it can't see any audio device), and only contacts `api.x.ai` |
| The API key is separate | `/etc/jarvis/xai.key` is readable by the bridge only, not by the process that hears the mic |
| No web page can use the bridge | It listens on `127.0.0.1` only and requires a custom header that browsers can't send cross-site |
| Audio is never stored | Mic audio is held in RAM only (a 10-second ring buffer) |

`sudo bash scripts/privacy-check.sh` tests all of this on the real Pi,
including a live test that the kernel blocks internet access for the sandbox.

What does go to xAI: the text of questions the built-in skills can't answer
(plus a short summary of the weather, your to-do list, printer and feeder so Grok
can answer about them), and the sentences Jarvis speaks.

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

# 4. Install everything (packages, models, services), add your xAI key, reboot
sudo bash scripts/install.sh
sudo jarvis-set-key          # paste a key from https://console.x.ai (API Keys)
sudo nano config.toml        # alarm time, how he addresses you, voice, etc.
sudo reboot

# 5. Check and tune
jarvis --check               # models, Grok key/model/voice, dashboard, audio
jarvis --test-mic            # live level meter: tune audio.mic_gain
jarvis --test-wake           # say "Jarvis" and watch it detect you
jarvis --say "Good evening, sir."

# 6. Put the HUD on the projector (as your normal user, not sudo)
bash scripts/setup-hud.sh

# 7. Verify the privacy guarantees
sudo bash scripts/privacy-check.sh
```

After a config change: `sudo systemctl restart jarvis`.
Logs: `journalctl -u jarvis -f` (voice) and `journalctl -u jarvis-bridge -f` (cloud).

### Upgrading from the offline version

```bash
cd /opt/jarvis
sudo git fetch && sudo git checkout main && sudo git pull
sudo bash scripts/install.sh     # downloads the new speech model, sets up the bridge
sudo jarvis-set-key
sudo systemctl restart jarvis
jarvis --check
sudo systemctl disable --now ollama   # optional: frees its memory if you don't go back
```

`install.sh` switches `config.toml` from `base.en` to `distil-small.en` for you.
To go back to fully offline: set `provider = "ollama"` under `[llm]` and
`engine = "piper"` under `[tts]`, then re-run `install.sh` (or check out `offline-v1`).

## Giving Jarvis a cloned voice

xAI's Custom Voices clones a voice from about a minute of natural speech. **Only
clone your own voice, or someone who has agreed to it.** xAI verifies consent
before it creates a voice.

1. Record the sample. Either read the passage from `jarvis --voice-script` into
   your phone in a quiet room (usually the best quality), or record it through
   Jarvis's own mic:
   ```bash
   jarvis --record-voice          # 75 s, saved to /var/lib/jarvis/voice-sample.wav
   sudo cp /var/lib/jarvis/voice-sample.wav ~/ && sudo chown $USER ~/voice-sample.wav
   ```
2. Upload it at [console.x.ai](https://console.x.ai) → Voice → Custom Voices and
   follow the verification steps.
3. Find its voice ID and try it:
   ```bash
   jarvis --voices
   jarvis --say "Good evening, sir. All systems are operational." --voice <id>
   ```
4. Make it his voice: `grok_voice = "<id>"` under `[tts]` in `config.toml`, then
   `sudo systemctl restart jarvis`.

`tts.effects = true` keeps the subtle "AI in the walls" processing on top of the
cloned voice; set it to `false` to hear the clone exactly as recorded.
`tts.grok_speed` sets the pace. Not cloning? `jarvis --voices` lists the built-in
voices (`rex`, `leo`, `sal` ...) to choose from.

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
* Anything else goes to Grok: "Jarvis, how long should I let epoxy cure?"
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
| Mishears words | `stt.beam_size = 5` (default) is the accurate setting; add names he gets wrong to `stt.hints`. Your to-do items, markets and printer presets are added automatically |
| Speech recognition too slow | `stt.beam_size = 2`, or `stt.model = "models/faster-whisper-base.en"` (re-run install.sh) |
| Even better recognition | `stt.model = "models/faster-whisper-small.en"` (re-run install.sh). Roughly twice as slow as distil-small |
| Voice | `tts.grok_voice` (see `jarvis --voices`), `tts.grok_speed`; the offline fallback is `tts.voice` |
| Different Grok model | `grok.model`; `jarvis --check` lists the models on your account. Non-reasoning models answer fastest |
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
  stt.py         faster-whisper speech recognition (beam search + word hints)
  tts.py         Grok voice (or Piper) + effects chain, offline fallback
  llm.py         Grok (or Ollama) chat, streamed sentence by sentence
  bridge.py      the cloud bridge service: the only part allowed online
  cloud.py       how the voice service talks to the bridge
  voice_sample.py  recording a sample for a cloned voice
  skills.py      built-in commands using the dashboard API
  persona.py     personality prompt and spoken-English helpers
  hud_server.py  HUD page + live events
hud/index.html the projector HUD (open with ?demo to preview)
scripts/       setup, install, HUD and privacy check
system/        systemd, ALSA, udev and WirePlumber files
```
