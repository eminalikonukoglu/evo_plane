"""W9-B2: boost merdiveni adım büyütme + deterministik çeşitlendirme testleri.

W8 bulgusu: ``adapt_actions`` boost'u ağırlığa çarpıp 1.0'a normalize
ettiğinden göreli ağırlıklar ve adımlar ×2/×3/×4'te donuyordu; 30 epokta
yalnız 5 tanım oluştu. Bu dosya:

* ``adapt_actions`` çıktısının boost ×1/×2/×3/×4 için farklı ``step_scale``
  ürettiğini, ağırlıkların boost ile normalize edilmediğini (tilt/rescale
  ayrı kaldığını) ve durgun tur ≥ 2'de yön çeşitlendirmesinin deterministik
  döngüyle uygulandığını,
* ``apply_gain_actions`` / ``apply_actions`` / ``apply_profile_actions``
  adımlarının ``step_scale`` ile kesin artan ve güvenlik tavanı içinde
  büyüdüğünü (varsayılan 1.0 geriye uyum; bant dışı ``ValueError``),
* ``evolve_generation`` aynı kaynak şampiyondan boost ×1 ile ×2'nin farklı
  ``autopilot_def.gains`` ürettiğini ve ardışık 3 durgun turun (stagnant 1/2/3)
  birbirinden farklı gains/profile/aircraft_def adayları ürettiğini kanıtlar.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from airframe.definition import AircraftDefinition
from airframe.evolve import apply_actions
from metrics.actions import ActionType, Direction, EvolutionAction, recommend
from metrics.engine import RCA_TRAJECTORY_TRACKING_WEAKNESS
from metrics.strategy import (
    MAX_STEP_SCALE,
    AdaptiveActions,
    StrategyInput,
    adapt_actions,
)
from orchestrator import run0
from orchestrator.run0 import evolve_generation
from px4_twin.controller import DEFAULT_GAINS
from px4_twin.evolve import (
    MAX_ABS_SIGNED_STEP,
    apply_gain_actions,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
from scenarios.mission import apply_profile_actions

TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)


def _strategy(
    rates: tuple[float, ...],
    *,
    state: str = "evolving",
    current: dict[str, float] | None = None,
) -> StrategyInput:
    """Oran geçmişinden StrategyInput kurar (plateau_state verilen)."""
    return StrategyInput(
        recent_success_rates=rates,
        recent_max_g=(),
        plateau_state=state,
        current_action_weights=current or {},
    )


def _action(
    target: str,
    atype: ActionType,
    direction: Direction = Direction.INCREASE,
    weight: float = 0.9,
) -> EvolutionAction:
    """Test aksiyonu kurar (EvolutionAction frozen sözleşmesi)."""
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


# ------------------------------------------------- adapt_actions: step_scale


def test_adapt_actions_step_scale_follows_boost_ladder() -> None:
    """Durgun tur 0/1/2/3 → boost ×1/×2/×3/×4 ve step_scale aynı merdiven."""
    actions = recommend({"root_causes": [RCA_TRAJECTORY_TRACKING_WEAKNESS]})
    assert [(a.target_param, a.weight) for a in actions] == [
        ("roll_pid.kp", 0.90),
        ("heading_pid.ki", 0.60),
        ("heading_pid.kp", 0.60),
        ("roll_att_pid.kp", 0.60),
        ("xtk_pid.kp", 0.60),
        ("roll_att_pid.ki", 0.40),
        ("xtk_pid.kd", 0.40),
        ("xtk_pid.ki", 0.40),
    ]

    cases = [
        # (oranlar, beklenen streak, beklenen boost, beklenen flips)
        ((0.80, 0.95), 0, 1.0, ()),
        ((0.90, 0.90), 1, 2.0, ()),
        ((0.90, 0.90, 0.90), 2, 3.0, ("xtk_pid.ki",)),
        ((0.90, 0.90, 0.90, 0.90), 3, 4.0, ("xtk_pid.kd",)),
    ]
    seen_scales: list[float] = []
    for rates, streak, boost, flips in cases:
        result = adapt_actions(actions, _strategy(rates))
        assert isinstance(result, AdaptiveActions)
        assert result.stagnant_rounds == streak
        assert result.boost_factor == pytest.approx(boost)
        assert result.step_scale == pytest.approx(boost)
        assert result.diversity_flips == flips
        # Boost ağırlığa KARIŞMAZ: tablo ağırlıkları korunur, 1.0'a normalize
        # edilip boost iptal edilmez.
        weights = {a.target_param: a.weight for a in result.actions}
        assert weights == {
            "roll_pid.kp": pytest.approx(0.90),
            "heading_pid.kp": pytest.approx(0.60),
            "heading_pid.ki": pytest.approx(0.60),
            "roll_att_pid.kp": pytest.approx(0.60),
            "xtk_pid.kp": pytest.approx(0.60),
            "roll_att_pid.ki": pytest.approx(0.40),
            "xtk_pid.kd": pytest.approx(0.40),
            "xtk_pid.ki": pytest.approx(0.40),
        }
        seen_scales.append(result.step_scale)

    assert seen_scales == [1.0, 2.0, 3.0, 4.0]
    assert len(set(seen_scales)) == 4


def test_adapt_actions_plateau_forced_boost_keeps_step_scale_and_no_flip() -> None:
    """plateau_state='plateau' tek oranla bile ×2 boost/step_scale verir; yön değişmez."""
    actions = recommend({"root_causes": [RCA_TRAJECTORY_TRACKING_WEAKNESS]})
    result = adapt_actions(actions, _strategy((0.90,), state="plateau"))
    assert result.stagnant_rounds == 0  # ham sayaç; boost plateau kararıyla ×2
    assert result.boost_factor == pytest.approx(2.0)
    assert result.step_scale == pytest.approx(2.0)
    assert result.diversity_flips == ()
    assert [a.direction for a in result.actions] == [Direction.INCREASE] * len(actions)


def test_adapt_actions_landing_tilt_rescale_does_not_cancel_boost() -> None:
    """İniş eğimi + rescale korunur; boost yalnız step_scale'i büyütür."""
    actions = recommend({"root_causes": ["wind_shear_energy_mgmt"]})
    # wind_shear_energy_mgmt iniş-kritik (LANDING_CAUSE_LABELS) → pay %100,
    # dominant=True; approach.speed_margin_kt ×1.25 eğimi peak'i 1.0'a taşır.
    no_boost = adapt_actions(actions, _strategy((0.80, 0.95)))
    boosted = adapt_actions(actions, _strategy((0.90, 0.90)))
    assert no_boost.landing_dominant is True
    assert boosted.landing_dominant is True
    assert no_boost.rescale_factor < 1.0
    assert boosted.rescale_factor == pytest.approx(no_boost.rescale_factor)
    assert no_boost.step_scale == pytest.approx(1.0)
    assert boosted.step_scale == pytest.approx(2.0)
    weights_no = {a.target_param: a.weight for a in no_boost.actions}
    weights_boost = {a.target_param: a.weight for a in boosted.actions}
    assert weights_no == weights_boost  # ağırlık vektörü boost'tan bağımsız
    landing = next(a for a in boosted.actions if a.target_param == "approach.speed_margin_kt")
    assert landing.weight == pytest.approx(1.0)  # eğim tavanı korunur
    assert any("step_scale" in note for note in boosted.notes)
    assert any("yeniden ölçekleme" in note for note in boosted.notes)


