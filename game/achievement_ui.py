import math
import pygame

from .achievements import ACHIEVEMENTS

GOLD = (255, 213, 116)
IVORY = (241, 239, 226)
MUTED = (159, 176, 198)
GROUPS = (
    ("I", "CONQUEST", ("first_victory", "hard_victory", "brutal_victory")),
    ("II", "DEFIANCE", ("reborn", "against_all_odds", "never_surrender", "homeless", "hubris", "martyr")),
    ("III", "WARFARE", ("capital_capture", "capital_destroyed", "arsenal", "depot")),
    ("IV", "STRATEGY & EXPLORATION", ("alliance", "wormhole")),
    ("V", "LEGACY", ("completionist",)),
)


def badge(surface, center, radius, color, index, unlocked):
    x, y = center
    dark = (44, 37, 27) if unlocked else (25, 34, 49)
    points = [(round(x + radius * math.cos(math.pi * i / 3 - math.pi / 2)), round(y + radius * math.sin(math.pi * i / 3 - math.pi / 2))) for i in range(6)]
    pygame.draw.polygon(surface, dark, points)
    pygame.draw.polygon(surface, color, points, 2)
    pygame.draw.circle(surface, color, center, int(radius * .68), 1)
    for side in (-1, 1):
        for i in range(4):
            px = x + side * (radius * .72 + i * 1.2)
            py = y + radius * .20 + i * radius * .15
            pygame.draw.line(surface, color, (px, py), (px + side * 7, py - 5), 2)
    r = radius * .45
    star = [(round(x + (r if i % 2 == 0 else r * .42) * math.cos(i * math.pi / 5 - math.pi / 2)), round(y + (r if i % 2 == 0 else r * .42) * math.sin(i * math.pi / 5 - math.pi / 2))) for i in range(10)]
    if unlocked:
        pygame.draw.polygon(surface, color, star)
    else:
        pygame.draw.polygon(surface, color, star, 1)
    if index == 4:
        pygame.draw.circle(surface, color, center, int(radius * .84), 1)


def build_header(width, earned, total):
    surface = pygame.Surface((width, 140)).convert()
    surface.fill((15, 23, 38))
    pygame.draw.rect(surface, (116, 92, 52), surface.get_rect(), 1, border_radius=6)
    pygame.draw.line(surface, GOLD, (22, 0), (width - 22, 0), 2)
    title = pygame.font.Font(None, 49)
    detail = pygame.font.Font(None, 23)
    badge(surface, (58, 59), 39, GOLD, 4, True)
    surface.blit(detail.render("DOMINUS STELLARUM / HALL OF HONOUR", True, GOLD), (112, 16))
    surface.blit(title.render("ACHIEVEMENTS", True, IVORY), (110, 39))
    surface.blit(detail.render("Victory is not the only measure of greatness.", True, MUTED), (112, 85))
    progress = detail.render(f"{earned} / {total}  EARNED", True, GOLD)
    surface.blit(progress, progress.get_rect(bottomright=(width - 20, 113)))
    bar = pygame.Rect(20, 122, width - 40, 7)
    pygame.draw.rect(surface, (45, 51, 62), bar, border_radius=3)
    if earned:
        pygame.draw.rect(surface, GOLD, (bar.x, bar.y, round(bar.width * earned / total), bar.height), border_radius=3)
    return surface


def build_cards(width, unlocked, wrap):
    cards, sections = [], {}
    title_font = pygame.font.Font(None, 32)
    detail = pygame.font.Font(None, 24)
    small = pygame.font.Font(None, 20)
    for index, (roman, group, keys) in enumerate(GROUPS):
        header = pygame.Surface((width, 34)).convert()
        header.fill((12, 20, 32))
        header.blit(detail.render(f"{roman}  /  {group}", True, GOLD), (10, 5))
        tally = small.render(f"{sum(k in unlocked for k in keys)} / {len(keys)}", True, MUTED)
        header.blit(tally, tally.get_rect(midright=(width - 10, 15)))
        pygame.draw.line(header, (86, 74, 52), (10, 31), (width - 10, 31))
        sections[len(cards)] = header
        for key in keys:
            name, description = ACHIEVEMENTS[key]
            achieved = key in unlocked
            accent = GOLD if achieved else (112, 136, 164)
            lines = wrap(detail, description, max(80, width - 124))
            height = max(106, 78 + 23 * len(lines))
            card = pygame.Surface((width, height)).convert()
            card.fill((35, 32, 28) if achieved else (22, 32, 48))
            pygame.draw.rect(card, (153, 120, 62) if achieved else (56, 72, 93), card.get_rect(), 1, border_radius=5)
            pygame.draw.rect(card, accent, (0, 5, 4, height - 10), border_radius=2)
            badge(card, (54, height // 2), 32, accent, index, achieved)
            card.blit(title_font.render(name, True, GOLD if achieved else IVORY), (106, 12))
            for i, line in enumerate(lines):
                card.blit(detail.render(line, True, IVORY if achieved else MUTED), (106, 44 + i * 23))
            status = f"EARNED  /  {unlocked[key][:10]}" if achieved else "LOCKED"
            card.blit(small.render(status, True, accent), (106, height - 24))
            cards.append(card)
    return cards, sections
