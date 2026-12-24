import json
import os
import threading

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.protocol import denylist, sysreport, torque, tuning
from rimlink.backends.fanatec.protocol.devices import BaseType
from rimlink.backends.fanatec.sdk.backup import Backups
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.backends.fanatec.service.service import Service

START = "ed430a650100000a0a0a0b0032326403010500640101030303"
# setting, value, byte
CAPTURED = [
    ("FFB", 66, 0x42), ("FFB", 67, 0x43), ("SEN", 90, 0x8A), ("SEN", 2250, 0x62), ("SEN", 2530, 0x7E),
    ("SEN", 1080, 0xED), ("FFB", 0, 0x00), ("FFB", 100, 0x64), ("FFB", 67, 0x43), ("FUL", 0, 0x00),
    ("FUL", 100, 0x64), ("NDP", 0, 0x00), ("NDP", 100, 0x64), ("NDP", 10, 0x0A), ("NDP", 11, 0x0B),
    ("NFR", 100, 0x64), ("NFR", 0, 0x00), ("NIN", 100, 0x64), ("NIN", 0, 0x00), ("INT", 0, 0x00),
    ("INT", 20, 0x14), ("INT", 5, 0x05), ("FEI", 0, 0x00), ("FEI", 100, 0x64), ("FOR", 0, 0x00),
    ("FOR", 120, 0x0C), ("FOR", 100, 0x0A), ("SPR", 0, 0x00), ("SPR", 120, 0x0C), ("SPR", 100, 0x0A),
    ("DPR", 0, 0x00), ("DPR", 120, 0x0C), ("DPR", 100, 0x0A)]
# positions in a write
PLACES = {"SEN": 4, "FFB": 5, "FOR": 11, "SPR": 12, "DPR": 13, "NDP": 14, "NFR": 15, "FEI": 18, "INT": 21,
          "NIN": 22, "FUL": 23}


def frame(text):
    return bytes.fromhex(text).ljust(64, b"\0")


def system(base_type=12, firmware=(2, 12, 3, 2), **at):
    data = bytearray(64)
    data[0:3] = 0xFF, 0x08, base_type
    data[5:9] = bytes(firmware)
    for place, value in at.items():
        data[int(place[1:])] = value
    return sysreport.parse(bytes(data))


DD_PLUS = tuning.menu_for(0x0020, system(b49=2))
CSL_DD = tuning.menu_for(0x0020, system(10, (1, 9, 3, 2)))
CSW_V25 = tuning.menu_for(0x0004, system(2, (0x90, 0x02, 0, 0)))


class Wheel:
    def __init__(self, folder, pid=0x0020, **base):
        self.now, self.sent, self.published = 0.0, [], []
        self.base = sim.SimBase(**base)
        self.device = sim.SimTransport(self.base)
        self.device.info = hidraw.DeviceInfo("sim", pid, virtual=True)
        self.waiting = []
        self.service = Service(lambda topic, body: self.published.append((topic, body)),
                               lambda _key, report: self.waiting.append(report), folder)
        assert self.service.device_added("sim", self.device)
        self.menu = self.service.base.tuning
        self.menu._clock = lambda: self.now
        self.settle()
        self.sent.clear()

    def deliver(self):
        for report in self.waiting:
            self.sent.append(report)
            self.device.write(report)
        self.waiting.clear()

    def receive(self):
        while report := self.device.read(0):
            self.service.report("sim", report)

    def settle(self):
        self.receive()
        while self.waiting:
            self.deliver()
            self.receive()

    def act(self, action, message):
        self.service.message(json.dumps({"Action": action, "Message": json.dumps(message)}))

    def change(self, **values):
        self.act("TuningSettings", values)

    def wait(self, seconds):
        self.now += seconds
        self.service.tick()

    def latest(self, topic):
        return [body for t, body in self.published if t == topic][-1]

    @property
    def status(self):
        return self.latest(models.TUNING_STATUS)

    @property
    def values(self):
        model = self.latest(models.TUNING)
        return (model["AdvancedTuningSettings"] + model["StandardTuningSettings"])[0]


@pytest.fixture
def wheel(tmp_path):
    return Wheel(tmp_path)


