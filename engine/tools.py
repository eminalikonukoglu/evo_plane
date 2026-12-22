"""W6.1/W7 — Kuyruk araçları (``engine.tools``): panel/sunucu açmadan CLI + saf fonksiyonlar.

Tek kuyruğu (``engine.store.QueueStore``) yönetmek için iki katman sunar:

* **Saf fonksiyonlar** (testler doğrudan çağırır; ``now`` enjekte edilebilir):
  ``enqueue_csv``, ``enqueue_generated``, ``resolve_def_bundle``, ``purge_batches``,
  ``prune_telemetry``, ``doctor``, ``backup_queue``, ``vacuum_queue``.
* **CLI** (``python -m engine.tools <alt komut> ...``): ``main(argv) -> int``.

CLI kullanımı (özet)::

    python -m engine.tools --version
    python -m engine.tools stats --queue Q [--json]
    python -m engine.tools doctor [--queue Q] [--runs-root R] [--json]
    python -m engine.tools enqueue-csv --queue Q --csv FILE --label L [--json] ...
    python -m engine.tools enqueue-generate --queue Q --label L [--json] ...
    python -m engine.tools purge --queue Q [--older-than-days 0] [--runs-root DIR]
        [--dry-run | --yes] [--json]
    python -m engine.tools prune-telemetry [--runs-root DIR] [--older-than-days 7]
        [--dry-run | --yes] [--json]
    python -m engine.tools workers [--queue Q] [--stale-s 30] [--json]
    python -m engine.tools jobs [--queue Q] [--status S] [--outcome O] [--batch B]
        [--search METIN] [--infra-failure 0|1] [--reused 0|1] [--limit 50] [--offset 0]
        [--order desc] [--json]
    python -m engine.tools job cancel --id N [--queue Q] [--dry-run | --yes] [--json]
    python -m engine.tools job retry --id N [--queue Q] [--dry-run | --yes] [--json]
    python -m engine.tools batch cancel --id B [--queue Q] [--dry-run | --yes] [--json]
    python -m engine.tools batch retry-failed --id B [--status failed|canceled|both]
        [--queue Q] [--dry-run | --yes] [--json]
    python -m engine.tools batch delete --id B [--queue Q] [--dry-run | --yes] [--json]
    python -m engine.tools batch notes --id B --notes METIN [--queue Q]
        [--dry-run | --yes] [--json]
    python -m engine.tools audit [--queue Q] [--limit 50] [--action A] [--actor X]
        [--export FILE.csv|FILE.json] [--older-than-days N --yes] [--json]
    python -m engine.tools backup --queue Q --out DIR [--json]
    python -m engine.tools vacuum --queue Q [--dry-run | --yes] [--json]
    python -m engine.tools set-default-def --queue Q --autopilot-def FILE
        [--aircraft-def FILE] [--options JSON] [--dry-run | --yes] [--json]

Alt komutlar:

``stats``
    Kuyruk özeti (durum/outcome sayaçları, hız, altyapı hataları, ortalamalar,
    canlı işçi). ``--json`` saf JSON basar (makine okur); aksi halde Türkçe özet
    satırları. Kuyruk dosyası yoksa ``QueueStore`` oluşturur (şema kurulur) —
    bu normaldir. Yükseltme yapıldıysa ``Kuyruk <not> yükseltildi (yedek: ...)``
    satırı basılır.
``doctor``
    Python sürümü, jsbsim, gerekli modül importları, kuyruk dosyası
    (``PRAGMA integrity_check``, şema sürümü, parti/iş sayısı, ``default_def``),
    ``runs_root`` yazılabilirliği + boş disk, 127.0.0.1:8765 portu, 9 sözleşme
    şeması + örnek dosyalar. Çıkış: 0 tümü iyi (uyarılar olabilir), 1 kritik
    sorun, 2 kullanım hatası. ``--json`` yapılandırılmış rapor basar.
``enqueue-csv`` / ``enqueue-generate``
    CSV/eksen partisini kuyruğa ekler. ``--no-enqueue`` yeni işleri aynı
    işlemde ``canceled`` olarak ekler (``pending=0``, ``canceled=n``; reuse
    edilen ``done`` işler ``done`` kalır). ``--json`` makine-okunur özet basar.
``purge`` / ``prune-telemetry``
    Eski partileri / telemetri dosyalarını (``.csv``, ``.csv.gz``,
    ``.flight_result.json``) temizler. ``--dry-run`` ya da ``--yes`` ikisinden
    biri zorunludur. ``older_than_days`` sonlu ve ≥ 0 olmalıdır (NaN/inf →
    ``Hata:`` + 2). ``--json`` makine-okunur özet basar.
``workers`` / ``jobs`` / ``job ...`` / ``batch ...``
    Panelsiz kuyruk operasyonları: işçi/iş listeleme, iş iptali/yeniden deneme,
    parti iptali/retry-failed/silme/not. Mutasyonlar ``--dry-run`` (rapor) ya da
    ``--yes`` (uygula) ister; uygulanan mutasyonlar ``audit`` tablosuna aktör
    ``"cli"`` ile yazılır (``job.cancel``, ``job.retry``, ``batch.cancel``,
    ``batch.retry-failed``, ``batch.delete``, ``batch.notes``).
``audit``
    Denetim kayıtlarını listeler (``--action``/``--actor``/``--limit``),
    ``--export FILE.csv|FILE.json`` ile dışa aktarır, ``--older-than-days N
    --yes`` ile budar (önce aday sayısı raporlanır; dry-run yoktur).
``backup`` / ``vacuum``
    ``backup``: SQLite ``Connection.backup`` ile ``DIR/queue-<YYYYmmdd-HHMMSS>.sqlite3``
    yedeği (WAL varsa checkpoint). ``vacuum``: ``VACUUM`` öncesi/sonrası dosya
    boyutu (``--dry-run | --yes``).
``set-default-def``
    Kuyruğun varsayılan tanım paketini dosyalardan kurup doğrular
    (``--dry-run | --yes``).

Çıkış kodları: ``0`` başarı; ``2`` kullanım/veri hatası (``ValueError``, eksik
dosya, bozuk JSON, geçersiz eksen vb. → stderr'e ``Hata: ...`` satırı basılır).
``--queue`` / ``--runs-root`` varsayılanları ``EVO_QUEUE`` / ``EVO_RUNS_DIR``
ortam değişkenlerinden gelir (yoksa eski sabitler).

Tanım paketi çözümü (``resolve_def_bundle``): taban kuyruğun varsayılan tanım
paketidir (``store.get_default_def()``; panel bir kez açıldığında yazılır).
``--autopilot-def`` / ``--aircraft-def`` JSON dosyaları ilgili bloğu değiştirir;
``--use-twin-commands`` / ``--no-twin-commands`` ve ``--cruise-speedup``
``options`` alanlarını geçersiz kılar. Varsayılan paket yoksa yalnız
``--autopilot-def`` verilerek de paket kurulabilir (uçak bloğu ``f16`` yedeğine,
seçenekler ``DEFAULT_OPTIONS``a düşer).

Örnek::

    python -m engine.tools enqueue-generate --queue artifacts/w6_queue/queue.sqlite3 \\
        --label "kucuk-40" --preset small --seed 42
    python -m engine.tools purge --queue artifacts/w6_queue/queue.sqlite3 \\
        --older-than-days 7 --runs-root artifacts/w6_runs --dry-run
    python -m engine.tools prune-telemetry --runs-root artifacts/w6_runs \\
        --older-than-days 7 --dry-run
    python -m engine.tools doctor

Sahiplik: W6.1/W7 — yalnız ``engine/tools.py`` ve ``tests/test_engine_tools.py``
(+ W7 testleri).
"""

from __future__ import annotations

import argparse
import csv
import importlib
import json
import math
import os
import shutil
import socket
import sqlite3
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from engine import __version__ as ENGINE_VERSION
from engine import env_queue_default, env_runs_default
from engine.store import (
    DEFAULT_OPTIONS,
    JOB_STATUSES,
    QUEUE_SCHEMA_VERSION,
    QueueStore,
    def_bundle_hash,
    normalize_def_bundle,
)
from engine.worker import safe_name
from scenarios.batch import (
    DEFAULT_AXES,
    MAX_FACTORIAL_ROWS,
    PRESETS,
    count_combinations,
    generate_batch,
    normalize_axes,
    parse_csv,
)

#: ``enqueue_csv`` sonucunda döndürülen hata kaydı üst sınırı.
MAX_ERRORS_RETURNED: int = 200
#: ``purge`` için varsayılan terminal durum kümesi.
DEFAULT_PURGE_STATUSES: tuple[str, ...] = ("done", "failed", "canceled")
#: ``prune_telemetry`` kapsamındaki dosya son ekleri (H06).
TELEMETRY_SUFFIXES: tuple[str, ...] = (".csv", ".csv.gz", ".flight_result.json")
#: ``doctor`` için beklenen sözleşme şeması dosyaları (``contracts/schemas``).
DOCTOR_SCHEMA_FILES: tuple[str, ...] = (
    "aircraft_def.schema.json",
    "autopilot_def.schema.json",
    "batch_row.schema.json",
    "flight_result.schema.json",
    "flight_summary.schema.json",
    "metrics.schema.json",
    "queue_job.schema.json",
    "scenario.schema.json",
    "snapshot_manifest.schema.json",
)
#: ``doctor`` için zorunlu modül importları.
DOCTOR_MODULES: tuple[str, ...] = (
    "engine", "admin", "runner_jsbsim", "scenarios", "metrics", "orchestrator",
)
#: ``doctor`` varsayılan panel portu.
DOCTOR_PORT: int = 8765
#: ``doctor`` en düşük Python sürümü.
DOCTOR_MIN_PYTHON: tuple[int, int] = (3, 11)
#: ``doctor`` düşük disk uyarı eşiği (bayt).
DOCTOR_MIN_FREE_BYTES: int = 100 * 1024 * 1024


# --------------------------------------------------------------- tanım paketi


