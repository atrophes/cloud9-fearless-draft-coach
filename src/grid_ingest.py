"""GRID-compatible League of Legends event stream ingester & SQLite scouting store.

Supports streaming JSON Lines (`.jsonl`, `.jsonl.gz`, and `.jsonl.zst` if `zstandard`
is available), handling `{actor}-{action}-{target}` envelopes, `!` undo events,
`seriesState` snapshots (`includesFullState`), and Summoner's Rift `{x, y}` spatial telemetry.
"""

from __future__ import annotations

from dataclasses import dataclass
import gzip
import io
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterable


RIFT_MAX_COORD = 15000.0


def _clamp_rift_coord(raw: Any, default: float = 7500.0) -> float:
    """Validate and clamp a Summoner's Rift coordinate to [0, RIFT_MAX_COORD]."""
    val = default if raw is None else float(raw)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite Summoner's Rift coordinate: {raw!r}")
    return max(0.0, min(RIFT_MAX_COORD, val))


def classify_rift_zone(x: float, y: float) -> str:
    """Classify a Summoner's Rift `{x, y}` point into top, mid, bot, or base."""
    if (x < 2800 and y < 2800) or (x > 12200 and y > 12200):
        return "base"
    diag = y - x
    if diag > 3200:
        return "top"
    if diag < -3200:
        return "bot"
    return "mid"


