"""W7 — Uçuş kalitesi toplu koşusu: sabit senaryo setini kuyruk + panel + motorla koşar.

W7 dalgasının (max G, A5 yaklaşma-hız yasası, `profile.approach_speed`) A/B kanıtı
için sabit bir gerçek-uçuş seti üretir, ``engine.worker`` süreciyle (gerçek JSBSim +
PX4 ikizi, ``use_twin_commands=True``) boşaltır ve değerlendirme özetini yazar.

Kullanım::

    python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 \\
        --runs-dir artifacts/w7_quality/runs --label "W7 oncesi"
    python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 \\
        --runs-dir artifacts/w7_quality/runs --label "W7 sonrasi" \\
        --compare-with-batch <onceki_batch_id>

Çıktılar ``<runs-dir>/../`` altına yazılır: ``w7_<etiket>.json`` (değerlendirme özeti
+ tüm satırlar) ve ``--compare-with-batch`` verilmişse ``w7_<etiket>_compare.json``
(panel ``/api/compare`` yanıtı). Aynı etiketle ikinci koşuda özet dosyası ezilmez:
``w7_<slug>.json`` zaten varsa ad zaman damgasıyla ``w7_<slug>_<YYYYmmdd-HHMMSS>.json``
(ve karşılaştırma/log dosyaları da aynı kökle) yazılır. Yalnız stdlib + depo içi
modüller kullanılır; betik jsbsim import etmez (jsbsim yalnız motor sürecinde
yüklenir). Ortak yardımcılar ``scripts/_demo_common.py``'dedir.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SCRIPT_DIR: Path = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _demo_common import (
    REPO_ROOT,
    fmt_num,
    http_json,
    slugify,
    unique_summary_path,
)
from _demo_common import wait_settled as _wait_settled
from _demo_common import worker_command as _worker_command

from admin.server import AdminApp, create_server

#: W7 uçuş kalitesi senaryo seti: 3 hız × 3 yön × 2 kütle × 5 arıza türü = 90 uçuş.
W7_AXES: dict[str, Any] = {
    "speeds_kt": [0.0, 20.0, 40.0],
    "directions_deg": [0.0, 90.0, 180.0],
    "mass_fractions": [0.5, 1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine", "flap_gear", "sensor_noise", "cg_shift"],
    "severities": [1.0],
    "onset_phases": None,
}


def worker_command(
    *,
    queue_path: Path,
    runs_root: Path,
    workers: int,
    chunk: int,
    telemetry_mode: str,
    pool_mode: str,
    worker_id: str,
) -> list[str]:
    """Tek motor sürecinin komut satırı (kuyruk boşalınca çıkar)."""
    return _worker_command(
        queue_path=queue_path,
        runs_root=runs_root,
        workers=workers,
        chunk=chunk,
        telemetry_mode=telemetry_mode,
        pool_mode=pool_mode,
        worker_id=worker_id,
    )


def wait_settled(base: str, batch_id: str, *, timeout_s: float = 30.0) -> dict[str, Any]:
    """Partide bekleyen/koşan iş kalmayana dek değerlendirme ucunu yoklar."""
    return _wait_settled(base, batch_id, timeout_s=timeout_s, rows_limit=500, poll_s=0.25)


def summarize(batch_id: str, label: str, ev: dict[str, Any], wall_s: float) -> dict[str, Any]:
    """Değerlendirme yanıtından kompakt özet (+ satırlar) çıkarır."""
    metrics = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
    weighted = ev.get("weighted") if isinstance(ev.get("weighted"), dict) else {}
    rows = list(ev.get("rows") or [])
    done_rows = [row for row in rows if row.get("status") == "done"]
    gs = [
        float(row["max_g"]) for row in done_rows
        if isinstance(row.get("max_g"), (int, float)) and not isinstance(row.get("max_g"), bool)
    ]
    reason_counts: dict[str, int] = {}
    for row in done_rows:
        for reason in row.get("failure_reasons") or []:
            reason_counts[str(reason)] = reason_counts.get(str(reason), 0) + 1
    failures = [
        {
            "id": row.get("id"),
            "scenario_id": row.get("scenario_id"),
            "outcome": row.get("outcome"),
            "max_g": row.get("max_g"),
            "failure_reasons": row.get("failure_reasons"),
            "brief": row.get("scenario_brief"),
        }
        for row in done_rows
        if row.get("outcome") != "full_success"
    ]
    return {
        "label": label,
        "batch_id": batch_id,
        "wall_s": round(wall_s, 1),
        "counts": ev.get("counts"),
        "outcomes": ev.get("outcomes"),
        "evaluated": ev.get("evaluated"),
        "infra_failures": ev.get("infra_failures"),
        "metrics": {
            key: metrics.get(key)
            for key in (
                "full_success_rate", "partial_success_rate", "crash_rate",
                "max_g_p99", "tailstrike_rate", "rca", "plateau",
            )
        },
        "extras": {
            "max_g_peak": max(gs) if gs else None,
            "avg_max_g": (sum(gs) / len(gs)) if gs else None,
            "max_g_gt_3_count": sum(1 for g in gs if g > 3.0),
            "reason_counts": reason_counts,
        },
        "weighted": weighted,
        "max_g": ev.get("max_g"),
        "top_failure_reasons": ev.get("top_failure_reasons"),
        "rows": rows,
        "failures": failures,
    }


def _fmt(value: Any, digits: int = 3) -> str:
    return fmt_num(value, digits)


def print_summary(summary: dict[str, Any]) -> None:
    """İnsan-okur özet basar."""
    counts = summary.get("counts") or {}
    outcomes = summary.get("outcomes") or {}
    m = summary.get("metrics") or {}
    print(f"== W7 uçuş kalitesi koşusu: {summary['label']} ==")
    print(f"Parti      : {summary['batch_id']} · {counts.get('total')} iş · "
          f"done {counts.get('done')} · failed {counts.get('failed')} · "
          f"canceled {counts.get('canceled')} · süre {summary['wall_s']} sn")
    print(f"Sonuçlar   : full_success {outcomes.get('full_success')} · "
          f"partial_success {outcomes.get('partial_success')} · "
          f"failure {outcomes.get('failure')} · değerlendirilen {summary.get('evaluated')}")
    ex = summary.get("extras") or {}
    print(f"Oranlar    : tam başarı {_fmt(m.get('full_success_rate'))} · "
          f"kaza {_fmt(m.get('crash_rate'))} · tailstrike {_fmt(m.get('tailstrike_rate'))} · "
          f"sebepler {json.dumps(ex.get('reason_counts') or {}, ensure_ascii=False)}")
    print(f"max G      : p99 {_fmt(m.get('max_g_p99'))} · zirve {_fmt(ex.get('max_g_peak'))} · "
          f"ortalama {_fmt(ex.get('avg_max_g'))} · >3g iş {ex.get('max_g_gt_3_count')}")
    print(f"Ağırlıklı  : kütle {_fmt((summary.get('weighted') or {}).get('probability_mass'))} · "
          f"tam başarı {_fmt((summary.get('weighted') or {}).get('full_success_rate'))}")
    reasons = summary.get("top_failure_reasons") or []
    print("Sebepler   : " + (", ".join(f"{r['reason']}={r['count']}" for r in reasons) or "-"))
    failures = summary.get("failures") or []
    if failures:
        print(f"Başarısız/yarı işler ({len(failures)}):")
        for item in failures[:12]:
            brief = item.get("brief") or {}
            print(
                f"  #{item['id']} {item['scenario_id']} · {item['outcome']} · "
                f"maxG {_fmt(item['max_g'])} · {','.join(item.get('failure_reasons') or [])} · "
                f"hız {brief.get('wind_speed_kt')} yön {brief.get('wind_direction_deg')} "
                f"kütle {brief.get('mass_kg')} arıza {brief.get('failure_type')}"
            )
        if len(failures) > 12:
            print(f"  ... (+{len(failures) - 12})")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/w7_batch.py",
        description=(
            "W7 uçuş kalitesi toplu koşusu: sabit 90 senaryoluk seti kuyruk + panel + "
            "gerçek JSBSim motor süreciyle koşar, özetini ve istenirse /api/compare "
            "karşılaştırmasını yazar."
        ),
    )
    parser.add_argument(
        "--queue", default="artifacts/w7_quality/queue.sqlite3",
        help="kuyruk SQLite dosyası (varsayılan artifacts/w7_quality/queue.sqlite3)",
    )
    parser.add_argument(
        "--runs-dir", default="artifacts/w7_quality/runs",
        help="koşum çıktı kökü (varsayılan artifacts/w7_quality/runs)",
    )
    parser.add_argument("--label", default="W7", help="parti etiketi / özet adı")
    parser.add_argument("--workers", type=int, default=5, help="motor işçi süreç sayısı")
    parser.add_argument("--chunk", type=int, default=10, help="parça boyu")
    parser.add_argument(
        "--telemetry-mode", choices=("failed", "all", "first", "none"), default="failed",
        help="telemetri politikası (varsayılan failed)",
    )
    parser.add_argument(
        "--pool-mode", choices=("auto", "per_chunk", "persistent"), default="persistent",
        help="işçi havuzu kipi (varsayılan persistent)",
    )
    parser.add_argument(
        "--reuse", action="store_true",
        help="aynı fiziksel senaryo + tanım paketi bitmiş işi yeniden kullan (varsayılan kapalı: "
             "her koşu taze gerçek uçuş yapar — A/B için gerekli)",
    )
    parser.add_argument(
        "--compare-with-batch", default="",
        help="aynı kuyrukta önceki parti kimliği: /api/compare?a=<eski>&b=<yeni> çağrılır",
    )
    parser.add_argument(
        "--timeout", type=float, default=1800.0, help="motor için süre sınırı sn (varsayılan 1800)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Toplu koşu; tüm işler tamamlandıysa 0, aksi hâlde 1 (kullanım hatası 2)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.workers < 1 or args.chunk < 1:
        parser.error("--workers ve --chunk en az 1 olmalı")
    if args.timeout <= 0:
        parser.error("--timeout pozitif olmalı")
    queue_path = Path(args.queue).resolve()
    runs_root = Path(args.runs_dir).resolve()
    runs_root.mkdir(parents=True, exist_ok=True)
    out_dir = runs_root.parent
    slug = slugify(args.label)
    summary_path = unique_summary_path(out_dir, f"w7_{slug}")
    compare_path = summary_path.with_name(f"{summary_path.stem}_compare.json")
    log_path = summary_path.with_name(f"{summary_path.stem}_worker.log")

    try:
        app = AdminApp(queue_path, runs_root=runs_root)
        server = create_server(app, "127.0.0.1", 0)
    except Exception as exc:  # noqa: BLE001 — kuyruk/panel açılamazsa açık hata + çıkış 2
        print(f"Hata: panel açılamadı: {type(exc).__name__}: {exc}")
        return 2
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    proc: subprocess.Popen[str] | None = None
    try:
        status, created = http_json(
            base,
            "POST",
            "/api/batches/generate",
            {
                "label": args.label,
                "mode": "factorial",
                "axes": W7_AXES,
                "enqueue": True,
                "reuse": bool(args.reuse),
            },
        )
        if status != 200 or not isinstance(created, dict):
            print(f"Hata: parti üretilemedi (HTTP {status}): {created}")
            return 1
        batch_id = str(created["batch_id"])
        print(
            f"Parti üretildi: {batch_id} · {created.get('count')} senaryo · "
            f"pending {created.get('pending')} · reuse {created.get('reused')}"
        )
        command = worker_command(
            queue_path=queue_path,
            runs_root=runs_root,
            workers=args.workers,
            chunk=args.chunk,
            telemetry_mode=args.telemetry_mode,
            pool_mode=args.pool_mode,
            worker_id="w7-batch",
        )
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        started = time.perf_counter()
        proc = subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        timed_out = False
        try:
            output, _ = proc.communicate(timeout=float(args.timeout))
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            output, _ = proc.communicate()
        wall_s = time.perf_counter() - started
        exit_code = proc.returncode
        log_path.write_text(output or "", encoding="utf-8")
        tail = [line.strip() for line in (output or "").splitlines() if line.strip()][-4:]
        ev = wait_settled(base, batch_id)
        _st, bd = http_json(base, "GET", f"/api/batches/{batch_id}/breakdown")
        summary = summarize(batch_id, args.label, ev, wall_s)
        summary["breakdown"] = (bd or {}).get("dimensions") if isinstance(bd, dict) else None
        summary["worker_exit_code"] = exit_code
        summary["timed_out"] = timed_out
        summary["worker_log"] = str(log_path)
        summary["axes"] = W7_AXES
        counts = ev.get("counts") or {}
        ok = (
            not timed_out
            and exit_code == 0
            and counts.get("total") == created.get("count")
            and counts.get("pending", 0) == 0
            and counts.get("running", 0) == 0
            and counts.get("failed", 0) == 0
            and counts.get("canceled", 0) == 0
            and ev.get("evaluated") == created.get("count")
        )
        summary["ok"] = bool(ok)
        summary["summary_path"] = str(summary_path)
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print_summary(summary)
        print(f"Motor      : çıkış kodu {exit_code} · {wall_s:.1f} sn · log {log_path}")
        for line in tail:
            print(f"  log: {line}")
        if args.compare_with_batch:
            status, compare = http_json(
                base,
                "GET",
                f"/api/compare?a={urllib.parse.quote(args.compare_with_batch)}"
                f"&b={urllib.parse.quote(batch_id)}",
            )
            if status == 200 and isinstance(compare, dict):
                compare_path.write_text(
                    json.dumps(compare, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                print(f"Karşılaştırma: {compare_path}")
                print("  " + json.dumps(compare, ensure_ascii=False)[:900])
            else:
                print(f"Uyarı: /api/compare başarısız (HTTP {status}): {compare}")
        print(f"Özet dosya : {summary_path}")
        print(f"Sonuç      : {'BAŞARILI' if ok else 'BAŞARISIZ'}")
        return 0 if ok else 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.communicate(timeout=5)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    sys.exit(main())
