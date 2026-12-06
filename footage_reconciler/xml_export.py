"""Export synced clips as Final Cut Pro 7 XML ("xmeml"), which Premiere Pro
imports via File → Import.

The XML contains:
  * a bin "Synced Clips" with one sequence per video clip: the video on V1, the
    camera audio on the first audio tracks and every matched external audio file
    on the tracks below it, already lined up and linked together;
  * a "stringout" sequence with all synced clips back to back (one per frame
    rate when clips were shot at different rates).

Clip positions in xmeml are whole frames, but sound can be off by a fraction of a
frame. The exact sub-frame offset is written in Premiere's own `pproTicksIn` and
`pproTicksOut` fields, so Premiere keeps sample-level sync.
"""
from __future__ import annotations

import math
import os
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

from .media import MediaFile
from .pipeline import Analysis, Match

TICKS_PER_SECOND = 254_016_000_000  # Premiere Pro's internal time base
STANDARD_RATES = [  # (timebase, ntsc)
    (24, True), (24, False), (25, False), (30, True), (30, False), (48, True), (48, False),
    (50, False), (60, True), (60, False), (100, False), (120, True), (120, False),
]


@dataclass(frozen=True)
class Rate:
    timebase: int
    ntsc: bool

    @property
    def fps(self) -> float:
        return self.timebase * 1000 / 1001 if self.ntsc else float(self.timebase)

    @property
    def label(self) -> str:
        return f"{self.fps:.3f}".rstrip("0").rstrip(".")

    @classmethod
    def nearest(cls, fps: float | None) -> "Rate":
        if not fps:
            return cls(24, True)
        tb, ntsc = min(STANDARD_RATES,
                       key=lambda r: abs((r[0] * 1000 / 1001 if r[1] else r[0]) - fps))
        return cls(tb, ntsc)


def _sub(parent: ET.Element, tag: str, text=None, **attrs) -> ET.Element:
    el = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        el.text = "TRUE" if text is True else "FALSE" if text is False else str(text)
    return el


def _rate(parent: ET.Element, rate: Rate) -> None:
    r = _sub(parent, "rate")
    _sub(r, "timebase", rate.timebase)
    _sub(r, "ntsc", rate.ntsc)


def path_url(path: Path) -> str:
    """A file URL in the form Premiere Pro writes and reads.

    macOS:   /Users/me/A 1.mov        -> file://localhost/Users/me/A%201.mov
    Windows: D:\\Shoots\\A 1.mov       -> file://localhost/D%3A/Shoots/A%201.mov
    Windows network share: \\\\nas\\media\\A.mov -> file://nas/media/A.mov
    """
    if isinstance(path, PureWindowsPath):  # includes real paths when running on Windows
        p = PureWindowsPath(os.path.abspath(path)) if os.name == "nt" else path
        if p.drive.startswith("\\\\"):  # UNC: \\server\share
            server, _, share = p.drive.strip("\\").partition("\\")
            rest = "/".join(p.parts[1:])
            return f"file://{quote(server)}/{quote(share)}/" + quote(rest, safe="/")
        return "file://localhost/" + quote(p.as_posix(), safe="/")
    return "file://localhost" + quote(str(Path(path).resolve()), safe="/")


@dataclass
class _Item:
    """One clip placed on a track (an xmeml <clipitem>)."""
    media: MediaFile
    owner: Path        # the video clip this item belongs to
    kind: str          # video | audio
    track: int         # 1-based track index within its kind
    start: int         # sequence frames
    end: int
    in_f: int          # source frames
    out_f: int
    channel: int = 1   # source audio channel
    in_ticks: int | None = None
    out_ticks: int | None = None
    enabled: bool = True
    stereo: bool = False  # one item carrying both channels, on a stereo track
    group: int = 0     # items with the same group are linked together
    id: str = ""
    clipindex: int = 0


class _Doc:
    def __init__(self, paths: dict[tuple[Path, Path], Path]) -> None:
        self.paths = paths  # (video clip, source file) -> path the XML should reference
        self.file_ids: dict[tuple[Path, Rate], str] = {}
        self.n_clip = 0
        self.n_seq = 0

    def target(self, owner: Path, media: Path) -> Path:
        return self.paths.get((owner, media), media)

    def file_el(self, parent: ET.Element, mf: MediaFile, owner: Path, rate: Rate) -> None:
        # The full definition is written every time, rather than as bare
        # <file id="..."/> back-references. Importers walk the document in
        # different orders (OpenTimelineIO, for one, reads the stringout before
        # the bin), so a back-reference can be read before its definition.
        # Repeating an identical definition with the same id is valid xmeml.
        # Durations are counted in frames, so the id includes the rate.
        target = self.target(owner, mf.path)
        fid = self.file_ids.setdefault((target, rate), f"file-{len(self.file_ids) + 1}")
        f = _sub(parent, "file", id=fid)
        _sub(f, "name", target.name)
        _sub(f, "pathurl", path_url(target))
        _rate(f, rate)
        _sub(f, "duration", _frames_total(mf, rate))
        media = _sub(f, "media")
        if mf.kind == "video" and mf.width:
            sc = _sub(_sub(media, "video"), "samplecharacteristics")
            _rate(sc, rate)
            _sub(sc, "width", mf.width)
            _sub(sc, "height", mf.height)
            _sub(sc, "anamorphic", False)
            _sub(sc, "pixelaspectratio", "square")
            _sub(sc, "fielddominance", "none")
        if mf.audio_channels:
            a = _sub(media, "audio")
            sc = _sub(a, "samplecharacteristics")
            _sub(sc, "depth", 16)
            _sub(sc, "samplerate", mf.sample_rate)
            _sub(a, "channelcount", mf.audio_channels)


