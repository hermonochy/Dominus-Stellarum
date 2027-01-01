from . import config

OPEN = None
CLOSED = -1


def _walk_back(previous, start, end):
    path = [end]
    while end != start:
        end = previous[end]
        path.append(end)
    path.reverse()
    return tuple(path)


def _search(graph, previous, source, target):
    """Breadth-first route. previous holds OPEN for systems that may be entered and is overwritten."""
    previous[source] = source
    previous[target] = OPEN
    queue = [source]
    for current in queue:
        for neighbor in graph[current]:
            if previous[neighbor] is OPEN:
                previous[neighbor] = current
                if neighbor == target:
                    return _walk_back(previous, source, target)
                queue.append(neighbor)
    return None


def _descend(graph, distances, source, target):
    """Follows a distance field from source to target along the same route _search would return."""
    remaining = distances[source]
    previous = {source: source}
    frontier = [source]
    while remaining > 0:
        remaining -= 1
        following = []
        for current in frontier:
            for neighbor in graph[current]:
                if distances[neighbor] == remaining and neighbor not in previous:
                    previous[neighbor] = current
                    following.append(neighbor)
        frontier = following
    return _walk_back(previous, source, target)


class Passage:
    """Where one set of owners lets an empire travel, with the routes worked out so far."""

    __slots__ = ("graph", "rules", "version", "_routes", "_fields", "_requested")

    def __init__(self, graph, rules):
        self.graph = graph
        self.rules = rules
        self.version = None
        self._routes = {}
        self._fields = {}
        self._requested = set()

    def field(self, target):
        """Hops from every system to target, -1 where there is no way through."""
        distances = self._fields.get(target)
        if distances is None:
            if len(self._fields) >= 128:
                self._fields.clear()
            distances = self._fields[target] = [-1] * len(self.rules)
            distances[target] = 0
            graph = self.graph
            rules = self.rules
            queue = [target]
            for current in queue:
                hops = distances[current] + 1
                for neighbor in graph[current]:
                    if distances[neighbor] < 0 and rules[neighbor] is OPEN:
                        distances[neighbor] = hops
                        queue.append(neighbor)
        return distances

    def route(self, source, target):
        key = (source, target)
        route = self._routes.get(key, False)
        if route is False:
            if target in self._requested and self.rules[source] is OPEN:
                distances = self.field(target)
                route = _descend(self.graph, distances, source, target) if distances[source] >= 0 else None
            else:
                self._requested.add(target)
                route = _search(self.graph, self.rules.copy(), source, target)
            if len(self._routes) >= config.PATH_CACHE_LIMIT:
                self._routes.clear()
            self._routes[key] = route
        return route


