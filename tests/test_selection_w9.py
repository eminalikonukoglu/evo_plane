"""W9-B3 seçim kuralı testleri (``orchestrator/selection.py``) — W10 formülüyle.

Kapsam (W9 senaryoları, W10 sabit paydalı skor formülüne göre güncellendi):

* W10 ağırlıkları (başarı ×1.0, yarı ×0.25, G cezası ×0.20, tailstrike cezası
  ×0.10; SABİT payda ``WEIGHT_SUM = 1.55``, eksik anahtar 0): W8'in %100 tam
  başarılı / p99 3.586 adayı %90 / p99 3.205 tabanını GEÇER; ağır G (p99 4.0)
  %100 adayı aynı tabana açık farkla KAYBEDER (hedef max G ≤ 3.0),
* tailstrike 0 iken katkı yoktur (payda değişmez); oran > 0 iken
  ``−min(1.0, 20·rate)`` × 0.10 negatif cezadır,
* sağlam G (``robust_max_g`` üst-2 ortalaması): n=20'de p99 = maksimum (tek
  uç 4.0 g uçuş) iken sağlam G daha düşük kalır ve terfi kararını tek uç uçuş
  tek başına belirlemez (p99 ile held, sağlam G ile promoted),
* G Ceza ölçeği eşikleri (≤ 3.0 → 0 ödül yok, 3.5 → −0.5, ≥ 4.0 doygun −1) ve
  terfi eşiği (0.0001) korunur,
* ``composite_score`` ``max_g_robust`` yoksa eski ``max_g_p99``'a düşer
  (eski çağıranlar/testler aynı).
"""

from __future__ import annotations

import pytest

from metrics.engine import evaluate
from metrics.strategy import MAX_G_LIMIT
from orchestrator.selection import (
    G_HARD,
    G_TARGET,
    HOLD,
    PROMOTE,
    PROMOTION_MARGIN,
    ROBUST_G_TOP_N,
    WEIGHT_MAX_G,
    WEIGHT_PARTIAL,
    WEIGHT_SUCCESS,
    WEIGHT_SUM,
    WEIGHT_TAILSTRIKE,
    CompositeScore,
    _g_component,
    composite_score,
    decide_promotion,
    robust_max_g,
    score,
)

# W8 tabanı: %90 tam başarı, p99 3.205 (tailstrike 0, yarı başarı 0).
BASELINE_W8 = {
    "success_rate": 0.90,
    "partial_success_rate": 0.0,
    "max_g_p99": 3.205,
    "tailstrike_rate": 0.0,
}
# W8 gen_003: %100 tam başarı, p99 3.586 (eski kuralda 0.5121 < 0.5443 → held).
FULL_W8_G3 = {
    "success_rate": 1.0,
    "partial_success_rate": 0.0,
    "max_g_p99": 3.586,
    "tailstrike_rate": 0.0,
}
# Ağır G: %100 tam başarı ama p99 4.0 (karar 16 hedefi ≤ 3.0'ın üstünde).
HEAVY_G_FULL = {
    "success_rate": 1.0,
    "partial_success_rate": 0.0,
    "max_g_p99": 4.0,
    "tailstrike_rate": 0.0,
}


def test_weights_reflect_w10_fixed_denominator() -> None:
    """Ağırlıklar tek yerde ve W10 dengesine göre sabitlenmiş (payda 1.55)."""
    assert (WEIGHT_SUCCESS, WEIGHT_PARTIAL) == (1.0, 0.25)
    assert WEIGHT_MAX_G == 0.2  # G cezası yalnız g > 3.0 iken
    assert WEIGHT_TAILSTRIKE == 0.1  # yalnız > 0 iken ceza, sabit payda
    assert WEIGHT_SUM == 1.55
    assert (
        WEIGHT_SUCCESS + WEIGHT_PARTIAL + WEIGHT_MAX_G + WEIGHT_TAILSTRIKE
        == pytest.approx(WEIGHT_SUM)
    )
    assert ROBUST_G_TOP_N == 2


