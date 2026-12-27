from __future__ import annotations

from collections import deque
import colorsys
import math
import random
from typing import Optional

import pygame

from . import config

try:
    import numpy as np
except ImportError:
    np = None
from .combat import fire_at_target, gun_range, resolve_fleet_arrival
from .command import CommandDirector
from .diplomacy import Diplomacy
from .alliance import AllianceDirector
from .achievements import CampaignAchievements
from .wormholes import WormholeDirector
from .personality import Preferences, profile_for
from .models import CombatImpact, CombatShot, Empire, Explosion, Fleet, StarSystem
from .galaxy_generation import GalaxyLayout, generate_random_galaxy, resolve_empire_starts

class _HostileRows:
    __slots__ = ("diplomacy",)

    def __init__(self, diplomacy):
        self.diplomacy = diplomacy

    def __getitem__(self, empire_id):
        return self.diplomacy.hostile_row(empire_id)


class Galaxy:
    def __init__(self, seed: Optional[int] = None, layout: GalaxyLayout | None = None):
        self.rng = random.Random(seed)
        self.personality_rng = random.Random(None if seed is None else seed ^ 0xA17ECAFE)
        self.visual_rng = random.Random(None if seed is None else seed ^ 0x5EEDC0DE)
        self.layout = layout
        self.empire_count = config.EMPIRE_COUNT
        self.systems: list[StarSystem] = []
        self.empires: list[Empire] = []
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
        self.new_ship_accum: dict[int, float] = {}
        self._accum_owner: dict[int, Optional[int]] = {}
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
        self._prev_owners: dict[int, Optional[int]] = {}
        self.sim_time = 0.0
        self.colonization_history: dict[int, list[float]] = {}
        self.colonization_start: dict[int, float] = {}
        self.colonization_delay: dict[int, float] = {}
        self.colonization_origin: dict[int, set[int]] = {}

        self.grid_cell_size = config.COMBAT_RANGE * 2.0
        self.spatial_grid: dict[tuple[int, int], list[int]] = {}
        self._ai_owned = None
        self._static_combat_nearby = {}
        self._combat_arrays = None
        self._hostile_matrix = None
        self._hostile_matrix_key = None
        self.path_cache: dict[tuple[int, int, bool], Optional[tuple[int, ...]]] = {}
        self._owner_version = 0
        self.view_version = 0
        self._owner_snapshot = None
        self._passable_version = -1
        self._passable_cache = {}
        self._route_caches = [[None, {}], [None, {}]]
        self._ship_count_cache: Optional[dict[int, float]] = None
        self._combat_tick_accum = 0.0
        self._combat_tick_visual_accum = 0.0
        self._gather_dispatch_timers: dict[int, float] = {}

        self.generate()

    def generate(self) -> None:
        self.achievements = None
        self._manual_depot_captures = set()
        self.systems.clear()
        self.empires.clear()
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
        self.new_ship_accum.clear()
        self._accum_owner.clear()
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
        self.spatial_grid.clear()
        self.path_cache.clear()
        self._ai_owned = None
        self._static_combat_nearby.clear()
        self._combat_arrays = None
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
        self.wormholes.reset()
        self.wormholes.install_permanent((self._layout_index[a], self._layout_index[b]) for a, b in layout.permanent_wormholes)
        self._place_nuclear_depots(layout)
        self._create_empires(layout)
        self.diplomacy.initialize(self._active_empire_indices, layout.roster)
        self.alliances.reset()
        self._assign_starts(layout)
        self.original_starts = {system.owner_id: system.id for system in self.systems if system.owner_id is not None}
        self._build_rebirth_regions()
        self.command.initialize()
        self.diplomacy.sync()
        self._build_spatial_grid()
        self._prev_owners = {system.id: system.owner_id for system in self.systems}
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
        self.edges = {tuple(sorted((index[a], index[b]))) for a, b in layout.edges}
        self.neighbors = {system.id: set() for system in self.systems}
        for a, b in self.edges:
            self.neighbors[a].add(b)
            self.neighbors[b].add(a)
        self._layout_index = index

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
        active = {empire.reborn_from for empire in self.empires if empire.is_rebel and empire.alive}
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
        self.diplomacy.begin()
        if self.achievements.track_military and not self.achievements.had_military:
            self.achievements.observe_military(self.diplomacy.totals["military"].get(self.achievements.player, 0.0))
        forces_before = self._snapshot_forces()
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
        self._resolve_casualties(forces_before)
        self._resolve_captures()
        self._refresh_owner_version()
        yield
        self._update_happiness(dt)
        yield
        yield from self._update_rebellions_iter(dt)
        self._update_empire_status()
        yield
        self.diplomacy.flush()
        self.command.update(dt)
        self._update_empire_status(achievement_step=True, achievement_final=achievement_final)
        self._refresh_owner_version()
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
        owned_counts: dict[int, int] = {}
        total_systems = len(self.systems)
        for system in self.systems:
            if system.owner_id is None:
                continue
            owned_counts[system.owner_id] = owned_counts.get(system.owner_id, 0) + 1

        efficiencies = {owner: self._empire_production_efficiency(count, total_systems) for owner, count in owned_counts.items()}
        for system in self.systems:
            if system.owner_id is None:
                continue
            if self._accum_owner.get(system.id) != system.owner_id:
                self._accum_owner[system.id] = system.owner_id
                self.new_ship_accum[system.id] = 0.0
                self._begin_colonization(system, owned_counts[system.owner_id])
            efficiency = efficiencies[system.owner_id]
            colonization_output = self._colonization_output(system)

            active_penalty = 1.0
            if system.id in self.active_combat:
                active_penalty = max(0.3, 1.0 - self.active_combat[system.id] * 0.1)

            gain = system.production * dt * efficiency * active_penalty * colonization_output
            system.ships += gain

            self.new_ship_accum[system.id] = self.new_ship_accum.get(system.id, 0.0) + gain
            self.active_combat[system.id] = max(0.0, self.active_combat.get(system.id, 0.0) - dt * 2.0)

            if system.owner_id == config.PLAYER_ID and self.gathering_points and system.id not in self.gathering_points:
                timer = self._gather_dispatch_timers.get(system.id, 0.0) - dt
                if timer <= 0.0:
                    self._gather_dispatch_timers[system.id] = config.GATHERING_DISPATCH_INTERVAL
                    if self.new_ship_accum.get(system.id, 0.0) >= config.SHIP_DISPATCH_THRESHOLD:
                        self._dispatch_accumulated(system)
                else:
                    self._gather_dispatch_timers[system.id] = timer

    def _dispatch_accumulated(self, system: StarSystem) -> None:
        accumulated = self.new_ship_accum[system.id]
        amount = min(int(accumulated), int(system.ships))
        if amount < 1:
            return
        empire_id = system.owner_id
        best_score = None
        best_sid = None
        best_route = None
        for sid in self.gathering_points:
            if sid == system.id:
                continue
            target = self.systems[sid]
            pool = target.ships if target.owner_id == empire_id else 0.0
            route = self._safe_route(system.id, sid, empire_id)
            if route is None:
                continue
            hops = len(route) - 1
            score = config.GATHER_HOP_WEIGHT * hops + config.GATHER_SHIP_WEIGHT * pool
            if best_score is None or score < best_score:
                best_score = score
                best_sid = sid
                best_route = route
        if best_sid is None:
            return
        if self._launch_exact(system.id, best_sid, amount, best_route):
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
        return any(f.is_missile and f.target_id == system_id for f in self.fleets)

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

    def _launch_nuclear(self, source_id: int, target_id: int, ignore_cooldown: bool = False) -> bool:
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
        if not self.nuclear_target_allowed(source.owner_id, target):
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

    def nuclear_target_score(self, empire_id, target, fleet_grid=None):
        if not self.diplomacy.hostile(empire_id, target.owner_id):
            return None
        radius = config.NUCLEAR_EFFECT_RADIUS
        benefit = cost = 0.0
        hostile = self.diplomacy.hostile
        for node in self._nearby_systems(target.pos, radius):
            if node.owner_id is None or node.pos.distance_to(target.pos) >= radius:
                continue
            value = node.ships + node.production * config.NUCLEAR_PRODUCTION_DAMAGE * config.NUCLEAR_PRODUCTION_TARGET_WEIGHT
            if node.owner_id == empire_id:
                cost += value
            elif hostile(empire_id, node.owner_id):
                benefit += value
            else:
                return None
        if config.NUCLEAR_KILLS_FLEETS:
            fleets = self.fleets if fleet_grid is None else self._nearby_fleets(target.pos, radius, fleet_grid)
            for fleet in fleets:
                if fleet.is_missile or fleet.wormhole_duration or fleet.position.distance_to(target.pos) >= radius:
                    continue
                if fleet.owner_id == empire_id:
                    cost += fleet.ships
                elif hostile(empire_id, fleet.owner_id):
                    benefit += fleet.ships
                else:
                    return None
        for ship in self.command.ships.values():
            if ship.wormhole_duration or ship.position.distance_to(target.pos) > radius:
                continue
            if not hostile(empire_id, ship.owner_id):
                return None
            benefit += config.NUCLEAR_COMMAND_TARGET_VALUE + self.empires[ship.owner_id].escorts * config.NUCLEAR_ESCORT_TARGET_WEIGHT
        cost *= config.NUCLEAR_SELF_DAMAGE_WEIGHT
        if benefit <= cost * config.NUCLEAR_MIN_BENEFIT_RATIO or benefit <= 0.0:
            return None
        return benefit - cost

    def nuclear_target_allowed(self, empire_id, target):
        return self.nuclear_target_score(empire_id, target) is not None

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
        if source_id == target_id:
            return (source_id,)
        if source_id not in self.neighbors or target_id not in self.neighbors:
            return None
        temporary = temporary and self.wormholes.graph is not None
        graph = self.travel_neighbors if temporary else self.neighbors
        cache_key = (source_id, target_id, temporary)
        if cache_key in self.path_cache:
            return self.path_cache[cache_key]
        if len(self.path_cache) >= config.PATH_CACHE_LIMIT:
            self.path_cache.clear()
        queue = deque([source_id])
        previous: dict[int, Optional[int]] = {source_id: None}
        while queue:
            current = queue.popleft()
            for neighbor in graph[current]:
                if neighbor in previous:
                    continue
                previous[neighbor] = current
                if neighbor == target_id:
                    path = [target_id]
                    cursor = target_id
                    while previous[cursor] is not None:
                        cursor = previous[cursor]
                        path.append(cursor)
                    path.reverse()
                    result = tuple(path)
                    self.path_cache[cache_key] = result
                    return result
                queue.append(neighbor)
        self.path_cache[cache_key] = None
        return None

    def _refresh_owner_version(self) -> None:
        snapshot = [system.owner_id for system in self.systems]
        if snapshot != self._owner_snapshot:
            self._owner_snapshot = snapshot
            self._owner_version += 1

    def _cached_route(self, kind, source_id, target_id, empire_id, temporary, compute):
        token = (self._owner_version, self.wormholes.revision, self.diplomacy.version if kind else 0)
        entry = self._route_caches[kind]
        if token != entry[0] or len(entry[1]) > 60000:
            entry[0] = token
            entry[1] = {}
        cache = entry[1]
        key = (source_id, target_id, empire_id, temporary)
        if key in cache:
            return cache[key]
        result = cache[key] = compute()
        return result

    def _passable_for(self, empire_id: int):
        if self._passable_version != self._owner_version:
            self._passable_cache = {}
            self._passable_version = self._owner_version
        passable = self._passable_cache.get(empire_id)
        if passable is None:
            passable = self._passable_cache[empire_id] = [system.owner_id is None or system.owner_id == empire_id for system in self.systems]
        return passable

    def _safe_route(self, source_id: int, target_id: int, empire_id: int, temporary: bool = True) -> Optional[tuple[int, ...]]:
        return self._cached_route(0, source_id, target_id, empire_id, temporary, lambda: self._safe_route_search(source_id, target_id, empire_id, temporary))

    def _safe_route_search(self, source_id: int, target_id: int, empire_id: int, temporary: bool) -> Optional[tuple[int, ...]]:
        if source_id == target_id:
            return (source_id,)
        if source_id not in self.neighbors or target_id not in self.neighbors:
            return None
        graph = self.travel_neighbors if temporary else self.neighbors
        passable = self._passable_for(empire_id)
        queue = deque([source_id])
        previous: dict[int, Optional[int]] = {source_id: None}
        visited: set[int] = {source_id}
        while queue:
            current = queue.popleft()
            for neighbor in graph[current]:
                if neighbor in visited:
                    continue
                if neighbor != target_id and not passable[neighbor]:
                    continue
                visited.add(neighbor)
                previous[neighbor] = current
                if neighbor == target_id:
                    path = [target_id]
                    cursor = target_id
                    while previous[cursor] is not None:
                        cursor = previous[cursor]
                        path.append(cursor)
                    path.reverse()
                    return tuple(path)
                queue.append(neighbor)
        return None

    def diplomatic_route(self, source_id, target_id, empire_id, temporary=True):
        return self._cached_route(1, source_id, target_id, empire_id, temporary, lambda: self._diplomatic_route_search(source_id, target_id, empire_id, temporary))

    def _diplomatic_route_search(self, source_id, target_id, empire_id, temporary):
        from collections import deque
        if source_id == target_id:
            return (source_id,)
        graph = self.travel_neighbors if temporary else self.neighbors
        direct = self.shortest_path(source_id, target_id, temporary=temporary)
        if direct is not None and self.diplomacy.route_allowed(empire_id, direct):
            return direct
        if self.systems[target_id].owner_id not in (None, empire_id) and not self.diplomacy.hostile(empire_id, self.systems[target_id].owner_id):
            return None
        previous = {source_id: None}
        queue = deque([source_id])
        while queue:
            current = queue.popleft()
            for neighbor in graph.get(current, ()):
                if neighbor in previous:
                    continue
                owner = self.systems[neighbor].owner_id
                if owner not in (None, empire_id) and not self.diplomacy.hostile(empire_id, owner):
                    continue
                previous[neighbor] = current
                if neighbor == target_id:
                    path = [neighbor]
                    while previous[path[-1]] is not None:
                        path.append(previous[path[-1]])
                    return tuple(reversed(path))
                queue.append(neighbor)
        return None

    def nearest_diplomatic_sources(self, target_id, empire_id, sources, limit, temporary=True):
        graph = self.travel_neighbors if temporary else self.neighbors
        owner = self.systems[target_id].owner_id
        if limit <= 0 or owner not in (None, empire_id) and not self.diplomacy.hostile(empire_id, owner):
            return []
        allowed = self.diplomacy.allowed_row(empire_id)
        remaining = set(sources)
        remaining.discard(target_id)
        if not remaining:
            return []
        visited = {target_id}
        frontier = [target_id]
        result = []
        while frontier:
            next_frontier = []
            found = []
            for current in frontier:
                for neighbor in graph[current]:
                    if neighbor in visited or self.systems[neighbor].owner_id not in allowed:
                        continue
                    visited.add(neighbor)
                    next_frontier.append(neighbor)
                    if neighbor in remaining:
                        found.append(neighbor)
            result.extend(sorted(found))
            if len(result) >= limit:
                break
            remaining.difference_update(found)
            if not remaining:
                break
            frontier = next_frontier
        return result[:limit]

    def retreat_route(self, source_id, target_id, empire_id, temporary=True):
        graph = self.travel_neighbors if temporary else self.neighbors
        route = self.diplomatic_route(source_id, target_id, empire_id, temporary=temporary)
        if route is not None and (len(route) > 1 or self.systems[source_id].owner_id == empire_id or self.diplomacy.can_target(empire_id, self.systems[source_id].owner_id)):
            return route
        if self.systems[source_id].owner_id == empire_id:
            return (source_id,)
        from collections import deque
        previous = {source_id: None}
        queue = deque([source_id])
        fallback = None
        while queue:
            current = queue.popleft()
            owner = self.systems[current].owner_id
            if owner == empire_id:
                path = [current]
                while previous[path[-1]] is not None:
                    path.append(previous[path[-1]])
                return tuple(reversed(path))
            if fallback is None and self.diplomacy.can_target(empire_id, owner):
                fallback = current
            for neighbor in graph.get(current, ()):
                if neighbor in previous:
                    continue
                owner = self.systems[neighbor].owner_id
                if owner not in (None, empire_id) and not self.diplomacy.hostile(empire_id, owner):
                    continue
                previous[neighbor] = current
                queue.append(neighbor)
        if fallback is not None:
            path = [fallback]
            while previous[path[-1]] is not None:
                path.append(previous[path[-1]])
            return tuple(reversed(path))
        return None

    def reachable_system_ids(self, source_id: int) -> set[int]:
        if source_id not in self.neighbors:
            return set()
        graph = self.travel_neighbors
        reachable: set[int] = set()
        visited: set[int] = {source_id}
        queue = deque([source_id])
        while queue:
            current = queue.popleft()
            for neighbor in graph[current]:
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                reachable.add(neighbor)
                queue.append(neighbor)
        return reachable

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

    def _snapshot_forces(self) -> tuple[dict[int, float], dict[int, float]]:
        system_counts: dict[int, float] = {}
        for system in self.systems:
            if system.owner_id is not None:
                system_counts[system.owner_id] = system_counts.get(system.owner_id, 0.0) + system.ships
        fleet_counts: dict[int, float] = {}
        for fleet in self.fleets:
            fleet_counts[fleet.owner_id] = fleet_counts.get(fleet.owner_id, 0.0) + fleet.ships
        return system_counts, fleet_counts

    def _resolve_casualties(self, before: tuple[dict[int, float], dict[int, float]]) -> None:
        system_before, fleet_before = before
        system_after, fleet_after = self._snapshot_forces()
        for empire in self.empires:
            prior = system_before.get(empire.id, 0.0) + fleet_before.get(empire.id, 0.0)
            after = system_after.get(empire.id, 0.0) + fleet_after.get(empire.id, 0.0)
            lost = prior - after
            if lost > 0.0:
                self._record_casualties(empire.id, lost)

    def _resolve_captures(self) -> None:
        for system in self.systems:
            previous = self._prev_owners.get(system.id, system.owner_id)
            if system.owner_id is None or system.owner_id == previous:
                continue
            self.command.on_system_captured(system, previous)
            empire = self.empires[system.owner_id]
            empire.happiness = min(config.HAPPINESS_MAX, empire.happiness + config.EXPANSION_INSTABILITY)
            self._claim_depots(system, system.owner_id, manual=system.id in self._manual_depot_captures)
        self._manual_depot_captures.clear()
        self._prev_owners = {system.id: system.owner_id for system in self.systems}

    def route_exists(self, route):
        graph = self.travel_neighbors
        return all(b in graph.get(a, ()) for a, b in zip(route, route[1:]))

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

    def _update_fleets(self, dt: float) -> None:
        arrived: list[Fleet] = []
        detonations: list[Fleet] = []
        surviving_fleets: list[Fleet] = []
        active_wormholes = self.wormholes.active
        temporary_enabled = self.wormholes.settings is not None or bool(self.wormholes.active)
        graph = self.travel_neighbors
        for fleet in self.fleets:
            if not fleet.is_missile and fleet.ships <= config.COMBAT_MIN_SHIPS:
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

    def _build_fleet_grid(self) -> dict[tuple[int, int], list[Fleet]]:
        cell_size = self.grid_cell_size
        fleet_grid: dict[tuple[int, int], list[Fleet]] = {}
        for fleet in self.fleets:
            if fleet.wormhole_duration:
                continue
            key = (int(fleet.position.x // cell_size), int(fleet.position.y // cell_size))
            bucket = fleet_grid.get(key)
            if bucket is None:
                fleet_grid[key] = [fleet]
            else:
                bucket.append(fleet)
        return fleet_grid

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

    def _nearby_fleets(
        self,
        pos: pygame.Vector2,
        radius: float,
        fleet_grid: dict[tuple[int, int], list[Fleet]],
        allowed_owners=None,
    ) -> list[Fleet]:
        cell_size = self.grid_cell_size
        col_min = int((pos.x - radius) // cell_size)
        col_max = int((pos.x + radius) // cell_size)
        row_min = int((pos.y - radius) // cell_size)
        row_max = int((pos.y + radius) // cell_size)
        result: list[Fleet] = []
        sqrt = math.sqrt
        px = pos.x
        py = pos.y
        for bucket in self._grid_buckets(fleet_grid, col_min, col_max, row_min, row_max):
            for fleet in bucket:
                if allowed_owners is None or fleet.owner_id in allowed_owners:
                    fp = fleet.position
                    dx = fp.x - px
                    dy = fp.y - py
                    if sqrt(dx * dx + dy * dy) <= radius:
                        result.append(fleet)
        return result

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

    def _combat_candidate_ids(self):
        systems = self.systems
        if np is None or len(systems) < 64:
            return None
        arrays = self._combat_arrays
        if arrays is None:
            sources = []
            targets = []
            distances = []
            always = np.zeros(len(systems), dtype=bool)
            for system in systems:
                self._nearby_static_combat(system, 0.0)
                candidates = self._static_combat_nearby.get(system.id)
                if candidates is None:
                    always[system.id] = True
                    continue
                for other, distance in candidates:
                    sources.append(system.id)
                    targets.append(other.id)
                    distances.append(distance)
            arrays = self._combat_arrays = (
                np.array(sources, dtype=np.int64),
                np.array(targets, dtype=np.int64),
                np.array(distances, dtype=np.float64),
                always,
            )
        sources, targets, distances, always = arrays
        empire_count = len(self.empires)
        key = (self.diplomacy.version, empire_count)
        if self._hostile_matrix_key != key:
            matrix = np.zeros((empire_count + 1, empire_count + 1), dtype=bool)
            if config.DIPLOMACY_DEFAULT_RELATION < 0.0:
                matrix[:empire_count, :empire_count] = True
                np.fill_diagonal(matrix, False)
            for (first, second), value in self.diplomacy.values.items():
                if 0 <= first < empire_count and 0 <= second < empire_count and first != second:
                    matrix[first, second] = matrix[second, first] = value < 0.0
            self._hostile_matrix = matrix
            self._hostile_matrix_key = key
        owners = np.array([-1 if system.owner_id is None else system.owner_id for system in systems], dtype=np.int64)
        ships = np.array([system.ships for system in systems], dtype=np.float64)
        minimum = config.COMBAT_MIN_SHIPS
        ranges = config.GUN_RANGE_BASE * np.maximum(ships, 1.0) ** config.GUN_RANGE_EXPONENT * (1.0 + 1e-9)
        shooter = (owners >= 0) & (ships > minimum)
        valid = shooter[sources] & (ships[targets] > minimum) & (distances <= ranges[sources])
        valid &= self._hostile_matrix[owners[sources], owners[targets]]
        flags = always | (ranges > config.COMBAT_STATIC_CACHE_RADIUS)
        flags[sources[valid]] = True
        flags &= shooter
        return np.flatnonzero(flags).tolist()

    def _update_standoff_combat(self, dt: float, visual_dt: float):
        shot_allowance = max(0, config.MAX_VISIBLE_SHOTS - len(self.combat_shots))
        self._active_shot_streams.clear()
        hostile_owners = _HostileRows(self.diplomacy)
        slice_counter = 0
        candidate_ids = self._combat_candidate_ids()
        yield
        systems_to_scan = self.systems if candidate_ids is None else [self.systems[i] for i in candidate_ids]
        for system in systems_to_scan:
            slice_counter += 1
            if slice_counter & 31 == 0:
                yield
            if system.owner_id is None or system.ships <= config.COMBAT_MIN_SHIPS:
                continue
            shooter_range = gun_range(system)
            shooter_color = self.empires[system.owner_id].color
            opponents = hostile_owners[system.owner_id]
            if not opponents:
                continue
            for other in self._nearby_static_combat(system, shooter_range, opponents):
                if other.ships <= config.COMBAT_MIN_SHIPS:
                    continue
                self._diplomatic_fire(system, other, system.pos, other.pos, dt, config.SYSTEM_VS_SYSTEM_PER_SHIP, self.rng, True)
                emitted = self._emit_combat_stream_shots(
                    ("system", system.id, other.id),
                    system.pos,
                    other.pos,
                    shooter_color,
                    config.DEFENDER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                shot_allowance -= emitted
                self.active_combat[other.id] = self.active_combat.get(other.id, 0.0) + config.SYSTEM_VS_SYSTEM_PER_SHIP
        fleet_grid = self._build_fleet_grid()
        seen_pairs: set[tuple[int, int]] = set()
        owner_ranges = {}
        combat_grids = {}
        for system in self.systems:
            if system.owner_id is not None and system.ships > config.COMBAT_MIN_SHIPS:
                reach = gun_range(system)
                owner_ranges[system.owner_id] = max(owner_ranges.get(system.owner_id, 0.0), reach)
        for fleet in self.fleets:
            slice_counter += 1
            if slice_counter & 31 == 0:
                yield
            if fleet.is_missile or fleet.wormhole_duration:
                continue
            if fleet.owner_id is None or fleet.ships <= config.COMBAT_MIN_SHIPS:
                continue
            shooter_range = gun_range(fleet)
            shooter_color = self.empires[fleet.owner_id].color
            opponents = hostile_owners[fleet.owner_id]
            if not opponents:
                continue
            grid_key = (fleet.owner_id, opponents)
            grids = combat_grids.get(grid_key)
            if grids is None:
                system_grid = {}
                for key, bucket in self.spatial_grid.items():
                    eligible = [sid for sid in bucket if self.systems[sid].owner_id in opponents]
                    if eligible:
                        system_grid[key] = eligible
                enemy_fleet_grid = {}
                for key, bucket in fleet_grid.items():
                    eligible = [other for other in bucket if other.owner_id in opponents]
                    if eligible:
                        enemy_fleet_grid[key] = eligible
                reach = max((owner_ranges.get(owner, 0.0) for owner in opponents), default=0.0)
                grids = combat_grids[grid_key] = (system_grid, enemy_fleet_grid, reach)
            system_grid, enemy_fleet_grid, longest_system_range = grids
            fleet_position = fleet.position
            for system in self._nearby_systems(fleet_position, longest_system_range, grid=system_grid):
                if system.ships <= config.COMBAT_MIN_SHIPS or fleet.ships <= config.COMBAT_MIN_SHIPS:
                    continue
                if fleet_position.distance_to(system.pos) > gun_range(system):
                    continue
                self._diplomatic_fire(system, fleet, system.pos, fleet_position, dt, config.SYSTEM_VS_SYSTEM_PER_SHIP, self.rng, True)
                emitted = self._emit_combat_stream_shots(
                    ("system-fleet", system.id, fleet.id),
                    system.pos,
                    fleet_position,
                    self.empires[system.owner_id].color,
                    config.DEFENDER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                shot_allowance -= emitted
            if fleet.ships <= config.COMBAT_MIN_SHIPS:
                continue
            for system in self._nearby_systems(fleet.position, shooter_range, grid=system_grid):
                if system.ships <= config.COMBAT_MIN_SHIPS:
                    continue
                self._diplomatic_fire(fleet, system, fleet.position, system.pos, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                emitted = self._emit_combat_stream_shots(
                    ("fleet-system", fleet.id, system.id),
                    fleet.position,
                    system.pos,
                    shooter_color,
                    config.ATTACKER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                shot_allowance -= emitted
                self.active_combat[system.id] = self.active_combat.get(system.id, 0.0) + config.FLEET_VS_FLEET_PER_SHIP * config.DEFENDER_BONUS
            for other in self._nearby_fleets(fleet.position, shooter_range, enemy_fleet_grid):
                if other.is_missile:
                    continue
                if other.ships <= config.COMBAT_MIN_SHIPS:
                    continue
                pair = (fleet.id, other.id) if fleet.id < other.id else (other.id, fleet.id)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                self._diplomatic_fire(fleet, other, fleet.position, other.position, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                emitted = self._emit_combat_stream_shots(
                    ("fleet-fleet", fleet.id, other.id),
                    fleet.position,
                    other.position,
                    shooter_color,
                    config.ATTACKER_SHOTS_PER_SECOND,
                    dt,
                    visual_dt,
                    shot_allowance,
                )
                shot_allowance -= emitted
                if other.position.distance_to(fleet.position) <= gun_range(other):
                    other_color = self.empires[other.owner_id].color
                    self._diplomatic_fire(other, fleet, other.position, fleet.position, dt, config.FLEET_VS_FLEET_PER_SHIP, self.rng)
                    emitted = self._emit_combat_stream_shots(
                        ("fleet-fleet", other.id, fleet.id),
                        other.position,
                        fleet.position,
                        other_color,
                        config.ATTACKER_SHOTS_PER_SECOND,
                        dt,
                        visual_dt,
                        shot_allowance,
                    )
                    shot_allowance -= emitted
        for stream_key in tuple(self._shot_stream_elapsed):
            if stream_key not in self._active_shot_streams:
                del self._shot_stream_elapsed[stream_key]
        self.fleets = [f for f in self.fleets if f.is_missile or f.ships > config.COMBAT_MIN_SHIPS]
        if len(self.combat_shots) > config.MAX_VISIBLE_SHOTS:
            self.combat_shots = self.combat_shots[-config.MAX_VISIBLE_SHOTS:]

    def _update_happiness(self, dt: float) -> None:
        decay = math.exp(-dt / config.CASUALTY_WINDOW)
        for empire in self.empires:
            if not empire.alive:
                continue
            self._casualty_accum[empire.id] = self._casualty_accum.get(empire.id, 0.0) * decay
        for empire in self.empires:
            if not empire.alive:
                continue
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
        for empire in list(self.empires):
            if not empire.alive:
                continue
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
        rebel_empires = [e for e in self.empires if e.is_rebel and e.alive]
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

    @staticmethod
    def _color_to_lab(color: tuple[int, int, int]) -> tuple[float, float, float]:
        channels = []
        for value in color:
            channel = value / 255.0
            channels.append(
                ((channel + 0.055) / 1.055) ** 2.4
                if channel > 0.04045
                else channel / 12.92
            )
        red, green, blue = channels
        x = (red * 0.4124564 + green * 0.3575761 + blue * 0.1804375) / 0.95047
        y = red * 0.2126729 + green * 0.7151522 + blue * 0.0721750
        z = (red * 0.0193339 + green * 0.1191920 + blue * 0.9503041) / 1.08883

        def transform(value: float) -> float:
            return value ** (1.0 / 3.0) if value > 0.0088564517 else 7.787037 * value + 16.0 / 116.0

        fx, fy, fz = transform(x), transform(y), transform(z)
        return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)

    def _color_distance(self, first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
        return math.dist(self._color_to_lab(first), self._color_to_lab(second))

    def _pick_rebel_color(self) -> tuple[int, int, int]:
        active_ids = {system.owner_id for system in self.systems if system.owner_id is not None}
        active_ids.update(fleet.owner_id for fleet in self.fleets)
        active_ids.update(self.command.ships)
        taken = [empire.color for empire in self.empires if empire.id in active_ids]
        taken.append(config.NEUTRAL_COLOR)
        taken_lab = [self._color_to_lab(color) for color in taken]

        candidates = list(config.REBEL_COLORS)
        hue_offset = self.visual_rng.uniform(0.0, 5.0)
        saturation_levels = (0.72, 0.86, 1.0)
        brightness_levels = (0.58, 0.72, 0.86, 1.0)
        for hue_step in range(72):
            hue = ((hue_step * 5.0 + hue_offset) % 360.0) / 360.0
            for saturation in saturation_levels:
                for brightness in brightness_levels:
                    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, brightness)
                    candidates.append((round(red * 255), round(green * 255), round(blue * 255)))

        best_color = candidates[0]
        best_distance = -1.0
        for color in candidates:
            color_lab = self._color_to_lab(color)
            distance = min(math.dist(color_lab, reference_lab) for reference_lab in taken_lab)
            if distance > best_distance:
                best_color = color
                best_distance = distance

        return best_color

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

        rebel_empires = [e for e in self.empires if e.is_rebel and e.alive]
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
        owners: set[int] = set()
        tracker = self.achievements if achievement_step else None
        systems = self.systems
        fleets = self.fleets
        if tracker is not None and tracker.track_military:
            player = tracker.player
            ships = self.empires[player].escorts
            threshold = config.ACHIEVEMENT_LOW_SHIPS
            systems = iter(systems)
            fleets = iter(fleets)
            if ships <= threshold:
                for system in systems:
                    owner = system.owner_id
                    if owner is not None:
                        owners.add(owner)
                        if owner == player:
                            ships += system.ships
                            if ships > threshold:
                                break
            if ships <= threshold:
                for fleet in fleets:
                    owners.add(fleet.owner_id)
                    if fleet.owner_id == player and not fleet.is_missile:
                        ships += fleet.ships
                        if ships > threshold:
                            break
            tracker.observe_military(ships)
        for system in systems:
            if system.owner_id is not None:
                owners.add(system.owner_id)
        for fleet in fleets:
            owners.add(fleet.owner_id)
        owners.update(self.command.ships)
        for empire in self.empires:
            empire.alive = empire.id in owners
        if tracker is not None and achievement_final:
            tracker.finish_step(owners)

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

    def ownership_groups(self):
        groups = {}
        for system in self.systems:
            if system.owner_id is not None:
                groups.setdefault(system.owner_id, []).append(system)
        return groups

    def owned_systems(self, empire_id: int) -> list[StarSystem]:
        if self._ai_owned is not None:
            return list(self._ai_owned.get(empire_id, ()))
        return [system for system in self.systems if system.owner_id == empire_id]

    def empire_system_count(self, empire_id: int) -> int:
        if self._ai_owned is not None:
            return len(self._ai_owned.get(empire_id, ()))
        return sum(1 for system in self.systems if system.owner_id == empire_id)

    def empire_ship_count(self, empire_id: int) -> float:
        if self._ship_count_cache is None:
            counts: dict[int, float] = {}
            for system in self.systems:
                if system.owner_id is not None:
                    counts[system.owner_id] = counts.get(system.owner_id, 0.0) + system.ships
            for fleet in self.fleets:
                counts[fleet.owner_id] = counts.get(fleet.owner_id, 0.0) + fleet.ships
            self._ship_count_cache = counts
        return self._ship_count_cache.get(empire_id, 0.0)

    def empire_strength(self, empire_id: int) -> float:
        planets = self.empire_system_count(empire_id)
        if planets <= 0:
            return 0.0
        ships = self.empire_ship_count(empire_id)
        return (ships+1) * planets

    def living_empires(self) -> list[Empire]:
        return [empire for empire in self.empires if empire.alive]

    def winner(self) -> Optional[Empire]:
        living = self.living_empires()
        if len(living) == 1:
            return living[0]
        return None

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
        self._static_combat_nearby.clear()
        self._combat_arrays = None
        cell_size = self.grid_cell_size
        for system in self.systems:
            key = (int(system.pos.x // cell_size), int(system.pos.y // cell_size))
            if key not in self.spatial_grid:
                self.spatial_grid[key] = []
            self.spatial_grid[key].append(system.id)

    def _nearby_static_combat(self, system, radius, allowed_owners=None):
        cache_radius = config.COMBAT_STATIC_CACHE_RADIUS
        if radius > cache_radius:
            return self._nearby_systems(system.pos, radius, allowed_owners)
        if system.id not in self._static_combat_nearby:
            nearby = self._nearby_systems(system.pos, cache_radius)
            self._static_combat_nearby[system.id] = ([(other, other.pos.distance_to(system.pos)) for other in nearby]
                if len(nearby) <= config.COMBAT_STATIC_CACHE_MAX_NEIGHBORS else None)
        candidates = self._static_combat_nearby[system.id]
        if candidates is None:
            return self._nearby_systems(system.pos, radius, allowed_owners)
        return [other for other, distance in candidates if distance <= radius and (allowed_owners is None or other.owner_id in allowed_owners)]

    def _nearby_systems(self, pos: pygame.Vector2, radius: float, allowed_owners=None, grid=None) -> list[StarSystem]:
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
        if grid is None:
            grid = self.spatial_grid
        for bucket in self._grid_buckets(grid, col_min, col_max, row_min, row_max):
            for sid in bucket:
                system = systems[sid]
                if allowed_owners is None or system.owner_id in allowed_owners:
                    sp = system.pos
                    dx = sp.x - px
                    dy = sp.y - py
                    if sqrt(dx * dx + dy * dy) <= radius:
                        result.append(system)
        return result