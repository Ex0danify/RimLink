"""What a running game tells about the car, the same for every game."""
import logging
import threading
import time
from dataclasses import dataclass

LOST_AFTER = 2.0  # seconds without news until the game counts as gone
POLL_EVERY = 1 / 60
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Telemetry:
    """None means that the game does not tell."""
    game: str
    is_driving: bool = False  # False in menus, replays and while paused
    rpm: int | None = None
    max_rpm: int | None = None
    gear: str | None = None  # R, N, 1, 2 and so on
    speed: int | None = None  # km/h
    in_pits: bool | None = None
    limiter: bool | None = None


class Feed:
    """Asks every source for news and passes on what changed.

    A source has poll(), which returns a Telemetry if there is something new and None otherwise,
    and close()."""

    def __init__(self, sources, on_change, clock=time.monotonic):
        self._sources, self._on_change, self._clock = sources, on_change, clock
        self._active, self._last_news = None, 0.0
        self.current = None
        self._stopping = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._work, name="telemetry", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopping.set()
        if self._thread:
            self._thread.join(2)
        for source in self._sources:
            source.close()

    def _work(self):
        while not self._stopping.wait(POLL_EVERY):
            self.poll()

    def poll(self):
        news = {}
        for source in self._sources:  # all of them, so nothing piles up
            found = self._ask(source)
            if found:
                news[source] = found
        now = self._clock()
        if self._active and self._active not in news and now - self._last_news > LOST_AFTER:
            self._active = None
            self._use(None)
        if not self._active and news:
            self._active = next(iter(news))
        if self._active in news:
            self._last_news = now
            self._use(news[self._active])

    @staticmethod
    def _ask(source):
        try:
            return source.poll()
        except (OSError, ValueError) as error:  # one broken source must not stop the others
            log.debug("cannot read telemetry: %s", error)
            return None

    def _use(self, telemetry):
        if telemetry != self.current:
            self.current = telemetry
            self._on_change(telemetry)
