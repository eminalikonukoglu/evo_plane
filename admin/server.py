"""W6 — Yönetim paneli sunucusu (``admin.server``) — motor süreçlerinden AYRI süreç.

Kullanım::

    python -m admin.server --queue artifacts/w6_queue/queue.sqlite3 --port 8765

Panel yalnız HTTP + tek sayfa HTML sunar; **uçuş koşmaz**. Engine süreçleri
(``python -m engine.worker``) aynı kuyruk dosyasından iş çeker. Tek ortak
nokta kuyruk dosyası (``engine.store.QueueStore``) ve koşum çıktı dizinidir.

Uçlar (hepsi JSON; CSV uçları ``text/csv``)::

    GET  /                                      → tek sayfa HTML (admin.assets)
    GET  /api/health                            → {"ok": true, ...}
    GET  /api/me                                → oturum kimliği + rol yetkileri (auth_mode, can_write, ...)
    POST /api/login                             → kullanıcı adı + parola → imzalı oturum çerezi (users modu)
    POST /api/logout                            → oturum çerezini siler (stateless imza; sunucu oturum tutmaz)
    GET  /api/defaults                          → varsayılan tanım paketi, eksenler, presetler, CSV kolonları
    GET  /api/state                             → kuyruk özeti + işçiler + partiler + son 10
                                                  denetim kaydı (``audit``)
    POST /api/batches/estimate                  → kombinasyon sayısı + süre tahmini  {mode, count, axes}
    POST /api/csv/export                        → üretilen senaryolar CSV (indirme)
    POST /api/batches/generate                  → parti oluştur (+ kuyruğa ekle)
    POST /api/batches/import                    → CSV metnini doğrula, parti oluştur
    GET  /api/batches/<id>/csv                  → partinin CSV'si (indirme)
    GET  /api/batches/<id>/evaluation           → metrics.evaluate özeti + satırlar + sebepler
                                                (+ infra_failures, weighted)
    GET  /api/batches/<id>/breakdown            → boyut/kova kırılımı (rüzgâr, kütle, arıza)
    GET  /api/compare?a=<id>&b=<id>             → iki parti değerlendirmesi + deltas (B − A)
    POST /api/batches/<id>/retry-failed         → failed/canceled işleri yeniden kuyruğa al
    POST /api/batches/<id>/cancel               → bekleyen işleri iptal et
    POST /api/batches/<id>/delete               → partiyi sil (çalışan iş yoksa)
    GET  /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=
    GET  /api/jobs?status=&outcome=&search=&batch_id=&limit=&offset=
                                                → iş listesi + filtreye uyan ``total``
    GET  /api/audit?limit=                      → denetim kayıtları (en yeni önce)
    GET  /api/jobs/<id>                         → iş detayı (senaryo + flight_summary)
    GET  /api/jobs/<id>/telemetry               → 100 Hz CSV (seyreltilmiş, en çok 500 satır;
                                                  .csv ya da .csv.gz)
    POST /api/jobs/<id>/retry | /cancel         → cancel: pending → canceled,
                                                  running → cancel_requested (kooperatif)
    POST /api/queue/retry-failed                → tüm hatalı/iptalleri yeniden kuyruğa al

Güvenlik / kimlik doğrulama modları:

* **open** — ne ``--users-file`` ne ``--token`` verilmiş: eski açık localhost davranışı.
* **token** — yalnız ``--token``: tüm uçlar ``X-Admin-Token`` başlığı ya da ``?token=`` ister.
* **users** — ``--users-file``: ``GET /``, ``GET /api/health``, ``POST /api/login`` ve
  ``POST /api/logout`` dışındaki uçlar ``evo_admin_session`` çerezi ister; ``--token``
  ayrıca verilmişse token da kabul edilir ve admin sayılır. Roller: ``viewer``
  (salt okuma), ``operator`` (yazma; silme hariç), ``admin`` (hepsi). Yetki tablosu
  ``_ROLE_POLICY`` içindedir. ``admin/auth.py`` kullanıcı dosyası + çerez imzasını yönetir.

TLS: ``create_server(..., ssl_certfile=..., ssl_keyfile=...)`` sertifika + anahtar
birlikte verilirse TLS 1.2+ ile sarar ve çerezleri ``Secure`` işaretler. Telemetri
yolu ``safe_name`` ile kısıtlanır; gövde boyutu 32 MB ile sınırlıdır.

Sahiplik: A1 (W6 genişletmesi) — yalnız ``admin/`` klasörüne yazar.
"""

from __future__ import annotations

import argparse
import copy
import csv
import gzip
import json
import math
import re
import ssl
import sys
import time
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from admin.assets import ADMIN_HTML
from admin.auth import (
    SESSION_COOKIE,
    cookie_header,
    get_cookie,
    list_users,
    load_users_file,
    make_session_cookie,
    read_session_cookie,
    role_allows,
    verify_credentials,
)
from admin.evaluation import DIMENSIONS, compare_evaluations
from engine.store import (
    DEFAULT_OPTIONS,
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
#: Değerlendirme yanıtındaki ``rows`` sayfası: varsayılan ve en çok satır.
EVALUATION_PAGE_DEFAULT: int = 500
EVALUATION_PAGE_MAX: int = 5000
#: ``/api/batches/<id>/jobs`` sayfalama sınırları.
BATCH_JOBS_DEFAULT_LIMIT: int = 200
BATCH_JOBS_MAX_LIMIT: int = 2000
#: ``/api/audit`` kayıt sayısı sınırları.
AUDIT_DEFAULT_LIMIT: int = 50
AUDIT_MAX_LIMIT: int = 500
#: ``/api/state`` içine konan son denetim kaydı sayısı.
STATE_AUDIT_LIMIT: int = 10
#: Ölçülen Tier-1 hızı (5 işçi, zincir 6/7): ≈0,44 uçuş/sn — süre tahmini için.
DEFAULT_FLIGHTS_PER_SECOND: float = 0.44
#: CSV içe aktarımında API yanıtına konacak en çok hata satırı.
MAX_IMPORT_ERRORS_RETURNED: int = 200
#: Varsayılan tanım paketi preset etiketi (``__default__``).
DEFAULT_DEF_LABEL: str = "Varsayılan (AircraftDefinition.example + DEFAULT_AUTOPILOT_DEF)"
#: Tanım paketi keşfinde incelenecek en çok aday dosya.
DEF_DISCOVERY_MAX_CANDIDATES: int = 40
#: ``/api/defaults.def_presets`` içinde dönecek en çok keşfedilmiş paket.
DEF_DISCOVERY_MAX_PRESETS: int = 20
#: ``options_override`` için izinli anahtarlar.
_OPTION_OVERRIDE_KEYS: tuple[str, ...] = ("use_twin_commands", "cruise_speedup")

_PROFILES: tuple[str, ...] = ("takeoff", "climb", "cruise", "approach", "landing", "full_mission")

#: Eski token modunun 401 iletisi (mevcut davranış / testler için aynen korunur).
_LEGACY_AUTH_ERROR: str = "yetkisiz: X-Admin-Token başlığı ya da ?token= gerekli"
#: Kullanıcı modunda kimlik gerektirmeyen uçlar (HTML iskeleti veri içermez).
_PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/"),
        ("GET", "/api/health"),
        ("POST", "/api/login"),
        ("POST", "/api/logout"),
    }
)
#: Rol tabanlı uç politikası: (yol deseni, HTTP metotları, gereken en düşük rol).
#: Tüm GET uçları viewer'a açıktır; burada eşleşmeyen GET dışı metotlar operator sayılır.
_ROLE_POLICY: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (re.compile(r"^/api/batches/[^/]+/delete$"), frozenset({"POST"}), "admin"),
    (
        re.compile(r"^/api/batches/(?:generate|import|estimate)$"),
        frozenset({"POST"}),
        "operator",
    ),
    (re.compile(r"^/api/csv/export$"), frozenset({"POST"}), "operator"),
    (
        re.compile(r"^/api/batches/[^/]+/(?:retry-failed|cancel)$"),
        frozenset({"POST"}),
        "operator",
    ),
    (re.compile(r"^/api/jobs/\d+/(?:retry|cancel)$"), frozenset({"POST"}), "operator"),
    (re.compile(r"^/api/queue/retry-failed$"), frozenset({"POST"}), "operator"),
)


