"""Minimal local web front end (stdlib only). Run: python -m footage_reconciler.web"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import slate_video
from .organize import organize, plan
from .pipeline import DEFAULT_THRESHOLD, Analysis, analyze

STATIC = Path(__file__).with_name("static")


class Job:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state = "idle"  # idle | running | done | error
        self.kind = ""
        self.stage = self.message = self.error = ""
        self.done = self.total = 0
        self.details: dict = {}
        self.analysis: Analysis | None = None
        self.result: dict | None = None
        self.run_dir: Path | None = None

    def progress(self, stage: str, done: int, total: int, message: str, **details) -> None:
        with self.lock:
            self.stage, self.done, self.total, self.message = stage, done, total, message
            self.details = details

    def start(self, kind: str, fn) -> bool:
        with self.lock:
            if self.state == "running":
                return False
            self.state, self.kind, self.error = "running", kind, ""
            self.stage, self.done, self.total, self.message = kind, 0, 0, "Starting…"
            self.details = {}

        def run() -> None:
            try:
                fn()
                with self.lock:
                    self.state = "done"
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                with self.lock:
                    self.state, self.error = "error", str(e)

        threading.Thread(target=run, daemon=True).start()
        return True

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "state": self.state, "kind": self.kind, "stage": self.stage,
                "done": self.done, "total": self.total, "message": self.message,
                "error": self.error, "result": self.result, "details": self.details,
                "run_dir": str(self.run_dir) if self.run_dir else None,
            }


JOB = Job()


SYSTEM = platform.system()  # "Darwin" (macOS), "Windows" or "Linux"

# Windows folder picker. It runs in PowerShell (built into Windows), and its owner
# window stays on top so the dialog doesn't open hidden behind the browser.
# Output is written as UTF-8 so paths with accents survive.
_WIN_PICKER = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false}
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = '__PROMPT__'
$dialog.ShowNewFolderButton = $true
if ($dialog.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {
    [Console]::Out.Write($dialog.SelectedPath)
}
$owner.Dispose()
"""


def pick_folder(prompt: str) -> str | None:
    """Show the system's folder picker. Returns None if cancelled or unsupported."""
    try:
        if SYSTEM == "Darwin":
            prompt = prompt.replace("\\", "").replace('"', "'")
            r = subprocess.run(["osascript", "-e",
                                f'POSIX path of (choose folder with prompt "{prompt}")'],
                               capture_output=True)
        elif SYSTEM == "Windows":
            script = _WIN_PICKER.replace("__PROMPT__", prompt.replace("'", "''"))
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-NonInteractive",
                                "-ExecutionPolicy", "Bypass", "-Command", script],
                               capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            return None
    except OSError:
        return None
    if r.returncode != 0:  # cancelled
        return None
    return r.stdout.decode("utf-8", errors="replace").strip().rstrip("/") or None


def reveal(folder: Path) -> None:
    """Open a folder in Finder / File Explorer."""
    if SYSTEM == "Darwin":
        subprocess.run(["open", str(folder)])
    elif SYSTEM == "Windows":
        subprocess.run(["explorer", str(folder)])  # (explorer's exit code is meaningless)
    else:
        subprocess.run(["xdg-open", str(folder)])


def set_scene_take(analysis, edits) -> None:
    """Apply the scene/take boxes from the review table. Keys are the clip paths as
    shown (relative to the video folder); an empty scene means "no label"."""
    analysis.overrides = {}
    if not isinstance(edits, dict):
        return
    by_rel = {}
    for v in analysis.videos:
        try:
            by_rel[str(v.path.relative_to(analysis.video_dir))] = v.path
        except ValueError:
            by_rel[str(v.path)] = v.path
    for rel, val in edits.items():
        path = by_rel.get(str(rel))
        if path is None or not isinstance(val, dict):
            continue
        scene = str(val.get("scene") or "").strip()[:40]
        take = str(val.get("take") or "").strip()[:20]
        analysis.overrides[path] = (scene, take or None) if scene else None


