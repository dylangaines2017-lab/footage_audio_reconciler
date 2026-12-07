"""Spoken-slate labels: parsing transcripts, user edits, and the listening step."""
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from footage_reconciler import slate, slate_video
from footage_reconciler.slate import Reading, combine, resolve_across_clips
from footage_reconciler.organize import organize
from footage_reconciler.pipeline import analyze
from footage_reconciler.web import set_scene_take

from .test_end_to_end import analysis, shoot  # noqa: F401  (module fixtures)


@pytest.mark.parametrize("heard, expected", [
    # transcripts from a real shoot
    ("Roll in audio, rolling camera, scene 12 take 2", ("12", "2")),
    ("Sound speeding, camera speeding, scene 13, take 7", ("13", "7")),
    ("Scene T13, take 8", ("T13", "8")),
    ("Z1, take 1 | And that's why I take Zinn 6-milligram pouches", ("Z1", "1")),
    ("So speed, T5-2", ("T5", "2")),
    ("Rolling. Can you move a slate a little bit? M5. 2. Mark", ("M5", "2")),
    ("13, 2. Mark", ("13", "2")),
    ("take 1. Scene 1", ("1", "1")),
    # words and phonetic letters
    ("Scene twenty-one apple, take four", ("21A", "4")),
    ("scene 4 bravo, take 2", ("4B", "2")),
    ("take two, scene 4B", ("4B", "2")),
    # no slate, or too ambiguous to guess
    ("Sound rolling, sound rolling.", (None, None)),
    ("Camera speeding, sound speeding. 3, 2, 1, action.", (None, None)),
    ("I'm going to take a side like that.", (None, None)),
    ("Sound speeding. Scene. Scene 3, 2, 2. Move back a bit.", (None, None)),
    ("", (None, None)),
])
def test_parse_slate(heard, expected):
    assert slate.parse_slate(heard)[:2] == expected


def test_log_mel_shape_and_range():
    mel = slate.log_mel(np.zeros(16000 * 5, np.float32))
    assert mel.shape == (80, 3000) and mel.dtype == np.float32


def test_listening_skipped_cleanly_without_speech_recognition(shoot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slate, "available", lambda: "speech recognition isn't installed (x)")
    root, _ = shoot
    an = analyze(root / "Video", root / "Audio", listen_slates=True)
    assert an.matches and not an.slates
    assert "Didn't listen for slates" in an.to_dict()["slate_note"]


def test_edited_labels_name_the_folders(shoot, analysis, tmp_path):  # noqa: F811
    groups = {Path(g["video"]).name: g["video"] for g in analysis.to_dict()["groups"]}
    analysis.slates.clear()
    try:
        set_scene_take(analysis, {
            groups["C0002.MP4"]: {"scene": "7/B", "take": "2"},   # typed in by the user
            groups["C0005.MP4"]: {"scene": "", "take": ""},        # label removed
        })
        run = organize(analysis, tmp_path, label="scene-take")
        assert (run / "Sc7-B Tk2 - C0002").is_dir()  # "/" made safe for a folder name
        assert (run / "C0005").is_dir()              # recorder said 12A, but the user cleared it
        assert (run / "C0001").is_dir()              # untouched: no scene anywhere
    finally:
        analysis.overrides.clear()


@pytest.mark.skipif(slate.available() is not None or shutil.which("say") is None,
                    reason="needs speech recognition installed and macOS text-to-speech")
def test_hears_a_spoken_slate(tmp_path):
    """End to end with a synthetic voice (macOS only; downloads the model if needed)."""
    aiff = tmp_path / "slate.aiff"
    subprocess.run(["say", "-o", str(aiff), "Camera speeding. Sound speeding. Scene twelve apple, "
                    "take three. Mark."], check=True)
    wav = tmp_path / "slate.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(aiff), "-af", "adelay=4000,apad=pad_dur=20",
                    "-ar", "48000", str(wav)], check=True)
    heard = slate.listen(slate.Listener(), wav, 2.0)
    assert (heard.scene, heard.take) == ("12A", "3"), heard


def _r(source, scene=None, take=None, compact=()):
    return Reading(source, scene, take, "", tuple(compact))


