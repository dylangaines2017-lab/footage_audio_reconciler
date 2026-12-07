"""Text reader: macOS's built-in text recognition (Apple Vision). Mac only."""
from __future__ import annotations

import platform
from pathlib import Path

NAME = "Apple's built-in reader"


def available() -> str | None:
    if platform.system() != "Darwin":
        return "Apple's reader is only available on macOS"
    try:
        import Quartz  # noqa: F401
        import Vision  # noqa: F401
    except ImportError:
        return ("the macOS text-recognition bridge isn't installed. Re-run the app's setup: "
                "delete the .venv folder and start the app again")
    return None


class Reader:
    def __call__(self, path: Path) -> list[tuple[str, float, float, float, float, float]]:
        """[(text, confidence, x, y, width, height)], 0-1 with y measured from the top."""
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
