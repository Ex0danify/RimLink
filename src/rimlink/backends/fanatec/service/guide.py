"""A guided recording. It says what to do next and marks every step in the recording."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    id: str
    text: str
    reads_tuning: bool = False  # ask the base for its values once the step is done


START = Step("start", "Let go of the wheel and pedals for a moment, then go on.")
PARTS = {
    "base": ("Wheel base", (
        Step("base-name", "Write the name of your wheel base as a note."),
        Step("base-change", "In the tuning menu on the base, set FF to another value and close the menu.",
             reads_tuning=True),
        Step("base-restore", "Set FF back to the value it had and close the menu.", reads_tuning=True),
        Step("base-turn", "Turn the wheel slowly all the way left, all the way right and back to the centre."),
    )),
    "rim": ("Steering wheel", (
        Step("rim-name", "Write the name of your steering wheel and button module as a note."),
        Step("rim-buttons", "Press every button once, from left to right and top to bottom. "
                            "Note what is printed on them, in the same order."),
        Step("rim-dpad", "Push the D-pad and each small stick up, right, down and left, then press it."),
        Step("rim-knobs", "Turn each knob and thumb wheel one click left and one click right, one at a time."),
        Step("rim-switches", "Move each switch through all its positions, one at a time."),
        Step("rim-shift", "Pull the left shift paddle, then the right one."),
        Step("rim-paddles", "Slowly pull and release every other paddle, from left to right."),
    )),
    "pedals": ("Pedals", (
        Step("pedals-name", "Note the name of your pedals and whether they are plugged into the base "
                            "or into USB."),
        Step("pedals-throttle", "Slowly press the throttle all the way down, then let go."),
        Step("pedals-brake", "Slowly press the brake as hard as you would in a race, then let go."),
        Step("pedals-clutch", "Slowly press the clutch all the way down, then let go."),
    )),
}


class Guide:
    def __init__(self, monitor, read_tuning=lambda: None):
        self.monitor = monitor
        self._read_tuning = read_tuning
        self._steps = []  # (part title, step)
        self._at = 0

    @property
    def is_running(self):
        return bool(self._steps) and self.monitor.is_recording

    def start(self, folder, parts):
        """Returns False if there is nothing to do, a recording runs already or the folder cannot be used."""
        steps = [(title, step) for key, (title, found) in PARTS.items() if key in parts for step in found]
        if not steps or self.monitor.is_recording or not self.monitor.record_in(folder):
            return False
        self._steps = [("", START), *steps]
        self._at = 0
        self._begin()
        return True

    def done(self, note=""):
        self._finish("done", note)

    def skip(self, note=""):
        self._finish("skip", note)

    def stop(self):
        """Returns the path of the recording, or None."""
        if not self.is_running:
            return None
        self._steps = []
        return self.monitor.stop()

    def status(self):
        if not self.is_running:
            return {"Running": False, "Part": "", "Text": "", "Number": 0, "Total": 0}
        part, step = self._steps[self._at]
        return {"Running": True, "Part": part, "Text": step.text, "Number": self._at + 1,
                "Total": len(self._steps)}

    def _begin(self):
        step = self._steps[self._at][1]
        self.monitor.step(step.id, "start", step.text)

    def _finish(self, event, note):
        """Returns nothing. The last step ends the recording."""
        if not self.is_running:
            return
        if note.strip():
            self.monitor.mark(note)
        step = self._steps[self._at][1]
        self.monitor.step(step.id, event)
        if step.reads_tuning and event == "done":
            self._read_tuning()
        if self._at + 1 == len(self._steps):
            self.stop()
        else:
            self._at += 1
            self._begin()
