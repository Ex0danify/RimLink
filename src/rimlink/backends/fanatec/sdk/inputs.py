"""Turns raw rim inputs into the state the original app publishes.

Button indices count from 0. Unlike the original, a release never gets lost and no change waits for the
next report."""
import math
import time

RELEASE_DELAY = 0.015  # keeps very short pulses visible
HAT_CENTRED = 8
PBMR = 2
HUBS = ("CSWRUH", "CSWRUHX", "CSUHV2")
MAX_INDEX = {"CSLRP1X": 28, "CSLRP1PS4": 28, "CSLRMCL": 32, "CSLRMCLV1_1": 32, "CSLSWGT3": 32}
SHORT_REPORT_RIMS = ("CSWRFORM", "CSWRFORMV2", "CSWRUH", "CSWRUHX", "CSUHV2", "PHUB")
FLAG_BUTTONS = {4: "suv", 5: "sdv", 22: "elv", 86: "elv", 23: "erv", 87: "erv", 62: "ebrl", 63: "ebrr"}
THUMB = (20, 26, 34, 35)
THUMB_PVGT = (94, 95, 106, 107)
TOGGLE = range(30, 34)
ENCODERS = {1: (37, 36), 2: (49, 48), 3: (65, 64), 4: (77, 76)}  # left and right button per rotary
# joystick rings as (first angle of sector 1, sector width), sectors run clockwise
RINGS = {100: (90.0, 45.0, 8), 200: (90.0, 22.5, 16)}
RING_KEYS = {base: [str(base + n) for n in range(1, ring[2] + 1)] for base, ring in RINGS.items()}
JOYSTICK_KEYS = ["001", *RING_KEYS[100], *RING_KEYS[200]]


def _stick_axis(value):
    if value == 0:
        return 127
    return 128 - value if value < 128 else 382 - value


def _sector(base, angle):
    """Returns the key of the ring sector the angle lies in, or None on a border."""
    start, width, count = RINGS[base]
    offset = (start + width / 2 - angle) % 360
    if offset % width == 0:
        return None
    return str(base + 1 + int(offset // width) % count)


class RimInputs:
    def __init__(self, rim, module=0, clock=time.monotonic):
        self.rim, self.module, self.clock = rim, module, clock
        self.lit = []  # button indices, in the order they came on
        self.flags = dict.fromkeys(sorted(set(FLAG_BUTTONS.values())), False)
        self.joystick = dict.fromkeys(JOYSTICK_KEYS, False)
        self._pressed = frozenset()
        self._pending = {}  # what to switch off, and when
        self._hat = HAT_CENTRED
        self._stick = None
        self._radius = None

    def feed(self, pressed, hat=HAT_CENTRED, stick=None):
        self.expire()
        changed = sorted(pressed ^ self._pressed)
        self._pressed = frozenset(pressed)
        if not self.rim.id:
            return
        for index in changed:
            self._button(index, index in pressed)
        self._hat_moved(hat)
        if stick and stick != self._stick and "AnalogJoystick" in self.rim.caps:
            self._stick_moved(stick)

    def expire(self):
        now = self.clock()
        for key in [k for k, due in self._pending.items() if due <= now]:
            del self._pending[key]
            if isinstance(key, str):
                self.flags[key] = False
            elif key in self.lit:
                self.lit.remove(key)

    def encoders(self):
        """Returns the rotary encoder directions that are active right now."""
        state = {}
        for number, (left, right) in ENCODERS.items():
            fitted = self.rim.caps & {"RotaryEncoder", "MultiPositionSwitch"}
            if number == 3:
                fitted = fitted and self.rim.code != "CSSWPVGT"
            if number == 4:
                fitted = self.rim.code == "PSWBENT"
            state["r%dlv" % number] = bool(fitted) and left in self._pressed
            state["r%drv" % number] = bool(fitted) and right in self._pressed
        return state

    def _max_index(self):
        if self.rim.code in SHORT_REPORT_RIMS:
            return 128 if self.module == PBMR else 64
        return MAX_INDEX.get(self.rim.code, 128)

    def _set(self, key, on):
        if not on:
            self._pending[key] = self.clock() + RELEASE_DELAY
            return
        self._pending.pop(key, None)
        if isinstance(key, str):
            self.flags[key] = True
        elif key not in self.lit:
            self.lit.append(key)

    def _is_switch(self, index):
        """Toggle switches and thumb encoders, which sit inside otherwise ignored ranges."""
        if index in TOGGLE:
            return "ToggleSwitch" in self.rim.caps
        thumbs = THUMB + THUMB_PVGT if self.rim.code == "CSSWPVGT" else THUMB
        return index in thumbs and "ThumbEncoder" in self.rim.caps

    def _is_ignored(self, index):
        pvgt = self.rim.code == "CSSWPVGT" and index in THUMB + THUMB_PVGT
        return 12 <= index <= 19 or index in (28, 29) or 36 <= index < 60 or 64 <= index <= 77 \
            or index > 107 or pvgt

    def _button(self, index, on):
        if index >= self._max_index():
            return
        if self._is_switch(index):
            self._set(index, on)
        elif self._is_ignored(index):
            return
        elif index in FLAG_BUTTONS:
            self._set(FLAG_BUTTONS[index], on)
        else:
            self._set(index, on)
        if index <= 11 and self.rim.code in HUBS and not self.module:
            self._set(index + 94, on)  # hubs without a module show a second element

    def _hat_moved(self, hat):
        if hat in (1, 3, 5, 7) or hat == self._hat:  # diagonals are ignored
            return
        offsets = [101 if self.rim.code == "PSWBENT" else 80]
        if self.rim.code in HUBS and not self.module:
            offsets.append(87)
        for offset in offsets:
            if self._hat != HAT_CENTRED:
                self._set(self._hat + offset, False)
            if hat != HAT_CENTRED:
                self._set(hat + offset, True)
        self._hat = hat

    def _stick_moved(self, stick):
        self._stick = stick
        x, y = (_stick_axis(v) - 127 for v in stick)
        radius = math.hypot(x, y)
        angle = math.atan2(y, x) * 57.306590257879655 % 360  # the original's constant
        if radius != self._radius:
            self.joystick["001"] = False
        self._radius = radius
        if radius < 1:  # the original leaves the last ring lit here
            self.joystick = {key: key == "001" for key in JOYSTICK_KEYS}
        elif radius != 1 and radius != 80:
            ring, other = (100, 200) if radius < 80 else (200, 100)
            active = _sector(ring, angle)
            self.joystick.update({key: key == active for key in RING_KEYS[ring]})
            self.joystick.update(dict.fromkeys(RING_KEYS[other], False))
