"""W10 seçim kuralı testleri (``orchestrator/selection.py``).

Sözleşme (MULTI ajanıyla ortak W10 tasarımı):

* sabit paydalı skor formülü (``WEIGHT_SUM = 1.55``; G cezası yalnız g > 3.0,
  partial 0.25, tailstrike 0.10; eksik anahtar 0),
* ``_g_component`` / ``tailstrike_component`` eğrileri,
* ``composite_score`` G anahtarı önceliği (``max_g_land_p90`` → ``max_g_robust``
  → ``max_g_p99`` → ``max_g_peak``) ve ``success_rate``/``full_success_rate``,
* ``second_highest`` (geçerli ≥ 0, sonlu değerlerin 2. en büyüğü),
* ``paired_outcome_stats``: b/c, uçuş-başı fark, SE (ddof=1) ve tek yönlü kesin
  McNemar p-değeri,
* ``classify_promotion`` / ``decide_promotion``: promoted / held / gray / veto
  ve ``PromotionDecision``'ın geriye uyumlu yeni alanları.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from typing import Any

import pytest

from orchestrator.selection import (
    G_HARD,
    G_TARGET,
    GRAY,
    HOLD,
    PROMOTE,
    PROMOTION_MARGIN,
    PROMOTION_Z,
    ROBUST_G_TOP_N,
    TAILSTRIKE_PENALTY_RATE,
    WEIGHT_MAX_G,
    WEIGHT_PARTIAL,
    WEIGHT_SUCCESS,
    WEIGHT_SUM,
    WEIGHT_TAILSTRIKE,
    CompositeScore,
    PromotionDecision,
    _g_component,
    classify_promotion,
    composite_score,
    decide_promotion,
    paired_outcome_stats,
    robust_max_g,
    score,
    second_highest,
    tailstrike_component,
)


def _metrics(
    *,
    full: float = 0.0,
    partial: float = 0.0,
    g: float | None = None,
    tailstrike: float = 0.0,
    g_key: str = "max_g_p99",
) -> dict[str, Any]:
    """Test için ölçüm sözlüğü kurar (W10 anahtarlarıyla)."""
    metrics: dict[str, Any] = {
        "success_rate": full,
        "partial_success_rate": partial,
        "tailstrike_rate": tailstrike,
    }
    if g is not None:
        metrics[g_key] = g
    return metrics


def _summaries(outcomes: Sequence[str], *, prefix: str = "sc") -> list[dict[str, Any]]:
    """Sıralı uçuş özetleri: ``scenario_id`` = ``<prefix>-<index>``."""
    return [
        {"scenario_id": f"{prefix}-{index:03d}", "outcome": outcome}
        for index, outcome in enumerate(outcomes)
    ]


def test_w10_constants_fixed_contract() -> None:
    """W10 sabitleri sözleşmedeki değerlerle sabitlenmiş."""
    assert WEIGHT_SUCCESS == 1.0
    assert WEIGHT_PARTIAL == 0.25
    assert WEIGHT_MAX_G == 0.20
    assert WEIGHT_TAILSTRIKE == 0.10
    assert WEIGHT_SUM == 1.55
    assert (
        WEIGHT_SUCCESS + WEIGHT_PARTIAL + WEIGHT_MAX_G + WEIGHT_TAILSTRIKE
        == pytest.approx(WEIGHT_SUM)
    )
    assert G_TARGET == 3.0
    assert G_HARD == 4.0
    assert TAILSTRIKE_PENALTY_RATE == 10.0
    assert ROBUST_G_TOP_N == 2
    assert PROMOTION_MARGIN == pytest.approx(0.0001)
    assert PROMOTION_Z == pytest.approx(1.645)
    assert (PROMOTE, HOLD, GRAY) == ("promoted", "held", "gray")


def test_formula_examples_from_contract() -> None:
    """Sözleşmedeki skor örnekleri (tailstrike 0) birebir tutar."""
    # %100 tam, G ≤ 3.0 → 1.00/1.55 = 0.6452 (G 3.0 altında ödül yok).
    full_clean = score(_metrics(full=1.0, g=3.0))
    assert full_clean == pytest.approx(1.0 / 1.55)
    assert full_clean == pytest.approx(0.645161, abs=1e-6)
    assert round(full_clean, 4) == 0.6452
    assert score(_metrics(full=1.0, g=1.0)) == pytest.approx(full_clean)
    assert score(_metrics(full=1.0, g=2.0)) == pytest.approx(full_clean)

    # %100 tam, G = 4.0 → (1.0 − 0.2)/1.55 = 0.5161.
    full_hard = score(_metrics(full=1.0, g=4.0))
    assert full_hard == pytest.approx(0.8 / 1.55)
    assert full_hard == pytest.approx(0.516129, abs=1e-6)
    assert round(full_hard, 4) == 0.5161

    # %60 tam + %40 yarım, G = 1.0 → (0.6 + 0.25·0.4)/1.55 = 0.4516 < %100/G=3.0.
    mixed = score(_metrics(full=0.6, partial=0.4, g=1.0))
    assert mixed == pytest.approx(0.7 / 1.55)
    assert mixed == pytest.approx(0.451613, abs=1e-6)
    assert round(mixed, 4) == 0.4516
    assert mixed < full_clean

    # %100 G=3.25 → (1.0 − 0.2·0.25)/1.55 = 0.95/1.55 = 0.6129
    # > %90 + %10 yarım G=3.05 → (0.9 + 0.025 − 0.2·0.05)/1.55 = 0.915/1.55 = 0.5903.
    candidate_325 = score(_metrics(full=1.0, g=3.25))
    incumbent_305 = score(_metrics(full=0.9, partial=0.1, g=3.05))
    assert candidate_325 == pytest.approx(0.95 / 1.55)
    assert incumbent_305 == pytest.approx(0.915 / 1.55)
    assert round(candidate_325, 4) == 0.6129
    assert round(incumbent_305, 4) == 0.5903
    assert candidate_325 > incumbent_305
    assert candidate_325 < full_clean  # G cezası 3.25'te tam başarıyı 3.0'a göre düşürür

    # %100 G=4.0 (0.5161) < %90 + %10 yarım G=3.05 (0.5903).
    assert full_hard < incumbent_305
    assert full_hard < candidate_325


def test_score_always_within_unit_interval() -> None:
    """Skor her girdide 0..1 aralığında kalır (kırpım yalnız felaket köşesinde)."""
    cases = [
        {},
        _metrics(),
        _metrics(full=0.0, partial=0.0, g=9.0, tailstrike=1.0),
        _metrics(full=1.0, partial=0.0, g=4.0, tailstrike=1.0),
        _metrics(full=1.0, partial=1.0, g=0.5, tailstrike=0.0),
        _metrics(full=0.5, partial=0.5, g=3.5, tailstrike=0.05),
        {"success_rate": 1.0, "partial_success_rate": 1.0, "max_g_peak": 4.0},
    ]
    for case in cases:
        value = score(case)
        assert 0.0 <= value <= 1.0
    # Negatif pay (0 başarı + doygun G + doygun tailstrike) 0.0'a kırpılır.
    assert score(_metrics(full=0.0, partial=0.0, g=9.0, tailstrike=1.0)) == 0.0
    # Teorik üst: 1.0 + 0.25 = 1.25 → 1.25/1.55 = 0.8065 ≤ 1.0.
    assert score(_metrics(full=1.0, partial=1.0, g=0.5)) == pytest.approx(1.25 / 1.55)
    assert score(_metrics(full=1.0, partial=1.0, g=0.5)) <= 1.0


def test_g_component_no_reward_below_target_and_linear_until_hard() -> None:
    """g ≤ 3.0 → 0 (ödül yok); 3.0 < g < 4.0 doğrusal; g ≥ 4.0 → −1; geçersiz → 0."""
    assert _g_component(None) == 0.0
    assert _g_component(float("nan")) == 0.0
    assert _g_component(float("inf")) == 0.0
    assert _g_component("3.5") == 0.0
    assert _g_component(True) == 0.0
    assert _g_component(-1.0) == 0.0
    assert _g_component(0.0) == 0.0
    assert _g_component(1.0) == 0.0
    assert _g_component(2.999) == 0.0
    assert _g_component(3.0) == 0.0
    assert _g_component(3.0001) == pytest.approx(-0.0001)
    assert _g_component(3.25) == pytest.approx(-0.25)
    assert _g_component(3.5) == pytest.approx(-0.5)
    assert _g_component(3.75) == pytest.approx(-0.75)
    assert _g_component(3.999) == pytest.approx(-0.999)
    assert _g_component(4.0) == -1.0
    assert _g_component(4.5) == -1.0
    assert _g_component(12.0) == -1.0
    # Ceza eğrisi monoton azalmaz ve [-1, 0] dışına çıkmaz.
    samples = [0.0, 1.0, 2.5, 3.0, 3.1, 3.5, 3.9, 4.0, 5.0]
    components = [_g_component(value) for value in samples]
    assert components == sorted(components, reverse=True)
    assert all(-1.0 <= component <= 0.0 for component in components)


def test_tailstrike_component_linear_then_saturated() -> None:
    """TS bileşeni: −min(1.0, 10·rate); 0 → 0; 2/20'de doyar (1/20 → −0.5), katkı ×0.10."""
    assert tailstrike_component(0.0) == 0.0
    assert tailstrike_component(None) == 0.0
    assert tailstrike_component(float("nan")) == 0.0
    assert tailstrike_component("x") == 0.0
    assert tailstrike_component(-0.1) == 0.0
    assert tailstrike_component(0.01) == pytest.approx(-0.1)
    assert tailstrike_component(0.025) == pytest.approx(-0.25)  # 1/40
    assert tailstrike_component(0.05) == pytest.approx(-0.5)  # 1/20 (doğrusal)
    assert tailstrike_component(0.10) == pytest.approx(-1.0)  # 2/20 → doygunluk sınırı
    assert tailstrike_component(0.5) == pytest.approx(-1.0)
    assert tailstrike_component(1.0) == pytest.approx(-1.0)

    # Skordaki ağırlıklı katkı: 0.10 × bileşen. Doğrusal bant (0–2/20):
    # 1/40 → −0.025/1.55, 1/20 → −0.05/1.55, 2/20 → −0.10/1.55; >2/20 tavan.
    base = _metrics(full=1.0, partial=0.0, g=2.0, tailstrike=0.0)
    base_score = score(base)
    assert base_score == pytest.approx(1.0 / 1.55)
    delta_1_40 = base_score - score({**base, "tailstrike_rate": 1 / 40})
    delta_1_20 = base_score - score({**base, "tailstrike_rate": 1 / 20})
    delta_2_20 = base_score - score({**base, "tailstrike_rate": 2 / 20})
    delta_4_20 = base_score - score({**base, "tailstrike_rate": 4 / 20})
    assert delta_1_40 == pytest.approx(0.025 / 1.55)
    assert delta_1_20 == pytest.approx(0.05 / 1.55)
    assert delta_2_20 == pytest.approx(0.10 / 1.55)
    assert delta_1_20 == pytest.approx(2 * delta_1_40)  # doğrusal (doygunluk öncesi)
    assert delta_2_20 == pytest.approx(2 * delta_1_20)  # doğrusal (1/20 → 2/20)
    assert delta_4_20 == pytest.approx(0.10 / 1.55)  # doygun: 0.20/1.55 değil
    assert delta_4_20 <= 0.10 / 1.55 + 1e-12
    # Tailstrike 0 ile anahtar hiç yokken aynı skor (sabit payda, katkı yok).
    without_key = {key: value for key, value in base.items() if key != "tailstrike_rate"}
    assert score(without_key) == pytest.approx(base_score)


