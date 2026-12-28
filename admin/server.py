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
    GET  /api/batches/<id>/jobs?status=&outcome=&search=&limit=&offset=&order=&infra_failure=&reused=
    GET  /api/jobs?status=&outcome=&search=&batch_id=&limit=&offset=&infra_failure=&reused=
                                                → iş listesi + filtreye uyan ``total``
    GET  /api/audit?limit=&action=&actor=       → denetim kayıtları (en yeni önce, süzülebilir)
    GET  /api/jobs/<id>                         → iş detayı (senaryo + flight_summary)
    GET  /api/jobs/<id>/telemetry[?format=csv]  → 100 Hz CSV (seyreltilmiş, en çok 500 satır;
                                                  .csv ya da .csv.gz; format=csv → ham indirme)
    POST /api/jobs/<id>/retry | /cancel         → cancel: pending → canceled,
                                                  running → cancel_requested (kooperatif)
    DELETE /api/jobs/<id>                       → yalnız terminal işi siler (admin)
    POST /api/batches/<id>/notes                → parti notunu günceller (operator)
    GET  /api/storage                           → runs_root telemetri dosya/bayt özeti
    POST /api/telemetry/prune                   → eski telemetriyi budar (admin)
    GET  /api/users | POST /api/users           → kullanıcı yönetimi (admin, users modu)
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
import errno
import gzip
import hmac
import io
import json
import logging
import math
import os
import re
import sqlite3
import ssl
import sys
import threading
import time
import webbrowser
import zlib
from collections import Counter
from collections.abc import Callable
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from admin import tls as admin_tls
from admin.assets import ADMIN_HTML
from admin.auth import (
    SESSION_COOKIE,
    cookie_header,
    get_cookie,
    list_users,
    load_users_file,
    make_session_cookie,
    package_version,
    read_session_cookie,
    role_allows,
    verify_credentials,
)
from admin.auth import add_user as auth_add_user
from admin.auth import remove_user as auth_remove_user
from admin.auth import set_password as auth_set_password
from admin.auth import set_user_role as auth_set_user_role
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
#: CSV içe aktarma dışındaki JSON gövdeleri için üst sınır.
MAX_JSON_BODY_BYTES: int = 4 * 1024 * 1024
#: CSV içe aktarımında kabul edilen en çok veri satırı (H26).
MAX_IMPORT_ROWS: int = 20_000
#: ``max_attempts`` üst sınırı (H11).
MAX_ATTEMPTS_LIMIT: int = 1000
#: ``session_hours`` üst sınırı: 30 gün (H42).
MAX_SESSION_HOURS: float = 24.0 * 30.0
#: İş notu en çok karakter (batch.notes).
MAX_BATCH_NOTES_LEN: int = 2000
#: Tanım paketi keşfi önbellek süresi (saniye; H26).
_DISCOVERY_TTL_S: float = 5.0
#: Tek bir tanım JSON dosyası için okuma sınırı (bayt; H22).
MAX_DEF_JSON_BYTES: int = 4 * 1024 * 1024
#: Telemetri dosyası okuma üst sınırı (açılmış bayt; H23).
MAX_TELEMETRY_BYTES: int = 64 * 1024 * 1024
#: Giriş hız sınırı varsayılanları (H09): kullanıcı adı / IP başına kayan pencere.
LOGIN_MAX_FAILURES: int = 5
LOGIN_IP_MAX_FAILURES: int = 20
LOGIN_WINDOW_S: float = 300.0
#: 64 bit işaretli tam sayı aralığı.
INT64_MIN: int = -(2**63)
INT64_MAX: int = 2**63 - 1
_INT_RE = re.compile(r"^[+-]?\d+$")
#: Yerel (loopback) ana bilgisayar adları — ``Origin`` doğrulaması.
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
#: Desteklenen HTTP yöntemleri (``Allow`` başlığı).
_ALLOWED_METHODS: tuple[str, ...] = ("GET", "POST", "PUT", "DELETE", "OPTIONS")
#: Günlük satırlarında ``token=…`` değerini maskelemek için (H38).
_TOKEN_LOG_RE = re.compile(r"(token=)[^&\s\"']+", re.IGNORECASE)
#: Modül günlükçüsü (genel 500 hataları buraya yazılır).
_LOGGER = logging.getLogger("evo.admin.server")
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
#: Tabloda eşleşmeyen GET uçları viewer'a açıktır; eşleşmeyen diğer metotlar operator sayılır.
_ROLE_POLICY: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (re.compile(r"^/api/users$"), frozenset({"GET", "POST"}), "admin"),
    (re.compile(r"^/api/telemetry/prune$"), frozenset({"POST"}), "admin"),
    (re.compile(r"^/api/jobs/\d+$"), frozenset({"DELETE"}), "admin"),
    (re.compile(r"^/api/batches/[^/]+/delete$"), frozenset({"POST"}), "admin"),
    (
        re.compile(r"^/api/batches/(?:generate|import|estimate)$"),
        frozenset({"POST"}),
        "operator",
    ),
    (re.compile(r"^/api/csv/export$"), frozenset({"POST"}), "operator"),
    (
        re.compile(r"^/api/batches/[^/]+/(?:retry-failed|cancel|notes)$"),
        frozenset({"POST"}),
        "operator",
    ),
    (re.compile(r"^/api/jobs/\d+/(?:retry|cancel)$"), frozenset({"POST"}), "operator"),
    (re.compile(r"^/api/queue/retry-failed$"), frozenset({"POST"}), "operator"),
)


def _required_role(method: str, path: str) -> str:
    """İstek için gereken en düşük rolü ``_ROLE_POLICY`` tablosundan çıkarır."""
    for pattern, methods, need in _ROLE_POLICY:
        if method in methods and pattern.fullmatch(path):
            return need
    if method == "GET":
        return "viewer"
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


@lru_cache(maxsize=1)
def _default_def_bundle_cached() -> dict[str, Any]:
    """``default_def_bundle`` hesabının önbelleği (her çağrıda derin kopya döner)."""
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


def default_def_bundle() -> dict[str, Any]:
    """Kuyruğun varsayılan tanım paketi: ``AircraftDefinition.example()`` + ``DEFAULT_AUTOPILOT_DEF``.

    Gerçek varsayılanlar (run-gen0 tabanı) mevcutsa onlar kullanılır; import
    edilemezse (eksik kurulum) minimal bir yedek pakete düşülür (uçuş
    koşumcuları yine kendi varsayılanına düşer). Sonuç her çağrıda bağımsız
    kopyadır (çağıran değiştirebilir).
    """
    return copy.deepcopy(_default_def_bundle_cached())


