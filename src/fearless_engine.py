"""Official Bo3/Bo5 Fearless Draft state machine and Pool-Squeeze recommender."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any


# Standard 20-step competitive LoL draft sequence (per game).
DRAFT_SEQUENCE: tuple[tuple[str, str, str], ...] = (
    # Phase 1 Bans (6)
    ("B1", "blue", "ban"),
    ("B2", "red", "ban"),
    ("B3", "blue", "ban"),
    ("B4", "red", "ban"),
    ("B5", "blue", "ban"),
    ("B6", "red", "ban"),
    # Phase 1 Picks (6)
    ("P1", "blue", "pick"),
    ("P2", "red", "pick"),
    ("P3", "red", "pick"),
    ("P4", "blue", "pick"),
    ("P5", "blue", "pick"),
    ("P6", "red", "pick"),
    # Phase 2 Bans (4)
    ("B7", "red", "ban"),
    ("B8", "blue", "ban"),
    ("B9", "red", "ban"),
    ("B10", "blue", "ban"),
    # Phase 2 Picks (4)
    ("P7", "red", "pick"),
    ("P8", "blue", "pick"),
    ("P9", "blue", "pick"),
    ("P10", "red", "pick"),
)


@dataclass(frozen=True)
class ChampionMeta:
    name: str
    roles: tuple[str, ...]
    damage_type: str  # "AD", "AP", "Mixed"
    tags: tuple[str, ...]  # e.g., ("frontline", "engage", "poke", "scaling")
    base_power: float
    counters: tuple[str, ...] = ()
    synergies: tuple[str, ...] = ()


# Clean-room competitive champion catalog (roles, damage profiles, tags, interactions).
CHAMPION_CATALOG: dict[str, ChampionMeta] = {
    "K'Sante": ChampionMeta("K'Sante", ("top",), "AD", ("frontline", "skirmish"), 8.6, counters=("Rumble", "Gnar"), synergies=("Orianna", "Kai'Sa")),
    "Rumble": ChampionMeta("Rumble", ("top", "mid"), "AP", ("teamfight", "aoe"), 8.8, counters=("Ornn", "Aatrox"), synergies=("Jarvan IV", "Sejuani", "Varus")),
    "Ambessa": ChampionMeta("Ambessa", ("top", "mid"), "AD", ("dive", "skirmish"), 8.9, counters=("Gnar", "K'Sante"), synergies=("Orianna", "Rell")),
    "Aatrox": ChampionMeta("Aatrox", ("top",), "AD", ("frontline", "teamfight"), 8.4, counters=("K'Sante",), synergies=("Sejuani", "Orianna")),
    "Gnar": ChampionMeta("Gnar", ("top",), "AD", ("frontline", "engage"), 8.5, counters=("Ornn", "Renekton"), synergies=("Azir", "Neeko")),
    "Renekton": ChampionMeta("Renekton", ("top",), "AD", ("frontline", "skirmish"), 8.1, counters=("Ambessa",), synergies=("Sejuani", "Taliyah")),
    "Jax": ChampionMeta("Jax", ("top", "jungle"), "Mixed", ("split", "dive"), 8.4, counters=("Aatrox",), synergies=("Orianna", "Rakan")),
    "Ornn": ChampionMeta("Ornn", ("top",), "Mixed", ("frontline", "engage", "scaling"), 8.2, counters=(), synergies=("Azir", "Jhin", "Hwei")),
    "Camille": ChampionMeta("Camille", ("top",), "AD", ("dive", "pick"), 8.0, counters=("Gnar",), synergies=("Galio", "Taliyah")),
    "Poppy": ChampionMeta("Poppy", ("jungle", "support", "top"), "AD", ("frontline", "disengage"), 8.7, counters=("Vi", "Wukong", "Ambessa", "Rell"), synergies=("Azir", "Varus")),
    "Skarner": ChampionMeta("Skarner", ("jungle", "top"), "Mixed", ("frontline", "engage"), 8.9, counters=("Viego",), synergies=("Orianna", "Caitlyn", "Hwei")),
    "Vi": ChampionMeta("Vi", ("jungle",), "AD", ("dive", "engage"), 8.6, counters=("Azir", "Kai'Sa"), synergies=("Ahri", "Taliyah", "Kai'Sa")),
    "Sejuani": ChampionMeta("Sejuani", ("jungle",), "AP", ("frontline", "engage"), 8.3, counters=(), synergies=("Yone", "Renekton", "Jax", "Aatrox")),
    "Maokai": ChampionMeta("Maokai", ("jungle", "support"), "AP", ("frontline", "engage", "vision"), 8.5, counters=("Skarner",), synergies=("Varus", "Jhin", "Jayce")),
    "Wukong": ChampionMeta("Wukong", ("jungle", "top"), "AD", ("dive", "teamfight"), 8.2, counters=("Vi",), synergies=("Orianna", "Rell")),
    "Xin Zhao": ChampionMeta("Xin Zhao", ("jungle",), "AD", ("skirmish", "frontline"), 8.3, counters=("Lillia",), synergies=("Orianna", "Ahri")),
    "Viego": ChampionMeta("Viego", ("jungle",), "AD", ("skirmish", "reset"), 8.4, counters=(), synergies=("Leona", "Taliyah")),
    "Nocturne": ChampionMeta("Nocturne", ("jungle",), "AD", ("dive", "pick"), 8.1, counters=("Hwei", "Caitlyn"), synergies=("Orianna", "Neeko")),
    "Lillia": ChampionMeta("Lillia", ("jungle",), "AP", ("aoe", "scaling"), 8.0, counters=("Skarner", "Ornn"), synergies=("Yone", "Rell")),
    "Azir": ChampionMeta("Azir", ("mid",), "AP", ("scaling", "engage", "dps"), 9.0, counters=("Corki",), synergies=("Gnar", "Skarner", "Rell")),
    "Orianna": ChampionMeta("Orianna", ("mid",), "AP", ("teamfight", "control"), 8.7, counters=("Azir",), synergies=("Vi", "Wukong", "Nocturne", "Ambessa")),
    "Taliyah": ChampionMeta("Taliyah", ("mid", "jungle"), "AP", ("control", "roam"), 8.6, counters=("Sylas", "Vi"), synergies=("Renekton", "Vi", "Camille")),
    "Yone": ChampionMeta("Yone", ("mid", "top"), "Mixed", ("dive", "skirmish", "scaling"), 8.7, counters=("Hwei", "Syndra"), synergies=("Sejuani", "Rell", "Lillia")),
    "Aurora": ChampionMeta("Aurora", ("mid", "top"), "AP", ("teamfight", "dive"), 8.8, counters=("Orianna",), synergies=("Skarner", "Jarvan IV")),
    "Sylas": ChampionMeta("Sylas", ("mid", "top"), "AP", ("skirmish", "dive"), 8.3, counters=("Ornn", "Alistar", "Leona"), synergies=("Sejuani", "Vi")),
    "Ahri": ChampionMeta("Ahri", ("mid",), "AP", ("pick", "roam"), 8.4, counters=("Taliyah",), synergies=("Vi", "Xin Zhao")),
    "Corki": ChampionMeta("Corki", ("mid", "bot"), "AD", ("poke", "scaling"), 8.5, counters=(), synergies=("Maokai", "Sejuani")),
    "Neeko": ChampionMeta("Neeko", ("mid", "support"), "AP", ("engage", "teamfight"), 8.3, counters=("Leona",), synergies=("Nocturne", "Kalista")),
    "Hwei": ChampionMeta("Hwei", ("mid", "bot"), "AP", ("poke", "control"), 8.2, counters=("Syndra",), synergies=("Skarner", "Jhin")),
    "Syndra": ChampionMeta("Syndra", ("mid",), "AP", ("pick", "control"), 8.2, counters=("Orianna",), synergies=("Sejuani", "Nautilus")),
    "Varus": ChampionMeta("Varus", ("bot",), "Mixed", ("poke", "engage"), 8.9, counters=("Kalista",), synergies=("Rell", "Poppy", "Maokai")),
    "Kalista": ChampionMeta("Kalista", ("bot",), "AD", ("lane", "skirmish"), 8.7, counters=("Jhin",), synergies=("Renata Glasc", "Neeko", "Alistar")),
    "Kai'Sa": ChampionMeta("Kai'Sa", ("bot",), "Mixed", ("dive", "scaling"), 8.8, counters=(), synergies=("Nautilus", "Rell", "Vi")),
    "Ashe": ChampionMeta("Ashe", ("bot", "support"), "AD", ("engage", "utility"), 8.6, counters=("Kai'Sa",), synergies=("Braum", "Poppy")),
    "Ezreal": ChampionMeta("Ezreal", ("bot",), "Mixed", ("poke", "safe"), 8.5, counters=("Nautilus", "Leona"), synergies=("Karma", "Leona")),
    "Jhin": ChampionMeta("Jhin", ("bot",), "AD", ("pick", "utility"), 8.4, counters=(), synergies=("Hwei", "Leona", "Maokai")),
    "Xayah": ChampionMeta("Xayah", ("bot",), "AD", ("scaling", "disengage"), 8.3, counters=("Vi", "Nocturne"), synergies=("Rakan",)),
    "Lucian": ChampionMeta("Lucian", ("bot", "mid"), "AD", ("lane", "skirmish"), 8.2, counters=(), synergies=("Nami", "Braum")),
    "Caitlyn": ChampionMeta("Caitlyn", ("bot",), "AD", ("poke", "siege"), 8.1, counters=("Kai'Sa",), synergies=("Lux", "Skarner")),
    "Ziggs": ChampionMeta("Ziggs", ("bot", "mid"), "AP", ("siege", "poke"), 7.9, counters=("Caitlyn",), synergies=("Sejuani", "Leona")),
    "Rell": ChampionMeta("Rell", ("support", "jungle"), "AP", ("frontline", "engage"), 8.9, counters=("Leona",), synergies=("Azir", "Kai'Sa", "Yone", "Rumble")),
    "Nautilus": ChampionMeta("Nautilus", ("support",), "AP", ("frontline", "pick", "engage"), 8.6, counters=(), synergies=("Kai'Sa", "Varus")),
    "Leona": ChampionMeta("Leona", ("support",), "AP", ("frontline", "engage"), 8.5, counters=("Ezreal",), synergies=("Jhin", "Hwei")),
    "Alistar": ChampionMeta("Alistar", ("support",), "AP", ("frontline", "engage"), 8.4, counters=("Rell", "Nautilus"), synergies=("Kalista", "Orianna")),
    "Braum": ChampionMeta("Braum", ("support",), "AP", ("frontline", "disengage"), 8.4, counters=("Nautilus", "Ornn"), synergies=("Ashe", "Lucian")),
    "Renata Glasc": ChampionMeta("Renata Glasc", ("support",), "AP", ("disengage", "teamfight"), 8.5, counters=("Alistar", "Leona", "Rell"), synergies=("Kalista", "Varus")),
    "Rakan": ChampionMeta("Rakan", ("support",), "AP", ("engage", "roam"), 8.3, counters=(), synergies=("Xayah", "Jax")),
    "Karma": ChampionMeta("Karma", ("support", "mid"), "AP", ("poke", "lane"), 8.1, counters=(), synergies=("Ezreal", "Caitlyn")),
    "Nami": ChampionMeta("Nami", ("support",), "AP", ("lane", "disengage"), 8.0, counters=(), synergies=("Lucian",)),
    "Milio": ChampionMeta("Milio", ("support",), "AP", ("disengage", "scaling"), 7.9, counters=("Leona", "Nautilus"), synergies=("Jhin", "Ashe")),
    "Lux": ChampionMeta("Lux", ("support", "mid"), "AP", ("poke", "siege"), 7.8, counters=(), synergies=("Caitlyn",)),
    "Galio": ChampionMeta("Galio", ("mid", "support"), "AP", ("frontline", "engage"), 8.2, counters=("Rumble", "Aurora"), synergies=("Camille", "Vi")),
    "Jarvan IV": ChampionMeta("Jarvan IV", ("jungle",), "AD", ("engage", "frontline"), 8.1, counters=(), synergies=("Rumble", "Aurora", "Orianna")),
    "Jayce": ChampionMeta("Jayce", ("top", "mid"), "AD", ("poke", "skirmish"), 8.3, counters=("K'Sante",), synergies=("Maokai", "Sejuani")),
    "Tristana": ChampionMeta("Tristana", ("mid", "bot"), "AD", ("siege", "skirmish"), 8.2, counters=("Azir",), synergies=("Rell", "Leona")),
    "Viktor": ChampionMeta("Viktor", ("mid",), "AP", ("control", "scaling", "teamfight"), 8.5, counters=("Orianna",), synergies=("Sejuani", "Jarvan IV")),
    "Mel": ChampionMeta("Mel", ("mid", "support"), "AP", ("poke", "control"), 8.4, counters=("Syndra",), synergies=("Vi", "Rell")),
    "Smolder": ChampionMeta("Smolder", ("bot", "mid"), "Mixed", ("scaling", "poke"), 8.3, counters=("Caitlyn",), synergies=("Maokai", "Braum")),
    "Zeri": ChampionMeta("Zeri", ("bot",), "AD", ("scaling", "teamfight"), 8.4, counters=("Lucian",), synergies=("Rakan", "Yuumi", "Rell")),
    "Sivir": ChampionMeta("Sivir", ("bot",), "AD", ("teamfight", "scaling"), 8.2, counters=("Kai'Sa",), synergies=("Nautilus", "Karma")),
    "Miss Fortune": ChampionMeta("Miss Fortune", ("bot",), "AD", ("teamfight", "lane"), 8.3, counters=("Kalista",), synergies=("Leona", "Rell", "Amumu")),
    "Gragas": ChampionMeta("Gragas", ("top", "jungle", "mid"), "AP", ("frontline", "disengage"), 8.4, counters=("Jax", "Camille"), synergies=("Yasuo", "Kai'Sa")),
    "Kennen": ChampionMeta("Kennen", ("top",), "AP", ("teamfight", "engage"), 8.2, counters=("Gnar",), synergies=("Sejuani", "Jarvan IV")),
    "Lee Sin": ChampionMeta("Lee Sin", ("jungle",), "AD", ("skirmish", "pick"), 8.5, counters=("Lillia",), synergies=("Orianna", "Syndra")),
    "Elise": ChampionMeta("Elise", ("jungle", "support"), "AP", ("dive", "pick"), 8.1, counters=("Nocturne",), synergies=("Renekton", "Jayce")),
    "Pantheon": ChampionMeta("Pantheon", ("top", "jungle", "support"), "AD", ("pick", "roam"), 8.3, counters=("Azir",), synergies=("Taliyah", "Kai'Sa")),
    "Thresh": ChampionMeta("Thresh", ("support",), "AP", ("pick", "disengage"), 8.4, counters=("Leona", "Nautilus"), synergies=("Aphelios", "Kalista", "Jhin")),
    "Bard": ChampionMeta("Bard", ("support",), "AP", ("roam", "engage"), 8.2, counters=("Braum",), synergies=("Caitlyn", "Ezreal")),
    "Amumu": ChampionMeta("Amumu", ("jungle", "support"), "AP", ("frontline", "engage", "aoe"), 8.1, counters=("Viego",), synergies=("Miss Fortune", "Orianna", "Rumble")),
    "Yasuo": ChampionMeta("Yasuo", ("mid", "top"), "AD", ("skirmish", "dive", "scaling"), 8.2, counters=("Hwei", "Syndra"), synergies=("Gragas", "Sejuani", "Alistar", "Rell")),
    "Aphelios": ChampionMeta("Aphelios", ("bot",), "AD", ("scaling", "teamfight"), 8.4, counters=("Jhin",), synergies=("Thresh", "Braum", "Renata Glasc")),
    "Yuumi": ChampionMeta("Yuumi", ("support",), "AP", ("scaling", "utility"), 7.7, counters=(), synergies=("Zeri", "Lucian", "Ezreal")),
}


@dataclass
class DraftError(ValueError):
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


@dataclass
class FearlessSeriesState:
    """Authoritative Bo3/Bo5 Fearless Draft state across Games 1..N."""

    best_of: int = 5
    blue_team: str = "Vanguard Five"
    red_team: str = "Apex Horizon"
    blue_team_id: str = "c9-vanguard"
    red_team_id: str = "apex-horizon"
    current_game: int = 1
    series_locked_picks: list[str] = field(default_factory=list)
    completed_games: list[dict[str, Any]] = field(default_factory=list)
    current_bans: dict[str, list[str]] = field(default_factory=lambda: {"blue": [], "red": []})
    current_picks: dict[str, list[str]] = field(default_factory=lambda: {"blue": [], "red": []})
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def max_games(self) -> int:
        return 3 if self.best_of == 3 else 5

    @property
    def series_score(self) -> dict[str, int]:
        """Count completed map wins by team_id (or fallback side if unscored)."""
        blue_wins = 0
        red_wins = 0
        for g in self.completed_games:
            winner_id = g.get("winner_team_id")
            if winner_id == self.blue_team_id:
                blue_wins += 1
            elif winner_id == self.red_team_id:
                red_wins += 1
            elif winner_id is None:
                ws = g.get("winner_side")
                if ws == "blue":
                    blue_wins += 1
                elif ws == "red":
                    red_wins += 1
        return {"blue": blue_wins, "red": red_wins}

    @property
    def step_index(self) -> int:
        return len(self.history)

    @property
    def is_game_draft_complete(self) -> bool:
        return self.step_index >= len(DRAFT_SEQUENCE)

    @property
    def current_turn(self) -> tuple[str, str, str] | None:
        if self.is_game_draft_complete:
            return None
        return DRAFT_SEQUENCE[self.step_index]

    def unavailable_champions(self) -> set[str]:
        """Champions locked by Fearless Draft (prior games) OR already banned/picked in this game."""
        return (
            set(self.series_locked_picks)
            | set(self.current_bans["blue"])
            | set(self.current_bans["red"])
            | set(self.current_picks["blue"])
            | set(self.current_picks["red"])
        )

    def available_champions(self) -> list[str]:
        blocked = self.unavailable_champions()
        return [c for c in CHAMPION_CATALOG if c not in blocked]

    def apply_action(self, side: str, action_type: str, champion: str) -> dict[str, Any]:
        """Apply one ban or pick step following strict Fearless Draft & turn-order rules."""
        turn = self.current_turn
        if turn is None:
            raise DraftError("draft_complete", f"Game {self.current_game} draft already has all 20 actions.")
        slot, expected_side, expected_action = turn
        if side != expected_side:
            raise DraftError("wrong_side", f"Step {slot} belongs to {expected_side}, got {side}.")
        if action_type != expected_action:
            raise DraftError("wrong_action", f"Step {slot} requires {expected_action}, got {action_type}.")
        if champion not in CHAMPION_CATALOG:
            raise DraftError("unknown_champion", f"Unknown champion: {champion}")
        if champion in self.series_locked_picks:
            raise DraftError(
                "fearless_locked",
                f"{champion} is permanently locked by Fearless Draft from an earlier game in this series.",
            )
        if champion in self.current_bans["blue"] or champion in self.current_bans["red"]:
            raise DraftError("already_banned", f"{champion} is already banned in Game {self.current_game}.")
        if champion in self.current_picks["blue"] or champion in self.current_picks["red"]:
            raise DraftError("already_picked", f"{champion} is already picked in Game {self.current_game}.")

        if action_type == "ban":
            self.current_bans[side].append(champion)
        else:
            self.current_picks[side].append(champion)

        entry = {
            "game": self.current_game,
            "slot": slot,
            "side": side,
            "action": action_type,
            "champion": champion,
        }
        self.history.append(entry)
        return entry

    def undo_last_action(self) -> dict[str, Any]:
        """Revert the most recent ban or pick in the active game."""
        if not self.history:
            raise DraftError("nothing_to_undo", f"Game {self.current_game} has no actions to undo.")
        last = self.history.pop()
        bucket = self.current_bans if last["action"] == "ban" else self.current_picks
        side_list = bucket[last["side"]]
        if side_list and side_list[-1] == last["champion"]:
            side_list.pop()
        elif last["champion"] in side_list:
            side_list.remove(last["champion"])
        return last

    def seed_series_locks(
        self,
        champions: list[str],
        current_game: int | None = None,
    ) -> list[str]:
        """Seed prior-game Fearless lockouts (e.g., tuning into Map 3/4/5 mid-series)."""
        if not isinstance(champions, list) or not all(isinstance(c, str) for c in champions):
            raise DraftError("invalid_champions", "Field 'champions' must be a list of champion names.")
        if current_game is not None:
            if isinstance(current_game, bool) or not isinstance(current_game, int):
                raise DraftError("invalid_game", "Field 'current_game' must be an integer.")
            if current_game < 1 or current_game > self.max_games:
                raise DraftError(
                    "invalid_game",
                    f"current_game must be between 1 and {self.max_games} for Bo{self.best_of}.",
                )
            if self.step_index > 0 and current_game != self.current_game:
                raise DraftError(
                    "cannot_change_game_mid_draft",
                    "Cannot change current_game mid-draft; reset or undo current game steps first.",
                )

        active = (
            set(self.current_bans["blue"])
            | set(self.current_bans["red"])
            | set(self.current_picks["blue"])
            | set(self.current_picks["red"])
        )
        added: list[str] = []
        for champ in champions:
            if champ not in CHAMPION_CATALOG:
                raise DraftError("unknown_champion", f"Unknown champion: {champ}")
            if champ in active:
                raise DraftError(
                    "already_in_current_game",
                    f"{champ} is already banned or picked in Game {self.current_game}.",
                )
        for champ in champions:
            if champ not in self.series_locked_picks and champ not in added:
                self.series_locked_picks.append(champ)
                added.append(champ)
        if current_game is not None:
            self.current_game = current_game
        return added

    def swap_sides(self) -> dict[str, str]:
        """Swap Blue and Red side assignments at the start of a game before any ban/pick."""
        if self.step_index > 0:
            raise DraftError(
                "cannot_swap_mid_draft",
                f"Cannot swap sides after {self.step_index} actions in Game {self.current_game}; undo or reset first.",
            )
        self.blue_team, self.red_team = self.red_team, self.blue_team
        self.blue_team_id, self.red_team_id = self.red_team_id, self.blue_team_id
        return {
            "blue_team": self.blue_team,
            "red_team": self.red_team,
            "blue_team_id": self.blue_team_id,
            "red_team_id": self.red_team_id,
        }

    def advance_game(self, winner_side: str | None = None) -> int:
        """Finalize current game (locking its 10 picks series-wide; resetting bans) and start next game."""
        if not self.is_game_draft_complete:
            raise DraftError(
                "draft_incomplete",
                f"Cannot advance to Game {self.current_game + 1}: only {self.step_index}/20 steps completed.",
            )
        if winner_side not in (None, "blue", "red"):
            raise DraftError("invalid_winner", f"winner_side must be 'blue', 'red', or null; got {winner_side!r}.")
        if self.current_game >= self.max_games:
            raise DraftError("series_finished", f"Bo{self.best_of} series already reached Game {self.max_games}.")

        winner_team_id = None
        if winner_side == "blue":
            winner_team_id = self.blue_team_id
        elif winner_side == "red":
            winner_team_id = self.red_team_id

        all_game_picks = self.current_picks["blue"] + self.current_picks["red"]
        self.completed_games.append(
            {
                "game": self.current_game,
                "blue_team": self.blue_team,
                "red_team": self.red_team,
                "blue_team_id": self.blue_team_id,
                "red_team_id": self.red_team_id,
                "winner_side": winner_side,
                "winner_team_id": winner_team_id,
                "blue_bans": list(self.current_bans["blue"]),
                "red_bans": list(self.current_bans["red"]),
                "blue_picks": list(self.current_picks["blue"]),
                "red_picks": list(self.current_picks["red"]),
            }
        )
        for champ in all_game_picks:
            if champ not in self.series_locked_picks:
                self.series_locked_picks.append(champ)

        self.current_game += 1
        self.current_bans = {"blue": [], "red": []}
        self.current_picks = {"blue": [], "red": []}
        self.history = []
        return self.current_game

    def to_dict(self) -> dict[str, Any]:
        turn = self.current_turn
        return {
            "best_of": self.best_of,
            "max_games": self.max_games,
            "current_game": self.current_game,
            "blue_team": self.blue_team,
            "red_team": self.red_team,
            "blue_team_id": self.blue_team_id,
            "red_team_id": self.red_team_id,
            "series_score": self.series_score,
            "step_index": self.step_index,
            "current_turn": (
                {"slot": turn[0], "side": turn[1], "action": turn[2]} if turn else None
            ),
            "is_game_draft_complete": self.is_game_draft_complete,
            "series_locked_picks": list(self.series_locked_picks),
            "locked_count": len(self.series_locked_picks),
            "current_bans": {k: list(v) for k, v in self.current_bans.items()},
            "current_picks": {k: list(v) for k, v in self.current_picks.items()},
            "completed_games": list(self.completed_games),
            "history": list(self.history),
            "available_count": len(self.available_champions()),
        }

    @classmethod
    def from_grid_snapshot(cls, snapshot: dict[str, Any]) -> "FearlessSeriesState":
        """Hydrate an authoritative FearlessSeriesState from a GridScoutingStore series snapshot."""
        best_of = 3 if int(snapshot.get("best_of") or 5) == 3 else 5
        max_games = 3 if best_of == 3 else 5
        completed_games: list[dict[str, Any]] = []
        locked_picks: list[str] = []
        seen_locked: set[str] = set()

        for g in snapshot.get("completed_games") or []:
            b_picks = [c for c in (g.get("blue_picks") or []) if c in CHAMPION_CATALOG]
            r_picks = [c for c in (g.get("red_picks") or []) if c in CHAMPION_CATALOG]
            b_bans = [c for c in (g.get("blue_bans") or []) if c in CHAMPION_CATALOG]
            r_bans = [c for c in (g.get("red_bans") or []) if c in CHAMPION_CATALOG]
            completed_games.append(
                {
                    "game": int(g.get("game") or (len(completed_games) + 1)),
                    "blue_team": str(g.get("blue_team") or snapshot.get("blue_team") or "Blue Team"),
                    "red_team": str(g.get("red_team") or snapshot.get("red_team") or "Red Team"),
                    "blue_team_id": str(g.get("blue_team_id") or snapshot.get("blue_team_id") or "team-blue"),
                    "red_team_id": str(g.get("red_team_id") or snapshot.get("red_team_id") or "team-red"),
                    "winner_side": g.get("winner_side"),
                    "winner_team_id": g.get("winner_team_id"),
                    "blue_bans": b_bans,
                    "red_bans": r_bans,
                    "blue_picks": b_picks,
                    "red_picks": r_picks,
                }
            )
            for champ in b_picks + r_picks:
                if champ not in seen_locked:
                    seen_locked.add(champ)
                    locked_picks.append(champ)

        current_game = max(1, min(max_games, int(snapshot.get("current_game") or 1)))
        state = cls(
            best_of=best_of,
            blue_team=str(snapshot.get("blue_team") or "Blue Team"),
            red_team=str(snapshot.get("red_team") or "Red Team"),
            blue_team_id=str(snapshot.get("blue_team_id") or "team-blue"),
            red_team_id=str(snapshot.get("red_team_id") or "team-red"),
            current_game=current_game,
            series_locked_picks=locked_picks,
            completed_games=completed_games,
        )

        if not snapshot.get("is_series_complete"):
            for act in snapshot.get("active_actions") or []:
                champ = str(act.get("champion") or "")
                if champ not in CHAMPION_CATALOG:
                    continue
                state.apply_action(str(act.get("side") or ""), str(act.get("action") or ""), champ)

        return state


ROLES_ORDER: tuple[str, ...] = ("top", "jungle", "mid", "bot", "support")


def solve_role_coverage(picks: list[str]) -> dict[str, Any]:
    """Assign picked champions to distinct LoL roles using exact backtracking."""
    valid_picks = [c for c in picks if c in CHAMPION_CATALOG]
    # Order champions with fewer role options first to prune quickly and keep primary-role affinity.
    indexed = sorted(
        enumerate(valid_picks),
        key=lambda item: (len(CHAMPION_CATALOG[item[1]].roles), item[0]),
    )
    best_assigned: dict[str, str] = {}
    best_score = (-1, -1)  # (assigned_count, primary_role_hits)

    def backtrack(pos: int, used_roles: set[str], current: dict[str, str], primary_hits: int) -> None:
        nonlocal best_assigned, best_score
        remaining_champs = len(indexed) - pos
        if len(current) + remaining_champs < best_score[0]:
            return
        if pos == len(indexed):
            score = (len(current), primary_hits)
            if score > best_score:
                best_score = score
                best_assigned = dict(current)
            return
        _, champ = indexed[pos]
        roles = CHAMPION_CATALOG[champ].roles
        placed = False
        for r_idx, role in enumerate(roles):
            if role not in used_roles:
                used_roles.add(role)
                current[role] = champ
                backtrack(pos + 1, used_roles, current, primary_hits + (1 if r_idx == 0 else 0))
                del current[role]
                used_roles.remove(role)
                placed = True
        if not placed or len(roles) > 1:
            backtrack(pos + 1, used_roles, current, primary_hits)

    backtrack(0, set(), {}, 0)
    assigned_champs = set(best_assigned.values())
    unassigned = [c for c in valid_picks if c not in assigned_champs]
    open_roles = [r for r in ROLES_ORDER if r not in best_assigned]
    return {
        "assigned": {r: best_assigned[r] for r in ROLES_ORDER if r in best_assigned},
        "open_roles": open_roles,
        "unassigned": unassigned,
    }


def analyze_comp_profile(picks: list[str]) -> dict[str, Any]:
    """Summarize damage split, role coverage, frontline/engage/scaling tags, and comp gaps."""
    ap = 0
    ad = 0
    mixed = 0
    tags: dict[str, int] = {}
    for champ in picks:
        meta = CHAMPION_CATALOG.get(champ)
        if meta is None:
            continue
        if meta.damage_type == "AP":
            ap += 1
        elif meta.damage_type == "AD":
            ad += 1
        else:
            mixed += 1
        for tag in meta.tags:
            tags[tag] = tags.get(tag, 0) + 1

    coverage = solve_role_coverage(picks)
    warnings: list[str] = []
    if coverage["unassigned"]:
        warnings.append(f"Role clash for {', '.join(coverage['unassigned'])}")
    if len(picks) >= 3 and tags.get("frontline", 0) == 0:
        warnings.append("No primary frontline locked yet")
    if len(picks) >= 3 and tags.get("engage", 0) == 0:
        warnings.append("Low hard-engage initiation")
    if ap >= 3 and ad == 0 and mixed == 0:
        warnings.append(f"Heavy AP skew ({ap} AP, 0 AD)")
    elif ad >= 3 and ap == 0 and mixed == 0:
        warnings.append(f"Heavy AD skew ({ad} AD, 0 AP)")

    return {
        "count": len(picks),
        "damage": {"AP": ap, "AD": ad, "Mixed": mixed},
        "frontline": tags.get("frontline", 0),
        "engage": tags.get("engage", 0),
        "disengage": tags.get("disengage", 0),
        "scaling": tags.get("scaling", 0),
        "poke": tags.get("poke", 0),
        "locked_roles": list(coverage["assigned"].keys()),
        "role_assignments": coverage["assigned"],
        "open_roles": coverage["open_roles"],
        "warnings": warnings,
    }


def build_role_depth_summary(
    opponent_pool: dict[str, list[dict[str, Any]]],
    unavailable: set[str],
) -> list[dict[str, Any]]:
    """Summarize opponent remaining vs locked comfort picks across all five roles."""
    summary: list[dict[str, Any]] = []
    for role in ROLES_ORDER:
        entries = opponent_pool.get(role, [])
        remaining = [e for e in entries if e["champion"] not in unavailable]
        locked = [e for e in entries if e["champion"] in unavailable]
        status = "healthy"
        if entries and len(remaining) <= 1:
            status = "critical"
        elif entries and len(remaining) <= 2:
            status = "warning"
        summary.append(
            {
                "role": role,
                "total_comfort": len(entries),
                "remaining_count": len(remaining),
                "locked_count": len(locked),
                "remaining_champions": remaining,
                "status": status,
            }
        )
    return summary


def evaluate_draft_matchup(blue_picks: list[str], red_picks: list[str]) -> dict[str, Any]:
    """Compute deterministic Blue vs Red draft edge telemetry from live picks."""
    def _side_score(ally: list[str], enemy: list[str]) -> tuple[float, dict[str, float]]:
        if not ally:
            return 0.0, {"base": 0.0, "synergy": 0.0, "counter": 0.0, "structure": 0.0}
        base = sum(CHAMPION_CATALOG[c].base_power for c in ally if c in CHAMPION_CATALOG) / len(ally)
        synergy_hits = 0
        for i, c1 in enumerate(ally):
            m1 = CHAMPION_CATALOG.get(c1)
            if not m1:
                continue
            for c2 in ally[i + 1 :]:
                m2 = CHAMPION_CATALOG.get(c2)
                if m2 and (c2 in m1.synergies or c1 in m2.synergies):
                    synergy_hits += 1
        counter_hits = 0
        for c1 in ally:
            m1 = CHAMPION_CATALOG.get(c1)
            if not m1:
                continue
            for e in enemy:
                if e in m1.counters:
                    counter_hits += 1
        prof = analyze_comp_profile(ally)
        structure = 0.0
        if len(ally) >= 2:
            if prof["frontline"] > 0:
                structure += 0.35
            if prof["engage"] > 0:
                structure += 0.30
            dmg = prof["damage"]
            if (dmg["AP"] > 0 and (dmg["AD"] > 0 or dmg["Mixed"] > 0)):
                structure += 0.30
        if any("Role clash" in w for w in prof["warnings"]):
            structure -= 0.90
        total = base + synergy_hits * 0.45 + counter_hits * 0.55 + structure
        return total, {
            "base": round(base, 2),
            "synergy": round(synergy_hits * 0.45, 2),
            "counter": round(counter_hits * 0.55, 2),
            "structure": round(structure, 2),
        }

    b_score, b_parts = _side_score(blue_picks, red_picks)
    r_score, r_parts = _side_score(red_picks, blue_picks)
    diff = b_score - r_score
    blue_prob = round(100.0 / (1.0 + math.exp(-0.65 * diff)), 1)
    red_prob = round(100.0 - blue_prob, 1)
    if abs(blue_prob - 50.0) < 2.0:
        edge_label = "Even draft state"
    elif blue_prob > 50.0:
        edge_label = f"Blue favored (+{round(blue_prob - 50.0, 1)}% edge)"
    else:
        edge_label = f"Red favored (+{round(red_prob - 50.0, 1)}% edge)"
    return {
        "blue_win_prob": blue_prob,
        "red_win_prob": red_prob,
        "edge_label": edge_label,
        "blue_factors": b_parts,
        "red_factors": r_parts,
    }


def analyze_pool_pinches(
    opponent_pool: dict[str, list[dict[str, Any]]],
    unavailable: set[str],
) -> list[dict[str, Any]]:
    """Detect roles where an opponent has <= 2 un-locked comfort picks remaining."""
    alerts: list[dict[str, Any]] = []
    for role in ROLES_ORDER:
        entries = opponent_pool.get(role, [])
        remaining = [e for e in entries if e["champion"] not in unavailable]
        if entries and len(remaining) <= 2:
            alerts.append(
                {
                    "role": role,
                    "remaining_comfort": [e["champion"] for e in remaining],
                    "locked_comfort": [e["champion"] for e in entries if e["champion"] in unavailable],
                    "severity": "critical" if len(remaining) <= 1 else "warning",
                }
            )
    return alerts


def preview_fearless_impact(
    state: FearlessSeriesState,
    opponent_pool: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Forecast opponent role pinches for the next map if current picks lock series-wide."""
    next_locked = set(state.series_locked_picks) | set(state.current_picks["blue"]) | set(state.current_picks["red"])
    cur_locked = set(state.series_locked_picks)
    forecast: list[dict[str, Any]] = []
    for role in ROLES_ORDER:
        entries = opponent_pool.get(role, [])
        if not entries:
            continue
        rem_now = [e["champion"] for e in entries if e["champion"] not in cur_locked]
        rem_next = [e["champion"] for e in entries if e["champion"] not in next_locked]
        if len(rem_next) <= 2:
            forecast.append(
                {
                    "role": role,
                    "remaining_now": len(rem_now),
                    "remaining_next_game": len(rem_next),
                    "remaining_comfort": rem_next,
                    "newly_pinched": len(rem_now) > 2 and len(rem_next) <= 2,
                    "severity": "critical" if len(rem_next) <= 1 else "warning",
                }
            )
    return forecast


