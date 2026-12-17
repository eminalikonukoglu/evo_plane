"""Tam görev profili iş mantığı testleri (A10 QA & Entegrasyon).

``scenarios/mission.py`` modülünün gerçek davranışını denetler:

* ``FULL_MISSION``: 6 faz, faz sırası ve ~760 sn toplam süre (plan.md §6)
* rüzgâr zarfları: kalkış/iniş %100 > seyir %60 (modül docstring gerekçesi)
* ``apply_wind_scale``: donmuş faz üzerinde zarf ölçekleme ve aralık denetimi
* ``gen_mission_scenarios``: aynı seed → birebir aynı havuz (determinizm)
* ``inject_phase``: donmuş ``scenario.schema.json`` sözleşme uyumu
"""

from __future__ import annotations

import pytest

from scenarios.mission import (
    FULL_MISSION,
    PHASE_NAME_TO_ONSET_PHASE,
    PROFILE_VALUES,
    WIND_MAX_KT,
    MissionPhase,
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
