"""Audio-waveform synchronisation (the same idea as Premiere's "Synchronize →
Audio"): find the time offset at which a camera's scratch audio best lines up
with an external recording, and how confident we are that it is a real match.

Two stages:
  1. Coarse search over every possible offset, using compact multi-band
     onset features (100 frames/s). These are robust to the camera mic and
     the recorder mic sounding different (EQ, gain, noise floor).
  2. Fine refinement around the coarse offset using the raw waveforms and
     GCC-PHAT cross-correlation, giving sub-millisecond precision.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .media import decode_audio

FEATURE_SR = 8000         # decode rate for feature extraction
HOP = 80                  # 8000 / 80 = 100 feature frames per second
FPS = FEATURE_SR / HOP
NFFT = 512
N_BANDS = 8
REFINE_SR = 16000
REFINE_MARGIN = 0.25      # seconds either side of the coarse offset to search
REFINE_WINDOW = 20.0      # seconds of audio used for fine refinement

_window = np.hanning(NFFT).astype(np.float32)
_freqs = np.fft.rfftfreq(NFFT, 1 / FEATURE_SR)
_edges = np.geomspace(120, 3800, N_BANDS + 1)
_band_bins = [np.where((_freqs >= lo) & (_freqs < hi))[0] for lo, hi in zip(_edges[:-1], _edges[1:])]


def compute_features(signal: np.ndarray) -> np.ndarray:
    """Return a (frames, N_BANDS) float32 array of normalised onset features."""
    n_frames = 1 + max(0, (len(signal) - NFFT) // HOP)
    if len(signal) < NFFT:
        return np.zeros((0, N_BANDS), dtype=np.float32)
    energies = np.empty((n_frames, N_BANDS), dtype=np.float32)
    chunk = 8192  # frames per chunk, keeps memory bounded for multi-hour files
    for start in range(0, n_frames, chunk):
        stop = min(n_frames, start + chunk)
        idx = (np.arange(start, stop)[:, None] * HOP) + np.arange(NFFT)[None, :]
        frames = signal[idx] * _window
        power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        for b, bins in enumerate(_band_bins):
            energies[start:stop, b] = power[:, bins].sum(axis=1)

    floor = energies.mean(axis=0, keepdims=True) * 1e-2 + 1e-10
    log_e = np.log(energies + floor)
    onset = np.diff(log_e, axis=0, prepend=log_e[:1])  # gain-invariant
    onset -= onset.mean(axis=0, keepdims=True)
    std = onset.std(axis=0, keepdims=True)
    onset /= np.where(std > 1e-8, std, 1.0)
    return onset.astype(np.float32)


def extract_features(path: Path) -> np.ndarray:
    return compute_features(decode_audio(path, FEATURE_SR))


def loudness_db(signal: np.ndarray) -> float:
    """Average loudness in dBFS (RMS)."""
    if not len(signal):
        return -200.0
    return float(10 * np.log10(np.mean(np.square(signal, dtype=np.float64)) + 1e-20))


def extract_features_and_level(path: Path) -> tuple[np.ndarray, float]:
    signal = decode_audio(path, FEATURE_SR)
    return compute_features(signal), loudness_db(signal)


def is_dual_mono(path: Path, seconds: float = 60.0) -> bool:
    """True when a stereo file carries the same signal on both channels (common for
    recorder "LR" mix files and some cameras): it then needs one track, not two."""
    import subprocess
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-t", f"{seconds}", "-map", "0:a:0",
         "-ar", str(FEATURE_SR), "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"],
        capture_output=True, stdin=subprocess.DEVNULL)
    x = np.frombuffer(proc.stdout, np.float32)
    if proc.returncode or len(x) < 2 * FEATURE_SR or len(x) % 2:
        return False
    left, right = x[0::2].astype(np.float64), x[1::2].astype(np.float64)
    if np.allclose(left, right, atol=1e-4):
        return True
    if left.std() < 1e-6 or right.std() < 1e-6:
        return False
    return bool(np.corrcoef(left, right)[0, 1] > 0.999
                and abs(loudness_db(left) - loudness_db(right)) < 0.5)


@dataclass
class SyncResult:
    offset: float        # seconds: video t=0 occurs at this time in the audio file
    confidence: float    # robust z-score of the correlation peak (higher = surer)
    similarity: float    # 0..1-ish correlation strength at the peak
    distinctness: float  # peak / best competing peak elsewhere (>1.0)
    overlap: float       # seconds of overlap between the two files at this offset
    refined: bool = False


def coarse_sync(video_feat: np.ndarray, audio_feat: np.ndarray,
                min_overlap_s: float = 5.0) -> SyncResult | None:
    tv, ta = len(video_feat), len(audio_feat)
    if tv < FPS or ta < FPS:  # less than a second of usable audio
        return None
    n = 1 << int(np.ceil(np.log2(tv + ta)))
    va = np.fft.rfft(audio_feat, n, axis=0)
    vv = np.fft.rfft(video_feat, n, axis=0)
    full = np.fft.irfft((va * np.conj(vv)).sum(axis=1), n)
    # lag k = audio frame index aligned with video frame 0, k in [-(tv-1), ta-1]
    corr = np.concatenate([full[n - (tv - 1):], full[:ta]])
    lags = np.arange(-(tv - 1), ta)
    overlap = np.minimum(ta, lags + tv) - np.maximum(0, lags)

    min_ov = max(1.0, min(min_overlap_s, 0.8 * min(tv, ta) / FPS)) * FPS
    valid = overlap >= min_ov
    if not valid.any():
        return None
    corr, lags, overlap = corr[valid], lags[valid], overlap[valid]

    # Normalise so that, for unrelated audio, scores are ~unit variance at
    # every lag regardless of how much the files overlap.
    score = corr / np.sqrt(overlap * N_BANDS)
    med = np.median(score)
    mad = np.median(np.abs(score - med)) * 1.4826 + 1e-9
    z = (score - med) / mad

    best = int(np.argmax(z))
    guard = int(FPS)  # ignore +/- 1 s around the peak when finding a rival
    rival_mask = np.ones(len(z), dtype=bool)
    rival_mask[max(0, best - guard): best + guard + 1] = False
    rival = z[rival_mask].max() if rival_mask.any() else 0.0

    return SyncResult(
        offset=lags[best] / FPS,
        confidence=float(z[best]),
        similarity=float(corr[best] / (overlap[best] * N_BANDS)),
        distinctness=float(z[best] / rival) if rival > 0 else float("inf"),
        overlap=float(overlap[best] / FPS),
    )


def _gcc_phat(ref: np.ndarray, search: np.ndarray, max_lag: int) -> tuple[int, float]:
    """Return (lag, peak_strength) where search[lag:lag+len(ref)] ~ ref."""
    n = 1 << int(np.ceil(np.log2(len(ref) + len(search))))
    r = np.fft.rfft(search, n) * np.conj(np.fft.rfft(ref, n))
    r /= np.abs(r) + 1e-12
    cc = np.fft.irfft(r, n)
    lag = int(np.argmax(cc[: max_lag + 1]))
    # Measure the noise floor over *all* lags, not just the narrow search window:
    # real room audio smears the peak over a few ms, which inflates a local median.
    noise = np.median(np.abs(cc)) + 1e-12
    return lag, float(cc[lag] / noise)


def refine_sync(video_path: Path, audio_path: Path, coarse: SyncResult,
                video_dur: float, audio_dur: float) -> SyncResult:
    off = coarse.offset
    ov_start = max(0.0, -off)
    ov_end = min(video_dur, audio_dur - off)
    span = ov_end - ov_start
    if span < 1.0:
        return coarse
    win = min(REFINE_WINDOW, span - 2 * REFINE_MARGIN) if span > 4 * REFINE_MARGIN else span
    t0 = ov_start + (span - win) / 2  # middle of the overlapping region
    try:
        v = decode_audio(video_path, REFINE_SR, t0, win)
        a_start = t0 + off - REFINE_MARGIN
        a = decode_audio(audio_path, REFINE_SR, a_start, win + 2 * REFINE_MARGIN)
    except Exception:
        return coarse
    if a_start < 0:  # ffmpeg clamps a negative seek to 0; pad to keep alignment
        a = np.concatenate([np.zeros(int(round(-a_start * REFINE_SR)), np.float32), a])
    if len(v) < REFINE_SR // 2 or len(a) <= len(v):
        return coarse
    max_lag = min(len(a) - len(v), int(2 * REFINE_MARGIN * REFINE_SR))
    lag, strength = _gcc_phat(v, a, max_lag)
    if strength < 8.0:  # no clear fine peak; trust the coarse result
        return coarse
    return SyncResult(
        offset=off - REFINE_MARGIN + lag / REFINE_SR,
        confidence=coarse.confidence,
        similarity=coarse.similarity,
        distinctness=coarse.distinctness,
        overlap=coarse.overlap,
        refined=True,
    )
