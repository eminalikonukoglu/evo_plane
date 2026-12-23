"""W10 — morf arama kilidi (iki yönlü adaylar) + span-bending + slim koşu testleri.

Kapsam (W10-EVOL):

(a) ``morph_step`` iki yönlü adaylar: taper 0.9'dan taper+δ (1.0) da aday;
    alt sınırdan + yönde hareket; sonuç kutu içinde; ``planform`` ardışık
    çağrılar farklı genler; airfoil iki yönlü aday kümesi.
(b) ``morph_step`` determinizmi.
(c) ``MORPH_PROPOSAL_CYCLE`` ve ``morph_proposal_for_round`` değişmedi.
(d) ``run_generation(scenarios=...)`` verilen havuzu kullanır; ``write_telemetry
    =False`` + ``write_snapshot=False`` slim koşu → telemetri/CSV/snapshot yok,
    ``flight_summaries`` var.
(e) ``evolve_generation(morph_round=5)`` → ``morph_proposal_for_round(5)``.
(f) ``DEFAULT_LIMIT_BOX.wingspan_m == (8.0, 20.0)``.
(g) ``wing.sweep`` → ``geometry.sweep_deg`` apply_actions.
(h) span-bending: geniş b'de optimizer (gerçek VLM, küçük kutu) daha küçük b
    seçer; Gen 0 çapasında kütle oranı 1 (J değişmez).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from airframe.definition import AircraftDefinition
from airframe.limit_box import DEFAULT_LIMIT_BOX
from orchestrator import run0
from orchestrator.run0 import evolve_generation, run_generation
from scenarios.mission import gen_mission_scenarios

TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)


def _strip_wall(report: dict[str, Any]) -> dict[str, Any]:
    """``wall_s`` (ölçülen süre) hariç rapor kopyası."""
    return {key: value for key, value in report.items() if key != "wall_s"}


def _full_summary(scenario: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario_id": str(scenario["scenario_id"]),
        "tier": "tier1",
        "outcome": "full_success",
        "max_g": 2.0,
        "failure_reasons": [],
        "tailstrike": False,
    }


def _write_minimal_telemetry(path: Path) -> None:
    path.write_text(
        TELEMETRY_HEADER
        + "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
        "0.0200,0.0000,0.3000,1.2000,3.4000\n",
        encoding="utf-8",
    )


# ------------------------------------------------------- (a)/(b) morph_step


def test_morph_step_two_directional_planform_reaches_plus_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W10(a): taper 0.9'dan taper+δ (1.0) da aday; ardışık çağrılar farklı genler."""
    pytest.importorskip("aerosandbox")
    from airframe import morphology
    from airframe.morphology import PLANFORM_BOUNDS, MorphGenes, morph_step

    base = AircraftDefinition.example()
    # 1) taper 0.9'dan iki yön: +δ adayı (1.0, −1.2) gerçekten değerlendirilir.
    start = replace(
        base,
        morph_genes={
            "camber": 0.0,
            "camber_pos": 0.4,
            "thickness": 0.12,
            "taper": 0.9,
            "tip_twist_deg": -1.2,
        },
    )
    seen: list[tuple[float, float]] = []
    real_trim = morphology._wing_cdi_trim

    def spy(layout: Any, airfoil_genes: Any, taper: float, twist_deg: float, **kw: Any) -> float:
        seen.append((round(float(taper), 4), round(float(twist_deg), 3)))
        return real_trim(layout, airfoil_genes, taper, twist_deg, **kw)

    monkeypatch.setattr(morphology, "_wing_cdi_trim", spy)
    stepped, report = morph_step(start, proposal="planform")
    assert (1.0, -1.2) in seen  # taper+δ adayı 0.9'dan değerlendirildi
    assert (0.8, -1.2) in seen  # taper−δ adayı da listede
    assert stepped.morph_genes is not None
    genes = MorphGenes(**stepped.morph_genes)
    lo_t, hi_t = PLANFORM_BOUNDS["taper"]
    lo_w, hi_w = PLANFORM_BOUNDS["tip_twist_deg"]
    assert lo_t <= genes.taper <= hi_t
    assert lo_w <= genes.tip_twist_deg <= hi_w
    assert report["changed_genes"]

    # 2) Alt sınırdan + yönde hareket: taper 0.30 → 0.40 (eski tek yönlü adım
    #    aşağı gidemezdi; iki yönlü arama yukarı çıkar).
    low = replace(base, morph_genes={"taper": 0.30, "tip_twist_deg": 0.0})
    raised, raised_report = morph_step(low, proposal="planform")
    assert raised.morph_genes is not None
    assert raised.morph_genes["taper"] == pytest.approx(0.40)
    assert raised.morph_genes["tip_twist_deg"] == pytest.approx(0.0)
    assert raised_report["changed_genes"] == ["taper"]

    # 3) planform ardışık çağrılar farklı genler üretir (tekrar kilidi kırıldı).
    first, first_report = morph_step(base, proposal="planform")
    second, second_report = morph_step(first, proposal="planform")
    assert first.morph_genes is not None and second.morph_genes is not None
    assert first.morph_genes["taper"] == pytest.approx(0.9)
    assert first.morph_genes["tip_twist_deg"] == pytest.approx(-1.2)
    assert second.morph_genes != first.morph_genes
    assert second.morph_genes["taper"] == pytest.approx(0.8)
    assert second.morph_genes["tip_twist_deg"] == pytest.approx(-2.4)
    assert second_report["before"] == first_report["after"]
    for definition in (first, second):
        assert definition.morph_genes is not None
        MorphGenes(**definition.morph_genes)


