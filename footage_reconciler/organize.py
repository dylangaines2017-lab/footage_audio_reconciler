"""Build the output folder tree by *copying* files. Sources are never modified,
moved, renamed or deleted."""
from __future__ import annotations

import csv
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from .pipeline import Analysis, ProgressFn, _noop
from .xml_export import build_xml

XML_NAME = "Synced Clips - Premiere.xml"

NO_MATCH_DIR = "_No Match"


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


def plan(analysis: Analysis, output_root: Path, timestamp: str | None = None):
    """Return (run_dir, [(src, dst), ...]) without touching the disk."""
    run_dir, ops, _ = _plan(analysis, output_root, timestamp)
    return run_dir, ops


def _plan(analysis: Analysis, output_root: Path, timestamp: str | None = None):
    """Like plan(), plus {(video, src): dst} saying which copy belongs to which clip
    (an audio file matched to two clips is copied into both clip folders)."""
    output_root = Path(output_root).expanduser()
    for src_dir in (analysis.video_dir, analysis.audio_dir):
        if _inside(output_root, src_dir):
            raise ValueError(f"Output folder must not be inside a source folder ({src_dir}).")
    stamp = timestamp or datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    run_dir = output_root / f"Grouped Footage {stamp}"
    taken_dirs: set[Path] = set()
    ops: list[tuple[Path, Path]] = []
    placement: dict[tuple[Path, Path], Path] = {}

    for v in analysis.videos:
        matches = analysis.matches.get(v.path)
        if not matches:
            continue
        group = _unique(run_dir / v.path.stem, taken_dirs)
        taken: set[Path] = set()
        for src in [v.path] + [m.audio.path for m in matches]:
            dst = _unique(group / src.name, taken)
            ops.append((src, dst))
            placement[(v.path, src)] = dst

    nm_taken: set[Path] = set()
    for mf in analysis.unmatched_videos:
        ops.append((mf.path, _unique(run_dir / NO_MATCH_DIR / "Video" / mf.name, nm_taken)))
    for mf in analysis.unmatched_audios:
        ops.append((mf.path, _unique(run_dir / NO_MATCH_DIR / "Audio" / mf.name, nm_taken)))
    return run_dir, ops, placement


def organize(analysis: Analysis, output_root: Path, progress: ProgressFn = _noop, *,
             premiere_xml: bool = True, mute_camera_audio: bool = False) -> Path:
    run_dir, ops, placement = _plan(analysis, output_root)

    needed = sum(src.stat().st_size for src, _ in ops)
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
    for i, (src, dst) in enumerate(ops):
        dst.parent.mkdir(parents=True, exist_ok=True)
        info = {"files_done": i, "files_total": n, "file": src.name,
                "folder": str(dst.parent.relative_to(run_dir))}

        def on_bytes(k: int, info=info) -> None:
            nonlocal copied
            copied += k
            progress("copy", copied, needed, f"Copying {info['file']}", **info)

        progress("copy", copied, needed, f"Copying {src.name}", **info)
        _safe_copy(src, dst, on_bytes)
    progress("copy", needed, needed, "Copy complete", files_done=n, files_total=n)

    progress("reports", 0, 1, "Writing sync reports…", files_done=n, files_total=n)
    _write_reports(analysis, run_dir, ops)
    if premiere_xml and analysis.matches:
        progress("xml", 0, 1, "Writing Premiere XML…", files_done=n, files_total=n)
        # Point the XML at the copies, so the project uses the grouped folders.
        xml = build_xml(analysis, placement, run_dir.name,
                        mute_camera=mute_camera_audio)
        (run_dir / XML_NAME).write_bytes(xml)
    return run_dir


def _write_reports(analysis: Analysis, run_dir: Path, ops: list[tuple[Path, Path]]) -> None:
    dest = {src: dst for src, dst in ops}
    data = analysis.to_dict()
    # Always UTF-8: the system default (e.g. cp1252 on Windows) can't hold every filename.
    (run_dir / "sync_report.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    # utf-8-sig: the byte-order mark makes Excel on Windows read the file as UTF-8
    with open(run_dir / "sync_report.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["video", "audio", "audio_offset_seconds", "confidence", "similarity",
                    "distinctness", "overlap_seconds", "status", "note"])
        for v in analysis.videos:
            ms = analysis.matches.get(v.path)
            if ms:
                for m in ms:
                    r = m.result
                    by_clock = m.method == "clock"
                    w.writerow([v.name, m.audio.name, f"{r.offset:.4f}",
                                "" if by_clock else f"{r.confidence:.1f}",
                                "" if by_clock else f"{r.similarity:.3f}",
                                "" if by_clock else f"{min(r.distinctness, 99):.2f}",
                                f"{r.overlap:.2f}",
                                "matched by camera clock" if by_clock else "matched",
                                _note(m)])
            else:
                w.writerow([v.name, "", "", "", "", "", "", "no match", analysis.reasons.get(v.path, "")])
        for a in analysis.unmatched_audios:
            w.writerow(["", a.name, "", "", "", "", "", "no match", analysis.reasons.get(a.path, "")])

    for v in analysis.videos:
        ms = analysis.matches.get(v.path)
        if not ms:
            continue
        info = {
            "video": dest[v.path].name,
            "source_video": str(v.path),
            "audio": [
                {
                    "file": m.audio.name,
                    "source": str(m.audio.path),
                    "offset_seconds": round(m.result.offset, 4),
                    "explanation": _explain(m.result.offset),
                    "confidence": None if m.method == "clock" else round(m.result.confidence, 1),
                    "method": m.method,
                    **({"approximate": f"placed by camera clock, accurate to about "
                                       f"±{m.uncertainty} s: check sync by eye"}
                       if m.method == "clock" else {}),
                }
                for m in ms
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
