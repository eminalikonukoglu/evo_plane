"""W6 — Uçtan uca kuyruk testi: yönetim paneli + iki motor işçisi (sahte runner).

Akış gerçek HTTP üzerinden yürür: ``AdminApp`` + ``create_server`` bir iş
parçacığında dinler; iki ``run_worker`` iş parçacığı AYNI kuyruk dosyasından
eşzamanlı iş çeker (``threading.Barrier`` ile aynı anda başlar). ``FakeRunner``
uçuş koşmaz; kısa bir uykuyla yarış koşulunu gerçek kılar ve her senaryo için
``flight_summary`` benzeri bir sözlük döndürür. Gerçek JSBSim yüklenmez.

Kapsam: generate (9 iş) → iki işçiyle boşaltma → değerlendirme (metrikler,
satırlar, işçi paylaşımı, senaryo tekilliği) → CSV dışa/içe aktarma
(reuse = 9) → ``/api/state`` (18 done, 2 parti) → iş uçları, özet dosyaları,
telemetri 404'ü.
"""

from __future__ import annotations

import copy
import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from admin.auth import add_user
from admin.server import AdminApp, create_server
from engine.store import QueueStore
from engine.worker import run_worker
from scenarios.batch import parse_csv

_WORKER_IDS: tuple[str, str] = ("e2e-A", "e2e-B")
_N = 9  # 3 hız × 1 yön × 1 kütle × 1 CG × 3 arıza türü
_AXES_9 = {
    "speeds_kt": [0.0, 20.0, 40.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine", "sensor_noise"],
    "severities": [1.0],
    "onset_phases": None,
}


class FakeRunner:
    """İş parçacığı güvenli sahte koşumcu; iki işçinin de iş almasını garanti eder."""

    def __init__(self, *, sync: bool = True) -> None:
        self._lock = threading.Lock()
        self._threads: set[int] = set()
        self._ready = threading.Event()
        self._sync = sync
        self.calls: list[dict[str, Any]] = []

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
        aircraft_def: dict[str, Any] | None = None,
        **extra: Any,
    ) -> list[dict[str, Any]]:
        with self._lock:
            self.calls.append(
                {
                    "scenario_ids": [s["scenario_id"] for s in scenarios],
                    "aircraft_xml_path": aircraft_xml_path,
                    "autopilot_def": copy.deepcopy(autopilot_def),
                    "telemetry_dir": None if telemetry_dir is None else str(telemetry_dir),
                    "use_twin_commands": use_twin_commands,
                    "cruise_speedup": cruise_speedup,
                    "cancel_dir": None if cancel_dir is None else str(cancel_dir),
                    "aircraft_def_id": (
                        aircraft_def.get("aircraft_id")
                        if isinstance(aircraft_def, dict)
                        else None
                    ),
                    "extra": extra,
                }
            )
            self._threads.add(threading.get_ident())
            if len(self._threads) >= 2:
                self._ready.set()
        if self._sync:
            # İkinci işçi de kuyruktan pay alıp koşmaya başlayana dek kısa bekle:
            # "iki işçi de iş aldı" iddiası zamanlamaya bağlı kalmasın; yarış
            # kuyrukta (claim/complete) gerçek olmaya devam eder.
            self._ready.wait(timeout=4.0)
        out: list[dict[str, Any]] = []
        for scenario in scenarios:
            time.sleep(0.01)  # gerçek yarış koşulu: iki işçi aynı anda kuyrukta
            ok = scenario["failure"]["type"] == "none"
            out.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "tier": 1,
                    "outcome": "full_success" if ok else "failure",
                    "max_g": 2.5 if ok else 7.0,
                    "failure_reasons": [] if ok else ["crash"],
                    "tailstrike": False,
                }
            )
        return out


# ------------------------------------------------------------------ HTTP yardımcıları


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
    queue_path = tmp_path / "q.sqlite3"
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
    base: str, method: str, path: str, body: Any = None
) -> tuple[int, Any, bytes, dict[str, str]]:
    url = base + path
    headers: dict[str, str] = {}
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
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


