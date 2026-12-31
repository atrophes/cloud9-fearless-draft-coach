"""Deterministic CLI demonstration & benchmark for FearlessCoach."""

from __future__ import annotations

import json
import time

from src.fearless_engine import (
    CHAMPION_CATALOG,
    FearlessSeriesState,
    analyze_pool_pinches,
    recommend_next_actions,
)
from src.grid_ingest import GridScoutingStore, generate_sample_series_jsonl


def run_demo() -> dict[str, object]:
    store = GridScoutingStore(":memory:")
    lines = generate_sample_series_jsonl()
    ingest = store.ingest_jsonl_lines(lines)

    blue_id = "c9-vanguard"
    opp_id = "apex-horizon"
    blue_pool = store.get_team_champion_pool(blue_id)
    opp_pool = store.get_team_champion_pool(opp_id)
    opp_macro = store.get_team_macro_profile(opp_id)

    series = FearlessSeriesState(
        best_of=5,
        blue_team="Vanguard Five",
        red_team="Apex Horizon",
        blue_team_id=blue_id,
        red_team_id=opp_id,
    )

    # Simulate Game 1 and Game 2 completely using symmetric side-aware recommendations.
    game_summaries = []
    for g in (1, 2):
        while not series.is_game_draft_complete:
            turn = series.current_turn
            assert turn is not None
            _, side, action = turn
            recs = recommend_next_actions(
                series,
                opponent_pool=opp_pool if side == "blue" else blue_pool,
                top_k=1,
                ally_pool=blue_pool if side == "blue" else opp_pool,
            )
            series.apply_action(side, action, recs[0]["champion"])
        game_summaries.append(
            {
                "game": g,
                "blue_picks": list(series.current_picks["blue"]),
                "red_picks": list(series.current_picks["red"]),
            }
        )
        series.advance_game(winner_side="blue" if g == 1 else "red")

    # Now in Game 3, benchmark recommendation throughput & inspect pool pinches.
    t0 = time.perf_counter()
    iters = 500
    top_recs = []
    for _ in range(iters):
        top_recs = recommend_next_actions(series, opponent_pool=opp_pool, top_k=5, ally_pool=blue_pool)
    elapsed = time.perf_counter() - t0
    pinches = analyze_pool_pinches(opp_pool, series.unavailable_champions())

    store.close()
    return {
        "catalog_size": len(CHAMPION_CATALOG),
        "series_score": series.series_score,
        "ingest_summary": {
            "series_count": ingest.series_count,
            "games_count": ingest.games_count,
            "draft_actions_count": ingest.draft_actions_count,
            "undo_actions_count": ingest.undo_actions_count,
            "macro_events_count": ingest.macro_events_count,
            "spatial_samples_count": ingest.spatial_samples_count,
        },
        "opponent_macro_profile": {
            "team_id": opp_macro["team_id"],
            "games_analyzed": opp_macro["games_analyzed"],
            "win_rate": opp_macro["win_rate"],
            "first_dragon_rate": opp_macro["first_dragon_rate"],
            "first_voidgrub_rate": opp_macro["first_voidgrub_rate"],
            "early_jungle_proximity": opp_macro["early_jungle_proximity"],
        },
        "game3_fearless_locked_count": len(series.series_locked_picks),
        "game3_pinch_alerts": pinches,
        "game3_b1_top_recommendations": top_recs[:3],
        "recommendation_throughput": {
            "iterations": iters,
            "elapsed_ms": round(elapsed * 1000.0, 2),
            "recs_per_sec": round(iters / max(elapsed, 1e-9), 1),
        },
        "completed_games": game_summaries,
    }


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
