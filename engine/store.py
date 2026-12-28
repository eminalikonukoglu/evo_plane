"""W6 — Tek kuyruk (SQLite WAL) — ``engine.store``.

Kuyruk tek bir SQLite dosyasıdır (varsayılan ``artifacts/w6_queue/queue.sqlite3``).
Admin paneli (yazıcı: parti/iş ekleme, retry/iptal) ile bir veya daha çok
engine süreci (tüketici: ``claim`` → koş → ``complete``/``fail``) aynı dosyaya
bağlanır. WAL kipi + ``BEGIN IMMEDIATE`` yazma kilidi sayesinde:

* iki engine aynı işi **alamaz** (atomik seçim + durum güncellemesi tek yazma
  işleminde),
* okuyucular (admin paneli) yazıcıyı beklemez,
* engine çökerse lease süresi dolan işler bir sonraki ``claim``'de yeniden
  ``pending`` (veya deneme hakkı bittiyse ``failed``) olur.

Tablolar:

``meta``    — şema sürümü, oluşturma zamanı, varsayılan tanım paketi (JSON).
``batches`` — parti: etiket, kaynak (generated/csv), eksenler, tanım paketi
              (``aircraft_def`` + ``autopilot_def`` + ``options``) ve ``def_hash``.
``jobs``    — senaryo başına bir satır: senaryo JSON'u, durum, öncelik, deneme
              sayacı, lease, sonuç alanları (``outcome``, ``max_g``,
              ``failure_reasons_json``, ``summary_json``, ``wall_s``, ``run_dir``),
              kooperatif iptal işareti (``cancel_requested``) ve altyapı hatası
              bayrağı (``infra_failure``).
``workers`` — engine kayıtları: pid, durum, kalp atışı, parça/iş sayaçları.
``audit``   — denetim kayıtları (W6.2): zaman, aktör, eylem, hedef, ayrıntı.

Durumlar: ``pending → running → done | failed``; ``pending → canceled``;
``running → canceled`` (kooperatif iptal: ``request_cancel`` + ``cancel_running``);
``failed | canceled → pending`` (``retry_job``). ``done`` + ``reused=1``:
aynı fiziksel senaryo + aynı tanım paketiyle daha önce koşulmuş iş.

Şema sürümü ``w6_queue/3``: ``w6_queue/1`` ve ``w6_queue/2`` dosyaları açılışta
otomatik yükseltilir — önce yalnız ``meta`` tablosundaki sürüm okunur (bilinmeyen
ya da gelecek sürüm DDL çalıştırılmadan ``ValueError`` ile reddedilir), eski
sürümden yükseltmeden önce ``<queue>.bak-<eski_sürüm>-<ts>`` yedeği alınır
(``migration_note`` / ``migration_backup_path``), eksik ``jobs`` kolonları
(``cancel_requested`` + ``infra_failure``, varsayılan 0) ``PRAGMA
table_info(jobs)`` kontrolüyle ``ALTER TABLE jobs ADD COLUMN`` ile eklenir,
``audit`` tablosu ``CREATE TABLE IF NOT EXISTS`` ile kurulur.

Parti ekleme (``create_batch``): ``enqueue=False`` iken yeni (reuse edilmeyen)
işler aynı yazma işleminde ``canceled`` olarak eklenir (dönüşte
``pending=0``, ``canceled=n``); reuse kopyası yalnız ``infra_failure = 0 AND
error IS NULL`` bitmiş işlerden alınır, kopyanın ``summary_json`` içindeki
``scenario_id`` yeni kimliğe yazılır.

Adalet/yaşlanma (``claim(..., aging_s=3600.0)``): etkin öncelik
``priority + MAX(0.0, now - created_at) / aging_s``; yaşlı iş her ``aging_s``
saniyede +1 etkin öncelik kazanır. ``aging_s <= 0`` eski davranışa döner
(``priority DESC, id ASC``).

W6.3 değerlendirme agregasyonu (SQL tarafı; tüm satırlar belleğe yüklenmez):
``evaluation_aggregates``, ``breakdown_aggregates``, ``done_summaries``,
``scenario_map``, ``failure_reason_counts``. Değerlendirme sayaç/oranları,
``max_g`` dağılımı, ağırlıklı toplamlar ve ``done_summaries`` yalnız
``status='done' AND COALESCE(infra_failure,0)=0`` işleri kapsar
(``infra_failure=1`` uçuş sonucu sayılmaz; ``metrics.engine.evaluate`` ile
aynı payda); ``infra_failures`` sayacı ve ``counts.done`` tüm done işlerdir.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import secrets
import sqlite3
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Self

from scenarios.batch import scenario_hash

#: Kuyruk şeması sürümü (``meta.schema_version``).
QUEUE_SCHEMA_VERSION: str = "w6_queue/3"
#: Otomatik yükseltilebilen önceki şema sürümleri.
QUEUE_SCHEMA_VERSION_V1: str = "w6_queue/1"
QUEUE_SCHEMA_VERSION_V2: str = "w6_queue/2"
#: ``w6_queue/2`` ile eklenen ``jobs`` kolonları (ad, SQL tanımı).
_MIGRATION_JOB_COLUMNS: tuple[tuple[str, str], ...] = (
    ("cancel_requested", "INTEGER NOT NULL DEFAULT 0"),
    ("infra_failure", "INTEGER NOT NULL DEFAULT 0"),
)
#: ``w6_queue/3`` ile eklenen denetim (audit) tablosu.
_AUDIT_TABLE_SQL: str = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
)
"""
#: Denetim tablosu eylem süzgeci için indeks.
_AUDIT_INDEX_SQL: str = "CREATE INDEX IF NOT EXISTS idx_audit_action ON audit(action, id)"
#: ``list_audit(limit=...)`` üst sınırı (daha büyük değerler bu sayıya kırpılır).
AUDIT_LIST_MAX_LIMIT: int = 500
#: ``claim`` için varsayılan yaşlanma penceresi (sn): her 3600 sn'de +1 etkin öncelik.
DEFAULT_AGING_S: float = 3600.0
#: Kooperatif iptal gerekçesi (``cancel_running`` varsayılanı).
CANCEL_REASON_DEFAULT: str = "kullanıcı isteğiyle iptal edildi"
#: Lease'i dolmuş ``cancel_requested`` işler için iptal gerekçesi.
CANCEL_EXPIRED_REASON: str = "kullanıcı isteğiyle iptal edildi (lease doldu)"
#: ``complete(infra_failure=True)`` işlerine yazılan hata metni.
INFRA_FAILURE_ERROR: str = "altyapı hatası (watchdog/istisna düşmesi?)"
#: Geçerli iş durumları.
JOB_STATUSES: tuple[str, ...] = ("pending", "running", "done", "failed", "canceled")
#: Geçerli uçuş sonuçları (``flight_summary.outcome``).
JOB_OUTCOMES: tuple[str, ...] = ("full_success", "partial_success", "failure")
#: İş başına varsayılan deneme hakkı (ilk deneme + 1 tekrar).
DEFAULT_MAX_ATTEMPTS: int = 2
#: Tanım paketi seçeneklerinin varsayılanları.
DEFAULT_OPTIONS: dict[str, Any] = {"use_twin_commands": True, "cruise_speedup": 1.0}
#: Varsayılan kuyruk dosyası yolu (gitignored ``artifacts/`` altında).
DEFAULT_QUEUE_PATH: str = "artifacts/w6_queue/queue.sqlite3"
#: Varsayılan koşum çıktı kökü (gitignored).
DEFAULT_RUNS_ROOT: str = "artifacts/w6_runs"
#: ``breakdown_aggregates`` için varsayılan MTOW sınırı (kg).
DEFAULT_MTOW_KG: float = 12000.0
#: ``evaluation_aggregates`` p99 yüzdelik dilimi (``metrics.engine._percentile``).
_EVAL_P99: float = 0.99
#: ``breakdown_aggregates`` boyutları — ``admin.evaluation.DIMENSIONS`` ile birebir.
_EVAL_DIMENSIONS: tuple[tuple[str, str], ...] = (
    ("wind_speed_kt", "Rüzgâr hızı (kt)"),
    ("wind_direction_deg", "Rüzgâr yönü"),
    ("mass_kg", "Kütle"),
    ("failure_type", "Arıza türü"),
    ("failure_onset_phase", "Arıza başlangıç fazı"),
)
#: Rüzgâr hızı kovaları — ``admin.evaluation.WIND_SPEED_BUCKETS`` ile birebir.
_EVAL_WIND_SPEED_BUCKETS: tuple[str, ...] = ("0–10", "10–20", "20–30", "30–40", "40+")
#: Rüzgâr yönü kovaları — ``admin.evaluation.WIND_DIRECTION_*`` ile birebir.
_EVAL_WIND_DIRECTION_HEAD: str = "baş (0–45 veya 315–360)"
_EVAL_WIND_DIRECTION_CROSS: str = "yan (45–135 veya 225–315)"
_EVAL_WIND_DIRECTION_TAIL: str = "kuyruk (135–225)"
_EVAL_WIND_DIRECTION_BUCKETS: tuple[str, ...] = (
    _EVAL_WIND_DIRECTION_HEAD,
    _EVAL_WIND_DIRECTION_CROSS,
    _EVAL_WIND_DIRECTION_TAIL,
)
#: Kütle kovaları — ``admin.evaluation.MASS_*`` ile birebir.
_EVAL_MASS_UNDER: str = "≤ MTOW"
_EVAL_MASS_OVER: str = "> MTOW (aşırı yük)"
_EVAL_MASS_BUCKETS: tuple[str, ...] = (_EVAL_MASS_UNDER, _EVAL_MASS_OVER)
#: SQL kova ifadeleri (değer sayısal değilse/NULL ise kova üretilmez).
_EVAL_SPEED_EXPR: str = (
    "CASE WHEN json_type(scenario_json, '$.wind.speed_kt') IN ('integer', 'real') "
    "THEN CASE "
    f"WHEN json_extract(scenario_json, '$.wind.speed_kt') < 10.0 "
    f"THEN '{_EVAL_WIND_SPEED_BUCKETS[0]}' "
    f"WHEN json_extract(scenario_json, '$.wind.speed_kt') < 20.0 "
    f"THEN '{_EVAL_WIND_SPEED_BUCKETS[1]}' "
    f"WHEN json_extract(scenario_json, '$.wind.speed_kt') < 30.0 "
    f"THEN '{_EVAL_WIND_SPEED_BUCKETS[2]}' "
    f"WHEN json_extract(scenario_json, '$.wind.speed_kt') < 40.0 "
    f"THEN '{_EVAL_WIND_SPEED_BUCKETS[3]}' "
    f"ELSE '{_EVAL_WIND_SPEED_BUCKETS[4]}' END END"
)
_EVAL_DIRECTION_RAW: str = "json_extract(scenario_json, '$.wind.direction_deg')"
_EVAL_DIRECTION_DEG: str = (
    f"({_EVAL_DIRECTION_RAW} - 360.0 * floor({_EVAL_DIRECTION_RAW} / 360.0))"
)
_EVAL_DIRECTION_EXPR: str = (
    "CASE WHEN json_type(scenario_json, '$.wind.direction_deg') IN ('integer', 'real') "
    "THEN CASE "
    f"WHEN {_EVAL_DIRECTION_DEG} <= 45.0 OR {_EVAL_DIRECTION_DEG} >= 315.0 "
    f"THEN '{_EVAL_WIND_DIRECTION_HEAD}' "
    f"WHEN {_EVAL_DIRECTION_DEG} < 135.0 OR {_EVAL_DIRECTION_DEG} > 225.0 "
    f"THEN '{_EVAL_WIND_DIRECTION_CROSS}' "
    f"ELSE '{_EVAL_WIND_DIRECTION_TAIL}' END END"
)
_EVAL_MASS_EXPR: str = (
    "CASE WHEN json_type(scenario_json, '$.mass_kg') IN ('integer', 'real') "
    "THEN CASE WHEN json_extract(scenario_json, '$.mass_kg') <= :mtow "
    f"THEN '{_EVAL_MASS_UNDER}' ELSE '{_EVAL_MASS_OVER}' END END"
)
_EVAL_FAILURE_TYPE_EXPR: str = (
    "CASE WHEN json_type(scenario_json, '$.failure.type') = 'text' "
    "THEN NULLIF(TRIM(json_extract(scenario_json, '$.failure.type')), '') END"
)
_EVAL_ONSET_PHASE_EXPR: str = (
    "CASE WHEN json_type(scenario_json, '$.failure.onset_phase') = 'text' "
    "THEN NULLIF(TRIM(json_extract(scenario_json, '$.failure.onset_phase')), '') END"
)
#: Boyut → (SQL kova ifadesi, sabit kova sırası; boş demek (-n, key) sırası).
_EVAL_BUCKET_SQL: dict[str, tuple[str, tuple[str, ...]]] = {
    "wind_speed_kt": (_EVAL_SPEED_EXPR, _EVAL_WIND_SPEED_BUCKETS),
    "wind_direction_deg": (_EVAL_DIRECTION_EXPR, _EVAL_WIND_DIRECTION_BUCKETS),
    "mass_kg": (_EVAL_MASS_EXPR, _EVAL_MASS_BUCKETS),
    "failure_type": (_EVAL_FAILURE_TYPE_EXPR, ()),
    "failure_onset_phase": (_EVAL_ONSET_PHASE_EXPR, ()),
}
#: ``breakdown_aggregates`` kova toplam sorgusu (``{expr}`` kova ifadesidir).
#: ``n`` ve ``probability_sum`` kovadaki tüm işler; değerlendirme sayaçları,
#: ``max_g`` ve ağırlıklı toplamlar ``status='done' AND COALESCE(infra_failure,0)=0``
#: işler üzerindendir (``metrics.evaluate`` paydası: infra_failure uçuş sonucu sayılmaz).
_EVAL_BUCKET_AGG_SQL: str = (
    "SELECT bucket, COUNT(*) AS n, "
    "SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "THEN 1 ELSE 0 END) AS evaluated, "
    "SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND outcome = 'full_success' THEN 1 ELSE 0 END) AS full_success, "
    "SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND outcome = 'partial_success' THEN 1 ELSE 0 END) AS partial_success, "
    "SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND outcome = 'failure' THEN 1 ELSE 0 END) AS failure, "
    "COALESCE(SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND max_g IS NOT NULL THEN max_g ELSE 0.0 END), 0.0) AS max_g_sum, "
    "SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND max_g IS NOT NULL THEN 1 ELSE 0 END) AS max_g_count, "
    "COALESCE(SUM(CASE WHEN probability IS NOT NULL THEN probability ELSE 0.0 END), 0.0) "
    "AS probability_sum, "
    "COALESCE(SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND probability IS NOT NULL THEN probability ELSE 0.0 END), 0.0) AS weighted_done_mass, "
    "COALESCE(SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND probability IS NOT NULL AND outcome = 'full_success' THEN probability ELSE 0.0 END), "
    "0.0) AS weighted_success "
    "FROM (SELECT {expr} AS bucket, status, outcome, max_g, probability, infra_failure "
    "FROM jobs WHERE batch_id = :batch_id AND json_valid(scenario_json)) AS bucket_rows "
    "WHERE bucket IS NOT NULL GROUP BY bucket"
)
#: ``evaluation_aggregates`` ağırlıklı toplamlar (status='done' AND
#: COALESCE(infra_failure,0)=0 AND probability IS NOT NULL; infra_failure hariç).
_EVAL_WEIGHTED_SQL: str = (
    "SELECT "
    "COALESCE(SUM(CASE WHEN outcome = 'full_success' THEN probability ELSE 0.0 END), 0.0) "
    "AS success, "
    "COALESCE(SUM(CASE WHEN outcome = 'partial_success' THEN probability ELSE 0.0 END), 0.0) "
    "AS partial, "
    "COALESCE(SUM(CASE WHEN outcome = 'failure' THEN probability ELSE 0.0 END), 0.0) "
    "AS failure, "
    "COALESCE(SUM(CASE WHEN max_g IS NOT NULL THEN probability * max_g ELSE 0.0 END), 0.0) "
    "AS max_g_sum, "
    "COALESCE(SUM(CASE WHEN max_g IS NOT NULL THEN probability ELSE 0.0 END), 0.0) "
    "AS max_g_mass "
    "FROM jobs WHERE batch_id = ? AND status = 'done' AND COALESCE(infra_failure, 0) = 0 "
    "AND probability IS NOT NULL"
)
#: ``failure_reason_counts`` satır başına sebep sıra çarpanı (``id * N + key``).
_FAILURE_REASON_FIRST_SEEN_SCALE: int = 1_000_000
#: ``failure_reason_counts``: ``failure_reasons_json`` dizisindeki her öğeyi sayar.
#: Bozuk/JSON dizi olmayan satırlar (``json_valid`` + ``json_type = 'array'``)
#: atlanır; dizi/nesne öğeleri sayılmaz; skaler öğeler eski ``str(reason)``
#: davranışına uygun metne çevrilir (``null`` → ``"None"``, ``true`` → ``"True"``).
_FAILURE_REASON_COUNTS_SQL: str = (
    "SELECT reason, COUNT(*) AS n, MIN(first_seen) AS first_seen FROM ("
    "SELECT CASE je.type WHEN 'null' THEN 'None' WHEN 'true' THEN 'True' "
    "WHEN 'false' THEN 'False' ELSE CAST(je.value AS TEXT) END AS reason, "
    f"jobs.id * {_FAILURE_REASON_FIRST_SEEN_SCALE} + CAST(je.key AS INTEGER) AS first_seen "
    "FROM jobs, json_each(CASE WHEN json_valid(jobs.failure_reasons_json) "
    "THEN CASE WHEN json_type(jobs.failure_reasons_json) = 'array' "
    "THEN jobs.failure_reasons_json ELSE '[]' END ELSE '[]' END) AS je "
    "WHERE jobs.batch_id = ? AND je.type IN "
    "('null', 'true', 'false', 'integer', 'real', 'text')"
    ") AS exploded WHERE reason IS NOT NULL "
    "GROUP BY reason ORDER BY n DESC, first_seen ASC LIMIT ?"
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'generated',
    created_at REAL NOT NULL,
    seed INTEGER,
    mode TEXT,
    axes_json TEXT,
    scenario_count INTEGER NOT NULL,
    def_hash TEXT NOT NULL,
    def_json TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    scenario_id TEXT NOT NULL,
    scenario_hash TEXT NOT NULL,
    def_hash TEXT NOT NULL,
    scenario_json TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    probability REAL,
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'done', 'failed', 'canceled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 2,
    lease_token TEXT,
    lease_expires_at REAL,
    worker_id TEXT,
    available_at REAL NOT NULL DEFAULT 0,
    error TEXT,
    reused INTEGER NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    infra_failure INTEGER NOT NULL DEFAULT 0,
    outcome TEXT,
    max_g REAL,
    failure_reasons_json TEXT,
    summary_json TEXT,
    wall_s REAL,
    run_dir TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, priority DESC, id);
