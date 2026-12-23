"""The RimLink window. Backends hand it their pages, so nothing in here may import a backend."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Pages:
    """What a backend gives the window.

    The window itself reads serviceOnline, connected, noPermission, baseName, firmware and rimName
    from the state. Everything else in it is for the backend's page."""
    page: Path  # QML file
    catalogue: Path  # compiled texts of that page
    topics: tuple[str, ...]
    health: str  # the topic that tells if the service is running
    requests: tuple[tuple[str, dict], ...]  # topics and messages that make the service send everything
    initial: Callable[[], dict]
    apply: Callable[[dict, str, dict], None]  # changes the state for one message
