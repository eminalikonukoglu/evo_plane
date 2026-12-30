"""W10-CORE testleri: özet alanları, altyapı izolasyonu, profil bağlama,
hover/grace/flare, G-sınırlı go-around, DEFAULT_AUTOPILOT_DEF tutarlılığı,
kayıpsız tanım turu.

Jsbsim'siz birim testleri sahte FDM / saf sözlüklerle hızlıdır; yalnız
``test_profile_approach_speed_160_vs_180_and_cruise_450_vs_449_real_flight``
gerçek JSBSim koşumu ister (``sim``; jsbsim/aerosandbox yoksa atlanır).
W12 S2 (tek yaklaşma hızı kuralı) pinleri bu dosyada güncellendi; ayrıntılı
birim testleri ``test_w12_d1_autopilot.py`` içindedir.
"""

from __future__ import annotations

import copy
import importlib.util
import math
from pathlib import Path
from typing import Any

import pytest

from px4_twin.channel_map import F16_CHANNEL_MAP, validate_mapping
from px4_twin.controller import _SPD_TARGETS_KT, DEFAULT_GAINS, KT2FPS, PX4Twin
from runner_jsbsim import flight as flight_mod
from runner_jsbsim import runner as runner_mod
from runner_jsbsim.flight import (
    ALT_TARGETS,
    DEFAULT_AUTOPILOT_DEF,
    FLARE_ENGAGE_AGL_FT,
    FLARE_HDOT_FILTER_TAU_S,
    FLARE_HDOT_GAIN,
    FLARE_KP,
    FLARE_SINK_TARGET_FPS,
    GA_NZ_GAIN,
    GA_NZ_SOFT,
    GA_THETA_FAST_KT,
    GA_THETA_LOW_RAD,
    GA_THETA_RAD,
    GO_AROUND_DURATION_S,
    LANDING_GRACE_HDOT_FPS,
    LANDING_GRACE_MAX_AGL_FT,
    LANDING_GRACE_ROLLOUT_S,
    LANDING_GRACE_S,
    LEGACY_AUTOPILOT_DEF,
    MISSION_END_S,
    SPD_TARGETS,
    _BaselineAutopilot,
    _landing_grace_active,
    _scenario_phase_plan,
    run_flight,
)
from runner_jsbsim.runner import (
    CRASH_CAUSES,
    INFRA_RETRY_ATTEMPTS,
    Tier1Runner,
    _dropped_summary,
    summarize,
    worker_entry,
)
from scenarios.mission import FULL_MISSION, gen_mission_scenarios, phases_to_schema

FULL_SPD: tuple[float, ...] = tuple(phase.speed_kt for phase in FULL_MISSION)


class _RecordingFdm:
    """``set_property_value`` çağrılarını sözlükte tutan sahte FDM."""

    def __init__(self) -> None:
        self.props: dict[str, float] = {}

    def set_property_value(self, name: str, value: float) -> None:
        self.props[name] = value


def _twin(
    gains: dict[str, float] | None = None,
    phase_targets: tuple[tuple[float, ...], tuple[float, ...]] | None = None,
) -> PX4Twin:
    definition: dict[str, object] = {
        "name": "w10-test",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
    }
    if gains is not None:
        definition["gains"] = gains
    return PX4Twin.from_definition(definition, phase_targets=phase_targets)  # type: ignore[arg-type]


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


def _ap_state(**overrides: float) -> dict[str, float]:
    state: dict[str, float] = {
        "t": 700.0,
        "alt": 1000.0,
        "agl": 1000.0,
        "vt": 300.0,
        "vc": 200.0 * KT2FPS,
        "hdot": 0.0,
        "theta": 0.0,
        "phi": 0.0,
        "psi": 0.0,
        "p": 0.0,
        "q": 0.0,
        "r": 0.0,
        "cross": 0.0,
        "mass_frac": 0.5,
        "was_airborne": 1.0,
        "td_time": -1.0,
        "phase": 4.0,
        "failure_phase": 99.0,
        "failure_t": 1e9,
        "nz": 1.0,
    }
    state.update(overrides)
    return state


# --------------------------------------------------------------- 1) özet alanları


def test_summarize_w10_fields_are_additive_and_validated() -> None:
    scenario = {"scenario_id": "w10-000001"}
    summary = summarize(
        scenario,
        "failure",
        3.4,
        failure_reasons=["hard_landing"],
        max_g_land=3.2,
        max_g_flight=2.1,
        crash_cause=None,
        touchdown={"agl_ft": 5.6, "sink_ms": 1.1, "vc_kt": 180.0, "timestamp": 755.0},
    )
    assert summary["max_g"] == pytest.approx(3.4)
    assert summary["max_g_land"] == pytest.approx(3.2)
    assert summary["max_g_flight"] == pytest.approx(2.1)
    assert summary["crash_cause"] is None
    assert summary["infra_failure"] is False
    assert "infra_error" not in summary
    assert set(summary["touchdown"]) == {"agl_ft", "sink_ms", "vc_kt", "timestamp"}

    # Eski çağrı biçimi: max_g_flight = max_g; diğer ek alanlar nötr.
    legacy = summarize(scenario, "full_success", 2.5)
    assert legacy["max_g"] == pytest.approx(2.5)
    assert legacy["max_g_flight"] == pytest.approx(2.5)
    assert legacy["max_g_land"] is None
    assert legacy["crash_cause"] is None
    assert legacy["infra_failure"] is False

    crash = summarize(scenario, "failure", 1.0, failure_reasons=["crash"], crash_cause="solver")
    assert crash["crash_cause"] == "solver"

    # Ham uçuş max'ı (100 Hz) + 120 Hz iniş G'si ayrı verilse de özet max_g
    # ikisinin büyüğüdür (hard_landing tutarlılığı).
    hardened = summarize(
        scenario, "failure", 2.0, failure_reasons=["hard_landing"], max_g_land=3.3
    )
    assert hardened["max_g"] == pytest.approx(3.3)
    assert hardened["max_g_flight"] == pytest.approx(2.0)
    assert hardened["max_g_land"] == pytest.approx(3.3)
    assert set(CRASH_CAUSES) == {"sink>6", "roll>25", "nz>9", "early_touch", "solver"}
    with pytest.raises(ValueError, match="crash_cause"):
        summarize(scenario, "failure", 1.0, crash_cause="bilinmeyen")
    with pytest.raises(ValueError, match="max_g_land"):
        summarize(scenario, "failure", 1.0, max_g_land=-0.1)
    with pytest.raises(ValueError, match="max_g_flight"):
        summarize(scenario, "failure", 1.0, max_g_flight=-0.1)

    dropped = _dropped_summary(scenario, error="RuntimeError: cozucu")
    assert dropped["outcome"] == "failure"
    assert dropped["max_g"] == 0.0
    assert dropped["failure_reasons"] == []
    assert dropped["max_g_land"] is None
    assert dropped["max_g_flight"] == 0.0
    assert dropped["crash_cause"] is None
    assert dropped["infra_failure"] is True
    assert "RuntimeError: cozucu" in dropped["infra_error"]

    # Şema additionalProperties serbest: yeni alanlar şema doğrulamasını kırmaz.
    jsonschema = pytest.importorskip("jsonschema")
    schema_path = (
        Path(__file__).resolve().parents[1] / "contracts" / "schemas" / "flight_summary.schema.json"
    )
    schema = __import__("json").loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    assert list(validator.iter_errors(summary)) == []
    assert list(validator.iter_errors(dropped)) == []


