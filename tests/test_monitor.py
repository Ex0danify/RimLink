import json
import os
import queue
import shutil
import threading
import time

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.protocol import tuning
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.monitor import Monitor
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.backends.fanatec.service.service import Service
from rimlink.backends.fanatec.ui import PAGES
from rimlink.core.broker import Broker
from rimlink.core.bundle import Bundle
from rimlink.core.bus import Bus
from rimlink.core.devicelog import DeviceLog
from rimlink.core.traffic import Traffic

INFO = hidraw.DeviceInfo("sim", 0x0020, virtual=True)
BASE = sim.SimBase()
VALUES, SYSTEM, INPUT = BASE.tuning_report(), BASE.system_report(), BASE.joystick_report()


class Page:
    def __init__(self):
        self.now, self.sent = 0.0, []
        self.monitor = Monitor(lambda topic, body: self.sent.append((topic, body)), lambda: self.now)

    def rows(self):
        self.sent.clear()
        self.now += 1
        self.monitor.tick()
        return [row for topic, body in self.sent if topic == models.MONITOR for row in body["Rows"]]


def test_nothing_is_published_while_the_page_is_closed():
    page = Page()
    page.monitor.received(1, INFO, VALUES)
    assert page.rows() == [] and page.sent == []


def test_opening_shows_what_happened_before():
    page = Page()
    page.monitor.sent(1, INFO, tuning.REQUEST, 1.0)
    page.monitor.received(1, INFO, VALUES, 2.0)
    page.monitor.received(1, INFO, VALUES, 3.0)
    page.monitor.open(True)
    assert [(row["dir"], row["kind"]) for row in page.rows()] == [
        ("out", "readTuning"), ("in", "tuningValues"), ("in", "tuningValues")]
    assert page.sent[0][1]["Reset"] is True
    page.monitor.sent(1, INFO, tuning.REQUEST, 4.0)
    assert len(page.rows()) == 1 and page.sent[0][1]["Reset"] is False
    page.monitor.open(False)
    page.monitor.sent(1, INFO, tuning.REQUEST, 5.0)
    assert page.rows() == []


def test_an_answer_is_listed_after_its_command():
    page = Page()
    page.monitor.open(True)
    page.monitor.received(1, INFO, VALUES, 2.0)
    page.monitor.sent(1, INFO, tuning.REQUEST, 1.0)
    assert [row["dir"] for row in page.rows()] == ["out", "in"]


def test_inputs_are_thinned_and_only_shown_on_request():
    page = Page()
    page.monitor.open(True)
    page.rows()
    page.monitor.received(1, INFO, INPUT)
    assert page.rows() == []
    page.monitor.show_inputs(True)
    for _ in range(5):
        page.monitor.received(1, INFO, INPUT)
    assert [row["kind"] for row in page.rows()] == ["input"]


def test_repeated_system_reports_are_background():
    page = Page()
    for _ in range(3):
        page.monitor.received(1, INFO, SYSTEM)
    assert len(page.monitor.traffic.rows) == 1


def test_frequent_reports_do_not_push_out_commands(tmp_path):
    traffic = Traffic(limit=2, background_limit=3)
    traffic.add(1, INFO, tuning.REQUEST, "out", 1.0)
    for t in range(2, 10):
        traffic.add(1, INFO, INPUT, "in", float(t), background=True)
    bundle = Bundle.load(traffic.save(tmp_path))
    assert [row["t"] for row in bundle.hid] == [1.0, 7.0, 8.0, 9.0]
    assert bundle.manifest["dropped_reports"] == 5


def test_saving_twice_makes_two_files(tmp_path, monkeypatch):
    monkeypatch.setattr("rimlink.core.traffic.time.strftime", lambda _format: "log")
    traffic = Traffic()
    traffic.device(1, INFO, b"\x05\x01")
    assert traffic.save(tmp_path) != traffic.save(tmp_path)
    assert Bundle.load(tmp_path / "log.zip").manifest["devices"]["1"]["report_descriptor"] == "0501"


