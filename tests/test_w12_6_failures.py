"""W12.6 — ikiz modda arıza katmanı gerçek uçuş regresyonu (``@pytest.mark.sim``).

A1 ``_twin_failure_overlay`` canlı JSBSim uçuşunda etkili mi:

* ``m1500-000001`` (tek motorlu uçakta ``engine`` arızası, severity 1.0, approach):
  twin modda arızasız klonundan farklı olmalı (twin gazı arızalı taban komutunu
  eziyordu; overlay gazı ``THR_MIL × decay`` tavanına kısar).
* ``m1500-000008`` (``cg_shift``, severity 1.0, landing): twin modda arızasız
  klonundan farklı olmalı (twin elevator komutu CG bias'ını eziyordu).
* ``m1500-000000`` (arızasız): iki koşum aynı sonucu verir (``wall_s`` hariç
  deterministik); arıza yokken overlay no-op olduğundan davranış değişmez.

Uçuşlar gerçek JSBSim + AeroSandbox gerektirir; jsbsim/aerosandbox yoksa testler
``importorskip`` ile atlanır. Toplam 6 uçuş (~28 sn; tek uçuş ~4,5 sn).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from airframe.definition import default_aircraft_definition
from runner_jsbsim import flight as flight_mod
from scenarios.mission import gen_mission_scenarios

pytestmark = pytest.mark.sim

#: Arıza etkisinin görünmesi beklenen özet alanları (en az biri farklı olmalı).
FAULT_VISIBLE_FIELDS: tuple[str, ...] = ("outcome", "max_g_land", "fuel_used_kg")


def _twin_flight(
    scenario: dict[str, Any],
    autopilot_def: dict[str, Any],
    aircraft_def: dict[str, Any],
) -> dict[str, Any]:
    """Senaryoyu ikiz komut modunda (``use_twin_commands=True``) uçar."""
    return flight_mod.run_flight(
        copy.deepcopy(scenario),
        copy.deepcopy(autopilot_def),
        use_twin_commands=True,
        aircraft_def=copy.deepcopy(aircraft_def),
    )


def _fault_free_clone(scenario: dict[str, Any]) -> dict[str, Any]:
    """Aynı rüzgâr/kütle/CG ile arızasız klon üretir (tek fark ``failure``)."""
    clone = copy.deepcopy(scenario)
    clone["failure"] = {"type": "none", "onset_phase": "cruise", "severity": 0.0}
    return clone


def _differs(left: Any, right: Any) -> bool:
    """İki özet değeri anlamlı biçimde farklı mı (sayılarda 1e-6 tolerans)?"""
    both_numbers = (
        isinstance(left, (int, float))
        and not isinstance(left, bool)
        and isinstance(right, (int, float))
        and not isinstance(right, bool)
    )
    if both_numbers:
        return abs(float(left) - float(right)) > 1e-6
    return bool(left != right)


def test_sim_twin_failure_overlay_changes_engine_and_cg_shift_flights() -> None:
    """``engine`` ve ``cg_shift`` arızaları twin modda arızasız klondan farklı uçar."""
    pytest.importorskip("jsbsim")
    pytest.importorskip("aerosandbox")
    scenarios = {item["scenario_id"]: item for item in gen_mission_scenarios(20, seed=1500)}
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(flight_mod.DEFAULT_AUTOPILOT_DEF))

    for scenario_id, expected_type in (("m1500-000001", "engine"), ("m1500-000008", "cg_shift")):
        scenario = scenarios[scenario_id]
        assert scenario["failure"]["type"] == expected_type
        faulted = _twin_flight(scenario, autopilot_def, aircraft_def)
        clean = _twin_flight(_fault_free_clone(scenario), autopilot_def, aircraft_def)
        assert faulted["outcome"] in ("full_success", "partial_success", "failure")
        assert clean["outcome"] in ("full_success", "partial_success", "failure")
        assert faulted["twin_mode"] == "real" and clean["twin_mode"] == "real"
        differing = [
            name
            for name in FAULT_VISIBLE_FIELDS
            if _differs(faulted.get(name), clean.get(name))
        ]
        assert differing, {
            "scenario_id": scenario_id,
            "failure_type": expected_type,
            "faulted": {name: faulted.get(name) for name in FAULT_VISIBLE_FIELDS},
            "clean": {name: clean.get(name) for name in FAULT_VISIBLE_FIELDS},
        }


def test_sim_twin_no_failure_flight_is_deterministic() -> None:
    """Arızasız ``m1500-000000`` twin uçuşu iki koşumda aynıdır (``wall_s`` hariç)."""
    pytest.importorskip("jsbsim")
    pytest.importorskip("aerosandbox")
    scenario = next(
        item for item in gen_mission_scenarios(20, seed=1500)
        if item["scenario_id"] == "m1500-000000"
    )
    assert scenario["failure"]["type"] == "none"
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(flight_mod.DEFAULT_AUTOPILOT_DEF))

    first = _twin_flight(scenario, autopilot_def, aircraft_def)
    second = _twin_flight(scenario, autopilot_def, aircraft_def)
    first.pop("wall_s", None)
    second.pop("wall_s", None)
    assert first == second
    assert first["outcome"] == "full_success"
    assert first["twin_mode"] == "real"
