import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

import pytest

from footage_reconciler.media import MediaFile
from footage_reconciler.organize import XML_NAME, organize
from footage_reconciler.pipeline import Analysis, Match
from footage_reconciler.sync import SyncResult
from footage_reconciler.xml_export import TICKS_PER_SECOND, Rate, build_xml

from .test_end_to_end import analysis, shoot  # noqa: F401  (module fixtures)


def _mf(name, kind, dur, **kw):
    return MediaFile(path=Path("/src") / name, kind=kind, duration=dur, has_audio=True, **kw)


def _analysis(offset, video_dur=10.0, audio_dur=60.0, fps=24000 / 1001):
    v = _mf("A001.MOV", "video", video_dur, fps=fps, width=3840, height=2160,
            audio_channels=2, sample_rate=48000)
    a = _mf("TAKE1.WAV", "audio", audio_dur, audio_channels=1, sample_rate=48000)
    res = SyncResult(offset=offset, confidence=30, similarity=0.5, distinctness=5, overlap=10)
    return Analysis(Path("/src"), Path("/src"), [v], [a], matches={v.path: [Match(a, res)]}), v, a


def _clipitems(root, seq_name):
    seq = next(s for s in root.iter("sequence") if s.findtext("name") == seq_name)
    out = {}
    for kind in ("video", "audio"):
        for t, track in enumerate(seq.find("media").find(kind).findall("track"), 1):
            for ci in track.findall("clipitem"):
                out.setdefault((kind, t), []).append(ci)
    return seq, out


def test_rate_detection():
    assert Rate.nearest(23.976) == Rate(24, True)
    assert Rate.nearest(29.97002997) == Rate(30, True)
    assert Rate.nearest(25.0) == Rate(25, False)
    assert Rate.nearest(59.94) == Rate(60, True)
    assert Rate.nearest(29.9) == Rate(30, True)  # phone VFR average


@pytest.mark.parametrize("offset", [20.0123, -3.5, 0.0])
def test_audio_placement_is_subframe_exact(offset):
    an, v, a = _analysis(offset)
    root = ET.fromstring(build_xml(an, {}, "proj"))
    seq, items = _clipitems(root, "A001 (synced)")
    rate = Rate(24, True)
    assert seq.findtext("rate/timebase") == "24" and seq.findtext("rate/ntsc") == "TRUE"
    assert [len(items[("audio", t)]) for t in (1, 2, 3)] == [1, 1, 1]  # 2 cam ch + 1 lav
    ext = items[("audio", 3)][0]
    start, end = int(ext.findtext("start")), int(ext.findtext("end"))
    t_in = int(ext.findtext("pproTicksIn")) / TICKS_PER_SECOND
    t_out = int(ext.findtext("pproTicksOut")) / TICKS_PER_SECOND
    # The audio sample playing at sequence frame `start` must be the one recorded at
    # (start time + offset): i.e. exact sync, independent of frame rounding.
    assert t_in == pytest.approx(start / rate.fps + offset, abs=1e-9)
    assert t_out - t_in == pytest.approx((end - start) / rate.fps, abs=1e-9)
    assert t_in >= 0
    assert start == max(0, -(-(-offset * rate.fps) // 1))  # ceil, first frame with audio
    assert int(ext.findtext("out")) - int(ext.findtext("in")) == end - start
    assert ext.findtext("sourcetrack/trackindex") == "1"


def test_links_and_file_refs():
    an, v, a = _analysis(5.0)
    root = ET.fromstring(build_xml(an, {(v.path, v.path): Path("/out/A001/A001.MOV")}, "proj"))
    # every <file> carries its full definition (importers differ in traversal order),
    # and repeated definitions of the same id are identical
    by_id = {}
    for f in root.iter("file"):
        assert f.find("pathurl") is not None
        canon = ET.canonicalize(ET.tostring(f), strip_text=True)
        assert by_id.setdefault(f.get("id"), canon) == canon
    assert len(by_id) == 2
    defined = list(root.iter("file"))
    urls = {unquote(f.findtext("pathurl")) for f in defined}
    assert "file://localhost/out/A001/A001.MOV" in urls
    ids = {ci.get("id") for ci in root.iter("clipitem")}
    for ci in root.iter("clipitem"):
        refs = [ln.findtext("linkclipref") for ln in ci.findall("link")]
        assert ci.get("id") in refs and set(refs) <= ids


def test_mute_camera_audio():
    an, *_ = _analysis(5.0)
    root = ET.fromstring(build_xml(an, {}, "p", mute_camera=True))
    _, items = _clipitems(root, "A001 (synced)")
    assert items[("audio", 1)][0].findtext("enabled") == "FALSE"
    assert items[("audio", 3)][0].findtext("enabled") == "TRUE"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
def test_organize_writes_xml_pointing_at_copies(analysis, tmp_path):  # noqa: F811
    run_dir = organize(analysis, tmp_path)
    root = ET.parse(run_dir / XML_NAME).getroot()
    assert root.tag == "xmeml"
    # every sequence references only files inside its own clip folder
    for seq in root.find("project/children/bin/children").findall("sequence"):
        folder = seq.findtext("name").removesuffix(" (synced)").removesuffix(" (clock sync - check)")
        for f in seq.iter("file"):
            p = Path(unquote(f.findtext("pathurl")).removeprefix("file://localhost"))
            assert p.parent.name == folder, (folder, p)
    for f in root.iter("file"):
        if f.find("pathurl") is not None:
            p = Path(unquote(f.findtext("pathurl")).removeprefix("file://localhost"))
            assert p.exists() and run_dir.resolve() in p.parents
    names = [s.findtext("name") for s in root.iter("sequence")]
    assert sorted(names) == ["All Synced Clips", "C0001 (2) (synced)", "C0001 (synced)",
                             "C0002 (synced)", "C0005 (synced)",
                             "C0006_SILENTCAM (clock sync - check)"]
    # Recorder take: camera (mono) + Tr1 + TrLR on ONE track (dual mono); silent Tr2 left off
    _, items = _clipitems(root, "C0005 (synced)")
    audio = {t: [ci.findtext("name") for ci in cis] for (k, t), cis in items.items() if k == "audio"}
    assert audio == {1: ["C0005.MP4"], 2: ["251004_101500_Tr1.WAV"], 3: ["251004_101500_TrLR.WAV"]}
    # stringout: 3 clips, cam audio on A1-2, each sequence's external audio on the tracks below
    _, items = _clipitems(root, "All Synced Clips")
    assert len(items[("video", 1)]) == 5
