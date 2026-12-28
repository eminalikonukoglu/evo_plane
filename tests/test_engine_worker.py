"""W6 — Motor işçisi (``engine.worker``) testleri (sahte runner ile, gerçek uçuş yok).

Kapsam: kuyruğu boşaltma (drain), parti tanım/seçeneklerinin runner'a geçmesi,
özet dosyalarının yazılması, runner istisnasında retry, eksik özet, geçersiz
özet, karışık partilerin gruplanması, ``--max-chunks``/``--idle-exit``, süresi
dolmuş lease kurtarma, telemetri dizini ve CLI (boş kuyruk). W6.1: uzun koşuda
kalp atışı thread'i, kooperatif iptal (runner öncesi/sonrası), telemetri
politikaları (all/failed/first/none/gzip), altyapı hatası tespiti. W6.2:
yaşlanma (``aging_s``), üstel geri çekilme (``retry_max_delay_s``), chunk-içi
bisect retry (``isolate_runner_errors`` / ``--no-isolate``), iptal edilen işin
telemetrisinin silinmesi, kalıcı işçi havuzu (``_PersistentPoolRunner`` /
``pool_mode``). W6.3: otomatik telemetri yaş politikası
(``telemetry_retention_days`` / ``--telemetry-retention-days``) ve parça-içi
kooperatif iptal gözcüsü (``cancel_poll_s`` / ``--cancel-poll``).
"""

from __future__ import annotations

import copy
import gzip
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import engine.worker as worker_mod
from engine.store import QueueStore
from engine.worker import (
    _PersistentPoolRunner,
    _process_group,
    _retry_backoff,
    _run_isolated,
    main,
    run_worker,
    safe_name,
)
from scenarios.batch import generate_batch

_AXES5 = {
    "speeds_kt": [0.0, 10.0, 20.0, 30.0, 40.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}
_AXES4 = {
    "speeds_kt": [0.0, 10.0, 20.0, 30.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine", "flap_gear", "cg_shift", "sensor_noise"],
}


def _bundle(gain: float = 0.4, *, twins: bool = True, speedup: float = 1.0) -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": gain}},
        "options": {"use_twin_commands": twins, "cruise_speedup": speedup},
    }


class FakeRunner:
    """Deterministik sahte koşumcu: çağrıları kaydeder, flight_summary üretir."""

    def __init__(
        self,
        *,
        raise_times: int = 0,
        missing: set[str] | None = None,
        bad_outcome_for: str | None = None,
        max_g: float = 3.25,
        sleep_s: float = 0.0,
        on_run: Callable[[list[dict[str, Any]]], None] | None = None,
        summary_overrides: dict[str, dict[str, Any]] | None = None,
        poison: set[str] | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.raise_times = raise_times
        self.missing = set(missing or ())
        self.bad_outcome_for = bad_outcome_for
        self.max_g = max_g
        self.sleep_s = sleep_s
        self.on_run = on_run
        self.poison = set(poison or ())
        self.close_calls = 0
        self.summary_overrides = {
            sid: dict(fields) for sid, fields in (summary_overrides or {}).items()
        }

    def close(self) -> None:
        """``run_worker`` çıkışında ``close`` çağrıldığını doğrulamak için."""
        self.close_calls += 1

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        *,
        telemetry_dir: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Path | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append(
            {
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "aircraft_xml_path": aircraft_xml_path,
                "autopilot_def": copy.deepcopy(autopilot_def),
                "telemetry_dir": None if telemetry_dir is None else str(telemetry_dir),
                "use_twin_commands": use_twin_commands,
                "cruise_speedup": cruise_speedup,
                "cancel_dir": None if cancel_dir is None else str(cancel_dir),
            }
        )
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        if self.on_run is not None:
            self.on_run(scenarios)
        poisoned = [s["scenario_id"] for s in scenarios if s["scenario_id"] in self.poison]
        if poisoned:
            raise RuntimeError(f"zehir senaryo: {poisoned[0]}")
        if self.raise_times > 0:
            self.raise_times -= 1
            raise RuntimeError("geçici motor arızası")
        out: list[dict[str, Any]] = []
        for scenario in scenarios:
            sid = scenario["scenario_id"]
            if sid in self.missing:
                continue
            outcome = "full_success" if scenario["failure"]["type"] == "none" else "failure"
            if self.bad_outcome_for == sid:
                outcome = "???"
            summary: dict[str, Any] = {
                "scenario_id": sid,
                "tier": 1,
                "outcome": outcome,
                "max_g": self.max_g if outcome == "full_success" else self.max_g + 1.5,
                "failure_reasons": [] if outcome == "full_success" else ["crash"],
                "tailstrike": False,
            }
            override = self.summary_overrides.get(sid)
            if override:
                summary.update(override)
            if telemetry_dir is not None:
                telemetry_dir.mkdir(parents=True, exist_ok=True)
                (telemetry_dir / f"{safe_name(sid)}.csv").write_text(
                    f"t,{sid}\n0,0\n1,1\n", encoding="utf-8"
                )
            out.append(summary)
        return out


def _fake_clock(start: float = 1000.0) -> tuple[Any, Any, list[float]]:
    state = [float(start)]

    def clock() -> float:
        return state[0]

    def sleep(seconds: float) -> None:
        state[0] += float(seconds)

    return clock, sleep, state


# ------------------------------------------------------------------ temel akış


def test_worker_drains_queue_writes_summaries_and_passes_batch_definition(tmp_path: Path) -> None:
    """Drain: 5 iş / chunk 2 → 3 çağrı; tanım+seçenekler runner'a geçer; dosya+DB+worker yazılır."""
    runs_root = tmp_path / "runs"
    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=42)
        created = store.create_batch(rows, def_bundle=_bundle(gain=0.77, twins=False, speedup=2.0),
                                     label="drain", batch_id="B1", now=100.0)
        fake = FakeRunner()
        result = run_worker(
            store, worker_id="test-w", runner=fake, chunk=2, once=True, runs_root=runs_root,
            progress=lines.append, host="testhost",
        )
        assert result["chunks"] == 3 and result["jobs_done"] == 5 and result["jobs_failed"] == 0
        assert result["reason"] == "drained" and result["worker_id"] == "test-w"
        assert [len(c["scenario_ids"]) for c in fake.calls] == [2, 2, 1]
        assert [len(c["scenario_ids"]) for c in fake.calls] == [2, 2, 1]
        for call in fake.calls:
            assert call["aircraft_xml_path"] == ""
            assert call["autopilot_def"] == {"name": "px4_twin", "gains": {"fw_throttle_kp": 0.77}}
            assert call["use_twin_commands"] is False
            assert call["cruise_speedup"] == pytest.approx(2.0)
            assert call["telemetry_dir"] is None
        flat_ids = [sid for call in fake.calls for sid in call["scenario_ids"]]
        assert flat_ids == [r.scenario_id for r in rows]

        jobs = store.list_jobs(batch_id="B1", order="asc")
        assert all(j["status"] == "done" and j["outcome"] == "full_success" for j in jobs)
        assert all(j["max_g"] == pytest.approx(3.25) for j in jobs)
        assert all(j["worker_id"] == "test-w" and j["attempts"] == 1 for j in jobs)
        assert all(j["reused"] is False and j["failure_reasons"] == [] for j in jobs)
        batch_dir = runs_root / "B1"
        for job, row in zip(jobs, rows, strict=True):
            assert Path(store.get_job(job["id"])["run_dir"]) == batch_dir
            summary_file = batch_dir / "summaries" / f"{row.scenario_id}.json"
            assert summary_file.is_file()
            on_disk = json.loads(summary_file.read_text(encoding="utf-8"))
            assert on_disk["scenario_id"] == row.scenario_id and on_disk["outcome"] == "full_success"
            assert on_disk["max_g"] == pytest.approx(3.25)
            assert store.get_job(job["id"])["summary"] == on_disk
        workers = store.list_workers(now=100.0 + 10_000.0)
        assert len(workers) == 1
        entry = workers[0]
        assert entry["worker_id"] == "test-w" and entry["status"] == "stopped"
        assert entry["chunks_done"] == 3 and entry["jobs_done"] == 5 and entry["jobs_failed"] == 0
        assert entry["alive"] is False and entry["host"] == "testhost"
        assert entry["info"]["workers"] == 1 and entry["info"]["chunk"] == 2
        joined = "\n".join(lines)
        assert "motor başladı" in joined and "motor durdu (drained)" in joined and "parça #3" in joined
        assert created["count"] == 5


def test_worker_telemetry_flag_creates_telemetry_dir(tmp_path: Path) -> None:
    """``telemetry=True`` → runner'a ``runs/<batch>/telemetry`` dizini verilir ve oluşturulur."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=1)[:2], def_bundle=_bundle(), batch_id="T1", now=1.0)
        fake = FakeRunner()
        run_worker(store, runner=fake, chunk=5, once=True, runs_root=runs_root, telemetry=True)
        expected = runs_root / "T1" / "telemetry"
        assert fake.calls[0]["telemetry_dir"] == str(expected)
        assert expected.is_dir()


# ------------------------------------------------------------- hata / retry yolları


def test_worker_retries_after_runner_exception_then_succeeds(tmp_path: Path) -> None:
    """Bisect izolasyonu: ilk turda grup+iki yarı da patlar (3 çağrı) → işler pending; 2. turda tamamlanır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=2)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="R1", now=1.0)
        fake = FakeRunner(raise_times=3)  # grup + sol yarı + sağ yarı (tekil) patlar
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=0.0)
        assert result["chunks"] == 2 and result["jobs_done"] == 2 and result["jobs_failed"] == 2
        ids = [r.scenario_id for r in rows]
        assert [c["scenario_ids"] for c in fake.calls] == [
            ids, [ids[0]], [ids[1]], ids
        ]
        jobs = store.list_jobs(batch_id="R1", order="asc")
        assert all(j["status"] == "done" and j["attempts"] == 2 and j["error"] is None for j in jobs)
        assert fake.close_calls == 1


