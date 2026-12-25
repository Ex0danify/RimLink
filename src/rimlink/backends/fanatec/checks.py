"""Looks whether everything RimLink needs is in place. It only reads and never changes the system."""
import os
import platform
import shlex
import shutil
from pathlib import Path

from ... import __version__
from ...core.paths import installed_commit
from .device import hidraw
from .service.service import BASE_PIDS

OK, WAITING, PROBLEM, OPTIONAL = "ok", "waiting", "problem", "optional"
DRIVER_PAGE = "https://github.com/gotzl/hid-fanatecff#installation"
MODULE = b"/hid-fanatec.ko"
RULE = Path(__file__).parent / "70-rimlink.rules"
# older versions of the driver bring a rule under another name that is not enough
RULES = ("70-rimlink.rules", "71-fanatec.rules")
INSTALL_RULE = ("sudo install -m 644 %s /etc/udev/rules.d/ && sudo udevadm control --reload"
                " && sudo udevadm trigger --subsystem-match=hidraw")
MOSQUITTO = {
    "dnf": "sudo dnf install mosquitto",
    # Debian and Ubuntu start their own Mosquitto, which would take our port
    "apt-get": "sudo apt install mosquitto && sudo systemctl disable --now mosquitto",
    "pacman": "sudo pacman -S mosquitto",
    "zypper": "sudo zypper install mosquitto",
}
WINECARTE_PAGE = "https://github.com/srounce/winecarte#quickstart"
WINECARTE_VERSION = "0.6.2"
WINECARTE_SHA256 = "f99c4774bf049cdb6e1b60631ed16104d23e1a99174247108ce3f1cfcf56fef6"
INSTALL_WINECARTE = (
    'f=$(mktemp) && curl -fL https://github.com/srounce/winecarte/releases/download/v{0}/winecarte-v{0}.tar.gz'
    ' -o "$f" && echo "{1}  $f" | sha256sum -c && mkdir -p ~/.local/bin'
    ' && tar -xzf "$f" -C ~/.local/bin --strip-components=1 --no-same-owner'
).format(WINECARTE_VERSION, WINECARTE_SHA256)


def _row(name, status, note="", command="", link="", detail=""):
    return {"name": name, "status": status, "note": note, "command": command, "link": link, "detail": detail}


def _has_module(folder):
    try:
        return MODULE in (folder / "modules.dep").read_bytes()
    except OSError:
        return False


def _needs_signature(root):
    """Secure Boot alone does not say it, not every distribution enforces signed drivers."""
    try:
        if (root / "sys/module/module/parameters/sig_enforce").read_text().strip() == "Y":
            return True
    except OSError:
        pass
    try:
        return "[none]" not in (root / "sys/kernel/security/lockdown").read_text()
    except OSError:
        return False


def _uses_driver(device, sysfs):
    return (sysfs / Path(device.path).name / "device" / "driver").resolve().name == "fanatec"


def mosquitto(start_error, which):
    if not (which("mosquitto") or which("mosquitto", path="/usr/sbin")) or not which("mosquitto_passwd"):
        command = next((text for tool, text in MOSQUITTO.items() if which(tool)), "")
        return _row("mosquitto", PROBLEM, "mosquittoMissing", command)
    if start_error:
        return _row("mosquitto", PROBLEM, "startFailed", detail=start_error)
    return _row("mosquitto", OK)


def _driver_command(root, release, which):
    """Only for the systems we know a package for."""
    if ".nobara." in release:
        return "sudo dnf install hid-fanatecff kmod-hid-fanatecff-signed-" + release
    helper = next(filter(which, ("paru", "yay")), None)
    try:
        kernel = (root / "lib/modules" / release / "pkgbase").read_text().strip()  # Arch and its relatives
    except OSError:
        return ""
    if not helper or not kernel:
        return ""
    return "sudo pacman -S --needed dkms %s-headers && %s -S hid-fanatecff-dkms" % (kernel, helper)


def driver(root, release, which):
    """Returns the row and whether the driver is there for the running kernel."""
    modules = root / "lib/modules"
    if (root / "sys/module/hid_fanatec").exists() or _has_module(modules / release):
        return _row("driver", OK), True
    note = "driverOtherKernel" if any(map(_has_module, modules.glob("*"))) else "driverMissing"
    return _row("driver", PROBLEM, note, _driver_command(root, release, which), DRIVER_PAGE), False


def loaded(root, is_installed, is_plugged):
    if (root / "sys/module/hid_fanatec").exists():
        return _row("loaded", OK)
    if not is_installed:
        return _row("loaded", WAITING, "loadedNeedsDriver")
    if not is_plugged:
        return _row("loaded", WAITING, "loadedWithWheel")
    note = "loadedUnsigned" if _needs_signature(root) else "loadedFailed"
    return _row("loaded", PROBLEM, note, "sudo modprobe hid-fanatec")


def wheel(devices, sysfs, is_loaded):
    bases = [device for device in devices if device.pid in BASE_PIDS]
    if bases:
        if is_loaded and not _uses_driver(bases[0], sysfs):
            return _row("wheel", PROBLEM, "wheelWithoutDriver")
        return _row("wheel", OK)
    if any(0x0E04 <= device.pid <= 0x0E07 for device in devices):
        return _row("wheel", PROBLEM, "wheelWrongMode")
    return _row("wheel", WAITING, "wheelMissing")


def access(root, devices, can_use):
    command = INSTALL_RULE % shlex.quote(str(RULE))
    ours = root / "etc/udev/rules.d" / RULE.name
    if ours.exists() and ours.read_bytes() != RULE.read_bytes():
        return _row("access", PROBLEM, "accessOldRule", command)
    has_rule = any((root / folder / name).exists() for name in RULES
                   for folder in ("etc/udev/rules.d", "usr/lib/udev/rules.d"))
    if devices and all(can_use(device.path, os.R_OK | os.W_OK) for device in devices):
        return _row("access", OK)
    if not has_rule:
        return _row("access", PROBLEM, "accessNoRule", command)
    return _row("access", PROBLEM, "accessReplug") if devices else _row("access", OK)


def winecarte(home, which):
    """Winecarte is optional and hands the shared memory of a game to Linux programs."""
    # programs started from the desktop do not always have this folder on their PATH
    local = home / ".local/bin/winecarte-run"
    found = local if local.is_file() else which("winecarte-run")
    if not found:
        return _row("winecarte", OPTIONAL, "winecarteMissing", INSTALL_WINECARTE, WINECARTE_PAGE)
    if not (Path(found).resolve().parent / "wine2linux.exe").is_file():
        return _row("winecarte", PROBLEM, "winecarteIncomplete", INSTALL_WINECARTE, WINECARTE_PAGE)
    return _row("winecarte", OK, "winecarteReady", shlex.quote(str(found)) + " %command%")


def run(start_error="", root=Path("/"), release=None, which=shutil.which, can_use=os.access, home=None):
    sysfs = root / "sys/class/hidraw"
    devices = [device for device in hidraw.find(sysfs) if not device.virtual]
    driver_row, is_installed = driver(root, release or platform.release(), which)
    loaded_row = loaded(root, is_installed, bool(devices))
    rows = [mosquitto(start_error, which), driver_row, loaded_row,
            wheel(devices, sysfs, loaded_row["status"] == OK), access(root, devices, can_use)]
    commit = installed_commit()
    return {"rows": [*rows, winecarte(home or Path.home(), which)],
            "ready": all(row["status"] != PROBLEM for row in rows),
            "version": "%s (%s)" % (__version__, commit[:7] or "development")}
