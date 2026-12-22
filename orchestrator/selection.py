"""A1 — Şampiyon/seçim kuralı (plan.md §14.2 A5 maddesi; §2 karar 16).

Gece zinciri daha önce evrim tanımını DOĞRUSAL taşıyordu: her turun çıktısı,
turun başarısına bakmaksızın sonraki turun kaynağı oluyordu. Bir evrim turu
gerilettiğinde (daha düşük başarı, daha yüksek G) gerileme sonraki turların
tabanı olmaya DEVAM EDİYORDU — zincirde geri dönme mekânı ve şampiyon kavramı
yoktu. Bu modül zincire şampiyon (champion) kuralını ekler:

* ``CompositeScore`` — dört ölçümü tek bir 0..1 bileşik skorda birleştiren
  donmuş veri sınıfı; ağırlıklar plan.md §2 karar 16'ya (``%99 görev
  başarısı + max G ≤ 3.0``) hizalıdır ve aşağıda gerekçeleriyle listelenir.
* ``score`` — ölçüm sözlüğünü bileşik skora indirger (mono yukarı: daha
  yüksek görev başarısı → daha yüksek skor; daha yüksek G/tailstrike →
  daha düşük skor).
* ``decide_promotion`` — aday/şampiyon skorlarını kıyaslar; aday skoru,
  şampiyon skorunu küçük bir tie-breaker eşiğinden (``%0.01`` pp =
  0.0001 skor birimi) FAZLA geçiyorsa ``PROMOTE``, aksi halde ``HOLD``
  döner. HOLD'da şampiyon tanımı zincirde KALIR: çok-nesilli sürücü
  (``orchestrator.multigen``) sonraki evrim turunu şampiyon tanımından
  TEKRAR türetir (tekrar-sarma; son tanımdan değil).
* ``robust_max_g`` — W8 analizindeki ``max_g_p99 == max`` kusuruna karşı
  sağlam G göstergesi: havuzdaki ``max_g`` değerlerinin **üst-2 ortalaması**
  (``ROBUST_G_TOP_N = 2``). n=20'de ``ceil(0.99·(n−1)) = 19`` sıralı dizinin
  maksimumunu verir; tek bir uç uçuş (ör. sensor_noise/hard-landing) tüm G
  bileşenini belirler. Üst-2 ortalaması o tek uçuşu seyreltir, iki kötü uçuş
  yine de cezayı taşır; n=1'de değerin kendisine eşitlenir. Ölçüm sözlüğünde
  ``max_g_robust`` anahtarı varsa ``composite_score`` onu kullanır; yoksa
  eski çağıranlarla geriye uyum için ``max_g_p99``'a düşer.

W9-B3 skor dengesi (W8 bulguları — ``docs/w8_evolution_analysis.md`` §6.5):

1. ``success_rate`` — birincil ölçüt, ağırlık 1.0: karar 16'nın "%99 görev
   başarısı" hedefinin doğrudan taşıyıcısı; diğer bileşenler ikincildir.
2. ``partial_success_rate`` — ağırlık 0.5: go-around güvenli kaçıştır ama
   nihai hedef gerçek iniş olduğu için tam başarının yarısı değerdir
   (plan.md §6 go-around politikası).
3. G — ters normalize, ağırlık **0.2** (W9: 0.3 → 0.2): karar 16'nın
   "max G ≤ 3.0" kısıtı; G Ceza ölçeği aşağıda. W8'de gen_003 (%100 tam
   başarı, p99 3.586) G cezası yüzünden %90 / 3.205 tabanını geçemiyordu;
   0.2 ağırlıkla başarı kazancı G gürültüsüne yenilmez, ağır G (≥ 4.0)
   cezası ise hâlâ belirleyicidir.
4. ``tailstrike_rate`` — **yalnız ceza** (aktif ağırlık 0.2, yalnız
   ``tailstrike_rate > 0`` iken): W8'de 30 neslin tamamında tailstrike 0
   olduğundan eski ``0.2·(1 − rate)`` bileşeni her skora sabit +0.1 ekliyor,
   hiçbir adayı ayırt etmiyordu. Artık oran 0 iken bileşen skora ve aktif
   ağırlığa GİRMEZ; oran > 0 iken ``−0.2·tailstrike_rate`` katkısı ve 0.2
   aktif ağırlığı ile gerçek bir cezadır.

Bileşik skor formülü (ölçülebilir bileşenler üzerinden):

    G_içerik = G_TARGET'ta 0, G_IDEAL'de +1, G_HARD'da −1 (aşağıdaki eğri)
    pay = 1.0·başarı + 0.5·yarı + 0.2·G_içerik − (tailstrike > 0 ise)
          0.2·tailstrike_rate
    payda = 1.0 + 0.5 + 0.2 + (tailstrike > 0 ise) 0.2
            (ölçülemeyen bileşenler paydadan düşer)
    skor = kırp(pay / payda, 0, 1)

Örnek hesaplar (W8 sayılarıyla, tailstrike 0 → payda 1.7):

* Taban %90 / p99 3.205: ``(0.90 + 0.2·(−0.205)) / 1.7 = 0.5053``.
* Aday %100 / p99 3.586: ``(1.00 + 0.2·(−0.586)) / 1.7 = 0.5193`` →
  tabanı geçer (+0.0140; eski formülde 0.5121 < 0.5443 kalıyordu).
* Ağır G %100 / p99 4.0: ``(1.00 + 0.2·(−1.0)) / 1.7 = 0.4706`` →
  %90 / 3.205 tabanına açık farkla kaybeder (−0.0347).
* %100 / %10 tailstrike: ``(1.0 + 0.18 − 0.02) / 1.9 = 0.6105``;
  aynı aday tailstrike 0 iken ``1.18 / 1.7 = 0.6941`` (sabit katkı yok).

G Ceza ölçeği (``max_g_robust`` ya da geriye uyumlu ``max_g_p99``;
ağırlık uygulanmadan önce [-1, 1]):

* ``g ≤ G_IDEAL (1.0)``          → bileşen 1.0 (yumuşak uçuş tam puan).
* ``G_IDEAL < g ≤ G_TARGET (3.0)`` → doğrusal 1.0 → 0.0 (karar 16 sınırına
  lineer yaklaşım; sınırda katkı 0).
* ``g > G_TARGET``               → SERT CEZA: sınır aşısı ceza eğimi ödül
  eğiminin iki katıdır (``G_PENALTY_SPAN = 1.0`` G'de doyar): g = 3.5 →
  bileşen -0.5, ``g ≥ 4.0`` → -1.0 (ağırlıkla -0.2; skoru aşağı çeker).
  Gerekçe: karar 8 "sert iniş G > 3.0 = başarısızlık" sayıldığından sınır
  üstü G, başarı kazanımından daha hızlı cezalandırılmalıdır.

Bileşen ölçülemediğinde (alan yok / sayı değil) o bileşen SKORA GİRMEZ ve
ağırlığı normalizatörden düşer; kalan bileşenler kendi aralarında
normalize edilir. Böylece "ölçülemeyen = 0" varsayımı yapılmaz. Tailstrike
yalnız > 0 iken girer; 0 oran "ceza yok"tur (sabit katkı eklemez). Karşılaştırma
dürüstlüğü: aday ve şampiyonun ölçülebilir bileşen kümeleri aynı olduğunda
karşılaştırma elmalar-elmaladır; çok-nesilli sürücü (W9-B3) adayı ve
şampiyonu aynı senaryo havuzunda (CRN: aynı ``seed``/``count``) koşarak bunu
yapısal olarak sağlar. Sabitler tek yerde yaşar: karar 16'nın G kısıtı
(``MAX_G_LIMIT``) A7 ``metrics.strategy``'den import edilir (bu modül kopya
taşımaz). Plateau pencere/eşik sabitleri ise A8 ``plateau_check``'in
A7'den aldığı varsayılanlardır.

Kod sahipliği: A1 (plan.md §14.2).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from metrics.strategy import MAX_G_LIMIT

__all__ = [
    "G_HARD",
    "G_IDEAL",
    "G_PENALTY_SPAN",
    "G_TARGET",
    "HOLD",
    "PROMOTE",
    "PROMOTION_MARGIN",
    "PROMOTION_MARGIN_PCT",
    "ROBUST_G_TOP_N",
    "WEIGHT_MAX_G",
    "WEIGHT_PARTIAL",
    "WEIGHT_SUCCESS",
    "WEIGHT_TAILSTRIKE",
    "CompositeScore",
    "PromotionDecision",
    "decide_promotion",
    "robust_max_g",
    "score",
]

WEIGHT_SUCCESS: float = 1.0
#: Birincil bileşen ağırlığı: tam görev başarısı oranı (plan.md §2 karar 16).

WEIGHT_PARTIAL: float = 0.5
#: Yarı başarı (go-around) ağırlığı: güvenli kaçış değerlidir ama nihai hedef
#: gerçek iniş olduğu için tam başarının yarısı (plan.md §6).

WEIGHT_MAX_G: float = 0.2
#: G ters-normalize bileşeninin ağırlığı (karar 16 ikincil kısıt; W9-B3:
#: 0.3 → 0.2 — tam başarı kazancı G gürültüsüne yenilmesin, ağır G yine
#: belirleyici olsun).

WEIGHT_TAILSTRIKE: float = 0.2
#: Tailstrike CEZA bileşeninin ağırlığı (yalnız ``tailstrike_rate > 0`` iken
#: aktif; 0 oranda skora ve aktif ağırlığa girmez — sabit katkı yok).

ROBUST_G_TOP_N: int = 2
#: Sağlam G göstergesinin ortalamasını aldığı en yüksek ``max_g`` sayısı
#: (üst-2 ortalaması). n=20'de p99 = maksimum olduğundan tek uç uçuşu
#: seyreltir; n < 2'de mevcut değerlerin ortalamasına düşer.

G_IDEAL: float = 1.0
#: G bileşeninin tam puan (1.0) aldığı referans G: bu değerin altı/eşiti
#: "yumuşak uçuş" sayılır.

G_TARGET: float = MAX_G_LIMIT
#: G Ceza ölçeğinin sınırı = plan.md §2 karar 16 kısıtı (≤ 3.0); A7'den gelir.

G_PENALTY_SPAN: float = 1.0
#: Sert ceza doygunluk genişliği: sınır üstü her 1.0 G, bileşeni 0.0'dan
#: -1.0'a doğrusal indirir; ``g ≥ G_TARGET + G_PENALTY_SPAN`` doygunluktur.

G_HARD: float = G_TARGET + G_PENALTY_SPAN
#: Sert cezanın doyduğu G değeri (bilgi amaçlı türev sabit; 4.0).

PROMOTION_MARGIN_PCT: float = 0.01
#: Tie-breaker eşiği, yüzde puan: adayın şampiyonun önüne geçmesi için
#: bileşik skorda açması gereken asgari fark (%0.01 pp). Gürültülü küçük
#: havuzlarda kura-üstü mikro farkların şampiyon değiştirmesini engeller.

PROMOTION_MARGIN: float = PROMOTION_MARGIN_PCT / 100.0
#: Eşiğin skor birimindeki karşılığı (0.0001); ``decide_promotion`` bunu kullanır.

PROMOTE: str = "promoted"
#: ``PromotionDecision.decision`` değeri: aday şampiyonu geçti → şampiyon değişir.

HOLD: str = "held"
#: ``PromotionDecision.decision`` değeri: aday yetersiz → şampiyon korunur ve
#: sonraki evrim turu şampiyon tanımından tekrar türetilir (tekrar-sarma).

_SUCCESS_KEYS: tuple[str, ...] = ("success_rate", "full_success_rate")
#: Tam başarı oranının sözlükteki olası anahtarları: koşum özetleri
#: ``success_rate``, A8 ``metrics.json`` sözleşmesi ``full_success_rate``
#: yazar; ikisi de kabul edilir (sırayla ilk ölçülebilir kazanır).


@dataclass(frozen=True, slots=True)
class CompositeScore:
    """Bileşik şampiyon skorunun ölçüm bileşenleri (donmuş; ağırlıklar sabit).

    Alanlar ham ölçümleri taşır; ``value`` özelliği bunları modül docstring'inde
    belgelenen ağırlık tablosuyla 0..1 aralığında tek bir skora indirger.
    ``None`` alan = o bileşen ölçülemedi → skora girmez, ağırlığı normalizatörden
    düşer (varsayım yok).

    Attributes:
        success_rate: Tam görev başarısı oranı (0..1; birincil, ağırlık 1.0).
        partial_success_rate: Yarı başarı oranı (0..1; ağırlık 0.5) ya da None.
        max_g_p99: ``max_g`` p99 (n=20'de maksimum) G değeri; ``max_g_robust``
            yoksa G bileşeninin geriye uyumlu kaynağıdır.
        tailstrike_rate: Kuyruk vuruşu oranı (0..1); yalnız > 0 iken
            ``−WEIGHT_TAILSTRIKE·rate`` cezası olarak girer (0 → sabit katkı yok).
        max_g_robust: Sağlam G göstergesi (üst-2 ortalaması; bkz.
            ``robust_max_g``); verilmişse G bileşeni bunu kullanır, yoksa
            ``max_g_p99``'a düşülür (eski çağıranlarla geriye uyum).
    """

    success_rate: float | None = None
    partial_success_rate: float | None = None
    max_g_p99: float | None = None
    tailstrike_rate: float | None = None
    max_g_robust: float | None = None

    @property
    def g_value(self) -> float | None:
        """G bileşeninin kullanacağı değer: ``max_g_robust`` varsa o, yoksa p99."""
        if self.max_g_robust is not None:
            return self.max_g_robust
        return self.max_g_p99

    @property
    def g_component(self) -> float | None:
        """Kullanılan G değerinin G Ceza ölçeğine göre [-1, 1] normalize hâli."""
        g_value = self.g_value
        if g_value is None:
            return None
        return _g_component(g_value)

    @property
    def tailstrike_component(self) -> float | None:
        """Tailstrike ceza bileşeni: ``rate > 0`` iken ``−rate``; 0/None → None.

        Oran 0 iken bileşen aktif değildir: skora sabit katkı eklemez ve
        aktif ağırlığa girmez (W8'de her skora +0.1 ekleyen eski ters bileşen
        kaldırıldı).
        """
        if self.tailstrike_rate is None or self.tailstrike_rate <= 0.0:
            return None
        return -self.tailstrike_rate

    @property
    def active_weight(self) -> float:
        """Ölçülebilir bileşenlerin ağırlık toplamı (normalizatör)."""
        return sum(
            weight
            for weight, value in (
                (WEIGHT_SUCCESS, self.success_rate),
                (WEIGHT_PARTIAL, self.partial_success_rate),
                (WEIGHT_MAX_G, self.g_component),
                (WEIGHT_TAILSTRIKE, self.tailstrike_component),
            )
            if value is not None
        )

    @property
    def value(self) -> float:
        """Bileşik skor (0..1; mono yukarı; ölçülemeyen bileşen hariç tutulur).

        Hesap: ölçülebilir bileşenlerin ağırlıklı toplamı, ölçülebilir
        ağırlık toplamına normalize edilir ve [0, 1]'e kırpılır. Hiç bileşen
        ölçülemezse 0.0 döner — ölçülemeyen aday yükselmez (şampiyon korunur).
        Negatif G/tailstrike cezası skoru aşağı çekebilir; kırpım yalnız
        felaket köşesinde (tam başarısızlık + doygun ceza) doygunluk yaratır.
        """
        parts: list[float] = []
        if self.success_rate is not None:
            parts.append(WEIGHT_SUCCESS * self.success_rate)
        if self.partial_success_rate is not None:
            parts.append(WEIGHT_PARTIAL * self.partial_success_rate)
        g_component = self.g_component
        if g_component is not None:
            parts.append(WEIGHT_MAX_G * g_component)
        tailstrike_component = self.tailstrike_component
        if tailstrike_component is not None:
            parts.append(WEIGHT_TAILSTRIKE * tailstrike_component)
        active = self.active_weight
        if active <= 0.0:
            return 0.0
        raw = sum(parts) / active
        return min(1.0, max(0.0, raw))

    def contributions(self) -> dict[str, float]:
        """Ağırlık uygulanmış bileşen katkılarını rapor sözlüğü olarak üretir.

        Returns:
            Ölçülebilir bileşenler için ``{bileşen: ağırlık × bileşen değeri}``
            sözlüğü (``success_rate``/``partial_success_rate``/``max_g_p99``
            /``tailstrike_rate`` anahtarları). ``max_g_p99`` anahtarı G
            bileşeninin katkısını taşır (hangi G istatistiği kullanılırsa
            kullanılsın geriye uyum için ad korunur); ``tailstrike_rate``
            yalnız oran > 0 iken (negatif katkı) bulunur. Rapor/olay kanıtı
            içindir; skorun kendisi ``value`` özelliğindedir.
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
                None if self.g_component is None else WEIGHT_MAX_G * self.g_component
            ),
            "tailstrike_rate": (
                None
                if self.tailstrike_component is None
                else WEIGHT_TAILSTRIKE * self.tailstrike_component
            ),
        }
        return {key: value for key, value in pairs.items() if value is not None}


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    """``decide_promotion`` kararı: aday-şampiyon kıyaslamanın tam kanıtı.

    Attributes:
        decision: ``PROMOTE`` (``"promoted"``) ya da ``HOLD`` (``"held"``).
        candidate_score: Adayın bileşik skoru (0..1).
        incumbent_score: Şampiyonun bileşik skoru (0..1).
        margin: ``candidate_score − incumbent_score`` (skor birimi).
        threshold: Uygulanan tie-breaker eşiği (skor birimi; 0.0001).
        note: Türkçe insan-okur gerekçe (olay günlüğü ve raporlar aynen taşır).
    """

    decision: str
    candidate_score: float
    incumbent_score: float
    margin: float
    threshold: float
    note: str

    @property
    def promoted(self) -> bool:
        """Karar ``PROMOTE`` mu? (şampiyon değişimi koşulu)."""
        return self.decision == PROMOTE


