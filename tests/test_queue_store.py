"""W6 — Kuyruk deposu (``engine.store``) testleri.

SQLite dosyası ``tmp_path`` altında; saat ``now=`` ile enjekte edilir (gerçek
bekleme yok). Kapsam: parti/iş ekleme, atomik claim + lease, tamamla/başarısız/
retry, süresi dolan lease kurtarma, iptal, yineleme (reuse) ve tanım özeti,
işçi kayıtları, istatistik ve şema sürümü denetimi.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import engine
from engine.store import (
    JOB_STATUSES,
    QUEUE_SCHEMA_VERSION,
    QueueStore,
    def_bundle_hash,
    normalize_def_bundle,
)
from scenarios.batch import generate_batch

_AXES = {
    "speeds_kt": [0.0, 10.0, 20.0, 30.0, 40.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}


def _bundle(gain: float = 0.4, *, twins: bool = True, speedup: float = 1.0) -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": gain}},
        "options": {"use_twin_commands": twins, "cruise_speedup": speedup},
    }


def _rows(count: int = 3, seed: int = 42, axes: dict[str, Any] | None = None) -> list[Any]:
    rows = generate_batch(axes or _AXES, seed=seed)
    return rows[:count]


def _summary(sid: str, outcome: str = "full_success", max_g: float = 3.0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": 1,
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": [] if outcome == "full_success" else ["crash"],
        "tailstrike": False,
    }


def _store(tmp_path: Path) -> QueueStore:
    return QueueStore(tmp_path / "queue.sqlite3")


# --------------------------------------------------------------- parti + claim


def test_create_batch_claim_two_engines_disjoint(tmp_path: Path) -> None:
    """İki ayrı bağlantı (iki engine) aynı işi alamaz; claim sırası öncelik + id."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        created = store.create_batch(_rows(5), def_bundle=_bundle(), label="ilk", seed=42, now=1000.0)
        assert created["count"] == 5 and created["pending"] == 5 and created["reused"] == 0
        assert created["batch_id"].startswith("b")
        assert store.get_meta("schema_version") == QUEUE_SCHEMA_VERSION
        batch = store.get_batch(created["batch_id"])
        assert batch is not None and batch["label"] == "ilk" and batch["def_hash"] == created["def_hash"]
        assert batch["options"] == {"use_twin_commands": True, "cruise_speedup": 1.0}

    with QueueStore(path) as engine_a, QueueStore(path) as engine_b:
        got_a = engine_a.claim(limit=2, worker_id="engine-a", lease_s=60.0, now=1000.0)
        got_b = engine_b.claim(limit=10, worker_id="engine-b", lease_s=60.0, now=1000.5)
        got_a2 = engine_a.claim(limit=10, worker_id="engine-a", lease_s=60.0, now=1001.0)
        assert len(got_a) == 2 and len(got_b) == 3 and got_a2 == []
        ids = {j["id"] for j in got_a} | {j["id"] for j in got_b}
        assert len(ids) == 5  # ayrık
        for job in got_a:
            assert job["attempts"] == 1 and job["lease_token"].startswith("engine-a:")
            assert job["scenario"]["scenario_id"] == job["scenario_id"]
            assert job["priority"] == 0 and job["max_attempts"] == 2
            assert job["def_hash"] == created["def_hash"]
        assert all(j["lease_token"].startswith("engine-b:") for j in got_b)
    with QueueStore(path) as store:
        stats = store.stats(now=1001.0)
        assert stats["counts"] == {"pending": 0, "running": 5, "done": 0, "failed": 0, "canceled": 0,
                                   "total": 5}
        assert stats["oldest_pending_age_s"] is None


def test_claim_priority_order_and_limit_guard(tmp_path: Path) -> None:
    """Yüksek öncelik önce sahiplenilir; limit<1 hata."""
    with _store(tmp_path) as store:
        batch = store.create_batch(_rows(2), def_bundle=_bundle(), priority=1, batch_id="dusuk", now=10.0)
        assert batch["batch_id"] == "dusuk"
        store.create_batch(_rows(2), def_bundle=_bundle(), priority=9, batch_id="yuksek", now=11.0)
        claimed = store.claim(limit=2, worker_id="w", lease_s=60.0, now=12.0)
        assert [j["batch_id"] for j in claimed] == ["yuksek", "yuksek"]
        rest = store.claim(limit=5, worker_id="w", lease_s=60.0, now=12.0)
        assert [j["batch_id"] for j in rest] == ["dusuk", "dusuk"]
        with pytest.raises(ValueError, match="limit"):
            store.claim(limit=0, worker_id="w")


