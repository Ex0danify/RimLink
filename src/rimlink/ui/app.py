"""Starts the window and feeds it from MQTT."""
import json
import os
import signal
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QTimer, QTranslator, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from ..core.bus import Bus
from .updater import Updater

HERE = Path(__file__).parent
RESTART = -1  # what run returns if RimLink should start again


class Bridge(QObject):
    changed = Signal()
    opened = Signal()
    checked = Signal()
    streamed = Signal("QVariantMap")
    received = Signal(str, str)  # crosses from the MQTT thread to Qt's

    def __init__(self, pages, start_error=""):
        super().__init__()
        self.pages = pages
        self._start_error = start_error
        self._look, self._checks = next((page.checks for page in pages.pages if page.checks), None), {}
        self._state = pages.initial()
        self.bus = None
        self._current = 0
        self._in_use, self._is_outdated = True, False
        self._updater = Updater(self)
        self.received.connect(self.apply)
        self.check()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    @Property("QVariantMap", notify=checked)
    def checks(self):
        return self._checks

    @Property(QObject, constant=True)
    def updater(self):
        return self._updater

    @Slot()
    def check(self):
        found = self._look(self._start_error) if self._look else {}
        if found != self._checks:
            self._checks = found
            self.checked.emit()

    @Slot()
    def openChecks(self):
        self.open(next(index for index, page in enumerate(self.pages.pages) if page.checks))

    def open_checks_if_needed(self):
        if not self._checks.get("ready", True):
            self.openChecks()

    @Property("QStringList", constant=True)
    def titles(self):
        return [page.title for page in self.pages.pages]

    @Property(int, notify=opened)
    def current(self):
        return self._current

    @Property(QUrl, notify=opened)
    def page(self):
        return QUrl.fromLocalFile(str(self.pages.pages[self._current].source))

    @Slot(int)
    def open(self, index):
        if index != self._current:
            self._current = index
            self.opened.emit()
            self._publish(*self.pages.pages[index].opened)

    @Property(bool, notify=opened)
    def needsDevice(self):
        return self.pages.pages[self._current].needs_device

    @Slot(str, "QVariantMap")
    def act(self, name, values):
        self._publish(*self.pages.action(name, values))

    def _publish(self, topic, body):
        if self.bus:
            self.bus.publish(topic, body)

    @Slot(str, str)
    def apply(self, topic, payload):
        try:
            body = json.loads(payload)
        except ValueError:
            return
        if topic in self.pages.streams:
            self.streamed.emit(body)
            return
        was_online = self._state["serviceOnline"]
        fresh = dict(self._state)
        self.pages.apply(fresh, topic, body)
        if fresh != self._state:
            self._state = fresh
            if self._in_use or topic not in self.pages.moving:
                self._show()
            else:
                self._is_outdated = True
        if fresh["serviceOnline"] and not was_online and topic == self.pages.health:
            self.request()  # the service came up after us

    def _show(self):
        self._is_outdated = False
        self.changed.emit()

    def use(self, in_use):
        """Drawing every movement behind a game would only cost the game some speed."""
        self._in_use = in_use
        if in_use and self._is_outdated:
            self._show()

    @Slot()
    def request(self):
        """Asks for everything the pages show."""
        for topic, body in (*self.pages.requests, self.pages.pages[self._current].opened):
            self._publish(topic, body)


def load(app, bridge):
    """Returns the engine with the window loaded."""
    for catalogue in (HERE / "i18n" / "rimlink_en.qm", bridge.pages.catalogue):
        translator = QTranslator(app)
        if not translator.load(str(catalogue)):
            raise RuntimeError("translation catalogue missing")
        app.installTranslator(translator)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(HERE / "qml"))  # where RimLink.Controls is
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(str(HERE / "qml" / "Main.qml"))
    if not engine.rootObjects():
        raise RuntimeError("cannot load the window")
    return engine


def run(port, pages, start_error="", simulated=False):
    """With a start_error there is no service to connect to."""
    # Qt from pip has no KDE theme, but the desktop portal opens the file dialog of any desktop
    os.environ.setdefault("QT_QPA_PLATFORMTHEME", "xdgdesktopportal")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("RimLink")
    app.setDesktopFileName("io.github.ex0danify.RimLink")
    app.setWindowIcon(QIcon(str(HERE / "icon.svg")))
    QQuickStyle.setStyle("Basic")
    bridge = Bridge(pages, start_error)
    if start_error or not simulated:
        bridge.open_checks_if_needed()
    engine = load(app, bridge)
    app.applicationStateChanged.connect(lambda now: bridge.use(now == Qt.ApplicationState.ApplicationActive))
    bridge.updater.restart.connect(lambda: app.exit(RESTART))
    bridge.updater.check()
    topics = (*pages.topics, *pages.streams)
    if not start_error:
        bridge.bus = Bus("sub_client", topics, bridge.received.emit, bridge.request, port)
        bridge.bus.start()
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    wake = QTimer()  # gives Python a chance to see Ctrl+C
    wake.start(200)
    wake.timeout.connect(lambda: None)
    try:
        return app.exec()
    finally:
        bridge.updater.wait()
        if bridge.bus:
            bridge.bus.stop()
        del engine
