"""Tam görev profili iş mantığı testleri (A10 QA & Entegrasyon).

``scenarios/mission.py`` modülünün gerçek davranışını denetler:

* ``FULL_MISSION``: 6 faz, faz sırası ve ~760 sn toplam süre (plan.md §6)
* rüzgâr zarfları: kalkış/iniş %100 > seyir %60 (modül docstring gerekçesi)
* ``apply_wind_scale``: donmuş faz üzerinde zarf ölçekleme ve aralık denetimi
* ``gen_mission_scenarios``: aynı seed → birebir aynı havuz (determinizm)
* ``inject_phase``: donmuş ``scenario.schema.json`` sözleşme uyumu
* ``apply_profile_actions``: ``approach.speed_margin_kt`` ve
  ``profile.approach_speed`` hedefleri → YAKLAŞMA faz hızı (adım/bant/kırpım,
  istifleme, donmuşluk ve ``recommend`` entegrasyonu)
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from metrics.actions import ActionType, Direction, EvolutionAction, recommend
from metrics.engine import RCA_APPROACH_ENERGY_EXCESS
from scenarios.mission import (
    APPROACH_SPEED_MARGIN_TARGET,
    APPROACH_SPEED_MAX_KT,
    APPROACH_SPEED_MIN_KT,
    APPROACH_SPEED_TARGETS,
    FULL_MISSION,
    PHASE_NAME_TO_ONSET_PHASE,
    PROFILE_APPROACH_SPEED_TARGET,
    PROFILE_VALUES,
    WIND_MAX_KT,
    MissionPhase,
    apply_profile_actions,
    apply_wind_scale,
    gen_mission_scenarios,
    inject_phase,
    mission_total_s,
)

#: plan.md §6 hedefi: 12-13 dk tam görev; modül 760 sn (= 12,7 dk) tanımlar.
EXPECTED_TOTAL_S: float = 760.0

#: Faz adları bildirim sırasıyla (kalkış → tırmanış → seyir → alçalma →
#: yaklaşma → iniş).
EXPECTED_PHASE_NAMES: tuple[str, ...] = (
    "KALKIS",
    "TIRMANIS",
    "SEYIR",
    "ALCALMA",
    "YAKLASMA",
    "INIS",
)

#: Faz adı → rüzgâr zarfı (kt): kalkış/iniş %100, tırmanış %80, alçalma %70,
#: yaklaşma %90, seyir %60.
EXPECTED_WIND_ENVELOPES: dict[str, float] = {
    "KALKIS": 40.0,
    "TIRMANIS": 32.0,
    "SEYIR": 24.0,
    "ALCALMA": 28.0,
    "YAKLASMA": 36.0,
    "INIS": 40.0,
}

#: ``inject_phase`` için geçerli bir Scenario şablonu (şema required alanları).
BASE_SCENARIO: dict[str, object] = {
    "scenario_id": "m42-000000",
    "seed": 42,
    "profile": "",
    "wind": {"speed_kt": 10.0, "direction_deg": 0.0, "gust_kt": 0.0},
    "mass_kg": 12000.0,
    "cg_offset_m": 0.0,
    "failure": {"type": "none", "onset_phase": "takeoff", "severity": 0.0},
}


def test_full_mission_has_six_phases_in_order() -> None:
    """Profil 6 fazlı olmalı ve bildirim sırası kalkıştan inişe ilerlemeli."""
    names = tuple(phase.name for phase in FULL_MISSION)

    assert len(FULL_MISSION) == 6
    assert names == EXPECTED_PHASE_NAMES


def test_full_mission_total_duration_is_760_seconds() -> None:
    """Toplam süre ~760 sn olmalı (plan.md §6: 12-13 dk tam görev hedefi)."""

    assert mission_total_s() == pytest.approx(EXPECTED_TOTAL_S)
    assert mission_total_s(FULL_MISSION) == pytest.approx(
        sum(phase.duration_s for phase in FULL_MISSION)
    )


@pytest.mark.parametrize("phase", FULL_MISSION, ids=lambda phase: phase.name)
def test_phase_wind_envelope_matches_documented_band(phase: MissionPhase) -> None:
    """Her fazın zarfı docstring'deki maruziyet gerekçesiyle birebir eşleşmeli."""
    assert phase.wind_envelope_kt == pytest.approx(EXPECTED_WIND_ENVELOPES[phase.name])
    assert phase.wind_envelope_kt <= WIND_MAX_KT
    assert phase.wind_exposure == pytest.approx(
        EXPECTED_WIND_ENVELOPES[phase.name] / WIND_MAX_KT
    )


