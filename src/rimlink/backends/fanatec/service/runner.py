"""Connects the service to devices and MQTT. Readers and MQTT only fill the queue it works through."""
import logging
import queue
import threading
import time

from ....core.bus import Bus
from ....core.devicelog import DeviceLog
from ....core.telemetry import Feed
from .... import games
from .. import sim
from ..device import hidraw
from ..protocol import tuning
from . import models
from .service import Service

SCAN_EVERY = 1.0  # seconds between looks for new devices
WRITE_GAP = 0.001  # seconds between two reports to a device
log = logging.getLogger(__name__)


class Runner:
    def __init__(self, port, simulate=False, record=None, folder=None, sim_base=None, sources=None):
        self.events = queue.Queue()
        self.simulate = simulate
        self.sim_base = sim_base
        self.recorder = DeviceLog(record) if record else None
        self.bus = Bus("pub_client", [models.IN_TOPIC], self._received,
                       lambda: self.events.put(("connected",)), port,
                       will=(models.HEALTH, {"Status": "offline"}))
        self.service = Service(self._publish, self._send, folder)
        self.feed = Feed(games.sources() if sources is None else sources,
                         lambda telemetry: self.events.put(("telemetry", telemetry)))
        self._open = {}  # path -> (number, device)
        self._outboxes = {}  # path -> queue of its writer, None ends it
        self._writers = []
        self._stopping = threading.Event()
        self._threads = []
        self._numbers = 0
        self._denied = set()  # paths we already complained about

    def start(self):
        self.bus.start()
        thread = threading.Thread(target=self._work, name="service")
        self._threads.append(thread)
        thread.start()
        self.feed.start()

    def stop(self):
        """Returns the path of the recording, if one was made."""
        self.feed.stop()
        self._stopping.set()
        for thread in self._threads:
            thread.join(2)
        self.service.close()
        self.bus.publish(models.HEALTH, {"Status": "offline"})
        self.bus.stop()
        for outbox in self._outboxes.values():
            outbox.put(None)
        for thread in self._writers:
            thread.join(2)
        for _, device in self._open.values():
            device.close()
        return self.recorder.close() if self.recorder else None

    def _send(self, path, report):
        self._outboxes[path].put(report)

    def _publish(self, topic, body):
        text = self.bus.publish(topic, body)
        if self.recorder and topic != models.MONITOR:  # the recording has these reports already
            self.recorder.message(topic, text)

    def _received(self, topic, payload):
        self.events.put(("mqtt", topic, payload))

    def _work(self):
        scan = 0.0
        while not self._stopping.is_set():
            if time.monotonic() >= scan:
                scan = time.monotonic() + SCAN_EVERY
                self._scan()
            try:
                self._handle(*self.events.get(timeout=0.01))
            except queue.Empty:
                pass
            self.service.tick()

    def _handle(self, kind, *args):
        if kind == "connected":
            self._publish(models.HEALTH, {"Status": "online"})
            self.service.publish_all()
        elif kind == "mqtt":
            topic, payload = args
            if self.recorder:
                self.recorder.message(topic, payload)
            self.service.message(payload)
        elif kind == "telemetry":
            self.service.telemetry(*args)
        elif kind == "report":
            path, data, t = args
            number, device = self._open.get(path, (None, None))
            if device:
                if self.recorder:
                    self.recorder.record(number, device.info, data, t, keep=tuning.is_report(data))
                self.service.monitor.received(number, device.info, data, t)
                self.service.report(path, data)
        elif kind == "written":
            path, device, data, t, error = args
            number, current = self._open.get(path, (None, None))
            if current is not device:  # unplugged
                return
            if self.recorder:
                self.recorder.sent(number, device.info, data, t, error)
            self.service.monitor.sent(number, device.info, data, t, error)
            if error:
                log.warning("cannot write to %s: %s", path, error)
                self.service.write_failed(path, data)
        elif kind == "gone":
            path = args[0]
            entry = self._open.pop(path, None)
            if entry:
                self._outboxes.pop(path).put(None)
                entry[1].close()
                self.service.device_removed(path)

    def _scan(self):
        if self.simulate:
            found = [] if self._open else [sim.SimTransport(self.sim_base or sim.SimBase(), demo=True)]
        else:
            found = self._open_new()
        for device in filter(None, found):
            path = device.info.path
            outbox = self._outboxes[path] = queue.Queue()
            if not self.service.device_added(path, device):
                del self._outboxes[path]
                device.close()
                continue
            self._numbers += 1
            self._open[path] = (self._numbers, device)
            if self.recorder:
                self.recorder.device(self._numbers, device.info, device.descriptor)
            self.service.monitor.device(self._numbers, device.info, device.descriptor)
            reader = threading.Thread(target=self._read, args=(path, device), name="reader", daemon=True)
            reader.start()
            writer = threading.Thread(target=self._write, args=(path, device, outbox), name="writer",
                                      daemon=True)
            self._writers.append(writer)
            writer.start()

    def _open_new(self):
        devices, denied = [], set()
        for info in hidraw.find():
            if info.path in self._open:
                continue
            try:
                devices.append(hidraw.Hidraw(info, write=True))
            except PermissionError:
                denied.add(info.path)
                if info.path not in self._denied:
                    log.warning("no permission to read %s (udev rule missing?)", info.path)
            except OSError as error:  # gone again already
                log.debug("cannot open %s: %s", info.path, error)
        self._denied = denied
        self.service.set_denied(bool(denied))
        return devices

    def _read(self, path, device):
        while not self._stopping.is_set() and path in self._open:
            try:
                data = device.read(0.1)
            except (OSError, ValueError):  # unplugged, or closed under our feet
                self.events.put(("gone", path))
                return
            if data:
                self.events.put(("report", path, data, time.time()))

    def _write(self, path, device, outbox):
        while (data := outbox.get()) is not None:
            t, error = time.time(), None
            try:
                device.write(data)
            except OSError as problem:
                error = problem
            self.events.put(("written", path, device, data, t, error))
            time.sleep(WRITE_GAP)