# ------------------------------------------------- 2) altyapı düşmesi izolasyonu


def test_worker_entry_isolates_flight_exceptions_and_retries_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, int] = {}

    def fake_run_flight(scenario: dict[str, Any], autopilot_def: Any = None, **kwargs: Any) -> dict[str, Any]:
        sid = scenario["scenario_id"]
        calls[sid] = calls.get(sid, 0) + 1
        if sid == "bad":
            raise RuntimeError("cozucu patladi")
        if sid == "flaky" and calls[sid] == 1:
            raise ValueError("gecici hata")
        return {
            "outcome": "full_success",
            "max_g": 2.4,
            "max_g_flight": 2.4,
            "max_g_land": 1.8,
            "crash_cause": None,
            "reasons": [],
            "sink_rate_ms": 0.8,
            "tailstrike": False,
            "runway_deviation_m": 12.0,
            "recovery_time_s": 0.0,
            "touchdown": {"agl_ft": 5.6, "sink_ms": 0.8, "vc_kt": 180.0, "timestamp": 755.0},
        }

    monkeypatch.setattr(runner_mod, "require_jsbsim", lambda: None)
    monkeypatch.setattr(runner_mod, "run_flight", fake_run_flight)
    scenarios = [{"scenario_id": sid} for sid in ("bad", "flaky", "good")]
    assert INFRA_RETRY_ATTEMPTS == 2

    summaries = worker_entry(scenarios, "", {"name": "ap"})
    assert [s["scenario_id"] for s in summaries] == ["bad", "flaky", "good"]

    bad, flaky, good = summaries
    assert bad["outcome"] == "failure"
    assert bad["infra_failure"] is True
    assert bad["failure_reasons"] == []
    assert bad["max_g"] == 0.0
    assert bad["max_g_land"] is None
    assert bad["crash_cause"] is None
    assert "RuntimeError: cozucu patladi" in bad["infra_error"]

    assert flaky["outcome"] == "full_success" and flaky["infra_failure"] is False
    assert good["max_g_land"] == pytest.approx(1.8)
    assert good["max_g_flight"] == pytest.approx(2.4)
    assert good["crash_cause"] is None
    # Düşen uçuş bir kez yeniden denenir; sağlam uçuş tek çağrı.
    assert calls == {"bad": INFRA_RETRY_ATTEMPTS, "flaky": 2, "good": 1}

    # Tier1Runner(workers=1) izole sonucu (infra_failure=True) taşır.
    calls.clear()
    runner_summaries = Tier1Runner(workers=1).run(scenarios, "", {"name": "ap"})
    by_id = {s["scenario_id"]: s for s in runner_summaries}
    assert by_id["bad"]["infra_failure"] is True and by_id["bad"]["failure_reasons"] == []
    assert by_id["good"]["infra_failure"] is False


def test_tier1_runner_pool_failure_marks_infra_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FailingAsync:
        def get(self, timeout: float | None = None) -> Any:
            raise RuntimeError("isci cozuldu")

    class _FailingPool:
        def __init__(self) -> None:
            self.terminated = 0
            self.joined = 0

        def apply_async(self, func: Any, args: tuple[Any, ...] = ()) -> _FailingAsync:
            return _FailingAsync()

        def terminate(self) -> None:
            self.terminated += 1

        def join(self) -> None:
            self.joined += 1

    pool = _FailingPool()
    monkeypatch.setattr(runner_mod.multiprocessing, "Pool", lambda processes: pool)
    scenarios = [{"scenario_id": f"p{i}"} for i in range(6)]
    summaries = Tier1Runner(workers=2, batch_size=512, timeout_s=1.0).run(
        scenarios, "", {"name": "ap"}
    )
    assert [s["scenario_id"] for s in summaries] == [f"p{i}" for i in range(6)]
    assert all(s["outcome"] == "failure" and s["infra_failure"] is True for s in summaries)
    assert all(s["failure_reasons"] == [] and s["max_g"] == 0.0 for s in summaries)
    # W12.5: ilk tur + tek tek yeniden deneme turu; iki havuz da kapatılır.
    assert pool.terminated == 2 and pool.joined == 2


# ------------------------------------------------------- 3) profil bağlama (plan)


def test_scenario_phase_plan_parses_targets_schedule_and_defaults() -> None:
    base = {"scenario_id": "w10-1"}
    no_phases = _scenario_phase_plan(base)
    assert no_phases.alt_targets == ALT_TARGETS
    assert no_phases.spd_targets == SPD_TARGETS
    assert no_phases.phase_start == tuple(flight_mod.PHASE_START)
    assert no_phases.mission_end_s == pytest.approx(MISSION_END_S)
    assert no_phases.custom_targets is False and no_phases.custom_schedule is False

    canonical = _scenario_phase_plan({**base, "phases": phases_to_schema()})
    assert canonical.alt_targets == ALT_TARGETS
    assert canonical.spd_targets == FULL_SPD
    assert canonical.mission_end_s == pytest.approx(760.0)
    assert canonical.custom_targets is False and canonical.custom_schedule is False

    custom = copy.deepcopy(phases_to_schema())
    custom[4]["speed_kt"] = 160.0
    plan = _scenario_phase_plan({**base, "phases": custom})
    assert plan.custom_targets is True and plan.custom_schedule is False
    assert plan.spd_targets[4] == pytest.approx(160.0)
    assert plan.spd_targets[5] == pytest.approx(140.0)
    assert plan.alt_targets == ALT_TARGETS

    # Türkçe faz adları ve değişen süre kabul edilir (statik çizelge).
    turkish = [
        {
            "name": phase.name,
            "duration_s": phase.duration_s + (30.0 if index == 4 else 0.0),
            "altitude_ft": phase.altitude_ft,
            "speed_kt": phase.speed_kt,
        }
        for index, phase in enumerate(FULL_MISSION)
    ]
    shifted = _scenario_phase_plan({**base, "phases": turkish})
    assert shifted.custom_targets is False
    assert shifted.custom_schedule is True
    assert shifted.mission_end_s == pytest.approx(790.0)
    assert shifted.phase_start[5] == pytest.approx(730.0)

    # Bozuk/eski biçimler sessizce varsayılana düşer (uçuşu patlatmaz).
    for bad in (
        "phases",
        [{"name": "takeoff"}],
        [{**item, "name": "yanlis"} for item in phases_to_schema()],
        [{**item, "speed_kt": "hizli"} for item in phases_to_schema()],
        [{**item, "altitude_ft": float("nan")} for item in phases_to_schema()],
    ):
        fallback = _scenario_phase_plan({**base, "phases": bad})
        assert fallback.alt_targets == ALT_TARGETS
        assert fallback.spd_targets == SPD_TARGETS
        assert fallback.custom_targets is False and fallback.custom_schedule is False