def test_g_key_priority_land_p90_robust_p99_peak() -> None:
    """G anahtarı önceliği: max_g_land_p90 → max_g_robust → max_g_p99 → max_g_peak."""
    all_g = {
        "success_rate": 1.0,
        "partial_success_rate": 0.0,
        "tailstrike_rate": 0.0,
        "max_g_land_p90": 3.2,
        "max_g_robust": 3.4,
        "max_g_p99": 3.9,
        "max_g_peak": 4.5,
    }
    comp = composite_score(all_g)
    assert comp.max_g_land_p90 == pytest.approx(3.2)
    assert comp.max_g_robust == pytest.approx(3.4)
    assert comp.max_g_p99 == pytest.approx(3.9)
    assert comp.max_g_peak == pytest.approx(4.5)
    assert comp.g_value == pytest.approx(3.2)
    assert comp.g_component == pytest.approx(-0.2)
    assert comp.value == pytest.approx((1.0 - 0.2 * 0.2) / 1.55)

    # land_p90 yok → robust kazanır (p99/peak yok sayılır).
    no_land = {key: value for key, value in all_g.items() if key != "max_g_land_p90"}
    comp_robust = composite_score(no_land)
    assert comp_robust.g_value == pytest.approx(3.4)
    assert comp_robust.g_component == pytest.approx(-0.4)
    assert comp_robust.value == pytest.approx((1.0 - 0.2 * 0.4) / 1.55)

    # land_p90 + robust yok → p99 (peak'ten önce gelir).
    p99_vs_peak = {
        key: value
        for key, value in all_g.items()
        if key not in ("max_g_land_p90", "max_g_robust")
    }
    comp_p99 = composite_score(p99_vs_peak)
    assert comp_p99.g_value == pytest.approx(3.9)
    assert comp_p99.g_component == pytest.approx(-0.9)

    # Yalnız peak kaldı → son çare olarak o kullanılır.
    peak_only = {
        key: value
        for key, value in all_g.items()
        if key not in ("max_g_land_p90", "max_g_robust", "max_g_p99")
    }
    comp_peak = composite_score(peak_only)
    assert comp_peak.g_value == pytest.approx(4.5)
    assert comp_peak.g_component == -1.0
    assert comp_peak.value == pytest.approx(0.8 / 1.55)

    # Eksik/geçersiz land_p90 sıradakine düşer; hiç G yoksa g_value None.
    assert composite_score({**no_land, "max_g_land_p90": None}).g_value == pytest.approx(3.4)
    assert composite_score({**no_land, "max_g_land_p90": float("nan")}).g_value == pytest.approx(
        3.4
    )
    assert composite_score({**no_land, "max_g_land_p90": -2.0}).g_value == pytest.approx(3.4)
    no_g = {"success_rate": 1.0, "partial_success_rate": 0.0, "tailstrike_rate": 0.0}
    comp_no_g = composite_score(no_g)
    assert comp_no_g.g_value is None
    assert comp_no_g.g_component == 0.0
    assert comp_no_g.value == pytest.approx(1.0 / 1.55)

    # Doğrudan kurulan CompositeScore da aynı önceliği uygular.
    direct = CompositeScore(
        success_rate=1.0,
        partial_success_rate=0.0,
        max_g_p99=4.0,
        tailstrike_rate=0.0,
        max_g_robust=2.5,
        max_g_land_p90=3.25,
    )
    assert direct.g_value == pytest.approx(3.25)
    assert direct.g_component == pytest.approx(-0.25)