def test_morph_step_two_directional_airfoil_candidates_stay_in_box(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W10(a): airfoil adayları ± yönlü (camber±, thickness±, camber_pos±)."""
    pytest.importorskip("aerosandbox")
    from airframe import morphology
    from airframe.morphology import AIRFOIL_BOUNDS, MorphGenes, morph_step

    base = AircraftDefinition.example()
    start = replace(base, morph_genes={"camber": 0.01, "thickness": 0.12})
    evaluated: list[dict[str, float]] = []
    real_eval = morphology.airfoil_eval

    def spy(genes: Any, **kw: Any) -> dict[str, Any]:
        evaluated.append(morphology.genes_to_plain(genes))
        return real_eval(genes, **kw)

    monkeypatch.setattr(morphology, "airfoil_eval", spy)
    stepped, report = morph_step(start, proposal="airfoil")
    assert report["evaluations"]["airfoil"] == 6
    assert report["evaluations"]["planform"] == 0
    # evaluated[0] = taban (af_before); adaylar sırayla evaluated[1:7].
    assert evaluated[0]["camber"] == pytest.approx(0.01)
    candidates = evaluated[1:7]
    assert candidates[0]["camber"] == pytest.approx(0.02)  # camber +0.01
    assert candidates[1]["camber"] == pytest.approx(0.0)  # camber −0.01
    assert candidates[2]["thickness"] == pytest.approx(0.11)  # kalınlık −0.01
    assert candidates[3]["thickness"] == pytest.approx(0.13)  # kalınlık +0.01
    assert candidates[4]["camber_pos"] == pytest.approx(0.35)  # pos −0.05
    assert candidates[5]["camber_pos"] == pytest.approx(0.45)  # pos +0.05
    assert stepped.morph_genes is not None
    genes = MorphGenes(**stepped.morph_genes)
    assert AIRFOIL_BOUNDS["m"][0] <= genes.camber <= AIRFOIL_BOUNDS["m"][1]
    assert AIRFOIL_BOUNDS["p"][0] <= genes.camber_pos <= AIRFOIL_BOUNDS["p"][1]
    assert AIRFOIL_BOUNDS["t"][0] <= genes.thickness <= AIRFOIL_BOUNDS["t"][1]
    assert stepped.morph_genes["taper"] == pytest.approx(1.0)
    assert stepped.morph_genes["tip_twist_deg"] == pytest.approx(0.0)


def test_morph_step_is_deterministic() -> None:
    """W10(b): aynı girdi + öneri → aynı tanım ve rapor (wall_s hariç)."""
    pytest.importorskip("aerosandbox")
    from airframe.morphology import morph_step

    base = AircraftDefinition.example()
    for proposal in ("auto", "planform", "airfoil"):
        first_def, first_rep = morph_step(base, proposal=proposal)
        second_def, second_rep = morph_step(base, proposal=proposal)
        assert first_def == second_def
        assert first_def.morph_genes == second_def.morph_genes
        assert _strip_wall(first_rep) == _strip_wall(second_rep)


def test_morph_proposal_cycle_unchanged() -> None:
    """W10(c): MORPH_PROPOSAL_CYCLE ve morph_proposal_for_round pinleri korunur."""
    from airframe import morphology

    assert morphology.MORPH_PROPOSAL_CYCLE == ("planform", "planform", "auto")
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


# ------------------------------------------- (d) run_generation slim/veri havuzu


def test_run_generation_uses_given_scenarios_and_slim_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W10(d): verilen havuz yeniden üretilmez; slim koşu telemetri/snapshot yazmaz."""
    # W12 D3: varsayılan işçi resolve_workers() (düşük çekirdekli CI'da 1 olabilir) →
    # 2 senaryonun 2 işçiyle koşması için ortam açıkça verilir.
    monkeypatch.setenv("EVO_WORKERS", "8")
    pool = gen_mission_scenarios(2, 123)
    assert len(pool) == 2
    created: list[Any] = []

    class _StrictRunner:
        def __init__(self, workers: int = 5) -> None:
            self.workers = workers
            self.calls: list[dict[str, Any]] = []

        def run(
            self,
            scenarios: list[dict],
            tag: str,
            autopilot_def: dict,
            aircraft_def: dict | None = None,
        ) -> list[dict]:
            # Eski imza (cruise_speedup/twin kwarg'ı yok): varsayılan 1.0'da
            # yeni kwarg gönderilmez.
            self.calls.append(
                {
                    "workers": self.workers,
                    "scenarios": [dict(item) for item in scenarios],
                    "aircraft_def": aircraft_def,
                }
            )
            return [_full_summary(item) for item in scenarios]

    def runner_factory(workers: int) -> _StrictRunner:
        runner = _StrictRunner(workers)
        created.append(runner)
        return runner

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("slim koşuda run_flight/SnapshotWriter çağrılmamalı")

    monkeypatch.setattr(run0, "Tier1Runner", runner_factory)
    monkeypatch.setattr(run0, "run_flight", forbidden)
    monkeypatch.setattr(run0, "SnapshotWriter", forbidden)

    out_root = tmp_path / "run"
    summary = run_generation(
        scenarios=pool,
        out_root=out_root,
        generation=1,
        write_telemetry=False,
        write_snapshot=False,
    )

    # Havuz: verilen senaryolar kullanıldı ve scenarios.json'a aynen yazıldı.
    (runner,) = created
    assert [item["scenario_id"] for item in runner.calls[0]["scenarios"]] == [
        item["scenario_id"] for item in pool
    ]
    run_dir = out_root / "artifacts" / "gen1_run"
    written = json.loads((run_dir / "scenarios.json").read_text(encoding="utf-8"))
    assert written == pool
    plan = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
    assert plan["scenario_pool_size"] == 2
    assert summary["count"] == 2
    assert summary["workers"] == 2
    assert summary["champion_scenario_id"] == pool[0]["scenario_id"]

    # flight_summaries + metrikler var; telemetri/CSV/snapshot yok.
    summaries = json.loads((run_dir / "flight_summaries.json").read_text(encoding="utf-8"))
    assert len(summaries) == 2
    assert summary["success_rate"] == pytest.approx(1.0)
    assert summary["champion_csv_path"] == ""
    assert summary["champion_result_path"] == ""
    assert list(run_dir.glob("champion_flight_*")) == []
    assert summary["snapshot_dir"] is None
    assert summary["manifest_path"] == ""
    assert summary["metrics_path"] == ""
    assert summary["manifest_sha256"] == ""
    assert not (run_dir / "gen_001").exists()
    assert not (run_dir / "gen_001" / "snapshot_manifest.json").exists()
    # plan/scenarios/summaries dışında iz dosyası yazılmadı.
    assert (run_dir / "flight_summaries.json").is_file()
    events = [
        json.loads(line)
        for line in (out_root / "gen_events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert events[-1]["event"] == "gen0_run_complete"
    assert events[-1]["manifest"] == ""
    assert events[-1]["sha256"] == ""


def test_run_generation_cruise_speedup_reaches_runner_and_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W10(d): cruise_speedup hem Tier1Runner.run hem şampiyon run_flight'a geçer."""
    runner_calls: list[dict[str, Any]] = []
    flight_calls: list[dict[str, Any]] = []

    class _KwRunner:
        def __init__(self, workers: int = 5) -> None:
            self.workers = workers

        def run(
            self,
            scenarios: list[dict],
            tag: str,
            autopilot_def: dict,
            *,
            use_twin_commands: bool = False,
            cruise_speedup: float = 1.0,
            aircraft_def: dict | None = None,
        ) -> list[dict]:
            runner_calls.append(
                {
                    "twin": bool(use_twin_commands),
                    "cruise_speedup": float(cruise_speedup),
                    "aircraft_def": aircraft_def,
                }
            )
            return [_full_summary(item) for item in scenarios]

    def flight_stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        aircraft_def: dict | None = None,
    ) -> dict[str, Any]:
        flight_calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "twin": bool(use_twin_commands),
                "cruise_speedup": float(cruise_speedup),
            }
        )
        if telemetry_path is not None:
            _write_minimal_telemetry(telemetry_path)
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    monkeypatch.setattr(run0, "Tier1Runner", _KwRunner)
    monkeypatch.setattr(run0, "run_flight", flight_stub)
    out_root = tmp_path / "run"

    summary = run_generation(
        count=2,
        seed=7,
        out_root=out_root,
        generation=1,
        use_twin_commands=True,
        write_snapshot=False,
        cruise_speedup=3.0,
    )

    assert runner_calls[0]["cruise_speedup"] == pytest.approx(3.0)
    assert runner_calls[0]["twin"] is True
    assert len(flight_calls) == 1
    assert flight_calls[0]["cruise_speedup"] == pytest.approx(3.0)
    assert flight_calls[0]["twin"] is True
    run_dir = out_root / "artifacts" / "gen1_run"
    assert Path(summary["champion_csv_path"]).is_file()
    assert Path(summary["champion_result_path"]).is_file()
    assert summary["snapshot_dir"] is None
    assert summary["manifest_sha256"] == ""
    assert not (run_dir / "gen_001").exists()


