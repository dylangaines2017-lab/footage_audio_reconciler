"""Text reader: Windows' built-in text recognition (Windows.Media.Ocr), the same one
the Snipping Tool uses. Windows 10/11 only; nothing to download beyond the small
Python bridge (pywinrt), which needs Python 3.11 or newer.

Windows groups text into whole lines, so "ROLL   SCENE   TAKE" printed across a
slate comes back as one line. Lines are split wherever there's a wide gap between
words, which gives back the separate boxes (labels and handwriting) the slate
rules in slate_video.py look for.
"""
from __future__ import annotations

import asyncio
import platform
import sys
from pathlib import Path

NAME = "Windows' built-in reader"

GAP = 1.0  # a gap wider than this many line-heights separates two pieces of text


def _engine():
    from winrt.windows.media.ocr import OcrEngine
    return OcrEngine.try_create_from_user_profile_languages()


def available() -> str | None:
    if platform.system() != "Windows":
        return "Windows' reader is only available on Windows"
    try:
        import winrt.windows.graphics.imaging  # noqa: F401
        import winrt.windows.media.ocr  # noqa: F401
        import winrt.windows.storage  # noqa: F401
    except ImportError:
        if sys.version_info < (3, 11):
            return "Windows' reader needs Python 3.11 or newer; see the README"
        return ("the Windows text-recognition bridge isn't installed. Re-run the app's setup: "
                "delete the .venv folder and start the app again")
    try:
        if _engine() is None:
            return ("Windows has no text-recognition language installed. Add English in "
                    "Settings > Time & language > Language & region")
    except Exception as e:  # noqa: BLE001
        return f"Windows' text recognition didn't start ({e})"
    return None


def _segments(words, W: int, H: int):
    """Split one line's words wherever there's a wide gap: [(text, x, y, w, h)] in 0-1."""
    rects = [(w.text, w.bounding_rect) for w in words]
    if not rects:
        return []
    height = sorted(r.height for _, r in rects)[len(rects) // 2]
    groups, cur = [], [rects[0]]
    for prev, nxt in zip(rects, rects[1:]):
        if nxt[1].x - (prev[1].x + prev[1].width) > GAP * height:
            groups.append(cur)
            cur = []
        cur.append(nxt)
    groups.append(cur)
    out = []
    for g in groups:
        x0 = min(r.x for _, r in g)
        y0 = min(r.y for _, r in g)
        x1 = max(r.x + r.width for _, r in g)
        y1 = max(r.y + r.height for _, r in g)
        out.append((" ".join(t for t, _ in g), x0 / W, y0 / H, (x1 - x0) / W, (y1 - y0) / H))
    return out


class Reader:
    def __init__(self) -> None:
        self._ocr = _engine()
        if self._ocr is None:
            raise RuntimeError(available() or "Windows' text recognition didn't start")

    async def _read(self, path: Path):
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.storage import FileAccessMode, StorageFile

        file = await StorageFile.get_file_from_path_async(str(Path(path).resolve()))
        stream = await file.open_async(FileAccessMode.READ)
        try:
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            W, H = decoder.pixel_width, decoder.pixel_height
            result = await self._ocr.recognize_async(bitmap)
        finally:
            stream.close()
        out = []
        for line in result.lines:
            for text, x, y, w, h in _segments(list(line.words), W, H):
                out.append((text, 1.0, x, y, w, h))  # Windows gives no confidence
        return out

    def __call__(self, path: Path) -> list[tuple[str, float, float, float, float, float]]:
        return asyncio.run(self._read(path))
