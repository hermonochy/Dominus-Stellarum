from collections import defaultdict
import math

from . import config


class Diplomacy:
    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.base = {}
        self.values = {}
        self.losses = {}
        self.totals = {"military": {}, "territory": {}}
        self.gains = {"military": {}, "territory": {}}
        self.active = False
        self.dirty = set()

    @staticmethod
    def key(first, second):
        return (first, second) if first < second else (second, first)

    @staticmethod
    def clamp(value):
        return max(-100.0, min(100.0, float(value)))

    def initialize(self, indices, roster=None):
        self.base.clear()
        self.values.clear()
        self.losses.clear()
        self.dirty.clear()
        self.active = False
        self.totals = {"military": {}, "territory": {}}
        self.gains = {"military": {}, "territory": {}}
        matrix = config.DIPLOMACY_INITIAL_MATRIX
        for a, first in enumerate(indices):
            for b in range(a + 1, len(indices)):
                second = indices[b]
                value = matrix[min(first, second)][max(first, second)] if max(first, second) < len(matrix) else config.DIPLOMACY_DEFAULT_RELATION
                if roster is not None:
                    value = roster.relationship(first, second)
                self.base[a, b] = self.values[a, b] = self.clamp(min(config.ALLIANCE_THRESHOLD, value))

    def relationship(self, first, second):
        if first is None or second is None:
            return 0.0
        if first == second:
            return 100.0
        return self.values.get(self.key(first, second), config.DIPLOMACY_DEFAULT_RELATION)

    def hostile(self, first, second):
        return first is not None and second is not None and first != second and self.values.get((first, second) if first < second else (second, first), config.DIPLOMACY_DEFAULT_RELATION) < 0.0

    def can_target(self, first, second):
        return second is None or self.hostile(first, second)

    def _refresh(self, first, second):
        pair = self.key(first, second)
        base = self.base.get(pair, config.DIPLOMACY_DEFAULT_RELATION)
        remaining = 1.0
        for kind, weight in (("military", config.DIPLOMACY_MILITARY_WEIGHT), ("territory", config.DIPLOMACY_TERRITORY_WEIGHT)):
            severity = max(self.losses.get((kind, first, second), (0, 0, 0))[2], self.losses.get((kind, second, first), (0, 0, 0))[2])
            if weight > 0:
                remaining *= (1.0 - severity) ** weight
        value = self.clamp(-100.0 + (base + 100.0) * remaining)
        if remaining > 0 and value <= -100.0 and base > -100.0:
            value = -99.999999
        self.values[pair] = min(self.values.get(pair, base), value)

    def set_relationship(self, first, second, value):
        if first == second:
            return
        pair = self.key(first, second)
        alliances = getattr(self.galaxy, "alliances", None)
        if alliances is None or pair not in alliances.active:
            value = min(config.ALLIANCE_THRESHOLD, value)
        self.base[pair] = self.values[pair] = self.clamp(value)
        self.dirty.discard(pair)
        for kind in ("military", "territory"):
            self.losses.pop((kind, first, second), None)
            self.losses.pop((kind, second, first), None)

    def aggression(self, first, second):
        if first is None or second is None or first == second or self.hostile(first, second):
            return False
        pair = self.key(first, second)
        alliances = getattr(self.galaxy, "alliances", None)
        if alliances is not None:
            alliances.break_alliance(first, second)
        self.base[pair] = min(self.base.get(pair, config.DIPLOMACY_DEFAULT_RELATION), -max(0.01, abs(config.DIPLOMACY_AGGRESSION_FLOOR)))
        self._refresh(first, second)
        return True

    def route_allowed(self, empire_id, route):
        return all(self.galaxy.systems[sid].owner_id in (None, empire_id) or self.hostile(empire_id, self.galaxy.systems[sid].owner_id) for sid in route[1:])

    def order_aggression(self, empire_id, route):
        for owner in {self.galaxy.systems[sid].owner_id for sid in route[1:]}:
            self.aggression(empire_id, owner)

    def sync(self):
        military = defaultdict(float)
        territory = defaultdict(float)
        for system in self.galaxy.systems:
            if system.owner_id is not None:
                military[system.owner_id] += system.ships
                territory[system.owner_id] += 1
        for fleet in self.galaxy.fleets:
            if not fleet.is_missile:
                military[fleet.owner_id] += fleet.ships
        for empire in self.galaxy.empires:
            military[empire.id] += empire.escorts
            territory[empire.id] += 0
        for kind, counts in (("military", military), ("territory", territory)):
            previous = self.totals[kind]
            for owner, total in counts.items():
                if owner in previous:
                    gain = max(0.0, total - previous[owner])
                    self.gains[kind][owner] = self.gains[kind].get(owner, 0.0) + gain
            self.totals[kind] = dict(counts)

    def begin(self):
        self.sync()
        self.active = True

    def flush(self):
        for first, second in self.dirty:
            self._refresh(first, second)
        self.dirty.clear()

    def end(self):
        self.flush()
        self.active = False

    def damage(self, kind, attacker, victim, amount):
        if victim is None or amount <= 0:
            return
        counts = self.totals[kind]
        before = max(amount, counts.get(victim, 0.0))
        counts[victim] = max(0.0, before - amount)
        if attacker is None or attacker == victim:
            return
        alliances = getattr(self.galaxy, "alliances", None)
        if alliances is not None and alliances.allied(attacker, victim):
            self.aggression(attacker, victim)
        key = (kind, attacker, victim)
        gain = self.gains[kind].get(victim, 0.0)
        outstanding, prior_gain, peak = self.losses.get(key, (0.0, gain, 0.0))
        outstanding = max(0.0, outstanding - max(0.0, gain - prior_gain))
        severity = (outstanding + amount) / (outstanding + before)
        if math.isclose(amount, before, rel_tol=1e-12, abs_tol=1e-9):
            severity = 1.0
        else:
            severity = min(math.nextafter(1.0, 0.0), severity)
        self.losses[key] = (outstanding + amount, gain, max(peak, min(1.0, severity)))
        if severity > peak:
            if self.active:
                self.dirty.add(self.key(attacker, victim))
            else:
                self._refresh(attacker, victim)

    def military_loss(self, attacker, victim, amount):
        self.damage("military", attacker, victim, amount)

    def _gain(self, kind, owner, amount):
        if owner is None or amount <= 0:
            return
        self.totals[kind][owner] = self.totals[kind].get(owner, 0.0) + amount
        self.gains[kind][owner] = self.gains[kind].get(owner, 0.0) + amount

    def conquest(self, attacker, victim, count=1):
        if attacker == victim:
            return
        self.damage("territory", attacker, victim, count)
        self._gain("territory", attacker, count)
        tracker = getattr(self.galaxy, "achievements", None)
        if tracker is not None:
            tracker.territory_changed(attacker, victim, count)
        alliances = getattr(self.galaxy, "alliances", None)
        if alliances is not None:
            alliances.mark_territory_changed()

    def defection(self, attacker, victim, systems):
        if self.galaxy is not None:
            for system in systems:
                self.galaxy.recent_defections[victim, system.id] = (attacker, self.galaxy.sim_time)
        self.conquest(attacker, victim, len(systems))
        ships = sum(system.ships for system in systems)
        self.military_loss(None, victim, ships)
        self._gain("military", attacker, ships)

    def add_rebel(self, rebel_id, parent_id):
        self.flush()
        for empire in self.galaxy.empires:
            if empire.id == rebel_id:
                continue
            value = config.DIPLOMACY_REBEL_PARENT_RELATION if empire.id == parent_id else -self.relationship(parent_id, empire.id)
            pair = self.key(rebel_id, empire.id)
            self.base[pair] = self.values[pair] = self.clamp(min(config.ALLIANCE_THRESHOLD, value))

    def snapshot(self):
        self.flush()
        return {"base": self.base, "values": self.values, "losses": self.losses, "totals": self.totals, "gains": self.gains}

    def restore(self, state, indices, roster=None):
        self.initialize(indices, roster)
        if state:
            for name in ("base", "values", "losses", "totals", "gains"):
                setattr(self, name, state[name])
        else:
            for empire in self.galaxy.empires:
                for other in self.galaxy.empires[:empire.id]:
                    pair = self.key(empire.id, other.id)
                    self.base.setdefault(pair, config.DIPLOMACY_DEFAULT_RELATION)
                    self.values.setdefault(pair, self.base[pair])
            self.sync()
