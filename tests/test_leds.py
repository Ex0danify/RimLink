import json
import os

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.protocol import denylist, leds, rims, tuning
from rimlink.backends.fanatec.sdk.leds import LedStore, changed, colours_at, defaults
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.runner import Runner
from rimlink.backends.fanatec.service.service import Service

RS, FORMULA_V3, GT, P1, TRACKSPORT, HUB, MCLAREN = 0x14, 0x1C, 0x10, 0x07, 0x1F, 0x15, 0x09
# what the original app sends for its test on a ClubSport RS
RECORDED_TEST = [
    "0100", "0180", "01c0", "01e0", "01f0", "01f8", "01fc", "01fe", "01ff",
    "01fe", "01fc", "01f8", "01f0", "01e0", "01c0", "0180", "0100", "0000"]


def pattern(bits):
    return bytes.fromhex("01f80908" + bits + "0000")


def colours(text):
    return bytes.fromhex("ff0100" + text).ljust(64, b"\0")


def layout_of(raw, module=0):
    return leds.layout_for(rims.lookup(raw, module).id, module)


class Wheel:
    def __init__(self, folder, rim=RS, writable=True):
        self.now, self.sent, self.published = 0.0, [], []
        self.device = sim.SimTransport(sim.SimBase(rim_id=rim))
        self.device.writable = writable
        self.service = Service(lambda topic, body: self.published.append((topic, body)),
                               lambda _key, report: self.sent.append(report), folder)
        assert self.service.device_added("sim", self.device)
        self.service.base.leds._clock = lambda: self.now
        self.receive()
        self.sent.clear()
        self.open("revleds")

    def receive(self):
        while report := self.device.read(0):
            self.service.report("sim", report)

    def open(self, page):
        self.service.message(json.dumps({"Action": "SetPageContext", "Message": page}))

    def act(self, action, **values):
        self.service.message(json.dumps({"Action": action, "Message": json.dumps(values)}))

    def change(self, name, value, light=None):
        self.act("RevLedsChange", Name=name, Value=value, Light=light)

    def lights(self):
        """The LED commands since the last call."""
        found = [report for report in self.sent if leds.is_command(report)]
        self.sent.clear()
        return found

    def run(self, seconds):
        for _ in range(round(seconds / 0.01)):
            self.now += 0.01
            self.service.tick()

    @property
    def state(self):
        return [body for topic, body in self.published if topic == models.REV_LEDS][-1]


@pytest.fixture
def wheel(tmp_path):
    return Wheel(tmp_path)


@pytest.mark.parametrize("raw, module, steps, lamps, choices, brightness", [
    (RS, 0, 9, 9, 0, False), (0x13, 0, 9, 9, 0, False), (0x01, 0, 9, 9, 0, False),
    (FORMULA_V3, 0, 9, 9, 13, True), (0x0E, 0, 9, 9, 13, True), (HUB, 1, 9, 9, 13, True),
    (GT, 0, 3, 3, 0, False), (TRACKSPORT, 0, 3, 3, 0, False), (P1, 0, 3, 1, 7, False)])
def test_what_each_wheel_can_do(raw, module, steps, lamps, choices, brightness):
    layout = layout_of(raw, module)
    assert (layout.steps, layout.lamps, layout.choices, layout.has_brightness) == (
        steps, lamps, choices, brightness)
    assert layout.is_tested == (raw == RS)


@pytest.mark.parametrize("raw, module", [(MCLAREN, 0), (0x0F, 0), (HUB, 0), (HUB, 2), (0, 0), (0x99, 0)])
def test_wheels_without_rev_leds(raw, module):
    assert layout_of(raw, module) is None


@pytest.mark.parametrize("raw, shown, brightness, expected", [
    (RS, [4, 4, 4, 0, 0, 0, 0, 0, 0], 100, pattern("01c0")),
    (GT, [4, 0, 3], 100, pattern("01c7")),
    (P1, [4], 100, pattern("01f8")), (P1, [2], 100, pattern("01c0")), (P1, [0], 100, pattern("0000")),
    (FORMULA_V3, [1] + [0] * 8, 100, colours("001f")),
    (FORMULA_V3, [2] + [0] * 8, 100, colours("07e0")),
    (FORMULA_V3, [1] + [0] * 8, 50, colours("000f")),
    (TRACKSPORT, [4, 1, 3], 100, colours("07ff" * 3 + "001f" * 3 + "f800" * 3))])
