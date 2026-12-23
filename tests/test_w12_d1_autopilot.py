"""W12 D1 — A2 otopilot: yaklaşma hızı tek kuralı (S2) testleri.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D1 A2.

Eski W10 davranışı: ``_profile_speed_bound`` bayrağı profil hızı kanonik
``FULL_MISSION``'dan farklıysa faz 4/5 hedefini doğrudan profil hızına
bağlıyordu (seyir 450 → 449 kt profili yaklaşma hedefini 150'den 180 kt'a
sıçratıyordu: S2). W12 tek kuralı:

    hedef = ``fw_approach_speed_kt`` + (profil faz-4 hızı − 180)
    hedef = max(hedef, taban);  taban = 140 kt (varsayılan)
    taban = max(1.30 × Vs, 90)  — YALNIZ ``autopilot_def["limits"]`` içinde
                                 sayısal ``stall_speed_kt``/``v_stall_kt`` varsa
    hedef = clamp(hedef, 90, 200)

Varsayılan profilde (faz-4 = 180 kt) sonuç 150 kt'tir (değişmedi). Bu modül
kuralı, tabanı, stall istisnasını, rampa/gaz/speedbrake tüketicilerini ve
diğer fazların (0–3, 5 hız/irtifa) korunduğunu saf birim testleriyle pinler.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from px4_twin import controller
from px4_twin.controller import (
    _SPD_TARGETS_KT,
    _VC_SPEED_FLOOR_KT,
    KT2FPS,
    PX4Twin,
)
from runner_jsbsim.flight import (
    ALT_TARGETS,
    DEFAULT_AUTOPILOT_DEF,
    SPD_TARGETS,
    _scenario_phase_plan,
)
from scenarios.mission import FULL_MISSION, gen_mission_scenarios

FULL_SPD: tuple[float, ...] = tuple(phase.speed_kt for phase in FULL_MISSION)


def _twin(
    gains: dict[str, Any] | None = None,
    phase_targets: tuple[tuple[float, ...], tuple[float, ...]] | None = None,
    limits: dict[str, Any] | None = None,
) -> PX4Twin:
    definition: dict[str, Any] = {
        "name": "w12-d1-autopilot",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
    }
    if gains is not None:
        definition["gains"] = gains
    if limits is not None:
        definition["limits"] = limits
    return PX4Twin.from_definition(definition, phase_targets=phase_targets)


def _profile_speeds(**overrides: float) -> list[float]:
    speeds = list(FULL_SPD)
    for index, value in overrides.items():
        speeds[int(index)] = float(value)
    return speeds


def _target(
    *,
    gain: float | None = None,
    spd4: float = 180.0,
    cruise: float | None = None,
    limits: dict[str, Any] | None = None,
) -> float:
    speeds = _profile_speeds(**{"4": spd4})
    if cruise is not None:
        speeds[2] = float(cruise)
    gains = None if gain is None else {"fw_approach_speed_kt": float(gain)}
    twin = _twin(gains, (ALT_TARGETS, tuple(speeds)), limits)
    return float(twin._approach_target_kt(4))


def _air_state(**overrides: float) -> dict[str, float]:
    state: dict[str, float] = {
        "t": 100.0,
        "alt": 1500.0,
        "agl": 1000.0,
        "vt": 170.0 * KT2FPS,
        "vc": 170.0 * KT2FPS,
        "hdot": 0.0,
        "phi": 0.0,
        "theta": 0.0,
        "psi": 0.0,
        "phase": 4.0,
    }
    state.update(overrides)
    return state


# ------------------------------------------------------------------ 1) varsayılan


def test_default_approach_target_is_150() -> None:
    """Varsayılan profilde (faz-4 = 180 kt) hedef değişmedi: 150 kt."""
    assert DEFAULT_AUTOPILOT_DEF["gains"]["fw_approach_speed_kt"] == pytest.approx(150.0)
    assert _VC_SPEED_FLOOR_KT == pytest.approx(140.0)
    default = _twin()
    assert not hasattr(default, "_profile_speed_bound")  # W12: bayrak kaldırıldı
    for phase in (4, 5):
        assert default._approach_target_kt(phase) == pytest.approx(150.0)
        assert default._approach_speed_target_fps(phase) == pytest.approx(150.0 * KT2FPS)
    assert default._approach_speed_target_fps() == pytest.approx(150.0 * KT2FPS)
    assert default._approach_speed_floor_kt() == pytest.approx(140.0)
    # Açık kanonik hedefler ve sözleşme varsayılanı da aynı 150 kt.
    canonical = _twin(phase_targets=(ALT_TARGETS, FULL_SPD))
    assert canonical._approach_target_kt(4) == pytest.approx(150.0)
    full_def = PX4Twin.from_definition(dict(DEFAULT_AUTOPILOT_DEF))
    assert full_def._approach_target_kt(4) == pytest.approx(150.0)
    # None ile sıfırlama varsayılana döner.
    canonical.set_phase_targets(None, None)
    assert canonical._phase_spd_kt == tuple(_SPD_TARGETS_KT)
    assert canonical._approach_target_kt(4) == pytest.approx(150.0)


# ------------------------------------------------- 2) 450 ↔ 449 süreklilik (S2)


def test_cruise_450_vs_449_same_approach_target() -> None:
    """Seyir 450 vs 449 kt: eski sıçrama (150→180) yok, hedef ikisinde 150."""
    twin_450 = _twin(phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"2": 450.0}))))
    twin_449 = _twin(phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"2": 449.0}))))
    assert twin_450._phase_spd_kt[2] == pytest.approx(450.0)
    assert twin_449._phase_spd_kt[2] == pytest.approx(449.0)
    for phase in (4, 5):
        assert twin_450._approach_target_kt(phase) == pytest.approx(150.0)
        assert twin_449._approach_target_kt(phase) == pytest.approx(150.0)
    assert twin_449._approach_speed_target_fps() == pytest.approx(150.0 * KT2FPS)
    # Senaryo yolu: profile=SEYIR 449 ile üretilen kayıt _scenario_phase_plan'dan
    # custom targets olarak PX4Twin'e bağlanır → hedef yine 150 kt (eski 180).
    profile_449 = tuple(
        replace(phase, speed_kt=449.0) if phase.name == "SEYIR" else phase
        for phase in FULL_MISSION
    )
    scenario = gen_mission_scenarios(1, seed=44, profile=profile_449)[0]
    assert scenario["phases"][2]["speed_kt"] == pytest.approx(449.0)
    plan = _scenario_phase_plan(scenario)
    assert plan.custom_targets is True
    from_plan = _twin(phase_targets=(plan.alt_targets, plan.spd_targets))
    assert from_plan._approach_target_kt(4) == pytest.approx(150.0)
    assert from_plan._approach_target_kt(5) == pytest.approx(150.0)
    # Varsayılan (450) profil aynı hedefe sahip.
    default_plan = _scenario_phase_plan(gen_mission_scenarios(1, seed=44)[0])
    assert default_plan.custom_targets is False
    from_default = _twin(phase_targets=(default_plan.alt_targets, default_plan.spd_targets))
    assert from_default._approach_target_kt(4) == pytest.approx(150.0)


# --------------------------------------------- 3) tek kural: ofset + taban + kıskaç


@pytest.mark.parametrize(
    ("gain", "spd4", "expected"),
    [
        (150.0, 180.0, 150.0),  # kanonik: 150 + 0
        (150.0, 160.0, 140.0),  # 150 − 20 = 130 → 140 tabanı
        (150.0, 170.0, 140.0),  # 150 − 10 = 140 → tabanla eşit
        (150.0, 175.0, 145.0),  # 150 − 5 = 145 (taban üstü)
        (150.0, 200.0, 170.0),  # 150 + 20 = 170
        (150.0, 123.0, 140.0),  # 150 − 57 = 93 → 140 tabanı (eski pin 123 idi)
        (150.0, 240.0, 200.0),  # 150 + 60 = 210 → 200 kıskacı
        (170.0, 200.0, 190.0),  # 170 + 20 = 190
        (135.0, 180.0, 140.0),  # 135 → 140 tabanı
        (135.0, 160.0, 140.0),  # 135 − 20 = 115 → 140 tabanı
        (500.0, 180.0, 200.0),  # 500 → 200 kıskacı
        (10.0, 180.0, 140.0),  # 10 → 140 tabanı
        (120.0, 180.0, 140.0),  # 120 → 140 tabanı
    ],
)
def test_single_rule_offsets_and_floor(gain: float, spd4: float, expected: float) -> None:
    """hedef = clamp(max(kazanç + (profil faz-4 − 180), 140), 90, 200)."""
    assert _target(gain=gain, spd4=spd4) == pytest.approx(expected)


def test_single_rule_is_phase_independent_for_approach_and_landing() -> None:
    """Faz 4 (YAKLASMA) ve 5 (INIS) aynı tek hedefi paylaşır (kural fazsız)."""
    for spd4 in (123.0, 160.0, 180.0, 200.0):
        twin = _twin(phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"4": spd4}))))
        target4 = twin._approach_target_kt(4)
        for phase in (0, 1, 2, 3, 5, 6, 99):
            assert twin._approach_target_kt(phase) == pytest.approx(target4)
        assert twin._approach_speed_target_fps(4) == pytest.approx(target4 * KT2FPS)
        assert twin._approach_speed_target_fps(5) == pytest.approx(target4 * KT2FPS)
        assert twin._approach_speed_target_fps() == pytest.approx(target4 * KT2FPS)


# ------------------------------------------------- 4) stall bilgisi tabanı açar


def test_stall_speed_opens_lower_floor() -> None:
    """Daha düşük taban YALNIZ limits.stall_speed_kt/v_stall_kt ile: max(1.30·Vs, 90)."""
    # stall_speed_kt=80 → taban max(104, 90) = 104; profil 123 → 150 − 57 = 93 → 104.
    twin = _twin(
        {"fw_approach_speed_kt": 150.0},
        (ALT_TARGETS, tuple(_profile_speeds(**{"4": 123.0}))),
        limits={"stall_speed_kt": 80.0},
    )
    assert twin._approach_speed_floor_kt() == pytest.approx(104.0)
    assert twin._approach_target_kt(4) == pytest.approx(104.0)
    assert twin._approach_target_kt(5) == pytest.approx(104.0)
    assert twin._approach_speed_target_fps(5) == pytest.approx(104.0 * KT2FPS)
    # v_stall_kt takma adı aynı sonucu verir.
    alias = _twin(
        {"fw_approach_speed_kt": 150.0},
        (ALT_TARGETS, tuple(_profile_speeds(**{"4": 123.0}))),
        limits={"v_stall_kt": 80.0},
    )
    assert alias._approach_speed_floor_kt() == pytest.approx(104.0)
    assert alias._approach_target_kt(4) == pytest.approx(104.0)
    # stall 80 + varsayılan kazanç 135 (profil 180): 135 > 104 taban → 135.
    assert _target(gain=135.0, spd4=180.0, limits={"stall_speed_kt": 80.0}) == pytest.approx(
        135.0
    )
    # stall 80 + kazanç 135 + profil 160: 115 → max(115, 104) = 115 (taban altında değil).
    assert _target(gain=135.0, spd4=160.0, limits={"stall_speed_kt": 80.0}) == pytest.approx(
        115.0
    )
    # stall 50 → max(65, 90) = 90 zemin; profil 100 → 70 → 90.
    assert _target(gain=150.0, spd4=100.0, limits={"stall_speed_kt": 50.0}) == pytest.approx(
        90.0
    )
    # stall 200 → max(260, 90) = 260 → 200 kıskacı; kazanç 100 → 200.
    assert _target(gain=100.0, spd4=180.0, limits={"stall_speed_kt": 200.0}) == pytest.approx(
        200.0
    )
    # Varsayılan profilde stall 80 hedefi değiştirmez: 150 > 104.
    assert _target(gain=150.0, spd4=180.0, limits={"stall_speed_kt": 80.0}) == pytest.approx(
        150.0
    )


@pytest.mark.parametrize(
    "limits",
    [
        None,
        {},
        {"bank_rad": 0.3},  # başka anahtar: stall bilgisi yok
        {"stall_speed_kt": True},  # bool geçersiz
        {"stall_speed_kt": "80"},  # metin geçersiz
        {"stall_speed_kt": 0.0},  # pozitif değil
        {"stall_speed_kt": -80.0},
        {"stall_speed_kt": float("nan")},
        {"v_stall_kt": float("inf")},
        {"stall_speed_kt": None},
    ],
)
def test_invalid_or_missing_stall_keeps_140_floor(limits: dict[str, Any] | None) -> None:
    """Stall bilgisi yok/geçersizse taban her durumda 140 kt kalır."""
    twin = _twin(
        {"fw_approach_speed_kt": 100.0},
        (ALT_TARGETS, tuple(_profile_speeds(**{"4": 123.0}))),
        limits=limits,
    )
    assert twin._stall_speed_kt() is None
    assert twin._approach_speed_floor_kt() == pytest.approx(140.0)
    assert twin._approach_target_kt(4) == pytest.approx(140.0)


# --------------------------------------- 5) adım: rampa, gaz PI ve speedbrake


def test_step_uses_single_rule_for_gas_ramp_and_speedbrake() -> None:
    """Rampa/gaz/speedbrake aynı tek kuralı tüketir (A2 ölçüm değerleri)."""
    # (a) fw=120, varsayılan profil → hedef 140 (taban); ref 120'den 5 kt/sn rampa.
    state_120 = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=120.0 * KT2FPS, vt=140.0 * KT2FPS
    )
    twin_120 = _twin({"fw_throttle_kp": 0.4, "fw_approach_speed_kt": 120.0})
    out: dict[str, float] = {}
    for index in range(20):  # 0,4 sn → +2 kt
        out = twin_120.step({**state_120, "t": 100.0 + index * 0.02}, 0.02)
    assert twin_120._approach_target_kt(4) == pytest.approx(140.0)
    assert twin_120.approach_speed_ref_kt == pytest.approx(122.0, abs=1e-6)
    # Gaz hedefi max(vc_ref, 140) = 140 → vt=140'te PI hatası 0, taban 0.08.
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.08, abs=1e-6)
    for index in range(20, 100):  # 2 sn → ref 130 kt; gaz hedefi yine 140 (taban)
        out = twin_120.step({**state_120, "t": 100.0 + index * 0.02}, 0.02)
    assert twin_120.approach_speed_ref_kt == pytest.approx(130.0, abs=1e-6)
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.08, abs=1e-6)

    # (b) profil 123 → hedef 140 (taban); vt=123 → PI hatası +17 → gaz doygun 0.5.
    twin_123 = _twin(
        {"fw_throttle_kp": 0.4},
        phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"4": 123.0}))),
    )
    state_123 = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=123.0 * KT2FPS, vt=123.0 * KT2FPS
    )
    for index in range(10):
        out = twin_123.step({**state_123, "t": 100.0 + index * 0.02}, 0.02)
    assert twin_123._approach_target_kt(4) == pytest.approx(140.0)
    assert twin_123.approach_speed_ref_kt == pytest.approx(124.0, abs=1e-6)
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.5, abs=1e-6)

    # (c) stall 80 + profil 123 → taban 104, hedef 104; vt=123 → PI negatif → gaz 0.0.
    twin_stall = _twin(
        {"fw_throttle_kp": 0.4},
        phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"4": 123.0}))),
        limits={"stall_speed_kt": 80.0},
    )
    for index in range(10):
        out = twin_stall.step({**state_123, "t": 100.0 + index * 0.02}, 0.02)
    assert twin_stall._approach_target_kt(4) == pytest.approx(104.0)
    assert twin_stall.approach_speed_ref_kt == pytest.approx(122.0, abs=1e-6)
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.0, abs=1e-6)

    # (d) speedbrake eşiği hedef + 15 kt: varsayılan hedef 150 → 165 kt; vc=172 → 0.7.
    sb_state = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=172.0 * KT2FPS, vt=172.0 * KT2FPS
    )
    sb_default = _twin({"fw_throttle_kp": 0.4})
    sb_160 = _twin(
        {"fw_throttle_kp": 0.4},
        phase_targets=(ALT_TARGETS, tuple(_profile_speeds(**{"4": 160.0}))),
    )
    for index in range(120):
        st = {**sb_state, "t": 100.0 + index * 0.02}
        out_default = sb_default.step(st, 0.02)
        out_160 = sb_160.step(st, 0.02)
    assert sb_default._approach_target_kt(4) == pytest.approx(150.0)
    assert sb_160._approach_target_kt(4) == pytest.approx(140.0)
    assert out_default["fcs/speedbrake-cmd-norm"] == pytest.approx(0.7, abs=1e-6)
    assert out_160["fcs/speedbrake-cmd-norm"] == pytest.approx(1.0, abs=1e-6)


# ------------------------------------------------- 6) diğer fazlar korunur


def test_other_phases_unchanged() -> None:
    """W12 tek kuralı faz 0–3 ve 5 hız/irtifa yollarını değiştirmez."""
    alt = list(ALT_TARGETS)
    alt[1] = 10000.0
    spd = list(FULL_SPD)
    spd[5] = 160.0
    twin = _twin(phase_targets=(tuple(alt), tuple(spd)))
    # Profil hızları aynen taşınır (faz 2 seyir 450, faz 5 INIS 160).
    assert twin._phase_spd_kt[2] == pytest.approx(450.0)
    assert twin._phase_spd_kt[5] == pytest.approx(160.0)
    # Faz 5 gaz eşiği profil INIS hızı + 10 = 170 kt: 165 kt → 0.20; varsayılan 0.10.
    assert twin._throttle_base(5, 700.0, 500.0, 165.0 * KT2FPS, 500.0) == pytest.approx(0.20)
    default = _twin()
    assert default._throttle_base(5, 700.0, 500.0, 165.0 * KT2FPS, 500.0) == pytest.approx(0.10)
    # Faz 1 irtifa hedefi profilden (10000 ft → hata 0, pitch 0); varsayılan 0.26.
    custom = twin._pitch_setpoint(
        1, alt=10000.0, agl=10000.0, vc=200.0 * KT2FPS, hdot=0.0, on_ground=False
    )
    base = default._pitch_setpoint(
        1, alt=10000.0, agl=10000.0, vc=200.0 * KT2FPS, hdot=0.0, on_ground=False
    )
    assert custom == pytest.approx(0.0, abs=1e-12)
    assert base == pytest.approx(0.26, abs=1e-12)
    # Faz 2 seyir yakalama desteği _phase_alt_ft[2]'den (W10 davranışı aynen).
    alt2 = list(ALT_TARGETS)
    alt2[2] = 10000.0
    assert _twin(
        phase_targets=(tuple(alt2), tuple(FULL_SPD))
    )._throttle_base(2, 300.0, 20000.0, 450.0 * KT2FPS, 11000.0) == pytest.approx(0.30)
    assert default._throttle_base(
        2, 300.0, 20000.0, 450.0 * KT2FPS, 11000.0
    ) == pytest.approx(0.42)
    # Faz 0–3 ve açık hız override'ı VC yasasını hiç çalıştırmaz (ref None kalır).
    phase3 = _air_state(phase=3.0, alt=8000.0, agl=8000.0, vc=260.0 * KT2FPS, vt=380.0)
    for index in range(10):
        twin.step({**phase3, "t": 100.0 + index * 0.02}, 0.02)
    assert twin.approach_speed_ref_kt is None
    assert twin._vc_ref is None
    override = _twin()
    override.set_targets(speed_fps=220.0)
    phase4 = _air_state(phase=4.0, alt=1500.0, agl=1000.0, vc=200.0 * KT2FPS, vt=300.0)
    for index in range(10):
        override.step({**phase4, "t": 100.0 + index * 0.02}, 0.02)
    assert override.approach_speed_ref_kt is None
    # SPD_TARGETS (flight.py) hâlâ FULL_MISSION hızlarıyla aynı (faz 0 = 9999
    # "kalkış hız hedefi yok" yer tutucusu; diğerleri görev hızları).
    assert tuple(SPD_TARGETS) == (9999.0,) + FULL_SPD[1:]
    assert controller._APPROACH_PROFILE_REF_KT == pytest.approx(180.0)
