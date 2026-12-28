"""W6 — Değerlendirme yardımcıları (``admin.evaluation``) — saf fonksiyonlar.

Panelin değerlendirme sekmesi için ağırlıklı metrikler, boyut/kova kırılımı ve
iki parti değerlendirmesinin karşılaştırması. Yalnız standart kütüphane
kullanılır; G/Ç yapılmaz, girdiler değiştirilmez ve NaN/Inf üretilmez.
Değerlendirme sayaç/oranları, ``max_g`` ve ağırlıklı toplamlar
``infra_failure`` satırlarını dışarıda bırakır (``engine.store`` SQL
agregatları ve ``metrics.evaluate`` ile aynı payda).
"""

from __future__ import annotations

import math
from typing import Any

#: Kırılım boyutları (bu sırayla): ``(dimension, label)``.
DIMENSIONS: tuple[tuple[str, str], ...] = (
    ("wind_speed_kt", "Rüzgâr hızı (kt)"),
    ("wind_direction_deg", "Rüzgâr yönü"),
    ("mass_kg", "Kütle"),
    ("failure_type", "Arıza türü"),
    ("failure_onset_phase", "Arıza başlangıç fazı"),
)
#: Rüzgâr hızı kovaları (sabit sıra; sınırlar [alt, üst)).
WIND_SPEED_BUCKETS: tuple[str, ...] = ("0–10", "10–20", "20–30", "30–40", "40+")
#: Rüzgâr yönü kovaları (sabit sıra: baş, yan, kuyruk).
WIND_DIRECTION_HEAD: str = "baş (0–45 veya 315–360)"
WIND_DIRECTION_CROSS: str = "yan (45–135 veya 225–315)"
WIND_DIRECTION_TAIL: str = "kuyruk (135–225)"
WIND_DIRECTION_BUCKETS: tuple[str, ...] = (
    WIND_DIRECTION_HEAD, WIND_DIRECTION_CROSS, WIND_DIRECTION_TAIL,
)
#: Kütle kovaları (MTOW sınırına göre).
MASS_UNDER: str = "≤ MTOW"
MASS_OVER: str = "> MTOW (aşırı yük)"
MASS_BUCKETS: tuple[str, ...] = (MASS_UNDER, MASS_OVER)
#: Varsayılan MTOW (kg).
DEFAULT_MTOW_KG: float = 12000.0
#: Karşılaştırma çıktısındaki oran/metrik anahtarları.
_COMPARE_METRIC_KEYS: tuple[str, ...] = (
    "full_success_rate", "partial_success_rate", "crash_rate", "max_g_p99", "avg_max_g",
)


def _as_number(value: Any) -> float | None:
    """Sonlu sayıyı ``float``'a çevirir (bool/None/metin/NaN/Inf → ``None``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _as_probability(value: Any) -> float:
    """Olasılığı negatif olmayan sonlu ``float``'a çevirir (geçersiz → ``0.0``)."""
    number = _as_number(value)
    if number is None or number < 0.0:
        return 0.0
    return number


def _is_infra_failure(item: dict[str, Any]) -> bool:
    """Satır/özet ``infra_failure`` bayrağı (SQL ``COALESCE(infra_failure,0)=0`` dışı)."""
    return bool(item.get("infra_failure"))


