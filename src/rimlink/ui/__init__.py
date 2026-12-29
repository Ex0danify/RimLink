"""The RimLink window. Backends hand it their pages, so nothing in here may import a backend."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Page:
    title: str  # text id
    source: Path  # QML file
    opened: tuple[str, dict]  # topic and message sent when it opens
    needs_device: bool = True  # hidden while no device is connected
    # looks at the system and returns at least "ready". Gets the reason if the service did not start
    checks: Callable[[str], dict] | None = None


@dataclass(frozen=True)
class Pages:
    """What a backend gives the window.

    The window itself reads serviceOnline, connected, noPermission, readOnly, baseName, firmware and
    rimName from the state. Everything else in it is for the backend's pages."""
    pages: tuple[Page, ...]
    catalogue: Path  # compiled texts of these pages
    topics: tuple[str, ...]
    health: str  # the topic that tells if the service is running
    requests: tuple[tuple[str, dict], ...]  # topics and messages that make the service send everything
    initial: Callable[[], dict]
    apply: Callable[[dict, str, dict], None]  # changes the state for one message
    action: Callable[[str, dict], tuple[str, dict]]
    streams: tuple[str, ...] = ()  # topics that go straight to the open page, not into the state
    moving: tuple[str, ...] = ()  # topics that change all the time, not drawn while another window is in use