def test_takeoff_envelope_exceeds_cruise_envelope() -> None:
    """Kalkış zarfı (%100) seyir zarfından (%60) büyük olmalı (yüksek irtifa marjı)."""

    takeoff = next(phase for phase in FULL_MISSION if phase.name == "KALKIS")
    cruise = next(phase for phase in FULL_MISSION if phase.name == "SEYIR")

    assert takeoff.wind_envelope_kt > cruise.wind_envelope_kt
    assert takeoff.wind_exposure == pytest.approx(1.0)
    assert cruise.wind_exposure == pytest.approx(0.6)


def test_apply_wind_scale_takeoff_effective_exceeds_cruise() -> None:
    """Aynı ortalama rüzgârda kalkışın etkin rüzgârı seyirinkinden büyük olmalı."""

    takeoff = next(phase for phase in FULL_MISSION if phase.name == "KALKIS")
    cruise = next(phase for phase in FULL_MISSION if phase.name == "SEYIR")
    scaled_takeoff = apply_wind_scale(takeoff, 30.0)
    scaled_cruise = apply_wind_scale(cruise, 30.0)

    assert scaled_takeoff.effective_wind_kt == pytest.approx(30.0)  # %100 maruz
    assert scaled_cruise.effective_wind_kt == pytest.approx(18.0)  # 30 × %60
    assert scaled_takeoff.effective_wind_kt > scaled_cruise.effective_wind_kt


def test_apply_wind_scale_rounds_to_one_decimal() -> None:
    """Etkin rüzgâr 1 ondalığa yuvarlanmalı (33.3 × %60 = 19.98 → 20.0)."""

    cruise = next(phase for phase in FULL_MISSION if phase.name == "SEYIR")

    scaled = apply_wind_scale(cruise, 33.3)

    assert scaled.effective_wind_kt == pytest.approx(20.0)


def test_apply_wind_scale_leaves_original_frozen_phase_intact() -> None:
    """Faz donmuş: ölçekleme YENİ örnek döndürmeli; orijinal 0.0 kalmalı."""

    takeoff = FULL_MISSION[0]

    scaled = apply_wind_scale(takeoff, WIND_MAX_KT)

    assert takeoff.effective_wind_kt == 0.0
    assert scaled is not takeoff
    assert scaled.effective_wind_kt == pytest.approx(WIND_MAX_KT)
    assert scaled.wind_envelope_kt == pytest.approx(takeoff.wind_envelope_kt)


@pytest.mark.parametrize("wind_kt", [-0.1, WIND_MAX_KT + 0.1, 41.0])
def test_apply_wind_scale_rejects_out_of_range_wind(wind_kt: float) -> None:
    """``wind_kt`` [0, 40] aralığı dışında ise ValueError yükseltmeli."""

    with pytest.raises(ValueError, match="dışında"):
        apply_wind_scale(FULL_MISSION[0], wind_kt)


def test_gen_mission_scenarios_is_deterministic() -> None:
    """Aynı seed iki çağrı birebir aynı havuzu döndürmeli (tekrarlanabilirlik)."""

    first = gen_mission_scenarios(6, seed=7)
    second = gen_mission_scenarios(6, seed=7)
    other_seed = gen_mission_scenarios(6, seed=8)

    assert first == second, "aynı seed birebir aynı havuzu vermeli"
    assert first != other_seed, "farklı seed farklı havuz vermeli"


