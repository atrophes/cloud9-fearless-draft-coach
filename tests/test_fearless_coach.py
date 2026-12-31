"""Unit, invariant, GRID-ingestion, and HTTP integration tests for FearlessCoach."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import threading
import urllib.error
import urllib.request

import pytest

from src.demo import run_demo
from src.fearless_engine import (
    CHAMPION_CATALOG,
    DRAFT_SEQUENCE,
    DraftError,
    FearlessSeriesState,
    analyze_comp_profile,
    analyze_contested_comfort,
    analyze_pool_pinches,
    build_head_to_head_prep,
    build_role_depth_summary,
    evaluate_draft_matchup,
    export_scouting_brief,
    preview_fearless_impact,
    recommend_next_actions,
    simulate_series_drafts,
    solve_role_coverage,
)
from src.grid_ingest import GridScoutingStore, classify_rift_zone, generate_sample_series_jsonl
from src.server import create_server


def _complete_single_game(series: FearlessSeriesState) -> list[str]:
    picks: list[str] = []
    for slot, side, action in DRAFT_SEQUENCE:
        turn = series.current_turn
        assert turn == (slot, side, action)
        avail = series.available_champions()
        champ = avail[0]
        series.apply_action(side, action, champ)
        if action == "pick":
            picks.append(champ)
    return picks


def test_draft_sequence_and_fearless_game5_lockout() -> None:
    series = FearlessSeriesState(best_of=5)
    all_locked: list[str] = []
    for game_num in range(1, 5):
        assert series.current_game == game_num
        game1_picks = _complete_single_game(series)
        assert len(game1_picks) == 10
        assert series.is_game_draft_complete
        all_locked.extend(game1_picks)
        series.advance_game()
        # Bans reset between games, while all prior picks stay locked.
        assert series.current_bans == {"blue": [], "red": []}
        assert len(series.series_locked_picks) == 10 * game_num

    # Entering Game 5 of a Bo5: exactly 40 champions are locked before 10 bans.
    assert series.current_game == 5
    assert len(series.series_locked_picks) == 40
    assert len(series.available_champions()) == len(CHAMPION_CATALOG) - 40

    # Prior game picks cannot be picked OR banned in Game 5.
    with pytest.raises(DraftError) as exc_info:
        series.apply_action("blue", "ban", all_locked[0])
    assert exc_info.value.code == "fearless_locked"


def test_bans_reset_across_games_and_turn_guards() -> None:
    series = FearlessSeriesState(best_of=3)
    # B1 blue bans Azir; B2 red bans Vi
    series.apply_action("blue", "ban", "Azir")
    with pytest.raises(DraftError) as wrong_side:
        series.apply_action("blue", "ban", "Vi")
    assert wrong_side.value.code == "wrong_side"

    with pytest.raises(DraftError) as dup_ban:
        series.apply_action("red", "ban", "Azir")
    assert dup_ban.value.code == "already_banned"

    # Finish rest of Game 1 without picking Azir.
    while not series.is_game_draft_complete:
        _, side, action = series.current_turn  # type: ignore[misc]
        champ = next(c for c in series.available_champions() if c != "Azir")
        series.apply_action(side, action, champ)

    series.advance_game()
    # Azir was only banned in Game 1, NOT picked -> available in Game 2!
    assert "Azir" in series.available_champions()
    series.apply_action("blue", "ban", "Azir")


def test_grid_jsonl_ingestion_undo_and_spatial_zones() -> None:
    assert classify_rift_zone(3000, 12000) == "top"
    assert classify_rift_zone(12000, 3000) == "bot"
    assert classify_rift_zone(7500, 7500) == "mid"
    assert classify_rift_zone(1000, 1000) == "base"

    store = GridScoutingStore(":memory:")
    summary = store.ingest_jsonl_lines(generate_sample_series_jsonl())
    assert summary.series_count == 4
    assert summary.games_count == 9
    assert summary.undo_actions_count == 1  # Teemo ban reverted by team-!banned-character

    reverted_row = store.conn.execute(
        "SELECT reverted FROM draft_actions WHERE champion = 'Teemo'"
    ).fetchone()
    assert reverted_row is not None and reverted_row["reverted"] == 1

    macro = store.get_team_macro_profile("apex-horizon")
    assert macro["games_analyzed"] == 5
    assert macro["early_jungle_proximity"]["top_pct"] > 0.0
    assert 0.0 <= macro["first_dragon_rate"] <= 1.0
    store.close()


def test_pool_squeeze_and_pinch_alerts() -> None:
    store = GridScoutingStore(":memory:")
    store.ingest_jsonl_lines(generate_sample_series_jsonl())
    opp_pool = store.get_team_champion_pool("apex-horizon")
    series = FearlessSeriesState(best_of=5)

    # Simulate locking almost all of opponent's comfort top pool.
    top_champions = [e["champion"] for e in opp_pool["top"]]
    series.series_locked_picks.extend(top_champions[:-1])
    pinches = analyze_pool_pinches(opp_pool, series.unavailable_champions())
    assert any(p["role"] == "top" and p["severity"] == "critical" for p in pinches)

    recs = recommend_next_actions(series, opponent_pool=opp_pool, top_k=5)
    assert len(recs) == 5
    assert recs[0]["score"] >= recs[1]["score"]
    store.close()


def test_demo_throughput_and_outputs() -> None:
    res = run_demo()
    assert res["game3_fearless_locked_count"] == 20
    assert res["recommendation_throughput"]["recs_per_sec"] > 1000.0  # type: ignore[index]


def test_http_workstation_end_to_end() -> None:
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        html_body = urllib.request.urlopen(f"{base}/", timeout=5).read().decode("utf-8")
        assert "FearlessCoach" in html_body
        assert "Summoner's Rift" in html_body

        st = json.loads(urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5).read())
        assert st["draft"]["current_game"] == 1
        assert len(st["recommendations"]) == 6

        req = urllib.request.Request(
            f"{base}/api/draft/auto-step",
            data=json.dumps({"opp": "apex-horizon"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        step = json.loads(urllib.request.urlopen(req, timeout=5).read())
        assert step["draft"]["step_index"] == 1

        # Invalid duplicate ban returns HTTP 400 with structured error.
        bad_req = urllib.request.Request(
            f"{base}/api/draft/action",
            data=json.dumps(
                {"side": "red", "action": "ban", "champion": step["entry"]["champion"]}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as http_err:
            urllib.request.urlopen(bad_req, timeout=5)
        assert http_err.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_undo_comp_profile_and_brief_export() -> None:
    series = FearlessSeriesState(best_of=3)
    with pytest.raises(DraftError) as empty_undo:
        series.undo_last_action()
    assert empty_undo.value.code == "nothing_to_undo"

    series.apply_action("blue", "ban", "Azir")
    series.apply_action("red", "ban", "Vi")
    reverted = series.undo_last_action()
    assert reverted["champion"] == "Vi"
    assert series.step_index == 1
    assert "Vi" in series.available_champions()

    comp = analyze_comp_profile(["Azir", "Orianna", "Syndra"])
    assert comp["damage"]["AP"] == 3
    assert any("frontline" in w.lower() for w in comp["warnings"])
    assert any("ap skew" in w.lower() for w in comp["warnings"])

    store = GridScoutingStore(":memory:")
    store.ingest_jsonl_lines(generate_sample_series_jsonl())
    opp_pool = store.get_team_champion_pool("apex-horizon")
    macro = store.get_team_macro_profile("apex-horizon")
    pinches = analyze_pool_pinches(opp_pool, series.unavailable_champions())
    recs = recommend_next_actions(series, opponent_pool=opp_pool, top_k=3)
    brief = export_scouting_brief(series, "Apex Horizon", macro, pinches, recs)
    assert "Bo3: Vanguard Five vs Apex Horizon" in brief
    assert "Top Recommended Actions" in brief
    store.close()


def test_v02_endpoints_undo_grid_ingest_brief_and_metrics() -> None:
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        health = json.loads(urllib.request.urlopen(f"{base}/healthz", timeout=5).read())
        assert health["ok"] is True and health["version"] == "0.9.0"
        assert health["catalog_size"] >= 72

        # Auto-step then undo via POST /api/draft/undo.
        req_step = urllib.request.Request(
            f"{base}/api/draft/auto-step",
            data=json.dumps({"opp": "apex-horizon"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req_step, timeout=5)
        req_undo = urllib.request.Request(
            f"{base}/api/draft/undo",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        undone = json.loads(urllib.request.urlopen(req_undo, timeout=5).read())
        assert undone["draft"]["step_index"] == 0

        # Reset as Bo3.
        req_bo3 = urllib.request.Request(
            f"{base}/api/draft/reset",
            data=json.dumps({"opp": "apex-horizon", "best_of": 3}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        bo3 = json.loads(urllib.request.urlopen(req_bo3, timeout=5).read())
        assert bo3["draft"]["best_of"] == 3 and bo3["draft"]["max_games"] == 3

        # Ingest custom GRID JSONL line adding a fresh opponent team.
        custom_line = json.dumps(
            {
                "seriesId": "custom-99",
                "sequenceNumber": 1,
                "seriesState": {
                    "includesFullState": True,
                    "tournament": "LTA Split",
                    "format": "Bo3",
                    "teams": [
                        {"id": "vanguard-five", "name": "Vanguard Five"},
                        {"id": "nova-pulse", "name": "Nova Pulse"},
                    ],
                    "games": [{"number": 1}],
                },
                "events": [
                    {
                        "type": "team-picked-character",
                        "gameNumber": 1,
                        "gameClockSec": 120,
                        "actor": {"teamId": "nova-pulse", "side": "red", "playerId": "np-mid"},
                        "target": {"name": "Azir", "role": "mid"},
                    }
                ],
            }
        )
        req_ingest = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=json.dumps({"jsonl": custom_line}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        ingested = json.loads(urllib.request.urlopen(req_ingest, timeout=5).read())
        assert ingested["summary"]["draft_actions_count"] == 1
        assert any(t["team_id"] == "nova-pulse" for t in ingested["teams"])

        # Malformed JSONL returns HTTP 400.
        bad_ingest = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=json.dumps({"jsonl": "{bad-json"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as bad_err:
            urllib.request.urlopen(bad_ingest, timeout=5)
        assert bad_err.value.code == 400

        brief_json = json.loads(urllib.request.urlopen(f"{base}/api/export/brief?opp=nova-pulse", timeout=5).read())
        assert "Nova Pulse" in brief_json["markdown"]
        brief_md = urllib.request.urlopen(f"{base}/api/export/brief?opp=nova-pulse&format=md", timeout=5).read().decode("utf-8")
        assert brief_md.startswith("# FearlessCoach Game-Prep Brief")

        metrics_txt = urllib.request.urlopen(f"{base}/metrics", timeout=5).read().decode("utf-8")
        assert "fearlesscoach_http_requests_total" in metrics_txt
        assert "fearlesscoach_grid_ingests_total 2" in metrics_txt

        # Verify v0.3.0 matchup telemetry & role depth in HTTP endpoints.
        st_v3 = json.loads(urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5).read())
        assert "matchup" in st_v3 and "blue_win_prob" in st_v3["matchup"]
        assert "champion_roles" in st_v3 and len(st_v3["champion_roles"]) == len(CHAMPION_CATALOG)

        scout_v3 = json.loads(urllib.request.urlopen(f"{base}/api/scout?team_id=apex-horizon", timeout=5).read())
        assert len(scout_v3["role_depth"]) == 5
        assert "top_target_bans_against" in scout_v3["macro"]

        # Oversized POST > 1 MiB fails closed with HTTP 413.
        oversized_req = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=b"x" * (1_048_576 + 16),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as err_413:
            urllib.request.urlopen(oversized_req, timeout=5)
        assert err_413.value.code == 413
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_role_coverage_solver_idempotent_ingest_and_matchup_edge() -> None:
    # Flex picks (Rumble top/mid, Taliyah mid/jungle, Neeko mid/support) resolve 3 distinct roles.
    cov = solve_role_coverage(["Rumble", "Taliyah", "Neeko"])
    assert len(cov["assigned"]) == 3
    assert cov["unassigned"] == []
    assert sorted(cov["open_roles"]) == ["bot", "top"] or len(cov["open_roles"]) == 2

    # Role clash detection when 2 pure-bot champions are drafted together.
    comp_clash = analyze_comp_profile(["Varus", "Kalista"])
    assert any("Role clash" in w for w in comp_clash["warnings"])

    # Matchup evaluation favors balanced comp with synergies over role-clashing draft.
    mu = evaluate_draft_matchup(["Ornn", "Vi", "Azir", "Kai'Sa", "Rell"], ["Varus", "Kalista"])
    assert mu["blue_win_prob"] > 50.0 and "Blue favored" in mu["edge_label"]

    # Idempotent GRID re-ingest produces zero duplicate rows and tracks per-champion win rates + target bans.
    store = GridScoutingStore(":memory:")
    lines = generate_sample_series_jsonl()
    first = store.ingest_jsonl_lines(lines)
    second = store.ingest_jsonl_lines(lines)
    assert first.draft_actions_count > 0
    assert second.draft_actions_count == 0
    assert second.skipped_duplicates > 0

    opp_pool = store.get_team_champion_pool("apex-horizon")
    depth = build_role_depth_summary(opp_pool, set())
    assert len(depth) == 5
    assert all("win_rate" in entry for role_entries in opp_pool.values() for entry in role_entries)
    assert len(store.get_team_target_bans("apex-horizon")) > 0

    # Pick recommendations penalize champions that cannot fill open roles when bot/support remain open.
    series = FearlessSeriesState(best_of=5)
    for slot, side, action in DRAFT_SEQUENCE[:6]:
        series.apply_action(side, action, series.available_champions()[-1])
    # P1 blue picks top, P2/P3 red pick top+jungle, P4/P5 blue pick jungle+mid -> open for blue are bot/support.
    series.apply_action("blue", "pick", "Aatrox")
    series.apply_action("red", "pick", "Renekton")
    series.apply_action("red", "pick", "Sejuani")
    series.apply_action("blue", "pick", "Vi")
    series.apply_action("blue", "pick", "Azir")
    # Advance through P6, B7-B10, P7 so Blue P8 faces open_roles = ['bot', 'support'].
    for slot, side, action in DRAFT_SEQUENCE[11:17]:
        champ = next(
            c for c in series.available_champions()
            if c not in ("Varus", "Kai'Sa", "Nautilus", "Rell")
        )
        series.apply_action(side, action, champ)
    recs = recommend_next_actions(series, opponent_pool=opp_pool, top_k=10)
    assert recs[0]["breakdown"]["role_fit"] > 0
    store.close()


def test_side_swap_series_score_and_snapshot_winner() -> None:
    series = FearlessSeriesState(
        best_of=5,
        blue_team="Vanguard Five",
        red_team="Apex Horizon",
        blue_team_id="c9-vanguard",
        red_team_id="apex-horizon",
    )
    swapped = series.swap_sides()
    assert swapped["blue_team_id"] == "apex-horizon"
    assert swapped["red_team_id"] == "c9-vanguard"

    series.apply_action("blue", "ban", "Azir")
    with pytest.raises(DraftError) as mid_swap:
        series.swap_sides()
    assert mid_swap.value.code == "cannot_swap_mid_draft"

    while not series.is_game_draft_complete:
        _, side, action = series.current_turn  # type: ignore[misc]
        series.apply_action(side, action, series.available_champions()[0])
    series.advance_game(winner_side="blue")
    # Blue side won Game 1 while Apex Horizon was on Blue -> apex-horizon has 1 win.
    assert series.series_score == {"blue": 1, "red": 0}
    series.swap_sides()  # Game 2 side swap -> Vanguard Five returns to Blue; Apex Horizon on Red retains its 1 win!
    assert series.series_score == {"blue": 0, "red": 1}

    # Verify GRID snapshot games[].winnerTeamId is parsed into win rates.
    store = GridScoutingStore(":memory:")
    snap_line = json.dumps(
        {
            "seriesId": "snap-win-1",
            "sequenceNumber": 1,
            "seriesState": {
                "includesFullState": True,
                "tournament": "LTA Split",
                "format": "Bo3",
                "teams": [{"id": "alpha", "name": "Alpha"}, {"id": "beta", "name": "Beta"}],
                "games": [{"number": 1, "clockSec": 1920, "winnerTeamId": "alpha"}],
            },
            "events": [
                {
                    "type": "team-picked-character",
                    "gameNumber": 1,
                    "gameClockSec": 60,
                    "actor": {"teamId": "alpha", "side": "blue", "playerId": "a-mid"},
                    "target": {"name": "Viktor", "role": "mid"},
                }
            ],
        }
    )
    store.ingest_jsonl_lines([snap_line])
    alpha_pool = store.get_team_champion_pool("alpha")
    assert alpha_pool["mid"][0]["champion"] == "Viktor"
    assert alpha_pool["mid"][0]["win_rate"] == 1.0
    store.close()


def test_symmetric_pool_squeeze_and_ally_comfort() -> None:
    series = FearlessSeriesState(best_of=5)
    # Advance past B1 (Blue ban) to B2 (Red ban).
    series.apply_action("blue", "ban", "Aatrox")
    assert series.current_turn == ("B2", "red", "ban")

    blue_pool = {"mid": [{"champion": "Viktor", "picks": 5, "wins": 5, "win_rate": 1.0}]}
    red_pool = {"mid": [{"champion": "Mel", "picks": 5, "wins": 5, "win_rate": 1.0}]}

    # On Red's ban turn, Red must squeeze Blue's pool (Viktor), not Red's own (Mel).
    recs_ban = recommend_next_actions(series, opponent_pool=blue_pool, top_k=5, ally_pool=red_pool)
    assert recs_ban[0]["champion"] == "Viktor"
    assert recs_ban[0]["breakdown"]["pool_squeeze"] > 0

    # On a pick turn with ally_pool, ally comfort adds a non-zero breakdown bonus.
    for slot, side, action in DRAFT_SEQUENCE[1:6]:
        champ = next(c for c in series.available_champions() if c not in ("Mel", "Viktor"))
        series.apply_action(side, action, champ)
    assert series.current_turn == ("P1", "blue", "pick")
    recs_pick = recommend_next_actions(series, opponent_pool=red_pool, top_k=20, ally_pool=blue_pool)
    viktor_rec = next(r for r in recs_pick if r["champion"] == "Viktor")
    assert viktor_rec["breakdown"]["ally_comfort"] > 0


def test_concurrent_http_burst_and_v04_endpoints() -> None:
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Swap sides via POST /api/draft/swap-sides before B1.
        swap_req = urllib.request.Request(
            f"{base}/api/draft/swap-sides",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        swapped = json.loads(urllib.request.urlopen(swap_req, timeout=5).read())
        assert swapped["draft"]["blue_team_id"] == "apex-horizon"

        # Invalid best_of returns clean HTTP 400 instead of 500.
        bad_reset = urllib.request.Request(
            f"{base}/api/draft/reset",
            data=json.dumps({"best_of": "not-an-int"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as reset_err:
            urllib.request.urlopen(bad_reset, timeout=5)
        assert reset_err.value.code == 400

        # Idempotent re-ingest exposes skipped_duplicates > 0.
        sample_line = generate_sample_series_jsonl()[0]
        dup_req = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=json.dumps({"jsonl": sample_line}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        dup_res = json.loads(urllib.request.urlopen(dup_req, timeout=5).read())
        assert "skipped_duplicates" in dup_res["summary"]

        # GET /api/export/series returns complete v0.9.0 JSON snapshot.
        exp = json.loads(urllib.request.urlopen(f"{base}/api/export/series", timeout=5).read())
        assert exp["version"] == "0.9.0" and exp["catalog_size"] >= 72

        # 20-thread concurrent HTTP burst across reads and writes must succeed cleanly.
        def worker(idx: int) -> int:
            if idx % 4 == 0:
                r = urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5)
            elif idx % 4 == 1:
                r = urllib.request.urlopen(f"{base}/api/scout?team_id=apex-horizon", timeout=5)
            elif idx % 4 == 2:
                r = urllib.request.urlopen(f"{base}/metrics", timeout=5)
            else:
                req = urllib.request.Request(
                    f"{base}/api/draft/auto-step",
                    data=json.dumps({"opp": "apex-horizon"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                r = urllib.request.urlopen(req, timeout=5)
            return int(r.status)

        with ThreadPoolExecutor(max_workers=10) as pool:
            statuses = list(pool.map(worker, range(20)))
        assert all(s == 200 for s in statuses)
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_auto_game_next_game_forecast_and_security_headers() -> None:
    series = FearlessSeriesState(best_of=5)
    opp_pool = {
        "mid": [
            {"champion": "Orianna", "picks": 4, "wins": 3, "win_rate": 0.75},
            {"champion": "Azir", "picks": 3, "wins": 2, "win_rate": 0.67},
            {"champion": "Viktor", "picks": 2, "wins": 1, "win_rate": 0.50},
        ]
    }
    series.current_picks["blue"].append("Orianna")
    forecast = preview_fearless_impact(series, opp_pool)
    assert len(forecast) == 1
    assert forecast[0]["role"] == "mid"
    assert forecast[0]["remaining_now"] == 3
    assert forecast[0]["remaining_next_game"] == 2
    assert forecast[0]["newly_pinched"] is True

    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        resp_root = urllib.request.urlopen(f"{base}/", timeout=5)
        assert resp_root.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp_root.headers.get("X-Frame-Options") == "DENY"

        st = json.loads(urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5).read())
        assert len(st["draft_sequence"]) == 20
        assert "next_game_pinches" in st

        # Auto-finish an entire 20-step map in 1 request, then reject duplicate auto-game.
        auto_req = urllib.request.Request(
            f"{base}/api/draft/auto-game",
            data=json.dumps({"opp": "apex-horizon"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        auto_res = json.loads(urllib.request.urlopen(auto_req, timeout=5).read())
        assert auto_res["steps_applied"] == 20
        assert auto_res["draft"]["is_game_draft_complete"] is True

        with pytest.raises(urllib.error.HTTPError) as done_err:
            urllib.request.urlopen(auto_req, timeout=5)
        assert done_err.value.code == 400

        # Chunked Transfer-Encoding is rejected cleanly with HTTP 400 (race-free via raw HTTPConnection).
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.putrequest("POST", "/api/draft/undo")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Transfer-Encoding", "chunked")
            conn.endheaders()
            try:
                conn.send(b"2\r\n{}\r\n0\r\n\r\n")
            except BrokenPipeError:
                pass
            chunk_resp = conn.getresponse()
            chunk_resp.read()
            assert chunk_resp.status == 400
        finally:
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_catalog_integrity_ban_open_roles_and_series_simulation() -> None:
    # Every synergy/counter target across all 72 champions must resolve cleanly inside CHAMPION_CATALOG.
    assert len(CHAMPION_CATALOG) >= 72
    for champ_name, meta in CHAMPION_CATALOG.items():
        for syn in meta.synergies:
            assert syn in CHAMPION_CATALOG, f"{champ_name} synergy {syn!r} missing from CHAMPION_CATALOG"
        for cnt in meta.counters:
            assert cnt in CHAMPION_CATALOG, f"{champ_name} counter {cnt!r} missing from CHAMPION_CATALOG"

    # Phase 2 ban must penalize already-filled opponent roles and favor open opponent roles.
    series = FearlessSeriesState(best_of=5)
    for slot, side, action in DRAFT_SEQUENCE[:6]:
        series.apply_action(side, action, series.available_champions()[-1])
    series.apply_action("blue", "pick", "Ornn")
    series.apply_action("red", "pick", "K'Sante")
    series.apply_action("red", "pick", "Vi")
    series.apply_action("blue", "pick", "Azir")
    series.apply_action("blue", "pick", "Kai'Sa")
    series.apply_action("red", "pick", "Orianna")
    # Next turn is B7 (red ban) — Blue already filled top, mid, bot (open: jungle, support).
    assert series.current_turn == ("B7", "red", "ban")
    recs = recommend_next_actions(series, opponent_pool={}, top_k=len(CHAMPION_CATALOG))
    assert all(r["roles"] != ["top"] for r in recs[:10])
    top_only = next(r for r in recs if r["roles"] == ["top"])
    sup_only = next(r for r in recs if r["roles"] == ["support"])
    assert top_only["breakdown"]["opp_role_fit"] < 0
    assert sup_only["breakdown"]["opp_role_fit"] > 0

    # POST /api/draft/simulate-series projects all 5 maps without mutating live series state.
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        sim_req = urllib.request.Request(
            f"{base}/api/draft/simulate-series",
            data=json.dumps({"opp": "apex-horizon"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        sim = json.loads(urllib.request.urlopen(sim_req, timeout=5).read())
        assert len(sim["projected_games"]) == 5
        assert sim["final_locked_count"] == 50
        assert sim["available_in_final_draft"] == len(CHAMPION_CATALOG) - 50
        # Live state remains untouched at Game 1 step 0.
        st = json.loads(urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5).read())
        assert st["draft"]["current_game"] == 1 and st["draft"]["step_index"] == 0
        assert "projected_series_score" in sim
        assert sim["projected_series_winner"] in ("blue", "red")
        assert sim["clinch_game"] in (3, 4, 5)
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_v07_flex_role_fit_ban_synergy_seed_locks_and_grid_clamping() -> None:
    # 1. Exact bipartite flex shifting: Rumble (top/mid) + Taliyah (mid/jungle) allow Azir (mid) cleanly!
    series = FearlessSeriesState(best_of=5)
    for _, side, action in DRAFT_SEQUENCE[:6]:
        series.apply_action(side, action, series.available_champions()[-1])
    series.apply_action("blue", "pick", "Rumble")
    series.apply_action("red", "pick", "K'Sante")
    series.apply_action("red", "pick", "Vi")
    series.apply_action("blue", "pick", "Taliyah")
    # P5 is blue pick: Azir is mid-only, yet Rumble->top + Taliyah->jungle + Azir->mid fits with zero clash.
    recs = recommend_next_actions(series, opponent_pool={}, top_k=len(CHAMPION_CATALOG))
    azir_rec = next(r for r in recs if r["champion"] == "Azir")
    assert azir_rec["breakdown"]["role_fit"] > 0

    # 2. Ban synergy denial: when Red has Xayah, banning Rakan gets a positive opp_synergy bonus.
    series_ban = FearlessSeriesState(best_of=5)
    for _, side, action in DRAFT_SEQUENCE[:6]:
        series_ban.apply_action(side, action, series_ban.available_champions()[-1])
    series_ban.apply_action("blue", "pick", "Ornn")
    series_ban.apply_action("red", "pick", "Xayah")
    series_ban.apply_action("red", "pick", "Vi")
    series_ban.apply_action("blue", "pick", "Azir")
    series_ban.apply_action("blue", "pick", "Kai'Sa")
    series_ban.apply_action("red", "pick", "Orianna")
    # B7 is red ban; advance to B8 (blue ban) to test denying Red's Rakan synergy.
    series_ban.apply_action("red", "ban", "Alistar")
    assert series_ban.current_turn == ("B8", "blue", "ban")
    ban_recs = recommend_next_actions(series_ban, opponent_pool={}, top_k=len(CHAMPION_CATALOG))
    rakan_ban = next(r for r in ban_recs if r["champion"] == "Rakan")
    assert rakan_ban["breakdown"]["opp_synergy"] > 0

    # 3. Spatial coordinate clamping & first_baron_rate in GridScoutingStore.
    store = GridScoutingStore(":memory:")
    sample_with_oob = json.dumps(
        {
            "seriesId": "oob-1",
            "sequenceNumber": 1,
            "seriesState": {
                "includesFullState": True,
                "teams": [{"id": "t1", "name": "Team One"}, {"id": "t2", "name": "Team Two"}],
                "games": [{"number": 1, "winnerTeamId": "t1"}],
            },
            "events": [
                {
                    "type": "team-slain-baron",
                    "gameNumber": 1,
                    "gameClockSec": 1350,
                    "actor": {"teamId": "t1", "side": "blue"},
                    "target": {"name": "Baron Nashor"},
                },
                {
                    "type": "player-position-sampled",
                    "gameNumber": 1,
                    "gameClockSec": 200,
                    "actor": {"teamId": "t1", "side": "blue", "playerId": "p1", "role": "jungle"},
                    "target": {"position": {"x": -500, "y": 99999}},
                },
            ],
        }
    )
    store.ingest_jsonl_lines([sample_with_oob])
    macro = store.get_team_macro_profile("t1")
    assert macro["first_baron_rate"] == 1.0
    assert macro["sample_points"][0]["x"] == 0.0
    assert macro["sample_points"][0]["y"] == 15000.0
    store.close()

    # 4. HTTP endpoints: POST /api/draft/seed-locks, strict best_of validation, download=1, non-dict JSONL 400.
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        seed_req = urllib.request.Request(
            f"{base}/api/draft/seed-locks",
            data=json.dumps({"champions": ["Azir", "Vi", "K'Sante"], "current_game": 3}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        seeded = json.loads(urllib.request.urlopen(seed_req, timeout=5).read())
        assert seeded["draft"]["current_game"] == 3
        assert seeded["draft"]["locked_count"] == 3

        # Boolean or unsupported best_of must fail with 400.
        for bad_bo in (True, 4, 7):
            bad_req = urllib.request.Request(
                f"{base}/api/draft/reset",
                data=json.dumps({"best_of": bad_bo}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as bo_err:
                urllib.request.urlopen(bad_req, timeout=5)
            assert bo_err.value.code == 400

        # Non-object JSONL line must return 400.
        arr_ingest = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=json.dumps({"jsonl": "[1, 2, 3]"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as arr_err:
            urllib.request.urlopen(arr_ingest, timeout=5)
        assert arr_err.value.code == 400

        # Series JSON download attachment header.
        dl_resp = urllib.request.urlopen(f"{base}/api/export/series?download=1", timeout=5)
        assert "fearlesscoach-series.json" in (dl_resp.headers.get("Content-Disposition") or "")
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_v08_grid_series_sync_and_name_hydration() -> None:
    # 1. Team names upgrade cleanly when an event arrives before includesFullState snapshot.
    store = GridScoutingStore(":memory:")
    bare_event = json.dumps(
        {
            "seriesId": "late-meta-bo5",
            "sequenceNumber": 1,
            "events": [
                {
                    "type": "team-banned-character",
                    "gameNumber": 1,
                    "gameClockSec": 0,
                    "actor": {"teamId": "c9-main", "side": "blue"},
                    "target": {"name": "Maokai"},
                }
            ],
        }
    )
    late_snapshot = json.dumps(
        {
            "seriesId": "late-meta-bo5",
            "sequenceNumber": 2,
            "seriesState": {
                "includesFullState": True,
                "tournament": "LTA Playoffs",
                "format": "Bo5",
                "teams": [{"id": "c9-main", "name": "Cloud9 Kia"}, {"id": "tl-main", "name": "Team Liquid"}],
                "games": [
                    {"number": 1, "winnerTeamId": "c9-main"},
                    {"number": 2, "clockSec": 0},
                ],
            },
            "events": [
                {
                    "type": "team-picked-character",
                    "gameNumber": 1,
                    "gameClockSec": 0,
                    "actor": {"teamId": "c9-main", "side": "blue", "playerId": "c9-mid"},
                    "target": {"name": "Azir", "role": "mid"},
                },
                {
                    "type": "team-picked-character",
                    "gameNumber": 1,
                    "gameClockSec": 0,
                    "actor": {"teamId": "tl-main", "side": "red", "playerId": "tl-sup"},
                    "target": {"name": "Rell", "role": "support"},
                },
                # Game 2 active draft: B1 + ! undo + B1 + B2
                {
                    "type": "team-banned-character",
                    "gameNumber": 2,
                    "gameClockSec": 0,
                    "actor": {"teamId": "c9-main", "side": "blue"},
                    "target": {"name": "Teemo"},
                },
                {
                    "type": "team-!banned-character",
                    "gameNumber": 2,
                    "gameClockSec": 0,
                    "actor": {"teamId": "c9-main", "side": "blue"},
                    "target": {"name": "Teemo"},
                },
                {
                    "type": "team-banned-character",
                    "gameNumber": 2,
                    "gameClockSec": 0,
                    "actor": {"teamId": "c9-main", "side": "blue"},
                    "target": {"name": "Vi"},
                },
                {
                    "type": "team-banned-character",
                    "gameNumber": 2,
                    "gameClockSec": 0,
                    "actor": {"teamId": "tl-main", "side": "red"},
                    "target": {"name": "Orianna"},
                },
            ],
        }
    )
    store.ingest_jsonl_lines([bare_event, late_snapshot])
    series_rows = store.list_series()
    assert len(series_rows) == 1
    assert series_rows[0]["blue_team_name"] == "Cloud9 Kia"
    assert series_rows[0]["red_team_name"] == "Team Liquid"

    snap = store.get_series_draft_snapshot("late-meta-bo5")
    assert snap is not None
    hydrated = FearlessSeriesState.from_grid_snapshot(snap)
    assert hydrated.best_of == 5
    assert hydrated.current_game == 2
    assert hydrated.series_score == {"blue": 1, "red": 0}
    assert hydrated.series_locked_picks == ["Azir", "Rell"]
    assert hydrated.current_bans == {"blue": ["Vi"], "red": ["Orianna"]}
    assert hydrated.current_turn == ("B3", "blue", "ban")
    store.close()

    # 2. HTTP GET /api/series and POST /api/grid/sync-series (+ 404 on unknown series).
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        health = json.loads(urllib.request.urlopen(f"{base}/healthz", timeout=5).read())
        assert health["version"] == "0.9.0"

        ingest_req = urllib.request.Request(
            f"{base}/api/grid/ingest",
            data=json.dumps({"jsonl": "\n".join([bare_event, late_snapshot])}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(ingest_req, timeout=5).read()

        listed = json.loads(urllib.request.urlopen(f"{base}/api/series", timeout=5).read())
        assert any(s["series_id"] == "late-meta-bo5" for s in listed["series"])

        sync_req = urllib.request.Request(
            f"{base}/api/grid/sync-series",
            data=json.dumps({"series_id": "late-meta-bo5"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        synced = json.loads(urllib.request.urlopen(sync_req, timeout=5).read())
        assert synced["draft"]["current_game"] == 2
        assert synced["draft"]["blue_team"] == "Cloud9 Kia"
        assert synced["draft"]["series_locked_picks"] == ["Azir", "Rell"]
        assert synced["draft"]["current_turn"]["slot"] == "B3"

        miss_req = urllib.request.Request(
            f"{base}/api/grid/sync-series",
            data=json.dumps({"series_id": "does-not-exist"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as miss_err:
            urllib.request.urlopen(miss_req, timeout=5)
        assert miss_err.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()


def test_v09_contested_comfort_delta_prob_side_swap_sync_and_head() -> None:
    # 1. Contested comfort picks & brief section.
    blue_pool = {
        "mid": [{"champion": "Azir", "picks": 4, "wins": 3, "win_rate": 0.75}],
        "support": [{"champion": "Rell", "picks": 3, "wins": 2, "win_rate": 0.67}],
    }
    red_pool = {
        "mid": [{"champion": "Azir", "picks": 5, "wins": 4, "win_rate": 0.8}],
        "support": [{"champion": "Rell", "picks": 2, "wins": 1, "win_rate": 0.5}],
    }
    contested = analyze_contested_comfort(blue_pool, red_pool, {"Azir"})
    assert [c["champion"] for c in contested] == ["Rell"]

    # 2. Pick recommendations expose delta_win_prob and exact assigned_role; bans keep 0.0 / None.
    series = FearlessSeriesState(best_of=5)
    ban_recs = recommend_next_actions(series, opponent_pool=red_pool, top_k=3, ally_pool=blue_pool)
    assert all(r["delta_win_prob"] == 0.0 and r["assigned_role"] is None for r in ban_recs)
    for _, side, action in DRAFT_SEQUENCE[:6]:
        series.apply_action(side, action, series.available_champions()[-1])
    pick_recs = recommend_next_actions(series, opponent_pool=red_pool, top_k=5, ally_pool=blue_pool)
    assert any(r["delta_win_prob"] != 0.0 for r in pick_recs)
    assert all(r["assigned_role"] in ("top", "jungle", "mid", "bot", "support") for r in pick_recs)

    brief = export_scouting_brief(
        series,
        "Apex Horizon",
        {
            "games_analyzed": 2,
            "win_rate": 0.5,
            "first_dragon_rate": 0.5,
            "first_voidgrub_rate": 0.5,
            "first_tower_rate": 0.5,
            "early_jungle_proximity": {"top_pct": 50.0, "mid_pct": 25.0, "bot_pct": 25.0},
        },
        [],
        pick_recs,
        contested_comfort=contested,
    )
    assert "Contested Comfort Priorities" in brief and "Rell" in brief

    # 3. GRID per-game side-swap hydration in Game 2 & completed-series guard.
    store = GridScoutingStore(":memory:")
    swap_lines = [
        json.dumps(
            {
                "seriesId": "swap-bo3",
                "sequenceNumber": 1,
                "seriesState": {
                    "includesFullState": True,
                    "tournament": "LTA Playoffs",
                    "format": "Bo3",
                    "teams": [{"id": "team-a", "name": "Alpha"}, {"id": "team-b", "name": "Beta"}],
                    "games": [{"number": 1, "winnerTeamId": "team-a"}, {"number": 2, "clockSec": 0}],
                },
                "events": [
                    {
                        "type": "team-picked-character",
                        "gameNumber": 1,
                        "gameClockSec": 0,
                        "actor": {"teamId": "team-a", "side": "blue", "playerId": "a-mid"},
                        "target": {"name": "Orianna", "role": "mid"},
                    },
                    {
                        "type": "team-banned-character",
                        "gameNumber": 2,
                        "gameClockSec": 0,
                        "actor": {"teamId": "team-b", "side": "blue"},
                        "target": {"name": "Azir"},
                    },
                    {
                        "type": "team-banned-character",
                        "gameNumber": 2,
                        "gameClockSec": 0,
                        "actor": {"teamId": "team-a", "side": "red"},
                        "target": {"name": "Vi"},
                    },
                ],
            }
        )
    ]
    store.ingest_jsonl_lines(swap_lines)
    snap = store.get_series_draft_snapshot("swap-bo3")
    assert snap is not None
    assert snap["blue_team_id"] == "team-b" and snap["blue_team"] == "Beta"
    assert snap["red_team_id"] == "team-a" and snap["red_team"] == "Alpha"
    assert snap["is_series_complete"] is False
    hydrated = FearlessSeriesState.from_grid_snapshot(snap)
    assert hydrated.blue_team == "Beta" and hydrated.red_team == "Alpha"
    assert hydrated.series_score == {"blue": 0, "red": 1}

    prep = build_head_to_head_prep(
        "Alpha",
        "Beta",
        store.get_team_macro_profile("team-a"),
        store.get_team_macro_profile("team-b"),
        blue_pool,
        red_pool,
        set(),
    )
    assert prep["contested_comfort"] and prep["insights"]
    store.close()

    # 4. HTTP GET /api/matchup-prep + HEAD probes.
    server, app = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        head_req = urllib.request.Request(f"{base}/healthz", method="HEAD")
        head_resp = urllib.request.urlopen(head_req, timeout=5)
        assert head_resp.status == 200
        assert head_resp.read() == b""

        prep_res = json.loads(urllib.request.urlopen(f"{base}/api/matchup-prep?opp=apex-horizon", timeout=5).read())
        assert "contested_comfort" in prep_res and "blue" in prep_res and "red" in prep_res
        st_res = json.loads(urllib.request.urlopen(f"{base}/api/state?opp=apex-horizon", timeout=5).read())
        assert "contested_comfort" in st_res
    finally:
        server.shutdown()
        server.server_close()
        app.store.close()
