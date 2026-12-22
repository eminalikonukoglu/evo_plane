"""W9-B2: canlı aksiyon haritası testleri (otopilot kazançları + kanat gradyanı).

Kanıtlar:

* ``GAIN_TARGET_MAP``'teki her kazanç hedefinin anahtarı ``DEFAULT_GAINS``'te
  vardır VE ``px4_twin/controller.py`` içinde ``_gain("<anahtar>")`` ile
  gerçekten okunur (uydurma/ölü anahtar yok): ``yaw_pid.kp`` →
  ``fw_yaw_rate_kp``, ``fw.approach_speed_kt`` → ``fw_approach_speed_kt``,
  ``flare_pid.kp`` → ``fw_pitch_vs_kp`` dâhil 6 kazanç canlıdır.
* Yapı hedefleri (``flare.trigger_altitude_m`` vb.) için controller'da sayısal
  anahtar yoktur — uydurulmaz, blok adı olarak kalır.
* ``apply_gain_actions`` her canlı kazanç hedefini gerçekten günceller;
  ``coverage_table`` bunları ``apply`` + canlı okuma notuyla raporlar.
* ``wing.structural_margin`` aksiyonu ``apply_actions``'ta doğrudan alan
  yazmaz ama ``evolve_generation`` gradyan bacağını
  (``optimize_wing(impose_structural=True)`` → ``apply_optimized``) tetikler;
  ``aircraft_def`` geometrisi değişir, ``gradient_wall_s`` raporlanır,
  ``fate == "applied_gradient"`` olur ve ``actions_skipped`` yanıltmaz.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from airframe.evolve import GRADIENT_WING_TARGETS
from airframe.optimizer import OptimizeResult
from metrics.actions import ActionType, Direction, EvolutionAction
from metrics.engine import RCA_SHEAR_ENERGY_MGMT
from orchestrator import run0
from orchestrator.run0 import evolve_generation
from px4_twin import controller as controller_module
from px4_twin.controller import DEFAULT_GAINS
from px4_twin.evolve import GAIN_TARGET_MAP, apply_gain_actions, coverage_table
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)

#: W9-B2 canlı kazanç eşlemesi (controller._gain tarafından okunan gerçek anahtarlar).
_EXPECTED_LIVE_GAINS: dict[str, str] = {
    "roll_pid.kp": "fw_roll_rate_kp",
    "heading_pid.kp": "fw_roll_head_kp",
    "yaw_pid.kp": "fw_yaw_rate_kp",
    "throttle_pid.kp": "fw_throttle_kp",
    "flare_pid.kp": "fw_pitch_vs_kp",
    "fw.approach_speed_kt": "fw_approach_speed_kt",
}


def _action(
    target: str,
    atype: ActionType = ActionType.AUTOPILOT_GAIN,
    direction: Direction = Direction.INCREASE,
    weight: float = 0.9,
) -> EvolutionAction:
    """Test aksiyonu kurar."""
    return EvolutionAction(
        action_type=atype,
        target_param=target,
        direction=direction,
        weight=weight,
        rationale="test gerekçesi",
        source_cause="test",
    )


def _base_autopilot() -> dict:
    """Gen-0 taban otopilot tanımının derin kopyası."""
    return {
        **DEFAULT_AUTOPILOT_DEF,
        "gains": dict(DEFAULT_AUTOPILOT_DEF["gains"]),
        "structure": {"blocks": list(DEFAULT_AUTOPILOT_DEF["structure"]["blocks"])},
    }


# --------------------------------------------------------- otopilot canlı harita


def test_gain_target_map_matches_expected_live_mapping() -> None:
    """6 kazanç hedefi beklenen gerçek DEFAULT_GAINS anahtarlarına bağlı."""
    mapped = {
        target: spec.gain_key
        for target, spec in GAIN_TARGET_MAP.items()
        if spec.gain_key is not None
    }
    assert mapped == _EXPECTED_LIVE_GAINS
    for key in mapped.values():
        assert key in DEFAULT_GAINS


def test_every_mapped_gain_key_is_read_by_controller_gain() -> None:
    """Her eşli kazanç anahtarı controller kaynağında _gain("<anahtar>") ile okunur."""
    source = Path(controller_module.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'_gain\(\s*"([^"]+)"\s*\)', source))
    mapped = set(_EXPECTED_LIVE_GAINS.values())
    assert mapped <= used, f"controller'da okunmayan eşli kazançlar: {sorted(mapped - used)}"
    # Sesli kanıt: W8'de hiç denenmeyen üç hedef artık canlı okuma zincirinde.
    assert "fw_yaw_rate_kp" in used
    assert "fw_approach_speed_kt" in used
    assert "fw_pitch_vs_kp" in used
    assert "_approach_speed_ref" in source


def test_structural_targets_have_no_invented_controller_gain_key() -> None:
    """Yapı hedefleri (flare.trigger_altitude_m vb.) kazanç anahtarı uydurmaz."""
    for target in (
        "engine_out.recovery_block",
        "flare.trigger_altitude_m",
        "flare.speed_law_block",
    ):
        spec = GAIN_TARGET_MAP[target]
        assert spec.gain_key is None
        assert spec.structural_block is not None
    assert not any("trigger_altitude" in key for key in DEFAULT_GAINS)
    assert "flare_trigger_phase_gate" == GAIN_TARGET_MAP["flare.trigger_altitude_m"].structural_block


def test_apply_gain_actions_updates_every_live_target() -> None:
    """Altı canlı hedefin tamamı apply_gain_actions ile gerçekten güncellenir."""
    for target, gain_key in _EXPECTED_LIVE_GAINS.items():
        base = _base_autopilot()
        before = float(base["gains"].get(gain_key, DEFAULT_GAINS[gain_key]))
        if target == "fw.approach_speed_kt":
            action = _action(target, direction=Direction.DECREASE, weight=0.9)
        else:
            action = _action(target, weight=0.9)
        result = apply_gain_actions(base, [action], step_scale=2.0)
        (gain,) = result.applied_gains
        assert gain.gain_key == gain_key
        assert gain.signed_step == pytest.approx(
            (1.0 if action.direction is Direction.INCREASE else -1.0) * 0.9 * 0.10 * 2.0
        )
        assert gain.after == pytest.approx(before * (1.0 + gain.signed_step))
        assert result.definition["gains"][gain_key] == pytest.approx(gain.after)


def test_coverage_table_reports_all_live_gain_rows() -> None:
    """coverage_table: 15 apply (12 kazanç canlı + 3 blok) / 13 foreign."""
    rows = coverage_table()
    assert len(rows) == 28
    assert Counter(row["status"] for row in rows) == {"apply": 15, "foreign": 13}
    apply_rows = [row for row in rows if row["status"] == "apply"]
    gain_rows = [row for row in apply_rows if "gains." in str(row["detail"])]
    assert len(gain_rows) == 12
    assert all("canlı" in str(row["detail"]) for row in gain_rows)
    targets = {row["target_param"] for row in gain_rows}
    assert set(_EXPECTED_LIVE_GAINS) <= targets
    assert {"yaw_pid.kp", "fw.approach_speed_kt", "flare_pid.kp"} <= targets


# ------------------------------------------- wing.structural_margin gradyan yolu


def test_wing_structural_margin_is_a_gradient_target() -> None:
    """GRADIENT_WING_TARGETS wing.area + wing.structural_margin'i kapsar."""
    assert GRADIENT_WING_TARGETS == frozenset({"wing.area", "wing.structural_margin"})
    assert run0._has_wing_target([_action("wing.structural_margin", ActionType.AIRFRAME_GEOMETRY)])
    assert run0._has_wing_target([_action("wing.area", ActionType.AIRFRAME_GEOMETRY)])


