"""Command-line interface."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .organize import organize, plan
from .pipeline import DEFAULT_THRESHOLD, analyze


def _progress(stage: str, done: int, total: int, msg: str, **info) -> None:
    if stage == "copy" and total:
        msg = f"{info.get('files_done', 0)}/{info.get('files_total', 0)} files, " \
              f"{done / 1e9:.2f}/{total / 1e9:.2f} GB  {msg}"
    pct = f"{100 * done / total:5.1f}%" if total else "      "
    sys.stderr.write(f"\r[{stage:<11}] {pct} {msg[:70]:<70}")
    sys.stderr.flush()
    if stage == "done":
        sys.stderr.write("\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="footage-reconciler",
        description="Pair video clips with their external audio using waveform sync. "
                    "Source files are only read and copied, never modified.",
    )
    p.add_argument("video_dir", type=Path, help="folder containing video footage")
    p.add_argument("audio_dir", type=Path, help="folder containing audio recordings")
    p.add_argument("-o", "--output", type=Path,
                   help="where to create the 'Grouped Footage <timestamp>' folder "
                        "(default: the parent of the video folder)")
    p.add_argument("-t", "--threshold", type=float, default=DEFAULT_THRESHOLD,
                   help=f"minimum match confidence (default {DEFAULT_THRESHOLD:g})")
    p.add_argument("--best-only", action="store_true",
                   help="keep only the best-matching recording (take) per video "
                        "(default keeps every recording that matches, e.g. boom + lav recorders)")
    p.add_argument("--no-recursive", action="store_true", help="don't look in sub-folders")
    p.add_argument("--dry-run", action="store_true", help="analyse and show the plan, copy nothing")
    p.add_argument("--no-xml", action="store_true", help="don't write the Premiere Pro XML")
    p.add_argument("--no-clock-fallback", action="store_true",
                   help="don't place clips with silent camera audio by the camera clock")
    p.add_argument("--mute-camera-audio", action="store_true",
                   help="disable the camera's scratch audio in the Premiere sequences")
    p.add_argument("--listen-slates", action="store_true",
                   help="transcribe the start of each take and label clips by the spoken "
                        "slate (scene/take); downloads a 470 MB speech model the first time")
    p.add_argument("--read-slates-on-camera", action="store_true",
                   help="also read the scene/take written on the clapperboard")
    p.add_argument("--slate-reader", choices=["apple", "windows", "rapidocr"], default=None,
                   help="text reader for --read-slates-on-camera (default: apple on macOS, "
                        "windows on Windows, rapidocr elsewhere)")
    p.add_argument("--label", choices=["clip", "scene-take"], default="clip",
                   help="name clip folders by clip name (default) or by the scene and take "
                        "entered on the sound recorder")
    p.add_argument("--audio-format", choices=["original", "mono", "stereo"], default="original",
                   help="write recorder audio as recorded (default), as mono files (one per "
                        "channel) or as stereo files")
    p.add_argument("-j", "--workers", type=int, default=None, help="parallel workers")
    args = p.parse_args(argv)

    try:
        analysis = analyze(args.video_dir, args.audio_dir, threshold=args.threshold,
                           best_only=args.best_only, recursive=not args.no_recursive,
                           workers=args.workers, progress=_progress,
                           clock_fallback=not args.no_clock_fallback,
                           listen_slates=args.listen_slates,
                           read_slates_on_camera=args.read_slates_on_camera,
                           slate_reader=args.slate_reader)
    except (ValueError, RuntimeError) as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 2

    print()
    for v in analysis.videos:
        ms = analysis.matches.get(v.path)
        if ms:
            for m in ms:
                extra = f" (by camera clock, ±{m.uncertainty} s)" if m.method == "clock" else ""
                extra += " (same take)" if m.linked_to else ""
                extra += " (silent)" if m.silent else ""
                print(f"  MATCH  {v.name}  <->  {m.audio.name}   offset {m.result.offset:+.3f}s  "
                      f"confidence {m.result.confidence:.1f}{extra}")
        else:
            print(f"  ----   {v.name}  ({analysis.reasons.get(v.path, 'no match')})")
    for a in analysis.unmatched_audios:
        print(f"  ----   {a.name}  ({analysis.reasons.get(a.path, 'no match')})")

    output = args.output or args.video_dir.expanduser().resolve().parent
    if args.dry_run:
        run_dir, ops = plan(analysis, output, label=args.label, audio_format=args.audio_format)
        print(f"\nDry run: would create {run_dir} with {len(ops)} file copies.")
        return 0
    try:
        run_dir = organize(analysis, output, progress=_progress, premiere_xml=not args.no_xml,
                           mute_camera_audio=args.mute_camera_audio,
                           label=args.label, audio_format=args.audio_format)
    except (ValueError, OSError) as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    print(f"\n\nDone -> {run_dir}")
    return 0