def test_worker_isolate_disabled_restores_group_retry_behavior(tmp_path: Path) -> None:
    """``isolate_runner_errors=False``: grup istisnası tüm işleri dener (eski davranış, bisect yok)."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=2)[:2], def_bundle=_bundle(),
                           batch_id="RN", now=1.0)
        fake = FakeRunner(raise_times=1)
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=0.0, isolate_runner_errors=False)
        assert result["chunks"] == 2 and result["jobs_done"] == 2 and result["jobs_failed"] == 2
        assert len(fake.calls) == 2  # ilk çağrı grup olarak patlar, ikinci çağrı grup olarak başarır
        assert fake.calls[0]["scenario_ids"] == fake.calls[1]["scenario_ids"]
        assert len(fake.calls[0]["scenario_ids"]) == 2
        jobs = store.list_jobs(batch_id="RN", order="asc")
        assert all(j["status"] == "done" and j["attempts"] == 2 for j in jobs)


def test_worker_poison_scenario_isolated_others_done(tmp_path: Path) -> None:
    """Zehir senaryo chunk-içi bisect ile izole edilir: diğerleri ``done``, zehir 2 denemede ``failed``."""
    runs_root = tmp_path / "runs"
    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=30)[:3]
        ids = [r.scenario_id for r in rows]
        poison = ids[1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="PZ", now=1.0)
        fake = FakeRunner(poison={poison})
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root,
                            retry_delay_s=0.0, progress=lines.append)
        assert result["chunks"] == 2 and result["jobs_done"] == 2 and result["jobs_failed"] == 2
        # 1. tur: grup(3) → [s0] ok → [s1,s2] patlar → [s1] patlar → [s2] ok; 2. tur: [s1] patlar.
        assert [c["scenario_ids"] for c in fake.calls] == [
            ids, [ids[0]], ids[1:], [ids[1]], [ids[2]], [ids[1]]
        ]
        jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="PZ")}
        assert jobs[ids[0]]["status"] == "done" and jobs[ids[0]]["outcome"] == "full_success"
        assert jobs[ids[2]]["status"] == "done" and jobs[ids[2]]["outcome"] == "full_success"
        bad = jobs[poison]
        assert bad["status"] == "failed" and bad["attempts"] == 2
        assert bad["error"] == f"runner hatası: RuntimeError: zehir senaryo: {poison}"
        assert (runs_root / "PZ" / "summaries" / f"{ids[0]}.json").is_file()
        assert (runs_root / "PZ" / "summaries" / f"{ids[2]}.json").is_file()
        assert not (runs_root / "PZ" / "summaries" / f"{poison}.json").exists()
        joined = "\n".join(lines)
        assert "2 tamam, 0 iptal, 1 hata·tekrar" in joined
        assert f"HATA: RuntimeError: zehir senaryo: {poison}" in joined


def test_run_isolated_bisect_and_error_map_units() -> None:
    """``_run_isolated``: bisect sırası, tekil hata metni, isolate=False yükseltir, seçenekler geçer."""
    rows = [{"scenario_id": f"s{i}", "failure": {"type": "none"}} for i in range(4)]
    fake = FakeRunner(poison={"s1"})
    summaries, errors = _run_isolated(
        fake, rows, "", {"name": "ap"}, telemetry_dir=None, use_twin_commands=True,
        cruise_speedup=1.5,
    )
    assert [s["scenario_id"] for s in summaries] == ["s0", "s2", "s3"]
    assert errors == {"s1": "RuntimeError: zehir senaryo: s1"}
    assert [c["scenario_ids"] for c in fake.calls] == [
        ["s0", "s1", "s2", "s3"], ["s0", "s1"], ["s0"], ["s1"], ["s2", "s3"]
    ]
    assert all(
        c["use_twin_commands"] is True and c["cruise_speedup"] == pytest.approx(1.5)
        for c in fake.calls
    )
    # Tekil senaryo: tek çağrı, errors[sid].
    single = FakeRunner(poison={"s0"})
    summaries, errors = _run_isolated(single, [rows[0]], "", {"name": "ap"})
    assert summaries == [] and errors == {"s0": "RuntimeError: zehir senaryo: s0"}
    assert len(single.calls) == 1
    # isolate=False: istisna yükselir (eski davranış).
    plain = FakeRunner(poison={"s0"})
    with pytest.raises(RuntimeError, match="zehir senaryo: s0"):
        _run_isolated(plain, rows, "", {"name": "ap"}, isolate=False)
    assert len(plain.calls) == 1
    # Boş liste runner'a gitmez.
    empty = FakeRunner()
    assert _run_isolated(empty, [], "", {"name": "ap"}) == ([], {})
    assert empty.calls == []


def test_process_group_reports_first_isolated_error(tmp_path: Path) -> None:
    """``_process_group``: tekil hatalar ``error`` alanında ilk hata metni; işler retry'a düşer."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=31)[:3]
        ids = [r.scenario_id for r in rows]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="PG", now=1.0)
        jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
        batch = store.get_batch("PG")
        assert batch is not None
        fake = FakeRunner(poison={ids[1], ids[2]})
        result = _process_group(
            store, runner=fake, worker_id="w", jobs=jobs, batch=batch,
            runs_root=tmp_path / "runs", telemetry=False, lease_s=60.0, retry_delay_s=0.0,
            clock=time.time,
        )
        assert result["done"] == 1 and result["failed"] == 2 and result["canceled"] == 0
        assert result["error"] == f"RuntimeError: zehir senaryo: {ids[1]}"
        by_sid = {j["scenario_id"]: j for j in store.list_jobs(batch_id="PG")}
        assert by_sid[ids[0]]["status"] == "done"
        assert by_sid[ids[1]]["status"] == "pending" and by_sid[ids[1]]["attempts"] == 1
        assert by_sid[ids[1]]["error"] == f"runner hatası: RuntimeError: zehir senaryo: {ids[1]}"
        assert by_sid[ids[2]]["status"] == "pending"
        # Hata yokken error alanı None.
        rows2 = generate_batch(_AXES5, seed=32)[:1]
        store.create_batch(rows2, def_bundle=_bundle(), batch_id="PG2", now=2.0, reuse=False)
        jobs2 = store.claim(limit=10, worker_id="w", lease_s=60.0, now=2.0)
        batch2 = store.get_batch("PG2")
        assert batch2 is not None
        ok = _process_group(
            store, runner=FakeRunner(), worker_id="w", jobs=jobs2, batch=batch2,
            runs_root=tmp_path / "runs", telemetry=False, lease_s=60.0, retry_delay_s=0.0,
            clock=time.time,
        )
        assert ok["done"] == 1 and ok["error"] is None


def test_worker_once_waits_for_delayed_retry_with_fake_clock(tmp_path: Path) -> None:
    """``once`` gecikmeli (retry_delay) bekleyen iş varken çıkmaz; sanal saatle bekler."""
    clock, sleep, state = _fake_clock(1000.0)
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=2)[:1], def_bundle=_bundle(), batch_id="D1", now=1.0)
        fake = FakeRunner(raise_times=1)
        result = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=5.0, poll_s=1.0, clock=clock, sleep=sleep)
        assert result["reason"] == "drained" and result["jobs_done"] == 1 and result["jobs_failed"] == 1
        assert len(fake.calls) == 2
        assert state[0] >= 1005.0  # gecikme sanal saatte aşıldı
        job = store.list_jobs(batch_id="D1")[0]
        assert job["status"] == "done" and job["attempts"] == 2


def test_worker_missing_summary_retries_then_fails(tmp_path: Path) -> None:
    """Runner bir senaryo için özet döndürmezse: 2 deneme sonunda failed, diğeri done."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=3)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="M1", now=1.0)
        fake = FakeRunner(missing={rows[1].scenario_id})
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=0.0)
        assert result["jobs_done"] == 1 and result["jobs_failed"] == 2 and result["chunks"] == 2
        jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="M1")}
        assert jobs[rows[0].scenario_id]["status"] == "done"
        missing_job = jobs[rows[1].scenario_id]
        assert missing_job["status"] == "failed" and missing_job["attempts"] == 2
        assert "döndürmedi" in (missing_job["error"] or "")
        assert not (tmp_path / "runs" / "M1" / "summaries" / f"{rows[1].scenario_id}.json").exists()
        st = store.stats()
        assert st["counts"]["failed"] == 1 and st["counts"]["done"] == 1


def test_worker_invalid_summary_marks_failed_without_retry(tmp_path: Path) -> None:
    """Geçersiz outcome'lu özet → complete reddeder; iş retry'sız failed olur."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=4)[:1]
        sid = rows[0].scenario_id
        store.create_batch(rows, def_bundle=_bundle(), batch_id="X1", now=1.0)
        fake = FakeRunner(bad_outcome_for=sid)
        result = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=0.0)
        assert result["jobs_done"] == 0 and result["jobs_failed"] == 1 and result["chunks"] == 1
        job = store.list_jobs(batch_id="X1")[0]
        assert job["status"] == "failed" and job["attempts"] == 1
        assert "geçersiz flight_summary" in (job["error"] or "")


# ------------------------------------------------------------- gruplama / çıkışlar


def test_worker_groups_mixed_batches_by_definition(tmp_path: Path) -> None:
    """Tek chunk'ta iki parti: her parti kendi tanım/seçenekleriyle ayrı çağrıda koşar."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows_a = generate_batch(_AXES5, seed=5)[:2]
        rows_b = generate_batch({**_AXES5, "failure_types": ["engine"]}, seed=6)[:2]
        store.create_batch(rows_a, def_bundle=_bundle(gain=0.4, twins=True, speedup=1.0),
                           batch_id="PA", now=1.0)
        store.create_batch(rows_b, def_bundle=_bundle(gain=0.8, twins=False, speedup=1.5),
                           batch_id="PB", now=2.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=tmp_path / "runs")
        assert result["chunks"] == 1 and result["jobs_done"] == 4 and result["jobs_failed"] == 0
        assert len(fake.calls) == 2
        call_a, call_b = fake.calls
        assert call_a["autopilot_def"]["gains"]["fw_throttle_kp"] == pytest.approx(0.4)
        assert call_a["use_twin_commands"] is True and call_a["cruise_speedup"] == pytest.approx(1.0)
        assert call_b["autopilot_def"]["gains"]["fw_throttle_kp"] == pytest.approx(0.8)
        assert call_b["use_twin_commands"] is False and call_b["cruise_speedup"] == pytest.approx(1.5)
        assert set(call_a["scenario_ids"]) == {r.scenario_id for r in rows_a}
        assert set(call_b["scenario_ids"]) == {r.scenario_id for r in rows_b}
        for batch_id in ("PA", "PB"):
            assert (tmp_path / "runs" / batch_id / "summaries").is_dir()
        outcomes = {j["scenario_id"]: j["outcome"] for j in store.list_jobs()}
        assert outcomes[rows_a[0].scenario_id] == "full_success"
        assert outcomes[rows_b[0].scenario_id] == "failure"


def test_worker_max_chunks_drain_empty_queue_and_idle_exit(tmp_path: Path) -> None:
    """``--once`` boş kuyrukta hemen çıkar; ``max_chunks`` kalanı bekletir; ``idle_exit`` sanal saatle."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        fake = FakeRunner()
        idle = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                          worker_id="bos")
        assert idle["chunks"] == 0 and idle["reason"] == "drained" and fake.calls == []
        assert store.list_workers(now=1e12)[0]["worker_id"] == "bos"

        store.create_batch(generate_batch(_AXES5, seed=7)[:3], def_bundle=_bundle(), batch_id="K1", now=1.0)
        capped = run_worker(store, runner=fake, chunk=1, once=False, max_chunks=2,
                            runs_root=tmp_path / "runs", worker_id="kapali")
        assert capped["chunks"] == 2 and capped["jobs_done"] == 2 and capped["reason"] == "max_chunks"
        assert store.stats()["counts"]["pending"] == 1

        # idle_exit: kalan 1 işi başka bir "engine" almış gibi boşalt, sonra sanal saatle bekle.
        store.claim(limit=5, worker_id="baska", lease_s=9999.0)
        clock, sleep, state = _fake_clock(500.0)
        exited = run_worker(store, runner=fake, chunk=5, once=False, idle_exit_s=2.0, poll_s=0.5,
                            clock=clock, sleep=sleep, runs_root=tmp_path / "runs", worker_id="bos2")
        assert exited["chunks"] == 0 and exited["reason"] == "idle_exit"
        assert state[0] == pytest.approx(502.0)  # 4 × 0.5 sn uyku; 502.0'da 2.0 sn eşiği doldu


def test_worker_recovers_expired_lease_and_invalid_args(tmp_path: Path) -> None:
    """Ölü işçinin lease'i dolmuş işi yeni engine devralır (attempts +1); chunk<1 hata."""
    import time

    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=8)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="L1", now=1.0)
        dead = store.claim(limit=1, worker_id="olu", lease_s=5.0, now=time.time() - 100.0)
        assert len(dead) == 1 and dead[0]["attempts"] == 1
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                            worker_id="diri")
        assert result["jobs_done"] == 1
        job = store.list_jobs(batch_id="L1")[0]
        assert job["status"] == "done" and job["attempts"] == 2 and job["worker_id"] == "diri"
        with pytest.raises(ValueError, match="chunk"):
            run_worker(store, runner=fake, chunk=0)
        with pytest.raises(ValueError, match="birlikte"):
            run_worker(store, runner=fake, runner_factory=lambda: fake)


