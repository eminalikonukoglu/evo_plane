"""A1 — Çok-nesilli otomatik koşu sürücüsü (plan.md §8, §11 Faz 3; W10).

Gece koşusunun kalbi: ``run_generations``, Gen 0 taban çizgisinden başlayan
nesil zincirini TEK çağrıda koşar::

    gen_000 (run_generation) → döngü: evolve_generation(şampiyon paket) →
    build_ledger (artımlı) → şampiyon kararı (W10: paired SE + gri bölge
    onay havuzları + güvenlik vetoları) → plateau_check → durgunlukta A7
    boost merdiveni → tavan adımdan sonra da durgunsa ERKEN DUR

W10 karar kalitesi (özet):

* **Bileşik skor (SEL)** — ``orchestrator.selection.score`` W10 formülü:
  ``(1.0·tam + 0.25·yarı + 0.20·G_pen + 0.10·TS_comp) / 1.55``; G cezası
  yalnız ``g > 3`` (öncelik ``max_g_land_p90`` → ``max_g_robust`` →
  ``max_g_p99`` → ``max_g_peak``).
* **Ölçüm** — her turda aday ve eşleştirilmiş şampiyonun
  ``flight_summaries.json`` satırlarından ``max_g_robust`` (üst-2 ort.),
  ``max_g_land_p90 = second_highest(max_g_land)`` (≥2 değer yoksa
  ``max_g_robust``'a düşer) ve ``maneuver_g90 = second_highest(max_g_flight
  veya max_g)`` türetilir; kayıt ve olay bu alanları taşır.
* **Eşleştirilmiş istatistik** — ``paired_outcome_stats(aday, şampiyon)``
  paired b/c, ``se`` ve kesin McNemar ``p_value`` üretir; karar
  ``classify_promotion(..., se=se, veto_reasons=vetolar)``:
  ``margin > max(PROMOTION_MARGIN, z·se)`` → ``promoted``; ``0 < margin ≤
  z·se`` → ``gray`` (gri bölge); aksi halde ``held``.
* **Güvenlik vetoları** — aday hard_landing sayısı > şampiyonun
  (``hard_landing_artisi``), aday crash sayısı > şampiyonun
  (``crash_artisi``), aday ``max_g_land_p90 > 3.0`` (``inis_g_ihlali``),
  aday tam başarı oranı < şampiyonun (``tam_basari_dususu``) → HOLD.
* **Gri bölge onayı** — ``gray`` kararda 2 ek bağımsız havuz
  (``seed + 1000``, ``seed + 2000``; aynı ``count``; ``<root>/confirm_eval/
  genNNN_rK`` altında aday ve şampiyon kendi run dizinlerindeki tanımlarla
  slim koşulur). Her havuz için ``margin_k`` + ``se_k`` + veto hesaplanır;
  birleşik fark = ortalama fark, birleşik SE = ``sqrt(Σ se_k²)/K`` (K = onay
  havuzu sayısı); ``classify_promotion`` tekrar uygulanır. Hâlâ ``gray`` ise
  HOLD ("onay belirsiz").
* **Out-of-sample audit** — PROMOTE sonrası şampiyon sabit bağımsız havuzda
  (``seed = base_seed + 9000``, 20 uçuş, telemetri/snapshot yazılmaz) koşulur;
  ``audit_score`` hem ``promotion`` bloğuna hem nesil kaydına yazılır. Audit
  hatası zinciri düşürmez (``audit_error`` olarak kaydedilir).
* **Slim paired** — eşleştirilmiş şampiyon koşusu ``write_telemetry=False`` /
  ``write_snapshot=False`` ile yapılır (skor/karar için yeterli; şampiyonun
  özgün paketi değişmez).
* **Morf aday sayacı + gövde parmak izi** — ``morph_attempt`` ilk turda 0;
  her HOLD'da +1, PROMOTE'ta 0 → ``evolve_generation(..., morph_round=...)``.
  ``aircraft_fp`` = ``sha256(aircraft_def − {aircraft_id, generation})``;
  ``(şampiyon nesli, aircraft_fp)`` daha önce değerlendirildiyse paired uçuş
  yapmadan HOLD (``duplicate_airframe_of``; tam tanım tekrarı
  ``duplicate_of`` önce gelir).
* **Strateji girdisi** — ``recent_success_rates`` artık ŞAMPİYON zincirinin
  skor geçmişidir (aday oranları yerine); boost/stagnant şampiyon
  durgunluğunu yansıtır.
* **Kalıcılık / resume** — her epok sonunda (ve hata sonrası)
  ``<root>/run_state.json`` atomik yazılır (``orchestrator.chain_state``);
  ``<root>/run_generations_report.json`` ve ``<root>/progress.json`` artımlı
  güncellenir; epok log satırı stdout'a basılır. ``resume=True``
  ``next_generation``'dan devam eder, tamamlanmış paketlerin
  ``snapshot_manifest.json`` sha'sını doğrular (bozuk/eksik → o nesil baştan).
  ``init_from=<snapshot_dir>`` verilen şampiyon snapshot'ından başlar
  (gen_000 taban koşusu atlanır, ilk evrim gen_001).
* **Bütçe / hız** — ``max_minutes <= 0`` sınırsızdır; ``cruise_speedup``
  run_generation/evolve_generation'a geçirilir.

Durma nedenleri: ``completed`` (plan), ``plateau`` (erken duruş), ``time_budget``
(yumuşak bütçe), ``base_generation_failed`` (taban patladı).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import shutil
import time
from pathlib import Path
from typing import Any, NamedTuple

from metrics.strategy import EXPLORATION_START_GENERATION, StrategyInput
from orchestrator.chain_state import (
    RUN_STATE_FILENAME,
    STATE_SCHEMA_VERSION,
    atomic_write_json,
    load_run_state,
    save_run_state,
    snapshot_intact,
)
from orchestrator.run0 import (
    AIRCRAFT_DEF_FILENAME,
    AUTOPILOT_DEF_FILENAME,
    PROFILE_TRACE_FILENAME,
    _load_source_aircraft_def,
    _load_source_autopilot_def,
    _load_source_profile,
    evolve_generation,
    gradient_line,
    run_generation,
)
from orchestrator.selection import (
    G_TARGET,
    HOLD,
    LEGACY_SCORE_VERSION,
    PROMOTION_MARGIN,
    PromotionDecision,
    classify_promotion,
    decide_promotion,
    paired_outcome_stats,
    robust_max_g,
    score,
    second_highest,
)
from orchestrator.state import EVENTS_FILENAME, GEN_SCREENED, append_event
from orchestrator.workers import resolve_workers
from snapshots.ledger import (
    GenerationRow,
    PlateauVerdict,
    build_ledger,
    plateau_check,
)

__all__ = [
    "BOOST_TOP_STAGNANT",
    "CONFIRM_EVAL_DIRNAME",
    "DEFAULT_BASE_SEED",
    "DEFAULT_COUNT",
    "DEFAULT_MAX_MINUTES",
    "DEFAULT_N_GENERATIONS",
    "EPOCH_TIMES_FILENAME",
    "GEN_COMPLETED_EVENT",
    "GEN_FAILED_EVENT",
    "GEN_STARTED_EVENT",
    "INCUMBENT_EVAL_DIRNAME",
    "INCUMBENT_EVAL_ERROR_LABEL",
    "INCUMBENT_EVAL_FAILED_EVENT",
    "MULTIGEN_COMPLETE_EVENT",
    "PROGRESS_FILENAME",
    "PROMOTION_EVENT",
    "RUN_REPORT_FILENAME",
    "RUN_STATE_FILENAME",
    "STOP_BASE_FAILED",
    "STOP_COMPLETED",
    "STOP_PLATEAU",
    "STOP_TIME_BUDGET",
    "run_generations",
]

DEFAULT_N_GENERATIONS = 2
#: ``run_generations`` varsayılan nesil sayısı (doğrulama koşumu ölçeği).

DEFAULT_COUNT = 3
#: Nesil başına senaryo (uçuş) sayısı varsayılanı.

DEFAULT_BASE_SEED = 43
#: Gen 0 senaryo havuzu tohumu varsayılanı; nesil g tohumu ``base_seed + g``.

DEFAULT_MAX_MINUTES = 30.0
#: Varsayılan toplam duvar süresi bütçesi (dakika; yumuşak sınır; <= 0 sınırsız).

GEN_STARTED_EVENT = "gen_started"
GEN_COMPLETED_EVENT = "gen_completed"
GEN_FAILED_EVENT = "gen_failed"
MULTIGEN_COMPLETE_EVENT = "multigen_complete"
PROMOTION_EVENT = "promotion"

STOP_COMPLETED = "completed"
STOP_PLATEAU = "plateau"
STOP_TIME_BUDGET = "time_budget"
STOP_BASE_FAILED = "base_generation_failed"
#: Terminal durma nedenleri (resume bunlarda yeni iş koşmaz).

_TERMINAL_STOP_REASONS: frozenset[str] = frozenset(
    {STOP_COMPLETED, STOP_PLATEAU, STOP_BASE_FAILED}
)

BOOST_TOP_STAGNANT = 3
#: A7 boost merdiveninin tavan eşiği (≥3 durgun tur → ×4).

_STATUS_OK = "ok"
_STATUS_ERROR = "error"

INCUMBENT_EVAL_DIRNAME = "incumbent_eval"
INCUMBENT_EVAL_FAILED_EVENT = "incumbent_eval_failed"
INCUMBENT_EVAL_ERROR_LABEL = "Eşleştirilmiş şampiyon koşumu"

CONFIRM_EVAL_DIRNAME = "confirm_eval"
#: Gri bölge onay havuzlarının çıktı kökü (``<root>/confirm_eval/genNNN_rK``).

CONFIRM_POOL_COUNT = 2
#: Gri bölge kararında koşulacak ek bağımsız onay havuzu sayısı (K).

CONFIRM_POOL_SEED_OFFSET = 1000
#: Onay havuzu k tohumu: ``base_seed + 1000·k`` (k = 1, 2 → +1000, +2000).

CONFIRM_EVAL_FAILED_EVENT = "confirm_eval_failed"
CONFIRM_EVAL_ERROR_LABEL = "Onay havuzu koşumu"

AUDIT_EVAL_DIRNAME = "audit_eval"
#: Out-of-sample audit (PROMOTE sonrası bağımsız havuz) çıktı kökü.

AUDIT_SEED_OFFSET = 9000
#: Audit havuzu tohumu: ``base_seed + 9000`` (sabit/bağımsız).

AUDIT_COUNT = 20
#: Audit havuzu uçuş sayısı (sabit).

AUDIT_EVAL_FAILED_EVENT = "audit_eval_failed"
AUDIT_EVAL_ERROR_LABEL = "Bağımsız audit koşumu"

EPOCH_TIMES_FILENAME = "epoch_times.json"
RUN_REPORT_FILENAME = "run_generations_report.json"
PROGRESS_FILENAME = "progress.json"

VETO_HARD_LANDING = "hard_landing_artisi"
VETO_CRASH = "crash_artisi"
VETO_LAND_G = "inis_g_ihlali"
VETO_FULL_DROP = "tam_basari_dususu"
VETO_SCREEN = "screen_reddi"
#: W11 screen kapısı vetosu: aday ``screened_out`` geldi (uçuş yapılmadı,
#: paired/incumbent/onay koşusu yok, hata sayılmaz, HOLD + morph_attempt+1).

_AIRCRAFT_FP_METADATA: tuple[str, ...] = ("aircraft_id", "generation")
#: Gövde parmak izinden dışlanan üst veri alanları (aircraft_fp).

_FINGERPRINT_METADATA: dict[str, tuple[str, ...]] = {
    "aircraft_def": ("aircraft_id", "generation"),
    "autopilot_def": ("name", "generation"),
}
#: Tanım parmak izinden dışlanan üst veri alanları (dedup W9-B3).


# --------------------------------------------------------------------- olaylar


def _started_payload(
    generation: int,
    seed: int,
    source: Path | None,
    count: int,
    *,
    layout: str | None = None,
) -> dict[str, str]:
    """``gen_started`` olay yükünü kurar (değerler metin; JSONL güvenliği)."""
    payload = {
        "generation": f"{generation:03d}",
        "seed": str(seed),
        "count": str(count),
        "source": str(source) if source is not None else "-",
    }
    if layout is not None:
        payload["layout"] = str(layout)
    return payload


def _completed_payload(
    summary: dict[str, Any],
    plateau_status: str,
    max_g_robust: float | None = None,
    max_g_land_p90: float | None = None,
    maneuver_g90: float | None = None,
    *,
    layout: str | None = None,
) -> dict[str, str]:
    """``gen_completed`` olay yükünü kurar; evrim turunda aksiyon özeti ekler."""
    payload = {
        "generation": f"{int(summary['generation']):03d}",
        "success_rate": f"{float(summary['success_rate']):.4f}",
        "max_g_p99": f"{float(summary['max_g_p99']):.3f}",
        "wall_s": f"{float(summary['wall_s']):.2f}",
        "snapshot": str(summary.get("snapshot_dir") or "-"),
        "plateau": plateau_status,
    }
    if layout is not None:
        payload["layout"] = str(layout)
    if max_g_robust is not None:
        payload["max_g_robust"] = f"{float(max_g_robust):.3f}"
    if max_g_land_p90 is not None:
        payload["max_g_land_p90"] = f"{float(max_g_land_p90):.3f}"
    if maneuver_g90 is not None:
        payload["maneuver_g90"] = f"{float(maneuver_g90):.3f}"
    if summary.get("mode") == "evolve":
        payload["actions"] = (
            f"{int(summary['actions_applied'])} uygulandı / "
            f"{int(summary['actions_skipped'])} atlandı"
        )
    if summary.get("screened_out"):
        payload["screened_out"] = "True"
        reasons = [str(reason) for reason in (summary.get("screen_reasons") or [])]
        payload["screen_reasons"] = "; ".join(reasons) or "-"
    gradient = summary.get("gradient_optimizer")
    if isinstance(gradient, dict):
        payload["gradient"] = gradient_line(gradient)
    strategy = summary.get("strategy")
    if isinstance(strategy, dict):
        payload["strategy"] = (
            f"boost ×{float(strategy['boost_factor']):.1f} "
            f"(durgun {int(strategy['stagnant_rounds'])} tur, "
            f"{int(strategy['rescaled_actions'])} ağırlık yeniden ölçeklendi)"
        )
    return payload


def _screened_event_payload(
    generation: int, summary: dict[str, Any], *, layout: str | None = None
) -> dict[str, str]:
    """W11 ``gen_screened`` olay yükü: gerekçeler + ``screening.json`` yolu."""
    reasons = [str(reason) for reason in (summary.get("screen_reasons") or [])]
    payload: dict[str, str] = {
        "generation": f"{int(generation):03d}",
        "screened_out": "True",
        "reasons": "; ".join(reasons) or "-",
        "screening_path": str(summary.get("screening_path", "")),
    }
    if layout is not None:
        payload["layout"] = str(layout)
    return payload


def _failed_payload(generation: int, exc: Exception) -> dict[str, str]:
    """``gen_failed`` olay yükünü kurar (hata türü + Türkçe mesaj)."""
    return {
        "generation": f"{generation:03d}",
        "error_type": type(exc).__name__,
        "error": str(exc),
    }


def _fmt_optional(value: float | None, spec: str) -> str:
    """İsteğe bağlı sayıyı biçimler; ``None`` için kısa çizgi döner."""
    return "-" if value is None else format(float(value), spec)


# ------------------------------------------------------------------ kayıtlar


def _ok_record(
    summary: dict[str, Any],
    plateau_status: str,
    score_value: float,
    promotion: dict[str, Any] | None = None,
    *,
    max_g_robust: float | None = None,
    paired: bool | None = None,
    paired_incumbent_score: float | None = None,
    paired_max_g_p99: float | None = None,
    paired_max_g_robust: float | None = None,
    incumbent_seed: int | None = None,
    duplicate_of: int | None = None,
    duplicate_airframe_of: int | None = None,
    definition_fingerprint: str | None = None,
    aircraft_fingerprint: str | None = None,
    max_g_land_p90: float | None = None,
    maneuver_g90: float | None = None,
    incumbent_max_g_land_p90: float | None = None,
    incumbent_maneuver_g90: float | None = None,
    audit_score: float | None = None,
    init_from: str | None = None,
    screened_out: bool | None = None,
    screen_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """Başarılı neslin zincir kaydını üretir (oranlar + G + şampiyon skoru).

    Mevcut anahtarlar korunur; W10 ek alanları: ``max_g_land_p90`` /
    ``maneuver_g90`` (aday) ve ``incumbent_max_g_land_p90`` /
    ``incumbent_maneuver_g90`` (şampiyon), ``duplicate_airframe_of``,
    ``aircraft_fingerprint``, ``audit_score``, ``strategy_weights`` (resume
    geri kurulumu için) ve ``init_from`` (sıcak başlangıç kaydı). W11:
    ``screened_out=True`` → kayda ``screened_out: True`` + ``screen_reasons``
    eklenir (uçuş yok, hata değil).
    """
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
        "tailstrike_rate": float(summary["tailstrike_rate"]),
        "score": float(score_value),
        "wall_s": float(summary["wall_s"]),
        "run_dir": str(summary["run_dir"]),
        "snapshot_dir": str(summary["snapshot_dir"]) if summary.get("snapshot_dir") else "",
        "plateau_status": plateau_status,
    }
    if max_g_robust is not None:
        record["max_g_robust"] = float(max_g_robust)
    if max_g_land_p90 is not None:
        record["max_g_land_p90"] = float(max_g_land_p90)
    if maneuver_g90 is not None:
        record["maneuver_g90"] = float(maneuver_g90)
    if incumbent_max_g_land_p90 is not None:
        record["incumbent_max_g_land_p90"] = float(incumbent_max_g_land_p90)
    if incumbent_maneuver_g90 is not None:
        record["incumbent_maneuver_g90"] = float(incumbent_maneuver_g90)
    if definition_fingerprint is not None:
        record["definition_fingerprint"] = definition_fingerprint
    if aircraft_fingerprint is not None:
        record["aircraft_fingerprint"] = aircraft_fingerprint
    if promotion is not None:
        record["promotion"] = promotion
    if paired is not None:
        record["paired"] = bool(paired)
    if paired_incumbent_score is not None:
        record["paired_incumbent_score"] = float(paired_incumbent_score)
    if paired_max_g_p99 is not None:
        record["paired_incumbent_max_g_p99"] = float(paired_max_g_p99)
    if paired_max_g_robust is not None:
        record["paired_incumbent_max_g_robust"] = float(paired_max_g_robust)
    if incumbent_seed is not None:
        record["incumbent_seed"] = int(incumbent_seed)
    if duplicate_of is not None:
        record["duplicate_of"] = int(duplicate_of)
    if duplicate_airframe_of is not None:
        record["duplicate_airframe_of"] = int(duplicate_airframe_of)
    if audit_score is not None:
        record["audit_score"] = float(audit_score)
    if init_from is not None:
        record["init_from"] = str(init_from)
    if screened_out:
        record["screened_out"] = True
        record["screen_reasons"] = [
            str(reason) for reason in (screen_reasons or [])
        ]
    if record["mode"] == "evolve":
        record.update(
            {
                "source_generation": int(summary["source_generation"]),
                "actions_total": int(summary["actions_total"]),
                "actions_applied": int(summary["actions_applied"]),
                "actions_skipped": int(summary["actions_skipped"]),
            }
        )
    gradient_wall = summary.get("gradient_wall_s")
    if gradient_wall is not None:
        record["gradient_wall_s"] = float(gradient_wall)
    strategy = summary.get("strategy")
    if isinstance(strategy, dict):
        record["strategy_boost"] = float(strategy["boost_factor"])
        record["strategy_stagnant"] = int(strategy["stagnant_rounds"])
        record["strategy_rescale"] = float(strategy["rescale_factor"])
        record["strategy_rescaled"] = int(strategy["rescaled_actions"])
        weights = strategy.get("action_weights")
        if isinstance(weights, dict):
            record["strategy_weights"] = {
                str(target): float(weight) for target, weight in weights.items()
            }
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


# --------------------------------------------------------------- şampiyon zinciri


class _IncumbentStep(NamedTuple):
    """Şampiyon zincirinin bir adımı (A5 seçim kuralının tur başına izi)."""

    generation: int
    score: float
    champion_dir: Path


def _incumbent_rows(chain: list[_IncumbentStep]) -> list[GenerationRow]:
    """Şampiyon zincirini plateau kararına defter satırı görünümüne çevirir."""
    return [
        GenerationRow(
            generation=step.generation,
            run_dir=step.champion_dir,
            sha_short="",
            success_rate=step.score,
            crash_rate=None,
            max_g_p99=None,
            rca_top="",
            file_count=0,
            total_bytes=0,
            created_utc="",
            valid=True,
            note="şampiyon bileşik skor satırı (orchestrator.selection.score)",
        )
        for step in chain
    ]


def _promotion_block(
    decision: PromotionDecision,
    champion_generation: int,
    *,
    paired: bool = True,
    incumbent_seed: int | None = None,
    candidate_max_g_p99: float | None = None,
    candidate_max_g_robust: float | None = None,
    incumbent_max_g_p99: float | None = None,
    incumbent_max_g_robust: float | None = None,
    duplicate_of: int | None = None,
    duplicate_airframe_of: int | None = None,
    definition_fingerprint: str | None = None,
    aircraft_fingerprint: str | None = None,
    se: float | None = None,
    veto_reasons: list[str] | None = None,
    gray: bool = False,
    confirm_pools: int = 0,
    paired_b: int | None = None,
    paired_c: int | None = None,
    paired_p_value: float | None = None,
    max_g_land_p90: float | None = None,
    maneuver_g90: float | None = None,
    combined_margin: float | None = None,
    combined_se: float | None = None,
    confirm_detail: list[dict[str, Any]] | None = None,
    audit_score: float | None = None,
    audit_error: str | None = None,
    screened_out: bool | None = None,
    screen_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """Promosyon kararının zincir kaydı bloğunu üretir (karar + skorlar).

    W10 ek alanları: ``se``, ``veto_reasons``, ``gray``, ``confirm_pools``
    (koşulan onay havuzu sayısı), ``paired_b`` / ``paired_c`` /
    ``paired_p_value``, ``max_g_land_p90``, ``maneuver_g90``,
    ``duplicate_airframe_of``, ``aircraft_fingerprint``, ``audit_score`` /
    ``audit_error`` ve onay havuzu ayrıntıları (``combined_margin``,
    ``combined_se``, ``confirm_detail``).
    """
    block: dict[str, Any] = {
        "decision": decision.decision,
        "candidate_score": decision.candidate_score,
        "incumbent_score": decision.incumbent_score,
        "margin": decision.margin,
        "threshold": decision.threshold,
        "champion_generation": int(champion_generation),
        "note": decision.note,
        "paired": bool(paired),
        "incumbent_seed": None if incumbent_seed is None else int(incumbent_seed),
        "se": None if se is None else float(se),
        "veto_reasons": [str(reason) for reason in (veto_reasons or [])],
        "gray": bool(gray),
        "confirm_pools": int(confirm_pools),
        "paired_b": None if paired_b is None else int(paired_b),
        "paired_c": None if paired_c is None else int(paired_c),
        "paired_p_value": None if paired_p_value is None else float(paired_p_value),
        "max_g_land_p90": None if max_g_land_p90 is None else float(max_g_land_p90),
        "maneuver_g90": None if maneuver_g90 is None else float(maneuver_g90),
        "audit_score": None if audit_score is None else float(audit_score),
    }
    if candidate_max_g_p99 is not None:
        block["candidate_max_g_p99"] = float(candidate_max_g_p99)
    if candidate_max_g_robust is not None:
        block["candidate_max_g_robust"] = float(candidate_max_g_robust)
    if incumbent_max_g_p99 is not None:
        block["incumbent_max_g_p99"] = float(incumbent_max_g_p99)
    if incumbent_max_g_robust is not None:
        block["incumbent_max_g_robust"] = float(incumbent_max_g_robust)
    if duplicate_of is not None:
        block["duplicate_of"] = int(duplicate_of)
    if duplicate_airframe_of is not None:
        block["duplicate_airframe_of"] = int(duplicate_airframe_of)
    if definition_fingerprint is not None:
        block["definition_fingerprint"] = definition_fingerprint
    if aircraft_fingerprint is not None:
        block["aircraft_fingerprint"] = aircraft_fingerprint
    if combined_margin is not None:
        block["combined_margin"] = float(combined_margin)
    if combined_se is not None:
        block["combined_se"] = float(combined_se)
    if confirm_detail:
        block["confirm_detail"] = list(confirm_detail)
    if audit_error is not None:
        block["audit_error"] = audit_error
    if screened_out is not None:
        block["screened_out"] = bool(screened_out)
    if screen_reasons is not None:
        block["screen_reasons"] = [str(reason) for reason in screen_reasons]
    return block


def _promotion_payload(
    generation: int,
    decision: PromotionDecision,
    champion_generation: int,
    *,
    paired: bool = True,
    incumbent_seed: int | None = None,
    candidate_max_g_p99: float | None = None,
    candidate_max_g_robust: float | None = None,
    incumbent_max_g_p99: float | None = None,
    incumbent_max_g_robust: float | None = None,
    duplicate_of: int | None = None,
    duplicate_airframe_of: int | None = None,
    se: float | None = None,
    veto_reasons: list[str] | None = None,
    gray: bool = False,
    confirm_pools: int = 0,
    paired_b: int | None = None,
    paired_c: int | None = None,
    paired_p_value: float | None = None,
    max_g_land_p90: float | None = None,
    maneuver_g90: float | None = None,
    audit_score: float | None = None,
    screened_out: bool | None = None,
    screen_reasons: list[str] | None = None,
) -> dict[str, str]:
    """``promotion`` olay yükünü kurar (değerler metin; JSONL güvenliği)."""
    payload: dict[str, str] = {
        "generation": f"{generation:03d}",
        "decision": decision.decision,
        "candidate_score": f"{decision.candidate_score:.6f}",
        "incumbent_score": f"{decision.incumbent_score:.6f}",
        "margin": f"{decision.margin:+.6f}",
        "threshold": f"{decision.threshold:.6f}",
        "champion_generation": f"{champion_generation:03d}",
        "note": decision.note,
        "paired": "True" if paired else "False",
        "incumbent_seed": "-" if incumbent_seed is None else str(int(incumbent_seed)),
        "candidate_max_g_p99": _fmt_optional(candidate_max_g_p99, ".3f"),
        "candidate_max_g_robust": _fmt_optional(candidate_max_g_robust, ".3f"),
        "incumbent_max_g_p99": _fmt_optional(incumbent_max_g_p99, ".3f"),
        "incumbent_max_g_robust": _fmt_optional(incumbent_max_g_robust, ".3f"),
        "se": _fmt_optional(se, ".6f"),
        "veto_reasons": ",".join(veto_reasons) if veto_reasons else "-",
        "gray": "True" if gray else "False",
        "confirm_pools": str(int(confirm_pools)),
        "paired_b": "-" if paired_b is None else str(int(paired_b)),
        "paired_c": "-" if paired_c is None else str(int(paired_c)),
        "paired_p_value": _fmt_optional(paired_p_value, ".6f"),
        "max_g_land_p90": _fmt_optional(max_g_land_p90, ".3f"),
        "maneuver_g90": _fmt_optional(maneuver_g90, ".3f"),
        "audit_score": _fmt_optional(audit_score, ".6f"),
    }
    if duplicate_of is not None:
        payload["duplicate_of"] = f"{int(duplicate_of):03d}"
    if duplicate_airframe_of is not None:
        payload["duplicate_airframe_of"] = f"{int(duplicate_airframe_of):03d}"
    if screened_out is not None:
        payload["screened_out"] = "True" if screened_out else "False"
    if screen_reasons is not None:
        payload["screen_reasons"] = "; ".join(
            str(reason) for reason in screen_reasons
        ) or "-"
    return payload


# ------------------------------------------------------------ tanım parmak izleri


def _read_json_file(path: Path) -> Any | None:
    """JSON dosyasını okur; yoksa/bozuksa ``None`` döner (güvenli okuma)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _strip_metadata(payload: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Tanım sözlüğünden üst veri (kimlik/nesil/ad) alanlarını çıkarır."""
    return {key: value for key, value in payload.items() if key not in keys}


def _definition_fingerprint(run_dir: str | Path) -> str | None:
    """Aday tanımının kanonik sha256 parmak izini hesaplar (W9-B3 dedup)."""
    run_path = Path(run_dir)
    aircraft = _read_json_file(run_path / AIRCRAFT_DEF_FILENAME)
    autopilot = _read_json_file(run_path / AUTOPILOT_DEF_FILENAME)
    if not isinstance(aircraft, dict) or not isinstance(autopilot, dict):
        return None
    phases: Any = None
    profile_path = run_path / PROFILE_TRACE_FILENAME
    if profile_path.is_file():
        trace = _read_json_file(profile_path)
        if not isinstance(trace, dict) or not isinstance(trace.get("phases"), list):
            return None
        phases = trace["phases"]
    canonical = {
        "aircraft_def": _strip_metadata(aircraft, _FINGERPRINT_METADATA["aircraft_def"]),
        "autopilot_def": _strip_metadata(autopilot, _FINGERPRINT_METADATA["autopilot_def"]),
        "profile_phases": phases,
    }
    blob = json.dumps(canonical, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _aircraft_fingerprint(run_dir: str | Path) -> str | None:
    """Gövde tanımının kanonik sha256 parmak izi (``aircraft_id``/``generation`` hariç).

    ``(şampiyon nesli, aircraft_fp)`` anahtarıyla aynı uçağın aynı şampiyon
    döneminde ikinci kez uçurulmasını engeller (morf araması kilidini kırar).
    Zorunlu dosya yoksa/bozuksa ``None`` döner (tekrar sayılmaz).
    """
    aircraft = _read_json_file(Path(run_dir) / AIRCRAFT_DEF_FILENAME)
    if not isinstance(aircraft, dict):
        return None
    stripped = _strip_metadata(aircraft, _AIRCRAFT_FP_METADATA)
    blob = json.dumps(stripped, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _duplicate_of(
    evaluated: dict[tuple[int, str], int],
    champion_generation: int,
    fingerprint: str | None,
) -> int | None:
    """Aynı şampiyon döneminde (şampiyon nesli) daha önce değerlendirilmiş mi?"""
    if fingerprint is None:
        return None
    return evaluated.get((int(champion_generation), fingerprint))


def _duplicate_decision(
    candidate_score: float,
    incumbent_score: float,
    duplicate_of: int,
    champion_generation: int,
) -> PromotionDecision:
    """Tanım tekrarı kararı: eşleştirilmiş uçuş yok, şampiyon korunur."""
    note = (
        f"aday tanımı daha önce gen_{duplicate_of:03d} turunda aynı şampiyona "
        f"(gen_{champion_generation:03d}) karşı değerlendirildi (parmak izi aynı) → "
        "eşleştirilmiş uçuş yapılmadı, şampiyon korunur (tekrar tespiti)"
    )
    return PromotionDecision(
        decision=HOLD,
        candidate_score=candidate_score,
        incumbent_score=incumbent_score,
        margin=candidate_score - incumbent_score,
        threshold=PROMOTION_MARGIN,
        note=note,
    )


def _duplicate_airframe_decision(
    candidate_score: float,
    incumbent_score: float,
    duplicate_airframe_of: int,
    champion_generation: int,
) -> PromotionDecision:
    """Gövde tekrarı kararı: aynı uçak aynı dönemde yeniden uçurulmaz."""
    note = (
        f"aday gövdesi (aircraft_fp aynı) daha önce gen_{duplicate_airframe_of:03d} "
        f"turunda aynı şampiyona (gen_{champion_generation:03d}) karşı "
        "değerlendirildi → eşleştirilmiş uçuş yapılmadı, şampiyon korunur "
        "(gövde tekrarı)"
    )
    return PromotionDecision(
        decision=HOLD,
        candidate_score=candidate_score,
        incumbent_score=incumbent_score,
        margin=candidate_score - incumbent_score,
        threshold=PROMOTION_MARGIN,
        note=note,
    )


# ------------------------------------------------------ ölçüm / veto / istatistik


def _number(value: Any) -> float | None:
    """Sonlu sayıyı float döndürür; bool/NaN/sonsuz/sayı dışı → None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    if math.isnan(parsed) or math.isinf(parsed):
        return None
    return parsed


def _flight_rows(run_dir: str | Path) -> list[dict[str, Any]]:
    """Koşum dizinindeki ``flight_summaries.json`` satırlarını (sözlükler) okur."""
    payload = _read_json_file(Path(run_dir) / "flight_summaries.json")
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


class _Measurement(NamedTuple):
    """Bir neslin ölçüm demeti (satırlar + türetilmiş G alanları + skor girdisi)."""

    rows: list[dict[str, Any]]
    robust: float | None
    land_p90: float | None
    maneuver: float | None
    metrics: dict[str, Any]


def _measure(run_dir: str | Path, summary: dict[str, Any]) -> _Measurement:
    """Özet + ``flight_summaries.json``'dan W10 ölçüm sözlüğünü kurar.

    * ``max_g_robust`` — eski gösterge (``max_g`` üst-2 ortalaması).
    * ``max_g_land_p90`` — ``max_g_land`` değerlerinin 2. en yükseği
      (``second_highest``); 2'den az geçerli değer varsa ``max_g_robust``'a düşer.
    * ``maneuver_g90`` — ``max_g_flight`` (yoksa ``max_g``) değerlerinin 2. en
      yükseği; tek değer varsa o değer.

    W10: ``infra_failure: True`` satırları (ölçüm gelmemiş altyapı düşmeleri)
    G dağılımından, veto sayımlarından ve paired eşleşmesinden çıkarılır
    (``metrics/engine.evaluate`` ile aynı kural); hepsi düşmüşse satırlar
    olduğu gibi kalır.
    """
    rows = _flight_rows(run_dir)
    valid_rows = [row for row in rows if not row.get("infra_failure")]
    if valid_rows:
        rows = valid_rows
    robust = robust_max_g([row.get("max_g") for row in rows])
    land_values = [
        value
        for row in rows
        if (value := _number(row.get("max_g_land"))) is not None and value >= 0.0
    ]
    land_p90: float | None = None
    if len(land_values) >= 2:
        second = second_highest(land_values)
        if second is not None:
            land_p90 = float(second)
    if land_p90 is None and robust is not None:
        land_p90 = float(robust)
    maneuver_values: list[float] = []
    for row in rows:
        value = _number(row.get("max_g_flight"))
        if value is None or value < 0.0:
            value = _number(row.get("max_g"))
        if value is not None and value >= 0.0:
            maneuver_values.append(value)
    maneuver: float | None = None
    if len(maneuver_values) >= 2:
        second_maneuver = second_highest(maneuver_values)
        maneuver = None if second_maneuver is None else float(second_maneuver)
    elif len(maneuver_values) == 1:
        maneuver = float(maneuver_values[0])
    metrics = dict(summary)
    if robust is not None:
        metrics["max_g_robust"] = float(robust)
    if land_p90 is not None:
        metrics["max_g_land_p90"] = float(land_p90)
    return _Measurement(
        rows=rows, robust=robust, land_p90=land_p90, maneuver=maneuver, metrics=metrics
    )


def _row_reasons(row: dict[str, Any]) -> list[str]:
    """Uçuş özeti satırındaki ``failure_reasons`` listesini güvenle döndürür."""
    reasons = row.get("failure_reasons")
    if isinstance(reasons, (list, tuple)):
        return [str(reason) for reason in reasons]
    return []


def _hard_landing_count(rows: list[dict[str, Any]]) -> int:
    """``failure_reasons`` içinde ``hard_landing`` taşıyan uçuş sayısı."""
    return sum(1 for row in rows if "hard_landing" in _row_reasons(row))


def _crash_count(rows: list[dict[str, Any]]) -> int:
    """Kaza sayısı: ``failure_reasons`` içinde ``crash`` ya da ``crash_cause`` dolu."""
    return sum(
        1
        for row in rows
        if "crash" in _row_reasons(row) or bool(row.get("crash_cause"))
    )


def _veto_reasons(
    candidate_metrics: dict[str, Any],
    incumbent_metrics: dict[str, Any],
    candidate_rows: list[dict[str, Any]],
    incumbent_rows: list[dict[str, Any]],
) -> list[str]:
    """W10 güvenlik vetolarını hesaplar (boş liste = veto yok).

    * ``hard_landing_artisi`` — aday hard_landing sayısı şampiyonunkinden fazla.
    * ``crash_artisi`` — aday kaza sayısı şampiyonunkinden fazla.
    * ``inis_g_ihlali`` — aday ``max_g_land_p90`` > 3.0 (``G_TARGET``).
    * ``tam_basari_dususu`` — aday tam başarı oranı şampiyonunkinden düşük.
    """
    vetoes: list[str] = []
    if _hard_landing_count(candidate_rows) > _hard_landing_count(incumbent_rows):
        vetoes.append(VETO_HARD_LANDING)
    if _crash_count(candidate_rows) > _crash_count(incumbent_rows):
        vetoes.append(VETO_CRASH)
    land_p90 = _number(candidate_metrics.get("max_g_land_p90"))
    if land_p90 is not None and land_p90 > float(G_TARGET):
        vetoes.append(VETO_LAND_G)
    cand_full = _number(candidate_metrics.get("success_rate"))
    inc_full = _number(incumbent_metrics.get("success_rate"))
    if cand_full is not None and inc_full is not None and cand_full < inc_full - 1e-12:
        vetoes.append(VETO_FULL_DROP)
    return vetoes


def _safe_paired_stats(
    candidate_rows: list[dict[str, Any]], incumbent_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """``paired_outcome_stats`` çağrısı; boş/bozuk satırlarda boş sözlük döner."""
    if not candidate_rows or not incumbent_rows:
        return {}
    try:
        stats = paired_outcome_stats(candidate_rows, incumbent_rows)
    except Exception:  # noqa: BLE001 — istatistik hatası kararı kilitlemesin
        return {}
    return stats if isinstance(stats, dict) else {}


def _optional_float(value: Any) -> float | None:
    """İsteğe bağlı sayıyı float'a çevirir (None/geçersiz → None)."""
    return _number(value)


def _optional_int(value: Any) -> int | None:
    """İsteğe bağlı tamsayıyı çevirir (bool/None/geçersiz → None)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value)


def _metrics_for_score(value: float) -> dict[str, Any]:
    """Bileşik skoru ``value`` olan sentetik ölçüm sözlüğü üretir (onay birleşimi).

    ``score`` W10 formülü ``(1.0·tam + 0.25·yarı + 0.20·G_pen + 0.10·TS)/1.55``
    olduğundan ``max_g_land_p90=3.0`` (G cezası 0), ``tailstrike_rate=0`` ve
    ``tam = min(1, 1.55·value)`` (gerekirse ``yarı`` ile tamamlanır) seçilir.
    """
    target = min(max(float(value), 0.0), 0.8064516129032258)
    full = min(1.0, target * 1.55)
    partial = min(1.0, max(0.0, (target * 1.55 - 1.0) / 0.25))
    return {
        "success_rate": full,
        "partial_success_rate": partial,
        "max_g_land_p90": float(G_TARGET),
        "tailstrike_rate": 0.0,
    }


# -------------------------------------------------------------- koşum yardımcıları


def _run_definitions(
    run_dir: str | Path,
) -> tuple[dict[str, Any], dict[str, Any], Any]:
    """Run dizinindeki ``aircraft_def.json`` / ``autopilot_def.json`` / profili yükler.

    ``_load_source_*`` yardımcıları dosyayı ``source_run_dir.parent`` altında
    arar; burada run dizininin kendisi hedeflendiği için sahte bir alt yol
    (``<run_dir>/_run``) verilir.
    """
    probe = Path(run_dir) / "_run"
    aircraft, _ = _load_source_aircraft_def(probe)
    autopilot, _ = _load_source_autopilot_def(probe)
    profile = _load_source_profile(probe)
    return aircraft.to_dict(), autopilot, profile


def _run_slim_generation(
    *,
    out_root: str | Path,
    generation: int,
    count: int,
    seed: int,
    definitions: tuple[dict[str, Any], dict[str, Any], Any],
    scenarios: Any,
    cruise_speedup: float,
    error_label: str,
    failed_event: str,
    workers: int | None = None,
) -> dict[str, Any]:
    """Telemetri/snapshot yazmayan slim ``run_generation`` çağrısı."""
    aircraft_def, autopilot_def, profile = definitions
    return run_generation(
        count=int(count),
        seed=int(seed),
        out_root=Path(out_root),
        generation=int(generation),
        aircraft_def=aircraft_def,
        autopilot_def=autopilot_def,
        profile=profile,
        use_twin_commands=True,
        scenarios=scenarios,
        complete_event=None,
        failed_event=failed_event,
        error_label=error_label,
        write_telemetry=False,
        write_snapshot=False,
        cruise_speedup=float(cruise_speedup),
        workers=workers,
    )


def _confirmation_pool(
    *,
    generation: int,
    pool_index: int,
    count: int,
    base_seed: int,
    root: Path,
    candidate_definitions: tuple[dict[str, Any], dict[str, Any], Any],
    incumbent_definitions: tuple[dict[str, Any], dict[str, Any], Any],
    cruise_speedup: float,
    workers: int | None = None,
) -> dict[str, Any]:
    """Gri bölge onay havuzlarından birini (aday + şampiyon, aynı CRN) koşar."""
    from scenarios.mission import gen_mission_scenarios

    seed_k = int(base_seed) + CONFIRM_POOL_SEED_OFFSET * int(pool_index)
    scenarios = gen_mission_scenarios(int(count), seed_k)
    pool_root = (
        Path(root) / CONFIRM_EVAL_DIRNAME / f"gen{int(generation):03d}_r{int(pool_index)}"
    )
    candidate_summary = _run_slim_generation(
        out_root=pool_root / "candidate",
        generation=generation,
        count=count,
        seed=seed_k,
        definitions=candidate_definitions,
        scenarios=scenarios,
        cruise_speedup=cruise_speedup,
        error_label=CONFIRM_EVAL_ERROR_LABEL,
        failed_event=CONFIRM_EVAL_FAILED_EVENT,
        workers=workers,
    )
    incumbent_summary = _run_slim_generation(
        out_root=pool_root / "incumbent",
        generation=generation,
        count=count,
        seed=seed_k,
        definitions=incumbent_definitions,
        scenarios=scenarios,
        cruise_speedup=cruise_speedup,
        error_label=CONFIRM_EVAL_ERROR_LABEL,
        failed_event=CONFIRM_EVAL_FAILED_EVENT,
        workers=workers,
    )
    candidate_measure = _measure(candidate_summary["run_dir"], candidate_summary)
    incumbent_measure = _measure(incumbent_summary["run_dir"], incumbent_summary)
    candidate_score = score(candidate_measure.metrics)
    incumbent_score = score(incumbent_measure.metrics)
    stats = _safe_paired_stats(candidate_measure.rows, incumbent_measure.rows)
    vetoes = _veto_reasons(
        candidate_measure.metrics,
        incumbent_measure.metrics,
        candidate_measure.rows,
        incumbent_measure.rows,
    )
    return {
        "pool": int(pool_index),
        "seed": int(seed_k),
        "candidate_score": float(candidate_score),
        "incumbent_score": float(incumbent_score),
        "margin": float(candidate_score - incumbent_score),
        "se": _optional_float(stats.get("se")),
        "paired_b": _optional_int(stats.get("b")),
        "paired_c": _optional_int(stats.get("c")),
        "veto_reasons": list(vetoes),
        "candidate_run_dir": str(candidate_summary["run_dir"]),
        "incumbent_run_dir": str(incumbent_summary["run_dir"]),
    }


def _decide_paired(
    candidate_metrics: dict[str, Any],
    candidate_rows: list[dict[str, Any]],
    incumbent_metrics: dict[str, Any],
    incumbent_rows: list[dict[str, Any]],
    *,
    generation: int,
    count: int,
    base_seed: int,
    root: Path,
    summary: dict[str, Any],
    incumbent: dict[str, Any],
    cruise_speedup: float,
    workers: int | None = None,
) -> tuple[PromotionDecision, dict[str, Any]]:
    """Eşleştirilmiş karar (W10): SE + veto + gri bölgede 2 onay havuzu.

    Returns:
        ``(karar, bilgi)``; ``bilgi`` promotion bloğuna ve olaya giden
        ``se``, ``veto_reasons``, ``confirm_pools``, ``paired_b``,
        ``paired_c``, ``paired_p_value``, ``combined_margin``, ``combined_se``,
        ``confirm_detail`` alanlarını taşır.
    """
    stats = _safe_paired_stats(candidate_rows, incumbent_rows)
    se = _optional_float(stats.get("se"))
    vetoes = _veto_reasons(candidate_metrics, incumbent_metrics, candidate_rows, incumbent_rows)
    info: dict[str, Any] = {
        "se": se,
        "veto_reasons": list(vetoes),
        "confirm_pools": 0,
        "paired_b": _optional_int(stats.get("b")),
        "paired_c": _optional_int(stats.get("c")),
        "paired_p_value": _optional_float(stats.get("p_value")),
        "combined_margin": None,
        "combined_se": None,
        "confirm_detail": [],
    }
    classification = classify_promotion(
        candidate_metrics, incumbent_metrics, se=se, veto_reasons=vetoes
    )
    if classification != "gray":
        decision = decide_promotion(
            candidate_metrics, incumbent_metrics, se=se, veto_reasons=vetoes
        )
        return decision, info

    # Gri bölge: 2 ek bağımsız onay havuzu koşulur (aday + şampiyon, CRN).
    detail: list[dict[str, Any]] = []
    info["confirm_detail"] = detail
    run_error: str | None = None
    candidate_definitions: Any = None
    incumbent_definitions: Any = None
    try:
        candidate_definitions = _run_definitions(summary["run_dir"])
        incumbent_definitions = _run_definitions(incumbent["run_dir"])
    except Exception as exc:  # noqa: BLE001 — onay koşulamazsa HOLD (onay belirsiz)
        run_error = f"tanımlar yüklenemedi ({type(exc).__name__}): {exc}"
    for pool_index in range(1, CONFIRM_POOL_COUNT + 1):
        if run_error is not None:
            break
        try:
            pool = _confirmation_pool(
                generation=generation,
                pool_index=pool_index,
                count=count,
                base_seed=base_seed,
                root=root,
                candidate_definitions=candidate_definitions,
                incumbent_definitions=incumbent_definitions,
                cruise_speedup=cruise_speedup,
                workers=workers,
            )
        except Exception as exc:  # noqa: BLE001 — onay havuzu hatası → onay belirsiz
            run_error = f"onay havuzu {pool_index} koşulamadı ({type(exc).__name__}): {exc}"
            break
        detail.append(pool)
    info["confirm_pools"] = len(detail)
    if run_error is not None or len(detail) != CONFIRM_POOL_COUNT:
        decision = decide_promotion(
            candidate_metrics, incumbent_metrics, se=se, veto_reasons=vetoes
        )
        note = (
            f"gri bölge onayı tamamlanamadı ({run_error or 'eksik onay havuzu'}) → "
            "onay belirsiz, şampiyon korunur"
        )
        return dataclasses.replace(decision, note=note, gray=True), info

    pool_ses = [pool["se"] for pool in detail]
    if any(value is None for value in pool_ses):
        decision = decide_promotion(
            candidate_metrics, incumbent_metrics, se=se, veto_reasons=vetoes
        )
        note = (
            "gri bölge onayı: onay havuzlarının SE'si hesaplanamadı → "
            "onay belirsiz, şampiyon korunur"
        )
        return dataclasses.replace(decision, note=note, gray=True), info

    pool_count = len(detail)
    combined_margin = sum(float(pool["margin"]) for pool in detail) / pool_count
    combined_se = (
        math.sqrt(sum(float(value) ** 2 for value in pool_ses if value is not None))
        / pool_count
    )
    incumbent_combined = (
        sum(float(pool["incumbent_score"]) for pool in detail) / pool_count
    )
    candidate_combined = incumbent_combined + combined_margin
    all_vetoes = list(
        dict.fromkeys(
            [
                *vetoes,
                *(reason for pool in detail for reason in pool["veto_reasons"]),
            ]
        )
    )
    candidate_synthetic = _metrics_for_score(candidate_combined)
    incumbent_synthetic = _metrics_for_score(incumbent_combined)
    info["combined_margin"] = float(combined_margin)
    info["combined_se"] = float(combined_se)
    info["veto_reasons"] = all_vetoes
    final_class = classify_promotion(
        candidate_synthetic,
        incumbent_synthetic,
        se=combined_se,
        veto_reasons=all_vetoes,
    )
    decision = decide_promotion(
        candidate_synthetic,
        incumbent_synthetic,
        se=combined_se,
        veto_reasons=all_vetoes,
    )
    if final_class == "gray":
        note = (
            f"gri bölge onayı: {pool_count} onay havuzunda birleşik fark "
            f"{combined_margin:+.6f} z·SE eşiği ({decision.threshold:.6f}) altında → "
            "onay belirsiz, şampiyon korunur"
        )
        decision = dataclasses.replace(decision, note=note)
    return decision, info


def _run_audit(
    incumbent: dict[str, Any],
    *,
    generation: int,
    base_seed: int,
    root: Path,
    cruise_speedup: float,
    workers: int | None = None,
) -> tuple[float | None, str | None]:
    """PROMOTE sonrası şampiyonu sabit/bağımsız havuzda koşar (out-of-sample).

    Havuz ``seed = base_seed + 9000``, ``count = 20``; telemetri/snapshot
    yazılmaz. Hata zinciri DÜŞÜRMEZ: ``(None, hata_metni)`` döner.
    """
    try:
        definitions = _run_definitions(incumbent["run_dir"])
        audit_root = Path(root) / AUDIT_EVAL_DIRNAME / f"gen{int(generation):03d}"
        audit_summary = _run_slim_generation(
            out_root=audit_root,
            generation=generation,
            count=AUDIT_COUNT,
            seed=int(base_seed) + AUDIT_SEED_OFFSET,
            definitions=definitions,
            scenarios=None,
            cruise_speedup=cruise_speedup,
            error_label=AUDIT_EVAL_ERROR_LABEL,
            failed_event=AUDIT_EVAL_FAILED_EVENT,
            workers=workers,
        )
        measure = _measure(audit_summary["run_dir"], audit_summary)
        return float(score(measure.metrics)), None
    except Exception as exc:  # noqa: BLE001 — audit hatası zinciri düşürmez
        return None, f"{type(exc).__name__}: {exc}"


def _robust_g_from_run_dir(run_dir: str | Path) -> float | None:
    """Koşum dizinindeki ``flight_summaries.json``'dan sağlam G üst-2 ort. okur."""
    payload = _read_json_file(Path(run_dir) / "flight_summaries.json")
    if not isinstance(payload, list):
        return None
    return robust_max_g([item.get("max_g") for item in payload if isinstance(item, dict)])


def _with_robust_g(metrics: dict[str, Any], robust_g: float | None) -> dict[str, Any]:
    """Ölçüm sözlüğünün kopyasına ``max_g_robust`` ekler (None ise dokunmaz)."""
    enriched = dict(metrics)
    if robust_g is not None:
        enriched["max_g_robust"] = float(robust_g)
    return enriched


def _paired_incumbent_summary(
    incumbent: dict[str, Any],
    *,
    generation: int,
    count: int,
    seed: int,
    root: Path,
    cruise_speedup: float = 1.0,
    workers: int | None = None,
) -> dict[str, Any]:
    """İktidardaki şampiyonu adayla AYNI havuzda SLIM koşar (CRN, W10).

    Şampiyonun tanımı kendi run dizinindeki izlerinden yüklenir; çıktı ayrı
    köke (``<root>/incumbent_eval/artifacts/genN_run``) yazılır —
    ``write_telemetry=False`` ve ``write_snapshot=False``: skor/karar için
    yeterli (``flight_summaries.json`` yazılır), telemetri/snapshot maliyeti
    yoktur; şampiyonun özgün paketi değişmez.
    """
    snapshot_dir = Path(incumbent["snapshot_dir"])
    aircraft_def, _ = _load_source_aircraft_def(snapshot_dir)
    autopilot_def, _ = _load_source_autopilot_def(snapshot_dir)
    profile = _load_source_profile(snapshot_dir)
    return run_generation(
        count=count,
        seed=seed,
        out_root=root / INCUMBENT_EVAL_DIRNAME,
        generation=generation,
        aircraft_def=aircraft_def.to_dict(),
        autopilot_def=autopilot_def,
        profile=profile,
        use_twin_commands=True,
        complete_event=None,
        failed_event=INCUMBENT_EVAL_FAILED_EVENT,
        error_label=INCUMBENT_EVAL_ERROR_LABEL,
        write_telemetry=False,
        write_snapshot=False,
        cruise_speedup=float(cruise_speedup),
        workers=workers,
    )


def _merge_ledger(roots: list[Path]) -> list[GenerationRow]:
    """Run köklerinin defter satırlarını birleştirir (resume geri kurulumu vb.)."""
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


def _strategy_input(
    chain: list[_IncumbentStep],
    rows: list[GenerationRow],
    plateau_state: str,
    memory: dict[str, float],
) -> StrategyInput:
    """Evrim turu öncesi A7 strateji girdisini kurar (W10: şampiyon zinciri).

    ``recent_success_rates``: ŞAMPİYON zincirinin skor geçmişi (eskiden
    yeniye; ``_IncumbentStep.score``) — aday oranları yerine iktidardaki
    şampiyonun skor seyri verilir; boost/stagnant şampiyon durgunluğunu
    yansıtır. ``recent_max_g``: birikimli defter satırlarının ``max_g_p99``
    değerleri. ``plateau_state``: şampiyon zinciri üzerinden verilmiş
    ``plateau_check`` durumu. ``current_action_weights``: önceki turun etkin
    ağırlıkları (zincir hafızası).
    """
    return StrategyInput(
        recent_success_rates=tuple(float(step.score) for step in chain),
        recent_max_g=tuple(
            float(row.max_g_p99) for row in rows if row.max_g_p99 is not None
        ),
        plateau_state=plateau_state,
        current_action_weights=dict(memory),
    )


# ------------------------------------------------------------- kalıcılık / rapor


def _write_epoch_times(
    path: Path,
    epochs: list[dict[str, Any]],
    *,
    n_planned: int,
    total_wall_s: float,
) -> None:
    """``epoch_times.json`` dosyasını atomik yazar (hata zinciri düşürmez)."""
    payload = {
        "n_planned": int(n_planned),
        "completed_epochs": len(epochs),
        "total_wall_s": round(float(total_wall_s), 3),
        "epochs": list(epochs),
    }
    atomic_write_json(path, payload)


def _progress_payload(
    *,
    epoch_times: list[dict[str, Any]],
    n_planned: int,
    next_generation: int,
    champion_generation: int,
    champion_score: float,
    errors: list[dict[str, Any]],
    root: Path,
) -> dict[str, Any]:
    """``progress.json`` yükünü kurar (epoch, avg_s, eta_s, disk_free_gb, ...)."""
    walls = [
        float(item.get("wall_s", 0.0))
        for item in epoch_times
        if isinstance(item, dict) and _number(item.get("wall_s")) is not None
    ]
    average = sum(walls) / len(walls) if walls else 0.0
    remaining = max(0, int(n_planned) - int(next_generation))
    try:
        disk_free_gb: float | None = round(
            shutil.disk_usage(root).free / float(1024**3), 3
        )
    except OSError:
        disk_free_gb = None
    return {
        "epoch": len(epoch_times),
        "avg_s": round(average, 3),
        "eta_s": round(average * remaining, 3),
        "disk_free_gb": disk_free_gb,
        "champion_generation": int(champion_generation),
        "champion_score": float(champion_score),
        "errors": len(errors),
    }


def _epoch_log_line(
    *,
    generation: int,
    wall_s: float,
    run_wall_s: float | None,
    paired_wall_s: float | None,
    score_value: float | None,
    champion_generation: int,
    decision: str | None = None,
    gray: bool = False,
    duplicate_of: int | None = None,
    duplicate_airframe_of: int | None = None,
    error: Exception | None = None,
    init_note: str | None = None,
) -> str:
    """Epok log satırını kurar: ``[gen_003] 106.7s run=50.6 paired=55.8 ...``."""
    head = f"[gen_{int(generation):03d}] {float(wall_s):.1f}s"
    if init_note is not None:
        return f"{head} {init_note}"
    if error is not None:
        return f"{head} HATA ({type(error).__name__}): {error}"
    run_text = "-" if run_wall_s is None else f"{float(run_wall_s):.1f}"
    paired_text = "-" if paired_wall_s is None else f"{float(paired_wall_s):.1f}"
    score_text = "-" if score_value is None else f"{float(score_value):.4f}"
    line = f"{head} run={run_text} paired={paired_text} skor={score_text}"
    line += f" şampiyon=gen_{int(champion_generation):03d}"
    if decision is not None:
        line += f" karar={decision}"
        if gray:
            line += " (gri)"
    if duplicate_of is not None:
        line += f" duplicate_of=gen_{int(duplicate_of):03d}"
    if duplicate_airframe_of is not None:
        line += f" duplicate_airframe_of=gen_{int(duplicate_airframe_of):03d}"
    return line


def _init_summary_from_snapshot(snapshot_dir: str | Path) -> dict[str, Any]:
    """``--init-from`` snapshot paketinden şampiyon koşum özeti kurar.

    Snapshot paketinin ``metrics.json``'ı ve komşu run dizinindeki
    ``flight_summaries.json`` okunur; nesil zincirde 0 kabul edilir (gen_000
    taban koşusu atlanır, ilk evrim gen_001). Paket yoksa/bozuksa açık
    ``FileNotFoundError`` / ``ValueError``.
    """
    snap = Path(snapshot_dir)
    if not snap.is_dir():
        raise FileNotFoundError(f"--init-from snapshot dizini bulunamadı: {snap}")
    metrics = _read_json_file(snap / "metrics.json")
    if not isinstance(metrics, dict):
        raise TypeError(
            f"--init-from snapshot paketinde geçerli metrics.json yok: {snap / 'metrics.json'}"
        )
    success = _number(metrics.get("full_success_rate"))
    if success is None:
        success = _number(metrics.get("success_rate"))
    if success is None:
        raise ValueError(
            f"--init-from metrics.json içinde full_success_rate yok: {snap}"
        )
    run_dir = snap.parent
    rows = _flight_rows(run_dir)
    max_g_values = [
        value
        for row in rows
        if (value := _number(row.get("max_g"))) is not None
    ]
    max_g_p99 = _number(metrics.get("max_g_p99"))
    if max_g_p99 is None:
        max_g_p99 = max(max_g_values) if max_g_values else 0.0
    peak = max(max_g_values) if max_g_values else max_g_p99
    return {
        "generation": 0,
        "count": len(rows),
        "seed": 0,
        "success_rate": float(success),
        "partial_success_rate": float(_number(metrics.get("partial_success_rate")) or 0.0),
        "crash_rate": float(_number(metrics.get("crash_rate")) or 0.0),
        "max_g_p99": float(max_g_p99),
        "max_g_peak": float(peak),
        "tailstrike_rate": float(_number(metrics.get("tailstrike_rate")) or 0.0),
        "wall_s": 0.0,
        "run_dir": str(run_dir),
        "snapshot_dir": str(snap),
        "init_from": str(snap),
    }


def _summary_from_record(record: dict[str, Any]) -> dict[str, Any]:
    """Zincir kaydından şampiyon özeti (resume geri kurulumu) üretir."""
    keys = (
        "generation",
        "seed",
        "count",
        "success_rate",
        "partial_success_rate",
        "crash_rate",
        "max_g_p99",
        "max_g_peak",
        "tailstrike_rate",
        "wall_s",
        "run_dir",
        "snapshot_dir",
    )
    summary = {key: record[key] for key in keys if record.get(key) is not None}
    summary.setdefault("generation", int(record.get("generation", 0)))
    summary.setdefault("seed", 0)
    summary.setdefault("count", 0)
    summary.setdefault("wall_s", 0.0)
    return summary


def _rebuild_prefix(
    generations: list[dict[str, Any]],
    epoch_times: list[dict[str, Any]],
) -> dict[str, Any]:
    """Korunacak nesil kayıtları ön ekinden zincir durumunu geri kurar.

    Bozuk/eksik snapshot paketi nedeniyle o nesil ve sonrası baştan
    koşulacaksa, o nesilden ÖNCEKİ durum (şampiyon özeti/skoru/nesli,
    şampiyon zinciri, parmak izleri, morf sayacı, strateji ağırlıkları)
    kayıtlardan türetilir.
    """
    ok_records = [record for record in generations if record.get("status") == _STATUS_OK]
    produced_roots = [
        Path(record["run_dir"])
        for record in ok_records
        if not record.get("init_from") and record.get("run_dir")
    ]
    by_generation = {int(record["generation"]): record for record in ok_records}
    chain: list[_IncumbentStep] = []
    fingerprints: dict[tuple[int, str], int] = {}
    airframes: dict[tuple[int, str], int] = {}
    champion_generation = 0
    strategy_weights: dict[str, float] = {}
    morph_attempt = 0
    for record in ok_records:
        generation = int(record["generation"])
        if record.get("mode") != "evolve":
            chain.append(
                _IncumbentStep(
                    generation,
                    float(record.get("score", 0.0)),
                    Path(record.get("snapshot_dir") or ""),
                )
            )
            champion_generation = generation
            continue
        promotion = record.get("promotion")
        promotion = promotion if isinstance(promotion, dict) else {}
        period = champion_generation
        if promotion.get("decision") == "promoted":
            step_score = float(promotion.get("candidate_score", record.get("score", 0.0)))
            morph_attempt = 0
        else:
            step_score = float(promotion.get("incumbent_score", record.get("score", 0.0)))
            morph_attempt += 1
        new_champion = int(promotion.get("champion_generation", champion_generation))
        champion_record = by_generation.get(new_champion)
        champion_generation = new_champion
        chain.append(
            _IncumbentStep(
                generation,
                step_score,
                Path(champion_record.get("snapshot_dir") or "") if champion_record else Path(""),
            )
        )
        if (
            record.get("duplicate_of") is None
            and record.get("duplicate_airframe_of") is None
        ):
            fingerprint = record.get("definition_fingerprint")
            if isinstance(fingerprint, str) and fingerprint:
                fingerprints[(period, fingerprint)] = generation
            aircraft_fp = record.get("aircraft_fingerprint")
            if isinstance(aircraft_fp, str) and aircraft_fp:
                airframes[(period, aircraft_fp)] = generation
        weights = record.get("strategy_weights")
        if isinstance(weights, dict):
            strategy_weights = {str(key): float(value) for key, value in weights.items()}
    incumbent: dict[str, Any] | None = None
    champion_score = 0.0
    if chain:
        champion_score = float(chain[-1].score)
        champion_record = by_generation.get(champion_generation)
        if champion_record is not None:
            incumbent = _summary_from_record(champion_record)
    errors = [
        {
            "generation": int(record.get("generation", 0)),
            "error_type": record.get("error_type", ""),
            "error": record.get("error", ""),
        }
        for record in generations
        if record.get("status") == _STATUS_ERROR
    ]
    return {
        "produced_roots": produced_roots,
        "incumbent": incumbent,
        "champion_score": champion_score,
        "champion_generation": champion_generation,
        "incumbent_chain": chain,
        "strategy_weights": strategy_weights,
        "evaluated_fingerprints": fingerprints,
        "evaluated_airframes": airframes,
        "morph_attempt": morph_attempt,
        "errors": errors,
        "generations": list(generations),
        "epoch_times": list(epoch_times),
    }


def _json_clone(payload: Any) -> Any:
    """JSON gidiş-dönüşüyle derin kopya (durum dosyası güvenliği)."""
    return json.loads(json.dumps(payload, ensure_ascii=False, default=str))


def _validate_layout(layout: str | None) -> str | None:
    """W11 ``--layout`` aile adını doğrular; ``None`` aynen döner.

    ``airframe.families.FAMILIES`` anahtarları geçerlidir; bilinmeyen ad
    geçerli aile listesiyle Türkçe ``ValueError`` fırlatır. ``layout=None``
    iken aile modülü hiç import edilmez (legacy yollar etkilenmez).
    """
    if layout is None:
        return None
    if not isinstance(layout, str) or not layout.strip():
        raise ValueError(f"layout boş olmayan bir aile adı olmalı: {layout!r}")
    from airframe.families import FAMILIES  # tembel: W11-FAMILIES

    known = sorted(str(name) for name in FAMILIES)
    if layout not in FAMILIES:
        raise ValueError(
            f"bilinmeyen layout: {layout!r}; geçerli aileler: {', '.join(known)}"
        )
    return layout


# --------------------------------------------------------------------- sürücü


def run_generations(
    n_generations: int = DEFAULT_N_GENERATIONS,
    count: int = DEFAULT_COUNT,
    base_seed: int = DEFAULT_BASE_SEED,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    out_root: Path | None = None,
    *,
    early_stop: bool = True,
    base_use_twin: bool = True,
    paired: bool = True,
    resume: bool = False,
    init_from: str | Path | None = None,
    cruise_speedup: float = 1.0,
    layout: str | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Çok-nesilli otomatik koşu zincirini yürütür ve sürücü raporunu döndürür.

    Args:
        n_generations: Toplam nesil sayısı (gen_000 dahil); en az 1.
        count: Nesil başına senaryo (uçuş) sayısı; en az 1.
        base_seed: Gen 0 tohumu; nesil g tohumu ``base_seed + g``.
        max_minutes: Toplam duvar süresi bütçesi (dakika); ``<= 0`` sınırsız.
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini.
        early_stop: ``True`` plateau tavanında erken duruş.
        base_use_twin: ``False`` gen_000'ı fallback modda koşar.
        paired: ``True`` eşleştirilmiş (CRN) değerlendirme.
        resume: ``True`` → ``<root>/run_state.json``'dan ``next_generation``
            itibarıyla devam eder (state yoksa/bozuksa açık hata; state
            parametreleri bu çağrının argümanlarına üstün gelir). Tamamlanmış
            paketlerin snapshot sha'sı doğrulanır; bozuk/eksik nesil baştan
            koşulur. Terminal durumdaki (completed/plateau/base_generation_failed)
            zincirde yeni iş yapmaz, raporu döndürür.
        init_from: Şampiyon snapshot dizini (``.../gen_NNN``): gen_000 taban
            koşusu atlanır, şampiyon bu tanımdır, ilk evrim gen_001'dir.
        cruise_speedup: SEYIR fazı sim-süre sıkıştırma çarpanı (> 0); tüm
            ``run_generation``/``evolve_generation`` çağrılarına geçirilir.
        layout: W11 aile adı (``airframe.families.FAMILIES``; ör.
            ``"flying_wing"``). Verilmişse ve ``init_from`` yoksa gen_000 taban
            tanımı ``families.family_definition(layout, generation=0)``
            sözlüğüdür (rapor/olay ``layout`` alanını taşır; state'e yazılır,
            ``resume=True``'da state'teki ``layout`` bu argümana üstündür).
            ``--layout`` ile ``--init-from`` birlikte verilirse ``init_from``
            kazanır: gen_000 tabanı atlanır, ``layout`` yalnız rapor/olay
            alanı olarak kalır. Bilinmeyen layout açık ``ValueError``.
            ``None`` (varsayılan) → legacy davranış birebir.
        workers: W12 D3 işçi sayısı (``None`` → ``resolve_workers()``: ``EVO_WORKERS``
            ya da ``max(1, cpu − 4)``); tüm ``run_generation``/``evolve_generation``
            çağrılarına geçirilir (açık değer aynen).

    Returns:
        Sürücü raporu (nesil zinciri, hatalar, şampiyon, plateau, durma
        nedeni, süre kayıtları, ``init_from``, ``cruise_speedup``, ``layout``,
        ``strategy="legacy"``, ``score_version="w10-v1"``, yollar).
    """
    if cruise_speedup <= 0 or math.isnan(float(cruise_speedup)):
        raise ValueError(f"cruise_speedup pozitif olmalı (mevcut: {cruise_speedup})")
    resolve_workers(workers)  # açık değer doğrulaması (None → ortam/CPU kuralı)
    layout_value: str | None = None
    if not resume:
        if n_generations < 1:
            raise ValueError(f"n_generations en az 1 olmalı (mevcut: {n_generations})")
        if count < 1:
            raise ValueError(f"count en az 1 olmalı (mevcut: {count})")
        layout_value = _validate_layout(layout)

    root = Path.cwd() if out_root is None else Path(out_root)
    events_path = root / "artifacts" / EVENTS_FILENAME
    state_path = root / RUN_STATE_FILENAME
    epoch_times_path = root / EPOCH_TIMES_FILENAME
    report_path = root / RUN_REPORT_FILENAME
    progress_path = root / PROGRESS_FILENAME
    t0 = time.perf_counter()

    epoch_times: list[dict[str, Any]] = []
    generations: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    produced_roots: list[Path] = []
    ledger_rows: list[GenerationRow] = []
    verdict = plateau_check([])
    stopped_reason = ""
    strategy_weights: dict[str, float] = {}
    incumbent: dict[str, Any] | None = None
    champion_score = 0.0
    champion_generation = -1
    incumbent_chain: list[_IncumbentStep] = []
    evaluated_fingerprints: dict[tuple[int, str], int] = {}
    evaluated_airframes: dict[tuple[int, str], int] = {}
    morph_attempt = 0
    next_generation = 0
    init_from_value: str | None = str(init_from) if init_from is not None else None
    already_finished = False

    if resume:
        state = load_run_state(state_path)
        n_generations = int(state["n_planned"])
        count = int(state["count"])
        base_seed = int(state["base_seed"])
        max_minutes = float(state["max_minutes"])
        early_stop = bool(state["early_stop"])
        base_use_twin = bool(state["base_use_twin"])
        paired = bool(state["paired"])
        cruise_speedup = float(state["cruise_speedup"])
        layout_value = _validate_layout(state.get("layout"))
        init_from_value = state.get("init_from")
        generations = _json_clone(list(state["generations"]))
        errors = _json_clone(list(state["errors"]))
        epoch_times = [
            entry
            for entry in _json_clone(list(state["epoch_times"]))
            if int(entry.get("generation", -1)) < int(state["next_generation"])
        ]
        next_generation = int(state["next_generation"])
        produced_roots = [Path(item) for item in state["produced_roots"]]
        incumbent = _json_clone(state["incumbent"]) if state.get("incumbent") else None
        champion_score = float(state["champion_score"])
        champion_generation = int(state["champion_generation"])
        incumbent_chain = [
            _IncumbentStep(
                int(step["generation"]),
                float(step["score"]),
                Path(step["champion_dir"]),
            )
            for step in state["incumbent_chain"]
        ]
        strategy_weights = {
            str(key): float(value) for key, value in state["strategy_weights"].items()
        }
        evaluated_fingerprints = {
            (int(item["period"]), str(item["fingerprint"])): int(item["generation"])
            for item in state["evaluated_fingerprints"]
        }
        evaluated_airframes = {
            (int(item["period"]), str(item["fingerprint"])): int(item["generation"])
            for item in state["evaluated_airframes"]
        }
        morph_attempt = int(state["morph_attempt"])
        stopped_reason = str(state["stopped_reason"])
        # Tamamlanmış paketlerin snapshot bütünlüğü: ilk bozuk/eksik nesil ve
        # sonrası baştan koşulur (o nesilden önceki durum kayıtlardan kurulur).
        bad_generation: int | None = None
        for record in generations:
            if record.get("status") != _STATUS_OK:
                continue
            if record.get("init_from"):
                continue
            if record.get("screened_out"):
                continue  # W11: uçuşsuz held — doğrulanacak snapshot paketi yok
            snapshot_dir = record.get("snapshot_dir")
            if not snapshot_dir or not snapshot_intact(snapshot_dir):
                bad_generation = int(record["generation"])
                break
        if bad_generation is not None and bad_generation < n_generations:
            kept_records = [
                record
                for record in generations
                if int(record["generation"]) < bad_generation
            ]
            kept_epochs = [
                entry
                for entry in epoch_times
                if int(entry.get("generation", -1)) < bad_generation
            ]
            rebuilt = _rebuild_prefix(kept_records, kept_epochs)
            generations = rebuilt["generations"]
            errors = rebuilt["errors"]
            epoch_times = rebuilt["epoch_times"]
            produced_roots = rebuilt["produced_roots"]
            incumbent = rebuilt["incumbent"]
            champion_score = rebuilt["champion_score"]
            champion_generation = rebuilt["champion_generation"]
            incumbent_chain = rebuilt["incumbent_chain"]
            strategy_weights = rebuilt["strategy_weights"]
            evaluated_fingerprints = rebuilt["evaluated_fingerprints"]
            evaluated_airframes = rebuilt["evaluated_airframes"]
            morph_attempt = rebuilt["morph_attempt"]
            next_generation = int(bad_generation)
            stopped_reason = ""
            print(
                f"[resume] gen_{bad_generation:03d} paketi bozuk/eksik → "
                "o nesil ve sonrası baştan koşulacak",
                flush=True,
            )
        if stopped_reason in _TERMINAL_STOP_REASONS:
            already_finished = True
        else:
            # Terminal olmayan duruş (ör. time_budget) resume'da taze bütçeyle sürer.
            stopped_reason = ""
        verdict = plateau_check(_incumbent_rows(incumbent_chain))
        # Birikimli defter: üretilmiş köklerden bir kez kurulur.
        ledger_rows = _merge_ledger(produced_roots)

    def _write_state() -> None:
        """``run_state.json``'ı atomik yazar (hata zinciri düşürmez)."""
        payload = {
            "schema_version": STATE_SCHEMA_VERSION,
            "n_planned": int(n_generations),
            "count": int(count),
            "base_seed": int(base_seed),
            "paired": bool(paired),
            "early_stop": bool(early_stop),
            "max_minutes": float(max_minutes),
            "base_use_twin": bool(base_use_twin),
            "cruise_speedup": float(cruise_speedup),
            "init_from": init_from_value,
            "layout": layout_value,
            "next_generation": int(next_generation),
            "produced_roots": [str(path) for path in produced_roots],
            "incumbent": _json_clone(incumbent) if incumbent is not None else None,
            "champion_score": float(champion_score),
            "champion_generation": int(champion_generation),
            "incumbent_chain": [
                {
                    "generation": int(step.generation),
                    "score": float(step.score),
                    "champion_dir": str(step.champion_dir),
                }
                for step in incumbent_chain
            ],
            "strategy_weights": {
                str(key): float(value) for key, value in strategy_weights.items()
            },
            "evaluated_fingerprints": [
                {"period": int(period), "fingerprint": fp, "generation": int(gen)}
                for (period, fp), gen in evaluated_fingerprints.items()
            ],
            "evaluated_airframes": [
                {"period": int(period), "fingerprint": fp, "generation": int(gen)}
                for (period, fp), gen in evaluated_airframes.items()
            ],
            "morph_attempt": int(morph_attempt),
            "generations": _json_clone(generations),
            "errors": _json_clone(errors),
            "epoch_times": _json_clone(epoch_times),
            "stopped_reason": str(stopped_reason),
        }
        save_run_state(state_path, payload)

    def _write_progress() -> None:
        """``progress.json``'ı atomik yazar (hata zinciri düşürmez)."""
        payload = _progress_payload(
            epoch_times=epoch_times,
            n_planned=n_generations,
            next_generation=next_generation,
            champion_generation=champion_generation,
            champion_score=champion_score,
            errors=errors,
            root=root,
        )
        atomic_write_json(progress_path, payload)

    def _build_report(wall_total: float) -> dict[str, Any]:
        """Güncel durumdan rapor sözlüğünü kurar (artımlı ve nihai yazım)."""
        completed = sum(1 for row in generations if row["status"] == _STATUS_OK)
        failed = len(errors)
        champion: dict[str, Any] | None = None
        if incumbent is not None:
            champion = {
                "generation": int(champion_generation),
                "score": float(champion_score),
                "snapshot_dir": str(incumbent.get("snapshot_dir") or ""),
            }
        return {
            "strategy": "legacy",
            "score_version": LEGACY_SCORE_VERSION,
            "n_planned": int(n_generations),
            "count": int(count),
            "base_seed": int(base_seed),
            "max_minutes": float(max_minutes),
            "early_stop": bool(early_stop),
            "base_use_twin": bool(base_use_twin),
            "paired": bool(paired),
            "cruise_speedup": float(cruise_speedup),
            "init_from": init_from_value,
            "layout": layout_value,
            "resumed": bool(resume),
            "generations": _json_clone(generations),
            "epoch_times": _json_clone(epoch_times),
            "epoch_times_path": str(epoch_times_path),
            "errors": _json_clone(errors),
            "completed": completed,
            "failed": failed,
            "champion": champion,
            "plateau": _verdict_to_dict(verdict),
            "stopped_reason": stopped_reason,
            "wall_s": wall_total,
            "events_path": str(events_path),
            "report_path": str(report_path),
            "state_path": str(state_path),
            "progress_path": str(progress_path),
        }

    def _write_report() -> None:
        """``run_generations_report.json``'ı artımlı olarak atomik yazar."""
        atomic_write_json(report_path, _build_report(round(time.perf_counter() - t0, 3)))

    def _record_epoch(record: dict[str, Any]) -> None:
        """Bir nesil turunun süresini listeye ekler ve diske yazar."""
        epoch_times.append(record)
        _write_epoch_times(
            epoch_times_path,
            epoch_times,
            n_planned=n_generations,
            total_wall_s=time.perf_counter() - t0,
        )

    def _save_all() -> None:
        """Durum + ilerleme + rapor dosyalarını yazar (epok sonu / hata sonrası)."""
        _write_state()
        _write_progress()
        _write_report()

    # ---- gen_000: zincirin tabanı -----------------------------------------
    if not already_finished and next_generation == 0:
        if init_from_value is not None:
            # Sıcak başlangıç: gen_000 taban koşusu atlanır; şampiyon verilen
            # snapshot tanımıdır (zincirde gen_000, ilk evrim gen_001).
            try:
                init_summary = _init_summary_from_snapshot(init_from_value)
            except (OSError, ValueError, TypeError) as exc:
                raise ValueError(f"--init-from okunamadı: {exc}") from exc
            init_measure = _measure(init_summary["run_dir"], init_summary)
            init_fingerprint = _definition_fingerprint(init_summary["run_dir"])
            incumbent = init_summary
            champion_score = score(init_measure.metrics)
            champion_generation = 0
            incumbent_chain.append(
                _IncumbentStep(0, champion_score, Path(init_summary["snapshot_dir"]))
            )
            verdict = plateau_check(_incumbent_rows(incumbent_chain))
            generations.append(
                _ok_record(
                    init_summary,
                    verdict.status,
                    champion_score,
                    max_g_robust=init_measure.robust,
                    definition_fingerprint=init_fingerprint,
                    max_g_land_p90=init_measure.land_p90,
                    maneuver_g90=init_measure.maneuver,
                    init_from=init_from_value,
                )
            )
            append_event(
                events_path,
                GEN_COMPLETED_EVENT,
                _completed_payload(
                    init_summary,
                    verdict.status,
                    init_measure.robust,
                    init_measure.land_p90,
                    init_measure.maneuver,
                    layout=layout_value,
                ),
            )
            next_generation = 1
            print(
                f"[gen_000] 0.0s init-from: taban atlandı "
                f"şampiyon={init_from_value} skor={champion_score:.4f}",
                flush=True,
            )
            _save_all()
        else:
            gen_t0 = time.perf_counter()
            append_event(
                events_path,
                GEN_STARTED_EVENT,
                _started_payload(0, base_seed, None, count, layout=layout_value),
            )
            base_ok = False
            base: dict[str, Any] = {}
            base_aircraft_def: dict[str, Any] | None = None
            if layout_value is not None:
                # W11 --layout: gen_000 tabanı aile presetinden (tüm v2 bloklar).
                from airframe.families import family_definition  # tembel: W11-FAMILIES

                base_aircraft_def = family_definition(layout_value, generation=0)
            try:
                base_run_kwargs: dict[str, Any] = {
                    "count": count,
                    "seed": base_seed,
                    "out_root": root,
                    "generation": 0,
                    "use_twin_commands": base_use_twin,
                    "cruise_speedup": float(cruise_speedup),
                    "workers": workers,
                }
                if base_aircraft_def is not None:
                    base_run_kwargs["aircraft_def"] = base_aircraft_def
                base = run_generation(**base_run_kwargs)
                base_ok = True
            except Exception as exc:  # noqa: BLE001 — hata rapora yazılır
                generations.append(
                    _error_record(0, base_seed, round(time.perf_counter() - gen_t0, 3), exc)
                )
                errors.append(_error_brief(0, exc))
                stopped_reason = STOP_BASE_FAILED
                append_event(events_path, GEN_FAILED_EVENT, _failed_payload(0, exc))
            base_wall = round(time.perf_counter() - gen_t0, 3)
            base_epoch: dict[str, Any] = {
                "generation": 0,
                "seed": int(base_seed),
                "status": _STATUS_OK if base_ok else _STATUS_ERROR,
                "mode": "base",
                "wall_s": base_wall,
                "use_twin_commands": bool(base_use_twin),
            }
            if base_ok:
                base_epoch["run_wall_s"] = float(base.get("wall_s", 0.0))
            _record_epoch(base_epoch)
            if base_ok and base.get("screened_out"):
                # W11: v2 taban screen kapısında reddedildi (uçuş yok, snapshot
                # yok) — kayıt screened_out olarak tutulur, zincir taban
                # başarısızı olarak kapanır (evrim için şampiyon paketi yok).
                produced_roots.append(Path(base["run_dir"]))
                base_measure = _measure(base["run_dir"], base)
                incumbent = base
                champion_score = 0.0
                champion_generation = 0
                incumbent_chain.append(_IncumbentStep(0, 0.0, Path("")))
                verdict = plateau_check(_incumbent_rows(incumbent_chain))
                base_screen_reasons = [
                    str(reason) for reason in (base.get("screen_reasons") or [])
                ]
                generations.append(
                    _ok_record(
                        base,
                        verdict.status,
                        0.0,
                        max_g_robust=base_measure.robust,
                        screened_out=True,
                        screen_reasons=base_screen_reasons,
                    )
                )
                append_event(
                    events_path,
                    GEN_COMPLETED_EVENT,
                    _completed_payload(base, verdict.status, layout=layout_value),
                )
                append_event(
                    events_path,
                    GEN_SCREENED,
                    _screened_event_payload(0, base, layout=layout_value),
                )
                base_epoch["score"] = 0.0
                base_epoch["champion_generation"] = 0
                base_epoch["screened_out"] = True
                print(
                    _epoch_log_line(
                        generation=0,
                        wall_s=base_wall,
                        run_wall_s=float(base.get("wall_s", 0.0)),
                        paired_wall_s=None,
                        score_value=0.0,
                        champion_generation=0,
                        decision="held(screen)",
                    ),
                    flush=True,
                )
                stopped_reason = STOP_BASE_FAILED
                next_generation = 0
            elif base_ok:
                produced_roots.append(Path(base["run_dir"]))
                ledger_rows.extend(build_ledger(Path(base["run_dir"])))
                base_measure = _measure(base["run_dir"], base)
                base_fingerprint = _definition_fingerprint(base["run_dir"])
                incumbent = base
                champion_score = score(base_measure.metrics)
                champion_generation = 0
                incumbent_chain.append(
                    _IncumbentStep(0, champion_score, Path(base["snapshot_dir"]))
                )
                verdict = plateau_check(_incumbent_rows(incumbent_chain))
                generations.append(
                    _ok_record(
                        base,
                        verdict.status,
                        champion_score,
                        max_g_robust=base_measure.robust,
                        definition_fingerprint=base_fingerprint,
                        aircraft_fingerprint=_aircraft_fingerprint(base["run_dir"]),
                        max_g_land_p90=base_measure.land_p90,
                        maneuver_g90=base_measure.maneuver,
                    )
                )
                append_event(
                    events_path,
                    GEN_COMPLETED_EVENT,
                    _completed_payload(
                        base,
                        verdict.status,
                        base_measure.robust,
                        base_measure.land_p90,
                        base_measure.maneuver,
                        layout=layout_value,
                    ),
                )
                base_epoch["score"] = float(champion_score)
                base_epoch["champion_generation"] = 0
                print(
                    _epoch_log_line(
                        generation=0,
                        wall_s=base_wall,
                        run_wall_s=float(base.get("wall_s", 0.0)),
                        paired_wall_s=None,
                        score_value=champion_score,
                        champion_generation=0,
                    ),
                    flush=True,
                )
                next_generation = 1
            else:
                base_epoch["error"] = generations[-1].get("error", "")
                print(
                    _epoch_log_line(
                        generation=0,
                        wall_s=base_wall,
                        run_wall_s=None,
                        paired_wall_s=None,
                        score_value=None,
                        champion_generation=-1,
                        error=RuntimeError(base_epoch["error"]),
                    ),
                    flush=True,
                )
                next_generation = 0
            _save_all()

    prev_package = (
        Path(incumbent["snapshot_dir"])
        if incumbent is not None and incumbent.get("snapshot_dir")
        else None
    )

    # ---- evrim turları ------------------------------------------------------
    if not already_finished and stopped_reason not in _TERMINAL_STOP_REASONS:
        for generation in range(next_generation, n_generations):
            if max_minutes > 0 and (time.perf_counter() - t0) / 60.0 >= max_minutes:
                stopped_reason = STOP_TIME_BUDGET
                break
            seed = base_seed + generation
            pre_status = plateau_check(_incumbent_rows(incumbent_chain)).status
            strategy_si = _strategy_input(
                incumbent_chain, ledger_rows, pre_status, strategy_weights
            )
            gen_t0 = time.perf_counter()
            append_event(
                events_path,
                GEN_STARTED_EVENT,
                _started_payload(generation, seed, prev_package, count, layout=layout_value),
            )
            paired_summary: dict[str, Any] | None = None
            fingerprint: str | None = None
            aircraft_fp: str | None = None
            duplicate_of: int | None = None
            duplicate_airframe_of: int | None = None
            period_generation = champion_generation
            try:
                summary = evolve_generation(
                    prev_package,
                    count=count,
                    seed=seed,
                    out_root=root,
                    use_gradient=True,
                    strategy_input=strategy_si,
                    target_generation=generation,
                    exploration_round=int(generation) - EXPLORATION_START_GENERATION,
                    morph_round=int(morph_attempt),
                    cruise_speedup=float(cruise_speedup),
                    workers=workers,
                )
                if not summary.get("screened_out"):
                    # W11: screened_out adayda uçuş yok — parmak izi kaydı ve
                    # paired/incumbent/onay koşusu yapılmaz (aşağıda held).
                    fingerprint = _definition_fingerprint(summary["run_dir"])
                    aircraft_fp = _aircraft_fingerprint(summary["run_dir"])
                    duplicate_of = _duplicate_of(
                        evaluated_fingerprints, period_generation, fingerprint
                    )
                    if duplicate_of is None:
                        duplicate_airframe_of = _duplicate_of(
                            evaluated_airframes, period_generation, aircraft_fp
                        )
                    if paired and duplicate_of is None and duplicate_airframe_of is None:
                        assert incumbent is not None
                        paired_summary = _paired_incumbent_summary(
                            incumbent,
                            generation=generation,
                            count=count,
                            seed=seed,
                            root=root,
                            cruise_speedup=float(cruise_speedup),
                            workers=workers,
                        )
            except Exception as exc:  # noqa: BLE001 — zincir şampiyondan sürer
                fail_wall = round(time.perf_counter() - gen_t0, 3)
                generations.append(_error_record(generation, seed, fail_wall, exc))
                errors.append(_error_brief(generation, exc))
                append_event(events_path, GEN_FAILED_EVENT, _failed_payload(generation, exc))
                _record_epoch(
                    {
                        "generation": int(generation),
                        "seed": int(seed),
                        "status": _STATUS_ERROR,
                        "mode": "evolve",
                        "wall_s": fail_wall,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                )
                next_generation = int(generation) + 1
                print(
                    _epoch_log_line(
                        generation=generation,
                        wall_s=fail_wall,
                        run_wall_s=None,
                        paired_wall_s=None,
                        score_value=None,
                        champion_generation=champion_generation,
                        error=exc,
                    ),
                    flush=True,
                )
                _save_all()
                continue

            assert incumbent is not None
            screened_out = bool(summary.get("screened_out"))
            screen_reasons = (
                [str(reason) for reason in (summary.get("screen_reasons") or [])]
                if screened_out
                else []
            )
            if screened_out:
                # W11: screen kapısı retti — uçuş metrikleri yok; güvenli
                # varsayılanlarla (0 skor, boş ölçüm) held kararına gidilir.
                candidate_measure = _Measurement(
                    rows=[],
                    robust=None,
                    land_p90=None,
                    maneuver=None,
                    metrics=dict(summary),
                )
                candidate_score = 0.0
            else:
                candidate_measure = _measure(summary["run_dir"], summary)
                candidate_score = float(score(candidate_measure.metrics))
            paired_now = paired_summary is not None
            paired_measure: _Measurement | None = None
            paired_max_g_p99: float | None = None
            paired_robust: float | None = None
            incumbent_seed: int | None = None
            incumbent_measure: _Measurement | None = None
            info: dict[str, Any] = {
                "se": None,
                "veto_reasons": [],
                "confirm_pools": 0,
                "paired_b": None,
                "paired_c": None,
                "paired_p_value": None,
                "combined_margin": None,
                "combined_se": None,
                "confirm_detail": [],
            }
            if screened_out:
                info["veto_reasons"] = [VETO_SCREEN]
                info["screen_reasons"] = screen_reasons
                decision = PromotionDecision(
                    decision=HOLD,
                    candidate_score=0.0,
                    incumbent_score=float(champion_score),
                    margin=-float(champion_score),
                    threshold=PROMOTION_MARGIN,
                    note=(
                        "screen kapısı reddetti: aday uçuş yapılmadan HOLD "
                        f"({'; '.join(screen_reasons) or '-'}); şampiyon korunur"
                    ),
                    se=None,
                    veto_reasons=(VETO_SCREEN,),
                    gray=False,
                )
            elif duplicate_of is not None:
                decision = _duplicate_decision(
                    candidate_score, champion_score, duplicate_of, period_generation
                )
                incumbent_measure = _measure(incumbent["run_dir"], incumbent)
            elif duplicate_airframe_of is not None:
                decision = _duplicate_airframe_decision(
                    candidate_score,
                    champion_score,
                    duplicate_airframe_of,
                    period_generation,
                )
                incumbent_measure = _measure(incumbent["run_dir"], incumbent)
            elif paired_now:
                assert paired_summary is not None
                paired_measure = _measure(paired_summary["run_dir"], paired_summary)
                paired_max_g_p99 = float(paired_summary["max_g_p99"])
                paired_robust = paired_measure.robust
                incumbent_seed = int(seed)
                decision, info = _decide_paired(
                    candidate_measure.metrics,
                    candidate_measure.rows,
                    paired_measure.metrics,
                    paired_measure.rows,
                    generation=generation,
                    count=count,
                    base_seed=base_seed,
                    root=root,
                    summary=summary,
                    incumbent=incumbent,
                    cruise_speedup=float(cruise_speedup),
                    workers=workers,
                )
                incumbent_measure = paired_measure
            else:
                incumbent_measure = _measure(incumbent["run_dir"], incumbent)
                paired_max_g_p99 = float(incumbent["max_g_p99"])
                paired_robust = incumbent_measure.robust
                decision = decide_promotion(
                    candidate_measure.metrics, incumbent_measure.metrics
                )

            if decision.promoted:
                incumbent = summary
                champion_score = float(decision.candidate_score)
                champion_generation = int(generation)
                morph_attempt = 0
            else:
                morph_attempt += 1
                if paired_now or decision.veto_reasons or decision.gray:
                    champion_score = float(decision.incumbent_score)
            if (
                duplicate_of is None
                and duplicate_airframe_of is None
                and fingerprint is not None
            ):
                evaluated_fingerprints[(period_generation, fingerprint)] = int(generation)
                if aircraft_fp is not None:
                    evaluated_airframes[(period_generation, aircraft_fp)] = int(generation)
            prev_package = Path(incumbent["snapshot_dir"])
            incumbent_chain.append(
                _IncumbentStep(generation, champion_score, Path(incumbent["snapshot_dir"]))
            )
            verdict = plateau_check(_incumbent_rows(incumbent_chain))

            audit_score: float | None = None
            audit_error: str | None = None
            if decision.promoted:
                audit_score, audit_error = _run_audit(
                    incumbent,
                    generation=generation,
                    base_seed=base_seed,
                    root=root,
                    cruise_speedup=float(cruise_speedup),
                    workers=workers,
                )

            promotion_block = _promotion_block(
                decision,
                champion_generation,
                paired=paired_now,
                incumbent_seed=incumbent_seed,
                candidate_max_g_p99=float(summary["max_g_p99"]),
                candidate_max_g_robust=candidate_measure.robust,
                incumbent_max_g_p99=paired_max_g_p99,
                incumbent_max_g_robust=paired_robust,
                duplicate_of=duplicate_of,
                duplicate_airframe_of=duplicate_airframe_of,
                definition_fingerprint=fingerprint,
                aircraft_fingerprint=aircraft_fp,
                se=info.get("se"),
                veto_reasons=info.get("veto_reasons"),
                gray=bool(getattr(decision, "gray", False)),
                confirm_pools=int(info.get("confirm_pools", 0)),
                paired_b=info.get("paired_b"),
                paired_c=info.get("paired_c"),
                paired_p_value=info.get("paired_p_value"),
                max_g_land_p90=candidate_measure.land_p90,
                maneuver_g90=candidate_measure.maneuver,
                combined_margin=info.get("combined_margin"),
                combined_se=info.get("combined_se"),
                confirm_detail=info.get("confirm_detail"),
                audit_score=audit_score,
                audit_error=audit_error,
                screened_out=True if screened_out else None,
                screen_reasons=screen_reasons if screened_out else None,
            )
            generations.append(
                _ok_record(
                    summary,
                    verdict.status,
                    candidate_score,
                    promotion_block,
                    max_g_robust=candidate_measure.robust,
                    paired=paired_now,
                    paired_incumbent_score=float(decision.incumbent_score),
                    paired_max_g_p99=paired_max_g_p99,
                    paired_max_g_robust=paired_robust,
                    incumbent_seed=incumbent_seed,
                    duplicate_of=duplicate_of,
                    duplicate_airframe_of=duplicate_airframe_of,
                    definition_fingerprint=fingerprint,
                    aircraft_fingerprint=aircraft_fp,
                    max_g_land_p90=candidate_measure.land_p90,
                    maneuver_g90=candidate_measure.maneuver,
                    incumbent_max_g_land_p90=(
                        incumbent_measure.land_p90 if incumbent_measure is not None else None
                    ),
                    incumbent_maneuver_g90=(
                        incumbent_measure.maneuver if incumbent_measure is not None else None
                    ),
                    audit_score=audit_score,
                    screened_out=True if screened_out else None,
                    screen_reasons=screen_reasons if screened_out else None,
                )
            )
            append_event(
                events_path,
                GEN_COMPLETED_EVENT,
                _completed_payload(
                    summary,
                    verdict.status,
                    candidate_measure.robust,
                    candidate_measure.land_p90,
                    candidate_measure.maneuver,
                    layout=layout_value,
                ),
            )
            append_event(
                events_path,
                PROMOTION_EVENT,
                _promotion_payload(
                    generation,
                    decision,
                    champion_generation,
                    paired=paired_now,
                    incumbent_seed=incumbent_seed,
                    candidate_max_g_p99=float(summary["max_g_p99"]),
                    candidate_max_g_robust=candidate_measure.robust,
                    incumbent_max_g_p99=paired_max_g_p99,
                    incumbent_max_g_robust=paired_robust,
                    duplicate_of=duplicate_of,
                    duplicate_airframe_of=duplicate_airframe_of,
                    se=info.get("se"),
                    veto_reasons=info.get("veto_reasons"),
                    gray=bool(getattr(decision, "gray", False)),
                    confirm_pools=int(info.get("confirm_pools", 0)),
                    paired_b=info.get("paired_b"),
                    paired_c=info.get("paired_c"),
                    paired_p_value=info.get("paired_p_value"),
                    max_g_land_p90=candidate_measure.land_p90,
                    maneuver_g90=candidate_measure.maneuver,
                    audit_score=audit_score,
                    screened_out=True if screened_out else None,
                    screen_reasons=screen_reasons if screened_out else None,
                ),
            )
            if screened_out:
                append_event(
                    events_path,
                    GEN_SCREENED,
                    _screened_event_payload(generation, summary, layout=layout_value),
                )
            strategy_block = summary.get("strategy")
            if isinstance(strategy_block, dict) and strategy_block.get("action_weights"):
                strategy_weights = {
                    str(target): float(weight)
                    for target, weight in strategy_block["action_weights"].items()
                }
            produced_roots.append(Path(summary["run_dir"]))
            ledger_rows.extend(build_ledger(Path(summary["run_dir"])))
            turn_wall = round(time.perf_counter() - gen_t0, 3)
            epoch_record = {
                "generation": int(generation),
                "seed": int(seed),
                "status": _STATUS_OK,
                "mode": "evolve",
                "wall_s": turn_wall,
                "run_wall_s": float(summary.get("wall_s", 0.0)),
                "score": float(candidate_score),
                "decision": decision.decision,
                "champion_generation": int(champion_generation),
                "champion_score": float(champion_score),
            }
            if paired_summary is not None:
                epoch_record["paired"] = True
                epoch_record["paired_wall_s"] = float(paired_summary.get("wall_s", 0.0))
            else:
                epoch_record["paired"] = False
            if duplicate_of is not None:
                epoch_record["duplicate_of"] = int(duplicate_of)
            if duplicate_airframe_of is not None:
                epoch_record["duplicate_airframe_of"] = int(duplicate_airframe_of)
            gradient_epoch_wall = summary.get("gradient_wall_s")
            if gradient_epoch_wall is not None:
                epoch_record["gradient_wall_s"] = float(gradient_epoch_wall)
            if audit_score is not None:
                epoch_record["audit_score"] = float(audit_score)
            if screened_out:
                epoch_record["screened_out"] = True
            _record_epoch(epoch_record)
            next_generation = int(generation) + 1
            print(
                _epoch_log_line(
                    generation=generation,
                    wall_s=turn_wall,
                    run_wall_s=float(summary.get("wall_s", 0.0)),
                    paired_wall_s=(
                        float(paired_summary.get("wall_s", 0.0))
                        if paired_summary is not None
                        else None
                    ),
                    score_value=candidate_score,
                    champion_generation=champion_generation,
                    decision=decision.decision,
                    gray=bool(getattr(decision, "gray", False)),
                    duplicate_of=duplicate_of,
                    duplicate_airframe_of=duplicate_airframe_of,
                ),
                flush=True,
            )
            _save_all()
            stagnant_used = (
                int(strategy_block.get("stagnant_rounds", 0))
                if isinstance(strategy_block, dict)
                else 0
            )
            if (
                early_stop
                and verdict.detected is True
                and stagnant_used >= BOOST_TOP_STAGNANT
            ):
                stopped_reason = STOP_PLATEAU
                break

    # ---- kapanış -------------------------------------------------------------
    if not already_finished:
        if stopped_reason == "":
            stopped_reason = STOP_COMPLETED
            if early_stop and verdict.detected is True:
                stopped_reason = STOP_PLATEAU
        next_generation = min(max(int(next_generation), 0), int(n_generations))
        wall_total = round(time.perf_counter() - t0, 3)
        report = _build_report(wall_total)
        complete_payload: dict[str, str] = {
            "n_planned": str(n_generations),
            "completed": str(report["completed"]),
            "failed": str(report["failed"]),
            "stopped_reason": stopped_reason,
            "plateau_status": verdict.status,
            "total_wall_s": f"{wall_total:.2f}",
        }
        if layout_value is not None:
            complete_payload["layout"] = str(layout_value)
        champion = report.get("champion")
        if isinstance(champion, dict):
            complete_payload["champion_generation"] = f"{int(champion['generation']):03d}"
            complete_payload["champion_score"] = f"{float(champion['score']):.6f}"
        append_event(events_path, MULTIGEN_COMPLETE_EVENT, complete_payload)
        _write_state()
        _write_progress()
        _write_epoch_times(
            epoch_times_path,
            epoch_times,
            n_planned=n_generations,
            total_wall_s=wall_total,
        )
        atomic_write_json(report_path, report)
        return report

    # Terminal durumdaki zincirin resume'u: yeni iş yok, rapor yeniden yazılır.
    wall_total = round(time.perf_counter() - t0, 3)
    report = _build_report(wall_total)
    atomic_write_json(report_path, report)
    return report
