"""Reads and changes the tuning menu, one command at a time.

Each command waits for a matching report and is never repeated."""
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from ..protocol import tuning
from ..protocol.devices import BaseType

ANSWER_TIME = 0.25  # seconds
CAPTURED = {BaseType.CSDDPLUS}  # needs no confirmation by the user


@dataclass
class Read:
    pass


@dataclass
class Change:
    slot: int
    values: dict


@dataclass
class Restore:
    slot: int


@dataclass
class SwitchMode:
    standard: bool


@dataclass
class SelectSetup:
    setup: int


@dataclass
class Exchange:
    accepts: Callable[[bytes], bool]
    deadline: float
    selects: bool  # switches the mode or the setup
    asked: bool = False


class TuningMenu:
    def __init__(self, send, writable, clock=time.monotonic):
        self._send, self._clock = send, clock
        self.writable = writable
        self.menu = None
        self.report = None
        self.backups = None
        self.base_type = None
        self.error = None
        self._jobs = deque()
        self._exchange = None

    def identify(self, menu, base_type, backups):
        self.menu, self.base_type, self.backups = menu, base_type, backups

    @property
    def is_captured(self):
        return self.base_type in CAPTURED

    @property
    def is_busy(self):
        return self._exchange is not None or bool(self._jobs)

    @property
    def blocked(self):
        """Why nothing can be changed at all, or None."""
        if not self.writable:
            return "noAccess"
        if self.base_type is None or self.report is None:
            return "noValues"
        if self.menu is None:
            return "unsupported"
        if self.menu.compatibility:
            return "compatibility"
        if not self.is_captured and not self.backups.is_allowed:
            return "unconfirmed"
        return None

    @property
    def locked(self):
        """Why the values cannot be changed, or None."""
        if self.blocked:
            return self.blocked
        if tuning.is_standard(self.report):
            return "standard"
        if tuning.setup_of(self.report, self.menu) == 0:
            return "auto"
        return None

    @property
    def backup(self):
        if self.locked:
            return None
        return self.backups.find(tuning.slot_of(self.report), self.menu)

    def read(self):
        if self.writable and not self.is_busy:
            self._add(Read())

    def change(self, values, setup=None):
        """`setup` is the one the user was looking at."""
        if self.locked:
            return
        self.error = None
        if setup is not None and setup != tuning.setup_of(self.report, self.menu):
            self.error = "setupChanged"
            return
        if self._is_selecting():
            self.error = "busy"
            return
        shown = self.menu.names(standard=False)
        values = {name: value for name, value in values.items() if name in shown}
        if not values:
            return
        last = self._jobs[-1] if self._jobs else None
        if isinstance(last, Change):
            last.values.update(values)
        else:
            self._add(Change(tuning.slot_of(self.report), values))

    def allow(self):
        try:
            self.backups.allow()
        except OSError:
            self.error = "backupFailed"

    def restore(self):
        if self.locked or self.is_busy:
            return
        self.error = None
        self._add(Restore(tuning.slot_of(self.report)))

    def select(self, setup=None, standard=None):
        if self.blocked:
            return
        self.error = None
        self._jobs = deque(job for job in self._jobs if isinstance(job, (Change, Restore)))
        if standard is not None and (standard != tuning.is_standard(self.report) or self._is_selecting()):
            # the command only toggles, so read the current mode first
            self._jobs += Read(), SwitchMode(standard)
        if setup is not None:
            self._jobs.append(SelectSetup(setup))
        self._next()

    def feed(self, report):
        self.report = report
        exchange = self._exchange
        if exchange:
            if exchange.accepts(report):
                self._exchange = None
            elif exchange.asked:
                self._fail("refused")
            else:  # may be older than our command
                self._ask()
        self._next()

    def tick(self):
        if self._exchange and self._clock() >= self._exchange.deadline:
            if self._exchange.asked:
                self._fail("noReply")
            else:
                self._ask()

    def send_failed(self):
        self._fail("writeFailed")

    def _is_selecting(self):
        return (self._exchange is not None and self._exchange.selects
                or any(isinstance(job, (SwitchMode, SelectSetup)) for job in self._jobs))

    def _add(self, job):
        self._jobs.append(job)
        self._next()

    def _fail(self, error):
        self.error = error
        self._exchange = None
        self._jobs.clear()

    def _ask(self):
        self._exchange.asked = True
        self._exchange.deadline = self._clock() + ANSWER_TIME
        self._send(tuning.REQUEST)

    def _expect(self, command, accepts, selects=False):
        self._exchange = Exchange(accepts, self._clock() + ANSWER_TIME, selects)
        self._send(command)

    def _next(self):
        while self._jobs and not self._exchange:
            job = self._jobs.popleft()
            if isinstance(job, Read):
                self._expect(tuning.REQUEST, lambda report: True)
                self._exchange.asked = True
            elif isinstance(job, SwitchMode):
                self._switch_mode(job.standard)
            elif isinstance(job, SelectSetup):
                self._select_setup(job.setup)
            elif self.locked or job.slot != tuning.slot_of(self.report):
                self._fail("setupChanged")
            elif isinstance(job, Change):
                self._store(tuning.changed(self.report, job.values, self.menu))
            elif saved := self.backup:
                self._store(saved)

    def _switch_mode(self, standard):
        if tuning.is_standard(self.report) != standard:
            self._expect(tuning.TOGGLE_MODE, lambda report: tuning.is_standard(report) == standard, True)

    def _select_setup(self, setup):
        highest = 1 if tuning.is_standard(self.report) else tuning.SETUPS
        slot = setup + self.menu.auto_setup
        if 1 <= slot and setup <= highest and slot != tuning.slot_of(self.report):
            self._expect(tuning.select(slot), lambda report: tuning.slot_of(report) == slot, True)

    def _store(self, wanted):
        if wanted == self.report:  # the base would not answer
            return
        try:
            self.backups.keep(self.report)
        except OSError:
            self._fail("backupFailed")
            return
        command = tuning.write(wanted)
        self._expect(command, lambda report: tuning.confirms(command, report))