def test_the_captured_changes_byte_for_byte(wheel):
    for name, shown, byte in CAPTURED:
        expected = bytearray(b"\xff\x03\x00\x03" + wheel.menu.report[3:63])
        expected[PLACES[name]] = byte
        wheel.sent.clear()
        wheel.change(**{name: shown})
        wheel.settle()
        assert wheel.sent == [bytes(expected)], name
        assert wheel.values[name] == shown
        assert wheel.status["Error"] is None
    assert wheel.base.tuning_report() == frame("ff0303" + START)


def test_a_real_write_and_its_reply():
    sent = frame("ff030003ed420a650100000a0a0a0b0032326403010500640101030303")
    reply = frame("ff0303ed420a650100000a0a0a0b0032326403010500640101030303")
    assert tuning.write(tuning.changed(frame("ff0303" + START), {"FFB": 66}, DD_PLUS)) == sent
    assert tuning.confirms(sent, reply)
    assert not tuning.confirms(sent, frame("ff0303" + START))
    assert not tuning.confirms(sent, frame("ff0304" + reply[3:].hex()))


@pytest.mark.parametrize("menu, report, expected", [
    (CSL_DD, "ff0383ed640a650100000a0a0a320032006403010b00640101000000",
     {"SEN": 1080, "FFB": 100, "FOR": 100, "NDP": 50, "INT": 11, "FEI": 100}),
    (CSL_DD, "ff03017e3200650100fe0a0a0a190500325003 02050a320000010203",
     {"SEN": 2530, "FFB": 50, "DRI": -2, "NDP": 25, "NFR": 5, "FEI": 80, "INT": 5, "NIN": 10, "FUL": 50}),
    (CSW_V25, "ff03825a64056500 00010c080000003200640301000064 0101000000",
     {"SEN": 900, "DRI": 1, "FOR": 120, "SPR": 80, "DPR": 0}),
])
def test_reading_other_bases(menu, report, expected):
    report = frame(report)
    assert {name: tuning.decode(name, report, menu) for name in expected} == expected


def test_values_are_moved_into_their_range():
    report = frame("ff0302" + START)
    wild = {"SEN": 9999, "FFB": 300, "INT": 30, "FEI": 85, "FOR": 125, "SPR": 95, "DPR": -5}
    data = tuning.changed(report, wild, CSL_DD)
    assert [data[at] for at in (3, 4, 20, 17, 10, 11, 12)] == [0x7E, 100, 20, 80, 12, 9, 0]
    belt = tuning.changed(report, {"SEN": 2530, "DRI": -7}, CSW_V25)
    assert (belt[3], belt[9]) == (91, 0xFB)
    assert tuning.changed(report, {"SEN": 10}, CSL_DD)[3] == 0x8A


def test_other_bytes_are_kept():
    report = bytearray(range(64))
    report[0:3] = 0xFF, 0x03, 0x03
    data = tuning.changed(bytes(report), {"FFB": 66}, DD_PLUS)
    assert [at for at in range(64) if data[at] != report[at]] == [4]
    assert tuning.write(data)[4:] == data[3:63]


@pytest.mark.parametrize("text", ["ff0303", "ff0304"])
def test_save_and_reset_are_refused(text):
    with pytest.raises(PermissionError):
        denylist.check(frame(text))


def test_tuning_commands_pass():
    write = tuning.write(frame("ff0303" + START))
    for report in (*tuning.DESCRIBE, tuning.REQUEST, tuning.TOGGLE_MODE, tuning.select(6), write):
        assert denylist.check(report)


def node(tmp_path, pid, mode=0o600):
    (tmp_path / "hidraw0" / "device").mkdir(parents=True)
    (tmp_path / "hidraw0" / "device" / "report_descriptor").write_bytes(sim.DESCRIPTOR)
    path = tmp_path / "node" / "hidraw0"
    path.parent.mkdir()
    path.touch()
    path.chmod(mode)
    return path, hidraw.Hidraw(hidraw.DeviceInfo(str(path), pid), sysfs=tmp_path, write=True)


def test_the_device_checks_every_write(tmp_path):
    path, device = node(tmp_path, 0x0020)
    with pytest.raises(PermissionError):
        device.write(frame("ff0304"))
    device.write(tuning.REQUEST)
    device.close()
    device.close()
    with pytest.raises(PermissionError):
        device.write(tuning.REQUEST)
    assert path.read_bytes() == tuning.REQUEST