def _required_role(method: str, path: str) -> str:
    """İstek için gereken en düşük rolü ``_ROLE_POLICY`` tablosundan çıkarır."""
    if method == "GET":
        return "viewer"
    for pattern, methods, need in _ROLE_POLICY:
        if method in methods and pattern.fullmatch(path):
            return need
    return "operator"


def _role_denial(role: str, method: str, path: str) -> tuple[int, dict[str, str]] | None:
    """Rol yetmiyorsa ``(403, gövde)``, yetiyorsa ``None`` döner."""
    if role == "viewer" and method != "GET":
        return 403, {"error": "bu işlem için yetki yok (rol: viewer)"}
    need = _required_role(method, path)
    if role_allows(role, need):
        return None
    if need == "admin":
        return 403, {"error": "bu işlem için admin rolü gerekli"}
    return 403, {"error": f"bu işlem için yetki yok (rol: {role})"}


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


def _request_actor(headers: dict[str, str] | None) -> str:
    """``X-Admin-Actor`` başlığından denetim aktörünü çıkarır (boşsa ``"admin"``).

    Başlık adı büyük/küçük harf duyarsızdır; değerin baştaki/sondaki boşlukları
    kırpılır ve en çok 60 karakter tutulur.
    """
    for key, value in (headers or {}).items():
        if str(key).lower() == "x-admin-actor":
            actor = str(value or "").strip()[:60]
            if actor:
                return actor
            break
    return "admin"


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


def _requested_def_key(payload: dict[str, Any]) -> str | None:
    """İstek gövdesindeki ``def_key`` değerini metne çevirir (boşsa ``None``)."""
    raw_key = payload.get("def_key")
    if raw_key is None:
        return None
    key = raw_key.strip() if isinstance(raw_key, str) else str(raw_key).strip()
    return key or None


def _apply_options_override(bundle: dict[str, Any], override: Any) -> dict[str, Any]:
    """``options_override`` alanını paketin kopyası üzerine uygular ve doğrular.

    İzinli anahtarlar: ``use_twin_commands`` (bool) ve ``cruise_speedup``
    (pozitif sayı). Orijinal paket mutate edilmez.
    """
    if override is None:
        return bundle
    if not isinstance(override, dict):
        raise ApiError(400, "options_override bir nesne (sözlük) olmalı")
    updated = copy.deepcopy(bundle)
    options_in = updated.get("options")
    options: dict[str, Any] = dict(options_in) if isinstance(options_in, dict) else {}
    for key, value in override.items():
        if key not in _OPTION_OVERRIDE_KEYS:
            raise ApiError(
                400,
                f"options_override: bilinmeyen seçenek: {key!r} "
                f"(izinli: {list(_OPTION_OVERRIDE_KEYS)})",
            )
        if key == "use_twin_commands":
            if not isinstance(value, bool):
                raise ApiError(400, "options_override.use_twin_commands boolean olmalı")
            options[key] = value
        else:
            speedup = (
                None
                if isinstance(value, bool) or not isinstance(value, (int, float))
                else float(value)
            )
            if speedup is None or not math.isfinite(speedup) or speedup <= 0.0:
                raise ApiError(400, "options_override.cruise_speedup pozitif sayı olmalı")
            options[key] = speedup
    updated["options"] = options
    try:
        return normalize_def_bundle(updated)
    except (ValueError, TypeError) as exc:
        raise ApiError(400, f"options_override geçersiz: {exc}") from exc


def _bundle_generation(autopilot_def: dict[str, Any]) -> int | None:
    """``autopilot_def.generation`` değerini ``int`` ya da ``None`` yapar."""
    generation = autopilot_def.get("generation")
    if isinstance(generation, bool):
        return None
    if isinstance(generation, int):
        return generation
    if isinstance(generation, float) and math.isfinite(generation) and generation.is_integer():
        return int(generation)
    return None


def _bundle_aircraft_id(bundle: dict[str, Any]) -> str:
    """Paketin ``aircraft_def.aircraft_id`` değerini metin olarak döndürür."""
    aircraft_def = bundle.get("aircraft_def")
    if isinstance(aircraft_def, dict):
        aircraft_id = aircraft_def.get("aircraft_id")
        if aircraft_id is not None:
            return str(aircraft_id)
    return ""


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """UTF-8 JSON dosyasını sözlük olarak okur (geçersizse ``None``)."""
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _preset_entry(
    *,
    def_key: str,
    label: str,
    bundle: dict[str, Any],
    source: str,
) -> dict[str, Any]:
    """Keşfedilen bir tanım paketini preset sözlüğüne dönüştürür."""
    autopilot_def = bundle["autopilot_def"]
    return {
        "def_key": def_key,
        "label": label,
        "options": dict(bundle["options"]),
        "autopilot_name": autopilot_def.get("name"),
        "generation": _bundle_generation(autopilot_def),
        "aircraft_id": _bundle_aircraft_id(bundle),
        "source": source,
        "bundle": bundle,
        "def_hash": def_bundle_hash(bundle),
    }