# ------------------------------------------------- W6.1: heartbeat / iptal / telemetri / altyapı


def _telemetry_files(runs_root: Path, batch_id: str) -> list[str]:
    directory = runs_root / batch_id / "telemetry"
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir() if p.is_file())


def test_worker_heartbeat_thread_keeps_long_chunk_alive(tmp_path: Path) -> None:
    """Uzun runner çağrısında daemon kalp atışı thread'i işçiyi ``alive`` tutar; bitince durur."""
    queue_path = tmp_path / "q.sqlite3"
    observations: list[dict[str, Any]] = []
    with QueueStore(queue_path) as store:
        store.create_batch(generate_batch(_AXES5, seed=11)[:1], def_bundle=_bundle(),
                           batch_id="HB", now=100.0)

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            # Thread'in ilk atışını bekle (yavaş diskte 0.02 sn'lik atış gecikebilir);
            # atış gelince yaş taze ve alive olmalı.
            time.sleep(0.05)
            baseline: float | None = None
            deadline = time.time() + 10.0
            while time.time() < deadline:
                observed = store.list_workers(now=time.time(), stale_s=0.5)[0]
                if baseline is None:
                    baseline = float(observed["heartbeat_at"])
                elif float(observed["heartbeat_at"]) > baseline:
                    observations.append(observed)
                    break
                time.sleep(0.01)

        fake = FakeRunner(on_run=on_run)
        result = run_worker(
            store, worker_id="hb-w", runner=fake, chunk=5, once=True,
            runs_root=tmp_path / "runs", heartbeat_interval_s=0.02,
        )
        assert result["jobs_done"] == 1
        assert len(observations) == 1
        obs = observations[0]
        assert obs["worker_id"] == "hb-w" and obs["status"] == "running"
        assert obs["alive"] is True
        assert obs["heartbeat_age_s"] <= 0.5
        assert obs["current_job"] == "HB:1 iş"
        # touch_worker sayaçlara dokunmadı.
        assert obs["chunks_done"] == 0 and obs["jobs_done"] == 0 and obs["jobs_failed"] == 0
        # Chunk bitince thread durduruldu: stop_worker sonrası kalp atışı geri yazılmaz.
        stopped = store.list_workers(now=time.time())[0]
        assert stopped["status"] == "stopped" and stopped["alive"] is False
        heartbeat_after = stopped["heartbeat_at"]
        time.sleep(0.06)
        after = store.list_workers(now=time.time())[0]
        assert after["status"] == "stopped"
        assert after["heartbeat_at"] == heartbeat_after


def test_worker_heartbeat_disabled_with_zero_interval(tmp_path: Path) -> None:
    """``heartbeat_interval_s <= 0`` → thread yok; chunk süresince kalp atışı bayatlar."""
    observations: list[dict[str, Any]] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=15)[:1], def_bundle=_bundle(),
                           batch_id="H0", now=100.0)

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            observations.extend(store.list_workers(now=time.time(), stale_s=0.1))

        fake = FakeRunner(sleep_s=0.25, on_run=on_run)
        result = run_worker(
            store, worker_id="h0-w", runner=fake, chunk=5, once=True,
            runs_root=tmp_path / "runs", heartbeat_interval_s=0.0,
        )
        assert result["jobs_done"] == 1
        assert len(observations) == 1
        assert observations[0]["alive"] is False
        assert observations[0]["heartbeat_age_s"] >= 0.2


def test_worker_cancels_requested_job_after_runner_returns(tmp_path: Path) -> None:
    """Runner çalışırken iptal istenen iş canceled olur (özet yazılmaz); diğeri done."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES5, seed=12)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="CC", now=1.0)
        job_list = store.list_jobs(batch_id="CC", order="asc")
        cancel_target = job_list[1]

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            with QueueStore(queue_path) as other:
                outcome = other.request_cancel(cancel_target["id"], now=time.time())
                assert outcome == "cancel_requested"

        lines: list[str] = []
        fake = FakeRunner(on_run=on_run)
        result = run_worker(
            store, runner=fake, chunk=10, once=True, runs_root=runs_root,
            progress=lines.append, worker_id="cw",
        )
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert result["jobs_failed"] == 0
        assert len(fake.calls) == 1 and len(fake.calls[0]["scenario_ids"]) == 2
        canceled_job = store.get_job(cancel_target["id"])
        assert canceled_job is not None and canceled_job["status"] == "canceled"
        assert canceled_job["error"] == "kullanıcı isteğiyle iptal edildi"
        assert canceled_job["cancel_requested"] is False
        assert canceled_job["summary"] is None and canceled_job["outcome"] is None
        assert canceled_job["finished_at"] is not None
        done_job = store.get_job(job_list[0]["id"])
        assert done_job is not None and done_job["status"] == "done"
        assert done_job["outcome"] == "full_success"
        batch_dir = runs_root / "CC"
        assert (batch_dir / "summaries" / f"{rows[0].scenario_id}.json").is_file()
        assert not (batch_dir / "summaries" / f"{rows[1].scenario_id}.json").exists()
        assert "1 tamam, 1 iptal, 0 hata·tekrar" in "\n".join(lines)
        assert store.stats()["counts"]["canceled"] == 1


def test_worker_cancels_requested_job_before_runner_call(tmp_path: Path) -> None:
    """Aynı chunk'ta önceki grupta iptal istenen iş runner'a hiç verilmez."""
    queue_path = tmp_path / "q.sqlite3"
    with QueueStore(queue_path) as store:
        rows_a = generate_batch(_AXES5, seed=13)[:1]
        rows_b = generate_batch(_AXES5, seed=14)[:2]
        store.create_batch(rows_a, def_bundle=_bundle(), batch_id="PA", now=1.0)
        store.create_batch(rows_b, def_bundle=_bundle(), batch_id="PB", now=2.0)
        target_b, other_b = store.list_jobs(batch_id="PB", order="asc")

        def on_run(scenarios: list[dict[str, Any]]) -> None:
            if [s["scenario_id"] for s in scenarios] == [rows_a[0].scenario_id]:
                with QueueStore(queue_path) as other:
                    outcome = other.request_cancel(target_b["id"], now=time.time())
                    assert outcome == "cancel_requested"

        fake = FakeRunner(on_run=on_run)
        result = run_worker(store, runner=fake, chunk=10, once=True,
                            runs_root=tmp_path / "runs")
        assert result["jobs_done"] == 2 and result["jobs_canceled"] == 1
        assert result["jobs_failed"] == 0
        assert len(fake.calls) == 2
        assert fake.calls[0]["scenario_ids"] == [rows_a[0].scenario_id]
        assert fake.calls[1]["scenario_ids"] == [other_b["scenario_id"]]
        canceled = store.get_job(target_b["id"])
        assert canceled is not None and canceled["status"] == "canceled"
        assert canceled["error"] == "kullanıcı isteğiyle iptal edildi"
        assert canceled["summary"] is None
        done = store.get_job(other_b["id"])
        assert done is not None and done["status"] == "done"
        assert not (tmp_path / "runs" / "PB" / "summaries" /
                    f"{target_b['scenario_id']}.json").exists()


def test_worker_telemetry_mode_all_keeps_all_files(tmp_path: Path) -> None:
    """``telemetry_mode="all"``: tüm işlerin telemetri dosyaları kalır."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=20)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TA", now=1.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root,
                            telemetry_mode="all")
        assert result["jobs_done"] == 2
        assert fake.calls[0]["telemetry_dir"] == str(runs_root / "TA" / "telemetry")
        assert _telemetry_files(runs_root, "TA") == sorted(
            f"{r.scenario_id}.csv" for r in rows
        )


def test_worker_telemetry_mode_none_disables_runner_dir_and_invalid_mode(tmp_path: Path) -> None:
    """``telemetry_mode="none"`` ``telemetry=True``'yu ezer; geçersiz kip ValueError."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=21)[:2], def_bundle=_bundle(),
                           batch_id="TN", now=1.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root,
                            telemetry=True, telemetry_mode="none")
        assert result["jobs_done"] == 2
        assert all(c["telemetry_dir"] is None for c in fake.calls)
        assert not (runs_root / "TN" / "telemetry").exists()
        with pytest.raises(ValueError, match="telemetry_mode"):
            run_worker(store, runner=fake, telemetry_mode="bogus")


def test_worker_telemetry_mode_failed_keeps_only_failed(tmp_path: Path) -> None:
    """``telemetry_mode="failed"``: yalnız outcome != full_success işlerin dosyası kalır."""
    runs_root = tmp_path / "runs"
    axes = {**_AXES5, "speeds_kt": [10.0], "failure_types": ["none", "engine"]}
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(axes, seed=22)
        assert len(rows) == 2
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TF", now=1.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root,
                            telemetry_mode="failed")
        assert result["jobs_done"] == 2
        ok_rows = [r for r in rows if r.scenario["failure"]["type"] == "none"]
        bad_rows = [r for r in rows if r.scenario["failure"]["type"] != "none"]
        assert len(ok_rows) == 1 and len(bad_rows) == 1
        assert _telemetry_files(runs_root, "TF") == [f"{bad_rows[0].scenario_id}.csv"]
        jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="TF")}
        assert jobs[bad_rows[0].scenario_id]["outcome"] == "failure"
        assert jobs[ok_rows[0].scenario_id]["outcome"] == "full_success"


def test_worker_telemetry_mode_first_keeps_only_first_across_chunks(tmp_path: Path) -> None:
    """``first`` (N=1): ilk dosya kalır; ikinci chunk yeni dosya eklemez, mevcut korunur."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=23)[:4]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="T1", now=1.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=2, once=True, runs_root=runs_root,
                            telemetry_mode="first", telemetry_first_n=1)
        assert result["chunks"] == 2 and result["jobs_done"] == 4
        assert len(fake.calls) == 2
        assert _telemetry_files(runs_root, "T1") == [f"{rows[0].scenario_id}.csv"]
        # Restart dayanıklılığı: dizinde zaten dosya varsa yeni dosya eklenmez, mevcut korunur.
        telemetry_dir = runs_root / "T2" / "telemetry"
        telemetry_dir.mkdir(parents=True)
        (telemetry_dir / "eski.csv").write_text("eski\n", encoding="utf-8")
        store.create_batch(rows[:2], def_bundle=_bundle(), batch_id="T2", now=2.0, reuse=False)
        fake2 = FakeRunner()
        result2 = run_worker(store, runner=fake2, chunk=10, once=True, runs_root=runs_root,
                             telemetry_mode="first", telemetry_first_n=1)
        assert result2["jobs_done"] == 2
        assert _telemetry_files(runs_root, "T2") == ["eski.csv"]