@pytest.mark.parametrize("pid", [0x0E07, 0x0001, 0x02C9])
def test_other_products_are_opened_read_only(tmp_path, pid):
    path, device = node(tmp_path, pid)
    with pytest.raises(PermissionError):
        device.write(tuning.REQUEST)
    device.close()
    assert (device.writable, path.read_bytes()) == (False, b"")


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs file permissions")
def test_without_write_access_reading_still_works(tmp_path):
    _, device = node(tmp_path, 0x0020, mode=0o400)
    device.close()
    assert device.writable is False


def test_the_start_only_reads(tmp_path):
    wheel = Wheel(tmp_path)
    wheel.service.device_removed("sim")
    wheel.service.device_added("sim", wheel.device)
    assert wheel.waiting == [*tuning.DESCRIBE, tuning.REQUEST]


def test_the_same_value_sends_nothing(wheel):
    wheel.change(FFB=67, SEN=1080, FOR=100)
    wheel.change()
    assert (wheel.waiting, wheel.status["Error"], wheel.status["HasBackup"]) == ([], None, False)


def test_while_waiting_only_the_latest_values_are_kept(wheel):
    wheel.change(FFB=60)
    for value in (61, 62, 63):
        wheel.change(FFB=value)
    wheel.change(INT=9)
    assert len(wheel.waiting) == 1
    wheel.settle()
    assert [(report[5], report[21]) for report in wheel.sent] == [(60, 5), (63, 9)]
    assert (wheel.values["FFB"], wheel.values["INT"]) == (63, 9)


def test_no_reply_is_an_error_and_nothing_is_repeated(wheel):
    wheel.change(FFB=60)
    wheel.change(INT=9)
    write, = wheel.waiting
    wheel.wait(0.2)
    assert wheel.waiting == [write]
    wheel.wait(0.1)
    assert wheel.waiting == [write, tuning.REQUEST]
    wheel.wait(0.3)
    wheel.wait(5)
    assert wheel.waiting == [write, tuning.REQUEST]
    assert wheel.status["Error"] == "noReply"


def test_a_late_reply_counts(wheel):
    wheel.change(FFB=60)
    wheel.wait(0.3)
    wheel.settle()
    assert (wheel.values["FFB"], wheel.status["Error"]) == (60, None)


def test_a_base_that_disagrees_wins(wheel):
    wheel.change(FFB=60)
    write, = wheel.waiting
    for _ in range(2):
        wheel.service.report("sim", frame("ff0303" + START))
    assert wheel.waiting == [write, tuning.REQUEST]
    assert (wheel.status["Error"], wheel.values["FFB"]) == ("refused", 67)
    wheel.waiting.clear()
    wheel.change(FFB=61)
    assert (len(wheel.waiting), wheel.status["Error"]) == (1, None)


def test_a_change_on_the_base_during_a_write(wheel):
    wheel.change(FFB=60)
    wheel.service.report("sim", tuning.changed(wheel.menu.report, {"SEN": 990}, DD_PLUS))
    wheel.settle()
    assert (wheel.values["FFB"], wheel.status["Error"]) == (60, None)


def test_the_next_write_starts_from_what_the_base_says(wheel):
    wheel.service.report("sim", tuning.changed(wheel.menu.report, {"SEN": 990}, DD_PLUS))
    assert wheel.values["SEN"] == 990
    wheel.change(FFB=60)
    assert wheel.waiting[0][4] == 0xE4


def test_a_failed_write_is_reported(wheel):
    wheel.change(FFB=60)
    wheel.service.write_failed("sim")
    assert wheel.status["Error"] == "writeFailed"
    wheel.wait(5)
    assert len(wheel.waiting) == 1


def test_unplugging_during_a_write(wheel):
    wheel.change(FFB=60)
    wheel.service.device_removed("sim")
    wheel.wait(5)
    wheel.service.write_failed("sim")
    wheel.change(FFB=61)
    assert len(wheel.waiting) == 1
    assert wheel.latest(models.TUNING)["AdvancedTuningSettings"] == []


@pytest.mark.parametrize("values", [{"FFB": "50"}, {"FFB": None}, {"FFB": 50.5}, {"FFB": True}, [1],
                                    {"FFB": 60, "INT": "x"}, {"FFB": float("inf")}])
