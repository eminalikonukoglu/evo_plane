"""W12.12: gürültülü tutum kanalları jiroskopla süzülür; temiz uçuş değişmez."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

from px4_twin.controller import PX4Twin
from runner_jsbsim import flight
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, run_flight
from scenarios.mission import gen_mission_scenarios

DT = 1.0 / 120.0


def _state(t: float, theta: float, **extra: float) -> dict[str, float]:
    return {
        "t": t, "alt": 3000.0, "agl": 3000.0, "vt": 420.0, "vc": 400.0, "hdot": 0.0,
        "phi": 0.0, "theta": theta, "psi": 0.0, "phase": 2.0, **extra,
    }


def _twin() -> PX4Twin:
    return PX4Twin.from_definition(DEFAULT_AUTOPILOT_DEF)


def _track(use_gyro: bool, sigma: float) -> tuple[float, float]:
    """Sinüs burun hareketinde (açı, hız) RMS tahmin hatası; son 4 sn."""
    rng = random.Random(7)
    twin = _twin()
    angle_err, rate_err, n = 0.0, 0.0, 0
    for i in range(1, int(8.0 / DT)):
        t = i * DT
        theta, rate = 0.1 * math.sin(2.5 * t), 0.25 * math.cos(2.5 * t)
        gyro = (
            {"gyro_p": 0.0, "gyro_q": rate + rng.gauss(0.0, 0.01), "gyro_r": 0.0}
            if use_gyro
            else {}
        )
        twin.step(_state(t, theta + rng.gauss(0.0, sigma), **gyro), DT)
        if t > 4.0:
            angle_err += (twin._att_filt["theta"] - theta) ** 2
            rate_err += (twin._rate_est["q"] - rate) ** 2
            n += 1
    return math.sqrt(angle_err / n), math.sqrt(rate_err / n)


def test_gyro_removes_lag_of_noisy_attitude() -> None:
    old_angle, old_rate = _track(use_gyro=False, sigma=0.01)
    new_angle, new_rate = _track(use_gyro=True, sigma=0.01)
    assert new_angle < 0.25 * old_angle
    assert new_rate < 0.6 * old_rate


def test_clean_channel_ignores_gyro() -> None:
    plain, gyro = _twin(), _twin()
    for i in range(1, 600):
        t = i * DT
        theta = 0.05 * math.sin(t)
        # Temiz açıda jiroskop değeri (burada bilerek yanlış) komutu etkilemez.
        a = plain.step(_state(t, theta), DT)
        b = gyro.step(_state(t, theta, gyro_p=1.0, gyro_q=-1.0, gyro_r=1.0), DT)
        assert a == b


@pytest.mark.parametrize("bad", [math.nan, math.inf, None, "0", True])
def test_invalid_gyro_falls_back_to_differences(bad: object) -> None:
    twin = _twin()
    state = _state(1.0, 0.0, gyro_p=0.0, gyro_r=0.0)
    assert twin._read_gyro(state, 0.0, 0.0) is None  # eksik anahtar
    state["gyro_q"] = bad  # type: ignore[assignment]
    assert twin._read_gyro(state, 0.0, 0.0) is None
    twin.step(state, DT)


def test_noisy_channel_with_invalid_gyro_equals_no_gyro() -> None:
    rng = random.Random(3)
    plain, broken = _twin(), _twin()
    for i in range(1, 600):
        t = i * DT
        theta = 0.1 * math.sin(2.5 * t) + rng.gauss(0.0, 0.01)
        gyro = {"gyro_p": 0.0, "gyro_q": math.nan, "gyro_r": 0.0}
        assert plain.step(_state(t, theta), DT) == broken.step(_state(t, theta, **gyro), DT)


def test_gyro_rates_are_euler_rates() -> None:
    twin = _twin()
    roll, pitch = 0.4, 0.2
    p, q, r = 0.03, 0.05, -0.02
    rates = twin._read_gyro({"gyro_p": p, "gyro_q": q, "gyro_r": r}, roll, pitch)
    assert rates is not None
    yaw = (q * math.sin(roll) + r * math.cos(roll)) / math.cos(pitch)
    assert rates["r"] == pytest.approx(yaw)
    assert rates["q"] == pytest.approx(q * math.cos(roll) - r * math.sin(roll))
    assert rates["p"] == pytest.approx(p + math.sin(pitch) * yaw)


def _noisy_scenario() -> dict[str, Any]:
    return next(
        s for s in gen_mission_scenarios(20, seed=7961)
        if s["failure"]["type"] == "sensor_noise"
    )


@pytest.mark.sim
def test_gyro_noise_does_not_shift_the_other_sensors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jiroskop okunmazsa, gürültüsünün çekilip çekilmemesi uçuşu değiştirmemeli."""
    monkeypatch.setattr(PX4Twin, "_read_gyro", lambda *_: None)
    drawn = run_flight(_noisy_scenario(), DEFAULT_AUTOPILOT_DEF, use_twin_commands=True)
    monkeypatch.setattr(flight, "NOISE_SCALE_GYRO_RPS", 0.0)
    silent = run_flight(_noisy_scenario(), DEFAULT_AUTOPILOT_DEF, use_twin_commands=True)
    keys = ("outcome", "max_g_land", "fuel_used_kg", "td_speed_error_kt")
    assert {k: drawn[k] for k in keys} == {k: silent[k] for k in keys}


@pytest.mark.sim
def test_noisy_flight_is_deterministic_and_lands() -> None:
    scenario = _noisy_scenario()
    first = run_flight(scenario, DEFAULT_AUTOPILOT_DEF, use_twin_commands=True)
    second = run_flight(scenario, DEFAULT_AUTOPILOT_DEF, use_twin_commands=True)
    keys = ("outcome", "max_g_land", "fuel_used_kg", "td_speed_error_kt")
    assert {k: first[k] for k in keys} == {k: second[k] for k in keys}
    assert first["outcome"] == "full_success"
