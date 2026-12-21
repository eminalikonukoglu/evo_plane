"""W6 — Yönetim paneli sunucusu (``admin.server``) — motor süreçlerinden AYRI süreç.

Kullanım::

    python -m admin.server --queue artifacts/w6_queue/queue.sqlite3 --port 8765

Panel yalnız HTTP + tek sayfa HTML sunar; **uçuş koşmaz**. Engine süreçleri
(``python -m engine.worker``) aynı kuyruk dosyasından iş çeker. Tek ortak
nokta kuyruk dosyası (``engine.store.QueueStore``) ve koşum çıktı dizinidir.

Uçlar (hepsi JSON; CSV uçları ``text/csv``)::

    GET  /                                      → tek sayfa HTML (admin.assets)
    GET  /api/health                            → {"ok": true, ...}
    GET  /api/defaults                          → varsayılan tanım paketi, eksenler, presetler, CSV kolonları
    GET  /api/state                             → kuyruk özeti + işçiler + partiler
    POST /api/batches/estimate                  → kombinasyon sayısı + süre tahmini  {mode, count, axes}
    POST /api/csv/export                        → üretilen senaryolar CSV (indirme)
    POST /api/batches/generate                  → parti oluştur (+ kuyruğa ekle)
    POST /api/batches/import                    → CSV metnini doğrula, parti oluştur
    GET  /api/batches/<id>/csv                  → partinin CSV'si (indirme)
    GET  /api/batches/<id>/evaluation           → metrics.evaluate özeti + satırlar + sebepler
    POST /api/batches/<id>/retry-failed         → failed/canceled işleri yeniden kuyruğa al
    POST /api/batches/<id>/cancel               → bekleyen işleri iptal et
    POST /api/batches/<id>/delete               → partiyi sil (çalışan iş yoksa)
    GET  /api/jobs?status=&outcome=&search=&batch_id=&limit=&offset=
    GET  /api/jobs/<id>                         → iş detayı (senaryo + flight_summary)
    GET  /api/jobs/<id>/telemetry               → 100 Hz CSV (seyreltilmiş, en çok 500 satır)
    POST /api/jobs/<id>/retry | /cancel
    POST /api/queue/retry-failed                → tüm hatalı/iptalleri yeniden kuyruğa al

Güvenlik: varsayılan bağlantı ``127.0.0.1``; ``--token`` verilirse tüm uçlar
``X-Admin-Token`` başlığı ya da ``?token=`` ister. Telemetri yolu
``safe_name`` ile kısıtlanır; gövde boyutu 32 MB ile sınırlıdır.

Sahiplik: A1 (W6 genişletmesi) — yalnız ``admin/`` klasörüne yazar.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import re
import sys
import time
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from admin.assets import ADMIN_HTML
from engine.store import (
    DEFAULT_QUEUE_PATH,
    JOB_OUTCOMES,
    JOB_STATUSES,
    QueueStore,
    def_bundle_hash,
    normalize_def_bundle,
)
from engine.worker import safe_name
from scenarios.batch import (
    CSV_COLUMNS,
    DEFAULT_AXES,
    MAX_FACTORIAL_ROWS,
    ONSET_PHASE_VALUES,
    PRESETS,
    BatchRow,
    count_combinations,
    csv_bytes,
    estimate_duration_s,
    generate_batch,
    normalize_axes,
    parse_csv,
)
from scenarios.models import FAILURE_TYPES

#: Admin API şema etiketi.
ADMIN_SCHEMA: str = "w6_admin/1"
#: İstek gövdesi üst sınırı (CSV yüklemeleri için cömert).
MAX_BODY_BYTES: int = 32 * 1024 * 1024
#: Telemetri yanıtında en çok satır (seyreltme ile).
TELEMETRY_MAX_ROWS: int = 500
#: Değerlendirme satırı üst sınırı (JSON yanıtı şişmesin).
EVALUATION_MAX_ROWS: int = 250_000
#: Ölçülen Tier-1 hızı (5 işçi, zincir 6/7): ≈0,44 uçuş/sn — süre tahmini için.
DEFAULT_FLIGHTS_PER_SECOND: float = 0.44
#: CSV içe aktarımında API yanıtına konacak en çok hata satırı.
MAX_IMPORT_ERRORS_RETURNED: int = 200

_PROFILES: tuple[str, ...] = ("takeoff", "climb", "cruise", "approach", "landing", "full_mission")


def default_def_bundle() -> dict[str, Any]:
    """Kuyruğun varsayılan tanım paketi: ``AircraftDefinition.example()`` + ``DEFAULT_AUTOPILOT_DEF``.

    Gerçek varsayılanlar (run-gen0 tabanı) mevcutsa onlar kullanılır; import
    edilemezse (eksik kurulum) minimal bir yedek pakete düşülür (uçuş
    koşumcuları yine kendi varsayılanına düşer).
    """
    try:
        from airframe.definition import AircraftDefinition
        from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

        bundle = {
            "aircraft_def": AircraftDefinition.example().to_dict(),
            "autopilot_def": copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF)),
            "options": {"use_twin_commands": True, "cruise_speedup": 1.0},
        }
        return normalize_def_bundle(bundle)
    except Exception:  # noqa: BLE001 — kurulum eksikse minimal yedek (kullanıcıya açık)
        fallback = {
            "aircraft_def": {"aircraft_id": "f16"},
            "autopilot_def": {"name": "px4_twin_default", "family": "pid", "gains": {}, "structure": {}},
            "options": {"use_twin_commands": True, "cruise_speedup": 1.0},
        }
        return normalize_def_bundle(fallback)


class ApiError(Exception):
    """API katmanı hata taşıyıcısı (HTTP durum kodu + Türkçe ileti + ek alanlar)."""

    def __init__(self, status: int, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.message = str(message)
        self.extra = extra or {}


def _coerce_int(value: Any, name: str, default: int | None = None) -> int | None:
    """JSON sayısını (tam sayıya eşit float dahil) int'e çevirir."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ApiError(400, f"{name} tam sayı olmalı")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value))
        except ValueError as exc:
            raise ApiError(400, f"{name} tam sayı olmalı: {value!r}") from exc
    raise ApiError(400, f"{name} tam sayı olmalı")