def analyze_contested_comfort(
    blue_pool: dict[str, list[dict[str, Any]]],
    red_pool: dict[str, list[dict[str, Any]]],
    unavailable: set[str],
    top_k: int = 8,
) -> list[dict[str, Any]]:
    """Identify available champions with proven comfort priority for BOTH teams."""
    def _aggregate(pool: dict[str, list[dict[str, Any]]]) -> dict[str, tuple[int, int]]:
        agg: dict[str, tuple[int, int]] = {}
        for entries in pool.values():
            for e in entries:
                c = e["champion"]
                if c not in CHAMPION_CATALOG:
                    continue
                picks_n = int(e.get("picks", 0))
                wins_n = int(e.get("wins", 0))
                prev_p, prev_w = agg.get(c, (0, 0))
                agg[c] = (prev_p + picks_n, prev_w + wins_n)
        return agg

    b_agg = _aggregate(blue_pool)
    r_agg = _aggregate(red_pool)
    shared: list[dict[str, Any]] = []
    for champ in sorted(set(b_agg) & set(r_agg)):
        if champ in unavailable:
            continue
        bp, bw = b_agg[champ]
        rp, rw = r_agg[champ]
        if bp <= 0 or rp <= 0:
            continue
        b_wr = round(bw / bp, 4)
        r_wr = round(rw / rp, 4)
        score = round(bp * (0.85 + 0.35 * b_wr) + rp * (0.85 + 0.35 * r_wr), 2)
        meta = CHAMPION_CATALOG[champ]
        shared.append(
            {
                "champion": champ,
                "roles": list(meta.roles),
                "damage_type": meta.damage_type,
                "blue_picks": bp,
                "blue_win_rate": b_wr,
                "red_picks": rp,
                "red_win_rate": r_wr,
                "contested_score": score,
            }
        )
    shared.sort(key=lambda item: (-float(item["contested_score"]), str(item["champion"])))
    return shared[:top_k]


