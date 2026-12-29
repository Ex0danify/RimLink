"""The message bodies, with the key names of the original."""
from ..protocol import tuning
from ..protocol.devices import BaseType

IN_TOPIC = "UI_HW_FanatecService_POST"
HEALTH = "SW_UI_HealthCheck_GET"
DEVICE_INFO = "HW_UI_DeviceInfo_GET"
DRIVER_VERSION = "HW_UI_DriverVersion_GET"
ANGLE = "HW_UI_CalibrationAngle_GET"
BUTTONS = "HW_UI_SteeringButtons_GET"
INPUTS = "HW_UI_SteeringInputs_GET"
MPS = "HW_UI_SteeringMps_GET"
JOYSTICK = "HW_UI_SteeringJoystick_GET"
CHANGE = "HW_UI_SteeringChange_GET"
TUNING = "HW_UI_TuningsSettings_GET"
TORQUE = "HW_UI_MaxTorque_GET"
ACCESS = "RL_UI_DeviceAccess_GET"  # our own, the original has nothing like it
CONTROLS = "RL_UI_Controls_GET"  # our own
TUNING_STATUS = "RL_UI_TuningStatus_GET"  # our own
REV_LEDS = "RL_UI_RevLeds_GET"  # our own
MONITOR = "RL_UI_Monitor_GET"  # our own
MONITOR_STATUS = "RL_UI_MonitorStatus_GET"  # our own
GUIDE = "RL_UI_Guide_GET"  # our own

DEVICE_KEYS = (
    "Name DeviceID DeviceIDPedals DeviceIDShifter DeviceIDHandBrake WheelBaseType PedalsType ShifterType "
    "HandBrakeType DeviceName AppVersion IsConnected Mode WheelTypeID BaseTypeID WTID BTID Series "
    "FirmwareVersionUsbHandbrake FirmwareVersionUsbShifter FirmwareVersionUsbPedals "
    "FirmwareVersionWheelBaseWQR FirmwareVersionWheelRimButtonModule FirmwareVersionSteeringWheelHub "
    "IsFirmwareVersionUpdateAvailable WheelBaseFirmwareVersion WirelessQuickReleasefirmwareVersion "
    "PCDriverVersion WheelBaseVersion WheelMotorVersion IsBoostKitConnected IsWheelBaseCSWV2Compatible "
    "IsCswV2CompatEnabled IsPedalsConnectedViaWB IsPcCompModeSupported IsPcCompMode").split()
DRIVER_KEYS = ("FirmwareVersionUsbHandbrake FirmwareVersionUsbShifter FirmwareVersionUsbPedals "
               "FirmwareVersionWheelBaseWQR FirmwareVersionWheelRimButtonModule "
               "FirmwareVersionSteeringWheelHub AppVersion IsFirmwareVersionUpdateAvailable").split()
STANDARD_SETTINGS = "SEN FFB NDP FUL DRI FFS".split()
OTHER_BYTES = {"CPC": 26, "BPC": 25, "TPC": 27, "ROT": 24, "BIL": 23}
# always false in the original
UNUSED_FLAGS = ("IsTestBaseRevLedVisible IsCalMotorSensorVisible IsOnHighTorqueMode IsWheelBasePodiumDD "
                "IsControlsEnabled IsBaseRevStripeDisabled IsWheelRimConnected").split()
PADDLES = "btR cbpR hbR apR btL cbpL hbL apL".split()

# only the ClubSport DD+ values are confirmed by a capture of the original app
BASES = {
    BaseType.CSLDD: {"Name": "CSL DD Wheel Base", "WTID": "17", "Series": "CSL"},
    BaseType.CSDD: {"Name": "DD Wheel Base", "Series": "ClubSport"},
    BaseType.CSDDPLUS: {"Name": "DD+ Wheel Base", "WTID": "19", "Series": "ClubSport",
                        "WheelTypeID": "FS_WHEEL_TYPE_CSDD", "BaseTypeID": "FS_WHEEL_BASETYPE_CSDDPLUS"},
}


def device_info(app_version, system=None, connected=True):
    info = dict.fromkeys(DEVICE_KEYS)
    for key in DEVICE_KEYS:
        if key.startswith("Is"):
            info[key] = False
        elif key.endswith("Type") and key != "WheelTypeID":
            info[key] = 0
    info.update(AppVersion=app_version, IsConnected=connected, Mode="PC")
    if not connected:
        return info
    info["Name"] = "Fanatec Wheel Base"
    if system:
        info.update(BASES.get(system.base_type, {}))
        info.update(
            BTID=str(int(system.base_type)),
            WheelBaseFirmwareVersion=system.base_fw, WheelBaseVersion=system.base_fw,
            FirmwareVersionWheelBaseWQR=system.wqr_fw,
            FirmwareVersionWheelRimButtonModule=system.button_module_fw.split(".")[0],
            FirmwareVersionSteeringWheelHub=system.rim_fw.split(".")[0])
    return info


def driver_version(info):
    return {"DriverVersion": info["PCDriverVersion"], **{key: info[key] for key in DRIVER_KEYS}}


def rev_leds(rev_leds):
    layout = rev_leds.layout
    body = {"Blocked": rev_leds.blocked, "Error": rev_leds.error, "Testing": rev_leds.is_testing,
            "Shown": rev_leds.shown, "Game": rev_leds.telemetry.game if rev_leds.telemetry else None}
    if layout:
        body.update(Steps=layout.steps, Lamps=layout.lamps, Choices=layout.choices,
                    HasBrightness=layout.has_brightness, FixedColours=layout.fixed_colours,
                    Settings=rev_leds.store.settings, Gear=rev_leds.driving.gear,
                    InPits=rev_leds.driving.in_pits, Limiter=rev_leds.driving.limiter)
    return body


def tuning_model(menu=None, report=None, base_type=None, unlocked=False, has_rim=False):
    model = {"SimplifiedMode": False, "BaseTypeID": None, "StandardTuningSettings": [],
             "AdvancedTuningSettings": []}
    if menu is None or report is None:
        return model
    standard = tuning.is_standard(report)
    visible = menu.names(standard)
    values = {"UserIndex": tuning.setup_of(report, menu), "BRF": report[15]}
    for name in STANDARD_SETTINGS if standard else tuning.SETTINGS:
        low, high, step = tuning.limits(name, menu, standard)
        prefix = "Sen" if name == "SEN" else name
        values[name] = min(tuning.decode(name, report, menu), high) if name == "SEN" else (
            tuning.decode(name, report, menu))
        values["Is%sVisible" % name] = name in visible
        values["Is%sEnabled" % name] = name in visible and unlocked
        if name != "FFS":
            values.update({prefix + "Min": low, prefix + "Max": high, name + "TickerFrequency": step})
    if not standard:
        values.update({name: report[at] for name, at in OTHER_BYTES.items()}, FFSUI=values["FFS"],
                      HasWheelBaseTuningMenu=True, IsMaxTorqueVisible=has_rim,
                      **dict.fromkeys(UNUSED_FLAGS, False))
    model.update({"SimplifiedMode": standard, "BaseTypeID": "FS_WHEEL_BASETYPE_" + base_type.name,
                  "StandardTuningSettings" if standard else "AdvancedTuningSettings": [values]})
    return model
