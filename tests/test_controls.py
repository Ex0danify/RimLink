import json

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.protocol import rims
from rimlink.backends.fanatec.sdk import controls
from rimlink.backends.fanatec.sdk.controls import ButtonNames, keys_of, kind_of
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.service import Service
from rimlink.cli import main, parser, simulated


class Rim:
    def __init__(self, folder, **base):
        self.sent = []
        self.base = sim.SimBase(**base)
        self.device = sim.SimTransport(self.base)
        self.service = Service(lambda topic, body: self.sent.append((topic, body)), folder=folder)
        self.service.device_added("sim", self.device)
        self.press()

    def press(self, *buttons, hat=sim.HAT_CENTRED):
        self.base.pressed, self.base.hat = set(buttons), hat
        self.device.update()
        while report := self.device.read(0):
            self.service.report("sim", report)

    def act(self, action, **values):
        self.service.message(json.dumps({"Action": action, "Message": json.dumps(values)}))

    @property
    def shown(self):
        return [body for topic, body in self.sent if topic == models.CONTROLS][-1]

    def names(self):
        return {c["key"]: (c["label"], c["x"], c["y"]) for c in self.shown["Controls"]}


def test_pressed_controls_stay_in_the_list(tmp_path):
    rim = Rim(tmp_path)
    assert rim.shown["Controls"] == []
    rim.press(6, 3)
    rim.press(hat=6)
    assert [(c["key"], c["kind"], c["on"]) for c in rim.shown["Controls"]] == [
        ("3", "button", False), ("6", "shiftDown", False), ("left", "dpadLeft", True)]
    rim.press()
    rim.act("ControlsClear")
    assert rim.shown["Controls"] == []


def test_diagonals_press_two_directions():
    assert keys_of(frozenset(), 1) == ["up", "right"]
    assert keys_of(frozenset({0}), 7) == ["1", "up", "left"]


def test_status_bits_are_not_buttons():
    assert keys_of(frozenset({107, 108, 116}), sim.HAT_CENTRED) == ["108"]


def test_kinds_depend_on_the_rim():
    plain, formula = rims.lookup(0x14).caps, rims.lookup(0x1C).caps
    assert (kind_of("23", plain), kind_of("26", plain), kind_of("31", plain)) == (
        "dialLeft", "joystickButton", "button")
    assert (kind_of("31", formula), kind_of("38", formula)) == ("toggleSwitch", "knob1")


def test_names_are_kept(tmp_path):
    rim = Rim(tmp_path)
    rim.press(3)
    assert rim.shown["CanName"] is True
    rim.act("ControlName", Key="3", Label=" PIT ", X=0.25, Y=0.5)
    assert rim.names() == {"3": ("PIT", 0.25, 0.5)}
    again = Rim(tmp_path)
    assert again.names() == {"3": ("PIT", 0.25, 0.5)}
    assert again.shown["Controls"][0]["seen"] is False
    assert (tmp_path / "buttons" / "virtual-CSSWRS.json").exists()
    assert Rim(tmp_path, rim_id=0x0A).names() == {}
    again.act("ControlForget", Key="3")
    assert Rim(tmp_path).names() == {}


@pytest.mark.parametrize("values", [
    {"Key": "0"}, {"Key": "../x"}, {"Key": 3}, {"Key": "3", "X": 2}, {"Key": "3", "X": None},
    {"Key": "3", "Label": 5}])
def test_unusable_names_are_refused(tmp_path, values):
    rim = Rim(tmp_path)
    rim.act("ControlName", **{"Label": "A", "X": 0.5, "Y": 0.5, **values})
    assert not (tmp_path / "buttons").exists()


def test_an_unknown_rim_cannot_be_named(tmp_path):
    rim = Rim(tmp_path, rim_id=0x99)
    rim.press(3)
    rim.act("ControlName", Key="3", Label="A", X=None, Y=None)
    assert rim.names() == {"3": ("", None, None)}
    assert rim.shown["CanName"] is False