def weighted_metrics(
    summaries: list[dict[str, Any]], probabilities: dict[str, float]
) -> dict[str, Any]:
    """Uçuş özetlerini senaryo olasılıklarıyla ağırlıklandırır.

    ``infra_failure`` doğru olan özetler değerlendirmeye alınmaz: ``evaluated``,
    ``probability_mass``, outcome oranları, ``avg_max_g`` ve ağırlıksız tam
    başarı oranı yalnız geçerli özetlerden hesaplanır (``engine.store`` SQL
    agregatları ve ``done_summaries`` ile aynı payda; altyapı hatası uçuş
    sonucu sayılmaz).

    Args:
        summaries: ``flight_summary`` sözlükleri (``scenario_id``, ``outcome``,
            ``max_g``; ``infra_failure: True`` taşıyanlar dışarıda kalır).
        probabilities: ``scenario_id → olasılık`` haritası (eksik/negatif → 0).

    Returns:
        ``evaluated``, ``probability_mass``, ağırlıklı ``full_success_rate`` /
        ``partial_success_rate`` / ``failure_rate``, ağırlıklı ``avg_max_g`` ve
        ağırlıksız ``unweighted_full_success_rate``. Olasılık kütlesi 0 ise
        ağırlıklı alanlar ``None`` olur.
    """
    evaluated = 0
    counts = {"full_success": 0, "partial_success": 0, "failure": 0}
    weighted = {"full_success": 0.0, "partial_success": 0.0, "failure": 0.0}
    mass = 0.0
    g_weighted_sum = 0.0
    g_weight_sum = 0.0
    prob_map = probabilities if isinstance(probabilities, dict) else {}
    for summary in summaries:
        if not isinstance(summary, dict):
            continue
        if _is_infra_failure(summary):
            continue
        evaluated += 1
        sid = str(summary.get("scenario_id"))
        p = _as_probability(prob_map.get(sid, 0.0))
        outcome = summary.get("outcome")
        if outcome in weighted:
            weighted[outcome] += p
            counts[outcome] += 1
        mass += p
        max_g = _as_number(summary.get("max_g"))
        if max_g is not None:
            g_weighted_sum += p * max_g
            g_weight_sum += p
    if mass > 0.0:
        full_rate: float | None = weighted["full_success"] / mass
        partial_rate: float | None = weighted["partial_success"] / mass
        failure_rate: float | None = weighted["failure"] / mass
        avg_max_g: float | None = (g_weighted_sum / g_weight_sum) if g_weight_sum > 0.0 else None
    else:
        full_rate = None
        partial_rate = None
        failure_rate = None
        avg_max_g = None
    unweighted_full: float | None = (
        counts["full_success"] / evaluated if evaluated > 0 else None
    )
    return {
        "evaluated": evaluated,
        "probability_mass": mass,
        "full_success_rate": full_rate,
        "partial_success_rate": partial_rate,
        "failure_rate": failure_rate,
        "avg_max_g": avg_max_g,
        "unweighted_full_success_rate": unweighted_full,
    }


def _scenario_value(
    row: dict[str, Any],
    scenarios: dict[str, dict[str, Any]] | None,
    field: str,
) -> Any:
    """Senaryo alanını ``scenarios`` haritasından, yoksa ``scenario_brief``'ten alır."""
    sid_raw = row.get("scenario_id")
    sid = str(sid_raw) if sid_raw is not None else ""
    value: Any = None
    if isinstance(scenarios, dict) and sid in scenarios:
        scenario = scenarios.get(sid)
        if isinstance(scenario, dict):
            if field in ("wind_speed_kt", "wind_direction_deg"):
                wind = scenario.get("wind")
                if isinstance(wind, dict):
                    key = "speed_kt" if field == "wind_speed_kt" else "direction_deg"
                    value = wind.get(key)
            elif field == "mass_kg":
                value = scenario.get("mass_kg")
            elif field in ("failure_type", "failure_onset_phase"):
                failure = scenario.get("failure")
                if isinstance(failure, dict):
                    key = "type" if field == "failure_type" else "onset_phase"
                    value = failure.get(key)
    if value is None:
        brief = row.get("scenario_brief")
        if isinstance(brief, dict):
            value = brief.get(field)
    return value


