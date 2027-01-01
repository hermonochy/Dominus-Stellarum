import numpy as np
import pygame

from . import config
from .combat import gun_range, escort_range
from .models import CommandShip, Empire, StarSystem
from .personality import Preferences

class CommandDirector:
    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.ships: dict[int, CommandShip] = {}
        self.ai_relocation_cooldowns: dict[int, float] = {}
        self._last_attacker = None
        self._scan_radius = None
        self._fleet_reach = None

    def initialize(self) -> None:
        self.ships.clear()
        self.ai_relocation_cooldowns.clear()
        for empire in self.galaxy.empires:
            self.establish(empire.id)

    def get(self, empire_id: int) -> CommandShip | None:
        return self.ships.get(empire_id)

    def capital(self, empire_id: int) -> int | None:
        ship = self.get(empire_id)
        return ship.system_id if ship is not None else None

    def can_order(self, empire_id: int) -> bool:
        if empire_id < 0 or empire_id >= len(self.galaxy.empires):
            return False
        empire = self.galaxy.empires[empire_id]
        return empire.alive and empire.command_lockout <= 0.0 and empire_id in self.ships

    def reachable_destinations(self, empire_id: int) -> set[int]:
        ship = self.get(empire_id)
        if ship is None or ship.system_id is None:
            return set()
        return {
            system.id
            for system in self.galaxy.systems
            if system.owner_id == empire_id and system.id != ship.system_id
        }

    def _incoming_forces(self, empire_id: int, forces: dict[int, float]) -> dict[int, float]:
        """Adds hostile ships heading for each system, including those about to leave a wormhole there."""
        galaxy = self.galaxy
        hostile_row = galaxy.diplomacy.hostile_row(empire_id)
        if galaxy.settled:
            bound = [(system_id, fleet) for system_id, fleet in galaxy.traffic.approaching(empire_id) if fleet.owner_id in hostile_row]
        else:
            bound = []
            for fleet in galaxy.fleets:
                if fleet.owner_id in hostile_row and not fleet.is_missile:
                    bound.append((fleet.target_id, fleet))
                    if fleet.wormhole_duration and fleet.route_index < len(fleet.route) and fleet.route[fleet.route_index] != fleet.target_id:
                        bound.append((fleet.route[fleet.route_index], fleet))
        for system_id, fleet in bound:
            forces[system_id] = forces.get(system_id, 0.0) + fleet.ships
        return forces

    def safest_system(self, empire_id: int, from_system: int | None = None, strategic: bool = False) -> int | None:
        galaxy = self.galaxy
        if not galaxy.settled:
            galaxy.territory.refresh()
        territory = galaxy.territory.of(empire_id)
        reachable = None
        if from_system is not None:
            reachable = territory.component(from_system, galaxy.routes.graph(), galaxy.wormholes.revision)

        protection = Preferences(galaxy.empires[empire_id]).factor("command_protection") if strategic else 1.0
        hostile_row = galaxy.diplomacy.hostile_row(empire_id)
        systems = galaxy.systems
        missile_targets = [systems[missile.target_id].pos for missile in galaxy.traffic.missiles if missile.owner_id in hostile_row] if strategic else []
        inbound_threats = self._incoming_forces(empire_id, galaxy.wormholes.endpoint_threats(empire_id) if strategic else {})
        neighbors = galaxy.neighbors
        best = None
        levels = territory.levels
        for depth in range(len(levels) - 1, -1, -1):
            shelter = depth * config.COMMAND_AI_DEPTH_WEIGHT * protection
            if best is not None and best[0] > shelter + 200 * config.COMMAND_AI_GARRISON_WEIGHT * protection:
                break
            for system_id in levels[depth]:
                if reachable is not None and system_id not in reachable:
                    continue
                system = systems[system_id]
                hostile = 0.0 if depth else sum([systems[nid].ships for nid in neighbors[system_id] if systems[nid].owner_id in hostile_row])
                score = (
                    shelter
                    + min(system.ships, 200) * config.COMMAND_AI_GARRISON_WEIGHT * protection
                    - (inbound_threats.get(system_id, 0.0) + hostile) * config.COMMAND_AI_DANGER_WEIGHT * protection ** 2
                    - (config.PERSONALITY_COMMAND_NUCLEAR_PENALTY if missile_targets and any(system.pos.distance_to(pos) <= config.NUCLEAR_EFFECT_RADIUS for pos in missile_targets) else 0.0)
                )
                entry = (score, system.ships, -system_id)
                if best is None or entry > best:
                    best = entry
        return None if best is None else -best[2]

    def establish(self, empire_id: int) -> bool:
        if empire_id in self.ships:
            return False
        empire = self.galaxy.empires[empire_id]
        if empire.command_lockout > 0.0:
            return False
        system_id = self.safest_system(empire_id)
        if system_id is None:
            return False
        system = self.galaxy.systems[system_id]
        self.ships[empire_id] = CommandShip(
            owner_id=empire_id,
            system_id=system_id,
            position=system.pos.copy(),
            hull=config.COMMAND_SHIP_HULL,
        )
        return True

    def move(self, empire_id: int, target_id: int, explicit: bool = False) -> bool:
        if empire_id == config.PLAYER_ID and not self.galaxy.player_succession_complete and not explicit:
            return False
        if not self.can_order(empire_id) or target_id < 0 or target_id >= len(self.galaxy.systems):
            return False
        if self.galaxy.systems[target_id].owner_id != empire_id:
            return False
        ship = self.ships[empire_id]
        if ship.system_id is None or ship.system_id == target_id:
            return False
        route = self.galaxy.shortest_path(ship.system_id, target_id) if explicit else self.galaxy.diplomatic_route(ship.system_id, target_id, empire_id)
        if route is None or len(route) < 2:
            return False
        if explicit:
            self.galaxy.diplomacy.order_aggression(empire_id, route)
        ship.aggressive_order = explicit
        ship.blocked_since = None
        ship.system_id = None
        ship.route = route
        ship.route_index = 1
        ship.segment_progress = 0.0
        ship.destination_id = target_id
        return True

    def on_system_captured(self, system: StarSystem, previous_owner: int | None, manual: bool = False) -> None:
        if previous_owner is None or previous_owner == system.owner_id:
            return
        ship = self.get(previous_owner)
        if ship is not None and ship.system_id == system.id:
            self.lose(previous_owner, "lost when its capital was captured", system.owner_id, system_id=system.id, manual=manual)
        elif ship is None:
            empire = self.galaxy.empires[previous_owner]
            if empire.missiles_remaining > 0 and self.galaxy.empire_system_count(previous_owner) == 0:
                self._transfer_arsenal(empire, system, manual=manual)

    def _transfer_arsenal(self, empire: Empire, system: StarSystem, count: int | None = None, manual: bool = False) -> None:
        if count is None:
            count = empire.missiles_remaining
        if count <= 0 or system.owner_id == empire.id:
            return
        empire.missiles_remaining -= count
        if system.owner_id is None:
            system.hidden_nukes += count
            return
        recipient = self.galaxy.empires[system.owner_id]
        recipient.missiles_remaining += count
        if recipient.is_player:
            if manual:
                self.galaxy.achievements.award("arsenal")
            self.galaxy.pending_messages.append(f"Captured nuclear arsenal at {system.name}: +{count} missiles!")
        elif empire.is_player:
            self.galaxy.pending_messages.append(f"Your nuclear arsenal at {system.name} was inherited by the {recipient.name}.")

    def lose(
        self,
        empire_id: int,
        reason: str,
        attacker: int | None = None,
        *,
        system_id: int | None = None,
        position: pygame.Vector2 | None = None,
        arsenal_count: int | None = None,
        manual: bool = False,
    ) -> None:
        ship = self.ships.pop(empire_id, None)
        if ship is None:
            return
        empire = self.galaxy.empires[empire_id]
        if manual and attacker == config.PLAYER_ID and empire_id != attacker:
            if reason == "lost when its capital was captured":
                self.galaxy.achievements.award("capital_capture")
            elif reason in ("shot down while in transit", "destroyed by a nuclear strike"):
                self.galaxy.achievements.award("capital_destroyed")
        if system_id is None:
            system_id = ship.system_id
        if system_id is not None:
            system = self.galaxy.systems[system_id]
        else:
            loss_position = ship.position if position is None else position
            system = min(self.galaxy.systems, key=lambda node: (node.pos.distance_to(loss_position), node.id))
        self._transfer_arsenal(empire, system, arsenal_count, manual=manual and attacker == config.PLAYER_ID)
        self.galaxy.diplomacy.military_loss(attacker, empire_id, empire.escorts)
        empire.escorts = 0.0
        empire.command_lockout = config.COMMAND_DISRUPTION_DURATION
        empire.command_losses += 1
        self.ai_relocation_cooldowns.pop(empire_id, None)
        if empire_id == config.PLAYER_ID and not self.galaxy.player_succession_complete:
            self.galaxy.pending_messages.append(
                f"Command ship {reason}! No new orders for {int(config.COMMAND_DISRUPTION_DURATION)} seconds."
            )

    def on_nuclear_blast(self, position: pygame.Vector2, radius: float, attacker: int, manual: bool = False) -> None:
        destroyed = [
            (empire_id, self.galaxy.empires[empire_id].missiles_remaining)
            for empire_id, ship in self.ships.items()
            if not ship.wormhole_duration and ship.position.distance_to(position) <= radius
        ]
        for empire_id, arsenal in destroyed:
            self.galaxy.diplomacy.aggression(attacker, empire_id)
            self.lose(empire_id, "destroyed by a nuclear strike", attacker, arsenal_count=arsenal, manual=manual)

    def _escort_engagement(self, empire, position: pygame.Vector2, dt: float) -> float:
        escorts = empire.escorts
        escort_r = escort_range(escorts)
        incoming = 0.0
        by_attacker = {}
        manual_player_damage = 0.0
        opponents = self.galaxy.diplomacy.hostile_row(empire.id)
        for system in self.galaxy._nearby_systems(position, self._system_scan_radius(), opponents):
            if not self.galaxy.diplomacy.hostile(empire.id, system.owner_id) or system.ships <= config.COMBAT_MIN_SHIPS:
                continue
            distance = position.distance_to(system.pos)
            if distance <= gun_range(system):
                hit = system.ships * config.COMMAND_SHIP_DAMAGE_PER_SHIP * dt
                incoming += hit
                by_attacker[system.owner_id] = by_attacker.get(system.owner_id, 0.0) + hit
                if system.owner_id == config.PLAYER_ID and not self.galaxy.autopilot:
                    manual_player_damage += hit
                if escorts >= 1.0 and distance <= escort_r:
                    before = system.ships
                    system.ships = max(0.0, system.ships - escorts * config.ESCORT_DPS_PER_SHIP * dt)
                    if system.ships < config.COMBAT_MIN_SHIPS:
                        system.ships = 0.0
                    self.galaxy.diplomacy.military_loss(empire.id, system.owner_id, before - system.ships)
        for fleet in self._fleets_in_reach(position, opponents):
            if not self.galaxy.diplomacy.hostile(empire.id, fleet.owner_id) or fleet.is_missile or fleet.wormhole_duration or fleet.ships <= config.COMBAT_MIN_SHIPS:
                continue
            distance = position.distance_to(fleet.position)
            if distance <= gun_range(fleet):
                hit = fleet.ships * config.COMMAND_SHIP_DAMAGE_PER_SHIP * dt
                incoming += hit
                by_attacker[fleet.owner_id] = by_attacker.get(fleet.owner_id, 0.0) + hit
                if fleet.owner_id == config.PLAYER_ID and fleet.aggressive_order:
                    manual_player_damage += hit
                if escorts >= 1.0 and distance <= escort_r:
                    before = fleet.ships
                    fleet.ships = max(0.0, fleet.ships - escorts * config.ESCORT_DPS_PER_SHIP * dt)
                    if fleet.ships < config.COMBAT_MIN_SHIPS:
                        fleet.ships = 0.0
                    self.galaxy.diplomacy.military_loss(empire.id, fleet.owner_id, before - fleet.ships)
        self._last_attacker = max(by_attacker, key=by_attacker.get) if by_attacker else None
        self._last_manual_attack = self._last_attacker == config.PLAYER_ID and manual_player_damage > 0 and manual_player_damage >= by_attacker.get(config.PLAYER_ID, 0.0)
        if escorts < 1.0:
            return incoming
        hit_chance = config.ESCORT_HIT_BASE / (config.ESCORT_HIT_BASE + escorts)
        empire.escorts = max(0.0, escorts - incoming * (1.0 - hit_chance) * config.ESCORT_LOSS_FACTOR)
        if incoming > 0:
            for attacker, hit in by_attacker.items():
                self.galaxy.diplomacy.military_loss(attacker, empire.id, (escorts - empire.escorts) * hit / incoming)
        return incoming * hit_chance

    def _advance(self, ship: CommandShip, dt: float) -> None:
        if ship.system_id is not None:
            system = self.galaxy.systems[ship.system_id]
            ship.position = system.pos.copy()
            if system.owner_id != ship.owner_id:
                self.lose(ship.owner_id, "lost when its capital was captured", system.owner_id)
                return
            ship.hull = min(config.COMMAND_SHIP_HULL, ship.hull + config.COMMAND_SHIP_REPAIR_RATE * dt)
            empire = self.galaxy.empires[ship.owner_id]
            if empire.escorts >= 1.0:
                self._escort_engagement(empire, system.pos, dt)
            return

        remaining = config.FLEET_SPEED * config.COMMAND_SHIP_SPEED_MULT * dt
        while remaining > 0 and ship.system_id is None:
            source = self.galaxy.systems[ship.route[ship.route_index - 1]]
            target = self.galaxy.systems[ship.route[ship.route_index]]
            if not ship.wormhole_duration and ship.segment_progress <= 0.0 and target.id not in self.galaxy.travel_neighbors.get(source.id, ()):
                route = self.galaxy.shortest_path(source.id, ship.destination_id) if ship.aggressive_order else self.galaxy.diplomatic_route(source.id, ship.destination_id, ship.owner_id)
                if not route or self.galaxy.systems[route[-1]].owner_id != ship.owner_id:
                    route = self.galaxy.retreat_route(source.id, ship.destination_id, ship.owner_id)
                if not route or self.galaxy.systems[route[-1]].owner_id != ship.owner_id:
                    self._apply_transit_fire(ship, remaining / (config.FLEET_SPEED * config.COMMAND_SHIP_SPEED_MULT), source.pos)
                    return
                if len(route) == 1:
                    ship.system_id = source.id
                    ship.position = source.pos.copy()
                    ship.destination_id = None
                    ship.route = ()
                    ship.route_index = 1
                    ship.segment_progress = 0.0
                    return
                ship.route = route
                ship.route_index = 1
                ship.destination_id = route[-1]
                target = self.galaxy.systems[route[1]]
            if not ship.wormhole_duration and target.owner_id not in (None, ship.owner_id) and not self.galaxy.diplomacy.hostile(ship.owner_id, target.owner_id):
                if ship.aggressive_order:
                    self.galaxy.diplomacy.aggression(ship.owner_id, target.owner_id)
                    ship.blocked_since = None
                else:
                    retreat = self.galaxy.retreat_route(source.id, ship.destination_id, ship.owner_id)
                    source_allowed = source.owner_id in (None, ship.owner_id) or self.galaxy.diplomacy.hostile(ship.owner_id, source.owner_id)
                    if retreat and self.galaxy.systems[retreat[-1]].owner_id == ship.owner_id and (ship.segment_progress == 0.0 or source_allowed):
                        ship.blocked_since = None
                        ship.destination_id = retreat[-1]
                        if ship.segment_progress > 0.0:
                            ship.route = (target.id,) + retreat
                            ship.route_index = 1
                            ship.segment_progress = max(0.0, 1.0 - ship.segment_progress)
                            source, target = target, source
                        elif len(retreat) == 1:
                            ship.system_id = source.id
                            ship.position = source.pos.copy()
                            ship.destination_id = None
                            ship.route = ()
                            ship.route_index = 1
                            ship.segment_progress = 0.0
                            return
                        else:
                            ship.route = retreat
                            ship.route_index = 1
                            ship.segment_progress = 0.0
                            target = self.galaxy.systems[retreat[1]]
                    else:
                        if ship.blocked_since is None:
                            ship.blocked_since = self.galaxy.sim_time
                        if not self.galaxy.alliances.allied(ship.owner_id, target.owner_id) and config.DIPLOMACY_AI_STALEMATE_DELAY >= 0 and self.galaxy.sim_time - ship.blocked_since >= Preferences(self.galaxy.empires[ship.owner_id]).war_delay():
                            self.galaxy.diplomacy.aggression(ship.owner_id, target.owner_id)
                            ship.blocked_since = None
                        else:
                            return
            else:
                ship.blocked_since = None
            if not ship.wormhole_duration and ship.segment_progress <= 0.0 and self.galaxy.wormholes.edge(source.id, target.id) is not None:
                ship.wormhole_duration = self.galaxy.wormholes.travel_time
            crossing = bool(ship.wormhole_duration)
            length = ship.wormhole_duration * config.FLEET_SPEED * config.COMMAND_SHIP_SPEED_MULT if crossing else max(0.001, source.pos.distance_to(target.pos))
            distance_left = (1.0 - ship.segment_progress) * length
            distance = min(remaining, distance_left)
            ship.segment_progress = min(1.0, ship.segment_progress + distance / length)
            prior_position = ship.position.copy()
            if not crossing or ship.segment_progress >= 1.0:
                ship.position = source.pos.lerp(target.pos, ship.segment_progress)
            remaining -= distance
            travel_time = distance / (config.FLEET_SPEED * config.COMMAND_SHIP_SPEED_MULT)
            midpoint = prior_position.lerp(ship.position, 0.5)
            if not crossing:
                self._apply_transit_fire(ship, travel_time * 0.5, midpoint)
            if ship.owner_id not in self.ships:
                return
            if not crossing:
                self._apply_transit_fire(ship, travel_time * 0.5, ship.position)
            if ship.owner_id not in self.ships:
                return
            if ship.segment_progress < 1.0:
                break
            if crossing:
                ship.wormhole_duration = 0.0
                if target.owner_id not in (None, ship.owner_id) and not self.galaxy.diplomacy.hostile(ship.owner_id, target.owner_id):
                    if ship.aggressive_order:
                        self.galaxy.diplomacy.aggression(ship.owner_id, target.owner_id)
                    elif ship.route_index < len(ship.route) - 1:
                        ship.route = (target.id, target.id)
                        ship.route_index = 1
                        ship.segment_progress = 0.0
                        return
            if ship.route_index == len(ship.route) - 1:
                if target.owner_id != ship.owner_id:
                    self.lose(ship.owner_id, "lost when its destination was overrun", target.owner_id, system_id=target.id)
                    return
                ship.system_id = target.id
                ship.destination_id = None
                ship.route = ()
                ship.route_index = 1
                ship.segment_progress = 0.0
            else:
                ship.route_index += 1
                ship.segment_progress = 0.0

    def _apply_transit_fire(self, ship: CommandShip, dt: float, position: pygame.Vector2) -> None:
        if ship.system_id is not None:
            return
        empire = self.galaxy.empires[ship.owner_id]
        damage = self._escort_engagement(empire, position, dt)
        if damage <= 0.0:
            return
        ship.hull -= damage
        if ship.hull <= 0.0:
            self.lose(ship.owner_id, "shot down while in transit", self._last_attacker, position=position, manual=self._last_manual_attack)

    def update(self, dt: float) -> None:
        for empire_id in list(self.ai_relocation_cooldowns):
            self.ai_relocation_cooldowns[empire_id] = max(0.0, self.ai_relocation_cooldowns[empire_id] - dt)
        for empire in self.galaxy.empires:
            if empire.command_lockout > 0.0:
                empire.command_lockout = max(0.0, empire.command_lockout - dt)
                if empire.command_lockout == 0.0:
                    if empire.id == config.PLAYER_ID and not self.galaxy.player_succession_complete:
                        self.galaxy.player_succession_complete = True
                        self.galaxy.autopilot = True
                        empire.is_player = False
                        self.galaxy.pending_messages.append("Succession complete. Your former empire is now AI-controlled.")
                    self.establish(empire.id)
            elif empire.alive and empire.id not in self.ships:
                self.establish(empire.id)
        if not self.ships:
            return
        self._scan_radius = None
        self._fleet_reach = None
        for ship in list(self.ships.values()):
            self._advance(ship, dt)

    def _system_scan_radius(self) -> float:
        """Longest gun range of any garrison this step; no system further away can hit a command ship."""
        if self._scan_radius is None:
            strongest = max([system.ships for system in self.galaxy.systems if system.owner_id is not None], default=0.0)
            self._scan_radius = min(config.COMMAND_SHIP_SCAN_RADIUS, escort_range(max(1.0, strongest)))
        return self._scan_radius

    def _fleets_in_reach(self, position: pygame.Vector2, opponents) -> list:
        """Hostile fleets whose guns could reach this position, in fleet order."""
        fleets = self.galaxy.fleets
        if self._fleet_reach is None:
            positions = [fleet.position for fleet in fleets]
            ships = np.array([fleet.ships for fleet in fleets], dtype=np.float64)
            self._fleet_reach = (
                np.array([point.x for point in positions], dtype=np.float64),
                np.array([point.y for point in positions], dtype=np.float64),
                config.GUN_RANGE_BASE * config.FLEET_GUN_RANGE_MULT * np.maximum(ships, 1.0) ** config.GUN_RANGE_EXPONENT * (1.0 + 1e-9),
            )
        x, y, reach = self._fleet_reach
        near = np.flatnonzero((x - position.x) ** 2 + (y - position.y) ** 2 <= reach ** 2)
        return [fleet for fleet in [fleets[index] for index in near.tolist()] if fleet.owner_id in opponents]

    def manage_ai(self, empire_id: int) -> None:
        if empire_id == config.PLAYER_ID and not self.galaxy.player_succession_complete:
            return
        if not self.can_order(empire_id):
            return
        ship = self.ships[empire_id]
        if ship.system_id is None or self.ai_relocation_cooldowns.get(empire_id, 0.0) > 0.0:
            return
        current = self.galaxy.systems[ship.system_id]
        preferences = Preferences(self.galaxy.empires[empire_id])
        destination = self.safest_system(empire_id, ship.system_id, strategic=True)
        if destination is None or destination == current.id:
            return
        hostile_neighbors = any(
            self.galaxy.diplomacy.hostile(empire_id, self.galaxy.systems[nid].owner_id)
            for nid in self.galaxy.neighbors.get(current.id, ())
        )
        incoming = sum(
            fleet.ships for system_id, fleet in self.galaxy.traffic.approaching(empire_id)
            if system_id == current.id and fleet.target_id == current.id and self.galaxy.diplomacy.hostile(empire_id, fleet.owner_id)
        )
        safer = False
        for level in self.galaxy.territory.of(empire_id).levels:
            if current.id in level:
                safer = destination not in level
                break
            if destination in level:
                break
        missile_threat = any(self.galaxy.diplomacy.hostile(empire_id, missile.owner_id) and current.pos.distance_to(self.galaxy.systems[missile.target_id].pos) <= config.NUCLEAR_EFFECT_RADIUS for missile in self.galaxy.traffic.missiles)
        incoming += self.galaxy.wormholes.endpoint_threats(empire_id).get(current.id, 0.0)
        urgent = hostile_neighbors or missile_threat or incoming > max(1.0, current.ships * config.COMMAND_AI_ESCAPE_THRESHOLD / preferences.factor("command_protection"))
        if (urgent or safer) and self.move(empire_id, destination):
            self.ai_relocation_cooldowns[empire_id] = config.COMMAND_AI_RELOCATE_COOLDOWN
