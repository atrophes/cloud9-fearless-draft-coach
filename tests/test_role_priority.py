"""Role-first draft decisions and independently checked Bo5 projections."""

import pytest

from src.benchmark import covers_all_roles, run_benchmark
from src.fearless_engine import CHAMPION_CATALOG, FearlessSeriesState, recommend_next_actions


def draft(*picks: str, best_of: int = 5) -> FearlessSeriesState:
    state = FearlessSeriesState(best_of=best_of)
    for champ in ("Vi", "Aatrox", "Jhin", "Kalista", "Xayah", "Leona", *picks):
        _, side, action = state.current_turn
        state.apply_action(side, action, champ)
    return state


def test_flex_move_explained_without_changing_live_draft() -> None:
    state = draft("Rumble", "Ornn", "Sejuani", "Taliyah")
    before = state.to_dict()
    choices = recommend_next_actions(state, top_k=len(CHAMPION_CATALOG))
    azir = next(r for r in choices if r["champion"] == "Azir")
    assert azir["assigned_role"] == "mid" and not azir["role_clash"]
    assert "Taliyah mid -> jungle" in azir["reason"]
    assert state.to_dict() == before


@pytest.mark.parametrize("ban", [False, True])
def test_high_comfort_clash_ranks_below_every_fit(ban: bool) -> None:
    state = draft("Azir", "Ornn", "Sejuani", "Varus")
    if ban:
        state.apply_action("blue", "pick", "Gnar")
        state.apply_action("red", "pick", "Rell")
    pool = {"mid": [{"champion": "Orianna", "picks": 50}]}
    choices = recommend_next_actions(state, pool, top_k=len(CHAMPION_CATALOG), ally_pool=pool)
    clash = next(r for r in choices if r["champion"] == "Orianna")
    assert clash["role_clash"] and clash["assigned_role"] is None
    assert clash["score"] > min(r["score"] for r in choices if not r["role_clash"])
    assert choices == sorted(choices, key=lambda r: (r["role_clash"], -r["score"], r["champion"]))
    assert not recommend_next_actions(state, pool, top_k=1, ally_pool=pool)[0]["role_clash"]
    if not ban:
        assert "Role clash" in clash["reason"]
        state.apply_action("blue", "pick", "Orianna")  # Manual off-role picks stay legal.


def test_already_clashing_composition_can_still_add_coverage() -> None:
    state = draft("Ornn", "Azir", "Orianna")
    state.apply_action("blue", "pick", "Rell")
    state.apply_action("blue", "pick", "Varus")
    assert state.current_turn == ("P6", "red", "pick")
    choice = recommend_next_actions(state, top_k=1)[0]
    assert not choice["role_clash"]
    assert choice["assigned_role"] in {"bot", "support", "top", "jungle"}


def test_flex_squeeze_only_counts_observed_roles() -> None:
    pool = {"top": [{"champion": "Rumble"}], "mid": [{"champion": "Azir"}]}
    state = draft()
    choices = recommend_next_actions(state, pool, top_k=len(CHAMPION_CATALOG))
    rumble = next(r for r in choices if r["champion"] == "Rumble")
    assert rumble["squeeze_targets"] == ["top(1 left)"]
    assert rumble["breakdown"]["pool_squeeze"] == 2.52


@pytest.mark.parametrize("best_of,game,locked,bonus", [
    (5, 1, [], 0.0), (5, 2, ["Ashe"], 0.65), (5, 3, ["Ashe", "Lucian"], 0.85),
    (3, 3, ["Ashe", "Lucian"], 0.0), (5, 5, ["Ashe", "Lucian"], 0.0),
])
def test_series_pinch_restores_bans_and_respects_final_map(best_of, game, locked, bonus) -> None:
    state = draft(best_of=best_of)
    state.seed_series_locks(locked)
    state.current_game = game
    # Jhin is banned now, but returns next map. Repeated pool rows are not extra options.
    pool = {"bot": [{"champion": c} for c in ("Jhin", "Ashe", "Lucian", "Varus", "Varus")]}
    choices = recommend_next_actions(state, pool, top_k=len(CHAMPION_CATALOG))
    varus = next(r for r in choices if r["champion"] == "Varus")
    assert varus["breakdown"]["series_pinch"] == bonus
    assert varus["squeeze_targets"] == [f"bot({3 - len(locked)} left)"]


def test_independent_role_check_rejects_invalid_lineups() -> None:
    assert covers_all_roles(["Rumble", "Taliyah", "Azir", "Varus", "Leona"])
    assert not covers_all_roles(["Rumble", "Taliyah", "Azir", "Varus", "Jhin"])
    assert not covers_all_roles(["Rumble", "Rumble", "Vi", "Varus", "Leona"])
    assert not covers_all_roles(["Vi", "Varus"])


def test_full_bo5_benchmark_role_coverage_and_lockouts() -> None:
    result = run_benchmark()
    assert result["scenarios"] == {
        scenario: {"lineups": 10, "five_role_lineups": 10, "unique_picks": 50}
        for scenario in ("sample", "reversed", "unscouted")
    }
