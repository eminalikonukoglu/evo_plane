"""A1 — Şampiyon/seçim kuralı (plan.md §14.2 A5 maddesi; §2 karar 16).

Gece zinciri daha önce evrim tanımını DOĞRUSAL taşıyordu: her turun çıktısı,
turun başarısına bakmaksızın sonraki turun kaynağı oluyordu. Bir evrim turu
gerilettiğinde (daha düşük başarı, daha yüksek G) gerileme sonraki turların
tabanı olmaya DEVAM EDİYORDU — zincirde geri dönme mekânı ve şampiyon kavramı
yoktu. Bu modül zincire şampiyon (champion) kuralını ekler:

* ``CompositeScore`` — dört ölçümü (tam başarı, yarı başarı, G, tailstrike)
  tek bir 0..1 bileşik skorda birleştiren donmuş veri sınıfı.
* ``score`` — ölçüm sözlüğünü bileşik skora indirger (mono yukarı: daha
  yüksek görev başarısı → daha yüksek skor; daha yüksek G/tailstrike → daha
  düşük skor).
* ``classify_promotion`` / ``decide_promotion`` — aday/şampiyon skorlarını
  kıyaslar; güvenlik vetosu, anlamlılık eşiği (``z·SE``) ve gri bölge onayıyla
  ``promoted`` / ``held`` / ``gray`` kararı üretir. ``PromotionDecision``
  şampiyon değişimini ``PROMOTE`` / ``HOLD`` üzerinden taşır.
* ``second_highest`` — geçerli (≥ 0, sonlu) G değerlerinin 2. en büyüğü
  (``max_g_land_p90`` gibi p90-benzeri göstergeler için). ``robust_max_g``
  geriye uyum için üst-2 ortalaması olarak kalır.
* ``paired_outcome_stats`` — eşleştirilmiş uçuş özetlerinden ``b``/``c``,
  uçuş-başı skor farkı (``delta_flight_score``), standart hata (``se``) ve tek
  yönlü kesin McNemar ``p_value`` üretir.

W12 D2 A4 ekleri (``orchestrator.selection_w12``; W10 fonksiyonları/imzaları
DEĞİŞMEDEN yanında durur, bu modülden yeniden dışa açılır): ``SCORE_VERSION =
"w12-v1"`` güvenlik kapısı (``evaluate_safety``: ``crash_artisi``,
``hard_landing_artisi``, ``inis_g_ihlali``, ``temas_hizi_hatasi``,
``hiz_takibi_yetersiz``), Pareto sıralaması (``pareto_rank`` /
``pareto_dominates``), ortak tamamlanan çiftlerde yakıt seti
(``collect_fuel_pairs``) ve 250/500 kademeli güven aralıklı terfi kararı
(``evaluate_promotion``). W10 ``score``/``decide_promotion``/``multigen``
akışı bu eklerden etkilenmez; D3'te yeni yol ``--strategy`` ile bağlanır.

W10 skor dengesi (``docs/w10_full_analysis.md`` §5 + A4 bulguları):

Eski formül G'yi 3.0 altında ödüllendiriyor, partial'a 0.5 ağırlık veriyor,
tailstrike 0 iken paydadan çıkarıyordu (sabit katkı), tek uç uçuş G'yi
doyuruyor ve ``PROMOTION_MARGIN=0.0001`` havuz gürültüsünün (~0.05) yanında
~1/300 kalıyordu; güvenlik vetosu ve gri bölge yoktu. Yeni formül:

    G_içerik  = 0                    (g ≤ G_TARGET = 3.0; ödül YOK)
              = −(g − 3.0)           (3.0 < g < 4.0; doğrusal ceza)
              = −1.0                 (g ≥ G_HARD = 4.0; doygun)
    TS_içerik = -min(1.0, 10.0·rate) (tailstrike 0 → 0; 1/20 → -0.5, 2/20 → -1.0 doygun)
    pay       = 1.0·başarı + 0.25·yarı + 0.20·G_içerik + 0.10·TS_içerik
    payda     = WEIGHT_SUM = 1.55    (SABİT; eksik anahtar 0 sayılır)
    skor      = kırp(pay / 1.55, 0, 1)

Örnekler (tailstrike 0):

* %100 tam, G ≤ 3.0 → 1.00/1.55 = 0.6452
* %100 tam, G = 4.0 → 0.80/1.55 = 0.5161
* %60 tam + %40 yarım, G = 1.0 → 0.70/1.55 = 0.4516
* %100 tam, G = 3.25 → 0.95/1.55 = 0.6129 >
  %90 + %10 yarım, G = 3.05 → 0.915/1.55 = 0.5903
* %100 tam, G = 4.0 → 0.80/1.55 = 0.5161 <
  %90 + %10 yarım, G = 3.05 → 0.915/1.55 = 0.5903

G anahtarı önceliği (``composite_score``; ilk dolu/ölçülebilir kazanır):
``max_g_land_p90`` → ``max_g_robust`` → ``max_g_p99`` → ``max_g_peak``.
Tam başarı anahtarı ``success_rate`` ya da ``full_success_rate`` (ilk
ölçülebilir). Eksik/geçersiz alanlar 0 sayılır; payda yine 1.55'tir.

Karar kuralı (``classify_promotion``; ``decide_promotion`` aynı çekirdeği
``PromotionDecision``'a sarar):

1. ``veto_reasons`` boş değilse → ``held`` (gerekçeler karar notuna yazılır).
2. ``margin = skor(aday) − skor(şampiyon) ≤ 0`` → ``held``.
3. ``eşik = max(PROMOTION_MARGIN, z·se)`` (``se`` yoksa ``PROMOTION_MARGIN``);
   ``margin > eşik`` → ``promoted``.
4. ``se`` verilmiş ve ``PROMOTION_MARGIN < margin ≤ z·se`` → ``gray``
   (istatistiksel olarak anlamlı değil: onay havuzu gerekli; karar ``HOLD``).
5. Aksi halde → ``held`` (mikro fark tie-breaker'ı geçemedi ya da gerileme).

Kod sahipliği: A1 (plan.md §14.2).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from metrics.strategy import MAX_G_LIMIT
from orchestrator.selection_w12 import (
    CONFIRM_PAIRS,
    DECISION_HELD,
    DECISION_NEED_MORE,
    DECISION_PROMOTED,
    ESCALATE_PAIRS,
    HARD_LANDING_TOLERANCE_MIN_COUNT,
    HARD_LANDING_TOLERANCE_RATE,
    LEGACY_SCORE_VERSION,
    MAX_DISTANCE_REL_DIFF,
    MAX_LANDING_G,
    MAX_SPEED_TRACK_RMS_KT,
    MAX_TD_SPEED_ERROR_KT,
    MIN_FUEL_COVERAGE,
    NEED_MORE,
    PARETO_CRITERIA,
    PARETO_OPTIONAL,
    PARETO_REQUIRED,
    SCORE_VERSION,
    SPEED_TRACK_RMS_TOLERANCE_PCT,
    VETO_CRASH,
    VETO_HARD_LANDING,
    VETO_LANDING_G,
    VETO_SPEED_TRACK,
    VETO_TD_SPEED,
    W12_BOOTSTRAP_SAMPLES,
    W12_BOOTSTRAP_SEED,
    W12_CONFIDENCE,
    collect_fuel_pairs,
    ensure_compatible_score_version,
    evaluate_promotion,
    evaluate_safety,
    pareto_dominates,
    pareto_rank,
    score_version_of,
)

__all__ = [
    "CONFIRM_PAIRS",
    "DECISION_HELD",
    "DECISION_NEED_MORE",
    "DECISION_PROMOTED",
    "ESCALATE_PAIRS",
    "GRAY",
    "G_HARD",
    "G_TARGET",
    "HARD_LANDING_TOLERANCE_MIN_COUNT",
    "HARD_LANDING_TOLERANCE_RATE",
    "HOLD",
    "LEGACY_SCORE_VERSION",
    "MAX_DISTANCE_REL_DIFF",
    "MAX_LANDING_G",
    "MAX_SPEED_TRACK_RMS_KT",
    "MAX_TD_SPEED_ERROR_KT",
    "MIN_FUEL_COVERAGE",
    "NEED_MORE",
    "PARETO_CRITERIA",
    "PARETO_OPTIONAL",
    "PARETO_REQUIRED",
    "PROMOTE",
    "PROMOTION_MARGIN",
    "PROMOTION_MARGIN_PCT",
    "PROMOTION_Z",
    "ROBUST_G_TOP_N",
    "SCORE_VERSION",
    "SPEED_TRACK_RMS_TOLERANCE_PCT",
    "TAILSTRIKE_PENALTY_RATE",
    "VETO_CRASH",
    "VETO_HARD_LANDING",
    "VETO_LANDING_G",
    "VETO_SPEED_TRACK",
    "VETO_TD_SPEED",
    "W12_BOOTSTRAP_SAMPLES",
    "W12_BOOTSTRAP_SEED",
    "W12_CONFIDENCE",
    "WEIGHT_MAX_G",
    "WEIGHT_PARTIAL",
    "WEIGHT_SUCCESS",
    "WEIGHT_SUM",
    "WEIGHT_TAILSTRIKE",
    "CompositeScore",
    "PromotionDecision",
    "classify_promotion",
    "collect_fuel_pairs",
    "composite_score",
    "decide_promotion",
    "ensure_compatible_score_version",
    "evaluate_promotion",
    "evaluate_safety",
    "paired_outcome_stats",
    "pareto_dominates",
    "pareto_rank",
    "robust_max_g",
    "score",
    "score_version_of",
    "second_highest",
    "tailstrike_component",
]

WEIGHT_SUCCESS: float = 1.0
#: Birincil bileşen ağırlığı: tam görev başarısı oranı (plan.md §2 karar 16).

WEIGHT_PARTIAL: float = 0.25
#: Yarı başarı (go-around) ağırlığı: W10'da 0.5 → 0.25 (A4: partial 0.5
#: cömertti; güvenli kaçış değerlidir ama tam başarının çeyreği kadardır).

WEIGHT_MAX_G: float = 0.20
#: G ceza bileşeninin ağırlığı (bileşen [-1, 0]; yalnız g > 3.0 cezalandırır).

WEIGHT_TAILSTRIKE: float = 0.10
#: Tailstrike ceza bileşeninin ağırlığı (bileşen [-1, 0]; 0 oran → katkı 0).

WEIGHT_SUM: float = 1.55
#: SABİT payda: WEIGHT_SUCCESS + WEIGHT_PARTIAL + WEIGHT_MAX_G +
#: WEIGHT_TAILSTRIKE. Eksik/ölçülemeyen anahtar 0 sayılır; payda değişmez
#: (eski "tailstrike 0 iken paydadan düşürme" kusuru kaldırıldı).

G_TARGET: float = MAX_G_LIMIT
#: G cezasının başladığı sınır = plan.md §2 karar 16 kısıtı (≤ 3.0); A7'den
#: gelir. Bu değerin altı/eşiti ödül değil, nötrdür (bileşen 0.0).

G_HARD: float = 4.0
#: G cezasının doyduğu değer: ``g ≥ 4.0`` → bileşen -1.0 (ağırlıkla -0.20).

TAILSTRIKE_PENALTY_RATE: float = 10.0
#: Tailstrike ceza eğimi: bileşen ``−min(1.0, 10.0·rate)`` — oran %10'da
#: (2/20 uçuş) doygunluğa ulaşır; 1/20 uçuş −0.5 (skor −0.05/1.55), 2/20 −1.0
#: (−0.10/1.55): 0-2/20 bandında doğrusal (W9'daki eşik-doygun süreksizliği yok).

ROBUST_G_TOP_N: int = 2
#: Sağlam G göstergesinin ortalamasını aldığı en yüksek ``max_g`` sayısı
#: (üst-2 ortalaması; geriye uyum için korunur). n < 2'de mevcut değerlerin
#: ortalamasına düşer.

PROMOTION_MARGIN_PCT: float = 0.01
#: Tie-breaker eşiği, yüzde puan: adayın şampiyonun önüne geçmesi için
#: bileşik skorda açması gereken asgari fark (%0.01 pp).

PROMOTION_MARGIN: float = PROMOTION_MARGIN_PCT / 100.0
#: Eşiğin skor birimindeki karşılığı (0.0001); ``se`` verilmezse (ya da
#: ``z·se`` bunun altında kalırsa) karar eşiği budur.

PROMOTION_Z: float = 1.645
#: Tek yönlü %95 anlamlılık çarpanı: eşik ``max(PROMOTION_MARGIN, z·se)``.

PROMOTE: str = "promoted"
#: ``PromotionDecision.decision`` değeri: aday şampiyonu geçti → şampiyon değişir.

HOLD: str = "held"
#: ``PromotionDecision.decision`` değeri: aday yetersiz / veto / gri bölge →
#: şampiyon korunur ve sonraki evrim turu şampiyon tanımından tekrar türetilir.

GRAY: str = "gray"
#: ``classify_promotion`` dönüş değeri: fark pozitif ama ``z·se`` eşiğinin
#: altında → gri bölge, onay havuzu gerekli (``decide_promotion`` bunu HOLD'a
#: çevirir ve ``PromotionDecision.gray=True`` işaretler).

_SUCCESS_KEYS: tuple[str, ...] = ("success_rate", "full_success_rate")
#: Tam başarı oranının sözlükteki olası anahtarları: koşum özetleri
#: ``success_rate``, A8 ``metrics.json`` sözleşmesi ``full_success_rate``
#: yazar; ikisi de kabul edilir (sırayla ilk ölçülebilir kazanır).

_G_KEYS: tuple[str, ...] = ("max_g_land_p90", "max_g_robust", "max_g_p99", "max_g_peak")
#: G bileşeninin anahtar önceliği: ilk dolu/ölçülebilir anahtar kazanır.
#: ``max_g_land_p90`` (iniş G'si p90) yoksa ``max_g_robust`` (üst-2 ort.),
#: o da yoksa ``max_g_p99``, o da yoksa ``max_g_peak``a düşülür.

_OUTCOME_RANKS: dict[str, int] = {
    "full_success": 2,
    "full": 2,
    "partial_success": 1,
    "partial": 1,
}
#: Sonuç sırası: full=2, partial=1, failure (ve bilinmeyen)=0.

_OUTCOME_SCORES: dict[int, float] = {
    2: WEIGHT_SUCCESS / WEIGHT_SUM,
    1: WEIGHT_PARTIAL / WEIGHT_SUM,
    0: 0.0,
}
#: Uçuş başına skor katkısı: s(full)=1.0/1.55, s(partial)=0.25/1.55, s(fail)=0.


@dataclass(frozen=True, slots=True)
class CompositeScore:
    """Bileşik şampiyon skorunun ölçüm bileşenleri (donmuş; ağırlıklar sabit).

    Alanlar ham ölçümleri taşır; ``value`` özelliği bunları modül docstring'inde
    belgelenen W10 formülüyle 0..1 aralığında tek bir skora indirger. ``None``
    alan = o bileşen ölçülemedi → skorda 0 sayılır (payda yine ``WEIGHT_SUM``).

    Attributes:
        success_rate: Tam görev başarısı oranı (0..1; birincil, ağırlık 1.0).
        partial_success_rate: Yarı başarı oranı (0..1; ağırlık 0.25) ya da None.
        max_g_p99: ``max_g`` p99 (eski sözleşme alanı); ``max_g_robust`` /
            ``max_g_land_p90`` yoksa G bileşeninin kaynağıdır.
        tailstrike_rate: Kuyruk vuruşu oranı (0..1); ``−min(1, 20·rate)``
            ceza bileşeni × 0.10 olarak girer (0 → katkı yok).
        max_g_robust: Sağlam G göstergesi (üst-2 ortalaması; bkz.
            ``robust_max_g``); geriye uyum için korunur.
        max_g_land_p90: İniş (temas) G'sinin p90'ı (W10); en yüksek öncelikli
            G kaynağıdır.
        max_g_peak: Uçuş tepe G'si (W10 sözleşme alanı); en düşük öncelikli
            G kaynağıdır (son çare).
    """

    success_rate: float | None = None
    partial_success_rate: float | None = None
    max_g_p99: float | None = None
    tailstrike_rate: float | None = None
    max_g_robust: float | None = None
    max_g_land_p90: float | None = None
    max_g_peak: float | None = None

    @property
    def g_value(self) -> float | None:
        """G bileşeninin kullanacağı değer (ilk dolu/geçerli anahtar).

        Öncelik: ``max_g_land_p90`` → ``max_g_robust`` → ``max_g_p99`` →
        ``max_g_peak``. Geçersiz (None, NaN, sonsuz, negatif, sayı değil)
        alanlar atlanır; hiçbiri geçerli değilse ``None``.
        """
        for value in (
            self.max_g_land_p90,
            self.max_g_robust,
            self.max_g_p99,
            self.max_g_peak,
        ):
            parsed = _as_g(value)
            if parsed is not None:
                return parsed
        return None

    @property
    def g_component(self) -> float:
        """G ceza bileşeni ([-1, 0]); G ölçülemediyse 0.0 (ceza yok)."""
        return _g_component(self.g_value)

    @property
    def tailstrike_component(self) -> float:
        """Tailstrike ceza bileşeni ([-1, 0]); oran yoksa/0 ise 0.0."""
        return _tailstrike_component(self.tailstrike_rate)

    @property
    def active_weight(self) -> float:
        """Geriye uyum adı: W10'dan itibaren payda SABİT ``WEIGHT_SUM``."""
        return WEIGHT_SUM

    @property
    def value(self) -> float:
        """Bileşik skor (0..1): ``kırp(pay / WEIGHT_SUM, 0, 1)``.

        ``pay = 1.0·başarı + 0.25·yarı + 0.20·G_içerik + 0.10·TS_içerik``;
        eksik anahtarlar 0 sayılır ve payda her zaman 1.55'tir. Negatif
        ceza toplamı payı negatife çekerse skor 0.0'a kırpılır.
        """
        pay = 0.0
        if self.success_rate is not None:
            pay += WEIGHT_SUCCESS * self.success_rate
        if self.partial_success_rate is not None:
            pay += WEIGHT_PARTIAL * self.partial_success_rate
        pay += WEIGHT_MAX_G * self.g_component
        pay += WEIGHT_TAILSTRIKE * self.tailstrike_component
        raw = pay / WEIGHT_SUM
        return min(1.0, max(0.0, raw))

    def contributions(self) -> dict[str, float]:
        """Ağırlık uygulanmış bileşen katkılarını rapor sözlüğü olarak üretir.

        Returns:
            Ölçülebilir bileşenler için ``{bileşen: ağırlık × bileşen değeri}``
            sözlüğü; değerlerin toplamı ``value`` hesabındaki paya (payda
            1.55'ten önce) eşittir. Anahtarlar geriye uyum için korunur:
            ``success_rate``, ``partial_success_rate``, ``max_g_p99`` (G
            bileşeninin katkısı; hangi G istatistiği kullanılırsa kullanılsın
            ad korunur) ve ``tailstrike_rate`` (yalnız oran > 0 iken, negatif
            katkı). G ölçülemediyse ``max_g_p99`` anahtarı bulunmaz.
        """
        pairs: dict[str, float | None] = {
            "success_rate": (
                None if self.success_rate is None else WEIGHT_SUCCESS * self.success_rate
            ),
            "partial_success_rate": (
                None
                if self.partial_success_rate is None
                else WEIGHT_PARTIAL * self.partial_success_rate
            ),
            "max_g_p99": (
                None if self.g_value is None else WEIGHT_MAX_G * self.g_component
            ),
            "tailstrike_rate": (
                None
                if self.tailstrike_rate is None or self.tailstrike_rate <= 0.0
                else WEIGHT_TAILSTRIKE * self.tailstrike_component
            ),
        }
        return {key: value for key, value in pairs.items() if value is not None}


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    """``decide_promotion`` kararı: aday-şampiyon kıyaslamanın tam kanıtı.

    W10 alanları (``se``, ``veto_reasons``, ``gray``) varsayılanlıdır; eski
    çağıranlar (yalnız ilk altı alanı dolduranlar) bozulmaz.

    Attributes:
        decision: ``PROMOTE`` (``"promoted"``) ya da ``HOLD`` (``"held"``).
        candidate_score: Adayın bileşik skoru (0..1).
        incumbent_score: Şampiyonun bileşik skoru (0..1).
        margin: ``candidate_score − incumbent_score`` (skor birimi).
        threshold: Uygulanan eşik (skor birimi): ``se`` yoksa
            ``PROMOTION_MARGIN`` (0.0001), varsa ``max(PROMOTION_MARGIN, z·se)``.
        note: Türkçe insan-okur gerekçe (olay günlüğü ve raporlar aynen taşır).
        se: Farkın standart hatası (``paired_outcome_stats``); yoksa None.
        veto_reasons: Kararı HOLD'a çeviren güvenlik vetosu gerekçeleri.
        gray: Fark pozitif ama ``z·se`` eşiğinin altında mı (onay havuzu
            gerekli mi)? ``decision`` bu durumda da ``HOLD`` kalır.
    """

    decision: str
    candidate_score: float
    incumbent_score: float
    margin: float
    threshold: float
    note: str
    se: float | None = None
    veto_reasons: tuple[str, ...] = ()
    gray: bool = False

    @property
    def promoted(self) -> bool:
        """Karar ``PROMOTE`` mu? (şampiyon değişimi koşulu)."""
        return self.decision == PROMOTE


