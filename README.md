# FearlessCoach — LoL Fearless Draft & Macro Scouting Engine

**Zero-dependency Python 3.11+ & SQLite League of Legends coaching platform** built for **Cloud9 x JetBrains: Sky's The Limit Hackathon 2026** (*Category 2: League of Legends Macro Scouting & Fearless Draft Management*).

## Why FearlessCoach?

Under Riot Games' **Fearless Draft** format for Bo3 and Bo5 series, every champion *picked* in Game 1..N is permanently locked out for *both* teams for the remainder of the series—while per-game bans reset each map. By Game 5, **40 champions are locked out** before the 10 standard bans even begin (**50 total champions unavailable**).

**FearlessCoach** gives esports coaches and analysts an offline-first, deterministic coaching workstation:
1. **GRID-Compatible Event Feed Ingester & SQLite Store (`src/grid_ingest.py`):** Thread-safe (`RLock`) streaming parser for GRID-schema JSON Lines (`.jsonl` / `.jsonl.gz`, plus optional `.zst` when `zstandard` is installed), handling `{actor}-{action}-{target}` envelopes idempotently (unique `(series_id, game_number, sequence_number)` indexes prevent duplicate double-counting on re-ingest), `!` undo events (`team-!banned-character`), `seriesState.games[].winnerTeamId` snapshot winners, per-champion win rates, opponent target-bans (`get_team_target_bans`), First Baron / Dragon / Voidgrub / Herald / Tower rates, and finite-clamped Summoner's Rift `{x, y}` early-game proximity zones.
2. **Exact Bo3/Bo5 Fearless Draft State Machine & Bipartite Role Solver (`src/fearless_engine.py`):** Enforces the 20-step tournament pick/ban sequence (`B1-B3`, `P1-P2`, `B4-B5`, `P3-P4`, `P5`) across a **72-champion catalog** (with full synergy/counter graph integrity), locks prior picks series-wide (including direct mid-series **Seed Map Locks** `seed_series_locks`), resets bans between maps, supports step-level **Undo** (`undo_last_action`), between-map **Side Swap** (`swap_sides`), and **Series Score** tracking (`winner_side`), solves exact flex-champion role coverage (`solve_role_coverage` across Top/Jungle/Mid/Bot/Support so valid flex-shifts never incur false role penalties), prevents wasted Phase-2 bans on already-filled opponent roles (`opp_role_fit`), scores **Opponent Synergy Denial** (`opp_synergy`) on bans + series-wide `series_pinch` pick lockouts, computes deterministic **Blue vs Red Draft Matchup Edge** (`evaluate_draft_matchup`) with Base/Synergy/Counter/Structure telemetry, analyzes live **Team Composition Balance & Gaps**, and scores candidate picks/bans symmetrically for both Blue and Red turns.
3. **Macro Scouting, 5-Role Depth Matrix, Next-Map Forecast & Read-Only Bo5 Simulation:** Surfaces opponent early-game jungle proximity (`<14:00` Top/Mid/Bot split), Dragon/Voidgrub/Herald/Baron/Tower conversion rates, 5-role remaining comfort depth (`build_role_depth_summary`), target-ban telemetry, red-alert **Champion Pool Pinch** warnings when an opponent drops to <= 2 un-locked comfort picks in a role, **Next-Map Fearless Lockout Forecast** (`preview_fearless_impact`), **Read-Only Bo5 Series Simulation** (`simulate_series_drafts` / `POST /api/draft/simulate-series` with `projected_series_score` & `clinch_game`), and 1-click Markdown **Game-Prep Brief** + JSON **Series Export** (`GET /api/export/brief`, `GET /api/export/series?download=1`).
4. **PyCharm-Ready Interactive Coaching Studio (`src/server.py`, v0.9.0):** Pre-configured `.idea/runConfigurations/` XML files for 1-click launch in **JetBrains PyCharm** (plus `pytest` runner), serving a thread-safe (`RLock`), XSS-safe dark-mode interactive draft board with **20-step `B1..P10` Turn Timeline**, **1-Click Auto-Finish Map** (`POST /api/draft/auto-game`), **Seed Map 3 Locks** (`POST /api/draft/seed-locks`), **Live GRID Series Hydration & Sync** (`GET /api/series`, `POST /api/grid/sync-series` reconstructing completed maps with per-game side swaps, Fearless locks, `!` undos, and active-map draft turn order directly from ingested GRID SQLite records), **Simulate Bo5** projection (`POST /api/draft/simulate-series`), **Projected Win-Prob Delta (`delta_win_prob`) & Assigned Role Badges (`assigned_role`)** on pick recommendations, **Head-to-Head Macro Prep & Contested Comfort Picks** (`GET /api/matchup-prep`, `analyze_contested_comfort`), live **Matchup Edge Bar & Factor Breakdown** (`Base / Syn / Cnt / Struct`) & **Resolved Role Assignments**, **Series Score & Side Swap**, **5-Role Pool Depth Matrix**, **Champion Search & Role Filter Tabs**, Bo3/Bo5 format toggle, live GRID JSONL feed ingestion (`POST /api/grid/ingest` with `413` 1 MiB body bound, chunked-encoding guard, `nosniff`/`DENY` headers & `skipped_duplicates`), `HEAD` probes + `/healthz` + Prometheus `/metrics`, and 1-click **Copy Brief** / Markdown & JSON export at `http://127.0.0.1:8789`.

## Quickstart

```bash
# 1. Run automated unit + HTTP integration test suite
pytest -q

# 2. Run the deterministic GRID ingestion, Fearless Bo5 simulation & throughput benchmark
python3 -m src.demo
python3 -m src.benchmark

# 3. Launch the interactive coaching studio (or click Run > FearlessCoach Server in PyCharm)
python3 -m src.server --port 8789
```

## Can both teams field five roles?

On the bundled synthetic data, comfort bonuses used to outweigh a missing role. In Game 1, Blue took Hwei alongside Leona, Neeko, Jhin and Ambessa, leaving no jungler. Recommendations now rank picks that add a distinct role first. Phase-two bans use the same check against the opponent. Within each group, score wins, then champion name breaks ties. Manual off-role picks remain available.

`/api/state` exposes `role_clash` and explains flex moves in `reason`, for example `Fill mid; Taliyah mid -> jungle` when adding Azir to Rumble and Taliyah. Squeeze bonuses use observed roles. The `series_pinch` bonus counts returning bans as available next map and stops on the final map.

Run `python3 -m src.benchmark` to replay three full five-map scenarios. A separate checker tries up to 120 role assignments per lineup without using the engine's solver.

| Scouting pools | Five-role lineups at `4da8cef` | Now | Distinct picks now |
| --- | ---: | ---: | ---: |
| Sample | 8/10 | 10/10 | 50/50 |
| Sample with sides reversed | 8/10 | 10/10 | 50/50 |
| No scouting | 10/10 | 10/10 | 50/50 |

Local Python 3.11.9 run: **29 tests passed**, **30/30** lineups covered all roles, **179.92 ms** total for the three simulations excluding ingestion and verification. Timing varies. This checks draft feasibility against the catalog, not win prediction accuracy or every possible draft.

## Opening in JetBrains PyCharm

Open `projects/cash-contests/cloud9-fearless-draft-coach` in **PyCharm** (or IntelliJ IDEA with the Python plugin):
- Run **`FearlessCoach Server`** from the top-right run configuration selector to launch `http://127.0.0.1:8789`.
- Run **`Pytest Suite`** to execute all tests directly inside PyCharm's test runner.

## License

MIT (`LICENSE`)
