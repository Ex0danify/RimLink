"""What the pages show, built from the service's messages. No Qt in here."""
from ..protocol import rims
from ..protocol.tuning import SETTINGS
from ..service import models

FLAGS = ("suv", "sdv", "elv", "erv", "ebrl", "ebrr")
NO_TUNING = {"readOnly": True, "settings": {}, "setup": -1, "standard": False, "torque": 0,
             "torqueCalculated": False, "tuningBlocked": "", "tuningLocked": "", "tuningError": "",
             "hasBackup": False}


def initial():
    encoders = {"r%d%sv" % (number, side): False for number in range(1, 5) for side in "lr"}
    return {"serviceOnline": False, "connected": False, "baseName": "", "firmware": "", "rimName": "",
            "hasAngle": False, "angle": 0, "maxAngle": 0, "lit": [], "joystick": [], "noPermission": False,
            "rim": 0, "hasDial": False, "rotaries": [],
            "monitorSaved": "", "monitorFolder": "", "monitorError": "",
            **NO_TUNING, **dict.fromkeys(FLAGS, False), **encoders}


def apply(state, topic, body):
    """Changes the state in place for one message."""
    if topic == models.HEALTH:
        if body.get("Status") == "offline":
            state.update(initial())
        else:
            state["serviceOnline"] = True
        return
    state["serviceOnline"] = True
    if topic == models.ACCESS:
        state["noPermission"] = bool(body.get("Denied"))
    elif topic == models.DEVICE_INFO:
        state.update(connected=bool(body.get("IsConnected")), baseName=body.get("Name") or "",
                     firmware=body.get("WheelBaseFirmwareVersion") or "")
        if not state["connected"]:
            state.update(NO_TUNING, rimName="", hasAngle=False, lit=[], joystick=[], rim=0, hasDial=False,
                         rotaries=[])
    elif topic == models.PARTS:
        if body.get("Rim") != state["rim"]:
            state.update(rim=body.get("Rim"), rotaries=[])
        state["hasDial"] = bool(body.get("Dial"))
        if body.get("Switches"):
            _show_rotaries(state, (1, 2, 3))
    elif topic == models.TUNING:
        _apply_tuning(state, body)
    elif topic == models.MONITOR_STATUS:
        state.update(monitorSaved=body.get("Saved") or "", monitorFolder=body.get("Folder") or "",
                     monitorError=body.get("Error") or "")
    elif topic == models.TORQUE:
        state["torque"] = body.get("CurrentMaxTorque") or 0
    elif topic == models.TUNING_STATUS:
        blocked = body.get("Blocked") or ""
        state.update(readOnly=bool(blocked), tuningBlocked=blocked, tuningLocked=body.get("Locked") or "",
                     tuningError=body.get("Error") or "",
                     hasBackup=bool(body.get("HasBackup")),
                     torqueCalculated=bool(body.get("TorqueCalculated")))
    elif topic == models.ANGLE:
        state.update(hasAngle=body.get("a") is not None, angle=body.get("a") or 0,
                     maxAngle=body.get("ma") or 0)
    elif topic == models.BUTTONS:
        state["lit"] = [button["buttonIndex"] for button in body.get("Buttons") or []]
    elif topic == models.JOYSTICK:
        state["joystick"] = [key for key, on in body.items() if on]
    elif topic == models.CHANGE:
        state.update({flag: bool(body.get(flag)) for flag in FLAGS}, rimName=rims.name_of(body.get("swt")))
    elif topic == models.MPS:
        state.update({key: bool(value) for key, value in body.items() if key.endswith("v")})
        # one that turns is there, even if the rim table does not say so
        _show_rotaries(state, [int(key[1]) for key, value in body.items() if key.endswith("v") and value])


def _apply_tuning(state, body):
    standard = bool(body.get("SimplifiedMode"))
    entries = body.get("StandardTuningSettings" if standard else "AdvancedTuningSettings")
    if not entries:
        state.update(settings={}, setup=-1, standard=False)
        return
    values, settings = entries[0], {}
    for name in SETTINGS:
        if values.get("Is%sVisible" % name):
            prefix = "Sen" if name == "SEN" else name
            settings[name] = {"value": values[name], "low": values.get(prefix + "Min", 0),
                              "high": values.get(prefix + "Max", 1),
                              "step": values.get(name + "TickerFrequency", 1)}
    state.update(settings=settings, setup=values["UserIndex"], standard=standard)


def _show_rotaries(state, numbers):
    state["rotaries"] = sorted({*state["rotaries"], *numbers})
