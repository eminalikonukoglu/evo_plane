"""A1 — Çok-nesilli otomatik koşu sürücüsü (plan.md §8, §11 Faz 3).

Gece koşusunun kalbi: ``run_generations``, Gen 0 taban çizgisinden başlayan
nesil zincirini TEK çağrıda koşar::

    gen_000 (run_generation) → döngü: evolve_generation(son sağlam paket) →
    build_ledger → plateau_check → durgunlukta A7 boost merdiveni →
    tavan adımdan sonra da durgunsa ERKEN DUR

Durma ve şampiyon kuralları:

* **Şampiyon/seçim kuralı (plan.md §14.2 A5 maddesi)** — zincir "son nesil"
  tanımını DOĞRUSAL taşımaz (gerileme koruması yoktu): gen_000 taban
  şampiyonla başlar; her evrim turunun adayı
  ``orchestrator.selection.decide_promotion`` ile bileşik skorla kıyaslanır
  (tam başarı ×1.0 + yarı başarı ×0.5 + ``max_g_p99`` ters/G cezası ×0.3 +
  ``tailstrike_rate`` ters ×0.2; aday şampiyonu en az %0.01 pp fazla
  geçmelidir — tie breaker). Aday eşiği aşarsa şampiyon değişir
  (``promoted``); aşamazsa aday REDDEDİLİR ve sonraki tur ŞAMPİYON
  tanımından TEKRAR türetilir (``held``; tekrar-sarma — son tanımdan değil),
  gerileme zincire taşınmaz. Her turun kararı ``promotion`` olayına ve
  zincir kaydının ``score`` / ``promotion`` alanlarına yazılır; tur
  numarası (paket/dizin/tohum) deneme sırasıdır, şampiyon soyu
  ``source_generation`` ile izlenir.
* **Plateau** (plan.md §2 karar 17, A7 bağlantısıyla) — son
  ``PLATEAU_WINDOW`` (3) turda iktidardaki şampiyonun bileşik skoru
  (``orchestrator.selection.score``) net iyileşmesi
  ``PLATEAU_THRESHOLD_PCT`` (%0.05 pp) eşiğinin altında/eşitte olduğunda
  plateau kararı VERİLİR ama zinciri ANINDA durdurmaz: A7 boost merdiveni
  (×2/×3/×4) adım komşuluğunu büyütüp plateau kırma şansını kullanır.
  Zincir yalnız merdiven TAVANI (×4 = ≥3 ardışık durgun tur) çalıştıktan
  sonra da durgunluk sürerse erken durur; plan tükendiğinde durgunluk hâlâ
  sürüyorsa kapanış nedeni yine ``plateau``'dur. Karar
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

Gradyan kanat bacağı zincirde AKTİFTİR: ``evolve_generation`` varsayılanı
``use_gradient=True`` olduğundan kanat hedefi (``wing.area``) taşıyan her
evrim turu A2 ``optimize_wing`` (bütçe 20 iter) koşar; nesil başına ek
maliyet zincir kaydının ``gradient_wall_s`` alanında ayrıca raporlanır.

A7 adaptif strateji zincirde AKTİFTİR: her evrim turu öncesi ``StrategyInput``
(zincirin tam oran/max_g geçmişi + plateau kararı + önceki turun etkin
ağırlıkları) kurulur; boost merdiveni durgunlukta adımları büyütür ve her
turun ``strategy_applied`` olayı + zincir kaydındaki ``strategy_boost``
alanı kanıttır. Tam geçmiş beslendiği için merdivenin ×4 tavanı (≥3 ardışık
durgun tur) ≥5-nesilli zincirde ulaşılabilirdir; plateau kararı A7'de en az
×2'yi garanti eder ve plateau artık anında duruş değil, merdivenin
tetikleyicisidir.

Sürücü yalnızca orkestra şefidir: A2/A4/A5/A7/A8 kodları değiştirilmez,
yalnızca import edilir (plan.md §14.2 tek yazar kuralı). Olay günlüğü
``<out_root>/gen_events.jsonl``: sürücü katmanı ``gen_started`` /
``gen_completed`` / ``gen_failed`` / ``multigen_complete`` satırları ekler;
koşum katmanının kendi olayları (``gen0_run_complete``, ``gen_evolved``,
``gen_evolve_failed`` ...) aynen sürer.

Kod sahipliği: A1 (plan.md §14.2) — ``orchestrator/`` dışına KOD yazılmaz.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, NamedTuple

from metrics.strategy import StrategyInput
from orchestrator.run0 import evolve_generation, gradient_line, run_generation
from orchestrator.selection import PromotionDecision, decide_promotion, score
from orchestrator.state import EVENTS_FILENAME, append_event
from snapshots.ledger import (
    GenerationRow,
    PlateauVerdict,
    build_ledger,
    plateau_check,
)

__all__ = [
    "BOOST_TOP_STAGNANT",
    "DEFAULT_BASE_SEED",
    "DEFAULT_COUNT",
    "DEFAULT_MAX_MINUTES",
    "DEFAULT_N_GENERATIONS",
    "GEN_COMPLETED_EVENT",
    "GEN_FAILED_EVENT",
    "GEN_STARTED_EVENT",
    "MULTIGEN_COMPLETE_EVENT",
    "PROMOTION_EVENT",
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
#: Sürücünün kapanış olayı: plan/sonuç sayıları + durma nedeni + plateau +
#: final şampiyon (nesil + skor).

PROMOTION_EVENT = "promotion"
#: Şampiyon karar olayı (A5 seçim kuralı): karar (``promoted``/``held``),
#: aday/şampiyon bileşik skorları, fark, eşik ve yeni şampiyon nesli.
#: Zincir kaydının ``score``/``promotion`` alanlarıyla aynı kanıttır.

STOP_COMPLETED = "completed"
#: Durma nedeni: planlanan tüm nesiller koşuldu.

STOP_PLATEAU = "plateau"
#: Durma nedeni: plateau kararına RAĞMEN boost merdiveni tavanında (×4) da
#: durgunluk sürdü → erken duruş; ya da plan tükendi ve durgunluk hâlâ
#: sürüyor (plan.md §2 karar 17, A7 bağlantısı).

STOP_TIME_BUDGET = "time_budget"
#: Durma nedeni: toplam süre bütçesi doldu → kibar duruş.

STOP_BASE_FAILED = "base_generation_failed"
#: Durma nedeni: gen_000 patladı; zincir kurulamadı (evrim kaynağı yok).

BOOST_TOP_STAGNANT = 3
#: A7 boost merdiveninin tavan eşiği: bir evrim turu ``stagnant_rounds >= 3``
#: ile (boost ×4 = ``metrics.strategy.BOOST_CEILING``) koştuktan sonra da
#: plateau kararı sürüyorsa zincir erken durur ("tavanında da durgunlukta
#: dur"). Daha küçük durgunlukta zincir DEVAM EDER: merdiven adım
#: komşuluğunu büyütüp plateau kırma şansını kullanır — anında duruş,
#: adaptif yanıtı boğar (18 Aralık gece koşusunun dürüst bulgusu). Sayı
#: multigen'de tekrarlanmaz: eşik A7 ``boost_factor`` merdiveninin tavan
#: turuyla (≥3 → ×4) birebir eşleşir.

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
    gradient = summary.get("gradient_optimizer")
    if isinstance(gradient, dict):  # gradyan bacağı bu turda devredeydi
        payload["gradient"] = gradient_line(gradient)
    strategy = summary.get("strategy")
    if isinstance(strategy, dict):  # A7 adaptif strateji bu turda devredeydi
        payload["strategy"] = (
            f"boost ×{float(strategy['boost_factor']):.1f} "
            f"(durgun {int(strategy['stagnant_rounds'])} tur, "
            f"{int(strategy['rescaled_actions'])} ağırlık yeniden ölçeklendi)"
        )
    return payload


def _failed_payload(generation: int, exc: Exception) -> dict[str, str]:
    """``gen_failed`` olay yükünü kurar (hata türü + Türkçe mesaj)."""
    return {
        "generation": f"{generation:03d}",
        "error_type": type(exc).__name__,
        "error": str(exc),
    }


def _ok_record(
    summary: dict[str, Any],
    plateau_status: str,
    score_value: float,
    promotion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Başarılı neslin zincir kaydını üretir (oranlar + G + şampiyon skoru).

    Args:
        summary: Koşum/evrim özeti (``run_generation``/``evolve_generation``).
        plateau_status: Şampiyon zinciri üzerinden verilmiş plateau durumu.
        score_value: Bu neslin bileşik şampiyon skoru (``selection.score``).
        promotion: Evrim turlarında promosyon karar bloğu; taban nesilde
            ``None`` (taban hiç kıyaslanmaz, şampiyon doğar).

    Returns:
        Zincir kaydı sözlüğü.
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
        "snapshot_dir": str(summary["snapshot_dir"]),
        "plateau_status": plateau_status,
    }
    if promotion is not None:
        record["promotion"] = promotion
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
    if gradient_wall is not None:  # gradyan bacağının zincire eklediği süre
        record["gradient_wall_s"] = float(gradient_wall)
    strategy = summary.get("strategy")
    if isinstance(strategy, dict):  # A7 adaptif strateji bu turda devredeydi
        record["strategy_boost"] = float(strategy["boost_factor"])
        record["strategy_stagnant"] = int(strategy["stagnant_rounds"])
        record["strategy_rescale"] = float(strategy["rescale_factor"])
        record["strategy_rescaled"] = int(strategy["rescaled_actions"])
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


class _IncumbentStep(NamedTuple):
    """Şampiyon zincirinin bir adımı (A5 seçim kuralının tur başına izi).

    Attributes:
        generation: Tur (deneme) numarası; zincir ekseni budur.
        score: O turun SONUNDA iktidardaki şampiyonun bileşik skoru
            (``orchestrator.selection.score``; 0..1).
        champion_dir: İktidardaki şampiyonun snapshot paket dizini.
    """

    generation: int
    score: float
    champion_dir: Path


def _incumbent_rows(chain: list[_IncumbentStep]) -> list[GenerationRow]:
    """Şampiyon zincirini plateau kararına defter satırı görünümüne çevirir.

    ``plateau_check`` (A8) kararı satırların ``success_rate`` alanını okur;
    şampiyon zincirinde bu alana bileşik SKOR yazılır (her turun sonundaki
    iktidardaki şampiyonun skoru — plan A5 maddesi: plateau artık son X
    neslin ham oranı değil, şampiyon zincirinin skoru üzerinden değerlenir).
    Satırlar sentetiktir: ``run_dir`` o turun şampiyon paketini gösterir,
    ``note`` kanıtı etiketler; bütünlük/metrics alanları boştur (karar
    yalnız skora bakar — varsayım yok).

    Args:
        chain: ``run_generations``'ın tur sırasıyla tuttuğu şampiyon adımları.

    Returns:
        ``plateau_check``'e doğrudan verilebilir ``GenerationRow`` listesi.
    """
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
    decision: PromotionDecision, champion_generation: int
) -> dict[str, Any]:
    """Promosyon kararının zincir kaydı bloğunu üretir (karar + skorlar).

    Args:
        decision: ``decide_promotion`` kararı.
        champion_generation: Karar SONRASINDA iktidardaki şampiyon nesli.

    Returns:
        ``score``/``promotion`` alanlarına gömülecek sözlük.
    """
    return {
        "decision": decision.decision,
        "candidate_score": decision.candidate_score,
        "incumbent_score": decision.incumbent_score,
        "margin": decision.margin,
        "threshold": decision.threshold,
        "champion_generation": int(champion_generation),
        "note": decision.note,
    }


def _promotion_payload(
    generation: int, decision: PromotionDecision, champion_generation: int
) -> dict[str, str]:
    """``promotion`` olay yükünü kurar (değerler metin; JSONL güvenliği)."""
    return {
        "generation": f"{generation:03d}",
        "decision": decision.decision,
        "candidate_score": f"{decision.candidate_score:.6f}",
        "incumbent_score": f"{decision.incumbent_score:.6f}",
        "margin": f"{decision.margin:+.6f}",
        "threshold": f"{decision.threshold:.6f}",
        "champion_generation": f"{champion_generation:03d}",
        "note": decision.note,
    }


def _merge_ledger(roots: list[Path]) -> list[GenerationRow]:
    """Bu koşumun ürettiği run köklerinin defter satırlarını birleştirir.

    Yalnızca bu sürücünün başarılı tamamladığı nesillerin kökleri taranır:
    A7 ``StrategyInput``'un tam ölçüm geçmişi (oranlar, ``max_g``) BU koşumun
    zincirinden gelir; eski turlardan kalan paketler karara karışmaz (defterin
    dürüst aynası zincir başına kurulur). Plateau KARARI ise artık bu defterin
    ham oranlarından değil, şampiyon zincirinin bileşik skorlarından verilir
    (``_incumbent_rows``; plan A5 maddesi).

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


