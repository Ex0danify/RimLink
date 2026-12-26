"""Keeps the latest device traffic in memory, so it can be saved after something happened."""
import time
from collections import deque

from .bundle import Bundle
from .devicelog import device_entry, manifest, message_row, note_row, report_row, telemetry_row
from .files import save_new

LIMIT = 5000
BACKGROUND_LIMIT = 2000
ACTION_LIMIT = 1000
TELEMETRY_LIMIT = 20000  # about five minutes of a game


class Traffic:
    def __init__(self, limit=LIMIT, background_limit=BACKGROUND_LIMIT):
        self.rows = deque(maxlen=limit)
        self._background = deque(maxlen=background_limit)
        self._actions = deque(maxlen=ACTION_LIMIT)
        self._messages = deque(maxlen=background_limit)
        self._telemetry = deque(maxlen=TELEMETRY_LIMIT)
        self._notes = deque(maxlen=ACTION_LIMIT)
        self._devices = {}
        self._dropped = 0

    def device(self, number, info, descriptor):
        self._devices[str(number)] = device_entry(info, descriptor)

    def add(self, number, info, data, direction, t=None, error=None, background=False, cause=None):
        """Background rows are frequent, so they have their own limit and cannot push out the others."""
        rows = self._background if background else self.rows
        self._dropped += len(rows) == rows.maxlen
        row = report_row(number, info, data, direction, t, error, cause)
        rows.append(row)
        return row

    def message(self, topic, payload, t=None, is_action=False):
        (self._actions if is_action else self._messages).append(message_row(topic, payload, t))

    def telemetry(self, telemetry, t=None):
        self._telemetry.append(telemetry_row(telemetry, t))

    def note(self, text, t=None):
        self._notes.append(note_row(text, t))

    def save(self, folder, about=None):
        """Writes a new bundle and returns its path."""
        def by_time(*groups):
            return sorted((row for group in groups for row in group), key=lambda row: row["t"])

        bundle = Bundle(manifest(self._devices, about, dropped_reports=self._dropped),
                        hid=by_time(self.rows, self._background),
                        mqtt=by_time(self._actions, self._messages),
                        telemetry=list(self._telemetry), notes=list(self._notes))
        name = time.strftime("rimlink-log-%Y%m%d-%H%M%S")
        return save_new(folder, name, ".zip", lambda path: bundle.save(path, overwrite=False))
