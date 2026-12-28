"""W6 — Panel değerlendirme yardımcıları (``admin.evaluation``) testleri.

Saf fonksiyonlar: ``weighted_metrics`` (olasılık ağırlıklı oranlar),
``breakdown`` (boyut/kova kırılımı) ve ``compare_evaluations`` (A/B farkları).
G/Ç yok; uçuş koşulmaz.
"""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from admin.evaluation import (
    DIMENSIONS,
    MASS_OVER,
    MASS_UNDER,
    WIND_DIRECTION_CROSS,
    WIND_DIRECTION_HEAD,
    WIND_DIRECTION_TAIL,
    breakdown,
    compare_evaluations,
    weighted_metrics,
)

_WEIGHTED_KEYS = {
    "evaluated",
    "probability_mass",
    "full_success_rate",
    "partial_success_rate",
    "failure_rate",
    "avg_max_g",
    "unweighted_full_success_rate",
}
_SIDE_KEYS = {
    "batch_id",
    "label",
    "evaluated",
    "full_success_rate",
    "partial_success_rate",
    "crash_rate",
    "max_g_p99",
    "avg_max_g",
}
_DELTA_KEYS = {
    "evaluated",
    "full_success_rate",
    "partial_success_rate",
    "crash_rate",
    "max_g_p99",
    "avg_max_g",
}


def _summary(scenario_id: str, outcome: str, max_g: Any = 2.0) -> dict[str, Any]:
    return {"scenario_id": scenario_id, "outcome": outcome, "max_g": max_g}


def _row(
    scenario_id: str,
    *,
    speed: Any = 10.0,
    direction: Any = 0.0,
    mass_kg: Any = 9000.0,
    failure_type: Any = "none",
    onset_phase: Any = "cruise",
    status: str = "done",
    outcome: str | None = "full_success",
    max_g: Any = 2.0,
    probability: Any = 0.5,
    with_probability: bool = True,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 1,
        "scenario_id": scenario_id,
        "status": status,
        "outcome": outcome,
        "max_g": max_g,
        "scenario_brief": {
            "wind_speed_kt": speed,
            "wind_direction_deg": direction,
            "mass_kg": mass_kg,
            "failure_type": failure_type,
            "failure_onset_phase": onset_phase,
            "failure_severity": 1.0,
        },
    }
    if with_probability:
        row["probability"] = probability
    return row


def _bucket(dims: list[dict[str, Any]], dimension: str, key: str) -> dict[str, Any] | None:
    for dim in dims:
        if dim["dimension"] == dimension:
            return next((b for b in dim["buckets"] if b["key"] == key), None)
    raise AssertionError(f"boyut yok: {dimension}")


def _assert_all_finite(payload: Any) -> None:
    """Sonuçtaki tüm float'lar sonludur ve JSON'a NaN/Inf olmadan yazılır."""
    text = json.dumps(payload, allow_nan=False)
    assert "NaN" not in text and "Infinity" not in text


# ------------------------------------------------------------------ weighted_metrics


def test_weighted_metrics_normal_weighted_rates() -> None:
    """Olasılık kütlesi 1: ağırlıklı oranlar, ağırlıklı max G, ağırlıksız tam başarı."""
    summaries = [
        _summary("s1", "full_success", 2.0),
        _summary("s2", "full_success", 4.0),
        _summary("s3", "partial_success", 3.0),
        _summary("s4", "failure", 6.0),
    ]
    probabilities = {"s1": 0.1, "s2": 0.3, "s3": 0.2, "s4": 0.4}
    result = weighted_metrics(summaries, probabilities)
    assert set(result) == _WEIGHTED_KEYS
    assert result["evaluated"] == 4
    assert result["probability_mass"] == pytest.approx(1.0)
    assert result["full_success_rate"] == pytest.approx(0.4)
    assert result["partial_success_rate"] == pytest.approx(0.2)
    assert result["failure_rate"] == pytest.approx(0.4)
    assert result["avg_max_g"] == pytest.approx(0.2 + 1.2 + 0.6 + 2.4)
    assert result["unweighted_full_success_rate"] == pytest.approx(0.5)
    _assert_all_finite(result)


