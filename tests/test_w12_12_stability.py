"""W12.12: kararlılık eleği uçuş modelinden ölçülür; uzun kanat uçmadan elenmez."""

from __future__ import annotations

import copy

import pytest

from airframe.definition import default_aircraft_definition
from orchestrator import w12_loop
from runner_jsbsim import stability


def _definition(**geometry: float) -> dict:
    data = copy.deepcopy(default_aircraft_definition().to_dict())
    data["geometry"].update(geometry)
    return data


@pytest.mark.sim
def test_baseline_passes_and_measurement_repeats() -> None:
    first = stability.measure_pitch_stability(_definition())
    assert first == stability.measure_pitch_stability(_definition())
    assert first["score"] >= stability.MIN_SCORE
    assert not stability.pitch_stability_reasons(first)


@pytest.mark.sim
def test_aft_cg_and_small_tail_lower_the_score() -> None:
    base = stability.measure_pitch_stability(_definition())
    small_tail = stability.measure_pitch_stability(_definition(tail_volume_ratio=0.45))
    aft = stability.measure_pitch_stability(_definition(tail_volume_ratio=0.45, cg_fraction=0.37))
    assert small_tail["pitch_power"] < base["pitch_power"]
    assert aft["margin"] < small_tail["margin"]
    assert aft["score"] < stability.MIN_SCORE
    assert "flight_stability" in stability.pitch_stability_reasons(aft)[0]


@pytest.mark.sim
def test_measurement_failure_rejects_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: object) -> dict:
        raise RuntimeError("ölçülemedi")

    monkeypatch.setattr(stability, "measure_pitch_stability", broken)
    result = w12_loop._screen_candidate(w12_loop._resolve_screen_fn(None), _definition())
    assert result["ok"] is False
    assert result["raised"] is True


@pytest.mark.sim
def test_loop_screen_records_and_applies_score(monkeypatch: pytest.MonkeyPatch) -> None:
    screen = w12_loop._resolve_screen_fn(None)
    passed = w12_loop._screen_candidate(screen, _definition())
    assert passed["ok"], passed["reasons"]
    assert passed["flight_stability"]["score"] >= stability.MIN_SCORE
    monkeypatch.setattr(stability, "MIN_SCORE", 9.0)
    rejected = w12_loop._screen_candidate(screen, _definition())
    assert rejected["ok"] is False
    assert any(reason.startswith("flight_stability:") for reason in rejected["reasons"])