def test_unusable_values_change_nothing(wheel, values):
    wheel.act("TuningSettings", values)
    assert wheel.waiting == []


def test_settings_the_page_does_not_show_are_left_alone(wheel):
    wheel.change(DRI=2, FFS=0, SHO=0, BRF=10)
    assert wheel.waiting == []


def test_switching_the_setup(wheel):
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5, "SimplifiedMode": 0})
    wheel.settle()
    assert wheel.sent == [tuning.select(6)]
    assert (wheel.values["UserIndex"], wheel.values["FFB"]) == (5, 80)
    wheel.sent.clear()
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5, "SimplifiedMode": 0})
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 6})
    wheel.act("TuningIndexChanged", {"UserSetupIndex": -1})
    assert wheel.waiting == wheel.sent == []


def test_of_several_quick_choices_the_last_one_counts(wheel):
    for setup in (1, 3, 4, 5):
        wheel.act("TuningIndexChanged", {"UserSetupIndex": setup})
    wheel.settle()
    assert wheel.sent == [tuning.select(2), tuning.select(6)]


def test_values_never_reach_another_setup(wheel):
    wheel.change(FFB=60)
    wheel.change(FFB=61)
    wheel.waiting.clear()
    wheel.base.slot = 6
    for _ in range(2):
        wheel.service.report("sim", wheel.base.tuning_report())
    assert wheel.status["Error"] == "refused"
    assert [report for report in wheel.waiting if report[:3] == b"\xff\x03\x00"] == []
    wheel.waiting.clear()
    wheel.change(FFB=61, UserIndex=2)
    assert (wheel.waiting, wheel.status["Error"]) == ([], "setupChanged")


def test_no_values_while_the_setup_is_being_switched(wheel):
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5})
    wheel.change(FFB=61)
    assert (len(wheel.waiting), wheel.status["Error"]) == (1, "busy")


def test_the_mode_is_checked_right_before_switching(wheel):
    wheel.act("TuningIndexChanged", {"SimplifiedMode": 1})
    assert wheel.waiting == [tuning.REQUEST]
    wheel.settle()
    assert wheel.sent == [tuning.REQUEST, tuning.TOGGLE_MODE]
    assert wheel.latest(models.TUNING)["SimplifiedMode"] is True
    assert (wheel.values["SEN"], wheel.values["SenMax"], wheel.status["Locked"]) == (1090, 1090, "auto")


def test_a_mode_the_base_already_has_is_not_toggled(wheel):
    wheel.act("TuningIndexChanged", {"SimplifiedMode": 0})
    assert wheel.waiting == []
    wheel.act("TuningIndexChanged", {"SimplifiedMode": 1})
    wheel.base.standard = True
    wheel.settle()
    assert wheel.sent == [tuning.REQUEST]


@pytest.mark.parametrize("prepare, reason", [
    (dict(slot=1), "auto"), (dict(slot=1, standard=True), "auto")])
def test_locked_setups(wheel, prepare, reason):
    for name, value in prepare.items():
        setattr(wheel.base, name, value)
    wheel.service.report("sim", wheel.base.tuning_report())
    wheel.change(FFB=60)
    wheel.act("TuningRestore", {})
    assert (wheel.waiting, wheel.status["Locked"], wheel.status["Blocked"]) == ([], reason, None)


@pytest.fixture
def standard(wheel):
    """The custom setup in standard mode."""
    wheel.act("TuningIndexChanged", {"SimplifiedMode": 1, "UserSetupIndex": 1})
    wheel.settle()
    wheel.sent.clear()
    assert (wheel.menu.report[2], wheel.status["Locked"]) == (0x82, None)
    return wheel


@pytest.mark.parametrize("name, value, byte", [
    ("FFB", 60, 60), ("FFB", 0, 5), ("NDP", 0, 25), ("FUL", 30, 30),
    ("SEN", 900, 0xDB), ("SEN", 90, 0x93), ("SEN", 1090, 0x7E)])  # the highest angle means automatic
def test_changes_in_standard_mode(standard, name, value, byte):
    expected = bytearray(b"\xff\x03\x00\x02" + standard.menu.report[3:63])
    expected[PLACES[name]] = byte
    standard.change(UserIndex=1, **{name: value})
    standard.settle()
    assert standard.sent == [bytes(expected)]
    assert (standard.status["Error"], standard.menu.report[2]) == (None, 0x82)


