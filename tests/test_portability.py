"""Checks for things that differ between macOS and Windows.

These run everywhere. On a Mac they emulate Windows behaviour where they can
(Windows-style paths, a non-UTF-8 default text encoding); on Windows they test the
real thing."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path, PureWindowsPath

import pytest

from footage_reconciler.clock import _timecode_seconds
from footage_reconciler.media import MediaFile
from footage_reconciler.xml_export import path_url

from .test_end_to_end import shoot  # noqa: F401  (module fixture)
from .urls import url_to_path

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("path, url", [
    (PureWindowsPath(r"D:\Shoots\Grouped Footage\C0001\C0001.MP4"),
     "file://localhost/D%3A/Shoots/Grouped%20Footage/C0001/C0001.MP4"),
    (PureWindowsPath(r"C:\Users\Zoë\Łódź ±.mov"),
     "file://localhost/C%3A/Users/Zo%C3%AB/%C5%81%C3%B3d%C5%BA%20%C2%B1.mov"),
    (PureWindowsPath(r"\\nas\media\Day 1\A.mov"), "file://nas/media/Day%201/A.mov"),
])
def test_windows_path_urls(path, url):
    if os.name == "nt" and not path.drive.startswith("\\\\"):
        assert path_url(Path(path)) == url
    elif os.name != "nt":
        assert path_url(path) == url
    assert url_to_path(url) == PureWindowsPath(path) or str(url_to_path(url)) == str(path)


def test_mac_path_url():
    if os.name == "nt":
        pytest.skip("macOS/Linux paths")
    assert path_url(Path("/Volumes/Hunter UFO/A 1.mov")) == "file://localhost/Volumes/Hunter%20UFO/A%201.mov"


# Filenames that Windows' usual default encoding (cp1252) can't represent.
_REPORT_SCRIPT = r"""
import sys
from pathlib import Path
from footage_reconciler.media import MediaFile
from footage_reconciler.pipeline import Analysis, Match
from footage_reconciler.sync import SyncResult
from footage_reconciler.organize import Op, _write_reports
out = Path(sys.argv[1]); (out / "clip").mkdir(parents=True)
v = MediaFile(Path("/src/Łódź 撮影.MP4"), "video", 10.0, has_audio=True)
a = MediaFile(Path("/src/Prise ł.WAV"), "audio", 20.0, has_audio=True)
m = Match(a, SyncResult(1.0, 0, 0, 0, 10), method="clock", uncertainty=1.9)
an = Analysis(Path("/src"), Path("/src"), [v], [a], matches={v.path: [m]})
_write_reports(an, out, [Op(v.path, out / "clip" / v.name, video=v.path),
                         Op(a.path, out / "clip" / a.name, video=v.path)])
"""


def test_reports_survive_non_utf8_default_encoding(tmp_path):
    """Windows usually defaults to cp1252, which crashed writing the CSV report for
    filenames like 'Łódź' (after every file had been copied)."""
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    if os.name != "nt":  # emulate: plain ASCII locale, no UTF-8 mode
        env.update(LC_ALL="C", LANG="C", PYTHONCOERCECLOCALE="0")
    r = subprocess.run([sys.executable, "-X", "utf8=0", "-c", _REPORT_SCRIPT, str(tmp_path)],
                       env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    csv_text = (tmp_path / "sync_report.csv").read_text(encoding="utf-8-sig")
    assert "Łódź 撮影.MP4" in csv_text and "±1.9" in csv_text
    info = json.loads((tmp_path / "clip" / "sync_info.json").read_text(encoding="utf-8"))
    assert info["video"] == "Łódź 撮影.MP4"


def test_camera_clock_before_1970():
    """datetime.fromtimestamp() raises on Windows for negative times."""
    mf = MediaFile(Path("x.mp4"), "video", 10.0, start_time=-86400.0 + 3600, fps=25.0,
                   timecode="01:00:00:00")
    assert _timecode_seconds(mf) == -86400.0 + 3600


def test_windows_launcher_is_well_formed():
    bat = (ROOT / "Footage Reconciler (Windows).bat").read_bytes()
    assert b"\r\n" in bat and not re.search(rb"(?<!\r)\n", bat), "needs CRLF line endings"
    text = bat.decode("ascii")
    labels = set(re.findall(r"^:(\w+)", text, re.M))
    for target in re.findall(r"goto :(\w+)", text):
        assert target in labels, f"goto :{target} has no label"
    # parentheses inside a bracketed block break cmd.exe; this launcher uses no blocks
    assert not re.search(r"^\s*if [^\n]*\($", text, re.M)
    attrs = (ROOT / ".gitattributes").read_text()
    assert "*.bat" in attrs and "eol=crlf" in attrs


def _post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))


def _wait(base, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        s = json.load(urllib.request.urlopen(base + "/api/status"))
        if s["state"] in ("done", "error"):
            return s
        time.sleep(0.1)
    raise TimeoutError


def test_web_app_end_to_end_with_quoted_paths(shoot, tmp_path):  # noqa: F811
    """Drive the app the way a user does, pasting paths the way Windows' "Copy as
    path" does (wrapped in quotes)."""
    from footage_reconciler.web import Handler, Server
    root, _ = shoot
    srv = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        defaults = json.load(urllib.request.urlopen(base + "/api/defaults"))
        assert defaults["file_manager"] in ("Finder", "File Explorer", "file manager")
        _post(base, "/api/analyze", {"video_dir": f'"{root / "Video"}"',
                                     "audio_dir": f'"{root / "Audio"}"'})
        s = _wait(base)
        assert s["state"] == "done", s["error"]
        assert len(s["result"]["groups"]) == 5
        _post(base, "/api/organize", {"output_dir": f'"{tmp_path}"'})
        s = _wait(base)
        assert s["state"] == "done", s["error"]
        run_dir = Path(s["run_dir"])
        assert (run_dir / "Synced Clips - Premiere.xml").exists()
        assert (run_dir / "sync_report.csv").exists()
    finally:
        srv.shutdown()
        srv.server_close()
