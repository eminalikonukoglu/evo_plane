"""W9-B4 kontrol tarafı testleri: yaklaşma-hız yasası (VC law) + gürültü süzgeci.

``px4_twin/controller.py``'nin iki W9 değişikliğini pinler:

* **VC law yeniden tasarımı (TECS-benzeri hız/irtifa ayrımı):**
  - ``_VC_LAW_ENABLED`` varsayılanı ``True``;
  - faz 4 (YAKLAŞMA) ve 5 (İNİŞ)'te, override yokken gaz PI'ı ve speedbrake
    kıskacı rampalı ``_approach_speed_ref``'i izler (``fw_approach_speed_kt``
    kazancı, 5 kt/sn rampa, [90, 200] kt kıskacı, 140 kt alt güvenlik tabanı);
  - faz ≤3 ve ``set_targets(speed_fps=...)`` override'ı eski davranışla
    BAYT-BAYT aynıdır (``_VC_LAW_ENABLED=False`` ile birebir çıktı);
  - pitch yasası hız geri beslemesi taşımaz: kapı-altı burun-aşağı glide
    terimi ve kapı-üstü bleed kaldırıldı; eski kapının (150 ft) altında fazla
    hız pitch setpoint'ini taban davranıştan farklı burun-aşağı bastırmaz.
* **Gürültü-farkındalıklı rate süzgeci** (``sensor_noise`` G sıçramaları):
  - temiz uçuşta jitter tanılayıcı eşik altında kalır → ön-süzgeç kapalı,
    çıktı eski yolla (``_RATE_NOISE_TAU=0``) BİREBİR aynı;
  - theta'ya σ=0.01 rad beyaz gürültü enjekte edilince q tahmini ve
    elevator salınımı eski davranışa göre belirgin küçük; gerçek sabit
    pitch-rate manevrası süzgeç altında yine izlenir;
  - ``reset()`` gürültü süzgeci belleğini de temizler (taze ikizle birebir).
"""

from __future__ import annotations

import inspect
import math
import random

import pytest

from px4_twin import controller
from px4_twin.controller import (
    _NOISE_D2_FULL,
    _NOISE_D2_MIN,
    _VC_REF_MAX_KT,
    _VC_REF_MIN_KT,
    _VC_REF_SLEW_KTPS,
    _VC_SPEED_FLOOR_KT,
    DEFAULT_GAINS,
    KT2FPS,
    PX4Twin,
)

DT: float = 0.02
ELEVATOR: str = "fcs/elevator-cmd-norm"
THROTTLE: str = "fcs/throttle-cmd-norm"
SPEEDBRAKE: str = "fcs/speedbrake-cmd-norm"


def _twin(gains: dict[str, float] | None = None) -> PX4Twin:
    """Test ikizi kurar (varsayılan kazançlar ya da verilen override'lar)."""
    definition: dict[str, object] = {
        "name": "w9-control-test",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
    }
    if gains is not None:
        definition["gains"] = gains
    return PX4Twin.from_definition(definition)  # type: ignore[arg-type]


def _air_state(**overrides: float) -> dict[str, float]:
    """Yaklaşma/iniş fazı için temiz durum sözlüğü (zorunlu STATE_KEYS)."""
    state: dict[str, float] = {
        "t": 100.0,
        "alt": 1500.0,
        "agl": 1000.0,
        "vt": 150.0 * KT2FPS,
        "vc": 150.0 * KT2FPS,
        "hdot": 0.0,
        "phi": 0.0,
        "theta": 0.0,
        "psi": 0.0,
        "phase": 4.0,
    }
    state.update(overrides)
    return state


def _steps(
    twin: PX4Twin, state: dict[str, float], count: int, dt: float = DT
) -> list[dict[str, float]]:
    """Durumu sabit tutarak ``count`` adım koşar (t her adım dt ilerler)."""
    base_t = float(state["t"])
    outputs: list[dict[str, float]] = []
    for index in range(count):
        outputs.append(dict(twin.step({**state, "t": base_t + index * dt}, dt)))
    return outputs


def _pstdev(values: list[float]) -> float:
    """Örneklem standart sapması (stdlib; numpy'siz)."""
    mean = sum(values) / len(values)
    return math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))


# ---------------------------------------------------------- (d) varsayılanlar