def test_missing_keys_count_zero_and_success_aliases() -> None:
    """Eksik anahtarlar 0 sayılır (payda sabit 1.55); success takma adı çalışır."""
    assert score({}) == 0.0
    assert composite_score({}).value == 0.0
    assert score({"success_rate": 1.0}) == pytest.approx(1.0 / 1.55)
    assert score({"success_rate": 1.0, "partial_success_rate": 1.0}) == pytest.approx(1.25 / 1.55)
    assert score({"full_success_rate": 0.5}) == pytest.approx(0.5 / 1.55)
    assert composite_score({"full_success_rate": 0.5}).success_rate == pytest.approx(0.5)

    # success_rate önceliği: ikisi de varsa ilk ölçülebilir kazanır.
    both = composite_score({"success_rate": 0.4, "full_success_rate": 0.9})
    assert both.success_rate == pytest.approx(0.4)
    only_alias = composite_score({"success_rate": None, "full_success_rate": 0.9})
    assert only_alias.success_rate == pytest.approx(0.9)

    # 0 / None / geçersiz oranlar 0 sayılır.
    assert (
        score(
            {
                "success_rate": 0,
                "partial_success_rate": None,
                "tailstrike_rate": float("nan"),
                "max_g_land_p90": float("inf"),
            }
        )
        == 0.0
    )
    # score() sarmalayıcı composite_score(...).value ile aynıdır.
    metrics = {
        "success_rate": 0.9,
        "partial_success_rate": 0.1,
        "max_g_land_p90": 3.05,
        "tailstrike_rate": 0.0,
    }
    assert score(metrics) == composite_score(metrics).value


