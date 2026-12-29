"""Records what a running app does, in the capture bundle format.

Rows go to a .jsonl file as they arrive, so they survive a crash, and close() makes the bundle.
It does not see what the driver or other programs send."""
import json
import platform
import time
from dataclasses import asdict
from itertools import count
from pathlib import Path

from .. import __version__
from .bundle import Bundle
from .paths import installed_commit


def _now(t):
    return time.time() if t is None else t


def report_row(number, info, data, direction, t=None, error=None, cause=None):
    """The direction is in, out or failed. The cause says what made us send it."""
    row = {"t": _now(t), "pid": "0x%04x" % info.pid, "dev": [0, number],
           "ep": None, "dir": direction, "how": "hidraw", "data": data.hex()}
    if error:
        row["error"] = error
    if cause:
        row["cause"] = cause
    return row


def message_row(topic, payload, t=None):
    """An MQTT message the app sent or received."""
    return {"t": _now(t), "topic": topic, "payload": payload}


def telemetry_row(telemetry, t=None):
    """None means that the game is gone."""
    return {"t": _now(t), "telemetry": telemetry and asdict(telemetry)}


def note_row(text, t=None):
    return {"t": _now(t), "note": text}


def step_row(step, event, text="", t=None):
    row = {"t": _now(t), "step": step, "event": event}
    if text:
        row["text"] = text
    return row


def device_entry(info, descriptor):
    return {"pid": "0x%04x" % info.pid, "virtual": info.virtual, "report_descriptor": descriptor.hex()}


def manifest(devices, about=None, **counts):
    return {"tool": "rimlink device log", "rimlink": __version__, "commit": installed_commit(),
            "kernel": platform.release(), "devices": devices, **(about or {}), **counts, "warnings": []}


def _new_log(folder):
    """A file that neither overwrites an older recording nor its bundle."""
    name = time.strftime("rimlink-log-%Y%m%d-%H%M%S")
    for number in count(1):
        path = folder / ("%s%s.jsonl" % (name, "-%d" % number if number > 1 else ""))
        if path.with_suffix(".zip").exists():
            continue
        try:
            return path, open(path, "x", encoding="utf-8")
        except FileExistsError:
            pass


class DeviceLog:
    def __init__(self, folder):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.path, self._file = _new_log(folder)
        self._last = {}
        self._devices = {}
        self._repeats = 0

    def message(self, topic, payload, t=None):
        self.write(message_row(topic, payload, t))

    def telemetry(self, telemetry, t=None):
        self.write(telemetry_row(telemetry, t))

    def note(self, text, t=None):
        self.write(note_row(text, t))

    def step(self, step, event, text="", t=None):
        self.write(step_row(step, event, text, t))

    def device(self, number, info, descriptor):
        entry = device_entry(info, descriptor)
        self._devices[str(number)] = entry
        self.write({"device": number, **entry})

    def record(self, number, info, data, t=None, keep=False, cause=None):
        """Leaves out repeats unless told to keep them."""
        key = (number, data[:1])
        if not keep and self._last.get(key) == data:  # idle devices repeat themselves all the time
            self._repeats += 1
            return
        self._last[key] = data
        self.write(report_row(number, info, data, "in", t, cause=cause))

    def sent(self, number, info, data, t=None, error=None, cause=None):
        self.write(report_row(number, info, data, "failed" if error else "out", t,
                              str(error) if error else None, cause))

    def close(self, about=None):
        """Returns the path of the bundle."""
        self._file.close()
        bundle = Bundle(manifest(self._devices, about, skipped_repeats=self._repeats),
                        steps=self._recorded("step"), hid=self._recorded("dir"), mqtt=self._recorded("topic"),
                        telemetry=self._recorded("telemetry"), notes=self._recorded("note"))
        path = bundle.save(self.path.with_suffix(".zip"))
        self.path.unlink()  # everything is in the bundle now
        return path

    def _recorded(self, key):
        """Reads back the rows that have this key, one at a time."""
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if key in row:
                    yield row

    def write(self, row):
        self._file.write(json.dumps(row) + "\n")
        self._file.flush()
