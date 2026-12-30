"""W12.9: motor itkisi geni, motor arızası palyesi ve iniş yasası evrimi."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from typing import Any

import pytest

from airframe.codesign import ENGINE_THRUST_BOUNDS_N, _part_load_factor, propose_airframe
from airframe.definition import AircraftDefinition
from orchestrator import landing_evolution as landing
from orchestrator import w12_loop
from px4_twin.controller import KT2FPS, PX4Twin
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
from tests.test_w12_d3_loop import fake_synthesize, run_fake

# ------------------------------------------------------------- motor itkisi geni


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
    scenario = landing.landing_scenarios(2250, (1, 0))[0]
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


def test_proposals_are_deterministic_bounded_and_continue_last_step() -> None:
    parent = _law()
    first = landing.propose_landing_laws(parent, None, random.Random(3))
    assert first == landing.propose_landing_laws(parent, None, random.Random(3))
    assert len(first) == landing.LANDING_CANDIDATES
    for law in first:
        changed = [key for key in parent if law[key] != parent[key]]
        assert 1 <= len(changed) <= 4
        for key in changed:
            low, high, _ = landing.LANDING_BOUNDS[key]
            assert min(low, parent[key]) <= law[key] <= max(high, parent[key])
    previous = {**parent, "sb_off_kt": parent["sb_off_kt"] - 10.0}
    lead = landing.propose_landing_laws(parent, previous, random.Random(3))[0]
    assert lead == {**parent, "sb_off_kt": parent["sb_off_kt"] + 10.0}


def test_scenario_mix_and_seed_separation() -> None:
    pool = landing.landing_scenarios(3250, landing.VERIFY_SCENARIOS)
    kinds = [(item.get("failure") or {}).get("type") == "engine" for item in pool]
    assert (sum(kinds), len(kinds) - sum(kinds)) == landing.VERIFY_SCENARIOS
    assert len({item["scenario_id"] for item in pool}) == len(pool)
    top = 42 * w12_loop.LANDING_SEED_OFFSET_STRIDE + w12_loop.W12_MAX_GENERATIONS
    assert w12_loop.LANDING_SELECT_SEED_BASE + top <= w12_loop.LANDING_VERIFY_SEED_BASE
    assert w12_loop.LANDING_VERIFY_SEED_BASE + top <= w12_loop.W12_CONFIRM_SEED_BASE
    assert w12_loop.LANDING_SELECT_SEED_BASE > w12_loop.W12_PRESCREEN_SEED_MAX


def _rows(n: int = 20, **changes: Any) -> list[dict[str, Any]]:
    return [
        {
            "scenario_id": f"s{i}", "outcome": "full_success", "failure_reasons": [],
            "max_g_land": 2.0 + 0.01 * i, "td_speed_error_kt": 6.0,
            "speed_track_rms_kt": 80.0, "fuel_route_kg": 1000.0 + i, **changes,
        }
        for i in range(n)
    ]


def _judge(rows: list[dict[str, Any]], base: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return landing.judge_landing({"a": rows}, {"a": base or _rows()}, _rows(), 20, 0.05)


def test_judge_accepts_cheaper_and_equally_safe() -> None:
    rows = [{**row, "fuel_route_kg": 0.99 * row["fuel_route_kg"]} for row in _rows()]
    verdict = _judge(rows)
    assert verdict["ok"] and verdict["reasons"] == []
    assert verdict["fuel_pct"] == pytest.approx(-1.0)
    assert verdict["score"] == pytest.approx(-1.0)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"max_g_land": 2.4}, "a:inis_g_p90"),
        ({"max_g_land": 2.9}, "a:inis_g_sinira_yakin"),
        ({"td_speed_error_kt": -16.0}, "a:temas_hizi"),
        ({"speed_track_rms_kt": 85.0}, "a:hiz_takibi"),
        ({"fuel_route_kg": 1100.0}, "yakit_artisi"),
        ({"infra_failure": True}, "a:altyapi_hatasi"),
    ],
)
def test_judge_rejects_unsafe_or_costly(changes: dict[str, Any], reason: str) -> None:
    verdict = _judge(_rows(**changes))
    assert not verdict["ok"] and reason in verdict["reasons"]


def test_speed_limit_is_relative_to_starting_aircraft() -> None:
    """Hız sapması payı (+%4) başlangıç uçağına göredir; pay aşılmışsa artış yasaktır."""
    cheap = {"fuel_route_kg": 900.0}
    assert _judge(_rows(speed_track_rms_kt=83.0, **cheap))["ok"]
    assert not _judge(_rows(speed_track_rms_kt=84.0, **cheap))["ok"]
    over = _rows(speed_track_rms_kt=88.0)
    assert _judge(_rows(speed_track_rms_kt=88.0, **cheap), over)["ok"]
    worse = _judge(_rows(speed_track_rms_kt=88.5, **cheap), over)
    assert worse["reasons"] == ["a:hiz_takibi"]
    missing = landing.judge_landing({"a": _rows()}, {"a": _rows()}, [], 20, 0.05)
    assert "baslangic:eksik_ucus" in missing["reasons"]


def test_disabled_climb_law_is_opened_inside_its_band() -> None:
    """Kapalı (0) tırmanış ayarı mutasyonda bandın içinde açılır, 0 civarında gezmez."""
    parent = {**_law(), "climb_speed_kt": 0.0, "takeoff_vc_cap_kt": 0.0}
    opened = 0
    for seed in range(20):
        previous = {**parent, "sb_off_kt": parent["sb_off_kt"] - 10.0, "climb_speed_kt": 390.0}
        for law in landing.propose_landing_laws(parent, previous, random.Random(seed)):
            for key in ("climb_speed_kt", "takeoff_vc_cap_kt"):
                low, high, _ = landing.LANDING_BOUNDS[key]
                assert law[key] == 0.0 or low <= law[key] <= high
                opened += law[key] != 0.0
    assert opened > 0


def test_judge_rejects_new_failure_and_missing_flight() -> None:
    rows = _rows()
    rows[3] = {**rows[3], "outcome": "failure", "failure_reasons": ["hard_landing"]}
    reasons = _judge(rows)["reasons"]
    assert "a:tam_basari" in reasons and "a:hard_landing" in reasons
    assert _judge(_rows(19))["reasons"] == ["a:eksik_ucus"]


def _fake_fly(select_gain: float, verify_gain: float, sizes: list[int]) -> Any:
    """Mevcut ayar dışındaki ilk adaya aşamaya göre kazanç veren sahte uçuş."""

    def fly(configs: Any, scenarios: Any, **_: Any) -> dict[str, list[dict[str, Any]]]:
        sizes.append(len(scenarios))
        gain = select_gain if len(scenarios) == sum(landing.SELECT_SCENARIOS) else verify_gain
        out = {}
        for config in configs:
            factor = 1.0 - gain / 100.0 if config["candidate_id"].startswith("aday0|") else 1.0
            out[config["candidate_id"]] = [
                {**row, "scenario_id": item["scenario_id"], "fuel_route_kg": 1000.0 * factor}
                for row, item in zip(_rows(len(scenarios)), scenarios, strict=True)
            ]
        return out

    return fly


@pytest.mark.parametrize(("verify_gain", "accepted"), [(0.8, True), (0.0, False), (-0.5, False)])
def test_law_accepted_only_when_unseen_scenarios_agree(verify_gain: float, accepted: bool) -> None:
    """Seçimde iyi görünen ayar, görülmemiş senaryolarda da iyiyse kabul edilir."""
    parent, sizes = _law(), []
    result = landing.evolve_landing_law(
        parent, None, [("a", {}, DEFAULT_AUTOPILOT_DEF), ("b", {}, DEFAULT_AUTOPILOT_DEF)],
        ({}, DEFAULT_AUTOPILOT_DEF),
        seed=1, select_seed=2200, verify_seed=3200, fly=_fake_fly(1.0, verify_gain, sizes),
    )
    assert result["selected"] == "aday0" and result["accepted"] is accepted
    assert (result["law"] != parent) is accepted
    assert sizes == [sum(landing.SELECT_SCENARIOS), sum(landing.VERIFY_SCENARIOS)]
    # Seçim: (12 aday + mevcut + başlangıç) × 12, ilk gövde; doğrulama: (2 × 2 + 1) × 40.
    assert result["flights"] == result["budget"] == 14 * 12 + 5 * 40
    assert result["infra_reasons"] == []


def _w12_synthesize(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
    result = fake_synthesize(aircraft_def, base_autopilot, seed=seed)
    if result["ok"]:
        result["autopilot_def"] = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    return result


def test_loop_carries_law_to_candidates_state_and_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kabul edilen yasa adaylara, terfi eden şampiyona ve duruma yazılır."""
    monkeypatch.setattr(w12_loop, "_prescreen_candidates", _fake_fly(1.0, 0.8, []))
    report, _ = run_fake(
        tmp_path / "a", n_generations=2, count=20, base_seed=43,
        synthesize_fn=_w12_synthesize, landing_evolution=True,
    )
    state = json.loads((tmp_path / "a" / w12_loop.W12_STATE_FILENAME).read_text(encoding="utf-8"))
    assert report["errors"] == [] and state["params"]["landing_evolution"] is True
    assert state["landing_law"] not in (None, _law())
    assert [gen["landing"]["accepted"] for gen in state["generations"]] == [True, True]
    assert state["landing_law"] == state["generations"][1]["landing"]["law"]
    assert state["landing_law_previous"] == state["generations"][0]["landing"]["law"]
    champion = state["champion"]
    assert champion["promoted"] is True
    assert landing.landing_law_of(champion["autopilot_def"]) == state["landing_law"]
    breakdown = report["flight_budget_breakdown"]
    # Doğrulama nesil 0'da taban gövdede, nesil 1'de şampiyon + arşiv gövdesinde.
    assert breakdown["landing"] == (14 * 12 + 3 * 40) + (14 * 12 + 5 * 40)
    assert report["flight_budget"] == sum(breakdown.values())
    # Kesilip sürdürülen koşu aynı yasaya ulaşır.
    run_fake(
        tmp_path / "b", n_generations=1, count=20, base_seed=43,
        synthesize_fn=_w12_synthesize, landing_evolution=True,
    )
    path = tmp_path / "b" / w12_loop.W12_STATE_FILENAME
    partial = json.loads(path.read_text(encoding="utf-8"))
    assert partial["next_generation"] == 1 and partial["landing_law"] is not None
    # İlk nesilden sonra zaman bütçesiyle durmuş 2 nesillik koşu gibi yaz.
    partial["params"]["n_generations"] = 2
    partial["stopped_reason"] = "time_budget"
    path.write_text(json.dumps(partial), encoding="utf-8")
    resumed, _ = run_fake(tmp_path / "b", resume=True, synthesize_fn=_w12_synthesize)
    assert resumed["stopped_reason"] == "completed"
    again = json.loads(path.read_text(encoding="utf-8"))
    assert again["landing_law"] == state["landing_law"]


def test_infra_failure_in_landing_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uçuşlar üretilemezse yasa korunur ve koşuya hata yazılır (sessiz kalmaz)."""
    monkeypatch.setattr(w12_loop, "_prescreen_candidates", lambda *_a, **_k: {})
    report, _ = run_fake(
        tmp_path, n_generations=1, count=20, base_seed=43,
        synthesize_fn=_w12_synthesize, landing_evolution=True,
    )
    assert [item["stage"] for item in report["errors"]] == ["landing"]
    assert "eksik_ucus" in report["errors"][0]["error"]
