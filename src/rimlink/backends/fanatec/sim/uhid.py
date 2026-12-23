"""Expose a SimBase as a real hidraw device through /dev/uhid (needs root).

It is created on the virtual bus, so hid-fanatecff never binds to it and it cannot pass for real hardware."""
import errno
import os
import select
import struct
import time
from pathlib import Path

from ..device.hidraw import BUS_VIRTUAL, SYSFS
from ..protocol.devices import VID
from . import DESCRIPTOR

DESTROY, OUTPUT, GET_REPORT, GET_REPORT_REPLY, CREATE2, INPUT2 = 1, 6, 9, 10, 11, 12
SET_REPORT, SET_REPORT_REPLY = 13, 14
EVENT_SIZE = 4 + 4372  # type + the largest member (create2)
NAME = "RimLink virtual base"


def create_event(pid):
    return struct.pack("<I128s64s64sHHIIII4096s", CREATE2, NAME.encode(), b"", b"", len(DESCRIPTOR),
                       BUS_VIRTUAL, VID, pid, 0, 0, DESCRIPTOR)


def input_event(report):
    return struct.pack("<IH4096s", INPUT2, len(report), report)


def written(event):
    """Returns the bytes a program sent to the virtual device, or None for other events."""
    kind = struct.unpack_from("<I", event)[0]
    if kind == OUTPUT:
        size = struct.unpack_from("<H", event, 4 + 4096)[0]
        return event[4:4 + size]
    if kind == SET_REPORT:  # feature reports arrive this way
        size = struct.unpack_from("<H", event, 10)[0]
        return event[12:12 + size]
    return None


def reply_for(event):
    """Returns the answer the kernel is waiting for, or None if it expects none."""
    kind, request = struct.unpack_from("<II", event)
    if kind == SET_REPORT:
        return struct.pack("<IIH", SET_REPORT_REPLY, request, 0)
    if kind == GET_REPORT:  # we have no feature reports to hand out
        return struct.pack("<IIHH", GET_REPORT_REPLY, request, errno.EIO, 0)
    return None


def nodes(sysfs=SYSFS):
    """Returns the hidraw nodes that belong to virtual bases."""
    found = []
    for node in sorted(Path(sysfs).glob("hidraw*")):
        try:
            text = (node / "device" / "uevent").read_text()
        except OSError:
            continue
        if "HID_NAME=%s\n" % NAME in text:
            found.append("/dev/" + node.name)
    return found


def run(base, on_write, owner=None, on_handed_over=None, pid=0x0020, rate=20, demo=True):
    """Create the device and feed it until interrupted.

    The node is given to the user `owner`, so programs don't need root to read it."""
    fd = os.open("/dev/uhid", os.O_RDWR)
    try:
        os.write(fd, create_event(pid))
        step, due = 0, time.monotonic()
        while True:
            if select.select([fd], [], [], max(0, due - time.monotonic()))[0]:
                event = os.read(fd, EVENT_SIZE)
                reply = reply_for(event)
                if reply:
                    os.write(fd, reply)
                data = written(event)
                if data is not None:
                    on_write(data)
                    for answer in base.write(data):
                        os.write(fd, input_event(answer))
                continue
            if owner is not None and step == rate:  # by now udev is done with the new node
                for node in nodes():
                    os.chown(node, owner, -1)
                    on_handed_over(node)
            if demo:
                base.demo(step)
            if step % rate == 0:  # once a second, so a program started later sees it too
                os.write(fd, input_event(base.system_report()))
            os.write(fd, input_event(base.joystick_report()))
            step += 1
            due += 1 / rate
    finally:
        os.write(fd, struct.pack("<I", DESTROY))
        os.close(fd)