def build_head_to_head_prep(
    blue_team: str,
    red_team: str,
    blue_macro: dict[str, Any],
    red_macro: dict[str, Any],
    blue_pool: dict[str, list[dict[str, Any]]],
    red_pool: dict[str, list[dict[str, Any]]],
    unavailable: set[str],
) -> dict[str, Any]:
    """Compare Blue vs Red macro tendencies and contested Fearless champion pools."""
    contested = analyze_contested_comfort(blue_pool, red_pool, unavailable, top_k=6)
    b_prox = blue_macro.get("early_jungle_proximity") or {}
    r_prox = red_macro.get("early_jungle_proximity") or {}
    b_drg = float(blue_macro.get("first_dragon_rate", 0.0))
    r_drg = float(red_macro.get("first_dragon_rate", 0.0))
    b_grub = float(blue_macro.get("first_voidgrub_rate", 0.0))
    r_grub = float(red_macro.get("first_voidgrub_rate", 0.0))

    insights: list[str] = []
    if b_drg - r_drg >= 0.2:
        insights.append(f"{blue_team} prioritizes 1st Dragon ({round(b_drg * 100)}% vs {round(r_drg * 100)}%).")
    elif r_drg - b_drg >= 0.2:
        insights.append(f"{red_team} contests 1st Dragon heavily ({round(r_drg * 100)}% vs {round(b_drg * 100)}%).")
    if r_grub - b_grub >= 0.2:
        insights.append(f"{red_team} leans toward 1st Voidgrubs ({round(r_grub * 100)}% vs {round(b_grub * 100)}%).")
    elif b_grub - r_grub >= 0.2:
        insights.append(f"{blue_team} prioritizes 1st Voidgrubs ({round(b_grub * 100)}% vs {round(r_grub * 100)}%).")
    b_top = float(b_prox.get("top_pct", 0.0))
    r_top = float(r_prox.get("top_pct", 0.0))
    if abs(b_top - r_top) >= 20.0:
        leader = blue_team if b_top > r_top else red_team
        insights.append(f"{leader} commits more early jungle pressure topside ({max(b_top, r_top):.1f}% vs {min(b_top, r_top):.1f}%).")
    if contested:
        top_names = ", ".join(c["champion"] for c in contested[:3])
        insights.append(f"Top contested comfort picks across both pools: {top_names}.")

    return {
        "blue": {
            "team_name": blue_team,
            "games_analyzed": int(blue_macro.get("games_analyzed", 0)),
            "win_rate": float(blue_macro.get("win_rate", 0.0)),
            "first_dragon_rate": b_drg,
            "first_voidgrub_rate": b_grub,
            "first_tower_rate": float(blue_macro.get("first_tower_rate", 0.0)),
            "early_jungle_proximity": b_prox,
        },
        "red": {
            "team_name": red_team,
            "games_analyzed": int(red_macro.get("games_analyzed", 0)),
            "win_rate": float(red_macro.get("win_rate", 0.0)),
            "first_dragon_rate": r_drg,
            "first_voidgrub_rate": r_grub,
            "first_tower_rate": float(red_macro.get("first_tower_rate", 0.0)),
            "early_jungle_proximity": r_prox,
        },
        "contested_comfort": contested,
        "insights": insights,
    }


