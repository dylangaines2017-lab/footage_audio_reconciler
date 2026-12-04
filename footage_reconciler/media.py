"""File discovery, probing and audio decoding (via ffmpeg/ffprobe).

Source files are only ever *read* here: ffmpeg/ffprobe open them read-only and
decoded audio is streamed to a pipe, never written next to the originals.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

VIDEO_EXTS = {
    ".mov", ".mp4", ".m4v", ".mxf", ".mts", ".m2ts", ".avi", ".mkv", ".mpg",
    ".mpeg", ".3gp", ".webm", ".insv", ".lrv",
}
AUDIO_EXTS = {
    ".wav", ".bwf", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".aac", ".ogg",
    ".opus", ".wma", ".caf",
}


class MediaError(RuntimeError):
    pass


def require_ffmpeg() -> None:
    missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        raise MediaError(
            f"Missing {', '.join(missing)}. Install with `brew install ffmpeg` "
            "(macOS) or from https://ffmpeg.org."
        )


@dataclass
class MediaFile:
    path: Path
    kind: str  # "video" | "audio"
    duration: float = 0.0
    has_audio: bool = False
    size: int = 0
    creation_time: str | None = None
    error: str | None = None
    fps: float | None = None          # video frame rate (frames/second)
    width: int | None = None
    height: int | None = None
    audio_channels: int = 0
    sample_rate: int = 48000
    level_db: float | None = None     # average loudness of the first audio track (dBFS)
    # Clock information, used only by the camera-clock fallback (see clock.py)
    start_time: float | None = None   # recording start per the device clock, seconds since 1970
    timecode: str | None = None       # start timecode (HH:MM:SS:FF), if the file has one
    dual_mono: bool = False           # stereo file whose two channels are identical

    @property
    def track_channels(self) -> int:
        """How many timeline tracks this file's audio needs."""
        return 1 if self.dual_mono else max(1, self.audio_channels)
    # populated by the analysis step
    features: np.ndarray | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return self.path.name


def _is_junk(p: Path) -> bool:
    # Hidden files and macOS AppleDouble "._" files (very common on exFAT cards)
    return any(part.startswith(".") for part in p.parts[-1:]) or p.name.startswith("._")


def scan_folder(folder: Path, exts: set[str], recursive: bool = True) -> list[Path]:
    folder = Path(folder)
    if not folder.is_dir():
        raise MediaError(f"Not a folder: {folder}")
    it = folder.rglob("*") if recursive else folder.glob("*")
    files = [
        p for p in it
        if p.is_file() and p.suffix.lower() in exts and not _is_junk(p)
        and not any(part.startswith(".") for part in p.relative_to(folder).parts[:-1])
    ]
    return sorted(files, key=lambda p: str(p).lower())


def probe(path: Path, kind: str) -> MediaFile:
    mf = MediaFile(path=path, kind=kind, size=path.stat().st_size)
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL,
        ).stdout
        info = json.loads(out)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
        mf.error = f"ffprobe failed: {getattr(e, 'stderr', '') or e}".strip()
        return mf

    streams = info.get("streams", [])
    fmt = info.get("format", {})
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    mf.has_audio = bool(audio_streams)
    durations = [fmt.get("duration")] + [s.get("duration") for s in audio_streams]
    for d in durations:
        try:
            if d is not None and float(d) > 0:
                mf.duration = float(d)
                break
        except ValueError:
            pass
    if audio_streams:
        a0 = audio_streams[0]
        mf.audio_channels = int(a0.get("channels") or 1)
        mf.sample_rate = int(a0.get("sample_rate") or 48000)
    video_streams = [s for s in streams if s.get("codec_type") == "video"
                     and not (s.get("disposition") or {}).get("attached_pic")]
    if video_streams:
        v0 = video_streams[0]
        mf.width, mf.height = v0.get("width"), v0.get("height")
        for key in ("avg_frame_rate", "r_frame_rate"):
            fps = _ratio(v0.get(key))
            if fps and 1 <= fps <= 1000:
                mf.fps = fps
                break
    tags = fmt.get("tags", {}) or {}
    mf.creation_time = tags.get("creation_time") or tags.get("date")
    mf.start_time = _start_time(tags, mf.sample_rate)
    for st in [fmt] + streams:
        tc = (st.get("tags") or {}).get("timecode")
        if tc:
            mf.timecode = tc
            break
    return mf


def _start_time(tags: dict, sample_rate: int) -> float | None:
    """When the recording started, per the device's own clock (which may be wrong).

    Broadcast WAV (most pro recorders) stores the start as a date plus a
    sample-accurate count of samples since midnight; cameras store an ISO
    creation_time. Times are treated as plain clock readings, without time zones."""
    from datetime import datetime, timezone

    def epoch(dt: datetime) -> float:
        return dt.replace(tzinfo=timezone.utc).timestamp()

    date = (tags.get("date") or "").strip()
    try:
        if date and tags.get("time_reference") not in (None, "") and sample_rate:
            day = datetime.strptime(date[:10].replace(":", "-").replace("/", "-"), "%Y-%m-%d")
            return epoch(day) + int(tags["time_reference"]) / sample_rate
        ct = (tags.get("creation_time") or "").strip()
        if date and len(ct) == 8 and ct.count(":") == 2:  # BWF origination time only
            return epoch(datetime.strptime(f"{date[:10]} {ct}", "%Y-%m-%d %H:%M:%S"))
        if "T" in ct or " " in ct:  # ISO date-time, e.g. 2020-03-18T07:23:54.000000Z
            return epoch(datetime.fromisoformat(ct.replace("Z", "")[:26]))
    except ValueError:
        pass
    return None


def _ratio(text: str | None) -> float | None:
    try:
        num, _, den = (text or "").partition("/")
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None


def decode_audio(path: Path, sr: int, start: float | None = None,
                 duration: float | None = None) -> np.ndarray:
    """Decode the first audio stream to mono float32 at `sr` Hz."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{max(0.0, start):.6f}"]
    cmd += ["-i", str(path)]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-map", "0:a:0", "-vn", "-sn", "-dn", "-ac", "1", "-ar", str(sr),
            "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise MediaError(proc.stderr.decode(errors="replace").strip() or "ffmpeg failed")
    return np.frombuffer(proc.stdout, dtype=np.float32)