def _wait_evaluation(
    base: str, batch_id: str, expected: int, *, timeout: float = 15.0
) -> dict[str, Any]:
    """Değerlendirme ``evaluated == expected`` (ve running == 0) olana dek kısa poll."""
    deadline = time.monotonic() + timeout
    last: Any = None
    while True:
        status, payload, _, _ = _req(base, "GET", f"/api/batches/{batch_id}/evaluation")
        assert status == 200, payload
        last = payload
        counts = payload.get("counts") or {}
        if payload.get("evaluated") == expected and counts.get("running") == 0:
            return payload
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    pytest.fail(f"değerlendirme {timeout} sn içinde {expected} işe ulaşmadı: {last!r}")


# ------------------------------------------------------------------ işçi yarışı


def _start_two_workers(
    queue_path: Path, runs_root: Path, runner: FakeRunner
) -> tuple[list[threading.Thread], dict[str, dict[str, Any]], list[BaseException]]:
    """İki işçiyi bariyerle AYNI ANDA başlatır; her biri kendi QueueStore bağlantısını açar."""
    results: dict[str, dict[str, Any]] = {}
    errors: list[BaseException] = []
    barrier = threading.Barrier(len(_WORKER_IDS))

    def target(worker_id: str) -> None:
        try:
            barrier.wait(timeout=10.0)
            with QueueStore(queue_path) as store:
                results[worker_id] = run_worker(
                    store,
                    runner=runner,
                    chunk=2,
                    once=True,
                    runs_root=runs_root,
                    poll_s=0.02,
                    retry_delay_s=0.0,
                    worker_id=worker_id,
                    host="e2e",
                )
        except BaseException as exc:  # noqa: BLE001 — iş parçacığı hatası ana teste taşınır
            errors.append(exc)

    threads = [
        threading.Thread(target=target, args=(worker_id,), name=f"w-{worker_id}", daemon=True)
        for worker_id in _WORKER_IDS
    ]
    for thread in threads:
        thread.start()
    return threads, results, errors


def _drain_pipeline(admin: dict[str, Any]) -> dict[str, Any]:
    """HTTP generate (9 iş) → iki worker'ı aynı anda başlat → join → değerlendirmeyi bekle."""
    base = admin["base"]
    status, created, _, _ = _req(
        base,
        "POST",
        "/api/batches/generate",
        {
            "label": "w6 e2e yaris",
            "mode": "factorial",
            "axes": _AXES_9,
            "seed": 7,
            "enqueue": True,
            "reuse": True,
        },
    )
    assert status == 200, created
    assert created["count"] == _N and created["pending"] == _N
    assert created["reused"] == 0 and created["enqueued"] is True
    bid = created["batch_id"]

    runner = FakeRunner()
    threads, results, errors = _start_two_workers(admin["queue"], admin["runs"], runner)
    for thread in threads:
        thread.join(timeout=30.0)
    assert not any(thread.is_alive() for thread in threads), "işçi iş parçacığı 30 sn içinde bitmedi"
    assert errors == [], errors
    assert set(results) == set(_WORKER_IDS)
    for worker_id in _WORKER_IDS:
        assert results[worker_id]["worker_id"] == worker_id
        assert results[worker_id]["reason"] == "drained"
    assert sum(r["jobs_done"] for r in results.values()) == _N
    assert sum(r["jobs_failed"] for r in results.values()) == 0

    ev = _wait_evaluation(base, bid, _N, timeout=15.0)
    return {"batch_id": bid, "runner": runner, "results": results, "evaluation": ev}


# ------------------------------------------------------------------ testler