def test_save_action(tmp_path):
    sent = []
    service = Service(lambda topic, body: sent.append((topic, body)), folder=tmp_path)
    folder = tmp_path / "my files #1"
    folder.mkdir()

    def save(url):
        service.message(json.dumps({"Action": "MonitorSave", "Message": json.dumps({"Folder": url})}))
        return sent[-1][1]

    status = save(folder.as_uri())
    assert Bundle.load(status["Saved"]).hid == []
    assert (status["Folder"], status["Error"]) == (folder.as_uri(), "")
    failed = save((tmp_path / "missing").as_uri())
    assert failed["Error"] and not failed["Saved"]
    count = len(sent)
    save("https://example.com/x")
    save(None)
    assert len(sent) == count


def test_the_log_keeps_repeated_answers_and_failed_writes(tmp_path):
    log = DeviceLog(tmp_path)
    log.record(1, INFO, VALUES, keep=True)
    log.record(1, INFO, VALUES, keep=True)
    log.sent(1, INFO, tuning.REQUEST, error=OSError("gone"))
    rows = Bundle.load(log.close()).hid
    assert [row["dir"] for row in rows] == ["in", "in", "failed"]
    assert rows[-1]["error"] == "gone"


def test_a_failed_write_reaches_the_monitor(tmp_path):
    runner = Runner(18891, folder=tmp_path)
    device = sim.SimTransport(sim.SimBase())
    runner._outboxes["sim"] = queue.Queue()
    assert runner.service.device_added("sim", device)
    runner._open["sim"] = (1, device)
    runner._handle("written", "sim", device, tuning.REQUEST, 1.0, OSError("gone"))
    assert [(row["dir"], row["error"]) for row in runner.service.monitor.traffic.rows] == [("failed", "gone")]


@pytest.mark.skipif(not shutil.which("mosquitto_passwd"), reason="Mosquitto not installed")
def test_monitor_over_a_real_broker(tmp_path):
    broker = Broker(port=18892)
    broker.start()
    rows, seen = [], threading.Event()

    def received(_topic, payload):
        rows.extend(json.loads(payload)["Rows"])
        if {"readTuning", "tuningValues"} <= {row["kind"] for row in rows}:
            seen.set()

    ui = Bus("sub_client", [models.MONITOR], received, port=18892)
    ui.start()
    runner = Runner(18892, simulate=True, record=tmp_path, folder=tmp_path)
    try:
        runner.start()
        for _ in range(20):
            ui.publish(models.IN_TOPIC, {"Action": "SetPageContext", "Message": "monitor"})
            if seen.wait(0.25):
                break
        assert seen.is_set()
    finally:
        bundle = Bundle.load(runner.stop())
        ui.stop()
        broker.stop()
    assert models.MONITOR not in {message["topic"] for message in bundle.mqtt}


def test_the_page_works_without_a_device():
    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from rimlink.ui import app as ui

    def with_property(item, name):
        for child in item.childItems():
            if child.metaObject().indexOfProperty(name) >= 0:
                return child
            if found := with_property(child, name):
                return found
        return None

    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, text: messages.append(text))
    try:
        app = QGuiApplication.instance() or QGuiApplication([])
        bridge = ui.Bridge(PAGES)
        engine = ui.load(app, bridge)
        bridge.open([page.title for page in PAGES.pages].index("monitor"))
        rows = [{"t": time.time(), "dir": direction, "hex": VALUES.hex(), "error": error, "kind": kind}
                for direction, error, kind in (("in", "", "tuningValues"), ("failed", "gone", ""))]

        def stream(reset):
            bridge.apply(models.MONITOR, json.dumps({"Reset": reset, "Rows": rows}))
            QTest.qWait(20)

        stream(True)
        stream(False)
        window = engine.rootObjects()[0]
        page = with_property(window.contentItem(), "paused")
        table = with_property(page, "highlightFollowsCurrentItem")
        assert table.isVisible() and table.property("count") == 4
        page.setProperty("paused", True)
        stream(False)
        assert table.property("count") == 4
        stream(True)
        assert table.property("count") == 0
        page.setProperty("paused", False)
        bridge.apply(models.MONITOR_STATUS, json.dumps({"Saved": "/x.zip", "Folder": "file:///"}))
        QTest.qWait(20)
        del engine
    finally:
        qInstallMessageHandler(previous)
    assert [m for m in messages if ".qml" in m or "QString::arg" in m] == []
