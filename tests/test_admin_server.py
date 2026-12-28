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
import gzip
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import admin.server as server_module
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
_FIVE = {
    "speeds_kt": [0.0, 20.0, 40.0, 60.0, 80.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
    "severities": [1.0],
    "onset_phases": None,
}
_SIX = {
    "speeds_kt": [0.0, 20.0, 40.0],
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
    extra_headers: dict[str, str] | None = None,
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
    if extra_headers:
        headers.update(extra_headers)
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


# ------------------------------------------- W6.1: tanım presetleri / def_key / override


def _write_fake_defs(defs_root: Path) -> None:
    """Geçici ``defs_root`` altında sahte paketler: gen2_run, gen3_run + filtre dışı adaylar."""
    gen2 = defs_root / "chain" / "artifacts" / "gen2_run"
    gen2.mkdir(parents=True, exist_ok=True)
    (gen2 / "aircraft_def.json").write_text(
        json.dumps({"aircraft_id": "jet_sahte_g2"}), encoding="utf-8"
    )
    (gen2 / "autopilot_def.json").write_text(
        json.dumps(
            {
                "name": "sahte-gen2-ap",
                "generation": 2,
                "family": "pid",
                "gains": {"kp": 1.0},
                "structure": {},
            }
        ),
        encoding="utf-8",
    )
    gen3 = defs_root / "chain" / "artifacts" / "gen3_run"
    gen3.mkdir(parents=True, exist_ok=True)
    (gen3 / "autopilot_def.json").write_text(
        json.dumps({"name": "sahte-gen3-ap", "generation": 3, "gains": {"kp": 2.0}}),
        encoding="utf-8",
    )
    # Ebeveyn adı ``_run`` ile bitmiyor ve kardeş aircraft_def.json yok → listelenmez.
    ignored = defs_root / "chain" / "artifacts" / "ignored_defs"
    ignored.mkdir(parents=True, exist_ok=True)
    (ignored / "autopilot_def.json").write_text(
        json.dumps({"name": "yok-sayilmali", "gains": {}}), encoding="utf-8"
    )
    # Bozuk JSON → sessizce atlanır.
    broken = defs_root / "chain" / "artifacts" / "broken_run"
    broken.mkdir(parents=True, exist_ok=True)
    (broken / "autopilot_def.json").write_text("{bozuk json", encoding="utf-8")


@pytest.fixture()
def admin_defs(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Sahte ``defs_root`` ile geçici kuyruk + panel sunucusu."""
    defs_root = tmp_path / "defs"
    _write_fake_defs(defs_root)
    queue_path = tmp_path / "queue.sqlite3"
    runs_root = tmp_path / "runs"
    app = AdminApp(queue_path, runs_root=runs_root, defs_root=defs_root)
    server, thread, base = _serve(app)
    try:
        yield {
            "base": base,
            "app": app,
            "queue": queue_path,
            "runs": runs_root,
            "defs_root": defs_root,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_def_presets_and_defs_root(admin_defs: dict[str, Any]) -> None:
    """``/api/defaults.def_presets``: ilk eleman __default__, sahte gen2/gen3, bundle yok."""
    base = admin_defs["base"]
    defs_root = admin_defs["defs_root"]
    status, defaults, _, _ = _req(base, "GET", "/api/defaults")
    assert status == 200
    assert defaults["defs_root"] == str(defs_root)
    presets = defaults["def_presets"]
    assert isinstance(presets, list)
    assert [p["def_key"] for p in presets] == ["__default__", "gen2_run", "gen3_run"]
    required = {
        "def_key", "label", "def_hash", "options", "autopilot_name", "generation",
        "aircraft_id", "source",
    }
    for preset in presets:
        assert set(preset) == required
        assert "bundle" not in preset
        digest = preset["def_hash"]
        assert len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest)
        assert preset["options"] == {"use_twin_commands": True, "cruise_speedup": 1.0}
    d0, g2, g3 = presets
    assert d0["def_hash"] == defaults["def_hash"]
    assert d0["source"] == "default"
    assert d0["label"] == "Varsayılan (AircraftDefinition.example + DEFAULT_AUTOPILOT_DEF)"
    assert d0["options"] == defaults["bundle"]["options"]
    assert d0["autopilot_name"] == defaults["bundle"]["autopilot_def"]["name"]
    assert d0["generation"] == defaults["bundle"]["autopilot_def"].get("generation")
    assert d0["aircraft_id"] == defaults["bundle"]["aircraft_def"]["aircraft_id"]
    assert g2["label"] == "gen2_run: sahte-gen2-ap (gen 2)"
    assert g2["autopilot_name"] == "sahte-gen2-ap" and g2["generation"] == 2
    assert g2["aircraft_id"] == "jet_sahte_g2"
    assert g2["source"] == "chain/artifacts/gen2_run"
    assert g3["label"] == "gen3_run: sahte-gen3-ap (gen 3)"
    assert g3["autopilot_name"] == "sahte-gen3-ap" and g3["generation"] == 3
    # Kardeş aircraft_def.json yok → varsayılan aircraft_def kullanılır.
    assert g3["aircraft_id"] == defaults["bundle"]["aircraft_def"]["aircraft_id"]
    assert g3["source"] == "chain/artifacts/gen3_run"
    assert len({d0["def_hash"], g2["def_hash"], g3["def_hash"]}) == 3
    # Mevcut alanlar korunur; filtre dışı/bozuk adaylar listeye girmez.
    assert defaults["bundle"]["aircraft_def"] and defaults["bundle"]["autopilot_def"]
    assert defaults["presets"][0]["label"].startswith("Tam grid")
    assert all(p["def_key"] not in ("ignored_defs", "broken_run") for p in presets)


def test_def_presets_without_defs_root(tmp_path: Path) -> None:
    """``defs_root=None`` → yalnız __default__; varsayılan ``defs_root`` "artifacts" kalır."""
    app = AdminApp(tmp_path / "q.sqlite3", defs_root=None)
    assert app.defs_root is None
    status, raw, _, _ = app.handle("GET", "/api/defaults")
    assert status == 200
    data = json.loads(raw.decode("utf-8"))
    assert data["defs_root"] is None
    assert [p["def_key"] for p in data["def_presets"]] == ["__default__"]
    assert "bundle" not in data["def_presets"][0]
    assert AdminApp(tmp_path / "q2.sqlite3").defs_root == Path("artifacts")


def test_discover_def_bundles_conflict_uses_relative_posix_key(tmp_path: Path) -> None:
    """Aynı ebeveyn adlı iki aday çakışınca def_key root'a göre göreli posix yol olur."""
    defs_root = tmp_path / "defs"
    for sub in ("a", "b"):
        folder = defs_root / sub / "genX_run"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "autopilot_def.json").write_text(
            json.dumps({"name": f"ap-{sub}", "generation": 1, "gains": {}}), encoding="utf-8"
        )
    app = AdminApp(tmp_path / "q.sqlite3", defs_root=defs_root)
    presets = app.discover_def_bundles()
    assert [p["def_key"] for p in presets] == ["__default__", "a/genX_run", "b/genX_run"]
    assert presets[1]["label"] == "genX_run: ap-a (gen 1)"
    assert presets[1]["source"] == "a/genX_run"
    assert presets[2]["source"] == "b/genX_run"


def test_generate_with_def_key_and_options_override(admin_defs: dict[str, Any]) -> None:
    """``def_key`` preset seçer; ``options_override`` kopyada uygulanır; geçersizler 400."""
    base = admin_defs["base"]
    status, defaults, _, _ = _req(base, "GET", "/api/defaults")
    assert status == 200
    default_hash = defaults["def_hash"]
    default_options = {"use_twin_commands": True, "cruise_speedup": 1.0}
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "g2", "axes": _TINY, "seed": 5, "def_key": "gen2_run"},
    )
    assert status == 200 and created["def_hash"] != default_hash
    with QueueStore(admin_defs["queue"]) as store:
        batch = store.get_batch(created["batch_id"])
        stored_default = store.get_default_def()
    assert batch["def_bundle"]["autopilot_def"]["name"] == "sahte-gen2-ap"
    assert batch["def_bundle"]["aircraft_def"]["aircraft_id"] == "jet_sahte_g2"
    assert batch["def_hash"] == created["def_hash"]
    assert batch["options"] == default_options
    assert batch["meta"]["def_key"] == "gen2_run"
    assert defaults["bundle"]["options"] == default_options
    # Bilinmeyen def_key → 400 + mevcut anahtarlar.
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "yok", "axes": _TINY, "seed": 5, "def_key": "boyle_bir_paket_yok"},
    )
    assert status == 400 and "bilinmeyen def_key" in err["error"]
    assert "boyle_bir_paket_yok" in err["error"] and "__default__" in err["error"]
    # options_override: kopya üzerinde uygulanır, saklı preset/varsayılan değişmez.
    status, created2, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {
            "label": "g2-opt",
            "axes": _TINY,
            "seed": 6,
            "def_key": "gen2_run",
            "options_override": {"use_twin_commands": False, "cruise_speedup": 2.0},
        },
    )
    assert status == 200
    with QueueStore(admin_defs["queue"]) as store:
        batch2 = store.get_batch(created2["batch_id"])
        stored_default_after = store.get_default_def()
    assert batch2["def_bundle"]["autopilot_def"]["name"] == "sahte-gen2-ap"
    assert batch2["options"] == {"use_twin_commands": False, "cruise_speedup": 2.0}
    assert batch2["def_bundle"]["options"] == {
        "use_twin_commands": False, "cruise_speedup": 2.0,
    }
    assert batch2["meta"]["def_key"] == "gen2_run"
    assert batch2["def_hash"] != batch["def_hash"]
    assert stored_default["options"] == default_options
    assert stored_default_after["options"] == default_options
    status, defaults2, _, _ = _req(base, "GET", "/api/defaults")
    assert status == 200 and defaults2["bundle"]["options"] == default_options
    g2_preset = next(p for p in defaults2["def_presets"] if p["def_key"] == "gen2_run")
    assert g2_preset["options"] == default_options
    assert g2_preset["def_hash"] == created["def_hash"]
    # Geçersiz override'lar → 400.
    for override in (
        {"x": 1},
        {"use_twin_commands": "evet"},
        {"use_twin_commands": 1},
        {"cruise_speedup": -1.0},
        {"cruise_speedup": 0},
        {"cruise_speedup": True},
        {"cruise_speedup": "2"},
    ):
        status, err, _, _ = _req(
            base, "POST", "/api/batches/generate",
            {"label": "kotu", "axes": _TINY, "seed": 5, "options_override": override},
        )
        assert status == 400, override
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "kotu", "axes": _TINY, "seed": 5, "options_override": [1]},
    )
    assert status == 400
    # Mevcut "def" (tam paket) alanı çalışır; def_key verilmediyse meta'ya yazılmaz.
    status, created3, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "tamdef", "axes": _TINY, "seed": 7, "def": defaults["bundle"]},
    )
    assert status == 200 and created3["def_hash"] == default_hash
    with QueueStore(admin_defs["queue"]) as store:
        batch3 = store.get_batch(created3["batch_id"])
    assert "def_key" not in batch3["meta"]
    # def_key="__default__" verilirse meta'ya yazılır; override options'a uygulanır.
    status, created4, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {
            "label": "varsayilan-opt",
            "axes": _TINY,
            "seed": 8,
            "def_key": "__default__",
            "options_override": {"cruise_speedup": 1.5},
        },
    )
    assert status == 200 and created4["def_hash"] != default_hash
    with QueueStore(admin_defs["queue"]) as store:
        batch4 = store.get_batch(created4["batch_id"])
    assert batch4["meta"]["def_key"] == "__default__"
    assert batch4["options"] == {"use_twin_commands": True, "cruise_speedup": 1.5}


