"""W7 — ``engine.tools`` yeni komutlar/bayraklar testleri (G01, G02, G06, G07,
G08, G11, G12 + H06, H13, H16, H20).

Kapsam: ``doctor`` (rapor/çıkış kodları/bozuk sözleşme/eksik jsbsim), ``workers``,
``jobs``, ``job cancel/retry``, ``batch cancel/retry-failed/delete/notes``,
``audit`` (listeleme/filtre/dışa aktarma/budama), ``backup``, ``vacuum``,
``set-default-def``, ``--json`` çıktıları, ``older_than_days`` NaN/inf reddi,
``rmtree`` hatasının ``dir_errors`` ile raporlanması, migration bildirim satırı,
``--version`` ve ``EVO_QUEUE``/``EVO_RUNS_DIR`` ortam varsayılanları.
"""

from __future__ import annotations

import csv
import importlib.metadata
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

import engine
import engine.tools as tools_mod
from engine.store import QueueStore, def_bundle_hash, normalize_def_bundle
from engine.tools import (
    backup_queue,
    doctor,
    enqueue_csv,
    enqueue_generated,
    main,
    prune_telemetry,
    purge_batches,
    vacuum_queue,
)
from scenarios.batch import generate_batch, rows_to_csv

_AXES3 = {
    "speeds_kt": [0.0, 10.0, 20.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}


def _bundle(gain: float = 0.4) -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": gain}},
        "options": {"use_twin_commands": True, "cruise_speedup": 1.0},
    }


def _scenario(sid: str, speed: float = 10.0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "wind": {"speed_kt": speed, "direction_deg": 0.0},
        "mass_kg": 9000.0,
        "failure": {"type": "none", "onset_phase": None},
    }


def _row(sid: str, *, speed: float = 10.0, label: str = "") -> dict[str, Any]:
    return {"scenario": _scenario(sid, speed), "label": label, "notes": ""}


def _summary(sid: str, outcome: str = "full_success", max_g: float = 3.0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": 1,
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": [] if outcome == "full_success" else ["crash"],
        "tailstrike": False,
    }


def _json_out(capsys: pytest.CaptureFixture[str]) -> Any:
    captured = capsys.readouterr()
    return json.loads(captured.out)


# --------------------------------------------------------------- doctor (G01)


