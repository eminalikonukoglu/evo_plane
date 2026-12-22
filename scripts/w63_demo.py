"""W6.3 demosu: kullanıcı/rol girişli panel + gerçek uçuşlu parça-içi iptal + otomatik
telemetri saklama + SQL agregasyonlu büyük parti değerlendirmesi.

Ne yapar:
  1. ``admin.auth.add_user`` ile ``users.json`` (admin + viewer) oluşturur;
     ``AdminApp(users_file=...)`` + ``create_server`` gerçek HTTP ile başlar.
  2. Oturumsuz ``/api/state`` → 401; ``admin-user`` girişi (çerez) → 200;
     yanlış parola → 401; ``viewer-user`` yazma denemesi → 403 doğrulanır.
  3. ``POST /api/batches/generate`` (admin çerezi + sahte ``X-Admin-Actor`` başlığı)
     ile ``--flights`` senaryo kuyruğa eklenir; tek ``engine.worker`` süreci
     ``--workers 1 --chunk <chunk> --cancel-poll`` ile işleri aynı parçada koşar.
  4. İşler ``running`` olunca panelden ``--cancel-index``'li iş iptal istenir
     (``POST /api/jobs/<id>/cancel``); iptal gözcüsü runner içinde işaret dosyası
     yazar, ``worker_entry`` o senaryoyu uçuş/telemetri/özet üretmeden atlar.
  5. Eski tarihli sahte telemetri dosyası ``--telemetry-retention-days`` ile
     worker başlangıcında silinir (otomatik yaş politikası).
  6. Büyük sentetik parti (varsayılan 30 000 iş, ``enqueue=false``) panelden üretilir;
     ``/api/batches/<id>/evaluation?rows_limit=5`` (ilk ve son sayfa) ile
     ``/breakdown`` süreleri ölçülür (SQL agregasyonu; tüm satırlar belleğe yüklenmez).
  7. Özet basılır, ``<runs-dir>/../demo_summary.json`` yazılır; tüm doğrulamalar
     geçtiyse çıkış 0, aksi hâlde 1 (kullanım hatası 2).

Kullanım::

    python scripts/w63_demo.py --queue artifacts/w63_demo_run1/queue.sqlite3 --runs-dir artifacts/w63_demo_run1/runs

Yalnız stdlib + depo içi modüller kullanılır (jsbsim yalnız motor sürecinde, gerçek
uçuşta yüklenir; bu betik jsbsim import etmez).
"""

from __future__ import annotations

