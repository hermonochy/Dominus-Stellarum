import math
import random

from . import config


def clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def profile_for(name, empire_id=0, rng=None, parent=None, saved=None):
    rng = rng if rng is not None else random.Random(f"{name}:{empire_id}")
    keys = config.PERSONALITY_ATTRIBUTES
    if parent is not None:
        spread = config.PERSONALITY_REBEL_VARIATION
        base = {key: parent[key] + rng.randint(-spread, spread) + config.PERSONALITY_REBEL_BIAS.get(key, 0) for key in keys}
    elif name in config.PERSONALITY_PROFILES:
        base = dict(zip(keys, config.PERSONALITY_PROFILES[name]))
    else:
        base = {key: rng.randint(*config.PERSONALITY_GENERATED_RANGE) for key in keys}
    if isinstance(saved, dict):
        base.update({key: saved[key] for key in keys if key in saved and isinstance(saved[key], (int, float)) and math.isfinite(saved[key])})
    return {key: int(round(clamp(base.get(key, 50)))) for key in keys}


class Preferences:
    def __init__(self, empire):
        self.empire = empire
        self._factors = {}
        self._values = {}
        self._reserves = {}
        self._unrest_caution = None

    def value(self, key):
        cached = self._values.get(key)
        if cached is None:
            cached = self._values[key] = self.empire.personality.get(key, 50) / 100.0
        return cached

    def centered(self, key):
        return 2.0 * self.value(key) - 1.0

    def factor(self, decision, low=0.35, high=2.0):
        key = (decision, low, high)
        if key not in self._factors:
            weights = config.PERSONALITY_WEIGHTS[decision]
            self._factors[key] = clamp(1.0 + sum(weight * self.centered(trait) for trait, weight in weights.items()), low, high)
        return self._factors[key]

    def unrest(self):
        return clamp((config.HAPPINESS_REBELLION_THRESHOLD + 15 - self.empire.happiness) / max(1.0, config.HAPPINESS_REBELLION_THRESHOLD + 15), 0.0, 1.0)

    def unrest_caution(self):
        cached = self._unrest_caution
        if cached is None:
            cached = self._unrest_caution = self.unrest() * (1.0 - 0.75 * self.value("expansionism"))
        return cached

    def reserve(self, base):
        cached = self._reserves.get(base)
        if cached is None:
            cached = self._reserves[base] = max(1.0, base * self.factor("reserve") + config.PERSONALITY_UNREST_RESERVE * self.unrest_caution())
        return cached

    def attack_threshold(self):
        return config.AI_ATTACK_THRESHOLD * self.factor("attack_threshold") * (1 + config.PERSONALITY_UNREST_CAUTION * self.unrest_caution())

    def attack_ratio(self):
        return max(config.PERSONALITY_MIN_ATTACK_RATIO, config.AI_MIN_ATTACK_RATIO * self.factor("attack_ratio"))

    def commitment(self, base=0.9):
        return clamp(base + self.factor("commitment") - 1.0, config.PERSONALITY_MIN_COMMITMENT, config.PERSONALITY_MAX_COMMITMENT)

    def expansion_budget(self, base):
        return max(1, int(base * self.factor("expansion_budget") / (1 + config.PERSONALITY_UNREST_CAUTION * self.unrest_caution()) + 0.5))

    def nuclear_chance(self):
        return clamp(config.NUCLEAR_LAUNCH_CHANCE * self.factor("nuclear_chance", 0.1), 0.0, 1.0)

    def war_delay(self):
        return config.DIPLOMACY_AI_STALEMATE_DELAY * self.factor("war_delay", 0.25, 2.5)

    def opportunity(self, enemy_power, own_power, enemy_happiness):
        weakness = clamp(1 - enemy_power / max(1.0, own_power), 0.0, 1.0)
        unrest = clamp((config.HAPPINESS_REBELLION_THRESHOLD - enemy_happiness) / max(1.0, config.HAPPINESS_REBELLION_THRESHOLD), 0.0, 1.0)
        return self.value("opportunism") * (0.65 * weakness + 0.35 * unrest)

    def defection_bonus(self, age):
        remaining = clamp(1.0 - age / max(1.0, config.PERSONALITY_DEFECTION_MEMORY), 0.0, 1.0)
        return config.PERSONALITY_DEFECTION_PRIORITY * remaining * (0.2 + 0.5 * self.value("aggression") + 0.3 * self.value("opportunism"))

    def war_score(self, relation, enemy_power, own_power, enemy_happiness):
        trust_cost = max(0.0, relation) * config.PERSONALITY_WAR_RELATION_COST * (0.5 + self.value("diplomatic_tendency"))
        risk = min(3.0, enemy_power / max(1.0, own_power)) * config.PERSONALITY_OPPORTUNITY_BONUS * (1.0 - 0.5 * self.value("risk_tolerance"))
        return relation + trust_cost + risk - config.PERSONALITY_OPPORTUNITY_BONUS * self.opportunity(enemy_power, own_power, enemy_happiness)
