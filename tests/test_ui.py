import json
import os
import re
from pathlib import Path

import pytest

import rimlink
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.ui import PAGES, state

PACKAGE = Path(rimlink.__file__).parent
UIS = {"rimlink_en.qm": PACKAGE / "ui", "fanatec_en.qm": Path(state.__file__).parent}


def test_state_follows_the_messages():
    now = state.initial()
    state.apply(now, models.DEVICE_INFO, {"IsConnected": True, "Name": "DD+ Wheel Base"})
    state.apply(now, models.CHANGE, {"suv": True, "swt": 17})
    state.apply(now, models.BUTTONS, {"Buttons": [{"buttonIndex": 3}]})
    assert (now["connected"], now["rimName"], now["suv"], now["lit"]) == (
        True, "ClubSport Steering Wheel RS", True, [3])
    state.apply(now, models.DEVICE_INFO, {"IsConnected": False})
    assert (now["rimName"], now["lit"]) == ("", [])
    state.apply(now, models.HEALTH, {"Status": "offline"})
    assert now == state.initial()


def test_the_demo_turns_what_the_rim_has_and_reaches_full_lock():
    from rimlink.backends.fanatec import sim

    def play(rim_id):
        base, seen, steering = sim.SimBase(rim_id=rim_id), set(), []
        for step in range(400):
            base.demo(step)
            seen |= base.pressed
            steering.append(base.axes[0x30])
        return seen, min(steering), max(steering)

    seen, low, high = play(0x14)  # ClubSport RS, one rotary dial
    assert set(sim.DIAL_BUTTONS) <= seen
    assert not set(sim.ROTARY_BUTTONS) & seen
    assert (low, high) == (0, 0xFFFF)
    assert set(sim.ROTARY_BUTTONS) <= play(0x1C)[0]  # Formula V3 has switches


def test_only_rotaries_the_rim_has_are_shown():
    now = state.initial()
    state.apply(now, models.PARTS, {"Rim": 17, "Dial": True, "Switches": False})
    assert (now["hasDial"], now["rotaries"]) == (True, [])
    state.apply(now, models.MPS, {"r2lv": True, "r3lv": False})
    assert now["rotaries"] == [2]
    state.apply(now, models.PARTS, {"Rim": 24, "Dial": True, "Switches": True})
    assert now["rotaries"] == [1, 2, 3]


@pytest.mark.parametrize("part", ["core", "ui"])
def test_shared_code_does_not_import_a_backend(part):
    for source in (PACKAGE / part).rglob("*.py"):
        assert not re.search(r"^\s*(from|import) .*backends", source.read_text(), re.M), source


@pytest.mark.parametrize("catalogue", UIS)
def test_every_id_is_in_the_compiled_catalogue(catalogue):
    core = pytest.importorskip("PySide6.QtCore")
    used = set()
    for qml in (UIS[catalogue] / "qml").rglob("*.qml"):
        used.update(re.findall(r'qsTrId\("(\w+)"\)', qml.read_text()))
    translator = core.QTranslator()
    assert translator.load(str(UIS[catalogue] / "i18n" / catalogue))
    assert used
    assert [i for i in sorted(used) if not translator.translate("", i)] == []


def test_no_literal_text_in_qml():
    allowed = {"RimLink", "◀", "▶", "–"}
    for qml in [path for ui in UIS.values() for path in (ui / "qml").rglob("*.qml")]:
        literals = re.findall(r'\b(?:text|title|label): "([^"]*)"', qml.read_text())
        assert set(literals) <= allowed, qml.name


def test_window_loads_without_warnings():
    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication

    from rimlink.ui import app as ui

    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, text: messages.append(text))
    try:
        app = QGuiApplication.instance() or QGuiApplication([])
        bridge = ui.Bridge(PAGES)
        engine = ui.load(app, bridge)
        info = {"IsConnected": True, "Name": "DD+ Wheel Base", "WheelBaseFirmwareVersion": "2.12.3.2"}
        bridge.apply(models.DEVICE_INFO, json.dumps(info))
        bridge.apply(models.JOYSTICK, json.dumps({"001": False, "205": True}))
        bridge.apply(models.ANGLE, json.dumps({"a": -90, "ma": 540}))
        app.processEvents()
        assert bridge.state["joystick"] == ["205"]
        del engine
    finally:
        qInstallMessageHandler(previous)
    # "QString::arg" shows up when a text has no translation to put the value into
    assert [m for m in messages if ".qml" in m or "QString::arg" in m] == []