def test_import_with_def_key_and_options_override(admin_defs: dict[str, Any]) -> None:
    """``/api/batches/import`` gövdesinde ``def_key`` + ``options_override`` birlikte çalışır."""
    from scenarios.batch import rows_to_csv

    base = admin_defs["base"]
    csv_text = rows_to_csv(generate_batch(_TINY, seed=5))
    status, res, _, _ = _req(
        base, "POST", "/api/batches/import",
        {
            "label": "csv-g2",
            "csv": csv_text,
            "seed": 5,
            "def_key": "gen2_run",
            "options_override": {"use_twin_commands": False, "cruise_speedup": 3.0},
        },
    )
    assert status == 200 and res["count"] == 4
    with QueueStore(admin_defs["queue"]) as store:
        batch = store.get_batch(res["batch_id"])
    assert batch["def_bundle"]["autopilot_def"]["name"] == "sahte-gen2-ap"
    assert batch["options"] == {"use_twin_commands": False, "cruise_speedup": 3.0}
    assert batch["meta"]["def_key"] == "gen2_run"
    assert batch["meta"]["total_rows"] == 4 and batch["meta"]["import_errors"] == 0
    status, err, _, _ = _req(
        base, "POST", "/api/batches/import",
        {"csv": csv_text, "seed": 5, "def_key": "yok_boyle_paket"},
    )
    assert status == 400 and "bilinmeyen def_key" in err["error"]
    status, err, _, _ = _req(
        base, "POST", "/api/batches/import",
        {"csv": csv_text, "seed": 5, "def_key": "gen2_run", "options_override": {"x": 1}},
    )
    assert status == 400
    status, err, _, _ = _req(
        base, "POST", "/api/batches/import",
        {
            "csv": csv_text,
            "seed": 5,
            "def_key": "gen2_run",
            "options_override": {"use_twin_commands": "evet"},
        },
    )
    assert status == 400


# ------------------------------------------- W6.1: kooperatif iptal / telemetri gz / değerlendirme


def test_cancel_running_job_cooperative_and_states(admin: dict[str, Any]) -> None:
    """Running iş → 200 cancel_requested (bayrak kalır), done → 409, pending → canceled."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "kosan-iptal", "axes": _TINY, "seed": 21},
    )
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        claimed = store.claim(limit=1, worker_id="w-cancel", lease_s=60.0)
    assert len(claimed) == 1
    running_id = claimed[0]["id"]
    lease = claimed[0]["lease_token"]
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{running_id}/cancel", {})
    assert status == 200
    assert res == {"ok": True, "job_id": running_id, "status": "cancel_requested"}
    with QueueStore(admin["queue"]) as store:
        job = store.get_job(running_id)
    assert job["status"] == "running" and job["cancel_requested"] is True
    # İkinci istek de 200 "cancel_requested" döner (kooperatif iptal idempotent).
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{running_id}/cancel", {})
    assert status == 200 and res["status"] == "cancel_requested"
    status, detail, _, _ = _req(base, "GET", f"/api/jobs/{running_id}")
    assert status == 200
    assert detail["job"]["status"] == "running" and detail["job"]["cancel_requested"] is True
    # Çalışan iş tamamlanınca bayrak temizlenir; done iş iptal edilemez → 409.
    with QueueStore(admin["queue"]) as store:
        ok = store.complete(
            running_id,
            lease_token=lease,
            summary={
                "scenario_id": claimed[0]["scenario_id"],
                "tier": 1,
                "outcome": "full_success",
                "max_g": 2.0,
                "failure_reasons": [],
                "tailstrike": False,
            },
        )
    assert ok is True
    status, _, _, _ = _req(base, "POST", f"/api/jobs/{running_id}/cancel", {})
    assert status == 409
    # Pending iş doğrudan iptal edilir (mevcut davranış korunur).
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending")
    pending_id = jr["jobs"][0]["id"]
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{pending_id}/cancel", {})
    assert status == 200 and res == {"ok": True, "job_id": pending_id, "status": "canceled"}
    # Bilinmeyen iş → 404.
    status, _, _, _ = _req(base, "POST", "/api/jobs/999999/cancel", {})
    assert status == 404


def test_telemetry_gzip_file(admin: dict[str, Any]) -> None:
    """``telemetry/<safe>.csv.gz`` gzip ile açılır; aynı JSON şekli ve satır sayımı döner."""
    base = admin["base"]
    status, _, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "gz", "axes": _TINY, "seed": 12},
    )
    assert status == 200
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-gz", lease_s=60.0)
    run_dir = admin["runs"] / "custom_run"
    tel_dir = run_dir / "telemetry"
    tel_dir.mkdir(parents=True, exist_ok=True)
    sid = jobs[0]["scenario_id"]
    lines = ["t_s,phase,alt_ft,nz"]
    for i in range(6):
        lines.append(f"{i * 0.5:.1f},cruise,{1000 + i * 10},{(1.0 + i * 0.25):.2f}")
    gz_path = tel_dir / f"{safe_name(sid)}.csv.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines) + "\n")
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            store.complete(
                job["id"],
                lease_token=job["lease_token"],
                summary={
                    "scenario_id": job["scenario_id"],
                    "tier": 1,
                    "outcome": "full_success",
                    "max_g": 2.0,
                    "failure_reasons": [],
                    "tailstrike": False,
                },
                run_dir=str(run_dir),
            )
    status, tel, _, _ = _req(base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry")
    assert status == 200
    assert tel["columns"] == ["t_s", "phase", "alt_ft", "nz"]
    assert tel["total"] == 6 and tel["stride"] == 1 and len(tel["rows"]) == 6
    assert tel["rows"][0][0] == pytest.approx(0.0) and tel["rows"][0][1] == "cruise"
    assert tel["rows"][5][2] == pytest.approx(1050.0)
    assert tel["rows"][5][3] == pytest.approx(2.25)
    assert tel["scenario_id"] == sid and tel["job_id"] == jobs[0]["id"]
    assert tel["compressed"] is True
    # Telemetrisi olmayan iş → 404.
    status, _, _, _ = _req(base, "GET", f"/api/jobs/{jobs[1]['id']}/telemetry")
    assert status == 404


def test_evaluation_infra_failures_and_weighted(admin: dict[str, Any]) -> None:
    """``evaluation``: ``infra_failures`` sayımı + olasılık ağırlıklı ``weighted`` özeti."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "agirlikli", "axes": _TINY, "seed": 31},
    )
    bid = created["batch_id"]
    status, ev0, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200
    assert ev0["infra_failures"] == 0
    w0 = ev0["weighted"]
    assert w0["evaluated"] == 0 and w0["probability_mass"] == pytest.approx(0.0)
    assert w0["full_success_rate"] is None and w0["avg_max_g"] is None
    assert w0["unweighted_full_success_rate"] is None
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-eval", lease_s=60.0)
    assert len(jobs) == 4
    probs = {job["scenario_id"]: float(job["probability"]) for job in jobs}
    # Otomatik başlangıç fazı çizimi (onset_phases=None): satır olasılığı üretim modeli
    # olasılığıdır (eksen ağırlıkları × P(tür) × P(faz|tür)); fazların tamamı çarpıma
    # açılmadığından toplam ≤ 1'dir (2 none satırı 0.25 + 2 engine satırı P(faz) ile 0.075).
    assert sum(probs.values()) == pytest.approx(0.575, abs=1e-9)
    assert 0.0 < sum(probs.values()) <= 1.0 + 1e-9
    expected_full = 0.0
    expected_g_num = 0.0
    expected_g_den = 0.0
    infra_id: int | None = None
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            sid = job["scenario_id"]
            ftype = job["scenario"]["failure"]["type"]
            p = probs[sid]
            is_infra = False
            if ftype == "none":
                summary = {
                    "scenario_id": sid, "tier": 1, "outcome": "full_success",
                    "max_g": 2.0, "failure_reasons": [], "tailstrike": False,
                }
                assert store.complete(
                    job["id"], lease_token=job["lease_token"], summary=summary,
                    run_dir=str(admin["runs"] / safe_name(bid)),
                )
            elif infra_id is None:
                summary = {
                    "scenario_id": sid, "tier": 1, "outcome": "failure",
                    "max_g": 0.0, "failure_reasons": [], "tailstrike": False,
                }
                assert store.complete(
                    job["id"], lease_token=job["lease_token"], summary=summary,
                    infra_failure=True, run_dir=str(admin["runs"] / safe_name(bid)),
                )
                infra_id = job["id"]
                is_infra = True
            else:
                summary = {
                    "scenario_id": sid, "tier": 1, "outcome": "failure",
                    "max_g": 7.0, "failure_reasons": ["crash"], "tailstrike": False,
                }
                assert store.complete(
                    job["id"], lease_token=job["lease_token"], summary=summary,
                    run_dir=str(admin["runs"] / safe_name(bid)),
                )
            # W12.6: infra_failure satırları değerlendirme paydasına/weighted'a girmez.
            if is_infra:
                continue
            if summary["outcome"] == "full_success":
                expected_full += p
            if summary["max_g"] is not None:
                expected_g_num += p * float(summary["max_g"])
                expected_g_den += p
    assert infra_id is not None
    status, ev, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200
    # W12.6: infra_failure satırı done sayılır (counts.done=4) ama evaluated/outcomes
    # ve weighted paydasına girmez (evaluated=3; failure 2→1).
    assert ev["evaluated"] == 3 and ev["counts"]["done"] == 4
    assert ev["infra_failures"] == 1
    infra_rows = [r for r in ev["rows"] if r["infra_failure"]]
    assert len(infra_rows) == 1 and infra_rows[0]["id"] == infra_id
    assert infra_rows[0]["failure_reasons"] == []
    assert infra_rows[0]["max_g"] == pytest.approx(0.0)
    assert all(r["infra_failure"] is False for r in ev["rows"] if r["id"] != infra_id)
    assert ev["outcomes"] == {"full_success": 2, "partial_success": 0, "failure": 1}
    w = ev["weighted"]
    assert set(w) == {
        "evaluated", "probability_mass", "full_success_rate", "partial_success_rate",
        "failure_rate", "avg_max_g", "unweighted_full_success_rate",
    }
    assert w["evaluated"] == 3
    assert w["probability_mass"] == pytest.approx(0.5375)  # 0.575 - infra 0.0375
    assert w["probability_mass"] == pytest.approx(sum(probs.values()) - 0.0375)
    assert expected_full == pytest.approx(0.50)
    assert expected_g_num == pytest.approx(1.2625)
    assert expected_g_den == pytest.approx(0.5375)
    assert w["full_success_rate"] == pytest.approx(expected_full / w["probability_mass"])
    assert w["full_success_rate"] == pytest.approx(0.50 / 0.5375)
    assert w["failure_rate"] == pytest.approx(1.0 - w["full_success_rate"])
    assert w["failure_rate"] == pytest.approx(0.0375 / 0.5375)
    assert w["partial_success_rate"] == pytest.approx(0.0)
    assert w["avg_max_g"] == pytest.approx(expected_g_num / expected_g_den)
    assert w["avg_max_g"] == pytest.approx(1.2625 / 0.5375)
    assert w["unweighted_full_success_rate"] == pytest.approx(2.0 / 3.0)


