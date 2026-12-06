from dataclasses import dataclass
import random
import math

from . import config


@dataclass(frozen=True)
class Wormhole:
    first: int
    second: int
    opens_at: float
    closes_at: float

    @property
    def key(self):
        return (self.first, self.second)

    @property
    def permanent(self):
        return math.isinf(self.closes_at)

    def phase(self, now):
        if now < self.opens_at:
            return "forming"
        if now >= self.closes_at:
            return "closed"
        if self.closes_at - now <= config.WORMHOLE_CLOSING_WARNING:
            return "closing"
        return "active"


class WormholeDirector:
    def __init__(self, galaxy, seed=None):
        self.galaxy = galaxy
        self.rng = random.Random(None if seed is None else seed ^ 0xB74A12)
        self.difficulty = config.WORMHOLE_DIFFICULTY
        self.links = {}
        self.active = {}
        self.graph = None
        self.revision = 0
        self.next_spawn = math.inf
        self.next_event = math.inf

    @property
    def settings(self):
        return config.WORMHOLE_PRESETS.get(self.difficulty) if self.difficulty in ("Hard", "Brutal") else None

    @property
    def travel_time(self):
        return max(0.01, config.WORMHOLE_TRAVEL_DISTANCE / max(0.01, config.WORMHOLE_TRAVEL_SPEED))

    def reset(self):
        self.links.clear()
        self.active.clear()
        self.graph = None
        self.revision += 1
        self.difficulty = config.WORMHOLE_DIFFICULTY
        self._schedule(0.0)
        self._next_event()

    def install_permanent(self, pairs):
        for a, b in pairs:
            key = tuple(sorted((a, b)))
            self.links[key] = Wormhole(*key, 0.0, math.inf)
        self._set_active(self.galaxy.sim_time, repair=False)
        self._next_event()

    def _schedule(self, now):
        settings = self.settings
        self.next_spawn = now + max(0.01, self.rng.uniform(*settings["interval"])) if settings else math.inf

    def _next_event(self):
        self.next_event = min([self.next_spawn] + [link.closes_at if key in self.active else link.opens_at for key, link in self.links.items()])

    def _set_active(self, now, repair=True):
        active = {key: link for key, link in self.links.items() if link.opens_at <= now < link.closes_at}
        if active.keys() == self.active.keys():
            self.active = active
            return
        closed = self.active.keys() - active.keys()
        self.active = active
        self.graph = None
        if active:
            graph = self.galaxy.neighbors.copy()
            for first, second in active:
                graph[first] = graph[first] | {second}
                graph[second] = graph[second] | {first}
            self.graph = graph
        self.revision += 1
        self.galaxy.path_cache = {key: value for key, value in self.galaxy.path_cache.items() if not key[2]}
        if closed and repair:
            self.galaxy.repair_wormhole_routes(closed)

    def create(self, first, second, formation, lifetime, now=None):
        now = self.galaxy.sim_time if now is None else now
        key = tuple(sorted((first, second)))
        if not self.settings or first == second or first not in self.galaxy.neighbors or second not in self.galaxy.neighbors:
            return None
        if second in self.galaxy.neighbors[first] or key in self.links or sum(not link.permanent for link in self.links.values()) >= self.settings["maximum"]:
            return None
        if any(first in pair or second in pair for pair in self.links):
            return None
        opens = now + max(0.0, formation)
        link = Wormhole(*key, opens, opens + max(0.01, lifetime))
        self.links[key] = link
        self._set_active(now)
        self._next_event()
        if any(self.galaxy.systems[sid].owner_id == config.PLAYER_ID for sid in key):
            names = [self.galaxy.systems[sid].name for sid in key]
            self.galaxy.pending_messages.append(f"Wormhole forming: {names[0]} / {names[1]} ({formation:.0f}s)")
        return link

    def _spawn(self, now):
        settings = self.settings
        if not settings or sum(not link.permanent for link in self.links.values()) >= settings["maximum"]:
            return
        used = {sid for key in self.links for sid in key}
        available = [sid for sid in self.galaxy.neighbors if sid not in used]
        if len(available) < 2:
            return
        best = None
        distance = -1.0
        for _ in range(config.WORMHOLE_PAIR_ATTEMPTS):
            a, b = self.rng.sample(available, 2)
            if b in self.galaxy.neighbors[a]:
                continue
            separation = self.galaxy.systems[a].pos.distance_to(self.galaxy.systems[b].pos)
            if separation > distance:
                best, distance = (a, b), separation
            if distance >= config.WORMHOLE_MIN_DISTANCE:
                break
        if best is not None:
            self.create(*best, self.rng.uniform(*settings["formation"]), self.rng.uniform(*settings["lifetime"]), now=now)

    def advance(self, now):
        while self.next_event <= now:
            event = self.next_event
            self.links = {key: link for key, link in self.links.items() if link.closes_at > event}
            self._set_active(event)
            if self.next_spawn <= event:
                self._schedule(event)
                self._spawn(event)
            self._next_event()

    def edge(self, first, second):
        return self.active.get((min(first, second), max(first, second)))

    def planning_window(self, link):
        now = self.galaxy.sim_time
        if link.permanent:
            return math.inf
        if link.phase(now) == "closing":
            return max(0.0, link.closes_at - now)
        return max(config.WORMHOLE_CLOSING_WARNING, self.settings["lifetime"][0] - (now - link.opens_at))

    def endpoint_threats(self, empire_id):
        threats = {}
        for link in self.links.values():
            for local, remote in ((link.first, link.second), (link.second, link.first)):
                own = self.galaxy.systems[local]
                enemy = self.galaxy.systems[remote]
                if own.owner_id != empire_id or not self.galaxy.diplomacy.hostile(empire_id, enemy.owner_id):
                    continue
                threats[local] = threats.get(local, 0.0) + enemy.ships * config.WORMHOLE_AI_THREAT_FRACTION
        return threats

    def snapshot(self):
        return {
            "difficulty": self.difficulty,
            "next_spawn": None if math.isinf(self.next_spawn) else self.next_spawn,
            "links": [(link.first, link.second, link.opens_at, None if link.permanent else link.closes_at) for link in self.links.values()],
            "rng_state": self.rng.getstate(),
        }

    def restore(self, state):
        if not state:
            self.reset()
            if self.settings:
                self._schedule(self.galaxy.sim_time)
                self._next_event()
            return
        self.difficulty = state.get("difficulty", config.WORMHOLE_DIFFICULTY)
        self.rng.setstate(state["rng_state"])
        self.links = {}
        self.active = {}
        self.graph = None
        now = self.galaxy.sim_time
        for first, second, opens, closes in state["links"]:
            permanent = closes is None
            if not permanent and not self.settings:
                continue
            closes = math.inf if permanent else closes
            if first >= second or first not in self.galaxy.neighbors or second not in self.galaxy.neighbors or second in self.galaxy.neighbors[first] or not math.isfinite(opens) or (not permanent and not math.isfinite(closes)) or opens >= closes:
                raise ValueError("Invalid saved wormhole")
            if closes > now:
                link = Wormhole(first, second, opens, closes)
                self.links[link.key] = link
        saved_spawn = state.get("next_spawn")
        self.next_spawn = max(now, saved_spawn) if self.settings and saved_spawn is not None else math.inf
        self._set_active(now, repair=False)
        self._next_event()
