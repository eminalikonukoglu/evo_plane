"""W6 — Motor işçisi (``engine.worker``) testleri (sahte runner ile, gerçek uçuş yok).

Kapsam: kuyruğu boşaltma (drain), parti tanım/seçeneklerinin runner'a geçmesi,
özet dosyalarının yazılması, runner istisnasında retry, eksik özet, geçersiz
özet, karışık partilerin gruplanması, ``--max-chunks``/``--idle-exit``, süresi
dolmuş lease kurtarma, telemetri dizini ve CLI (boş kuyruk).
"""

from __future__ import annotations

import copy
import json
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
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.raise_times = raise_times
        self.missing = set(missing or ())
        self.bad_outcome_for = bad_outcome_for
        self.max_g = max_g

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
            out.append(
                {
                    "scenario_id": sid,
                    "tier": 1,
                    "outcome": outcome,
                    "max_g": self.max_g if outcome == "full_success" else self.max_g + 1.5,
                    "failure_reasons": [] if outcome == "full_success" else ["crash"],
                    "tailstrike": False,
                }
            )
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
    queue_path = tmp_path / "q.sqlite3"
    assert main(["--queue", str(queue_path), "--once", "--quiet"]) == 0
    with QueueStore(queue_path) as store:
        workers = store.list_workers(now=1e12)
        assert len(workers) == 1 and workers[0]["status"] == "stopped"
    assert main(["--queue", str(queue_path), "--chunk", "0"]) == 2
    assert main(["--queue", str(queue_path), "--workers", "0"]) == 2
