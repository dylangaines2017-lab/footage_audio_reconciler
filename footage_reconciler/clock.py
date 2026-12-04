"""Camera-clock fallback for clips whose camera audio is silent.

Audio matching can't work when the camera mic was off. But the camera and the
recorder each stamp their files with the time recording started. Each device's
clock may be set wrong, yet usually by a *constant* amount. The clips that did
match by sound show exactly what that difference is, so a silent clip can be
placed in the recorder take that was rolling at the same moment.

This is only as precise as the timestamps: Broadcast WAV start times are
sample-accurate, but camera creation times are often whole seconds. So results
are approximate (typically within 1-2 s) and flagged for checking by eye.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .media import MediaFile

MIN_SAMPLES = 3          # audio-matched clips needed to trust the clock difference
MAX_UNCERTAINTY = 5.0    # seconds; if the matched clips disagree more, don't use clocks
OUTLIER = 10.0           # seconds from the median before a pair is ignored as an outlier
MIN_INLIER_SHARE = 0.6   # most matched clips must agree
# Readings of the camera clock, in order of preference. Most cameras stamp the
# start of recording. Another reading only wins if it fits clearly better: when
# the calibration clips are all about the same length, "start" and "end" fit
# equally well and can't be told apart.
SOURCES = ["file creation time", "timecode", "file creation time (as end)"]
CLEARLY_BETTER = 0.5


@dataclass
class ClockModel:
    source: str          # which camera timestamp worked best
    offset: float        # recorder clock = camera clock + offset (seconds)
    uncertainty: float   # largest disagreement among the matched clips (seconds)
    samples: int

    def describe(self) -> str:
        sign = "ahead of" if self.offset >= 0 else "behind"
        d = abs(self.offset)
        days, rem = divmod(d, 86400)
        h, rem = divmod(rem, 3600)
        m, s = divmod(rem, 60)
        span = (f"{int(days)} days " if days else "") + f"{int(h)}h {int(m):02d}m {s:04.1f}s"
        return (f"recorder clock is {span} {sign} the camera clock "
                f"(from {self.samples} sound-matched clips, ±{self.uncertainty:.1f} s, "
                f"using {self.source})")


def _timecode_seconds(mf: MediaFile) -> float | None:
    """Time-of-day timecode, on the camera's creation date (useful only for free-run TC)."""
    if not mf.timecode or mf.start_time is None or not mf.fps:
        return None
    try:
        hh, mm, ss, ff = (int(x) for x in mf.timecode.replace(";", ":").split(":"))
    except ValueError:
        return None
    # (not datetime.fromtimestamp: on Windows it fails for camera clocks set before 1970)
    when = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=mf.start_time)
    day = when.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return day + hh * 3600 + mm * 60 + ss + ff / round(mf.fps)


def camera_clocks(mf: MediaFile) -> dict[str, float]:
    """Candidate readings of when the clip started, per the camera's clock."""
    out = {}
    if mf.start_time is not None:
        out["file creation time"] = mf.start_time
        # some cameras stamp the file when recording *stops*
        out["file creation time (as end)"] = mf.start_time - mf.duration
    tc = _timecode_seconds(mf)
    if tc is not None:
        out["timecode"] = tc
    return out


def fit(pairs: list[tuple[MediaFile, float]]) -> ClockModel | None:
    """pairs: (video, recorder-clock time at which that video started), from sound matches."""
    best: ClockModel | None = None
    for source in SOURCES:
        diffs = [t - camera_clocks(v)[source] for v, t in pairs if source in camera_clocks(v)]
        if len(diffs) < MIN_SAMPLES:
            continue
        med = statistics.median(diffs)
        inliers = [d for d in diffs if abs(d - med) <= OUTLIER]
        if len(inliers) < MIN_SAMPLES or len(inliers) < MIN_INLIER_SHARE * len(diffs):
            continue
        med = statistics.median(inliers)
        spread = max(abs(d - med) for d in inliers)
        model = ClockModel(source, med, max(spread, 0.5), len(inliers))
        if model.uncertainty <= MAX_UNCERTAINTY and (
                best is None or model.uncertainty < CLEARLY_BETTER * best.uncertainty):
            best = model
    return best


@dataclass
class Placement:
    take: list[MediaFile]   # every file of the recorder take
    offset: float           # where the clip starts in the take (seconds)
    overlap: float          # seconds of the clip covered by the take


def place(model: ClockModel, video: MediaFile,
          takes: list[list[MediaFile]]) -> Placement | None:
    """Find the recorder take that was rolling while `video` was recorded."""
    cam = camera_clocks(video).get(model.source)
    if cam is None:
        return None
    start = cam + model.offset
    end = start + video.duration
    best: Placement | None = None
    for files in takes:
        t0 = min((f.start_time for f in files if f.start_time is not None), default=None)
        if t0 is None:
            continue
        t1 = t0 + max(f.duration for f in files)
        overlap = min(end, t1) - max(start, t0)
        # the take must cover at least half of the clip, or the clip half of the take
        if overlap <= 0 or overlap < 0.5 * min(video.duration, t1 - t0):
            continue
        if best is None or overlap > best.overlap:
            best = Placement(files, start - t0, overlap)
    return best