def _g_component(max_g: float) -> float:
    """G değerini G Ceza ölçeğiyle [-1, 1] aralığına ters normalize eder.

    Ölçek (ağırlık 0.2 bu fonksiyondan SONRA uygulanır):

    * ``g ≤ G_IDEAL (1.0)`` → 1.0 (yumuşak uçuş tam puan).
    * ``1.0 < g ≤ G_TARGET (3.0)`` → 1.0'dan 0.0'a lineer (karar 16 sınırı).
    * ``g > G_TARGET`` → sert ceza: 0.0'dan -1.0'a lineer, ``G_HARD (4.0)``
      üzerinde doygun (sınır aşısı ödül eğiminin iki katı eğimle cezalanır).

    Args:
        max_g: G değeri (``max_g_robust`` ya da geriye uyumlu ``max_g_p99``; ≥ 0).

    Returns:
        [-1, 1] aralığında normalize G bileşeni.
    """
    if max_g <= G_IDEAL:
        return 1.0
    if max_g <= G_TARGET:
        return (G_TARGET - max_g) / (G_TARGET - G_IDEAL)
    return max(-1.0, -(max_g - G_TARGET) / G_PENALTY_SPAN)


def robust_max_g(values: Sequence[Any]) -> float | None:
    """Havuzdaki ``max_g`` değerlerinden sağlam G göstergesi hesaplar.

    W8 kusuru: ``metrics.engine._percentile`` ``ceil(0.99·(n−1))`` ile n=20'de
    sıralı dizinin maksimumunu verir; tek uç uçuş tüm G bileşenini belirler.
    Sağlam gösterge en yüksek ``ROBUST_G_TOP_N`` (2) değerin ortalamasıdır:
    20 uçuşluk havuzda bir 4.0 g'lık uçuş (kalan 1.2) → 2.6; iki kötü uçuş
    yine de cezayı taşır. Geçersiz/NaN değerler atlanır; hiç geçerli değer
    yoksa ``None`` (ölçüm yok — varsayım yapılmaz).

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


def _as_rate(value: Any) -> float | None:
    """Sözleşme oranını [0, 1] bandında güvenle okur; ölçülemiyorsa None döner.

    Args:
        value: Sözlük alan değeri (bool sayılmaz; NaN ölçülemez sayılır).

    Returns:
        Bande kırpılmış oran ya da ``None`` (ölçüm yok).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if math.isnan(number):
        return None
    return min(1.0, max(0.0, number))


