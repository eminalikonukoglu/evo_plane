"""W7 — Kuyruk deposu (``engine.store``) sözleşme düzeltmeleri testleri.

Kapsam: ``create_batch(enqueue=False)`` atomik iptal + reuse birlikte,
``retry_failed(status=...)``, ``infra_failure``/``reused`` süzgeçleri, LIKE
kaçışı (H18), ``limit``/``offset``/``outcome``/``order`` doğrulama, reuse'un
``infra_failure``/``error`` işlerini atlaması (H02), reuse kopyasında
``summary.scenario_id`` yeniden yazımı (H14), ``fail(retry=True)`` iptal
işaretini temizlemesi (H04), ``probability``/``cruise_speedup`` sonluluk
doğrulaması (H17), migration yedeği + notu + gelecek sürümde DDL'siz ret
(H52), ``worker_id`` NULL (H54), bozuk JSON dayanıklılığı, ``prune_audit``,
``set_batch_notes``, ``delete_job`` ve ``list_audit(actor=...)``.
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from engine.store import (
    JOB_OUTCOMES,
    QUEUE_SCHEMA_VERSION,
    QueueStore,
    normalize_def_bundle,
)


def _bundle(gain: float = 0.4) -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": gain}},
        "options": {"use_twin_commands": True, "cruise_speedup": 1.0},
    }


def _scenario(
    sid: str,
    *,
    speed: float = 10.0,
    direction: float = 0.0,
    mass: float = 9000.0,
    ftype: str = "none",
    seed: int = 42,
) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "wind": {"speed_kt": speed, "direction_deg": direction},
        "mass_kg": mass,
        "failure": {"type": ftype, "onset_phase": "cruise" if ftype != "none" else None},
        "seed": seed,
    }


def _row(
    sid: str,
    *,
    label: str = "",
    notes: str = "",
    probability: float | None = None,
    **scenario_kw: Any,
) -> dict[str, Any]:
    return {
        "scenario": _scenario(sid, **scenario_kw),
        "label": label,
        "notes": notes,
        "probability": probability,
    }


def _summary(sid: str, outcome: str = "full_success", max_g: float = 3.0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": 1,
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": [] if outcome == "full_success" else ["crash"],
        "tailstrike": False,
    }


# ------------------------------------------------------------- enqueue=False (H13)


def test_create_batch_enqueue_false_is_atomic_canceled(tmp_path: Path) -> None:
    """enqueue=False: yeni işler aynı işlemde canceled; pending=0, canceled=n; claim almaz."""
    path = tmp_path / "queue.sqlite3"
    with QueueStore(path) as store:
        created = store.create_batch(
            [_row("s1"), _row("s2"), _row("s3")],
            def_bundle=_bundle(),
            batch_id="NE",
            enqueue=False,
            now=500.0,
        )
        assert set(created) == {
            "batch_id", "count", "pending", "reused", "canceled", "def_hash",
        }
        assert created["count"] == 3 and created["pending"] == 0 and created["reused"] == 0
        assert created["canceled"] == 3
        jobs = store.list_jobs(batch_id="NE", order="asc")
        assert [j["status"] for j in jobs] == ["canceled"] * 3
        for job in jobs:
            assert job["finished_at"] == pytest.approx(500.0)
            assert job["updated_at"] == pytest.approx(500.0)
            assert job["cancel_requested"] is False
            assert job["worker_id"] is None
            assert job["attempts"] == 0
        assert store.claim(limit=10, worker_id="w", lease_s=60.0, now=501.0) == []
        # enqueue=True: canceled=0, pending=n.
        normal = store.create_batch(
            [_row("s4"), _row("s5")], def_bundle=_bundle(), batch_id="EV", now=510.0
        )
        assert normal["pending"] == 2 and normal["canceled"] == 0
        assert set(normal) == {"batch_id", "count", "pending", "reused", "canceled", "def_hash"}


def test_create_batch_enqueue_false_with_reuse_keeps_done_copies(tmp_path: Path) -> None:
    """enqueue=False + reuse: bitmiş işler done kalır (reuse), yalnız yeni işler canceled olur."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        first = store.create_batch(
            [_row("a1"), _row("a2")], def_bundle=_bundle(), batch_id="A", now=10.0
        )
        assert first["pending"] == 2 and first["canceled"] == 0
        claimed = store.claim(limit=10, worker_id="w", lease_s=60.0, now=10.0)
        assert len(claimed) == 2
        assert store.complete(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"],
            summary=_summary(claimed[0]["scenario_id"]), now=20.0,
        ) is True
        # B: a1 reuse (done), a2'nin fiziği farklı (hız 25) → yeni iş → canceled.
        mixed = store.create_batch(
            [_row("a1"), _row("a2", speed=25.0)],
            def_bundle=_bundle(),
            batch_id="B",
            reuse=True,
            enqueue=False,
            now=30.0,
        )
        assert mixed["reused"] == 1 and mixed["canceled"] == 1 and mixed["pending"] == 0
        assert mixed["count"] == 2
        jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="B", order="asc")}
        assert jobs["a1"]["status"] == "done" and jobs["a1"]["reused"] is True
        assert jobs["a2"]["status"] == "canceled" and jobs["a2"]["reused"] is False
        assert jobs["a2"]["finished_at"] == pytest.approx(30.0)
        assert store.claim(limit=10, worker_id="w", lease_s=60.0, now=31.0) == []
        # Hepsi reuse: canceled=0, pending=0.
        all_reused = store.create_batch(
            [_row("a1")], def_bundle=_bundle(), batch_id="C", reuse=True, enqueue=False,
            now=32.0,
        )
        assert all_reused["reused"] == 1 and all_reused["canceled"] == 0
        assert all_reused["pending"] == 0
        assert store.get_job(store.list_jobs(batch_id="C")[0]["id"])["status"] == "done"


