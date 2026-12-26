from pathlib import Path

import pytest

from rimlink.backends.fanatec import checks
from rimlink.ui import Page

KERNEL = "7.3.6-200.eac.nobara.fc44.x86_64"
BASE, PS_MODE = 0x0020, 0x0E07


class Computer:
    """A computer where everything is in place."""

    def __init__(self, root):
        self.root, self.kernel, self.usable = root, KERNEL, True
        self.tools = {"mosquitto", "mosquitto_passwd", "dnf"}
        self.write("lib/modules/%s/modules.dep" % KERNEL, "extra/hid-fanatecff/hid-fanatec.ko.xz: x")
        self.write("etc/udev/rules.d/70-rimlink.rules", checks.RULE.read_text())
        for name in ("winecarte-run", "wine2linux.exe"):
            self.write("home/.local/bin/" + name)
        (root / "sys/module/hid_fanatec").mkdir(parents=True)
        self.plug(BASE)

    def write(self, path, text=""):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def plug(self, pid, driver="fanatec"):
        self.write("sys/class/hidraw/hidraw0/device/uevent", "HID_ID=0003:00000EB7:%08X\n" % pid)
        target = self.root / "sys/bus/hid/drivers" / driver
        target.mkdir(parents=True, exist_ok=True)
        link = self.root / "sys/class/hidraw/hidraw0/device/driver"
        link.unlink(missing_ok=True)
        link.symlink_to(target)

    def unplug(self):
        (self.root / "sys/class/hidraw/hidraw0/device/uevent").unlink()

    def unload(self):
        (self.root / "sys/module/hid_fanatec").rmdir()

    def look(self, error=""):
        found = checks.run(error, self.root, self.kernel, lambda tool, path=None: tool in self.tools,
                           lambda *_: self.usable, self.root / "home")
        self.ready = found["ready"]
        return {row["name"]: row for row in found["rows"]}

    def notes(self, error=""):
        return {name: (row["status"], row["note"]) for name, row in self.look(error).items() if
                row["status"] != "ok"}


@pytest.fixture
def computer(tmp_path):
    return Computer(tmp_path)


def test_everything_in_place(computer):
    assert computer.notes() == {}
    assert computer.ready


def test_without_a_wheel_there_is_nothing_to_fix(computer):
    computer.unplug()
    computer.unload()
    assert computer.notes() == {"loaded": ("waiting", "loadedWithWheel"),
                                "wheel": ("waiting", "wheelMissing")}
    assert computer.ready


def test_a_kernel_without_the_driver(computer):
    computer.unload()
    computer.kernel = "7.4.0-200.nobara.fc44.x86_64"
    row = computer.look()["driver"]
    assert (row["note"], row["command"].split()[-1]) == (
        "driverOtherKernel", "kmod-hid-fanatecff-signed-7.4.0-200.nobara.fc44.x86_64")
    (computer.root / "lib/modules" / KERNEL / "modules.dep").unlink()
    computer.kernel = "7.4.0-arch1-1"
    row = computer.look()["driver"]
    assert (row["note"], row["command"], row["link"]) == ("driverMissing", "", checks.DRIVER_PAGE)
    assert not computer.ready


def test_the_driver_command_on_arch(computer):
    computer.unload()
    computer.kernel = "7.4.0-2-cachyos"
    computer.write("lib/modules/7.4.0-2-cachyos/pkgbase", "linux-cachyos\n")
    assert computer.look()["driver"]["command"] == ""
    computer.tools.add("paru")
    assert computer.look()["driver"]["command"] == (
        "sudo pacman -S --needed dkms linux-cachyos-headers && paru -S hid-fanatecff-dkms")


def test_a_driver_that_does_not_start(computer):
    computer.unload()
    assert computer.notes()["loaded"] == ("problem", "loadedFailed")
    computer.write("sys/module/module/parameters/sig_enforce", "N\n")
    computer.write("sys/kernel/security/lockdown", "[none] integrity confidentiality\n")
    assert computer.notes()["loaded"] == ("problem", "loadedFailed")
    computer.write("sys/kernel/security/lockdown", "none [integrity] confidentiality\n")
    assert computer.notes()["loaded"] == ("problem", "loadedUnsigned")


def test_wheel_problems(computer):
    computer.plug(BASE, driver="hid-generic")
    assert computer.notes() == {"wheel": ("problem", "wheelWithoutDriver")}
    computer.plug(PS_MODE)
    assert computer.notes() == {"wheel": ("problem", "wheelWrongMode")}


def test_access(computer):
    computer.usable = False
    assert computer.notes() == {"access": ("problem", "accessReplug")}
    (computer.root / "etc/udev/rules.d/70-rimlink.rules").unlink()
    computer.write("usr/lib/udev/rules.d/99-fanatec.rules")  # the old rule of the driver
    assert "70-rimlink.rules" in computer.look()["access"]["command"]
    computer.usable = True
    assert computer.notes() == {}
    computer.write("etc/udev/rules.d/70-rimlink.rules", "an older one")
    assert computer.notes() == {"access": ("problem", "accessOldRule")}


def test_mosquitto(computer):
    assert computer.look("port 1883 is in use")["mosquitto"]["detail"] == "port 1883 is in use"
    computer.tools = {"apt-get"}
    assert "apt install" in computer.look()["mosquitto"]["command"]


def test_winecarte_is_optional(computer):
    folder = computer.root / "home/.local/bin"
    row = computer.look()["winecarte"]
    assert (row["status"], row["command"]) == ("ok", "%s/winecarte-run %%command%%" % folder)
    (folder / "wine2linux.exe").unlink()
    assert computer.notes() == {"winecarte": ("problem", "winecarteIncomplete")}
    assert computer.ready
    (folder / "winecarte-run").unlink()
    assert computer.notes() == {"winecarte": ("optional", "winecarteMissing")}
    assert computer.ready
    assert checks.WINECARTE_SHA256 in computer.look()["winecarte"]["command"]


def test_the_rule_comes_before_the_one_that_gives_access():
    assert checks.RULE.exists()
    assert int(checks.RULE.name[:2]) < 73


def test_the_window_opens_the_checks_only_when_needed():
    pytest.importorskip("PySide6.QtCore")
    from dataclasses import replace

    from rimlink.backends.fanatec.ui import PAGES
    from rimlink.ui.app import Bridge

    def opened(is_ready):
        page = Page("checks", Path("x.qml"), ("t", {}), False, lambda _error: {"ready": is_ready})
        bridge = Bridge(replace(PAGES, pages=(PAGES.pages[0], page)))
        bridge.open_checks_if_needed()
        return bridge.current

    assert (opened(True), opened(False)) == (0, 1)