def test_breakdown_endpoint(admin: dict[str, Any]) -> None:
    """``/api/batches/<id>/breakdown``: boyutlar, kova sınırları ve ``counts.total`` tutarlılığı."""
    base = admin["base"]
    axes = {
        "speeds_kt": [0.0, 10.0, 40.0],
        "directions_deg": [0.0, 90.0, 180.0],
        "mass_fractions": [1.0, 1.2],
        "cg_offsets_m": [0.0],
        "failure_types": ["none", "engine"],
        "severities": [1.0],
        "onset_phases": ["cruise"],
    }
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "kirilim", "mode": "factorial", "axes": axes, "seed": 4},
    )
    assert status == 200 and created["count"] == 36
    bid = created["batch_id"]
    dim_names = [
        "wind_speed_kt", "wind_direction_deg", "mass_kg", "failure_type",
        "failure_onset_phase",
    ]
    # Bekleyen parti: n tüm işler, evaluated 0, oranlar/avg_max_g/ağırlıklı None.
    status, bd0, _, _ = _req(base, "GET", f"/api/batches/{bid}/breakdown")
    assert status == 200 and bd0["batch_id"] == bid
    dims0 = bd0["dimensions"]
    assert [d["dimension"] for d in dims0] == dim_names
    for dim in dims0:
        assert sum(b["n"] for b in dim["buckets"]) == 36
        for bucket in dim["buckets"]:
            assert bucket["evaluated"] == 0
            assert bucket["full_success_rate"] is None
            assert bucket["avg_max_g"] is None
            assert bucket["weighted_full_success_rate"] is None
    speed0 = dims0[0]["buckets"]
    assert [b["key"] for b in speed0] == ["0–10", "10–20", "40+"]
    assert [b["n"] for b in speed0] == [12, 12, 12]
    # Tamamla: none → full_success (max_g 2.0), engine → failure (max_g 5.0).
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-bd", lease_s=60.0)
    assert len(jobs) == 36
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            ok = job["scenario"]["failure"]["type"] == "none"
            summary = {
                "scenario_id": job["scenario_id"],
                "tier": 1,
                "outcome": "full_success" if ok else "failure",
                "max_g": 2.0 if ok else 5.0,
                "failure_reasons": [] if ok else ["crash"],
                "tailstrike": False,
            }
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=summary,
                run_dir=str(admin["runs"] / safe_name(bid)),
            )
    status, ev, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200 and ev["counts"]["total"] == 36
    total = ev["counts"]["total"]
    status, bd, _, _ = _req(base, "GET", f"/api/batches/{bid}/breakdown")
    assert status == 200 and bd["batch_id"] == bid
    dims = bd["dimensions"]
    assert [d["dimension"] for d in dims] == dim_names
    for dim in dims:
        assert sum(b["n"] for b in dim["buckets"]) == total
        assert sum(b["evaluated"] for b in dim["buckets"]) == total
        assert sum(
            b["full_success"] + b["partial_success"] + b["failure"] for b in dim["buckets"]
        ) == total
    speed = dims[0]["buckets"]
    assert [b["key"] for b in speed] == ["0–10", "10–20", "40+"]
    assert [b["n"] for b in speed] == [12, 12, 12]
    assert all(b["full_success_rate"] == pytest.approx(0.5) for b in speed)
    assert all(b["weighted_full_success_rate"] is not None for b in speed)
    assert all(b["probability_sum"] > 0 for b in speed)
    direction = dims[1]["buckets"]
    assert [b["key"] for b in direction] == [
        "baş (0–45 veya 315–360)",
        "yan (45–135 veya 225–315)",
        "kuyruk (135–225)",
    ]
    assert [b["n"] for b in direction] == [12, 12, 12]
    mass = dims[2]["buckets"]
    assert [b["key"] for b in mass] == ["≤ MTOW", "> MTOW (aşırı yük)"]
    assert [b["n"] for b in mass] == [18, 18]
    assert mass[0]["full_success_rate"] == pytest.approx(0.5)
    ftype = {b["key"]: b for b in dims[3]["buckets"]}
    assert set(ftype) == {"none", "engine"}
    assert ftype["none"]["n"] == 18
    assert ftype["none"]["full_success_rate"] == pytest.approx(1.0)
    assert ftype["none"]["weighted_full_success_rate"] == pytest.approx(1.0)
    assert ftype["engine"]["n"] == 18 and ftype["engine"]["failure"] == 18
    assert ftype["engine"]["avg_max_g"] == pytest.approx(5.0)
    assert ftype["engine"]["weighted_full_success_rate"] == pytest.approx(0.0)
    phase = {b["key"]: b for b in dims[4]["buckets"]}
    assert set(phase) == {"cruise"} and phase["cruise"]["n"] == 36
    # Bilinmeyen parti → 404.
    status, err, _, _ = _req(base, "GET", "/api/batches/yok_boyle/breakdown")
    assert status == 404 and "bulunamadı" in err["error"]


def test_compare_endpoint(admin: dict[str, Any]) -> None:
    """``/api/compare?a=&b=``: delta hesabı, None yayılımı, eksik parametre 400 / 404."""
    base = admin["base"]
    status, a_created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "A parti", "axes": _TINY, "seed": 41, "reuse": False},
    )
    bid_a = a_created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        jobs_a = store.claim(limit=100, worker_id="w-a", lease_s=60.0)
    assert len(jobs_a) == 4 and all(job["batch_id"] == bid_a for job in jobs_a)
    with QueueStore(admin["queue"]) as store:
        for job in jobs_a:
            ok = job["scenario"]["failure"]["type"] == "none"
            assert store.complete(
                job["id"],
                lease_token=job["lease_token"],
                summary={
                    "scenario_id": job["scenario_id"],
                    "tier": 1,
                    "outcome": "full_success" if ok else "failure",
                    "max_g": 2.5 if ok else 7.0,
                    "failure_reasons": [] if ok else ["crash"],
                    "tailstrike": False,
                },
                run_dir=str(admin["runs"] / safe_name(bid_a)),
            )
    status, b_created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "B parti", "axes": _TINY, "seed": 42, "reuse": False},
    )
    bid_b = b_created["batch_id"]
    # B henüz değerlendirilmedi → oran deltaları None (None yayılımı).
    status, cmp0, _, _ = _req(base, "GET", f"/api/compare?a={bid_a}&b={bid_b}")
    assert status == 200
    assert set(cmp0) == {"a", "b", "deltas"}
    assert cmp0["a"]["batch_id"] == bid_a and cmp0["a"]["label"] == "A parti"
    assert cmp0["b"]["batch_id"] == bid_b and cmp0["b"]["label"] == "B parti"
    assert cmp0["a"]["evaluated"] == 4 and cmp0["b"]["evaluated"] == 0
    assert cmp0["a"]["full_success_rate"] == pytest.approx(0.5)
    assert cmp0["b"]["full_success_rate"] is None
    assert cmp0["deltas"]["evaluated"] == -4
    assert cmp0["deltas"]["full_success_rate"] is None
    # B: tümü full_success (max_g 2.0).
    with QueueStore(admin["queue"]) as store:
        jobs_b = store.claim(limit=100, worker_id="w-b", lease_s=60.0)
    assert len(jobs_b) == 4 and all(job["batch_id"] == bid_b for job in jobs_b)
    with QueueStore(admin["queue"]) as store:
        for job in jobs_b:
            assert store.complete(
                job["id"],
                lease_token=job["lease_token"],
                summary={
                    "scenario_id": job["scenario_id"],
                    "tier": 1,
                    "outcome": "full_success",
                    "max_g": 2.0,
                    "failure_reasons": [],
                    "tailstrike": False,
                },
                run_dir=str(admin["runs"] / safe_name(bid_b)),
            )
    status, cmp1, _, _ = _req(base, "GET", f"/api/compare?a={bid_a}&b={bid_b}")
    assert status == 200
    assert set(cmp1["a"]) == {
        "batch_id", "label", "evaluated", "full_success_rate", "partial_success_rate",
        "crash_rate", "max_g_p99", "avg_max_g",
    }
    assert cmp1["a"]["partial_success_rate"] == pytest.approx(0.0)
    assert cmp1["a"]["crash_rate"] == pytest.approx(0.5)
    assert cmp1["a"]["max_g_p99"] == pytest.approx(7.0)
    assert cmp1["a"]["avg_max_g"] == pytest.approx(4.75)
    assert cmp1["b"]["full_success_rate"] == pytest.approx(1.0)
    assert cmp1["b"]["partial_success_rate"] == pytest.approx(0.0)
    assert cmp1["b"]["crash_rate"] == pytest.approx(0.0)
    assert cmp1["b"]["max_g_p99"] == pytest.approx(2.0)
    assert cmp1["b"]["avg_max_g"] == pytest.approx(2.0)
    deltas = cmp1["deltas"]
    assert set(deltas) == {
        "evaluated", "full_success_rate", "partial_success_rate", "crash_rate",
        "max_g_p99", "avg_max_g",
    }
    assert deltas["evaluated"] == 0
    assert deltas["full_success_rate"] == pytest.approx(0.5)
    assert deltas["partial_success_rate"] == pytest.approx(0.0)
    assert deltas["crash_rate"] == pytest.approx(-0.5)
    assert deltas["max_g_p99"] == pytest.approx(-5.0)
    assert deltas["avg_max_g"] == pytest.approx(-2.75)
    # Eksik parametre → 400 (Türkçe hata).
    for query in ("", f"?a={bid_a}", f"?b={bid_b}", "?a=&b="):
        status, err, _, _ = _req(base, "GET", "/api/compare" + query)
        assert status == 400 and err["error"] == "a ve b parti kimlikleri gerekli"
    # Bilinmeyen parti → 404.
    status, err, _, _ = _req(base, "GET", f"/api/compare?a={bid_a}&b=yok_boyle")
    assert status == 404
    status, err, _, _ = _req(base, "GET", f"/api/compare?a=yok_boyle&b={bid_b}")
    assert status == 404