def test_create_batch_validation(tmp_path: Path) -> None:
    """Boş parti, yinelenen kimlik, geçersiz tanım/deneme hakkı reddedilir."""
    with _store(tmp_path) as store:
        rows = _rows(2)
        with pytest.raises(ValueError, match="boş olamaz"):
            store.create_batch([], def_bundle=_bundle())
        with pytest.raises(ValueError, match="yinelenen"):
            store.create_batch([rows[0], rows[0]], def_bundle=_bundle())
        with pytest.raises(ValueError, match="max_attempts"):
            store.create_batch(rows, def_bundle=_bundle(), max_attempts=0)
        with pytest.raises(ValueError, match="aircraft_def"):
            store.create_batch(rows, def_bundle={"autopilot_def": {"a": 1}})
        with pytest.raises(TypeError, match="use_twin_commands"):
            store.create_batch(rows, def_bundle=_bundle(twins="evet"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="bilinmeyen seçenek"):
            store.create_batch(rows, def_bundle={**_bundle(), "options": {"x": 1}})
        with pytest.raises(ValueError, match="zaten var"):
            store.create_batch(rows, def_bundle=_bundle(), batch_id="sabit", now=5.0)
            store.create_batch(rows, def_bundle=_bundle(), batch_id="sabit", now=6.0)
        # Düz senaryo sözlüğü de kabul edilir (wrapper zorunlu değil).
        created = store.create_batch([rows[0].scenario], def_bundle=_bundle(), batch_id="duz", now=7.0)
        assert created["count"] == 1
        assert store.batch_rows("duz")[0]["scenario"] == rows[0].scenario


def test_def_bundle_hash_changes_with_gains_and_options() -> None:
    """Tanım özeti kazanç/seçenek değişince değişir; normalize varsayılanları doldurur."""
    base = normalize_def_bundle(_bundle())
    assert base["options"] == {"use_twin_commands": True, "cruise_speedup": 1.0}
    h0 = def_bundle_hash(_bundle())
    assert h0 == def_bundle_hash(_bundle())
    assert def_bundle_hash(_bundle(gain=0.5)) != h0
    assert def_bundle_hash(_bundle(twins=False)) != h0
    assert def_bundle_hash(_bundle(speedup=2.0)) != h0
    h_opts = def_bundle_hash({"aircraft_def": _bundle()["aircraft_def"],
                              "autopilot_def": _bundle()["autopilot_def"]})
    assert h_opts == h0  # options verilmezse varsayılanla aynı özet
    with pytest.raises(TypeError):
        normalize_def_bundle("x")  # type: ignore[arg-type]


# --------------------------------------------------------- tamamla / fail / retry


def test_complete_fail_retry_and_lease_expiry(tmp_path: Path) -> None:
    """Tamamla → done; fail → retry (pending) → ikinci deneme → failed; lease dolunca kurtarma."""
    with _store(tmp_path) as store:
        batch = store.create_batch(_rows(3), def_bundle=_bundle(), now=1000.0)
        bid = batch["batch_id"]
        claimed = store.claim(limit=3, worker_id="w1", lease_s=30.0, now=1000.0)
        j0, j1, j2 = claimed
        token = j0["lease_token"]

        # 1) complete: doğru token ile True, tekrar/yanlış token False.
        summary = _summary(j0["scenario_id"], "partial_success", 4.2)
        assert store.complete(j0["id"], lease_token=token, summary=summary, run_dir="runs/x",
                              wall_s=8.5, now=1005.0) is True
        assert store.complete(j0["id"], lease_token=token, summary=summary, now=1006.0) is False
        assert store.complete(j0["id"], lease_token="yanlis", summary=summary, now=1006.0) is False
        full = store.get_job(j0["id"])
        assert full is not None and full["status"] == "done" and full["outcome"] == "partial_success"
        assert full["max_g"] == pytest.approx(4.2) and full["summary"]["outcome"] == "partial_success"
        assert full["run_dir"] == "runs/x" and full["wall_s"] == pytest.approx(8.5)
        with pytest.raises(ValueError, match="outcome"):
            store.complete(j0["id"], lease_token=token, summary={"scenario_id": "x", "outcome": "???"})
        with pytest.raises(TypeError):
            store.complete(j0["id"], lease_token=token, summary="x")  # type: ignore[arg-type]

        # 2) fail → retry: 1. deneme tükendi mi? attempts=1 < 2 → pending (available_at 0 gecikme).
        assert store.fail(j1["id"], lease_token=token, error="boom", retry=True, now=1010.0) == "pending"
        assert store.fail(j1["id"], lease_token=token, error="boom", now=1010.0) is None  # artık running değil
        again = store.claim(limit=1, worker_id="w2", lease_s=30.0, now=1010.0)
        assert len(again) == 1 and again[0]["id"] == j1["id"] and again[0]["attempts"] == 2
        assert store.fail(j1["id"], lease_token=again[0]["lease_token"], error="yine boom",
                          retry=True, now=1015.0) == "failed"
        failed_job = store.get_job(j1["id"])
        assert failed_job is not None and failed_job["status"] == "failed" and failed_job["error"] == "yine boom"

        # 3) retry_job: failed → pending, sayaç sıfır; yalnız failed/canceled için True.
        assert store.retry_job(j1["id"], now=1020.0) is True
        assert store.retry_job(j1["id"], now=1020.0) is False
        assert store.retry_job(j0["id"], now=1020.0) is False
        retried = store.claim(limit=1, worker_id="w3", lease_s=30.0, now=1021.0)
        assert retried[0]["id"] == j1["id"] and retried[0]["attempts"] == 1
        # j1'i running bırak: lease 30 sn → 1051'de dolar; bu arada j2 de w1 token'ıyla running (1000+30=1030'da dolar).
        # 4) lease expiry: j2'nin lease'i 1030'da dolar, attempts=1 < 2 → claim(now=1031) onu kurtarıp yeniden sahiplenir.
        recovered = store.claim(limit=5, worker_id="w4", lease_s=30.0, now=1031.0)
        assert [j["id"] for j in recovered] == [j2["id"]]
        assert recovered[0]["attempts"] == 2 and recovered[0]["worker_id"] == "w4"
        # 5) j2'nin ikinci lease'i (1061) 2000'de dolmuş, attempts=2 >= max_attempts=2 → failed.
        #    j1 (w3, lease 1021+30=1051) ise attempts=1 < 2 olduğundan kurtarılıp yeniden sahiplenilir.
        reclaimed = store.claim(limit=5, worker_id="w5", lease_s=30.0, now=2000.0)
        assert [j["id"] for j in reclaimed] == [j1["id"]] and reclaimed[0]["attempts"] == 2
        # j1'in ikinci lease'i de dolar (2030) → deneme hakkı bitti → failed; kuyruk boş.
        assert store.claim(limit=5, worker_id="w6", lease_s=30.0, now=3000.0) == []
        st = store.stats(now=3000.0)
        assert st["counts"]["done"] == 1 and st["counts"]["failed"] == 2 and st["counts"]["running"] == 0
        j1_final = store.get_job(j1["id"])
        j2_final = store.get_job(j2["id"])
        assert j1_final is not None and j1_final["status"] == "failed"
        assert "lease süresi doldu" in (j1_final["error"] or "")
        assert j2_final is not None and j2_final["status"] == "failed" and j2_final["outcome"] is None
        assert bid and JOB_STATUSES[0] == "pending"


def test_renew_lease_extends_expiry(tmp_path: Path) -> None:
    """renew_lease yalnız doğru token'lı running işlerin süresini uzatır."""
    with _store(tmp_path) as store:
        store.create_batch(_rows(2), def_bundle=_bundle(), now=100.0)
        jobs = store.claim(limit=2, worker_id="w", lease_s=10.0, now=100.0)
        token = jobs[0]["lease_token"]
        assert store.renew_lease([jobs[0]["id"]], lease_token=token, lease_s=60.0, now=105.0) == 1
        assert store.renew_lease([jobs[0]["id"]], lease_token="yanlis", lease_s=60.0, now=105.0) == 0
        # 112'de: jobs[1]'in lease'i (110) doldu → kurtarılır; jobs[0] (165) hâlâ running.
        claimed = store.claim(limit=5, worker_id="w2", lease_s=30.0, now=112.0)
        assert [j["id"] for j in claimed] == [jobs[1]["id"]]
        assert store.list_jobs(status="running", order="asc")[0]["id"] == jobs[0]["id"]


# --------------------------------------------------------- iptal / silme / reuse


def test_cancel_retry_failed_and_delete_batch(tmp_path: Path) -> None:
    """İptal yalnız pending; toplu iptal/retry; çalışan iş varken parti silinemez."""
    with _store(tmp_path) as store:
        bid = store.create_batch(_rows(4), def_bundle=_bundle(), now=500.0)["batch_id"]
        jobs = store.claim(limit=1, worker_id="w", lease_s=60.0, now=500.0)
        running_id = jobs[0]["id"]
        pending = store.list_jobs(batch_id=bid, status="pending", order="asc")
        assert len(pending) == 3
        assert store.cancel_job(pending[0]["id"], now=501.0) is True
        assert store.cancel_job(pending[0]["id"], now=501.0) is False
        assert store.cancel_job(running_id, now=501.0) is False  # running iptal edilmez
        assert store.cancel_batch(bid, now=502.0) == 2
        st = store.stats(now=502.0)
        assert st["counts"]["canceled"] == 3 and st["counts"]["running"] == 1
        # Hatalıları/iptalleri yeniden kuyruğa al (parti kapsamı).
        assert store.retry_failed(batch_id=bid, now=503.0) == 3
        assert store.retry_failed(batch_id=bid, now=503.0) == 0
        with pytest.raises(ValueError, match="çalışan iş"):
            store.delete_batch(bid)
        # Çalışan işi tamamla → silme serbest (bekleyen işler de silinir).
        assert store.complete(running_id, lease_token=jobs[0]["lease_token"],
                              summary=_summary(jobs[0]["scenario_id"]), now=504.0) is True
        deleted = store.delete_batch(bid)
        assert deleted == 4
        assert store.get_batch(bid) is None
        assert store.list_jobs(batch_id=bid) == []
        with pytest.raises(KeyError):
            store.delete_batch("olmayan")


def test_reuse_copies_done_results_for_same_scenario_and_def(tmp_path: Path) -> None:
    """Aynı fiziksel senaryo + aynı tanım → done/reused kopya; farklı tanım → pending."""
    with _store(tmp_path) as store:
        rows = _rows(3)
        first = store.create_batch(rows, def_bundle=_bundle(), batch_id="A", now=10.0)
        jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=10.0)
        for i, job in enumerate(jobs):
            store.complete(job["id"], lease_token=job["lease_token"],
                           summary=_summary(job["scenario_id"], "full_success" if i else "failure", 2.0 + i),
                           run_dir="runs/A", wall_s=4.0, now=20.0 + i)
        # B: aynı senaryolar (ters sıra, farklı etiket/kimlik değil) → hepsi reuse.
        reversed_rows = [rows[2], rows[1], rows[0]]
        b = store.create_batch(reversed_rows, def_bundle=_bundle(), batch_id="B", reuse=True, now=30.0)
        assert b["pending"] == 0 and b["reused"] == 3
        assert store.get_batch("B")["def_hash"] == first["def_hash"]
        jobs_b = store.list_jobs(batch_id="B", order="asc")
        assert [j["status"] for j in jobs_b] == ["done"] * 3
        assert all(j["reused"] for j in jobs_b)
        assert [j["outcome"] for j in jobs_b] == ["full_success", "full_success", "failure"]
        full_b = store.get_job(jobs_b[0]["id"])
        assert full_b is not None and full_b["summary"]["outcome"] == "full_success"
        assert full_b["max_g"] == pytest.approx(4.0) and full_b["wall_s"] == pytest.approx(4.0)
        assert store.claim(limit=10, worker_id="w", lease_s=60.0, now=31.0) == []  # koşulacak iş yok
        # reuse=False → pending.
        c = store.create_batch(rows, def_bundle=_bundle(), batch_id="C", reuse=False, now=32.0)
        assert c["pending"] == 3 and c["reused"] == 0
        # Farklı tanım (kazanç değişti) → reuse yok.
        d = store.create_batch(rows, def_bundle=_bundle(gain=0.9), batch_id="D", now=33.0)
        assert d["pending"] == 3 and d["reused"] == 0 and d["def_hash"] != first["def_hash"]
        # stats reused sayısı
        st = store.stats(now=40.0)
        assert st["reused"] == 3 and st["counts"]["done"] == 6


# --------------------------------------------------------- işçi kaydı + istatistik


def test_worker_registry_heartbeat_and_stats(tmp_path: Path) -> None:
    """İşçi kaydı/kalp atışı/alive; istatistik oranları, ortalama G, hız, bekleyen yaşı."""
    with _store(tmp_path) as store:
        store.register_worker("w1", pid=123, host="h", info={"workers": 1}, now=100.0)
        store.heartbeat_worker("w1", status="running", current_job="A:1", chunks_done=1, jobs_done=2,
                               jobs_failed=1, now=110.0)
        store.register_worker("w2", pid=456, host="h", now=100.0)
        store.stop_worker("w2", now=105.0)
        workers = {w["worker_id"]: w for w in store.list_workers(now=120.0, stale_s=30.0)}
        assert workers["w1"]["alive"] is True and workers["w1"]["status"] == "running"
        assert workers["w1"]["heartbeat_age_s"] == pytest.approx(10.0)
        assert workers["w1"]["chunks_done"] == 1 and workers["w1"]["jobs_done"] == 2
        assert workers["w2"]["alive"] is False and workers["w2"]["status"] == "stopped"
        assert store.list_workers(now=200.0, stale_s=30.0)[0]["alive"] is False  # kalp atışı eski

        store.create_batch(_rows(4), def_bundle=_bundle(), now=100.0)
        jobs = store.claim(limit=2, worker_id="w1", lease_s=600.0, now=100.0)
        assert store.complete(jobs[0]["id"], lease_token=jobs[0]["lease_token"],
                              summary=_summary(jobs[0]["scenario_id"], "full_success", 3.0),
                              wall_s=2.0, now=130.0) is True
        assert store.complete(jobs[1]["id"], lease_token=jobs[1]["lease_token"],
                              summary=_summary(jobs[1]["scenario_id"], "failure", 5.0),
                              wall_s=4.0, now=140.0) is True
        st = store.stats(now=150.0)
        assert st["counts"] == {"pending": 2, "running": 0, "done": 2, "failed": 0, "canceled": 0,
                                "total": 4}
        assert st["outcomes"] == {"full_success": 1, "partial_success": 0, "failure": 1}
        assert st["full_success_rate"] == pytest.approx(0.5) and st["failure_rate"] == pytest.approx(0.5)
        assert st["avg_max_g"] == pytest.approx(4.0) and st["avg_wall_s"] == pytest.approx(3.0)
        assert st["done_last_60s"] == 2 and st["throughput_per_min"] == pytest.approx(2.0)
        assert st["oldest_pending_age_s"] == pytest.approx(50.0)  # created_at=100, now=150
        assert st["workers_alive"] == 0  # w1 kalp atışı 110 → 150'de 40 sn > 30 sn (bayat)
        store.heartbeat_worker("w1", status="idle", chunks_done=1, jobs_done=2, jobs_failed=1, now=145.0)
        assert store.stats(now=150.0)["workers_alive"] == 1


def test_list_jobs_filters_search_and_order(tmp_path: Path) -> None:
    """list_jobs: parti/durum/outcome/sıralama/arama/limit-offset filtreleri."""
    with _store(tmp_path) as store:
        axes = {**_AXES, "failure_types": ["none", "engine"], "speeds_kt": [10.0, 20.0]}
        rows = generate_batch(axes, seed=3)  # 2 hız × (none + engine) = 4
        a = store.create_batch(rows, def_bundle=_bundle(), batch_id="A", label="alpha", now=10.0)["batch_id"]
        b = store.create_batch(_rows(2, seed=9), def_bundle=_bundle(), batch_id="B", label="beta", now=11.0)["batch_id"]
        assert a == "A" and b == "B"
        jobs = store.claim(limit=10, worker_id="w", lease_s=600.0, now=12.0)
        engine_jobs = [j for j in jobs if j["scenario"]["failure"]["type"] == "engine"]
        assert len(engine_jobs) == 2
        for job in engine_jobs:
            store.complete(job["id"], lease_token=job["lease_token"],
                           summary=_summary(job["scenario_id"], "failure", 6.0), now=13.0)
        assert len(store.list_jobs(batch_id="A")) == 4
        assert len(store.list_jobs(batch_id="B")) == 2
        assert len(store.list_jobs(status="done")) == 2
        assert len(store.list_jobs(outcome="failure", batch_id="A")) == 2
        found = store.list_jobs(batch_id="A", search="engine")
        assert len(found) == 2 and all("engine" in j["label"] for j in found)
        assert [j["id"] for j in store.list_jobs(batch_id="A", order="asc")] == sorted(
            j["id"] for j in store.list_jobs(batch_id="A")
        )
        page = store.list_jobs(batch_id="A", limit=1, offset=1, order="asc")
        assert len(page) == 1 and page[0]["scenario_brief"]["profile"] == "full_mission"
        with pytest.raises(ValueError, match="durum"):
            store.list_jobs(status="bilinmeyen")