def test_second_highest_valid_values_only() -> None:
    """2. en büyük: yalnız ≥ 0 ve sonlu değerler; n=1'de kendisi; boşta None."""
    assert second_highest([]) is None
    assert second_highest([None, "x", True, float("nan"), float("inf"), -1.0]) is None
    assert second_highest([3.0]) == 3.0
    assert second_highest([1.0, 4.0]) == 1.0
    assert second_highest([4.0, 1.0, 2.0]) == 2.0
    assert second_highest([3.0, 3.0, 1.0]) == 3.0  # tekrarlar ayrı değer sayılır
    assert second_highest([0.0, 0.0]) == 0.0
    # Tek uç 4.0 (kalan 19×1.2): 2. en büyük 1.2; üst-2 ortalaması 2.6 (fark).
    pool = [4.0] + [1.2] * 19
    assert second_highest(pool) == pytest.approx(1.2)
    assert robust_max_g(pool) == pytest.approx(2.6)
    # Negatifler kırpılmaz, atlanır: [-5, 2] → tek geçerli 2 → kendisi.
    assert second_highest([-5.0, 2.0]) == 2.0
    assert second_highest([-5.0, 1.0, 2.0]) == 1.0
    # Sonsuz/NaN geçersizdir, atlanır.
    assert second_highest([float("inf"), 2.0, 1.0]) == 1.0
    assert second_highest([float("nan"), 2.0, 1.0, 0.5]) == 1.0
    # robust_max_g geriye uyum için üst-2 ortalaması olarak kalır.
    assert robust_max_g([4.0, 3.0, 1.0]) == pytest.approx(3.5)
    assert robust_max_g([4.0]) == pytest.approx(4.0)
    assert robust_max_g([]) is None


