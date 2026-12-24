"""W12 D2 A2 — otopilot sentezi (``px4_twin/synthesis.py``); W12.2 yeniden yazımı.

Kapsam:

* hızlı birim testleri (sahte tam görev ``flight_fn`` / ``linearize_aircraft``):
  çıktı şekli/şema/anahtarlar, determinizm, W12.2 tam görev bütçesi
  (``FLIGHT_CALL_BUDGET = 240`` uçuş çağrısı; aşama 1 arama + onarım + LQR
  değerlendirmesi; ``segment_calls == 0``), 10 senaryoluk tam görev ayar havuzu
  kimlikleri (``_tuning_pool(seed)`` liste; seed 0/3/5/1040–1044), yapı araması
  (``loop_search``: base + 7 güvenli alternatif = 8 aday; seçilen yapı ve
  ``loop_gains``), koordinat inişi / enerji adımları, LQR seçim kuralı (iyi
  LQR → ``lqr``; kötü LQR → ``structured``; kararsız modelde LQR marjı düşer
  ama yapısal otopilot marjları geçer → ``structured`` seçilir, ``ok=True``),
  marj blokları (``margins`` seçilen yöntemin; ``stage1_margins`` structured +
  ``stage2_margins`` LQR ayrı), ``_structured_point_margins`` /
  ``_repair_structured_gains`` (gaz kanalı PM < 45° → onarım), doğrusallaştırma
  hattı (5 nokta, kısmi nokta hatası), ``weights`` doğrulama,
  ``_segment_score`` / ``_flight_score`` (sınıf cezaları + G payı 2,5/3,0 +
  doğrusal alanlar; ``no_touchdown`` alias) / ``_merge_weights``,
* ``@pytest.mark.sim`` gerçek ``linearize_aircraft`` ile 1 nokta marj testi
  (GM ≥ 6 dB, PM ≥ 45°) + yapısal otopilot marjı (``fw_throttle_kp=0.002`` →
  gaz PM ≥ 45°),
* ``@pytest.mark.slow`` + ``@pytest.mark.sim`` gerçek ``synthesize_autopilot``
  (varsayılan uçak, seed=0; W12.2 ~340–420 s, timeout <900 s) — yalnız
  ``-m slow`` ya da açık seçimle.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from px4_twin.synthesis import (
    DEFAULT_WEIGHTS,
    ENERGY_PARAMS,
    FLIGHT_CALL_BUDGET,
    G_SOFT_MAX,
    HARD_LANDING_MAX_G,
    LINEAR_POINTS,
    LOOP_CANDIDATES,
    LOOP_PARAMS,
    MARGIN_GM_MIN_DB,
    MARGIN_PM_MIN_DEG,
    SEGMENT_CALL_BUDGET,
    STRUCTURED_PARAMS,
    TUNING_POOL_SIZE,
    _loop_margins,
    _lqr_for_point,
    _merge_weights,
    _pool_scenarios_meta,
    _repair_structured_gains,
    _scenario_seed,
    _segment_score,
    _structured_margins,
    _structured_point_margins,
    _tuning_pool,
    synthesize_autopilot,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
AUTOPILOT_SCHEMA = REPO_ROOT / "contracts" / "schemas" / "autopilot_def.schema.json"

FAKE_A = [[0.0, 1.0, 0.0, 0.0], [-0.35, -1.2, 0.0, 0.0], [0.02, 0.0, -0.05, 0.0], [0.0, 0.0, 1.0, 0.0]]
FAKE_B = [[0.0, 0.0], [-3.0, 0.0], [0.0, 30.0], [0.0, 0.0]]
FAKE_X_NAMES = ["Theta", "Q", "Vt", "Alt"]
FAKE_U_NAMES = ["fcs/elevator-cmd-norm", "fcs/throttle-cmd-norm"]


def _base_autopilot() -> dict[str, Any]:
    return copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))


def _aircraft() -> dict[str, Any]:
    from airframe.definition import default_aircraft_definition

    return default_aircraft_definition().to_dict()


class FakeSim:
    """Sahte tam görev uçuşu (``flight_fn``) + ``linearize_aircraft`` (monkeypatch).

    W12.2 sentezi ``runner_jsbsim.flight.run_flight`` çağırır; test enjeksiyonu
    ``synthesize_autopilot(..., flight_fn=fake.flight, flight_workers=1)`` ile
    yapılır (süreç havuzu açılmaz). Özet tam görev alanlarını taşır
    (``outcome``, ``reasons``, ``max_g_land``, ``touchdown``, ``touched`` ...).
    """

    def __init__(
        self,
        *,
        lqr_penalty: float = 1.0,
        unstable: bool = False,
        linear_ok: bool = True,
        fail_first_point: bool = False,
    ) -> None:
        self.lqr_penalty = lqr_penalty
        self.unstable = unstable
        self.linear_ok = linear_ok
        self.fail_first_point = fail_first_point
        self.flight_calls: list[dict[str, Any]] = []
        self.linear_calls: list[dict[str, Any]] = []

    def flight(
        self,
        scenario: dict[str, Any],
        autopilot_def: dict[str, Any],
        aircraft_def: dict[str, Any],
    ) -> dict[str, Any]:
        self.flight_calls.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                "autopilot_def": copy.deepcopy(autopilot_def),
                "aircraft_def": copy.deepcopy(aircraft_def),
            }
        )
        eg = autopilot_def.get("energy_guidance") or {}
        loop = autopilot_def.get("loop_structure") or {}
        cost = 10.0
        cost += abs(float(eg.get("flare_td_sink_fps", 2.0)) - 1.5) * 2.0
        cost += abs(float(eg.get("p5_speed_margin_kt", 20.0)) - 15.0) * 0.3
        cost += abs(float(eg.get("low_speed_thr_kp", 0.03)) - 0.02) * 10.0
        cost += abs(float(eg.get("low_speed_thr_margin_kt", 20.0)) - 15.0) * 0.2
        if loop:
            if loop.get("pitch_rate") == "pi":
                cost -= 2.0
            if loop.get("flare") == "sink_pi_hddot":
                cost -= 1.5
            if loop.get("pitch_vertical") == "cascade_vs":
                cost -= 0.5
            if loop.get("speed") == "pi_accel":
                cost -= 0.3
            if loop.get("low_alt_guard") is True:
                cost -= 0.2
        if "gain_schedule" in autopilot_def:
            cost += self.lqr_penalty
        sink = max(0.2, 0.8 + 0.02 * cost)
        return {
            "outcome": "full_success",
            "reasons": [],
            "max_g_land": max(1.0, min(2.9, 1.6 + 0.02 * cost)),
            "sink_rate_ms": sink,
            "td_speed_error_kt": 8.0 + cost,
            "speed_track_rms_kt": 60.0 + cost,
            "alt_track_rms_ft": 6000.0 + cost,
            "control_saturation_frac": 0.35,
            "touchdown": {
                "agl_ft": 5.6,
                "sink_ms": sink,
                "vc_kt": 160.0,
                "timestamp": 750.0,
            },
            "touched": True,
            "crashed": False,
            "go_around": False,
            "wall_s": 123.456,
            "fuel_per_nm_kg": 3.3,
        }

    def linearize_aircraft(self, aircraft_def: dict[str, Any], points: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.linear_calls.append({"points": copy.deepcopy(points), "aircraft_def": copy.deepcopy(aircraft_def)})
        a_matrix = copy.deepcopy(FAKE_A)
        if self.unstable:
            # Kuvvetle kararsız kısa periyot + zayıf sönüm: LQR kapalı çevrimi
            # stabilize etse de döngü kazanç marjı negatif çıkar (GM < 6 dB).
            a_matrix = [
                [0.0, 1.0, 0.0, 0.0],
                [2.5, -0.2, 0.0, 0.0],
                [0.02, 0.0, -0.05, 0.0],
                [0.0, 0.0, 1.0, 0.0],
            ]
        out: list[dict[str, Any]] = []
        for index, point in enumerate(points):
            if not self.linear_ok or (self.fail_first_point and index == 0):
                out.append(
                    {
                        "ok": False,
                        "alt_ft": point["alt_ft"],
                        "vc_kt": point["vc_kt"],
                        "reason": "sahte trim hatası",
                    }
                )
                continue
            out.append(
                {
                    "ok": True,
                    "alt_ft": point["alt_ft"],
                    "vc_kt": point["vc_kt"],
                    "mach": 0.4,
                    "A": copy.deepcopy(a_matrix),
                    "B": copy.deepcopy(FAKE_B),
                    "x_names": list(FAKE_X_NAMES),
                    "u_names": list(FAKE_U_NAMES),
                    "trim": {"theta_deg": 2.5, "elevator_cmd": -0.1, "throttle_cmd": 0.2},
                }
            )
        return out


@pytest.fixture()
def fake_sim(monkeypatch: pytest.MonkeyPatch):
    """Sahte doğrusallaştırma (ve ``flight_fn`` sağlayan ``FakeSim``) fabrikası."""
    import runner_jsbsim.linear as linear_mod

    def install(**kwargs: Any) -> FakeSim:
        fake = FakeSim(**kwargs)
        monkeypatch.setattr(linear_mod, "linearize_aircraft", fake.linearize_aircraft)
        return fake

    return install


def _strip_timing(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {key: _strip_timing(value) for key, value in obj.items() if key != "elapsed_s"}
    if isinstance(obj, list):
        return [_strip_timing(item) for item in obj]
    return obj


def _autopilot_schema_errors(definition: dict[str, Any]) -> list[str]:
    schema = json.loads(AUTOPILOT_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return [err.message for err in Draft202012Validator(schema).iter_errors(definition)]


# ------------------------------------------------------------------ hızlı birim testleri


def test_constants_and_defaults() -> None:
    # W12.2: yeni tam görev sentezi — çağrı bütçesi FLIGHT_CALL_BUDGET 240,
    # havuz 10 senaryo; SEGMENT_CALL_BUDGET 108 yalnız geriye uyum (kullanılmaz).
    assert SEGMENT_CALL_BUDGET == 108
    assert FLIGHT_CALL_BUDGET == 240
    assert TUNING_POOL_SIZE == 10
    assert MARGIN_GM_MIN_DB == 6.0 and MARGIN_PM_MIN_DEG == 45.0
    assert HARD_LANDING_MAX_G == pytest.approx(3.0)
    assert G_SOFT_MAX == pytest.approx(2.5)
    assert len(STRUCTURED_PARAMS) == 14 and len(set(STRUCTURED_PARAMS)) == 14
    assert len(LOOP_PARAMS) == 12 and len(set(LOOP_PARAMS)) == 12
    assert LOOP_CANDIDATES == (
        "base",
        "rate_pi",
        "flare_hddot",
        "rate_pi+flare_hddot",
        "cascade_vs+flare_hddot+speed_accel",
        "low_alt_guard+flare_hddot",
        "low_alt_guard+speed_accel",
        "low_alt_guard+flare_hddot+speed_accel",
    )
    assert len(LOOP_CANDIDATES) == 8 and LOOP_CANDIDATES[0] == "base"
    # W12.2: ENERGY_PARAMS 13 → 15 (low_speed_thr_kp, low_speed_thr_margin_kt).
    assert len(ENERGY_PARAMS) == 15 and len(set(ENERGY_PARAMS)) == 15
    for key in (
        "flare_td_sink_fps",
        "p5_speed_margin_kt",
        "low_speed_thr_kp",
        "low_speed_thr_margin_kt",
        "flare_sched_agl_ft",
        "flare_sched_agl_lo_ft",
        "flare_sink_fps",
        "flare_engage_agl_ft",
        "flare_hold_kp",
        "flare_hold_ki",
    ):
        assert key in ENERGY_PARAMS, key
    # Enerji parametreleri controller varsayılanlarında tanımlı.
    from px4_twin.controller import _EG_DEFAULTS, _LOOP_PARAM_DEFAULTS

    for key in ENERGY_PARAMS:
        assert key in _EG_DEFAULTS
    assert set(LOOP_PARAMS) == set(_LOOP_PARAM_DEFAULTS)
    assert len(LINEAR_POINTS) == 5
    assert LINEAR_POINTS[0] == {"alt_ft": 8000.0, "vc_kt": 300.0}
    assert LINEAR_POINTS[-1] == {"alt_ft": 500.0, "vc_kt": 160.0}
    # W12.2 tam görev amaç ağırlıkları (sınıf cezaları + G payı + doğrusal alanlar).
    assert set(DEFAULT_WEIGHTS) == {
        "td_speed_error_kt",
        "sink_rate_ms",
        "speed_track_rms_kt",
        "alt_track_rms_ft",
        "control_saturation_frac",
        "g_margin",
        "g_excess",
        "outcome_fail",
        "go_around",
        "hard_landing",
        "crash",
        "no_touchdown_float",
        "other_failure",
        "fuel_per_nm_kg",
    }
    assert DEFAULT_WEIGHTS["hard_landing"] == pytest.approx(40.0)
    assert DEFAULT_WEIGHTS["outcome_fail"] == pytest.approx(100.0)
    assert DEFAULT_WEIGHTS["go_around"] == pytest.approx(40.0)
    assert DEFAULT_WEIGHTS["crash"] == pytest.approx(60.0)
    assert DEFAULT_WEIGHTS["no_touchdown_float"] == pytest.approx(30.0)
    assert DEFAULT_WEIGHTS["other_failure"] == pytest.approx(20.0)
    assert DEFAULT_WEIGHTS["g_margin"] == pytest.approx(4.0)
    assert DEFAULT_WEIGHTS["g_excess"] == pytest.approx(20.0)
    assert DEFAULT_WEIGHTS["fuel_per_nm_kg"] == pytest.approx(0.0)


def test_scenario_seed_mapping_and_tuning_pool_identities() -> None:
    assert _scenario_seed(0) == 1000
    assert _scenario_seed(5) == 1005
    assert _scenario_seed(999) == 1999
    assert _scenario_seed(1000) == 1000
    assert _scenario_seed(1234) == 1234
    assert _scenario_seed(-1) == 1999
    # W12.2: _tuning_pool tohumun 20'lik havuzundan seçilen 10 TAM GÖREV senaryosu
    # (deterministik sınıf örtmesi; liste döner, artan havuz indeksi).
    expected_indices = {
        0: [0, 1, 3, 4, 5, 10, 14, 16, 17, 18],
        3: [0, 1, 2, 3, 9, 10, 13, 15, 16, 19],
        5: [0, 3, 4, 6, 7, 11, 13, 16, 18, 19],
        1040: [0, 1, 2, 3, 4, 14, 15, 16, 17, 18],
        1041: [0, 2, 4, 5, 6, 7, 10, 12, 15, 18],
        1042: [0, 3, 5, 9, 11, 12, 14, 15, 17, 19],
        1043: [0, 1, 3, 5, 6, 8, 9, 12, 14, 19],
        1044: [0, 2, 3, 4, 5, 6, 9, 10, 15, 19],
    }
    for seed, indices in expected_indices.items():
        pool = _tuning_pool(seed)
        assert len(pool) == TUNING_POOL_SIZE == 10
        pool_seed = _scenario_seed(seed)
        assert [item["scenario_id"] for item in pool] == [
            f"m{pool_seed}-{index:06d}" for index in indices
        ]
        meta = _pool_scenarios_meta(pool, pool_seed)
        assert len(meta) == 10
        assert [m["name"] for m in meta] == [f"scenario_{i}" for i in range(10)]
        assert [m["pool_index"] for m in meta] == indices
        assert all(m["kind"] == "full_mission" for m in meta)
        assert all(m["pool_seed"] == pool_seed and m["cloned"] is False for m in meta)
        assert all(isinstance(m["classes"], list) and m["classes"] for m in meta)
        assert all(m["sensor_noise"] is ("sensor_noise" in m["classes"]) for m in meta)
        assert all(m["calm"] is ("calm_fault_free" in m["classes"]) for m in meta)
        assert all(isinstance(m["cg_offset_m"], float) for m in meta)
        assert all(isinstance(m["wind_kt"], float) and isinstance(m["gust_kt"], float) for m in meta)
        assert all(isinstance(m["shear"], bool) for m in meta)
    # Sensor_noise üyeleri: seed 5 → 3 kayıt; seed 1003 → 2 kayıt.
    meta5 = _pool_scenarios_meta(_tuning_pool(5), 1005)
    assert [m["scenario_id"] for m in meta5 if m["sensor_noise"]] == [
        "m1005-000004", "m1005-000018", "m1005-000019",
    ]
    meta3 = _pool_scenarios_meta(_tuning_pool(3), 1003)
    assert [m["scenario_id"] for m in meta3 if m["sensor_noise"]] == [
        "m1003-000009", "m1003-000016",
    ]
    assert all("m1003-900003" != m["scenario_id"] for m in meta3)
    assert all(m["cloned"] is False for m in meta3)
    # Seed 0 çapası: rüzgârsız/arızasız/hafif/cg negatif sınıfı.
    meta0 = _pool_scenarios_meta(_tuning_pool(0), 1000)
    assert meta0[0]["calm"] is True and meta0[0]["fault_free"] is True
    assert {"calm_fault_free", "calm_ff_light_cgneg", "cg_neg", "light"}.issubset(
        set(meta0[0]["classes"])
    )
    assert meta0[0]["wind_kt"] == pytest.approx(0.0)
    assert meta0[0]["cg_offset_m"] == pytest.approx(-0.05)
    # Determinizm: aynı tohum aynı havuz; farklı tohum farklı liste.
    assert [s["scenario_id"] for s in _tuning_pool(1040)] == [
        s["scenario_id"] for s in _tuning_pool(1040)
    ]
    assert [s["scenario_id"] for s in _tuning_pool(0)] != [
        s["scenario_id"] for s in _tuning_pool(5)
    ]
    # Ayar havuzu 1000–1999 bandındadır (kabul havuzu 44/145/1100'den ayrı).
    for seed in (0, 5, 44, 145, 999, 1040, 1044):
        assert 1000 <= _scenario_seed(seed) <= 1999


def test_merge_weights_valid_and_invalid() -> None:
    assert _merge_weights(None) == DEFAULT_WEIGHTS
    merged = _merge_weights({"td_speed_error_kt": 2, "fuel_per_nm_kg": 0.5, "sink_rate_ms": 0})
    assert merged["td_speed_error_kt"] == 2.0
    assert merged["fuel_per_nm_kg"] == 0.5
    assert merged["sink_rate_ms"] == 0.0
    assert merged["outcome_fail"] == DEFAULT_WEIGHTS["outcome_fail"]
    # W12.2: eski no_touchdown anahtarı no_touchdown_float'a eşlenir; açık anahtar kazanır.
    alias = _merge_weights({"no_touchdown": 7.0})
    assert alias["no_touchdown_float"] == 7.0 and alias["no_touchdown"] == 7.0
    explicit = _merge_weights({"no_touchdown": 7.0, "no_touchdown_float": 3.0})
    assert explicit["no_touchdown_float"] == 3.0
    with pytest.raises(TypeError):
        _merge_weights([("a", 1)])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        _merge_weights({1: 1.0})  # type: ignore[dict-item]
    with pytest.raises(TypeError):
        _merge_weights({"": 1.0})
    for bad in ([1.0], True, "2", None):
        with pytest.raises(TypeError):
            _merge_weights({"x": bad})
    for bad in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            _merge_weights({"x": bad})


def test_synthesize_input_validation_fast() -> None:
    plane = _aircraft()
    base = _base_autopilot()
    with pytest.raises(TypeError):
        synthesize_autopilot(["x"], base)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        synthesize_autopilot(plane, "base")  # type: ignore[arg-type]
    broken = copy.deepcopy(base)
    broken.pop("name")
    with pytest.raises(ValueError, match="name"):
        synthesize_autopilot(plane, broken)
    with pytest.raises(ValueError, match="negatif"):
        synthesize_autopilot(plane, base, weights={"td_speed_error_kt": -1.0})
    with pytest.raises(TypeError):
        synthesize_autopilot(plane, base, weights={"td_speed_error_kt": True})


def test_segment_score_penalties_and_extra_weight() -> None:
    """W12.2 tam görev puanı: sınıf cezaları + G payı (2,5/3,0) + doğrusal alanlar."""
    weights = dict(DEFAULT_WEIGHTS)
    good = {
        "outcome": "full_success",
        "reasons": [],
        "failure_reasons": [],
        "max_g_land": 2.0,
        "td_speed_error_kt": -4.0,
        "sink_rate_ms": 1.0,
        "speed_track_rms_kt": 10.0,
        "alt_track_rms_ft": 100.0,
        "control_saturation_frac": 0.1,
        "touchdown": {"agl_ft": 5.6},
        "touched": True,
        "crashed": False,
        "go_around": False,
    }
    # 0.2·4 + 4·1 + 0.02·10 + 0.0005·100 + 2·0.1 = 0.8 + 4 + 0.2 + 0.05 + 0.2.
    base_score = 0.2 * 4.0 + 4.0 + 0.02 * 10.0 + 0.0005 * 100.0 + 2.0 * 0.1
    score, ok = _segment_score(good, weights)
    assert ok is True
    assert score == pytest.approx(base_score)
    # İşaret mutlak değerle girer.
    assert _segment_score({**good, "td_speed_error_kt": 4.0}, weights)[0] == pytest.approx(score)
    # Sınıf cezaları: outcome_fail (100) + sınıfa özgü ceza.
    other = {**good, "outcome": "failure", "reasons": [], "failure_reasons": []}
    assert _segment_score(other, weights)[0] == pytest.approx(score + 100.0 + 20.0)
    assert _segment_score(other, weights)[1] is False
    go = {
        **good, "outcome": "partial_success",
        "reasons": ["goaround_abort"], "failure_reasons": ["goaround_abort"],
    }
    assert _segment_score(go, weights)[0] == pytest.approx(score + 100.0 + 40.0)
    assert _segment_score({**good, "go_around": True}, weights)[0] == pytest.approx(
        score + 100.0 + 40.0
    )
    crash = {**good, "outcome": "failure", "reasons": ["crash"], "failure_reasons": ["crash"]}
    assert _segment_score(crash, weights)[0] == pytest.approx(score + 100.0 + 60.0)
    crash2 = {
        **good, "outcome": "failure", "reasons": [], "failure_reasons": [],
        "crash_cause": "stall",
    }
    assert _segment_score(crash2, weights)[0] == pytest.approx(score + 100.0 + 60.0)
    float_summary = {
        **good, "outcome": "failure", "reasons": ["no_touchdown_float"],
        "failure_reasons": ["no_touchdown_float"], "touchdown": None, "touched": False,
    }
    assert _segment_score(float_summary, weights)[0] == pytest.approx(score + 100.0 + 30.0)
    float2 = {**good, "outcome": "failure", "reasons": [], "failure_reasons": [], "touchdown": None, "touched": False}
    assert _segment_score(float2, weights)[0] == pytest.approx(score + 100.0 + 30.0)
    hard_no_reason = {**good, "outcome": "failure", "reasons": ["hard_landing"], "failure_reasons": ["hard_landing"]}
    assert _segment_score(hard_no_reason, weights)[0] == pytest.approx(score + 100.0 + 40.0)
    assert _segment_score(hard_no_reason, weights)[1] is False
    # G payı: 2,5 üstü g_margin (4/G) + 3,0 üstü g_excess (20/G); hard_landing ayrıca sınıf.
    assert HARD_LANDING_MAX_G == pytest.approx(3.0)
    assert G_SOFT_MAX == pytest.approx(2.5)
    g26 = {**good, "max_g_land": 2.6}
    assert _segment_score(g26, weights)[0] == pytest.approx(score + 4.0 * 0.1)
    assert _segment_score(g26, weights)[1] is True
    g30 = {**good, "max_g_land": 3.0}
    assert _segment_score(g30, weights)[0] == pytest.approx(score + 4.0 * 0.5)
    assert _segment_score(g30, weights)[1] is True
    g32 = {**good, "max_g_land": 3.2}
    score_g32, ok_g32 = _segment_score(g32, weights)
    assert ok_g32 is False
    assert score_g32 == pytest.approx(score + 100.0 + 40.0 + 4.0 * 0.7 + 20.0 * 0.2)
    assert _segment_score({**good, "max_g_land": None}, weights)[0] == pytest.approx(score)
    # hard_landing ağırlığı 0 → yalnız outcome_fail + diğer sınıflar; 40 → ek 40.
    hard_zero = {**good, "outcome": "failure", "reasons": ["hard_landing"], "failure_reasons": ["hard_landing"]}
    assert _segment_score(hard_zero, {**weights, "hard_landing": 0.0})[0] == pytest.approx(
        score + 100.0
    )
    # Kullanıcı ağırlığı ek alana uygulanır (ör. fuel_per_nm_kg); None metrik atlanır.
    custom = _merge_weights({"fuel_per_nm_kg": 2.0, "td_speed_error_kt": 0.0})
    rich = {**good, "fuel_per_nm_kg": 1.5}
    score_custom, _ = _segment_score(rich, custom)
    assert score_custom == pytest.approx(
        4.0 * 1.0 + 0.02 * 10.0 + 0.0005 * 100.0 + 2.0 * 0.1 + 2.0 * 1.5
    )
    # no_touchdown eski anahtarı no_touchdown_float cezasını değiştirir.
    alias_w = _merge_weights({"no_touchdown": 5.0})
    assert _segment_score(float_summary, alias_w)[0] == pytest.approx(
        score + 100.0 + 5.0
    )


def test_loop_margins_canary_and_lqr_for_point_invalid() -> None:
    # Kapalı çevrimsiz tek durum: L(s) = 1/(s+1) → |L| < 1 hiç 0 dB'yi geçmez,
    # faz −180'i hiç kesmez → her iki marj sentinel (100 dB, 180°).
    assert _loop_margins([[-1.0]], [[1.0]], [[1.0]]) == (100.0, 180.0)
    assert _loop_margins([[1.0, 0.0]], [[1.0]], [[1.0]]) is None
    assert _lqr_for_point({"ok": False, "reason": "trim yok"}, {}) == {"ok": False, "reason": "trim yok"}
    bad_names = {
        "ok": True,
        "A": copy.deepcopy(FAKE_A),
        "B": copy.deepcopy(FAKE_B),
        "x_names": ["a", "b", "c", "d"],
        "u_names": ["x", "y"],
    }
    result = _lqr_for_point(bad_names, {key: DEFAULT_AUTOPILOT_DEF["gains"][key] for key in STRUCTURED_PARAMS})
    assert result["ok"] is False and "eşlenemedi" in result["reason"]


def test_structured_point_margins_throttle_pm_and_repair_helpers() -> None:
    """W12.1: seçilen (structured) otopilotun marjı kanal başına ölçülür; gaz PM < 45° → onarım."""
    from px4_twin.controller import _EG_DEFAULTS

    result = {
        "ok": True,
        "A": copy.deepcopy(FAKE_A),
        "B": copy.deepcopy(FAKE_B),
        "x_names": list(FAKE_X_NAMES),
        "u_names": list(FAKE_U_NAMES),
    }
    gains = {key: float(DEFAULT_AUTOPILOT_DEF["gains"][key]) for key in STRUCTURED_PARAMS}
    energy = {key: float(value) for key, value in _EG_DEFAULTS.items()}
    points = [{"alt_ft": 8000.0, "vc_kt": 300.0}]
    # Varsayılan fw_throttle_kp=0.001: elevator PM 59,09° geçer, gaz kanalı PM
    # 40,13° < 45° → nokta marj şartını GEÇMEZ (stabil, GM 100 dB).
    design = _structured_point_margins(result, gains, energy)
    assert design["ok"] is True and design["stable"] is True
    assert design["margin_ok"] is False
    assert design["gain_margin_db"] == pytest.approx(100.0)
    assert design["gain_margin_db_elevator"] == pytest.approx(100.0)
    assert design["gain_margin_db_throttle"] == pytest.approx(100.0)
    assert design["phase_margin_db_elevator"] == pytest.approx(59.09064347750639, abs=1e-6)
    assert design["phase_margin_db_throttle"] == pytest.approx(40.13066433765621, abs=1e-6)
    assert design["phase_margin_db"] == pytest.approx(design["phase_margin_db_throttle"])
    assert design["phase_margin_db"] < MARGIN_PM_MIN_DEG
    assert "speed_cap_active" in design and "vmax_kt" in design
    assert design["elevator_lpf_tau_s"] == pytest.approx(0.08)
    # fw_throttle_kp = 0.002 → gaz PM 53,34° ≥ 45° → nokta geçer.
    kp002 = {**gains, "fw_throttle_kp": 0.002}
    fixed = _structured_point_margins(result, kp002, energy)
    assert fixed["ok"] is True and fixed["margin_ok"] is True
    assert fixed["phase_margin_db_throttle"] == pytest.approx(53.3407332645601, abs=1e-6)
    assert fixed["phase_margin_db_elevator"] == pytest.approx(59.0906419829293, abs=1e-6)
    assert fixed["phase_margin_db"] == pytest.approx(fixed["phase_margin_db_throttle"])
    assert fixed["phase_margin_db"] >= MARGIN_PM_MIN_DEG
    # Blok özeti: structured etiketi, en dar nokta, worst_gm/worst_pm alias'ları.
    block = _structured_margins([result], gains, energy, points)
    assert block["method"] == "structured" and block["ok"] is False
    assert block["worst_phase_margin_deg"] == pytest.approx(40.13066433765621, abs=1e-6)
    assert block["worst_pm_deg"] == pytest.approx(block["worst_phase_margin_deg"])
    assert block["worst_gain_margin_db"] == pytest.approx(100.0)
    assert block["gain_margin_min_db"] == MARGIN_GM_MIN_DB
    assert block["phase_margin_min_deg"] == MARGIN_PM_MIN_DEG
    assert len(block["points"]) == 1 and block["points"][0]["ok"] is False
    assert block["points"][0]["point"] == "point_0"
    assert block["skipped_points"] == []
    # Onarım: gaz kanalı merdiveni — kp 0.001 → 0.0015 (2. deneme) yeter; PM 46,91° ≥ 45°.
    repaired = _repair_structured_gains(
        [result], gains, energy, points, base_margins=block
    )
    assert repaired["ok"] is True and repaired["trials"] == 2
    assert list(repaired["changed"].keys()) == ["fw_throttle_kp"]
    assert tuple(repaired["changed"]["fw_throttle_kp"]) == pytest.approx((0.001, 0.0015))
    assert repaired["gains"]["fw_throttle_kp"] == pytest.approx(0.0015)
    assert repaired["reason"] is None
    assert repaired["margins"]["ok"] is True
    assert repaired["margins"]["worst_phase_margin_deg"] == pytest.approx(
        46.91485475137446, abs=1e-6
    )
    assert repaired["margins"]["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    assert set(repaired["gains"]) == set(STRUCTURED_PARAMS)
    # base_margins verilmeden de aynı sonuç (kendi özetini hesaplar).
    repaired2 = _repair_structured_gains([result], gains, energy, points)
    assert repaired2["ok"] is True and repaired2["changed"] == repaired["changed"]
    # Zaten geçen marj → onarım denemesi yok.
    no_need = _repair_structured_gains(
        [result], kp002, energy, points, base_margins=_structured_margins([result], kp002, energy, points)
    )
    assert no_need["ok"] is True and no_need["trials"] == 0 and no_need["changed"] == {}
    # Doğrusallaştırma noktası yoksa onarım yapılamaz (açık Türkçe neden).
    empty = _repair_structured_gains([], gains, energy, points)
    assert empty["ok"] is False and empty["trials"] == 0 and empty["changed"] == {}
    assert "doğrusallaştırma noktası yok" in empty["reason"]


def test_fake_structured_selection_budget_pool_and_no_mutation(fake_sim) -> None:
    from px4_twin.controller import _LOOP_DEFAULTS

    fake = fake_sim(lqr_penalty=1.0)  # LQR cezalı → Aşama 1 (structured) seçilir
    plane = _aircraft()
    plane_before = copy.deepcopy(plane)
    base = _base_autopilot()
    base_before = copy.deepcopy(base)

    result = synthesize_autopilot(
        plane, base, seed=3, flight_fn=fake.flight, flight_workers=1
    )
    assert result["ok"] is True
    assert result["method"] == "structured"
    assert result["objective"]["selected"] == pytest.approx(result["stage1"]["objective"])
    assert result["objective"]["stage2"] > result["stage1"]["objective"]
    assert result["stage2"]["selected"] is False
    assert result["stage2"]["objective"] is not None
    assert any("LQR aynı havuzda Aşama 1'i geçemedi" in text for text in result["reasons"])
    assert "gain_schedule" not in result["autopilot_def"]
    # Girdi mutasyona uğramaz.
    assert plane == plane_before and base == base_before

    # Bütçe (W12.2 tam görev): Aşama 1 arama ≤ 220 (240 − 2·10 pay) + onarım 10
    # = 230 uçuş çağrısı; Aşama 2 LQR değerlendirmesi 10 (toplam 240 = bütçe).
    s1 = result["stage1"]
    s2 = result["stage2"]
    assert s1["segment_calls"] == 0 and s2["segment_calls"] == 0
    assert s1["flight_calls"] == 230
    assert s1["flight_call_budget"] == FLIGHT_CALL_BUDGET == 240
    assert s1["flight_workers"] == 1  # flight_fn verilince seri (süreç havuzu yok)
    assert s2["flight_calls"] == 10
    assert len(fake.flight_calls) == s1["flight_calls"] + s2["flight_calls"] == 240
    assert len(fake.flight_calls) <= FLIGHT_CALL_BUDGET

    # Havuz kimlikleri (W12.2): 10 tam görev senaryosu; tohum 1003.
    assert s1["tuning_scenario_seed"] == 1003
    pool_ids = [
        "m1003-000000", "m1003-000001", "m1003-000002", "m1003-000003",
        "m1003-000009", "m1003-000010", "m1003-000013", "m1003-000015",
        "m1003-000016", "m1003-000019",
    ]
    assert s1["tuning_pool"] == {
        "seed": 1003,
        "size": 10,
        "indices": [0, 1, 2, 3, 9, 10, 13, 15, 16, 19],
        "scenarios": pool_ids,
        "sensor_noise": ["m1003-000009", "m1003-000016"],
    }
    assert set(s1["flights"]) == {f"scenario_{i}" for i in range(10)}
    assert s1["segments"] == s1["flights"]
    for name, flight in s1["flights"].items():
        assert "wall_s" not in flight and "aircraft_variant" not in flight, name
    assert set(s1["scores"]) == {f"scenario_{i}" for i in range(10)}
    # stage1.scenarios: 10 kayıt, kind=full_mission, klon yok.
    assert [item["name"] for item in s1["scenarios"]] == [
        f"scenario_{i}" for i in range(10)
    ]
    assert [item["scenario_id"] for item in s1["scenarios"]] == pool_ids
    assert all(item["kind"] == "full_mission" for item in s1["scenarios"])
    assert all(item["cloned"] is False for item in s1["scenarios"])
    assert [item["pool_index"] for item in s1["scenarios"]] == [
        0, 1, 2, 3, 9, 10, 13, 15, 16, 19
    ]
    noisy = [item for item in s1["scenarios"] if item["sensor_noise"]]
    assert [item["scenario_id"] for item in noisy] == ["m1003-000009", "m1003-000016"]
    assert all(item["noise_onset_phase"] is not None for item in noisy)
    assert s1["scenarios"][0]["calm"] is True and s1["scenarios"][0]["fault_free"] is True
    assert "calm_fault_free" in s1["scenarios"][0]["classes"]
    # İlk on çağrı taban (base yapı) değerlendirmesi: 10 havuz senaryosu, tam görev.
    first_pool = fake.flight_calls[:10]
    assert [c["scenario_id"] for c in first_pool] == pool_ids
    assert all(c["aircraft_def"] == plane for c in fake.flight_calls)
    first_def = first_pool[0]["autopilot_def"]
    assert first_def["flare_authority"] == "twin"
    assert first_def["energy_guidance"]["mode"] == "w12"
    assert len(first_def["energy_guidance"]) == 38  # mode + 37 parametre (W12.2)
    for key in ENERGY_PARAMS:
        assert key in first_def["energy_guidance"]
    assert first_def["loop_structure"] == _LOOP_DEFAULTS  # base adayı ilk sırada

    # Yapı araması (W12.2): base + 7 güvenli alternatif = 8 aday, hepsi koşuldu.
    loop_search = s1["loop_search"]
    assert loop_search["slots"] == 7
    assert loop_search["available"] == list(LOOP_CANDIDATES)
    assert loop_search["selected"] == s1["loop_structure_id"] == "rate_pi+flare_hddot"
    assert s1["loop_structure"] == {
        "pitch_vertical": "direct",
        "pitch_rate": "pi",
        "flare": "sink_pi_hddot",
        "speed": "pi",
        "low_alt_guard": False,
    }
    candidate_ids = [item["id"] for item in loop_search["candidates"]]
    assert candidate_ids[0] == "base"
    assert len(candidate_ids) == 8 and set(candidate_ids) == set(LOOP_CANDIDATES)
    for item in loop_search["candidates"]:
        assert {"id", "structure", "objective", "full_successes", "pool_size",
                "go_around", "hard_landing", "crash", "no_touchdown_float",
                "other_failure", "scores", "ok", "loop_params"} <= set(item)
        assert item["pool_size"] == 10 and item["full_successes"] == 10
        assert item["go_around"] == item["hard_landing"] == item["crash"] == 0
    base_candidate = next(item for item in loop_search["candidates"] if item["id"] == "base")
    assert loop_search["base_objective"] == pytest.approx(base_candidate["objective"])
    assert s1["base_objective"] == pytest.approx(base_candidate["objective"])
    selected_candidate = next(
        item for item in loop_search["candidates"] if item["id"] == s1["loop_structure_id"]
    )
    # Yapı araması başlangıç değerleriyle en iyi yapıyı seçer; koordinat inişi
    # (enerji adımları) nesnel değeri daha da düşürür.
    assert selected_candidate["objective"] == pytest.approx(
        min(item["objective"] for item in loop_search["candidates"])
    )
    assert s1["objective"] <= selected_candidate["objective"] + 1e-9
    assert selected_candidate["structure"] == s1["loop_structure"]
    assert set(s1["loop_gains"]) == {"fw_pitch_rate_ki", "fw_flare_hddot_kp"}
    assert s1["loop_gains"]["fw_pitch_rate_ki"] == pytest.approx(0.06)
    assert s1["loop_gains"]["fw_flare_hddot_kp"] == pytest.approx(0.0012)
    assert s1["base_loop_gains"] == s1["loop_gains"]
    assert s1["full_successes"] == s1["base_full_successes"] == 10
    assert s1["full_rate"] == pytest.approx(1.0)
    assert s1["class_counts"]["full_success"] == 10
    assert all(
        s1["class_counts"][key] == 0
        for key in ("go_around", "hard_landing", "crash", "no_touchdown_float", "other_failure")
    )
    # Enerji koordinat inişi: kabul edilen adımlar (W12.2 ölçümü).
    assert s1["active_energy_guidance"]["flare_td_sink_fps"] == pytest.approx(1.75)
    assert s1["active_energy_guidance"]["p5_speed_margin_kt"] == pytest.approx(15.0)
    assert s1["active_energy_guidance"]["low_speed_thr_kp"] == pytest.approx(0.02)
    assert s1["active_energy_guidance"]["low_speed_thr_margin_kt"] == pytest.approx(15.0)
    accepted_params = [move["param"] for move in s1["accepted_moves"]]
    for key in (
        "flare_td_sink_fps", "p5_speed_margin_kt", "low_speed_thr_kp",
        "low_speed_thr_margin_kt", "repair:fw_throttle_ki",
    ):
        assert key in s1["improved"] and key in accepted_params

    # Aşama 1 marj onarımı: gaz kanalı PM 45°'nin altında → _repair_structured_gains
    # kp/ki merdiveniyle düzeltir (fw_throttle_ki 0.0004→0.0002, 9 deneme).
    repair = s1["margin_repair"]
    assert repair["attempted"] is True and repair["applied"] is True
    assert repair["margin_ok"] is True and repair["reason"] is None
    assert repair["trials"] == 9
    assert list(repair["changed"].keys()) == ["fw_throttle_ki"]
    assert tuple(repair["changed"]["fw_throttle_ki"]) == pytest.approx((0.0004, 0.0002))
    assert repair["segment_calls"] == 0 and repair["flight_calls"] == 10
    assert repair["budget_available"] is True
    assert s1["gains"]["fw_throttle_ki"] == pytest.approx(0.0002)
    assert result["autopilot_def"]["gains"]["fw_throttle_ki"] == pytest.approx(0.0002)
    assert repair["objective_before"] == pytest.approx(s1["objective"])
    assert repair["objective_after"] == pytest.approx(s1["objective"])
    assert repair["full_successes_before"] == repair["full_successes_after"] == 10
    # Seçilen yöntem structured → margins = structured bloğu (stage1_margins aynı);
    # LQR marjları ayrı blokta (stage2_margins, ok).
    s1m = result["stage1_margins"]
    s2m = result["stage2_margins"]
    assert result["margins"] == s1m
    assert result["margins"]["method"] == "structured"
    assert s1m["method"] == "structured" and s2m["method"] == "lqr"
    assert s1m["ok"] is True and s2m["ok"] is True
    assert result["margins"]["worst_gain_margin_db"] == pytest.approx(100.0)
    assert s1m["worst_phase_margin_deg"] == pytest.approx(54.552487913748124, abs=1e-6)
    assert s1m["worst_pm_deg"] == pytest.approx(s1m["worst_phase_margin_deg"])
    assert s1m["worst_gm_db"] == pytest.approx(100.0)
    assert s1m["worst_gain_margin_db"] >= MARGIN_GM_MIN_DB
    assert s1m["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    assert s1m["gain_margin_min_db"] == MARGIN_GM_MIN_DB
    assert s1m["phase_margin_min_deg"] == MARGIN_PM_MIN_DEG
    assert s2m["worst_phase_margin_deg"] == pytest.approx(75.4635710302294, abs=1e-6)
    assert len(s1m["points"]) == 5 and s1m["skipped_points"] == []
    point0 = s1m["points"][0]
    assert point0["point"] == "point_0" and point0["alt_ft"] == 8000.0
    assert point0["vc_kt"] == 300.0 and point0["ok"] is True and point0["stable"] is True
    # Kanal başına: elevator PM 59,09°, gaz (throttle) PM 54,58° → nokta marjı
    # en dar kanal (gaz) = 54,58° ≥ 45°; iki kanalın kazanç marjı da 100 dB.
    assert point0["phase_margin_db_elevator"] == pytest.approx(59.09064349673518, abs=1e-6)
    assert point0["phase_margin_db_throttle"] == pytest.approx(54.580663796445734, abs=1e-6)
    assert point0["phase_margin_db"] == pytest.approx(point0["phase_margin_db_throttle"])
    assert point0["gain_margin_db"] == pytest.approx(100.0)
    assert point0["gain_margin_db_elevator"] == pytest.approx(100.0)
    assert point0["gain_margin_db_throttle"] == pytest.approx(100.0)
    # Aşama 2: 5 nokta, marjlar geçer, LQR tasarımı 5 noktada ok (ama seçilmedi).
    assert len(fake.linear_calls) == 1
    assert fake.linear_calls[0]["points"] == [dict(point) for point in LINEAR_POINTS]
    assert len(s2m["points"]) == 5 and s2m["skipped_points"] == []
    assert s2m["points"][0]["ok"] is True and s2m["points"][0]["stable"] is True
    assert s2m["points"][0]["gain_margin_db"] == pytest.approx(100.0)
    assert s2m["points"][0]["phase_margin_db"] == pytest.approx(75.4635710302294, abs=1e-6)
    assert s2m["points"][0]["phase_margin_db_throttle"] == pytest.approx(
        s2m["points"][0]["phase_margin_db"]
    )
    assert result["stage2"]["points_ok"] == 5 and result["stage2"]["points_total"] == 5
    assert len(result["trim_points"]) == 5
    assert result["trim_points"][0]["alt_ft"] == 8000.0
    assert result["trim_points"][0]["vc_kt"] == 300.0
    assert result["trim_points"][0]["trim"]["theta_deg"] == 2.5
    assert "modes" not in result["trim_points"][0]
    # Çıktı şekli (W12.2: + loop_structure/loop_gains/loop_search).
    for key in ("ok", "autopilot_def", "method", "margins", "trim_points", "reasons",
                "stage1", "stage2", "objective", "elapsed_s",
                "stage1_margins", "stage2_margins"):
        assert key in result, key
    assert result["elapsed_s"] >= 0.0
    assert isinstance(json.dumps(result), str)
    # Çıktı autopilot_def şemasından geçer (loop_structure + eg + flare_authority).
    assert _autopilot_schema_errors(result["autopilot_def"]) == []
    # Taban tavırlar korunur; flare_authority twin yazılır; yapı bloğu seçilen yapıdır.
    out_def = result["autopilot_def"]
    assert out_def["name"] == base["name"] and out_def["generation"] == base["generation"]
    assert out_def["flare_authority"] == "twin"
    assert out_def["energy_guidance"]["mode"] == "w12"
    assert out_def["loop_structure"] == s1["loop_structure"]
    for key, value in s1["loop_gains"].items():
        assert out_def["gains"][key] == pytest.approx(value)
    # Tüm kazanımlar sonlu ve mevcut; 14 yapısal parametre stage1'de raporlanır.
    assert set(s1["gains"]) == set(STRUCTURED_PARAMS)
    assert s1["objective"] <= s1["base_objective"] + 1e-9


def test_fake_lqr_selected_when_beats_stage1(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=-5.0)  # LQR adayı aynı havuzda Aşama 1'i kesin geçer
    result = synthesize_autopilot(
        _aircraft(), _base_autopilot(), seed=3, flight_fn=fake.flight, flight_workers=1
    )
    assert result["ok"] is True
    assert result["method"] == "lqr"
    assert result["stage2"]["selected"] is True
    assert result["objective"]["selected"] == pytest.approx(result["stage2"]["objective"])
    assert result["objective"]["stage2"] < result["stage1"]["objective"]
    assert "LQR aynı havuzda Aşama 1'i geçti" in result["stage2"]["reason"]
    out_def = result["autopilot_def"]
    schedule = out_def["gain_schedule"]
    assert set(schedule) == {"tecs", "point_0", "point_1", "point_2", "point_3", "point_4"}
    assert schedule["point_0"]["alt_ft"] == 8000.0 and schedule["point_0"]["vc_kt"] == 300.0
    assert schedule["point_4"]["alt_ft"] == 500.0 and schedule["point_4"]["vc_kt"] == 160.0
    for key in ("k_alt", "k_edot", "k_dist_p", "k_dist_i", "gain_margin_db", "phase_margin_db",
                "trim_theta_rad", "trim_elevator", "trim_throttle"):
        assert key in schedule["point_0"], key
    for name, block in schedule.items():
        assert isinstance(block, dict) and block
        assert all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in block.values()
        ), name
    assert out_def["architecture"] == "px4_cascaded_pid_tecs_lqr"
    assert [block["id"] for block in out_def["fcs_blocks"]] == [
        "tecs_energy_guidance",
        "lqr_gain_schedule",
        "flare_servo",
    ]
    assert out_def["flare_authority"] == "twin"
    assert _autopilot_schema_errors(out_def) == []
    # LQR değerlendirmesi tam görev havuzunda 10 uçuş çağrısıdır (W12.2);
    # parça çağrısı yoktur (segment_calls == 0).
    assert result["stage2"]["segment_calls"] == 0
    assert result["stage2"]["flight_calls"] == 10
    assert result["stage1"]["segment_calls"] == 0
    assert len(fake.flight_calls) == result["stage1"]["flight_calls"] + 10 == 240
    assert result["autopilot_def"]["loop_structure"] == result["stage1"]["loop_structure"]
    assert result["objective"]["stage2"] < result["stage1"]["objective"]
    # Seçilen yöntem lqr → margins = LQR bloğu; stage1_margins structured ayrı kalır.
    assert result["margins"] == result["stage2_margins"]
    assert result["margins"]["method"] == "lqr"
    assert result["stage1_margins"]["method"] == "structured"
    assert result["stage1_margins"]["ok"] is True
    assert result["stage2_margins"]["worst_phase_margin_deg"] == pytest.approx(
        75.4635710302294, abs=1e-6
    )
    assert result["margins"]["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    assert result["margins"]["worst_gain_margin_db"] >= MARGIN_GM_MIN_DB


def test_fake_lqr_not_selected_when_margins_fail(fake_sim) -> None:
    """W12.1 anlamı: unstable A'da LQR marjı düşer → structured seçilir, ok=True."""
    fake = fake_sim(lqr_penalty=-5.0, unstable=True)  # LQR marj şartı geçmez
    result = synthesize_autopilot(
        _aircraft(), _base_autopilot(), seed=3, flight_fn=fake.flight, flight_workers=1
    )
    # LQR elenir ama yapısal (structured) otopilot marjları geçer → sentez BAŞARILI.
    assert result["ok"] is True
    assert result["method"] == "structured"
    assert result["stage2"]["selected"] is False
    assert result["stage2"]["margin_ok"] is False
    assert result["stage2"]["objective"] is None  # marj geçmeyince LQR koşulmaz
    assert result["objective"]["selected"] == pytest.approx(result["stage1"]["objective"])
    assert result["objective"]["stage2"] is None
    # Seçilen yöntemin marjları (structured): tüm noktalar geçer, en dar PM 46,18°.
    assert result["margins"] == result["stage1_margins"]
    assert result["margins"]["method"] == "structured"
    assert result["margins"]["ok"] is True
    assert len(result["margins"]["points"]) == 5
    assert all(point["ok"] for point in result["margins"]["points"])
    assert result["margins"]["worst_gain_margin_db"] == pytest.approx(100.0)
    assert result["margins"]["worst_phase_margin_deg"] == pytest.approx(
        46.18354260630909, abs=1e-6
    )
    assert result["margins"]["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    # LQR marjları ayrı blokta ve ŞARTI GEÇMİYOR (GM −8,17 dB < 6 dB).
    s2m = result["stage2_margins"]
    assert s2m["method"] == "lqr" and s2m["ok"] is False
    assert len(s2m["points"]) == 5
    assert all(not point["ok"] for point in s2m["points"])
    assert s2m["worst_gain_margin_db"] == pytest.approx(-8.171604950699379, abs=1e-6)
    assert s2m["worst_gain_margin_db"] < MARGIN_GM_MIN_DB
    assert result["stage2"]["points_ok"] == 5 and result["stage2"]["points_total"] == 5
    assert "gain_schedule" not in result["autopilot_def"]
    assert result["autopilot_def"]["energy_guidance"]["mode"] == "w12"
    assert any(
        "marj şartı geçmedi" in text.lower() for text in result["reasons"]
    ), result["reasons"]
    assert "Marj şartı geçmedi; LQR seçilmedi" in result["stage2"]["reason"]
    assert result["stage2"]["flight_calls"] == 0
    assert result["stage1"]["segment_calls"] == 0
    assert len(fake.flight_calls) == result["stage1"]["flight_calls"]  # Aşama 2 uçuş çağrısı yok


def test_fake_linearize_all_points_fail_gives_ok_false(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=-5.0, linear_ok=False)
    result = synthesize_autopilot(
        _aircraft(), _base_autopilot(), seed=2, flight_fn=fake.flight, flight_workers=1
    )
    assert result["ok"] is False
    assert result["method"] == "structured"
    assert result["margins"]["ok"] is False
    assert result["margins"]["points"] == []
    assert result["margins"]["worst_gain_margin_db"] is None
    assert result["trim_points"] and all(point["ok"] is False for point in result["trim_points"])
    assert result["stage2"]["attempted"] is True
    assert result["stage2"]["points_ok"] == 0 and result["stage2"]["points_total"] == 5
    assert result["stage2"]["selected"] is False
    assert any("hiçbir noktada geçerli LQR tasarımı yapılamadı" in text for text in result["reasons"])
    # Tam görev uçuşları yine yapıldı (Aşama 1 structured sonuç döner); LQR uçuşu yok.
    assert result["stage1"]["segment_calls"] == 0
    assert 10 <= result["stage1"]["flight_calls"] <= FLIGHT_CALL_BUDGET
    assert result["stage2"]["flight_calls"] == 0
    assert len(fake.flight_calls) == result["stage1"]["flight_calls"]
    assert result["autopilot_def"]["energy_guidance"]["mode"] == "w12"


def test_fake_partial_linearize_failure_skips_point(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=-5.0, fail_first_point=True)
    result = synthesize_autopilot(
        _aircraft(), _base_autopilot(), seed=2, flight_fn=fake.flight, flight_workers=1
    )
    assert result["method"] == "lqr"  # kalan 4 nokta marjları geçer
    assert result["ok"] is True
    assert len(result["margins"]["points"]) == 4
    assert len(result["margins"]["skipped_points"]) == 1
    assert result["margins"]["skipped_points"][0]["point"] == "point_0"
    schedule = result["autopilot_def"]["gain_schedule"]
    assert "point_0" not in schedule
    assert set(schedule) == {"tecs", "point_1", "point_2", "point_3", "point_4"}


def test_fake_determinism_and_seed_effect(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=-5.0)
    plane = _aircraft()
    base = _base_autopilot()
    # flight_workers=8 olsa bile flight_fn enjeksiyonunda seri (1 işçi) koşulur.
    first = synthesize_autopilot(
        plane, base, seed=3, flight_fn=fake.flight, flight_workers=8
    )
    assert first["stage1"]["flight_workers"] == 1
    second = synthesize_autopilot(
        plane, base, seed=3, flight_fn=fake.flight, flight_workers=1
    )
    assert _strip_timing(first) == _strip_timing(second)
    assert first["autopilot_def"] == second["autopilot_def"]
    # Farklı tohum: ayar havuzu tohumu değişir (1003 → 1008) ve arama yönleri değişebilir.
    other = synthesize_autopilot(
        plane, base, seed=8, flight_fn=fake.flight, flight_workers=1
    )
    assert first["stage1"]["tuning_scenario_seed"] == 1003
    assert other["stage1"]["tuning_scenario_seed"] == 1008
    assert other["stage1"]["tuning_pool"]["seed"] == 1008
    assert other["stage1"]["tuning_pool"]["scenarios"][0].startswith("m1008-")
    assert other["stage1"]["tuning_pool"]["size"] == 10
    # Farklı uçak tanımı + farklı tohum: sentez girdiye duyarlı (uçuş çağrıları yeni tanım).
    plane2 = copy.deepcopy(plane)
    plane2["geometry"]["wingspan_m"] = 18.6
    before = len(fake.flight_calls)
    r_plane = synthesize_autopilot(
        plane2, base, seed=3, flight_fn=fake.flight, flight_workers=1
    )
    assert r_plane["ok"] is True
    new_calls = fake.flight_calls[before:]
    assert len(new_calls) == r_plane["stage1"]["flight_calls"] + r_plane["stage2"]["flight_calls"]
    assert new_calls and all(
        call["aircraft_def"]["geometry"]["wingspan_m"] == 18.6 for call in new_calls
    )


def test_fake_weights_passed_into_objective_and_custom_weight(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=1.0)
    result = synthesize_autopilot(
        _aircraft(),
        _base_autopilot(),
        weights={"td_speed_error_kt": 0.0, "fuel_per_nm_kg": 1.0},
        seed=1,
        flight_fn=fake.flight,
        flight_workers=1,
    )
    assert result["objective"]["weights"]["td_speed_error_kt"] == 0.0
    assert result["objective"]["weights"]["fuel_per_nm_kg"] == 1.0
    assert result["objective"]["weights"]["sink_rate_ms"] == DEFAULT_WEIGHTS["sink_rate_ms"]
    assert result["ok"] is True
    # Tohum 1 → senaryo tohumu 1001; havuz 10 tam görev senaryosu.
    assert result["stage1"]["tuning_scenario_seed"] == 1001
    assert result["stage1"]["tuning_pool"]["seed"] == 1001
    assert result["stage1"]["tuning_pool"]["size"] == 10
    assert result["stage1"]["tuning_pool"]["scenarios"][0].startswith("m1001-")


# ------------------------------------------------------------------ gerçek doğrusallaştırma (1 nokta)


@pytest.mark.sim
def test_sim_real_linearize_one_point_margins() -> None:
    """Gerçek ``linearize_aircraft`` (1 nokta) → LQR tasarımı + marj şartı."""
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.linear import linearize_aircraft

    point = {"alt_ft": 8000.0, "vc_kt": 300.0}
    results = linearize_aircraft(default_aircraft_definition().to_dict(), [point])
    assert len(results) == 1 and results[0]["ok"] is True, results[0].get("reason")
    stage1_gains = {
        key: float(DEFAULT_AUTOPILOT_DEF["gains"][key]) for key in STRUCTURED_PARAMS
    }
    design = _lqr_for_point(results[0], stage1_gains)
    assert design["ok"] is True, design.get("reason")
    assert design["stable"] is True
    assert design["gain_margin_db"] >= MARGIN_GM_MIN_DB
    assert design["phase_margin_db"] >= MARGIN_PM_MIN_DEG
    assert design["margin_ok"] is True
    block = design["block"]
    assert block["k_alt"] > 0.0
    assert block["k_dist_p"] > 0.0
    assert block["k_edot"] > 0.0
    assert all(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        for value in block.values()
    )


@pytest.mark.sim
def test_sim_structured_point_margins_throttle_pm_and_repair() -> None:
    """W12.1 gerçek nokta: varsayılan gaz PM < 45° → onarım; kp=0.002 → PM ≥ 45°."""
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition
    from px4_twin.controller import _EG_DEFAULTS
    from runner_jsbsim.linear import linearize_aircraft

    plane = default_aircraft_definition().to_dict()
    point = {"alt_ft": 8000.0, "vc_kt": 300.0}
    result = linearize_aircraft(plane, [point])[0]
    assert result["ok"] is True, result.get("reason")
    gains = {key: float(DEFAULT_AUTOPILOT_DEF["gains"][key]) for key in STRUCTURED_PARAMS}
    energy = {key: float(value) for key, value in _EG_DEFAULTS.items()}
    # Varsayılan fw_throttle_kp=0.001: gaz kanalı PM ~33,7° < 45° → marj şartı geçmez.
    base_design = _structured_point_margins(result, gains, energy)
    assert base_design["ok"] is True and base_design["stable"] is True
    assert base_design["margin_ok"] is False
    assert base_design["phase_margin_db"] == pytest.approx(
        base_design["phase_margin_db_throttle"]
    )
    assert base_design["phase_margin_db_throttle"] == pytest.approx(33.699, abs=0.05)
    assert base_design["phase_margin_db"] < MARGIN_PM_MIN_DEG
    assert base_design["phase_margin_db_elevator"] >= MARGIN_PM_MIN_DEG
    assert base_design["gain_margin_db"] >= MARGIN_GM_MIN_DB
    base_block = _structured_margins([result], gains, energy, [point])
    assert base_block["ok"] is False and base_block["method"] == "structured"
    assert base_block["worst_phase_margin_deg"] < MARGIN_PM_MIN_DEG
    # Onarım (gaz kanalı merdiveni): ilk geçen aday ≥ 45° PM verir.
    repaired = _repair_structured_gains(
        [result], gains, energy, [point], base_margins=base_block
    )
    assert repaired["ok"] is True and repaired["trials"] >= 1 and repaired["changed"]
    assert repaired["margins"]["ok"] is True
    assert repaired["margins"]["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    assert repaired["margins"]["worst_gain_margin_db"] >= MARGIN_GM_MIN_DB
    assert repaired["margins"]["worst_phase_margin_deg"] > base_block["worst_phase_margin_deg"]
    # fw_throttle_kp = 0.002 doğrudan geçer: gaz PM ~53,1° ≥ 45°, elevator ~103°.
    kp002 = {**gains, "fw_throttle_kp": 0.002}
    fixed = _structured_point_margins(result, kp002, energy)
    assert fixed["ok"] is True and fixed["margin_ok"] is True
    assert fixed["phase_margin_db_throttle"] == pytest.approx(53.132, abs=0.05)
    assert fixed["phase_margin_db_throttle"] >= MARGIN_PM_MIN_DEG
    assert fixed["phase_margin_db_elevator"] >= MARGIN_PM_MIN_DEG
    assert fixed["gain_margin_db"] >= MARGIN_GM_MIN_DB


# ------------------------------------------------------------------ gerçek sentez (ağır: ~127 s)


@pytest.mark.slow
@pytest.mark.sim
def test_real_synthesis_default_aircraft_seed0() -> None:
    """Gerçek ``synthesize_autopilot`` (varsayılan uçak, seed=0) + 2 sentez uçuşu.

    W12.2: tam görev sentezi ~6–7 dk (timeout 900 s); 8 yapı adayı + koordinat
    inişi + marj onarımı + LQR değerlendirmesi tam görev havuzunda koşar.
    """
    pytest.importorskip("jsbsim")
    pytest.importorskip("aerosandbox")
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.segments import run_segment
    from scenarios.mission import gen_mission_scenarios

    plane = default_aircraft_definition().to_dict()
    plane_before = copy.deepcopy(plane)
    base = _base_autopilot()
    result = synthesize_autopilot(plane, base, seed=0)
    assert plane == plane_before  # girdi mutasyona uğramaz

    assert result["ok"] is True, result["reasons"]
    assert result["method"] in ("structured", "lqr")
    margins = result["margins"]
    assert margins["ok"] is True
    assert margins["worst_gain_margin_db"] >= MARGIN_GM_MIN_DB
    assert margins["worst_phase_margin_deg"] >= MARGIN_PM_MIN_DEG
    assert len(margins["points"]) == 5
    s1 = result["stage1"]
    s2 = result["stage2"]
    assert s1["segment_calls"] == 0 and s2["segment_calls"] == 0
    assert 10 <= s1["flight_calls"] <= FLIGHT_CALL_BUDGET == 240
    assert s1["flight_call_budget"] == 240
    assert s2["flight_calls"] in (0, 10)
    assert s1["tuning_scenario_seed"] == 1000
    pool_ids = [
        "m1000-000000", "m1000-000001", "m1000-000003", "m1000-000004",
        "m1000-000005", "m1000-000010", "m1000-000014", "m1000-000016",
        "m1000-000017", "m1000-000018",
    ]
    assert s1["tuning_pool"]["seed"] == 1000
    assert s1["tuning_pool"]["size"] == 10
    assert s1["tuning_pool"]["indices"] == [0, 1, 3, 4, 5, 10, 14, 16, 17, 18]
    assert s1["tuning_pool"]["scenarios"] == pool_ids
    assert s1["tuning_pool"]["sensor_noise"] == ["m1000-000004", "m1000-000018"]
    assert [item["name"] for item in s1["scenarios"]] == [
        f"scenario_{i}" for i in range(10)
    ]
    assert [item["scenario_id"] for item in s1["scenarios"]] == pool_ids
    assert all(item["kind"] == "full_mission" for item in s1["scenarios"])
    assert "loop_search" in s1 and s1["loop_search"]["candidates"][0]["id"] == "base"
    assert s1["loop_search"]["selected"] == s1["loop_structure_id"]
    assert isinstance(s1["loop_structure"], dict) and s1["loop_structure"]
    assert set(s1["loop_gains"]) <= set(LOOP_PARAMS)
    assert "margin_repair" in s1
    assert result["stage1_margins"]["method"] == "structured"
    assert result["stage2_margins"]["method"] == "lqr"
    assert result["margins"]["method"] == result["method"]
    assert len(result["trim_points"]) == 5
    assert all(point["ok"] for point in result["trim_points"])
    assert result["elapsed_s"] < 900.0

    out_def = result["autopilot_def"]
    assert out_def["flare_authority"] == "twin"
    assert out_def["energy_guidance"]["mode"] == "w12"
    assert len(out_def["energy_guidance"]) == 38
    for key in ENERGY_PARAMS:
        assert key in out_def["energy_guidance"]
    assert out_def["loop_structure"] == s1["loop_structure"]
    assert _autopilot_schema_errors(out_def) == []
    if result["method"] == "lqr":
        assert "gain_schedule" in out_def and s2["selected"] is True
    else:
        assert "gain_schedule" not in out_def
        assert s2 is not None and s2["selected"] is False

    # Sentezli otopilotla 2 gerçek parça: flare (hızlı) + descent (faz 3→5, ~2 s).
    scenario = gen_mission_scenarios(1, seed=44)[0]
    flare = run_segment("flare", scenario, out_def, plane)
    assert flare["ok"] is True and flare["touchdown"] is True
    assert flare["td_speed_error_kt"] is not None
    assert flare["sink_rate_ms"] is not None and flare["max_g_land"] is not None
    descent = run_segment("descent", scenario, out_def, plane)
    assert descent["ok"] is True and descent["touchdown"] is True
    assert descent["td_speed_error_kt"] is not None
    assert descent["sink_rate_ms"] is not None and descent["sink_rate_ms"] >= 0.0
    assert descent["max_g_land"] is not None and descent["max_g_land"] > 0.0
    assert descent["fuel_used_kg"] > 0.0 and descent["distance_nm"] > 0.0
    # Temas hızı hedefi (150 kt) sentezli otopilotla parça üzerinde ±25 kt içinde.
    assert abs(descent["td_speed_error_kt"]) <= 25.0, descent["td_speed_error_kt"]