def test_schema_version_mismatch_is_rejected(tmp_path: Path) -> None:
    """Farklı şema sürümüyle yazılmış kuyruk dosyası açık hatayla reddedilir."""
    path = tmp_path / "eski.sqlite3"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/0')")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="şeması uyumsuz"):
        QueueStore(path)


# --------------------------------------------- W6.1: kooperatif iptal / altyapı / migration


def _raw_job(path: Path, job_id: int) -> dict[str, Any]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row is not None else {}
    finally:
        conn.close()


def test_request_cancel_pending_running_done_missing(tmp_path: Path) -> None:
    """request_cancel: pending → canceled; running → cancel_requested; done/failed/yok → None."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        store.create_batch(_rows(4), def_bundle=_bundle(), batch_id="C", now=100.0)
        running0, running1 = store.claim(limit=2, worker_id="w1", lease_s=60.0, now=100.0)
        pending = store.list_jobs(batch_id="C", status="pending", order="asc")
        p0, p1 = pending[0], pending[1]

        # pending → doğrudan canceled
        assert store.request_cancel(p0["id"], now=101.0) == "canceled"
        p0_job = store.get_job(p0["id"])
        assert p0_job is not None and p0_job["status"] == "canceled"
        assert p0_job["finished_at"] == pytest.approx(101.0)
        assert p0_job["updated_at"] == pytest.approx(101.0)
        assert p0_job["cancel_requested"] is False
        assert store.request_cancel(p0["id"], now=102.0) is None  # zaten canceled

        # running → yalnız işaret; durum running kalır
        assert store.request_cancel(running0["id"], now=103.0) == "cancel_requested"
        assert store.is_cancel_requested(running0["id"]) is True
        assert store.is_cancel_requested(running1["id"]) is False
        assert store.is_cancel_requested(99999) is False
        r0_job = store.get_job(running0["id"])
        assert r0_job is not None and r0_job["status"] == "running"
        assert r0_job["cancel_requested"] is True
        assert r0_job["updated_at"] == pytest.approx(103.0)
        assert store.request_cancel(running0["id"], now=104.0) == "cancel_requested"

        # olmayan iş
        assert store.request_cancel(99999, now=105.0) is None

        # done iş → None
        assert store.complete(running1["id"], lease_token=running1["lease_token"],
                              summary=_summary(running1["scenario_id"]), now=110.0) is True
        assert store.request_cancel(running1["id"], now=111.0) is None

        # failed iş → None (kalan pending p1'yi w2 sahiplenir, retry'sız fail edilir)
        w2 = store.claim(limit=5, worker_id="w2", lease_s=60.0, now=112.0)
        assert [j["id"] for j in w2] == [p1["id"]]
        assert store.fail(p1["id"], lease_token=w2[0]["lease_token"], error="boom", retry=False,
                          now=113.0) == "failed"
        assert store.request_cancel(p1["id"], now=114.0) is None


def test_cancel_running_requires_running_and_token(tmp_path: Path) -> None:
    """cancel_running yalnız running + doğru token ile iptal eder; lease/flag temizlenir."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        store.create_batch(_rows(3), def_bundle=_bundle(), batch_id="R", now=100.0)
        j0, j1 = store.claim(limit=2, worker_id="w1", lease_s=60.0, now=100.0)
        assert store.request_cancel(j0["id"], now=101.0) == "cancel_requested"
        # yanlış token → False, iş dokunulmaz
        assert store.cancel_running(j0["id"], lease_token="yanlis", now=102.0) is False
        r_job = store.get_job(j0["id"])
        assert r_job is not None and r_job["status"] == "running"
        assert store.is_cancel_requested(j0["id"]) is True
        # doğru token → canceled; lease alanları NULL, cancel_requested=0
        assert store.cancel_running(j0["id"], lease_token=j0["lease_token"], now=103.0) is True
        done = store.get_job(j0["id"])
        assert done is not None and done["status"] == "canceled"
        assert done["finished_at"] == pytest.approx(103.0)
        assert done["updated_at"] == pytest.approx(103.0)
        assert done["error"] == "kullanıcı isteğiyle iptal edildi"
        assert done["cancel_requested"] is False
        assert done["outcome"] is None and done["summary"] is None
        raw = _raw_job(path, j0["id"])
        assert raw["lease_token"] is None and raw["lease_expires_at"] is None
        assert raw["cancel_requested"] == 0
        # ikinci çağrı / pending iş / olmayan iş → False
        assert store.cancel_running(j0["id"], lease_token=j0["lease_token"], now=104.0) is False
        pending = store.list_jobs(batch_id="R", status="pending")[0]
        assert store.cancel_running(pending["id"], lease_token=j1["lease_token"],
                                    now=104.0) is False
        assert store.cancel_running(99999, lease_token="x", now=104.0) is False
        # özel gerekçe
        assert store.cancel_running(j1["id"], lease_token=j1["lease_token"], now=105.0,
                                    reason="özel gerekçe") is True
        j1_done = store.get_job(j1["id"])
        assert j1_done is not None and j1_done["status"] == "canceled"
        assert j1_done["error"] == "özel gerekçe"
        # iptal edilen işler yeniden claim edilmez; yalnız kalan bekleyen iş alınır
        remaining = store.claim(limit=5, worker_id="w2", lease_s=30.0, now=106.0)
        assert [j["id"] for j in remaining] == [pending["id"]]


def test_fail_retry_clears_cancel_requested_and_expired_reclaim_cancels(tmp_path: Path) -> None:
    """H04: fail(retry=True) cancel_requested=0 yapar (claim alır); lease dolan iptal işi canceled."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        store.create_batch(_rows(2), def_bundle=_bundle(), batch_id="K", now=100.0)
        j0, j1 = store.claim(limit=2, worker_id="w1", lease_s=10.0, now=100.0)
        assert store.request_cancel(j0["id"], now=101.0) == "cancel_requested"
        # H04: fail(retry=True) pending'e döndürür ve cancel_requested=0 yapar → claim alabilir
        assert store.fail(j0["id"], lease_token=j0["lease_token"], error="geçici", retry=True,
                          now=102.0) == "pending"
        j0_after_fail = store.get_job(j0["id"])
        assert j0_after_fail is not None and j0_after_fail["status"] == "pending"
        assert j0_after_fail["cancel_requested"] is False
        retaken = store.claim(limit=5, worker_id="w2", lease_s=30.0, now=103.0)
        assert [j["id"] for j in retaken] == [j0["id"]]
        assert retaken[0]["attempts"] == 2 and retaken[0]["worker_id"] == "w2"
        # j1 running (w1 lease 110'da dolar); iptal iste + lease dolsun → canceled
        assert store.request_cancel(j1["id"], now=104.0) == "cancel_requested"
        assert store.claim(limit=5, worker_id="w3", lease_s=30.0, now=111.0) == []
        j1_after = store.get_job(j1["id"])
        assert j1_after is not None and j1_after["status"] == "canceled"
        assert j1_after["error"] == "kullanıcı isteğiyle iptal edildi (lease doldu)"
        assert j1_after["finished_at"] == pytest.approx(111.0)
        assert j1_after["cancel_requested"] is False
        raw1 = _raw_job(path, j1["id"])
        assert raw1["lease_token"] is None and raw1["lease_expires_at"] is None
        assert raw1["worker_id"] is None  # iptal edilen işte worker_id NULL
        # j1 retry_job ile yeniden kuyruğa alınabilir
        assert store.retry_job(j1["id"], now=120.0) is True
        claimed = store.claim(limit=5, worker_id="w4", lease_s=30.0, now=121.0)
        assert [j["id"] for j in claimed] == [j1["id"]]


def test_retry_clears_cancel_requested_and_infra_failure(tmp_path: Path) -> None:
    """retry_job ve retry_failed cancel_requested/infra_failure bayraklarını sıfırlar."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        bid = store.create_batch(_rows(3), def_bundle=_bundle(), batch_id="F",
                                 now=100.0)["batch_id"]
        j0, j1, j2 = store.claim(limit=3, worker_id="w", lease_s=60.0, now=100.0)
        assert store.fail(j0["id"], lease_token=j0["lease_token"], error="x", retry=False,
                          now=101.0) == "failed"
        assert store.fail(j1["id"], lease_token=j1["lease_token"], error="y", retry=False,
                          now=102.0) == "failed"
        assert store.cancel_running(j2["id"], lease_token=j2["lease_token"], now=103.0) is True
        with sqlite3.connect(str(path)) as raw:
            raw.execute("UPDATE jobs SET cancel_requested = 1, infra_failure = 1")
            raw.commit()
        assert store.retry_job(j0["id"], now=110.0) is True
        j0_after = store.get_job(j0["id"])
        assert j0_after is not None and j0_after["status"] == "pending"
        assert j0_after["cancel_requested"] is False and j0_after["infra_failure"] is False
        assert store.retry_failed(batch_id=bid, now=111.0) == 2
        for jid in (j1["id"], j2["id"]):
            job = store.get_job(jid)
            assert job is not None and job["status"] == "pending"
            assert job["cancel_requested"] is False and job["infra_failure"] is False
        claimed = store.claim(limit=5, worker_id="w2", lease_s=30.0, now=112.0)
        assert sorted(j["id"] for j in claimed) == sorted([j0["id"], j1["id"], j2["id"]])