def test_weighted_metrics_partial_mass_and_bad_probabilities() -> None:
    """Eksik/negatif/NaN olasılık 0 sayılır; kütle 1'den küçük olabilir."""
    summaries = [
        _summary("a", "full_success", 2.0),
        _summary("b", "full_success", 3.0),
        _summary("c", "failure", 6.0),
        _summary("d", "partial_success", 4.0),
    ]
    probabilities = {"a": 0.2, "c": 0.6, "d": -0.5}
    result = weighted_metrics(summaries, probabilities)
    assert result["evaluated"] == 4
    assert result["probability_mass"] == pytest.approx(0.8)
    assert result["full_success_rate"] == pytest.approx(0.25)
    assert result["partial_success_rate"] == pytest.approx(0.0)
    assert result["failure_rate"] == pytest.approx(0.75)
    assert result["avg_max_g"] == pytest.approx((0.2 * 2.0 + 0.6 * 6.0) / 0.8)
    assert result["unweighted_full_success_rate"] == pytest.approx(0.5)
    _assert_all_finite(result)


def test_weighted_metrics_no_or_zero_probability_yields_none_fields() -> None:
    """Olasılık yoksa/sıfır kütlede ağırlıklı dört alan None; ağırlıksız oran kalır."""
    summaries = [_summary("a", "full_success", 2.0), _summary("b", "failure", 5.0)]
    for probabilities in (
        {},
        {"a": 0.0, "b": 0.0},
        {"a": -1.0, "b": -0.25},
        {"a": float("nan"), "b": float("inf")},
        {"bilinmeyen": 1.0},
    ):
        result = weighted_metrics(summaries, probabilities)
        assert result["evaluated"] == 2
        assert result["probability_mass"] == pytest.approx(0.0)
        assert result["full_success_rate"] is None
        assert result["partial_success_rate"] is None
        assert result["failure_rate"] is None
        assert result["avg_max_g"] is None
        assert result["unweighted_full_success_rate"] == pytest.approx(0.5)
        _assert_all_finite(result)
    empty = weighted_metrics([], {"a": 1.0})
    assert empty["evaluated"] == 0
    assert empty["probability_mass"] == pytest.approx(0.0)
    assert empty["unweighted_full_success_rate"] is None
    assert empty["full_success_rate"] is None and empty["avg_max_g"] is None
    _assert_all_finite(empty)


def test_weighted_metrics_non_numeric_max_g_excluded() -> None:
    """``max_g`` sayısal değilse ağırlıklı ortalamaya girmez; ağırlık toplamı 0 → None."""
    summaries = [
        _summary("a", "full_success", 2.0),
        _summary("b", "failure", "yüksek"),
        _summary("c", "partial_success", None),
    ]
    probabilities = {"a": 0.5, "b": 0.25, "c": 0.25}
    result = weighted_metrics(summaries, probabilities)
    assert result["probability_mass"] == pytest.approx(1.0)
    assert result["full_success_rate"] == pytest.approx(0.5)
    assert result["partial_success_rate"] == pytest.approx(0.25)
    assert result["failure_rate"] == pytest.approx(0.25)
    assert result["avg_max_g"] == pytest.approx(2.0)  # yalnız a sayısal (p=0.5)
    _assert_all_finite(result)
    # Hiçbir özette sayısal max_g yok → avg_max_g None (diğerleri hesaplanır).
    no_numeric = weighted_metrics(
        [_summary("a", "full_success", "x"), _summary("b", "failure", True)],
        {"a": 0.5, "b": 0.5},
    )
    assert no_numeric["avg_max_g"] is None
    assert no_numeric["failure_rate"] == pytest.approx(0.5)
    # Yalnız sıfır olasılıklı özette sayısal max_g var → ağırlık toplamı 0 → None.
    zero_weight = weighted_metrics(
        [_summary("a", "full_success", 2.0), _summary("b", "failure", "yok")],
        {"a": 0.0, "b": 1.0},
    )
    assert zero_weight["full_success_rate"] == pytest.approx(0.0)
    assert zero_weight["failure_rate"] == pytest.approx(1.0)
    assert zero_weight["avg_max_g"] is None
    _assert_all_finite(zero_weight)


