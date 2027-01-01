from __future__ import annotations

import random
from typing import Optional

import numpy as np
import pygame

from . import config
from .galaxy_generation import PointGrid
from .models import Fleet, StarSystem, count_fleets, count_systems

def gun_range(entity) -> float:
    ships = max(1.0, entity.ships)
    range_value = config.GUN_RANGE_BASE * ships ** config.GUN_RANGE_EXPONENT
    if isinstance(entity, Fleet):
        range_value *= config.FLEET_GUN_RANGE_MULT
    return range_value

def escort_range(ships) -> float:
    range_value = config.GUN_RANGE_BASE * ships ** config.GUN_RANGE_EXPONENT
    return range_value

def _hit_probability(ship_count: float) -> float:
    if ship_count <= 0:
        return 0.0

    hit_prob = ship_count / (ship_count + config.HIT_K)

    return min(1.0, hit_prob)

def fire_at_target(
    shooter,
    target,
    shooter_pos: pygame.Vector2,
    target_pos: pygame.Vector2,
    dt: float,
    dps_per_ship: float,
    rng: random.Random,
    shooter_is_system: bool = False,
    max_effective_ships: Optional[float] = None,
) -> None:
    if shooter.owner_id == target.owner_id:
        return

    if shooter.owner_id is None or shooter.ships <= config.COMBAT_MIN_SHIPS:
        return

    if target.owner_id is None or target.ships <= config.COMBAT_MIN_SHIPS:
        return

    distance = shooter_pos.distance_to(target_pos)
    if distance > gun_range(shooter):
        return

    jitter = rng.uniform(
        config.COMBAT_JITTER_MIN,
        config.COMBAT_JITTER_MAX,
    )

    effective_ships = shooter.ships
    if max_effective_ships is not None:
        effective_ships = min(effective_ships, max_effective_ships)

    actual_dps = dps_per_ship * (config.DEFENDER_BONUS if shooter_is_system else 1.0)
    hit_prob = _hit_probability(target.ships)

    damage = effective_ships * actual_dps * dt * jitter * hit_prob

    target.ships = max(0.0, target.ships - damage)

    if target.ships < config.COMBAT_MIN_SHIPS:
        target.ships = 0.0

def resolve_fleet_arrival(
    fleet: Fleet,
    target: StarSystem,
) -> None:
    if fleet.ships <= config.COMBAT_MIN_SHIPS:
        return

    if target.owner_id == fleet.owner_id:
        target.ships += fleet.ships
        return

    if target.ships <= config.COMBAT_MIN_SHIPS:
        target.owner_id = fleet.owner_id
        target.ships = fleet.ships
        return

    if fleet.ships > target.ships:
        target.owner_id = fleet.owner_id
        target.ships = fleet.ships - target.ships
    else:
        target.ships -= fleet.ships
        if target.ships < config.COMBAT_MIN_SHIPS:
            target.ships = 0.0


def contested(x, y, sides, reach, cell_size):
    """Flags points that may have a point of another side within reach. Never misses one, may flag extras."""
    if len(x) == 0:
        return np.zeros(0, dtype=bool)
    left, top = x.min(), y.min()
    cell_size = max(cell_size, float(max(x.max() - left, y.max() - top)) / 256.0)
    columns = ((x - left) / cell_size).astype(np.int64)
    rows = ((y - top) / cell_size).astype(np.int64)
    shape = (int(columns.max()) + 1, int(rows.max()) + 1)
    lowest = np.full(shape, np.iinfo(np.int64).max)
    highest = np.full(shape, -1, dtype=np.int64)
    np.minimum.at(lowest, (columns, rows), sides)
    np.maximum.at(highest, (columns, rows), sides)
    steps = int(reach / cell_size) + 1
    lowest = _spread(lowest, steps, np.minimum)
    highest = _spread(highest, steps, np.maximum)
    return lowest[columns, rows] != highest[columns, rows]