def _bucket_key(dimension: str, value: Any, mtow_kg: float) -> str | None:
    """Bir değeri boyutun kova anahtarına eşler (değer yoksa/geçersizse ``None``)."""
    if dimension == "wind_speed_kt":
        number = _as_number(value)
        if number is None:
            return None
        if number < 10.0:
            return WIND_SPEED_BUCKETS[0]
        if number < 20.0:
            return WIND_SPEED_BUCKETS[1]
        if number < 30.0:
            return WIND_SPEED_BUCKETS[2]
        if number < 40.0:
            return WIND_SPEED_BUCKETS[3]
        return WIND_SPEED_BUCKETS[4]
    if dimension == "wind_direction_deg":
        number = _as_number(value)
        if number is None:
            return None
        deg = number % 360.0
        if deg <= 45.0 or deg >= 315.0:
            return WIND_DIRECTION_HEAD
        if deg < 135.0 or deg > 225.0:
            return WIND_DIRECTION_CROSS
        return WIND_DIRECTION_TAIL
    if dimension == "mass_kg":
        number = _as_number(value)
        if number is None:
            return None
        return MASS_UNDER if number <= mtow_kg else MASS_OVER
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _row_probability(row: dict[str, Any], probabilities: dict[str, float] | None) -> float:
    """Satırın olasılığı: sayısal ``probability`` yoksa ``probabilities[sid]``."""
    p = _as_number(row.get("probability"))
    if p is None and isinstance(probabilities, dict):
        sid_raw = row.get("scenario_id")
        if sid_raw is not None:
            p = _as_number(probabilities.get(str(sid_raw)))
    if p is None or p < 0.0:
        return 0.0
    return p


def _bucket_payload(
    key: str, rows: list[dict[str, Any]], probabilities: dict[str, float] | None
) -> dict[str, Any]:
    """Bir kovanın sayaç, oran, max G ve ağırlıklı özetini hesaplar.

    ``n`` ve ``probability_sum`` kovadaki tüm satırları kapsar; ``evaluated``,
    outcome sayaçları, ``avg_max_g`` ve ``weighted_full_success_rate`` yalnız
    ``status='done'`` ve ``infra_failure`` olmayan satırlardan hesaplanır
    (``engine.store.breakdown_aggregates`` ile aynı semantik).
    """
    done = [
        row
        for row in rows
        if row.get("status") == "done" and not _is_infra_failure(row)
    ]
    evaluated = len(done)
    full = sum(1 for row in done if row.get("outcome") == "full_success")
    partial = sum(1 for row in done if row.get("outcome") == "partial_success")
    failure = sum(1 for row in done if row.get("outcome") == "failure")
    g_values = [g for g in (_as_number(row.get("max_g")) for row in done) if g is not None]
    probability_sum = sum(_row_probability(row, probabilities) for row in rows)
    done_weight_sum = 0.0
    done_full_weight = 0.0
    for row in done:
        p = _row_probability(row, probabilities)
        done_weight_sum += p
        if row.get("outcome") == "full_success":
            done_full_weight += p
    return {
        "key": key,
        "n": len(rows),
        "evaluated": evaluated,
        "full_success": full,
        "partial_success": partial,
        "failure": failure,
        "full_success_rate": (full / evaluated) if evaluated else None,
        "avg_max_g": (sum(g_values) / len(g_values)) if g_values else None,
        "probability_sum": probability_sum,
        "weighted_full_success_rate": (
            (done_full_weight / done_weight_sum) if done_weight_sum > 0.0 else None
        ),
    }