def _discover_def_presets(
    defs_root: Path, default_aircraft_def: dict[str, Any]
) -> list[dict[str, Any]]:
    """``defs_root`` altındaki ``autopilot_def.json`` adaylarını presetlere çevirir."""
    root = Path(defs_root)
    if not root.is_dir():
        return []
    try:
        ap_files = sorted(root.rglob("autopilot_def.json"))
    except OSError:  # pragma: no cover — okunamayan dizin
        return []
    entries: list[dict[str, Any]] = []
    examined = 0
    for ap_path in ap_files:
        if examined >= DEF_DISCOVERY_MAX_CANDIDATES or len(entries) >= DEF_DISCOVERY_MAX_PRESETS:
            break
        if not ap_path.is_file():
            continue
        parent = ap_path.parent
        sibling = parent / "aircraft_def.json"
        if not (parent.name.endswith("_run") or sibling.is_file()):
            continue
        examined += 1
        autopilot_def = _read_json_object(ap_path)
        if autopilot_def is None:
            continue
        if sibling.is_file():
            aircraft_def = _read_json_object(sibling)
            if aircraft_def is None:
                continue
        else:
            aircraft_def = default_aircraft_def
        try:
            bundle = normalize_def_bundle(
                {
                    "aircraft_def": aircraft_def,
                    "autopilot_def": autopilot_def,
                    "options": dict(DEFAULT_OPTIONS),
                }
            )
        except (TypeError, ValueError):
            continue
        try:
            rel_dir = parent.relative_to(root).as_posix()
            rel_file = ap_path.relative_to(root).as_posix()
        except ValueError:  # pragma: no cover — rglob altında her zaman göreli
            rel_dir = parent.name
            rel_file = f"{parent.name}/{ap_path.name}"
        if not rel_dir or rel_dir == ".":
            rel_dir = rel_file
        entries.append(
            {
                "parent_name": parent.name,
                "rel_dir": rel_dir,
                "rel_file": rel_file,
                "bundle": bundle,
            }
        )
    name_counts = Counter(str(entry["parent_name"]) for entry in entries)
    used_keys: set[str] = {"__default__"}
    presets: list[dict[str, Any]] = []
    for entry in entries:
        parent_name = str(entry["parent_name"])
        if name_counts[parent_name] == 1 and parent_name not in used_keys:
            def_key = parent_name
        elif entry["rel_dir"] not in used_keys:
            def_key = str(entry["rel_dir"])
        elif entry["rel_file"] not in used_keys:
            def_key = str(entry["rel_file"])
        else:
            suffix = 2
            while f"{entry['rel_file']}#{suffix}" in used_keys:
                suffix += 1
            def_key = f"{entry['rel_file']}#{suffix}"
        used_keys.add(def_key)
        bundle = entry["bundle"]
        autopilot_def = bundle["autopilot_def"]
        presets.append(
            _preset_entry(
                def_key=def_key,
                label=(
                    f"{parent_name}: {autopilot_def.get('name')} "
                    f"(gen {_bundle_generation(autopilot_def)})"
                ),
                bundle=bundle,
                source=str(entry["rel_dir"]),
            )
        )
    presets.sort(key=lambda item: str(item["def_key"]))
    return presets[:DEF_DISCOVERY_MAX_PRESETS]


def discover_def_bundles(app: AdminApp) -> list[dict[str, Any]]:
    """Panelin kullanabileceği tanım paketlerini listeler.

    İlk eleman her zaman ``def_key="__default__"`` (kuyruğun varsayılan paketi)
    olur; ardından ``app.defs_root`` altındaki ``autopilot_def.json`` dosyaları
    (ebeveyn adı ``*_run`` ile biten ya da yanında ``aircraft_def.json`` olan)
    ``def_key``'e göre sıralanır.
    """
    with app.store() as store:
        stored_default = store.get_default_def()
    default_bundle = normalize_def_bundle(stored_default or default_def_bundle())
    presets: list[dict[str, Any]] = [
        _preset_entry(
            def_key="__default__",
            label=DEFAULT_DEF_LABEL,
            bundle=default_bundle,
            source="default",
        )
    ]
    if app.defs_root is not None:
        default_aircraft = default_def_bundle()["aircraft_def"]
        presets.extend(_discover_def_presets(Path(app.defs_root), default_aircraft))
    return presets


