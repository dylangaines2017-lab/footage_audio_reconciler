"""Read the slate (clapperboard) written on camera, using macOS's built-in text
recognition (Apple Vision). Mac only; nothing leaves the computer.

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

from .slate import Reading, norm_scene

SECONDS = 15.0     # how much of the start of the clip to look at
FPS = 2            # frames read per second
LONG_SIDE = 1920   # frames are scaled down to this, which keeps small slates readable

_LABELS = {"PROD", "PROD.", "ROLL", "SCENE", "TAKE", "DIRECTOR", "CAMERA", "DATE", "SYNC",
           "FILTER", "MOS"}


def available() -> str | None:
    if platform.system() != "Darwin":
        return "reading slates on camera is only available on macOS"
    try:
        import Quartz  # noqa: F401
        import Vision  # noqa: F401
    except ImportError:
        return ("the macOS text-recognition bridge isn't installed. Re-run the app's setup: "
                "delete the .venv folder and start the app again")
    return None


def _ocr(path: Path) -> list[tuple[str, float, float, float, float, float]]:
    """[(text, confidence, x, y, width, height)] with y measured from the top (0-1)."""
    import Quartz
    import Vision
    from Foundation import NSURL

    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None) if src else None
    if img is None:
        return []
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None)
    handler.performRequests_error_([req], None)
    out = []
    for obs in req.results() or []:
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        b = obs.boundingBox()
        out.append((cand[0].string(), float(cand[0].confidence()), b.origin.x,
                    1 - b.origin.y - b.size.height, b.size.width, b.size.height))
    return out


def _value_below(rows, label: str) -> str | None:
    """The text written under a printed label such as SCENE."""
    lab = next((r for r in rows if r[0].strip().upper().rstrip(":.") == label), None)
    if lab is None:
        return None
    _, _, x, y, w, h = lab
    best = None
    for text, conf, tx, ty, tw, th in rows:
        t = text.strip()
        if not t or t.upper().rstrip(":.,") in _LABELS:
            continue
        centre = tx + tw / 2
        if (x - 1.0 * w <= centre <= x + 2.0 * w) and (y + 0.4 * h <= ty <= y + 5 * h):
            if best is None or ty < best[1]:
                best = (t, ty)
    return best[0] if best else None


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


def read_slate(video: Path) -> Reading:
    scenes: Counter = Counter()
    takes: Counter = Counter()
    seen = 0
    with tempfile.TemporaryDirectory(prefix="slate-") as tmp:
        scale = (f"scale='if(gt(iw,ih),{LONG_SIDE},-2)':'if(gt(iw,ih),-2,{LONG_SIDE})'")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-t", f"{SECONDS}", "-i", str(video),
                        "-vf", f"fps={FPS},{scale}", "-q:v", "3", str(Path(tmp) / "f%03d.jpg")],
                       capture_output=True, stdin=subprocess.DEVNULL)
        for frame in sorted(Path(tmp).glob("f*.jpg")):
            rows = _ocr(frame)
            if not any(r[0].strip().upper().rstrip(":.") in ("SCENE", "TAKE") for r in rows):
                if seen >= 4:
                    break  # the slate has left the frame
                continue
            seen += 1
            sc = _clean_scene(_value_below(rows, "SCENE"))
            tk = _clean_take(_value_below(rows, "TAKE"))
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