def test_complete_infra_failure_marks_job_and_stats(tmp_path: Path) -> None:
    """complete(infra_failure=True): done + infra_failure + hata metni; özet korunur."""
    with _store(tmp_path) as store:
        store.create_batch(_rows(3), def_bundle=_bundle(), batch_id="I", now=100.0)
        j0, j1, j2 = store.claim(limit=3, worker_id="w1", lease_s=60.0, now=100.0)
        assert store.stats(now=100.0)["infra_failures"] == 0
        infra_summary = {
            "scenario_id": j0["scenario_id"],
            "tier": 1,
            "outcome": "failure",
            "max_g": 0.0,
            "failure_reasons": [],
            "tailstrike": False,
        }
        assert store.complete(j0["id"], lease_token=j0["lease_token"], summary=infra_summary,
                              run_dir="runs/I", wall_s=1.0, now=110.0,
                              infra_failure=True) is True
        full = store.get_job(j0["id"])
        assert full is not None and full["status"] == "done" and full["outcome"] == "failure"
        assert full["infra_failure"] is True and full["cancel_requested"] is False
        assert full["error"] == "altyapı hatası (watchdog/istisna düşmesi?)"
        assert full["summary"] == infra_summary  # özet değiştirilmez
        assert full["failure_reasons"] == [] and full["max_g"] == pytest.approx(0.0)
        assert store.complete(j1["id"], lease_token=j1["lease_token"],
                              summary=_summary(j1["scenario_id"], "full_success", 3.0),
                              now=111.0) is True
        assert store.complete(j2["id"], lease_token=j2["lease_token"],
                              summary=_summary(j2["scenario_id"], "failure", 5.0),
                              now=112.0) is True
        j1_full = store.get_job(j1["id"])
        j2_full = store.get_job(j2["id"])
        assert j1_full is not None and j1_full["infra_failure"] is False
        assert j1_full["error"] is None
        assert j2_full is not None and j2_full["infra_failure"] is False
        assert j2_full["error"] is None
        briefs = store.list_jobs(batch_id="I", order="asc")
        assert [b["infra_failure"] for b in briefs] == [True, False, False]
        assert all(b["cancel_requested"] is False for b in briefs)
        st = store.stats(now=120.0)
        assert st["infra_failures"] == 1
        assert st["counts"]["done"] == 3 and st["outcomes"]["failure"] == 2
        assert st["schema_version"] == "w6_queue/3"


def test_touch_worker_updates_heartbeat_only(tmp_path: Path) -> None:
    """touch_worker yalnız heartbeat_at/status/current_job günceller; sayaçlar korunur."""
    with _store(tmp_path) as store:
        store.register_worker("w1", pid=1, host="h", now=100.0)
        store.heartbeat_worker("w1", status="running", current_job="A:1", chunks_done=3,
                               jobs_done=7, jobs_failed=2, now=110.0)
        store.touch_worker("w1", status="running", current_job="B:4 iş", now=140.0)
        worker = store.list_workers(now=145.0, stale_s=30.0)[0]
        assert worker["heartbeat_at"] == pytest.approx(140.0)
        assert worker["heartbeat_age_s"] == pytest.approx(5.0)
        assert worker["alive"] is True and worker["status"] == "running"
        assert worker["current_job"] == "B:4 iş"
        assert worker["chunks_done"] == 3 and worker["jobs_done"] == 7
        assert worker["jobs_failed"] == 2
        # varsayılanlar: status="running", current_job=None
        store.touch_worker("w1", now=150.0)
        worker2 = store.list_workers(now=150.0)[0]
        assert worker2["heartbeat_at"] == pytest.approx(150.0)
        assert worker2["status"] == "running" and worker2["current_job"] is None
        assert worker2["chunks_done"] == 3 and worker2["jobs_done"] == 7
        assert worker2["jobs_failed"] == 2
        # olmayan işçi sessizce yok sayılır
        store.touch_worker("yok", now=160.0)
        assert len(store.list_workers(now=160.0)) == 1


_V1_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE batches (
    batch_id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'generated',
    created_at REAL NOT NULL,
    seed INTEGER,
    mode TEXT,
    axes_json TEXT,
    scenario_count INTEGER NOT NULL,
    def_hash TEXT NOT NULL,
    def_json TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    scenario_id TEXT NOT NULL,
    scenario_hash TEXT NOT NULL,
    def_hash TEXT NOT NULL,
    scenario_json TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    probability REAL,
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'done', 'failed', 'canceled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 2,
    lease_token TEXT,
    lease_expires_at REAL,
    worker_id TEXT,
    available_at REAL NOT NULL DEFAULT 0,
    error TEXT,
    reused INTEGER NOT NULL DEFAULT 0,
    outcome TEXT,
    max_g REAL,
    failure_reasons_json TEXT,
    summary_json TEXT,
    wall_s REAL,
    run_dir TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_jobs_claim ON jobs(status, priority DESC, id);
CREATE INDEX idx_jobs_batch ON jobs(batch_id, id);
CREATE INDEX idx_jobs_dedupe ON jobs(scenario_hash, def_hash, status);
CREATE TABLE workers (
    worker_id TEXT PRIMARY KEY,
    pid INTEGER,
    host TEXT,
    started_at REAL,
    heartbeat_at REAL,
    status TEXT NOT NULL DEFAULT 'idle',
    current_job TEXT,
    chunks_done INTEGER NOT NULL DEFAULT 0,
    jobs_done INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0,
    info TEXT
);
"""


def _make_v1_db(path: Path) -> None:
    """Elle eski (``w6_queue/1``) şemayla kuyruk dosyası + örnek satırlar oluşturur."""
    scenario = {"scenario_id": "eski-1", "wind": {"speed_kt": 5.0, "direction_deg": 0.0},
                "failure": {"type": "none"}}
    summary = {"scenario_id": "eski-1", "tier": 1, "outcome": "full_success", "max_g": 3.0,
               "failure_reasons": [], "tailstrike": False}
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_V1_SCHEMA)
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/1')")
        conn.execute("INSERT INTO meta VALUES ('created_at', '100.0')")
        conn.execute(
            "INSERT INTO batches(batch_id, label, source, created_at, scenario_count, def_hash, "
            "def_json, options_json, meta_json) VALUES ('B1', 'eski parti', 'generated', 100.0, 2, "
            "'dh', '{}', '{}', '{}')"
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, outcome, max_g, failure_reasons_json, summary_json, "
            "wall_s, run_dir, reused, created_at, started_at, finished_at, updated_at) VALUES "
            "('B1', 'eski-1', 'sh1', 'dh', ?, 'done', 1, 2, 'full_success', 3.0, '[]', ?, 4.0, "
            "'runs/B1', 0, 100.0, 101.0, 104.0, 104.0)",
            (json.dumps(scenario), json.dumps(summary)),
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, created_at, updated_at) VALUES "
            "('B1', 'eski-2', 'sh2', 'dh', ?, 'pending', 0, 2, 100.0, 100.0)",
            (json.dumps({**scenario, "scenario_id": "eski-2"}),),
        )
        conn.execute(
            "INSERT INTO workers(worker_id, pid, host, started_at, heartbeat_at, status, info) "
            "VALUES ('eski-w', 1, 'h', 100.0, 110.0, 'stopped', '{}')"
        )
        conn.commit()
    finally:
        conn.close()


def _table_columns(path: Path, table: str) -> dict[str, tuple[Any, ...]]:
    conn = sqlite3.connect(str(path))
    try:
        return {row[1]: tuple(row) for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def test_migrate_v1_schema_to_v3(tmp_path: Path) -> None:
    """w6_queue/1 dosyası açılışta otomatik w6_queue/3'e yükseltilir; eski satırlar okunur."""
    path = tmp_path / "v1.sqlite3"
    _make_v1_db(path)
    assert engine.QUEUE_SCHEMA_VERSION == QUEUE_SCHEMA_VERSION == "w6_queue/3"
    with QueueStore(path) as store:
        assert store.get_meta("schema_version") == "w6_queue/3"
        cols = _table_columns(path, "jobs")
        for name in ("cancel_requested", "infra_failure"):
            assert name in cols
            assert cols[name][2] == "INTEGER" and cols[name][3] == 1 and cols[name][4] == "0"
        audit_cols = _table_columns(path, "audit")
        assert list(audit_cols) == ["id", "at", "actor", "action", "target", "detail"]
        # Eski satırlar default 0 bayraklarla okunur.
        old_done = store.get_job(1)
        assert old_done is not None and old_done["status"] == "done"
        assert old_done["outcome"] == "full_success" and old_done["max_g"] == pytest.approx(3.0)
        assert old_done["summary"]["outcome"] == "full_success"
        assert old_done["cancel_requested"] is False and old_done["infra_failure"] is False
        jobs = store.list_jobs(batch_id="B1", order="asc")
        assert [j["id"] for j in jobs] == [1, 2]
        assert all(j["cancel_requested"] is False and j["infra_failure"] is False for j in jobs)
        st = store.stats(now=120.0)
        assert st["schema_version"] == "w6_queue/3"
        assert st["counts"]["done"] == 1 and st["counts"]["pending"] == 1
        assert st["infra_failures"] == 0
        # Yeni kolonlar/metotlar migrate edilmiş dosyada çalışır.
        claimed = store.claim(limit=5, worker_id="w", lease_s=60.0, now=120.0)
        assert [j["id"] for j in claimed] == [2]
        assert store.request_cancel(2, now=121.0) == "cancel_requested"
        assert store.is_cancel_requested(2) is True
        assert store.cancel_running(2, lease_token=claimed[0]["lease_token"], now=122.0) is True
        assert store.get_job(2)["status"] == "canceled"
        audit_id = store.add_audit("migrasyon", "deneme", target="B1", detail="v1→v3", now=123.0)
        assert audit_id >= 1
        assert store.list_audit()[0]["action"] == "deneme"
        assert store.count_jobs(batch_id="B1") == 2
    # Yeniden açılış idempotent (artık w6_queue/3).
    with QueueStore(path) as store:
        assert store.get_meta("schema_version") == "w6_queue/3"
        assert store.get_job(1)["cancel_requested"] is False
        assert store.get_job(2)["status"] == "canceled"
        assert [a["action"] for a in store.list_audit()] == ["deneme"]


# --------------------------------------------- W6.2: migration v2→v3 / audit / yaşlanma


_V2_SCHEMA = _V1_SCHEMA.replace(
    "    reused INTEGER NOT NULL DEFAULT 0,\n",
    "    reused INTEGER NOT NULL DEFAULT 0,\n"
    "    cancel_requested INTEGER NOT NULL DEFAULT 0,\n"
    "    infra_failure INTEGER NOT NULL DEFAULT 0,\n",
)


def _make_v2_db(path: Path) -> None:
    """Elle ``w6_queue/2`` şemasıyla (audit tablosu olmadan) kuyruk dosyası kurar."""
    scenario = {"scenario_id": "v2-1", "wind": {"speed_kt": 5.0, "direction_deg": 0.0},
                "failure": {"type": "none"}}
    summary = {"scenario_id": "v2-1", "tier": 1, "outcome": "partial_success", "max_g": 2.5,
               "failure_reasons": [], "tailstrike": False}
    assert "cancel_requested" in _V2_SCHEMA and "infra_failure INTEGER" in _V2_SCHEMA
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_V2_SCHEMA)
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/2')")
        conn.execute("INSERT INTO meta VALUES ('created_at', '50.0')")
        conn.execute(
            "INSERT INTO batches(batch_id, label, source, created_at, scenario_count, def_hash, "
            "def_json, options_json, meta_json) VALUES ('B2', 'v2 parti', 'generated', 50.0, 2, "
            "'dh2', '{}', '{}', '{}')"
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, outcome, max_g, failure_reasons_json, summary_json, "
            "wall_s, run_dir, reused, infra_failure, created_at, started_at, finished_at, "
            "updated_at) VALUES ('B2', 'v2-1', 'sh1', 'dh2', ?, 'done', 1, 2, 'partial_success', "
            "2.5, '[]', ?, 3.0, 'runs/B2', 0, 1, 50.0, 51.0, 52.0, 52.0)",
            (json.dumps(scenario), json.dumps(summary)),
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, created_at, updated_at) VALUES "
            "('B2', 'v2-2', 'sh2', 'dh2', ?, 'pending', 0, 2, 50.0, 50.0)",
            (json.dumps({**scenario, "scenario_id": "v2-2"}),),
        )
        conn.commit()
    finally:
        conn.close()


