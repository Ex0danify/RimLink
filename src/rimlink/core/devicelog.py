"""Records what a running app reads from devices and sends to them, in the capture bundle format.

Rows go to a .jsonl file as they arrive, so they survive a crash, and close() makes the bundle.
It does not see what the driver or other programs send."""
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

    def message(self, topic, payload, t=None):
        """An MQTT message the app sent or received."""
        self._write({"t": time.time() if t is None else t, "topic": topic, "payload": payload})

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
        self._report(number, info, data, "in", t)

    def sent(self, number, info, data, t=None):
        self._report(number, info, data, "out", t)

    def _report(self, number, info, data, direction, t):
        self._write({"t": time.time() if t is None else t, "pid": "0x%04x" % info.pid, "dev": [0, number],
                     "ep": None, "dir": direction, "how": "hidraw", "data": data.hex()})

    def close(self):
        """Returns the path of the bundle."""
        self._file.close()
        manifest = {"tool": "rimlink device log", "kernel": platform.release(), "devices": self._devices,
                    "skipped_repeats": self._repeats, "warnings": []}
        return Bundle(manifest, hid=self._recorded("dir"), mqtt=self._recorded("topic")).save(
            self.path.with_suffix(".zip"))

    def _recorded(self, key):
        """Reads back the rows that have this key, one at a time."""
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if key in row:
                    yield row

    def _write(self, row):
        self._file.write(json.dumps(row) + "\n")
        self._file.flush()