class _StubRunner:
    """Tier1Runner dublörü: autopilot + aircraft_def çağrılarını kaydeder."""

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
                "autopilot": dict(autopilot_def),
                "aircraft_def": None if aircraft_def is None else dict(aircraft_def),
                "twin": bool(use_twin_commands),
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


def _install_stubs(monkeypatch: pytest.MonkeyPatch) -> tuple[list[_StubRunner], list[dict]]:
    """Tier1Runner + run_flight stub'ları."""
    runners: list[_StubRunner] = []
    flight_calls: list[dict] = []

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
        flight_calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "aircraft_def": None if aircraft_def is None else dict(aircraft_def),
            }
        )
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
    return runners, flight_calls


def _write_source(out_root: Path, causes: list[str]) -> Path:
    """Kaynak gen_000 paketi (metrics.json kanıtı)."""
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True, exist_ok=True)
    metrics = {
        "generation": 0,
        "full_success_rate": 0.5,
        "partial_success_rate": 0.0,
        "crash_rate": 0.0,
        "max_g_p99": 2.5,
        "rca": {"physical": list(causes), "control": []},
    }
    (source / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False), encoding="utf-8"
    )
    return source


def _read_json(path: Path) -> Any:
    """UTF-8 JSON okur."""
    return json.loads(path.read_text(encoding="utf-8"))


def _fake_optimize_wing(
    calls: list[dict[str, Any]],
    *,
    wingspan_m: float = 10.2,
    wing_area_m2: float = 28.5,
) -> Any:
    """Deterministik optimize_wing stub'ı: kutu içi yeni geometri döndürür."""

    def fake(
        definition: Any,
        *,
        budget_iters: int = 20,
        impose_structural: bool = False,
    ) -> OptimizeResult:
        calls.append({"budget_iters": budget_iters, "impose_structural": impose_structural})
        best = replace(
            definition,
            geometry=replace(
                definition.geometry,
                wingspan_m=wingspan_m,
                wing_area_m2=wing_area_m2,
            ),
        )
        return OptimizeResult(
            best_definition=best,
            best_objective=0.010,
            initial_objective=0.012,
            improvement_pct=16.6667,
            iterations=3,
            j_history=(0.012, 0.011, 0.010, 0.010),
            x_history=((9.96, 27.87), (10.0, 28.0), (wingspan_m, wing_area_m2),
                       (wingspan_m, wing_area_m2)),
            exit_reason="converged",
            analyze_calls=6,
            wall_time_s=0.012,
            cl_alpha_at_best=3.5,
            k_induced_at_best=0.05,
            cd0_at_best=0.02,
            start_clamped=(),
            objective_spec="test stub",
            method="test-stub",
            impose_structural=impose_structural,
        )

    return fake


