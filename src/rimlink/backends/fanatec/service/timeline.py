"""Turns a recording into one readable list, in the order things happened."""
import json
import time

from ..device.monitor import Decoder
from . import models
from .monitor import kind_of


def _clock(t):
    return "%s.%03d" % (time.strftime("%H:%M:%S", time.localtime(t)), int(t * 1000) % 1000)


def _action(payload):
    try:
        body = json.loads(payload)
        return " ".join(str(part) for part in (body["Action"], body.get("Message")) if part is not None)
    except (ValueError, KeyError, TypeError):
        return payload


def _game(values):
    if not values:
        return "game gone"
    flags = [name for name, key in (("driving", "is_driving"), ("pits", "in_pits"), ("limiter", "limiter"))
             if values[key]]
    shown = {key: "-" if value is None else value for key, value in values.items()}
    return " ".join(["%s rpm %s/%s gear %s km/h %s" % (shown["game"], shown["rpm"], shown["max_rpm"],
                                                       shown["gear"], shown["speed"])] + flags)


class _Reports:
    """Says what a report means, compared with the ones before it."""

    def __init__(self, devices):
        self._decoders = {number: Decoder(bytes.fromhex(entry["report_descriptor"]))
                          for number, entry in devices.items()}
        self._tuning = {}

    def describe(self, row, everything):
        """Returns None for an input or system report that changes nothing."""
        data, number = bytes.fromhex(row["data"]), str(row["dev"][1])
        kind = kind_of(data, row["dir"])
        details = ""
        if row["dir"] == "in" and kind in ("input", "systemReport") and number in self._decoders:
            changed = self._decoders[number].feed(data)
            if not changed and not everything:
                return None
            details = " ".join("%s=%s" % item for item in changed.items())
        elif kind == "tuningValues":
            before = self._tuning.get(number)
            if before:
                details = " ".join("byte%d:%02x>%02x" % (at, old, new)
                                   for at, (old, new) in enumerate(zip(before, data, strict=False))
                                   if old != new)
            self._tuning[number] = data
        cause = "[%s]" % row["cause"] if row.get("cause") else ""
        error = "error: %s" % row["error"] if row.get("error") else ""
        return " ".join(filter(None, (kind or "unknown", cause, details, error, "|", data.hex(" "))))


def lines(bundle, everything=False):
    """With everything, also repeated inputs and the messages to the window."""
    reports = _Reports(bundle.manifest.get("devices", {}))
    found = [(row["t"], "NOTE", row["note"]) for row in bundle.notes]
    found += [(row["t"], "STEP", " ".join(filter(None, (row["step"], row["event"], row.get("text")))))
              for row in bundle.steps]
    found += [(row["t"], "GAME", _game(row["telemetry"])) for row in bundle.telemetry]
    for row in bundle.mqtt:
        if row["topic"] == models.IN_TOPIC:
            found.append((row["t"], "UI", _action(row["payload"])))
        elif everything:
            found.append((row["t"], "MQTT", "%s %s" % (row["topic"], row["payload"])))
    for row in sorted(bundle.hid, key=lambda row: row["t"]):
        text = reports.describe(row, everything)
        if text is not None:
            found.append((row["t"], {"in": "IN", "out": "OUT"}.get(row["dir"], "FAIL"), text))
    found.sort(key=lambda entry: entry[0])
    start = found[0][0] if found else 0
    return ["%s %+9.3f  %-4s %s" % (_clock(t), t - start, tag, text) for t, tag, text in found]
