"""W12 D2 A4 — seçim kuralı (``orchestrator/selection_w12.py``, ``w12-v1``).

Sentetik verilerle (gerçek uçuş yok; deterministik stdlib ``random`` havuz
üreteci A4 doğrulama betiğinden uyarlanmıştır) KAPI 2 "Seçim" satırı:

* güvenlik vetoları tek tek ve birleşik (crash, hard_landing, iniş G'si,
  temas hızı hatası, hız takibi; sıra sabit; veto varken güçlü yakıt
  iyileşmesi bile ``held``),
* yakıt çifti kuralları (ortak ``full_success``, türetme, ±%2 mesafe,
  ``max_pairs`` / ``n_flights``, bootstrap determinizmi),
* yavaş aday reddi, Pareto 3↔2 ölçüt, 250→500 kademesi, sürüm uyumu,
  eski (W10) satırların veto edilmesi,
* kısaltılmış deterministik Monte Carlo: aynı aday ≤ %5 terfi, %5 iyi yakıt
  ≥ %80 seçilir (``need_more`` hepsi ``next_n == 500``), yavaş aday %100
  ``held``, n=40 hiç terfi etmez (hepsi ``need_more`` / 250).
"""

from __future__ import annotations

import math
import random
from collections import Counter
from typing import Any

import pytest

from orchestrator import selection as legacy_selection
from orchestrator import selection_w12 as w12
from orchestrator.selection import (
    CONFIRM_PAIRS,
    DECISION_HELD,
    DECISION_NEED_MORE,
    DECISION_PROMOTED,
    ESCALATE_PAIRS,
    SCORE_VERSION,
    VETO_CRASH,
    VETO_HARD_LANDING,
    VETO_LANDING_G,
    VETO_SPEED_TRACK,
    VETO_TD_SPEED,
    collect_fuel_pairs,
    ensure_compatible_score_version,
    evaluate_promotion,
    evaluate_safety,
    pareto_dominates,
    pareto_rank,
    score_version_of,
)

# ------------------------------------------------------------------ sentetik havuz üreteci

MEAN_FUEL_PER_NM = 3.2
ROUTE_NM = 420.0
SCENARIO_FUEL_CV = 0.08
DEFAULT_NOISE_CV = 0.16
META_INC = {"name": "incumbent", "empty_kg": 6400.0}
META_CAND = {"name": "candidate", "empty_kg": 6400.0}


def _row(
    sid: str,
    outcome: str,
    reasons: list[str],
    *,
    max_g_land: float | None,
    td_speed_error_kt: float | None,
    speed_track_rms_kt: float,
    fuel_per_nm_kg: float,
    distance_nm: float,
    alt_track_rms_ft: float,
    sink_rate_ms: float,
    control_saturation_frac: float,
) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": "tier1",
        "outcome": outcome,
        "failure_reasons": reasons,
        "max_g": 2.0 if max_g_land is None else max(2.0, float(max_g_land)),
        "max_g_land": max_g_land,
        "max_g_flight": 2.0,
        "fuel_used_kg": fuel_per_nm_kg * distance_nm,
        "distance_nm": distance_nm,
        "fuel_per_nm_kg": fuel_per_nm_kg,
        "td_speed_error_kt": td_speed_error_kt,
        "sink_rate_ms": sink_rate_ms,
        "speed_track_rms_kt": speed_track_rms_kt,
        "alt_track_rms_ft": alt_track_rms_ft,
        "control_saturation_frac": control_saturation_frac,
    }


_OUTCOME_BINS = (
    (0.960, "full_success", [], True, "normal"),
    (0.978, "partial_success", ["no_touchdown_float"], False, "normal"),
    (0.986, "partial_success", ["goaround_abort"], True, "normal"),
    (0.9965, "failure", ["runway_exit"], True, "normal"),
    (0.999, "failure", ["mission_target_missed"], True, "normal"),
    (0.9996, "failure", ["hard_landing"], True, "hard"),
    (1.0001, "failure", ["crash"], False, "crash"),
)


def _outcome_of(u: float) -> tuple[str, list[str], bool, str]:
    for upper, outcome, reasons, touched, g_mode in _OUTCOME_BINS:
        if u < upper:
            return outcome, list(reasons), touched, g_mode
    return "failure", ["crash"], False, "crash"