@pytest.mark.sim
def test_doctor_fresh_queue_json_and_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """doctor: taze ortamda rc 0; tüm kontroller raporda; --json saf JSON; metin Türkçe."""
    q = tmp_path / "q.sqlite3"
    runs = tmp_path / "runs"
    rc = main(["doctor", "--queue", str(q), "--runs-root", str(runs), "--json"])
    assert rc == 0
    report = _json_out(capsys)
    assert report["ok"] is True and report["failed"] == []
    names = {c["name"] for c in report["checks"]}
    assert {
        "python", "jsbsim", "modules", "runs_root", "port", "contracts.schemas",
        "contracts.examples",
    } <= names
    assert "queue" in names  # kuyruk yok → uyarı
    assert any(c["name"] == "queue" and c["status"] == "warn" for c in report["checks"])
    assert report["version"] == engine.__version__
    assert report["queue"] == str(q) and report["runs_root"] == str(runs)
    assert runs.is_dir()
    for check in report["checks"]:
        assert set(check) == {"name", "status", "detail", "hint"}
        assert check["status"] in ("ok", "warn", "fail")
    # Metin çıktısı Türkçe ve rc 0.
    rc = main(["doctor", "--queue", str(q), "--runs-root", str(runs)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Doctor: TAMAM" in out and "[TAMAM] python" in out
    assert "[TAMAM] contracts.schemas" in out and "9 sözleşme şeması" in out
    assert "[TAMAM] contracts.examples" in out
    # Kuyruk şimdi var (stats ile oluşturulmuş olsun): default_def yok → uyarı.
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
    report = doctor(queue_path=q, runs_root=runs)
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["queue.integrity"]["status"] == "ok"
    assert by_name["queue.schema"]["status"] == "ok"
    assert by_name["queue.counts"]["status"] == "ok" and "0 parti" in by_name["queue.counts"]["detail"]
    assert by_name["queue.default_def"]["status"] == "ok"
    assert report["ok"] is True


def test_doctor_flags_future_schema_usage_error_and_contracts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """doctor: bilinmeyen şema → rc 1; kuyruk yolu dizin → rc 2; bozuk sözleşme → fail."""
    bad = tmp_path / "gelecek.sqlite3"
    conn = sqlite3.connect(str(bad))
    try:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/9')")
        conn.commit()
    finally:
        conn.close()
    runs = tmp_path / "runs"
    report = doctor(queue_path=bad, runs_root=runs)
    assert report["ok"] is False
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["queue.schema"]["status"] == "fail"
    assert "w6_queue/9" in by_name["queue.schema"]["detail"]
    rc = main(["doctor", "--queue", str(bad), "--runs-root", str(runs), "--json"])
    assert rc == 1
    payload = _json_out(capsys)
    assert payload["ok"] is False and "queue.schema" in payload["failed"]
    # Kuyruk yolu dizin → kullanım hatası rc 2 + Hata stderr.
    rc = main(["doctor", "--queue", str(tmp_path), "--runs-root", str(runs)])
    assert rc == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and "dizin" in captured.err
    # Bilinmeyen bayrak → argparse rc 2.
    assert main(["doctor", "--bilinmeyen"]) == 2
    # Bozuk sözleşme şeması/örneği: sahte kökte eksik + bozuk JSON → fail.
    fake_root = tmp_path / "sahte_kok"
    (fake_root / "contracts" / "schemas").mkdir(parents=True)
    (fake_root / "contracts" / "examples").mkdir(parents=True)
    (fake_root / "contracts" / "schemas" / "scenario.schema.json").write_text(
        "{bozuk", encoding="utf-8"
    )
    (fake_root / "contracts" / "examples" / "bozuk.example.json").write_text(
        "[bozuk", encoding="utf-8"
    )
    report = doctor(queue_path=tmp_path / "yok.sqlite3", runs_root=runs, root=fake_root)
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["contracts.schemas"]["status"] == "fail"
    assert "eksik" in by_name["contracts.schemas"]["detail"]
    assert "bozuk JSON" in by_name["contracts.schemas"]["detail"]
    assert by_name["contracts.examples"]["status"] == "fail"
    assert report["ok"] is False


def test_doctor_missing_jsbsim_is_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """doctor: jsbsim import edilemezse kritik hata + Türkçe öneri."""
    real_import = tools_mod.importlib.import_module

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "jsbsim":
            raise ImportError("jsbsim yok")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(tools_mod.importlib, "import_module", fake_import)
    report = doctor(
        queue_path=tmp_path / "q.sqlite3", runs_root=tmp_path / "runs", port=1
    )
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["jsbsim"]["status"] == "fail"
    assert "jsbsim" in by_name["jsbsim"]["hint"].lower() or "pip" in by_name["jsbsim"]["hint"]
    assert "jsbsim" in report["failed"] and report["ok"] is False


# --------------------------------------------------------------- workers / jobs


def _seed_jobs(q: Path, now: float = 1000.0) -> dict[str, int]:
    """B1: a1 done full_success, a2 done failure, a3 done failure+infra; B2: b1 failed."""
    with QueueStore(q) as store:
        store.create_batch(
            [_row("a1", speed=10.0), _row("a2", speed=20.0), _row("a3", speed=30.0)],
            def_bundle=_bundle(), batch_id="B1", label="alpha", notes="ilk", now=now,
        )
        store.create_batch(
            [_row("b1", speed=40.0)], def_bundle=_bundle(), batch_id="B2", label="beta",
            now=now,
        )
        claimed = store.claim(limit=4, worker_id="w", lease_s=60.0, now=now)
        by_sid = {j["scenario_id"]: j for j in claimed}
        assert store.complete(
            by_sid["a1"]["id"], lease_token=by_sid["a1"]["lease_token"],
            summary=_summary("a1", "full_success", 3.0), now=now + 1,
        ) is True
        assert store.complete(
            by_sid["a2"]["id"], lease_token=by_sid["a2"]["lease_token"],
            summary=_summary("a2", "failure", 5.0), now=now + 1,
        ) is True
        assert store.complete(
            by_sid["a3"]["id"], lease_token=by_sid["a3"]["lease_token"],
            summary=_summary("a3", "failure", 0.0), now=now + 1, infra_failure=True,
        ) is True
        assert store.fail(
            by_sid["b1"]["id"], lease_token=by_sid["b1"]["lease_token"], error="boom",
            retry=False, now=now + 1,
        ) == "failed"
        return {sid: int(j["id"]) for sid, j in by_sid.items()}


def test_cli_workers_table_and_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """workers: kayıt yok → Türkçe satır; kayıtlı işçi JSON ve tabloda görünür."""
    q = tmp_path / "q.sqlite3"
    assert main(["workers", "--queue", str(q), "--json"]) == 0
    payload = _json_out(capsys)
    assert payload["workers"] == [] and payload["total"] == 0 and payload["stale_s"] == 30.0
    assert main(["workers", "--queue", str(q)]) == 0
    assert "İşçi kaydı yok." in capsys.readouterr().out
    now = time.time()
    with QueueStore(q) as store:
        store.register_worker("w-cli", pid=4242, host="masaustu", info={"pool_mode": "auto"},
                              now=now)
        store.heartbeat_worker("w-cli", status="running", current_job="B1:2 iş", chunks_done=3,
                               jobs_done=5, jobs_failed=1, now=now)
        store.register_worker("w-eski", pid=1, host="h", now=now - 3600.0)
    rc = main(["workers", "--queue", str(q), "--stale-s", "30", "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    workers = {w["worker_id"]: w for w in payload["workers"]}
    assert payload["total"] == 2 and set(workers) == {"w-cli", "w-eski"}
    assert workers["w-cli"]["alive"] is True and workers["w-cli"]["status"] == "running"
    assert workers["w-cli"]["info"] == {"pool_mode": "auto"}
    assert workers["w-eski"]["alive"] is False
    rc = main(["workers", "--queue", str(q), "--stale-s", "30"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "İşçiler: 2 kayıt" in out and "w-cli" in out and "canlı" in out
    assert "w-eski" in out and "bayat" in out
    # Geçersiz --stale-s → rc 2.
    assert main(["workers", "--queue", str(q), "--stale-s", "nan"]) == 2
    assert "Hata:" in capsys.readouterr().err


def test_cli_jobs_filters_paging_and_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """jobs: süzgeçler, sayfalama, sıra, toplam; geçersiz değerler → rc 2."""
    q = tmp_path / "q.sqlite3"
    _seed_jobs(q)
    rc = main(["jobs", "--queue", str(q), "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    assert payload["total"] == 4 and payload["count"] == 4 and len(payload["jobs"]) == 4
    assert payload["order"] == "desc" and payload["limit"] == 50 and payload["offset"] == 0
    assert [j["scenario_id"] for j in payload["jobs"]] == ["b1", "a3", "a2", "a1"]
    assert payload["jobs"][1]["infra_failure"] is True
    # Süzgeçler
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--batch", "B1", "--json"])
    assert payload["total"] == 3
    payload = _call_json(capsys, main, [
        "jobs", "--queue", str(q), "--batch", "B1", "--status", "done", "--outcome", "failure",
        "--json",
    ])
    assert payload["total"] == 2
    assert {j["scenario_id"] for j in payload["jobs"]} == {"a2", "a3"}
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--infra-failure", "1", "--json"])
    assert payload["total"] == 1 and payload["jobs"][0]["scenario_id"] == "a3"
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--infra-failure", "0", "--json"])
    assert payload["total"] == 3
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--reused", "1", "--json"])
    assert payload["total"] == 0 and payload["jobs"] == []
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--reused", "0", "--json"])
    assert payload["total"] == 4
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--search", "a2", "--json"])
    assert payload["total"] == 1 and payload["jobs"][0]["scenario_id"] == "a2"
    payload = _call_json(capsys, main, ["jobs", "--queue", str(q), "--search", "%", "--json"])
    assert payload["total"] == 0  # LIKE kaçışı: joker değil
    # Sayfalama + sıra
    payload = _call_json(capsys, main, [
        "jobs", "--queue", str(q), "--order", "asc", "--limit", "2", "--offset", "1", "--json",
    ])
    assert payload["total"] == 4 and payload["count"] == 2
    assert [j["scenario_id"] for j in payload["jobs"]] == ["a2", "a3"]
    assert payload["order"] == "asc" and payload["limit"] == 2 and payload["offset"] == 1
    # İnsan çıktısı
    assert main(["jobs", "--queue", str(q), "--search", "a2"]) == 0
    out = capsys.readouterr().out
    assert "İşler: 1 / 1" in out and "a2" in out and "outcome failure" in out
    assert main(["jobs", "--queue", str(q), "--search", "yok-boyle"]) == 0
    assert "İş bulunamadı (0 / 0)." in capsys.readouterr().out
    # Geçersiz süzgeç/sayfalama → rc 2 + Hata stderr
    for args in (
        ["--status", "bogus"], ["--outcome", "bogus"], ["--order", "up"],
        ["--limit", "0"], ["--offset", "-1"],
    ):
        rc = main(["jobs", "--queue", str(q), *args])
        assert rc == 2, args
        assert "Hata:" in capsys.readouterr().err


def _call_json(
    capsys: pytest.CaptureFixture[str], fn: Any, argv: list[str]
) -> Any:
    rc = fn(argv)
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    return json.loads(captured.out)


# --------------------------------------------------------------- job / batch


def _audit_actions(q: Path) -> list[tuple[str, str, str]]:
    with QueueStore(q) as store:
        return [(a["actor"], a["action"], a["target"]) for a in store.list_audit(limit=50)]


def test_cli_job_cancel_and_retry_modes_audit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """job cancel/retry: --dry-run değiştirmez/audit yazmaz; --yes uygular + audit cli; uygun değil → 2."""
    q = tmp_path / "q.sqlite3"
    with QueueStore(q) as store:
        store.create_batch(
            [_row("p1", speed=1.0), _row("p2", speed=2.0), _row("p3", speed=3.0),
             _row("p4", speed=4.0)],
            def_bundle=_bundle(), batch_id="J", now=100.0,
        )
        claimed = store.claim(limit=3, worker_id="w", lease_s=60.0, now=100.0)
        ids = {j["scenario_id"]: int(j["id"]) for j in claimed}
        # p1 running kalır, p2 done, p3 failed, p4 pending.
        assert store.complete(
            claimed[1]["id"], lease_token=claimed[1]["lease_token"],
            summary=_summary("p2"), now=101.0,
        ) is True
        assert store.fail(
            claimed[2]["id"], lease_token=claimed[2]["lease_token"], error="boom",
            retry=False, now=101.0,
        ) == "failed"
        pending_id = store.list_jobs(batch_id="J", status="pending")[0]["id"]
        assert store.get_job(pending_id)["scenario_id"] == "p4"
        running_id, done_id, failed_id = ids["p1"], ids["p2"], ids["p3"]
    # Bayraksız / çift bayrak → rc 2
    for argv in (
        ["job", "cancel", "--queue", str(q), "--id", str(pending_id)],
        ["job", "cancel", "--queue", str(q), "--id", str(pending_id), "--dry-run", "--yes"],
        ["job", "retry", "--queue", str(q), "--id", str(failed_id)],
    ):
        assert main(argv) == 2
        assert "Hata:" in capsys.readouterr().err
    # Dry-run: pending iptal edilecek gibi raporlanır, durum ve audit değişmez.
    payload = _call_json(capsys, main, [
        "job", "cancel", "--queue", str(q), "--id", str(pending_id), "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["result"] == "canceled"
    assert payload["previous_status"] == "pending" and payload["ok"] is True
    with QueueStore(q) as store:
        assert store.get_job(pending_id)["status"] == "pending"
    assert _audit_actions(q) == []
    # --yes pending → canceled + audit job.cancel (cli)
    payload = _call_json(capsys, main, [
        "job", "cancel", "--queue", str(q), "--id", str(pending_id), "--yes", "--json",
    ])
    assert payload["dry_run"] is False and payload["result"] == "canceled"
    with QueueStore(q) as store:
        job = store.get_job(pending_id)
        assert job["status"] == "canceled" and job["worker_id"] is None
    assert _audit_actions(q) == [("cli", "job.cancel", f"iş #{pending_id}")]
    # running → cancel_requested
    payload = _call_json(capsys, main, [
        "job", "cancel", "--queue", str(q), "--id", str(running_id), "--yes", "--json",
    ])
    assert payload["result"] == "cancel_requested"
    with QueueStore(q) as store:
        assert store.is_cancel_requested(running_id) is True
    # done iş iptal/retry edilemez; olmayan iş → rc 2.
    for argv in (
        ["job", "cancel", "--queue", str(q), "--id", str(done_id), "--yes"],
        ["job", "cancel", "--queue", str(q), "--id", str(done_id), "--dry-run"],
        ["job", "cancel", "--queue", str(q), "--id", "99999", "--yes"],
        ["job", "retry", "--queue", str(q), "--id", str(done_id), "--yes"],
        ["job", "retry", "--queue", str(q), "--id", "99999", "--dry-run"],
    ):
        assert main(argv) == 2, argv
        assert "Hata:" in capsys.readouterr().err
    # retry dry-run → failed değişmez; --yes → pending + audit job.retry.
    payload = _call_json(capsys, main, [
        "job", "retry", "--queue", str(q), "--id", str(failed_id), "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["result"] == "pending"
    assert payload["previous_status"] == "failed"
    with QueueStore(q) as store:
        assert store.get_job(failed_id)["status"] == "failed"
    payload = _call_json(capsys, main, [
        "job", "retry", "--queue", str(q), "--id", str(failed_id), "--yes", "--json",
    ])
    assert payload["dry_run"] is False and payload["result"] == "pending"
    with QueueStore(q) as store:
        assert store.get_job(failed_id)["status"] == "pending"
    assert ("cli", "job.retry", f"iş #{failed_id}") in _audit_actions(q)
    # İnsan çıktısı (metin).
    rc = main(["job", "cancel", "--queue", str(q), "--id", str(failed_id), "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "İş #" in out and "(deneme)" in out and "pending → canceled" in out


def test_cli_batch_cancel_retry_failed_delete_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """batch cancel/retry-failed/delete/notes: dry-run/--yes, audit cli, çalışan iş engeli."""
    q = tmp_path / "q.sqlite3"
    with QueueStore(q) as store:
        # BC: 3 bekleyen iş (cancel)
        store.create_batch(
            [_row("c1", speed=1.0), _row("c2", speed=2.0), _row("c3", speed=3.0)],
            def_bundle=_bundle(), batch_id="BC", now=100.0,
        )
        # BR: 1 failed, 1 canceled, 1 done, 1 running (retry-failed + delete engeli)
        # Yüksek öncelik: claim önce BR'yi alsın, BC'nin 3 işi bekleyen kalsın.
        store.create_batch(
            [_row(f"r{i}", speed=10.0 + i) for i in range(4)],
            def_bundle=_bundle(), batch_id="BR", priority=100, now=100.0,
        )
        claimed = store.claim(limit=4, worker_id="w", lease_s=600.0, now=100.0)
        assert store.fail(claimed[0]["id"], lease_token=claimed[0]["lease_token"], error="x",
                          retry=False, now=101.0) == "failed"
        assert store.cancel_running(claimed[1]["id"], lease_token=claimed[1]["lease_token"],
                                    now=101.0) is True
        assert store.complete(claimed[2]["id"], lease_token=claimed[2]["lease_token"],
                              summary=_summary(claimed[2]["scenario_id"]), now=101.0) is True
        # BD: 2 iptal edilmiş iş (enqueue=False atomik) — delete adayı
        store.create_batch(
            [_row("d1", speed=21.0), _row("d2", speed=22.0)],
            def_bundle=_bundle(), batch_id="BD", now=100.0, enqueue=False,
        )
    # --- batch cancel
    assert main(["batch", "cancel", "--queue", str(q), "--id", "BC"]) == 2
    assert "Hata:" in capsys.readouterr().err
    payload = _call_json(capsys, main, [
        "batch", "cancel", "--queue", str(q), "--id", "BC", "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["candidate_jobs"] == 3
    with QueueStore(q) as store:
        assert store.count_jobs(batch_id="BC", status="pending") == 3
    payload = _call_json(capsys, main, [
        "batch", "cancel", "--queue", str(q), "--id", "BC", "--yes", "--json",
    ])
    assert payload["dry_run"] is False and payload["canceled"] == 3
    with QueueStore(q) as store:
        assert store.count_jobs(batch_id="BC", status="canceled") == 3
    assert ("cli", "batch.cancel", "BC") in _audit_actions(q)
    assert main(["batch", "cancel", "--queue", str(q), "--id", "yok", "--yes"]) == 2
    assert "bulunamadı" in capsys.readouterr().err
    # --- batch retry-failed (status ayrımı)
    payload = _call_json(capsys, main, [
        "batch", "retry-failed", "--queue", str(q), "--id", "BR", "--status", "failed",
        "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["candidate_jobs"] == 1
    assert payload["status"] == "failed"
    with QueueStore(q) as store:
        assert store.count_jobs(batch_id="BR", status="pending") == 0
    payload = _call_json(capsys, main, [
        "batch", "retry-failed", "--queue", str(q), "--id", "BR", "--status", "failed",
        "--yes", "--json",
    ])
    assert payload["retried"] == 1 and payload["dry_run"] is False
    with QueueStore(q) as store:
        assert store.count_jobs(batch_id="BR", status="pending") == 1
        assert store.count_jobs(batch_id="BR", status="canceled") == 1
    payload = _call_json(capsys, main, [
        "batch", "retry-failed", "--queue", str(q), "--id", "BR", "--status", "canceled",
        "--yes", "--json",
    ])
    assert payload["retried"] == 1
    with QueueStore(q) as store:
        assert store.count_jobs(batch_id="BR", status="pending") == 2
    payload = _call_json(capsys, main, [
        "batch", "retry-failed", "--queue", str(q), "--id", "BR", "--dry-run", "--json",
    ])
    assert payload["candidate_jobs"] == 0  # varsayılan both: failed/canceled kalmadı
    assert ("cli", "batch.retry-failed", "BR") in _audit_actions(q)
    assert main(["batch", "retry-failed", "--queue", str(q), "--id", "BR", "--this"]) == 2
    # --- batch delete: çalışan iş varsa 2; BD silinir.
    assert main(["batch", "delete", "--queue", str(q), "--id", "BR", "--yes"]) == 2
    assert "çalışan iş" in capsys.readouterr().err
    payload = _call_json(capsys, main, [
        "batch", "delete", "--queue", str(q), "--id", "BD", "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["jobs"] == 2
    with QueueStore(q) as store:
        assert store.get_batch("BD") is not None
    payload = _call_json(capsys, main, [
        "batch", "delete", "--queue", str(q), "--id", "BD", "--yes", "--json",
    ])
    assert payload["dry_run"] is False and payload["deleted"] == 2
    with QueueStore(q) as store:
        assert store.get_batch("BD") is None
    assert ("cli", "batch.delete", "BD") in _audit_actions(q)
    assert main(["batch", "delete", "--queue", str(q), "--id", "BD", "--yes"]) == 2
    assert "bulunamadı" in capsys.readouterr().err
    # --- batch notes
    payload = _call_json(capsys, main, [
        "batch", "notes", "--queue", str(q), "--id", "BC", "--notes", "yeni not",
        "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["notes"] == "yeni not"
    assert payload["previous_notes"] == ""
    with QueueStore(q) as store:
        assert store.get_batch("BC")["notes"] == ""
    payload = _call_json(capsys, main, [
        "batch", "notes", "--queue", str(q), "--id", "BC", "--notes", "yeni not", "--yes",
        "--json",
    ])
    assert payload["dry_run"] is False
    with QueueStore(q) as store:
        assert store.get_batch("BC")["notes"] == "yeni not"
    assert ("cli", "batch.notes", "BC") in _audit_actions(q)
    assert main(["batch", "notes", "--queue", str(q), "--id", "yok", "--notes", "x", "--yes"]) == 2
    assert "bulunamadı" in capsys.readouterr().err
    assert main(["batch", "notes", "--queue", str(q), "--id", "BC", "--notes", "x"]) == 2
    assert "Hata:" in capsys.readouterr().err


# --------------------------------------------------------------- audit / G06


def test_cli_audit_list_filter_export_and_prune(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """audit: listeleme/filtre, csv+json dışa aktarma, --older-than-days --yes budama + audit.prune."""
    q = tmp_path / "q.sqlite3"
    now = time.time()
    day = 86400.0
    with QueueStore(q) as store:
        store.add_audit("admin", "batch.generate", target="B1", detail="ilk", now=now - 5 * day)
        store.add_audit("cli", "job.cancel", target="iş #1", detail="canceled", now=now - 2 * day)
        store.add_audit("cli", "job.retry", target="iş #2", detail="pending", now=now)
    payload = _call_json(capsys, main, ["audit", "--queue", str(q), "--json"])
    assert payload["count"] == 3 and len(payload["entries"]) == 3
    assert [e["action"] for e in payload["entries"]] == ["job.retry", "job.cancel", "batch.generate"]
    assert payload["entries"][0] == {
        "id": 3, "at": pytest.approx(now), "actor": "cli", "action": "job.retry",
        "target": "iş #2", "detail": "pending",
    }
    payload = _call_json(capsys, main, ["audit", "--queue", str(q), "--actor", "cli", "--json"])
    assert payload["count"] == 2 and {e["actor"] for e in payload["entries"]} == {"cli"}
    payload = _call_json(capsys, main, [
        "audit", "--queue", str(q), "--action", "job.cancel", "--actor", "cli", "--json",
    ])
    assert payload["count"] == 1 and payload["entries"][0]["target"] == "iş #1"
    payload = _call_json(capsys, main, ["audit", "--queue", str(q), "--limit", "1", "--json"])
    assert payload["count"] == 1 and payload["entries"][0]["action"] == "job.retry"
    assert payload["entries"][0]["id"] == 3
    # Metin listeleme
    assert main(["audit", "--queue", str(q)]) == 0
    out = capsys.readouterr().out
    assert "Denetim kayıtları: 3 kayıt" in out and "job.retry" in out and "hedef iş #2" in out
    # Dışa aktarma: JSON
    json_out = tmp_path / "denetim" / "audit.json"
    payload = _call_json(capsys, main, [
        "audit", "--queue", str(q), "--export", str(json_out), "--json",
    ])
    assert payload["exported"] == 3 and payload["export"] == str(json_out)
    exported = json.loads(json_out.read_text(encoding="utf-8"))
    assert [e["action"] for e in exported] == ["job.retry", "job.cancel", "batch.generate"]
    # Dışa aktarma: CSV (filtreli)
    csv_out = tmp_path / "denetim" / "audit.csv"
    payload = _call_json(capsys, main, [
        "audit", "--queue", str(q), "--actor", "cli", "--export", str(csv_out), "--json",
    ])
    assert payload["exported"] == 2
    with csv_out.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["id", "at", "actor", "action", "target", "detail"]
    assert len(rows) == 3 and rows[1][2] == "cli" and rows[2][3] == "job.cancel"
    assert main(["audit", "--queue", str(q), "--export", str(tmp_path / "x.txt")]) == 2
    assert ".csv" in capsys.readouterr().err
    # Budama: --yes yoksa rc 2; aday sayısı basılır; eski kayıt silinir, audit.prune yazılır.
    rc = main(["audit", "--queue", str(q), "--older-than-days", "3"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "--yes" in err
    with QueueStore(q) as store:
        assert len(store.list_audit()) == 3  # değişmedi
    rc = main(["audit", "--queue", str(q), "--older-than-days", "3", "--yes"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 aday kayıt" in out and "1 kayıt silindi" in out
    with QueueStore(q) as store:
        actions = [a["action"] for a in store.list_audit()]
    assert actions[0] == "audit.prune" and "batch.generate" not in actions
    assert "job.cancel" in actions and "job.retry" in actions
    # JSON budama + NaN eşik reddi.
    payload = _call_json(capsys, main, [
        "audit", "--queue", str(q), "--older-than-days", "0", "--yes", "--json",
    ])
    assert payload["ok"] is True and payload["pruned"] >= 2
    assert payload["candidates"] >= 2
    assert main(["audit", "--queue", str(q), "--older-than-days", "nan", "--yes"]) == 2
    assert "sonlu" in capsys.readouterr().err
    assert main(["audit", "--queue", str(q), "--older-than-days", "inf", "--yes"]) == 2
    assert "sonlu" in capsys.readouterr().err
    assert main(["audit", "--queue", str(q), "--older-than-days", "-1", "--yes"]) == 2
    assert "Hata:" in capsys.readouterr().err
    assert main(["audit", "--queue", str(q), "--older-than-days", "1", "--export",
                 str(json_out), "--yes"]) == 2
    assert "birlikte" in capsys.readouterr().err
    # Boş listede metin.
    with QueueStore(q) as store:
        store.prune_audit(0, now=time.time() + 10.0)
    assert main(["audit", "--queue", str(q)]) == 0
    assert "Denetim kaydı yok." in capsys.readouterr().out


# --------------------------------------------------------------- backup / vacuum


def test_cli_backup_copies_queue_atomically(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """backup: Connection.backup ile DIR/queue-<ts>.sqlite3; içerik kopyalanır; hata → rc 2."""
    q = tmp_path / "q.sqlite3"
    _seed_jobs(q)
    out_dir = tmp_path / "yedek"
    rc = main(["backup", "--queue", str(q), "--out", str(out_dir), "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    dest = Path(payload["out"])
    assert dest.is_file() and dest.parent == out_dir
    assert dest.name.startswith("queue-") and dest.name.endswith(".sqlite3")
    assert len(dest.name) == len("queue-YYYYmmdd-HHMMSS.sqlite3")
    assert payload["size_bytes"] == dest.stat().st_size and payload["size_bytes"] > 0
    assert payload["source"] == str(q)
    with QueueStore(dest) as copied:
        assert copied.count_jobs() == 4
        assert copied.count_jobs(batch_id="B1") == 3
    # İkinci yedek aynı saniyede çakışmaz (farklı ad).
    second = backup_queue(q, out_dir, now=1_700_000_000.0)
    third = backup_queue(q, out_dir, now=1_700_000_000.0)
    assert second["out"] != third["out"]
    assert second["out"].endswith("queue-20231114-221320.sqlite3")
    # İnsan çıktısı
    rc = main(["backup", "--queue", str(q), "--out", str(out_dir)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Yedek alındı:" in out and "bayt" in out
    # Hatalar → rc 2
    assert main(["backup", "--queue", str(tmp_path / "yok.sqlite3"), "--out", str(out_dir)]) == 2
    assert "bulunamadı" in capsys.readouterr().err
    blocker = tmp_path / "dosya"
    blocker.write_text("x", encoding="utf-8")
    assert main(["backup", "--queue", str(q), "--out", str(blocker)]) == 2
    assert "Hata:" in capsys.readouterr().err
    assert main(["backup", "--queue", str(q)]) == 2  # --out zorunlu
    capsys.readouterr()


def test_cli_vacuum_dry_run_and_apply(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """vacuum: --dry-run değiştirmez; --yes VACUUM sonrası boyut + audit queue.vacuum."""
    q = tmp_path / "q.sqlite3"
    _seed_jobs(q)
    with QueueStore(q) as store:
        # Şişir: büyük bir parti ekle, sonra sil → boş sayfalar VACUUM ile geri kazanılır.
        store.create_batch(
            [_row(f"b{i}", speed=float(i)) for i in range(150)],
            def_bundle=_bundle(), batch_id="SISIK", now=1000.0, enqueue=False,
        )
        store.delete_batch("SISIK")
    size_before = q.stat().st_size
    payload = _call_json(capsys, main, ["vacuum", "--queue", str(q), "--dry-run", "--json"])
    assert payload["dry_run"] is True and payload["vacuumed"] is False
    assert payload["before_bytes"] == payload["after_bytes"] == size_before
    assert payload["freed_bytes"] == 0
    assert q.stat().st_size == size_before
    payload = _call_json(capsys, main, ["vacuum", "--queue", str(q), "--yes", "--json"])
    assert payload["dry_run"] is False and payload["vacuumed"] is True
    assert payload["before_bytes"] == size_before
    assert payload["after_bytes"] == q.stat().st_size
    assert payload["freed_bytes"] == payload["before_bytes"] - payload["after_bytes"]
    assert payload["freed_bytes"] >= 0
    with QueueStore(q) as store:
        entries = store.list_audit(action="queue.vacuum")
        assert len(entries) == 1 and entries[0]["actor"] == "cli"
        assert store.count_jobs() == 4  # veriler korunur
    # Metin çıktısı
    assert main(["vacuum", "--queue", str(q), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "VACUUM (deneme):" in out and "--yes" in out
    assert main(["vacuum", "--queue", str(q), "--yes"]) == 0
    out = capsys.readouterr().out
    assert "VACUUM:" in out and "önce" in out and "sonra" in out and "kazanç" in out
    # Hatalar
    assert main(["vacuum", "--queue", str(q)]) == 2
    assert "--dry-run" in capsys.readouterr().err
    assert main(["vacuum", "--queue", str(q), "--dry-run", "--yes"]) == 2
    assert "birlikte" in capsys.readouterr().err
    assert main(["vacuum", "--queue", str(tmp_path / "yok.sqlite3"), "--dry-run"]) == 2
    assert "bulunamadı" in capsys.readouterr().err
    # Fonksiyon: dry_run değeri korunur; geçersiz dosya sqlite hatası.
    direct = vacuum_queue(q, dry_run=True)
    assert direct["dry_run"] is True and direct["vacuumed"] is False
    not_db = tmp_path / "notdb.sqlite3"
    not_db.write_bytes(b"bu bir sqlite dosyasi degil" * 100)
    with pytest.raises(sqlite3.Error):
        vacuum_queue(not_db, dry_run=False)


# --------------------------------------------------------------- set-default-def


def test_cli_set_default_def_dry_run_apply_and_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """set-default-def: dosyalardan paket kurar, doğrular; dry-run yazmaz; --yes kaydeder + audit."""
    q = tmp_path / "q.sqlite3"
    ap = {"name": "cli_pid", "gains": {"fw_throttle_kp": 0.7}}
    ac = {"aircraft_id": "ozel-ucak", "geometry": {"wingspan_m": 10.5}}
    ap_file = tmp_path / "ap.json"
    ac_file = tmp_path / "ac.json"
    ap_file.write_text(json.dumps(ap), encoding="utf-8")
    ac_file.write_text(json.dumps(ac), encoding="utf-8")
    # Bayraksız → rc 2
    assert main([
        "set-default-def", "--queue", str(q), "--autopilot-def", str(ap_file),
    ]) == 2
    assert "Hata:" in capsys.readouterr().err
    # Dry-run: dosyalar doğrulanır, kuyruğa yazılmaz.
    payload = _call_json(capsys, main, [
        "set-default-def", "--queue", str(q), "--autopilot-def", str(ap_file),
        "--aircraft-def", str(ac_file), "--options", '{"cruise_speedup": 2.0}',
        "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["saved"] is False
    expected_bundle = normalize_def_bundle({
        "aircraft_def": ac, "autopilot_def": ap,
        "options": {"use_twin_commands": True, "cruise_speedup": 2.0},
    })
    assert payload["def_hash"] == def_bundle_hash(expected_bundle)
    assert payload["options"] == {"use_twin_commands": True, "cruise_speedup": 2.0}
    assert payload["aircraft_id"] == "ozel-ucak" and payload["autopilot_name"] == "cli_pid"
    with QueueStore(q) as store:
        assert store.get_default_def() is None
        assert store.list_audit() == []
    # --yes: kaydedilir + audit default_def.set; ikinci çağrıda aircraft/options korunur.
    payload = _call_json(capsys, main, [
        "set-default-def", "--queue", str(q), "--autopilot-def", str(ap_file),
        "--aircraft-def", str(ac_file), "--options", '{"cruise_speedup": 2.0}', "--yes",
        "--json",
    ])
    assert payload["dry_run"] is False and payload["saved"] is True
    with QueueStore(q) as store:
        stored = store.get_default_def()
        assert stored is not None
        assert stored["autopilot_def"] == ap and stored["aircraft_def"] == ac
        assert stored["options"] == {"use_twin_commands": True, "cruise_speedup": 2.0}
        audit = store.list_audit(action="default_def.set")
        assert len(audit) == 1 and audit[0]["actor"] == "cli"
    # Yalnız autopilot dosyası + options: mevcut aircraft/options tabanı korunur.
    payload = _call_json(capsys, main, [
        "set-default-def", "--queue", str(q), "--autopilot-def", str(ap_file),
        "--options", '{"use_twin_commands": false}', "--yes", "--json",
    ])
    assert payload["aircraft_id"] == "ozel-ucak"
    assert payload["options"] == {"use_twin_commands": False, "cruise_speedup": 2.0}
    # Metin çıktısı
    assert main([
        "set-default-def", "--queue", str(q), "--autopilot-def", str(ap_file), "--dry-run",
    ]) == 0
    out = capsys.readouterr().out
    assert "Varsayılan tanım paketi (deneme):" in out and "def_hash" in out
    # Hata yolları → rc 2 + Hata stderr
    broken = tmp_path / "bozuk.json"
    broken.write_text("{bozuk", encoding="utf-8")
    bad_cases = [
        ["--autopilot-def", str(tmp_path / "yok.json"), "--yes"],
        ["--autopilot-def", str(broken), "--yes"],
        ["--autopilot-def", str(ap_file), "--options", "{bozuk", "--yes"],
        ["--autopilot-def", str(ap_file), "--options", "[1, 2]", "--yes"],
        ["--autopilot-def", str(ap_file), "--options", '{"bilinmeyen": 1}', "--yes"],
        ["--autopilot-def", str(ap_file), "--options", '{"cruise_speedup": NaN}', "--yes"],
        ["--autopilot-def", str(ap_file), "--options", '{"cruise_speedup": 0}', "--yes"],
        ["--autopilot-def", str(ap_file), "--aircraft-def", str(tmp_path / "yok.json"), "--yes"],
    ]
    for extra in bad_cases:
        assert main(["set-default-def", "--queue", str(q), *extra]) == 2, extra
        assert "Hata:" in capsys.readouterr().err
    # Boş autopilot bloğu normalize hatası → rc 2
    empty_ap = tmp_path / "bos.json"
    empty_ap.write_text("{}", encoding="utf-8")
    assert main(["set-default-def", "--queue", str(q), "--autopilot-def", str(empty_ap),
                 "--yes"]) == 2
    assert "autopilot_def" in capsys.readouterr().err


# --------------------------------------------------------------- --json / H13


def test_cli_enqueue_json_and_atomic_no_enqueue_with_reuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """enqueue-csv/enqueue-generate --json + H13: enqueue=False atomik, reuse done kalır."""
    q = tmp_path / "q.sqlite3"
    rows = generate_batch(_AXES3, seed=42)
    csv_file = tmp_path / "rows.csv"
    csv_file.write_text(rows_to_csv(rows), encoding="utf-8")
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
    # enqueue-csv --json
    payload = _call_json(capsys, main, [
        "enqueue-csv", "--queue", str(q), "--csv", str(csv_file), "--label", "json-csv",
        "--json",
    ])
    assert payload["count"] == 3 and payload["pending"] == 3 and payload["reused"] == 0
    assert payload["canceled"] == 0 and payload["enqueued"] is True
    assert payload["total_rows"] == 3 and payload["invalid"] == 0 and payload["errors"] == []
    assert payload["label"] == "json-csv" and payload["batch_id"].startswith("b")
    # H13: ayrı cancel_batch çağrılmaz (çağrılırsa patlar).
    with QueueStore(q) as store:
        def _boom(*a: Any, **k: Any) -> int:
            raise AssertionError("cancel_batch çağrılmamalı")
        monkeypatch.setattr(QueueStore, "cancel_batch", _boom)
        res = enqueue_csv(store, rows_to_csv(rows), label="atomik", enqueue=False, reuse=False,
                          def_bundle=_bundle())
        assert res["pending"] == 0 and res["canceled"] == 3 and res["reused"] == 0
        assert len(store.list_jobs(batch_id=res["batch_id"], status="canceled")) == 3
        assert store.list_jobs(batch_id=res["batch_id"], status="pending") == []
        gen = enqueue_generated(store, label="atomik-gen", preset="small", enqueue=False,
                                reuse=False, def_bundle=_bundle())
        assert gen["pending"] == 0 and gen["canceled"] == 72 and gen["reused"] == 0
        assert len(store.list_jobs(batch_id=gen["batch_id"], status="canceled")) == 72
        monkeypatch.undo()
    # İlk partiyi tamamen bitir → reuse adayı.
    with QueueStore(q) as store:
        claimed = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
        assert len(claimed) == 3
        for job in claimed:
            assert store.complete(job["id"], lease_token=job["lease_token"],
                                  summary=_summary(job["scenario_id"]), now=2.0) is True
    # --no-enqueue + reuse: hepsi done kopyası → canceled 0, pending 0, reused 3.
    payload = _call_json(capsys, main, [
        "enqueue-csv", "--queue", str(q), "--csv", str(csv_file), "--label", "reuse-done",
        "--no-enqueue", "--json",
    ])
    assert payload["pending"] == 0 and payload["reused"] == 3 and payload["canceled"] == 0
    assert payload["enqueued"] is False
    with QueueStore(q) as store:
        jobs = store.list_jobs(batch_id=payload["batch_id"], order="asc")
        assert [j["status"] for j in jobs] == ["done"] * 3
        assert all(j["reused"] for j in jobs)
    # --no-enqueue + --no-reuse: yeni işler canceled.
    payload = _call_json(capsys, main, [
        "enqueue-csv", "--queue", str(q), "--csv", str(csv_file), "--label", "taze-iptal",
        "--no-enqueue", "--no-reuse", "--json",
    ])
    assert payload["pending"] == 0 and payload["reused"] == 0 and payload["canceled"] == 3
    assert payload["enqueued"] is False
    with QueueStore(q) as store:
        jobs = store.list_jobs(batch_id=payload["batch_id"])
        assert [j["status"] for j in jobs] == ["canceled"] * 3
        # Parti oluşturma anındaki zaman damgası atomik: finished_at == created_at.
        assert all(j["finished_at"] is not None for j in jobs)
    # enqueue-generate --json (pending + --no-enqueue)
    payload = _call_json(capsys, main, [
        "enqueue-generate", "--queue", str(q), "--label", "gen-json", "--preset", "small",
        "--no-reuse", "--json",
    ])
    assert payload["count"] == 72 and payload["pending"] == 72 and payload["canceled"] == 0
    assert payload["reused"] == 0 and payload["estimate"]["total"] == 72
    assert payload["label"] == "gen-json" and payload["enqueued"] is True
    payload = _call_json(capsys, main, [
        "enqueue-generate", "--queue", str(q), "--label", "gen-iptal", "--preset", "small",
        "--no-enqueue", "--no-reuse", "--json",
    ])
    assert payload["pending"] == 0 and payload["canceled"] == 72 and payload["enqueued"] is False
    with QueueStore(q) as store:
        # atomik (3) + atomik-gen (72) + taze-iptal (3) + gen-iptal (72)
        assert store.count_jobs(status="canceled") == 3 + 72 + 3 + 72
    # İnsan çıktısı --no-enqueue hâlâ "kuyruğa alınmadı" içerir.
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "metin", "--preset", "small",
        "--no-enqueue", "--no-reuse",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "0 bekleyen" in out and "72 iptal" in out and "kuyruğa alınmadı" in out


def test_cli_purge_and_prune_telemetry_json_and_nan_threshold(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """H16: NaN/inf/negatif eşik reddedilir (CLI rc 2 + dosyalar korunur); --json özet."""
    now = time.time()
    day = 86400.0
    q = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(q) as store:
        store.create_batch(
            [_row("e1", speed=1.0), _row("e2", speed=2.0)],
            def_bundle=_bundle(), batch_id="eski", now=now - 10 * day, enqueue=False,
        )
        store.create_batch(
            [_row("n1", speed=3.0)], def_bundle=_bundle(), batch_id="taze",
            now=now - day, enqueue=False,
        )
    (runs_root / "eski").mkdir(parents=True)
    (runs_root / "eski" / "x.txt").write_text("x", encoding="utf-8")
    telemetry = runs_root / "B1" / "telemetry"
    telemetry.mkdir(parents=True)
    old_csv = telemetry / "old.csv"
    old_result = telemetry / "old.flight_result.json"
    fresh_result = telemetry / "fresh.flight_result.json"
    summary = telemetry / "summary.json"
    for path, age in ((old_csv, 10 * day), (old_result, 10 * day), (summary, 10 * day),
                      (fresh_result, day)):
        path.write_bytes(b"x" * 100)
        os.utime(path, (now - age, now - age))
    # --- NaN/inf/negatif eşikler: hem fonksiyon hem CLI reddeder, hiçbir şey silinmez.
    with QueueStore(q) as store:
        for bad in (float("nan"), float("inf"), float("-inf"), -1.0):
            with pytest.raises(ValueError):
                purge_batches(store, older_than_days=bad, runs_root=runs_root, dry_run=False,
                              now=now)
            with pytest.raises(ValueError):
                prune_telemetry(runs_root, older_than_days=bad, dry_run=False, now=now)
        assert store.get_batch("eski") is not None
    assert old_csv.is_file() and old_result.is_file() and (runs_root / "eski").is_dir()
    for bad_text in ("nan", "inf", "-inf", "-1"):
        rc = main([
            "purge", "--queue", str(q), f"--older-than-days={bad_text}",
            "--runs-root", str(runs_root), "--yes",
        ])
        assert rc == 2
        assert "Hata:" in capsys.readouterr().err
        rc = main([
            "prune-telemetry", "--runs-root", str(runs_root), f"--older-than-days={bad_text}",
            "--yes",
        ])
        assert rc == 2
        assert "Hata:" in capsys.readouterr().err
    with QueueStore(q) as store:
        assert store.get_batch("eski") is not None and store.get_batch("taze") is not None
    assert old_csv.is_file() and old_result.is_file()
    # --- prune-telemetry --dry-run --json: .csv ve .flight_result.json aday; summary/taze değil.
    payload = _call_json(capsys, main, [
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5",
        "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True and payload["deleted"] == []
    assert sorted(Path(p).name for p in payload["candidates"]) == [
        "old.csv", "old.flight_result.json",
    ]
    assert payload["freed_bytes"] == 200
    assert old_csv.is_file() and old_result.is_file()
    # --yes --json siler; summary.json ve taze flight_result kalır.
    payload = _call_json(capsys, main, [
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5",
        "--yes", "--json",
    ])
    assert payload["dry_run"] is False and len(payload["deleted"]) == 2
    assert not old_csv.exists() and not old_result.exists()
    assert summary.is_file() and fresh_result.is_file()
    # --- purge --dry-run --json / --yes --json
    payload = _call_json(capsys, main, [
        "purge", "--queue", str(q), "--older-than-days", "5", "--runs-root", str(runs_root),
        "--dry-run", "--json",
    ])
    assert payload["dry_run"] is True
    assert [c["batch_id"] for c in payload["candidates"]] == ["eski"]
    assert payload["deleted"] == [] and payload["removed_dirs"] == []
    assert payload["dir_errors"] == []
    assert (runs_root / "eski").is_dir()
    payload = _call_json(capsys, main, [
        "purge", "--queue", str(q), "--older-than-days", "5", "--runs-root", str(runs_root),
        "--yes", "--json",
    ])
    assert payload["dry_run"] is False and payload["deleted"] == ["eski"]
    assert payload["removed_dirs"] == [str(runs_root / "eski")]
    assert payload["dir_errors"] == []
    assert not (runs_root / "eski").exists()
    with QueueStore(q) as store:
        assert store.get_batch("eski") is None and store.get_batch("taze") is not None


def test_purge_rmtree_error_reported_in_dir_errors_and_cli_continues(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """H20: rmtree OSError → dir_errors; döngü devam eder; DB silinir; CLI hata sayısını basar."""
    now = time.time()
    day = 86400.0
    q = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(q) as store:
        for bid, speed in (("era", 1.0), ("erb", 2.0), ("erc", 3.0)):
            store.create_batch(
                [_row(f"{bid}-1", speed=speed)], def_bundle=_bundle(), batch_id=bid,
                now=now - 10 * day, enqueue=False,
            )
            (runs_root / bid).mkdir(parents=True)
            (runs_root / bid / "dosya.txt").write_text(bid, encoding="utf-8")
    real_rmtree = tools_mod.shutil.rmtree

    def flaky_rmtree(target: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(target).name == "era":
            raise PermissionError("dosya kilitli")
        return real_rmtree(target, *args, **kwargs)

    monkeypatch.setattr(tools_mod.shutil, "rmtree", flaky_rmtree)
    with QueueStore(q) as store:
        result = purge_batches(
            store, older_than_days=5, runs_root=runs_root, dry_run=False, now=now
        )
        assert sorted(result["deleted"]) == ["era", "erb", "erc"]
        assert sorted(result["removed_dirs"]) == sorted(
            [str(runs_root / "erb"), str(runs_root / "erc")]
        )
        assert len(result["dir_errors"]) == 1
        err = result["dir_errors"][0]
        assert err["path"] == str(runs_root / "era")
        assert "PermissionError" in err["error"] and "kilitli" in err["error"]
        # DB silinmiş olsa bile rapor açık: era DB'de yok, dizin diskte yetim kaldı.
        assert store.get_batch("era") is None
        assert (runs_root / "era").is_dir()
        assert not (runs_root / "erb").exists() and not (runs_root / "erc").exists()
    # CLI: hata sayısı ve dizin satırı basılır; kalan adaylar işlenir.
    with QueueStore(q) as store:
        store.create_batch(
            [_row("cl1", speed=11.0)], def_bundle=_bundle(), batch_id="era",
            now=now - 10 * day, enqueue=False,
        )
        store.create_batch(
            [_row("cl2", speed=12.0)], def_bundle=_bundle(), batch_id="erb",
            now=now - 10 * day, enqueue=False,
        )
        (runs_root / "era").mkdir(parents=True, exist_ok=True)
        (runs_root / "erb").mkdir(parents=True, exist_ok=True)
    rc = main([
        "purge", "--queue", str(q), "--older-than-days", "5", "--runs-root", str(runs_root),
        "--yes",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "2 aday parti · 2 parti silindi · 1 koşum dizini kaldırıldı · 1 dizin hatası" in out
    assert "dizin silinemedi:" in out and "era" in out and "PermissionError" in out
    assert not (runs_root / "erb").exists() and (runs_root / "era").is_dir()


# --------------------------------------------------------------- migration / sürüm


_LEGACY_V2_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE batches (
    batch_id TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'generated', created_at REAL NOT NULL, seed INTEGER,
    mode TEXT, axes_json TEXT, scenario_count INTEGER NOT NULL, def_hash TEXT NOT NULL,
    def_json TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '{}',
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL, scenario_id TEXT NOT NULL,
    scenario_hash TEXT NOT NULL, def_hash TEXT NOT NULL, scenario_json TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', probability REAL,
    priority INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 2,
    lease_token TEXT, lease_expires_at REAL, worker_id TEXT,
    available_at REAL NOT NULL DEFAULT 0, error TEXT, reused INTEGER NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0, infra_failure INTEGER NOT NULL DEFAULT 0,
    outcome TEXT, max_g REAL, failure_reasons_json TEXT, summary_json TEXT, wall_s REAL,
    run_dir TEXT, created_at REAL NOT NULL, started_at REAL, finished_at REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE workers (
    worker_id TEXT PRIMARY KEY, pid INTEGER, host TEXT, started_at REAL, heartbeat_at REAL,
    status TEXT NOT NULL DEFAULT 'idle', current_job TEXT,
    chunks_done INTEGER NOT NULL DEFAULT 0, jobs_done INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0, info TEXT
);
"""


def _make_v2_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_LEGACY_V2_SCHEMA)
        conn.execute("INSERT INTO meta VALUES ('schema_version', 'w6_queue/2')")
        conn.execute("INSERT INTO meta VALUES ('created_at', '100.0')")
        conn.commit()
    finally:
        conn.close()


def test_stats_reports_migration_line_and_backup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """G11: migration olan kuyrukta stats metin satırı + .bak yedeği; --json saf JSON + not."""
    q = tmp_path / "q.sqlite3"
    _make_v2_db(q)
    rc = main(["stats", "--queue", str(q)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Kuyruk w6_queue/2 → w6_queue/3 yükseltildi (yedek: " in out
    backups = sorted(tmp_path.glob("q.sqlite3.bak-2-*"))
    assert len(backups) == 1 and str(backups[0]) in out
    assert "şema w6_queue/3" in out
    assert "altyapı hatası 0" in out and "en eski bekleyen -" in out
    # İkinci açılışta migration satırı yok.
    assert main(["stats", "--queue", str(q)]) == 0
    assert "yükseltildi" not in capsys.readouterr().out
    # --json: saf JSON (ek satır yok) ve migration notu alanı.
    q2 = tmp_path / "q2.sqlite3"
    _make_v2_db(q2)
    rc = main(["stats", "--queue", str(q2), "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    assert payload["schema_version"] == "w6_queue/3"
    assert "w6_queue/2 → w6_queue/3" in payload["migration_note"]
    assert payload["counts"]["total"] == 0
    # Diğer metin komutları da migration satırını basar (ör. jobs).
    q3 = tmp_path / "q3.sqlite3"
    _make_v2_db(q3)
    assert main(["jobs", "--queue", str(q3)]) == 0
    assert "yükseltildi" in capsys.readouterr().out


def test_cli_version_and_env_defaults(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """G07: --version → 'engine.tools <sürüm>'; __version__ paket meta verisinden."""
    rc = main(["--version"])
    assert rc == 0
    out = capsys.readouterr().out.strip()
    assert out == f"engine.tools {engine.__version__}"
    try:
        expected_version = importlib.metadata.version("evo-plane")
    except importlib.metadata.PackageNotFoundError:
        expected_version = "0.0.0"
    assert engine.__version__ == expected_version
    assert isinstance(engine.__version__, str) and engine.__version__
    # G12: ortam değişkeni yokken eski sabitler.
    monkeypatch.delenv("EVO_QUEUE", raising=False)
    monkeypatch.delenv("EVO_RUNS_DIR", raising=False)
    assert engine.env_queue_default() == "artifacts/w6_queue/queue.sqlite3"
    assert engine.env_runs_default() == "artifacts/w6_runs"
    # Boş değer yok sayılır.
    monkeypatch.setenv("EVO_QUEUE", "   ")
    assert engine.env_queue_default() == "artifacts/w6_queue/queue.sqlite3"
    # Ortam değişkenleri CLI varsayılanlarını belirler.
    env_q = tmp_path / "envq.sqlite3"
    env_runs = tmp_path / "envruns"
    monkeypatch.setenv("EVO_QUEUE", str(env_q))
    monkeypatch.setenv("EVO_RUNS_DIR", str(env_runs))
    assert engine.env_queue_default() == str(env_q)
    assert engine.env_runs_default() == str(env_runs)
    rc = main(["stats", "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    assert payload["path"] == str(env_q) and env_q.is_file()
    telemetry = env_runs / "B1" / "telemetry"
    telemetry.mkdir(parents=True)
    old = telemetry / "old.csv"
    old.write_bytes(b"x" * 10)
    now = time.time()
    os.utime(old, (now - 10 * 86400.0, now - 10 * 86400.0))
    rc = main(["prune-telemetry", "--older-than-days", "5", "--dry-run", "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    assert payload["runs_root"] == str(env_runs)
    assert payload["candidates"] == [str(old)]
    rc = main(["jobs", "--json"])
    assert rc == 0
    payload = _json_out(capsys)
    assert payload["total"] == 0
    # --queue açıkça verilirse ortam değişkenini ezer.
    other_q = tmp_path / "other.sqlite3"
    rc = main(["stats", "--queue", str(other_q), "--json"])
    assert rc == 0
    assert _json_out(capsys)["path"] == str(other_q)


def test_stats_human_includes_extra_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """G11: stats insan çıktısı infra_failures, oldest_pending_age_s, avg_max_g, avg_wall_s, done_last_60s içerir."""
    q = tmp_path / "q.sqlite3"
    now = time.time()
    with QueueStore(q) as store:
        store.create_batch(
            [_row("s1", speed=1.0), _row("s2", speed=2.0), _row("s3", speed=3.0)],
            def_bundle=_bundle(), batch_id="S", now=now - 120.0,
        )
        claimed = store.claim(limit=2, worker_id="w", lease_s=600.0, now=now - 120.0)
        assert store.complete(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"],
            summary=_summary("s1", "full_success", 4.0), wall_s=2.5, now=now - 10.0,
        ) is True
        assert store.complete(
            claimed[1]["id"], lease_token=claimed[1]["lease_token"],
            summary=_summary("s2", "failure", 0.0), wall_s=6.0, now=now - 10.0,
            infra_failure=True,
        ) is True
    assert main(["stats", "--queue", str(q)]) == 0
    out = capsys.readouterr().out
    assert "altyapı hatası 1" in out
    assert "ort. max_g 2.00 G" in out
    assert "ort. süre 4.2 sn" in out  # (2.5 + 6.0) / 2
    assert "son 60 sn 2" in out
    assert "en eski bekleyen" in out and " sn" in out
    assert "iş/dk" in out and "canlı işçi" in out