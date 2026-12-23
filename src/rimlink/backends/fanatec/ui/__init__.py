"""The Fanatec pages. They only talk to the service, over MQTT."""
from pathlib import Path

from ....ui import Pages
from ..service import models
from . import state

HERE = Path(__file__).parent
PAGES = Pages(
    page=HERE / "qml" / "WheelPage.qml",
    catalogue=HERE / "i18n" / "fanatec_en.qm",
    topics=(models.HEALTH, models.ACCESS, models.DEVICE_INFO, models.ANGLE, models.BUTTONS, models.JOYSTICK,
            models.CHANGE, models.MPS, models.PARTS),
    health=models.HEALTH,
    requests=((models.IN_TOPIC, {"Action": "LoadDeviceList", "Message": "Refresh"}),
              (models.IN_TOPIC, {"Action": "SetPageContext", "Message": "home"})),
    initial=state.initial,
    apply=state.apply)
