from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class BotError(RuntimeError):
    """An expected, user-visible automation failure (never includes secrets)."""


class Unsafe(BotError):
    pass


class StopRequested(BotError):
    pass


class MercenaryDied(BotError):
    pass


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    process: str
    foreground: bool
    minimized: bool
    rect: tuple[int, int, int, int]


@dataclass(frozen=True)
class Evidence:
    score: float
    point: tuple[int, int]


@dataclass
class Observation:
    timestamp: float
    window: WindowInfo
    evidence: dict[str, Evidence] = field(default_factory=dict)
    health: float | None = None
    mana: float | None = None
    merc_health: float | None = None
    image: Any = field(default=None, repr=False)

    inventory_free: int | None = None
    belt_free: int | None = None

    @property
    def merc_mana(self) -> None:
        """No supported mercenary mana telemetry exists in this pixel interface."""
        return None

    def has(self, name: str) -> bool:
        return name in self.evidence


@dataclass(frozen=True)
class Action:
    kind: str
    value: str = field(default="", repr=False)
    point: tuple[int, int] | None = None
    modifiers: tuple[str, ...] = ()

    def public(self) -> dict:
        return {
            "kind": self.kind,
            "value": "<redacted>" if self.kind == "text" else self.value,
            "point": self.point,
            "modifiers": self.modifiers,
        }


@dataclass(frozen=True)
class RunResult:
    game: int
    status: str
    reason: str = ""
    kill_confirmed: bool = False
    exit_confirmed: bool = False
    picked: int = 0
