"""W7/A4 — Motor işçisi sağlamlaştırma testleri (H05, H06, H12, H15, H19, G03, G07, G12).

Sahte runner ile: parça içi lease yenileme (kalp atışı kapalıyken de), SQLite
geçici/kalıcı hata yolları, CLI hata çıkışları (rc 2 / Ctrl+C rc 130), gerçek
``multiprocessing`` havuzunda zaman aşımı + hızlı ``close()`` + sonraki ``run()``,
``.flight_result.json`` dosyalarının iptal/politika ile silinmesi, işçi/parça
başına iptal dizini, ilerleme satırı, log dosyası, durdurma dosyası, ortam
değişkeni varsayılanları, ``--version`` ve migration bildirimi.
"""

from __future__ import annotations

import gzip
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

import engine.worker as worker_mod
from engine.store import QueueStore
from engine.worker import (
    _cleanup_cancel_dir,
    _discard_telemetry,
    _PersistentPoolRunner,
    _telemetry_candidates,
    main,
    run_worker,
    safe_name,
)
from scenarios.batch import generate_batch

_AXES_ONE = {
    "speeds_kt": [0.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}
_AXES_TWO = {
    "speeds_kt": [0.0, 10.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}


def _bundle() -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": 0.4}},
        "options": {"use_twin_commands": False, "cruise_speedup": 1.0},
    }


class _FakeRunner:
    """Deterministik sahte koşumcu; istenirse telemetri + flight_result yazar."""

    def __init__(
        self,
        *,
        sleep_s: float = 0.0,
        on_run: Any = None,
        missing: set[str] | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.sleep_s = sleep_s
        self.on_run = on_run
        self.missing = set(missing or ())
        self.close_calls = 0

    def close(self) -> None:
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
                "telemetry_dir": None if telemetry_dir is None else str(telemetry_dir),
                "cancel_dir": None if cancel_dir is None else str(cancel_dir),
            }
        )
        if self.sleep_s > 0:
            time.sleep(self.sleep_s)
        if self.on_run is not None:
            self.on_run(scenarios)
        out: list[dict[str, Any]] = []
        for scenario in scenarios:
            sid = scenario["scenario_id"]
            if telemetry_dir is not None:
                telemetry_dir.mkdir(parents=True, exist_ok=True)
                base = safe_name(sid)
                (telemetry_dir / f"{base}.csv").write_text("t,nz\n0,1\n", encoding="utf-8")
                (telemetry_dir / f"{base}.flight_result.json").write_text(
                    '{"scenario_id": "x"}', encoding="utf-8"
                )
            if sid in self.missing:
                continue
            outcome = "full_success" if scenario["failure"]["type"] == "none" else "failure"
            out.append(
                {
                    "scenario_id": sid,
                    "tier": "tier1",
                    "outcome": outcome,
                    "max_g": 2.5 if outcome == "full_success" else 4.5,
                    "failure_reasons": [] if outcome == "full_success" else ["crash"],
                    "tailstrike": False,
                }
            )
        return out


def _raw_lease_expiry(path: Path, job_id: int) -> float:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT lease_expires_at FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        assert row is not None and row[0] is not None
        return float(row[0])
    finally:
        conn.close()


def _telemetry_file_names(runs_root: Path, batch_id: str) -> list[str]:
    directory = runs_root / batch_id / "telemetry"
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir() if p.is_file())


# ------------------------------------------------------------------ H05: lease


