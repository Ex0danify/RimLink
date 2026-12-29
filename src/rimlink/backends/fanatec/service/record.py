"""The guided recording in a terminal, without the window."""
import threading
import time
from pathlib import Path

from .. import sim
from ..device import hidraw
from ..protocol import tuning
from ..protocol.devices import product_name
from .guide import PARTS, Guide
from .monitor import Monitor

SCAN_EVERY = 1.0  # seconds between looks for new devices
REPORTS_PER_TURN = 100  # a busy device must not starve the others
INTRO = """
RimLink record: saves what your wheel base, steering wheel and pedals report while you follow the steps.
No settings are changed by RimLink. It only asks the wheel base to describe itself and its tuning menu.
"""


class Recorder:
    """Reads every Fanatec device in the background."""

    def __init__(self, simulate=False, say=print):
        self.monitor = Monitor(lambda _topic, _body: None)
        self.lock = threading.RLock()  # the monitor is used by two threads
        self.say = say
        self._simulate = simulate
        self._open = {}  # path -> (number, device)
        self._numbers = 0
        self._denied = set()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._work, name="reader", daemon=True)

    def start(self):
        self._scan()
        self._thread.start()

    def stop(self):
        self._stopping.set()
        if self._thread.is_alive():
            self._thread.join(2)
        for _, device in self._open.values():
            device.close()

    def names(self):
        with self.lock:
            return [product_name(device.info.pid) for _, device in self._open.values()]

    def read_tuning(self):
        with self.lock:
            for number, device in self._open.values():
                if device.writable:
                    self._send(number, device, tuning.REQUEST)

    def _send(self, number, device, report):
        error = None
        try:
            device.write(report)
        except OSError as problem:
            error = problem
            self.say("cannot write to %s: %s" % (device.info.path, problem))
        self.monitor.sent(number, device.info, report, error=error, cause="record")

    def _find(self):
        if self._simulate:
            return [] if self._open else [sim.SimTransport(sim.SimBase(), demo=True)]
        found = []
        for info in hidraw.find():
            if info.path in self._open:
                continue
            try:
                found.append(hidraw.Hidraw(info, write=True))
            except PermissionError:
                if info.path not in self._denied:
                    self._denied.add(info.path)
                    self.say("no permission to read %s (udev rule missing?)" % info.path)
            except OSError:
                pass  # gone again already
        return found

    def _scan(self):
        for device in self._find():
            with self.lock:
                self._numbers += 1
                self._open[device.info.path] = (self._numbers, device)
                self.monitor.device(self._numbers, device.info, device.descriptor)
                if self.monitor.is_recording:  # plugged in later
                    self._describe(self._numbers, device)

    def describe(self):
        """Asks the wheel base about itself, so that the answers are in the recording."""
        with self.lock:
            for number, device in self._open.values():
                self._describe(number, device)

    def _describe(self, number, device):
        if device.writable:  # only the wheel bases we know
            for command in (*tuning.DESCRIBE, tuning.REQUEST):
                self._send(number, device, command)

    def _drain(self, path, number, device):
        timeout = 0.01
        for _ in range(REPORTS_PER_TURN):
            try:
                data = device.read(timeout)
            except (OSError, ValueError):  # unplugged
                with self.lock:
                    del self._open[path]
                    self.monitor.device_removed(number)
                device.close()
                return
            if not data:
                return
            with self.lock:
                self.monitor.received(number, device.info, data)
            timeout = 0

    def _work(self):
        scan = time.monotonic() + SCAN_EVERY
        while not self._stopping.is_set():
            if time.monotonic() >= scan:
                scan = time.monotonic() + SCAN_EVERY
                self._scan()
            for path, (number, device) in list(self._open.items()):
                self._drain(path, number, device)
            time.sleep(0.005)


def _choose_parts(ask):
    return [key for key, (title, _) in PARTS.items()
            if ask("Record the %s? [Y/n]: " % title.lower()).strip().lower() != "n"]


def record(folder, parts=None, simulate=False, ask=input, say=print):
    """Returns the process exit code."""
    say(INTRO)
    recorder = Recorder(simulate, say)
    guide = Guide(recorder.monitor, recorder.read_tuning)
    try:
        recorder.start()
        names = recorder.names()
        if not names:
            say("No Fanatec device found. Plug it in and try again.")
            return 1
        say("Found: %s" % ", ".join(names))
        try:
            parts = parts or _choose_parts(ask)
        except (EOFError, KeyboardInterrupt):
            return 1
        with recorder.lock:
            started = guide.start(Path(folder), parts)
        if not started:
            say(recorder.monitor.error or "Nothing to record.")
            return 1
        recorder.describe()
        _walk(guide, recorder.lock, ask, say)
    finally:
        recorder.stop()
    if recorder.monitor.error:
        say("The recording failed: %s" % recorder.monitor.error)
        return 1
    say("\nSaved %s\nLook at it before you share it." % recorder.monitor.saved)
    return 0


def _walk(guide, lock, ask, say):
    while guide.is_running:
        now = guide.status()
        say("\n[%d/%d] %s%s" % (now["Number"], now["Total"], now["Part"] and now["Part"] + ": ", now["Text"]))
        try:
            reply = ask("Enter = done, s = skip, q = finish, or type a note and press Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            reply = "q"
        with lock:
            if reply.lower() == "q":
                guide.stop()
            elif reply.lower() == "s":
                guide.skip()
            else:
                guide.done(reply)