def test_generated_scenario_with_evolved_profile_is_detected_as_custom() -> None:
    from dataclasses import replace

    evolved = tuple(
        replace(phase, speed_kt=160.0) if phase.name == "YAKLASMA" else phase
        for phase in FULL_MISSION
    )
    records = gen_mission_scenarios(3, seed=43, profile=evolved)
    plan = _scenario_phase_plan(records[0])
    assert plan.custom_targets is True
    assert plan.spd_targets[4] == pytest.approx(160.0)
    # Varsayılan profil (None) canonical phases yazar → fark yok.
    default_plan = _scenario_phase_plan(gen_mission_scenarios(1, seed=43)[0])
    assert default_plan.custom_targets is False


# ------------------------------------------- 3b) PX4Twin profil hedefleri


def test_twin_phase_targets_default_is_bit_identical_to_legacy() -> None:
    gains = {"fw_throttle_kp": 0.4}
    legacy = _twin(gains)
    explicit_default = _twin(gains, phase_targets=(ALT_TARGETS, FULL_SPD))
    states = [
        _air_state(phase=2.0, alt=22000.0, agl=20000.0, vc=450.0 * KT2FPS, vt=450.0 * KT2FPS),
        _air_state(phase=4.0, alt=1500.0, agl=1000.0, vc=185.0 * KT2FPS, vt=170.0 * KT2FPS),
        _air_state(phase=5.0, alt=70.0, agl=70.0, vc=170.0 * KT2FPS, vt=150.0 * KT2FPS),
    ]
    for index, state in enumerate(states):
        for step in range(40):
            st = {**state, "t": 100.0 + index * 10.0 + step * 0.02}
            assert legacy.step(st, 0.02) == explicit_default.step(st, 0.02)
            assert legacy.approach_speed_ref_kt == explicit_default.approach_speed_ref_kt


def test_twin_profile_approach_160_vs_180_changes_targets_and_commands() -> None:
    """W12 S2 tek kural: hedef = fw_approach_speed_kt + (profil faz-4 − 180).

    160 kt profili → 150 + (160−180) = 130 → 140 kt tabanı; 180 kt kanonik
    profil → 150 kt. Eski W10 dalı (profil hedefi doğrudan 160 kt) kaldırıldı.
    """
    gains = {"fw_throttle_kp": 0.4}
    spd_160 = list(FULL_SPD)
    spd_160[4] = 160.0
    spd_180 = list(FULL_SPD)
    spd_180[4] = 180.0  # canonical FULL_MISSION → fw_approach_speed_kt 150
    state = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=155.0 * KT2FPS, vt=155.0 * KT2FPS
    )
    outputs: dict[float, dict[str, float]] = {}
    twins: dict[float, PX4Twin] = {}
    for speed, spd in ((160.0, spd_160), (180.0, spd_180)):
        twin = _twin(gains, phase_targets=(ALT_TARGETS, tuple(spd)))
        out: dict[str, float] = {}
        for step in range(160):  # dt=0.05 → 8 s: 5 kt/sn rampa hedefe oturur
            out = twin.step({**state, "t": 100.0 + step * 0.05}, 0.05)
        outputs[speed] = out
        twins[speed] = twin
    # 160 kt profili: 130 kt hesaplanır ama 140 kt tabanı uygulanır; 180 kt → 150.
    assert twins[160.0]._approach_target_kt(4) == pytest.approx(140.0)
    assert twins[180.0]._approach_target_kt(4) == pytest.approx(150.0)
    assert twins[160.0].approach_speed_ref_kt == pytest.approx(140.0, abs=1e-6)
    assert twins[180.0].approach_speed_ref_kt == pytest.approx(150.0, abs=1e-6)
    # vt=155 her iki hedefin de üstünde → PI negatif, gaz 0.0 (eski 160→0.5 pini değil).
    assert outputs[160.0]["fcs/throttle-cmd-norm"] == pytest.approx(0.0, abs=1e-6)
    assert outputs[180.0]["fcs/throttle-cmd-norm"] == pytest.approx(0.0, abs=1e-6)

    # Speedbrake eşiği (hedef + 15 kt): 160 profilde 155 kt, 180'de 165 kt.
    # vc=172 kt: 160 profilde aşım 17 kt → doygun 1.0; 180'de aşım 7 kt → 0.7.
    sb_state = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=172.0 * KT2FPS, vt=172.0 * KT2FPS
    )
    sb_160 = _twin(gains, phase_targets=(ALT_TARGETS, tuple(spd_160)))
    sb_180 = _twin(gains, phase_targets=(ALT_TARGETS, tuple(spd_180)))
    out_160: dict[str, float] = {}
    out_180: dict[str, float] = {}
    for step in range(120):
        st = {**sb_state, "t": 100.0 + step * 0.02}
        out_160 = sb_160.step(st, 0.02)
        out_180 = sb_180.step(st, 0.02)
    assert out_160["fcs/speedbrake-cmd-norm"] == pytest.approx(1.0, abs=1e-6)
    assert out_180["fcs/speedbrake-cmd-norm"] == pytest.approx(0.7, abs=1e-6)
    # Faz 4/5 aynı yaklaşma hedefini paylaşır (W12 tek kural, faz-bağımsız).
    assert sb_160._approach_speed_target_fps(5) == pytest.approx(140.0 * KT2FPS)
    assert sb_180._approach_speed_target_fps(5) == pytest.approx(150.0 * KT2FPS)


def test_twin_profile_low_approach_speed_is_masked_by_140kt_floor() -> None:
    """W12 S2: 123 kt profili 150 + (123−180) = 93 → 140 kt tabanıyla 140 olur.

    Eski W10 pini (profil hedefi doğrudan 123 kt, taban uygulanmaz) artık
    geçersiz: taban her durumda uygulanır; daha düşük taban yalnız stall
    bilgisiyle açılır (``test_w12_d1_autopilot.py``).
    """
    spd = list(FULL_SPD)
    spd[4] = 123.0
    twin = _twin({"fw_throttle_kp": 0.4}, phase_targets=(ALT_TARGETS, tuple(spd)))
    assert twin._approach_target_kt(4) == pytest.approx(140.0)
    state = _air_state(
        phase=4.0, alt=1500.0, agl=1000.0, vc=123.0 * KT2FPS, vt=123.0 * KT2FPS
    )
    out: dict[str, float] = {}
    for step in range(10):
        out = twin.step({**state, "t": 100.0 + step * 0.02}, 0.02)
    # Rampa 123'ten 5 kt/sn × 0.02 × 10 = +1.0 kt → 124.0.
    assert twin.approach_speed_ref_kt == pytest.approx(124.0, abs=1e-6)
    # Hedef 140, vt=123 → PI hatası +17 kt → gaz doygun 0.5.
    assert out["fcs/throttle-cmd-norm"] == pytest.approx(0.5, abs=1e-6)