def test_two_workers_drain_shared_queue_and_evaluate(admin: dict[str, Any]) -> None:
    """İki worker aynı kuyruğu boşaltır: 9 done, sonuçlar 3/6, işçiler paylaşır, iş tekilleşir."""
    run = _drain_pipeline(admin)
    ev = run["evaluation"]
    assert ev["evaluated"] == _N and ev["ready"] is True
    counts = ev["counts"]
    assert counts["done"] == _N and counts["total"] == _N
    assert counts["pending"] == 0 and counts["running"] == 0
    assert counts["failed"] == 0 and counts["canceled"] == 0
    assert ev["outcomes"].get("full_success") == 3
    assert ev["outcomes"].get("failure") == 6
    assert ev["outcomes"].get("partial_success", 0) == 0
    m = ev["metrics"]
    assert isinstance(m, dict)
    assert m["full_success_rate"] == pytest.approx(3 / 9)
    assert m["crash_rate"] == pytest.approx(6 / 9)
    assert isinstance(m["max_g_p99"], (int, float)) and not isinstance(m["max_g_p99"], bool)
    assert m["max_g_p99"] == pytest.approx(7.0)
    rows = ev["rows"]
    assert len(rows) == _N and all(r["status"] == "done" for r in rows)
    for row in rows:
        expected = "full_success" if row["scenario_brief"]["failure_type"] == "none" else "failure"
        assert row["outcome"] == expected
    # Her iki worker da iş aldı; satırlardaki worker_id yalnız bu ikisinden biri.
    worker_ids = {r["worker_id"] for r in rows}
    assert worker_ids <= set(_WORKER_IDS)
    assert worker_ids == set(_WORKER_IDS)
    for worker_id in _WORKER_IDS:
        result = run["results"][worker_id]
        assert result["chunks"] >= 1
        assert result["jobs_done"] == sum(1 for r in rows if r["worker_id"] == worker_id) > 0
    # Toplam çağrılardaki senaryo kimlikleri 9 tekil: aynı iş iki kez koşulmadı.
    calls = run["runner"].calls
    assert len(calls) == 5  # 9 iş, chunk=2 → 2+2+2+2+1
    assert all(1 <= len(call["scenario_ids"]) <= 2 for call in calls)
    all_ids = [sid for call in calls for sid in call["scenario_ids"]]
    assert len(all_ids) == _N and len(set(all_ids)) == _N
    assert set(all_ids) == {r["scenario_id"] for r in rows}
    assert all(call["aircraft_xml_path"] == "" for call in calls)
    assert all(call["extra"] == {} for call in calls)
    # W9: bundle'daki aircraft_def tanım-bazlı JSBSim varyantı için runner'a geçirilir.
    assert all(call["aircraft_def_id"] for call in calls)
    # W6.3: parça-içi iptal gözcüsü varsayılan açık (cancel_poll_s=1.0) → runner'a
    # koşu dizini altındaki `cancel` klasörü geçirilir; parça sonunda temizlenir.
    assert all(
        call["cancel_dir"] is not None and call["cancel_dir"].endswith("cancel")
        for call in calls
    )
    assert all(isinstance(call["autopilot_def"], dict) and call["autopilot_def"] for call in calls)
    assert all(call["cruise_speedup"] == pytest.approx(1.0) for call in calls)


def test_csv_roundtrip_reimport_reuses_completed_jobs(admin: dict[str, Any]) -> None:
    """CSV dışa aktar (BOM'lu, 9 satır) → AYNI CSV'yi reuse+enqueue ile içe aktar → 9 reuse."""
    base = admin["base"]
    run = _drain_pipeline(admin)
    bid = run["batch_id"]
    rows = run["evaluation"]["rows"]
    status, _, raw_csv, headers = _req(base, "GET", f"/api/batches/{bid}/csv")
    assert status == 200 and "text/csv" in headers["content-type"]
    assert headers["x-row-count"] == str(_N)
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    parsed = parse_csv(raw_csv.decode("utf-8-sig"))
    assert parsed.ok and len(parsed.rows) == _N
    assert [r.scenario_id for r in parsed.rows] == [r["scenario_id"] for r in rows]

    status, imported, _, _ = _req(
        base,
        "POST",
        "/api/batches/import",
        {
            "label": "w6 e2e csv reuse",
            "csv": raw_csv.decode("utf-8"),  # BOM'lu metin de kabul edilmeli
            "reuse": True,
            "enqueue": True,
        },
    )
    assert status == 200, imported
    assert imported["count"] == _N and imported["reused"] == _N and imported["pending"] == 0
    assert imported["enqueued"] is True and imported["invalid"] == 0
    bid2 = imported["batch_id"]
    assert bid2 != bid
    status, ev2, _, _ = _req(base, "GET", f"/api/batches/{bid2}/evaluation")
    assert status == 200, ev2
    # Reuse kopyaları status=done + summary taşır → değerlendirme dolu gelmeli.
    assert ev2["evaluated"] == _N and ev2["ready"] is True
    assert ev2["counts"]["done"] == _N and ev2["counts"]["pending"] == 0
    assert ev2["counts"]["running"] == 0 and ev2["counts"]["failed"] == 0
    assert ev2["outcomes"].get("full_success") == 3 and ev2["outcomes"].get("failure") == 6
    assert ev2["metrics"]["full_success_rate"] == pytest.approx(3 / 9)
    assert ev2["metrics"]["crash_rate"] == pytest.approx(6 / 9)
    assert len(ev2["rows"]) == _N
    assert all(r["status"] == "done" and r["reused"] is True for r in ev2["rows"])

    # Kuyruk: 9 orijinal + 9 reuse = 18 done; iki parti kayıtlı.
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200, state
    qc = state["queue"]["counts"]
    assert qc["done"] == 18 and qc["total"] == 18
    assert qc["pending"] == 0 and qc["running"] == 0 and qc["failed"] == 0
    assert qc["canceled"] == 0
    assert state["queue"]["reused"] == _N
    assert len(state["batches"]) == 2
    batches = {b["batch_id"]: b for b in state["batches"]}
    assert batches[bid]["counts"]["done"] == _N
    assert batches[bid2]["counts"]["done"] == _N
    assert batches[bid2]["source"] == "csv" and batches[bid2]["label"] == "w6 e2e csv reuse"