def _as_g(value: Any) -> float | None:
    """Geçerli G değerini (sonlu, ≥ 0) döndürür; ölçülemiyorsa None döner.

    bool sayılmaz; NaN, ±sonsuz, negatif ve sayı olmayan değerler geçersizdir.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        return None
    return number


def _as_rate(value: Any) -> float | None:
    """Sözleşme oranını [0, 1] bandında güvenle okur; ölçülemiyorsa None döner.

    bool sayılmaz; NaN ve sonsuz ölçülemez sayılır.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return min(1.0, max(0.0, number))


def _g_component(max_g: Any) -> float:
    """G değerini W10 G ceza ölçeğiyle [-1, 0] aralığına indirger.

    Ölçek (ağırlık 0.20 bu fonksiyondan SONRA uygulanır):

    * ``g ≤ G_TARGET (3.0)`` → 0.0 (ödül YOK; 3.0 altı nötr).
    * ``3.0 < g < 4.0`` → ``−(g − 3.0)`` (doğrusal ceza; g = 3.5 → −0.5).
    * ``g ≥ G_HARD (4.0)`` → −1.0 (doygun ceza).
    * ``None`` / geçersiz (NaN, sonsuz, negatif, bool, sayı değil) → 0.0.

    Args:
        max_g: G değeri (``max_g_land_p90`` / ``max_g_robust`` /
            ``max_g_p99`` / ``max_g_peak``; ≥ 0).

    Returns:
        [-1, 0] aralığında G ceza bileşeni (pozitif değer döndürmez).
    """
    g = _as_g(max_g)
    if g is None or g <= G_TARGET:
        return 0.0
    if g >= G_HARD:
        return -1.0
    return -(g - G_TARGET)


