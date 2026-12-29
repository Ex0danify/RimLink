import json
import struct

from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.protocol import denylist, tuning
from rimlink.backends.fanatec.service import models, record, timeline
from rimlink.backends.fanatec.service.guide import PARTS, Guide
from rimlink.backends.fanatec.service.monitor import Monitor
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.cli import main
from rimlink.core.bundle import Bundle

from test_recording import Session

PEDALS_PID = 0x6205
# three 16 bit axes
PEDALS_DESCRIPTOR = bytes.fromhex("05010904a1010930093109321500 27ffff0000 75109503 8102 c0".replace(" ", ""))


class Pedals:
    """Stands in for USB pedals and remembers if anything was written."""

    writable = False
    descriptor = PEDALS_DESCRIPTOR

    def __init__(self):
        self.info = hidraw.DeviceInfo("/dev/pedals", PEDALS_PID)
        self.reports = [struct.pack("<3H", 0, at, 0) for at in (100, 40000)]
        self.written = []

    def read(self, timeout=0.1):
        return self.reports.pop(0) if self.reports else None

    def write(self, report):
        self.written.append(report)

    def close(self):
        pass


def test_the_steps_end_the_recording_by_themselves(tmp_path):
    monitor = Monitor(lambda _topic, _body: None)
    reads = []
    guide = Guide(monitor, lambda: reads.append(True))
    assert not guide.start(tmp_path, [])
    assert guide.start(tmp_path, ["base"])
    assert not guide.start(tmp_path, ["rim"])
    guide.done()
    guide.done("CSL DD")
    guide.done()
    guide.skip()  # a skipped change needs no reading
    guide.done()
    assert not guide.is_running and len(reads) == 1

    bundle = Bundle.load(monitor.saved)
    events = [(row["step"], row["event"]) for row in bundle.steps]
    assert events[:2] == [("start", "start"), ("start", "done")]
    assert ("base-restore", "skip") in events and events[-1] == (PARTS["base"][1][-1].id, "done")
    assert "CSL DD" in [row["note"] for row in bundle.notes]
    assert any("STEP base-turn done" in line for line in timeline.lines(bundle))


def test_the_app_records_pedals_and_never_writes_to_them(tmp_path, monkeypatch):
    pedals = Pedals()
    monkeypatch.setattr(hidraw, "find", lambda: [pedals.info])
    monkeypatch.setattr(hidraw, "Hidraw", lambda _info, write=False: pedals)
    runner = Runner(18894, folder=tmp_path, sources=[])
    published = []
    runner.service._publish = lambda topic, body: published.append((topic, body))
    folder = tmp_path / "out"
    folder.mkdir()
    start = {"Action": "GuideStart", "Message": json.dumps({"Folder": folder.as_uri(), "Parts": ["pedals"]})}
    runner._handle("mqtt", models.IN_TOPIC, json.dumps(start))
    runner._scan()
    for _ in range(2):
        runner._handle(*runner.events.get(timeout=2))
    runner._handle("mqtt", models.IN_TOPIC, json.dumps({"Action": "GuideStop", "Message": "{}"}))
    runner.stop()

    [path] = folder.iterdir()
    bundle = Bundle.load(path)
    assert [row["data"] for row in bundle.hid] == [struct.pack("<3H", 0, at, 0).hex() for at in (100, 40000)]
    assert bundle.manifest["devices"]["1"]["pid"] == "0x6205"
    assert not pedals.written
    assert any(body.get("Devices") == ["CSL Pedals Load Cell"] for topic, body in published
               if topic == models.GUIDE)


def test_the_guide_in_the_app_asks_the_base_for_its_values(tmp_path):
    session = Session(tmp_path)
    folder = tmp_path / "out"
    folder.mkdir()
    try:
        session.act("GuideStart", Folder=folder.as_uri(), Parts=["base"])
        for _ in range(3):
            session.act("GuideDone", Note="")
        session.act("GuideStop")
    finally:
        session.runner.stop()
    [path] = folder.iterdir()
    sent = [row for row in Bundle.load(path).hid if row.get("cause") == "GuideDone"]
    assert [bytes.fromhex(row["data"]) for row in sent] == [tuning.REQUEST]


def test_record_in_a_terminal(tmp_path, capsys, monkeypatch):
    replies = iter(["", "my base", "s", "s", ""])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(replies))
    assert record.record(tmp_path, ["base"], simulate=True, ask=lambda _prompt: next(replies)) == 0
    [path] = tmp_path.iterdir()
    bundle = Bundle.load(path)
    sent = {bytes.fromhex(row["data"]) for row in bundle.hid if row["dir"] == "out"}
    assert sent == {*tuning.DESCRIBE, tuning.REQUEST}
    assert not any(denylist.dangerous(report) for report in sent)
    assert "my base" in [row["note"] for row in bundle.notes]
    assert "Saved" in capsys.readouterr().out


def test_record_refuses_unknown_parts(capsys):
    assert main(["record", "--parts", "shifter"]) == 1
    assert "shifter" in capsys.readouterr().err
