"""W7-C1 uçuş kalitesi testleri: kalkış→tırmanış geçişi, G sıçraması korumaları.

``px4_twin/controller.py`` ve ``runner_jsbsim/flight.py`` (jsbsim'siz, saf
sözlük + sahte fdm ile) şu davranışları pinler:

* Faz 0 (KALKIS) hız PI'ı kalkış rampasını kısıp uçağı yerde 180 kt'de
  tutmaz: rampa tam askeri güce çıkar (aksi halde uçak rotasyon hızına
  çıkamıyor, t=40 s faz 1 geçişi yerde yakalayıp 4.4-5.3 g nz sıçraması
  üretiyordu). Açık ``speed_fps`` override'ı verilirse PI yine çalışır.
* Faz 1 sabit zamanlı başlar; uçak hâlâ yerdeyse/200 ft altındaysa faz 0
  rotasyon/tırmanış yasası sürer, 200→600 ft bandında tırmanış yasasına
  doğrusal harmonlanır (bumpless devir; ani pitch sıçraması yok).
* Kalkış yuvarlanmasında (faz 0, AGL < 30 ft) aileron otoritesi 0.10 ile
  sınırlanır (yüksek dinamik basınçta roll-rate limit-cycle'ı gövdeyi
  zıplatıp 2.9 g rotasyon sıçraması üretiyordu); 30 ft üstünde tam limit.
* Faz 5'te opsiyonel ``gear_up`` (takım yukarı) yalnız o dalda batış ön-yükü
  ve daha dik dalış tabanı uygular; normal inişte (gear_up yok/0) yasa
  değişmez. ``gear_up`` bozuk/eksik gelirse sessizce False'a düşer.
* ``flight.py``: faz < 5'te takım 150 ft altında/yerde toplanmaz (WOW/AGL
  koruması); takımı yukarı kilitli (flap_gear tam arıza) göbek inişinde
  gear-down için ayarlı 45 ft flare servosu devreye girmez (yüksek hızda
  zoom/limit-cycle → no_touchdown_float), twin faz-5 yasası indirir.
* ``_twin_state`` opsiyonel ``gear_up`` alanını taşır (``cross_m`` gibi).
"""

from __future__ import annotations

import pytest