def _load_json_object(path: str | Path, what: str) -> dict[str, Any]:
    """JSON dosyasını okuyup sözlük döndürür; hataları Türkçe ``ValueError`` yapar."""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"{what} dosyası bulunamadı: {file_path}")
    try:
        loaded = json.loads(file_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{what} JSON dosyası okunamadı ({file_path}): {exc}") from exc
    if not isinstance(loaded, dict):
        raise TypeError(f"{what} JSON dosyası bir nesne (sözlük) olmalı: {file_path}")
    return loaded


def resolve_def_bundle(
    store: QueueStore,
    *,
    autopilot_def_path: str | Path | None = None,
    aircraft_def_path: str | Path | None = None,
    use_twin_commands: bool | None = None,
    cruise_speedup: float | None = None,
) -> dict[str, Any]:
    """Parti için tanım paketini (``aircraft_def`` + ``autopilot_def`` + ``options``) kurar.

    Taban ``store.get_default_def()``dır. Varsayılan paket yoksa yalnız
    ``autopilot_def_path`` verilerek paket kurulabilir; bu durumda uçak bloğu
    ``{"aircraft_id": "f16"}``, seçenekler ``DEFAULT_OPTIONS`` olur. Yalnız
    autopilot dosyası verilmiş ve taban varsa tabanın ``aircraft_def``'i korunur.

    Raises:
        ValueError: Varsayılan paket yok ve autopilot dosyası verilmemişse, dosya
            yoksa/bozuksa ya da paket doğrulanamazsa.
        TypeError: JSON kökü sözlük değilse ya da paket blokları yanlış tipteyse.
    """
    base = store.get_default_def()
    if base is None and autopilot_def_path is None:
        raise ValueError(
            "kuyruğun varsayılan tanım paketi yok — paneli bir kez açın ya da --autopilot-def verin"
        )
    if base is not None:
        aircraft_def: Any = base["aircraft_def"]
        autopilot_def: Any = base["autopilot_def"]
        options: dict[str, Any] = dict(base["options"])
    else:
        aircraft_def = {"aircraft_id": "f16"}
        autopilot_def = None
        options = dict(DEFAULT_OPTIONS)
    if aircraft_def_path is not None:
        aircraft_def = _load_json_object(aircraft_def_path, "aircraft-def")
    if autopilot_def_path is not None:
        autopilot_def = _load_json_object(autopilot_def_path, "autopilot-def")
    if use_twin_commands is not None:
        options["use_twin_commands"] = bool(use_twin_commands)
    if cruise_speedup is not None:
        options["cruise_speedup"] = float(cruise_speedup)
    return normalize_def_bundle(
        {"aircraft_def": aircraft_def, "autopilot_def": autopilot_def, "options": options}
    )


# --------------------------------------------------------------- parti ekleme


def enqueue_csv(
    store: QueueStore,
    csv_text: str,
    *,
    label: str,
    notes: str = "",
    enqueue: bool = True,
    reuse: bool = True,
    priority: int = 0,
    max_attempts: int = 2,
    seed: int = 42,
    def_bundle: dict[str, Any] | None = None,
    default_seed: int = 42,
    max_errors: int = MAX_ERRORS_RETURNED,
    now: float | None = None,
) -> dict[str, Any]:
    """CSV metnini doğrulayıp geçerli satırları yeni bir parti olarak kuyruğa ekler.

    ``scenarios.batch.parse_csv`` satır bazında doğrular: hatalı satırlar
    raporlanır, geçerli satırlarla devam edilir. Hiç geçerli satır yoksa
    ``ValueError`` yükseltilir. ``def_bundle`` verilmezse ``resolve_def_bundle``
    ile kuyruğun varsayılan paketi kullanılır. ``enqueue=False`` ise yeni işler
    ``store.create_batch(..., enqueue=False)`` ile aynı yazma işleminde
    ``canceled`` olarak eklenir (ayrı ``cancel_batch`` çağrılmaz).

    CSV'de boş bırakılan ``seed`` kolonları ``default_seed`` ile dolar;
    ``default_seed`` varsayılan (42) bırakılmışsa ``seed`` kullanılır.

    Returns:
        ``{"batch_id", "count", "pending", "reused", "canceled", "total_rows",
        "invalid", "errors"}`` — ``pending`` kuyruğa alınmayan partide 0,
        ``canceled`` doğrudan iptal edilen yeni iş sayısıdır; ``errors`` ilk
        ``max_errors`` (varsayılan 200) hatalı satır kaydıdır.
    """
    bundle = resolve_def_bundle(store) if def_bundle is None else normalize_def_bundle(def_bundle)
    parse_seed = int(default_seed) if int(default_seed) != 42 else int(seed)
    parsed = parse_csv(csv_text, default_seed=parse_seed)
    if not parsed.rows:
        detail = ""
        if parsed.errors:
            first = parsed.errors[0]
            messages = "; ".join(str(m) for m in first.get("errors", []))
            detail = f" (ilk hata satır {first.get('row')}: {messages})"
        raise ValueError(f"CSV'de geçerli satır yok{detail}")
    created = store.create_batch(
        parsed.rows,
        def_bundle=bundle,
        label=label,
        notes=notes,
        source="csv",
        seed=int(seed),
        mode="csv",
        priority=int(priority),
        max_attempts=int(max_attempts),
        reuse=bool(reuse),
        enqueue=bool(enqueue),
        batch_meta={"total_rows": int(parsed.total_rows), "import_errors": len(parsed.errors)},
        now=now,
    )
    return {
        "batch_id": str(created["batch_id"]),
        "count": int(created["count"]),
        "pending": int(created["pending"]),
        "reused": int(created["reused"]),
        "canceled": int(created["canceled"]),
        "total_rows": int(parsed.total_rows),
        "invalid": len(parsed.errors),
        "errors": [dict(err) for err in parsed.errors[: max(0, int(max_errors))]],
    }


def enqueue_generated(
    store: QueueStore,
    *,
    label: str,
    notes: str = "",
    axes: dict[str, Any] | None = None,
    preset: str | None = None,
    mode: str = "factorial",
    count: int | None = None,
    seed: int = 42,
    weights: dict[str, Any] | None = None,
    enqueue: bool = True,
    reuse: bool = True,
    priority: int = 0,
    max_attempts: int = 2,
    def_bundle: dict[str, Any] | None = None,
    max_rows: int = MAX_FACTORIAL_ROWS,
    now: float | None = None,
) -> dict[str, Any]:
    """Eksenlerden senaryo partisi üretip kuyruğa ekler (``scenarios.batch``).

    Eksen seçimi: ``axes`` verilmişse o (eksik anahtarlar ``DEFAULT_AXES``'ten
    tamamlanır); yoksa ``preset`` → ``{**DEFAULT_AXES, **PRESETS[preset]}``;
    ikisi de yoksa ``DEFAULT_AXES``. ``estimate`` üretimden önce
    ``count_combinations`` ile hesaplanır ve parti kaydına da yazılır.
    ``enqueue=False`` yeni işler aynı işlemde ``canceled`` olarak eklenir.

    Returns:
        ``{"batch_id", "count", "pending", "reused", "canceled", "estimate"}``
        — ``estimate`` ``count_combinations`` çıktısıdır (``mode``, ``total``,
        ``breakdown``).

    Raises:
        ValueError: Bilinmeyen ön ayar/eksen/mod, geçersiz ağırlık, weighted
            modda eksik ``count``, güvenlik sınırı aşımı ya da tanım paketi yok.
        TypeError: Eksen/ağırlık/parti satırı tipleri hatalıysa.
    """
    bundle = resolve_def_bundle(store) if def_bundle is None else normalize_def_bundle(def_bundle)
    raw_axes: dict[str, Any] | None
    if axes is not None:
        raw_axes = dict(axes)
    elif preset is not None:
        if preset not in PRESETS:
            raise ValueError(f"bilinmeyen ön ayar: {preset!r} (izinli: {sorted(PRESETS)})")
        raw_axes = {**DEFAULT_AXES, **PRESETS[preset]}
    else:
        raw_axes = None
    normalized = normalize_axes(raw_axes)
    estimate = count_combinations(normalized, mode=mode, count=count)
    rows = generate_batch(
        normalized,
        mode=mode,
        count=count,
        seed=int(seed),
        weights=weights,
        max_rows=int(max_rows),
    )
    created = store.create_batch(
        rows,
        def_bundle=bundle,
        label=label,
        notes=notes,
        source="generated",
        seed=int(seed),
        mode=mode,
        axes=normalized,
        priority=int(priority),
        max_attempts=int(max_attempts),
        reuse=bool(reuse),
        enqueue=bool(enqueue),
        batch_meta={"row_count": len(rows), "preset": preset, "estimate_total": estimate["total"]},
        now=now,
    )
    return {
        "batch_id": str(created["batch_id"]),
        "count": int(created["count"]),
        "pending": int(created["pending"]),
        "reused": int(created["reused"]),
        "canceled": int(created["canceled"]),
        "estimate": estimate,
    }


# --------------------------------------------------------------- temizlik


def _validate_older_than_days(older_than_days: float) -> float:
    """``older_than_days`` sonlu ve ≥ 0 sayı mı? (NaN/inf/negatif → ``ValueError``)."""
    try:
        days = float("nan") if isinstance(older_than_days, bool) else float(older_than_days)
    except (TypeError, ValueError) as exc:
        raise ValueError("older_than_days sonlu ve ≥ 0 sayı olmalı") from exc
    if not math.isfinite(days):
        raise ValueError("older_than_days sonlu olmalı (NaN/inf kabul edilmez)")
    if days < 0.0:
        raise ValueError("older_than_days negatif olamaz")
    return days


def _normalize_statuses(statuses: Sequence[str] | str) -> set[str]:
    """Durum listesini (virgüllü metin ya da dizi) doğrular ve kümeye çevirir."""
    if isinstance(statuses, str):
        items = [part.strip() for part in statuses.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in statuses if str(part).strip()]
    if not items:
        raise ValueError("statuses boş olamaz (ör. done,failed,canceled)")
    allowed = set(JOB_STATUSES)
    unknown = sorted(set(items) - allowed)
    if unknown:
        raise ValueError(f"bilinmeyen durum(lar): {unknown} (izinli: {list(JOB_STATUSES)})")
    return set(items)


def purge_batches(
    store: QueueStore,
    *,
    older_than_days: float = 0.0,
    statuses: Sequence[str] = DEFAULT_PURGE_STATUSES,
    runs_root: str | Path | None = None,
    dry_run: bool = True,
    now: float | None = None,
) -> dict[str, Any]:
    """Eski ve tamamen terminal partileri siler (varsayılan: yalnız adayları raporlar).

    Aday koşulları (``store.list_batches`` üzerinden):

    * ``created_at <= now − older_than_days * 86400``,
    * partide ``pending`` ya da ``running`` iş yok,
    * tüm iş durumları ``statuses`` kümesinde (``counts.total == Σ counts[s]``).

    ``dry_run=False`` ise her aday için ``store.delete_batch(batch_id)`` çağrılır;
    ``runs_root`` verilmişse ``runs_root/<safe_name(batch_id)>`` dizini yalnız
    ``runs_root.resolve()`` altındaysa ve varsa ``shutil.rmtree`` ile kaldırılır
    (yoksa sessizce atlanır). ``rmtree`` ``OSError`` fırlatırsa hata
    ``dir_errors`` listesine yazılır, DB silinmiş kalır ve döngü diğer
    adaylarla devam eder (H20).

    Returns:
        ``{"candidates": [...], "deleted": [batch_id...], "removed_dirs": [...],
        "dir_errors": [{"path", "error"}...], "dry_run": bool}`` — her adayda
        ``batch_id, label, created_at, age_days, total, counts`` ve düz durum
        sayaçları (``pending``, ``running``, ``done``, ``failed``, ``canceled``)
        bulunur.

    Raises:
        ValueError: ``older_than_days`` sonlu değilse/negatifse ya da
            ``statuses`` geçersizse.
    """
    days = _validate_older_than_days(older_than_days)
    wanted = _normalize_statuses(statuses)
    ts = time.time() if now is None else float(now)
    cutoff = ts - days * 86400.0
    candidates: list[dict[str, Any]] = []
    for batch in store.list_batches():
        created_raw = batch.get("created_at")
        if created_raw is None:
            continue
        created_at = float(created_raw)
        if created_at > cutoff:
            continue
        counts = batch.get("counts") or {}
        if int(counts.get("pending", 0)) != 0 or int(counts.get("running", 0)) != 0:
            continue
        total = int(counts.get("total", 0))
        covered = sum(int(counts.get(status, 0)) for status in wanted)
        if total != covered:
            continue
        item: dict[str, Any] = {
            "batch_id": str(batch["batch_id"]),
            "label": str(batch.get("label") or ""),
            "created_at": created_at,
            "age_days": (ts - created_at) / 86400.0,
            "total": total,
            "counts": dict(counts),
        }
        for status in JOB_STATUSES:
            item[status] = int(counts.get(status, 0))
        candidates.append(item)
    deleted: list[str] = []
    removed_dirs: list[str] = []
    dir_errors: list[dict[str, str]] = []
    if not dry_run:
        root_raw = Path(runs_root) if runs_root is not None else None
        root_resolved = root_raw.resolve() if root_raw is not None else None
        for item in candidates:
            batch_id = str(item["batch_id"])
            try:
                store.delete_batch(batch_id)
            except (KeyError, ValueError):
                continue  # yarış: parti zaten silinmiş ya da çalışan iş var
            deleted.append(batch_id)
            if root_raw is None or root_resolved is None:
                continue
            target = root_raw / safe_name(batch_id)
            try:
                resolved = target.resolve()
            except OSError:  # pragma: no cover — bozuk yol
                continue
            if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
                continue
            if target.is_symlink() or not target.is_dir():
                continue
            try:
                shutil.rmtree(target)
            except OSError as exc:
                dir_errors.append({"path": str(target), "error": f"{type(exc).__name__}: {exc}"})
                continue
            removed_dirs.append(str(target))
    return {
        "candidates": candidates,
        "deleted": deleted,
        "removed_dirs": removed_dirs,
        "dir_errors": dir_errors,
        "dry_run": bool(dry_run),
    }


def prune_telemetry(
    runs_root: str | Path,
    *,
    older_than_days: float = 7.0,
    dry_run: bool = True,
    now: float | None = None,
) -> dict[str, Any]:
    """``runs_root/<parti>/telemetry/`` altındaki eski telemetri dosyalarını temizler.

    Taranan yol ``runs_root/*/telemetry/*`` (tek seviye parti dizini) olup
    yalnız düzenli dosyalardan adı ``.csv``, ``.csv.gz`` ya da
    ``.flight_result.json`` ile bitenler dikkate alınır (H06). ``mtime <=
    now − older_than_days * 86400`` olanlar adaydır. ``summary.json`` gibi
    diğer dosyalara ve yeni telemetriye dokunulmaz.

    Yol güvenliği: yalnız ``runs_root.resolve()`` altındaki, çözümlenmiş
    yolu ``.../telemetry/<dosya>`` biçiminde kalan dosyalar işlenir
    (sembolik bağlantılarla kök dışına çıkılamaz).

    Raises:
        ValueError: ``runs_root`` yok/dizin değilse ya da ``older_than_days``
            sonlu değilse/negatifse (NaN/inf kabul edilmez, H16).
    """
    days = _validate_older_than_days(older_than_days)
    root = Path(runs_root)
    if not root.is_dir():
        raise ValueError(f"runs_root bulunamadı ya da dizin değil: {root}")
    ts = time.time() if now is None else float(now)
    cutoff = ts - days * 86400.0
    root_resolved = root.resolve()
    candidates: list[str] = []
    sizes: dict[str, int] = {}
    for entry in sorted(root.glob("*/telemetry/*"), key=lambda p: str(p)):
        name = entry.name
        if not name.endswith(TELEMETRY_SUFFIXES):
            continue
        try:
            if not entry.is_file() or entry.is_symlink():
                continue
            resolved = entry.resolve()
            stat = entry.stat()
        except OSError:
            continue
        if resolved.parent.name != "telemetry" or not resolved.is_relative_to(root_resolved):
            continue
        if stat.st_mtime > cutoff:
            continue
        candidates.append(str(entry))
        sizes[str(entry)] = int(stat.st_size)
    deleted: list[str] = []
    freed_bytes = 0
    if dry_run:
        freed_bytes = sum(sizes.values())
    else:
        for path_str in candidates:
            try:
                Path(path_str).unlink()
            except OSError:
                continue
            deleted.append(path_str)
            freed_bytes += sizes[path_str]
    return {
        "candidates": candidates,
        "deleted": deleted,
        "freed_bytes": int(freed_bytes),
        "dry_run": bool(dry_run),
        "runs_root": str(root),
    }


# --------------------------------------------------------------- yedek / vacuum


def backup_queue(
    queue_path: str | Path, out_dir: str | Path, *, now: float | None = None
) -> dict[str, Any]:
    """Kuyruk SQLite dosyasının tutarlı yedeğini ``Connection.backup`` ile alır.

    Hedef dosya ``out_dir/queue-<YYYYmmdd-HHMMSS>.sqlite3`` (UTC zaman
    damgası). Kaynakta ``-wal`` varsa önce ``PRAGMA wal_checkpoint(PASSIVE)``
    denenir; yedek tek dosyadır.

    Raises:
        ValueError: Kaynak dosya yoksa ya da ``out_dir`` bir dosyaysa.
        sqlite3.Error: Kaynak geçerli bir SQLite dosyası değilse.
    """
    src = Path(queue_path)
    if not src.is_file():
        raise ValueError(f"kuyruk dosyası bulunamadı: {src}")
    ts = time.time() if now is None else float(now)
    out = Path(out_dir)
    if out.exists() and not out.is_dir():
        raise ValueError(f"--out bir dizin olmalı: {out}")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(ts))
    dest = out / f"queue-{stamp}.sqlite3"
    counter = 1
    while dest.exists():
        dest = out / f"queue-{stamp}-{counter}.sqlite3"
        counter += 1
    wal_path = Path(f"{src}-wal")
    wal_existed = wal_path.exists()
    checkpointed = False
    src_conn = sqlite3.connect(str(src), timeout=30.0)
    try:
        if wal_existed:
            try:
                src_conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                checkpointed = True
            except sqlite3.Error:
                checkpointed = False
        dest_conn = sqlite3.connect(str(dest))
        try:
            src_conn.backup(dest_conn)
            dest_conn.commit()
        finally:
            dest_conn.close()
    finally:
        src_conn.close()
    size_bytes = int(dest.stat().st_size)
    return {
        "source": str(src),
        "out": str(dest),
        "size_bytes": size_bytes,
        "wal_existed": bool(wal_existed),
        "checkpointed": bool(checkpointed),
        "created_at": ts,
    }