def test_gen_mission_scenarios_records_match_contract() -> None:
    """Her kayıt şema required alanlarını taşımalı ve profil yazılmış olmalı."""

    records = gen_mission_scenarios(4, seed=42)

    assert len(records) == 4
    for index, record in enumerate(records):
        for key in ("scenario_id", "seed", "profile", "wind", "mass_kg", "cg_offset_m", "failure"):
            assert key in record, f"{index}. kayıtta zorunlu anahtar eksik: {key}"
        assert record["profile"] == "full_mission"
        assert record["scenario_id"] == f"m42-{index:06d}"


def test_gen_mission_scenarios_zero_and_negative_counts() -> None:
    """count=0 boş liste; count<0 ValueError (negatif havuz anlamsız)."""

    assert gen_mission_scenarios(0, seed=42) == []

    with pytest.raises(ValueError, match="negatif"):
        gen_mission_scenarios(-1, seed=42)


def test_gen_mission_scenarios_mass_is_clamped_into_declared_band() -> None:
    """W10: mass_kg [empty+min_fuel, empty+tank] ≈ [7761, 12276] kg bandında."""
    from runner_jsbsim.flight import DRY_LBS, MIN_FUEL_LBS, TANK_EXT_LBS, TANK_INT_LBS
    from scenarios.mission import LB_TO_KG, SCENARIO_EMPTY_KG, _scenario_mass_bounds_kg

    min_kg, max_kg = _scenario_mass_bounds_kg()
    assert min_kg == pytest.approx(6400.0 + MIN_FUEL_LBS * LB_TO_KG)
    assert max_kg == pytest.approx(6400.0 + (TANK_INT_LBS + TANK_EXT_LBS) * LB_TO_KG)
    assert min_kg == pytest.approx(7760.78, abs=0.05)
    assert max_kg == pytest.approx(12275.84, abs=0.05)
    assert SCENARIO_EMPTY_KG == 6400.0
    assert DRY_LBS > 0.0  # flight.py yalnızca güvenlik ağı (stok f16 tabanı)

    records = gen_mission_scenarios(40, seed=43)
    masses = [record["mass_kg"] for record in records]
    assert min(masses) >= min_kg - 1e-9
    assert max(masses) <= max_kg + 1e-9
    # Eski havuzun uçları: 6400 kg → bant altı (~7761), 13296/14388 → üst (~12276).
    assert any(abs(m - min_kg) < 1e-6 for m in masses)
    assert any(abs(m - max_kg) < 1e-6 for m in masses)
    assert not any(abs(m - 6400.0) < 1e-6 for m in masses)
    for record in records:
        mass = record["mass_kg"]
        payload = record.get("payload")
        if mass > 12000.0 + 1e-9:
            assert payload == {"margin_kg": round(mass - 12000.0, 3)}
        else:
            assert payload is None


def test_gen_mission_scenarios_mass_clamp_leaves_wind_cg_failure_unchanged() -> None:
    """Kütle kırpımı yalnız mass_kg/payload'ı değiştirir; rüzgâr/arıza/CG aynı kalır."""
    from scenarios.generator import ScenarioGenerator
    from scenarios.mission import _scenario_mass_bounds_kg

    min_kg, max_kg = _scenario_mass_bounds_kg()
    records = gen_mission_scenarios(12, seed=43)
    raw_pool = ScenarioGenerator(seed=43).build_pool(12, small_ok=True)
    assert len(records) == len(raw_pool)
    for record, raw in zip(records, raw_pool):
        raw_dict = raw.to_dict()
        assert record["wind"] == raw_dict["wind"]
        assert record["failure"] == raw_dict["failure"]
        assert record["cg_offset_m"] == raw_dict["cg_offset_m"]
        assert record["seed"] == raw_dict["seed"]
        assert record["phases"] == raw_dict["phases"]
        expected_mass = min(max(float(raw_dict["mass_kg"]), min_kg), max_kg)
        assert record["mass_kg"] == pytest.approx(expected_mass)


def test_inject_phase_writes_profile_without_mutating_input() -> None:
    """``inject_phase`` yalnızca ``profile`` alanını yazmalı; girdi değişmemeli."""

    scenario = dict(BASE_SCENARIO)

    updated = inject_phase("full_mission", scenario)

    assert updated == {**BASE_SCENARIO, "profile": "full_mission"}
    assert scenario == BASE_SCENARIO, "girdi sözlük değişmemeli"


