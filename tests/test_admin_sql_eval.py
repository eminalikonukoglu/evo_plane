"""W6.3 — Panel değerlendirme uçlarının SQL agregasyonlu sürümü testleri.

Gerçek HTTP üzerinden ``/api/batches/<id>/evaluation``, ``/breakdown`` ve
``/api/compare`` uçları eski satır-tabanlı referansla karşılaştırılır; sayfalama,
belleğe tam yükleme yapılmaması (spy), büyük parti (3000 iş), uç durumlar
(boş parti, bilinmeyen parti, kova sınırları, ağırlıklı kütle 0) ve compare
doğrulanır. Uçuş koşulmaz; işler ``QueueStore`` üzerinden doğrudan yazılır.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from admin.evaluation import DIMENSIONS, breakdown, compare_evaluations, weighted_metrics
from admin.server import ADMIN_SCHEMA, AdminApp, create_server
from engine.store import JOB_OUTCOMES, QueueStore
from metrics.engine import evaluate


def _bundle() -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16"},
        "autopilot_def": {"name": "ap-test", "gains": {"kp": 1.0}},
        "options": {"use_twin_commands": True, "cruise_speedup": 1.0},
    }


def _scenario(sid: str, index: int = 0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "wind": {"speed_kt": float(index % 45), "direction_deg": float((index * 30) % 360)},
        "mass_kg": 10000.0 + (index % 2) * 2000.0,
        "failure": {"type": "none" if index % 2 == 0 else "engine", "onset_phase": "cruise"},
    }


def _serve(app: AdminApp) -> tuple[Any, threading.Thread, str]:
    server = create_server(app, "127.0.0.1", 0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture()
def panel(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Geçici kuyruk + panel sunucusu (iş parçacığı); kapanışta düzgün durdurulur."""
    queue_path = tmp_path / "queue.sqlite3"
    app = AdminApp(queue_path, runs_root=tmp_path / "runs")
    server, thread, base = _serve(app)
    try:
        yield {"base": base, "app": app, "queue": queue_path}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _http(base: str, path: str) -> tuple[int, Any]:
    request = urllib.request.Request(base + path, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
    return status, json.loads(raw.decode("utf-8"))


def _assert_same(actual: Any, expected: Any, path: str = "$") -> None:
    """Yapısal eşitlik: anahtar kümeleri birebir, listeler sıralı, float'lar approx."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        assert set(actual) == set(expected), f"{path}: anahtar kümeleri farklı"
        for key in expected:
            _assert_same(actual[key], expected[key], f"{path}.{key}")
        return
    if isinstance(expected, list):
        assert isinstance(actual, list), path
        assert len(actual) == len(expected), f"{path}: uzunluk farklı"
        for index, (a_item, e_item) in enumerate(zip(actual, expected, strict=True)):
            _assert_same(a_item, e_item, f"{path}[{index}]")
        return
    if isinstance(expected, (bool, str)) or expected is None:
        assert actual == expected, f"{path}: {actual!r} != {expected!r}"
        return
    if isinstance(expected, (int, float)):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool), path
        if isinstance(expected, int) and isinstance(actual, int):
            assert actual == expected, f"{path}: {actual!r} != {expected!r}"
        else:
            assert actual == pytest.approx(expected), f"{path}: {actual!r} != {expected!r}"
        return
    assert actual == expected, f"{path}: {actual!r} != {expected!r}"


def _legacy_evaluation(
    store: QueueStore, batch_id: str, *, rows_limit: int, rows_offset: int
) -> dict[str, Any]:
    """Eski satır-tabanlı ``_compute_evaluation`` hesabı (W6.3 öncesi mantık; referans)."""
    batch = store.get_batch(batch_id)
    assert batch is not None
    inputs = store.evaluation_inputs(batch_id)
    rows = store.list_jobs(batch_id=batch_id, limit=100_000, order="asc")
    # W12.6: infra_failure=1 işler değerlendirme paydasına girmez (özetler, outcome,
    # max_g ve olasılık kütlesi); satır kolonundan senaryo kimlikleri çıkarılır.
    infra_ids = {row["id"] for row in rows if row.get("infra_failure")}
    infra_sids = {str(row["scenario_id"]) for row in rows if row.get("infra_failure")}
    summaries = [
        summary
        for summary in inputs["summaries"]
        if str(summary.get("scenario_id")) not in infra_sids
    ]
    counts = inputs["counts"]
    outcomes = {name: 0 for name in JOB_OUTCOMES}
    for row in rows:
        if (
            row["status"] == "done"
            and not row.get("infra_failure")
            and row["outcome"] in outcomes
        ):
            outcomes[str(row["outcome"])] += 1
    metrics_payload: dict[str, Any] | None = None
    if summaries:
        try:
            metrics_payload = evaluate(summaries, 0, scenarios=inputs["scenarios"])
        except ValueError as exc:
            metrics_payload = {"error": str(exc)}
    reasons: Counter[str] = Counter()
    for row in rows:
        for reason in row["failure_reasons"]:
            reasons[str(reason)] += 1
    gs = [
        float(row["max_g"]) for row in rows
        if row["status"] == "done"
        and not row.get("infra_failure")
        and isinstance(row["max_g"], (int, float))
    ]
    max_g_stats = {"min": min(gs), "mean": sum(gs) / len(gs), "max": max(gs)} if gs else None
    infra_failures = len(infra_ids)
    probabilities = {
        str(row["scenario_id"]): row["probability"]
        for row in rows
        if row["status"] == "done"
        and not row.get("infra_failure")
        and isinstance(row.get("probability"), (int, float))
        and not isinstance(row.get("probability"), bool)
    }
    weighted = weighted_metrics(summaries, probabilities)
    batch_public = {key: value for key, value in batch.items() if key != "def_bundle"}
    page = rows[rows_offset : rows_offset + rows_limit]
    rows_total = int(counts["total"])
    return {
        "schema": ADMIN_SCHEMA,
        "batch": batch_public,
        "counts": counts,
        "evaluated": len(summaries),
        "ready": bool(summaries),
        "metrics": metrics_payload,
        "weighted": weighted,
        "infra_failures": infra_failures,
        "outcomes": outcomes,
        "top_failure_reasons": [
            {"reason": reason, "count": count} for reason, count in reasons.most_common(20)
        ],
        "max_g": max_g_stats,
        "rows": page,
        "rows_total": rows_total,
        "rows_offset": rows_offset,
        "rows_limit": rows_limit,
        "rows_truncated": (rows_offset + len(page)) < rows_total,
    }


#: Karışık sentetik parti: ilk 12 satır done (m01..m10, m15, m16), kalanı
#: sırasıyla failed (m11), canceled (m12), running (m13), pending (m14).
#: Alanlar: sid, speed, direction, mass_kg, failure_type, onset_phase, probability.
_MIXED_ROWS: tuple[tuple[Any, ...], ...] = (
    ("m01", 0.0, 0.0, 12000.0, "none", None, 0.10),
    ("m02", 10.0, 90.0, 12000.5, "engine", "cruise", 0.20),
    ("m03", 40.0, 180.0, 9000.0, "none", "cruise", 0.15),
    ("m04", 20.0, 270.0, 11000.0, "sensor_noise", "approach", 0.05),
    ("m05", 30.0, 45.0, 12000.0, "flap_gear", "landing", 0.25),
    ("m06", 10.0, 135.0, 13000.0, "none", None, 0.10),
    ("m07", 0.0, 225.0, 10000.0, "engine", "cruise", None),
    ("m08", 35.0, 315.0, 8000.0, "none", None, 0.05),
    ("m09", 15.0, 46.0, 12000.0, "engine", "takeoff", 0.10),
    ("m10", 25.0, 314.0, 12000.0, "cg_shift", "cruise", 0.05),
    ("m15", 20.0, 90.0, 10000.0, "engine", "approach", 0.07),
    ("m16", 40.0, 180.0, 12000.0, "none", "landing", 0.08),
    ("m11", 45.0, 134.0, 12500.0, "none", None, 0.10),
    ("m12", 5.0, 226.0, 12000.0, "engine", None, None),
    ("m13", None, None, None, "none", "", 0.20),
    ("m14", 0.0, 0.0, 12000.0, "none", None, 0.30),
)

#: İlk 12 işin (done) özetleri: outcome, max_g, failure_reasons, tailstrike, infra.
_MIXED_DONE: tuple[tuple[Any, ...], ...] = (
    ("full_success", 2.0, [], False, False),  # m01
    ("full_success", 3.0, [], False, False),  # m02
    ("partial_success", 4.0, [], True, False),  # m03
    ("failure", 6.0, ["crash", "runway_exit"], False, False),  # m04
    ("failure", 5.0, ["hard_landing"], False, False),  # m05
    ("failure", 0.0, [], False, True),  # m06 (altyapı hatası)
    ("full_success", None, [], False, False),  # m07 (max_g ve olasılık yok)
    ("failure", 7.0, ["crash"], False, False),  # m08
    ("partial_success", 3.5, ["runway_exit"], False, False),  # m09
    ("failure", 6.5, ["crash", "hard_landing", "runway_exit"], False, False),  # m10
    ("failure", 6.0, ["crash"], False, False),  # m15
    ("partial_success", 2.25, ["hard_landing", "mission_target_missed"], True, False),  # m16
)


def _build_mixed(queue_path: Path) -> str:
    """16 işlik karışık sentetik partiyi (``MIX``) kurar ve durumlarını yazar."""
    rows = [
        {
            "scenario": {
                "scenario_id": sid,
                "wind": {"speed_kt": speed, "direction_deg": direction},
                "mass_kg": mass,
                "failure": {"type": ftype, "onset_phase": phase},
            },
            "probability": probability,
            "label": f"lbl-{sid}",
        }
        for sid, speed, direction, mass, ftype, phase, probability in _MIXED_ROWS
    ]
    with QueueStore(queue_path) as store:
        store.create_batch(
            rows, def_bundle=_bundle(), batch_id="MIX", label="karışık", now=1.0, reuse=False
        )
        claimed = store.claim(limit=12, worker_id="w-mix", lease_s=600.0, now=2.0)
        assert len(claimed) == 12
        for job, spec in zip(claimed, _MIXED_DONE, strict=True):
            outcome, max_g, reasons, tailstrike, infra = spec
            summary = {
                "scenario_id": job["scenario_id"],
                "tier": 1,
                "outcome": outcome,
                "max_g": max_g,
                "failure_reasons": reasons,
                "tailstrike": tailstrike,
            }
            assert store.complete(
                job["id"],
                lease_token=job["lease_token"],
                summary=summary,
                infra_failure=infra,
                now=3.0,
            )
        failed = store.claim(limit=1, worker_id="w-mix", lease_s=600.0, now=4.0)
        assert len(failed) == 1 and failed[0]["scenario_id"] == "m11"
        assert store.fail(
            failed[0]["id"],
            lease_token=failed[0]["lease_token"],
            error="boom",
            retry=False,
            now=5.0,
        ) == "failed"
        jobs = store.list_jobs(batch_id="MIX", limit=100, order="asc")
        by_sid = {job["scenario_id"]: job for job in jobs}
        assert store.cancel_job(by_sid["m12"]["id"], now=6.0) is True
        running = store.claim(limit=1, worker_id="w-mix", lease_s=600.0, now=7.0)
        assert len(running) == 1 and running[0]["scenario_id"] == "m13"
    return "MIX"


def _empty_batch(queue_path: Path, batch_id: str = "EMPTY") -> None:
    """İşi olmayan parti kurar (``jobs`` satırları silinir; parti kaydı kalır)."""
    with QueueStore(queue_path) as store:
        store.create_batch(
            [{"scenario": _scenario("solo", 0)}],
            def_bundle=_bundle(),
            batch_id=batch_id,
            now=1.0,
            reuse=False,
        )
    conn = sqlite3.connect(str(queue_path))
    try:
        conn.execute("DELETE FROM jobs WHERE batch_id = ?", (batch_id,))
        conn.commit()
    finally:
        conn.close()


def _make_batch(
    store: QueueStore,
    batch_id: str,
    label: str,
    specs: list[tuple[str, float, list[str]]],
) -> None:
    """Küçük partiyi kurar ve tüm işlerini verilen özetlerle tamamlar."""
    rows = [
        {"scenario": _scenario(f"{batch_id}-{index:02d}", index), "probability": 0.25}
        for index in range(len(specs))
    ]
    store.create_batch(
        rows, def_bundle=_bundle(), batch_id=batch_id, label=label, now=1.0, reuse=False
    )
    claimed = store.claim(limit=len(specs), worker_id="w", lease_s=600.0, now=2.0)
    assert [job["batch_id"] for job in claimed] == [batch_id] * len(specs)
    for job, (outcome, max_g, reasons) in zip(claimed, specs, strict=True):
        summary = {
            "scenario_id": job["scenario_id"],
            "tier": 1,
            "outcome": outcome,
            "max_g": max_g,
            "failure_reasons": reasons,
            "tailstrike": False,
        }
        assert store.complete(job["id"], lease_token=job["lease_token"], summary=summary)


# ------------------------------------------------------------------ evaluation


def test_evaluation_sql_parity_with_legacy(panel: dict[str, Any]) -> None:
    """Karışık partide ``/evaluation`` yanıtı eski satır-tabanlı hesapla birebir aynı."""
    bid = _build_mixed(panel["queue"])
    status, ev = _http(panel["base"], f"/api/batches/{bid}/evaluation?rows_limit=1000")
    assert status == 200
    with QueueStore(panel["queue"]) as store:
        legacy = _legacy_evaluation(store, bid, rows_limit=1000, rows_offset=0)
        rows_page = store.list_jobs(batch_id=bid, limit=1000, offset=0, order="asc")
    assert set(ev) == set(legacy)
    _assert_same(ev, legacy)
    assert ev["rows"] == rows_page
    assert ev["max_g"] is not None and set(ev["max_g"]) == {"min", "mean", "max"}
    assert set(ev["weighted"]) == {
        "evaluated", "probability_mass", "full_success_rate", "partial_success_rate",
        "failure_rate", "avg_max_g", "unweighted_full_success_rate",
    }
    assert ev["counts"] == {
        "total": 16, "pending": 1, "running": 1, "done": 12, "failed": 1, "canceled": 1,
    }
    # W12.6: m06 (infra_failure=1) değerlendirme dışı: outcomes failure 6→5, evaluated 12→11.
    assert ev["outcomes"] == {"full_success": 3, "partial_success": 3, "failure": 5}
    assert ev["evaluated"] == 11 and ev["ready"] is True and ev["infra_failures"] == 1
    assert ev["top_failure_reasons"] == [
        {"reason": "crash", "count": 4},
        {"reason": "runway_exit", "count": 3},
        {"reason": "hard_landing", "count": 3},
        {"reason": "mission_target_missed", "count": 1},
    ]
    assert ev["metrics"] is not None and "error" not in ev["metrics"]
    assert ev["metrics"]["generation"] == 0
    assert ev["metrics"]["max_g_p99"] == pytest.approx(7.0)
    assert ev["weighted"]["probability_mass"] == pytest.approx(1.10)  # 1.20 - m06 0.10
    assert ev["weighted"]["unweighted_full_success_rate"] == pytest.approx(3 / 11)
    assert ev["max_g"]["min"] == pytest.approx(2.0)  # m06'nın 0.0'ı dışarıda
    assert ev["max_g"]["max"] == pytest.approx(7.0)
    assert ev["rows_total"] == 16 and ev["rows_offset"] == 0 and ev["rows_limit"] == 1000
    assert ev["rows_truncated"] is False
    assert ev["batch"]["batch_id"] == bid and "def_bundle" not in ev["batch"]
    # Eski referans satır-tabanlı hesap da aynı infra hariç paydayı taşır.
    assert legacy["weighted"]["evaluated"] == 11
    assert legacy["weighted"]["probability_mass"] == pytest.approx(1.10)


def test_evaluation_pagination_windows_and_truncation(panel: dict[str, Any]) -> None:
    """``rows`` SQL sayfası: 4'lük pencereler tüm işleri birleştirir; offset ≥ toplam boş."""
    bid = _build_mixed(panel["queue"])
    base = panel["base"]
    with QueueStore(panel["queue"]) as store:
        all_rows = store.list_jobs(batch_id=bid, limit=100, order="asc")
    all_ids = [row["id"] for row in all_rows]
    assert len(all_ids) == 16
    collected: list[dict[str, Any]] = []
    truncated: list[bool] = []
    for offset in (0, 4, 8, 12):
        status, page = _http(
            base, f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset={offset}"
        )
        assert status == 200
        assert page["rows_limit"] == 4 and page["rows_offset"] == offset
        assert page["rows_total"] == 16 and page["rows_total"] == page["counts"]["total"]
        truncated.append(page["rows_truncated"])
        collected.extend(page["rows"])
    assert [row["id"] for row in collected] == all_ids
    assert truncated == [True, True, True, False]
    assert collected == all_rows
    status, last = _http(base, f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset=12")
    assert status == 200 and [r["id"] for r in last["rows"]] == all_ids[12:]
    assert len(last["rows"]) == 4 and last["rows_truncated"] is False
    # Offset toplamın ötesinde → boş sayfa, kırpılma yok.
    status, beyond = _http(base, f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset=20")
    assert status == 200 and beyond["rows"] == [] and beyond["rows_truncated"] is False
    assert beyond["rows_total"] == 16 and beyond["rows_offset"] == 20
    # Agregatlar sayfadan bağımsız aynı kalır.
    status, full = _http(base, f"/api/batches/{bid}/evaluation?rows_limit=1000")
    assert status == 200
    _assert_same(beyond["metrics"], full["metrics"])
    _assert_same(beyond["weighted"], full["weighted"])
    for key in (
        "outcomes", "infra_failures", "top_failure_reasons", "max_g", "counts",
        "evaluated", "ready",
    ):
        assert beyond[key] == full[key], key
    # 400 doğrulamaları (mevcut davranış) + bilinmeyen parti 404.
    for query in ("rows_limit=0", "rows_limit=5001", "rows_offset=-1", "rows_limit=abc"):
        status, payload = _http(base, f"/api/batches/{bid}/evaluation?{query}")
        assert status == 400 and payload["error"], query
    status, payload = _http(base, "/api/batches/yok_boyle/evaluation?rows_limit=2")
    assert status == 404 and "bulunamadı" in payload["error"]


def test_evaluation_and_breakdown_do_not_load_all_rows(
    panel: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/evaluation`` yalnız istenen sayfayı ister; ``/breakdown`` hiç ``list_jobs`` çağırmaz."""
    bid = _build_mixed(panel["queue"])
    calls: list[dict[str, Any]] = []
    original = QueueStore.list_jobs

    def spy(self: QueueStore, **kwargs: Any) -> list[dict[str, Any]]:
        calls.append(dict(kwargs))
        return original(self, **kwargs)

    monkeypatch.setattr(QueueStore, "list_jobs", spy)
    base = panel["base"]
    calls.clear()
    status, ev = _http(base, f"/api/batches/{bid}/evaluation?rows_limit=3")
    assert status == 200 and len(ev["rows"]) == 3 and ev["rows_total"] == 16
    assert calls, "evaluation sayfa için list_jobs çağırmalı"
    for call in calls:
        assert call["batch_id"] == bid
        assert call["offset"] == 0
        assert 1 <= call["limit"] <= 3
        assert call["limit"] < 1000 and call["limit"] != 250_000
    # Breakdown: SQL kovaları; list_jobs hiç çağrılmaz.
    calls.clear()
    status, bd = _http(base, f"/api/batches/{bid}/breakdown")
    assert status == 200 and bd["batch_id"] == bid and len(bd["dimensions"]) == 5
    assert calls == []
    # Offset'li sayfa da limit/offset aynen SQL'e iletilir.
    calls.clear()
    status, page = _http(base, f"/api/batches/{bid}/evaluation?rows_limit=2&rows_offset=5")
    assert status == 200 and len(page["rows"]) == 2
    assert calls and all(call["limit"] == 2 and call["offset"] == 5 for call in calls)


def test_evaluation_large_batch_3000_jobs(panel: dict[str, Any]) -> None:
    """3000 işlik parti: SQL agregasyonuyla hızlı yanıt; son sayfa 2995..2999."""
    rows = [
        {
            "scenario": {
                "scenario_id": f"big-{index:05d}",
                "wind": {
                    "speed_kt": float(index % 50),
                    "direction_deg": float((index * 30) % 360),
                },
                "mass_kg": 12000.0 if index % 2 else 11000.0,
                "failure": {
                    "type": "none" if index % 3 else "engine",
                    "onset_phase": "cruise",
                },
            },
            "probability": 1.0 / 3000,
        }
        for index in range(3000)
    ]
    with QueueStore(panel["queue"]) as store:
        created = store.create_batch(
            rows, def_bundle=_bundle(), batch_id="BIG", label="buyuk", now=1.0, reuse=False
        )
        assert created["count"] == 3000
        claimed = store.claim(limit=60, worker_id="w-big", lease_s=600.0, now=2.0)
        assert len(claimed) == 60
        for index, job in enumerate(claimed):
            outcome = ("full_success", "partial_success", "failure")[index % 3]
            summary = {
                "scenario_id": job["scenario_id"],
                "tier": 1,
                "outcome": outcome,
                "max_g": 2.0 + (index % 5),
                "failure_reasons": ["crash"] if outcome == "failure" else [],
                "tailstrike": False,
            }
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=summary, now=3.0
            )
    base = panel["base"]
    started = time.perf_counter()
    status, ev = _http(base, "/api/batches/BIG/evaluation?rows_limit=5")
    elapsed = time.perf_counter() - started
    # SQL agregasyonuyla hızlı yanıt; eşik yüklü CI/CPU paylaşımında flake
    # olmayacak kadar geniş tutulur (doğruluk kontrolleri aşağıdadır).
    assert status == 200 and elapsed < 30.0
    assert ev["counts"] == {
        "total": 3000, "pending": 2940, "running": 0, "done": 60, "failed": 0, "canceled": 0,
    }
    assert ev["rows_total"] == 3000 and ev["evaluated"] == 60 and ev["ready"] is True
    assert ev["outcomes"] == {"full_success": 20, "partial_success": 20, "failure": 20}
    assert ev["top_failure_reasons"] == [{"reason": "crash", "count": 20}]
    assert ev["metrics"]["full_success_rate"] == pytest.approx(20 / 60)
    assert ev["rows_offset"] == 0 and ev["rows_limit"] == 5 and ev["rows_truncated"] is True
    assert [row["scenario_id"] for row in ev["rows"]] == [
        f"big-{index:05d}" for index in range(5)
    ]
    status, last = _http(base, "/api/batches/BIG/evaluation?rows_limit=5&rows_offset=2995")
    assert status == 200
    assert [row["scenario_id"] for row in last["rows"]] == [
        f"big-{index:05d}" for index in range(2995, 3000)
    ]
    assert last["rows_total"] == 3000 and last["rows_offset"] == 2995
    assert len(last["rows"]) == 5 and last["rows_truncated"] is False


def test_evaluation_empty_and_unknown_batch(panel: dict[str, Any]) -> None:
    """Bilinmeyen parti 404; işsiz parti sıfır sayaç/None metrik/boş sayfa döner."""
    _empty_batch(panel["queue"])
    base = panel["base"]
    status, ev = _http(base, "/api/batches/EMPTY/evaluation?rows_limit=5")
    assert status == 200
    assert set(ev) == {
        "schema", "batch", "counts", "evaluated", "ready", "metrics", "weighted",
        "infra_failures", "outcomes", "top_failure_reasons", "max_g", "rows",
        "rows_total", "rows_offset", "rows_limit", "rows_truncated",
    }
    assert ev["counts"] == {
        "total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "canceled": 0,
    }
    assert ev["outcomes"] == {"full_success": 0, "partial_success": 0, "failure": 0}
    assert ev["evaluated"] == 0 and ev["ready"] is False
    assert ev["metrics"] is None and ev["infra_failures"] == 0
    assert ev["top_failure_reasons"] == [] and ev["max_g"] is None
    _assert_same(
        ev["weighted"],
        {
            "evaluated": 0,
            "probability_mass": 0.0,
            "full_success_rate": None,
            "partial_success_rate": None,
            "failure_rate": None,
            "avg_max_g": None,
            "unweighted_full_success_rate": None,
        },
    )
    assert ev["rows"] == [] and ev["rows_total"] == 0 and ev["rows_truncated"] is False
    status, err = _http(base, "/api/batches/yok_boyle/evaluation")
    assert status == 404 and err["error"] == "parti bulunamadı: yok_boyle"


def test_top_failure_reasons_cap_twenty_and_tie_order(panel: dict[str, Any]) -> None:
    """``top_failure_reasons`` en çok 20 kayıt; eşitlikte ilk görülme (id ASC) sırası korunur."""
    specs: list[list[str]] = [
        ["ortak"] if index < 4 else [f"tek-{index:02d}"] for index in range(24)
    ]
    with QueueStore(panel["queue"]) as store:
        rows = [
            {"scenario": _scenario(f"tr-{index:02d}", index)} for index in range(len(specs))
        ]
        store.create_batch(
            rows, def_bundle=_bundle(), batch_id="TR", now=1.0, reuse=False
        )
        claimed = store.claim(limit=len(specs), worker_id="w", lease_s=600.0, now=2.0)
        for job, reasons in zip(claimed, specs, strict=True):
            summary = {
                "scenario_id": job["scenario_id"],
                "tier": 1,
                "outcome": "failure",
                "max_g": 5.0,
                "failure_reasons": reasons,
                "tailstrike": False,
            }
            assert store.complete(job["id"], lease_token=job["lease_token"], summary=summary)
    status, ev = _http(panel["base"], "/api/batches/TR/evaluation")
    assert status == 200
    reasons = ev["top_failure_reasons"]
    assert len(reasons) == 20
    assert reasons[0] == {"reason": "ortak", "count": 4}
    assert [item["reason"] for item in reasons[1:]] == [
        f"tek-{index:02d}" for index in range(4, 23)
    ]
    assert all(item["count"] == 1 for item in reasons[1:])
    assert "tek-23" not in {item["reason"] for item in reasons}
    with QueueStore(panel["queue"]) as store:
        legacy = _legacy_evaluation(store, "TR", rows_limit=500, rows_offset=0)
    assert ev["top_failure_reasons"] == legacy["top_failure_reasons"]


def test_evaluation_weighted_none_when_probability_mass_zero(panel: dict[str, Any]) -> None:
    """Tüm olasılıklar NULL/0 iken ağırlıklı alanlar None; ağırlıksız oran ve max_g korunur."""
    with QueueStore(panel["queue"]) as store:
        rows = [
            {"scenario": _scenario("w1", 0), "probability": None},
            {"scenario": _scenario("w2", 1), "probability": 0.0},
            {"scenario": _scenario("w3", 2), "probability": None},
        ]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="ZERO", now=1.0, reuse=False)
        claimed = store.claim(limit=3, worker_id="w", lease_s=600.0, now=2.0)
        for index, job in enumerate(claimed):
            outcome = ("full_success", "failure", "full_success")[index]
            summary = {
                "scenario_id": job["scenario_id"],
                "tier": 1,
                "outcome": outcome,
                "max_g": 2.0 + index,
                "failure_reasons": ["crash"] if outcome == "failure" else [],
                "tailstrike": False,
            }
            assert store.complete(job["id"], lease_token=job["lease_token"], summary=summary)
    status, ev = _http(panel["base"], "/api/batches/ZERO/evaluation")
    assert status == 200
    _assert_same(
        ev["weighted"],
        {
            "evaluated": 3,
            "probability_mass": 0.0,
            "full_success_rate": None,
            "partial_success_rate": None,
            "failure_rate": None,
            "avg_max_g": None,
            "unweighted_full_success_rate": 2 / 3,
        },
    )
    _assert_same(ev["max_g"], {"min": 2.0, "mean": 3.0, "max": 4.0})
    with QueueStore(panel["queue"]) as store:
        legacy = _legacy_evaluation(store, "ZERO", rows_limit=500, rows_offset=0)
    _assert_same(ev, legacy)


def test_evaluation_metrics_error_payload_on_invalid_summary_outcome(
    panel: dict[str, Any],
) -> None:
    """Bilinmeyen outcome'lu done özeti: ``metrics`` ``{"error": ...}``; diğer agregatlar sürer."""
    with QueueStore(panel["queue"]) as store:
        store.create_batch(
            [{"scenario": _scenario("bad-1", 0), "probability": 0.4}],
            def_bundle=_bundle(),
            batch_id="BAD",
            now=1.0,
            reuse=False,
        )
        claimed = store.claim(limit=1, worker_id="w", lease_s=600.0, now=2.0)
        summary = {
            "scenario_id": "bad-1",
            "tier": 1,
            "outcome": "full_success",
            "max_g": 2.0,
            "failure_reasons": [],
            "tailstrike": False,
        }
        assert store.complete(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"], summary=summary
        )
    # summary_json doğrudan bozulur: geçerli JSON nesnesi ama bilinmeyen outcome.
    conn = sqlite3.connect(str(panel["queue"]))
    try:
        conn.execute(
            "UPDATE jobs SET summary_json = ? WHERE batch_id = 'BAD'",
            (
                json.dumps(
                    {
                        "scenario_id": "bad-1",
                        "outcome": "bilinmeyen",
                        "max_g": 2.0,
                        "failure_reasons": [],
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    status, ev = _http(panel["base"], "/api/batches/BAD/evaluation")
    assert status == 200
    assert ev["evaluated"] == 1 and ev["ready"] is True
    assert isinstance(ev["metrics"], dict) and "error" in ev["metrics"]
    assert "bilinmeyen" in ev["metrics"]["error"]
    assert ev["outcomes"] == {"full_success": 1, "partial_success": 0, "failure": 0}
    assert ev["weighted"]["evaluated"] == 1
    assert ev["weighted"]["unweighted_full_success_rate"] == pytest.approx(0.0)
    assert ev["weighted"]["probability_mass"] == pytest.approx(0.4)
    with QueueStore(panel["queue"]) as store:
        legacy = _legacy_evaluation(store, "BAD", rows_limit=500, rows_offset=0)
    # Metrik hata gövdesi ve satır-tabanlı alanlar aynı (weighted dejenere: outcome
    # sütunu ile özet farklı; orada agregat hesabı geçerlidir).
    assert ev["metrics"] == legacy["metrics"]
    for key in ("counts", "outcomes", "evaluated", "ready", "top_failure_reasons", "max_g",
                "rows", "rows_total", "rows_truncated", "batch"):
        assert ev[key] == legacy[key], key


# ------------------------------------------------------------------ breakdown


def test_breakdown_sql_parity_with_legacy(panel: dict[str, Any]) -> None:
    """Karışık partide ``/breakdown`` eski ``breakdown(rows, scenarios, probabilities=...)`` ile aynı."""
    bid = _build_mixed(panel["queue"])
    status, bd = _http(panel["base"], f"/api/batches/{bid}/breakdown")
    assert status == 200 and bd["batch_id"] == bid
    with QueueStore(panel["queue"]) as store:
        rows = store.list_jobs(batch_id=bid, limit=100_000, order="asc")
        inputs = store.evaluation_inputs(bid)
    probabilities = {
        str(row["scenario_id"]): row["probability"]
        for row in rows
        if isinstance(row.get("probability"), (int, float))
        and not isinstance(row.get("probability"), bool)
    }
    legacy_dims = breakdown(rows, inputs["scenarios"], probabilities=probabilities)
    _assert_same(bd["dimensions"], legacy_dims)
    assert [d["dimension"] for d in bd["dimensions"]] == [name for name, _label in DIMENSIONS]
    assert [d["label"] for d in bd["dimensions"]] == [label for _name, label in DIMENSIONS]
    old_keys = {
        "key", "n", "evaluated", "full_success", "partial_success", "failure",
        "full_success_rate", "avg_max_g", "probability_sum", "weighted_full_success_rate",
    }
    raw_keys = {"max_g_sum", "max_g_count", "weighted_done_mass", "weighted_success"}
    for dim in bd["dimensions"]:
        assert set(dim) == {"dimension", "label", "buckets"}
        for bucket in dim["buckets"]:
            assert set(bucket) == old_keys
            assert not (set(bucket) & raw_keys)


def test_breakdown_edge_cases_empty_unknown_and_boundaries(panel: dict[str, Any]) -> None:
    """Breakdown: bilinmeyen parti 404; işsiz parti 5 boş boyut; kova sınır değerleri."""
    base = panel["base"]
    status, err = _http(base, "/api/batches/yok_boyle/breakdown")
    assert status == 404 and err["error"] == "parti bulunamadı: yok_boyle"
    _empty_batch(panel["queue"], "EMPTY")
    status, empty = _http(base, "/api/batches/EMPTY/breakdown")
    assert status == 200 and empty["batch_id"] == "EMPTY"
    dims = empty["dimensions"]
    assert [d["dimension"] for d in dims] == [name for name, _label in DIMENSIONS]
    assert [d["label"] for d in dims] == [label for _name, label in DIMENSIONS]
    assert all(set(d) == {"dimension", "label", "buckets"} for d in dims)
    assert all(d["buckets"] == [] for d in dims)
    # Sınır değerleri: hız 10 → 10–20, 40 → 40+; yön 45 → baş, 135 → kuyruk,
    # 270 → yan; kütle 12000 → ≤ MTOW, 12000.5 → > MTOW (aşırı yük).
    boundary_rows = [
        {
            "scenario": {
                "scenario_id": "bnd-1",
                "wind": {"speed_kt": 10.0, "direction_deg": 45.0},
                "mass_kg": 12000.0,
                "failure": {"type": "none", "onset_phase": "cruise"},
            }
        },
        {
            "scenario": {
                "scenario_id": "bnd-2",
                "wind": {"speed_kt": 40.0, "direction_deg": 135.0},
                "mass_kg": 12000.5,
                "failure": {"type": "engine", "onset_phase": "approach"},
            }
        },
        {
            "scenario": {
                "scenario_id": "bnd-3",
                "wind": {"speed_kt": 10.0, "direction_deg": 270.0},
                "mass_kg": 12000.0,
                "failure": {"type": "none", "onset_phase": "cruise"},
            }
        },
    ]
    with QueueStore(panel["queue"]) as store:
        store.create_batch(
            boundary_rows, def_bundle=_bundle(), batch_id="BND", now=1.0, reuse=False
        )
    status, bd = _http(base, "/api/batches/BND/breakdown")
    assert status == 200
    by = {dim["dimension"]: dim["buckets"] for dim in bd["dimensions"]}
    speed = by["wind_speed_kt"]
    assert [b["key"] for b in speed] == ["10–20", "40+"]
    assert [b["n"] for b in speed] == [2, 1]
    assert speed[0]["evaluated"] == 0 and speed[0]["full_success_rate"] is None
    assert speed[0]["avg_max_g"] is None and speed[0]["weighted_full_success_rate"] is None
    direction = {b["key"]: b["n"] for b in by["wind_direction_deg"]}
    assert direction == {
        "baş (0–45 veya 315–360)": 1,
        "yan (45–135 veya 225–315)": 1,
        "kuyruk (135–225)": 1,
    }
    assert [b["key"] for b in by["wind_direction_deg"]] == [
        "baş (0–45 veya 315–360)",
        "yan (45–135 veya 225–315)",
        "kuyruk (135–225)",
    ]
    mass = {b["key"]: b["n"] for b in by["mass_kg"]}
    assert mass == {"≤ MTOW": 2, "> MTOW (aşırı yük)": 1}
    assert [b["key"] for b in by["failure_type"]] == ["none", "engine"]
    assert [b["n"] for b in by["failure_type"]] == [2, 1]
    assert [b["key"] for b in by["failure_onset_phase"]] == ["cruise", "approach"]
    assert [b["n"] for b in by["failure_onset_phase"]] == [2, 1]


# ------------------------------------------------------------------ compare


def test_compare_matches_compare_evaluations_and_errors(
    panel: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/api/compare`` = ``compare_evaluations(ev_a, ev_b)``; tek satırlık sayfa; 400/404."""
    base = panel["base"]
    with QueueStore(panel["queue"]) as store:
        _make_batch(
            store,
            "CA",
            "A parti",
            [
                ("full_success", 2.5, []),
                ("full_success", 2.5, []),
                ("failure", 7.0, ["crash"]),
                ("failure", 7.0, ["crash"]),
            ],
        )
        _make_batch(store, "CB", "B parti", [("full_success", 2.0, [])] * 6)
    calls: list[dict[str, Any]] = []
    original = QueueStore.list_jobs

    def spy(self: QueueStore, **kwargs: Any) -> list[dict[str, Any]]:
        calls.append(dict(kwargs))
        return original(self, **kwargs)

    monkeypatch.setattr(QueueStore, "list_jobs", spy)
    calls.clear()
    status, cmp_res = _http(base, "/api/compare?a=CA&b=CB")
    assert status == 200 and set(cmp_res) == {"a", "b", "deltas"}
    # Compare yalnız gereken alanları kullanır: iki parti için 1 satırlık sayfa.
    assert len(calls) == 2
    assert {call["batch_id"] for call in calls} == {"CA", "CB"}
    assert all(call["limit"] == 1 and call["offset"] == 0 for call in calls)
    status_a, ev_a = _http(base, "/api/batches/CA/evaluation")
    status_b, ev_b = _http(base, "/api/batches/CB/evaluation")
    assert status_a == 200 and status_b == 200
    _assert_same(cmp_res, compare_evaluations(ev_a, ev_b))
    assert cmp_res["a"]["batch_id"] == "CA" and cmp_res["b"]["batch_id"] == "CB"
    assert cmp_res["a"]["label"] == "A parti" and cmp_res["b"]["label"] == "B parti"
    assert cmp_res["a"]["evaluated"] == 4 and cmp_res["b"]["evaluated"] == 6
    assert cmp_res["a"]["full_success_rate"] == pytest.approx(0.5)
    assert cmp_res["b"]["full_success_rate"] == pytest.approx(1.0)
    assert cmp_res["a"]["crash_rate"] == pytest.approx(0.5)
    assert cmp_res["a"]["max_g_p99"] == pytest.approx(7.0)
    assert cmp_res["a"]["avg_max_g"] == pytest.approx(4.75)
    assert cmp_res["b"]["avg_max_g"] == pytest.approx(2.0)
    assert cmp_res["deltas"]["evaluated"] == 2
    assert cmp_res["deltas"]["full_success_rate"] == pytest.approx(0.5)
    assert cmp_res["deltas"]["crash_rate"] == pytest.approx(-0.5)
    assert cmp_res["deltas"]["avg_max_g"] == pytest.approx(-2.75)
    for query in ("", "?a=CA", "?b=CB", "?a=&b="):
        status, err = _http(base, f"/api/compare{query}")
        assert status == 400 and err["error"] == "a ve b parti kimlikleri gerekli"
    status, err = _http(base, "/api/compare?a=CA&b=yok_boyle")
    assert status == 404 and "bulunamadı" in err["error"]
    status, err = _http(base, "/api/compare?a=yok_boyle&b=CB")
    assert status == 404 and "bulunamadı" in err["error"]
