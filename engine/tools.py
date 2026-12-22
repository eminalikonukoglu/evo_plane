"""W6.1 — Kuyruk araçları (``engine.tools``): panel/sunucu açmadan CLI + saf fonksiyonlar.

Tek kuyruğu (``engine.store.QueueStore``) yönetmek için iki katman sunar:

* **Saf fonksiyonlar** (testler doğrudan çağırır; ``now`` enjekte edilebilir):
  ``enqueue_csv``, ``enqueue_generated``, ``resolve_def_bundle``, ``purge_batches``,
  ``prune_telemetry``.
* **CLI** (``python -m engine.tools <alt komut> ...``): ``main(argv) -> int``.

CLI kullanımı::

    python -m engine.tools stats --queue Q [--json]
    python -m engine.tools enqueue-csv --queue Q --csv FILE --label L [--notes N]
        [--enqueue|--no-enqueue] [--reuse|--no-reuse] [--priority 0] [--max-attempts 2]
        [--seed 42] [--autopilot-def FILE] [--aircraft-def FILE]
        [--use-twin-commands|--no-twin-commands] [--cruise-speedup 1.0] [--max-errors-shown 20]
    python -m engine.tools enqueue-generate --queue Q --label L [--preset full|small]
        [--speeds ...] [--directions ...] [--mass-fractions ...] [--cg-offsets ...]
        [--failures ...] [--severities ...] [--phases ...] [--mode factorial|weighted]
        [--count N] [--seed 42] [--weights-file JSON] [--enqueue|--no-enqueue]
        [--reuse|--no-reuse] [--priority 0] [--max-attempts 2] [--notes N]
        [--autopilot-def FILE] [--aircraft-def FILE]
        [--use-twin-commands|--no-twin-commands] [--cruise-speedup 1.0]
    python -m engine.tools purge --queue Q [--older-than-days 0] [--statuses done,failed,canceled]
        [--runs-root DIR] [--dry-run | --yes]
    python -m engine.tools prune-telemetry --runs-root DIR [--older-than-days 7]
        [--dry-run | --yes]

Alt komutlar:

``stats``
    Kuyruk özeti (durum/outcome sayaçları, hız, canlı işçi). ``--json`` saf JSON
    basar (makine okur); aksi halde Türkçe özet satırları. Kuyruk dosyası yoksa
    ``QueueStore`` oluşturur (şema kurulur) — bu normaldir.
``enqueue-csv``
    CSV dosyasını ``scenarios.batch.parse_csv`` ile doğrular; geçerli satırlar
    parti olarak kuyruğa eklenir, hatalı satırlar raporlanır (parti düşmez).
    ``--max-errors-shown`` yalnız gösterimi sınırlar (fonksiyon ilk 200 hatayı döndürür).
``enqueue-generate``
    Eksenlerden (``--preset`` + tek tek eksen bayrakları) tam çarpım ya da
    ağırlıklı örneklem üretip parti olarak kuyruğa ekler.
``purge``
    Eski ve tamamen terminal (varsayılan: done/failed/canceled) partileri temizler.
    ``--dry-run`` ya da ``--yes`` ikisinden biri zorunludur (ikisi birlikte olamaz).
    ``--runs-root`` verilirse aday partilerin ``runs_root/<safe_name(batch_id)>``
    koşum dizinleri de (yalnız kök altındaysa) silinir.
``prune-telemetry``
    ``runs_root/<parti>/telemetry/`` altındaki eski telemetri dosyalarını
    (``.csv`` / ``.csv.gz``) ``--older-than-days`` eşiğine göre temizler.
    ``--dry-run`` ya da ``--yes`` ikisinden biri zorunludur (ikisi birlikte
    olamaz); ``--queue`` gerektirmez. Özet satırı Türkçe: aday sayısı, MB ve
    ``dry-run`` / ``silindi``.

Çıkış kodları: ``0`` başarı; ``2`` kullanım/veri hatası (``ValueError``, eksik dosya,
bozuk JSON, geçersiz eksen vb. → ``Hata: ...`` satırı basılır).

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

Sahiplik: W6.1 — yalnız ``engine/tools.py`` ve ``tests/test_engine_tools.py``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from engine.store import (
    DEFAULT_OPTIONS,
    DEFAULT_QUEUE_PATH,
    JOB_STATUSES,
    QueueStore,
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

    Args:
        store: Açık kuyruk deposu.
        autopilot_def_path: Autopilot tanımı JSON dosyası (``autopilot_def``).
        aircraft_def_path: Uçak tanımı JSON dosyası (``aircraft_def``).
        use_twin_commands, cruise_speedup: Verilirse taban ``options`` üzerine yazılır.

    Returns:
        ``normalize_def_bundle`` ile doğrulanmış tanım paketi.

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
    ile kuyruğun varsayılan paketi kullanılır. ``enqueue=False`` ise parti
    eklenir ama bekleyen işleri hemen iptal edilir (``cancel_batch``).

    CSV'de boş bırakılan ``seed`` kolonları ``default_seed`` ile dolar;
    ``default_seed`` varsayılan (42) bırakılmışsa ``seed`` kullanılır.

    Returns:
        ``{"batch_id", "count", "pending", "reused", "total_rows", "invalid",
        "errors"}`` — ``pending`` kuyruğa alınmayan partide 0'dır; ``errors``
        ilk ``max_errors`` (varsayılan 200) hatalı satır kaydıdır.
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
        batch_meta={"total_rows": int(parsed.total_rows), "import_errors": len(parsed.errors)},
        now=now,
    )
    batch_id = str(created["batch_id"])
    pending = int(created["pending"])
    if not enqueue:
        canceled = int(store.cancel_batch(batch_id, now=now))
        pending = max(0, pending - canceled)
    return {
        "batch_id": batch_id,
        "count": int(created["count"]),
        "pending": pending,
        "reused": int(created["reused"]),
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

    Returns:
        ``{"batch_id", "count", "pending", "reused", "estimate"}`` — ``estimate``
        ``count_combinations`` çıktısıdır (``mode``, ``total``, ``breakdown``).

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
        batch_meta={"row_count": len(rows), "preset": preset, "estimate_total": estimate["total"]},
        now=now,
    )
    batch_id = str(created["batch_id"])
    pending = int(created["pending"])
    if not enqueue:
        canceled = int(store.cancel_batch(batch_id, now=now))
        pending = max(0, pending - canceled)
    return {
        "batch_id": batch_id,
        "count": int(created["count"]),
        "pending": pending,
        "reused": int(created["reused"]),
        "estimate": estimate,
    }


# --------------------------------------------------------------- temizlik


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
    (yoksa sessizce atlanır).

    Returns:
        ``{"candidates": [...], "deleted": [batch_id...], "removed_dirs": [...],
        "dry_run": bool}`` — her adayda ``batch_id, label, created_at, age_days,
        total, counts`` ve düz durum sayaçları (``pending``, ``running``, ``done``,
        ``failed``, ``canceled``) bulunur.

    Raises:
        ValueError: ``older_than_days`` negatifse ya da ``statuses`` geçersizse.
    """
    days = float(older_than_days)
    if days < 0.0:
        raise ValueError("older_than_days negatif olamaz")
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
            shutil.rmtree(target)
            removed_dirs.append(str(target))
    return {
        "candidates": candidates,
        "deleted": deleted,
        "removed_dirs": removed_dirs,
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
    yalnız düzenli dosyalardan adı ``.csv`` ya da ``.csv.gz`` ile bitenler
    dikkate alınır. ``mtime <= now − older_than_days * 86400`` olanlar adaydır.
    ``summary.json`` gibi diğer dosyalara ve yeni telemetriye dokunulmaz.

    Yol güvenliği: yalnız ``runs_root.resolve()`` altındaki, çözümlenmiş
    yolu ``.../telemetry/<dosya>`` biçiminde kalan dosyalar işlenir
    (sembolik bağlantılarla kök dışına çıkılamaz).

    Args:
        runs_root: Koşum çıktı kökü (var olan bir dizin olmalı).
        older_than_days: Bu günden eski (mtime) dosyalar aday olur.
        dry_run: ``True`` (varsayılan) yalnız adayları raporlar, silmez.
        now: Referans zaman (saniye; ``None`` → ``time.time()``).

    Returns:
        ``{"candidates": [str...], "deleted": [str...], "freed_bytes": int,
        "dry_run": bool, "runs_root": str}`` — ``freed_bytes`` adayların
        toplam boyutudur (dry-run'da da raporlanır).

    Raises:
        ValueError: ``runs_root`` yok/dizin değilse ya da ``older_than_days``
            negatifse.
    """
    days = float(older_than_days)
    if days < 0.0:
        raise ValueError("older_than_days negatif olamaz")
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
        if not name.endswith((".csv", ".csv.gz")):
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


def _add_queue_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--queue",
        default=DEFAULT_QUEUE_PATH,
        help=f"kuyruk SQLite dosyası (varsayılan {DEFAULT_QUEUE_PATH})",
    )


def _add_enqueue_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--notes", default="", help="parti notu")
    parser.add_argument(
        "--enqueue",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="partiyi kuyruğa al (--no-enqueue: ekle ama bekleyenleri iptal et)",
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
        help="options.cruise_speedup değerini geçersiz kıl (pozitif sayı)",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m engine.tools",
        description=(
            "W6 kuyruk araçları: istatistik, CSV/üretilmiş parti ekleme ve eski parti temizliği."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="KOMUT")

    p_stats = sub.add_parser("stats", help="kuyruk özetini bas")
    _add_queue_arg(p_stats)
    p_stats.add_argument("--json", action="store_true", help="saf JSON çıktısı (makine okur)")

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

    p_purge = sub.add_parser("purge", help="eski ve terminal partileri temizle")
    _add_queue_arg(p_purge)
    p_purge.add_argument(
        "--older-than-days",
        type=float,
        default=0.0,
        help="bu günden eski partiler aday olur (varsayılan 0)",
    )
    p_purge.add_argument(
        "--statuses",
        default="done,failed,canceled",
        help="tüm işleri bu durumlardan olan partiler aday olur (varsayılan done,failed,canceled)",
    )
    p_purge.add_argument(
        "--runs-root",
        default=None,
        metavar="DIR",
        help="koşum çıktı kökü (parti dizinleri de silinir)",
    )
    p_purge.add_argument(
        "--dry-run", action="store_true", help="yalnız adayları göster, hiçbir şey silme"
    )
    p_purge.add_argument("--yes", action="store_true", help="adayları gerçekten sil")

    p_prune = sub.add_parser(
        "prune-telemetry", help="eski telemetri CSV dosyalarını temizle (kuyruk gerekmez)"
    )
    p_prune.add_argument(
        "--runs-root", required=True, metavar="DIR", help="koşum çıktı kökü (parti dizinleri burada)"
    )
    p_prune.add_argument(
        "--older-than-days",
        type=float,
        default=7.0,
        help="bu günden eski telemetri dosyaları aday olur (varsayılan 7)",
    )
    p_prune.add_argument(
        "--dry-run", action="store_true", help="yalnız adayları göster, hiçbir şey silme"
    )
    p_prune.add_argument("--yes", action="store_true", help="adayları gerçekten sil")
    return parser


def _cmd_stats(args: argparse.Namespace) -> int:
    with QueueStore(args.queue) as store:
        stats = store.stats()
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    counts = stats["counts"]
    outcomes = stats["outcomes"]
    print(f"Kuyruk: {stats['path']} · şema {stats['schema_version']}")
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
    return 0


def _cmd_enqueue_csv(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.is_file():
        raise ValueError(f"CSV dosyası bulunamadı: {csv_path}")
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    with QueueStore(args.queue) as store:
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
    line = (
        f"Parti {result['batch_id']} oluşturuldu: {args.label} · {result['count']} geçerli satır "
        f"({result['pending']} bekleyen, {result['reused']} yeniden kullanılan) · "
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
    estimate = result["estimate"]
    line = (
        f"Parti {result['batch_id']} oluşturuldu: {args.label} · mod={estimate['mode']} · "
        f"{result['count']} satır (tahmin {estimate['total']}) · {result['pending']} bekleyen · "
        f"{result['reused']} yeniden kullanılan"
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
    if args.dry_run and args.yes:
        print("Hata: --dry-run ve --yes birlikte kullanılamaz")
        return 2
    if not args.dry_run and not args.yes:
        print("Hata: purge için --dry-run (deneme) ya da --yes (uygula) belirtilmeli")
        return 2
    dry_run = bool(args.dry_run)
    with QueueStore(args.queue) as store:
        result = purge_batches(
            store,
            older_than_days=float(args.older_than_days),
            statuses=args.statuses,
            runs_root=args.runs_root,
            dry_run=dry_run,
        )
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
    print(
        f"Temizlik: {len(candidates)} aday parti · {len(result['deleted'])} parti silindi · "
        f"{len(result['removed_dirs'])} koşum dizini kaldırıldı"
    )
    for batch_id in result["deleted"]:
        print(f"  silindi: {batch_id}")
    for directory in result["removed_dirs"]:
        print(f"  dizin silindi: {directory}")
    return 0


def _cmd_prune_telemetry(args: argparse.Namespace) -> int:
    if args.dry_run and args.yes:
        print("Hata: --dry-run ve --yes birlikte kullanılamaz")
        return 2
    if not args.dry_run and not args.yes:
        print(
            "Hata: prune-telemetry için --dry-run (deneme) ya da --yes (uygula) belirtilmeli"
        )
        return 2
    dry_run = bool(args.dry_run)
    result = prune_telemetry(
        args.runs_root,
        older_than_days=float(args.older_than_days),
        dry_run=dry_run,
    )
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


def main(argv: Sequence[str] | None = None) -> int:
    """CLI giriş noktası; 0 başarı, 2 kullanım/veri hatası döndürür."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        # argparse kullanım hatalarında SystemExit(2), --help'te SystemExit(0) atar.
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        if args.command == "stats":
            return _cmd_stats(args)
        if args.command == "enqueue-csv":
            return _cmd_enqueue_csv(args)
        if args.command == "enqueue-generate":
            return _cmd_enqueue_generate(args)
        if args.command == "purge":
            return _cmd_purge(args)
        if args.command == "prune-telemetry":
            return _cmd_prune_telemetry(args)
    except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
        print(f"Hata: {exc}")
        return 2
    parser.print_usage()
    return 2


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
