"""Backups of the tuning menu, and the bases the user allowed to change."""
import json
import time
from pathlib import Path

from ..protocol import tuning


class Backups:
    """A place is the slot byte of a report. Both modes have their own backups."""

    def __init__(self, folder, key, firmware):
        self.folder, self.key, self.firmware = Path(folder), key, firmware
        self._saved = set()
        self._known = {}  # place -> report or None

    def _name(self, place, when):
        mode = "standard" if place & tuning.STANDARD else "slot"
        return "%s-%s%d-%s.json" % (self.key, mode, place & ~tuning.STANDARD, when)

    def keep(self, report):
        """Saves the first report of each place. Raises OSError if that fails."""
        place = report[tuning.SLOT]
        if place in self._saved:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        name = self._name(place, time.strftime("%Y%m%d-%H%M%S"))
        with open(self.folder / name, "x", encoding="utf-8") as f:
            json.dump({"base": self.key, "firmware": self.firmware, "report": report.hex()}, f)
        self._saved.add(place)
        self._known[place] = report

    def find(self, place, menu):
        if place not in self._known:
            self._known[place] = self._load(place, menu)
        return self._known[place]

    def _load(self, place, menu):
        files = sorted(self.folder.glob(self._name(place, "*")))
        if not files:
            return None
        try:
            body = json.loads(files[-1].read_text(encoding="utf-8"))
            report = bytes.fromhex(body["report"])
            same_base = (body["base"], body["firmware"]) == (self.key, self.firmware)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        # another firmware may use the bytes differently
        usable = same_base and tuning.is_report(report) and report[tuning.SLOT] == place
        return report if usable and tuning.is_valid(report, menu) else None

    @property
    def is_allowed(self):
        return (self.folder / ("%s.allowed" % self.key)).exists()

    def allow(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / ("%s.allowed" % self.key)).touch()
