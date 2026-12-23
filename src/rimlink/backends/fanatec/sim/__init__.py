"""Virtual hardware. SimBase holds the state and builds reports; uhid.py exposes it as a hidraw node.

The report descriptor and the button numbering are stand-ins: we have not captured the real ones yet."""
import queue

from ..device.hidraw import DeviceInfo
from ..protocol.devices import BaseType

BUTTONS = 128
AXES = (0x30, 0x31, 0x32, 0x35)  # X (steering), Y, Z, Rz (pedals)

DESCRIPTOR = bytes.fromhex(
    "05010904a101"  # joystick
    "8501"
    "0509190129801500250175019580" "8102"  # 128 buttons
    "05010930093109320935" "150027ffff0000751095048102"  # 4 axes, 16 bit
    "c0"
    "0600ff0901a101"  # vendor collection
    "85ff0901150026ff007508953f8102"
    "c0")


class SimBase:
    """Default profile: what capture C1 reported (ClubSport DD+ with ClubSport Steering Wheel RS)."""

    def __init__(self, base_type=BaseType.CSDDPLUS, rim_id=0x14, base_fw=(2, 12, 3, 2),
                 motor_fw=(1, 0, 2, 2), wqr_fw=(1, 3, 4, 1), rim_fw=(4, 0, 0, 0)):
        self.base_type, self.rim_id = base_type, rim_id
        self.base_fw, self.motor_fw, self.wqr_fw, self.rim_fw = base_fw, motor_fw, wqr_fw, rim_fw
        self.pressed = set()  # HID button usages, 1..128
        self.axes = {0x30: 0x8000, 0x31: 0, 0x32: 0, 0x35: 0}

    def system_report(self):
        r = bytearray(64)
        r[0:2] = 0xFF, 0x08
        r[2:4] = int(self.base_type).to_bytes(2, "little")
        for at, version in ((5, self.base_fw), (12, self.motor_fw), (19, self.wqr_fw), (26, self.rim_fw)):
            r[at:at + 4] = bytes(version)
        r[24] = self.rim_id
        return bytes(r)

    def joystick_report(self):
        bits = sum(1 << (n - 1) for n in self.pressed)
        return b"\x01" + bits.to_bytes(BUTTONS // 8, "little") + b"".join(
            self.axes[a].to_bytes(2, "little") for a in AXES)

    def demo(self, step):
        """Some movement to watch: steering sweeps and one button after another is pressed."""
        self.axes[0x30] = (0x8000 + abs(step % 200 - 100) * 600 - 30000) & 0xFFFF
        self.pressed = {step // 10 % 16 + 1} if step % 10 < 5 else set()


class SimTransport:
    """Same interface as device.hidraw.Hidraw, without the kernel (tests, `--sim`)."""

    descriptor = DESCRIPTOR

    def __init__(self, base):
        self.base = base
        self.info = DeviceInfo("sim", 0x0020, virtual=True)
        self._reports = queue.Queue()
        self.push(base.system_report())
        self.update()

    def push(self, report):
        self._reports.put(report)

    def update(self):
        """Call after changing the state of the base."""
        self.push(self.base.joystick_report())

    def read(self, timeout=0.1):
        try:
            return self._reports.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        pass
