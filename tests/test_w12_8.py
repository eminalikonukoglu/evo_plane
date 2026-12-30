"""W12.8: varsayılan otopilot, tırmanış yasası ve AeroSandbox yönlendirmesi."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from orchestrator import w12_loop
from px4_twin.controller import _EG_DEFAULTS, _LOOP_PARAM_DEFAULTS, KT2FPS, PX4Twin
from px4_twin.synthesis import (
    _CLIMB_LAW_CANDIDATES,
    _GAIN_START,
    _LOOP_CANDIDATE_BY_ID,
    _ROBUST_LOOP_ID,
    CLIMB_PARAMS,
    _pool_speed_rms,
    _start_eg,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF


def test_default_autopilot_matches_synthesis_start() -> None:
    """Varsayılan otopilot, sentezin başlangıç noktasıyla aynı kalır.

    Üç istisna W12.10 alçalma hız tavanı ile temas batışı ve W12.11 yaklaşma
    sığlaştırmasıdır: etkileri kıyas uçağına (KAPI 4 tabanı) eklenmez, yoksa evrimin kazancı olduğundan
    büyük görünür.
    """
    parsed = PX4Twin.from_definition(DEFAULT_AUTOPILOT_DEF)._eg
    start = {**_EG_DEFAULTS, **_start_eg()}
    assert start.pop("p3_speed_margin_kt") == 200.0
    assert parsed.pop("p3_speed_margin_kt") == 150.0
    assert start.pop("flare_td_sink_fps") == 1.6
    assert parsed.pop("flare_td_sink_fps") == 2.0
    assert start.pop("p5_flat_agl_hi_ft") == 950.0
    assert parsed.pop("p5_flat_agl_hi_ft") == 1100.0
    assert parsed == start
    assert all(parsed[key] == 0.0 for key in CLIMB_PARAMS)
    robust = _LOOP_CANDIDATE_BY_ID[_ROBUST_LOOP_ID]
    assert DEFAULT_AUTOPILOT_DEF["loop_structure"] == robust["structure"]
    gains = DEFAULT_AUTOPILOT_DEF["gains"]
    assert {key: gains[key] for key in _GAIN_START} == _GAIN_START
    for key in robust["loop_params"]:
        assert gains[key] == _LOOP_PARAM_DEFAULTS[key]


def _throttle(vc_kt: float, phase: int, **climb: float) -> float:
    definition = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    definition["energy_guidance"].update(climb)
    twin = PX4Twin.from_definition(definition)
    state = {
        "t": 30.0, "phase": float(phase), "alt": 3000.0, "agl": 3000.0,
        "vt": vc_kt * KT2FPS, "vc": vc_kt * KT2FPS, "hdot": 50.0,
        "phi": 0.0, "theta": 0.1, "psi": 0.0,
    }
    out: dict[str, float] = {}
    for step in range(300):
        out = twin.step({**state, "t": 30.0 + 0.01 * step}, 0.01)
    return out["fcs/throttle-cmd-norm"]


def test_takeoff_cap_cuts_throttle_only_above_cap() -> None:
    """Tavanın altında ve kapalıyken gaz değişmez; tavan + bant üstünde kesilir."""
    law = {"takeoff_vc_cap_kt": 350.0}
    assert _throttle(300.0, 0, **law) == _throttle(300.0, 0)
    assert _throttle(500.0, 0) == pytest.approx(0.5)
    assert _throttle(500.0, 0, **law) == pytest.approx(0.0, abs=1e-6)
    # Tavan yalnız kalkış fazındadır.
    for phase in (1, 2):
        assert _throttle(500.0, phase, **law) == _throttle(500.0, phase)


def test_climb_speed_target_replaces_profile_target_only_in_climb() -> None:
    law = {"climb_speed_kt": 450.0}
    assert _throttle(420.0, 1, **law) > _throttle(420.0, 1)
    assert _throttle(420.0, 2, **law) == _throttle(420.0, 2)


def test_climb_candidates_stay_inside_mission_limits() -> None:
    """Hızla yakıt satın alınmaz: tavan ≤ 350 KCAS, hedef < seyir 450 KTAS."""
    assert all(cap <= 350.0 and speed < 450.0 for cap, speed in _CLIMB_LAW_CANDIDATES)


def test_pool_speed_rms_is_median_and_missing_is_none() -> None:
    def pool(*values: Any) -> dict[str, Any]:
        flights = {str(i): {"speed_track_rms_kt": v} for i, v in enumerate(values)}
        return {"flights": flights}

    assert _pool_speed_rms(pool(70.0, 90.0, 80.0)) == pytest.approx(80.0)
    assert _pool_speed_rms(pool(None, float("nan"))) is None


def _fake_map(calls: list[int]) -> Any:
    def run(_func: Any, tasks: list[tuple[dict[str, Any], list[float]]]) -> list[Any]:
        calls.append(len(tasks))
        return [
            (x, None if x[0] > 0.95 else 2.0 + sum(x), f"fp-{sum(x):.9f}")
            for _parent, x in tasks
        ]

    return run


def test_guided_genomes_pick_low_fuel_distinct_and_deterministic() -> None:
    from airframe.definition import AircraftDefinition

    champion = AircraftDefinition.example().to_dict()
    calls: list[int] = []
    kwargs = {"pool_size": 48, "workers": 1, "map_fn": _fake_map(calls)}
    first = w12_loop._guided_genomes(champion, set(), 11, **kwargs)
    assert calls == [32, 16]
    assert len(first) == w12_loop.GUIDED_CANDIDATES
    fuels = [fuel for _x, fuel in first]
    assert fuels == sorted(fuels)
    assert first == w12_loop._guided_genomes(champion, set(), 11, **kwargs)
    # Görülmüş parmak izi seçilmez.
    best_fp = f"fp-{sum(first[0][0]):.9f}"
    again = w12_loop._guided_genomes(champion, {best_fp}, 11, **kwargs)
    assert first[0][0] not in [x for x, _fuel in again]
    # Tahmin üretilemezse çekirdek adaylarla devam edilir.
    assert w12_loop._pick_guided([([0.5] * 11, None, None)], set(), 6) == []


def test_guided_safety_model_learns_from_prescreen_history() -> None:
    """Küçük kanat (x[1] küçük) ön elemede kaldıysa ucuz ama riskli gövde seçilmez."""
    generations = [
        {
            "candidates": [
                {
                    "x": [0.5, i / 19.0] + [0.5] * 9,
                    "prescreen": {"flights": 12, "full_rate": 1.0 if i >= 8 else 0.5},
                }
                for i in range(20)
            ]
            + [{"x": [0.5] * 11, "prescreen": None}]
        }
    ]
    history = w12_loop._prescreen_history(generations)
    assert len(history) == 20
    assert w12_loop._safety_model(history[:15]) is None
    safety = w12_loop._safety_model(history)
    assert safety is not None
    risky, safe = [0.5, 0.05] + [0.5] * 9, [0.5, 0.95] + [0.5] * 9
    assert safety(risky) < w12_loop.GUIDED_SAFE_RATE <= safety(safe)
    predictions = [(risky, 1.0, "ucuz"), (safe, 2.0, "guvenli")]
    assert w12_loop._pick_guided(predictions, set(), 1) == [(risky, 1.0)]
    assert w12_loop._pick_guided(predictions, set(), 1, safety) == [(safe, 2.0)]


@pytest.mark.sim
def test_guided_predict_real_codesign() -> None:
    pytest.importorskip("aerosandbox")
    from airframe.definition import AircraftDefinition

    champion = AircraftDefinition.example().to_dict()
    x = w12_loop.encode_genes(w12_loop.genes_from_definition(champion))
    out_x, fuel, fingerprint = w12_loop._guided_predict((champion, x))
    assert out_x == x and fingerprint
    assert fuel is not None and 0.5 < fuel < 10.0


@pytest.mark.sim
def test_climb_law_saves_fuel_on_equal_distance() -> None:
    """Kazanç ölçüt oyunu değildir: seyir kısaltılıp mesafe eşitlenince de sürer."""
    pytest.importorskip("jsbsim")
    from airframe.definition import AircraftDefinition
    from runner_jsbsim.flight import run_flight
    from scenarios.mission import gen_mission_scenarios

    aircraft = AircraftDefinition.example().to_dict()
    scenario = gen_mission_scenarios(1, 44)[0]
    law = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    law["energy_guidance"].update({"takeoff_vc_cap_kt": 250.0, "climb_speed_kt": 385.0})

    def fly(autopilot: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        return run_flight(item, autopilot, use_twin_commands=True, aircraft_def=aircraft)

    base = fly(DEFAULT_AUTOPILOT_DEF, scenario)
    full = fly(law, scenario)
    shorter = copy.deepcopy(scenario)
    shorter["phases"][2]["duration_s"] -= (
        (full["distance_nm"] - base["distance_nm"]) / 450.0 * 3600.0
    )
    equal = fly(law, shorter)
    assert base["outcome"] == equal["outcome"] == "full_success"
    assert equal["distance_nm"] == pytest.approx(base["distance_nm"], abs=0.2)
    raw = equal["fuel_used_kg"] / base["fuel_used_kg"] - 1.0
    route = full["fuel_route_kg"] / base["fuel_route_kg"] - 1.0
    assert raw < -0.015
    assert raw == pytest.approx(route, abs=0.005)