# ------------------------------------------------------------- retry_failed(status)


def test_retry_failed_status_filter(tmp_path: Path) -> None:
    """retry_failed: status None/both → failed+canceled; failed/canceled ayrı; geçersiz → ValueError."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row(f"f{i}", speed=float(i)) for i in range(5)],
            def_bundle=_bundle(), batch_id="RF", now=100.0,
        )
        jobs = store.claim(limit=5, worker_id="w", lease_s=60.0, now=100.0)
        # j0, j1, j2 → failed; j3, j4 → canceled
        for job in jobs[:3]:
            assert store.fail(
                job["id"], lease_token=job["lease_token"], error="boom", retry=False, now=101.0
            ) == "failed"
        for job in jobs[3:]:
            assert store.cancel_running(
                job["id"], lease_token=job["lease_token"], now=102.0
            ) is True
        statuses = {j["id"]: j["status"] for j in store.list_jobs(batch_id="RF")}
        assert [statuses[j["id"]] for j in jobs] == ["failed"] * 3 + ["canceled"] * 2
        with pytest.raises(ValueError, match="retry_failed"):
            store.retry_failed(status="done")
        with pytest.raises(ValueError, match="retry_failed"):
            store.retry_failed(batch_id="RF", status="pending")
        assert store.list_jobs(batch_id="RF", status="pending") == []  # geçersiz istek değiştirmedi
        # Yalnız failed → 3 iş pending.
        assert store.retry_failed(batch_id="RF", status="failed", now=110.0) == 3
        assert len(store.list_jobs(batch_id="RF", status="pending")) == 3
        assert len(store.list_jobs(batch_id="RF", status="canceled")) == 2
        # Yalnız canceled → 2 iş pending.
        assert store.retry_failed(batch_id="RF", status="canceled", now=111.0) == 2
        assert len(store.list_jobs(batch_id="RF", status="pending")) == 5
        # Tekrar failed + canceled karışık; "both" ve None aynı davranır.
        again = store.claim(limit=5, worker_id="w2", lease_s=60.0, now=112.0)
        assert len(again) == 5
        assert store.fail(again[0]["id"], lease_token=again[0]["lease_token"], error="x",
                          retry=False, now=113.0) == "failed"
        assert store.cancel_running(again[1]["id"], lease_token=again[1]["lease_token"],
                                    now=113.0) is True
        assert store.retry_failed(batch_id="RF", status="both", now=114.0) == 2
        assert len(store.list_jobs(batch_id="RF", status="pending")) == 2
        assert len(store.list_jobs(batch_id="RF", status="running")) == 3
        # Parti süzgeci olmadan (tüm kuyruk) None → failed+canceled.
        other = store.create_batch(
            [_row("o1", speed=77.0)], def_bundle=_bundle(), batch_id="O", priority=99, now=120.0
        )
        assert other["pending"] == 1
        other_job = store.claim(limit=1, worker_id="w3", lease_s=60.0, now=121.0)[0]
        assert other_job["batch_id"] == "O"
        assert store.fail(other_job["id"], lease_token=other_job["lease_token"], error="x",
                          retry=False, now=122.0) == "failed"
        assert store.retry_failed(now=123.0) == 1
        assert store.get_job(other_job["id"])["status"] == "pending"
        assert store.retry_failed(status="canceled", now=124.0) == 0


# ------------------------------------------------------------- süzgeçler + LIKE


def test_list_and_count_jobs_infra_reused_filters(tmp_path: Path) -> None:
    """infra_failure/reused süzgeçleri list_jobs ve count_jobs'ta aynı; geçersiz değer ValueError."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row(f"j{i}", speed=float(i)) for i in range(4)],
            def_bundle=_bundle(), batch_id="A", now=10.0,
        )
        jobs = store.claim(limit=4, worker_id="w", lease_s=60.0, now=10.0)
        # j0: done normal; j1: done infra_failure; j2: done normal; j3: pending kalır.
        assert store.complete(jobs[0]["id"], lease_token=jobs[0]["lease_token"],
                              summary=_summary("j0"), now=11.0) is True
        assert store.complete(jobs[1]["id"], lease_token=jobs[1]["lease_token"],
                              summary=_summary("j1", "failure", 0.0), now=11.0,
                              infra_failure=True) is True
        assert store.complete(jobs[2]["id"], lease_token=jobs[2]["lease_token"],
                              summary=_summary("j2", "failure", 5.0), now=11.0) is True
        # B: j0 + j2 reuse (done, reused=1), j3 yeni (pending).
        store.create_batch(
            [_row("j0", speed=0.0), _row("j2", speed=2.0), _row("j3", speed=3.0)],
            def_bundle=_bundle(), batch_id="B", reuse=True, now=20.0,
        )
        assert store.count_jobs(reused=True) == 2
        assert store.count_jobs(reused=False) == 5
        assert store.count_jobs(infra_failure=True) == 1
        assert store.count_jobs(infra_failure=False) == 6
        assert store.count_jobs(reused=True, infra_failure=False) == 2
        assert store.count_jobs(reused=False, infra_failure=True) == 1
        assert store.count_jobs(reused=True, infra_failure=True) == 0
        assert {j["batch_id"] for j in store.list_jobs(reused=True)} == {"B"}
        assert len(store.list_jobs(reused=False)) == 5
        infra_jobs = store.list_jobs(infra_failure=True)
        assert len(infra_jobs) == 1 and infra_jobs[0]["scenario_id"] == "j1"
        assert len(store.list_jobs(infra_failure=False)) == 6
        assert len(store.list_jobs(infra_failure=0, reused=0)) == 4
        assert len(store.list_jobs(infra_failure=1, reused=0)) == 1
        assert len(store.list_jobs(batch_id="B", infra_failure=False)) == 3
        # bool değerler de kabul edilir.
        assert store.count_jobs(infra_failure=False, reused=False) == 4
        for bad in (2, -1, "1", 0.5):
            with pytest.raises(ValueError, match="infra_failure"):
                store.list_jobs(infra_failure=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError, match="reused"):
                store.count_jobs(reused=bad)  # type: ignore[arg-type]


