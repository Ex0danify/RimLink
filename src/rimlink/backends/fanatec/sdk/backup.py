"""Backups of the tuning menu, and the bases the user allowed to change."""
import json
import os
import time
from pathlib import Path

from ..protocol import tuning


def default_folder():
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(state) / "rimlink" / "tuning"


class Backups:
    def __init__(self, folder, key, firmware):
        self.folder, self.key, self.firmware = Path(folder), key, firmware
        self._saved = set()
        self._known = {}  # slot -> report or None

    def keep(self, report):
        """Saves the first report of each slot. Raises OSError if that fails."""
        slot = tuning.slot_of(report)
        if slot in self._saved:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        name = "%s-slot%d-%s.json" % (self.key, slot, time.strftime("%Y%m%d-%H%M%S"))
        with open(self.folder / name, "x", encoding="utf-8") as f:
            json.dump({"base": self.key, "firmware": self.firmware, "report": report.hex()}, f)
        self._saved.add(slot)
        self._known[slot] = report

    def find(self, slot, menu):
        if slot not in self._known:
            self._known[slot] = self._load(slot, menu)
        return self._known[slot]

    def _load(self, slot, menu):
        files = sorted(self.folder.glob("%s-slot%d-*.json" % (self.key, slot)))
        if not files:
            return None
        try:
            body = json.loads(files[-1].read_text(encoding="utf-8"))
            report = bytes.fromhex(body["report"])
            same_base = (body["base"], body["firmware"]) == (self.key, self.firmware)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        # another firmware may use the bytes differently
        usable = same_base and tuning.is_report(report) and report[tuning.SLOT] == slot
        return report if usable and tuning.is_valid(report, menu) else None

    @property
    def is_allowed(self):
        return (self.folder / ("%s.allowed" % self.key)).exists()

    def allow(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / ("%s.allowed" % self.key)).touch()