def test_weighted_metrics_excludes_infra_failure_summaries() -> None:
    """W12.6: ``infra_failure: True`` özetler evaluated/kütle/oran/max_g dışında kalır."""
    summaries = [
        _summary("s1", "full_success", 2.0),
        _summary("s2", "full_success", 4.0),
        _summary("s3", "partial_success", 3.0),
        _summary("s4", "failure", 6.0),
        {**_summary("s6", "failure", 0.0), "infra_failure": True},
    ]
    probabilities = {"s1": 0.1, "s2": 0.3, "s3": 0.2, "s4": 0.4, "s6": 0.5}
    result = weighted_metrics(summaries, probabilities)
    assert set(result) == _WEIGHTED_KEYS
    assert result["evaluated"] == 4
    assert result["probability_mass"] == pytest.approx(1.0)  # s6'nın 0.5'i sayılmaz
    assert result["full_success_rate"] == pytest.approx(0.4)
    assert result["partial_success_rate"] == pytest.approx(0.2)
    assert result["failure_rate"] == pytest.approx(0.4)
    assert result["avg_max_g"] == pytest.approx(0.2 + 1.2 + 0.6 + 2.4)
    assert result["unweighted_full_success_rate"] == pytest.approx(0.5)
    _assert_all_finite(result)
    # Bayrağı taşımayan eski failure özeti (max_g 0.0) eskisi gibi sayılır.
    legacy = weighted_metrics(
        [_summary("a", "full_success", 2.0), _summary("f", "failure", 0.0)],
        {"a": 0.5, "f": 0.5},
    )
    assert legacy["evaluated"] == 2 and legacy["failure_rate"] == pytest.approx(0.5)
    # Yalnız infra satırları varsa değerlendirme boştur (oranlar None, NaN yok).
    only_infra = weighted_metrics(
        [{**_summary("x", "failure", 0.0), "infra_failure": True}], {"x": 0.5}
    )
    assert only_infra["evaluated"] == 0
    assert only_infra["probability_mass"] == pytest.approx(0.0)
    assert only_infra["full_success_rate"] is None
    assert only_infra["partial_success_rate"] is None
    assert only_infra["failure_rate"] is None
    assert only_infra["avg_max_g"] is None
    assert only_infra["unweighted_full_success_rate"] is None
    _assert_all_finite(only_infra)


# ------------------------------------------------------------------ breakdown


def test_breakdown_dimensions_order_labels_and_empty_rows() -> None:
    """Boyut sırası/etiketleri sözleşmede; hiç satır yoksa her boyut boş kovalı."""
    dims = breakdown([])
    assert [d["dimension"] for d in dims] == [
        "wind_speed_kt", "wind_direction_deg", "mass_kg", "failure_type",
        "failure_onset_phase",
    ]
    assert [d["dimension"] for d in dims] == [name for name, _label in DIMENSIONS]
    assert [d["label"] for d in dims] == [
        "Rüzgâr hızı (kt)", "Rüzgâr yönü", "Kütle", "Arıza türü", "Arıza başlangıç fazı",
    ]
    assert all(d["buckets"] == [] for d in dims)
    # Değerleri olmayan (boş senaryo özetli) satırlar da boş kova üretmez.
    bare = breakdown([{"scenario_id": "x", "status": "pending", "scenario_brief": {}}])
    assert all(d["buckets"] == [] for d in bare)


