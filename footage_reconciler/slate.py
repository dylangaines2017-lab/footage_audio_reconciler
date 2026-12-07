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
    heard: str          # what each source said, for the review table
    guess: bool = False  # worked out from other clips rather than read directly: check it
    sources: tuple[str, ...] = ()  # which sources support the label: recorder, camera mic, slate


@dataclass
class Reading:
    """What one source said about a clip's slate."""
    source: str                 # "recorder", "camera mic" or "slate"
    scene: str | None
    take: str | None
    phrase: str                 # the words (or slate text) it came from
    compact: tuple[str, ...] = ()  # run-together calls like "T32": scene T3 take 2, or T32?


def norm_scene(scene: str | None) -> str | None:
    """T-3, t 3 and T3 are the same scene."""
    if not scene:
        return None
    return re.sub(r"[\s._-]+", "", scene.upper()) or None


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


# A slate said run together, e.g. "T32" or "C-2-3-3": letters then 2-4 digits
_COMPACT = re.compile(r"\b([A-Z]{1,2})((?:-?\d){2,4})\b")


def compact_calls(text: str) -> tuple[str, ...]:
    """Run-together slate calls, which can't be split into scene and take on their own."""
    return tuple(m.group(1) + m.group(2).replace("-", "") for m in _COMPACT.finditer(text))


def read_transcript(source: str, text: str) -> Reading:
    scene, take, phrase = parse_slate(text)
    short = text[:80] + ("…" if len(text) > 80 else "")
    return Reading(source, norm_scene(scene), take, phrase or short,
                   () if scene else compact_calls(text))


def listen(listener: Listener, audio_path: Path, start: float, source: str = "recorder") -> Reading:
    """Transcribe 30 s of `audio_path` from `start` seconds and look for a slate."""
    return read_transcript(source, listener.transcribe(decode_window(audio_path, start)))


# ---------------------------------------------------------------------------
# Combining sources, and using the other clips of the shoot


def _describe(readings: list[Reading]) -> str:
    return " · ".join(f"{r.source}: “{r.phrase}”" for r in readings if r.phrase)


def combine(readings: list[Reading]) -> Slate:
    """One clip's label from what the recorder, the camera mic and the slate said.

    Spoken calls give the take most reliably; the written slate gives the exact
    scene name (it shows "T13" when the call sounded like "13")."""
    heard = _describe(readings)
    spoken = [r for r in readings if r.scene and r.source != "slate"]
    written = next((r for r in readings if r.source == "slate" and r.scene), None)
    if not spoken and not written:
        return Slate(None, None, heard)
    if spoken:
        def fullest(r: Reading) -> bool:  # "T3" beats "3" when both were heard
            return not any(_letter_prefixed(o.scene, r.scene) for o in spoken)
        # where the recorder and camera mic disagree, prefer the one the slate supports,
        # then the most specific scene, then a full scene + take, then the recorder
        best = max(spoken, key=lambda r: (bool(written and r.scene == written.scene),
                                          fullest(r), bool(r.take), r.source == "recorder"))
        scene, take = best.scene, best.take
        sources = [r.source for r in spoken if (r.scene, r.take) == (scene, take)]
        if written:
            ws = written.scene
            if ws == scene:
                sources.append("slate")
            elif _letter_prefixed(ws, scene):
                scene = ws  # heard "13", slate says "T13"
                sources.append("slate")
            elif _misread_t(ws) in (scene, "T" + scene):
                scene = "T" + scene.removeprefix("T")  # slate "713" is a handwritten T13
                sources.append("slate")
            if not take and written.take:
                take = written.take
        return Slate(scene, take or _take_from_calls(scene, readings), heard,
                     sources=tuple(sources))
    return Slate(written.scene, written.take or _take_from_calls(written.scene, readings), heard,
                 sources=("slate",))


def _letter_prefixed(full: str | None, short: str | None) -> bool:
    """True for ("T13", "13"): the same scene with letters in front."""
    return bool(full and short and full != short and full.endswith(short)
                and full[: -len(short)].isalpha())


def _misread_t(scene: str) -> str | None:
    """A handwritten T is often read as 7 or 1: "713" may be T13."""
    m = re.fullmatch(r"[71](\d{1,3}[A-Z]?)", scene or "")
    return m.group(1) if m else None


def _take_from_calls(scene: str, readings: list[Reading]) -> str | None:
    """A run-together call like "T32" when the scene is known to be T3: take 2."""
    for call in (c for r in readings for c in r.compact):
        rest = call[len(scene):] if call.startswith(scene) else ""
        if rest.isdigit() and 0 < int(rest) < 100:
            return str(int(rest))
    return None


def resolve_across_clips(clips: list[tuple[Slate, list[Reading]]]) -> None:
    """Use the rest of the shoot (clips in shooting order) to fill in unclear calls.

    * A run-together call like "T32" is split using scene names found elsewhere:
      if scene T3 exists, it's T3 take 2.
    * A scene heard as "14" when the clips around it are "T14" becomes T14.
    Both are marked as guesses for the user to check."""
    known = {sl.scene for sl, _ in clips if sl.scene and not sl.guess}
    for i, (sl, readings) in enumerate(clips):
        if sl.scene:
            continue
        written = next((r.scene for r in readings if r.source == "slate" and r.scene), None)
        options = set()
        for call in (c for r in readings for c in r.compact):
            letters = re.match(r"[A-Z]+", call).group(0)
            digits = call[len(letters):]
            for k in range(1, len(digits)):
                scene, take = letters + digits[:k], digits[k:]
                if (scene == written or (not written and scene in known)) and 0 < int(take) < 100:
                    options.add((scene, str(int(take))))
        if len(options) == 1:
            sl.scene, sl.take = options.pop()
            sl.guess = True
    known = {sl.scene for sl, _ in clips if sl.scene and not sl.guess}
    for sl, readings in clips:
        # only the slate saw it, and it read "710": T10, if T10 is a scene on this shoot
        rest = _misread_t(sl.scene) if sl.sources == ("slate",) else None
        if rest and "T" + rest in known and sl.scene not in known - {sl.scene}:
            sl.scene, sl.guess = "T" + rest, True
            sl.take = sl.take or _take_from_calls(sl.scene, readings)
    for i, (sl, readings) in enumerate(clips):
        if not sl.scene or not sl.scene.isdigit() or "slate" in sl.sources:
            continue
        near = {o.scene for o, _ in clips[max(0, i - 3): i + 4] if o is not sl and o.scene}
        fuller = {n for n in near if n.endswith(sl.scene) and n[: -len(sl.scene)].isalpha()}
        if len(fuller) == 1:
            sl.scene = fuller.pop()
            sl.guess = True