def _as_g(value: Any) -> float | None:
    """G değerini ≥ 0 olarak güvenle okur; ölçülemiyorsa None döner."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if math.isnan(number):
        return None
    return max(0.0, number)


def composite_score(metrics: dict[str, Any]) -> CompositeScore:
    """Ölçüm sözlüğünden ``CompositeScore`` bileşenlerini çözer.

    Anahtar eşlemesi: tam başarı için ``success_rate`` (koşum özeti) ya da
    ``full_success_rate`` (A8 ``metrics.json``) — ilk ölçülebilir kazanır;
    ``partial_success_rate``, ``max_g_p99``, ``max_g_robust`` ve
    ``tailstrike_rate`` doğrudan adlarıyla okunur. ``max_g_robust`` varsa G
    bileşeni onu kullanır (yoksa ``max_g_p99`` — eski çağıranlar aynı kalır).
    Alan yoksa / sayı değilse bileşen ``None`` kalır ve skora girmez (varsayım
    yok).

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
    return CompositeScore(
        success_rate=success,
        partial_success_rate=_as_rate(metrics.get("partial_success_rate")),
        max_g_p99=_as_g(metrics.get("max_g_p99")),
        tailstrike_rate=_as_rate(metrics.get("tailstrike_rate")),
        max_g_robust=_as_g(metrics.get("max_g_robust")),
    )