def test_standard_mode_leaves_the_advanced_settings_alone(standard):
    standard.change(FEI=50, INT=3, FOR=20)
    assert standard.waiting == []


def test_a_change_does_not_reach_the_other_mode(standard):
    standard.change(FFB=60)
    standard.change(FFB=61)
    standard.base.standard = False
    standard.settle()
    assert (len(standard.sent), standard.status["Error"]) == (1, "setupChanged")


def test_each_mode_has_its_own_backup(standard, tmp_path):
    before = standard.menu.report
    standard.change(FFB=60)
    standard.settle()
    assert standard.status["HasBackup"] is True
    standard.act("TuningIndexChanged", {"SimplifiedMode": 0, "UserSetupIndex": 1})
    standard.settle()
    assert (standard.menu.report[2], standard.status["HasBackup"]) == (2, False)
    standard.act("TuningIndexChanged", {"SimplifiedMode": 1, "UserSetupIndex": 1})
    standard.settle()
    standard.act("TuningRestore", {})
    standard.settle()
    assert (standard.menu.report, standard.status["Error"]) == (before, None)


def test_compatibility_mode_only_reads(tmp_path):
    wheel = Wheel(tmp_path, pid=0x0004)
    wheel.act("TuningAllow", {})
    wheel.change(FFB=60)
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5, "SimplifiedMode": 1})
    assert (wheel.waiting, wheel.status["Blocked"], wheel.values["FFB"]) == ([], "compatibility", 67)


def test_an_unknown_base_only_reads(tmp_path):
    wheel = Wheel(tmp_path, base_type=99)
    wheel.act("TuningAllow", {})
    wheel.change(FFB=60)
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5})
    assert (wheel.waiting, wheel.status["Blocked"]) == ([], "unsupported")


def test_an_untested_base_needs_an_agreement_once(tmp_path):
    wheel = Wheel(tmp_path, base_type=BaseType.CSLDD)
    wheel.change(FFB=60)
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 5})
    assert (wheel.waiting, wheel.status["Blocked"]) == ([], "unconfirmed")
    wheel.act("TuningAllow", {})
    wheel.change(FFB=60)
    assert len(wheel.waiting) == 1
    assert Wheel(tmp_path, base_type=BaseType.CSLDD).status["Blocked"] is None
    assert Wheel(tmp_path, base_type=BaseType.CSDD).status["Blocked"] == "unconfirmed"


def test_without_write_access_nothing_is_sent(tmp_path):
    waiting, published = [], []
    device = sim.SimTransport(sim.SimBase())
    device.writable = False
    service = Service(lambda *message: published.append(message), lambda *args: waiting.append(args),
                      tmp_path)
    service.device_added("sim", device)
    device.push(device.base.tuning_report())
    while report := device.read(0):
        service.report("sim", report)
    service.message(json.dumps({"Action": "TuningSettings", "Message": {"FFB": 60}}))
    latest = dict(published)
    assert (waiting, latest[models.TUNING_STATUS]["Blocked"]) == ([], "noAccess")
    assert latest[models.TUNING]["AdvancedTuningSettings"][0]["FFB"] == 67


def test_backup_and_restore(wheel, tmp_path):
    wheel.change(FFB=60)
    wheel.settle()
    wheel.change(INT=9)
    wheel.settle()
    saved, = (tmp_path / "backups").glob("*.json")
    assert bytes.fromhex(json.loads(saved.read_text())["report"]) == frame("ff0303" + START)
    assert wheel.status["HasBackup"] is True
    wheel.act("TuningRestore", {})
    wheel.settle()
    assert wheel.base.tuning_report() == frame("ff0303" + START)
    wheel.act("TuningIndexChanged", {"UserSetupIndex": 4})
    wheel.settle()
    assert wheel.status["HasBackup"] is False


def test_a_backup_from_an_earlier_start(tmp_path):
    first = Wheel(tmp_path)
    first.change(FFB=60)
    assert Wheel(tmp_path).status["HasBackup"] is True
    assert Wheel(tmp_path, base_fw=(2, 13, 0, 0)).status["HasBackup"] is False


