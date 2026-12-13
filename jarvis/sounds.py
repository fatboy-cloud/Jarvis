"""Synthesised interface sounds (generated in code, no audio files needed)."""
import numpy as np

RATE = 22050


def _note(freq, dur, vol=0.3, decay=6.0, rate=RATE):
    t = np.arange(int(rate * dur)) / rate
    env = np.minimum(t / 0.008, 1.0) * np.exp(-decay * t)
    # a soft glassy tone: fundamental plus a quiet octave and twelfth
    wave = (np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t)
            + 0.1 * np.sin(6 * np.pi * freq * t))
    return (vol * env * wave).astype(np.float32)


def _sequence(notes, gap, rate=RATE):
    total = int(rate * (gap * (len(notes) - 1) + max(d for _, d in notes))) + 1
    out = np.zeros(total, np.float32)
    for i, (f, d) in enumerate(notes):
        n = _note(f, d, rate=rate)
        s = int(i * gap * rate)
        out[s:s + len(n)] += n
    return out / max(1.0, float(np.max(np.abs(out))) / 0.8)


def listening(rate=RATE):
    """Short rising two-note blip: 'I'm listening'."""
    return _sequence([(988, 0.18), (1480, 0.25)], 0.07, rate)


def done(rate=RATE):
    """Falling blip: conversation closed."""
    return _sequence([(1480, 0.15), (988, 0.25)], 0.07, rate) * 0.6


def alarm(rate=RATE):
    """Gentle rising arpeggio, played three times before the morning briefing."""
    one = _sequence([(523, 0.6), (659, 0.6), (784, 0.6), (1047, 0.9)], 0.16, rate)
    pause = np.zeros(int(rate * 0.5), np.float32)
    return np.concatenate([one * 0.5, pause, one * 0.7, pause, one * 0.9, pause])