def test_worker_renews_lease_during_chunk_even_without_heartbeat(tmp_path: Path) -> None:
    """Uzun parça sürerken lease yenilenir; heartbeat kapalı olsa bile ikinci claim işi kapmaz."""
    queue_path = tmp_path / "q.sqlite3"
    state = [1000.0]

    def clock() -> float:
        return state[0]

    def sleep(seconds: float) -> None:
        state[0] += float(seconds)

    seen: dict[str, Any] = {}
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES_ONE, seed=90)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="LR", now=1000.0, reuse=False)
        job_id = int(store.list_jobs(batch_id="LR")[0]["id"])

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            # Claim sonrası: now 1000 + lease_s 0.3 = 1000.3.
            baseline = _raw_lease_expiry(queue_path, job_id)
            seen["baseline"] = baseline
            # Yavaş koşu: sanal saat orijinal lease sınırını (1000.3) aşar; yenileme
            # thread'i gerçek zamanda lease_s/3 = 0.1 sn aralıkla çalışır.
            state[0] = 1000.2
            deadline = time.time() + 5.0
            renewed: float | None = None
            while time.time() < deadline:
                expiry = _raw_lease_expiry(queue_path, job_id)
                if expiry > baseline + 1e-6:
                    renewed = expiry
                    break
                time.sleep(0.01)
            seen["renewed"] = renewed
            # Orijinal lease 1000.3'te dolmuştu; yenilenen lease 1000.5'te dolar.
            # 1000.35 anındaki ikinci claim bu işi KAPMAMALI.
            with QueueStore(queue_path, timeout_s=2.0) as other:
                seen["stolen"] = other.claim(
                    limit=5, worker_id="rakip", lease_s=5.0, now=1000.35
                )
            seen["expiry_after_claim"] = _raw_lease_expiry(queue_path, job_id)

        result = run_worker(
            store,
            runner=_FakeRunner(on_run=on_run),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            lease_s=0.3,
            heartbeat_interval_s=0.0,
            cancel_poll_s=0.0,
            clock=clock,
            sleep=sleep,
            worker_id="lease-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_failed"] == 0
        assert seen["baseline"] == pytest.approx(1000.3)
        assert seen["renewed"] == pytest.approx(1000.5, abs=0.05)
        assert seen["stolen"] == []
        assert seen["expiry_after_claim"] == pytest.approx(seen["renewed"])
        job = store.get_job(job_id)
        assert job is not None
        assert job["status"] == "done" and job["attempts"] == 1 and job["worker_id"] == "lease-w"


# ------------------------------------------------------------- H12: DB hataları


def test_worker_complete_retries_transient_sqlite_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``complete`` ilk iki denemede ``database is locked`` verirse kısa backoff'la başarır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_ONE, seed=91)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TR", now=1.0, reuse=False)
        original = store.complete
        calls = {"n": 0}

        def flaky(job_id: int, **kwargs: Any) -> bool:
            calls["n"] += 1
            if calls["n"] <= 2:
                raise sqlite3.OperationalError("database is locked")
            return original(job_id, **kwargs)

        monkeypatch.setattr(store, "complete", flaky)
        sleeps: list[float] = []
        lines: list[str] = []
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            clock=lambda: 1000.0,
            sleep=sleeps.append,
            progress=lines.append,
            worker_id="tr-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_failed"] == 0
        assert calls["n"] == 3
        assert sleeps == [pytest.approx(0.05), pytest.approx(0.10)]
        job = store.list_jobs(batch_id="TR")[0]
        assert job["status"] == "done"
        assert not any("uyarı" in line for line in lines)


def test_worker_complete_permanent_sqlite_error_skips_job_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kalıcı SQLite hatası işçiyi düşürmez: iş loglanıp atlanır, diğer iş tamamlanır."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_TWO, seed=92)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TP", now=1.0, reuse=False)
        job_ids = [int(j["id"]) for j in store.list_jobs(batch_id="TP", order="asc")]
        original = store.complete

        def broken(job_id: int, **kwargs: Any) -> bool:
            if int(job_id) == job_ids[0]:
                raise sqlite3.OperationalError("disk I/O error")
            return original(job_id, **kwargs)

        monkeypatch.setattr(store, "complete", broken)
        lines: list[str] = []
        sleeps: list[float] = []
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=10,
            once=True,
            runs_root=tmp_path / "runs",
            progress=lines.append,
            sleep=sleeps.append,
            clock=lambda: 1000.0,
            worker_id="tp-w",
        )
        assert result["reason"] == "drained"
        assert result["jobs_done"] == 1 and result["jobs_failed"] == 1
        joined = "\n".join(lines)
        assert "uyarı" in joined and "disk I/O error" in joined
        assert any("HATA: veritabanı hatası" in line for line in lines)
        assert sleeps == [pytest.approx(0.05), pytest.approx(0.10)]
        assert store.get_job(job_ids[0])["status"] == "running"  # lease dolunca kurtarılır
        assert store.get_job(job_ids[1])["status"] == "done"


