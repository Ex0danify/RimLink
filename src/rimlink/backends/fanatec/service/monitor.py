"""Shows the device traffic on the monitor page and saves it."""
import time
from collections import deque
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ....core.traffic import LIMIT, Traffic
from ..protocol import sysreport, tuning
from . import models

SEND_EVERY = 0.1  # seconds
ROWS_PER_MESSAGE = 500
COMMANDS = {b"\xff\x03\x00": "writeTuning", b"\xff\x03\x01": "selectSetup", b"\xff\x03\x02": "readTuning",
            b"\xff\x03\x06": "toggleMode", b"\xff\x08\x01": "enableReports", b"\xff\x08\x02": "readSystem"}


def kind_of(data, direction):
    if direction != "in":
        return COMMANDS.get(data[:3], "")
    if tuning.is_report(data):
        return "tuningValues"
    if sysreport.parse(data):
        return "systemReport"
    return "" if is_vendor(data) else "input"


def is_vendor(data):
    return len(data) == tuning.LENGTH and data[0] == 0xFF


class Monitor:
    def __init__(self, publish, clock=time.monotonic):
        self._publish, self._clock = publish, clock
        self.traffic = Traffic()
        self.is_open = False
        self._shows_inputs = False
        self._pending = deque(maxlen=LIMIT)
        self._latest_input = None
        self._last_system = {}  # device number -> report
        self._reset = False
        self._due = 0.0
        self._status = {"Saved": "", "Folder": "", "Error": ""}

    def device(self, number, info, descriptor):
        self.traffic.device(number, info, descriptor)

    def received(self, number, info, data, t=None):
        kind = kind_of(data, "in")
        background = kind == "input"
        if kind == "systemReport":  # the base repeats this one on its own
            background = self._last_system.get(number) == data
            self._last_system[number] = data
        self._show(self.traffic.add(number, info, data, "in", t, background=background), background)

    def sent(self, number, info, data, t=None, error=None):
        direction = "failed" if error else "out"
        self._show(self.traffic.add(number, info, data, direction, t, str(error) if error else None))

    def _show(self, row, background=False):
        if not self.is_open:
            return
        if not background:
            self._pending.append(row)
        elif self._shows_inputs:
            self._latest_input = row

    def open(self, is_open):
        """Opening sends everything again."""
        self.is_open = self._reset = is_open
        self._shows_inputs = False
        self._latest_input = None
        self._pending = deque(self.traffic.rows if is_open else (), maxlen=LIMIT)
        self._due = 0.0
        if is_open:
            self._publish(models.MONITOR_STATUS, dict(self._status))

    def show_inputs(self, is_shown):
        self._shows_inputs = is_shown
        self._latest_input = None

    def save(self, folder_url):
        url = urlsplit(folder_url)
        if url.scheme != "file":
            raise ValueError("not a local folder")
        folder = Path(unquote(url.path))
        try:
            self._status = {"Saved": str(self.traffic.save(folder)), "Folder": folder.as_uri(), "Error": ""}
        except OSError as error:
            self._status.update(Saved="", Error=error.strerror or str(error))
        self._publish(models.MONITOR_STATUS, dict(self._status))

    def tick(self):
        if not self.is_open or self._clock() < self._due:
            return
        self._due = self._clock() + SEND_EVERY
        rows = [self._pending.popleft() for _ in range(min(ROWS_PER_MESSAGE, len(self._pending)))]
        if self._latest_input and not self._pending:
            rows.append(self._latest_input)
            self._latest_input = None
        if not rows and not self._reset:
            return
        rows.sort(key=lambda row: row["t"])  # an answer can arrive before its command is reported
        self._publish(models.MONITOR, {"Reset": self._reset, "Rows": [
            {"t": row["t"], "dir": row["dir"], "hex": row["data"], "error": row.get("error", ""),
             "kind": kind_of(bytes.fromhex(row["data"]), row["dir"])} for row in rows]})
        self._reset = False
