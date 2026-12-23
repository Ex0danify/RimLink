"""Passive USB capture with USBPcapCMD, one process per root hub.

The raw files contain every device on the hub, keyboards included. They are reduced to vendor
0x0eb7 reports while reading and deleted afterward."""
import ctypes
import os
import re
import struct
import subprocess
import time
from pathlib import Path

from rimlink.backends.fanatec.protocol.devices import VID
from rimlink.core.pcap import usb_reports

RAW_GLOB = "raw-usb-*.pcap"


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


class UsbRecorder:
    def __init__(self, exe, directory):
        self.exe, self.directory, self.procs = exe, Path(directory), []

    def start(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        for n, device in enumerate(interfaces(self.exe), 1):
            path = self.directory / ("raw-usb-%d.pcap" % n)
            proc = subprocess.Popen(
                [str(self.exe), "-d", device, "-o", str(path), "-A", "--inject-descriptors"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                # Ctrl+C in the console means "finish and save", it must not kill the capture first
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            self.procs.append((proc, path))
        time.sleep(2)
        self.procs = [(p, f) for p, f in self.procs if p.poll() is None]
        if not self.procs:
            raise RuntimeError("USBPcapCMD did not start on any root hub")

    def stop(self):
        for proc, _ in self.procs:
            proc.terminate()
        for proc, _ in self.procs:
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()

    def collect(self):
        """-> (Fanatec reports with a "pid" key, sorted by time)."""
        return read_captures(path for _, path in self.procs)


def read_captures(paths):
    reports, warnings = [], []
    for path in paths:
        if not Path(path).is_file():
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


def thin(reports, joystick_interval=0.05, repeat_interval=1.0):
    """Keep every OUT report. Thin out the input stream (the joystick report runs at up to 1 kHz)."""
    last, out = {}, []
    for r in reports:
        if r["dir"] == "in":
            data = r["data"]
            joystick = data[0] == 1
            key = (r["dev"], r["ep"], data[:1] if joystick else data[:3])
            prev = last.get(key)
            if prev:
                age = r["t"] - prev["t"]
                if joystick and age < joystick_interval or data == prev["data"] and age < repeat_interval:
                    continue
            last[key] = r
        out.append(r)
    return out