def test_state_workers_jobs_summaries_and_telemetry_404(admin: dict[str, Any]) -> None:
    """/api/state işçileri (stopped), iş listesi/detayı, diskteki özetler ve telemetri 404'ü."""
    base = admin["base"]
    run = _drain_pipeline(admin)
    bid = run["batch_id"]
    rows = run["evaluation"]["rows"]
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200, state
    workers = {w["worker_id"]: w for w in state["workers"]}
    assert set(workers) == set(_WORKER_IDS)
    for worker_id in _WORKER_IDS:
        entry = workers[worker_id]
        assert entry["status"] == "stopped" and entry["alive"] is False
        assert entry["host"] == "e2e" and entry["jobs_failed"] == 0
        assert entry["jobs_done"] == sum(1 for r in rows if r["worker_id"] == worker_id) > 0
        assert entry["chunks_done"] == run["results"][worker_id]["chunks"]
    assert sum(w["chunks_done"] for w in workers.values()) == 5
    assert sum(w["jobs_done"] for w in workers.values()) == _N

    status, listed, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=done&limit=50")
    assert status == 200 and len(listed["jobs"]) == _N
    first_done = min(listed["jobs"], key=lambda job: job["id"])
    status, detail, _, _ = _req(base, "GET", f"/api/jobs/{first_done['id']}")
    assert status == 200, detail
    job = detail["job"]
    assert job["status"] == "done" and job["worker_id"] in _WORKER_IDS
    assert job["summary"]["scenario_id"] == job["scenario_id"]
    assert job["summary"]["outcome"] == job["outcome"]
    assert Path(job["run_dir"]) == admin["runs"] / bid
    summary_file = admin["runs"] / bid / "summaries" / f"{job['scenario_id']}.json"
    assert summary_file.is_file()
    on_disk = json.loads(summary_file.read_text(encoding="utf-8"))
    assert on_disk["scenario_id"] == job["scenario_id"] and on_disk["outcome"] == job["outcome"]
    # Sahte runner telemetri yazmaz → telemetri ucu 404 döner (hata değil, bilinen durum).
    status, err, _, _ = _req(base, "GET", f"/api/jobs/{first_done['id']}/telemetry")
    assert status == 404 and "telemetri" in err["error"]