def _prepare_axes(raw: Any) -> dict[str, Any]:
    """API'den gelen eksen sözlüğünü normalize eder (virgüllü metin de kabul edilir)."""
    if raw is None:
        return normalize_axes(None)
    if not isinstance(raw, dict):
        raise ApiError(400, "axes bir nesne (sözlük) olmalı")
    converted: dict[str, Any] = {}
    for key, value in raw.items():
        if key in ("failure_types", "onset_phases"):
            if value is None or value == "":
                converted[key] = None if key == "onset_phases" else DEFAULT_AXES["failure_types"]
                continue
            if isinstance(value, str):
                value = [part.strip() for part in value.split(",") if part.strip()]
            converted[key] = list(value) if isinstance(value, (list, tuple)) else value
        else:
            if isinstance(value, str):
                parts = [p.strip().replace(",", ".") for p in value.split(",") if p.strip() != ""]
                try:
                    value = [float(p) for p in parts]
                except ValueError as exc:
                    raise ApiError(400, f"{key}: sayı listesi değil: {value!r}") from exc
            converted[key] = value
    try:
        return normalize_axes(converted)
    except (ValueError, TypeError) as exc:
        raise ApiError(400, str(exc)) from exc


class AdminApp:
    """Panelin çekirdek mantığı: HTTP'den bağımsız ``handle`` + yardımcı uçlar.

    Args:
        queue_path: Kuyruk SQLite dosyası (yoksa oluşturulur, varsayılan tanım yazılır).
        runs_root: Koşum çıktı kökü (telemetri yedeği için; isteğe bağlı).
        token: İsteğe bağlı paylaşılan sır (X-Admin-Token / ?token=).
        stale_s: İşçi kalp atışı bayat eşiği (saniye).
        flights_per_second: Süre tahmini için ölçülen hız (uçuş/sn).
    """

    def __init__(
        self,
        queue_path: str | Path,
        *,
        runs_root: str | Path | None = None,
        token: str | None = None,
        stale_s: float = 30.0,
        flights_per_second: float = DEFAULT_FLIGHTS_PER_SECOND,
    ) -> None:
        self.queue_path = Path(queue_path)
        self.runs_root = Path(runs_root) if runs_root else None
        self.token = token or None
        self.stale_s = float(stale_s)
        self.flights_per_second = float(flights_per_second)
        with self.store() as store:
            if store.get_default_def() is None:
                store.set_default_def(default_def_bundle())

    def store(self) -> QueueStore:
        """Kuyruk deposuna yeni bağlantı açar (istek başına)."""
        return QueueStore(self.queue_path)

    # ------------------------------------------------------------ HTTP girişi
    def handle(
        self, method: str, raw_path: str, body: bytes = b"", headers: dict[str, str] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Tek HTTP isteğini işler → ``(durum, gövde, içerik_tipi, ek_başlıklar)``."""
        parsed = urlsplit(raw_path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if not self._authorized(query, headers or {}):
            return self._json(401, {"error": "yetkisiz: X-Admin-Token başlığı ya da ?token= gerekli"})
        method = method.upper()
        try:
            if method == "GET" and path == "/":
                return self._page()
            if method == "GET" and path == "/api/health":
                return self._json(200, {"ok": True, "schema": ADMIN_SCHEMA, "time": time.time()})
            if method == "GET" and path == "/api/defaults":
                return self._api_defaults()
            if method == "GET" and path == "/api/state":
                return self._api_state()
            if method == "POST" and path == "/api/batches/estimate":
                return self._api_estimate(self._json_body(body))
            if method == "POST" and path == "/api/csv/export":
                return self._api_csv_export(self._json_body(body))
            if method == "POST" and path == "/api/batches/generate":
                return self._api_generate(self._json_body(body))
            if method == "POST" and path == "/api/batches/import":
                return self._api_import(self._json_body(body))
            if method == "POST" and path == "/api/queue/retry-failed":
                return self._api_queue_retry_failed()
            if method == "GET" and path == "/api/batches":
                with self.store() as store:
                    return self._json(200, {"batches": store.list_batches()})
            if method == "GET" and path == "/api/jobs":
                return self._api_jobs(query)
            match = re.fullmatch(r"/api/batches/([^/]+)/csv", path)
            if match and method == "GET":
                return self._api_batch_csv(unquote(match.group(1)))
            match = re.fullmatch(r"/api/batches/([^/]+)/evaluation", path)
            if match and method == "GET":
                return self._api_evaluation(unquote(match.group(1)))
            match = re.fullmatch(r"/api/batches/([^/]+)/(retry-failed|cancel|delete)", path)
            if match and method == "POST":
                return self._api_batch_action(unquote(match.group(1)), match.group(2))
            match = re.fullmatch(r"/api/jobs/(\d+)/telemetry", path)
            if match and method == "GET":
                return self._api_telemetry(int(match.group(1)))
            match = re.fullmatch(r"/api/jobs/(\d+)/(retry|cancel)", path)
            if match and method == "POST":
                return self._api_job_action(int(match.group(1)), match.group(2))
            match = re.fullmatch(r"/api/jobs/(\d+)", path)
            if match and method == "GET":
                return self._api_job(int(match.group(1)))
            return self._json(404, {"error": f"uç bulunamadı: {method} {path}"})
        except ApiError as exc:
            payload: dict[str, Any] = {"error": exc.message}
            payload.update(exc.extra)
            return self._json(exc.status, payload)
        except KeyError as exc:
            return self._json(404, {"error": f"bulunamadı: {exc.args[0] if exc.args else exc}"})
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})

    def _authorized(self, query: dict[str, list[str]], headers: dict[str, str]) -> bool:
        if not self.token:
            return True
        header_token = None
        for key, value in headers.items():
            if key.lower() == "x-admin-token":
                header_token = value
                break
        if header_token == self.token:
            return True
        return (query.get("token") or [None])[0] == self.token

    @staticmethod
    def _json(status: int, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        data = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        return status, data, "application/json; charset=utf-8", {}

    @staticmethod
    def _bytes(
        status: int, data: bytes, content_type: str, extra: dict[str, str] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        return status, data, content_type, extra or {}

    @staticmethod
    def _json_body(body: bytes) -> dict[str, Any]:
        if not body:
            return {}
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ApiError(400, "gövde UTF-8 değil") from exc
        try:
            loaded = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            raise ApiError(400, f"geçersiz JSON: {exc.msg}") from exc
        if not isinstance(loaded, dict):
            raise ApiError(400, "JSON gövde bir nesne olmalı")
        return loaded

    def _page(self) -> tuple[int, bytes, str, dict[str, str]]:
        safe_token = (self.token or "").replace("\\", "\\\\").replace('"', '\\"')
        html = ADMIN_HTML.replace("__TOKEN__", safe_token)
        return self._bytes(200, html.encode("utf-8"), "text/html; charset=utf-8")

    # ------------------------------------------------------------ uçlar: okuma
    def _api_defaults(self) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            bundle = store.get_default_def() or default_def_bundle()
        presets: list[dict[str, Any]] = [
            {"label": "Tam grid (1500)", "axes": copy.deepcopy(DEFAULT_AXES), "mode": "factorial"},
            {
                "label": "Küçük (72)",
                "axes": {**copy.deepcopy(DEFAULT_AXES), **copy.deepcopy(PRESETS["small"])},
                "mode": "factorial",
            },
            {
                "label": "Rüzgâr × arıza × şiddet × faz (375)",
                "axes": {
                    **copy.deepcopy(DEFAULT_AXES),
                    "directions_deg": [0.0, 90.0, 180.0],
                    "mass_fractions": [1.0],
                    "cg_offsets_m": [0.0],
                    "severities": [0.5, 1.0],
                    "onset_phases": ["cruise", "approach", "landing"],
                },
                "mode": "factorial",
            },
            {"label": "Ağırlıklı örneklem (200)", "axes": copy.deepcopy(DEFAULT_AXES), "mode": "weighted"},
        ]
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "bundle": bundle,
                "def_hash": def_bundle_hash(bundle),
                "axes_default": DEFAULT_AXES,
                "presets": presets,
                "failure_types": list(FAILURE_TYPES),
                "onset_phases": list(ONSET_PHASE_VALUES),
                "csv_columns": list(CSV_COLUMNS),
                "max_factorial_rows": MAX_FACTORIAL_ROWS,
                "estimate_flights_per_second": self.flights_per_second,
                "profiles": list(_PROFILES),
            },
        )

    def _api_state(self) -> tuple[int, bytes, str, dict[str, str]]:
        now = time.time()
        with self.store() as store:
            stats = store.stats(now=now, stale_s=self.stale_s)
            workers = store.list_workers(now=now, stale_s=self.stale_s)
            batches = store.list_batches()
            default_def = store.get_default_def() or default_def_bundle()
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "now": now,
                "queue": stats,
                "workers": workers,
                "batches": batches,
                "default_def": {
                    "def_hash": def_bundle_hash(default_def),
                    "options": default_def["options"],
                    "autopilot_def": default_def["autopilot_def"],
                    "aircraft_id": default_def["aircraft_def"].get("aircraft_id"),
                },
                "server": {
                    "runs_root": str(self.runs_root) if self.runs_root is not None else None,
                    "token_required": bool(self.token),
                    "flights_per_second_estimate": self.flights_per_second,
                },
            },
        )

    def _api_jobs(self, query: dict[str, list[str]]) -> tuple[int, bytes, str, dict[str, str]]:
        status = (query.get("status") or [""])[0] or None
        outcome = (query.get("outcome") or [""])[0] or None
        batch_id = (query.get("batch_id") or [""])[0] or None
        search = (query.get("search") or [""])[0] or None
        limit_raw = _coerce_int((query.get("limit") or ["200"])[0], "limit", 200)
        offset_raw = _coerce_int((query.get("offset") or ["0"])[0], "offset", 0)
        limit = 200 if limit_raw is None else limit_raw
        offset = 0 if offset_raw is None else offset_raw
        if not 1 <= limit <= 2000:
            raise ApiError(400, "limit 1..2000 aralığında olmalı")
        if offset < 0:
            raise ApiError(400, "offset negatif olamaz")
        if status is not None and status not in JOB_STATUSES:
            raise ApiError(400, f"bilinmeyen durum: {status!r}")
        if outcome is not None and outcome not in JOB_OUTCOMES:
            raise ApiError(400, f"bilinmeyen outcome: {outcome!r}")
        with self.store() as store:
            jobs = store.list_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                limit=limit, offset=offset, order="desc",
            )
        return self._json(200, {"jobs": jobs, "limit": limit, "offset": offset, "count": len(jobs)})

    def _api_job(self, job_id: int) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            job = store.get_job(job_id)
        if job is None:
            raise ApiError(404, f"iş bulunamadı: {job_id}")
        return self._json(200, {"job": job})

    def _api_batch_csv(self, batch_id: str) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            batch = store.get_batch(batch_id)
            if batch is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            raw_rows = store.batch_rows(batch_id)
        rows = [
            BatchRow(
                scenario=item["scenario"], label=item["label"], notes=item["notes"],
                probability=item["probability"],
            )
            for item in raw_rows
        ]
        return self._bytes(
            200,
            csv_bytes(rows),
            "text/csv; charset=utf-8",
            {
                "Content-Disposition": f'attachment; filename="senaryolar_{safe_name(batch_id)}.csv"',
                "X-Row-Count": str(len(rows)),
            },
        )

    def _api_evaluation(self, batch_id: str) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            batch = store.get_batch(batch_id)
            if batch is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            inputs = store.evaluation_inputs(batch_id)
            rows = store.list_jobs(batch_id=batch_id, limit=EVALUATION_MAX_ROWS, order="asc")
        summaries = inputs["summaries"]
        counts = inputs["counts"]
        outcomes = {name: 0 for name in JOB_OUTCOMES}
        for row in rows:
            if row["status"] == "done" and row["outcome"] in outcomes:
                outcomes[str(row["outcome"])] += 1
        metrics_payload: dict[str, Any] | None = None
        if summaries:
            from metrics.engine import evaluate  # tembel: yalnız değerlendirmede

            try:
                metrics_payload = evaluate(summaries, 0, scenarios=inputs["scenarios"])
            except ValueError as exc:
                metrics_payload = {"error": str(exc)}
        reasons: Counter[str] = Counter()
        for row in rows:
            for reason in row["failure_reasons"]:
                reasons[str(reason)] += 1
        gs = [
            float(row["max_g"]) for row in rows
            if row["status"] == "done" and isinstance(row["max_g"], (int, float))
        ]
        max_g_stats = (
            {"min": min(gs), "mean": sum(gs) / len(gs), "max": max(gs)} if gs else None
        )
        batch_public = {k: v for k, v in batch.items() if k != "def_bundle"}
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "batch": batch_public,
                "counts": counts,
                "evaluated": len(summaries),
                "ready": bool(summaries),
                "metrics": metrics_payload,
                "outcomes": outcomes,
                "top_failure_reasons": [
                    {"reason": reason, "count": count} for reason, count in reasons.most_common(20)
                ],
                "max_g": max_g_stats,
                "rows": rows,
                "rows_truncated": len(rows) < int(counts["total"]),
            },
        )

    def _api_telemetry(self, job_id: int) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            job = store.get_job(job_id)
        if job is None:
            raise ApiError(404, f"iş bulunamadı: {job_id}")
        sid = safe_name(str(job["scenario_id"]))
        candidates: list[Path] = []
        if job.get("run_dir"):
            candidates.append(Path(str(job["run_dir"])) / "telemetry" / f"{sid}.csv")
        if self.runs_root is not None:
            candidates.append(
                self.runs_root / safe_name(str(job["batch_id"])) / "telemetry" / f"{sid}.csv"
            )
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise ApiError(
                404,
                "telemetri dosyası yok (motor --telemetry bayrağıyla koşulmamış olabilir)",
            )
        with path.open("r", encoding="utf-8", newline="") as handle:
            total = max(0, sum(1 for _ in handle) - 1)
        stride = max(1, (total + TELEMETRY_MAX_ROWS - 1) // TELEMETRY_MAX_ROWS)
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None) or []
            sampled: list[list[Any]] = []
            for index, raw_row in enumerate(reader):
                if index % stride != 0:
                    continue
                converted: list[Any] = []
                for cell in raw_row:
                    text = cell.strip()
                    if text == "":
                        converted.append(None)
                        continue
                    try:
                        converted.append(float(text))
                    except ValueError:
                        converted.append(text)
                sampled.append(converted)
        return self._json(
            200,
            {"columns": header, "rows": sampled, "total": total, "stride": stride,
             "job_id": job_id, "scenario_id": job["scenario_id"]},
        )

    # ------------------------------------------------------------ uçlar: yazma
    def _resolve_def(self, payload: dict[str, Any], store: QueueStore) -> dict[str, Any]:
        raw_def = payload.get("def")
        if raw_def is None:
            return store.get_default_def() or default_def_bundle()
        try:
            return normalize_def_bundle(raw_def)
        except (ValueError, TypeError) as exc:
            raise ApiError(400, f"def geçersiz: {exc}") from exc

    def _generate_rows(
        self, payload: dict[str, Any]
    ) -> tuple[list[BatchRow], str, dict[str, Any], int, int | None]:
        mode = str(payload.get("mode") or "factorial")
        axes = _prepare_axes(payload.get("axes"))
        weights = payload.get("weights")
        if weights is not None and not isinstance(weights, dict):
            raise ApiError(400, "weights bir nesne olmalı")
        seed_raw = _coerce_int(payload.get("seed"), "seed", 42)
        seed = 42 if seed_raw is None else seed_raw
        count = _coerce_int(payload.get("count"), "count", None)
        try:
            rows = generate_batch(
                axes, mode=mode, count=count, seed=int(seed), weights=weights,
                max_rows=MAX_FACTORIAL_ROWS,
            )
        except (ValueError, TypeError) as exc:
            raise ApiError(400, str(exc)) from exc
        return rows, mode, axes, int(seed), count

    def _api_estimate(self, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        axes = _prepare_axes(payload.get("axes"))
        mode = str(payload.get("mode") or "factorial")
        count = _coerce_int(payload.get("count"), "count", None)
        try:
            estimate = count_combinations(axes, mode=mode, count=count)
        except (ValueError, TypeError) as exc:
            raise ApiError(400, str(exc)) from exc
        return self._json(
            200,
            {
                "estimate": estimate,
                "estimated_seconds": estimate_duration_s(
                    estimate["total"], flights_per_second=self.flights_per_second
                ),
                "max_rows": MAX_FACTORIAL_ROWS,
                "flights_per_second": self.flights_per_second,
            },
        )

    def _api_csv_export(self, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        rows, _mode, _axes, seed, _count = self._generate_rows(payload)
        return self._bytes(
            200,
            csv_bytes(rows),
            "text/csv; charset=utf-8",
            {
                "Content-Disposition": f'attachment; filename="senaryolar_seed{seed}.csv"',
                "X-Row-Count": str(len(rows)),
            },
        )

    def _api_generate(self, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        rows, mode, axes, seed, count = self._generate_rows(payload)
        enqueue = bool(payload.get("enqueue", True))
        reuse = bool(payload.get("reuse", True))
        priority_raw = _coerce_int(payload.get("priority"), "priority", 0)
        attempts_raw = _coerce_int(payload.get("max_attempts"), "max_attempts", 2)
        priority = 0 if priority_raw is None else priority_raw
        max_attempts = 2 if attempts_raw is None else attempts_raw
        label = str(payload.get("label") or "").strip() or f"gen-{mode}-{seed}-{len(rows)}"
        notes = str(payload.get("notes") or "")
        with self.store() as store:
            bundle = self._resolve_def(payload, store)
            try:
                created = store.create_batch(
                    rows,
                    def_bundle=bundle,
                    label=label,
                    notes=notes,
                    source="generated",
                    seed=seed,
                    mode=mode,
                    axes=axes,
                    priority=priority,
                    max_attempts=max_attempts,
                    reuse=reuse,
                    batch_meta={"row_count": len(rows)},
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = created["pending"]
            canceled = 0
            if not enqueue:
                canceled = store.cancel_batch(created["batch_id"])
                pending_out = max(0, created["pending"] - canceled)
        estimate = count_combinations(axes, mode=mode, count=count)
        return self._json(
            200,
            {
                "batch_id": created["batch_id"],
                "label": label,
                "count": created["count"],
                "pending": pending_out,
                "reused": created["reused"],
                "canceled": canceled,
                "enqueued": enqueue,
                "def_hash": created["def_hash"],
                "estimate": estimate,
            },
        )

    def _api_import(self, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        csv_text = payload.get("csv")
        if not isinstance(csv_text, str) or not csv_text.strip():
            raise ApiError(400, "csv alanı boş olamaz (CSV dosyasının metni gerekli)")
        seed_raw = _coerce_int(payload.get("seed"), "seed", 42)
        seed = 42 if seed_raw is None else seed_raw
        try:
            result = parse_csv(csv_text, default_seed=seed)
        except (ValueError, TypeError) as exc:
            raise ApiError(400, str(exc)) from exc
        if not result.rows:
            raise ApiError(
                400,
                "CSV'de geçerli satır yok",
                {
                    "errors": result.errors[:MAX_IMPORT_ERRORS_RETURNED],
                    "errors_total": len(result.errors),
                    "total_rows": result.total_rows,
                },
            )
        enqueue = bool(payload.get("enqueue", True))
        reuse = bool(payload.get("reuse", True))
        priority_raw = _coerce_int(payload.get("priority"), "priority", 0)
        attempts_raw = _coerce_int(payload.get("max_attempts"), "max_attempts", 2)
        priority = 0 if priority_raw is None else priority_raw
        max_attempts = 2 if attempts_raw is None else attempts_raw
        label = str(payload.get("label") or "").strip() or "csv-import"
        notes = str(payload.get("notes") or "")
        with self.store() as store:
            bundle = self._resolve_def(payload, store)
            try:
                created = store.create_batch(
                    result.rows,
                    def_bundle=bundle,
                    label=label,
                    notes=notes,
                    source="csv",
                    seed=seed,
                    mode="csv",
                    axes=None,
                    priority=priority,
                    max_attempts=max_attempts,
                    reuse=reuse,
                    batch_meta={
                        "total_rows": result.total_rows,
                        "import_errors": len(result.errors),
                    },
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = created["pending"]
            canceled = 0
            if not enqueue:
                canceled = store.cancel_batch(created["batch_id"])
                pending_out = max(0, created["pending"] - canceled)
        return self._json(
            200,
            {
                "batch_id": created["batch_id"],
                "label": label,
                "count": created["count"],
                "pending": pending_out,
                "reused": created["reused"],
                "canceled": canceled,
                "enqueued": enqueue,
                "def_hash": created["def_hash"],
                "total_rows": result.total_rows,
                "invalid": len(result.errors),
                "errors": result.errors[:MAX_IMPORT_ERRORS_RETURNED],
                "errors_truncated": max(0, len(result.errors) - MAX_IMPORT_ERRORS_RETURNED),
            },
        )

    def _api_batch_action(
        self, batch_id: str, action: str
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            if action == "retry-failed":
                return self._json(200, {"retried": store.retry_failed(batch_id=batch_id)})
            if action == "cancel":
                return self._json(200, {"canceled": store.cancel_batch(batch_id)})
            try:
                deleted = store.delete_batch(batch_id)
            except ValueError as exc:
                raise ApiError(409, str(exc)) from exc
            return self._json(200, {"deleted": deleted, "batch_id": batch_id})

    def _api_job_action(
        self, job_id: int, action: str
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            job = store.get_job(job_id)
            if job is None:
                raise ApiError(404, f"iş bulunamadı: {job_id}")
            if action == "retry":
                if not store.retry_job(job_id):
                    raise ApiError(409, "yalnız failed/canceled işler yeniden denenebilir")
                return self._json(200, {"ok": True, "job_id": job_id, "status": "pending"})
            if not store.cancel_job(job_id):
                raise ApiError(409, "yalnız bekleyen (pending) işler iptal edilebilir")
            return self._json(200, {"ok": True, "job_id": job_id, "status": "canceled"})

    def _api_queue_retry_failed(self) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            return self._json(200, {"retried": store.retry_failed()})


# ------------------------------------------------------------------ HTTP sunucusu


class _AdminHandler(BaseHTTPRequestHandler):
    """İnce HTTP sarmalayıcısı: gövdeyi okur, ``AdminApp.handle``'a devreder."""

    server_version = "evo-admin-w6/1"
    protocol_version = "HTTP/1.1"

    def _dispatch(self, method: str) -> None:
        app: AdminApp = self.server.app  # type: ignore[attr-defined]
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            body = '{"error":"gövde 32 MB sınırını aşıyor"}\n'.encode()
            self._send(413, body, "application/json; charset=utf-8", {"Connection": "close"})
            return
        payload = self.rfile.read(length) if length > 0 else b""
        status, data, content_type, extra = app.handle(method, self.path, payload, dict(self.headers))
        self._send(status, data, content_type, extra)

    def _send(
        self, status: int, data: bytes, content_type: str, extra: dict[str, str]
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):  # pragma: no cover — istemci kapattı
            pass

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)


