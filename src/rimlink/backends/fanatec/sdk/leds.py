"""The rev LED settings of a steering wheel, and trying them out."""
import json
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path

from ..protocol import leds

MAX_RPM = 20000
INTERVALS = (0, 125, 200, 250, 333, 375, 500, 625, 666, 750, 875, 1000)  # ms, 0 does not blink
SWITCHES = ("enabled", "live", "flash", "inRpm", "perGear", "pitLane", "pitLimiter")
PATTERNS = ("flashColours", "pitLaneColours", "pitLimiterColours")
STANDARD = "standard"  # used for every gear without settings of its own
GEARS = ("R", "N", "1", "2", "3", "4", "5", "6", "7", "8")
PERCENT, RPM = "percent", "rpm"
HIGHEST = {PERCENT: 100, RPM: MAX_RPM}
THRESHOLDS = {PERCENT: (80, 82, 84, 86, 88, 90, 92, 94, 96),
              RPM: (6500, 6700, 6900, 7100, 7300, 7500, 7700, 7900, 8100)}
FLASH_FROM = {PERCENT: 99, RPM: 8200}
TEST_STEP, TEST_HOLD = 0.07, 0.7  # seconds


@dataclass(frozen=True)
class Driving:
    """What the car does. The revs are in the unit the settings use."""
    revs: int = 0
    gear: str = "N"
    in_pits: bool = False
    limiter: bool = False

    @property
    def is_idle(self):
        return not (self.revs or self.in_pits or self.limiter)


