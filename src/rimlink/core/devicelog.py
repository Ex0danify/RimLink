"""Record what a running app reads from devices, in the capture bundle format.

Rows are appended to a .jsonl file as they arrive, so a crash keeps them; close() makes the bundle.
Only input reports are visible this way: what the driver or other programs send is not."""
import json
import platform
import time
from pathlib import Path

from .bundle import Bundle


class DeviceLog:
    def __init__(self, folder):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / time.strftime("rimlink-log-%Y%m%d-%H%M%S.jsonl")
        self._file = open(self.path, "a", encoding="utf-8")
        self._last = {}
        self._devices = {}
        self._repeats = 0

    def device(self, number, info, descriptor):
        entry = {"pid": "0x%04x" % info.pid, "virtual": info.virtual, "report_descriptor": descriptor.hex()}
        self._devices[str(number)] = entry
        self._write({"device": number, **entry})

    def record(self, number, info, data, t=None):
        key = (number, data[:1])
        if self._last.get(key) == data:  # idle devices repeat themselves all the time
            self._repeats += 1
            return
        self._last[key] = data
        row = {"t": time.time() if t is None else t, "pid": "0x%04x" % info.pid, "dev": [0, number],
               "ep": None, "dir": "in", "how": "hidraw", "data": data.hex()}
        self._write(row)

    def close(self):
        """-> path of the bundle."""
        self._file.close()
        manifest = {"tool": "rimlink device log", "kernel": platform.release(), "devices": self._devices,
                    "skipped_repeats": self._repeats, "warnings": []}
        return Bundle(manifest, hid=self._recorded()).save(self.path.with_suffix(".zip"))

    def _recorded(self):
        """Read the report rows back one at a time."""
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if "dir" in row:
                    yield row

    def _write(self, row):
        self._file.write(json.dumps(row) + "\n")
        self._file.flush()
