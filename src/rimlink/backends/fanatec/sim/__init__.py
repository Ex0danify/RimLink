"""Virtual hardware. SimBase holds the state and builds reports; uhid.py exposes it as a hidraw node.

The report descriptor and the button numbering are stand-ins until we capture the real ones."""
import queue
import time

from ..device.hidraw import DeviceInfo
from ..protocol import rims
from ..protocol.devices import BaseType

BUTTONS = 128
AXES = (0x30, 0x31, 0x32, 0x35)  # X (steering), Y, Z, Rz (pedals), 16 bit
SMALL_AXES = (0x33, 0x34, 0x36)  # Rx, Ry (joystick) and slider, 8 bit
HAT_CENTRED = 8
DIAL_BUTTONS = (23, 24)  # HID numbers, left and right
ROTARY_BUTTONS = (37, 38, 49, 50, 65, 66)  # left and right for rotaries 1 to 3
DEMO_STEP = 0.05  # seconds

DESCRIPTOR = bytes.fromhex(
    "05010904a101"  # joystick
    "8501"
    "0509190129801500250175019580" "8102"  # 128 buttons
    "05010930093109320935" "150027ffff0000751095048102"  # 4 axes, 16 bit
    "093309340936" "150026ff00750895038102"  # 3 axes, 8 bit
    "0939" "15002507750495018142" "750495018103"  # hat and padding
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
        self.small_axes = {0x33: 0, 0x34: 0, 0x36: 0}  # the joystick rests at 0
        self.hat = HAT_CENTRED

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
            self.axes[a].to_bytes(2, "little") for a in AXES) + bytes(
            [*(self.small_axes[a] for a in SMALL_AXES), self.hat])

    def demo(self, step):
        """Some movement to watch: steering sweeps, buttons, joystick and hat take turns."""
        self.axes[0x30] = abs(step % 200 - 100) * 0xFFFF // 100  # from lock to lock
        self.pressed = {step // 10 % 16 + 1} if step % 10 < 5 else set()
        caps = rims.lookup(self.rim_id).caps
        clicks = DIAL_BUTTONS if "RotaryEncoder" in caps else ()
        if "MultiPositionSwitch" in caps:
            clicks += ROTARY_BUTTONS
        if clicks and step % 20 >= 14:  # the rotaries click in between
            self.pressed.add(clicks[step // 20 % len(clicks)])
        self.hat = step // 20 % 4 * 2 if step % 20 < 10 else HAT_CENTRED
        turn = step // 5 % 8
        circle = (0, 40, 60, 40, 0, 216, 196, 216)
        self.small_axes[0x33] = circle[turn]
        self.small_axes[0x34] = circle[(turn + 2) % 8]


class SimTransport:
    """Same interface as device.hidraw.Hidraw, without the kernel (tests, `--sim`)."""

    descriptor = DESCRIPTOR

    def __init__(self, base, demo=False):
        self.base = base
        self._demo, self._step, self._due = demo, 0, time.monotonic()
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
        if self._demo and time.monotonic() >= self._due:
            self.base.demo(self._step)
            self.update()
            self._step, self._due = self._step + 1, self._due + DEMO_STEP
        try:
            return self._reports.get(timeout=min(timeout, DEMO_STEP) if self._demo else timeout)
        except queue.Empty:
            return None

    def sensitivity(self):
        return 1080

    def close(self):
        pass
