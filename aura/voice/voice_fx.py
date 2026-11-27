"""TARS-style voice colouring for synthesized speech.

Not a voice clone: an original processing chain over whatever Windows
voice is selected, aiming at "deep, calm, slightly mechanical, still easy
to understand". In order: low-mid warmth, two short feed-forward combs (a
boxy, metallic body resonance), a gentle top-end roll-off (speaker-grille
feel), and soft saturation for an even, confident level. Every stage is
length-preserving, so lip-sync timing is unchanged. ``amount`` (0..100)
scales the whole chain; 0 returns the input untouched.
"""
from __future__ import annotations

import numpy as np


def _box_lowpass(x: np.ndarray, width: int) -> np.ndarray:
    if width <= 1:
        return x
    kernel = np.ones(width, dtype=np.float32) / width
    return np.convolve(x, kernel, mode="same")


def tars_voice(samples: np.ndarray, rate: int, amount: float = 45) -> np.ndarray:
    a = max(0.0, min(1.0, float(amount) / 100))
    if a == 0.0 or len(samples) == 0:
        return samples
    x = samples.astype(np.float32) / 32768.0
    peak_in = float(np.max(np.abs(x))) or 1.0

    # Warmth: blend in a low-passed copy (~900 Hz).
    y = x + 0.35 * a * _box_lowpass(x, max(2, rate // 900))

    # Metallic body: two short combs (~2.3 ms and ~0.8 ms).
    for delay_s, gain in ((0.0023, 0.30), (0.0008, 0.16)):
        d = max(1, int(rate * delay_s))
        src = y.copy()
        y[d:] += gain * a * src[:-d]

    # Grille roll-off: blend towards a ~6 kHz low-pass.
    y = (1 - 0.55 * a) * y + 0.55 * a * _box_lowpass(y, max(2, rate // 6000))

    # Soft saturation for a level, confident delivery; keep the original peak.
    drive = 1.0 + 1.4 * a
    peak = float(np.max(np.abs(y))) or 1.0
    y = np.tanh(y / peak * drive) / np.tanh(drive) * min(0.95, peak_in * 1.05)
    return np.clip(y * 32767.0, -32768, 32767).astype(np.int16)
