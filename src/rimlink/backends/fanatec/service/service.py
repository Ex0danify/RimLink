"""Service state and behaviour. Everything here runs on one thread."""
import json
import logging
import time

from .... import __version__
from ....core import hid
from ..protocol import rims, sysreport, torque, tuning
from ..sdk.backup import Backups, default_folder
from ..sdk.inputs import HAT_CENTRED, RimInputs
from ..sdk.tuning import TuningMenu
from . import models
from .monitor import Monitor

# wheel bases in PC mode; only these three report a rotation range we can use
BASE_PIDS = {0x0001, 0x0002, 0x0004, 0x0005, 0x0006, 0x0007, 0x0011, 0x0020, 0x0197, 0x038E, 0x0E03}
DD_PIDS = {0x0006, 0x0007, 0x0020}
DD_MAX_ROTATION, LEGACY_ROTATION = 2520, 900
X, RX, RY, HAT = 0x30, 0x33, 0x34, 0x39
RIM_PAGES = ("home", "steeringwheel")
TUNING_PAGE = "wheelbase"
MONITOR_PAGE = "monitor"
ANGLE_PAGES = ("home", TUNING_PAGE)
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


def whole_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise ValueError("not a whole number")
    return int(value)


class Base:
    def __init__(self, key, device, tuning_menu):
        self.key, self.device, self.tuning = key, device, tuning_menu
        self._range, self._range_due = None, 0.0
        self.fields = hid.input_fields(device.descriptor)
        self.numbered = any(self.fields)
        self.system = None
        self.module = 0
        self.rim = RimInputs(rims.NO_RIM)
        self.x = None
        self.metal_release = True

    def sensitivity(self):
        if self.tuning.menu and self.tuning.report:
            return tuning.decode("SEN", self.tuning.report, self.tuning.menu)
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
        if len(report) == 34 and report[30] != 0xFF:
            self.metal_release = not report[29] & 0x40

    def max_torque(self):
        """Returns Nm and whether we had to calculate it."""
        menu, report, system = self.tuning.menu, self.tuning.report, self.system
        if not (menu and report and system):
            return 0.0, False
        share = min(1.0, tuning.decode("FFB", report, menu) * tuning.decode("FOR", report, menu) / 10000)
        value = torque.reported(system, share)
        if value is not None:
            return value, False
        scaling = tuning.decode("FFS", report, menu)
        value = torque.calculated(system, share, scaling, self.rim.rim.id, self.metal_release)
        return round(value or 0.0, 2), value is not None


