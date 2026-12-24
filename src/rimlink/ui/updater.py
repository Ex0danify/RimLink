"""Looks for updates and installs them while the window shows the progress."""
import threading

from PySide6.QtCore import Property, QObject, QProcess, Signal, Slot

from ..core import update
from ..core.paths import installed_commit

FINISH_WITHIN = 5 * 60 * 1000  # milliseconds


class Updater(QObject):
    """The state is hidden, idle, checking, current, available, unpublished, unreachable, updating, failed
    or done."""

    changed = Signal()
    restart = Signal()
    _found = Signal(str)  # crosses from the thread that asks GitHub

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "idle" if update.script() else "hidden"
        self._step, self._output, self._process = "", "", None
        self._found.connect(self._set)

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(str, notify=changed)
    def step(self):
        return self._step

    @Property(str, notify=changed)
    def output(self):
        return self._output

    @Property(bool, notify=changed)
    def isBusy(self):
        return self._state == "updating"

    @Property(bool, notify=changed)
    def locksPages(self):
        """The files of the pages are being replaced, or are newer than the running program."""
        return self._state in ("updating", "done")

    @Slot(str)
    def _set(self, state):
        self._state = state
        self.changed.emit()

    @Slot()
    def check(self):
        if self._state in ("hidden", "checking", "updating", "done"):
            return
        self._set("checking")
        threading.Thread(target=self._look, args=(installed_commit(),), name="update check",
                         daemon=True).start()

    def _look(self, installed):
        try:
            state = update.look(installed)
        except (OSError, ValueError):
            state = "unreachable"
        try:
            self._found.emit(state)
        except RuntimeError:  # the window was closed in the meantime
            pass

    @Slot()
    def install(self):
        script = update.script()
        if self._state not in ("available", "failed") or not script:
            return
        self._step = self._output = ""
        process = self._process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())  # nobody could answer a question
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._failed_to_start)
        self._set("updating")
        process.start("bash", [str(script), "--update"])

    def _read(self):
        self._output += bytes(self._process.readAllStandardOutput()).decode("utf-8", "replace")
        lines = self._output.split("\n")[:-1]  # the last one may not be complete
        self._step = next((line.strip() for line in reversed(lines) if line.strip()), "")
        self.changed.emit()

    def _finished(self, code, status):
        self._read()
        self._output = self._output.strip()
        self._set("done" if status == QProcess.ExitStatus.NormalExit and code == 0 else "failed")

    def _failed_to_start(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._output = self._process.errorString()
            self._set("failed")

    def wait(self):
        """Lets a running update finish, half an update would not start any more."""
        if self.isBusy:
            self._process.waitForFinished(FINISH_WITHIN)