# ------------------------------------------- W6.2: sayfalama, parti işleri, denetim kaydı


def _complete_jobs_sequentially(
    admin: dict[str, Any], count: int, *, failure_last: bool = True
) -> list[int]:
    """Sıradaki ``count`` bekleyen işi tek tek sahiplenip tamamlar (sonuncusu failure)."""
    ids: list[int] = []
    for index in range(count):
        with QueueStore(admin["queue"]) as store:
            claimed = store.claim(limit=1, worker_id="w-seq", lease_s=60.0)
        assert len(claimed) == 1
        job = claimed[0]
        fail = failure_last and index == count - 1
        summary = {
            "scenario_id": job["scenario_id"],
            "tier": 1,
            "outcome": "failure" if fail else "full_success",
            "max_g": 7.0 if fail else 2.5,
            "failure_reasons": ["crash"] if fail else [],
            "tailstrike": False,
        }
        with QueueStore(admin["queue"]) as store:
            assert store.complete(
                job["id"],
                lease_token=job["lease_token"],
                summary=summary,
                run_dir=str(admin["runs"] / safe_name(job["batch_id"])),
            )
        ids.append(int(job["id"]))
    return ids


def test_evaluation_rows_pagination(admin: dict[str, Any]) -> None:
    """``evaluation``: ``rows`` sayfalanır; agregatlar tüm işler üzerinden aynı kalır."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "sayfalama", "axes": _FIVE, "seed": 3},
    )
    assert status == 200 and created["count"] == 5
    bid = created["batch_id"]
    _complete_jobs_with_fake_results(admin, bid)
    status, full, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation")
    assert status == 200
    assert full["rows_total"] == 5 and full["counts"]["total"] == 5
    assert full["rows_offset"] == 0 and full["rows_limit"] == 500
    assert full["rows_truncated"] is False
    all_ids = [r["id"] for r in full["rows"]]
    assert len(all_ids) == 5 and all_ids == sorted(all_ids)
    # 2 satırlık pencere: offset 1 → id 2 ve 3; kalan var → rows_truncated True.
    status, page, _, _ = _req(
        base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=2&rows_offset=1"
    )
    assert status == 200
    assert [r["id"] for r in page["rows"]] == [all_ids[1], all_ids[2]]
    assert page["rows_total"] == 5 and page["rows_offset"] == 1 and page["rows_limit"] == 2
    assert page["rows_truncated"] is True
    # Son sayfa: offset 4, limit 2 → 1 satır, kırpılma yok.
    status, last, _, _ = _req(
        base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=2&rows_offset=4"
    )
    assert status == 200
    assert [r["id"] for r in last["rows"]] == [all_ids[4]]
    assert last["rows_truncated"] is False and last["rows_offset"] == 4
    # Offset toplamın ötesinde → boş sayfa, truncated False.
    status, beyond, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_offset=10")
    assert status == 200 and beyond["rows"] == []
    assert beyond["rows_total"] == 5 and beyond["rows_truncated"] is False
    # Agregatlar sayfadan bağımsız: tüm yanıtlarda aynı.
    aggregate_keys = (
        "metrics", "weighted", "outcomes", "infra_failures", "top_failure_reasons",
        "max_g", "counts", "evaluated", "ready",
    )
    for other in (page, last, beyond):
        for key in aggregate_keys:
            assert other[key] == full[key], key
    assert full["evaluated"] == 5
    # Sınır dışı parametreler → 400 (Türkçe hata).
    status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=0")
    assert status == 400 and "rows_limit" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=5001")
    assert status == 400 and "rows_limit" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_offset=-1")
    assert status == 400 and "rows_offset" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=abc")
    assert status == 400
    # Bilinmeyen parti → 404.
    status, _, _, _ = _req(base, "GET", "/api/batches/yok_boyle/evaluation?rows_limit=2")
    assert status == 404


def test_batch_jobs_endpoint_filters_paging_and_order(admin: dict[str, Any]) -> None:
    """``/api/batches/<id>/jobs``: filtre, arama, sayfalama, sıralama, 400/404."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "parti-isleri", "axes": _SIX, "seed": 6},
    )
    assert status == 200 and created["count"] == 6
    bid = created["batch_id"]
    done_ids = _complete_jobs_sequentially(admin, 3, failure_last=True)
    # Kalan bekleyenlerden biri iptal edilir: 3 done, 2 pending, 1 canceled.
    status, pending_page, _, _ = _req(
        base, "GET", f"/api/batches/{bid}/jobs?status=pending&order=asc"
    )
    assert status == 200 and pending_page["total"] == 3
    cancel_id = pending_page["jobs"][0]["id"]
    status, _, _, _ = _req(base, "POST", f"/api/jobs/{cancel_id}/cancel", {})
    assert status == 200
    # Varsayılan yanıt: tüm anahtarlar, asc sıra, limit 200, offset 0.
    status, all_res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs")
    assert status == 200
    assert set(all_res) == {"batch_id", "jobs", "total", "limit", "offset", "order"}
    assert all_res["batch_id"] == bid and all_res["total"] == 6
    assert all_res["limit"] == 200 and all_res["offset"] == 0 and all_res["order"] == "asc"
    all_ids = [j["id"] for j in all_res["jobs"]]
    assert len(all_ids) == 6 and all_ids == sorted(all_ids)
    assert done_ids == sorted(done_ids)
    # status=done → 3; outcome=failure → 1; canceled → 1.
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?status=done")
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 3
    assert all(j["status"] == "done" for j in res["jobs"])
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?outcome=failure")
    assert status == 200 and res["total"] == 1 and len(res["jobs"]) == 1
    assert res["jobs"][0]["id"] == done_ids[-1] and res["jobs"][0]["outcome"] == "failure"
    status, cnt, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?status=canceled")
    assert status == 200 and cnt["total"] == 1 and cnt["jobs"][0]["id"] == cancel_id
    # search=engine → etikette engine geçen 3 iş.
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?search=engine")
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 3
    assert all("engine" in j["label"] for j in res["jobs"])
    # Sayfalama: limit 2, offset 2 → total TÜM filtre toplamı (6), 2 iş.
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?limit=2&offset=2")
    assert status == 200 and res["total"] == 6 and len(res["jobs"]) == 2
    assert res["limit"] == 2 and res["offset"] == 2
    assert [j["id"] for j in res["jobs"]] == all_ids[2:4]
    # Filtre + sayfalama: status=done&limit=1&offset=1 → total 3, 1 iş.
    status, res, _, _ = _req(
        base, "GET", f"/api/batches/{bid}/jobs?status=done&limit=1&offset=1"
    )
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 1
    # order=desc → id'ler azalan.
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?order=desc")
    assert status == 200 and res["order"] == "desc"
    assert [j["id"] for j in res["jobs"]] == sorted(all_ids, reverse=True)
    # Geçersiz parametreler → 400.
    for query in (
        "order=yanlis", "status=kaos", "outcome=kaos", "limit=0", "limit=2001",
        "offset=-1", "limit=abc",
    ):
        status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?{query}")
        assert status == 400, query
        assert err["error"]
    # Bilinmeyen parti → 404.
    status, err, _, _ = _req(base, "GET", "/api/batches/yok_boyle/jobs")
    assert status == 404 and "bulunamadı" in err["error"]