def _strategy_input(
    rows: list[GenerationRow],
    plateau_state: str,
    memory: dict[str, float],
) -> StrategyInput:
    """Evrim turu öncesi A7 strateji girdisini kurar (defter + plateau + hafıza).

    ``recent_success_rates`` / ``recent_max_g``: bu zincirin geçerli
    nesillerinin TAM geçmişi (eskiden yeniye; ``None`` satırlar atlanır —
    varsayım yok). Tam geçmiş, boost merdiveninin ×4 tavanına (≥3 ardışık
    durgun tur) ulaşabilsin diye gereklidir; plateau penceresi (3 nesil)
    yalnız ``plateau_state`` kararında kullanılır.

    ``current_action_weights``: önceki turun ETKİN ağırlıkları (zincir
    hafızası; durgunlukta ``adapt_actions`` boost temeli olarak okunur,
    iyileşmede yok sayılır ve tabloya geri adım olur; ilk turda boş).

    Args:
        rows: Zincirin ürettiği nesillerin defter satırları (artan sıralı).
        plateau_state: Şampiyon zinciri üzerinden verilmiş ``plateau_check``
            durumu (``plateau``/``evolving``/``insufficient`` —
            ``_incumbent_rows`` skorları) — StrategyInput'a aynen geçer;
            boost kararı A7 merdiveninindir (çağıran özel durum eklemez).
        memory: Önceki turun etkin ağırlık sözlüğü (``action_weights``).

    Returns:
        ``adapt_actions``'a verilecek ``StrategyInput``.

    Raises:
        ValueError: ``plateau_state`` bilinmiyorsa (A7 doğrulaması).
    """
    return StrategyInput(
        recent_success_rates=tuple(
            row.success_rate for row in rows if row.success_rate is not None
        ),
        recent_max_g=tuple(
            row.max_g_p99 for row in rows if row.max_g_p99 is not None
        ),
        plateau_state=plateau_state,
        current_action_weights=dict(memory),
    )


