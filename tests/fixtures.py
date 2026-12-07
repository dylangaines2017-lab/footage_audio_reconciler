"""Generate synthetic "shoot" media: recorder files + camera clips with
degraded scratch audio, so the matcher can be tested end-to-end."""
from __future__ import annotations

import subprocess
import wave
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

SR = 48000

# Recorder clock: correct. Camera clock: set years wrong (like the real shoot),
# and it only stamps whole seconds.
REC_DAY = datetime(2026, 10, 10)
CAMERA_CLOCK_ERROR = timedelta(days=2397, hours=6, minutes=41, seconds=52.4)


def rec_time(hh: int, mm: int, ss: float) -> datetime:
    return REC_DAY + timedelta(hours=hh, minutes=mm, seconds=ss)


def camera_stamp(recorder_time: datetime) -> str:
    """What the camera writes as creation_time when it starts recording at that moment."""
    t = recorder_time - CAMERA_CLOCK_ERROR
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def bwf_stamp(path: Path, start: datetime) -> None:
    """Add a Broadcast WAV start time (date + sample-accurate time reference), like a pro recorder."""
    tmp = path.with_name(path.stem + "_bwf.wav")
    since_midnight = (start - start.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-c", "copy",
                    "-write_bext", "1", "-metadata", f"origination_date={start:%Y-%m-%d}",
                    "-metadata", f"origination_time={start:%H:%M:%S}",
                    "-metadata", f"time_reference={round(since_midnight * SR)}", str(tmp)], check=True)
    tmp.replace(path)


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


def add_ixml(path: Path, scene: str, take: str) -> None:
    """Append an iXML chunk with a scene and take, as Sound Devices / Zoom F-series do."""
    body = (f'<?xml version="1.0" encoding="UTF-8"?><BWFXML><IXML_VERSION>1.5</IXML_VERSION>'
            f"<SCENE>{scene}</SCENE><TAKE>{take}</TAKE><NOTE></NOTE></BWFXML>").encode()
    if len(body) % 2:
        body += b" "
    data = bytearray(path.read_bytes())
    data += b"iXML" + len(body).to_bytes(4, "little") + body
    data[4:8] = (len(data) - 8).to_bytes(4, "little")
    path.write_bytes(bytes(data))


def make_video(path: Path, audio: np.ndarray | None, tmp: Path,
               started: datetime | None = None) -> None:
    dur = (len(audio) / SR) if audio is not None else 5.0
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi",
           "-i", f"testsrc=size=160x90:rate=24:duration={dur:.3f}"]
    if audio is not None:
        wav = tmp / (path.stem + "_cam.wav")
        write_wav(wav, audio)
        cmd += ["-i", str(wav), "-c:a", "aac", "-b:a", "128k", "-shortest"]
    if started is not None:
        cmd += ["-metadata", f"creation_time={camera_stamp(started)}"]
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
    bwf_stamp(adir / "ZOOM0001.WAV", rec_time(10, 0, 0))
    # A lavalier recording of take 1 (different mic), started 1.5 s after the boom
    lav = camera_mic(take1, seed=9)[int(1.5 * SR):] * 2.5
    write_wav(adir / "ZOOM0001_LAV.WAV", lav)
    bwf_stamp(adir / "ZOOM0001_LAV.WAV", rec_time(10, 0, 1.5))
    write_wav(tmp / "z2.wav", take2)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp / "z2.wav"),
                    "-b:a", "192k", str(adir / "ZOOM0002.mp3")], check=True)
    (tmp / "z2.wav").unlink()
    write_wav(adir / "ROOMTONE.WAV", unrelated_rec)
    bwf_stamp(adir / "ROOMTONE.WAV", rec_time(12, 0, 0))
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
    for f in tdir.iterdir():
        bwf_stamp(f, rec_time(10, 15, 0))
        add_ixml(f, "12A", "003")  # scene/take entered on the recorder

    s = lambda a, b: slice(int(a * SR), int(b * SR))  # noqa: E731
    make_video(vdir / "C0001.MP4", camera_mic(take1[s(20, 50)], 11), tmp, rec_time(10, 0, 20))
    # Camera rolled 3 s before the recorder: pad the front with other noise
    pre = 0.02 * np.random.default_rng(5).standard_normal(int(3 * SR)).astype(np.float32)
    make_video(vdir / "C0002.MP4", camera_mic(np.concatenate([pre, take2[s(0, 40)]]), 12), tmp)
    # Audible camera audio, no matching recording. Its clock time falls inside ROOMTONE,
    # but the clock fallback is only for clips with *silent* camera audio: it must stay unmatched.
    make_video(vdir / "C0003.MP4", camera_mic(unrelated_cam, 13), tmp, rec_time(12, 0, 10))
    make_video(vdir / "C0004_NOAUDIO.MP4", None, tmp)                    # no audio track
    make_video(vdir / "CARD_B" / "C0001.MP4", camera_mic(take1[s(70, 100)], 14), tmp,
               rec_time(10, 1, 10))  # dup name
    make_video(vdir / "C0005.MP4", camera_mic(take3[s(12, 42)], 15), tmp, rec_time(10, 15, 12))
    # camera mic switched off: only a whisper of noise (like the real -79 dB clips)
    # -> placed by the camera clock, 40 s into take 251004_101500
    make_video(vdir / "C0006_SILENTCAM.MP4", 1e-5 * camera_mic(take3[s(40, 60)], 16), tmp,
               rec_time(10, 15, 40))
    # silent too, but no recorder was rolling at that time: stays unmatched
    make_video(vdir / "C0007_SILENTCAM_NOREC.MP4", 1e-5 * camera_mic(take1[s(0, 15)], 17), tmp,
               rec_time(13, 0, 0))
    tmp.rmdir()

    return {
        "C0001.MP4": {"ZOOM0001.WAV": 20.0, "ZOOM0001_LAV.WAV": 18.5},
        "C0002.MP4": {"ZOOM0002.mp3": -3.0},
        "CARD_B/C0001.MP4": {"ZOOM0001.WAV": 70.0, "ZOOM0001_LAV.WAV": 68.5},
        "C0005.MP4": {"251004_101500/251004_101500_Tr1.WAV": 12.0,
                      "251004_101500/251004_101500_Tr2.WAV": 12.0,
                      "251004_101500/251004_101500_TrLR.WAV": 12.0},
        # placed by camera clock (approximate), not by sound
        "C0006_SILENTCAM.MP4": {"251004_101500/251004_101500_Tr1.WAV": 40.0,
                                "251004_101500/251004_101500_Tr2.WAV": 40.0,
                                "251004_101500/251004_101500_TrLR.WAV": 40.0},
        "unmatched_video": {"C0003.MP4", "C0004_NOAUDIO.MP4", "C0007_SILENTCAM_NOREC.MP4"},
        "unmatched_audio": {"ROOMTONE.WAV"},
    }