def test_list_and_count_jobs_like_escape(tmp_path: Path) -> None:
    """search içindeki %, _, \\ joker değil düz karakter (ESCAPE '\\'); count aynı."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = [
            _row("s-pct", label="100% başarı", speed=1.0),
            _row("s-underscore", label="a_b", speed=2.0),
            _row("s-plain", label="axb", speed=3.0),
            _row("s-backslash", label="c\\d", speed=4.0),
            _row("s-normal", label="normal", speed=5.0),
        ]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="L", now=1.0)
        assert [j["scenario_id"] for j in store.list_jobs(search="%")] == ["s-pct"]
        assert store.count_jobs(search="%") == 1
        assert [j["scenario_id"] for j in store.list_jobs(search="_")] == ["s-underscore"]
        assert store.count_jobs(search="_") == 1
        assert [j["scenario_id"] for j in store.list_jobs(search="\\")] == ["s-backslash"]
        assert store.count_jobs(search="\\") == 1
        assert [j["scenario_id"] for j in store.list_jobs(search="a_b")] == ["s-underscore"]
        assert store.count_jobs(search="a_b") == 1
        assert store.count_jobs(search="a%b") == 0
        assert [j["scenario_id"] for j in store.list_jobs(search="c\\d")] == ["s-backslash"]
        assert store.count_jobs(search="normal") == 1
        assert store.count_jobs(search="100%") == 1
        assert store.count_jobs(search="% başarı") == 1
        # scenario_id üzerinden arama da kaçışlı.
        assert [j["scenario_id"] for j in store.list_jobs(search="s-", order="asc")] == [
            "s-pct", "s-underscore", "s-plain", "s-backslash", "s-normal",
        ]
        assert store.count_jobs(search="s_") == 0


def test_list_jobs_limit_offset_outcome_order_validation(tmp_path: Path) -> None:
    """H18: limit≥1 (ya da None), offset≥0, outcome enum, order asc|desc doğrulanır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row(f"v{i}", speed=float(i)) for i in range(4)],
            def_bundle=_bundle(), batch_id="V", now=1.0,
        )
        jobs = store.claim(limit=4, worker_id="w", lease_s=60.0, now=1.0)
        assert store.complete(jobs[0]["id"], lease_token=jobs[0]["lease_token"],
                              summary=_summary("v0", "failure", 5.0), now=2.0) is True
        for bad_limit in (0, -1, -100, True, False, 1.5, "10"):
            with pytest.raises(ValueError, match="limit"):
                store.list_jobs(limit=bad_limit)  # type: ignore[arg-type]
        for bad_offset in (-1, -5, True, 1.5, "0"):
            with pytest.raises(ValueError, match="offset"):
                store.list_jobs(offset=bad_offset)  # type: ignore[arg-type]
        for bad_order in ("up", "descending", "", None, 1):
            with pytest.raises(ValueError, match="order"):
                store.list_jobs(order=bad_order)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="outcome"):
            store.list_jobs(outcome="bogus")
        with pytest.raises(ValueError, match="outcome"):
            store.count_jobs(outcome="bogus")
        with pytest.raises(ValueError, match="outcome"):
            store.count_jobs(outcome="FULL_SUCCESS")
        # Geçerli çağrılar.
        assert len(store.list_jobs(limit=None)) == 4
        assert len(store.list_jobs(limit=None, offset=2)) == 2
        assert [j["id"] for j in store.list_jobs(order="ASC")] == [j["id"] for j in jobs]
        assert [j["id"] for j in store.list_jobs(order="DESC")] == [
            j["id"] for j in reversed(jobs)
        ]
        assert [j["id"] for j in store.list_jobs(order="asc")] == [j["id"] for j in jobs]
        assert len(store.list_jobs(limit=2, offset=1, order="asc")) == 2
        for outcome in JOB_OUTCOMES:
            assert store.count_jobs(outcome=outcome) == len(
                store.list_jobs(outcome=outcome, limit=None)
            )
        assert store.count_jobs(outcome="failure") == 1
        assert len(store.list_jobs(outcome="failure")) == 1


# ------------------------------------------------------------- H02 / H14: reuse


