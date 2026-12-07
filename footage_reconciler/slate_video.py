"""Read the slate (clapperboard) written on camera. Nothing leaves the computer.

Three text readers can do the reading (one file each):
  apple    - macOS's built-in reader (ocr_apple.py); the default on a Mac
  windows  - Windows' built-in reader (ocr_windows.py); the default on Windows
  rapidocr - RapidOCR (ocr_rapid.py); Windows, Mac or Linux, Python 3.14 or older

Frames from the first seconds of the clip are read. On a slate, the words SCENE
and TAKE are printed and the values are written by hand below them, so the
handwriting under each label is taken as its value. Each frame is read
separately and the most common reading wins, because a single frame is often
misread (T13 as 713).

Handwritten scene names (T13, M-3) read well. A lone handwritten take number is
often missed; spoken calls are better for takes.
"""
from __future__ import annotations

import platform
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Callable

from . import ocr_apple, ocr_rapid, ocr_windows
from .slate import Reading, norm_scene

SECONDS = 15.0     # how much of the start of the clip to look at
FPS = 2            # frames read per second
LONG_SIDE = 1920   # frames are scaled down to this, which keeps small slates readable

READERS = {"apple": ocr_apple, "windows": ocr_windows, "rapidocr": ocr_rapid}

_LABELS = {"PROD", "PROD.", "ROLL", "SCENE", "TAKE", "DIRECTOR", "CAMERA", "DATE", "SYNC",
           "FILTER", "MOS"}

Rows = list[tuple[str, float, float, float, float, float]]


def default_reader() -> str:
    return {"Darwin": "apple", "Windows": "windows"}.get(platform.system(), "rapidocr")


def choices() -> list[str]:
    """The readers worth offering on this computer, the default first."""
    return {"Darwin": ["apple"], "Windows": ["windows", "rapidocr"]}.get(platform.system(),
                                                                       ["rapidocr"])


def available(reader: str | None = None) -> str | None:
    """None if the reader can be used here, otherwise why not."""
    reader = reader or default_reader()
    if reader not in READERS:
        return f"unknown text reader '{reader}'"
    return READERS[reader].available()


def describe() -> list[dict]:
    """For the web page: each reader offered here, and whether it works."""
    return [{"id": r, "name": READERS[r].NAME, "problem": available(r)} for r in choices()]


def get_reader(reader: str | None = None) -> Callable[[Path], Rows]:
    reader = reader or default_reader()
    problem = available(reader)
    if problem:
        raise RuntimeError(problem)
    return READERS[reader].Reader()


def _value_below(rows: Rows, label: str, clean: Callable[[str], str | None]) -> str | None:
    """The value written under a printed label such as SCENE: the nearest text below
    it that looks like a value (so a printed "Day / Night / Int / Ext" line or a
    date under the label is skipped)."""
    lab = next((r for r in rows if r[0].strip().upper().rstrip(":.") == label), None)
    if lab is None:
        return None
    _, _, x, y, w, h = lab
    found = []
    for text, conf, tx, ty, tw, th in rows:
        t = text.strip()
        if not t or t.upper().rstrip(":.,") in _LABELS:
            continue
        centre = tx + tw / 2
        if (x - 1.0 * w <= centre <= x + 2.0 * w) and (y + 0.4 * h <= ty <= y + 5 * h):
            value = clean(t)
            if value:
                found.append((ty, value))
    return min(found)[1] if found else None


def _clean_scene(text: str | None) -> str | None:
    if not text:
        return None
    m = re.fullmatch(r"\s*([A-Za-z]{0,2}\s*-?\s*\d{1,3}\s*[A-Za-z]?)\s*", text)
    return norm_scene(m.group(1)) if m else None


def _clean_take(text: str | None) -> str | None:
    if not text:
        return None
    m = re.fullmatch(r"\s*(\d{1,3})\s*", text)
    return str(int(m.group(1))) if m else None


def _is_slate(rows: Rows) -> bool:
    return any(r[0].strip().upper().rstrip(":.") in ("SCENE", "TAKE") for r in rows)


def read_slate(video: Path, reader: Callable[[Path], Rows] | None = None) -> Reading:
    reader = reader or get_reader()
    scenes: Counter = Counter()
    takes: Counter = Counter()
    seen = 0
    with tempfile.TemporaryDirectory(prefix="slate-") as tmp:
        scale = (f"scale='if(gt(iw,ih),{LONG_SIDE},-2)':'if(gt(iw,ih),-2,{LONG_SIDE})'")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-t", f"{SECONDS}", "-i", str(video),
                        "-vf", f"fps={FPS},{scale}", "-q:v", "3", str(Path(tmp) / "f%03d.jpg")],
                       capture_output=True, stdin=subprocess.DEVNULL)
        for frame in sorted(Path(tmp).glob("f*.jpg")):
            rows = reader(frame)
            if not _is_slate(rows):
                if seen >= 4:
                    break  # the slate has left the frame
                continue
            seen += 1
            sc = _value_below(rows, "SCENE", _clean_scene)
            tk = _value_below(rows, "TAKE", _clean_take)
            if sc:
                scenes[sc] += 1
            if tk:
                takes[tk] += 1
    if not seen:
        return Reading("slate", None, None, "")
    # a value needs to be read the same way at least twice, unless it was only seen once
    scene = next((v for v, n in scenes.most_common(1) if n >= 2 or seen == 1), None)
    take = next((v for v, n in takes.most_common(1) if n >= 2 or seen == 1), None)
    shown = "scene " + (scene or "?") + ", take " + (take or "?")
    return Reading("slate", scene, take, shown if (scene or take) else "slate seen but not readable")
