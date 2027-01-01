import math
import random
import threading
from functools import lru_cache
from itertools import repeat
import numpy as np
import pygame

from . import config
from . import ui
from .combat import gun_range, escort_range
from .galaxy import Galaxy
from .models import count_fleets, count_systems
from .player import PlayerController
from .popup import EmpirePopup

class SpriteBatch:
    """Collects small pre-rendered sprites and blits them together, preserving drawing order.

    A shape is described by paint(surface, x, y, *key). Small shapes are painted once per key and reused;
    shapes too large to be worth caching are painted straight onto the screen at the right moment.
    """

    MAX_EXTENT = 28
    CAPACITY = 20000

    def __init__(self):
        self._sprites = {}
        self._queue = []
        self.screen = None

    def begin(self, screen):
        self.screen = screen
        self._queue.clear()

    def flush(self):
        if self._queue:
            self.screen.blits(self._queue, False)
            self._queue.clear()

    def direct(self):
        """Screen to draw on immediately, after everything queued so far has been drawn."""
        self.flush()
        return self.screen

    def sprite(self, key, extent, paint):
        """(surface, dx, dy) for a shape reaching at most extent pixels from its origin, or None if it is too large."""
        sprite = self._sprites.get(key)
        if sprite is None:
            if extent > self.MAX_EXTENT:
                return None
            if len(self._sprites) >= self.CAPACITY:
                self._sprites.clear()
            canvas = pygame.Surface((2 * extent + 1, 2 * extent + 1), pygame.SRCALPHA)
            paint(canvas, extent, extent, *key)
            box = canvas.get_bounding_rect()
            sprite = self._sprites[key] = (canvas.subsurface(box).copy(), box.x - extent, box.y - extent)
        return sprite

    def stamp(self, key, x, y, extent, paint):
        sprite = self.sprite(key, extent, paint)
        if sprite is None:
            paint(self.direct(), x, y, *key)
        else:
            self._queue.append((sprite[0], (x + sprite[1], y + sprite[2])))

    def place(self, sprite, x, y):
        self._queue.append((sprite[0], (x + sprite[1], y + sprite[2])))

    def circle(self, color, x, y, radius, width=0):
        self.stamp((color, radius, width), x, y, max(radius, 0) + 1, self._paint_circle)

    @staticmethod
    def _paint_circle(surface, x, y, color, radius, width):
        pygame.draw.circle(surface, color, (x, y), radius, width)