def test_a_failed_save_is_shown(tmp_path):
    (tmp_path / "buttons").touch()
    rim = Rim(tmp_path)
    rim.act("ControlName", Key="3", Label="A", X=None, Y=None)
    assert (rim.shown["Failed"], rim.names()) == (True, {})


def test_the_own_file_replaces_the_shipped_one(tmp_path, monkeypatch):
    monkeypatch.setattr(controls, "SHIPPED", tmp_path / "shipped")
    ButtonNames(tmp_path / "shipped", "CSSWRS").set("1", "A", 0.1, 0.1)
    names = ButtonNames(tmp_path / "own", "CSSWRS")
    assert names.entries["1"]["label"] == "A"
    names.set("2", "B", None, None)
    assert set(ButtonNames(tmp_path / "own", "CSSWRS").entries) == {"1", "2"}


def test_shipped_names_are_usable():
    for path in controls.SHIPPED.glob("*.json"):
        assert ButtonNames(path.parent, path.stem).entries, path.name
        body = json.loads(path.read_text(encoding="utf-8"))
        assert (body["rim"], body.get("simulated", False)) == (path.stem, False)


def test_the_export_can_be_shipped(tmp_path, monkeypatch):
    out = tmp_path / "my files"
    out.mkdir()
    rim = Rim(tmp_path)
    rim.press(3, 4)
    rim.act("ControlName", Key="3", Label="PIT", X=0.25, Y=0.5)
    rim.act("ControlsExport", Folder=out.as_uri())
    rim.act("ControlsExport", Folder=out.as_uri())
    name = "rimlink-buttons-ClubSport-Steering-Wheel-RS"
    assert sorted(path.name for path in out.iterdir()) == [name + "-2.json", name + ".json"]
    assert (rim.shown["Exported"], rim.shown["ExportFolder"]) == (str(out / (name + "-2.json")), out.as_uri())
    text = (out / (name + ".json")).read_text(encoding="utf-8")
    body = json.loads(text)
    assert (body["rim"], body["module"], body["simulated"]) == ("CSSWRS", "none", True)
    assert body["unnamed"] == ["4"]
    assert str(tmp_path) not in text
    monkeypatch.setattr(controls, "SHIPPED", tmp_path / "shipped")
    (tmp_path / "shipped").mkdir()
    (tmp_path / "shipped" / "CSSWRS.json").write_text(text, encoding="utf-8")
    assert ButtonNames(tmp_path / "other", "CSSWRS").entries == {"3": {"label": "PIT", "x": 0.25, "y": 0.5}}
    rim.act("ControlName", Key="4", Label="B", X=None, Y=None)
    assert rim.shown["Exported"] == ""


def test_a_failed_export_is_shown(tmp_path):
    rim = Rim(tmp_path)
    rim.act("ControlsExport", Folder=(tmp_path / "missing").as_uri())
    assert rim.shown["ExportError"] and not rim.shown["Exported"]
    rim.act("ControlsExport", Folder="https://example.com")
    assert rim.shown["Exported"] == ""


@pytest.mark.parametrize("name, raw", [
    ("rs", 0x14), ("Formula V2", 0x0A), ("clubsport steering universal hub", 0x04)])
def test_rims_are_found_by_name(name, raw):
    assert list(rims.search(name).values()) == [raw]


def test_the_simulated_hardware_can_be_chosen(capsys):
    base = simulated(parser().parse_args(["run", "--sim", "--base", "csl-dd", "--rim", "formula v2"]))
    assert (base.base_type.name, base.rim_id) == ("CSLDD", 0x0A)
    assert simulated(parser().parse_args(["run", "--sim", "--rim", "mclaren"])) is None
    assert len(capsys.readouterr().out.splitlines()) == 2
    assert main(["run", "--rim", "rs"]) == 1
