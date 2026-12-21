"""W6 — Kuyruk deposu (``engine.store``) testleri.

SQLite dosyası ``tmp_path`` altında; saat ``now=`` ile enjekte edilir (gerçek
bekleme yok). Kapsam: parti/iş ekleme, atomik claim + lease, tamamla/başarısız/
retry, süresi dolan lease kurtarma, iptal, yineleme (reuse) ve tanım özeti,
işçi kayıtları, istatistik ve şema sürümü denetimi.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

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
    import sqlite3

    path = tmp_path / "eski.sqlite3"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/0')")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="şeması uyumsuz"):
        QueueStore(path)
