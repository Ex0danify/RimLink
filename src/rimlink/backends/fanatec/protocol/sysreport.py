"""Input report `ff 08`: the base describes itself and what is attached to it (hidraw offsets)."""
from dataclasses import asdict, dataclass

from .devices import BaseType


@dataclass(frozen=True)
class SystemReport:
    base_type: BaseType | int  # a plain number for a model we do not know yet
    base_fw: str
    motor_fw: str
    wqr_fw: str  # wireless quick release
    rim_id: int  # raw id, 0 = no rim
    rim_variant: int
    rim_fw: str
    button_module: int  # 0 none, 1 PBME, 2 PBMR
    button_module_fw: str
    pedals_raw: int
    pedals_fw: str
    fullforce: bool
    torque_level: int
    boost_kit: bool
    max_torque: float  # Nm, 0 if the base does not tell

    @property
    def base_type_name(self) -> str:
        return self.base_type.name if isinstance(self.base_type, BaseType) else "?"

    def to_dict(self) -> dict:
        """For JSON; includes the derived name."""
        return {**asdict(self), "base_type_name": self.base_type_name}


def parse(data: bytes) -> SystemReport | None:
    """-> None if this is not a system report."""
    if len(data) < 59 or data[0] != 0xFF or data[1] != 0x08:
        return None

    def version(at):
        return "%d.%d.%d.%d" % tuple(data[at:at + 4])

    base = int.from_bytes(data[2:4], "little")
    return SystemReport(
        base_type=BaseType(base) if base in BaseType._value2member_map_ else base,
        base_fw=version(5),
        motor_fw=version(12),
        wqr_fw=version(19),
        rim_id=data[24],
        rim_variant=int.from_bytes(data[25:26], "little", signed=True),
        rim_fw=version(26),
        button_module=data[31],
        button_module_fw=version(33),
        pedals_raw=data[38],
        pedals_fw=version(40),
        fullforce=data[49] == 2,
        torque_level=data[55] & 0x0F,
        boost_kit=BaseType.GTDDPRO <= base <= BaseType.MIATAPS and data[53] == 7,
        max_torque=data[57] + data[58] / 100,
    )
