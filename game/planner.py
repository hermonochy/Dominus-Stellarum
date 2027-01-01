from functools import cache
import math

from . import config

LEVELS = {
    1: {"depth": 1, "sources": 2, "margin": 1.22, "reinforce": 0.35, "capital": 0.6, "lockout": False, "candidates": 24, "neighbor_weight": 0.5, "hold": 0.6},
    2: {"depth": 3, "sources": 6, "margin": 1.1, "reinforce": 0.35, "capital": 1.0, "lockout": True, "candidates": 40, "neighbor_weight": 0.5, "hold": 0.6},
}


def _duel(amount, distance, defenders):
    """engage() for a single attacking group, which is by far the most common case."""
    speed = config.FLEET_SPEED
    base = config.GUN_RANGE_BASE
    exponent = config.GUN_RANGE_EXPONENT
    attack_window = min(config.FLEET_GUN_RANGE_MULT * base * max(1.0, amount) ** exponent, distance) / speed
    defend_window = min(base * max(1.0, defenders) ** exponent, distance) / speed
    ships = float(amount)
    longest = max(attack_window, defend_window)
    if longest <= 0.0:
        return [ships], defenders
    step = longest / 8
    attack_rate = config.FLEET_VS_FLEET_PER_SHIP
    defend_rate = config.SYSTEM_VS_SYSTEM_PER_SHIP * config.DEFENDER_BONUS
    hit_k = config.HIT_K
    for index in range(8):
        before_arrival = longest - (index + 0.5) * step
        if ships <= 0.0:
            break
        lost = defenders * defend_rate * (ships / (ships + hit_k)) * step if before_arrival <= defend_window else 0.0
        if before_arrival <= attack_window:
            defenders = max(0.0, defenders - ships * attack_rate * (defenders / (defenders + hit_k)) * step)
        ships = max(0.0, ships - lost)
        if defenders <= 0.0:
            break
    return [ships], defenders


def engage(attackers, defenders):
    count = len(attackers)
    ships = [float(amount) for amount, _ in attackers]
    if defenders <= 0.0 or not count:
        return ships, max(0.0, defenders)
    if count == 1:
        return _duel(*attackers[0], defenders)
    speed = config.FLEET_SPEED
    base = config.GUN_RANGE_BASE
    exponent = config.GUN_RANGE_EXPONENT
    system_range = base * max(1.0, defenders) ** exponent
    attack_windows = []
    defend_windows = []
    for amount, distance in attackers:
        attack_windows.append(min(config.FLEET_GUN_RANGE_MULT * base * max(1.0, amount) ** exponent, distance) / speed)
        defend_windows.append(min(system_range, distance) / speed)
    longest = max(max(attack_windows), max(defend_windows))
    if longest <= 0.0:
        return ships, defenders
    steps = 8
    step = longest / steps
    attack_rate = config.FLEET_VS_FLEET_PER_SHIP
    defend_rate = config.SYSTEM_VS_SYSTEM_PER_SHIP * config.DEFENDER_BONUS
    hit_k = config.HIT_K
    for index in range(steps):
        before_arrival = longest - (index + 0.5) * step
        defender_hit = defenders / (defenders + hit_k)
        damage_to_defenders = 0.0
        damage_to_attackers = []
        for position in range(count):
            amount = ships[position]
            if amount <= 0.0:
                damage_to_attackers.append(0.0)
                continue
            if before_arrival <= attack_windows[position]:
                damage_to_defenders += amount * attack_rate * defender_hit * step
            if before_arrival <= defend_windows[position]:
                damage_to_attackers.append(defenders * defend_rate * (amount / (amount + hit_k)) * step)
            else:
                damage_to_attackers.append(0.0)
        defenders = max(0.0, defenders - damage_to_defenders)
        for position in range(count):
            ships[position] = max(0.0, ships[position] - damage_to_attackers[position])
        if defenders <= 0.0:
            break
    return ships, defenders


def route_length(systems, route):
    total = 0.0
    for index in range(len(route) - 1):
        total += systems[route[index]].pos.distance_to(systems[route[index + 1]].pos)
    return total


class SpareShips:
    """Ships each system can contribute to an attack, worked out only for systems a plan actually considers."""

    def __init__(self, planner, empire_id, prefs, threats, level):
        self.planner = planner
        self.empire_id = empire_id
        self.prefs = prefs
        self.threats = threats
        self.level = level
        self.commit = prefs.commitment(0.9)
        self._known = {}

    def __getitem__(self, system_id):
        extra = self._known.get(system_id)
        if extra is None:
            system = self.planner.galaxy.systems[system_id]
            extra = 0
            if system.ships >= 2.0:
                reserve = self.planner.safe_reserve(system, self.empire_id, self.prefs, self.threats, self.level)
                extra = max(0, int(min(system.ships * self.commit, system.ships - reserve)))
            self._known[system_id] = extra
        return extra