def test_adapt_actions_diversity_cycle_is_deterministic_and_replayable() -> None:
    """Aynı girdi aynı AdaptiveActions; durgun tur döngüsü yönleri sırayla çevirir."""
    actions = recommend({"root_causes": [RCA_TRAJECTORY_TRACKING_WEAKNESS]})
    first = adapt_actions(actions, _strategy((0.90, 0.90, 0.90)))
    second = adapt_actions(actions, _strategy((0.90, 0.90, 0.90)))
    assert first == second

    # Durgun tur 2 → en zayıf (xtk_pid.ki), 3 → xtk_pid.kd; 4 → roll_att_pid.ki.
    base_dirs = {a.target_param: Direction.INCREASE for a in actions}
    for rates, weakest in [
        ((0.9, 0.9, 0.9), "xtk_pid.ki"),
        ((0.9,) * 4, "xtk_pid.kd"),
        ((0.9,) * 5, "roll_att_pid.ki"),
    ]:
        adapted = adapt_actions(actions, _strategy(rates))
        expected = {**base_dirs, weakest: Direction.DECREASE}
        assert {a.target_param: a.direction for a in adapted.actions} == expected


# ------------------------------------------------- apply_gain_actions: adım


def test_apply_gain_actions_step_scale_ladder_distinct_and_increasing() -> None:
    """Aynı kaynak tanımdan fw_roll_head_kp: ×1→1.09, ×2→1.18, ×3→1.27, ×4→1.36."""
    base = {**_base_autopilot(), "gains": {"fw_roll_head_kp": 1.0}}
    action = _action("heading_pid.kp", ActionType.AUTOPILOT_GAIN, weight=0.90)

    afters = []
    steps = []
    for scale in (1.0, 2.0, 3.0, 4.0):
        result = apply_gain_actions(base, [action], step_scale=scale)
        (gain,) = result.applied_gains
        assert gain.gain_key == "fw_roll_head_kp"
        assert gain.step_scale == pytest.approx(scale)
        assert gain.signed_step == pytest.approx(0.90 * 0.10 * scale)
        assert abs(gain.signed_step) <= MAX_ABS_SIGNED_STEP + 1e-12
        afters.append(gain.after)
        steps.append(gain.signed_step)

    assert afters == pytest.approx([1.09, 1.18, 1.27, 1.36])
    assert all(later > earlier for earlier, later in itertools.pairwise(afters))
    assert len(set(steps)) == 4


