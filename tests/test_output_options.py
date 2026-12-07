"""Scene/take labels and mono/stereo audio output."""
import json
import subprocess
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from footage_reconciler.media import probe, read_scene_take
from footage_reconciler.organize import Op, _convert, organize

from .fixtures import SR, bwf_stamp, rec_time, write_wav
from .test_end_to_end import analysis, shoot  # noqa: F401  (module fixtures)

TAKE = "251004_101500"


def _pcm(path: Path) -> np.ndarray:
    """Samples as (n, channels) int32, decoded exactly (no resampling)."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s32le",
                          "-acodec", "pcm_s32le", "-"], capture_output=True, check=True).stdout
    ch = probe(path, "audio").audio_channels
    return np.frombuffer(out, "<i4").reshape(-1, ch)


def test_scene_take_read_from_ixml(analysis):  # noqa: F811
    groups = {Path(g["video"]).name: g for g in analysis.to_dict()["groups"]}
    # C0005 matched the take by sound, C0006 by camera clock: both get its scene/take
    for clip in ("C0005.MP4", "C0006_SILENTCAM.MP4"):
        assert (groups[clip]["scene"], groups[clip]["take"]) == ("12A", "3")
    assert groups["C0002.MP4"]["scene"] is None  # recorder had no scene entered


@pytest.mark.parametrize("description, expected", [
    ("zTAKE=001\r\nzSCENE=101026_140517\r\n", (None, None)),  # Zoom default: date/time
    ("sSCENE=7B\r\nsTAKE=012\r\n", ("7B", "12")),            # Sound Devices style
    ("", (None, None)),
])
def test_scene_take_read_from_bext(tmp_path, description, expected):
    p = tmp_path / "101026_140517_Tr1.WAV"
    write_wav(p, np.zeros(SR, np.float32))
    if description:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-c", "copy", "-write_bext", "1",
                        "-metadata", f"description={description}", str(tmp_path / "x.wav")], check=True)
        (tmp_path / "x.wav").replace(p)
    assert read_scene_take(p) == expected


def test_scene_take_labels_and_mono(shoot, analysis, tmp_path):  # noqa: F811
    root, _ = shoot
    run = organize(analysis, tmp_path, label="scene-take", audio_format="mono")
    folder = run / "Sc12A Tk3 - C0005"
    assert folder.is_dir() and (run / "C0002").is_dir()  # no scene: keeps the clip name
    assert (run / "Sc12A Tk3 - C0006_SILENTCAM").is_dir()
    # TrLR is stereo with identical sides -> one mono file; mono files stay mono
    names = sorted(p.name for p in folder.iterdir())
    assert names == [f"{TAKE}_Tr1.WAV", f"{TAKE}_Tr2.WAV", f"{TAKE}_TrLR.WAV", "C0005.MP4",
                     "sync_info.json"]
    for n in names[:3]:
        assert probe(folder / n, "audio").audio_channels == 1
    src_lr = _pcm(root / "Audio" / TAKE / f"{TAKE}_TrLR.WAV")
    assert np.array_equal(_pcm(folder / f"{TAKE}_TrLR.WAV")[:, 0], src_lr[:, 0])
    # the scene/take and start time survive in the converted file's header
    converted, original = folder / f"{TAKE}_TrLR.WAV", root / "Audio" / TAKE / f"{TAKE}_TrLR.WAV"
    assert read_scene_take(converted) == ("12A", "3")
    assert probe(converted, "audio").start_time == probe(original, "audio").start_time
    info = json.loads((folder / "sync_info.json").read_text(encoding="utf-8"))
    assert (info["scene"], info["take"]) == ("12A", "3")
    # Premiere: sequence named by label, scene/take metadata on the clips
    xml = ET.fromstring((run / "Synced Clips - Premiere.xml").read_bytes())
    seqs = {s.findtext("name"): s for s in xml.iter("sequence")}
    seq = seqs["Sc12A Tk3 - C0005 (synced)"]
    log = seq.find(".//clipitem/logginginfo")
    assert (log.findtext("scene"), log.findtext("shottake")) == ("12A", "3")
    report = (run / "sync_report.csv").read_text(encoding="utf-8-sig")
    assert "12A" in report


def test_stereo(shoot, analysis, tmp_path):  # noqa: F811
    root, _ = shoot
    run = organize(analysis, tmp_path, audio_format="stereo")
    folder = run / "C0005"
    tr1 = folder / f"{TAKE}_Tr1.WAV"
    assert probe(tr1, "audio").audio_channels == 2
    got, src = _pcm(tr1), _pcm(root / "Audio" / TAKE / f"{TAKE}_Tr1.WAV")[:, 0]
    # sample-exact on both sides, so sync offsets are unchanged
    assert np.array_equal(got[:, 0], src) and np.array_equal(got[:, 1], src)
    # the recorder start time (Broadcast WAV) is kept
    assert probe(tr1, "audio").start_time == probe(root / "Audio" / TAKE / tr1.name, "audio").start_time
    # Premiere: each recorder file is one clip on a stereo track
    xml = ET.fromstring((run / "Synced Clips - Premiere.xml").read_bytes())
    seq = next(s for s in xml.iter("sequence") if s.findtext("name") == "C0005 (synced)")
    tracks = seq.find("media/audio").findall("track")
    kinds = [(t.get("premiereTrackType"), [c.findtext("name") for c in t.findall("clipitem")])
             for t in tracks]
    assert kinds == [("Mono", ["C0005.MP4"]),  # camera audio is mono
                     ("Stereo", [f"{TAKE}_Tr1.WAV"]),
                     ("Stereo", [f"{TAKE}_TrLR.WAV"])]  # silent Tr2 stays off the timeline
    # files that matched no clip are always copied unchanged
    nm = run / "_No Match" / "Audio"
    for p in nm.iterdir():
        orig = next((root / "Audio").rglob(p.name))
        assert p.read_bytes() == orig.read_bytes()


def test_true_stereo_is_split_for_mono(tmp_path):
    left = np.sin(np.linspace(0, 200, SR)).astype(np.float32) * 0.5
    right = np.random.default_rng(1).standard_normal(SR).astype(np.float32) * 0.1
    src = tmp_path / "ST.WAV"
    write_wav(src, np.stack([left, right], axis=1))
    bwf_stamp(src, rec_time(9, 30, 0))
    mf = probe(src, "audio")
    from footage_reconciler.organize import _audio_outputs
    outs = _audio_outputs(mf, tmp_path / "out" / "ST.WAV", "mono")
    assert [(d.name, ch) for d, _, ch in outs] == [("ST_L.WAV", 1), ("ST_R.WAV", 1)]
    (tmp_path / "out").mkdir()
    for dst, pan, ch in outs:
        _convert(Op(src, dst, pan, ch), mf)
    both = _pcm(src)
    assert np.array_equal(_pcm(tmp_path / "out" / "ST_L.WAV")[:, 0], both[:, 0])
    assert np.array_equal(_pcm(tmp_path / "out" / "ST_R.WAV")[:, 0], both[:, 1])
    assert probe(tmp_path / "out" / "ST_R.WAV", "audio").start_time == mf.start_time
    with wave.open(str(tmp_path / "out" / "ST_R.WAV")) as w:
        assert w.getsampwidth() == 2 and w.getframerate() == SR  # bit depth & rate kept