def test_paged_evaluation_batch_jobs_audit_and_pool_mode(admin: dict[str, Any]) -> None:
    """W6.2: sayfalı değerlendirme + ``/api/batches/<id>/jobs`` + denetim kaydı + havuz kipi."""
    base = admin["base"]
    run = _drain_pipeline(admin)
    bid = run["batch_id"]
    ev = run["evaluation"]

    # 1) Değerlendirme sayfalama: 9 iş → 4 + 4 + 1; agregatlar her sayfada aynı.
    assert ev["rows_total"] == _N and ev["rows_offset"] == 0 and ev["rows_truncated"] is False
    pages: list[list[dict[str, Any]]] = []
    truncated: list[bool] = []
    for offset in (0, 4, 8):
        status, page, _, _ = _req(
            base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset={offset}"
        )
        assert status == 200, page
        assert page["rows_total"] == _N and page["rows_limit"] == 4 and page["rows_offset"] == offset
        assert page["metrics"]["full_success_rate"] == pytest.approx(
            ev["metrics"]["full_success_rate"]
        )
        assert page["weighted"] == ev["weighted"] and page["infra_failures"] == 0
        assert page["rows_total"] == ev["counts"]["total"]
        pages.append(page["rows"])
        truncated.append(page["rows_truncated"])
    assert [len(p) for p in pages] == [4, 4, 1]
    assert truncated == [True, True, False]
    assert [r["id"] for p in pages for r in p] == [r["id"] for r in ev["rows"]]
    status, _, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_limit=0")
    assert status == 400
    status, _, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation?rows_offset=-1")
    assert status == 400

    # 2) /api/batches/<id>/jobs: sunucu taraflı filtre + sayfalama + sıralama.
    status, jr, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?status=done&limit=3&offset=3")
    assert status == 200, jr
    assert jr["total"] == _N and len(jr["jobs"]) == 3 and jr["order"] == "asc"
    all_ids = [r["id"] for r in ev["rows"]]
    assert [j["id"] for j in jr["jobs"]] == all_ids[3:6]
    status, jr, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?outcome=failure&order=desc&limit=2")
    assert status == 200 and jr["total"] == 6 and len(jr["jobs"]) == 2
    assert [j["id"] for j in jr["jobs"]] == sorted(
        [r["id"] for r in ev["rows"] if r["outcome"] == "failure"], reverse=True
    )[:2]
    status, jr, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?search=engine")
    assert status == 200 and jr["total"] == 3
    assert all("engine" in j["label"] for j in jr["jobs"])
    status, _, _, _ = _req(base, "GET", f"/api/batches/{bid}/jobs?order=yanlis")
    assert status == 400
    status, _, _, _ = _req(base, "GET", "/api/batches/olmayan/jobs")
    assert status == 404

    # 3) /api/jobs total (sayfadan bağımsız).
    status, listed, _, _ = _req(base, "GET", "/api/jobs?status=done&limit=2")
    assert status == 200 and len(listed["jobs"]) == 2 and listed["total"] == _N

    # 4) Denetim kaydı: generate _drain_pipeline içinde yazıldı; toplu retry yeni kayıt ekler.
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=10")
    assert status == 200
    actions = [(e["action"], e["actor"], e["target"]) for e in audit["entries"]]
    assert ("batch.generate", "admin", bid) in actions
    status, res, _, _ = _req(base, "POST", f"/api/batches/{bid}/retry-failed", {})
    assert status == 200 and res["retried"] == 0
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=5")
    assert audit["entries"][0]["action"] == "batch.retry-failed"
    assert audit["entries"][0]["target"] == bid and audit["entries"][0]["detail"] == "0 iş"
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200 and state["audit"][0]["action"] == "batch.retry-failed"
    assert len(state["audit"]) <= 10

    # 5) pool_mode: enjekte runner ile persistent kabul edilir (kuyruk boş → drained);
    #    geçersiz kip ValueError.
    with QueueStore(admin["queue"]) as store:
        idle = run_worker(
            store, runner=FakeRunner(sync=False), worker_id="e2e-pool", chunk=5, once=True,
            runs_root=admin["runs"], pool_mode="persistent", host="e2e",
        )
        assert idle["reason"] == "drained" and idle["jobs_done"] == 0
        with pytest.raises(ValueError, match="pool_mode"):
            run_worker(store, runner=FakeRunner(sync=False), pool_mode="kaos")