def _frames_total(mf: MediaFile, rate: Rate) -> int:
    return max(1, int(round(mf.duration * rate.fps)))


def _tracks_for(mf: MediaFile, stereo_tracks: bool) -> int:
    """Timeline tracks a file's audio takes up."""
    if not mf.audio_channels:
        return 0
    if stereo_tracks and mf.audio_channels == 2:
        return 1  # one stereo track
    return mf.track_channels  # one mono track per (distinct) channel


def _layout_clip(video: MediaFile, matches: list[Match], rate: Rate, offset: int, group: int,
                 cam_tracks: int, mute_camera: bool,
                 stereo_tracks: bool = False) -> tuple[list[_Item], int]:
    """Place one synced clip at sequence frame `offset`. Returns (items, length in frames)."""
    fps = rate.fps
    length = _frames_total(video, rate)
    items = [_Item(video, video.path, "video", 1, offset, offset + length, 0, length, group=group)]
    cam_stereo = stereo_tracks and video.audio_channels == 2
    for ch in range(1, min(_tracks_for(video, stereo_tracks), cam_tracks) + 1):
        items.append(_Item(video, video.path, "audio", ch, offset, offset + length, 0, length,
                           channel=ch, enabled=not mute_camera, stereo=cam_stereo, group=group))

    track = cam_tracks
    for m in matches:
        if m.silent:  # e.g. an unused recorder input: copied with its take, kept off the timeline
            continue
        audio, off = m.audio, m.result.offset  # video t=0 is at `off` seconds in the audio
        # first/last whole sequence frame where the audio file has sound
        first = max(0, math.ceil(-off * fps - 1e-6))
        last = min(length, math.floor((audio.duration - off) * fps + 1e-6))
        channels = _tracks_for(audio, stereo_tracks)
        stereo = stereo_tracks and audio.audio_channels == 2
        if last - first >= 1:
            src_in = first / fps + off          # exact source time at the first frame
            src_out = last / fps + off
            in_f = int(round(src_in * fps))
            for ch in range(1, channels + 1):
                items.append(_Item(
                    audio, video.path, "audio", track + ch, offset + first, offset + last,
                    in_f, in_f + (last - first), channel=ch,
                    in_ticks=int(round(src_in * TICKS_PER_SECOND)),
                    out_ticks=int(round(src_out * TICKS_PER_SECOND)), stereo=stereo,
                    group=group))
        track += channels
    return items, length


def _doc_order(it: _Item) -> tuple:
    # Video tracks are written before audio tracks. Clip items must be created in
    # that same order, so that each file's full <file> definition comes before
    # any bare reference to it.
    return (it.kind != "video", it.track, it.start)


