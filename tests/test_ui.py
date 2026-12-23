import json
import os
import re
from pathlib import Path

import pytest

from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.ui import state

UI = Path(state.__file__).parent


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


def test_the_demo_moves_every_encoder():
    from rimlink.backends.fanatec import sim

    base, seen = sim.SimBase(), set()
    for step in range(200):
        base.demo(step)
        seen |= base.pressed
    assert set(sim.ENCODER_BUTTONS) <= seen


def test_every_id_is_in_the_compiled_catalogue():
    core = pytest.importorskip("PySide6.QtCore")
    used = set()
    for qml in (UI / "qml").glob("*.qml"):
        used.update(re.findall(r'qsTrId\("(\w+)"\)', qml.read_text()))
    translator = core.QTranslator()
    assert translator.load(str(UI / "i18n" / "rimlink_en.qm"))
    assert used
    assert [i for i in sorted(used) if not translator.translate("", i)] == []


def test_no_literal_text_in_qml():
    allowed = {"RimLink", "◀", "▶", "–"}
    for qml in (UI / "qml").glob("*.qml"):
        literals = re.findall(r'\b(?:text|title|label): "([^"]*)"', qml.read_text())
        assert set(literals) <= allowed, qml.name


def test_window_loads_without_warnings():
    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication

    from rimlink.backends.fanatec.ui import app as ui

    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, text: messages.append(text))
    try:
        app = QGuiApplication.instance() or QGuiApplication([])
        bridge = ui.Bridge()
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
