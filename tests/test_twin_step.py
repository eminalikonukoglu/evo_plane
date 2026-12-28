"""PX4Twin gerçek ``step`` sözleşme testleri (A10 QA & Entegrasyon — Faz 2/1).

``px4_twin/controller.py`` (A5'in gece yenilenen gerçek kontrol yasası) ve
``px4_twin/verification.py`` public API'sini denetler:

* polarite sözleşmesi (2026-12-17 JSBSim f16 probu): ``elevator +`` = burun
  AŞAĞI — pozitif q (burun yükseliyor) → komut pozitif (burun aşağı baskısı)
* kanal/kilit sözleşmesi: 6 sürülebilir kanal, rol bazlı doygunluklar
* kazanç önceliği: ``gains`` > ``DEFAULT_GAINS``; NaN kazanç sessiz kalmaz
* ``reset()`` durum temizliği: taze ikizle birebir aynı davranış
* NaN/inf/eksik anahtar/tür/aralık hataları: TypeError/ValueError ayrımı
* ``verification.main``: çalıştırılabilir özet raporu yeşil (0.65 sn ölçüm)

jsbsim gerektirmez; tüm senaryolar saf ikiz + sözlük durumudur.
"""

from __future__ import annotations

import inspect
import math

import pytest

from px4_twin import verification
from px4_twin.channel_map import F16_CHANNEL_MAP
from px4_twin.controller import (
    COMMAND_CHANNELS,
    DEFAULT_GAINS,
    STATE_KEYS,
    PX4Twin,
)

#: ``step`` adım süresi (sn); (0, 0.5] aralığında tipik 100 Hz değeri.
DT: float = 0.02

ELEVATOR: str = "fcs/elevator-cmd-norm"
AILERON: str = "fcs/aileron-cmd-norm"
RUDDER: str = "fcs/rudder-cmd-norm"
THROTTLE: str = "fcs/throttle-cmd-norm"
STEER: str = "fcs/steer-cmd-norm"
SPEEDBRAKE: str = "fcs/speedbrake-cmd-norm"

#: Faz 2 seyir taban durumu: hedef irtifa/hızda, düz-güney, burun 0.02 rad.
def _cruise_state(**overrides: float) -> dict[str, float]:
    """Seyir fazındaki temiz durum sözlüğü üretir (STATE_KEYS kapsamı)."""
    state: dict[str, float] = {
        "t": 5.0,
        "alt": 22000.0,
        "agl": 20000.0,
        "vt": 506.0,
        "vc": 480.0,
        "hdot": 0.0,
        "phi": 0.0,
        "theta": 0.02,
        "psi": 0.3,
        "phase": 2.0,
    }
    state.update(overrides)
    return state


def _ground_state(**overrides: float) -> dict[str, float]:
    """İNIS yerde yuvarlanma durumu: agl 0, t > 1, vc 100 kt."""
    state = _cruise_state(
        agl=0.0, t=10.0, phase=5.0, vt=168.8, vc=168.8, theta=0.0
    )
    state.update(overrides)
    return state


def _twin(gains: dict[str, float] | None = None) -> PX4Twin:
    """Varsayılan kazançlarla (istersen override'lu) test ikizi kurar."""
    definition: dict[str, object] = {
        "name": "qa-aday",
        "generation": 0,
        "family": "pid",
        "source": "twin",
    }
    if gains is not None:
        definition["gains"] = gains
    return PX4Twin.from_definition(definition)  # type: ignore[arg-type]


def _series(twin: PX4Twin, states: list[dict[str, float]]) -> list[dict[str, float]]:
    """Her durum için ``step`` çalıştırır; döndürülen sözlükleri KOPYALAR.

    Kopya zorunludur: ``step`` dönüşü ile dahili ``_last_cmds`` aynı nesnedir
    ve ``reset()`` bu sözlüğü ``clear()`` ile muteler (A5'e raporlanan
    gözlem); kopya olmadan son adımın çıktısı reset sonrası boşalır.
    """
    return [dict(twin.step(state, DT)) for state in states]