def test_worker_fail_retries_transient_sqlite_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fail`` geçici SQLite hatasında yeniden denenir; iş normal retry akışına döner."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_ONE, seed=93)[:1]
        sid = rows[0].scenario_id
        store.create_batch(rows, def_bundle=_bundle(), batch_id="TF", now=1.0, reuse=False)
        original = store.fail
        calls = {"n": 0}

        def flaky(job_id: int, **kwargs: Any) -> str | None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise sqlite3.OperationalError("database is locked")
            return original(job_id, **kwargs)

        monkeypatch.setattr(store, "fail", flaky)
        sleeps: list[float] = []
        result = run_worker(
            store,
            runner=_FakeRunner(missing={sid}),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            retry_delay_s=0.0,
            clock=lambda: 1000.0,
            sleep=sleeps.append,
        )
        assert result["jobs_failed"] == 2 and result["jobs_done"] == 0
        assert calls["n"] == 3  # 1. chunk: hata + retry; 2. chunk: başarı
        job = store.list_jobs(batch_id="TF")[0]
        assert job["status"] == "failed" and job["attempts"] == 2
        assert sleeps and sleeps[0] == pytest.approx(0.05)


def test_worker_cancel_running_retries_transient_sqlite_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``cancel_running`` geçici SQLite hatasında yeniden denenir; iş yine canceled olur."""
    queue_path = tmp_path / "q.sqlite3"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES_TWO, seed=103)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="CR", now=1.0, reuse=False)
        job_list = store.list_jobs(batch_id="CR", order="asc")
        target = job_list[1]
        original = store.cancel_running
        calls = {"n": 0}

        def flaky(job_id: int, **kwargs: Any) -> bool:
            calls["n"] += 1
            if calls["n"] == 1:
                raise sqlite3.OperationalError("database is locked")
            return original(job_id, **kwargs)

        monkeypatch.setattr(store, "cancel_running", flaky)

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            with QueueStore(queue_path) as other:
                assert other.request_cancel(int(target["id"]), now=time.time()) == (
                    "cancel_requested"
                )

        sleeps: list[float] = []
        result = run_worker(
            store,
            runner=_FakeRunner(on_run=on_run),
            chunk=10,
            once=True,
            runs_root=tmp_path / "runs",
            cancel_poll_s=0.0,
            clock=lambda: 1000.0,
            sleep=sleeps.append,
            worker_id="cr-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert calls["n"] == 2 and sleeps[0] == pytest.approx(0.05)
        assert store.get_job(int(target["id"]))["status"] == "canceled"
        assert store.get_job(int(job_list[0]["id"]))["status"] == "done"


def test_worker_loop_sqlite_error_exits_cleanly_with_db_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Döngü düzeyinde kalıcı SQLite hatası traceback yerine ``reason=db_error`` ile biter."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        def broken_claim(**_kwargs: Any) -> list[dict[str, Any]]:
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(store, "claim", broken_claim)
        lines: list[str] = []
        sleeps: list[float] = []
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            progress=lines.append,
            sleep=sleeps.append,
            clock=lambda: 1000.0,
            worker_id="db-w",
        )
        assert result["reason"] == "db_error" and result["chunks"] == 0
        assert sleeps == [pytest.approx(0.05), pytest.approx(0.10)]
        joined = "\n".join(lines)
        assert "motor durdu (db_error)" in joined and "kuyruk hatası" in joined
        worker = store.list_workers(now=1000.0)[0]
        assert worker["status"] == "stopped"


def test_main_error_paths_exit_2_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Bozuk dosya / dizin yolu / bilinmeyen şema / runs-dir dosyası → ``Hata:`` + rc 2."""
    corrupt = tmp_path / "bozuk.sqlite3"
    corrupt.write_bytes(b"bu bir sqlite dosyasi degil")
    assert main(["--queue", str(corrupt), "--once", "--quiet"]) == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "Traceback" not in err

    qdir = tmp_path / "qdir"
    qdir.mkdir()
    assert main(["--queue", str(qdir), "--once", "--quiet"]) == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "Traceback" not in err

    schema_bad = tmp_path / "sema.sqlite3"
    conn = sqlite3.connect(str(schema_bad))
    try:
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', 'w6_queue/9')")
        conn.commit()
    finally:
        conn.close()
    assert main(["--queue", str(schema_bad), "--once", "--quiet"]) == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "Traceback" not in err

    runs_file = tmp_path / "runs_file"
    runs_file.write_text("x", encoding="utf-8")
    queue_ok = tmp_path / "ok.sqlite3"
    assert main(
        ["--queue", str(queue_ok), "--runs-dir", str(runs_file), "--once", "--quiet"]
    ) == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "Traceback" not in err