def test_commands_match_the_original(raw, shown, brightness, expected):
    command = leds.command(layout_of(raw), shown, brightness)
    assert command == expected
    assert denylist.check(command) and leds.is_command(command)


def test_tuning_commands_are_not_led_commands():
    assert not any(leds.is_command(report) for report in (*tuning.DESCRIBE, tuning.REQUEST, b""))


def test_lights_come_on_above_their_threshold():
    layout = layout_of(RS)
    settings = defaults(layout)
    assert colours_at(layout, settings, 80, 0) == [0] * 9
    assert colours_at(layout, settings, 87, 0) == [4, 4, 4, 1, 0, 0, 0, 0, 0]
    settings = changed(layout, settings, "colours", 0, 1)
    assert colours_at(layout, settings, 87, 0) == [4, 0, 4, 1, 0, 0, 0, 0, 0]
    assert colours_at(layout, {**settings, "enabled": 0}, 100, 0) == [0] * 9


def test_flash_blinks_with_its_interval():
    layout = layout_of(RS)
    settings = defaults(layout)
    lit = [any(colours_at(layout, settings, 100, now)) for now in (12.0, 12.05, 12.125, 12.175, 12.225)]
    assert lit == [True, True, False, False, True]
    steady = {**settings, "flashInterval": 0}
    assert all(any(colours_at(layout, steady, 100, now / 100)) for now in range(100))
    off = {**settings, "flash": 0}
    assert all(all(colours_at(layout, off, 100, now / 100)) for now in range(100))


def test_a_single_light_shows_the_highest_stage():
    layout = layout_of(P1)
    settings = defaults(layout)
    assert [colours_at(layout, settings, revs, 0) for revs in (50, 81, 87, 93)] == [[0], [4], [1], [3]]


@pytest.mark.parametrize("name, value, light", [
    ("thresholds", 101, 0), ("thresholds", -1, 0), ("thresholds", 50, 9), ("thresholds", 50, None),
    ("flashInterval", 1001, None), ("allowed", 1, None), ("brightness", True, None)])
def test_unusable_values_are_refused(name, value, light):
    layout = layout_of(RS)
    with pytest.raises(ValueError):
        changed(layout, defaults(layout), name, value, light)


def test_fixed_lights_keep_their_colour():
    layout = layout_of(RS)
    assert changed(layout, defaults(layout), "colours", 2, 8)["colours"][8] == leds.BLUE


def test_the_lamp_test_sends_what_the_original_sends(wheel):
    wheel.act("RevLedsTest")
    wheel.run(3)
    assert wheel.lights() == [pattern(bits) for bits in RECORDED_TEST]
    assert wheel.state["Testing"] is False


def test_nothing_is_sent_unless_somebody_tries_it(wheel):
    wheel.change("thresholds", 30, 0)
    wheel.run(1)
    wheel.open("home")
    assert wheel.lights() == []


def test_fake_revs_follow_the_settings_and_send_changes_only(wheel):
    wheel.act("RevLedsTry", Revs=50)
    wheel.run(0.5)
    assert wheel.lights() == [pattern("0000")]
    wheel.change("thresholds", 30, 0)
    wheel.run(0.5)
    assert wheel.lights() == [pattern("0100")]
    assert wheel.state["Shown"] == [4, 0, 0, 0, 0, 0, 0, 0, 0]


@pytest.mark.parametrize("leave", [
    lambda wheel: wheel.open("home"), lambda wheel: wheel.service.close(),
    lambda wheel: wheel.act("RevLedsTry", Revs=0)])
def test_the_lights_go_out_once_when_done(wheel, leave):
    wheel.act("RevLedsTry", Revs=90)
    wheel.lights()
    leave(wheel)
    wheel.run(0.5)
    assert wheel.lights() == [pattern("0000")]


