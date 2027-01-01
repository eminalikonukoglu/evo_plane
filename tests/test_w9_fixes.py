"""W9 kapanış düzeltmeleri testleri (iniş ek süresi + keşif rotasyonu + morf önerisi).

Kapsam:

1. **İniş ek süresi (``runner_jsbsim.flight``)** — 760 sn sabit görev sonu
   stok f16'yı 758,9 sn'de temas ettirirken varyant tanımı 8 sn geciktiriyordu
   (W9 tabanı %30 full). ``_landing_grace_active`` koşulları + sabitler.
2. **Keşif rotasyonu (``metrics.strategy.exploration_actions``)** — slot
   tabanlı, deterministik; W10'da 22 hedefli tohumlu (splitmix64) tur
   rotasyonu: havuzdaki hedeflerin controller/airframe tarafında GERÇEK
   karşılığı olduğu doğrulanır; eski 36-slot periyodu kırılmıştır.
3. **Morf öneri döngüsü (``airframe.morphology``)** — ``proposal`` (auto /
   planform / airfoil) ve ``morph_proposal_for_round``; varsayılan ``auto``
   eski davranış birebir.
4. **``evolve_generation`` entegrasyonu** — ``exploration_round`` slotu
   keşif aksiyonunu uygular, farklı slotlar farklı aday üretir, negatif slot
   keşif eklemez; ``target_generation`` morf önerisini seçer.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from airframe import morphology
from airframe.definition import AircraftDefinition
from airframe.evolve import ACTION_TARGET_MAP
from metrics.actions import ActionType, Direction
from metrics.strategy import (
    EXPLORATION_CAUSE,
    EXPLORATION_POOL,
    EXPLORATION_WEIGHTS,
    StrategyInput,
    exploration_actions,
)
from orchestrator import run0
from orchestrator.run0 import evolve_generation
from px4_twin.controller import DEFAULT_GAINS
from px4_twin.evolve import GAIN_TARGET_MAP
from runner_jsbsim.flight import (
    LANDING_GRACE_HDOT_FPS,
    LANDING_GRACE_MAX_AGL_FT,
    LANDING_GRACE_ROLLOUT_S,
    LANDING_GRACE_S,
    MISSION_END_S,
    _landing_grace_active,
)

TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)


# --------------------------------------------------------- 1) iniş ek süresi


def _grace_state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "phase_idx": 5,
        "go_around": False,
        "touched": False,
        "crashed": False,
    }
    state.update(overrides)
    return state


def test_landing_grace_constants() -> None:
    # W12.1 iniş penceresi: grace 30→60 sn, AGL 500→1500 ft, hdot eşiği 1→2 ft/s;
    # grace içi temasta rollout payı 5 sn (toplam üst sınır 760+60+5 = 825 sn).
    assert LANDING_GRACE_S == pytest.approx(60.0)
    assert LANDING_GRACE_MAX_AGL_FT == pytest.approx(1500.0)
    assert LANDING_GRACE_HDOT_FPS == pytest.approx(2.0)
    assert LANDING_GRACE_ROLLOUT_S == pytest.approx(5.0)
    assert MISSION_END_S == pytest.approx(760.0)


def test_landing_grace_active_truth_table() -> None:
    last = {"agl": 94.0, "hdot": -12.0}
    assert _landing_grace_active(_grace_state(), last, MISSION_END_S) is True
    assert (
        _landing_grace_active(_grace_state(), last, MISSION_END_S + LANDING_GRACE_S - 0.01)
        is True
    )
    # Pencere bitti → normal görev sonu.
    assert (
        _landing_grace_active(_grace_state(), last, MISSION_END_S + LANDING_GRACE_S)
        is False
    )
    # Faz 5 değil / go-around / temas / kaza / son durum yok → ek süre yok.
    assert _landing_grace_active(_grace_state(phase_idx=4), last, MISSION_END_S) is False
    assert (
        _landing_grace_active(_grace_state(go_around=True), last, MISSION_END_S) is False
    )
    assert _landing_grace_active(_grace_state(touched=True), last, MISSION_END_S) is False
    assert _landing_grace_active(_grace_state(crashed=True), last, MISSION_END_S) is False
    assert _landing_grace_active(_grace_state(), None, MISSION_END_S) is False
    # İniş penceresi AGL sınırı (W12.1: 1500 ft): dâhil, üstü yok.
    assert (
        _landing_grace_active(
            _grace_state(), {"agl": LANDING_GRACE_MAX_AGL_FT, "hdot": -1.0}, MISSION_END_S
        )
        is True
    )
    assert (
        _landing_grace_active(
            _grace_state(),
            {"agl": LANDING_GRACE_MAX_AGL_FT + 0.1, "hdot": -1.0},
            MISSION_END_S,
        )
        is False
    )
    # Alçalmıyor / tırmanıyor → ek süre yok.
    assert (
        _landing_grace_active(_grace_state(), {"agl": 100.0, "hdot": 0.0}, MISSION_END_S)
        is False
    )
    assert (
        _landing_grace_active(_grace_state(), {"agl": 100.0, "hdot": 2.0}, MISSION_END_S)
        is False
    )


# --------------------------------------------------------- 2) keşif rotasyonu


def test_exploration_rotation_slots_are_deterministic() -> None:
    """W10: 22 hedefli tohumlu tur rotasyonu; aynı slot → aynı aksiyon."""
    assert exploration_actions(-1) == ()
    assert len(EXPLORATION_POOL) == 22
    first = exploration_actions(0)[0]
    second = exploration_actions(1)[0]
    assert (first.target_param, first.direction, first.weight) == (
        "yaw_pid.kp",
        Direction.INCREASE,
        pytest.approx(EXPLORATION_WEIGHTS[0]),
    )
    assert (second.target_param, second.direction, second.weight) == (
        "roll_pid.kp",
        Direction.DECREASE,
        pytest.approx(EXPLORATION_WEIGHTS[0]),
    )
    assert first.source_cause == EXPLORATION_CAUSE
    assert first.action_type is ActionType.AUTOPILOT_GAIN
    assert exploration_actions(0) == exploration_actions(0)
    assert exploration_actions(1) == exploration_actions(1)
    # Tur içi karışık sıra: ilk turda (0..21) her hedef tam bir kez görülür.
    first_epoch = [exploration_actions(slot)[0].target_param for slot in range(22)]
    assert sorted(first_epoch) == sorted(entry[1] for entry in EXPLORATION_POOL)
    assert len(set(first_epoch)) == 22
    # Slot 5 → wing.area (gövde aksiyonu türü), slot 13 → heading_pid.ki.
    wing = exploration_actions(5)[0]
    assert (wing.target_param, wing.direction, wing.weight) == (
        "wing.area",
        Direction.INCREASE,
        pytest.approx(EXPLORATION_WEIGHTS[2]),
    )
    assert wing.action_type is ActionType.AIRFRAME_GEOMETRY
    assert exploration_actions(13)[0].target_param == "heading_pid.ki"
    # İlk 60 slot: 22/22 farklı hedef, 58/60 farklı (hedef, yön, ağırlık).
    sixty = [exploration_actions(slot)[0] for slot in range(60)]
    assert len({a.target_param for a in sixty}) == 22
    triples = {(a.target_param, a.direction, a.weight) for a in sixty}
    assert len(triples) >= 58
    # Eski 36-slot sabit periyodu KIRILDI: slot 0 ≠ slot 36 (yön değişir),
    # 0..23 ile 36..59 çiftlerinin hiçbiri aynı (hedef, yön, ağırlık) değil.
    again = exploration_actions(36)[0]
    assert again.target_param == "yaw_pid.kp"
    assert again.direction is Direction.DECREASE
    assert again.weight == pytest.approx(EXPLORATION_WEIGHTS[0])
    assert again != first
    assert all(
        exploration_actions(slot)[0] != exploration_actions(slot + 36)[0]
        for slot in range(24)
    )
    # 36 slotluk pencerede 36 farklı (hedef, yön, ağırlık) üçlüsü.
    window = [
        (a.target_param, a.direction, a.weight)
        for a in (exploration_actions(slot)[0] for slot in range(36))
    ]
    assert len(set(window)) == 36


def test_exploration_skips_existing_targets_and_respects_type() -> None:
    action = exploration_actions(0, ["yaw_pid.kp"])[0]
    assert action.target_param == "roll_pid.kp"  # tur sırasında sonraki boş hedef
    both = exploration_actions(0, ["yaw_pid.kp", "roll_pid.kp"])[0]
    assert both.target_param == "pitch_alt_pid.kp"
    every = [entry[1] for entry in EXPLORATION_POOL]
    assert exploration_actions(0, every) == ()
    with pytest.raises(TypeError):
        exploration_actions(True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        exploration_actions(1.5)  # type: ignore[arg-type]


def test_exploration_pool_targets_have_live_runtime_counterparts() -> None:
    """Havuzdaki her hedef controller._gain / airframe apply tablosunda gerçek."""
    gain_targets: set[str] = set()
    body_targets: set[str] = set()
    for action_type, target, rationale in EXPLORATION_POOL:
        assert rationale
        if action_type is ActionType.AUTOPILOT_GAIN:
            spec = GAIN_TARGET_MAP[target]
            assert spec.gain_key in DEFAULT_GAINS, target
            assert target not in {"fw.approach_speed_kt"}  # RCA'nın zaten önerdiği
            gain_targets.add(target)
        else:
            assert target in ACTION_TARGET_MAP, target
            body_targets.add(target)
    assert len(gain_targets) == 18
    assert len(body_targets) == 4
    assert {"pitch_att_pid.kp", "pitch_att_pid.ki", "xtk_pid.kp"} <= gain_targets
    assert body_targets == {
        "wing.area",
        "landing_gear.height",
        "tail.volume_ratio",
        "rudder.area",
    }
    assert "wing.area" in ACTION_TARGET_MAP
    assert ACTION_TARGET_MAP["landing_gear.height"].field_path == "geometry.gear_height_m"


# --------------------------------------------------------- 3) morf önerileri


def test_morph_proposal_cycle_and_validation() -> None:
    assert [morphology.morph_proposal_for_round(i) for i in range(6)] == [
        "planform",
        "planform",
        "auto",
        "planform",
        "planform",
        "auto",
    ]
    with pytest.raises(ValueError):
        morphology.morph_proposal_for_round(-1)
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round("1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round(True)


def _plain_definition() -> AircraftDefinition:
    return AircraftDefinition.from_dict(
        {
            "aircraft_id": "jet_w9_morph_test",
            "generation": 0,
            "geometry": {
                "wingspan_m": 9.96,
                "wing_area_m2": 27.87,
                "sweep_deg": 40.0,
                "tail_volume_ratio": 0.72,
                "gear_height_m": 2.05,
                "cg_fraction": 0.31,
                "control_surface_scale": 1.0,
            },
            "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
            "engine": {"type": "turbofan", "count": 2, "max_thrust_n": 76000.0},
        }
    )


@pytest.mark.sim
def test_morph_step_proposals_select_genes_and_report() -> None:
    definition = _plain_definition()
    planform_def, planform_rep = morphology.morph_step(definition, proposal="planform")
    assert planform_rep["proposal"] == "planform"
    genes = planform_def.morph_genes
    assert genes is not None
    assert genes["camber"] == pytest.approx(0.0)  # airfoil sabit
    assert genes["taper"] == pytest.approx(0.9)
    assert genes["tip_twist_deg"] == pytest.approx(-1.2)
    assert set(planform_rep["changed_genes"]) == {"taper", "tip_twist_deg"}

    airfoil_def, airfoil_rep = morphology.morph_step(definition, proposal="airfoil")
    assert airfoil_rep["proposal"] == "airfoil"
    genes_af = airfoil_def.morph_genes
    assert genes_af is not None
    assert genes_af["camber"] == pytest.approx(0.01)
    assert genes_af["taper"] == pytest.approx(1.0)  # planform sabit
    assert genes_af["tip_twist_deg"] == pytest.approx(0.0)

    auto_def, auto_rep = morphology.morph_step(definition)  # varsayılan auto
    assert auto_rep["proposal"] == "auto"
    assert auto_def.morph_genes is not None
    assert auto_def.morph_genes["camber"] == pytest.approx(0.01)
    assert auto_def.morph_genes["taper"] == pytest.approx(0.9)

    # Determinizm: aynı girdi + aynı proposal → aynı genler (wall_s hariç).
    repeat_def, repeat_rep = morphology.morph_step(definition, proposal="planform")
    assert repeat_def.morph_genes == planform_def.morph_genes
    assert {k: v for k, v in repeat_rep.items() if k != "wall_s"} == {
        k: v for k, v in planform_rep.items() if k != "wall_s"
    }
    with pytest.raises(ValueError):
        morphology.morph_step(definition, proposal="gecersiz")


# --------------------------------------- 4) evolve_generation entegrasyonu


class _StubRunner:
    """Tier1Runner dublörü: çağrıyı (aircraft_def dâhil) kaydeder."""

    def __init__(self, workers: int = 5) -> None:
        self.workers = workers
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
    ) -> list[dict]:
        self.calls.append(
            {
                "autopilot": copy.deepcopy(autopilot_def),
                "aircraft_def": None if aircraft_def is None else copy.deepcopy(aircraft_def),
            }
        )
        return [
            {
                "scenario_id": str(item["scenario_id"]),
                "tier": "tier1",
                "outcome": "full_success",
                "max_g": 2.0,
                "failure_reasons": [],
                "tailstrike": False,
            }
            for item in scenarios
        ]


def _install_stubs(monkeypatch: pytest.MonkeyPatch) -> list[_StubRunner]:
    runners: list[_StubRunner] = []

    def factory(workers: int) -> _StubRunner:
        runner = _StubRunner(workers)
        runners.append(runner)
        return runner

    def stub_flight(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
    ) -> dict[str, Any]:
        if telemetry_path is not None:
            telemetry_path.write_text(
                TELEMETRY_HEADER
                + "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
                "0.0200,0.0000,0.3000,1.2000,3.4000\n",
                encoding="utf-8",
            )
        return {
            "outcome": "full_success",
            "reasons": [],
            "max_g": 2.0,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", stub_flight)
    monkeypatch.setattr(
        run0,
        "optimize_wing",
        lambda *args, **kwargs: (_ for _ in ()).throw(ImportError("test stub: aerosandbox yok")),
    )
    return runners


def _write_source(out_root: Path, control_causes: list[str] | None = None) -> Path:
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True, exist_ok=True)
    metrics = {
        "generation": 0,
        "full_success_rate": 0.5,
        "partial_success_rate": 0.0,
        "crash_rate": 0.0,
        "max_g_p99": 2.5,
        "rca": {"physical": [], "control": list(control_causes or [])},
    }
    (source / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False), encoding="utf-8"
    )
    return source


def _strategy(rates: tuple[float, ...] = (0.80, 0.95)) -> StrategyInput:
    return StrategyInput(
        recent_success_rates=rates,
        recent_max_g=(),
        plateau_state="evolving",
        current_action_weights={},
    )


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _run_evolve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    exploration_round: int | None,
    target_generation: int | None = None,
    rates: tuple[float, ...] = (0.80, 0.95),
) -> tuple[dict[str, Any], dict[str, Any]]:
    _install_stubs(monkeypatch)
    out_root = tmp_path / f"probe_{exploration_round}_{target_generation}"
    source = _write_source(out_root)
    kwargs: dict[str, Any] = {
        "source_run_dir": source,
        "count": 1,
        "seed": 43,
        "out_root": out_root,
        "strategy_input": _strategy(rates),
        "use_morph": False,
        "exploration_round": exploration_round,
    }
    if target_generation is not None:
        kwargs["target_generation"] = target_generation
    summary = evolve_generation(**kwargs)
    run_dir = Path(summary["run_dir"])
    autopilot = _read_json(run_dir / "autopilot_def.json")
    return summary, autopilot


def test_evolve_generation_exploration_slot_applies_live_gain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Slot 0 → yaw_pid.kp (fw_yaw_rate_kp) INCREASE w=0.35; adım %3,5 (W10 tuzu)."""
    summary, autopilot = _run_evolve(tmp_path, monkeypatch, exploration_round=0)
    exploration = summary["strategy"]["exploration"]
    assert [item["target_param"] for item in exploration] == ["yaw_pid.kp"]
    assert exploration[0]["direction"] == "increase"
    assert exploration[0]["weight"] == pytest.approx(0.35)
    before = float(DEFAULT_GAINS["fw_yaw_rate_kp"])
    expected = before * (1.0 + 0.35 * 0.10 * 1.0)
    assert autopilot["gains"]["fw_yaw_rate_kp"] == pytest.approx(expected)
    delta = summary["gains_delta"]["fw_yaw_rate_kp"]
    assert delta["before"] == pytest.approx(before)
    assert delta["after"] == pytest.approx(expected)
    actions = {item["target_param"]: item for item in summary["actions"]}
    assert actions["yaw_pid.kp"]["fate"] == "applied"
    assert any("keşif rotasyonu" in note for note in summary["strategy"]["notes"])