class Service:
    def __init__(self, publish, send=None, folder=None):
        """`send(key, report)` must not block. Without it the service is read-only."""
        self._publish = publish
        self._send_report = send
        self._folder = folder or default_folder()
        self._backups = {}  # kept when the base is replugged
        self.page = "home"
        self.base = None
        self.denied = False
        self._sent = {}
        self.monitor = Monitor(lambda topic, body: self._publish(topic, body))

    def device_added(self, key, device):
        """Returns True if this device became the wheel base."""
        if self.base or device.info.pid not in BASE_PIDS:
            return False
        writable = device.writable and self._send_report is not None
        menu = TuningMenu(lambda report: self._send_report(key, report), writable)
        self.base = Base(key, device, menu)
        if writable:
            for command in tuning.DESCRIBE:
                self._send_report(key, command)
            menu.read()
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
                self._identify(system)
                self._publish_device()
                self._publish_rim()
                self._publish_tuning()
        elif tuning.is_report(data):
            self.base.tuning.feed(data)
            self._publish_tuning()
        else:
            self.base.apply_input(data)
            self._publish_live()

    def _identify(self, system):
        info, base_type = self.base.device.info, system.base_type
        menu = tuning.menu_for(info.pid, system)
        name = ("virtual-" if info.virtual else "") + system.base_type_name.lower()
        key = (name, system.base_fw)
        if key not in self._backups:
            self._backups[key] = Backups(self._folder, *key)
        self.base.tuning.identify(menu, base_type, self._backups[key])

    def write_failed(self, key):
        if self.base and self.base.key == key:
            self.base.tuning.send_failed()
            self._publish_tuning()

    def tick(self):
        if self.base:
            if self.base.tuning.is_busy:
                self.base.tuning.tick()
                self._publish_tuning()
            self.base.rim.expire()
            self._publish_live()
        self.monitor.tick()

    def message(self, payload):
        """An action from the UI."""
        try:
            body = json.loads(payload)
            action, message = body["Action"], body.get("Message")
        except (ValueError, KeyError, TypeError):
            log.warning("unreadable message")
            return
        if action == "LoadDeviceList":
            self._read_tuning()
            self.publish_all()
        elif action == "SetPageContext" and isinstance(message, str):
            self.page = message
            self.monitor.open(message == MONITOR_PAGE)
            if message in RIM_PAGES:
                self._publish_rim(force=True)
            if message in ANGLE_PAGES:
                self._publish_angle(force=True)
            if message == TUNING_PAGE:
                self._read_tuning()
                self._publish_tuning(force=True)
        elif action == "TuningMenuRefresh":
            self._publish_tuning(force=True)
        elif action in ("TuningSettings", "TuningIndexChanged", "TuningRestore", "TuningAllow"):
            try:
                self._tuning_action(action, message)
            except (ValueError, TypeError, OverflowError):
                log.warning("unusable values for %s", action)
            self._publish_tuning()
        elif action in ("MonitorInputs", "MonitorSave"):
            try:
                values = json.loads(message)
                if action == "MonitorSave":
                    self.monitor.save(values["Folder"])
                else:
                    self.monitor.show_inputs(bool(values["Show"]))
            except (ValueError, KeyError, TypeError, AttributeError):
                log.warning("unusable values for %s", action)
        else:
            log.info("ignored action %s", action)

    def _read_tuning(self):
        if self.base and self.base.tuning.report is None:
            self.base.tuning.read()

    def _tuning_action(self, action, message):
        if not self.base:
            return
        menu = self.base.tuning
        if action == "TuningRestore":
            menu.restore()
            return
        if action == "TuningAllow":
            if menu.blocked == "unconfirmed":
                menu.allow()
            return
        body = json.loads(message) if isinstance(message, str) else message
        if not isinstance(body, dict):
            raise ValueError("not an object")
        numbers = {key: whole_number(body[key]) for key in body
                   if key in (*tuning.SETTINGS, "UserIndex", "UserSetupIndex", "SimplifiedMode")}
        if action == "TuningSettings":
            setup = numbers.pop("UserIndex", None)
            menu.change(numbers, setup)
        else:
            standard = numbers.get("SimplifiedMode")
            menu.select(numbers.get("UserSetupIndex"), None if standard is None else bool(standard))

    def set_denied(self, denied):
        """A device is there but we may not read it."""
        self.denied = denied
        self._send(models.ACCESS, {"Denied": denied})

    def publish_all(self):
        self._send(models.ACCESS, {"Denied": self.denied}, force=True)
        self._publish_device(force=True)
        self._publish_angle(force=True)
        self._publish_rim(force=True)
        self._publish_tuning(force=True)

    def _send(self, topic, body, force=False):
        if force or self._sent.get(topic) != body:
            self._sent[topic] = body
            self._publish(topic, body)

    def _publish_device(self, force=False):
        system = self.base.system if self.base else None
        info = models.device_info(__version__, system, connected=self.base is not None)
        self._send(models.DEVICE_INFO, info, force)
        self._send(models.DRIVER_VERSION, models.driver_version(info), force)

    def _publish_tuning(self, force=False):
        base = self.base
        if not base:
            self._send(models.TUNING, models.tuning_model(), force)
            return
        menu, system = base.tuning, base.system
        value, is_calculated = base.max_torque()
        locked = menu.locked
        self._send(models.TUNING, models.tuning_model(menu.menu, menu.report, menu.base_type, locked is None,
                                                      base.rim.rim is not rims.NO_RIM), force)
        self._send(models.TORQUE, {"CurrentMaxTorque": value,
                                   "IsHighTorqueMode": bool(system and torque.is_high(system))}, force)
        self._send(models.TUNING_STATUS, {
            "Blocked": menu.blocked, "Locked": locked, "Error": menu.error,
            "HasBackup": menu.backup is not None, "TorqueCalculated": is_calculated}, force)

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
