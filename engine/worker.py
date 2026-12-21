"""W6 — Motor işçisi (``engine.worker``): kuyruktan çeker, koşar, sonucu yazar.

Kullanım::

    python -m engine.worker --queue artifacts/w6_queue/queue.sqlite3 \
        --workers 5 --chunk 10 --poll 1.0 --runs-dir artifacts/w6_runs

Akış (her döngü):

1. ``store.claim(limit=chunk, worker_id, lease_s)`` → sahiplenilen işler (yoksa
   poll / çıkış koşulları).
2. İşler partiye (``batch_id``) göre gruplanır; parti tanım paketi (``aircraft_def``
   + ``autopilot_def`` + ``options``) önbellekten alınır.
3. ``runner.run(scenarios, "", autopilot_def, telemetry_dir=…,
   use_twin_commands=…, cruise_speedup=…)`` çağrılır. Varsayılan runner
   ``runner_jsbsim.runner.Tier1Runner``'dır (gerçek JSBSim + PX4 ikizi; tembel
   import). Testler ``runner=`` ile sahte bir runner enjekte eder.
4. Dönen ``flight_summary`` kayıtları senaryo kimliğiyle eşlenir; her iş için
   ``runs/<batch_id>/summaries/<scenario_id>.json`` yazılır ve
   ``store.complete`` ile kuyruk güncellenir. Özet dönmeyen işler
   ``store.fail(retry=True)`` ile kapatılır (deneme hakkı bitince ``failed``).
   Runner istisnası parçadaki tüm işleri aynı kuralla yeniden dener.

İşçi kalp atışı her döngüde ``workers`` tablosuna yazılır; admin paneli
``alive`` bayrağını kalp atışı yaşından hesaplar (varsayılan 30 sn).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from engine.store import QueueStore, normalize_def_bundle

#: Varsayılan koşum çıktı kökü (gitignored).
DEFAULT_RUNS_ROOT: str = "artifacts/w6_runs"
#: Güvenli dosya adı için izinli karakterler dışındakiler ``_`` yapılır.
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_name(text: str) -> str:
    """Senaryo/parti kimliğini dosya adı güvenli hale getirir (yol geçişi yok)."""
    cleaned = _UNSAFE_NAME.sub("_", str(text)).strip("._") or "x"
    return cleaned[:120]


def default_runner_factory(workers: int) -> Callable[[], Any]:
    """Gerçek ``Tier1Runner`` üreten fabrika (jsbsim tembel import edilir)."""

    def factory() -> Any:
        from runner_jsbsim.runner import Tier1Runner  # tembel: jsbsim yalnız koşumda yüklenir

        return Tier1Runner(workers=max(1, int(workers)))

    return factory


def _write_summary(run_root: Path, scenario_id: str, summary: dict[str, Any]) -> Path:
    """Senaryo özetini ``runs/<batch>/summaries/<id>.json`` olarak yazar."""
    target = run_root / "summaries" / f"{safe_name(scenario_id)}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return target


def _process_group(
    store: QueueStore,
    *,
    runner: Any,
    worker_id: str,
    jobs: list[dict[str, Any]],
    batch: dict[str, Any],
    runs_root: Path,
    telemetry: bool,
    lease_s: float,
    retry_delay_s: float,
    clock: Callable[[], float],
) -> dict[str, Any]:
    """Aynı partiden bir iş grubunu koşar ve sonuçları kuyruğa yazar."""
    batch_id = str(batch["batch_id"])
    bundle = normalize_def_bundle(batch["def_bundle"])
    autopilot_def = bundle["autopilot_def"]
    options = bundle["options"]
    lease_token = str(jobs[0]["lease_token"])
    job_ids = [int(j["id"]) for j in jobs]
    batch_run_dir = runs_root / safe_name(batch_id)
    telemetry_dir = (batch_run_dir / "telemetry") if telemetry else None
    if telemetry_dir is not None:
        telemetry_dir.mkdir(parents=True, exist_ok=True)
    scenarios = [j["scenario"] for j in jobs]
    # Uzun parça koşumunda lease dolmasın: koşumdan hemen önce uzat.
    store.renew_lease(job_ids, lease_token=lease_token, lease_s=lease_s, now=clock())
    started = clock()
    done = failed = 0
    try:
        summaries = runner.run(
            scenarios,
            "",
            autopilot_def,
            telemetry_dir=telemetry_dir,
            use_twin_commands=bool(options["use_twin_commands"]),
            cruise_speedup=float(options["cruise_speedup"]),
        )
    except Exception as exc:  # noqa: BLE001 — parça hatası işleri yeniden dener
        for job_id in job_ids:
            store.fail(
                job_id,
                lease_token=lease_token,
                error=f"runner hatası: {type(exc).__name__}: {exc}",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
        return {"done": 0, "failed": len(job_ids), "elapsed_s": clock() - started, "error": str(exc)}

    elapsed = clock() - started
    by_id: dict[str, dict[str, Any]] = {}
    if isinstance(summaries, Sequence):
        for summary in summaries:
            if isinstance(summary, dict) and isinstance(summary.get("scenario_id"), str):
                by_id[str(summary["scenario_id"])] = summary
    for job in jobs:
        sid = str(job["scenario_id"])
        summary = by_id.get(sid)
        if summary is None:
            store.fail(
                int(job["id"]),
                lease_token=lease_token,
                error="runner bu senaryo için flight_summary döndürmedi",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
            failed += 1
            continue
        try:
            _write_summary(batch_run_dir, sid, summary)
        except (OSError, ValueError, TypeError) as exc:
            store.fail(
                int(job["id"]),
                lease_token=lease_token,
                error=f"özet dosyası yazılamadı: {exc}",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
            failed += 1
            continue
        wall_s: float | None = None
        raw_wall = summary.get("wall_s")
        if isinstance(raw_wall, (int, float)) and not isinstance(raw_wall, bool):
            wall_s = float(raw_wall)
        elif len(jobs) == 1:
            wall_s = elapsed
        try:
            ok = store.complete(
                int(job["id"]),
                lease_token=lease_token,
                summary=summary,
                run_dir=str(batch_run_dir),
                wall_s=wall_s,
                now=clock(),
            )
        except (TypeError, ValueError) as exc:
            store.fail(
                int(job["id"]),
                lease_token=lease_token,
                error=f"geçersiz flight_summary: {exc}",
                retry=False,
                now=clock(),
            )
            failed += 1
            continue
        if ok:
            done += 1
        else:
            failed += 1  # lease kaybedildi (iş başka işçiye geçmiş olabilir)
    return {"done": done, "failed": failed, "elapsed_s": elapsed, "error": None}


def run_worker(
    store: QueueStore,
    *,
    worker_id: str | None = None,
    runner: Any = None,
    runner_factory: Callable[[], Any] | None = None,
    workers: int = 1,
    chunk: int = 10,
    poll_s: float = 1.0,
    once: bool = False,
    max_chunks: int = 0,
    idle_exit_s: float = 0.0,
    lease_s: float = 600.0,
    retry_delay_s: float = 5.0,
    runs_root: str | Path = DEFAULT_RUNS_ROOT,
    telemetry: bool = False,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """İşçi döngüsü: kuyruktan çek → koş → yaz; çıkış koşuluna kadar sürer.

    Args:
        store: Açık ``QueueStore``.
        worker_id: İşçi kimliği (varsayılan: ``w-<host>-<pid>-<4hex>``).
        runner / runner_factory: Koşumcu nesnesi (``.run(...)``) ya da onu üreten
            fabrika; ikisi de yoksa ``Tier1Runner(workers=workers)``.
        workers: Varsayılan runner'ın Tier-1 işçi süreç sayısı.
        chunk: Tek ``claim``'de sahiplenilecek en çok iş sayısı (parti başına
            ayrı koşulur).
        poll_s: Kuyruk boşken bekleme (saniye).
        once: Kuyruk boşalınca çık (drain-and-exit).
        max_chunks: En çok kaç parça koştuktan sonra çık (0 = sınırsız).
        idle_exit_s: Bu süre boyunca boş kalırsa çık (0 = kapalı).
        lease_s: Sahiplenilen işler için lease süresi (saniye).
        retry_delay_s: Başarısız işin yeniden denenmeden önce bekleme süresi.
        runs_root: Koşum çıktı kökü (``runs_root/<batch_id>/summaries/…``).
        telemetry: ``True`` → 100 Hz telemetri CSV'leri de yazılır.
        clock, sleep, progress, host: Test/gözlem enjeksiyonu.

    Returns:
        ``{"worker_id", "chunks", "jobs_done", "jobs_failed", "reason",
        "started_at", "finished_at"}``.
    """
    if chunk < 1:
        raise ValueError("chunk ≥ 1 olmalı")
    if runner is not None and runner_factory is not None:
        raise ValueError("runner ile runner_factory birlikte verilemez")
    if runner is None:
        runner = (runner_factory or default_runner_factory(workers))()
    runs_root_path = Path(runs_root)
    runs_root_path.mkdir(parents=True, exist_ok=True)
    host_name = host or socket.gethostname()
    started_at = clock()
    if worker_id is None:
        worker_id = f"w-{safe_name(host_name)}-{os.getpid()}-{secrets.token_hex(2)}"
    notify = progress if callable(progress) else (lambda _msg: None)
    store.register_worker(
        worker_id,
        pid=os.getpid(),
        host=host_name,
        info={
            "workers": int(workers),
            "chunk": int(chunk),
            "runs_root": str(runs_root_path),
            "telemetry": bool(telemetry),
            "pid": os.getpid(),
        },
        now=started_at,
    )
    chunks = 0
    jobs_done = 0
    jobs_failed = 0
    reason = "max_chunks"
    idle_since: float | None = None
    batch_cache: dict[str, dict[str, Any]] = {}
    notify(
        f"[{worker_id}] motor başladı · kuyruk={store.path} · workers={workers} · "
        f"chunk={chunk} · once={once}"
    )
    try:
        while True:
            if max_chunks and chunks >= max_chunks:
                reason = "max_chunks"
                break
            jobs = store.claim(limit=chunk, worker_id=worker_id, lease_s=lease_s, now=clock())
            if not jobs:
                store.heartbeat_worker(
                    worker_id,
                    status="idle",
                    chunks_done=chunks,
                    jobs_done=jobs_done,
                    jobs_failed=jobs_failed,
                    now=clock(),
                )
                now = clock()
                if once:
                    # Gecikmeli (retry_delay) bekleyen işler varsa kuyruk boş değildir.
                    if store.stats(now=now)["counts"]["pending"] == 0:
                        reason = "drained"
                        break
                else:
                    if idle_since is None:
                        idle_since = now
                    if idle_exit_s > 0 and (now - idle_since) >= idle_exit_s:
                        reason = "idle_exit"
                        break
                sleep(max(0.0, float(poll_s)))
                continue
            idle_since = None
            # Partiye göre grupla (tanımlar parti başınadır; sıra korunur).
            groups: dict[str, list[dict[str, Any]]] = {}
            for job in jobs:
                groups.setdefault(str(job["batch_id"]), []).append(job)
            store.heartbeat_worker(
                worker_id,
                status="running",
                current_job=f"{jobs[0]['batch_id']}:{len(jobs)} iş",
                chunks_done=chunks,
                jobs_done=jobs_done,
                jobs_failed=jobs_failed,
                now=clock(),
            )
            chunk_started = clock()
            for batch_id, group in groups.items():
                batch = batch_cache.get(batch_id)
                if batch is None:
                    batch = store.get_batch(batch_id)
                    if batch is None:
                        for job in group:
                            store.fail(
                                int(job["id"]),
                                lease_token=str(job["lease_token"]),
                                error=f"parti bulunamadı: {batch_id}",
                                retry=False,
                                now=clock(),
                            )
                            jobs_failed += 1
                        continue
                    batch_cache[batch_id] = batch
                result = _process_group(
                    store,
                    runner=runner,
                    worker_id=worker_id,
                    jobs=group,
                    batch=batch,
                    runs_root=runs_root_path,
                    telemetry=telemetry,
                    lease_s=lease_s,
                    retry_delay_s=retry_delay_s,
                    clock=clock,
                )
                jobs_done += int(result["done"])
                jobs_failed += int(result["failed"])
                note = f" · HATA: {result['error']}" if result["error"] else ""
                notify(
                    f"[{worker_id}] parti {batch_id}: {len(group)} iş → "
                    f"{result['done']} tamam, {result['failed']} hata·tekrar "
                    f"({result['elapsed_s']:.1f} sn){note}"
                )
            chunks += 1
            store.heartbeat_worker(
                worker_id,
                status="idle",
                chunks_done=chunks,
                jobs_done=jobs_done,
                jobs_failed=jobs_failed,
                now=clock(),
            )
            notify(
                f"[{worker_id}] parça #{chunks}: {len(jobs)} iş · {clock() - chunk_started:.1f} sn · "
                f"toplam {jobs_done} tamam / {jobs_failed} hata"
            )
    except KeyboardInterrupt:  # pragma: no cover — CLI kullanıcı kesmesi
        reason = "interrupted"
    finally:
        store.stop_worker(worker_id, now=clock())
    finished_at = clock()
    notify(
        f"[{worker_id}] motor durdu ({reason}) · parça {chunks} · tamam {jobs_done} · hata {jobs_failed}"
    )
    return {
        "worker_id": worker_id,
        "chunks": chunks,
        "jobs_done": jobs_done,
        "jobs_failed": jobs_failed,
        "reason": reason,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m engine.worker",
        description="W6 motor işçisi: tek kuyruktan senaryo çekip gerçek JSBSim uçuşuyla koşar.",
    )
    parser.add_argument("--queue", default="artifacts/w6_queue/queue.sqlite3", help="kuyruk SQLite dosyası")
    parser.add_argument("--workers", type=int, default=5, help="Tier-1 işçi süreç sayısı (varsayılan 5)")
    parser.add_argument("--chunk", type=int, default=10, help="tek claim'de iş sayısı (varsayılan 10)")
    parser.add_argument("--poll", type=float, default=1.0, help="kuyruk boşken bekleme sn (varsayılan 1.0)")
    parser.add_argument("--lease", type=float, default=600.0, help="iş lease süresi sn (varsayılan 600)")
    parser.add_argument("--retry-delay", type=float, default=5.0, help="başarısız işin tekrar beklemesi sn")
    parser.add_argument("--runs-dir", default=DEFAULT_RUNS_ROOT, help="koşum çıktı kökü")
    parser.add_argument("--telemetry", action="store_true", help="100 Hz telemetri CSV'lerini de yaz")
    parser.add_argument("--once", action="store_true", help="kuyruk boşalınca çık (drain-and-exit)")
    parser.add_argument("--max-chunks", type=int, default=0, help="en çok parça sayısı (0 = sınırsız)")
    parser.add_argument("--idle-exit", type=float, default=0.0, help="sn cinsinden boşta kalma sonrası çık (0 = kapalı)")
    parser.add_argument("--worker-id", default=None, help="işçi kimliği (varsayılan otomatik)")
    parser.add_argument("--quiet", action="store_true", help="ilerleme satırlarını basma")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI giriş noktası; kuyruktaki işleri bitirince/çıkış koşulunda 0 döner."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _build_parser().parse_args(argv)
    if args.chunk < 1 or args.workers < 1:
        print("Hata: --chunk ve --workers en az 1 olmalı")
        return 2
    store = QueueStore(args.queue)
    try:
        result = run_worker(
            store,
            worker_id=args.worker_id,
            workers=int(args.workers),
            chunk=int(args.chunk),
            poll_s=float(args.poll),
            once=bool(args.once),
            max_chunks=int(args.max_chunks),
            idle_exit_s=float(args.idle_exit),
            lease_s=float(args.lease),
            retry_delay_s=float(args.retry_delay),
            runs_root=args.runs_dir,
            telemetry=bool(args.telemetry),
            progress=None if args.quiet else (lambda line: print(line, flush=True)),
        )
    finally:
        store.close()
    if not args.quiet:
        print(
            f"Özet: işçi {result['worker_id']} · parça {result['chunks']} · tamam {result['jobs_done']} · "
            f"hata {result['jobs_failed']} · çıkış nedeni {result['reason']}"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