def test_vc_law_enabled_by_default_with_expected_constants() -> None:
    """``_VC_LAW_ENABLED`` varsayılanı True; sabitler W9-B4 tasarımıyla uyumlu."""
    assert _VC_SPEED_FLOOR_KT >= 130.0  # GA düşük-hız eşiğinin üstünde
    assert controller._VC_LAW_ENABLED is True
    assert _VC_REF_SLEW_KTPS == 5.0
    assert (_VC_REF_MIN_KT, _VC_REF_MAX_KT) == (90.0, 200.0)
    assert DEFAULT_GAINS["fw_approach_speed_kt"] == 150.0


# ------------------------------------------------ (a) VC law gaz hedefi uyumu


@pytest.mark.parametrize(
    ("phase", "alt", "expected_throttle", "old_throttle"),
    [
        (4.0, 1500.0, 0.08, 0.5),  # faz 4 tabanı 0.08; eski 180 kt hedefi PI'yı doyurur
        (5.0, 500.0, 0.20, 0.0),  # faz 5 tabanı 0.20 (vc<=150 kt); eski 140 kt hedefi gazı keser
    ],
)
def test_phase4_phase5_gas_target_follows_vc_ref(
    phase: float,
    alt: float,
    expected_throttle: float,
    old_throttle: float,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Faz 4/5'te gaz PI'ı eski faz hedefini değil rampalı referansı izler."""
    gains = {"fw_throttle_kp": 0.4}
    state = _air_state(
        phase=phase, alt=alt, agl=500.0, vc=150.0 * KT2FPS, vt=150.0 * KT2FPS
    )

    twin = _twin(gains)
    outputs = _steps(twin, state, 20)
    assert twin.approach_speed_ref_kt == pytest.approx(150.0, abs=1e-9)
    assert outputs[-1][THROTTLE] == pytest.approx(expected_throttle, abs=1e-9)

    # Aynı durumda eski faz hedefi (180/140 kt) farklı gaz komutu üretir:
    # yeni yasa gerçekten etkilidir (bayrak kapatılınca eski davranış döner).
    old = _twin(gains)
    with monkeypatch.context() as mp:
        mp.setattr(controller, "_VC_LAW_ENABLED", False)
        old_outputs = _steps(old, state, 20)
    assert old.approach_speed_ref_kt is None
    assert old_outputs[-1][THROTTLE] == pytest.approx(old_throttle, abs=1e-9)
    assert outputs[-1][THROTTLE] != pytest.approx(old_outputs[-1][THROTTLE], abs=1e-6)


def test_approach_speed_gain_changes_gas_target() -> None:
    """``fw_approach_speed_kt`` kazancı değişince gaz hedefi de değişir."""
    gains = {"fw_throttle_kp": 0.4}
    state_150 = _air_state(vc=150.0 * KT2FPS, vt=150.0 * KT2FPS)
    state_170 = _air_state(vc=170.0 * KT2FPS, vt=170.0 * KT2FPS)

    twin_150 = _twin({**gains, "fw_approach_speed_kt": 150.0})
    out_150 = _steps(twin_150, state_150, 20)
    twin_170 = _twin({**gains, "fw_approach_speed_kt": 170.0})
    out_170 = _steps(twin_170, state_170, 20)
    assert twin_150.approach_speed_ref_kt == pytest.approx(150.0, abs=1e-9)
    assert twin_170.approach_speed_ref_kt == pytest.approx(170.0, abs=1e-9)
    # vt = hedef → PI hatası 0, gaz tabanı 0.08 (iki kazançta da kendi hedefinde).
    assert out_150[-1][THROTTLE] == pytest.approx(0.08, abs=1e-9)
    assert out_170[-1][THROTTLE] == pytest.approx(0.08, abs=1e-9)

    # Aynı 170 kt durumda hedef 150 kt kalırsa PI negatiftir → gaz 0'a iner.
    twin_150_at_170 = _twin({**gains, "fw_approach_speed_kt": 150.0})
    out_slow = _steps(twin_150_at_170, state_170, 20)
    assert out_slow[-1][THROTTLE] == pytest.approx(0.0, abs=1e-9)
    # Aynı 150 kt durumda hedef 170 kt olursa PI pozitiftir → askeri güce doyar.
    twin_170_at_150 = _twin({**gains, "fw_approach_speed_kt": 170.0})
    out_fast = _steps(twin_170_at_150, state_150, 20)
    assert out_fast[-1][THROTTLE] == pytest.approx(0.5, abs=1e-9)


def test_approach_speed_ref_ramps_at_5kt_per_second_from_measured_speed() -> None:
    """Referans faz 4 girişinde ölçülen hızdan başlar, 5 kt/sn rampalıdır."""
    dt = 0.05
    state = _air_state(
        phase=4.0, alt=5000.0, agl=4000.0, vc=250.0 * KT2FPS, vt=300.0
    )
    twin = _twin()  # varsayılan kazanç 150 kt
    refs: list[float] = []
    for index in range(401):  # 20+ sn: 250 → 150 kt tam rampa ve tabanda kalma
        twin.step({**state, "t": 100.0 + index * dt}, dt)
        ref = twin.approach_speed_ref_kt
        assert ref is not None
        refs.append(ref)
    # İlk çağrıda bellek ölçülen hızdan başlar ve aynı çağrıda bir rampa adımı atar.
    assert refs[0] == pytest.approx(250.0 - 5.0 * dt, abs=1e-9)
    drops = [refs[i] - refs[i + 1] for i in range(len(refs) - 1)]
    assert all(-1e-9 <= drop <= 5.0 * dt + 1e-9 for drop in drops)
    assert max(drops) == pytest.approx(5.0 * dt, rel=1e-6)
    assert refs[-1] == pytest.approx(150.0, abs=1e-6)

    # Yukarı yönlü rampa da 5 kt/sn: yavaş ölçümden hedefe çıkar.
    rising = _twin()
    low = _air_state(phase=4.0, alt=5000.0, agl=4000.0, vc=100.0 * KT2FPS, vt=150.0)
    rising.step(low, dt)
    assert rising.approach_speed_ref_kt == pytest.approx(100.0 + 5.0 * dt, abs=1e-9)
    rising.step({**low, "t": 100.0 + dt}, dt)
    assert rising.approach_speed_ref_kt == pytest.approx(100.0 + 10.0 * dt, abs=1e-9)


def test_approach_speed_ref_clamps_gain_to_90_200_kt() -> None:
    """Kazanç uçlarda olsa da referans [90, 200] kt kıskacında kalır.

    W12 S2: alt uçta 140 kt güvenlik tabanı devreye girer (kazanç 10 →
    hedef 140; eski W10 pini 90 kt fiziksel kıskacına iniyordu). Yükselen
    rampa 80 → 140 kt: 161 adım (8,05 sn) → 120,25 kt; 241 adımda (12,05 sn)
    140 kt tabanına oturur.
    """
    dt = 0.05
    high = _twin({"fw_approach_speed_kt": 500.0})
    st_high = _air_state(phase=4.0, alt=5000.0, agl=4000.0, vc=220.0 * KT2FPS, vt=300.0)
    for index in range(41):  # 2 sn: 220 → 209.75 kt (henüz kıskaca değmedi)
        high.step({**st_high, "t": 100.0 + index * dt}, dt)
    assert high.approach_speed_ref_kt == pytest.approx(220.0 - 5.0 * dt * 41, abs=1e-6)
    for index in range(41, 161):  # 8 sn: 200 kt tavanına iner ve orada kalır
        high.step({**st_high, "t": 100.0 + index * dt}, dt)
    assert high.approach_speed_ref_kt == pytest.approx(200.0, abs=1e-9)

    low = _twin({"fw_approach_speed_kt": 10.0})
    assert low._approach_target_kt(4) == pytest.approx(140.0)  # taban 90 değil 140
    st_low = _air_state(phase=4.0, alt=5000.0, agl=4000.0, vc=80.0 * KT2FPS, vt=120.0)
    for index in range(161):  # 8,05 sn: 80 → 120,25 kt (rampa 5 kt/sn)
        low.step({**st_low, "t": 100.0 + index * dt}, dt)
    assert low.approach_speed_ref_kt == pytest.approx(120.25, abs=1e-6)
    for index in range(161, 241):  # 12,05 sn: 140 kt tabanına oturur
        low.step({**st_low, "t": 100.0 + index * dt}, dt)
    assert low.approach_speed_ref_kt == pytest.approx(140.0, abs=1e-9)


def test_approach_speed_floor_protects_gas_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """Alt güvenlik tabanı (140 kt) gaz hedefini GA düşük-hız eşiğinin üstünde tutar.

    W12 S2: kazanç 120 olsa da hedef 140 kt tabanıdır; rampa 120 → 140
    5 kt/sn: 20 adımda (0,4 sn) 122 kt. Gaz hedefi max(vc_ref, 140) = 140 kt
    → vt=140'ta PI hatası 0, gaz tabanı 0.08 (değişmedi).
    """
    gains = {"fw_throttle_kp": 0.4}
    state = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=120.0 * KT2FPS, vt=140.0 * KT2FPS
    )
    twin = _twin({**gains, "fw_approach_speed_kt": 120.0})
    out = _steps(twin, state, 20)
    assert twin._approach_target_kt(4) == pytest.approx(140.0)
    assert twin.approach_speed_ref_kt == pytest.approx(122.0, abs=1e-6)
    # Gaz hedefi max(vc_ref, 140) = 140 kt → vt=140'te PI hatası 0, gaz tabanı 0.08.
    assert out[-1][THROTTLE] == pytest.approx(0.08, abs=1e-9)

    with monkeypatch.context() as mp:
        mp.setattr(controller, "_VC_SPEED_FLOOR_KT", 100.0)
        twin2 = _twin({**gains, "fw_approach_speed_kt": 120.0})
        out2 = _steps(twin2, state, 20)
        # Taban düşürülünce hedef 120 kt olur (monkeypatch bağlamı içinde).
        assert twin2._approach_target_kt(4) == pytest.approx(120.0)
    # vt=140 → PI negatif → gaz 0.
    assert out2[-1][THROTTLE] == pytest.approx(0.0, abs=1e-9)


def test_phase3_and_speed_override_are_byte_identical_to_flag_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Faz ≤3 ve açık ``speed_fps`` override'ı VC yasasından bayt-bayt etkilenmez."""
    gains = dict(DEFAULT_GAINS)
    phase3 = _air_state(
        phase=3.0, alt=8000.0, agl=8000.0, vc=260.0 * KT2FPS, vt=380.0
    )
    phase4_override = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=200.0 * KT2FPS, vt=300.0
    )

    def run(
        flag: bool, state: dict[str, float], override_speed: float | None
    ) -> tuple[list[dict[str, float]], PX4Twin]:
        twin = _twin(gains)
        if override_speed is not None:
            twin.set_targets(speed_fps=override_speed)
        with monkeypatch.context() as mp:
            mp.setattr(controller, "_VC_LAW_ENABLED", flag)
            outputs = _steps(twin, state, 30)
        return outputs, twin

    on_p3, twin_p3 = run(True, phase3, None)
    off_p3, _ = run(False, phase3, None)
    assert on_p3 == off_p3
    assert twin_p3.approach_speed_ref_kt is None
    assert twin_p3._vc_ref is None

    on_override, twin_ov = run(True, phase4_override, 220.0)
    off_override, _ = run(False, phase4_override, 220.0)
    assert on_override == off_override
    assert twin_ov.approach_speed_ref_kt is None
    assert twin_ov._vc_ref is None