def test_inject_phase_rejects_unknown_profile_and_missing_keys() -> None:
    """Enum dışı profil ve eksik zorunlu anahtarlar ValueError olmalı."""

    with pytest.raises(ValueError, match="bilinmeyen profil"):
        inject_phase("taxi", dict(BASE_SCENARIO))
    with pytest.raises(ValueError, match="zorunlu anahtarlar eksik"):
        inject_phase("full_mission", {"scenario_id": "eksik"})


def test_inject_phase_rejects_non_dict_scenario() -> None:
    """Sözlük olmayan senaryo girdisi TypeError olmalı (tür ihlali sözleşmesi)."""

    with pytest.raises(TypeError, match="sözlük olmalı"):
        inject_phase("full_mission", "gecersiz")  # type: ignore[arg-type]


def test_phase_onset_mapping_stays_inside_schema_enum() -> None:
    """Faz→onset eşlemesi şema ``onset_phase`` enum'u içinde kalmalı.

    Şemada "descent" yoktur; ALCALMA bilinçli olarak "cruise"a eşlenir
    (koordinatör kararı) — bu test eşlemenin şemadan sapmasını yakalar.
    """

    assert set(PHASE_NAME_TO_ONSET_PHASE) == set(EXPECTED_PHASE_NAMES)
    assert set(PHASE_NAME_TO_ONSET_PHASE.values()) <= set(PROFILE_VALUES)


# ------------------------------------------------------- apply_profile_actions


def _profile_action(
    target: str,
    direction: Direction,
    weight: float,
    action_type: ActionType = ActionType.MISSION_PROFILE,
) -> EvolutionAction:
    """Test aksiyonu kurar (``EvolutionAction`` frozen sözleşmesi)."""
    return EvolutionAction(
        action_type=action_type,
        target_param=target,
        direction=direction,
        weight=weight,
        rationale="test gerekçesi",
        source_cause="test",
    )


def _profile_with_approach_speed(speed_kt: float) -> tuple[MissionPhase, ...]:
    """Kanonik profilin YAKLAŞMA hızı değiştirilmiş kopyasını döndürür."""
    return tuple(
        replace(phase, speed_kt=speed_kt) if phase.name == "YAKLASMA" else phase
        for phase in FULL_MISSION
    )


def test_apply_profile_actions_maps_profile_approach_speed_both_directions() -> None:
    """``profile.approach_speed`` YAKLAŞMA hızına aynı kuralla iner/çıkar."""
    assert APPROACH_SPEED_TARGETS == (
        APPROACH_SPEED_MARGIN_TARGET,
        PROFILE_APPROACH_SPEED_TARGET,
    )

    decrease = apply_profile_actions(
        [_profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 0.90)]
    )
    (record,) = decrease.applied
    assert decrease.skipped == ()
    assert record.target_param == PROFILE_APPROACH_SPEED_TARGET
    assert record.phase_name == "YAKLASMA"
    assert record.action_type is ActionType.MISSION_PROFILE
    assert record.direction is Direction.DECREASE
    assert record.weight == pytest.approx(0.90)
    assert record.signed_step_kt == pytest.approx(-4.5)
    assert record.before_kt == pytest.approx(180.0)
    assert record.requested_kt == pytest.approx(175.5)
    assert record.after_kt == pytest.approx(175.5)
    assert record.bound is None
    assert decrease.changed_phases == (decrease.profile[4],)
    assert decrease.profile[4].speed_kt == pytest.approx(175.5)

    increase = apply_profile_actions(
        [_profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.INCREASE, 0.60)]
    )
    (up,) = increase.applied
    assert increase.skipped == ()
    assert up.target_param == PROFILE_APPROACH_SPEED_TARGET
    assert up.phase_name == "YAKLASMA"
    assert up.direction is Direction.INCREASE
    assert up.weight == pytest.approx(0.60)
    assert up.signed_step_kt == pytest.approx(3.0)
    assert up.before_kt == pytest.approx(180.0)
    assert up.requested_kt == pytest.approx(183.0)
    assert up.after_kt == pytest.approx(183.0)
    assert up.bound is None
    assert increase.changed_phases == (increase.profile[4],)
    assert increase.profile[4].speed_kt == pytest.approx(183.0)


