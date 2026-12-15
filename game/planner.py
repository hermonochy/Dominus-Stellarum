import math

from . import config

LEVELS = {
    1: {"depth": 1, "sources": 2, "margin": 1.22, "reinforce": 0.35, "chains": False, "chain_depth": 0, "capital": 0.6, "lockout": False, "candidates": 24, "chain_interval": 0.0, "neighbor_weight": 0.5, "hold": 0.6},
    2: {"depth": 3, "sources": 6, "margin": 1.1, "reinforce": 0.2, "chains": True, "chain_depth": 4, "capital": 1.0, "lockout": True, "candidates": 40, "chain_interval": 3.0, "neighbor_weight": 0.7, "hold": 1.0},
}


def approach_damage(attackers, defenders):
    if defenders <= 0.0 or not attackers:
        return 0.0
    speed = config.FLEET_SPEED
    times = []
    longest = 0.0
    for ships, distance in attackers:
        window = min(0.5 * config.GUN_RANGE_BASE * max(1.0, ships) ** config.GUN_RANGE_EXPONENT, distance) / speed
        times.append(window)
        if window > longest:
            longest = window
    if longest <= 0.0:
        return defenders
    steps = 6
    step = longest / steps
    rate = config.FLEET_VS_FLEET_PER_SHIP
    hit_k = config.HIT_K
    for index in range(steps):
        before_arrival = longest - (index + 0.5) * step
        power = 0.0
        for (ships, _), window in zip(attackers, times):
            if before_arrival <= window:
                power += ships
        if power <= 0.0:
            continue
        defenders -= power * rate * (defenders / (defenders + hit_k)) * step
        if defenders <= 0.0:
            return 0.0
    return defenders


def route_length(systems, route):
    total = 0.0
    for index in range(len(route) - 1):
        total += systems[route[index]].pos.distance_to(systems[route[index + 1]].pos)
    return total