# ---------------------------------------------------------------- sözleşme


def test_state_keys_contract_matches_runner_call_dictionary() -> None:
    """``STATE_KEYS`` A4'ün 100 Hz çağrı sözlüğüyle birebir olmalı."""
    assert STATE_KEYS == ("t", "alt", "agl", "vt", "vc", "hdot", "phi", "theta", "psi", "phase")
    # Bilinmeyen anahtarlar (p/q/r/nz ...) yoksayılır; step yaşamaya devam eder.
    fat_state = {**_cruise_state(), "p": 0.0, "q": 0.0, "r": 0.0, "nz": 1.0}
    output = _twin().step(fat_state, DT)
    assert set(output) == set(COMMAND_CHANNELS)


def test_step_output_is_exactly_six_drivable_channels_in_band() -> None:
    """Çıktı tam 6 sürülebilir kanal; değerler [-1,1] (throttle/sb [0,1])."""
    assert COMMAND_CHANNELS == tuple(
        channel.name for channel in F16_CHANNEL_MAP if channel.drivable
    )
    assert len(COMMAND_CHANNELS) == 6

    output = _twin().step(_cruise_state(), DT)

    assert set(output) == set(COMMAND_CHANNELS)
    for channel, value in output.items():
        assert math.isfinite(value), f"{channel} sonlu değil"
        assert -1.0 <= value <= 1.0, f"{channel} bant dışı: {value}"
    assert 0.0 <= output[THROTTLE] <= 1.0
    assert 0.0 <= output[SPEEDBRAKE] <= 1.0


# ----------------------------------------------------------------- polarite


def test_positive_pitch_rate_commands_nose_down_elevator() -> None:
    """Polarite: q > 0 (burun yükseliyor) → elevator POZİTİF (burun aşağı).

    theta her adımda +0.002 rad artar (dt=0.02 → q ≈ +0.1 rad/s); ikiz
    yükselişi baskılamak için burun aşağı yönünde (pozitif) komut üretmeli.
    Ters sekans (theta azalır) simetrik olarak negatif komut üretmelidir.
    """
    rising = _twin()
    up_states = [_cruise_state(theta=0.02 + 0.002 * (i + 1)) for i in range(30)]
    up_outputs = _series(rising, up_states)

    assert up_outputs[-1][ELEVATOR] > 0.03, "pozitif q negatif komut getirmez"

    sinking = _twin()
    down_states = [_cruise_state(theta=0.02 - 0.002 * (i + 1)) for i in range(30)]
    down_outputs = _series(sinking, down_states)

    assert down_outputs[-1][ELEVATOR] < -0.02, "negatif q pozitif komut getirmez"


def test_elevator_saturates_at_half_limit_on_extreme_pitch_rate() -> None:
    """Aşırı burun yükselişinde elevator +0.5 kilidine çarpar (aşmaz)."""
    twin = _twin()
    states = [_cruise_state(theta=0.02 + 0.05 * (i + 1)) for i in range(15)]

    outputs = _series(twin, states)

    assert outputs[-1][ELEVATOR] == pytest.approx(0.5, abs=1e-9)
    assert all(output[ELEVATOR] <= 0.5 + 1e-12 for output in outputs)


def test_throttle_clamps_between_zero_and_military_power() -> None:
    """Hız hattı: büyük açık → 0.5 (askeri) tavanı; büyük fazla hız → 0.0."""
    slow = _twin()
    slow_outputs = _series(slow, [_cruise_state(vt=300.0, vc=300.0)] * 20)
    assert slow_outputs[-1][THROTTLE] == pytest.approx(0.5, abs=1e-9)
    assert all(0.0 <= output[THROTTLE] <= 0.5 for output in slow_outputs)

    fast = _twin()
    fast_outputs = _series(fast, [_cruise_state(vt=1200.0, vc=1200.0)] * 20)
    assert fast_outputs[-1][THROTTLE] == pytest.approx(0.0, abs=1e-9)
    assert all(output[THROTTLE] >= 0.0 for output in fast_outputs)


