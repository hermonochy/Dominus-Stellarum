from __future__ import annotations

from bisect import bisect_left, insort
from collections import Counter
import colorsys
import math
import random
from typing import Optional

import numpy as np
import pygame

from . import config
from .combat import EngagementFinder, fire_at_target, gun_range, resolve_fleet_arrival, strike_scores
from .command import CommandDirector
from .diplomacy import Diplomacy
from .alliance import AllianceDirector
from .achievements import CampaignAchievements
from .routes import RouteFinder
from .wormholes import WormholeDirector
from .personality import Preferences, profile_for
from .models import CombatImpact, CombatShot, Empire, Explosion, Fleet, Headcount, StarSystem, count_systems
from .galaxy_generation import GalaxyLayout, PointGrid, generate_random_galaxy, resolve_empire_starts


class Territory:
    """One empire's holdings and what follows from them alone. Replaced whenever those holdings change."""

    __slots__ = ("systems", "border", "_neighbors", "_levels", "_components", "_components_revision")

    def __init__(self, systems=(), border=(), neighbors=None):
        self.systems = systems
        self.border = border
        self._neighbors = neighbors
        self._levels = None
        self._components = None
        self._components_revision = None

    @property
    def levels(self):
        """System ids grouped by distance from the border; levels[0] is the border itself."""
        if self._levels is None:
            unplaced = {system.id for system in self.systems}
            level = [system.id for system, _ in self.border] or list(unplaced)
            unplaced.difference_update(level)
            self._levels = []
            neighbors = self._neighbors
            while level:
                self._levels.append(level)
                deeper = []
                if unplaced:
                    for current in level:
                        for neighbor in neighbors[current]:
                            if neighbor in unplaced:
                                unplaced.discard(neighbor)
                                deeper.append(neighbor)
                level = deeper
        return self._levels

    def component(self, system_id, graph, revision):
        """Systems of this empire that can be reached from system_id without leaving its territory."""
        if self._components_revision != revision:
            self._components = {}
            self._components_revision = revision
        component = self._components.get(system_id)
        if component is None:
            outside = {system.id for system in self.systems}
            if system_id not in outside:
                return frozenset()
            outside.discard(system_id)
            component = {system_id}
            stack = [system_id]
            while stack and outside:
                for neighbor in graph[stack.pop()]:
                    if neighbor in outside:
                        outside.discard(neighbor)
                        component.add(neighbor)
                        stack.append(neighbor)
            self._components.update(dict.fromkeys(component, component))
        return component


EMPTY = Territory()


class TerritoryIndex:
    """Tracks who owns what. refresh() only touches the empires and systems around an ownership change.

    Galaxy refreshes it during every step. Code that changes owner_id at any other time has to call refresh() itself.
    """

    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.version = 0
        self.owners = None
        self._members = {}
        self._rims = {}
        self._rim_ids = {}
        self._views = {}

    def invalidate(self):
        self.owners = None

    def refresh(self):
        owners = [system.owner_id for system in self.galaxy.systems]
        previous = self.owners
        if owners == previous:
            return False
        self.version += 1
        self.owners = owners
        if previous is None or len(previous) != len(owners):
            self._rebuild()
            return True
        neighbors = self.galaxy.neighbors
        members = self._members
        disturbed = set()
        for system_id, old in enumerate(previous):
            new = owners[system_id]
            if old == new:
                continue
            disturbed.add(system_id)
            disturbed.update(neighbors[system_id])
            if old is not None:
                held = members[old]
                del held[bisect_left(held, system_id)]
                self._drop_rim(old, system_id)
                self._views.pop(old, None)
            if new is not None:
                insort(members.setdefault(new, []), system_id)
                self._views.pop(new, None)
        for system_id in disturbed:
            if owners[system_id] is not None:
                self._update_rim(system_id)
        return True

    def _rebuild(self):
        self._members = {}
        self._rims = {}
        self._rim_ids = {}
        self._views = {}
        for system_id, owner in enumerate(self.owners):
            if owner is not None:
                self._members.setdefault(owner, []).append(system_id)
                self._update_rim(system_id)

    def _drop_rim(self, owner, system_id):
        if self._rims.get(owner, {}).pop(system_id, None) is not None:
            held = self._rim_ids[owner]
            del held[bisect_left(held, system_id)]

    def _update_rim(self, system_id):
        owner = self.owners[system_id]
        systems = self.galaxy.systems
        foreign = tuple([systems[nid] for nid in self.galaxy.neighbors[system_id] if self.owners[nid] != owner])
        if not foreign:
            self._drop_rim(owner, system_id)
            return
        rim = self._rims.setdefault(owner, {})
        if system_id not in rim:
            insort(self._rim_ids.setdefault(owner, []), system_id)
        rim[system_id] = foreign

    def of(self, empire_id):
        view = self._views.get(empire_id)
        if view is None:
            members = self._members.get(empire_id)
            if not members:
                return EMPTY
            systems = self.galaxy.systems
            rim = self._rims.get(empire_id, {})
            view = self._views[empire_id] = Territory(
                [systems[sid] for sid in members],
                [(systems[sid], rim[sid]) for sid in self._rim_ids.get(empire_id, ())],
                self.galaxy.neighbors,
            )
        return view

    def count(self, empire_id):
        return len(self._members.get(empire_id, ()))

    def holders(self):
        return [empire_id for empire_id, members in self._members.items() if members]

    def frontiers(self):
        """Empires that share at least one hyperlane, as {empire: {neighbouring empires}}."""
        owners = self.owners
        borders = {}
        for empire_id, rim in self._rims.items():
            touching = {owners[node.id] for foreign in rim.values() for node in foreign}
            touching.discard(None)
            if touching:
                borders[empire_id] = touching
        return borders


class TrafficIndex:
    """Groups fleets in flight by the system they are heading for.

    Valid while ownership is fixed, i.e. between simulation steps. Fleets launched in the meantime
    are picked up on the next lookup.
    """

    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.invalidate()

    def invalidate(self):
        self._seen = 0
        self._approaching = {}
        self._missiles = []
        self._reinforcements = {}

    def _catch_up(self):
        fleets = self.galaxy.fleets
        if self._seen == len(fleets):
            return
        systems = self.galaxy.systems
        approaching = self._approaching
        reinforcements = self._reinforcements
        for fleet in fleets[self._seen:] if self._seen else fleets:
            if fleet.is_missile:
                self._missiles.append(fleet)
                continue
            target = fleet.target_id
            owner = systems[target].owner_id
            if owner is not None:
                if owner == fleet.owner_id:
                    reinforcements[target] = reinforcements.get(target, 0.0) + fleet.ships
                elif owner in approaching:
                    approaching[owner].append((target, fleet))
                else:
                    approaching[owner] = [(target, fleet)]
            if fleet.wormhole_duration and fleet.route_index < len(fleet.route):
                exit_id = fleet.route[fleet.route_index]
                owner = systems[exit_id].owner_id
                if exit_id != target and owner is not None and owner != fleet.owner_id:
                    approaching.setdefault(owner, []).append((exit_id, fleet))
        self._seen = len(fleets)

    def approaching(self, empire_id):
        """(system id, fleet) for foreign warfleets bound for, or emerging at, this empire's systems."""
        self._catch_up()
        return self._approaching.get(empire_id, ())

    @property
    def missiles(self):
        self._catch_up()
        return self._missiles

    @property
    def reinforcements(self):
        """Ships each owned system has on the way from its own empire."""
        self._catch_up()
        return self._reinforcements


def to_lab(colors):
    """CIE L*a*b* coordinates for a sequence of 8-bit RGB colours."""
    rgb = np.asarray(colors, dtype=np.float64) / 255.0
    red, green, blue = np.where(rgb > 0.04045, ((rgb + 0.055) / 1.055) ** 2.4, rgb / 12.92).T
    xyz = np.array((
        (red * 0.4124564 + green * 0.3575761 + blue * 0.1804375) / 0.95047,
        red * 0.2126729 + green * 0.7151522 + blue * 0.0721750,
        (red * 0.0193339 + green * 0.1191920 + blue * 0.9503041) / 1.08883,
    ))
    x, y, z = np.where(xyz > 0.0088564517, np.cbrt(xyz), 7.787037 * xyz + 16.0 / 116.0)
    return np.stack((116.0 * y - 16.0, 500.0 * (x - y), 200.0 * (y - z)), axis=1)


def palette(hue_offset, saturations=(0.72, 0.86, 1.0), brightnesses=(0.58, 0.72, 0.86, 1.0)):
    """Vivid colours at every five degrees of hue, starting from hue_offset."""
    colors = []
    for step in range(72):
        hue = ((step * 5.0 + hue_offset) % 360.0) / 360.0
        for saturation in saturations:
            for brightness in brightnesses:
                colors.append(tuple([round(channel * 255) for channel in colorsys.hsv_to_rgb(hue, saturation, brightness)]))
    return colors


def most_distinct(candidates, taken):
    """The candidate whose nearest taken colour is perceptually furthest away."""
    gaps = to_lab(candidates)[:, None, :] - to_lab(taken)[None, :, :]
    return candidates[int((gaps ** 2).sum(axis=2).min(axis=1).argmax())]


