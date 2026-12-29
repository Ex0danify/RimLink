"""What the pages show, built from the service's messages. No Qt in here."""
from ..protocol import leds, rims
from ..protocol.tuning import SETTINGS
from ..sdk.leds import GEARS, INTERVALS
from ..service import models

NO_TUNING = {"readOnly": True, "settings": {}, "setup": -1, "standard": False, "torque": 0,
             "highTorque": False, "tuningBlocked": "", "tuningLocked": "", "tuningError": "",
             "hasBackup": False}
NO_CONTROLS = {"controls": [], "canName": False, "namesFailed": False, "hasJoystick": False, "joystick": [],
               "namesExported": "", "exportFolder": "", "exportError": ""}
NO_LEDS = {"leds": {"steps": 0, "lamps": 0, "choices": 0, "hasBrightness": False, "fixed": [], "shown": [],
                    "testing": False, "blocked": "", "error": "", "settings": {}, "gear": "N",
                    "inPits": False, "limiter": False, "game": ""}}
PALETTE = ["#%02x%02x%02x" % colour for colour in leds.PALETTE]


def initial():
    return {"serviceOnline": False, "connected": False, "baseName": "", "firmware": "", "rimName": "",
            "hasAngle": False, "angle": 0, "maxAngle": 0, "noPermission": False,
            "monitorSaved": "", "monitorFolder": "", "monitorError": "", "monitorRecording": False,
            "guideRunning": False, "guidePart": "", "guideText": "", "guideNumber": 0, "guideTotal": 0,
            "guideDevices": [],
            "palette": PALETTE, "intervals": list(INTERVALS), "gears": list(GEARS),
             **NO_TUNING, **NO_CONTROLS, **NO_LEDS}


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
            state.update({**NO_TUNING, **NO_CONTROLS, **NO_LEDS}, rimName="", hasAngle=False)
    elif topic == models.CONTROLS:
        state.update(controls=body.get("Controls") or [], canName=bool(body.get("CanName")),
                     namesFailed=bool(body.get("Failed")), hasJoystick=bool(body.get("Joystick")),
                     namesExported=body.get("Exported") or "", exportFolder=body.get("ExportFolder") or "",
                     exportError=body.get("ExportError") or "")
    elif topic == models.REV_LEDS:
        state["leds"] = {
            "steps": body.get("Steps") or 0, "lamps": body.get("Lamps") or 0,
            "choices": body.get("Choices") or 0, "hasBrightness": bool(body.get("HasBrightness")),
            "fixed": body.get("FixedColours") or [], "shown": body.get("Shown") or [],
            "testing": bool(body.get("Testing")), "blocked": body.get("Blocked") or "",
            "error": body.get("Error") or "", "settings": body.get("Settings") or {},
            "gear": body.get("Gear") or "N", "inPits": bool(body.get("InPits")),
            "limiter": bool(body.get("Limiter")), "game": body.get("Game") or ""}
    elif topic == models.TUNING:
        _apply_tuning(state, body)
    elif topic == models.MONITOR_STATUS:
        state.update(monitorSaved=body.get("Saved") or "", monitorFolder=body.get("Folder") or "",
                     monitorError=body.get("Error") or "", monitorRecording=bool(body.get("Recording")))
    elif topic == models.GUIDE:
        state.update(guideRunning=bool(body.get("Running")), guidePart=body.get("Part") or "",
                     guideText=body.get("Text") or "", guideNumber=body.get("Number") or 0,
                     guideTotal=body.get("Total") or 0, guideDevices=body.get("Devices") or [])
    elif topic == models.TORQUE:
        state.update(torque=body.get("CurrentMaxTorque") or 0, highTorque=bool(body.get("IsHighTorqueMode")))
    elif topic == models.TUNING_STATUS:
        blocked = body.get("Blocked") or ""
        state.update(readOnly=bool(blocked), tuningBlocked=blocked, tuningLocked=body.get("Locked") or "",
                     tuningError=body.get("Error") or "",
                     hasBackup=bool(body.get("HasBackup")))
    elif topic == models.ANGLE:
        state.update(hasAngle=body.get("a") is not None, angle=body.get("a") or 0,
                     maxAngle=body.get("ma") or 0)
    elif topic == models.JOYSTICK:
        state["joystick"] = [key for key, on in body.items() if on]
    elif topic == models.CHANGE:
        state["rimName"] = rims.name_of(body.get("swt"))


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