def vacuum_queue(
    queue_path: str | Path, *, dry_run: bool = True, now: float | None = None
) -> dict[str, Any]:
    """Kuyruk SQLite dosyasını ``VACUUM`` ile sıkıştırır; önce/sonra boyutu raporlar.

    ``dry_run=True`` yalnız mevcut boyutu döndürür. Uygulamada ``VACUUM`` öncesi
    ve sonrası WAL checkpoint denenir; tablo varsa ``audit`` kaydı
    (``queue.vacuum``, aktör ``cli``) eklenir.

    Raises:
        ValueError: Kuyruk dosyası yoksa.
        sqlite3.Error: Dosya geçerli bir SQLite dosyası değilse.
    """
    path = Path(queue_path)
    if not path.is_file():
        raise ValueError(f"kuyruk dosyası bulunamadı: {path}")
    before = int(path.stat().st_size)
    wal = Path(f"{path}-wal")
    wal_before = int(wal.stat().st_size) if wal.exists() else 0
    result: dict[str, Any] = {
        "path": str(path),
        "before_bytes": before,
        "after_bytes": before,
        "wal_before_bytes": wal_before,
        "wal_after_bytes": wal_before,
        "freed_bytes": 0,
        "dry_run": bool(dry_run),
        "vacuumed": False,
    }
    if dry_run:
        return result
    ts = time.time() if now is None else float(now)
    conn = sqlite3.connect(str(path), timeout=30.0, isolation_level=None)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        after = int(path.stat().st_size)
        wal_after = int(wal.stat().st_size) if wal.exists() else 0
        result["after_bytes"] = after
        result["wal_after_bytes"] = wal_after
        result["freed_bytes"] = before - after
        has_audit = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit'"
        ).fetchone() is not None
        if has_audit:
            conn.execute(
                "INSERT INTO audit(at, actor, action, target, detail) VALUES (?, 'cli', ?, ?, ?)",
                (ts, "queue.vacuum", path.name, f"{before}→{after} bayt"),
            )
    finally:
        conn.close()
    result["vacuumed"] = True
    return result


# --------------------------------------------------------------- doctor (G01)


