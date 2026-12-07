"""Listen for spoken slates ("scene 12, take 3") at the start of each take.

Uses OpenAI's Whisper speech recognition model, run locally through CTranslate2.
Nothing is sent over the internet; the model (~470 MB) is downloaded once from
Hugging Face and cached.

Only one 30-second window per clip is transcribed: from a little before the
camera started to a little after, where slates are called. The transcript is
then searched for slate patterns. Speech recognition makes mistakes, so results
are shown for review (and can be edited) before anything is named after them.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MODEL_REPO = "Systran/faster-whisper-small.en"
MODEL_SIZE_MB = 470
SR = 16000
WINDOW = 30.0         # seconds (Whisper's fixed input length)
LEAD_IN = 18.0        # seconds before the camera started to include
# Nudges the model towards writing slates the way they're said on set.
PROMPT = "Camera speeding, sound speeding. Scene 12A, take 3. Mark."


@dataclass
class Slate:
    scene: str | None
    take: str | None
    heard: str          # the words the slate was read from (or the start of the transcript)


# ---------------------------------------------------------------------------
# Parsing


_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_NUMBER_WORDS = re.compile(
    r"\b(?:(" + "|".join(_TENS) + r")(?:[\s-](" + "|".join(list(_UNITS)[1:10]) + r"))?|("
    + "|".join(_UNITS) + r"))\b", re.I)


def _numbers_to_digits(text: str) -> str:
    def sub(m: re.Match) -> str:
        if m.group(1):
            return str(_TENS[m.group(1).lower()] + (_UNITS[m.group(2).lower()] if m.group(2) else 0))
        return str(_UNITS[m.group(3).lower()])
    return _NUMBER_WORDS.sub(sub, text)


# Phonetic letters after a scene number: "21 apple" -> 21A (film and NATO alphabets)
_PHONETIC = {
    "A": "alpha apple able", "B": "bravo baker boy", "C": "charlie charles", "D": "delta david dog",
    "E": "echo edward easy", "F": "foxtrot frank fox", "G": "golf george", "H": "hotel henry",
    "J": "juliet john jig", "K": "kilo king", "L": "lima lincoln love", "M": "mike mary",
    "N": "november nancy nan", "P": "papa peter", "Q": "quebec queen", "R": "romeo robert roger",
    "S": "sierra sam sugar", "T": "tango tom", "U": "uniform union uncle", "V": "victor",
    "W": "whiskey william", "X": "xray x-ray", "Y": "yankee yellow", "Z": "zulu zebra",
}
_PHONETIC_WORD = {w: letter for letter, ws in _PHONETIC.items() for w in ws.split()}
_PHONETIC_AFTER_NUMBER = re.compile(
    r"\b(\d{1,3})[\s-]+(" + "|".join(map(re.escape, _PHONETIC_WORD)) + r")\b", re.I)


def _phonetic_letters(text: str) -> str:
    return _PHONETIC_AFTER_NUMBER.sub(lambda m: m.group(1) + _PHONETIC_WORD[m.group(2).lower()], text)


_SEP = r"[\s,.:;-]*"
_TAKE_NO = r"(\d{1,3})\b"
# a scene "name" with a number in it: 12, 12A, C3, T5, M5, 101B
_SCENE_NUM = r"([A-Z]{0,2}\d{1,3}[A-Z]?)\b"
# after the word "scene", letters alone are fine too: "scene TA"
_SCENE_ANY = r"([A-Z]{0,2}\d{0,3}[A-Z]?)\b"

_PATTERNS = [
    # scene 12, take 3  /  scene T5 take 2
    re.compile(r"\bscene" + _SEP + _SCENE_ANY + _SEP + r"(?:take|tk)" + _SEP + _TAKE_NO, re.I),
    # take 3, scene 12
    re.compile(r"\b(?:take|tk)" + _SEP + _TAKE_NO + _SEP + r"scene" + _SEP + _SCENE_ANY, re.I),
    # C3, take 1  /  12A take 2
    re.compile(r"\b" + _SCENE_NUM + _SEP + r"(?:take|tk)" + _SEP + _TAKE_NO, re.I),
    # T5-2  /  M5. 2. Mark  /  12A 3 mark
    re.compile(r"\b([A-Z]{1,2}\d{1,3})-(\d{1,2})\b", re.I),
    re.compile(r"\b" + _SCENE_NUM + r"[\s,.-]+(\d{1,2})[\s,.]+mark\b", re.I),
]


def parse_slate(text: str) -> tuple[str | None, str | None, str | None]:
    """Find the earliest slate in a transcript. Returns (scene, take, phrase)."""
    norm = _phonetic_letters(_numbers_to_digits(text))
    found = []
    for i, pat in enumerate(_PATTERNS):
        m = pat.search(norm)
        if not m:
            continue
        a, b = m.group(1), m.group(2)
        scene, take = (b, a) if i == 1 else (a, b)
        scene = scene.upper().strip(" -.")
        if not scene:
            continue
        found.append((m.start(), scene, str(int(take)), m.group(0).strip(" ,.")))
    if not found:
        return None, None, None
    _, scene, take, phrase = min(found)
    return scene, take, phrase


# ---------------------------------------------------------------------------
# Speech recognition


def available() -> str | None:
    """None if speech recognition can run, else a reason it can't."""
    try:
        import ctranslate2  # noqa: F401
        import huggingface_hub  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError as e:
        return (f"speech recognition isn't installed ({e.name}). Re-run the app's setup: "
                "delete the .venv folder and start the app again")
    return None


