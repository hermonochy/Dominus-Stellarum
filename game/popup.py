import pygame

from . import config
from .combat import escort_range

class EmpirePopup:
    def __init__(self):
        self.visible = False
        self.empire = None
        self.galaxy = None
        self.on_close = None
        self.panel_rect = None
        self.close_rect = None
        self._cache = {}
        self.tab = "details"
        self.tab_rects = {}
        self.diplomacy_scroll = 0
        self.diplomacy_visible_rows = 1
        self.alliance_buttons = {}
        self.alliance_feedback = ""
        self.alliance_feedback_ok = None
        self.alliance_candidate_cache = (None, None)

    def open(self, empire, galaxy):
        self.visible = True
        self.empire = empire
        self.galaxy = galaxy
        self._cache = {}
        self.tab = "details"
        self.tab_rects = {}
        self.diplomacy_scroll = 0
        self.diplomacy_visible_rows = 1
        self.alliance_buttons = {}
        self.alliance_feedback = ""
        self.alliance_feedback_ok = None
        self.alliance_candidate_cache = (None, None)

    def close(self):
        if not self.visible:
            return
        self.visible = False
        self.empire = None
        self.galaxy = None
        self.panel_rect = None
        self.close_rect = None
        self._cache = {}
        self.tab = "details"
        self.tab_rects = {}
        self.diplomacy_scroll = 0
        self.diplomacy_visible_rows = 1
        self.alliance_buttons = {}
        self.alliance_feedback = ""
        self.alliance_feedback_ok = None
        self.alliance_candidate_cache = (None, None)
        if self.on_close is not None:
            self.on_close()

    def handle_event(self, event):
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.close()
            elif event.key == pygame.K_d:
                self.tab = "diplomacy" if self.tab == "details" else "details"
            elif self.tab == "diplomacy" and event.key in (pygame.K_UP, pygame.K_DOWN, pygame.K_PAGEUP, pygame.K_PAGEDOWN):
                direction = -1 if event.key in (pygame.K_UP, pygame.K_PAGEUP) else 1
                amount = self.diplomacy_visible_rows if event.key in (pygame.K_PAGEUP, pygame.K_PAGEDOWN) else 1
                self._scroll_diplomacy(direction * amount)
            return True
        if event.type == pygame.MOUSEWHEEL and self.tab == "diplomacy":
            self._scroll_diplomacy(-event.y)
            return True
        if event.type == pygame.MOUSEBUTTONDOWN and event.button in (4, 5) and self.tab == "diplomacy":
            self._scroll_diplomacy(-1 if event.button == 4 else 1)
            return True
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.panel_rect is None:
                return True
            if not self.panel_rect.collidepoint(event.pos):
                self.close()
                return True
            if self.close_rect is not None and self.close_rect.collidepoint(event.pos):
                self.close()
                return True
            if self.tab == "diplomacy":
                for action, rect in self.alliance_buttons.items():
                    if rect.collidepoint(event.pos):
                        director = self.galaxy.alliances
                        if action == "request":
                            self.alliance_feedback_ok, self.alliance_feedback = director.request(config.PLAYER_ID, self.empire.id)
                        else:
                            self.alliance_feedback_ok, self.alliance_feedback = director.respond(config.PLAYER_ID, self.empire.id, action == "accept")
                        if self.alliance_feedback and self.alliance_feedback not in director.notices:
                            self.galaxy.pending_messages.append(self.alliance_feedback)
                        self.alliance_buttons.clear()
                        self.alliance_candidate_cache = (None, None)
                        return True
            for tab, rect in self.tab_rects.items():
                if rect.collidepoint(event.pos):
                    self.tab = tab
                    return True
            return True
        return True

    def _diplomacy_empires(self):
        return [other for other in self.galaxy.empires if other.alive and other.id != self.empire.id]

    def _scroll_diplomacy(self, amount):
        limit = max(0, len(self._diplomacy_empires()) - self.diplomacy_visible_rows)
        self.diplomacy_scroll = max(0, min(limit, self.diplomacy_scroll + amount))

    def _fit_text(self, font, text, width):
        if font.size(text)[0] <= width:
            return text
        while text and font.size(text + "...")[0] > width:
            text = text[:-1]
        return text + "..."

    def _draw_alliance_controls(self, screen, left, top, width, font, small):
        self.alliance_buttons.clear()
        director = self.galaxy.alliances
        player = config.PLAYER_ID
        other = self.empire.id
        height = max(48, font.get_height() + 16)
        if other == player or not director.notifications_allowed() or not self.empire.alive or not self.galaxy.empires[player].alive:
            return top
        pair = director.pair(player, other)
        pending = director.request_for(player, other)
        active = director.active.get(pair)
        label = ""
        buttons = []
        if active is not None:
            label = f"Allied against {director.name(active)}"
        elif pending:
            a, b, enemy = pending
            label = f"{director.name(a)} proposes war cooperation against {director.name(enemy)}"
            if b == player:
                buttons = [("accept", "Accept"), ("decline", "Decline")]
        else:
            key = (self.galaxy.sim_time, director.version, other)
            if self.alliance_candidate_cache[0] != key:
                self.alliance_candidate_cache = (key, director.candidate(player, other))
            candidate = self.alliance_candidate_cache[1]
            if candidate is not None:
                label = f"Proposed shared enemy: {director.name(candidate)}"
                buttons = [("request", "Request Alliance")]
            else:
                label = "No eligible alliance: a strong, reachable shared enemy is required."
                buttons = [(None, "Request Alliance")]
        label_surface = small.render(self._fit_text(small, label, width - 12), True, config.MUTED_TEXT)
        screen.blit(label_surface, (left + 4, top))
        top += small.get_height() + 4
        button_width = (width - 8 * (len(buttons) - 1)) // max(1, len(buttons))
        for action, text in buttons:
            text_surface = font.render(text.upper(), True, config.TEXT if action else config.MUTED_TEXT)
            rect = pygame.Rect(left, top, button_width, height)
            if action:
                self.alliance_buttons[action] = rect
            fill = (24, 96, 65) if action in ("request", "accept") else (95, 39, 45) if action == "decline" else config.PANEL_LIGHT
            border = (105, 235, 165) if action in ("request", "accept") else (235, 120, 120) if action == "decline" else config.MUTED_TEXT
            pygame.draw.rect(screen, fill, rect, border_radius=6)
            pygame.draw.rect(screen, border, rect, 2, border_radius=6)
            screen.blit(text_surface, text_surface.get_rect(center=rect.center))
            left += rect.width + 8
        if buttons:
            top += height + 4
        if self.alliance_feedback:
            left = self.panel_rect.left + int(self.panel_rect.width * 0.06)
            refused = self.alliance_feedback.startswith("Alliance refused:")
            heading = "ALLIANCE REFUSED" if refused else "ALLIANCE ACCEPTED" if self.alliance_feedback_ok else "ALLIANCE NOT FORMED"
            color = (125, 240, 170) if self.alliance_feedback_ok else (255, 135, 135)
            fill = (24, 72, 49) if self.alliance_feedback_ok else (83, 32, 40)
            rect = pygame.Rect(left, top, width, 2 * small.get_height() + 12)
            pygame.draw.rect(screen, fill, rect, border_radius=5)
            pygame.draw.rect(screen, color, rect, 2, border_radius=5)
            title = small.render(heading, True, color)
            screen.blit(title, title.get_rect(midtop=(rect.centerx, top + 4)))
            detail = self.alliance_feedback.removeprefix("Alliance refused: ")
            feedback = small.render(self._fit_text(small, detail, width - 16), True, config.TEXT)
            screen.blit(feedback, feedback.get_rect(midtop=(rect.centerx, top + small.get_height() + 6)))
            top = rect.bottom + 4
        return top + 5

    def _draw_diplomacy(self, screen, left, top, width, bottom, size, small_size):
        font = self._get_font(size)
        small = self._get_font(small_size)
        director = self.galaxy.alliances
        self.alliance_buttons.clear()
        player = config.PLAYER_ID
        if self.empire.id != player and director.notifications_allowed() and self.empire.alive and self.galaxy.empires[player].alive:
            action_font = self._get_font(max(20, size + 5))
            action_height = max(48, action_font.get_height() + 16) + small.get_height() + 13
            if self.alliance_feedback:
                action_height += 2 * small.get_height() + 16
            bottom -= action_height
            self._draw_alliance_controls(screen, left, bottom + 5, width, action_font, small)
        row_height = max(font.get_height() + small.get_height() + 9, 33)
        header = small.render("EMPIRE / ALLIANCE", True, config.MUTED_TEXT)
        screen.blit(header, (left + 8, top))
        header = small.render("RELATIONSHIP", True, config.MUTED_TEXT)
        screen.blit(header, header.get_rect(topright=(left + width - 18, top)))
        top += small.get_height() + 8
        self.diplomacy_visible_rows = max(1, (bottom - top - small.get_height() - 8) // row_height)
        empires = self._diplomacy_empires()
        self._scroll_diplomacy(0)
        visible = empires[self.diplomacy_scroll:self.diplomacy_scroll + self.diplomacy_visible_rows]
        if not empires:
            screen.blit(small.render("No other surviving empires.", True, config.MUTED_TEXT), (left + 8, top))
        for index, other in enumerate(visible):
            y = top + index * row_height
            rect = pygame.Rect(left, y, width - 10, row_height - 2)
            pygame.draw.rect(screen, config.PANEL_LIGHT, rect, border_radius=4)
            value = self.galaxy.diplomacy.relationship(self.empire.id, other.id)
            pair = director.pair(self.empire.id, other.id)
            enemy = director.active.get(pair)
            pending = director.pending.get(pair)
            if enemy is not None:
                color, status = (100, 240, 170), "Allied"
            elif value < 0:
                color, status = (240, 80, 80), "Hostile"
            elif value > 0:
                color, status = (90, 215, 125), "Friendly"
            else:
                color, status = (170, 170, 170), "Neutral"
            number = f"{value:+.2f}" if value else "0.00"
            result = font.render(f"{number}  {status}", True, color)
            screen.blit(result, result.get_rect(topright=(rect.right - 8, y + 3)))
            name = other.name
            label = font.render(self._fit_text(font, name, max(20, width - result.get_width() - 36)), True, config.TEXT)
            screen.blit(label, (left + 8, y + 3))
            detail = ""
            if enemy is not None:
                detail = f"Shared enemy: {director.name(enemy)}"
            elif pending:
                a, b, target = pending
                detail = f"Pending: {director.name(a)} -> {director.name(b)} | Against {director.name(target)}"
            if detail:
                surface = small.render(self._fit_text(small, detail, width - 28), True, config.SELECTION_COLOR if pending else color)
                screen.blit(surface, (left + 8, y + font.get_height() + 4))
        if len(empires) > self.diplomacy_visible_rows:
            y = top + self.diplomacy_visible_rows * row_height
            track = pygame.Rect(left + width - 5, top, 5, self.diplomacy_visible_rows * row_height)
            pygame.draw.rect(screen, config.PANEL_LIGHT, track, border_radius=2)
            thumb_h = max(8, int(track.height * self.diplomacy_visible_rows / len(empires)))
            offset = int((track.height - thumb_h) * self.diplomacy_scroll / (len(empires) - self.diplomacy_visible_rows))
            pygame.draw.rect(screen, config.LANE_HIGHLIGHT, pygame.Rect(track.x, track.y + offset, track.width, thumb_h), border_radius=2)
            note = small.render(f"{self.diplomacy_scroll + 1}-{self.diplomacy_scroll + len(visible)} of {len(empires)}  |  Scroll for more", True, config.MUTED_TEXT)
            screen.blit(note, (left, y + 3))

    def _get_font(self, size):
        key = ("font", size)
        font = self._cache.get(key)
        if font is None:
            font = pygame.font.Font(None, size)
            self._cache[key] = font
        return font

    def _get_text(self, text, size, color):
        key = ("text", text, size, color)
        surface = self._cache.get(key)
        if surface is None:
            surface = self._get_font(size).render(text, True, color)
            self._cache[key] = surface
        return surface

    def _get_wrapped(self, text, size, max_width):
        key = ("wrap", text, size, max_width)
        lines = self._cache.get(key)
        if lines is None:
            font = self._get_font(size)
            lines = []
            current = ""
            for word in text.split(" "):
                candidate = word if not current else current + " " + word
                if font.size(candidate)[0] <= max_width:
                    current = candidate
                else:
                    if current:
                        lines.append(current)
                    current = word
            if current:
                lines.append(current)
            self._cache[key] = lines
        return lines

    def _get_overlay(self, sw, sh):
        key = ("overlay", sw, sh)
        overlay = self._cache.get(key)
        if overlay is None:
            overlay = pygame.Surface((sw, sh), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 165))
            self._cache[key] = overlay
        return overlay

    def _happiness_word(self, happiness: float) -> str:
        if happiness >= 75.0:
            return "joyful"
        if happiness >= 60.0:
            return "content"
        if happiness >= config.HAPPINESS_REBELLION_THRESHOLD:
            return "restless"
        if happiness >= 20.0:
            return "riven by unrest"
        return "on the brink of revolt"

    def draw(self, screen):
        if not self.visible or self.empire is None or self.galaxy is None:
            return

        sw = screen.get_width()
        sh = screen.get_height()
        empire = self.empire

        scale = min(sw / 1280, sh / 800, 1.5)
        panel_w = max(320, int(sw * config.POPUP_WIDTH_RATIO))
        panel_h = min(sh - 12, max(240, int(sh * max(config.POPUP_HEIGHT_RATIO, 0.80))))
        panel_rect = pygame.Rect(0, 0, panel_w, panel_h)
        panel_rect.center = (sw // 2, sh // 2)
        self.panel_rect = panel_rect

        screen.blit(self._get_overlay(sw, sh), (0, 0))
        pygame.draw.rect(screen, config.PANEL, panel_rect, border_radius=16)
        pygame.draw.rect(screen, config.LANE_HIGHLIGHT, panel_rect, 3, border_radius=16)

        pad = int(panel_w * 0.06)
        content_left = panel_rect.left + pad
        content_width = panel_w - pad * 2

        title_size = max(28, int(52 * scale))
        body_size = max(18, int(26 * scale))
        small_size = max(14, int(19 * scale))
        tiny_size = max(12, int(15 * scale))

        cursor_y = panel_rect.top + int(pad * 0.7)
        title = self._get_text(self._fit_text(self._get_font(title_size), empire.name, content_width), title_size, empire.color if sum(empire.color) >= 130 else config.COMMAND_DARK_EMPIRE_MARKER_COLOR)
        screen.blit(title, title.get_rect(center=(panel_rect.centerx, cursor_y + title.get_height() // 2)))
        cursor_y += title.get_height() + int(4 * scale)

        subtitle_parts = ["YOUR EMPIRE" if empire.is_player else "AI POWER"]
        if not empire.alive:
            subtitle_parts.append("ELIMINATED")
        if empire.is_player and self.galaxy.autopilot:
            subtitle_parts.append("AUTOPILOT")
        subtitle = self._get_text("  |  ".join(subtitle_parts), small_size, config.MUTED_TEXT)
        screen.blit(subtitle, subtitle.get_rect(center=(panel_rect.centerx, cursor_y + subtitle.get_height() // 2)))
        cursor_y += subtitle.get_height() + int(12 * scale)

        pygame.draw.line(
            screen,
            config.LANE_COLOR,
            (content_left, cursor_y),
            (content_left + content_width, cursor_y),
            2,
        )
        cursor_y += int(8 * scale)
        tab_height = max(22, int(28 * scale))
        tab_width = (content_width - 8) // 2
        for index, (tab, text) in enumerate((("details", "INTELLIGENCE"), ("diplomacy", "DIPLOMACY"))):
            rect = pygame.Rect(content_left + index * (tab_width + 8), cursor_y, tab_width, tab_height)
            self.tab_rects[tab] = rect
            pygame.draw.rect(screen, config.PANEL_LIGHT, rect, border_radius=4)
            if self.tab == tab:
                pygame.draw.rect(screen, config.LANE_HIGHLIGHT, rect, 2, border_radius=4)
            surface = self._get_text(text, small_size, config.TEXT if self.tab == tab else config.MUTED_TEXT)
            screen.blit(surface, surface.get_rect(center=rect.center))
        cursor_y += tab_height + int(12 * scale)
        if self.tab == "diplomacy":
            self._draw_diplomacy(screen, content_left, cursor_y, content_width, panel_rect.bottom - pad, small_size, tiny_size)
            self._draw_footer(screen, panel_rect, pad, scale, tiny_size, False)
            return

        show_escorts = empire.id == config.PLAYER_ID or config.COMMAND_SHOW_ENEMY_CAPITALS

        systems = self.galaxy.empire_system_count(empire.id)
        ships = int(self.galaxy.empire_ship_count(empire.id))
        strength = int(self.galaxy.empire_strength(empire.id))
        missiles = empire.missiles_remaining
        escort_count = int(empire.escorts)
        stats_font = self._get_font(body_size)

        stats_segments = [
            f"Systems: {systems}",
            f"Ships: {ships}",
            f"Strength: {strength:,}",
        ]
        if config.NUCLEAR_ENABLED:
            stats_segments.append(f"Missiles: {missiles}")
        if show_escorts:
            stats_segments.append(f"Escorts: {escort_count}")

        separator = "    "
        stats_text = separator.join(stats_segments)
        while stats_font.size(stats_text)[0] > content_width and separator:
            separator = separator[:-1]
            stats_text = separator.join(stats_segments)
        stats = stats_font.render(stats_text, True, config.TEXT)
        screen.blit(stats, (content_left, cursor_y))
        cursor_y += stats.get_height() + int(6 * scale)

        mood_color = (
            (120, 230, 160) if empire.happiness >= 75.0
            else config.SELECTION_COLOR if empire.happiness >= 60.0
            else (245, 185, 65) if empire.happiness >= config.HAPPINESS_REBELLION_THRESHOLD
            else (245, 135, 70) if empire.happiness >= 20.0
            else (240, 80, 80)
        )
        mood = stats_font.render(
            f"Stability: {int(empire.happiness)}% ({self._happiness_word(empire.happiness)})",
            True,
            mood_color,
        )
        screen.blit(mood, (content_left, cursor_y))
        cursor_y += mood.get_height() + int(14 * scale)

        player_command = empire.id == config.PLAYER_ID
        if player_command or config.COMMAND_SHOW_ENEMY_CAPITALS:
            ship = self.galaxy.command.get(empire.id)
            if empire.command_lockout > 0.0:
                command_label = f"Command lost - {empire.command_lockout:.0f}s until AI succession"
            elif ship is None:
                command_label = "Command ship unavailable"
            elif ship.system_id is None:
                command_label = "Command ship in transit"
            elif player_command and not self.galaxy.player_succession_complete:
                command_label = f"Your capital: {self.galaxy.systems[ship.system_id].name}"
            elif player_command:
                command_label = f"Former capital: {self.galaxy.systems[ship.system_id].name}"
            else:
                command_label = f"Capital (testing): {self.galaxy.systems[ship.system_id].name}"
            command_color = empire.color
            if sum(command_color) < 180:
                command_color = config.COMMAND_DARK_EMPIRE_MARKER_COLOR
            command_surface = self._get_text(command_label, small_size, command_color)
            screen.blit(command_surface, (content_left, cursor_y))
            cursor_y += command_surface.get_height() + int(8 * scale)

        if show_escorts and empire.escorts >= 1.0:
            escort_line = f"Escort screen: {escort_count} ships, engagement range {escort_range(empire.escorts):.0f}"
            escort_surface = self._get_text(escort_line, small_size, config.VALID_TARGET_COLOR)
            screen.blit(escort_surface, (content_left, cursor_y))
            cursor_y += escort_surface.get_height() + int(8 * scale)

        heading = self._get_text("INTELLIGENCE REPORT", small_size, config.SELECTION_COLOR)
        screen.blit(heading, (content_left, cursor_y))
        cursor_y += heading.get_height() + int(6 * scale)

        lore = config.EMPIRE_LORE.get(empire.name, "No intelligence available on this power.")
        for line in self._get_wrapped(lore, body_size, content_width):
            surface = self._get_text(line, body_size, config.MUTED_TEXT)
            screen.blit(surface, (content_left, cursor_y))
            cursor_y += surface.get_height() + int(4 * scale)

        self._draw_footer(screen, panel_rect, pad, scale, tiny_size, player_command)

    def _draw_footer(self, screen, panel_rect, pad, scale, tiny_size, player_command):
        footer_y = panel_rect.bottom - int(pad * 0.5)
        hint = self._get_text("Click outside or press Esc to close", tiny_size, config.MUTED_TEXT)
        screen.blit(hint, hint.get_rect(center=(panel_rect.centerx, footer_y - hint.get_height() // 2)))

        if player_command and not self.galaxy.player_succession_complete:
            autopilot_hint = self._get_text(
                "Press A to toggle autopilot",
                tiny_size,
                config.SELECTION_COLOR,
            )
            autopilot_rect = autopilot_hint.get_rect(
                midbottom=(panel_rect.centerx, footer_y - hint.get_height() - 8)
            )
            pygame.draw.rect(screen, config.PANEL_LIGHT, autopilot_rect.inflate(10, 4), border_radius=3)
            screen.blit(autopilot_hint, autopilot_rect)

        close_center = (panel_rect.right - pad, panel_rect.top + pad)
        close_r = max(12, int(13 * scale))
        pygame.draw.circle(screen, config.PANEL_LIGHT, close_center, close_r)
        pygame.draw.circle(screen, config.LANE_HIGHLIGHT, close_center, close_r, 2)
        d = int(close_r * 0.45)
        pygame.draw.line(screen, config.TEXT, (close_center[0] - d, close_center[1] - d), (close_center[0] + d, close_center[1] + d), 2)
        pygame.draw.line(screen, config.TEXT, (close_center[0] - d, close_center[1] + d), (close_center[0] + d, close_center[1] - d), 2)
        self.close_rect = pygame.Rect(0, 0, close_r * 2 + 8, close_r * 2 + 8)
        self.close_rect.center = close_center
