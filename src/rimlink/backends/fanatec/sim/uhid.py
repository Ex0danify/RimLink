"""Expose a SimBase as a real hidraw device through /dev/uhid (needs root).

It is created on the virtual bus, so hid-fanatecff never binds to it and it cannot pass for real hardware."""
import errno
import os
import select
import struct
import time

from ..device.hidraw import BUS_VIRTUAL
from ..protocol.devices import VID
from . import DESCRIPTOR

DESTROY, OUTPUT, GET_REPORT, GET_REPORT_REPLY, CREATE2, INPUT2 = 1, 6, 9, 10, 11, 12
SET_REPORT, SET_REPORT_REPLY = 13, 14
EVENT_SIZE = 4 + 4372  # type + the largest member (create2)


def create_event(pid):
    return struct.pack("<I128s64s64sHHIIII4096s", CREATE2, b"RimLink virtual base", b"", b"", len(DESCRIPTOR),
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


def run(base, on_write, pid=0x0020, rate=20, demo=True):
    """Create the device and feed it until interrupted."""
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
                continue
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