def test_apply_gain_actions_default_step_scale_is_backward_compatible() -> None:
    """step_scale verilmezse eski davranış birebir: ×1 adım."""
    base = _base_autopilot()
    result = apply_gain_actions(base, [_action("roll_pid.kp", ActionType.AUTOPILOT_GAIN, weight=0.9)])
    (gain,) = result.applied_gains
    assert gain.step_scale == pytest.approx(1.0)
    assert gain.signed_step == pytest.approx(0.09)
    assert gain.after == pytest.approx(DEFAULT_GAINS["fw_roll_rate_kp"] * 1.09)


def test_apply_gain_actions_max_step_scale_stays_positive_both_directions() -> None:
    """×4 + weight 1.0 + DECREASE bile pozitif kalır (0.60×kazanç; RuntimeError yolu yok)."""
    base = {**_base_autopilot(), "gains": {"fw_yaw_rate_kp": 1.0}}
    action = _action(
        "yaw_pid.kp",
        ActionType.AUTOPILOT_GAIN,
        direction=Direction.DECREASE,
        weight=1.0,
    )
    result = apply_gain_actions(base, [action], step_scale=MAX_STEP_SCALE)
    (gain,) = result.applied_gains
    assert gain.signed_step == pytest.approx(-0.40)
    assert gain.after == pytest.approx(0.60)
    assert gain.after > 0.0
    assert result.definition["gains"]["fw_yaw_rate_kp"] == pytest.approx(0.60)


@pytest.mark.parametrize("bad", [0.0, 0.2, 4.5, -1.0, float("nan"), float("inf")])
def test_apply_gain_actions_rejects_step_scale_out_of_band(bad: float) -> None:
    """Adım çarpanı [0.25, 4.0] ve sonlu değilse Türkçe ValueError."""
    with pytest.raises(ValueError, match="step_scale"):
        apply_gain_actions(_base_autopilot(), [_action("roll_pid.kp", ActionType.AUTOPILOT_GAIN)],
                           step_scale=bad)


def test_apply_gain_actions_rejects_non_numeric_step_scale() -> None:
    """bool/dizge adım çarpanı TypeError (sayısal değil)."""
    for bad in (True, "2.0", None):
        with pytest.raises(TypeError, match="step_scale"):
            apply_gain_actions(
                _base_autopilot(),
                [_action("roll_pid.kp", ActionType.AUTOPILOT_GAIN)],
                step_scale=bad,  # type: ignore[arg-type]
            )


# ---------------------------------------- apply_actions / profile: adım


def test_apply_actions_step_scale_scales_wing_step_distinctly() -> None:
    """wing.area adımı step_scale ile büyür: ×1..×4 farklı ve artan."""
    example = AircraftDefinition.example()
    action = _action("wing.area", ActionType.AIRFRAME_GEOMETRY, weight=0.6)
    afters = []
    for scale in (1.0, 2.0, 3.0, 4.0):
        result = apply_actions(example, [action], step_scale=scale)
        (applied,) = result.applied
        assert applied.signed_step == pytest.approx(0.6 * 0.02 * scale)
        afters.append(applied.after)
    assert afters == pytest.approx(
        [27.87 * (1.0 + 0.6 * 0.02 * scale) for scale in (1.0, 2.0, 3.0, 4.0)]
    )
    assert all(later > earlier for earlier, later in itertools.pairwise(afters))