def test_paired_outcome_stats_b5_c0_n20_exact_mcnemar() -> None:
    """b=5, c=0, n=20 → tek yönlü kesin McNemar p = 1/32 = 0.03125."""
    candidate = _summaries(["full_success"] * 5 + ["failure"] * 15)
    incumbent = _summaries(["failure"] * 20)
    stats = paired_outcome_stats(candidate, incumbent)
    assert set(stats) == {
        "b",
        "c",
        "n",
        "delta_flight_score",
        "se",
        "p_value",
        "n_incumbent_only",
    }
    assert stats["b"] == 5
    assert stats["c"] == 0
    assert stats["n"] == 20
    assert stats["n_incumbent_only"] == 0
    assert stats["p_value"] == pytest.approx(0.03125, abs=1e-12)

    diffs = [1.0 / 1.55] * 5 + [0.0] * 15
    assert stats["delta_flight_score"] == pytest.approx(statistics.fmean(diffs))
    assert stats["delta_flight_score"] == pytest.approx(5 * (1.0 / 1.55) / 20)
    assert stats["se"] == pytest.approx(statistics.stdev(diffs) / math.sqrt(20))
    assert stats["se"] is not None and stats["se"] > 0.0


def test_paired_outcome_stats_mixed_outcomes_se_and_mcnemar() -> None:
    """Karışık çiftler: b/c doğru sayılır; SE örneklem std (ddof=1)/√n; p kesin McNemar."""
    pairs = [
        ("full_success", "failure", 5),  # b, d = +1.0/1.55
        ("partial_success", "failure", 2),  # b, d = +0.25/1.55
        ("full_success", "partial_success", 1),  # b, d = +0.75/1.55
        ("failure", "full_success", 3),  # c, d = −1.0/1.55
        ("partial_success", "full_success", 2),  # c, d = −0.75/1.55
        ("failure", "partial_success", 1),  # c, d = −0.25/1.55
        ("full_success", "full_success", 6),  # beraberlik, d = 0
    ]
    score_of = {"full_success": 1.0 / 1.55, "partial_success": 0.25 / 1.55, "failure": 0.0}
    candidate_outcomes: list[str] = []
    incumbent_outcomes: list[str] = []
    diffs: list[float] = []
    for candidate_outcome, incumbent_outcome, count in pairs:
        candidate_outcomes.extend([candidate_outcome] * count)
        incumbent_outcomes.extend([incumbent_outcome] * count)
        diff = score_of[candidate_outcome] - score_of[incumbent_outcome]
        diffs.extend([diff] * count)
    assert len(diffs) == 20

    stats = paired_outcome_stats(
        _summaries(candidate_outcomes), _summaries(incumbent_outcomes)
    )
    assert stats["n"] == 20
    assert stats["b"] == 8  # 5 + 2 + 1
    assert stats["c"] == 6  # 3 + 2 + 1
    assert stats["n_incumbent_only"] == 0
    assert stats["delta_flight_score"] == pytest.approx(statistics.fmean(diffs))
    assert stats["se"] == pytest.approx(statistics.stdev(diffs) / math.sqrt(20))
    # b=8, c=6 → m=14: sum_{k=8}^{14} C(14,k) / 2^14 = 6476/16384.
    expected_p = sum(math.comb(14, k) for k in range(8, 15)) / (2**14)
    assert stats["p_value"] == pytest.approx(expected_p, abs=1e-12)
    assert stats["p_value"] == pytest.approx(0.395264, abs=1e-6)


