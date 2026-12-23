"""Live USB capture with USBPcapCMD, one process per root hub.

Each USBPcapCMD writes its pcap stream into a pipe, and a thread per hub decodes it while it runs.
Only vendor 0x0eb7 reports are kept; other devices (keyboards included) are dropped on arrival and
never written anywhere. The tool can therefore check right away which hub carries the wheel base,
and why a hub records nothing."""
import ctypes
import os
import re
import struct
import subprocess
import threading
import time
from pathlib import Path

from rimlink.backends.fanatec.protocol.devices import VID, product_name
from rimlink.core.pcap import PcapStream, UsbDecoder, usb_reports

RAW_GLOB = "raw-usb-*.pcap"  # raw files of tool versions before 0.2
# "Couldn't open device - <Windows error>": USBPcapCMD could not use the hub
OPEN_ERROR = re.compile(r"Couldn't open device - (\d+)")
OPEN_HINTS = {"5": "access denied: start the tool from an administrator prompt",
              "32": "another program is recording this hub (Wireshark or a USBPcapCMD window): close it"}
MAX_ERROR_LINES = 20


def find_exe():
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if os.environ.get(var):
            exe = Path(os.environ[var]) / "USBPcap" / "USBPcapCMD.exe"
            if exe.is_file():
                return exe
    return None


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except AttributeError:
        return False