def test_breakdown_wind_speed_buckets_and_boundaries() -> None:
    """Hız kovaları: 0 → 0–10, 10 → 10–20, 40 → 40+; sınırlar [alt, üst), None atlanır."""
    speeds: list[Any] = [0.0, 9.9, 10.0, 19.9, 20.0, 30.0, 39.9, 40.0, 55.0, None]
    rows = [_row(f"s{i}", speed=speed) for i, speed in enumerate(speeds)]
    dims = breakdown(rows)
    dim = next(d for d in dims if d["dimension"] == "wind_speed_kt")
    assert dim["label"] == "Rüzgâr hızı (kt)"
    assert [b["key"] for b in dim["buckets"]] == [
        "0–10", "10–20", "20–30", "30–40", "40+",
    ]
    counts = {b["key"]: b["n"] for b in dim["buckets"]}
    assert counts == {"0–10": 2, "10–20": 2, "20–30": 1, "30–40": 2, "40+": 2}
    assert sum(counts.values()) == 9  # None değerli satır atlandı
    # Sözleşmedeki sınır örnekleri tek başına:
    for speed, expected in ((0.0, "0–10"), (10.0, "10–20"), (40.0, "40+")):
        one = breakdown([_row("x", speed=speed)])
        keys = [b["key"] for b in one[0]["buckets"]]
        assert keys == [expected]


def test_breakdown_wind_direction_buckets_and_boundaries() -> None:
    """Yön: 0/45/315 → baş, 90/270 → yan, 180/135/225 → kuyruk; sabit sıra."""
    cases = {
        "0": WIND_DIRECTION_HEAD, "45": WIND_DIRECTION_HEAD, "315": WIND_DIRECTION_HEAD,
        "44.9": WIND_DIRECTION_HEAD, "316": WIND_DIRECTION_HEAD,
        "90": WIND_DIRECTION_CROSS, "270": WIND_DIRECTION_CROSS, "46": WIND_DIRECTION_CROSS,
        "134.9": WIND_DIRECTION_CROSS, "226": WIND_DIRECTION_CROSS,
        "314": WIND_DIRECTION_CROSS,
        "180": WIND_DIRECTION_TAIL, "135": WIND_DIRECTION_TAIL, "225": WIND_DIRECTION_TAIL,
        "136": WIND_DIRECTION_TAIL, "224": WIND_DIRECTION_TAIL,
    }
    for direction, expected in cases.items():
        dims = breakdown([_row("x", direction=float(direction))])
        dim = dims[1]
        assert dim["dimension"] == "wind_direction_deg"
        assert dim["label"] == "Rüzgâr yönü"
        assert [b["key"] for b in dim["buckets"]] == [expected], direction
    rows = [_row(f"d{i}", direction=float(d)) for i, d in enumerate(cases)]
    dim = breakdown(rows)[1]
    assert [b["key"] for b in dim["buckets"]] == [
        WIND_DIRECTION_HEAD, WIND_DIRECTION_CROSS, WIND_DIRECTION_TAIL,
    ]
    assert [b["key"] for b in dim["buckets"]] == [
        "baş (0–45 veya 315–360)",
        "yan (45–135 veya 225–315)",
        "kuyruk (135–225)",
    ]
    assert [b["n"] for b in dim["buckets"]] == [5, 6, 5]
    # Değer yoksa kova üretilmez.
    no_wind = breakdown([_row("x", direction=None)])[1]
    assert no_wind["buckets"] == []