def test_migrate_v2_schema_to_v3_adds_audit_and_keeps_rows(tmp_path: Path) -> None:
    """w6_queue/2 dosyası açılışta w6_queue/3'e yükseltilir; audit eklenir, veriler korunur."""
    path = tmp_path / "v2.sqlite3"
    _make_v2_db(path)
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='audit'"
        ).fetchone()[0] == 0
    finally:
        conn.close()
    with QueueStore(path) as store:
        assert store.get_meta("schema_version") == "w6_queue/3"
        assert list(_table_columns(path, "audit")) == [
            "id", "at", "actor", "action", "target", "detail"
        ]
        done = store.get_job(1)
        assert done is not None and done["status"] == "done"
        assert done["outcome"] == "partial_success" and done["infra_failure"] is True
        assert done["cancel_requested"] is False
        assert store.stats(now=60.0)["infra_failures"] == 1
        # pending iş yeni audit/yaşlanma ile sahiplenilebilir.
        claimed = store.claim(limit=5, worker_id="w", lease_s=60.0, now=60.0)
        assert [j["id"] for j in claimed] == [2]
        assert store.add_audit("engine", "claim", target="2", now=61.0) == 1
        listed = store.list_audit()
        assert len(listed) == 1 and listed[0]["actor"] == "engine"
        assert listed[0]["target"] == "2" and listed[0]["detail"] == ""
    with QueueStore(path) as store:  # idempotent yeniden açılış
        assert store.get_meta("schema_version") == "w6_queue/3"
        assert [a["action"] for a in store.list_audit()] == ["claim"]


def test_audit_add_list_filter_limit_and_fields(tmp_path: Path) -> None:
    """add_audit/list_audit: artan id, en yeni önce, action süzgeci, limit doğrulama/kırpma."""
    from engine.store import AUDIT_LIST_MAX_LIMIT

    with _store(tmp_path) as store:
        assert store.list_audit() == []
        a1 = store.add_audit("admin", "retry_job", target="7", detail="elle", now=100.0)
        a2 = store.add_audit("engine", "complete", target="7", now=200.0)
        a3 = store.add_audit("engine", "claim", target="9", detail="öncelik=1", now=300.0)
        assert (a1, a2, a3) == (1, 2, 3)
        listed = store.list_audit()
        assert [row["id"] for row in listed] == [3, 2, 1]  # en yeni önce
        first = listed[0]
        assert set(first) == {"id", "at", "actor", "action", "target", "detail"}
        assert first == {
            "id": 3, "at": 300.0, "actor": "engine", "action": "claim", "target": "9",
            "detail": "öncelik=1",
        }
        assert listed[1]["target"] == "7" and listed[1]["detail"] == ""
        assert listed[2]["actor"] == "admin" and listed[2]["action"] == "retry_job"
        # action süzgeci actor'a değil eylem adına bakar.
        assert [r["id"] for r in store.list_audit(action="claim")] == [3]
        assert store.list_audit(action="engine") == []
        assert store.list_audit(action="yok") == []
        assert [r["id"] for r in store.list_audit(limit=2)] == [3, 2]
        assert [r["id"] for r in store.list_audit(limit=1, action="claim")] == [3]
        with pytest.raises(ValueError, match="limit"):
            store.list_audit(limit=0)
        with pytest.raises(ValueError, match="limit"):
            store.list_audit(limit=-5)
        # Aynı at → id DESC (son eklenen önce).
        a4 = store.add_audit("admin", "retry_job", target="8", now=300.0)
        a5 = store.add_audit("admin", "retry_job", target="9", now=300.0)
        assert [r["id"] for r in store.list_audit(limit=3)] == [a5, a4, 3]
    # Üst sınır: 500'den büyük limit kırpılır (ve 500'den fazla kayıt varsa 500 döner).
    path = tmp_path / "audit_cap.sqlite3"
    with QueueStore(path) as store:
        with store._tx() as conn:  # hızlı toplu ekleme (test içi)
            conn.executemany(
                "INSERT INTO audit(at, actor, action, target, detail) VALUES (?, 'toplu', ?, '', '')",
                [(float(i), "batch") for i in range(AUDIT_LIST_MAX_LIMIT + 7)],
            )
        assert len(store.list_audit(limit=500)) == AUDIT_LIST_MAX_LIMIT
        assert len(store.list_audit(limit=10_000)) == AUDIT_LIST_MAX_LIMIT
        assert store.list_audit(limit=10_000, action="batch")[0]["at"] == float(
            AUDIT_LIST_MAX_LIMIT + 6
        )


def test_count_jobs_matches_list_jobs_filters(tmp_path: Path) -> None:
    """count_jobs: batch/status/outcome/search süzgeçleri list_jobs ile aynı; durum enum doğrulanır."""
    with _store(tmp_path) as store:
        axes = {**_AXES, "failure_types": ["none", "engine"], "speeds_kt": [10.0, 20.0]}
        rows = generate_batch(axes, seed=3)  # 4 satır: 2 none + 2 engine
        store.create_batch(rows, def_bundle=_bundle(), batch_id="A", label="alpha", now=10.0)
        store.create_batch(_rows(2, seed=9), def_bundle=_bundle(), batch_id="B", label="beta",
                           now=11.0)
        assert store.count_jobs() == 6
        assert store.count_jobs(batch_id="A") == 4 and store.count_jobs(batch_id="B") == 2
        assert store.count_jobs(batch_id="yok") == 0
        assert store.count_jobs(status="pending") == 6 and store.count_jobs(status="done") == 0
        jobs = store.claim(limit=10, worker_id="w", lease_s=600.0, now=12.0)
        engine_jobs = [j for j in jobs if j["scenario"]["failure"]["type"] == "engine"]
        assert len(engine_jobs) == 2
        for job in engine_jobs:
            store.complete(job["id"], lease_token=job["lease_token"],
                           summary=_summary(job["scenario_id"], "failure", 6.0), now=13.0)
        cases = [
            {},
            {"batch_id": "A"},
            {"batch_id": "B"},
            {"status": "done"},
            {"status": "running"},
            {"outcome": "failure"},
            {"outcome": "full_success"},
            {"batch_id": "A", "outcome": "failure", "status": "done"},
            {"batch_id": "A", "search": "engine"},
            {"batch_id": "A", "search": "yok-boyle-bir-sey"},
            {"search": "alpha"},
        ]
        for filters in cases:
            expected = len(store.list_jobs(limit=1000, **filters))
            assert store.count_jobs(**filters) == expected, filters
        assert store.count_jobs(batch_id="A", search="engine") == 2
        assert store.count_jobs(outcome="failure") == 2
        assert store.count_jobs(status="running") == 4
        with pytest.raises(ValueError, match="durum"):
            store.count_jobs(status="bilinmeyen")
        with pytest.raises(ValueError, match="durum"):
            store.list_jobs(status="bilinmeyen")
        with pytest.raises(ValueError, match="durum"):
            store.count_jobs(status="DONE")


def test_claim_aging_lets_old_low_priority_job_overtake_new_high_priority(tmp_path: Path) -> None:
    """Yaşlanma: eski düşük öncelikli iş, yeni yüksek öncelikli işi devralır; aging_s<=0 eski sıra."""
    with _store(tmp_path) as store:
        old = store.create_batch(_rows(2, seed=1), def_bundle=_bundle(), batch_id="eski",
                                 priority=0, now=0.0)
        store.create_batch(_rows(1, seed=2), def_bundle=_bundle(), batch_id="yeni",
                           priority=1, now=4000.0)
        assert old["pending"] == 2
        # now=5000, aging=3600: eski etkin = 0 + 5000/3600 ≈ 1.389;
        # yeni etkin = 1 + 1000/3600 ≈ 1.278 → eski öne geçer.
        first = store.claim(limit=1, worker_id="w", lease_s=60.0, now=5000.0)
        assert [j["batch_id"] for j in first] == ["eski"]
        assert first[0]["id"] == 1
        # Kalanlar: eski #2 (etkin 1.389) hâlâ yeni #3'ün (1.278) önünde.
        rest = store.claim(limit=5, worker_id="w", lease_s=60.0, now=5000.0)
        assert [j["batch_id"] for j in rest] == ["eski", "yeni"]

    # aging_s <= 0 → eski davranış: yüksek öncelik (yeni) önce.
    for etiket, aging in (("sifir", 0.0), ("negatif", -10.0)):
        with _store(tmp_path / f"kapali_{etiket}") as store:
            store.create_batch(_rows(2, seed=1), def_bundle=_bundle(), batch_id="eski",
                               priority=0, now=0.0)
            store.create_batch(_rows(1, seed=2), def_bundle=_bundle(), batch_id="yeni",
                               priority=1, now=4000.0)
            claimed = store.claim(limit=1, worker_id="w", lease_s=60.0, now=5000.0, aging_s=aging)
            assert [j["batch_id"] for j in claimed] == ["yeni"]