def _spread(grid, steps, combine):
    for axis in (0, 1):
        source = np.moveaxis(grid, axis, 0)
        result = source.copy()
        for step in range(1, min(steps, len(source) - 1) + 1):
            combine(result[step:], source[:-step], out=result[step:])
            combine(result[:-step], source[step:], out=result[:-step])
        grid = np.moveaxis(result, 0, axis)
    return grid


class EngagementFinder:
    """Works out which systems and fleets could open fire this combat tick.

    Results are candidates: every pair that can interact is included, so the combat loop
    only has to apply its exact rules to these instead of scanning the whole galaxy.
    """

    def __init__(self, galaxy):
        self.galaxy = galaxy
        self._hostility = None
        self._hostility_key = None

    def reset(self):
        self._hostility_key = None

    def _sides(self):
        """(compact index per owner + 1, hostility between compact indices); index 0 means no living empire."""
        diplomacy = self.galaxy.diplomacy
        living = self.galaxy.living
        key = (diplomacy.version, len(self.galaxy.empires), len(living))
        if key != self._hostility_key:
            side = np.zeros(len(self.galaxy.empires) + 1, dtype=np.int64)
            side[[empire.id + 1 for empire in living]] = np.arange(1, len(living) + 1)
            hostility = np.zeros((len(living) + 1, len(living) + 1), dtype=bool)
            for index, empire in enumerate(living, 1):
                opponents = [other + 1 for other in diplomacy.hostile_row(empire.id)]
                hostility[index, side[opponents]] = True
            hostility[:, 0] = False
            self._hostility = (side, hostility)
            self._hostility_key = key
        return self._hostility

    def find(self):
        """Returns ({system id: [target ids]}, [(fleet, [system ids], [fleets])]), both in firing order."""
        galaxy = self.galaxy
        minimum = config.COMBAT_MIN_SHIPS
        owners, ships = count_systems(galaxy.systems)
        fleets = [fleet for fleet in galaxy.fleets if fleet.ships > minimum and not fleet.is_missile and not fleet.wormhole_duration]
        fleet_owners, fleet_ships = count_fleets(fleets)
        side, hostility = self._sides()
        armed = np.flatnonzero((owners > 0) & (ships > minimum))
        points = galaxy.system_points()
        positions = [fleet.position for fleet in fleets]
        x = np.concatenate((points.x[armed], np.array([position.x for position in positions], dtype=np.float64)))
        y = np.concatenate((points.y[armed], np.array([position.y for position in positions], dtype=np.float64)))
        sides = side[np.concatenate((owners[armed], fleet_owners))]
        reach = config.GUN_RANGE_BASE * np.maximum(np.concatenate((ships[armed], fleet_ships)), 1.0) ** config.GUN_RANGE_EXPONENT * (1.0 + 1e-9)
        split = len(armed)
        reach[split:] *= config.FLEET_GUN_RANGE_MULT
        if not len(reach):
            return {}, []

        hot = np.flatnonzero(contested(x, y, sides, float(reach.max()), config.COMBAT_RANGE))
        x, y, sides = x[hot], y[hot], sides[hot]
        grid = PointGrid(x, y, galaxy.grid_cell_size)
        shooters, targets = grid.pairs(x, y, reach[hot])
        hostile = np.flatnonzero(hostility[sides[shooters], sides[targets]])
        shooters = shooters[hostile].tolist()
        targets = targets[hostile].tolist()
        first_fleet = int(np.searchsorted(hot, split))
        system_ids = armed[hot[:first_fleet]].tolist()
        rank = grid.rank

        volleys = {}
        engaged = {}
        for shooter, target in zip(shooters, targets):
            if shooter < first_fleet and target < first_fleet:
                volleys.setdefault(system_ids[shooter], []).append(system_ids[target])
            elif shooter < first_fleet:
                engaged.setdefault(target, (set(), []))[0].add(shooter)
            elif target < first_fleet:
                engaged.setdefault(shooter, (set(), []))[0].add(target)
            else:
                engaged.setdefault(shooter, (set(), []))[1].append(target)
        fleet_at = [fleets[index] for index in (hot[first_fleet:] - split).tolist()]
        return volleys, [
            (fleet_at[fleet - first_fleet],
             [system_ids[system] for system in sorted(nearby_systems, key=rank.__getitem__)],
             [fleet_at[other - first_fleet] for other in nearby_fleets])
            for fleet, (nearby_systems, nearby_fleets) in sorted(engaged.items(), key=lambda entry: entry[0])
        ]


