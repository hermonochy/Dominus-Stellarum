from collections import defaultdict
from math import ceil

from . import config
from .combat import gun_range


def visible_destination(fleet):
    if fleet.route and fleet.route_index < len(fleet.route):
        return fleet.route[fleet.route_index]
    return fleet.target_id


def route_time(galaxy, route):
    systems = galaxy.systems
    return sum(systems[a].pos.distance_to(systems[b].pos) for a, b in zip(route, route[1:])) / config.FLEET_SPEED


def chokepoints(neighbors):
    discovery, low, parent, children = {}, {}, {}, defaultdict(int)
    result = set()
    for root in neighbors:
        if root in discovery:
            continue
        discovery[root] = low[root] = len(discovery)
        stack = [(root, iter(neighbors[root]))]
        while stack:
            node, adjacent = stack[-1]
            other = next(adjacent, None)
            if other is None:
                stack.pop()
                if node in parent:
                    previous = parent[node]
                    low[previous] = min(low[previous], low[node])
                    if previous in parent and low[node] >= discovery[previous]:
                        result.add(previous)
                elif children[node] > 1:
                    result.add(node)
            elif other not in discovery:
                parent[other] = node
                children[node] += 1
                discovery[other] = low[other] = len(discovery)
                stack.append((other, iter(neighbors[other])))
            elif parent.get(node) != other:
                low[node] = min(low[node], discovery[other])
    return result


class StrategicView:
    def __init__(self, galaxy, empire_id, cuts=()):
        self.galaxy = galaxy
        self.empire_id = empire_id
        self.cuts = cuts
        self.inbound = defaultdict(list)
        self.own_inbound = defaultdict(list)
        self.enemy_missiles = []
        self._value = {}
        self._pressure = {}
        self._hostiles = {e.id for e in galaxy.empires if galaxy.diplomacy.hostile(empire_id, e.id)}
        for fleet in galaxy.fleets:
            own = fleet.owner_id == empire_id
            if not own and fleet.owner_id not in self._hostiles:
                continue
            sid = fleet.target_id if own else visible_destination(fleet)
            if fleet.is_missile:
                if not own:
                    self.enemy_missiles.append(sid)
                continue
            eta = fleet.position.distance_to(galaxy.systems[sid].pos) / config.FLEET_SPEED
            if own and fleet.route and fleet.route_index < len(fleet.route):
                next_sid = fleet.route[fleet.route_index]
                eta = fleet.position.distance_to(galaxy.systems[next_sid].pos) / config.FLEET_SPEED
                eta += route_time(galaxy, fleet.route[fleet.route_index:])
            (self.own_inbound if own else self.inbound)[sid].append((eta, fleet.ships, fleet.owner_id))

    def arriving(self, sid, eta, own=False, owner=None):
        entries = (self.own_inbound if own else self.inbound).get(sid, ())
        return sum(ships for time, ships, eid in entries if time <= eta and (owner is None or eid == owner))

    def record(self, sid, eta, amount):
        self.own_inbound[sid].append((eta, amount, self.empire_id))

    def pressure(self, sid):
        if sid in self._pressure:
            return self._pressure[sid]
        g = self.galaxy
        system = g.systems[sid]
        direct = sum(ships for eta, ships, _ in self.inbound.get(sid, ()) if eta <= config.AI_FORECAST_HORIZON)
        nearby = 0.0
        for nid in g.neighbors[sid]:
            neighbor = g.systems[nid]
            if neighbor.owner_id in self._hostiles:
                share = neighbor.ships / max(1, sum(g.systems[j].owner_id == self.empire_id for j in g.neighbors[nid]))
                if system.pos.distance_to(neighbor.pos) <= gun_range(neighbor):
                    share *= 1.4
                nearby += share
        pressure = direct + config.AI_DEFENSE_FORECAST * config.AI_THREAT_LOOKAHEAD * nearby
        self._pressure[sid] = pressure
        return pressure

    def defenders(self, sid, eta):
        node = self.galaxy.systems[sid]
        if node.owner_id is None:
            return node.ships
        incoming = self.arriving(sid, eta, owner=node.owner_id)
        growth = node.production * min(eta, config.AI_FORECAST_HORIZON)
        return node.ships + config.AI_FORECAST_ACCURACY * (incoming + growth)

    def value(self, sid):
        if sid in self._value:
            return self._value[sid]
        g = self.galaxy
        node = g.systems[sid]
        accessible = lambda j: g.diplomacy.can_target(self.empire_id, g.systems[j].owner_id)
        first = [j for j in g.neighbors[sid] if accessible(j)]
        forward = sum(1 / (1 + g.systems[j].ships / 35) for j in first)
        if config.AI_PLANNING_DEPTH >= 3:
            second = {k for j in first for k in g.neighbors[j] if k != sid and accessible(k)} - set(first)
            forward += 0.4 * sum(1 / (1 + g.systems[k].ships / 35) for k in second)
        value = config.AI_PRODUCTION_VALUE * node.production + config.AI_FOLLOWUP_VALUE * forward
        if sid in self.cuts:
            value += config.AI_CHOKEPOINT_VALUE
        self._value[sid] = value
        return value

    def defense_need(self, sid, preferences):
        node = self.galaxy.systems[sid]
        pressure = self.pressure(sid)
        arrived = self.arriving(sid, config.AI_FORECAST_HORIZON, own=True)
        stability = preferences.reserve(config.AI_REAR_GUARD_MAX) + config.AI_STABILITY_RESERVE * preferences.unrest_caution() if preferences.unrest() > 0 else 0.0
        return max(0.0, max(stability, pressure * config.AI_REINFORCEMENT_MARGIN * preferences.factor('defense')) - node.ships - arrived)

    def attack_size(self, target, available, required, preferences):
        if target.owner_id is not None:
            fraction = 0.8 + 0.2 * preferences.value('military_concentration')
            return min(available, max(ceil(available * fraction), ceil(required * 1.3 + 2)))
        fraction = 0.85 + 0.15 * preferences.value('military_concentration')
        return min(available, max(1, ceil(required), ceil(available * fraction)))


def reinforcement_routes(galaxy, target, owner, sources, deadline, limit):
    from heapq import heappop, heappush
    distances = {target: 0.0}
    previous = {}
    queue = [(0.0, target)]
    found = []
    while queue and len(found) < limit:
        eta, sid = heappop(queue)
        if eta != distances[sid]:
            continue
        if eta > deadline:
            break
        if sid in sources and sid != target:
            route = [sid]
            while route[-1] != target:
                route.append(previous[route[-1]])
            found.append((eta, sid, tuple(route)))
        for neighbor in galaxy.neighbors[sid]:
            if galaxy.systems[neighbor].owner_id != owner:
                continue
            new_eta = eta + galaxy.systems[sid].pos.distance_to(galaxy.systems[neighbor].pos) / config.FLEET_SPEED
            if new_eta <= deadline and new_eta < distances.get(neighbor, float('inf')):
                distances[neighbor] = new_eta
                previous[neighbor] = sid
                heappush(queue, (new_eta, neighbor))
    return found