from px4_twin.controller import (
    _AILERON_TAKEOFF_AGL_FT,
    _AILERON_TAKEOFF_LIMIT,
    _PHASE5_GEAR_UP_SINK_BIAS_FPS,
    _PHASE5_GEAR_UP_THETA_MIN_RAD,
    CLIMB_HANDOVER_END_AGL_FT,
    CLIMB_HANDOVER_START_AGL_FT,
    DEFAULT_GAINS,
    KT2FPS,
    PHASE_COUNT,
    ROTATION_AGL_FT,
    ROTATION_VC_KT,
    PX4Twin,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, _BaselineAutopilot, _twin_state

DT: float = 1.0 / 120.0


def _twin(gains: dict[str, float] | None = None) -> PX4Twin:
    """Kalkış testleri için ikiz (varsayılan: A4 Gen-0 kazanç seti)."""
    definition: dict[str, object] = {
        "name": "c1-test",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
    }
    if gains is not None:
        definition["gains"] = gains
    return PX4Twin.from_definition(definition)  # type: ignore[arg-type]


def _ground_state(**overrides: float) -> dict[str, float]:
    """Faz 0/1 yerde yuvarlanma durumu (zorunlu STATE_KEYS)."""
    state: dict[str, float] = {
        "t": 10.0,
        "alt": 5.0,
        "agl": 5.0,
        "vt": 320.0,
        "vc": 180.0 * KT2FPS,
        "hdot": 0.0,
        "phi": 0.0,
        "theta": 0.02,
        "psi": 0.0,
        "phase": 0.0,
    }
    state.update(overrides)
    return state


# ------------------------------------------------- faz 1 kalkış→tırmanış devri


def test_phase1_on_ground_holds_takeoff_rotation_law() -> None:
    """Faz 1 yerdeyken faz 0 rotasyon yasasının birebir aynısını sürdürür."""
    twin = _twin()
    for vc_kt, expected in ((100.0, 0.0), (ROTATION_VC_KT + 25.0, 0.15)):
        args = {"alt": 5.0, "agl": 5.0, "vc": vc_kt * KT2FPS, "hdot": 0.0, "on_ground": True}
        phase0 = twin._pitch_setpoint(0, **args)
        phase1 = twin._pitch_setpoint(1, **args)
        assert phase0 == pytest.approx(expected)
        assert phase1 == pytest.approx(phase0), "faz 1 yerde rotasyon yasasından kopmamalı"


def test_phase1_low_agl_blends_bumplessly_into_climb_law() -> None:
    """200 ft altı kalkış tırmanış yasası; 200-600 ft doğrusal harman; üstü tırmanış."""
    twin = _twin()
    vc = 200.0 * KT2FPS
    low_args = {"alt": 150.0, "agl": 150.0, "vc": vc, "hdot": 0.0, "on_ground": False}
    assert twin._pitch_setpoint(1, **low_args) == pytest.approx(
        twin._pitch_setpoint(0, **low_args)
    )
    assert twin._pitch_setpoint(1, **low_args) == pytest.approx(0.16)

    # Harman bandı monoton: kalkış değeri (0.12) → tırmanış yasası (0.26).
    band = [
        ROTATION_AGL_FT + 1.0,
        0.5 * (CLIMB_HANDOVER_START_AGL_FT + CLIMB_HANDOVER_END_AGL_FT),
        CLIMB_HANDOVER_END_AGL_FT - 0.01,
    ]
    values = [
        twin._pitch_setpoint(
            1, alt=alt, agl=alt, vc=vc, hdot=0.0, on_ground=False
        )
        for alt in band
    ]
    assert values[0] == pytest.approx(0.12, abs=0.01)
    assert all(0.12 - 1e-9 <= value <= 0.26 + 1e-9 for value in values)
    assert values[0] < values[1] < values[2]

    # Harman sonu süreklilik: 600 ft'de tırmanış yasasına dikişsiz bağlanır.
    end = CLIMB_HANDOVER_END_AGL_FT
    below = twin._pitch_setpoint(
        1, alt=end - 0.01, agl=end - 0.01, vc=vc, hdot=0.0, on_ground=False
    )
    above = twin._pitch_setpoint(1, alt=end, agl=end, vc=vc, hdot=0.0, on_ground=False)
    assert below == pytest.approx(above, abs=2e-5)

    alt, hdot = 900.0, 50.0
    expected = min(
        max(
            DEFAULT_GAINS["fw_pitch_alt_kp"] * (22000.0 - alt)
            - DEFAULT_GAINS["fw_pitch_vs_kp"] * hdot,
            0.0,
        ),
        0.26,
    )
    assert twin._pitch_setpoint(
        1, alt=alt, agl=alt, vc=vc, hdot=hdot, on_ground=False
    ) == pytest.approx(expected)


def test_phase1_transition_on_ground_does_not_jump_theta_slew() -> None:
    """Faz 0→1 sınırında yerde pitch setpoint sürüklemesi hız sınırını aşmaz."""
    twin = _twin()
    base = _ground_state(vc=100.0 * KT2FPS, vt=170.0)
    for i in range(5):
        twin.step({**base, "t": 10.0 + i * DT, "phase": 0.0}, DT)
    fast = _ground_state(vc=(ROTATION_VC_KT + 25.0) * KT2FPS, vt=320.0)
    for i in range(10):
        twin.step({**fast, "t": 10.1 + i * DT, "phase": 0.0}, DT)
    before = twin._theta_slew
    twin.step({**fast, "t": 10.3, "phase": 1.0}, DT)
    delta = abs(twin._theta_slew - before)
    assert 0.0 < delta <= 0.06 * DT + 1e-12
    assert twin._theta_slew < 0.15


# ---------------------------------------------------- faz 0 hız / aileron


def test_phase0_throttle_ramp_is_not_choked_by_speed_hold() -> None:
    """Faz 0'da hız PI'ı kalkış rampasını kısmaz: vt 180 kt üstünde bile 0.5."""
    twin = _twin(dict(DEFAULT_AUTOPILOT_DEF["gains"]))
    state = _ground_state(vt=360.0, vc=210.0 * KT2FPS)
    dt = 0.02
    out: dict[str, float] = {}
    for i in range(60):
        out = twin.step({**state, "t": 10.0 + i * dt}, dt)
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.5, abs=1e-6)

    # Açık speed_fps override'ı verilince PI yine devrededir (throttle kesilir).
    overridden = _twin(dict(DEFAULT_AUTOPILOT_DEF["gains"]))
    overridden.set_targets(speed_fps=250.0)
    for i in range(60):
        out = overridden.step({**state, "t": 10.0 + i * dt}, dt)
    assert out["fcs/throttle-cmd-norm"] < 0.5 - 1e-3