def test_worker_telemetry_gzip_compresses_remaining_files(tmp_path: Path) -> None:
    """``telemetry_gzip=True``: kalan ``.csv`` dosyaları ``.csv.gz`` olur, ``.csv`` kalmaz."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=24)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TG", now=1.0)
        fake = FakeRunner()
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root,
                            telemetry_mode="all", telemetry_gzip=True)
        assert result["jobs_done"] == 2
        files = _telemetry_files(runs_root, "TG")
        assert files == sorted(f"{r.scenario_id}.csv.gz" for r in rows)
        assert not any(name.endswith(".csv") for name in files)
        gz_path = runs_root / "TG" / "telemetry" / f"{rows[0].scenario_id}.csv.gz"
        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            content = fh.read()
        assert content == f"t,{rows[0].scenario_id}\n0,0\n1,1\n"
        # failed + gzip: yalnız başarısız işin dosyası .csv.gz olarak kalır.
        axes = {**_AXES5, "speeds_kt": [10.0], "failure_types": ["none", "engine"]}
        rows2 = generate_batch(axes, seed=26)
        bad_sid = next(r.scenario_id for r in rows2 if r.scenario["failure"]["type"] != "none")
        store.create_batch(rows2, def_bundle=_bundle(), batch_id="TG2", now=2.0, reuse=False)
        run_worker(store, runner=FakeRunner(), chunk=10, once=True, runs_root=runs_root,
                   telemetry_mode="failed", telemetry_gzip=True)
        assert _telemetry_files(runs_root, "TG2") == [f"{bad_sid}.csv.gz"]


def test_worker_detects_infra_failure_and_keeps_normal_failures(tmp_path: Path) -> None:
    """failure + boş failure_reasons + max_g=0.0 → infra_failure; diğer failure'lar normal."""
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=25)[:3]
        s_infra, s_reasons, s_g = (r.scenario_id for r in rows)
        store.create_batch(rows, def_bundle=_bundle(), batch_id="IF", now=1.0)
        fake = FakeRunner(summary_overrides={
            s_infra: {"outcome": "failure", "max_g": 0.0, "failure_reasons": []},
            s_reasons: {"outcome": "failure", "max_g": 0.0, "failure_reasons": ["crash"]},
            s_g: {"outcome": "failure", "max_g": 4.0, "failure_reasons": []},
        })
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=runs_root)
        assert result["jobs_done"] == 3 and result["jobs_failed"] == 0
        jobs = {j["scenario_id"]: j for j in store.list_jobs(batch_id="IF")}
        infra_job = jobs[s_infra]
        assert infra_job["status"] == "done" and infra_job["infra_failure"] is True
        assert infra_job["outcome"] == "failure"
        assert infra_job["error"] == "altyapı hatası (watchdog/istisna düşmesi?)"
        assert infra_job["failure_reasons"] == [] and infra_job["max_g"] == pytest.approx(0.0)
        full = store.get_job(infra_job["id"])
        assert full is not None and full["summary"]["outcome"] == "failure"
        assert full["summary"]["failure_reasons"] == []
        for sid in (s_reasons, s_g):
            job = jobs[sid]
            assert job["status"] == "done" and job["outcome"] == "failure"
            assert job["infra_failure"] is False and job["error"] is None
        assert store.stats()["infra_failures"] == 1


def test_safe_name_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``safe_name`` yol geçişini temizler; CLI: --help, boş kuyrukta --once 0, chunk<1 → 2."""
    assert safe_name("a/b\\c..d e") == "a_b_c..d_e"
    assert "/" not in safe_name("../../etc/passwd") and "\\" not in safe_name("..\\..\\x")
    assert safe_name("") == "x" and safe_name("...") == "x"
    assert len(safe_name("a" * 300)) == 120
    with pytest.raises(SystemExit) as info:
        main(["--help"])
    assert info.value.code == 0
    help_text = capsys.readouterr().out
    assert "--once" in help_text and "--workers" in help_text and "--queue" in help_text
    for flag in ("--telemetry-mode", "--telemetry-first", "--telemetry-gzip",
                 "--heartbeat-interval", "--aging", "--retry-max-delay", "--no-isolate",
                 "--pool-mode", "--telemetry-retention-days", "--telemetry-retention-interval",
                 "--cancel-poll"):
        assert flag in help_text
    queue_path = tmp_path / "q.sqlite3"
    assert main(["--queue", str(queue_path), "--once", "--quiet"]) == 0
    with QueueStore(queue_path) as store:
        workers = store.list_workers(now=1e12)
        assert len(workers) == 1 and workers[0]["status"] == "stopped"
        assert workers[0]["info"]["telemetry_mode"] == "none"
    for bad_args in (["--chunk", "0"], ["--workers", "0"]):
        with pytest.raises(SystemExit) as bad_value:
            main(["--queue", str(queue_path), *bad_args])
        assert bad_value.value.code == 2
    with pytest.raises(SystemExit) as bad_mode:
        main(["--queue", str(queue_path), "--telemetry-mode", "bogus"])
    assert bad_mode.value.code == 2
    # --telemetry-mode tek başına; --telemetry eski bayrağı ise modu all'a çeker.
    assert main(["--queue", str(queue_path), "--once", "--quiet",
                 "--telemetry-mode", "failed"]) == 0
    assert main(["--queue", str(queue_path), "--once", "--quiet", "--telemetry",
                 "--telemetry-mode", "failed", "--telemetry-first", "2",
                 "--telemetry-gzip", "--heartbeat-interval", "0"]) == 0
    with QueueStore(queue_path) as store:
        modes = [w["info"].get("telemetry_mode") for w in store.list_workers(now=1e12)]
        assert "failed" in modes and "all" in modes
    # W6.2 bayrakları: --aging / --retry-max-delay / --no-isolate / --pool-mode.
    with QueueStore(queue_path) as store:
        before = len(store.list_workers(now=1e12))
    assert main(["--queue", str(queue_path), "--once", "--quiet", "--workers", "1",
                 "--aging", "60", "--retry-max-delay", "30", "--no-isolate",
                 "--pool-mode", "per_chunk"]) == 0
    with QueueStore(queue_path) as store:
        workers_now = store.list_workers(now=1e12)
        assert len(workers_now) == before + 1
        info = workers_now[0]["info"]
        assert info["aging_s"] == pytest.approx(60.0)
        assert info["retry_max_delay_s"] == pytest.approx(30.0)
        assert info["isolate_runner_errors"] is False
        assert info["pool_mode"] == "per_chunk"
    assert main(["--queue", str(queue_path), "--once", "--quiet", "--workers", "1"]) == 0
    with QueueStore(queue_path) as store:
        default_info = store.list_workers(now=1e12)[0]["info"]
        assert default_info["aging_s"] == pytest.approx(3600.0)
        assert default_info["retry_max_delay_s"] == pytest.approx(300.0)
        assert default_info["isolate_runner_errors"] is True
        assert default_info["pool_mode"] == "auto"
        assert default_info["telemetry_retention_days"] == pytest.approx(0.0)
        assert default_info["telemetry_retention_interval_s"] == pytest.approx(3600.0)
        assert default_info["cancel_poll_s"] == pytest.approx(1.0)
    with pytest.raises(SystemExit) as bad_pool:
        main(["--queue", str(queue_path), "--pool-mode", "bogus"])
    assert bad_pool.value.code == 2


# ------------------------------------------------- W6.2: backoff / yaşlanma / iptal telemetrisi


def test_retry_backoff_exponential_and_cap_units() -> None:
    """``_retry_backoff``: attempts 1→5, 2→10, 3→20, 4→40; üst sınır; 0 → 0; max<=0 sınırsız."""
    assert _retry_backoff(5.0, 300.0, 1) == 5.0
    assert _retry_backoff(5.0, 300.0, 2) == 10.0
    assert _retry_backoff(5.0, 300.0, 3) == 20.0
    assert _retry_backoff(5.0, 300.0, 4) == 40.0
    assert _retry_backoff(5.0, 15.0, 1) == 5.0
    assert _retry_backoff(5.0, 15.0, 2) == 10.0
    assert _retry_backoff(5.0, 15.0, 3) == 15.0  # tavan
    assert _retry_backoff(5.0, 15.0, 50) == 15.0
    assert _retry_backoff(5.0, 300.0, 0) == 5.0  # attempts<1 → 1 kabul
    assert _retry_backoff(0.0, 300.0, 1) == 0.0
    assert _retry_backoff(-3.0, 300.0, 5) == 0.0
    assert _retry_backoff(5.0, 0.0, 3) == 20.0  # <=0 → sınırsız
    assert _retry_backoff(5.0, -1.0, 4) == 40.0
    assert _retry_backoff(5.0, 300.0, 5000) == 300.0  # taşma tavana çekilir
    assert _retry_backoff(5.0, 0.0, 5000) == float("inf")


def test_worker_backoff_delays_double_per_attempt_with_fake_clock(tmp_path: Path) -> None:
    """İş başına gecikme: 1. deneme 5 sn, 2. deneme 10 sn (available_at 1005 → 1015)."""
    clock, sleep, state = _fake_clock(1000.0)
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=50)[:1], def_bundle=_bundle(),
                           batch_id="BO", max_attempts=3, now=1.0)
        fake = FakeRunner(raise_times=100)  # tekil senaryo: her denemede 1 çağrı patlar
        result = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=5.0, retry_max_delay_s=300.0, poll_s=1.0,
                            clock=clock, sleep=sleep)
        assert result["reason"] == "drained" and result["chunks"] == 3
        assert result["jobs_done"] == 0 and result["jobs_failed"] == 3
        assert len(fake.calls) == 3
        job = store.list_jobs(batch_id="BO")[0]
        assert job["status"] == "failed" and job["attempts"] == 3
        assert job["error"] == "runner hatası: RuntimeError: geçici motor arızası"
        raw = _raw_available_at(tmp_path / "q.sqlite3", job["id"])
        assert raw == pytest.approx(1015.0)  # 1000+5 → 1005; 1005+10 → 1015
        assert state[0] == pytest.approx(1015.0)


def test_worker_backoff_cap_applies(tmp_path: Path) -> None:
    """``retry_max_delay_s`` tavanı: 1. deneme 5 sn, 2. deneme min(7, 10) = 7 sn."""
    clock, sleep, state = _fake_clock(1000.0)
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=51)[:1], def_bundle=_bundle(),
                           batch_id="BC", max_attempts=3, now=1.0)
        fake = FakeRunner(raise_times=100)
        result = run_worker(store, runner=fake, chunk=5, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=5.0, retry_max_delay_s=7.0, poll_s=1.0,
                            clock=clock, sleep=sleep)
        assert result["reason"] == "drained" and result["chunks"] == 3
        job = store.list_jobs(batch_id="BC")[0]
        assert job["status"] == "failed" and job["attempts"] == 3
        assert _raw_available_at(tmp_path / "q.sqlite3", job["id"]) == pytest.approx(1012.0)
        assert state[0] == pytest.approx(1012.0)


def _raw_available_at(path: Path, job_id: int) -> float:
    import sqlite3

    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute("SELECT available_at FROM jobs WHERE id = ?", (job_id,)).fetchone()
        assert row is not None
        return float(row[0])
    finally:
        conn.close()


def test_run_worker_passes_aging_to_claim(tmp_path: Path) -> None:
    """``run_worker(aging_s=...)`` claim'e geçer: varsayılan 3600 eski işi öne alır, 0 almaz."""
    for name, aging, expected_batch in (
        ("varsayilan", 3600.0, "eski"),
        ("kapali", 0.0, "yeni"),
    ):
        with QueueStore(tmp_path / f"{name}.sqlite3") as store:
            store.create_batch(generate_batch(_AXES5, seed=40)[:1], def_bundle=_bundle(),
                               batch_id="eski", priority=0, now=0.0)
            store.create_batch(generate_batch(_AXES5, seed=41)[:1], def_bundle=_bundle(),
                               batch_id="yeni", priority=1, now=4000.0)
            result = run_worker(store, runner=FakeRunner(), chunk=1, once=False, max_chunks=1,
                                runs_root=tmp_path / f"runs-{name}", aging_s=aging,
                                clock=lambda: 5000.0)
            assert result["jobs_done"] == 1
            statuses = {j["batch_id"]: j["status"] for j in store.list_jobs()}
            assert statuses[expected_batch] == "done", (name, statuses)
            other = "yeni" if expected_batch == "eski" else "eski"
            assert statuses[other] == "pending"