def test_evolve_generation_exploration_slots_yield_distinct_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, ap0 = _run_evolve(tmp_path / "a", monkeypatch, exploration_round=0)
    _, ap1 = _run_evolve(tmp_path / "b", monkeypatch, exploration_round=1)
    assert ap0["gains"]["fw_yaw_rate_kp"] != DEFAULT_GAINS["fw_yaw_rate_kp"]
    assert ap1["gains"]["fw_roll_rate_kp"] != DEFAULT_GAINS["fw_roll_rate_kp"]
    assert ap0["gains"] != ap1["gains"]


def test_evolve_generation_negative_slot_adds_no_exploration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary, autopilot = _run_evolve(tmp_path, monkeypatch, exploration_round=-1)
    assert summary["strategy"]["exploration"] == []
    assert "fw_yaw_rate_kp" not in summary.get("gains_delta", {})
    # DEFAULT_AUTOPILOT_DEF artık DEFAULT_GAINS'ten türediği için anahtar
    # sözleşmede olabilir; keşif dokunmadıysa değer varsayılanda kalır.
    assert float(
        autopilot["gains"].get("fw_yaw_rate_kp", DEFAULT_GAINS["fw_yaw_rate_kp"])
    ) == pytest.approx(DEFAULT_GAINS["fw_yaw_rate_kp"])


