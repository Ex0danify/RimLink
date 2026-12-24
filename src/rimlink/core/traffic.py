"""Keeps the latest device traffic in memory, so it can be saved after something happened."""
import time
from collections import deque
from pathlib import Path

from .bundle import Bundle
from .devicelog import device_entry, manifest, report_row

LIMIT = 5000
BACKGROUND_LIMIT = 2000


class Traffic:
    def __init__(self, limit=LIMIT, background_limit=BACKGROUND_LIMIT):
        self.rows = deque(maxlen=limit)
        self._background = deque(maxlen=background_limit)
        self._devices = {}
        self._dropped = 0

    def device(self, number, info, descriptor):
        self._devices[str(number)] = device_entry(info, descriptor)

    def add(self, number, info, data, direction, t=None, error=None, background=False):
        """Background rows are frequent, so they have their own limit and cannot push out the others."""
        rows = self._background if background else self.rows
        self._dropped += len(rows) == rows.maxlen
        row = report_row(number, info, data, direction, t, error)
        rows.append(row)
        return row

    def save(self, folder):
        """Writes a new bundle and returns its path."""
        rows = sorted((*self.rows, *self._background), key=lambda row: row["t"])
        bundle = Bundle(manifest(self._devices, dropped_reports=self._dropped), hid=rows)
        name = time.strftime("rimlink-log-%Y%m%d-%H%M%S")
        path, number = Path(folder) / (name + ".zip"), 1
        while True:
            try:
                return bundle.save(path, overwrite=False)
            except FileExistsError:
                number += 1
                path = Path(folder) / ("%s-%d.zip" % (name, number))