def test_worker_canceled_job_telemetry_removed_even_in_all_mode(tmp_path: Path) -> None:
    """Kooperatif iptal edilen işin telemetri dosyası ``telemetry_mode="all"`` iken de silinir."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES5, seed=12)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="CTA", now=1.0)
        job_list = store.list_jobs(batch_id="CTA", order="asc")
        cancel_target = job_list[1]

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            with QueueStore(queue_path) as other:
                assert other.request_cancel(cancel_target["id"], now=time.time()) == (
                    "cancel_requested"
                )

        result = run_worker(store, runner=FakeRunner(on_run=on_run), chunk=10, once=True,
                            runs_root=runs_root, telemetry_mode="all")
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        files = _telemetry_files(runs_root, "CTA")
        assert files == [f"{rows[0].scenario_id}.csv"]
        assert f"{rows[1].scenario_id}.csv" not in files
        assert store.get_job(cancel_target["id"])["status"] == "canceled"
        assert store.get_job(job_list[0]["id"])["status"] == "done"


def test_worker_canceled_before_runner_telemetry_removed_even_in_all_mode(tmp_path: Path) -> None:
    """Runner öncesi iptal edilen işin (önceki denemeden kalan) telemetrisi de silinir."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(queue_path) as store:
        rows_a = generate_batch(_AXES5, seed=13)[:1]
        rows_b = generate_batch(_AXES5, seed=14)[:2]
        store.create_batch(rows_a, def_bundle=_bundle(), batch_id="PA", now=1.0)
        store.create_batch(rows_b, def_bundle=_bundle(), batch_id="PB", now=2.0)
        target_b, other_b = store.list_jobs(batch_id="PB", order="asc")
        telemetry_dir = runs_root / "PB" / "telemetry"
        telemetry_dir.mkdir(parents=True)
        stale = telemetry_dir / f"{target_b['scenario_id']}.csv"
        stale.write_text("eski deneme\n", encoding="utf-8")

        def on_run(scenarios: list[dict[str, Any]]) -> None:
            if [s["scenario_id"] for s in scenarios] == [rows_a[0].scenario_id]:
                with QueueStore(queue_path) as other:
                    assert other.request_cancel(target_b["id"], now=time.time()) == (
                        "cancel_requested"
                    )

        result = run_worker(store, runner=FakeRunner(on_run=on_run), chunk=10, once=True,
                            runs_root=runs_root, telemetry_mode="all")
        assert result["jobs_done"] == 2 and result["jobs_canceled"] == 1
        assert not stale.exists()
        assert _telemetry_files(runs_root, "PA") == [f"{rows_a[0].scenario_id}.csv"]
        assert _telemetry_files(runs_root, "PB") == [f"{other_b['scenario_id']}.csv"]
        assert store.get_job(target_b["id"])["status"] == "canceled"
        assert store.get_job(other_b["id"])["status"] == "done"


# ------------------------------------------------- W6.2: kalıcı işçi havuzu


def _fake_scenarios(count: int) -> list[dict[str, Any]]:
    return [
        {"scenario_id": f"s{i:02d}", "failure": {"type": "none"}, "wind": {"speed_kt": 0.0}}
        for i in range(count)
    ]


def _fake_summary(scenario: dict[str, Any], outcome: str = "full_success") -> dict[str, Any]:
    return {
        "scenario_id": scenario["scenario_id"],
        "tier": "tier1",
        "outcome": outcome,
        "max_g": 2.5 if outcome == "full_success" else 0.0,
        "failure_reasons": [],
        "tailstrike": False,
    }


def _ok_entry(
    scenarios: list[dict[str, Any]],
    aircraft_xml_path: str,
    autopilot_def: dict[str, Any],
    telemetry_dir: Any = None,
    use_twin_commands: bool = False,
    cruise_speedup: float = 1.0,
    cancel_dir: Any = None,
    aircraft_def: Any = None,
) -> list[dict[str, Any]]:
    """Saf-Python sahte havuz girişi: ters sırada özet döndürür (eşleme sırayı korumalı)."""
    return [_fake_summary(s) for s in reversed(list(scenarios))]


class _ScriptedResult:
    def __init__(self, pool: _FakePool, index: int, func: Any, args: tuple[Any, ...]) -> None:
        self.pool = pool
        self.index = index
        self.func = func
        self.args = args

    def get(self, timeout: float | None = None) -> Any:
        self.pool.timeouts.append(timeout)
        action = self.pool.action
        if action is not None:
            kind, value = action(self.index, self.args)
            if kind == "timeout":
                raise TimeoutError("dilim zaman aşımı")
            if kind == "error":
                raise value
            if kind == "value":
                return value
        return self.func(*self.args)


class _FakePool:
    """``apply_async`` → ``get(timeout)`` çağrısında girişi senkron koşturan sahte havuz."""

    def __init__(self, action: Callable[[int, tuple[Any, ...]], tuple[str, Any]] | None = None):
        self.action = action
        self.calls: list[tuple[Any, tuple[Any, ...]]] = []
        self.timeouts: list[float | None] = []
        self.closed = 0
        self.terminated = 0
        self.joined = 0

    def apply_async(self, func: Any, args: tuple[Any, ...] = (), kwds: Any = None) -> Any:
        index = len(self.calls)
        self.calls.append((func, args))
        return _ScriptedResult(self, index, func, args)

    def close(self) -> None:
        self.closed += 1

    def terminate(self) -> None:
        self.terminated += 1

    def join(self) -> None:
        self.joined += 1


def _patch_pool_context(monkeypatch: pytest.MonkeyPatch, pools: list[Any]) -> list[int]:
    created: list[int] = []

    def fake_get_context(name: str) -> Any:
        assert name == "spawn"

        class _Ctx:
            def Pool(self, processes: int) -> Any:
                created.append(processes)
                return pools[len(created) - 1]

        return _Ctx()

    monkeypatch.setattr(worker_mod.multiprocessing, "get_context", fake_get_context)
    return created