def test_paired_outcome_stats_edge_cases() -> None:
    """n<2 → se None; b+c=0 ya da b≤c → p=1.0; eşleşmeyen satırlar; sıra bağımsız."""
    # Tek çift (n=1): partial > failure → b=1, se None, p=0.5.
    single = paired_outcome_stats(_summaries(["partial_success"]), _summaries(["failure"]))
    assert single["n"] == 1
    assert single["b"] == 1
    assert single["c"] == 0
    assert single["delta_flight_score"] == pytest.approx(0.25 / 1.55)
    assert single["se"] is None
    assert single["p_value"] == pytest.approx(0.5)

    # Boş havuz.
    assert paired_outcome_stats([], []) == {
        "b": 0,
        "c": 0,
        "n": 0,
        "delta_flight_score": 0.0,
        "se": None,
        "p_value": 1.0,
        "n_incumbent_only": 0,
    }

    # Hepsi eşit (b+c=0) → p=1.0, se=0.0.
    tied = paired_outcome_stats(
        _summaries(["full_success", "partial_success", "failure", "full_success"]),
        _summaries(["full_success", "partial_success", "failure", "full_success"]),
    )
    assert tied["b"] == 0 and tied["c"] == 0 and tied["n"] == 4
    assert tied["p_value"] == 1.0
    assert tied["delta_flight_score"] == 0.0
    assert tied["se"] == 0.0

    # Aday daha kötü (b < c) → tek yönlü p = 1.0.
    worse = paired_outcome_stats(
        _summaries(["full_success", "failure", "failure", "failure"]),
        _summaries(["failure", "full_success", "full_success", "full_success"]),
    )
    assert worse["b"] == 1 and worse["c"] == 3
    assert worse["p_value"] == 1.0
    assert worse["se"] is not None and worse["se"] > 0.0

    # Küçük kesin McNemar değerleri: b=2,c=1 → (3+1)/8 = 0.5; b=3,c=1 → 5/16.
    mcnemar_2_1 = paired_outcome_stats(
        _summaries(["full_success", "full_success", "failure", "failure"]),
        _summaries(["failure", "failure", "full_success", "failure"]),
    )
    assert mcnemar_2_1["b"] == 2 and mcnemar_2_1["c"] == 1
    assert mcnemar_2_1["p_value"] == pytest.approx(0.5)
    mcnemar_3_1 = paired_outcome_stats(
        _summaries(["full_success", "full_success", "full_success", "failure"]),
        _summaries(["failure", "failure", "failure", "full_success"]),
    )
    assert mcnemar_3_1["b"] == 3 and mcnemar_3_1["c"] == 1
    assert mcnemar_3_1["p_value"] == pytest.approx(5 / 16)

    # Eşleşmeyen: yalnız şampiyona özgü 3 satır sayılır; adaya özgü fazla satır n'e girmez.
    candidate = _summaries(["full_success", "full_success"]) + [
        {"scenario_id": "cand-only", "outcome": "full_success"}
    ]
    incumbent = _summaries(["full_success", "failure"]) + _summaries(
        ["full_success"] * 3, prefix="inc-only"
    )
    unmatched = paired_outcome_stats(candidate, incumbent)
    assert unmatched["n"] == 2
    assert unmatched["b"] == 1 and unmatched["c"] == 0
    assert unmatched["n_incumbent_only"] == 3
    assert unmatched["p_value"] == pytest.approx(0.5)

    # Eşleşme scenario_id ile ve sıradan bağımsız.
    candidate_a = _summaries(["full_success", "partial_success", "failure"])
    incumbent_a = _summaries(["failure", "full_success", "partial_success"])
    forward = paired_outcome_stats(candidate_a, incumbent_a)
    backward = paired_outcome_stats(candidate_a, list(reversed(incumbent_a)))
    assert forward["b"] == backward["b"] == 1
    assert forward["c"] == backward["c"] == 2
    assert forward["n"] == backward["n"] == 3
    assert forward["p_value"] == backward["p_value"] == 1.0
    assert forward["delta_flight_score"] == pytest.approx(backward["delta_flight_score"])
    assert forward["se"] == pytest.approx(backward["se"])

    # Bilinmeyen outcome failure (0) sayılır.
    unknown = paired_outcome_stats(
        [{"scenario_id": "s0", "outcome": "full_success"}, {"scenario_id": "s1", "outcome": "?"}],
        [{"scenario_id": "s0", "outcome": "failure"}, {"scenario_id": "s1", "outcome": "failure"}],
    )
    assert unknown["b"] == 1 and unknown["c"] == 0 and unknown["n"] == 2


