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
5. Kooperatif iptal: ``cancel_requested=1`` işler runner'a verilmeden ya da
   runner döndükten sonra ``cancel_running`` ile ``canceled`` yapılır (özet
   yazılmaz; ``complete``/``fail`` çağrılmaz).
6. Telemetri politikası (``telemetry_mode``): ``all`` hepsini, ``failed``
   yalnız başarısızların, ``first`` ilk ``telemetry_first_n`` işin dosyasını
   tutar (mevcut dosyalar restart'ta korunur), ``none`` telemetri üretmez;
   ``telemetry_gzip`` kalan ``.csv`` dosyalarını ``.csv.gz`` yapar.
7. Altyapı hatası: ``outcome == "failure"`` + ``failure_reasons`` boş +
   ``max_g == 0.0`` (watchdog/istisna düşmesi) → ``complete(infra_failure=True)``.

İşçi kalp atışı her döngüde ``workers`` tablosuna yazılır; ayrıca uzun runner
çağrısı sürerken daemon bir thread her ``heartbeat_interval_s`` saniyede
``touch_worker`` ile kalp atışını tazeler (sayaçlara dokunmaz). Admin paneli
``alive`` bayrağını kalp atışı yaşından hesaplar (varsayılan 30 sn).
"""

from __future__ import annotations

import argparse
import contextlib
import gzip
import json
import os
import re
import secrets
import shutil
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from engine.store import QueueStore, normalize_def_bundle

#: Varsayılan koşum çıktı kökü (gitignored).
DEFAULT_RUNS_ROOT: str = "artifacts/w6_runs"
#: Geçerli telemetri saklama kipleri.
TELEMETRY_MODES: tuple[str, ...] = ("all", "failed", "first", "none")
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


def _resolve_telemetry_mode(telemetry: bool, telemetry_mode: str | None) -> str:
    """``telemetry`` (eski bayrak) + ``telemetry_mode`` → geçerli kip.

    ``telemetry_mode`` verilmişse önceliklidir; verilmemişse ``telemetry=True``
    → ``"all"``, değilse ``"none"``. Geçersiz kip ``ValueError``.
    """
    if telemetry_mode is None:
        return "all" if telemetry else "none"
    if telemetry_mode not in TELEMETRY_MODES:
        raise ValueError(
            f"geçersiz telemetry_mode: {telemetry_mode!r} (izinli: {list(TELEMETRY_MODES)})"
        )
    return telemetry_mode


def _is_infra_failure(summary: dict[str, Any]) -> bool:
    """Watchdog/istisna düşmesi (altyapı hatası) özeti mi?

    Ölçüt: ``outcome == "failure"``, ``failure_reasons`` boş ve ``max_g``
    sayısal olarak ``0.0`` (``runner_jsbsim.runner._dropped_summary`` imzası).
    """
    if summary.get("outcome") != "failure":
        return False
    reasons = summary.get("failure_reasons")
    if isinstance(reasons, list):
        if reasons:
            return False
    elif reasons:
        return False
    max_g = summary.get("max_g")
    if isinstance(max_g, bool) or not isinstance(max_g, (int, float)):
        return False
    return float(max_g) == 0.0


def _telemetry_snapshot(telemetry_dir: Path) -> set[Path]:
    """Telemetri dizinindeki mevcut ``.csv`` / ``.csv.gz`` dosyaları."""
    if not telemetry_dir.is_dir():
        return set()
    return {
        path
        for path in telemetry_dir.iterdir()
        if path.is_file() and (path.name.endswith(".csv") or path.name.endswith(".csv.gz"))
    }


def _telemetry_candidates(telemetry_dir: Path, scenario_id: str) -> list[Path]:
    """Senaryoya ait olası telemetri dosyaları (``.csv`` ve ``.csv.gz``)."""
    base = safe_name(scenario_id)
    return [
        path
        for path in (telemetry_dir / f"{base}.csv", telemetry_dir / f"{base}.csv.gz")
        if path.is_file()
    ]


def _discard_telemetry(
    telemetry_dir: Path, scenario_id: str, *, keep: set[Path] | None = None
) -> None:
    """Senaryonun telemetri dosyalarını siler (``keep`` içindekilere dokunmaz)."""
    for path in _telemetry_candidates(telemetry_dir, scenario_id):
        if keep is not None and path in keep:
            continue
        with contextlib.suppress(OSError):
            path.unlink()


def _gzip_telemetry_files(telemetry_dir: Path) -> None:
    """Kalan ``.csv`` dosyalarını ``<ad>.csv.gz`` yapar ve orijinali siler."""
    if not telemetry_dir.is_dir():
        return
    for path in sorted(telemetry_dir.iterdir()):
        if not path.is_file() or not path.name.endswith(".csv"):
            continue
        target = path.with_name(path.name + ".gz")
        tmp = path.with_name(path.name + ".gz.tmp")
        try:
            with path.open("rb") as src, gzip.open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(target)
            path.unlink()
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)


def _apply_telemetry_policy(
    telemetry_dir: Path | None,
    *,
    mode: str,
    first_n: int,
    compress: bool,
    outcomes: Sequence[tuple[str, str | None, bool]],
    existing: set[Path],
) -> None:
    """Koşu sonrası telemetri dosyalarına saklama politikasını uygular.

    Args:
        outcomes: Gruptaki işler sırasıyla ``(scenario_id, outcome, infra_failure)``.
        existing: Runner çağrısından ÖNCE dizinde bulunan dosyalar (``first``
            kipinde kota hesabı ve restart koruması için).
    """
    if telemetry_dir is None or mode == "none" or not telemetry_dir.is_dir():
        return
    if mode == "failed":
        for sid, outcome, infra in outcomes:
            if outcome == "full_success" and not infra:
                _discard_telemetry(telemetry_dir, sid)
    elif mode == "first":
        budget = max(0, int(first_n) - len(existing))
        for index, (sid, _outcome, _infra) in enumerate(outcomes):
            if index >= budget:
                _discard_telemetry(telemetry_dir, sid, keep=existing)
    if compress:
        _gzip_telemetry_files(telemetry_dir)


@contextlib.contextmanager
def _worker_heartbeat(
    store: QueueStore,
    *,
    worker_id: str,
    current_job: str,
    interval_s: float,
) -> Iterator[None]:
    """Runner çağrısı sürerken daemon thread ile işçi kalp atışını tazeler.

    Thread her ``interval_s`` saniyede kendi SQLite bağlantısını
    (``QueueStore(store.path)``) açıp ``touch_worker`` çağırır ve kapatır;
    sayaçlara dokunmaz. Thread içi hatalar yutulur, sonraki atışta yeniden
    denenir. ``interval_s <= 0`` ya da ``:memory:`` kuyrukta thread başlamaz.
    """
    if interval_s <= 0 or str(store.path) == ":memory:":
        yield
        return
    stop = threading.Event()
    store_path = store.path

    def _loop() -> None:
        while not stop.wait(interval_s):
            # Kalp atışı hatası işçiyi düşürmez; sonraki atışta yeniden denenir.
            with contextlib.suppress(Exception), QueueStore(store_path, timeout_s=2.0) as hb_store:
                hb_store.touch_worker(
                    worker_id,
                    status="running",
                    current_job=current_job,
                    now=time.time(),
                )

    thread = threading.Thread(target=_loop, name=f"heartbeat-{worker_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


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
    telemetry_mode: str | None = None,
    telemetry_first_n: int = 1,
    telemetry_gzip: bool = False,
    heartbeat_interval_s: float = 0.0,
) -> dict[str, Any]:
    """Aynı partiden bir iş grubunu koşar ve sonuçları kuyruğa yazar."""
    mode = _resolve_telemetry_mode(telemetry, telemetry_mode)
    batch_id = str(batch["batch_id"])
    bundle = normalize_def_bundle(batch["def_bundle"])
    autopilot_def = bundle["autopilot_def"]
    options = bundle["options"]
    lease_token = str(jobs[0]["lease_token"])
    batch_run_dir = runs_root / safe_name(batch_id)
    telemetry_dir = (batch_run_dir / "telemetry") if mode != "none" else None
    pre_existing: set[Path] = set()
    if telemetry_dir is not None:
        telemetry_dir.mkdir(parents=True, exist_ok=True)
        pre_existing = _telemetry_snapshot(telemetry_dir)
    started = clock()
    done = failed = canceled = 0
    outcomes: list[tuple[str, str | None, bool]] = []

    # Kooperatif iptal: runner'a girmeden önce iptal istenmiş işleri kapat.
    active_jobs: list[dict[str, Any]] = []
    for job in jobs:
        job_id = int(job["id"])
        if store.is_cancel_requested(job_id):
            store.cancel_running(job_id, lease_token=lease_token, now=clock())
            canceled += 1
        else:
            active_jobs.append(job)
    if not active_jobs:
        _apply_telemetry_policy(
            telemetry_dir,
            mode=mode,
            first_n=telemetry_first_n,
            compress=telemetry_gzip,
            outcomes=outcomes,
            existing=pre_existing,
        )
        return {
            "done": 0,
            "failed": 0,
            "canceled": canceled,
            "elapsed_s": clock() - started,
            "error": None,
        }

    job_ids = [int(j["id"]) for j in active_jobs]
    scenarios = [j["scenario"] for j in active_jobs]
    # Uzun parça koşumunda lease dolmasın: koşumdan hemen önce uzat.
    store.renew_lease(job_ids, lease_token=lease_token, lease_s=lease_s, now=clock())
    current_job = f"{batch_id}:{len(jobs)} iş"
    try:
        with _worker_heartbeat(
            store,
            worker_id=worker_id,
            current_job=current_job,
            interval_s=float(heartbeat_interval_s),
        ):
            summaries = runner.run(
                scenarios,
                "",
                autopilot_def,
                telemetry_dir=telemetry_dir,
                use_twin_commands=bool(options["use_twin_commands"]),
                cruise_speedup=float(options["cruise_speedup"]),
            )
    except Exception as exc:  # noqa: BLE001 — parça hatası işleri yeniden dener
        for job in active_jobs:
            job_id = int(job["id"])
            if store.is_cancel_requested(job_id):
                store.cancel_running(job_id, lease_token=lease_token, now=clock())
                canceled += 1
                continue
            store.fail(
                job_id,
                lease_token=lease_token,
                error=f"runner hatası: {type(exc).__name__}: {exc}",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
            failed += 1
        _apply_telemetry_policy(
            telemetry_dir,
            mode=mode,
            first_n=telemetry_first_n,
            compress=telemetry_gzip,
            outcomes=outcomes,
            existing=pre_existing,
        )
        return {
            "done": 0,
            "failed": failed,
            "canceled": canceled,
            "elapsed_s": clock() - started,
            "error": str(exc),
        }

    elapsed = clock() - started
    by_id: dict[str, dict[str, Any]] = {}
    if isinstance(summaries, Sequence):
        for summary in summaries:
            if isinstance(summary, dict) and isinstance(summary.get("scenario_id"), str):
                by_id[str(summary["scenario_id"])] = summary
    for job in active_jobs:
        job_id = int(job["id"])
        sid = str(job["scenario_id"])
        summary = by_id.get(sid)
        raw_outcome = summary.get("outcome") if isinstance(summary, dict) else None
        outcome_for_telemetry = raw_outcome if isinstance(raw_outcome, str) else None
        infra_detected = _is_infra_failure(summary) if isinstance(summary, dict) else False
        # Kooperatif iptal: runner döndüyse iptal istenen iş için özet yazılmaz.
        if store.is_cancel_requested(job_id):
            store.cancel_running(job_id, lease_token=lease_token, now=clock())
            canceled += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        if summary is None:
            store.fail(
                job_id,
                lease_token=lease_token,
                error="runner bu senaryo için flight_summary döndürmedi",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
            failed += 1
            outcomes.append((sid, None, False))
            continue
        try:
            _write_summary(batch_run_dir, sid, summary)
        except (OSError, ValueError, TypeError) as exc:
            store.fail(
                job_id,
                lease_token=lease_token,
                error=f"özet dosyası yazılamadı: {exc}",
                retry=True,
                retry_delay_s=retry_delay_s,
                now=clock(),
            )
            failed += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        wall_s: float | None = None
        raw_wall = summary.get("wall_s")
        if isinstance(raw_wall, (int, float)) and not isinstance(raw_wall, bool):
            wall_s = float(raw_wall)
        elif len(active_jobs) == 1:
            wall_s = elapsed
        infra_failure = _is_infra_failure(summary)
        try:
            ok = store.complete(
                job_id,
                lease_token=lease_token,
                summary=summary,
                run_dir=str(batch_run_dir),
                wall_s=wall_s,
                now=clock(),
                infra_failure=infra_failure,
            )
        except (TypeError, ValueError) as exc:
            store.fail(
                job_id,
                lease_token=lease_token,
                error=f"geçersiz flight_summary: {exc}",
                retry=False,
                now=clock(),
            )
            failed += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        outcomes.append((sid, outcome_for_telemetry, infra_detected))
        if ok:
            done += 1
        else:
            failed += 1  # lease kaybedildi (iş başka işçiye geçmiş olabilir)
    _apply_telemetry_policy(
        telemetry_dir,
        mode=mode,
        first_n=telemetry_first_n,
        compress=telemetry_gzip,
        outcomes=outcomes,
        existing=pre_existing,
    )
    return {
        "done": done,
        "failed": failed,
        "canceled": canceled,
        "elapsed_s": elapsed,
        "error": None,
    }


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
    telemetry_mode: str | None = None,
    telemetry_first_n: int = 1,
    telemetry_gzip: bool = False,
    heartbeat_interval_s: float = 10.0,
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
        telemetry: Eski bayrak; ``telemetry_mode`` verilmezse ``True`` → ``"all"``,
            ``False`` → ``"none"``.
        telemetry_mode: ``"all" | "failed" | "first" | "none"`` (``None`` →
            ``telemetry`` bayrağından türetilir; geçersiz değer ``ValueError``).
        telemetry_first_n: ``"first"`` kipinde saklanacak ilk iş sayısı.
        telemetry_gzip: ``True`` → kalan telemetri ``.csv`` dosyaları
            ``<ad>.csv.gz`` yapılır (orijinal ``.csv`` silinir).
        heartbeat_interval_s: Uzun runner çağrısı sırasında daemon kalp atışı
            thread'inin aralığı (saniye); ``<= 0`` kapatır.
        clock, sleep, progress, host: Test/gözlem enjeksiyonu.

    Returns:
        ``{"worker_id", "chunks", "jobs_done", "jobs_canceled", "jobs_failed",
        "reason", "started_at", "finished_at"}``.
    """
    if chunk < 1:
        raise ValueError("chunk ≥ 1 olmalı")
    if runner is not None and runner_factory is not None:
        raise ValueError("runner ile runner_factory birlikte verilemez")
    mode = _resolve_telemetry_mode(telemetry, telemetry_mode)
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
            "telemetry_mode": mode,
            "heartbeat_interval_s": float(heartbeat_interval_s),
            "pid": os.getpid(),
        },
        now=started_at,
    )
    chunks = 0
    jobs_done = 0
    jobs_canceled = 0
    jobs_failed = 0
    reason = "max_chunks"
    idle_since: float | None = None
    batch_cache: dict[str, dict[str, Any]] = {}
    notify(
        f"[{worker_id}] motor başladı · kuyruk={store.path} · workers={workers} · "
        f"chunk={chunk} · once={once} · telemetri={mode}"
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
                    telemetry_mode=mode,
                    telemetry_first_n=int(telemetry_first_n),
                    telemetry_gzip=bool(telemetry_gzip),
                    heartbeat_interval_s=float(heartbeat_interval_s),
                )
                jobs_done += int(result["done"])
                jobs_canceled += int(result["canceled"])
                jobs_failed += int(result["failed"])
                note = f" · HATA: {result['error']}" if result["error"] else ""
                notify(
                    f"[{worker_id}] parti {batch_id}: {len(group)} iş → "
                    f"{result['done']} tamam, {result['canceled']} iptal, "
                    f"{result['failed']} hata·tekrar ({result['elapsed_s']:.1f} sn){note}"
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
                f"toplam {jobs_done} tamam / {jobs_canceled} iptal / {jobs_failed} hata"
            )
    except KeyboardInterrupt:  # pragma: no cover — CLI kullanıcı kesmesi
        reason = "interrupted"
    finally:
        store.stop_worker(worker_id, now=clock())
    finished_at = clock()
    notify(
        f"[{worker_id}] motor durdu ({reason}) · parça {chunks} · tamam {jobs_done} · "
        f"iptal {jobs_canceled} · hata {jobs_failed}"
    )
    return {
        "worker_id": worker_id,
        "chunks": chunks,
        "jobs_done": jobs_done,
        "jobs_canceled": jobs_canceled,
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
    parser.add_argument(
        "--telemetry", action="store_true", help="100 Hz telemetri CSV'lerini de yaz (mode=all)"
    )
    parser.add_argument(
        "--telemetry-mode",
        choices=TELEMETRY_MODES,
        default="none",
        help="telemetri saklama kipi: all/failed/first/none (varsayılan none)",
    )
    parser.add_argument(
        "--telemetry-first",
        type=int,
        default=1,
        metavar="N",
        help="--telemetry-mode first için saklanacak ilk iş sayısı (varsayılan 1)",
    )
    parser.add_argument(
        "--telemetry-gzip", action="store_true", help="kalan telemetri CSV'lerini .csv.gz yap"
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=10.0,
        metavar="S",
        help="uzun koşumda işçi kalp atışı aralığı sn (varsayılan 10; <=0 kapalı)",
    )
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
    # Eski --telemetry bayrağı verilirse --telemetry-mode ne olursa olsun all kabul edilir.
    telemetry_mode = "all" if args.telemetry else str(args.telemetry_mode)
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
            telemetry_mode=telemetry_mode,
            telemetry_first_n=int(args.telemetry_first),
            telemetry_gzip=bool(args.telemetry_gzip),
            heartbeat_interval_s=float(args.heartbeat_interval),
            progress=None if args.quiet else (lambda line: print(line, flush=True)),
        )
    finally:
        store.close()
    if not args.quiet:
        print(
            f"Özet: işçi {result['worker_id']} · parça {result['chunks']} · tamam {result['jobs_done']} · "
            f"iptal {result['jobs_canceled']} · hata {result['jobs_failed']} · "
            f"çıkış nedeni {result['reason']}"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