def _tailstrike_component(rate: Any) -> float:
    """Tailstrike ceza bileşeni: ``−min(1.0, TAILSTRIKE_PENALTY_RATE·rate)``.

    Oran 0 (ya da None/geçersiz) → 0.0 (ceza yok); oran 0.10'da (2/20 uçuş)
    bileşen −1.0'a doyar (1/20 → −0.5), daha yüksek oranlarda −1.0 kalır.
    """
    parsed = _as_rate(rate)
    if parsed is None or parsed <= 0.0:
        return 0.0
    return -min(1.0, TAILSTRIKE_PENALTY_RATE * parsed)


def tailstrike_component(rate: Any) -> float:
    """Tailstrike oranının ceza bileşeni ([-1, 0]; 0 → 0.0).

    Formül: ``−min(1.0, 10.0·rate)``. Örnek: 0.01 → −0.10, 0.025 (1/40) →
    −0.25, 0.05 (1/20) → −0.50, 0.10 (2/20) → −1.00 (doygun). Skordaki
    ağırlıklı katkısı ``WEIGHT_TAILSTRIKE · bileşen`` = 0.10 × bileşen'dir;
    yani 1/20 uçuş skordan −0.05/1.55, 2/20 −0.10/1.55 götürür (0–2/20
    bandında doğrusal; W9'daki 1/20'de doyan eşik kaldırıldı).

    Args:
        rate: Tailstrike oranı (0..1) ya da None/geçersiz.

    Returns:
        [-1, 0] aralığında ceza bileşeni.
    """
    return _tailstrike_component(rate)


