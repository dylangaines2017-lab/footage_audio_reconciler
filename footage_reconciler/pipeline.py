"""Analysis: scan both folders, fingerprint every file, and pair them up."""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .media import AUDIO_EXTS, VIDEO_EXTS, MediaFile, probe, require_ffmpeg, scan_folder
from .slate import Slate
from .clock import ClockModel, fit as fit_clock, place as place_by_clock
from .sync import (SyncResult, coarse_sync, extract_features_and_level, is_dual_mono,
                   refine_sync)

DEFAULT_THRESHOLD = 9.0
# The best alignment must beat the best alignment at any *other* offset by this
# factor. On real footage, true matches scored 4.5-30x and false ones at most 1.6x.
MIN_DISTINCTNESS = 2.5
# Audio quieter than this on average is treated as silent: an unused recorder
# input, or a camera whose microphone was off.
SILENT_DB = -60.0
SILENT_CAMERA = "camera audio is silent "
# Two files of one multi-track take may differ in length by at most this much.
TAKE_DURATION_TOLERANCE = 1.0

# Multi-track recorders (Zoom, Tascam, Sound Devices, ...) write one file per
# input for each take, e.g. 101026_121548_Tr1.WAV / _Tr2.WAV / _TrLR.WAV. The
# files of a take are sample-aligned, so they share one sync offset.
_TAKE_SUFFIX = re.compile(
    r"^(?P<take>.+?)[_-](?:Tr\d+|TrLR|TrMic|Tr[LR]|LR|MS|Mic|Ch\d+|[LR])$", re.IGNORECASE)


def take_key(mf: MediaFile) -> tuple[Path, str]:
    m = _TAKE_SUFFIX.match(mf.path.stem)
    return mf.path.parent, (m.group("take") if m else mf.path.stem)

# progress(stage, done, total, message, **details)
ProgressFn = Callable[[str, int, int, str], None]


def _noop(*_a, **_k) -> None:
    pass


@dataclass
class Match:
    audio: MediaFile
    result: SyncResult
    linked_to: str | None = None  # set when included as another track of a matched take
    method: str = "audio"         # "audio" (waveform sync) or "clock" (camera-clock fallback)
    uncertainty: float | None = None  # seconds, for clock placements

    @property
    def silent(self) -> bool:
        return self.audio.level_db is not None and self.audio.level_db < SILENT_DB


