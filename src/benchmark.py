"""Offline Bo5 replay benchmark, independent of the engine's role solver."""

from itertools import permutations
import json
from time import perf_counter

from src.fearless_engine import CHAMPION_CATALOG, ROLES_ORDER, FearlessSeriesState, simulate_series_drafts
from src.grid_ingest import GridScoutingStore, generate_sample_series_jsonl


def covers_all_roles(picks: list[str]) -> bool:
    """Try all 5! lineups, without consulting the recommender's assignments."""
    return len(set(picks)) == len(picks) == len(ROLES_ORDER) and any(
        all(role in CHAMPION_CATALOG[champ].roles for champ, role in zip(picks, roles))
        for roles in permutations(ROLES_ORDER)
    )


def run_benchmark() -> dict[str, object]:
    store = GridScoutingStore()
    state = FearlessSeriesState()
    try:
        store.ingest_jsonl_lines(generate_sample_series_jsonl())
        blue = store.get_team_champion_pool(state.blue_team_id)
        red = store.get_team_champion_pool(state.red_team_id)
    finally:
        store.close()

    results = {}
    elapsed = 0.0
    for label, left, right in (("sample", blue, red), ("reversed", red, blue), ("unscouted", {}, {})):
        start = perf_counter()
        games = simulate_series_drafts(state, left, right)["projected_games"]
        elapsed += perf_counter() - start
        lineups = [game[key] for game in games for key in ("blue_picks", "red_picks")]
        results[label] = {
            "lineups": len(lineups),
            "five_role_lineups": sum(map(covers_all_roles, lineups)),
            "unique_picks": len({champ for picks in lineups for champ in picks}),
        }
    return {"scenarios": results, "simulation_ms": round(elapsed * 1000, 2)}


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
