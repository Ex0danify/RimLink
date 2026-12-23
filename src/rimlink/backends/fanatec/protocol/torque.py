"""The maximum torque with the current settings."""
from math import floor

from .devices import BaseType

NEWTON_METRES = {
    BaseType.CSWV25: 8.0, BaseType.CSLEPS4: 6.0,
    BaseType.PDD1: 20.0, BaseType.PDD1_PS4: 20.0, BaseType.PDD2: 25.0, BaseType.PDD25: 25.0,
    BaseType.PDD25PLUS: 25.0, BaseType.GTDDPRO: 5.0, BaseType.CSLDD: 5.0, BaseType.MIATA: 5.0,
    BaseType.MIATAPS: 5.0, BaseType.CSDD: 15.0, BaseType.CSDDPLUS: 18.0,
}
STRONG = {BaseType.PDD1, BaseType.PDD1_PS4, BaseType.PDD2, BaseType.CSDD, BaseType.CSDDPLUS,
          BaseType.PDD25, BaseType.PDD25PLUS}
FULL_LEVEL = 15
LIGHT_RIMS = {9, 11, 14, 19, 25}  # limited to 8 Nm unless they have a metal quick release
GT_RIM = 22


def is_high(system):
    return system.torque_level == FULL_LEVEL and system.base_type in STRONG


def reported(system, share):
    """Returns None if the base does not tell. `share` is FFB times FOR, up to 1."""
    if system.max_torque or not share:
        return system.max_torque
    return None


def calculated(system, share, scaling, rim, metal_release):
    base = system.base_type
    torque = NEWTON_METRES.get(base)
    if torque is None:
        return None
    if base in STRONG:
        weak_level = rim != GT_RIM and system.torque_level != FULL_LEVEL
        if weak_level or rim in LIGHT_RIMS and not metal_release:
            return share * 8.0
    if system.boost_kit:
        torque += 3.0
    if not scaling and base in (BaseType.PDD1, BaseType.PDD1_PS4, BaseType.PDD2):
        torque -= 5.0
    elif not scaling and base in (BaseType.GTDDPRO, BaseType.CSLDD):
        torque = floor(torque * 0.8)
    return share * torque