def test_full_success_candidate_beats_higher_success_baseline() -> None:
    """Senaryo (i): %100 / p99 3.586 adayı %90 / p99 3.205 tabanını geçer."""
    baseline_score = score(BASELINE_W8)
    candidate_score = score(FULL_W8_G3)
    assert baseline_score == pytest.approx((0.90 + 0.2 * (-0.205)) / 1.55)
    assert candidate_score == pytest.approx((1.00 + 0.2 * (-0.586)) / 1.55)
    assert baseline_score == pytest.approx(0.554194, abs=1e-6)
    assert candidate_score == pytest.approx(0.569548, abs=1e-6)

    decision = decide_promotion(FULL_W8_G3, BASELINE_W8)
    assert decision.decision == PROMOTE
    assert decision.promoted is True
    assert decision.candidate_score == pytest.approx(candidate_score)
    assert decision.incumbent_score == pytest.approx(baseline_score)
    assert decision.margin == pytest.approx(0.0238 / 1.55)
    assert decision.margin == pytest.approx(0.015355, abs=1e-6)
    assert decision.margin > PROMOTION_MARGIN


def test_heavy_g_candidate_loses_to_baseline() -> None:
    """Senaryo (iii): p99 4.0 ağır G, %100 adayı %90 / 3.205 tabanına kaybettirir."""
    baseline_score = score(BASELINE_W8)
    heavy_score = score(HEAVY_G_FULL)
    assert heavy_score == pytest.approx((1.0 - 0.2) / 1.55)
    assert heavy_score == pytest.approx(0.516129, abs=1e-6)
    assert baseline_score == pytest.approx(0.554194, abs=1e-6)
    assert heavy_score < baseline_score

    decision = decide_promotion(HEAVY_G_FULL, BASELINE_W8)
    assert decision.decision == HOLD
    assert decision.promoted is False
    assert decision.margin == pytest.approx(heavy_score - baseline_score)
    assert decision.margin == pytest.approx(-0.059 / 1.55)
    assert decision.margin < -0.03  # açık fark: ~−0.038065

    # Sağlam G de ağır (4.0) ise karar aynı kalır (iki taraf da sağlam G kullanır).
    heavy_robust = {**HEAVY_G_FULL, "max_g_robust": 4.0}
    assert decide_promotion(heavy_robust, BASELINE_W8).decision == HOLD


def test_tailstrike_zero_adds_no_constant_and_positive_rate_penalizes() -> None:
    """Senaryo (ii): tailstrike 0 sabit katkı eklemez; > 0 negatif cezadır."""
    soft = {
        "success_rate": 1.0,
        "partial_success_rate": 0.0,
        "max_g_p99": 1.0,
        "tailstrike_rate": 0.0,
    }
    without_tailstrike = {key: value for key, value in soft.items() if key != "tailstrike_rate"}
    # 0 oran: katkı yok, payda yine 1.55 → aynı skor (sabit +0.1 yok).
    assert score(soft) == pytest.approx(score(without_tailstrike))
    assert score(soft) == pytest.approx(1.0 / 1.55)
    assert score(soft) == pytest.approx(0.645161, abs=1e-6)  # eski formül 1.2/1.7 = 0.7059 idi
    comp = composite_score(soft)
    assert comp.tailstrike_component == 0.0
    assert "tailstrike_rate" not in comp.contributions()

    # Oran 0.2: bileşen −min(1, 20·0.2) = −1.0 → katkı 0.10 × (−1.0) = −0.10;
    # pay 1.0 − 0.10 = 0.90, payda SABİT 1.55 → gerçek ceza.
    with_tail = {**soft, "tailstrike_rate": 0.2}
    assert composite_score(with_tail).tailstrike_component == pytest.approx(-1.0)
    assert score(with_tail) == pytest.approx((1.0 - 0.10) / 1.55)
    assert score(with_tail) < score(soft)
    contrib = composite_score(with_tail).contributions()
    assert contrib["tailstrike_rate"] == pytest.approx(-0.10)
    # Aynı aday tailstrike 0 iken kazanır, 0.2 iken kaybeder (ceza ayırt edici).
    assert decide_promotion(soft, with_tail).decision == PROMOTE
    assert decide_promotion(with_tail, soft).decision == HOLD


def test_robust_max_g_top_two_mean() -> None:
    """Üst-2 ortalaması: tek uç 4.0 (kalan 19×1.2) → 2.6; n=1'de değerin kendisi."""
    assert robust_max_g([4.0] + [1.2] * 19) == pytest.approx(2.6)
    assert robust_max_g([4.0]) == pytest.approx(4.0)
    assert robust_max_g([1.2, 2.0]) == pytest.approx(1.6)
    assert robust_max_g([3.0, 1.0, 2.0, float("nan")]) == pytest.approx(2.5)
    assert robust_max_g([]) is None
    assert robust_max_g([None, "x", True, float("nan")]) is None