class RouteFinder:
    """Hyperlane pathfinding with caches that follow ownership, diplomacy and wormhole changes."""

    def __init__(self, galaxy):
        self.galaxy = galaxy
        self.reset()

    def reset(self):
        """Call whenever the hyperlane network itself is replaced."""
        neighbors = self.galaxy.neighbors
        self.lanes = [tuple(neighbors[sid]) for sid in range(len(neighbors))]
        self._steps = {(a, b) for a, linked in enumerate(self.lanes) for b in linked}
        self._travel = self.lanes
        self._travel_steps = self._steps
        self._travel_source = None
        self._shortest = [{}, {}]
        self._safe = [None, {}]
        self._diplomatic = [None, {}]
        self._passages = {}

    def _sync_wormholes(self):
        source = self.galaxy.wormholes.graph
        if source is self._travel_source:
            return
        self._travel_source = source
        self._shortest[1] = {}
        if source is None:
            self._travel = self.lanes
            self._travel_steps = self._steps
        else:
            self._travel = [tuple(source[sid]) for sid in range(len(self.lanes))]
            self._travel_steps = self._steps | {step for key in self.galaxy.wormholes.active for step in (key, key[::-1])}

    def graph(self, temporary=True):
        if not temporary:
            return self.lanes
        self._sync_wormholes()
        return self._travel

    def exists(self, route):
        self._sync_wormholes()
        return all(map(self._travel_steps.__contains__, zip(route, route[1:])))

    def _live_rules(self, owners_allowed):
        return [OPEN if system.owner_id in owners_allowed else CLOSED for system in self.galaxy.systems]

    def _passage(self, owners_allowed, temporary):
        """Cached movement rules. Ownership changes that leave them as they were keep everything derived from them."""
        galaxy = self.galaxy
        graph = self.graph(temporary)
        key = (owners_allowed, graph is self.lanes)
        passage = self._passages.get(key)
        if passage is None or passage.version != galaxy.territory.version or passage.graph is not graph:
            rules = [OPEN if owner in owners_allowed else CLOSED for owner in galaxy.territory.owners]
            if passage is None or passage.rules != rules or passage.graph is not graph:
                if len(self._passages) > 4 * len(galaxy.living) + 16:
                    self._passages.clear()
                passage = self._passages[key] = Passage(graph, rules)
            passage.version = galaxy.territory.version
        return passage

    def _cached(self, cache, token, key):
        if token != cache[0] or len(cache[1]) > 3 * config.PATH_CACHE_LIMIT:
            cache[0] = token
            cache[1] = {}
        return cache[1].get(key, False)

    def shortest(self, source_id, target_id, temporary=True):
        if source_id == target_id:
            return (source_id,)
        count = len(self.lanes)
        if not (0 <= source_id < count and 0 <= target_id < count):
            return None
        graph = self.graph(temporary)
        cache = self._shortest[graph is not self.lanes]
        key = (source_id, target_id)
        route = cache.get(key, False)
        if route is False:
            if len(cache) >= config.PATH_CACHE_LIMIT:
                cache.clear()
            route = cache[key] = _search(graph, [OPEN] * count, source_id, target_id)
        return route

    def safe(self, source_id, target_id, empire_id, temporary=True):
        """Route that only crosses neutral space or the empire's own systems on the way to the target."""
        galaxy = self.galaxy
        key = (source_id, target_id, empire_id, temporary)
        route = self._cached(self._safe, (galaxy.territory.version, galaxy.wormholes.revision), key)
        if route is False:
            count = len(self.lanes)
            if source_id == target_id:
                route = (source_id,)
            elif not (0 <= source_id < count and 0 <= target_id < count):
                route = None
            elif galaxy.settled:
                route = self._passage((None, empire_id), temporary).route(source_id, target_id)
            else:
                route = _search(self.graph(temporary), self._live_rules((None, empire_id)), source_id, target_id)
            self._safe[1][key] = route
        return route

    def safe_hops(self, source_id, target_id, empire_id):
        """Length of the safe route in hyperlanes, or None without one. Cheap for many sources sharing a target."""
        if source_id == target_id:
            return None
        hops = self._passage((None, empire_id), True).field(target_id)[source_id]
        return hops if hops > 0 else None

    def diplomatic(self, source_id, target_id, empire_id, temporary=True):
        """Shortest route if nobody on it would object, otherwise one that avoids friendly and neutral empires."""
        galaxy = self.galaxy
        key = (source_id, target_id, empire_id, temporary)
        token = (galaxy.territory.version, galaxy.wormholes.revision, galaxy.diplomacy.version)
        route = self._cached(self._diplomatic, token, key)
        if route is False:
            route = self._find_diplomatic(source_id, target_id, empire_id, temporary)
            self._diplomatic[1][key] = route
        return route

    def _find_diplomatic(self, source_id, target_id, empire_id, temporary):
        if source_id == target_id:
            return (source_id,)
        allowed = self.galaxy.diplomacy.allowed_row(empire_id)
        passage = self._passage(allowed, temporary) if self.galaxy.settled else None
        rules = self._live_rules(allowed) if passage is None else passage.rules
        direct = self.shortest(source_id, target_id, temporary)
        if direct is None or not any(map(rules.__getitem__, direct[1:])):
            return direct
        if rules[target_id] is CLOSED:
            return None
        if passage is not None:
            return passage.route(source_id, target_id)
        return _search(self.graph(temporary), rules, source_id, target_id)

    def retreat(self, source_id, target_id, empire_id, temporary=True):
        galaxy = self.galaxy
        owner = galaxy.systems[source_id].owner_id
        route = self.diplomatic(source_id, target_id, empire_id, temporary)
        if route is not None and (len(route) > 1 or owner == empire_id or galaxy.diplomacy.can_target(empire_id, owner)):
            return route
        if owner == empire_id:
            return (source_id,)
        graph = self.graph(temporary)
        previous = self._live_rules(galaxy.diplomacy.allowed_row(empire_id))
        previous[source_id] = source_id
        fallback = None
        queue = [source_id]
        for current in queue:
            owner = galaxy.systems[current].owner_id
            if owner == empire_id:
                return _walk_back(previous, source_id, current)
            if fallback is None and galaxy.diplomacy.can_target(empire_id, owner):
                fallback = current
            for neighbor in graph[current]:
                if previous[neighbor] is OPEN:
                    previous[neighbor] = current
                    queue.append(neighbor)
        return None if fallback is None else _walk_back(previous, source_id, fallback)

    def nearest_sources(self, target_id, empire_id, sources, limit, temporary=True):
        """Up to limit of the given systems, closest to the target first, that can legally reach it."""
        diplomacy = self.galaxy.diplomacy
        if limit <= 0 or not sources or not (diplomacy.can_target(empire_id, self.galaxy.systems[target_id].owner_id) or self.galaxy.systems[target_id].owner_id == empire_id):
            return []
        graph = self.graph(temporary)
        seen = self._passage(diplomacy.allowed_row(empire_id), temporary).rules.copy()
        seen[target_id] = target_id
        frontier = [target_id]
        outstanding = len(sources) - (target_id in sources)
        result = []
        while frontier and outstanding:
            following = []
            found = []
            for current in frontier:
                for neighbor in graph[current]:
                    if seen[neighbor] is OPEN:
                        seen[neighbor] = current
                        following.append(neighbor)
                        if neighbor in sources:
                            found.append(neighbor)
            found.sort()
            result += found
            if len(result) >= limit:
                break
            outstanding -= len(found)
            frontier = following
        return result[:limit]

    def reachable(self, source_id):
        """Every other system connected to this one."""
        if not 0 <= source_id < len(self.lanes):
            return set()
        graph = self.graph()
        reached = {source_id}
        stack = [source_id]
        while stack:
            for neighbor in graph[stack.pop()]:
                if neighbor not in reached:
                    reached.add(neighbor)
                    stack.append(neighbor)
        reached.discard(source_id)
        return reached