class ApiError(Exception):
    """API katmanı hata taşıyıcısı (HTTP durum kodu + Türkçe ileti + ek alan/başlıklar)."""

    def __init__(
        self,
        status: int,
        message: str,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = int(status)
        self.message = str(message)
        self.extra = extra or {}
        self.headers = dict(headers or {})


def _coerce_int(
    value: Any,
    name: str,
    default: int | None = None,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    """Katı tam sayı ayrıştırma: regex/metin, sonlu tam float, 64 bit aralık (H07).

    ``1.9``, ``"1e3"``, ``"inf"``, ``float("inf")``, ``NaN``, bool, 2^63 dışı
    değerler Türkçe ``ApiError(400)`` fırlatır; asla taşma/``OverflowError``
    sızdırmaz. Boş/``None`` → ``default``.
    """
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ApiError(400, f"{name} tam sayı olmalı")
    if isinstance(value, int):
        result = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ApiError(400, f"{name} tam sayı olmalı: {value!r}")
        result = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not _INT_RE.fullmatch(text):
            raise ApiError(400, f"{name} tam sayı olmalı: {value!r}")
        try:
            result = int(text)
        except ValueError as exc:  # aşırı uzun rakam dizisi (int dönüştürme sınırı)
            raise ApiError(400, f"{name} tam sayı olmalı: {value!r}") from exc
    else:
        raise ApiError(400, f"{name} tam sayı olmalı")
    if result < INT64_MIN or result > INT64_MAX:
        raise ApiError(400, f"{name} 64 bit tam sayı aralığında olmalı")
    if minimum is not None and result < minimum:
        raise ApiError(400, f"{name} en az {minimum} olmalı")
    if maximum is not None and result > maximum:
        raise ApiError(400, f"{name} en çok {maximum} olmalı")
    return result


def _coerce_bool(payload: dict[str, Any], name: str, default: bool) -> bool:
    """JSON alanı gerçek ``bool`` mu? (``"false"``/``1`` gibi değerler 400; H11)."""
    value = payload.get(name)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ApiError(400, f"{name} boolean (true/false) olmalı")
    return value


def _coerce_text(payload: dict[str, Any], name: str, default: str = "") -> str:
    """JSON metin alanı: verilmemiş/``None`` → ``default``; metin değilse 400."""
    value = payload.get(name)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ApiError(400, f"{name} metin olmalı")
    return value


def _query_bool(query: dict[str, list[str]], name: str) -> bool | None:
    """Sorgu parametresini ``0|1`` (ayrıca ``true|false``) olarak okur; geçersiz → 400."""
    raw = (query.get(name) or [""])[0]
    if raw == "" or raw is None:
        return None
    lowered = str(raw).strip().lower()
    if lowered in ("1", "true"):
        return True
    if lowered in ("0", "false"):
        return False
    raise ApiError(400, f"{name} 0 ya da 1 olmalı: {raw!r}")


def _header_value(headers: dict[str, str] | None, name: str) -> str | None:
    """Başlık sözlüğünden büyük/küçük harf duyarsız değer okur."""
    wanted = name.lower()
    for key, value in (headers or {}).items():
        if str(key).lower() == wanted:
            return str(value)
    return None


def _media_type(headers: dict[str, str] | None) -> str:
    """``Content-Type`` başlığının medya türü kısmı (küçük harf; parametresiz)."""
    raw = _header_value(headers, "content-type") or ""
    return raw.split(";", 1)[0].strip().lower()


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def _origin_allowed(origin: str, host_header: str | None) -> bool:
    """``Origin`` başlığı bu sunucunun kendi origin'i (ya da yerel loopback) mi? (H25).

    Kurallar:
      * ``Origin`` http/https şemasında ve geçerli bir ``host[:port]`` içermeli;
        ``null`` ya da opak origin'ler reddedilir.
      * ``Host`` başlığı varsa origin'in ``host:port`` değeri ``Host`` ile aynı
        olmalı (LAN üzerinden aynı origin erişimi korunur) **ya da** origin yerel
        loopback (``127.0.0.1``/``localhost``/``::1``) ve portu ``Host`` portuyla
        aynı olmalı.
      * ``Host`` yoksa (doğrudan ``AdminApp.handle`` çağrıları) yalnız loopback
        origin'ler kabul edilir.
    """
    cleaned = str(origin or "").strip()
    if not cleaned or cleaned.lower() == "null":
        return False
    try:
        parsed = urlsplit(cleaned)
        origin_port = parsed.port
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    origin_host = (parsed.hostname or "").lower()
    if not origin_host:
        return False
    origin_effective_port = origin_port if origin_port is not None else _default_port(parsed.scheme)
    host = str(host_header or "").strip().lower()
    if not host:
        return origin_host in _LOOPBACK_HOSTS
    try:
        host_parsed = urlsplit("//" + host)
        host_port = host_parsed.port
    except ValueError:
        return False
    host_name = (host_parsed.hostname or "").lower()
    if not host_name:
        return False
    host_effective_port = (
        host_port if host_port is not None else _default_port(parsed.scheme)
    )
    if origin_host == host_name and origin_effective_port == host_effective_port:
        return True
    return origin_host in _LOOPBACK_HOSTS and origin_effective_port == host_effective_port


def _embed_js_string(text: str) -> str:
    """Metni HTML içindeki çift tırnaklı JS dizesine güvenle gömer (H38).

    ``json.dumps`` ile kaçışlar; ``<``, ``>``, ``&``, ``'`` ayrıca ``\\uXXXX``
    yapılır (``</script>`` dizisi ham HTML'de asla oluşmaz).
    """
    encoded = json.dumps(str(text), ensure_ascii=False)[1:-1]
    return (
        encoded.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("'", "\\u0027")
    )


def _mask_token_in_text(text: str) -> str:
    """Günlük metnindeki ``token=…`` değerlerini ``token=***`` yapar (H38)."""
    return _TOKEN_LOG_RE.sub(r"\1***", text)


def _path_job_id(text: str) -> int:
    """URL yolundaki iş kimliğini 64 bit tam sayı olarak doğrular (taşma → 400)."""
    value = _coerce_int(text, "iş kimliği")
    if value is None or value < 0:  # pragma: no cover — desen yalnız rakam kabul eder
        raise ApiError(400, f"geçersiz iş kimliği: {text!r}")
    return value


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


#: Tanım JSON'unda izin verilen en çok iç içe geçme derinliği (H22).
MAX_DEF_JSON_DEPTH: int = 32


def _json_too_deep(value: Any, limit: int = MAX_DEF_JSON_DEPTH) -> bool:
    """JSON değeri ``limit`` seviyesinden derin iç içe mi? (özyinelemesiz gezinti)"""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > limit:
            return True
        if isinstance(current, dict):
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            stack.extend((child, depth + 1) for child in current)
    return False


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """UTF-8 JSON dosyasını sözlük olarak okur (geçersiz/çok büyük/derin/bozuksa ``None``)."""
    try:
        if path.stat().st_size > MAX_DEF_JSON_BYTES:
            return None
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError, MemoryError):
        return None
    if not isinstance(loaded, dict) or _json_too_deep(loaded):
        return None
    return loaded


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


def _iter_autopilot_def_files(root: Path) -> Any:
    """``root`` altında ``autopilot_def.json`` dosyalarını özyinelemeli, deterministik üretir.

    Gizli dizinler (``.`` ile başlayanlar) atlanır (H26); ``os.walk`` top-down
    modda sıralı gezinir ve çağıran döngüden çıkınca tarama da durur (dosya
    listesi topluca oluşturulmaz).
    """
    visited = 0
    try:
        for dirpath, dirnames, filenames in os.walk(root, topdown=True):
            visited += 1
            if visited > 20_000:  # pragma: no cover — aşırı derin ağaçlara karşı güvenlik
                break
            dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
            if "autopilot_def.json" in filenames:
                yield Path(dirpath) / "autopilot_def.json"
    except OSError:  # pragma: no cover — okunamayan dizin
        return


def _discover_def_presets(
    defs_root: Path, default_aircraft_def: dict[str, Any]
) -> list[dict[str, Any]]:
    """``defs_root`` altındaki ``autopilot_def.json`` adaylarını presetlere çevirir.

    ``os.walk`` ile gizli dizinler atlanır; en çok
    ``DEF_DISCOVERY_MAX_CANDIDATES`` aday incelenir / ``DEF_DISCOVERY_MAX_PRESETS``
    preset toplanır (erken kesme). Aynı ebeveyn adlı adaylarda ``def_key``
    çakışması göreli posix yolla çözülür.
    """
    root = Path(defs_root)
    if not root.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    examined = 0
    for ap_path in _iter_autopilot_def_files(root):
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
        except (TypeError, ValueError, RecursionError, MemoryError):
            continue
        try:
            rel_dir = parent.relative_to(root).as_posix()
            rel_file = ap_path.relative_to(root).as_posix()
        except ValueError:  # pragma: no cover — walk altında her zaman göreli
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


#: Tanım paketi keşfi TTL önbelleği: anahtar → (zaman, presetler) (H26).
_DISCOVERY_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _clear_discovery_cache() -> None:
    """Tanım paketi keşfi önbelleğini temizler (testler/yeniden tarama için)."""
    _DISCOVERY_CACHE.clear()


def _discover_def_presets_cached(
    root: Path, default_aircraft_def: dict[str, Any]
) -> list[dict[str, Any]]:
    """``_discover_def_presets`` sonucunu ``_DISCOVERY_TTL_S`` süresince önbellekten döner."""
    key = (
        str(root.resolve())
        + "|"
        + json.dumps(default_aircraft_def, sort_keys=True, ensure_ascii=False, default=str)
    )
    now = time.monotonic()
    cached = _DISCOVERY_CACHE.get(key)
    if cached is not None and (now - cached[0]) < _DISCOVERY_TTL_S:
        return copy.deepcopy(cached[1])
    presets = _discover_def_presets(root, default_aircraft_def)
    if len(_DISCOVERY_CACHE) >= 32:
        _DISCOVERY_CACHE.clear()
    _DISCOVERY_CACHE[key] = (now, copy.deepcopy(presets))
    return presets


def discover_def_bundles(app: AdminApp) -> list[dict[str, Any]]:
    """Panelin kullanabileceği tanım paketlerini listeler.

    İlk eleman her zaman ``def_key="__default__"`` (kuyruğun varsayılan paketi)
    olur; ardından ``app.defs_root`` altındaki ``autopilot_def.json`` dosyaları
    (ebeveyn adı ``*_run`` ile biten ya da yanında ``aircraft_def.json`` olan)
    ``def_key``'e göre sıralanır. Dosya sistemi taraması TTL önbelleklidir.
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
        presets.extend(
            _discover_def_presets_cached(Path(app.defs_root), default_aircraft)
        )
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
        session_hours: ``users`` modunda oturum çerezinin ömrü (saat; en çok 720 = 30 gün).
        login_max_failures: Kullanıcı adı başına kayan pencerede en çok başarısız giriş (H09).
        login_ip_max_failures: İstemci IP'si başına kayan pencerede en çok başarısız giriş.
        login_window_s: Giriş hız sınırı penceresi (saniye).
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
        login_max_failures: int = LOGIN_MAX_FAILURES,
        login_ip_max_failures: int = LOGIN_IP_MAX_FAILURES,
        login_window_s: float = LOGIN_WINDOW_S,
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
        if (
            not math.isfinite(self.session_hours)
            or self.session_hours <= 0
            or self.session_hours > MAX_SESSION_HOURS
        ):
            raise ValueError(
                f"session_hours pozitif ve en çok {int(MAX_SESSION_HOURS)} (30 gün) olmalı"
            )
        if (
            isinstance(login_max_failures, bool)
            or not isinstance(login_max_failures, int)
            or login_max_failures < 1
        ):
            raise ValueError("login_max_failures en az 1 tam sayı olmalı")
        if (
            isinstance(login_ip_max_failures, bool)
            or not isinstance(login_ip_max_failures, int)
            or login_ip_max_failures < 1
        ):
            raise ValueError("login_ip_max_failures en az 1 tam sayı olmalı")
        self.login_max_failures = int(login_max_failures)
        self.login_ip_max_failures = int(login_ip_max_failures)
        self.login_window_s = float(login_window_s)
        if not math.isfinite(self.login_window_s) or self.login_window_s <= 0:
            raise ValueError("login_window_s pozitif ve sonlu olmalı")
        self._login_failures: dict[str, list[float]] = {}
        self._login_lock = threading.Lock()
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
        self,
        method: str,
        raw_path: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        *,
        client_ip: str | None = None,
        read_body: Callable[[], bytes] | None = None,
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Tek HTTP isteğini işler → ``(durum, gövde, içerik_tipi, ek_başlıklar)``.

        ``read_body`` verilirse istek gövdesi (varsa) yalnız kimlik doğrulama ve
        rol kontrolünden SONRA, gövdeyi gerçekten tüketen uçta çağrılır (H08).
        ``client_ip`` giriş hız sınırında IP anahtarı için kullanılır (H09).
        """
        try:
            return self._handle_request(
                method, raw_path, body, headers,
                client_ip=client_ip,
                read_body=read_body,
            )
        except ApiError as exc:
            payload: dict[str, Any] = {"error": exc.message}
            payload.update(exc.extra)
            status, data, content_type, extra = self._json(exc.status, payload)
            extra.update(exc.headers)
            return status, data, content_type, extra
        except (ValueError, TypeError, OverflowError) as exc:
            return self._json(400, {"error": str(exc)})
        except sqlite3.Error as exc:
            _LOGGER.exception("kuyruk veritabanı hatası: %s %s", method, raw_path)
            return self._json(500, {"error": f"kuyruk veritabanı hatası: {exc}"})
        except Exception as exc:
            _LOGGER.exception("beklenmeyen sunucu hatası: %s %s", method, raw_path)
            return self._json(
                500, {"error": f"sunucu iç hatası: {type(exc).__name__}: {exc}"}
            )

    def _handle_request(
        self,
        method: str,
        raw_path: str,
        body: bytes,
        headers: dict[str, str] | None,
        *,
        client_ip: str | None = None,
        read_body: Callable[[], bytes] | None = None,
    ) -> tuple[int, bytes, str, dict[str, str]]:
        parsed = urlsplit(raw_path)
        path = parsed.path
        query = parse_qs(parsed.query)
        method = method.upper()
        headers = headers or {}
        # H25: farklı origin'den gelen tarayıcı istekleri (CSRF) reddedilir.
        origin = _header_value(headers, "origin")
        if origin is not None and not _origin_allowed(origin, _header_value(headers, "host")):
            raise ApiError(403, f"origin izin verilmiyor: {origin}")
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
        # Gövde tembel okunur: yalnız yetkili istekte ve yalnız gerektiğinde (H08).
        body_state: dict[str, Any] = {"loaded": read_body is None, "raw": body}

        def request_body() -> bytes:
            if not body_state["loaded"]:
                assert read_body is not None
                body_state["raw"] = read_body()
                body_state["loaded"] = True
            return bytes(body_state["raw"])

        def json_payload(*, required: bool = True) -> dict[str, Any]:
            raw = request_body()
            if not raw.strip():
                if required:
                    raise ApiError(400, "JSON gövde gerekli (boş gövde kabul edilmiyor)")
                return {}
            media = _media_type(headers)
            if media != "application/json":
                detail = f" (gelen: {media})" if media else " (Content-Type eksik)"
                raise ApiError(415, "Content-Type application/json olmalı" + detail)
            return self._json_body(raw)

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
            return self._api_login(json_payload(), client_ip=client_ip)
        if method == "POST" and path == "/api/logout":
            return self._api_logout(identity)
        if method == "GET" and path == "/api/users":
            return self._api_users_list()
        if method == "POST" and path == "/api/users":
            return self._api_users_action(json_payload(), actor)
        if method == "GET" and path == "/api/storage":
            return self._api_storage()
        if method == "POST" and path == "/api/telemetry/prune":
            return self._api_telemetry_prune(json_payload(), actor)
        if method == "GET" and path == "/api/defaults":
            return self._api_defaults(identity)
        if method == "GET" and path == "/api/state":
            return self._api_state(identity)
        if method == "GET" and path == "/api/audit":
            return self._api_audit(query)
        if method == "POST" and path == "/api/batches/estimate":
            return self._api_estimate(json_payload())
        if method == "POST" and path == "/api/csv/export":
            return self._api_csv_export(json_payload())
        if method == "POST" and path == "/api/batches/generate":
            return self._api_generate(json_payload(), actor)
        if method == "POST" and path == "/api/batches/import":
            return self._api_import(json_payload(), actor)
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
        match = re.fullmatch(r"/api/batches/([^/]+)/notes", path)
        if match and method == "POST":
            return self._api_batch_notes(unquote(match.group(1)), json_payload(), actor)
        match = re.fullmatch(r"/api/batches/([^/]+)/(retry-failed|cancel|delete)", path)
        if match and method == "POST":
            action = match.group(2)
            payload = json_payload(required=False) if action == "retry-failed" else {}
            return self._api_batch_action(unquote(match.group(1)), action, actor, payload)
        match = re.fullmatch(r"/api/jobs/(\d+)/telemetry", path)
        if match and method == "GET":
            return self._api_telemetry(_path_job_id(match.group(1)), query)
        match = re.fullmatch(r"/api/jobs/(\d+)/(retry|cancel)", path)
        if match and method == "POST":
            return self._api_job_action(_path_job_id(match.group(1)), match.group(2), actor)
        match = re.fullmatch(r"/api/jobs/(\d+)", path)
        if match and method == "GET":
            return self._api_job(_path_job_id(match.group(1)))
        if match and method == "DELETE":
            return self._api_job_delete(_path_job_id(match.group(1)), actor)
        return self._json(404, {"error": f"uç bulunamadı: {method} {path}"})

    def _token_equals(self, candidate: Any) -> bool:
        """Aday token'ı paylaşılan sırla sabit zamanlı karşılaştırır (H38)."""
        if not self.token or not isinstance(candidate, str):
            return False
        expected = self.token.encode("utf-8", "replace")
        supplied = candidate.encode("utf-8", "replace")
        return hmac.compare_digest(expected, supplied)

    def _token_matches(self, query: dict[str, list[str]], headers: dict[str, str]) -> bool:
        """``X-Admin-Token`` başlığı ya da ``?token=`` paylaşılan sırla eşleşiyor mu?"""
        if not self.token:
            return False
        header_token = _header_value(headers, "x-admin-token")
        if header_token is not None and self._token_equals(header_token):
            return True
        return self._token_equals((query.get("token") or [None])[0])

    def _authenticate(
        self, query: dict[str, list[str]], headers: dict[str, str]
    ) -> dict[str, Any] | None:
        """İstek kimliğini çıkarır → ``{"username", "role", "via", "exp"}`` ya da ``None``.

        * ``users`` modu: geçerli token → ``token/admin``; geçerli oturum çerezi →
          kullanıcı dosyasındaki **güncel** kayıt/rol (H01: silinen kullanıcı →
          geçersiz, rol değişimi anında yansır). ``X-Admin-Actor`` bu modda yok sayılır.
        * ``token`` modu: eski davranış; token yoksa ``None``, aktör ``X-Admin-Actor``
          ya da ``"admin"``.
        * ``open`` modu: her istek admin; aktör ``X-Admin-Actor`` ya da ``"admin"``.
        """
        if self.auth_mode == "users":
            if self.token and self._token_matches(query, headers):
                return {"username": "token", "role": "admin", "via": "token", "exp": None}
            cookie_value = get_cookie(headers, SESSION_COOKIE)
            if cookie_value and self.users_file is not None:
                try:
                    data = load_users_file(self.users_file)  # her istekte taze (H01)
                except (OSError, ValueError):
                    return None
                session = read_session_cookie(
                    data["session_secret"], cookie_value, include_exp=True
                )
                if session is None:
                    return None
                record = next(
                    (item for item in data["users"] if item.get("username") == session["username"]),
                    None,
                )
                if record is None:
                    return None  # silinen kullanıcı → oturum geçersiz (H01)
                return {
                    "username": str(record["username"]),
                    "role": str(record["role"]),  # dosyadaki güncel rol (H01)
                    "via": "session",
                    "exp": session.get("exp"),
                }
            return None
        if self.auth_mode == "token":
            if not self._token_matches(query, headers):
                return None
            return {
                "username": _request_actor(headers),
                "role": "admin",
                "via": "token",
                "exp": None,
            }
        return {
            "username": _request_actor(headers),
            "role": "admin",
            "via": "open",
            "exp": None,
        }

    def _authorized(self, query: dict[str, list[str]], headers: dict[str, str]) -> bool:
        """Geriye uyumluluk sarmalayıcısı: istek kimliği çıkarılabiliyor mu?"""
        return self._authenticate(query, headers) is not None

    # ------------------------------------------------------------ kimlik uçları
    def _api_me(self, identity: dict[str, Any]) -> tuple[int, bytes, str, dict[str, str]]:
        """Oturum kimliği + rol yetkileri (UI giriş katmanı ve rol duyarlılığı için)."""
        role = identity["role"]
        expires_at = identity.get("exp")
        return self._json(
            200,
            {
                "auth_mode": self.auth_mode,
                "username": identity["username"],
                "role": role,
                "can_write": role_allows(role, "operator"),
                "can_delete": role_allows(role, "admin"),
                "can_admin": role_allows(role, "admin"),
                "expires_at": float(expires_at) if expires_at is not None else None,
            },
        )

    # ------------------------------------------------------------ giriş hız sınırı (H09)
    @staticmethod
    def _login_user_key(username: Any) -> str:
        text = username if isinstance(username, str) else ""
        return "user:" + text[:80]

    def _prune_login_failures(self, key: str, now: float) -> list[float]:
        cutoff = now - self.login_window_s
        attempts = [stamp for stamp in self._login_failures.get(key, []) if stamp > cutoff]
        if attempts:
            self._login_failures[key] = attempts
        else:
            self._login_failures.pop(key, None)
        return attempts

    def _login_rate_check(self, username: Any, client_ip: str | None) -> None:
        """Kullanıcı adı ve/veya IP başına kayan pencere; eşik aşıldıysa 429 + Retry-After."""
        now = time.time()
        checks: list[tuple[str, int]] = [
            (self._login_user_key(username), self.login_max_failures)
        ]
        if client_ip:
            checks.append((f"ip:{client_ip}", self.login_ip_max_failures))
        with self._login_lock:
            for key, limit in checks:
                attempts = self._prune_login_failures(key, now)
                if len(attempts) >= limit:
                    oldest = min(attempts)
                    retry_after = max(
                        1, math.ceil(self.login_window_s - (now - oldest))
                    )
                    raise ApiError(
                        429,
                        "çok fazla başarısız giriş denemesi; "
                        f"{retry_after} saniye sonra tekrar deneyin",
                        {"retry_after": retry_after},
                        {"Retry-After": str(retry_after)},
                    )

    def _login_record_failure(self, username: Any, client_ip: str | None) -> None:
        now = time.time()
        keys = [self._login_user_key(username)]
        if client_ip:
            keys.append(f"ip:{client_ip}")
        with self._login_lock:
            if len(self._login_failures) > 1000:  # bellek sınırı: süresi dolmuş anahtarları at
                for stale_key in list(self._login_failures):
                    self._prune_login_failures(stale_key, now)
                if len(self._login_failures) > 1000:  # pragma: no cover — aşırı yük
                    self._login_failures.clear()
            for key in keys:
                attempts = self._prune_login_failures(key, now)
                attempts.append(now)
                self._login_failures[key] = attempts

    def _login_clear_user(self, username: Any) -> None:
        with self._login_lock:
            self._login_failures.pop(self._login_user_key(username), None)

    def _login_failed(self, username: Any, client_ip: str | None) -> None:
        """Başarısız girişi sayar + ``auth.login_failed`` denetim kaydı yazar."""
        self._login_record_failure(username, client_ip)
        actor = (
            username.strip()[:60]
            if isinstance(username, str) and username.strip()
            else "-"
        )
        try:
            with self.store() as store:
                store.add_audit(
                    actor,
                    "auth.login_failed",
                    target="-",
                    detail="hatalı kullanıcı adı veya parola",
                )
        except sqlite3.Error:  # pragma: no cover — denetim yazılamazsa yanıt yine 401
            _LOGGER.exception("auth.login_failed denetim kaydı yazılamadı")

    def _api_login(
        self, payload: dict[str, Any], *, client_ip: str | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Kullanıcı adı + parola doğrular, imzalı oturum çerezini ``Set-Cookie`` ile döner."""
        if self.auth_mode != "users" or self.users_file is None:
            raise ApiError(400, "kullanıcı girişi bu sunucuda etkin değil (açık/token modu)")
        username = payload.get("username")
        password = payload.get("password")
        self._login_rate_check(username, client_ip)
        if not isinstance(username, str) or not isinstance(password, str):
            self._login_failed(username, client_ip)
            raise ApiError(401, "kullanıcı adı veya parola hatalı")
        try:
            role = verify_credentials(self.users_file, username, password)
            if role is None:
                self._login_failed(username, client_ip)
                raise ApiError(401, "kullanıcı adı veya parola hatalı")
            data = load_users_file(self.users_file)
        except ApiError:
            raise
        except (OSError, ValueError) as exc:
            raise ApiError(503, "kullanıcı dosyası okunamadı; yöneticiye başvurun") from exc
        self._login_clear_user(username)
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
    def _reject_json_constant(token: str) -> Any:
        raise ValueError(f"standart dışı JSON sabiti kabul edilmiyor: {token}")

    @staticmethod
    def _json_body(body: bytes) -> dict[str, Any]:
        if not body or not body.strip():
            return {}
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ApiError(400, "gövde UTF-8 değil") from exc
        try:
            loaded = json.loads(
                text, parse_constant=AdminApp._reject_json_constant
            ) if text.strip() else {}
        except json.JSONDecodeError as exc:
            raise ApiError(400, f"geçersiz JSON: {exc.msg}") from exc
        except RecursionError as exc:  # H22: 20 000 derinlikli gövde
            raise ApiError(400, "geçersiz JSON: iç içe geçmiş yapı çok derin") from exc
        except MemoryError as exc:
            raise ApiError(400, "geçersiz JSON: gövde belleğe sığmıyor") from exc
        except ValueError as exc:
            raise ApiError(400, f"geçersiz JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ApiError(400, "JSON gövde bir nesne olmalı")
        return loaded

    def _page(self) -> tuple[int, bytes, str, dict[str, str]]:
        # users modunda GET / herkese açıktır; paylaşılan token HTML'e GÖMÜLMEZ
        # (aksi halde girişsiz ziyaretçi token'ı okuyup admin olabilirdi). Token'lı
        # istemciler başlık/query ile çalışır; tarayıcı oturum çerezini kullanır.
        # H38: token JS dizesine güvenli kaçışla gömülür (``</script>`` kaçırılır).
        embed_token = (self.token or "") if self.auth_mode != "users" else ""
        safe_token = _embed_js_string(embed_token)
        html = ADMIN_HTML.replace("__TOKEN__", safe_token)
        return self._bytes(200, html.encode("utf-8"), "text/html; charset=utf-8")

    # ------------------------------------------------------------ uçlar: okuma
    def _sees_internal_details(self, identity: dict[str, Any] | None) -> bool:
        """Yol/tam tanım paketi ayrıntıları bu istemciye görünür mü? (H39)

        open/token modları (eski davranış) ve users modunda ``admin``/token görür;
        users modundaki oturumlu ``viewer``/``operator`` yolları ve tam
        ``autopilot_def`` içeriğini görmez.
        """
        if self.auth_mode != "users":
            return True
        if identity is None:
            return False
        return identity.get("role") == "admin" or identity.get("via") == "token"

    @staticmethod
    def _masked_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
        """Tam ``autopilot_def`` yerine özet (ad/aile/nesil) döner (H39)."""
        autopilot_def = bundle.get("autopilot_def") or {}
        aircraft_def = bundle.get("aircraft_def") or {}
        summary_ap = {
            key: autopilot_def[key]
            for key in ("name", "family", "generation")
            if key in autopilot_def
        }
        return {
            "aircraft_def": {"aircraft_id": aircraft_def.get("aircraft_id")},
            "autopilot_def": summary_ap,
            "options": dict(bundle.get("options") or {}),
        }

    def _api_defaults(
        self, identity: dict[str, Any] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        with self.store() as store:
            bundle = store.get_default_def() or default_def_bundle()
        trusted = self._sees_internal_details(identity)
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
        def_presets = []
        for preset in discover_def_bundles(self):
            entry = {key: value for key, value in preset.items() if key != "bundle"}
            if not trusted:
                entry["source"] = "-"
            def_presets.append(entry)
        return self._json(
            200,
            {
                "schema": ADMIN_SCHEMA,
                "bundle": bundle if trusted else self._masked_bundle(bundle),
                "def_hash": def_bundle_hash(bundle),
                "def_presets": def_presets,
                "defs_root": (
                    str(self.defs_root) if (self.defs_root is not None and trusted) else None
                ),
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

    def _api_state(
        self, identity: dict[str, Any] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        now = time.time()
        trusted = self._sees_internal_details(identity)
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
                    # H39: tam autopilot_def yalnız güvenilir bağlamda (admin/token/open)
                    "autopilot_def": default_def["autopilot_def"] if trusted else None,
                    "aircraft_id": default_def["aircraft_def"].get("aircraft_id"),
                },
                "server": {
                    # H39: yollar users modundaki viewer/operator'a gizlenir
                    "runs_root": (
                        str(self.runs_root) if (self.runs_root is not None and trusted) else None
                    ),
                    "defs_root": (
                        str(self.defs_root) if (self.defs_root is not None and trusted) else None
                    ),
                    "token_required": bool(self.token),
                    "auth_mode": self.auth_mode,
                    "tls": bool(self.ssl_enabled),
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
        infra_failure = _query_bool(query, "infra_failure")
        reused = _query_bool(query, "reused")
        extra_filters: dict[str, Any] = {}
        if infra_failure is not None:
            extra_filters["infra_failure"] = infra_failure
        if reused is not None:
            extra_filters["reused"] = reused
        with self.store() as store:
            jobs = store.list_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                limit=limit, offset=offset, order="desc", **extra_filters,
            )
            total = store.count_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                **extra_filters,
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
        infra_failure = _query_bool(query, "infra_failure")
        reused = _query_bool(query, "reused")
        extra_filters: dict[str, Any] = {}
        if infra_failure is not None:
            extra_filters["infra_failure"] = infra_failure
        if reused is not None:
            extra_filters["reused"] = reused
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            jobs = store.list_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                limit=limit, offset=offset, order=order, **extra_filters,
            )
            total = store.count_jobs(
                batch_id=batch_id, status=status, outcome=outcome, search=search,
                **extra_filters,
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
        """Denetim kayıtları (en yeni önce); ``limit`` 1..500 (varsayılan 50).

        H37: ``action`` ve ``actor`` sorgu parametreleriyle süzülür.
        """
        limit_raw = _coerce_int(
            (query.get("limit") or [str(AUDIT_DEFAULT_LIMIT)])[0],
            "limit",
            AUDIT_DEFAULT_LIMIT,
        )
        limit = AUDIT_DEFAULT_LIMIT if limit_raw is None else limit_raw
        if not 1 <= limit <= AUDIT_MAX_LIMIT:
            raise ApiError(400, "limit 1..500 aralığında olmalı")
        action = ((query.get("action") or [""])[0] or "").strip() or None
        actor = ((query.get("actor") or [""])[0] or "").strip() or None
        if action is not None and len(action) > 200:
            raise ApiError(400, "action en çok 200 karakter olabilir")
        if actor is not None and len(actor) > 200:
            raise ApiError(400, "actor en çok 200 karakter olabilir")
        with self.store() as store:
            if action is not None or actor is not None:
                entries = store.list_audit(limit=limit, action=action, actor=actor)
            else:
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
        hesaplanır. Yalnız geçerli ``done`` özetleri (``infra_failure=0``;
        ``metrics.evaluate`` için zorunlu), senaryo haritası (RCA bağlamı için
        tüm işlerin senaryosu) ve istenen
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
        # ``weighted`` toplamları ``status='done' AND COALESCE(infra_failure,0)=0
        # AND probability IS NOT NULL`` satırlardandır (``infra_failure=1`` uçuş
        # sonucu sayılmaz; ``done_summaries`` de aynı satırları döndürür). Normal
        # ``complete()`` işlerinde ``weighted_metrics(summaries, {sid: p})``
        # çıktısıyla birebirdir; NULL/eksik olasılık p=0 katkısı verir. Dejenere
        # durumlarda (negatif olasılık, aynı ``scenario_id``'li kopya satır, bool
        # olasılık) bu bir agregat hesabıdır: SQL negatif değeri toplama katar ve
        # kopya satırları ayrı sayar; satır-tabanlı hesap p'yi 0'a kırpar, senaryo
        # kimliğiyle tek değere indirgerdi.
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

    def _telemetry_root(self) -> Path | None:
        """Telemetri okumalarının sınırı: ``runs_root.resolve()`` (yoksa ``None``; H39)."""
        if self.runs_root is None:
            return None
        try:
            return self.runs_root.resolve()
        except OSError:  # pragma: no cover — bozuk yol
            return None

    def _telemetry_candidates(self, job: dict[str, Any]) -> list[Path]:
        """İşin telemetri aday yolları; ``run_dir`` yalnız ``runs_root`` altındaysa (H39)."""
        sid = safe_name(str(job["scenario_id"]))
        bases: list[Path] = []
        runs_root = self._telemetry_root()
        raw_run_dir = job.get("run_dir")
        if raw_run_dir and runs_root is not None:
            try:
                candidate_dir = Path(str(raw_run_dir)).resolve()
            except OSError:
                candidate_dir = None
            if candidate_dir is not None and candidate_dir.is_relative_to(runs_root):
                bases.append(candidate_dir)
        if self.runs_root is not None:
            batch_base = self.runs_root / safe_name(str(job["batch_id"]))
            try:
                resolved_batch = batch_base.resolve()
            except OSError:
                resolved_batch = None
            if (
                runs_root is not None
                and resolved_batch is not None
                and resolved_batch.is_relative_to(runs_root)
            ):
                bases.append(batch_base)
        candidates: list[Path] = []
        for base in bases:
            candidates.append(base / "telemetry" / f"{sid}.csv")
            candidates.append(base / "telemetry" / f"{sid}.csv.gz")
        return candidates

    def _find_telemetry(self, job: dict[str, Any]) -> tuple[Path, bool]:
        """İşin telemetri dosyasını bulur → ``(yol, gzip_mi)``; yoksa 404 (H23/H39)."""
        runs_root = self._telemetry_root()
        for path in self._telemetry_candidates(job):
            try:
                if not path.is_file():
                    continue
                resolved = path.resolve()
            except OSError:
                continue
            # H39: sembolik bağlantı vb. ile runs_root dışına çıkılamaz.
            if runs_root is None or not resolved.is_relative_to(runs_root):
                continue
            return path, path.name.endswith(".gz")
        raise ApiError(
            404,
            "telemetri dosyası yok (motor --telemetry bayrağıyla koşulmamış olabilir)",
        )

    @staticmethod
    def _read_telemetry_text(path: Path, compressed: bool) -> str:
        """Telemetri dosyasını tek geçişte, bayt sınırıyla okur (H23).

        Bozuk gzip/CSV/UTF-8 ya da G/Ç hataları Türkçe ``ApiError(422)``;
        ``MAX_TELEMETRY_BYTES`` aşımı 413 olur.
        """
        chunks: list[bytes] = []
        size = 0
        try:
            opener: Any = gzip.open if compressed else open
            with opener(path, "rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_TELEMETRY_BYTES:
                        raise ApiError(
                            413,
                            f"telemetri dosyası {MAX_TELEMETRY_BYTES // (1024 * 1024)} MB "
                            "sınırını aşıyor",
                        )
                    chunks.append(chunk)
        except ApiError:
            raise
        except (gzip.BadGzipFile, EOFError, UnicodeDecodeError, csv.Error, zlib.error) as exc:
            raise ApiError(422, f"telemetri dosyası bozuk: {exc}") from exc
        except OSError as exc:
            raise ApiError(422, f"telemetri dosyası okunamadı: {exc}") from exc
        try:
            return b"".join(chunks).decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ApiError(422, "telemetri dosyası UTF-8 değil (bozuk olabilir)") from exc

    def _api_telemetry(
        self, job_id: int, query: dict[str, list[str]] | None = None
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """``?format=json`` (varsayılan; 500 satıra seyreltilmiş) ya da ``?format=csv`` (ham)."""
        query = query or {}
        fmt = str((query.get("format") or ["json"])[0] or "json").strip().lower()
        if fmt not in ("json", "csv"):
            raise ApiError(400, "format 'json' ya da 'csv' olmalı")
        with self.store() as store:
            job = store.get_job(job_id)
        if job is None:
            raise ApiError(404, f"iş bulunamadı: {job_id}")
        path, compressed = self._find_telemetry(job)
        text = self._read_telemetry_text(path, compressed)
        try:
            all_rows = list(csv.reader(io.StringIO(text, newline="")))
        except csv.Error as exc:
            raise ApiError(422, f"telemetri dosyası bozuk: {exc}") from exc
        header = all_rows[0] if all_rows else []
        data_rows = all_rows[1:] if len(all_rows) > 1 else []
        if fmt == "csv":
            safe = safe_name(str(job["scenario_id"]))
            body = text.encode("utf-8")
            return self._bytes(
                200,
                body,
                "text/csv; charset=utf-8",
                {
                    "Content-Disposition": f'attachment; filename="telemetri_{safe}.csv"',
                    "X-Row-Count": str(len(data_rows)),
                },
            )
        total = len(data_rows)
        stride = max(1, (total + TELEMETRY_MAX_ROWS - 1) // TELEMETRY_MAX_ROWS)
        sampled: list[list[Any]] = []
        for index, raw_row in enumerate(data_rows):
            if index % stride != 0:
                continue
            converted: list[Any] = []
            for cell in raw_row:
                cell_text = cell.strip()
                if cell_text == "":
                    converted.append(None)
                    continue
                try:
                    converted.append(float(cell_text))
                except ValueError:
                    converted.append(cell_text)
            sampled.append(converted)
        return self._json(
            200,
            {"columns": header, "rows": sampled, "total": total, "stride": stride,
             "job_id": job_id, "scenario_id": job["scenario_id"], "compressed": compressed},
        )

    # ------------------------------------------------------------ uçlar: yazma
    def _resolve_def(self, payload: dict[str, Any], store: QueueStore) -> dict[str, Any]:
        raw_def = payload.get("def")
        if raw_def is not None and _requested_def_key(payload) is not None:
            raise ApiError(400, "def ile def_key birlikte verilemez (yalnız biri seçilmeli)")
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
        if seed < 0:
            raise ApiError(400, "seed negatif olamaz")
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
        enqueue = _coerce_bool(payload, "enqueue", True)
        reuse = _coerce_bool(payload, "reuse", True)
        priority_raw = _coerce_int(payload.get("priority"), "priority", 0)
        attempts_raw = _coerce_int(
            payload.get("max_attempts"), "max_attempts", 2,
            minimum=1, maximum=MAX_ATTEMPTS_LIMIT,
        )
        priority = 0 if priority_raw is None else priority_raw
        max_attempts = 2 if attempts_raw is None else attempts_raw
        label = _coerce_text(payload, "label").strip() or f"gen-{mode}-{seed}-{len(rows)}"
        notes = _coerce_text(payload, "notes")
        with self.store() as store:
            bundle = self._resolve_def(payload, store)
            batch_meta: dict[str, Any] = {"row_count": len(rows)}
            def_key = _requested_def_key(payload)
            if def_key is not None:
                batch_meta["def_key"] = def_key
            try:
                # H13: enqueue=False tek işlemde (create_batch) atomik olarak iptal edilir.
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
                    enqueue=enqueue,
                    batch_meta=batch_meta,
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = int(created["pending"])
            canceled = int(created.get("canceled", 0))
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
        csv_lines = max(0, len(csv_text.splitlines()) - 1)
        if csv_lines > MAX_IMPORT_ROWS:
            raise ApiError(
                413,
                f"CSV en çok {MAX_IMPORT_ROWS} satır içerebilir (gelen: {csv_lines})",
                {"max_rows": MAX_IMPORT_ROWS, "rows": csv_lines},
            )
        seed_raw = _coerce_int(payload.get("seed"), "seed", 42)
        seed = 42 if seed_raw is None else seed_raw
        if seed < 0:
            raise ApiError(400, "seed negatif olamaz")
        try:
            result = parse_csv(csv_text, default_seed=seed)
        except (ValueError, TypeError) as exc:
            raise ApiError(400, str(exc)) from exc
        if result.total_rows > MAX_IMPORT_ROWS:
            raise ApiError(
                413,
                f"CSV en çok {MAX_IMPORT_ROWS} satır içerebilir (gelen: {result.total_rows})",
                {"max_rows": MAX_IMPORT_ROWS, "rows": result.total_rows},
            )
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
        enqueue = _coerce_bool(payload, "enqueue", True)
        reuse = _coerce_bool(payload, "reuse", True)
        priority_raw = _coerce_int(payload.get("priority"), "priority", 0)
        attempts_raw = _coerce_int(
            payload.get("max_attempts"), "max_attempts", 2,
            minimum=1, maximum=MAX_ATTEMPTS_LIMIT,
        )
        priority = 0 if priority_raw is None else priority_raw
        max_attempts = 2 if attempts_raw is None else attempts_raw
        label = _coerce_text(payload, "label").strip() or "csv-import"
        notes = _coerce_text(payload, "notes")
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
                # H13: enqueue=False tek işlemde (create_batch) atomik olarak iptal edilir.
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
                    enqueue=enqueue,
                    batch_meta=batch_meta,
                )
            except (ValueError, TypeError) as exc:
                raise ApiError(400, str(exc)) from exc
            pending_out = int(created["pending"])
            canceled = int(created.get("canceled", 0))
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
        self,
        batch_id: str,
        action: str,
        actor: str = "admin",
        payload: dict[str, Any] | None = None,
    ) -> tuple[int, bytes, str, dict[str, str]]:
        payload = payload or {}
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            if action == "retry-failed":
                raw_status = payload.get("status")
                if raw_status is None:
                    retry_status = "both"
                elif isinstance(raw_status, str) and raw_status in ("failed", "canceled", "both"):
                    retry_status = raw_status
                else:
                    raise ApiError(
                        400, "status 'failed', 'canceled' ya da 'both' olmalı"
                    )
                retried = store.retry_failed(batch_id=batch_id, status=retry_status)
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

    def _api_batch_notes(
        self, batch_id: str, payload: dict[str, Any], actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """Parti notunu günceller (F08): ``{notes}`` → ``{ok, batch_id, notes}``."""
        if "notes" not in payload:
            raise ApiError(400, "notes alanı gerekli")
        notes = payload.get("notes")
        if not isinstance(notes, str):
            raise ApiError(400, "notes metin olmalı")
        if len(notes) > MAX_BATCH_NOTES_LEN:
            raise ApiError(400, f"notes en çok {MAX_BATCH_NOTES_LEN} karakter olabilir")
        with self.store() as store:
            if store.get_batch(batch_id) is None:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            updated = store.set_batch_notes(batch_id, notes)
            if not updated:
                raise ApiError(404, f"parti bulunamadı: {batch_id}")
            store.add_audit(
                actor,
                "batch.notes",
                target=batch_id,
                detail=f"{len(notes)} karakter",
            )
        return self._json(200, {"ok": True, "batch_id": batch_id, "notes": notes})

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

    def _api_job_delete(
        self, job_id: int, actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """``DELETE /api/jobs/<id>``: yalnız terminal (done/failed/canceled) iş silinir (F18)."""
        with self.store() as store:
            job = store.get_job(job_id)
            if job is None:
                raise ApiError(404, f"iş bulunamadı: {job_id}")
            status = str(job.get("status") or "")
            if status not in ("done", "failed", "canceled"):
                raise ApiError(
                    409,
                    "yalnız terminal (done/failed/canceled) işler silinebilir "
                    f"(durum: {status})",
                )
            if not store.delete_job(job_id):
                raise ApiError(404, f"iş bulunamadı: {job_id}")
            store.add_audit(
                actor, "job.delete", target=f"iş #{job_id}", detail=f"durum: {status}"
            )
        return self._json(200, {"deleted": True, "job_id": job_id})

    # ------------------------------------------------------------ kullanıcı yönetimi (F05)
    def _require_users_mode(self) -> Path:
        if self.auth_mode != "users" or self.users_file is None:
            raise ApiError(
                400, "kullanıcı yönetimi bu sunucuda etkin değil (açık/token modu)"
            )
        return self.users_file

    def _api_users_list(self) -> tuple[int, bytes, str, dict[str, str]]:
        """``GET /api/users`` (admin, users modu) → ``{users, auth_mode}``."""
        path = self._require_users_mode()
        try:
            users = list_users(path)
        except (OSError, ValueError) as exc:
            raise ApiError(503, f"kullanıcı dosyası okunamadı: {exc}") from exc
        return self._json(200, {"users": users, "auth_mode": self.auth_mode})

    def _api_users_action(
        self, payload: dict[str, Any], actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """``POST /api/users`` (admin, users modu): add / remove / set-role / set-password.

        Her işlem ``user.<işlem>`` denetim kaydı yazar (actor = oturum kullanıcısı,
        target = kullanıcı adı). H01 sayesinde silme/rol değişimi eski çerezlerde
        anında etkilidir.
        """
        path = self._require_users_mode()
        action = payload.get("action")
        if not isinstance(action, str) or action not in (
            "add", "remove", "set-role", "set-password",
        ):
            raise ApiError(
                400, "action 'add', 'remove', 'set-role' ya da 'set-password' olmalı"
            )
        username = payload.get("username")
        if not isinstance(username, str) or not username.strip():
            raise ApiError(400, "username gerekli")
        username = username.strip()
        audit_action: str
        detail: str
        try:
            if action == "add":
                password = payload.get("password")
                role = payload.get("role")
                if not isinstance(password, str):
                    raise ApiError(400, "password gerekli")
                if not isinstance(role, str):
                    raise ApiError(400, "role gerekli")
                auth_add_user(path, username, password, role)
                audit_action, detail = "user.add", f"rol: {role}"
            elif action == "remove":
                if not auth_remove_user(path, username):
                    raise ApiError(404, f"kullanıcı bulunamadı: {username}")
                audit_action, detail = "user.remove", "silindi"
            elif action == "set-role":
                role = payload.get("role")
                if not isinstance(role, str):
                    raise ApiError(400, "role gerekli")
                if not auth_set_user_role(path, username, role):
                    raise ApiError(404, f"kullanıcı bulunamadı: {username}")
                audit_action, detail = "user.set-role", f"rol: {role}"
            else:  # set-password
                password = payload.get("password")
                if not isinstance(password, str):
                    raise ApiError(400, "password gerekli")
                if not auth_set_password(path, username, password):
                    raise ApiError(404, f"kullanıcı bulunamadı: {username}")
                audit_action, detail = "user.set-password", "parola güncellendi"
        except ApiError:
            raise
        except (ValueError, TypeError) as exc:
            raise ApiError(400, str(exc)) from exc
        except OSError as exc:
            raise ApiError(500, f"kullanıcı dosyası yazılamadı: {exc}") from exc
        try:
            users = list_users(path)
        except (OSError, ValueError) as exc:
            raise ApiError(503, f"kullanıcı dosyası okunamadı: {exc}") from exc
        with self.store() as store:
            store.add_audit(actor, audit_action, target=username, detail=detail)
        return self._json(200, {"ok": True, "users": users})

    # ------------------------------------------------------------ depolama / budama (F18)
    def _api_storage(self) -> tuple[int, bytes, str, dict[str, str]]:
        """``GET /api/storage`` (viewer+): ``runs_root`` altındaki telemetri dosya/bayt sayısı."""
        root = self.runs_root
        summary: dict[str, Any] = {
            "runs_root": str(root) if root is not None else None,
            "telemetry_files": 0,
            "telemetry_bytes": 0,
        }
        if root is None or not root.is_dir():
            return self._json(200, summary)
        try:
            root_resolved = root.resolve()
            entries = sorted(root.glob("*/telemetry/*"), key=lambda item: str(item))
        except OSError:
            return self._json(200, summary)
        files = 0
        total_bytes = 0
        for entry in entries:
            if not entry.name.endswith((".csv", ".csv.gz", ".flight_result.json")):
                continue
            try:
                if not entry.is_file():
                    continue
                if not entry.resolve().is_relative_to(root_resolved):
                    continue
                size = entry.stat().st_size
            except OSError:
                continue
            files += 1
            total_bytes += int(size)
        summary["telemetry_files"] = files
        summary["telemetry_bytes"] = total_bytes
        return self._json(200, summary)

    def _api_telemetry_prune(
        self, payload: dict[str, Any], actor: str = "admin"
    ) -> tuple[int, bytes, str, dict[str, str]]:
        """``POST /api/telemetry/prune`` (admin): ``engine.tools.prune_telemetry`` sarmalı."""
        if self.runs_root is None:
            raise ApiError(400, "runs_root yapılandırılmamış (--runs-root gerekli)")
        raw_days = payload.get("older_than_days")
        if raw_days is None:
            raw_days = 7.0
        if isinstance(raw_days, bool) or not isinstance(raw_days, (int, float)):
            raise ApiError(400, "older_than_days sayı olmalı")
        days = float(raw_days)
        if not math.isfinite(days):
            raise ApiError(400, "older_than_days sonlu bir sayı olmalı")
        if days < 0:
            raise ApiError(400, "older_than_days negatif olamaz")
        raw_dry = payload.get("dry_run")
        if raw_dry is None:
            dry_run = True
        elif isinstance(raw_dry, bool):
            dry_run = raw_dry
        else:
            raise ApiError(400, "dry_run boolean (true/false) olmalı")
        try:
            from engine.tools import prune_telemetry  # tembel: ağır motor modülleri
        except ImportError as exc:  # pragma: no cover — kurulum bozuksa
            raise ApiError(500, f"telemetri budama aracı yüklenemedi: {exc}") from exc
        try:
            result = prune_telemetry(
                self.runs_root, older_than_days=days, dry_run=dry_run
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        except OSError as exc:
            raise ApiError(500, f"telemetri budama hatası: {exc}") from exc
        candidates = result.get("candidates") or []
        with self.store() as store:
            store.add_audit(
                actor,
                "telemetry.prune",
                target="-",
                detail=f"{days} gün · dry_run={dry_run} · {len(candidates)} aday",
            )
        return self._json(200, result)


# ------------------------------------------------------------------ HTTP sunucusu


class _BodyHeaderError(Exception):
    """İstek gövdesi başlıkları (Content-Length / Transfer-Encoding) geçersiz (H08)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = int(status)


def _parse_request_body_headers(headers: Any) -> int:
    """``Transfer-Encoding`` / ``Content-Length`` başlıklarını katı doğrular → gövde boyu.

    * ``Transfer-Encoding`` (chunked vb.) → 400 (desteklenmiyor).
    * Çoklu/çelişkili ya da virgülle birleştirilmiş ``Content-Length`` → 400.
    * Negatif / rakam dışı / boş ``Content-Length`` → 400.
    * Başlık yoksa 0.
    """
    get_all = getattr(headers, "get_all", None)
    transfer_values = get_all("Transfer-Encoding") if callable(get_all) else None
    if transfer_values:
        raise _BodyHeaderError(
            400, "Transfer-Encoding desteklenmiyor; Content-Length kullanın"
        )
    raw_values: list[str]
    if callable(get_all):
        raw_values = [str(value) for value in (get_all("Content-Length") or [])]
    else:  # pragma: no cover — düz sözlük (testler)
        single = headers.get("Content-Length") if headers is not None else None
        raw_values = [str(single)] if single is not None else []
    if not raw_values:
        return 0
    if len(raw_values) > 1 or any("," in value for value in raw_values):
        raise _BodyHeaderError(400, "birden fazla Content-Length başlığı kabul edilmiyor")
    text = raw_values[0].strip()
    if not re.fullmatch(r"\d+", text):
        raise _BodyHeaderError(400, f"geçersiz Content-Length: {raw_values[0]!r}")
    try:
        return int(text)
    except ValueError as exc:  # aşırı uzun rakam dizisi
        raise _BodyHeaderError(400, "geçersiz Content-Length: çok uzun") from exc


class _AdminHandler(BaseHTTPRequestHandler):
    """İnce HTTP sarmalayıcısı: başlıkları doğrular, gövdeyi tembel okutur (H08)."""

    server_version = "evo-admin-w6/1"
    protocol_version = "HTTP/1.1"
    #: Soket zaman aşımı (sn): yarım kalan bağlantı thread'i sonsuza dek tutamaz (H21).
    timeout = 30.0

    def _dispatch(self, method: str) -> None:
        app: AdminApp = self.server.app  # type: ignore[attr-defined]
        headers = dict(self.headers)
        try:
            content_length = _parse_request_body_headers(self.headers)
        except _BodyHeaderError as exc:
            self._send_json_error(exc.status, str(exc), {"Connection": "close"})
            self.close_connection = True
            return
        request_path = urlsplit(self.path).path
        limit = MAX_BODY_BYTES if request_path == "/api/batches/import" else MAX_JSON_BODY_BYTES
        if content_length > limit:
            self._send_json_error(
                413,
                f"gövde {limit // (1024 * 1024)} MB sınırını aşıyor",
                {"Connection": "close"},
            )
            self.close_connection = True
            return
        state = {"consumed": False}

        def read_body() -> bytes:
            state["consumed"] = True
            if content_length <= 0:
                return b""
            try:
                data = self.rfile.read(content_length)
            except (TimeoutError, OSError) as exc:
                self.close_connection = True
                raise ApiError(408, "istek gövdesi okunamadı (zaman aşımı)") from exc
            if len(data) != content_length:
                self.close_connection = True
                raise ApiError(400, "istek gövdesi eksik (Content-Length ile uyuşmuyor)")
            return bytes(data)

        try:
            client_ip: str | None = str(self.client_address[0]) if self.client_address else None
        except (IndexError, TypeError):  # pragma: no cover
            client_ip = None
        status, data, content_type, extra = app.handle(
            method,
            self.path,
            b"",
            headers,
            client_ip=client_ip,
            read_body=read_body,
        )
        extra = dict(extra)
        if content_length > 0 and not state["consumed"]:
            # Tüketilmeyen gövde keep-alive bağlantısını kaydırır (desync) → kapat.
            self.close_connection = True
            extra["Connection"] = "close"
        self._send(status, data, content_type, extra)

    def _send_json_error(
        self, status: int, message: str, extra: dict[str, str] | None = None
    ) -> None:
        body = (json.dumps({"error": message}, ensure_ascii=False) + "\n").encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra or {})

    def _send(
        self,
        status: int,
        data: bytes,
        content_type: str,
        extra: dict[str, str],
        *,
        write_body: bool = True,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for key, value in extra.items():
                self.send_header(key, value)
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):  # pragma: no cover
            self.close_connection = True
            return
        if not write_body:
            return
        try:
            self.wfile.write(data)
        except (
            BrokenPipeError, ConnectionResetError, TimeoutError, OSError
        ):  # pragma: no cover — istemci kapattı
            self.close_connection = True

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_HEAD(self) -> None:
        """HEAD desteklenmez: JSON 405 + ``Allow`` başlığı, gövdesiz yanıt (H41)."""
        allow = ", ".join(_ALLOWED_METHODS)
        body = (
            json.dumps(
                {"error": f"HEAD yöntemi desteklenmiyor (Allow: {allow})"},
                ensure_ascii=False,
            )
            + "\n"
        ).encode("utf-8")
        self._send(
            405, body, "application/json; charset=utf-8", {"Allow": allow}, write_body=False
        )

    def do_OPTIONS(self) -> None:
        """OPTIONS: JSON 200 + ``Allow`` başlığı (H41)."""
        allow = ", ".join(_ALLOWED_METHODS)
        body = (
            json.dumps({"ok": True, "allow": list(_ALLOWED_METHODS)}, ensure_ascii=False)
            + "\n"
        ).encode("utf-8")
        self._send(200, body, "application/json; charset=utf-8", {"Allow": allow})

    def log_message(self, format: str, *args: Any) -> None:
        # H38: verbose günlükte ?token=… değeri asla düz yazılmaz.
        if getattr(self.server, "verbose", False):
            try:
                text = (format % args) if args else str(format)
            except (TypeError, ValueError):  # pragma: no cover
                text = str(format)
            super().log_message("%s", _mask_token_in_text(text))


class _AdminHTTPServer(ThreadingHTTPServer):
    """Çok iş parçacıklı HTTP sunucusu; TLS el sıkışması worker thread'inde (H24).

    Eski davranışta dinleme soketi ``wrap_socket(server_side=True)`` ile sarılıyor
    ve TLS el sıkışması ``accept()`` çağrısı içinde (accept döngüsünde) yapılıyordu;
    ClientHello göndermeyen tek bir TCP bağlantısı tüm yeni bağlantıları bloke
    ediyordu. Artık kabul edilen soket ``do_handshake_on_connect=False`` ile
    sarılır, el sıkışma ``process_request_thread`` içinde zaman aşımıyla yapılır.
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        *,
        app: AdminApp,
        verbose: bool = False,
        ssl_context: ssl.SSLContext | None = None,
        handshake_timeout: float = 10.0,
    ) -> None:
        self.app = app
        self.verbose = verbose
        self.ssl_context = ssl_context
        self.handshake_timeout = float(handshake_timeout)
        super().__init__(server_address, handler)

    def get_request(self) -> tuple[Any, Any]:
        """Bağlantıyı kabul eder; TLS'te soketi el sıkışmadan (hemen) sarar."""
        sock, address = super().get_request()
        context = self.ssl_context
        if context is None:
            return sock, address
        try:
            tls_sock = context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            )
        except OSError:
            self.shutdown_request(sock)
            raise
        return tls_sock, address

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        """TLS el sıkışmasını worker thread'de, zaman aşımıyla tamamlar (H24)."""
        if isinstance(request, ssl.SSLSocket):
            try:
                request.settimeout(self.handshake_timeout)
                request.do_handshake()
            except (ssl.SSLError, OSError, ValueError):
                if self.verbose:
                    print(
                        f"TLS el sıkışması başarısız ({client_address}); bağlantı kapatıldı",
                        file=sys.stderr,
                    )
                self.shutdown_request(request)
                return
        super().process_request_thread(request, client_address)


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

    ``ssl_certfile`` ve ``ssl_keyfile`` birlikte verilirse TLS 1.2+ bağlamı oluşturulur
    ve ``app.ssl_enabled = True`` yapılır (çerezler ``Secure`` işaretlenir). El sıkışma
    accept döngüsünde değil, kabul edilen bağlantının worker thread'inde yapılır (H24).
    Yalnız biri verilmişse ``ValueError`` fırlatılır.
    """
    if bool(ssl_certfile) != bool(ssl_keyfile):
        raise ValueError("TLS için --ssl-cert ve --ssl-key birlikte verilmeli")
    context: ssl.SSLContext | None = None
    if ssl_certfile and ssl_keyfile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certfile=str(ssl_certfile), keyfile=str(ssl_keyfile))
    try:
        server = _AdminHTTPServer(
            (host, int(port)), _AdminHandler, app=app, verbose=verbose, ssl_context=context
        )
    except OverflowError as exc:
        raise ValueError(f"geçersiz port: {port!r} (0..65535 olmalı)") from exc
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


def _is_bind_error(exc: OSError) -> bool:
    """Port dolu / izin yok türü bağlama hataları mı? (G10)"""
    if getattr(exc, "winerror", None) in (10048, 10013):
        return True
    if getattr(exc, "errno", None) in (10048, 10013, errno.EADDRINUSE, errno.EACCES):
        return True
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "10048", "10013", "address already in use", "permission denied",
            "erişim engellendi", "izin verilmedi", "eaddrinuse", "eacces",
        )
    )


def _startup_error_message(exc: Exception, host: str, port: Any) -> str:
    """Başlangıç hatalarını kullanıcıya dostu Türkçe metne çevirir."""
    if isinstance(exc, OSError) and _is_bind_error(exc):
        return (
            f"Hata: {host}:{port} kullanılamıyor (adres kullanımda ya da izin yok); "
            f"--port ile başka bir port deneyin. Ayrıntı: {exc}"
        )
    return f"Hata: {exc}"


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m admin.server --queue … --port 8765``."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass
    env_queue = os.environ.get("EVO_QUEUE", "").strip()
    env_runs = os.environ.get("EVO_RUNS_DIR", "").strip()
    env_users = os.environ.get("EVO_USERS_FILE", "").strip()
    parser = argparse.ArgumentParser(
        prog="python -m admin.server",
        description="W6 yönetim paneli: kuyruk + senaryo listesi + değerlendirme (motor ayrı süreç).",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {package_version()}"
    )
    parser.add_argument(
        "--queue",
        default=env_queue or DEFAULT_QUEUE_PATH,
        help=(
            "kuyruk SQLite dosyası (varsayılan: EVO_QUEUE ortam değişkeni ya da "
            f"{DEFAULT_QUEUE_PATH})"
        ),
    )
    parser.add_argument("--host", default="127.0.0.1", help="dinleme adresi (varsayılan 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port (varsayılan 8765)")
    parser.add_argument("--token", default=None, help="isteğe bağlı paylaşılan sır (X-Admin-Token/?token=)")
    parser.add_argument(
        "--users-file",
        default=env_users or None,
        help=(
            "kullanıcı JSON dosyası (varsa kullanıcı adı + parola ile giriş istenir; "
            "verilmezse EVO_USERS_FILE ortam değişkeni okunur)"
        ),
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
    parser.add_argument(
        "--runs-root",
        default=env_runs or None,
        help=(
            "koşum çıktı kökü (telemetri yedeği; verilmezse EVO_RUNS_DIR ortam değişkeni)"
        ),
    )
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
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2
    try:
        server = create_server(
            app,
            args.host,
            int(args.port),
            verbose=bool(args.verbose),
            ssl_certfile=args.ssl_cert,
            ssl_keyfile=args.ssl_key,
        )
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(_startup_error_message(exc, str(args.host), args.port), file=sys.stderr)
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
    if args.runs_root:
        print(f"  Koşum  : {Path(args.runs_root)}")
    print(f"  Motor  : ayrı süreç → python -m engine.worker --queue {args.queue}")
    # G16: sertifika bitişine 30 günden az kaldıysa uyarı satırı (best-effort).
    if args.ssl_cert:
        try:
            expiry_line = admin_tls.expiry_warning(args.ssl_cert)
        except Exception:  # noqa: BLE001 — uyarı asla başlangıcı engellemez
            expiry_line = None
        if expiry_line:
            print(f"  {expiry_line}")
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