class RangeLayer:
    """Draws gun ranges: soft fills upscaled from a quarter-size image, with crisp rings on top."""

    FILL_OFFSET = 2
    DISC_CACHE_BYTES = 32 * 1024 * 1024

    def __init__(self):
        self._size = None
        self._quarter = None
        self._fill = None
        self._rings = None
        self._discs = {}
        self._disc_bytes = 0

    def _resize(self, width, height):
        if self._size != (width, height):
            self._size = (width, height)
            self._quarter = pygame.Surface((width // 4 + 4, height // 4 + 4), pygame.SRCALPHA)
            self._fill = pygame.Surface((width + 8, height + 8), pygame.SRCALPHA)
            self._rings = pygame.Surface((width, height), pygame.SRCALPHA)

    def _disc(self, radius, color):
        key = (radius, color)
        disc = self._discs.get(key)
        if disc is None:
            alpha = config.GUN_RANGE_FILL_ALPHA
            diameter = radius * 2 + 2
            disc = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
            pygame.draw.circle(disc, (*(channel * alpha // 255 for channel in color), alpha), (radius + 1, radius + 1), radius)
            self._disc_bytes += disc.get_pitch() * diameter
            if self._disc_bytes > self.DISC_CACHE_BYTES:
                self._discs.clear()
                self._disc_bytes = disc.get_pitch() * diameter
            self._discs[key] = disc
        return disc

    def draw(self, surface, area, x, y, radius, owner, colors):
        """Blends ranges onto surface within area. The integer arrays describe one range each, in drawing order."""
        if not len(x):
            return
        reach = radius + 3
        left, top = int((x - reach).min()) - 8, int((y - reach).min()) - 8
        right, bottom = int((x + reach).max()) + 9, int((y + reach).max()) + 9
        area = pygame.Rect(left, top, right - left, bottom - top).clip(area)
        if not area.width or not area.height:
            return
        self._resize(*surface.get_size())
        premultiplied = pygame.BLEND_PREMULTIPLIED

        soft = np.maximum(radius // 4, 1)
        looks, look = np.unique(soft * len(colors) + owner, return_inverse=True)
        discs = [self._disc(code // len(colors), colors[code % len(colors)]) for code in looks.tolist()]
        corners = zip((x // 4 - soft - 1).tolist(), (y // 4 - soft - 1).tolist())
        quarter = self._quarter
        quarter.fill((0, 0, 0, 0))
        quarter.blits(list(zip([discs[index] for index in look.tolist()], corners, repeat(None), repeat(premultiplied))), False)

        # Scaling n + 1 samples to 4n pixels makes the filter step exactly a quarter, wherever the covered area starts.
        shift = self.FILL_OFFSET
        column, row = max(0, area.left - shift) // 4, max(0, area.top - shift) // 4
        columns, rows = (area.right - shift - 1) // 4 + 1 - column, (area.bottom - shift - 1) // 4 + 1 - row
        source = quarter.subsurface((column, row, columns + 1, rows + 1))
        fill = self._fill.subsurface((0, 0, columns * 4, rows * 4))
        # A new thread starts scaling before start() returns. A pooled worker would wait for the interpreter lock instead.
        scaler = threading.Thread(target=pygame.transform.smoothscale, args=(source, fill.get_size(), fill))
        scaler.start()
        rings = self._rings
        rings.fill((0, 0, 0, 0), area)
        alpha = config.GUN_RANGE_RING_ALPHA
        ring_colors = [(*(channel * alpha // 255 for channel in color), alpha) for color in colors]
        # A ring is out of sight when the whole area lies inside it.
        far_x = np.maximum(np.abs(x - area.left), np.abs(x - area.right))
        far_y = np.maximum(np.abs(y - area.top), np.abs(y - area.bottom))
        crossing = np.flatnonzero(far_x * far_x + far_y * far_y >= np.maximum(radius - 4, 0) ** 2)
        x, y, radius, owner = x[crossing], y[crossing], radius[crossing], owner[crossing]
        draw_circle = pygame.draw.circle
        for index, center, size, width in zip(owner.tolist(), zip(x.tolist(), y.tolist()), radius.tolist(), np.clip(radius // 30 + 1, 1, 3).tolist()):
            draw_circle(rings, ring_colors[index], center, size, width)
        scaler.join()
        surface.blit(fill, area, (area.left - column * 4 - shift, area.top - row * 4 - shift, area.width, area.height), premultiplied)
        surface.blit(rings, area, area, premultiplied)


class NuclearAlert:
    def __init__(self):
        self._sample_key = None
        self._alerts = []
        self._remaining_legs = {}
        self._edge_size = None
        self._edge = None

    @staticmethod
    @lru_cache(maxsize=12)
    def _font(size):
        return pygame.font.Font(None, size)

    @classmethod
    @lru_cache(maxsize=256)
    def _text(cls, size, text, color):
        return cls._font(size).render(text, True, color)

    def _sample(self, galaxy, missiles):
        key = (id(galaxy), int(galaxy.sim_time * 4), tuple(m.id for m in missiles))
        if key == self._sample_key:
            return
        self._sample_key = key
        self._alerts = []
        self._remaining_legs = {}
        radius = config.NUCLEAR_EFFECT_RADIUS
        own_fleets = [f for f in galaxy.fleets if f.owner_id == config.PLAYER_ID and not f.is_missile and not f.wormhole_duration] if missiles and config.NUCLEAR_KILLS_FLEETS else []
        for missile in missiles:
            target = galaxy.systems[missile.target_id]
            nodes = [n for n in galaxy._nearby_systems(target.pos, radius)
                     if n.owner_id == config.PLAYER_ID and n.pos.distance_squared_to(target.pos) < radius * radius]
            ships = sum(n.ships for n in nodes)
            ships += sum(f.ships for f in own_fleets if f.position.distance_squared_to(target.pos) < radius * radius)
            self._alerts.append((missile.id, missile.owner_id, target.id, tuple(n.id for n in nodes), int(ships)))

    @staticmethod
    def _leg_duration(galaxy, a, b, entered=False):
        if not entered:
            if galaxy.wormholes.edge(a, b) is not None:
                return galaxy.wormholes.travel_time
            if b not in galaxy.travel_neighbors.get(a, ()):
                return None
        return max(1.0, galaxy.systems[a].pos.distance_to(galaxy.systems[b].pos)) / (config.FLEET_SPEED * config.NUCLEAR_MISSILE_SPEED_MULT)

    def _eta(self, galaxy, missile):
        if missile.wormhole_retry_at > galaxy.sim_time:
            return None
        route = missile.route
        index = missile.route_index
        if index >= len(route):
            return 0
        current = missile.wormhole_duration or self._leg_duration(galaxy, route[index - 1], route[index], missile.segment_progress > 0)
        key = (missile.id, index)
        if key not in self._remaining_legs:
            legs = [self._leg_duration(galaxy, a, b) for a, b in zip(route[index:], route[index + 1:])]
            self._remaining_legs[key] = None if None in legs else sum(legs)
        remaining = self._remaining_legs[key]
        if current is None or remaining is None:
            return None
        return math.ceil(current * max(0.0, 1 - missile.segment_progress) + remaining)

    def draw_map(self, screen, galaxy, camera, phase):
        missiles = [f for f in galaxy.fleets if f.is_missile]
        self._sample(galaxy, missiles)
        if not missiles:
            return
        zoom = camera['zoom']
        def point(pos):
            return (int(pos.x * zoom + camera['offset_x']), int(pos.y * zoom + camera['offset_y']))
        threatened = {a[0]: a[3] for a in self._alerts}
        pulse = (1 + math.sin(phase * 4)) / 2
        radius = max(3, int(config.NUCLEAR_EFFECT_RADIUS * zoom))
        for missile in missiles:
            target = galaxy.systems[missile.target_id]
            x, y = point(target.pos)
            own = missile.owner_id == config.PLAYER_ID
            color = (190, 65, 75) if own else (255, int(55 + 55 * pulse), 65)
            bounds = pygame.Rect(x-radius, y-radius, radius*2, radius*2)
            if bounds.colliderect(screen.get_rect()):
                for i in range(24):
                    angle = i * math.tau / 24
                    if not own:
                        pygame.draw.arc(screen, (100, 24, 35), bounds.inflate(6, 6), angle, angle + .19, 5)
                    pygame.draw.arc(screen, color, bounds, angle, angle + .19, 2)
                pygame.draw.circle(screen, color, (x, y), 13, 2)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    pygame.draw.line(screen, color, (x+dx*6, y+dy*6), (x+dx*19, y+dy*19), 2)
                label = self._text(20, target.name, (255, 235, 235))
                rect = label.get_rect(midbottom=(x, y-20)).inflate(12, 6)
                pygame.draw.rect(screen, (36, 8, 15), rect, border_radius=4)
                pygame.draw.rect(screen, color, rect, 1, border_radius=4)
                screen.blit(label, label.get_rect(center=rect.center))
            for node_id in threatened.get(missile.id, ()):
                p = point(galaxy.systems[node_id].pos)
                if screen.get_rect().inflate(20, 20).collidepoint(p):
                    pygame.draw.circle(screen, color, p, 8, 2)

    def draw_hud(self, screen, galaxy, phase):
        if not self._alerts:
            return
        w, h = screen.get_size()
        missiles = {f.id: f for f in galaxy.fleets if f.is_missile}
        active = [(self._eta(galaxy, missiles[a[0]]), a) for a in self._alerts if a[0] in missiles]
        if not active:
            return
        incoming = [item for item in active if item[1][1] != config.PLAYER_ID]
        outgoing = [item for item in active if item[1][1] == config.PLAYER_ID]
        pulse = (1 + math.sin(phase * 4)) / 2
        if incoming:
            if self._edge_size != (w, h):
                self._edge_size = (w, h)
                self._edge = pygame.Surface((w, h), pygame.SRCALPHA)
                for i in range(min(32, w//2, h//2)):
                    pygame.draw.rect(self._edge, (255, 15, 35, int(115*(1-i/32)**2)), (i, i, w-2*i, h-2*i), 1)
            self._edge.set_alpha(int(145+110*pulse))
            edge = min(32, w//2, h//2)
            for strip in ((0, 0, w, edge), (0, h-edge, w, edge), (0, edge, edge, h-2*edge), (w-edge, edge, edge, h-2*edge)):
                screen.blit(self._edge, strip[:2], strip)
        def priority(item):
            eta, alert = item
            return (not bool(alert[3] or alert[4]), eta if eta is not None else math.inf)
        bottom = config.TOP_BAR_HEIGHT+8
        if incoming:
            eta, alert = min(incoming, key=priority)
            bottom = self._draw_panel(screen, galaxy, pulse, eta, alert, len(incoming), bottom, False)
        if outgoing:
            eta, alert = min(outgoing, key=priority)
            self._draw_panel(screen, galaxy, pulse, eta, alert, len(outgoing), bottom, True)

    def _draw_panel(self, screen, galaxy, pulse, eta, alert, count, top, own):
        w, h = screen.get_size()
        _, owner, target, nodes, ships = alert
        scale = max(.45, min(1.25, w/1280, h/800))
        panel = pygame.Rect(0, top, min(w-12, int((440 if own else 650)*scale)), int((112 if own else 142)*scale))
        panel.centerx = w//2
        color = (255, int(65+65*pulse), 75)
        if own:
            color = (190, 65, 75)
        else:
            for i in (12, 8, 4):
                pygame.draw.rect(screen, (65, 13, 25), panel.inflate(i, i), 2, border_radius=14)
        pygame.draw.rect(screen, (30, 12, 19) if own else (27, 7, 15), panel, border_radius=12)
        pygame.draw.rect(screen, color, panel, 2, border_radius=12)
        countdown = 'Impact ETA unavailable' if eta is None else f'Estimated impact in {eta//3600:02d}:{eta//60%60:02d}:{eta%60:02d}'
        lines = [(30, 'NUCLEAR LAUNCH DETECTED', (255, 205, 205)),
                 (23, f'{galaxy.empires[owner].name} > {galaxy.systems[target].name}', (255, 230, 230)),
                 (23, f'{len(nodes)} of your systems and {ships:,} ships threatened' if nodes or ships else 'Your empire is not threatened', color),
                 (22, countdown + (f'  |  +{count-1} alerts' if count>1 else ''), (255, 245, 245))]
        if own:
            lines = [(20, 'Nuclear missile launched', color),
                     (18, f'Target: {galaxy.systems[target].name}', (220, 180, 185)),
                     (18, f'WARNING: {len(nodes)} of your systems and {ships:,} ships threatened' if nodes or ships else 'Your empire is not threatened', (255, 100, 110) if nodes or ships else (220, 180, 185)),
                     (17, countdown + (f'  |  +{count-1} launches' if count>1 else ''), (190, 190, 195))]
        for index, (size, text, tint) in enumerate(lines):
            size = max(10, int(size*scale))
            label = self._text(size, text, tint)
            while label.get_width() > panel.width-16 and size > 10:
                size -= 1
                label = self._text(size, text, tint)
            screen.blit(label, label.get_rect(center=(panel.centerx, panel.y+int(((17+index*25) if own else (23+index*31))*scale))))
        return panel.bottom + 10


class Renderer:
    RANGE_CULL_MARGIN = 60

    def __init__(self, screen, camera):
        self.screen = screen
        self.camera = camera
        self.base_width = 1280
        self.base_height = 800
        self._range_cache: dict[tuple[int, tuple[int, int, int]], pygame.Surface] = {}
        self._ranges = RangeLayer()
        self._batch = SpriteBatch()
        self._fleet_labels = {}
        self._lane_directions = {}
        self._fleet_looks = {}
        self._fleet_looks_key = None
        self._geometry_galaxy = None
        self._texts = {}
        self._empire_rows = {}
        self._tooltip_key = None
        self._tooltip_panel = None
        self._world_key = None
        self._world_image = None
        self._map_area = pygame.Rect(0, 0, *screen.get_size())
        self._backdrop_key = None
        self._backdrop = None
        self._systems_view_key = None
        self._systems_view = []
        self._font_size = None
        self._ship_font_cache: dict[int, pygame.font.Font] = {}
        self._ship_label_cache = {}
        self._escort_label_cache: dict[str, pygame.Surface] = {}
        self._missile_label = None
        self._missile_label_bg = None
        self._recache_fonts()
        self._bottom_font_key = None
        self._empire_row_font = None
        self._empire_title_font = None
        self._empire_row_rects: list[tuple[pygame.Rect, object]] = []
        self._empire_row_hit_width = 540
        self.empire_scroll = 0
        self._empire_scroll_limit = 0
        self._reachable_galaxy: Galaxy | None = None
        self._reachable_revision = -1
        self._reachable_counts: dict[int, int] = {}
        self.popup = EmpirePopup()
        self.nuclear_alert = NuclearAlert()
        self.shake_timer = 0.0
        self.shake_intensity = 0.0
        self.warn_flash_phase = 0.0
        self.alerts: list[str] = []
        self._space_background = None
        self._space_background_size = None
        self._lane_layer_key = None
        self._lane_layer = None

    def _recache_fonts(self):
        w = self.screen.get_width()
        h = self.screen.get_height()
        scale_x = w / self.base_width
        scale_y = h / self.base_height
        scale = min(scale_x, scale_y, 1.5)
        font_size = int(22 * scale), int(18 * scale), int(14 * scale), int(64 * scale)
        if font_size == self._font_size:
            return
        self._font_size = font_size
        self.font = pygame.font.Font(None, font_size[0])
        self.small_font = pygame.font.Font(None, font_size[1])
        self.tiny_font = pygame.font.Font(None, font_size[2])
        self.huge_font = pygame.font.Font(None, font_size[3])
        self._missile_label = self.tiny_font.render("NUCLEAR", True, (255, 170, 125))
        self._missile_label_bg = pygame.Surface((self._missile_label.get_width() + 8, self._missile_label.get_height() + 6), pygame.SRCALPHA)
        self._missile_label_bg.fill((20, 7, 8, 205))
        self._ship_font_cache.clear()
        self._ship_label_cache.clear()
        self._fleet_labels.clear()
        self._texts.clear()
        self._empire_rows.clear()
        self._tooltip_key = None
        self._escort_label_cache.clear()

    def update_shake(self, dt: float) -> None:
        self.shake_timer = max(0.0, self.shake_timer - dt)
        self.warn_flash_phase += dt

    def trigger_shake(self) -> None:
        self.shake_timer = config.SHAKE_DURATION
        self.shake_intensity = config.SHAKE_INTENSITY

    def world_to_screen(self, world_pos):
        return pygame.Vector2(
            world_pos.x * self.camera['zoom'] + self.camera['offset_x'],
            world_pos.y * self.camera['zoom'] + self.camera['offset_y'],
        )

    def screen_to_world(self, screen_pos):
        return pygame.Vector2(
            (screen_pos[0] - self.camera['offset_x']) / self.camera['zoom'],
            (screen_pos[1] - self.camera['offset_y']) / self.camera['zoom'],
        )

    def draw(self, galaxy, player, paused, speed, camera, dt=0.016):
        self.galaxy = galaxy
        if min(self.screen.get_size()) < 1:
            return
        self._recache_fonts()
        self._update_shake_state(galaxy, dt)
        self._draw_space_background()
        if self._geometry_galaxy is not galaxy:
            self._geometry_galaxy = galaxy
            self._lane_directions.clear()
            self._fleet_looks.clear()
            self._backdrop_key = self._world_key = None
        width, height = self.screen.get_size()
        self._map_area = pygame.Rect(0, config.TOP_BAR_HEIGHT, width, max(0, height - int(ui.bottom_bar_height) - config.TOP_BAR_HEIGHT))
        self._draw_world(galaxy, player, camera)
        shake_offset = self._compute_shake_offset()
        if shake_offset != (0, 0):
            self.screen.set_clip(self._map_area)
            self.screen.scroll(*shake_offset)
            self.screen.set_clip(None)
        self._draw_top_bar(galaxy, player, paused, speed)
        self._draw_bottom_bar(galaxy, player)
        self._draw_hover_tooltip(galaxy, player)
        self._draw_camera_info(camera)
        self._draw_message_log(player)
        self._draw_game_state(galaxy)
        self.nuclear_alert.draw_hud(self.screen, galaxy, self.warn_flash_phase)
        self.popup.draw(self.screen)


    def _draw_world(self, galaxy, player, camera):
        valid_targets = player.valid_target_ids()
        key = self._still_world_key(galaxy, player, camera, valid_targets)
        if key is not None and key == self._world_key:
            self.screen.blit(self._world_image, self._map_area, self._map_area)
            return
        self._world_key = None
        self._batch.begin(self.screen)
        self._draw_backdrop(galaxy, player, camera, valid_targets)
        self._draw_escort_ranges(galaxy, camera)
        wormhole_transits = self._draw_fleets(galaxy, camera)
        self._draw_systems(galaxy, player, camera, valid_targets)
        self._draw_wormholes(galaxy, camera)
        self._draw_wormhole_transits(galaxy, camera, wormhole_transits)
        self._draw_selection_box(player)
        self._draw_command_ships(galaxy, player, camera)
        self._draw_combat_shots(galaxy, camera)
        self._draw_combat_impacts(galaxy, camera)
        self._draw_explosions(galaxy, camera)
        self.nuclear_alert.draw_map(self.screen, galaxy, camera, self.warn_flash_phase)
        self._draw_nuke_target_preview(galaxy, player, camera)
        if key is not None:
            if self._world_image is None or self._world_image.get_size() != self.screen.get_size():
                self._world_image = pygame.Surface(self.screen.get_size()).convert()
            self._world_image.blit(self.screen, self._map_area, self._map_area)
            self._world_key = key

    def _draw_backdrop(self, galaxy, player, camera, valid_targets):
        """Space, hyperlanes and gun ranges: everything below the fleets, which only changes with the simulation."""
        layer = self._prepare_hyperlanes(galaxy, player, camera, valid_targets)
        key = (self._lane_layer_key, galaxy.view_version, self._map_area.size)
        if key != self._backdrop_key:
            self._backdrop_key = key
            if self._backdrop is None or self._backdrop.get_size() != layer.get_size():
                self._backdrop = layer.copy()
            self._backdrop.blit(layer, self._map_area, self._map_area)
            self._ranges.draw(self._backdrop, self._map_area, *self._visible_ranges(galaxy, camera), [empire.color for empire in galaxy.empires])
        self.screen.blit(self._backdrop, self._map_area, self._map_area)

    def _still_world_key(self, galaxy, player, camera, valid_targets):
        """Identifies the map image when nothing on it is animated, so an unchanged view is not drawn twice.

        Returns None while anything moves with real time rather than simulation time. Anything new that
        animates between simulation steps has to be listed here.
        """
        zoom = camera['zoom']
        stars_pulse = 2 * zoom >= 1.0
        if (stars_pulse or valid_targets or player.selected_system_ids or player.selected_system_id is not None
                or player.command_mode or player.nuke_targeting or player.selection_box() is not None
                or galaxy.gathering_points or galaxy.wormholes.links or galaxy.empires[config.PLAYER_ID].escorts >= 1.0
                or True in [fleet.is_missile for fleet in galaxy.fleets]):
            return None
        return (galaxy.view_version, zoom, camera['offset_x'], camera['offset_y'], self.screen.get_size(),
                int(ui.bottom_bar_height), player.hovered_system_id)

    def _text(self, font, text, color):
        key = (id(font), text, color)
        surface = self._texts.get(key)
        if surface is None:
            if len(self._texts) > 512:
                self._texts.clear()
            surface = self._texts[key] = font.render(text, True, color)
        return surface

    def _draw_space_background(self) -> pygame.Surface:
        size = self.screen.get_size()
        if self._space_background is None or self._space_background_size != size:
            width, height = size
            background = pygame.Surface(size).convert()
            background.fill(config.BACKGROUND)
            haze = pygame.Surface(size, pygame.SRCALPHA)
            rng = random.Random(73191)
            for _ in range(18):
                x = rng.randrange(width)
                y = rng.randrange(height)
                radius = rng.randint(max(35, min(width, height) // 14), max(60, min(width, height) // 5))
                tint = rng.choice(((30, 48, 92), (48, 35, 88), (22, 70, 92), (72, 42, 78)))
                pygame.draw.circle(haze, (*tint, rng.randint(5, 13)), (x, y), radius)
            haze = pygame.transform.smoothscale(haze, (max(1, width // 3), max(1, height // 3)))
            haze = pygame.transform.smoothscale(haze, size)
            background.blit(haze, (0, 0))
            stars = pygame.Surface(size, pygame.SRCALPHA)
            for _ in range(max(90, width * height // 8500)):
                x = rng.randrange(width)
                y = rng.randrange(height)
                radius = rng.choices((1, 2, 3), (82, 16, 2))[0]
                alpha = rng.randint(45, 155)
                pygame.draw.circle(stars, (155, 185, 235, alpha), (x, y), radius)
            background.blit(stars, (0, 0))
            self._space_background = background
            self._space_background_size = size
        return self._space_background

    def _update_shake_state(self, galaxy, dt: float) -> None:
        fresh = [
            explosion for explosion in galaxy.explosions
            if explosion.age < dt * 2.0 + 0.001
        ]
        if fresh:
            self.trigger_shake()
        self.shake_timer = max(0.0, self.shake_timer - dt)
        self.warn_flash_phase += dt

    def _compute_shake_offset(self) -> tuple[int, int]:
        if self.shake_timer <= 0.0:
            return (0, 0)
        progress = self.shake_timer / config.SHAKE_DURATION
        magnitude = self.shake_intensity * progress
        ticks = pygame.time.get_ticks()
        return (
            int(math.sin(ticks * 0.07) * magnitude),
            int(math.sin(ticks * 0.09) * magnitude),
        )

    def scroll_empires(self, amount):
        self.empire_scroll = max(0, min(self._empire_scroll_limit, self.empire_scroll + amount))

    def empire_at(self, pos):
        for rect, empire in self._empire_row_rects:
            if rect.collidepoint(pos):
                return empire
        return None

    def _fit_font(self, target_height: int, label: str) -> pygame.font.Font:
        size = max(9, target_height)
        font = pygame.font.Font(None, size)
        while size > 9 and font.size(label)[1] > target_height:
            size -= 1
            font = pygame.font.Font(None, size)
        return font

    def _get_range_surface(self, radius_i: int, color: tuple[int, int, int]) -> pygame.Surface:
        key = (radius_i, color)
        cached = self._range_cache.get(key)
        if cached is not None:
            return cached

        if len(self._range_cache) > 600:
            self._range_cache.clear()

        diameter = radius_i * 2 + 4
        surface = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
        center = (radius_i + 2, radius_i + 2)

        fill_color = (*color, config.GUN_RANGE_FILL_ALPHA)
        pygame.draw.circle(surface, fill_color, center, radius_i)

        ring_color = (*color, config.GUN_RANGE_RING_ALPHA)
        ring_width = max(1, min(3, radius_i // 30 + 1))
        pygame.draw.circle(surface, ring_color, center, radius_i, ring_width)

        self._range_cache[key] = surface
        return surface

    def _visible_ranges(self, galaxy, camera):
        """Screen x, y, radius and owner of every gun range in view, garrisons first."""
        zoom = camera['zoom']
        points = galaxy.system_points()
        owners, ships = count_systems(galaxy.systems)
        held = np.flatnonzero(owners)
        fleets = [fleet for fleet in galaxy.fleets if not fleet.is_missile and not fleet.wormhole_duration]
        positions = [fleet.position for fleet in fleets]
        fleet_owners, fleet_ships = count_fleets(fleets)
        owners = np.concatenate((owners[held], fleet_owners)) - 1
        x = np.concatenate((points.x[held], np.array([position.x for position in positions], dtype=np.float64))) * zoom + camera['offset_x']
        y = np.concatenate((points.y[held], np.array([position.y for position in positions], dtype=np.float64))) * zoom + camera['offset_y']
        radius = config.GUN_RANGE_BASE * np.maximum(np.concatenate((ships[held], fleet_ships)), 1.0) ** config.GUN_RANGE_EXPONENT
        radius[len(held):] *= config.FLEET_GUN_RANGE_MULT
        radius = radius * zoom
        area = self._map_area
        gap_x = np.maximum(np.maximum(area.left - x, x - area.right), 0.0)
        gap_y = np.maximum(np.maximum(area.top - y, y - area.bottom), 0.0)
        visible = np.flatnonzero((radius >= 3) & (gap_x * gap_x + gap_y * gap_y <= (radius + 8.0) ** 2))
        radius = radius[visible].astype(np.int64)
        radius = np.where(radius > 96, radius - radius % (radius // 96 + 1), radius)
        return x[visible].astype(np.int64), y[visible].astype(np.int64), radius, owners[visible]

    def _draw_escort_ranges(self, galaxy, camera):
        entities = []
        for empire_id, ship in galaxy.command.ships.items():
            if ship.wormhole_duration:
                continue
            escorts = galaxy.empires[empire_id].escorts
            if escorts < 1.0:
                continue
            if empire_id != config.PLAYER_ID and not config.COMMAND_SHOW_ENEMY_CAPITALS:
                continue
            entities.append((ship.position, escorts))
        if not entities:
            return

        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sw = self.screen.get_width()
        sh = self.screen.get_height()
        margin = self.RANGE_CULL_MARGIN * zoom

        for position, escorts in entities:
            radius = escort_range(escorts) * zoom
            radius_i = int(radius)
            if radius_i < 3:
                continue

            screen_x = position.x * zoom + offset_x
            screen_y = position.y * zoom + offset_y
            if screen_x < -margin - radius or screen_x > sw + margin + radius:
                continue
            if screen_y < -margin - radius or screen_y > sh + margin + radius:
                continue

            surface = self._get_range_surface(radius_i, config.GATHERING_POINT_COLOR)
            topleft = (int(screen_x) - radius_i - 2, int(screen_y) - radius_i - 2)
            self.screen.blit(surface, topleft)

    def _draw_explosions(self, galaxy, camera):
        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sw = self.screen.get_width()
        sh = self.screen.get_height()

        for explosion in galaxy.explosions:
            progress = min(1.0, max(0.0, explosion.age / explosion.max_age))
            sx = int(explosion.pos.x * zoom + offset_x)
            sy = int(explosion.pos.y * zoom + offset_y)
            peak = max(4, int(explosion.peak_radius * zoom))
            if sx < -peak - 48 or sx > sw + peak + 48 or sy < -peak - 48 or sy > sh + peak + 48:
                continue
            seed = explosion.pos.x * 0.013 + explosion.pos.y * 0.017
            self._draw_nuclear_blast((sx, sy), peak, progress, explosion.age, seed, zoom)

    def _draw_nuclear_blast(self, center, peak: int, progress: float, age: float, seed: float, zoom: float) -> None:
        sx, sy = center
        scale = max(0.65, min(1.7, zoom))
        dark = config.BACKGROUND

        flash = max(0.0, 1.0 - progress / 0.055)
        if flash > 0.0:
            flash_radius = max(2, int(peak * (0.055 + 0.14 * (1.0 - flash))))
            pygame.draw.circle(self.screen, (255, 255, 245), center, flash_radius)
            pygame.draw.circle(self.screen, (255, 226, 170), center, max(2, int(flash_radius * 1.75)), max(1, int(3 * scale)))
            pygame.draw.circle(self.screen, (255, 130, 52), center, max(3, int(flash_radius * 2.25)), max(1, int(2 * scale)))

        for wave in range(3):
            delay = wave * 0.055
            wave_phase = min(1.0, max(0.0, (progress - delay) / 0.27))
            if wave_phase <= 0.0:
                continue
            ease = 1.0 - (1.0 - wave_phase) ** 2.8
            radius = max(2, int(peak * (0.035 + 0.96 * ease)))
            fade = min(1.0, max(0.0, (1.0 - wave_phase) * 1.9))
            fade *= min(1.0, max(0.0, (0.54 - progress + delay) * 3.2))
            if fade <= 0.0:
                continue
            width = max(1, int((8 - wave * 2) * scale * fade))
            red = (160, 34, 18)
            orange = (int(130 + 125 * fade), int(34 + 123 * fade), int(18 + 62 * fade))
            pale = (int(95 + 160 * fade), int(42 + 193 * fade), int(25 + 185 * fade))
            pygame.draw.circle(self.screen, red, center, radius, width + max(1, int(3 * scale)))
            pygame.draw.circle(self.screen, orange, center, radius, width)
            pygame.draw.circle(self.screen, pale, center, max(1, radius - max(1, width)), max(1, int(scale)))

        if progress < 0.78:
            expansion = min(1.0, progress / 0.22)
            if progress < 0.22:
                fireball = 0.075 + 0.275 * (1.0 - (1.0 - expansion) ** 1.5)
            else:
                contraction = min(1.0, (progress - 0.22) / 0.56)
                fireball = 0.35 * (1.0 - contraction) ** 1.35
            heat = max(0.0, 1.0 - max(0.0, progress - 0.18) / 0.6)
            outer_radius = max(2, int(peak * fireball))
            outer_color = tuple(int(dark[i] + ((115, 25, 12)[i] - dark[i]) * heat) for i in range(3))
            red_color = tuple(int(dark[i] + ((230, 55, 18)[i] - dark[i]) * heat) for i in range(3))
            orange_color = tuple(int(dark[i] + ((255, 132, 35)[i] - dark[i]) * heat) for i in range(3))
            gold_color = tuple(int(dark[i] + ((255, 211, 116)[i] - dark[i]) * heat) for i in range(3))
            core_color = tuple(int(dark[i] + ((255, 249, 225)[i] - dark[i]) * heat) for i in range(3))
            pygame.draw.circle(self.screen, outer_color, center, outer_radius)
            pygame.draw.circle(self.screen, red_color, center, max(1, int(outer_radius * 0.82)))
            pygame.draw.circle(self.screen, orange_color, center, max(1, int(outer_radius * 0.61)))
            pygame.draw.circle(self.screen, gold_color, center, max(1, int(outer_radius * 0.37)))
            pygame.draw.circle(self.screen, core_color, center, max(1, int(outer_radius * 0.17)))
            if heat > 0.35:
                pygame.draw.circle(self.screen, (255, 192, 92), center, outer_radius, max(1, int(3 * scale * heat)))

        if progress < 0.9:
            debris_phase = min(1.0, progress / 0.9)
            debris_ease = 1.0 - (1.0 - debris_phase) ** 1.7
            debris_fade = max(0.0, 1.0 - debris_phase ** 1.35)
            reach = peak * (0.11 + 0.88 * debris_ease)
            count = 24
            for index in range(count):
                angle = seed + index * (math.tau / count) + math.sin(age * 2.7 + index * 1.9) * 0.025
                variation = 0.78 + 0.22 * math.sin(index * 2.37 + seed * 3.0)
                distance = reach * variation
                px = int(sx + math.cos(angle) * distance)
                py = int(sy + math.sin(angle) * distance)
                trail_length = max(2, int(peak * (0.018 + 0.035 * (1.0 - debris_phase))))
                tx = int(px - math.cos(angle) * trail_length)
                ty = int(py - math.sin(angle) * trail_length)
                ember = (255, int(95 + 125 * debris_fade), int(32 + 95 * debris_fade))
                hot_ember = (255, int(175 + 70 * debris_fade), int(120 + 100 * debris_fade))
                pygame.draw.line(self.screen, (105, 34, 16), (tx, ty), (px, py), max(2, int(4 * scale * debris_fade)))
                pygame.draw.line(self.screen, ember, (tx, ty), (px, py), max(1, int(2 * scale * debris_fade)))
                pygame.draw.circle(self.screen, hot_ember, (px, py), max(1, int(1.7 * scale * debris_fade)))

        if progress > 0.16:
            afterglow = max(0.0, 1.0 - (progress - 0.16) / 0.84)
            afterglow_radius = max(2, int(peak * (0.18 + 0.78 * min(1.0, progress / 0.5))))
            after_color = (int(65 + 110 * afterglow), int(22 + 38 * afterglow), int(18 + 18 * afterglow))
            pygame.draw.circle(self.screen, after_color, center, afterglow_radius, max(1, int(2 * scale * afterglow)))

    def _prepare_hyperlanes(self, galaxy, player, camera, valid_targets):
        selected = player.selected_system_ids
        if not selected and player.selected_system_id is not None:
            selected = {player.selected_system_id}
        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sw = self.screen.get_width()
        sh = self.screen.get_height()
        key = (galaxy, id(galaxy.systems), self.screen.get_size(), zoom, offset_x, offset_y,
               frozenset(selected), frozenset(valid_targets) if selected else None)
        if key == self._lane_layer_key and self._lane_layer is not None:
            return self._lane_layer
        layer = self._lane_layer
        if layer is None or layer.get_size() != (sw, sh):
            layer = self._lane_layer = self._space_background.copy()
        else:
            layer.blit(self._space_background, (0, 0))
        line_width = max(1, int((4 if selected else 3) * zoom))
        points = galaxy.system_points()
        xs = (points.x * zoom + offset_x).tolist()
        ys = (points.y * zoom + offset_y).tolist()
        draw_line = pygame.draw.line

        for first_id, second_id in galaxy.edges:
            first_x = xs[first_id]
            first_y = ys[first_id]
            second_x = xs[second_id]
            second_y = ys[second_id]

            if first_x < -20 and second_x < -20 or first_x > sw + 20 and second_x > sw + 20:
                continue
            if first_y < -20 and second_y < -20 or first_y > sh + 20 and second_y > sh + 20:
                continue

            if selected and ((first_id in selected and second_id in valid_targets) or (second_id in selected and first_id in valid_targets)):
                draw_line(layer, (35, 75, 90), (first_x, first_y), (second_x, second_y), line_width + 4)
                draw_line(layer, config.LANE_HIGHLIGHT, (first_x, first_y), (second_x, second_y), line_width)
                draw_line(layer, (190, 230, 215), (first_x, first_y), (second_x, second_y), 1)
            else:
                draw_line(layer, config.LANE_COLOR, (first_x, first_y), (second_x, second_y), line_width)
        self._lane_layer_key = key
        return layer

    def _draw_wormholes(self, galaxy, camera):
        if not galaxy.wormholes.links:
            return
        width, height = self.screen.get_size()
        zoom = camera["zoom"]
        radius = max(10, min(24, int(config.OWNED_STAR_RADIUS * zoom + 7)))
        size = self.screen.get_size()
        if getattr(self, "_wormhole_layer", None) is None or self._wormhole_layer.get_size() != size:
            self._wormhole_layer = pygame.Surface(size, pygame.SRCALPHA)
        layer = self._wormhole_layer
        viewport = self.screen.get_rect()
        for link in galaxy.wormholes.links.values():
            phase = link.phase(galaxy.sim_time)
            if phase == "closed":
                continue
            if phase == "forming":
                color = config.WORMHOLE_FORMING_COLOR
                label = f"FORMING {math.ceil(link.opens_at - galaxy.sim_time)}s"
            elif phase == "closing":
                color = config.WORMHOLE_CLOSING_COLOR
                label = f"CLOSING {math.ceil(link.closes_at - galaxy.sim_time)}s"
            else:
                color = config.WORMHOLE_ACTIVE_COLOR
                label = "PERMANENT WORMHOLE" if link.permanent else "WORMHOLE OPEN"
            points = [(int(galaxy.systems[sid].pos.x * zoom + camera["offset_x"]),
                       int(galaxy.systems[sid].pos.y * zoom + camera["offset_y"])) for sid in link.key]
            text = self.tiny_font.render(label, True, color)
            padding = max(2 * radius + 32, text.get_width() // 2 + 8, radius + text.get_height() + 8)
            x0, y0 = min(p[0] for p in points), min(p[1] for p in points)
            x1, y1 = max(p[0] for p in points), max(p[1] for p in points)
            dirty = pygame.Rect(x0 - padding, y0 - padding, x1 - x0 + 2 * padding + 1, y1 - y0 + 2 * padding + 1).clip(viewport)
            if not dirty.width or not dirty.height:
                continue
            layer.fill((0, 0, 0, 0), dirty)
            if phase == "forming":
                t = self.warn_flash_phase
                fraction = max(0.0, min(1.0, 1.0 - (link.opens_at - galaxy.sim_time) / max(config.WORMHOLE_PRESETS[galaxy.wormholes.difficulty]["formation"][1], 0.01)))
                ax, ay = points[0]
                bx, by = points[1]
                dx, dy = bx - ax, by - ay
                length = max(1.0, math.hypot(dx, dy))
                nx, ny = -dy / length, dx / length
                for strand in range(3):
                    path = [points[0]]
                    for i in range(1, 16):
                        f = i / 16
                        wobble = math.sin(f * 25 + t * 6 + strand * 2) * (3 + 9 * (1 - fraction)) * math.sin(math.pi * f)
                        path.append((int(ax + dx * f + nx * wobble), int(ay + dy * f + ny * wobble)))
                    path.append(points[1])
                    pygame.draw.lines(layer, (*color, 45 + strand * 20), False, path, 1)
            else:
                pygame.draw.line(layer, (*color, 105), points[0], points[1], 1)
            for x, y in points:
                if not (-radius <= x <= width + radius and -radius <= y <= height + radius):
                    continue
                pygame.draw.circle(layer, (*color, 120), (x, y), radius, 2)
                pygame.draw.circle(layer, (*color, 65), (x, y), radius + 4, 1)
                if phase == "forming":
                    for i in range(24):
                        angle = i * 2.399963 + t * (1.2 + i % 3 * 0.25)
                        spiral = ((i / 24 - t * 0.22) % 1.0)
                        distance = radius + spiral * (radius + 20) * (1.1 - fraction * 0.65)
                        px = int(x + math.cos(angle) * distance)
                        py = int(y + math.sin(angle) * distance)
                        pygame.draw.circle(layer, (*color, 45 + int((1 - spiral) * 125)), (px, py), 1 + i % 2)
                tx = max(0, min(width - text.get_width(), x - text.get_width() // 2))
                ty = max(0, min(height - text.get_height(), y - radius - text.get_height() - 5))
                text.set_alpha(185)
                layer.blit(text, (tx, ty))
            self.screen.blit(layer, dirty.topleft, dirty)

    def _draw_message_log(self, player):
        width = min(390, max(180, self.screen.get_width() // 3))
        height = min(200, max(100, self.screen.get_height() // 4))
        rect = pygame.Rect(self.screen.get_width() - width - 12, config.TOP_BAR_HEIGHT + 10, width, height)
        self.message_log_rect = rect
        if not player.message_history:
            return
        end = max(1, len(player.message_history) - player.message_scroll)
        key = (id(player.message_history), len(player.message_history), end, width, height, player.message_history[-1])
        if getattr(self, "_message_log_key", None) != key:
            self._message_log_key = key
            panel = pygame.Surface((width, height), pygame.SRCALPHA)
            panel.fill((12, 19, 31, 175))
            pygame.draw.rect(panel, (100, 145, 165, 130), panel.get_rect(), 1, border_radius=5)
            title = self.small_font.render("EVENT LOG  /  scroll to review", True, config.TEXT)
            panel.blit(title, (9, 5))
            y = height - 8
            for message in reversed(player.message_history[max(0, end - 30):end]):
                achievement = message.startswith("Achievement unlocked:")
                font = self.small_font if achievement else self.tiny_font
                lines = []
                line = ""
                for word in message.split():
                    candidate = (line + " " + word).strip()
                    if line and font.size(candidate)[0] > width - 22:
                        lines.append(line)
                        line = word
                    else:
                        line = candidate
                if line:
                    lines.append(line)
                if achievement:
                    color = (255, 221, 110)
                else:
                    color = (255, 145, 145) if any(word in message.lower() for word in ("refused", "nuclear launch", "nuclear missile inbound")) else config.TEXT
                for line in reversed(lines):
                    y -= font.get_height()
                    if y < 27:
                        y = 0
                        break
                    if achievement:
                        pygame.draw.rect(panel, (85, 62, 22, 215), (5, y, width - 10, font.get_height()))
                        pygame.draw.rect(panel, color, (5, y, 3, font.get_height()))
                    panel.blit(font.render(line, True, color), (12 if achievement else 10, y))
                y -= 5
                if y < 27:
                    break
            self._message_log_layer = panel
        self.screen.blit(self._message_log_layer, rect.topleft)

    def _draw_wormhole_transits(self, galaxy, camera, incoming):
        if not incoming:
            return
        width, height = self.screen.get_size()
        for destination, (count, eta) in incoming.items():
            point = galaxy.systems[destination].pos
            x = int(point.x * camera["zoom"] + camera["offset_x"])
            y = int(point.y * camera["zoom"] + camera["offset_y"])
            if 0 <= x < width and 0 <= y < height:
                text = self.tiny_font.render(f"{count} IN TRANSIT / {math.ceil(eta)}s", True, config.WORMHOLE_ACTIVE_COLOR)
                x = max(0, min(width - text.get_width(), x - text.get_width() // 2))
                y = min(height - text.get_height(), y + 18)
                self.screen.fill(config.BACKGROUND, (x - 1, y, text.get_width() + 2, text.get_height()))
                self.screen.blit(text, (x, y))

    def _draw_fleets(self, galaxy, camera):
        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sw = self.screen.get_width()
        sh = self.screen.get_height()

        incoming = {}
        fleets = []
        for fleet in galaxy.fleets:
            if not fleet.wormhole_duration:
                fleets.append(fleet)
            elif fleet.owner_id == config.PLAYER_ID and not fleet.is_missile:
                destination = fleet.route[fleet.route_index]
                count, eta = incoming.get(destination, (0, 0.0))
                incoming[destination] = (count + int(fleet.ships), max(eta, (1.0 - fleet.segment_progress) * fleet.wormhole_duration))
        if not fleets:
            return incoming

        positions = [fleet.position for fleet in fleets]
        screen_x = np.array([position.x for position in positions]) * zoom + offset_x
        screen_y = np.array([position.y for position in positions]) * zoom + offset_y
        visible = np.flatnonzero((screen_x >= -30) & (screen_x <= sw + 30) & (screen_y >= -30) & (screen_y <= sh + 30))
        if self._fleet_looks_key != (zoom, id(self.small_font)):
            self._fleet_looks_key = (zoom, id(self.small_font))
            self._fleet_looks.clear()
        looks = self._fleet_looks
        markers = []
        labels = []
        for index, x, y in zip(visible.tolist(), screen_x[visible].astype(np.int64).tolist(), screen_y[visible].astype(np.int64).tolist()):
            fleet = fleets[index]
            if fleet.is_missile:
                self.screen.blits(markers, False)
                markers.clear()
                self._draw_missile(galaxy, fleet, x, y, zoom)
                continue
            route = fleet.route
            leg = fleet.route_index
            key = (fleet.owner_id, route[leg - 1], route[leg] if leg < len(route) else None, int(fleet.ships))
            look = looks.get(key)
            if look is None:
                look = self._fleet_look(galaxy, fleet, key[3], zoom)
                if key[2] is not None:
                    if len(looks) >= 20000:
                        looks.clear()
                    looks[key] = look
            marker, marker_x, marker_y, shape, label, label_x, label_y = look
            if marker is not None:
                markers.append((marker, (x + marker_x, y + marker_y)))
            elif shape is not None:
                self.screen.blits(markers, False)
                markers.clear()
                self._paint_fleet(self.screen, x, y, *shape)
            labels.append((label, (x + label_x, y + label_y)))
        self.screen.blits(markers, False)
        self.screen.blits(labels, False)
        return incoming

    def _fleet_look(self, galaxy, fleet, ships, zoom):
        """(marker or None, dx, dy, shape or None, label, dx, dy) shared by fleets of this size on the same lane."""
        size = min(1.4 * (max(1, ships) ** 0.35) * zoom, 36)
        systems = galaxy.systems
        route = fleet.route
        index = fleet.route_index
        if len(route) > 1 and index < len(route):
            lane = (route[index - 1], route[index])
            direction = self._lane_directions.get(lane)
            if direction is None:
                direction = self._lane_directions[lane] = self._heading(systems[lane[0]].pos, systems[lane[1]].pos)
        else:
            direction = self._heading(fleet.position, systems[fleet.target_id].pos)
        marker = shape = None
        if direction:
            dx, dy = direction[0] * zoom, direction[1] * zoom
            tail = size * 0.6
            half = size * 0.4
            notch = tail - size * 0.5
            engine = tail + max(3, int(size * 0.9))
            geometry = (
                round(dx * size * 1.2), round(dy * size * 1.2),
                round(dy * half - dx * tail), round(-dx * half - dy * tail),
                round(-dx * notch), round(-dy * notch),
                round(-dy * half - dx * tail), round(dx * half - dy * tail),
                round(-dx * tail), round(-dy * tail),
                round(-dx * engine), round(-dy * engine),
            )
            widths = (max(2, int(size * 0.32)), max(1, int(size * 0.12)), max(1, int(size * 0.13)))
            shape = (galaxy.empires[fleet.owner_id].color, geometry, widths)
            marker = self._batch.sprite(shape, max(map(abs, geometry)) + max(widths) + 2, self._paint_fleet)
        label = self._fleet_labels.get(ships)
        if label is None:
            if len(self._fleet_labels) > 4096:
                self._fleet_labels.clear()
            plain = self.small_font.render(str(ships), True, config.TEXT)
            label = self._fleet_labels[ships] = pygame.Surface((plain.get_width() + 4, plain.get_height() + 2), pygame.SRCALPHA)
            label.fill((0, 0, 0, 160))
            label.blit(plain, (2, 1))
        return *(marker or (None, 0, 0)), shape, label, -((label.get_width() - 4) // 2), -int(size) - 8

    @staticmethod
    def _heading(start, end):
        """Unit vector from start to end, or None when they coincide."""
        direction = end - start
        return tuple(direction.normalize()) if direction.length_squared() > 0.0 else None

    @staticmethod
    def _paint_fleet(surface, x, y, color, geometry, widths):
        points = [(x + geometry[index], y + geometry[index + 1]) for index in range(0, 12, 2)]
        hull, engine_start, engine_end = points[:4], points[4], points[5]
        pygame.draw.polygon(surface, color, hull)
        pygame.draw.polygon(surface, (min(255, color[0] + 50), min(255, color[1] + 50), min(255, color[2] + 50)), hull, 1)
        pygame.draw.line(surface, (70, 190, 255), engine_start, engine_end, widths[0])
        pygame.draw.line(surface, (205, 245, 255), engine_start, engine_end, widths[1])
        pygame.draw.circle(surface, (225, 245, 255), (x, y), widths[2])

    def _draw_command_ships(self, galaxy, player, camera):
        zoom = camera['zoom']
        for empire_id, ship in galaxy.command.ships.items():
            if ship.wormhole_duration:
                if empire_id == config.PLAYER_ID:
                    target = galaxy.systems[ship.route[ship.route_index]]
                    label = self.tiny_font.render(f"FLAGSHIP IN TRANSIT / {math.ceil((1 - ship.segment_progress) * ship.wormhole_duration)}s", True, config.WORMHOLE_ACTIVE_COLOR)
                    self.screen.blit(label, label.get_rect(midtop=(int(target.pos.x * zoom + camera["offset_x"]), int(target.pos.y * zoom + camera["offset_y"]) + 25)))
                continue
            player_ship = empire_id == config.PLAYER_ID
            if not player_ship and not config.COMMAND_SHOW_ENEMY_CAPITALS:
                continue
            center = (
                int(ship.position.x * zoom + camera['offset_x']),
                int(ship.position.y * zoom + camera['offset_y']),
            )
            if not (-80 <= center[0] <= self.screen.get_width() + 80 and -80 <= center[1] <= self.screen.get_height() + 80):
                continue
            size = max(6, min(18, int(10 * zoom)))
            color = galaxy.empires[empire_id].color
            if sum(color) < 180:
                color = config.COMMAND_DARK_EMPIRE_MARKER_COLOR
            ring_radius = size + (8 if ship.system_id is not None else 4)
            pygame.draw.circle(self.screen, color, center, ring_radius, 2 if ship.system_id is not None else 1)
            points = [
                (center[0], center[1] - size),
                (center[0] + size, center[1]),
                (center[0], center[1] + size),
                (center[0] - size, center[1]),
            ]
            pygame.draw.polygon(self.screen, color, points)
            pygame.draw.polygon(self.screen, config.BACKGROUND, points, 2)
            if player_ship:
                escorts = galaxy.empires[empire_id].escorts
                if escorts >= 1.0:
                    self._draw_escort_badge(center, escorts, ring_radius, zoom)
            if config.COMMAND_SHOW_ENEMY_CAPITALS:
                label_text = "CAPITAL" if ship.system_id is not None else "COMMAND SHIP"
                label = self.small_font.render(label_text, True, color)
                label_pos = label.get_rect(midbottom=(center[0], center[1] - ring_radius - 5))
                panel = label_pos.inflate(8, 4)
                pygame.draw.rect(self.screen, config.PANEL, panel, border_radius=3)
                self.screen.blit(label, label_pos)

    def _draw_escort_badge(self, center, escorts: float, ring_radius: int, zoom: float) -> None:
        pulse = int(math.sin(self.warn_flash_phase * 4.0) * 2)
        shield_radius = ring_radius + max(4, int(4 * zoom)) + pulse
        pygame.draw.circle(self.screen, config.VALID_TARGET_COLOR, center, shield_radius, 2)

        label_text = f"ESC {escorts:.0f}"
        label = self._escort_label_cache.get(label_text)
        if label is None:
            label = self.small_font.render(label_text, True, config.TEXT)
            self._escort_label_cache[label_text] = label

        label_pos = label.get_rect(midbottom=(center[0], center[1] - shield_radius - 4))
        panel = label_pos.inflate(10, 5)
        panel_bg = pygame.Surface((panel.width, panel.height), pygame.SRCALPHA)
        panel_bg.fill((*config.PANEL, 210))
        pygame.draw.rect(panel_bg, (*config.VALID_TARGET_COLOR, 230), panel_bg.get_rect(), 1, border_radius=3)
        self.screen.blit(panel_bg, panel.topleft)
        self.screen.blit(label, label_pos)

    def _draw_missile(self, galaxy, fleet, sx: int, sy: int, zoom: float) -> None:
        pulse = (math.sin(self.warn_flash_phase * 12.0) + 1.0) * 0.5
        scale = max(0.7, min(1.7, zoom))
        direction = pygame.Vector2(1.0, 0.0)
        if len(fleet.route) > 1 and fleet.route_index < len(fleet.route):
            current_node = galaxy.systems[fleet.route[fleet.route_index - 1]]
            next_node = galaxy.systems[fleet.route[fleet.route_index]]
            direction = next_node.pos - current_node.pos
            if direction.length_squared() > 0.0:
                direction = direction.normalize()
        dx = direction.x
        dy = direction.y
        px = -dy
        py = dx
        trail_len = (34.0 + pulse * 10.0) * scale
        trail_start = (int(sx - dx * trail_len), int(sy - dy * trail_len))
        trail_end = (int(sx - dx * trail_len * 0.18), int(sy - dy * trail_len * 0.18))
        pygame.draw.line(self.screen, (65, 19, 18), trail_start, (sx, sy), max(7, int(10 * scale)))
        pygame.draw.line(self.screen, (175, 43, 19), trail_start, (sx, sy), max(5, int(7 * scale)))
        pygame.draw.line(self.screen, (255, 92, 27), trail_start, (sx, sy), max(3, int(4 * scale)))
        pygame.draw.line(self.screen, (255, 207, 126), trail_start, trail_end, max(1, int(2 * scale)))
        for index in range(3):
            offset = trail_len * (0.34 + index * 0.19)
            plume_center = (int(sx - dx * offset), int(sy - dy * offset))
            plume_radius = max(1, int((4 - index) * scale * (0.7 + pulse * 0.3)))
            pygame.draw.circle(self.screen, (255, 83 + index * 25, 25), plume_center, plume_radius)
        halo_radius = max(7, int((9 + pulse * 3) * scale))
        pygame.draw.circle(self.screen, (100, 25, 17), (sx, sy), halo_radius + 4)
        pygame.draw.circle(self.screen, (255, 72, 27), (sx, sy), halo_radius, max(1, int(2 * scale)))
        tip = (int(sx + dx * 7 * scale), int(sy + dy * 7 * scale))
        rear = (int(sx - dx * 6 * scale), int(sy - dy * 6 * scale))
        side_a = (int(sx + px * 4 * scale), int(sy + py * 4 * scale))
        side_b = (int(sx - px * 4 * scale), int(sy - py * 4 * scale))
        pygame.draw.polygon(self.screen, (255, 112, 42), (tip, side_a, rear, side_b))
        pygame.draw.polygon(self.screen, (255, 231, 178), (tip, (int(sx + px * 1.5 * scale), int(sy + py * 1.5 * scale)), rear, (int(sx - px * 1.5 * scale), int(sy - py * 1.5 * scale))))
        pygame.draw.circle(self.screen, (255, 255, 242), (sx, sy), max(2, int(2.5 * scale)))
        if self._missile_label is not None and self._missile_label_bg is not None:
            lx = sx - self._missile_label.get_width() // 2
            ly = sy + halo_radius + 5
            self.screen.blit(self._missile_label_bg, (lx - 4, ly - 3))
            self.screen.blit(self._missile_label, (lx, ly))

    def _draw_nuke_target_preview(self, galaxy, player, camera) -> None:
        if not getattr(player, "nuke_targeting", False):
            return
        hovered_id = player.hovered_system_id
        if hovered_id is None:
            return
        system = galaxy.systems[hovered_id]

        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sx = int(system.pos.x * zoom + offset_x)
        sy = int(system.pos.y * zoom + offset_y)
        radius = int(config.NUCLEAR_EFFECT_RADIUS * zoom)

        pulse = (math.sin(self.warn_flash_phase * 6.0) + 1.0) * 0.5
        color = (255, 80 + int(60 * pulse), 60)

        sw = self.screen.get_width()
        sh = self.screen.get_height()
        if sx < -radius - 50 or sx > sw + radius + 50:
            return
        if sy < -radius - 50 or sy > sh + radius + 50:
            return

        if radius > 2:
            pygame.draw.circle(self.screen, color, (sx, sy), radius, 3)

            affected = sum(
                1
                for other in galaxy.systems
                if other.pos.distance_to(system.pos) < config.NUCLEAR_EFFECT_RADIUS
            )
            label = self.small_font.render(
                f"{affected} system{'s' if affected != 1 else ''} in blast",
                True,
                color,
            )
            bg = pygame.Surface((label.get_width() + 8, label.get_height() + 4), pygame.SRCALPHA)
            bg.fill((0, 0, 0, 170))
            ly = sy - radius - label.get_height() - 12
            if ly < config.TOP_BAR_HEIGHT + 4:
                ly = sy + radius + 8
            self.screen.blit(bg, (sx - label.get_width() // 2 - 4, ly - 2))
            self.screen.blit(label, (sx - label.get_width() // 2, ly))

    def _draw_combat_shots(self, galaxy, camera):
        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        sw = self.screen.get_width()
        sh = self.screen.get_height()
        scale = max(0.65, min(1.7, zoom))
        tail_length_scale = max(0.85, min(1.3, zoom))

        shots = galaxy.combat_shots
        screen = self.screen
        draw_line = pygame.draw.line
        draw_circle = pygame.draw.circle
        draw_polygon = pygame.draw.polygon
        hypot = math.hypot
        radius = max(1.5, 2.5 * scale)
        dark_width = max(4, int(7 * scale))
        main_width = max(2, int(4 * scale))
        hot_width = max(1, int(2 * scale))
        head_radius = max(3, int(radius * 1.8))
        core_radius = max(1, int(radius * 0.68))
        nose_length = radius * 2.2
        rear_length = radius * 1.6
        wing_length = radius * 1.05
        inner_length = radius * 0.42
        hot_add = 255 * 0.42
        core_color = (255, 255, 250)
        spark_color = (255, 255, 245)
        left_limit = -24
        right_limit = sw + 24
        bottom_limit = sh + 24
        for shot in shots:
            progress = 1.0 - shot.lifetime / shot.max_lifetime
            progress = min(1.0, max(0.0, progress))
            start = shot.start
            end = shot.end
            start_x = start.x * zoom + offset_x
            start_y = start.y * zoom + offset_y
            delta_x = (end.x - start.x) * zoom
            delta_y = (end.y - start.y) * zoom
            path_length = hypot(delta_x, delta_y)
            if path_length < 0.5:
                continue
            direction_x = delta_x / path_length
            direction_y = delta_y / path_length
            head_x = start_x + delta_x * progress
            head_y = start_y + delta_y * progress
            tail_length = min(38.0, max(14.0, path_length * 0.16)) * tail_length_scale
            if head_x < left_limit - tail_length or head_x > right_limit + tail_length:
                continue
            if head_y < left_limit - tail_length or head_y > bottom_limit + tail_length:
                continue
            tail = (int(head_x - direction_x * tail_length), int(head_y - direction_y * tail_length))

            fade = max(0.38, 1.0 - progress * 0.28)
            base = shot.color
            red = int(base[0] * fade)
            green = int(base[1] * fade)
            blue = int(base[2] * fade)
            color = (red, green, blue)
            hot_color = (int(red * 0.58 + hot_add), int(green * 0.58 + hot_add), int(blue * 0.58 + hot_add))
            head = (int(head_x), int(head_y))
            draw_line(screen, (int(red * 0.34), int(green * 0.34), int(blue * 0.34)), tail, head, dark_width)
            draw_line(screen, color, tail, head, main_width)
            draw_line(screen, hot_color, tail, head, hot_width)
            draw_circle(screen, color, head, head_radius)
            draw_circle(screen, spark_color, head, core_radius)

            perpendicular_x = -direction_y
            perpendicular_y = direction_x
            nose = (int(head_x + direction_x * nose_length), int(head_y + direction_y * nose_length))
            rear = (int(head_x - direction_x * rear_length), int(head_y - direction_y * rear_length))
            wing_a = (int(head_x + perpendicular_x * wing_length), int(head_y + perpendicular_y * wing_length))
            wing_b = (int(head_x - perpendicular_x * wing_length), int(head_y - perpendicular_y * wing_length))
            draw_polygon(screen, hot_color, (nose, wing_a, rear, wing_b))
            inner_a = (int(head_x + perpendicular_x * inner_length), int(head_y + perpendicular_y * inner_length))
            inner_b = (int(head_x - perpendicular_x * inner_length), int(head_y - perpendicular_y * inner_length))
            draw_polygon(screen, core_color, (nose, inner_a, rear, inner_b))

    IMPACT_FRAMES_PER_SECOND = 120

    def _draw_combat_impacts(self, galaxy, camera):
        zoom = camera['zoom']
        offset_x = camera['offset_x']
        offset_y = camera['offset_y']
        right = self.screen.get_width() + 44
        bottom = self.screen.get_height() + 44
        scale = max(0.65, min(1.7, zoom))
        extent = int(38 * scale) + 3
        frames = self.IMPACT_FRAMES_PER_SECOND
        batch = self._batch
        for impact in galaxy.combat_impacts:
            x = int(impact.pos.x * zoom + offset_x)
            y = int(impact.pos.y * zoom + offset_y)
            if -44 <= x <= right and -44 <= y <= bottom:
                batch.stamp((impact.color, round(impact.age * frames), impact.max_age, scale), x, y, extent, self._paint_impact)
        batch.flush()

    def _paint_impact(self, surface, sx, sy, base, frame, max_age, scale):
        age = frame / self.IMPACT_FRAMES_PER_SECOND
        progress = min(1.0, max(0.0, age / max_age))
        fade = (1.0 - progress) ** 1.7
        if fade <= 0.0:
            return

        def blend(color, strength):
            return tuple([max(0, min(255, int(dark + (channel - dark) * strength))) for dark, channel in zip(config.BACKGROUND, color)])

        radius = max(2, int((4.0 + 19.0 * (1.0 - (1.0 - progress) ** 2.2)) * scale))
        ring_color = blend(base, fade)
        hot_color = blend([channel * 0.45 + 255 * 0.55 for channel in base], fade)
        center = (sx, sy)
        pygame.draw.circle(surface, ring_color, center, radius, max(1, int(2.4 * scale * fade)))
        pygame.draw.circle(surface, hot_color, center, max(1, int(radius * 0.58)), max(1, int(1.5 * scale * fade)))
        core_fade = max(0.0, 1.0 - progress / 0.62)
        if core_fade > 0.0:
            pygame.draw.circle(surface, hot_color, center, max(2, int((5.0 - 2.5 * progress) * scale)))
            pygame.draw.circle(surface, blend((255, 255, 255), core_fade), center, max(1, int(2.0 * scale * core_fade)))
        inner = max(1.0, radius * 0.34)
        ray_width = max(1, int(2.0 * scale * fade))
        for ray in range(8):
            angle = ray * (math.tau / 8.0) + age * (2.2 if ray % 2 else -1.7)
            reach = inner + (5.0 + (ray % 3) * 2.2) * scale * fade
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            pygame.draw.line(surface, ring_color, (int(sx + cos_a * inner), int(sy + sin_a * inner)), (int(sx + cos_a * reach), int(sy + sin_a * reach)), ray_width)

    def _get_ship_font(self, font_size: int) -> pygame.font.Font:
        font = self._ship_font_cache.get(font_size)
        if font is None:
            if len(self._ship_font_cache) > 32:
                self._ship_font_cache.clear()
            font = pygame.font.Font(None, font_size)
            self._ship_font_cache[font_size] = font
        return font

    def _get_ship_label(self, font_size: int, text: str) -> pygame.Surface:
        key = (font_size, text)
        surface = self._ship_label_cache.get(key)
        if surface is None:
            if len(self._ship_label_cache) > 4096:
                self._ship_label_cache.clear()
            surface = self._ship_label_cache[key] = self._get_ship_font(font_size).render(text, True, config.TEXT)
        return surface

    def _draw_selection_box(self, player):
        rect = player.selection_box()
        if rect is None:
            return
        pygame.draw.rect(self.screen, config.SELECTION_COLOR, rect, 2)
        inner = rect.inflate(-4, -4)
        if inner.width > 0 and inner.height > 0:
            pygame.draw.rect(self.screen, config.LANE_HIGHLIGHT, inner, 1)

    def _visible_systems(self, galaxy, camera):
        """(system, screen x, screen y) for every system in view, kept until the camera moves."""
        zoom = camera['zoom']
        width, height = self.screen.get_size()
        key = (id(galaxy.systems), zoom, camera['offset_x'], camera['offset_y'], width, height)
        if key != self._systems_view_key:
            self._systems_view_key = key
            points = galaxy.system_points()
            x = points.x * zoom + camera['offset_x']
            y = points.y * zoom + camera['offset_y']
            inside = np.flatnonzero((x >= -60.0) & (x <= width + 60.0) & (y >= -60.0) & (y <= height + 60.0))
            systems = galaxy.systems
            self._systems_view = [(systems[index], sx, sy) for index, sx, sy in zip(
                inside.tolist(), x[inside].astype(np.int64).tolist(), y[inside].astype(np.int64).tolist())]
        return self._systems_view

    def _draw_systems(self, galaxy, player, camera, valid_targets):
        pulse_phase = pygame.time.get_ticks() / 500.0
        zoom = camera['zoom']
        neutral_radius = config.STAR_RADIUS * zoom
        owned_radius = config.OWNED_STAR_RADIUS * zoom
        pulse = 2 * zoom
        font_size = int(18 * max(1, int(zoom)))
        marked = set(valid_targets)
        marked.update(galaxy.gathering_points)
        marked.update(player.selected_system_ids or {player.selected_system_id})
        marked.add(player.hovered_system_id)

        empire_colors = [empire.color for empire in galaxy.empires]
        batch = self._batch
        labels = []
        stars = {}
        sin = math.sin
        for system, sx, sy in self._visible_systems(galaxy, camera):
            if system.owner_id is None:
                color = config.NEUTRAL_COLOR
                radius = neutral_radius
                star = int(radius)
            else:
                color = empire_colors[system.owner_id]
                radius = owned_radius
                star = int(radius + int(sin(pulse_phase + system.id) * 2 * zoom)) if pulse >= 1.0 else int(radius)
            if system.id in marked:
                self._draw_system_marks(galaxy, player, system, sx, sy, radius, zoom, pulse_phase, valid_targets)
            look = stars.get((color, star))
            if look is None:
                halo = max(star + 3, int((star + 7) * max(0.7, zoom)))
                shape = (color, halo, star + int(2 * zoom), star)
                look = stars[(color, star)] = (batch.sprite(shape, halo + 1, self._paint_star), shape)
            if look[0] is not None:
                batch.place(look[0], sx, sy)
            else:
                self._paint_star(batch.direct(), sx, sy, *look[1])
            labels.append((self._get_ship_label(font_size, str(int(system.ships))), (sx + star + 5, sy - 8)))
        batch.flush()
        if labels:
            self.screen.blits(labels, False)

    @staticmethod
    def _paint_star(surface, x, y, color, halo, core, star):
        pygame.draw.circle(surface, tuple(int(channel * 0.42) for channel in color), (x, y), halo, 1)
        pygame.draw.circle(surface, config.STAR_CORE_COLOR, (x, y), core)
        pygame.draw.circle(surface, color, (x, y), star)

    def _draw_system_marks(self, galaxy, player, system, sx, sy, radius, zoom, pulse_phase, valid_targets):
        circle = self._batch.circle
        selected_ids = player.selected_system_ids or {player.selected_system_id}
        if system.id in valid_targets:
            circle(config.VALID_TARGET_COLOR, sx, sy, int(radius + 10 * zoom + int(math.sin(pulse_phase * 2) * 3 * zoom)), 2)
        if system.id == player.hovered_system_id:
            circle((190, 200, 220), sx, sy, int(radius + 6 * zoom), 2)
        if player.command_mode and system.id in valid_targets:
            circle(config.COMMAND_SHIP_COLOR, sx, sy, int(radius + 15 * zoom), 2)
        if system.id in selected_ids:
            selection_size = radius + 12 * zoom + int(math.sin(pulse_phase * 1.5) * 2 * zoom)
            circle(config.SELECTION_COLOR, sx, sy, int(selection_size), 3 if system.id == player.selected_system_id else 2)
        if system.id in galaxy.gathering_points:
            gr = radius + 16 * zoom + int(math.sin(pulse_phase * 2.0 + system.id) * 3 * zoom)
            color = config.GATHERING_POINT_COLOR
            circle(color, sx, sy, int(gr), 2)
            screen = self._batch.direct()
            arm = int(6 * zoom)
            corner = int(gr * 0.7)
            for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                cx = sx + dx * corner
                cy = sy + dy * corner
                pygame.draw.line(screen, color, (cx - dx * arm, cy), (cx + dx * arm, cy), 2)
                pygame.draw.line(screen, color, (cx, cy - dy * arm), (cx, cy + dy * arm), 2)

    def _reachable_count(self, galaxy: Galaxy, system_id: int) -> int:
        if self._reachable_galaxy is not galaxy or self._reachable_revision != galaxy.wormholes.revision:
            self._reachable_galaxy = galaxy
            self._reachable_revision = galaxy.wormholes.revision
            self._reachable_counts = {}
        count = self._reachable_counts.get(system_id)
        if count is None:
            count = len(galaxy.reachable_system_ids(system_id))
            self._reachable_counts[system_id] = count
        return count

    def _tooltip_lines(self, galaxy, system) -> list[str]:
        if system.owner_id is None:
            owner_name = "Unclaimed"
        else:
            owner_name = galaxy.empires[system.owner_id].name
        reachable = self._reachable_count(galaxy, system.id)
        lines = [
            system.name,
            f"Owner: {owner_name}",
            f"Ships: {int(system.ships)}",
            f"Production: {system.production:.2f}/s",
            f"Gun range: {gun_range(system):.0f}",
            f"Hyperlanes: {len(galaxy.neighbors[system.id])}",
            f"Reachable systems: {reachable}",
        ]
        for link in galaxy.wormholes.links.values():
            if system.id in link.key:
                remote_id = link.second if system.id == link.first else link.first
                phase = link.phase(galaxy.sim_time)
                seconds = (link.opens_at if phase == "forming" else link.closes_at) - galaxy.sim_time
                countdown = f" ({max(0, math.ceil(seconds))}s)" if phase != "active" else ""
                lines.append(f"Wormhole to {galaxy.systems[remote_id].name}: {'permanent' if link.permanent else phase}{countdown}")
        if system.owner_id is not None and galaxy.command.capital(system.owner_id) == system.id:
            if system.owner_id == config.PLAYER_ID and not galaxy.player_succession_complete:
                lines.append("YOUR CAPITAL - Command ship docked")
            elif system.owner_id == config.PLAYER_ID:
                lines.append("FORMER CAPITAL - Command ship docked")
            elif config.COMMAND_SHOW_ENEMY_CAPITALS:
                lines.append("CAPITAL - Command ship docked (testing)")
        return lines

    def _draw_hover_tooltip(self, galaxy, player) -> None:
        hovered_id = player.hovered_system_id
        if hovered_id is None:
            return
        if self.popup.visible:
            return

        system = galaxy.systems[hovered_id]
        lines = self._tooltip_lines(galaxy, system)

        zoom = self.camera['zoom']
        offset_x = self.camera['offset_x']
        offset_y = self.camera['offset_y']
        anchor_x = int(system.pos.x * zoom + offset_x)
        anchor_y = int(system.pos.y * zoom + offset_y)

        sw = self.screen.get_width()
        sh = self.screen.get_height()
        bar_top = sh - int(ui.bottom_bar_height)

        panel = self._tooltip_surface(lines)
        width, height = panel.get_size()

        box_x = anchor_x + 18
        box_y = anchor_y - height // 2
        if box_x + width > sw - 8:
            box_x = anchor_x - 18 - width
        box_x = max(8, min(box_x, sw - width - 8))
        box_y = max(config.TOP_BAR_HEIGHT + 8, min(box_y, bar_top - height - 8))
        self.screen.blit(panel, (box_x, box_y))

    def _tooltip_surface(self, lines: list[str]) -> pygame.Surface:
        if lines == self._tooltip_key:
            return self._tooltip_panel
        surfaces = [self.font.render(lines[0], True, config.TEXT)]
        surfaces.extend(self.small_font.render(line, True, config.MUTED_TEXT) for line in lines[1:])
        pad = 10
        gap = 3
        width = max(surface.get_width() for surface in surfaces) + pad * 2
        height = sum(surface.get_height() for surface in surfaces) + gap * (len(surfaces) - 1) + pad * 2
        panel = pygame.Surface((width, height), pygame.SRCALPHA)
        panel.fill((*config.PANEL, 225))
        pygame.draw.rect(panel, (*config.LANE_HIGHLIGHT, 200), panel.get_rect(), 2, border_radius=8)
        cursor_y = pad
        for surface in surfaces:
            panel.blit(surface, (pad, cursor_y))
            cursor_y += surface.get_height() + gap
        self._tooltip_key = lines
        self._tooltip_panel = panel
        return panel

    def _fleet_order_label(self, player):
        if player.command_mode:
            return "L: COMMAND SHIP - right-click friendly system"
        if player.use_percent:
            return f"Fleet order: {player.send_percent}%"
        return (
            f"Fleet order: {player.send_count} ship"
            if player.send_count == 1
            else f"Fleet order: {player.send_count} ships"
        )

    def _happiness_label(self, happiness: float) -> tuple[str, tuple[int, int, int]]:
        if happiness >= 75.0:
            return ("joyful", (120, 230, 160))
        if happiness >= 60.0:
            return ("content", config.SELECTION_COLOR)
        if happiness >= config.HAPPINESS_REBELLION_THRESHOLD:
            return ("restless", (245, 185, 65))
        if happiness >= 20.0:
            return ("unrest", (245, 135, 70))
        return ("revolt imminent", (240, 80, 80))

    def _draw_top_bar(self, galaxy, player, paused, speed):
        sw = self.screen.get_width()
        pygame.draw.rect(self.screen, config.PANEL, (0, 0, sw, config.TOP_BAR_HEIGHT))
        pygame.draw.line(self.screen, config.LANE_COLOR, (0, config.TOP_BAR_HEIGHT - 1), (sw, config.TOP_BAR_HEIGHT - 1), 2)
        pygame.draw.line(self.screen, (35, 52, 82), (0, 1), (sw, 1), 1)
        state = "AI SPECTATOR" if galaxy.player_succession_complete else ("FLEETS: AI | COMMAND: YOU" if galaxy.autopilot else ("PAUSED" if paused or self.popup.visible else "RUNNING"))
        title = self._text(self.font, "DOMINUS STELLARUM", config.TEXT)
        self.screen.blit(title, (18, 12))
        lockout = galaxy.empires[config.PLAYER_ID].command_lockout
        if lockout > 0.0:
            status_text = f"COMMAND DESTROYED - {lockout:.0f}s TO SUCCESSION - ORDERS DISABLED"
            status = self._text(self.small_font, status_text, (255, 120, 90))
        elif not galaxy.autopilot and getattr(player, "nuke_targeting", False):
            status_text = f"{state}   Speed {speed:g}x   NUCLEAR STRIKE ARMED — right-click target, N to disarm"
            status = self._text(self.small_font, status_text, (255, 120, 90))
        else:
            status = self._text(self.small_font, f"{state}   Speed {speed:g}x   {self._fleet_order_label(player)}", config.SELECTION_COLOR if galaxy.autopilot else config.MUTED_TEXT)
        self.screen.blit(status, (18, 39))
        player_empire = galaxy.empires[config.PLAYER_ID]
        player_systems = galaxy.empire_system_count(config.PLAYER_ID)
        player_ships = int(galaxy.empire_ship_count(config.PLAYER_ID))
        player_missiles = player_empire.missiles_remaining
        player_escorts = int(player_empire.escorts)
        mood, mood_color = self._happiness_label(player_empire.happiness)
        stats = self._text(
            self.small_font,
            f"{'Former empire' if galaxy.player_succession_complete else 'Your empire'}: {player_systems} systems    Ships: {player_ships}{f'    Missiles: {player_missiles}' if config.NUCLEAR_ENABLED else ''}    Escorts: {player_escorts}",
            player_empire.color,
        )
        self.screen.blit(stats, stats.get_rect(midtop=(sw // 2, 14)))
        mood_surface = self._text(
            self.small_font,
            f"Stability: {int(player_empire.happiness)}% ({mood})",
            mood_color,
        )
        self.screen.blit(mood_surface, mood_surface.get_rect(midtop=(sw // 2, 40)))

    def _draw_bottom_bar(self, galaxy, player):
        sh = self.screen.get_height()
        sw = self.screen.get_width()
        bar_height = int(ui.bottom_bar_height)
        bottom_y = sh - bar_height

        pygame.draw.rect(self.screen, config.PANEL, (0, bottom_y, sw, bar_height))
        pygame.draw.line(self.screen, (35, 52, 82), (0, bottom_y + 1), (sw, bottom_y + 1), 1)

        highlight = config.LANE_HIGHLIGHT if ui.bar_dragging else config.LANE_COLOR
        pygame.draw.line(self.screen, highlight, (0, bottom_y), (sw, bottom_y), 2)

        grip_w = 160
        grip_h = 12
        grip_rect = pygame.Rect(sw // 2 - grip_w // 2, bottom_y + 4, grip_w, grip_h)
        grip_color = config.LANE_HIGHLIGHT if ui.bar_dragging else (55, 68, 96)
        pygame.draw.rect(self.screen, grip_color, grip_rect, border_radius=6)
        ridge_color = config.PANEL_LIGHT if not ui.bar_dragging else config.BACKGROUND
        for ry in (grip_rect.y + 4, grip_rect.y + 6, grip_rect.y + 8):
            pygame.draw.line(self.screen, ridge_color, (grip_rect.x + 16, ry), (grip_rect.right - 16, ry), 1)

        pad_top = 20
        pad_bottom = 4
        available = bar_height - pad_top - pad_bottom

        empire_count = len(galaxy.living)
        empire_row_h = max(16, available // (empire_count + 1))

        if self._bottom_font_key != (empire_row_h, empire_count):
            self._bottom_font_key = (empire_row_h, empire_count)
            self._empire_row_font = self._fit_font(empire_row_h, "1. Terran Union [YOU]  123 sys  99999 ships")
            self._empire_title_font = self._fit_font(empire_row_h, "GALACTIC POWERS")


        self._draw_empire_panel(galaxy, bottom_y, pad_top, empire_row_h, self._empire_title_font, self._empire_row_font)

    def _draw_empire_panel(self, galaxy, y, pad_top, row_height, title_font, row_font):
        left_margin = 18
        cursor_y = y + pad_top

        counts = galaxy.system_counts()
        ranked = sorted(
            galaxy.living,
            key=lambda empire: (galaxy.empire_ship_count(empire.id) + 1) * counts.get(empire.id, 0),
            reverse=True,
        )

        available_rows = max(1, (self.screen.get_height() - cursor_y - 4) // row_height - 1)
        self._empire_scroll_limit = max(0, len(ranked) - available_rows)
        self.scroll_empires(0)
        heading_text = "GALACTIC POWERS"
        if self._empire_scroll_limit:
            heading_text += f"   {self.empire_scroll + 1}-{min(len(ranked), self.empire_scroll + available_rows)} of {len(ranked)} | Scroll for more"
        heading = self._text(title_font, heading_text, config.TEXT)
        self.screen.blit(heading, heading.get_rect(topleft=(left_margin, cursor_y)))
        cursor_y += row_height

        self._empire_row_rects = []
        hit_width = min(self._empire_row_hit_width, self.screen.get_width() - left_margin - 36)

        for rank, empire in enumerate(ranked[self.empire_scroll:self.empire_scroll + available_rows], start=self.empire_scroll + 1):
            systems = counts.get(empire.id, 0)
            ships = int(galaxy.empire_ship_count(empire.id))
            color = empire.color
            marker = "YOU" if empire.is_player else "AI"
            if empire.command_lockout > 0.0:
                marker += " DISABLED"
            autopilot_tag = " [AUTO]" if empire.is_player and galaxy.autopilot else ""
            prefix = f"{rank}. "
            suffix = f" [{marker}]{autopilot_tag}  {systems} sys  {ships} ships"
            key = (id(row_font), prefix, empire.name, suffix, hit_width, color)
            surface = self._empire_rows.get(key)
            if surface is None:
                name = empire.name
                max_name_width = max(18, hit_width - row_font.size(prefix + suffix)[0])
                while len(name) > 3 and row_font.size(name)[0] > max_name_width:
                    name = name[:-4] + "..."
                if len(self._empire_rows) > 256:
                    self._empire_rows.clear()
                surface = self._empire_rows[key] = row_font.render(prefix + name + suffix, True, color if sum(color) >= 130 else config.COMMAND_DARK_EMPIRE_MARKER_COLOR)
            self.screen.blit(surface, surface.get_rect(midleft=(left_margin, cursor_y + row_height // 2)))
            row_rect = pygame.Rect(left_margin, cursor_y, hit_width, row_height)
            self._empire_row_rects.append((row_rect, empire))
            cursor_y += row_height

    def _draw_camera_info(self, camera):
        bar_top = self.screen.get_height() - int(ui.bottom_bar_height)
        info_text = self._text(self.tiny_font, f"Zoom: {camera['zoom']:.2f}x", config.MUTED_TEXT)
        self.screen.blit(info_text, (self.screen.get_width() - info_text.get_width() - 18, bar_top - 24))

    def _draw_game_state(self, galaxy):
        winner = galaxy.winner()
        if winner is not None and winner.command_lockout > 0.0:
            return
        if galaxy.player_won():
            self._draw_end_screen("VICTORY", "You control the galaxy. Press R to start anew.")
        elif winner is not None and winner.id == config.PLAYER_ID and galaxy.player_succession_complete:
            self._draw_end_screen("YOU LOST!", "You died! Your empire conquered the galaxy without you. Press R to try again.")
        elif winner is not None:
            self._draw_end_screen("DEFEAT", f"The {winner.name} rules the galaxy. Press R to try again.")

    def _draw_end_screen(self, title, subtitle):
        overlay = pygame.Surface(
            (self.screen.get_width(), self.screen.get_height()),
            pygame.SRCALPHA,
        )
        overlay.fill((0, 0, 0, 160))
        self.screen.blit(overlay, (0, 0))

        title_surface = self.huge_font.render(title, True, config.SELECTION_COLOR)
        subtitle_surface = self.font.render(subtitle, True, config.TEXT)

        sw = self.screen.get_width()
        sh = self.screen.get_height()

        self.screen.blit(
            title_surface,
            title_surface.get_rect(center=(sw // 2, sh // 2 - 30)),
        )
        self.screen.blit(
            subtitle_surface,
            subtitle_surface.get_rect(center=(sw // 2, sh // 2 + 30)),
        )