class AdminApp:
    """Panelin çekirdek mantığı: HTTP'den bağımsız ``handle`` + yardımcı uçlar.

    Args:
        queue_path: Kuyruk SQLite dosyası (yoksa oluşturulur, varsayılan tanım yazılır).
        runs_root: Koşum çıktı kökü (telemetri yedeği için; isteğe bağlı).
        defs_root: Tanım paketleri kökü (``autopilot_def.json`` taraması;
            varsayılan ``"artifacts"``, ``None`` → yalnız ``__default__``).
        token: İsteğe bağlı paylaşılan sır (X-Admin-Token / ?token=).
        stale_s: İşçi kalp atışı bayat eşiği (saniye).
        flights_per_second: Süre tahmini için ölçülen hız (uçuş/sn).
        users_file: Kullanıcı JSON dosyası (``admin.auth``). Verilirse kimlik doğrulama
            ``users`` moduna geçer; dosya yok/bozuksa açılışta hata fırlatır.
        session_hours: ``users`` modunda oturum çerezinin ömrü (saat).
    """

    def __init__(
        self,
        queue_path: str | Path,
        *,
        runs_root: str | Path | None = None,
        defs_root: str | Path | None = "artifacts",
        token: str | None = None,
        stale_s: float = 30.0,
        flights_per_second: float = DEFAULT_FLIGHTS_PER_SECOND,
        users_file: str | Path | None = None,
        session_hours: float = 12.0,
    ) -> None:
        self.queue_path = Path(queue_path)
        self.runs_root = Path(runs_root) if runs_root else None
        self.defs_root: Path | None = Path(defs_root) if defs_root not in (None, "") else None
        self.token = token or None
        self.stale_s = float(stale_s)
        self.flights_per_second = float(flights_per_second)
        self.ssl_enabled = False
        self.users_file = Path(users_file) if users_file not in (None, "") else None
        self.session_hours = float(session_hours)
        if not math.isfinite(self.session_hours) or self.session_hours <= 0:
            raise ValueError("session_hours pozitif ve sonlu olmalı")
        if self.users_file is not None:
            self.auth_mode = "users"
            load_users_file(self.users_file)
        elif self.token:
            self.auth_mode = "token"
        else:
            self.auth_mode = "open"
        with self.store() as store:
            if store.get_default_def() is None:
                store.set_default_def(default_def_bundle())

    def store(self) -> QueueStore:
        """Kuyruk deposuna yeni bağlantı açar (istek başına)."""
        return QueueStore(self.queue_path)

    def discover_def_bundles(self) -> list[dict[str, Any]]:
        """Panelin tanım paketi presetleri (``discover_def_bundles(self)``)."""
        return discover_def_bundles(self)

    # ------------------------------------------------------------ HTTP girişi
    def handle(
        self, method: str, raw_path: str, body: bytes = b"", headers: dict[str, str] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Tek HTTP isteğini işler → ``(durum, gövde, içerik_tipi, ek_başlıklar)``."""
        parsed = urlsplit(raw_path)
        path = parsed.path
        query = parse_qs(parsed.query)
        method = method.upper()
        headers = headers or {}
        # Kimlik doğrulama + rol kontrolü yönlendirmeden ÖNCE yapılır.
        # Public uçlar yalnız users modunda kimliksiz erişilebilir; token/open modları
        # eski davranışını korur (token modunda / ve /api/health dahil her uç token ister).
        public = self.auth_mode == "users" and (method, path) in _PUBLIC_ROUTES
        identity = self._authenticate(query, headers)
        if not public:
            if identity is None:
                if self.auth_mode == "users":
                    return self._json(
                        401, {"error": "yetkisiz: giriş gerekli", "auth_required": True}
                    )
                return self._json(401, {"error": _LEGACY_AUTH_ERROR})
            denial = _role_denial(identity["role"], method, path)
            if denial is not None:
                return self._json(denial[0], denial[1])
        actor = identity["username"] if identity is not None else _request_actor(headers)
        try:
            if method == "GET" and path == "/":
                return self._page()
            if method == "GET" and path == "/api/health":
                return self._json(200, {"ok": True, "schema": ADMIN_SCHEMA, "time": time.time()})
            if method == "GET" and path == "/api/me":
                if identity is None:  # savunma: public olmayan yolda kimlik zorunlu
                    return self._json(
                        401, {"error": "yetkisiz: giriş gerekli", "auth_required": True}
                    )
                return self._api_me(identity)
            if method == "POST" and path == "/api/login":
                return self._api_login(self._json_body(body))
            if method == "POST" and path == "/api/logout":
                return self._api_logout(identity)
            if method == "GET" and path == "/api/defaults":
                return self._api_defaults()
            if method == "GET" and path == "/api/state":
                return self._api_state()
            if method == "GET" and path == "/api/audit":
                return self._api_audit(query)
            if method == "POST" and path == "/api/batches/estimate":
                return self._api_estimate(self._json_body(body))
            if method == "POST" and path == "/api/csv/export":
                return self._api_csv_export(self._json_body(body))
            if method == "POST" and path == "/api/batches/generate":
                return self._api_generate(self._json_body(body), actor)
            if method == "POST" and path == "/api/batches/import":
                return self._api_import(self._json_body(body), actor)
            if method == "POST" and path == "/api/queue/retry-failed":
                return self._api_queue_retry_failed(actor)
            if method == "GET" and path == "/api/batches":
                with self.store() as store:
                    return self._json(200, {"batches": store.list_batches()})
            if method == "GET" and path == "/api/compare":
                return self._api_compare(query)
            if method == "GET" and path == "/api/jobs":
                return self._api_jobs(query)
            match = re.fullmatch(r"/api/batches/([^/]+)/csv", path)
            if match and method == "GET":
                return self._api_batch_csv(unquote(match.group(1)))
            match = re.fullmatch(r"/api/batches/([^/]+)/evaluation", path)
            if match and method == "GET":
                return self._api_evaluation(unquote(match.group(1)), query)
            match = re.fullmatch(r"/api/batches/([^/]+)/jobs", path)
            if match and method == "GET":
                return self._api_batch_jobs(unquote(match.group(1)), query)
            match = re.fullmatch(r"/api/batches/([^/]+)/breakdown", path)
            if match and method == "GET":
                return self._api_breakdown(unquote(match.group(1)))
            match = re.fullmatch(r"/api/batches/([^/]+)/(retry-failed|cancel|delete)", path)
            if match and method == "POST":
                return self._api_batch_action(unquote(match.group(1)), match.group(2), actor)
            match = re.fullmatch(r"/api/jobs/(\d+)/telemetry", path)
            if match and method == "GET":
                return self._api_telemetry(int(match.group(1)))
            match = re.fullmatch(r"/api/jobs/(\d+)/(retry|cancel)", path)
            if match and method == "POST":
                return self._api_job_action(int(match.group(1)), match.group(2), actor)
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

    def _token_matches(self, query: dict[str, list[str]], headers: dict[str, str]) -> bool:
        """``X-Admin-Token`` başlığı ya da ``?token=`` paylaşılan sırla eşleşiyor mu?"""
        if not self.token:
            return False
        for key, value in headers.items():
            if key.lower() == "x-admin-token":
                if value == self.token:
                    return True
                break
        return (query.get("token") or [None])[0] == self.token

    def _authenticate(
        self, query: dict[str, list[str]], headers: dict[str, str]
    ) -> dict[str, str] | None:
        """İstek kimliğini çıkarır → ``{"username", "role", "via"}`` ya da ``None``.

        * ``users`` modu: geçerli token → ``token/admin``; geçerli oturum çerezi →
          çerezdeki kullanıcı/rol. ``X-Admin-Actor`` bu modda yok sayılır.
        * ``token`` modu: eski davranış; token yoksa ``None``, aktör ``X-Admin-Actor``
          ya da ``"admin"``.
        * ``open`` modu: her istek admin; aktör ``X-Admin-Actor`` ya da ``"admin"``.
        """
        if self.auth_mode == "users":
            if self.token and self._token_matches(query, headers):
                return {"username": "token", "role": "admin", "via": "token"}
            cookie_value = get_cookie(headers, SESSION_COOKIE)
            if cookie_value and self.users_file is not None:
                try:
                    data = load_users_file(self.users_file)
                except (OSError, ValueError):
                    return None
                session = read_session_cookie(data["session_secret"], cookie_value)
                if session is not None:
                    return {
                        "username": session["username"],
                        "role": session["role"],
                        "via": "session",
                    }
            return None
        if self.auth_mode == "token":
            if not self._token_matches(query, headers):
                return None
            return {"username": _request_actor(headers), "role": "admin", "via": "token"}
        return {"username": _request_actor(headers), "role": "admin", "via": "open"}

    def _authorized(self, query: dict[str, list[str]], headers: dict[str, str]) -> bool:
        """Geriye uyumluluk sarmalayıcısı: istek kimliği çıkarılabiliyor mu?"""
        return self._authenticate(query, headers) is not None

    # ------------------------------------------------------------ kimlik uçları
    def _api_me(self, identity: dict[str, str]) -> tuple[int, bytes, str, dict[str, str]]:
        """Oturum kimliği + rol yetkileri (UI giriş katmanı ve rol duyarlılığı için)."""
        role = identity["role"]
        return self._json(
            200,
            {
                "auth_mode": self.auth_mode,
                "username": identity["username"],
                "role": role,
                "can_write": role_allows(role, "operator"),
                "can_delete": role_allows(role, "admin"),
                "can_admin": role_allows(role, "admin"),
            },
        )

    def _api_login(self, payload: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        """Kullanıcı adı + parola doğrular, imzalı oturum çerezini ``Set-Cookie`` ile döner."""
        if self.auth_mode != "users" or self.users_file is None:
            raise ApiError(400, "kullanıcı girişi bu sunucuda etkin değil (açık/token modu)")
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ApiError(401, "kullanıcı adı veya parola hatalı")
        try:
            role = verify_credentials(self.users_file, username, password)
            if role is None:
                raise ApiError(401, "kullanıcı adı veya parola hatalı")
            data = load_users_file(self.users_file)
        except ApiError:
            raise
        except (OSError, ValueError) as exc:
            raise ApiError(503, "kullanıcı dosyası okunamadı; yöneticiye başvurun") from exc
        cookie_value = make_session_cookie(
            data["session_secret"], username, role, hours=self.session_hours
        )
        session_cookie = cookie_header(
            SESSION_COOKIE,
            cookie_value,
            max_age_s=round(self.session_hours * 3600.0),
            secure=self.ssl_enabled,
        )
        with self.store() as store:
            store.add_audit(username, "auth.login", target="-", detail="giriş")
        status, raw, content_type, _ = self._json(
            200, {"ok": True, "username": username, "role": role}
        )
        return status, raw, content_type, {"Set-Cookie": session_cookie}

    def _api_logout(
        self, identity: dict[str, str] | None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Çerezi siler (``Max-Age=0``); imza istemcide olduğundan sunucuda oturum tutulmaz."""
        if self.auth_mode == "users" and identity is not None:
            with self.store() as store:
                store.add_audit(identity["username"], "auth.logout", target="-", detail="çıkış")
        clear_cookie = cookie_header(
            SESSION_COOKIE, "", max_age_s=0, secure=self.ssl_enabled
        )
        status, raw, content_type, _ = self._json(200, {"ok": True})
        return status, raw, content_type, {"Set-Cookie": clear_cookie}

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
        # users modunda GET / herkese açıktır; paylaşılan token HTML'e GÖMÜLMEZ
        # (aksi halde girişsiz ziyaretçi token'ı okuyup admin olabilirdi). Token'lı
        # istemciler başlık/query ile çalışır; tarayıcı oturum çerezini kullanır.
        embed_token = (self.token or "") if self.auth_mode != "users" else ""
        safe_token = embed_token.replace("\\", "\\\\").replace('"', '\\"')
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
        def_presets = [
            {key: value for key, value in preset.items() if key != "bundle"}
            for preset in discover_def_bundles(self)
        ]
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "bundle": bundle,
                "def_hash": def_bundle_hash(bundle),
                "def_presets": def_presets,
                "defs_root": str(self.defs_root) if self.defs_root is not None else None,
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
            audit = store.list_audit(limit=STATE_AUDIT_LIMIT)
            default_def = store.get_default_def() or default_def_bundle()
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "now": now,
                "queue": stats,
                "workers": workers,
                "batches": batches,
                "audit": audit,
                "default_def": {
                    "def_hash": def_bundle_hash(default_def),
                    "options": default_def["options"],
                    "autopilot_def": default_def["autopilot_def"],
                    "aircraft_id": default_def["aircraft_def"].get("aircraft_id"),
                },
                "server": {
                    "runs_root": str(self.runs_root) if self.runs_root is not None else None,
                    "token_required": bool(self.token),
                    "auth_mode": self.auth_mode,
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
            total = store.count_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search
            )
        return self._json(
            200,
            {"jobs": jobs, "total": total, "limit": limit, "offset": offset, "count": len(jobs)},
        )

    def _api_batch_jobs(
        self, batch_id: str, query: dict[str, list[str]]
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Partinin işleri: filtre + sıralama + sayfalama; ``total`` filtre toplamıdır."""
        status = (query.get("status") or [""])[0] or None
        outcome = (query.get("outcome") or [""])[0] or None
        search = (query.get("search") or [""])[0] or None
        limit_raw = _coerce_int(
            (query.get("limit") or [str(BATCH_JOBS_DEFAULT_LIMIT)])[0],
            "limit",
            BATCH_JOBS_DEFAULT_LIMIT,
        )
        offset_raw = _coerce_int((query.get("offset") or ["0"])[0], "offset", 0)
        limit = BATCH_JOBS_DEFAULT_LIMIT if limit_raw is None else limit_raw
        offset = 0 if offset_raw is None else offset_raw
        order = str((query.get("order") or ["asc"])[0] or "asc")
        if not 1 <= limit <= BATCH_JOBS_MAX_LIMIT:
            raise ApiError(400, "limit 1..2000 aralığında olmalı")
        if offset < 0:
            raise ApiError(400, "offset negatif olamaz")
        if order not in ("asc", "desc"):
            raise ApiError(400, "order 'asc' ya da 'desc' olmalı")
        if status is not None and status not in JOB_STATUSES:
            raise ApiError(400, f"bilinmeyen durum: {status!r}")
        if outcome is not None and outcome not in JOB_OUTCOMES:
            raise ApiError(400, f"bilinmeyen outcome: {outcome!r}")
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            jobs = store.list_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                limit=limit, offset=offset, order=order,
            )
            total = store.count_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search
            )
        return self._json(
            200,
            {
                "batch_id": batch_id,
                "jobs": jobs,
                "total": total,
                "limit": limit,
                "offset": offset,
                "order": order,
            },
        )

    def _api_audit(self, query: dict[str, list[str]]) -> tuple[int, bytes, str, dict[str, str]]:
        """Denetim kayıtları (en yeni önce); ``limit`` 1..500 (varsayılan 50)."""
        limit_raw = _coerce_int(
            (query.get("limit") or [str(AUDIT_DEFAULT_LIMIT)])[0],
            "limit",
            AUDIT_DEFAULT_LIMIT,
        )
        limit = AUDIT_DEFAULT_LIMIT if limit_raw is None else limit_raw
        if not 1 <= limit <= AUDIT_MAX_LIMIT:
            raise ApiError(400, "limit 1..500 aralığında olmalı")
        with self.store() as store:
            entries = store.list_audit(limit=limit)
        return self._json(200, {"entries": entries})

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

    def _compute_evaluation(
        self, batch_id: str, *, rows_limit: int = EVALUATION_PAGE_DEFAULT, rows_offset: int = 0
    ) -> dict[str, Any]:
        """Partinin değerlendirme yanıtını SQL agregasyonlarıyla hesaplar (parti yoksa 404).

        Tüm iş satırları belleğe yüklenmez: sayaçlar/outcome/``infra_failures``/
        ``max_g``/ağırlıklı toplamlar SQL tarafında (``evaluation_aggregates``),
        başarısızlık sebepleri ``json_each`` ile (``failure_reason_counts``)
        hesaplanır. Yalnız ``done`` özetleri (``metrics.evaluate`` için zorunlu),
        senaryo haritası (RCA bağlamı için tüm işlerin senaryosu) ve istenen
        ``rows`` sayfası (``rows_limit`` / ``rows_offset``, SQL ``LIMIT/OFFSET``)
        okunur. ``rows_total`` partideki tüm iş sayısıdır (``counts.total``);
        ``rows_truncated`` sayfadan sonra iş kalıp kalmadığını gösterir.
        """
        with self.store() as store:
            batch = store.get_batch(batch_id)
            if batch is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            agg = store.evaluation_aggregates(batch_id)
            if agg is None:  # savunma: parti az önce bulundu
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            summaries = store.done_summaries(batch_id)
            # Senaryo haritası yalnız RCA bağlamı (metrics.evaluate) için gerekli;
            # tamamlanmış iş yoksa tüm senaryo JSON'larını çözmeye gerek yok.
            scenarios = store.scenario_map(batch_id) if summaries else {}
            page = store.list_jobs(
                batch_id=batch_id, limit=rows_limit, offset=rows_offset, order="asc"
            )
            reasons = store.failure_reason_counts(batch_id, limit=20)
        evaluated = len(summaries)
        metrics_payload: dict[str, Any] | None = None
        if summaries:
            from metrics.engine import evaluate  # tembel: yalnız değerlendirmede

            try:
                metrics_payload = evaluate(summaries, 0, scenarios=scenarios)
            except ValueError as exc:
                metrics_payload = {"error": str(exc)}
        # Ağırlıklı metrikler SQL toplamlarından kurulur (ek satır yüklemesi yok);
        # ``weighted`` toplamları ``status='done' AND probability IS NOT NULL``
        # satırlardandır. Normal ``complete()`` işlerinde eski
        # ``weighted_metrics(summaries, {sid: p})`` çıktısıyla birebirdir; NULL/
        # eksik olasılık p=0 katkısı verir. Dejenere durumlarda (negatif olasılık,
        # aynı ``scenario_id``'li kopya satır, bool olasılık) bu bir agregat
        # hesabıdır: SQL negatif değeri toplama katar ve kopya satırları ayrı
        # sayar; satır-tabanlı eski hesap p'yi 0'a kırpar, senaryo kimliğiyle
        # tek değere indirgerdi.
        w_agg = agg["weighted"]
        w_success = float(w_agg["success"])
        w_partial = float(w_agg["partial"])
        w_failure = float(w_agg["failure"])
        mass = w_success + w_partial + w_failure
        if mass > 0.0:
            full_rate: float | None = w_success / mass
            partial_rate: float | None = w_partial / mass
            failure_rate: float | None = w_failure / mass
            max_g_mass = float(w_agg["max_g_mass"])
            avg_max_g: float | None = (
                float(w_agg["max_g_sum"]) / max_g_mass if max_g_mass > 0.0 else None
            )
        else:
            full_rate = None
            partial_rate = None
            failure_rate = None
            avg_max_g = None
        full_count = sum(1 for summary in summaries if summary.get("outcome") == "full_success")
        weighted = {
            "evaluated": evaluated,
            "probability_mass": mass,
            "full_success_rate": full_rate,
            "partial_success_rate": partial_rate,
            "failure_rate": failure_rate,
            "avg_max_g": avg_max_g,
            "unweighted_full_success_rate": (full_count / evaluated) if evaluated > 0 else None,
        }
        g_agg = agg["max_g"]
        max_g_stats = (
            None
            if g_agg is None
            else {"min": g_agg["min"], "mean": g_agg["mean"], "max": g_agg["max"]}
        )
        batch_public = {k: v for k, v in batch.items() if k != "def_bundle"}
        rows_total = int(agg["counts"]["total"])
        return {
            "schema": ADMIN_SCHEMA,
            "batch": batch_public,
            "counts": agg["counts"],
            "evaluated": evaluated,
            "ready": bool(summaries),
            "metrics": metrics_payload,
            "weighted": weighted,
            "infra_failures": int(agg["infra_failures"]),
            "outcomes": agg["outcomes"],
            "top_failure_reasons": reasons,
            "max_g": max_g_stats,
            "rows": page,
            "rows_total": rows_total,
            "rows_offset": rows_offset,
            "rows_limit": rows_limit,
            "rows_truncated": (rows_offset + len(page)) < rows_total,
        }

    def _api_evaluation(
        self, batch_id: str, query: dict[str, list[str]]
    ) -> tuple[int, bytes, str, dict[str, str]]:
        limit_raw = _coerce_int(
            (query.get("rows_limit") or [str(EVALUATION_PAGE_DEFAULT)])[0],
            "rows_limit",
            EVALUATION_PAGE_DEFAULT,
        )
        offset_raw = _coerce_int((query.get("rows_offset") or ["0"])[0], "rows_offset", 0)
        rows_limit = EVALUATION_PAGE_DEFAULT if limit_raw is None else limit_raw
        rows_offset = 0 if offset_raw is None else offset_raw
        if not 1 <= rows_limit <= EVALUATION_PAGE_MAX:
            raise ApiError(400, "rows_limit 1..5000 aralığında olmalı")
        if rows_offset < 0:
            raise ApiError(400, "rows_offset negatif olamaz")
        payload = self._compute_evaluation(
            batch_id, rows_limit=rows_limit, rows_offset=rows_offset
        )
        return self._json(200, payload)

    def _api_breakdown(self, batch_id: str) -> tuple[int, bytes, str, dict[str, str]]:
        """Boyut/kova kırılımı: SQL kovaları (``breakdown_aggregates``); satır yüklenmez."""
        with self.store() as store:
            batch = store.get_batch(batch_id)
            if batch is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            raw_dimensions = store.breakdown_aggregates(batch_id)
        if raw_dimensions is None:  # savunma: parti az önce bulundu
            raise ApiError(404, f"parti bulunamadı: {batch_id}")
        labels = dict(DIMENSIONS)
        dimensions: list[dict[str, Any]] = []
        for raw_dim in raw_dimensions:
            buckets: list[dict[str, Any]] = []
            for raw in raw_dim["buckets"]:
                evaluated = int(raw["evaluated"])
                full_success = int(raw["full_success"])
                max_g_count = int(raw["max_g_count"])
                weighted_done_mass = float(raw["weighted_done_mass"])
                weighted_success = float(raw["weighted_success"])
                buckets.append(
                    {
                        "key": raw["key"],
                        "n": int(raw["n"]),
                        "evaluated": evaluated,
                        "full_success": full_success,
                        "partial_success": int(raw["partial_success"]),
                        "failure": int(raw["failure"]),
                        "full_success_rate": (
                            (full_success / evaluated) if evaluated else None
                        ),
                        "avg_max_g": (
                            (float(raw["max_g_sum"]) / max_g_count)
                            if max_g_count
                            else None
                        ),
                        "probability_sum": float(raw["probability_sum"]),
                        "weighted_full_success_rate": (
                            (weighted_success / weighted_done_mass)
                            if weighted_done_mass > 0.0
                            else None
                        ),
                    }
                )
            dimensions.append(
                {
                    "dimension": raw_dim["dimension"],
                    "label": labels.get(raw_dim["dimension"], raw_dim["dimension"]),
                    "buckets": buckets,
                }
            )
        return self._json(200, {"batch_id": batch_id, "dimensions": dimensions})

    def _api_compare(self, query: dict[str, list[str]]) -> tuple[int, bytes, str, dict[str, str]]:
        a_id = ((query.get("a") or [""])[0] or "").strip()
        b_id = ((query.get("b") or [""])[0] or "").strip()
        if not a_id or not b_id:
            raise ApiError(400, "a ve b parti kimlikleri gerekli")
        # ``compare_evaluations`` yalnız batch/evaluated/metrics/max_g kullanır;
        # gereksiz 500 satırlık sayfa çekmemek için tek satırlık sayfa istenir
        # (404 davranışı ve diğer alanlar aynı kalır).
        ev_a = self._compute_evaluation(a_id, rows_limit=1)
        ev_b = self._compute_evaluation(b_id, rows_limit=1)
        return self._json(200, compare_evaluations(ev_a, ev_b))

    def _api_telemetry(self, job_id: int) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            job = store.get_job(job_id)
        if job is None:
            raise ApiError(404, f"iş bulunamadı: {job_id}")
        sid = safe_name(str(job["scenario_id"]))
        bases: list[Path] = []
        if job.get("run_dir"):
            bases.append(Path(str(job["run_dir"])))
        if self.runs_root is not None:
            bases.append(self.runs_root / safe_name(str(job["batch_id"])))
        candidates: list[Path] = []
        for base in bases:
            candidates.append(base / "telemetry" / f"{sid}.csv")
            candidates.append(base / "telemetry" / f"{sid}.csv.gz")
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise ApiError(
                404,
                "telemetri dosyası yok (motor --telemetry bayrağıyla koşulmamış olabilir)",
            )
        compressed = path.name.endswith(".gz")

        def _open_text() -> Any:
            if compressed:
                return gzip.open(path, "rt", encoding="utf-8", newline="")
            return path.open("r", encoding="utf-8", newline="")

        with _open_text() as handle:
            total = max(0, sum(1 for _ in handle) - 1)
        stride = max(1, (total + TELEMETRY_MAX_ROWS - 1) // TELEMETRY_MAX_ROWS)
        with _open_text() as handle:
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
             "job_id": job_id, "scenario_id": job["scenario_id"], "compressed": compressed},
        )

    # ------------------------------------------------------------ uçlar: yazma
    def _resolve_def(self, payload: dict[str, Any], store: QueueStore) -> dict[str, Any]:
        raw_def = payload.get("def")
        if raw_def is not None:
            try:
                bundle = normalize_def_bundle(raw_def)
            except (ValueError, TypeError) as exc:
                raise ApiError(400, f"def geçersiz: {exc}") from exc
        else:
            key = _requested_def_key(payload)
            if key is not None and key != "__default__":
                presets = discover_def_bundles(self)
                preset = next((item for item in presets if item["def_key"] == key), None)
                if preset is None:
                    available = [item["def_key"] for item in presets]
                    raise ApiError(400, f"bilinmeyen def_key: {key!r} (mevcut: {available})")
                bundle = preset["bundle"]
            else:
                bundle = store.get_default_def() or default_def_bundle()
        return _apply_options_override(bundle, payload.get("options_override"))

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

    def _api_generate(
        self, payload: dict[str, Any], actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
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
            batch_meta: dict[str, Any] = {"row_count": len(rows)}
            def_key = _requested_def_key(payload)
            if def_key is not None:
                batch_meta["def_key"] = def_key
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
                    batch_meta=batch_meta,
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = created["pending"]
            canceled = 0
            if not enqueue:
                canceled = store.cancel_batch(created["batch_id"])
                pending_out = max(0, created["pending"] - canceled)
            queue_note = "kuyruğa eklendi" if enqueue else "kuyruğa eklenmedi"
            store.add_audit(
                actor,
                "batch.generate",
                target=created["batch_id"],
                detail=(
                    f"{label} · {created['count']} senaryo · {queue_note} · "
                    f"reuse {created['reused']}"
                ),
            )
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

    def _api_import(
        self, payload: dict[str, Any], actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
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
            batch_meta: dict[str, Any] = {
                "total_rows": result.total_rows,
                "import_errors": len(result.errors),
            }
            def_key = _requested_def_key(payload)
            if def_key is not None:
                batch_meta["def_key"] = def_key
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
                    batch_meta=batch_meta,
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = created["pending"]
            canceled = 0
            if not enqueue:
                canceled = store.cancel_batch(created["batch_id"])
                pending_out = max(0, created["pending"] - canceled)
            store.add_audit(
                actor,
                "batch.import",
                target=created["batch_id"],
                detail=(
                    f"{label} · {created['count']} geçerli / {len(result.errors)} hatalı · "
                    f"reuse {created['reused']}"
                ),
            )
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
        self, batch_id: str, action: str, actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            if action == "retry-failed":
                retried = store.retry_failed(batch_id=batch_id)
                store.add_audit(
                    actor, "batch.retry-failed", target=batch_id, detail=f"{retried} iş"
                )
                return self._json(200, {"retried": retried})
            if action == "cancel":
                canceled = store.cancel_batch(batch_id)
                store.add_audit(
                    actor, "batch.cancel", target=batch_id, detail=f"{canceled} iş"
                )
                return self._json(200, {"canceled": canceled})
            try:
                deleted = store.delete_batch(batch_id)
            except ValueError as exc:
                raise ApiError(409, str(exc)) from exc
            store.add_audit(actor, "batch.delete", target=batch_id, detail=f"{deleted} iş")
            return self._json(200, {"deleted": deleted, "batch_id": batch_id})

    def _api_job_action(
        self, job_id: int, action: str, actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            job = store.get_job(job_id)
            if job is None:
                raise ApiError(404, f"iş bulunamadı: {job_id}")
            target = f"iş #{job_id}"
            if action == "retry":
                if not store.retry_job(job_id):
                    raise ApiError(409, "yalnız failed/canceled işler yeniden denenebilir")
                store.add_audit(actor, "job.retry", target=target, detail="pending")
                return self._json(200, {"ok": True, "job_id": job_id, "status": "pending"})
            result = store.request_cancel(job_id)
            if result is None:
                raise ApiError(409, "iş zaten bitmiş ya da iptal edilemez")
            store.add_audit(actor, "job.cancel", target=target, detail=result)
            return self._json(200, {"ok": True, "job_id": job_id, "status": result})

    def _api_queue_retry_failed(
        self, actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            retried = store.retry_failed()
            store.add_audit(actor, "queue.retry-failed", target="-", detail=f"{retried} iş")
            return self._json(200, {"retried": retried})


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

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)


def create_server(
    app: AdminApp,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    verbose: bool = False,
    ssl_certfile: str | Path | None = None,
    ssl_keyfile: str | Path | None = None,
) -> ThreadingHTTPServer:
    """``AdminApp`` için çok iş parçacıklı HTTP sunucusu kurar (``port=0`` → boş port).

    ``ssl_certfile`` ve ``ssl_keyfile`` birlikte verilirse TLS 1.2+ bağlamı oluşturulur,
    yuva sarılır ve ``app.ssl_enabled = True`` yapılır (çerezler ``Secure`` işaretlenir).
    Yalnız biri verilmişse ``ValueError`` fırlatılır.
    """
    if bool(ssl_certfile) != bool(ssl_keyfile):
        raise ValueError("TLS için --ssl-cert ve --ssl-key birlikte verilmeli")
    context: ssl.SSLContext | None = None
    if ssl_certfile and ssl_keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certfile=str(ssl_certfile), keyfile=str(ssl_keyfile))
    server = ThreadingHTTPServer((host, int(port)), _AdminHandler)
    server.daemon_threads = True
    server.app = app  # type: ignore[attr-defined]
    server.verbose = verbose  # type: ignore[attr-defined]
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    app.ssl_enabled = context is not None
    return server


def _auth_banner(app: AdminApp, user_count: int) -> str:
    """Başlangıç çıktısı için auth modu açıklaması."""
    if app.auth_mode == "users":
        text = f"kullanıcı girişi ({user_count} kullanıcı)"
        if app.token:
            text += " + token"
        return text
    if app.auth_mode == "token":
        return "token gerekli (X-Admin-Token / ?token=)"
    return "açık mod (kimlik doğrulama yok; yalnız localhost önerilir)"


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
    parser.add_argument(
        "--users-file",
        default=None,
        help="kullanıcı JSON dosyası (varsa kullanıcı adı + parola ile giriş istenir)",
    )
    parser.add_argument(
        "--session-hours",
        type=float,
        default=12.0,
        help="oturum çerezi geçerliliği (saat; varsayılan 12)",
    )
    parser.add_argument(
        "--ssl-cert",
        default=None,
        help="TLS sertifika dosyası (PEM; --ssl-key ile birlikte verilmeli)",
    )
    parser.add_argument(
        "--ssl-key",
        default=None,
        help="TLS özel anahtar dosyası (PEM; --ssl-cert ile birlikte verilmeli)",
    )
    parser.add_argument("--runs-root", default=None, help="koşum çıktı kökü (telemetri yedeği)")
    parser.add_argument(
        "--defs-root",
        default="artifacts",
        help="tanım paketleri kökü (autopilot_def.json taraması; varsayılan artifacts)",
    )
    parser.add_argument("--stale-s", type=float, default=30.0, help="işçi kalp atışı bayat eşiği (sn)")
    parser.add_argument("--open", action="store_true", help="tarayıcıyı otomatik aç")
    parser.add_argument("--verbose", action="store_true", help="HTTP istek günlüğünü bas")
    args = parser.parse_args(argv)
    try:
        app = AdminApp(
            args.queue,
            runs_root=args.runs_root,
            defs_root=args.defs_root,
            token=args.token,
            stale_s=float(args.stale_s),
            users_file=args.users_file,
            session_hours=float(args.session_hours),
        )
        user_count = (
            len(list_users(app.users_file))
            if app.auth_mode == "users" and app.users_file is not None
            else 0
        )
        server = create_server(
            app,
            args.host,
            int(args.port),
            verbose=bool(args.verbose),
            ssl_certfile=args.ssl_cert,
            ssl_keyfile=args.ssl_key,
        )
    except (ValueError, OSError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2
    host, port = server.server_address[0], server.server_address[1]
    scheme = "https" if app.ssl_enabled else "http"
    url = f"{scheme}://{host}:{port}/"
    print("KOVAN 2.0 — Yönetim Paneli (W6)")
    print(
        f"  URL    : {url}"
        + (
            "  (token gerekli: ?token=… ya da X-Admin-Token)"
            if app.auth_mode == "token"
            else ""
        )
    )
    print(f"  Yetki  : {_auth_banner(app, user_count)}")
    print(f"  Kuyruk : {Path(app.queue_path).resolve()}")
    print(f"  Motor  : ayrı süreç → python -m engine.worker --queue {args.queue}")
    print("  Durdurmak için Ctrl+C")
    if args.open:
        token_suffix = (
            f"?token={quote(app.token)}" if app.auth_mode == "token" and app.token else ""
        )
        webbrowser.open(url + token_suffix)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nPanel durduruldu.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