def test_claim_aging_tie_breaks_by_id_and_custom_window(tmp_path: Path) -> None:
    """Eşit etkin öncelikte id ASC; aging penceresi küçülünce eski iş daha hızlı öne geçer."""
    with _store(tmp_path) as store:
        # eski: priority 0, created_at 0; yeni: priority 1, created_at 3600.
        # now=4000, aging=3600 → ikisi de 4000/3600 etkin öncelik → eşitlik → id ASC (eski #1).
        store.create_batch(_rows(1, seed=1), def_bundle=_bundle(), batch_id="eski",
                           priority=0, now=0.0)
        store.create_batch(_rows(1, seed=2), def_bundle=_bundle(), batch_id="yeni",
                           priority=1, now=3600.0)
        claimed = store.claim(limit=2, worker_id="w", lease_s=60.0, now=4000.0)
        assert [(j["batch_id"], j["id"]) for j in claimed] == [("eski", 1), ("yeni", 2)]
        # Aynı anda eşit öncelikli iki eski iş → id sırası korunur.
        assert [j["id"] for j in claimed if j["batch_id"] == "eski"] == [1]

    with _store(tmp_path / "pencere") as store:
        # Fark 1800 sn: aging=3600 ile yeni önde (fark -0.5), aging=1800 ile eski önde (+0.0 → eşit).
        store.create_batch(_rows(1, seed=1), def_bundle=_bundle(), batch_id="eski",
                           priority=0, now=0.0)
        store.create_batch(_rows(1, seed=2), def_bundle=_bundle(), batch_id="yeni",
                           priority=1, now=1800.0)
        eski_ilk = store.claim(limit=1, worker_id="w", lease_s=60.0, now=2000.0, aging_s=1800.0)
        assert [j["batch_id"] for j in eski_ilk] == ["eski"]  # eşit etkin öncelik → id ASC
    with _store(tmp_path / "pencere2") as store:
        store.create_batch(_rows(1, seed=1), def_bundle=_bundle(), batch_id="eski",
                           priority=0, now=0.0)
        store.create_batch(_rows(1, seed=2), def_bundle=_bundle(), batch_id="yeni",
                           priority=1, now=1800.0)
        yeni_ilk = store.claim(limit=1, worker_id="w", lease_s=60.0, now=2000.0, aging_s=3600.0)
        assert [j["batch_id"] for j in yeni_ilk] == ["yeni"]


# --------------------------------------------- W6.3: SQL değerlendirme agregasyonu


def _agg_scenario(
    sid: str,
    *,
    speed: Any,
    direction: Any,
    mass: Any,
    failure_type: Any = "none",
    onset_phase: Any = None,
) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "wind": {"speed_kt": speed, "direction_deg": direction},
        "mass_kg": mass,
        "failure": {"type": failure_type, "onset_phase": onset_phase},
    }


def _agg_summary(
    sid: str,
    outcome: str,
    max_g: Any,
    *,
    reasons: list[str] | None = None,
    tailstrike: bool = False,
) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": list(reasons or []),
        "tailstrike": tailstrike,
    }


#: Sentetik parti: 14 iş (8 done, 2 running, 1 failed, 1 canceled, 2 pending).
_AGG_ROWS: tuple[tuple[Any, ...], ...] = (
    # sid, speed, direction, mass_kg, failure_type, onset_phase, probability
    ("s01", 0.0, 0.0, 12000.0, "none", None, 0.10),
    ("s02", 10.0, 90.0, 12000.5, "engine", "cruise", 0.20),
    ("s03", 40.0, 180.0, 9000.0, "none", "cruise", 0.15),
    ("s04", 20.0, 270.0, 11000.0, "sensor_noise", "approach", 0.05),
    ("s05", 30.0, 45.0, 12000.0, "flap_gear", "landing", 0.25),
    ("s06", 10.0, 135.0, 13000.0, "none", None, 0.10),
    ("s07", 0.0, 225.0, 10000.0, "engine", "cruise", None),
    ("s08", 35.0, 315.0, 8000.0, "none", None, 0.05),
    ("s09", 15.0, 46.0, 12000.0, "engine", "takeoff", 0.10),
    ("s10", 25.0, 314.0, 12000.0, "cg_shift", "cruise", 0.05),
    ("s11", 45.0, 134.0, 12500.0, "none", None, 0.10),
    ("s12", 5.0, 226.0, 12000.0, "engine", None, None),
    ("s13", None, None, None, "none", "", 0.20),
    ("s14", 0.0, 0.0, 12000.0, "none", None, 0.30),
)

#: İlk 8 işin (done) özet alanları: (outcome, max_g, failure_reasons, tailstrike, infra).
_AGG_DONE: tuple[tuple[Any, ...], ...] = (
    ("full_success", 2.0, [], False, False),  # s01
    ("full_success", 3.0, [], False, False),  # s02
    ("partial_success", 4.0, [], True, False),  # s03
    ("failure", 6.0, ["crash", "runway_exit"], False, False),  # s04
    ("failure", 5.0, ["hard_landing"], False, False),  # s05
    ("failure", 0.0, [], False, True),  # s06 (altyapı hatası)
    ("full_success", None, [], False, False),  # s07 (max_g yok)
    ("failure", 7.0, ["crash"], False, False),  # s08
)


def _build_agg_batch(store: QueueStore, batch_id: str = "AGG") -> None:
    """Sentetik 14 işlik partiyi kurar ve durumlarını (done/running/failed/canceled/pending) yazar."""
    rows = [
        {
            "scenario": _agg_scenario(
                sid, speed=speed, direction=direction, mass=mass,
                failure_type=ftype, onset_phase=phase,
            ),
            "probability": probability,
        }
        for sid, speed, direction, mass, ftype, phase, probability in _AGG_ROWS
    ]
    store.create_batch(rows, def_bundle=_bundle(), batch_id=batch_id, now=1.0, reuse=False)
    claimed = store.claim(limit=12, worker_id="w", lease_s=600.0, now=1.0)
    assert len(claimed) == 12
    for index, (outcome, max_g, reasons, tailstrike, infra) in enumerate(_AGG_DONE):
        job = claimed[index]
        summary = _agg_summary(
            job["scenario_id"], outcome, max_g, reasons=reasons, tailstrike=tailstrike
        )
        assert store.complete(
            job["id"], lease_token=job["lease_token"], summary=summary,
            now=10.0 + index, infra_failure=infra,
        ) is True
    # s09 ve s12 running kalır; s10 canceled; s11 failed; s13/s14 pending.
    assert store.cancel_running(
        claimed[9]["id"], lease_token=claimed[9]["lease_token"], now=20.0
    ) is True
    assert store.fail(
        claimed[10]["id"], lease_token=claimed[10]["lease_token"], error="boom",
        retry=False, now=21.0,
    ) == "failed"


def _dims_by_name(dims: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        dim["dimension"]: {bucket["key"]: bucket for bucket in dim["buckets"]} for dim in dims
    }


def test_evaluation_aggregates_synthetic_batch(tmp_path: Path) -> None:
    """``evaluation_aggregates``: sayaçlar, outcome, crash/tailstrike/infra, max_g, olasılık, ağırlıklı."""
    with _store(tmp_path) as store:
        _build_agg_batch(store)
        agg = store.evaluation_aggregates("AGG")
        assert agg is not None
        assert set(agg) == {
            "counts", "outcomes", "infra_failures", "done", "crash", "tailstrikes",
            "max_g", "probability_mass_done", "probability_mass_all", "weighted",
        }
        assert agg["counts"] == {
            "total": 14, "pending": 2, "running": 2, "done": 8, "failed": 1, "canceled": 1,
        }
        # W12.6: infra_failure=1 işler (s06) değerlendirme paydasına girmez; done=8 kalır.
        assert agg["outcomes"] == {"full_success": 3, "partial_success": 1, "failure": 3}
        assert agg["infra_failures"] == 1 and agg["done"] == 8
        assert agg["crash"] == 2  # s04, s08 (s06 infra sayılmaz)
        assert agg["tailstrikes"] == 1  # s03
        max_g = agg["max_g"]
        assert max_g is not None
        assert set(max_g) == {"min", "max", "mean", "p99", "count"}
        assert max_g["count"] == 6  # s06 infra + s07 max_g=None hariç
        assert max_g["min"] == pytest.approx(2.0)  # s06'nın 0.0'ı dışarıda
        assert max_g["max"] == pytest.approx(7.0)
        assert max_g["mean"] == pytest.approx(27.0 / 6.0)  # 2+3+4+6+5+7 = 27
        assert max_g["p99"] == pytest.approx(7.0)
        assert agg["probability_mass_done"] == pytest.approx(0.80)  # s06 (0.10) hariç
        assert agg["probability_mass_all"] == pytest.approx(1.65)  # tüm işler aynı
        assert agg["weighted"] == {
            "success": pytest.approx(0.30),
            "partial": pytest.approx(0.15),
            "failure": pytest.approx(0.35),  # s04 0.05 + s05 0.25 + s08 0.05
            "max_g_sum": pytest.approx(3.30),
            "max_g_mass": pytest.approx(0.80),
        }

        # done_summaries: infra_failure=1 (s06) hariç geçerli done özetleri, id ASC
        # (s01..s05, s07, s08); s07 max_g None korunur.
        summaries = store.done_summaries("AGG")
        assert [s["scenario_id"] for s in summaries] == [
            "s01", "s02", "s03", "s04", "s05", "s07", "s08",
        ]
        assert [s["outcome"] for s in summaries] == [
            spec[0] for index, spec in enumerate(_AGG_DONE) if index != 5
        ]
        assert summaries[5]["max_g"] is None and summaries[5]["scenario_id"] == "s07"
        assert summaries[2]["tailstrike"] is True
        assert summaries[3]["failure_reasons"] == ["crash", "runway_exit"]
        assert all(s["scenario_id"] != "s06" for s in summaries)
        # scenario_map: tüm işler (pending/failed dâhil), çözülmüş senaryo sözlükleri.
        mapping = store.scenario_map("AGG")
        assert len(mapping) == 14 and set(mapping) == {row[0] for row in _AGG_ROWS}
        assert mapping["s02"]["wind"]["speed_kt"] == 10.0
        assert mapping["s02"]["wind"]["direction_deg"] == 90.0
        assert mapping["s02"]["mass_kg"] == 12000.5
        assert mapping["s05"]["failure"] == {"type": "flap_gear", "onset_phase": "landing"}
        assert mapping["s13"]["wind"]["speed_kt"] is None
        assert "s14" in mapping  # pending iş de haritada


def test_evaluation_aggregates_p99_matches_metrics_percentile(tmp_path: Path) -> None:
    """``max_g.p99`` tavan indeksli kuralı ``metrics.engine._percentile`` ile birebir (5–12 değer)."""
    from metrics.engine import _percentile

    value_sets = {
        "P5": [1.0, 4.5, 2.0, 6.25, 3.5],
        "P6": [0.5, 7.0, 2.0, 3.0, 6.0, 1.5],
        "P12": [3.25, 1.0, 5.5, 2.0, 6.75, 4.0, 1.25, 7.5, 2.5, 3.0, 6.0, 5.0],
    }
    for name, values in value_sets.items():
        with _store(tmp_path / name) as store:
            rows = [
                {"scenario": _agg_scenario(f"{name}-{i}", speed=float(i), direction=0.0,
                                           mass=10000.0)}
                for i in range(len(values))
            ]
            store.create_batch(rows, def_bundle=_bundle(), batch_id=name, now=1.0, reuse=False)
            jobs = store.claim(limit=len(values), worker_id="w", lease_s=60.0, now=1.0)
            assert len(jobs) == len(values)
            for job, value in zip(jobs, values, strict=True):
                summary = _agg_summary(job["scenario_id"], "full_success", value)
                assert store.complete(job["id"], lease_token=job["lease_token"],
                                      summary=summary, now=2.0) is True
            agg = store.evaluation_aggregates(name)
            assert agg is not None and agg["max_g"] is not None
            assert agg["max_g"]["count"] == len(values)
            assert agg["max_g"]["min"] == pytest.approx(min(values))
            assert agg["max_g"]["max"] == pytest.approx(max(values))
            assert agg["max_g"]["mean"] == pytest.approx(sum(values) / len(values))
            assert agg["max_g"]["p99"] == pytest.approx(_percentile(list(values), 0.99))