def test_twin_profile_altitude_and_throttle_base_use_profile() -> None:
    alt = list(ALT_TARGETS)
    alt[1] = 10000.0
    spd = list(FULL_SPD)
    spd[5] = 160.0
    twin = _twin(phase_targets=(tuple(alt), tuple(spd)))
    # Faz 1: hedef 10000 ft → alt=10000'de hata 0, pitch 0 (varsayılan 22000 → 0.26).
    custom = twin._pitch_setpoint(1, alt=10000.0, agl=10000.0, vc=200.0 * KT2FPS, hdot=0.0, on_ground=False)
    default = _twin()._pitch_setpoint(1, alt=10000.0, agl=10000.0, vc=200.0 * KT2FPS, hdot=0.0, on_ground=False)
    assert custom == pytest.approx(0.0, abs=1e-12)
    assert default == pytest.approx(0.26, abs=1e-12)
    # _throttle_base faz 5 eşiği profil INIS hızı + 10 = 170 kt: 165 kt → 0.20
    # (varsayılan 140 + 10 = 150 kt → 0.10).
    assert twin._throttle_base(5, 700.0, 500.0, 165.0 * KT2FPS, 500.0) == pytest.approx(0.20)
    assert _twin()._throttle_base(5, 700.0, 500.0, 165.0 * KT2FPS, 500.0) == pytest.approx(0.10)
    # Faz 2 seyir yakalama eşiği _phase_alt_ft[2]'den: alt hedefi 10000'de
    # alt=22000 → 0.30 (varsayılan 22000 hedefte alt_err 0 → yine 0.30);
    # alt=11000 → özel hedefte hata -1000 (0.30), varsayılanda +11000 (0.42).
    alt2 = list(ALT_TARGETS)
    alt2[2] = 10000.0
    assert _twin(phase_targets=(tuple(alt2), tuple(FULL_SPD)))._throttle_base(
        2, 300.0, 20000.0, 450.0 * KT2FPS, 11000.0
    ) == pytest.approx(0.30)
    assert _twin()._throttle_base(2, 300.0, 20000.0, 450.0 * KT2FPS, 11000.0) == pytest.approx(0.42)


def test_twin_set_phase_targets_validates_inputs() -> None:
    twin = _twin()
    with pytest.raises(ValueError, match="6 faz"):
        twin.set_phase_targets([1.0, 2.0], FULL_SPD)
    with pytest.raises(TypeError, match="sayısal"):
        twin.set_phase_targets([True] + list(ALT_TARGETS[1:]), FULL_SPD)
    with pytest.raises(TypeError, match="dizi"):
        twin.set_phase_targets("alti", FULL_SPD)
    with pytest.raises(ValueError, match="sonlu"):
        twin.set_phase_targets([float("nan")] + list(ALT_TARGETS[1:]), FULL_SPD)
    with pytest.raises(ValueError, match="dışında"):
        twin.set_phase_targets(list(ALT_TARGETS), [0.0] + list(FULL_SPD[1:]))
    with pytest.raises(ValueError, match="dışında"):
        twin.set_phase_targets([-1.0] + list(ALT_TARGETS[1:]), FULL_SPD)
    # None → varsayılanlara döner; reset() profil hedeflerini SİLMEZ.
    spd = list(FULL_SPD)
    spd[4] = 160.0
    twin.set_phase_targets(list(ALT_TARGETS), spd)
    twin.reset()
    # W12 S2: profil hedefi tek kuraldan geçer (160 → 130 → 140 kt tabanı).
    assert twin._phase_spd_kt[4] == pytest.approx(160.0)
    assert twin._approach_target_kt(4) == pytest.approx(140.0)
    twin.set_phase_targets(None, None)
    assert twin._phase_spd_kt == tuple(_SPD_TARGETS_KT)
    assert twin._approach_target_kt(4) == pytest.approx(150.0)


# --------------------------------------- 3c) taban otopilot profil hedefleri


def test_baseline_autopilot_profile_targets_change_actuators() -> None:
    spd_160 = list(SPD_TARGETS)
    spd_160[4] = 160.0
    state = _ap_state(phase=4.0, alt=1500.0, agl=1000.0, vc=185.0 * KT2FPS, vt=300.0)
    fdm_160 = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}, spd_targets=tuple(spd_160)).step(
        700.0, state, fdm_160
    )
    fdm_180 = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}).step(700.0, state, fdm_180)
    # Speedbrake eşiği: 160 + 15 = 175 kt (açık) vs 180 + 15 = 195 kt (kapalı).
    assert fdm_160.props["fcs/speedbrake-cmd-norm"] == pytest.approx(1.0)
    assert fdm_180.props["fcs/speedbrake-cmd-norm"] == pytest.approx(0.0)

    # Faz 5 gaz eşiği profil INIS hızı + 10: 160 → 170 kt; 165 kt'ta 0.20.
    spd_inis = list(SPD_TARGETS)
    spd_inis[5] = 160.0
    inis_state = _ap_state(phase=5.0, alt=500.0, agl=500.0, vc=165.0 * KT2FPS, hdot=-5.0)
    fdm_inis = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}, spd_targets=tuple(spd_inis)).step(
        700.0, inis_state, fdm_inis
    )
    fdm_default = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}).step(700.0, inis_state, fdm_default)
    assert fdm_inis.props["fcs/throttle-cmd-norm"] == pytest.approx(0.20)
    assert fdm_default.props["fcs/throttle-cmd-norm"] == pytest.approx(0.10)

    # Faz 2 irtifa hedefi profilden: 11000 ft'te alt hedefi 10000 → taban 0.30
    # (varsayılan 22000 hedefte alt_err>400 → yakalama desteği 0.42).
    alt_10k = list(ALT_TARGETS)
    alt_10k[2] = 10000.0
    cruise_state = _ap_state(
        phase=2.0, alt=11000.0, agl=11000.0, vc=450.0 * KT2FPS, vt=450.0 * KT2FPS
    )
    fdm_alt_custom = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}, alt_targets=tuple(alt_10k)).step(
        500.0, cruise_state, fdm_alt_custom
    )
    fdm_alt_default = _RecordingFdm()
    _BaselineAutopilot(0.0, {"type": "none"}).step(500.0, cruise_state, fdm_alt_default)
    assert fdm_alt_custom.props["fcs/throttle-cmd-norm"] == pytest.approx(0.30)
    assert fdm_alt_default.props["fcs/throttle-cmd-norm"] == pytest.approx(0.42)


def test_baseline_autopilot_canonical_targets_are_bit_identical_to_defaults() -> None:
    default_ap = _BaselineAutopilot(0.0, {"type": "none"})
    explicit_ap = _BaselineAutopilot(
        0.0,
        {"type": "none"},
        alt_targets=ALT_TARGETS,
        spd_targets=SPD_TARGETS,
        gains=dict(DEFAULT_AUTOPILOT_DEF["gains"]),
    )
    states = [
        _ap_state(phase=1.0, alt=900.0, agl=900.0, vc=220.0 * KT2FPS, vt=350.0),
        _ap_state(phase=2.0, alt=22000.0, agl=20000.0, vc=450.0 * KT2FPS, vt=470.0),
        _ap_state(phase=4.0, alt=1500.0, agl=1000.0, vc=210.0 * KT2FPS, vt=360.0, hdot=-10.0),
        _ap_state(
            phase=5.0, alt=30.0, agl=30.0, vc=180.0 * KT2FPS, vt=310.0, hdot=-12.0,
            theta=0.01, q=0.02,
        ),
        _ap_state(
            phase=5.0, alt=5.0, agl=5.0, vc=150.0 * KT2FPS, vt=260.0, hdot=-1.0,
            td_time=755.0, theta=0.05,
        ),
    ]
    for base in states:
        for step in range(12):
            state = {**base, "t": 500.0 + step * (1.0 / 120.0)}
            fdm_a = _RecordingFdm()
            fdm_b = _RecordingFdm()
            default_ap.step(state["t"], state, fdm_a)
            explicit_ap.step(state["t"], state, fdm_b)
            assert fdm_a.props == fdm_b.props
            assert default_ap._hdot_lpf == explicit_ap._hdot_lpf


