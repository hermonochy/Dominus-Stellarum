import pygame

from . import config
from . import ui
from .galaxy import Galaxy

class PlayerController:
    def __init__(
        self,
        galaxy: Galaxy,
    ):
        self.galaxy = galaxy
        self.selected_system_id: int | None = None
        self.selected_system_ids: set[int] = set()
        self.hovered_system_id: int | None = None
        self._selection_drag_start: tuple[int, int] | None = None
        self._selection_drag_current: tuple[int, int] | None = None
        self._selection_dragging = False
        self._selection_drag_modifiers = 0
        self._valid_target_cache_key: tuple[int, tuple[int, ...]] | None = None
        self._valid_target_cache: set[int] = set()

        self.send_percent = (
            config.DEFAULT_SEND_PERCENT
        )
        self.send_count = 1
        self.use_percent = True
        self.nuke_targeting = False
        self.command_mode = False

        self.message = ""
        self.message_timer = 0.0
        self.message_history = []
        self.message_scroll = 0

    def set_galaxy(
        self,
        galaxy: Galaxy,
    ) -> None:
        self.galaxy = galaxy
        self.selected_system_id = None
        self.selected_system_ids.clear()
        self.hovered_system_id = None
        self._selection_drag_start = None
        self._selection_drag_current = None
        self._selection_dragging = False
        self._invalidate_target_cache()
        self.send_percent = (
            config.DEFAULT_SEND_PERCENT
        )
        self.send_count = 1
        self.use_percent = True
        self.nuke_targeting = False
        self.command_mode = False
        self.message = ""
        self.message_timer = 0.0
        self.message_history = []
        self.message_scroll = 0

    def _screen_height(self) -> int:
        surface = pygame.display.get_surface()
        if surface is not None:
            return surface.get_height()
        return config.HEIGHT

    def _over_bottom_bar(self, pos: tuple[int, int]) -> bool:
        return pos[1] >= self._screen_height() - ui.bottom_bar_height

    def _in_drag_zone(self, pos: tuple[int, int]) -> bool:
        bar_top = self._screen_height() - ui.bottom_bar_height
        return abs(pos[1] - bar_top) <= config.BAR_DRAG_TOLERANCE

    def update(
        self,
        dt: float,
        camera: dict,
    ) -> None:
        mouse_screen_pos = pygame.mouse.get_pos()
        world_pos = (
            (mouse_screen_pos[0] - camera['offset_x']) / camera['zoom'],
            (mouse_screen_pos[1] - camera['offset_y']) / camera['zoom'],
        )

        hovered = self.galaxy.system_at(world_pos)

        if mouse_screen_pos[1] >= self._screen_height() - ui.bottom_bar_height:
            hovered = None

        self.hovered_system_id = (
            None
            if hovered is None
            else hovered.id
        )

        self._validate_selection()

    def autopilot_active(self) -> bool:
        return self.galaxy.autopilot

    def handle_event(
        self,
        event: pygame.event.Event,
        camera: dict,
    ) -> None:
        if event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1:
                if self._in_drag_zone(event.pos):
                    ui.bar_dragging = True
                    return
                if self._over_bottom_bar(event.pos):
                    return
                if self.galaxy.player_succession_complete or self.galaxy.autopilot:
                    return
                self._selection_drag_start = event.pos
                self._selection_drag_current = event.pos
                self._selection_dragging = False
                self._selection_drag_modifiers = (
                    getattr(event, "mod", 0) | pygame.key.get_mods()
                )

            elif event.button == 3:
                if self._over_bottom_bar(event.pos):
                    return
                if self.galaxy.player_succession_complete:
                    return
                if self.galaxy.autopilot and not self.command_mode:
                    return
                self._right_click(event.pos, camera)

        elif event.type == pygame.MOUSEMOTION:
            if ui.bar_dragging:
                screen_h = self._screen_height()
                ui.bottom_bar_height = ui.clamp_bar_height(
                    screen_h - event.pos[1],
                    screen_h,
                )
            elif self._selection_drag_start is not None:
                self._selection_drag_current = event.pos
                dx = event.pos[0] - self._selection_drag_start[0]
                dy = event.pos[1] - self._selection_drag_start[1]
                if dx * dx + dy * dy >= 36:
                    self._selection_dragging = True

        elif event.type == pygame.MOUSEBUTTONUP:
            if event.button == 1:
                ui.bar_dragging = False
                if self._selection_drag_start is not None:
                    start = self._selection_drag_start
                    was_dragging = self._selection_dragging
                    modifiers = self._selection_drag_modifiers
                    self._selection_drag_start = None
                    self._selection_drag_current = None
                    self._selection_dragging = False
                    if was_dragging:
                        self._select_area(start, event.pos, camera, modifiers)
                    elif not self._over_bottom_bar(event.pos):
                        self._left_click(event.pos, camera, modifiers)

    def selection_box(self) -> pygame.Rect | None:
        if not self._selection_dragging or self._selection_drag_start is None or self._selection_drag_current is None:
            return None
        start_x, start_y = self._selection_drag_start
        end_x, end_y = self._selection_drag_current
        rect = pygame.Rect(
            min(start_x, end_x),
            min(start_y, end_y),
            abs(end_x - start_x),
            abs(end_y - start_y),
        )
        if rect.width < 4 or rect.height < 4:
            rect.inflate_ip(max(0, 4 - rect.width), max(0, 4 - rect.height))
        return rect

    def _convert_screen_to_world(
        self,
        screen_pos: tuple[int, int],
        camera: dict,
    ) -> tuple[int, int]:
        return (
            int((screen_pos[0] - camera['offset_x']) / camera['zoom']),
            int((screen_pos[1] - camera['offset_y']) / camera['zoom']),
        )

    def _left_click(
        self,
        position: tuple[int, int],
        camera: dict,
        modifiers: int = 0,
    ) -> None:
        world_pos = self._convert_screen_to_world(position, camera)
        system = self.galaxy.system_at(world_pos)
        ctrl_held = bool(modifiers & pygame.KMOD_CTRL)
        shift_held = bool(modifiers & pygame.KMOD_SHIFT)

        if system is None:
            if not ctrl_held and not shift_held:
                self._clear_selection()
            return

        if self.command_mode:
            self.command_mode = False

        if system.owner_id != config.PLAYER_ID:
            self._set_message("You can only select your own systems.")
            return

        if ctrl_held or shift_held:
            if system.id in self.selected_system_ids:
                self.selected_system_ids.remove(system.id)
                if self.selected_system_id == system.id:
                    self.selected_system_id = max(self.selected_system_ids) if self.selected_system_ids else None
            else:
                self.selected_system_ids.add(system.id)
                self.selected_system_id = system.id
        else:
            self.selected_system_ids = {system.id}
            self.selected_system_id = system.id

        self._invalidate_target_cache()
        count = len(self.selected_system_ids)
        if count > 1:
            self._set_message(f"Selected {count} systems")
        elif count == 1:
            self._set_message(f"Selected {system.name}")
        else:
            self._set_message("System deselected")

    def _select_area(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        camera: dict,
        modifiers: int,
    ) -> None:
        start_x, start_y = start
        end_x, end_y = end
        rect = pygame.Rect(
            min(start_x, end_x),
            min(start_y, end_y),
            abs(end_x - start_x),
            abs(end_y - start_y),
        )
        if rect.width < 4 or rect.height < 4:
            rect.inflate_ip(max(0, 4 - rect.width), max(0, 4 - rect.height))
        rect.bottom = min(rect.bottom, self._screen_height() - ui.bottom_bar_height)
        if rect.width <= 0 or rect.height <= 0:
            return

        selected = {
            system.id
            for system in self.galaxy.systems
            if system.owner_id == config.PLAYER_ID
            and rect.collidepoint(
                int(system.pos.x * camera["zoom"] + camera["offset_x"]),
                int(system.pos.y * camera["zoom"] + camera["offset_y"]),
            )
        }
        ctrl_held = bool(modifiers & pygame.KMOD_CTRL)
        shift_held = bool(modifiers & pygame.KMOD_SHIFT)

        if ctrl_held or shift_held:
            self.selected_system_ids.symmetric_difference_update(selected)
        else:
            self.selected_system_ids = selected

        self.selected_system_id = max(self.selected_system_ids) if self.selected_system_ids else None
        self._invalidate_target_cache()
        self._set_message(f"Selected {len(self.selected_system_ids)} systems")

    def _clear_selection(self) -> None:
        self.selected_system_id = None
        self.selected_system_ids.clear()
        self._invalidate_target_cache()

    def _invalidate_target_cache(self) -> None:
        self._valid_target_cache_key = None
        self._valid_target_cache.clear()

    def toggle_command_mode(self) -> None:
        if self.galaxy.player_succession_complete:
            return
        ship = self.galaxy.command.get(config.PLAYER_ID)
        if ship is None:
            self._set_message("No command ship available during the succession crisis.")
            return
        self.command_mode = not self.command_mode
        self.nuke_targeting = False
        self._clear_selection()
        if self.command_mode:
            self._set_message("Command ship selected. Right-click a friendly system to relocate.")
        elif self.galaxy.autopilot:
            self._set_message("Command ship deselected. The AI still controls fleet orders.")
        else:
            self._set_message("Fleet control selected.")

    def adjust_escorts(self, amount: int) -> None:
        if self.galaxy.player_succession_complete:
            return
        ship = self.galaxy.command.get(config.PLAYER_ID)
        if ship is None or ship.system_id is None:
            self._set_message("Escorts can only be adjusted while the command ship is docked.")
            return
        empire = self.galaxy.empires[config.PLAYER_ID]
        capital = self.galaxy.systems[ship.system_id]
        if capital.owner_id != config.PLAYER_ID:
            return
        if amount > 0:
            step = min(config.ESCORT_RECRUIT_STEP, int(capital.ships))
            if step < 1:
                self._set_message(f"{capital.name} has no spare ships for escorts.")
                return
            capital.ships -= step
            empire.escorts += step
            self.galaxy._ship_count_cache = None
            self._set_message(f"{empire.escorts:.0f} escorts guarding the command ship (+{step}).")
        else:
            step = min(config.ESCORT_RECRUIT_STEP, int(empire.escorts))
            if step < 1:
                self._set_message("No escorts to release.")
                return
            empire.escorts -= step
            capital.ships += step
            self.galaxy._ship_count_cache = None
            self._set_message(f"{empire.escorts:.0f} escorts remaining; {step} returned to {capital.name}.")

    def _right_click(
        self,
        position: tuple[int, int],
        camera: dict,
    ) -> None:
        if self.galaxy.player_succession_complete or (self.galaxy.autopilot and not self.command_mode):
            return
        empire = self.galaxy.empires[config.PLAYER_ID]
        if not self.galaxy.command.can_order(config.PLAYER_ID):
            self._set_message(f"Command disabled. {empire.command_lockout:.0f}s until AI succession.")
            return
        if self.command_mode:
            world_pos = self._convert_screen_to_world(position, camera)
            target = self.galaxy.system_at(world_pos)
            if target is None:
                return
            if self.galaxy.command.move(config.PLAYER_ID, target.id, explicit=True):
                self._set_message(f"Command ship relocating to {target.name}.")
            else:
                self._set_message("Select a different friendly system reachable through your territory.")
            return
        if self.nuke_targeting:
            world_pos = self._convert_screen_to_world(position, camera)
            target = self.galaxy.system_at(world_pos)
            if target is None:
                return
            self._fire_nuke(target)
            return

        if not self.selected_system_ids and self.selected_system_id is not None:
            self.selected_system_ids.add(self.selected_system_id)
        self._validate_selection()
        if not self.selected_system_ids:
            self._set_message("Select one or more of your systems first.")
            return

        world_pos = self._convert_screen_to_world(position, camera)
        target = self.galaxy.system_at(world_pos)
        if target is None:
            return

        launched_count = 0
        launched_ships = 0
        route_hops = 0
        uses_wormhole = False
        unavailable = 0
        for source_id in sorted(self.selected_system_ids):
            if target.id == source_id:
                continue
            source = self.galaxy.get_system(source_id)
            if source.owner_id != config.PLAYER_ID:
                unavailable += 1
                continue
            route = self.galaxy.shortest_path(source.id, target.id)
            if route is None or len(route) < 2:
                unavailable += 1
                continue

            if self.use_percent:
                amount = int(source.ships * max(0, min(100, self.send_percent)) / 100)
                launched = self.galaxy._launch_exact(source.id, target.id, amount, route, explicit=True) if amount > 0 else False
            else:
                amount = max(0, int(self.send_count))
                launched = self.galaxy._launch_exact(source.id, target.id, amount, route, explicit=True) if amount > 0 else False

            if launched:
                launched_count += 1
                launched_ships += amount
                route_hops = max(route_hops, len(route) - 1)
                if self.galaxy.wormholes.active and not uses_wormhole:
                    uses_wormhole = any(self.galaxy.wormholes.edge(a, b) is not None for a, b in zip(route, route[1:]))
            else:
                unavailable += 1

        if launched_count == 0:
            self._set_message("No fleets could be launched from the selected systems.")
            return

        action = "Reinforcing" if target.owner_id == config.PLAYER_ID else "Fleet sent to"
        source_desc = f"{launched_count} system" if launched_count == 1 else f"{launched_count} systems"
        order_desc = f"{self.send_percent}%" if self.use_percent else f"{self.send_count} ships"
        suffix = f", {unavailable} unavailable" if unavailable else ""
        if uses_wormhole:
            suffix += ", via wormhole"
        self._set_message(
            f"{action} {target.name} from {source_desc} ({order_desc}, {launched_ships} ships, up to {route_hops} hyperlanes{suffix})"
        )

    def toggle_nuke_mode(self) -> None:
        if self.galaxy.autopilot or self.galaxy.player_succession_complete:
            return
        if not self.galaxy.command.can_order(config.PLAYER_ID):
            self._set_message("Command disabled. Nuclear launch unavailable.")
            return
        self.command_mode = False
        if self.nuke_targeting:
            self.nuke_targeting = False
            self._set_message("Nuclear strike disarmed.")
            return

        if not config.NUCLEAR_ENABLED:
            self._set_message("Nuclear weapons are disabled on this difficulty.")
            return

        if self.galaxy.command.capital(config.PLAYER_ID) is None:
            self._set_message("Your command ship must be docked at your capital to launch nuclear missiles.")
            return

        missiles = self.galaxy.empires[config.PLAYER_ID].missiles_remaining
        if missiles <= 0:
            self.nuke_targeting = False
            self._set_message("You have no missiles remaining.")
            return

        if self.galaxy.nuclear_cooldown > 0.0:
            self._set_message(
                f"Nuclear launch cooldown: {int(self.galaxy.nuclear_cooldown)}s remaining."
            )
            return

        self.nuke_targeting = True
        self._set_message(
            f"Nuclear strike armed ({missiles} remaining). Right-click a target."
        )

    def _fire_nuke(self, target) -> None:
        success, message = self.galaxy.launch_player_nuclear(target.id)
        self._set_message(message)
        if success:
            self.nuke_targeting = False

    def _validate_selection(self) -> None:
        if not self.selected_system_ids and self.selected_system_id is not None:
            self.selected_system_ids.add(self.selected_system_id)
        invalid_selection = any(
            system_id < 0
            or system_id >= len(self.galaxy.systems)
            or self.galaxy.systems[system_id].owner_id != config.PLAYER_ID
            for system_id in self.selected_system_ids
        )
        if invalid_selection:
            self.selected_system_ids = {
                system_id
                for system_id in self.selected_system_ids
                if 0 <= system_id < len(self.galaxy.systems)
                and self.galaxy.systems[system_id].owner_id == config.PLAYER_ID
            }
            if self.selected_system_id not in self.selected_system_ids:
                self.selected_system_id = max(self.selected_system_ids) if self.selected_system_ids else None
            self._invalidate_target_cache()

    def _set_message(
        self,
        message: str,
    ) -> None:
        if not self.message_history or self.message_history[-1] != message:
            self.message_history.append(message)
            if len(self.message_history) > 2500:
                del self.message_history[:500]
            if self.message_scroll:
                self.message_scroll += 1
        self.message = message
        self.message_timer = 0.0

    def valid_target_ids(self) -> set[int]:
        if self.galaxy.player_succession_complete:
            return set()
        if self.command_mode:
            ship = self.galaxy.command.get(config.PLAYER_ID)
            if ship is None or ship.system_id is None:
                return set()
            return self.galaxy.command.reachable_destinations(config.PLAYER_ID)
        if self.galaxy.autopilot:
            return set()

        if not self.selected_system_ids and self.selected_system_id is None:
            return set()
        revision = self.galaxy.wormholes.revision
        if self._valid_target_cache_key is None or self._valid_target_cache_key[0] != revision:
            selected = tuple(sorted(self.selected_system_ids or {self.selected_system_id}))
            cache_key = (revision, selected)
            selected_set = set(selected)
            visited: set[int] = set()
            targets: set[int] = set()
            for system_id in selected:
                if system_id in visited:
                    continue
                component: set[int] = set()
                stack = [system_id]
                while stack:
                    current = stack.pop()
                    if current in visited:
                        continue
                    visited.add(current)
                    component.add(current)
                    stack.extend(self.galaxy.travel_neighbors.get(current, set()) - visited)
                if len(component.intersection(selected_set)) > 1:
                    targets.update(component)
                else:
                    targets.update(component - selected_set)
            self._valid_target_cache_key = cache_key
            self._valid_target_cache = targets
        return self._valid_target_cache

    def toggle_gathering_point(
        self,
        camera: dict,
        screen_pos: tuple[int, int],
    ) -> None:
        if self.galaxy.autopilot or not self.galaxy.command.can_order(config.PLAYER_ID):
            return

        if self._over_bottom_bar(screen_pos):
            return

        world_pos = self._convert_screen_to_world(screen_pos, camera)
        system = self.galaxy.system_at(world_pos)

        if system is None:
            return

        if self.galaxy.toggle_gathering_point(system.id):
            if system.id in self.galaxy.gathering_points:
                self._set_message(
                    f"{system.name} is now a gathering point."
                )
            else:
                self._set_message(
                    f"{system.name} is no longer a gathering point."
                )
        else:
            self._set_message(
                "Unable to set gathering point."
            )