def test_reuse_skips_infra_failure_and_error_jobs(tmp_path: Path) -> None:
    """H02: reuse yalnız infra_failure=0 ve error IS NULL done işlerden kopyalar."""
    path = tmp_path / "q.sqlite3"
    rows = [_row("r1", speed=1.0), _row("r2", speed=2.0), _row("r3", speed=3.0)]
    with QueueStore(path) as store:
        store.create_batch(rows, def_bundle=_bundle(), batch_id="A", now=10.0)
        jobs = store.claim(limit=3, worker_id="w", lease_s=60.0, now=10.0)
        # r1: infra_failure=1 (watchdog/istisna düşmesi) → reuse edilmemeli.
        assert store.complete(
            jobs[0]["id"], lease_token=jobs[0]["lease_token"],
            summary=_summary("r1", "failure", 0.0), now=20.0, infra_failure=True,
        ) is True
        # r2: normal done, ama error alanı dolu (bozuk/eski kayıt) → reuse edilmemeli.
        assert store.complete(
            jobs[1]["id"], lease_token=jobs[1]["lease_token"],
            summary=_summary("r2"), now=20.0,
        ) is True
        with sqlite3.connect(str(path)) as raw:
            raw.execute("UPDATE jobs SET error = 'elle hata' WHERE id = ?", (jobs[1]["id"],))
            raw.commit()
        # r3: normal done → tek reuse adayı.
        assert store.complete(
            jobs[2]["id"], lease_token=jobs[2]["lease_token"],
            summary=_summary("r3"), now=20.0,
        ) is True
        b = store.create_batch(rows, def_bundle=_bundle(), batch_id="B", reuse=True, now=30.0)
        assert b["reused"] == 1 and b["pending"] == 2 and b["canceled"] == 0
        by_sid = {j["scenario_id"]: j for j in store.list_jobs(batch_id="B")}
        assert by_sid["r1"]["status"] == "pending" and by_sid["r1"]["reused"] is False
        assert by_sid["r2"]["status"] == "pending" and by_sid["r2"]["reused"] is False
        assert by_sid["r3"]["status"] == "done" and by_sid["r3"]["reused"] is True
        assert by_sid["r3"]["infra_failure"] is False and by_sid["r3"]["error"] is None
        # Kopyada infra_failure/error taşınmaz (kaynak r1 infra olsa bile).
        with sqlite3.connect(str(path)) as raw:
            raw.execute(
                "UPDATE jobs SET infra_failure = 0, error = NULL WHERE batch_id = 'A' AND scenario_id = 'r1'"
            )
            raw.commit()
        c = store.create_batch(
            rows[:2], def_bundle=_bundle(), batch_id="C", reuse=True, now=40.0
        )
        assert c["reused"] == 1 and c["pending"] == 1  # r1 artık temiz → reuse; r2 hâlâ error'lu
        c_by_sid = {j["scenario_id"]: j for j in store.list_jobs(batch_id="C")}
        assert c_by_sid["r1"]["reused"] is True and c_by_sid["r1"]["infra_failure"] is False
        assert c_by_sid["r2"]["status"] == "pending"


def test_reuse_rewrites_summary_scenario_id_and_preserves_reasons(tmp_path: Path) -> None:
    """H14: kopya özetin scenario_id'si yeni kimliğe yazılır; failure_reasons korunur; RCA bağlamı eşleşir."""
    from metrics.engine import evaluate

    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row("orig-1", speed=10.0), _row("orig-2", speed=20.0, ftype="engine")],
            def_bundle=_bundle(), batch_id="A", now=10.0,
        )
        jobs = store.claim(limit=2, worker_id="w", lease_s=60.0, now=10.0)
        # orig-1 başarılı, orig-2 arızalı (failure_reasons dolu, failure_reasons_json'a yazılır).
        assert store.complete(
            jobs[0]["id"], lease_token=jobs[0]["lease_token"],
            summary=_summary("orig-1", "full_success", 3.0), now=20.0,
        ) is True
        bad_summary = {
            "scenario_id": "orig-2",
            "tier": 1,
            "outcome": "failure",
            "max_g": 6.5,
            "failure_reasons": ["crash", "hard_landing"],
            "tailstrike": False,
        }
        assert store.complete(
            jobs[1]["id"], lease_token=jobs[1]["lease_token"], summary=bad_summary, now=20.0
        ) is True
        # B: aynı fiziksel senaryolar, farklı scenario_id (scenario_hash id'yi içermez).
        created = store.create_batch(
            [_row("copy-1", speed=10.0), _row("copy-2", speed=20.0, ftype="engine")],
            def_bundle=_bundle(), batch_id="B", reuse=True, now=30.0,
        )
        assert created["reused"] == 2 and created["pending"] == 0
        copy_jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="B", order="asc")}
        assert set(copy_jobs) == {"copy-1", "copy-2"}
        assert all(j["status"] == "done" and j["reused"] for j in copy_jobs.values())
        summaries = store.done_summaries("B")
        assert [s["scenario_id"] for s in summaries] == ["copy-1", "copy-2"]
        assert summaries[1]["failure_reasons"] == ["crash", "hard_landing"]
        assert summaries[1]["outcome"] == "failure" and summaries[1]["max_g"] == pytest.approx(6.5)
        # failure_reasons_json sütunu da korunmuş:
        copy_full = store.get_job(copy_jobs["copy-2"]["id"])
        assert copy_full is not None and copy_full["failure_reasons"] == ["crash", "hard_landing"]
        assert copy_full["summary"]["scenario_id"] == "copy-2"
        assert copy_full["scenario"]["scenario_id"] == "copy-2"
        # RCA bağlamı: done_summaries id'leri scenario_map anahtarlarıyla birebir eşleşir.
        mapping = store.scenario_map("B")
        assert set(mapping) == {s["scenario_id"] for s in summaries} == {"copy-1", "copy-2"}
        assert mapping["copy-2"]["failure"]["type"] == "engine"
        evaluated = evaluate(summaries, 0, scenarios=mapping)
        assert isinstance(evaluated, dict) and "error" not in evaluated
        # Kaynak parti özeti değişmedi.
        assert [s["scenario_id"] for s in store.done_summaries("A")] == ["orig-1", "orig-2"]


