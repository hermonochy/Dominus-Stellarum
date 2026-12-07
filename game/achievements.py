from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile

from . import config


ACHIEVEMENTS = {
    "against_all_odds": ("Against All Odds", "Win on Brutal after losing territory and being reduced to one system."),
    "hubris": ("Hubris", "Lose at least 90% of your peak territory after controlling at least 90% of the galaxy."),
    "reborn": ("Reborn from the Ashes", "Win after your military falls from above ten ships to ten or fewer."),
    "never_surrender": ("Never Surrender", "Win after an opponent controls more than 95% of all systems."),
    "capital_capture": ("Nowhere Is Safe", "Capture a system containing an enemy capital."),
    "first_victory": ("Dominus Stellarum", "Win a campaign."),
    "hard_victory": ("Trial by Fire", "Win on Hard or Brutal."),
    "brutal_victory": ("Unbreakable", "Win on Brutal."),
    "homeless": ("No Home, No Surrender", "Win after losing every system while your empire survives."),
    "alliance": ("An Unlikely Friendship", "Form an alliance with another empire."),
    "arsenal": ("Spoils of War", "Inherit nuclear missiles from a lost foreign capital."),
    "depot": ("Buried Power", "Claim a nuclear depot during a campaign."),
    "wormhole": ("Beyond the Frontline", "Complete a military fleet crossing through a wormhole."),
    "capital_destroyed": ("Decapitation", "Destroy an enemy flagship in combat or with a nuclear strike."),
    "martyr": ("Martyr", "Your former empire wins after your permanent death."),
    "completionist": ("Completionist", "Unlock every other achievement."),
}


def achievement_path():
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return root / "Dominus Stellarum" / "achievements.json"


class AchievementStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else achievement_path()
        self.unlocked = {}
        self.dirty = False
        self.error = ""
        self.read_failed = False
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("unlocked"), dict):
                raise ValueError("Invalid achievement file")
            self.unlocked = {key: value for key, value in data["unlocked"].items() if isinstance(value, str)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            self.read_failed = True
            self.error = f"Could not read achievements: {exc}"

    def complete_if_ready(self):
        if "completionist" not in self.unlocked and all(key in self.unlocked for key in ACHIEVEMENTS if key != "completionist"):
            return self.unlock("completionist")
        return False

    def unlock(self, key):
        if key not in ACHIEVEMENTS or key in self.unlocked:
            return False
        self.unlocked[key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.dirty = True
        return True

    def flush(self):
        if not self.dirty or self.read_failed:
            return
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                json.dump({"version": 1, "unlocked": self.unlocked}, handle, indent=2, sort_keys=True)
                handle.write("\n")
            temporary.replace(self.path)
            self.dirty = False
            self.error = ""
        except OSError as exc:
            self.error = f"Could not save achievements: {exc}"
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


class CampaignAchievements:
    def __init__(self, galaxy, state=None, legacy=False):
        self.galaxy = galaxy
        self.player = config.PLAYER_ID
        self.difficulty = config.WORMHOLE_DIFFICULTY
        self.store = None
        self.counts = {}
        for system in galaxy.systems:
            if system.owner_id is not None:
                self.counts[system.owner_id] = self.counts.get(system.owner_id, 0) + 1
        self.total = len(galaxy.systems)
        self.peak_territory = self.counts.get(self.player, 0)
        ships = sum(system.ships for system in galaxy.systems if system.owner_id == self.player)
        ships += sum(fleet.ships for fleet in galaxy.fleets if fleet.owner_id == self.player and not fleet.is_missile)
        ships += galaxy.empires[self.player].escorts
        self.had_military = ships > config.ACHIEVEMENT_LOW_SHIPS
        self.low_military = False
        self.one_system = False
        self.homeless = False
        self.dominant_enemy = any(owner != self.player and count > self.total * config.ACHIEVEMENT_ENEMY_SHARE for owner, count in self.counts.items())
        self.ended = len(galaxy._active_empire_indices) < 2 or (legacy and galaxy.winner() is not None)
        if state:
            self.peak_territory = max(self.peak_territory, int(state.get("peak_territory", 0)))
            for name in ("had_military", "low_military", "one_system", "homeless", "dominant_enemy", "ended"):
                setattr(self, name, getattr(self, name) or bool(state.get(name, False)))
            self.difficulty = state.get("difficulty", self.difficulty)
            if galaxy.player_succession_complete and galaxy.empires[self.player].alive and galaxy.winner() is None:
                self.ended = False
        self.track_military = not self.ended and not self.low_military and not galaxy.player_succession_complete

    def attach(self, store):
        self.store = store
        self.track_military = self.track_military and "reborn" not in store.unlocked

    def snapshot(self):
        return {name: getattr(self, name) for name in ("difficulty", "peak_territory", "had_military", "low_military", "one_system", "homeless", "dominant_enemy", "ended")}

    def award(self, key):
        if self.ended or (self.galaxy.player_succession_complete and key != "martyr") or self.store is None:
            return
        if self.store.unlock(key):
            self.galaxy.pending_messages.append(f"Achievement unlocked: {ACHIEVEMENTS[key][0]}!")
            if self.store.complete_if_ready():
                self.galaxy.pending_messages.append(f"Achievement unlocked: {ACHIEVEMENTS['completionist'][0]}!")

    def territory_changed(self, attacker, victim, count):
        if self.ended or self.galaxy.player_succession_complete:
            return
        if victim is not None:
            self.counts[victim] = max(0, self.counts.get(victim, 0) - count)
        if attacker is not None:
            self.counts[attacker] = self.counts.get(attacker, 0) + count
            if attacker != self.player and self.counts[attacker] > self.total * config.ACHIEVEMENT_ENEMY_SHARE:
                self.dominant_enemy = True
        if self.player not in (attacker, victim):
            return
        current = self.counts.get(self.player, 0)
        self.peak_territory = max(self.peak_territory, current)
        if victim == self.player:
            if current == 1 and self.peak_territory > 1:
                self.one_system = True
            if current == 0 and self.peak_territory > 0:
                self.homeless = True
            if (self.peak_territory >= self.total * config.ACHIEVEMENT_HUBRIS_SHARE
                    and current <= self.peak_territory * (1.0 - config.ACHIEVEMENT_HUBRIS_LOSS) + 1e-9):
                self.award("hubris")

    def observe_military(self, ships):
        if ships > config.ACHIEVEMENT_LOW_SHIPS:
            self.had_military = True
        elif self.had_military:
            self.low_military = True
            self.track_military = False

    def finish_step(self, owners):
        if self.ended:
            return
        if self.player not in owners:
            self.ended = True
        elif self.galaxy.player_succession_complete:
            self.track_military = False
            if len(owners) == 1:
                self.award("martyr")
                self.ended = True
        elif len(owners) == 1 and self.galaxy.empires[self.player].command_lockout <= 0.0:
            self.award("first_victory")
            if self.difficulty in ("Hard", "Brutal"):
                self.award("hard_victory")
            if self.difficulty == "Brutal":
                self.award("brutal_victory")
                if self.one_system:
                    self.award("against_all_odds")
            if self.low_military:
                self.award("reborn")
            if self.dominant_enemy:
                self.award("never_surrender")
            if self.homeless:
                self.award("homeless")
            self.ended = True
        if self.ended:
            self.track_military = False
