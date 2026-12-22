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
  (tam başarı ×1.0 + yarı başarı ×0.5 + G ters/G cezası ×0.2 + tailstrike
  cezası ×0.2 yalnız oran > 0 iken; aday şampiyonu en az %0.01 pp fazla
  geçmelidir — tie breaker). Aday eşiği aşarsa şampiyon değişir
  (``promoted``); aşamazsa aday REDDEDİLİR ve sonraki tur ŞAMPİYON
  tanımından TEKRAR türetilir (``held``; tekrar-sarma — son tanımdan değil),
  gerileme zincire taşınmaz. Her turun kararı ``promotion`` olayına ve
  zincir kaydının ``score`` / ``promotion`` alanlarına yazılır; tur
  numarası (paket/dizin/tohum) deneme sırasıdır, şampiyon soyu
  ``source_generation`` ile izlenir.
* **Eşleştirilmiş (aynı havuz) değerlendirme — CRN (W9-B3)** — W8'de her
  tur farklı tohum havuzuyla koşuyordu (``seed = base_seed + g``): aday ve
  şampiyon hiç aynı havuzda kıyaslanmıyordu. Artık her evrim turunda aday
  ``evolve_generation`` ile üretilip aynı havuzda koşulduktan sonra
  iktidardaki şampiyon AYNI havuzda (aynı ``seed``, aynı ``count``, aynı
  ``use_twin_commands=True``) ``run_generation`` ile yeniden koşulur; şampiyon
  tanımı kendi run dizinindeki ``aircraft_def.json`` / ``autopilot_def.json``
  / ``profile.json`` izlerinden yüklenir. Çıktı ayrı köke yazılır:
  ``<out_root>/incumbent_eval/artifacts/genN_run/`` — adayın ``genN_run``
  paketi ve timelapse kökleri kirlenmez. Karar
  ``decide_promotion(aday, şampiyon_aynı_havuz)`` ile verilir; HOLD'da bile
  iktidardaki şampiyonun skoru taze eşleştirilmiş koşudan gelir
  (``champion_score``). Eşleştirilmiş koşu tur süresine (``wall_s``) ve
  ``max_minutes`` yumuşak bütçesine dâhildir. ``paired=False``
  (CLI ``--no-paired``) eski eşleştirilmemiş davranışı geri getirir.
* **Sağlam G (W9-B3)** — ``max_g_p99`` n=20'de sıralı dizinin maksimumudur
  (``ceil(0.99·19) = 19``); tek uç uçuş tüm G bileşenini belirlerdi. Terfi,
  plateau ve kayıt skorlarında her iki tarafın ``flight_summaries.json``
  ``max_g`` değerlerinden üst-2 ortalaması (``selection.robust_max_g``)
  hesaplanır ve ölçüm sözlüğüne ``max_g_robust`` olarak konur; ``score``
  ``max_g_robust`` varsa onu, yoksa geriye uyumla ``max_g_p99``'ı kullanır.
  Rapor ve olayda iki G değeri de (p99 + sağlam) görünür.
* **Tekrar tespiti (W9-B3)** — her adayın tanım parmak izi
  (``aircraft_def`` + ``autopilot_def`` + profil; ``generation``/``name``/
  ``aircraft_id`` gibi üst verilerden bağımsız kanonik sha256) hesaplanır.
  Aynı şampiyon nesline (dönem anahtarı = şampiyon nesli) karşı daha önce
  değerlendirilmiş bir tanımla birebir aynıysa o tur eşleştirilmiş uçuş
  YAPMADAN ``held`` kaydedilir (``promotion.decision="held"``,
  ``promotion.duplicate_of=<önceki generation>``, kayıtta ``duplicate_of``,
  açık ``note``); ``stopped_reason`` bundan etkilenmez, plateau zincirinde
  tur durgun tur olarak sayılır. Aynı tanım farklı şampiyon döneminde tekrar
  oluşursa yeni değerlendirme sayılır (dönem anahtarı = şampiyon nesli).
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