def _side_measurements(
    rng: random.Random,
    outcome: str,
    touched: bool,
    g_mode: str,
    *,
    speed_mode: str,
    td_mode: str,
    shared: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if shared is not None:
        base = shared
    else:
        if g_mode == "crash" or not touched:
            g_land = None
        elif g_mode == "hard":
            g_land = max(3.05, rng.gauss(3.45, 0.1))
        else:
            g_land = max(1.25, min(2.75, rng.gauss(2.0, 0.12)))
        base = {
            "max_g_land": g_land,
            "td_base": rng.gauss(0.0, 4.0),
            "speed_base": max(1.5, rng.gauss(9.0, 1.5)),
            "alt": abs(rng.gauss(60.0, 10.0)),
            "sink": abs(rng.gauss(1.2, 0.3)),
            "sat": rng.uniform(0.01, 0.05),
        }
    if not touched:
        td_value = None
    elif td_mode == "normal":
        td_value = base["td_base"]
    elif td_mode == "bad25":
        td_value = rng.gauss(25.0, 3.0)
    elif td_mode == "mild8":
        td_value = base["td_base"] + 8.0
    else:
        td_value = base["td_base"]
    if speed_mode == "normal":
        speed_value = base["speed_base"]
    elif speed_mode == "bad32":
        speed_value = max(1.0, rng.gauss(32.0, 2.0))
    elif speed_mode == "plus3":
        speed_value = base["speed_base"] + 3.0
    else:
        speed_value = base["speed_base"]
    return {
        "max_g_land": base["max_g_land"],
        "td_speed_error_kt": td_value,
        "speed_track_rms_kt": speed_value,
        "alt_track_rms_ft": base["alt"],
        "sink_rate_ms": base["sink"],
        "control_saturation_frac": base["sat"],
    }


def make_pool(
    seed: int,
    n_pairs: int,
    *,
    fuel_gain: float = 0.0,
    noise_cv: float = DEFAULT_NOISE_CV,
    scenario_cv: float = SCENARIO_FUEL_CV,
    safety_crn: bool = True,
    cand_speed: str = "normal",
    cand_td: str = "normal",
    cand_distance_scale: float = 1.0,
    route_nm: float = ROUTE_NM,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministik sentetik havuz: ``n_pairs`` eşleşmiş (aday, şampiyon) satırı.

    Önek özelliği: ``make_pool(seed, 500)`` ilk 250 çifti
    ``make_pool(seed, 250)`` ile birebir aynıdır (250 → 500 kademesi aynı
    havuzun uzatılmasıdır). ``fuel_gain`` adayın gerçek yakıt kazancı
    (0.05 = %5 daha az yakıt/nm); ``noise_cv`` taraf başına lognormal gürültü.
    """
    rng = random.Random(int(seed))
    cand_rows: list[dict[str, Any]] = []
    inc_rows: list[dict[str, Any]] = []
    for index in range(int(n_pairs)):
        sid = f"mc{int(seed)}-{index:04d}"
        base_fuel = MEAN_FUEL_PER_NM * math.exp(rng.gauss(0.0, scenario_cv))
        inc_fuel = base_fuel * math.exp(rng.gauss(0.0, noise_cv))
        cand_fuel = base_fuel * (1.0 - fuel_gain) * math.exp(rng.gauss(0.0, noise_cv))
        distance = route_nm * math.exp(rng.gauss(0.0, 0.05))

        u_inc = rng.random()
        outcome_inc, reasons_inc, touched_inc, g_inc = _outcome_of(u_inc)
        if safety_crn:
            shared_inc: dict[str, Any] = {"max_g_land": None}
            if g_inc == "crash" or not touched_inc:
                shared_inc["max_g_land"] = None
            elif g_inc == "hard":
                shared_inc["max_g_land"] = max(3.05, rng.gauss(3.45, 0.1))
            else:
                shared_inc["max_g_land"] = max(1.25, min(2.75, rng.gauss(2.0, 0.12)))
            shared_inc["td_base"] = rng.gauss(0.0, 4.0)
            shared_inc["speed_base"] = max(1.5, rng.gauss(9.0, 1.5))
            shared_inc["alt"] = abs(rng.gauss(60.0, 10.0))
            shared_inc["sink"] = abs(rng.gauss(1.2, 0.3))
            shared_inc["sat"] = rng.uniform(0.01, 0.05)
            shared_cand = shared_inc
            outcome_cand, reasons_cand, touched_cand, g_cand = (
                outcome_inc,
                list(reasons_inc),
                touched_inc,
                g_inc,
            )
        else:
            shared_cand = None
            u_cand = rng.random()
            outcome_cand, reasons_cand, touched_cand, g_cand = _outcome_of(u_cand)

        inc_m = _side_measurements(
            rng, outcome_inc, touched_inc, g_inc, speed_mode="normal", td_mode="normal",
            shared=shared_inc,
        )
        cand_m = _side_measurements(
            rng, outcome_cand, touched_cand, g_cand, speed_mode=cand_speed,
            td_mode=cand_td, shared=shared_cand if safety_crn else None,
        )
        cand_dist = distance * cand_distance_scale
        inc_rows.append(
            _row(
                sid, outcome_inc, reasons_inc,
                max_g_land=inc_m["max_g_land"],
                td_speed_error_kt=inc_m["td_speed_error_kt"],
                speed_track_rms_kt=inc_m["speed_track_rms_kt"],
                fuel_per_nm_kg=inc_fuel,
                distance_nm=distance,
                alt_track_rms_ft=inc_m["alt_track_rms_ft"],
                sink_rate_ms=inc_m["sink_rate_ms"],
                control_saturation_frac=inc_m["control_saturation_frac"],
            )
        )
        cand_rows.append(
            _row(
                sid, outcome_cand, reasons_cand,
                max_g_land=cand_m["max_g_land"],
                td_speed_error_kt=cand_m["td_speed_error_kt"],
                speed_track_rms_kt=cand_m["speed_track_rms_kt"],
                fuel_per_nm_kg=cand_fuel,
                distance_nm=cand_dist,
                alt_track_rms_ft=cand_m["alt_track_rms_ft"],
                sink_rate_ms=cand_m["sink_rate_ms"],
                control_saturation_frac=cand_m["control_saturation_frac"],
            )
        )
    return cand_rows, inc_rows


def evaluate(cand: list[dict[str, Any]], inc: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
    return evaluate_promotion(cand, inc, candidate_meta=META_CAND, incumbent_meta=META_INC, **kwargs)


def clone(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(row, failure_reasons=list(row.get("failure_reasons") or [])) for row in rows]


def _force_full_success(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        row["outcome"] = "full_success"
        row["failure_reasons"] = []


def _uniform_rows(
    n: int = 4,
    *,
    prefix: str = "s",
    outcome: str = "full_success",
    max_g_land: float | None = 2.0,
    td_speed_error_kt: float | None = 5.0,
    speed_track_rms_kt: float | None = 9.0,
    fuel: float = 3.2,
    distance: float = 420.0,
    **extra: Any,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(n):
        row: dict[str, Any] = {
            "scenario_id": f"{prefix}-{index}",
            "outcome": outcome,
            "failure_reasons": [],
            "max_g": 2.0 if max_g_land is None else max(2.0, max_g_land),
            "max_g_land": max_g_land,
            "td_speed_error_kt": td_speed_error_kt,
            "speed_track_rms_kt": speed_track_rms_kt,
            "fuel_per_nm_kg": fuel,
            "fuel_used_kg": fuel * distance,
            "distance_nm": distance,
        }
        row.update(extra)
        rows.append(row)
    return rows


# ------------------------------------------------------------------ 1) sabitler / sürüm


def test_constants_and_thresholds() -> None:
    assert SCORE_VERSION == "w12-v1"
    assert w12.LEGACY_SCORE_VERSION == "w10-v1"
    assert CONFIRM_PAIRS == 250 and ESCALATE_PAIRS == 500
    assert w12.MAX_LANDING_G == 3.0
    assert w12.MAX_TD_SPEED_ERROR_KT == 15.0
    # D3.1: sert iniş vetosunun oran toleransı (%1) — hem w12 hem legacy_selection re-export.
    assert w12.HARD_LANDING_TOLERANCE_RATE == pytest.approx(0.01)
    assert legacy_selection.HARD_LANDING_TOLERANCE_RATE == pytest.approx(0.01)
    assert w12.SPEED_TRACK_RMS_TOLERANCE_PCT == 0.10
    assert w12.MAX_SPEED_TRACK_RMS_KT == 25.0
    assert w12.MAX_DISTANCE_REL_DIFF == 0.02
    assert w12.MIN_FUEL_COVERAGE == 0.5
    assert w12.W12_CONFIDENCE == 0.95
    assert w12.W12_BOOTSTRAP_SAMPLES == 2000
    assert w12.W12_BOOTSTRAP_SEED == 20261223
    assert (VETO_CRASH, VETO_HARD_LANDING, VETO_LANDING_G, VETO_TD_SPEED, VETO_SPEED_TRACK) == (
        "crash_artisi",
        "hard_landing_artisi",
        "inis_g_ihlali",
        "temas_hizi_hatasi",
        "hiz_takibi_yetersiz",
    )
    assert w12.PARETO_CRITERIA == ("fuel_per_nm_kg", "empty_kg", "landing_distance_m")
    assert w12.PARETO_REQUIRED == ("fuel_per_nm_kg", "empty_kg")
    assert w12.PARETO_OPTIONAL == ("landing_distance_m",)
    assert DECISION_PROMOTED == "promoted"
    assert DECISION_HELD == "held" and DECISION_NEED_MORE == "need_more"


def test_score_version_helpers_and_meta_mismatch() -> None:
    assert score_version_of({"score_version": "w12-v1"}) == "w12-v1"
    assert score_version_of("legacy-x") == "legacy-x"
    assert score_version_of({}) == "w10-v1"
    assert score_version_of({"score_version": "  "}) == "w10-v1"
    assert score_version_of({"score_version": 3}) == "w10-v1"
    assert score_version_of(None) == "w10-v1"
    assert score_version_of([]) == "w10-v1"
    ensure_compatible_score_version({"score_version": "w12-v1"}, {"score_version": "w12-v1"})
    ensure_compatible_score_version({}, {"success_rate": 1.0})  # ikisi de legacy
    with pytest.raises(ValueError, match="uyumsuz"):
        ensure_compatible_score_version({"score_version": "w12-v1"}, {"score_version": "w10-v1"})
    with pytest.raises(ValueError, match="uyumsuz"):
        ensure_compatible_score_version("w12-v1", {})

    cand, inc = make_pool(7001, 5, fuel_gain=0.05, noise_cv=0.08)
    result = evaluate(cand, inc)
    assert result["score_version"] == "w12-v1"
    assert score_version_of(result) == "w12-v1"
    with pytest.raises(ValueError, match="uyumsuz"):
        evaluate_promotion(
            cand, inc,
            candidate_meta={"empty_kg": 6400.0, "score_version": "w12-v1"},
            incumbent_meta={"empty_kg": 6400.0, "score_version": "w10-v1"},
        )
    # Aynı sürüm etiketleriyle çağrı geçerli.
    same = evaluate_promotion(
        cand, inc,
        candidate_meta={"empty_kg": 6400.0, "score_version": "w12-v1"},
        incumbent_meta={"empty_kg": 6400.0, "score_version": "w12-v1"},
    )
    assert same["score_version"] == "w12-v1"


def test_selection_reexports_w12_and_keeps_w10_api() -> None:
    for name in (
        "SCORE_VERSION",
        "evaluate_promotion",
        "evaluate_safety",
        "collect_fuel_pairs",
        "pareto_rank",
        "pareto_dominates",
        "score_version_of",
        "ensure_compatible_score_version",
    ):
        assert getattr(legacy_selection, name) is getattr(w12, name), name
    # W10 API yerinde ve imzaları korunmuş (legacy akış değişmedi).
    for name in ("score", "decide_promotion", "paired_outcome_stats", "second_highest",
                 "classify_promotion", "composite_score", "robust_max_g"):
        assert callable(getattr(legacy_selection, name)), name
    assert legacy_selection.PROMOTE == "promoted"
    assert legacy_selection.HOLD == "held"
    assert legacy_selection.GRAY == "gray"
    assert legacy_selection.second_highest([1.0, 2.0, 3.0]) == pytest.approx(2.0)
    stats = legacy_selection.paired_outcome_stats(
        [{"outcome": "full_success"}, {"outcome": "partial_success"}],
        [{"outcome": "full_success"}, {"outcome": "full_success"}],
    )
    assert "p_value" in stats and "se" in stats


def test_input_validation_of_evaluate_promotion_and_collect() -> None:
    cand, inc = make_pool(7040, 4)
    with pytest.raises(ValueError):
        evaluate_promotion(cand, inc, confidence=1.0)
    with pytest.raises(ValueError):
        evaluate_promotion(cand, inc, confidence=0.0)
    with pytest.raises(ValueError):
        evaluate_promotion(cand, inc, bootstrap_samples=0)
    with pytest.raises(ValueError):
        evaluate_promotion(cand, inc, max_pairs=-1)
    with pytest.raises(ValueError):
        evaluate_promotion(cand, inc, n_flights=-1)
    with pytest.raises(ValueError):
        collect_fuel_pairs(cand, inc, max_pairs=-1)


# ------------------------------------------------------------------ 2) güvenlik vetoları


def test_baseline_healthy_candidate_promoted_without_veto() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    result = evaluate(cand, inc)
    assert result["decision"] == DECISION_PROMOTED
    assert result["veto_reasons"] == [] and result["next_n"] is None
    assert result["flights_needed"] is None
    assert result["safety"]["ok"] is True and result["safety"]["status"] == "ok"
    assert result["fuel_ci95"][1] < 0.0
    assert result["n_pairs"] == 250 and result["rung"] == "confirm250"
    assert result["sample_ok"] is True and result["fuel_coverage_ok"] is True


def _safety_case(cand: list[dict[str, Any]], inc: list[dict[str, Any]]) -> dict[str, Any]:
    result = evaluate(cand, inc)
    direct = evaluate_safety(cand, inc)
    assert direct["vetoes"] == result["veto_reasons"]
    assert result["decision"] == DECISION_HELD
    assert result["next_n"] is None and result["flights_needed"] is None
    return result


def test_veto_crash_reason_and_crash_cause() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    c = clone(cand)
    for row in c:
        if row["outcome"] == "full_success" and row["td_speed_error_kt"] is not None:
            row["outcome"] = "failure"
            row["failure_reasons"] = ["crash"]
            break
    result = _safety_case(c, inc)
    assert result["veto_reasons"] == [VETO_CRASH]
    check = result["safety"]["checks"][VETO_CRASH]
    assert check["status"] == "violation" and check["delta"] == 1
    assert check["candidate"] == check["incumbent"] + 1

    # Yalnız crash_cause dolu (reason olmasa da W10 tanımıyla kaza sayılır).
    c = clone(cand)
    c[3]["crash_cause"] = "stall"
    result = _safety_case(c, inc)
    assert result["veto_reasons"] == [VETO_CRASH]


def test_veto_hard_landing() -> None:
    """D3.1 sert iniş toleransı: veto yalnız sayı artışı VE oran > %1 (250'de 1 → yok, 3 → var).

    ``HARD_LANDING_TOLERANCE_RATE = 0.01``: 250 çiftte 1 sert iniş (%0,4) veto etmez;
    2/250 (%0,8) de etmez; 3/250 (%1,2) veto eder. 20 çiftte 1/20 (%5) veto eder.
    Sayı artışı yoksa (delta 0) oran aşılsa da veto yoktur (VE kuralı).
    """
    assert w12.HARD_LANDING_TOLERANCE_RATE == pytest.approx(0.01)
    assert legacy_selection.HARD_LANDING_TOLERANCE_RATE == pytest.approx(0.01)
    inc = _uniform_rows(250, prefix="h", max_g_land=2.0)

    def _flip(rows: list[dict[str, Any]], indices: tuple[int, ...]) -> list[dict[str, Any]]:
        out = clone(rows)
        for idx in indices:
            out[idx]["outcome"] = "failure"
            out[idx]["failure_reasons"] = ["hard_landing"]
        return out

    # 250 çiftte 1 sert iniş: sayı artışı var (1 > 0) ama oran 0,004 ≤ 0,01 → VETO YOK.
    one = _flip(inc, (0,))
    safe = evaluate_safety(one, inc)
    assert safe["ok"] is True and safe["vetoes"] == [] and safe["status"] == "ok"
    check = safe["checks"][VETO_HARD_LANDING]
    assert check["violated"] is False and check["status"] == "ok"
    assert check["candidate"] == 1 and check["incumbent"] == 0 and check["delta"] == 1
    assert check["candidate_rate"] == pytest.approx(1 / 250)
    assert check["incumbent_rate"] == pytest.approx(0.0)
    assert check["tolerance"] == pytest.approx(0.01)
    assert check["rate_exceeded"] is False
    assert safe["thresholds"]["hard_landing_tolerance_rate"] == pytest.approx(0.01)
    # 2/250 = 0,008 ≤ 0,01 → veto yok.
    two = _flip(inc, (0, 1))
    safe_two = evaluate_safety(two, inc)
    assert safe_two["vetoes"] == [] and safe_two["ok"] is True
    assert safe_two["checks"][VETO_HARD_LANDING]["candidate_rate"] == pytest.approx(2 / 250)
    assert safe_two["checks"][VETO_HARD_LANDING]["rate_exceeded"] is False
    # 3/250 = 0,012 > 0,01 → VETO (sayı artışı 3 > 0 VE oran aşıldı).
    three = _flip(inc, (0, 1, 2))
    bad = evaluate_safety(three, inc)
    assert bad["vetoes"] == [VETO_HARD_LANDING] and bad["ok"] is False
    c3 = bad["checks"][VETO_HARD_LANDING]
    assert c3["candidate"] == 3 and c3["incumbent"] == 0 and c3["delta"] == 3
    assert c3["violated"] is True and c3["status"] == "violation"
    assert c3["candidate_rate"] == pytest.approx(3 / 250)
    assert c3["rate_exceeded"] is True
    # Sınır tam %1: 250'de 2,5 olmaz; 100 çiftte 1/100 = %1 → aşılmaz (eşitlik ihlal değil).
    inc100 = _uniform_rows(100, prefix="u", max_g_land=2.0)
    one100 = _flip(inc100, (0,))
    safe100 = evaluate_safety(one100, inc100)
    assert safe100["vetoes"] == []
    assert safe100["checks"][VETO_HARD_LANDING]["candidate_rate"] == pytest.approx(0.01)
    assert safe100["checks"][VETO_HARD_LANDING]["rate_exceeded"] is False
    two100 = _flip(inc100, (0, 1))
    assert evaluate_safety(two100, inc100)["vetoes"] == [VETO_HARD_LANDING]

    # 20 çiftte 1 sert iniş: 1/20 = %5 > %1 → VETO (küçük örneklemde tek olay oranı aşar).
    cand20, inc20 = make_pool(7001, 20, fuel_gain=0.05, noise_cv=0.08)
    # Tabanın sert iniş sayısını adayla eşitle (delta = +1 olacak şekilde) — güvenlik
    # CRN'inde ölçümler paylaşılır; hangi aday satırlarının sert iniş olduğunu say.
    c20 = clone(cand20)
    cand_hard = sum(1 for row in c20 if "hard_landing" in row["failure_reasons"])
    inc_hard = sum(1 for row in inc20 if "hard_landing" in row["failure_reasons"])
    if cand_hard <= inc_hard:
        # Adayda tabanla aynı sayıda (ya da daha az) sert iniş varsa birkaç satırı çevir.
        need = (inc_hard - cand_hard) + 1
        targets = [
            i for i, row in enumerate(c20)
            if "hard_landing" not in row["failure_reasons"] and row["outcome"] == "full_success"
        ]
        # 20'de oranı aşmak için 1 sert iniş yeter ama tabanla fark en az 1 olmalı.
        if len(targets) >= need:
            for idx in targets[:need]:
                c20[idx]["outcome"] = "failure"
                c20[idx]["failure_reasons"] = ["hard_landing"]
        check20 = evaluate_safety(c20, inc20)["checks"][VETO_HARD_LANDING]
        assert check20["delta"] >= 1
        assert check20["violated"] is True and check20["rate_exceeded"] is True
        assert evaluate_safety(c20, inc20)["vetoes"] == [VETO_HARD_LANDING]
    # Kontrollü 20 çift: 1/20 = %5 → veto; 0 → veto yok.
    inc20u = _uniform_rows(20, prefix="t", max_g_land=2.0)
    one20 = _flip(inc20u, (0,))
    safe20 = evaluate_safety(one20, inc20u)
    assert safe20["vetoes"] == [VETO_HARD_LANDING]
    check_u20 = safe20["checks"][VETO_HARD_LANDING]
    assert check_u20["candidate_rate"] == pytest.approx(0.05) and check_u20["rate_exceeded"] is True

    # Oran aşılsa da sayı artışı yoksa veto YOK (VE kuralı): 3'e karşı 3 → delta 0.
    inc_three = _flip(inc, (10, 11, 12))
    same = evaluate_safety(three, inc_three)
    assert same["vetoes"] == [] and same["ok"] is True
    same_check = same["checks"][VETO_HARD_LANDING]
    assert same_check["delta"] == 0 and same_check["candidate"] == 3
    assert same_check["candidate_rate"] == pytest.approx(3 / 250)
    assert same_check["rate_exceeded"] is True and same_check["violated"] is False

    # Toleranslı aday (1/250 sert iniş) yakıtı %5 iyiyse TERFİ eder; 3/250 veto → held + ayrıntı metni.
    inc_fuel = _uniform_rows(250, prefix="p", max_g_land=2.0, fuel=3.2)
    cand_fuel = _uniform_rows(250, prefix="p", max_g_land=2.0, fuel=3.04)
    cand_fuel[0]["outcome"] = "failure"
    cand_fuel[0]["failure_reasons"] = ["hard_landing"]
    promoted = evaluate(cand_fuel, inc_fuel)
    assert promoted["veto_reasons"] == [] and promoted["decision"] == DECISION_PROMOTED
    assert promoted["safety"]["checks"][VETO_HARD_LANDING]["candidate_rate"] == pytest.approx(
        1 / 250
    )
    assert promoted["thresholds"]["hard_landing_tolerance_rate"] == pytest.approx(0.01)
    cand_fuel3 = clone(cand_fuel)
    for idx in (1, 2):
        cand_fuel3[idx]["outcome"] = "failure"
        cand_fuel3[idx]["failure_reasons"] = ["hard_landing"]
    vetoed = evaluate(cand_fuel3, inc_fuel)
    assert vetoed["veto_reasons"] == [VETO_HARD_LANDING]
    assert vetoed["decision"] == DECISION_HELD and vetoed["next_n"] is None
    assert any(
        "hard_landing_artisi: aday 3 > şampiyon 0 sert iniş (oran 0.012 vs tolerans 0.010; "
        "oran aşıldı=True)" in text
        for text in vetoed["reasons"]
    ), vetoed["reasons"]


def test_veto_landing_g_absolute_relative_second_highest_and_max_g_fallback() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)

    # Mutlak: iki uç > 3.0 → 2. en yüksek 3.25 > 3.0.
    c = clone(cand)
    touched_idx = [i for i, row in enumerate(c) if row["max_g_land"] is not None]
    c[touched_idx[0]]["max_g_land"] = 3.45
    c[touched_idx[1]]["max_g_land"] = 3.25
    result = _safety_case(c, inc)
    assert result["veto_reasons"] == [VETO_LANDING_G]
    check = result["safety"]["checks"][VETO_LANDING_G]
    assert check["abs_violation"] is True and check["candidate_p90"] == pytest.approx(3.25)
    assert check["candidate_source"] == "max_g_land"
    assert "rel_violation" not in check  # D3 kalibrasyonu: alan kaldırıldı
    assert check["relative_above"] is True  # 3.25 > şampiyon p90 (bilgi alanı)
    assert result["thresholds"]["landing_g_relative_is_veto"] is False
    assert any("relative_above=" in text for text in result["reasons"])

    # D3 kalibrasyonu: göreli G artık VETO DEĞİL (yalnız bilgi: relative_above).
    # Tüm max_g_land +0.15 (≤ 3.0 ama şampiyonun p90'ının üstünde) → veto yok, terfi sürer.
    c = clone(cand)
    for row in c:
        if row["max_g_land"] is not None:
            row["max_g_land"] = row["max_g_land"] + 0.15
    rel_result = evaluate(c, inc)
    assert rel_result["veto_reasons"] == []
    assert rel_result["decision"] == DECISION_PROMOTED
    rel_check = rel_result["safety"]["checks"][VETO_LANDING_G]
    assert rel_check["relative_above"] is True
    assert rel_check["abs_violation"] is False
    assert "rel_violation" not in rel_check
    assert rel_check["violated"] is False and rel_check["status"] == "ok"
    assert rel_result["safety"]["ok"] is True
    assert rel_result["thresholds"]["landing_g_relative_is_veto"] is False
    assert rel_result["thresholds"]["speed_track_abs_cap_requires_incumbent_within_cap"] is True

    # 2. en yüksek kuralı: tek uç 4.0 p90'ı (2. en yüksek) etkilemez → veto yok.
    # (En yüksek değerli satır 4.0'a çekilir; kalanların 2. en yükseği şampiyonla aynı kalır.)
    c = clone(cand)
    top_idx = max(touched_idx, key=lambda idx: c[idx]["max_g_land"])
    c[top_idx]["max_g_land"] = 4.0
    c[top_idx]["max_g"] = 4.0
    ok_result = evaluate(c, inc)
    assert ok_result["veto_reasons"] == []
    g_ok = ok_result["safety"]["checks"][VETO_LANDING_G]
    assert g_ok["violated"] is False and g_ok["status"] == "ok"
    assert g_ok["candidate_p90"] == pytest.approx(g_ok["incumbent_p90"])
    assert g_ok["candidate_p90"] <= 3.0

    # max_g yedeği: max_g_land yoksa max_g üzerinden p90 (kaynak "max_g").
    cg = clone(cand)
    ig = clone(inc)
    for row in cg:
        row["max_g"] = row["max_g_land"] if row["max_g_land"] is not None else 2.0
        row["max_g_land"] = None
    for row in ig:
        row["max_g"] = row["max_g_land"] if row["max_g_land"] is not None else 2.0
        row["max_g_land"] = None
    for row in cg[:2]:
        row["max_g"] = 3.4  # 2. en yüksek 3.4 > 3.0
    g_result = _safety_case(cg, ig)
    assert g_result["veto_reasons"] == [VETO_LANDING_G]
    g_check = g_result["safety"]["checks"][VETO_LANDING_G]
    assert g_check["candidate_source"] == "max_g" and g_check["abs_violation"] is True

    # Ölçüm yok → doğrulanamadı veto (missing, unverified).
    cm = _uniform_rows(4, prefix="c", max_g_land=None)
    im = _uniform_rows(4, prefix="c", max_g_land=2.0)
    for row in cm:
        row.pop("max_g")
    direct = evaluate_safety(cm, im)
    assert VETO_LANDING_G in direct["vetoes"]
    check = direct["checks"][VETO_LANDING_G]
    assert check["missing"] is True and check["status"] == "unverified"


def test_veto_td_speed_median_boundary_touchdown_ratio_and_missing() -> None:
    # Sınır 15.0 geçer (eşitlik ihlal değil); 15.01 ihlal.
    inc = _uniform_rows(4, prefix="s", td_speed_error_kt=10.0)
    at_limit = _uniform_rows(4, prefix="s", td_speed_error_kt=15.0)
    for row in at_limit:
        row["td_speed_error_kt"] = -15.0 if int(row["scenario_id"][-1]) % 2 else 15.0
    safety_ok = evaluate_safety(at_limit, inc)
    assert VETO_TD_SPEED not in safety_ok["vetoes"]
    check_ok = safety_ok["checks"][VETO_TD_SPEED]
    assert check_ok["status"] == "ok"
    assert check_ok["candidate_median_abs_kt"] == pytest.approx(15.0)
    over = _uniform_rows(4, prefix="s", td_speed_error_kt=15.1)
    safety_bad = evaluate_safety(over, inc)
    assert VETO_TD_SPEED in safety_bad["vetoes"]
    assert safety_bad["checks"][VETO_TD_SPEED]["abs_violation"] is True

    cand, inc_p = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    c = clone(cand)
    for row in c:
        if row["td_speed_error_kt"] is not None:
            row["td_speed_error_kt"] = row["td_speed_error_kt"] + 25.0
    result = _safety_case(c, inc_p)
    assert result["veto_reasons"] == [VETO_TD_SPEED]
    assert result["safety"]["checks"][VETO_TD_SPEED]["abs_violation"] is True

    # Temas oranı düşüşü: 5 satırda ölçüm yok → medyan düşük olsa da veto.
    c = clone(cand)
    dropped = 0
    for row in c:
        if row["td_speed_error_kt"] is not None and dropped < 5:
            row["td_speed_error_kt"] = None
            dropped += 1
    result = _safety_case(c, inc_p)
    assert result["veto_reasons"] == [VETO_TD_SPEED]
    check = result["safety"]["checks"][VETO_TD_SPEED]
    assert check["touchdown_drop"] is True
    assert check["candidate_touchdown_ratio"] < check["incumbent_touchdown_ratio"]

    # Adayda hiç temas ölçümü yok (şampiyonda da yok) → missing/unverified veto.
    cm = _uniform_rows(4, prefix="s", td_speed_error_kt=None)
    inc_untouched = _uniform_rows(4, prefix="s", td_speed_error_kt=None)
    direct = evaluate_safety(cm, inc_untouched)
    assert direct["vetoes"] == [VETO_TD_SPEED]
    assert direct["checks"][VETO_TD_SPEED]["missing"] is True
    assert direct["checks"][VETO_TD_SPEED]["status"] == "unverified"
    # Şampiyonda temas varken adayda hiç yoksa temas oranı düşüşü (violation).
    dropped_all = evaluate_safety(cm, inc)
    assert dropped_all["checks"][VETO_TD_SPEED]["touchdown_drop"] is True
    assert dropped_all["checks"][VETO_TD_SPEED]["status"] == "violation"


def test_veto_speed_track_relative_absolute_cap_and_missing() -> None:
    # Göreli sınır +%10: şampiyon 10 → aday 11.0 geçer, 11.01 ihlal.
    inc = _uniform_rows(4, prefix="s", speed_track_rms_kt=10.0)
    ok = _uniform_rows(4, prefix="s", speed_track_rms_kt=11.0)
    assert VETO_SPEED_TRACK not in evaluate_safety(ok, inc)["vetoes"]
    bad = _uniform_rows(4, prefix="s", speed_track_rms_kt=11.01)
    safety_bad = evaluate_safety(bad, inc)
    assert VETO_SPEED_TRACK in safety_bad["vetoes"]
    check = safety_bad["checks"][VETO_SPEED_TRACK]
    assert check["rel_violation"] is True and check["abs_violation"] is False
    assert check["relative_limit_kt"] == pytest.approx(11.0)

    # Mutlak tavan 25 kt: şampiyon 24, aday 25.8 (≤ 1.10×24 = 26.4 ama > 25).
    inc24 = _uniform_rows(4, prefix="s", speed_track_rms_kt=24.0)
    cap = _uniform_rows(4, prefix="s", speed_track_rms_kt=25.8)
    safety_cap = evaluate_safety(cap, inc24)
    assert VETO_SPEED_TRACK in safety_cap["vetoes"]
    check_cap = safety_cap["checks"][VETO_SPEED_TRACK]
    assert check_cap["abs_violation"] is True and check_cap["rel_violation"] is False
    assert check_cap["abs_cap_applies"] is True

    # D3 kalibrasyonu — KOŞULLU mutlak tavan: gerçek uçuşlarda hız takibi ~100 kt
    # (şampiyon 107,6 gibi > 25) → tavan devre dışı, yalnız göreli +%10 geçerli.
    inc_real = _uniform_rows(4, prefix="s", speed_track_rms_kt=107.6)
    better_fast = evaluate_safety(
        _uniform_rows(4, prefix="s", speed_track_rms_kt=102.0), inc_real
    )
    assert better_fast["vetoes"] == []
    check_bf = better_fast["checks"][VETO_SPEED_TRACK]
    assert check_bf["abs_cap_applies"] is False and check_bf["status"] == "ok"
    assert check_bf["abs_violation"] is False and check_bf["rel_violation"] is False
    too_slow = evaluate_safety(
        _uniform_rows(4, prefix="s", speed_track_rms_kt=130.0), inc_real
    )
    assert too_slow["vetoes"] == [VETO_SPEED_TRACK]
    check_ts = too_slow["checks"][VETO_SPEED_TRACK]
    assert check_ts["abs_cap_applies"] is False
    assert check_ts["rel_violation"] is True and check_ts["abs_violation"] is False

    # Şampiyon tam 25,0 (tavanı sağlıyor) → tavan uygulanır: aday 25,5 > 25 → abs veto;
    # göreli sınır 27,5 olduğundan rel_violation False.
    inc_25 = _uniform_rows(4, prefix="s", speed_track_rms_kt=25.0)
    cap_25 = evaluate_safety(_uniform_rows(4, prefix="s", speed_track_rms_kt=25.5), inc_25)
    assert cap_25["vetoes"] == [VETO_SPEED_TRACK]
    check_25 = cap_25["checks"][VETO_SPEED_TRACK]
    assert check_25["abs_cap_applies"] is True
    assert check_25["abs_violation"] is True and check_25["rel_violation"] is False
    # 25,0 → 25,0 eşitlik: tavan uygulanır ama ihlal yok.
    equal_25 = evaluate_safety(_uniform_rows(4, prefix="s", speed_track_rms_kt=25.0), inc_25)
    assert equal_25["vetoes"] == [] and equal_25["checks"][VETO_SPEED_TRACK]["abs_cap_applies"] is True

    # Şampiyon medyanı yokken yalnız mutlak tavan uygulanır (eski davranış).
    inc_none = _uniform_rows(4, prefix="s", speed_track_rms_kt=None)
    none_ok = evaluate_safety(_uniform_rows(4, prefix="s", speed_track_rms_kt=20.0), inc_none)
    assert VETO_SPEED_TRACK not in none_ok["vetoes"]
    assert none_ok["checks"][VETO_SPEED_TRACK]["abs_cap_applies"] is True
    assert VETO_SPEED_TRACK in evaluate_safety(
        _uniform_rows(4, prefix="s", speed_track_rms_kt=26.0), inc_none
    )["vetoes"]

    cand, inc_p = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    c = clone(cand)
    for row in c:
        row["speed_track_rms_kt"] = row["speed_track_rms_kt"] + 3.0
    result = _safety_case(c, inc_p)
    assert result["veto_reasons"] == [VETO_SPEED_TRACK]
    check_rel = result["safety"]["checks"][VETO_SPEED_TRACK]
    assert check_rel["rel_violation"] is True
    assert check_rel["abs_cap_applies"] is True
    assert any("tavan uygulanır=" in text for text in result["reasons"])

    # Adayda alan hiç yok → unverified veto.
    cm = _uniform_rows(4, prefix="s", speed_track_rms_kt=None)
    direct = evaluate_safety(cm, _uniform_rows(4, prefix="s", speed_track_rms_kt=9.0))
    assert direct["vetoes"] == [VETO_SPEED_TRACK]
    assert direct["checks"][VETO_SPEED_TRACK]["status"] == "unverified"


def test_combined_veto_order_and_veto_blocks_strong_fuel_gain() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    c = clone(cand)
    for row in c:
        if row["td_speed_error_kt"] is not None:
            row["td_speed_error_kt"] = row["td_speed_error_kt"] + 25.0
        row["speed_track_rms_kt"] = row["speed_track_rms_kt"] + 3.0
    for row in c:
        if row["outcome"] == "full_success" and row["td_speed_error_kt"] is not None:
            row["outcome"] = "failure"
            row["failure_reasons"] = ["crash"]
            break
    result = _safety_case(c, inc)
    # Sabit sıra: crash → G → temas hızı → hız takibi.
    assert result["veto_reasons"] == [VETO_CRASH, VETO_TD_SPEED, VETO_SPEED_TRACK]
    assert [code for code in result["safety"]["checks"]] == [
        VETO_CRASH, VETO_HARD_LANDING, VETO_LANDING_G, VETO_TD_SPEED, VETO_SPEED_TRACK
    ]

    # Veto varken güçlü yakıt iyileşmesi (%10, GA tamamen < 0) bile held.
    cand2, inc2 = make_pool(7020, 250, fuel_gain=0.10, noise_cv=0.06)
    c2 = clone(cand2)
    c2[3]["crash_cause"] = "solver"
    result2 = evaluate(c2, inc2)
    assert result2["decision"] == DECISION_HELD
    assert result2["veto_reasons"] == [VETO_CRASH]
    assert result2["next_n"] is None and result2["flights_needed"] is None
    assert result2["fuel_ci95"][1] < 0.0  # yakıt kanıtı güçlü ama terfi yok
    assert any("güvenlik vetosu" in text for text in result2["reasons"])


# ------------------------------------------------------------------ 3) yavaş aday / yakıt çiftleri


def test_slow_candidate_rejected_despite_fuel_gain() -> None:
    specs = [
        ("both", "bad32", "bad25", [VETO_TD_SPEED, VETO_SPEED_TRACK]),
        ("speed_only", "bad32", "normal", [VETO_SPEED_TRACK]),
        ("td_only", "normal", "bad25", [VETO_TD_SPEED]),
    ]
    for _label, speed_mode, td_mode, expected in specs:
        cand, inc = make_pool(
            7101, 250, fuel_gain=0.10, noise_cv=0.06,
            cand_speed=speed_mode, cand_td=td_mode,
        )
        result = evaluate(cand, inc)
        assert result["decision"] == DECISION_HELD
        assert result["next_n"] is None
        assert result["veto_reasons"] == expected
        assert result["fuel_ci95"][1] < 0.0  # yavaş uçarak yakıt kazanmış olsa da


def test_distance_shift_all_excluded_and_partial_excluded() -> None:
    cand, inc = make_pool(7102, 250, fuel_gain=0.10, noise_cv=0.06, cand_distance_scale=1.10)
    at250 = evaluate(cand, inc)
    assert at250["n_fuel_pairs"] == 0
    assert at250["n_fuel_excluded_distance"] == at250["n_both_full_success"]
    assert at250["n_fuel_excluded_distance"] > 0
    assert at250["decision"] == DECISION_NEED_MORE and at250["next_n"] == ESCALATE_PAIRS
    assert at250["flights_needed"] == 250
    assert at250["fuel_coverage_ok"] is False
    cand500, inc500 = make_pool(7102, 500, fuel_gain=0.10, noise_cv=0.06, cand_distance_scale=1.10)
    at500 = evaluate(cand500, inc500)
    assert at500["n_fuel_pairs"] == 0
    assert at500["decision"] == DECISION_HELD and at500["next_n"] is None

    # Kısmi mesafe farkı: ilk 50 çiftin aday rotası %5 uzun → yalnız onlar dışlanır.
    cand, inc = make_pool(7103, 250, fuel_gain=0.10, noise_cv=0.06)
    for row in cand[:50]:
        row["distance_nm"] = row["distance_nm"] * 1.05
        row["fuel_used_kg"] = row["fuel_used_kg"] * 1.05
    partial = evaluate(cand, inc)
    assert partial["n_fuel_excluded_distance"] > 0
    assert partial["n_fuel_pairs"] + partial["n_fuel_excluded_distance"] == partial["n_both_full_success"]
    assert partial["decision"] == DECISION_PROMOTED


def test_fuel_pair_rules_common_full_derivation_distance_boundary() -> None:
    cand, inc = make_pool(7104, 20, fuel_gain=0.10, noise_cv=0.05)
    _force_full_success(cand)
    _force_full_success(inc)
    cand[0]["outcome"] = "partial_success"
    cand[0]["failure_reasons"] = ["goaround_abort"]
    inc[1]["outcome"] = "failure"
    inc[1]["failure_reasons"] = ["runway_exit"]
    cand[2]["fuel_per_nm_kg"] = None
    cand[2]["fuel_used_kg"] = None
    expected_derived = cand[3]["fuel_used_kg"] / cand[3]["distance_nm"]
    cand[3]["fuel_per_nm_kg"] = None  # fuel_used_kg / distance_nm'den türetilecek
    cand[4]["distance_nm"] = cand[4]["distance_nm"] * 1.03  # ±%2 dışı → dışlanır
    cand[5]["distance_nm"] = cand[5]["distance_nm"] * 1.015  # ±%2 içi → kalır
    fuel = collect_fuel_pairs(cand, inc)
    pair_by_id = {pair["scenario_id"]: pair for pair in fuel["pairs"]}
    derived_pair = pair_by_id.get(cand[3]["scenario_id"])
    edge_pair = pair_by_id.get(cand[5]["scenario_id"])
    assert fuel["n_matched"] == 20
    assert fuel["n_excluded_outcome"] == 2
    assert fuel["n_excluded_missing_fuel"] == 1
    assert fuel["n_excluded_distance"] == 1
    assert fuel["n_both_full_success"] == 18
    assert fuel["n_fuel_pairs"] == 16
    assert len(fuel["pairs"]) == 16 and len(fuel["diffs"]) == 16
    assert derived_pair is not None
    assert derived_pair["candidate_fuel_per_nm_kg"] == pytest.approx(expected_derived, abs=1e-12)
    assert edge_pair is not None
    assert edge_pair["distance_rel_diff"] == pytest.approx(0.015, abs=1e-9)
    for excluded_index in (0, 2, 4):
        assert cand[excluded_index]["scenario_id"] not in pair_by_id
    assert inc[1]["scenario_id"] not in pair_by_id

    # ±%2 sınırı: tam 1.02 kabul (sınır dahil), 1.0201 dışarı.
    cand_rows = [
        _uniform_rows(1, prefix="b0", fuel=3.0, distance=100.0)[0],
        _uniform_rows(1, prefix="b1", fuel=3.0, distance=100.0)[0],
        _uniform_rows(1, prefix="b2", fuel=3.0, distance=100.0)[0],
    ]
    inc_rows = [
        _uniform_rows(1, prefix="b0", fuel=3.2, distance=100.0)[0],
        _uniform_rows(1, prefix="b1", fuel=3.2, distance=100.0)[0],
        _uniform_rows(1, prefix="b2", fuel=3.2, distance=100.0)[0],
    ]
    cand_rows[0]["distance_nm"] = 102.0  # rel diff = +0.02 → kabul
    cand_rows[1]["distance_nm"] = 102.01  # rel diff = +0.0201 → dışarı
    cand_rows[2]["distance_nm"] = 97.99  # −0.0201 → dışarı
    boundary = collect_fuel_pairs(cand_rows, inc_rows)
    assert boundary["n_fuel_pairs"] == 1
    assert boundary["n_excluded_distance"] == 2
    assert boundary["pairs"][0]["scenario_id"] == "b0-0"
    assert boundary["pairs"][0]["delta_kg_per_nm"] == pytest.approx(-0.2)
    # Mesafesi eksik çift kabul edilir (hız şartı güvenlik kapısındadır).
    no_dist = collect_fuel_pairs(
        [{**_uniform_rows(1, prefix="nd", fuel=3.0)[0], "distance_nm": None, "fuel_used_kg": None}],
        [_uniform_rows(1, prefix="nd", fuel=3.2)[0]],
    )
    assert no_dist["n_fuel_pairs"] == 1 and no_dist["pairs"][0]["distance_rel_diff"] is None


def test_fuel_pairs_arithmetic_infra_pairs_and_bootstrap_determinism() -> None:
    # diff = aday − şampiyon; ortalama ve göreli delta tanımları.
    cand = _uniform_rows(4, prefix="p", fuel=2.8, distance=400.0)
    inc = _uniform_rows(4, prefix="p", fuel=3.2, distance=400.0)
    pairs = collect_fuel_pairs(cand, inc)
    assert all(pair["delta_kg_per_nm"] == pytest.approx(-0.4) for pair in pairs["pairs"])
    result = evaluate_promotion(cand, inc, n_flights=8)
    assert result["fuel_delta_kg_per_nm"] == pytest.approx(-0.4)
    assert result["fuel_rel_delta"] == pytest.approx(-0.4 / 3.2)
    assert result["fuel_candidate_mean_kg_per_nm"] == pytest.approx(2.8)
    assert result["fuel_incumbent_mean_kg_per_nm"] == pytest.approx(3.2)
    assert result["decision"] == DECISION_NEED_MORE and result["next_n"] == CONFIRM_PAIRS

    # infra_failure satırları dışarıda; yinelenen scenario_id'de ilk satır kazanır.
    c = _uniform_rows(4, prefix="q", fuel=2.8)
    i = _uniform_rows(4, prefix="q", fuel=3.2)
    c_infra = {**c[0], "scenario_id": "q-infra", "infra_failure": True,
               "outcome": "failure", "failure_reasons": ["crash"]}
    i_infra = {**i[0], "scenario_id": "i-infra", "infra_failure": True,
               "outcome": "failure", "failure_reasons": ["crash"]}
    dup = {**c[0], "outcome": "failure", "failure_reasons": ["crash"]}
    cand_only = _uniform_rows(1, prefix="candonly", fuel=2.8)[0]
    inc_only = _uniform_rows(1, prefix="inconly", fuel=3.2)[0]
    res = evaluate_promotion(
        c + [c_infra, dup, cand_only], i + [i_infra, inc_only], n_flights=8
    )
    assert res["n_pairs"] == 4 and res["n_pairs_available"] == 4
    assert res["n_infra_excluded"] == {"candidate": 1, "incumbent": 1}
    assert res["n_candidate_only"] == 1 and res["n_incumbent_only"] == 1
    assert res["veto_reasons"] == []
    assert res["fuel_delta_kg_per_nm"] == pytest.approx(-0.4)

    # max_pairs / n_flights kademe bütçeleri.
    cand, inc = make_pool(7001, 20, fuel_gain=0.05, noise_cv=0.08)
    assert evaluate_promotion(cand, inc, max_pairs=5)["n_pairs"] == 5
    assert collect_fuel_pairs(cand, inc, max_pairs=5)["n_matched"] == 5
    assert evaluate_promotion(cand, inc, n_flights=10)["n_pairs"] == 5
    both = evaluate_promotion(cand, inc, max_pairs=3, n_flights=10)
    assert both["n_pairs"] == 3 and both["n_pairs_available"] == 20

    # Bootstrap determinizmi: aynı havuz + aynı tohum → aynı GA.
    c250, i250 = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    r1 = evaluate(c250, i250)
    r2 = evaluate(clone(c250), clone(i250))
    assert r1["fuel_ci95"] == r2["fuel_ci95"]
    assert r1["fuel_delta_kg_per_nm"] == r2["fuel_delta_kg_per_nm"]
    assert r1["fuel_rel_delta"] == r2["fuel_rel_delta"]
    assert r1["bootstrap"] == {
        "method": "paired_percentile",
        "samples": w12.W12_BOOTSTRAP_SAMPLES,
        "seed": w12.W12_BOOTSTRAP_SEED,
        "confidence": w12.W12_CONFIDENCE,
    }
    # Bootstrap örneklem sayısı GA genişliğini etkiler (daha az örnek → farklı uçlar).
    small_boot = evaluate(c250, i250, bootstrap_samples=50)
    assert small_boot["fuel_ci95"] != r1["fuel_ci95"]
    assert small_boot["fuel_ci95"][1] < 0.0


# ------------------------------------------------------------------ 4) Pareto


def test_pareto_three_and_two_criteria_layers() -> None:
    three = [
        {"candidate_id": "A", "fuel_per_nm_kg": 3.0, "empty_kg": 6400.0, "landing_distance_m": 500.0},
        {"candidate_id": "B", "fuel_per_nm_kg": 2.8, "empty_kg": 6300.0, "landing_distance_m": 480.0},
        {"candidate_id": "C", "fuel_per_nm_kg": 3.1, "empty_kg": 6200.0, "landing_distance_m": 450.0},
        {"candidate_id": "E", "fuel_per_nm_kg": 3.0, "empty_kg": 6450.0, "landing_distance_m": 470.0},
    ]
    r3 = pareto_rank(three)
    assert r3["criteria"] == ["fuel_per_nm_kg", "empty_kg", "landing_distance_m"]
    assert r3["layers"] == [["B", "C", "E"], ["A"]]
    assert r3["front"] == ["B", "C", "E"]
    assert r3["ranks"] == {"B": 0, "C": 0, "E": 0, "A": 1}
    assert r3["dominated_by"]["A"] == ["B"]
    assert r3["dominated_by"]["E"] == []
    assert r3["excluded"] == {} and r3["ignored_optional"] == []

    two = [dict(item) for item in three]
    for item in two:
        item.pop("landing_distance_m")
    r2 = pareto_rank(two)
    assert r2["criteria"] == ["fuel_per_nm_kg", "empty_kg"]
    assert r2["layers"] == [["B", "C"], ["A"], ["E"]]
    assert r2["front"] == ["B", "C"]
    assert r2["ranks"] == {"B": 0, "C": 0, "A": 1, "E": 2}
    assert r2["dominated_by"]["A"] == ["B"]
    assert r2["dominated_by"]["E"] == ["A", "B"]
    assert r2["ignored_optional"] == []
    assert r2["values"]["B"] == {"fuel_per_nm_kg": 2.8, "empty_kg": 6300.0}


def test_pareto_mapping_nested_metrics_excluded_and_optional_ignored() -> None:
    mapping = {
        "uçak-a": {"metrics": {"fuel_per_nm_kg": 3.0, "empty_kg": 6400.0}},
        "uçak-b": {"metrics": {"fuel_per_nm_kg": 2.9, "empty_kg": 6500.0}},
        "uçak-c": {"metrics": {"fuel_per_nm_kg": 3.1, "empty_kg": 6200.0}},
        "uçak-d": {"metrics": {"fuel_per_nm_kg": 3.2, "empty_kg": 6600.0}},
    }
    rm = pareto_rank(mapping)
    assert rm["layers"] == [["uçak-a", "uçak-b", "uçak-c"], ["uçak-d"]]
    assert rm["criteria"] == ["fuel_per_nm_kg", "empty_kg"]

    # Eksik kriterli aday sıralama dışı; iniş mesafesi kısmen doluysa yok sayılır.
    rex = pareto_rank(
        [
            {"id": "X", "fuel_per_nm_kg": 3.0, "empty_kg": 6400.0, "landing_distance_m": 500.0},
            {"id": "Y", "fuel_per_nm_kg": 2.9, "empty_kg": None},
        ]
    )
    assert rex["layers"] == [["X"]]
    assert rex["excluded"] == {"Y": "eksik_kriter:empty_kg"}
    assert rex["ranks"] == {"X": 0}
    assert rex["criteria"] == ["fuel_per_nm_kg", "empty_kg"]
    assert rex["ignored_optional"] == ["landing_distance_m"]

    # Eşit adaylar aynı katmanda; iç içe values/summary kabul; açık criteria.
    equal = pareto_rank(
        [
            {"name": "a", "values": {"fuel_per_nm_kg": 3.0, "empty_kg": 6300.0}},
            {"name": "b", "summary": {"fuel_per_nm_kg": 3.0, "empty_kg": 6300.0}},
        ]
    )
    assert equal["layers"] == [["a", "b"]]
    explicit = pareto_rank(
        [
            {"id": "a", "fuel_per_nm_kg": 2.8, "empty_kg": 6300.0},
            {"id": "b", "fuel_per_nm_kg": 3.0, "empty_kg": 6300.0},
        ],
        criteria=["fuel_per_nm_kg", "empty_kg"],
    )["layers"]
    assert explicit == [["a"], ["b"]]

    assert pareto_rank([])["layers"] == []
    assert pareto_rank([])["criteria"] == []
    with pytest.raises(TypeError):
        pareto_rank([["not", "mapping"]])  # type: ignore[list-item]
    with pytest.raises(TypeError):
        pareto_rank({"a": "not-mapping"})  # type: ignore[dict-item]
    with pytest.raises(TypeError):
        pareto_rank("abc")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="yinelenen"):
        pareto_rank(
            [
                {"id": "a", "fuel_per_nm_kg": 2.8, "empty_kg": 6300.0},
                {"id": "a", "fuel_per_nm_kg": 3.0, "empty_kg": 6300.0},
            ]
        )
    with pytest.raises(ValueError, match="kriteri yok"):
        pareto_rank([{"id": "a", "baska": 6300.0}])  # hiçbir Pareto ölçütü yok
    # Yalnız bir zorunlu ölçüt varsa o ölçütle sıralar (fuel yoksa empty_kg).
    only_empty = pareto_rank([{"id": "a", "empty_kg": 6300.0}])
    assert only_empty["criteria"] == ["empty_kg"] and only_empty["layers"] == [["a"]]


def test_pareto_dominates_helper() -> None:
    assert pareto_dominates(
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0},
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6001.0},
        ["fuel_per_nm_kg", "empty_kg"],
    )
    # Eşitlik baskınlık değildir.
    assert not pareto_dominates(
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0},
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0},
        ["fuel_per_nm_kg", "empty_kg"],
    )
    # Eksik değer +sonsuz (en kötü): eksik taraf baskınlık kuramaz; diğer ölçütler uygunsa kurar.
    assert not pareto_dominates(
        {"fuel_per_nm_kg": 2.0},
        {"fuel_per_nm_kg": 3.0, "empty_kg": 6000.0},
        ["fuel_per_nm_kg", "empty_kg"],
    )
    assert pareto_dominates(
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0},
        {"fuel_per_nm_kg": 3.0},
        ["fuel_per_nm_kg", "empty_kg"],
    )
    assert not pareto_dominates({}, {}, [])
    # Varsayılan criteria = PARETO_CRITERIA.
    assert pareto_dominates(
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0, "landing_distance_m": 500.0},
        {"fuel_per_nm_kg": 2.0, "empty_kg": 6000.0, "landing_distance_m": 501.0},
    )


def test_evaluate_promotion_pareto_block_two_three_and_tradeoff() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    # Meta yok → yalnız yakıt ortak ölçüt; aday baskın.
    no_meta = evaluate_promotion(cand, inc)
    p = no_meta["pareto"]
    assert p["shared_criteria"] == ["fuel_per_nm_kg"]
    assert p["candidate_dominates"] is True and p["incumbent_dominates"] is False
    assert p["landing_distance_used"] is False
    assert "2 ölçütlü" in p["note"] or "ortak Pareto" in p["note"] or "1" not in p["note"]
    assert no_meta["decision"] == DECISION_PROMOTED

    # Meta ile iki ölçütlü Pareto (yakıt + boş kütle).
    with_meta = evaluate(cand, inc)
    p2 = with_meta["pareto"]
    assert p2["shared_criteria"] == ["fuel_per_nm_kg", "empty_kg"]
    assert p2["landing_distance_used"] is False
    assert p2["candidate_dominates"] is True
    assert "2 ölçütlü Pareto" in p2["note"] and "landing_distance_m" in p2["note"]

    # Satırlarda landing_distance_m varsa üçüncü ölçüt devreye girer; aday daha kötü → takas.
    c = clone(cand)
    i = clone(inc)
    for row in c:
        row["landing_distance_m"] = 520.0
    for row in i:
        row["landing_distance_m"] = 500.0
    trade = evaluate(c, i)
    p3 = trade["pareto"]
    assert p3["landing_distance_used"] is True
    assert p3["shared_criteria"] == ["fuel_per_nm_kg", "empty_kg", "landing_distance_m"]
    assert p3["candidate"]["landing_distance_m"] == pytest.approx(520.0)
    assert p3["incumbent"]["landing_distance_m"] == pytest.approx(500.0)
    assert p3["candidate_dominates"] is False and p3["incumbent_dominates"] is False
    assert p3["layers"] == [["candidate", "incumbent"]]
    assert p3["ranks"] == {"candidate": 0, "incumbent": 0}
    assert trade["decision"] == DECISION_PROMOTED  # karar yalnız yakıt GA'sına bağlı
    assert "3 ölçütlü Pareto" in p3["note"]
    # Boş kütle meta'dan farklı: aday daha hafifse Pareto adayı daha da baskın olur.
    lighter = evaluate_promotion(
        cand, inc,
        candidate_meta={"empty_kg": 6300.0}, incumbent_meta={"empty_kg": 6400.0},
    )
    assert lighter["pareto"]["candidate"]["empty_kg"] == pytest.approx(6300.0)
    assert lighter["pareto"]["candidate_dominates"] is True
    # Meta iç içe mass / aircraft_def.mass kabul edilir; satır empty_kg medyanı yedek.
    nested = evaluate_promotion(
        cand, inc,
        candidate_meta={"aircraft_def": {"mass": {"empty_kg": 6300.0}}},
        incumbent_meta={"mass": {"empty_kg": 6400.0}},
    )
    assert nested["pareto"]["candidate"]["empty_kg"] == pytest.approx(6300.0)
    assert nested["pareto"]["incumbent"]["empty_kg"] == pytest.approx(6400.0)


# ------------------------------------------------------------------ 5) 250 → 500 kademesi


def test_ladder_n40_never_promoted_even_if_significant() -> None:
    # (e2) n=40, güçlü anlamlı iyileşme → örneklem yetersiz → need_more/250.
    c, i = make_pool(7201, 40, fuel_gain=0.05, noise_cv=0.02)
    r_sig = evaluate(c, i)
    assert r_sig["decision"] == DECISION_NEED_MORE
    assert r_sig["next_n"] == CONFIRM_PAIRS
    assert r_sig["flights_needed"] == CONFIRM_PAIRS - 40
    assert r_sig["sample_ok"] is False and r_sig["rung"] == "insufficient"
    assert r_sig["fuel_ci95"] is not None and r_sig["fuel_ci95"][1] < 0.0

    # (e) n=40 tipik gürültü → need_more/250.
    c, i = make_pool(7202, 40, fuel_gain=0.05, noise_cv=0.16)
    r_typ = evaluate(c, i)
    assert r_typ["decision"] == DECISION_NEED_MORE
    assert r_typ["next_n"] == CONFIRM_PAIRS and r_typ["flights_needed"] == 210
    assert r_typ["n_pairs"] == 40


def test_ladder_boundary_249_vs_250() -> None:
    c249, i249 = make_pool(7305, 249, fuel_gain=0.05, noise_cv=0.06)
    r249 = evaluate(c249, i249)
    c250, i250 = make_pool(7305, 250, fuel_gain=0.05, noise_cv=0.06)
    r250 = evaluate(c250, i250)
    assert r249["decision"] == DECISION_NEED_MORE
    assert r249["next_n"] == CONFIRM_PAIRS and r249["flights_needed"] == 1
    assert r249["n_pairs"] == 249 and r249["sample_ok"] is False
    assert r250["decision"] == DECISION_PROMOTED
    assert r250["next_n"] is None and r250["flights_needed"] is None
    assert r250["n_pairs"] == 250 and r250["sample_ok"] is True
    assert r250["fuel_ci95"][1] < 0.0


def test_ladder_250_to_500_escalation_promoted_and_held() -> None:
    # Deterministik tohumlar (A4 tam koşusunun doğrulama havuzu): 7205 → promoted, 7226 → held.
    for seed, expected_500 in ((7205, DECISION_PROMOTED), (7226, DECISION_HELD)):
        c500, i500 = make_pool(seed, 500, fuel_gain=0.025, noise_cv=0.14)
        r250 = evaluate(c500, i500, max_pairs=250)
        assert r250["decision"] == DECISION_NEED_MORE, seed
        assert r250["next_n"] == ESCALATE_PAIRS
        assert r250["flights_needed"] == 250
        assert r250["sample_ok"] is True and r250["rung"] == "confirm250"
        assert r250["n_pairs"] == 250
        assert r250["fuel_ci95"][0] <= 0.0 <= r250["fuel_ci95"][1]

        # 500 çiftlik havuzun ilk 250'si doğrudan 250 havuzuyla aynı sonucu verir;
        # n_flights=500 de max_pairs=250 ile aynıdır (500 uçuş = 250 çift).
        c250, i250 = make_pool(seed, 250, fuel_gain=0.025, noise_cv=0.14)
        r250_direct = evaluate(c250, i250)
        r250_nflights = evaluate(c500, i500, n_flights=500)
        for other in (r250_direct, r250_nflights):
            assert other["decision"] == r250["decision"] == DECISION_NEED_MORE
            assert other["next_n"] == ESCALATE_PAIRS
            assert other["n_pairs"] == 250
            assert other["fuel_delta_kg_per_nm"] == pytest.approx(r250["fuel_delta_kg_per_nm"])
            assert other["fuel_ci95"] == r250["fuel_ci95"]

        r500 = evaluate(c500, i500)
        assert r500["decision"] == expected_500, seed
        assert r500["next_n"] is None and r500["flights_needed"] is None
        assert r500["n_pairs"] == 500 and r500["rung"] == "confirm500"
        assert r500["veto_reasons"] == []


def test_ladder_500_promoted_regression_inconclusive_and_empty() -> None:
    # 500'de anlamlı iyileşme → promoted.
    c500, i500 = make_pool(7302, 500, fuel_gain=0.05, noise_cv=0.08)
    r_prom = evaluate(c500, i500)
    assert r_prom["decision"] == DECISION_PROMOTED
    assert r_prom["next_n"] is None and r_prom["n_pairs"] == 500
    assert r_prom["fuel_ci95"][1] < 0.0 and r_prom["rung"] == "confirm500"

    # 500'de anlamlı gerileme → held (veto yok).
    c_reg, i_reg = make_pool(7303, 500, fuel_gain=-0.05, noise_cv=0.08)
    r_reg = evaluate(c_reg, i_reg)
    assert r_reg["decision"] == DECISION_HELD and r_reg["next_n"] is None
    assert r_reg["veto_reasons"] == [] and r_reg["fuel_ci95"][0] > 0.0
    assert any("anlamlı gerileme" in text for text in r_reg["reasons"])

    # 500'de belirsiz (tam simetrik +0.05 / −0.05 farklar) → held.
    c_sym, i_sym = make_pool(7301, 500, fuel_gain=0.0, noise_cv=0.0)
    _force_full_success(c_sym)
    _force_full_success(i_sym)
    for idx, (cand_row, inc_row) in enumerate(zip(c_sym, i_sym, strict=True)):
        inc_row["fuel_per_nm_kg"] = 3.2
        inc_row["fuel_used_kg"] = 3.2 * inc_row["distance_nm"]
        cand_fuel = 3.25 if idx % 2 == 0 else 3.15
        cand_row["fuel_per_nm_kg"] = cand_fuel
        cand_row["fuel_used_kg"] = cand_fuel * cand_row["distance_nm"]
    r_inc = evaluate(c_sym, i_sym)
    assert r_inc["decision"] == DECISION_HELD and r_inc["next_n"] is None
    assert r_inc["n_pairs"] == 500 and r_inc["n_fuel_pairs"] == 500
    assert r_inc["fuel_delta_kg_per_nm"] == pytest.approx(0.0, abs=1e-12)
    assert r_inc["fuel_rel_delta"] == pytest.approx(0.0, abs=1e-12)
    assert r_inc["fuel_ci95"][0] <= 0.0 <= r_inc["fuel_ci95"][1]
    assert r_inc["veto_reasons"] == []
    assert any("500 çiftte de anlamlı değil" in text for text in r_inc["reasons"])

    # Boş havuz ve max_pairs=0 → need_more/250.
    r_empty = evaluate_promotion([], [])
    assert r_empty["decision"] == DECISION_NEED_MORE
    assert r_empty["next_n"] == CONFIRM_PAIRS and r_empty["n_pairs"] == 0
    assert r_empty["flights_needed"] == 250
    assert r_empty["veto_reasons"] == [] and r_empty["fuel_ci95"] is None
    assert r_empty["safety"]["vetoes"] == []
    c_zero, i_zero = make_pool(7304, 10, fuel_gain=0.05)
    r_zero = evaluate(c_zero, i_zero, max_pairs=0)
    assert r_zero["decision"] == DECISION_NEED_MORE
    assert r_zero["next_n"] == CONFIRM_PAIRS and r_zero["n_pairs"] == 0
    assert r_zero["n_pairs_available"] == 10


def test_ladder_deterministic_summary_fields() -> None:
    cand, inc = make_pool(7205, 500, fuel_gain=0.025, noise_cv=0.14)
    result = evaluate(cand, inc, max_pairs=250)
    for key in (
        "decision",
        "next_n",
        "flights_needed",
        "veto_reasons",
        "fuel_delta_kg_per_nm",
        "fuel_ci95",
        "fuel_rel_delta",
        "n_pairs",
        "n_candidate_only",
        "n_incumbent_only",
        "n_fuel_pairs",
        "n_fuel_excluded_outcome",
        "n_fuel_excluded_missing_fuel",
        "n_fuel_excluded_distance",
        "pareto",
        "safety",
        "score_version",
        "reasons",
        "sample_ok",
        "rung",
        "fuel_coverage_ok",
        "confidence",
        "bootstrap",
        "thresholds",
        "outcome_stats",
    ):
        assert key in result, key
    assert result["flights_needed"] == result["next_n"] - result["n_pairs"]
    assert result["thresholds"]["confirm_pairs"] == 250
    assert result["thresholds"]["escalate_pairs"] == 500
    assert result["thresholds"]["max_landing_g"] == 3.0
    assert result["thresholds"]["max_td_speed_error_kt"] == 15.0
    assert result["outcome_stats"] is not None and "p_value" in result["outcome_stats"]
    assert any("W10 paired_outcome_stats" in text for text in result["reasons"])


# ------------------------------------------------------------------ 6) eski W10 satırları


def test_legacy_w10_rows_without_new_fields_are_held() -> None:
    cand, inc = make_pool(7001, 250, fuel_gain=0.05, noise_cv=0.08)
    legacy_c = [
        {
            "scenario_id": row["scenario_id"],
            "outcome": row["outcome"],
            "max_g": 2.0,
            "max_g_land": row["max_g_land"],
            "failure_reasons": row["failure_reasons"],
        }
        for row in cand[:40]
    ]
    legacy_i = [
        {
            "scenario_id": row["scenario_id"],
            "outcome": row["outcome"],
            "max_g": 2.0,
            "max_g_land": row["max_g_land"],
            "failure_reasons": row["failure_reasons"],
        }
        for row in inc[:40]
    ]
    result = evaluate(legacy_c, legacy_i)
    assert result["decision"] == DECISION_HELD
    assert result["next_n"] is None
    assert result["veto_reasons"] == [VETO_TD_SPEED, VETO_SPEED_TRACK]
    assert result["safety"]["checks"][VETO_TD_SPEED]["missing"] is True
    assert result["safety"]["checks"][VETO_SPEED_TRACK]["status"] == "unverified"
    assert result["safety"]["status"] == "unverified"
    assert result["n_fuel_pairs"] == 0  # yakıt alanı da yok → terfi kanıtı yok


# ------------------------------------------------------------------ 7) kısaltılmış Monte Carlo


def _run_mc(
    *,
    base_seed: int,
    repeats: int,
    n_pairs: int,
    make_kwargs: dict[str, Any],
    escalate_n: int,
    do_escalate: bool = True,
) -> dict[str, Any]:
    decisions: Counter[str] = Counter()
    wrong_next_n = 0
    escalation = {"count": 0, "promoted": 0, "held": 0, "need_more": 0}
    for repeat in range(repeats):
        seed = base_seed + repeat
        cand, inc = make_pool(seed, n_pairs, **make_kwargs)
        res = evaluate(cand, inc)
        decisions[res["decision"]] += 1
        if res["decision"] == DECISION_NEED_MORE:
            if res["next_n"] != escalate_n or res["flights_needed"] != escalate_n - n_pairs:
                wrong_next_n += 1
            escalation["count"] += 1
            if do_escalate:
                cand2, inc2 = make_pool(seed, escalate_n, **make_kwargs)
                res2 = evaluate(cand2, inc2)
                if res2["decision"] == DECISION_PROMOTED:
                    escalation["promoted"] += 1
                elif res2["decision"] == DECISION_HELD:
                    escalation["held"] += 1
                else:
                    escalation["need_more"] += 1
    return {
        "repeats": repeats,
        "promoted": decisions[DECISION_PROMOTED],
        "held": decisions[DECISION_HELD],
        "need_more": decisions[DECISION_NEED_MORE],
        "promoted_rate": decisions[DECISION_PROMOTED] / repeats,
        "wrong_next_n": wrong_next_n,
        "escalation": escalation,
    }


def test_monte_carlo_same_candidate_better_slow_and_small_n() -> None:
    # (a) Aynı aday (yakıt kazancı yok), 250 çift, 100 tekrar → terfi ≤ %5.
    same = _run_mc(
        base_seed=910_000, repeats=100, n_pairs=250,
        make_kwargs={"fuel_gain": 0.0, "noise_cv": 0.16}, escalate_n=500,
    )
    assert same["promoted_rate"] <= 0.05, same
    assert same["wrong_next_n"] == 0
    assert same["escalation"]["need_more"] == 0
    assert same["escalation"]["promoted"] + same["escalation"]["held"] == same["escalation"]["count"]

    # (b) %5 daha iyi yakıt adayı (güvenli), 250 çift, 100 tekrar → terfi ≥ %80;
    #     tüm need_more sonuçları next_n == 500.
    better = _run_mc(
        base_seed=920_000, repeats=100, n_pairs=250,
        make_kwargs={"fuel_gain": 0.05, "noise_cv": 0.16}, escalate_n=500,
    )
    assert better["promoted_rate"] >= 0.80, better
    assert better["wrong_next_n"] == 0
    assert better["escalation"]["need_more"] == 0

    # (c) Yavaş aday (yakıt −%10 ama hız takibi bozuk + temas hızı 25 kt), 50 tekrar → %100 held.
    slow = _run_mc(
        base_seed=940_000, repeats=50, n_pairs=250,
        make_kwargs={
            "fuel_gain": 0.10, "noise_cv": 0.16,
            "cand_speed": "bad32", "cand_td": "bad25",
        },
        escalate_n=500,
    )
    assert slow["promoted"] == 0 and slow["need_more"] == 0
    assert slow["held"] == slow["repeats"]

    # (e) n=40, %5 daha iyi aday, 100 tekrar → hiç terfi yok; hepsi need_more/250.
    small = _run_mc(
        base_seed=950_000, repeats=100, n_pairs=40,
        make_kwargs={"fuel_gain": 0.05, "noise_cv": 0.16}, escalate_n=250,
        do_escalate=False,
    )
    assert small["promoted"] == 0
    assert small["need_more"] == small["repeats"]
    assert small["wrong_next_n"] == 0