def test_main_error_line_written_to_log_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bozuk.sqlite3"
    bad.write_bytes(b"xxxx not sqlite")
    log_path = tmp_path / "logs" / "worker.log"
    rc = main(
        ["--queue", str(bad), "--once", "--quiet", "--log-file", str(log_path)]
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and captured.out == ""
    text = log_path.read_text(encoding="utf-8")
    assert "Hata:" in text


class _InterruptRunner:
    def __init__(self) -> None:
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        raise KeyboardInterrupt


def test_run_worker_interrupted_returns_reason_and_main_exit_130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+C: ``run_worker`` ``interrupted`` döner, iptal dizini temizlenir, CLI rc 130."""
    queue_path = tmp_path / "q.sqlite3"
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES_ONE, seed=94)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="KI", now=1.0, reuse=False)
        runner = _InterruptRunner()
        result = run_worker(
            store,
            runner=runner,
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            cancel_poll_s=0.01,
            worker_id="ki-w",
        )
        assert result["reason"] == "interrupted" and result["chunks"] == 0
        assert runner.close_calls == 1
        assert not (tmp_path / "runs" / "KI" / "cancel").exists()

    def fake_run_worker(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "worker_id": "x",
            "chunks": 0,
            "jobs_done": 0,
            "jobs_canceled": 0,
            "jobs_failed": 0,
            "reason": "interrupted",
            "started_at": 1.0,
            "finished_at": 2.0,
        }

    monkeypatch.setattr(worker_mod, "run_worker", fake_run_worker)
    assert main(["--queue", str(queue_path), "--once", "--quiet"]) == 130

    def raising_run_worker(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise KeyboardInterrupt

    monkeypatch.setattr(worker_mod, "run_worker", raising_run_worker)
    assert main(["--queue", str(queue_path), "--once", "--quiet"]) == 130


# --------------------------------------------------------------- H15: havuz


class _MiniPool:
    def __init__(self) -> None:
        self.closed = 0
        self.terminated = 0
        self.joined = 0

    def close(self) -> None:
        self.closed += 1

    def terminate(self) -> None:
        self.terminated += 1

    def join(self) -> None:
        self.joined += 1


def _pool_test_entry(
    scenarios: list[dict[str, Any]],
    aircraft_xml_path: str,
    autopilot_def: dict[str, Any],
    telemetry_dir: Any = None,
    use_twin_commands: bool = False,
    cruise_speedup: float = 1.0,
    cancel_dir: Any = None,
) -> list[dict[str, Any]]:
    if any(s["scenario_id"] == "slow" for s in scenarios):
        # Watchdog (0.3 sn) için "takılı" görev; 5 sn, terminate/join bozulsa
        # bile en kötü bekleme süresini 20 sn yerine 5 sn ile sınırlar.
        time.sleep(5.0)
    return [
        {
            "scenario_id": s["scenario_id"],
            "tier": "tier1",
            "outcome": "full_success",
            "max_g": 2.0,
            "failure_reasons": [],
            "tailstrike": False,
        }
        for s in scenarios
    ]


def test_persistent_pool_close_with_pending_task_terminates() -> None:
    pool = _MiniPool()
    runner = _PersistentPoolRunner(1, timeout_s=1.0, pool=pool, entry=_pool_test_entry)
    runner._pending_tasks = 2  # takılı/bekleyen görev var gibi
    runner.close()
    assert pool.terminated == 1 and pool.joined == 1 and pool.closed == 0
    runner.close()  # idempotent
    assert pool.terminated == 1 and pool.joined == 1 and pool.closed == 0


def test_persistent_pool_timeout_terminates_pool_close_fast_and_next_run_works() -> None:
    """1 işçili gerçek havuz: 5 sn uyuyan görev 0.3 sn'de düşer, close() hızlı, sonraki run çalışır."""
    slow = [{"scenario_id": "slow", "failure": {"type": "none"}}]
    fast = [{"scenario_id": "fast", "failure": {"type": "none"}}]
    runner = _PersistentPoolRunner(1, batch_size=1, timeout_s=0.3, entry=_pool_test_entry)
    out = runner.run(slow, "", {})
    assert len(out) == 1
    assert out[0]["scenario_id"] == "slow"
    assert out[0]["outcome"] == "failure"
    assert out[0]["failure_reasons"] == [] and out[0]["max_g"] == 0.0
    assert runner._pool is None  # havuz terminate+join edildi, sonraki run taze kurar

    started = time.perf_counter()
    runner.close()
    # close() hızlı olmalı (havuz zaten terminate+join edilmiş); eşik yüklü
    # CI/CPU paylaşımında flake olmayacak kadar geniş tutulur.
    assert time.perf_counter() - started < 10.0

    runner._timeout_s = 30.0  # spawn + hızlı görev için yüklü makinede de rahat süre
    out2 = runner.run(fast, "", {})
    assert len(out2) == 1 and out2[0]["scenario_id"] == "fast"
    assert out2[0]["outcome"] == "full_success" and out2[0]["max_g"] == 2.0
    runner.close(terminate=True)


# ------------------------------------- H06-worker: flight_result dosyaları


def test_discard_telemetry_removes_csv_gz_and_flight_result_for_safe_name(tmp_path: Path) -> None:
    directory = tmp_path / "telemetry"
    directory.mkdir()
    for name in (
        "sc_1.csv",
        "sc_1.csv.gz",
        "sc_1.flight_result.json",
        "sc_2.csv",
        "sc_2.flight_result.json",
    ):
        (directory / name).write_text("x", encoding="utf-8")
    assert sorted(p.name for p in _telemetry_candidates(directory, "sc:1")) == [
        "sc_1.csv",
        "sc_1.csv.gz",
        "sc_1.flight_result.json",
    ]
    _discard_telemetry(directory, "sc:1")
    assert _telemetry_candidates(directory, "sc:1") == []
    assert sorted(p.name for p in directory.iterdir()) == [
        "sc_2.csv",
        "sc_2.flight_result.json",
    ]


def test_worker_cancel_and_policy_remove_flight_result_files(tmp_path: Path) -> None:
    """İptal ve politika dışı senaryoların ``.flight_result.json`` dosyaları da silinir."""
    queue_path = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    # (a) iptal edilen işin flight_result dosyası silinir; diğerininki kalır.
    with QueueStore(queue_path) as store:
        rows = generate_batch(_AXES_TWO, seed=96)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="FC", now=1.0, reuse=False)
        job_list = store.list_jobs(batch_id="FC", order="asc")
        target = job_list[1]

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            with QueueStore(queue_path) as other:
                assert other.request_cancel(int(target["id"]), now=time.time()) == (
                    "cancel_requested"
                )

        result = run_worker(
            store,
            runner=_FakeRunner(on_run=on_run),
            chunk=10,
            once=True,
            runs_root=runs_root,
            telemetry_mode="all",
            cancel_poll_s=0.0,
            worker_id="fc-w",
        )
        assert result["jobs_done"] == 1 and result["jobs_canceled"] == 1
        assert _telemetry_file_names(runs_root, "FC") == sorted(
            [f"{rows[0].scenario_id}.csv", f"{rows[0].scenario_id}.flight_result.json"]
        )
        canceled_sid = target["scenario_id"]
        assert not (runs_root / "FC" / "telemetry" / f"{canceled_sid}.flight_result.json").exists()

    # (b) failed + gzip: başarısızın csv.gz + flight_result kalır; başarının ikisi de silinir.
    axes = {**_AXES_ONE, "speeds_kt": [10.0], "failure_types": ["none", "engine"]}
    with QueueStore(queue_path) as store:
        rows2 = generate_batch(axes, seed=97)
        ok_row = next(r for r in rows2 if r.scenario["failure"]["type"] == "none")
        bad_row = next(r for r in rows2 if r.scenario["failure"]["type"] != "none")
        store.create_batch(rows2, def_bundle=_bundle(), batch_id="FF", now=2.0, reuse=False)
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=10,
            once=True,
            runs_root=runs_root,
            telemetry_mode="failed",
            telemetry_gzip=True,
            worker_id="ff-w",
        )
        assert result["jobs_done"] == 2
        assert _telemetry_file_names(runs_root, "FF") == sorted(
            [f"{bad_row.scenario_id}.csv.gz", f"{bad_row.scenario_id}.flight_result.json"]
        )
        assert not (runs_root / "FF" / "telemetry" / f"{ok_row.scenario_id}.csv").exists()
        assert not (
            runs_root / "FF" / "telemetry" / f"{ok_row.scenario_id}.flight_result.json"
        ).exists()
        with gzip.open(
            runs_root / "FF" / "telemetry" / f"{bad_row.scenario_id}.csv.gz", "rt",
            encoding="utf-8",
        ) as fh:
            assert fh.read() == "t,nz\n0,1\n"

    # (c) first (N=2): kota senaryo başına sayılır; 2 senaryonun csv+flight_result'ı kalır.
    with QueueStore(queue_path) as store:
        axes4 = {**_AXES_ONE, "speeds_kt": [0.0, 10.0, 20.0, 30.0]}
        rows3 = generate_batch(axes4, seed=98)
        store.create_batch(rows3, def_bundle=_bundle(), batch_id="FQ", now=3.0, reuse=False)
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=2,
            once=True,
            runs_root=runs_root,
            telemetry_mode="first",
            telemetry_first_n=2,
            worker_id="fq-w",
        )
        assert result["chunks"] == 2 and result["jobs_done"] == 4
        expected = sorted(
            name
            for row in rows3[:2]
            for name in (f"{row.scenario_id}.csv", f"{row.scenario_id}.flight_result.json")
        )
        assert _telemetry_file_names(runs_root, "FQ") == expected