@pytest.mark.parametrize("bad", [0.0, 0.2, 4.5, float("nan")])
def test_apply_actions_rejects_step_scale_out_of_band(bad: float) -> None:
    """apply_actions (gövde) step_scale bant dışı ValueError."""
    with pytest.raises(ValueError, match="step_scale"):
        apply_actions(
            AircraftDefinition.example(),
            [_action("wing.area", ActionType.AIRFRAME_GEOMETRY)],
            step_scale=bad,
        )


def test_apply_profile_actions_step_scale_scales_speed_step_distinctly() -> None:
    """profile.approach_speed adımı ×1..×4: -4.5 / -9.0 / -13.5 / -18.0 kt."""
    action = _action(
        "profile.approach_speed",
        ActionType.MISSION_PROFILE,
        direction=Direction.DECREASE,
        weight=0.9,
    )
    steps: list[float] = []
    afters: list[float] = []
    for scale in (1.0, 2.0, 3.0, 4.0):
        result = apply_profile_actions([action], step_scale=scale)
        (record,) = result.applied
        steps.append(record.signed_step_kt)
        afters.append(record.after_kt)
    assert steps == pytest.approx([-4.5, -9.0, -13.5, -18.0])
    assert afters == pytest.approx([175.5, 171.0, 166.5, 162.0])
    assert all(later < earlier for earlier, later in itertools.pairwise(afters))


@pytest.mark.parametrize("bad", [0.0, 0.1, 4.5, float("nan")])
def test_apply_profile_actions_rejects_step_scale_out_of_band(bad: float) -> None:
    """apply_profile_actions step_scale bant dışı ValueError."""
    action = _action("profile.approach_speed", ActionType.MISSION_PROFILE, weight=0.9)
    with pytest.raises(ValueError, match="step_scale"):
        apply_profile_actions([action], step_scale=bad)


def test_apply_profile_actions_rejects_non_numeric_step_scale() -> None:
    """Profil adım çarpanı bool/dizge TypeError."""
    action = _action("profile.approach_speed", ActionType.MISSION_PROFILE, weight=0.9)
    with pytest.raises(TypeError, match="step_scale"):
        apply_profile_actions([action], step_scale=True)  # type: ignore[arg-type]


# ------------------------------------------------- evolve_generation: uçtan uca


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


def _install_stubs(monkeypatch: pytest.MonkeyPatch) -> list[_StubRunner]:
    """Tier1Runner + run_flight stub'ları (evolve_generation için)."""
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


def _write_source(out_root: Path, control_causes: list[str]) -> Path:
    """Kaynak gen_000 paketi (metrics.json kanıtı) yazar."""
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True, exist_ok=True)
    metrics = {
        "generation": 0,
        "full_success_rate": 0.5,
        "partial_success_rate": 0.0,
        "crash_rate": 0.0,
        "max_g_p99": 2.5,
        "rca": {"physical": [], "control": list(control_causes)},
    }
    (source / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False), encoding="utf-8"
    )
    return source


def _read_json(path: Path) -> Any:
    """UTF-8 JSON dosyası okur."""
    return json.loads(path.read_text(encoding="utf-8"))


