# Devpost Submission Kit — Cloud9 x JetBrains: Sky's The Limit Hackathon 2026 ($25,000, Ends Jan 12, 2027)

- **Target Event:** *Cloud9 x JetBrains: Sky's The Limit Hackathon 2026* (`https://cloud9.devpost.com/`)
- **Target Category:** **Category 2 — League of Legends** ($6,000 1st / $2,000 2nd + GDC Trip + JetBrains All Products Pack) & **Bonus: Best AI-Powered Workflow Story** ($1,000)
- **Project Name:** `FearlessCoach`
- **Tagline:** GRID-compatible League of Legends Fearless Draft simulator, opponent champion-pool squeeze recommender, and early-game macro scouting workstation built in PyCharm.

## Copy-Paste Project Story

### Inspiration
Professional League of Legends adopted **Fearless Draft** across major Bo3 and Bo5 tournaments, turning a single draft into a multi-map resource war: every champion picked in Games 1–4 is permanently locked out for both teams, leaving up to 50 champions unavailable by Game 5. Traditional spreadsheets cannot simulate cross-game pool squeezes or correlate GRID match telemetry with early-game lane proximity in real time between maps. **FearlessCoach** solves this in one local, PyCharm-built coaching workstation.

### What It Does
1. **GRID-Schema Event Feed Ingester + Thread-Safe SQLite Scouting Database:** Thread-safe (`RLock`) parser for GRID JSON Lines event envelopes (`sequenceNumber`, `{actor}-{action}-{target}`, `!` undo reversals, `seriesState` snapshots incl. `games[].winnerTeamId`, and `{x, y}` Summoner's Rift coordinates) idempotently stored in normalized SQLite tables with per-champion win rates & target-ban frequency—and ships a clean-room synthetic Bo3/Bo5 scouting dataset so coaches can test immediately offline or point it at live GRID `.jsonl`/`.zst` dumps.
2. **Official 20-Step Bo3/Bo5 Fearless Draft Engine, Exact Role Solver & Matchup Edge:** Tracks series-wide pick lockouts across Games 1–3/1–5 across a **72-champion catalog** (verified synergy/counter graph integrity) while resetting per-game bans, enforces exact tournament turn order (`B1-B3`, `P1-P2`, `B4-B5`, `P3-P4`, `P5`), supports live step **Undo**, mid-series **Seed Map Locks** (`POST /api/draft/seed-locks`), between-game **Side Swap**, and **Series Score** tracking, runs an exact bipartite backtracking role-coverage solver across flex picks (allowing flex-shifts with zero false penalties), prevents wasted Phase-2 bans on already-filled opponent roles (`opp_role_fit`), scores **Opponent Synergy Denial** (`opp_synergy`) on bans, flags AD/AP damage skew, missing frontline/engage, or role clashes in real time, and renders a live Blue/Red win-probability edge bar with Base/Synergy/Counter/Structure telemetry.
3. **Side-Symmetric Win-Rate-Weighted Pool-Squeeze, Ally-Comfort & Role-Flex Recommender:** Dynamically orients recommendations to whichever side (Blue or Red) is on the clock, scoring every available champion using **Opponent Pool Squeeze** (weighted by comfort win rate & remaining role depth), **Series Pinch Carryover**, **Opponent Open-Role Ban Targeting** & **Synergy Denial**, **Ally Comfort Familiarity**, **Role-Flex Entropy** across Top/Jungle/Mid/Bot/Support, **Synergy/Counter Delta**, **Team Comp Profile**, and **Exact Flex-Aware Role Fit**.
4. **Macro Scouting, 5-Role Depth Matrix, Next-Map Forecast & Read-Only Bo5 Simulation:** Computes `<14:00` jungle/support `{x, y}` quadrant proximity, First Dragon / Voidgrub / Herald / Baron / First Tower rates, 5-role opponent champion depth & target-ban history, live **Next-Map Lockout Forecast** (`preview_fearless_impact`) + **Read-Only Bo5 Series Simulation** (`POST /api/draft/simulate-series` with `projected_series_score` & `clinch_game`) showing map-by-map lockouts through 50 champions, a **20-step `B1..P10` turn timeline** with **1-click Auto-Finish Map** (`POST /api/draft/auto-game`), live browser GRID JSONL ingestion (`POST /api/grid/ingest`) + **1-click GRID Series Sync** (`GET /api/series`, `POST /api/grid/sync-series` to hydrate any ingested series directly onto the live Fearless Draft board), champion search + role filter tabs, `/healthz` + Prometheus `/metrics`, and 1-click Markdown Game-Prep Brief + downloadable JSON Series export (`GET /api/export/brief`, `GET /api/export/series?download=1`).

### JetBrains Tools Used (for Category Requirement & $1,000 Bonus Workflow Prize)
- Built, debugged, and profiled in **JetBrains PyCharm** using committed `.idea/runConfigurations/` (`FearlessCoach Server` & `Pytest Suite`), SQLite database inspection, and deterministic test-driven iteration.

## 3-Minute Demo Recording Checklist
1. Open `projects/cash-contests/cloud9-fearless-draft-coach` in **JetBrains PyCharm** and show the committed run configurations.
2. Click Run on **`Pytest Suite`** to show all tests passing cleanly.
3. Click Run on **`FearlessCoach Server`** and open `http://127.0.0.1:8789`.
4. Walk through **Macro Scouting** (showing `<14:00` `{x, y}` Summoner's Rift proximity map + Dragon/Voidgrub rates + Pool Pinch warnings).
5. Draft through **Game 1 -> Game 2 -> Game 3** in **Fearless Draft Bo5**, showing prior picks locking globally while bans reset and recommendations dynamically pivot to squeeze the opponent's remaining comfort champions.