# ------------------------------------------------- H19: iptal dizini çakışması


def test_worker_cancel_dirs_are_per_worker_and_chunk_and_cleaned(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_TWO, seed=99)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="CD", now=1.0, reuse=False)
        fake = _FakeRunner()
        result = run_worker(
            store,
            runner=fake,
            chunk=1,
            once=True,
            runs_root=runs_root,
            cancel_poll_s=0.01,
            heartbeat_interval_s=0.0,
            worker_id="w19",
            telemetry_mode="none",
        )
        assert result["chunks"] == 2 and result["jobs_done"] == 2
        cancel_dirs = [call["cancel_dir"] for call in fake.calls]
        assert cancel_dirs == [
            str(runs_root / "CD" / "cancel" / "w19-1-cancel"),
            str(runs_root / "CD" / "cancel" / "w19-2-cancel"),
        ]
        assert cancel_dirs[0] != cancel_dirs[1]
        assert not (runs_root / "CD" / "cancel").exists()  # boş kalan üst dizin kaldırıldı


def test_cleanup_cancel_dir_keeps_other_workers_markers(tmp_path: Path) -> None:
    root = tmp_path / "B" / "cancel"
    dir_a = root / "wa-1-cancel"
    dir_b = root / "wb-1-cancel"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)
    (dir_a / "s1.cancel").write_text("cancel\n", encoding="utf-8")
    (dir_b / "s2.cancel").write_text("cancel\n", encoding="utf-8")
    _cleanup_cancel_dir(dir_a)
    assert not dir_a.exists()
    assert (dir_b / "s2.cancel").exists()  # diğer işçinin işareti silinmedi
    assert root.is_dir()
    _cleanup_cancel_dir(dir_b)
    assert not dir_b.exists() and not root.exists()  # son işçi çıkınca üst dizin de gider