def _sequence(doc: _Doc, parent: ET.Element, name: str, rate: Rate,
              clips: list[tuple[MediaFile, list[Match]]], mute_camera: bool,
              gap_frames: int = 0, stereo_tracks: bool = False,
              scene_take: dict | None = None) -> None:
    cam_tracks = max((_tracks_for(v, stereo_tracks) for v, _ in clips), default=0)
    items: list[_Item] = []
    pos = 0
    for g, (video, matches) in enumerate(clips, 1):
        clip_items, length = _layout_clip(video, matches, rate, pos, g, cam_tracks, mute_camera,
                                          stereo_tracks)
        items += clip_items
        pos += length + gap_frames
    duration = pos - gap_frames if clips else 0

    # ids and per-track clip indexes (needed for <link>)
    per_track: Counter = Counter()
    for it in sorted(items, key=_doc_order):
        doc.n_clip += 1
        it.id = f"clipitem-{doc.n_clip}"
        per_track[(it.kind, it.track)] += 1
        it.clipindex = per_track[(it.kind, it.track)]

    doc.n_seq += 1
    first_video = clips[0][0]
    seq = _sub(parent, "sequence", id=f"sequence-{doc.n_seq}")
    _sub(seq, "name", name)
    _sub(seq, "duration", duration)
    _rate(seq, rate)
    tc = _sub(seq, "timecode")
    _rate(tc, rate)
    _sub(tc, "string", "00:00:00:00")
    _sub(tc, "frame", 0)
    _sub(tc, "displayformat", "NDF")
    media = _sub(seq, "media")

    video_el = _sub(media, "video")
    sc = _sub(_sub(video_el, "format"), "samplecharacteristics")
    _rate(sc, rate)
    _sub(sc, "width", first_video.width or 1920)
    _sub(sc, "height", first_video.height or 1080)
    _sub(sc, "anamorphic", False)
    _sub(sc, "pixelaspectratio", "square")
    _sub(sc, "fielddominance", "none")

    audio_el = _sub(media, "audio")
    _sub(audio_el, "numOutputChannels", 2)
    asc = _sub(_sub(audio_el, "format"), "samplecharacteristics")
    _sub(asc, "depth", 16)
    _sub(asc, "samplerate", 48000)

    by_group: dict[int, list[_Item]] = {}
    for it in items:
        by_group.setdefault(it.group, []).append(it)

    n_audio_tracks = max((i.track for i in items if i.kind == "audio"), default=0)
    tracks = {("video", 1): _sub(video_el, "track")}
    stereo_on = {i.track for i in items if i.kind == "audio" and i.stereo}
    for t in range(1, n_audio_tracks + 1):
        if stereo_tracks:
            # Premiere's own attribute for the track type (other apps ignore it)
            tr = _sub(audio_el, "track", premiereTrackType="Stereo" if t in stereo_on else "Mono")
        else:
            tr = _sub(audio_el, "track")
        tracks[("audio", t)] = tr
        if t not in stereo_on:
            _sub(tr, "outputchannelindex", 1 if t % 2 else 2)

    for it in sorted(items, key=_doc_order):
        ci = _sub(tracks[(it.kind, it.track)], "clipitem", id=it.id)
        _sub(ci, "name", doc.target(it.owner, it.media.path).name)
        _sub(ci, "enabled", it.enabled)
        _sub(ci, "duration", _frames_total(it.media, rate))
        _rate(ci, rate)
        _sub(ci, "start", it.start)
        _sub(ci, "end", it.end)
        _sub(ci, "in", it.in_f)
        _sub(ci, "out", it.out_f)
        if it.in_ticks is not None:
            _sub(ci, "pproTicksIn", it.in_ticks)
            _sub(ci, "pproTicksOut", it.out_ticks)
        doc.file_el(ci, it.media, it.owner, rate)
        if it.kind == "audio":
            st = _sub(ci, "sourcetrack")
            _sub(st, "mediatype", "audio")
            _sub(st, "trackindex", it.channel)
        st_info = (scene_take or {}).get(it.owner)
        if st_info:  # shows in Premiere's Scene and Shot/Take metadata columns
            log = _sub(ci, "logginginfo")
            _sub(log, "description", "")
            _sub(log, "scene", st_info[0])
            _sub(log, "shottake", st_info[1] or "")
            _sub(log, "lognote", "")
            _sub(log, "good", "")
        for other in sorted(by_group[it.group], key=lambda i: (i.kind != "video", i.track)):
            ln = _sub(ci, "link")
            _sub(ln, "linkclipref", other.id)
            _sub(ln, "mediatype", other.kind)
            _sub(ln, "trackindex", other.track)
            _sub(ln, "clipindex", other.clipindex)


def build_xml(analysis: Analysis, paths: dict[tuple[Path, Path], Path], project_name: str,
              mute_camera: bool = False, stereo_tracks: bool = False,
              scene_take: dict[Path, tuple[str, str | None] | None] | None = None) -> bytes:
    """`paths` maps (video clip, source file) to the copy the XML should point at,
    so each clip uses the files copied into its own folder. Files not in the map
    are referenced at their original location.

    stereo_tracks: put each stereo file on one stereo track instead of one mono
    track per channel. scene_take: {video: (scene, take)} written as clip metadata."""
    clips = [(v, analysis.matches[v.path]) for v in analysis.videos if analysis.matches.get(v.path)]
    doc = _Doc(paths)
    root = ET.Element("xmeml", version="4")
    project = _sub(root, "project")
    _sub(project, "name", project_name)
    children = _sub(project, "children")

    if clips:
        bin_el = _sub(children, "bin")
        _sub(bin_el, "name", "Synced Clips")
        bin_children = _sub(bin_el, "children")
        for v, ms in clips:
            dest = paths.get((v.path, v.path))
            dest_name = dest.parent.name if dest else v.path.stem
            label = "clock sync - check" if any(m.method == "clock" for m in ms) else "synced"
            _sequence(doc, bin_children, f"{dest_name} ({label})", Rate.nearest(v.fps), [(v, ms)],
                      mute_camera, stereo_tracks=stereo_tracks, scene_take=scene_take)

        by_rate: dict[Rate, list] = {}
        for v, ms in clips:
            by_rate.setdefault(Rate.nearest(v.fps), []).append((v, ms))
        for rate, group in sorted(by_rate.items(), key=lambda kv: -len(kv[1])):
            suffix = f" ({rate.label} fps)" if len(by_rate) > 1 else ""
            _sequence(doc, children, f"All Synced Clips{suffix}", rate, group, mute_camera,
                      gap_frames=int(round(rate.fps)),  # 1 s gap between clips
                      stereo_tracks=stereo_tracks, scene_take=scene_take)

    ET.indent(root)
    body = ET.tostring(root, encoding="unicode")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + body + "\n").encode()