def score(metrics: dict[str, Any]) -> float:
    """Ölçüm sözlüğünü bileşik şampiyon skoruna indirger (0..1, mono yukarı).

    ``CompositeScore`` ağırlık tablosunu uygular: başarı ×1.0 + yarı başarı
    ×0.5 + G (ters, ceza ölçekli; ``max_g_robust`` varsa o, yoksa
    ``max_g_p99``) ×0.2 − tailstrike cezası (yalnız oran > 0 iken ×0.2);
    ölçülebilir bileşen ağırlığına normalize edilir. Aynı sözlük her zaman
    aynı skoru verir (deterministik; rastgelelik yok).

    Args:
        metrics: Koşum özeti ya da ``metrics.json`` sözleşme sözlüğü.

    Returns:
        0..1 aralığında bileşik skor; hiçbir bileşen ölçülemezse 0.0.
    """
    return composite_score(metrics).value


def decide_promotion(
    candidate: dict[str, Any], incumbent: dict[str, Any]
) -> PromotionDecision:
    """Aday ile şampiyonu kıyaslar ve yükseltme kararını üretir.

    Kural: ``score(candidate) > score(incumbent) + PROMOTION_MARGIN`` ise
    ``PROMOTE``; aksi halde ``HOLD``. Eşik (%0.01 pp = 0.0001 skor birimi)
    tie-breaker'dır: küçük havuz gürültüsünde kura-üstü farklar şampiyon
    değiştiremez. HOLD'da şampiyon tanımı zincirde KALIR — sürücü sonraki
    evrim turunu şampiyon tanımından tekrar türetir (tekrar-sarma; son
    tanımdan değil). Karar ASLA gerilemeyi onaylamaz: skoru eşik altında
    kalan her aday tutulur (gerileme koruması). Çağıran (``multigen``) iki
    sözlüğü de aynı senaryo havuzundan (eşleştirilmiş/CRN) üretir.

    Args:
        candidate: Aday neslin ölçüm sözlüğü (koşum özeti biçimi).
        incumbent: Mevcut şampiyonun ölçüm sözlüğü (eşleştirilmiş koşum özeti).

    Returns:
        Skorlar, fark, eşik ve Türkçe gerekçeyi taşıyan ``PromotionDecision``.
    """
    candidate_score = score(candidate)
    incumbent_score = score(incumbent)
    margin = candidate_score - incumbent_score
    promoted = margin > PROMOTION_MARGIN
    if promoted:
        note = (
            f"aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f} "
            f"+ eşik {PROMOTION_MARGIN:.4f} → şampiyon değişir "
            f"(fark {margin:+.6f})"
        )
    else:
        note = (
            f"aday skoru {candidate_score:.6f}, şampiyon {incumbent_score:.6f} "
            f"+ eşik {PROMOTION_MARGIN:.4f} eşiğini aşamadı → şampiyon korunur, "
            "sonraki tur şampiyon tanımından türetilir (gerileme koruması)"
        )
    return PromotionDecision(
        decision=PROMOTE if promoted else HOLD,
        candidate_score=candidate_score,
        incumbent_score=incumbent_score,
        margin=margin,
        threshold=PROMOTION_MARGIN,
        note=note,
    )