def open_jsonl_lines(path: Path) -> Iterable[str]:
    """Yield raw text lines from `.jsonl`, `.jsonl.gz`, or `.jsonl.zst` files."""
    suffix = path.suffix.lower()
    if suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield line
        return
    if suffix == ".zst":
        try:
            import zstandard as zstd  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "Reading .zst GRID dumps requires the optional `zstandard` package; "
                "pass .jsonl or .jsonl.gz for zero-dependency mode."
            ) from exc
        with path.open("rb") as raw:
            reader = zstd.ZstdDecompressor().stream_reader(raw)
            text = io.TextIOWrapper(reader, encoding="utf-8")
            for line in text:
                if line.strip():
                    yield line
        return
    with path.open("rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield line


@dataclass(frozen=True)
class IngestSummary:
    series_count: int
    games_count: int
    draft_actions_count: int
    undo_actions_count: int
    macro_events_count: int
    spatial_samples_count: int
    skipped_duplicates: int = 0


class GridScoutingStore:
    """Normalized SQLite store for GRID series, Fearless draft history, and macro telemetry."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
            """
            PRAGMA foreign_keys = ON;

            CREATE TABLE IF NOT EXISTS series (
                series_id TEXT PRIMARY KEY,
                tournament TEXT NOT NULL,
                format TEXT NOT NULL,
                blue_team_id TEXT NOT NULL,
                blue_team_name TEXT NOT NULL,
                red_team_id TEXT NOT NULL,
                red_team_name TEXT NOT NULL,
                winner_team_id TEXT
            );

            CREATE TABLE IF NOT EXISTS games (
                series_id TEXT NOT NULL,
                game_number INTEGER NOT NULL,
                blue_team_id TEXT NOT NULL,
                red_team_id TEXT NOT NULL,
                winner_team_id TEXT,
                duration_sec INTEGER DEFAULT 0,
                PRIMARY KEY (series_id, game_number),
                FOREIGN KEY (series_id) REFERENCES series(series_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS draft_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_id TEXT NOT NULL,
                game_number INTEGER NOT NULL,
                sequence_number INTEGER NOT NULL,
                team_id TEXT NOT NULL,
                side TEXT NOT NULL,
                action_type TEXT NOT NULL,
                champion TEXT NOT NULL,
                role TEXT,
                player_id TEXT,
                reverted INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS macro_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_id TEXT NOT NULL,
                game_number INTEGER NOT NULL,
                sequence_number INTEGER NOT NULL,
                game_clock_sec INTEGER NOT NULL,
                team_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                target TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS spatial_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_id TEXT NOT NULL,
                game_number INTEGER NOT NULL,
                game_clock_sec INTEGER NOT NULL,
                team_id TEXT NOT NULL,
                player_id TEXT NOT NULL,
                role TEXT NOT NULL,
                x REAL NOT NULL,
                y REAL NOT NULL,
                zone TEXT NOT NULL
            );

            CREATE UNIQUE INDEX IF NOT EXISTS uq_draft_action_seq
                ON draft_actions (series_id, game_number, sequence_number, action_type, champion);
            CREATE UNIQUE INDEX IF NOT EXISTS uq_macro_event_seq
                ON macro_events (series_id, game_number, sequence_number, event_type, team_id, target);
            CREATE UNIQUE INDEX IF NOT EXISTS uq_spatial_sample_seq
                ON spatial_samples (series_id, game_number, game_clock_sec, team_id, player_id);
            """
            )
            self.conn.commit()

    def ingest_jsonl_lines(self, lines: Iterable[str]) -> IngestSummary:
        """Ingest GRID-format JSON Lines envelopes into SQLite, honoring `!` undo events idempotently."""
        with self._lock:
            return self._ingest_jsonl_lines_locked(lines)

    def _ingest_jsonl_lines_locked(self, lines: Iterable[str]) -> IngestSummary:
        series_seen: set[str] = set()
        games_seen: set[tuple[str, int]] = set()
        draft_count = 0
        undo_count = 0
        macro_count = 0
        spatial_count = 0
        skipped_dupes = 0

        cur = self.conn.cursor()
        for raw in lines:
            stripped = raw.strip()
            if not stripped:
                continue
            envelope = json.loads(stripped)
            if not isinstance(envelope, dict):
                raise ValueError("Each GRID JSONL line must be a JSON object.")
            series_id = str(envelope.get("seriesId") or "series-unknown")
            seq = int(envelope.get("sequenceNumber") or 0)
            series_state = envelope.get("seriesState") or {}

            if series_state.get("includesFullState") or series_id not in series_seen:
                self._upsert_series_state(cur, series_id, series_state, series_seen, games_seen)

            for ev in envelope.get("events", []):
                ev_type = str(ev.get("type") or "")
                game_num = int(ev.get("gameNumber") or 1)
                clock_sec = int(ev.get("gameClockSec") or 0)
                actor = ev.get("actor") or {}
                target = ev.get("target") or {}
                side = str(actor.get("side") or "blue")
                team_id = str(actor.get("teamId") or actor.get("id") or "")

                self._ensure_game(cur, series_id, game_num, series_state, games_seen)
                if not team_id:
                    row = cur.execute(
                        "SELECT blue_team_id, red_team_id FROM games WHERE series_id = ? AND game_number = ?",
                        (series_id, game_num),
                    ).fetchone()
                    if row is not None:
                        team_id = str(row["red_team_id"] if side == "red" else row["blue_team_id"])

                if ev_type in ("team-banned-character", "team-picked-character"):
                    action_type = "ban" if "banned" in ev_type else "pick"
                    champ = str(target.get("name") or target.get("id") or "")
                    if team_id and side in ("blue", "red"):
                        side_col = "blue_team_id" if side == "blue" else "red_team_id"
                        cur.execute(
                            f"UPDATE games SET {side_col} = ? WHERE series_id = ? AND game_number = ? AND {side_col} != ?",
                            (team_id, series_id, game_num, team_id),
                        )
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO draft_actions
                        (series_id, game_number, sequence_number, team_id, side, action_type, champion, role, player_id, reverted)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """,
                        (
                            series_id,
                            game_num,
                            seq,
                            team_id,
                            side,
                            action_type,
                            champ,
                            target.get("role"),
                            actor.get("playerId"),
                        ),
                    )
                    if cur.rowcount > 0:
                        draft_count += 1
                    else:
                        skipped_dupes += 1
                elif ev_type in ("team-!banned-character", "team-!picked-character"):
                    action_type = "ban" if "banned" in ev_type else "pick"
                    champ = str(target.get("name") or target.get("id") or "")
                    cur.execute(
                        """
                        UPDATE draft_actions
                        SET reverted = 1
                        WHERE id = (
                            SELECT id FROM draft_actions
                            WHERE series_id = ? AND game_number = ? AND team_id = ?
                              AND action_type = ? AND champion = ? AND reverted = 0
                            ORDER BY sequence_number DESC, id DESC
                            LIMIT 1
                        )
                        """,
                        (series_id, game_num, team_id, action_type, champ),
                    )
                    undo_count += 1
                elif ev_type in (
                    "team-slain-dragon",
                    "team-slain-voidgrub",
                    "team-slain-herald",
                    "team-slain-baron",
                    "player-destroyed-tower",
                    "game-ended-win",
                ):
                    target_name = str(target.get("name") or target.get("type") or ev_type)
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO macro_events
                        (series_id, game_number, sequence_number, game_clock_sec, team_id, event_type, target)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (series_id, game_num, seq, clock_sec, team_id, ev_type, target_name),
                    )
                    if cur.rowcount > 0:
                        macro_count += 1
                    else:
                        skipped_dupes += 1
                    if ev_type == "game-ended-win":
                        cur.execute(
                            "UPDATE games SET winner_team_id = ?, duration_sec = ? WHERE series_id = ? AND game_number = ?",
                            (team_id, clock_sec, series_id, game_num),
                        )
                elif ev_type == "player-position-sampled":
                    pos = target.get("position") or {}
                    x = _clamp_rift_coord(pos.get("x"), 7500.0)
                    y = _clamp_rift_coord(pos.get("y"), 7500.0)
                    zone = classify_rift_zone(x, y)
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO spatial_samples
                        (series_id, game_number, game_clock_sec, team_id, player_id, role, x, y, zone)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            series_id,
                            game_num,
                            clock_sec,
                            team_id,
                            str(actor.get("playerId") or actor.get("id") or "unknown"),
                            str(actor.get("role") or "jungle"),
                            x,
                            y,
                            zone,
                        ),
                    )
                    if cur.rowcount > 0:
                        spatial_count += 1
                    else:
                        skipped_dupes += 1

            # Also harvest spatial telemetry from full-state snapshots if present.
            if series_state.get("includesFullState"):
                for g in series_state.get("games", []):
                    g_num = int(g.get("number") or 1)
                    g_clock = int(g.get("clockSec") or 0)
                    snap_winner = g.get("winnerTeamId")
                    if not snap_winner:
                        for gt in g.get("teams", []):
                            if gt.get("won") is True and gt.get("id"):
                                snap_winner = str(gt["id"])
                                break
                    if snap_winner:
                        cur.execute(
                            "UPDATE games SET winner_team_id = COALESCE(winner_team_id, ?), duration_sec = CASE WHEN duration_sec = 0 THEN ? ELSE duration_sec END WHERE series_id = ? AND game_number = ?",
                            (str(snap_winner), g_clock, series_id, g_num),
                        )
                    for team in g.get("teams", []):
                        t_id = str(team.get("id") or "")
                        for pl in team.get("players", []):
                            pos = pl.get("position")
                            if not pos:
                                continue
                            x = _clamp_rift_coord(pos.get("x"), 7500.0)
                            y = _clamp_rift_coord(pos.get("y"), 7500.0)
                            cur.execute(
                                """
                                INSERT OR IGNORE INTO spatial_samples
                                (series_id, game_number, game_clock_sec, team_id, player_id, role, x, y, zone)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    series_id,
                                    g_num,
                                    g_clock,
                                    t_id,
                                    str(pl.get("id") or ""),
                                    str(pl.get("role") or "unknown"),
                                    x,
                                    y,
                                    classify_rift_zone(x, y),
                                ),
                            )
                            if cur.rowcount > 0:
                                spatial_count += 1
                            else:
                                skipped_dupes += 1

        self.conn.commit()
        return IngestSummary(
            series_count=len(series_seen),
            games_count=len(games_seen),
            draft_actions_count=draft_count,
            undo_actions_count=undo_count,
            macro_events_count=macro_count,
            spatial_samples_count=spatial_count,
            skipped_duplicates=skipped_dupes,
        )

    def _upsert_series_state(
        self,
        cur: sqlite3.Cursor,
        series_id: str,
        state: dict[str, Any],
        series_seen: set[str],
        games_seen: set[tuple[str, int]],
    ) -> None:
        teams = state.get("teams") or []
        blue = teams[0] if len(teams) > 0 else {"id": "team-blue", "name": "Blue Team"}
        red = teams[1] if len(teams) > 1 else {"id": "team-red", "name": "Red Team"}
        cur.execute(
            """
            INSERT INTO series (series_id, tournament, format, blue_team_id, blue_team_name, red_team_id, red_team_name, winner_team_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(series_id) DO UPDATE SET
                tournament = excluded.tournament,
                format = excluded.format,
                blue_team_id = CASE WHEN excluded.blue_team_id != 'team-blue' THEN excluded.blue_team_id ELSE series.blue_team_id END,
                blue_team_name = CASE WHEN excluded.blue_team_name != 'Blue Team' THEN excluded.blue_team_name ELSE series.blue_team_name END,
                red_team_id = CASE WHEN excluded.red_team_id != 'team-red' THEN excluded.red_team_id ELSE series.red_team_id END,
                red_team_name = CASE WHEN excluded.red_team_name != 'Red Team' THEN excluded.red_team_name ELSE series.red_team_name END,
                winner_team_id = COALESCE(excluded.winner_team_id, series.winner_team_id)
            """,
            (
                series_id,
                str(state.get("tournament") or "LTA/LCS Fearless Split"),
                str(state.get("format") or "Bo5"),
                str(blue.get("id") or "team-blue"),
                str(blue.get("name") or "Blue Team"),
                str(red.get("id") or "team-red"),
                str(red.get("name") or "Red Team"),
                state.get("winnerTeamId"),
            ),
        )
        series_seen.add(series_id)
        for g in state.get("games", []):
            g_num = int(g.get("number") or 1)
            self._ensure_game(cur, series_id, g_num, state, games_seen)

    def _ensure_game(
        self,
        cur: sqlite3.Cursor,
        series_id: str,
        game_number: int,
        state: dict[str, Any],
        games_seen: set[tuple[str, int]],
    ) -> None:
        key = (series_id, game_number)
        if key in games_seen:
            return
        teams = state.get("teams") or []
        blue_id = str(teams[0].get("id")) if len(teams) > 0 else "team-blue"
        red_id = str(teams[1].get("id")) if len(teams) > 1 else "team-red"
        cur.execute(
            """
            INSERT OR IGNORE INTO series (series_id, tournament, format, blue_team_id, blue_team_name, red_team_id, red_team_name)
            VALUES (?, 'LTA/LCS Fearless Split', 'Bo5', ?, ?, ?, ?)
            """,
            (series_id, blue_id, blue_id, red_id, red_id),
        )
        cur.execute(
            """
            INSERT OR IGNORE INTO games (series_id, game_number, blue_team_id, red_team_id)
            VALUES (?, ?, ?, ?)
            """,
            (series_id, game_number, blue_id, red_id),
        )
        games_seen.add(key)

    def get_counts(self) -> dict[str, int]:
        with self._lock:
            s_row = self.conn.execute("SELECT COUNT(*) AS c FROM series").fetchone()
            g_row = self.conn.execute("SELECT COUNT(*) AS c FROM games").fetchone()
            return {
                "series_count": int(s_row["c"]) if s_row else 0,
                "games_count": int(g_row["c"]) if g_row else 0,
            }

    def list_teams(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT team_id, team_name, COUNT(DISTINCT series_id) AS series_played
                FROM (
                    SELECT blue_team_id AS team_id, blue_team_name AS team_name, series_id FROM series
                    UNION ALL
                    SELECT red_team_id AS team_id, red_team_name AS team_name, series_id FROM series
                )
                GROUP BY team_id, team_name
                ORDER BY series_played DESC, team_name ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_team_champion_pool(self, team_id: str) -> dict[str, list[dict[str, Any]]]:
        """Return historical champion pick counts and win rates by role (excluding reverted picks)."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT COALESCE(da.role, 'flex') AS role,
                       da.champion AS champion,
                       COUNT(*) AS games_picked,
                       SUM(CASE WHEN g.winner_team_id = da.team_id THEN 1 ELSE 0 END) AS wins
                FROM draft_actions da
                LEFT JOIN games g
                  ON g.series_id = da.series_id AND g.game_number = da.game_number
                WHERE da.team_id = ? AND da.action_type = 'pick' AND da.reverted = 0
                GROUP BY COALESCE(da.role, 'flex'), da.champion
                ORDER BY games_picked DESC, wins DESC, da.champion ASC
                """,
                (team_id,),
            ).fetchall()
            pool: dict[str, list[dict[str, Any]]] = {}
            for r in rows:
                role = str(r["role"])
                picks_n = int(r["games_picked"])
                wins_n = int(r["wins"] or 0)
                pool.setdefault(role, []).append(
                    {
                        "champion": r["champion"],
                        "picks": picks_n,
                        "wins": wins_n,
                        "win_rate": round(wins_n / picks_n, 4) if picks_n else 0.0,
                    }
                )
            return pool

    def get_team_target_bans(self, team_id: str) -> list[dict[str, Any]]:
        """Return champions most frequently banned by opponents against `team_id`."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT da.champion AS champion, COUNT(*) AS bans
                FROM draft_actions da
                JOIN games g
                  ON g.series_id = da.series_id AND g.game_number = da.game_number
                WHERE da.action_type = 'ban'
                  AND da.reverted = 0
                  AND da.team_id != ?
                  AND (g.blue_team_id = ? OR g.red_team_id = ?)
                GROUP BY da.champion
                ORDER BY bans DESC, da.champion ASC
                LIMIT 8
                """,
                (team_id, team_id, team_id),
            ).fetchall()
            return [{"champion": str(r["champion"]), "bans": int(r["bans"])} for r in rows]

    def get_team_macro_profile(self, team_id: str) -> dict[str, Any]:
        """Compute early-game spatial proximity (<14:00) and objective control rates."""
        with self._lock:
            games_rows = self.conn.execute(
                "SELECT series_id, game_number, winner_team_id FROM games WHERE blue_team_id = ? OR red_team_id = ?",
                (team_id, team_id),
            ).fetchall()
            total_games = len(games_rows)
            wins = sum(1 for g in games_rows if g["winner_team_id"] == team_id)

            def first_obj_rate(event_type: str) -> float:
                if total_games == 0:
                    return 0.0
                first_hits = 0
                for g in games_rows:
                    row = self.conn.execute(
                        """
                        SELECT team_id FROM macro_events
                        WHERE series_id = ? AND game_number = ? AND event_type = ?
                        ORDER BY game_clock_sec ASC, sequence_number ASC LIMIT 1
                        """,
                        (g["series_id"], g["game_number"], event_type),
                    ).fetchone()
                    if row and row["team_id"] == team_id:
                        first_hits += 1
                return round(first_hits / total_games, 4)

            samples = self.conn.execute(
                """
                SELECT x, y, zone, role, game_clock_sec
                FROM spatial_samples
                WHERE team_id = ? AND game_clock_sec <= 840
                """,
                (team_id,),
            ).fetchall()
            zone_counts = {"top": 0, "mid": 0, "bot": 0, "base": 0}
            points = []
            for s in samples:
                z = str(s["zone"])
                zone_counts[z] = zone_counts.get(z, 0) + 1
                points.append({"x": float(s["x"]), "y": float(s["y"]), "zone": z, "role": s["role"]})

            lane_total = max(1, zone_counts["top"] + zone_counts["mid"] + zone_counts["bot"])
            return {
                "team_id": team_id,
                "games_analyzed": total_games,
                "win_rate": round(wins / total_games, 4) if total_games else 0.0,
                "first_dragon_rate": first_obj_rate("team-slain-dragon"),
                "first_voidgrub_rate": first_obj_rate("team-slain-voidgrub"),
                "first_herald_rate": first_obj_rate("team-slain-herald"),
                "first_baron_rate": first_obj_rate("team-slain-baron"),
                "first_tower_rate": first_obj_rate("player-destroyed-tower"),
                "early_jungle_proximity": {
                    "top_pct": round(zone_counts["top"] * 100.0 / lane_total, 1),
                    "mid_pct": round(zone_counts["mid"] * 100.0 / lane_total, 1),
                    "bot_pct": round(zone_counts["bot"] * 100.0 / lane_total, 1),
                },
                "top_target_bans_against": self.get_team_target_bans(team_id),
                "sample_points": points[:80],
            }

    def list_series(self) -> list[dict[str, Any]]:
        """List ingested GRID series with format, teams, and recorded game count."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT s.series_id,
                       s.tournament,
                       s.format,
                       s.blue_team_id,
                       s.blue_team_name,
                       s.red_team_id,
                       s.red_team_name,
                       s.winner_team_id,
                       COUNT(g.game_number) AS games_count
                FROM series s
                LEFT JOIN games g ON g.series_id = s.series_id
                GROUP BY s.series_id
                ORDER BY s.series_id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_series_draft_snapshot(self, series_id: str) -> dict[str, Any] | None:
        """Reconstruct completed maps, Fearless lockouts, and active-map draft actions for a series."""
        with self._lock:
            s_row = self.conn.execute(
                "SELECT * FROM series WHERE series_id = ?",
                (series_id,),
            ).fetchone()
            if s_row is None:
                return None

            games_rows = self.conn.execute(
                """
                SELECT game_number, blue_team_id, red_team_id, winner_team_id, duration_sec
                FROM games
                WHERE series_id = ?
                ORDER BY game_number ASC
                """,
                (series_id,),
            ).fetchall()

            action_rows = self.conn.execute(
                """
                SELECT game_number, sequence_number, team_id, side, action_type, champion
                FROM draft_actions
                WHERE series_id = ? AND reverted = 0
                ORDER BY game_number ASC, sequence_number ASC, id ASC
                """,
                (series_id,),
            ).fetchall()

            actions_by_game: dict[int, list[dict[str, Any]]] = {}
            for a in action_rows:
                actions_by_game.setdefault(int(a["game_number"]), []).append(
                    {
                        "side": str(a["side"]),
                        "action": str(a["action_type"]),
                        "champion": str(a["champion"]),
                        "team_id": str(a["team_id"]),
                    }
                )

            fmt = str(s_row["format"] or "Bo5")
            best_of = 3 if "3" in fmt else 5
            max_games = 3 if best_of == 3 else 5
            wins_needed = (best_of // 2) + 1

            team_names: dict[str, str] = {
                str(s_row["blue_team_id"]): str(s_row["blue_team_name"]),
                str(s_row["red_team_id"]): str(s_row["red_team_name"]),
            }

            completed_games: list[dict[str, Any]] = []
            active_game = 1
            active_actions: list[dict[str, Any]] = []
            active_blue_id = str(s_row["blue_team_id"])
            active_red_id = str(s_row["red_team_id"])

            highest_game = max([int(g["game_number"]) for g in games_rows], default=1)
            for idx, g in enumerate(games_rows):
                g_num = int(g["game_number"])
                g_actions = actions_by_game.get(g_num, [])
                winner_tid = g["winner_team_id"]
                is_last_recorded = idx == len(games_rows) - 1
                # A game is completed if it has a recorded winner or a later game already started.
                if winner_tid is not None or not is_last_recorded:
                    b_id = str(g["blue_team_id"])
                    r_id = str(g["red_team_id"])
                    winner_side = "blue" if winner_tid == b_id else ("red" if winner_tid == r_id else None)
                    completed_games.append(
                        {
                            "game": g_num,
                            "blue_team": team_names.get(b_id, b_id),
                            "red_team": team_names.get(r_id, r_id),
                            "blue_team_id": b_id,
                            "red_team_id": r_id,
                            "winner_side": winner_side,
                            "winner_team_id": winner_tid,
                            "blue_bans": [a["champion"] for a in g_actions if a["side"] == "blue" and a["action"] == "ban"],
                            "red_bans": [a["champion"] for a in g_actions if a["side"] == "red" and a["action"] == "ban"],
                            "blue_picks": [a["champion"] for a in g_actions if a["side"] == "blue" and a["action"] == "pick"],
                            "red_picks": [a["champion"] for a in g_actions if a["side"] == "red" and a["action"] == "pick"],
                        }
                    )
                    if is_last_recorded:
                        active_game = min(max_games, g_num + 1)
                        active_actions = []
                        active_blue_id = b_id
                        active_red_id = r_id
                else:
                    active_game = min(max_games, g_num)
                    active_actions = g_actions
                    active_blue_id = str(g["blue_team_id"])
                    active_red_id = str(g["red_team_id"])

            win_counts: dict[str, int] = {}
            for cg in completed_games:
                w_id = cg.get("winner_team_id")
                if w_id:
                    win_counts[str(w_id)] = win_counts.get(str(w_id), 0) + 1
            series_winner_id = s_row["winner_team_id"]
            if not series_winner_id:
                for t_id, cnt in win_counts.items():
                    if cnt >= wins_needed:
                        series_winner_id = t_id
                        break
            is_series_complete = bool(
                series_winner_id is not None
                or len(completed_games) >= max_games
            )
            if is_series_complete:
                active_actions = []

            if not games_rows:
                active_game = 1
            elif highest_game >= max_games and completed_games and completed_games[-1]["game"] == max_games:
                active_game = max_games

            return {
                "series_id": str(s_row["series_id"]),
                "tournament": str(s_row["tournament"]),
                "best_of": best_of,
                "blue_team": team_names.get(active_blue_id, active_blue_id),
                "red_team": team_names.get(active_red_id, active_red_id),
                "blue_team_id": active_blue_id,
                "red_team_id": active_red_id,
                "completed_games": completed_games,
                "current_game": active_game,
                "active_actions": active_actions,
                "is_series_complete": is_series_complete,
                "series_winner_team_id": series_winner_id,
            }


def generate_sample_series_jsonl() -> list[str]:
    """Generate clean-room GRID-format JSONL series covering Bo3/Bo5 Fearless drafts + macro events."""
    teams = {
        "c9-vanguard": "Vanguard Five",
        "apex-horizon": "Apex Horizon",
        "solaris-pro": "Solaris Esports",
        "northstar": "Northstar Academy",
    }

    series_specs = [
        ("grid-series-9001", "c9-vanguard", "apex-horizon", [
            (
                ["K'Sante", "Vi", "Azir", "Varus", "Nautilus"],
                ["Rumble", "Sejuani", "Orianna", "Kai'Sa", "Rell"],
                ["Maokai", "Tristana", "Ashe", "Poppy", "Corki", "Renata Glasc"],
                "c9-vanguard",
                "bot",
            ),
            (
                ["Aatrox", "Xin Zhao", "Taliyah", "Kalista", "Alistar"],
                ["Renekton", "Wukong", "Ahri", "Jhin", "Leona"],
                ["Jax", "Viego", "Neeko", "Ezreal", "Braum", "Ziggs"],
                "apex-horizon",
                "top",
            ),
            (
                ["Gnar", "Skarner", "Syndra", "Lucian", "Nami"],
                ["Ornn", "Nocturne", "Hwei", "Xayah", "Rakan"],
                ["Camille", "Lillia", "Yone", "Caitlyn", "Milio", "Sylas"],
                "c9-vanguard",
                "bot",
            ),
        ]),
        ("grid-series-9002", "c9-vanguard", "solaris-pro", [
            (
                ["Jax", "Viego", "Yone", "Ashe", "Braum"],
                ["Ambessa", "Skarner", "Aurora", "Ezreal", "Karma"],
                ["K'Sante", "Vi", "Azir", "Varus", "Poppy", "Rell"],
                "c9-vanguard",
                "top",
            ),
            (
                ["Rumble", "Maokai", "Corki", "Jhin", "Leona"],
                ["Gnar", "Sejuani", "Sylas", "Kai'Sa", "Nautilus"],
                ["Aatrox", "Xin Zhao", "Orianna", "Kalista", "Renata Glasc", "Neeko"],
                "solaris-pro",
                "bot",
            ),
        ]),
        ("grid-series-9003", "apex-horizon", "northstar", [
            (
                ["Renekton", "Wukong", "Orianna", "Varus", "Rell"],
                ["K'Sante", "Vi", "Ahri", "Jhin", "Nautilus"],
                ["Rumble", "Skarner", "Azir", "Ashe", "Poppy", "Taliyah"],
                "apex-horizon",
                "top",
            ),
            (
                ["Ambessa", "Nocturne", "Neeko", "Kai'Sa", "Alistar"],
                ["Gnar", "Sejuani", "Syndra", "Ezreal", "Leona"],
                ["Jax", "Xin Zhao", "Corki", "Kalista", "Braum", "Yone"],
                "apex-horizon",
                "top",
            ),
        ]),
        ("grid-series-9004", "solaris-pro", "northstar", [
            (
                ["Gnar", "Poppy", "Azir", "Kalista", "Renata Glasc"],
                ["Aatrox", "Viego", "Taliyah", "Xayah", "Rakan"],
                ["K'Sante", "Skarner", "Aurora", "Varus", "Rell", "Vi"],
                "solaris-pro",
                "bot",
            ),
            (
                ["Ornn", "Lillia", "Hwei", "Caitlyn", "Lux"],
                ["Rumble", "Wukong", "Sylas", "Lucian", "Nami"],
                ["Ambessa", "Sejuani", "Orianna", "Ashe", "Nautilus", "Neeko"],
                "northstar",
                "mid",
            ),
        ]),
    ]

    roles = ["top", "jungle", "mid", "bot", "support"]
    lines: list[str] = []
    for s_id, blue_id, red_id, games in series_specs:
        seq = 1
        lines.append(
            json.dumps(
                {
                    "seriesId": s_id,
                    "sequenceNumber": seq,
                    "seriesState": {
                        "includesFullState": True,
                        "tournament": "LTA North Fearless Qualifier",
                        "format": "Bo3" if len(games) <= 3 else "Bo5",
                        "teams": [
                            {"id": blue_id, "name": teams[blue_id]},
                            {"id": red_id, "name": teams[red_id]},
                        ],
                        "games": [{"number": i + 1, "clockSec": 0} for i in range(len(games))],
                    },
                    "events": [],
                }
            )
        )
        for g_idx, (blue_picks, red_picks, bans, winner_id, focus_lane) in enumerate(games, start=1):
            # Emit a synthetic ban + ! undo event on game 1 of series 9001 to verify undo handling.
            if s_id == "grid-series-9001" and g_idx == 1:
                for ev_name in ("team-banned-character", "team-!banned-character"):
                    seq += 1
                    lines.append(
                        json.dumps(
                            {
                                "seriesId": s_id,
                                "sequenceNumber": seq,
                                "events": [
                                    {
                                        "type": ev_name,
                                        "gameNumber": g_idx,
                                        "gameClockSec": 0,
                                        "actor": {"teamId": blue_id, "side": "blue"},
                                        "target": {"name": "Teemo"},
                                    }
                                ],
                            }
                        )
                    )

            for b_i, champ in enumerate(bans):
                seq += 1
                side = "blue" if b_i % 2 == 0 else "red"
                t_id = blue_id if side == "blue" else red_id
                lines.append(
                    json.dumps(
                        {
                            "seriesId": s_id,
                            "sequenceNumber": seq,
                            "events": [
                                {
                                    "type": "team-banned-character",
                                    "gameNumber": g_idx,
                                    "gameClockSec": 0,
                                    "actor": {"teamId": t_id, "side": side},
                                    "target": {"name": champ},
                                }
                            ],
                        }
                    )
                )

            for r_i, role in enumerate(roles):
                for side, t_id, picks in (("blue", blue_id, blue_picks), ("red", red_id, red_picks)):
                    seq += 1
                    lines.append(
                        json.dumps(
                            {
                                "seriesId": s_id,
                                "sequenceNumber": seq,
                                "events": [
                                    {
                                        "type": "team-picked-character",
                                        "gameNumber": g_idx,
                                        "gameClockSec": 0,
                                        "actor": {
                                            "teamId": t_id,
                                            "side": side,
                                            "playerId": f"{t_id}-{role}",
                                        },
                                        "target": {"name": picks[r_i], "role": role},
                                    }
                                ],
                            }
                        )
                    )

            # Spatial early-game samples (<14:00) reflecting team jungle pathing tendencies.
            zone_coords = {
                "top": [(3200, 11800), (4100, 10800), (2600, 12400), (5000, 9900)],
                "bot": [(11800, 3200), (10900, 4100), (12400, 2600), (9900, 5000)],
                "mid": [(7400, 7600), (6900, 7100), (8100, 7900), (7500, 7500)],
            }
            loser_id = red_id if winner_id == blue_id else blue_id
            for idx_pt, (px, py) in enumerate(zone_coords[focus_lane]):
                seq += 1
                lines.append(
                    json.dumps(
                        {
                            "seriesId": s_id,
                            "sequenceNumber": seq,
                            "events": [
                                {
                                    "type": "player-position-sampled",
                                    "gameNumber": g_idx,
                                    "gameClockSec": 240 + idx_pt * 120,
                                    "actor": {"teamId": winner_id, "playerId": f"{winner_id}-jungle", "role": "jungle"},
                                    "target": {"position": {"x": px, "y": py}},
                                }
                            ],
                        }
                    )
                )
            for idx_pt, (px, py) in enumerate(zone_coords["mid"][:2]):
                seq += 1
                lines.append(
                    json.dumps(
                        {
                            "seriesId": s_id,
                            "sequenceNumber": seq,
                            "events": [
                                {
                                    "type": "player-position-sampled",
                                    "gameNumber": g_idx,
                                    "gameClockSec": 300 + idx_pt * 150,
                                    "actor": {"teamId": loser_id, "playerId": f"{loser_id}-jungle", "role": "jungle"},
                                    "target": {"position": {"x": px, "y": py}},
                                }
                            ],
                        }
                    )
                )

            # Macro objectives & game win.
            obj_events = [
                (370, winner_id if focus_lane == "bot" else loser_id, "team-slain-dragon", "Infernal Drake"),
                (390, winner_id if focus_lane == "top" else loser_id, "team-slain-voidgrub", "Voidgrub Camp"),
                (850, winner_id, "team-slain-herald", "Rift Herald"),
                (910, winner_id, "player-destroyed-tower", "Outer Turret"),
                (1720, winner_id, "team-slain-baron", "Baron Nashor"),
                (1980, winner_id, "game-ended-win", "Nexus"),
            ]
            for clock_s, t_id, ev_t, tgt in obj_events:
                seq += 1
                lines.append(
                    json.dumps(
                        {
                            "seriesId": s_id,
                            "sequenceNumber": seq,
                            "events": [
                                {
                                    "type": ev_t,
                                    "gameNumber": g_idx,
                                    "gameClockSec": clock_s,
                                    "actor": {"teamId": t_id},
                                    "target": {"name": tgt},
                                }
                            ],
                        }
                    )
                )

    return lines