def test_breakdown_mass_buckets_mtow_boundary() -> None:
    """Kütle: 12000 → ≤ MTOW, 12001 → > MTOW (aşırı yük); özel MTOW sınırı desteklenir."""
    masses: list[Any] = [12000.0, 12001.0, 9000.0, 11999.9, 13000.0, None]
    rows = [_row(f"m{i}", mass_kg=mass) for i, mass in enumerate(masses)]
    dim = breakdown(rows)[2]
    assert dim["dimension"] == "mass_kg" and dim["label"] == "Kütle"
    assert [b["key"] for b in dim["buckets"]] == [MASS_UNDER, MASS_OVER]
    assert [b["key"] for b in dim["buckets"]] == ["≤ MTOW", "> MTOW (aşırı yük)"]
    assert {b["key"]: b["n"] for b in dim["buckets"]} == {MASS_UNDER: 3, MASS_OVER: 2}
    only = breakdown([_row("x", mass_kg=12000.0)])[2]
    assert [b["key"] for b in only["buckets"]] == [MASS_UNDER]
    over = breakdown([_row("x", mass_kg=12001.0)])[2]
    assert [b["key"] for b in over["buckets"]] == [MASS_OVER]
    custom = breakdown(rows, mtow_kg=10000.0)[2]
    assert {b["key"]: b["n"] for b in custom["buckets"]} == {MASS_UNDER: 1, MASS_OVER: 4}


def test_breakdown_failure_type_and_onset_phase() -> None:
    """Arıza türü (none dahil) ve başlangıç fazı değerlerin kendisiyle kovalara ayrılır."""
    rows = [
        _row("a", failure_type="none", onset_phase="cruise"),
        _row("b", failure_type="engine", onset_phase="cruise"),
        _row("c", failure_type="none", onset_phase="approach"),
        _row("d", failure_type="sensor_noise", onset_phase="landing"),
        _row("e", failure_type=None, onset_phase=None),
    ]
    dims = breakdown(rows)
    ftype = dims[3]
    assert ftype["dimension"] == "failure_type" and ftype["label"] == "Arıza türü"
    assert [b["key"] for b in ftype["buckets"]] == ["none", "engine", "sensor_noise"]
    assert [b["n"] for b in ftype["buckets"]] == [2, 1, 1]
    phase = dims[4]
    assert phase["dimension"] == "failure_onset_phase"
    assert phase["label"] == "Arıza başlangıç fazı"
    assert [b["key"] for b in phase["buckets"]] == ["cruise", "approach", "landing"]
    assert [b["n"] for b in phase["buckets"]] == [2, 1, 1]
    assert sum(b["n"] for b in ftype["buckets"]) == 4  # None değerli satır atlandı


def test_breakdown_pending_rows_counted_but_not_evaluated() -> None:
    """Pending/running işler ``n``'e dahil, ``evaluated``'e değil; oranlar done üzerinden."""
    rows = [
        _row("r1", status="done", outcome="full_success", max_g=2.0, probability=0.25),
        _row("r2", status="pending", outcome=None, max_g=None, probability=0.75),
        _row("r3", status="done", outcome="failure", max_g=6.0, probability=0.5),
        _row(
            "r4", status="done", outcome="partial_success", max_g="yok",
            probability=None, with_probability=False,
        ),
        _row("r5", status="running", outcome=None, max_g=None, probability=0.5),
    ]
    dims = breakdown(rows, probabilities={"r4": 0.25})
    bucket = _bucket(dims, "wind_speed_kt", "10–20")
    assert bucket is not None
    assert set(bucket) == {
        "key", "n", "evaluated", "full_success", "partial_success", "failure",
        "full_success_rate", "avg_max_g", "probability_sum", "weighted_full_success_rate",
    }
    assert bucket["n"] == 5
    assert bucket["evaluated"] == 3
    assert bucket["full_success"] == 1
    assert bucket["partial_success"] == 1
    assert bucket["failure"] == 1
    assert bucket["full_success_rate"] == pytest.approx(1 / 3)
    assert bucket["avg_max_g"] == pytest.approx(4.0)  # r1 (2.0) + r3 (6.0); r4 sayısal değil
    assert bucket["probability_sum"] == pytest.approx(0.25 + 0.75 + 0.5 + 0.25 + 0.5)
    # Ağırlıklı tam başarı yalnız done işler üzerinden: 0.25 / (0.25 + 0.5 + 0.25).
    assert bucket["weighted_full_success_rate"] == pytest.approx(0.25)
    _assert_all_finite(dims)