def interfaces(exe):
    try:
        out = subprocess.run([str(exe), "--extcap-interfaces"], capture_output=True, text=True,
                             timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    return (re.findall(r"\{value=(\\\\\.\\USBPcap\d+)\}", out)
            or [r"\\.\USBPcap%d" % n for n in range(1, 9)])


def command(exe, device):
    """`-o -` writes the capture to standard output, as in USBPcap's own `| wireshark -k -i -`."""
    return [str(exe), "-d", device, "-o", "-", "-A", "--inject-descriptors"]


def remove_raw(directory):
    """Delete raw captures -> files that could not be deleted."""
    left = []
    for path in Path(directory).glob(RAW_GLOB):
        for _ in range(20):
            try:
                path.unlink()
                break
            except OSError:
                time.sleep(0.25)
        else:
            left.append(path)
    return left


class Thinner:
    """Keeps every OUT report. Thins out the input stream (the joystick report runs at up to 1 kHz)."""

    def __init__(self, joystick_interval=0.05, repeat_interval=1.0):
        self.joystick_interval, self.repeat_interval, self.last = joystick_interval, repeat_interval, {}

    def keep(self, r):
        if r["dir"] != "in":
            return True
        data = r["data"]
        joystick = data[0] == 1
        key = (r["dev"], r["ep"], data[:1] if joystick else data[:3])
        prev = self.last.get(key)
        if prev:
            age = r["t"] - prev["t"]
            if joystick and age < self.joystick_interval:
                return False
            if data == prev["data"] and age < self.repeat_interval:
                return False
        self.last[key] = r
        return True


def thin(reports, joystick_interval=0.05, repeat_interval=1.0):
    keep = Thinner(joystick_interval, repeat_interval).keep
    return [r for r in reports if keep(r)]


class HubStream:
    """One USBPcapCMD on one root hub, decoded while it runs."""

    def __init__(self, exe, device):
        self.exe, self.device, self.name = exe, device, device.rsplit("\\", 1)[-1]
        self.decoder = UsbDecoder(only_vid=VID, source=self.name)
        self.pcap, self.proc, self.threads = None, None, []
        self.reports, self.errors = [], []
        self.ended = False  # the stream is over: process gone or stopped

    def start(self):
        self.proc = subprocess.Popen(
            command(self.exe, self.device),
            # a pipe on stdin as Wireshark gives it; the tool never writes to it
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            # Ctrl+C in the console means "finish and save", it must not kill the capture first
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.pcap = PcapStream(self.proc.stdout)
        self.threads = [threading.Thread(target=self._read, daemon=True),
                        threading.Thread(target=self._read_errors, daemon=True)]
        for t in self.threads:
            t.start()

    def _read(self):
        keep = Thinner().keep
        try:
            for ts, link, pkt in self.pcap:
                for r in self.decoder.feed(ts, link, pkt):
                    r["pid"] = self.decoder.ids[r["dev"]][1]
                    if keep(r):
                        self.reports.append(r)
        except (OSError, ValueError, struct.error) as e:
            self.errors.append("reading the capture failed: %s" % e)
        finally:
            self.ended = True

    def _read_errors(self):
        for raw in iter(self.proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line and len(self.errors) < MAX_ERROR_LINES:
                self.errors.append(line)

    @property
    def opened(self):
        return bool(self.pcap and self.pcap.opened)

    def fanatec(self):
        return sorted({pid for vid, pid in self.decoder.ids.values() if vid == VID})

    def problem(self):
        """-> why this hub records nothing, or None."""
        for line in self.errors:
            m = OPEN_ERROR.search(line)
            if m:
                return "%s: %s" % (self.name, OPEN_HINTS.get(m[1], line))
        if self.errors and not self.opened:
            return "%s: %s" % (self.name, self.errors[0])
        if not self.opened:
            return "%s: USBPcapCMD has sent nothing%s" % (self.name, " and has ended" if self.ended else "")
        return None

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(10)
        for t in self.threads:
            t.join(5)
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            pipe.close()
        self.ended = True

    def status(self):
        """What the manifest keeps about this hub: counts, Fanatec PIDs and error text, no devices."""
        return {"hub": self.name, "opened": self.opened, "packets": self.decoder.packets,
                "devices": len(self.decoder.ids), "fanatec": ["0x%04x" % p for p in self.fanatec()],
                "reports": len(self.reports), "unidentified_reports": sum(self.decoder.unidentified.values()),
                "exit_code": self.proc.returncode if self.proc else None, "errors": self.errors[:]}


class UsbRecorder:
    def __init__(self, exe, hubs=None):
        self.streams = [HubStream(exe, device) for device in (hubs or interfaces(exe))]

    def start(self):
        for s in self.streams:
            s.start()

    def fanatec(self):
        """-> {hub name: [Fanatec PIDs identified there]}."""
        return {s.name: s.fanatec() for s in self.streams if s.fanatec()}

    def wait_for_fanatec(self, seconds, clock=time.monotonic, sleep=time.sleep):
        """-> True as soon as a hub has identified a Fanatec device, False after `seconds`."""
        end = clock() + seconds
        while not self.fanatec():
            if clock() >= end or all(s.ended for s in self.streams):
                return False
            sleep(0.2)
        return True

    def describe(self):
        return "; ".join("%s: %s" % (hub, ", ".join("0x%04x %s" % (p, product_name(p)) for p in pids))
                         for hub, pids in self.fanatec().items())

    def problems(self):
        return [p for p in (s.problem() for s in self.streams) if p]

    def report_count(self):
        return sum(len(s.reports) for s in self.streams)

    def seen_out(self, prefix):
        return any(r["dir"] == "out" and r["data"].startswith(prefix)
                   for s in self.streams for r in list(s.reports))

    def stop(self):
        for s in self.streams:
            s.stop()

    def status(self):
        return [s.status() for s in self.streams]

    def collect(self):
        """-> (Fanatec reports with a "pid" key, sorted by time; warnings)."""
        reports = sorted((r for s in self.streams for r in s.reports), key=lambda r: r["t"])
        warnings = []
        if not reports:
            warnings.append("no Fanatec USB reports were recorded")
            warnings += ["USB " + p for p in self.problems()]
        return reports, warnings


def read_captures(paths):
    """Saved capture files (pcap or pcapng) -> (Fanatec reports with a "pid" key, warnings)."""
    reports, warnings = [], []
    for path in paths:
        if not Path(path).is_file():
            warnings.append("capture file not found: %s" % path)
            continue
        try:
            found, ids, _ = usb_reports(path, only_vid=VID)
        except (ValueError, OSError, IndexError, struct.error) as e:
            warnings.append("could not read a USB capture: %s" % e)
            continue
        for r in found:
            r["pid"] = ids[r["dev"]][1]
        reports += found
    reports.sort(key=lambda r: r["t"])
    return thin(reports), warnings
