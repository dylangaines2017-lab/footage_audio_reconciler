"""Generate synthetic "shoot" media: recorder files + camera clips with
degraded scratch audio, so the matcher can be tested end-to-end."""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48000


def scene(seconds: float, seed: int) -> np.ndarray:
    """Speech-ish audio: noise bursts through random resonances with syllable-like envelopes."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    out = np.zeros(n, np.float32)
    t = 0
    while t < n:
        length = int(rng.uniform(0.08, 0.4) * SR)
        gap = int(rng.exponential(0.15) * SR)
        seg = rng.standard_normal(length).astype(np.float32)
        spec = np.fft.rfft(seg)
        f = np.fft.rfftfreq(length, 1 / SR)
        shape = sum(np.exp(-((f - rng.uniform(200, 3500)) / rng.uniform(80, 400)) ** 2) for _ in range(3))
        seg = np.fft.irfft(spec * shape, length).astype(np.float32)
        seg *= np.hanning(length).astype(np.float32) * rng.uniform(0.2, 1.0)
        end = min(n, t + length)
        out[t:end] += seg[: end - t]
        t += length + gap
    return out / (np.abs(out).max() + 1e-9) * 0.8


def camera_mic(x: np.ndarray, seed: int) -> np.ndarray:
    """Make it sound like a cheap on-camera mic: different EQ, gain, room noise."""
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    eq = 1 / (1 + (f / 2500) ** 2) * (1 + 0.6 * np.sin(f / 700))
    y = np.fft.irfft(spec * eq, len(x)).astype(np.float32) * 0.3
    y += 0.02 * rng.standard_normal(len(x)).astype(np.float32)
    return y


def write_wav(path: Path, x: np.ndarray) -> None:
    """Write mono (n,) or multi-channel (n, channels) audio."""
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if x.ndim == 1 else x.shape[1])
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def make_video(path: Path, audio: np.ndarray | None, tmp: Path) -> None:
    dur = (len(audio) / SR) if audio is not None else 5.0
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi",
           "-i", f"testsrc=size=160x90:rate=24:duration={dur:.3f}"]
    if audio is not None:
        wav = tmp / (path.stem + "_cam.wav")
        write_wav(wav, audio)
        cmd += ["-i", str(wav), "-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    if audio is not None:
        wav.unlink()


def build(root: Path) -> dict:
    """Create root/Video and root/Audio. Returns expected results."""
    vdir, adir, tmp = root / "Video", root / "Audio", root / "tmp"
    for d in (vdir, adir, tmp, vdir / "CARD_B"):
        d.mkdir(parents=True, exist_ok=True)

    take1 = scene(120, seed=1)
    take2 = scene(90, seed=2)
    unrelated_rec = scene(60, seed=3)
    unrelated_cam = scene(25, seed=4)

    write_wav(adir / "ZOOM0001.WAV", take1)
    # A lavalier recording of take 1 (different mic), started 1.5 s after the boom
    lav = camera_mic(take1, seed=9)[int(1.5 * SR):] * 2.5
    write_wav(adir / "ZOOM0001_LAV.WAV", lav)
    write_wav(tmp / "z2.wav", take2)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp / "z2.wav"),
                    "-b:a", "192k", str(adir / "ZOOM0002.mp3")], check=True)
    (tmp / "z2.wav").unlink()
    write_wav(adir / "ROOMTONE.WAV", unrelated_rec)
    (adir / "._ZOOM0001.WAV").write_bytes(b"\x00junk")  # macOS AppleDouble file: must be ignored

    # A multi-track recorder take, laid out like a Zoom: one folder per take with
    # Tr1 (mic in use), Tr2 (unused input: silence) and TrLR (a dual-mono mix).
    take3 = scene(70, seed=6)
    tdir = adir / "251004_101500"
    tdir.mkdir()
    write_wav(tdir / "251004_101500_Tr1.WAV", take3)
    hiss = 1e-5 * np.random.default_rng(7).standard_normal(len(take3)).astype(np.float32)
    write_wav(tdir / "251004_101500_Tr2.WAV", hiss)
    write_wav(tdir / "251004_101500_TrLR.WAV", np.stack([take3 * 0.7, take3 * 0.7], axis=1))

    s = lambda a, b: slice(int(a * SR), int(b * SR))  # noqa: E731
    make_video(vdir / "C0001.MP4", camera_mic(take1[s(20, 50)], 11), tmp)
    # Camera rolled 3 s before the recorder: pad the front with other noise
    pre = 0.02 * np.random.default_rng(5).standard_normal(int(3 * SR)).astype(np.float32)
    make_video(vdir / "C0002.MP4", camera_mic(np.concatenate([pre, take2[s(0, 40)]]), 12), tmp)
    make_video(vdir / "C0003.MP4", camera_mic(unrelated_cam, 13), tmp)  # no recorder audio
    make_video(vdir / "C0004_NOAUDIO.MP4", None, tmp)                    # no audio track
    make_video(vdir / "CARD_B" / "C0001.MP4", camera_mic(take1[s(70, 100)], 14), tmp)  # dup name
    make_video(vdir / "C0005.MP4", camera_mic(take3[s(12, 42)], 15), tmp)
    # camera mic switched off: only a whisper of noise (like the real -79 dB clips)
    make_video(vdir / "C0006_SILENTCAM.MP4", 1e-5 * camera_mic(take3[s(40, 60)], 16), tmp)
    tmp.rmdir()

    return {
        "C0001.MP4": {"ZOOM0001.WAV": 20.0, "ZOOM0001_LAV.WAV": 18.5},
        "C0002.MP4": {"ZOOM0002.mp3": -3.0},
        "CARD_B/C0001.MP4": {"ZOOM0001.WAV": 70.0, "ZOOM0001_LAV.WAV": 68.5},
        "C0005.MP4": {"251004_101500/251004_101500_Tr1.WAV": 12.0,
                      "251004_101500/251004_101500_Tr2.WAV": 12.0,
                      "251004_101500/251004_101500_TrLR.WAV": 12.0},
        "unmatched_video": {"C0003.MP4", "C0004_NOAUDIO.MP4", "C0006_SILENTCAM.MP4"},
        "unmatched_audio": {"ROOMTONE.WAV"},
    }
