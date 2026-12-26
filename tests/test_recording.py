import json
import queue
import time
import zipfile

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.service import models, timeline
from rimlink.backends.fanatec.service.monitor import Monitor
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.cli import main
from rimlink.core.bundle import Bundle
from rimlink.core.devicelog import DeviceLog
from rimlink.core.telemetry import Telemetry

INFO = hidraw.DeviceInfo("sim", 0x0020, virtual=True)
BASE = sim.SimBase()


class Session:
    """A running service with the virtual base, stepped by hand."""

    def __init__(self, folder):
        self.runner = Runner(18893, simulate=True, folder=folder, sources=[])
        self.runner._scan()
        self.work()

    def work(self, seconds=0.2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                self.runner._handle(*self.runner.events.get(timeout=0.01))
            except queue.Empty:
                pass
            self.runner.service.tick()

    def act(self, action, **values):
        body = {"Action": action, "Message": json.dumps(values)}
        self.runner._handle("mqtt", models.IN_TOPIC, json.dumps(body))
        self.work()

    def game(self, rpm):
        telemetry = Telemetry("Game", True, rpm, 8000, "3")
        self.runner._handle("telemetry", telemetry, time.time())
        self.work()


@pytest.fixture
def session(tmp_path):
    session = Session(tmp_path)
    yield session
    session.runner.stop()


def test_a_recording_links_what_was_sent_to_its_reason(session, tmp_path, capsys):
    folder = tmp_path / "out"
    folder.mkdir()
    session.act("MonitorRecord", Folder=folder.as_uri())
    session.act("RevLedsChange", Name="live", Value=1)
    session.game(6800)
    session.act("MonitorMark", Note="  flickered  ")
    session.act("TuningIndexChanged", UserSetupIndex=5)
    session.act("MonitorStop")

    [path] = folder.iterdir()
    bundle = Bundle.load(path)
    sent = [row for row in bundle.hid if row["dir"] == "out"]
    assert {"telemetry", "TuningIndexChanged"} <= {row["cause"] for row in sent}
    lights = next(row for row in sent if row["cause"] == "telemetry")
    assert lights["t"] >= bundle.telemetry[0]["t"]
    assert bundle.telemetry[0]["telemetry"]["rpm"] == 6800
    assert [row["note"] for row in bundle.notes] == ["recording started", "flickered"]
    started = bundle.notes[0]["t"]
    assert all(row.get("cause") == "before recording" for row in bundle.hid if row["t"] < started)
    assert bundle.manifest["base"]["base_type_name"] and bundle.manifest["rim"]
    assert bundle.manifest["devices"]
    # the system report from before the recording is in it
    assert any(row["dir"] == "in" and row["data"].startswith("ff08") for row in bundle.hid)

    assert main(["bundle", "timeline", str(path)]) == 0
    text = capsys.readouterr().out
    for part in ("GAME Game rpm 6800/8000", "UI   TuningIndexChanged", "NOTE flickered", "[telemetry]"):
        assert part in text


def test_saving_has_the_same_streams_as_recording(session, tmp_path):
    session.act("RevLedsChange", Name="live", Value=1)
    session.game(6800)
    session.act("MonitorSave", Folder=tmp_path.as_uri())
    bundle = Bundle.load(next(tmp_path.glob("*.zip")))
    assert bundle.telemetry and bundle.hid
    assert any(row["topic"] == models.IN_TOPIC for row in bundle.mqtt)
    assert any(row.get("cause") == "telemetry" for row in bundle.hid)


def test_no_home_folder_reaches_a_file(tmp_path):
    monitor = Monitor(lambda *_: None)
    monitor.start_recording(tmp_path)
    body = {"Action": "MonitorSave", "Message": json.dumps({"Folder": "file:///home/somebody/Docs"})}
    monitor.message(models.IN_TOPIC, json.dumps(body))
    monitor.mark("it is in /run/media/somebody/stick")
    recorded = monitor.stop_recording()
    saved = monitor.traffic.save(tmp_path)
    for path in (recorded, saved):
        with zipfile.ZipFile(path) as z:
            assert all(b"somebody" not in z.read(name) for name in z.namelist())


def test_recording_twice_in_a_second_keeps_both(tmp_path):
    first = DeviceLog(tmp_path).close()
    second = DeviceLog(tmp_path).close()
    assert first != second and sorted(tmp_path.iterdir()) == sorted((first, second))


def test_a_full_disk_ends_the_recording_and_nothing_else(tmp_path, monkeypatch):
    published = []
    monitor = Monitor(lambda topic, body: published.append(body))
    monitor.start_recording(tmp_path)

    def full(*_):
        raise OSError(28, "No space left")

    monkeypatch.setattr(DeviceLog, "write", full)
    monitor.received(1, INFO, BASE.system_report())
    monitor.received(1, INFO, BASE.tuning_report())
    assert published[-1]["Recording"] is False and published[-1]["Error"] == "No space left"
    assert len(published) == 1 and len(monitor.traffic.rows) == 2


def test_entries_are_dated_and_compressed(tmp_path):
    path = Bundle({}, hid=[{"data": "00" * 64}]).save(tmp_path / "new.zip")
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            assert entry.date_time[0] > 1980, entry.filename
            assert entry.compress_type == zipfile.ZIP_DEFLATED, entry.filename


def test_older_bundles_still_load(tmp_path):
    path = tmp_path / "old.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({"format": "rimlink-capture/1"}))
        for name in ("steps", "mqtt", "hid"):
            z.writestr(name + ".jsonl", "")
    bundle = Bundle.load(path)
    assert (bundle.telemetry, bundle.notes, timeline.lines(bundle)) == ([], [], [])