def clean_path(text) -> str:
    """Tidy a pasted path: Windows' "Copy as path" wraps it in quotes."""
    text = str(text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, SO_REUSEADDR lets a second copy of the app grab the same port and
    # silently share requests with the first. Only use it elsewhere.
    allow_reuse_address = os.name != "nt"


class Handler(BaseHTTPRequestHandler):
    server_version = "FootageReconciler"

    def log_message(self, *_a) -> None:  # keep the terminal quiet
        pass

    def _host_ok(self) -> bool:  # block DNS-rebinding: only answer to our own address
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode())

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        if self.path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self._json(JOB.snapshot())
        if self.path == "/api/defaults":
            return self._json({"threshold": DEFAULT_THRESHOLD,
                               "can_pick": SYSTEM in ("Darwin", "Windows"),
                               "can_read_slate": any(r["problem"] is None
                                                     for r in slate_video.describe()),
                               "slate_readers": slate_video.describe(),
                               "file_manager": {"Darwin": "Finder", "Windows": "File Explorer"}
                               .get(SYSTEM, "file manager")})
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        # Requiring a JSON content type stops other websites from posting here.
        if not self._host_ok() or not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._send(403, b"forbidden", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad json"}, 400)

        if self.path == "/api/pick":
            return self._json({"path": pick_folder(str(body.get("prompt", "Choose a folder"))[:80])})

        if self.path == "/api/analyze":
            vdir, adir = clean_path(body.get("video_dir")), clean_path(body.get("audio_dir"))
            if not vdir or not adir:
                return self._json({"error": "Choose both a video folder and an audio folder."}, 400)

            def work() -> None:
                JOB.analysis = JOB.result = JOB.run_dir = None
                a = analyze(Path(vdir), Path(adir),
                            threshold=float(body.get("threshold") or DEFAULT_THRESHOLD),
                            best_only=bool(body.get("best_only")),
                            recursive=bool(body.get("recursive", True)),
                            listen_slates=bool(body.get("listen_slates")),
                            read_slates_on_camera=bool(body.get("read_slates_on_camera")),
                            slate_reader=body.get("slate_reader") or None,
                            progress=JOB.progress)
                JOB.analysis, JOB.result = a, a.to_dict()

            ok = JOB.start("analyze", work)
            return self._json({"ok": ok} if ok else {"error": "A job is already running."}, 200 if ok else 409)

        if self.path == "/api/organize":
            if JOB.analysis is None:
                return self._json({"error": "Run an analysis first."}, 400)
            out = clean_path(body.get("output_dir"))
            if not out:
                return self._json({"error": "Choose an output folder."}, 400)
            label = str(body.get("label") or "clip")
            set_scene_take(JOB.analysis, body.get("scene_take"))
            audio_format = str(body.get("audio_format") or "original")
            try:
                plan(JOB.analysis, Path(out), label=label, audio_format=audio_format)  # validate
            except ValueError as e:
                return self._json({"error": str(e)}, 400)

            def work() -> None:
                JOB.run_dir = organize(JOB.analysis, Path(out), progress=JOB.progress,
                                   premiere_xml=bool(body.get("premiere_xml", True)),
                                   mute_camera_audio=bool(body.get("mute_camera_audio")),
                                   label=label, audio_format=audio_format)

            ok = JOB.start("organize", work)
            return self._json({"ok": ok} if ok else {"error": "A job is already running."}, 200 if ok else 409)

        if self.path == "/api/reveal":
            if JOB.run_dir:
                reveal(JOB.run_dir)
            return self._json({"ok": True})

        self._send(404, b"not found", "text/plain")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Footage Reconciler web UI")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args(argv)
    if os.environ.get("FOOTAGE_RECONCILER_NO_BROWSER"):  # used by automated tests
        args.no_browser = True
    try:
        srv = Server(("127.0.0.1", args.port), Handler)
    except OSError:
        srv = Server(("127.0.0.1", 0), Handler)  # port busy: pick any
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Footage Reconciler running at {url}  (Ctrl+C to quit)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
