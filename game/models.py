from dataclasses import dataclass, field
from typing import Optional

import pygame

from .personality import profile_for


@dataclass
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


@dataclass
class StarSystem:
    id: int
    name: str
    pos: pygame.Vector2
    production: float
    ships: float
    owner_id: Optional[int] = None
    hidden_nukes: int = 0


@dataclass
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

@dataclass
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


@dataclass
class Explosion:
    pos: pygame.Vector2
    age: float
    max_age: float
    peak_radius: float

@dataclass
class CombatShot:
    start: pygame.Vector2
    end: pygame.Vector2
    color: tuple[int, int, int]
    lifetime: float
    max_lifetime: float


@dataclass
class CombatImpact:
    pos: pygame.Vector2
    color: tuple[int, int, int]
    age: float
    max_age: float
