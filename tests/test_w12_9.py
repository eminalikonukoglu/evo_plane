"""W12.9: motor itkisi geni, motor arızası palyesi ve iniş yasası evrimi."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from airframe.codesign import ENGINE_THRUST_BOUNDS_N, _part_load_factor, propose_airframe
from airframe.definition import AircraftDefinition
from orchestrator import landing_evolution as landing
from orchestrator import w12_loop
from px4_twin.controller import KT2FPS, PX4Twin
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

# ------------------------------------------------------------- motor itkisi geni


@pytest.mark.sim
def test_engine_gene_changes_mass_and_fuel_within_step() -> None:
    """Küçük motor uçağı hafifletir ve yakıtı düşürür; nesil adımı ±%20'dir."""
    base = AircraftDefinition.example().to_dict()
    genes = w12_loop.genes_from_definition(base)
    assert genes["engine_thrust_n"] == base["engine"]["max_thrust_n"] == 76000.0
    same = propose_airframe(base, genes=genes, max_step=0.10)
    small = propose_airframe(base, genes={**genes, "engine_thrust_n": 30000.0}, max_step=0.10)
    assert same["ok"] and small["ok"]
    assert small["aircraft_def"]["engine"]["max_thrust_n"] == pytest.approx(0.8 * 76000.0)
    assert small["aircraft_def"]["mass"]["empty_kg"] < same["aircraft_def"]["mass"]["empty_kg"] - 200.0
    assert small["predicted"]["fuel_per_nm_kg"] < same["predicted"]["fuel_per_nm_kg"]
    assert "engine_thrust_n" in small["constraints"]["step_limit"]["at_step_bound"]
    assert w12_loop.W12_GENE_BOUNDS["engine_thrust_n"] == ENGINE_THRUST_BOUNDS_N


def test_part_load_factor_only_for_twin_engine() -> None:
    assert _part_load_factor({"count": 2, "max_thrust_n": 76000.0}) == pytest.approx(1.0)
    assert _part_load_factor({"count": 2, "max_thrust_n": 60000.0}) == pytest.approx(0.9758, abs=1e-4)
    assert _part_load_factor({"count": 1, "max_thrust_n": 60000.0}) == 1.0
    assert _part_load_factor({"count": 2}) == 1.0


# --------------------------------------------------------- motor arızası palyesi


def _flare_theta(engine_out: Any, agl: float, **law: float) -> float:
    definition = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    definition["energy_guidance"].update(law)
    twin = PX4Twin.from_definition(definition)
    twin._engine_out = twin._read_flag({"engine_out": engine_out}, "engine_out")
    theta = 0.0
    for _ in range(20):
        active, theta = twin._flare_law(5, agl, -8.0, False, False, 0.01, 180.0 * KT2FPS)
        assert active
    return theta


def test_engine_out_flare_only_with_failure_and_only_when_enabled() -> None:
    """Kısa palye yalnız arızada ve açıkken devrededir; sağlam uçuş değişmez."""
    assert _flare_theta(1.0, 60.0) != _flare_theta(0.0, 60.0)
    assert _flare_theta(1.0, 60.0, eo_flare_sink_fps=0.0) == _flare_theta(0.0, 60.0)
    assert _flare_theta(0.0, 60.0, eo_flare_sink_fps=0.0) == _flare_theta(0.0, 60.0)
    # Kısa palye 60 ft'te daha hızlı alçalmaya izin verir → daha az burun kaldırma.
    assert _flare_theta(1.0, 60.0) < _flare_theta(0.0, 60.0)


@pytest.mark.parametrize("raw", [None, "1", float("nan"), 0.2])
def test_engine_out_flag_is_defensive(raw: Any) -> None:
    assert PX4Twin._read_flag({"engine_out": raw}, "engine_out") is False


@pytest.mark.sim
def test_real_flight_reports_engine_out_to_autopilot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gerçek uçuş: bayrak motor arızası başlayana kadar 0, sonra hep 1'dir."""
    from runner_jsbsim.runner import worker_entry

    seen: list[tuple[float, bool]] = []
    original = PX4Twin._read_flag

    def spy(state: dict, key: str) -> bool:
        value = original(state, key)
        if key == "engine_out":
            seen.append((float(state["phase"]), value))
        return value

    monkeypatch.setattr(PX4Twin, "_read_flag", staticmethod(spy))
    scenario = landing.search_scenarios(2250)[0]
    assert scenario["failure"]["type"] == "engine"
    row = worker_entry(
        [scenario], "", copy.deepcopy(DEFAULT_AUTOPILOT_DEF), telemetry_dir=None,
        use_twin_commands=True, cruise_speedup=1.0, cancel_dir=None,
        aircraft_def=AircraftDefinition.example().to_dict(),
    )[0]
    assert not row.get("infra_failure")
    flags = [value for _, value in seen]
    first = flags.index(True)
    assert first > 0 and all(flags[first:])
    assert seen[-1][0] >= 5.0


# --------------------------------------------------------------- iniş yasası evrimi


def _law() -> dict[str, float]:
    return landing.landing_law_of(DEFAULT_AUTOPILOT_DEF)


def test_law_round_trip_touches_only_landing_keys() -> None:
    law = {**_law(), "sb_off_kt": 230.0}
    updated = landing.apply_landing_law(DEFAULT_AUTOPILOT_DEF, law)
    assert landing.landing_law_of(updated) == law
    before = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    after = copy.deepcopy(updated)
    for key in landing.LANDING_BOUNDS:
        before["energy_guidance"].pop(key, None)
        after["energy_guidance"].pop(key, None)
    assert after == before
    # Eski mod otopilotu değişmez (ayarlar yalnız w12 modunda okunur).
    assert landing.apply_landing_law({"gains": {}}, law) == {"gains": {}}
