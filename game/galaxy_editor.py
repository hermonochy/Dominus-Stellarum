from __future__ import annotations

from pathlib import Path

import pygame

from . import config
from .empire_roster import EmpireRoster
from .galaxy_generation import GALAXY_DIRECTORY, GalaxyLayout, SystemSpec, generate_random_galaxy, load_galaxy, resolve_empire_starts, save_galaxy


class GalaxyEditor:
    PANEL_WIDTH = 330

    def __init__(self, path: str | None = None):
        pygame.init()
        pygame.display.set_caption("Dominus Stellarum | Galaxy Editor")
        self.screen = pygame.display.set_mode((1360, 820), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()
        self.running = True
        self.layout = GalaxyLayout(roster=EmpireRoster.defaults())
        self.filename = "custom.galaxy"
        self.active_path: Path | None = None
        self.mode = "select"
        self.empire_index = 0
        self.empire_manager = False
        self.sidebar_scroll = 0
        self.empire_tab = "profile"
        self.empire_scroll = 0
        self.relation_scroll = 0
        self.template_scroll = 0
        self.empire_focus = None
        self.empire_edit_text = ""
        self.empire_replace_text = False
        self.empire_error = ""
        self.empire_remove_confirm = None
        self.empire_hits = []
        self.empire_fields = {}
        self.empire_list_rect = pygame.Rect(0, 0, 0, 0)
        self.empire_detail_rect = pygame.Rect(0, 0, 0, 0)
        self.generate_dialog = False
        self.generate_values = {"arms": str(config.GALAXY_ARM_COUNT), "systems": str(config.STAR_COUNT)}
        self.generate_focus = "systems"
        self.dialog_fields: dict[str, pygame.Rect] = {}
        self.dialog_buttons: dict[str, pygame.Rect] = {}
        self.selected_id: int | None = None
        self.lane_origin: int | None = None
        self.dragging: int | None = None
        self.panning = False
        self.pan_origin = (0, 0)
        self.offset_origin = (0.0, 0.0)
        self.zoom = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self.focus: str | None = None
        self.name_input = ""
        self.production_input = ""
        self.depot_input = "3"
        self.message = "Add systems or generate a random galaxy to begin."
        self.is_error = False
        self.dirty = False
        self.buttons: list[tuple[pygame.Rect, str]] = []
        self.fields: dict[str, pygame.Rect] = {}
        self._cached_names: dict[int, str] | None = None
        self.title_font = pygame.font.Font(None, 35)
        self.body_font = pygame.font.Font(None, 25)
        self.small_font = pygame.font.Font(None, 21)
        if path is not None:
            self.filename = Path(path).name
            self._load(Path(path))
        else:
            self._fit_view()

    @property
    def canvas(self) -> pygame.Rect:
        width, height = self.screen.get_size()
        return pygame.Rect(0, 58, max(1, width - self.PANEL_WIDTH), max(1, height - 98))

    @property
    def sidebar_x(self) -> int:
        return self.screen.get_width() - self.PANEL_WIDTH

    def _status(self, message: str, error: bool = False) -> None:
        self.message = message
        self.is_error = error

    def _mark_dirty(self) -> None:
        self.dirty = True
        self._cached_names = None

    def _path(self) -> Path:
        name = Path(self.filename.strip()).name
        if not name or name in (".", ".."):
            raise ValueError("Enter a galaxy filename")
        if not name.lower().endswith(".galaxy"):
            name += ".galaxy"
        return GALAXY_DIRECTORY / name

    def _available(self) -> list[Path]:
        return sorted(GALAXY_DIRECTORY.glob("*.galaxy"), key=lambda path: path.name.lower())

    def _browse(self, direction: int) -> None:
        files = self._available()
        if not files:
            self._status("No saved galaxies found.", True)
            return
        names = [path.name for path in files]
        current = self.filename if self.filename in names else None
        index = (names.index(current) + direction) % len(names) if current is not None else (0 if direction > 0 else -1)
        self.filename = names[index]
        self.focus = None
        self._status(f"Selected {self.filename}. Choose LOAD to open it.")

    def _assign_missing_starts(self) -> int:
        indices = self.layout.empire_ids()
        if len(indices) > len(self.layout.systems):
            raise ValueError("Add more systems or remove empires before placing starts.")
        missing = [index for index in indices if index not in self.layout.starts]
        if not missing:
            return 0
        resolved = resolve_empire_starts(self.layout, indices)
        added = 0
        for empire, sid in resolved.items():
            if empire not in self.layout.starts:
                self.layout.starts[empire] = sid
                added += 1
        return added

    def _place_starts(self) -> None:
        if not self.layout.systems:
            self._status("Add systems before placing empire starts.", True)
            return
        self._commit_production()
        try:
            added = self._assign_missing_starts()
        except ValueError as exc:
            self._status(str(exc), True)
            return
        self._mark_dirty()
        if added:
            self._status(f"Placed {added} empire start(s) automatically. Remember to save.")
        else:
            self._status("All empire starts are already assigned.")

    def _save(self) -> None:
        self._commit_production()
        placed = 0
        try:
            if len(self.layout.empire_ids()) <= len(self.layout.systems):
                placed = self._assign_missing_starts()
            destination = self._path()
            save_galaxy(self.layout, destination)
        except (OSError, ValueError) as exc:
            self._status(str(exc), True)
            return
        self.active_path = destination
        self.filename = destination.name
        self.dirty = False
        self._cached_names = None
        note = f" Automatic starts placed for {placed} empire(s)." if placed else ""
        self._status(f"Saved {destination.name}.{note}")

    def _load(self, path: Path | None = None) -> None:
        try:
            source = self._path() if path is None else path
            layout = load_galaxy(source)
        except (OSError, ValueError) as exc:
            self._status(str(exc), True)
            return
        self.layout = layout
        self._normalize_empire_selection()
        self.active_path = source
        self.filename = source.name
        self.selected_id = None
        self.lane_origin = None
        self.focus = None
        self.dirty = False
        self._cached_names = None
        self._fit_view()
        self._sync_fields()
        self._status(f"Loaded {source.name}: {len(layout.systems)} systems, {len(layout.edges)} lanes")

    def _generate(self, star_count: int, arm_count: int) -> None:
        self._commit_production()
        try:
            roster = self.layout.roster
            self.layout = generate_random_galaxy(star_count=star_count, arm_count=arm_count)
            self.layout.roster = roster
            self.layout.starts = {eid: sid for eid, sid in self.layout.starts.items() if eid in roster.empires}
            if len(roster.empires) <= len(self.layout.systems):
                self._assign_missing_starts()
            self._normalize_empire_selection()
        except ValueError as exc:
            self._status(str(exc), True)
            return
        self.active_path = None
        self.selected_id = None
        self.lane_origin = None
        self.generate_dialog = False
        self._mark_dirty()
        self._sync_fields()
        self._fit_view()
        self._status(f"Generated {len(self.layout.systems)} systems. Existing empire definitions retained." if len(self.layout.empire_ids()) <= len(self.layout.systems) else "Galaxy generated. Remove empires or add systems before playing.")

    def _new(self) -> None:
        self.layout = GalaxyLayout(roster=EmpireRoster.defaults())
        self._normalize_empire_selection()
        self.selected_id = None
        self.lane_origin = None
        self.active_path = None
        self._mark_dirty()
        self._sync_fields()
        self._fit_view()
        self._status("Blank galaxy. Select ADD SYSTEM to place stars.")

    def _resolved_names(self) -> dict[int, str]:
        if self._cached_names is None:
            self._cached_names = self.layout.resolved_names()
        return self._cached_names

    def _selected(self) -> SystemSpec | None:
        return next((system for system in self.layout.systems if system.id == self.selected_id), None)

    def _sync_fields(self) -> None:
        selected = self._selected()
        self.name_input = selected.name if selected is not None else ""
        self.production_input = "" if selected is None or selected.production is None else f"{selected.production:g}"

    def _commit_production(self) -> None:
        system = self._selected()
        if system is None:
            return
        try:
            value = float(self.production_input) if self.production_input.strip() else None
            if value is not None and (not 0 <= value < float("inf")):
                raise ValueError
        except ValueError:
            self._status("Production must be a nonnegative number, or blank for default.", True)
            self.production_input = "" if system.production is None else f"{system.production:g}"
            return
        if system.production != value:
            system.production = value
            self._mark_dirty()

    def _select(self, system_id: int | None) -> None:
        self._commit_production()
        self.selected_id = system_id
        self.focus = None
        self._sync_fields()

    def _delete_selected(self) -> None:
        if self.selected_id is None:
            return
        self.layout.remove_system(self.selected_id)
        self.selected_id = None
        self.lane_origin = None
        self._sync_fields()
        self._mark_dirty()
        self._status("System, connections, depot and assigned empire starts removed.")

    def _fit_view(self) -> None:
        rect = self.canvas
        if not self.layout.systems:
            self.zoom = 1.0
            self.offset_x = rect.centerx - config.GALAXY_CENTER_X
            self.offset_y = rect.centery - config.GALAXY_CENTER_Y
            return
        xs = [system.x for system in self.layout.systems]
        ys = [system.y for system in self.layout.systems]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        self.zoom = max(0.05, min(4.0, (rect.width - 100) / max(230, max_x - min_x), (rect.height - 100) / max(230, max_y - min_y)))
        self.offset_x = rect.centerx - (min_x + max_x) * 0.5 * self.zoom
        self.offset_y = rect.centery - (min_y + max_y) * 0.5 * self.zoom

    def _world(self, pos: tuple[int, int]) -> tuple[float, float]:
        return ((pos[0] - self.offset_x) / self.zoom, (pos[1] - self.offset_y) / self.zoom)

    def _screen(self, system: SystemSpec) -> tuple[int, int]:
        return (round(system.x * self.zoom + self.offset_x), round(system.y * self.zoom + self.offset_y))

    def _hit(self, pos: tuple[int, int]) -> SystemSpec | None:
        best = None
        best_distance = 13 * 13
        for system in self.layout.systems:
            px, py = self._screen(system)
            distance = (px - pos[0]) ** 2 + (py - pos[1]) ** 2
            if distance < best_distance:
                best = system
                best_distance = distance
        return best

    def _zoom_at(self, pos: tuple[int, int], factor: float) -> None:
        x, y = self._world(pos)
        self.zoom = max(0.04, min(10.0, self.zoom * factor))
        self.offset_x = pos[0] - x * self.zoom
        self.offset_y = pos[1] - y * self.zoom

    def _canvas_click(self, pos: tuple[int, int]) -> None:
        hit = self._hit(pos)
        if self.mode == "add":
            if hit is None:
                system = self.layout.add_system(*self._world(pos))
                self._mark_dirty()
                self._select(system.id)
                self._status(f"Added {self.layout.system_name(system)} (#{system.id}).")
            else:
                self._select(hit.id)
        elif self.mode == "select":
            self._select(hit.id if hit is not None else None)
            if hit is not None:
                self.dragging = hit.id
        elif self.mode in ("lane", "wormhole"):
            if hit is None:
                self.lane_origin = None
                return
            if self.lane_origin is None:
                self.lane_origin = hit.id
                self._select(hit.id)
                self._status("Now click another system to toggle the connection.")
            elif self.lane_origin != hit.id:
                try:
                    toggle = self.layout.toggle_wormhole if self.mode == "wormhole" else self.layout.toggle_lane
                    added = toggle(self.lane_origin, hit.id)
                except ValueError as exc:
                    self._status(str(exc), error=True)
                else:
                    self._mark_dirty()
                    label = "Permanent wormhole" if self.mode == "wormhole" else "Hyperlane"
                    self._status(f"{label} added." if added else f"{label} removed.")
                self.lane_origin = None
            else:
                self.lane_origin = None
        elif self.mode == "depot" and hit is not None:
            try:
                count = int(self.depot_input)
                self.layout.set_depot(hit.id, count)
            except ValueError:
                self._status("Enter a nonnegative whole number of nukes.", True)
                return
            self._select(hit.id)
            self._mark_dirty()
            self._status(f"Depot at {self.layout.system_name(hit)}: {count} nukes." if count else "Depot removed.")
        elif self.mode == "start" and hit is not None:
            if self.empire_index not in self.layout.roster.empires:
                self._status("Add an empire first.", True)
                return
            self._select(hit.id)
            self.layout.starts = {empire: sid for empire, sid in self.layout.starts.items() if sid != hit.id or empire == self.empire_index}
            self.layout.starts[self.empire_index] = hit.id
            self._mark_dirty()
            self._status(f"{self.layout.empire_spec(self.empire_index).name} starts at {self.layout.system_name(hit)}.")
        elif self.mode == "delete" and hit is not None:
            self._select(hit.id)
            self._delete_selected()

    def _action(self, action: str) -> None:
        if action in ("select", "add", "lane", "start", "delete", "wormhole", "depot"):
            self._commit_production()
            self.focus = None
            self.mode = action
            self.lane_origin = None
        elif action == "random_depots":
            self.layout.nuclear_depots = None if self.layout.nuclear_depots is not None else {}
            self._mark_dirty()
            self._status("Random depots enabled." if self.layout.nuclear_depots is None else "Manual depots enabled (none placed).")
        elif action == "save":
            self._save()
        elif action == "load":
            self._load()
        elif action == "random":
            self.generate_dialog = True
            self.generate_focus = "systems"
            self.is_error = False
        elif action == "new":
            self._new()
        elif action == "prev_file":
            self._browse(-1)
        elif action == "next_file":
            self._browse(1)
        elif action in ("prev_empire", "next_empire"):
            ids = self.layout.empire_ids()
            if ids:
                self._normalize_empire_selection()
                self.empire_index = ids[(ids.index(self.empire_index) + (1 if action == "next_empire" else -1)) % len(ids)]
        elif action == "manage_empires":
            self._commit_production()
            self.focus = None
            self._normalize_empire_selection()
            self.empire_manager = True
            self.empire_tab = "profile"
            self.empire_error = ""
            self.empire_focus = None
            self.empire_remove_confirm = None
            self.empire_scroll = max(0, self.layout.empire_ids().index(self.empire_index) - 3) if self.empire_index is not None else 0
        elif action == "clear_start":
            if self.empire_index is None:
                return
            if self.empire_index in self.layout.starts:
                del self.layout.starts[self.empire_index]
                self._mark_dirty()
                self._status(f"{self.layout.empire_spec(self.empire_index).name} start cleared.")
            else:
                self._status(f"{self.layout.empire_spec(self.empire_index).name} has no start assigned.")
        elif action == "place_starts":
            self._place_starts()
        elif action == "remove":
            self._delete_selected()
        elif action == "fit":
            self._fit_view()

    def _handle_text(self, event: pygame.event.Event) -> None:
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self._commit_production()
            self.focus = None
            return
        if event.key == pygame.K_ESCAPE:
            self.focus = None
            self._sync_fields()
            return
        attr = {"filename": "filename", "name": "name_input", "production": "production_input", "depot": "depot_input"}[self.focus]
        text = getattr(self, attr)
        if event.key == pygame.K_BACKSPACE:
            text = text[:-1]
        elif event.unicode and event.unicode.isprintable() and len(text) < 90:
            text += event.unicode
        else:
            return
        setattr(self, attr, text)
        if self.focus == "name":
            system = self._selected()
            if system is not None:
                system.name = text
                self._mark_dirty()
        elif self.focus == "production":
            self._mark_dirty()

    def _handle_generate_dialog(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.generate_dialog = False
            elif event.key == pygame.K_TAB:
                self.generate_focus = "arms" if self.generate_focus == "systems" else "systems"
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._submit_generation()
            elif event.key == pygame.K_BACKSPACE:
                self.generate_values[self.generate_focus] = self.generate_values[self.generate_focus][:-1]
            elif event.unicode in "0123456789" and event.unicode:
                value = self.generate_values[self.generate_focus]
                if len(value) < 5:
                    self.generate_values[self.generate_focus] = value + event.unicode
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for key, rect in self.dialog_fields.items():
                if rect.collidepoint(event.pos):
                    self.generate_focus = key
                    return
            for action, rect in self.dialog_buttons.items():
                if rect.collidepoint(event.pos):
                    if action == "generate":
                        self._submit_generation()
                    else:
                        self.generate_dialog = False
                    return

    def _submit_generation(self) -> None:
        try:
            arms = int(self.generate_values["arms"])
            systems = int(self.generate_values["systems"])
            if not 1 <= arms <= 24:
                raise ValueError("Arms must be between 1 and 24")
            if not 2 <= systems <= 1000:
                raise ValueError("Systems must be between 2 and 1000")
        except ValueError as exc:
            self._status(str(exc) if str(exc) and "invalid literal" not in str(exc) else "Enter a number for both arms and systems", True)
            return
        self._generate(systems, arms)

    def _draw_generate_dialog(self) -> None:
        shade = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 190))
        self.screen.blit(shade, (0, 0))
        rect = pygame.Rect(0, 0, 480, 300)
        rect.center = self.screen.get_rect().center
        pygame.draw.rect(self.screen, config.PANEL_LIGHT, rect, border_radius=12)
        pygame.draw.rect(self.screen, config.LANE_HIGHLIGHT, rect, 2, border_radius=12)
        self._text("GENERATE RANDOM GALAXY", (rect.x + 30, rect.y + 24), config.TEXT, self.title_font)
        self._text("Uses the same generator as the game", (rect.x + 30, rect.y + 62), config.MUTED_TEXT, self.small_font)
        self.dialog_fields = {}
        for index, (key, label) in enumerate((("arms", "Spiral arms (1-24)"), ("systems", "Star systems (2-1000)"))):
            y = rect.y + 92 + index * 66
            self._text(label, (rect.x + 30, y), config.MUTED_TEXT, self.small_font)
            field_rect = pygame.Rect(rect.x + 275, y - 3, 160, 39)
            pygame.draw.rect(self.screen, config.BACKGROUND, field_rect, border_radius=5)
            pygame.draw.rect(self.screen, config.SELECTION_COLOR if self.generate_focus == key else config.LANE_COLOR, field_rect, 2, border_radius=5)
            self._text(self.generate_values[key] + ("|" if self.generate_focus == key else ""), (field_rect.x + 12, field_rect.y + 8))
            self.dialog_fields[key] = field_rect
        if self.is_error:
            self._text(self.message[:58], (rect.x + 30, rect.y + 215), (240, 115, 115), self.small_font)
        self.dialog_buttons = {
            "cancel": pygame.Rect(rect.x + 30, rect.bottom - 65, 190, 39),
            "generate": pygame.Rect(rect.right - 220, rect.bottom - 65, 190, 39),
        }
        for action, button in self.dialog_buttons.items():
            pygame.draw.rect(self.screen, (48, 68, 94) if action == "generate" else config.PANEL, button, border_radius=6)
            pygame.draw.rect(self.screen, config.LANE_HIGHLIGHT, button, 1, border_radius=6)
            label = self.body_font.render("GENERATE" if action == "generate" else "CANCEL", True, config.TEXT)
            self.screen.blit(label, label.get_rect(center=button.center))

    def _handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.VIDEORESIZE:
            self.screen = pygame.display.set_mode((max(900, event.w), max(620, event.h)), pygame.RESIZABLE)
        elif self.empire_manager:
            self._handle_empire_manager(event)
        elif self.generate_dialog:
            self._handle_generate_dialog(event)
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_s and event.mod & pygame.KMOD_CTRL:
                self._save()
            elif event.key == pygame.K_o and event.mod & pygame.KMOD_CTRL:
                self._load()
            elif self.focus is not None:
                self._handle_text(event)
            elif event.key == pygame.K_ESCAPE:
                self.lane_origin = None
                self._select(None)
            elif event.key == pygame.K_DELETE:
                self._delete_selected()
            elif event.key == pygame.K_f:
                self._fit_view()
            elif event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4, pygame.K_5, pygame.K_6, pygame.K_7):
                self._action(("select", "add", "lane", "start", "delete", "wormhole", "depot")[event.key - pygame.K_1])
            elif event.key == pygame.K_TAB:
                self._action("next_empire")
        elif event.type == pygame.MOUSEWHEEL:
            pos = pygame.mouse.get_pos()
            if self.canvas.collidepoint(pos):
                self._zoom_at(pos, 1.15 ** event.y)
            elif pos[0] >= self.sidebar_x:
                self.sidebar_scroll = max(0, min(max(0, 1020 - self.screen.get_height()), self.sidebar_scroll - event.y * 48))
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 2 or (event.button == 3 and self.canvas.collidepoint(event.pos)):
                self.panning = True
                self.pan_origin = event.pos
                self.offset_origin = (self.offset_x, self.offset_y)
            elif event.button == 1:
                for key, rect in self.fields.items():
                    if rect.collidepoint(event.pos):
                        self._commit_production()
                        self.focus = key if key in ("filename", "depot") or self._selected() is not None else None
                        return
                for rect, action in self.buttons:
                    if rect.collidepoint(event.pos):
                        self._action(action)
                        return
                self._commit_production()
                self.focus = None
                if self.canvas.collidepoint(event.pos):
                    self._canvas_click(event.pos)
        elif event.type == pygame.MOUSEBUTTONUP:
            if event.button == 1:
                self.dragging = None
            if event.button in (2, 3):
                self.panning = False
        elif event.type == pygame.MOUSEMOTION:
            if self.panning:
                self.offset_x = self.offset_origin[0] + event.pos[0] - self.pan_origin[0]
                self.offset_y = self.offset_origin[1] + event.pos[1] - self.pan_origin[1]
            elif self.dragging is not None and self.canvas.collidepoint(event.pos):
                system = self._selected()
                if system is not None:
                    if self.layout.move_system(system.id, *self._world(event.pos)):
                        self._mark_dirty()
                    else:
                        self._status("Cannot move system: hyperlanes would overlap.", error=True)

    def _text(self, text: str, pos: tuple[int, int], color=None, font=None) -> None:
        surface = (font or self.body_font).render(text, True, color or config.TEXT)
        self.screen.blit(surface, pos)

    def _button(self, label: str, action: str, rect: pygame.Rect, active: bool = False) -> None:
        hovered = rect.collidepoint(pygame.mouse.get_pos())
        fill = (43, 65, 91) if active else (28, 39, 61) if hovered else config.PANEL
        pygame.draw.rect(self.screen, fill, rect, border_radius=6)
        pygame.draw.rect(self.screen, config.SELECTION_COLOR if active else config.LANE_COLOR, rect, 1, border_radius=6)
        text = self.small_font.render(label, True, config.TEXT)
        self.screen.blit(text, text.get_rect(center=rect.center))
        self.buttons.append((rect, action))

    def _field(self, key: str, label: str, value: str, x: int, y: int, width: int = 290) -> None:
        self._text(label, (x, y), config.MUTED_TEXT, self.small_font)
        rect = pygame.Rect(x, y + 21, width, 32)
        pygame.draw.rect(self.screen, (8, 13, 25), rect, border_radius=5)
        pygame.draw.rect(self.screen, config.SELECTION_COLOR if self.focus == key else config.LANE_COLOR, rect, 1, border_radius=5)
        font = self.body_font
        shown = value
        while shown and font.size(shown)[0] > width - 22:
            shown = shown[1:]
        self._text(shown + ("|" if self.focus == key else ""), (x + 10, y + 26), config.TEXT, font)
        self.fields[key] = rect

    def _draw_canvas(self) -> None:
        canvas = self.canvas
        self.screen.set_clip(canvas)
        pygame.draw.rect(self.screen, config.BACKGROUND, canvas)
        grid_spacing = 100 * self.zoom
        if grid_spacing > 20:
            origin_x = self.offset_x % grid_spacing
            origin_y = self.offset_y % grid_spacing
            for i in range(int(canvas.width / grid_spacing) + 3):
                x = int(origin_x + i * grid_spacing)
                pygame.draw.line(self.screen, (16, 23, 38), (x, canvas.top), (x, canvas.bottom))
            for i in range(int(canvas.height / grid_spacing) + 3):
                y = int(origin_y + i * grid_spacing)
                pygame.draw.line(self.screen, (16, 23, 38), (0, y), (canvas.right, y))
        positions = {system.id: self._screen(system) for system in self.layout.systems}
        names = self._resolved_names()
        lane_mode = self.mode == "lane"
        lane_color = (110, 175, 235) if lane_mode else config.LANE_COLOR
        lane_width = max(3, round(self.zoom * 5)) if lane_mode else max(1, round(self.zoom * 3))
        for a, b in self.layout.edges:
            pygame.draw.line(self.screen, lane_color, positions[a], positions[b], lane_width)
        wormhole_color = config.WORMHOLE_ACTIVE_COLOR
        for a, b in self.layout.permanent_wormholes:
            pygame.draw.line(self.screen, wormhole_color, positions[a], positions[b], 1)
        for sid in {sid for pair in self.layout.permanent_wormholes for sid in pair}:
            pygame.draw.circle(self.screen, wormhole_color, positions[sid], 14, 1)
            pygame.draw.circle(self.screen, wormhole_color, positions[sid], 18, 1)
        if self.mode in ("lane", "wormhole") and self.lane_origin in positions:
            pygame.draw.line(self.screen, config.SELECTION_COLOR, positions[self.lane_origin], pygame.mouse.get_pos(), 2)
        show_all_labels = self.zoom > 0.70
        starts_by_system = {sid: eid for eid, sid in self.layout.starts.items()}
        for system in self.layout.systems:
            px, py = positions[system.id]
            if not canvas.inflate(30, 30).collidepoint((px, py)):
                continue
            starting_empire = starts_by_system.get(system.id)
            if starting_empire is not None:
                color = self.layout.empire_spec(starting_empire).color
                if sum(color) < 130:
                    color = config.COMMAND_DARK_EMPIRE_MARKER_COLOR
                pygame.draw.circle(self.screen, color, (px, py), 11, 3)
            radius = max(3, min(7, int(5 * max(0.65, self.zoom))))
            pygame.draw.circle(self.screen, config.STAR_CORE_COLOR, (px, py), radius)
            if system.id == self.selected_id:
                pygame.draw.circle(self.screen, config.SELECTION_COLOR, (px, py), 15, 2)
            count = (self.layout.nuclear_depots or {}).get(system.id, 0)
            if count:
                pygame.draw.rect(self.screen, (255, 181, 75), (px - 5, py + 9, 10, 8), 1)
                self._text(f"N:{count}", (px + 9, py + 7), (255, 181, 75), self.small_font)
            if show_all_labels or starting_empire is not None or system.id == self.selected_id:
                color = config.SELECTION_COLOR if system.id == self.selected_id else config.MUTED_TEXT
                self._text(names[system.id], (px + 11, py - 9), color, self.small_font)
        self.screen.set_clip(None)

    def _normalize_empire_selection(self):
        ids = self.layout.empire_ids()
        if self.empire_index not in ids:
            self.empire_index = ids[0] if ids else None
        self.empire_scroll = 0
        self.relation_scroll = 0

    def _fit_empire_text(self, text, width):
        if self.small_font.size(text)[0] <= width:
            return text
        while text and self.small_font.size(text + "...")[0] > width:
            text = text[:-1]
        return text + "..."

    def _commit_empire_field(self):
        if self.empire_focus is None:
            return True
        spec = self.layout.empire_spec(self.empire_index)
        key, raw = self.empire_focus, self.empire_edit_text.strip()
        try:
            if key == "name":
                if not raw or len(raw) > 80 or any(other.id != spec.id and other.name.casefold() == raw.casefold() for other in self.layout.roster.empires.values()):
                    raise ValueError("Enter a unique name of 1-80 characters.")
                spec.name = raw
            elif key == "color":
                raw = raw.lstrip("#")
                if len(raw) != 6 or any(c not in "0123456789abcdefABCDEF" for c in raw):
                    raise ValueError("Use a six-digit hexadecimal colour, e.g. 70AAFF.")
                spec.color = tuple(int(raw[i:i + 2], 16) for i in (0, 2, 4))
            elif isinstance(key, int):
                self.layout.roster.set_relationship(spec.id, key, float(raw))
            else:
                value = int(raw)
                if not 0 <= value <= 100:
                    raise ValueError("Personality values must be between 0 and 100.")
                spec.personality[key] = value
        except ValueError as exc:
            self.empire_error = str(exc)
            return False
        self.empire_focus = None
        self.empire_error = ""
        self._mark_dirty()
        return True

    def _handle_empire_manager(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                if self.empire_focus is not None:
                    self.empire_focus = None
                    self.empire_error = ""
                elif self.empire_tab == "templates":
                    self.empire_tab = "profile"
                else:
                    self.empire_manager = False
                return
            if self.empire_focus is not None:
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._commit_empire_field()
                elif event.key == pygame.K_a and event.mod & pygame.KMOD_CTRL:
                    self.empire_replace_text = True
                elif event.key == pygame.K_BACKSPACE:
                    self.empire_edit_text = "" if self.empire_replace_text else self.empire_edit_text[:-1]
                    self.empire_replace_text = False
                elif event.unicode and event.unicode.isprintable() and len(self.empire_edit_text) < 90:
                    self.empire_edit_text = event.unicode if self.empire_replace_text else self.empire_edit_text + event.unicode
                    self.empire_replace_text = False
                return
        if event.type == pygame.MOUSEWHEEL:
            pos = pygame.mouse.get_pos()
            if self.empire_list_rect.collidepoint(pos):
                self.empire_scroll = max(0, self.empire_scroll - event.y * 3)
            elif self.empire_detail_rect.collidepoint(pos):
                if self.empire_tab == "relations":
                    self.relation_scroll = max(0, self.relation_scroll - event.y * 3)
                elif self.empire_tab == "templates":
                    self.template_scroll = max(0, self.template_scroll - event.y * 3)
            return
        if event.type != pygame.MOUSEBUTTONDOWN or event.button != 1:
            return
        for key, (rect, value) in self.empire_fields.items():
            if rect.collidepoint(event.pos):
                if self.empire_focus == key:
                    return
                if not self._commit_empire_field():
                    return
                self.empire_focus = key
                self.empire_edit_text = value
                self.empire_replace_text = True
                return
        for rect, action, value in self.empire_hits:
            if not rect.collidepoint(event.pos):
                continue
            if not self._commit_empire_field():
                return
            if action != "remove":
                self.empire_remove_confirm = None
            if action == "select":
                self.empire_index = value
                self.relation_scroll = 0
                if self.empire_tab == "templates":
                    self.empire_tab = "profile"
            elif action == "add" or action == "template":
                self.empire_index = self.layout.roster.add(value if action == "template" else None)
                self.empire_scroll = len(self.layout.empire_ids()) - 1
                self.empire_tab = "profile"
                self.relation_scroll = 0
                self._mark_dirty()
            elif action == "remove" and self.empire_index is not None:
                if self.empire_remove_confirm != self.empire_index:
                    self.empire_remove_confirm = self.empire_index
                    return
                self.layout.remove_empire(self.empire_index)
                self.empire_remove_confirm = None
                self._normalize_empire_selection()
                self._mark_dirty()
            elif action == "tab":
                self.empire_tab = value
            elif action == "close":
                self.empire_manager = False
            return
        self._commit_empire_field()

    def _draw_empire_manager(self):
        shade = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 190))
        self.screen.blit(shade, (0, 0))
        panel = pygame.Rect(0, 0, min(1000, self.screen.get_width() - 32), self.screen.get_height() - 32)
        panel.center = self.screen.get_rect().center
        pygame.draw.rect(self.screen, config.PANEL_LIGHT, panel, border_radius=10)
        pygame.draw.rect(self.screen, config.LANE_HIGHLIGHT, panel, 2, border_radius=10)
        self.empire_hits = []
        self.empire_fields = {}
        self._text("MANAGE EMPIRES", (panel.x + 18, panel.y + 14), config.TEXT, self.title_font)
        self._text("Choose a faction to edit or place its start. Wheel to scroll.", (panel.x + 18, panel.y + 46), config.MUTED_TEXT, self.small_font)

        def button(text, rect, action, value=None, active=False):
            pygame.draw.rect(self.screen, config.PANEL if not active else (48, 68, 94), rect, border_radius=5)
            pygame.draw.rect(self.screen, config.LANE_HIGHLIGHT if active else config.LANE_COLOR, rect, 1, border_radius=5)
            label = self.small_font.render(self._fit_empire_text(text, rect.width - 10), True, config.TEXT)
            self.screen.blit(label, label.get_rect(center=rect.center))
            self.empire_hits.append((rect, action, value))

        left = pygame.Rect(panel.x + 16, panel.y + 82, min(300, panel.width // 3), panel.height - 202)
        self.empire_list_rect = left
        ids = self.layout.empire_ids()
        rows = max(1, left.height // 32)
        self.empire_scroll = min(self.empire_scroll, max(0, len(ids) - rows))
        pygame.draw.rect(self.screen, config.BACKGROUND, left, border_radius=4)
        for i, eid in enumerate(ids[self.empire_scroll:self.empire_scroll + rows]):
            spec = self.layout.empire_spec(eid)
            row = pygame.Rect(left.x + 3, left.y + i * 32, left.width - 6, 30)
            pygame.draw.rect(self.screen, config.PANEL_LIGHT if eid == self.empire_index else config.PANEL, row, border_radius=4)
            if eid == self.empire_index:
                pygame.draw.rect(self.screen, config.SELECTION_COLOR, row, 1, border_radius=4)
            pygame.draw.rect(self.screen, spec.color, (row.x + 6, row.y + 7, 16, 16), border_radius=3)
            pygame.draw.rect(self.screen, config.MUTED_TEXT, (row.x + 6, row.y + 7, 16, 16), 1, border_radius=3)
            self._text(self._fit_empire_text(spec.name, row.width - 36), (row.x + 29, row.y + 6), config.TEXT, self.small_font)
            self.empire_hits.append((row, "select", eid))
        self._text(f"{len(ids)} empires | {self.empire_scroll + 1 if ids else 0}-{min(len(ids), self.empire_scroll + rows)}", (left.x, left.bottom + 4), config.MUTED_TEXT, self.small_font)
        button("+ CUSTOM EMPIRE", pygame.Rect(left.x, left.bottom + 27, left.width, 29), "add")
        button("+ DEFAULT EMPIRE", pygame.Rect(left.x, left.bottom + 60, left.width, 29), "tab", "templates")
        right = pygame.Rect(left.right + 16, left.y, panel.right - left.right - 32, panel.height - 142)
        self.empire_detail_rect = right
        half = (right.width - 6) // 2
        button("PROFILE", pygame.Rect(right.x, right.y, half, 30), "tab", "profile", self.empire_tab == "profile")
        button("INITIAL DIPLOMACY", pygame.Rect(right.x + half + 6, right.y, half, 30), "tab", "relations", self.empire_tab == "relations")

        def field(key, label, value, y, width=None):
            w = width or 112
            rect = pygame.Rect(right.right - w - 5, y, w, 27)
            self._text(self._fit_empire_text(label, rect.x - right.x - 12), (right.x + 5, y + 5), config.MUTED_TEXT, self.small_font)
            pygame.draw.rect(self.screen, config.BACKGROUND, rect, border_radius=4)
            pygame.draw.rect(self.screen, config.SELECTION_COLOR if self.empire_focus == key else config.LANE_COLOR, rect, 1, border_radius=4)
            display = self.empire_edit_text if self.empire_focus == key else value
            self._text(self._fit_empire_text(display, rect.width - 10), (rect.x + 5, rect.y + 5), config.TEXT, self.small_font)
            self.empire_fields[key] = (rect, value)

        if self.empire_tab == "templates":
            self._text("Copy a default profile into this galaxy", (right.x + 5, right.y + 40), config.MUTED_TEXT, self.small_font)
            count = max(1, (right.height - 70) // 33)
            self.template_scroll = min(self.template_scroll, max(0, len(config.EMPIRES) - count))
            for i, index in enumerate(range(self.template_scroll, min(len(config.EMPIRES), self.template_scroll + count))):
                button(config.EMPIRES[index][0], pygame.Rect(right.x + 5, right.y + 64 + i * 33, right.width - 10, 30), "template", index)
        elif self.empire_index is not None:
            spec = self.layout.empire_spec(self.empire_index)
            self._text(f"Empire ID {spec.id} | " + ("Start assigned" if spec.id in self.layout.starts else "No start assigned"), (right.x + 5, right.y + 40), config.MUTED_TEXT, self.small_font)
            if self.empire_tab == "profile":
                y = right.y + 63
                field("name", "Name", spec.name, y, max(145, right.width - 115))
                field("color", "Colour (hex RGB)", "".join(f"{v:02X}" for v in spec.color), y + 31)
                pygame.draw.rect(self.screen, spec.color, (right.right - 150, y + 35, 24, 19))
                for i, key in enumerate(config.PERSONALITY_ATTRIBUTES):
                    field(key, key.replace("_", " ").title(), str(spec.personality[key]), y + 62 + i * 29)
            else:
                others = [eid for eid in ids if eid != spec.id]
                self._text(f"Symmetric values: -100 to +{config.ALLIANCE_THRESHOLD}", (right.x + 5, right.y + 63), config.MUTED_TEXT, self.small_font)
                count = max(1, (right.height - 96) // 31)
                self.relation_scroll = min(self.relation_scroll, max(0, len(others) - count))
                for i, eid in enumerate(others[self.relation_scroll:self.relation_scroll + count]):
                    field(eid, self.layout.empire_spec(eid).name, f"{self.layout.roster.relationship(spec.id, eid):g}", right.y + 89 + i * 31)
                if not others:
                    self._text("Add another empire to edit relationships.", (right.x + 5, right.y + 95), config.MUTED_TEXT, self.small_font)
        else:
            self._text("Add a custom or default empire to begin.", (right.x + 5, right.y + 48), config.MUTED_TEXT, self.small_font)
        bottom = panel.bottom - 38
        if self.empire_index is not None:
            label = "CONFIRM REMOVE (clears start)" if self.empire_remove_confirm == self.empire_index else "REMOVE SELECTED EMPIRE"
            button(label, pygame.Rect(right.x, bottom, half, 30), "remove", active=self.empire_remove_confirm is not None)
        button("DONE / APPLY", pygame.Rect(right.x + half + 6, bottom, half, 30), "close", active=True)
        message = self.empire_error or "Click a field to edit; Enter applies. Esc cancels the current edit."
        self._text(self._fit_empire_text(message, right.width - 10), (right.x + 5, bottom - 23), (240, 115, 115) if self.empire_error else config.MUTED_TEXT, self.small_font)

    def _draw_sidebar(self) -> None:
        x = self.sidebar_x + 18
        self.sidebar_scroll = min(self.sidebar_scroll, max(0, 1020 - self.screen.get_height()))
        offset = self.sidebar_scroll
        self.screen.set_clip(pygame.Rect(self.sidebar_x, 0, self.PANEL_WIDTH, self.screen.get_height()))
        self.buttons = []
        self.fields = {}
        pygame.draw.rect(self.screen, config.PANEL_LIGHT, (self.sidebar_x, 0, self.PANEL_WIDTH, self.screen.get_height()))
        self._text("GALAXY EDITOR", (x, 15 - offset), config.TEXT, self.title_font)
        self._field("filename", "File in galaxies/", self.filename, x, 55 - offset)
        self._button("SAVE", "save", pygame.Rect(x, 113 - offset, 141, 32))
        self._button("LOAD", "load", pygame.Rect(x + 149, 113 - offset, 141, 32))
        self._button("< FILE", "prev_file", pygame.Rect(x, 151 - offset, 141, 30))
        self._button("FILE >", "next_file", pygame.Rect(x + 149, 151 - offset, 141, 30))
        self._button("GENERATE RANDOM GALAXY", "random", pygame.Rect(x, 194 - offset, 290, 37))
        tool_names = [("1 SELECT", "select"), ("2 ADD STAR", "add"), ("3 HYPERLANE", "lane"), ("4 EMPIRE START", "start"), ("5 DELETE", "delete"), ("6 WORMHOLE", "wormhole"), ("7 NUKE DEPOT", "depot")]
        self._text("Tools", (x, 241 - offset), config.MUTED_TEXT, self.small_font)
        for index, (label, action) in enumerate(tool_names):
            row, col = divmod(index, 2)
            rect = pygame.Rect(x + col * 149, 265 + row * 36 - offset, 141, 31)
            self._button(label, action, rect, self.mode == action)
        self._field("depot", "Depot stock (0 removes)", self.depot_input, x, 410 - offset)
        self._button("DEPOTS: RANDOM" if self.layout.nuclear_depots is None else "DEPOTS: MANUAL (reset)", "random_depots", pygame.Rect(x, 470 - offset, 290, 30))
        offset -= 136
        self._text(f"Empires ({len(self.layout.empire_ids())}) - click name to manage", (x, 375 - offset), config.MUTED_TEXT, self.small_font)
        self._button("<", "prev_empire", pygame.Rect(x, 399 - offset, 31, 32))
        self._button(">", "next_empire", pygame.Rect(x + 259, 399 - offset, 31, 32))
        empire = self.empire_index
        label = self.layout.empire_spec(empire).name if empire is not None else "No empires"
        self._button(self._fit_empire_text(label, 202), "manage_empires", pygame.Rect(x + 35, 399 - offset, 220, 32))
        self._button("CLEAR START", "clear_start", pygame.Rect(x, 436 - offset, 141, 28))
        self._button("PLACE EMPIRE STARTS", "place_starts", pygame.Rect(x + 149, 436 - offset, 141, 28))
        start_system = next((system for system in self.layout.systems if system.id == self.layout.starts.get(empire)), None)
        start_label = f"Start: {self.layout.system_name(start_system)}" if start_system is not None else "Start: none assigned"
        self._text(start_label[:35], (x, 474 - offset), config.MUTED_TEXT, self.small_font)
        selected = self._selected()
        label = f"SYSTEM {selected.id}" if selected is not None else "NO SYSTEM SELECTED"
        self._text(label, (x, 499 - offset), config.SELECTION_COLOR, self.body_font)
        self._field("name", "Name (blank = default)", self.name_input, x, 527 - offset)
        self._field("production", f"Production (blank = {config.PRODUCTION_MIN / 2 + config.PRODUCTION_MAX / 2:g})", self.production_input, x, 590 - offset)
        self._button("REMOVE SELECTED", "remove", pygame.Rect(x, 655 - offset, 141, 32))
        self._button("FIT GALAXY", "fit", pygame.Rect(x + 149, 655 - offset, 141, 32))
        self._button("NEW BLANK GALAXY", "new", pygame.Rect(x, 693 - offset, 290, 29))
        hints = ["Wormhole: click two stars to toggle", "Depot: enter stock, click a star", "Left click: use selected tool", "Select + drag: reposition a star", "Lane: click two stars to toggle", "Start: choose empire, click star", "Right/middle drag: pan   Wheel: zoom", "Ctrl+S: save   Ctrl+O: load   F: fit"]
        for i, hint in enumerate(hints):
            y = 728 + i * 19 - offset
            if y < self.screen.get_height() - 9:
                self._text(hint, (x, y), config.MUTED_TEXT, self.small_font)

        self.screen.set_clip(None)

    def _draw(self) -> None:
        self.screen.fill(config.BACKGROUND)
        self._draw_canvas()
        pygame.draw.rect(self.screen, config.PANEL, (0, 0, self.sidebar_x, 58))
        self._text("GALAXY MAP", (18, 14), config.TEXT, self.title_font)
        info = f"{len(self.layout.systems)} systems  |  {len(self.layout.edges)} hyperlanes  |  {len(self.layout.starts)} assigned starts"
        self._text(info, (235, 24), config.MUTED_TEXT, self.small_font)
        pygame.draw.rect(self.screen, config.PANEL, (0, self.screen.get_height() - 40, self.sidebar_x, 40))
        message = ("UNSAVED  |  " if self.dirty else "") + self.message
        while self.small_font.size(message)[0] > self.sidebar_x - 35 and len(message) > 5:
            message = message[:-4] + "..."
        color = (240, 115, 115) if self.is_error else config.SELECTION_COLOR
        self._text(message, (16, self.screen.get_height() - 29), color, self.small_font)
        self._draw_sidebar()
        if self.generate_dialog:
            self._draw_generate_dialog()
        if self.empire_manager:
            self._draw_empire_manager()
        pygame.display.flip()

    def run(self) -> None:
        while self.running:
            self.clock.tick(config.FPS)
            for event in pygame.event.get():
                self._handle_event(event)
            self._draw()
        pygame.quit()


def main() -> None:
    import sys

    GalaxyEditor(sys.argv[1] if len(sys.argv) > 1 else None).run()


if __name__ == "__main__":
    main()