@dataclass
class Analysis:
    video_dir: Path
    audio_dir: Path
    videos: list[MediaFile]
    audios: list[MediaFile]
    matches: dict[Path, list[Match]] = field(default_factory=dict)   # video path -> matches
    reasons: dict[Path, str] = field(default_factory=dict)            # why a file has no match
    threshold: float = DEFAULT_THRESHOLD
    clock: ClockModel | None = None
    # Spoken slates heard at the start of each clip (when listening was turned on)
    slates: dict[Path, "Slate"] = field(default_factory=dict)
    slate_note: str | None = None     # why listening was skipped, if it was
    # Scene/take typed in by the user before copying; None clears a label
    overrides: dict[Path, tuple[str, str | None] | None] = field(default_factory=dict)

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

    def scene_take(self, video: Path) -> tuple[str, str | None] | None:
        """A clip's scene and take: as edited by the user, else as entered on the sound
        recorder, else as heard spoken on the slate."""
        return self._scene_take(video)[0]

    def _scene_take(self, video: Path) -> tuple[tuple[str, str | None] | None, str | None]:
        if video in self.overrides:
            return self.overrides[video], "edited"
        for m in self.matches.get(video, []):
            if m.audio.scene:
                return (m.audio.scene, m.audio.take), "recorder"
        sl = self.slates.get(video)
        if sl and sl.scene:
            return (sl.scene, sl.take), "spoken"
        return None, None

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
            "clock": self.clock.describe() if self.clock else None,
            "slates_listened": bool(self.slates),
            "slate_note": self.slate_note,
            "groups": [
                {
                    "video": rel(v, self.video_dir),
                    "duration": round(v.duration, 3),
                    "scene": (self.scene_take(v.path) or (None, None))[0],
                    "take": (self.scene_take(v.path) or (None, None))[1],
                    "scene_source": self._scene_take(v.path)[1],
                    "heard": self.slates[v.path].heard if v.path in self.slates else None,
                    "guess": bool(self.slates.get(v.path) and self.slates[v.path].guess
                                  and self._scene_take(v.path)[1] == "spoken"),
                    "slate_sources": list(self.slates[v.path].sources) if v.path in self.slates else [],
                    "audio": [
                        {
                            "file": rel(m.audio, self.audio_dir),
                            "offset": round(m.result.offset, 4),
                            "confidence": round(m.result.confidence, 1),
                            "similarity": round(m.result.similarity, 3),
                            "distinctness": round(min(m.result.distinctness, 99.0), 2),
                            "overlap": round(m.result.overlap, 2),
                            "refined": m.result.refined,
                            "linked_to": m.linked_to,
                            "silent": m.silent,
                            "method": m.method,
                            "uncertainty": m.uncertainty,
                            "level_db": None if m.audio.level_db is None else round(m.audio.level_db, 1),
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
            clock_fallback: bool = True, listen_slates: bool = False,
            read_slates_on_camera: bool = False, slate_reader: str | None = None,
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
            mf.features, mf.level_db = extract_features_and_level(p)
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

    for v in videos:
        if v.level_db is not None and v.level_db < SILENT_DB:
            reasons[v.path] = (f"{SILENT_CAMERA}({v.level_db:.0f} dB), "
                               "so there is nothing to sync against")
    usable_v = [v for v in videos if v.features is not None and len(v.features)
                and v.path not in reasons]
    # silent recorder tracks can't be matched themselves; they still join their take below
    usable_a = [a for a in audios if a.features is not None and len(a.features)
                and (a.level_db is None or a.level_db >= SILENT_DB)]
    total = len(usable_v) * len(usable_a)
    done = 0

    takes: dict[tuple[Path, str], list[MediaFile]] = {}
    for a in audios:
        if a.error is None:
            takes.setdefault(take_key(a), []).append(a)

    def compare(v: MediaFile) -> tuple[MediaFile, list[Match], Match | None]:
        best_per_take: dict[tuple[Path, str], Match] = {}
        best_any: Match | None = None
        for a in usable_a:
            r = coarse_sync(v.features, a.features)
            if r is None:
                continue
            if best_any is None or r.confidence > best_any.result.confidence:
                best_any = Match(a, r)
            if r.confidence < threshold or r.distinctness < MIN_DISTINCTNESS:
                continue
            k = take_key(a)
            if k not in best_per_take or r.confidence > best_per_take[k].result.confidence:
                best_per_take[k] = Match(a, r)
        found = sorted(best_per_take.values(), key=lambda m: m.result.confidence, reverse=True)
        if best_only:
            found = found[:1]
        return v, found, best_any

    with ThreadPoolExecutor(workers) as pool:
        for fut in as_completed([pool.submit(compare, v) for v in usable_v]):
            v, found, best_any = fut.result()
            done += len(usable_a)
            progress("match", done, total, f"Comparing: {v.name}")
            if found:
                analysis.matches[v.path] = found
            elif best_any and best_any.result.confidence >= threshold:
                reasons[v.path] = (f"no clear match: best candidate {best_any.audio.name} fits "
                                   f"about as well at other offsets "
                                   f"({best_any.result.distinctness:.1f}x < {MIN_DISTINCTNESS:g}x)")
            else:
                conf = best_any.result.confidence if best_any else 0.0
                reasons[v.path] = f"no audio matched (best confidence {conf:.1f} < {threshold:g})"

    # Fine-tune once per matched take (the take's best-matching file)...
    to_refine = [(v, m) for v in usable_v for m in analysis.matches.get(v.path, [])]

    def refine(v: MediaFile, m: Match) -> None:
        m.result = refine_sync(v.path, m.audio.path, m.result, v.duration, m.audio.duration)

    with ThreadPoolExecutor(workers) as pool:
        futs = [pool.submit(refine, v, m) for v, m in to_refine]
        for i, fut in enumerate(as_completed(futs), 1):
            fut.result()
            progress("refine", i, len(futs), "Fine-tuning sync offsets…")

    # ...then bring in the take's other tracks at the same offset, in name order.
    for v_path, leaders in analysis.matches.items():
        expanded: list[Match] = []
        for lead in leaders:
            members = [a for a in takes.get(take_key(lead.audio), [lead.audio])
                       if a is lead.audio
                       or abs(a.duration - lead.audio.duration) <= TAKE_DURATION_TOLERANCE]
            for a in sorted(members, key=lambda a: a.name.lower()):
                expanded.append(lead if a is lead.audio
                                else Match(a, lead.result, linked_to=lead.audio.name))
        analysis.matches[v_path] = expanded

    if clock_fallback:
        _clock_fallback(analysis, takes)

    # Stereo files with identical channels only need one timeline track.
    used = {v.path: v for v in videos if v.path in analysis.matches}
    used.update({m.audio.path: m.audio for ms in analysis.matches.values() for m in ms})
    stereo = [mf for mf in used.values() if mf.audio_channels == 2]
    with ThreadPoolExecutor(workers) as pool:
        for mf, dual in zip(stereo, pool.map(lambda mf: is_dual_mono(mf.path), stereo)):
            mf.dual_mono = dual

    if (listen_slates or read_slates_on_camera) and analysis.matches:
        _listen_for_slates(analysis, progress, listen=listen_slates,
                           read_video=read_slates_on_camera, reader=slate_reader)

    for a in analysis.unmatched_audios:
        reasons.setdefault(a.path, "did not match any video")
    for mf in files:  # free memory
        mf.features = None
    progress("done", 1, 1, "Analysis complete")
    return analysis


def _clock_fallback(analysis: Analysis, takes: dict[tuple[Path, str], list[MediaFile]]) -> None:
    """Place clips whose camera audio is silent, using the camera's clock.

    Only for those clips: everything else is matched by sound or stays unmatched.
    The clock difference between camera and recorder is learned from the clips
    that did match by sound, and only used if they agree closely."""
    silent = [v for v in analysis.videos
              if not analysis.matches.get(v.path)
              and analysis.reasons.get(v.path, "").startswith(SILENT_CAMERA)]
    if not silent:
        return
    pairs = []
    for v in analysis.videos:
        leads = [m for m in analysis.matches.get(v.path, [])
                 if m.method == "audio" and not m.linked_to and m.audio.start_time is not None]
        if leads:  # one sample per clip: its best sound match
            pairs.append((v, leads[0].audio.start_time + leads[0].result.offset))
    model = fit_clock(pairs)
    if model is None:
        for v in silent:
            analysis.reasons[v.path] += (" (camera-clock fallback not possible: the recorder "
                                         "files lack timestamps, or the clocks don't agree)")
        return
    analysis.clock = model
    for v in silent:
        spot = place_by_clock(model, v, list(takes.values()))
        if spot is None:
            analysis.reasons[v.path] += "; no recorder take was running at that time (by camera clock)"
            continue
        t0 = min(f.start_time for f in spot.take if f.start_time is not None)
        matches, lead = [], None
        for a in sorted(spot.take, key=lambda a: a.name.lower()):
            # each file's own start time, in case files of a take start a little apart
            off = spot.offset + t0 - (a.start_time if a.start_time is not None else t0)
            r = SyncResult(offset=off, confidence=0.0, similarity=0.0, distinctness=0.0,
                           overlap=spot.overlap)
            m = Match(a, r, linked_to=lead, method="clock", uncertainty=round(model.uncertainty, 1))
            lead = lead or a.name
            matches.append(m)
        analysis.matches[v.path] = matches
        del analysis.reasons[v.path]


def _listen_for_slates(analysis: Analysis, progress: ProgressFn, *, listen: bool = True,
                       read_video: bool = False, reader: str | None = None) -> None:
    """Find each matched clip's slate: listen to the start of the recorder file and of the
    camera's own audio, optionally read the slate written on camera, then use the
    whole shoot to fill in unclear calls."""
    from . import slate, slate_video

    notes = []
    listener = None
    if listen:
        problem = slate.available()
        if problem:
            notes.append(f"Didn't listen for slates: {problem}.")
        else:
            progress("slate", 0, 1, "Loading speech recognition…")
            try:
                listener = slate.Listener(on_download=lambda: progress(
                    "slate", 0, 1,
                    f"Downloading the speech model (one time, about {slate.MODEL_SIZE_MB} MB)…"))
            except Exception as e:  # noqa: BLE001 - e.g. offline on first use
                notes.append(f"Didn't listen for slates: couldn't load the speech model ({e}).")
    ocr = None
    if read_video:
        try:
            ocr = slate_video.get_reader(reader)
        except Exception as e:  # noqa: BLE001 - not installed, wrong system, no language…
            notes.append(f"Didn't read slates on camera: {e}.")
    analysis.slate_note = " ".join(notes) or None
    if listener is None and ocr is None:
        return

    # shooting order, so neighbouring takes can help each other
    clips = sorted((v for v in analysis.videos if analysis.matches.get(v.path)),
                   key=lambda v: (v.start_time if v.start_time is not None else 0, v.name))
    results = []
    for i, v in enumerate(clips):
        progress("slate", i, len(clips), f"Finding the slate: {v.name}")
        readings: list[slate.Reading] = []
        try:
            if listener is not None:
                audible = [m for m in analysis.matches[v.path] if not m.silent] \
                    or analysis.matches[v.path]
                # the loudest file of the take is usually the clearest
                m = max(audible, key=lambda m: m.audio.level_db if m.audio.level_db is not None
                        else -200)
                readings.append(slate.listen(listener, m.audio.path,
                                             m.result.offset - slate.LEAD_IN, "recorder"))
                # whoever calls the slate usually stands by the camera
                if v.level_db is None or v.level_db >= SILENT_DB:
                    readings.append(slate.listen(listener, v.path, 0.0, "camera mic"))
            if ocr is not None:
                readings.append(slate_video.read_slate(v.path, ocr))
        except Exception as e:  # noqa: BLE001 - one bad file shouldn't stop the rest
            readings.append(slate.Reading("error", None, None, f"couldn't check: {e}"))
        results.append((slate.combine(readings), readings))
    slate.resolve_across_clips(results)
    for v, (sl, _) in zip(clips, results):
        analysis.slates[v.path] = sl
    progress("slate", len(clips), len(clips), "Slates done")