CREATE INDEX IF NOT EXISTS idx_jobs_batch ON jobs(batch_id, id);
CREATE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(scenario_hash, def_hash, status);
CREATE TABLE IF NOT EXISTS workers (
    worker_id TEXT PRIMARY KEY,
    pid INTEGER,
    host TEXT,
    started_at REAL,
    heartbeat_at REAL,
    status TEXT NOT NULL DEFAULT 'idle',
    current_job TEXT,
    chunks_done INTEGER NOT NULL DEFAULT 0,
    jobs_done INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0,
    info TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit(action, id);
"""


def canonical_json(payload: Any) -> str:
    """Deterministik JSON (anahtar sıralı, sık, UTF-8)."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def normalize_def_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Tanım paketini (``aircraft_def`` + ``autopilot_def`` + ``options``) doğrular.

    Raises:
        TypeError: Paket/blok tipleri hatalıysa.
        ValueError: Zorunlu bloklar eksik ya da seçenek değerleri geçersizse.
    """
    if not isinstance(bundle, dict):
        raise TypeError(f"def_bundle sözlük olmalı: {type(bundle).__name__}")
    aircraft_def = bundle.get("aircraft_def")
    autopilot_def = bundle.get("autopilot_def")
    options_in = bundle.get("options") or {}
    if not isinstance(aircraft_def, dict) or not aircraft_def:
        raise ValueError("def_bundle.aircraft_def boş olmayan sözlük olmalı")
    if not isinstance(autopilot_def, dict) or not autopilot_def:
        raise ValueError("def_bundle.autopilot_def boş olmayan sözlük olmalı")
    if not isinstance(options_in, dict):
        raise TypeError("def_bundle.options sözlük olmalı")
    # not: tip hataları TypeError, değer hataları ValueError (ruff TRY004).
    unknown = sorted(set(options_in) - set(DEFAULT_OPTIONS))
    if unknown:
        raise ValueError(f"bilinmeyen seçenekler: {unknown} (izinli: {list(DEFAULT_OPTIONS)})")
    options = dict(DEFAULT_OPTIONS)
    options.update(options_in)
    if not isinstance(options["use_twin_commands"], bool):
        raise TypeError("options.use_twin_commands boolean olmalı")
    speedup = options["cruise_speedup"]
    if isinstance(speedup, bool) or not isinstance(speedup, (int, float)):
        raise TypeError("options.cruise_speedup sonlu ve pozitif sayı olmalı")
    speedup_f = float(speedup)
    if not math.isfinite(speedup_f) or speedup_f <= 0.0:
        raise ValueError("options.cruise_speedup sonlu ve pozitif sayı olmalı")
    options["cruise_speedup"] = speedup_f
    return {"aircraft_def": aircraft_def, "autopilot_def": autopilot_def, "options": options}


def def_bundle_hash(bundle: dict[str, Any]) -> str:
    """Normalize tanım paketinin SHA-256 özeti (fiziksel bağlam anahtarı)."""
    normalized = normalize_def_bundle(bundle)
    return hashlib.sha256(canonical_json(normalized).encode("utf-8")).hexdigest()


def _row_normalize(raw: Any) -> dict[str, Any]:
    """``BatchRow``/sözlük girdisini ``{scenario, label, notes, probability}``e çevirir."""
    if hasattr(raw, "to_dict"):
        data = raw.to_dict()
    elif isinstance(raw, dict):
        data = raw
    else:
        raise TypeError(f"parti satırı BatchRow ya da sözlük olmalı: {type(raw).__name__}")
    if "scenario" in data and isinstance(data.get("scenario"), dict):
        scenario = data["scenario"]
        label = str(data.get("label") or "")
        notes = str(data.get("notes") or "")
        probability = data.get("probability")
    elif "scenario_id" in data and "wind" in data:
        scenario = data
        label, notes, probability = "", "", None
    else:
        raise ValueError("parti satırında 'scenario' sözlüğü yok")
    if probability is not None:
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise TypeError(f"probability sayı olmalı: {probability!r}")
        probability = float(probability)
        if not math.isfinite(probability) or probability < 0.0:
            raise ValueError(f"probability sonlu ve ≥ 0 olmalı: {probability!r}")
    return {"scenario": scenario, "label": label, "notes": notes, "probability": probability}


def _safe_json_loads(raw: Any, default: Any) -> Any:
    """Bozuk/eksik JSON'da çökmeden ``default`` döndürür (okuma tarafı dayanıklılığı)."""
    if raw is None:
        return default
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return default
    if not isinstance(raw, str):
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _json_dict_or_empty(raw: Any) -> dict[str, Any]:
    """JSON nesnesi çözülürse onu, değilse boş sözlük döndürür."""
    loaded = _safe_json_loads(raw, None)
    return loaded if isinstance(loaded, dict) else {}


def _like_escape(text: str) -> str:
    """``LIKE`` deseni için ``%``, ``_`` ve ``\\`` kaçışlar (``ESCAPE '\\'`` ile)."""
    return str(text).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class QueueStore:
    """SQLite (WAL) tek kuyruk deposu.

    Örneklem kısa ömürlüdür (istek/işlem başına açılabilir); bağlantı
    ``with QueueStore(path) as store:`` ile kapatılır. Tüm yazma işlemleri
    ``BEGIN IMMEDIATE`` ile serileştirilir; okumalar çok okuyuculu WAL'den
    geçer.
    """

    def __init__(self, path: str | Path, *, timeout_s: float = 30.0) -> None:
        self.path = Path(path)
        self.timeout_s = float(timeout_s)
        #: Bu açılışta yapılan şema yükseltmesinin notu (ör. ``"w6_queue/2 → w6_queue/3"``).
        self.migration_note: str | None = None
        #: Yükseltme öncesi alınan yedeğin yolu (yükseltme yoksa ``None``).
        self.migration_backup_path: str | None = None
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), timeout=self.timeout_s, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute(f"PRAGMA busy_timeout={int(self.timeout_s * 1000)}")
            if str(self.path) != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------ yaşam döngüsü
    def close(self) -> None:
        """Bağlantıyı kapatır (idempotent)."""
        try:
            self._conn.close()
        except sqlite3.Error:  # pragma: no cover — zaten kapalı
            pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Yazma işlemi: ``BEGIN IMMEDIATE`` → COMMIT/ROLLBACK."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def _read_schema_version(self) -> str | None:
        """Yalnız ``meta`` tablosundan ``schema_version`` okur (hiçbir DDL çalıştırmaz).

        ``meta`` tablosu yoksa (yeni dosya) ``None`` döner.
        """
        has_meta = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
        ).fetchone()
        if has_meta is None:
            return None
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        return None if row is None else str(row["value"])

    def _init_schema(self) -> None:
        existing = self._read_schema_version()
        if existing is None:
            # Yeni kuyruk (ya da meta.schema_version'sız boş dosya): şemayı kur.
            self._conn.executescript(_SCHEMA_SQL)
            with self._tx() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                    (QUEUE_SCHEMA_VERSION,),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO meta(key, value) VALUES ('created_at', ?)",
                    (repr(time.time()),),
                )
        elif existing == QUEUE_SCHEMA_VERSION:
            # Güncel sürüm: eksik yardımcı tablolar varsa tamamla (idempotent DDL).
            self._conn.executescript(_SCHEMA_SQL)
        elif existing in (QUEUE_SCHEMA_VERSION_V1, QUEUE_SCHEMA_VERSION_V2):
            self._backup_before_migration(existing)
            self._migrate_to_current()
            self.migration_note = f"{existing} → {QUEUE_SCHEMA_VERSION}"
        else:
            raise ValueError(
                f"kuyruk şeması uyumsuz: dosyada {existing!r}, bu kod {QUEUE_SCHEMA_VERSION!r} bekliyor ({self.path})"
            )

    def _backup_before_migration(self, old_version: str) -> Path:
        """Yükseltme öncesi kuyruk dosyasının SQLite yedek kopyasını alır.

        Dosya adı ``<queue>.bak-<eski_sürüm>-<ts>`` (ör. ``queue.sqlite3.bak-2-20261222-120000``).
        WAL içeriği ``Connection.backup`` ile tek dosyaya kopyalanır.
        """
        short = old_version.rsplit("/", 1)[-1] or old_version
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        candidate = Path(f"{self.path}.bak-{short}-{stamp}")
        counter = 1
        while candidate.exists():
            candidate = Path(f"{self.path}.bak-{short}-{stamp}-{counter}")
            counter += 1
        dest = sqlite3.connect(str(candidate))
        try:
            self._conn.backup(dest)
            dest.commit()
        finally:
            dest.close()
        self.migration_backup_path = str(candidate)
        return candidate

    def _migrate_to_current(self) -> None:
        """``w6_queue/1`` ya da ``w6_queue/2`` dosyasını yerinde ``w6_queue/3``'e yükseltir.

        Eksik ``jobs`` kolonları ``PRAGMA table_info(jobs)`` kontrolüyle eklenir,
        ``audit`` tablosu + indeksi ``CREATE ... IF NOT EXISTS`` ile kurulur ve
        ``meta.schema_version`` güncellenir (tek yazma işlemi).
        """
        with self._tx() as conn:
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(jobs)")}
            for name, definition in _MIGRATION_JOB_COLUMNS:
                if name not in columns:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
            conn.execute(_AUDIT_TABLE_SQL)
            conn.execute(_AUDIT_INDEX_SQL)
            conn.execute(
                "UPDATE meta SET value = ? WHERE key = 'schema_version'",
                (QUEUE_SCHEMA_VERSION,),
            )

    # ------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        """``meta`` tablosundan değer okur."""
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        """``meta`` tablosuna yazar."""
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def get_default_def(self) -> dict[str, Any] | None:
        """Kuyruk düzeyinde varsayılan tanım paketi (yoksa ``None``)."""
        raw = self.get_meta("default_def")
        if not raw:
            return None
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(loaded, dict):
            return None
        try:
            return normalize_def_bundle(loaded)
        except (TypeError, ValueError, KeyError):
            return None

    def set_default_def(self, bundle: dict[str, Any]) -> dict[str, Any]:
        """Varsayılan tanım paketini doğrulayıp kaydeder."""
        normalized = normalize_def_bundle(bundle)
        self.set_meta("default_def", canonical_json(normalized))
        return normalized

    # ------------------------------------------------------------ denetim (audit)
    def add_audit(
        self,
        actor: str,
        action: str,
        *,
        target: str = "",
        detail: str = "",
        now: float | None = None,
    ) -> int:
        """Denetim kaydı ekler ve satır kimliğini (``id``) döndürür.

        Args:
            actor: İşlemi yapan (ör. panel kullanıcısı, ``"engine"``, ``"cli"``).
            action: Eylem adı (ör. ``"retry_job"``, ``"cancel_batch"``).
            target: Hedef kimlik (ör. iş/parti kimliği; varsayılan boş).
            detail: Serbest ayrıntı metni (varsayılan boş).
            now: Test enjeksiyonu (varsayılan ``time.time()``).
        """
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO audit(at, actor, action, target, detail) VALUES (?, ?, ?, ?, ?)",
                (ts, str(actor), str(action), str(target), str(detail)),
            )
            audit_id = int(cur.lastrowid)
        return audit_id

    def list_audit(
        self,
        *,
        limit: int = 50,
        action: str | None = None,
        actor: str | None = None,
    ) -> list[dict[str, Any]]:
        """Denetim kayıtları (en yeni önce: ``at DESC, id DESC``).

        Args:
            limit: En çok kaç kayıt (1..``AUDIT_LIST_MAX_LIMIT``). ``< 1`` →
                ``ValueError``; üst sınırı aşan değer 500'e kırpılır.
            action: Yalnız bu eylemin kayıtları (``None`` → tümü).
            actor: Yalnız bu aktörün kayıtları (tam eşleşme; ``None`` → tümü).

        Returns:
            ``{"id", "at", "actor", "action", "target", "detail"}`` sözlükleri.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit ≥ 1 tam sayı olmalı")
        capped = min(int(limit), AUDIT_LIST_MAX_LIMIT)
        sql = "SELECT id, at, actor, action, target, detail FROM audit"
        clauses: list[str] = []
        params: list[Any] = []
        if action is not None:
            clauses.append("action = ?")
            params.append(action)
        if actor is not None:
            clauses.append("actor = ?")
            params.append(actor)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY at DESC, id DESC LIMIT ?"
        params.append(capped)
        rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "id": int(row["id"]),
                "at": float(row["at"]),
                "actor": str(row["actor"]),
                "action": str(row["action"]),
                "target": str(row["target"]),
                "detail": str(row["detail"]),
            }
            for row in rows
        ]

    def prune_audit(self, older_than_days: float, *, now: float | None = None) -> int:
        """``at < now − older_than_days * 86400`` olan denetim kayıtlarını siler.

        Args:
            older_than_days: Gün cinsinden eşik (sonlu ve ≥ 0 olmalı; aksi
                ``ValueError``).
            now: Referans zaman (``None`` → ``time.time()``).

        Returns:
            Silinen kayıt sayısı.
        """
        try:
            days = float("nan") if isinstance(older_than_days, bool) else float(older_than_days)
        except (TypeError, ValueError) as exc:
            raise ValueError("older_than_days sonlu ve ≥ 0 sayı olmalı") from exc
        if not math.isfinite(days) or days < 0.0:
            raise ValueError("older_than_days sonlu ve ≥ 0 sayı olmalı")
        ts = time.time() if now is None else float(now)
        cutoff = ts - days * 86400.0
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM audit WHERE at < ?", (cutoff,))
        return int(cur.rowcount)

    # ------------------------------------------------------------ partiler
    def create_batch(
        self,
        rows: Sequence[Any],
        *,
        def_bundle: dict[str, Any],
        label: str = "",
        notes: str = "",
        source: str = "generated",
        seed: int | None = None,
        mode: str | None = None,
        axes: dict[str, Any] | None = None,
        priority: int = 0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        reuse: bool = True,
        enqueue: bool = True,
        batch_meta: dict[str, Any] | None = None,
        batch_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Yeni parti + iş satırlarını tek işlemde ekler (isteğe bağlı reuse).

        Args:
            rows: ``BatchRow`` ya da ``{"scenario", "label", "notes", "probability"}``.
            def_bundle: ``{"aircraft_def", "autopilot_def", "options"}``.
            label: Parti etiketi (panelde görünür).
            source: ``"generated"`` | ``"csv"`` | ``"manual"``.
            seed, mode, axes: Üretim üst verisi (parti kaydına yazılır).
            priority: İş önceliği (büyük önce).
            max_attempts: İş başına deneme hakkı (≥ 1).
            reuse: Aynı fiziksel senaryo + aynı tanım paketiyle başarıyla bitmiş
                (``done``, ``infra_failure=0``, ``error IS NULL``) iş varsa
                sonucu kopyala (``done`` + ``reused=1``); yoksa ``pending``.
            enqueue: ``False`` → yeni (reuse edilmeyen) işler aynı yazma
                işleminde ``canceled`` olarak eklenir (``pending=0``,
                ``canceled=n``); reuse edilen ``done`` işler ``done`` kalır.
            batch_meta: Ek üst veri (ör. içe aktarma hataları, kaynak dosya adı).
            batch_id / now: Test enjeksiyonu (varsayılan: zaman damgalı rastgele).

        Returns:
            ``{"batch_id", "count", "pending", "reused", "canceled", "def_hash"}``
            — ``pending`` kuyruğa giren (``enqueue=False`` iken 0), ``canceled``
            doğrudan iptal edilmiş yeni iş sayısıdır.

        Raises:
            ValueError: Boş parti, yinelenen ``scenario_id``, geçersiz
                ``max_attempts``/``source``/``probability`` ya da tanım paketi.
        """
        if not rows:
            raise ValueError("parti boş olamaz (en az bir senaryo satırı)")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts ≥ 1 tam sayı olmalı")
        if source not in ("generated", "csv", "manual"):
            raise ValueError(f"bilinmeyen kaynak: {source!r}")
        normalized_def = normalize_def_bundle(def_bundle)
        def_hash = def_bundle_hash(normalized_def)
        ts = time.time() if now is None else float(now)
        prepared: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, raw in enumerate(rows):
            item = _row_normalize(raw)
            scenario = item["scenario"]
            sid = scenario.get("scenario_id")
            if not isinstance(sid, str) or not sid:
                raise ValueError(f"satır {idx}: scenario_id eksik/boş")
            if sid in seen_ids:
                raise ValueError(f"yinelenen scenario_id: {sid!r} (satır {idx})")
            seen_ids.add(sid)
            item["scenario_id"] = sid
            item["scenario_hash"] = scenario_hash(scenario)
            prepared.append(item)

        pending = 0
        reused = 0
        canceled = 0
        with self._tx() as conn:
            if batch_id is None:
                stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(ts))
                while True:
                    candidate = f"b{stamp}-{secrets.token_hex(2)}"
                    exists = conn.execute(
                        "SELECT 1 FROM batches WHERE batch_id = ?", (candidate,)
                    ).fetchone()
                    if exists is None:
                        batch_id = candidate
                        break
            else:
                exists = conn.execute(
                    "SELECT 1 FROM batches WHERE batch_id = ?", (batch_id,)
                ).fetchone()
                if exists is not None:
                    raise ValueError(f"batch_id zaten var: {batch_id!r}")
            conn.execute(
                "INSERT INTO batches(batch_id, label, notes, source, created_at, seed, mode, "
                "axes_json, scenario_count, def_hash, def_json, options_json, meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    batch_id,
                    str(label),
                    str(notes),
                    source,
                    ts,
                    seed,
                    mode,
                    canonical_json(axes) if axes is not None else None,
                    len(prepared),
                    def_hash,
                    canonical_json(normalized_def),
                    canonical_json(normalized_def["options"]),
                    canonical_json(batch_meta or {}),
                ),
            )
            for item in prepared:
                scenario = item["scenario"]
                scenario_json = canonical_json(scenario)
                reuse_row = None
                if reuse:
                    reuse_row = conn.execute(
                        "SELECT outcome, max_g, failure_reasons_json, summary_json, wall_s, "
                        "run_dir FROM jobs WHERE scenario_hash = ? "
                        "AND def_hash = ? AND status = 'done' AND summary_json IS NOT NULL "
                        "AND infra_failure = 0 AND error IS NULL "
                        "ORDER BY id DESC LIMIT 1",
                        (item["scenario_hash"], def_hash),
                    ).fetchone()
                if reuse_row is not None:
                    reused += 1
                    summary_json = reuse_row["summary_json"]
                    copied_summary = _safe_json_loads(summary_json, None)
                    if isinstance(copied_summary, dict):
                        copied_summary = dict(copied_summary)
                        copied_summary["scenario_id"] = item["scenario_id"]
                        summary_json = canonical_json(copied_summary)
                    conn.execute(
                        "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, "
                        "scenario_json, label, notes, probability, priority, status, attempts, "
                        "max_attempts, reused, outcome, max_g, failure_reasons_json, summary_json, "
                        "wall_s, run_dir, infra_failure, error, created_at, finished_at, "
                        "updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'done', 0, ?, 1, ?, ?, ?, ?, ?, ?, "
                        "0, NULL, ?, ?, ?)",
                        (
                            batch_id,
                            item["scenario_id"],
                            item["scenario_hash"],
                            def_hash,
                            scenario_json,
                            item["label"],
                            item["notes"],
                            item["probability"],
                            int(priority),
                            max_attempts,
                            reuse_row["outcome"],
                            reuse_row["max_g"],
                            reuse_row["failure_reasons_json"],
                            summary_json,
                            reuse_row["wall_s"],
                            reuse_row["run_dir"],
                            ts,
                            ts,
                            ts,
                        ),
                    )
                elif enqueue:
                    pending += 1
                    conn.execute(
                        "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, "
                        "scenario_json, label, notes, probability, priority, status, attempts, "
                        "max_attempts, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)",
                        (
                            batch_id,
                            item["scenario_id"],
                            item["scenario_hash"],
                            def_hash,
                            scenario_json,
                            item["label"],
                            item["notes"],
                            item["probability"],
                            int(priority),
                            max_attempts,
                            ts,
                            ts,
                        ),
                    )
                else:
                    canceled += 1
                    conn.execute(
                        "INSERT INTO jobs(batch_id, scenario_id, scenario_hash, def_hash, "
                        "scenario_json, label, notes, probability, priority, status, attempts, "
                        "max_attempts, cancel_requested, created_at, finished_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'canceled', 0, ?, 0, ?, ?, ?)",
                        (
                            batch_id,
                            item["scenario_id"],
                            item["scenario_hash"],
                            def_hash,
                            scenario_json,
                            item["label"],
                            item["notes"],
                            item["probability"],
                            int(priority),
                            max_attempts,
                            ts,
                            ts,
                            ts,
                        ),
                    )
        return {
            "batch_id": batch_id,
            "count": len(prepared),
            "pending": pending,
            "reused": reused,
            "canceled": canceled,
            "def_hash": def_hash,
        }

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        """Parti kaydını (tanım paketi çözülmüş) döndürür."""
        row = self._conn.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
        if row is None:
            return None
        return self._batch_dict(row)

    @staticmethod
    def _batch_dict(row: sqlite3.Row) -> dict[str, Any]:
        def_json = json.loads(row["def_json"])
        return {
            "batch_id": row["batch_id"],
            "label": row["label"],
            "notes": row["notes"],
            "source": row["source"],
            "created_at": row["created_at"],
            "seed": row["seed"],
            "mode": row["mode"],
            "axes": json.loads(row["axes_json"]) if row["axes_json"] else None,
            "scenario_count": row["scenario_count"],
            "def_hash": row["def_hash"],
            "def_bundle": def_json,
            "options": json.loads(row["options_json"]) if row["options_json"] else {},
            "meta": json.loads(row["meta_json"]) if row["meta_json"] else {},
        }

    def list_batches(self) -> list[dict[str, Any]]:
        """Tüm partiler + durum/sonuç sayaçları (en yeni önce)."""
        rows = self._conn.execute("SELECT * FROM batches ORDER BY created_at DESC, batch_id DESC").fetchall()
        agg_rows = self._conn.execute(
            "SELECT batch_id, status, outcome, COUNT(*) AS n, AVG(max_g) AS avg_g, "
            "SUM(CASE WHEN reused = 1 THEN 1 ELSE 0 END) AS reused FROM jobs GROUP BY batch_id, status, outcome"
        ).fetchall()
        agg: dict[str, dict[str, Any]] = {}
        for ar in agg_rows:
            bucket = agg.setdefault(
                str(ar["batch_id"]),
                {
                    "total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "canceled": 0,
                    "full_success": 0, "partial_success": 0, "failure_outcome": 0, "reused": 0,
                    "_g_sum": 0.0, "_g_n": 0,
                },
            )
            status = str(ar["status"])
            count = int(ar["n"])
            bucket["total"] += count
            bucket[status] = bucket.get(status, 0) + count
            bucket["reused"] += int(ar["reused"] or 0)
            if status == "done":
                outcome = ar["outcome"]
                if outcome == "full_success":
                    bucket["full_success"] += count
                elif outcome == "partial_success":
                    bucket["partial_success"] += count
                elif outcome == "failure":
                    bucket["failure_outcome"] += count
                if ar["avg_g"] is not None:
                    bucket["_g_sum"] += float(ar["avg_g"]) * count
                    bucket["_g_n"] += count
        out: list[dict[str, Any]] = []
        for row in rows:
            item = self._batch_dict(row)
            bucket = agg.get(item["batch_id"])
            if bucket is None:
                bucket = {
                    "total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "canceled": 0,
                    "full_success": 0, "partial_success": 0, "failure_outcome": 0, "reused": 0,
                    "_g_sum": 0.0, "_g_n": 0,
                }
            g_n = bucket.pop("_g_n")
            g_sum = bucket.pop("_g_sum")
            bucket["avg_max_g"] = (g_sum / g_n) if g_n else None
            evaluated = bucket["done"]
            bucket["evaluated"] = evaluated
            bucket["full_success_rate"] = (
                bucket["full_success"] / evaluated if evaluated else None
            )
            item["counts"] = bucket
            # Tanım paketinin büyük gövdesi liste yanıtına girmez (özet yeter).
            item.pop("def_bundle", None)
            out.append(item)
        return out

    def batch_rows(self, batch_id: str) -> list[dict[str, Any]]:
        """Partinin senaryo satırlarını (CSV yeniden dışa aktarımı için) döndürür."""
        rows = self._conn.execute(
            "SELECT scenario_json, label, notes, probability FROM jobs WHERE batch_id = ? ORDER BY id ASC",
            (batch_id,),
        ).fetchall()
        return [
            {
                "scenario": json.loads(r["scenario_json"]),
                "label": r["label"],
                "notes": r["notes"],
                "probability": r["probability"],
            }
            for r in rows
        ]

    def delete_batch(self, batch_id: str) -> int:
        """Partiyi ve işlerini siler; çalışan iş varsa ``ValueError``."""
        with self._tx() as conn:
            exists = conn.execute("SELECT 1 FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
            if exists is None:
                raise KeyError(f"parti bulunamadı: {batch_id!r}")
            running = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE batch_id = ? AND status = 'running'", (batch_id,)
            ).fetchone()["n"]
            if running:
                raise ValueError(
                    f"partide {running} çalışan iş var; önce iptal edin ya da bitmesini bekleyin"
                )
            deleted = conn.execute("DELETE FROM jobs WHERE batch_id = ?", (batch_id,)).rowcount
            conn.execute("DELETE FROM batches WHERE batch_id = ?", (batch_id,))
        return int(deleted)

    def set_batch_notes(self, batch_id: str, notes: str) -> bool:
        """Partinin notunu günceller; parti yoksa ``False`` döner."""
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE batches SET notes = ? WHERE batch_id = ?", (str(notes), batch_id)
            )
        return cur.rowcount == 1

    # ------------------------------------------------------------ işler: engine tarafı
    def _reclaim_expired(self, conn: sqlite3.Connection, ts: float) -> None:
        """Lease süresi dolmuş ``running`` işleri kurtarır (canceled/pending/failed)."""
        conn.execute(
            "UPDATE jobs SET status = 'canceled', lease_token = NULL, lease_expires_at = NULL, "
            "worker_id = NULL, cancel_requested = 0, error = ?, finished_at = ?, updated_at = ? "
            "WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ? "
            "AND cancel_requested = 1",
            (CANCEL_EXPIRED_REASON, ts, ts, ts),
        )
        conn.execute(
            "UPDATE jobs SET status = 'pending', lease_token = NULL, lease_expires_at = NULL, "
            "worker_id = NULL, available_at = ?, updated_at = ?, "
            "error = COALESCE(error, 'lease süresi doldu — işçi yanıt vermedi') "
            "WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ? "
            "AND attempts < max_attempts AND cancel_requested = 0",
            (ts, ts, ts),
        )
        conn.execute(
            "UPDATE jobs SET status = 'failed', lease_token = NULL, lease_expires_at = NULL, "
            "error = COALESCE(error, 'lease süresi doldu — deneme hakkı bitti'), finished_at = ?, "
            "updated_at = ? WHERE status = 'running' AND lease_expires_at IS NOT NULL "
            "AND lease_expires_at < ? AND attempts >= max_attempts AND cancel_requested = 0",
            (ts, ts, ts),
        )

    def claim(
        self,
        *,
        limit: int,
        worker_id: str,
        lease_s: float = 600.0,
        now: float | None = None,
        aging_s: float = DEFAULT_AGING_S,
    ) -> list[dict[str, Any]]:
        """Kuyruktan en çok ``limit`` bekleyen işi atomik olarak sahiplenir.

        Önce lease'i dolmuş ``running`` işler kurtarılır; sonra etkin öncelik
        ve id sırasına göre ``pending`` işler seçilir, tek ``BEGIN IMMEDIATE``
        işleminde ``running`` yapılır (``attempts`` +1, lease token + süre).
        İki engine aynı işi alamaz.

        Adalet/yaşlanma: ``aging_s > 0`` iken etkin öncelik
        ``priority + MAX(0.0, now - created_at) / aging_s``dir; yaşlı iş her
        ``aging_s`` saniyede +1 etkin öncelik kazanır (eşitlikte ``id ASC``).
        ``aging_s <= 0`` eski davranışı verir: ``priority DESC, id ASC``.
        ``available_at <= now`` ve ``cancel_requested = 0`` süzgeçleri aynıdır.

        Returns:
            İş sözlükleri: ``id, batch_id, scenario_id, scenario, label, notes,
            probability, priority, attempts, max_attempts, scenario_hash,
            def_hash, lease_token``.
        """
        if limit < 1:
            raise ValueError("limit ≥ 1 olmalı")
        ts = time.time() if now is None else float(now)
        aging = float(aging_s)
        if aging > 0.0:
            order_sql = "(priority + MAX(0.0, (? - created_at)) / ?) DESC, id ASC"
            order_params: list[Any] = [ts, aging]
        else:
            order_sql = "priority DESC, id ASC"
            order_params = []
        lease_token = f"{worker_id}:{secrets.token_hex(4)}"
        with self._tx() as conn:
            self._reclaim_expired(conn, ts)
            picked = conn.execute(
                "SELECT id FROM jobs WHERE status = 'pending' AND cancel_requested = 0 "
                f"AND available_at <= ? ORDER BY {order_sql} LIMIT ?",
                [ts, *order_params, int(limit)],
            ).fetchall()
            ids = [int(r["id"]) for r in picked]
            if not ids:
                return []
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"UPDATE jobs SET status = 'running', attempts = attempts + 1, lease_token = ?, "
                f"lease_expires_at = ?, worker_id = ?, started_at = COALESCE(started_at, ?), "
                f"updated_at = ?, error = NULL WHERE id IN ({placeholders}) AND status = 'pending' "
                f"AND cancel_requested = 0",
                [lease_token, ts + float(lease_s), worker_id, ts, ts, *ids],
            )
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE id IN ({placeholders}) ORDER BY {order_sql}",
                [*ids, *order_params],
            ).fetchall()
        claimed: list[dict[str, Any]] = []
        for row in rows:
            if row["lease_token"] != lease_token:
                continue
            claimed.append(self._claim_dict(row))
        return claimed

    @staticmethod
    def _claim_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "batch_id": row["batch_id"],
            "scenario_id": row["scenario_id"],
            "scenario": json.loads(row["scenario_json"]),
            "label": row["label"],
            "notes": row["notes"],
            "probability": row["probability"],
            "priority": int(row["priority"]),
            "attempts": int(row["attempts"]),
            "max_attempts": int(row["max_attempts"]),
            "scenario_hash": row["scenario_hash"],
            "def_hash": row["def_hash"],
            "lease_token": row["lease_token"],
            "worker_id": row["worker_id"],
        }

    def renew_lease(
        self, job_ids: Sequence[int], *, lease_token: str, lease_s: float = 600.0, now: float | None = None
    ) -> int:
        """Sahiplenilmiş işlerin lease süresini uzatır (uzun parça koşumları için)."""
        if not job_ids:
            return 0
        ts = time.time() if now is None else float(now)
        placeholders = ",".join("?" for _ in job_ids)
        with self._tx() as conn:
            cur = conn.execute(
                f"UPDATE jobs SET lease_expires_at = ?, updated_at = ? WHERE id IN ({placeholders}) "
                f"AND status = 'running' AND lease_token = ?",
                [ts + float(lease_s), ts, *job_ids, lease_token],
            )
        return int(cur.rowcount)

    def complete(
        self,
        job_id: int,
        *,
        lease_token: str,
        summary: dict[str, Any],
        run_dir: str | None = None,
        wall_s: float | None = None,
        now: float | None = None,
        infra_failure: bool = False,
    ) -> bool:
        """İşi ``done`` yapar ve ``flight_summary`` sonucunu yazar.

        Args:
            infra_failure: ``True`` → sonuç ``done`` kalır ama ``infra_failure=1``
                ve ``error`` altyapı hatası metniyle işaretlenir (watchdog/istisna
                düşmesi); özet olduğu gibi saklanır.

        Returns:
            Güncelleme uygulandıysa ``True`` (iş hâlâ bu lease ile ``running``
            olmalı; aksi halde lease kaybedilmiştir → ``False``).
        """
        if not isinstance(summary, dict):
            raise TypeError(f"summary sözlük olmalı: {type(summary).__name__}")
        ts = time.time() if now is None else float(now)
        outcome = summary.get("outcome")
        if outcome not in JOB_OUTCOMES:
            raise ValueError(f"geçersiz outcome: {outcome!r} (izinli: {list(JOB_OUTCOMES)})")
        max_g = summary.get("max_g")
        if isinstance(max_g, bool) or not isinstance(max_g, (int, float)):
            max_g = None
        reasons = summary.get("failure_reasons")
        if not isinstance(reasons, list):
            reasons = []
        infra_flag = 1 if infra_failure else 0
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'done', outcome = ?, max_g = ?, failure_reasons_json = ?, "
                "summary_json = ?, wall_s = ?, run_dir = ?, finished_at = ?, updated_at = ?, "
                "lease_token = NULL, lease_expires_at = NULL, cancel_requested = 0, "
                "infra_failure = ?, error = ? "
                "WHERE id = ? AND status = 'running' AND lease_token = ?",
                (
                    outcome,
                    None if max_g is None else float(max_g),
                    canonical_json(reasons),
                    canonical_json(summary),
                    None if wall_s is None else float(wall_s),
                    run_dir,
                    ts,
                    ts,
                    infra_flag,
                    INFRA_FAILURE_ERROR if infra_failure else None,
                    int(job_id),
                    lease_token,
                ),
            )
        return cur.rowcount == 1

    def fail(
        self,
        job_id: int,
        *,
        lease_token: str,
        error: str,
        retry: bool = True,
        retry_delay_s: float = 0.0,
        now: float | None = None,
    ) -> str | None:
        """İşi başarısız işaretler; deneme hakkı varsa yeniden ``pending`` yapar.

        Returns:
            Yeni durum (``"pending"`` ya da ``"failed"``); iş bu lease ile
            ``running`` değilse ``None``.
        """
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT attempts, max_attempts FROM jobs WHERE id = ? AND status = 'running' "
                "AND lease_token = ?",
                (int(job_id), lease_token),
            ).fetchone()
            if row is None:
                return None
            attempts = int(row["attempts"])
            max_attempts = int(row["max_attempts"])
            if retry and attempts < max_attempts:
                # cancel_requested sıfırlanır: iptal işaretli iş pending'de sıkışmaz,
                # sonraki claim onu yeniden alabilir (H04).
                conn.execute(
                    "UPDATE jobs SET status = 'pending', lease_token = NULL, lease_expires_at = NULL, "
                    "worker_id = NULL, cancel_requested = 0, available_at = ?, error = ?, "
                    "updated_at = ? WHERE id = ?",
                    (ts + float(retry_delay_s), str(error), ts, int(job_id)),
                )
                return "pending"
            conn.execute(
                "UPDATE jobs SET status = 'failed', lease_token = NULL, lease_expires_at = NULL, "
                "cancel_requested = 0, error = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                (str(error), ts, ts, int(job_id)),
            )
            return "failed"

    # ------------------------------------------------------------ işler: admin tarafı
    def retry_job(self, job_id: int, *, now: float | None = None) -> bool:
        """``failed``/``canceled`` işi sıfırdan ``pending`` yapar (deneme sayacı sıfır)."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'pending', attempts = 0, error = NULL, available_at = ?, "
                "lease_token = NULL, lease_expires_at = NULL, worker_id = NULL, started_at = NULL, "
                "finished_at = NULL, cancel_requested = 0, infra_failure = 0, updated_at = ? "
                "WHERE id = ? AND status IN ('failed', 'canceled')",
                (ts, ts, int(job_id)),
            )
        return cur.rowcount == 1

    def cancel_job(self, job_id: int, *, now: float | None = None) -> bool:
        """Bekleyen işi iptal eder (``running`` iş iptal edilemez)."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'canceled', cancel_requested = 0, worker_id = NULL, "
                "finished_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
                (ts, ts, int(job_id)),
            )
        return cur.rowcount == 1

    def request_cancel(self, job_id: int, *, now: float | None = None) -> str | None:
        """Kooperatif iptal isteği: bekleyeni hemen iptal eder, çalışana işaret koyar.

        Returns:
            ``"canceled"`` (iş ``pending`` idi, doğrudan iptal edildi),
            ``"cancel_requested"`` (iş ``running``; işçi koşuyu bitirince
            ``cancel_running`` ile iptal eder), ``None`` (iş yok ya da
            ``done``/``failed``/``canceled``).
        """
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (int(job_id),)).fetchone()
            if row is None:
                return None
            status = str(row["status"])
            if status == "pending":
                conn.execute(
                    "UPDATE jobs SET status = 'canceled', cancel_requested = 0, worker_id = NULL, "
                    "finished_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
                    (ts, ts, int(job_id)),
                )
                return "canceled"
            if status == "running":
                conn.execute(
                    "UPDATE jobs SET cancel_requested = 1, updated_at = ? "
                    "WHERE id = ? AND status = 'running'",
                    (ts, int(job_id)),
                )
                return "cancel_requested"
            return None

    def cancel_running(
        self,
        job_id: int,
        *,
        lease_token: str,
        now: float | None = None,
        reason: str = "kullanıcı isteğiyle iptal edildi",
    ) -> bool:
        """Çalışan işi doğru lease token'ıyla iptal eder; lease ve iptal işareti temizlenir."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'canceled', finished_at = ?, updated_at = ?, error = ?, "
                "lease_token = NULL, lease_expires_at = NULL, worker_id = NULL, "
                "cancel_requested = 0 "
                "WHERE id = ? AND status = 'running' AND lease_token = ?",
                (ts, ts, str(reason), int(job_id), lease_token),
            )
        return cur.rowcount == 1

    def is_cancel_requested(self, job_id: int) -> bool:
        """İş için kooperatif iptal istenmiş mi?"""
        row = self._conn.execute(
            "SELECT cancel_requested FROM jobs WHERE id = ?", (int(job_id),)
        ).fetchone()
        return bool(row is not None and int(row["cancel_requested"]))

    def retry_failed(
        self,
        *,
        batch_id: str | None = None,
        status: str | None = None,
        now: float | None = None,
    ) -> int:
        """``failed``/``canceled`` işleri (varsa partide) yeniden kuyruğa alır.

        Args:
            batch_id: Yalnız bu partinin işleri (``None`` → tüm kuyruk).
            status: ``None`` ya da ``"both"`` → failed + canceled; ``"failed"`` →
                yalnız failed; ``"canceled"`` → yalnız canceled; başka değer
                ``ValueError``.
            now: Test enjeksiyonu.
        """
        if status is None or status == "both":
            wanted = ("failed", "canceled")
        elif status == "failed":
            wanted = ("failed",)
        elif status == "canceled":
            wanted = ("canceled",)
        else:
            raise ValueError(
                f"bilinmeyen retry_failed durumu: {status!r} (izinli: failed, canceled, both)"
            )
        ts = time.time() if now is None else float(now)
        placeholders = ", ".join("?" for _ in wanted)
        sql = (
            "UPDATE jobs SET status = 'pending', attempts = 0, error = NULL, available_at = ?, "
            "lease_token = NULL, lease_expires_at = NULL, worker_id = NULL, started_at = NULL, "
            "finished_at = NULL, cancel_requested = 0, infra_failure = 0, updated_at = ? "
            f"WHERE status IN ({placeholders})"
        )
        params: list[Any] = [ts, ts, *wanted]
        if batch_id is not None:
            sql += " AND batch_id = ?"
            params.append(batch_id)
        with self._tx() as conn:
            cur = conn.execute(sql, params)
        return int(cur.rowcount)

    def cancel_batch(self, batch_id: str, *, now: float | None = None) -> int:
        """Partinin bekleyen işlerini iptal eder; iptal edilen sayısını döndürür."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = 'canceled', cancel_requested = 0, worker_id = NULL, "
                "finished_at = ?, updated_at = ? WHERE batch_id = ? AND status = 'pending'",
                (ts, ts, batch_id),
            )
        return int(cur.rowcount)

    def delete_job(self, job_id: int) -> bool:
        """Yalnız terminal (``done``/``failed``/``canceled``) işi siler.

        Returns:
            Silindiyse ``True``; iş yoksa ya da ``pending``/``running`` ise ``False``.
        """
        with self._tx() as conn:
            cur = conn.execute(
                "DELETE FROM jobs WHERE id = ? AND status IN ('done', 'failed', 'canceled')",
                (int(job_id),),
            )
        return cur.rowcount == 1

    # ------------------------------------------------------------ işçiler
    def register_worker(
        self,
        worker_id: str,
        *,
        pid: int | None = None,
        host: str | None = None,
        info: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> None:
        """Engine sürecini kaydeder (yeniden başlatmada üzerine yazar)."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO workers(worker_id, pid, host, started_at, heartbeat_at, status, "
                "chunks_done, jobs_done, jobs_failed, info) VALUES (?, ?, ?, ?, ?, 'idle', 0, 0, 0, ?) "
                "ON CONFLICT(worker_id) DO UPDATE SET pid = excluded.pid, host = excluded.host, "
                "started_at = excluded.started_at, heartbeat_at = excluded.heartbeat_at, "
                "status = 'idle', current_job = NULL, chunks_done = 0, jobs_done = 0, "
                "jobs_failed = 0, info = excluded.info",
                (
                    worker_id,
                    pid,
                    host,
                    ts,
                    ts,
                    canonical_json(info or {}),
                ),
            )

    def heartbeat_worker(
        self,
        worker_id: str,
        *,
        status: str = "idle",
        current_job: str | None = None,
        chunks_done: int = 0,
        jobs_done: int = 0,
        jobs_failed: int = 0,
        now: float | None = None,
    ) -> None:
        """İşçi kalp atışı + sayaçları günceller."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            conn.execute(
                "UPDATE workers SET heartbeat_at = ?, status = ?, current_job = ?, chunks_done = ?, "
                "jobs_done = ?, jobs_failed = ? WHERE worker_id = ?",
                (ts, status, current_job, int(chunks_done), int(jobs_done), int(jobs_failed), worker_id),
            )

    def touch_worker(
        self,
        worker_id: str,
        *,
        status: str = "running",
        current_job: str | None = None,
        now: float | None = None,
    ) -> None:
        """Yalnız kalp atışı + durum + güncel işi günceller; sayaçlara dokunmaz.

        Uzun parça koşumunda kalp atışı thread'i tarafından çağrılır
        (``chunks_done/jobs_done/jobs_failed`` korunur).
        """
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            conn.execute(
                "UPDATE workers SET heartbeat_at = ?, status = ?, current_job = ? "
                "WHERE worker_id = ?",
                (ts, status, current_job, worker_id),
            )

    def stop_worker(self, worker_id: str, *, now: float | None = None) -> None:
        """İşçiyi ``stopped`` yapar (kalp atışı zamanı güncellenir)."""
        ts = time.time() if now is None else float(now)
        with self._tx() as conn:
            conn.execute(
                "UPDATE workers SET status = 'stopped', current_job = NULL, heartbeat_at = ? "
                "WHERE worker_id = ?",
                (ts, worker_id),
            )

    def list_workers(self, *, now: float | None = None, stale_s: float = 30.0) -> list[dict[str, Any]]:
        """İşçi kayıtları + ``alive`` bayrağı (kalp atışı ``stale_s`` içindeyse)."""
        ts = time.time() if now is None else float(now)
        rows = self._conn.execute("SELECT * FROM workers ORDER BY heartbeat_at DESC").fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            heartbeat = row["heartbeat_at"]
            age = (ts - float(heartbeat)) if heartbeat is not None else None
            status = str(row["status"])
            out.append(
                {
                    "worker_id": row["worker_id"],
                    "pid": row["pid"],
                    "host": row["host"],
                    "status": status,
                    "current_job": row["current_job"],
                    "started_at": row["started_at"],
                    "heartbeat_at": heartbeat,
                    "heartbeat_age_s": age,
                    "alive": bool(status != "stopped" and age is not None and age <= stale_s),
                    "chunks_done": int(row["chunks_done"]),
                    "jobs_done": int(row["jobs_done"]),
                    "jobs_failed": int(row["jobs_failed"]),
                    "info": _json_dict_or_empty(row["info"]) if row["info"] else {},
                }
            )
        return out

    # ------------------------------------------------------------ okuma / istatistik
    @staticmethod
    def _job_brief(row: sqlite3.Row) -> dict[str, Any]:
        # Bozuk/nesne olmayan JSON'larda çökmeden güvenli varsayılanlara düşülür.
        scenario = _json_dict_or_empty(row["scenario_json"])
        wind = scenario.get("wind") if isinstance(scenario.get("wind"), dict) else {}
        failure = scenario.get("failure") if isinstance(scenario.get("failure"), dict) else {}
        reasons = _safe_json_loads(row["failure_reasons_json"], [])
        if not isinstance(reasons, list):
            reasons = []
        return {
            "id": int(row["id"]),
            "batch_id": row["batch_id"],
            "scenario_id": row["scenario_id"],
            "label": row["label"],
            "notes": row["notes"],
            "probability": row["probability"],
            "priority": int(row["priority"]),
            "status": row["status"],
            "attempts": int(row["attempts"]),
            "max_attempts": int(row["max_attempts"]),
            "worker_id": row["worker_id"],
            "reused": bool(row["reused"]),
            "cancel_requested": bool(row["cancel_requested"]),
            "infra_failure": bool(row["infra_failure"]),
            "outcome": row["outcome"],
            "max_g": row["max_g"],
            "failure_reasons": reasons,
            "wall_s": row["wall_s"],
            "error": row["error"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "updated_at": row["updated_at"],
            "scenario_brief": {
                "wind_speed_kt": wind.get("speed_kt"),
                "wind_direction_deg": wind.get("direction_deg"),
                "mass_kg": scenario.get("mass_kg"),
                "cg_offset_m": scenario.get("cg_offset_m"),
                "failure_type": failure.get("type"),
                "failure_onset_phase": failure.get("onset_phase"),
                "failure_severity": failure.get("severity"),
                "profile": scenario.get("profile"),
                "seed": scenario.get("seed"),
            },
        }

    @staticmethod
    def _flag_filter(name: str, value: bool | int | None) -> int | None:
        """``infra_failure``/``reused`` süzgecini 0/1'e doğrular (``None`` → süzgeç yok)."""
        if value is None:
            return None
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, int) and value in (0, 1):
            return value
        raise ValueError(f"{name} 0, 1 ya da None olmalı: {value!r}")

    @classmethod
    def _jobs_where(
        cls,
        *,
        batch_id: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
        search: str | None = None,
        infra_failure: bool | int | None = None,
        reused: bool | int | None = None,
    ) -> tuple[str, list[Any]]:
        """``list_jobs``/``count_jobs`` ortak süzgeç ifadesi + parametreleri.

        ``search`` içindeki ``%``, ``_`` ve ``\\`` karakterleri ``ESCAPE '\\'``
        ile kaçırılır (joker gibi davranmaz); ``outcome`` ``JOB_OUTCOMES``
        içinde olmalıdır; ``infra_failure``/``reused`` 0/1 (ya da bool/None).
        """
        if status is not None and status not in JOB_STATUSES:
            raise ValueError(f"bilinmeyen durum: {status!r}")
        if outcome is not None and outcome not in JOB_OUTCOMES:
            raise ValueError(
                f"bilinmeyen outcome: {outcome!r} (izinli: {list(JOB_OUTCOMES)})"
            )
        infra_flag = cls._flag_filter("infra_failure", infra_failure)
        reused_flag = cls._flag_filter("reused", reused)
        clauses: list[str] = []
        params: list[Any] = []
        if batch_id is not None:
            clauses.append("batch_id = ?")
            params.append(batch_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if outcome is not None:
            clauses.append("outcome = ?")
            params.append(outcome)
        if infra_flag is not None:
            clauses.append("infra_failure = ?")
            params.append(infra_flag)
        if reused_flag is not None:
            clauses.append("reused = ?")
            params.append(reused_flag)
        if search:
            clauses.append(r"(scenario_id LIKE ? ESCAPE '\' OR label LIKE ? ESCAPE '\')")
            like = f"%{_like_escape(search)}%"
            params.extend([like, like])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def list_jobs(
        self,
        *,
        batch_id: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
        search: str | None = None,
        infra_failure: bool | int | None = None,
        reused: bool | int | None = None,
        limit: int | None = 500,
        offset: int = 0,
        order: str = "desc",
    ) -> list[dict[str, Any]]:
        """İş özetleri (senaryo alanları kısa; büyük ``scenario_json`` yok).

        Args:
            infra_failure, reused: 0/1 (ya da bool) bayrak süzgeci; ``None`` → tümü.
            limit: ``None`` → sınırsız; değilse ≥ 1 tam sayı (aksi ``ValueError``).
            offset: ≥ 0 tam sayı (aksi ``ValueError``).
            order: ``"asc"`` ya da ``"desc"`` (küçük harf duyarsız; aksi ``ValueError``).
        """
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
        ):
            raise ValueError("limit ≥ 1 tam sayı olmalı (ya da None)")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset ≥ 0 tam sayı olmalı")
        if not isinstance(order, str) or order.lower() not in ("asc", "desc"):
            raise ValueError(f"order 'asc' ya da 'desc' olmalı: {order!r}")
        where, params = self._jobs_where(
            batch_id=batch_id,
            status=status,
            outcome=outcome,
            search=search,
            infra_failure=infra_failure,
            reused=reused,
        )
        direction = "ASC" if order.lower() == "asc" else "DESC"
        if limit is None:
            rows = self._conn.execute(
                f"SELECT * FROM jobs{where} ORDER BY id {direction} LIMIT -1 OFFSET ?",
                [*params, offset],
            ).fetchall()
        else:
            rows = self._conn.execute(
                f"SELECT * FROM jobs{where} ORDER BY id {direction} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [self._job_brief(r) for r in rows]

    def count_jobs(
        self,
        *,
        batch_id: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
        search: str | None = None,
        infra_failure: bool | int | None = None,
        reused: bool | int | None = None,
    ) -> int:
        """``list_jobs`` ile aynı süzgeçlerle eşleşen iş sayısı (limit/offset yok).

        ``status``/``outcome`` enum doğrulaması ve ``search`` LIKE kaçışı
        ``list_jobs`` ile aynıdır (bilinmeyen değer ``ValueError``).
        """
        where, params = self._jobs_where(
            batch_id=batch_id,
            status=status,
            outcome=outcome,
            search=search,
            infra_failure=infra_failure,
            reused=reused,
        )
        row = self._conn.execute(f"SELECT COUNT(*) AS n FROM jobs{where}", params).fetchone()
        return int(row["n"])

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        """Tek işin tam kaydı (senaryo + özet çözülmüş; bozuk JSON'da güvenli varsayılan)."""
        row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (int(job_id),)).fetchone()
        if row is None:
            return None
        item = self._job_brief(row)
        item["scenario_hash"] = row["scenario_hash"]
        item["def_hash"] = row["def_hash"]
        item["scenario"] = _json_dict_or_empty(row["scenario_json"])
        summary_raw = _safe_json_loads(row["summary_json"], None)
        item["summary"] = summary_raw if isinstance(summary_raw, dict) else None
        item["run_dir"] = row["run_dir"]
        return item

    def evaluation_inputs(self, batch_id: str) -> dict[str, Any]:
        """Partinin değerlendirme girdileri: özetler + senaryo haritası + sayaçlar.

        Bozuk ``scenario_json`` → ``{}``; bozuk/nesne olmayan ``summary_json``
        atlanır (çökmez).
        """
        rows = self._conn.execute(
            "SELECT scenario_id, scenario_json, summary_json, status, outcome FROM jobs "
            "WHERE batch_id = ? ORDER BY id ASC",
            (batch_id,),
        ).fetchall()
        summaries: list[dict[str, Any]] = []
        scenarios: dict[str, dict[str, Any]] = {}
        counts = {"total": 0, "pending": 0, "running": 0, "done": 0, "failed": 0, "canceled": 0}
        for row in rows:
            counts["total"] += 1
            status = str(row["status"])
            if status in counts:
                counts[status] += 1
            sid = row["scenario_id"]
            scenarios[sid] = _json_dict_or_empty(row["scenario_json"])
            if status == "done" and row["summary_json"]:
                summary = _safe_json_loads(row["summary_json"], None)
                if isinstance(summary, dict):
                    summaries.append(summary)
        return {"summaries": summaries, "scenarios": scenarios, "counts": counts}

    def done_summaries(self, batch_id: str) -> list[dict[str, Any]]:
        """Partinin geçerli ``done`` işlerinin çözülmüş özetleri (``id ASC``; ``metrics.evaluate`` girdisi).

        Yalnız ``status='done' AND COALESCE(infra_failure,0)=0 AND summary_json
        IS NOT NULL`` satırlar okunur (``infra_failure=1`` işler uçuş sonucu
        sayılmaz; ``metrics.evaluate`` ile aynı payda); çözülemeyen/JSON nesnesi
        olmayan özetler atlanır.
        """
        rows = self._conn.execute(
            "SELECT summary_json FROM jobs WHERE batch_id = ? AND status = 'done' "
            "AND COALESCE(infra_failure, 0) = 0 AND summary_json IS NOT NULL ORDER BY id ASC",
            (batch_id,),
        ).fetchall()
        summaries: list[dict[str, Any]] = []
        for row in rows:
            try:
                summary = json.loads(row["summary_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(summary, dict):
                summaries.append(summary)
        return summaries

    def scenario_map(self, batch_id: str) -> dict[str, dict[str, Any]]:
        """Partinin ``scenario_id → scenario`` haritası (tüm işler; RCA bağlamı)."""
        rows = self._conn.execute(
            "SELECT scenario_id, scenario_json FROM jobs WHERE batch_id = ? ORDER BY id ASC",
            (batch_id,),
        ).fetchall()
        mapping: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                scenario = json.loads(row["scenario_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(scenario, dict):
                mapping[str(row["scenario_id"])] = scenario
        return mapping

    def evaluation_aggregates(self, batch_id: str) -> dict[str, Any] | None:
        """Partinin değerlendirme sayaç/toplam özetini SQL tarafında hesaplar.

        Tüm satırlar belleğe yüklenmez; ``json_each``/``json_extract`` ve
        toplam sorguları kullanılır. Parti yoksa ``None``.

        Returns:
            ``{"counts": {"total","pending","running","done","failed","canceled"},
            "outcomes": {"full_success","partial_success","failure"},
            "infra_failures", "done", "crash", "tailstrikes",
            "max_g": {"min","max","mean","p99","count"} | None,
            "probability_mass_done", "probability_mass_all",
            "weighted": {"success","partial","failure","max_g_sum","max_g_mass"}}``.

            * ``outcomes`` yalnız ``status='done' AND COALESCE(infra_failure,0)=0``
              işlerden sayılır (``infra_failure=1`` uçuş sonucu sayılmaz;
              ``metrics.evaluate`` ile aynı payda).
            * ``infra_failures``: ``status='done' AND infra_failure=1`` sayısı;
              ``done`` ise tüm ``done`` işlerdir (infra dâhil; ``counts.done``).
            * ``crash``: ``status='done' AND COALESCE(infra_failure,0)=0 AND
              outcome='failure'`` ve ``failure_reasons_json`` dizisinde
              ``"crash"`` geçen işler.
            * ``tailstrikes``: ``status='done' AND COALESCE(infra_failure,0)=0``
              ve ``json_extract(summary_json, '$.tailstrike') = 1`` (JSON ``true``).
            * ``max_g``: ``status='done' AND COALESCE(infra_failure,0)=0 AND
              max_g IS NOT NULL`` kümesi; ``p99`` tavan indekslidir
              (``metrics.engine._percentile`` kuralı:
              ``min(ceil(0.99 * (n - 1)), n - 1)``).
            * ``weighted``: ``status='done' AND COALESCE(infra_failure,0)=0 AND
              probability IS NOT NULL`` satırlarda outcome bazlı
              ``SUM(probability)``; ``max_g_sum`` = ``SUM(probability * max_g)``,
              ``max_g_mass`` = ``SUM(probability)`` (``max_g IS NOT NULL`` şartıyla).
            * ``probability_mass_done``: ``status='done' AND
              COALESCE(infra_failure,0)=0 AND probability IS NOT NULL`` toplamı;
              ``probability_mass_all`` tüm işlerin toplamıdır.
        """
        exists = self._conn.execute(
            "SELECT 1 FROM batches WHERE batch_id = ?", (batch_id,)
        ).fetchone()
        if exists is None:
            return None
        counts = {status: 0 for status in JOB_STATUSES}
        for row in self._conn.execute(
            "SELECT status, COUNT(*) AS n FROM jobs WHERE batch_id = ? GROUP BY status",
            (batch_id,),
        ):
            status = str(row["status"])
            if status in counts:
                counts[status] = int(row["n"])
        counts_out: dict[str, int] = {**counts, "total": sum(counts.values())}
        outcomes = {outcome: 0 for outcome in JOB_OUTCOMES}
        for row in self._conn.execute(
            "SELECT outcome, COUNT(*) AS n FROM jobs WHERE batch_id = ? AND status = 'done' "
            "AND COALESCE(infra_failure, 0) = 0 GROUP BY outcome",
            (batch_id,),
        ):
            outcome = str(row["outcome"])
            if outcome in outcomes:
                outcomes[outcome] = int(row["n"])
        infra_failures = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE batch_id = ? AND status = 'done' "
                "AND infra_failure = 1",
                (batch_id,),
            ).fetchone()["n"]
        )
        crash = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE batch_id = ? AND status = 'done' "
                "AND COALESCE(infra_failure, 0) = 0 "
                "AND outcome = 'failure' AND failure_reasons_json IS NOT NULL "
                "AND (CASE WHEN json_valid(failure_reasons_json) "
                "AND json_type(failure_reasons_json) = 'array' "
                "THEN EXISTS (SELECT 1 FROM json_each(jobs.failure_reasons_json) "
                "WHERE json_each.value = 'crash') ELSE 0 END) = 1",
                (batch_id,),
            ).fetchone()["n"]
        )
        tailstrikes = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE batch_id = ? AND status = 'done' "
                "AND COALESCE(infra_failure, 0) = 0 "
                "AND summary_json IS NOT NULL AND (CASE WHEN json_valid(summary_json) "
                "THEN json_extract(summary_json, '$.tailstrike') END) = 1",
                (batch_id,),
            ).fetchone()["n"]
        )
        g_row = self._conn.execute(
            "SELECT COUNT(*) AS n, MIN(max_g) AS lo, MAX(max_g) AS hi, AVG(max_g) AS avg_g "
            "FROM jobs WHERE batch_id = ? AND status = 'done' AND COALESCE(infra_failure, 0) = 0 "
            "AND max_g IS NOT NULL",
            (batch_id,),
        ).fetchone()
        g_count = int(g_row["n"])
        max_g: dict[str, Any] | None
        if g_count > 0:
            index = min(math.ceil(_EVAL_P99 * (g_count - 1)), g_count - 1)
            p99_row = self._conn.execute(
                "SELECT max_g FROM jobs WHERE batch_id = ? AND status = 'done' "
                "AND COALESCE(infra_failure, 0) = 0 "
                "AND max_g IS NOT NULL ORDER BY max_g LIMIT 1 OFFSET ?",
                (batch_id, index),
            ).fetchone()
            max_g = {
                "min": float(g_row["lo"]),
                "max": float(g_row["hi"]),
                "mean": float(g_row["avg_g"]),
                "p99": float(p99_row["max_g"]),
                "count": g_count,
            }
        else:
            max_g = None
        mass_row = self._conn.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN status = 'done' AND COALESCE(infra_failure, 0) = 0 "
            "AND probability IS NOT NULL THEN probability ELSE 0.0 END), 0.0) AS done_mass, "
            "COALESCE(SUM(CASE WHEN probability IS NOT NULL THEN probability ELSE 0.0 END), 0.0) "
            "AS all_mass FROM jobs WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()
        w_row = self._conn.execute(_EVAL_WEIGHTED_SQL, (batch_id,)).fetchone()
        return {
            "counts": counts_out,
            "outcomes": outcomes,
            "infra_failures": infra_failures,
            "done": counts_out["done"],
            "crash": crash,
            "tailstrikes": tailstrikes,
            "max_g": max_g,
            "probability_mass_done": float(mass_row["done_mass"]),
            "probability_mass_all": float(mass_row["all_mass"]),
            "weighted": {
                "success": float(w_row["success"]),
                "partial": float(w_row["partial"]),
                "failure": float(w_row["failure"]),
                "max_g_sum": float(w_row["max_g_sum"]),
                "max_g_mass": float(w_row["max_g_mass"]),
            },
        }

    def breakdown_aggregates(
        self, batch_id: str, *, mtow_kg: float = DEFAULT_MTOW_KG
    ) -> list[dict[str, Any]] | None:
        """Partinin boyut/kova kırılımını SQL tarafında özetler (parti yoksa ``None``).

        Kovalar ve sıralama ``admin.evaluation.breakdown`` ile aynıdır: sabit
        sıra (hız / yön / kütle), arıza türü ve başlangıç fazı ``(-n, key)``.
        Boş kovalar listelenmez; beş boyut her zaman döner (``dimension`` +
        ``buckets``). Her kova: ``key, n, evaluated, full_success,
        partial_success, failure, max_g_sum, max_g_count, probability_sum,
        weighted_done_mass, weighted_success``.

        Sayısal olmayan/NULL hız, yön, kütle değerleri ve boş/NULL arıza türü
        ya da fazı o boyutta kovaya yazılmaz. ``n`` kovadaki tüm işlerdir;
        ``evaluated``, outcome sayaçları, ``max_g`` ve ağırlıklı toplamlar
        ``status='done' AND COALESCE(infra_failure,0)=0`` işler üzerindendir
        (``metrics.evaluate`` paydası; ``infra_failure=1`` uçuş sonucu sayılmaz).
        ``probability_sum`` kovadaki tüm işlerde ``probability IS NOT NULL``
        toplamıdır (yoksa 0.0).
        """
        exists = self._conn.execute(
            "SELECT 1 FROM batches WHERE batch_id = ?", (batch_id,)
        ).fetchone()
        if exists is None:
            return None
        mtow = DEFAULT_MTOW_KG
        if not isinstance(mtow_kg, bool):
            try:
                candidate = float(mtow_kg)
            except (TypeError, ValueError):
                candidate = DEFAULT_MTOW_KG
            if math.isfinite(candidate):
                mtow = candidate
        out: list[dict[str, Any]] = []
        for dimension, _label in _EVAL_DIMENSIONS:
            expr, fixed_order = _EVAL_BUCKET_SQL[dimension]
            params: dict[str, Any] = {"batch_id": batch_id}
            if dimension == "mass_kg":
                params["mtow"] = mtow
            rows = self._conn.execute(_EVAL_BUCKET_AGG_SQL.format(expr=expr), params).fetchall()
            payloads: dict[str, dict[str, Any]] = {}
            for row in rows:
                key = str(row["bucket"])
                payloads[key] = {
                    "key": key,
                    "n": int(row["n"]),
                    "evaluated": int(row["evaluated"] or 0),
                    "full_success": int(row["full_success"] or 0),
                    "partial_success": int(row["partial_success"] or 0),
                    "failure": int(row["failure"] or 0),
                    "max_g_sum": float(row["max_g_sum"] or 0.0),
                    "max_g_count": int(row["max_g_count"] or 0),
                    "probability_sum": float(row["probability_sum"] or 0.0),
                    "weighted_done_mass": float(row["weighted_done_mass"] or 0.0),
                    "weighted_success": float(row["weighted_success"] or 0.0),
                }
            if fixed_order:
                keys = [key for key in fixed_order if key in payloads]
            else:
                keys = sorted(payloads, key=lambda key: (-payloads[key]["n"], key))
            out.append(
                {
                    "dimension": dimension,
                    "buckets": [payloads[key] for key in keys if payloads[key]["n"] > 0],
                }
            )
        return out

    def failure_reason_counts(
        self, batch_id: str, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Partideki başarısızlık sebeplerini SQL tarafında sayar (satırlar belleğe yüklenmez).

        ``failure_reasons_json`` alanı geçerli bir JSON dizisi olan işlerde
        ``json_each`` ile her öğe sayılır. Bozuk JSON, JSON dizi olmayan
        değerler ve dizi/nesne öğeleri atlanır; skaler öğeler eski
        ``str(reason)`` davranışına uygun metne çevrilir (``null`` → ``"None"``,
        ``true`` → ``"True"``, sayılar → ``CAST(... AS TEXT)``).

        Sıralama eski ``Counter.most_common`` ile aynıdır: sayı azalan,
        eşitlikte ilk görülme sırası (iş ``id ASC``, dizi içi sıra; ilk görülme
        ``MIN(id * 1000000 + öğe sırası)``) artan.

        Args:
            batch_id: Parti kimliği (bilinmeyen parti → boş liste).
            limit: En çok kaç sebep döneceği; ``limit < 1`` (ya da geçersiz tür)
                güvenle boş liste döndürür.

        Returns:
            ``{"reason": str, "count": int}`` sözlükleri (en çok ``limit`` kayıt).
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return []
        rows = self._conn.execute(
            _FAILURE_REASON_COUNTS_SQL, (str(batch_id), int(limit))
        ).fetchall()
        return [{"reason": str(row["reason"]), "count": int(row["n"])} for row in rows]

    def stats(self, *, now: float | None = None, stale_s: float = 30.0) -> dict[str, Any]:
        """Kuyruk özeti: durum/outcome sayaçları, oranlar, hız, bekleyen yaşı."""
        ts = time.time() if now is None else float(now)
        counts = {status: 0 for status in JOB_STATUSES}
        for row in self._conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"):
            counts[str(row["status"])] = int(row["n"])
        outcomes = {outcome: 0 for outcome in JOB_OUTCOMES}
        done_agg = self._conn.execute(
            "SELECT outcome, COUNT(*) AS n, AVG(max_g) AS avg_g, AVG(wall_s) AS avg_wall FROM jobs "
            "WHERE status = 'done' GROUP BY outcome"
        ).fetchall()
        g_values: list[float] = []
        wall_values: list[float] = []
        reused = 0
        for row in done_agg:
            outcome = str(row["outcome"])
            if outcome in outcomes:
                outcomes[outcome] = int(row["n"])
        for row in self._conn.execute(
            "SELECT max_g, wall_s, reused FROM jobs WHERE status = 'done'"
        ):
            if row["max_g"] is not None:
                g_values.append(float(row["max_g"]))
            if row["wall_s"] is not None and not row["reused"]:
                wall_values.append(float(row["wall_s"]))
            reused += int(row["reused"] or 0)
        done = counts["done"]
        throughput = self._conn.execute(
            "SELECT COUNT(*) AS n FROM jobs WHERE status = 'done' AND reused = 0 "
            "AND finished_at IS NOT NULL AND finished_at >= ?",
            (ts - 60.0,),
        ).fetchone()["n"]
        oldest = self._conn.execute(
            "SELECT MIN(created_at) AS c FROM jobs WHERE status = 'pending'"
        ).fetchone()["c"]
        infra_failures = self._conn.execute(
            "SELECT COUNT(*) AS n FROM jobs WHERE status = 'done' AND infra_failure = 1"
        ).fetchone()["n"]
        return {
            "schema_version": self.get_meta("schema_version", QUEUE_SCHEMA_VERSION),
            "path": str(self.path),
            "counts": {**counts, "total": sum(counts.values())},
            "reused": reused,
            "infra_failures": int(infra_failures),
            "outcomes": outcomes,
            "full_success_rate": (outcomes["full_success"] / done) if done else None,
            "partial_success_rate": (outcomes["partial_success"] / done) if done else None,
            "failure_rate": (outcomes["failure"] / done) if done else None,
            "avg_max_g": (sum(g_values) / len(g_values)) if g_values else None,
            "avg_wall_s": (sum(wall_values) / len(wall_values)) if wall_values else None,
            "done_last_60s": int(throughput),
            "throughput_per_min": float(throughput),
            "oldest_pending_age_s": (ts - float(oldest)) if oldest is not None else None,
            "workers_alive": sum(1 for w in self.list_workers(now=ts, stale_s=stale_s) if w["alive"]),
        }