def test_an_untested_wheel_asks_first(tmp_path):
    wheel = Wheel(tmp_path, rim=FORMULA_V3)
    wheel.act("RevLedsTest")
    wheel.act("RevLedsTry", Revs=90)
    wheel.run(0.5)
    assert (wheel.lights(), wheel.state["Blocked"]) == ([], "untested")
    wheel.act("RevLedsAllow")
    wheel.act("RevLedsTry", Revs=81)
    assert wheel.lights() == [colours("07ff")]
    again = Wheel(tmp_path, rim=FORMULA_V3)
    assert again.state["Blocked"] is None


def test_no_command_without_leds_or_access(tmp_path):
    for options, reason in (({"rim": MCLAREN}, "noLeds"), ({"writable": False}, "noAccess")):
        wheel = Wheel(tmp_path, **options)
        wheel.act("RevLedsAllow")
        wheel.act("RevLedsTest")
        wheel.act("RevLedsTry", Revs=90)
        wheel.run(0.2)
        assert (wheel.lights(), wheel.state["Blocked"]) == ([], reason)


def test_settings_are_kept_for_each_wheel(tmp_path):
    wheel = Wheel(tmp_path)
    wheel.change("thresholds", 29, 0)
    wheel.change("flashInterval", 125)
    assert Wheel(tmp_path, rim=0x13).state["Settings"]["thresholds"][0] == 80
    settings = Wheel(tmp_path).state["Settings"]
    assert (settings["thresholds"][0], settings["flashInterval"]) == (29, 125)
    wheel.act("RevLedsReset")
    assert Wheel(tmp_path).state["Settings"] == defaults(layout_of(RS))


@pytest.mark.parametrize("text", ["", "[]", '{"settings": {"thresholds": [500]}}', '{"settings": 3}'])
def test_a_broken_file_gives_the_defaults(tmp_path, text):
    layout = layout_of(RS)
    (tmp_path / "CSSWRS.json").write_text(text)
    assert LedStore(tmp_path, "CSSWRS", layout).settings == defaults(layout)


def test_changing_the_wheel_ends_the_trial(wheel):
    wheel.act("RevLedsTry", Revs=90)
    wheel.lights()
    wheel.device.base.rim_id = GT
    wheel.device.push(wheel.device.base.system_report())
    wheel.receive()
    wheel.run(0.5)
    assert wheel.lights() == []
    assert (wheel.state["Steps"], wheel.state["Blocked"]) == (3, "untested")


def test_a_failed_led_command_leaves_the_tuning_alone(wheel):
    wheel.act("RevLedsTry", Revs=90)
    wheel.service.write_failed("sim", wheel.lights()[0])
    wheel.run(0.5)
    assert (wheel.lights(), wheel.state["Error"]) == ([], "writeFailed")
    assert wheel.service.base.tuning.error is None


def test_unsaved_settings_are_reported(wheel, monkeypatch):
    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", full)
    wheel.change("thresholds", 29, 0)
    assert (wheel.state["Error"], wheel.state["Settings"]["thresholds"][0]) == ("saveFailed", 80)


def test_garbage_is_ignored(wheel):
    for values in ({}, {"Name": "thresholds", "Value": "x", "Light": 0}, {"Name": 3, "Value": 1}):
        wheel.act("RevLedsChange", **values)
    wheel.act("RevLedsTry", Revs=300)
    wheel.service.message(json.dumps({"Action": "RevLedsTry", "Message": None}))
    assert wheel.lights() == []
    assert wheel.state["Settings"] == defaults(layout_of(RS))


def test_the_lights_go_out_when_rimlink_ends(tmp_path, monkeypatch):
    runner = Runner(18887, simulate=True, folder=tmp_path)
    monkeypatch.setattr(runner.bus, "publish", lambda *_: "")
    monkeypatch.setattr(runner.bus, "stop", lambda: None)
    written = []
    monkeypatch.setattr(sim.SimTransport, "write", lambda _self, report: written.append(report))
    runner._scan()
    path, (_, device) = next(iter(runner._open.items()))
    runner.service.report(path, device.base.system_report())
    runner.service.message(json.dumps({"Action": "RevLedsTry", "Message": '{"Revs": 90}'}))
    runner.stop()
    assert [report for report in written if leds.is_command(report)] == [pattern("01f0"), pattern("0000")]
