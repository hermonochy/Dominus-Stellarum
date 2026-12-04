from dataclasses import dataclass, field
import colorsys
import math

from . import config
from .personality import profile_for


@dataclass
class EmpireSpec:
    id: int
    name: str
    color: tuple[int, int, int]
    personality: dict[str, int]
    missiles: int = config.NUCLEAR_MISSILES_PER_EMPIRE
    happiness: float = config.DEFAULT_HAPPINESS
    template_id: int | None = None

    def validate(self):
        if self.template_id is not None and (type(self.template_id) is not int or self.template_id < 0):
            raise ValueError('Invalid default template ID')
        if type(self.id) is not int or self.id < 0:
            raise ValueError('Invalid empire ID')
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 80 or any(c in self.name for c in '\r\n'):
            raise ValueError('Empire names must contain 1-80 characters on one line')
        if len(self.color) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in self.color):
            raise ValueError('Empire colour must contain three RGB values from 0 to 255')
        if set(self.personality) != set(config.PERSONALITY_ATTRIBUTES) or any(type(v) is not int or not 0 <= v <= 100 for v in self.personality.values()):
            raise ValueError('All nine personality values must be integers from 0 to 100')
        if type(self.missiles) is not int or self.missiles < 0 or not math.isfinite(self.happiness) or not 0 <= self.happiness <= 100:
            raise ValueError('Invalid starting missiles or happiness')

    def snapshot(self):
        return {'id': self.id, 'name': self.name, 'color': list(self.color), 'personality': dict(self.personality), 'missiles': self.missiles, 'happiness': self.happiness, 'template_id': self.template_id}

    @classmethod
    def restore(cls, data):
        spec = cls(data['id'], data['name'], tuple(data['color']), dict(data['personality']), data.get('missiles', config.NUCLEAR_MISSILES_PER_EMPIRE), data.get('happiness', config.DEFAULT_HAPPINESS), data.get('template_id'))
        spec.validate()
        return spec


def default_spec(index, new_id=None):
    entry = config.EMPIRES[index]
    return EmpireSpec(index if new_id is None else new_id, entry[0], tuple(entry[1]), profile_for(entry[0], index), entry[2] if len(entry) > 2 else config.NUCLEAR_MISSILES_PER_EMPIRE, entry[3] if len(entry) > 3 else config.DEFAULT_HAPPINESS, index)


def default_relation(a, b):
    if a == b:
        return 100
    first, second = sorted((a, b))
    matrix = config.DIPLOMACY_INITIAL_MATRIX
    return max(-100, min(config.ALLIANCE_THRESHOLD, matrix[first][second] if 0 <= first <= second < len(matrix) else config.DIPLOMACY_DEFAULT_RELATION))


@dataclass
class EmpireRoster:
    empires: dict[int, EmpireSpec] = field(default_factory=dict)
    relationships: dict[tuple[int, int], float] = field(default_factory=dict)
    next_id: int = 0

    @classmethod
    def defaults(cls, indices=None):
        ids = list(range(len(config.EMPIRES))) if indices is None else list(indices)
        return cls({i: default_spec(i) for i in ids}, {(a, b): default_relation(a, b) for a in ids for b in ids if a < b}, max(len(config.EMPIRES), max(ids, default=-1) + 1))

    def relationship(self, a, b):
        return 100 if a == b else self.relationships.get(tuple(sorted((a, b))), config.DIPLOMACY_DEFAULT_RELATION)

    def set_relationship(self, a, b, value):
        if a == b or a not in self.empires or b not in self.empires:
            raise ValueError('Choose two different existing empires')
        if not math.isfinite(value) or not -100 <= value <= config.ALLIANCE_THRESHOLD:
            raise ValueError(f'Initial relationships must be between -100 and +{config.ALLIANCE_THRESHOLD}; alliances require mutual agreement in game')
        self.relationships[tuple(sorted((a, b)))] = value

    def add(self, template=None):
        eid = self.next_id
        if template is None:
            name = f'Custom Empire {eid + 1}'
            color = tuple(round(c * 255) for c in colorsys.hsv_to_rgb((eid * 0.61803398875) % 1, .65, .95))
            spec = EmpireSpec(eid, name, color, profile_for(name, eid))
        else:
            spec = default_spec(template, eid)
        original = spec.name
        suffix = 2
        names = {other.name.strip().casefold() for other in self.empires.values()}
        while spec.name.casefold() in names:
            spec.name = f'{original} {suffix}'
            suffix += 1
        self.empires[eid] = spec
        self.next_id += 1
        for other in self.empires:
            if other != eid:
                other_template = self.empires[other].template_id
                value = default_relation(template, other_template) if template is not None and other_template is not None and template != other_template else config.DIPLOMACY_DEFAULT_RELATION
                self.set_relationship(eid, other, min(config.ALLIANCE_THRESHOLD, value))
        return eid

    def remove(self, eid):
        self.empires.pop(eid)
        self.relationships = {pair: value for pair, value in self.relationships.items() if eid not in pair}

    def validate(self):
        names = set()
        for eid, spec in self.empires.items():
            spec.validate()
            if eid != spec.id or spec.name.strip().casefold() in names:
                raise ValueError('Empire IDs and names must be unique')
            names.add(spec.name.strip().casefold())
        if type(self.next_id) is not int or self.next_id < 0 or self.next_id <= max(self.empires, default=-1):
            raise ValueError('Invalid next empire ID')
        for (a, b), value in self.relationships.items():
            if a >= b or a not in self.empires or b not in self.empires or not math.isfinite(value) or not -100 <= value <= config.ALLIANCE_THRESHOLD:
                raise ValueError('Invalid initial diplomatic relationship')

    def snapshot(self):
        return {'empires': [spec.snapshot() for spec in self.empires.values()], 'relationships': [[a, b, self.relationship(a, b)] for a in self.empires for b in self.empires if a < b], 'next_id': self.next_id}

    @classmethod
    def restore(cls, data):
        specs = [EmpireSpec.restore(item) for item in data['empires']]
        if len({spec.id for spec in specs}) != len(specs):
            raise ValueError('Duplicate empire ID')
        roster = cls({spec.id: spec for spec in specs}, {}, data['next_id'])
        for a, b, value in data['relationships']:
            pair = tuple(sorted((a, b)))
            if pair in roster.relationships:
                raise ValueError('Duplicate diplomatic relationship')
            roster.set_relationship(a, b, value)
        roster.validate()
        return roster