def test_api_jobs_total_with_filters(admin: dict[str, Any]) -> None:
    """``/api/jobs`` yanıtına eklenen ``total`` filtreye uyan tam sayıdır (limit'ten bağımsız)."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "toplam", "axes": _SIX, "seed": 7},
    )
    assert status == 200 and created["count"] == 6
    bid = created["batch_id"]
    done_ids = _complete_jobs_sequentially(admin, 3, failure_last=True)
    # Kalan 3 bekleyenden biri iptal → 3 done, 2 pending, 1 canceled.
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending")
    assert status == 200
    pending_ids = [j["id"] for j in jr["jobs"]]
    status, _, _, _ = _req(base, "POST", f"/api/jobs/{pending_ids[0]}/cancel", {})
    assert status == 200
    # Filtresiz: total 6; limit 1 iken jobs 1 ama total yine 6.
    status, res, _, _ = _req(base, "GET", "/api/jobs")
    assert status == 200 and res["total"] == 6 and len(res["jobs"]) == 6 and res["count"] == 6
    status, res, _, _ = _req(base, "GET", "/api/jobs?limit=1")
    assert status == 200 and res["total"] == 6 and len(res["jobs"]) == 1 and res["count"] == 1
    # status=done → total 3; outcome=failure → total 1; search=engine → total 3.
    status, res, _, _ = _req(base, "GET", "/api/jobs?status=done")
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 3
    status, res, _, _ = _req(base, "GET", "/api/jobs?status=done&limit=1")
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 1
    assert res["jobs"][0]["id"] in done_ids
    status, res, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&outcome=failure")
    assert status == 200 and res["total"] == 1 and len(res["jobs"]) == 1
    status, res, _, _ = _req(base, "GET", "/api/jobs?search=engine")
    assert status == 200 and res["total"] == 3 and len(res["jobs"]) == 3
    # Sayfalama toplamı değiştirmez; mevcut alanlar korunur.
    status, res, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&limit=2&offset=2")
    assert status == 200 and res["total"] == 6 and len(res["jobs"]) == 2
    assert {"jobs", "total", "limit", "offset", "count"} <= set(res)
    assert res["limit"] == 2 and res["offset"] == 2


def test_request_actor_header_normalization() -> None:
    """``_request_actor``: büyük/küçük harf duyarsız, kırpar, 60 karaktere kısar, boşsa admin."""
    from admin.server import _request_actor

    assert _request_actor(None) == "admin"
    assert _request_actor({}) == "admin"
    assert _request_actor({"X-Admin-Actor": ""}) == "admin"
    assert _request_actor({"X-Admin-Actor": "   "}) == "admin"
    assert _request_actor({"x-admin-actor": "  ayse  "}) == "ayse"
    assert _request_actor({"X-ADMIN-ACTOR": "Ali Veli"}) == "Ali Veli"
    assert _request_actor({"X-Admin-Actor": "  " + "z" * 90 + "  "}) == "z" * 60
    assert _request_actor({"X-Admin-Token": "gizli"}) == "admin"


def test_audit_generate_actor_header(admin: dict[str, Any]) -> None:
    """``batch.generate`` denetimi: ``X-Admin-Actor`` kırpılır/kısaltılır; yoksa ``admin``."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "denetim partisi", "axes": _TINY, "seed": 4},
        extra_headers={"X-Admin-Actor": "  deneme-ajani  "},
    )
    assert status == 200
    bid = created["batch_id"]
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=5")
    assert status == 200
    assert set(audit) == {"entries"}
    entry = audit["entries"][0]
    assert set(entry) == {"id", "at", "actor", "action", "target", "detail"}
    assert entry["action"] == "batch.generate" and entry["actor"] == "deneme-ajani"
    assert entry["target"] == bid
    assert entry["detail"] == "denetim partisi · 4 senaryo · kuyruğa eklendi · reuse 0"
    assert isinstance(entry["at"], (int, float)) and entry["at"] > 0
    # Başlık yok → actor "admin"; enqueue=false → "kuyruğa eklenmedi".
    status, created2, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "basliksiz", "axes": _TINY, "seed": 5, "enqueue": False},
    )
    assert status == 200
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=1")
    e2 = audit["entries"][0]
    assert e2["actor"] == "admin" and e2["target"] == created2["batch_id"]
    assert e2["detail"] == "basliksiz · 4 senaryo · kuyruğa eklenmedi · reuse 0"
    # Büyük/küçük harf duyarsız başlık adı; 60 karaktere kırpılır.
    status, created3, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "uzun", "axes": _TINY, "seed": 6},
        extra_headers={"x-admin-actor": "  " + "a" * 80 + "  "},
    )
    assert status == 200 and created3["batch_id"]
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=1")
    assert audit["entries"][0]["actor"] == "a" * 60
    # Boş/yalnız boşluk başlık → "admin".
    status, created4, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "bos", "axes": _TINY, "seed": 7},
        extra_headers={"X-Admin-Actor": "   "},
    )
    assert status == 200 and created4["batch_id"]
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=1")
    assert audit["entries"][0]["actor"] == "admin"
    # Yeni kayıtlar en yeni önce: id'ler azalan.
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=50")
    ids = [e["id"] for e in audit["entries"]]
    assert len(ids) == 4 and ids == sorted(ids, reverse=True)
    # /api/state son 10 kaydı (burada 4) en yeni önce içerir.
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200
    assert [e["id"] for e in state["audit"]] == ids
    assert state["audit"][0]["actor"] == "admin"


def test_audit_import_job_and_queue_actions(admin: dict[str, Any]) -> None:
    """import, job.cancel (pending), job.retry ve queue.retry-failed denetim kayıtları."""
    from scenarios.batch import rows_to_csv

    base = admin["base"]
    headers = {"X-Admin-Actor": "is-ajani"}
    csv_text = rows_to_csv(generate_batch(_TINY, seed=5))
    status, imported, _, _ = _req(
        base, "POST", "/api/batches/import",
        {"label": "csv-audit", "csv": csv_text, "seed": 5}, extra_headers=headers,
    )
    assert status == 200 and imported["count"] == 4
    bid = imported["batch_id"]
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending&limit=10")
    assert status == 200 and len(jr["jobs"]) == 4
    job_id = min(j["id"] for j in jr["jobs"])
    target = f"iş #{job_id}"
    status, res, _, _ = _req(
        base, "POST", f"/api/jobs/{job_id}/cancel", {}, extra_headers=headers
    )
    assert status == 200 and res["status"] == "canceled"
    status, res, _, _ = _req(
        base, "POST", f"/api/jobs/{job_id}/retry", {}, extra_headers=headers
    )
    assert status == 200 and res["status"] == "pending"
    status, res, _, _ = _req(
        base, "POST", f"/api/jobs/{job_id}/cancel", {}, extra_headers=headers
    )
    assert status == 200 and res["status"] == "canceled"
    status, res, _, _ = _req(
        base, "POST", "/api/queue/retry-failed", {}, extra_headers=headers
    )
    assert status == 200 and res["retried"] == 1
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=50")
    assert status == 200
    entries = audit["entries"]
    assert [e["action"] for e in entries] == [
        "queue.retry-failed", "job.cancel", "job.retry", "job.cancel", "batch.import",
    ]
    assert all(e["actor"] == "is-ajani" for e in entries)
    assert [e["id"] for e in entries] == sorted((e["id"] for e in entries), reverse=True)
    qretry, jc2, jretry, jc1, imp = entries
    assert imp["target"] == bid and imp["detail"] == (
        "csv-audit · 4 geçerli / 0 hatalı · reuse 0"
    )
    assert jc1["target"] == target and jc1["detail"] == "canceled"
    assert jretry["target"] == target and jretry["detail"] == "pending"
    assert jc2["target"] == target and jc2["detail"] == "canceled"
    assert qretry["target"] == "-" and qretry["detail"] == "1 iş"


def test_audit_batch_actions_and_running_job_cancel(admin: dict[str, Any]) -> None:
    """batch.cancel, batch.retry-failed, batch.delete ve running job.cancel (cancel_requested)."""
    base = admin["base"]
    headers = {"X-Admin-Actor": "parti-ajani"}
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "parti-a", "axes": _TINY, "seed": 8}, extra_headers=headers,
    )
    assert status == 200
    bid = created["batch_id"]
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/cancel", {}, extra_headers=headers
    )
    assert status == 200 and res["canceled"] == 4
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {}, extra_headers=headers
    )
    assert status == 200 and res["retried"] == 4
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/delete", {}, extra_headers=headers
    )
    assert status == 200 and res["deleted"] == 4
    # Yeni parti: bir işi sahiplen (running) ve kooperatif iptal iste.
    status, created2, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "parti-b", "axes": _TINY, "seed": 9}, extra_headers=headers,
    )
    assert status == 200
    bid2 = created2["batch_id"]
    with QueueStore(admin["queue"]) as store:
        claimed = store.claim(limit=1, worker_id="w-audit", lease_s=60.0)
    assert len(claimed) == 1 and claimed[0]["batch_id"] == bid2
    running_id = claimed[0]["id"]
    status, res, _, _ = _req(
        base, "POST", f"/api/jobs/{running_id}/cancel", {}, extra_headers=headers
    )
    assert status == 200 and res["status"] == "cancel_requested"
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=50")
    assert status == 200
    entries = audit["entries"]
    assert [e["action"] for e in entries] == [
        "job.cancel", "batch.generate", "batch.delete", "batch.retry-failed",
        "batch.cancel", "batch.generate",
    ]
    assert all(e["actor"] == "parti-ajani" for e in entries)
    jc, gen_b, bdel, bretry, bcancel, gen_a = entries
    assert gen_a["target"] == bid and gen_a["detail"] == (
        "parti-a · 4 senaryo · kuyruğa eklendi · reuse 0"
    )
    assert bcancel["target"] == bid and bcancel["detail"] == "4 iş"
    assert bretry["target"] == bid and bretry["detail"] == "4 iş"
    assert bdel["target"] == bid and bdel["detail"] == "4 iş"
    assert gen_b["target"] == bid2 and gen_b["detail"] == (
        "parti-b · 4 senaryo · kuyruğa eklendi · reuse 0"
    )
    assert jc["target"] == f"iş #{running_id}" and jc["detail"] == "cancel_requested"


def test_audit_state_and_limits(admin: dict[str, Any]) -> None:
    """``/api/state.audit`` son 10 kayıt (en yeni önce); ``/api/audit`` limit sınırları 400."""
    base = admin["base"]
    with QueueStore(admin["queue"]) as store:
        for i in range(1, 13):
            store.add_audit(
                "tohum", "test.seed", target=str(i), detail=f"kayıt {i}", now=1000.0 + i
            )
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200
    state_audit = state["audit"]
    assert len(state_audit) == 10
    assert [e["target"] for e in state_audit] == [str(i) for i in range(12, 2, -1)]
    assert [e["id"] for e in state_audit] == sorted(
        (e["id"] for e in state_audit), reverse=True
    )
    assert all(
        set(e) == {"id", "at", "actor", "action", "target", "detail"}
        and e["actor"] == "tohum" and e["action"] == "test.seed"
        for e in state_audit
    )
    # Varsayılan 50 → tüm 12 kayıt; limit=2 → en yeni 2.
    status, audit, _, _ = _req(base, "GET", "/api/audit")
    assert status == 200 and len(audit["entries"]) == 12
    assert audit["entries"][0]["target"] == "12"
    status, audit2, _, _ = _req(base, "GET", "/api/audit?limit=2")
    assert status == 200 and len(audit2["entries"]) == 2
    assert [e["target"] for e in audit2["entries"]] == ["12", "11"]
    status, audit500, _, _ = _req(base, "GET", "/api/audit?limit=500")
    assert status == 200 and len(audit500["entries"]) == 12
    # Sınır dışı limit → 400.
    for bad in ("0", "501", "-1", "abc"):
        status, err, _, _ = _req(base, "GET", f"/api/audit?limit={bad}")
        assert status == 400 and err["error"], bad


def test_audit_persists_across_app_restart(admin: dict[str, Any]) -> None:
    """Aynı kuyruk dosyasıyla yeni ``AdminApp`` → denetim kayıtları yerinde durur."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "kalici", "axes": _TINY, "seed": 10},
        extra_headers={"X-Admin-Actor": "kalici-ajan"},
    )
    assert status == 200
    bid = created["batch_id"]
    status, before, _, _ = _req(base, "GET", "/api/audit?limit=10")
    assert status == 200 and len(before["entries"]) == 1
    reopened = AdminApp(admin["queue"])
    status, raw, _, _ = reopened.handle("GET", "/api/audit?limit=10")
    assert status == 200
    after = json.loads(raw.decode("utf-8"))["entries"]
    assert after == before["entries"]
    assert after[0]["actor"] == "kalici-ajan" and after[0]["target"] == bid
    status, raw_state, _, _ = reopened.handle("GET", "/api/state")
    assert status == 200
    state = json.loads(raw_state.decode("utf-8"))
    assert state["audit"] == before["entries"]


def test_new_endpoints_require_token(tmp_path: Path) -> None:
    """Token'lı uygulamada yeni uçlar tokensız 401, token ile çalışır."""
    queue_path = tmp_path / "q.sqlite3"
    app = AdminApp(queue_path, token="tok-w62")
    server, thread, base = _serve(app)
    try:
        status, _, _, _ = _req(base, "GET", "/api/audit")
        assert status == 401
        status, _, _, _ = _req(base, "GET", "/api/batches/olmayan/jobs")
        assert status == 401
        status, audit, _, _ = _req(base, "GET", "/api/audit", token="tok-w62")
        assert status == 200 and audit == {"entries": []}
        status, created, _, _ = _req(
            base, "POST", "/api/batches/generate",
            {"label": "tokenli", "axes": _TINY, "seed": 2}, token="tok-w62",
        )
        assert status == 200
        bid = created["batch_id"]
        status, jobs, _, _ = _req(
            base, "GET", f"/api/batches/{bid}/jobs?limit=2", token="tok-w62"
        )
        assert status == 200 and jobs["total"] == 4 and len(jobs["jobs"]) == 2
        status, ev, _, _ = _req(
            base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=1", token="tok-w62"
        )
        assert status == 200 and len(ev["rows"]) == 1 and ev["rows_total"] == 4
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ================================================================== W7 (A2) uçları


