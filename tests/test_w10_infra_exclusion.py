"""W10: ``infra_failure`` satırları oran/G/veto/paired paydasının dışında.

``metrics.engine.evaluate`` ve ``orchestrator.multigen._measure`` altyapı
düşmesi (istisna/watchdog — ölçüm gelmemiş) satırlarını başarısızlık olarak
saymaz; tümü düşmüşse ``evaluate`` nesli 0% başarı diye yazmak yerine hata
verir. Eşleştirilmiş istatistik yalnız iki tarafta da geçerli olan
``scenario_id`` çiftleri üzerinden hesaplanır.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from metrics.engine import evaluate
from orchestrator.multigen import (
    _measure,
    _safe_paired_stats,
    _veto_reasons,
)


def _row(
    scenario_id: str,
    outcome: str,
    max_g: float,
    *,
    max_g_land: float | None = None,
    max_g_flight: float | None = None,
    reasons: tuple[str, ...] = (),
    infra: bool = False,
    crash_cause: str | None = None,
    tailstrike: bool = False,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "scenario_id": scenario_id,
        "outcome": outcome,
        "failure_reasons": list(reasons),
        "tailstrike": tailstrike,
        "max_g": max_g,
    }
    if max_g_land is not None:
        row["max_g_land"] = max_g_land
    if max_g_flight is not None:
        row["max_g_flight"] = max_g_flight
    if infra:
        row["infra_failure"] = True
    if crash_cause is not None:
        row["crash_cause"] = crash_cause
    return row


def _write_run(tmp_path: Path, name: str, rows: list[dict[str, Any]]) -> Path:
    run_dir = tmp_path / name
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "flight_summaries.json").write_text(
        json.dumps(rows), encoding="utf-8"
    )
    return run_dir


# ---------------------------------------------------------------- evaluate


def test_evaluate_excludes_infra_failure_from_rates_and_g() -> None:
    """infra_failure satırı: paydaya, G'ye, kaza/tailstrike oranına girmez."""
    summaries = [
        _row("s0", "full_success", 1.5),
        _row("s1", "full_success", 1.8),
        _row(
            "s2",
            "failure",
            9.0,
            reasons=("crash",),
            infra=True,
            crash_cause="sink",
            tailstrike=True,
        ),
    ]
    metrics = evaluate(summaries, 0)
    assert metrics["full_success_rate"] == pytest.approx(1.0)
    assert metrics["partial_success_rate"] == 0.0
    assert metrics["crash_rate"] == 0.0
    assert metrics["tailstrike_rate"] == 0.0
    assert metrics["max_g_p99"] == pytest.approx(1.8)


def test_evaluate_mixed_rates_use_valid_denominator() -> None:
    summaries = [
        _row("s0", "full_success", 1.5),
        _row("s1", "full_success", 1.6),
        _row("s2", "partial_success", 2.5),
        _row("s3", "failure", 0.0, infra=True),
    ]
    metrics = evaluate(summaries, 3)
    assert metrics["full_success_rate"] == pytest.approx(2 / 3)
    assert metrics["partial_success_rate"] == pytest.approx(1 / 3)
    assert metrics["crash_rate"] == 0.0
    assert metrics["max_g_p99"] == pytest.approx(2.5)


def test_evaluate_all_infra_failure_raises() -> None:
    """Tümü düşmüşse nesil 0% başarı diye yazılmaz; açık hata verilir."""
    with pytest.raises(ValueError, match="infra_failure"):
        evaluate([_row("s0", "failure", 0.0, infra=True)], 0)
    # Boş liste eski mesajını korur.
    with pytest.raises(ValueError, match="Değerlendirilecek uçuş özeti yok"):
        evaluate([], 0)


# ----------------------------------------------------------------- _measure


