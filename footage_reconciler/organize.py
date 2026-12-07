"""Build the output folder tree by *copying* files. Sources are never modified,
moved, renamed or deleted."""
from __future__ import annotations

import csv
import dataclasses
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .media import MediaError, MediaFile, _wav_chunks
from .pipeline import Analysis, Match, ProgressFn, _noop
from .xml_export import build_xml

XML_NAME = "Synced Clips - Premiere.xml"

NO_MATCH_DIR = "_No Match"

# How the recorder audio copied into each clip folder is written:
#   original: copied byte for byte
#   mono:     one mono file per channel (stereo files are split into _L / _R;
#             stereo files with identical channels become a single mono file)
#   stereo:   every file stereo (a mono file is copied to both sides)
AUDIO_FORMATS = ("original", "mono", "stereo")
# How clip folders (and Premiere sequences) are named
LABELS = ("clip", "scene-take")


@dataclass
class Op:
    """One file to write into the output folder."""
    src: Path
    dst: Path
    pan: str | None = None    # ffmpeg pan filter when converting; None = plain copy
    channels: int = 0         # channels in the output (for conversions)
    video: Path | None = None  # the clip whose folder this belongs to (None for _No Match)
    in_channels: int = 1      # channels in the source (for conversions)

    @property
    def estimated_size(self) -> int:
        size = self.src.stat().st_size
        return size if self.pan is None else size * self.channels // max(1, self.in_channels)