@pytest.mark.parametrize("target", APPROACH_SPEED_TARGETS)
def test_apply_profile_actions_clamps_approach_speed_at_band_bounds(target: str) -> None:
    """Alt/üst bantta istek sınıra kırpılır; requested/after farkı ve bound şeffaf."""
    low_profile = _profile_with_approach_speed(41.0)
    low = apply_profile_actions(
        [_profile_action(target, Direction.DECREASE, 0.90)], profile=low_profile
    )
    (low_record,) = low.applied
    assert low.skipped == ()
    assert low_record.target_param == target
    assert low_record.before_kt == pytest.approx(41.0)
    assert low_record.signed_step_kt == pytest.approx(-4.5)
    assert low_record.requested_kt == pytest.approx(36.5)
    assert low_record.after_kt == pytest.approx(40.0)
    assert low_record.bound == "low"
    assert low.profile[4].speed_kt == pytest.approx(APPROACH_SPEED_MIN_KT)
    assert low.changed_phases == (low.profile[4],)
    assert low_profile[4].speed_kt == pytest.approx(41.0)

    high_profile = _profile_with_approach_speed(199.0)
    high = apply_profile_actions(
        [_profile_action(target, Direction.INCREASE, 0.90)], profile=high_profile
    )
    (high_record,) = high.applied
    assert high.skipped == ()
    assert high_record.target_param == target
    assert high_record.before_kt == pytest.approx(199.0)
    assert high_record.signed_step_kt == pytest.approx(4.5)
    assert high_record.requested_kt == pytest.approx(203.5)
    assert high_record.after_kt == pytest.approx(200.0)
    assert high_record.bound == "high"
    assert high.profile[4].speed_kt == pytest.approx(APPROACH_SPEED_MAX_KT)
    assert high.changed_phases == (high.profile[4],)
    assert high_profile[4].speed_kt == pytest.approx(199.0)


@pytest.mark.parametrize(
    ("target", "speed_kt", "direction", "requested", "side"),
    [
        (APPROACH_SPEED_MARGIN_TARGET, 40.0, Direction.DECREASE, 35.5, "alt"),
        (PROFILE_APPROACH_SPEED_TARGET, 40.0, Direction.DECREASE, 35.5, "alt"),
        (PROFILE_APPROACH_SPEED_TARGET, 200.0, Direction.INCREASE, 204.5, "üst"),
        (APPROACH_SPEED_MARGIN_TARGET, 200.0, Direction.INCREASE, 204.5, "üst"),
    ],
    ids=["margin-low", "profile-low", "profile-high", "margin-high"],
)
def test_apply_profile_actions_skips_zero_movement_at_band_boundary(
    target: str,
    speed_kt: float,
    direction: Direction,
    requested: float,
    side: str,
) -> None:
    """Sınırda dışa dönük istek sıfır hareket üretir: applied değil skipped."""
    profile = _profile_with_approach_speed(speed_kt)
    result = apply_profile_actions(
        [_profile_action(target, direction, 0.90)], profile=profile
    )
    assert result.applied == ()
    assert result.changed_phases == ()
    (skip,) = result.skipped
    assert skip.target_param == target
    assert skip.action_type is ActionType.MISSION_PROFILE
    assert skip.direction is direction
    assert skip.weight == pytest.approx(0.90)
    assert "istenen " in skip.reason
    assert f"{requested} kt mutlak {side} sınırda sıfır hareket" in skip.reason
    assert f"[{APPROACH_SPEED_MIN_KT}, {APPROACH_SPEED_MAX_KT}]" in skip.reason
    assert result.profile == profile
    assert result.profile[4].speed_kt == pytest.approx(speed_kt)


def test_apply_profile_actions_skips_step_rounded_to_zero() -> None:
    """Adım yuvarlamayla sıfırlanırsa aksiyon gerekçeyle skipped olur."""
    result = apply_profile_actions(
        [_profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.INCREASE, 0.001)]
    )
    assert result.applied == ()
    assert result.changed_phases == ()
    (skip,) = result.skipped
    assert "adım yuvarlamayla sıfırlandı" in skip.reason
    assert "180.0 kt değişmedi" in skip.reason