def test_phase0_ground_aileron_is_limited_below_30ft_only() -> None:
    """Yerde/30 ft altı faz 0 aileronu 0.10 tavanında; havada 30 ft üstü tam limit."""
    dt = 0.05
    state = _ground_state(phi=0.10, psi=0.2, vc=180.0 * KT2FPS)
    low = _twin()
    out_low: dict[str, float] = {}
    for i in range(80):
        out_low = low.step({**state, "t": 10.0 + i * dt}, dt)
    assert abs(out_low["fcs/aileron-cmd-norm"]) <= _AILERON_TAKEOFF_LIMIT + 1e-9
    assert abs(out_low["fcs/aileron-cmd-norm"]) >= _AILERON_TAKEOFF_LIMIT - 0.03

    high = _twin()
    high.set_targets(roll_rad=0.3)
    air_state = _ground_state(
        agl=_AILERON_TAKEOFF_AGL_FT + 70.0,
        alt=_AILERON_TAKEOFF_AGL_FT + 70.0,
        vc=220.0 * KT2FPS,
        vt=360.0,
    )
    out_high: dict[str, float] = {}
    for i in range(30):
        out_high = high.step({**air_state, "t": 10.0 + i * dt}, dt)
    assert abs(out_high["fcs/aileron-cmd-norm"]) > _AILERON_TAKEOFF_LIMIT + 0.05


# --------------------------------------------------------- faz 5 gear_up


def test_phase5_gear_up_bias_and_deeper_dive_clamp() -> None:
    """gear_up yalnız o dalda batış ön-yükü + daha dik taban verir."""
    twin = _twin()
    args = {"alt": 150.0, "agl": 150.0, "vc": 280.0 * KT2FPS, "hdot": -6.0, "on_ground": False}
    normal = twin._pitch_setpoint(5, gear_up=False, **args)
    gear_up = twin._pitch_setpoint(5, gear_up=True, **args)
    assert normal == pytest.approx(
        -DEFAULT_GAINS["fw_pitch_alt_kp"] * 150.0
        - DEFAULT_GAINS["fw_pitch_vs_kp"] * (-6.0)
    )
    assert normal - gear_up == pytest.approx(
        DEFAULT_GAINS["fw_pitch_vs_kp"] * _PHASE5_GEAR_UP_SINK_BIAS_FPS
    )

    high_args = {
        "alt": 1500.0, "agl": 1500.0, "vc": 280.0 * KT2FPS, "hdot": -5.0, "on_ground": False,
    }
    assert twin._pitch_setpoint(5, gear_up=False, **high_args) == pytest.approx(-0.12)
    assert twin._pitch_setpoint(5, gear_up=True, **high_args) == pytest.approx(
        _PHASE5_GEAR_UP_THETA_MIN_RAD
    )
    assert _PHASE5_GEAR_UP_THETA_MIN_RAD < -0.12


def test_read_gear_up_optional_key_is_defensive() -> None:
    """Eksik/bozuk gear_up asla yükseltmez; geçerli 1.0 True sayılır."""
    twin = _twin()
    assert twin._read_gear_up({}) is False
    assert twin._read_gear_up({"gear_up": 0.0}) is False
    assert twin._read_gear_up({"gear_up": 1.0}) is True
    assert twin._read_gear_up({"gear_up": True}) is True
    assert twin._read_gear_up({"gear_up": float("nan")}) is False
    assert twin._read_gear_up({"gear_up": "1"}) is False