def breakdown(
    rows: list[dict[str, Any]],
    scenarios: dict[str, dict[str, Any]] | None = None,
    *,
    probabilities: dict[str, float] | None = None,
    mtow_kg: float = DEFAULT_MTOW_KG,
) -> list[dict[str, Any]]:
    """İş özetlerini boyutlara ve kovalara kırar (panel kırılım tablosu).

    Args:
        rows: ``QueueStore.list_jobs`` özetleri (``scenario_brief`` ya da
            ``scenarios`` haritası; ``status``, ``outcome``, ``max_g``,
            ``probability``).
        scenarios: İsteğe bağlı ``scenario_id → senaryo`` haritası; verilmişse
            alanlar önce oradan okunur.
        probabilities: Satırda sayısal ``probability`` yoksa kullanılacak
            ``scenario_id → olasılık`` haritası.
        mtow_kg: Kütle kovası sınırı (kg).

    Returns:
        Her boyut için ``{"dimension", "label", "buckets"}``; boş kovalar
        listelenmez, hiç satır yoksa her boyut boş ``buckets`` ile döner.
        Kova başına ``n`` ve ``probability_sum`` tüm satırları kapsar;
        ``evaluated``, outcome sayaçları, ``avg_max_g`` ve
        ``weighted_full_success_rate`` yalnız ``status='done'`` ve
        ``infra_failure`` olmayan satırlardan hesaplanır
        (``engine.store.breakdown_aggregates`` ve ``metrics.evaluate`` ile aynı
        payda; ``infra_failure=1`` uçuş sonucu sayılmaz).
    """
    mtow = _as_number(mtow_kg)
    if mtow is None:
        mtow = DEFAULT_MTOW_KG
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {
        dimension: {} for dimension, _label in DIMENSIONS
    }
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for dimension, _label in DIMENSIONS:
            value = _scenario_value(row, scenarios, dimension)
            bucket = _bucket_key(dimension, value, mtow)
            if bucket is None:
                continue
            grouped[dimension].setdefault(bucket, []).append(row)
    out: list[dict[str, Any]] = []
    for dimension, label in DIMENSIONS:
        bucket_map = grouped[dimension]
        if dimension == "wind_speed_kt":
            keys = [key for key in WIND_SPEED_BUCKETS if key in bucket_map]
        elif dimension == "wind_direction_deg":
            keys = [key for key in WIND_DIRECTION_BUCKETS if key in bucket_map]
        elif dimension == "mass_kg":
            keys = [key for key in MASS_BUCKETS if key in bucket_map]
        else:
            keys = sorted(bucket_map, key=lambda key: (-len(bucket_map[key]), key))
        buckets = [
            _bucket_payload(key, bucket_map[key], probabilities)
            for key in keys
            if bucket_map[key]
        ]
        out.append({"dimension": dimension, "label": label, "buckets": buckets})
    return out


def _compare_side(data: dict[str, Any]) -> dict[str, Any]:
    """``_api_evaluation`` yanıtından karşılaştırma tarafını (8 alan) çıkarır."""
    source = data if isinstance(data, dict) else {}
    batch_raw = source.get("batch")
    batch = batch_raw if isinstance(batch_raw, dict) else {}
    metrics_raw = source.get("metrics")
    metrics = metrics_raw if isinstance(metrics_raw, dict) else {}
    max_g_raw = source.get("max_g")
    max_g = max_g_raw if isinstance(max_g_raw, dict) else {}
    evaluated_raw = source.get("evaluated", 0)
    evaluated = 0
    if isinstance(evaluated_raw, int) and not isinstance(evaluated_raw, bool):
        evaluated = evaluated_raw
    elif isinstance(evaluated_raw, float) and math.isfinite(evaluated_raw):
        evaluated = int(evaluated_raw)
    return {
        "batch_id": batch.get("batch_id") or source.get("batch_id"),
        "label": batch.get("label") or source.get("label", ""),
        "evaluated": evaluated,
        "full_success_rate": _as_number(metrics.get("full_success_rate")),
        "partial_success_rate": _as_number(metrics.get("partial_success_rate")),
        "crash_rate": _as_number(metrics.get("crash_rate")),
        "max_g_p99": _as_number(metrics.get("max_g_p99")),
        "avg_max_g": _as_number(max_g.get("mean")),
    }


def compare_evaluations(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """İki parti değerlendirmesini karşılaştırır (``deltas`` = B − A).

    Taraflardan biri ``None`` olan metrikte delta da ``None`` olur.
    """
    side_a = _compare_side(a)
    side_b = _compare_side(b)
    deltas: dict[str, Any] = {"evaluated": side_b["evaluated"] - side_a["evaluated"]}
    for key in _COMPARE_METRIC_KEYS:
        va = side_a[key]
        vb = side_b[key]
        deltas[key] = (vb - va) if (va is not None and vb is not None) else None
    return {"a": side_a, "b": side_b, "deltas": deltas}