# ----------------------------------------------------------- G03: CLI ekleri


def test_worker_stop_file_finishes_current_chunk_and_empty_wait(tmp_path: Path) -> None:
    stop_path = tmp_path / "STOP"
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_TWO, seed=100)[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="SF", now=1.0, reuse=False)

        def on_run(_scenarios: list[dict[str, Any]]) -> None:
            stop_path.write_text("dur\n", encoding="utf-8")

        result = run_worker(
            store,
            runner=_FakeRunner(on_run=on_run),
            chunk=1,
            once=False,
            runs_root=runs_root,
            stop_file=stop_path,
            cancel_poll_s=0.0,
            worker_id="sf-w",
        )
        assert result["reason"] == "stopped"
        assert result["chunks"] == 1 and result["jobs_done"] == 1
        assert store.stats()["counts"]["pending"] == 1  # ikinci işe başlanmadı

    # Boş bekleme döngüsünde de kontrol: sleep sırasında beliren dosya çıkışı sağlar.
    stop2 = tmp_path / "STOP2"
    sleeps: list[float] = []
    state = [500.0]

    def sleep_and_stop(seconds: float) -> None:
        sleeps.append(seconds)
        state[0] += float(seconds)
        stop2.write_text("dur\n", encoding="utf-8")

    with QueueStore(tmp_path / "q2.sqlite3") as store:
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=5,
            once=False,
            poll_s=0.5,
            runs_root=runs_root,
            stop_file=stop2,
            clock=lambda: state[0],
            sleep=sleep_and_stop,
            worker_id="sf2-w",
        )
        assert result["reason"] == "stopped" and result["chunks"] == 0
        assert sleeps == [pytest.approx(0.5)]


