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
    state.apply(now, models.CHANGE, {"swt": 17})
    state.apply(now, models.CONTROLS, {"Controls": [{"key": "3"}], "CanName": True})
    assert (now["connected"], now["rimName"], now["canName"], now["controls"]) == (
        True, "ClubSport Steering Wheel RS", True, [{"key": "3"}])
    state.apply(now, models.DEVICE_INFO, {"IsConnected": False})
    assert (now["rimName"], now["controls"]) == ("", [])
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
    for page in PAGES.pages if catalogue == "fanatec_en.qm" else ():
        used.add(page.title)
    assert used
    assert [i for i in sorted(used) if not translator.translate("", i)] == []


def test_no_literal_text_in_qml():
    allowed = {"RimLink", "◀", "▶", "–"}
    for qml in [path for ui in UIS.values() for path in (ui / "qml").rglob("*.qml")]:
        literals = re.findall(r'\b(?:text|title|label): "([^"]*)"', qml.read_text())
        assert set(literals) <= allowed, qml.name


def test_tuning_values_reach_the_page():
    now = state.initial()
    entry = {"UserIndex": 2, "SEN": 1080, "SenMin": 90, "SenMax": 2530, "SENTickerFrequency": 90,
             "IsSENVisible": True, "NDP": 5, "IsNDPVisible": False}
    state.apply(now, models.TUNING, {"SimplifiedMode": False, "AdvancedTuningSettings": [entry]})
    state.apply(now, models.TUNING_STATUS, {"Blocked": None, "Locked": "auto", "Error": "busy"})
    assert now["settings"] == {"SEN": {"value": 1080, "low": 90, "high": 2530, "step": 90}}
    assert (now["setup"], now["readOnly"]) == (2, False)
    assert (now["tuningLocked"], now["tuningError"]) == ("auto", "busy")
    state.apply(now, models.DEVICE_INFO, {"IsConnected": False})
    assert (now["setup"], now["settings"], now["readOnly"]) == (-1, {}, True)


def test_movements_wait_while_another_window_is_in_use():
    pytest.importorskip("PySide6.QtQuick")
    from rimlink.ui import app as ui

    bridge, drawn = ui.Bridge(PAGES), []
    bridge.changed.connect(lambda: drawn.append(bridge.state["angle"]))

    def turn(angle):
        bridge.apply(models.ANGLE, json.dumps({"a": angle, "ma": 1080}))

    turn(10)
    bridge.use(False)
    turn(20)
    turn(30)
    assert drawn == [10]
    bridge.use(True)
    bridge.use(True)
    assert drawn == [10, 30]
    bridge.use(False)
    bridge.apply(models.DEVICE_INFO, json.dumps({"IsConnected": True}))  # anything else is still shown
    assert len(drawn) == 3 and bridge.state["connected"]


def test_sliders_send_on_release():
    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from rimlink.backends.fanatec import sim
    from rimlink.backends.fanatec.service.service import Service
    from rimlink.ui import app as ui

    app = QGuiApplication.instance() or QGuiApplication([])
    bridge = ui.Bridge(PAGES)
    engine = ui.load(app, bridge)
    window = engine.rootObjects()[0]
    service = Service(lambda topic, body: bridge.apply(topic, json.dumps(body)), lambda *_: None)
    device = sim.SimTransport(sim.SimBase())
    service.device_added("sim", device)
    device.push(device.base.tuning_report())
    while report := device.read(0):
        service.report("sim", report)
    sent = []
    bridge._publish = lambda _topic, body: sent.append(body)
    bridge.open(1)
    QTest.qWait(50)

    def children(item):
        for child in item.childItems():
            yield child
            yield from children(child)

    rows = {row.property("modelData"): row for row in children(window.contentItem())
            if row.metaObject().indexOfProperty("hasTop") >= 0}
    assert rows["FFB"].property("shown") == 67 and not rows["DRI"].isVisible()

    def drag(name, to):
        before = len(sent)
        slider = next(c for c in rows[name].childItems() if c.metaObject().indexOfProperty("snapMode") >= 0)
        def at(x):
            point = slider.mapToScene(QPointF(x, slider.height() / 2))
            return QPoint(int(point.x()), int(point.y()))
        start = slider.property("visualPosition") * (slider.width() - 18) + 9
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, at(start))
        for share in (0.5, 1):
            QTest.mouseMove(window, at(start + (to * slider.width() - start) * share))
        assert len(sent) == before
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, at(to * slider.width()))

    assert sent.pop(0)["Message"] == "wheelbase"
    drag("FFB", 0)
    drag("SEN", 1)
    assert [json.loads(body["Message"]) for body in sent] == [{"UserIndex": 2, "FFB": 0},
                                                              {"UserIndex": 2, "SEN": 2530}]
    assert rows["FFB"].property("shown") == 67  # the base has not confirmed it
    del engine


