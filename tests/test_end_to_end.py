import hashlib
import shutil
from pathlib import Path

import pytest

from footage_reconciler.organize import NO_MATCH_DIR, organize
from footage_reconciler.pipeline import analyze

from .fixtures import build

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")


def _digest(root: Path) -> dict:
    return {str(p.relative_to(root)): (hashlib.md5(p.read_bytes()).hexdigest(), p.stat().st_mtime)
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def shoot(tmp_path_factory):
    root = tmp_path_factory.mktemp("shoot")
    return root, build(root)


@pytest.fixture(scope="module")
def analysis(shoot):
    root, _ = shoot
    return analyze(root / "Video", root / "Audio")


def test_matches_and_offsets(shoot, analysis):
    _, expected = shoot
    got = analysis.to_dict()
    groups = {g["video"]: {a["file"]: a for a in g["audio"]} for g in got["groups"]}
    for video, audios in expected.items():
        if video.startswith("unmatched"):
            continue
        assert video in groups, f"{video} not matched"
        assert set(groups[video]) == set(audios), (video, groups[video].keys())
        for audio, offset in audios.items():
            got_audio = groups[video][audio]
            if got_audio["method"] == "clock":  # camera clock: whole-second stamps
                assert got_audio["offset"] == pytest.approx(offset, abs=1.5), (video, audio)
            else:  # AAC encoder priming can shift by a fraction of a ms; well within a frame
                assert got_audio["offset"] == pytest.approx(offset, abs=0.003), (video, audio)
    assert {Path(u["file"]).name for u in got["unmatched_video"]} == expected["unmatched_video"]
    reasons = {Path(u["file"]).name: u["reason"] for u in got["unmatched_video"]}
    assert "silent" in reasons["C0007_SILENTCAM_NOREC.MP4"]
    assert "no recorder take was running" in reasons["C0007_SILENTCAM_NOREC.MP4"]
    # only the silent-camera clip was placed by clock; every other match is by sound
    methods = {v: {a["method"] for a in g.values()} for v, g in groups.items()}
    assert methods.pop("C0006_SILENTCAM.MP4") == {"clock"}
    assert all(m == {"audio"} for m in methods.values())
    assert got["clock"] and "3 sound-matched clips" in got["clock"]
    take = groups["C0005.MP4"]
    assert take["251004_101500/251004_101500_Tr2.WAV"]["silent"]  # joined via its take
    assert sum(a["linked_to"] is None for a in take.values()) == 1  # one take, matched once
    assert {u["file"] for u in got["unmatched_audio"]} == expected["unmatched_audio"]


def test_organize_copies_without_touching_sources(shoot, analysis, tmp_path):
    root, _ = shoot
    before = _digest(root)
    run_dir = organize(analysis, tmp_path)
    assert _digest(root) == before  # sources byte-identical, same mtimes

    assert run_dir.name.startswith("Grouped Footage ")
    assert sorted(p.name for p in (run_dir / "C0001").iterdir()) == \
        ["C0001.MP4", "ZOOM0001.WAV", "ZOOM0001_LAV.WAV", "sync_info.json"]
    assert (run_dir / "C0001 (2)" / "C0001.MP4").exists()  # duplicate name disambiguated
    assert (run_dir / "C0002" / "ZOOM0002.mp3").exists()
    assert {p.name for p in (run_dir / NO_MATCH_DIR / "Video").iterdir()} == \
        {"C0003.MP4", "C0004_NOAUDIO.MP4", "C0007_SILENTCAM_NOREC.MP4"}
    assert (run_dir / "C0006_SILENTCAM" / "251004_101500_Tr1.WAV").exists()
    report = (run_dir / "sync_report.csv").read_text()
    assert "matched by camera clock" in report and "check sync by eye" in report
    assert sorted(p.name for p in (run_dir / "C0005").iterdir()) == [
        "251004_101500_Tr1.WAV", "251004_101500_Tr2.WAV", "251004_101500_TrLR.WAV",
        "C0005.MP4", "sync_info.json"]
    assert {p.name for p in (run_dir / NO_MATCH_DIR / "Audio").iterdir()} == {"ROOMTONE.WAV"}
    assert (run_dir / "sync_report.csv").exists()
    assert not list(run_dir.rglob("*.partial"))


def test_output_inside_source_is_rejected(shoot, analysis):
    root, _ = shoot
    with pytest.raises(ValueError):
        organize(analysis, root / "Video" / "out")


def test_organize_reports_byte_level_progress(analysis, tmp_path, monkeypatch):
    import footage_reconciler.organize as org
    monkeypatch.setattr(org, "COPY_CHUNK", 64 * 1024)  # several chunks per test file
    events = []
    org.organize(analysis, tmp_path, progress=lambda *a, **k: events.append((a, k)))
    copy = [(a[1], a[2], k) for a, k in events if a[0] == "copy"]
    done = [d for d, _, _ in copy]
    assert done == sorted(done)                       # never goes backwards
    assert copy[-1][0] == copy[-1][1] > 0             # finishes at 100% of bytes
    assert len(copy) > 2 * copy[-1][2]["files_total"]  # updates within files, not just between
    assert copy[-1][2]["files_done"] == copy[-1][2]["files_total"] == 20
    assert [a[0] for a, _ in events if a[0] != "copy"] == ["reports", "xml"]