def test_speedbrake_threshold_follows_approach_speed_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Speedbrake kıskacı faz 4'te yeni yaklaşma hızı hedefini izler (eski 180 kt değil).

    Kıskaç, kazancın kıskanmış/tabanlı durağan hedefini (+15 kt eşik) kullanır:
    faz-4 girişinde rampalı ``vc_ref`` ölçülen hıza eşit olduğundan freni
    geri çekmez (W9-B4 ölçümü: rampalı referansla 5 W7 senaryosu bozuluyordu).
    """
    gains = {"fw_throttle_kp": 0.4}
    dt = 0.05
    state = _air_state(phase=4.0, alt=1500.0, agl=1000.0, vc=190.0 * KT2FPS, vt=260.0)
    twin = _twin(gains)
    out: dict[str, float] = {}
    for index in range(120):  # 6 sn: rampalı referans 190 → 160 kt
        out = twin.step({**state, "t": 100.0 + index * dt}, dt)
    assert twin.approach_speed_ref_kt == pytest.approx(190.0 - 5.0 * dt * 120, abs=1e-6)
    # Hedef 150 kt → eşik 165 kt; vc 190 → aşım 25 kt → deploy kıskaca oturur.
    assert out[SPEEDBRAKE] == pytest.approx(1.0, abs=1e-9)

    # Fren ilk adımda devreye girer (rampalı referansın 2-3 sn gecikmesi yok):
    # hedef komut 1.0, slew 2/sn × 0.05 sn = 0.1.
    early = _twin(gains)
    early_out = early.step(state, dt)
    assert early.approach_speed_ref_kt == pytest.approx(190.0 - 5.0 * dt, abs=1e-9)
    assert early_out[SPEEDBRAKE] == pytest.approx(0.1, abs=1e-9)

    old = _twin(gains)
    with monkeypatch.context() as mp:
        mp.setattr(controller, "_VC_LAW_ENABLED", False)
        out_old: dict[str, float] = {}
        for index in range(120):
            out_old = old.step({**state, "t": 100.0 + index * dt}, dt)
    # Eski faz-4 hedefi 180 kt → eşik 195 kt; vc 190 → deploy yok.
    assert out_old[SPEEDBRAKE] == pytest.approx(0.0, abs=1e-9)


# --------------------------------------- (b) kapı-altı pitch-down / bleed yok


def test_pitch_law_has_no_speed_feedback_and_old_terms_removed() -> None:
    """Eski bleed/glide sabitleri kaldırıldı; pitch setpoint hız girdisi almaz."""
    assert not hasattr(controller, "_VC_GLIDE_KP")
    assert not hasattr(controller, "_VC_GLIDE_MAX_RAD")
    assert not hasattr(controller, "_VC_BLEED_KP")
    assert not hasattr(controller, "_VC_BLEED_MAX_RAD")
    assert not hasattr(controller, "_VC_BLEED_FLOOR_AGL_FT")
    twin = _twin()
    parameters = inspect.signature(twin._pitch_setpoint).parameters
    assert "speed_ref" not in parameters


def test_below_old_gate_excess_speed_does_not_push_pitch_down() -> None:
    """Eski kapının (150 ft) altında fazla hız pitch setpoint'ini değiştirmez.

    Taban yasa saf irtifa/hdot: faz 4'te alt hedefte (1500 ft) setpoint 0.0;
    faz 5'te 80 ft'te −0.00045·80 = −0.036 rad. Eski kapı-altı glide terimi
    fazla hızda buna −0.04 rad'a kadar burun-aşağı ekliyordu.
    """
    twin = _twin()
    for phase, alt, agl, expected in (
        (4, 1500.0, 80.0, 0.0),
        (5, 80.0, 80.0, -DEFAULT_GAINS["fw_pitch_alt_kp"] * 80.0),
    ):
        for vc_kt in (170.0, 250.0, 380.0):
            value = twin._pitch_setpoint(
                phase, alt=alt, agl=agl, vc=vc_kt * KT2FPS, hdot=0.0, on_ground=False
            )
            assert value == pytest.approx(expected, abs=1e-12), (
                f"faz {phase}, vc {vc_kt} kt: pitch setpoint hızdan etkilenmemeli"
            )


def test_first_step_elevator_independent_of_excess_speed_below_gate() -> None:
    """Kapı altında (agl=100 ft) fazla hız elevator komutunu burun-aşağı sürüklemez."""
    gains = {"fw_throttle_kp": 0.4}
    outputs: list[dict[str, float]] = []
    for vc_kt in (170.0, 300.0):
        twin = _twin(gains)
        state = _air_state(
            phase=5.0,
            alt=100.0,
            agl=100.0,
            vc=vc_kt * KT2FPS,
            vt=vc_kt * KT2FPS,
            hdot=0.0,
        )
        outputs.append(dict(twin.step(state, DT)))
    assert outputs[0][ELEVATOR] == outputs[1][ELEVATOR]
    assert outputs[0][ELEVATOR] > 0.05  # taban yasanın burun-yukarı komutu korunur


# ------------------------------------------ (c) gürültü-farkındalıklı süzgeç


def test_noise_filter_suppresses_theta_noise_in_rate_and_elevator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """σ=0.01 rad theta gürültüsünde q tahmini ve elevator salınımı küçülür."""
    seed = 1234
    sigma = 0.01
    dt = 1.0 / 120.0
    steps = 700
    burn = 120

    def run() -> tuple[list[float], list[float]]:
        rng = random.Random(seed)
        twin = _twin({"fw_throttle_kp": 0.4})
        qs: list[float] = []
        elevs: list[float] = []
        for index in range(steps):
            state = _air_state(
                t=100.0 + index * dt,
                alt=22000.0,
                agl=20000.0,
                vt=506.0,
                vc=480.0,
                hdot=0.0,
                phi=0.0,
                theta=0.02 + rng.gauss(0.0, sigma),
                psi=0.3,
                phase=2.0,
            )
            out = twin.step(state, dt)
            qs.append(twin._rate_est["q"])
            elevs.append(out[ELEVATOR])
        return qs, elevs

    with monkeypatch.context() as mp:
        mp.setattr(controller, "_RATE_NOISE_TAU", 0.0)  # eski davranış (filtresiz)
        old_q, old_elev = run()
    new_q, new_elev = run()

    assert _pstdev(new_q[burn:]) < 0.25 * _pstdev(old_q[burn:])
    assert _pstdev(new_elev[burn:]) < 0.5 * _pstdev(old_elev[burn:])
    old_p2p = max(old_elev[burn:]) - min(old_elev[burn:])
    new_p2p = max(new_elev[burn:]) - min(new_elev[burn:])
    assert new_p2p < 0.5 * old_p2p


def test_noise_filter_leaves_clean_flight_bit_identical(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Temiz uçuşta jitter eşiği altında kalır: süzgeç kapalı, çıktı eskiyle aynı."""
    dt = 1.0 / 120.0

    def run() -> tuple[list[dict[str, float]], list[float], float]:
        twin = _twin({"fw_throttle_kp": 0.4})
        outs: list[dict[str, float]] = []
        qs: list[float] = []
        max_ema = 0.0
        for index in range(480):
            tt = index * dt
            state = _air_state(
                t=100.0 + tt,
                alt=22000.0,
                agl=20000.0,
                vt=506.0,
                vc=480.0,
                hdot=0.0,
                phi=0.01 * math.sin(0.5 * tt),
                theta=0.02 + 0.08 * math.sin(0.8 * tt),  # q tepe ~0.064 rad/s
                psi=0.3 + 0.05 * math.sin(0.3 * tt),
                phase=2.0,
            )
            outs.append(dict(twin.step(state, dt)))
            qs.append(twin._rate_est["q"])
            max_ema = max(max_ema, twin._noise_ema.get("theta", 0.0))
        return outs, qs, max_ema

    with monkeypatch.context() as mp:
        mp.setattr(controller, "_RATE_NOISE_TAU", 0.0)  # eski davranış
        old_out, old_q, _ = run()
    new_out, new_q, max_ema = run()

    assert max_ema < _NOISE_D2_MIN  # tanılayıcı eşiğin altında kaldı
    assert controller._NOISE_D2_MIN < _NOISE_D2_FULL
    assert new_out == old_out
    assert new_q == old_q
    assert controller._RATE_NOISE_TAU > 0.0