def test_ground_steering_clamps_and_rudder_stays_idle() -> None:
    """Yerde: burun tekeri ±0.7 kilidi; rudder hattı 0.0'da kalır."""
    twin = _twin()
    twin.set_targets(heading_rad=math.pi)  # max rota hatası → doyum
    outputs = _series(twin, [_ground_state()] * 10)

    assert outputs[-1][STEER] == pytest.approx(0.7, abs=1e-9)
    assert all(abs(output[STEER]) <= 0.7 for output in outputs)
    assert all(output[RUDDER] == 0.0 for output in outputs)


def test_air_steering_idle_and_rudder_engages_with_heading_error() -> None:
    """Havada: steer 0.0; rota hatasında rudder damperi devrede (|r| ≤ 0.25)."""
    twin = _twin()
    twin.set_targets(heading_rad=math.pi)
    outputs = _series(twin, [_cruise_state()] * 10)

    assert all(output[STEER] == 0.0 for output in outputs)
    assert outputs[-1][RUDDER] == pytest.approx(-0.15, abs=1e-6)
    assert all(abs(output[RUDDER]) <= 0.25 for output in outputs)


def test_speedbrake_deploys_on_rollout_only_after_airborne() -> None:
    """Rollout freni yalnız uçmuş ikizde: havadayken inmiş → yerde 1.0."""
    flown = _twin()
    flow = [_cruise_state()] * 3 + [_ground_state()] * 30
    flown_outputs = _series(flown, flow)
    assert flown_outputs[-1][SPEEDBRAKE] == pytest.approx(1.0, abs=1e-9)

    parked = _twin()
    parked_outputs = _series(parked, [_ground_state()] * 30)
    assert all(output[SPEEDBRAKE] == 0.0 for output in parked_outputs)


# -------------------------------------------------------------- reset/durum


def test_reset_restores_fresh_twin_behavior_bit_for_bit() -> None:
    """``reset()`` sonrası aynı sekans taze ikizin çıktısıyla birebir aynı."""
    veteran = _twin()
    sequence = [_cruise_state(theta=0.02 + 0.001 * i) for i in range(5)]
    sequence += [_ground_state(t=10.0 + i * DT) for i in range(30)]

    first_pass = _series(veteran, sequence)
    veteran.reset()
    second_pass = _series(veteran, sequence)
    fresh_pass = _series(_twin(), sequence)

    assert second_pass == fresh_pass, "reset sonrası taze ikizle birebir değil"
    assert first_pass == second_pass, "reset davranışta kayma bıraktı"
    assert second_pass[-1][SPEEDBRAKE] == pytest.approx(1.0, abs=1e-9)
    # Sözleşme alanlarına reset dokunmaz.
    assert veteran.name == "qa-aday" and veteran.gains == {}


def test_reset_clears_last_commands_view() -> None:
    """reset sonrası ``last_commands`` boş; yeni bölüm 0.0'dan başlar."""
    twin = _twin()
    twin.step(_cruise_state(), DT)
    assert twin.last_commands

    twin.reset()

    assert twin.last_commands == {}


# ------------------------------------------------------------ kazanç önceliği


def test_zero_rate_gain_suppresses_elevator_while_default_engages() -> None:
    """def gains > DEFAULT_GAINS: kp=0 override tüm zinciri susturur."""
    muted = _twin({"fw_pitch_rate_kp": 0.0})
    states = [_cruise_state(theta=0.02 + 0.002 * (i + 1)) for i in range(30)]
    muted_outputs = _series(muted, states)
    assert all(output[ELEVATOR] == 0.0 for output in muted_outputs)

    assert DEFAULT_GAINS["fw_pitch_rate_kp"] > 0.0, "varsayılan kazanç sıfır olamaz"
    alive = _twin()
    alive_outputs = _series(alive, states)
    assert alive_outputs[-1][ELEVATOR] > 0.03, "varsayılan kazanç komut üretmedi"