class _CookieClient:
    """Çerez kavanozlu HTTP istemcisi (users modu oturum çerezi için)."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def req(
        self, method: str, path: str, body: Any = None, *, headers: dict[str, str] | None = None
    ) -> tuple[int, Any, dict[str, str]]:
        data: bytes | None = None
        request_headers: dict[str, str] = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=request_headers, method=method
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read()
                status = int(response.status)
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = int(exc.code)
            resp_headers = {k.lower(): v for k, v in exc.headers.items()}
        ctype = resp_headers.get("content-type", "")
        parsed = json.loads(raw.decode("utf-8")) if "application/json" in ctype else None
        return status, parsed, resp_headers


def test_w63_users_mode_roles_audit_and_sql_evaluation(tmp_path: Path) -> None:
    """W6.3: users modu (admin/operator/viewer) + SQL agregasyonlu sayfalı değerlendirme."""
    queue_path = tmp_path / "q63.sqlite3"
    runs_root = tmp_path / "runs63"
    users_path = tmp_path / "users.json"
    add_user(users_path, "e2e-admin", "admin-parola", "admin", iterations=1000)
    add_user(users_path, "e2e-operator", "operator-parola", "operator", iterations=1000)
    add_user(users_path, "e2e-viewer", "viewer-parola", "viewer", iterations=1000)
    app = AdminApp(queue_path, runs_root=runs_root, users_file=users_path)
    server, thread, base = _serve(app)
    try:
        anon = _CookieClient(base)
        status, body, _ = anon.req("GET", "/api/state")
        assert status == 401 and body["auth_required"] is True
        status, body, _ = anon.req("GET", "/api/me")
        assert status == 401 and body["auth_required"] is True
        status, _, _ = anon.req(
            "POST", "/api/login", {"username": "e2e-admin", "password": "yanlis-parola"}
        )
        assert status == 401

        admin_client = _CookieClient(base)
        status, login, headers = admin_client.req(
            "POST", "/api/login", {"username": "e2e-admin", "password": "admin-parola"}
        )
        assert status == 200 and login["role"] == "admin"
        set_cookie = headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie and "SameSite=Strict" in set_cookie
        status, me, _ = admin_client.req("GET", "/api/me")
        assert status == 200 and me["username"] == "e2e-admin" and me["role"] == "admin"
        assert me["can_write"] is True and me["can_delete"] is True and me["auth_mode"] == "users"

        # Sahte X-Admin-Actor başlığı users modunda yok sayılır (audit aktörü kullanıcı adı).
        status, created, _ = admin_client.req(
            "POST",
            "/api/batches/generate",
            {
                "label": "w6.3 e2e kimlik",
                "mode": "factorial",
                "axes": _AXES_9,
                "seed": 7,
                "enqueue": True,
                "reuse": True,
            },
            headers={"X-Admin-Actor": "sahte-aktor"},
        )
        assert status == 200 and created["count"] == _N and created["pending"] == _N
        bid = created["batch_id"]

        runner = FakeRunner()
        threads, results, errors = _start_two_workers(queue_path, runs_root, runner)
        for worker in threads:
            worker.join(timeout=30.0)
        assert not any(worker.is_alive() for worker in threads)
        assert errors == []
        assert sum(r["jobs_done"] for r in results.values()) == _N
        assert sum(r["jobs_failed"] for r in results.values()) == 0

        # SQL agregasyonlu değerlendirme: 9 iş 4 + 4 + 1 sayfalanır.
        deadline = time.monotonic() + 15.0
        ev: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            status, page0, _ = admin_client.req(
                "GET", f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset=0"
            )
            assert status == 200, page0
            if page0.get("evaluated") == _N and page0["counts"]["running"] == 0:
                ev = page0
                break
            time.sleep(0.05)
        assert ev is not None, "değerlendirme 15 sn içinde tamamlanmadı"
        assert ev["counts"] == {
            "total": _N, "pending": 0, "running": 0, "done": _N, "failed": 0, "canceled": 0,
        }
        assert ev["outcomes"] == {"full_success": 3, "partial_success": 0, "failure": 6}
        assert ev["infra_failures"] == 0 and ev["evaluated"] == _N and ev["ready"] is True
        assert ev["top_failure_reasons"] == [{"reason": "crash", "count": 6}]
        assert ev["max_g"]["min"] == pytest.approx(2.5)
        assert ev["max_g"]["mean"] == pytest.approx(5.5)
        assert ev["max_g"]["max"] == pytest.approx(7.0)
        assert ev["metrics"]["max_g_p99"] == pytest.approx(7.0)
        weighted = ev["weighted"]
        assert weighted["evaluated"] == _N and weighted["probability_mass"] > 0.0
        assert weighted["full_success_rate"] + weighted["failure_rate"] == pytest.approx(1.0)
        assert weighted["partial_success_rate"] == pytest.approx(0.0)
        assert weighted["unweighted_full_success_rate"] == pytest.approx(3 / 9)
        assert ev["rows_total"] == _N and ev["rows_offset"] == 0 and ev["rows_limit"] == 4
        assert len(ev["rows"]) == 4 and ev["rows_truncated"] is True

        status, page1, _ = admin_client.req(
            "GET", f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset=4"
        )
        assert status == 200 and len(page1["rows"]) == 4 and page1["rows_truncated"] is True
        assert page1["outcomes"] == ev["outcomes"] and page1["weighted"] == ev["weighted"]
        status, page2, _ = admin_client.req(
            "GET", f"/api/batches/{bid}/evaluation?rows_limit=4&rows_offset=8"
        )
        assert status == 200 and len(page2["rows"]) == 1 and page2["rows_truncated"] is False
        all_ids = [r["id"] for r in ev["rows"] + page1["rows"] + page2["rows"]]
        assert len(all_ids) == _N and all_ids == sorted(all_ids)

        # Sunucu taraflı iş sayfası (filtre + sıra).
        status, jobs_page, _ = admin_client.req(
            "GET",
            f"/api/batches/{bid}/jobs?status=done&outcome=failure&limit=2&offset=0&order=desc",
        )
        assert status == 200 and jobs_page["total"] == 6 and len(jobs_page["jobs"]) == 2
        assert all(job["outcome"] == "failure" for job in jobs_page["jobs"])

        # SQL kova kırılımı: eski yanıt şekli (10 alanlı kovalar, 5 boyut).
        status, bd, _ = admin_client.req("GET", f"/api/batches/{bid}/breakdown")
        assert status == 200
        dims = bd["dimensions"]
        assert [d["dimension"] for d in dims] == [
            "wind_speed_kt", "wind_direction_deg", "mass_kg", "failure_type",
            "failure_onset_phase",
        ]
        speed_buckets = dims[0]["buckets"]
        assert [b["key"] for b in speed_buckets] == ["0–10", "20–30", "40+"]
        assert all(
            b["n"] == 3 and b["evaluated"] == 3 and b["full_success"] == 1 and b["failure"] == 2
            for b in speed_buckets
        )
        assert dims[1]["buckets"][0]["key"] == "baş (0–45 veya 315–360)"
        assert dims[1]["buckets"][0]["n"] == _N
        assert dims[2]["buckets"][0]["key"] == "≤ MTOW" and dims[2]["buckets"][0]["n"] == _N
        assert [b["key"] for b in dims[3]["buckets"]] == ["engine", "none", "sensor_noise"]
        assert set(speed_buckets[0]) == {
            "key", "n", "evaluated", "full_success", "partial_success", "failure",
            "full_success_rate", "avg_max_g", "probability_sum", "weighted_full_success_rate",
        }

        # Roller: viewer yalnız GET; operator silme yapamaz (admin gerekir).
        viewer = _CookieClient(base)
        status, vlogin, _ = viewer.req(
            "POST", "/api/login", {"username": "e2e-viewer", "password": "viewer-parola"}
        )
        assert status == 200 and vlogin["role"] == "viewer"
        status, vme, _ = viewer.req("GET", "/api/me")
        assert status == 200 and vme["can_write"] is False and vme["can_admin"] is False
        status, vpage, _ = viewer.req("GET", f"/api/batches/{bid}/evaluation?rows_limit=2")
        assert status == 200 and len(vpage["rows"]) == 2 and vpage["rows_total"] == _N
        status, vpost, _ = viewer.req(
            "POST",
            "/api/batches/generate",
            {"label": "x", "mode": "weighted", "count": 1, "enqueue": False},
        )
        assert status == 403 and "viewer" in vpost["error"]

        operator = _CookieClient(base)
        status, ologin, _ = operator.req(
            "POST", "/api/login", {"username": "e2e-operator", "password": "operator-parola"}
        )
        assert status == 200 and ologin["role"] == "operator"
        status, ome, _ = operator.req("GET", "/api/me")
        assert status == 200 and ome["can_write"] is True and ome["can_delete"] is False
        status, odelete, _ = operator.req("POST", f"/api/batches/{bid}/delete", {})
        assert status == 403 and "admin" in odelete["error"]

        # Denetim: aktör kullanıcı adı; 403'ler ve sahte başlık yazılmaz.
        status, audit, _ = admin_client.req("GET", "/api/audit?limit=50")
        assert status == 200
        triples = [(e["action"], e["actor"], e["target"]) for e in audit["entries"]]
        assert ("batch.generate", "e2e-admin", bid) in triples
        assert any(a == "auth.login" and actor == "e2e-admin" for a, actor, _ in triples)
        assert any(a == "auth.login" and actor == "e2e-viewer" for a, actor, _ in triples)
        assert any(a == "auth.login" and actor == "e2e-operator" for a, actor, _ in triples)
        assert not any(actor == "sahte-aktor" for _, actor, _ in triples)
        assert not any(action == "batch.delete" for action, _, _ in triples)
        status, state, _ = admin_client.req("GET", "/api/state")
        assert status == 200 and state["server"]["auth_mode"] == "users"
        assert state["audit"] and len(state["audit"]) <= 10
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
