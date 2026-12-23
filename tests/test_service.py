import json
import logging
import shutil
import threading

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.device import hidraw
from rimlink.backends.fanatec.protocol import rims
from rimlink.backends.fanatec.sdk.inputs import RimInputs
from rimlink.backends.fanatec.sim import uhid
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.backends.fanatec.service.service import Service, steering_angle
from rimlink.cli import main
from rimlink.core import broker as broker_module
from rimlink.core.broker import Broker, BrokerError
from rimlink.core.bundle import Bundle
from rimlink.core.bus import Bus


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def rim_inputs(raw, module=0):
    clock = Clock()
    return RimInputs(rims.lookup(raw, module), module, clock), clock


def test_rim_table():
    rs = rims.lookup(0x14)
    assert (rs.id, rs.code, "AnalogJoystick" in rs.caps) == (17, "CSSWRS", True)
    assert rims.lookup(0) is rims.NO_RIM
    assert rims.lookup(0x99).code == "UNKNOWN"
    assert "RGBLedButtons" in rims.lookup(0x01, module=2).caps


@pytest.mark.parametrize("x, rotation, expected", [
    (32768, 900, (0, 450)), (0, 1080, (-540, 540)), (49151, 900, (224, 450)), (65535, 2530, (540, 540))])
def test_steering_angle(x, rotation, expected):
    assert steering_angle(x, 0x0020, rotation) == expected


def test_steering_angle_needs_the_rotation_range():
    assert steering_angle(100, 0x0020, None) == (None, 0)


def test_buttons_stay_lit_briefly_after_release():
    inputs, clock = rim_inputs(0x14)
    inputs.feed(frozenset({0, 4, 15}))  # 15 is not a button
    assert (inputs.lit, inputs.flags["suv"]) == ([0], True)
    inputs.feed(frozenset())
    assert inputs.lit == [0]
    clock.now = 0.02
    inputs.expire()
    assert (inputs.lit, inputs.flags["suv"]) == ([], False)


def test_hub_without_module_releases_both_elements():
    inputs, clock = rim_inputs(0x15)  # Universal Hub V2
    inputs.feed(frozenset({1}), hat=2)
    assert inputs.lit == [1, 95, 82, 89]
    inputs.feed(frozenset())
    clock.now = 1.0
    inputs.expire()
    assert inputs.lit == []


def test_toggle_switch_only_where_fitted():
    with_toggle, _ = rim_inputs(0x1C)  # Formula V3
    with_toggle.feed(frozenset({37}))
    assert with_toggle.lit == []
    assert with_toggle.encoders()["r1lv"] is True
    assert rim_inputs(0)[0].encoders()["r1lv"] is False


@pytest.mark.parametrize("stick, lit", [((0, 0), "001"), ((0, 100), "209"), ((0, 60), "105")])
def test_joystick_rings(stick, lit):
    inputs, _ = rim_inputs(0x14)
    inputs.feed(frozenset(), stick=stick)
    assert [k for k, on in inputs.joystick.items() if on] == [lit]


def service_with_base():
    sent = []
    service = Service(lambda topic, body: sent.append((topic, body)))
    base = sim.SimBase()
    device = sim.SimTransport(base)
    assert service.device_added("sim", device)
    return service, base, device, sent


def drain(service, device):
    while report := device.read(0):
        service.report("sim", report)


def latest(sent, topic):
    return [body for t, body in sent if t == topic][-1]


def test_device_info_matches_the_original():
    service, _, device, sent = service_with_base()
    drain(service, device)
    info = latest(sent, models.DEVICE_INFO)
    assert info["IsConnected"] is True
    assert (info["Name"], info["WTID"], info["BTID"]) == ("DD+ Wheel Base", "19", "12")
    assert info["WheelBaseFirmwareVersion"] == "2.12.3.2"
    assert info["FirmwareVersionSteeringWheelHub"] == "4"
    assert set(info) == set(models.DEVICE_KEYS)
    assert latest(sent, models.CHANGE)["swt"] == 17


def test_inputs_are_published_only_for_the_open_page():
    service, base, device, sent = service_with_base()
    drain(service, device)
    service.message(json.dumps({"Action": "SetPageContext", "Message": "pedals"}))
    sent.clear()
    base.pressed = {1}
    device.update()
    drain(service, device)
    assert sent == []
    service.message(json.dumps({"Action": "SetPageContext", "Message": "steeringwheel"}))
    assert latest(sent, models.BUTTONS) == {"Buttons": [{"buttonIndex": 0}]}


