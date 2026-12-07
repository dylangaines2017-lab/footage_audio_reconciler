"""Text reader: RapidOCR (PaddleOCR models run with onnxruntime). Works on Windows,
macOS and Linux; downloads about 30 MB of models the first time it's used.

onnxruntime isn't published for Python 3.15 yet, so on 3.15 this reader is
unavailable and the app says so.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

NAME = "RapidOCR"


def available() -> str | None:
    try:
        import onnxruntime  # noqa: F401
        import rapidocr  # noqa: F401
    except ImportError:
        if sys.version_info >= (3, 15):
            return (f"RapidOCR needs Python 3.14 or older (this is Python "
                    f"{sys.version_info.major}.{sys.version_info.minor}); see the README")
        return ("RapidOCR isn't installed. Re-run the app's setup: delete the .venv folder "
                "and start the app again")
    return None


class Reader:
    def __init__(self) -> None:
        from rapidocr import RapidOCR
        self._engine = RapidOCR()
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)  # it logs every empty frame

    def __call__(self, path: Path) -> list[tuple[str, float, float, float, float, float]]:
        r = self._engine(str(path))
        if r.boxes is None or r.img is None:
            return []
        H, W = r.img.shape[:2]
        out = []
        for box, text, score in zip(r.boxes, r.txts, r.scores):
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            out.append((str(text), float(score), min(xs) / W, min(ys) / H,
                        (max(xs) - min(xs)) / W, (max(ys) - min(ys)) / H))
        return out
