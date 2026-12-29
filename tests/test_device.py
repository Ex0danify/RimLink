import errno
import os
import struct

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.device.monitor import Decoder
from rimlink.backends.fanatec.sim import uhid
from rimlink.cli import drain, main
from rimlink.core import hid
from rimlink.core.bundle import Bundle
from rimlink.core.devicelog import DeviceLog


def test_descriptor_padding_signed_and_report_ids():
    # report 2 has 3 buttons, 5 padding bits and one signed 8-bit X
    fields = hid.input_fields(bytes.fromhex(
        "8502" "0509190129031500250175019503" "8102" "750595018103"
        "05010930158125 7f750895018102".replace(" ", "")))[2]
    report = bytes([2, 0b101, 0xFF])
    assert [f.read(report) for f in fields] == [1, 0, 1, -1]


def test_bits_after_the_last_button_are_not_buttons():
    # the hat and button part of what a CSL DD describes, 108 buttons in 124 bits
    fields = hid.input_fields(bytes.fromhex(
        "05010904a10185010939150025073500463b0165147504950181026500"
        "2501450105091901296c7501957c8102c0"))[1]
    buttons = [f for f in fields if f.page == hid.BUTTON_PAGE]
    assert [f.usage for f in buttons] == list(range(1, 109))
    at_rest = bytes.fromhex("0108000000000000000000000000000001")  # ends with the motor firmware
    assert not any(f.read(at_rest) for f in buttons)
    last = bytearray(at_rest)
    last[14] = 0x80
    assert [f.usage for f in buttons if f.read(last)] == [108]


def test_virtual_base_is_decoded():
    base = sim.SimBase()
    dev = sim.SimTransport(base)
    decoder = Decoder(dev.descriptor)
    system = decoder.feed(dev.read(0))
    assert (system["base_type_name"], system["rim_id"], system["base_fw"]) == ("CSDDPLUS", 0x14, "2.12.3.2")
    # 117 is the motor firmware, which shares its byte with the last buttons
    assert decoder.feed(dev.read(0)) == {"buttons": [117], "x": 0x8000, "y": 0xFFFF, "z": 0xFFFF,
                                         "rz": 0xFFFF, "rx": -1, "ry": 0, "slider": 0, "hat": 8}
    base.pressed = {1, 108}
    base.axes[0x30] = 100
    dev.update()
    assert decoder.feed(dev.read(0)) == {"buttons": [1, 108, 117], "x": 100}
    assert dev.read(0) is None


def test_virtual_base_sends_what_a_real_one_does():
    """A ClubSport DD+ with an RS rim and no pedals, nothing pressed."""
    base = sim.SimBase()
    base.axes[0x30] = 0x8027
    assert base.joystick_report() == bytes.fromhex(
        "01080000000000000000000000000000012780ffffffffffffff00ff00011404020c")


def test_record_while_monitoring(tmp_path, capsys):
    assert main(["monitor", "--sim", "--seconds", "0.3", "--record", str(tmp_path)]) == 0
    bundle = Bundle.load(next(tmp_path.glob("*.zip")))
    assert bundle.hid[0]["data"].startswith("ff08")
    assert {r["dir"] for r in bundle.hid} == {"in"}
    assert bundle.manifest["devices"]["0"]["report_descriptor"] == sim.DESCRIPTOR.hex()
    assert "base_type_name = CSDDPLUS" in capsys.readouterr().out


def test_find_real_and_virtual_only(tmp_path):
    for name, hid_id in (("hidraw0", "0003:00000EB7:00000020"), ("hidraw1", "0006:00000EB7:00000020"),
                         ("hidraw2", "0003:0000046D:0000C262")):
        (tmp_path / name / "device").mkdir(parents=True)
        (tmp_path / name / "device" / "uevent").write_text("DRIVER=x\nHID_ID=%s\n" % hid_id)
    assert [(d.path, d.virtual) for d in hidraw.find(tmp_path)] == [("/dev/hidraw0", False),
                                                                    ("/dev/hidraw1", True)]


def test_uhid_events():
    assert len(uhid.create_event(0x20)) == uhid.EVENT_SIZE
    assert uhid.input_event(b"\x01\x02")[:8] == struct.pack("<IH", 12, 2) + b"\x01\x02"
    output = struct.pack("<I4096sHB", 6, b"\xf8\x09", 2, 1)
    assert uhid.written(output) == b"\xf8\x09"
    assert uhid.written(struct.pack("<II", 4, 0)) is None
    assert uhid.reply_for(output) is None


def test_uhid_report_requests():
    feature = struct.pack("<IIBBH4096s", uhid.SET_REPORT, 7, 0xF8, 0, 3, b"\xf8\x09\x01")
    assert uhid.written(feature) == b"\xf8\x09\x01"
    assert uhid.reply_for(feature) == struct.pack("<IIH", uhid.SET_REPORT_REPLY, 7, 0)
    query = struct.pack("<IIBB", uhid.GET_REPORT, 8, 0xFF, 0)
    assert uhid.written(query) is None
    assert uhid.reply_for(query) == struct.pack("<IIHH", uhid.GET_REPORT_REPLY, 8, errno.EIO, 0)


def test_device_is_opened_read_only(tmp_path):
    fcntl = pytest.importorskip("fcntl")
    (tmp_path / "hidraw0" / "device").mkdir(parents=True)
    (tmp_path / "hidraw0" / "device" / "report_descriptor").write_bytes(sim.DESCRIPTOR)
    node = tmp_path / "node" / "hidraw0"
    node.parent.mkdir()
    node.touch()
    dev = hidraw.Hidraw(hidraw.DeviceInfo(str(node), 0x0020), sysfs=tmp_path)
    try:
        assert fcntl.fcntl(dev._fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
    finally:
        dev.close()


def test_unplugging_ends_the_monitor(tmp_path, monkeypatch, capsys):
    class Unplugged(sim.SimTransport):
        def read(self, timeout=0.1):
            report = super().read(0)
            if report is None:
                raise OSError(errno.ENODEV, "gone")
            return report

    monkeypatch.setattr(hidraw, "find", lambda: [None])
    monkeypatch.setattr(hidraw, "Hidraw", lambda _info: Unplugged(sim.SimBase()))
    assert main(["monitor", "--record", str(tmp_path)]) == 0
    assert "0: disconnected" in capsys.readouterr().out
    assert len(Bundle.load(next(tmp_path.glob("*.zip"))).hid) == 2


def test_device_log_bundle_holds_reports_only(tmp_path):
    log = DeviceLog(tmp_path)
    info = hidraw.DeviceInfo("sim", 0x0020, virtual=True)
    log.device(0, info, b"\x05\x01")
    for data in (b"\x01\x00", b"\x01\x00", b"\x01\x01"):
        log.record(0, info, data, t=1.0)
    bundle = Bundle.load(log.close())
    assert [row["data"] for row in bundle.hid] == ["0100", "0101"]
    assert bundle.manifest["skipped_repeats"] == 1


def test_a_busy_device_does_not_keep_the_monitor():
    class Busy(sim.SimTransport):
        def read(self, timeout=0.1):
            return self.base.joystick_report()

    dev = Busy(sim.SimBase())
    assert drain(0, dev, Decoder(dev.descriptor), None) is True