def test_non_finite_gain_fails_loudly_at_step_time() -> None:
    """NaN kazanç sözsüz NaN komut ÜRETMEZ: sonluluk ValueError ile patlar."""
    twin = _twin({"fw_pitch_rate_kp": float("nan")})

    with pytest.raises(ValueError, match="sonluluk"):
        twin.step(_cruise_state(), DT)


def test_gain_vocabulary_validated_at_construction() -> None:
    """Kazanç sözlüğü tür denetimi: sözlük/dizge anahtar/sayısal değer."""
    with pytest.raises(TypeError, match="sözlük olmalı"):
        PX4Twin.from_definition({"name": "x", "generation": 0, "family": "pid",
                                 "source": "twin", "gains": ["patates"]})  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="dizge"):
        _twin({1: 0.5})  # type: ignore[dict-item]
    with pytest.raises(TypeError, match="sayısal"):
        _twin({"fw_pitch_rate_kp": "büyük"})  # type: ignore[dict-item]
    with pytest.raises(TypeError, match="sayısal"):
        _twin({"fw_pitch_rate_kp": True})  # type: ignore[dict-item]


# ------------------------------------------------------------ adım korumaları


def test_step_rejects_non_finite_state_values() -> None:
    """NaN/inf durum değeri sessizce hesaba SOKULMAZ: ValueError."""
    with pytest.raises(ValueError, match="sonlu"):
        _twin().step(_cruise_state(alt=float("nan")), DT)
    with pytest.raises(ValueError, match="sonlu"):
        _twin().step(_cruise_state(theta=float("inf")), DT)


def test_step_rejects_missing_keys_and_non_dict_state() -> None:
    """Zorunlu anahtar eksik → ValueError; sözlük dışı state → TypeError."""
    broken = _cruise_state()
    del broken["psi"]
    with pytest.raises(ValueError, match="eksik"):
        _twin().step(broken, DT)
    with pytest.raises(TypeError, match="sözlük"):
        _twin().step(["patates"], DT)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="sözlük"):
        _twin().step(None, DT)  # type: ignore[arg-type]


def test_step_rejects_invalid_dt_values() -> None:
    """dt (0, 0.5] dışı/sonlu değil → ValueError; sayısal dışı → TypeError."""
    for bad_dt in (0.0, -0.01, 0.6, float("nan")):
        with pytest.raises(ValueError, match="aralığında"):
            _twin().step(_cruise_state(), bad_dt)
    with pytest.raises(TypeError, match="sayısal"):
        _twin().step(_cruise_state(), "0.02")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="sayısal"):
        _twin().step(_cruise_state(), True)  # type: ignore[arg-type]


def test_phase_input_clamped_to_mission_band() -> None:
    """Faz girdisi [0, 5] bandına sıkıştırılır: 99≡5, -3≡0 (birebir çıktı)."""
    assert _twin().step(_cruise_state(phase=99.0), DT) == _twin().step(
        _cruise_state(phase=5.0), DT
    )
    assert _twin().step(_cruise_state(phase=-3.0), DT) == _twin().step(
        _cruise_state(phase=0.0), DT
    )


# ------------------------------------------------------------- kurum sözleşmesi


def test_constructor_validates_schema_constraints() -> None:
    """Şema kısıtları kurulumda patlar: eksik alan, enum, min 0, boş ad."""
    with pytest.raises(ValueError, match="zorunlu alan eksik"):
        PX4Twin.from_definition({"name": "x", "generation": 0, "family": "pid"})
    with pytest.raises(ValueError, match="dağarcığında"):
        PX4Twin.from_definition(
            {"name": "x", "generation": 0, "family": "neural", "source": "twin"}
        )
    with pytest.raises(ValueError, match="minimum"):
        PX4Twin.from_definition(
            {"name": "x", "generation": -1, "family": "pid", "source": "twin"}
        )
    with pytest.raises(ValueError, match="boş olamaz"):
        PX4Twin.from_definition(
            {"name": "   ", "generation": 0, "family": "pid", "source": "twin"}
        )
    with pytest.raises(TypeError, match="sözlük olmalı"):
        PX4Twin.from_definition(["patates"])  # type: ignore[arg-type]