def test_wing_structural_margin_triggers_gradient_leg_and_changes_aircraft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """wing.structural_margin → gradyan impose_structural=True; geometri değişir."""
    runners, flight_calls = _install_stubs(monkeypatch)
    optimize_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        run0, "optimize_wing", _fake_optimize_wing(optimize_calls, wingspan_m=10.2, wing_area_m2=28.5)
    )
    out_root = tmp_path / "run"
    source = _write_source(out_root, [RCA_SHEAR_ENERGY_MGMT])
    summary = evolve_generation(
        source_run_dir=source,
        count=1,
        seed=43,
        out_root=out_root,
        use_morph=False,
    )

    # Gradyan bacağı tetiklendi: impose_structural=True, bütçe sabiti korunur.
    (opt_call,) = optimize_calls
    assert opt_call["impose_structural"] is True
    assert opt_call["budget_iters"] == run0.GRADIENT_BUDGET_ITERS
    gradient = summary["gradient_optimizer"]
    assert gradient["ran"] is True
    assert gradient["impose_structural"] is True
    assert gradient["iterations"] == 3
    assert summary["gradient_wall_s"] is not None and summary["gradient_wall_s"] >= 0.0

    # Kader kaydı gerçeği yansıtır: skip değil applied_gradient; sayaç yanıltmaz.
    fates = {record["target_param"]: record for record in summary["actions"]}
    structural = fates["wing.structural_margin"]
    assert structural["fate"] == "applied_gradient"
    assert structural["owner"] == "a2-airframe"
    assert "gradyan optimize_wing" in structural["detail"]
    assert "wingspan_m" in structural["detail"]
    assert summary["actions_total"] == len(summary["actions"])
    assert summary["actions_gradient"] == 1
    assert summary["actions_applied"] == summary["actions_total"]
    assert summary["actions_skipped"] == 0

    # Geometri gerçekten değişti; changed_fields gradyan deltalarını taşır.
    assert set(summary["airframe_changed_fields"]) == {
        "geometry.wing_area_m2",
        "geometry.wingspan_m",
    }
    run_dir = out_root / "artifacts" / "gen1_run"
    aircraft_def = _read_json(run_dir / "aircraft_def.json")
    assert aircraft_def["geometry"]["wingspan_m"] == pytest.approx(10.2)
    assert aircraft_def["geometry"]["wing_area_m2"] == pytest.approx(28.5)

    # aircraft_def zinciri: Tier1Runner ve şampiyon run_flight aynı tanımı aldı.
    (runner,) = runners
    assert runner.calls[0]["aircraft_def"]["geometry"]["wingspan_m"] == pytest.approx(10.2)
    (flight_call,) = flight_calls
    assert flight_call["aircraft_def"]["geometry"]["wing_area_m2"] == pytest.approx(28.5)

    # evolution_diff: actions[].fate + airframe_changed_fields + gradient bloğu.
    diff = _read_json(run_dir / "evolution_diff.json")
    diff_fates = {record["target_param"]: record for record in diff["actions"]}
    assert diff_fates["wing.structural_margin"]["fate"] == "applied_gradient"
    assert diff["airframe_changed_fields"] == [
        "geometry.wing_area_m2",
        "geometry.wingspan_m",
    ]
    assert diff["gradient_optimizer"]["ran"] is True
    assert "aircraft_def" in diff["tier1_note"]


def test_wing_structural_margin_gradient_fallback_keeps_honest_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Optimizer düşerse (ImportError) yapısal marj skip kalır; uydurma applied yok."""
    _install_stubs(monkeypatch)
    monkeypatch.setattr(
        run0,
        "optimize_wing",
        lambda *args, **kwargs: (_ for _ in ()).throw(ImportError("aerosandbox yok")),
    )
    out_root = tmp_path / "run"
    source = _write_source(out_root, [RCA_SHEAR_ENERGY_MGMT])
    summary = evolve_generation(
        source_run_dir=source,
        count=1,
        seed=43,
        out_root=out_root,
        use_morph=False,
    )
    assert summary["gradient_optimizer"]["ran"] is False
    assert summary["gradient_wall_s"] is not None
    fates = {record["target_param"]: record for record in summary["actions"]}
    assert fates["wing.structural_margin"]["fate"] == "skipped"
    assert summary["actions_skipped"] == 1
    assert summary["actions_gradient"] == 0
    assert summary["airframe_changed_fields"] == []
    run_dir = out_root / "artifacts" / "gen1_run"
    aircraft_def = _read_json(run_dir / "aircraft_def.json")
    assert aircraft_def["geometry"]["wingspan_m"] == pytest.approx(9.96)
    assert aircraft_def["geometry"]["wing_area_m2"] == pytest.approx(27.87)
