"""Output reports that must never be sent (bootloader, CDC mode, motor calibration).

Byte 0 is the report id (hidraw convention)."""


def dangerous(report):
    """Firmware update modes and factory motor calibration."""
    b = bytes(report)
    return b[1:4] == b"\xf8\x09\x01" and b[4:5] in (b"\xfe", b"\xff") or b[1:3] in (b"\xfa\x5f", b"\xf9\x04")


def never_send(report):
    """dangerous() plus Windows-only reports and saving or resetting the tuning menu."""
    b = bytes(report)
    head = b[1:8]
    return (dangerous(b) or (len(head) == 7 and head in (b"\xff" * 7, b"\x00" * 7))
            or b[1:6] in (b"\xf1" * 5, b"\xf2" * 5) or b[:3] in (b"\xff\x03\x03", b"\xff\x03\x04"))


def check(report):
    """Guard for every writer: raise instead of sending a denied report."""
    if never_send(report):
        raise PermissionError("deny list: refusing to send " + bytes(report[:8]).hex(" "))
    return report
