"""W6 — Yönetim paneli sunucusu (``admin.server``) testleri.

Gerçek HTTP: ``create_server(app, "127.0.0.1", 0)`` bir iş parçacığında koşar,
testler stdlib ``urllib`` ile konuşur. Uçuş koşulmaz: tamamlanmış işler
``QueueStore`` üzerinden doğrudan yazılır (motorun yapacağı kaydın aynısı).
Kapsam: sayfa/health/defaults, estimate, CSV dışa aktarma, üret+kuyruk, CSV içe
aktarma + hata raporu, parti aksiyonları (retry/cancel/delete), değerlendirme
(``metrics.evaluate``), iş uçları + telemetri, kuyruk retry, token yetkisi ve
girdi doğrulama hataları.
"""

from __future__ import annotations

import copy
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from admin.server import AdminApp, create_server
from engine.store import QueueStore
from engine.worker import safe_name
from scenarios.batch import CSV_COLUMNS, DEFAULT_AXES, PRESETS, generate_batch, parse_csv

_SMALL = {
    "speeds_kt": [0.0, 20.0, 40.0],
    "directions_deg": [0.0, 90.0],
    "mass_fractions": [0.5, 1.0],
    "cg_offsets_m": [-0.05, 0.05],
    "failure_types": ["none", "engine", "sensor_noise"],
    "severities": [1.0],
    "onset_phases": None,
}
_TINY = {
    "speeds_kt": [10.0, 30.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine"],
    "severities": [1.0],
    "onset_phases": None,
}


def _serve(app: AdminApp) -> tuple[Any, threading.Thread, str]:
    server = create_server(app, "127.0.0.1", 0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture()
def admin(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Geçici kuyruk + panel sunucusu (iş parçacığı); kapanışta düzgün durdurulur."""
    queue_path = tmp_path / "queue.sqlite3"
    runs_root = tmp_path / "runs"
    app = AdminApp(queue_path, runs_root=runs_root)
    server, thread, base = _serve(app)
    try:
        yield {"base": base, "app": app, "queue": queue_path, "runs": runs_root}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _req(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    *,
    token: str | None = None,
    query_token: str | None = None,
    raw_body: bytes | None = None,
) -> tuple[int, Any, bytes, dict[str, str]]:
    url = base + path
    if query_token is not None:
        url += ("&" if "?" in url else "?") + "token=" + query_token
    headers: dict[str, str] = {}
    data: bytes | None = None
    if raw_body is not None:
        data = raw_body
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["X-Admin-Token"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            status = int(response.status)
            resp_headers = {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
    ctype = resp_headers.get("content-type", "")
    parsed = json.loads(raw.decode("utf-8")) if "application/json" in ctype else None
    return status, parsed, raw, resp_headers


# ------------------------------------------------------------------ sayfa + meta


def test_index_page_health_and_defaults(admin: dict[str, Any]) -> None:
    """``GET /`` tek sayfa HTML (token boş); health; defaults eksen/preset/CSV kolonları."""
    base = admin["base"]
    status, _, raw, headers = _req(base, "GET", "/")
    assert status == 200 and "text/html" in headers["content-type"]
    html = raw.decode("utf-8")
    assert "KOVAN 2.0 — Yönetim Paneli" in html and 'var TOKEN = "";' in html
    for marker in ('id="tab-builder"', 'id="tab-eval"', 'id="tab-queue"', "engine.worker",
                   "Senaryo Listesi Oluşturucu", "CSV Yükle", "Değerlendirme"):
        assert marker in html, marker
    status, health, _, _ = _req(base, "GET", "/api/health")
    assert status == 200 and health["ok"] is True and health["schema"].startswith("w6_admin/")
    status, defaults, _, _ = _req(base, "GET", "/api/defaults")
    assert status == 200
    assert defaults["csv_columns"] == list(CSV_COLUMNS)
    assert defaults["axes_default"] == DEFAULT_AXES
    assert defaults["failure_types"] == ["none", "engine", "flap_gear", "cg_shift", "sensor_noise"]
    assert defaults["onset_phases"] == ["takeoff", "climb", "cruise", "descent", "approach", "landing"]
    assert len(defaults["def_hash"]) == 64
    bundle = defaults["bundle"]
    assert bundle["aircraft_def"].get("aircraft_id") and bundle["autopilot_def"].get("gains")
    assert bundle["options"] == {"use_twin_commands": True, "cruise_speedup": 1.0}
    assert defaults["presets"][0]["label"].startswith("Tam grid")
    assert any("Küçük" in p["label"] for p in defaults["presets"])
    assert defaults["max_factorial_rows"] == 200_000
    # State: boş kuyruk, varsayılan tanım özeti, sunucu bilgisi.
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200
    assert state["queue"]["counts"] == {"pending": 0, "running": 0, "done": 0, "failed": 0,
                                        "canceled": 0, "total": 0}
    assert state["workers"] == [] and state["batches"] == []
    assert state["default_def"]["def_hash"] == defaults["def_hash"]
    assert state["server"]["flights_per_second_estimate"] == pytest.approx(0.44)


# --------------------------------------------------------- estimate + CSV export


def test_estimate_export_and_generate_flow(admin: dict[str, Any]) -> None:
    """Estimate 72; CSV dışa aktarım BOM'lu 72 satır; üret+kuyruk partiyi ve işleri yazar."""
    base = admin["base"]
    status, est, _, _ = _req(base, "POST", "/api/batches/estimate", {"mode": "factorial", "axes": _SMALL})
    assert status == 200
    assert est["estimate"]["total"] == 72
    assert est["estimate"]["breakdown"]["failure_variants"] == 3
    assert est["estimated_seconds"] == pytest.approx(72 / 0.44)
    assert est["max_rows"] == 200_000
    # Metin (virgüllü) eksenler de kabul edilir.
    text_axes = {"speeds_kt": "0, 20, 40", "directions_deg": "0, 90", "mass_fractions": "0.5,1",
                 "cg_offsets_m": "-0.05,0.05", "failure_types": "none,engine,sensor_noise",
                 "severities": "1", "onset_phases": ""}
    status, est2, _, _ = _req(base, "POST", "/api/batches/estimate", {"mode": "factorial", "axes": text_axes})
    assert status == 200 and est2["estimate"]["total"] == 72
    # weighted: count zorunlu
    status, err, _, _ = _req(base, "POST", "/api/batches/estimate", {"mode": "weighted", "axes": _SMALL})
    assert status == 400 and "count" in err["error"]
    status, estw, _, _ = _req(base, "POST", "/api/batches/estimate",
                              {"mode": "weighted", "axes": _SMALL, "count": 50})
    assert status == 200 and estw["estimate"]["total"] == 50
    # Güvenlik sınırı: tahmin sınırı aşar (tahmin yine hesaplanır), üretim 400 döner.
    big_axes = {
        "speeds_kt": [0.0, 10.0, 20.0, 30.0, 40.0],
        "directions_deg": [float(d) for d in range(0, 361, 30)],
        "mass_fractions": [0.0, 0.5, 1.0, 1.2],
        "cg_offsets_m": [-0.05, -0.025, 0.0, 0.025, 0.05],
        "failure_types": ["none", "engine", "flap_gear", "cg_shift", "sensor_noise"],
        "severities": [0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0],
        "onset_phases": ["takeoff", "climb", "cruise", "descent", "approach", "landing"],
    }
    expected_big = 5 * 13 * 4 * 5 * (1 + 4 * 8 * 6)
    assert expected_big == 250_900
    status, estbig, _, _ = _req(base, "POST", "/api/batches/estimate", {"mode": "factorial", "axes": big_axes})
    assert status == 200 and estbig["estimate"]["total"] == expected_big > estbig["max_rows"]
    status, errbig, _, _ = _req(base, "POST", "/api/batches/generate",
                                {"label": "dev", "mode": "factorial", "axes": big_axes})
    assert status == 400 and "güvenlik sınırı" in errbig["error"]

    # CSV dışa aktarım (indirme yanıtı).
    status, _, raw_csv, headers = _req(base, "POST", "/api/csv/export",
                                       {"mode": "factorial", "axes": _SMALL, "seed": 7})
    assert status == 200 and "text/csv" in headers["content-type"]
    assert headers["x-row-count"] == "72"
    assert "senaryolar_seed7.csv" in headers["content-disposition"]
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    parsed = parse_csv(raw_csv.decode("utf-8-sig"), default_seed=7)
    assert parsed.ok and len(parsed.rows) == 72
    assert parsed.rows[0].scenario_id == "g7-000000"

    # Üret + kuyruğa ekle.
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "kucuk parti", "mode": "factorial", "axes": _SMALL, "seed": 7,
         "enqueue": True, "reuse": True, "priority": 3, "max_attempts": 2, "notes": "deneme"},
    )
    assert status == 200
    assert created["count"] == 72 and created["pending"] == 72 and created["reused"] == 0
    assert created["enqueued"] is True and created["label"] == "kucuk parti"
    assert created["batch_id"].startswith("b")
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert len(state["batches"]) == 1
    batch = state["batches"][0]
    assert batch["label"] == "kucuk parti" and batch["notes"] == "deneme"
    assert batch["source"] == "generated" and batch["seed"] == 7 and batch["mode"] == "factorial"
    assert batch["counts"]["pending"] == 72 and batch["counts"]["total"] == 72
    assert batch["axes"]["speeds_kt"] == [0.0, 20.0, 40.0]
    # Aynı listeyi ikinci kez ekle → hiç koşulmamış olduğundan yine pending (reuse yalnız done işler).
    status, again, _, _ = _req(base, "POST", "/api/batches/generate",
                               {"label": "tekrar", "axes": _SMALL, "seed": 7})
    assert status == 200 and again["pending"] == 72 and again["reused"] == 0


# ----------------------------------------------- kuyruğa eklemeden + parti aksiyonları


def test_generate_without_enqueue_then_retry_cancel_delete(admin: dict[str, Any]) -> None:
    """``enqueue=false`` → parti hazır (iptal); retry-failed → bekleyen; cancel; delete; 404/409."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "hazir", "axes": _TINY, "seed": 3, "enqueue": False},
    )
    assert status == 200 and created["count"] == 4
    assert created["pending"] == 0 and created["canceled"] == 4 and created["enqueued"] is False
    bid = created["batch_id"]
    status, state, _, _ = _req(base, "GET", "/api/state")
    counts = state["batches"][0]["counts"]
    assert counts["canceled"] == 4 and counts["pending"] == 0
    # Kuyruğa al (iptalleri yeniden dene).
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/retry-failed", {})
    assert status == 200 and res["retried"] == 4
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert state["batches"][0]["counts"]["pending"] == 4
    # Bekleyenleri iptal et.
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/cancel", {})
    assert status == 200 and res["canceled"] == 4
    # CSV indirme (parti kayıtlı): 4 satır, başlık CSV_COLUMNS.
    status, _, raw_csv, headers = _req(base, "GET", f"/api/batches/{bid}/csv")
    assert status == 200 and headers["x-row-count"] == "4"
    parsed = parse_csv(raw_csv.decode("utf-8-sig"), default_seed=3)
    assert parsed.ok and [r.scenario_id for r in parsed.rows] == ["g3-000000", "g3-000001", "g3-000002", "g3-000003"]
    # Sil (çalışan iş yok) → 200; sonra 404.
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/delete", {})
    assert status == 200 and res["deleted"] == 4
    status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 404
    status, err, _, _ = _req(base, "POST", f"/api/batches/{bid}/cancel", {})
    assert status == 404
    status, err, _, _ = _req(base, "POST", "/api/batches/bulunmayan/delete", {})
    assert status == 404
    # Çalışan iş varken silme → 409.
    status, created, _, _ = _req(base, "POST", "/api/batches/generate",
                                 {"label": "kosan", "axes": _TINY, "seed": 4})
    bid2 = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        claimed = store.claim(limit=1, worker_id="w-test", lease_s=60.0)
    assert len(claimed) == 1
    status, err, _, _ = _req(base, "POST", f"/api/batches/{bid2}/delete", {})
    assert status == 409 and "çalışan iş" in err["error"]


# ------------------------------------------------------------------ CSV içe aktarma


def test_csv_import_with_errors_and_reimport(admin: dict[str, Any]) -> None:
    """Geçerli + bozuk satırlı CSV: geçerli satırlar parti olur, hatalar satır no ile döner."""
    base = admin["base"]
    rows = generate_batch(_TINY, seed=5)  # 4 satır
    from scenarios.batch import rows_to_csv

    bad = copy.deepcopy(rows[0])
    bad.scenario["scenario_id"] = "bozuk"
    bad.scenario["wind"]["speed_kt"] = "abc"  # sayı değil → satır hatası
    csv_text = rows_to_csv([*rows, bad])
    status, res, _, _ = _req(base, "POST", "/api/batches/import",
                             {"label": "csv-deneme", "csv": csv_text, "enqueue": True, "seed": 5})
    assert status == 200
    assert res["count"] == 4 and res["invalid"] == 1 and res["total_rows"] == 5
    assert res["pending"] == 4 and res["enqueued"] is True
    assert res["errors"][0]["row"] == 6  # başlık 1 + 4 geçerli + bozuk satır
    assert res["errors"][0]["scenario_id"] == "bozuk"
    assert any("wind_speed_kt" in m for m in res["errors"][0]["errors"])
    bid = res["batch_id"]
    status, ev, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200
    assert ev["batch"]["source"] == "csv" and ev["batch"]["label"] == "csv-deneme"
    assert ev["batch"]["meta"]["import_errors"] == 1 and ev["batch"]["meta"]["total_rows"] == 5
    assert len(ev["rows"]) == 4 and all(r["status"] == "pending" for r in ev["rows"])
    assert ev["ready"] is False and ev["metrics"] is None and ev["evaluated"] == 0
    # Yeniden indirilen CSV 4 satır (bozuk satır partide yok).
    status, _, raw_csv, headers = _req(base, "GET", f"/api/batches/{bid}/csv")
    assert headers["x-row-count"] == "4" and parse_csv(raw_csv.decode("utf-8-sig")).ok
    # Yalnız bozuk CSV → 400 + hata listesi.
    status, err, _, _ = _req(base, "POST", "/api/batches/import",
                             {"csv": "wind_speed_kt,wind_direction_deg,mass_kg,failure_type\nx,0,9000,engine\n"})
    assert status == 400 and "geçerli satır yok" in err["error"] and len(err["errors"]) == 1
    # Eksik zorunlu kolon → 400.
    status, err, _, _ = _req(base, "POST", "/api/batches/import", {"csv": "wind_speed_kt,mass_kg\n20,9000\n"})
    assert status == 400 and "zorunlu kolon" in err["error"]
    # Boş csv → 400.
    status, err, _, _ = _req(base, "POST", "/api/batches/import", {"csv": "   "})
    assert status == 400


# -------------------------------------------------- değerlendirme + iş + telemetri


def _complete_jobs_with_fake_results(admin: dict[str, Any], bid: str) -> dict[str, int]:
    """Partinin tüm bekleyen işlerini tamamlar: none → full_success, diğer → failure (crash)."""
    ids: dict[str, int] = {}
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-test", lease_s=60.0)
        for job in jobs:
            sid = job["scenario_id"]
            ftype = job["scenario"]["failure"]["type"]
            ok = ftype == "none"
            summary = {
                "scenario_id": sid,
                "tier": 1,
                "outcome": "full_success" if ok else "failure",
                "max_g": 2.5 if ok else 7.0,
                "failure_reasons": [] if ok else ["crash"],
                "tailstrike": False,
            }
            # Telemetri CSV'si (motorun --telemetry çıktısı gibi): 12 satır.
            tel_dir = admin["runs"] / safe_name(bid) / "telemetry"
            tel_dir.mkdir(parents=True, exist_ok=True)
            tel = ["t_s,phase,alt_ft,nz"]
            for i in range(12):
                tel.append(f"{i * 0.1:.1f},cruise,{1000 + i * 10},{(1.0 if ok else 3.0) + i * 0.05:.2f}")
            (tel_dir / f"{safe_name(sid)}.csv").write_text("\n".join(tel) + "\n", encoding="utf-8")
            assert store.complete(job["id"], lease_token=job["lease_token"], summary=summary,
                                  run_dir=str(admin["runs"] / safe_name(bid)), wall_s=5.0 + 0.1 * job["id"])
            ids[sid] = job["id"]
    return ids


def test_evaluation_metrics_rows_and_job_endpoints(admin: dict[str, Any]) -> None:
    """Tamamlanan işler: metrics.evaluate özeti, outcome/sebep sayaçları, satırlar, detay, telemetri."""
    base = admin["base"]
    status, created, _, _ = _req(base, "POST", "/api/batches/generate",
                                 {"label": "degerlendirme", "axes": _TINY, "seed": 2})
    bid = created["batch_id"]
    # Henüz iş bitmedi: boş değerlendirme.
    status, ev0, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200 and ev0["ready"] is False and ev0["counts"]["pending"] == 4
    ids = _complete_jobs_with_fake_results(admin, bid)
    status, ev, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200
    assert ev["evaluated"] == 4 and ev["counts"]["done"] == 4 and ev["counts"]["pending"] == 0
    assert ev["outcomes"] == {"full_success": 2, "partial_success": 0, "failure": 2}
    m = ev["metrics"]
    assert m["full_success_rate"] == pytest.approx(0.5)
    assert m["partial_success_rate"] == pytest.approx(0.0)
    assert m["crash_rate"] == pytest.approx(0.5)
    assert m["max_g_p99"] == pytest.approx(7.0)
    assert m["tailstrike_rate"] == pytest.approx(0.0)
    assert isinstance(m["rca"], dict) and m["rca"]["physical"] and m["rca"]["control"]
    assert m["generation"] == 0
    reasons = {item["reason"]: item["count"] for item in ev["top_failure_reasons"]}
    assert reasons["crash"] == 2
    assert ev["max_g"]["mean"] == pytest.approx(4.75) and ev["max_g"]["max"] == pytest.approx(7.0)
    rows = ev["rows"]
    assert len(rows) == 4 and all(r["status"] == "done" for r in rows)
    assert {r["outcome"] for r in rows} == {"full_success", "failure"}
    assert all(r["scenario_brief"]["profile"] == "full_mission" for r in rows)
    assert ev["rows_truncated"] is False
    # İş listesi filtreleri.
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=done")
    assert status == 200 and len(jr["jobs"]) == 4
    status, jr, _, _ = _req(base, "GET", "/api/jobs?outcome=failure")
    assert status == 200 and len(jr["jobs"]) == 2
    assert all(j["max_g"] == pytest.approx(7.0) for j in jr["jobs"])
    status, jr, _, _ = _req(base, "GET", "/api/jobs?search=engine&limit=10")
    assert status == 200 and len(jr["jobs"]) == 2 and all("engine" in j["label"] for j in jr["jobs"])
    status, err, _, _ = _req(base, "GET", "/api/jobs?status=kaos")
    assert status == 400 and "durum" in err["error"]
    status, err, _, _ = _req(base, "GET", "/api/jobs?limit=0")
    assert status == 400
    status, err, _, _ = _req(base, "GET", "/api/jobs?limit=abc")
    assert status == 400
    # İş detayı: senaryo + özet.
    engine_sid = next(sid for sid, job_id in ids.items()
                      if any(r["id"] == job_id and r["outcome"] == "failure" for r in rows))
    engine_job = ids[engine_sid]
    status, detail, _, _ = _req(base, "GET", f"/api/jobs/{engine_job}")
    assert status == 200
    job = detail["job"]
    assert job["scenario"]["scenario_id"] == engine_sid
    assert job["scenario"]["failure"]["type"] == "engine"
    assert job["summary"]["outcome"] == "failure" and job["summary"]["failure_reasons"] == ["crash"]
    assert job["worker_id"] == "w-test" and job["run_dir"].endswith(safe_name(bid))
    # Telemetri: 12 satır, sayısal dönüşüm, kolonlar.
    status, tel, _, _ = _req(base, "GET", f"/api/jobs/{engine_job}/telemetry")
    assert status == 200
    assert tel["columns"] == ["t_s", "phase", "alt_ft", "nz"]
    assert tel["total"] == 12 and tel["stride"] == 1 and len(tel["rows"]) == 12
    assert tel["rows"][0][0] == pytest.approx(0.0) and tel["rows"][0][1] == "cruise"
    assert tel["rows"][5][2] == pytest.approx(1050.0) and tel["rows"][5][3] == pytest.approx(3.25)
    assert tel["scenario_id"] == engine_sid
    # İş aksiyonları: done iş retry/cancel edilemez (409); bilinmeyen iş 404.
    status, err, _, _ = _req(base, "POST", f"/api/jobs/{engine_job}/retry", {})
    assert status == 409
    status, err, _, _ = _req(base, "POST", f"/api/jobs/{engine_job}/cancel", {})
    assert status == 409
    status, err, _, _ = _req(base, "POST", "/api/jobs/999999/retry", {})
    assert status == 404
    status, err, _, _ = _req(base, "GET", "/api/jobs/999999")
    assert status == 404


def test_telemetry_downsample_and_missing_telemetry(admin: dict[str, Any]) -> None:
    """1200 satırlık telemetri 500'e seyreltilir (stride 3); telemetrisiz iş 404 verir."""
    base = admin["base"]
    status, created, _, _ = _req(base, "POST", "/api/batches/generate",
                                 {"label": "tel", "axes": _TINY, "seed": 9})
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w", lease_s=60.0)
    tel_dir = admin["runs"] / safe_name(bid) / "telemetry"
    tel_dir.mkdir(parents=True, exist_ok=True)
    first_sid = jobs[0]["scenario_id"]
    lines = ["t_s,alt_ft"] + [f"{i * 0.01:.2f},{100 + i}" for i in range(1200)]
    (tel_dir / f"{safe_name(first_sid)}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            store.complete(job["id"], lease_token=job["lease_token"],
                           summary={"scenario_id": job["scenario_id"], "tier": 1, "outcome": "partial_success",
                                    "max_g": 2.0, "failure_reasons": [], "tailstrike": False},
                           run_dir=str(admin["runs"] / safe_name(bid)))
    status, tel, _, _ = _req(base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry")
    assert status == 200
    assert tel["total"] == 1200 and tel["stride"] == 3 and len(tel["rows"]) == 400
    assert tel["rows"][1][0] == pytest.approx(0.03) and tel["rows"][1][1] == pytest.approx(103.0)
    # İkinci işin telemetrisi yok → 404.
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{jobs[1]['id']}/telemetry")
    assert status == 404 and "telemetri" in err["error"]


def test_pending_job_cancel_retry_and_queue_retry_all(admin: dict[str, Any]) -> None:
    """Bekleyen iş: cancel → canceled; retry → pending; /api/queue/retry-failed toplu; işçi durumu."""
    base = admin["base"]
    status, created, _, _ = _req(base, "POST", "/api/batches/generate",
                                 {"label": "kuyruk", "axes": _TINY, "seed": 11})
    bid = created["batch_id"]
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending")
    pending_ids = [j["id"] for j in jr["jobs"]]
    assert len(pending_ids) == 4
    job_id = pending_ids[0]
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{job_id}/cancel", {})
    assert status == 200 and res["status"] == "canceled"
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{job_id}/cancel", {})
    assert status == 409
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{job_id}/retry", {})
    assert status == 200 and res["status"] == "pending"
    # Bir iş daha iptal et (ikinci cancel 409); parti cancel kalan 3 bekleyeni iptal eder → 3.
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{pending_ids[1]}/cancel", {})
    assert status == 200 and res["status"] == "canceled"
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{pending_ids[1]}/cancel", {})
    assert status == 409
    status, res, _, _ = _req(base, "POST", "/api/batches/" + bid + "/cancel", {})
    assert status == 200 and res["canceled"] == 3
    # Şimdi dört iş de iptal; toplu retry hepsini kuyruğa geri alır.
    status, res, _, _ = _req(base, "POST", "/api/queue/retry-failed", {})
    assert status == 200 and res["retried"] == 4
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending")
    assert len(jr["jobs"]) == 4
    # İşçi kaydı state'e yansır (register + heartbeat).
    with QueueStore(admin["queue"]) as store:
        store.register_worker("w-panel", pid=4321, host="h")
        store.heartbeat_worker("w-panel", status="running", current_job="x:1", chunks_done=2,
                               jobs_done=10, jobs_failed=1)
        claimed = store.claim(limit=1, worker_id="w-panel", lease_s=60.0)
    assert len(claimed) == 1
    status, state, _, _ = _req(base, "GET", "/api/state")
    workers = {w["worker_id"]: w for w in state["workers"]}
    assert workers["w-panel"]["alive"] is True and workers["w-panel"]["status"] == "running"
    assert workers["w-panel"]["pid"] == 4321
    # Aynı işi ikinci engine sahiplenemez (kuyruk tutarlılığı panel üzerinden).
    assert state["queue"]["counts"]["running"] == 1 and state["queue"]["counts"]["pending"] == 3


# ------------------------------------------------------------------ token + hatalar


def test_token_auth_and_input_validation(tmp_path: Path) -> None:
    """Token verilince tüm uçlar X-Admin-Token ya da ?token= ister; bozuk girdiler 400/404."""
    app = AdminApp(tmp_path / "q.sqlite3", token="s3cret-token")
    server, thread, base = _serve(app)
    try:
        status, _, raw, _ = _req(base, "GET", "/")
        assert status == 401 and b"yetkisiz" in raw
        status, _, raw, _ = _req(base, "GET", "/", token="yanlis")
        assert status == 401
        status, _, raw, _ = _req(base, "GET", "/", query_token="s3cret-token")
        assert status == 200 and 'var TOKEN = "s3cret-token";' in raw.decode("utf-8")
        status, _, _, _ = _req(base, "GET", "/api/state")
        assert status == 401
        status, state, _, _ = _req(base, "GET", "/api/state", token="s3cret-token")
        assert status == 200 and state["server"]["token_required"] is True
        status, state, _, _ = _req(base, "GET", "/api/health", query_token="s3cret-token")
        assert status == 200
        # CSV indirme bağlantısı ?token= ile çalışır.
        status, created, _, _ = _req(base, "POST", "/api/batches/generate",
                                     {"label": "tok", "axes": _TINY, "seed": 1}, token="s3cret-token")
        assert status == 200
        status, _, _, headers = _req(base, "GET", f"/api/batches/{created['batch_id']}/csv",
                                     query_token="s3cret-token")
        assert status == 200 and headers["x-row-count"] == "4"
        # Token'sız yazma 401.
        status, _, _, _ = _req(base, "POST", "/api/queue/retry-failed", {})
        assert status == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_unknown_routes_and_bad_bodies(admin: dict[str, Any]) -> None:
    """Bilinmeyen uç 404; bozuk JSON / nesne olmayan gövde / bilinmeyen eksen 400."""
    base = admin["base"]
    status, err, _, _ = _req(base, "GET", "/api/yok")
    assert status == 404 and "bulunamadı" in err["error"]
    status, err, _, _ = _req(base, "POST", "/api/batches/generate", raw_body=b"{bozuk json")
    assert status == 400 and "geçersiz JSON" in err["error"]
    status, err, _, _ = _req(base, "POST", "/api/batches/generate", raw_body=b"[1,2,3]")
    assert status == 400 and "nesne" in err["error"]
    status, err, _, _ = _req(base, "POST", "/api/batches/estimate",
                             {"axes": {"bilinmeyen_eksen": [1.0]}})
    assert status == 400 and "bilinmeyen eksen" in err["error"]
    status, err, _, _ = _req(base, "POST", "/api/batches/generate",
                             {"axes": {"speeds_kt": [0.0], "directions_deg": [0.0],
                                       "mass_fractions": [1.0], "cg_offsets_m": [0.0],
                                       "failure_types": ["ufo"]}})
    assert status == 400 and "arıza türü" in err["error"]
    status, err, _, _ = _req(base, "POST", "/api/batches/generate",
                             {"axes": {"speeds_kt": [0.0], "directions_deg": [0.0],
                                       "mass_fractions": [1.0], "cg_offsets_m": [0.0],
                                       "failure_types": ["none"]}, "def": {"aircraft_def": {}}})
    assert status == 400 and "def geçersiz" in err["error"]
    # Preset küçük ekseni SUNUCUDA 72 üretmeli (JS hesabıyla aynı).
    status, est, _, _ = _req(base, "POST", "/api/batches/estimate",
                             {"mode": "factorial", "axes": {**DEFAULT_AXES, **PRESETS["small"]}})
    assert status == 200 and est["estimate"]["total"] == 72
    # Boş gövdeyle POST ({} gibi) generate → varsayılan eksenlerle 1500'lük parti (izinli).
    # (Test hızlı kalsın diye göndermiyoruz; estimate varsayılanı sınar.)
    status, est_default, _, _ = _req(base, "POST", "/api/batches/estimate", {"mode": "factorial"})
    assert status == 200 and est_default["estimate"]["total"] == 1500