def test_apply_profile_actions_keeps_input_profile_and_returns_new_tuple() -> None:
    """Girdi profili (FULL_MISSION) değişmez; yeni demet ve yeni YAKLAŞMA örneği."""
    snapshot = tuple(phase.speed_kt for phase in FULL_MISSION)
    result = apply_profile_actions(
        [_profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 0.90)],
        profile=FULL_MISSION,
    )
    assert tuple(phase.speed_kt for phase in FULL_MISSION) == snapshot
    assert FULL_MISSION[4].speed_kt == pytest.approx(180.0)
    assert isinstance(result.profile, tuple)
    assert result.profile is not FULL_MISSION
    assert len(result.profile) == 6
    assert [phase.name for phase in result.profile] == list(EXPECTED_PHASE_NAMES)
    assert result.profile[4] is not FULL_MISSION[4]
    for index in (0, 1, 2, 3, 5):
        assert result.profile[index] is FULL_MISSION[index]
    assert result.changed_phases == (result.profile[4],)
    assert tuple(phase.name for phase in result.changed_phases) == ("YAKLASMA",)
    assert result.changed_phases[0].speed_kt == pytest.approx(175.5)


def test_apply_profile_actions_stacks_both_targets_in_call_order() -> None:
    """İki hedef adı aynı çağrıda sırayla birikir: 180 → 175.5 → 171.0."""
    actions = [
        _profile_action(APPROACH_SPEED_MARGIN_TARGET, Direction.DECREASE, 0.90),
        _profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 0.90),
    ]
    result = apply_profile_actions(actions)
    assert result.skipped == ()
    first, second = result.applied
    assert first.target_param == APPROACH_SPEED_MARGIN_TARGET
    assert first.before_kt == pytest.approx(180.0)
    assert first.signed_step_kt == pytest.approx(-4.5)
    assert first.after_kt == pytest.approx(175.5)
    assert first.bound is None
    assert second.target_param == PROFILE_APPROACH_SPEED_TARGET
    assert second.before_kt == pytest.approx(175.5)
    assert second.signed_step_kt == pytest.approx(-4.5)
    assert second.requested_kt == pytest.approx(171.0)
    assert second.after_kt == pytest.approx(171.0)
    assert second.bound is None
    assert result.profile[4].speed_kt == pytest.approx(171.0)
    assert result.changed_phases == (result.profile[4],)

    # Bant kırpımı her adımda uygulanır: 44.0 → 40.0 (low), ikinci adım skip.
    near_low = _profile_with_approach_speed(44.0)
    clamped = apply_profile_actions(actions, profile=near_low)
    (only,) = clamped.applied
    assert only.target_param == APPROACH_SPEED_MARGIN_TARGET
    assert only.before_kt == pytest.approx(44.0)
    assert only.requested_kt == pytest.approx(39.5)
    assert only.after_kt == pytest.approx(40.0)
    assert only.bound == "low"
    (skip,) = clamped.skipped
    assert skip.target_param == PROFILE_APPROACH_SPEED_TARGET
    assert "mutlak alt sınırda sıfır hareket" in skip.reason
    assert clamped.profile[4].speed_kt == pytest.approx(APPROACH_SPEED_MIN_KT)
    assert clamped.changed_phases == (clamped.profile[4],)


