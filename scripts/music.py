"""Finds the hit (where the song opens up) and the beats after it. Times are always in seconds from the start of the video."""
import subprocess

import numpy as np

SR = 22050
HOP = 256


def envelope(path, start, seconds):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(seconds), "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    if len(x) < SR * 4: raise SystemExit("The song (from music_start) is shorter than 4 seconds or has no audio.")
    n = 1024; fr = np.lib.stride_tricks.sliding_window_view(np.pad(x, (n // 2, n // 2)), n)[::HOP] * np.hanning(n); S = np.log1p(40 * np.abs(np.fft.rfft(fr, axis=1)))
    flux = np.maximum(np.diff(S, axis=0, prepend=S[:1]), 0).mean(1); low = np.maximum(np.diff(S[:, 1:8], axis=0, prepend=S[:1, 1:8]), 0).mean(1)
    return flux / (flux.max() + 1e-9) + .6 * low / (low.max() + 1e-9), (fr ** 2).mean(1) ** .5


def analyse(path, start=0, seconds=14, hit=None):
    """Returns (hit, beats). Pass hit to keep a chosen one and only look for beats."""
    f, rms = envelope(path, start, seconds); t = np.arange(len(f)) * HOP / SR; dur = t[-1]; k = int(.09 * SR / HOP)
    peaks = [i for i in range(k, len(f) - k) if f[i] == f[i - k:i + k + 1].max() and f[i] > f[max(0, i - 8 * k):i + 8 * k].mean() * 1.35]
    if hit is None:  # the strongest attack that is followed by a louder passage
        w = int(.8 * SR / HOP); ok = [i for i in peaks if max(3.5, .3 * dur) <= t[i] <= min(.62 * dur, dur - 5)]
        hit = float(t[max(ok, key=lambda i: f[i] + 2.5 * (rms[i:i + w].mean() - rms[max(0, i - w):i].mean()) / (rms.max() + 1e-9))]) if ok else .47 * dur
    return round(hit, 3), [round(float(t[i]), 3) for i in peaks if hit + .3 < t[i] < dur - .6]


def steady(hit, seconds, bpm=120):
    """Beats for a silent version: the song is added later in the app."""
    step = 60 / bpm; return hit, [round(hit + step * k, 3) for k in range(1, int((seconds - .6 - hit) / step) + 1)]
