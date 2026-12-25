"""The rev LED settings of a steering wheel, and trying them out."""
import json
import os
import time
from pathlib import Path

from ..protocol import leds

RANGES = {"enabled": 1, "brightness": 100, "flash": 1, "flashFrom": 100, "flashInterval": 1000}
THRESHOLDS = (80, 82, 84, 86, 88, 90, 92, 94, 96)
TEST_STEP, TEST_HOLD = 0.07, 0.7  # seconds


def defaults(layout):
    every = leds.COUNT // layout.steps
    return {"enabled": 1, "brightness": 100, "thresholds": list(THRESHOLDS[::every]),
            "colours": list(layout.fixed_colours), "flash": 1, "flashFrom": 99, "flashInterval": 200,
            "flashColours": [leds.RED] * layout.lamps if layout.choices else list(layout.fixed_colours)}


def _number(value, highest):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= highest:
        raise ValueError("not a number up to %d" % highest)
    return value


def _colour(layout, index, value):
    if layout.choices:
        return _number(value, layout.choices)
    return layout.fixed_colours[index] if value else 0


def changed(layout, settings, name, value, light=None):
    """Returns new settings or raises ValueError. `light` is needed for the lists."""
    if name in RANGES:
        return {**settings, name: _number(value, RANGES[name])}
    if name not in ("thresholds", "colours", "flashColours"):
        raise ValueError("unknown setting")
    values = list(settings[name])
    index = _number(light, len(values) - 1)
    values[index] = _number(value, 100) if name == "thresholds" else _colour(layout, index, value)
    return {**settings, name: values}


def colours_at(layout, settings, revs, now):
    """The colour of each light when the engine runs at `revs` percent."""
    if not settings["enabled"]:
        return [0] * layout.lamps
    if settings["flash"] and revs > settings["flashFrom"]:
        interval = settings["flashInterval"]
        is_lit = not interval or now * 1000 % interval <= interval / 2
        return list(settings["flashColours"]) if is_lit else [0] * layout.lamps
    steps = [colour if revs > threshold else 0
             for colour, threshold in zip(settings["colours"], settings["thresholds"], strict=True)]
    return _on_lamps(layout, steps)


def _on_lamps(layout, steps):
    if layout.lamps == 1:  # the highest stage wins
        return [next((colour for colour in reversed(steps) if colour), 0)]
    return steps


class LedStore:
    """The settings of one steering wheel on disk."""

    def __init__(self, folder, code, layout, virtual=False):
        self.path = Path(folder) / ("%s%s.json" % ("virtual-" if virtual else "", code))
        self.layout = layout
        self.settings, self.is_allowed = defaults(layout), False
        self._load()

    def _load(self):
        try:
            body = json.loads(self.path.read_text(encoding="utf-8"))
            self.is_allowed = body.get("allowed") is True
            settings = self.settings
            for name, value in body["settings"].items():
                if isinstance(value, list):
                    for light, one in enumerate(value):
                        settings = changed(self.layout, settings, name, one, light)
                else:
                    settings = changed(self.layout, settings, name, value)
            self.settings = settings
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def save(self, settings=None, allowed=None):
        """Raises OSError and changes nothing if the file cannot be written."""
        settings = self.settings if settings is None else settings
        allowed = self.is_allowed if allowed is None else allowed
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps({"allowed": allowed, "settings": settings}, indent=2), encoding="utf-8")
        os.replace(fresh, self.path)
        self.settings, self.is_allowed = settings, allowed


class RevLeds:
    """Lights the wheel only while somebody tries the settings, so games keep control otherwise."""

    def __init__(self, send, writable, clock=time.monotonic):
        self._send, self._clock = send, clock
        self.writable = writable
        self.layout = self.store = None
        self.error = None
        self.revs = 0
        self._test_start = None
        self._sent = None  # the last report, None if the lights are not ours

    @property
    def shown(self):
        if not self.layout:
            return []
        if self._test_start is not None:
            return self._test_colours()
        if not self.revs:
            return [0] * self.layout.lamps
        return colours_at(self.layout, self.store.settings, self.revs, self._clock())

    @property
    def is_testing(self):
        return self._test_start is not None

    @property
    def blocked(self):
        """Why the lights cannot be tried, or None."""
        if not self.layout:
            return "noLeds"
        if not self.writable:
            return "noAccess"
        if not self.layout.is_tested and not self.store.is_allowed:
            return "untested"
        return None

    def fit(self, layout, store):
        """Another steering wheel was put on."""
        self.layout, self.store = layout, store
        self.error, self.revs, self._test_start, self._sent = None, 0, None, None

    def change(self, name, value, light=None):
        if self.layout:
            self._save(settings=changed(self.layout, self.store.settings, name, value, light))

    def reset(self):
        if self.layout:
            self._save(settings=defaults(self.layout))

    def allow(self):
        if self.blocked == "untested":
            self._save(allowed=True)

    def _save(self, **values):
        try:
            self.store.save(**values)
            self.error = None
        except OSError:
            self.error = "saveFailed"
        self.tick()

    def try_revs(self, revs):
        if self.blocked:
            return
        self.revs, self.error = _number(revs, 100), None
        self.tick()

    def test(self):
        if not self.blocked:
            self._test_start, self.error = self._clock(), None
            self.tick()

    def stop(self):
        self.revs, self._test_start = 0, None
        self.tick()

    def send_failed(self):
        self.revs, self._test_start, self._sent = 0, None, None
        self.error = "writeFailed"

    def tick(self):
        if self.blocked:
            return
        if self.is_testing and self._test_steps() < 0:
            self._test_start = None
        is_trying = self.revs > 0 or self.is_testing
        if not is_trying and self._sent is None:
            return
        report = leds.command(self.layout, self.shown, self.store.settings["brightness"])
        if report != self._sent:
            self._send(report)
        self._sent = report if is_trying else None

    def _test_steps(self):
        """How many steps the test lights right now, below 0 once it is over."""
        steps, hold = self.layout.steps, round(TEST_HOLD / TEST_STEP)
        passed = int((self._clock() - self._test_start) / TEST_STEP)
        return min(steps, passed + 1) if passed < steps + hold else 2 * steps + hold - 1 - passed

    def _test_colours(self):
        lit = max(0, self._test_steps())
        return _on_lamps(self.layout, [colour if step < lit else 0
                                       for step, colour in enumerate(self.layout.fixed_colours)])