def second_highest(values: Sequence[Any]) -> float | None:
    """Geçerli (≥ 0, sonlu) değerlerin 2. en büyüğünü döndürür.

    p90 benzeri göstergeler için (ör. ``max_g_land_p90``): ``max_g_p99``
    n=20'de maksimuma eşitken 2. en büyük tek uç uçuşu dışarıda bırakır.
    Tek geçerli değer varsa (n=1) o değerin kendisi döner; hiç geçerli değer
    yoksa ``None``. Negatif, NaN, ±sonsuz, bool ve sayı olmayan değerler yok
    sayılır (kırpılmaz, atlanır).

    Args:
        values: G değerleri (ör. ``flight_summaries.json`` satırlarındaki
            ``max_g`` ya da ``max_g_land`` alanları).

    Returns:
        İkinci en büyük geçerli değer ya da ``None``.
    """
    valid = [g for g in (_as_g(value) for value in values) if g is not None]
    if not valid:
        return None
    valid.sort(reverse=True)
    if len(valid) == 1:
        return valid[0]
    return valid[1]


def robust_max_g(values: Sequence[Any]) -> float | None:
    """Havuzdaki ``max_g`` değerlerinden sağlam G göstergesi hesaplanır.

    W8 kusuru: ``metrics.engine._percentile`` ``ceil(0.99·(n−1))`` ile n=20'de
    sıralı dizinin maksimumunu verir; tek uç uçuş tüm G bileşenini belirler.
    Sağlam gösterge en yüksek ``ROBUST_G_TOP_N`` (2) değerin ortalamasıdır:
    20 uçuşluk havuzda bir 4.0 g'lık uçuş (kalan 1.2) → 2.6; iki kötü uçuş
    yine de cezayı taşır. Geçersiz/NaN/negatif değerler atlanır; hiç geçerli
    değer yoksa ``None`` (ölçüm yok — varsayım yapılmaz). W10'da G skorunun
    birincil kaynağı ``max_g_land_p90``dır; bu fonksiyon geriye uyum ve
    ``max_g_robust`` üretimi için korunur.

    Args:
        values: ``max_g`` değerleri (ör. ``flight_summaries.json`` satırlarının
            ``max_g`` alanları; sayı olmayanlar yok sayılır).

    Returns:
        Üst-2 ortalaması (en az 1 geçerli değer varsa) ya da ``None``.
    """
    valid = [g for g in (_as_g(value) for value in values) if g is not None]
    if not valid:
        return None
    valid.sort(reverse=True)
    top = valid[:ROBUST_G_TOP_N]
    return sum(top) / len(top)