# ------------------------------------------------------------- H04 / worker_id


def test_fail_retry_clears_cancel_requested_allows_claim(tmp_path: Path) -> None:
    """H04: request_cancel → fail(retry=True) → pending + cancel_requested=0 → claim alır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row("h1"), _row("h2")], def_bundle=_bundle(), batch_id="H", now=100.0
        )
        j0, j1 = store.claim(limit=2, worker_id="w1", lease_s=30.0, now=100.0)
        assert store.request_cancel(j0["id"], now=101.0) == "cancel_requested"
        assert store.is_cancel_requested(j0["id"]) is True
        assert store.fail(
            j0["id"], lease_token=j0["lease_token"], error="geçici", retry=True, now=102.0
        ) == "pending"
        job = store.get_job(j0["id"])
        assert job is not None and job["status"] == "pending"
        assert job["cancel_requested"] is False
        raw = sqlite3.connect(str(tmp_path / "q.sqlite3"))
        raw.row_factory = sqlite3.Row
        try:
            row = raw.execute("SELECT cancel_requested, worker_id FROM jobs WHERE id = ?",
                              (j0["id"],)).fetchone()
            assert row["cancel_requested"] == 0 and row["worker_id"] is None
        finally:
            raw.close()
        claimed = store.claim(limit=1, worker_id="w2", lease_s=30.0, now=103.0)
        assert [j["id"] for j in claimed] == [j0["id"]]
        assert claimed[0]["attempts"] == 2
        # retry=False olan failed dalı da cancel_requested'ı temizler.
        assert store.request_cancel(j1["id"], now=104.0) == "cancel_requested"
        assert store.fail(
            j1["id"], lease_token=j1["lease_token"], error="kalıcı", retry=False, now=105.0
        ) == "failed"
        j1_job = store.get_job(j1["id"])
        assert j1_job is not None and j1_job["status"] == "failed"
        assert j1_job["cancel_requested"] is False


def test_cancel_and_reclaim_clear_worker_id(tmp_path: Path) -> None:
    """H54: cancel_running, cancel_job ve _reclaim_expired (iptal dalı) worker_id'yi NULL yapar."""
    path = tmp_path / "q.sqlite3"
    with QueueStore(path) as store:
        store.create_batch(
            [_row(f"w{i}", speed=float(i)) for i in range(6)],
            def_bundle=_bundle(), batch_id="W", now=100.0,
        )
        j0, j1, j2, j3, j4 = store.claim(limit=5, worker_id="w1", lease_s=10.0, now=100.0)
        assert all(j["worker_id"] == "w1" for j in (j0, j1, j2, j3, j4))
        # cancel_running → worker_id NULL
        assert store.request_cancel(j0["id"], now=101.0) == "cancel_requested"
        assert store.cancel_running(j0["id"], lease_token=j0["lease_token"], now=102.0) is True
        # cancel_job (pending) → worker_id NULL
        pending_id = store.list_jobs(batch_id="W", status="pending")[0]["id"]
        assert store.cancel_job(pending_id, now=102.0) is True
        # j1: request_cancel + lease expiry → _reclaim_expired iptal dalı
        assert store.request_cancel(j1["id"], now=103.0) == "cancel_requested"
        # j2: lease expiry, attempts < max → pending (worker_id NULL)
        # j3: ikinci deneme sonrası lease expiry → failed
        # j4: running kalır (lease 110'da dolacak ama 111'de hepsi işlenir)
        reclaimed = store.claim(limit=10, worker_id="w2", lease_s=5.0, now=111.0)
        got = {j["id"] for j in reclaimed}
        assert j2["id"] in got  # pending dönüp yeniden sahiplenildi
        rows = {}
        with sqlite3.connect(str(path)) as raw:
            raw.row_factory = sqlite3.Row
            for row in raw.execute("SELECT id, status, worker_id FROM jobs"):
                rows[int(row["id"])] = (str(row["status"]), row["worker_id"])
        assert rows[j0["id"]] == ("canceled", None)
        assert rows[pending_id] == ("canceled", None)
        assert rows[j1["id"]] == ("canceled", None)
        # j2, j3, j4 lease'i dolunca pending'e dönüp aynı claim'de w2 ile yeniden sahiplenildi.
        assert rows[j2["id"]] == ("running", "w2")
        assert rows[j3["id"]] == ("running", "w2")
        assert rows[j4["id"]] == ("running", "w2")
        # _reclaim_expired: doğrudan SQL etkisini izole et (cancel_requested=1 + lease dolmuş).
        with sqlite3.connect(str(path)) as raw:
            raw.execute(
                "UPDATE jobs SET cancel_requested = 1, lease_expires_at = 1.0, worker_id = 'eski' "
                "WHERE id = ?",
                (j2["id"],),
            )
            raw.commit()
        assert store.claim(limit=10, worker_id="w3", lease_s=60.0, now=500.0) == []
        with sqlite3.connect(str(path)) as raw:
            raw.row_factory = sqlite3.Row
            row = raw.execute(
                "SELECT status, worker_id FROM jobs WHERE id = ?", (j2["id"],)
            ).fetchone()
            assert row["status"] == "canceled" and row["worker_id"] is None


