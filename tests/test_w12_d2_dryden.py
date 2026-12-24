"""W12 D2 A1 — tohumlu Dryden türbülansı (``runner_jsbsim/turbulence.py``).

Kapsam:

* ``turbulence_from_scenario`` doğrulama (eksik/geçersiz blok → ``None`` ya da
  Türkçe ``ValueError``; varsayılan model ``"dryden"``; tohum verilmezse
  senaryo ``seed`` alanı),
* birim: determinizm (aynı tohum → aynı dizi; farklı tohum → farklı dizi),
  ``intensity=0`` → sıfır çıkış, yoğunlukla doğrusal ölçek, başlık dönüşü,
* ``@pytest.mark.sim``: türbülanssız senaryo D1 pin değerleriyle aynı
  (``approach`` parçası: temas 182,8 kt / batış 0,491 m/s / maxG 2,0534),
  türbülanslı aynı tohum birebir aynı, farklı tohum farklı; blok yoksa eski
  yol bayt-eşit.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from runner_jsbsim.turbulence import DT_TURB, DrydenTurbulence, turbulence_from_scenario


def _scenario(seed: int = 44) -> dict[str, Any]:
    return {
        "scenario_id": "sc-turb",
        "seed": seed,
        "wind": {
            "speed_kt": 10.0,
            "direction_deg": 180.0,
            "gust_kt": 2.0,
            "shear": {"enabled": False, "top_alt_m": 0.0},
        },
    }


def _with_turbulence(cfg: Any, *, seed: int = 44) -> dict[str, Any]:
    scenario = _scenario(seed)
    scenario["wind"]["turbulence"] = cfg
    return scenario


# ------------------------------------------------------------------ doğrulama


def test_turbulence_absent_or_none_returns_none() -> None:
    assert turbulence_from_scenario(_scenario()) is None
    assert turbulence_from_scenario(_with_turbulence(None)) is None
    assert turbulence_from_scenario({"scenario_id": "x", "seed": 1}) is None
    assert turbulence_from_scenario({"scenario_id": "x", "wind": "yok"}) is None
    assert turbulence_from_scenario({}) is None
    for bad in (None, [], "scenario", 3):
        assert turbulence_from_scenario(bad) is None  # type: ignore[arg-type]


def test_turbulence_defaults_and_explicit_fields() -> None:
    minimal = turbulence_from_scenario(_with_turbulence({"intensity": 3.5}, seed=77))
    assert isinstance(minimal, DrydenTurbulence)
    assert minimal.intensity_kt == 3.5
    assert minimal.seed == 77  # tohum yoksa senaryo seed'i
    assert minimal.dt == DT_TURB
    assert minimal.steps == 0

    explicit = turbulence_from_scenario(
        _with_turbulence({"model": "dryden", "intensity": 0, "seed": 0}, seed=77)
    )
    assert explicit is not None
    assert explicit.intensity_kt == 0.0 and explicit.seed == 0

    int_seed = turbulence_from_scenario(_with_turbulence({"intensity": 2, "seed": 5}))
    assert int_seed is not None and int_seed.seed == 5 and int_seed.intensity_kt == 2.0


@pytest.mark.parametrize(
    "cfg",
    [
        [],
        "dryden",
        3.0,
        {"model": "dryden"},  # intensity yok
        {"intensity": None},
        {"intensity": -0.1},
        {"intensity": -3},
        {"intensity": True},
        {"intensity": False},
        {"intensity": "3.0"},
        {"intensity": float("nan")},
        {"intensity": float("inf")},
        {"intensity": [1.0]},
        {"intensity": 3.0, "model": "vonkarman"},
        {"intensity": 3.0, "model": ""},
        {"intensity": 3.0, "model": 1},
        {"intensity": 3.0, "model": None},
        {"intensity": 3.0, "seed": -1},
        {"intensity": 3.0, "seed": 1.5},
        {"intensity": 3.0, "seed": "9"},
        {"intensity": 3.0, "seed": True},
        {"intensity": 3.0, "seed": None},
    ],
)
def test_turbulence_invalid_config_raises_value_error(cfg: Any) -> None:
    with pytest.raises(ValueError):
        turbulence_from_scenario(_with_turbulence(cfg))


def test_turbulence_non_object_config_raises_value_error() -> None:
    with pytest.raises(ValueError, match="nesne"):
        turbulence_from_scenario(_with_turbulence("dryden"))


# ------------------------------------------------------------------ birim davranış


def _sequence(generator: DrydenTurbulence, n: int, *, agl: float = 500.0,
              heading: float = 0.3) -> list[tuple[float, float, float]]:
    return [generator.step(600.0, agl, heading) for _ in range(n)]


def test_same_seed_same_sequence_different_seed_differs() -> None:
    a = _sequence(DrydenTurbulence(3.0, 42), 400)
    b = _sequence(DrydenTurbulence(3.0, 42), 400)
    c = _sequence(DrydenTurbulence(3.0, 43), 400)
    assert a == b
    assert a != c
    assert all(math.isfinite(x) for triple in a for x in triple)
    assert any(abs(x) > 1e-6 for triple in a for x in triple)
    gen = DrydenTurbulence(3.0, 42)
    gen.step(600.0, 500.0, 0.0)
    gen.step(600.0, 500.0, 0.0)
    assert gen.steps == 2


def test_zero_intensity_returns_zero_vector() -> None:
    gen = DrydenTurbulence(0.0, 123)
    for _ in range(25):
        assert gen.step(600.0, 500.0, 0.4) == (0.0, 0.0, 0.0)
    assert gen.steps == 25


def test_intensity_scales_output_linearly_same_seed() -> None:
    """Aynı tohum aynı Gauss çekilişleri → filtre doğrusal: 2× yoğunluk = 2× çıkış."""
    low = _sequence(DrydenTurbulence(3.0, 99), 300)
    high = _sequence(DrydenTurbulence(6.0, 99), 300)
    for triple_low, triple_high in zip(low, high):
        for lo, hi in zip(triple_low, triple_high):
            assert hi == pytest.approx(2.0 * lo, rel=1e-12, abs=1e-12)


def test_heading_rotates_horizontal_components() -> None:
    """ψ=0 → (u, v, w); ψ=π/2 → (−v, u, w) (aynı tohum aynı gürültü)."""
    north = _sequence(DrydenTurbulence(3.0, 5), 60, agl=800.0, heading=0.0)
    east = _sequence(DrydenTurbulence(3.0, 5), 60, agl=800.0, heading=math.pi / 2.0)
    for (n0, e0, d0), (n1, e1, d1) in zip(north, east):
        assert n1 == pytest.approx(-e0, abs=1e-12)
        assert e1 == pytest.approx(n0, abs=1e-12)
        assert d1 == pytest.approx(d0, abs=1e-12)


def test_length_scale_refresh_at_low_altitude_keeps_finite() -> None:
    gen = DrydenTurbulence(4.0, 11)
    out = []
    # AGL değişimi (3000 → 100 ft) katsayı tazelemesini tetikler; çıktı sonlu kalır.
    for index in range(200):
        agl = 3000.0 if index < 100 else max(50.0, 3000.0 - 30.0 * (index - 100))
        out.append(gen.step(500.0 + index, agl, 0.0))
    assert all(math.isfinite(x) for triple in out for x in triple)
    assert gen.steps == 200


# ------------------------------------------------------------------ gerçek uçuş (sim)


# W12.1: varsayılan tek motor 129000 N + dürüst iniş ölçümü (WOW/grace/TAS) →
# m44-000000 taban otopilot yaklaşma pini: 182,8→182,9 kt; batış 0,491→0,666 m/s;
# max G 2,0534→2,0103; temas hızı hatası 32,75→32,91 kt.
PIN_APPROACH_TD_KT = 182.9
PIN_APPROACH_SINK_MS = 0.666
PIN_APPROACH_MAX_G = 2.0103
PIN_APPROACH_TD_ERROR_KT = 32.91


def _strip_timing(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "elapsed_s"}


@pytest.mark.sim
def test_sim_approach_legacy_pin_and_turbulence_determinism() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
    from runner_jsbsim.segments import run_segment
    from scenarios.mission import gen_mission_scenarios

    scenario = gen_mission_scenarios(1, seed=44)[0]
    assert "turbulence" not in scenario["wind"]
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))

    legacy = run_segment("approach", scenario, autopilot_def, aircraft_def)
    assert legacy["ok"] is True and legacy["touchdown"] is True
    # D1 pin değerleri: türbülans kodu eklenmeden önceki davranış birebir.
    assert legacy["touchdown_speed_kt"] == pytest.approx(PIN_APPROACH_TD_KT)
    assert legacy["sink_rate_ms"] == pytest.approx(PIN_APPROACH_SINK_MS)
    assert legacy["max_g"] == pytest.approx(PIN_APPROACH_MAX_G)
    assert legacy["td_speed_error_kt"] == pytest.approx(PIN_APPROACH_TD_ERROR_KT)
    assert legacy["outcome_ok"] is False  # +32,9 kt > 15 kt sınırı (taban otopilot)
    assert "temas hızı hatası" in str(legacy["reason"])

    # Blok yokken (dönüşümsüz kopya) sonuç aynı — eski yol bayt-eşit.
    again = run_segment("approach", copy.deepcopy(scenario), autopilot_def, aircraft_def)
    assert _strip_timing(again) == _strip_timing(legacy)

    # Türbülans: aynı tohum birebir aynı; farklı tohum farklı; türbülanssızdan farklı.
    turb_99 = copy.deepcopy(scenario)
    turb_99["wind"]["turbulence"] = {"model": "dryden", "intensity": 3.0, "seed": 99}
    turb_99b = copy.deepcopy(turb_99)
    turb_100 = copy.deepcopy(scenario)
    turb_100["wind"]["turbulence"] = {"model": "dryden", "intensity": 3.0, "seed": 100}

    r1 = run_segment("approach", turb_99, autopilot_def, aircraft_def)
    r1b = run_segment("approach", turb_99b, autopilot_def, aircraft_def)
    r2 = run_segment("approach", turb_100, autopilot_def, aircraft_def)
    assert r1["ok"] is True
    metrics_keys = (
        "touchdown",
        "touchdown_speed_kt",
        "td_speed_error_kt",
        "sink_rate_ms",
        "max_g",
        "fuel_used_kg",
        "distance_nm",
        "speed_track_rms_kt",
        "alt_track_rms_ft",
        "control_saturation_frac",
    )
    assert _strip_timing(r1b) == _strip_timing(r1)
    assert any(r1[key] != r2[key] for key in metrics_keys)
    assert any(r1[key] != legacy[key] for key in metrics_keys)
    # Tohum verilmezse senaryonun seed'i (44) kullanılır → açıkça 44 ile aynı.
    turb_auto = copy.deepcopy(scenario)
    turb_auto["wind"]["turbulence"] = {"intensity": 3.0}
    turb_44 = copy.deepcopy(scenario)
    turb_44["wind"]["turbulence"] = {"intensity": 3.0, "seed": 44}
    r_auto = run_segment("approach", turb_auto, autopilot_def, aircraft_def)
    r_44 = run_segment("approach", turb_44, autopilot_def, aircraft_def)
    assert _strip_timing(r_auto) == _strip_timing(r_44)