Tohum politikası: her evrim turu kendi senaryo havuzu tohumuyla koşar
(``seed = base_seed + generation``); aynı tur içinde aday ve şampiyon AYNI
havuzda eşleştirilir (CRN), ancak ardışık turların havuzları farklıdır —
turlar arası şampiyon skoru kıyası (plateau zinciri) bu yüzden hâlâ havuz
gürültüsünü taşır (dürüstlük notu).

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

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, NamedTuple

from metrics.strategy import EXPLORATION_START_GENERATION, StrategyInput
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
    HOLD,
    PROMOTION_MARGIN,
    PromotionDecision,
    decide_promotion,
    robust_max_g,
    score,
)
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
    "INCUMBENT_EVAL_DIRNAME",
    "INCUMBENT_EVAL_ERROR_LABEL",
    "INCUMBENT_EVAL_FAILED_EVENT",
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

INCUMBENT_EVAL_DIRNAME = "incumbent_eval"
#: Eşleştirilmiş şampiyon koşularının ayrı çıktı kökü: her evrim turunda
#: şampiyon adayla AYNI havuzda ``<out_root>/incumbent_eval/artifacts/genN_run``
#: altına koşulur; adayın ``artifacts/genN_run`` paketi ve timelapse kökleri
#: kirlenmez.

INCUMBENT_EVAL_FAILED_EVENT = "incumbent_eval_failed"
#: Eşleştirilmiş şampiyon koşumu hata verirse ``incumbent_eval/gen_events.jsonl``
#: günlüğüne yazılan olay adı (aday koşumunun olaylarına karışmaz).

INCUMBENT_EVAL_ERROR_LABEL = "Eşleştirilmiş şampiyon koşumu"
#: Eşleştirilmiş koşum hatalarında ``RuntimeError`` mesaj öneki (Türkçe).

_FINGERPRINT_METADATA: dict[str, tuple[str, ...]] = {
    "aircraft_def": ("aircraft_id", "generation"),
    "autopilot_def": ("name", "generation"),
}
#: Tanım parmak izinden dışlanan üst veri alanları (dedup W9-B3): aynı
#: fiziksel/kontrol tanımı farklı nesil kimliği/otopilot adıyla üretilse de
#: parmak izi aynı kalır; ``generation``/``name``/``aircraft_id`` yalnız
#: paket etiketidir (W8'de gen_002–gen_014 birebir aynı tanımı taşıyordu).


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