@pytest.fixture
def led_page(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication

    from rimlink.backends.fanatec import sim
    from rimlink.backends.fanatec.service.service import Service
    from rimlink.ui import app as ui

    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, text: messages.append(text))
    app = QGuiApplication.instance() or QGuiApplication([])
    engines = []

    def show(rim_id):
        bridge = ui.Bridge(PAGES)
        engine = ui.load(app, bridge)
        engines.append(engine)
        service = Service(lambda topic, body: bridge.apply(topic, json.dumps(body)),
                          lambda *_: None, tmp_path)
        device = sim.SimTransport(sim.SimBase(rim_id=rim_id))
        service.device_added("sim", device)
        while report := device.read(0):
            service.report("sim", report)
        bridge._publish = lambda _topic, body: service.message(json.dumps(body))
        bridge.open([page.title for page in PAGES.pages].index("revLeds"))
        app.processEvents()
        return bridge, engine.rootObjects()[0]

    yield show
    engines.clear()
    qInstallMessageHandler(previous)
    assert [m for m in messages if ".qml" in m or "QString::arg" in m] == []


def led_values(bridge, gear="standard", mode="percent"):
    return bridge.state["leds"]["settings"]["gears"][gear][mode]


def visible_items(item):
    for child in item.childItems():
        if child.isVisible():
            yield child
            yield from visible_items(child)


@pytest.mark.parametrize("rim_id, sliders", [(0x14, 9), (0x1C, 9), (0x10, 3), (0x07, 3), (0x09, 0)])
def test_the_led_page_fits_the_wheel(led_page, rim_id, sliders):
    bridge, window = led_page(rim_id)
    names = [item.objectName() for item in visible_items(window.contentItem())]
    assert len([name for name in names if name.startswith("threshold")]) == sliders
    assert ("fakeRevs" in names) == (sliders > 0)
    assert (bridge.state["leds"]["blocked"] == "") == (rim_id == 0x14)


def test_dragging_a_threshold_and_the_fake_revs(led_page):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    bridge, window = led_page(0x14)
    QTest.qWait(50)

    def find(name):
        return next(item for item in visible_items(window.contentItem()) if item.objectName() == name)

    def at(item, x, y):
        point = item.mapToScene(QPointF(x, y))
        return QPoint(int(point.x()), int(point.y()))

    slider = find("threshold0")
    middle = slider.width() / 2
    start = slider.property("visualPosition") * (slider.height() - 10) + 5
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, at(slider, middle, start))
    for y in (start + 20, start + 60, slider.height() - 1):
        QTest.mouseMove(window, at(slider, middle, y))
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, at(slider, middle, slider.height() - 1))
    assert led_values(bridge)["thresholds"][0] < 5

    revs = next(item for item in visible_items(find("fakeRevs"))
                if item.metaObject().indexOfProperty("snapMode") >= 0)
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, at(revs, 9, revs.height() / 2))
    for share in (0.2, 0.5):
        QTest.mouseMove(window, at(revs, revs.width() * share, revs.height() / 2))
    assert bridge.state["leds"]["shown"] == [4, 0, 0, 0, 0, 0, 0, 0, 0]  # already while dragging
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, at(revs, revs.width() / 2, revs.height() / 2))
    bridge.open(0)
    assert not any(bridge.state["leds"]["shown"])