def strike_scores(galaxy, empire_id, targets):
    """Expected enemy losses minus own losses for a nuclear strike on each target.

    None means the strike is not worthwhile or would hit an empire this one is at peace with.
    """
    hostile_row = galaxy.diplomacy.hostile_row(empire_id)
    hostile = np.zeros(len(galaxy.empires) + 1, dtype=bool)
    hostile[[other + 1 for other in hostile_row]] = True
    radius = config.NUCLEAR_EFFECT_RADIUS
    target_x = np.array([target.pos.x for target in targets], dtype=np.float64)
    target_y = np.array([target.pos.y for target in targets], dtype=np.float64)

    def caught(grid):
        target, entity = grid.pairs(target_x, target_y, radius)
        inside = np.sqrt((grid.x[entity] - target_x[target]) ** 2 + (grid.y[entity] - target_y[target]) ** 2) < radius
        return target[inside], entity[inside]

    owners, ships = count_systems(galaxy.systems)
    production = np.array([system.production for system in galaxy.systems], dtype=np.float64)
    values = ships + production * config.NUCLEAR_PRODUCTION_DAMAGE * config.NUCLEAR_PRODUCTION_TARGET_WEIGHT
    hit, node = caught(galaxy.system_points())
    claimed = owners[node] > 0
    hits, victims, worth = [hit[claimed]], [owners[node[claimed]]], [values[node[claimed]]]

    if config.NUCLEAR_KILLS_FLEETS:
        fleets = [fleet for fleet in galaxy.fleets if not fleet.is_missile and not fleet.wormhole_duration]
        fleet_owners, fleet_ships = count_fleets(fleets)
        grid = PointGrid(np.array([fleet.position.x for fleet in fleets], dtype=np.float64),
                         np.array([fleet.position.y for fleet in fleets], dtype=np.float64), galaxy.grid_cell_size)
        hit, fleet = caught(grid)
        hits.append(hit)
        victims.append(fleet_owners[fleet])
        worth.append(fleet_ships[fleet])

    spoiled = np.zeros(len(targets), dtype=bool)
    for ship in galaxy.command.ships.values():
        if ship.wormhole_duration:
            continue
        near = np.flatnonzero(np.sqrt((target_x - ship.position.x) ** 2 + (target_y - ship.position.y) ** 2) <= radius)
        if ship.owner_id not in hostile_row:
            spoiled[near] = True
            continue
        bounty = config.NUCLEAR_COMMAND_TARGET_VALUE + galaxy.empires[ship.owner_id].escorts * config.NUCLEAR_ESCORT_TARGET_WEIGHT
        hits.append(near)
        victims.append(np.full(len(near), ship.owner_id + 1))
        worth.append(np.full(len(near), bounty))

    hits, victims, worth = np.concatenate(hits), np.concatenate(victims), np.concatenate(worth)
    enemy = hostile[victims]
    own = victims == empire_id + 1
    spoiled[hits[~(enemy | own)]] = True
    benefit = np.bincount(hits[enemy], worth[enemy], minlength=len(targets))
    cost = np.bincount(hits[own], worth[own], minlength=len(targets)) * config.NUCLEAR_SELF_DAMAGE_WEIGHT
    spoiled |= (benefit <= cost * config.NUCLEAR_MIN_BENEFIT_RATIO) | (benefit <= 0.0)
    spoiled |= [target.owner_id not in hostile_row for target in targets]
    return [None if skip else score for skip, score in zip(spoiled.tolist(), (benefit - cost).tolist())]