def test_noise_filter_tracks_sustained_maneuver_under_noise() -> None:
    """Gürültü modunda gerçek sabit pitch-rate manevrası yine izlenir."""
    rng = random.Random(7)
    dt = 1.0 / 120.0
    q_true = 0.15
    theta_true = 0.0
    twin = _twin({"fw_throttle_kp": 0.4})
    q_est = 0.0
    for index in range(420):  # 3.5 sn (ön-süzgeç 0.35 sn + rate LPF 0.12 sn oturur)
        theta_true += q_true * dt
        state = _air_state(
            t=100.0 + index * dt,
            alt=22000.0,
            agl=20000.0,
            vt=506.0,
            vc=480.0,
            hdot=0.0,
            phi=0.0,
            theta=theta_true + rng.gauss(0.0, 0.01),
            psi=0.3,
            phase=2.0,
        )
        twin.step(state, dt)
        q_est = twin._rate_est["q"]
    assert twin._noise_ema["theta"] > _NOISE_D2_MIN  # gürültü modu aktifti
    assert q_est == pytest.approx(q_true, rel=0.12)


def test_reset_clears_noise_filter_state() -> None:
    """``reset()`` jitter/ön-süzgeç belleğini de temizler: taze ikizle birebir."""
    rng = random.Random(5)
    dt = 1.0 / 120.0
    states = [
        _air_state(
            t=100.0 + index * dt,
            alt=22000.0,
            agl=20000.0,
            vt=506.0,
            vc=480.0,
            theta=0.02 + rng.gauss(0.0, 0.01),
            phase=2.0,
        )
        for index in range(240)
    ]
    twin = _twin()
    first = [dict(twin.step(state, dt)) for state in states]
    assert twin._noise_ema["theta"] > _NOISE_D2_MIN  # gürültü modu aktifti
    twin.reset()
    second = [dict(twin.step(state, dt)) for state in states]
    fresh_twin = _twin()
    fresh = [dict(fresh_twin.step(state, dt)) for state in states]
    assert first == fresh
    assert second == fresh
