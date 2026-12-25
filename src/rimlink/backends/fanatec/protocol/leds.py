"""The rev LEDs of each steering wheel and the commands that light them."""
from dataclasses import dataclass

COUNT = 9  # every command carries nine lights, even for wheels with fewer
RED, BLUE, YELLOW = 1, 3, 4
# red, green and blue of each colour number, 0 is off
PALETTE = ((0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255),
           (255, 255, 255), (50, 15, 255), (127, 0, 255), (0, 127, 255), (127, 255, 0), (255, 100, 0),
           (255, 55, 0))
POSITION_COLOURS = (YELLOW,) * 3 + (RED,) * 3 + (BLUE,) * 3
PATTERN = b"\x01\xf8\x09\x08"
COLOURS = b"\xff\x01\x00"
ENDURANCE_MODULE = 1
HUBS = {5, 6, 12, 14, 18}  # only these take a button module


@dataclass(frozen=True)
class Layout:
    steps: int = 9  # how many lights or stages can be set
    lamps: int = 9  # how many lights the wheel has
    choices: int = 0  # how many colours there are to pick from, 0 if they are fixed
    has_brightness: bool = False
    sends_colours: bool = False
    is_tested: bool = False

    @property
    def fixed_colours(self):
        return POSITION_COLOURS[::COUNT // self.steps]


FIXED = Layout()
COLOURFUL = Layout(choices=13, has_brightness=True, sends_colours=True)
SINGLE = Layout(steps=3, lamps=1, choices=7)
LAYOUTS = {
    2: FIXED, 3: FIXED, 4: FIXED, 16: FIXED, 17: Layout(is_tested=True),
    10: COLOURFUL, 19: COLOURFUL, 21: COLOURFUL, 22: COLOURFUL, 24: COLOURFUL,
    13: Layout(steps=3, lamps=3), 27: Layout(steps=3, lamps=3, sends_colours=True),
    7: SINGLE, 8: SINGLE, 15: SINGLE,
}


def layout_for(rim_id, module=0):
    """Returns None for a wheel without rev LEDs."""
    if module == ENDURANCE_MODULE and rim_id in HUBS:
        return COLOURFUL
    return LAYOUTS.get(rim_id)


def command(layout, colours, brightness=100):
    """Builds the report that shows one colour number per light."""
    if layout.lamps == 1:
        red, green, blue = PALETTE[colours[0]]
        return _pattern((0x1C0 if green else 0) | (0x038 if red else 0) | (0x007 if blue else 0))
    lights = [colour for colour in colours for _ in range(COUNT // layout.lamps)]
    if not layout.sends_colours:
        return _pattern(sum(1 << (COUNT - 1 - i) for i, colour in enumerate(lights) if colour))
    body = b"".join(_word(colour, brightness).to_bytes(2, "big") for colour in lights)
    return (COLOURS + body).ljust(64, b"\0")


def is_command(report):
    return report[:4] == PATTERN or report[:3] == COLOURS


def _pattern(bits):
    return PATTERN + bits.to_bytes(2, "big") + b"\0\0"


def _word(colour, brightness):
    red, green, blue = (part * 100 // 255 * brightness // 100 for part in PALETTE[colour])
    return blue * 31 // 100 << 11 | green * 63 // 100 << 5 | red * 31 // 100
