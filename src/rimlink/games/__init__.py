"""The games RimLink can read. No wheel brand in here."""
from . import assetto, forza


def sources():
    return [assetto.AssettoCorsa(), assetto.AssettoCorsaEvo(), forza.Forza()]