def test_apply_profile_actions_applies_recommended_profile_approach_speed() -> None:
    """``recommend``in ``profile.approach_speed`` aksiyonu artık applied."""
    actions = recommend({"root_causes": [RCA_APPROACH_ENERGY_EXCESS]})
    profile_actions = [
        action for action in actions if action.action_type is ActionType.MISSION_PROFILE
    ]
    assert [action.target_param for action in profile_actions] == [
        PROFILE_APPROACH_SPEED_TARGET
    ]
    recommended = profile_actions[0]
    assert recommended.direction is Direction.DECREASE
    assert recommended.weight == pytest.approx(0.90)

    result = apply_profile_actions(actions)
    assert [record.target_param for record in result.applied] == [
        PROFILE_APPROACH_SPEED_TARGET
    ]
    (record,) = result.applied
    assert record.direction is Direction.DECREASE
    assert record.weight == pytest.approx(0.90)
    assert record.signed_step_kt == pytest.approx(-4.5)
    assert record.before_kt == pytest.approx(180.0)
    assert record.requested_kt == pytest.approx(175.5)
    assert record.after_kt == pytest.approx(175.5)
    assert record.bound is None
    # Diğer (A5 kazanç) aksiyonları hâlâ sahiplik gerekçesiyle skipped.
    # (A7 eylem tablosu büyüdükçe skipped listesi genişler; yalnız A5
    # kazanç/yapı hedefleri ve gerekçeleri aranır — kırılgan tam liste yok.)
    skipped_targets = [skip.target_param for skip in result.skipped]
    assert "throttle_pid.kp" in skipped_targets
    assert all("otopilot kazancı A5" in skip.reason for skip in result.skipped)
    approach = next(phase for phase in result.profile if phase.name == "YAKLASMA")
    assert approach.speed_kt == pytest.approx(175.5)


def test_apply_profile_actions_skips_unknown_mission_profile_target() -> None:
    """Eşlenmeyen ``mission_profile`` hedefi skipped; gerekçe iki bilineni listeler."""
    action = _profile_action("engine_out.glide_profile", Direction.INCREASE, 0.60)
    result = apply_profile_actions([action])
    assert result.applied == ()
    assert result.changed_phases == ()
    (skip,) = result.skipped
    assert skip.target_param == "engine_out.glide_profile"
    assert skip.action_type is ActionType.MISSION_PROFILE
    assert skip.direction is Direction.INCREASE
    assert skip.weight == pytest.approx(0.60)
    assert skip.reason == (
        "mission_profile hedefi bu modülde eşlenmedi: 'engine_out.glide_profile' "
        "(bilinen: 'approach.speed_margin_kt', 'profile.approach_speed')"
    )
    assert result.profile == FULL_MISSION


def test_apply_profile_actions_skips_foreign_weight_and_direction_violations() -> None:
    """Yabancı tür, ağırlık ve yön ihlalleri gerekçeyle skip; profil dokunulmaz."""
    actions = [
        _profile_action("wing.area", Direction.INCREASE, 0.90, ActionType.AIRFRAME_GEOMETRY),
        _profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 0.0),
        _profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 1.2),
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param=PROFILE_APPROACH_SPEED_TARGET,
            direction="sideways",  # type: ignore[arg-type]
            weight=0.90,
            rationale="test gerekçesi",
            source_cause="test",
        ),
    ]
    result = apply_profile_actions(actions)
    assert result.applied == ()
    assert result.changed_phases == ()
    assert result.profile == FULL_MISSION
    assert [skip.target_param for skip in result.skipped] == [
        "wing.area",
        PROFILE_APPROACH_SPEED_TARGET,
        PROFILE_APPROACH_SPEED_TARGET,
        PROFILE_APPROACH_SPEED_TARGET,
    ]
    assert result.skipped[0].reason == (
        "gövde geometrisi A2 (AeroSandbox) sahipliğindedir"
    )
    assert "ağırlık (0, 1] dışında" in result.skipped[1].reason
    assert "ağırlık (0, 1] dışında" in result.skipped[2].reason
    assert "bilinmeyen yön" in result.skipped[3].reason


def test_apply_profile_actions_rejects_invalid_inputs() -> None:
    """Tip ihlalleri TypeError; bozuk/kanonik olmayan profil ValueError."""
    action = _profile_action(PROFILE_APPROACH_SPEED_TARGET, Direction.DECREASE, 0.90)

    with pytest.raises(TypeError, match="actions liste olmalı"):
        apply_profile_actions(action)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="EvolutionAction"):
        apply_profile_actions(["profile.approach_speed"])  # type: ignore[list-item]
    with pytest.raises(TypeError, match="MissionPhase demeti olmalı"):
        apply_profile_actions([action], profile="full_mission")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="kanonik 6 faz"):
        apply_profile_actions([action], profile=FULL_MISSION[:5])