# ------------------------------------------------------------- H17: doğrulama


def test_probability_and_cruise_speedup_validation(tmp_path: Path) -> None:
    """H17: probability sonlu ve ≥0; cruise_speedup sonlu ve >0 (NaN/inf reddedilir)."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        for bad in (float("nan"), float("inf"), float("-inf"), -0.5, -1e-9):
            with pytest.raises(ValueError, match="probability"):
                store.create_batch([_row("p1", probability=bad)], def_bundle=_bundle())
        with pytest.raises(TypeError, match="probability"):
            store.create_batch([_row("p1", probability=True)], def_bundle=_bundle())
        with pytest.raises(TypeError, match="probability"):
            store.create_batch([_row("p1", probability="0.5")], def_bundle=_bundle())
        ok = store.create_batch(
            [_row("p0", probability=0), _row("p1", probability=0.25)],
            def_bundle=_bundle(), batch_id="P", now=1.0,
        )
        assert ok["count"] == 2
        probs = {j["scenario_id"]: j["probability"] for j in store.list_jobs(batch_id="P")}
        assert probs == {"p0": 0.0, "p1": 0.25}
        # Geçersiz satır partiyi oluşturmaz (atomik doğrulama).
        with pytest.raises(ValueError, match="probability"):
            store.create_batch(
                [_row("p2", probability=0.1), _row("p3", probability=float("nan"))],
                def_bundle=_bundle(), batch_id="PBOZUK",
            )
        assert store.get_batch("PBOZUK") is None
    for bad_speedup in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0):
        with pytest.raises(ValueError, match="cruise_speedup"):
            normalize_def_bundle(
                {**_bundle(), "options": {"cruise_speedup": bad_speedup}}
            )
    with pytest.raises(TypeError, match="cruise_speedup"):
        normalize_def_bundle({**_bundle(), "options": {"cruise_speedup": True}})
    good = normalize_def_bundle({**_bundle(), "options": {"cruise_speedup": 2}})
    assert good["options"]["cruise_speedup"] == 2.0 and math.isfinite(2.0)


# ------------------------------------------------------------- H52: migration


_LEGACY_JOBS_V1 = """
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
    batch_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    scenario_hash TEXT NOT NULL,
    def_hash TEXT NOT NULL,
    scenario_json TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    probability REAL,
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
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


def _make_legacy_db(path: Path, version: str) -> None:
    """``w6_queue/1`` ya da ``w6_queue/2`` şemasıyla küçük bir kuyruk dosyası kurar."""
    schema = _LEGACY_JOBS_V1
    if version == "w6_queue/2":
        schema = schema.replace(
            "    reused INTEGER NOT NULL DEFAULT 0,\n",
            "    reused INTEGER NOT NULL DEFAULT 0,\n"
            "    cancel_requested INTEGER NOT NULL DEFAULT 0,\n"
            "    infra_failure INTEGER NOT NULL DEFAULT 0,\n",
        )
    scenario = _scenario("legacy-1")
    summary = _summary("legacy-1")
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(schema)
        conn.execute("INSERT INTO meta VALUES ('schema_version', ?)", (version,))
        conn.execute("INSERT INTO meta VALUES ('created_at', '100.0')")
        conn.execute(
            "INSERT INTO batches(batch_id, label, created_at, scenario_count, def_hash, "
            "def_json, options_json, meta_json) VALUES ('OLD', 'eski', 100.0, 2, 'dh', "
            "'{}', '{}', '{}')"
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, outcome, max_g, failure_reasons_json, summary_json, "
            "created_at, started_at, finished_at, updated_at) VALUES ('OLD', 'legacy-1', 'sh1', "
            "'dh', ?, 'done', 1, 2, 'full_success', 3.0, '[]', ?, 100.0, 101.0, 102.0, 102.0)",
            (json.dumps(scenario), json.dumps(summary)),
        )
        conn.execute(
            "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, scenario_json, "
            "status, attempts, max_attempts, created_at, updated_at) VALUES ('OLD', 'legacy-2', "
            "'sh2', 'dh', ?, 'pending', 0, 2, 100.0, 100.0)",
            (json.dumps(_scenario("legacy-2", speed=25.0)),),
        )
        conn.commit()
    finally:
        conn.close()


