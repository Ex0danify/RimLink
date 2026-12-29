"""Service state and behaviour. Everything here runs on one thread."""
import json
import logging
import time
from pathlib import Path

from .... import __version__
from ....core import hid
from ....core.files import local_folder
from ....core.paths import config_dir
from ..protocol import leds, rims, sysreport, torque, tuning
from ..protocol.devices import product_name
from ..sdk.backup import Backups
from ..sdk.controls import ButtonNames, keys_of, kind_of
from ..sdk.inputs import HAT_CENTRED, RimInputs
from ..sdk.leds import LedStore, RevLeds
from ..sdk.tuning import TuningMenu
from . import models
from .guide import Guide
from .monitor import Monitor

# wheel bases in PC mode; only these three report a rotation range we can use
BASE_PIDS = {0x0001, 0x0002, 0x0004, 0x0005, 0x0006, 0x0007, 0x0011, 0x0020, 0x0197, 0x038E, 0x0E03}
DD_PIDS = {0x0006, 0x0007, 0x0020}
DD_MAX_ROTATION, LEGACY_ROTATION = 2520, 900
X, RX, RY, HAT = 0x30, 0x33, 0x34, 0x39
RIM_PAGES = ("home", "steeringwheel")
TUNING_PAGE = "wheelbase"
LED_PAGE = "revleds"
MONITOR_PAGE = "monitor"
ANGLE_PAGES = ("home", TUNING_PAGE)
RANGE_EVERY = 1.0  # seconds between reads of the rotation range
NO_EXPORT = {"Exported": "", "ExportFolder": "", "ExportError": ""}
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
    def __init__(self, key, device, tuning_menu, rev_leds):
        self.key, self.device, self.tuning, self.leds = key, device, tuning_menu, rev_leds
        self._range, self._range_due = None, 0.0
        self.fields = hid.input_fields(device.descriptor)
        self.numbered = any(self.fields)
        self.system = None
        self.module = 0
        self.rim = RimInputs(rims.NO_RIM)
        self.pressed = []
        self.seen = []  # every control used so far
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
            self.pressed, self.seen = [], []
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
        hat = hat if 0 <= hat < HAT_CENTRED else HAT_CENTRED
        self.rim.feed(pressed, hat, stick)
        self.pressed = keys_of(pressed, hat)
        self.seen += [key for key in self.pressed if key not in self.seen]
        self.x = axes.get(X, self.x)
        if len(report) == 34 and report[30] != 0xFF:
            self.metal_release = not report[29] & 0x40

    def max_torque(self):
        menu, report, system = self.tuning.menu, self.tuning.report, self.system
        if not (menu and report and system):
            return 0.0
        share = min(1.0, tuning.decode("FFB", report, menu) * tuning.decode("FOR", report, menu) / 10000)
        scaling = tuning.decode("FFS", report, menu)
        value = torque.calculated(system, share, scaling, self.rim.rim.id, self.metal_release)
        return round(system.max_torque if value is None else value, 2)