def composite_score(metrics: dict[str, Any]) -> CompositeScore:
    """Ölçüm sözlüğünden ``CompositeScore`` bileşenlerini çözer.

    Anahtar eşlemesi: tam başarı için ``success_rate`` (koşum özeti) ya da
    ``full_success_rate`` (A8 ``metrics.json``) — ilk ölçülebilir kazanır;
    ``partial_success_rate`` ve ``tailstrike_rate`` doğrudan adlarıyla okunur.
    G için ``max_g_land_p90``, ``max_g_robust``, ``max_g_p99`` ve
    ``max_g_peak`` alanları okunur; ``CompositeScore.g_value`` bunlardan ilk
    dolu/ölçülebilir olanı (bu öncelik sırasıyla) kullanır. Alan yoksa / sayı
    değilse bileşen ``None`` kalır ve skorda 0 sayılır (payda sabit 1.55).

    Args:
        metrics: Koşum özeti ya da ``metrics.json`` sözleşme sözlüğü.

    Returns:
        Çözümlenmiş ``CompositeScore`` (skor için ``.value``).
    """
    success: float | None = None
    for key in _SUCCESS_KEYS:
        candidate = _as_rate(metrics.get(key))
        if candidate is not None:
            success = candidate
            break
    g_values = {key: _as_g(metrics.get(key)) for key in _G_KEYS}
    return CompositeScore(
        success_rate=success,
        partial_success_rate=_as_rate(metrics.get("partial_success_rate")),
        max_g_p99=g_values["max_g_p99"],
        tailstrike_rate=_as_rate(metrics.get("tailstrike_rate")),
        max_g_robust=g_values["max_g_robust"],
        max_g_land_p90=g_values["max_g_land_p90"],
        max_g_peak=g_values["max_g_peak"],
    )


