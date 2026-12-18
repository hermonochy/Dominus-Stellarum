from . import config


def _unit(a, b, c):
    x = (a * 0x9E3779B1 + b * 0x85EBCA6B + c * 0xC2B2AE35 + 0x27D4EB2F) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 0x2C1B3C6D) & 0xFFFFFFFF
    x ^= x >> 12
    x = (x * 0x297A2D39) & 0xFFFFFFFF
    x ^= x >> 15
    return x / 4294967296.0


class Fallibility:
    def __init__(self, controller):
        self.controller = controller
        self.override = {}

    def scale(self, empire_id):
        return self.override.get(empire_id, config.AI_FALLIBILITY)

    def _draw(self, empire_id, subject, period, salt):
        phase = _unit(empire_id, subject, salt) * period
        epoch = int((self.controller.galaxy.sim_time + phase) / period)
        return _unit(empire_id * 31 + salt, subject, epoch)

    def chance(self, empire_id, probability):
        scale = self.scale(empire_id)
        return scale > 0.0 and self.controller.rng.random() < probability * scale

    def partial(self, empire_id):
        return 1.0 - (1.0 - config.FALLIBLE_PARTIAL_MIN) * self.controller.rng.random() * min(1.0, self.scale(empire_id))

    def perceived(self, empire_id, system):
        scale = self.scale(empire_id)
        if scale <= 0.0 or system.owner_id is None:
            return 1.0
        draw = self._draw(empire_id, system.id, config.FALLIBLE_MISJUDGE_PERIOD, 2)
        accurate = 1.0 - config.FALLIBLE_MISJUDGE_CHANCE * scale
        if draw < accurate:
            return 1.0
        return 1.0 - config.FALLIBLE_MISJUDGE_DEPTH * (draw - accurate) / max(1e-9, 1.0 - accurate)

    def overlooks(self, empire_id, system):
        scale = self.scale(empire_id)
        return (scale > 0.0 and system.owner_id is not None and system.ships < config.FALLIBLE_THIN_GARRISON
                and self._draw(empire_id, system.id, config.FALLIBLE_OVERLOOK_PERIOD, 3) < config.FALLIBLE_OVERLOOK_CHANCE * scale)

    def ignores_threat(self, empire_id, system_id):
        scale = self.scale(empire_id)
        return scale > 0.0 and self._draw(empire_id, system_id, config.FALLIBLE_THREAT_PERIOD, 4) < config.FALLIBLE_THREAT_IGNORE_CHANCE * scale
