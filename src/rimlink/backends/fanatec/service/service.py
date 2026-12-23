"""Service state and behaviour. Everything here runs on one thread and never touches a device."""
import json
import logging
import time

from .... import __version__
from ....core import hid
from ..protocol import rims, sysreport
from ..sdk.inputs import HAT_CENTRED, RimInputs
from . import models

# wheel bases in PC mode; only these three report a rotation range we can use
BASE_PIDS = {0x0001, 0x0002, 0x0004, 0x0005, 0x0006, 0x0007, 0x0011, 0x0020, 0x0197, 0x038E, 0x0E03}
DD_PIDS = {0x0006, 0x0007, 0x0020}
DD_MAX_ROTATION, LEGACY_ROTATION = 2520, 900
X, RX, RY, HAT = 0x30, 0x33, 0x34, 0x39
RIM_PAGES = ("home", "steeringwheel")
ANGLE_PAGES = ("home", "wheelbase")
RANGE_EVERY = 1.0  # seconds between reads of the rotation range
log = logging.getLogger(__name__)


def steering_angle(x, pid, sensitivity):
    """Returns the angle in degrees and the largest angle to each side, like the original."""
    if pid not in DD_PIDS:
        rotation = LEGACY_ROTATION
    elif not sensitivity:
        return None, 0
    else:
        rotation = 1080 if sensitivity >= DD_MAX_ROTATION + 10 else sensitivity  # 2530 means auto
    return int(((rotation // 2 * x) / 65535.0 - rotation / 4.0) * 2.0), rotation // 2


class Base:
    def __init__(self, key, device):
        self.key, self.device = key, device
        self._range, self._range_due = None, 0.0
        self.fields = hid.input_fields(device.descriptor)
        self.numbered = any(self.fields)
        self.system = None
        self.module = 0
        self.rim = RimInputs(rims.NO_RIM)
        self.x = None

    def sensitivity(self):
        if time.monotonic() >= self._range_due:
            self._range_due = time.monotonic() + RANGE_EVERY
            # a virtual hidraw node has no driver that could tell us
            self._range = self.device.sensitivity() or (1080 if self.device.info.virtual else None)
        return self._range

    def apply_system(self, system):
        """Returns True if something changed."""
        if system == self.system:
            return False
        rim = rims.lookup(system.rim_id, system.button_module)
        if rim != self.rim.rim or system.button_module != self.module:
            self.module = system.button_module
            self.rim = RimInputs(rim, self.module)
        self.system = system
        return True

    def apply_input(self, report):
        fields = self.fields.get(report[0] if self.numbered and report else 0, [])
        buttons = [f for f in fields if f.page == hid.BUTTON_PAGE]
        if not buttons:
            return
        axes = {f.usage: f.read(report) for f in fields if f.page == hid.DESKTOP_PAGE}
        pressed = frozenset(f.usage - 1 for f in buttons if f.read(report))
        hat = axes.get(HAT, HAT_CENTRED)
        # the joystick counts from 0 to 255 even if the descriptor calls it signed
        stick = (axes[RX] & 0xFF, axes[RY] & 0xFF) if RX in axes and RY in axes else None
        self.rim.feed(pressed, hat if 0 <= hat < HAT_CENTRED else HAT_CENTRED, stick)
        self.x = axes.get(X, self.x)


class Service:
    def __init__(self, publish):
        self._publish = publish
        self.page = "home"
        self.base = None
        self.denied = False
        self._sent = {}

    def device_added(self, key, device):
        """Returns True if this device became the wheel base."""
        if self.base or device.info.pid not in BASE_PIDS:
            return False
        self.base = Base(key, device)
        self.publish_all()
        return True

    def device_removed(self, key):
        if self.base and self.base.key == key:
            self.base = None
            self.publish_all()

    def report(self, key, data):
        if not self.base or self.base.key != key:
            return
        system = sysreport.parse(data)
        if system:
            if self.base.apply_system(system):
                self._publish_device()
                self._publish_rim()
        else:
            self.base.apply_input(data)
            self._publish_live()

    def tick(self):
        if self.base:
            self.base.rim.expire()
            self._publish_live()

    def message(self, payload):
        """An action from the UI. Anything that would change the device is ignored."""
        try:
            body = json.loads(payload)
            action, message = body["Action"], body.get("Message")
        except (ValueError, KeyError, TypeError):
            log.warning("unreadable message")
            return
        if action == "LoadDeviceList":
            self.publish_all()
        elif action == "SetPageContext" and isinstance(message, str):
            self.page = message
            if message in RIM_PAGES:
                self._publish_rim(force=True)
            if message in ANGLE_PAGES:
                self._publish_angle(force=True)
        else:
            log.info("ignored action %s (read-only)", action)

    def set_denied(self, denied):
        """A device is there but we may not read it."""
        self.denied = denied
        self._send(models.ACCESS, {"Denied": denied})

    def publish_all(self):
        self._send(models.ACCESS, {"Denied": self.denied}, force=True)
        self._publish_device(force=True)
        self._publish_angle(force=True)
        self._publish_rim(force=True)

    def _send(self, topic, body, force=False):
        if force or self._sent.get(topic) != body:
            self._sent[topic] = body
            self._publish(topic, body)

    def _publish_device(self, force=False):
        system = self.base.system if self.base else None
        info = models.device_info(__version__, system, connected=self.base is not None)
        self._send(models.DEVICE_INFO, info, force)
        self._send(models.DRIVER_VERSION, models.driver_version(info), force)

    def _publish_live(self):
        if self.page in ANGLE_PAGES:
            self._publish_angle()
        if self.page in RIM_PAGES:
            self._publish_rim()

    def _publish_angle(self, force=False):
        angle, largest = None, 0
        base = self.base
        if base and base.x is not None:
            angle, largest = steering_angle(base.x, base.device.info.pid, base.sensitivity())
        self._send(models.ANGLE, {"a": angle, "ma": largest}, force)

    def _publish_rim(self, force=False):
        if not self.base:
            return
        rim = self.base.rim
        mps = dict.fromkeys("r1m r1 r2m r2 r3m r3".split(), 0)
        self._send(models.PARTS, {"Rim": rim.rim.id, "Dial": "RotaryEncoder" in rim.rim.caps,
                                  "Switches": "MultiPositionSwitch" in rim.rim.caps}, force)
        self._send(models.BUTTONS, {"Buttons": [{"buttonIndex": i} for i in rim.lit]}, force)
        self._send(models.INPUTS, dict.fromkeys(models.PADDLES, 0.0), force)
        self._send(models.MPS, {**rim.encoders(), **mps}, force)
        self._send(models.JOYSTICK, dict(rim.joystick), force)
        self._send(models.CHANGE, {**rim.flags, "swt": rim.rim.id}, force)
