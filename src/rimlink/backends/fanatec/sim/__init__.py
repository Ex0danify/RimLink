"""Virtual hardware. SimBase holds the state and builds reports; uhid.py exposes it as a hidraw node.

Reports are laid out like those of a real ClubSport DD+. Its descriptor was not captured, so ours is
written to fit them."""
import queue
import time

from ..device.hidraw import DeviceInfo
from ..protocol import rims
from ..protocol.devices import BaseType

AXES = (0x30, 0x32, 0x35, 0x31)  # X (steering), then throttle, brake and clutch, 16 bit
SMALL_AXES = (0x33, 0x34)  # Rx and Ry (joystick), 8 bit
HAT_CENTRED = 8
DIAL_BUTTONS = (23, 24)  # HID numbers, left and right
ROTARY_BUTTONS = (37, 38, 49, 50, 65, 66)  # left and right for rotaries 1 to 3
DEMO_STEP = 0.05  # seconds

DESCRIPTOR = bytes.fromhex(
    "05010904a101"  # joystick
    "8501"
    "0939" "15002507750495018142"  # hat
    "05091901297c150025017501957c" "8102"  # 124 buttons
    "05010930093209350931" "150027ffff0000751095048102"  # 4 axes, 16 bit
    "09330934" "1581257f750895028102"  # joystick, declared as signed
    "09360936" "150026ff0095028102"  # 2 sliders
    "95058103"  # rim id and firmware versions
    "c0"
    "0600ff0901a101"  # vendor collection
    "85ff0901150026ff007508953f8102"
    "c0")


class SimBase:
    """Default profile: ClubSport DD+ with ClubSport Steering Wheel RS, as captured.

    This base leaves out the firmware of its quick release."""

    def __init__(self, base_type=BaseType.CSDDPLUS, rim_id=0x14, base_fw=(2, 12, 3, 2),
                 motor_fw=(1, 0, 2, 2), wqr_fw=(0, 0, 0, 0), rim_fw=(4, 0, 0, 0)):
        self.base_type, self.rim_id = base_type, rim_id
        self.base_fw, self.motor_fw, self.wqr_fw, self.rim_fw = base_fw, motor_fw, wqr_fw, rim_fw
        self.pressed = set()  # HID button usages, 1..108
        self.axes = {0x30: 0x8000, 0x31: 0xFFFF, 0x32: 0xFFFF, 0x35: 0xFFFF}  # no pedals
        self.small_axes = {0x33: 0xFF, 0x34: 0}  # the joystick at rest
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
        r = bytearray(34)
        r[0] = 1
        bits = self.hat | sum(1 << (n + 3) for n in self.pressed)  # the hat takes the first 4 bits
        r[1:16] = bits.to_bytes(15, "little")
        r[16] = self.motor_fw[0]  # sits where the last buttons would be
        r[17:25] = b"".join(self.axes[a].to_bytes(2, "little") for a in AXES)
        r[25:27] = bytes(self.small_axes[a] for a in SMALL_AXES)
        r[27:30] = 0xFF, 0x00, 0x01  # always like this at rest
        r[30:34] = self.rim_id, self.rim_fw[0], *self.base_fw[:2]
        return bytes(r)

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
