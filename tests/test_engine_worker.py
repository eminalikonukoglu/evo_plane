"""W6 — Motor işçisi (``engine.worker``) testleri (sahte runner ile, gerçek uçuş yok).

Kapsam: kuyruğu boşaltma (drain), parti tanım/seçeneklerinin runner'a geçmesi,
özet dosyalarının yazılması, runner istisnasında retry, eksik özet, geçersiz
özet, karışık partilerin gruplanması, ``--max-chunks``/``--idle-exit``, süresi
dolmuş lease kurtarma, telemetri dizini ve CLI (boş kuyruk). W6.1: uzun koşuda
kalp atışı thread'i, kooperatif iptal (runner öncesi/sonrası), telemetri
politikaları (all/failed/first/none/gzip), altyapı hatası tespiti.
"""

from __future__ import annotations

import copy
import gzip
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from engine.store import QueueStore
from engine.worker import main, run_worker, safe_name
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
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.raise_times = raise_times
        self.missing = set(missing or ())
        self.bad_outcome_for = bad_outcome_for
        self.max_g = max_g
        self.sleep_s = sleep_s
        self.on_run = on_run
        self.summary_overrides = {
            sid: dict(fields) for sid, fields in (summary_overrides or {}).items()
        }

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
        self.calls.append(
            {
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "aircraft_xml_path": aircraft_xml_path,
                "autopilot_def": copy.deepcopy(autopilot_def),
                "telemetry_dir": None if telemetry_dir is None else str(telemetry_dir),
                "use_twin_commands": use_twin_commands,
                "cruise_speedup": cruise_speedup,
            }
        )
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        if self.on_run is not None:
            self.on_run(scenarios)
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
    """Runner ilk çağrıda patlar → işler pending'e döner (attempts 1); ikinci turda tamamlanır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.create_batch(generate_batch(_AXES5, seed=2)[:2], def_bundle=_bundle(), batch_id="R1", now=1.0)
        fake = FakeRunner(raise_times=1)
        result = run_worker(store, runner=fake, chunk=10, once=True, runs_root=tmp_path / "runs",
                            retry_delay_s=0.0)
        assert result["chunks"] == 2 and result["jobs_done"] == 2 and result["jobs_failed"] == 2
        assert len(fake.calls) == 2
        jobs = store.list_jobs(batch_id="R1", order="asc")
        assert all(j["status"] == "done" and j["attempts"] == 2 and j["error"] is None for j in jobs)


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
                 "--heartbeat-interval"):
        assert flag in help_text
    queue_path = tmp_path / "q.sqlite3"
    assert main(["--queue", str(queue_path), "--once", "--quiet"]) == 0
    with QueueStore(queue_path) as store:
        workers = store.list_workers(now=1e12)
        assert len(workers) == 1 and workers[0]["status"] == "stopped"
        assert workers[0]["info"]["telemetry_mode"] == "none"
    assert main(["--queue", str(queue_path), "--chunk", "0"]) == 2
    assert main(["--queue", str(queue_path), "--workers", "0"]) == 2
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