def test_measure_excludes_infra_rows_from_g_and_veto(tmp_path: Path) -> None:
    rows = [
        _row("s0", "full_success", 1.5, max_g_land=1.4, max_g_flight=1.2),
        _row("s1", "full_success", 1.6, max_g_land=1.5, max_g_flight=1.3),
        _row(
            "s2",
            "failure",
            4.5,
            max_g_land=4.5,
            max_g_flight=2.0,
            reasons=("hard_landing",),
        ),
        _row(
            "s3",
            "failure",
            12.0,
            max_g_land=12.0,
            max_g_flight=9.0,
            infra=True,
            crash_cause="sink",
        ),
    ]
    run_dir = _write_run(tmp_path, "cand", rows)
    summary = {
        "success_rate": 2 / 3,
        "partial_success_rate": 0.0,
        "max_g_p99": 4.5,
        "tailstrike_rate": 0.0,
    }
    measure = _measure(run_dir, summary)
    # infra satırı düştü: 3 geçerli satır.
    assert len(measure.rows) == 3
    assert all(not row.get("infra_failure") for row in measure.rows)
    # land değerleri [1.4, 1.5, 4.5] → 2. en yüksek 1.5 (filtresiz 4.5 olurdu).
    assert measure.land_p90 == pytest.approx(1.5)
    # robust: [4.5, 1.6] ort. (infra 12.0 hesaba girmez).
    assert measure.robust == pytest.approx((4.5 + 1.6) / 2)
    # maneuver: [2.0, 1.3, 1.2] → 2. en yüksek 1.3 (infra 9.0 girmez).
    assert measure.maneuver == pytest.approx(1.3)
    assert measure.metrics["max_g_land_p90"] == pytest.approx(1.5)

    # Veto: adayda altyapı satırı crash_cause taşısa bile kaza artışı sayılmaz;
    # land_p90 1.5 ≤ 3.0; tam oran eşit → veto yok.
    incumbent_dir = _write_run(
        tmp_path,
        "inc",
        [
            _row("s0", "full_success", 1.5, max_g_land=1.4, max_g_flight=1.2),
            _row("s1", "full_success", 1.6, max_g_land=1.5, max_g_flight=1.3),
            _row("s2", "failure", 4.5, max_g_land=4.5, max_g_flight=2.0,
                 reasons=("hard_landing",)),
        ],
    )
    incumbent = _measure(incumbent_dir, dict(summary))
    assert (
        _veto_reasons(measure.metrics, incumbent.metrics, measure.rows, incumbent.rows)
        == []
    )


def test_measure_all_infra_rows_fall_back_to_raw_rows(tmp_path: Path) -> None:
    """Tüm satırlar infra ise (savunma amaçlı) satırlar olduğu gibi kalır."""
    rows = [_row("s0", "failure", 0.0, max_g_land=0.0, infra=True)]
    run_dir = _write_run(tmp_path, "all_infra", rows)
    measure = _measure(
        run_dir, {"success_rate": 0.0, "partial_success_rate": 0.0}
    )
    assert len(measure.rows) == 1
    assert measure.robust == 0.0


def test_paired_stats_skip_infra_rows_on_both_sides(tmp_path: Path) -> None:
    """Paired b/c/n yalnız iki tarafta da geçerli scenario_id çiftlerinden."""
    cand_dir = _write_run(
        tmp_path,
        "cand",
        [
            _row("s0", "full_success", 1.5, max_g_land=1.4),
            _row("s1", "full_success", 1.6, max_g_land=1.5),
            _row("s2", "failure", 0.0, max_g_land=0.0, infra=True),
        ],
    )
    inc_dir = _write_run(
        tmp_path,
        "inc",
        [
            _row("s0", "full_success", 1.5, max_g_land=1.4),
            _row("s1", "failure", 3.2, max_g_land=3.2, reasons=("hard_landing",)),
            _row("s2", "full_success", 1.7, max_g_land=1.6),
        ],
    )
    cand = _measure(cand_dir, {"success_rate": 1.0})
    inc = _measure(inc_dir, {"success_rate": 2 / 3})
    stats = _safe_paired_stats(cand.rows, inc.rows)
    # Yalnız (s0, s0) ve (s1, s1) eşleşir: b=1 (s1 aday full > şampiyon failure), c=0.
    assert stats["n"] == 2
    assert stats["b"] == 1
    assert stats["c"] == 0
    # Şampiyonun s2'si adayda geçerli satır olmadığından eşleşmez (bilgi alanı).
    assert stats["n_incumbent_only"] == 1
    assert stats["se"] is not None
