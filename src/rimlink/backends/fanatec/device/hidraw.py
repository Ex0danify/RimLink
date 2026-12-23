"""Finds, reads and writes Fanatec hidraw nodes."""
import os
import select
import threading
from dataclasses import dataclass
from pathlib import Path

from ..protocol import denylist, tuning
from ..protocol.devices import VID

SYSFS = Path("/sys/class/hidraw")
BUS_USB, BUS_VIRTUAL = 0x03, 0x06


@dataclass(frozen=True)
class DeviceInfo:
    path: str
    pid: int
    virtual: bool = False


def find(sysfs=SYSFS):
    """Returns the Fanatec hidraw devices, both real (USB) and virtual."""
    found = []
    for node in sorted(Path(sysfs).glob("hidraw*")):
        try:
            text = (node / "device" / "uevent").read_text()
        except OSError:
            continue
        props = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        bus, vid, pid = (int(x, 16) for x in props.get("HID_ID", "0:0:0").split(":"))
        if vid == VID and bus in (BUS_USB, BUS_VIRTUAL):
            found.append(DeviceInfo("/dev/" + node.name, pid, bus == BUS_VIRTUAL))
    return found


class Hidraw:
    def __init__(self, info, sysfs=SYSFS, write=False):
        self.info = info
        self._sysfs = Path(sysfs) / Path(info.path).name
        self.descriptor = (self._sysfs / "device" / "report_descriptor").read_bytes()
        self._lock = threading.Lock()  # keeps a write from hitting a reused descriptor
        self._closed = False
        self.writable = write and info.pid in tuning.PIDS
        try:
            self._fd = os.open(info.path, (os.O_RDWR if self.writable else os.O_RDONLY) | os.O_NONBLOCK)
        except PermissionError:
            if not self.writable:
                raise
            self.writable = False
            self._fd = os.open(info.path, os.O_RDONLY | os.O_NONBLOCK)

    def read(self, timeout=0.1):
        """Returns one input report, or None if nothing arrived in time. Raises OSError on unplug."""
        if not select.select([self._fd], [], [], timeout)[0]:
            return None
        return os.read(self._fd, 4096)

    def sensitivity(self):
        """Returns the rotation range in degrees as the kernel driver knows it, or None."""
        try:
            return int((self._sysfs / "device" / "range").read_text())
        except (OSError, ValueError):
            return None

    def write(self, report):
        denylist.check(report)
        with self._lock:
            if self._closed or not self.writable:
                raise PermissionError("%s is not open for writing" % self.info.path)
            if os.write(self._fd, report) != len(report):
                raise OSError("%s took only a part of the report" % self.info.path)

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                os.close(self._fd)