# ------------------------------------------------- 4) hover / grace / flare


def test_landing_grace_accepts_hover_with_filtered_hdot_only() -> None:
    state = {"phase_idx": 5, "go_around": False, "touched": False, "crashed": False}
    hover = {"agl": 5.7, "hdot": 0.0}
    # Eski çağrı (hdot_lpf yok): katı hdot < 0 korunur (test_w9_fixes pini).
    assert _landing_grace_active(state, hover, MISSION_END_S) is False
    # W10: LPF'li hdot eşik altında → 5,7 ft hover'da grace açık kalır.
    # W12.1: eşik +1 → +2 ft/s (hafif balloon/flare yüzmesi grace'i kapatmaz;
    # süre sınırı 760+60 = 820 sn float'ı yine keser).
    assert LANDING_GRACE_HDOT_FPS == pytest.approx(2.0)
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=0.2) is True
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=-0.5) is True
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=0.99) is True
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=1.01) is True
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=1.99) is True
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=2.01) is False
    assert _landing_grace_active(state, hover, MISSION_END_S, hdot_lpf=3.0) is False
    # Pencere/AGL/faz koşulları aynen: grace süresi dolunca kapalı.
    assert (
        _landing_grace_active(
            state, hover, MISSION_END_S + LANDING_GRACE_S, hdot_lpf=0.2
        )
        is False
    )
    # W12.1: AGL tavanı 500 → 1500 ft; 500,1 ft artık pencerenin İÇİNDE,
    # tavanın 0,1 ft üstü (1500,1) kapalı.
    assert (
        _landing_grace_active(
            state, {**hover, "agl": 500.1}, MISSION_END_S, hdot_lpf=0.2
        )
        is True
    )
    assert (
        _landing_grace_active(
            state,
            {**hover, "agl": LANDING_GRACE_MAX_AGL_FT},
            MISSION_END_S,
            hdot_lpf=0.2,
        )
        is True
    )
    assert (
        _landing_grace_active(
            state,
            {**hover, "agl": LANDING_GRACE_MAX_AGL_FT + 0.1},
            MISSION_END_S,
            hdot_lpf=0.2,
        )
        is False
    )
    # Senaryo profili farklı görev sonu (statik çizelge) desteklenir.
    assert _landing_grace_active(state, hover, 805.0, mission_end_s=800.0, hdot_lpf=0.2) is True
    assert (
        _landing_grace_active(
            state, hover, 800.0 + LANDING_GRACE_S, mission_end_s=800.0, hdot_lpf=0.2
        )
        is False
    )


def test_wow_property_state_reader_and_clean_sensor_channel() -> None:
    """W12.1: ``gear/wow`` _StateReader'ın 20. kanalı; sensor_noise \"wow\"u kirletmez."""
    import random as _random

    assert flight_mod.TD_WOW_PROPERTY == "gear/wow"
    assert flight_mod.TD_WOW_THRESHOLD == pytest.approx(0.5)
    names = flight_mod._StateReader.NAMES
    assert len(names) == 20 and names[-1] == "gear/wow"
    assert names[0] == "simulation/sim-time-sec"
    # Ham 20'li: [sim_t, alt_sl, agl, vt, vc_kts, hdot, phi, theta, psi, p, q, r, nz,
    #            lat, lon, beta, alpha, gear_cmd, gear_pos, wow]
    raw = [
        500.0, 1000.0, 800.0, 300.0, 160.0, -8.0, 0.02, 0.05, 0.3, 0.01, 0.02, 0.0,
        1.2, 40.0, 32.0, 0.5, 0.04, 1.0, 1.0, 1.0,
    ]
    clean = flight_mod._state_from_raw(list(raw), {"type": "none"}, _random.Random(0))
    assert clean["wow"] == pytest.approx(1.0)
    assert clean["gear_up"] == 0.0
    assert clean["vt"] == pytest.approx(300.0)
    assert clean["vc"] == pytest.approx(160.0 * flight_mod.KT2FPS)
    rng_a = _random.Random(123)
    rng_b = _random.Random(123)
    noisy = flight_mod._state_from_raw(
        list(raw), {"type": "sensor_noise", "severity": 1.0}, rng_a
    )
    # \u015eiddetli sensor_noise: baro/h\u0131z kanallar\u0131 g\u00fcr\u00fclt\u00fcl\u00fc, ama wow temiz fizik bayra\u011f\u0131.
    assert noisy["wow"] == pytest.approx(1.0)
    assert noisy["alt"] != pytest.approx(1000.0) or noisy["vc"] != pytest.approx(
        160.0 * flight_mod.KT2FPS
    )
    assert noisy["gear_up"] == 0.0
    # wow = 0.0 (havada) da aynen taşınır; eşik altı/üstü ayrımı çağıranın işi.
    raw_air = list(raw)
    raw_air[-1] = 0.0
    assert flight_mod._state_from_raw(raw_air, {"type": "none"}, rng_b)["wow"] == 0.0
    assert flight_mod.TD_FLOAT_BAND_TOP_FT == pytest.approx(5.70)
    assert flight_mod.TD_TOUCHDOWN_AGL_FT == pytest.approx(5.6)
    # Rollout payı go-around penceresine sığar (760 + 60 + 5 < 760 + 60 + 20).
    assert LANDING_GRACE_ROLLOUT_S == pytest.approx(5.0)
    assert LANDING_GRACE_ROLLOUT_S < GO_AROUND_DURATION_S


