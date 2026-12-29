"""The Fanatec pages. They only talk to the service, over MQTT."""
import json
from pathlib import Path

from ....ui import Page, Pages
from .. import checks
from ..service import models
from . import state

HERE = Path(__file__).parent


def page(title, source, context, needs_device=True, look=None):
    opened = {"Action": "SetPageContext", "Message": context}
    return Page(title, HERE / "qml" / source, (models.IN_TOPIC, opened), needs_device, look)


def action(name, values):
    return models.IN_TOPIC, {"Action": name, "Message": json.dumps(values)}


PAGES = Pages(
    pages=(page("home", "HomePage.qml", "home"), page("tuning", "TuningPage.qml", "wheelbase"),
           page("revLeds", "LedPage.qml", "revleds"),
           page("buttons", "ButtonsPage.qml", "steeringwheel"),
           page("monitor", "MonitorPage.qml", "monitor", needs_device=False),
           page("guide", "GuidePage.qml", "guide", needs_device=False),
           page("checks", "ChecksPage.qml", "checks", needs_device=False, look=checks.run)),
    catalogue=HERE / "i18n" / "fanatec_en.qm",
    topics=(models.HEALTH, models.ACCESS, models.DEVICE_INFO, models.ANGLE, models.CONTROLS, models.JOYSTICK,
            models.CHANGE, models.TUNING, models.TORQUE, models.TUNING_STATUS, models.REV_LEDS,
            models.MONITOR_STATUS, models.GUIDE),
    streams=(models.MONITOR,),
    moving=(models.ANGLE, models.CONTROLS, models.JOYSTICK),
    health=models.HEALTH,
    requests=((models.IN_TOPIC, {"Action": "LoadDeviceList", "Message": "Refresh"}),),
    initial=state.initial,
    apply=state.apply,
    action=action)
