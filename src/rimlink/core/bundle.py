"""The capture bundle: Yields one zip per run containing:
- manifest.json
- steps/mqtt/hid/telemetry/notes
- .jsonl
- logs/*.
"""
import json
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field

FORMAT = "rimlink-capture/1"
STREAMS = ("steps", "mqtt", "hid", "telemetry", "notes")


@dataclass
class Bundle:
    manifest: dict
    steps: list = field(default_factory=list)
    mqtt: list = field(default_factory=list)
    hid: list = field(default_factory=list)
    logs: dict = field(default_factory=dict)  # file name -> text
    telemetry: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def save(self, path, overwrite=True):
        with zipfile.ZipFile(path, "w" if overwrite else "x", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"format": FORMAT, **self.manifest}, indent=2))
            for name in STREAMS:
                # row by row, so a long recording does not have to fit in memory
                # given only a name, zipfile would date the entry 1980 and here it must be told to compress
                entry = zipfile.ZipInfo(name + ".jsonl", time.localtime()[:6])
                entry.compress_type = z.compression
                with z.open(entry, "w", force_zip64=True) as f:
                    for row in getattr(self, name):
                        f.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
            for name, text in self.logs.items():
                z.writestr("logs/" + name, text)
        return path

    @classmethod
    def load(cls, path):
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("format") != FORMAT:
                raise ValueError("unknown bundle format: %r" % manifest.get("format"))
            names = z.namelist()
            streams = {n: [json.loads(x) for x in z.read(n + ".jsonl").decode().split("\n") if x]
                       if n + ".jsonl" in names else []  # older bundles have fewer streams
                       for n in STREAMS}
            logs = {n[5:]: z.read(n).decode("utf-8", "replace")
                    for n in z.namelist() if n.startswith("logs/")}
        return cls(manifest, logs=logs, **streams)

    def summary(self):
        lines = [json.dumps(self.manifest, indent=2), "", "Steps:"]
        lines += ["  %-7s %-6s %s" % (s["step"], s["event"], s.get("text", "")) for s in self.steps]
        lines += ["", "MQTT messages: %d" % len(self.mqtt)]
        lines += ["  %5d  %s" % (n, t) for t, n in sorted(Counter(m["topic"] for m in self.mqtt).items())]
        lines += ["", "HID reports: %d" % len(self.hid)]
        lines += ["  %5d  pid %s %s" % (n, k[0], k[1])
                  for k, n in sorted(Counter((h["pid"], h["dir"]) for h in self.hid).items())]
        lines += ["", "Telemetry changes: %d" % len(self.telemetry), "Notes: %d" % len(self.notes)]
        lines += ["", "Log excerpts:"]
        lines += ["  %s (%d lines)" % (n, t.count("\n")) for n, t in sorted(self.logs.items())]
        return "\n".join(lines) + "\n"
