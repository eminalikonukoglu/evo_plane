"""W12.12: her gövde kendi uçuş yasasını arar; yasa görülmemiş uçuşta doğrulanır."""

from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from orchestrator import landing_evolution as landing
from orchestrator import w12_loop
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
from tests.test_w12_d3_loop import fake_synthesize, run_fake

KEY = "p3_speed_margin_kt"
SPAN = landing.LANDING_BOUNDS[KEY][1] - landing.LANDING_BOUNDS[KEY][0]


def _law(**changes: float) -> dict[str, float]:
    return {**landing.landing_law_of(DEFAULT_AUTOPILOT_DEF), **changes}


def _row(scenario: dict[str, Any], *, fuel: float = 1000.0, **changes: Any) -> dict[str, Any]:
    return {
        "scenario_id": scenario["scenario_id"], "outcome": "full_success",
        "failure_reasons": [], "max_g_land": 1.8, "td_speed_error_kt": 6.0,
        "speed_track_rms_kt": 80.0, "fuel_route_kg": fuel, **changes,
    }


def _hard(scenario: dict[str, Any], fuel: float) -> dict[str, Any]:
    return _row(
        scenario, fuel=fuel, outcome="failure", failure_reasons=["hard_landing"], max_g_land=3.4
    )


def _fly(calls: list[tuple[int, int]], *, exam_fails: bool = False) -> Any:
    """Yalnız ``KEY`` ayarı büyüdükçe hız sapması düşen, biraz fazla yakan sahte uçuş.

    Bugünkü ayar hız sınırını (+%10) aşar; ötekilerin hiçbir etkisi yoktur.
    """

    def fly(configs: Any, scenarios: Any, **_: Any) -> dict[str, list[dict[str, Any]]]:
        calls.append((len(configs), len(scenarios)))
        out: dict[str, list[dict[str, Any]]] = {}
        for config in configs:
            if config["candidate_id"] == landing.REFERENCE:
                out[landing.REFERENCE] = [_row(item) for item in scenarios]
                continue
            moved = (config["autopilot_def"]["energy_guidance"][KEY] - _law()[KEY]) / SPAN
            fuel, speed = 900.0 + 20.0 * moved, 90.0 - 40.0 * moved
            bad = exam_fails and moved != 0.0 and len(scenarios) == landing.VERIFY_SCENARIOS
            out[config["candidate_id"]] = [
                _hard(item, fuel)
                if bad and index % 5 == 1
                else _row(item, fuel=fuel, speed_track_rms_kt=speed)
                for index, item in enumerate(scenarios)
            ]
        return out

    return fly


def _evolve(fly: Any, *names: str, effects: Any = None) -> dict[str, Any]:
    targets = [
        {"name": name, "aircraft_def": {}, "autopilot_def": DEFAULT_AUTOPILOT_DEF}
        for name in names or ("a",)
    ]
    return landing.evolve_laws(
        targets, ({}, DEFAULT_AUTOPILOT_DEF),
        search_seed=2200, verify_seed=3200, fly=fly, effects=effects,
    )


def test_search_pool_balances_failure_kinds_in_every_stage() -> None:
    pool = landing.search_scenarios(2201)
    assert len({item["scenario_id"] for item in pool}) == landing.SEARCH_SCENARIOS
    for part, count in ((pool, 5), (pool[: landing.DESIGN_SCENARIOS], 3)):
        kinds = Counter((item.get("failure") or {}).get("type") for item in part)
        assert set(kinds.values()) == {count} and len(kinds) == len(landing.FAILURE_KINDS)


def test_search_and_exam_seeds_do_not_overlap() -> None:
    top = 42 * w12_loop.LANDING_SEED_OFFSET_STRIDE + w12_loop.W12_MAX_GENERATIONS
    assert w12_loop.LANDING_SELECT_SEED_BASE + top <= w12_loop.LANDING_VERIFY_SEED_BASE
    assert w12_loop.LANDING_VERIFY_SEED_BASE + top <= w12_loop.W12_CONFIRM_SEED_BASE
    assert w12_loop.LANDING_SELECT_SEED_BASE > w12_loop.W12_PRESCREEN_SEED_MAX


@pytest.mark.parametrize(
    ("changes", "worse"),
    [
        ({"fuel_route_kg": 990.0}, False),
        ({"fuel_route_kg": 1010.0}, True),
        ({"max_g_land": 2.9}, True),
        ({"td_speed_error_kt": -16.0}, True),
        ({"speed_track_rms_kt": 88.0}, True),
        ({"outcome": "failure"}, True),
    ],
)
def test_score_rewards_fuel_and_charges_every_safety_measure(changes: Any, worse: bool) -> None:
    pool = landing.search_scenarios(2201)
    base = [_row(item) for item in pool]
    changed = landing.score_law([_row(item) | changes for item in pool], base, len(pool))
    assert (changed > landing.score_law(base, base, len(pool))) is worse