def test_classify_promotion_promoted_held_gray_veto() -> None:
    """classify_promotion: promoted / held / gray / veto sırası."""
    incumbent = {
        "success_rate": 0.5,
        "partial_success_rate": 0.0,
        "max_g_p99": 2.0,
        "tailstrike_rate": 0.0,
    }
    better = {**incumbent, "success_rate": 0.8}
    worse = {**incumbent, "success_rate": 0.4}
    micro = {**incumbent, "success_rate": 0.5001}  # fark 0.0001/1.55 ≈ 6.45e−5
    small_gain = {**incumbent, "success_rate": 0.51}  # fark 0.01/1.55 ≈ 0.006452

    # promoted: se yok, fark tie-breaker'ın üstünde (0.3/1.55 ≈ 0.1935).
    assert classify_promotion(better, incumbent) == PROMOTE == "promoted"
    # held: negatif fark ve eşitlik.
    assert classify_promotion(worse, incumbent) == HOLD == "held"
    assert classify_promotion(incumbent, incumbent) == HOLD
    # held: se yokken mikro fark tie-breaker'ı (0.0001) geçemez.
    assert classify_promotion(micro, incumbent) == HOLD
    assert classify_promotion(micro, incumbent, se=None) == HOLD

    # gray: se verilmiş, 0 < margin ≤ z·se (z·se = 1.645·0.01 = 0.01645 > 0.006452).
    assert classify_promotion(small_gain, incumbent, se=0.01) == GRAY == "gray"
    # aynı fark, küçük se: z·se = 0.001645 < 0.006452 → promoted.
    assert classify_promotion(small_gain, incumbent, se=0.001) == PROMOTE
    # se verilmiş olsa da tie-breaker altındaki mikro fark held kalır (gray değil).
    assert classify_promotion(micro, incumbent, se=0.01) == HOLD
    # se çok küçük: eşik PROMOTION_MARGIN'e düşer → promoted.
    assert classify_promotion(small_gain, incumbent, se=1e-6) == PROMOTE
    # Büyük fark + büyük se: 0.1935 ≤ 1.645·0.2 = 0.329 → gray.
    assert classify_promotion(better, incumbent, se=0.2) == GRAY
    assert classify_promotion(better, incumbent, se=0.1) == PROMOTE  # 0.1645 < 0.1935

    # Veto her şeyi ezer (promoted/gray olsa bile) → held.
    assert classify_promotion(better, incumbent, veto_reasons=("hard_landing arttı",)) == HOLD
    assert (
        classify_promotion(
            small_gain, incumbent, se=0.01, veto_reasons=("crash arttı", "hard_landing arttı")
        )
        == HOLD
    )
    assert classify_promotion(worse, incumbent, veto_reasons=("hard_landing arttı",)) == HOLD


def test_classify_promotion_z_parameter_and_micro_edges() -> None:
    """z parametresi eşiği ölçekler; z=0 eşiği tie-breaker'a indirir."""
    incumbent = {"success_rate": 0.5, "partial_success_rate": 0.0, "max_g_p99": 2.0}
    micro = {**incumbent, "success_rate": 0.5001}  # 0.0001/1.55 ≈ 6.45e−5
    small_gain = {**incumbent, "success_rate": 0.51}  # 0.006452
    # z=0 ve se=0.01 → z·se = 0 → eşik PROMOTION_MARGIN.
    assert classify_promotion(small_gain, incumbent, se=0.01, z=0.0) == PROMOTE
    assert classify_promotion(micro, incumbent, se=0.01, z=0.0) == HOLD
    # Daha büyük z: 3.0·0.003 = 0.009 > 0.006452 → gray; varsayılan z ile promoted.
    assert classify_promotion(small_gain, incumbent, se=0.003) == PROMOTE
    assert classify_promotion(small_gain, incumbent, se=0.003, z=3.0) == GRAY
    # Varsayılan z = PROMOTION_Z.
    better = {**incumbent, "success_rate": 0.8}
    assert classify_promotion(better, incumbent, se=0.1) == classify_promotion(
        better, incumbent, se=0.1, z=PROMOTION_Z
    )