def recommend_next_actions(
    state: FearlessSeriesState,
    opponent_pool: dict[str, list[dict[str, Any]]] | None = None,
    top_k: int = 6,
    ally_pool: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Rank top-K candidate champions for the active ban or pick turn."""
    turn = state.current_turn
    if turn is None:
        return []
    _, side, action_type = turn
    opp_side = "red" if side == "blue" else "blue"
    ally_picks = state.current_picks[side]
    opp_picks = state.current_picks[opp_side]
    unavailable = state.unavailable_champions()
    opp_pool = opponent_pool or {}
    own_pool = ally_pool or {}

    # Flatten opponent historical pick weights (incorporating per-champion win rate).
    opp_comfort: dict[str, float] = {}
    next_locked = set(state.series_locked_picks) | set(ally_picks) | set(opp_picks)
    role_available: dict[str, set[str]] = {}
    next_depth: dict[str, int] = {}
    for role, entries in opp_pool.items():
        observed = {e["champion"] for e in entries}
        role_available[role] = observed - unavailable
        next_depth[role] = len(observed - next_locked)
        for e in entries:
            c = e["champion"]
            picks_n = int(e.get("picks", 1))
            wr = float(e.get("win_rate", 0.5))
            weighted = picks_n * (0.85 + 0.35 * wr)
            opp_comfort[c] = max(opp_comfort.get(c, 0.0), weighted)

    # Flatten acting side's comfort familiarity for pick recommendations.
    ally_comfort: dict[str, float] = {}
    for entries in own_pool.values():
        for e in entries:
            c = e["champion"]
            picks_n = int(e.get("picks", 1))
            wr = float(e.get("win_rate", 0.5))
            ally_comfort[c] = max(ally_comfort.get(c, 0.0), min(0.9, 0.35 * picks_n * (0.8 + 0.4 * wr)))

    # Inspect ally and opponent composition gaps (frontline / AP / AD) and exact bipartite role coverage.
    ally_ap = sum(1 for c in ally_picks if CHAMPION_CATALOG[c].damage_type == "AP")
    ally_ad = sum(1 for c in ally_picks if CHAMPION_CATALOG[c].damage_type == "AD")
    ally_frontline = sum(1 for c in ally_picks if "frontline" in CHAMPION_CATALOG[c].tags)
    ally_cov_now = solve_role_coverage(ally_picks)
    ally_roles = {champ: role for role, champ in ally_cov_now["assigned"].items()}
    ally_open_roles = set(ally_cov_now["open_roles"])
    ally_base_unassigned = len(ally_cov_now["unassigned"])
    opp_cov_now = solve_role_coverage(opp_picks) if opp_picks else {"open_roles": list(ROLES_ORDER), "unassigned": []}
    opp_base_unassigned = len(opp_cov_now["unassigned"])
    baseline_mu = evaluate_draft_matchup(state.current_picks["blue"], state.current_picks["red"])
    baseline_side_prob = float(baseline_mu[f"{side}_win_prob"])

    recommendations: list[dict[str, Any]] = []
    for champ_name in state.available_champions():
        meta = CHAMPION_CATALOG[champ_name]
        flex_bonus = 0.75 * math.log2(len(meta.roles)) if len(meta.roles) > 1 else 0.0
        comfort_hits = opp_comfort.get(champ_name, 0.0)

        # Pool-squeeze score: high if taking/banning this champion pinches a shallow opponent role.
        squeeze = 0.0
        series_pinch = 0.0
        squeeze_targets: list[str] = []
        if comfort_hits > 0:
            squeeze += min(2.6, 0.9 * comfort_hits)
            for role in meta.roles:
                if role not in role_available or champ_name not in role_available[role]:
                    continue
                rem = len(role_available[role])
                squeeze_targets.append(f"{role}({rem} left)")
                if rem <= 2:
                    squeeze += 1.6
                # Bans return next map. Only a pick can remove a future comfort option.
                if action_type == "pick" and state.current_game < state.max_games:
                    if next_depth[role] <= 2:
                        series_pinch = 0.85
                    elif next_depth[role] == 3:
                        series_pinch = max(series_pinch, 0.65)

        synergy = sum(0.65 for ally in ally_picks if ally in meta.synergies or champ_name in CHAMPION_CATALOG[ally].synergies)
        counter = sum(0.75 for opp in opp_picks if opp in meta.counters)

        comp_fit = 0.0
        role_fit = 0.0
        opp_role_fit = 0.0
        opp_synergy = 0.0
        assigned_role: str | None = None
        role_moves = []
        delta_win_prob = 0.0
        if action_type == "ban" and opp_picks:
            if len(opp_picks) < 5:
                opp_next_cov = solve_role_coverage(opp_picks + [champ_name])
                if len(opp_next_cov["unassigned"]) == opp_base_unassigned:
                    opp_role_fit = 1.15
                else:
                    opp_role_fit = -2.0
            opp_synergy = sum(
                0.55 for opp in opp_picks if opp in meta.synergies or champ_name in CHAMPION_CATALOG[opp].synergies
            )
        if action_type == "pick":
            if ally_frontline == 0 and "frontline" in meta.tags:
                comp_fit += 0.65
            if ally_ap >= 2 and meta.damage_type == "AD":
                comp_fit += 0.55
            elif ally_ad >= 2 and meta.damage_type == "AP":
                comp_fit += 0.55
            if ally_ap >= 3 and meta.damage_type == "AP":
                comp_fit -= 0.85
            elif ally_ad >= 3 and meta.damage_type == "AD":
                comp_fit -= 0.85
            if len(ally_picks) < 5:
                ally_next_cov = solve_role_coverage(ally_picks + [champ_name])
                if len(ally_next_cov["unassigned"]) == ally_base_unassigned:
                    role_fit += 0.70 + (0.10 if meta.roles[0] in ally_open_roles else 0.0)
                    for role, champ in ally_next_cov["assigned"].items():
                        if champ == champ_name:
                            assigned_role = role
                        elif champ in ally_roles and ally_roles[champ] != role:
                            role_moves.append(f"{champ} {ally_roles[champ]} -> {role}")
                else:
                    role_fit -= 1.25
            sim_blue = ally_picks + [champ_name] if side == "blue" else state.current_picks["blue"]
            sim_red = ally_picks + [champ_name] if side == "red" else state.current_picks["red"]
            proj_mu = evaluate_draft_matchup(sim_blue, sim_red)
            delta_win_prob = round(float(proj_mu[f"{side}_win_prob"]) - baseline_side_prob, 1)

        if action_type == "ban":
            # Bans prioritize opponent comfort + open-role relevance + synergy denial + meta power + counter threat.
            threat_to_us = sum(0.8 for ally in ally_picks if ally in meta.counters)
            score = (
                meta.base_power * 0.65
                + squeeze * 1.35
                + flex_bonus * 0.6
                + threat_to_us
                + opp_role_fit
                + opp_synergy
            )
            reason = (
                f"Pool squeeze +{squeeze:.2f} (comfort={comfort_hits:.1f}), opp-role {opp_role_fit:+.2f}, syn-deny {opp_synergy:.2f}"
                if squeeze > 0
                else f"Meta denial ({meta.base_power:.1f}), opp-role {opp_role_fit:+.2f}, syn-deny {opp_synergy:.2f}"
            )
        else:
            # Picks balance base power, flex ambiguity, synergy/counters, role fit, ally comfort, and series Fearless lockouts.
            early_flex = flex_bonus * (1.2 if len(ally_picks) < 3 else 0.45)
            comfort_bonus = ally_comfort.get(champ_name, 0.0)
            score = (
                meta.base_power
                + early_flex
                + squeeze * 0.85
                + series_pinch
                + synergy
                + counter
                + comp_fit
                + role_fit
                + comfort_bonus
            )
            reason = "; ".join([f"Fill {assigned_role}", *role_moves]) if assigned_role else "Role clash"
            reason += f"; squeeze {squeeze:.2f}, synergy/counter {synergy + counter:.2f}"

        recommendations.append(
            {
                "champion": champ_name,
                "roles": list(meta.roles),
                "damage_type": meta.damage_type,
                "score": round(score, 3),
                "delta_win_prob": delta_win_prob,
                "assigned_role": assigned_role,
                "role_clash": role_fit < 0 or opp_role_fit < 0,
                "squeeze_targets": squeeze_targets,
                "breakdown": {
                    "base_power": round(meta.base_power, 2),
                    "flex_bonus": round(flex_bonus, 2),
                    "pool_squeeze": round(squeeze, 2),
                    "series_pinch": round(series_pinch, 2),
                    "opp_role_fit": round(opp_role_fit, 2),
                    "opp_synergy": round(opp_synergy, 2),
                    "synergy": round(synergy, 2),
                    "counter": round(counter, 2),
                    "comp_fit": round(comp_fit, 2),
                    "role_fit": round(role_fit, 2),
                    "ally_comfort": round(ally_comfort.get(champ_name, 0.0) if action_type == "pick" else 0.0, 2),
                },
                "reason": reason,
            }
        )

    # Keep off-role options for manual review, but never auto-draft one over a fit.
    recommendations.sort(key=lambda r: (r["role_clash"], -r["score"], r["champion"]))
    return recommendations[:top_k]


def simulate_series_drafts(
    state: FearlessSeriesState,
    blue_pool: dict[str, list[dict[str, Any]]] | None = None,
    red_pool: dict[str, list[dict[str, Any]]] | None = None,
    scout_pool: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Deterministically project remaining maps in the Bo3/Bo5 series without mutating `state`."""
    sim = FearlessSeriesState(
        best_of=state.best_of,
        blue_team=state.blue_team,
        red_team=state.red_team,
        blue_team_id=state.blue_team_id,
        red_team_id=state.red_team_id,
        current_game=state.current_game,
        series_locked_picks=list(state.series_locked_picks),
        completed_games=[dict(g) for g in state.completed_games],
        current_bans={k: list(v) for k, v in state.current_bans.items()},
        current_picks={k: list(v) for k, v in state.current_picks.items()},
        history=[dict(h) for h in state.history],
    )
    b_pool = blue_pool or {}
    r_pool = red_pool or {}
    target_pool = scout_pool if scout_pool is not None else r_pool
    projected_games: list[dict[str, Any]] = []
    score_now = state.series_score
    sim_blue_wins = score_now["blue"]
    sim_red_wins = score_now["red"]
    wins_needed = (sim.best_of // 2) + 1
    clinch_game: int | None = None

    while True:
        while not sim.is_game_draft_complete:
            turn = sim.current_turn
            assert turn is not None
            _, side, _ = turn
            opp_pool = r_pool if side == "blue" else b_pool
            own_pool = b_pool if side == "blue" else r_pool
            recs = recommend_next_actions(sim, opponent_pool=opp_pool, top_k=1, ally_pool=own_pool)
            sim.apply_action(turn[1], turn[2], recs[0]["champion"])

        blue_picks = list(sim.current_picks["blue"])
        red_picks = list(sim.current_picks["red"])
        matchup = evaluate_draft_matchup(blue_picks, red_picks)
        winner = "blue" if matchup["blue_win_prob"] >= 50.0 else "red"
        if winner == "blue":
            sim_blue_wins += 1
        else:
            sim_red_wins += 1
        if clinch_game is None and (sim_blue_wins >= wins_needed or sim_red_wins >= wins_needed):
            clinch_game = sim.current_game
        next_locked = set(sim.series_locked_picks) | set(blue_picks) | set(red_picks)
        pinched = analyze_pool_pinches(target_pool, next_locked)
        projected_games.append(
            {
                "game": sim.current_game,
                "blue_picks": blue_picks,
                "red_picks": red_picks,
                "blue_win_prob": matchup["blue_win_prob"],
                "red_win_prob": matchup["red_win_prob"],
                "projected_winner": winner,
                "post_game_locked_count": len(next_locked),
                "opponent_pinches": [
                    {
                        "role": p["role"],
                        "remaining": len(p["remaining_comfort"]),
                        "severity": p["severity"],
                    }
                    for p in pinched
                ],
            }
        )
        if sim.current_game >= sim.max_games:
            break
        sim.advance_game(winner_side=winner)

    return {
        "best_of": sim.best_of,
        "starting_game": state.current_game,
        "projected_games": projected_games,
        "projected_series_score": {"blue": sim_blue_wins, "red": sim_red_wins},
        "projected_series_winner": "blue" if sim_blue_wins >= sim_red_wins else "red",
        "clinch_game": clinch_game,
        "final_locked_count": projected_games[-1]["post_game_locked_count"] if projected_games else len(state.series_locked_picks),
        "available_in_final_draft": len(CHAMPION_CATALOG) - (projected_games[-1]["post_game_locked_count"] if projected_games else len(state.series_locked_picks)),
    }


def export_scouting_brief(
    state: FearlessSeriesState,
    opp_name: str,
    macro: dict[str, Any],
    pinches: list[dict[str, Any]],
    recommendations: list[dict[str, Any]],
    contested_comfort: list[dict[str, Any]] | None = None,
) -> str:
    """Render a coach-ready Markdown scouting and Fearless Draft game-prep brief."""
    turn = state.current_turn
    turn_label = f"{turn[0]} ({turn[1].upper()} {turn[2].upper()})" if turn else "Draft Complete (20/20)"
    blue_comp = analyze_comp_profile(state.current_picks["blue"])
    red_comp = analyze_comp_profile(state.current_picks["red"])
    matchup = evaluate_draft_matchup(state.current_picks["blue"], state.current_picks["red"])
    prox = macro.get("early_jungle_proximity") or {}
    target_bans = macro.get("top_target_bans_against") or []

    score_obj = state.series_score
    lines = [
        f"# FearlessCoach Game-Prep Brief — Bo{state.best_of}: {state.blue_team} vs {opp_name}",
        "",
        f"- **Active Map:** Game {state.current_game} of {state.max_games} | **Series Score:** {state.blue_team} {score_obj['blue']} - {score_obj['red']} {state.red_team} | **Current Turn:** {turn_label}",
        f"- **Draft Edge Telemetry:** {matchup['edge_label']} (Blue {matchup['blue_win_prob']}% / Red {matchup['red_win_prob']}%)",
        f"- **Fearless Locked Champions ({len(state.series_locked_picks)}):** "
        + (", ".join(state.series_locked_picks) if state.series_locked_picks else "None"),
        "",
        "## Active Draft State & Composition Balance",
        f"- **Blue Bans:** {', '.join(state.current_bans['blue']) or 'None'}",
        f"- **Blue Picks:** {', '.join(state.current_picks['blue']) or 'None'} "
        f"(AD {blue_comp['damage']['AD']} / AP {blue_comp['damage']['AP']} / Mixed {blue_comp['damage']['Mixed']}, "
        f"Frontline {blue_comp['frontline']}, Engage {blue_comp['engage']}, Open Roles: {', '.join(blue_comp['open_roles']) or 'Full'})",
        f"- **Red Bans:** {', '.join(state.current_bans['red']) or 'None'}",
        f"- **Red Picks:** {', '.join(state.current_picks['red']) or 'None'} "
        f"(AD {red_comp['damage']['AD']} / AP {red_comp['damage']['AP']} / Mixed {red_comp['damage']['Mixed']}, "
        f"Frontline {red_comp['frontline']}, Engage {red_comp['engage']}, Open Roles: {', '.join(red_comp['open_roles']) or 'Full'})",
    ]
    if blue_comp["role_assignments"]:
        b_roles = ", ".join(f"{r.upper()}: {c}" for r, c in blue_comp["role_assignments"].items())
        lines.append(f"- **Blue Assigned Roles:** {b_roles}")
    if red_comp["role_assignments"]:
        r_roles = ", ".join(f"{r.upper()}: {c}" for r, c in red_comp["role_assignments"].items())
        lines.append(f"- **Red Assigned Roles:** {r_roles}")
    if blue_comp["warnings"]:
        lines.append(f"- **Blue Comp Warnings:** {'; '.join(blue_comp['warnings'])}")
    if red_comp["warnings"]:
        lines.append(f"- **Red Comp Warnings:** {'; '.join(red_comp['warnings'])}")

    lines.extend(
        [
            "",
            f"## Opponent Macro Scouting ({opp_name})",
            f"- **Games Analyzed:** {macro.get('games_analyzed', 0)} | **Win Rate:** {round(float(macro.get('win_rate', 0)) * 100)}%",
            f"- **Objective Rates:** 1st Dragon {round(float(macro.get('first_dragon_rate', 0)) * 100)}% | "
            f"1st Voidgrub {round(float(macro.get('first_voidgrub_rate', 0)) * 100)}% | "
            f"1st Tower {round(float(macro.get('first_tower_rate', 0)) * 100)}%",
            f"- **Early Jungle Proximity (<=14:00):** Top {prox.get('top_pct', 0)}% | "
            f"Mid {prox.get('mid_pct', 0)}% | Bot {prox.get('bot_pct', 0)}%",
        ]
    )
    if target_bans:
        ban_str = ", ".join(f"{b['champion']} ({b['bans']}x)" for b in target_bans[:5])
        lines.append(f"- **Most Target-Banned Against Opponent:** {ban_str}")
    lines.extend(["", "## Pool Pinch Alerts"])
    if pinches:
        for p in pinches:
            rem = ", ".join(p["remaining_comfort"]) or "none"
            lines.append(f"- **[{p['severity'].upper()}] {p['role'].upper()}:** {len(p['remaining_comfort'])} comfort left ({rem})")
    else:
        lines.append("- No role pinches (<=2 comfort picks remaining) triggered yet.")

    lines.extend(["", "## Top Recommended Actions"])
    if recommendations:
        for idx, rec in enumerate(recommendations, start=1):
            sq = f" | Pinches: {', '.join(rec['squeeze_targets'])}" if rec.get("squeeze_targets") else ""
            dw = rec.get("delta_win_prob")
            dw_txt = f" | Win Δ {dw:+.1f}%" if isinstance(dw, (int, float)) and dw != 0 else ""
            lines.append(
                f"{idx}. **{rec['champion']}** ({'/'.join(rec['roles'])}, {rec['damage_type']}) — "
                f"Score `{rec['score']:.2f}`{dw_txt} — {rec['reason']}{sq}"
            )
    else:
        lines.append("- Draft complete; advance to the next game to lock picks series-wide.")

    if contested_comfort:
        lines.extend(["", "## Contested Comfort Priorities (Shared Pool)"])
        for c in contested_comfort[:5]:
            lines.append(
                f"- **{c['champion']}** ({'/'.join(c['roles'])}) — "
                f"Blue {c['blue_picks']}p ({round(c['blue_win_rate'] * 100)}% WR) vs "
                f"Red {c['red_picks']}p ({round(c['red_win_rate'] * 100)}% WR)"
            )

    if state.completed_games:
        lines.extend(["", "## Completed Games in Series"])
        for g in state.completed_games:
            winner_tag = f" (Winner: {g['winner_side'].upper()})" if g.get("winner_side") else ""
            lines.append(
                f"- **Game {g['game']}{winner_tag}:** Blue `{', '.join(g['blue_picks'])}` vs Red `{', '.join(g['red_picks'])}`"
            )

    return "\n".join(lines) + "\n"