def _completed_payload(
    summary: dict[str, Any],
    plateau_status: str,
    max_g_robust: float | None = None,
) -> dict[str, str]:
    """``gen_completed`` olay yükünü kurar; evrim turunda aksiyon özeti ekler."""
    payload = {
        "generation": f"{int(summary['generation']):03d}",
        "success_rate": f"{float(summary['success_rate']):.4f}",
        "max_g_p99": f"{float(summary['max_g_p99']):.3f}",
        "wall_s": f"{float(summary['wall_s']):.2f}",
        "snapshot": str(summary["snapshot_dir"]),
        "plateau": plateau_status,
    }
    if max_g_robust is not None:  # W9-B3: sağlam G (üst-2 ort.) raporda ayrı
        payload["max_g_robust"] = f"{float(max_g_robust):.3f}"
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
    *,
    max_g_robust: float | None = None,
    paired: bool | None = None,
    paired_incumbent_score: float | None = None,
    paired_max_g_p99: float | None = None,
    paired_max_g_robust: float | None = None,
    incumbent_seed: int | None = None,
    duplicate_of: int | None = None,
    definition_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Başarılı neslin zincir kaydını üretir (oranlar + G + şampiyon skoru).

    Mevcut anahtarlar korunur (geriye uyum). W9-B3 ek alanları: adayın
    ``score``'u kendi ham bileşik skorudur (eşleştirilmiş havuzda ölçülür);
    ``paired_incumbent_score`` karşılaştırmadaki şampiyon skorudur (eşleştirilmiş
    koşudan, ``paired=False`` ise şampiyonun kendi son ölçümünden); sağlam G
    ``max_g_robust`` yanında mevcut ``max_g_p99`` korunur; eşleştirilmiş
    şampiyonun G değerleri ``paired_incumbent_max_g_p99`` /
    ``paired_incumbent_max_g_robust`` alanlarındadır; ``duplicate_of``
    tekrar tespitinde önceki turun neslidir.

    Args:
        summary: Koşum/evrim özeti (``run_generation``/``evolve_generation``).
        plateau_status: Şampiyon zinciri üzerinden verilmiş plateau durumu.
        score_value: Bu neslin (adayın) bileşik skoru (``selection.score``).
        promotion: Evrim turlarında promosyon karar bloğu; taban nesilde
            ``None`` (taban hiç kıyaslanmaz, şampiyon doğar).
        max_g_robust: Adayın sağlam G göstergesi (üst-2 ortalaması) ya da None.
        paired: Evrim turunda eşleştirilmiş değerlendirme yapıldı mı (taban
            nesilde ``None`` → alan yazılmaz).
        paired_incumbent_score: Karardaki şampiyon skoru (eşleştirilmiş koşu
            ya da eşleştirilmemiş modda şampiyonun kendi ölçümü).
        paired_max_g_p99: Eşleştirilmiş şampiyonun p99 G değeri.
        paired_max_g_robust: Eşleştirilmiş şampiyonun sağlam G göstergesi.
        incumbent_seed: Eşleştirilmiş koşunun tohumu (``paired=True`` iken).
        duplicate_of: Aday tanımı tekrar ise önceki değerlendirme nesli.
        definition_fingerprint: Aday tanımının kanonik sha256 parmak izi.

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
    if max_g_robust is not None:
        record["max_g_robust"] = float(max_g_robust)
    if definition_fingerprint is not None:
        record["definition_fingerprint"] = definition_fingerprint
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
    definition_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Promosyon kararının zincir kaydı bloğunu üretir (karar + skorlar).

    Mevcut anahtarlar korunur; W9-B3 ek alanları: ``paired`` (bu tur
    eşleştirilmiş değerlendirme yapıldı mı), ``incumbent_seed`` (eşleştirilmiş
    koşunun tohumu; tekrar turunda ``None``), aday/şampiyonun p99 + sağlam G
    değerleri, tekrar turunda ``duplicate_of`` ve ``definition_fingerprint``.

    Args:
        decision: ``decide_promotion`` kararı.
        champion_generation: Karar SONRASINDA iktidardaki şampiyon nesli.
        paired: Eşleştirilmiş (aynı havuz) değerlendirme yapıldı mı.
        incumbent_seed: Eşleştirilmiş koşunun tohumu (yoksa ``None``).
        candidate_max_g_p99: Adayın p99 G değeri.
        candidate_max_g_robust: Adayın sağlam G göstergesi (üst-2 ort.).
        incumbent_max_g_p99: Eşleştirilmiş şampiyonun p99 G değeri.
        incumbent_max_g_robust: Eşleştirilmiş şampiyonun sağlam G göstergesi.
        duplicate_of: Aday tanımı tekrar ise önceki değerlendirme nesli.
        definition_fingerprint: Aday tanımının kanonik sha256 parmak izi.

    Returns:
        ``score``/``promotion`` alanlarına gömülecek sözlük.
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
    if definition_fingerprint is not None:
        block["definition_fingerprint"] = definition_fingerprint
    return block


def _fmt_optional(value: float | None, spec: str) -> str:
    """İsteğe bağlı sayıyı biçimler; ``None`` için kısa çizgi döner."""
    return "-" if value is None else format(float(value), spec)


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
    }
    if duplicate_of is not None:
        payload["duplicate_of"] = f"{int(duplicate_of):03d}"
    return payload


def _read_json_file(path: Path) -> Any | None:
    """JSON dosyasını okur; yoksa/bozuksa ``None`` döner (dedup/güvenli okuma)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _strip_metadata(payload: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Tanım sözlüğünden üst veri (kimlik/nesil/ad) alanlarını çıkarır."""
    return {key: value for key, value in payload.items() if key not in keys}