def test_p99_is_max_at_n20_and_robust_g_does_not_let_one_flight_decide() -> None:
    """Tek uç 4.0 g uçuş p99'u 4.0 yapar; sağlam G 2.5'te kalır ve kararı korur.

    Aday: 20/20 tam başarı; 1 uçuş 4.0 g, 19 uçuş 1.0 g.
    Şampiyon: 18/20 tam başarı (2 kaza); hepsi 2.0 g.
    n=20'de ``ceil(0.99·19)=19`` → p99 = 4.0 (maksimum). W10 formülüyle
    yalnız p99 ile aday 0.8/1.55 = 0.5161 < 0.9/1.55 = 0.5806 kaybeder;
    sağlam G (üst-2 ort. 2.5 → ceza 0) ile 1.0/1.55 = 0.6452 > 0.5806 kazanır.
    Yani tek uç uçuş terfi kararını tek başına belirlemez.
    """
    candidate_summaries = [
        {
            "scenario_id": f"m20-{index:06d}",
            "outcome": "full_success",
            "max_g": 4.0 if index == 0 else 1.0,
            "failure_reasons": [],
            "tailstrike": False,
        }
        for index in range(20)
    ]
    incumbent_summaries = [
        {
            "scenario_id": f"m21-{index:06d}",
            "outcome": "full_success" if index < 18 else "failure",
            "max_g": 2.0,
            "failure_reasons": [] if index < 18 else ["crash"],
            "tailstrike": False,
        }
        for index in range(20)
    ]
    candidate_metrics = evaluate(candidate_summaries, 1)
    incumbent_metrics = evaluate(incumbent_summaries, 1)
    assert candidate_metrics["max_g_p99"] == pytest.approx(4.0)  # p99 = maksimum
    assert incumbent_metrics["max_g_p99"] == pytest.approx(2.0)
    assert candidate_metrics["full_success_rate"] == pytest.approx(1.0)
    assert incumbent_metrics["full_success_rate"] == pytest.approx(0.9)

    candidate_robust = robust_max_g([row["max_g"] for row in candidate_summaries])
    incumbent_robust = robust_max_g([row["max_g"] for row in incumbent_summaries])
    assert candidate_robust == pytest.approx(2.5)  # (4.0 + 1.0) / 2
    assert incumbent_robust == pytest.approx(2.0)

    # Yalnız p99: aday (1.0 − 0.2)/1.55 = 0.8/1.55; şampiyon 0.9/1.55 → held.
    p99_only = decide_promotion(candidate_metrics, incumbent_metrics)
    assert p99_only.decision == HOLD
    assert p99_only.candidate_score == pytest.approx(0.8 / 1.55)
    assert p99_only.incumbent_score == pytest.approx(0.9 / 1.55)

    # Sağlam G: aday 2.5 (≤ 3.0 → ceza 0) → 1.0/1.55; şampiyon 0.9/1.55 → promoted.
    robust_candidate = {**candidate_metrics, "max_g_robust": candidate_robust}
    robust_incumbent = {**incumbent_metrics, "max_g_robust": incumbent_robust}
    robust_decision = decide_promotion(robust_candidate, robust_incumbent)
    assert robust_decision.decision == PROMOTE
    assert robust_decision.candidate_score == pytest.approx(1.0 / 1.55)
    assert robust_decision.incumbent_score == pytest.approx(0.9 / 1.55)
    assert robust_decision.margin == pytest.approx(0.1 / 1.55)
    assert robust_decision.margin > PROMOTION_MARGIN

    # composite_score: max_g_robust varsa onu kullanır; yoksa p99'a düşer.
    with_robust = composite_score(robust_candidate)
    assert with_robust.g_value == pytest.approx(2.5)
    assert with_robust.g_component == 0.0  # 3.0 altı ödül/ceza yok
    legacy = composite_score(candidate_metrics)
    assert legacy.g_value == pytest.approx(4.0)
    assert legacy.g_component == -1.0
    assert legacy.value < with_robust.value


