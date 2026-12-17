"""A1 — Çok-nesilli otomatik koşu sürücüsü (plan.md §8, §11 Faz 3).

Gece koşusunun kalbi: ``run_generations``, Gen 0 taban çizgisinden başlayan
nesil zincirini TEK çağrıda koşar::

    gen_000 (run_generation) → döngü: evolve_generation(son sağlam paket) →
    build_ledger → plateau_check → plateau ise ERKEN DUR

Durma kuralları:

* **Plateau** (plan.md §2 karar 17) — son ``PLATEAU_WINDOW`` (3) geçerli
  neslin tam başarı oranı net iyileşmesi ``PLATEAU_THRESHOLD_PCT`` (%0.05 pp)
  eşiğinin altında/eşitte olduğunda döngü ERKEN DURAR. Karar
  ``snapshots.ledger.plateau_check``'ten gelir; pencereyi dolduracak kadar
  geçerli nesil yoksa karar ``insufficient``'tir ve koşum SÜRER (varsayım
  yok — yetersiz veri plateau sayılmaz).
* **Süre bütçesi** — ``max_minutes`` aşıldığında YENİ nesil başlatılmaz
  (yumuşak bütçe: denetim nesil sınırlarında yapılır, koşum ortasındaki
  nesil kesilmez).
* **Hata toleransı** — bir nesil patlarsa kalan nesiller DURMAZ: hata
  rapora yazılır ve sonraki tur ``prev = son sağlam paket`` ile sürer.
  Yalnız taban nesil (gen_000) patlarsa zincir kurulamaz; koşum durur ve
  ``stopped_reason="base_generation_failed"`` raporlanır.

Tohum politikası: her nesil kendi senaryo havuzu tohumuyla koşar
(``seed = base_seed + generation``); ardışık nesillerin havuzları farklı
olduğundan nesiller arası oran kıyası göstergeseldir — ``evolve_generation``
dürüstlük notuyla aynı ilke.

Sürücü yalnızca orkestra şefidir: A2/A4/A5/A7/A8 kodları değiştirilmez,
yalnızca import edilir (plan.md §14.2 tek yazar kuralı). Olay günlüğü
``<out_root>/gen_events.jsonl``: sürücü katmanı ``gen_started`` /
``gen_completed`` / ``gen_failed`` / ``multigen_complete`` satırları ekler;
koşum katmanının kendi olayları (``gen0_run_complete``, ``gen_evolved``,
``gen_evolve_failed`` ...) aynen sürer.

Kod sahipliği: A1 (plan.md §14.2) — ``orchestrator/`` dışına KOD yazılmaz.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from orchestrator.run0 import evolve_generation, run_generation
from orchestrator.state import EVENTS_FILENAME, append_event
from snapshots.ledger import (
    GenerationRow,
    PlateauVerdict,
    build_ledger,
    plateau_check,
)

__all__ = [
    "DEFAULT_BASE_SEED",
    "DEFAULT_COUNT",
    "DEFAULT_MAX_MINUTES",
    "DEFAULT_N_GENERATIONS",
    "GEN_COMPLETED_EVENT",
    "GEN_FAILED_EVENT",
    "GEN_STARTED_EVENT",
    "MULTIGEN_COMPLETE_EVENT",
    "STOP_BASE_FAILED",
    "STOP_COMPLETED",
    "STOP_PLATEAU",
    "STOP_TIME_BUDGET",
    "run_generations",
]

DEFAULT_N_GENERATIONS = 2
#: ``run_generations`` varsayılan nesil sayısı (doğrulama koşumu ölçeği).

DEFAULT_COUNT = 3
#: Nesil başına senaryo (uçuş) sayısı varsayılanı (run-gen0 ile aynı ölçek).

DEFAULT_BASE_SEED = 43
#: Gen 0 senaryo havuzu tohumu varsayılanı; nesil g tohumu ``base_seed + g``.

DEFAULT_MAX_MINUTES = 30.0
#: Varsayılan toplam duvar süresi bütçesi (dakika; yumuşak sınır).

GEN_STARTED_EVENT = "gen_started"
#: Sürücünün nesil başlangıç olayı (nesil, tohum, kaynak paket, havuz).

GEN_COMPLETED_EVENT = "gen_completed"
#: Sürücünün nesil başarı olayı (oranlar, max_g, süre, plateau durumu).

GEN_FAILED_EVENT = "gen_failed"
#: Sürücünün nesil hata olayı (koşum katmanının kendi olayına EK olarak).

MULTIGEN_COMPLETE_EVENT = "multigen_complete"
#: Sürücünün kapanış olayı: plan/sonuç sayıları + durma nedeni + plateau.

STOP_COMPLETED = "completed"
#: Durma nedeni: planlanan tüm nesiller koşuldu.

STOP_PLATEAU = "plateau"
#: Durma nedeni: plateau kararı → erken duruş (plan.md §2 karar 17).

STOP_TIME_BUDGET = "time_budget"
#: Durma nedeni: toplam süre bütçesi doldu → kibar duruş.

STOP_BASE_FAILED = "base_generation_failed"
#: Durma nedeni: gen_000 patladı; zincir kurulamadı (evrim kaynağı yok).

_STATUS_OK = "ok"
#: Zincir kaydı durumu: nesil sağlam tamamlandı.

_STATUS_ERROR = "error"
#: Zincir kaydı durumu: nesil hata verdi (raporda hata listesine de düşer).


def _started_payload(
    generation: int, seed: int, source: Path | None, count: int
) -> dict[str, str]:
    """``gen_started`` olay yükünü kurar (değerler metin; JSONL güvenliği)."""
    return {
        "generation": f"{generation:03d}",
        "seed": str(seed),
        "count": str(count),
        "source": str(source) if source is not None else "-",
    }


def _completed_payload(summary: dict[str, Any], plateau_status: str) -> dict[str, str]:
    """``gen_completed`` olay yükünü kurar; evrim turunda aksiyon özeti ekler."""
    payload = {
        "generation": f"{int(summary['generation']):03d}",
        "success_rate": f"{float(summary['success_rate']):.4f}",
        "max_g_p99": f"{float(summary['max_g_p99']):.3f}",
        "wall_s": f"{float(summary['wall_s']):.2f}",
        "snapshot": str(summary["snapshot_dir"]),
        "plateau": plateau_status,
    }
    if summary.get("mode") == "evolve":
        payload["actions"] = (
            f"{int(summary['actions_applied'])} uygulandı / "
            f"{int(summary['actions_skipped'])} atlandı"
        )
    return payload


def _failed_payload(generation: int, exc: Exception) -> dict[str, str]:
    """``gen_failed`` olay yükünü kurar (hata türü + Türkçe mesaj)."""
    return {
        "generation": f"{generation:03d}",
        "error_type": type(exc).__name__,
        "error": str(exc),
    }


def _ok_record(summary: dict[str, Any], plateau_status: str) -> dict[str, Any]:
    """Başarılı neslin zincir kaydını üretir (success_rate/max_g zinciri)."""
    record: dict[str, Any] = {
        "generation": int(summary["generation"]),
        "status": _STATUS_OK,
        "mode": str(summary.get("mode", "base")),
        "seed": int(summary["seed"]),
        "count": int(summary["count"]),
        "success_rate": float(summary["success_rate"]),
        "partial_success_rate": float(summary["partial_success_rate"]),
        "crash_rate": float(summary["crash_rate"]),
        "max_g_p99": float(summary["max_g_p99"]),
        "max_g_peak": float(summary["max_g_peak"]),
        "wall_s": float(summary["wall_s"]),
        "run_dir": str(summary["run_dir"]),
        "snapshot_dir": str(summary["snapshot_dir"]),
        "plateau_status": plateau_status,
    }
    if record["mode"] == "evolve":
        record.update(
            {
                "source_generation": int(summary["source_generation"]),
                "actions_total": int(summary["actions_total"]),
                "actions_applied": int(summary["actions_applied"]),
                "actions_skipped": int(summary["actions_skipped"]),
            }
        )
    return record


def _error_record(generation: int, seed: int, wall_s: float, exc: Exception) -> dict[str, Any]:
    """Hata veren neslin zincir kaydını üretir (sessiz kayıp yok)."""
    return {
        "generation": int(generation),
        "status": _STATUS_ERROR,
        "seed": int(seed),
        "error_type": type(exc).__name__,
        "error": str(exc),
        "wall_s": float(wall_s),
    }


def _error_brief(generation: int, exc: Exception) -> dict[str, Any]:
    """Raporun ``errors`` listesi için kısa hata kaydı üretir."""
    return {
        "generation": int(generation),
        "error_type": type(exc).__name__,
        "error": str(exc),
    }


def _merge_ledger(roots: list[Path]) -> list[GenerationRow]:
    """Bu koşumun ürettiği run köklerinin defter satırlarını birleştirir.

    Yalnızca bu sürücünün başarılı tamamladığı nesillerin kökleri taranır:
    plateau kararı BU koşumun zinciri üzerinde verilir; eski turlardan kalan
    paketler karara karışmaz (defterin dürüst aynası zincir başına kurulur).

    Args:
        roots: Başarılı nesillerin run kökleri (``artifacts/genN_run``).

    Returns:
        Nesil numarasına göre artan sıralı birleşik ``GenerationRow`` listesi.
    """
    rows: list[GenerationRow] = []
    for root in roots:
        rows.extend(build_ledger(root))
    return sorted(rows, key=lambda row: row.generation)


def _verdict_to_dict(verdict: PlateauVerdict) -> dict[str, Any]:
    """``PlateauVerdict`` kararı rapor-dostu sözlüğe çevirir."""
    return {
        "status": verdict.status,
        "detected": verdict.detected,
        "improvement_pct": verdict.improvement_pct,
        "window_generations": verdict.window_generations,
        "threshold_pct": verdict.threshold_pct,
        "evaluated": list(verdict.evaluated),
        "note": verdict.note,
    }


def run_generations(
    n_generations: int = DEFAULT_N_GENERATIONS,
    count: int = DEFAULT_COUNT,
    base_seed: int = DEFAULT_BASE_SEED,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    out_root: Path | None = None,
) -> dict[str, Any]:
    """Çok-nesilli otomatik koşu zincirini yürütür ve sürücü raporunu döndürür.

    Akış (plan.md §8 gece koşusu): gen_000 ``run_generation`` ile koşulur;
    ardından her turda ``evolve_generation(son sağlam paket)`` yeni nesli
    üretir, üretilen köklerden ``build_ledger`` ile defter kurulur ve
    ``plateau_check`` karar verir: plateau ise döngü ERKEN DURAR, süre
    bütçesi aşılmışsa YENİ nesil başlatılmaz, bir nesil patlarsa zincir son
    sağlam paketten SÜRER. Evrim turları twin real moddadır
    (``evolve_generation`` varsayılanı; kazanç aksiyonları uçuşu değiştirir).

    Args:
        n_generations: Toplam nesil sayısı (gen_000 dahil); en az 1.
        count: Nesil başına senaryo (uçuş) sayısı; en az 1.
        base_seed: Gen 0 tohumu; nesil g tohumu ``base_seed + g``.
        max_minutes: Toplam duvar süresi bütçesi (dakika); yumuşak sınır —
            denetim nesil sınırlarında yapılır, koşan nesil kesilmez.
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Nesiller
            ``<out_root>/artifacts/genN_run/`` altına, olay günlüğü
            ``<out_root>/gen_events.jsonl`` yoluna yazılır.

    Returns:
        Sürücü raporu: ``n_planned`` / ``count`` / ``base_seed`` /
        ``max_minutes``, nesil başına ``generations`` zinciri (``success_rate``,
        ``max_g_p99``, ``max_g_peak``, ``wall_s``, plateau durumu; evrim
        turlarında aksiyon sayıları), ``errors`` hata listesi, ``completed``
        / ``failed`` sayıları, son ``plateau`` kararı, ``stopped_reason``
        (``completed`` | ``plateau`` | ``time_budget`` |
        ``base_generation_failed``), toplam ``wall_s`` ve ``events_path``.
        Taban nesil dışında bir hata koşumu durdurmaz; rapor dürüst kalır.

    Raises:
        ValueError: ``n_generations`` / ``count`` 1'den küçükse veya
            ``max_minutes`` pozitif değilse.
    """
    if n_generations < 1:
        raise ValueError(f"n_generations en az 1 olmalı (mevcut: {n_generations})")
    if count < 1:
        raise ValueError(f"count en az 1 olmalı (mevcut: {count})")
    if max_minutes <= 0:
        raise ValueError(f"max_minutes pozitif olmalı (mevcut: {max_minutes})")

    root = Path.cwd() if out_root is None else Path(out_root)
    events_path = root / EVENTS_FILENAME
    t0 = time.perf_counter()

    generations: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    produced_roots: list[Path] = []
    verdict = plateau_check([])  # nötr başlangıç: yetersiz veri, karar yok
    stopped_reason = STOP_COMPLETED

    # ---- gen_000: zincirin tabanı (evrim turlarının kanıt kaynağı) --------
    gen_t0 = time.perf_counter()
    append_event(
        events_path,
        GEN_STARTED_EVENT,
        _started_payload(0, base_seed, None, count),
    )
    base_ok = False
    base: dict[str, Any] = {}
    try:
        base = run_generation(count=count, seed=base_seed, out_root=root, generation=0)
        base_ok = True
    except Exception as exc:  # noqa: BLE001 — hata rapora yazılır; olay katmanı yazdı
        generations.append(
            _error_record(0, base_seed, round(time.perf_counter() - gen_t0, 3), exc)
        )
        errors.append(_error_brief(0, exc))
        stopped_reason = STOP_BASE_FAILED
        append_event(events_path, GEN_FAILED_EVENT, _failed_payload(0, exc))

    if base_ok:
        produced_roots.append(Path(base["run_dir"]))
        verdict = plateau_check(_merge_ledger(produced_roots))
        generations.append(_ok_record(base, verdict.status))
        append_event(
            events_path, GEN_COMPLETED_EVENT, _completed_payload(base, verdict.status)
        )
        prev_package = Path(base["snapshot_dir"])

        # ---- evrim turları: prev → gen_N+1 → defter → plateau --------------
        for generation in range(1, n_generations):
            elapsed_min = (time.perf_counter() - t0) / 60.0
            if elapsed_min >= max_minutes:
                stopped_reason = STOP_TIME_BUDGET
                break
            seed = base_seed + generation
            gen_t0 = time.perf_counter()
            append_event(
                events_path,
                GEN_STARTED_EVENT,
                _started_payload(generation, seed, prev_package, count),
            )
            try:
                summary = evolve_generation(
                    prev_package, count=count, seed=seed, out_root=root
                )
            except Exception as exc:  # noqa: BLE001 — zincir son sağlam paketten sürer
                generations.append(
                    _error_record(
                        generation, seed, round(time.perf_counter() - gen_t0, 3), exc
                    )
                )
                errors.append(_error_brief(generation, exc))
                append_event(events_path, GEN_FAILED_EVENT, _failed_payload(generation, exc))
                continue
            produced_roots.append(Path(summary["run_dir"]))
            verdict = plateau_check(_merge_ledger(produced_roots))
            generations.append(_ok_record(summary, verdict.status))
            append_event(
                events_path,
                GEN_COMPLETED_EVENT,
                _completed_payload(summary, verdict.status),
            )
            prev_package = Path(summary["snapshot_dir"])
            if verdict.detected is True:
                stopped_reason = STOP_PLATEAU
                break

    completed = sum(1 for row in generations if row["status"] == _STATUS_OK)
    failed = len(errors)
    wall_total = round(time.perf_counter() - t0, 3)
    append_event(
        events_path,
        MULTIGEN_COMPLETE_EVENT,
        {
            "n_planned": str(n_generations),
            "completed": str(completed),
            "failed": str(failed),
            "stopped_reason": stopped_reason,
            "plateau_status": verdict.status,
            "total_wall_s": f"{wall_total:.2f}",
        },
    )
    return {
        "n_planned": int(n_generations),
        "count": int(count),
        "base_seed": int(base_seed),
        "max_minutes": float(max_minutes),
        "generations": generations,
        "errors": errors,
        "completed": completed,
        "failed": failed,
        "plateau": _verdict_to_dict(verdict),
        "stopped_reason": stopped_reason,
        "wall_s": wall_total,
        "events_path": str(events_path),
    }
