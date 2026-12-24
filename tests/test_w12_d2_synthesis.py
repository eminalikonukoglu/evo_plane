"""W12 D2 A2 — otopilot sentezi (``px4_twin/synthesis.py``).

Kapsam:

* hızlı birim testleri (sahte ``run_segment`` / ``linearize_aircraft``):
  çıktı şekli/şema/anahtarlar, determinizm, bütçe (≤ 108 parça çağrısı; arama
  102 + marj onarımı 6) ve ayar havuzu kimlikleri (W12.1: 6 parça — 3
  descent + 3 flare, ``sensor_noise`` senaryoları dâhil; ``gen_mission_scenarios(20,
  seed=1000 + seed mod 1000)``; seed 3'te klon ``m1003-900003``), LQR seçim
  kuralı (iyi LQR → ``lqr``; kötü LQR → ``structured``; kararsız modelde LQR
  marjı düşer ama yapısal otopilot marjları geçer → ``structured`` seçilir,
  ``ok=True``), marj blokları (``margins`` seçilen yöntemin; ``stage1_margins``
  structured + ``stage2_margins`` LQR ayrı), ``_structured_point_margins`` /
  ``_repair_structured_gains`` (gaz kanalı PM < 45° → onarım kp 0.001→0.0015),
  doğrusallaştırma hattı (5 nokta, kısmi nokta hatası), ``weights`` doğrulama,
  ``_segment_score`` (+``hard_landing`` cezası 25: ``max_g_land > 3.0``) /
  ``_SegmentEvaluator`` önbellek / ``_merge_weights``,
* ``@pytest.mark.sim`` gerçek ``linearize_aircraft`` ile 1 nokta marj testi
  (GM ≥ 6 dB, PM ≥ 45°) + yapısal otopilot marjı (``fw_throttle_kp=0.002`` →
  gaz PM ≥ 45°),
* ``@pytest.mark.slow`` + ``@pytest.mark.sim`` gerçek ``synthesize_autopilot``
  (varsayılan uçak, seed=0; W12.1 ~127 s) — yalnız ``-m slow`` ya da açık seçimle.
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
    HARD_LANDING_MAX_G,
    LINEAR_POINTS,
    MARGIN_GM_MIN_DB,
    MARGIN_PM_MIN_DEG,
    SEGMENT_CALL_BUDGET,
    STRUCTURED_PARAMS,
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
    """Sahte ``run_segment`` + ``linearize_aircraft`` (monkeypatch ile enjekte)."""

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
        self.segment_calls: list[dict[str, Any]] = []
        self.linear_calls: list[dict[str, Any]] = []

    def run_segment(
        self, kind: str, scenario: dict[str, Any], autopilot_def: dict[str, Any], aircraft_def: dict[str, Any]
    ) -> dict[str, Any]:
        self.segment_calls.append(
            {
                "kind": kind,
                "scenario_id": scenario.get("scenario_id"),
                "autopilot_def": copy.deepcopy(autopilot_def),
                "aircraft_def": copy.deepcopy(aircraft_def),
            }
        )
        gains = autopilot_def["gains"]
        eg = autopilot_def.get("energy_guidance") or {}
        has_schedule = "gain_schedule" in autopilot_def
        if kind == "descent":
            cost = abs(gains["fw_pitch_alt_kp"] - 0.00060) / 0.0001 + abs(
                float(eg.get("speed_cap_max_rad", 0.06)) - 0.04
            ) / 0.01
        else:
            cost = abs(gains["fw_flare_pitch_engage_agl_ft"] - 60.0) / 10.0 + abs(
                gains["fw_flare_pitch_kp"] - 5.5
            )
        if has_schedule:
            cost += self.lqr_penalty  # negatif = LQR adayı daha iyi
        okout = autopilot_def.get("flare_authority") == "twin"
        return {
            "ok": True,
            "outcome_ok": okout,
            "touchdown": True,
            "crashed": False,
            "td_speed_error_kt": 8.0 + cost,
            "sink_rate_ms": 1.0 + 0.01 * cost,
            "speed_track_rms_kt": 10.0 + cost,
            "alt_track_rms_ft": 50.0 + cost,
            "control_saturation_frac": 0.05,
            "elapsed_s": 123.456,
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
    """Sahte sim enjekte eden fabrika: ``fake_sim(...) -> FakeSim``."""
    import runner_jsbsim.linear as linear_mod
    import runner_jsbsim.segments as segments_mod

    def install(**kwargs: Any) -> FakeSim:
        fake = FakeSim(**kwargs)
        monkeypatch.setattr(segments_mod, "run_segment", fake.run_segment)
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
    # W12.1: parça çağrısı bütçesi 96 → 108 (arama 102 + marj onarımı 6).
    assert SEGMENT_CALL_BUDGET == 108
    assert MARGIN_GM_MIN_DB == 6.0 and MARGIN_PM_MIN_DEG == 45.0
    assert len(STRUCTURED_PARAMS) == 14 and len(set(STRUCTURED_PARAMS)) == 14
    # W12.1: ENERGY_PARAMS 11 → 13 (flare_td_sink_fps, p5_speed_margin_kt eklendi).
    assert len(ENERGY_PARAMS) == 13 and len(set(ENERGY_PARAMS)) == 13
    for key in (
        "flare_td_sink_fps",
        "p5_speed_margin_kt",
        "flare_sched_agl_ft",
        "flare_sched_agl_lo_ft",
        "flare_sink_fps",
        "flare_engage_agl_ft",
        "flare_hold_kp",
        "flare_hold_ki",
    ):
        assert key in ENERGY_PARAMS, key
    # Enerji parametreleri controller varsayılanlarında tanımlı.
    from px4_twin.controller import _EG_DEFAULTS

    for key in ENERGY_PARAMS:
        assert key in _EG_DEFAULTS
    assert len(LINEAR_POINTS) == 5
    assert LINEAR_POINTS[0] == {"alt_ft": 8000.0, "vc_kt": 300.0}
    assert LINEAR_POINTS[-1] == {"alt_ft": 500.0, "vc_kt": 160.0}
    # W12.1: DEFAULT_WEIGHTS'a hard_landing (25.0) cezası eklendi.
    assert set(DEFAULT_WEIGHTS) == {
        "td_speed_error_kt",
        "sink_rate_ms",
        "speed_track_rms_kt",
        "alt_track_rms_ft",
        "control_saturation_frac",
        "outcome_fail",
        "no_touchdown",
        "hard_landing",
    }
    assert DEFAULT_WEIGHTS["hard_landing"] == pytest.approx(25.0)


def test_scenario_seed_mapping_and_tuning_pool_identities() -> None:
    assert _scenario_seed(0) == 1000
    assert _scenario_seed(5) == 1005
    assert _scenario_seed(999) == 1999
    assert _scenario_seed(1000) == 1000
    assert _scenario_seed(1234) == 1234
    assert _scenario_seed(-1) == 1999
    # W12.1: ayar havuzu 6 parça — 2 sabit descent + 1 sensor_noise descent +
    # 2 sabit flare + 1 kalan en güçlü sensor_noise flare (seed 5 → 1005).
    descents, flares = _tuning_pool(5)
    assert [item["scenario_id"] for item in descents] == [
        "m1005-000003", "m1005-000004", "m1005-000019",
    ]
    assert [item["scenario_id"] for item in flares] == [
        "m1005-000004", "m1005-000010", "m1005-000009",
    ]
    assert descents[2]["failure"]["type"] == "sensor_noise"
    assert flares[2]["failure"]["type"] == "sensor_noise"
    assert descents[0]["scenario_id"] not in {item["scenario_id"] for item in descents[1:]}
    # Seed 0 → 1000: descent [3, 4, 9]; flare [4, 10, 11].
    d0, f0 = _tuning_pool(0)
    assert [item["scenario_id"] for item in d0] == [
        "m1000-000003", "m1000-000004", "m1000-000009",
    ]
    assert [item["scenario_id"] for item in f0] == [
        "m1000-000004", "m1000-000010", "m1000-000011",
    ]
    # Seed 3 → 1003: havuzda uygun sensor_noise descent yok → klon yolu:
    # m1003-900003 (sensor_noise / approach / 0.6; kaynak m1003-000003).
    d3, f3 = _tuning_pool(3)
    assert [item["scenario_id"] for item in d3] == [
        "m1003-000003", "m1003-000004", "m1003-900003",
    ]
    assert [item["scenario_id"] for item in f3] == [
        "m1003-000004", "m1003-000010", "m1003-000009",
    ]
    clone = d3[2]
    assert clone["failure"] == {
        "type": "sensor_noise", "onset_phase": "approach", "severity": 0.6,
    }
    assert clone["seed"] == 1003 and clone["mass_kg"] == pytest.approx(12000.0)
    meta = _pool_scenarios_meta(d3, f3, 1003)
    assert [m["name"] for m in meta] == [
        "descent_0", "descent_1", "descent_2", "flare_0", "flare_1", "flare_2",
    ]
    clone_meta = meta[2]
    assert clone_meta["scenario_id"] == "m1003-900003"
    assert clone_meta["cloned"] is True and clone_meta["pool_index"] is None
    assert clone_meta["sensor_noise"] is True
    assert clone_meta["noise_onset_phase"] == "approach"
    assert clone_meta["noise_severity"] == pytest.approx(0.6)
    assert all(m["cloned"] is False for m in meta if m["name"] != "descent_2")
    assert [m["scenario_id"] for m in descents] != [
        item["scenario_id"] for item in d0
    ]
    # Ayar havuzu 1000–1999 bandındadır (kabul havuzu 44/145/1100'den ayrı).
    for seed in (0, 5, 44, 145, 999):
        assert 1000 <= _scenario_seed(seed) <= 1999


def test_merge_weights_valid_and_invalid() -> None:
    assert _merge_weights(None) == DEFAULT_WEIGHTS
    merged = _merge_weights({"td_speed_error_kt": 2, "fuel_per_nm_kg": 0.5, "sink_rate_ms": 0})
    assert merged["td_speed_error_kt"] == 2.0
    assert merged["fuel_per_nm_kg"] == 0.5
    assert merged["sink_rate_ms"] == 0.0
    assert merged["outcome_fail"] == DEFAULT_WEIGHTS["outcome_fail"]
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
    weights = dict(DEFAULT_WEIGHTS)
    good = {
        "ok": True,
        "outcome_ok": True,
        "touchdown": True,
        "crashed": False,
        "td_speed_error_kt": -4.0,
        "sink_rate_ms": 1.0,
        "speed_track_rms_kt": 10.0,
        "alt_track_rms_ft": 100.0,
        "control_saturation_frac": 0.1,
    }
    score, ok = _segment_score(good, weights)
    assert ok is True
    assert score == pytest.approx(4.0 + 3.0 + 2.0 + 0.5 + 0.2)
    # İşaret mutlak değerle girer.
    plus_sign = {**good, "td_speed_error_kt": 4.0}
    assert _segment_score(plus_sign, weights)[0] == pytest.approx(score)
    # outcome_ok False → outcome_fail cezası (+25).
    failed = {**good, "outcome_ok": False}
    assert _segment_score(failed, weights)[0] == pytest.approx(score + 25.0)
    assert _segment_score(failed, weights)[1] is False
    # temas yok / kaza → no_touchdown cezası (+60).
    no_td = {**good, "touchdown": False}
    assert _segment_score(no_td, weights)[0] == pytest.approx(score + 60.0)
    crashed = {**good, "crashed": True}
    assert _segment_score(crashed, weights)[0] == pytest.approx(score + 60.0)
    # Kullanıcı ağırlığı ek alana uygulanır (ör. fuel_per_nm_kg); None metrik atlanır.
    custom = _merge_weights({"fuel_per_nm_kg": 2.0, "td_speed_error_kt": 0.0})
    rich = {**good, "fuel_per_nm_kg": 1.5}
    score_custom, _ = _segment_score(rich, custom)
    assert score_custom == pytest.approx(
        3.0 * 1.0 + 0.2 * 10.0 + 0.005 * 100.0 + 2.0 * 0.1 + 2.0 * 1.5
    )
    # W12.1: hard_landing cezası — max_g_land > HARD_LANDING_MAX_G (3.0) → +25
    # (DEFAULT_WEIGHTS["hard_landing"] = 25.0; outcome_fail'ten AYRI, sensor_noise
    # parçaları dâhil tüm parçalara aynı ağırlıkla).
    assert HARD_LANDING_MAX_G == pytest.approx(3.0)
    hard = {**good, "max_g_land": 3.2}
    assert _segment_score(hard, weights)[0] == pytest.approx(score + 25.0)
    assert _segment_score(hard, weights)[1] is True
    assert _segment_score({**good, "max_g_land": 3.0}, weights)[0] == pytest.approx(score)
    assert _segment_score({**good, "max_g_land": 2.6}, weights)[0] == pytest.approx(score)
    assert _segment_score({**good, "max_g_land": None}, weights)[0] == pytest.approx(score)
    assert _segment_score(hard, {**weights, "hard_landing": 0.0})[0] == pytest.approx(score)
    assert _segment_score(hard, {**weights, "hard_landing": 40.0})[0] == pytest.approx(
        score + 40.0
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
    fake = fake_sim(lqr_penalty=1.0)  # LQR cezalı → Aşama 1 (structured) seçilir
    plane = _aircraft()
    plane_before = copy.deepcopy(plane)
    base = _base_autopilot()
    base_before = copy.deepcopy(base)

    result = synthesize_autopilot(plane, base, seed=3)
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

    # Bütçe (W12.1): Aşama 1 ≤ 108 parça çağrısı (arama 102 + marj onarımı 6);
    # Aşama 2 LQR değerlendirmesi 6 çağrı (3 descent + 3 flare).
    s1 = result["stage1"]
    assert 1 <= s1["segment_calls"] <= SEGMENT_CALL_BUDGET == 108
    assert s1["segment_calls"] == 108
    assert result["stage2"]["segment_calls"] == 6
    assert len(fake.segment_calls) == s1["segment_calls"] + result["stage2"]["segment_calls"]
    # Havuz kimlikleri (W12.1): 3 descent + 3 flare, sensor_noise dâhil; tohum 1003.
    assert s1["tuning_scenario_seed"] == 1003
    assert s1["tuning_pool"] == {
        "seed": 1003,
        "descent": ["m1003-000003", "m1003-000004", "m1003-900003"],
        "flare": ["m1003-000004", "m1003-000010", "m1003-000009"],
        "sensor_noise": [
            "m1003-000004", "m1003-900003", "m1003-000004", "m1003-000009",
        ],
    }
    # 6 parça: 3 descent + 3 flare (descent_2 klon sensor_noise / approach / 0.6).
    assert set(s1["segments"]) == {
        "descent_0", "descent_1", "descent_2", "flare_0", "flare_1", "flare_2",
    }
    for name, segment in s1["segments"].items():
        assert "elapsed_s" not in segment, f"{name}: elapsed_s segment kopyasında olmamalı"
    assert set(s1["scores"]) == {
        "descent_0", "descent_1", "descent_2", "flare_0", "flare_1", "flare_2",
    }
    # stage1.scenarios: 6 kayıt; descent_2 klon (cloned True, pool_index None).
    assert [item["name"] for item in s1["scenarios"]] == [
        "descent_0", "descent_1", "descent_2", "flare_0", "flare_1", "flare_2",
    ]
    assert s1["scenarios"][2]["scenario_id"] == "m1003-900003"
    assert s1["scenarios"][2]["cloned"] is True and s1["scenarios"][2]["pool_index"] is None
    assert s1["scenarios"][2]["noise_onset_phase"] == "approach"
    assert s1["scenarios"][2]["noise_severity"] == pytest.approx(0.6)
    assert s1["scenarios"][2]["sensor_noise"] is True
    assert all(item["cloned"] is False for i, item in enumerate(s1["scenarios"]) if i != 2)
    # İlk altı çağrı taban değerlendirmesi: 3 descent + 3 flare, flare_authority=twin + eg.
    first_pool = fake.segment_calls[:6]
    assert [c["kind"] for c in first_pool] == [
        "descent", "descent", "descent", "flare", "flare", "flare",
    ]
    assert [c["scenario_id"] for c in first_pool] == [
        "m1003-000003",
        "m1003-000004",
        "m1003-900003",
        "m1003-000004",
        "m1003-000010",
        "m1003-000009",
    ]
    first_def = first_pool[0]["autopilot_def"]
    assert first_def["flare_authority"] == "twin"
    assert first_def["energy_guidance"]["mode"] == "w12"
    assert len(first_def["energy_guidance"]) == 36  # mode + 35 parametre (W12.1)
    for key in ENERGY_PARAMS:
        assert key in first_def["energy_guidance"]
    # Aday tanımların hepsi aynı uçak tanımını alır.
    assert all(call["aircraft_def"] == plane for call in fake.segment_calls)

    # Aşama 1 marj onarımı (W12.1): gaz kanalı PM 45°'nin altında → _repair_structured_gains
    # kp/ki merdiveniyle düzeltir (bu fake modelde fw_throttle_ki 0.0004→0.0002, 9 deneme).
    repair = s1["margin_repair"]
    assert repair["attempted"] is True and repair["applied"] is True
    assert repair["margin_ok"] is True and repair["reason"] is None
    assert repair["trials"] == 9
    assert list(repair["changed"].keys()) == ["fw_throttle_ki"]
    assert tuple(repair["changed"]["fw_throttle_ki"]) == pytest.approx((0.0004, 0.0002))
    assert repair["segment_calls"] == 6
    assert s1["gains"]["fw_throttle_ki"] == pytest.approx(0.0002)
    assert result["autopilot_def"]["gains"]["fw_throttle_ki"] == pytest.approx(0.0002)
    assert repair["objective_before"] == pytest.approx(s1["objective"])
    assert repair["objective_after"] == pytest.approx(s1["objective"])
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
    # Çıktı şekli (W12.1: + stage1_margins, stage2_margins).
    for key in ("ok", "autopilot_def", "method", "margins", "trim_points", "reasons",
                "stage1", "stage2", "objective", "elapsed_s",
                "stage1_margins", "stage2_margins"):
        assert key in result, key
    assert result["elapsed_s"] >= 0.0
    assert isinstance(json.dumps(result), str)
    # Çıktı autopilot_def autopilot_def şemasından geçer (eg + flare_authority ek alanları açık).
    assert _autopilot_schema_errors(result["autopilot_def"]) == []
    # Taban tavırlar korunur; flare_authority twin yazılır.
    out_def = result["autopilot_def"]
    assert out_def["name"] == base["name"] and out_def["generation"] == base["generation"]
    assert out_def["flare_authority"] == "twin"
    assert out_def["energy_guidance"]["mode"] == "w12"
    # Tüm kazanımlar sonlu ve mevcut; 14 yapısal parametre stage1'de raporlanır.
    assert set(result["stage1"]["gains"]) == set(STRUCTURED_PARAMS)
    assert result["stage1"]["objective"] <= result["stage1"]["base_objective"] + 1e-9


def test_fake_lqr_selected_when_beats_stage1(fake_sim) -> None:
    fake = fake_sim(lqr_penalty=-5.0)  # LQR adayı aynı havuzda Aşama 1'i kesin geçer
    result = synthesize_autopilot(_aircraft(), _base_autopilot(), seed=3)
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
    # LQR değerlendirmesi 6 parça çağrısıdır (W12.1: 3 descent + 3 flare).
    assert result["stage2"]["segment_calls"] == 6
    assert len(fake.segment_calls) == result["stage1"]["segment_calls"] + 6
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
    result = synthesize_autopilot(_aircraft(), _base_autopilot(), seed=3)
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
    assert len(fake.segment_calls) == result["stage1"]["segment_calls"]  # Aşama 2 parça çağrısı yok


def test_fake_linearize_all_points_fail_gives_ok_false(fake_sim) -> None:
    fake_sim(lqr_penalty=-5.0, linear_ok=False)
    result = synthesize_autopilot(_aircraft(), _base_autopilot(), seed=2)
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
    # Parça çağrıları yine yapıldı (Aşama 1 structured sonuç döner).
    assert result["stage1"]["segment_calls"] <= SEGMENT_CALL_BUDGET
    assert result["autopilot_def"]["energy_guidance"]["mode"] == "w12"


def test_fake_partial_linearize_failure_skips_point(fake_sim) -> None:
    fake_sim(lqr_penalty=-5.0, fail_first_point=True)
    result = synthesize_autopilot(_aircraft(), _base_autopilot(), seed=2)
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
    first = synthesize_autopilot(plane, base, seed=3)
    second = synthesize_autopilot(plane, base, seed=3)
    assert _strip_timing(first) == _strip_timing(second)
    assert first["autopilot_def"] == second["autopilot_def"]
    # Farklı tohum: ayar havuzu tohumu değişir (1003 → 1008) ve arama yönleri değişebilir.
    other = synthesize_autopilot(plane, base, seed=8)
    assert first["stage1"]["tuning_scenario_seed"] == 1003
    assert other["stage1"]["tuning_scenario_seed"] == 1008
    assert other["stage1"]["tuning_pool"]["seed"] == 1008
    assert other["stage1"]["tuning_pool"]["descent"][0].startswith("m1008-")
    # Farklı uçak tanımı + farklı tohum: sentez girdiye duyarlı (segment çağrıları yeni tanım).
    plane2 = copy.deepcopy(plane)
    plane2["geometry"]["wingspan_m"] = 18.6
    r_plane = synthesize_autopilot(plane2, base, seed=3)
    assert r_plane["ok"] is True
    assert all(call["aircraft_def"]["geometry"]["wingspan_m"] == 18.6 for call in fake.segment_calls[-4:])


def test_fake_weights_passed_into_objective_and_custom_weight(fake_sim) -> None:
    fake_sim(lqr_penalty=1.0)
    result = synthesize_autopilot(
        _aircraft(),
        _base_autopilot(),
        weights={"td_speed_error_kt": 0.0, "fuel_per_nm_kg": 1.0},
        seed=1,
    )
    assert result["objective"]["weights"]["td_speed_error_kt"] == 0.0
    assert result["objective"]["weights"]["fuel_per_nm_kg"] == 1.0
    assert result["objective"]["weights"]["sink_rate_ms"] == DEFAULT_WEIGHTS["sink_rate_ms"]
    assert result["ok"] is True
    # Tohum 1 → senaryo tohumu 1001.
    assert result["stage1"]["tuning_scenario_seed"] == 1001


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
    """Gerçek ``synthesize_autopilot`` (varsayılan uçak, seed=0) + 2 sentez uçuşu."""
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
    assert 1 <= s1["segment_calls"] <= SEGMENT_CALL_BUDGET == 108
    assert s1["tuning_scenario_seed"] == 1000
    # W12.1 havuzu: 3 descent + 3 flare (sensor_noise dâhil).
    assert s1["tuning_pool"]["descent"] == [
        "m1000-000003", "m1000-000004", "m1000-000009",
    ]
    assert s1["tuning_pool"]["flare"] == [
        "m1000-000004", "m1000-000010", "m1000-000011",
    ]
    assert s1["tuning_pool"]["seed"] == 1000
    assert len(s1["tuning_pool"]["sensor_noise"]) == 4
    assert [item["name"] for item in s1["scenarios"]] == [
        "descent_0", "descent_1", "descent_2", "flare_0", "flare_1", "flare_2",
    ]
    assert "margin_repair" in s1
    assert result["stage1_margins"]["method"] == "structured"
    assert result["stage2_margins"]["method"] == "lqr"
    assert result["margins"]["method"] == result["method"]
    assert len(result["trim_points"]) == 5
    assert all(point["ok"] for point in result["trim_points"])
    assert result["elapsed_s"] < 600.0

    out_def = result["autopilot_def"]
    assert out_def["flare_authority"] == "twin"
    assert out_def["energy_guidance"]["mode"] == "w12"
    for key in ENERGY_PARAMS:
        assert key in out_def["energy_guidance"]
    assert _autopilot_schema_errors(out_def) == []
    if result["method"] == "lqr":
        assert "gain_schedule" in out_def and result["stage2"]["selected"] is True
    else:
        assert "gain_schedule" not in out_def
        assert result["stage2"] is not None and result["stage2"]["selected"] is False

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