def test_breakdown_excludes_infra_failure_from_evaluated_but_keeps_n_probability() -> None:
    """W12.6: infra satırı n/probability_sum'da kalır; evaluated/outcome/max_g/weighted dışıdır."""
    rows = [
        _row("r1", status="done", outcome="full_success", max_g=2.0, probability=0.25),
        _row("r2", status="done", outcome="failure", max_g=6.0, probability=0.50),
        {
            **_row("r3", status="done", outcome="failure", max_g=0.0, probability=0.15),
            "infra_failure": True,
        },
        _row("r4", status="pending", outcome=None, max_g=None, probability=0.10),
    ]
    dims = breakdown(rows)
    bucket = _bucket(dims, "wind_speed_kt", "10–20")
    assert bucket is not None
    assert set(bucket) == {
        "key", "n", "evaluated", "full_success", "partial_success", "failure",
        "full_success_rate", "avg_max_g", "probability_sum", "weighted_full_success_rate",
    }
    assert bucket["n"] == 4  # infra + pending dâhil tüm satırlar
    assert bucket["evaluated"] == 2  # r1, r2
    assert bucket["full_success"] == 1
    assert bucket["partial_success"] == 0
    assert bucket["failure"] == 1
    assert bucket["full_success_rate"] == pytest.approx(0.5)
    assert bucket["avg_max_g"] == pytest.approx(4.0)  # (2.0 + 6.0) / 2; r3'ün 0.0'ı dışarıda
    assert bucket["probability_sum"] == pytest.approx(1.0)  # 0.25 + 0.50 + 0.15 + 0.10
    # Ağırlıklı tam başarı yalnız done ve infra olmayan satırlar: 0.25 / (0.25 + 0.50).
    assert bucket["weighted_full_success_rate"] == pytest.approx(1.0 / 3.0)
    _assert_all_finite(dims)
    # Yalnız infra satırı içeren kova: evaluated 0, oranlar/avg None, n ve probability_sum dolu.
    only_infra = breakdown([
        {
            **_row("x", status="done", outcome="failure", max_g=0.0, probability=0.4),
            "infra_failure": True,
        }
    ])
    infra_bucket = only_infra[0]["buckets"][0]
    assert infra_bucket["n"] == 1 and infra_bucket["evaluated"] == 0
    assert infra_bucket["full_success_rate"] is None and infra_bucket["avg_max_g"] is None
    assert infra_bucket["weighted_full_success_rate"] is None
    assert infra_bucket["probability_sum"] == pytest.approx(0.4)
    _assert_all_finite(only_infra)


def test_breakdown_empty_evaluated_and_zero_probability_buckets() -> None:
    """Yalnız pending kovada oranlar None; sıfır olasılıkta ağırlıklı oran None."""
    pending_only = breakdown([_row("p", status="pending", outcome=None, probability=0.4)])
    bucket = pending_only[0]["buckets"][0]
    assert bucket["n"] == 1 and bucket["evaluated"] == 0
    assert bucket["full_success_rate"] is None
    assert bucket["avg_max_g"] is None
    assert bucket["weighted_full_success_rate"] is None
    assert bucket["probability_sum"] == pytest.approx(0.4)
    zero_prob = breakdown(
        [_row("z", speed=25.0, probability=0.0)]
    )[0]["buckets"][0]
    assert zero_prob["key"] == "20–30"
    assert zero_prob["evaluated"] == 1
    assert zero_prob["full_success_rate"] == pytest.approx(1.0)
    assert zero_prob["probability_sum"] == pytest.approx(0.0)
    assert zero_prob["weighted_full_success_rate"] is None