def _ok_summary(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario_id": job["scenario_id"],
        "tier": 1,
        "outcome": "full_success",
        "max_g": 2.0,
        "failure_reasons": [],
        "tailstrike": False,
    }


def test_telemetry_csv_download_plain_gzip_and_errors(admin: dict[str, Any]) -> None:
    """``?format=csv``: ham CSV + başlıklar; ``.csv.gz`` açılmış döner; 404/400 JSON."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate", {"label": "tel-csv", "axes": _TINY, "seed": 44}
    )
    bid = created["batch_id"]
    ids = _complete_jobs_with_fake_results(admin, bid)
    job_id = next(iter(ids.values()))
    sid = next(key for key, value in ids.items() if value == job_id)

    status, _, raw, headers = _req(base, "GET", f"/api/jobs/{job_id}/telemetry?format=csv")
    assert status == 200
    assert headers["content-type"].startswith("text/csv")
    assert headers["content-disposition"] == (
        f'attachment; filename="telemetri_{safe_name(sid)}.csv"'
    )
    assert headers["x-row-count"] == "12"
    text = raw.decode("utf-8")
    assert text.splitlines()[0] == "t_s,phase,alt_ft,nz" and len(text.splitlines()) == 13
    assert "content-encoding" not in headers
    # format=json / boş format JSON davranışını korur.
    status, tel, _, _ = _req(base, "GET", f"/api/jobs/{job_id}/telemetry?format=json")
    assert status == 200 and tel["total"] == 12 and tel["compressed"] is False
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job_id}/telemetry?format=xml")
    assert status == 400 and "format" in err["error"]

    # .csv.gz varsa açılmış CSV döner (Content-Encoding yok, gzip yok).
    tel_dir = admin["runs"] / safe_name(bid) / "telemetry"
    (tel_dir / f"{safe_name(sid)}.csv").unlink()
    lines = "t_s,alt_ft\n0.0,100\n0.5,110\n"
    with gzip.open(tel_dir / f"{safe_name(sid)}.csv.gz", "wt", encoding="utf-8", newline="") as h:
        h.write(lines)
    status, _, raw, headers = _req(base, "GET", f"/api/jobs/{job_id}/telemetry?format=csv")
    assert status == 200 and raw.decode("utf-8") == lines
    assert headers["x-row-count"] == "2" and "content-encoding" not in headers

    # Dosya yoksa / iş yoksa 404 JSON.
    (tel_dir / f"{safe_name(sid)}.csv.gz").unlink()
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job_id}/telemetry?format=csv")
    assert status == 404 and "telemetri dosyası yok" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job_id}/telemetry")
    assert status == 404
    status, err, _, _ = _req(base, "GET", "/api/jobs/999999/telemetry?format=csv")
    assert status == 404 and "iş bulunamadı" in err["error"]


def test_telemetry_corrupt_gzip_utf8_and_size_limit_json(
    admin: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """H23: bozuk gzip/kesik akış/UTF-8 dışı → Türkçe 422 JSON; bayt sınırı → 413."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate", {"label": "bozuk-tel", "axes": _TINY, "seed": 45}
    )
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-bad", lease_s=60.0)
    run_dir = admin["runs"] / safe_name(bid)
    tel_dir = run_dir / "telemetry"
    tel_dir.mkdir(parents=True, exist_ok=True)
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=_ok_summary(job),
                run_dir=str(run_dir),
            )
    job0, job1, job2 = jobs[0], jobs[1], jobs[2]
    # Bozuk gzip içeriği.
    bad_gz = tel_dir / f"{safe_name(job0['scenario_id'])}.csv.gz"
    bad_gz.write_bytes(b"bu bir gzip dosyasi degil")
    for query in ("", "?format=csv"):
        status, err, _, _ = _req(base, "GET", f"/api/jobs/{job0['id']}/telemetry{query}")
        assert status == 422, query
        assert "bozuk" in err["error"] or "okunamadı" in err["error"]
    # UTF-8 dışı baytlar.
    (tel_dir / f"{safe_name(job1['scenario_id'])}.csv").write_bytes(b"t_s,alt_ft\n0.0,\xff\xfe\n")
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job1['id']}/telemetry")
    assert status == 422 and "UTF-8" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job1['id']}/telemetry?format=csv")
    assert status == 422 and "UTF-8" in err["error"]
    # Geçerli başlık, kesik gzip akışı.
    (tel_dir / f"{safe_name(job2['scenario_id'])}.csv.gz").write_bytes(
        gzip.compress(b"t_s,alt_ft\n0.0,100\n0.1,101\n" * 50)[:24]
    )
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job2['id']}/telemetry")
    assert status == 422 and err["error"]
    # Bayt sınırı aşımı → 413 JSON.
    bad_gz.unlink()
    (tel_dir / f"{safe_name(job0['scenario_id'])}.csv").write_text(
        "t_s,alt_ft\n" + "0.0,100\n" * 20, encoding="utf-8"
    )
    monkeypatch.setattr(server_module, "MAX_TELEMETRY_BYTES", 10)
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job0['id']}/telemetry")
    assert status == 413 and "sınırını aşıyor" in err["error"]
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{job0['id']}/telemetry?format=csv")
    assert status == 413
    # Sunucu ayakta.
    status, health, _, _ = _req(base, "GET", "/api/health")
    assert status == 200 and health["ok"] is True


def test_telemetry_run_dir_outside_runs_root_rejected(admin: dict[str, Any]) -> None:
    """H39: DB'deki ``run_dir`` runs_root dışındaysa telemetri okunmaz (404, sızıntı yok)."""
    base = admin["base"]
    runs_root = admin["runs"]
    outside_dir = runs_root.parent / "disarida"
    (outside_dir / "telemetry").mkdir(parents=True, exist_ok=True)
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate", {"label": "run-disi", "axes": _TINY, "seed": 51}
    )
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-out", lease_s=60.0)
    for job in jobs:
        (outside_dir / "telemetry" / f"{safe_name(job['scenario_id'])}.csv").write_text(
            "t_s,alt_ft\n0.0,100\n0.5,101\n", encoding="utf-8"
        )
    with QueueStore(admin["queue"]) as store:
        for job in jobs:
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=_ok_summary(job),
                run_dir=str(outside_dir),
            )
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry")
    assert status == 404 and "telemetri" in err["error"]
    status, err, raw, _ = _req(base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry?format=csv")
    assert status == 404 and b"0.5,101" not in raw
    # runs_root yapılandırılmamışsa run_dir hiç kullanılmaz → 404.
    no_runs = AdminApp(admin["queue"])
    status, raw, _, _ = no_runs.handle("GET", f"/api/jobs/{jobs[0]['id']}/telemetry")
    assert status == 404
    # Aynı iş için runs_root altında gerçek dosya varsa yine o okunur (mevcut davranış).
    valid_dir = runs_root / safe_name(bid) / "telemetry"
    valid_dir.mkdir(parents=True, exist_ok=True)
    (valid_dir / f"{safe_name(jobs[0]['scenario_id'])}.csv").write_text(
        "t_s,alt_ft\n0.0,200\n", encoding="utf-8"
    )
    status, tel, _, _ = _req(base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry")
    assert status == 200 and tel["total"] == 1
    # DB'deki run_dir dışarıda olsa da yalnız runs_root altındaki dosya döner.
    assert tel["rows"][0][1] == pytest.approx(200.0)


def test_batch_notes_update_and_audit(admin: dict[str, Any]) -> None:
    """``POST /api/batches/<id>/notes``: günceller, boş not temizler, audit ``batch.notes``."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "notlu", "axes": _TINY, "seed": 61, "notes": "ilk not"},
    )
    bid = created["batch_id"]
    new_notes = "yeni not: rüzgâr 30 kt"
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/notes", {"notes": new_notes},
        extra_headers={"X-Admin-Actor": "not-ajani"},
    )
    assert status == 200 and res == {"ok": True, "batch_id": bid, "notes": new_notes}
    status, state, _, _ = _req(base, "GET", "/api/state")
    batch = next(item for item in state["batches"] if item["batch_id"] == bid)
    assert batch["notes"] == new_notes
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=batch.notes")
    assert status == 200 and len(audit["entries"]) == 1
    entry = audit["entries"][0]
    assert entry["actor"] == "not-ajani" and entry["target"] == bid
    assert entry["detail"] == f"{len(new_notes)} karakter"

    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/notes", {"notes": ""})
    assert status == 200 and res["notes"] == ""
    for payload, expected in (
        ({}, "notes"),
        ({"notes": 5}, "metin"),
        ({"notes": "x" * 2001}, "2000"),
    ):
        status, err, _, _ = _req(base, "POST", f"/api/batches/{bid}/notes", payload)
        assert status == 400 and expected in err["error"], payload
    status, err, _, _ = _req(base, "POST", "/api/batches/yok_boyle/notes", {"notes": "x"})
    assert status == 404 and "bulunamadı" in err["error"]


def test_retry_failed_status_filter_and_audit(admin: dict[str, Any]) -> None:
    """``retry-failed``: opsiyonel ``status`` failed/canceled/both; geçersiz 400; audit korunur."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "retry-durum", "axes": _SIX, "seed": 71},
    )
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        pending_jobs = store.list_jobs(batch_id=bid, status="pending", order="asc")
    assert len(pending_jobs) == 6
    with QueueStore(admin["queue"]) as store:
        assert store.request_cancel(pending_jobs[0]["id"]) == "canceled"
        assert store.request_cancel(pending_jobs[1]["id"]) == "canceled"
        claimed = store.claim(limit=3, worker_id="w-rf", lease_s=60.0)
        assert len(claimed) == 3
        assert store.complete(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"],
            summary=_ok_summary(claimed[0]),
        )
        assert store.fail(
            claimed[1]["id"], lease_token=claimed[1]["lease_token"], error="patladı",
            retry=False,
        ) == "failed"
        assert store.fail(
            claimed[2]["id"], lease_token=claimed[2]["lease_token"], error="patladı 2",
            retry=False,
        ) == "failed"
    status, state, _, _ = _req(base, "GET", "/api/state")
    counts = next(b for b in state["batches"] if b["batch_id"] == bid)["counts"]
    assert counts["failed"] == 2 and counts["canceled"] == 2 and counts["done"] == 1
    assert counts["pending"] == 1

    # Geçersiz status → 400, audit yazılmaz, işler değişmez.
    for bad in ({"status": "hepsi"}, {"status": 5}, {"status": ["failed"]}):
        status, err, _, _ = _req(base, "POST", f"/api/batches/{bid}/retry-failed", bad)
        assert status == 400 and "status" in err["error"], bad
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=batch.retry-failed")
    assert audit["entries"] == []

    # Yalnız failed → 2 iş.
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {"status": "failed"},
        extra_headers={"X-Admin-Actor": "retry-ajani"},
    )
    assert status == 200 and res == {"retried": 2}
    status, state, _, _ = _req(base, "GET", "/api/state")
    counts = next(b for b in state["batches"] if b["batch_id"] == bid)["counts"]
    assert counts["failed"] == 0 and counts["canceled"] == 2 and counts["pending"] == 3
    # Yalnız canceled → 2 iş.
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {"status": "canceled"},
        extra_headers={"X-Admin-Actor": "retry-ajani"},
    )
    assert status == 200 and res == {"retried": 2}
    status, state, _, _ = _req(base, "GET", "/api/state")
    counts = next(b for b in state["batches"] if b["batch_id"] == bid)["counts"]
    assert counts["canceled"] == 0 and counts["pending"] == 5
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=batch.retry-failed")
    assert [e["detail"] for e in audit["entries"]] == ["2 iş", "2 iş"]
    assert all(e["actor"] == "retry-ajani" and e["target"] == bid for e in audit["entries"])

    # Karışık failed + canceled: gövdesiz varsayılan both → ikisini birlikte.
    with QueueStore(admin["queue"]) as store:
        claimed = store.claim(limit=1, worker_id="w-rf2", lease_s=60.0)
        assert len(claimed) == 1
        assert store.fail(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"], error="yeniden",
            retry=False,
        ) == "failed"
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/cancel", {})
    assert status == 200 and res["canceled"] == 4
    status, state, _, _ = _req(base, "GET", "/api/state")
    counts = next(b for b in state["batches"] if b["batch_id"] == bid)["counts"]
    assert counts["failed"] == 1 and counts["canceled"] == 4
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/retry-failed")
    assert status == 200 and res == {"retried": 5}
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {"status": "both"}
    )
    assert status == 200 and res == {"retried": 0}
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=batch.retry-failed")
    assert [e["detail"] for e in audit["entries"]] == ["0 iş", "5 iş", "2 iş", "2 iş"]


