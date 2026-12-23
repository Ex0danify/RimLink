"""What the Windows PC tells us:
- software versions
- Lines the app logs during the session.
"""
import os
import platform
from pathlib import Path


def log_dir():
    return Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Fanatec Logs"


def fanatec_software():
    """-> {display name: version} from the uninstall registry keys (empty off Windows)."""
    try:
        import winreg
    except ImportError:
        return {}
    found = {}
    for base in (r"SOFTWARE", r"SOFTWARE\WOW6432Node"):
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                  base + r"\Microsoft\Windows\CurrentVersion\Uninstall")
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                key = winreg.OpenKey(root, winreg.EnumKey(root, i))
                name = winreg.QueryValueEx(key, "DisplayName")[0]
                if "fanatec" in name.lower() or "usbpcap" in name.lower():
                    found[name] = winreg.QueryValueEx(key, "DisplayVersion")[0]
            except OSError:
                pass
    return found


def windows_version():
    return platform.platform()


class LogTail:
    """What is appended to *.log while the session runs."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.start = {p.name: p.stat().st_size for p in self.folder.glob("*.log")}

    def collect(self, redactor, warnings, limit=20_000_000):
        logs = {}
        for path in sorted(self.folder.glob("*.log")):
            try:
                text = self._new_text(path, limit)
            except OSError:
                warnings.append("could not read the log %s" % path.name)
                continue
            if text:
                logs[path.name] = redactor.text(text)
        return logs

    def _new_text(self, path, limit):
        offset, size = self.start.get(path.name, 0), path.stat().st_size
        if size < offset:  # rotated or truncated
            offset = 0
        if size == offset:
            return ""
        with open(path, "rb") as f:
            head = f.read(2)
            f.seek(max(offset, size - limit))
            raw = f.read()
        wide = head == b"\xff\xfe" or raw[1:2] == b"\0"
        return raw.decode("utf-16-le" if wide else "utf-8", "replace")