def test_breakdown_aggregates_buckets_boundaries_and_totals(tmp_path: Path) -> None:
    """``breakdown_aggregates``: kova sınırları (10/40, 45/135/270, 12000/12000.5), sıra ve toplamlar."""
    with _store(tmp_path) as store:
        _build_agg_batch(store)
        dims = store.breakdown_aggregates("AGG")
        assert dims is not None
        assert [d["dimension"] for d in dims] == [
            "wind_speed_kt", "wind_direction_deg", "mass_kg", "failure_type",
            "failure_onset_phase",
        ]
        assert all(set(d) == {"dimension", "buckets"} for d in dims)
        by = _dims_by_name(dims)
        bucket_keys = {
            "key", "n", "evaluated", "full_success", "partial_success", "failure",
            "max_g_sum", "max_g_count", "probability_sum", "weighted_done_mass",
            "weighted_success",
        }
        for buckets in by.values():
            for bucket in buckets.values():
                assert set(bucket) == bucket_keys
                assert bucket["n"] > 0  # boş kova listelenmez

        # Hız: 0 → 0–10; 10 → 10–20; 40 → 40+; None (s13) hiçbir kovada yok.
        speed = by["wind_speed_kt"]
        assert list(speed) == ["0–10", "10–20", "20–30", "30–40", "40+"]
        assert speed["0–10"] == {
            "key": "0–10", "n": 4, "evaluated": 2, "full_success": 2, "partial_success": 0,
            "failure": 0, "max_g_sum": pytest.approx(2.0), "max_g_count": 1,
            "probability_sum": pytest.approx(0.40), "weighted_done_mass": pytest.approx(0.10),
            "weighted_success": pytest.approx(0.10),
        }
        # s06 (10 kt, infra_failure=1) n ve probability_sum'da kalır; evaluated/outcome/
        # max_g/weighted alanları dışarıda kalır.
        assert speed["10–20"] == {
            "key": "10–20", "n": 3, "evaluated": 1, "full_success": 1, "partial_success": 0,
            "failure": 0, "max_g_sum": pytest.approx(3.0), "max_g_count": 1,
            "probability_sum": pytest.approx(0.40), "weighted_done_mass": pytest.approx(0.20),
            "weighted_success": pytest.approx(0.20),
        }
        assert speed["20–30"]["n"] == 2 and speed["20–30"]["evaluated"] == 1
        assert speed["20–30"]["failure"] == 1  # s04 done failure + s10 canceled
        assert speed["20–30"]["probability_sum"] == pytest.approx(0.10)
        assert speed["20–30"]["weighted_done_mass"] == pytest.approx(0.05)
        assert speed["30–40"]["n"] == 2 and speed["30–40"]["failure"] == 2
        assert speed["30–40"]["max_g_sum"] == pytest.approx(12.0)
        assert speed["30–40"]["max_g_count"] == 2
        assert speed["40+"] == {
            "key": "40+", "n": 2, "evaluated": 1, "full_success": 0,
            "partial_success": 1, "failure": 0, "max_g_sum": pytest.approx(4.0),
            "max_g_count": 1, "probability_sum": pytest.approx(0.25),
            "weighted_done_mass": pytest.approx(0.15),
            "weighted_success": pytest.approx(0.0),
        }

        # Yön: 45 → baş, 135 → kuyruk, 270 → yan; 46/134/226/314 → yan; 225/315 sınırları.
        direction = by["wind_direction_deg"]
        assert list(direction) == [
            "baş (0–45 veya 315–360)", "yan (45–135 veya 225–315)", "kuyruk (135–225)",
        ]
        assert [direction[k]["n"] for k in direction] == [4, 6, 3]
        assert direction["baş (0–45 veya 315–360)"] == {
            "key": "baş (0–45 veya 315–360)", "n": 4, "evaluated": 3, "full_success": 1,
            "partial_success": 0, "failure": 2, "max_g_sum": pytest.approx(14.0),
            "max_g_count": 3, "probability_sum": pytest.approx(0.70),
            "weighted_done_mass": pytest.approx(0.40),
            "weighted_success": pytest.approx(0.10),
        }
        assert direction["yan (45–135 veya 225–315)"]["max_g_sum"] == pytest.approx(9.0)
        assert direction["yan (45–135 veya 225–315)"]["full_success"] == 1
        assert direction["yan (45–135 veya 225–315)"]["failure"] == 1
        assert direction["yan (45–135 veya 225–315)"]["probability_sum"] == pytest.approx(0.50)
        # Kuyrukta s06 (135°, infra) dışarıda: s03 (partial 4.0) + s07 (full, max_g None).
        assert direction["kuyruk (135–225)"]["n"] == 3
        assert direction["kuyruk (135–225)"]["evaluated"] == 2
        assert direction["kuyruk (135–225)"]["full_success"] == 1
        assert direction["kuyruk (135–225)"]["partial_success"] == 1
        assert direction["kuyruk (135–225)"]["failure"] == 0
        assert direction["kuyruk (135–225)"]["max_g_sum"] == pytest.approx(4.0)
        assert direction["kuyruk (135–225)"]["max_g_count"] == 1  # yalnız s03 (s07 None)

        # Kütle: 12000 → ≤ MTOW, 12000.5 → > MTOW (aşırı yük).
        mass = by["mass_kg"]
        assert list(mass) == ["≤ MTOW", "> MTOW (aşırı yük)"]
        assert mass["≤ MTOW"] == {
            "key": "≤ MTOW", "n": 10, "evaluated": 6, "full_success": 2,
            "partial_success": 1, "failure": 3, "max_g_sum": pytest.approx(24.0),
            "max_g_count": 5, "probability_sum": pytest.approx(1.05),
            "weighted_done_mass": pytest.approx(0.60),
            "weighted_success": pytest.approx(0.10),
        }
        # > MTOW: s06 (13000 kg, infra) dışarıda; yalnız s02 (12000.5 kg) değerlendirilir.
        assert mass["> MTOW (aşırı yük)"] == {
            "key": "> MTOW (aşırı yük)", "n": 3, "evaluated": 1, "full_success": 1,
            "partial_success": 0, "failure": 0, "max_g_sum": pytest.approx(3.0),
            "max_g_count": 1, "probability_sum": pytest.approx(0.40),
            "weighted_done_mass": pytest.approx(0.20),
            "weighted_success": pytest.approx(0.20),
        }
        # Özel MTOW sınırı: 9000 kg → s03 (9000) ve s08 (8000) ≤ MTOW, kalan 11 iş aşırı yük.
        custom = _dims_by_name(store.breakdown_aggregates("AGG", mtow_kg=9000.0) or [])
        assert custom["mass_kg"]["≤ MTOW"]["n"] == 2
        assert custom["mass_kg"]["> MTOW (aşırı yük)"]["n"] == 11

        # Arıza türü: azalan n, sonra alfabetik; "none" dahil, boş/null atlanır.
        failure_type = by["failure_type"]
        assert list(failure_type) == ["none", "engine", "cg_shift", "flap_gear", "sensor_noise"]
        assert [failure_type[k]["n"] for k in failure_type] == [7, 4, 1, 1, 1]
        # none: s06 (infra) dışarıda → s01 full, s03 partial, s08 failure değerlendirilir.
        assert failure_type["none"] == {
            "key": "none", "n": 7, "evaluated": 3, "full_success": 1, "partial_success": 1,
            "failure": 1, "max_g_sum": pytest.approx(13.0), "max_g_count": 3,
            "probability_sum": pytest.approx(1.00),
            "weighted_done_mass": pytest.approx(0.30),
            "weighted_success": pytest.approx(0.10),
        }
        assert failure_type["engine"]["n"] == 4 and failure_type["engine"]["evaluated"] == 2
        assert failure_type["engine"]["probability_sum"] == pytest.approx(0.30)
        assert failure_type["cg_shift"] == {
            "key": "cg_shift", "n": 1, "evaluated": 0, "full_success": 0,
            "partial_success": 0, "failure": 0, "max_g_sum": pytest.approx(0.0),
            "max_g_count": 0, "probability_sum": pytest.approx(0.05),
            "weighted_done_mass": pytest.approx(0.0), "weighted_success": pytest.approx(0.0),
        }

        # Başlangıç fazı: boş metin (s13) ve null atlanır; azalan n, sonra alfabetik.
        phase = by["failure_onset_phase"]
        assert list(phase) == ["cruise", "approach", "landing", "takeoff"]
        assert [phase[k]["n"] for k in phase] == [4, 1, 1, 1]
        assert phase["cruise"] == {
            "key": "cruise", "n": 4, "evaluated": 3, "full_success": 2,
            "partial_success": 1, "failure": 0, "max_g_sum": pytest.approx(7.0),
            "max_g_count": 2, "probability_sum": pytest.approx(0.40),
            "weighted_done_mass": pytest.approx(0.35),
            "weighted_success": pytest.approx(0.20),
        }
        assert phase["takeoff"]["evaluated"] == 0
        assert phase["takeoff"]["probability_sum"] == pytest.approx(0.10)

        # Alanı olan boyutlarda n toplamı = counts.total (14) ya da alanı olan iş sayısı.
        counts_total = 14
        assert sum(b["n"] for b in speed.values()) == counts_total - 1  # s13 hızı null
        assert sum(b["n"] for b in direction.values()) == counts_total - 1  # s13 yönü null
        assert sum(b["n"] for b in mass.values()) == counts_total - 1  # s13 kütlesi null
        assert sum(b["n"] for b in failure_type.values()) == counts_total
        assert sum(b["n"] for b in phase.values()) == 7  # null/boş fazlı 7 iş atlandı
        assert sum(b["evaluated"] for b in failure_type.values()) == 7  # s06 infra hariç
        assert sum(b["n"] for b in speed.values()) == 13