def _doctor_check(name: str, status: str, detail: str, hint: str = "") -> dict[str, Any]:
    """``doctor`` kontrol kaydı (``status``: ``ok`` | ``warn`` | ``fail``)."""
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def doctor(
    *,
    queue_path: str | Path | None = None,
    runs_root: str | Path | None = None,
    port: int = DOCTOR_PORT,
    root: str | Path | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Kurulum/ortam/kuyruk sağlık kontrolü (G01); yapılandırılmış rapor döndürür.

    Kontroller: Python sürümü, jsbsim import + sürüm, gerekli modül importları
    (``engine``, ``admin``, ``runner_jsbsim``, ``scenarios``, ``metrics``,
    ``orchestrator``), kuyruk dosyası (``PRAGMA integrity_check``, şema sürümü,
    parti/iş sayısı, ``default_def``), ``runs_root`` yazılabilirliği + boş disk,
    127.0.0.1:<port> müsaitliği, 9 sözleşme şeması ve örnek JSON dosyaları.

    Kuyruk dosyası yoksa bu bir uyarıdır (ilk açılışta oluşturulur); bilinmeyen
    şema sürümü, bozuk integrity ya da bozuk ``default_def`` kritik hatadır.

    Returns:
        ``{"ok": bool, "checks": [{"name", "status", "detail", "hint"}],
        "failed": [ad...], "warnings": [ad...], "version", "queue", "runs_root",
        "port", "root", "generated_at"}``.
    """
    ts = time.time() if now is None else float(now)
    base = Path(root).resolve() if root is not None else Path(__file__).resolve().parent.parent
    qpath = Path(queue_path) if queue_path is not None else Path(env_queue_default())
    rroot = Path(runs_root) if runs_root is not None else Path(env_runs_default())
    checks: list[dict[str, Any]] = []

    # 1) Python sürümü
    vi = sys.version_info
    py_text = f"{vi.major}.{vi.minor}.{vi.micro}"
    if (vi.major, vi.minor) >= DOCTOR_MIN_PYTHON:
        checks.append(_doctor_check("python", "ok", f"Python {py_text}"))
    else:
        checks.append(_doctor_check(
            "python", "fail", f"Python {py_text}",
            f"Python ≥ {DOCTOR_MIN_PYTHON[0]}.{DOCTOR_MIN_PYTHON[1]} gerekli — .venv'i güncelleyin",
        ))

    # 2) jsbsim
    try:
        jsbsim = importlib.import_module("jsbsim")
        jsb_version = getattr(jsbsim, "__version__", None) or "sürüm bilgisi yok"
        checks.append(_doctor_check("jsbsim", "ok", f"jsbsim {jsb_version}"))
    except (ImportError, OSError) as exc:
        checks.append(_doctor_check(
            "jsbsim", "fail", f"jsbsim içe aktarılamadı: {type(exc).__name__}: {exc}",
            ".venv\\Scripts\\python -m pip install jsbsim (uçuşlar için zorunlu)",
        ))

    # 3) gerekli modüller
    missing_modules: list[str] = []
    for module_name in DOCTOR_MODULES:
        try:
            importlib.import_module(module_name)
        except (ImportError, OSError):
            missing_modules.append(module_name)
    if missing_modules:
        checks.append(_doctor_check(
            "modules", "fail", f"eksik modüller: {', '.join(missing_modules)}",
            "depoyu eksiksiz kopyalayın ve .venv içinden çalıştırın",
        ))
    else:
        checks.append(_doctor_check(
            "modules", "ok", f"{len(DOCTOR_MODULES)} modül içe aktarıldı: "
            f"{', '.join(DOCTOR_MODULES)}"
        ))

    # 4) kuyruk dosyası
    if not qpath.exists():
        checks.append(_doctor_check(
            "queue", "warn", f"kuyruk dosyası yok: {qpath}",
            "ilk açılışta oluşturulur (stats/enqueue ya da panel), gerekirse `engine.tools backup`",
        ))
    elif qpath.is_dir():
        raise ValueError(f"kuyruk yolu bir dizin: {qpath}")
    else:
        try:
            conn = sqlite3.connect(str(qpath), timeout=5.0)
            try:
                rows = conn.execute("PRAGMA integrity_check").fetchall()
                integrity = [str(row[0]) for row in rows]
                if integrity == ["ok"]:
                    checks.append(_doctor_check("queue.integrity", "ok", "integrity_check: ok"))
                else:
                    checks.append(_doctor_check(
                        "queue.integrity", "fail",
                        f"integrity_check: {'; '.join(integrity[:5])}",
                        "kuyruk dosyası bozuk — yedekten dönün (`engine.tools backup` ile yedek alın)",
                    ))
                has_meta = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
                ).fetchone() is not None
                version: str | None = None
                raw_default: str | None = None
                if has_meta:
                    row = conn.execute(
                        "SELECT value FROM meta WHERE key = 'schema_version'"
                    ).fetchone()
                    version = None if row is None else str(row[0])
                    def_row = conn.execute(
                        "SELECT value FROM meta WHERE key = 'default_def'"
                    ).fetchone()
                    raw_default = None if def_row is None else str(def_row[0])
                if version is None:
                    checks.append(_doctor_check(
                        "queue.schema", "warn", "şema sürümü yok (boş ya da yeni dosya)",
                        "kuyruk ilk açılışta şemayla kurulur",
                    ))
                elif version == QUEUE_SCHEMA_VERSION:
                    checks.append(_doctor_check("queue.schema", "ok", f"şema {version}"))
                elif version in ("w6_queue/1", "w6_queue/2"):
                    checks.append(_doctor_check(
                        "queue.schema", "warn",
                        f"şema {version} — açılışta {QUEUE_SCHEMA_VERSION} sürümüne yükseltilecek "
                        "(önce .bak yedeği alınır)",
                    ))
                else:
                    checks.append(_doctor_check(
                        "queue.schema", "fail", f"bilinmeyen şema sürümü: {version}",
                        f"bu kod {QUEUE_SCHEMA_VERSION} bekliyor — güncel engine ile açın",
                    ))
                table_names = {
                    str(row[0])
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                if {"batches", "jobs"} <= table_names:
                    batches_n = int(conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0])
                    jobs_n = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
                    checks.append(_doctor_check(
                        "queue.counts", "ok", f"{batches_n} parti · {jobs_n} iş"
                    ))
                if not raw_default:
                    checks.append(_doctor_check(
                        "queue.default_def", "warn", "varsayılan tanım paketi yok",
                        "paneli bir kez açın ya da `engine.tools set-default-def` kullanın",
                    ))
                else:
                    try:
                        parsed = json.loads(raw_default)
                        normalized = normalize_def_bundle(parsed)
                        digest = def_bundle_hash(normalized)[:12]
                        checks.append(_doctor_check(
                            "queue.default_def", "ok",
                            f"varsayılan tanım paketi geçerli (def_hash {digest}…)",
                        ))
                    except (TypeError, ValueError) as exc:
                        checks.append(_doctor_check(
                            "queue.default_def", "fail",
                            f"varsayılan tanım paketi bozuk: {exc}",
                            "`engine.tools set-default-def` ile yeniden yazın",
                        ))
            finally:
                conn.close()
        except sqlite3.Error as exc:
            checks.append(_doctor_check(
                "queue", "fail", f"kuyruk açılamadı: {exc}",
                "geçerli bir kuyruk SQLite dosyası verin (--queue)",
            ))

    # 5) runs_root yazılabilirliği + boş disk
    try:
        if rroot.exists() and not rroot.is_dir():
            raise NotADirectoryError(str(rroot))
        rroot.mkdir(parents=True, exist_ok=True)
        probe = rroot / f".doctor-probe-{os.getpid()}-{time.time_ns()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        free_bytes = int(shutil.disk_usage(str(rroot)).free)
        free_gb = free_bytes / (1024.0 ** 3)
        if free_bytes < DOCTOR_MIN_FREE_BYTES:
            checks.append(_doctor_check(
                "runs_root", "warn", f"{rroot} yazılabilir ama boş disk az: {free_gb:.2f} GB",
                "eski koşum dizinlerini `purge --runs-root` / `prune-telemetry` ile temizleyin",
            ))
        else:
            checks.append(_doctor_check(
                "runs_root", "ok", f"{rroot} yazılabilir · boş disk {free_gb:.1f} GB"
            ))
    except OSError as exc:
        checks.append(_doctor_check(
            "runs_root", "fail", f"{rroot} yazılamıyor: {type(exc).__name__}: {exc}",
            "yazılabilir bir dizin verin (--runs-root ya da EVO_RUNS_DIR)",
        ))

    # 6) port
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", int(port)))
        checks.append(_doctor_check("port", "ok", f"127.0.0.1:{int(port)} müsait"))
    except OSError as exc:
        checks.append(_doctor_check(
            "port", "warn", f"127.0.0.1:{int(port)} müsait değil: {exc}",
            "panel zaten çalışıyor olabilir ya da admin.server --port ile başka port deneyin",
        ))

    # 7) sözleşme şemaları + örnek dosyalar
    schemas_dir = base / "contracts" / "schemas"
    missing_schemas: list[str] = []
    broken_schemas: list[str] = []
    for schema_name in DOCTOR_SCHEMA_FILES:
        schema_path = schemas_dir / schema_name
        if not schema_path.is_file():
            missing_schemas.append(schema_name)
            continue
        try:
            json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            broken_schemas.append(f"{schema_name}: {exc}")
    if missing_schemas or broken_schemas:
        errors: list[str] = []
        if missing_schemas:
            errors.append(f"eksik: {', '.join(missing_schemas)}")
        if broken_schemas:
            errors.append(f"bozuk JSON: {', '.join(broken_schemas)}")
        checks.append(_doctor_check(
            "contracts.schemas", "fail", "; ".join(errors),
            "contracts/schemas dizinini eksiksiz kopyalayın",
        ))
    else:
        checks.append(_doctor_check(
            "contracts.schemas", "ok",
            f"{len(DOCTOR_SCHEMA_FILES)} sözleşme şeması mevcut ve geçerli JSON",
        ))
    examples_dir = base / "contracts" / "examples"
    example_files = sorted(examples_dir.rglob("*.json")) if examples_dir.is_dir() else []
    bad_examples: list[str] = []
    for example_path in example_files:
        try:
            json.loads(example_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            bad_examples.append(f"{example_path.name}: {exc}")
    if bad_examples:
        checks.append(_doctor_check(
            "contracts.examples", "fail", f"bozuk örnek JSON: {', '.join(bad_examples)}",
            "contracts/examples dosyalarını düzeltin",
        ))
    elif not examples_dir.is_dir():
        checks.append(_doctor_check(
            "contracts.examples", "warn", f"örnek dizini yok: {examples_dir}"
        ))
    else:
        checks.append(_doctor_check(
            "contracts.examples", "ok",
            f"{len(example_files)} örnek dosya geçerli JSON",
        ))

    failed = [check["name"] for check in checks if check["status"] == "fail"]
    warnings = [check["name"] for check in checks if check["status"] == "warn"]
    return {
        "ok": not failed,
        "checks": checks,
        "failed": failed,
        "warnings": warnings,
        "version": ENGINE_VERSION,
        "queue": str(qpath),
        "runs_root": str(rroot),
        "port": int(port),
        "root": str(base),
        "generated_at": ts,
    }


# --------------------------------------------------------------- CLI


def _csv_list(text: str) -> list[str]:
    """Virgülle ayrılmış listeyi boş öğeleri atarak döndürür."""
    return [item.strip() for item in str(text).split(",") if item.strip() != ""]


def _parse_float_list(text: str, name: str) -> list[float]:
    """``--speeds 0,20,40`` gibi sayı listesi bayrağını float listesine çevirir."""
    values: list[float] = []
    for part in _csv_list(text):
        try:
            values.append(float(part.replace(",", ".")))
        except ValueError as exc:
            raise ValueError(f"{name}: sayı listesi değil: {text!r}") from exc
    return values


def _pct(value: float | None) -> str:
    """Oranı yüzde metnine çevirir (``None`` → ``-``)."""
    return "-" if value is None else f"{value * 100:.1f}%"


def _fmt_num(value: Any, suffix: str = "", digits: int = 1) -> str:
    """Sayıyı sabit ondalıkla biçimler (``None``/sonlu değilse ``-``)."""
    if value is None or isinstance(value, bool):
        return "-"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(num):
        return "-"
    return f"{num:.{digits}f}{suffix}"


def _print_json(payload: Any) -> None:
    """Makine-okunur JSON çıktısı (Türkçe karakterler korunur)."""
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _migration_line(store: QueueStore) -> str | None:
    """Açılışta şema yükseltmesi olduysa Türkçe bildirim satırı (yoksa ``None``)."""
    if not store.migration_note:
        return None
    return f"Kuyruk {store.migration_note} yükseltildi (yedek: {store.migration_backup_path})"


def _print_migration(line: str | None) -> None:
    if line:
        print(line)


def _mut_mode(args: argparse.Namespace, command: str) -> bool:
    """``--dry-run`` / ``--yes`` ikilisinden birini zorunlu kılar; ``dry_run`` döndürür."""
    if args.dry_run and args.yes:
        raise ValueError("--dry-run ve --yes birlikte kullanılamaz")
    if not args.dry_run and not args.yes:
        raise ValueError(f"{command} için --dry-run (deneme) ya da --yes (uygula) belirtilmeli")
    return bool(args.dry_run)


def _add_queue_arg(parser: argparse.ArgumentParser) -> None:
    default_queue = env_queue_default()
    parser.add_argument(
        "--queue",
        default=default_queue,
        metavar="FILE",
        help=f"kuyruk SQLite dosyası (varsayılan: EVO_QUEUE ya da {default_queue})",
    )


def _add_json_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="saf JSON çıktısı (makine okur)")


def _add_mode_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dry-run", action="store_true", help="yalnız raporla, hiçbir değişiklik yapma"
    )
    parser.add_argument("--yes", action="store_true", help="değişikliği gerçekten uygula")


def _add_enqueue_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--notes", default="", help="parti notu")
    parser.add_argument(
        "--enqueue",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="partiyi kuyruğa al (--no-enqueue: ekle ama yeni işleri iptal olarak ekle)",
    )
    parser.add_argument(
        "--reuse",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="aynı senaryo+tanımla bitmiş iş varsa sonucu kopyala (--no-reuse: hep koş)",
    )
    parser.add_argument(
        "--priority", type=int, default=0, help="iş önceliği (büyük önce, varsayılan 0)"
    )
    parser.add_argument(
        "--max-attempts", type=int, default=2, help="iş başına deneme hakkı (varsayılan 2)"
    )
    parser.add_argument("--seed", type=int, default=42, help="tohum (varsayılan 42)")


def _add_def_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--autopilot-def", default=None, metavar="FILE", help="autopilot tanımı JSON dosyası"
    )
    parser.add_argument(
        "--aircraft-def", default=None, metavar="FILE", help="uçak tanımı JSON dosyası"
    )
    parser.add_argument(
        "--use-twin-commands",
        dest="use_twin_commands",
        action="store_true",
        default=None,
        help="options.use_twin_commands = true (verilmezse taban seçenek korunur)",
    )
    parser.add_argument(
        "--no-twin-commands",
        dest="use_twin_commands",
        action="store_false",
        default=None,
        help="options.use_twin_commands = false",
    )
    parser.add_argument(
        "--cruise-speedup",
        type=float,
        default=None,
        help="options.cruise_speedup değerini geçersiz kıl (sonlu pozitif sayı)",
    )


def _add_job_action_parser(
    sub: argparse._SubParsersAction, name: str, help_text: str
) -> argparse.ArgumentParser:
    parser = sub.add_parser(name, help=help_text)
    _add_queue_arg(parser)
    parser.add_argument("--id", type=int, required=True, metavar="N", help="iş kimliği")
    _add_mode_args(parser)
    _add_json_arg(parser)
    return parser


def _add_batch_action_parser(
    sub: argparse._SubParsersAction, name: str, help_text: str
) -> argparse.ArgumentParser:
    parser = sub.add_parser(name, help=help_text)
    _add_queue_arg(parser)
    parser.add_argument("--id", required=True, metavar="B", help="parti kimliği")
    _add_mode_args(parser)
    _add_json_arg(parser)
    return parser


def _build_parser() -> argparse.ArgumentParser:
    default_runs = env_runs_default()
    default_purge_runs = os.environ.get("EVO_RUNS_DIR") or None
    parser = argparse.ArgumentParser(
        prog="python -m engine.tools",
        description=(
            "Kuyruk araçları: istatistik, doctor, parti ekleme/temizliği, panelsiz kuyruk "
            "operasyonları, audit, yedekleme ve VACUUM."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"engine.tools {ENGINE_VERSION}",
        help="sürümü bas ve çık",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="KOMUT")

    p_stats = sub.add_parser("stats", help="kuyruk özetini bas")
    _add_queue_arg(p_stats)
    _add_json_arg(p_stats)

    p_doc = sub.add_parser("doctor", help="kurulum/ortam/kuyruk sağlık kontrolü (0/1/2)")
    _add_queue_arg(p_doc)
    p_doc.add_argument(
        "--runs-root",
        default=default_runs,
        metavar="R",
        help=f"koşum çıktı kökü (varsayılan: EVO_RUNS_DIR ya da {default_runs})",
    )
    _add_json_arg(p_doc)

    p_csv = sub.add_parser("enqueue-csv", help="CSV dosyasından parti ekle")
    _add_queue_arg(p_csv)
    p_csv.add_argument("--csv", required=True, metavar="FILE", help="senaryo CSV dosyası")
    p_csv.add_argument("--label", required=True, help="parti etiketi")
    _add_enqueue_args(p_csv)
    _add_def_args(p_csv)
    p_csv.add_argument(
        "--max-errors-shown",
        type=int,
        default=20,
        metavar="N",
        help="çıktıda gösterilecek en çok hatalı satır (varsayılan 20)",
    )
    _add_json_arg(p_csv)

    p_gen = sub.add_parser("enqueue-generate", help="eksenlerden parti üret ve ekle")
    _add_queue_arg(p_gen)
    p_gen.add_argument("--label", required=True, help="parti etiketi")
    p_gen.add_argument("--preset", choices=sorted(PRESETS), default=None, help="hazır eksen seçimi")
    p_gen.add_argument("--speeds", default=None, help="rüzgâr hızları kt, virgülle (ör. 0,20,40)")
    p_gen.add_argument("--directions", default=None, help="rüzgâr yönleri °, virgülle")
    p_gen.add_argument("--mass-fractions", default=None, help="kütle kesirleri (0 boş … 1 MTOW)")
    p_gen.add_argument("--cg-offsets", default=None, help="CG ofsetleri m, virgülle")
    p_gen.add_argument("--failures", default=None, help="arıza türleri, virgülle")
    p_gen.add_argument("--severities", default=None, help="arıza şiddetleri (0..1), virgülle")
    p_gen.add_argument(
        "--phases", default=None, help="başlangıç fazları, virgülle (boş metin = otomatik çizim)"
    )
    p_gen.add_argument(
        "--mode", choices=("factorial", "weighted"), default="factorial", help="üretim modu"
    )
    p_gen.add_argument("--count", type=int, default=None, help="weighted modda örnek sayısı")
    p_gen.add_argument(
        "--weights-file", default=None, metavar="JSON", help="eksen ağırlıkları JSON"
    )
    _add_enqueue_args(p_gen)
    _add_def_args(p_gen)
    _add_json_arg(p_gen)

    p_purge = sub.add_parser("purge", help="eski ve terminal partileri temizle")
    _add_queue_arg(p_purge)
    p_purge.add_argument(
        "--older-than-days",
        type=float,
        default=0.0,
        help="bu günden eski partiler aday olur (varsayılan 0; sonlu ve ≥ 0)",
    )
    p_purge.add_argument(
        "--statuses",
        default="done,failed,canceled",
        help="tüm işleri bu durumlardan olan partiler aday olur (varsayılan done,failed,canceled)",
    )
    p_purge.add_argument(
        "--runs-root",
        default=default_purge_runs,
        metavar="DIR",
        help="koşum çıktı kökü (verilirse parti dizinleri de silinir; EVO_RUNS_DIR)",
    )
    _add_mode_args(p_purge)
    _add_json_arg(p_purge)

    p_prune = sub.add_parser(
        "prune-telemetry",
        help="eski telemetri/flight_result dosyalarını temizle (kuyruk gerekmez)",
    )
    p_prune.add_argument(
        "--runs-root",
        default=default_runs,
        metavar="DIR",
        help=f"koşum çıktı kökü (varsayılan: EVO_RUNS_DIR ya da {default_runs})",
    )
    p_prune.add_argument(
        "--older-than-days",
        type=float,
        default=7.0,
        help="bu günden eski dosyalar aday olur (varsayılan 7; sonlu ve ≥ 0)",
    )
    _add_mode_args(p_prune)
    _add_json_arg(p_prune)

    p_workers = sub.add_parser("workers", help="işçi kayıtlarını listele")
    _add_queue_arg(p_workers)
    p_workers.add_argument(
        "--stale-s", type=float, default=30.0, help="kalp atışı bayatlama eşiği sn (varsayılan 30)"
    )
    _add_json_arg(p_workers)

    p_jobs = sub.add_parser("jobs", help="işleri filtrele ve listele")
    _add_queue_arg(p_jobs)
    p_jobs.add_argument("--status", default=None, help="durum süzgeci (pending|running|done|…)")
    p_jobs.add_argument(
        "--outcome", default=None, help="sonuç süzgeci (full_success|partial_success|failure)"
    )
    p_jobs.add_argument("--batch", dest="batch_id", default=None, metavar="B", help="parti kimliği")
    p_jobs.add_argument(
        "--search", default=None, metavar="METIN",
        help="scenario_id/etiket araması (%% ve _ joker değil, düz karakter)",
    )
    p_jobs.add_argument(
        "--infra-failure", dest="infra_failure", type=int, choices=(0, 1), default=None,
        help="altyapı hatası süzgeci (0|1)",
    )
    p_jobs.add_argument(
        "--reused", type=int, choices=(0, 1), default=None, help="reuse süzgeci (0|1)"
    )
    p_jobs.add_argument("--limit", type=int, default=50, help="en çok kaç iş (varsayılan 50)")
    p_jobs.add_argument("--offset", type=int, default=0, help="başlangıç ofseti (varsayılan 0)")
    p_jobs.add_argument("--order", default="desc", help="sıra: asc|desc (varsayılan desc)")
    _add_json_arg(p_jobs)

    p_job = sub.add_parser("job", help="tek iş işlemleri (cancel/retry)")
    job_sub = p_job.add_subparsers(dest="job_command", required=True, metavar="EYLEM")
    _add_job_action_parser(
        job_sub, "cancel", "işi iptal et (pending→canceled, running→iptal isteği)"
    )
    _add_job_action_parser(job_sub, "retry", "failed/canceled işi yeniden kuyruğa al")

    p_batch = sub.add_parser("batch", help="parti işlemleri (cancel/retry-failed/delete/notes)")
    batch_sub = p_batch.add_subparsers(dest="batch_command", required=True, metavar="EYLEM")
    _add_batch_action_parser(batch_sub, "cancel", "partinin bekleyen işlerini iptal et")
    p_br = _add_batch_action_parser(
        batch_sub, "retry-failed", "partinin failed/canceled işlerini yeniden kuyruğa al"
    )
    p_br.add_argument(
        "--status", choices=("failed", "canceled", "both"), default="both",
        help="hangi durumlar yeniden denenecek (varsayılan both)",
    )
    _add_batch_action_parser(batch_sub, "delete", "partiyi ve işlerini sil (çalışan iş yoksa)")
    p_bn = _add_batch_action_parser(batch_sub, "notes", "parti notunu güncelle")
    p_bn.add_argument("--notes", required=True, help="yeni parti notu")

    p_audit = sub.add_parser("audit", help="denetim kayıtları: listele, dışa aktar, buda")
    _add_queue_arg(p_audit)
    p_audit.add_argument("--limit", type=int, default=50, help="en çok kaç kayıt (varsayılan 50)")
    p_audit.add_argument("--action", default=None, metavar="A", help="eylem süzgeci")
    p_audit.add_argument("--actor", default=None, metavar="X", help="aktör süzgeci (tam eşleşme)")
    p_audit.add_argument(
        "--export", default=None, metavar="FILE", help="kayıtları .csv ya da .json dosyasına yaz"
    )
    p_audit.add_argument(
        "--older-than-days", type=float, default=None, metavar="N",
        help="bu günden eski kayıtları buda (--yes zorunlu; dry-run yok)",
    )
    p_audit.add_argument("--yes", action="store_true", help="--older-than-days budamasını uygula")
    _add_json_arg(p_audit)

    p_backup = sub.add_parser("backup", help="kuyruk dosyasının SQLite yedeğini al")
    _add_queue_arg(p_backup)
    p_backup.add_argument("--out", required=True, metavar="DIR", help="yedek dizini")
    _add_json_arg(p_backup)

    p_vacuum = sub.add_parser("vacuum", help="kuyruk SQLite dosyasını VACUUM ile sıkıştır")
    _add_queue_arg(p_vacuum)
    _add_mode_args(p_vacuum)
    _add_json_arg(p_vacuum)

    p_sdd = sub.add_parser("set-default-def", help="kuyruğun varsayılan tanım paketini ayarla")
    _add_queue_arg(p_sdd)
    p_sdd.add_argument(
        "--autopilot-def", required=True, metavar="FILE", help="autopilot tanımı JSON dosyası"
    )
    p_sdd.add_argument(
        "--aircraft-def", default=None, metavar="FILE",
        help="uçak tanımı JSON dosyası (verilmezse mevcut taban/varsayılan korunur)",
    )
    p_sdd.add_argument(
        "--options", default=None, metavar="JSON",
        help="options için JSON nesnesi (ör. '{\"cruise_speedup\": 2.0}')",
    )
    _add_mode_args(p_sdd)
    _add_json_arg(p_sdd)
    return parser


def _cmd_stats(args: argparse.Namespace) -> int:
    with QueueStore(args.queue) as store:
        stats = store.stats()
        migration = _migration_line(store)
    if args.json:
        payload = dict(stats)
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    counts = stats["counts"]
    outcomes = stats["outcomes"]
    print(f"Kuyruk: {stats['path']} · şema {stats['schema_version']}")
    _print_migration(migration)
    print(
        f"  işler: toplam {counts['total']} · bekleyen {counts['pending']} · "
        f"çalışan {counts['running']} · tamam {counts['done']} (yeniden kullanılan "
        f"{stats['reused']}) · hata {counts['failed']} · iptal {counts['canceled']}"
    )
    print(
        f"  sonuç: full_success {outcomes['full_success']} · partial_success "
        f"{outcomes['partial_success']} · failure {outcomes['failure']} · tam başarı oranı "
        f"{_pct(stats['full_success_rate'])} · hız {stats['throughput_per_min']:.1f} iş/dk · "
        f"canlı işçi {stats['workers_alive']}"
    )
    print(
        f"  altyapı hatası {stats.get('infra_failures', 0)} · en eski bekleyen "
        f"{_fmt_num(stats.get('oldest_pending_age_s'), ' sn', 1)} · ort. max_g "
        f"{_fmt_num(stats.get('avg_max_g'), ' G', 2)} · ort. süre "
        f"{_fmt_num(stats.get('avg_wall_s'), ' sn', 1)} · son 60 sn "
        f"{stats.get('done_last_60s', 0)}"
    )
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = doctor(queue_path=args.queue, runs_root=args.runs_root)
    if args.json:
        _print_json(report)
    else:
        fails = len(report["failed"])
        warns = len(report["warnings"])
        head = "TAMAM" if report["ok"] else "SORUN VAR"
        print(
            f"Doctor: {head} · sürüm {report['version']} · {len(report['checks'])} kontrol · "
            f"hata {fails} · uyarı {warns}"
        )
        labels = {"ok": "TAMAM", "warn": "UYARI", "fail": "HATA"}
        for check in report["checks"]:
            tag = labels.get(str(check["status"]), str(check["status"]))
            print(f"  [{tag}] {check['name']}: {check['detail']}")
            if check.get("hint"):
                print(f"         öneri: {check['hint']}")
    return 0 if report["ok"] else 1


def _cmd_enqueue_csv(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.is_file():
        raise ValueError(f"CSV dosyası bulunamadı: {csv_path}")
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        bundle = resolve_def_bundle(
            store,
            autopilot_def_path=args.autopilot_def,
            aircraft_def_path=args.aircraft_def,
            use_twin_commands=args.use_twin_commands,
            cruise_speedup=args.cruise_speedup,
        )
        result = enqueue_csv(
            store,
            csv_text,
            label=args.label,
            notes=args.notes,
            enqueue=bool(args.enqueue),
            reuse=bool(args.reuse),
            priority=int(args.priority),
            max_attempts=int(args.max_attempts),
            seed=int(args.seed),
            def_bundle=bundle,
        )
    if args.json:
        payload = dict(result)
        payload["label"] = args.label
        payload["enqueued"] = bool(args.enqueue)
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    line = (
        f"Parti {result['batch_id']} oluşturuldu: {args.label} · {result['count']} geçerli satır "
        f"({result['pending']} bekleyen, {result['reused']} yeniden kullanılan, "
        f"{result['canceled']} iptal) · "
        f"{result['total_rows']} toplam satır · {result['invalid']} hatalı"
    )
    if not args.enqueue:
        line += " · kuyruğa alınmadı (bekleyenler iptal edildi)"
    print(line)
    shown = result["errors"][: max(0, int(args.max_errors_shown))]
    for err in shown:
        sid = err.get("scenario_id") or "-"
        messages = "; ".join(str(msg) for msg in err.get("errors", []))
        print(f"  satır {err.get('row')} ({sid}): {messages}")
    remaining = int(result["invalid"]) - len(shown)
    if remaining > 0:
        print(f"  … ve {remaining} hatalı satır daha")
    return 0


def _build_cli_axes(args: argparse.Namespace) -> dict[str, Any]:
    """``enqueue-generate`` bayraklarını (preset + tek tek eksenler) eksen sözlüğüne çevirir."""
    base: dict[str, Any] = PRESETS[args.preset] if args.preset is not None else {}
    axes: dict[str, Any] = {**DEFAULT_AXES, **base}
    if args.speeds is not None:
        axes["speeds_kt"] = _parse_float_list(args.speeds, "--speeds")
    if args.directions is not None:
        axes["directions_deg"] = _parse_float_list(args.directions, "--directions")
    if args.mass_fractions is not None:
        axes["mass_fractions"] = _parse_float_list(args.mass_fractions, "--mass-fractions")
    if args.cg_offsets is not None:
        axes["cg_offsets_m"] = _parse_float_list(args.cg_offsets, "--cg-offsets")
    if args.failures is not None:
        axes["failure_types"] = _csv_list(args.failures)
    if args.severities is not None:
        axes["severities"] = _parse_float_list(args.severities, "--severities")
    if args.phases is not None:
        axes["onset_phases"] = _csv_list(args.phases) or None
    return axes


def _cmd_enqueue_generate(args: argparse.Namespace) -> int:
    axes = _build_cli_axes(args)
    weights = (
        _load_json_object(args.weights_file, "ağırlık") if args.weights_file else None
    )
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        bundle = resolve_def_bundle(
            store,
            autopilot_def_path=args.autopilot_def,
            aircraft_def_path=args.aircraft_def,
            use_twin_commands=args.use_twin_commands,
            cruise_speedup=args.cruise_speedup,
        )
        result = enqueue_generated(
            store,
            label=args.label,
            notes=args.notes,
            axes=axes,
            preset=None,
            mode=args.mode,
            count=args.count,
            seed=int(args.seed),
            weights=weights,
            enqueue=bool(args.enqueue),
            reuse=bool(args.reuse),
            priority=int(args.priority),
            max_attempts=int(args.max_attempts),
            def_bundle=bundle,
        )
    if args.json:
        payload = dict(result)
        payload["label"] = args.label
        payload["enqueued"] = bool(args.enqueue)
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    estimate = result["estimate"]
    line = (
        f"Parti {result['batch_id']} oluşturuldu: {args.label} · mod={estimate['mode']} · "
        f"{result['count']} satır (tahmin {estimate['total']}) · {result['pending']} bekleyen · "
        f"{result['reused']} yeniden kullanılan · {result['canceled']} iptal"
    )
    if not args.enqueue:
        line += " · kuyruğa alınmadı (bekleyenler iptal edildi)"
    print(line)
    breakdown = estimate["breakdown"]
    print(
        f"  kırılım: hız {breakdown['speeds']} × yön {breakdown['directions']} × kütle "
        f"{breakdown['mass']} × CG {breakdown['cg']} × arıza-çeşidi "
        f"{breakdown['failure_variants']} · şiddet {breakdown['severities']} · "
        f"faz {breakdown['onset_phases'] or 'otomatik'}"
    )
    return 0


def _cmd_purge(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "purge")
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        result = purge_batches(
            store,
            older_than_days=float(args.older_than_days),
            statuses=args.statuses,
            runs_root=args.runs_root,
            dry_run=dry_run,
        )
    if args.json:
        payload = dict(result)
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    candidates = result["candidates"]
    if dry_run:
        print(
            f"Temizlik (deneme): {len(candidates)} aday parti · hiçbir şey silinmedi "
            "(uygulamak için --yes)"
        )
        for item in candidates:
            print(
                f"  {item['batch_id']} · {item['label'] or '-'} · {item['total']} iş "
                f"(done {item['done']}, failed {item['failed']}, canceled {item['canceled']}) · "
                f"{item['age_days']:.1f} gün"
            )
        return 0
    dir_errors = result["dir_errors"]
    line = (
        f"Temizlik: {len(candidates)} aday parti · {len(result['deleted'])} parti silindi · "
        f"{len(result['removed_dirs'])} koşum dizini kaldırıldı"
    )
    if dir_errors:
        line += f" · {len(dir_errors)} dizin hatası"
    print(line)
    for batch_id in result["deleted"]:
        print(f"  silindi: {batch_id}")
    for directory in result["removed_dirs"]:
        print(f"  dizin silindi: {directory}")
    for err in dir_errors:
        print(f"  dizin silinemedi: {err['path']} ({err['error']})")
    return 0


def _cmd_prune_telemetry(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "prune-telemetry")
    result = prune_telemetry(
        args.runs_root,
        older_than_days=float(args.older_than_days),
        dry_run=dry_run,
    )
    if args.json:
        _print_json(result)
        return 0
    candidates = result["candidates"]
    freed_mb = result["freed_bytes"] / (1024.0 * 1024.0)
    mode = "dry-run" if dry_run else "silindi"
    print(
        f"Telemetri temizliği: {len(candidates)} telemetri dosyası aday · "
        f"{freed_mb:.3f} MB · {mode}"
    )
    if dry_run:
        for path in candidates:
            print(f"  aday: {path}")
        if candidates:
            print("  (silmek için --yes)")
        return 0
    for path in result["deleted"]:
        print(f"  silindi: {path}")
    return 0


def _cmd_workers(args: argparse.Namespace) -> int:
    stale_s = float(args.stale_s)
    if not math.isfinite(stale_s) or stale_s < 0.0:
        raise ValueError("--stale-s sonlu ve ≥ 0 sayı olmalı")
    now = time.time()
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        workers = store.list_workers(now=now, stale_s=stale_s)
    if args.json:
        payload: dict[str, Any] = {
            "workers": workers, "total": len(workers), "stale_s": stale_s, "now": now,
        }
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    if not workers:
        print("İşçi kaydı yok.")
        return 0
    print(f"İşçiler: {len(workers)} kayıt (bayatlık eşiği {stale_s:g} sn)")
    for worker in workers:
        alive = "canlı" if worker["alive"] else "bayat"
        pid = "-" if worker["pid"] is None else str(worker["pid"])
        print(
            f"  {worker['worker_id']} · {worker['status']} · {alive} · pid {pid} · "
            f"güncel iş {worker['current_job'] or '-'} · parça {worker['chunks_done']} · "
            f"iş {worker['jobs_done']}/{worker['jobs_failed']} · kalp "
            f"{_fmt_num(worker['heartbeat_age_s'], ' sn', 1)}"
        )
    return 0


def _cmd_jobs(args: argparse.Namespace) -> int:
    infra = None if args.infra_failure is None else bool(args.infra_failure)
    reused = None if args.reused is None else bool(args.reused)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        total = store.count_jobs(
            batch_id=args.batch_id, status=args.status, outcome=args.outcome, search=args.search,
            infra_failure=infra, reused=reused,
        )
        jobs = store.list_jobs(
            batch_id=args.batch_id, status=args.status, outcome=args.outcome, search=args.search,
            infra_failure=infra, reused=reused, limit=args.limit, offset=args.offset,
            order=args.order,
        )
    if args.json:
        payload: dict[str, Any] = {
            "jobs": jobs,
            "total": total,
            "count": len(jobs),
            "limit": args.limit,
            "offset": args.offset,
            "order": str(args.order).lower(),
            "filters": {
                "batch_id": args.batch_id,
                "status": args.status,
                "outcome": args.outcome,
                "search": args.search,
                "infra_failure": args.infra_failure,
                "reused": args.reused,
            },
        }
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    if not jobs:
        print(f"İş bulunamadı (0 / {total}).")
        return 0
    print(
        f"İşler: {len(jobs)} / {total} · limit {args.limit} · offset {args.offset} · "
        f"sıra {str(args.order).lower()}"
    )
    for job in jobs:
        parts = [f"#{job['id']}", str(job["batch_id"]), str(job["scenario_id"]), str(job["status"])]
        if job["outcome"]:
            parts.append(f"outcome {job['outcome']}")
        if job["reused"]:
            parts.append("reused")
        if job["infra_failure"]:
            parts.append("infra_failure")
        if job["max_g"] is not None:
            parts.append(f"max_g {float(job['max_g']):.2f}")
        if job["label"]:
            parts.append(str(job["label"]))
        print("  " + " · ".join(parts))
    return 0


def _cmd_job_cancel(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "job cancel")
    job_id = int(args.id)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        job = store.get_job(job_id)
        if job is None:
            raise ValueError(f"iş bulunamadı: #{job_id}")
        previous = str(job["status"])
        if dry_run:
            if previous == "pending":
                result = "canceled"
            elif previous == "running":
                result = "cancel_requested"
            else:
                raise ValueError(f"iş #{job_id} iptal edilemez (durum: {previous})")
        else:
            outcome = store.request_cancel(job_id)
            if outcome is None:
                raise ValueError(
                    f"iş #{job_id} iptal edilemez (bulunamadı ya da terminal durumda: {previous})"
                )
            result = outcome
            store.add_audit("cli", "job.cancel", target=f"iş #{job_id}", detail=outcome)
    if args.json:
        payload: dict[str, Any] = {
            "ok": True, "dry_run": dry_run, "job_id": job_id, "action": "cancel",
            "previous_status": previous, "result": result,
        }
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(f"İş #{job_id} (deneme): {previous} → {result} (uygulamak için --yes)")
    elif result == "canceled":
        print(f"İş #{job_id} iptal edildi (canceled)")
    else:
        print(f"İş #{job_id} için iptal isteği işaretlendi (cancel_requested)")
    return 0


def _cmd_job_retry(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "job retry")
    job_id = int(args.id)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        job = store.get_job(job_id)
        if job is None:
            raise ValueError(f"iş bulunamadı: #{job_id}")
        previous = str(job["status"])
        if previous not in ("failed", "canceled"):
            raise ValueError(
                f"iş #{job_id} yeniden denenemez (yalnız failed/canceled; durum: {previous})"
            )
        if not dry_run and not store.retry_job(job_id):
            raise ValueError(f"iş #{job_id} yeniden denenemedi (durum değişmiş olabilir)")
        if not dry_run:
            store.add_audit("cli", "job.retry", target=f"iş #{job_id}", detail="pending")
    if args.json:
        payload: dict[str, Any] = {
            "ok": True, "dry_run": dry_run, "job_id": job_id, "action": "retry",
            "previous_status": previous, "result": "pending",
        }
        if migration:
            payload["migration_note"] = migration
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(f"İş #{job_id} (deneme): {previous} → pending (uygulamak için --yes)")
    else:
        print(f"İş #{job_id} yeniden kuyruğa alındı (pending)")
    return 0


def _cmd_batch_cancel(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "batch cancel")
    batch_id = str(args.id)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        if store.get_batch(batch_id) is None:
            raise ValueError(f"parti bulunamadı: {batch_id}")
        if dry_run:
            pending = store.count_jobs(batch_id=batch_id, status="pending")
            payload: dict[str, Any] = {
                "ok": True, "dry_run": True, "batch_id": batch_id, "candidate_jobs": pending,
            }
        else:
            canceled = store.cancel_batch(batch_id)
            store.add_audit("cli", "batch.cancel", target=batch_id, detail=f"{canceled} iş")
            payload = {
                "ok": True, "dry_run": False, "batch_id": batch_id, "canceled": canceled,
            }
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(
            f"Parti {batch_id} (deneme): {payload['candidate_jobs']} bekleyen iş iptal edilecek "
            "(uygulamak için --yes)"
        )
    else:
        print(f"Parti {batch_id}: {payload['canceled']} bekleyen iş iptal edildi")
    return 0


def _cmd_batch_retry_failed(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "batch retry-failed")
    batch_id = str(args.id)
    status = str(args.status)
    wanted = ("failed", "canceled") if status == "both" else (status,)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        if store.get_batch(batch_id) is None:
            raise ValueError(f"parti bulunamadı: {batch_id}")
        if dry_run:
            candidates = sum(store.count_jobs(batch_id=batch_id, status=s) for s in wanted)
            payload: dict[str, Any] = {
                "ok": True, "dry_run": True, "batch_id": batch_id, "status": status,
                "candidate_jobs": candidates,
            }
        else:
            retried = store.retry_failed(batch_id=batch_id, status=status)
            store.add_audit(
                "cli", "batch.retry-failed", target=batch_id, detail=f"{retried} iş ({status})"
            )
            payload = {
                "ok": True, "dry_run": False, "batch_id": batch_id, "status": status,
                "retried": retried,
            }
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(
            f"Parti {batch_id} (deneme): {payload['candidate_jobs']} iş ({status}) yeniden "
            "kuyruğa alınacak (uygulamak için --yes)"
        )
    else:
        print(f"Parti {batch_id}: {payload['retried']} iş ({status}) yeniden kuyruğa alındı")
    return 0


def _cmd_batch_delete(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "batch delete")
    batch_id = str(args.id)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        if store.get_batch(batch_id) is None:
            raise ValueError(f"parti bulunamadı: {batch_id}")
        total = store.count_jobs(batch_id=batch_id)
        running = store.count_jobs(batch_id=batch_id, status="running")
        if running:
            raise ValueError(
                f"partide {running} çalışan iş var; önce iptal edin ya da bitmesini bekleyin"
            )
        if dry_run:
            payload: dict[str, Any] = {
                "ok": True, "dry_run": True, "batch_id": batch_id, "jobs": total,
                "candidate_jobs": total,
            }
        else:
            try:
                deleted = store.delete_batch(batch_id)
            except KeyError as exc:
                raise ValueError(f"parti bulunamadı: {batch_id}") from exc
            store.add_audit("cli", "batch.delete", target=batch_id, detail=f"{deleted} iş")
            payload = {
                "ok": True, "dry_run": False, "batch_id": batch_id, "deleted": deleted,
                "jobs": deleted,
            }
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(
            f"Parti {batch_id} (deneme): {payload['candidate_jobs']} iş silinecek "
            "(uygulamak için --yes)"
        )
    else:
        print(f"Parti {batch_id} silindi: {payload['deleted']} iş")
    return 0


def _cmd_batch_notes(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "batch notes")
    batch_id = str(args.id)
    notes = str(args.notes)
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        batch = store.get_batch(batch_id)
        if batch is None:
            raise ValueError(f"parti bulunamadı: {batch_id}")
        previous = str(batch.get("notes") or "")
        if not dry_run:
            if not store.set_batch_notes(batch_id, notes):
                raise ValueError(f"parti bulunamadı: {batch_id}")
            store.add_audit("cli", "batch.notes", target=batch_id, detail=notes[:200])
        payload: dict[str, Any] = {
            "ok": True, "dry_run": dry_run, "batch_id": batch_id, "previous_notes": previous,
            "notes": notes,
        }
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    if dry_run:
        print(f"Parti {batch_id} (deneme): not {previous!r} → {notes!r} (uygulamak için --yes)")
    else:
        print(f"Parti {batch_id} notu güncellendi: {notes!r}")
    return 0


def _export_audit(entries: list[dict[str, Any]], path_str: str) -> tuple[str, int]:
    """Denetim kayıtlarını ``.csv`` ya da ``.json`` dosyasına yazar (uzantıya göre)."""
    target = Path(path_str)
    suffix = target.suffix.lower()
    if suffix not in (".csv", ".json"):
        raise ValueError(f"--export dosyası .csv ya da .json olmalı: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".json":
        target.write_text(
            json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    else:
        fields = ["id", "at", "actor", "action", "target", "detail"]
        with target.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(fields)
            for row in entries:
                writer.writerow([row[field] for field in fields])
    return str(target), len(entries)


def _cmd_audit(args: argparse.Namespace) -> int:
    days = args.older_than_days
    if days is not None:
        if args.export:
            raise ValueError("--export ile --older-than-days birlikte kullanılamaz")
        if not args.yes:
            raise ValueError(
                "audit budaması için --older-than-days ile birlikte --yes zorunlu (dry-run yok)"
            )
        days_f = _validate_older_than_days(days)
        now = time.time()
        cutoff = now - days_f * 86400.0
        with QueueStore(args.queue) as store:
            migration = _migration_line(store)
            candidates = int(
                store._conn.execute(
                    "SELECT COUNT(*) FROM audit WHERE at < ?", (cutoff,)
                ).fetchone()[0]
            )
            if not args.json:
                # Önce aday sayısı basılır, sonra budama uygulanır.
                _print_migration(migration)
                print(
                    f"Denetim budama: {candidates} aday kayıt ({days_f:g} günden eski) — "
                    "budanıyor…"
                )
            pruned = store.prune_audit(days_f, now=now)
            store.add_audit(
                "cli", "audit.prune", target="-", detail=f"{pruned} kayıt ({days_f:g} gün)"
            )
        payload: dict[str, Any] = {
            "ok": True, "pruned": pruned, "candidates": candidates, "older_than_days": days_f,
        }
        if migration:
            payload["migration_note"] = migration
        if args.json:
            _print_json(payload)
            return 0
        print(f"Denetim budama: {pruned} kayıt silindi")
        return 0
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        entries = store.list_audit(limit=args.limit, action=args.action, actor=args.actor)
    payload = {
        "entries": entries,
        "count": len(entries),
        "limit": args.limit,
        "action": args.action,
        "actor": args.actor,
    }
    if args.export:
        export_path, exported = _export_audit(entries, str(args.export))
        payload["export"] = export_path
        payload["exported"] = exported
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    if args.export:
        print(
            f"Denetim kaydı dışa aktarıldı: {payload['exported']} kayıt → {payload['export']}"
        )
    elif entries:
        print(f"Denetim kayıtları: {len(entries)} kayıt (limit {args.limit})")
    if not entries:
        print("Denetim kaydı yok.")
        return 0
    for row in entries:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(row["at"]))
        line = f"  #{row['id']} · {when} UTC · {row['actor']} · {row['action']}"
        if row["target"]:
            line += f" · hedef {row['target']}"
        if row["detail"]:
            line += f" · {row['detail']}"
        print(line)
    return 0


def _cmd_backup(args: argparse.Namespace) -> int:
    result = backup_queue(args.queue, args.out)
    if args.json:
        _print_json(result)
        return 0
    line = f"Yedek alındı: {result['out']} · {result['size_bytes']} bayt"
    if result["checkpointed"]:
        line += " · WAL checkpoint"
    print(line)
    return 0


def _fmt_mb(num_bytes: int) -> str:
    """Baytı MB metnine çevirir."""
    return f"{num_bytes / (1024.0 * 1024.0):.3f} MB"


def _cmd_vacuum(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "vacuum")
    result = vacuum_queue(args.queue, dry_run=dry_run)
    if args.json:
        _print_json(result)
        return 0
    if dry_run:
        print(
            f"VACUUM (deneme): {result['path']} · şu an {_fmt_mb(result['before_bytes'])} "
            "(uygulamak için --yes)"
        )
        return 0
    print(
        f"VACUUM: {result['path']} · önce {_fmt_mb(result['before_bytes'])} → sonra "
        f"{_fmt_mb(result['after_bytes'])} · kazanç {_fmt_mb(result['freed_bytes'])}"
    )
    return 0


def _parse_options_json(text: str | None) -> dict[str, Any]:
    """``--options`` JSON metnini sözlüğe çevirir (boş → ``{}``)."""
    if text is None:
        return {}
    try:
        loaded = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"--options geçerli JSON değil: {exc}") from exc
    if not isinstance(loaded, dict):
        raise TypeError("--options bir JSON nesnesi (sözlük) olmalı")
    return loaded


def _cmd_set_default_def(args: argparse.Namespace) -> int:
    dry_run = _mut_mode(args, "set-default-def")
    autopilot = _load_json_object(args.autopilot_def, "autopilot-def")
    options_override = _parse_options_json(args.options)
    aircraft_file = (
        _load_json_object(args.aircraft_def, "aircraft-def")
        if args.aircraft_def is not None
        else None
    )
    with QueueStore(args.queue) as store:
        migration = _migration_line(store)
        base = store.get_default_def()
        if aircraft_file is not None:
            aircraft = aircraft_file
        elif base is not None:
            aircraft = base["aircraft_def"]
        else:
            aircraft = {"aircraft_id": "f16"}
        options: dict[str, Any] = dict(base["options"]) if base is not None else dict(DEFAULT_OPTIONS)
        options.update(options_override)
        bundle = normalize_def_bundle(
            {"aircraft_def": aircraft, "autopilot_def": autopilot, "options": options}
        )
        digest = def_bundle_hash(bundle)
        if not dry_run:
            store.set_default_def(bundle)
            store.add_audit(
                "cli", "default_def.set", target="default_def", detail=f"def_hash={digest}"
            )
    payload: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "saved": not dry_run,
        "def_hash": digest,
        "options": bundle["options"],
        "aircraft_id": bundle["aircraft_def"].get("aircraft_id"),
        "autopilot_name": bundle["autopilot_def"].get("name"),
        "path": str(args.queue),
    }
    if migration:
        payload["migration_note"] = migration
    if args.json:
        _print_json(payload)
        return 0
    _print_migration(migration)
    summary = (
        f"def_hash {digest[:16]}… · uçak {payload['aircraft_id']} · "
        f"cruise_speedup {bundle['options']['cruise_speedup']:g} · "
        f"use_twin_commands {bundle['options']['use_twin_commands']}"
    )
    if dry_run:
        print(f"Varsayılan tanım paketi (deneme): {summary} (kaydetmek için --yes)")
    else:
        print(f"Varsayılan tanım paketi kaydedildi: {summary}")
    return 0


def _cmd_job(args: argparse.Namespace) -> int:
    if args.job_command == "cancel":
        return _cmd_job_cancel(args)
    if args.job_command == "retry":
        return _cmd_job_retry(args)
    raise ValueError(f"bilinmeyen iş eylemi: {args.job_command!r}")


def _cmd_batch(args: argparse.Namespace) -> int:
    if args.batch_command == "cancel":
        return _cmd_batch_cancel(args)
    if args.batch_command == "retry-failed":
        return _cmd_batch_retry_failed(args)
    if args.batch_command == "delete":
        return _cmd_batch_delete(args)
    if args.batch_command == "notes":
        return _cmd_batch_notes(args)
    raise ValueError(f"bilinmeyen parti eylemi: {args.batch_command!r}")


_HANDLERS: dict[str, Any] = {
    "stats": _cmd_stats,
    "doctor": _cmd_doctor,
    "enqueue-csv": _cmd_enqueue_csv,
    "enqueue-generate": _cmd_enqueue_generate,
    "purge": _cmd_purge,
    "prune-telemetry": _cmd_prune_telemetry,
    "workers": _cmd_workers,
    "jobs": _cmd_jobs,
    "job": _cmd_job,
    "batch": _cmd_batch,
    "audit": _cmd_audit,
    "backup": _cmd_backup,
    "vacuum": _cmd_vacuum,
    "set-default-def": _cmd_set_default_def,
}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI giriş noktası; 0 başarı, 2 kullanım/veri hatası döndürür (``Hata:`` stderr'e)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        # argparse kullanım hatalarında SystemExit(2), --help/--version'da SystemExit(0) atar.
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        handler = _HANDLERS.get(args.command)
        if handler is None:
            parser.print_usage()
            return 2
        return int(handler(args))
    except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
