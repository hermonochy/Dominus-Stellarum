from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pygame

from .personality import profile_for


@dataclass(slots=True)
class Empire:
    id: int
    name: str
    color: tuple[int, int, int]
    is_player: bool = False
    alive: bool = True
    missiles_remaining: int = 0
    happiness: float = 50.0
    unrest_tolerance: float = 1.0
    is_rebel: bool = False
    command_lockout: float = 0.0
    command_losses: int = 0
    escorts: float = 0.0
    personality: dict[str, int] = field(default_factory=dict)
    definition_id: Optional[int] = None
    reborn_from: Optional[int] = None

    def __post_init__(self):
        self.personality = profile_for(self.name, self.id, saved=self.personality)


@dataclass(slots=True)
class StarSystem:
    id: int
    name: str
    pos: pygame.Vector2
    production: float
    ships: float
    owner_id: Optional[int] = None
    hidden_nukes: int = 0


@dataclass(slots=True)
class Fleet:
    id: int
    owner_id: int
    source_id: int
    target_id: int
    ships: float
    progress: float = 0.0
    segment_progress: float = 0.0
    route: tuple[int, ...] = ()
    route_index: int = 1
    position: pygame.Vector2 = None
    siege_target_id: Optional[int] = None
    is_missile: bool = False
    aggressive_order: bool = False
    blocked_since: Optional[float] = None
    wormhole_duration: float = 0.0
    wormhole_retry_at: float = 0.0

    def __post_init__(self):
        if self.position is None:
            self.position = pygame.Vector2(0, 0)

@dataclass(slots=True)
class CommandShip:
    owner_id: int
    system_id: Optional[int]
    position: pygame.Vector2
    hull: float
    route: tuple[int, ...] = ()
    route_index: int = 1
    segment_progress: float = 0.0
    destination_id: Optional[int] = None
    aggressive_order: bool = False
    blocked_since: Optional[float] = None
    wormhole_duration: float = 0.0


@dataclass(slots=True)
class Explosion:
    pos: pygame.Vector2
    age: float
    max_age: float
    peak_radius: float

@dataclass(slots=True)
class CombatShot:
    start: pygame.Vector2
    end: pygame.Vector2
    color: tuple[int, int, int]
    lifetime: float
    max_lifetime: float


@dataclass(slots=True)
class CombatImpact:
    pos: pygame.Vector2
    color: tuple[int, int, int]
    age: float
    max_age: float


def _totals(owners, weights, size):
    """Per-owner sums, added up in list order exactly as a Python loop would."""
    return np.bincount(owners, weights, minlength=size + 1)[1:]


class Headcount:
    """Who holds how many ships at one moment. Owners are stored as empire id + 1, 0 meaning unclaimed."""

    __slots__ = ("empires", "owners", "ships", "fleet_owners", "fleet_ships", "warfleets")

    def __init__(self, galaxy):
        self.empires = len(galaxy.empires)
        self.owners, self.ships = count_systems(galaxy.systems)
        self.fleet_owners, self.fleet_ships = count_fleets(galaxy.fleets)
        self.warfleets = np.array([not fleet.is_missile for fleet in galaxy.fleets], dtype=bool)

    def forces(self):
        """Ships per empire id; garrisons and fleets are summed separately, missiles included."""
        return _totals(self.owners, self.ships, self.empires) + _totals(self.fleet_owners, self.fleet_ships, self.empires)

    def totals(self):
        return self._combined(self.fleet_owners, self.fleet_ships)

    def powers(self, living):
        """({empire id: warships with escorts}, {empire id: systems}) for the given empires."""
        military = self._combined(self.fleet_owners[self.warfleets], self.fleet_ships[self.warfleets])
        territory = np.bincount(self.owners, minlength=self.empires + 1)[1:].tolist()
        return ({empire.id: military[empire.id] + empire.escorts for empire in living},
                {empire.id: float(territory[empire.id]) for empire in living})

    def _combined(self, fleet_owners, fleet_ships):
        return _totals(np.concatenate((self.owners, fleet_owners)), np.concatenate((self.ships, fleet_ships)), self.empires).tolist()


def count_systems(systems):
    owners = np.array([0 if system.owner_id is None else system.owner_id + 1 for system in systems], dtype=np.int64)
    return owners, np.array([system.ships for system in systems], dtype=np.float64)


def count_fleets(fleets):
    return np.array([fleet.owner_id + 1 for fleet in fleets], dtype=np.int64), np.array([fleet.ships for fleet in fleets], dtype=np.float64)
