import math

from . import config
from .models import Headcount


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
        self.version = 0
        self._rows = {}
        self._rows_stamp = None
        self._allowed = {}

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
        self.version += 1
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

    def _store(self, pair, value):
        old = self.values.get(pair, config.DIPLOMACY_DEFAULT_RELATION)
        self.values[pair] = value
        if (old < 0.0) != (value < 0.0):
            self.version += 1

    def hostile_row(self, empire_id):
        if self._rows_stamp != self.version:
            self._rows = {}
            self._allowed = {}
            self._rows_stamp = self.version
        row = self._rows.get(empire_id)
        if row is None:
            values = self.values
            default = config.DIPLOMACY_DEFAULT_RELATION
            row = self._rows[empire_id] = frozenset([
                other for other in [empire.id for empire in self.galaxy.living]
                if other != empire_id and values.get((empire_id, other) if empire_id < other else (other, empire_id), default) < 0.0
            ])
        return row

    def allowed_row(self, empire_id):
        self.hostile_row(empire_id)
        allowed = self._allowed.get(empire_id)
        if allowed is None:
            allowed = self._allowed[empire_id] = self._rows[empire_id] | {empire_id, None}
        return allowed

    def hostile(self, first, second):
        if self._rows_stamp == self.version:
            row = self._rows.get(first)
            if row is not None:
                return second in row
        if first is None or second is None or first == second:
            return False
        return second in self.hostile_row(first)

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
        self._store(pair, min(self.values.get(pair, base), value))

    def set_relationship(self, first, second, value):
        if first == second:
            return
        pair = self.key(first, second)
        alliances = getattr(self.galaxy, "alliances", None)
        if alliances is None or pair not in alliances.active:
            value = min(config.ALLIANCE_THRESHOLD, value)
        value = self.clamp(value)
        self.base[pair] = value
        self._store(pair, value)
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
        allowed = self.allowed_row(empire_id)
        systems = self.galaxy.systems
        return all([systems[sid].owner_id in allowed for sid in route[1:]])

    def order_aggression(self, empire_id, route):
        for owner in {self.galaxy.systems[sid].owner_id for sid in route[1:]}:
            self.aggression(empire_id, owner)

    def sync(self, headcount=None):
        galaxy = self.galaxy
        military, territory = (headcount or Headcount(galaxy)).powers(galaxy.living)
        for kind, counts in (("military", military), ("territory", territory)):
            previous = self.totals[kind]
            gains = self.gains[kind]
            for owner, total in counts.items():
                if owner in previous:
                    gains[owner] = gains.get(owner, 0.0) + max(0.0, total - previous[owner])
            self.totals[kind] = counts

    def forget_fallen(self):
        """Drop every record involving an empire that no longer exists; they can never matter again."""
        living = {empire.id for empire in self.galaxy.living}
        for name in ("base", "values"):
            setattr(self, name, {pair: value for pair, value in getattr(self, name).items() if pair[0] in living and pair[1] in living})
        self.losses = {key: value for key, value in self.losses.items() if key[1] in living and key[2] in living}
        for records in (self.totals, self.gains):
            for kind in records:
                records[kind] = {owner: value for owner, value in records[kind].items() if owner in living}

    def begin(self, headcount=None):
        self.sync(headcount)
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
        for empire in self.galaxy.living:
            if empire.id == rebel_id:
                continue
            value = config.DIPLOMACY_REBEL_PARENT_RELATION if empire.id == parent_id else -self.relationship(parent_id, empire.id)
            pair = self.key(rebel_id, empire.id)
            value = self.clamp(min(config.ALLIANCE_THRESHOLD, value))
            self.base[pair] = value
            self._store(pair, value)
        self.version += 1

    def snapshot(self):
        self.flush()
        return {"base": self.base, "values": self.values, "losses": self.losses, "totals": self.totals, "gains": self.gains}

    def restore(self, state, indices, roster=None):
        self.initialize(indices, roster)
        if state:
            for name in ("base", "values", "losses", "totals", "gains"):
                setattr(self, name, state[name])
            self.forget_fallen()
            self.version += 1
        else:
            for empire in self.galaxy.empires:
                for other in self.galaxy.empires[:empire.id]:
                    pair = self.key(empire.id, other.id)
                    self.base.setdefault(pair, config.DIPLOMACY_DEFAULT_RELATION)
                    self.values.setdefault(pair, self.base[pair])
            self.version += 1
            self.sync()