def _tables(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        conn.close()


def test_migration_v2_to_v3_creates_backup_and_note(tmp_path: Path) -> None:
    """H52: v2→v3 öncesi .bak-2-* yedeği alınır (eski içerik), migration_note dolu; yeniden açılışta yok."""
    path = tmp_path / "queue.sqlite3"
    _make_legacy_db(path, "w6_queue/2")
    assert "audit" not in _tables(path)
    with QueueStore(path) as store:
        assert store.get_meta("schema_version") == QUEUE_SCHEMA_VERSION == "w6_queue/3"
        assert store.migration_note == "w6_queue/2 → w6_queue/3"
        backups = sorted(tmp_path.glob("queue.sqlite3.bak-2-*"))
        assert len(backups) == 1
        assert store.migration_backup_path == str(backups[0])
        # Yedek yükseltme ÖNCESİ durumu taşır: v2 sürümü, audit tablosu yok, satırlar duruyor.
        backup = backups[0]
        assert "audit" not in _tables(backup)
        conn = sqlite3.connect(str(backup))
        try:
            version = conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()[0]
            assert version == "w6_queue/2"
            assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
        finally:
            conn.close()
        # Asıl dosya yükseltildi, veriler korundu.
        assert "audit" in _tables(path)
        assert store.get_job(1)["status"] == "done"
        assert store.count_jobs(batch_id="OLD") == 2
        claimed = store.claim(limit=5, worker_id="w", lease_s=60.0, now=110.0)
        assert [j["scenario_id"] for j in claimed] == ["legacy-2"]
    # Yeniden açılış: migration yok → yeni yedek yok, not None.
    with QueueStore(path) as store:
        assert store.migration_note is None and store.migration_backup_path is None
        assert store.get_meta("schema_version") == "w6_queue/3"
    assert len(sorted(tmp_path.glob("queue.sqlite3.bak-2-*"))) == 1


def test_migration_v1_creates_backup_and_note(tmp_path: Path) -> None:
    """v1→v3: .bak-1-* yedeği + not; yeni kolonlar eklenir."""
    path = tmp_path / "queue.sqlite3"
    _make_legacy_db(path, "w6_queue/1")
    with QueueStore(path) as store:
        assert store.migration_note == "w6_queue/1 → w6_queue/3"
        backups = sorted(tmp_path.glob("queue.sqlite3.bak-1-*"))
        assert len(backups) == 1 and store.migration_backup_path == str(backups[0])
        assert store.get_meta("schema_version") == "w6_queue/3"
        conn = sqlite3.connect(str(backups[0]))
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
            assert "cancel_requested" not in cols and "infra_failure" not in cols
        finally:
            conn.close()
        cols = {row[1] for row in sqlite3.connect(str(path)).execute("PRAGMA table_info(jobs)")}
        assert {"cancel_requested", "infra_failure"} <= cols


def test_future_schema_version_rejected_without_ddl_and_connection_closed(tmp_path: Path) -> None:
    """H52: w6_queue/9 → DDL çalışmadan ValueError; dosyada yeni tablo yok; bağlantı kapalı."""
    path = tmp_path / "gelecek.sqlite3"
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/9')")
        conn.commit()
    finally:
        conn.close()
    assert _tables(path) == {"meta"}
    with pytest.raises(ValueError, match="şeması uyumsuz"):
        QueueStore(path)
    # Hiçbir yeni tablo/indeks oluşmadı (DDL çalışmadı).
    assert _tables(path) == {"meta"}
    conn = sqlite3.connect(str(path))
    try:
        objects = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )]
        assert objects == ["meta"]
    finally:
        conn.close()
    # Bağlantı kapatıldı: Windows'ta açık bağlantı dosya silmeyi engeller.
    path.unlink()
    assert not path.exists()


# ------------------------------------------------------------- bozuk JSON


def test_corrupt_json_is_tolerated_on_read_paths(tmp_path: Path) -> None:
    """D3: bozuk failure_reasons/summary/scenario JSON okuma yollarında çökmez."""
    path = tmp_path / "q.sqlite3"
    with QueueStore(path) as store:
        store.create_batch(
            [_row("c1"), _row("c2"), _row("c3")], def_bundle=_bundle(), batch_id="C", now=1.0
        )
        jobs = store.claim(limit=3, worker_id="w", lease_s=60.0, now=1.0)
        for job in jobs:
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=_summary(job["scenario_id"]),
                now=2.0,
            ) is True
        conn = sqlite3.connect(str(path))
        try:
            # c1: hepsi bozuk; c2: scenario_json dizi (nesne değil), summary bozuk; c3: sağlam.
            conn.execute(
                "UPDATE jobs SET scenario_json = '{bozuk', failure_reasons_json = '{bozuk', "
                "summary_json = 'bozuk' WHERE id = ?", (jobs[0]["id"],)
            )
            conn.execute(
                "UPDATE jobs SET scenario_json = '[1, 2]', failure_reasons_json = '\"metin\"', "
                "summary_json = '[1, 2]' WHERE id = ?", (jobs[1]["id"],)
            )
            conn.execute(
                "UPDATE jobs SET failure_reasons_json = '{\"a\": 1}' WHERE id = ?",
                (jobs[2]["id"],),
            )
            conn.commit()
        finally:
            conn.close()
    with QueueStore(path) as store:
        briefs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="C", order="asc")}
        assert briefs["c1"]["failure_reasons"] == []
        assert briefs["c1"]["scenario_brief"]["profile"] is None
        assert briefs["c1"]["scenario_brief"]["wind_speed_kt"] is None
        assert briefs["c2"]["failure_reasons"] == []
        assert briefs["c2"]["scenario_brief"]["mass_kg"] is None
        assert briefs["c3"]["failure_reasons"] == []
        assert store.count_jobs(batch_id="C") == 3
        full1 = store.get_job(jobs[0]["id"])
        assert full1 is not None and full1["scenario"] == {} and full1["summary"] is None
        full2 = store.get_job(jobs[1]["id"])
        assert full2 is not None and full2["scenario"] == {} and full2["summary"] is None
        full3 = store.get_job(jobs[2]["id"])
        assert full3 is not None and full3["summary"]["scenario_id"] == "c3"
        assert full3["failure_reasons"] == []
        inputs = store.evaluation_inputs("C")
        assert inputs["scenarios"]["c1"] == {} and inputs["scenarios"]["c2"] == {}
        assert inputs["scenarios"]["c3"]["scenario_id"] == "c3"
        assert [s["scenario_id"] for s in inputs["summaries"]] == ["c3"]
        assert inputs["counts"]["done"] == 3 and inputs["counts"]["total"] == 3
        assert [s["scenario_id"] for s in store.done_summaries("C")] == ["c3"]
        assert set(store.scenario_map("C")) == {"c3"}  # bozuk c1 ve dizi c2 atlanır
        # evaluation_aggregates SQL tarafı bozuk JSON'da da çalışır.
        agg = store.evaluation_aggregates("C")
        assert agg is not None and agg["done"] == 3