def test_evolve_generation_exploration_wing_area_step_reaches_aircraft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Slot 5 → wing.area (INCREASE, w=0.75): apply_actions ±%2×w×step;
    optimize_wing stub'ı yoksa gradyan bacağı raporlanır ama tur düşmez,
    gövde alanı değişir."""
    summary, _ = _run_evolve(tmp_path, monkeypatch, exploration_round=5)
    targets = [item["target_param"] for item in summary["strategy"]["exploration"]]
    assert targets == ["wing.area"]
    aircraft = _read_json(Path(summary["run_dir"]) / "aircraft_def.json")
    assert aircraft["geometry"]["wing_area_m2"] > 27.87
    actions = {item["target_param"]: item for item in summary["actions"]}
    assert actions["wing.area"]["fate"] in {"applied", "applied_gradient"}


def test_evolve_generation_morph_proposal_follows_target_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """target_generation=1 → planform (round 0); =3 → auto (round 2)."""
    seen: list[str] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 6, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        seen.append(proposal)
        return definition, {"proposal": proposal, "ran": True, "wall_s": 0.0}

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step)
    _install_stubs(monkeypatch)
    for target_generation, expected in ((1, "planform"), (3, "auto")):
        out_root = tmp_path / f"morph_{target_generation}"
        source = _write_source(out_root)
        evolve_generation(
            source_run_dir=source,
            count=1,
            seed=43,
            out_root=out_root,
            strategy_input=_strategy(),
            target_generation=target_generation,
            exploration_round=-1,
        )
        assert seen[-1] == expected
    assert seen == ["planform", "auto"]