def defaults(layout):
    every = leds.COUNT // layout.steps
    fixed = layout.fixed_colours
    ends = max(1, layout.lamps // 4)

    def pattern(colour, lit=lambda lamp: True):
        return [(colour if layout.choices else fixed[lamp]) if lit(lamp) else 0
                for lamp in range(layout.lamps)]

    def at_the_ends(lamp):
        return lamp < ends or lamp >= layout.lamps - ends

    return {"enabled": 1, "live": 0, "brightness": 100, "flash": 1, "flashColours": pattern(leds.RED),
            "inRpm": 0, "perGear": 0, "rpmLow": 1000, "rpmHigh": MAX_RPM,
            "pitLane": 1, "pitLaneColours": pattern(leds.RED, at_the_ends), "pitLaneInterval": 0,
            "pitLimiter": 1, "pitLimiterColours": pattern(leds.BLUE, at_the_ends), "pitLimiterInterval": 0,
            "gears": {STANDARD: {mode: {
                "thresholds": list(THRESHOLDS[mode][::every]), "colours": list(fixed),
                "flashFrom": FLASH_FROM[mode], "flashInterval": 200} for mode in (PERCENT, RPM)}}}


def driving_from(telemetry, settings):
    """What the lights need to know of a game, in the unit the settings use."""
    revs = telemetry.rpm or 0
    if mode_of(settings) == PERCENT:
        revs = min(100, 100 * revs // telemetry.max_rpm) if telemetry.max_rpm else 0
    return Driving(revs, telemetry.gear or "N", bool(telemetry.in_pits), bool(telemetry.limiter))


def mode_of(settings):
    return RPM if settings["inRpm"] else PERCENT


def _number(value, highest):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= highest:
        raise ValueError("not a number up to %d" % highest)
    return value


def _interval(value):
    if value not in INTERVALS:
        raise ValueError("not an interval")
    return value


def _colour(layout, index, value):
    if layout.choices:
        return _number(value, layout.choices)
    return layout.fixed_colours[index] if value else 0


def _replaced(values, light, new):
    """`new` gives the value for the index of the light."""
    index = _number(light, len(values) - 1)
    return [*values[:index], new(index), *values[index + 1:]]


def changed(layout, settings, name, value, light=None, gear=None, mode=None):
    """Returns new settings or raises ValueError. `light` is needed for the lists.

    What belongs to a gear changes in the given mode, or in the one in use."""
    if name in SWITCHES:
        return {**settings, name: _number(value, 1)}
    if name == "brightness":
        return {**settings, name: _number(value, 100)}
    if name in ("pitLaneInterval", "pitLimiterInterval"):
        return {**settings, name: _interval(value)}
    if name in ("rpmLow", "rpmHigh"):
        fresh = {**settings, name: _number(value, MAX_RPM)}
        if fresh["rpmLow"] >= fresh["rpmHigh"]:
            raise ValueError("the range is empty")
        return fresh
    if name in PATTERNS:
        return {**settings, name: _replaced(settings[name], light, lambda i: _colour(layout, i, value))}
    gear, mode = gear or STANDARD, mode or mode_of(settings)
    if gear != STANDARD and gear not in GEARS or mode not in HIGHEST:
        raise ValueError("unknown gear or mode")
    own = settings["gears"].get(gear, settings["gears"][STANDARD])
    group = _changed_group(layout, own[mode], name, value, light, HIGHEST[mode])
    return {**settings, "gears": {**settings["gears"], gear: {**own, mode: group}}}


def _changed_group(layout, group, name, value, light, highest):
    if name == "thresholds":
        return {**group, name: _replaced(group[name], light, lambda _: _number(value, highest))}
    if name == "colours":
        return {**group, name: _replaced(group[name], light, lambda i: _colour(layout, i, value))}
    if name == "flashFrom":
        return {**group, name: _number(value, highest)}
    if name == "flashInterval":
        return {**group, name: _interval(value)}
    raise ValueError("unknown setting")


def colours_at(layout, settings, driving, now):
    """The colour of each light."""
    dark = [0] * layout.lamps
    if not settings["enabled"]:
        return dark

    def blinking(colours, interval):
        return list(colours) if not interval or now * 1000 % interval <= interval / 2 else dark

    in_pits = settings["pitLane"] and driving.in_pits
    if settings["pitLimiter"] and driving.limiter:
        colours = settings["pitLimiterColours"]
        if in_pits:
            colours = [own or other for own, other in zip(colours, settings["pitLaneColours"], strict=True)]
        return blinking(colours, settings["pitLimiterInterval"])
    if in_pits:
        return blinking(settings["pitLaneColours"], settings["pitLaneInterval"])
    gears = settings["gears"]
    own = gears.get(driving.gear) if settings["perGear"] else None
    group = (own or gears[STANDARD])[mode_of(settings)]
    if settings["flash"] and driving.revs > group["flashFrom"]:
        return blinking(settings["flashColours"], group["flashInterval"])
    return _on_lamps(layout, [colour if driving.revs > threshold else 0 for colour, threshold
                              in zip(group["colours"], group["thresholds"], strict=True)])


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
            values = dict(body["settings"])
            gears = values.pop("gears")
            settings = self._read(self.settings, values)
            for gear, modes in gears.items():
                for mode, group in modes.items():
                    settings = self._read(settings, group, gear=gear, mode=mode)
            self.settings = settings
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _read(self, settings, values, **place):
        for name, value in values.items():
            for light, one in enumerate(value) if isinstance(value, list) else ((None, value),):
                settings = changed(self.layout, settings, name, one, light, **place)
        return settings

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
    """Lights the wheel while somebody tries the settings, or for a game if live data is switched on.

    Otherwise it sends nothing, so games can control the lights themselves."""

    def __init__(self, send, writable, clock=time.monotonic):
        self._send, self._clock = send, clock
        self.writable = writable
        self.layout = self.store = None
        self.error = None
        self.driving = Driving()  # what somebody tries on the page
        self.telemetry = None  # what the running game tells
        self._has_failed = False  # leaves the wheel alone until something changes
        self._test_start = None
        self._sent = None  # the last report, None if the lights are not ours

    @property
    def shown(self):
        if not self.layout:
            return []
        if self._test_start is not None:
            return self._test_colours()
        driving = self.driving
        if driving.is_idle and self.is_live:
            driving = driving_from(self.telemetry, self.store.settings)
        if driving.is_idle:
            return [0] * self.layout.lamps
        return colours_at(self.layout, self.store.settings, driving, self._clock())

    @property
    def is_live(self):
        """A game is being driven and may control the lights."""
        if self.blocked or self._has_failed or not (self.telemetry and self.telemetry.is_driving):
            return False
        return bool(self.store.settings["live"] and self.store.settings["enabled"])

    def follow(self, telemetry):
        """Takes what the game tells, or None once it is gone."""
        self.telemetry = telemetry
        if telemetry is None:
            self._has_failed = False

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
        self.error, self.driving, self._test_start, self._sent = None, Driving(), None, None

    def change(self, name, value, light=None, gear=None):
        if self.layout:
            self._use(changed(self.layout, self.store.settings, name, value, light, gear))

    def reset(self):
        if self.layout:
            self._use({**defaults(self.layout), "live": self.store.settings["live"]})

    def _use(self, settings):
        if settings["inRpm"] != self.store.settings["inRpm"]:
            self.driving = replace(self.driving, revs=0)  # they were in the other unit
        self._save(settings=settings)

    def allow(self):
        if self.blocked == "untested":
            self._save(allowed=True)

    def _save(self, **values):
        try:
            self.store.save(**values)
            self.error, self._has_failed = None, False
        except OSError:
            self.error = "saveFailed"
        self.tick()

    def drive(self, **values):
        """Pretends that the car does this. What is left out stays as it is."""
        if self.blocked:
            return
        driving = replace(self.driving, **values)
        _number(driving.revs, HIGHEST[mode_of(self.store.settings)])
        if driving.gear not in GEARS:
            raise ValueError("unknown gear")
        self.driving, self.error = driving, None
        self.tick()

    def test(self):
        if not self.blocked:
            self._test_start, self.error = self._clock(), None
            self.tick()

    def stop(self):
        self.driving, self._test_start = Driving(), None
        self.tick()

    def send_failed(self):
        self.driving, self._test_start, self._sent = Driving(), None, None
        self.error, self._has_failed = "writeFailed", True

    def tick(self):
        if self.blocked:
            return
        if self.is_testing and self._test_steps() < 0:
            self._test_start = None
        is_ours = self.is_testing or not self.driving.is_idle or self.is_live
        if not is_ours and self._sent is None:
            return
        report = leds.command(self.layout, self.shown, self.store.settings["brightness"])
        if report != self._sent:
            self._send(report)
        self._sent = report if is_ours else None

    def _test_steps(self):
        """How many steps the test lights right now, below 0 once it is over."""
        steps, hold = self.layout.steps, round(TEST_HOLD / TEST_STEP)
        passed = int((self._clock() - self._test_start) / TEST_STEP)
        return min(steps, passed + 1) if passed < steps + hold else 2 * steps + hold - 1 - passed

    def _test_colours(self):
        lit = max(0, self._test_steps())
        return _on_lamps(self.layout, [colour if step < lit else 0
                                       for step, colour in enumerate(self.layout.fixed_colours)])
