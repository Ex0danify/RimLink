"""Expose a SimBase as a real hidraw device through /dev/uhid (needs root).

It is created on the virtual bus, so hid-fanatecff never binds to it and it cannot pass for real hardware."""
import os
import select
import struct
import time

from ..device.hidraw import BUS_VIRTUAL
from ..protocol.devices import VID
from . import DESCRIPTOR

DESTROY, OUTPUT, CREATE2, INPUT2 = 1, 6, 11, 12
EVENT_SIZE = 4 + 4372  # type + the largest member (create2)


def create_event(pid):
    return struct.pack("<I128s64s64sHHIIII4096s", CREATE2, b"RimLink virtual base", b"", b"", len(DESCRIPTOR),
                       BUS_VIRTUAL, VID, pid, 0, 0, DESCRIPTOR)


def input_event(report):
    return struct.pack("<IH4096s", INPUT2, len(report), report)


def written(event):
    """-> the bytes a program wrote to the virtual device, or None for other events."""
    if struct.unpack_from("<I", event)[0] != OUTPUT:
        return None
    size = struct.unpack_from("<H", event, 4 + 4096)[0]
    return event[4:4 + size]


def run(base, on_write, pid=0x0020, rate=20, demo=True):
    """Create the device and feed it until interrupted."""
    fd = os.open("/dev/uhid", os.O_RDWR)
    try:
        os.write(fd, create_event(pid))
        step, due = 0, time.monotonic()
        while True:
            if select.select([fd], [], [], max(0, due - time.monotonic()))[0]:
                data = written(os.read(fd, EVENT_SIZE))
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
