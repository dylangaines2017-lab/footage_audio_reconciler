"""Turn the file URLs in the Premiere XML back into paths, on macOS or Windows."""
import re
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlparse


def url_to_path(url: str):
    u = urlparse(url)
    path = unquote(u.path)
    if u.netloc not in ("", "localhost"):  # Windows network share: file://server/share/...
        return PureWindowsPath(f"//{u.netloc}{path}")
    if re.match(r"^/[A-Za-z]:/", path):  # Windows drive: file://localhost/D:/...
        win = PureWindowsPath(path[1:])
        return Path(win) if isinstance(Path(), PureWindowsPath) else win
    return Path(path)
