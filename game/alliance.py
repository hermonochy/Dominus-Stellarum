from collections import defaultdict
from itertools import combinations

from . import config


class AllianceDirector:
    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.reset()

    def reset(self):
        self.active = {}
        self.by_empire = {}
        self.pending = {}
        self.rejected = {}
        self.cooldowns = {}
        self.notices = []
        self.notice_participants = {}
        self.access_lost_since = {}
        self.next_check = 0.0
        self.frontiers = {}
        self.frontiers_dirty = True
        self.version = 0

    @property
    def diplomacy(self):
        return self.galaxy.diplomacy

    def alive(self, empire):
        return 0 <= empire < len(self.galaxy.empires) and self.galaxy.empires[empire].alive

    def human(self, empire):
        return empire == config.PLAYER_ID and not self.galaxy.player_succession_complete

    def name(self, empire):
        return self.galaxy.empires[empire].name

    def finished(self):
        return sum(empire.alive for empire in self.galaxy.empires) <= 1

    def notifications_allowed(self):
        return not self.finished() and self.human(config.PLAYER_ID) and self.alive(config.PLAYER_ID) and self.galaxy.command.can_order(config.PLAYER_ID)

    def _notice_participants_valid(self, participants):
        territory = self.diplomacy.totals["territory"]
        return all(self.alive(i) and territory.get(i, 0) > 0 for i in participants)

    def notice_valid(self, message):
        participants = self.notice_participants.get(message)
        return bool(participants and self.notifications_allowed() and self._notice_participants_valid(participants))

    def prune_notices(self):
        if not self.notifications_allowed():
            self.notices.clear()
            self.notice_participants.clear()
            return
        invalid = [message for message, participants in self.notice_participants.items() if not self._notice_participants_valid(participants)]
        for message in invalid:
            del self.notice_participants[message]
        self.notices[:] = [message for message in self.notices if message in self.notice_participants]

    def release_notice(self, message):
        if message not in self.notices:
            self.notice_participants.pop(message, None)

    def notify(self, participants, message):
        if config.PLAYER_ID in participants and self.notifications_allowed() and self._notice_participants_valid(participants):
            self.notice_participants[message] = tuple(participants)
            self.notices.append(message)

    def clear_finished(self):
        if not self.finished():
            return False
        for pair in tuple(self.active):
            self.dissolve(pair, announce=False)
        if self.pending:
            self.pending.clear()
            self.version += 1
        self.notices.clear()
        self.notice_participants.clear()
        return True

    def pair(self, a, b):
        return self.diplomacy.key(a, b)

    def allied(self, a, b):
        return a is not None and b is not None and self.alive(a) and self.alive(b) and self.pair(a, b) in self.active and self.diplomacy.relationship(a, b) > config.ALLIANCE_THRESHOLD

    def enemy_for(self, empire):
        partners = self.by_empire.get(empire, {})
        return next(iter(partners.values()), None)

    def partners_for(self, empire):
        return tuple(sorted(self.by_empire.get(empire, {})))

    def _compatible(self, a, b, enemy):
        return (self.pair(a, b) not in self.active
                and self.enemy_for(a) in (None, enemy)
                and self.enemy_for(b) in (None, enemy))

    def _register(self, pair, enemy):
        a, b = pair
        self.active[pair] = enemy
        self.by_empire.setdefault(a, {})[b] = enemy
        self.by_empire.setdefault(b, {})[a] = enemy

    def mark_territory_changed(self):
        self.frontiers_dirty = True

    def _refresh_frontiers(self):
        borders = defaultdict(set)
        for a, b in self.galaxy.edges:
            first = self.galaxy.systems[a].owner_id
            second = self.galaxy.systems[b].owner_id
            if first is not None and second is not None and first != second:
                borders[first].add(second)
                borders[second].add(first)
        self.frontiers = dict(borders)
        self.frontiers_dirty = False

    def _powers(self, fresh=False):
        if fresh:
            military, territory = defaultdict(float), defaultdict(float)
            for system in self.galaxy.systems:
                if system.owner_id is not None:
                    military[system.owner_id] += system.ships
                    territory[system.owner_id] += 1
            for fleet in self.galaxy.fleets:
                if not fleet.is_missile:
                    military[fleet.owner_id] += fleet.ships
            for empire in self.galaxy.empires:
                military[empire.id] += empire.escorts
        else:
            military = self.diplomacy.totals["military"]
            territory = self.diplomacy.totals["territory"]
        living = [e.id for e in self.galaxy.empires if e.alive]
        ships = max(1.0, sum(military.get(i, 0) for i in living))
        systems = max(1.0, sum(territory.get(i, 0) for i in living))
        power = {i: config.ALLIANCE_MILITARY_WEIGHT * military.get(i, 0) / ships + config.ALLIANCE_TERRITORY_WEIGHT * territory.get(i, 0) / systems for i in living}
        return power, territory

    def _ratios(self, a, b, enemy, power):
        first, second, threat = (power.get(i, 0.0) for i in (a, b, enemy))
        return threat / max(first, second, 1e-12), threat / max(first + second, 1e-12)

    def _shared_access(self, a, b, enemy):
        return enemy in self.frontiers.get(a, ()) and enemy in self.frontiers.get(b, ())

    def _necessary(self, a, b, enemy, data, forming, require_access=True):
        if len({a, b, enemy}) != 3 or not all(self.alive(i) for i in (a, b, enemy)):
            return False
        power, territory = data
        if not all(territory.get(i, 0) > 0 for i in (a, b, enemy)):
            return False
        if not self.diplomacy.hostile(a, enemy) or not self.diplomacy.hostile(b, enemy):
            return False
        if require_access and not self._shared_access(a, b, enemy):
            return False
        individual, combined = self._ratios(a, b, enemy, power)
        if forming:
            return individual >= config.ALLIANCE_FORM_RATIO and combined >= config.ALLIANCE_FORM_COMBINED_RATIO
        return individual > config.ALLIANCE_END_RATIO and combined > config.ALLIANCE_END_COMBINED_RATIO

    def _committed_aggression(self, a, b):
        for fleet in self.galaxy.fleets:
            if fleet.owner_id not in (a, b) or not fleet.aggressive_order:
                continue
            other = b if fleet.owner_id == a else a
            if fleet.is_missile:
                target = self.galaxy.systems[fleet.target_id]
                radius = config.NUCLEAR_EFFECT_RADIUS
                if any(s.owner_id == other for s in self.galaxy._nearby_systems(target.pos, radius)):
                    return True
            elif any(self.galaxy.systems[sid].owner_id == other for sid in fleet.route[fleet.route_index:]):
                return True
        for owner, other in ((a, b), (b, a)):
            ship = self.galaxy.command.get(owner)
            if ship and ship.aggressive_order and any(self.galaxy.systems[sid].owner_id == other for sid in ship.route[ship.route_index:]):
                return True
        return False

    def _eligible(self, a, b, enemy, data, check_orders=True):
        return (self._compatible(a, b, enemy)
                and self._necessary(a, b, enemy, data, True)
                and self.diplomacy.relationship(a, b) >= config.ALLIANCE_MIN_RELATION
                and (not check_orders or not self._committed_aggression(a, b)))

    def _score(self, a, b, enemy, data):
        individual, combined = self._ratios(a, b, enemy, data[0])
        pressure = min(1.0, max(0.0, (individual - 1.0) / max(0.01, config.ALLIANCE_FORM_RATIO - 1.0) * 0.7))
        pressure = (pressure + min(1.0, combined)) / 2.0
        trust = (self.diplomacy.relationship(a, b) + 100.0) / 200.0
        opposition = min(1.0, max(0.0, -self.diplomacy.relationship(a, enemy) / 100.0))
        personality = self.galaxy.empires[a].personality["diplomatic_tendency"] / 100.0
        return (config.ALLIANCE_SCORE_PRESSURE * pressure + config.ALLIANCE_SCORE_TRUST * trust
                + config.ALLIANCE_SCORE_OPPOSITION * opposition + config.ALLIANCE_SCORE_PERSONALITY * personality)

    def _blocked(self, a, b, enemy):
        key = (*self.pair(a, b), enemy)
        now = self.galaxy.sim_time
        if now < self.cooldowns.get(key, 0.0):
            return True
        when = self.rejected.get(key)
        return when is not None and (not self.human(a) or now < when + config.ALLIANCE_RETRY_DELAY)

    def _busy(self, empire):
        return any(empire in pair for pair in self.pending)

    def candidate(self, a, b, data=None):
        if self.finished() or a == b or not self.alive(a) or not self.alive(b) or self._busy(a) or self._busy(b):
            return None
        if data is None:
            self._refresh_frontiers()
            data = self._powers(True)
        candidates = self.frontiers.get(a, set()) & self.frontiers.get(b, set())
        eligible = [enemy for enemy in candidates if not self._blocked(a, b, enemy) and self._eligible(a, b, enemy, data)]
        return max(eligible, key=lambda enemy: (self._score(a, b, enemy, data), -enemy), default=None)

    def request(self, a, b, enemy=None, data=None):
        if self.finished() or a == b or not self.alive(a) or not self.alive(b) or self._busy(a) or self._busy(b):
            return False, "An alliance request is already pending or unavailable."
        if data is None:
            self._refresh_frontiers()
            data = self._powers(True)
        if enemy is None:
            enemy = self.candidate(a, b, data)
        if enemy is None or self._blocked(a, b, enemy) or not self._eligible(a, b, enemy, data):
            return False, "No eligible shared enemy or alliance partner."
        if not self.human(a) and self._score(a, b, enemy, data) < config.ALLIANCE_REQUEST_SCORE:
            return False, "The requesting empire is unwilling to cooperate."
        pair = self.pair(a, b)
        self.pending[pair] = (a, b, enemy)
        self.version += 1
        if self.human(b):
            return True, f"{self.name(a)} requests an alliance against {self.name(enemy)}."
        accepted = self._score(b, a, enemy, data) >= config.ALLIANCE_ACCEPT_SCORE
        return self.respond(b, a, accepted, data)

    def respond(self, recipient, requester, accept, data=None):
        if self.clear_finished():
            return False, "The campaign has ended."
        pair = self.pair(recipient, requester)
        request = self.pending.get(pair)
        if request is None or request[:2] != (requester, recipient):
            return False, "This alliance request is no longer available."
        a, b, enemy = self.pending.pop(pair)
        self.version += 1
        if data is None:
            self._refresh_frontiers()
            data = self._powers(True)
        if not all(self.alive(i) and data[1].get(i, 0) > 0 for i in request):
            return False, "This alliance request is no longer available."
        if not accept:
            self.rejected[(*pair, enemy)] = self.galaxy.sim_time
            message = (f"Alliance refused: {self.name(b)} declined your request against {self.name(enemy)}."
                       if self.human(a) else f"{self.name(b)} declined {self.name(a)}'s alliance request.")
            self.notify((a, b, enemy), message)
            return False, message
        if not self._eligible(a, b, enemy, data):
            message = f"Alliance request from {self.name(a)} expired: circumstances changed."
            self.notify((a, b, enemy), message)
            return False, message
        self._register(pair, enemy)
        if config.PLAYER_ID in pair:
            self.galaxy.achievements.award("alliance")
        self.diplomacy.set_relationship(a, b, min(100.0, max(config.ALLIANCE_THRESHOLD + 0.01, config.ALLIANCE_RELATION)))
        message = f"{self.name(a)} and {self.name(b)} allied against {self.name(enemy)}."
        self.notify((a, b, enemy), message)
        return True, message

    def incoming(self):
        if not self.notifications_allowed():
            return None
        return next((request for request in self.pending.values() if request[1] == config.PLAYER_ID and self._notice_participants_valid(request)), None)

    def request_for(self, a, b):
        request = self.pending.get(self.pair(a, b))
        return request if request and self._notice_participants_valid(request) and not self.finished() else None

    def _remove(self, pair):
        enemy = self.active.pop(pair)
        self.access_lost_since.pop(pair, None)
        for empire, partner in (pair, pair[::-1]):
            partners = self.by_empire[empire]
            partners.pop(partner, None)
            if not partners:
                del self.by_empire[empire]
        self.version += 1
        self.cooldowns[(*pair, enemy)] = self.galaxy.sim_time + config.ALLIANCE_RETRY_DELAY
        return enemy

    def break_alliance(self, attacker, victim):
        pair = self.pair(attacker, victim)
        if pair not in self.active:
            return False
        enemy = self._remove(pair)
        self.rejected[(*pair, enemy)] = self.galaxy.sim_time
        self.diplomacy.set_relationship(*pair, min(self.diplomacy.relationship(*pair), -max(0.01, abs(config.DIPLOMACY_AGGRESSION_FLOOR))))
        self.notify((*pair, enemy), f"{self.name(attacker)} broke its alliance with {self.name(victim)}.")
        return True

    def dissolve(self, pair, announce=True):
        enemy = self._remove(pair)
        self.diplomacy.set_relationship(*pair, min(config.ALLIANCE_THRESHOLD - 0.01, max(0.01, config.ALLIANCE_END_RELATION)))
        if announce:
            self.notify((*pair, enemy), f"Alliance between {self.name(pair[0])} and {self.name(pair[1])} dissolved: shared threat no longer warrants cooperation.")

    def validate(self, data=None, fresh=False):
        if self.clear_finished():
            return
        if self.notice_participants:
            self.prune_notices()
        if not self.active and not self.pending:
            return
        if self.frontiers_dirty or fresh:
            self._refresh_frontiers()
        if data is None:
            data = self._powers(fresh)
        for pair, enemy in list(self.active.items()):
            if self.diplomacy.relationship(*pair) <= config.ALLIANCE_THRESHOLD:
                self.break_alliance(*pair)
            elif not self._necessary(*pair, enemy, data, False, require_access=False):
                self.dissolve(pair)
            elif self._shared_access(*pair, enemy):
                self.access_lost_since.pop(pair, None)
            else:
                since = self.access_lost_since.setdefault(pair, self.galaxy.sim_time)
                if self.galaxy.sim_time - since >= config.ALLIANCE_ACCESS_GRACE:
                    self.dissolve(pair)
        for pair, request in list(self.pending.items()):
            a, b, enemy = request
            if not self._eligible(a, b, enemy, data, check_orders=False) or not self.human(b) or not self.galaxy.command.can_order(b):
                del self.pending[pair]
                self.version += 1
                self.notify((a, b, enemy), f"Alliance request from {self.name(a)} expired: circumstances changed.")

    def update(self):
        if self.clear_finished():
            return
        now = self.galaxy.sim_time
        if now < self.next_check:
            return
        self.next_check = now + max(0.1, config.ALLIANCE_CHECK_INTERVAL)
        self.cooldowns = {key: until for key, until in self.cooldowns.items() if until > now}
        self.rejected = {key: when for key, when in self.rejected.items() if all(self.alive(i) for i in key)}
        if self.frontiers_dirty:
            self._refresh_frontiers()
        data = self._powers(True)
        self.validate(data)
        busy = {i for pair in self.pending for i in pair}
        available = {i for i in data[0] if i not in busy and self.galaxy.command.can_order(i)}
        pairs = set()
        for enemy, borders in self.frontiers.items():
            if enemy not in data[0]:
                continue
            attackers = sorted(i for i in borders & available if self.diplomacy.hostile(i, enemy))
            pairs.update(combinations(attackers, 2))
        proposals = []
        for first, second in sorted(pairs):
            for a, b in ((first, second), (second, first)):
                if self.human(a):
                    continue
                enemy = self.candidate(a, b, data)
                if enemy is not None:
                    score = self._score(a, b, enemy, data)
                    if score >= config.ALLIANCE_REQUEST_SCORE:
                        proposals.append((score, a, b, enemy))
        for _, a, b, enemy in sorted(proposals, reverse=True):
            self.request(a, b, enemy, data)

    def snapshot(self):
        return {"active": dict(self.active), "pending": dict(self.pending), "rejected": dict(self.rejected), "cooldowns": dict(self.cooldowns), "notices": list(self.notices), "notice_participants": dict(self.notice_participants), "access_lost_since": dict(self.access_lost_since), "next_check": self.next_check}

    def restore(self, state):
        self.reset()
        if state:
            self.rejected = dict(state.get("rejected", {}))
            self.cooldowns = dict(state.get("cooldowns", {}))
            self.notice_participants = dict(state.get("notice_participants", {}))
            self.notices = [message for message in state.get("notices", []) if message in self.notice_participants]
            self.next_check = float(state.get("next_check", 0.0))
            for pair, enemy in state.get("active", {}).items():
                a, b = pair
                if all(self.alive(i) for i in (a, b, enemy)) and len({a, b, enemy}) == 3 and self._compatible(a, b, enemy) and self.diplomacy.relationship(a, b) > config.ALLIANCE_THRESHOLD:
                    self._register(pair, enemy)
            for pair, request in state.get("pending", {}).items():
                if len(set(request)) == 3 and all(self.alive(i) for i in request) and pair == self.pair(*request[:2]) and not any(self._busy(i) for i in pair) and self._compatible(*request):
                    self.pending[pair] = request
        if state:
            self.access_lost_since = {pair: float(since) for pair, since in state.get("access_lost_since", {}).items() if pair in self.active}
        for pair, value in list(self.diplomacy.values.items()):
            if value > config.ALLIANCE_THRESHOLD and pair not in self.active:
                end_value = config.ALLIANCE_END_RELATION if state and pair in state.get("active", {}) else config.ALLIANCE_THRESHOLD
                self.diplomacy.set_relationship(*pair, min(config.ALLIANCE_THRESHOLD, end_value))
        self.validate(fresh=True)