def test_persistent_pool_reused_across_runs_and_closed(tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """(a/b) İki ardışık run'da tek havuz oluşturulur, apply_async sayıları/sıra doğru, close bayrakları."""
    fake_pool = _FakePool()
    created = _patch_pool_context(monkeypatch, [fake_pool])
    scenarios = _fake_scenarios(6)
    tel_dir = tmp_path / "tel"
    autopilot_def = {"name": "px4_twin", "gains": {"k": 1.0}}
    runner = _PersistentPoolRunner(workers=3, batch_size=2, timeout_s=5.0, entry=_ok_entry)
    assert created == []  # havuz tembel: ilk run'a kadar oluşturulmaz
    out1 = runner.run(scenarios, "f16.xml", autopilot_def)
    assert created == [3]  # tek havuz, workers=3
    assert [s["scenario_id"] for s in out1] == [s["scenario_id"] for s in scenarios]
    assert len(fake_pool.calls) == 3  # 6 senaryo → plan_batches 3 dilim × batch_size 2 → 3 görev
    out2 = runner.run(list(reversed(scenarios)), "f16.xml", autopilot_def, telemetry_dir=tel_dir,
                      use_twin_commands=True, cruise_speedup=1.5)
    assert created == [3]  # ikinci run yeni havuz açmadı (kalıcı havuz yeniden kullanıldı)
    assert len(fake_pool.calls) == 6
    assert [s["scenario_id"] for s in out2] == [s["scenario_id"] for s in reversed(scenarios)]
    assert all(s["outcome"] == "full_success" for s in out1 + out2)
    # apply_async çağrı biçimi: (entry, (chunk, xml, autopilot_def, telemetry_dir, twin,
    # speedup, cancel_dir, aircraft_def))
    func0, args0 = fake_pool.calls[0]
    assert func0 is _ok_entry and args0[1] == "f16.xml" and args0[2] == autopilot_def
    assert args0[3] is None and args0[4] is False and args0[5] == 1.0
    assert len(args0) == 8 and args0[6] is None and args0[7] is None
    func3, args3 = fake_pool.calls[3]
    assert func3 is _ok_entry and args3[3] == tel_dir and args3[4] is True and args3[5] == 1.5
    assert args3[6] is None and args3[7] is None
    assert all(isinstance(a[0], list) for _, a in fake_pool.calls)
    assert [len(a[0]) for _, a in fake_pool.calls] == [2, 2, 2, 2, 2, 2]
    assert fake_pool.timeouts == [5.0] * 6
    # cancel_dir 7. konumsal argüman olarak havuza geçer.
    cancel_dir = tmp_path / "cancel"
    out3 = runner.run(scenarios, "f16.xml", autopilot_def, cancel_dir=cancel_dir)
    assert [s["scenario_id"] for s in out3] == [s["scenario_id"] for s in scenarios]
    assert all(call[1][6] == cancel_dir and call[1][7] is None for call in fake_pool.calls[6:])
    # aircraft_def 8. konumsal argüman olarak havuza geçer.
    aircraft_def = {"aircraft_id": "jet_test", "generation": 1}
    out4 = runner.run(scenarios, "f16.xml", autopilot_def, aircraft_def=aircraft_def)
    assert [s["scenario_id"] for s in out4] == [s["scenario_id"] for s in scenarios]
    assert all(call[1][7] == aircraft_def for call in fake_pool.calls[9:])
    # run() sonrası havuz AÇIK kalır.
    assert fake_pool.closed == 0 and fake_pool.terminated == 0 and fake_pool.joined == 0
    # close(): close + join; idempotent.
    runner.close()
    assert fake_pool.closed == 1 and fake_pool.joined == 1 and fake_pool.terminated == 0
    runner.close()
    assert fake_pool.closed == 1 and fake_pool.joined == 1


def test_persistent_pool_close_terminate_and_empty_run() -> None:
    """``close(terminate=True)`` terminate+join çağırır; boş run havuz açmaz."""
    fake_pool = _FakePool()
    runner = _PersistentPoolRunner(1, batch_size=2, timeout_s=1.0, pool=fake_pool, entry=_ok_entry)
    assert runner.run([], "f16.xml", {}) == []
    assert fake_pool.calls == []  # boş liste → havuz görevi yok
    runner.close(terminate=True)
    assert fake_pool.terminated == 1 and fake_pool.joined == 1 and fake_pool.closed == 0
    runner.close(terminate=True)  # idempotent
    assert fake_pool.terminated == 1 and fake_pool.joined == 1
    runner.close()  # kapatıldıktan sonra close() no-op
    assert fake_pool.closed == 0


def test_persistent_pool_timeout_drops_chunk_summaries() -> None:
    """(c) ``get(timeout)`` TimeoutError → dilim düşer, havuz terminate+join ile sıfırlanır.

    Takılan görev havuzu zehirlediği için bu koşudaki bekleyen dilimler de
    düşürülmüş ``failure`` özeti alır; sonraki ``run()`` taze havuz kurar (H15).
    """
    scenarios = _fake_scenarios(10)  # plan_batches: 5 dilim × 2 senaryo

    def action(index: int, _args: tuple[Any, ...]) -> tuple[str, Any]:
        if index == 1:
            return ("timeout", None)
        return ("ok", None)

    fake_pool = _FakePool(action=action)
    runner = _PersistentPoolRunner(2, batch_size=4, timeout_s=0.5, pool=fake_pool, entry=_ok_entry)
    out = runner.run(scenarios, "f16.xml", {})
    assert [s["scenario_id"] for s in out] == [s["scenario_id"] for s in scenarios]
    assert len(fake_pool.calls) == 5  # tüm dilimler submit edildi, get yalnız 0 ve 1 için çağrıldı
    assert fake_pool.timeouts == [0.5, 0.5]
    assert fake_pool.terminated == 1 and fake_pool.joined == 1
    assert runner._pool is None  # sonraki run() havuzu tembel yeniden kurar
    timed_out_sids = {s["scenario_id"] for s in fake_pool.calls[1][1][0]}
    assert timed_out_sids == {"s02", "s03"}
    for summary in out:
        if summary["scenario_id"] in {"s00", "s01"}:
            assert summary["outcome"] == "full_success" and summary["max_g"] == 2.5
        else:
            assert summary["outcome"] == "failure"
            assert summary["failure_reasons"] == []
            assert summary["max_g"] == 0.0
            assert summary["tier"] == "tier1"
            # W12.6: düşürülen dilimler açık infra bayrağı + kısa hata metni taşır.
            assert summary["infra_failure"] is True
            assert summary["infra_error"] == (
                "TimeoutError: dilim 0.5 sn içinde tamamlanmadı"
            )
    # close() havuz zaten kapatıldığı için anında ve idempotent döner.
    runner.close()
    assert fake_pool.terminated == 1 and fake_pool.joined == 1 and fake_pool.closed == 0


def test_persistent_pool_entry_exception_drops_chunk_summaries() -> None:
    """(d) ``entry`` istisnası (ya da ``get`` hatası) → o dilim düşürülmüş ``failure`` özeti."""
    scenarios = _fake_scenarios(10)  # 5 dilim × 2 senaryo

    def flaky_entry(
        batch: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        telemetry_dir: Any = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Any = None,
        aircraft_def: Any = None,
    ) -> list[dict[str, Any]]:
        if any(s["scenario_id"] == "s03" for s in batch):
            raise RuntimeError("zehir senaryo havuzda patladı")
        return _ok_entry(batch, aircraft_xml_path, autopilot_def, telemetry_dir,
                         use_twin_commands, cruise_speedup, cancel_dir, aircraft_def)

    def action(index: int, _args: tuple[Any, ...]) -> tuple[str, Any]:
        if index == 0:
            return ("error", RuntimeError("havuz görevi çöktü"))
        return ("ok", None)

    fake_pool = _FakePool(action=action)
    runner = _PersistentPoolRunner(2, batch_size=4, timeout_s=2.0, pool=fake_pool,
                                   entry=flaky_entry)
    out = runner.run(scenarios, "f16.xml", {})
    by_sid = {s["scenario_id"]: s for s in out}
    assert list(by_sid) == [s["scenario_id"] for s in scenarios]
    dropped = {"s00", "s01", "s02", "s03"}  # dilim 0 get hatası; dilim 1 ([s02,s03]) entry hatası
    for sid, summary in by_sid.items():
        if sid in dropped:
            assert summary["outcome"] == "failure" and summary["failure_reasons"] == []
            assert summary["max_g"] == 0.0
            # W12.6: düşürülen dilimler açık infra bayrağı + istisna türüyle hata metni taşır.
            assert summary["infra_failure"] is True
            expected_error = (
                "RuntimeError: havuz görevi çöktü"
                if sid in {"s00", "s01"}
                else "RuntimeError: zehir senaryo havuzda patladı"
            )
            assert summary["infra_error"] == expected_error
        else:
            assert summary["outcome"] == "full_success" and summary["max_g"] == 2.5
    assert len(fake_pool.calls) == 5


def test_worker_pool_mode_validation_and_injected_runner(tmp_path: Path) -> None:
    """(e) Geçersiz ``pool_mode`` → ValueError; enjekte runner varken ``persistent`` yok sayılır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        fake = FakeRunner()
        with pytest.raises(ValueError, match="pool_mode"):
            run_worker(store, runner=fake, pool_mode="bogus")
        with pytest.raises(ValueError, match="pool_mode"):
            run_worker(store, runner_factory=lambda: fake, pool_mode="bogus")
        assert fake.calls == []
        rows = generate_batch(_AXES5, seed=60)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="PM", now=1.0)
        result = run_worker(store, runner=fake, pool_mode="persistent", workers=3, chunk=10,
                            once=True, runs_root=tmp_path / "runs")
        assert result["jobs_done"] == 2 and result["jobs_failed"] == 0
        assert len(fake.calls) == 1  # enjekte sahte runner kullanıldı; gerçek havuz yok
        assert fake.close_calls == 1  # run_worker sonunda runner.close() çağrıldı
        # runner_factory enjekte edilirse o üretir; close yine çağrılır.
        # (Fiziksel senaryo farklı olmalı: aynı senaryo + tanım reuse ile done gelirdi.)
        axes_b = {**_AXES5, "speeds_kt": [10.0], "failure_types": ["engine"]}
        rows_b = generate_batch(axes_b, seed=61)[:1]
        store.create_batch(rows_b, def_bundle=_bundle(), batch_id="PM2", now=2.0)
        fake2 = FakeRunner()
        result2 = run_worker(store, runner_factory=lambda: fake2, pool_mode="per_chunk",
                             chunk=5, once=True, runs_root=tmp_path / "runs")
        assert result2["jobs_done"] == 1 and len(fake2.calls) == 1 and fake2.close_calls == 1


def test_persistent_runner_defaults_and_lazy_import() -> None:
    """Varsayılan entry/batch_size/timeout_s çözümü ve ``engine.worker`` importunun tembelliği."""
    from runner_jsbsim.runner import DEFAULT_BATCH_SIZE, DEFAULT_TIMEOUT_S, worker_entry

    runner = _PersistentPoolRunner(3, pool=object())
    assert runner.workers == 3 and runner.mp_context == "spawn"
    # W12.4: 512 → 4 (120 sn watchdog'a karşı güvenli porsiyon; confirm havuzu 0 infra).
    assert runner.batch_size == DEFAULT_BATCH_SIZE == 4
    assert runner.timeout_s == DEFAULT_TIMEOUT_S == 120.0
    # Tek işçili runner da aynı tembel varsayılanı çözer (DEFAULT_BATCH_SIZE = 4).
    assert _PersistentPoolRunner(workers=1).batch_size == 4
    assert runner.entry is worker_entry
    fake_entry = _ok_entry
    custom = _PersistentPoolRunner(0, batch_size=7, timeout_s=2.5, entry=fake_entry,
                                   mp_context="fork", pool=object())
    assert custom.workers == 1 and custom.batch_size == 7 and custom.timeout_s == 2.5
    assert custom.entry is fake_entry and custom.mp_context == "fork"
    with pytest.raises(ValueError, match="batch_size"):
        _PersistentPoolRunner(1, batch_size=0)
    with pytest.raises(ValueError, match="timeout_s"):
        _PersistentPoolRunner(1, timeout_s=0.0)
    # Tembel import: taze süreçte engine.worker runner_jsbsim.runner'ı yüklemez.
    code = (
        "import sys\n"
        "import engine.worker as w\n"
        "assert 'runner_jsbsim.runner' not in sys.modules\n"
        "r = w._PersistentPoolRunner(2)\n"
        "assert r._entry is None and 'runner_jsbsim.runner' not in sys.modules\n"
        "assert r.batch_size == 4 and r.timeout_s == 120.0\n"
        "assert r.entry.__name__ == 'worker_entry'\n"
    )
    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=str(repo_root), capture_output=True, text=True,
        timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_profile_task_count_effective_workers_and_projection_use_workers() -> None:
    """W12.6 profil aritmetiği: görev sayısı/etkin işçi/duvar projeksiyonu ``workers`` bölmesini kullanır."""
    from runner_jsbsim import profile as profile_mod

    # 250 senaryo, porsiyon 4: 12 işçi → 11×21 + 19 dilim → 11×6 + 5 = 71 görev;
    # 10 işçi → 10×25 dilim → 10×7 = 70 görev; 10 senaryo / 10 işçi → 10×1 = 10 görev.
    assert profile_mod._task_count(250, workers=12) == 71
    assert profile_mod._task_count(250, workers=10) == 70
    assert profile_mod._task_count(10, workers=10) == 10
    assert profile_mod._task_count(0, workers=10) == 0
    assert profile_mod._effective_workers(10, 10) == 10
    # 10 görev / 10 etkin işçi = 1 görev/işçi × 10 sn + POOL_OVERHEAD_S (3 sn) = 13 sn.
    assert profile_mod._projected_wall_s(10, 10, 10.0) == pytest.approx(13.0)
    # Varsayılan workers (DEFAULT_WORKERS=5) ile eski davranış korunur.
    assert profile_mod._task_count(250) == 65
    with pytest.raises(ValueError, match="workers"):
        profile_mod._task_count(10, workers=0)


def test_default_batch_size_keeps_confirm_pool_chunks_within_watchdog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W12.4 regresyonu: 250 senaryo / 12 işçi onay havuzunda porsiyonlar ≤ 4 kalır.

    Eski ``DEFAULT_BATCH_SIZE=512`` ile ``plan_batches(250, workers=12)``
    11×21 + 19'luk dilimler tek havuz görevine düşüyordu; 21 tam uçuş
    ~150–250 sn > ``DEFAULT_TIMEOUT_S=120`` → ilk dilim watchdog'a takılıp ilk
    21 satır ``infra_failure`` (``infra_error: None``) yazılıyordu; ``n_pairs=229
    < 250`` → ``need_more`` (D4'te 0 terfi). 4'lük porsiyonla 21'lik dilim
    4+4+4+4+4+1 = 6 göreve bölünür (görev başına ≤ 4 uçuş ≈ 24–60 sn ≤ 120 sn).
    Gerçek uçuş yoktur: yalnız bölme aritmetiği + sahte havuz.
    """
    from runner_jsbsim import profile as profile_mod
    from runner_jsbsim import runner as runner_mod
    from runner_jsbsim.runner import (
        DEFAULT_BATCH_SIZE,
        DEFAULT_TIMEOUT_S,
        Tier1Runner,
        chunked,
        plan_batches,
    )

    # 1) Varsayılanlar pinli: porsiyon 4 (120 sn watchdog'a karşı güvenli aralık).
    assert DEFAULT_BATCH_SIZE == 4
    assert 1 <= DEFAULT_BATCH_SIZE <= 8  # 4 uçuş ≈ 24–60 sn; 120 sn'ye geniş marj
    assert DEFAULT_TIMEOUT_S == 120.0
    runner = Tier1Runner(workers=12)
    assert runner.batch_size == DEFAULT_BATCH_SIZE == 4
    assert runner.timeout_s == DEFAULT_TIMEOUT_S == 120.0
    # profile.py aynı sabiti import eder → görev sayısı 4'lük porsiyonla hesaplanır.
    assert profile_mod.DEFAULT_BATCH_SIZE == DEFAULT_BATCH_SIZE == 4
    assert profile_mod._task_count(250) == 65  # 5 dilim × 50 → 5×13 (512'de 5 olurdu)

    # 2) plan_batches(250, workers=12) → 11×21 + 19 (plan_batches değişmedi).
    scenarios = _fake_scenarios(250)
    batches = plan_batches(scenarios, workers=12)
    assert [len(b) for b in batches] == [21] * 11 + [19]
    tasks = [
        list(chunk) for batch in batches for chunk in chunked(batch, DEFAULT_BATCH_SIZE)
    ]
    sizes = [len(task) for task in tasks]
    assert len(tasks) == 71  # 11 dilim × 6 + 19'luk dilim × 5
    assert max(sizes) == DEFAULT_BATCH_SIZE == 4
    assert all(1 <= size <= 4 for size in sizes)
    assert sizes[:6] == [4, 4, 4, 4, 4, 1]  # 21'lik ilk dilim: 4+4+4+4+4+1
    assert sizes[-5:] == [4, 4, 4, 4, 3]  # 19'luk son dilim: 4×4+3
    assert [s["scenario_id"] for task in tasks for s in task] == [
        s["scenario_id"] for s in scenarios
    ]
    # Regresyonun kanıtı: eski 512'lik porsiyonla aynı dilimler tek göreve düşer
    # (21 senaryo ≈ 150–250 sn > 120 sn watchdog; porsiyon 4'te 21'lik dilim 6 görev).
    assert [len(list(chunked(b, 512))) for b in batches] == [1] * 12
    assert max(len(b) for b in batches) == 21
    assert max(len(b) for b in batches) > DEFAULT_BATCH_SIZE

    # 3) Tier1Runner.run (workers=12, varsayılan porsiyon) sahte havuzda: 71 görev,
    #    hepsi ≤ 4 senaryo, her görev get(timeout=120.0) ile beklenir.
    class _Async:
        def __init__(self, pool: _Pool, chunk: list[dict[str, Any]]) -> None:
            self.pool = pool
            self.chunk = chunk

        def get(self, timeout: float | None = None) -> list[dict[str, Any]]:
            self.pool.timeouts.append(timeout)
            return [_fake_summary(s) for s in self.chunk]

    class _Pool:
        def __init__(self) -> None:
            self.calls: list[tuple[Any, tuple[Any, ...]]] = []
            self.timeouts: list[float | None] = []
            self.processes: list[int] = []
            self.terminated = 0
            self.joined = 0

        def apply_async(self, func: Any, args: tuple[Any, ...] = ()) -> _Async:
            self.calls.append((func, args))
            return _Async(self, list(args[0]))

        def terminate(self) -> None:
            self.terminated += 1

        def join(self) -> None:
            self.joined += 1

    fake_pool = _Pool()

    def _make_pool(processes: int) -> _Pool:
        fake_pool.processes.append(processes)
        return fake_pool

    monkeypatch.setattr(runner_mod.multiprocessing, "Pool", _make_pool)
    summaries = runner.run(scenarios, "", {"name": "ap"})
    assert [s["scenario_id"] for s in summaries] == [s["scenario_id"] for s in scenarios]
    assert fake_pool.processes == [12]  # min(workers=12, 71 görev)
    assert len(fake_pool.calls) == 71
    assert [len(args[0]) for _func, args in fake_pool.calls] == sizes
    assert max(len(args[0]) for _func, args in fake_pool.calls) == 4
    assert all(func is runner_mod.worker_entry for func, _args in fake_pool.calls)
    assert fake_pool.timeouts == [120.0] * 71
    assert fake_pool.terminated == 1 and fake_pool.joined == 1

    # 4) engine.worker._PersistentPoolRunner (varsayılan porsiyon) aynı sınırı korur:
    #    plan_batches(250) = 5 dilim × 50 → chunked(50, 4) = 13 görev/dilim → 65 görev.
    worker_pool = _FakePool()
    persistent = _PersistentPoolRunner(workers=12, pool=worker_pool, entry=_ok_entry)
    assert persistent.batch_size == 4
    out = persistent.run(scenarios, "f16.xml", {"name": "ap"})
    assert [s["scenario_id"] for s in out] == [s["scenario_id"] for s in scenarios]
    assert len(worker_pool.calls) == 65
    worker_sizes = [len(args[0]) for _func, args in worker_pool.calls]
    assert max(worker_sizes) == 4
    assert sorted(set(worker_sizes)) == [2, 4]  # 50 = 12×4 + 2
    assert worker_pool.timeouts == [120.0] * 65


# ------------------------------------------------- W6.3: telemetri yaş politikası


def _touch_telemetry(path: Path, *, age_days: float, now: float) -> None:
    """Telemetri dosyasını yazar ve mtime'ını sanal ``now``a göre geriye ayarlar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("t,nz\n0,1\n", encoding="utf-8")
    stamp = float(now) - float(age_days) * 86400.0
    os.utime(path, (stamp, stamp))


def test_worker_telemetry_retention_prunes_old_at_startup_and_keeps_new(
    tmp_path: Path,
) -> None:
    """Retention: başlangıçta eski silinir, yeni kalır; ilerleme satırı + info parametreleri."""
    runs_root = tmp_path / "runs"
    clock, sleep, state = _fake_clock(2_000_000_000.0)
    old = runs_root / "E1" / "telemetry" / "eski.csv"
    new = runs_root / "E1" / "telemetry" / "yeni.csv"
    _touch_telemetry(old, age_days=10.0, now=state[0])
    _touch_telemetry(new, age_days=0.5, now=state[0])
    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        result = run_worker(
            store, runner=FakeRunner(), chunk=5, once=True, runs_root=runs_root,
            telemetry_retention_days=7.0, telemetry_retention_interval_s=3600.0,
            clock=clock, sleep=sleep, progress=lines.append, worker_id="ret-w",
        )
        assert result["reason"] == "drained" and result["jobs_done"] == 0
        assert not old.exists() and new.exists()
        joined = "\n".join(lines)
        assert "telemetri saklama: 1 dosya silindi" in joined and "MB" in joined
        info = store.list_workers(now=state[0] + 1.0)[0]["info"]
        assert info["telemetry_retention_days"] == pytest.approx(7.0)
        assert info["telemetry_retention_interval_s"] == pytest.approx(3600.0)
        assert info["cancel_poll_s"] == pytest.approx(1.0)


def test_worker_telemetry_retention_default_off_never_touches_files(tmp_path: Path) -> None:
    """``telemetry_retention_days=0`` (varsayılan) hiçbir dosyaya dokunmaz, satır basmaz."""
    runs_root = tmp_path / "runs"
    clock, sleep, state = _fake_clock(2_000_000_000.0)
    old = runs_root / "E0" / "telemetry" / "eski.csv"
    _touch_telemetry(old, age_days=30.0, now=state[0])
    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        result = run_worker(
            store, runner=FakeRunner(), chunk=5, once=True, runs_root=runs_root,
            clock=clock, sleep=sleep, progress=lines.append,
        )
        assert result["reason"] == "drained"
        assert old.exists()
        assert "telemetri saklama" not in "\n".join(lines)
        info = store.list_workers(now=state[0] + 1.0)[0]["info"]
        assert info["telemetry_retention_days"] == pytest.approx(0.0)
        assert info["telemetry_retention_interval_s"] == pytest.approx(3600.0)


def test_worker_telemetry_retention_interval_scans_only_when_due(tmp_path: Path) -> None:
    """Aralık dolmadan ikinci tarama olmaz; dolunca eski dosya silinir (sanal saat)."""
    runs_root = tmp_path / "runs"
    clock, sleep, state = _fake_clock(2_000_000_000.0)
    now = state[0]
    old_start = runs_root / "RI" / "telemetry" / "eski_baslangic.csv"
    _touch_telemetry(old_start, age_days=10.0, now=now)
    later = runs_root / "RI" / "telemetry" / "eski_sonra.csv"
    observations: list[tuple[float, bool]] = []

    def on_run(_scenarios: list[dict[str, Any]]) -> None:
        _touch_telemetry(later, age_days=10.0, now=now)
        assert later.exists()

    def tracked_sleep(seconds: float) -> None:
        sleep(seconds)
        observations.append((state[0] - now, later.exists()))

    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=70)[:1], def_bundle=_bundle(),
                           batch_id="RI", now=1.0, reuse=False)
        result = run_worker(
            store, runner=FakeRunner(on_run=on_run), chunk=5, once=False,
            runs_root=runs_root, idle_exit_s=300.0, poll_s=10.0,
            telemetry_retention_days=7.0, telemetry_retention_interval_s=100.0,
            clock=clock, sleep=tracked_sleep, progress=lines.append, worker_id="ri-w",
        )
        assert result["reason"] == "idle_exit" and result["jobs_done"] == 1
        assert not old_start.exists()  # başlangıç taraması
        assert not later.exists()  # interval dolunca silindi
        # Gözlem, uykudan hemen sonra (döngü başındaki taramadan önce) alınır:
        # elapsed=100 anındaki gözlem hâlâ silinmemiş dosyayı görür, sonrası görmez.
        before = [exists for elapsed, exists in observations if elapsed <= 100.0]
        after = [exists for elapsed, exists in observations if elapsed > 100.0]
        assert before and all(before), observations
        assert after and not any(after), observations
        retention_lines = [line for line in lines if "telemetri saklama:" in line]
        assert len(retention_lines) == 2  # başlangıç + 100 sn sonraki tarama


def test_worker_telemetry_retention_nonpositive_interval_runs_only_at_startup(
    tmp_path: Path,
) -> None:
    """``telemetry_retention_interval_s <= 0`` → yalnız başlangıçta bir kez tarar."""
    runs_root = tmp_path / "runs"
    clock, sleep, state = _fake_clock(2_000_000_000.0)
    now = state[0]
    old_start = runs_root / "RN" / "telemetry" / "eski_baslangic.csv"
    _touch_telemetry(old_start, age_days=10.0, now=now)
    later = runs_root / "RN" / "telemetry" / "eski_sonra.csv"

    def on_run(_scenarios: list[dict[str, Any]]) -> None:
        _touch_telemetry(later, age_days=10.0, now=now)

    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=71)[:1], def_bundle=_bundle(),
                           batch_id="RN", now=1.0, reuse=False)
        result = run_worker(
            store, runner=FakeRunner(on_run=on_run), chunk=5, once=False,
            runs_root=runs_root, idle_exit_s=500.0, poll_s=50.0,
            telemetry_retention_days=7.0, telemetry_retention_interval_s=0.0,
            clock=clock, sleep=sleep,
        )
        assert result["reason"] == "idle_exit" and result["jobs_done"] == 1
        assert not old_start.exists()
        assert later.exists()  # interval <= 0 → ikinci tarama yok


def test_worker_telemetry_retention_error_is_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``prune_telemetry`` hatası worker'ı düşürmez (yutulur, işler normal koşar)."""
    import engine.tools as tools_mod

    def boom(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("disk hatası")

    monkeypatch.setattr(tools_mod, "prune_telemetry", boom)
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=72)[:1], def_bundle=_bundle(),
                           batch_id="RE", now=1.0, reuse=False)
        result = run_worker(
            store, runner=FakeRunner(), chunk=5, once=True, runs_root=tmp_path / "runs",
            telemetry_retention_days=7.0, telemetry_retention_interval_s=3600.0,
        )
        assert result["jobs_done"] == 1 and result["reason"] == "drained"
        assert result["jobs_failed"] == 0