def score(metrics: dict[str, Any]) -> float:
    """Ölçüm sözlüğünü bileşik şampiyon skoruna indirger (0..1, mono yukarı).

    W10 formülü: ``kırp((1.0·başarı + 0.25·yarı + 0.20·G_ceza +
    0.10·TS_ceza) / 1.55, 0, 1)``; eksik anahtarlar 0 sayılır. Aynı sözlük her
    zaman aynı skoru verir (deterministik; rastgelelik yok).

    Args:
        metrics: Koşum özeti ya da ``metrics.json`` sözleşme sözlüğü.

    Returns:
        0..1 aralığında bileşik skor; hiçbir bileşen yoksa 0.0.
    """
    return composite_score(metrics).value


def _outcome_rank(outcome: Any) -> int:
    """Sonuç sırası: full=2, partial=1, failure (ve bilinmeyen)=0."""
    if isinstance(outcome, str):
        return _OUTCOME_RANKS.get(outcome.strip().lower(), 0)
    return 0


def _mcnemar_exact_one_sided(b: int, c: int) -> float:
    """Tek yönlü kesin McNemar p-değeri (b > c için; b ≤ c ya da b+c=0 → 1.0).

    ``p = sum_{k=b}^{b+c} C(b+c, k) · 0.5^(b+c)``.
    """
    discordant = b + c
    if discordant == 0 or b <= c:
        return 1.0
    tail = sum(math.comb(discordant, k) for k in range(b, discordant + 1))
    return tail / (2**discordant)


