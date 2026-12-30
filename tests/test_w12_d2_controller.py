"""W12 D2 A2 — ikiz controller yeni yolları (``px4_twin/controller.py``).

Kapsam (A2 önerileri; hızlı, sim yok):

* ``energy_guidance`` / ``flare_authority`` / ``gain_schedule`` yokken
  ``step`` bayt-eşit eski yol (referans fixture değerleri + yalnız ek alan
  taşıyan tanımlarla birebir aynı çıktı),
* ``energy_guidance`` ayrıştırma: geçersiz alanlar sessizce yoksayılır,
  ``mode != "w12"`` → eski yol,
* hız tavanı: ``vc > v_max`` → pitch artar, ``speed_cap_max_rad`` sınırı,
  faz 3/4/5 ``_eg_vmax_kt`` ve faz-4 AGL-margin enterpolasyonu,
* faz-5 flat blend (``p5_flat_theta_min_rad`` bandı),
* gear-up guard (faz 5, takım yukarı, AGL < 400 ft, batış > 12 ft/s),
* speedbrake eşiği (``max(v_max + sb_margin_kt, sb_off_kt)``, rollout = 1.0),
* ikiz flare yasası (``flare_authority == "twin"``): W12 hold-off/PI/latch/
  anti-windup, eg'siz latch + tek-atımlık rearm, temas/faz dışı sıfırlama,
  ``step`` entegrasyonu (flare aktifken elevator yönü, üstünde tetiklenmez),
* TECS/``gain_schedule``: en yakın nokta seçimi, nokta kazancının ``tecs``
  bloğunu ezmesi, yavaş/hızlı uçak yönü, geçersiz çizelge sessiz düşüşü,
  ``to_definition`` kayıpsız tur.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from px4_twin.controller import (
    _EG_DEFAULTS,
    _LOOP_CHOICES,
    _LOOP_DEFAULTS,
    _LOOP_KEY,
    _LOOP_PARAM_DEFAULTS,
    _RATE_INTEGRAL_LIMIT,
    KT2FPS,
    PX4Twin,
    _parse_energy_guidance,
    _parse_gain_schedule,
    _parse_loop_structure,
)
from runner_jsbsim.flight import LEGACY_AUTOPILOT_DEF


def _base_def(**extra: Any) -> dict[str, Any]:
    definition = copy.deepcopy(dict(LEGACY_AUTOPILOT_DEF))
    definition.update(extra)
    return definition


def _twin(**extra: Any) -> PX4Twin:
    return PX4Twin.from_definition(_base_def(**extra))


STATE4 = {
    "t": 500.0,
    "alt": 2000.0,
    "agl": 500.0,
    "vt": 190.0 * KT2FPS,
    "vc": 185.0 * KT2FPS,
    "hdot": -20.0,
    "phi": 0.0,
    "theta": -0.1,
    "psi": 0.0,
    "phase": 4.0,
}


def _run_steps(twin: PX4Twin, states: list[dict[str, float]], dt: float = 0.01) -> dict[str, float]:
    out: dict[str, float] = {}
    for state in states:
        out = twin.step(dict(state), dt)
    return out


#: W12 D2 öncesi (W11) davranışın referans fixture değerleri: ``LEGACY_AUTOPILOT_DEF``
#: (yeni alanlar yok) ile sabit durum dizilerinin son adım çıktıları.
LEGACY_REFERENCE: dict[str, tuple[list[dict[str, float]], dict[str, float]]] = {
    "phase4": (
        [
            {
                **STATE4,
                "t": 500.0 + i * 0.01,
                "alt": 2000.0 - 0.2 * i,
                "agl": 500.0 - 0.2 * i,
            }
            for i in range(120)
        ],
        {
            "fcs/aileron-cmd-norm": 0.0,
            "fcs/elevator-cmd-norm": 0.2343329981,
            "fcs/rudder-cmd-norm": -0.0,
            "fcs/speedbrake-cmd-norm": 1.0,
            "fcs/steer-cmd-norm": 0.0,
            "fcs/throttle-cmd-norm": 0.0549326459,
        },
    ),
    "phase2": (
        [
            {
                "t": 100.0 + i * 0.01,
                "alt": 22000.0,
                "agl": 22000.0,
                "vt": 450.0 * KT2FPS,
                "vc": 450.0 * KT2FPS,
                "hdot": 0.0,
                "phi": 0.05,
                "theta": 0.02,
                "psi": 0.3,
                "phase": 2.0,
            }
            for i in range(50)
        ],
        {
            "fcs/aileron-cmd-norm": -0.11625,
            "fcs/elevator-cmd-norm": 0.066,
            "fcs/rudder-cmd-norm": -0.0,
            "fcs/speedbrake-cmd-norm": 0.0,
            "fcs/steer-cmd-norm": 0.0,
            "fcs/throttle-cmd-norm": 0.3,
        },
    ),
    "phase5": (
        [
            {
                "t": 700.0 + i * 0.01,
                "alt": 1030.0,
                "agl": 30.0 - 0.05 * i if i < 440 else 6.0,
                "vt": 195.0 * KT2FPS,
                "vc": 195.0 * KT2FPS,
                "hdot": -15.0,
                "phi": 0.0,
                "theta": -0.05,
                "psi": 0.0,
                "phase": 5.0,
            }
            for i in range(100)
        ],
        {
            "fcs/aileron-cmd-norm": 0.0,
            "fcs/elevator-cmd-norm": 0.231,
            "fcs/rudder-cmd-norm": -0.0,
            "fcs/speedbrake-cmd-norm": 1.0,
            "fcs/steer-cmd-norm": 0.0,
            "fcs/throttle-cmd-norm": 0.0898562619,
        },
    ),
    "ground0": (
        [
            {
                "t": 10.0 + i * 0.01,
                "alt": 5.0,
                "agl": 0.0,
                "vt": (10.0 + 0.1 * i) * KT2FPS,
                "vc": (10.0 + 0.1 * i) * KT2FPS,
                "hdot": 0.0,
                "phi": 0.0,
                "theta": 0.0,
                "psi": 0.0,
                "phase": 0.0,
            }
            for i in range(50)
        ],
        {
            "fcs/aileron-cmd-norm": 0.0,
            "fcs/elevator-cmd-norm": 0.0,
            "fcs/rudder-cmd-norm": 0.0,
            "fcs/speedbrake-cmd-norm": 0.0,
            "fcs/steer-cmd-norm": 0.0,
            "fcs/throttle-cmd-norm": 0.5,
        },
    ),
}


# ------------------------------------------------------------------ eski yol bayt-eşit


@pytest.mark.parametrize("name", sorted(LEGACY_REFERENCE))
def test_legacy_reference_fixture_without_new_fields(name: str) -> None:
    """Yeni alanlar yokken step çıktısı referans fixture değerleriyle birebir aynı."""
    states, expected = LEGACY_REFERENCE[name]
    out = _run_steps(_twin(), states)
    assert set(out.keys()) == set(expected.keys())
    for key, value in expected.items():
        assert out[key] == pytest.approx(value, abs=1e-9), f"{name}:{key}"


def test_legacy_unchanged_by_inert_extra_fields_and_inactive_new_fields() -> None:
    """Yalnız ek alan taşıyan ya da geçersiz/etkisiz yeni alanlı tanımlar bayt-eşit."""
    states = LEGACY_REFERENCE["phase4"][0]
    base_out = _run_steps(_twin(), states)
    inert = _twin(
        architecture="px4_cascaded_pid",
        limits={"x": 1.0},
        fcs_blocks=[{"id": "b", "type": "t", "params": {}}],
    )
    assert _run_steps(inert, states) == base_out
    # Bilinmeyen mod / yanlış tür flare yetkisi / geçersiz çizelge → eski yol.
    inactive_eg = _twin(
        energy_guidance={"mode": "eski", "speed_cap_max_rad": 0.1},
        flare_authority="base",
        gain_schedule={"p0": {"alt_ft": "x"}},
    )
    assert _run_steps(inactive_eg, states) == base_out
    non_dict_eg = _twin(energy_guidance="w12", flare_authority=None, gain_schedule="yok")
    assert _run_steps(non_dict_eg, states) == base_out


def test_parse_energy_guidance_defaults_and_invalid_fields_ignored() -> None:
    # W12.2: düşük-hız itki desteği (low_speed_thr_kp, low_speed_thr_margin_kt)
    # eklendi → 35 → 37 anahtar. W12.6: tırmanış hız koruması, yerde rudder ve
    # enine-iz yatış tavanı (opt-in; varsayılanlar eski davranışı korur) → 41.
    # W12.7: göbek inişi flare'ı + flare gaz desteği (opt-in 0 = kapalı) → 43.
    # W12.8: kalkış/tırmanış hız yasası (climb_*; 0 = kapalı) → 46.
    assert len(_EG_DEFAULTS) == 49
    assert _EG_DEFAULTS["gear_up_flare_td_sink_fps"] == pytest.approx(0.0)
    assert _EG_DEFAULTS["flare_thr_sink_kp"] == pytest.approx(0.0)
    assert _EG_DEFAULTS["p5_speed_margin_kt"] == pytest.approx(20.0)
    assert _EG_DEFAULTS["flare_sink_fps"] == pytest.approx(7.0)
    assert _EG_DEFAULTS["flare_td_sink_fps"] == pytest.approx(2.0)
    assert _EG_DEFAULTS["flare_sched_agl_ft"] == pytest.approx(90.0)
    assert _EG_DEFAULTS["flare_sched_agl_lo_ft"] == pytest.approx(30.0)
    assert _EG_DEFAULTS["flare_hold_agl_ft"] == pytest.approx(0.0)
    assert _EG_DEFAULTS["low_speed_thr_kp"] == pytest.approx(0.03)
    assert _EG_DEFAULTS["low_speed_thr_margin_kt"] == pytest.approx(20.0)
    # W12.6 yeni anahtarlar: opt-in korumalar 0 = kapalı; xtk tavanı 0.20 = eski sabit.
    assert _EG_DEFAULTS["climb_speed_guard_kt"] == pytest.approx(0.0)
    assert _EG_DEFAULTS["climb_speed_guard_theta_max_rad"] == pytest.approx(0.05)
    assert _EG_DEFAULTS["ground_rudder_kt"] == pytest.approx(0.0)
    assert _EG_DEFAULTS["xtk_bank_limit_rad"] == pytest.approx(0.20)
    assert _parse_energy_guidance(None) is None
    assert _parse_energy_guidance("w12") is None
    assert _parse_energy_guidance({"mode": "eski"}) is None
    assert _parse_energy_guidance({"speed_cap_kp": 0.01}) is None  # mode yok
    parsed = _parse_energy_guidance(
        {
            "mode": " W12 ",
            "p4_margin_lo_kt": "bad",
            "p4_margin_hi_kt": True,
            "speed_cap_max_rad": float("nan"),
            "speed_cap_kp": float("inf"),
            "flare_sink_fps": None,
            "bilinmeyen_alan": 5.0,
            "p5_speed_margin_kt": 12,
        }
    )
    assert parsed is not None
    assert set(parsed) == set(_EG_DEFAULTS)
    for key, value in _EG_DEFAULTS.items():
        if key == "p5_speed_margin_kt":
            assert parsed[key] == 12.0
        else:
            assert parsed[key] == value, key


# ------------------------------------------------------------------ enerji yönlendirmesi


def test_xtk_bank_limit_rad_widens_cross_track_roll_cap() -> None:
    """W12.6: ``xtk_bank_limit_rad`` 0.20 (varsayılan) eski davranış; 0.40 ile enine-iz yatış tavanı genişler."""
    base = _twin()
    eg = _twin(energy_guidance={"mode": "w12"})
    wide = _twin(energy_guidance={"mode": "w12", "xtk_bank_limit_rad": 0.40})
    # Büyük enine-iz hatasında (cross ±500 m) xtk PD doygunlaşır ve tavan devreye girer.
    for cross, expected_sign in ((-500.0, 1.0), (500.0, -1.0)):
        base_out = base._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=cross, cross_rate=0.0)
        eg_out = eg._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=cross, cross_rate=0.0)
        wide_out = wide._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=cross, cross_rate=0.0)
        assert base_out == pytest.approx(expected_sign * 0.20)
        assert eg_out == pytest.approx(base_out)  # varsayılan 0.20 → eski davranış
        assert wide_out == pytest.approx(expected_sign * 0.40)
        assert abs(wide_out) > abs(eg_out)
    # Küçük enine-iz hatasında (20 m) xtk doygun değil → iki tanım aynı sonuç.
    small_eg = eg._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=20.0, cross_rate=0.0)
    small_wide = wide._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=20.0, cross_rate=0.0)
    assert small_eg == pytest.approx(small_wide)
    assert abs(small_eg) < 0.20
    # Açıkça 0.10 verilirse tavan daralır (max(_XTK_BANK_LIMIT, değer) = 0.20 tabanı korunur).
    tight = _twin(energy_guidance={"mode": "w12", "xtk_bank_limit_rad": 0.10})
    tight_out = tight._roll_setpoint(0.0, False, 0.01, 0.0, cross_m=-500.0, cross_rate=0.0)
    assert tight_out == pytest.approx(0.20)


def test_climb_speed_guard_opt_in_and_default_off() -> None:
    """W12.6: ``climb_speed_guard_kt`` 0 = kapalı (eski davranış); >0 düşük hızda pitch üst sınırı uygular."""
    base = _twin()
    eg = _twin(energy_guidance={"mode": "w12"})
    guard = _twin(energy_guidance={"mode": "w12", "climb_speed_guard_kt": 180.0})
    # Faz 1 tırmanış, AGL 3000 ft: hız eşiğin (180 kt) altındayken guard pitch'i 0.05 rad'a sınırlar.
    for vc_kt in (100.0, 140.0, 170.0):
        vc = vc_kt * KT2FPS
        base_out = base._pitch_setpoint(1, 5000.0, 3000.0, vc, 0.0, False)
        eg_out = eg._pitch_setpoint(1, 5000.0, 3000.0, vc, 0.0, False)
        guard_out = guard._pitch_setpoint(1, 5000.0, 3000.0, vc, 0.0, False)
        assert guard_out == pytest.approx(_EG_DEFAULTS["climb_speed_guard_theta_max_rad"])
        assert guard_out < eg_out == pytest.approx(base_out)
    # Eşik üstünde (200 kt > 180 kt) guard devrede değil → eg ile aynı.
    vc_high = 200.0 * KT2FPS
    eg_high = eg._pitch_setpoint(1, 5000.0, 3000.0, vc_high, 0.0, False)
    guard_high = guard._pitch_setpoint(1, 5000.0, 3000.0, vc_high, 0.0, False)
    assert guard_high == pytest.approx(eg_high)
    assert guard_high > _EG_DEFAULTS["climb_speed_guard_theta_max_rad"]


def test_eg_vmax_kt_phase_margins_and_agl_blend() -> None:
    twin = _twin(energy_guidance={"mode": "w12"})
    assert twin._eg_vmax_kt(3, 3000.0, 150.0) == pytest.approx(300.0)  # 150 + 150
    assert twin._eg_vmax_kt(4, 0.0, 150.0) == pytest.approx(320.0)  # alt bantta kırpılır
    assert twin._eg_vmax_kt(4, 1500.0, 150.0) == pytest.approx(320.0)
    assert twin._eg_vmax_kt(4, 4750.0, 150.0) == pytest.approx(342.5)  # tam orta
    assert twin._eg_vmax_kt(4, 8000.0, 150.0) == pytest.approx(365.0)
    assert twin._eg_vmax_kt(4, 20000.0, 150.0) == pytest.approx(365.0)
    # W12.1: faz 5 marjı 10 → 20 kt (p5_speed_margin_kt): 150 + 20 = 170.
    assert twin._eg_vmax_kt(5, 500.0, 150.0) == pytest.approx(170.0)
    assert twin._eg_vmax_kt(5, 20.0, 150.0) == pytest.approx(170.0)  # AGL'den bağımsız
    for phase in (0, 1, 2, 6):
        assert twin._eg_vmax_kt(phase, 1000.0, 150.0) is None
    # Yaklaşma hedefi değişince tavan ona göre kayar (faz 4: 160 + 180,3846).
    assert twin._eg_vmax_kt(4, 3000.0, 160.0) == pytest.approx(160.0 + 170.0 + 45.0 * 1500.0 / 6500.0)
    # eg yoksa None.
    assert _twin()._eg_vmax_kt(4, 3000.0, 150.0) is None


def test_speed_cap_raises_pitch_and_respects_speed_cap_max_rad() -> None:
    base = _twin()
    eg = _twin(energy_guidance={"mode": "w12"})
    # Faz 4, AGL 3000 → v_max 330,3846 kt. Alt hedefte (1500 ft) raw = 0.
    fast_vc = 500.0 * KT2FPS
    base_theta = base._pitch_setpoint(4, 1500.0, 3000.0, fast_vc, 0.0, False, False)
    eg_theta = eg._pitch_setpoint(4, 1500.0, 3000.0, fast_vc, 0.0, False, False)
    assert base_theta == pytest.approx(0.0)
    assert eg_theta == pytest.approx(_EG_DEFAULTS["speed_cap_max_rad"])
    assert eg_theta > base_theta
    # Tavan altındaki hızda düzeltme yok.
    assert eg._pitch_setpoint(4, 1500.0, 3000.0, 330.0 * KT2FPS, 0.0, False, False) == pytest.approx(0.0)
    # Aşım oransal: 10 kt aşım → kp × 10 kt (fps) = 0,042195 rad (< 0,06 tavan).
    over = 340.38461538461536 * KT2FPS  # v_max(4, agl 3000) + 10 kt
    assert eg._pitch_setpoint(4, 1500.0, 3000.0, over, 0.0, False, False) == pytest.approx(
        0.0025 * 10.0 * KT2FPS, abs=1e-6
    )
    # speed_cap_max_rad düşürülünce düzeltme onunla sınırlanır.
    capped = _twin(energy_guidance={"mode": "w12", "speed_cap_max_rad": 0.03})
    assert capped._pitch_setpoint(4, 1500.0, 3000.0, fast_vc, 0.0, False, False) == pytest.approx(0.03)
    # Faz 3 (v_max 300 kt) da tavan uygular: alt kırpım p3_theta_min = −0,35 + 0,06.
    assert eg._pitch_setpoint(3, 22000.0, 20000.0, 350.0 * KT2FPS, 0.0, False, False) == pytest.approx(
        _EG_DEFAULTS["p3_theta_min_rad"] + 0.06, abs=1e-6
    )
    # Faz 5: AGL 3000 (flat blend > üst bant → lo = −0,30); raw = −1,35 alt kırpıma
    # düşer; hız tavanı düzeltmesi +0,06 ekler: −0,30 + 0,06 = −0,24.
    assert eg._pitch_setpoint(5, 3000.0, 3000.0, 200.0 * KT2FPS, 0.0, False, False) == pytest.approx(
        -0.24, abs=1e-6
    )


def test_phase5_flat_blend_by_agl() -> None:
    eg = _twin(energy_guidance={"mode": "w12"})
    # W12.1: v_max(5) = 150 + 20 = 170 kt → 160 kt tavanın altında: hız tavanı
    # düzeltmesi yok; stall kırpması yok (eski 160 kt sınırdaydı).
    vc = 160.0 * KT2FPS
    # Yüksek irtifada raw çok negatif → alt kırpım p5_theta_min = -0.30.
    assert eg._pitch_setpoint(5, 3000.0, 2000.0, vc, 0.0, False, False) == pytest.approx(-0.30)
    assert eg._pitch_setpoint(5, 3000.0, 1100.0, vc, 0.0, False, False) == pytest.approx(-0.30)
    # Alçak irtifada flat taban = -0.03.
    assert eg._pitch_setpoint(5, 3000.0, 80.0, vc, 0.0, False, False) == pytest.approx(-0.03)
    assert eg._pitch_setpoint(5, 3000.0, 20.0, vc, 0.0, False, False) == pytest.approx(-0.03)
    # Orta nokta (AGL 590 = 80 + 510, bant 1020) doğrusal: -0.03 + 0.5×(-0.30+0.03) = -0.165.
    assert eg._pitch_setpoint(5, 3000.0, 590.0, vc, 0.0, False, False) == pytest.approx(-0.165)
    # eg yoksa taban kırpımı -0.12 (flat blend yok).
    assert _twin()._pitch_setpoint(5, 3000.0, 590.0, vc, 0.0, False, False) == pytest.approx(-0.12)


def test_gear_up_guard_increases_pitch_low_agl_only() -> None:
    eg = _twin(energy_guidance={"mode": "w12"})
    base = _twin()
    vc = 200.0 * KT2FPS
    # AGL 300 (< 400), batış 20 ft/s (> 12): guard +0.02×(20−12) = +0.16 ekler.
    guarded = eg._pitch_setpoint(5, 300.0, 300.0, vc, -20.0, False, True)
    base_out = base._pitch_setpoint(5, 300.0, 300.0, vc, -20.0, False, True)
    assert base_out == pytest.approx(-0.1438)
    assert guarded == pytest.approx(-0.1438 + 0.02 * 8.0)
    assert guarded > base_out
    # Daha dik batış → daha çok pitch; hi (0.14) tavanında doyar.
    assert eg._pitch_setpoint(5, 300.0, 300.0, vc, -50.0, False, True) > guarded
    assert eg._pitch_setpoint(5, 300.0, 300.0, vc, -100.0, False, True) == pytest.approx(0.14)
    # Guard eşiği altındaki batışta (≤ 12 ft/s) ve yüksek AGL'de ek müdahale yok.
    assert eg._pitch_setpoint(5, 300.0, 300.0, vc, -10.0, False, True) == pytest.approx(
        base._pitch_setpoint(5, 300.0, 300.0, vc, -10.0, False, True)
    )
    assert eg._pitch_setpoint(5, 500.0, 500.0, vc, -20.0, False, True) == pytest.approx(
        base._pitch_setpoint(5, 500.0, 500.0, vc, -20.0, False, True)
    )
    # guard, hedef kazancı sıfırlanmış (alt kırpım dışında kalacak) durumda da eşiği aşmaz.


def test_speedbrake_thresholds_and_rollout() -> None:
    eg = _twin(energy_guidance={"mode": "w12"})
    # Faz 4, AGL 3000: v_max = 330,3846 kt; eşik = max(v_max + 0, 160) = 330,3846.
    vmax = 150.0 + 170.0 + 45.0 * 1500.0 / 6500.0
    assert eg._speedbrake_target_w12(4, 3000.0, 320.0 * KT2FPS, False) == 0.0
    assert eg._speedbrake_target_w12(4, 3000.0, vmax * KT2FPS, False) == 0.0
    # 5 kt aşım → speedbrake_kp (0,1) × 5 = 0,5; 10 kt aşım → 1,0 tavan.
    assert eg._speedbrake_target_w12(4, 3000.0, (vmax + 5.0) * KT2FPS, False) == pytest.approx(0.5)
    assert eg._speedbrake_target_w12(4, 3000.0, (vmax + 10.0) * KT2FPS, False) == pytest.approx(1.0)
    assert eg._speedbrake_target_w12(4, 3000.0, 500.0 * KT2FPS, False) == 1.0
    # W12.1: Faz 5: v_max(5) = 150 + 20 = 170 → eşik = max(170 + 0, 160) = 170 kt.
    assert eg._speedbrake_target_w12(5, 500.0, 160.0 * KT2FPS, False) == 0.0
    assert eg._speedbrake_target_w12(5, 500.0, 170.0 * KT2FPS, False) == 0.0
    assert eg._speedbrake_target_w12(5, 500.0, 175.0 * KT2FPS, False) == pytest.approx(0.5)
    assert eg._speedbrake_target_w12(5, 500.0, 180.0 * KT2FPS, False) == pytest.approx(1.0)
    # sb_margin_kt eşiği yukarı kaydırır (170 + 20 = 190); sb_off_kt altında her zaman 0.
    custom = _twin(energy_guidance={"mode": "w12", "sb_margin_kt": 20.0})
    assert custom._speedbrake_target_w12(5, 500.0, 165.0 * KT2FPS, False) == 0.0
    assert custom._speedbrake_target_w12(5, 500.0, 190.0 * KT2FPS, False) == 0.0
    assert custom._speedbrake_target_w12(5, 500.0, 195.0 * KT2FPS, False) == pytest.approx(0.5)
    high_off = _twin(energy_guidance={"mode": "w12", "sb_off_kt": 200.0})
    assert high_off._speedbrake_target_w12(5, 500.0, 190.0 * KT2FPS, False) == 0.0
    assert high_off._speedbrake_target_w12(5, 500.0, 200.0 * KT2FPS, False) == 0.0
    assert high_off._speedbrake_target_w12(5, 500.0, 205.0 * KT2FPS, False) == pytest.approx(0.5)
    # Havada olmuş uçak yerdeyken (rollout) tam fren; hiç havalanmamışsa faz dışı 0.
    assert eg._speedbrake_target_w12(5, 0.0, 50.0 * KT2FPS, True) == 0.0
    eg._was_airborne = True
    assert eg._speedbrake_target_w12(5, 0.0, 50.0 * KT2FPS, True) == 1.0
    # eg yoksa yeni yöntem 0 döner (eski yol zaten ayrı yoldan çağrılmaz).
    assert _twin()._speedbrake_target_w12(5, 500.0, 400.0 * KT2FPS, False) == 0.0


# ------------------------------------------------------------------ ikiz flare yasası


def test_flare_law_w12_holdoff_pi_latch_and_reset() -> None:
    # Hold-off: vc > temas hedefi (150) + pay (100) = 250 kt → batış hedefi 0,5 ft/s.
    hold = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    active, theta_hold = hold._flare_law(5, 150.0, -8.0, False, False, 0.01, 260.0 * KT2FPS)
    assert active is True
    assert hold._flare_latched is True and hold._flare_used is True
    # err = 8 − 0,5 = 7,5 → 0,012×7,5 + 0,004×7,5×0,01 = 0,0903
    assert theta_hold == pytest.approx(0.0903)
    assert hold._flare_int == pytest.approx(0.0003)
    # Normal mod (vc = 200 ≤ 250): AGL 150 ≥ flare_sched_agl_ft (90) → frac=1 →
    # batış hedefi flare_sink_fps = 7,0 (W12.1) → err = 1,0 → 0,012·1 + 0,004·1·0,01 = 0,01204.
    normal = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    active_n, theta_normal = normal._flare_law(5, 150.0, -8.0, False, False, 0.01, 200.0 * KT2FPS)
    assert active_n is True and theta_normal == pytest.approx(0.01204)
    assert theta_hold > theta_normal
    # PI integrali adım adım birikir: 50 ek çağrı → int = 51×0,00004 = 0,00204 → 0,01404.
    prior_int = normal._flare_int
    for _ in range(50):
        active_n, theta_later = normal._flare_law(5, 150.0, -8.0, False, False, 0.01, 200.0 * KT2FPS)
    assert normal._flare_int > prior_int
    assert theta_later > theta_normal
    assert theta_later == pytest.approx(0.01404, abs=1e-6)
    # Hold-off üst kırpımı flare_hold_theta_max_rad (0,24); normal üst kırpım 0,30.
    hold_cap = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    for _ in range(500):
        active_c, theta_c = hold_cap._flare_law(5, 150.0, -50.0, False, False, 0.01, 300.0 * KT2FPS)
    assert active_c is True and theta_c == pytest.approx(0.24)
    norm_cap = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    for _ in range(500):
        active_nc, theta_nc = norm_cap._flare_law(5, 150.0, -50.0, False, False, 0.01, 200.0 * KT2FPS)
    assert active_nc is True and theta_nc == pytest.approx(0.30)
    # Anti-windup: doygunlukta (candidate ≥ theta_max, err > 0) integral DONAR.
    # 12 fps hatada kp×12 = 0,144; theta_max = 0,24 → integral 0,096'da durur (0,24'e gitmez).
    assert hold_cap._flare_int == pytest.approx(0.09648, abs=1e-4)
    frozen = hold_cap._flare_int
    hold_cap._flare_law(5, 150.0, -50.0, False, False, 0.01, 300.0 * KT2FPS)
    assert hold_cap._flare_int == pytest.approx(frozen)
    # W12 latch yapışkan: agl > 200 (flare_engage_agl_ft) olsa da balloon'da düşmez.
    sticky = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    assert sticky._flare_law(5, 150.0, -8.0, False, False, 0.01, 200.0 * KT2FPS)[0] is True
    active_above, _ = sticky._flare_law(5, 250.0, -2.0, False, False, 0.01, 200.0 * KT2FPS)
    assert active_above is True and sticky._flare_latched is True
    # Yerde (on_ground) / faz 5 dışı: latch, tek-atımlık bayrak ve integral sıfırlanır.
    out_ground = sticky._flare_law(5, 3.0, -2.0, True, False, 0.01, 200.0 * KT2FPS)
    assert out_ground == (False, 0.0)
    assert sticky._flare_latched is False and sticky._flare_used is False and sticky._flare_int == 0.0
    sticky._flare_law(5, 150.0, -8.0, False, False, 0.01, 200.0 * KT2FPS)
    out_phase4 = sticky._flare_law(4, 150.0, -8.0, False, False, 0.01, 200.0 * KT2FPS)
    assert out_phase4 == (False, 0.0) and sticky._flare_int == 0.0
    # Gear-up (takım yukarı) kapısı flare'i açmaz.
    gear_up = _twin(flare_authority="twin", energy_guidance={"mode": "w12"})
    assert gear_up._flare_law(5, 100.0, -10.0, False, True, 0.01, 200.0 * KT2FPS) == (False, 0.0)


def test_flare_law_agl_scheduled_sink_profile_and_hold_agl_band() -> None:
    """W12.1: AGL zamanlı batış profili (7,0 → 2,0 ft/s; 90→30 ft) + hold AGL bandı."""
    def first_theta(eg_overrides: dict[str, Any], *, agl: float, vc_kt: float) -> float:
        twin = _twin(
            flare_authority="twin", energy_guidance={"mode": "w12", **eg_overrides}
        )
        active, theta = twin._flare_law(5, agl, -8.0, False, False, 0.01, vc_kt * KT2FPS)
        assert active is True
        return theta

    # agl ≥ 90: frac = 1 → hedef flare_sink_fps = 7,0 → err = 1,0 → 0,01204.
    assert first_theta({}, agl=150.0, vc_kt=200.0) == pytest.approx(0.01204)
    assert first_theta({}, agl=90.0, vc_kt=200.0) == pytest.approx(0.01204)
    # agl 60 (30..90 arası orta): frac = 0,5 → hedef 2 + 0,5·5 = 4,5 → err 3,5 → 0,04214.
    assert first_theta({}, agl=60.0, vc_kt=200.0) == pytest.approx(0.04214)
    # agl ≤ 30: frac = 0 → temas batışı 2,0 → err 6,0 → 0,072 + 0,00024 = 0,07224.
    assert first_theta({}, agl=30.0, vc_kt=200.0) == pytest.approx(0.07224)
    assert first_theta({}, agl=10.0, vc_kt=200.0) == pytest.approx(0.07224)
    # Profil kapatma (üst == alt == 0): sabit flare_sink_fps (7,0) her AGL'de.
    off = {"flare_sched_agl_ft": 0.0, "flare_sched_agl_lo_ft": 0.0}
    assert first_theta(off, agl=15.0, vc_kt=200.0) == pytest.approx(0.01204)
    # Özel uçlar: sink 6,0 / td 1,0 → agl 60 → hedef 3,5 → err 4,5 → 0,05418.
    custom = {"flare_sink_fps": 6.0, "flare_td_sink_fps": 1.0}
    assert first_theta(custom, agl=60.0, vc_kt=200.0) == pytest.approx(0.05418)
    # Hold-off (vc 300 > 250): varsayılan flare_hold_agl_ft=0 → her AGL'de etkin (0,0903);
    # flare_hold_agl_ft=50 → yalnız agl ≤ 50'de hold (0,0903), üstünde normal profil (0,01204).
    assert first_theta({}, agl=40.0, vc_kt=300.0) == pytest.approx(0.0903)
    band = {"flare_hold_agl_ft": 50.0}
    assert first_theta(band, agl=150.0, vc_kt=300.0) == pytest.approx(0.01204)
    assert first_theta(band, agl=40.0, vc_kt=300.0) == pytest.approx(0.0903)
    # Temas batışına inen profilde hız düşükse (vc 200) hold yok; hedef agl 30'da 2,0.
    # (0,07224 yukarıda zaten sınandı; burada hold-off'un yalnız hız koşuluna bağlı
    # olduğunu doğrula: agl 30 + vc 200 → hold YOK.)
    assert first_theta({}, agl=30.0, vc_kt=200.0) == pytest.approx(0.07224)


def test_flare_law_without_eg_uses_base_gains_and_single_shot_rearm() -> None:
    twin = _twin(flare_authority="twin")  # eg yok → taban kazanımlar, kapı 45 ft
    # Yumuşak giriş (sink 0,61 m/s ≤ 2,2) ilk kullanımda kapıyı açar: prop = 2×0,0035 = 0,007;
    # int = 0,0025 × (2 − 3,0) × 0,01 → err kırpımı [-1,5, 3,0] = −1,0 → −0,000025.
    active, theta = twin._flare_law(5, 30.0, -2.0, False, False, 0.01, 200.0 * KT2FPS)
    assert active is True and theta == pytest.approx(0.006975)
    assert twin._flare_used is True and twin._flare_latched is True
    assert twin._flare_int == pytest.approx(-2.5e-5)
    # Pencere üstüne balloon (agl 60 ≥ 45): eg'siz latch düşer; tek-atımlık bayrak kalır.
    assert twin._flare_law(5, 60.0, -2.0, False, False, 0.01, 200.0 * KT2FPS) == (False, 0.0)
    assert twin._flare_latched is False and twin._flare_used is True
    assert twin._flare_int == 0.0
    # Yumuşak dönüş (sink ≤ 2,2) tekrar silahlandırmaz.
    assert twin._flare_law(5, 30.0, -2.0, False, False, 0.01, 200.0 * KT2FPS) == (False, 0.0)
    # Dik batış (> 2,2 m/s) kapıyı yeniden açar.
    steep_active, steep_theta = twin._flare_law(5, 30.0, -10.0, False, False, 0.01, 200.0 * KT2FPS)
    assert steep_active is True and steep_theta > theta


def test_flare_law_base_proportional_without_eg_respects_saturation() -> None:
    twin = _twin(flare_authority="twin")
    # prop yavaş integrali donduracak kadar yüksek (0,10 rad): sink 40 ft/s → 0,14 > 0,10.
    for _ in range(20):
        active, theta = twin._flare_law(5, 30.0, -40.0, False, False, 0.01, 200.0 * KT2FPS)
    assert active is True and theta == pytest.approx(0.10)
    assert twin._flare_int == 0.0  # prop ≥ theta_max → integral dondu (anti-windup)


def test_step_flare_authority_twin_integrates_and_resets() -> None:
    flare_def = _base_def(flare_authority="twin", energy_guidance={"mode": "w12"})
    twin = PX4Twin.from_definition(flare_def)
    base = _twin()
    state5 = {
        "t": 700.0,
        "alt": 1030.0,
        "agl": 30.0,
        "vt": 195.0 * KT2FPS,
        "vc": 195.0 * KT2FPS,
        "hdot": -15.0,
        "phi": 0.0,
        "theta": -0.05,
        "psi": 0.0,
        "phase": 5.0,
    }
    out_f: dict[str, float] = {}
    out_b: dict[str, float] = {}
    for i in range(200):
        state = {**state5, "t": 700.0 + i * 0.01, "agl": max(6.0, 30.0 - 0.1 * i), "alt": 1030.0 - 0.1 * i}
        out_f = twin.step(dict(state), 0.01)
        out_b = base.step(dict(state), 0.01)
    assert twin._flare_latched and twin._flare_used and twin._flare_int > 0.0
    assert out_f["fcs/elevator-cmd-norm"] < out_b["fcs/elevator-cmd-norm"]  # burun yukarı
    # Temasa (agl < 5,6) gelince latch/bayrak/integral sıfırlanır.
    twin.step({**state5, "t": 705.0, "agl": 3.0, "alt": 1003.0}, 0.01)
    assert twin._flare_latched is False and twin._flare_used is False and twin._flare_int == 0.0
    # Bayrak yokken aynı durum dizisi bayt-eşit.
    plain_a = _twin()
    plain_b = _twin()
    for i in range(50):
        state = {**state5, "t": 700.0 + i * 0.01}
        assert plain_a.step(dict(state), 0.01) == plain_b.step(dict(state), 0.01)


# ------------------------------------------------------------------ TECS / gain_schedule


def _tecs_schedule() -> dict[str, Any]:
    return {
        "tecs": {
            "k_energy": 0.35,
            "k_couple": 0.0004,
            "k_alt": 0.00045,
            "k_edot": 0.0022,
            "k_dist_p": 0.001,
            "k_dist_i": 0.0004,
        },
        "point_0": {
            "alt_ft": 1500.0,
            "vc_kt": 160.0,
            "k_alt": 0.00045,
            "k_edot": 0.0022,
            "k_dist_p": 0.001,
            "k_dist_i": 0.0004,
        },
        "point_1": {
            "alt_ft": 8000.0,
            "vc_kt": 300.0,
            "k_alt": 0.0008,
            "k_edot": 0.003,
            "k_dist_p": 0.002,
            "k_dist_i": 0.0005,
        },
    }


def test_parse_gain_schedule_valid_and_invalid() -> None:
    assert _parse_gain_schedule(None) is None
    assert _parse_gain_schedule("x") is None
    assert _parse_gain_schedule({}) is None
    assert _parse_gain_schedule({"p0": {"alt_ft": "x"}}) is None
    assert _parse_gain_schedule({"point_0": {"alt_ft": 1500.0}}) is None  # vc_kt yok
    parsed = _parse_gain_schedule(_tecs_schedule())
    assert parsed is not None
    assert len(parsed["points"]) == 2
    assert parsed["points"][0]["alt_ft"] == 1500.0  # (alt, vc) sıralı
    assert parsed["tecs"]["k_energy"] == 0.35
    # Geçersiz blok (bool/NaN) atlanır, geçerli nokta kalır.
    mixed = _parse_gain_schedule(
        {
            "point_0": {"alt_ft": 1500.0, "vc_kt": 160.0, "k_alt": 0.00045},
            "point_1": {"alt_ft": 8000.0, "vc_kt": 300.0, "k_alt": True},
            "point_2": {"alt_ft": 3000.0, "vc_kt": 230.0, "k_alt": float("nan")},
        }
    )
    assert mixed is not None and [p["alt_ft"] for p in mixed["points"]] == [1500.0]


def test_tecs_law_direction_and_schedule_point_override() -> None:
    twin = _twin(gain_schedule=_tecs_schedule())
    target = 150.0 * KT2FPS
    # Aynı durumda yavaş uçak (150 kt) ile hedefte; hızlı uçak (200 kt) fazla enerjili.
    slow_theta, slow_e_dist, kp_s, ki_s = twin._tecs_law(
        2000.0, 150.0 * KT2FPS, 150.0 * KT2FPS, -20.0, 500.0, 1500.0, target
    )
    fast_theta, fast_e_dist, kp_f, ki_f = twin._tecs_law(
        2000.0, 200.0 * KT2FPS, 200.0 * KT2FPS, -20.0, 500.0, 1500.0, target
    )
    assert fast_theta > slow_theta  # hızlıysa burun yukarı (k_couple)
    assert fast_e_dist < slow_e_dist  # hızlı uçakta enerji dağılım hatası daha negatif
    assert fast_e_dist < 0.0
    # (2000,150) → point_0 (1500,160) daha yakın: k_dist_p = 0,001, k_dist_i = 0,0004.
    assert kp_s == kp_f == pytest.approx(0.001)
    assert ki_s == ki_f == pytest.approx(0.0004)
    # (7000, 250) → point_1 (8000, 300) daha yakın: nokta kazançları tecs bloğunu ezer.
    point = twin._schedule_point(7000.0, 250.0)
    assert point is not None and point["alt_ft"] == 8000.0
    assert twin._schedule_point(1000.0, 150.0)["alt_ft"] == 1500.0
    theta_p, _, kp_p, ki_p = twin._tecs_law(
        7000.0, target, 290.0 * KT2FPS, 0.0, 502.0, 7000.0, target
    )
    assert kp_p == pytest.approx(0.002) and ki_p == pytest.approx(0.0005)
    assert theta_p == pytest.approx(0.0)  # alt hedef = mevcut, hız hedefte, hdot = 0
    # k_alt noktadan gelir: 100 ft alt hedef → 0.0008 × 100 = 0.08.
    theta_gain, _, _, _ = twin._tecs_law(
        7000.0, target, 290.0 * KT2FPS, 0.0, 503.0, 7100.0, target
    )
    assert theta_gain == pytest.approx(0.0008 * 100.0)
    # tecs bloğu yoksa yapısal ayarın kazanımlarına düşer.
    only_points = _twin(gain_schedule={"point_0": _tecs_schedule()["point_1"]})
    assert only_points._gsched is not None
    assert only_points._schedule_point(8000.0, 300.0)["alt_ft"] == 8000.0


def test_step_with_gain_schedule_changes_outputs_and_invalid_is_ignored() -> None:
    tecs = _twin(gain_schedule=_tecs_schedule())
    base = _twin()
    # Faz 4 havada: TECS yasası pitch/gazı değiştirir.
    out_base = _run_steps(base, [dict(STATE4) for _ in range(5)])
    state = dict(STATE4)
    out_tecs: dict[str, float] = {}
    for i in range(5):
        out_tecs = tecs.step({**state, "t": 500.0 + i * 0.01}, 0.01)
    assert out_tecs != out_base
    # Yavaş uçak, aynı irtifa/hedefte hızlıdan daha çok gaz alır (enerji dağılımı PI).
    slow = PX4Twin.from_definition(_base_def(gain_schedule=_tecs_schedule()))
    fast = PX4Twin.from_definition(_base_def(gain_schedule=_tecs_schedule()))
    slow_out: dict[str, float] = {}
    fast_out: dict[str, float] = {}
    for i in range(150):
        st_slow = {**STATE4, "t": 500.0 + i * 0.01, "vt": 150.0 * KT2FPS, "vc": 150.0 * KT2FPS}
        st_fast = {**STATE4, "t": 500.0 + i * 0.01, "vt": 200.0 * KT2FPS, "vc": 200.0 * KT2FPS}
        slow_out = slow.step(st_slow, 0.01)
        fast_out = fast.step(st_fast, 0.01)
    assert slow_out["fcs/throttle-cmd-norm"] > fast_out["fcs/throttle-cmd-norm"]
    # Geçersiz gain_schedule sessizce eski yola düşer (bayt-eşit).
    bad = _twin(gain_schedule={"p0": {"alt_ft": "x"}})
    assert bad._gsched is None
    assert _run_steps(bad, [dict(STATE4) for _ in range(10)]) == _run_steps(
        _twin(), [dict(STATE4) for _ in range(10)]
    )


def test_to_definition_roundtrip_with_w12_fields() -> None:
    loop_structure = {
        "pitch_vertical": "cascade_vs",
        "pitch_rate": "pi",
        "flare": "sink_pi_hddot",
        "speed": "pi_accel",
        "low_alt_guard": True,
    }
    full = _base_def(
        gain_schedule=_tecs_schedule(),
        architecture="px4_cascaded_pid_tecs_lqr",
        flare_authority="twin",
        energy_guidance={"mode": "w12", **{k: v for k, v in list(_EG_DEFAULTS.items())[:5]}},
        loop_structure=loop_structure,
        fcs_blocks=[{"id": "flare_servo", "type": "flare", "params": {"authority": 1.0}}],
    )
    twin = PX4Twin.from_definition(full)
    roundtrip = twin.to_definition()
    for key in (
        "gain_schedule", "architecture", "flare_authority", "energy_guidance",
        "fcs_blocks", _LOOP_KEY,
    ):
        assert roundtrip[key] == full[key], key
    assert roundtrip == full
    assert twin._loop == loop_structure
    assert PX4Twin.from_definition(roundtrip)._loop == loop_structure
    # eg bloğu olan tanımda _eg dolu; flare yetkisi twin.
    assert twin._eg is not None and twin._flare_twin is True
    assert twin._gsched is not None
    assert all(math.isfinite(value) for value in twin._eg.values())


# ------------------------------------------------------------------ W12.2 çevrim yapısı (loop_structure)


def test_parse_loop_structure_defaults_invalid_and_case() -> None:
    assert _LOOP_KEY == "loop_structure"
    assert _LOOP_DEFAULTS == {
        "pitch_vertical": "direct",
        "pitch_rate": "p",
        "flare": "sink_pi",
        "speed": "pi",
        "low_alt_guard": False,
    }
    assert set(_LOOP_CHOICES) == {"pitch_vertical", "pitch_rate", "flare", "speed"}
    assert len(_LOOP_PARAM_DEFAULTS) == 12
    from px4_twin.synthesis import LOOP_PARAMS

    assert set(_LOOP_PARAM_DEFAULTS) == set(LOOP_PARAMS)
    for raw in (None, "w12", 3, [], {}):
        assert _parse_loop_structure(raw) == _LOOP_DEFAULTS
    parsed = _parse_loop_structure(
        {
            "pitch_vertical": " Cascade_VS ",
            "pitch_rate": " PI ",
            "flare": " SINK_PI_HDDOT ",
            "speed": "PI_ACCEL",
            "low_alt_guard": True,
            "bilinmeyen": 5,
        }
    )
    assert parsed == {
        "pitch_vertical": "cascade_vs",
        "pitch_rate": "pi",
        "flare": "sink_pi_hddot",
        "speed": "pi_accel",
        "low_alt_guard": True,
    }
    invalid = _parse_loop_structure(
        {
            "pitch_vertical": "x",
            "pitch_rate": 123,
            "flare": True,
            "speed": "bogus",
            "low_alt_guard": 1,
        }
    )
    assert invalid == _LOOP_DEFAULTS
    mixed = _parse_loop_structure(
        {"pitch_vertical": "cascade_vs", "pitch_rate": "bad", "low_alt_guard": True}
    )
    assert mixed["pitch_vertical"] == "cascade_vs"
    assert mixed["pitch_rate"] == "p" and mixed["low_alt_guard"] is True


def test_loop_structure_absent_default_or_invalid_step_byte_equal() -> None:
    states = LEGACY_REFERENCE["phase4"][0]
    base_out = _run_steps(_twin(), states)
    for block in (
        {},
        dict(_LOOP_DEFAULTS),
        {"pitch_vertical": "bogus", "pitch_rate": 3, "flare": None, "speed": "x", "low_alt_guard": 1},
        "bozuk",
        None,
    ):
        twin = _twin(loop_structure=block)
        assert twin._loop == _LOOP_DEFAULTS
        assert _run_steps(twin, states) == base_out


def test_cascade_vs_vertical_low_agl_and_low_alt_guard() -> None:
    eg = {"mode": "w12"}
    gains = {
        "fw_vs_alt_kp": 0.05,
        "fw_vs_kp": 0.008,
        "fw_vs_ki": 0.0,
        "fw_vs_hdot_max_fps": 80.0,
        "fw_vs_low_agl_fps": 6.0,
        "fw_vs_blend_agl_ft": 2500.0,
    }
    loop = {"pitch_vertical": "cascade_vs"}
    low = _twin(energy_guidance=eg, loop_structure=loop, gains=dict(gains))
    high = _twin(energy_guidance=eg, loop_structure=loop, gains=dict(gains))
    theta_low = low._pitch_setpoint(5, 500.0, 0.0, 150.0 * KT2FPS, -5.0, False, False)
    theta_high = high._pitch_setpoint(5, 500.0, 2500.0, 150.0 * KT2FPS, -5.0, False, False)
    # Alçak AGL'de batış tavanı fw_vs_low_agl_fps (6 ft/s) → daha az burun-aşağı.
    assert theta_low > theta_high
    assert theta_low >= _EG_DEFAULTS["p5_flat_theta_min_rad"] - 1e-9
    assert "vs_pitch" in low._integrals
    low.reset()
    assert "vs_pitch" not in low._integrals
    # Aynı durumda düz (direct) yasayla fark ve zarf içi.
    direct = _twin(energy_guidance=eg)
    theta_direct = direct._pitch_setpoint(5, 500.0, 0.0, 150.0 * KT2FPS, -5.0, False, False)
    assert theta_low != pytest.approx(theta_direct)
    # low_alt_guard: faz 4, AGL 300 (<400), batış 13 ft/s (>12) → pitch-up ekler.
    eg_loop = _twin(energy_guidance=eg, loop_structure={"low_alt_guard": True})
    eg_plain = _twin(energy_guidance=eg)
    guarded = eg_loop._pitch_setpoint(4, 2100.0, 300.0, 180.0 * KT2FPS, -13.0, False, False)
    plain = eg_plain._pitch_setpoint(4, 2100.0, 300.0, 180.0 * KT2FPS, -13.0, False, False)
    assert guarded > plain
    assert guarded <= _EG_DEFAULTS["p4_theta_max_rad"] + 1e-9
    # Koruma eşiği altında / yüksekte etkisiz.
    assert eg_loop._pitch_setpoint(
        4, 2100.0, 300.0, 180.0 * KT2FPS, -5.0, False, False
    ) == pytest.approx(eg_plain._pitch_setpoint(4, 2100.0, 300.0, 180.0 * KT2FPS, -5.0, False, False))
    assert eg_loop._pitch_setpoint(
        4, 2100.0, 450.0, 180.0 * KT2FPS, -13.0, False, False
    ) == pytest.approx(eg_plain._pitch_setpoint(4, 2100.0, 450.0, 180.0 * KT2FPS, -13.0, False, False))


def test_pitch_rate_pi_anti_windup_and_reset() -> None:
    states = [
        {**STATE4, "t": 500.0 + i * 0.01, "theta": -0.15, "q": 0.0}
        for i in range(60)
    ]
    base = _twin()
    pi = _twin(loop_structure={"pitch_rate": "pi"}, gains={"fw_pitch_rate_ki": 0.06})
    base_out = _run_steps(base, states)
    pi_out = _run_steps(pi, states)
    assert pi_out["fcs/elevator-cmd-norm"] != pytest.approx(base_out["fcs/elevator-cmd-norm"])
    assert abs(pi._integrals.get("pitch_rate", 0.0)) <= _RATE_INTEGRAL_LIMIT + 1e-9
    assert pi._integrals.get("pitch_rate", 0.0) != 0.0
    pi.reset()
    assert "pitch_rate" not in pi._integrals
    fresh = _twin(loop_structure={"pitch_rate": "pi"}, gains={"fw_pitch_rate_ki": 0.06})
    assert _run_steps(pi, states[:3]) == _run_steps(fresh, states[:3])


def test_flare_hddot_loop_and_reset() -> None:
    eg = {"mode": "w12"}
    flare = {"energy_guidance": eg, "flare_authority": "twin"}
    base = _twin(**flare)
    hddot = _twin(
        **flare,
        loop_structure={"flare": "sink_pi_hddot"},
        gains={"fw_flare_hddot_kp": 0.0036},
    )
    active_a, theta_a1 = base._flare_law(5, 50.0, -15.0, False, False, 0.01, 150.0 * KT2FPS)
    active_b, theta_b1 = hddot._flare_law(5, 50.0, -15.0, False, False, 0.01, 150.0 * KT2FPS)
    assert active_a is True and active_b is True
    assert theta_a1 == pytest.approx(theta_b1)  # ilk adımda hddot yok
    active_a, theta_a2 = base._flare_law(5, 50.0, -5.0, False, False, 0.01, 150.0 * KT2FPS)
    active_b, theta_b2 = hddot._flare_law(5, 50.0, -5.0, False, False, 0.01, 150.0 * KT2FPS)
    assert active_a is True and active_b is True
    assert theta_b2 < theta_a2 - 1e-4  # hddot > 0 → çekişi azalt (negatif terim)
    assert "flare_hddot" in hddot._filters and "flare_hdot_prev" in hddot._filters
    # Yerde/faz dışında filtreler temizlenir; reset de temizler.
    _, theta_ground = hddot._flare_law(5, 0.0, -5.0, True, False, 0.01, 150.0 * KT2FPS)
    assert theta_ground == 0.0
    assert "flare_hddot" not in hddot._filters and "flare_hdot_prev" not in hddot._filters
    hddot._flare_law(5, 50.0, -15.0, False, False, 0.01, 150.0 * KT2FPS)
    hddot.reset()
    assert "flare_hddot" not in hddot._filters and not hddot._filters


def test_speed_accel_forward_feed_and_low_speed_thr_support() -> None:
    eg = {"mode": "w12"}
    # negative vt_dot (yavaşlama) → gaz ileri beslemesi pozitif (gaz artar).
    base = _twin(energy_guidance=eg)
    accel = _twin(
        energy_guidance=eg,
        loop_structure={"speed": "pi_accel"},
        gains={"fw_throttle_accel_ff": 0.05},
    )
    base_out: dict[str, float] = {}
    accel_out: dict[str, float] = {}
    for i in range(40):
        v = (190.0 - 0.3 * i) * KT2FPS
        st = {**STATE4, "t": 500.0 + i * 0.01, "vt": v, "vc": v}
        base_out = base.step(dict(st), 0.01)
        accel_out = accel.step(dict(st), 0.01)
    assert accel_out["fcs/throttle-cmd-norm"] > base_out["fcs/throttle-cmd-norm"]
    assert accel_out["fcs/throttle-cmd-norm"] <= 0.5 + 1e-12
    assert "accel_vt_dot" in accel._filters
    # Düşük hız itki desteği: hedef + marj altındaki hızda gaz artar.
    on = _twin(
        energy_guidance={
            "mode": "w12",
            "low_speed_thr_kp": 0.03,
            "low_speed_thr_margin_kt": 5.0,
        }
    )
    off = _twin(
        energy_guidance={
            "mode": "w12",
            "low_speed_thr_kp": 0.0,
            "low_speed_thr_margin_kt": 5.0,
        }
    )
    st5 = {
        "t": 700.0,
        "alt": 330.0,
        "agl": 300.0,
        "vt": 152.0 * KT2FPS,
        "vc": 152.0 * KT2FPS,
        "hdot": -10.0,
        "phi": 0.0,
        "theta": -0.05,
        "psi": 0.0,
        "phase": 5.0,
    }
    out_on = {}
    out_off = {}
    for i in range(30):
        st = {**st5, "t": 700.0 + i * 0.01}
        out_on = on.step(dict(st), 0.01)
        out_off = off.step(dict(st), 0.01)
    assert out_on["fcs/throttle-cmd-norm"] > out_off["fcs/throttle-cmd-norm"]
    assert out_on["fcs/throttle-cmd-norm"] <= 0.5 + 1e-12


def test_eg_pitch_envelope_and_tecs_phase5_low_agl_skip() -> None:
    twin = _twin(energy_guidance={"mode": "w12"})
    lo0, hi0, excess0 = twin._eg_pitch_envelope(5, 0.0, 150.0 * KT2FPS)
    assert lo0 == pytest.approx(_EG_DEFAULTS["p5_flat_theta_min_rad"])
    assert hi0 == pytest.approx(_EG_DEFAULTS["p5_theta_max_rad"])
    assert excess0 == 0.0
    lo_mid, _, _ = twin._eg_pitch_envelope(5, 550.0, 150.0 * KT2FPS)
    lo_hi, _, _ = twin._eg_pitch_envelope(5, 1100.0, 150.0 * KT2FPS)
    assert lo_hi < lo_mid < lo0
    assert lo_hi == pytest.approx(_EG_DEFAULTS["p5_theta_min_rad"])
    # Hız tavanı aşımı excess_fps pozitif (faz 5 v_max = 170 kt varsayılan).
    _, _, excess_fast = twin._eg_pitch_envelope(5, 500.0, 200.0 * KT2FPS)
    assert excess_fast == pytest.approx(30.0 * KT2FPS, abs=1e-6)
    # TECS faz 5'te AGL < p5_flat_agl_hi_ft (1100) iken devre dışı: gain_schedule
    # varlığı çıktıyı değiştirmez (W12 yasası devralır); 1100 üstünde TECS etkin.
    tecs = _twin(gain_schedule=_tecs_schedule(), energy_guidance={"mode": "w12"})
    plain = _twin(energy_guidance={"mode": "w12"})

    def _phase5_output(twin_x: PX4Twin, agl: float) -> dict[str, float]:
        out: dict[str, float] = {}
        for i in range(5):
            st = {
                "t": 700.0 + i * 0.01,
                "alt": agl + 30.0,
                "agl": agl,
                "vt": 170.0 * KT2FPS,
                "vc": 170.0 * KT2FPS,
                "hdot": -10.0,
                "phi": 0.0,
                "theta": -0.05,
                "psi": 0.0,
                "phase": 5.0,
            }
            out = twin_x.step(st, 0.01)
        return out

    low_tecs = _phase5_output(tecs, 900.0)
    low_plain = _phase5_output(plain, 900.0)
    assert low_tecs == low_plain
    high_tecs = _phase5_output(_twin(gain_schedule=_tecs_schedule(), energy_guidance={"mode": "w12"}), 1200.0)
    high_plain = _phase5_output(_twin(energy_guidance={"mode": "w12"}), 1200.0)
    assert high_tecs != high_plain
