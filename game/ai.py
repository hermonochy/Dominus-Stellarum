import random
from typing import List, Tuple

from . import config
from .fallibility import Fallibility
from .galaxy import Galaxy
from .models import StarSystem
from .personality import Preferences, clamp
from .planner import Planner

class AIController:
    def __init__(self, galaxy: Galaxy):
        self.galaxy = galaxy
        self.rng = random.Random()
        self.think_timer = 0.0
        self.attack_cooldowns: dict[tuple[int, int], float] = {}
        self.blitz_target: dict[int, int | None] = {}
        self.breakthrough_focus: dict[int, int | None] = {}
        self.breakthrough_timer: dict[int, float] = {}
        self.massing_focus: dict[int, int | None] = {}
        self.massing_stage_point: dict[int, int | None] = {}
        self.massing_timer: dict[int, float] = {}
        self.nuclear_lockouts: dict[int, float] = {}
        self.dominance_detected: dict[tuple[int, int], float] = {}
        self.spite_detectors: dict[tuple[int, int], float] = {}
        self.stalled_since: dict[int, float] = {}
        self._turn_threats = None
        self._turn_preferences = None
        self.level_override: dict[int, int] = {}
        self.planner = Planner(self)
        self.fallibility = Fallibility(self)
        self.held_since: dict[int, tuple[int | None, float, bool]] = {}

    def level(self, empire_id):
        return self.level_override.get(empire_id, config.AI_STRATEGIC_LEVEL)

    def update(self, dt: float) -> None:
        for _ in self.update_iter(dt):
            pass

    def update_iter(self, dt: float):
        self.galaxy.alliances.update()
        self.think_timer += dt
        for pair in list(self.attack_cooldowns):
            self.attack_cooldowns[pair] -= dt
            if self.attack_cooldowns[pair] <= 0.0:
                del self.attack_cooldowns[pair]

        for empire_id in list(self.breakthrough_timer.keys()):
            self.breakthrough_timer[empire_id] -= dt
            if self.breakthrough_timer[empire_id] <= 0.0:
                self.breakthrough_focus[empire_id] = None
                del self.breakthrough_timer[empire_id]

        for empire_id in list(self.massing_timer.keys()):
            self.massing_timer[empire_id] -= dt
            if self.massing_timer[empire_id] <= 0.0:
                self.massing_focus[empire_id] = None
                self.massing_stage_point[empire_id] = None
                del self.massing_timer[empire_id]

        for empire_id in list(self.nuclear_lockouts.keys()):
            self.nuclear_lockouts[empire_id] -= dt
            if self.nuclear_lockouts[empire_id] <= 0.0:
                del self.nuclear_lockouts[empire_id]

        for timers in (self.dominance_detected, self.spite_detectors):
            for pair in list(timers):
                if any(not self.galaxy.empires[eid].alive for eid in pair) or not self.galaxy.diplomacy.hostile(*pair):
                    del timers[pair]
                else:
                    timers[pair] = max(0.0, timers[pair] - dt)

        if self.think_timer < config.AI_THINK_INTERVAL:
            return
        self.think_timer -= config.AI_THINK_INTERVAL

        self.galaxy._ai_owned = self.galaxy.ownership_groups()
        if config.AI_FALLIBILITY > 0.0 or self.fallibility.override:
            self._track_ownership()
        self.planner.begin_round()
        try:
            for empire in self.galaxy.empires:
                if not empire.alive or not self.galaxy.command.can_order(empire.id):
                    continue
                if empire.is_player and not self.galaxy.autopilot:
                    continue
                self._turn_threats = {}
                self._turn_preferences = (empire.id, Preferences(empire))
                yield from self._think_for_empire(empire.id)
                yield
        finally:
            self.planner.end_round()
            self.galaxy._ai_owned = None
            self._turn_threats = None
            self._turn_preferences = None

    def _track_ownership(self):
        now = self.galaxy.sim_time
        held = self.held_since
        settled = now - config.FALLIBLE_CONQUEST_REST
        for system in self.galaxy.systems:
            entry = held.get(system.id)
            if entry is None:
                held[system.id] = (system.owner_id, settled, False)
            elif entry[0] != system.owner_id:
                held[system.id] = (system.owner_id, now, entry[0] is not None and system.owner_id is not None)

    def _resting(self, empire_id, system):
        if self.fallibility.scale(empire_id) <= 0.0:
            return False
        entry = self.held_since.get(system.id)
        return entry is not None and entry[2] and self.galaxy.sim_time - entry[1] < config.FALLIBLE_CONQUEST_REST * self.fallibility.scale(empire_id)

    def preferences(self, empire_id):
        if self._turn_preferences is not None and self._turn_preferences[0] == empire_id:
            return self._turn_preferences[1]
        return Preferences(self.galaxy.empires[empire_id])

    def _incoming_threats(self, empire_id):
        key = None
        if self._turn_threats is not None:
            key = (empire_id, self.galaxy.diplomacy.hostile_row(empire_id))
            if key in self._turn_threats:
                return self._turn_threats[key]
        threats = self.galaxy.wormholes.endpoint_threats(empire_id)
        hostile_row = self.galaxy.diplomacy.hostile_row(empire_id)
        systems = self.galaxy.systems
        for fleet in self.galaxy.fleets:
            if fleet.owner_id in hostile_row and not fleet.is_missile:
                if systems[fleet.target_id].owner_id == empire_id:
                    threats[fleet.target_id] = threats.get(fleet.target_id, 0.0) + fleet.ships
                if fleet.wormhole_duration and fleet.route_index < len(fleet.route):
                    exit_id = fleet.route[fleet.route_index]
                    if exit_id != fleet.target_id and self.galaxy.systems[exit_id].owner_id == empire_id:
                        threats[exit_id] = threats.get(exit_id, 0.0) + fleet.ships
        if key is not None:
            self._turn_threats[key] = threats
        return threats

    def _local_reserve(self, system, preferences, threat=0.0):
        systems = self.galaxy.systems
        row = self.galaxy.diplomacy.hostile_row(system.owner_id) if system.owner_id is not None else ()
        hostile = max((systems[nid].ships for nid in self.galaxy.neighbors[system.id]
                       if systems[nid].owner_id in row), default=0.0)
        base = min(config.AI_FRONT_LINE_RESERVE, system.ships * config.PERSONALITY_BORDER_RESERVE_FRACTION) if hostile > 0 else config.AI_RESERVE_SHIPS
        return max(preferences.reserve(base), min(system.ships, threat * preferences.factor("defense")), min(system.ships * config.PERSONALITY_MAX_BORDER_RESERVE_FRACTION, hostile * config.PERSONALITY_HOSTILE_RESERVE_FRACTION * preferences.factor("defense")))

    def _attack_amount(self, system, preferences, base, threat=0.0):
        return max(0, int(min(system.ships * preferences.commitment(base), system.ships - self._local_reserve(system, preferences, threat))))

    def _nuclear_danger(self, system, empire_id):
        return any(fleet.is_missile and self.galaxy.diplomacy.hostile(empire_id, fleet.owner_id)
                   and system.pos.distance_to(self.galaxy.systems[fleet.target_id].pos) <= config.NUCLEAR_EFFECT_RADIUS
                   for fleet in self.galaxy.fleets)

    def _rank_nuclear_targets(self, targets: list[StarSystem], empire_id: int) -> list[StarSystem]:
        fleet_grid = self.galaxy._build_fleet_grid()
        scored = []
        for system in targets:
            score = self.galaxy.nuclear_target_score(empire_id, system, fleet_grid)
            if score is not None:
                scored.append((score, system))
        return [system for _, system in sorted(scored, key=lambda entry: entry[0], reverse=True)]

    def _consider_nuclear_launch(self, empire_id: int) -> None:
        empire = self.galaxy.empires[empire_id]
        if not config.NUCLEAR_ENABLED or empire.missiles_remaining <= 0:
            return
        if self.nuclear_lockouts.get(empire_id, 0.0) > 0.0:
            return
        if self.galaxy.nuclear_cooldown > 0.0:
            return

        powers = sorted(
            (
                (self.galaxy.empire_ship_count(other.id), other.id, other.is_player)
                for other in self.galaxy.empires
                if other.alive
            ),
            reverse=True,
        )
        if len(powers) < 2:
            return

        shared = self.galaxy.alliances.enemy_for(empire_id)
        top_power, top_id, top_is_player = next((entry for entry in powers if entry[1] == shared), powers[0])
        if not self.galaxy.diplomacy.hostile(empire_id, top_id):
            for key in list(self.dominance_detected):
                if key[0] == empire_id:
                    del self.dominance_detected[key]
            return
        if shared is not None:
            partners = set(self.galaxy.alliances.partners_for(empire_id)) | {empire_id}
            second_power = max((entry[0] for entry in powers if entry[1] in partners), default=0.0)
        else:
            second_power = powers[1][0]

        pairwise_ratio = top_power / max(1.0, second_power)
        absolute_gap = top_power - second_power

        dominant = (
            pairwise_ratio >= config.NUCLEAR_DOMINANCE_RATIO
            and absolute_gap >= config.NUCLEAR_DOMINANCE_ABS_GAP
        )

        preferences = self.preferences(empire_id)
        pair = (empire_id, top_id)
        for key in list(self.dominance_detected):
            if key[0] == empire_id and (key != pair or not dominant):
                del self.dominance_detected[key]
        if not dominant:
            return
        remaining = self.dominance_detected.setdefault(pair, config.NUCLEAR_DELIBERATION_TIME * preferences.factor("nuclear_deliberation"))

        if remaining <= 0.0:
            if self.rng.random() >= preferences.nuclear_chance():
                return

            targets = [
                system for system in self.galaxy.systems
                if system.owner_id == top_id
                and system.id not in self.galaxy.nuked_grace
            ]

            if not targets:
                targets = [
                    system for system in self.galaxy.systems
                    if system.owner_id == top_id
                ]

            if not targets:
                return

            ranked = self._rank_nuclear_targets(targets, empire_id)
            if not ranked:
                return
            target_system = ranked[0]

            capital_id = self.galaxy.command.capital(empire_id)
            if capital_id is None:
                return

            if self.galaxy._launch_nuclear(capital_id, target_system.id):
                self.nuclear_lockouts[empire_id] = config.NUCLEAR_LAUNCH_LOCKOUT
                self.dominance_detected.pop(pair, None)

    def _consider_spite_launch(self, empire_id: int) -> None:
        empire = self.galaxy.empires[empire_id]
        if not config.NUCLEAR_ENABLED or empire.missiles_remaining <= 0:
            return
        if self.nuclear_lockouts.get(empire_id, 0.0) > 0.0:
            return
        if self.galaxy.nuclear_cooldown > 0.0:
            return

        systems_owned = self.galaxy.empire_system_count(empire_id)
        if systems_owned > config.NUCLEAR_SPITE_SYSTEM_THRESHOLD:
            for key in list(self.spite_detectors):
                if key[0] == empire_id:
                    del self.spite_detectors[key]
            return

        adjacent = set(self._adjacent_enemy_empires(empire_id))
        adjacent.update(fleet.owner_id for fleet in self.galaxy.fleets
                        if not fleet.is_missile and self.galaxy.diplomacy.hostile(empire_id, fleet.owner_id)
                        and self.galaxy.systems[fleet.target_id].owner_id == empire_id)
        own_power = self.galaxy.empire_ship_count(empire_id)
        powers = sorted(
            ((self.galaxy.empire_ship_count(eid), eid) for eid in adjacent
             if self.galaxy.empires[eid].alive and self.galaxy.empire_ship_count(eid) >= max(1.0, own_power) * config.PERSONALITY_LAST_STAND_POWER_RATIO),
            reverse=True,
        )
        if not powers:
            for key in list(self.spite_detectors):
                if key[0] == empire_id:
                    del self.spite_detectors[key]
            return

        shared = self.galaxy.alliances.enemy_for(empire_id)
        target_power, target_id = next((entry for entry in powers if entry[1] == shared), powers[0])

        preferences = self.preferences(empire_id)
        pair = (empire_id, target_id)
        for key in list(self.spite_detectors):
            if key[0] == empire_id and key != pair:
                del self.spite_detectors[key]
        remaining = self.spite_detectors.setdefault(pair, config.NUCLEAR_DELIBERATION_TIME * 0.5 * preferences.factor("nuclear_deliberation"))
        if remaining > 0 or self.rng.random() >= preferences.nuclear_chance():
            return

        targets = [
            system for system in self.galaxy.systems
            if system.owner_id == target_id
            and system.id not in self.galaxy.nuked_grace
        ]
        if not targets:
            targets = [
                system for system in self.galaxy.systems
                if system.owner_id == target_id
            ]
        if not targets:
            return

        capital_id = self.galaxy.command.capital(empire_id)
        if capital_id is None:
            return

        ranked = self._rank_nuclear_targets(targets, empire_id)
        num_missiles = empire.missiles_remaining

        launched = 0
        used_targets: list[StarSystem] = []

        for target in ranked:
            if launched >= num_missiles:
                break
            if any(target.pos.distance_to(other.pos) < config.NUCLEAR_EFFECT_RADIUS for other in used_targets):
                continue

            if self.galaxy._launch_nuclear(capital_id, target.id, ignore_cooldown=True):
                launched += 1
                used_targets.append(target)

        if launched:
            self.nuclear_lockouts[empire_id] = config.NUCLEAR_LAUNCH_LOCKOUT
            self.spite_detectors.pop(pair, None)

    def _adjacent_enemy_empires(self, empire_id: int) -> dict[int, float]:
        border_ids: set[int] = set()
        for system in self.galaxy.owned_systems(empire_id):
            for nid in self.galaxy.neighbors[system.id]:
                owner = self.galaxy.systems[nid].owner_id
                if not self.galaxy.diplomacy.hostile(empire_id, owner):
                    continue
                border_ids.add(owner)
        return {eid: self.galaxy.empire_ship_count(eid) for eid in border_ids}

    def _identify_front_lines(self, empire_id: int) -> set[int]:
        frontier: set[int] = set()
        for system in self.galaxy.owned_systems(empire_id):
            for nid in self.galaxy.neighbors[system.id]:
                if self.galaxy.diplomacy.can_target(empire_id, self.galaxy.systems[nid].owner_id):
                    frontier.add(system.id)
                    break
        return frontier

    def _count_total_surplus(self, empire_id: int, front_lines: set[int]) -> float:
        surplus = 0.0
        for system in self.galaxy.owned_systems(empire_id):
            if system.id in front_lines:
                continue
            excess = system.ships - config.AI_REAR_GUARD_MAX
            if excess > 0:
                surplus += excess
        return surplus

    def _find_best_breakthrough_target(self, empire_id: int, front_lines: set[int]) -> int | None:
        enemy_strength_by_neighbor: dict[int, float] = {}
        for fid in front_lines:
            for nid in self.galaxy.neighbors[fid]:
                neighbor = self.galaxy.systems[nid]
                if self.galaxy.diplomacy.hostile(empire_id, neighbor.owner_id):
                    enemy_strength_by_neighbor[neighbor.id] = enemy_strength_by_neighbor.get(neighbor.id, 0.0) + neighbor.ships

        if not enemy_strength_by_neighbor:
            return None

        shared = self.galaxy.alliances.enemy_for(empire_id)
        preferred = {sid: strength for sid, strength in enemy_strength_by_neighbor.items() if self.galaxy.systems[sid].owner_id == shared}
        if preferred:
            enemy_strength_by_neighbor = preferred
        weakest_enemy = min(enemy_strength_by_neighbor.values())
        candidates = [sid for sid, strength in enemy_strength_by_neighbor.items() if strength <= weakest_enemy * 1.5]

        if not candidates:
            return None

        return min(candidates)

    def _try_initiate_massing_campaign(self, empire_id: int, front_lines: set[int]) -> bool:
        preferences = self.preferences(empire_id)
        total_ships = self.galaxy.empire_ship_count(empire_id)
        front_reserves = sum(
            self.galaxy.systems[fid].ships
            for fid in front_lines
            if self.galaxy.systems[fid].owner_id == empire_id
        )

        minimum = config.AI_MASSING_MIN_SURPLUS * preferences.factor("massing_surplus")
        surplus = total_ships - front_reserves - minimum
        if surplus < minimum:
            return False

        if self._count_adjacent_enemies(empire_id) < 1:
            return False

        stage_candidate = self._find_best_staging_point(empire_id, front_lines)
        if stage_candidate is None:
            return False

        target_empire = self._find_primary_massing_target(empire_id)
        if target_empire is None:
            return False

        self.massing_focus[empire_id] = target_empire
        self.massing_stage_point[empire_id] = stage_candidate
        self.massing_timer[empire_id] = config.AI_MASSING_FOCUS_DURATION * preferences.factor("massing_readiness")
        return True

    def _count_adjacent_enemies(self, empire_id: int) -> int:
        seen: set[int] = set()
        for system in self.galaxy.owned_systems(empire_id):
            for nid in self.galaxy.neighbors[system.id]:
                owner = self.galaxy.systems[nid].owner_id
                if self.galaxy.diplomacy.hostile(empire_id, owner):
                    seen.add(owner)
        return len(seen)

    def _find_best_staging_point(self, empire_id: int, front_lines: set[int]) -> int | None:
        best: tuple[float, int] | None = None
        shared = self.galaxy.alliances.enemy_for(empire_id)
        preferred = {fid for fid in front_lines if any(self.galaxy.systems[nid].owner_id == shared for nid in self.galaxy.neighbors[fid])} if shared is not None else set()
        for fid in preferred or front_lines:
            system = self.galaxy.systems[fid]
            if system.owner_id != empire_id:
                continue
            friendly_neighbors = sum(
                1
                for nid in self.galaxy.neighbors[fid]
                if self.galaxy.systems[nid].owner_id == empire_id
            )
            score = system.ships + friendly_neighbors * 10.0
            if self._nuclear_danger(system, empire_id):
                continue
            nuclear_neighbors = any(self.galaxy.diplomacy.hostile(empire_id, self.galaxy.systems[nid].owner_id)
                                    and self.galaxy.empires[self.galaxy.systems[nid].owner_id].missiles_remaining > 0 for nid in self.galaxy.neighbors[fid])
            if nuclear_neighbors:
                score *= config.PERSONALITY_NUCLEAR_STAGING_PENALTY
            if best is None or score > best[0]:
                best = (score, fid)
        return best[1] if best is not None else None

    def _find_primary_massing_target(self, empire_id: int) -> int | None:
        adjacent = self._adjacent_enemy_empires(empire_id)
        if not adjacent:
            return None
        shared = self.galaxy.alliances.enemy_for(empire_id)
        preferences = self.preferences(empire_id)
        own = self.galaxy.empire_ship_count(empire_id)
        return shared if shared in adjacent else min(adjacent, key=lambda eid: adjacent[eid] / max(1.0, own) - preferences.opportunity(adjacent[eid], own, self.galaxy.empires[eid].happiness))

    def _maintain_massing_campaign(self, empire_id: int, front_lines: set[int]):
        if empire_id not in self.massing_focus or self.massing_focus[empire_id] is None:
            return
        if not self.galaxy.diplomacy.hostile(empire_id, self.massing_focus.get(empire_id)):
            self.massing_focus[empire_id] = None
            self.massing_stage_point[empire_id] = None
            return
        stage_id = self.massing_stage_point.get(empire_id)
        if stage_id is None:
            return
        stage = self.galaxy.systems[stage_id]
        if stage.owner_id != empire_id:
            self.massing_focus[empire_id] = None
            self.massing_stage_point[empire_id] = None
            return

        preferences = self.preferences(empire_id)
        if self._nuclear_danger(stage, empire_id):
            self.massing_focus[empire_id] = None
            self.massing_stage_point[empire_id] = None
            return
        exposed = self.galaxy.wormholes.endpoint_threats(empire_id)
        routed = 0
        for system in self.galaxy.owned_systems(empire_id):
            if system.id == stage_id:
                continue
            if system.id in self.galaxy.gathering_points:
                continue
            if system.id in front_lines or system.id in exposed:
                continue
            excess = system.ships - preferences.reserve(config.AI_MASSING_STAGE_RETENTION)
            if excess < 1.0:
                continue
            amount = int(excess * min(0.95, config.AI_MASSING_LAUNCH_PERCENT / 100.0 * preferences.factor("concentration")))
            if amount < 1:
                continue
            route = self.galaxy._safe_route(system.id, stage_id, empire_id, temporary=False)
            routed += 1
            if routed & 3 == 0:
                yield 0
            if route is None:
                continue
            self.galaxy._launch_exact(system.id, stage_id, amount, route)

    def _execute_massing_assault(self, empire_id: int) -> None:
        focus_id = self.massing_focus.get(empire_id)
        stage_id = self.massing_stage_point.get(empire_id)
        if focus_id is None or stage_id is None or not self.galaxy.diplomacy.hostile(empire_id, focus_id):
            return

        staging_power = self.galaxy.systems[stage_id].ships
        targets = self.galaxy.owned_systems(focus_id)
        if not targets:
            self.massing_focus[empire_id] = None
            self.massing_stage_point[empire_id] = None
            return

        target_empire_ships = self.galaxy.empire_ship_count(focus_id)
        preferences = self.preferences(empire_id)
        if staging_power < target_empire_ships / config.AI_MASSING_TARGET_RATIO * preferences.factor("massing_readiness"):
            return

        targets.sort(key=lambda system: self.galaxy.systems[stage_id].pos.distance_to(system.pos))
        if self.galaxy.alliances.enemy_for(empire_id) != focus_id:
            targets = targets[:1]
        for target in targets:
            stage = self.galaxy.systems[stage_id]
            amount = self._attack_amount(stage, preferences, 0.95, self._incoming_threats(empire_id).get(stage_id, 0.0))
            route = self.galaxy.diplomatic_route(stage_id, target.id, empire_id, temporary=False)
            if route and amount >= target.ships * preferences.attack_ratio() and self.galaxy._launch_exact(stage_id, target.id, amount, route):
                self.massing_focus[empire_id] = None
                self.massing_stage_point[empire_id] = None
                break

    def _try_wormhole_expansion(self, empire_id, budget):
        director = self.galaxy.wormholes
        if not director.active or budget <= 0:
            return 0
        if not any(self.galaxy.systems[sid].owner_id == empire_id for link in director.active.values() for sid in link.key):
            return 0
        preferences = self.preferences(empire_id)
        threats = self._incoming_threats(empire_id)
        shared = self.galaxy.alliances.enemy_for(empire_id)
        willingness = (preferences.value("aggression") + preferences.value("opportunism") + preferences.value("risk_tolerance")) / 3.0
        inbound = {}
        for fleet in self.galaxy.fleets:
            if not fleet.is_missile:
                key = (fleet.owner_id, fleet.target_id)
                inbound[key] = inbound.get(key, 0.0) + fleet.ships
        candidates = []
        for link in director.active.values():
            remaining = director.planning_window(link)
            if remaining <= config.AI_THINK_INTERVAL:
                continue
            for source_id, target_id in ((link.first, link.second), (link.second, link.first)):
                source, target = self.galaxy.systems[source_id], self.galaxy.systems[target_id]
                if source.owner_id != empire_id or not self.galaxy.diplomacy.can_target(empire_id, target.owner_id):
                    continue
                if self.attack_cooldowns.get((empire_id, target_id), 0.0) > 0.0 or inbound.get((empire_id, target_id), 0.0) > 0.0:
                    continue
                if source.ships < preferences.attack_threshold() * (1.25 - 0.5 * willingness):
                    continue
                amount = self._attack_amount(source, preferences, config.WORMHOLE_AI_COMMITMENT + 0.2 * willingness, threats.get(source_id, 0.0))
                defenders = target.ships * self.fallibility.perceived(empire_id, target) + inbound.get((target.owner_id, target_id), 0.0) * config.PERSONALITY_INBOUND_ENEMY_WEIGHT
                neighbors = [self.galaxy.systems[nid] for nid in self.galaxy.neighbors[target_id]]
                supported = any(node.owner_id == empire_id for node in neighbors)
                hostile_force = sum(node.ships for node in neighbors if self.galaxy.diplomacy.hostile(empire_id, node.owner_id))
                risk = preferences.value("risk_tolerance")
                isolation = 0.0 if supported or link.permanent else config.WORMHOLE_AI_ISOLATION_RATIO * (1.5 - risk)
                if not supported and not link.permanent and remaining < 2.0 * director.travel_time + config.WORMHOLE_AI_RETURN_MARGIN:
                    isolation *= 1.5
                required = max(1.0, defenders * max(1.05, preferences.attack_ratio() * (1.15 - 0.3 * willingness)))
                required += isolation * (preferences.reserve(config.AI_FRONT_LINE_RESERVE) + hostile_force * config.WORMHOLE_AI_NEIGHBOR_THREAT)
                if amount < required:
                    continue
                value = target.production * config.WORMHOLE_AI_PRODUCTION_BONUS + (amount - required) * (0.5 + willingness)
                if target.owner_id is None:
                    value += config.AI_NEUTRAL_PRIORITY_BONUS * (1.0 + preferences.value("expansionism"))
                if shared is not None and target.owner_id == shared:
                    value += config.ALLIANCE_TARGET_BONUS
                candidates.append((value, source_id, target_id, amount))
        launched = 0
        for _, source_id, target_id, amount in sorted(candidates, reverse=True):
            if launched >= min(budget, config.WORMHOLE_AI_MAX_ATTACKS):
                break
            if self.galaxy._launch_exact(source_id, target_id, amount, (source_id, target_id)):
                self.attack_cooldowns[empire_id, target_id] = config.AI_COOLDOWN * preferences.factor("cooldown")
                launched += 1
        return launched

    def _try_expansion(self, empire_id: int, budget: int) -> int:
        expansions = self._try_wormhole_expansion(empire_id, budget)
        preferences = self.preferences(empire_id)
        shared = self.galaxy.alliances.enemy_for(empire_id)
        owned = self.galaxy.owned_systems(empire_id)
        threats = self._incoming_threats(empire_id)
        own_power = self.galaxy.empire_ship_count(empire_id)
        hostile_row = self.galaxy.diplomacy.hostile_row(empire_id)
        systems = self.galaxy.systems
        neighbors = self.galaxy.neighbors
        reinforcements = {}
        for fleet in self.galaxy.fleets:
            if fleet.owner_id in hostile_row and not fleet.is_missile and systems[fleet.target_id].owner_id == fleet.owner_id:
                reinforcements[fleet.target_id] = reinforcements.get(fleet.target_id, 0.0) + fleet.ships
        opportunities = {}
        for enemy_id in hostile_row:
            enemy = self.galaxy.empires[enemy_id]
            opportunities[enemy_id] = preferences.opportunity(self.galaxy.empire_ship_count(enemy_id), own_power, enemy.happiness)
        if shared is not None:
            owned.sort(key=lambda system: not any(self.galaxy.systems[nid].owner_id == shared for nid in self.galaxy.neighbors[system.id]))
        threshold = preferences.attack_threshold()
        ratio = preferences.attack_ratio()
        fall = self.fallibility
        fallible = fall.scale(empire_id) > 0.0
        for system in owned:
            if expansions >= budget:
                break
            if system.ships < threshold:
                continue
            if fallible and self._resting(empire_id, system):
                continue
            targets = [nid for nid in neighbors[system.id] if systems[nid].owner_id is None or systems[nid].owner_id in hostile_row]
            if not targets:
                continue
            amount = self._attack_amount(system, preferences, 0.9, threats.get(system.id, 0.0))
            if fallible and fall.chance(empire_id, config.FALLIBLE_RECKLESS_CHANCE):
                amount = max(amount, int(system.ships * config.FALLIBLE_RECKLESS_COMMIT))
            if amount < 1:
                continue
            candidates = []
            for nid in targets:
                neighbor = systems[nid]
                if fallible and fall.overlooks(empire_id, neighbor):
                    continue
                defending_force = (neighbor.ships + reinforcements.get(nid, 0.0) * config.PERSONALITY_INBOUND_ENEMY_WEIGHT) * fall.perceived(empire_id, neighbor)
                if self.attack_cooldowns.get((empire_id, nid), 0.0) > 0.0 or amount < max(1.0, defending_force * ratio):
                    continue
                bonus = 0.0
                if neighbor.owner_id is None:
                    bonus = config.AI_NEUTRAL_PRIORITY_BONUS + config.PERSONALITY_NEUTRAL_BONUS * preferences.factor("neutral_priority")
                else:
                    bonus = config.PERSONALITY_OPPORTUNITY_BONUS * opportunities.get(neighbor.owner_id, 0.0)
                    bonus += config.PERSONALITY_OPPORTUNITY_BONUS * preferences.value("opportunism") / (1 + neighbor.ships / 20.0)
                    defection = self.galaxy.recent_defections.get((empire_id, nid))
                    if defection and defection[0] == neighbor.owner_id:
                        bonus += preferences.defection_bonus(self.galaxy.sim_time - defection[1])
                if shared is not None and neighbor.owner_id == shared:
                    bonus += config.ALLIANCE_TARGET_BONUS
                score = neighbor.ships - bonus + system.pos.distance_to(neighbor.pos) * 0.1
                candidates.append((score, nid))
            ordered = sorted(candidates)
            if fallible and len(ordered) > 1 and fall.chance(empire_id, config.FALLIBLE_IMPULSE_CHANCE):
                self.rng.shuffle(ordered)
            for _, nid in ordered:
                if self.galaxy._launch_exact(system.id, nid, amount):
                    self.attack_cooldowns[empire_id, nid] = config.AI_COOLDOWN * preferences.factor("cooldown")
                    expansions += 1
                    break
        return expansions

    def _try_defense(self, empire_id: int, front_lines: set[int]) -> None:
        preferences = self.preferences(empire_id)
        threats = self._incoming_threats(empire_id)

        if not threats:
            return

        systems = self.galaxy.systems
        exposed = self.galaxy.wormholes.endpoint_threats(empire_id)
        portal_targets = set(exposed)
        for link in self.galaxy.wormholes.active.values():
            if all(systems[sid].owner_id == empire_id for sid in link.key):
                portal_targets.update(link.key)
        reinforcements = {}
        if portal_targets:
            for fleet in self.galaxy.fleets:
                if not fleet.is_missile and fleet.owner_id == empire_id and fleet.target_id in portal_targets:
                    reinforcements[fleet.target_id] = reinforcements.get(fleet.target_id, 0.0) + fleet.ships
        defenders: list[int] = []
        for system in self.galaxy.owned_systems(empire_id):
            if system.id in front_lines or system.id in exposed:
                continue
            if system.ships - preferences.reserve(config.AI_REAR_GUARD_MAX) < 1.0:
                continue
            defenders.append(system.id)
        if not defenders:
            return

        for target_id, threat in threats.items():
            target = systems[target_id]
            if target.owner_id != empire_id:
                continue
            if self.fallibility.ignores_threat(empire_id, target_id):
                continue
            needed = threat * config.AI_MIN_ATTACK_RATIO * preferences.factor("defense") - target.ships - reinforcements.get(target_id, 0.0)
            if needed <= 0:
                continue
            count = max(1, round(config.AI_MAX_REAR_DISPATCHES * preferences.factor("defense")))
            director = self.galaxy.wormholes
            direct = set()
            for link in director.active.values():
                if target_id in link.key and director.planning_window(link) > config.AI_THINK_INTERVAL:
                    other = link.second if target_id == link.first else link.first
                    if other in defenders and systems[other].owner_id == empire_id:
                        direct.add(other)
            responders = sorted(direct)[:count]
            responders.extend(self.galaxy.nearest_diplomatic_sources(target_id, empire_id, (sid for sid in defenders if sid not in direct), count - len(responders), temporary=False))
            for responder_id in responders:
                responder = systems[responder_id]
                amount = int(min(responder.ships - preferences.reserve(config.AI_REAR_GUARD_MAX), responder.ships * min(0.9, config.AI_REAR_SEND_PERCENT / 100.0 * preferences.factor("defense"))))
                if self.fallibility.scale(empire_id) > 0.0:
                    amount = int(amount * self.fallibility.partial(empire_id))
                if target_id in exposed or direct:
                    amount = min(amount, max(0, int(needed + 0.999)))
                if amount < 1:
                    continue
                route = (responder_id, target_id) if responder_id in direct else self.galaxy.diplomatic_route(responder_id, target_id, empire_id, temporary=False)
                if route is None:
                    continue
                if self.galaxy._launch_exact(responder_id, target_id, amount, route):
                    needed -= amount
                    if (target_id in exposed or direct) and needed <= 0:
                        break

    def _try_blitz(self, empire_id: int) -> None:
        blitz_target = self.blitz_target.get(empire_id)
        if blitz_target is None:
            return
        target = self.galaxy.systems[blitz_target]
        attackers = [
            system
            for sid in sorted(self.galaxy.neighbors.get(blitz_target, ()))
            if (system := self.galaxy.systems[sid]).owner_id == empire_id and not self._resting(empire_id, system)
        ]
        if not attackers or not self.galaxy.diplomacy.can_target(empire_id, target.owner_id):
            self.blitz_target[empire_id] = None
            return

        preferences = self.preferences(empire_id)
        threats = self._incoming_threats(empire_id)
        amounts = {system.id: self._attack_amount(system, preferences, 0.8, threats.get(system.id, 0.0)) for system in attackers}
        wave = max(1, round(config.AI_BLITZ_WAVE_SIZE * preferences.factor("concentration")))
        selected = sorted(attackers, key=lambda system: amounts[system.id], reverse=True)[:wave]
        total_available = sum(amounts[system.id] for system in selected)
        if total_available < target.ships * self.fallibility.perceived(empire_id, target) * max(1.05, config.AI_BLITZ_LOCAL_RATIO * preferences.factor("attack_ratio")):
            return

        launched = 0
        for system in selected:
            if amounts[system.id] < 1:
                continue
            if self.galaxy._launch_exact(system.id, blitz_target, amounts[system.id]):
                launched += 1
        if launched > 0:
            self.blitz_target[empire_id] = None

    def _maintain_breakthrough(self, empire_id: int) -> None:
        focus_id = self.breakthrough_focus.get(empire_id)
        if focus_id is None:
            return
        target = self.galaxy.systems[focus_id]
        if not self.galaxy.diplomacy.can_target(empire_id, target.owner_id):
            self.breakthrough_focus[empire_id] = None
            return

        border = [
            system
            for system in self.galaxy.owned_systems(empire_id)
            if any(
                self.galaxy.systems[nid].owner_id == target.owner_id
                for nid in self.galaxy.neighbors[system.id]
            )
        ]
        preferences = self.preferences(empire_id)
        threats = self._incoming_threats(empire_id)
        for system in border:
            excess = system.ships - max(self._local_reserve(system, preferences, threats.get(system.id, 0.0)), preferences.reserve(config.AI_FRONT_LINE_RESERVE))
            if excess < config.AI_BREAKTHROUGH_MIN_SURPLUS * preferences.factor("massing_surplus"):
                continue
            amount = int(excess * min(0.75, config.AI_BREAKTHROUGH_CONCENTRATION * preferences.factor("concentration")))
            if amount < 1:
                continue
            if amount >= target.ships * preferences.attack_ratio():
                route = self.galaxy.diplomatic_route(system.id, focus_id, empire_id, temporary=False)
                if route:
                    self.galaxy._launch_exact(system.id, focus_id, amount, route)

    def _release_rear_ships(self, empire_id: int, front_lines: set[int]) -> None:
        if not front_lines:
            return
        dispatches = 0
        preferences = self.preferences(empire_id)
        shared = self.galaxy.alliances.enemy_for(empire_id)
        if shared is not None:
            preferred = {fid for fid in front_lines if any(self.galaxy.systems[nid].owner_id == shared for nid in self.galaxy.neighbors[fid])}
        else:
            preferred = set()
        threats = self._incoming_threats(empire_id)
        exposed = self.galaxy.wormholes.endpoint_threats(empire_id)
        defense_priority = {fid: config.PERSONALITY_FRONT_REINFORCE_BONUS * preferences.value("defensiveness") * min(1.0, (threats.get(fid, 0.0) + sum(self.galaxy.systems[nid].ships for nid in self.galaxy.neighbors[fid] if self.galaxy.diplomacy.hostile(empire_id, self.galaxy.systems[nid].owner_id))) / max(1.0, self.galaxy.systems[fid].ships + 20.0)) for fid in front_lines}
        for system in self.galaxy.owned_systems(empire_id):
            if dispatches >= config.AI_MAX_REAR_DISPATCHES:
                break
            if system.id in front_lines or system.id in exposed:
                continue
            excess = system.ships - preferences.reserve(config.AI_REAR_GUARD_MAX * config.AI_REAR_RELEASE_MULTIPLIER)
            if excess < config.AI_ATTACK_THRESHOLD:
                continue
            nearest_front = min(
                preferred or front_lines,
                key=lambda fid: system.pos.distance_to(self.galaxy.systems[fid].pos) - defense_priority[fid],
            )
            if self.fallibility.chance(empire_id, config.FALLIBLE_SCATTER_CHANCE):
                nearest_front = self.rng.choice(sorted(front_lines))
            amount = int(excess * min(0.9, config.AI_REAR_SEND_PERCENT / 100.0 * preferences.factor("concentration")))
            if self.fallibility.scale(empire_id) > 0.0:
                amount = int(amount * self.fallibility.partial(empire_id))
            if amount < 1:
                continue
            route = self.galaxy._safe_route(system.id, nearest_front, empire_id, temporary=False)
            if route is None:
                route = self.galaxy.diplomatic_route(system.id, nearest_front, empire_id, temporary=False)
            if route is None:
                continue
            if self.galaxy._launch_exact(system.id, nearest_front, amount, route):
                dispatches += 1

    def _consider_stalemate_war(self, empire_id, front_lines):
        if config.DIPLOMACY_AI_STALEMATE_DELAY < 0 or self.galaxy.alliances.enemy_for(empire_id) is not None:
            self.stalled_since.pop(empire_id, None)
            return
        preferences = self.preferences(empire_id)
        own = self.galaxy.empire_ship_count(empire_id)
        candidates = set()
        hostile_front = False
        for system in self.galaxy.owned_systems(empire_id):
            for neighbor in self.galaxy.get_neighbors(system.id):
                if self.galaxy.diplomacy.hostile(empire_id, neighbor.owner_id):
                    hostile_front = True
                elif neighbor.owner_id not in (None, empire_id) and not self.galaxy.alliances.allied(empire_id, neighbor.owner_id):
                    candidates.add(neighbor.owner_id)
        if front_lines:
            if hostile_front or preferences.value("aggression") * 100 < config.PERSONALITY_OPPORTUNISTIC_WAR_AGGRESSION or preferences.value("diplomatic_tendency") * 100 > config.PERSONALITY_OPPORTUNISTIC_WAR_DIPLOMACY or preferences.unrest() > config.PERSONALITY_OPPORTUNISTIC_WAR_UNREST:
                candidates.clear()
            else:
                ratio = config.PERSONALITY_WAR_OPPORTUNITY_RATIO * (1.25 - 0.5 * preferences.value("opportunism"))
                own_territory = self.galaxy.empire_system_count(empire_id)
                candidates = {eid for eid in candidates if own >= max(1.0, self.galaxy.empire_ship_count(eid)) * ratio
                              and own_territory >= self.galaxy.empire_system_count(eid)}
        if not candidates or own < preferences.attack_threshold():
            self.stalled_since.pop(empire_id, None)
            return
        since = self.stalled_since.setdefault(empire_id, self.galaxy.sim_time)
        if self.galaxy.sim_time - since < preferences.war_delay():
            return
        target = min(candidates, key=lambda eid: (preferences.war_score(self.galaxy.diplomacy.relationship(empire_id, eid), self.galaxy.empire_ship_count(eid), own, self.galaxy.empires[eid].happiness), eid))
        self.galaxy.diplomacy.aggression(empire_id, target)
        self.stalled_since.pop(empire_id, None)

    def _think_for_empire(self, empire_id: int):
        preferences = self.preferences(empire_id)
        self.galaxy.command.manage_ai(empire_id)
        yield 1
        owned = self.galaxy.empire_system_count(empire_id)
        if owned <= 0:
            return

        self._consider_nuclear_launch(empire_id)
        self._consider_spite_launch(empire_id)
        yield 2

        front_lines = self._identify_front_lines(empire_id)
        self._consider_stalemate_war(empire_id, front_lines)
        if not front_lines:
            front_lines = self._identify_front_lines(empire_id)
        yield 3

        shared = self.galaxy.alliances.enemy_for(empire_id)
        if shared is not None:
            massing = self.massing_focus.get(empire_id)
            if massing is not None and massing != shared:
                self.massing_focus[empire_id] = None
                self.massing_stage_point[empire_id] = None
            for targets in (self.breakthrough_focus, self.blitz_target):
                target = targets.get(empire_id)
                if target is not None and self.galaxy.systems[target].owner_id != shared:
                    targets[empire_id] = None

        strategic = self.level(empire_id) >= 1
        defense_first = preferences.value("defensiveness") * 100 >= config.PERSONALITY_DEFENSE_FIRST_THRESHOLD
        if defense_first:
            self._try_defense(empire_id, front_lines)
            yield 4
        if strategic:
            pass
        elif self.massing_focus.get(empire_id) is not None:
            yield from self._maintain_massing_campaign(empire_id, front_lines)
            self._execute_massing_assault(empire_id)
        elif self.rng.random() < clamp(config.AI_MASSING_CHANCE * config.PERSONALITY_MASSING_CHANCE_SCALE * preferences.factor("concentration") ** 2, 0.0, 1.0):
            self._try_initiate_massing_campaign(empire_id, front_lines)

        yield 5
        if strategic:
            pass
        elif self.breakthrough_focus.get(empire_id) is None:
            self.breakthrough_focus[empire_id] = self._find_best_breakthrough_target(
                empire_id, front_lines
            )
            if self.breakthrough_focus.get(empire_id) is not None:
                self.breakthrough_timer[empire_id] = config.AI_BREAKTHROUGH_FOCUS_DURATION
        else:
            self._maintain_breakthrough(empire_id)

        yield 6
        if not defense_first:
            self._try_defense(empire_id, front_lines)
            yield 7
        if strategic:
            self.planner.execute(empire_id, front_lines)
        else:
            self._try_expansion(empire_id, preferences.expansion_budget(config.AI_MAX_EXPANSIONS_PER_TICK))
        yield 8
        if not strategic:
            self._try_blitz(empire_id)
        yield 9
        self._release_rear_ships(empire_id, front_lines)
        yield 10

        if not strategic and self.blitz_target.get(empire_id) is None:
            border_ids = {nid for system in self.galaxy.owned_systems(empire_id) for nid in self.galaxy.neighbors[system.id]
                          if self.galaxy.diplomacy.hostile(empire_id, self.galaxy.systems[nid].owner_id)}
            border_targets = [self.galaxy.systems[sid] for sid in sorted(border_ids)]
            if border_targets:
                preferred = [system for system in border_targets if system.owner_id == shared]
                strongest = max(preferred or border_targets, key=lambda s: s.ships)
                local_force = sum(
                    self.galaxy.systems[nid].ships
                    for nid in self.galaxy.neighbors[strongest.id]
                    if self.galaxy.systems[nid].owner_id == empire_id
                )
                if local_force >= strongest.ships * self.fallibility.perceived(empire_id, strongest) * max(1.1, config.AI_BLITZ_POWER_RATIO * preferences.factor("attack_ratio")):
                    self.blitz_target[empire_id] = strongest.id