def test_a_damaged_backup_is_not_offered(tmp_path):
    good = frame("ff0303" + START)
    for bad in ("", "ff03", good[:40].hex(), frame("ff0304" + START).hex(), frame("ff0303edff").hex()):
        body = {"base": "x", "firmware": "1", "report": bad}
        (tmp_path / "x-slot3-1.json").write_text(json.dumps(body))
        assert Backups(tmp_path, "x", "1").find(3, DD_PLUS) is None
    (tmp_path / "x-slot3-1.json").write_text("[1]")
    assert Backups(tmp_path, "x", "1").find(3, DD_PLUS) is None


def test_no_change_without_a_backup(tmp_path):
    blocked = tmp_path / "file"
    blocked.touch()
    wheel = Wheel(blocked)
    wheel.change(FFB=60)
    assert (wheel.waiting, wheel.status["Error"]) == ([], "backupFailed")


def test_menus():
    advanced = DD_PLUS.names(standard=False)
    assert advanced == ["SEN", "FFB", "FUL", "NDP", "NFR", "NIN", "INT", "FEI", "FOR", "SPR", "DPR"]
    assert DD_PLUS.names(standard=True) == ["SEN", "FFB", "FUL", "NDP"]
    assert "FFS" in CSL_DD.names(standard=False)
    assert CSW_V25.names(standard=False) == ["SEN", "FFB", "FEI", "FOR", "SPR", "DPR", "DRI"]
    assert (CSW_V25.auto_setup, CSW_V25.sen_auto) == (False, 910)
    assert tuning.menu_for(0x0005, system(5, (0xB0, 0x02, 0, 0))).auto_setup is True
    assert tuning.menu_for(0x0020, system(2)) is None
    assert tuning.menu_for(0x0E07, system(12)) is None


def test_max_torque_as_in_the_original(wheel):
    wheel.change(FFB=66)
    wheel.settle()
    assert wheel.latest(models.TORQUE) == {"CurrentMaxTorque": 11.88, "IsHighTorqueMode": True}
    wheel.change(FFB=0)
    wheel.settle()
    assert wheel.latest(models.TORQUE)["CurrentMaxTorque"] == 0


@pytest.mark.parametrize("base, level, boost, share, scaling, rim, metal, expected", [
    (10, 0, 0, 1, 1, 24, True, 5.0), (10, 0, 0, 1, 0, 24, True, 4.0), (10, 0, 7, 1, 0, 24, True, 6.0),
    (12, 15, 0, 1, 1, 24, True, 18.0), (12, 2, 0, 1, 1, 24, True, 8.0), (12, 15, 0, 1, 1, 9, False, 8.0),
    (12, 15, 0, 0.5, 1, 24, True, 9.0), (6, 15, 0, 1, 0, 24, True, 15.0), (2, 0, 0, 0.8, 0, 0, True, 6.4)])
def test_max_torque_formula(base, level, boost, share, scaling, rim, metal, expected):
    report = system(base, b53=boost, b55=level)
    assert torque.calculated(report, share, scaling, rim, metal) == pytest.approx(expected)


def test_the_runner_writes_and_records(tmp_path):
    runner = Runner(18889, simulate=True, record=tmp_path / "log", folder=tmp_path)
    published, done = {}, threading.Event()

    def publish(topic, body):
        published[topic] = body
        entries = published.get(models.TUNING, {}).get("AdvancedTuningSettings")
        if entries and entries[0]["FFB"] == 60:
            done.set()

    runner.service._publish = publish
    worker = threading.Thread(target=runner._work)
    worker.start()
    change = json.dumps({"Action": "TuningSettings", "Message": json.dumps({"FFB": 60})})
    try:
        for _ in range(100):
            runner.events.put(("mqtt", models.IN_TOPIC, change))
            if done.wait(0.05):
                break
        assert done.is_set()
    finally:
        runner._threads.append(worker)
        recording = runner.stop()
    from rimlink.core.bundle import Bundle

    sent = [row["data"] for row in Bundle.load(recording).hid if row["dir"] == "out"]
    writes = [data for data in sent if data.startswith("ff0300")]
    assert sent[:3] == [report.hex() for report in (*tuning.DESCRIBE, tuning.REQUEST)]
    assert len(writes) == 1
