"""Record a clean voice sample to clone in xAI's Custom Voices.

    jarvis --voice-script        print the passage to read
    jarvis --record-voice        record it through Jarvis's microphone

xAI clones a voice from about a minute of natural speech (up to 120 seconds).
Only clone your own voice, or the voice of someone who has agreed to it; xAI
verifies consent before a custom voice is created.
"""
import time
import wave

import numpy as np

SCRIPT = """\
Good morning. It is a quarter past seven, and the house is quiet for now.
Outside, the sky is pale grey, with a light wind from the west and a chance of rain this afternoon.
Your list for today is short: collect the parcel, order more filament, and call the garage about the brakes.

The printer finished overnight. Fourteen hours, two hundred and six layers, and not a single failure.
I took the liberty of turning the bed heater off. Someone has to keep an eye on the electricity bill.

Would you like the markets? The Nasdaq is up a little, the Dow is flat, and Bitcoin is doing what Bitcoin does.
If you are planning to work late again, may I suggest dinner first? Just a thought.

Very good. I will be here if you need anything. Shall I turn the lights up, or would you prefer another five minutes?
"""

RATE = 48000


def record(cfg, path, seconds=75):
    import sounddevice as sd

    a = cfg["audio"]
    device = None if a["input_device"] in (None, "", "default") else a["input_device"]
    channels, index = int(a["mic_channels"]), int(a["mic_channel_index"])
    print("Read this out loud, at your normal pace, in a quiet room:\n")
    print(SCRIPT)
    print("Tips: about an arm's length from the mic, no music or TV, natural expression.")
    print(f"Recording for {seconds} seconds (Ctrl+C to stop early).")
    for n in (3, 2, 1):
        print(f"  {n}...", flush=True)
        time.sleep(1)
    print("  Go!\n", flush=True)
    chunks = []
    try:
        with sd.InputStream(samplerate=RATE, channels=channels, dtype="float32",
                            device=device) as stream:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                data, _ = stream.read(RATE // 10)
                chunks.append(data[:, index].copy())
                left = int(end - time.monotonic())
                level = float(np.sqrt(np.mean(np.square(chunks[-1] * float(a["mic_gain"])))))
                print(f"\r  {left:3d}s left  level {'#' * int(min(level, 0.5) * 80):<40}",
                      end="", flush=True)
    except KeyboardInterrupt:
        pass
    print()
    audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    if len(audio) < RATE * 10:
        print("That was under 10 seconds; nothing saved.")
        return None
    audio -= float(np.mean(audio))                     # remove DC offset
    peak = float(np.max(np.abs(audio))) or 1.0
    audio = audio * (0.89 / peak)                      # normalise to about -1 dBFS
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    print(f"Saved {len(audio) / RATE:.0f} seconds to {path}")
    return path