def test_cli_log_file_progress_interval_and_stop_file_info(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    queue_path = tmp_path / "q.sqlite3"
    runs_dir = tmp_path / "runs"
    log_path = tmp_path / "logs" / "worker.log"
    rc = main(
        [
            "--queue", str(queue_path), "--runs-dir", str(runs_dir), "--once", "--quiet",
            "--log-file", str(log_path), "--progress-interval", "5",
        ]
    )
    assert rc == 0
    assert capsys.readouterr().out == ""
    text = log_path.read_text(encoding="utf-8")
    assert "motor başladı" in text
    assert "motor durdu (drained)" in text
    assert "Özet:" in text
    with QueueStore(queue_path) as store:
        info = store.list_workers(now=1e12)[0]["info"]
        assert info["progress_interval_s"] == pytest.approx(5.0)
        assert info["log_file"] == str(log_path)
        assert info["stop_file"] is None

    stop_path = tmp_path / "STOP"
    stop_path.write_text("dur\n", encoding="utf-8")
    log2 = tmp_path / "logs" / "worker2.log"
    rc = main(
        [
            "--queue", str(queue_path), "--runs-dir", str(runs_dir), "--once",
            "--log-file", str(log2), "--stop-file", str(stop_path),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "motor durdu (stopped)" in out
    assert "çıkış nedeni stopped" in out
    assert "motor durdu (stopped)" in log2.read_text(encoding="utf-8")
    with QueueStore(queue_path) as store:
        infos = [w["info"] for w in store.list_workers(now=1e12)]
        assert any(i.get("stop_file") == str(stop_path) for i in infos)


def test_progress_interval_emits_lines_during_chunk_and_wait(tmp_path: Path) -> None:
    lines: list[str] = []
    with QueueStore(tmp_path / "q1.sqlite3") as store:
        rows = generate_batch(_AXES_ONE, seed=101)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="PR", now=1.0, reuse=False)
        result = run_worker(
            store,
            runner=_FakeRunner(sleep_s=0.6),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            progress_interval_s=0.03,
            progress=lines.append,
            worker_id="pr-w",
        )
        assert result["jobs_done"] == 1
    progress_lines = [line for line in lines if "[pr-w] ilerleme:" in line]
    assert progress_lines, lines
    assert any(
        "parça 0 · tamam 0 · iptal 0 · hata 0" in line
        and "iş/dk" in line
        and "kuyrukta bekleyen" in line
        for line in progress_lines
    )

    wait_lines: list[str] = []
    with QueueStore(tmp_path / "q2.sqlite3") as store:
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=5,
            once=False,
            idle_exit_s=0.25,
            poll_s=0.02,
            runs_root=tmp_path / "runs",
            progress_interval_s=0.03,
            progress=wait_lines.append,
            worker_id="wait-w",
        )
        assert result["reason"] == "idle_exit" and result["chunks"] == 0
        info = store.list_workers(now=time.time() + 1.0)[0]["info"]
        assert info["progress_interval_s"] == pytest.approx(0.03)
    waiting = [line for line in wait_lines if "[wait-w] ilerleme:" in line]
    assert waiting, wait_lines
    assert any("kuyrukta bekleyen 0" in line for line in waiting)


# ------------------------------------------------- G12 / G07 / migration / CLI


def test_worker_env_defaults_queue_and_runs_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_queue = tmp_path / "envq" / "q.sqlite3"
    env_runs = tmp_path / "envruns"
    monkeypatch.setenv("EVO_QUEUE", str(env_queue))
    monkeypatch.setenv("EVO_RUNS_DIR", str(env_runs))
    args = worker_mod._build_parser().parse_args([])
    assert args.queue == str(env_queue)
    assert args.runs_dir == str(env_runs)
    assert main(["--once", "--quiet"]) == 0
    assert env_queue.is_file()
    assert env_runs.is_dir()

    monkeypatch.setenv("EVO_QUEUE", "")
    monkeypatch.delenv("EVO_RUNS_DIR", raising=False)
    args = worker_mod._build_parser().parse_args([])
    assert args.queue == "artifacts/w6_queue/queue.sqlite3"
    assert args.runs_dir == "artifacts/w6_runs"


def test_worker_version_help_and_invalid_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    try:
        from importlib import metadata

        expected_version = metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — pragma: no cover
        expected_version = "0.0.0"
    with pytest.raises(SystemExit) as ver:
        main(["--version"])
    assert ver.value.code == 0
    assert expected_version in capsys.readouterr().out

    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    for flag in ("--progress-interval", "--log-file", "--stop-file", "--version"):
        assert flag in help_text

    queue_path = str(tmp_path / "q.sqlite3")
    invalid = [
        ["--workers", "0"],
        ["--chunk", "0"],
        ["--lease", "0"],
        ["--lease", "nan"],
        ["--lease", "inf"],
        ["--poll", "-1"],
        ["--poll", "nan"],
        ["--retry-delay", "-0.1"],
        ["--retry-delay", "nan"],
        ["--max-chunks", "0"],
        ["--max-chunks", "-3"],
        ["--retry-max-delay", "inf"],
        ["--retry-max-delay", "nan"],
        ["--cancel-poll", "-1"],
        ["--cancel-poll", "nan"],
        ["--heartbeat-interval", "-1"],
        ["--heartbeat-interval", "inf"],
        ["--progress-interval", "-1"],
        ["--progress-interval", "nan"],
        ["--idle-exit", "nan"],
        ["--aging", "inf"],
        ["--telemetry-retention-days", "nan"],
        ["--telemetry-first", "-1"],
    ]
    for extra in invalid:
        with pytest.raises(SystemExit) as bad:
            main(["--queue", queue_path, *extra])
        assert bad.value.code == 2, extra
        assert capsys.readouterr().err  # parser.error mesajı stderr'e yazılır


def test_worker_announces_queue_migration_note(tmp_path: Path) -> None:
    lines: list[str] = []
    with QueueStore(tmp_path / "q.sqlite3") as store:
        # A3'ün QueueStore'u açılışta ``migration_note`` alanını tutar; yükseltme
        # sonrası dolu hâlini burada taklit ediyoruz.
        store.migration_note = "w6_queue/2 → w6_queue/3"
        result = run_worker(
            store,
            runner=_FakeRunner(),
            chunk=5,
            once=True,
            runs_root=tmp_path / "runs",
            progress=lines.append,
            worker_id="mig-w",
        )
        assert result["reason"] == "drained"
    assert any(
        "Kuyruk w6_queue/2 → w6_queue/3 yükseltildi" in line for line in lines
    ), lines


def test_worker_telemetry_none_writes_no_telemetry_dir(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(_AXES_ONE, seed=102)[:1]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="NT", now=1.0, reuse=False)
        fake = _FakeRunner()
        result = run_worker(
            store,
            runner=fake,
            chunk=5,
            once=True,
            runs_root=runs_root,
            telemetry_mode="none",
            worker_id="nt-w",
        )
        assert result["jobs_done"] == 1
        assert fake.calls[0]["telemetry_dir"] is None
        assert not (runs_root / "NT" / "telemetry").exists()