def test_evolve_generation_boost_x1_vs_x2_produces_different_gains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aynı kaynak + boost ×1 vs ×2 → farklı autopilot_def.gains (1.09× vs 1.18×)."""
    runners = _install_stubs(monkeypatch)
    cause = [RCA_TRAJECTORY_TRACKING_WEAKNESS]

    out_one = tmp_path / "boost1"
    source_one = _write_source(out_one, cause)
    summary_one = evolve_generation(
        source_run_dir=source_one,
        count=1,
        seed=43,
        out_root=out_one,
        strategy_input=_strategy((0.80, 0.95)),  # iyileşme ≥ %2 pp → boost ×1
        use_morph=False,
    )
    out_two = tmp_path / "boost2"
    source_two = _write_source(out_two, cause)
    summary_two = evolve_generation(
        source_run_dir=source_two,
        count=1,
        seed=43,
        out_root=out_two,
        strategy_input=_strategy((0.90, 0.90)),  # 1 durgun tur → boost ×2
        use_morph=False,
    )

    assert summary_one["strategy"]["step_scale"] == pytest.approx(1.0)
    assert summary_two["strategy"]["step_scale"] == pytest.approx(2.0)
    delta_one = summary_one["gains_delta"]["fw_roll_rate_kp"]
    delta_two = summary_two["gains_delta"]["fw_roll_rate_kp"]
    assert delta_one["before"] == pytest.approx(delta_two["before"])
    assert delta_one["after"] == pytest.approx(delta_one["before"] * 1.09)
    assert delta_two["after"] == pytest.approx(delta_two["before"] * 1.18)
    assert abs(delta_one["after"] - delta_two["after"]) > 1e-6

    runner_one, runner_two = runners
    gains_one = runner_one.calls[0]["autopilot"]["gains"]["fw_roll_rate_kp"]
    gains_two = runner_two.calls[0]["autopilot"]["gains"]["fw_roll_rate_kp"]
    assert gains_one == pytest.approx(delta_one["after"])
    assert gains_two == pytest.approx(delta_two["after"])
    assert abs(gains_one - gains_two) > 1e-6


def test_consecutive_stagnant_rounds_yield_three_distinct_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aynı şampiyondan durgun 1/2/3 (boost ×2/×3/×4): 3 aday da farklı tanım."""
    _install_stubs(monkeypatch)
    causes = [
        RCA_TRAJECTORY_TRACKING_WEAKNESS,  # kazanç (roll/heading)
        "approach_energy_excess",  # profil (profile.approach_speed) + gaz kazancı
        "tailstrike_high_weight",  # gövde (landing_gear.height, wing.area)
    ]
    stagnant_rounds = [1, 2, 3]
    fingerprints: set[tuple[str, float, str]] = set()
    candidates: list[dict[str, Any]] = []
    for streak in stagnant_rounds:
        out_root = tmp_path / f"stagnant{streak}"
        source = _write_source(out_root, causes)
        summary = evolve_generation(
            source_run_dir=source,
            count=1,
            seed=43,
            out_root=out_root,
            strategy_input=_strategy((0.90,) * (streak + 1)),  # tam streak
            use_morph=False,
        )
        assert summary["strategy"]["stagnant_rounds"] == streak
        assert summary["strategy"]["boost_factor"] == pytest.approx(streak + 1.0)
        assert summary["strategy"]["step_scale"] == pytest.approx(streak + 1.0)
        run_dir = out_root / "artifacts" / "gen1_run"
        gains = _read_json(run_dir / "autopilot_def.json")["gains"]
        profile = _read_json(run_dir / "profile.json")
        approach_speed = next(
            phase["speed_kt"] for phase in profile["phases"] if phase["name"] == "YAKLASMA"
        )
        geometry = _read_json(run_dir / "aircraft_def.json")["geometry"]
        candidates.append(
            {
                "gains": gains,
                "approach_speed": approach_speed,
                "geometry": geometry,
                "strategy": summary["strategy"],
            }
        )
        fingerprints.add(
            (
                json.dumps(gains, sort_keys=True),
                float(approach_speed),
                json.dumps(geometry, sort_keys=True),
            )
        )

    # En az 3 farklı aday tanımı + her ikilide gains/profile/aircraft_def farklı.
    assert len(fingerprints) == 3
    for index in range(3):
        for other in range(index + 1, 3):
            left, right = candidates[index], candidates[other]
            assert left["gains"] != right["gains"]
            assert left["approach_speed"] != right["approach_speed"]
            assert left["geometry"] != right["geometry"]

    # Boost merdiveni değerleri: yaklaşma hızı 180 − 4.5·2/3/4 = 171 / 166.5 / 162.
    assert [c["approach_speed"] for c in candidates] == pytest.approx([171.0, 166.5, 162.0])
    # Çeşitlendirme durgun tur 2 ve 3'te devrede (deterministik flips;
    # W10 tablosu: en zayıf aksiyon sırası payload.margin_kg → xtk_pid.ki).
    assert candidates[0]["strategy"]["diversity_flips"] == []
    assert candidates[1]["strategy"]["diversity_flips"] == ["payload.margin_kg"]
    assert candidates[2]["strategy"]["diversity_flips"] == ["xtk_pid.ki"]