def _mel_filters(n_mels: int = 80, n_fft: int = 400) -> np.ndarray:
    """Slaney-style mel filterbank, as used by Whisper (librosa defaults)."""
    def hz_to_mel(f):
        f = np.asarray(f, float)
        lin = f / (200 / 3)
        return np.where(f >= 1000, 15 + np.log(np.maximum(f, 1e-10) / 1000) / (np.log(6.4) / 27), lin)

    def mel_to_hz(m):
        m = np.asarray(m, float)
        return np.where(m >= 15, 1000 * np.exp((np.log(6.4) / 27) * (m - 15)), (200 / 3) * m)

    fft_freqs = np.linspace(0, SR / 2, 1 + n_fft // 2)
    mel_f = mel_to_hz(np.linspace(hz_to_mel(0), hz_to_mel(SR / 2), n_mels + 2))
    fdiff = np.diff(mel_f)
    ramps = mel_f[:, None] - fft_freqs[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper))
    weights *= (2.0 / (mel_f[2:n_mels + 2] - mel_f[:n_mels]))[:, None]
    return weights.astype(np.float32)


def log_mel(audio: np.ndarray, n_mels: int = 80) -> np.ndarray:
    """Whisper's input: log-mel spectrogram of exactly 30 s (3000 frames)."""
    n = int(WINDOW * SR)
    audio = np.pad(audio[:n].astype(np.float32), (0, max(0, n - len(audio))))
    n_fft, hop = 400, 160
    padded = np.pad(audio, n_fft // 2, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, n_fft)[::hop][:-1]
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n_fft) / n_fft)).astype(np.float32)
    power = np.abs(np.fft.rfft(frames * window, axis=1)) ** 2
    mel = _mel_filters(n_mels, n_fft) @ power.T
    log_spec = np.log10(np.maximum(mel, 1e-10))
    log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
    return ((log_spec + 4.0) / 4.0).astype(np.float32)


class Listener:
    """Loads the model once; transcribe() is then about 1-2 s per clip on a laptop."""

    def __init__(self, on_download=lambda: None) -> None:
        import ctranslate2
        import tokenizers
        from huggingface_hub import snapshot_download

        try:
            path = snapshot_download(MODEL_REPO, local_files_only=True)
        except Exception:  # noqa: BLE001 - not cached yet
            on_download()
            path = snapshot_download(MODEL_REPO)
        self.model = ctranslate2.models.Whisper(
            path, device="cpu", compute_type="int8", intra_threads=os.cpu_count() or 4)
        self.tok = tokenizers.Tokenizer.from_file(str(Path(path) / "tokenizer.json"))
        tid = self.tok.token_to_id
        self.eot = tid("<|endoftext|>")
        prompt_ids = self.tok.encode(" " + PROMPT, add_special_tokens=False).ids
        # English-only model: no language/task tokens
        self.prompt = [tid("<|startofprev|>"), *prompt_ids,
                       tid("<|startoftranscript|>"), tid("<|notimestamps|>")]

    def transcribe(self, audio: np.ndarray) -> str:
        import ctranslate2
        feats = ctranslate2.StorageView.from_array(np.ascontiguousarray(log_mel(audio)[None]))
        res = self.model.generate(feats, [self.prompt], beam_size=1, max_length=224,
                                  suppress_blank=True)
        ids = [t for t in res[0].sequences_ids[0] if t < self.eot]
        return self.tok.decode(ids).strip()


def decode_window(path: Path, start: float, seconds: float = WINDOW) -> np.ndarray:
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(path),
         "-t", f"{seconds}", "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"],
        capture_output=True, stdin=subprocess.DEVNULL)
    return np.frombuffer(proc.stdout, np.float32)


def listen(listener: Listener, audio_path: Path, camera_start: float) -> Slate:
    """camera_start: where in the recording the camera started (the sync offset)."""
    text = listener.transcribe(decode_window(audio_path, camera_start - LEAD_IN))
    scene, take, phrase = parse_slate(text)
    return Slate(scene, take, phrase or (text[:80] + ("…" if len(text) > 80 else "")))