EPOCH_TIMES_FILENAME = "epoch_times.json"
#: Nesil (epok) süre kaydı: ``<out_root>/epoch_times.json`` — her nesil
#: tamamlandıkça güncellenir (``epochs[i]["wall_s"]`` = o turun toplam duvar
#: süresi; ``total_wall_s`` = zincir başlangıcından bu yana geçen süre).

RUN_REPORT_FILENAME = "run_generations_report.json"
#: Tam zincir raporu (``run_generations`` dönüşünün JSON'u): nesil kayıtları,
#: şampiyon, plateau, durma nedeni, süre kayıtları. Zincir bitince yazılır.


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
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(tmp, path)
    except OSError:
        return  # süre kaydı yazılamazsa zincir kendi hata katmanıyla sürer


def run_generations(
    n_generations: int = DEFAULT_N_GENERATIONS,
    count: int = DEFAULT_COUNT,
    base_seed: int = DEFAULT_BASE_SEED,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    out_root: Path | None = None,
    *,
    early_stop: bool = True,
    base_use_twin: bool = True,
) -> dict[str, Any]:
    """Çok-nesilli otomatik koşu zincirini yürütür ve sürücü raporunu döndürür.

    Akış (plan.md §8 gece koşusu): gen_000 ``run_generation`` ile koşulur;
    ardından her turda ``evolve_generation(son sağlam paket)`` yeni nesli
    üretir, üretilen köklerden ``build_ledger`` ile defter kurulur ve
    ``plateau_check`` karar verir: plateau kararı zinciri ANINDA durdurmaz —
    A7 boost merdiveni devreye girer; yalnız tavan adımdan (×4) sonra da
    durgunluk sürerse ERKEN DURAR, süre bütçesi aşılmışsa YENİ nesil
    başlatılmaz, bir nesil patlarsa zincir son sağlam paketten SÜRER.
    Evrim turları twin real moddadır
    (``evolve_generation`` varsayılanı; kazanç aksiyonları uçuşu değiştirir).

    A7 adaptif strateji (``metrics.strategy`` import edilir, değiştirilmez):
    her evrim çağrısından ÖNCE defter + şampiyon zinciri ``plateau_check``
    kararı + zincir hafızası (önceki turun etkin ağırlıkları) ile
    ``StrategyInput`` kurulur; ``recommend``'ın statik tablo ağırlıkları
    ``adapt_actions`` ile override edilir — durgun tur sayısına göre boost
    merdiveni (×1/×2/×3/×4 tavan), iniş baskınlığında landing-lehine/
    seyir-aleyhine eğim. Her turun uyarlaması ``strategy_applied`` olayına
    ve zincir kaydının boost alanlarına yazılır; tur çıktısı bir sonraki
    turun hafızası olur (durgunlukta adım büyür, iyileşmede tabloya geri
    adım).

    Şampiyon/seçim kuralı (``orchestrator.selection`` import edilir,
    değiştirilmez; plan A5 maddesi): zincir başında şampiyon gen_000'dır
    (taban). Her evrim turunun adayı bileşik skorla şampiyona kıyaslanır;
    aday şampiyonu tie-breaker eşiğinden (%0.01 pp) fazla geçiyorsa şampiyon
    değişir (``promoted``) ve zincir aday paketinden sürer; geçemiyorsa aday
    reddedilir (``held``) ve sonraki tur ŞAMPİYON tanımından TEKRAR
    türetilir (tekrar-sarma — son reddedilen tanımdan değil; reddedilen
    adayın kanıt paketi üstüne yazılmaz, her tur unique ``gen_M`` paketine
    yazar). Plateau kararı ham nesil zinciri yerine ŞAMPİYON zinciri
    üzerinden verilir: son ``PLATEAU_WINDOW`` turdaki iktidardaki şampiyon
    skorlarının net iyileşmesi eşik altındaysa plateau (A7 merdiveni
    tetiklenir; tavan ×4'ten sonra da durgunsa erken duruş). Her turun
    kararı ``promotion`` olayına ve zincir kayıtlarının ``score`` /
    ``promotion`` alanlarına yazılır.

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
        ``max_g_p99``, ``max_g_peak``, ``tailstrike_rate``, bileşik ``score``,
        ``wall_s``, plateau durumu; evrim turlarında aksiyon sayıları,
        ``gradient_wall_s``, adaptif strateji alanları
        ``strategy_boost``/``strategy_stagnant``/``strategy_rescale``
        /``strategy_rescaled`` ve ``promotion`` karar bloğu), ``errors`` hata
        listesi, ``completed`` / ``failed`` sayıları, final ``champion``
        bloğu (``generation``/``score`` — taban patladıysa ``None``), son
        ``plateau`` kararı (şampiyon zinciri üzerinden), ``stopped_reason``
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
    events_path = root / "artifacts" / EVENTS_FILENAME
    t0 = time.perf_counter()

    epoch_times: list[dict[str, Any]] = []
    epoch_times_path = root / EPOCH_TIMES_FILENAME
    report_path = root / RUN_REPORT_FILENAME

    def _record_epoch(record: dict[str, Any]) -> None:
        """Bir nesil turunun süresini listeye ekler ve diske yazar (her turda)."""
        epoch_times.append(record)
        _write_epoch_times(
            epoch_times_path,
            epoch_times,
            n_planned=n_generations,
            total_wall_s=time.perf_counter() - t0,
        )

    generations: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    produced_roots: list[Path] = []
    verdict = plateau_check([])  # nötr başlangıç: yetersiz veri, karar yok
    stopped_reason = STOP_COMPLETED
    strategy_weights: dict[str, float] = {}
    # A7 zincir hafızası: önceki turun ETKİN ağırlıkları (adapt_actions
    # çıktısındaki action_weights); ilk evrim turunda boş — tablo ağırlıkları
    # boost temeli olur (varsayım yok).

    # A5 şampiyon zinciri: ``incumbent`` iktidardaki şampiyonun koşum
    # özetidir (başlangıç None; taban koşumu şampiyonu doğurur).
    # ``incumbent_chain`` her turun sonundaki şampiyon durumunu tutar
    # (tur numarası, şampiyon skoru, şampiyon paketi) — plateau kararı bu
    # zincirin SKORLARI üzerinden verilir, ham oranlardan değil.
    incumbent: dict[str, Any] | None = None
    champion_score = 0.0
    champion_generation = -1
    incumbent_chain: list[_IncumbentStep] = []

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
        base = run_generation(
            count=count,
            seed=base_seed,
            out_root=root,
            generation=0,
            use_twin_commands=base_use_twin,
        )
        base_ok = True
    except Exception as exc:  # noqa: BLE001 — hata rapora yazılır; olay katmanı yazdı
        generations.append(
            _error_record(0, base_seed, round(time.perf_counter() - gen_t0, 3), exc)
        )
        errors.append(_error_brief(0, exc))
        stopped_reason = STOP_BASE_FAILED
        append_event(events_path, GEN_FAILED_EVENT, _failed_payload(0, exc))

    base_epoch: dict[str, Any] = {
        "generation": 0,
        "seed": int(base_seed),
        "status": _STATUS_OK if base_ok else _STATUS_ERROR,
        "mode": "base",
        "wall_s": round(time.perf_counter() - gen_t0, 3),
        "use_twin_commands": bool(base_use_twin),
    }
    if base_ok:
        base_epoch["run_wall_s"] = float(base.get("wall_s", 0.0))
    _record_epoch(base_epoch)

    if base_ok:
        produced_roots.append(Path(base["run_dir"]))
        # Şampiyon zinciri başlar: taban (gen_000) ilk şampiyondur; skoru
        # bileşik kuraldan gelir (selection.score; A5 seçim kuralı).
        incumbent = base
        champion_score = score(base)
        champion_generation = 0
        incumbent_chain.append(
            _IncumbentStep(0, champion_score, Path(base["snapshot_dir"]))
        )
        prev_package = Path(base["snapshot_dir"])
        verdict = plateau_check(_incumbent_rows(incumbent_chain))
        generations.append(_ok_record(base, verdict.status, champion_score))
        append_event(
            events_path, GEN_COMPLETED_EVENT, _completed_payload(base, verdict.status)
        )

        # ---- evrim turları: şampiyon → aday → karar → (tekrar-)sarma ------
        for generation in range(1, n_generations):
            elapsed_min = (time.perf_counter() - t0) / 60.0
            if elapsed_min >= max_minutes:
                stopped_reason = STOP_TIME_BUDGET
                break
            seed = base_seed + generation
            # A7 adaptif strateji: her evrim çağrısından ÖNCE defter + şampiyon
            # zinciri plateau kararı + zincir hafızası → StrategyInput; boost
            # kararı A7 merdivenindir (insufficient/evolving'de oranlar
            # yönetir, plateau'da merdiven otoritatiftir — çağıran eklemez).
            pre_rows = _merge_ledger(produced_roots)
            strategy_si = _strategy_input(
                pre_rows,
                plateau_check(_incumbent_rows(incumbent_chain)).status,
                strategy_weights,
            )
            gen_t0 = time.perf_counter()
            append_event(
                events_path,
                GEN_STARTED_EVENT,
                _started_payload(generation, seed, prev_package, count),
            )
            try:
                summary = evolve_generation(
                    prev_package,
                    count=count,
                    seed=seed,
                    out_root=root,
                    use_gradient=True,  # kanat hedefi varsa optimize_wing bacağı devrede
                    strategy_input=strategy_si,
                    target_generation=generation,
                )
            except Exception as exc:  # noqa: BLE001 — zincir şampiyondan sürer
                generations.append(
                    _error_record(
                        generation, seed, round(time.perf_counter() - gen_t0, 3), exc
                    )
                )
                errors.append(_error_brief(generation, exc))
                append_event(events_path, GEN_FAILED_EVENT, _failed_payload(generation, exc))
                _record_epoch(
                    {
                        "generation": int(generation),
                        "seed": int(seed),
                        "status": _STATUS_ERROR,
                        "mode": "evolve",
                        "wall_s": round(time.perf_counter() - gen_t0, 3),
                    }
                )
                continue
            epoch_record: dict[str, Any] = {
                "generation": int(generation),
                "seed": int(seed),
                "status": _STATUS_OK,
                "mode": "evolve",
                "wall_s": round(time.perf_counter() - gen_t0, 3),
                "run_wall_s": float(summary.get("wall_s", 0.0)),
            }
            gradient_epoch_wall = summary.get("gradient_wall_s")
            if gradient_epoch_wall is not None:
                epoch_record["gradient_wall_s"] = float(gradient_epoch_wall)
            _record_epoch(epoch_record)
            produced_roots.append(Path(summary["run_dir"]))
            # A5 şampiyon kuralı: aday bileşik skorla şampiyona kıyaslanır.
            candidate_score = score(summary)
            decision = decide_promotion(summary, incumbent)
            if decision.promoted:
                # Şampiyon değişir: sonraki tur aday paketinden türetilir.
                incumbent = summary
                champion_score = candidate_score
                champion_generation = generation
            # HOLD'da şampiyon KALIR: ``prev_package`` şampiyon paketinde
            # kalır → sonraki tur şampiyon tanımından TEKRAR türetilir
            # (tekrar-sarma; son reddedilen tanımdan değil).
            prev_package = Path(incumbent["snapshot_dir"])
            incumbent_chain.append(
                _IncumbentStep(generation, champion_score, Path(incumbent["snapshot_dir"]))
            )
            verdict = plateau_check(_incumbent_rows(incumbent_chain))
            generations.append(
                _ok_record(
                    summary,
                    verdict.status,
                    candidate_score,
                    _promotion_block(decision, champion_generation),
                )
            )
            append_event(
                events_path,
                GEN_COMPLETED_EVENT,
                _completed_payload(summary, verdict.status),
            )
            append_event(
                events_path,
                PROMOTION_EVENT,
                _promotion_payload(generation, decision, champion_generation),
            )
            # Zincir hafızası: bu turun ETKİN ağırlıkları sonraki turun
            # current_action_weights'i olur (durgunlukta boost birikir,
            # iyileşmede tabloya geri adım — A7 semantiği).
            strategy_block = summary.get("strategy")
            if isinstance(strategy_block, dict) and strategy_block.get("action_weights"):
                strategy_weights = {
                    str(target): float(weight)
                    for target, weight in strategy_block["action_weights"].items()
                }
            # Plateau kararı zinciri ANINDA durdurmaz (A7 bağlantısı): boost
            # merdiveni adım komşuluğunu büyüterek şansını kullanır. Yalnız
            # tavan adımdan (×4 = ≥3 durgun tur) sonra da durgunluk sürerse
            # erken dur — daha yukarıda dur; plateau kırılırsa (başarı ↑)
            # normal akış sürer ve merdiven geri adım yapar.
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

    if early_stop and stopped_reason == STOP_COMPLETED and verdict.detected is True:
        # Plan tükendi ama durgunluk sürüyor: kapanış nedeni dürüstçe
        # plateau (merdiven tavana ulaşamadıysa bile son durum plateau).
        stopped_reason = STOP_PLATEAU

    completed = sum(1 for row in generations if row["status"] == _STATUS_OK)
    failed = len(errors)
    wall_total = round(time.perf_counter() - t0, 3)
    champion: dict[str, Any] | None = None
    if incumbent is not None:  # taban patladıysa şampiyon da yoktur (dürüst rapor)
        champion = {
            "generation": int(champion_generation),
            "score": float(champion_score),
            "snapshot_dir": str(incumbent["snapshot_dir"]),
        }
    complete_payload: dict[str, str] = {
        "n_planned": str(n_generations),
        "completed": str(completed),
        "failed": str(failed),
        "stopped_reason": stopped_reason,
        "plateau_status": verdict.status,
        "total_wall_s": f"{wall_total:.2f}",
    }
    if champion is not None:
        complete_payload["champion_generation"] = f"{champion['generation']:03d}"
        complete_payload["champion_score"] = f"{champion['score']:.6f}"
    append_event(events_path, MULTIGEN_COMPLETE_EVENT, complete_payload)
    report: dict[str, Any] = {
        "n_planned": int(n_generations),
        "count": int(count),
        "base_seed": int(base_seed),
        "max_minutes": float(max_minutes),
        "early_stop": bool(early_stop),
        "base_use_twin": bool(base_use_twin),
        "generations": generations,
        "epoch_times": epoch_times,
        "epoch_times_path": str(epoch_times_path),
        "errors": errors,
        "completed": completed,
        "failed": failed,
        "champion": champion,
        "plateau": _verdict_to_dict(verdict),
        "stopped_reason": stopped_reason,
        "wall_s": wall_total,
        "events_path": str(events_path),
        "report_path": str(report_path),
    }
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass  # rapor dosyası yazılamazsa dönüş sözlüğü yine tamdır
    return report