def test_jobs_infra_failure_and_reused_filters(admin: dict[str, Any]) -> None:
    """``infra_failure=0|1`` ve ``reused=0|1`` /api/jobs ve parti işlerinde; geçersiz → 400."""
    base = admin["base"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "filtre", "axes": _TINY, "seed": 81, "reuse": False},
    )
    bid = created["batch_id"]
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-filtre", lease_s=60.0)
    assert len(jobs) == 4
    with QueueStore(admin["queue"]) as store:
        summary_infra = {
            "scenario_id": jobs[0]["scenario_id"], "tier": 1, "outcome": "failure",
            "max_g": 0.0, "failure_reasons": [], "tailstrike": False,
        }
        assert store.complete(
            jobs[0]["id"], lease_token=jobs[0]["lease_token"], summary=summary_infra,
            run_dir=str(admin["runs"] / safe_name(bid)), infra_failure=True,
        )
        assert store.complete(
            jobs[1]["id"], lease_token=jobs[1]["lease_token"], summary=_ok_summary(jobs[1]),
            run_dir=str(admin["runs"] / safe_name(bid)),
        )
        assert store.complete(
            jobs[2]["id"], lease_token=jobs[2]["lease_token"], summary=_ok_summary(jobs[2]),
            run_dir=str(admin["runs"] / safe_name(bid)),
        )
        assert store.fail(
            jobs[3]["id"], lease_token=jobs[3]["lease_token"], error="patladı", retry=False,
        ) == "failed"
    infra_id, ok_id_one, ok_id_two, failed_id = [job["id"] for job in jobs]

    status, res, _, _ = _req(base, "GET", "/api/jobs?infra_failure=1")
    assert status == 200 and res["total"] == 1 and [j["id"] for j in res["jobs"]] == [infra_id]
    status, res, _, _ = _req(base, "GET", "/api/jobs?infra_failure=0")
    assert status == 200 and res["total"] == 3 and infra_id not in [j["id"] for j in res["jobs"]]
    status, res, _, _ = _req(base, "GET", "/api/jobs?infra_failure=true&reused=false")
    assert status == 200 and res["total"] == 1 and res["jobs"][0]["id"] == infra_id
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?infra_failure=1")
    assert status == 200 and res["total"] == 1 and res["jobs"][0]["id"] == infra_id
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?reused=1")
    assert status == 200 and res["total"] == 0 and res["jobs"] == []
    for query in ("infra_failure=2", "infra_failure=abc", "reused=evet", "reused=-1"):
        status, err, _, _ = _req(base, "GET", f"/api/jobs?{query}")
        assert status == 400 and err["error"], query
        status, err, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?{query}")
        assert status == 400 and err["error"], query

    # Reuse: aynı eksen+seed ikinci parti → done işler (infra_failure hariç) kopyalanır.
    status, second, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "filtre-reuse", "axes": _TINY, "seed": 81, "reuse": True},
    )
    assert status == 200 and second["reused"] == 2 and second["pending"] == 2
    bid2 = second["batch_id"]
    status, res, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid2}&reused=1")
    assert status == 200 and res["total"] == 2 and len(res["jobs"]) == 2
    assert all(job["reused"] is True and job["status"] == "done" for job in res["jobs"])
    status, res, _, _ = _req(base, "GET", f"/api/batches/{bid2}/jobs?reused=0")
    assert status == 200 and res["total"] == 2 and len(res["jobs"]) == 2
    assert all(job["reused"] is False and job["status"] == "pending" for job in res["jobs"])
    assert {job["id"] for job in res["jobs"]}.isdisjoint({ok_id_one, ok_id_two, failed_id})


def test_delete_job_terminal_only_and_audit(admin: dict[str, Any]) -> None:
    """``DELETE /api/jobs/<id>``: yalnız terminal işler; 409 pending; 404 yok; audit job.delete."""
    base = admin["base"]
    status, _, _, _ = _req(
        base, "POST", "/api/batches/generate", {"label": "silme", "axes": _TINY, "seed": 91}
    )
    assert status == 200
    with QueueStore(admin["queue"]) as store:
        jobs = store.claim(limit=100, worker_id="w-del", lease_s=60.0)
    done_id, failed_id, canceled_id, pending_id = [job["id"] for job in jobs]
    with QueueStore(admin["queue"]) as store:
        assert store.complete(
            jobs[0]["id"], lease_token=jobs[0]["lease_token"], summary=_ok_summary(jobs[0])
        )
        assert store.fail(
            jobs[1]["id"], lease_token=jobs[1]["lease_token"], error="patladı", retry=False
        ) == "failed"
        # jobs[2] sahiplenilmiş (running) → silinemez; jobs[3] de running.
    with QueueStore(admin["queue"]) as store:
        assert store.request_cancel(canceled_id) == "cancel_requested"
    # Terminal olmayan (running / cancel_requested) → 409.
    for job_id in (canceled_id, pending_id):
        status, err, _, _ = _req(base, "DELETE", f"/api/jobs/{job_id}")
        assert status == 409 and "terminal" in err["error"], job_id
    # done / failed → 200 + audit.
    headers = {"X-Admin-Actor": "sil-ajani"}
    for job_id, expected_status in ((done_id, "done"), (failed_id, "failed")):
        status, res, _, _ = _req(
            base, "DELETE", f"/api/jobs/{job_id}", extra_headers=headers
        )
        assert status == 200 and res == {"deleted": True, "job_id": job_id}
        status, err, _, _ = _req(base, "GET", f"/api/jobs/{job_id}")
        assert status == 404
        status, err, _, _ = _req(base, "DELETE", f"/api/jobs/{job_id}")
        assert status == 404
        status, audit, _, _ = _req(base, "GET", "/api/audit?action=job.delete&limit=1")
        entry = audit["entries"][0]
        assert entry["actor"] == "sil-ajani" and entry["target"] == f"iş #{job_id}"
        assert entry["detail"] == f"durum: {expected_status}"
    # canceled iş de silinebilir: ayrı partide bekleyen işi iptal et.
    status, created2, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "silme-2", "axes": _TINY, "seed": 92, "reuse": False},
    )
    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={created2['batch_id']}")
    cancel_id = jr["jobs"][0]["id"]
    status, res, _, _ = _req(base, "POST", f"/api/jobs/{cancel_id}/cancel", {})
    assert status == 200 and res["status"] == "canceled"
    status, res, _, _ = _req(base, "DELETE", f"/api/jobs/{cancel_id}")
    assert status == 200 and res == {"deleted": True, "job_id": cancel_id}
    status, err, _, _ = _req(base, "DELETE", "/api/jobs/999999")
    assert status == 404 and "bulunamadı" in err["error"]