def test_breakdown_uses_scenarios_map_when_given() -> None:
    """``scenarios`` haritası verilmişse alanlar önce oradan; eksik satır brief'e düşer."""
    scenarios = {
        "s1": {
            "wind": {"speed_kt": 25.0, "direction_deg": 180.0},
            "mass_kg": 13000.0,
            "failure": {"type": "engine", "onset_phase": "landing", "severity": 0.5},
        },
        "s2": {"wind": {}, "mass_kg": None, "failure": {"type": None, "onset_phase": None}},
    }
    rows = [
        _row(
            "s1", speed=1.0, direction=0.0, mass_kg=1000.0,
            failure_type="none", onset_phase="takeoff", outcome="failure", max_g=5.0,
        ),
        _row("s2", speed=5.0, direction=90.0, mass_kg=8000.0, failure_type="none"),
        _row(
            "s3", status="pending", outcome=None, max_g=None, speed=5.0, direction=0.0,
            mass_kg=8000.0, failure_type="none", onset_phase="cruise",
        ),
    ]
    dims = breakdown(rows, scenarios)
    speed_keys = {b["key"]: b["n"] for b in dims[0]["buckets"]}
    # s1 → scenarios 25 ("20–30"); s2 → wind boş, brief 5 ("0–10"); s3 → brief 5 ("0–10").
    assert speed_keys == {"0–10": 2, "20–30": 1}
    direction_keys = {b["key"]: b["n"] for b in dims[1]["buckets"]}
    # s1 → scenarios 180 (kuyruk); s2 → brief 90 (yan); s3 → brief 0 (baş).
    assert direction_keys == {
        WIND_DIRECTION_HEAD: 1, WIND_DIRECTION_CROSS: 1, WIND_DIRECTION_TAIL: 1,
    }
    mass_keys = {b["key"]: b["n"] for b in dims[2]["buckets"]}
    assert mass_keys == {MASS_UNDER: 2, MASS_OVER: 1}
    type_keys = {b["key"]: b["n"] for b in dims[3]["buckets"]}
    assert type_keys == {"none": 2, "engine": 1}
    phase_keys = {b["key"]: b["n"] for b in dims[4]["buckets"]}
    assert phase_keys == {"cruise": 2, "landing": 1}


# ------------------------------------------------------------------ compare_evaluations


def _evaluation(
    batch_id: str,
    label: str,
    evaluated: int,
    *,
    full: float | None = 0.5,
    partial: float | None = 0.2,
    crash: float | None = 0.3,
    p99: float | None = 7.0,
    mean_g: float | None = 4.0,
) -> dict[str, Any]:
    return {
        "batch": {"batch_id": batch_id, "label": label},
        "evaluated": evaluated,
        "metrics": {
            "full_success_rate": full,
            "partial_success_rate": partial,
            "crash_rate": crash,
            "max_g_p99": p99,
        },
        "max_g": {"min": 1.0, "mean": mean_g, "max": 8.0},
    }


def test_compare_evaluations_deltas() -> None:
    """Deltalar B − A; iki taraf da 8 alan, deltas 6 alan taşır."""
    a = _evaluation("b1", "A parti", 10, full=0.5, partial=0.2, crash=0.3, p99=7.0, mean_g=4.0)
    b = _evaluation("b2", "B parti", 20, full=0.7, partial=0.1, crash=0.2, p99=6.0, mean_g=3.5)
    result = compare_evaluations(a, b)
    assert set(result) == {"a", "b", "deltas"}
    assert set(result["a"]) == _SIDE_KEYS
    assert set(result["b"]) == _SIDE_KEYS
    assert set(result["deltas"]) == _DELTA_KEYS
    assert result["a"]["batch_id"] == "b1" and result["a"]["label"] == "A parti"
    assert result["b"]["batch_id"] == "b2" and result["b"]["label"] == "B parti"
    assert result["a"]["evaluated"] == 10 and result["b"]["evaluated"] == 20
    assert result["a"]["max_g_p99"] == pytest.approx(7.0)
    assert result["a"]["avg_max_g"] == pytest.approx(4.0)
    deltas = result["deltas"]
    assert deltas["evaluated"] == 10
    assert isinstance(deltas["evaluated"], int)
    assert deltas["full_success_rate"] == pytest.approx(0.2)
    assert deltas["partial_success_rate"] == pytest.approx(-0.1)
    assert deltas["crash_rate"] == pytest.approx(-0.1)
    assert deltas["max_g_p99"] == pytest.approx(-1.0)
    assert deltas["avg_max_g"] == pytest.approx(-0.5)
    _assert_all_finite(result)