def test_decide_promotion_fields_for_promote_hold_gray_veto() -> None:
    """decide_promotion: PromotionDecision alanları (se/veto_reasons/gray/note)."""
    incumbent = {
        "success_rate": 0.5,
        "partial_success_rate": 0.0,
        "max_g_p99": 2.0,
        "tailstrike_rate": 0.0,
    }
    better = {**incumbent, "success_rate": 0.8}
    small_gain = {**incumbent, "success_rate": 0.51}

    # promoted + se verilmiş: eşik z·se, karar PROMOTE.
    promoted = decide_promotion(better, incumbent, se=0.01)
    assert promoted.decision == PROMOTE
    assert promoted.promoted is True
    assert promoted.gray is False
    assert promoted.se == pytest.approx(0.01)
    assert promoted.veto_reasons == ()
    assert promoted.threshold == pytest.approx(PROMOTION_Z * 0.01)
    assert promoted.margin == pytest.approx(0.3 / 1.55)
    assert promoted.candidate_score == pytest.approx(0.8 / 1.55)
    assert promoted.incumbent_score == pytest.approx(0.5 / 1.55)

    # held: se yok → eşik PROMOTION_MARGIN, gerileme koruması.
    held = decide_promotion(incumbent, incumbent)
    assert held.decision == HOLD
    assert held.promoted is False
    assert held.gray is False
    assert held.se is None
    assert held.veto_reasons == ()
    assert held.threshold == pytest.approx(PROMOTION_MARGIN)
    assert held.margin == 0.0
    assert "şampiyon korunur" in held.note
    regressed = decide_promotion({**incumbent, "success_rate": 0.3}, incumbent)
    assert regressed.decision == HOLD
    assert regressed.margin < 0.0
    assert "gerileme koruması" in regressed.note

    # gray: decision HOLD kalır, gray=True, not "onay havuzu gerekli" içerir.
    gray = decide_promotion(small_gain, incumbent, se=0.01)
    assert gray.decision == HOLD
    assert gray.promoted is False
    assert gray.gray is True
    assert gray.se == pytest.approx(0.01)
    assert gray.threshold == pytest.approx(PROMOTION_Z * 0.01)
    assert gray.margin == pytest.approx(0.01 / 1.55)
    assert "onay havuzu gerekli" in gray.note

    # veto: decision HOLD, gerekçeler alanda ve notta; skorlar yine raporlanır.
    reasons = ("hard_landing arttı", "crash arttı")
    vetoed = decide_promotion(better, incumbent, se=0.01, veto_reasons=reasons)
    assert vetoed.decision == HOLD
    assert vetoed.promoted is False
    assert vetoed.gray is False
    assert vetoed.veto_reasons == reasons
    assert vetoed.se == pytest.approx(0.01)
    assert vetoed.candidate_score == pytest.approx(0.8 / 1.55)
    assert vetoed.incumbent_score == pytest.approx(0.5 / 1.55)
    assert vetoed.margin == pytest.approx(0.3 / 1.55)
    assert "hard_landing arttı" in vetoed.note
    assert "crash arttı" in vetoed.note
    assert "veto" in vetoed.note

    # Veto tek başına (skor eşitken de) HOLD; liste kabul edilir, tuple'a çevrilir.
    veto_only = decide_promotion(incumbent, incumbent, veto_reasons=["crash arttı"])
    assert veto_only.decision == HOLD
    assert veto_only.gray is False
    assert veto_only.veto_reasons == ("crash arttı",)
    assert "crash arttı" in veto_only.note


def test_promotion_decision_backward_compatible_construction() -> None:
    """Eski çağıranlar (6 alanlı) bozulmaz; yeni alanlar varsayılanlıdır."""
    legacy = PromotionDecision(
        decision=HOLD,
        candidate_score=0.1,
        incumbent_score=0.2,
        margin=-0.1,
        threshold=PROMOTION_MARGIN,
        note="eski çağıran",
    )
    assert legacy.decision == HOLD
    assert legacy.promoted is False
    assert legacy.se is None
    assert legacy.veto_reasons == ()
    assert legacy.gray is False

    # Konumsal kurulum (multigen._duplicate_decision biçimi) da çalışır.
    positional = PromotionDecision(PROMOTE, 0.6, 0.5, 0.1, PROMOTION_MARGIN, "eski")
    assert positional.promoted is True
    assert positional.gray is False
    assert positional.se is None
    assert positional.veto_reasons == ()
