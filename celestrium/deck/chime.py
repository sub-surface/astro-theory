"""Notification sounds, synthesised here (no samples, no synth library).

A soft struck-glass timbre: each note is a sum of inharmonic partials (ratios of a small resonant bowl), each with
its own exponential decay, a 6 ms raised-cosine attack so nothing clicks, a gentle one-pole low-pass, a slow
stereo detune for width, and a short diffuse tail (exponentially decaying filtered noise convolved in). Quiet by
design: peak -12 dBFS.

  alert   two notes rising a major sixth (A4 -> F#5), 140 ms apart: something to look at.
  urgent  three falling notes in a minor triad, lower register: a supernova-neutrino alert.
  soft    one low note: a job finished.
Files are rendered once to data/deck/sounds/*.wav and played asynchronously (winsound on Windows; afplay/aplay
elsewhere). Off by default; toggled in settings.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

from .paths import ROOT, SOUNDS  # noqa: F401
DIR = SOUNDS
SR = 44100
PARTIALS = [(1.0, 1.0, 1.0), (2.32, 0.42, 0.55), (4.25, 0.20, 0.32), (6.63, 0.09, 0.2), (9.38, 0.04, 0.13)]
#           (frequency ratio, amplitude, decay time as a fraction of the note's base decay)

NOTES = {
    "alert": [(440.00, 0.00, 1.0), (739.99, 0.14, 0.85)],
    "urgent": [(392.00, 0.00, 1.0), (311.13, 0.22, 0.9), (261.63, 0.44, 1.1)],
    "soft": [(329.63, 0.00, 0.8)],
}


def _note(f0: float, dur: float, base_decay: float, detune: float) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    y = np.zeros_like(t)
    for ratio, amp, dec in PARTIALS:
        f = f0 * ratio
        if f > 9000:
            continue
        y += amp * np.sin(2 * np.pi * (f + detune) * t + ratio) * np.exp(-t / (base_decay * dec))
    att = int(0.006 * SR)
    y[:att] *= 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, att))
    return y


def _fftconv(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Full linear convolution via the FFT (numpy only, so the deck needs no scipy)."""
    n = len(x) + len(h) - 1
    m = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(h, m), m)[:n]


def _lowpass(x: np.ndarray, fc: float) -> np.ndarray:
    """One-pole low-pass y[n] = (1-a) x[n] + a y[n-1], applied as its impulse response (1-a) a^n, truncated
    where it falls below 1e-9."""
    a = np.exp(-2 * np.pi * fc / SR)
    h = (1 - a) * a ** np.arange(int(np.ceil(np.log(1e-9) / np.log(a))) + 1)
    return _fftconv(x, h)[: len(x)]


def render(name: str) -> np.ndarray:
    notes = NOTES[name]
    total = max(off for _, off, _ in notes) + 2.4
    out = np.zeros((int(total * SR), 2))
    for f0, off, dec in notes:
        i0 = int(off * SR)
        for ch, det in ((0, -0.7), (1, 0.7)):
            n = _note(f0, total - off, 0.9 * dec, det)
            out[i0:i0 + len(n), ch] += n
    rng = np.random.default_rng(7)
    ir_t = np.arange(int(1.1 * SR)) / SR
    for ch in (0, 1):
        ir = rng.standard_normal(len(ir_t)) * np.exp(-ir_t / 0.32)
        ir = _lowpass(ir, 3500)
        ir /= np.sqrt(np.sum(ir ** 2))
        wet = _fftconv(out[:, ch], ir)[: len(out)]
        out[:, ch] = _lowpass(0.78 * out[:, ch] + 0.22 * wet, 5200)
    fade = int(0.3 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return out / np.max(np.abs(out)) * 10 ** (-12 / 20)


def path(name: str) -> Path:
    p = DIR / f"{name}.wav"
    if not p.exists():
        DIR.mkdir(parents=True, exist_ok=True)
        pcm = (render(name) * 32767).astype("<i2")
        with wave.open(str(p), "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes(pcm.tobytes())
    return p


def play(name: str = "alert") -> bool:
    """Play asynchronously; returns False if no audio route exists. Never raises."""
    try:
        p = path(name)
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        for player in ("afplay", "paplay", "aplay"):
            if shutil.which(player):
                subprocess.Popen([player, str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
    except Exception:  # noqa: BLE001 - a missing sound must never break the instrument
        return False
    return False