def test_compare_evaluations_none_propagation() -> None:
    """Taraflardan biri None ise delta None; metrik yoksa (metrics None) alanlar None."""
    a = {
        "batch": {"batch_id": "b1", "label": "A"},
        "evaluated": 4,
        "metrics": None,
        "max_g": None,
    }
    b = _evaluation("b2", "B", 6, full=0.75, partial=0.25, crash=0.0, p99=5.0, mean_g=2.0)
    result = compare_evaluations(a, b)
    for key in ("full_success_rate", "partial_success_rate", "crash_rate", "max_g_p99",
                "avg_max_g"):
        assert result["a"][key] is None
        assert result["deltas"][key] is None
    assert result["deltas"]["evaluated"] == 2
    assert result["b"]["full_success_rate"] == pytest.approx(0.75)
    # Tek metrik None: yalnız onun deltası None, diğerleri hesaplanır.
    a2 = _evaluation("b1", "A", 10, full=None, partial=0.2, crash=0.3, p99=7.0, mean_g=None)
    b2 = _evaluation("b2", "B", 20, full=0.7, partial=0.1, crash=0.2, p99=6.0, mean_g=3.5)
    result2 = compare_evaluations(a2, b2)
    assert result2["a"]["full_success_rate"] is None
    assert result2["deltas"]["full_success_rate"] is None
    assert result2["a"]["avg_max_g"] is None
    assert result2["deltas"]["avg_max_g"] is None
    assert result2["deltas"]["partial_success_rate"] == pytest.approx(-0.1)
    assert result2["deltas"]["crash_rate"] == pytest.approx(-0.1)
    assert result2["deltas"]["max_g_p99"] == pytest.approx(-1.0)
    # NaN/Inf metrikler None'a düşer; çıktı NaN/Inf içermez.
    b_nan = _evaluation(
        "b3", "C", 1, full=float("nan"), partial=float("inf"), crash=0.5, p99=3.0, mean_g=2.0,
    )
    result3 = compare_evaluations(a2, b_nan)
    assert result3["b"]["full_success_rate"] is None
    assert result3["b"]["partial_success_rate"] is None
    assert result3["deltas"]["full_success_rate"] is None
    assert result3["deltas"]["partial_success_rate"] is None
    assert result3["b"]["crash_rate"] == pytest.approx(0.5)
    _assert_all_finite(result3)


def test_compare_evaluations_missing_fields() -> None:
    """Eksik alanlar: evaluated 0, oranlar None, batch_id/label üst seviyeden ya da boş."""
    empty = compare_evaluations({}, {})
    for side in ("a", "b"):
        assert empty[side]["batch_id"] is None
        assert empty[side]["label"] == ""
        assert empty[side]["evaluated"] == 0
        assert empty[side]["full_success_rate"] is None
        assert empty[side]["avg_max_g"] is None
    assert empty["deltas"] == {
        "evaluated": 0,
        "full_success_rate": None,
        "partial_success_rate": None,
        "crash_rate": None,
        "max_g_p99": None,
        "avg_max_g": None,
    }
    a = {"batch_id": "bx", "label": "üst etiket", "evaluated": 2}
    b = {"batch": {"batch_id": "by", "label": ""}, "label": "B üst", "evaluated": 5}
    result = compare_evaluations(a, b)
    assert result["a"]["batch_id"] == "bx" and result["a"]["label"] == "üst etiket"
    assert result["b"]["batch_id"] == "by" and result["b"]["label"] == "B üst"
    assert result["deltas"]["evaluated"] == 3
    assert all(
        value is None
        for key, value in result["deltas"].items()
        if key != "evaluated"
    )
    assert all(
        math.isfinite(value)
        for value in (result["deltas"]["evaluated"],)
    )
