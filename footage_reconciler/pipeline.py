"""Analysis: scan both folders, fingerprint every file, and pair them up."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .media import AUDIO_EXTS, VIDEO_EXTS, MediaFile, probe, require_ffmpeg, scan_folder
from .sync import SyncResult, coarse_sync, extract_features, refine_sync

DEFAULT_THRESHOLD = 9.0

# progress(stage, done, total, message)
ProgressFn = Callable[[str, int, int, str], None]


def _noop(*_a) -> None:
    pass


@dataclass
class Match:
    audio: MediaFile
    result: SyncResult


@dataclass
class Analysis:
    video_dir: Path
    audio_dir: Path
    videos: list[MediaFile]
    audios: list[MediaFile]
    matches: dict[Path, list[Match]] = field(default_factory=dict)   # video path -> matches
    reasons: dict[Path, str] = field(default_factory=dict)            # why a file has no match
    threshold: float = DEFAULT_THRESHOLD

    @property
    def matched_audio(self) -> set[Path]:
        return {m.audio.path for ms in self.matches.values() for m in ms}

    @property
    def unmatched_videos(self) -> list[MediaFile]:
        return [v for v in self.videos if not self.matches.get(v.path)]

    @property
    def unmatched_audios(self) -> list[MediaFile]:
        used = self.matched_audio
        return [a for a in self.audios if a.path not in used]

    def to_dict(self) -> dict:
        def rel(mf: MediaFile, root: Path) -> str:
            try:
                return str(mf.path.relative_to(root))
            except ValueError:
                return str(mf.path)

        return {
            "video_dir": str(self.video_dir),
            "audio_dir": str(self.audio_dir),
            "threshold": self.threshold,
            "groups": [
                {
                    "video": rel(v, self.video_dir),
                    "duration": round(v.duration, 3),
                    "audio": [
                        {
                            "file": rel(m.audio, self.audio_dir),
                            "offset": round(m.result.offset, 4),
                            "confidence": round(m.result.confidence, 1),
                            "similarity": round(m.result.similarity, 3),
                            "distinctness": round(min(m.result.distinctness, 99.0), 2),
                            "overlap": round(m.result.overlap, 2),
                            "refined": m.result.refined,
                        }
                        for m in self.matches[v.path]
                    ],
                }
                for v in self.videos if self.matches.get(v.path)
            ],
            "unmatched_video": [
                {"file": rel(v, self.video_dir), "reason": self.reasons.get(v.path, "")}
                for v in self.unmatched_videos
            ],
            "unmatched_audio": [
                {"file": rel(a, self.audio_dir), "reason": self.reasons.get(a.path, "")}
                for a in self.unmatched_audios
            ],
        }


def _check_dirs(video_dir: Path, audio_dir: Path) -> None:
    v, a = video_dir.resolve(), audio_dir.resolve()
    if v == a:
        raise ValueError("Video and audio folders must be different.")


def analyze(video_dir: Path, audio_dir: Path, *, threshold: float = DEFAULT_THRESHOLD,
            best_only: bool = False, recursive: bool = True, workers: int | None = None,
            progress: ProgressFn = _noop) -> Analysis:
    require_ffmpeg()
    video_dir, audio_dir = Path(video_dir).expanduser(), Path(audio_dir).expanduser()
    _check_dirs(video_dir, audio_dir)
    workers = workers or max(2, min(8, (os.cpu_count() or 4)))

    progress("scan", 0, 0, "Scanning folders…")
    vpaths = scan_folder(video_dir, VIDEO_EXTS, recursive)
    apaths = scan_folder(audio_dir, AUDIO_EXTS, recursive)
    if not vpaths:
        raise ValueError(f"No video files found in {video_dir}")
    if not apaths:
        raise ValueError(f"No audio files found in {audio_dir}")

    jobs = [(p, "video") for p in vpaths] + [(p, "audio") for p in apaths]
    files: list[MediaFile] = []
    reasons: dict[Path, str] = {}

    def load(p: Path, kind: str) -> MediaFile:
        mf = probe(p, kind)
        if mf.error:
            return mf
        if not mf.has_audio:
            mf.error = "no audio track"
            return mf
        try:
            mf.features = extract_features(p)
        except Exception as e:  # noqa: BLE001 - report, keep going
            mf.error = f"could not decode audio: {e}"
        return mf

    total = len(jobs)
    with ThreadPoolExecutor(workers) as pool:
        futs = [pool.submit(load, p, k) for p, k in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            mf = fut.result()
            files.append(mf)
            if mf.error:
                reasons[mf.path] = mf.error
            progress("fingerprint", i, total, f"Reading audio: {mf.name}")

    order = {p: i for i, (p, _) in enumerate(jobs)}
    files.sort(key=lambda m: order[m.path])
    videos = [f for f in files if f.kind == "video"]
    audios = [f for f in files if f.kind == "audio"]
    analysis = Analysis(video_dir, audio_dir, videos, audios, reasons=reasons, threshold=threshold)

    usable_v = [v for v in videos if v.features is not None and len(v.features)]
    usable_a = [a for a in audios if a.features is not None and len(a.features)]
    total = len(usable_v) * len(usable_a)
    done = 0

    def compare(v: MediaFile) -> tuple[MediaFile, list[Match], float]:
        found, best_conf = [], 0.0
        for a in usable_a:
            r = coarse_sync(v.features, a.features)
            if r is None:
                continue
            best_conf = max(best_conf, r.confidence)
            if r.confidence >= threshold:
                found.append(Match(a, r))
        found.sort(key=lambda m: m.result.confidence, reverse=True)
        if best_only:
            found = found[:1]
        return v, found, best_conf

    with ThreadPoolExecutor(workers) as pool:
        for fut in as_completed([pool.submit(compare, v) for v in usable_v]):
            v, found, best_conf = fut.result()
            done += len(usable_a)
            progress("match", done, total, f"Comparing: {v.name}")
            if found:
                analysis.matches[v.path] = found
            else:
                reasons[v.path] = f"no audio matched (best confidence {best_conf:.1f} < {threshold:g})"

    to_refine = [(v, m) for v in usable_v for m in analysis.matches.get(v.path, [])]

    def refine(v: MediaFile, m: Match) -> None:
        m.result = refine_sync(v.path, m.audio.path, m.result, v.duration, m.audio.duration)

    with ThreadPoolExecutor(workers) as pool:
        futs = [pool.submit(refine, v, m) for v, m in to_refine]
        for i, fut in enumerate(as_completed(futs), 1):
            fut.result()
            progress("refine", i, len(futs), "Fine-tuning sync offsets…")

    for a in analysis.unmatched_audios:
        reasons.setdefault(a.path, "did not match any video")
    for mf in files:  # free memory
        mf.features = None
    progress("done", 1, 1, "Analysis complete")
    return analysis