def test_missing_or_broken_flights_never_score() -> None:
    pool = landing.search_scenarios(2201)
    base = [_row(item) for item in pool]
    broken = [*base[:-1], {**base[-1], "infra_failure": True}]
    for rows in (base[:-1], broken):
        assert landing.score_law(rows, base, len(pool)) == landing.NO_SCORE


def test_search_moves_only_the_setting_that_matters_and_verifies_it() -> None:
    calls: list[tuple[int, int]] = []
    result = _evolve(_fly(calls), "a", "b")
    for law in result["laws"].values():
        assert law["accepted"] and law["verify"]["ok"]
        assert law["current"]["vetoes"] == ["hiz_takibi_yetersiz"]
        assert set(law["changes"]) == {KEY} and law["law"][KEY] > _law()[KEY]
        assert law["fuel_pct"] < 1.0
    assert calls[1] == (24, landing.DESIGN_SCENARIOS)
    assert calls[-1] == (5, landing.VERIFY_SCENARIOS)
    assert result["flights"] == result["budget"] == sum(n * m for n, m in calls)
    assert _evolve(_fly([]), "a", "b") == result


def test_known_effects_skip_the_design_flights() -> None:
    first = _evolve(_fly([]))
    calls: list[tuple[int, int]] = []
    again = _evolve(_fly(calls), effects=first["effects"])
    assert all(configs < 24 for configs, _ in calls)
    assert again["laws"]["a"]["accepted"] and again["effects"] == first["effects"]


def test_design_measures_every_setting_independently() -> None:
    design = landing._design()
    count = len(landing.LANDING_BOUNDS)
    assert design.shape == (24, count)
    assert np.array_equal(design.T @ design, 24.0 * np.eye(count))
    truth = np.zeros((count, 6))
    truth[2, 0], truth[5, 3] = 4.0, -7.0
    points = 0.5 + landing.STEP * design
    noise = np.random.default_rng(0).normal(0.0, 0.01, (24, 6))
    found = landing._law_effects(points, points @ truth + noise)
    assert found[2, 0] == pytest.approx(4.0, abs=0.1)
    assert found[5, 3] == pytest.approx(-7.0, abs=0.1)
    assert np.count_nonzero(np.abs(found) > 0.1) == 2


def test_law_that_fails_the_unseen_exam_is_rejected() -> None:
    result = _evolve(_fly([], exam_fails=True))
    law = result["laws"]["a"]
    assert law["search"]["best"] < law["search"]["current"]
    assert not law["accepted"] and "hard_landing_artisi" in law["verify"]["vetoes"]
    assert law["law"] == _law()


def test_missing_exam_flights_are_reported() -> None:
    result = _evolve(lambda *_a, **_k: {})
    assert not result["laws"]["a"]["accepted"]
    assert result["infra_reasons"] == ["a:eksik_ucus"]


def _exam(change: Any, *, search: Any = None) -> dict[str, Any]:
    """Uçuş satırlarını bozarak arar: ``change`` sınavda, ``search`` aramada çalışır."""
    base = _fly([])

    def fly(configs: Any, scenarios: Any, **_: Any) -> dict[str, list[dict[str, Any]]]:
        out = base(configs, scenarios)
        edit = change if len(scenarios) == landing.VERIFY_SCENARIOS else search
        return {key: edit(key, rows) if edit else rows for key, rows in out.items()}

    return _evolve(fly)


def test_current_law_is_kept_when_its_exam_flights_are_missing() -> None:
    result = _exam(lambda key, rows: rows[1:] if key == "a|0" else rows)
    law = result["laws"]["a"]
    assert law["changes"] and law["verify"]["ok"]
    assert not law["accepted"] and law["law"] == _law()
    assert result["infra_reasons"] == ["a:eksik_ucus"]


def test_exam_needs_the_same_scenarios_and_measured_fuel() -> None:
    def foreign(key: str, rows: Any) -> Any:
        if key != "a|1":
            return rows
        return [
            {**row, "scenario_id": f"yabanci-{i}"} if i % 2 else row for i, row in enumerate(rows)
        ]

    def no_fuel(key: str, rows: Any) -> Any:
        return [{**row, "fuel_route_kg": None} for row in rows] if key == "a|1" else rows

    for change in (foreign, no_fuel):
        law = _exam(change)["laws"]["a"]
        assert not law["verify"]["ok"] and not law["accepted"]


def test_safe_law_without_a_real_gain_is_rejected() -> None:
    def neutral(key: str, rows: Any) -> Any:
        return [{**row, "speed_track_rms_kt": 80.0, "fuel_route_kg": 900.0} for row in rows]

    law = _exam(neutral)["laws"]["a"]
    assert law["current"]["ok"] and law["verify"]["ok"] and law["changes"]
    assert not law["accepted"]