class Planner:
    def __init__(self, ai):
        self.ai = ai
        self.pending = {}
        self.round_inbound = None


    @property
    def galaxy(self):
        return self.ai.galaxy

    def begin_round(self):
        inbound = {}
        for fleet in self.galaxy.fleets:
            if fleet.is_missile:
                continue
            key = (fleet.target_id, fleet.owner_id)
            inbound[key] = inbound.get(key, 0.0) + fleet.ships
        self.round_inbound = inbound

    def end_round(self):
        self.round_inbound = None

    def inbound_to(self, target_id, owner_id):
        if self.round_inbound is None:
            return 0.0
        return self.round_inbound.get((target_id, owner_id), 0.0)

    def enemy_support(self, target, empire_id, level):
        owner = target.owner_id
        if owner is None:
            return 0.0
        galaxy = self.galaxy
        support = 0.0
        allied = galaxy.alliances.partners_for(owner)
        support += self.inbound_to(target.id, owner)
        for partner in allied:
            support += self.inbound_to(target.id, partner)
        if level["lockout"] and galaxy.empires[owner].command_lockout > 0.0:
            return support
        reach = 0.0
        systems = galaxy.systems
        for nid in galaxy.neighbors[target.id]:
            neighbor = systems[nid]
            if neighbor.owner_id == owner or (neighbor.owner_id in allied):
                reach += neighbor.ships
        return support + reach * level["reinforce"]

    def value_of(self, target, empire_id, prefs, ctx, level):
        galaxy = self.galaxy
        owner = target.owner_id
        base = target.production * 90.0 * 0.8
        if owner is None:
            value = base * 0.9 + config.AI_NEUTRAL_PRIORITY_BONUS * (0.5 + prefs.value("expansionism")) + config.PERSONALITY_NEUTRAL_BONUS * prefs.factor("neutral_priority") * 0.5
        else:
            value = base * 1.6
            enemy = galaxy.empires[owner]
            if galaxy.command.capital(owner) == target.id:
                bonus = 55.0 * level["capital"]
                if enemy.command_lockout > 0.0:
                    bonus *= 0.2
                value += bonus
            if level["lockout"] and enemy.command_lockout > 0.0:
                value *= 1.35
            value += config.PERSONALITY_OPPORTUNITY_BONUS * ctx["opportunity"](owner)
            if ctx["shared"] is not None and owner == ctx["shared"]:
                value += config.ALLIANCE_TARGET_BONUS * 0.6
            defection = galaxy.recent_defections.get((empire_id, target.id))
            if defection and defection[0] == owner:
                value += prefs.defection_bonus(galaxy.sim_time - defection[1])
        if target.hidden_nukes > 0:
            value += 14.0 * target.hidden_nukes
        return value

    def required_garrison(self, attackers, margin, ceiling):
        def holds(garrison):
            ships, remaining = engage(attackers, garrison)
            return remaining >= sum(ships) * margin
        if not holds(ceiling):
            return None
        low, high = 0.0, ceiling
        for _ in range(10):
            middle = (low + high) / 2.0
            if holds(middle):
                high = middle
            else:
                low = middle
        return high

    def safe_reserve(self, system, empire_id, prefs, threats, level):
        galaxy = self.galaxy
        systems = galaxy.systems
        row = galaxy.diplomacy.hostile_row(empire_id)
        attackers = []
        for nid in galaxy.neighbors[system.id]:
            node = systems[nid]
            if node.owner_id in row and node.ships > 2.0:
                attackers.append((node.ships * level["neighbor_weight"], system.pos.distance_to(node.pos)))
        incoming = threats.get(system.id, 0.0)
        if incoming > 0.0:
            attackers.append((incoming, 60.0))
        base = self.ai._local_reserve(system, prefs, incoming)
        if not attackers:
            return base
        attackers.sort(reverse=True)
        attackers = attackers[:3]
        needed = self.required_garrison(attackers, 1.05, system.ships)
        if needed is None:
            return base
        return max(base, min(system.ships, needed * level["hold"]))


    def collect_sources(self, target_id, empire_id, spare, depth, limit):
        galaxy = self.galaxy
        systems = galaxy.systems
        neighbors = galaxy.neighbors
        parents = {target_id: None}
        layer = [target_id]
        found = []
        for level_index in range(depth):
            following = []
            for node in layer:
                for nid in neighbors[node]:
                    if nid in parents:
                        continue
                    if systems[nid].owner_id != empire_id:
                        continue
                    parents[nid] = node
                    following.append(nid)
                    if spare[nid]:
                        route = [nid]
                        cursor = nid
                        while parents[cursor] is not None:
                            cursor = parents[cursor]
                            route.append(cursor)
                        found.append((nid, tuple(route)))
            layer = following
            if not layer:
                break
        scored = []
        for sid, route in found:
            distance = route_length(systems, route)
            scored.append((distance, sid, route))
        scored.sort()
        return scored[:limit]

    def plan_strike(self, target, empire_id, spare, level, ctx):
        systems = self.galaxy.systems
        sources = self.collect_sources(target.id, empire_id, spare, level["depth"], level["sources"])
        if not sources:
            return None
        defenders = target.ships + target.production * 12.0 + self.enemy_support(target, empire_id, level)
        margin = level["margin"]
        legs = []
        arrivals = []
        for distance, sid, route in sources:
            amount = spare[sid]
            legs.append([sid, amount, route, distance])
            arrivals.append((amount, systems[route[-2]].pos.distance_to(systems[route[-1]].pos)))
            if self.wins(arrivals, defenders, margin):
                break
        else:
            return None
        last = legs[-1]
        low, high = 1, last[1]
        while low < high:
            middle = (low + high) // 2
            trial = arrivals[:-1] + [(middle, arrivals[-1][1])]
            if self.wins(trial, defenders, margin):
                high = middle
            else:
                low = middle + 1
        last[1] = high
        arrivals[-1] = (high, arrivals[-1][1])
        ships, remaining = engage(arrivals, defenders)
        total = sum(amount for amount, _ in arrivals)
        return legs, total, remaining, total - sum(ships)

    def wins(self, arrivals, defenders, margin):
        ships, remaining = engage(arrivals, defenders)
        return sum(ships) > remaining * margin + 1.5

    def launch_legs(self, empire_id, legs, target_id):
        galaxy = self.galaxy
        systems = galaxy.systems
        speed = config.FLEET_SPEED
        now = galaxy.sim_time
        etas = [distance / speed for _, _, _, distance in legs]
        longest = max(etas)
        pending = self.pending.setdefault(empire_id, [])
        for (sid, amount, route, distance), eta in zip(legs, etas):
            delay = longest - eta
            if delay < 0.75:
                if galaxy._launch_exact(sid, target_id, amount, route):
                    key = (target_id, empire_id)
                    if self.round_inbound is not None:
                        self.round_inbound[key] = self.round_inbound.get(key, 0.0) + amount
            else:
                pending.append((now + delay, sid, target_id, amount, route, now))

    def release_pending(self, empire_id):
        entries = self.pending.get(empire_id)
        if not entries:
            return
        galaxy = self.galaxy
        systems = galaxy.systems
        now = galaxy.sim_time
        keep = []
        for entry in entries:
            due, sid, target_id, amount, route, created = entry
            target = systems[target_id]
            source = systems[sid]
            if now - created > 40.0 or source.owner_id != empire_id or not galaxy.diplomacy.can_target(empire_id, target.owner_id):
                continue
            if due > now:
                keep.append(entry)
                continue
            amount = int(min(amount, source.ships))
            if amount < 1:
                continue
            galaxy._launch_exact(sid, target_id, amount, route)
        self.pending[empire_id] = keep

    def execute(self, empire_id, front_lines):
        ai = self.ai
        galaxy = self.galaxy
        level = LEVELS[max(1, min(2, ai.level(empire_id)))]
        prefs = ai.preferences(empire_id)
        self.release_pending(empire_id)
        systems = galaxy.systems
        threats = ai._incoming_threats(empire_id)
        spare = SpareShips(self, empire_id, prefs, threats, level)
        shared = galaxy.alliances.enemy_for(empire_id)
        own_power = galaxy.empire_ship_count(empire_id)

        @cache
        def opportunity(enemy_id):
            return prefs.opportunity(galaxy.empire_ship_count(enemy_id), own_power, galaxy.empires[enemy_id].happiness)

        ctx = {"shared": shared, "opportunity": opportunity}
        budget = prefs.expansion_budget(config.AI_MAX_EXPANSIONS_PER_TICK)
        candidates = {}
        for _, foreign in galaxy.territory.of(empire_id).border:
            for node in foreign:
                nid = node.id
                if nid in candidates or not galaxy.diplomacy.can_target(empire_id, node.owner_id):
                    continue
                if ai.attack_cooldowns.get((empire_id, nid), 0.0) > 0.0:
                    continue
                if self.inbound_to(nid, empire_id) > 0.0:
                    continue
                candidates[nid] = node
        if not candidates:
            return
        scored = []
        for nid, node in candidates.items():
            value = self.value_of(node, empire_id, prefs, ctx, level)
            scored.append((value / (node.ships + 12.0), nid, value))
        scored.sort(reverse=True)
        used = set()
        launched = 0
        plans = []
        for _, nid, value in scored[: level["candidates"]]:
            node = systems[nid]
            plan = self.plan_strike(node, empire_id, spare, level, ctx)
            if plan is None:
                continue
            legs, total, residual, shot = plan
            kills = node.ships - residual if node.owner_id is not None else 0.0
            net = value + kills - 2.0 * residual - shot
            if net <= 0.0 and node.owner_id is not None:
                continue
            if net <= -value * 0.5:
                continue
            plans.append((net / math.sqrt(total + 4.0), net, nid, legs))
        plans.sort(key=lambda entry: -entry[0])
        for _, _, nid, legs in plans:
            if launched >= budget:
                break
            if any(sid in used for sid, _, _, _ in legs):
                continue
            self.launch_legs(empire_id, legs, nid)
            ai.attack_cooldowns[empire_id, nid] = config.AI_COOLDOWN * prefs.factor("cooldown")
            launched += 1
            for sid, _, _, _ in legs:
                used.add(sid)
