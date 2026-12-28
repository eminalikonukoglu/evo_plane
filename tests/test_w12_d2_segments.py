"""W12 D2 A1 — görev parçası koşumu (``runner_jsbsim/segments.py::run_segment``).

Kapsam (plan §4 ortak arayüz + §5 D2):

* 4 parça türü (``takeoff``, ``approach``, ``flare``, ``descent``) sabit anahtar
  kümesi/tipleri ve determinizm (``elapsed_s`` dışı birebir aynı),
* ``descent`` (faz 3→5) ``m44-000000`` ile: temas hızı ~185 kt → taban
  otopilotta ``outcome_ok False`` beklenir; ham metrikler dolu; duvar ~2 s,
* geçersiz ``kind`` → ``ValueError``.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from runner_jsbsim.segments import SEGMENT_KINDS, _segment_spec, run_segment

EXPECTED_KEYS: frozenset[str] = frozenset(
    {
        "ok",
        "kind",
        "duration_s",
        "outcome_ok",
        "touchdown",
        "touchdown_speed_kt",
        "td_speed_error_kt",
        "sink_rate_ms",
        "max_g",
        "fuel_used_kg",
        "distance_nm",
        "fuel_per_nm_kg",
        "speed_track_rms_kt",
        "alt_track_rms_ft",
        "control_saturation_frac",
        "reason",
        "elapsed_s",
        "max_g_land",
        "crashed",
        "go_around",
        "ga_reason",
    }
)


def _strip_elapsed(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "elapsed_s"}


def test_segment_kinds_and_invalid_kind_before_sim() -> None:
    assert SEGMENT_KINDS == ("takeoff", "approach", "flare", "descent")
    for bad in ("cruise", "landing", "TAKEOFF", "", None, 3):
        with pytest.raises(ValueError, match="bilinmeyen segment türü"):
            run_segment(bad, {"scenario_id": "x"}, {}, {})  # type: ignore[arg-type]


def test_segment_spec_shape_without_sim() -> None:
    """``_segment_spec`` IC/başlangıç-zaman kuralları (sim gerekmez)."""
    from scenarios.mission import gen_mission_scenarios

    scenario = gen_mission_scenarios(1, seed=44)[0]
    takeoff = _segment_spec("takeoff", scenario)
    assert takeoff["start_phase"] == 0 and takeoff["start_time_s"] == 0.0
    assert takeoff["ic"] is None
    assert takeoff["end_time_s"] == pytest.approx(50.0)

    approach = _segment_spec("approach", scenario)
    assert approach["start_phase"] == 4 and approach["stop_on_touchdown"] is True
    assert approach["ic"]["ic/h-sl-ft"] == pytest.approx(8000.0)
    assert approach["ic"]["ic/vc-kts"] == pytest.approx(300.0)
    assert approach["ic"]["ic/gamma-deg"] == 0.0
    assert approach["start_time_s"] == pytest.approx(610.0)

    descent = _segment_spec("descent", scenario)
    assert descent["start_phase"] == 3 and descent["stop_on_touchdown"] is True
    assert descent["ic"]["ic/h-sl-ft"] == pytest.approx(22000.0)
    assert descent["ic"]["ic/vc-kts"] == pytest.approx(450.0)
    assert descent["start_time_s"] == pytest.approx(460.0)

    flare = _segment_spec("flare", scenario)
    assert flare["start_phase"] == 5 and flare["stop_on_touchdown"] is True
    assert flare["ic"]["ic/h-sl-ft"] == pytest.approx(90.0)  # 1500 × 0,06
    assert flare["ic"]["ic/vc-kts"] == pytest.approx(200.0)  # 180 + 20
    assert flare["ic"]["ic/gamma-deg"] == pytest.approx(-2.0)
    assert flare["start_time_s"] == pytest.approx(748.0)  # mission_end (760) − 12

    for bad in ("cruise", None):
        with pytest.raises(ValueError, match="bilinmeyen segment türü"):
            _segment_spec(bad, scenario)  # type: ignore[arg-type]


def _assert_metric_types(result: dict[str, Any], kind: str) -> None:
    assert set(result.keys()) == EXPECTED_KEYS
    assert result["ok"] is True
    assert result["kind"] == kind
    assert isinstance(result["duration_s"], float) and result["duration_s"] > 0.0
    assert isinstance(result["outcome_ok"], bool)
    assert isinstance(result["touchdown"], bool)
    assert isinstance(result["crashed"], bool) and isinstance(result["go_around"], bool)
    assert result["reason"] is None or isinstance(result["reason"], str)
    assert isinstance(result["elapsed_s"], float) and result["elapsed_s"] > 0.0
    for key in ("fuel_used_kg", "distance_nm", "fuel_per_nm_kg", "speed_track_rms_kt",
                "alt_track_rms_ft", "max_g"):
        assert isinstance(result[key], (int, float)) and result[key] >= 0.0, key
    assert 0.0 <= result["control_saturation_frac"] <= 1.0
    if result["touchdown"]:
        assert result["touchdown_speed_kt"] > 0.0
        assert isinstance(result["td_speed_error_kt"], float)
        assert result["td_speed_error_kt"] == pytest.approx(
            round(result["touchdown_speed_kt"] - 150.0, 2), abs=0.11
        )
        assert result["sink_rate_ms"] is not None and result["sink_rate_ms"] >= 0.0
        assert result["max_g_land"] is not None and result["max_g_land"] >= 0.0
    else:
        assert result["touchdown_speed_kt"] is None
        assert result["td_speed_error_kt"] is None
        assert result["sink_rate_ms"] is None
        assert result["max_g_land"] is None


@pytest.mark.sim
def test_sim_four_segments_shape_types_and_determinism() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
    from scenarios.mission import gen_mission_scenarios

    scenario = gen_mission_scenarios(1, seed=44)[0]
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))

    results: dict[str, dict[str, Any]] = {}
    for kind in SEGMENT_KINDS:
        first = run_segment(kind, scenario, autopilot_def, aircraft_def)
        _assert_metric_types(first, kind)
        second = run_segment(kind, copy.deepcopy(scenario), autopilot_def, aircraft_def)
        assert _strip_elapsed(second) == _strip_elapsed(first), f"{kind} deterministik değil"
        results[kind] = first

    takeoff = results["takeoff"]
    assert takeoff["touchdown"] is False
    assert takeoff["outcome_ok"] is True
    assert takeoff["duration_s"] == pytest.approx(50.0)
    assert takeoff["reason"] is None
    assert takeoff["fuel_used_kg"] > 0.0 and takeoff["distance_nm"] > 0.0

    approach = results["approach"]
    assert approach["touchdown"] is True
    # W12.6 (fiziksel CG: m44-000000 cg −0,05 m; taban otopilot 2×76000 N):
    # yaklaşma pini: 181,3 kt; hata 31,32 kt; batış 0,642 m/s; max G 2,107.
    assert approach["touchdown_speed_kt"] == pytest.approx(181.3)
    assert approach["td_speed_error_kt"] == pytest.approx(31.32)
    assert approach["sink_rate_ms"] == pytest.approx(0.642)
    assert approach["max_g"] == pytest.approx(2.107)
    assert approach["outcome_ok"] is False
    assert "temas hızı hatası" in str(approach["reason"])

    flare = results["flare"]
    assert flare["touchdown"] is True
    assert flare["outcome_ok"] is False
    # W12.6: iki motorlu tabanla flare süresi 11,7 → 13,0 sn; temas hızı 181,8 kt.
    assert flare["duration_s"] == pytest.approx(13.0, abs=1.5)
    assert flare["touchdown_speed_kt"] == pytest.approx(181.8, abs=1.0)


@pytest.mark.sim
def test_sim_descent_m44_pin_metrics_and_wall() -> None:
    """``descent`` (faz 3→5): m44-000000, taban otopilot → ~180 kt, outcome_ok False."""
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
    from scenarios.mission import gen_mission_scenarios

    scenario = gen_mission_scenarios(1, seed=44)[0]
    assert scenario["scenario_id"] == "m44-000000"
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))

    result = run_segment("descent", scenario, autopilot_def, aircraft_def)
    _assert_metric_types(result, "descent")
    assert result["touchdown"] is True
    assert result["crashed"] is False and result["go_around"] is False
    # W12.6 fiziksel CG (m44-000000 cg −0,05 m) + 2×76000 N taban ile 182,9 kt; hata 32,91 kt.
    assert result["touchdown_speed_kt"] == pytest.approx(182.9, abs=0.5)
    assert result["td_speed_error_kt"] == pytest.approx(32.91, abs=0.6)
    assert result["sink_rate_ms"] <= 3.0
    assert result["outcome_ok"] is False  # temas hızı hatası ±15 kt sınırı üstünde
    assert "temas hızı hatası" in str(result["reason"])
    # Ham metrikler dolu (eksik/None değil).
    assert result["fuel_used_kg"] > 0.0
    assert result["distance_nm"] > 0.0
    assert result["fuel_per_nm_kg"] == pytest.approx(
        result["fuel_used_kg"] / result["distance_nm"], rel=2e-3
    )
    assert result["speed_track_rms_kt"] > 0.0
    assert result["alt_track_rms_ft"] > 0.0
    assert result["control_saturation_frac"] > 0.0
    assert result["duration_s"] > 250.0
    # Duvar süresi ~2 s (ölçüm 1,69 s; geniş üst sınır makine yükü payı).
    assert result["elapsed_s"] < 10.0