def test_missing_search_flights_are_reported() -> None:
    result = _exam(None, search=lambda _key, _rows: [])
    assert not result["laws"]["a"]["accepted"]
    assert result["flights"] < result["budget"]
    assert result["infra_reasons"] == ["arama:eksik_ucus"]


def _pair(index: int, change: float, *, promising: bool = True, law: Any = None) -> dict[str, Any]:
    return {
        "index": index, "promising": promising, "law": law,
        "screening": {"fuel_rel_delta": change},
    }


def _verified(accepted: bool, current_ok: bool, fuel_pct: float = -1.0) -> dict[str, Any]:
    return {"accepted": accepted, "current": {"ok": current_ok}, "fuel_pct": fuel_pct}


def test_confirmation_gets_the_best_airframe_and_law_pair() -> None:
    plain = _pair(0, -0.03)
    rescued = _pair(1, -0.05, promising=False, law=_verified(True, False, 0.5))
    unsafe = _pair(2, -0.09, law=_verified(False, False))
    assert w12_loop._best_pair([plain, rescued, unsafe]) is rescued
    assert w12_loop._best_pair([plain, unsafe]) is plain
    assert w12_loop._best_pair([unsafe, _pair(3, -0.02, promising=False)]) is None
    assert w12_loop._best_pair([]) is None


def _w12_synthesize(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
    result = fake_synthesize(aircraft_def, base_autopilot, seed=seed)
    if result["ok"]:
        result["autopilot_def"] = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    return result


def _run(root: Path, **options: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    report, _ = run_fake(root, synthesize_fn=_w12_synthesize, **options)
    path = root / w12_loop.W12_STATE_FILENAME
    return report, json.loads(path.read_text(encoding="utf-8"))


def test_loop_promotes_pair_and_passes_its_law_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Terfi eden çift kendi yasasını taşır; sonraki nesil aramaya ondan başlar."""
    monkeypatch.setattr(w12_loop, "_prescreen_candidates", _fly([]))
    options = {"count": 20, "base_seed": 43, "landing_evolution": True}
    report, state = _run(tmp_path / "a", n_generations=2, **options)
    assert report["errors"] == []
    first = state["generations"][0]
    chosen = next(c for c in first["candidates"] if c["candidate_id"] == first["selected_candidate_id"])
    assert first["promoted"] and chosen["law"]["accepted"]
    assert first["confirmation"]["baseline"] == "champion_pair"
    assert 1 <= len(first["landing"]["laws"]) <= w12_loop.LAW_TARGETS
    own = landing.landing_law_of(state["champion"]["autopilot_def"])
    assert own != _law() and state["law_effects"] is not None
    assert any(landing.landing_law_of(e["autopilot_def"]) != _law() for e in state["archive"])
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())
    # Kesilip sürdürülen koşu aynı çifte ulaşır.
    _run(tmp_path / "b", n_generations=1, **options)
    path = tmp_path / "b" / w12_loop.W12_STATE_FILENAME
    partial = json.loads(path.read_text(encoding="utf-8"))
    partial["params"]["n_generations"] = 2
    partial["stopped_reason"] = "time_budget"
    path.write_text(json.dumps(partial), encoding="utf-8")
    _, resumed = _run(tmp_path / "b", resume=True)
    assert resumed["champion"]["autopilot_def"] == state["champion"]["autopilot_def"]


def test_infra_failure_in_law_search_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(w12_loop, "_prescreen_candidates", lambda *_a, **_k: {})
    report, _ = _run(tmp_path, n_generations=1, count=20, base_seed=43, landing_evolution=True)
    assert {item["stage"] for item in report["errors"]} == {"landing"}


def test_candidate_budget_favours_sources_that_promote() -> None:
    cma = w12_loop._new_cma([0.5] * w12_loop.CMA_DIM)
    archive = [{"fingerprint": f"fp-{i}", "x": [0.1 * i] * w12_loop.CMA_DIM} for i in range(6)]
    specs = w12_loop._sample_candidate_genomes(cma, archive, 1, 43)
    assert Counter(spec["source"] for spec in specs) == {"cma": 4, "archive": 5, "diversity": 1}
    assert len(specs) == w12_loop.CANDIDATES_PER_GENERATION
    assert len(specs) + w12_loop.GUIDED_CANDIDATES == 22
    before = list(cma.mean)
    cma.tell([spec["x"] for spec in specs[:4]], [3.0, 1.0, 2.0, 4.0])
    assert list(cma.mean) != before


def test_wing_area_can_reach_twenty_square_metres() -> None:
    assert w12_loop.W12_GENE_BOUNDS["wing_area_m2"][0] == 20.0
    assert w12_loop.decode_x([0.0] * w12_loop.CMA_DIM)["wing_area_m2"] == 20.0