def create_server(
    app: AdminApp, host: str = "127.0.0.1", port: int = 8765, *, verbose: bool = False
) -> ThreadingHTTPServer:
    """``AdminApp`` için çok iş parçacıklı HTTP sunucusu kurar (``port=0`` → boş port)."""
    server = ThreadingHTTPServer((host, int(port)), _AdminHandler)
    server.daemon_threads = True
    server.app = app  # type: ignore[attr-defined]
    server.verbose = verbose  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m admin.server --queue … --port 8765``."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python -m admin.server",
        description="W6 yönetim paneli: kuyruk + senaryo listesi + değerlendirme (motor ayrı süreç).",
    )
    parser.add_argument("--queue", default=DEFAULT_QUEUE_PATH, help="kuyruk SQLite dosyası")
    parser.add_argument("--host", default="127.0.0.1", help="dinleme adresi (varsayılan 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port (varsayılan 8765)")
    parser.add_argument("--token", default=None, help="isteğe bağlı paylaşılan sır (X-Admin-Token/?token=)")
    parser.add_argument("--runs-root", default=None, help="koşum çıktı kökü (telemetri yedeği)")
    parser.add_argument("--stale-s", type=float, default=30.0, help="işçi kalp atışı bayat eşiği (sn)")
    parser.add_argument("--open", action="store_true", help="tarayıcıyı otomatik aç")
    parser.add_argument("--verbose", action="store_true", help="HTTP istek günlüğünü bas")
    args = parser.parse_args(argv)
    app = AdminApp(
        args.queue, runs_root=args.runs_root, token=args.token, stale_s=float(args.stale_s)
    )
    server = create_server(app, args.host, int(args.port), verbose=bool(args.verbose))
    host, port = server.server_address[0], server.server_address[1]
    url = f"http://{host}:{port}/"
    print("KOVAN 2.0 — Yönetim Paneli (W6)")
    print(f"  URL    : {url}" + ("  (token gerekli: ?token=… ya da X-Admin-Token)" if app.token else ""))
    print(f"  Kuyruk : {Path(app.queue_path).resolve()}")
    print(f"  Motor  : ayrı süreç → python -m engine.worker --queue {args.queue}")
    print("  Durdurmak için Ctrl+C")
    if args.open:
        webbrowser.open(url + (f"?token={quote(app.token)}" if app.token else ""))
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nPanel durduruldu.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