class Service:
    def __init__(self, publish, send=None, folder=None):
        """`send(key, report)` must not block. Without it the service is read-only."""
        self._publish = publish
        self._send_report = send
        self._folder = Path(folder) if folder else config_dir()
        self._names = None
        self._names_failed = False
        self._export = NO_EXPORT
        self._backups = {}  # kept when the base is replugged
        self.page = "home"
        self.base = None
        self.denied = False
        self._telemetry = None
        self._sent = {}
        # why something is sent to the device, for recordings
        self.cause = ""
        self._context = self._tuning_cause = "startup"
        self.monitor = Monitor(lambda topic, body: self._publish(topic, body))
        self.guide = Guide(self.monitor, self._guide_read)
        self._attached = {}  # key -> product id, of everything that is read

    def device_added(self, key, device):
        """Returns True if this device became the wheel base."""
        if self.base or device.info.pid not in BASE_PIDS:
            return False
        writable = device.writable and self._send_report is not None

        def send_tuning(report):
            self._emit(key, report, self._tuning_cause)

        def send_leds(report):
            self._emit(key, report, self._led_cause())

        menu = TuningMenu(send_tuning, writable)
        self.base = Base(key, device, menu, RevLeds(send_leds, writable))
        self.base.leds.follow(self._telemetry)
        if writable:
            self._tuning_cause = "connected"
            for command in tuning.DESCRIBE:
                self._emit(key, command, "connected")
            menu.read()
        self.publish_all()
        return True

    def attached(self, key, pid):
        """Any Fanatec device that is being read, the wheel base included."""
        self._attached[key] = pid
        self._publish_guide()

    def detached(self, key):
        self._attached.pop(key, None)
        self._publish_guide()

    def _guide_read(self):
        if self.base:
            self._tuning_cause = "GuideDone"
            self.base.tuning.read()

    def _guide_action(self, action, values):
        if action == "GuideStart":
            self.guide.start(local_folder(values["Folder"]), values["Parts"])
        elif action == "GuideDone":
            self.guide.done(str(values.get("Note", "")))
        elif action == "GuideSkip":
            self.guide.skip(str(values.get("Note", "")))
        elif action == "GuideStop":
            self.guide.stop()

    def _publish_guide(self, force=False):
        devices = [product_name(pid).split(" (")[0] for pid in self._attached.values()]
        self._send(models.GUIDE, {**self.guide.status(), "Devices": devices}, force)

    def _emit(self, key, report, cause):
        self.cause = cause
        self._send_report(key, report)

    def _led_cause(self):
        rev_leds = self.base.leds
        if rev_leds.is_testing:
            return "RevLedsTest"
        if not rev_leds.driving.is_idle:
            return "RevLedsTry"
        return "telemetry" if rev_leds.is_live else self._context  # what switched them off

    def close(self):
        """Hands the lights back before the service ends."""
        self._context = "shutdown"
        if self.base:
            self.base.leds.follow(None)
            self.base.leds.stop()

    def telemetry(self, telemetry):
        """News from the running game, or None once it is gone."""
        self._telemetry = telemetry
        self._context = "telemetry"
        if self.base:
            self.base.leds.follow(telemetry)

    def device_removed(self, key):
        if self.base and self.base.key == key:
            self.base = None
            self.publish_all()

    def report(self, key, data):
        if not self.base or self.base.key != key:
            return
        system = sysreport.parse(data)
        if system:
            wheel = self.base.rim
            if self.base.apply_system(system):
                self._identify(system)
                if self.base.rim is not wheel:
                    self._fit_leds()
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
            self._backups[key] = Backups(self._folder / "backups", *key)
        self.base.tuning.identify(menu, base_type, self._backups[key])

    def _fit_leds(self):
        rim, module = self.base.rim.rim, self.base.module
        layout = leds.layout_for(rim.id, module)
        code = rim.code + ("-" + rims.MODULES[module] if module in rims.MODULES and module else "")
        store = layout and LedStore(self._folder / "leds", code, layout, self.base.device.info.virtual)
        self.base.leds.fit(layout, store)
        self._publish_leds()

    def write_failed(self, key, report=b""):
        if not self.base or self.base.key != key:
            return
        if leds.is_command(report):
            self.base.leds.send_failed()
            self._publish_leds()
        else:
            self.base.tuning.send_failed()
            self._publish_tuning()

    def tick(self):
        if self.base:
            if self.base.tuning.is_busy:
                self.base.tuning.tick()
                self._publish_tuning()
            self.base.leds.tick()
            self.base.rim.expire()
            self._publish_live()
        self.monitor.tick()
        self._publish_guide()  # the monitor page can end a recording too

    def message(self, payload):
        """An action from the UI."""
        try:
            body = json.loads(payload)
            action, message = body["Action"], body.get("Message")
        except (ValueError, KeyError, TypeError):
            log.warning("unreadable message")
            return
        self._context = str(action)
        if action == "LoadDeviceList":
            self._read_tuning()
            self.publish_all()
        elif action == "SetPageContext" and isinstance(message, str):
            self.page = message
            self.monitor.open(message == MONITOR_PAGE)
            if self.base and message != LED_PAGE:
                self.base.leds.stop()
            self._publish_leds(force=message == LED_PAGE)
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
        elif action.startswith("RevLeds"):
            try:
                self._led_action(action, json.loads(message))
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                log.warning("unusable values for %s", action)
            self._publish_leds()
        elif action.startswith("Guide"):
            try:
                self._guide_action(action, json.loads(message))
            except (ValueError, KeyError, TypeError, AttributeError):
                log.warning("unusable values for %s", action)
            self._publish_guide()
        elif action.startswith("Monitor"):
            try:
                self._monitor_action(action, json.loads(message))
            except (ValueError, KeyError, TypeError, AttributeError):
                log.warning("unusable values for %s", action)
        elif action in ("ControlName", "ControlForget", "ControlsClear", "ControlsExport"):
            try:
                self._controls_action(action, json.loads(message))
            except (ValueError, KeyError, TypeError, AttributeError):
                log.warning("unusable values for %s", action)
            self._publish_controls()
        else:
            log.info("ignored action %s", action)

    def _monitor_action(self, action, values):
        if action == "MonitorInputs":
            self.monitor.show_inputs(bool(values["Show"]))
        elif action == "MonitorSave":
            self.monitor.save(values["Folder"])
        elif action == "MonitorRecord":
            self.monitor.record(values["Folder"])
        elif action == "MonitorStop":
            self.monitor.stop()
        elif action == "MonitorMark":
            self.monitor.mark(values["Note"])

    def _led_action(self, action, values):
        if not self.base:
            return
        rev_leds = self.base.leds
        if action == "RevLedsChange":
            light = values.get("Light")
            rev_leds.change(values["Name"], whole_number(values["Value"]),
                            None if light is None else whole_number(light), values.get("Gear"))
        elif action == "RevLedsTry":
            read = {"Revs": ("revs", whole_number), "Gear": ("gear", str), "InPits": ("in_pits", bool),
                    "Limiter": ("limiter", bool)}
            rev_leds.drive(**{read[key][0]: read[key][1](value) for key, value in values.items()})
        elif action == "RevLedsTest":
            rev_leds.test()
        elif action == "RevLedsReset":
            rev_leds.reset()
        elif action == "RevLedsAllow":
            rev_leds.allow()

    def _controls_action(self, action, values):
        if not self.base:
            return
        if action == "ControlsClear":
            self.base.seen = []
            return
        names = self._names_for_rim()
        if not names:
            return
        if action == "ControlsExport":
            self._export_names(names, local_folder(values["Folder"]))
            return
        try:
            if action == "ControlName":
                names.set(values["Key"], values["Label"], values["X"], values["Y"])
            else:
                names.forget(values["Key"])
            self._names_failed = False
            self._export = NO_EXPORT
        except OSError as error:
            log.warning("cannot save the button names: %s", error)
            self._names_failed = True

    def _export_names(self, names, folder):
        base = self.base
        try:
            path = names.export(folder, base.rim.rim.name, base.seen,
                                module=rims.MODULES.get(base.module, "unknown"), rimlink=__version__)
            self._export = {"Exported": str(path), "ExportFolder": folder.as_uri(), "ExportError": ""}
        except OSError as error:
            self._export = {**NO_EXPORT, "ExportError": error.strerror or str(error)}

    def _names_for_rim(self):
        """Returns None if we do not know the rim."""
        rim = self.base.rim.rim
        if rim.id <= 1:
            return None
        if not self._names or self._names.code != rim.code:
            self._names = ButtonNames(self._folder / "buttons", rim.code, self.base.device.info.virtual)
            self._names_failed = False
            self._export = NO_EXPORT
        return self._names

    def _read_tuning(self):
        if self.base and self.base.tuning.report is None:
            self._tuning_cause = self._context
            self.base.tuning.read()

    def _tuning_action(self, action, message):
        if not self.base:
            return
        menu = self.base.tuning
        self._tuning_cause = action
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
        self._publish_leds(force=True)
        self._publish_guide(force=True)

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
        locked = menu.locked
        self._send(models.TUNING, models.tuning_model(menu.menu, menu.report, menu.base_type, locked is None,
                                                      base.rim.rim is not rims.NO_RIM), force)
        self._send(models.TORQUE, {"CurrentMaxTorque": base.max_torque(),
                                   "IsHighTorqueMode": bool(system and torque.is_high(system))}, force)
        self._send(models.TUNING_STATUS, {
            "Blocked": menu.blocked, "Locked": locked, "Error": menu.error,
            "HasBackup": menu.backup is not None}, force)

    def _publish_leds(self, force=False):
        if self.base:
            self._send(models.REV_LEDS, models.rev_leds(self.base.leds), force)

    def _publish_live(self):
        if self.page == LED_PAGE:  # a game changes the lights all the time
            self._publish_leds()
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
        self._publish_controls(force)
        self._send(models.BUTTONS, {"Buttons": [{"buttonIndex": i} for i in rim.lit]}, force)
        self._send(models.INPUTS, dict.fromkeys(models.PADDLES, 0.0), force)
        self._send(models.MPS, {**rim.encoders(), **mps}, force)
        self._send(models.JOYSTICK, dict(rim.joystick), force)
        self._send(models.CHANGE, {**rim.flags, "swt": rim.rim.id}, force)

    def _publish_controls(self, force=False):
        if not self.base:
            return
        base, names = self.base, self._names_for_rim()
        caps, entries = base.rim.rim.caps, names.entries if names else {}
        nothing = {"label": "", "x": None, "y": None}
        controls = [{"key": key, "kind": kind_of(key, caps), "on": key in base.pressed,
                     "seen": key in base.seen, **entries.get(key, nothing)}
                    for key in dict.fromkeys((*base.seen, *entries))]
        self._send(models.CONTROLS, {
            "Controls": controls, "CanName": names is not None, "Failed": self._names_failed,
            "Joystick": "AnalogJoystick" in caps, **self._export}, force)