class Planner:
    def __init__(self, ai):
        self.ai = ai
        self.pending = {}
        self.chain_clock = {}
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
            value += config.PERSONALITY_OPPORTUNITY_BONUS * ctx["opportunity"].get(owner, 0.0)
            if ctx["shared"] is not None and owner == ctx["shared"]:
                value += config.ALLIANCE_TARGET_BONUS * 0.6
            defection = galaxy.recent_defections.get((empire_id, target.id))
            if defection and defection[0] == owner:
                value += prefs.defection_bonus(galaxy.sim_time - defection[1])
        if target.hidden_nukes > 0:
            value += 14.0 * target.hidden_nukes
        return value

    def required_garrison(self, attackers, margin, ceiling):
        total = sum(ships for ships, _ in attackers)
        if total <= 0.0:
            return 0.0
        low, high = 0.0, ceiling
        if approach_damage(attackers, high) < total * margin:
            return None
        for _ in range(10):
            middle = (low + high) / 2.0
            if approach_damage(attackers, middle) >= total * margin:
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

    def spare_map(self, empire_id, prefs, owned, threats, level):
        spare = {}
        commit = prefs.commitment(0.9)
        for system in owned:
            if system.ships < 2.0:
                continue
            reserve = self.safe_reserve(system, empire_id, prefs, threats, level)
            extra = int(min(system.ships * commit, system.ships - reserve))
            if extra >= 1:
                spare[system.id] = extra
        return spare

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
                    if nid in spare:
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
        growth = target.production * 12.0
        defenders = target.ships + growth
        defenders += self.enemy_support(target, empire_id, level)
        margin = level["margin"]
        legs = []
        total = 0.0
        arrivals = []
        for distance, sid, route in sources:
            amount = spare[sid]
            legs.append([sid, amount, route, distance])
            total += amount
            final_leg = systems[route[-2]].pos.distance_to(systems[route[-1]].pos)
            arrivals.append((amount, final_leg))
            remaining_defenders = approach_damage(arrivals, defenders)
            if total > remaining_defenders * margin + 1.5:
                break
        else:
            return None
        remaining_defenders = approach_damage(arrivals, defenders)
        need = remaining_defenders * margin + 1.5
        excess = total - need
        last = legs[-1]
        trim = min(last[1] - 1, int(excess))
        if trim > 0 and len(legs) >= 1:
            last[1] -= trim
            arrivals[-1] = (last[1], arrivals[-1][1])
            total -= trim
            if total <= approach_damage(arrivals, defenders) * margin + 1.5:
                last[1] += trim
                total += trim
                arrivals[-1] = (last[1], arrivals[-1][1])
        return legs, total, approach_damage(arrivals, defenders)

    def plan_chains(self, empire_id, prefs, spare, level, ctx):
        galaxy = self.galaxy
        systems = galaxy.systems
        neighbors = galaxy.neighbors
        diplomacy = galaxy.diplomacy
        cooldowns = self.ai.attack_cooldowns
        margin = level["margin"]
        depth_limit = level["chain_depth"]
        best = None
        bases = sorted(spare, key=lambda sid: -spare[sid])[:6]
        for base_id in bases:
            amount = spare[base_id]
            if amount < 8:
                continue
            stack = [((base_id,), 0.0)]
            while stack:
                path, gained = stack.pop()
                tail = systems[path[-1]]
                for nid in neighbors[tail.id]:
                    if nid in path:
                        continue
                    node = systems[nid]
                    if node.owner_id == empire_id or not diplomacy.can_target(empire_id, node.owner_id):
                        continue
                    if cooldowns.get((empire_id, nid), 0.0) > 0.0:
                        continue
                    garrison = node.ships + node.production * 8.0 + self.enemy_support(node, empire_id, level)
                    after = approach_damage([(amount, tail.pos.distance_to(node.pos))], garrison)
                    if amount <= after * margin + 1.5:
                        continue
                    value = self.value_of(node, empire_id, prefs, ctx, level)
                    killed = garrison - after if node.owner_id is not None else 0.0
                    if len(path) >= 2:
                        score = gained + value + killed - 2.0 * after
                        if best is None or score > best[0]:
                            best = (score, base_id, path + (nid,), amount)
                    if len(path) < depth_limit and amount > after * (margin + 0.15) + 2.0:
                        stack.append((path + (nid,), gained + value + killed))
        return best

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
        owned = galaxy.owned_systems(empire_id)
        if not owned:
            return
        systems = galaxy.systems
        neighbors = galaxy.neighbors
        threats = ai._incoming_threats(empire_id)
        spare = self.spare_map(empire_id, prefs, owned, threats, level)
        if not spare:
            return
        shared = galaxy.alliances.enemy_for(empire_id)
        own_power = galaxy.empire_ship_count(empire_id)
        hostile_row = galaxy.diplomacy.hostile_row(empire_id)
        opportunity = {}
        for enemy_id in hostile_row:
            enemy = galaxy.empires[enemy_id]
            opportunity[enemy_id] = prefs.opportunity(galaxy.empire_ship_count(enemy_id), own_power, enemy.happiness)
        ctx = {"shared": shared, "opportunity": opportunity}
        budget = prefs.expansion_budget(config.AI_MAX_EXPANSIONS_PER_TICK)
        candidates = {}
        for system in owned:
            for nid in neighbors[system.id]:
                if nid in candidates:
                    continue
                node = systems[nid]
                if node.owner_id == empire_id or not galaxy.diplomacy.can_target(empire_id, node.owner_id):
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
            legs, total, residual = plan
            kills = node.ships - residual if node.owner_id is not None else 0.0
            net = value + kills - 2.0 * residual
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
        if level["chains"] and launched < budget:
            now = galaxy.sim_time
            if now >= self.chain_clock.get(empire_id, 0.0):
                self.chain_clock[empire_id] = now + level["chain_interval"]
                remaining = {sid: amount for sid, amount in spare.items() if sid not in used}
                best = self.plan_chains(empire_id, prefs, remaining, level, ctx)
                if best is not None and best[0] > 0.0:
                    _, base_id, path, amount = best
                    if galaxy._launch_exact(base_id, path[-1], amount, path):
                        for nid in path[1:]:
                            ai.attack_cooldowns[empire_id, nid] = config.AI_COOLDOWN * prefs.factor("cooldown")