def _definition_fingerprint(run_dir: str | Path) -> str | None:
    """Aday tanımının kanonik sha256 parmak izini hesaplar (W9-B3 dedup).

    Parmak izi ``aircraft_def.json`` + ``autopilot_def.json`` + (varsa)
    ``profile.json`` fazlarından üretilir; ``aircraft_id``/``generation``/
    ``name`` gibi üst veriler çıkarılır (aynı fiziksel/kontrol tanımı farklı
    nesil etiketiyle üretilse de aynı izi verir). Kanonik JSON
    (``sort_keys=True``, ayraçsız) üzerinden sha256 alınır. Zorunlu tanım
    dosyaları yoksa/bozuksa ``None`` döner — kanıtlanamayan eşitlik tekrar
    sayılmaz (muhafazakâr: yeni değerlendirme).

    Args:
        run_dir: Adayın koşum dizini (``artifacts/genN_run``).

    Returns:
        64 karakter sha256 hex ya da ``None`` (parmak izi çıkarılamadı).
    """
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


def _duplicate_of(
    evaluated: dict[tuple[int, str], int],
    champion_generation: int,
    fingerprint: str | None,
) -> int | None:
    """Aynı şampiyon döneminde (şampiyon nesli) daha önce değerlendirilmiş mi?

    Dönem anahtarı şampiyon neslidir: aynı tanım farklı şampiyona karşı
    (ör. gen_014'ten sonra) yeniden ortaya çıkarsa yeni değerlendirme sayılır.
    """
    if fingerprint is None:
        return None
    return evaluated.get((int(champion_generation), fingerprint))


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
) -> dict[str, Any]:
    """İktidardaki şampiyonu adayla AYNI havuzda yeniden koşar (CRN).

    Şampiyonun tanımı kendi run dizinindeki ``aircraft_def.json`` /
    ``autopilot_def.json`` / ``profile.json`` izlerinden yüklenir; çıktı ayrı
    köke (``<root>/incumbent_eval/artifacts/genN_run``) yazılır — adayın
    paketi ve timelapse kökleri kirlenmez. Aynı ``seed``/``count`` ve
    ``use_twin_commands=True`` (evrim adayıyla aynı mod) kullanılır.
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
        complete_event=None,  # eşleştirilmiş koşu sürücü olaylarına karışmaz
        failed_event=INCUMBENT_EVAL_FAILED_EVENT,
        error_label=INCUMBENT_EVAL_ERROR_LABEL,
    )


def _duplicate_decision(
    candidate_score: float,
    incumbent_score: float,
    duplicate_of: int,
    champion_generation: int,
) -> PromotionDecision:
    """Tekrar tespitinin kararı: eşleştirilmiş uçuş yok, şampiyon korunur."""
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
    paired: bool = True,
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

    W9-B3 karar kalitesi (üç mekanizma):

    * **Eşleştirilmiş değerlendirme (CRN, ``paired=True``)** — her evrim
      turunda aday aynı ``seed``/``count`` havuzunda koşulduktan sonra
      iktidardaki şampiyon AYNI havuzda ``run_generation`` ile
      ``<out_root>/incumbent_eval/artifacts/genN_run`` altına koşulur
      (şampiyon tanımı kendi run dizinindeki iz dosyalarından yüklenir);
      karar ``decide_promotion(aday, şampiyon_aynı_havuz)`` ile verilir.
      HOLD'da şampiyonun skoru taze eşleştirilmiş koşudan gelir
      (``champion_score``); şampiyonun kendi paketi (snapshot yolu) değişmez.
      Eşleştirilmiş koşu tur süresine (``wall_s``) ve ``max_minutes``
      yumuşak bütçesine dâhildir. ``paired=False`` (CLI ``--no-paired``)
      eski eşleştirilmemiş davranışı geri getirir.
    * **Sağlam G** — aday ve eşleştirilmiş şampiyonun
      ``flight_summaries.json`` ``max_g`` değerlerinden üst-2 ortalaması
      (``selection.robust_max_g``) hesaplanır, ölçüm sözlüğüne
      ``max_g_robust`` konur; ``score`` bunu kullanır (yoksa ``max_g_p99``).
      P99 ve sağlam G rapor/olayda ayrı ayrı görünür.
    * **Tekrar tespiti** — aday tanımının kanonik sha256 parmak izi
      (``aircraft_def`` + ``autopilot_def`` + profil; üst veriler hariç)
      aynı şampiyon nesline (dönem anahtarı) karşı daha önce
      değerlendirilmişse tur eşleştirilmiş uçuş yapmadan ``held`` kaydedilir
      (``promotion.duplicate_of``); şampiyon dönemi değişince aynı tanım
      yeni değerlendirmedir.

    Args:
        n_generations: Toplam nesil sayısı (gen_000 dahil); en az 1.
        count: Nesil başına senaryo (uçuş) sayısı; en az 1.
        base_seed: Gen 0 tohumu; nesil g tohumu ``base_seed + g``.
        max_minutes: Toplam duvar süresi bütçesi (dakika); yumuşak sınır —
            denetim nesil sınırlarında yapılır, koşan nesil kesilmez.
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Nesiller
            ``<out_root>/artifacts/genN_run/`` altına, eşleştirilmiş şampiyon
            koşuları ``<out_root>/incumbent_eval/artifacts/genN_run/`` altına,
            olay günlüğü ``<out_root>/artifacts/gen_events.jsonl`` yoluna
            yazılır.
        early_stop: ``True`` (varsayılan) plateau tavanında erken duruş;
            ``False`` tüm planlanan nesilleri koşar.
        base_use_twin: ``False`` gen_000'ı fallback modda koşar
            (``--base-fallback``); evrilmiş/eşleştirilmiş koşular twin-real.
        paired: ``True`` (varsayılan) eşleştirilmiş (aynı havuz/CRN)
            değerlendirme; ``False`` eski eşleştirilmemiş kıyaslama.

    Returns:
        Sürücü raporu: ``n_planned`` / ``count`` / ``base_seed`` /
        ``max_minutes`` / ``early_stop`` / ``base_use_twin`` / ``paired``,
        nesil başına ``generations`` zinciri (``success_rate``,
        ``max_g_p99``, ``max_g_robust``, ``max_g_peak``, ``tailstrike_rate``,
        adayın kendi bileşik skoru ``score``, ``wall_s``, plateau durumu;
        evrim turlarında ``paired``, ``paired_incumbent_score``,
        ``paired_incumbent_max_g_p99``/``paired_incumbent_max_g_robust``,
        ``incumbent_seed``, ``duplicate_of``, ``definition_fingerprint``,
        aksiyon sayıları, ``gradient_wall_s``, adaptif strateji alanları
        ``strategy_boost``/``strategy_stagnant``/``strategy_rescale``
        /``strategy_rescaled`` ve ``promotion`` karar bloğu — eşleştirilmiş
        skorlar, ``paired``, ``incumbent_seed``, iki tarafın p99 + sağlam G
        değerleri, ``duplicate_of``), ``errors`` hata listesi, ``completed``
        / ``failed`` sayıları, final ``champion`` bloğu (``generation``/
        ``score`` — taban patladıysa ``None``), son ``plateau`` kararı
        (şampiyon zinciri üzerinden), ``stopped_reason`` (``completed`` |
        ``plateau`` | ``time_budget`` | ``base_generation_failed``), toplam
        ``wall_s`` ve ``events_path``. Taban nesil dışında bir hata koşumu
        durdurmaz; rapor dürüst kalır.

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
    # W9-B3 tekrar tespiti: ``(şampiyon nesli, tanım parmak izi) → ilk
    # değerlendirme turu``. Dönem anahtarı şampiyon neslidir; şampiyon
    # değişince aynı tanım yeniden ortaya çıksa bile yeni değerlendirmedir.
    evaluated_fingerprints: dict[tuple[int, str], int] = {}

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
        # bileşik kuraldan gelir (selection.score; A5 seçim kuralı). W9-B3:
        # sağlam G (üst-2 ort.) ölçüme eklenir; flight_summaries yoksa
        # selection geriye uyumla p99'a düşer.
        base_robust = _robust_g_from_run_dir(base["run_dir"])
        base_fingerprint = _definition_fingerprint(base["run_dir"])
        incumbent = base
        champion_score = score(_with_robust_g(base, base_robust))
        champion_generation = 0
        incumbent_chain.append(
            _IncumbentStep(0, champion_score, Path(base["snapshot_dir"]))
        )
        prev_package = Path(base["snapshot_dir"])
        verdict = plateau_check(_incumbent_rows(incumbent_chain))
        generations.append(
            _ok_record(
                base,
                verdict.status,
                champion_score,
                max_g_robust=base_robust,
                definition_fingerprint=base_fingerprint,
            )
        )
        append_event(
            events_path,
            GEN_COMPLETED_EVENT,
            _completed_payload(base, verdict.status, base_robust),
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
            paired_summary: dict[str, Any] | None = None
            fingerprint: str | None = None
            duplicate_of: int | None = None
            period_generation = champion_generation
            try:
                summary = evolve_generation(
                    prev_package,
                    count=count,
                    seed=seed,
                    out_root=root,
                    use_gradient=True,  # kanat hedefi varsa optimize_wing bacağı devrede
                    strategy_input=strategy_si,
                    target_generation=generation,
                    # W9 keşif rotasyonu: gen_002'den itibaren her turda
                    # havuzdan sıradaki canlı hedef (slot = nesil − 2).
                    exploration_round=int(generation) - EXPLORATION_START_GENERATION,
                )
                # W9-B3 tekrar tespiti: aday tanımının kanonik parmak izi.
                # Aynı şampiyon döneminde daha önce değerlendirilmiş tanım
                # ise eşleştirilmiş uçuş yapılmaz (aşağıda held kaydı).
                fingerprint = _definition_fingerprint(summary["run_dir"])
                duplicate_of = _duplicate_of(
                    evaluated_fingerprints, period_generation, fingerprint
                )
                if paired and duplicate_of is None:
                    # W9-B3 eşleştirilmiş değerlendirme (CRN): şampiyon aynı
                    # seed/count/twin-real havuzunda ayrı kökte yeniden koşulur;
                    # süre tur süresine (wall_s) dâhildir.
                    paired_summary = _paired_incumbent_summary(
                        incumbent,
                        generation=generation,
                        count=count,
                        seed=seed,
                        root=root,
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
            if paired_summary is not None:
                epoch_record["paired"] = True
                epoch_record["paired_wall_s"] = float(paired_summary.get("wall_s", 0.0))
            else:
                epoch_record["paired"] = False
            if duplicate_of is not None:
                epoch_record["duplicate_of"] = int(duplicate_of)
            gradient_epoch_wall = summary.get("gradient_wall_s")
            if gradient_epoch_wall is not None:
                epoch_record["gradient_wall_s"] = float(gradient_epoch_wall)
            _record_epoch(epoch_record)
            produced_roots.append(Path(summary["run_dir"]))
            # A5 şampiyon kuralı: aday bileşik skorla şampiyona kıyaslanır.
            # W9-B3: G istatistiği sağlam üst-2 ortalamasıdır (flight_summaries
            # yoksa selection geriye uyumla p99'a düşer).
            candidate_robust = _robust_g_from_run_dir(summary["run_dir"])
            candidate_metrics = _with_robust_g(summary, candidate_robust)
            candidate_max_g_p99 = float(summary["max_g_p99"])
            paired_now = paired_summary is not None
            paired_max_g_p99: float | None = None
            paired_robust: float | None = None
            incumbent_seed: int | None = None
            if duplicate_of is not None:
                # Tekrar tespiti: aday tanımı aynı şampiyona karşı daha önce
                # değerlendirildi → eşleştirilmiş uçuş yok, held kaydı.
                candidate_score = score(candidate_metrics)
                decision = _duplicate_decision(
                    candidate_score, champion_score, duplicate_of, period_generation
                )
            elif paired_now:
                assert paired_summary is not None
                paired_robust = _robust_g_from_run_dir(paired_summary["run_dir"])
                paired_metrics = _with_robust_g(paired_summary, paired_robust)
                paired_max_g_p99 = float(paired_summary["max_g_p99"])
                incumbent_seed = int(seed)
                decision = decide_promotion(candidate_metrics, paired_metrics)
                candidate_score = decision.candidate_score
                if decision.promoted:
                    # Şampiyon değişir: sonraki tur aday paketinden türetilir.
                    incumbent = summary
                    champion_score = candidate_score
                    champion_generation = generation
                else:
                    # HOLD: şampiyon tanımı KALIR; skoru taze eşleştirilmiş
                    # koşudan gelir (champion_score = aynı-havuz skoru).
                    champion_score = decision.incumbent_score
                if fingerprint is not None:
                    evaluated_fingerprints[(period_generation, fingerprint)] = generation
            else:
                # --no-paired: eski (eşleştirilmemiş) davranış; şampiyonun
                # kendi son ölçümüyle kıyaslanır. Sağlam G yine uygulanır.
                incumbent_robust = _robust_g_from_run_dir(incumbent["run_dir"])
                incumbent_metrics = _with_robust_g(incumbent, incumbent_robust)
                paired_max_g_p99 = float(incumbent["max_g_p99"])
                paired_robust = incumbent_robust
                decision = decide_promotion(candidate_metrics, incumbent_metrics)
                candidate_score = decision.candidate_score
                if decision.promoted:
                    incumbent = summary
                    champion_score = candidate_score
                    champion_generation = generation
                if fingerprint is not None:
                    evaluated_fingerprints[(period_generation, fingerprint)] = generation
            # HOLD'da şampiyon KALIR: ``prev_package`` şampiyon paketinde
            # kalır → sonraki tur şampiyon tanımından TEKRAR türetilir
            # (tekrar-sarma; son reddedilen tanımdan değil).
            prev_package = Path(incumbent["snapshot_dir"])
            incumbent_chain.append(
                _IncumbentStep(generation, champion_score, Path(incumbent["snapshot_dir"]))
            )
            verdict = plateau_check(_incumbent_rows(incumbent_chain))
            promotion_block = _promotion_block(
                decision,
                champion_generation,
                paired=paired_now,
                incumbent_seed=incumbent_seed,
                candidate_max_g_p99=candidate_max_g_p99,
                candidate_max_g_robust=candidate_robust,
                incumbent_max_g_p99=paired_max_g_p99,
                incumbent_max_g_robust=paired_robust,
                duplicate_of=duplicate_of,
                definition_fingerprint=fingerprint,
            )
            generations.append(
                _ok_record(
                    summary,
                    verdict.status,
                    candidate_score,
                    promotion_block,
                    max_g_robust=candidate_robust,
                    paired=paired_now,
                    paired_incumbent_score=decision.incumbent_score,
                    paired_max_g_p99=paired_max_g_p99,
                    paired_max_g_robust=paired_robust,
                    incumbent_seed=incumbent_seed,
                    duplicate_of=duplicate_of,
                    definition_fingerprint=fingerprint,
                )
            )
            append_event(
                events_path,
                GEN_COMPLETED_EVENT,
                _completed_payload(summary, verdict.status, candidate_robust),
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
                    candidate_max_g_p99=candidate_max_g_p99,
                    candidate_max_g_robust=candidate_robust,
                    incumbent_max_g_p99=paired_max_g_p99,
                    incumbent_max_g_robust=paired_robust,
                    duplicate_of=duplicate_of,
                ),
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
        "paired": bool(paired),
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