def test_cli_retention_and_cancel_poll_flags_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI bayrakları (``--telemetry-retention-*``, ``--cancel-poll``) worker info'ya yazılır."""
    queue_path = tmp_path / "q.sqlite3"
    runs_dir = tmp_path / "runs"
    assert main([
        "--queue", str(queue_path), "--runs-dir", str(runs_dir), "--once", "--quiet",
        "--telemetry-retention-days", "14", "--telemetry-retention-interval", "120",
        "--cancel-poll", "0.25",
    ]) == 0
    capsys.readouterr()
    with QueueStore(queue_path) as store:
        info = store.list_workers(now=1e12)[0]["info"]
        assert info["telemetry_retention_days"] == pytest.approx(14.0)
        assert info["telemetry_retention_interval_s"] == pytest.approx(120.0)
        assert info["cancel_poll_s"] == pytest.approx(0.25)


# ------------------------------------------------- W6.3: parça-içi kooperatif iptal


class _CancelAwareRunner:
    """``cancel_dir`` kabul eden sahte runner: hedef işi iptal ettirip işareti bekler."""

    def __init__(self, queue_path: Path, cancel_job_id: int, target_sid: str) -> None:
        self.queue_path = queue_path
        self.cancel_job_id = cancel_job_id
        self.target_sid = target_sid
        self.marker_name = f"{safe_name(target_sid)}.cancel"
        self.calls: list[dict[str, Any]] = []
        self.marker_seen = False

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        *,
        telemetry_dir: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Path | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append(
            {
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "cancel_dir": None if cancel_dir is None else str(cancel_dir),
            }
        )
        with QueueStore(self.queue_path) as other:
            assert other.request_cancel(self.cancel_job_id, now=time.time()) == "cancel_requested"
        if cancel_dir is not None:
            marker = cancel_dir / self.marker_name
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if marker.exists():
                    self.marker_seen = True
                    break
                time.sleep(0.01)
        out: list[dict[str, Any]] = []
        for scenario in scenarios:
            sid = scenario["scenario_id"]
            if self.marker_seen and sid == self.target_sid:
                continue  # işaretli senaryo atlanır: özet dönmez, telemetri yazılmaz
            out.append(
                {
                    "scenario_id": sid,
                    "tier": "tier1",
                    "outcome": "full_success",
                    "max_g": 2.5,
                    "failure_reasons": [],
                    "tailstrike": False,
                }
            )
        return out


