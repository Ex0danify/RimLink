"""One screen per task: the section's checklist stays on top, the current task is written below."""
import os

from rich.console import Console
from rich.rule import Rule
from rich.text import Text

# plain ASCII: the old Windows console cannot show tick marks in every code page
BOX = {"done": ("[x]", "green"), "skip": ("[-]", "dim"), None: ("[ ]", "")}


class Screen:
    def __init__(self, console=None):
        self.console = console or Console()

    def _line(self, text):
        self.console.print(text, no_wrap=True, overflow="ellipsis")

    def clear(self):
        """Wipe the window. rich cannot on the old Windows console (cmd.exe): it only moves the
        cursor to the top there and writes over the old text, so Windows gets its own `cls`."""
        if not self.console.is_terminal:
            return
        if os.name == "nt":
            os.system("cls")
        else:
            self.console.clear()

    def show(self, sections, section, steps, state, current=None, notes=(), recorded=0, usb=None):
        """steps: (id, one line of text); state: {step or section id: "done" | "skip"};
        usb: Fanatec USB reports so far, None when USB is not recorded."""
        self.clear()
        at = [s["id"] for s in sections].index(section["id"])
        self._line(Text.assemble(("RimLink capture", "bold"), "   app messages recorded: %d" % recorded,
                                 "   USB reports: %d" % usb if usb is not None else ""))
        trail = Text()
        for s in sections:
            style = "reverse bold" if s is section else BOX[state.get(s["id"])][1]
            trail.append(s["id"], style=style).append(" ")
        self.console.print(trail)
        for note in notes:
            self._line(Text("Warning: " + note, style="yellow"))
        self.console.print(Rule(style="dim"))
        self._line(Text("%s: %s  (section %d of %d)" % (section["id"], section["title"], at + 1,
                                                        len(sections)), style="bold"))
        for sid, text in steps:
            box, style = (" > ", "bold cyan") if sid == current else BOX[state.get(sid)]
            self._line(Text("%s %-7s %s" % (box, sid, text), style=style))
        self.console.print(Rule(style="dim"))