class Galaxy:
    def __init__(self, seed: Optional[int] = None, layout: GalaxyLayout | None = None):
        self.rng = random.Random(seed)
        self.personality_rng = random.Random(None if seed is None else seed ^ 0xA17ECAFE)
        self.visual_rng = random.Random(None if seed is None else seed ^ 0x5EEDC0DE)
        self.layout = layout
        self.empire_count = config.EMPIRE_COUNT
        self.systems: list[StarSystem] = []
        self.empires: list[Empire] = []
        self.living: list[Empire] = []
        self.fleets: list[Fleet] = []
        self.combat_shots: list[CombatShot] = []
        self.combat_impacts: list[CombatImpact] = []
        self.explosions: list[Explosion] = []
        self._shot_stream_elapsed: dict[tuple[str, int, int], float] = {}
        self._active_shot_streams: set[tuple[str, int, int]] = set()
        self.edges: set[tuple[int, int]] = set()
        self.neighbors: dict[int, set[int]] = {}
        self.next_fleet_id = 0
        self.gathering_points: set[int] = set()
        self.new_ship_accum = np.zeros(0)
        self._accum_owner = np.zeros(0, dtype=np.int64)
        self.active_combat: dict[int, float] = {}
        self.autopilot = False
        self.player_succession_complete = False
        self.command = CommandDirector(self)
        self.diplomacy = Diplomacy(self)
        self.alliances = AllianceDirector(self)
        self.wormholes = WormholeDirector(self, seed)
        self.nuclear_cooldown = 0.0
        self.nuked_grace: dict[int, float] = {}
        self.pending_messages: list[str] = []
        self.rebellion_timer = 0.0
        self.next_empire_id = 0
        self._casualty_accum: dict[int, float] = {}
        self.recent_defections: dict[tuple[int, int], tuple[int, float]] = {}
        self._prev_owners: list[Optional[int]] = []
        self.sim_time = 0.0
        self.colonization_history: dict[int, list[float]] = {}
        self.colonization_start: dict[int, float] = {}
        self.colonization_delay: dict[int, float] = {}
        self.colonization_origin: dict[int, set[int]] = {}

        self.grid_cell_size = config.COMBAT_RANGE * 2.0
        self.spatial_grid: dict[tuple[int, int], list[int]] = {}
        # True between steps, while ownership is fixed and territory, traffic and cached routes describe it exactly.
        self.settled = False
        self._empires_fell = False
        self.view_version = 0
        self.territory = TerritoryIndex(self)
        self.traffic = TrafficIndex(self)
        self.routes = RouteFinder(self)
        self.engagements = EngagementFinder(self)
        self._system_points = None
        self._legs: list[dict[int, tuple]] = []
        self._ship_count_cache: Optional[list[float]] = None
        self._combat_tick_accum = 0.0
        self._combat_tick_visual_accum = 0.0
        self._gather_dispatch_timers: dict[int, float] = {}

        self.generate()

    def generate(self) -> None:
        self.achievements = None
        self._manual_depot_captures = set()
        self.systems.clear()
        self.empires.clear()
        self.living = []
        self.fleets.clear()
        self.combat_shots.clear()
        self.combat_impacts.clear()
        self.explosions.clear()
        self._shot_stream_elapsed.clear()
        self._active_shot_streams.clear()
        self.edges.clear()
        self.neighbors.clear()
        self.next_fleet_id = 0
        self.gathering_points.clear()
        self.active_combat.clear()
        self.autopilot = False
        self.player_succession_complete = False
        self.nuclear_cooldown = 0.0
        self.nuked_grace.clear()
        self.pending_messages.clear()
        self.rebellion_timer = 0.0
        self.next_empire_id = 0
        self._casualty_accum.clear()
        self.recent_defections.clear()
        self._ship_count_cache = None
        self._combat_tick_accum = 0.0
        self._combat_tick_visual_accum = 0.0
        self._gather_dispatch_timers.clear()
        self.sim_time = 0.0
        self.colonization_history.clear()
        self.colonization_start.clear()
        self.colonization_delay.clear()
        self.colonization_origin.clear()
        layout = self.layout or generate_random_galaxy(star_count=config.STAR_COUNT, arm_count=config.GALAXY_ARM_COUNT, rng=self.rng)
        self._active_empire_indices = layout.selected_empires(self.empire_count, config.PLAYER_EMPIRE_INDEX)
        self.empire_count = len(self._active_empire_indices)
        layout.validate(playable=True, empire_indices=self._active_empire_indices)
        self._install_layout(layout)
        self.new_ship_accum = np.zeros(len(self.systems))
        self._accum_owner = np.zeros(len(self.systems), dtype=np.int64)
        self.wormholes.reset()
        self.wormholes.install_permanent((self._layout_index[a], self._layout_index[b]) for a, b in layout.permanent_wormholes)
        self._place_nuclear_depots(layout)
        self._create_empires(layout)
        self.diplomacy.initialize(self._active_empire_indices, layout.roster)
        self.alliances.reset()
        self._assign_starts(layout)
        self.original_starts = {system.owner_id: system.id for system in self.systems if system.owner_id is not None}
        self._build_rebirth_regions()
        self.rebuild_indices()
        self.command.initialize()
        self.diplomacy.sync()
        self._prev_owners = [system.owner_id for system in self.systems]
        for system in self.systems:
            if system.owner_id is not None:
                self.colonization_origin.setdefault(system.owner_id, set()).add(system.id)

        self.achievements = CampaignAchievements(self)

    def _install_layout(self, layout: GalaxyLayout) -> None:
        ordered = sorted(layout.systems, key=lambda item: item.id)
        index = {spec.id: number for number, spec in enumerate(ordered)}
        names = layout.resolved_names()
        self.systems = [
            StarSystem(
                id=index[spec.id],
                name=names[spec.id],
                pos=pygame.Vector2(spec.x, spec.y),
                production=spec.effective_production,
                ships=float(self.rng.randint(config.NEUTRAL_SHIPS_MIN, config.NEUTRAL_SHIPS_MAX)),
            )
            for spec in ordered
        ]
        self._connect({tuple(sorted((index[a], index[b]))) for a, b in layout.edges})
        self._layout_index = index

    def _connect(self, edges) -> None:
        self.edges = edges
        self.neighbors = {system.id: set() for system in self.systems}
        for a, b in edges:
            self.neighbors[a].add(b)
            self.neighbors[b].add(a)
        self.routes.reset()

    def rebuild_indices(self) -> None:
        """Re-derives every lookup structure. Call after replacing systems, empires or fleets wholesale."""
        self.living = [empire for empire in self.empires if empire.alive]
        self._legs = [{} for _ in self.systems]
        self._ship_count_cache = None
        self._system_points = None
        self._build_spatial_grid()
        self.engagements.reset()
        self.traffic.invalidate()
        self.territory.invalidate()
        self._settle()

    def system_points(self) -> PointGrid:
        if self._system_points is None:
            self._system_points = PointGrid(
                np.array([system.pos.x for system in self.systems], dtype=np.float64),
                np.array([system.pos.y for system in self.systems], dtype=np.float64),
                self.grid_cell_size,
            )
        return self._system_points

    def _settle(self) -> None:
        self.territory.refresh()
        self.traffic.invalidate()
        self.settled = True

    def _assign_starts(self, layout: GalaxyLayout) -> None:
        assigned = resolve_empire_starts(layout, self._active_empire_indices)
        for empire_id, source_index in enumerate(self._active_empire_indices):
            system = self.systems[self._layout_index[assigned[source_index]]]
            system.owner_id = empire_id
            system.ships = config.STARTING_SHIPS
            self._claim_depots(system, empire_id)

    def _build_rebirth_regions(self):
        self._rebirth_regions = {}
        for empire_id, start_id in self.original_starts.items():
            origin = self.systems[start_id].pos
            nearest = sorted(self.systems, key=lambda system: (system.pos.distance_squared_to(origin), system.id))
            self._rebirth_regions[empire_id] = {system.id for system in nearest[:config.REBIRTH_REGION_SIZE]}

    def _rebirth_candidate(self, spark_id):
        active = {empire.reborn_from for empire in self.living if empire.is_rebel}
        eligible = [self.empires[empire_id] for empire_id, region in self._rebirth_regions.items()
                    if spark_id in region and not self.empires[empire_id].alive and empire_id not in active]
        if eligible and self.rng.random() < config.REBIRTH_CHANCE:
            return self.rng.choice(eligible)
        return None

    def _place_nuclear_depots(self, layout=None) -> None:
        if not config.NUCLEAR_ENABLED:
            return
        if layout is not None and layout.nuclear_depots is not None:
            for sid, count in layout.nuclear_depots.items():
                self.systems[self._layout_index[sid]].hidden_nukes = count
            return
        depot_count = max(1, int(len(self.systems) * config.NUCLEAR_DEPOT_CHANCE))
        depot_indices = self.rng.sample(range(len(self.systems)), depot_count)
        for idx in depot_indices:
            nukes = self.rng.randint(config.NUCLEAR_DEPOT_MIN, config.NUCLEAR_DEPOT_MAX)
            self.systems[idx].hidden_nukes = nukes

    @property
    def travel_neighbors(self):
        return self.wormholes.graph if self.wormholes.graph is not None else self.neighbors

    def update(self, dt: float, visual_dt: float | None = None) -> None:
        for _ in self.update_iter(dt, visual_dt):
            pass

    def update_iter(self, dt: float, visual_dt: float | None = None):
        if visual_dt is None:
            visual_dt = dt
        end = self.sim_time + dt
        director = self.wormholes
        if director.next_event > end or dt <= 0.0:
            yield from self._update_step(dt, visual_dt)
            return
        while self.sim_time < end:
            if director.next_event <= self.sim_time:
                director.advance(self.sim_time)
            boundary = min(end, director.next_event)
            step = boundary - self.sim_time
            yield from self._update_step(step, visual_dt * step / dt, achievement_final=boundary == end)
            self.sim_time = boundary
            if director.next_event <= boundary:
                director.advance(boundary)

    def _update_step(self, dt: float, visual_dt: float, achievement_final=True):
        self._ship_count_cache = None
        self.sim_time += dt
        if self.nuclear_cooldown > 0.0:
            self.nuclear_cooldown = max(0.0, self.nuclear_cooldown - dt)
        for sid in list(self.nuked_grace):
            self.nuked_grace[sid] -= dt
            if self.nuked_grace[sid] <= 0.0:
                del self.nuked_grace[sid]
        for explosion in self.explosions:
            explosion.age += visual_dt
        self.explosions = [e for e in self.explosions if e.age < e.max_age]
        for impact in self.combat_impacts:
            impact.age += visual_dt
        self.combat_impacts = [impact for impact in self.combat_impacts if impact.age < impact.max_age]
        surviving_shots = []
        for shot in self.combat_shots:
            shot.lifetime -= visual_dt
            if shot.lifetime > 0.0:
                surviving_shots.append(shot)
            else:
                impact_age = -shot.lifetime
                if impact_age < config.SHOT_IMPACT_DURATION:
                    self.combat_impacts.append(
                        CombatImpact(
                            pos=shot.end.copy(),
                            color=shot.color,
                            age=impact_age,
                            max_age=config.SHOT_IMPACT_DURATION,
                        )
                    )
        self.combat_shots = surviving_shots
        if len(self.combat_impacts) > config.MAX_VISIBLE_IMPACTS:
            self.combat_impacts = self.combat_impacts[-config.MAX_VISIBLE_IMPACTS:]
        self._prune_colonization_history()
        self._produce_ships(dt)
        yield
        if self._empires_fell:
            self._forget_fallen()
        before = Headcount(self)
        self.diplomacy.begin(before)
        if self.achievements.track_military and not self.achievements.had_military:
            self.achievements.observe_military(self.diplomacy.totals["military"].get(self.achievements.player, 0.0))
        self.settled = False
        self.traffic.invalidate()
        self._update_fleets(dt)
        yield
        self._combat_tick_accum += dt
        self._combat_tick_visual_accum += visual_dt
        combat_interval = 1.0 / config.COMBAT_TICKS_PER_SECOND
        if self._combat_tick_accum >= combat_interval:
            combat_dt = self._combat_tick_accum
            combat_visual_dt = self._combat_tick_visual_accum
            self._combat_tick_accum = 0.0
            self._combat_tick_visual_accum = 0.0
            yield from self._update_standoff_combat(combat_dt, combat_visual_dt)
        after = Headcount(self)
        self._resolve_casualties(before, after)
        self._ship_count_cache = after.totals()
        self._resolve_captures()
        self.territory.refresh()
        yield
        self._update_happiness(dt)
        yield
        yield from self._update_rebellions_iter(dt)
        self._update_empire_status()
        yield
        self.diplomacy.flush()
        self.command.update(dt)
        self._update_empire_status(achievement_step=True, achievement_final=achievement_final)
        self._settle()
        self.diplomacy.end()
        self.alliances.validate()
        self._ship_count_cache = None

    def _create_empires(self, layout) -> None:
        player_index = config.PLAYER_EMPIRE_INDEX if layout.roster is not None else config.PLAYER_EMPIRE_INDEX % len(config.EMPIRES)
        for empire_id, source_index in enumerate(self._active_empire_indices):
            spec = layout.empire_spec(source_index)
            name, color, missiles, happiness = spec.name, spec.color, spec.missiles, spec.happiness
            if not config.NUCLEAR_ENABLED:
                missiles = 0
            self.empires.append(
                Empire(
                    id=empire_id,
                    name=name,
                    color=color,
                    is_player=(source_index == player_index),
                    missiles_remaining=missiles,
                    happiness=happiness,
                    unrest_tolerance=self._unrest_tolerance(happiness),
                    personality=dict(spec.personality) if layout.roster is not None else profile_for(name, empire_id, self.personality_rng),
                    definition_id=source_index,
                )
            )
        self.living = list(self.empires)
        self.next_empire_id = len(self.empires)
        config.PLAYER_ID = self._active_empire_indices.index(player_index)

    @staticmethod
    def _unrest_tolerance(starting_happiness: float) -> float:
        return max(
            config.UNREST_TOLERANCE_FLOOR,
            starting_happiness / config.DEFAULT_HAPPINESS,
        )

    def _claim_depots(self, system: StarSystem, empire_id: int, manual: bool = False) -> None:
        if system.hidden_nukes > 0:
            empire = self.empires[empire_id]
            count = system.hidden_nukes
            empire.missiles_remaining += count
            system.hidden_nukes = 0
            if empire.is_player:
                if self.achievements is not None and manual:
                    self.achievements.award("depot")
                self.pending_messages.append(f"Depot discovered at {system.name}: +{count} nuclear missiles!")

    def _empire_production_efficiency(self, owned_count: int, total_systems: int) -> float:
        if total_systems <= 0:
            return 1.0
        share = max(0.001, min(1.0, owned_count / total_systems))
        efficiency = config.PRODUCTION_A*share**2 + config.PRODUCTION_B*share + config.PRODUCTION_C
        return efficiency

    def _prune_colonization_history(self) -> None:
        cutoff = self.sim_time - config.COLONIZATION_RATE_WINDOW
        for empire_id in list(self.colonization_history):
            history = self.colonization_history[empire_id]
            if history and history[-1] >= cutoff:
                continue
            self.colonization_history[empire_id] = [
                stamp for stamp in history if stamp >= cutoff
            ]
            if not self.colonization_history[empire_id]:
                del self.colonization_history[empire_id]

    def _colonization_delay_for(self, empire_id: int, system_count=None) -> float:
        recent = len(self.colonization_history.get(empire_id, []))
        if system_count is None:
            system_count = self.empire_system_count(empire_id)
        delay = (
            config.COLONIZATION_DELAY_BASE
            + recent * config.COLONIZATION_DELAY_PER_CAPTURE
            + system_count * config.COLONIZATION_DELAY_PER_SYSTEM
        )
        return delay

    def _begin_colonization(self, system: StarSystem, system_count=None) -> None:
        empire_id = system.owner_id
        self.colonization_start[system.id] = self.sim_time
        delay = self._colonization_delay_for(empire_id, system_count)
        self.colonization_delay[system.id] = delay
        origins = self.colonization_origin.setdefault(empire_id, set())
        fresh = system.id not in origins
        if fresh:
            origins.add(system.id)
            self.colonization_history.setdefault(empire_id, []).append(self.sim_time)

    def _colonization_output(self, system: StarSystem) -> float:
        start = self.colonization_start.get(system.id)
        if start is None:
            return 1.0
        elapsed = self.sim_time - start
        delay = self.colonization_delay.get(system.id, 0.0)
        if elapsed < delay:
            return 0.0
        if elapsed >= delay + config.COLONIZATION_RAMP_TIME:
            del self.colonization_start[system.id]
            del self.colonization_delay[system.id]
            return 1.0
        ramp_elapsed = elapsed - delay
        ramp = ramp_elapsed / max(1.0, config.COLONIZATION_RAMP_TIME)
        return min(1.0, max(0.0, ramp * ramp))

    def _produce_ships(self, dt: float) -> None:
        systems = self.systems
        owners, ships = count_systems(systems)
        held = owners > 0
        counts = np.bincount(owners, minlength=len(self.empires) + 1)
        for system_id in np.flatnonzero(held & (owners != self._accum_owner)).tolist():
            self._accum_owner[system_id] = owners[system_id]
            self.new_ship_accum[system_id] = 0.0
            self._begin_colonization(systems[system_id], int(counts[owners[system_id]]))

        efficiency = np.zeros(len(counts))
        for owner in np.flatnonzero(counts[1:]).tolist():
            efficiency[owner + 1] = self._empire_production_efficiency(int(counts[owner + 1]), len(systems))
        combat_penalty = np.ones(len(systems))
        for system_id, intensity in self.active_combat.items():
            combat_penalty[system_id] = max(0.3, 1.0 - intensity * 0.1)
        colonization = np.ones(len(systems))
        for system_id in list(self.colonization_start):
            colonization[system_id] = self._colonization_output(systems[system_id])

        production = np.array([system.production for system in systems], dtype=np.float64)
        gain = production * dt * efficiency[owners] * combat_penalty * colonization
        self.new_ship_accum += gain
        for system, total in zip(systems, (ships + gain).tolist()):
            system.ships = total

        cooling = dt * 2.0
        self.active_combat = {system_id: intensity - cooling for system_id, intensity in self.active_combat.items() if intensity > cooling}
        if self.gathering_points:
            self._run_gathering(self.territory.of(config.PLAYER_ID).systems, dt)

    def _run_gathering(self, systems: list[StarSystem], dt: float) -> None:
        for system in systems:
            system_id = system.id
            if system_id in self.gathering_points:
                continue
            timer = self._gather_dispatch_timers.get(system_id, 0.0) - dt
            if timer <= 0.0:
                timer = config.GATHERING_DISPATCH_INTERVAL
                if self.new_ship_accum[system_id] >= config.SHIP_DISPATCH_THRESHOLD:
                    self._dispatch_accumulated(system)
            self._gather_dispatch_timers[system_id] = timer

    def _dispatch_accumulated(self, system: StarSystem) -> None:
        accumulated = float(self.new_ship_accum[system.id])
        amount = min(int(accumulated), int(system.ships))
        if amount < 1:
            return
        empire_id = system.owner_id
        best_score = None
        best_sid = None
        for sid in self.gathering_points:
            hops = self.routes.safe_hops(system.id, sid, empire_id)
            if hops is None:
                continue
            target = self.systems[sid]
            pool = target.ships if target.owner_id == empire_id else 0.0
            score = config.GATHER_HOP_WEIGHT * hops + config.GATHER_SHIP_WEIGHT * pool
            if best_score is None or score < best_score:
                best_score = score
                best_sid = sid
        if best_sid is None:
            return
        if self._launch_exact(system.id, best_sid, amount, self._safe_route(system.id, best_sid, empire_id)):
            self.new_ship_accum[system.id] = accumulated - amount

    def _launch_exact(self, source_id: int, target_id: int, amount: int, route: Optional[tuple[int, ...]] = None, explicit: bool = False) -> bool:
        source = self.systems[source_id]
        if source.owner_id is None or not self.command.can_order(source.owner_id):
            return False
        if amount <= 0 or source.ships < amount:
            return False
        if route is None:
            route = self.shortest_path(source_id, target_id) if explicit else self.diplomatic_route(source_id, target_id, source.owner_id)
        elif not self.route_exists(route) or (not explicit and not self.diplomacy.route_allowed(source.owner_id, route)):
            route = self.shortest_path(source_id, target_id) if explicit else self.diplomatic_route(source_id, target_id, source.owner_id)
        if route is None or len(route) < 2 or route[0] != source_id or route[-1] != target_id:
            return False
        if explicit:
            self.diplomacy.order_aggression(source.owner_id, route)
        source.ships -= amount
        self.fleets.append(Fleet(id=self.next_fleet_id, owner_id=source.owner_id, source_id=source_id, target_id=target_id, ships=float(amount), route=route, route_index=1, segment_progress=0.0, position=source.pos.copy(), aggressive_order=explicit))
        self.next_fleet_id += 1
        return True

    def missile_inbound(self, system_id: int) -> bool:
        return any(missile.target_id == system_id for missile in self.traffic.missiles)

    def launch_player_nuclear(self, target_id: int) -> tuple[bool, str]:
        if not config.NUCLEAR_ENABLED:
            return False, "Nuclear weapons are disabled on this difficulty."
        empire = self.empires[config.PLAYER_ID]
        if not self.command.can_order(config.PLAYER_ID) or self.player_succession_complete:
            return False, "Your command is disabled."
        if empire.missiles_remaining <= 0:
            return False, "You have no missiles remaining."
        if self.nuclear_cooldown > 0.0:
            return False, f"Nuclear launch cooldown: {int(self.nuclear_cooldown)}s remaining."
        target = self.systems[target_id]
        if target.owner_id == config.PLAYER_ID:
            return False, "You cannot nuke your own system."
        if target.id in self.nuked_grace:
            return False, f"{target.name} was recently struck — launch refused."
        if self.missile_inbound(target_id):
            return False, "A missile is already inbound to that system."
        capital_id = self.command.capital(config.PLAYER_ID)
        if capital_id is None:
            return False, "Your command ship must be docked at your capital to launch nuclear missiles."
        origin = self.systems[capital_id]
        if origin.owner_id != config.PLAYER_ID:
            return False, "Your capital is no longer under your control."
        route = self.shortest_path(origin.id, target_id)
        if route is None or len(route) < 2:
            return False, "No route exists from your territory to that system."
        self.diplomacy.aggression(config.PLAYER_ID, target.owner_id)
        empire.missiles_remaining -= 1
        empire.happiness = max(0.0, empire.happiness - config.NUKE_LAUNCHER_HAPPINESS_COST)
        self.nuclear_cooldown = config.NUCLEAR_GLOBAL_COOLDOWN
        self.fleets.append(
            Fleet(
                id=self.next_fleet_id,
                owner_id=config.PLAYER_ID,
                source_id=origin.id,
                target_id=target_id,
                ships=1.0,
                route=route,
                route_index=1,
                segment_progress=0.0,
                is_missile=True,
                position=origin.pos.copy(),
                aggressive_order=True,
            )
        )
        self.next_fleet_id += 1
        self._ship_count_cache = None
        return True, f"Nuclear missile launched at {target.name}."

    def _launch_nuclear(self, source_id: int, target_id: int, ignore_cooldown: bool = False, vetted: bool = False) -> bool:
        """vetted skips the strike assessment for a target the caller has just scored."""
        if not config.NUCLEAR_ENABLED:
            return False
        source = self.systems[source_id]
        if source.owner_id is None or not self.command.can_order(source.owner_id):
            return False
        if self.command.capital(source.owner_id) != source_id:
            return False
        empire = self.empires[source.owner_id]
        if empire.missiles_remaining <= 0:
            return False
        if not ignore_cooldown and self.nuclear_cooldown > 0.0:
            return False
        if self.missile_inbound(target_id):
            return False
        route = self.shortest_path(source_id, target_id)
        if route is None or len(route) < 2:
            return False
        target = self.systems[target_id]
        if not vetted and not self.nuclear_target_allowed(source.owner_id, target):
            return False
        self.pending_messages.append(f"Nuclear launch: {empire.name} targeting {target.name}!")
        empire.missiles_remaining -= 1
        empire.happiness = max(0.0, empire.happiness - config.NUKE_LAUNCHER_HAPPINESS_COST)
        self.nuclear_cooldown = config.NUCLEAR_GLOBAL_COOLDOWN
        self.fleets.append(
            Fleet(
                id=self.next_fleet_id,
                owner_id=source.owner_id,
                source_id=source_id,
                target_id=target_id,
                ships=1.0,
                route=route,
                route_index=1,
                segment_progress=0.0,
                is_missile=True,
                position=source.pos.copy(),
            )
        )
        self.next_fleet_id += 1
        self._ship_count_cache = None
        return True

    def nuclear_target_allowed(self, empire_id, target):
        return strike_scores(self, empire_id, [target])[0] is not None

    def _apply_nuclear_strike(self, node: StarSystem, attacker: int) -> None:
        if node.owner_id is None:
            return
        if node.ships > 0.0:
            loss = node.ships
            node.ships = 0.0
            self.diplomacy.military_loss(attacker, node.owner_id, loss)
            if node.owner_id == config.PLAYER_ID and loss >= 1.0:
                self.pending_messages.append(f"All ships lost at {node.name}!")
        production_damage = config.NUCLEAR_PRODUCTION_DAMAGE
        if production_damage > 0.0:
            node.production *= (1.0 - production_damage)

    def _detonate(self, system: StarSystem, attacker: int, manual: bool = False) -> None:
        self.command.on_nuclear_blast(system.pos, config.NUCLEAR_EFFECT_RADIUS, attacker, manual=manual)
        affected = [system]
        affected.extend(other for other in self._nearby_systems(system.pos, config.NUCLEAR_EFFECT_RADIUS)
                        if other.id != system.id and other.pos.distance_to(system.pos) < config.NUCLEAR_EFFECT_RADIUS)
        for node in affected:
            self.diplomacy.aggression(attacker, node.owner_id)
            self._apply_nuclear_strike(node, attacker)
        if config.NUCLEAR_KILLS_FLEETS:
            destroyed_ids: set[int] = set()
            for fleet in self.fleets:
                if fleet.is_missile or fleet.wormhole_duration:
                    continue
                if fleet.position.distance_to(system.pos) < config.NUCLEAR_EFFECT_RADIUS:
                    self.diplomacy.aggression(attacker, fleet.owner_id)
                    self.diplomacy.military_loss(attacker, fleet.owner_id, fleet.ships)
                    if fleet.owner_id == config.PLAYER_ID and fleet.ships >= 1.0:
                        self.pending_messages.append("A fleet of yours was vaporised in the blast!")
                    destroyed_ids.add(fleet.id)
            if destroyed_ids:
                self.fleets = [f for f in self.fleets if f.id not in destroyed_ids]
        self.nuked_grace[system.id] = config.NUCLEAR_NUKED_GRACE
        self.explosions.append(
            Explosion(
                pos=system.pos.copy(),
                age=0.0,
                max_age=config.EXPLOSION_DURATION,
                peak_radius=config.NUCLEAR_EFFECT_RADIUS,
            )
        )

    def toggle_gathering_point(self, system_id: int) -> bool:
        if system_id not in self.neighbors:
            return False
        if system_id in self.gathering_points:
            self.gathering_points.discard(system_id)
            return True
        self.gathering_points.add(system_id)
        return True

    def shortest_path(self, source_id: int, target_id: int, temporary: bool = True) -> Optional[tuple[int, ...]]:
        return self.routes.shortest(source_id, target_id, temporary)

    def _safe_route(self, source_id: int, target_id: int, empire_id: int, temporary: bool = True) -> Optional[tuple[int, ...]]:
        return self.routes.safe(source_id, target_id, empire_id, temporary)

    def diplomatic_route(self, source_id, target_id, empire_id, temporary=True):
        return self.routes.diplomatic(source_id, target_id, empire_id, temporary)

    def nearest_diplomatic_sources(self, target_id, empire_id, sources, limit, temporary=True):
        return self.routes.nearest_sources(target_id, empire_id, sources, limit, temporary)

    def retreat_route(self, source_id, target_id, empire_id, temporary=True):
        return self.routes.retreat(source_id, target_id, empire_id, temporary)

    def reachable_system_ids(self, source_id: int) -> set[int]:
        return self.routes.reachable(source_id)

    def launch_fleet(self, source_id: int, target_id: int, send_percent: int, explicit: bool = False) -> bool:
        if not (0 <= source_id < len(self.systems) and 0 <= target_id < len(self.systems)):
            return False
        source = self.systems[source_id]
        fraction = max(0.0, min(1.0, send_percent / 100.0))
        amount = math.floor(source.ships * fraction)
        return self._launch_exact(source_id, target_id, amount, explicit=explicit)

    def fleet_position(self, fleet: Fleet) -> pygame.Vector2:
        source = self.systems[fleet.source_id]
        target = self.systems[fleet.target_id]
        return source.pos.lerp(target.pos, min(1.0, fleet.progress))

    def _record_casualties(self, empire_id: int, ships: float) -> None:
        if empire_id is None or ships <= 0.0:
            return
        self._casualty_accum[empire_id] = self._casualty_accum.get(empire_id, 0.0) + ships

    def _resolve_casualties(self, before: Headcount, after: Headcount) -> None:
        losses = before.forces() - after.forces()
        for empire_id in np.flatnonzero(losses > 0.0).tolist():
            self._record_casualties(empire_id, float(losses[empire_id]))

    def _resolve_captures(self) -> None:
        owners = [system.owner_id for system in self.systems]
        if owners != self._prev_owners:
            for system, previous in zip(self.systems, self._prev_owners):
                if system.owner_id is None or system.owner_id == previous:
                    continue
                self.command.on_system_captured(system, previous)
                empire = self.empires[system.owner_id]
                empire.happiness = min(config.HAPPINESS_MAX, empire.happiness + config.EXPANSION_INSTABILITY)
                self._claim_depots(system, system.owner_id, manual=system.id in self._manual_depot_captures)
            self._prev_owners = owners
        self._manual_depot_captures.clear()

    def route_exists(self, route):
        return self.routes.exists(route)

    def repair_wormhole_routes(self, closed):
        for fleet in self.fleets:
            start = fleet.route_index if fleet.segment_progress > 0 or fleet.wormhole_duration else fleet.route_index - 1
            remaining = fleet.route[start:]
            if not any((min(a, b), max(a, b)) in closed for a, b in zip(remaining, remaining[1:])):
                continue
            route = self.shortest_path(remaining[0], fleet.target_id) if fleet.is_missile else self.diplomatic_route(remaining[0], fleet.target_id, fleet.owner_id)
            if route is None and not fleet.is_missile:
                route = self.retreat_route(remaining[0], fleet.target_id, fleet.owner_id)
            if route is not None and (len(route) > 1 or start == fleet.route_index):
                fleet.route = fleet.route[:start] + route
                fleet.target_id = route[-1]
                fleet.wormhole_retry_at = 0.0

    def _repair_fleet_departure(self, fleet, current_id):
        route = self.shortest_path(current_id, fleet.target_id) if fleet.is_missile else self.retreat_route(current_id, fleet.target_id, fleet.owner_id)
        if route is None and fleet.is_missile:
            fleet.wormhole_retry_at = self.sim_time + config.WORMHOLE_ROUTE_RETRY
            return None
        if route is None:
            if fleet.blocked_since is None:
                fleet.blocked_since = self.sim_time
            owner = self.systems[current_id].owner_id
            empire = self.empires[fleet.owner_id]
            autonomous = not empire.is_player or self.autopilot or self.player_succession_complete
            if (autonomous and owner not in (None, fleet.owner_id) and not self.alliances.allied(fleet.owner_id, owner)
                    and config.DIPLOMACY_AI_STALEMATE_DELAY >= 0 and self.sim_time - fleet.blocked_since >= Preferences(empire).war_delay()
                    and self.empire_system_count(fleet.owner_id) == 0):
                self.diplomacy.aggression(fleet.owner_id, owner)
                route = (current_id,)
            else:
                fleet.wormhole_retry_at = self.sim_time + config.WORMHOLE_ROUTE_RETRY
                return None
        fleet.wormhole_retry_at = 0.0
        fleet.route = route if len(route) > 1 else (current_id, current_id)
        fleet.route_index = 1
        fleet.segment_progress = 0.0
        fleet.progress = 0.0
        fleet.target_id = route[-1]
        fleet.blocked_since = None
        return route

    def _measure_leg(self, start_id: int, end_id: int) -> tuple:
        start, end = self.systems[start_id], self.systems[end_id]
        leg = self._legs[start_id][end_id] = (end, start.pos, end.pos, max(1.0, start.pos.distance_to(end.pos)))
        return leg

    def _update_fleets(self, dt: float) -> None:
        arrived: list[Fleet] = []
        detonations: list[Fleet] = []
        surviving_fleets: list[Fleet] = []
        active_wormholes = self.wormholes.active
        temporary_enabled = self.wormholes.settings is not None or bool(self.wormholes.active)
        graph = self.travel_neighbors
        minimum_ships = config.COMBAT_MIN_SHIPS
        fleet_travel = config.FLEET_SPEED * dt
        missile_travel = config.FLEET_SPEED * config.NUCLEAR_MISSILE_SPEED_MULT * dt
        legs = self._legs
        hostile = self.diplomacy.hostile
        for fleet in self.fleets:
            if not fleet.is_missile and fleet.ships <= minimum_ships:
                continue
            route = fleet.route
            route_index = fleet.route_index
            progress = fleet.segment_progress
            if not fleet.wormhole_duration and route_index < len(route):
                start_id = route[route_index - 1]
                end_id = route[route_index]
                if progress > 0.0 or (not temporary_enabled and start_id != end_id):
                    end, start_pos, end_pos, length = legs[start_id].get(end_id) or self._measure_leg(start_id, end_id)
                    owner = end.owner_id
                    progress += (missile_travel if fleet.is_missile else fleet_travel) / length
                    if progress < 1.0 and (owner is None or owner == fleet.owner_id or fleet.is_missile or hostile(fleet.owner_id, owner)):
                        fleet.blocked_since = None
                        fleet.wormhole_retry_at = 0.0
                        fleet.segment_progress = progress
                        fleet.position = start_pos.lerp(end_pos, progress)
                        surviving_fleets.append(fleet)
                        continue
            speed = config.FLEET_SPEED
            if fleet.is_missile:
                speed *= config.NUCLEAR_MISSILE_SPEED_MULT
            current_id = fleet.route[fleet.route_index - 1]
            next_id = fleet.route[fleet.route_index] if fleet.route_index < len(fleet.route) else fleet.route[-1]
            if not fleet.wormhole_duration and fleet.segment_progress <= 0.0 and (temporary_enabled or current_id == next_id) and next_id not in graph.get(current_id, ()):
                if fleet.wormhole_retry_at > self.sim_time:
                    surviving_fleets.append(fleet)
                    continue
                route = self._repair_fleet_departure(fleet, current_id)
                if route is None:
                    surviving_fleets.append(fleet)
                    continue
                if len(route) == 1:
                    (detonations if fleet.is_missile else arrived).append(fleet)
                    continue
                next_id = route[1]
            fleet.wormhole_retry_at = 0.0
            current_system = self.systems[current_id]
            next_system = self.systems[next_id]
            if not fleet.is_missile and not fleet.wormhole_duration and next_system.owner_id not in (None, fleet.owner_id) and not self.diplomacy.hostile(fleet.owner_id, next_system.owner_id):
                if fleet.aggressive_order:
                    self.diplomacy.aggression(fleet.owner_id, next_system.owner_id)
                    fleet.blocked_since = None
                else:
                    retreat = self.retreat_route(current_id, fleet.target_id, fleet.owner_id)
                    current_allowed = current_system.owner_id in (None, fleet.owner_id) or self.diplomacy.hostile(fleet.owner_id, current_system.owner_id)
                    if retreat is None or (fleet.segment_progress > 0 and not current_allowed):
                        if fleet.blocked_since is None:
                            fleet.blocked_since = self.sim_time
                        if not self.alliances.allied(fleet.owner_id, next_system.owner_id) and config.DIPLOMACY_AI_STALEMATE_DELAY >= 0 and self.sim_time - fleet.blocked_since >= Preferences(self.empires[fleet.owner_id]).war_delay():
                            self.diplomacy.aggression(fleet.owner_id, next_system.owner_id)
                            fleet.blocked_since = None
                        else:
                            surviving_fleets.append(fleet)
                            continue
                    else:
                        fleet.blocked_since = None
                        fleet.target_id = retreat[-1]
                        fleet.progress = 0.0
                        if fleet.segment_progress > 0.0:
                            fleet.route = (next_id,) + retreat
                            fleet.route_index = 1
                            fleet.segment_progress = max(0.0, 1.0 - fleet.segment_progress)
                            current_system, next_system = next_system, current_system
                        elif len(retreat) == 1:
                            arrived.append(fleet)
                            continue
                        else:
                            fleet.route = retreat
                            fleet.route_index = 1
                            fleet.segment_progress = 0.0
                            next_system = self.systems[retreat[1]]
            else:
                fleet.blocked_since = None
            if active_wormholes and not fleet.wormhole_duration and fleet.segment_progress <= 0.0 and dt > 0.0 and self.wormholes.edge(current_system.id, next_system.id) is not None:
                fleet.wormhole_duration = self.wormholes.travel_time
            if fleet.wormhole_duration:
                fleet.segment_progress += dt / fleet.wormhole_duration
            else:
                segment_distance = current_system.pos.distance_to(next_system.pos)
                fleet.segment_progress += (speed * dt) / max(1.0, segment_distance)
            if fleet.segment_progress < 1.0:
                if not fleet.wormhole_duration:
                    fleet.position = current_system.pos.lerp(next_system.pos, min(1.0, fleet.segment_progress))
            else:
                fleet.position = next_system.pos
                if fleet.wormhole_duration:
                    if not fleet.is_missile and fleet.owner_id == config.PLAYER_ID and fleet.aggressive_order:
                        self.achievements.award("wormhole")
                    fleet.wormhole_duration = 0.0
                    if not fleet.is_missile and next_system.owner_id not in (None, fleet.owner_id) and not self.diplomacy.hostile(fleet.owner_id, next_system.owner_id):
                        if fleet.aggressive_order:
                            self.diplomacy.aggression(fleet.owner_id, next_system.owner_id)
                        else:
                            route = self._repair_fleet_departure(fleet, next_system.id)
                            if route is None:
                                fleet.route = (next_system.id, next_system.id)
                                fleet.route_index = 1
                                fleet.segment_progress = 0.0
                            surviving_fleets.append(fleet)
                            continue
                if fleet.route_index >= len(fleet.route) - 1:
                    fleet.progress = 1.0
                    if fleet.is_missile:
                        detonations.append(fleet)
                    else:
                        arrived.append(fleet)
                    continue
                else:
                    fleet.route_index += 1
                    fleet.segment_progress = 0.0
                    if not fleet.is_missile and next_system.owner_id != fleet.owner_id:
                        old_owner = next_system.owner_id
                        before = next_system.ships
                        fleet_before = fleet.ships
                        if next_system.ships > config.COMBAT_MIN_SHIPS:
                            if fleet.ships > next_system.ships:
                                next_system.owner_id = fleet.owner_id
                                next_system.ships = 0.0
                            else:
                                next_system.ships = max(0.0, next_system.ships - fleet.ships)
                                fleet.ships = 0.0
                        else:
                            next_system.owner_id = fleet.owner_id
                            next_system.ships = 0.0
                        self.diplomacy.military_loss(fleet.owner_id, old_owner, before - next_system.ships)
                        self.diplomacy.military_loss(old_owner, fleet.owner_id, fleet_before - fleet.ships)
                        if next_system.owner_id != old_owner:
                            self.diplomacy.conquest(fleet.owner_id, old_owner)
                            self._record_capture_achievement_source(next_system, fleet)
                            self.command.on_system_captured(next_system, old_owner, manual=fleet.aggressive_order)
            if fleet.is_missile or fleet.ships > config.COMBAT_MIN_SHIPS:
                surviving_fleets.append(fleet)
        self.fleets = surviving_fleets
        for fleet in arrived:
            target = self.systems[fleet.target_id]
            old_owner = target.owner_id
            defenders = target.ships
            attackers = fleet.ships
            if old_owner != fleet.owner_id:
                if old_owner is not None and not self.diplomacy.hostile(fleet.owner_id, old_owner):
                    if not fleet.aggressive_order:
                        fleet.route = (target.id, target.id)
                        fleet.route_index = 1
                        fleet.segment_progress = 0.0
                        self.fleets.append(fleet)
                        continue
                    self.diplomacy.aggression(fleet.owner_id, old_owner)
            resolve_fleet_arrival(fleet, target)
            if old_owner != fleet.owner_id:
                if target.owner_id == fleet.owner_id:
                    self.diplomacy.military_loss(fleet.owner_id, old_owner, defenders)
                    self.diplomacy.military_loss(old_owner, fleet.owner_id, max(0.0, attackers - target.ships))
                    self.diplomacy.conquest(fleet.owner_id, old_owner)
                    self._record_capture_achievement_source(target, fleet)
                    self.command.on_system_captured(target, old_owner, manual=fleet.aggressive_order)
                else:
                    self.diplomacy.military_loss(fleet.owner_id, old_owner, defenders - target.ships)
                    self.diplomacy.military_loss(old_owner, fleet.owner_id, attackers)
        for fleet in detonations:
            target = self.systems[fleet.target_id]
            self._detonate(target, fleet.owner_id, manual=fleet.aggressive_order)
        self._merge_fleets()

    def _record_capture_achievement_source(self, system, fleet):
        if system.hidden_nukes and fleet.owner_id == config.PLAYER_ID and fleet.aggressive_order:
            self._manual_depot_captures.add(system.id)
        else:
            self._manual_depot_captures.discard(system.id)

    def _merge_fleets(self) -> None:
        if len(self.fleets) < config.FLEET_MERGE_THRESHOLD:
            return
        segments: dict[tuple[int, int, int, int, bool, float | None], Fleet] = {}
        merged: list[Fleet] = []
        for fleet in self.fleets:
            if fleet.is_missile or fleet.wormhole_duration or fleet.wormhole_retry_at or fleet.route_index >= len(fleet.route):
                merged.append(fleet)
                continue
            key = (fleet.owner_id, fleet.target_id, fleet.route[fleet.route_index - 1], fleet.route[fleet.route_index], fleet.aggressive_order, fleet.blocked_since)
            lead = segments.get(key)
            if lead is None:
                segments[key] = fleet
                merged.append(fleet)
                continue
            total = lead.ships + fleet.ships
            if total > 0.0:
                lead.segment_progress = (
                    lead.segment_progress * lead.ships + fleet.segment_progress * fleet.ships
                ) / total
            lead.ships = total
        self.fleets = merged

    @staticmethod
    def _grid_buckets(grid, col_min, col_max, row_min, row_max):
        area = (col_max - col_min + 1) * (row_max - row_min + 1)
        if area > len(grid) * 4:
            keys = sorted(key for key in grid if col_min <= key[0] <= col_max and row_min <= key[1] <= row_max)
            for key in keys:
                yield grid[key]
        else:
            for col in range(col_min, col_max + 1):
                for row in range(row_min, row_max + 1):
                    bucket = grid.get((col, row))
                    if bucket:
                        yield bucket

    def _emit_combat_stream_shots(
        self,
        stream_key: tuple[str, int, int],
        shooter_pos: pygame.Vector2,
        target_pos: pygame.Vector2,
        color: tuple[int, int, int],
        shots_per_second: float,
        dt: float,
        visual_dt: float,
        allowance: int,
    ) -> int:
        if shots_per_second <= 0.0 or dt <= 0.0:
            return 0
        self._active_shot_streams.add(stream_key)
        interval = 1.0 / shots_per_second
        elapsed = self._shot_stream_elapsed.get(stream_key, 0.0) + dt
        shot_count = int((elapsed + interval * 1e-9) / interval)
        self._shot_stream_elapsed[stream_key] = max(0.0, elapsed - shot_count * interval)
        if shot_count <= 0 or allowance <= 0:
            return 0
        max_lifetime = config.SHOT_LIFETIME
        first_index = max(0, shot_count - allowance)
        emitted = 0
        visual_scale = visual_dt / dt
        for index in range(first_index, shot_count):
            age = (elapsed - (index + 1) * interval) * visual_scale
            lifetime = max_lifetime - age
            if lifetime <= 0.0:
                continue
            start = shooter_pos.copy() + pygame.Vector2(
                self.visual_rng.uniform(-8.0, 8.0),
                self.visual_rng.uniform(-8.0, 8.0),
            )
            end = target_pos.copy() + pygame.Vector2(
                self.visual_rng.uniform(-15.0, 15.0),
                self.visual_rng.uniform(-15.0, 15.0),
            )
            self.combat_shots.append(
                CombatShot(
                    start=start,
                    end=end,
                    color=color,
                    lifetime=lifetime,
                    max_lifetime=max_lifetime,
                )
            )
            emitted += 1
        return emitted

    def _diplomatic_fire(self, shooter, target, *args):
        before = target.ships
        fire_at_target(shooter, target, *args)
        self.diplomacy.military_loss(shooter.owner_id, target.owner_id, before - target.ships)

    def _update_standoff_combat(self, dt: float, visual_dt: float):
        shot_allowance = max(0, config.MAX_VISIBLE_SHOTS - len(self.combat_shots))
        self._active_shot_streams.clear()
        systems = self.systems
        empires = self.empires
        minimum_ships = config.COMBAT_MIN_SHIPS
        volleys, engaged_fleets = self.engagements.find()
        yield
        fired = 0
        for system_id, target_ids in volleys.items():
            fired += len(target_ids)
            if fired > 32:
                fired = 0
                yield
            system = systems[system_id]
            if system.ships <= minimum_ships:
                continue
            shooter_range = gun_range(system)
            shooter_color = empires[system.owner_id].color
            for target_id in target_ids:
                other = systems[target_id]
                if other.ships <= minimum_ships or other.pos.distance_to(system.pos) > shooter_range:
                    continue
                self._diplomatic_fire(system, other, system.pos, other.pos, dt, config.SYSTEM_VS_SYSTEM_PER_SHIP, self.rng, True)
                shot_allowance -= self._emit_combat_stream_shots(
                    ("system", system.id, other.id),
                    system.pos,
                    other.pos,
                    shooter_color,
                    config.DEFENDER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                self.active_combat[other.id] = self.active_combat.get(other.id, 0.0) + config.SYSTEM_VS_SYSTEM_PER_SHIP
        seen_pairs: set[tuple[int, int]] = set()
        for fleet, nearby_systems, nearby_fleets in engaged_fleets:
            fired += len(nearby_systems) + len(nearby_fleets)
            if fired > 32:
                fired = 0
                yield
            if fleet.ships <= minimum_ships:
                continue
            shooter_range = gun_range(fleet)
            shooter_color = empires[fleet.owner_id].color
            position = fleet.position
            for system_id in nearby_systems:
                system = systems[system_id]
                if system.ships <= minimum_ships or fleet.ships <= minimum_ships:
                    continue
                if position.distance_to(system.pos) > gun_range(system):
                    continue
                self._diplomatic_fire(system, fleet, system.pos, position, dt, config.SYSTEM_VS_SYSTEM_PER_SHIP, self.rng, True)
                shot_allowance -= self._emit_combat_stream_shots(
                    ("system-fleet", system.id, fleet.id),
                    system.pos,
                    position,
                    empires[system.owner_id].color,
                    config.DEFENDER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
            if fleet.ships <= minimum_ships:
                continue
            for system_id in nearby_systems:
                system = systems[system_id]
                if system.ships <= minimum_ships or position.distance_to(system.pos) > shooter_range:
                    continue
                self._diplomatic_fire(fleet, system, position, system.pos, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                shot_allowance -= self._emit_combat_stream_shots(
                    ("fleet-system", fleet.id, system.id),
                    position,
                    system.pos,
                    shooter_color,
                    config.ATTACKER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                self.active_combat[system.id] = self.active_combat.get(system.id, 0.0) + config.FLEET_VS_FLEET_PER_SHIP * config.DEFENDER_BONUS
            for other in nearby_fleets:
                if other.ships <= minimum_ships or position.distance_to(other.position) > shooter_range:
                    continue
                pair = (fleet.id, other.id) if fleet.id < other.id else (other.id, fleet.id)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                self._diplomatic_fire(fleet, other, position, other.position, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                shot_allowance -= self._emit_combat_stream_shots(
                    ("fleet-fleet", fleet.id, other.id),
                    position,
                    other.position,
                    shooter_color,
                    config.ATTACKER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                if other.position.distance_to(position) <= gun_range(other):
                    self._diplomatic_fire(other, fleet, other.position, position, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                    shot_allowance -= self._emit_combat_stream_shots(
                        ("fleet-fleet", other.id, fleet.id),
                        other.position,
                        position,
                        empires[other.owner_id].color,
                        config.ATTACKER_SHOTS_PER_SECOND,
                        dt,
                        visual_dt,
                        shot_allowance,
                    )
        for stream_key in tuple(self._shot_stream_elapsed):
            if stream_key not in self._active_shot_streams:
                del self._shot_stream_elapsed[stream_key]
        self.fleets = [f for f in self.fleets if f.is_missile or f.ships > config.COMBAT_MIN_SHIPS]
        if len(self.combat_shots) > config.MAX_VISIBLE_SHOTS:
            self.combat_shots = self.combat_shots[-config.MAX_VISIBLE_SHOTS:]

    def _update_happiness(self, dt: float) -> None:
        decay = math.exp(-dt / config.CASUALTY_WINDOW)
        for empire in self.living:
            self._casualty_accum[empire.id] = self._casualty_accum.get(empire.id, 0.0) * decay
            fleet_size = self.empire_ship_count(empire.id)
            if fleet_size < 1.0:
                continue
            metric = self._casualty_accum.get(empire.id, 0.0) / fleet_size
            if metric < 0.01:
                empire.happiness += config.HAPPINESS_PEACETIME_RECOVERY * dt
            elif metric > 0.08:
                empire.happiness -= (
                    config.CASUALTY_UNREST_FACTOR
                    * metric
                    * dt
                    / max(config.UNREST_TOLERANCE_FLOOR, empire.unrest_tolerance)
                )
            empire.happiness = max(0.0, min(config.HAPPINESS_MAX, empire.happiness))

    def _update_rebellions(self, dt: float) -> None:
        for _ in self._update_rebellions_iter(dt):
            pass

    def _update_rebellions_iter(self, dt: float):
        self.rebellion_timer += dt
        if self.rebellion_timer < config.REBELLION_CHECK_INTERVAL:
            return
        self.rebellion_timer -= config.REBELLION_CHECK_INTERVAL
        self.recent_defections = {key: entry for key, entry in self.recent_defections.items()
                                  if self.sim_time - entry[1] < config.PERSONALITY_DEFECTION_MEMORY
                                  and self.empires[key[0]].alive and self.systems[key[1]].owner_id == entry[0]}
        for empire in list(self.living):
            if empire.happiness >= config.HAPPINESS_REBELLION_THRESHOLD:
                continue
            self._check_empire_unrest(empire)
            yield

    def _check_empire_unrest(self, empire: Empire) -> None:
        severity = (config.HAPPINESS_REBELLION_THRESHOLD - empire.happiness) / config.HAPPINESS_REBELLION_THRESHOLD
        severity = max(0.0, min(1.0, severity))
        owned = [system for system in self.systems if system.owner_id == empire.id]
        if len(owned) <= 1:
            return
        capital_id = self.command.capital(empire.id)
        candidates: list[StarSystem] = []
        for system in owned:
            if system.id == capital_id:
                continue
            ship_factor = config.REBELLION_SHIP_SCALE / (config.REBELLION_SHIP_SCALE + max(0.0, system.ships))
            chance = config.REBELLION_BASE_CHANCE * severity * severity * ship_factor
            if self.rng.random() < chance:
                candidates.append(system)
        if not candidates:
            return
        spark = self.rng.choice(candidates)
        rebel_empires = [e for e in self.living if e.is_rebel]
        can_rebel = len(rebel_empires) < config.MAX_REBEL_EMPIRES
        neighbours = [
            self.systems[nid]
            for nid in self.neighbors[spark.id]
            if self.systems[nid].owner_id is not None
            and self.systems[nid].owner_id != empire.id
        ]
        betray_chance = config.BETRAYAL_WEIGHT if neighbours else 0.0
        if not can_rebel:
            betray_chance = 1.0
        if neighbours and self.rng.random() < betray_chance:
            self._betray_to_neighbour(empire, spark, neighbours)
        else:
            self._spark_revolt(empire, spark, candidates)

    def _betray_to_neighbour(self, empire: Empire, system: StarSystem, neighbours: list[StarSystem]) -> None:
        if system.id == self.command.capital(empire.id):
            return

        def neighbour_weight(node: StarSystem) -> float:
            return node.ships + self.empires[node.owner_id].happiness
        best = max(neighbours, key=neighbour_weight)
        new_owner = best.owner_id
        self.diplomacy.defection(new_owner, empire.id, [system])
        system.owner_id = new_owner
        self.gathering_points.discard(system.id)
        self._claim_depots(system, new_owner)
        if empire.is_player:
            self.pending_messages.append(f"{system.name} has defected to the {self.empires[new_owner].name}!")
        elif new_owner == config.PLAYER_ID:
            self.pending_messages.append(f"{system.name} has joined your empire, abandoning the {empire.name}.")

    def _pick_rebel_color(self) -> tuple[int, int, int]:
        active_ids = {system.owner_id for system in self.systems if system.owner_id is not None}
        active_ids.update(fleet.owner_id for fleet in self.fleets)
        active_ids.update(self.command.ships)
        taken = [empire.color for empire in self.empires if empire.id in active_ids]
        taken.append(config.NEUTRAL_COLOR)
        return most_distinct([*config.REBEL_COLORS, *palette(self.visual_rng.uniform(0.0, 5.0))], taken)

    def _spark_revolt(self, empire: Empire, spark: StarSystem, candidates: list[StarSystem]) -> None:
        capital_id = self.command.capital(empire.id)
        if spark.id == capital_id:
            return
        defectors: dict[int, StarSystem] = {spark.id: spark}
        committed: set[int] = {spark.id}
        for system in candidates:
            if system.id == spark.id or system.id == capital_id:
                continue
            if system.pos.distance_to(spark.pos) <= config.REVOLT_SECTOR_RADIUS:
                defectors[system.id] = system
                committed.add(system.id)

        frontier: set[int] = set(committed)
        while frontier:
            next_frontier: set[int] = set()
            for sid in frontier:
                for nid in self.neighbors[sid]:
                    if nid in committed:
                        continue
                    system = self.systems[nid]
                    if system.id == capital_id or system.owner_id != empire.id:
                        continue
                    if system.pos.distance_to(spark.pos) > config.REVOLT_SECTOR_RADIUS:
                        continue
                    ship_factor = config.REBELLION_SHIP_SCALE / (config.REBELLION_SHIP_SCALE + max(0.0, system.ships))
                    if self.rng.random() >= config.REVOLT_SPREAD_CHANCE * ship_factor * ship_factor:
                        continue
                    committed.add(nid)
                    defectors[nid] = system
                    next_frontier.add(nid)
            frontier = next_frontier

        owned = [s for s in self.systems if s.owner_id == empire.id]
        if len(defectors) >= len(owned):
            keeper = max(owned, key=lambda s: s.ships)
            defectors.pop(keeper.id, None)
        defector_list = list(defectors.values())
        if not defector_list:
            return

        rebel_empires = [e for e in self.living if e.is_rebel]
        if len(rebel_empires) >= config.MAX_REBEL_EMPIRES:
            nearest_rebel = None
            min_distance = float('inf')
            for rebel in rebel_empires:
                rebel_systems = [s for s in self.systems if s.owner_id == rebel.id]
                if not rebel_systems:
                    continue
                closest_dist = min(spark.pos.distance_to(s.pos) for s in rebel_systems)
                if closest_dist < min_distance:
                    min_distance = closest_dist
                    nearest_rebel = rebel
            if nearest_rebel is not None:
                self.diplomacy.defection(nearest_rebel.id, empire.id, defector_list)
                for system in defector_list:
                    system.owner_id = nearest_rebel.id
                    self.gathering_points.discard(system.id)
                    self._claim_depots(system, nearest_rebel.id)
                if empire.is_player:
                    self.pending_messages.append(
                        f"{len(defector_list)} systems in your {spark.name} sector have defected to the {nearest_rebel.name}!"
                    )
                return

        original = self._rebirth_candidate(spark.id)
        suffix = self.rng.choice(config.REBEL_EMPIRE_SUFFIXES)
        name = f"{original.name} Reborn" if original is not None else f"{spark.name} {suffix}"
        color = original.color if original is not None else self._pick_rebel_color()
        rebel = Empire(
            id=self.next_empire_id,
            name=name,
            color=color,
            is_player=False,
            alive=True,
            missiles_remaining=0,
            happiness=config.REBEL_HAPPINESS,
            is_rebel=True,
            unrest_tolerance=self._unrest_tolerance(config.REBEL_HAPPINESS),
            personality=dict(original.personality) if original is not None else profile_for(name, self.next_empire_id, self.personality_rng, parent=empire.personality),
            reborn_from=original.id if original is not None else None,
        )
        self.next_empire_id += 1
        self.empires.append(rebel)
        self.living.append(rebel)
        self.diplomacy.add_rebel(rebel.id, empire.id)
        self.diplomacy.defection(rebel.id, empire.id, defector_list)

        for system in defector_list:
            system.owner_id = rebel.id
            self.gathering_points.discard(system.id)
            self._claim_depots(system, rebel.id)

        self.command.establish(rebel.id)

        if empire.is_player:
            self.pending_messages.append(
                f"{len(defector_list)} systems in the {spark.name} sector have risen in revolt! The {rebel.name} declares independence."
            )

    def _update_empire_status(self, achievement_step=False, achievement_final=True) -> None:
        tracker = self.achievements if achievement_step else None
        if tracker is not None and tracker.track_military:
            tracker.observe_military(self._ships_up_to(tracker.player, config.ACHIEVEMENT_LOW_SHIPS))
        owners = {system.owner_id for system in self.systems}
        owners.update([fleet.owner_id for fleet in self.fleets])
        owners.update(self.command.ships)
        owners.discard(None)
        if owners != {empire.id for empire in self.living}:
            for empire in self.empires:
                empire.alive = empire.id in owners
            self.living = [empire for empire in self.empires if empire.alive]
            self._empires_fell = True
        if tracker is not None and achievement_final:
            tracker.finish_step(owners)

    def _ships_up_to(self, empire_id: int, threshold: float) -> float:
        """An empire's warships, counting no further once the threshold is passed."""
        ships = self.empires[empire_id].escorts
        for system in self.systems:
            if ships > threshold:
                return ships
            if system.owner_id == empire_id:
                ships += system.ships
        for fleet in self.fleets:
            if ships > threshold:
                return ships
            if fleet.owner_id == empire_id and not fleet.is_missile:
                ships += fleet.ships
        return ships

    def _forget_fallen(self) -> None:
        self._empires_fell = False
        living = {empire.id for empire in self.living}
        self._casualty_accum = {owner: value for owner, value in self._casualty_accum.items() if owner in living}
        self.colonization_origin = {owner: value for owner, value in self.colonization_origin.items() if owner in living}
        self.diplomacy.forget_fallen()

    def system_at(self, position: tuple[int, int], radius: float = 18) -> Optional[StarSystem]:
        point = pygame.Vector2(position)
        candidates = self._nearby_systems(point, radius)
        if not candidates:
            return None
        return min(candidates, key=lambda system: (system.pos.distance_to(point), system.id))

    def get_system(self, system_id: int) -> StarSystem:
        return self.systems[system_id]

    def get_empire(self, empire_id: int) -> Empire:
        return self.empires[empire_id]

    def get_neighbors(self, system_id: int) -> list[StarSystem]:
        return [self.systems[neighbor_id] for neighbor_id in self.neighbors[system_id]]

    def is_neighbor(self, first_id: int, second_id: int) -> bool:
        return second_id in self.neighbors[first_id]

    def system_counts(self) -> dict[int, int]:
        """Systems held by each empire that holds any."""
        counts = Counter([system.owner_id for system in self.systems])
        del counts[None]
        return counts

    def owned_systems(self, empire_id: int) -> list[StarSystem]:
        if self.settled:
            return list(self.territory.of(empire_id).systems)
        return [system for system in self.systems if system.owner_id == empire_id]

    def empire_system_count(self, empire_id: int) -> int:
        if self.settled:
            return self.territory.count(empire_id)
        return [system.owner_id for system in self.systems].count(empire_id)

    def empire_ship_count(self, empire_id: int) -> float:
        counts = self._ship_count_cache
        if counts is None:
            counts = self._ship_count_cache = Headcount(self).totals()
        return counts[empire_id] if empire_id < len(counts) else 0.0

    def empire_strength(self, empire_id: int) -> float:
        planets = self.empire_system_count(empire_id)
        if planets <= 0:
            return 0.0
        ships = self.empire_ship_count(empire_id)
        return (ships+1) * planets

    def living_empires(self) -> list[Empire]:
        return list(self.living)

    def winner(self) -> Optional[Empire]:
        return self.living[0] if len(self.living) == 1 else None

    def player_defeated(self) -> bool:
        return not self.empires[config.PLAYER_ID].alive

    def player_won(self) -> bool:
        winner = self.winner()
        return (
            not self.player_succession_complete
            and self.empires[config.PLAYER_ID].alive
            and winner is not None
            and winner.id == config.PLAYER_ID
        )

    def player_succeeded_by_own_empire(self) -> bool:
        """True when the player is dead but their former empire is the winner."""
        if not self.player_succession_complete:
            return False
        winner = self.winner()
        return winner is not None and winner.id == config.PLAYER_ID

    def player_eliminated_and_lost(self) -> bool:
        """True when the player is dead and some other empire won."""
        if not self.player_succession_complete:
            return False
        winner = self.winner()
        return winner is not None and winner.id != config.PLAYER_ID

    def _build_spatial_grid(self) -> None:
        self.spatial_grid.clear()
        cell_size = self.grid_cell_size
        for system in self.systems:
            key = (int(system.pos.x // cell_size), int(system.pos.y // cell_size))
            if key not in self.spatial_grid:
                self.spatial_grid[key] = []
            self.spatial_grid[key].append(system.id)

    def _nearby_systems(self, pos: pygame.Vector2, radius: float, allowed_owners=None) -> list[StarSystem]:
        cell_size = self.grid_cell_size
        col_min = int((pos.x - radius) // cell_size)
        col_max = int((pos.x + radius) // cell_size)
        row_min = int((pos.y - radius) // cell_size)
        row_max = int((pos.y + radius) // cell_size)
        result: list[StarSystem] = []
        systems = self.systems
        sqrt = math.sqrt
        px = pos.x
        py = pos.y
        for bucket in self._grid_buckets(self.spatial_grid, col_min, col_max, row_min, row_max):
            for sid in bucket:
                system = systems[sid]
                if allowed_owners is None or system.owner_id in allowed_owners:
                    sp = system.pos
                    dx = sp.x - px
                    dy = sp.y - py
                    if sqrt(dx * dx + dy * dy) <= radius:
                        result.append(system)
        return result