# ------------------------------------------------------------- audit / batch / job


def test_prune_audit_and_actor_filter(tmp_path: Path) -> None:
    """prune_audit: at < now - gün*86400 silinir; sınır korunur; geçersiz gün ValueError; actor süzgeci."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        day = 86400.0
        now = 10 * day
        store.add_audit("admin", "batch.generate", target="A", now=now - 5 * day)
        store.add_audit("cli", "job.cancel", target="1", now=now - 3 * day)
        store.add_audit("cli", "job.retry", target="2", now=now - 1 * day)
        store.add_audit("engine", "claim", target="3", now=now)
        store.add_audit("cli", "job.retry", target="4", now=now - 2 * day)
        assert [r["target"] for r in store.list_audit(actor="cli")] == ["2", "4", "1"]
        assert [r["target"] for r in store.list_audit(actor="cli", action="job.retry")] == [
            "2", "4",
        ]
        assert store.list_audit(actor="cli", action="claim") == []
        assert store.list_audit(actor="yok") == []
        assert len(store.list_audit(actor="engine")) == 1
        # Sınır: at == cutoff silinmez (at < cutoff).
        assert store.prune_audit(0.0, now=now - 5 * day) == 0  # tam eşit kayıt silinmez
        # 2 günden eski: now-5g ve now-3g silinir; now-2g (tam sınır) ve now kalır.
        removed = store.prune_audit(2.0, now=now)
        assert removed == 2
        left = store.list_audit()
        assert sorted(r["target"] for r in left) == ["2", "3", "4"]
        assert sorted(r["target"] for r in store.list_audit(actor="cli")) == ["2", "4"]
        # 0 gün: now'dan kesin eski olanlar (at < now) silinir.
        assert store.prune_audit(0.0, now=now + 1.0) == 3
        assert store.list_audit() == []
        for bad in (float("nan"), float("inf"), float("-inf"), -1, -0.01, True, "x", None):
            with pytest.raises(ValueError):
                store.prune_audit(bad)  # type: ignore[arg-type]
        # Geçerli NaN olmayan sınırlar hata vermez (boş tablo).
        assert store.prune_audit(0) == 0
        assert store.prune_audit(1.5) == 0


def test_set_batch_notes_and_delete_job(tmp_path: Path) -> None:
    """set_batch_notes mevcut partide günceller (yoksa False); delete_job yalnız terminal işi siler."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(
            [_row(f"d{i}", speed=float(i)) for i in range(5)],
            def_bundle=_bundle(), batch_id="D", notes="ilk", now=10.0,
        )
        assert store.set_batch_notes("D", "yeni not") is True
        batch = store.get_batch("D")
        assert batch is not None and batch["notes"] == "yeni not"
        assert store.set_batch_notes("D", "") is True
        assert store.get_batch("D")["notes"] == ""
        assert store.set_batch_notes("yok", "x") is False
        assert store.list_batches()[0]["notes"] == ""
        jobs = store.claim(limit=4, worker_id="w", lease_s=60.0, now=10.0)
        pending_id = store.list_jobs(batch_id="D", status="pending")[0]["id"]
        # j0 done, j1 failed, j2 canceled, j3 running, d4 pending
        assert store.complete(jobs[0]["id"], lease_token=jobs[0]["lease_token"],
                              summary=_summary("d0"), now=11.0) is True
        assert store.fail(jobs[1]["id"], lease_token=jobs[1]["lease_token"], error="x",
                          retry=False, now=11.0) == "failed"
        assert store.cancel_running(jobs[2]["id"], lease_token=jobs[2]["lease_token"],
                                    now=11.0) is True
        assert store.delete_job(99999) is False
        assert store.delete_job(jobs[3]["id"]) is False  # running
        assert store.delete_job(pending_id) is False  # pending
        assert store.get_job(jobs[3]["id"]) is not None and store.get_job(pending_id) is not None
        assert store.delete_job(jobs[0]["id"]) is True
        assert store.delete_job(jobs[0]["id"]) is False  # artık yok
        assert store.delete_job(jobs[1]["id"]) is True  # failed
        assert store.delete_job(jobs[2]["id"]) is True  # canceled
        assert store.count_jobs(batch_id="D") == 2  # running + pending kaldı
        assert store.count_jobs(batch_id="D", status="done") == 0
        batch_after = store.get_batch("D")
        assert batch_after is not None and batch_after["scenario_count"] == 5
        after = store.list_batches()[0]
        assert after["counts"]["total"] == 2
        assert after["counts"]["running"] == 1 and after["counts"]["pending"] == 1
