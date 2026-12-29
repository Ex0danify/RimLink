"""Shows the device traffic on the monitor page, saves it and records it."""
import logging
import time
from collections import deque
from pathlib import Path

from ....core.devicelog import DeviceLog
from ....core.files import local_folder
from ....core.redact import Redactor
from ....core.traffic import LIMIT, Traffic
from ..protocol import leds, rims, sysreport, tuning
from . import models

SEND_EVERY = 0.1  # seconds
ROWS_PER_MESSAGE = 500
NOTE_LENGTH = 500
DRIVER = Path("/sys/module/hid_fanatec")
COMMANDS = {b"\xff\x03\x00": "writeTuning", b"\xff\x03\x01": "selectSetup", b"\xff\x03\x02": "readTuning",
            b"\xff\x03\x06": "toggleMode", b"\xff\x08\x01": "enableReports", b"\xff\x08\x02": "readSystem"}
log = logging.getLogger(__name__)


def kind_of(data, direction):
    if direction != "in":
        return "lightRevLeds" if leds.is_command(data) else COMMANDS.get(data[:3], "")
    if tuning.is_report(data):
        return "tuningValues"
    if sysreport.parse(data):
        return "systemReport"
    return "" if is_vendor(data) else "input"


def is_vendor(data):
    return len(data) == tuning.LENGTH and data[0] == 0xFF


def driver_version():
    """An empty string without the Fanatec driver."""
    try:
        return (DRIVER / "version").read_text().strip()
    except OSError:
        return "unknown" if DRIVER.exists() else ""


class Monitor:
    def __init__(self, publish, clock=time.monotonic):
        self._publish, self._clock = publish, clock
        self.traffic = Traffic()
        self.is_open = False
        self._redact = Redactor()
        self._shows_inputs = False
        self._pending = deque(maxlen=LIMIT)
        self._latest_input = None
        self._last_system = {}  # device number -> report
        self._reset = False
        self._due = 0.0
        self._status = {"Saved": "", "Folder": "", "Error": "", "Recording": False}
        self._log = None
        # what a recording that starts later needs to make sense
        self._devices = {}  # number -> (info, descriptor)
        self._context = {}  # (number, kind) -> report
        self._telemetry = None

    def device(self, number, info, descriptor):
        self._devices[number] = (info, descriptor)
        self.traffic.device(number, info, descriptor)
        self._write("device", number, info, descriptor)

    def received(self, number, info, data, t=None):
        t = time.time() if t is None else t
        kind = kind_of(data, "in")
        background = kind == "input"
        if kind == "systemReport":  # the base repeats this one on its own
            background = self._last_system.get(number) == data
            self._last_system[number] = data
        if kind in ("systemReport", "tuningValues"):
            self._context[number, kind] = (info, data, t)
        self._write("record", number, info, data, t, keep=kind == "tuningValues")
        self._show(self.traffic.add(number, info, data, "in", t, background=background), background)

    def sent(self, number, info, data, t=None, error=None, cause=None):
        direction = "failed" if error else "out"
        self._write("sent", number, info, data, t, error, cause)
        self._show(self.traffic.add(number, info, data, direction, t, str(error) if error else None,
                                    cause=cause))

    def message(self, topic, payload, t=None):
        """An MQTT message, from the window or to it."""
        if topic in (models.MONITOR, models.MONITOR_STATUS):  # would only repeat the recording
            return
        payload = self._redact.value(payload)
        self.traffic.message(topic, payload, t, is_action=topic == models.IN_TOPIC)
        self._write("message", topic, payload, t)

    def telemetry(self, telemetry, t=None):
        self._telemetry = telemetry
        self.traffic.telemetry(telemetry, t)
        self._write("telemetry", telemetry, t)

    def device_removed(self, number):
        self._devices.pop(number, None)
        self._last_system.pop(number, None)
        self._context = {key: value for key, value in self._context.items() if key[0] != number}

    @property
    def is_recording(self):
        return self._log is not None

    @property
    def saved(self):
        return self._status["Saved"]

    @property
    def error(self):
        return self._status["Error"]

    def step(self, step, event, text=""):
        """A step of a guided recording."""
        self._write("step", step, event, text)

    def mark(self, note):
        note = self._redact.text(str(note).strip()[:NOTE_LENGTH])
        self.traffic.note(note)
        self._write("note", note)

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
            self._publish_status()

    def show_inputs(self, is_shown):
        self._shows_inputs = is_shown
        self._latest_input = None

    def _about(self):
        """What is attached, for the manifest."""
        about = {"driver": driver_version()}
        for (_number, kind), (_info, data, _t) in self._context.items():
            if kind == "systemReport":
                system = sysreport.parse(data)
                about["base"] = system.to_dict()
                about["rim"] = rims.lookup(system.rim_id, system.button_module).code
        return about

    def save(self, folder_url):
        folder = local_folder(folder_url)
        try:
            path = self.traffic.save(folder, self._about())
            self._status.update(Saved=str(path), Folder=folder.as_uri(), Error="")
        except OSError as error:
            self._status.update(Saved="", Error=error.strerror or str(error))
        self._publish_status()

    def record(self, folder_url):
        self.record_in(local_folder(folder_url))

    def record_in(self, folder):
        """Returns False if the folder cannot be written."""
        try:
            self.start_recording(folder)
            self._status.update(Folder=folder.resolve().as_uri())
        except OSError as error:
            self._fail(error)
        self._publish_status()
        return self.is_recording

    def stop(self):
        """Returns the path of the bundle, or None."""
        path = self.stop_recording()
        self._publish_status()
        return path

    def start_recording(self, folder):
        """Raises OSError if the folder cannot be written."""
        if self._log:
            return
        self._log = DeviceLog(folder)
        self._status.update(Saved="", Error="", Recording=True)
        for number, (info, descriptor) in self._devices.items():
            self._write("device", number, info, descriptor)
        for (number, _kind), (info, data, t) in self._context.items():
            self._write("record", number, info, data, t, keep=True, cause="before recording")
        if self._telemetry:
            self._write("telemetry", self._telemetry)
        self._write("note", "recording started")

    def stop_recording(self):
        """Returns the path of the bundle, or None."""
        if not self._log:
            return None
        recording, self._log = self._log, None
        self._status.update(Recording=False)
        try:
            path = recording.close(self._about())
        except OSError as error:
            self._fail(error)
            return None
        self._status.update(Saved=str(path), Error="")
        return path

    def _write(self, method, *args, **kwargs):
        if not self._log:
            return
        try:
            getattr(self._log, method)(*args, **kwargs)
        except OSError as error:  # a full disk must not stop the service
            self._log = None
            self._fail(error)
            self._publish_status()

    def _fail(self, error):
        log.warning("cannot record: %s", error)
        self._status.update(Saved="", Error=error.strerror or str(error), Recording=False)

    def _publish_status(self):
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