import argparse
import contextlib
import http.cookiejar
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
SCRIPT_DIR: Path = Path(__file__).resolve().parent
for _path in (str(REPO_ROOT), str(SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from w6_demo import demo_axes

from admin.auth import add_user
from admin.server import AdminApp, create_server
from engine.worker import safe_name

#: Varsayılan kuyruk dosyası (gitignored ``artifacts/`` altında).
DEFAULT_QUEUE: str = "artifacts/w63_demo_run1/queue.sqlite3"
#: Varsayılan koşum çıktı kökü (gitignored).
DEFAULT_RUNS_DIR: str = "artifacts/w63_demo_run1/runs"
#: Demo kullanıcıları (yalnız bu demo için; gerçek kurulumda ``admin.auth`` CLI kullanılır).
ADMIN_USER: str = "admin-user"
VIEWER_USER: str = "viewer-user"
ADMIN_PASSWORD: str = "w63-admin-parola"
VIEWER_PASSWORD: str = "w63-viewer-parola"
#: Sahte ``X-Admin-Actor`` başlığı: users modunda YOK SAYILMALI (audit aktörü kullanıcı adı).
FAKE_ACTOR: str = "sahte-aktor"
#: Büyük partide hız başına satır sayısı (10 yön × 6 kütle × 5 CG × 10 arıza varyantı).
BIG_ROWS_PER_SPEED: int = 3000
#: ``--big-batch`` üst sınırı (16 hız = 48 000 iş; hızlar 0..75 kt).
BIG_MAX_SPEEDS: int = 16


# ------------------------------------------------------------------ HTTP istemcisi


class PanelClient:
    """Kendi çerez kavanozuyla panel API'sine istek atan küçük istemci."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
    ) -> tuple[int, Any, dict[str, str]]:
        """İstek atar → ``(durum, JSON gövde ya da None, küçük harfli yanıt başlıkları)``."""
        data: bytes | None = None
        request_headers: dict[str, str] = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=request_headers, method=method
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read()
                status = int(response.status)
                response_headers = {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = int(exc.code)
            response_headers = {k.lower(): v for k, v in exc.headers.items()}
        content_type = response_headers.get("content-type", "")
        parsed = (
            json.loads(raw.decode("utf-8"))
            if raw and "application/json" in content_type
            else None
        )
        return status, parsed, response_headers


# ------------------------------------------------------------------ saf yardımcılar


def big_axes(speeds_count: int) -> dict[str, Any]:
    """``--big-batch`` büyüklüğünde tam çarpım eksenleri (hız başına 3000 satır)."""
    return {
        "speeds_kt": [5.0 * i for i in range(speeds_count)],
        "directions_deg": [36.0 * i for i in range(10)],
        "mass_fractions": [0.0, 0.4, 0.6, 0.8, 1.0, 1.2],
        "cg_offsets_m": [-0.1, -0.05, 0.0, 0.05, 0.1],
        "failure_types": ["none", "engine", "flap_gear", "cg_shift"],
        "severities": [0.4, 0.7, 1.0],
        "onset_phases": None,
    }


def worker_command(
    *,
    queue_path: Path,
    runs_root: Path,
    chunk: int,
    cancel_poll: float,
    retention_days: float,
    worker_id: str,
) -> list[str]:
    """Tek motor sürecinin komut satırı (gerçek uçuş; tek parça yeterince iş)."""
    return [
        sys.executable,
        "-m",
        "engine.worker",
        "--queue",
        str(queue_path),
        "--runs-dir",
        str(runs_root),
        "--workers",
        "1",
        "--chunk",
        str(chunk),
        "--poll",
        "0.25",
        "--once",
        "--telemetry-mode",
        "all",
        "--pool-mode",
        "auto",
        "--cancel-poll",
        str(cancel_poll),
        "--telemetry-retention-days",
        str(retention_days),
        "--telemetry-retention-interval",
        "3600",
        "--worker-id",
        worker_id,
    ]


def wait_all_running(
    client: PanelClient, batch_id: str, count: int, proc: subprocess.Popen[str],
    *, timeout_s: float = 90.0,
) -> tuple[bool, list[dict[str, Any]]]:
    """Partideki tüm işler ``running`` olana dek (ya da motor çıkana dek) bekler."""
    deadline = time.monotonic() + timeout_s
    jobs: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        status, data, _ = client.call(
            "GET", f"/api/batches/{batch_id}/jobs?order=asc&limit=200"
        )
        if status == 200 and isinstance(data, dict):
            jobs = list(data.get("jobs") or [])
            if len(jobs) == count and all(job.get("status") == "running" for job in jobs):
                return True, jobs
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    return False, jobs


def wait_settled(client: PanelClient, batch_id: str, *, timeout_s: float = 20.0) -> dict[str, Any]:
    """Partide bekleyen/koşan iş kalmayana dek değerlendirme ucunu yoklar."""
    deadline = time.monotonic() + timeout_s
    payload: dict[str, Any] = {}
    while True:
        status, data, _ = client.call(
            "GET", f"/api/batches/{batch_id}/evaluation?rows_limit=50"
        )
        if status == 200 and isinstance(data, dict):
            payload = data
            counts = data.get("counts") or {}
            if counts.get("pending", 0) == 0 and counts.get("running", 0) == 0:
                return payload
        if time.monotonic() >= deadline:
            return payload
        time.sleep(0.1)


def _fmt_num(value: Any, digits: int = 1) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.{digits}f}"


# ------------------------------------------------------------------ ana akış


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/w63_demo.py",
        description=(
            "W6.3 demosu: kullanıcı/rol girişli panel, gerçek uçuşlu parça-içi kooperatif "
            "iptal, otomatik telemetri saklama ve SQL agregasyonlu büyük parti değerlendirmesi."
        ),
    )
    parser.add_argument(
        "--flights", type=int, default=4,
        help="gerçek uçuş senaryosu sayısı; çift olmalı (varsayılan 4)",
    )
    parser.add_argument(
        "--chunk", type=int, default=0,
        help="motor parça boyu (0 = flights; 2..flights arası; tek parçada iptal için)",
    )
    parser.add_argument(
        "--cancel-index", type=int, default=-1,
        help="parçada iptal edilecek işin 0-tabanlı sırası (varsayılan: son iş)",
    )
    parser.add_argument(
        "--cancel-poll", type=float, default=0.5,
        help="işçi iptal gözcüsü yoklama aralığı sn (varsayılan 0.5)",
    )
    parser.add_argument(
        "--telemetry-retention-days", type=float, default=1.0,
        help="otomatik telemetri saklama yaş eşiği gün (varsayılan 1.0)",
    )
    parser.add_argument(
        "--big-batch", type=int, default=30000,
        help="büyük sentetik parti iş sayısı (0 = kapalı; 3000'in katı, 3000..48000)",
    )
    parser.add_argument(
        "--queue", default=DEFAULT_QUEUE,
        help=f"kuyruk SQLite dosyası (varsayılan {DEFAULT_QUEUE})",
    )
    parser.add_argument(
        "--runs-dir", default=DEFAULT_RUNS_DIR,
        help=f"koşum çıktı kökü (varsayılan {DEFAULT_RUNS_DIR})",
    )
    parser.add_argument(
        "--timeout", type=float, default=300.0, help="motor için süre sınırı sn (varsayılan 300)"
    )
    parser.add_argument("--quiet", action="store_true", help="yalnız özeti bas")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Demo akışı; tüm doğrulamalar geçerse 0, aksi hâlde 1 (kullanım hatası 2)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.flights < 2 or args.flights % 2 != 0:
        parser.error("--flights çift sayı olmalı (≥ 2)")
    chunk = int(args.chunk) if args.chunk > 0 else int(args.flights)
    if chunk < 2 or chunk > args.flights:
        parser.error("--chunk 2..flights arasında olmalı (tek parçada iptal demosu)")
    cancel_index = int(args.cancel_index)
    if cancel_index < 0:
        cancel_index = chunk - 1
    if not 1 <= cancel_index < chunk:
        parser.error("--cancel-index 1..chunk-1 arasında olmalı (ilk iş uçar, sonrakiler atlanır)")
    if args.cancel_poll <= 0.0:
        parser.error("--cancel-poll pozitif olmalı")
    if args.telemetry_retention_days <= 0.0:
        parser.error("--telemetry-retention-days pozitif olmalı")
    if args.big_batch != 0 and (
        args.big_batch % BIG_ROWS_PER_SPEED != 0
        or not 1 <= args.big_batch // BIG_ROWS_PER_SPEED <= BIG_MAX_SPEEDS
    ):
        parser.error("--big-batch 0 ya da 3000'in katı (3000..48000) olmalı")
    if args.timeout <= 0.0:
        parser.error("--timeout pozitif olmalı")
    quiet = bool(args.quiet)

    def log(message: str) -> None:
        if not quiet:
            print(message, flush=True)

    queue_path = Path(args.queue).resolve()
    runs_root = Path(args.runs_dir).resolve()
    if queue_path.exists():
        print(f"Hata: kuyruk dosyası zaten var: {queue_path} — temiz bir dizin verin")
        return 2
    runs_root.mkdir(parents=True, exist_ok=True)
    demo_dir = runs_root.parent
    users_path = demo_dir / "users.json"
    if users_path.exists():
        users_path.unlink()
    summary_path = demo_dir / "demo_summary.json"
    log_path = demo_dir / "demo_worker.log"

    try:
        add_user(users_path, ADMIN_USER, ADMIN_PASSWORD, "admin")
        add_user(users_path, VIEWER_USER, VIEWER_PASSWORD, "viewer")
    except (OSError, ValueError) as exc:
        print(f"Hata: demo kullanıcıları yazılamadı: {type(exc).__name__}: {exc}")
        return 2

    old_file = runs_root / "eski_parti" / "telemetry" / "eski_telemetri.csv"
    old_file.parent.mkdir(parents=True, exist_ok=True)
    old_file.write_text("t,x\n" + ("0,1\n" * 400), encoding="utf-8")
    old_ts = time.time() - 3.0 * 86400.0
    os.utime(old_file, (old_ts, old_ts))

    try:
        app = AdminApp(queue_path, runs_root=runs_root, users_file=users_path)
    except Exception as exc:  # noqa: BLE001 — kuyruk/kullanıcı dosyası açılamazsa açık hata
        print(f"Hata: panel açılamadı: {type(exc).__name__}: {exc}")
        return 2
    server = create_server(app, "127.0.0.1", 0)
    server_thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    server_thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    proc: subprocess.Popen[str] | None = None
    try:
        log(f"Panel      : {base} · auth={app.auth_mode} · kuyruk {queue_path}")

        # --- kimlik doğrulama ---
        anon = PanelClient(base)
        st_anon_state, body_anon_state, _ = anon.call("GET", "/api/state")
        st_anon_me, _, _ = anon.call("GET", "/api/me")
        anon_ok = (
            st_anon_state == 401
            and isinstance(body_anon_state, dict)
            and body_anon_state.get("auth_required") is True
            and st_anon_me == 401
        )
        st_bad_login, _, _ = anon.call(
            "POST", "/api/login", {"username": ADMIN_USER, "password": "yanlis-parola"}
        )
        admin = PanelClient(base)
        st_login, body_login, headers_login = admin.call(
            "POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASSWORD}
        )
        set_cookie = headers_login.get("set-cookie", "")
        st_me, me, _ = admin.call("GET", "/api/me")
        admin_login_ok = (
            st_login == 200
            and isinstance(body_login, dict)
            and body_login.get("role") == "admin"
            and "httponly" in set_cookie.lower()
            and "samesite=strict" in set_cookie.lower()
            and st_me == 200
            and isinstance(me, dict)
            and me.get("username") == ADMIN_USER
            and me.get("role") == "admin"
            and me.get("can_write") is True
            and me.get("can_delete") is True
            and me.get("auth_mode") == "users"
        )

        # --- gerçek uçuşlu parti + parça-içi iptal ---
        st_gen, created, _ = admin.call(
            "POST",
            "/api/batches/generate",
            {
                "label": f"W6.3 demo (gerçek uçuş, {args.flights} senaryo)",
                "mode": "factorial",
                "axes": demo_axes(args.flights),
                "enqueue": True,
                "reuse": True,
            },
            headers={"X-Admin-Actor": FAKE_ACTOR},
        )
        if st_gen != 200 or not isinstance(created, dict) or created.get("count") != args.flights:
            print(f"Hata: parti üretilemedi (HTTP {st_gen}): {created}")
            return 1
        batch_id = str(created["batch_id"])
        log(
            f"Parti      : {batch_id} · {args.flights} senaryo · chunk={chunk} · "
            f"cancel-poll={args.cancel_poll:g} sn · saklama {args.telemetry_retention_days:g} gün"
        )

        command = worker_command(
            queue_path=queue_path,
            runs_root=runs_root,
            chunk=chunk,
            cancel_poll=float(args.cancel_poll),
            retention_days=float(args.telemetry_retention_days),
            worker_id="w63-demo",
        )
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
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
        running_ok, jobs = wait_all_running(admin, batch_id, chunk, proc)
        target: dict[str, Any] = jobs[cancel_index] if len(jobs) > cancel_index else {}
        target_id = int(target.get("id", 0))
        target_sid = str(target.get("scenario_id", ""))
        cancel_status: str | None = None
        st_cancel = 0
        if running_ok and target_id > 0:
            st_cancel, body_cancel, _ = admin.call("POST", f"/api/jobs/{target_id}/cancel")
            if isinstance(body_cancel, dict):
                cancel_status = body_cancel.get("status")
        log(
            f"İptal isteği: iş #{target_id} ({target_sid}) · koşan={running_ok} · "
            f"HTTP {st_cancel} → {cancel_status}"
        )
        timed_out = False
        try:
            output, _ = proc.communicate(timeout=float(args.timeout))
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            output, _ = proc.communicate()
        exit_code = proc.returncode
        log_path.write_text(output or "", encoding="utf-8")
        retention_line = next(
            (line.strip() for line in (output or "").splitlines() if "telemetri saklama:" in line),
            None,
        )

        ev = wait_settled(admin, batch_id)
        counts = ev.get("counts") or {}
        outcomes = ev.get("outcomes") or {}
        _st_jobs, jobs_payload, _ = admin.call(
            "GET", f"/api/batches/{batch_id}/jobs?order=asc&limit=200"
        )
        final_jobs = list(jobs_payload.get("jobs") or []) if isinstance(jobs_payload, dict) else []
        target_final = next((j for j in final_jobs if int(j.get("id", 0)) == target_id), {})
        first_done = next((j for j in final_jobs if j.get("status") == "done"), None)
        tel_done: dict[str, Any] = {}
        if isinstance(first_done, dict):
            st_td, body_td, _ = admin.call("GET", f"/api/jobs/{int(first_done['id'])}/telemetry")
            tel_done = {
                "job_id": int(first_done["id"]),
                "http": st_td,
                "total": body_td.get("total") if isinstance(body_td, dict) else None,
                "rows_returned": len(body_td.get("rows") or []) if isinstance(body_td, dict) else 0,
            }
        st_tc, _, _ = admin.call("GET", f"/api/jobs/{target_id}/telemetry")
        cancel_dir = runs_root / safe_name(batch_id) / "cancel"
        cancel_dir_cleaned = not cancel_dir.exists()
        old_removed = not old_file.exists()

        # --- viewer rolü ---
        viewer = PanelClient(base)
        st_vlogin, body_vlogin, _ = viewer.call(
            "POST", "/api/login", {"username": VIEWER_USER, "password": VIEWER_PASSWORD}
        )
        st_vme, vme, _ = viewer.call("GET", "/api/me")
        st_vget, _, _ = viewer.call("GET", f"/api/batches/{batch_id}/evaluation")
        st_vpost, body_vpost, _ = viewer.call(
            "POST",
            "/api/batches/generate",
            {"label": "viewer denemesi", "mode": "weighted", "count": 1, "enqueue": False},
        )
        viewer_ok = (
            st_vlogin == 200
            and isinstance(body_vlogin, dict)
            and body_vlogin.get("role") == "viewer"
            and st_vme == 200
            and isinstance(vme, dict)
            and vme.get("role") == "viewer"
            and vme.get("can_write") is False
            and st_vget == 200
            and st_vpost == 403
        )

        # --- denetim kaydı ---
        st_audit, audit_payload, _ = admin.call("GET", "/api/audit?limit=20")
        audit_entries = (
            list(audit_payload.get("entries") or [])
            if st_audit == 200 and isinstance(audit_payload, dict)
            else []
        )
        audit_brief = [
            {
                "action": entry.get("action"),
                "actor": entry.get("actor"),
                "target": entry.get("target"),
                "detail": entry.get("detail"),
            }
            for entry in audit_entries
        ]
        has_gen_audit = any(
            e.get("action") == "batch.generate"
            and e.get("actor") == ADMIN_USER
            and e.get("target") == batch_id
            for e in audit_brief
        )
        has_cancel_audit = any(
            e.get("action") == "job.cancel"
            and e.get("actor") == ADMIN_USER
            and e.get("target") == f"iş #{target_id}"
            for e in audit_brief
        )
        has_viewer_login = any(
            e.get("action") == "auth.login" and e.get("actor") == VIEWER_USER
            for e in audit_brief
        )
        fake_actor_absent = not any(e.get("actor") == FAKE_ACTOR for e in audit_brief)
        audit_ok = has_gen_audit and has_cancel_audit and has_viewer_login and fake_actor_absent

        # --- büyük sentetik parti (SQL agregasyonu) ---
        big: dict[str, Any] | None = None
        big_ok = True
        if args.big_batch > 0:
            started = time.perf_counter()
            st_big, big_created, _ = admin.call(
                "POST",
                "/api/batches/generate",
                {
                    "label": f"W6.3 buyuk parti ({args.big_batch} is, SQL agregasyon)",
                    "mode": "factorial",
                    "axes": big_axes(args.big_batch // BIG_ROWS_PER_SPEED),
                    "enqueue": False,
                    "reuse": False,
                },
                timeout=300.0,
            )
            generate_s = time.perf_counter() - started
            if st_big != 200 or not isinstance(big_created, dict):
                big = {"http": st_big, "error": big_created}
                big_ok = False
            else:
                big_id = str(big_created["batch_id"])
                total = int(big_created.get("count") or 0)
                started = time.perf_counter()
                st_ev, ev_big, _ = admin.call(
                    "GET", f"/api/batches/{big_id}/evaluation?rows_limit=5"
                )
                evaluation_ms = (time.perf_counter() - started) * 1000.0
                last_offset = max(0, total - 5)
                started = time.perf_counter()
                st_last, ev_last, _ = admin.call(
                    "GET",
                    f"/api/batches/{big_id}/evaluation?rows_limit=5&rows_offset={last_offset}",
                )
                last_page_ms = (time.perf_counter() - started) * 1000.0
                started = time.perf_counter()
                st_bd, bd_big, _ = admin.call("GET", f"/api/batches/{big_id}/breakdown")
                breakdown_ms = (time.perf_counter() - started) * 1000.0
                big = {
                    "batch_id": big_id,
                    "requested": int(args.big_batch),
                    "count": total,
                    "canceled": big_created.get("canceled"),
                    "generate_s": round(generate_s, 3),
                    "evaluation_http": st_ev,
                    "evaluation_ms": round(evaluation_ms, 2),
                    "rows_total": ev_big.get("rows_total") if isinstance(ev_big, dict) else None,
                    "rows_returned": len((ev_big or {}).get("rows") or []),
                    "rows_truncated": (ev_big or {}).get("rows_truncated"),
                    "counts": (ev_big or {}).get("counts"),
                    "last_page_http": st_last,
                    "last_page_ms": round(last_page_ms, 2),
                    "last_page_offset": last_offset,
                    "last_page_rows": len((ev_last or {}).get("rows") or []),
                    "last_page_truncated": (ev_last or {}).get("rows_truncated"),
                    "breakdown_http": st_bd,
                    "breakdown_ms": round(breakdown_ms, 2),
                    "breakdown_buckets": {
                        str(d.get("dimension")): len(d.get("buckets") or [])
                        for d in ((bd_big or {}).get("dimensions") or [])
                        if isinstance(d, dict)
                    },
                }
                big_ok = (
                    total == args.big_batch
                    and st_ev == 200
                    and big["rows_total"] == total
                    and big["rows_returned"] == 5
                    and big["rows_truncated"] is True
                    and (big["counts"] or {}).get("total") == total
                    and (big["counts"] or {}).get("canceled") == total
                    and st_last == 200
                    and big["last_page_rows"] == 5
                    and big["last_page_truncated"] is False
                    and st_bd == 200
                    and len(big["breakdown_buckets"]) == 5
                )

        flights_done = int(counts.get("done", 0))
        flights_canceled = int(counts.get("canceled", 0))
        result_ok = (
            flights_done == args.flights - 1
            and flights_canceled == 1
            and int(counts.get("failed", 0)) == 0
            and int(counts.get("pending", 0)) == 0
            and int(counts.get("running", 0)) == 0
            and ev.get("evaluated") == args.flights - 1
        )
        cancel_ok = (
            running_ok
            and st_cancel == 200
            and cancel_status == "cancel_requested"
            and target_final.get("status") == "canceled"
            and st_tc == 404
            and cancel_dir_cleaned
        )
        retention_ok = old_removed and retention_line is not None
        auth_ok = anon_ok and admin_login_ok and viewer_ok and st_bad_login == 401
        telemetry_ok = tel_done.get("http") == 200 and int(tel_done.get("total") or 0) > 0
        ok = (
            not timed_out
            and exit_code == 0
            and result_ok
            and cancel_ok
            and retention_ok
            and auth_ok
            and telemetry_ok
            and audit_ok
            and big_ok
        )

        summary: dict[str, Any] = {
            "queue": str(queue_path),
            "users_file": str(users_path),
            "auth_mode": app.auth_mode,
            "batch_id": batch_id,
            "flights": int(args.flights),
            "chunk": int(chunk),
            "cancel_index": int(cancel_index),
            "cancel_target": {
                "job_id": target_id,
                "scenario_id": target_sid,
                "http": st_cancel,
                "api_status": cancel_status,
                "final_status": target_final.get("status"),
                "telemetry_http": st_tc,
                "cancel_dir_cleaned": cancel_dir_cleaned,
            },
            "counts": counts,
            "outcomes": outcomes,
            "evaluated": ev.get("evaluated"),
            "jobs": [
                {
                    "id": j.get("id"),
                    "scenario_id": j.get("scenario_id"),
                    "status": j.get("status"),
                    "outcome": j.get("outcome"),
                    "max_g": j.get("max_g"),
                    "worker_id": j.get("worker_id"),
                }
                for j in final_jobs
            ],
            "telemetry_done": tel_done,
            "retention": {
                "days": float(args.telemetry_retention_days),
                "old_file": str(old_file),
                "old_file_removed": old_removed,
                "log_line": retention_line,
            },
            "auth": {
                "anonymous_state_http": st_anon_state,
                "wrong_password_http": st_bad_login,
                "admin_login_http": st_login,
                "admin_cookie_flags": set_cookie,
                "admin_me": me,
                "viewer_login_http": st_vlogin,
                "viewer_me": vme,
                "viewer_get_http": st_vget,
                "viewer_post_http": st_vpost,
                "viewer_post_error": (
                    body_vpost.get("error") if isinstance(body_vpost, dict) else None
                ),
            },
            "audit": audit_brief,
            "big_batch": big,
            "worker_exit_code": exit_code,
            "timed_out": bool(timed_out),
            "worker_log": str(log_path),
            "checks": {
                "auth_ok": auth_ok,
                "result_ok": result_ok,
                "cancel_ok": cancel_ok,
                "retention_ok": retention_ok,
                "telemetry_ok": telemetry_ok,
                "audit_ok": audit_ok,
                "big_ok": big_ok,
            },
            "summary_path": str(summary_path),
            "ok": bool(ok),
        }
        try:
            summary_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            print(f"Uyarı: özet dosyası yazılamadı ({summary_path}): {exc}")

        print("== W6.3 demo özeti ==")
        print(f"Panel      : {base} · auth={app.auth_mode} · kuyruk {queue_path}")
        print(
            f"Kimlik     : oturumsuz /api/state→{st_anon_state} · yanlış parola→{st_bad_login} · "
            f"admin giriş→{st_login} (HttpOnly={('httponly' in set_cookie.lower())}, "
            f"SameSite=Strict={('samesite=strict' in set_cookie.lower())}) · "
            f"viewer GET→{st_vget} / POST→{st_vpost} · auth_ok={auth_ok}"
        )
        print(
            f"Parti      : {batch_id} · {args.flights} senaryo · chunk={chunk} · "
            f"iptal hedefi iş #{target_id} (sıra {cancel_index})"
        )
        print(
            f"İptal      : HTTP {st_cancel} → {cancel_status} · son durum "
            f"{target_final.get('status')} · iptal telemetrisi→HTTP {st_tc} · "
            f"cancel dizini temiz={cancel_dir_cleaned}"
        )
        print(
            f"Sonuçlar   : done {counts.get('done')} · canceled {counts.get('canceled')} · "
            f"failed {counts.get('failed')} · pending {counts.get('pending')} · "
            f"running {counts.get('running')} · değerlendirilen {ev.get('evaluated')} · "
            f"outcomes {json.dumps(outcomes, ensure_ascii=False)}"
        )
        print(
            f"Telemetri  : tamamlanan iş #{tel_done.get('job_id')} → HTTP {tel_done.get('http')} · "
            f"{tel_done.get('total')} satır (dönen {tel_done.get('rows_returned')}) · "
            f"iptal edilen iş → HTTP {st_tc}"
        )
        print(
            f"Saklama    : {args.telemetry_retention_days:g} gün · eski dosya silindi={old_removed} · "
            f"log: {retention_line}"
        )
        print(
            f"Denetim    : {len(audit_brief)} kayıt · batch.generate({ADMIN_USER})="
            f"{has_gen_audit} · job.cancel({ADMIN_USER})={has_cancel_audit} · "
            f"viewer girişi={has_viewer_login} · sahte aktör yok={fake_actor_absent}"
        )
        if big is not None:
            print(
                f"Büyük parti: {big.get('batch_id')} · {big.get('count')} iş · üretim "
                f"{_fmt_num(big.get('generate_s'), 2)} sn · /evaluation?rows_limit=5 → "
                f"{_fmt_num(big.get('evaluation_ms'), 1)} ms · satır {big.get('rows_returned')}/"
                f"{big.get('rows_total')} (truncated={big.get('rows_truncated')}) · son sayfa "
                f"{big.get('last_page_rows')} satır (truncated={big.get('last_page_truncated')}) · "
                f"/breakdown {_fmt_num(big.get('breakdown_ms'), 1)} ms · big_ok={big_ok}"
            )
        print(
            f"Motor      : çıkış kodu {exit_code} · log {log_path}"
            + (" · ZAMAN AŞIMI" if timed_out else "")
        )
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
        server_thread.join(timeout=5)


if __name__ == "__main__":
    sys.exit(main())
