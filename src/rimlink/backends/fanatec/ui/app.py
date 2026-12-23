"""Starts the window and feeds it from MQTT."""
import json
import signal
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QTranslator, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from ....core.bus import Bus
from ..service import models
from . import state

HERE = Path(__file__).parent
TOPICS = (models.HEALTH, models.ACCESS, models.DEVICE_INFO, models.ANGLE, models.BUTTONS, models.JOYSTICK,
          models.CHANGE, models.MPS, models.PARTS)


class Bridge(QObject):
    changed = Signal()
    received = Signal(str, str)  # crosses from the MQTT thread to Qt's

    def __init__(self):
        super().__init__()
        self._state = state.initial()
        self.bus = None
        self.received.connect(self.apply)

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    @Slot(str, str)
    def apply(self, topic, payload):
        try:
            body = json.loads(payload)
        except ValueError:
            return
        was_online = self._state["serviceOnline"]
        fresh = dict(self._state)
        state.apply(fresh, topic, body)
        if fresh != self._state:
            self._state = fresh
            self.changed.emit()
        if fresh["serviceOnline"] and not was_online and topic == models.HEALTH:
            self.request()  # the service came up after us

    @Slot()
    def request(self):
        """Asks for everything the page shows."""
        if self.bus:
            for action, message in (("LoadDeviceList", "Refresh"), ("SetPageContext", "home")):
                self.bus.publish(models.IN_TOPIC, {"Action": action, "Message": message})


def load(app, bridge):
    """Returns the engine with the window loaded."""
    translator = QTranslator(app)
    if not translator.load(str(HERE / "i18n" / "rimlink_en.qm")):
        raise RuntimeError("translation catalogue missing")
    app.installTranslator(translator)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(str(HERE / "qml" / "Main.qml"))
    if not engine.rootObjects():
        raise RuntimeError("cannot load the window")
    return engine


def run(port):
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("RimLink")
    app.setDesktopFileName("rimlink")
    app.setWindowIcon(QIcon(str(HERE / "icon.svg")))
    QQuickStyle.setStyle("Basic")
    bridge = Bridge()
    engine = load(app, bridge)
    bridge.bus = Bus("sub_client", TOPICS, bridge.received.emit, bridge.request, port)
    bridge.bus.start()
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    wake = QTimer()  # gives Python a chance to see Ctrl+C
    wake.start(200)
    wake.timeout.connect(lambda: None)
    try:
        return app.exec()
    finally:
        bridge.bus.stop()
        del engine