@pytest.mark.slow
@pytest.mark.sim
def test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W12.6 gerçek uçuş: WOW teması (AGL > 5,6 ft), grace içi rollout, TAS-rampa RMS.

    W12.6 iki motorlu taban (2×76000 N = 152 kN) + fiziksel CG: m44-000015 cg
    +0,0126 m ve m44-000000 cg −0,05 m uçuşa etki eder; pinler bu davranışa göre
    güncel (m44-000015 artık full_success, hard_landing yok; max_g_land 2,7311).
    """
    if importlib.util.find_spec("jsbsim") is None or importlib.util.find_spec(
        "aerosandbox"
    ) is None:
        pytest.skip("jsbsim/aerosandbox kurulu değil")
    from airframe.definition import default_aircraft_definition

    monkeypatch.setenv("EVO_VARIANT_CACHE", str(tmp_path / "variants"))
    scenarios = gen_mission_scenarios(20, 44)
    aircraft_def = default_aircraft_definition().to_dict()
    assert aircraft_def["engine"]["count"] == 2
    assert aircraft_def["engine"]["max_thrust_n"] == pytest.approx(76000.0)

    # m44-000015: oturma AGL'si 5,6 ft eşiğinin ÜSTÜNDE (5,794 ft) → eski AGL kuralı
    # hiç tetiklenmezdi; gear/wow teması 764,86 sn'de (grace içinde) yakalar ve
    # LANDING_GRACE_ROLLOUT_S = 5 sn koşu tamamlanır (landing_distance_m > 0, max_g_land).
    hover = run_flight(
        copy.deepcopy(scenarios[15]),
        copy.deepcopy(dict(LEGACY_AUTOPILOT_DEF)),
        use_twin_commands=True,
        aircraft_def=aircraft_def,
    )
    _assert_w10_summary_contract(hover)
    assert hover["touchdown"] is not None
    assert hover["touchdown"]["timestamp"] > MISSION_END_S  # grace içinde temas
    assert hover["touchdown"]["agl_ft"] > flight_mod.TD_FLOAT_BAND_TOP_FT
    assert hover["touchdown"]["agl_ft"] > flight_mod.TD_TOUCHDOWN_AGL_FT
    # W12.6 2×76000 + fiziksel CG (m44-000015 cg +0,0126 m) pini: AGL 5,794 ft (yine
    # > 5,6 ve > 5,70 float bandı üstü → WOW teması), vc 197,1 kt; iki motorlu tabanla
    # iniş yumuşadı → outcome full_success, hard_landing yok, max_g_land 2,7311.
    assert hover["touchdown"]["timestamp"] == pytest.approx(764.86, abs=0.1)
    assert hover["touchdown"]["agl_ft"] == pytest.approx(5.794, abs=0.05)
    assert hover["touchdown"]["vc_kt"] == pytest.approx(197.1, abs=0.6)
    assert hover["crashed"] is False
    assert hover["outcome"] == "full_success"
    assert hover["reasons"] == []
    assert hover["landing_distance_m"] == pytest.approx(534.5, abs=5.0)
    assert hover["max_g_land"] == pytest.approx(2.7311, abs=0.05)
    # TAS (vt) − sürekli faz rampası ekseni: ~82,99 kt; alt_track_rms_ft rampadan etkilenmez.
    assert hover["speed_track_rms_kt"] == pytest.approx(82.988, abs=0.5)
    assert hover["alt_track_rms_ft"] == pytest.approx(7278.34, abs=10.0)

    # m44-000000 (cg −0,05 m): temas 784,26 sn (760 sn görev sonu + grace); rollout
    # ile landing_distance_m ~446,97 m, max_g_land 2,1566, td hızı 174,6 kt.
    base = run_flight(
        copy.deepcopy(scenarios[0]),
        copy.deepcopy(dict(LEGACY_AUTOPILOT_DEF)),
        use_twin_commands=True,
        aircraft_def=aircraft_def,
    )
    _assert_w10_summary_contract(base)
    assert base["touchdown"] is not None
    assert base["touchdown"]["timestamp"] == pytest.approx(784.26, abs=0.1)
    assert base["touchdown"]["timestamp"] > MISSION_END_S
    assert base["landing_distance_m"] == pytest.approx(446.97, abs=5.0)
    assert base["max_g_land"] == pytest.approx(2.1566, abs=0.03)
    assert base["outcome"] == "full_success"
    assert base["speed_track_rms_kt"] == pytest.approx(84.252, abs=0.5)
    assert base["alt_track_rms_ft"] == pytest.approx(7088.76, abs=10.0)


def test_baseline_flare_servo_filters_hdot_with_lpf() -> None:
    assert FLARE_HDOT_FILTER_TAU_S == pytest.approx(0.15)
    dt = 1.0 / 120.0
    ap = _BaselineAutopilot(0.0, {"type": "none"})
    first = _ap_state(phase=5.0, alt=30.0, agl=30.0, hdot=-8.0, vc=180.0 * KT2FPS, theta=0.0)
    fdm = _RecordingFdm()
    ap.step(700.0, first, fdm)
    assert ap._hdot_lpf == pytest.approx(-8.0)  # soğuk başlangıç: rampa yok
    assert ap.flare_servo_cmd is not None

    # ±6 ft/s gürültülü hdot: LPF gürültüyü bastırır, servo komutu sonlu kalır.
    noisy = _BaselineAutopilot(0.0, {"type": "none"})
    for step in range(300):
        hdot = 6.0 if step % 2 == 0 else -6.0
        state = _ap_state(
            phase=5.0, alt=30.0, agl=30.0, hdot=hdot, vc=180.0 * KT2FPS, theta=0.0
        )
        out_fdm = _RecordingFdm()
        noisy.step(700.0 + step * dt, state, out_fdm, dt)
        assert math.isfinite(out_fdm.props["fcs/elevator-cmd-norm"])
    assert abs(noisy._hdot_lpf) < 1.5  # ham ±6'ya karşılık LPF ~0

    # Sabit batışta filtre hedefe yakınsar (gecikme yalnız ~0.15 sn).
    steady = _BaselineAutopilot(0.0, {"type": "none"})
    steady_state = _ap_state(
        phase=5.0, alt=30.0, agl=30.0, hdot=-10.0, vc=180.0 * KT2FPS, theta=0.0
    )
    for step in range(240):
        steady.step(700.0 + step * dt, steady_state, _RecordingFdm(), dt)
    assert steady._hdot_lpf == pytest.approx(-10.0, abs=1e-3)


def test_baseline_flare_optional_gains_rearm_and_defaults() -> None:
    # DEFAULT_GAINS flare sabitleri = flight.py modül sabitleri (tek değer).
    assert DEFAULT_GAINS["fw_flare_pitch_kp"] == pytest.approx(FLARE_KP)
    assert DEFAULT_GAINS["fw_flare_pitch_hdot_gain"] == pytest.approx(FLARE_HDOT_GAIN)
    assert DEFAULT_GAINS["fw_flare_pitch_sink_fps"] == pytest.approx(FLARE_SINK_TARGET_FPS)
    assert DEFAULT_GAINS["fw_flare_pitch_engage_agl_ft"] == pytest.approx(FLARE_ENGAGE_AGL_FT)

    state = _ap_state(
        phase=5.0, alt=60.0, agl=60.0, hdot=-10.0, vc=180.0 * KT2FPS, theta=0.0
    )
    # Tanımsız (eski 3 anahtarlı tanım) → 45 ft sabiti → 60 ft'te flare yok.
    old_def = _BaselineAutopilot(
        0.0, {"type": "none"}, gains={"fw_throttle_kp": 0.4, "steer_kp": 0.2}
    )
    old_def.step(700.0, state, _RecordingFdm())
    assert old_def.flare_servo_cmd is None
    # Opsiyonel anahtarlar tanımlıysa kapı 80 ft'e açılır.
    tuned = _BaselineAutopilot(
        0.0,
        {"type": "none"},
        gains={
            "fw_flare_pitch_engage_agl_ft": 80.0,
            "fw_flare_pitch_kp": 6.0,
            "fw_flare_pitch_sink_fps": 2.0,
            "fw_flare_pitch_hdot_gain": 0.005,
        },
    )
    tuned.step(700.0, state, _RecordingFdm())
    assert tuned.flare_servo_cmd is not None and tuned.flare_thr_cmd is not None
    assert tuned._flare_kp == pytest.approx(6.0)
    # Kullanıcı tanımı eski örnek adları (fw_flare_*) taşıyorsa da okunur.
    alias = _BaselineAutopilot(
        0.0,
        {"type": "none"},
        gains={"fw_flare_engage_agl_ft": 80.0, "fw_flare_kp": 5.5},
    )
    alias.step(700.0, state, _RecordingFdm())
    assert alias.flare_servo_cmd is not None
    assert alias._flare_kp == pytest.approx(5.5)
    # Geçersiz değerler sessizce modül sabitlerine düşer (NaN/negatif/bool).
    for bad in (float("nan"), -1.0, True, "80"):
        fallback = _BaselineAutopilot(
            0.0, {"type": "none"}, gains={"fw_flare_pitch_engage_agl_ft": bad}
        )
        assert fallback._flare_engage_agl_ft == pytest.approx(FLARE_ENGAGE_AGL_FT)


# --------------------------------------------------------- 6) go-around


def test_goaround_duration_and_g_limited_pullup() -> None:
    assert GO_AROUND_DURATION_S == pytest.approx(20.0)
    assert GA_THETA_FAST_KT == pytest.approx(200.0)
    assert GA_NZ_GAIN > 0.0 and GA_NZ_SOFT > 1.0 and GA_THETA_LOW_RAD < GA_THETA_RAD
    dt = 1.0 / 120.0

    def pullup(vc_kt: float, nz: float = 1.0, steps: int = 260) -> tuple[_BaselineAutopilot, _RecordingFdm]:
        ap = _BaselineAutopilot(0.0, {"type": "none"})
        ap.go_around = True
        fdm = _RecordingFdm()
        state = _ap_state(
            phase=5.0, alt=500.0, agl=500.0, vc=vc_kt * KT2FPS, vt=vc_kt * KT2FPS,
            hdot=-5.0, theta=0.0, q=0.0, nz=nz,
        )
        for step in range(steps):
            ap.step(700.0 + step * dt, {**state, "t": 700.0 + step * dt}, fdm, dt)
        return ap, fdm

    # Hız kesme önce: 280 kt'ta gaz ~idle, süruptör açık, burun hedefi
    # GA_THETA_RAD*(200/280)² ≈ 0.046 rad; 160 kt'ta mil güç + 0.09 rad.
    fast_ap, fast_fdm = pullup(280.0, steps=260)
    slow_ap, slow_fdm = pullup(160.0, steps=260)
    assert fast_fdm.props["fcs/throttle-cmd-norm"] == pytest.approx(0.05, abs=1e-6)
    assert fast_fdm.props["fcs/speedbrake-cmd-norm"] == pytest.approx(1.0)
    assert slow_fdm.props["fcs/throttle-cmd-norm"] == pytest.approx(0.5, abs=1e-6)
    assert slow_fdm.props["fcs/speedbrake-cmd-norm"] == pytest.approx(0.0)
    expected_fast = GA_THETA_RAD * (GA_THETA_FAST_KT / 280.0) ** 2
    assert fast_ap.theta_s == pytest.approx(expected_fast, abs=1e-6)
    assert slow_ap.theta_s == pytest.approx(GA_THETA_RAD, abs=1e-6)
    assert fast_ap.theta_s < slow_ap.theta_s

    # Düşük hız (<150 kt) hedefi GA_THETA_LOW_RAD.
    low_ap, _ = pullup(140.0, steps=260)
    assert low_ap.theta_s == pytest.approx(GA_THETA_LOW_RAD, abs=1e-6)

    # G-sınırlayıcı: nz eşik üstünde elevator komutu burun-aşağı (pozitif) kayar.
    calm_ap = _BaselineAutopilot(0.0, {"type": "none"})
    calm_ap.go_around = True
    high_g_ap = _BaselineAutopilot(0.0, {"type": "none"})
    high_g_ap.go_around = True
    base = _ap_state(
        phase=5.0, alt=500.0, agl=500.0, vc=160.0 * KT2FPS, vt=160.0 * KT2FPS,
        hdot=-5.0, theta=0.0, q=0.0,
    )
    fdm_calm = _RecordingFdm()
    fdm_high = _RecordingFdm()
    calm_ap.step(700.0, {**base, "nz": 1.0}, fdm_calm, dt)
    high_g_ap.step(700.0, {**base, "nz": 3.5}, fdm_high, dt)
    delta = fdm_high.props["fcs/elevator-cmd-norm"] - fdm_calm.props["fcs/elevator-cmd-norm"]
    assert delta == pytest.approx(GA_NZ_GAIN * (3.5 - GA_NZ_SOFT), abs=1e-6)
    assert delta > 0.0  # pozitif elevator = burun aşağı
    # Bozuk nz go-around'u patlatmaz.
    bad_ap = _BaselineAutopilot(0.0, {"type": "none"})
    bad_ap.go_around = True
    bad_fdm = _RecordingFdm()
    bad_ap.step(700.0, {**base, "nz": float("nan")}, bad_fdm, dt)
    assert math.isfinite(bad_fdm.props["fcs/elevator-cmd-norm"])


# --------------------------------------- 7) DEFAULT_AUTOPILOT_DEF tutarlılığı


def test_default_autopilot_def_is_derived_from_default_gains() -> None:
    assert LEGACY_AUTOPILOT_DEF["gains"] == DEFAULT_GAINS
    # W12.8: varsayılan, çekirdek kazanımların üstüne 4 ayarlı değer taşır.
    assert {
        key: value
        for key, value in DEFAULT_AUTOPILOT_DEF["gains"].items()
        if DEFAULT_GAINS.get(key) != value
    } == {
        "fw_throttle_kp": 0.0015,
        "fw_throttle_ki": 0.0001,
        "fw_pitch_rate_ki": 0.06,
        "fw_flare_hddot_kp": 0.0012,
    }
    core = [key for key in DEFAULT_GAINS if not key.startswith("fw_flare_pitch_")]
    assert len(core) == 25
    assert len(DEFAULT_GAINS) == 29
    # W7/W9 twin kalibrasyonu korunur (verification F-steer/K-kazanc pinleri).
    assert DEFAULT_GAINS["steer_kp"] == pytest.approx(3.2)
    assert DEFAULT_GAINS["fw_throttle_kp"] == pytest.approx(0.001)
    assert validate_mapping(F16_CHANNEL_MAP, DEFAULT_AUTOPILOT_DEF) == []
    twin = PX4Twin.from_definition(LEGACY_AUTOPILOT_DEF)
    assert all(twin._gain(key) == value for key, value in DEFAULT_GAINS.items())


# --------------------------------------------------------- 8) kayıpsız tanım turu


def test_twin_extra_top_level_fields_roundtrip_lossless() -> None:
    definition: dict[str, Any] = {
        "name": "v11-candidate",
        "generation": 2,
        "family": "px4_param",
        "source": "candidate",
        "gains": {"fw_pitch_att_kp": 2.4},
        "structure": {"blocks": ["position_ctrl", "rate_ctrl"]},
        "gain_schedule": {"approach": {"fw_pitch_att_kp": 2.6}},
        "limits": {"bank_rad": 0.3, "nz_max": 3.5},
        "fcs_blocks": ["tecs", "flare_servo_twin"],
        "architecture": {"name": "tecs", "version": 1},
    }
    twin = PX4Twin.from_definition(definition)
    assert twin.to_definition() == definition
    # Derin kopya: dıştaki sözlüğü değiştirmek ikizi/to_definition'ı etkilemez.
    definition["limits"]["bank_rad"] = 9.0
    definition["fcs_blocks"].append("bozuk")
    assert twin.to_definition()["limits"] == {"bank_rad": 0.3, "nz_max": 3.5}
    assert twin.to_definition()["fcs_blocks"] == ["tecs", "flare_servo_twin"]
    # Profil hedefleri şema dışı çalışma durumudur; to_definition'a sızmaz.
    spd = list(FULL_SPD)
    spd[4] = 160.0
    with_targets = PX4Twin.from_definition(
        {
            "name": "v11-candidate",
            "generation": 2,
            "family": "px4_param",
            "source": "candidate",
            "gains": {"fw_pitch_att_kp": 2.4},
            "structure": {"blocks": ["position_ctrl", "rate_ctrl"]},
            "architecture": {"name": "tecs", "version": 1},
        },
        phase_targets=(ALT_TARGETS, tuple(spd)),
    )
    assert with_targets.to_definition() == {
        "name": "v11-candidate",
        "generation": 2,
        "family": "px4_param",
        "source": "candidate",
        "gains": {"fw_pitch_att_kp": 2.4},
        "structure": {"blocks": ["position_ctrl", "rate_ctrl"]},
        "architecture": {"name": "tecs", "version": 1},
    }
    # W12 S2: ayrı ``_profile_speed_bound`` bayrağı kaldırıldı; profil hedefi
    # tek kuraldan geçer (160 → 140 kt tabanı) ve to_definition'a sızmaz.
    assert with_targets._phase_spd_kt[4] == pytest.approx(160.0)
    assert with_targets._approach_target_kt(4) == pytest.approx(140.0)


# ------------------- 9) gerçek uçuş: W12 tek kural (160/180, 450/449)


def _assert_w10_summary_contract(result: dict[str, Any]) -> None:
    """W10 uçuş özeti alanları (max_g tutarlılığı, crash_cause, touchdown)."""
    assert result["touchdown"] is not None
    assert set(result["touchdown"]) == {"agl_ft", "sink_ms", "vc_kt", "timestamp"}
    # W10 özet max_g = max(100 Hz uçuş max'ı, temas ±0,5 sn 120 Hz iniş G'si).
    assert result["max_g_land"] is not None
    assert result["max_g_flight"] >= 0.0
    assert result["max_g"] == pytest.approx(
        max(result["max_g_flight"], result["max_g_land"]), abs=1e-4
    )
    # Kaza yoksa crash_cause None; hard_landing özet G'si > 3.0 ile tutarlı.
    if not result["crashed"]:
        assert result["crash_cause"] is None
    if "hard_landing" in result["reasons"]:
        assert result["max_g"] > 3.0
        assert result["max_g_land"] > 3.0
    assert isinstance(result["crash_cause"], (str, type(None)))


@pytest.mark.sim
def test_profile_approach_speed_160_vs_180_and_cruise_450_vs_449_real_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gerçek JSBSim uçuşu (W12 S2): tek kural hedefi sıçratmaz / 450↔449 sürekli.

    ``AircraftDefinition.example()`` + twin real. Eski W10 pini "160 profili
    farklı uçuş üretir" idi; W12 tek kuralıyla hedef
    ``150 + (profil faz-4 − 180)`` + 140 kt tabanıdır: 160 → 140, 180 → 150;
    seyir 450 ↔ 449 profilleri ise aynı 150 kt yaklaşma hedefini paylaşır.
    Pin: iki profil çifti de (160/180 ve 450/449) aynı sonuç etiketini
    (outcome, failure_reasons) verir — sıçrama yok; W10 özet alanları korunur.
    """
    if importlib.util.find_spec("jsbsim") is None or importlib.util.find_spec(
        "aerosandbox"
    ) is None:
        pytest.skip("jsbsim/aerosandbox kurulu değil")
    from airframe.definition import AircraftDefinition
    from px4_twin.controller import PX4Twin
    from runner_jsbsim.flight import _scenario_phase_plan

    monkeypatch.setenv("EVO_VARIANT_CACHE", str(tmp_path / "variants"))
    aircraft_def = AircraftDefinition.example().to_dict()
    base = gen_mission_scenarios(20, 43)[0]
    assert base["phases"][2]["speed_kt"] == pytest.approx(450.0)
    assert base["phases"][4]["speed_kt"] == pytest.approx(180.0)

    def challenge(kind: str, speed_kt: float) -> dict[str, Any]:
        variant = copy.deepcopy(base)
        index = 2 if kind == "cruise" else 4
        variant["phases"][index]["speed_kt"] = speed_kt
        return variant

    def approach_target_kt(scenario: dict[str, Any]) -> float:
        plan = _scenario_phase_plan(scenario)
        twin = PX4Twin.from_definition(dict(DEFAULT_AUTOPILOT_DEF))
        if plan.custom_targets:
            twin.set_phase_targets(plan.alt_targets, plan.spd_targets)
        return float(twin._approach_target_kt(4))

    scenario_160 = challenge("approach", 160.0)
    scenario_449 = challenge("cruise", 449.0)
    # Tek kural: 160 → 130 → 140 kt tabanı; 180 → 150; 450 ve 449 → 150.
    assert approach_target_kt(base) == pytest.approx(150.0)
    assert approach_target_kt(scenario_160) == pytest.approx(140.0)
    assert approach_target_kt(scenario_449) == pytest.approx(150.0)

    results = {}
    for label, scenario in (
        ("180_450", base),
        ("160_450", scenario_160),
        ("180_449", scenario_449),
    ):
        results[label] = run_flight(
            scenario,
            dict(DEFAULT_AUTOPILOT_DEF),
            use_twin_commands=True,
            aircraft_def=aircraft_def,
        )
    for result in results.values():
        _assert_w10_summary_contract(result)

    def labels(result: dict[str, Any]) -> tuple[Any, tuple[str, ...]]:
        return (result["outcome"], tuple(result["reasons"]))

    # W12: 160 profili 180 ile aynı sonucu verir (sıçrama yok) ve 450↔449 süreklidir.
    assert labels(results["160_450"]) == labels(results["180_450"])
    assert labels(results["180_449"]) == labels(results["180_450"])
    assert labels(results["180_450"]) == ("full_success", ())
    # 450 ↔ 449 aynı yaklaşma hedefine sahip: temas hızları aynı kalır.
    assert results["180_449"]["touchdown"]["vc_kt"] == pytest.approx(
        results["180_450"]["touchdown"]["vc_kt"], abs=1.0
    )