def test_g_component_thresholds_and_legacy_field() -> None:
    """G Ceza ölçeği eşikleri korunur; eski çağıran yalnız p99 ile aynı çalışır."""
    assert MAX_G_LIMIT == G_TARGET == 3.0
    assert G_HARD == 4.0
    assert _g_component(0.5) == 0.0
    assert _g_component(1.0) == 0.0
    assert _g_component(2.0) == 0.0
    assert _g_component(3.0) == 0.0
    assert _g_component(3.5) == pytest.approx(-0.5)
    assert _g_component(4.0) == -1.0
    assert _g_component(9.0) == -1.0

    legacy = CompositeScore(
        success_rate=1.0,
        partial_success_rate=0.0,
        max_g_p99=3.5,
        tailstrike_rate=0.0,
    )
    assert legacy.max_g_robust is None
    assert legacy.g_value == pytest.approx(3.5)
    assert legacy.g_component == pytest.approx(-0.5)

    robust = CompositeScore(
        success_rate=1.0,
        partial_success_rate=0.0,
        max_g_p99=4.0,
        tailstrike_rate=0.0,
        max_g_robust=2.5,
    )
    assert robust.g_value == pytest.approx(2.5)
    assert robust.g_component == 0.0


def test_promotion_margin_tie_breaker_unchanged() -> None:
    """Eşik %0.01 pp (0.0001): eşit/mikro fark held, açık fark promoted."""
    assert PROMOTION_MARGIN == pytest.approx(0.0001)
    base = {
        "success_rate": 0.5,
        "partial_success_rate": 0.0,
        "max_g_p99": 1.2,
        "tailstrike_rate": 0.0,
    }
    same = decide_promotion(base, base)
    assert same.decision == HOLD
    assert same.margin == 0.0
    assert same.threshold == PROMOTION_MARGIN
    # 0.0001 başarı farkı = 0.0001/1.55 ≈ 0.0000645 < eşik → held.
    micro = {**base, "success_rate": 0.5001}
    assert decide_promotion(micro, base).decision == HOLD
    # 0.001 başarı farkı = 0.001/1.55 ≈ 0.000645 > eşik → promoted.
    clear = {**base, "success_rate": 0.501}
    assert decide_promotion(clear, base).decision == PROMOTE


def test_missing_components_count_as_zero_with_fixed_denominator() -> None:
    """Eksik bileşen 0 sayılır; payda SABİT 1.55 (eski aktif ağırlık normalizasyonu yok)."""
    assert score({}) == 0.0
    assert score({"success_rate": 0.5}) == pytest.approx(0.5 / 1.55)
    # partial yoksa 0 sayılır: 100% başarı + yumuşak G = 1.0/1.55 (1.0 değil).
    assert score({"success_rate": 1.0, "max_g_p99": 1.0}) == pytest.approx(1.0 / 1.55)
    # full_success_rate (A8 metrics.json) takma adı da kabul edilir.
    assert score({"full_success_rate": 0.5}) == pytest.approx(0.5 / 1.55)


def test_contributions_keys_stay_backward_compatible() -> None:
    """Rapor kanıtı anahtarları korunur (G katkısı ``max_g_p99`` anahtarında)."""
    comp = composite_score(
        {
            "success_rate": 1.0,
            "partial_success_rate": 0.5,
            "max_g_p99": 2.5,
            "tailstrike_rate": 0.1,
        }
    )
    contrib = comp.contributions()
    assert set(contrib) == {
        "success_rate",
        "partial_success_rate",
        "max_g_p99",
        "tailstrike_rate",
    }
    assert contrib["success_rate"] == pytest.approx(1.0)
    assert contrib["partial_success_rate"] == pytest.approx(0.125)  # 0.25 × 0.5
    assert contrib["max_g_p99"] == pytest.approx(0.0)  # 2.5 ≤ 3.0 → ceza yok
    # tailstrike 0.1 → bileşen −min(1, 2.0) = −1.0 → katkı −0.10.
    assert contrib["tailstrike_rate"] == pytest.approx(-0.10)
    # Değer: (1.0 + 0.125 + 0.0 − 0.10) / 1.55 = 1.025/1.55.
    assert comp.value == pytest.approx(1.025 / 1.55)
    assert sum(contrib.values()) == pytest.approx(1.025)