def _safe_name(text: str) -> str:
    """Make text safe as a folder name on macOS and Windows."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip(" .")
    return text[:80] or "untitled"


def clip_label(analysis: Analysis, video: MediaFile) -> str:
    st = analysis.scene_take(video.path)
    if not st:
        return video.path.stem
    scene, take = st
    return _safe_name(f"Sc{scene}" + (f" Tk{take}" if take else "") + f" - {video.path.stem}")


def _audio_outputs(mf: MediaFile, dst: Path, audio_format: str) -> list[tuple[Path, str | None, int]]:
    """[(destination, pan filter or None, channels)] for one matched recorder file."""
    ch = mf.audio_channels
    if audio_format == "mono" and ch >= 2:
        if mf.dual_mono:
            return [(dst, "mono|c0=c0", 1)]
        names = ["L", "R"] if ch == 2 else [f"Ch{i + 1}" for i in range(ch)]
        return [(dst.with_name(f"{dst.stem}_{n}{dst.suffix}"), f"mono|c0=c{i}", 1)
                for i, n in enumerate(names)]
    if audio_format == "stereo" and ch == 1:
        return [(dst, "stereo|c0=c0|c1=c0", 2)]
    return [(dst, None, ch)]


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _unique(path: Path, taken: set[Path]) -> Path:
    candidate, n = path, 2
    while candidate in taken or candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    taken.add(candidate)
    return candidate


COPY_CHUNK = 8 * 1024 * 1024


def _safe_copy(src: Path, dst: Path, on_bytes=lambda n: None) -> None:
    """Copy in chunks (so progress can be reported mid-file) to a .partial file,
    verify the size, then rename into place. The source is opened read-only."""
    tmp = dst.with_name(dst.name + ".partial")
    try:
        with open(src, "rb") as fi, open(tmp, "xb") as fo:
            while chunk := fi.read(COPY_CHUNK):
                fo.write(chunk)
                on_bytes(len(chunk))
        shutil.copystat(src, tmp)  # keep timestamps/permissions, like copy2
        if tmp.stat().st_size != src.stat().st_size:
            raise OSError(f"Size mismatch while copying {src}")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dst)


def plan(analysis: Analysis, output_root: Path, timestamp: str | None = None, *,
         label: str = "clip", audio_format: str = "original"):
    """Return (run_dir, [(src, dst), ...]) without touching the disk."""
    run_dir, ops = _plan(analysis, output_root, timestamp, label=label, audio_format=audio_format)
    return run_dir, [(op.src, op.dst) for op in ops]


def _plan(analysis: Analysis, output_root: Path, timestamp: str | None = None, *,
          label: str = "clip", audio_format: str = "original") -> tuple[Path, list[Op]]:
    """Every file to write. An audio file matched to two clips is written into both
    clip folders; in mono mode a stereo file may become two files."""
    if label not in LABELS:
        raise ValueError(f"Unknown label option {label!r}")
    if audio_format not in AUDIO_FORMATS:
        raise ValueError(f"Unknown audio format {audio_format!r}")
    output_root = Path(output_root).expanduser()
    for src_dir in (analysis.video_dir, analysis.audio_dir):
        if _inside(output_root, src_dir):
            raise ValueError(f"Output folder must not be inside a source folder ({src_dir}).")
    stamp = timestamp or datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    run_dir = output_root / f"Grouped Footage {stamp}"
    taken_dirs: set[Path] = set()
    ops: list[Op] = []

    for v in analysis.videos:
        matches = analysis.matches.get(v.path)
        if not matches:
            continue
        name = clip_label(analysis, v) if label == "scene-take" else v.path.stem
        group = _unique(run_dir / name, taken_dirs)
        taken: set[Path] = set()
        ops.append(Op(v.path, _unique(group / v.name, taken), video=v.path))
        for m in matches:
            base = group / m.audio.name
            outs = _audio_outputs(m.audio, base, audio_format)
            if any(pan for _, pan, _ in outs) and base.suffix.lower() not in (".wav", ".bwf"):
                # converted audio is always written as WAV
                outs = [(d.with_suffix(".wav"), pan, ch) for d, pan, ch in outs]
            for dst, pan, ch in outs:
                ops.append(Op(m.audio.path, _unique(dst, taken), pan, ch, video=v.path,
                              in_channels=max(1, m.audio.audio_channels)))

    nm_taken: set[Path] = set()
    for mf in analysis.unmatched_videos:
        ops.append(Op(mf.path, _unique(run_dir / NO_MATCH_DIR / "Video" / mf.name, nm_taken)))
    for mf in analysis.unmatched_audios:
        ops.append(Op(mf.path, _unique(run_dir / NO_MATCH_DIR / "Audio" / mf.name, nm_taken)))
    return run_dir, ops


def _export_matches(analysis: Analysis, ops: list[Op]) -> dict[Path, list[Match]]:
    """The matches as written to disk: each points at its output file(s), with the
    output's channel count, so the Premiere XML and sync_info describe the copies."""
    outs: dict[tuple[Path, Path], list[Op]] = {}
    for op in ops:
        if op.video is not None:
            outs.setdefault((op.video, op.src), []).append(op)
    result: dict[Path, list[Match]] = {}
    for v_path, ms in analysis.matches.items():
        new = []
        for m in ms:
            for op in outs.get((v_path, m.audio.path), []):
                audio = m.audio if op.pan is None else dataclasses.replace(
                    m.audio, audio_channels=op.channels, dual_mono=False, features=None)
                audio = dataclasses.replace(audio, path=op.dst, features=None)
                new.append(dataclasses.replace(m, audio=audio))
        result[v_path] = new
    return result