@pytest.mark.parametrize("readings, expected", [
    # all agree
    ([_r("recorder", "T13", "7"), _r("camera mic", "T13", "7"), _r("slate", "T13", "7")],
     ("T13", "7", ("recorder", "camera mic", "slate"))),
    # the slate shows the letter the voices dropped
    ([_r("recorder", "13", "7"), _r("slate", "T13")], ("T13", "7", ("recorder", "slate"))),
    # the camera mic heard the letter, the recorder didn't
    ([_r("recorder", "3", "1"), _r("camera mic", "T3", "1")], ("T3", "1", ("camera mic",))),
    # a handwritten T read as 7
    ([_r("recorder", "10", "1"), _r("slate", "710", "1")], ("T10", "1", ("recorder", "slate"))),
    # only the slate is readable; the take comes from a run-together call "T32"
    ([_r("camera mic", compact=["T32"]), _r("slate", "T3")], ("T3", "2", ("slate",))),
    # where the voices disagree, the one the slate supports wins
    ([_r("recorder", "Z1", "1"), _r("camera mic", "Z2", "1"), _r("slate", "Z2")],
     ("Z2", "1", ("camera mic", "slate"))),
    ([], (None, None, ())),
])
def test_combine(readings, expected):
    sl = combine(readings)
    assert (sl.scene, sl.take, sl.sources) == expected


def test_resolve_across_clips():
    clips = [([_r("recorder", "T14", "1")]),
             ([_r("camera mic", "14", "2")]),                # neighbours say T14
             ([_r("camera mic", compact=["M32"])]),          # M3 is a scene on this shoot
             ([_r("recorder", "M3", "1")]),
             ([_r("slate", "710")]),                         # T10 is a scene on this shoot
             ([_r("recorder", "T10", "1")]),
             ([_r("camera mic", compact=["Q57"])])]           # no Q scenes: leave blank
    results = [(combine(rs), rs) for rs in clips]
    resolve_across_clips(results)
    got = [(sl.scene, sl.take, sl.guess) for sl, _ in results]
    assert got == [("T14", "1", False), ("T14", "2", True), ("M3", "2", True), ("M3", "1", False),
                   ("T10", None, True), ("T10", "1", False), (None, None, False)]


SLATE_PNG = Path(__file__).parent / "data" / "slate_T13_7.png"  # printed slate: T13, take 7


def _slate_video(path: Path) -> None:
    """A 4 s clip of the test slate picture."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(SLATE_PNG), "-t", "4",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(path)],
                   check=True)


@pytest.mark.parametrize("reader", ["apple", "windows", "rapidocr"])
def test_reads_slate_on_camera(tmp_path, reader):
    if slate_video.available(reader):
        pytest.skip(slate_video.available(reader))
    clip = tmp_path / "C0100.MP4"
    _slate_video(clip)
    r = slate_video.read_slate(clip, slate_video.get_reader(reader))
    assert (r.source, r.scene, r.take) == ("slate", "T13", "7"), r


@pytest.mark.parametrize("reader", ["apple", "windows", "rapidocr"])
def test_no_slate_on_camera(shoot, reader):  # noqa: F811
    if slate_video.available(reader):
        pytest.skip(slate_video.available(reader))
    root, _ = shoot
    r = slate_video.read_slate(root / "Video" / "C0002.MP4", slate_video.get_reader(reader))
    assert (r.scene, r.take) == (None, None)


def test_value_below_skips_printed_text():
    # (text, confidence, x, y, w, h), y from the top
    rows = [("SCENE", 1, 0.33, 0.30, 0.08, 0.05), ("TAKE", 1, 0.70, 0.30, 0.07, 0.05),
            ("Day Night Int Ext MOS", 1, 0.33, 0.37, 0.30, 0.04),   # nearest, but not a value
            ("T-13", 1, 0.34, 0.45, 0.10, 0.12), ("7", 1, 0.72, 0.45, 0.04, 0.12),
            ("DATE: 10/10/25", 1, 0.33, 0.62, 0.20, 0.05)]
    assert slate_video._value_below(rows, "SCENE", slate_video._clean_scene) == "T13"
    assert slate_video._value_below(rows, "TAKE", slate_video._clean_take) == "7"


def test_windows_lines_split_at_wide_gaps():
    from types import SimpleNamespace as NS

    from footage_reconciler.ocr_windows import _segments

    def word(text, x, w, y=100, h=40):
        return NS(text=text, bounding_rect=NS(x=x, y=y, width=w, height=h))
    # "ROLL    SCENE    TAKE" printed across the slate arrives as one line
    got = _segments([word("ROLL", 100, 80), word("SCENE", 400, 120), word("TAKE", 900, 90)],
                    1000, 1000)
    assert [t for t, *_ in got] == ["ROLL", "SCENE", "TAKE"]
    # "T 13" written with a small gap stays together
    got = _segments([word("T", 400, 30), word("13", 445, 60), word("7", 900, 30)], 1000, 1000)
    assert [t for t, *_ in got] == ["T 13", "7"]
    assert got[0][1:] == (0.4, 0.1, 0.105, 0.04)


def test_reader_choices():
    for r in slate_video.describe():
        assert r["id"] in slate_video.READERS and r["name"]
    assert slate_video.available("nope") == "unknown text reader 'nope'"