# ---------------------------------- (e) evolve_generation morph_round


def test_evolve_generation_morph_round_five_uses_proposal_for_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W10(e): evolve_generation(morph_round=5) → morph_proposal_for_round(5)."""
    morphology = pytest.importorskip("airframe.morphology")
    calls: list[dict[str, Any]] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        calls.append({"aircraft_id": definition.aircraft_id, "budget": budget, "proposal": proposal})
        return replace(definition), {"before": {}, "after": {}, "delta": {}, "wall_s": 0.0}

    class _Runner:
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
            self.calls.append({"ids": [str(s["scenario_id"]) for s in scenarios]})
            return [_full_summary(item) for item in scenarios]

    runners: list[_Runner] = []

    def runner_factory(workers: int) -> _Runner:
        runner = _Runner(workers)
        runners.append(runner)
        return runner

    def flight_stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
    ) -> dict[str, Any]:
        if telemetry_path is not None:
            _write_minimal_telemetry(telemetry_path)
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step, raising=False)
    monkeypatch.setattr(run0, "Tier1Runner", runner_factory)
    monkeypatch.setattr(run0, "run_flight", flight_stub)

    out_root = tmp_path / "run"
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True)
    (source / "metrics.json").write_text(
        json.dumps(
            {
                "generation": 0,
                "full_success_rate": 0.5,
                "partial_success_rate": 0.0,
                "crash_rate": 0.0,
                "max_g_p99": 2.5,
                "rca": {"physical": [], "control": []},
            }
        ),
        encoding="utf-8",
    )

    summary = evolve_generation(
        source_run_dir=source,
        count=1,
        seed=43,
        use_twin=True,
        out_root=out_root,
        morph_round=5,
    )

    expected = morphology.morph_proposal_for_round(5)
    assert expected == "auto"  # round 0 = planform olurdu; 5 açıkça auto seçer
    assert [item["proposal"] for item in calls] == [expected]
    assert calls[0]["budget"] == 10
    assert summary["morph_optimizer"]["proposal"] == expected
    assert summary["morph_optimizer"]["ran"] is True
    diff = json.loads(
        (out_root / "artifacts" / "gen1_run" / "evolution_diff.json").read_text(
            encoding="utf-8"
        )
    )
    assert diff["morph_optimizer"]["proposal"] == expected


# ------------------------------------------ (f)/(g) limit box + wing.sweep


def test_default_limit_box_wingspan_upper_bound_is_twenty() -> None:
    """W10(f): DEFAULT_LIMIT_BOX.wingspan_m == (8.0, 20.0) (14 m duvarı kalktı)."""
    assert DEFAULT_LIMIT_BOX.wingspan_m == (8.0, 20.0)
    assert DEFAULT_LIMIT_BOX.sweep_deg == (0.0, 45.0)


def test_wing_sweep_action_applies_to_sweep_deg_with_box_clamp() -> None:
    """W10(g): wing.sweep → geometry.sweep_deg; ±%4 adım; 45° üst sınırı kırpılır."""
    from airframe.evolve import ACTION_TARGET_MAP, apply_actions
    from metrics.actions import ActionType, Direction, EvolutionAction

    spec = ACTION_TARGET_MAP["wing.sweep"]
    assert spec.field_path == "geometry.sweep_deg"
    assert spec.step_fraction == pytest.approx(0.04)
    assert spec.owner == "a2-airframe"

    def action(
        direction: Direction = Direction.INCREASE, weight: float = 0.5
    ) -> EvolutionAction:
        return EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="wing.sweep",
            direction=direction,
            weight=weight,
            rationale="test",
            source_cause="test",
        )

    base = AircraftDefinition.example()
    up = apply_actions(base, [action()])
    assert up.clamped == () and up.skipped == ()
    (applied,) = up.applied
    assert applied.field_path == "geometry.sweep_deg"
    assert applied.signed_step == pytest.approx(0.5 * 0.04)
    assert applied.after == pytest.approx(40.0 * 1.02)
    assert applied.after == pytest.approx(up.definition.geometry.sweep_deg)

    down = apply_actions(base, [action(Direction.DECREASE, 1.0)])
    assert down.definition.geometry.sweep_deg == pytest.approx(40.0 * 0.96)

    near_top = replace(base, geometry=replace(base.geometry, sweep_deg=44.0))
    clamped = apply_actions(near_top, [action(Direction.INCREASE, 1.0)])
    (record,) = clamped.clamped
    assert record.requested == pytest.approx(44.0 * 1.04)
    assert record.applied == pytest.approx(45.0)
    assert record.bound == "high"
    assert clamped.definition.geometry.sweep_deg == pytest.approx(45.0)


# --------------------------------------------------- (h) span-bending


def test_span_bending_feedback_anchor_and_wide_span_penalty() -> None:
    """W10(h): Gen 0 çapasında kütle oranı 1 (J aynı); geniş b'de kütle artar."""
    from airframe.optimizer import _structural_feedback

    base = AircraftDefinition.example()
    anchor = _structural_feedback(base, base.geometry.wing_area_m2, base.geometry.wingspan_m)
    assert anchor["mass_ratio"] == pytest.approx(1.0)
    assert anchor["delta_empty_kg"] == pytest.approx(0.0)
    assert anchor["mtow_est_kg"] == pytest.approx(base.mass.mtow_kg)

    # Tanım içinden okuma (span_m=None) açık span ile aynı.
    same = _structural_feedback(base, base.geometry.wing_area_m2)
    assert same["mass_ratio"] == pytest.approx(1.0)

    wide = _structural_feedback(base, base.geometry.wing_area_m2, 18.0)
    expected_factor = (18.0 / base.geometry.wingspan_m) ** anchor["span_bending_exponent"]
    assert wide["span_factor"] == pytest.approx(expected_factor)
    assert wide["mass_ratio"] == pytest.approx(expected_factor)
    assert wide["delta_empty_kg"] > 0.0
    assert wide["mtow_est_kg"] > base.mass.mtow_kg
    assert wide["mtow_est_kg"] == pytest.approx(
        base.mass.mtow_kg
        + wide["wing_mass_fraction"] * base.mass.empty_kg * (expected_factor - 1.0)
    )


def test_optimizer_span_bending_picks_smaller_span_in_default_box() -> None:
    """W10(h): gerçek VLM — varsayılan kutuda (8–20 m) optimizer 20 m duvarına
    yapışmaz; span-bending kütlesi optimumu iç bölgeye (b ≈ 18.6 m) çeker."""
    pytest.importorskip("aerosandbox")
    from airframe.optimizer import optimize_wing

    base = AircraftDefinition.example()
    result = optimize_wing(base, budget_iters=15, impose_structural=True)

    best = result.best_definition.geometry
    assert result.impose_structural is True
    assert result.best_objective < result.initial_objective
    # Kutu üst sınırı 20 m: optimum duvara yapışmadan içeride kalır.
    assert 9.96 < best.wingspan_m < 19.8
    assert DEFAULT_LIMIT_BOX.wingspan_m[0] <= best.wingspan_m <= DEFAULT_LIMIT_BOX.wingspan_m[1]
    # Span-bending kütle terimi aktiftir (geniş kanat kendi kütlesini öder).
    assert result.mtow_est_at_best > base.mass.mtow_kg
    assert result.n_limit_at_best <= 3.0
