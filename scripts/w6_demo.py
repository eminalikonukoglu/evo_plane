"""W6 — Uçtan uca duman demosu: yönetim paneli + gerçek uçuşlu motor süreçleri.

Ne yapar:
  1. ``AdminApp`` + ``create_server`` bir iş parçacığında başlar (gerçek HTTP).
  2. ``POST /api/batches/generate`` ile ``--flights`` kadar senaryo üretilir
     (hız havuzu sırayla; arıza türleri ``none``/``engine`` dönüşümlü).
  3. ``--engines`` adet AYRI ``python -m engine.worker`` süreci aynı kuyruk
     dosyasından iş çeker (gerçek JSBSim uçuşu; ``--once`` ile boşalınca çıkar).
  4. ``/api/state`` + ``/api/batches/<id>/evaluation`` + ilk tamamlanan iş için
     ``/api/jobs/<id>/telemetry`` okunur; insan-okur özet basılır ve
     ``<runs-dir>/../demo_summary.json`` yazılır.

Kullanım::

    python scripts/w6_demo.py
    python scripts/w6_demo.py --flights 2 --engines 1 --telemetry-mode all
    python scripts/w6_demo.py --flights 4 --engines 2 --chunk 2 --quiet

Çıkış kodu: partideki tüm işler ``done``, ``failed == 0`` ve
``evaluated == flights`` ise 0; aksi halde 1 (kullanım hatası 2).
Yalnız stdlib + depo içi modüller kullanılır (jsbsim yalnız motor sürecinde,
gerçek uçuşta yüklenir; bu betik jsbsim import etmez).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from admin.server import AdminApp, create_server

#: Varsayılan kuyruk dosyası (gitignored ``artifacts/`` altında).
DEFAULT_QUEUE: str = "artifacts/w6_demo_run/queue.sqlite3"
#: Varsayılan koşum çıktı kökü (gitignored).
DEFAULT_RUNS_DIR: str = "artifacts/w6_demo_run/runs"
#: Hız havuzu: ``flights // 2`` kadar hız sırayla kullanılır (her hız iki arıza türüyle).
SPEED_POOL: tuple[float, ...] = (0.0, 20.0, 40.0, 10.0, 30.0)
#: Arıza türleri (tam çarpımda satır sırası: none, engine, none, engine…).
FAILURE_TYPES: tuple[str, ...] = ("none", "engine")
#: Telemetri politikası seçenekleri (``engine.worker --telemetry-mode``).
TELEMETRY_MODES: tuple[str, ...] = ("failed", "all", "first", "none")
#: İşçi havuzu kipi seçenekleri (``engine.worker --pool-mode``; W6.2).
POOL_MODES: tuple[str, ...] = ("auto", "per_chunk", "persistent")


# ------------------------------------------------------------------ saf yardımcılar


def demo_axes(flights: int) -> dict[str, Any]:
    """Tam ``flights`` senaryo üreten eksenler; arıza türü ``none``/``engine`` dönüşümlüdür.

    ``/api/batches/generate`` tam çarpım (factorial) ekseni alır:
    ``failure_types=["none", "engine"]`` her hız için iki satır üretir
    (none, engine, none, engine…). Bu yüzden hız listesi ``flights // 2``
    elemandır ve ``SPEED_POOL`` havuzundan sırayla doldurulur (ör. 4 uçuş →
    hızlar [0.0, 20.0] → (0, none), (0, engine), (20, none), (20, engine)).
    Tek sayıda ``flights`` bu çarpımla mümkün değildir → ``ValueError``.
    """
    if flights < 2 or flights % 2 != 0:
        raise ValueError(
            "--flights çift sayı olmalı (≥ 2): arıza türleri none/engine tam çarpımda "
            "her hızı ikiye katlar"
        )
    speeds = [SPEED_POOL[i % len(SPEED_POOL)] for i in range(flights // 2)]
    return {
        "speeds_kt": speeds,
        "directions_deg": [90.0],
        "mass_fractions": [1.0],
        "cg_offsets_m": [0.0],
        "failure_types": list(FAILURE_TYPES),
        "severities": [1.0],
        "onset_phases": None,
    }


def engine_command(
    *,
    queue_path: Path,
    runs_root: Path,
    workers_per_engine: int,
    chunk: int,
    telemetry_mode: str,
    engine_index: int,
    pool_mode: str = "auto",
) -> list[str]:
    """Bir motor sürecinin komut satırı (``python -m engine.worker ... --once``)."""
    return [
        sys.executable,
        "-m",
        "engine.worker",
        "--queue",
        str(queue_path),
        "--runs-dir",
        str(runs_root),
        "--workers",
        str(workers_per_engine),
        "--chunk",
        str(chunk),
        "--poll",
        "0.25",
        "--once",
        "--telemetry-mode",
        telemetry_mode,
        "--pool-mode",
        pool_mode,
        "--worker-id",
        f"demo-{engine_index + 1}",
    ]


# ------------------------------------------------------------------ HTTP istemcisi


def http_json(
    base: str, method: str, path: str, body: Any = None, *, timeout: float = 30.0
) -> tuple[int, Any]:
    """``base + path`` ucuna istek atar → ``(durum, JSON gövde ya da None)``."""
    data: bytes | None = None
    headers: dict[str, str] = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = int(response.status)
            ctype = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
        ctype = exc.headers.get("Content-Type", "")
    parsed = json.loads(raw.decode("utf-8")) if "application/json" in ctype and raw else None
    return status, parsed


# ------------------------------------------------------------------ motor süreçleri


def run_engines(
    commands: Sequence[Sequence[str]],
    *,
    env: dict[str, str],
    timeout_s: float,
    log_paths: Sequence[Path],
) -> tuple[list[int | None], list[str], bool]:
    """Motor süreçlerini başlatıp süre sınırı içinde bekler.

    stdout/stderr ``PIPE`` ile toplanır (kilitlemesiz; çıktılar küçüktür) ve
    çağrı sonunda ``log_paths`` dosyalarına yazılır. Süre dolunca kalan
    süreçler öldürülür (``timed_out=True``).

    Returns:
        ``(çıkış kodları, süreç başına çıktı metni, zaman aşımı oldu mu)``.
    """
    procs: list[subprocess.Popen[str]] = []
    for command in commands:
        procs.append(
            subprocess.Popen(
                list(command),
                cwd=str(REPO_ROOT),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        )
    deadline = time.monotonic() + float(timeout_s)
    exit_codes: list[int | None] = []
    outputs: list[str] = []
    timed_out = False
    for proc in procs:
        remaining = deadline - time.monotonic()
        try:
            if proc.poll() is None and remaining <= 0.0:
                raise subprocess.TimeoutExpired(proc.args, float(timeout_s))
            out, _ = proc.communicate(timeout=None if proc.poll() is not None else remaining)
            exit_codes.append(proc.returncode)
            outputs.append(out or "")
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            out, _ = proc.communicate()
            exit_codes.append(proc.returncode)
            outputs.append((out or "") + "\n[zaman aşımı: süreç öldürüldü]\n")
    for path, text in zip(log_paths, outputs, strict=True):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError:
            pass
    return exit_codes, outputs, timed_out


# ------------------------------------------------------------------ bekleme + telemetri


def wait_settled(base: str, batch_id: str, *, timeout_s: float = 10.0) -> dict[str, Any]:
    """Partide bekleyen/koşan iş kalmayana dek değerlendirme ucunu yoklar."""
    deadline = time.monotonic() + timeout_s
    payload: dict[str, Any] = {}
    while True:
        status, data = http_json(base, "GET", f"/api/batches/{batch_id}/evaluation")
        if status == 200 and isinstance(data, dict):
            payload = data
            counts = data.get("counts") or {}
            if counts.get("pending", 0) == 0 and counts.get("running", 0) == 0:
                return payload
        if time.monotonic() >= deadline:
            return payload
        time.sleep(0.1)


def probe_telemetry(
    base: str, rows: Sequence[dict[str, Any]], *, telemetry_mode: str
) -> dict[str, Any]:
    """Tamamlanan ilk işin telemetrisini sorar; 404 normaldir (hata sayılmaz).

    İlk tamamlanan işte telemetri yoksa (ör. ``failed`` modunda tamamen başarılı
    partide) diğer tamamlanan işlerde telemetri var mı diye kısaca bakılır ve
    sonuç not olarak kayda geçer.
    """
    done_rows = [row for row in rows if row.get("status") == "done"]
    if not done_rows:
        return {
            "telemetry_mode": telemetry_mode,
            "job_id": None,
            "scenario_id": None,
            "status": None,
            "available": False,
            "columns": [],
            "total": 0,
            "note": "tamamlanan iş yok — telemetri sorulamadı",
        }
    first = done_rows[0]
    status, data = http_json(base, "GET", f"/api/jobs/{first['id']}/telemetry")
    if status == 200 and isinstance(data, dict):
        return {
            "telemetry_mode": telemetry_mode,
            "job_id": first["id"],
            "scenario_id": first["scenario_id"],
            "status": 200,
            "available": True,
            "columns": list(data.get("columns") or []),
            "total": data.get("total"),
            "stride": data.get("stride"),
            "rows_returned": len(data.get("rows") or []),
            "note": "ilk tamamlanan işin telemetrisi",
        }
    result: dict[str, Any] = {
        "telemetry_mode": telemetry_mode,
        "job_id": first["id"],
        "scenario_id": first["scenario_id"],
        "status": status,
        "available": False,
        "columns": [],
        "total": 0,
        "note": (
            f"ilk tamamlanan işte telemetri yok (HTTP {status}) — '{telemetry_mode}' modunda "
            "normal olabilir; hata sayılmadı"
        ),
    }
    for row in done_rows[1:]:
        other_status, other = http_json(base, "GET", f"/api/jobs/{row['id']}/telemetry")
        if other_status == 200 and isinstance(other, dict):
            result["other_job_with_telemetry"] = {
                "job_id": row["id"],
                "scenario_id": row["scenario_id"],
                "total": other.get("total"),
                "stride": other.get("stride"),
                "columns": list(other.get("columns") or []),
                "rows_returned": len(other.get("rows") or []),
            }
            break
    return result


# ------------------------------------------------------------------ özet


def summarize_evaluation(ev: dict[str, Any]) -> dict[str, Any]:
    """Değerlendirme yanıtından ``demo_summary.json`` için kompakt özet çıkarır."""
    metrics = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
    return {
        "evaluated": ev.get("evaluated"),
        "counts": ev.get("counts"),
        "outcomes": ev.get("outcomes"),
        "full_success_rate": metrics.get("full_success_rate"),
        "partial_success_rate": metrics.get("partial_success_rate"),
        "crash_rate": metrics.get("crash_rate"),
        "max_g_p99": metrics.get("max_g_p99"),
        "max_g": ev.get("max_g"),
        "top_failure_reasons": ev.get("top_failure_reasons"),
    }


def _fmt_num(value: Any, digits: int = 3) -> str:
    if isinstance(value, bool) or value is None:
        return "-"
    if isinstance(value, (int, float)):
        return f"{float(value):.{digits}f}"
    return str(value)


def _fmt_rate(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.3f}"


def print_summary(summary: dict[str, Any]) -> None:
    """İnsan-okur özet (``--quiet`` olsa da basılır)."""
    ev = summary["evaluation"]
    counts = ev.get("counts") or {}
    outcomes = ev.get("outcomes") or {}
    queue_counts = summary.get("queue_counts") or {}
    max_g = ev.get("max_g") or {}
    print("== W6 demo özeti ==")
    print(
        "Kuyruk     : "
        f"{summary['queue']} · toplam {queue_counts.get('total', '-')} · "
        f"done {queue_counts.get('done', '-')} · failed {queue_counts.get('failed', '-')} · "
        f"pending {queue_counts.get('pending', '-')} · running {queue_counts.get('running', '-')} · "
        f"canceled {queue_counts.get('canceled', '-')} · reused {summary.get('queue_reused', '-')}"
    )
    workers = summary.get("workers") or []
    if workers:
        parts = [
            f"{w.get('worker_id')} ({w.get('status')}, {w.get('jobs_done', 0)} iş, "
            f"{w.get('jobs_failed', 0)} hata)"
            for w in workers
        ]
        print("İşçiler    : " + " · ".join(parts))
    else:
        print("İşçiler    : (kayıt yok)")
    print(
        f"Parti      : {summary['batch_id']} · {summary['flights']} senaryo · "
        f"değerlendirilen {ev.get('evaluated', '-')}/{summary['flights']} · "
        f"done {counts.get('done', '-')} · failed {counts.get('failed', '-')} · "
        f"pending {counts.get('pending', '-')} · running {counts.get('running', '-')}"
    )
    print(
        "Sonuçlar   : "
        f"full_success={outcomes.get('full_success', 0)} · "
        f"partial_success={outcomes.get('partial_success', 0)} · "
        f"failure={outcomes.get('failure', 0)} · "
        f"full_success_rate={_fmt_rate(ev.get('full_success_rate'))} · "
        f"crash_rate={_fmt_rate(ev.get('crash_rate'))}"
    )
    print(
        f"max G      : p99 {_fmt_num(ev.get('max_g_p99'))} · ortalama {_fmt_num(max_g.get('mean'))} · "
        f"en yüksek {_fmt_num(max_g.get('max'))}"
    )
    tel = summary.get("telemetry") or {}
    if tel.get("available"):
        print(
            f"Telemetri  : iş {tel.get('job_id')} ({tel.get('scenario_id')}) → "
            f"{tel.get('total')} satır · {len(tel.get('columns') or [])} kolon · "
            f"stride {tel.get('stride')} · dönen {tel.get('rows_returned')} satır"
        )
    else:
        extra = tel.get("other_job_with_telemetry")
        tail = ""
        if isinstance(extra, dict):
            tail = (
                f" · başka bir işte telemetri var: iş {extra.get('job_id')} "
                f"({extra.get('total')} satır)"
            )
        print(
            f"Telemetri  : iş {tel.get('job_id')} ({tel.get('scenario_id')}) → "
            f"yok (HTTP {tel.get('status')}) — '{tel.get('telemetry_mode')}' modunda normal "
            f"olabilir, hata sayılmadı{tail}"
        )
    print(f"Motorlar   : çıkış kodları {summary['engine_exit_codes']}"
          + (" · ZAMAN AŞIMI" if summary.get("timed_out") else ""))
    for line in summary.get("engine_log_tails") or []:
        print(f"  log: {line}")
    print(f"Özet dosya : {summary['summary_path']}")
    print(f"Sonuç      : {'BAŞARILI' if summary['ok'] else 'BAŞARISIZ'}")


# ------------------------------------------------------------------ ana akış


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/w6_demo.py",
        description=(
            "W6 uçtan uca duman demosu: yönetim paneli (HTTP) + paralel motor süreçleri "
            "aynı kuyruktan gerçek uçuş koşar; değerlendirme ve telemetri özetlenir."
        ),
    )
    parser.add_argument(
        "--flights", type=int, default=4,
        help="senaryo (uçuş) sayısı; çift olmalı (arıza türleri none/engine dönüşümlü; varsayılan 4)",
    )
    parser.add_argument(
        "--engines", type=int, default=2, help="paralel motor süreci sayısı (varsayılan 2)"
    )
    parser.add_argument(
        "--chunk", type=int, default=2, help="motor başına tek claim'de iş sayısı (varsayılan 2)"
    )
    parser.add_argument(
        "--workers-per-engine", type=int, default=1,
        help="motor süreci başına Tier-1 işçi süreç sayısı (varsayılan 1)",
    )
    parser.add_argument(
        "--telemetry-mode", choices=TELEMETRY_MODES, default="failed",
        help="telemetri politikası (varsayılan failed)",
    )
    parser.add_argument(
        "--pool-mode", choices=POOL_MODES, default="auto",
        help="işçi havuzu kipi: auto (workers>1 → kalıcı havuz), per_chunk (her parça yeni Pool), "
             "persistent (kalıcı havuz) — varsayılan auto",
    )
    parser.add_argument(
        "--queue", default=DEFAULT_QUEUE,
        help=f"kuyruk SQLite dosyası (varsayılan {DEFAULT_QUEUE})",
    )
    parser.add_argument(
        "--runs-dir", default=DEFAULT_RUNS_DIR,
        help=f"koşum çıktı kökü (varsayılan {DEFAULT_RUNS_DIR})",
    )
    parser.add_argument("--port", type=int, default=0, help="panel portu (0 = boş port; varsayılan 0)")
    parser.add_argument(
        "--timeout", type=float, default=600.0, help="motorlar için süre sınırı sn (varsayılan 600)"
    )
    parser.add_argument("--quiet", action="store_true", help="yalnız özeti bas")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Demo akışı; başarıda 0, aksi halde 1 (kullanım hatası 2) döner."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.engines < 1:
        parser.error("--engines en az 1 olmalı")
    if args.chunk < 1:
        parser.error("--chunk en az 1 olmalı")
    if args.workers_per_engine < 1:
        parser.error("--workers-per-engine en az 1 olmalı")
    if args.timeout <= 0:
        parser.error("--timeout pozitif olmalı")
    if args.port < 0:
        parser.error("--port negatif olamaz")
    try:
        axes = demo_axes(args.flights)
    except ValueError as exc:
        parser.error(str(exc))
    quiet = bool(args.quiet)

    def log(message: str) -> None:
        if not quiet:
            print(message, flush=True)

    queue_path = Path(args.queue).resolve()
    runs_root = Path(args.runs_dir).resolve()
    runs_root.mkdir(parents=True, exist_ok=True)
    summary_path = runs_root.parent / "demo_summary.json"
    worker_ids = [f"demo-{i + 1}" for i in range(args.engines)]
    log_paths = [runs_root / f"demo_engine_{i}.log" for i in range(args.engines)]

    try:
        app = AdminApp(queue_path, runs_root=runs_root)
    except Exception as exc:  # noqa: BLE001 — kuyruk açılamazsa (şema uyumsuz vb.) açık hata
        print(f"Hata: kuyruk açılamadı: {type(exc).__name__}: {exc}")
        return 2
    server = create_server(app, "127.0.0.1", int(args.port))
    server_thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    server_thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        log(f"Panel      : {base} · kuyruk {queue_path}")
        status, created = http_json(
            base,
            "POST",
            "/api/batches/generate",
            {
                "label": f"W6 demo (gerçek uçuş, {args.flights} senaryo)",
                "mode": "factorial",
                "axes": axes,
                "enqueue": True,
                "reuse": True,
            },
        )
        if status != 200 or not isinstance(created, dict):
            print(f"Hata: parti üretilemedi (HTTP {status}): {created}")
            return 1
        batch_id = str(created["batch_id"])
        if created.get("count") != args.flights:
            print(
                f"Hata: beklenen {args.flights} senaryo, üretilen {created.get('count')} "
                f"(parti {batch_id})"
            )
            return 1
        log(
            f"Parti      : {batch_id} · {created['count']} senaryo · "
            f"bekleyen {created['pending']} · reuse {created['reused']} · "
            f"hızlar {axes['speeds_kt']}"
        )

        commands = [
            engine_command(
                queue_path=queue_path,
                runs_root=runs_root,
                workers_per_engine=args.workers_per_engine,
                chunk=args.chunk,
                telemetry_mode=args.telemetry_mode,
                engine_index=i,
                pool_mode=args.pool_mode,
            )
            for i in range(args.engines)
        ]
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        log(
            f"Motorlar   : {args.engines} süreç · chunk={args.chunk} · "
            f"workers/motor={args.workers_per_engine} · telemetri={args.telemetry_mode} · "
            f"havuz={args.pool_mode} · süre sınırı {args.timeout:g} sn"
        )
        engine_exit_codes, outputs, timed_out = run_engines(
            commands, env=env, timeout_s=float(args.timeout), log_paths=log_paths
        )
        engine_log_tails: list[str] = []
        for i, (out, code) in enumerate(zip(outputs, engine_exit_codes, strict=True)):
            log(f"  motor {i + 1} (demo-{i + 1}): çıkış kodu {code} · log {log_paths[i]}")
            if code != 0:
                tail = [line for line in out.strip().splitlines() if line.strip()][-3:]
                engine_log_tails.append(f"{log_paths[i].name}: " + " | ".join(tail))

        ev = wait_settled(base, batch_id, timeout_s=10.0)
        status, state = http_json(base, "GET", "/api/state")
        if status != 200 or not isinstance(state, dict):
            state = {}
        queue_info = state.get("queue") if isinstance(state.get("queue"), dict) else {}
        queue_counts = queue_info.get("counts") or {}

        workers_by_id = {
            str(w.get("worker_id")): w
            for w in (state.get("workers") or [])
            if isinstance(w, dict)
        }
        workers_summary: list[dict[str, Any]] = []
        for wid in worker_ids:
            entry = workers_by_id.get(wid)
            if entry is None:
                workers_summary.append(
                    {
                        "worker_id": wid,
                        "status": "kayit_yok",
                        "alive": False,
                        "pid": None,
                        "host": None,
                        "chunks_done": 0,
                        "jobs_done": 0,
                        "jobs_failed": 0,
                    }
                )
                continue
            workers_summary.append(
                {
                    "worker_id": wid,
                    "status": entry.get("status"),
                    "alive": entry.get("alive"),
                    "pid": entry.get("pid"),
                    "host": entry.get("host"),
                    "chunks_done": entry.get("chunks_done"),
                    "jobs_done": entry.get("jobs_done"),
                    "jobs_failed": entry.get("jobs_failed"),
                }
            )

        ev_summary = summarize_evaluation(ev)
        telemetry = probe_telemetry(
            base, ev.get("rows") or [], telemetry_mode=args.telemetry_mode
        )
        counts = ev.get("counts") or {}
        ok = (
            bool(ev)
            and counts.get("total") == args.flights
            and counts.get("done") == args.flights
            and counts.get("failed", 0) == 0
            and counts.get("pending", 0) == 0
            and counts.get("running", 0) == 0
            and counts.get("canceled", 0) == 0
            and ev.get("evaluated") == args.flights
        )
        summary: dict[str, Any] = {
            "queue": str(queue_path),
            "batch_id": batch_id,
            "flights": int(args.flights),
            "engines": int(args.engines),
            "workers": workers_summary,
            "evaluation": ev_summary,
            "telemetry": telemetry,
            "engine_exit_codes": list(engine_exit_codes),
            "engine_logs": [str(path) for path in log_paths],
            "engine_log_tails": engine_log_tails,
            "telemetry_mode": args.telemetry_mode,
            "pool_mode": args.pool_mode,
            "chunk": int(args.chunk),
            "workers_per_engine": int(args.workers_per_engine),
            "timeout_s": float(args.timeout),
            "timed_out": bool(timed_out),
            "queue_counts": queue_counts,
            "queue_reused": queue_info.get("reused"),
            "summary_path": str(summary_path),
            "ok": bool(ok),
        }
        try:
            summary_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            print(f"Uyarı: özet dosyası yazılamadı ({summary_path}): {exc}")
        print_summary(summary)
        return 0 if ok else 1
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    sys.exit(main())