def test_twin_state_carries_optional_gear_up_only_alongside_state_keys() -> None:
    """``_twin_state`` zorunlu 10 anahtar + opsiyonel cross_m/gear_up taşır."""
    base = {
        key: 0.0
        for key in ("t", "alt", "agl", "vt", "vc", "hdot", "phi", "theta", "psi", "phase")
    }
    state = {**base, "cross": 2.0, "gear_up": 1.0}
    projected = _twin_state(1.0, state)
    assert projected["gear_up"] == 1.0
    assert projected["cross_m"] == 2.0
    assert PHASE_COUNT == 6


# ------------------------------------------- flight.py: taban otopilot / takım


class _RecordingFdm:
    """``set_property_value`` çağrılarını sözlükte tutan sahte FDM."""

    def __init__(self) -> None:
        self.props: dict[str, float] = {}

    def set_property_value(self, name: str, value: float) -> None:
        """Özelliği son yazılan değerle saklar."""
        self.props[name] = value


def _ap_state(**overrides: float) -> dict[str, float]:
    """``_BaselineAutopilot.step`` için eksiksiz durum sözlüğü."""
    state: dict[str, float] = {
        "t": 40.0,
        "alt": 100.0,
        "agl": 100.0,
        "vt": 300.0,
        "vc": 250.0,
        "hdot": 10.0,
        "theta": 0.05,
        "phi": 0.0,
        "psi": 0.0,
        "p": 0.0,
        "q": 0.0,
        "r": 0.0,
        "cross": 0.0,
        "mass_frac": 0.5,
        "was_airborne": 0.0,
        "td_time": -1.0,
        "phase": 1.0,
        "failure_phase": 99.0,
        "failure_t": 1e9,
    }
    state.update(overrides)
    return state


def test_baseline_autopilot_does_not_retract_gear_below_150ft() -> None:
    """Faz < 5'te takım 150 ft altında toplanmaz (WOW/AGL koruması)."""
    low_ap = _BaselineAutopilot(0.0, {"type": "none"})
    low_fdm = _RecordingFdm()
    low_ap.step(40.0, _ap_state(phase=1.0, agl=100.0, alt=100.0), low_fdm)
    assert low_fdm.props["gear/gear-cmd-norm"] == 1.0

    high_ap = _BaselineAutopilot(0.0, {"type": "none"})
    high_fdm = _RecordingFdm()
    high_ap.step(40.0, _ap_state(phase=1.0, agl=500.0, alt=500.0), high_fdm)
    assert high_fdm.props["gear/gear-cmd-norm"] == 0.0


def test_baseline_autopilot_skips_gear_down_flare_when_gear_stuck_up() -> None:
    """Takımı yukarı kilitli göbek inişinde 45 ft flare servosu devreye girmez."""
    stuck = _BaselineAutopilot(
        0.0, {"type": "flap_gear", "onset_phase": "approach", "severity": 1.0}
    )
    fdm = _RecordingFdm()
    # Faz 0'da 150 ft üstüne çıkınca takım komutu 0.0 (toplanmış) olur.
    stuck.step(5.0, _ap_state(phase=0.0, t=5.0, agl=500.0, alt=500.0), fdm)
    assert stuck.gear_state == 0.0
    flare_state = _ap_state(
        phase=5.0, t=700.0, alt=40.0, agl=40.0, vt=200.0, vc=210.0, hdot=-60.0, theta=0.0
    )
    stuck.step(700.0, flare_state, fdm)
    assert stuck.flare_servo_cmd is None
    assert fdm.props["gear/gear-cmd-norm"] == 0.0

    normal = _BaselineAutopilot(0.0, {"type": "none"})
    normal_fdm = _RecordingFdm()
    normal.step(5.0, _ap_state(phase=0.0, t=5.0, agl=500.0, alt=500.0), normal_fdm)
    normal.step(700.0, flare_state, normal_fdm)
    assert normal.flare_servo_cmd is not None
    assert normal_fdm.props["gear/gear-cmd-norm"] == 1.0
