"""The message bodies, with the key names of the original."""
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
ACCESS = "RL_UI_DeviceAccess_GET"  # our own, the original has nothing like it
PARTS = "RL_UI_RimParts_GET"  # our own too, what the attached rim has on it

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