def test_typing_a_threshold_and_picking_a_colour(led_page):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    bridge, window = led_page(0x1C)
    window.setHeight(1000)
    QTest.qWait(50)

    def click(item):
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(point.x()), int(point.y())))
        QTest.qWait(50)

    def items():
        return list(visible_items(window.contentItem().parentItem() or window.contentItem()))

    box = next(item for item in items() if item.objectName() == "box0")
    click(box)
    box.setProperty("text", "")
    QTest.keyClick(window, Qt.Key_2)
    QTest.keyClick(window, Qt.Key_9)
    QTest.keyClick(window, Qt.Key_Return)
    assert led_values(bridge)["thresholds"][0] == 29

    before = items()
    click(next(item for item in before if item.objectName() == "flash8"))
    offered = [item for item in items() if item not in before
               and item.objectName().startswith("colour")]
    assert len(offered) == 14
    assert all(item.mapToScene(QPointF(item.width(), 0)).x() <= window.width() for item in offered)
    click(offered[2])
    assert bridge.state["leds"]["settings"]["flashColours"] == [1] * 8 + [2]


def test_switching_modes_gears_and_tabs(led_page):
    from PySide6.QtCore import QMetaObject
    from PySide6.QtTest import QTest

    bridge, window = led_page(0x14)

    def shown():
        return {item.objectName(): item for item in visible_items(window.contentItem()) if item.objectName()}

    def press(name):
        QMetaObject.invokeMethod(shown()[name], "click")
        QTest.qWait(20)

    def numbers():
        found = shown()
        return [(round(found["threshold%d" % i].property("value")), int(found["box%d" % i].property("text")))
                for i in (0, 8)]

    for _ in range(2):
        press("rpmMode")
        assert numbers() == [(6500, 6500), (8100, 8100)]
        assert shown()["flashFrom"].property("shown") == 8200 and "rpmRange" in shown()
        press("percentMode")
        assert numbers() == [(80, 80), (96, 96)]
        assert shown()["flashFrom"].property("shown") == 99 and "rpmRange" not in shown()

    assert "gear3" not in shown()
    press("perGear")
    press("gear3")
    assert bridge.state["leds"]["gear"] == "3"
    slider = shown()["threshold0"]
    slider.setProperty("value", 40)
    QMetaObject.invokeMethod(slider, "submit")
    assert (led_values(bridge, "3")["thresholds"][0], led_values(bridge)["thresholds"][0]) == (40, 80)
    press("gear4")
    assert numbers()[0] == (80, 80)
    press("gear3")
    assert numbers()[0] == (40, 40)

    press("pitTab")
    assert "threshold0" not in shown() and "pitLane0" in shown()
    press("pitLane2")
    assert bridge.state["leds"]["settings"]["pitLaneColours"] == [4, 4, 4, 0, 0, 0, 0, 3, 3]
    press("inPits")
    assert bridge.state["leds"]["shown"] == [4, 4, 4, 0, 0, 0, 0, 3, 3]


def test_the_rpm_range_never_gets_empty(led_page):
    from PySide6.QtCore import QMetaObject
    from PySide6.QtQml import QQmlProperty
    from PySide6.QtTest import QTest

    bridge, window = led_page(0x14)
    bridge.act("RevLedsChange", {"Name": "inRpm", "Value": 1})
    QTest.qWait(20)
    slider = next(item for item in visible_items(window.contentItem()) if item.objectName() == "rpmRange")
    for low, high, expected in ((5000, 9000, (5000, 9000)), (12000, 12000, (12000, 12500)),
                                (2000, 3000, (2000, 3000)), (20000, 20000, (19500, 20000))):
        for name, value in (("second.value", high), ("first.value", low), ("second.value", high)):
            assert QQmlProperty.write(slider, name, value)
        QMetaObject.invokeMethod(slider, "submit")
        settings = bridge.state["leds"]["settings"]
        assert (settings["rpmLow"], settings["rpmHigh"]) == expected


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
        named = {"key": "3", "kind": "button", "on": True, "seen": True, "label": "B", "x": 0.4, "y": 0.4}
        plain = {**named, "key": "up", "kind": "dpadUp", "label": "", "x": None, "y": None}
        for index in range(1, len(PAGES.pages)):
            bridge.open(index)
            for controls in ([named, plain], [plain]):
                body = {"Controls": controls, "CanName": True, "Joystick": True}
                bridge.apply(models.CONTROLS, json.dumps(body))
                app.processEvents()
        assert bridge.state["joystick"] == ["205"]
        del engine
    finally:
        qInstallMessageHandler(previous)
    # "QString::arg" shows up when a text has no translation to put the value into
    assert [m for m in messages if ".qml" in m or "QString::arg" in m] == []
