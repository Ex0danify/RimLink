"""The buttons, paddles and knobs of a rim, and the names people give them.

A control goes by the number games show for it, or by its direction on the D-pad."""
import json
import math
import os
import re
from pathlib import Path

from ....core.files import save_new
from .inputs import HAT_CENTRED, THUMB, TOGGLE

SHIPPED = Path(__file__).parent / "buttons"
MAX_LABEL = 24
HIGHEST = 108  # the numbers above carry status data
DPAD = {"up": (7, 0, 1), "right": (1, 2, 3), "down": (3, 4, 5), "left": (5, 6, 7)}
DPAD_KINDS = {"up": "dpadUp", "right": "dpadRight", "down": "dpadDown", "left": "dpadLeft"}
KNOBS = ((range(36, 48), "knob1"), (range(48, 60), "knob2"), (range(64, 76), "knob3"),
         (range(76, 78), "knob4"))


def keys_of(pressed, hat):
    keys = [str(index + 1) for index in sorted(pressed) if index < HIGHEST]
    if hat != HAT_CENTRED:
        keys += [key for key, positions in DPAD.items() if hat in positions]
    return keys


def kind_of(key, caps):
    """What the control is, or just button where we cannot tell."""
    if key in DPAD:
        return DPAD_KINDS[key]
    index = int(key) - 1
    if index in (4, 5):
        return "shiftUp" if index == 4 else "shiftDown"
    if index in (22, 23, 86, 87) and "RotaryEncoder" in caps:
        return "dialLeft" if index in (22, 86) else "dialRight"
    if index == 25 and "AnalogJoystick" in caps:
        return "joystickButton"
    if 12 <= index <= 19 or index in (28, 29):
        return "gearShifter"
    if index in TOGGLE and "ToggleSwitch" in caps:
        return "toggleSwitch"
    if index in THUMB and "ThumbEncoder" in caps:
        return "thumbWheel"
    return next((kind for indices, kind in KNOBS if index in indices), "button")


def _is_key(key):
    if not isinstance(key, str):
        return False
    return key in DPAD or key.isdecimal() and str(int(key)) == key and 1 <= int(key) <= HIGHEST


def _checked(key, entry):
    """Returns a clean entry or raises ValueError."""
    if not _is_key(key) or not isinstance(entry, dict):
        raise ValueError("not a control")
    label, place = entry.get("label") or "", (entry.get("x"), entry.get("y"))
    if not isinstance(label, str):
        raise ValueError("the label is not text")
    if place == (None, None):
        return {"label": label.strip()[:MAX_LABEL], "x": None, "y": None}
    for value in place:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not 0 <= value <= 1:
            raise ValueError("not a place on the wheel")
    return {"label": label.strip()[:MAX_LABEL], "x": round(place[0], 3), "y": round(place[1], 3)}


class ButtonNames:
    """The names for one rim. Once changed, the user's own file replaces the one we ship."""

    def __init__(self, folder, code, virtual=False):
        self.code = code
        self.is_virtual = virtual
        self.path = Path(folder) / ("%s%s.json" % ("virtual-" if virtual else "", code))
        self.entries = self._load(self.path)
        if self.entries is None:
            self.entries = self._load(SHIPPED / ("%s.json" % code)) or {}

    @staticmethod
    def _load(path):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            return {key: _checked(key, entry) for key, entry in body["controls"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def set(self, key, label, x, y):
        self._save({**self.entries, key: _checked(key, {"label": label, "x": x, "y": y})})

    def forget(self, key):
        self._save({k: entry for k, entry in self.entries.items() if k != key})

    def export(self, folder, rim_name, seen, **about):
        """Writes a file to send in and returns its path. It can go into the shipped folder as it is."""
        unnamed = [key for key in seen if not self.entries.get(key, {}).get("label")]
        body = {"rim": self.code, "name": rim_name, "simulated": self.is_virtual, **about,
                "controls": self.entries, "unnamed": unnamed}
        text = json.dumps(body, indent=2, ensure_ascii=False)

        def write(path):
            with open(path, "x", encoding="utf-8") as f:
                f.write(text)

        name = re.sub(r"[^A-Za-z0-9.]+", "-", rim_name).strip("-")
        return save_new(folder, "rimlink-buttons-" + name, ".json", write)

    def _save(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps({"rim": self.code, "controls": entries}, indent=2, ensure_ascii=False),
                         encoding="utf-8")
        os.replace(fresh, self.path)
        self.entries = entries