def test_definition_roundtrip_and_unknown_fields() -> None:
    """from→to gidiş-dönüş birebir; W10 bilinmeyen üst düzey alanlar KAYIPSIZ taşınır."""
    definition: dict[str, object] = {
        "name": "gen0-baseline",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
        "gains": {"fw_throttle_kp": 0.4, "steer_kp": 0.2},
        "structure": {"blocks": ["position_ctrl", "rate_ctrl"]},
    }
    twin = PX4Twin.from_definition(dict(definition))
    assert twin.to_definition() == definition

    # v1.1 şema alanları (gain_schedule/limits/fcs_blocks/architecture) ve
    # keyfi üst düzey alanlar _extra'da saklanır ve to_definition'da geri yazılır.
    extras: dict[str, object] = {
        "gain_schedule": {"phases": {"approach": {"kp": 1.1}}},
        "limits": {"bank_rad": 0.35},
        "fcs_blocks": ["tecs", "flare_servo_twin"],
        "architecture": {"type": "tecs"},
        "extra_field": 42,
    }
    augmented = {**definition, **extras}
    tolerated = PX4Twin.from_definition(augmented)
    roundtrip = tolerated.to_definition()
    assert roundtrip == augmented
    assert roundtrip["architecture"] == {"type": "tecs"}
    assert roundtrip["fcs_blocks"] == ["tecs", "flare_servo_twin"]
    # Derin kopya: dış sözlük mutasyonu ikizi/to_definition'ı etkilemez.
    extras["limits"]["bank_rad"] = 9.0  # type: ignore[index]
    expected = {
        **definition,
        "gain_schedule": {"phases": {"approach": {"kp": 1.1}}},
        "limits": {"bank_rad": 0.35},
        "fcs_blocks": ["tecs", "flare_servo_twin"],
        "architecture": {"type": "tecs"},
        "extra_field": 42,
    }
    assert tolerated.to_definition() == expected
    # reset() sözleşme alanlarına/extra'ya dokunmaz.
    tolerated.reset()
    assert tolerated.to_definition() == expected


# -------------------------------------------------- verification public API


def test_verification_public_api_exposes_runnable_summary() -> None:
    """Public API tek giriş noktası: argsiz çağrılabilir ``main``."""
    assert verification.__all__ == ["main"]
    assert callable(verification.main)
    assert not inspect.signature(verification.main).parameters


def test_verification_default_def_uses_single_source_contract() -> None:
    """Gen-0 sözleşme tanımı tek kaynaktan (``DEFAULT_AUTOPILOT_DEF``/``DEFAULT_GAINS``) okunur."""
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    default = verification._default_def()
    assert default == DEFAULT_AUTOPILOT_DEF
    assert default["gains"] == DEFAULT_GAINS
    # Derin kopya: çağıranın mutasyonu tek kaynağı değiştirmez.
    default["gains"]["fw_throttle_kp"] = -999.0
    assert verification._default_def()["gains"] == DEFAULT_GAINS
    assert verification._default_def() == DEFAULT_AUTOPILOT_DEF


def test_verification_main_report_is_green(capsys: pytest.CaptureFixture[str]) -> None:
    """Sentetik bitki doğrulaması uçtan uca yeşil kapanmalı (rc=0).

    Ölçüm: ~0.65 sn (29 vaka); bütçeye uygun olduğundan birebir çağrılır.
    """
    assert verification.main() == 0

    out = capsys.readouterr().out
    assert "failures=0" in out
    assert "PASS" in out