def test_worker_in_chunk_cancel_watcher_skips_marked_scenario(tmp_path: Path) -> None:
    """Gözcü işaret dosyasını yazar; runner hedefi atlar; iş canceled, diğeri done, dizin temiz."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES5, seed=80)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="IC", now=1.0, reuse=False)
        job_list = store.list_jobs(batch_id="IC", order="asc")
        target = job_list[1]
        other = job_list[0]
        stale = runs_root / "IC" / "telemetry" / f"{target['scenario_id']}.csv"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("eski\n", encoding="utf-8")
        runner = _CancelAwareRunner(queue_path, int(target["id"]),
                                    str(target["scenario_id"]))
        result = run_worker(
            store, runner=runner, chunk=10, once=True, runs_root=runs_root,
            telemetry_mode="all", cancel_poll_s=0.01, heartbeat_interval_s=0.0,
            worker_id="ic-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert result["jobs_failed"] == 0
        assert len(runner.calls) == 1
        assert runner.calls[0]["cancel_dir"] == str(
            runs_root / "IC" / "cancel" / "ic-w-1-cancel"
        )
        assert runner.marker_seen is True
        canceled = store.get_job(int(target["id"]))
        assert canceled is not None and canceled["status"] == "canceled"
        assert canceled["error"] == "kullanıcı isteğiyle iptal edildi"
        assert canceled["summary"] is None and canceled["outcome"] is None
        done = store.get_job(int(other["id"]))
        assert done is not None and done["status"] == "done"
        assert done["outcome"] == "full_success"
        batch_dir = runs_root / "IC"
        assert (batch_dir / "summaries" / f"{other['scenario_id']}.json").is_file()
        assert not (batch_dir / "summaries" / f"{target['scenario_id']}.json").exists()
        assert not stale.exists()  # iptal edilen işin telemetrisi silinir
        assert not (batch_dir / "cancel").exists()  # işaret dizini temizlendi
        assert store.stats()["counts"]["canceled"] == 1


def test_worker_cancel_poll_disabled_does_not_pass_cancel_dir(tmp_path: Path) -> None:
    """``cancel_poll_s <= 0``: gözcü yok, runner'a ``cancel_dir`` geçilmez (eski davranış)."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES5, seed=81)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="IO", now=1.0, reuse=False)
        job_list = store.list_jobs(batch_id="IO", order="asc")
        target = job_list[1]
        runner = _CancelAwareRunner(queue_path, int(target["id"]),
                                    str(target["scenario_id"]))
        result = run_worker(
            store, runner=runner, chunk=10, once=True, runs_root=runs_root,
            cancel_poll_s=0.0, heartbeat_interval_s=0.0, worker_id="io-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert result["jobs_failed"] == 0
        assert len(runner.calls) == 1 and runner.calls[0]["cancel_dir"] is None
        assert runner.marker_seen is False
        assert store.get_job(int(target["id"]))["status"] == "canceled"
        assert store.get_job(int(job_list[0]["id"]))["status"] == "done"
        assert not (runs_root / "IO" / "cancel").exists()


def test_worker_runner_without_cancel_dir_param_is_not_passed_it(tmp_path: Path) -> None:
    """``cancel_dir`` kabul etmeyen eski runner: gözcü açıkken bile imza bozulmaz, iş canceled."""
    queue_path = tmp_path / "q.sqlite3"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES5, seed=82)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="IL", now=1.0, reuse=False)
        job_list = store.list_jobs(batch_id="IL", order="asc")
        target = job_list[1]

        class LegacyRunner:
            def __init__(self) -> None:
                self.calls = 0

            def run(
                self,
                scenarios: list[dict[str, Any]],
                aircraft_xml_path: str,
                autopilot_def: dict[str, Any],
                *,
                telemetry_dir: Path | None = None,
                use_twin_commands: bool = False,
                cruise_speedup: float = 1.0,
            ) -> list[dict[str, Any]]:
                self.calls += 1
                with QueueStore(queue_path) as other:
                    assert other.request_cancel(int(target["id"]), now=time.time()) == (
                        "cancel_requested"
                    )
                return [_fake_summary(s) for s in scenarios]

        legacy = LegacyRunner()
        result = run_worker(
            store, runner=legacy, chunk=10, once=True, runs_root=tmp_path / "runs",
            cancel_poll_s=0.01, heartbeat_interval_s=0.0,
        )
        assert legacy.calls == 1
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert store.get_job(int(target["id"]))["status"] == "canceled"
        assert not (tmp_path / "runs" / "IL" / "cancel").exists()


# ---------------------------------------- B1: tanım-bazlı model (aircraft_def)


def test_persistent_pool_legacy_seven_arg_entry_gets_seven_args() -> None:
    """8. argümanı kabul etmeyen eski 7 parametreli giriş eski 7'li biçimle çağrılır."""

    def legacy_entry(
        batch: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        telemetry_dir: Any = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Any = None,
    ) -> list[dict[str, Any]]:
        return [_fake_summary(s) for s in batch]

    fake_pool = _FakePool()
    runner = _PersistentPoolRunner(1, batch_size=2, timeout_s=2.0, pool=fake_pool,
                                   entry=legacy_entry)
    out = runner.run(_fake_scenarios(2), "f16.xml", {"name": "ap"},
                     aircraft_def={"aircraft_id": "jet_x"})
    assert [s["scenario_id"] for s in out] == ["s00", "s01"]
    assert len(fake_pool.calls) == 2  # plan_batches(2) → 2 dilim × 1 senaryo
    assert all(len(call[1]) == 7 for call in fake_pool.calls)
    # 8 parametreli giriş (worker_entry gibi) 8. argümanı alır.
    fake_pool2 = _FakePool()
    runner2 = _PersistentPoolRunner(1, batch_size=2, timeout_s=2.0, pool=fake_pool2,
                                    entry=_ok_entry)
    aircraft_def = {"aircraft_id": "jet_y"}
    runner2.run(_fake_scenarios(2), "f16.xml", {"name": "ap"}, aircraft_def=aircraft_def)
    assert all(len(call[1]) == 8 and call[1][7] == aircraft_def for call in fake_pool2.calls)


def test_run_isolated_forwards_aircraft_def_only_when_given() -> None:
    """``_run_isolated`` ``aircraft_def`` verilince runner'a anahtar sözcükle geçirir."""

    class DefRunner(FakeRunner):
        def run(
            self,
            scenarios: list[dict[str, Any]],
            aircraft_xml_path: str,
            autopilot_def: dict[str, Any],
            *,
            telemetry_dir: Path | None = None,
            use_twin_commands: bool = False,
            cruise_speedup: float = 1.0,
            cancel_dir: Path | None = None,
            aircraft_def: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]:
            self.calls.append({"aircraft_def": aircraft_def})
            return [_fake_summary(s) for s in scenarios]

    rows = [{"scenario_id": "s0", "failure": {"type": "none"}}]
    ad = {"aircraft_id": "jet_z", "generation": 2}
    runner = DefRunner()
    summaries, errors = _run_isolated(runner, rows, "", {"name": "ap"}, aircraft_def=ad)
    assert errors == {} and [s["scenario_id"] for s in summaries] == ["s0"]
    assert runner.calls == [{"aircraft_def": ad}]
    _run_isolated(runner, rows, "", {"name": "ap"})
    assert runner.calls[-1] == {"aircraft_def": None}


def test_process_group_passes_bundle_aircraft_def_to_accepting_runner(
    tmp_path: Path,
) -> None:
    """``_process_group`` bundle'daki ``aircraft_def``'i kabul eden runner'a geçirir."""

    class AcceptingRunner:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def run(self, scenarios, aircraft_xml_path, autopilot_def, *, telemetry_dir=None,
                use_twin_commands=False, cruise_speedup=1.0, cancel_dir=None,
                aircraft_def=None):
            self.calls.append({"aircraft_def": copy.deepcopy(aircraft_def)})
            return [_fake_summary(s) for s in scenarios]

    class KwargsRunner:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def run(self, scenarios, aircraft_xml_path, autopilot_def, **kwargs):
            self.calls.append(dict(kwargs))
            return [_fake_summary(s) for s in scenarios]

    bundle = _bundle()
    for index, (runner, check) in enumerate(
        (
            (AcceptingRunner(), lambda call: call["aircraft_def"]),
            (KwargsRunner(), lambda call: call["aircraft_def"]),
        )
    ):
        with QueueStore(tmp_path / f"q{index}.sqlite3") as store:
            rows = generate_batch(_AXES5, seed=40 + index)[:2]
            store.create_batch(rows, def_bundle=bundle, batch_id=f"AD{index}", now=1.0,
                               reuse=False)
            jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
            batch = store.get_batch(f"AD{index}")
            assert batch is not None
            result = _process_group(
                store, runner=runner, worker_id="w", jobs=jobs, batch=batch,
                runs_root=tmp_path / f"runs{index}", telemetry=False, lease_s=60.0,
                retry_delay_s=0.0, clock=time.time,
            )
            assert result["done"] == 2 and result["error"] is None
            assert len(runner.calls) == 1
            assert check(runner.calls[0]) == bundle["aircraft_def"]


def test_process_group_does_not_pass_aircraft_def_to_legacy_runner(tmp_path: Path) -> None:
    """``aircraft_def`` kabul etmeyen eski runner imzası bozulmaz (gönderilmez)."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES5, seed=45)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="LG", now=1.0, reuse=False)
        jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
        batch = store.get_batch("LG")
        assert batch is not None
        fake = FakeRunner()
        result = _process_group(
            store, runner=fake, worker_id="w", jobs=jobs, batch=batch,
            runs_root=tmp_path / "runs", telemetry=False, lease_s=60.0,
            retry_delay_s=0.0, clock=time.time,
        )
        assert result["done"] == 2 and result["error"] is None
        assert len(fake.calls) == 1
        assert "aircraft_def" not in fake.calls[0]  # eski imzaya ekstra kwarg gitmedi
        assert worker_mod._runner_accepts_aircraft_def(fake) is False
        assert worker_mod._runner_accepts_param(fake, "cancel_dir") is True