def test_storage_and_telemetry_prune(admin: dict[str, Any]) -> None:
    """``/api/storage`` sayımı; ``/api/telemetry/prune`` dry-run/gerçek + audit + 400'ler."""
    import os
    import time as time_mod

    base = admin["base"]
    runs = admin["runs"]
    tel1 = runs / "b1" / "telemetry"
    tel1.mkdir(parents=True, exist_ok=True)
    (tel1 / "a.csv").write_bytes(b"x" * 10)
    (tel1 / "b.csv.gz").write_bytes(b"y" * 20)
    (tel1 / "c.flight_result.json").write_bytes(b"z" * 30)
    (tel1 / "ignore.txt").write_bytes(b"q" * 99)
    tel2 = runs / "b2" / "telemetry"
    tel2.mkdir(parents=True, exist_ok=True)
    (tel2 / "d.csv").write_bytes(b"w" * 5)
    (runs / "b1" / "summary.json").write_bytes(b"k" * 50)
    status, st, _, _ = _req(base, "GET", "/api/storage")
    assert status == 200
    assert st == {"runs_root": str(runs), "telemetry_files": 4, "telemetry_bytes": 65}

    # runs_root yok / dizin yok → sıfırlar.
    no_runs = AdminApp(admin["queue"], runs_root=None)
    status, raw, _, _ = no_runs.handle("GET", "/api/storage")
    assert status == 200
    assert json.loads(raw.decode("utf-8")) == {
        "runs_root": None, "telemetry_files": 0, "telemetry_bytes": 0,
    }
    missing_root = AdminApp(admin["queue"], runs_root=runs.parent / "yok-boyle-dizin")
    status, raw, _, _ = missing_root.handle("GET", "/api/storage")
    payload = json.loads(raw.decode("utf-8"))
    assert payload["telemetry_files"] == 0 and payload["telemetry_bytes"] == 0
    assert payload["runs_root"] == str(runs.parent / "yok-boyle-dizin")

    # Prune: eski dosyayı yaşlandır.
    old_file = tel1 / "old.csv"
    old_file.write_text("t_s,alt_ft\n0.0,100\n", encoding="utf-8")
    old_time = time_mod.time() - 10 * 86400
    os.utime(old_file, (old_time, old_time))
    fresh_time = time_mod.time()
    for fresh in (tel1 / "a.csv", tel1 / "b.csv.gz"):
        os.utime(fresh, (fresh_time, fresh_time))

    status, res, _, _ = _req(
        base, "POST", "/api/telemetry/prune", {"older_than_days": 7, "dry_run": True},
        extra_headers={"X-Admin-Actor": "budama-ajani"},
    )
    assert status == 200
    assert res["dry_run"] is True and res["deleted"] == []
    assert len(res["candidates"]) == 1 and res["candidates"][0].endswith("old.csv")
    assert res["freed_bytes"] >= 4 and old_file.exists()
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=telemetry.prune")
    entry = audit["entries"][0]
    assert entry["actor"] == "budama-ajani" and entry["target"] == "-"
    assert entry["detail"] == "7.0 gün · dry_run=True · 1 aday"

    status, res, _, _ = _req(
        base, "POST", "/api/telemetry/prune", {"older_than_days": 7, "dry_run": False}
    )
    assert status == 200 and res["dry_run"] is False
    assert len(res["deleted"]) == 1 and res["deleted"][0].endswith("old.csv")
    assert not old_file.exists()
    assert (tel1 / "a.csv").exists() and (tel1 / "b.csv.gz").exists()
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=telemetry.prune&limit=1")
    assert audit["entries"][0]["detail"] == "7.0 gün · dry_run=False · 1 aday"

    # Artık aday yok.
    status, res, _, _ = _req(
        base, "POST", "/api/telemetry/prune", {"older_than_days": 7, "dry_run": True}
    )
    assert status == 200 and res["candidates"] == [] and res["deleted"] == []

    # Geçersiz gövdeler → 400.
    for payload in (
        {"older_than_days": -1},
        {"older_than_days": "inf"},
        {"older_than_days": True},
        {"older_than_days": [7]},
        {"older_than_days": 1e400},
        {"dry_run": "false"},
        {"dry_run": 1},
        {"dry_run": "evet"},
    ):
        status, err, _, _ = _req(base, "POST", "/api/telemetry/prune", payload)
        assert status == 400 and err["error"], payload
    for raw in (
        b'{"older_than_days": 1e400, "dry_run": true}',
        b'{"older_than_days": Infinity}',
        b'{"older_than_days": NaN}',
    ):
        status, err, _, _ = _req(base, "POST", "/api/telemetry/prune", raw_body=raw)
        assert status == 400 and err["error"], raw
    status, audit, _, _ = _req(base, "GET", "/api/audit?action=telemetry.prune")
    assert len(audit["entries"]) == 3  # yalnız başarılı 3 çağrı audit'e yazıldı

    # runs_root yapılandırılmamış / var olmayan dizin → 400.
    body = b'{"older_than_days": 1, "dry_run": true}'
    status, raw, _, _ = no_runs.handle(
        "POST", "/api/telemetry/prune", body, {"Content-Type": "application/json"}
    )
    assert status == 400 and "runs_root" in json.loads(raw.decode("utf-8"))["error"]
    status, raw, _, _ = missing_root.handle(
        "POST", "/api/telemetry/prune", body, {"Content-Type": "application/json"}
    )
    assert status == 400 and "runs_root" in json.loads(raw.decode("utf-8"))["error"]


def test_audit_action_and_actor_filters(admin: dict[str, Any]) -> None:
    """H37: ``/api/audit?action=&actor=`` süzülür; limit süzgeç sonrası uygulanır."""
    base = admin["base"]
    with QueueStore(admin["queue"]) as store:
        store.add_audit("ayse", "test.seed", target="1", detail="a1", now=1001.0)
        store.add_audit("veli", "test.seed", target="2", detail="v1", now=1002.0)
        store.add_audit("ayse", "test.other", target="3", detail="a2", now=1003.0)
        store.add_audit("ayse", "test.seed", target="4", detail="a3", now=1004.0)
        store.add_audit("veli", "test.other", target="5", detail="v2", now=1005.0)
    status, res, _, _ = _req(base, "GET", "/api/audit?action=test.seed")
    assert status == 200
    assert [e["target"] for e in res["entries"]] == ["4", "2", "1"]
    assert all(e["action"] == "test.seed" for e in res["entries"])
    status, res, _, _ = _req(base, "GET", "/api/audit?actor=veli")
    assert [e["target"] for e in res["entries"]] == ["5", "2"]
    assert all(e["actor"] == "veli" for e in res["entries"])
    status, res, _, _ = _req(base, "GET", "/api/audit?action=test.seed&actor=ayse")
    assert [e["target"] for e in res["entries"]] == ["4", "1"]
    status, res, _, _ = _req(base, "GET", "/api/audit?action=test.seed&actor=ayse&limit=1")
    assert [e["target"] for e in res["entries"]] == ["4"]
    status, res, _, _ = _req(base, "GET", "/api/audit?action=test.seed&actor=kimse")
    assert res["entries"] == []
    status, res, _, _ = _req(base, "GET", "/api/audit?action=bilinmeyen.eylem")
    assert status == 200 and res["entries"] == []
    # Boş filtre parametreleri süzgeç sayılmaz.
    status, res, _, _ = _req(base, "GET", "/api/audit?action=&actor=")
    assert status == 200 and len(res["entries"]) == 5
    # Üretim sonrası action filtresi yalnız o eylemi döndürür.
    status, _, _, _ = _req(base, "POST", "/api/batches/generate", {"axes": _TINY, "seed": 3})
    assert status == 200
    status, res, _, _ = _req(base, "GET", "/api/audit?action=batch.generate")
    assert len(res["entries"]) == 1 and res["entries"][0]["action"] == "batch.generate"


def test_def_discovery_skips_hidden_caches_and_stops_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H26: gizli dizinler atlanır; keşif TTL önbellekli; erken kesme sınırı uygulanır."""
    defs_root = tmp_path / "defs"

    def write_preset(rel: str, name: str) -> None:
        folder = defs_root / rel
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "autopilot_def.json").write_text(
            json.dumps({"name": name, "generation": 1, "gains": {"kp": 1.0}}),
            encoding="utf-8",
        )

    write_preset("gen1_run", "ap-gen1")
    write_preset(".gizli_run", "ap-gizli")
    write_preset(".gizli/alt_run", "ap-gizli2")
    write_preset("normal/.sakli_run", "ap-sakli")
    app = AdminApp(tmp_path / "q.sqlite3", defs_root=defs_root)
    server_module._clear_discovery_cache()
    try:
        yielded = [
            path.relative_to(defs_root).as_posix()
            for path in server_module._iter_autopilot_def_files(defs_root)
        ]
        assert yielded == ["gen1_run/autopilot_def.json"]

        presets = app.discover_def_bundles()
        assert [preset["def_key"] for preset in presets] == ["__default__", "gen1_run"]

        # TTL içinde yeni dosya eklenmesi önbellekten görünmez.
        write_preset("gen2_run", "ap-gen2")
        assert [p["def_key"] for p in app.discover_def_bundles()] == ["__default__", "gen1_run"]
        monkeypatch.setattr(server_module, "_DISCOVERY_TTL_S", 0.0)
        assert [p["def_key"] for p in app.discover_def_bundles()] == [
            "__default__", "gen1_run", "gen2_run",
        ]

        # Erken kesme: en çok DEF_DISCOVERY_MAX_PRESETS kadar keşfedilir.
        write_preset("gen3_run", "ap-gen3")
        write_preset("gen4_run", "ap-gen4")
        monkeypatch.setattr(server_module, "DEF_DISCOVERY_MAX_PRESETS", 2)
        server_module._clear_discovery_cache()
        limited = app.discover_def_bundles()
        assert [p["def_key"] for p in limited] == ["__default__", "gen1_run", "gen2_run"]

        # /api/defaults uçtan uca aynı önbelleği kullanır (gizli preset yok).
        status, raw, _, _ = app.handle("GET", "/api/defaults")
        assert status == 200
        keys = [p["def_key"] for p in json.loads(raw.decode("utf-8"))["def_presets"]]
        assert "__default__" in keys and all("gizli" not in key and "sakli" not in key
                                             for key in keys)
    finally:
        server_module._clear_discovery_cache()


def test_import_row_limit_returns_413(
    admin: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """H26: CSV satır sayısı ``MAX_IMPORT_ROWS`` üstünde → 413 (ayrıştırmadan önce)."""
    from scenarios.batch import generate_batch, rows_to_csv

    base = admin["base"]
    monkeypatch.setattr(server_module, "MAX_IMPORT_ROWS", 3)
    rows = generate_batch(_TINY, seed=5)
    assert len(rows) == 4
    status, err, _, _ = _req(base, "POST", "/api/batches/import", {"csv": rows_to_csv(rows)})
    assert status == 413
    assert "en çok 3 satır" in err["error"] and err["max_rows"] == 3 and err["rows"] == 4
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert state["batches"] == []
    # Satırlar bozuk olsa bile satır sayısı sınırı önce reddeder.
    bad_lines = (
        "wind_speed_kt,wind_direction_deg,mass_kg,failure_type\n"
        + "x,0,9000,engine\n" * 5
    )
    status, err, _, _ = _req(base, "POST", "/api/batches/import", {"csv": bad_lines})
    assert status == 413
    # Tam sınır (3 satır) kabul edilir.
    status, res, _, _ = _req(
        base, "POST", "/api/batches/import", {"csv": rows_to_csv(rows[:3]), "seed": 5}
    )
    assert status == 200 and res["count"] == 3