def paired_outcome_stats(
    candidate_summaries: Sequence[Mapping[str, Any]],
    incumbent_summaries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Eşleştirilmiş uçuş özetlerinden paired b/c, SE ve kesin McNemar üretir.

    Uçuşlar ``scenario_id`` ile eşleşir (CRN: aday ve şampiyon aynı senaryo
    havuzunda koşulur). Sonuç sırası full=2, partial=1, failure=0;
    ``b`` = adayın daha iyi olduğu çift sayısı, ``c`` = adayın daha kötü
    olduğu çift sayısı, ``n`` = eşleşen çift sayısı. Uçuş başına skor katkısı
    ``s(full)=1.0/1.55``, ``s(partial)=0.25/1.55``, ``s(fail)=0.0``;
    ``d_i = s(aday) − s(şampiyon)``, ``delta_flight_score = ortalama(d)``,
    ``se = std(d, ddof=1) / sqrt(n)`` (n < 2 → ``None``).

    ``p_value`` tek yönlü kesin McNemar'dır: ``b > c`` için
    ``sum_{k=b}^{b+c} C(b+c, k) · 0.5^(b+c)``; ``b ≤ c`` ya da ``b+c=0`` → 1.0.
    ``n_incumbent_only`` = şampiyon özetinde olup aday özetinde eşleşmeyen
    (yalnız şampiyona özgü) senaryo sayısı; adaya özgü fazla satırlar
    eşleşmeye girmez. Aynı ``scenario_id`` birden çok kez geçerse ilk satır
    kullanılır. Bilinmeyen/eksik ``outcome`` failure (0) sayılır.

    Args:
        candidate_summaries: Adayın uçuş özeti satırları (sözlükler;
            ``scenario_id`` ve ``outcome`` alanları okunur).
        incumbent_summaries: Şampiyonun aynı havuzdaki uçuş özeti satırları.

    Returns:
        ``{"b", "c", "n", "delta_flight_score", "se", "p_value",
        "n_incumbent_only"}`` sözlüğü (``se`` n < 2 ise ``None``).
    """
    candidate_by_id: dict[str, Mapping[str, Any]] = {}
    for row in candidate_summaries:
        if not isinstance(row, Mapping):
            continue
        scenario_id = row.get("scenario_id")
        if scenario_id is None:
            continue
        candidate_by_id.setdefault(str(scenario_id), row)
    incumbent_by_id: dict[str, Mapping[str, Any]] = {}
    for row in incumbent_summaries:
        if not isinstance(row, Mapping):
            continue
        scenario_id = row.get("scenario_id")
        if scenario_id is None:
            continue
        incumbent_by_id.setdefault(str(scenario_id), row)

    b = 0
    c = 0
    diffs: list[float] = []
    for scenario_id, incumbent_row in incumbent_by_id.items():
        candidate_row = candidate_by_id.get(scenario_id)
        if candidate_row is None:
            continue
        candidate_rank = _outcome_rank(candidate_row.get("outcome"))
        incumbent_rank = _outcome_rank(incumbent_row.get("outcome"))
        if candidate_rank > incumbent_rank:
            b += 1
        elif candidate_rank < incumbent_rank:
            c += 1
        diffs.append(_OUTCOME_SCORES[candidate_rank] - _OUTCOME_SCORES[incumbent_rank])

    n = len(diffs)
    n_incumbent_only = sum(
        1 for scenario_id in incumbent_by_id if scenario_id not in candidate_by_id
    )
    delta_flight_score = sum(diffs) / n if n else 0.0
    se: float | None
    if n < 2:
        se = None
    else:
        variance = sum((diff - delta_flight_score) ** 2 for diff in diffs) / (n - 1)
        se = math.sqrt(variance) / math.sqrt(n)
    return {
        "b": b,
        "c": c,
        "n": n,
        "delta_flight_score": delta_flight_score,
        "se": se,
        "p_value": _mcnemar_exact_one_sided(b, c),
        "n_incumbent_only": n_incumbent_only,
    }


def _normalize_veto_reasons(veto_reasons: Sequence[str] | str | None) -> tuple[str, ...]:
    """Veto gerekçelerini boş olmayan ``tuple[str, ...]`` biçimine getirir."""
    if not veto_reasons:
        return ()
    if isinstance(veto_reasons, str):
        stripped = veto_reasons.strip()
        return (stripped,) if stripped else ()
    return tuple(str(reason) for reason in veto_reasons if str(reason).strip())


def _promotion_threshold(se: float | None, z: float) -> float:
    """Karar eşiği: ``se`` yoksa ``PROMOTION_MARGIN``, varsa ``max(MARGIN, z·se)``.

    NaN ya da negatif ``se`` geçersiz sayılır (tie-breaker eşiğine düşülür);
    ``se = 0`` da eşiği ``PROMOTION_MARGIN``e indirir.
    """
    if se is None:
        return PROMOTION_MARGIN
    se_value = float(se)
    if math.isnan(se_value) or se_value <= 0.0:
        return PROMOTION_MARGIN
    z_se = float(z) * se_value
    if math.isnan(z_se):
        return PROMOTION_MARGIN
    return max(PROMOTION_MARGIN, z_se)


def _evaluate_promotion(
    candidate: dict[str, Any],
    incumbent: dict[str, Any],
    *,
    se: float | None = None,
    veto_reasons: Sequence[str] = (),
    z: float = PROMOTION_Z,
) -> tuple[str, float, float, float, float, tuple[str, ...]]:
    """Sınıflandırma çekirdeği: (sınıf, aday skoru, şampiyon skoru, fark, eşik, veto).

    Sınıf ``PROMOTE`` / ``HOLD`` / ``GRAY`` değerlerinden biridir. Gri bölge
    yalnız ``se`` verilmişken ve ``PROMOTION_MARGIN < margin ≤ z·se`` iken
    oluşur (``z·se < PROMOTION_MARGIN`` ise hiç gri bölge yoktur; mikro fark
    tie-breaker nedeniyle ``HOLD``).
    """
    reasons = _normalize_veto_reasons(veto_reasons)
    candidate_score = score(candidate)
    incumbent_score = score(incumbent)
    margin = candidate_score - incumbent_score
    threshold = _promotion_threshold(se, z)
    if reasons:
        return HOLD, candidate_score, incumbent_score, margin, threshold, reasons
    if margin <= 0.0:
        return HOLD, candidate_score, incumbent_score, margin, threshold, reasons
    if margin > threshold:
        return PROMOTE, candidate_score, incumbent_score, margin, threshold, reasons
    if se is not None and margin > PROMOTION_MARGIN:
        return GRAY, candidate_score, incumbent_score, margin, threshold, reasons
    return HOLD, candidate_score, incumbent_score, margin, threshold, reasons


def classify_promotion(
    candidate: dict[str, Any],
    incumbent: dict[str, Any],
    *,
    se: float | None = None,
    veto_reasons: Sequence[str] = (),
    z: float = PROMOTION_Z,
) -> str:
    """Aday/şampiyon kıyasını sınıflandırır: ``"promoted"``, ``"held"``, ``"gray"``.

    Sıra: (1) ``veto_reasons`` boş değilse → ``"held"``; (2) ``margin ≤ 0`` →
    ``"held"``; (3) ``eşik = max(PROMOTION_MARGIN, z·se)`` (``se`` yoksa
    ``PROMOTION_MARGIN``), ``margin > eşik`` → ``"promoted"``; (4) ``se``
    verilmiş ve ``PROMOTION_MARGIN < margin ≤ z·se`` → ``"gray"`` (onay havuzu
    gerekli); (5) aksi halde ``"held"``.

    Args:
        candidate: Aday neslin ölçüm sözlüğü (``score`` girdisi).
        incumbent: Mevcut şampiyonun ölçüm sözlüğü (eşleştirilmiş havuz).
        se: Farkın standart hatası (``paired_outcome_stats`` → ``se``);
            verilmezse yalnız tie-breaker eşiği uygulanır.
        veto_reasons: Güvenlik vetosu gerekçeleri; boş değilse karar ``"held"``.
        z: Anlamlılık çarpanı (varsayılan ``PROMOTION_Z = 1.645``).

    Returns:
        ``PROMOTE`` (``"promoted"``), ``HOLD`` (``"held"``) ya da ``GRAY``
        (``"gray"``).
    """
    classification, _candidate, _incumbent, _margin, _threshold, _reasons = (
        _evaluate_promotion(
            candidate, incumbent, se=se, veto_reasons=veto_reasons, z=z
        )
    )
    return classification


def decide_promotion(
    candidate: dict[str, Any],
    incumbent: dict[str, Any],
    *,
    se: float | None = None,
    veto_reasons: Sequence[str] = (),
    z: float = PROMOTION_Z,
) -> PromotionDecision:
    """Aday ile şampiyonu kıyaslar ve yükseltme kararını üretir.

    ``classify_promotion`` ile aynı çekirdeği kullanır: veto → ``HOLD`` (not
    veto gerekçelerini taşır); gri bölge → ``HOLD`` (``gray=True``, not
    "onay havuzu gerekli" içerir); ``promoted`` → ``PROMOTE``; aksi halde
    ``HOLD``. ``PromotionDecision.decision`` her durumda yalnız ``PROMOTE``
    (``"promoted"``) ya da ``HOLD`` (``"held"``) değerini alır; gri bölge
    ayrımı ``gray`` alanındadır. Karar ASLA gerilemeyi onaylamaz: ``margin ≤ 0``
    olan aday her zaman tutulur (gerileme koruması).

    Args:
        candidate: Aday neslin ölçüm sözlüğü (koşum özeti biçimi).
        incumbent: Mevcut şampiyonun ölçüm sözlüğü (eşleştirilmiş koşum özeti).
        se: Farkın standart hatası (``paired_outcome_stats`` → ``se``).
        veto_reasons: Güvenlik vetosu gerekçeleri (ör. hard landing/crash
            artışı); boş değilse karar ``HOLD`` olur ve gerekçeler saklanır.
        z: Anlamlılık çarpanı (varsayılan ``PROMOTION_Z = 1.645``).

    Returns:
        Skorlar, fark, eşik, ``se``, ``veto_reasons``, ``gray`` ve Türkçe
        gerekçeyi taşıyan ``PromotionDecision``.
    """
    classification, candidate_score, incumbent_score, margin, threshold, reasons = (
        _evaluate_promotion(
            candidate, incumbent, se=se, veto_reasons=veto_reasons, z=z
        )
    )
    se_value = None if se is None else float(se)
    if classification == PROMOTE:
        note = (
            f"aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f} "
            f"+ eşik {threshold:.6f} → şampiyon değişir (fark {margin:+.6f})"
        )
    elif classification == GRAY:
        note = (
            f"aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f} "
            f"(fark {margin:+.6f}) z·SE eşiği {threshold:.6f} altında → gri bölge: "
            "onay havuzu gerekli, şampiyon korunur"
        )
    elif reasons:
        note = (
            f"veto: {'; '.join(reasons)} → şampiyon korunur "
            f"(aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f}, "
            f"fark {margin:+.6f})"
        )
    else:
        note = (
            f"aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f} "
            f"+ eşik {threshold:.6f} eşiğini aşamadı → şampiyon korunur, "
            "sonraki tur şampiyon tanımından türetilir (gerileme koruması)"
        )
    return PromotionDecision(
        decision=PROMOTE if classification == PROMOTE else HOLD,
        candidate_score=candidate_score,
        incumbent_score=incumbent_score,
        margin=margin,
        threshold=threshold,
        note=note,
        se=se_value,
        veto_reasons=reasons,
        gray=classification == GRAY,
    )