@pytest.mark.parametrize("report, topic, expected", [
    ("01080800000000000000000000000000011280ffffffffffffff00ff00011404020c", models.BUTTONS, [7]),
    ("01180000000000000000000000000000010680ffffffffffffff00ff00011404020c", models.BUTTONS, [0]),
    ("01080000200000000000000000000000012780ffffffffffffff00ff00011404020c", models.BUTTONS, [25]),
    ("0106000000000000000000000000000001d07fffffffffffffff00ff00011404020c", models.BUTTONS, [86]),
    ("01080200000000000000000000000000012180ffffffffffffff00ff00011404020c", models.CHANGE, ["sdv"]),
    ("0108000008000000000000000000000001e27fffffffffffffff00ff02011404020c", models.CHANGE, ["erv"]),
    ("01080000000000000000000000000000013580ffffffffffffff9cff00011404020c", models.JOYSTICK, ["201"]),
    ("0108000000000000000000000000000001f67fffffffffffff7c3dff00011404020c", models.JOYSTICK, ["212"]),
    ("01080000000000000000000000000000012780ffffffffffffff00ff00011404020c", models.JOYSTICK, ["001"]),
])
def test_real_reports_give_what_the_original_app_showed(report, topic, expected):
    service, _, device, sent = service_with_base()
    drain(service, device)
    service.report("sim", bytes.fromhex(report))
    body = latest(sent, topic)
    shown = [b["buttonIndex"] for b in body["Buttons"]] if topic == models.BUTTONS else [
        key for key, value in body.items() if value is True]
    assert shown == expected


def test_write_actions_and_garbage_are_ignored():
    service, _, _, sent = service_with_base()
    sent.clear()
    service.message(json.dumps({"Action": "TuningSettings", "Message": "{}"}))
    service.message("not json")
    service.message("[1]")
    assert sent == []


def test_unplug_reports_disconnected():
    service, _, _, sent = service_with_base()
    service.device_removed("sim")
    assert latest(sent, models.DEVICE_INFO)["IsConnected"] is False


def test_a_denied_device_is_reported_once(monkeypatch, caplog):
    def denied(_info, **_options):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(hidraw, "find", lambda: [hidraw.DeviceInfo("/dev/hidraw9", 0x0020)])
    monkeypatch.setattr(hidraw, "Hidraw", denied)
    runner = Runner(18885)
    with caplog.at_level(logging.WARNING):
        runner._scan()
        runner._scan()
    assert runner.service.denied is True
    assert len(caplog.records) == 1


def test_run_refuses_root(monkeypatch, capsys):
    monkeypatch.setattr("os.geteuid", lambda: 0, raising=False)
    assert main(["run", "--sim", "--no-ui"]) == 1
    assert "not with sudo" in capsys.readouterr().err


@pytest.mark.skipif(not shutil.which("mosquitto_passwd"), reason="Mosquitto not installed")
def test_broker_failure_shows_what_mosquitto_said(tmp_path, monkeypatch):
    fake = tmp_path / "mosquitto"
    fake.write_text("#!/bin/sh\necho 'Unable to open pwfile' >&2\nexit 1\n")
    fake.chmod(0o755)
    passwd = shutil.which("mosquitto_passwd")
    monkeypatch.setattr(broker_module.shutil, "which",
                        lambda name, path=None: str(fake) if name == "mosquitto" else passwd)
    with pytest.raises(BrokerError, match="Unable to open pwfile"):
        Broker(port=18886).start()


def test_virtual_nodes_are_found_by_name(tmp_path):
    """Only our own nodes are handed over to the user."""
    for name, hid_name in (("hidraw0", "Some Mouse"), ("hidraw1", uhid.NAME)):
        (tmp_path / name / "device").mkdir(parents=True)
        (tmp_path / name / "device" / "uevent").write_text("HID_NAME=%s\n" % hid_name)
    assert uhid.nodes(tmp_path) == ["/dev/hidraw1"]


@pytest.mark.skipif(not shutil.which("mosquitto_passwd"), reason="Mosquitto not installed")
def test_service_over_a_real_broker(tmp_path):
    broker = Broker(port=18883)
    broker.start()
    got, seen = {}, threading.Event()

    def received(topic, payload):
        got[topic] = json.loads(payload)
        if got.get(models.DEVICE_INFO, {}).get("BTID") == "12" and models.BUTTONS in got:
            seen.set()

    ui = Bus("sub_client", ["#"], received, port=18883)
    ui.start()
    runner = Runner(18883, simulate=True, record=tmp_path)
    try:
        runner.start()
        for _ in range(20):
            ui.publish(models.IN_TOPIC, {"Action": "LoadDeviceList", "Message": "Refresh"})
            if seen.wait(0.25):
                break
        assert seen.is_set()
    finally:
        bundle = Bundle.load(runner.stop())
        ui.stop()
        broker.stop()
    assert bundle.hid and any(m["topic"] == models.DEVICE_INFO for m in bundle.mqtt)