def _bwf_metadata(src: Path) -> list[str]:
    """Carry the Broadcast WAV header (start time, scene/take notes) over to a converted
    file. ffmpeg reads it under one set of names and writes it under another."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags",
                              "-of", "json", str(src)], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL)
        tags = json.loads(out.stdout or "{}").get("format", {}).get("tags", {}) or {}
    except (OSError, json.JSONDecodeError):
        return []
    names = {"comment": "description", "encoded_by": "originator",
             "originator_reference": "originator_reference", "date": "origination_date",
             "creation_time": "origination_time", "time_reference": "time_reference",
             "umid": "umid", "coding_history": "coding_history"}
    args = []
    for k, v in tags.items():
        if k in names and v:
            args += ["-metadata", f"{names[k]}={v}"]
    return args


def _convert(op: Op, mf: MediaFile) -> None:
    """Write a mono/stereo version of a recorder file. Sample rate and bit depth are
    kept, so sync offsets stay exactly the same. The source is only read."""
    codec = mf.codec if (mf.codec or "").startswith("pcm_") else "pcm_s24le"
    tmp = op.dst.with_name(op.dst.name + ".partial")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(op.src), "-map", "0:a:0",
           "-af", f"pan={op.pan}", "-c:a", codec, "-map_metadata", "-1",
           *_bwf_metadata(op.src), "-write_bext", "1", "-rf64", "auto", "-f", "wav", str(tmp)]
    try:
        proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL)
        if proc.returncode or not tmp.exists():
            raise MediaError(f"Could not convert {op.src.name}: "
                             f"{proc.stderr.decode(errors='replace').strip()}")
        _copy_ixml(op.src, tmp)
        shutil.copystat(op.src, tmp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, op.dst)


def _copy_ixml(src: Path, dst: Path) -> None:
    """Carry the recorder's iXML block (scene, take, notes) over to a converted file.
    Its track list is dropped, as it describes the original channels."""
    ixml = _wav_chunks(src, wanted=(b"iXML",)).get(b"iXML")
    if not ixml:
        return
    text = ixml.decode("utf-8", "replace").rstrip("\x00 ")
    body = re.sub(r"<TRACK_LIST>.*?</TRACK_LIST>", "", text, flags=re.S | re.I).encode()
    if len(body) % 2:
        body += b" "
    with open(dst, "r+b") as f:
        if f.read(4) != b"RIFF":  # RF64 (over 4 GB): leave as is
            return
        f.seek(0, os.SEEK_END)
        f.write(b"iXML" + len(body).to_bytes(4, "little") + body)
        size = f.tell() - 8
        if size >= 1 << 32:
            return
        f.seek(4)
        f.write(size.to_bytes(4, "little"))


def organize(analysis: Analysis, output_root: Path, progress: ProgressFn = _noop, *,
             premiere_xml: bool = True, mute_camera_audio: bool = False,
             label: str = "clip", audio_format: str = "original") -> Path:
    run_dir, ops = _plan(analysis, output_root, label=label, audio_format=audio_format)
    media = {mf.path: mf for mf in analysis.audios}

    needed = sum(op.estimated_size for op in ops)
    root = Path(output_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(root).free
    if needed > free:
        raise OSError(f"Not enough free space: need {needed / 1e9:.1f} GB, have {free / 1e9:.1f} GB")

    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / NO_MATCH_DIR / "Video").mkdir(parents=True)
    (run_dir / NO_MATCH_DIR / "Audio").mkdir(parents=True)

    copied = 0
    n = len(ops)
    for i, op in enumerate(ops):
        src, dst = op.src, op.dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        info = {"files_done": i, "files_total": n, "file": dst.name,
                "folder": str(dst.parent.relative_to(run_dir))}

        def on_bytes(k: int, info=info) -> None:
            nonlocal copied
            copied += k
            progress("copy", copied, needed, f"Copying {info['file']}", **info)

        if op.pan is None:
            progress("copy", copied, needed, f"Copying {src.name}", **info)
            _safe_copy(src, dst, on_bytes)
        else:
            progress("copy", copied, needed, f"Converting {src.name}", **info)
            _convert(op, media[src])
            on_bytes(op.estimated_size)
    progress("copy", needed, needed, "Copy complete", files_done=n, files_total=n)

    progress("reports", 0, 1, "Writing sync reports…", files_done=n, files_total=n)
    exported = _export_matches(analysis, ops)
    _write_reports(analysis, run_dir, ops, exported)
    if premiere_xml and analysis.matches:
        progress("xml", 0, 1, "Writing Premiere XML…", files_done=n, files_total=n)
        # Point the XML at the copies, so the project uses the grouped folders.
        placement = {(op.video, op.src): op.dst for op in ops if op.src == op.video}
        xml = build_xml(dataclasses.replace(analysis, matches=exported), placement, run_dir.name,
                        mute_camera=mute_camera_audio,
                        stereo_tracks=audio_format == "stereo",
                        scene_take={v: analysis.scene_take(v) for v in analysis.matches})
        (run_dir / XML_NAME).write_bytes(xml)
    return run_dir


def _write_reports(analysis: Analysis, run_dir: Path, ops: list[Op],
                   exported: dict[Path, list[Match]] | None = None) -> None:
    if exported is None:
        exported = _export_matches(analysis, ops)
    dest = {op.src: op.dst for op in ops if op.video is None or op.src == op.video}
    src_of = {op.dst: op.src for op in ops}
    written: dict[tuple[Path, Path], list[str]] = {}
    for op in ops:
        if op.video is not None:
            written.setdefault((op.video, op.src), []).append(str(op.dst.relative_to(run_dir)))
    data = analysis.to_dict()
    # Always UTF-8: the system default (e.g. cp1252 on Windows) can't hold every filename.
    (run_dir / "sync_report.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    # utf-8-sig: the byte-order mark makes Excel on Windows read the file as UTF-8
    with open(run_dir / "sync_report.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["video", "audio", "audio_offset_seconds", "confidence", "similarity",
                    "distinctness", "overlap_seconds", "status", "note", "scene", "take",
                    "written_as"])
        for v in analysis.videos:
            ms = analysis.matches.get(v.path)
            if ms:
                scene, take = analysis.scene_take(v.path) or ("", "")
                for m in ms:
                    r = m.result
                    by_clock = m.method == "clock"
                    w.writerow([v.name, m.audio.name, f"{r.offset:.4f}",
                                "" if by_clock else f"{r.confidence:.1f}",
                                "" if by_clock else f"{r.similarity:.3f}",
                                "" if by_clock else f"{min(r.distinctness, 99):.2f}",
                                f"{r.overlap:.2f}",
                                "matched by camera clock" if by_clock else "matched",
                                _note(m), scene, take or "",
                                "; ".join(written.get((v.path, m.audio.path), []))])
            else:
                w.writerow([v.name, "", "", "", "", "", "", "no match", analysis.reasons.get(v.path, "")])
        for a in analysis.unmatched_audios:
            w.writerow(["", a.name, "", "", "", "", "", "no match", analysis.reasons.get(a.path, "")])

    for v in analysis.videos:
        ms = analysis.matches.get(v.path)
        if not ms:
            continue
        scene, take = analysis.scene_take(v.path) or (None, None)
        info = {
            "video": dest[v.path].name,
            "source_video": str(v.path),
            "scene": scene,
            "take": take,
            "audio": [
                {
                    "file": m.audio.name,
                    "channels": m.audio.audio_channels,
                    "source": str(src_of.get(m.audio.path, m.audio.path)),
                    "offset_seconds": round(m.result.offset, 4),
                    "explanation": _explain(m.result.offset),
                    "confidence": None if m.method == "clock" else round(m.result.confidence, 1),
                    "method": m.method,
                    **({"approximate": f"placed by camera clock, accurate to about "
                                       f"±{m.uncertainty} s: check sync by eye"}
                       if m.method == "clock" else {}),
                }
                for m in exported.get(v.path, ms)
            ],
        }
        (dest[v.path].parent / "sync_info.json").write_text(json.dumps(info, indent=2),
                                                             encoding="utf-8")


def _note(m) -> str:
    notes = []
    if m.method == "clock":
        notes.append(f"camera mic was silent: placed by camera clock, approximate "
                     f"(±{m.uncertainty} s), check sync by eye")
    if m.linked_to:
        notes.append(f"same take as {m.linked_to}")
    if m.silent:
        notes.append(f"silent track ({m.audio.level_db:.0f} dB), not placed in Premiere sequence")
    return "; ".join(notes)


def _explain(offset: float) -> str:
    if offset >= 0:
        return f"Video starts {offset:.3f}s into the audio file (trim the first {offset:.3f}s of audio)."
    return f"Audio starts {-offset:.3f}s after the video starts (slide audio right by {-offset:.3f}s)."