def test_breakdown_aggregates_consistent_with_admin_evaluation(tmp_path: Path) -> None:
    """``breakdown_aggregates`` çıktısı ``admin.evaluation.breakdown`` kova anahtar/sayılarıyla tutarlı."""
    from admin.evaluation import (
        DIMENSIONS,
        MASS_OVER,
        MASS_UNDER,
        WIND_DIRECTION_CROSS,
        WIND_DIRECTION_HEAD,
        WIND_DIRECTION_TAIL,
        WIND_SPEED_BUCKETS,
        breakdown,
    )

    with _store(tmp_path) as store:
        _build_agg_batch(store)
        dims = store.breakdown_aggregates("AGG")
        assert dims is not None
        # Admin sabitleriyle birebir kova anahtarları/sırası.
        assert [d["dimension"] for d in dims] == [name for name, _label in DIMENSIONS]
        by = _dims_by_name(dims)
        assert list(by["wind_speed_kt"]) == list(WIND_SPEED_BUCKETS)
        assert list(by["wind_direction_deg"]) == [
            WIND_DIRECTION_HEAD, WIND_DIRECTION_CROSS, WIND_DIRECTION_TAIL,
        ]
        assert list(by["mass_kg"]) == [MASS_UNDER, MASS_OVER]
        assert MASS_UNDER == "≤ MTOW" and MASS_OVER == "> MTOW (aşırı yük)"
        assert list(WIND_SPEED_BUCKETS) == ["0–10", "10–20", "20–30", "30–40", "40+"]
        # Aynı veriyle admin.evaluation.breakdown ile kova kova karşılaştırma.
        rows = store.list_jobs(batch_id="AGG", limit=1000, order="asc")
        admin_dims = breakdown(rows, store.scenario_map("AGG"))
        assert [d["dimension"] for d in admin_dims] == [d["dimension"] for d in dims]
        for store_dim, admin_dim in zip(dims, admin_dims, strict=True):
            assert [b["key"] for b in store_dim["buckets"]] == [
                b["key"] for b in admin_dim["buckets"]
            ]
            for sb, ab in zip(store_dim["buckets"], admin_dim["buckets"], strict=True):
                assert sb["n"] == ab["n"]
                assert sb["evaluated"] == ab["evaluated"]
                assert sb["full_success"] == ab["full_success"]
                assert sb["partial_success"] == ab["partial_success"]
                assert sb["failure"] == ab["failure"]
                assert sb["probability_sum"] == pytest.approx(ab["probability_sum"])
                if sb["max_g_count"]:
                    assert sb["max_g_sum"] / sb["max_g_count"] == pytest.approx(ab["avg_max_g"])
                else:
                    assert ab["avg_max_g"] is None
                if sb["evaluated"]:
                    assert sb["full_success"] / sb["evaluated"] == pytest.approx(
                        ab["full_success_rate"]
                    )
                else:
                    assert ab["full_success_rate"] is None
                if sb["weighted_done_mass"] > 0.0:
                    assert sb["weighted_success"] / sb["weighted_done_mass"] == pytest.approx(
                        ab["weighted_full_success_rate"]
                    )
                else:
                    assert ab["weighted_full_success_rate"] is None


def test_aggregates_unknown_and_empty_batch(tmp_path: Path) -> None:
    """Bilinmeyen parti → None; işi olmayan parti → sıfırlar, ``max_g=None``, boş kovalar."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        assert store.evaluation_aggregates("yok") is None
        assert store.breakdown_aggregates("yok") is None
        assert store.done_summaries("yok") == []
        assert store.scenario_map("yok") == {}
        store.create_batch(
            [{"scenario": _agg_scenario("solo", speed=10.0, direction=90.0, mass=10000.0)}],
            def_bundle=_bundle(), batch_id="BOS", now=1.0, reuse=False,
        )
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("DELETE FROM jobs WHERE batch_id = 'BOS'")
            conn.commit()
        finally:
            conn.close()
        agg = store.evaluation_aggregates("BOS")
        assert agg is not None
        assert agg["counts"] == {
            "total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "canceled": 0,
        }
        assert agg["outcomes"] == {"full_success": 0, "partial_success": 0, "failure": 0}
        assert agg["infra_failures"] == 0 and agg["done"] == 0
        assert agg["crash"] == 0 and agg["tailstrikes"] == 0
        assert agg["max_g"] is None
        assert agg["probability_mass_done"] == pytest.approx(0.0)
        assert agg["probability_mass_all"] == pytest.approx(0.0)
        assert agg["weighted"] == {
            "success": pytest.approx(0.0), "partial": pytest.approx(0.0),
            "failure": pytest.approx(0.0), "max_g_sum": pytest.approx(0.0),
            "max_g_mass": pytest.approx(0.0),
        }
        dims = store.breakdown_aggregates("BOS")
        assert dims is not None and len(dims) == 5
        assert [d["dimension"] for d in dims] == [
            "wind_speed_kt", "wind_direction_deg", "mass_kg", "failure_type",
            "failure_onset_phase",
        ]
        assert all(d["buckets"] == [] for d in dims)
        assert store.done_summaries("BOS") == []
        assert store.scenario_map("BOS") == {}


# --------------------------------------------- W6.3: failure_reason_counts (SQL)


def test_failure_reason_counts_multi_ties_and_unknown_batch(tmp_path: Path) -> None:
    """``failure_reason_counts``: çoklu/tekrarlı sebepler, eşitlikte ilk görülme sırası, yok parti."""
    with _store(tmp_path) as store:
        rows = [
            {"scenario": _agg_scenario(f"fr{i}", speed=10.0, direction=0.0, mass=10000.0)}
            for i in range(4)
        ]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="FR", now=1.0, reuse=False)
        claimed = store.claim(limit=4, worker_id="w", lease_s=60.0, now=1.0)
        assert len(claimed) == 4
        reasons_per_job = (
            ["b", "a"],
            ["a"],
            ["c", "b"],
            ["a", "d", "d"],
        )
        for job, reasons in zip(claimed, reasons_per_job, strict=True):
            summary = _agg_summary(job["scenario_id"], "failure", 5.0, reasons=reasons)
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=summary, now=2.0
            ) is True
        counts = store.failure_reason_counts("FR")
        # a: 3; b: 2 (ilk görülme j1 sıra 0); d: 2 (j4 sıra 1, aynı işte iki kez); c: 1.
        assert counts == [
            {"reason": "a", "count": 3},
            {"reason": "b", "count": 2},
            {"reason": "d", "count": 2},
            {"reason": "c", "count": 1},
        ]
        assert all(set(item) == {"reason", "count"} for item in counts)
        assert store.failure_reason_counts("FR", limit=2) == [
            {"reason": "a", "count": 3},
            {"reason": "b", "count": 2},
        ]
        assert store.failure_reason_counts("yok_boyle") == []
        # Bekleyen işte failure_reasons_json yok → sayılmaz.
        more = [{"scenario": _agg_scenario("fr-p", speed=20.0, direction=90.0, mass=9000.0)}]
        store.create_batch(more, def_bundle=_bundle(), batch_id="FR2", now=3.0, reuse=False)
        assert store.failure_reason_counts("FR2") == []


def test_failure_reason_counts_limit_and_default_cap(tmp_path: Path) -> None:
    """Varsayılan ``limit=20`` üst sınırı; ``limit <= 0`` güvenle boş liste; sıra korunur."""
    with _store(tmp_path) as store:
        rows = [
            {
                "scenario": _agg_scenario(
                    f"lim{i:02d}", speed=float(i), direction=0.0, mass=10000.0
                )
            }
            for i in range(25)
        ]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="LIM", now=1.0, reuse=False)
        claimed = store.claim(limit=25, worker_id="w", lease_s=60.0, now=1.0)
        assert len(claimed) == 25
        for job in claimed:
            sid = job["scenario_id"]
            reason = "sik" if sid in ("lim00", "lim24") else f"s-{sid}"
            summary = _agg_summary(sid, "failure", 4.0, reasons=[reason])
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=summary, now=2.0
            ) is True
        default = store.failure_reason_counts("LIM")
        assert len(default) == 20
        # "sik" 2 kez (lim00, lim24) → ilk sırada; kalanlar 1'er kez, ilk görülme sırasıyla.
        assert default[0] == {"reason": "sik", "count": 2}
        assert default[1:] == [
            {"reason": f"s-lim{i:02d}", "count": 1} for i in range(1, 20)
        ]
        assert store.failure_reason_counts("LIM", limit=1) == [{"reason": "sik", "count": 2}]
        assert store.failure_reason_counts("LIM", limit=100) == [
            {"reason": "sik", "count": 2},
            *({"reason": f"s-lim{i:02d}", "count": 1} for i in range(1, 24)),
        ]
        assert store.failure_reason_counts("LIM", limit=0) == []
        assert store.failure_reason_counts("LIM", limit=-3) == []


def test_failure_reason_counts_skips_malformed_and_non_array(tmp_path: Path) -> None:
    """Bozuk JSON, dizi olmayan JSON ve dizi/nesne öğeleri atlanır; skalerler metne çevrilir."""
    path = tmp_path / "queue.sqlite3"
    with _store(tmp_path) as store:
        rows = [
            {
                "scenario": _agg_scenario(
                    f"bad{i}", speed=10.0 * i, direction=0.0, mass=10000.0
                )
            }
            for i in range(8)
        ]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="BOZ", now=1.0, reuse=False)
        claimed = store.claim(limit=8, worker_id="w", lease_s=60.0, now=1.0)
        assert len(claimed) == 8
        for job in claimed:
            summary = _agg_summary(job["scenario_id"], "failure", 3.0, reasons=[])
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=summary, now=2.0
            ) is True
        by_sid = {job["scenario_id"]: job["id"] for job in claimed}
    raw_values = {
        "bad0": "{bozuk json",
        "bad1": '{"x": 1}',
        "bad2": '"crash"',
        "bad3": "123",
        "bad4": "null",
        "bad5": '["crash", 7, true, null, {"g": 1}, ["x"], "crash"]',
        "bad6": "",
        "bad7": None,
    }
    conn = sqlite3.connect(str(path))
    try:
        for sid, raw in raw_values.items():
            conn.execute(
                "UPDATE jobs SET failure_reasons_json = ? WHERE id = ?", (raw, by_sid[sid])
            )
        conn.commit()
    finally:
        conn.close()
    with _store(tmp_path) as store:
        counts = store.failure_reason_counts("BOZ")
        # Yalnız bad5 geçerli dizi: çift "crash", skaler 7/true/null → "7"/"True"/"None";
        # nesne ve iç dizi öğeleri sayılmaz.
        assert counts == [
            {"reason": "crash", "count": 2},
            {"reason": "7", "count": 1},
            {"reason": "True", "count": 1},
            {"reason": "None", "count": 1},
        ]
