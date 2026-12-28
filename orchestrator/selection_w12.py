"""W12 D2 A4 — Evrim ve seçim kuralı (``w12-v2``): güvenlik kapısı + Pareto + 250/500 onay.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D2 A4 maddeleri + KAPI 2 "Seçim"
satırı; kararlar §9 (performans hedefi **mil başına yakıt**, kapı eşikleri sabit).
Bu modül W10 seçim kuralının (``orchestrator.selection``: ``score`` /
``decide_promotion`` / ``paired_outcome_stats``) YANINDA durur; W10 fonksiyonları
ve ``multigen`` akışı DEĞİŞMEZ (D3'te ``--strategy`` yeni yolu bağlar, eski yol
``legacy`` kalır). ``orchestrator.selection`` bu modülün dışa açık adlarını
yeniden dışa açar; yeni kural sentetik verilerle geliştirilir, D3'te gerçek uçuş
özetlerine bağlanır.

Sürüm
-----
``SCORE_VERSION = "w12-v2"`` (W10 skorunun etiketi ``LEGACY_SCORE_VERSION =
"w10-v1"``). ``evaluate_promotion`` dönüşü ``score_version`` alanını taşır.
``score_version_of`` / ``ensure_compatible_score_version`` eski (W10) ve yeni
(W12) skorların aynı rapor/karşılaştırmada karışmasını engeller;
``evaluate_promotion`` iki tarafın ``meta`` sözlüğünde açık ``score_version``
varsa ve bunlar farklıysa ``ValueError`` fırlatır.

Kural özeti (sıra katıdır: önce güvenlik, sonra performans, en son istatistik)
------------------------------------------------------------------------------
1. **Güvenlik kapısı (sert veto).** Aday, aynı havuzda eşleştirilmiş satırlarla
   (``scenario_id`` kesişimi; ``infra_failure: True`` satırlar dışarıda; aynı
   ``scenario_id`` birden çok kez geçerse ilk satır — W10 kuralı) şampiyona göre
   şu beş maddeden birini ihlal ederse **terfi yok** (``held``, ``next_n=None``):

   ==========================  ===============================================  =============
   veto kodu                   ihlal koşulu (aday şampiyona göre)                eşik
   ==========================  ===============================================  =============
   ``crash_artisi``            kaza sayısı artar (``failure_reasons`` içinde      0 artış
                               ``crash`` YA DA ``crash_cause`` dolu — W10
                               ``_crash_count`` ile aynı tanım)
   ``hard_landing_artisi``     ``failure_reasons`` içinde ``hard_landing``       > artış VE
                               taşıyan uçuş sayısı artar (W10                    sayı > izin
                               ``_hard_landing_count``) VE aday sert iniş       (izin =
                               sayısı izin verileni aşar:                        max(1,
                               ``cand_hl > allowed``;                           0.01·n))
                               ``allowed = max(1.0, 0.01 · n_pairs)``
                               (D3.2 sayı tabanlı; 20'de 1 veto yok, 2 veto;
                               250'de 1–2 yok, 3 veto; 100'de 1 yok, 2 veto)
   ``inis_g_ihlali``           aday ``max_g_land`` p90'ı (2. en yüksek, W10        ≤ 3.0 G
                               ``second_highest``; geçerli değer yoksa ``max_g``    (mutlak;
                               üzerinden) **> 3.0** — YALNIZ mutlak eşik (W10       göreli fark
                               kuralı); şampiyonun p90'ının üstünde olmak veto      yalnız bilgi)
                               nedeni DEĞİLDİR (``incumbent_p90`` /
                               ``relative_above`` alanlarında bilgi olarak durur)
   ``temas_hizi_hatasi``       aday ``td_speed_error_kt`` medyan **mutlak**       ≤ 15 kt
                               hatası > 15 kt (temas etmeyen / alanı boş satırlar   ve temas oranı
                               medyana girmez) YA DA temas oranı düşer             düşmez
                               (temas = ``td_speed_error_kt`` sonlu; oran =
                               temaslı satır / eşleşmiş satır)
   ``hiz_takibi_yetersiz``     aday ``speed_track_rms_kt`` medyanı                ≤ 1.10 ×
                               şampiyonunkinden kötü (tolerans +%10:               şampiyon;
                               ``> 1.10 × şampiyon medyanı``; ikisi de varsa)       mutlak 25 kt
                               YA DA koşullu mutlak tavan: **yalnız şampiyonun      tavanı yalnız
                               medyanı da ≤ 25 kt ise** aday > 25 kt (şampiyon      şampiyon da
                               kendi tabanıyla tavanı aşıyorsa — ör. gerçek        ≤ 25 kt ise
                               uçuşta ~107 kt — tavan devre dışı kalır, göreli
                               +%10 koşulu geçerlidir; şampiyonda metrik yoksa
                               yalnız aday > 25 kt)
   ==========================  ===============================================  =============

   Aday tarafında bir güvenlik ölçümü hiç yoksa (ör. hiç temas ölçümü yok,
   ``speed_track_rms_kt`` alanı hiç dolu değil, iniş G'si hiç yok) güvenlik
   kanıtlanamaz → ilgili veto kodu yine verilir (``checks[kod]["status"] =
   "unverified"``; ölçüm var ama eşik aşıldıysa ``"violation"``). Şampiyon
   tarafında ``speed_track_rms_kt`` yoksa yalnız mutlak tavan (25 kt) uygulanır;
   şampiyonda ``max_g_land``/``max_g`` yoksa iniş G'si zaten yalnız mutlak
   eşiktir. Her madde ``evaluate_safety`` dönüşündeki ``checks`` sözlüğünde
   ayrıntılı değerleriyle raporlanır; herhangi bir veto → karar ``held``.

   **D3 kalibrasyon notu (``SCORE_VERSION`` ``"w12-v1"`` kaldı):** İlk D2
   tasarımında ``inis_g_ihlali`` "şampiyonun p90'ının üstünde" göreli koşulunu
   ve ``hiz_takibi_yetersiz`` mutlak 25 kt tavanını koşulsuz içeriyordu. D3
   gerçek duman koşusu bunların kalibre edilmemiş olduğunu gösterdi: (a)
   20 çiftlik değerlendirmede iniş G'si p90'ı (2. en yüksek) örneklem gürültüsüyle
   şampiyonunkinin ±0,1–0,2 G üstüne çıkabiliyor (ör. aday 2,12 vs şampiyon
   1,98; ikisi de 3,0'ın çok altında) — plan §5 D2 A4 yalnız "iniş G'si en çok
   3,0" der ve W10 kuralı da mutlaktır; göreli koşul kaldırıldı. (b) Gerçek A1
   özetlerinde ``speed_track_rms_kt`` ~98–117 kt (şampiyon tabanı ~107 kt;
   görev profili hedefleriyle uçulan hız arasındaki fark) olduğundan 25 kt
   mutlak tavanı şampiyonun kendisi dahil herkesi veto ediyordu; tavan artık
   yalnız şampiyon da tavanı sağlıyorsa (≤ 25 kt) uygulanır, göreli +%10 koşulu
   her durumda geçerlidir (ilk kez kalibre edilen kural; sonuç görüldükten sonra
   gevşetme değil, gerçek veriyle ölçülen yanlış kalibrasyonun düzeltmesi).

   **D3.1 sert iniş toleransı (``SCORE_VERSION`` ``"w12-v1"`` kaldı):**
   ``hard_landing_artisi`` vetosu, aday sert iniş sayısı şampiyonunkinden
   fazlaysa tek başına verilmez; gerekçe (kullanıcı bulgusu): 250 uçuşluk onay
   havuzunda 247 tam uçuşlu aday (taban 244) tek sert iniş (1/250 = %0,4)
   yüzünden eleniyordu — örneklem gürültüsüyle tek olay terfiyi engellememeli.

   **D3.2 sayı tabanlı sert iniş toleransı (``SCORE_VERSION`` ``"w12-v1"``
   kaldı):** D3.1'deki oran eşiği 20 çiftlik değerlendirmede işe yaramıyordu
   (1/20 = %5 > %1 → taban daha az sert iniş yaptıysa aday tek olayla
   eleniyordu; kullanıcı bulgusu 5). Yeni kural: ``allowed = max(
   HARD_LANDING_TOLERANCE_MIN_COUNT, HARD_LANDING_TOLERANCE_RATE · n_pairs)``
   (``MIN_COUNT = 1.0``, ``RATE = 0.01``); veto YALNIZ ``cand_hl > inc_hl``
   **VE** ``cand_hl > allowed``. Örnekler: 20 çiftte 1 sert iniş (aday 1,
   taban 0) → veto YOK; 2 > max(1, 0,2)=1 → veto. 250 çiftte 1 ve 2 > 2,5
   değil → veto yok; 3 > 2,5 → veto. 100 çiftte 1 > max(1, 1)=1 değil → veto
   yok; 2 > 1 → veto. ``checks["hard_landing_artisi"]`` alanları:
   ``candidate``, ``incumbent``, ``delta``, ``candidate_rate``,
   ``incumbent_rate``, ``tolerance`` (=0.01), ``allowed_count`` (=
   max(1, 0.01·n)), ``count_exceeds_tolerance``; ``rate_exceeded`` geriye uyum
   için ``count_exceeds_tolerance`` ile aynı değeri taşır. ``crash_artisi``
   aynen katı, iniş G'si aynen mutlak 3.0, temas hızı 15 kt ve hız takibi +%10
   / koşullu 25 kt tavanı değişmedi.

2. **Performans — Pareto sıralaması (küçük iyi).** Ölçütler:
   ``fuel_per_nm_kg`` (mil başına yakıt, kg/nm), ``empty_kg`` (boş kütle) ve
   OPSİYONEL ``landing_distance_m`` (iniş mesafesi). ``flight_summary`` şemasında
   ve §4 ortak alan listesinde ``landing_distance_m`` YOKTUR; bu dalgada alan
   gelmedikçe üçüncü ölçüt ``None`` kalır ve Pareto iki ölçütlüdür (raporlanır;
   A1/A5'e öneri). ``pareto_rank(candidates)`` katmanları (katman 0 = ön cephe)
   döndürür; ``pareto_dominates`` ikili baskınlık yardımcısıdır.

3. **Yakıt kıyası yalnız ortak tamamlanan çiftlerde.** Eşleşmiş bir çift
   (``scenario_id``) yakıt kıyasına girer ancak: (a) iki tarafta da ``outcome ==
   "full_success"`` ("tamamladı" = tam görev başarısı; ``partial_success`` =
   go-around/yarım kaldı → yakıtı kıyaslanamaz), (b) iki tarafta da
   ``fuel_per_nm_kg`` sonlu ve ≥ 0 (alan yoksa ``fuel_used_kg / distance_nm``
   aritmetiğiyle türetilir; ``distance_nm > 0`` şartıyla), (c) iki tarafta da
   ``distance_nm`` varsa aynı rotada göreli fark ±%2 içinde
   (``|aday − şampiyon| / şampiyon ≤ 0.02``). Mesafesi ±%2 dışındaki çift yakıt
   setinden çıkarılır (``n_fuel_excluded_distance``); distancesi eksik çiftler
   kabul edilir (hız şartı zaten güvenlik kapısındadır).

   **Yavaş uçarak yakıt kazanma engeli:** (i) güvenlik kapısındaki temas hızı
   hatası ≤ 15 kt + hız takibi (aday ≤ 1.10 × şampiyon; mutlak 25 kt tavanı
   yalnız şampiyon da ≤ 25 kt ise) yavaş/off-speed uçuşu veto eder; (ii) çift
   başına ``distance_nm`` ±%2 şartı farklı rotayı / profili dışlar; (iii) yakıt
   çifti kapsamı ``n_fuel_pairs ≥ 0.5 × n_pairs`` (ve ≥ 2) olmalıdır — kapsam
   düşükse yakıt kanıtı yetersizdir (terfi yok; kademeye göre
   ``need_more``/``held``).

4. **Terfi — 250 eşleştirilmiş çift (satır çifti) + %95 güven aralığı.**
   Çift farkı ``d_i = aday_fuel_per_nm_kg − şampiyon_fuel_per_nm_kg`` (negatif =
   aday daha az yakıt). ``fuel_delta_kg_per_nm = ortalama(d_i)``,
   ``fuel_rel_delta = fuel_delta / ortalama(şampiyon fuel_per_nm)``. %95 GA:
   eşleştirilmiş (paired) yüzdelik bootstrap, deterministik tohum
   (``W12_BOOTSTRAP_SEED``), ``W12_BOOTSTRAP_SAMPLES`` yeniden örneklem;
   ikincil olarak W10 ``paired_outcome_stats`` (b/c, SE, McNemar p) raporlanır.
   Karar merdiveni (``n_pairs`` = bu değerlendirmede kullanılan eşleşmiş çift
   sayısı; ``max_pairs`` / ``n_flights`` üst sınırı uygulandıktan sonra):

   * veto → ``held`` (``next_n=None``; örneklemden bağımsız).
   * ``n_pairs == 0`` → ``need_more``, ``next_n=250``.
   * Yakıt kanıtı var ve GA üst sınırı < 0 (anlamlı iyileşme):
     ``n_pairs ≥ 250`` → ``promoted``; değilse ``need_more``, ``next_n=250``.
   * GA alt sınırı > 0 (anlamlı gerileme) → ``held`` (örneklemden bağımsız;
     daha fazla uçuş gerilemeyi iyileştirmez).
   * Belirsiz (GA sıfırı içeriyor) ya da yakıt kanıtı yetersiz:
     ``n_pairs < 250`` → ``need_more``, ``next_n=250``;
     ``250 ≤ n_pairs < 500`` → ``need_more``, ``next_n=500``;
     ``n_pairs ≥ 500`` → ``held`` (500'de de anlamlı değil).
   * ``flights_needed = next_n − n_pairs`` (çağıranın ekleyeceği çift sayısı).

   ``next_n`` hedef kademedeki TOPLAM çift sayısıdır (250 = ilk onay kademesi,
   500 = yükseltilmiş kademe), eklenecek miktar değil; eklenecek miktar
   ``flights_needed`` alanındadır. 250 çift = 500 uçuş (250 aday + 250 şampiyon);
   500 çift = 1000 uçuş. Terfi için asgari etki büyüklüğü şartı bu kuralda
   YOKTUR (KAPI 4'ün "en az %5 düşük" şartı D4 kabul kapısında ayrıca aranır).

D3 entegrasyon notları
----------------------
* 4 aday 20 senaryoda uçurulur; en iyi aday yalnız "umut veriyorsa" (hızlı ön
  bakış: güvenlik vetosu yok + yakıt yönü olumlu) 250 çiftlik onay havuzuna
  girer (tohumlar 5000–5999; aday ve şampiyon aynı CRN senaryolarında).
* İlk çağrı eldeki 250 çiftle yapılır: ``evaluate_promotion(cand, inc, ...)``.
  ``decision == "need_more"`` ve ``next_n == 500`` ise ``flights_needed`` (250)
  kadar ek çift koşulur, 500 çiftlik birleşik havuzla yeniden çağrılır. 500'de
  karar ``promoted`` ya da ``held``'dir (``next_n=None``). Elde 500 çiftlik
  havuz varken 250 kademesini sınamak için ``max_pairs=250`` (ya da
  ``n_flights=500``) verilir.
* W10 akışı (``score`` / ``decide_promotion`` / ``multigen``) bu modülden
  etkilenmez; ``--strategy legacy`` eski yolu kullanmaya devam eder.
"""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from metrics.strategy import MAX_G_LIMIT
from scenarios.mission import MISSION_ROUTE_NM

__all__ = [
    "CONFIRM_PAIRS",
    "DECISION_HELD",
    "DECISION_NEED_MORE",
    "DECISION_PROMOTED",
    "ESCALATE_PAIRS",
    "HARD_LANDING_TOLERANCE_MIN_COUNT",
    "HARD_LANDING_TOLERANCE_RATE",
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
    "SCORE_VERSION",
    "SPEED_TRACK_RMS_TOLERANCE_PCT",
    "VETO_CRASH",
    "VETO_HARD_LANDING",
    "VETO_LANDING_G",
    "VETO_SPEED_TRACK",
    "VETO_TD_SPEED",
    "W12_BOOTSTRAP_SAMPLES",
    "W12_BOOTSTRAP_SEED",
    "W12_CONFIDENCE",
    "collect_fuel_pairs",
    "ensure_compatible_score_version",
    "evaluate_promotion",
    "evaluate_safety",
    "pareto_dominates",
    "pareto_rank",
    "row_fuel_per_nm",
    "score_version_of",
]

# --------------------------------------------------------------- sürüm / karar

SCORE_VERSION: str = "w12-v2"
#: W12 seçim kuralının skor/karar sürümü; rapor ve karar çıktıları bu etiketi taşır.

LEGACY_SCORE_VERSION: str = "w10-v1"
#: W10 (legacy) skorunun etiketi: ``score_version`` alanı taşımayan eski özetler
#: bu sürüm sayılır (eski/yeni karşılaştırmayı engellemek için).

DECISION_PROMOTED: str = "promoted"
DECISION_HELD: str = "held"
DECISION_NEED_MORE: str = "need_more"
#: ``evaluate_promotion`` karar değerleri; ``promoted``/``held`` W10
#: ``PROMOTE``/``HOLD`` ile aynı dizgelerdir.

NEED_MORE: str = DECISION_NEED_MORE
#: Kısa takma ad (karar merdiveni sabiti).

# ------------------------------------------------------------ sabit eşikler

CONFIRM_PAIRS: int = 250
#: İlk onay kademesi: 250 eşleştirilmiş çift (250 aday + 250 şampiyon = 500 uçuş).

ESCALATE_PAIRS: int = 500
#: Belirsiz sonuçta yükseltilmiş kademe: 500 eşleştirilmiş çift (1000 uçuş).

MAX_LANDING_G: float = float(MAX_G_LIMIT)
#: İniş G'si p90 üst sınırı = 3.0 (plan.md §2 karar 16; metrics.strategy.MAX_G_LIMIT).

MAX_TD_SPEED_ERROR_KT: float = 15.0
#: Temas hızı hatası (medyan mutlak) üst sınırı: 15 kt (plan §5 D2 A4 / KAPI 2).

HARD_LANDING_TOLERANCE_RATE: float = 0.01
#: Sert iniş vetosunun oran bileşeni (D3.1; D3.2 sayı tabanlı):
#: ``allowed = max(HARD_LANDING_TOLERANCE_MIN_COUNT, RATE · n_pairs)``; veto
#: yalnız aday sert iniş sayısı şampiyonunkinden fazla VE ``cand_hl > allowed``.

HARD_LANDING_TOLERANCE_MIN_COUNT: float = 1.0
#: Sert iniş toleransının taban (asgari) olay sayısı (D3.2): 20 çiftlik
#: değerlendirmede ``allowed = max(1.0, 0.2) = 1.0`` → 1 sert iniş veto etmez,
#: 2 veto eder; 250'de ``allowed = 2.5`` → 1–2 veto yok, 3 veto; 100'de
#: ``allowed = 1.0`` → 1 yok, 2 veto. Gerekçe: oran eşiği 1/20 = %5 > %1
#: olduğundan küçük havuzda toleransı işlevsiz bırakıyordu (kullanıcı bulgusu 5).

SPEED_TRACK_RMS_TOLERANCE_PCT: float = 0.10
#: Hız takibi göreli toleransı: aday medyanı şampiyon medyanının en çok +%10'u
#: (iki tarafta da ``speed_track_rms_kt`` varsa; şampiyon medyanı > 0 şartıyla).

MAX_SPEED_TRACK_RMS_KT: float = 25.0
#: Hız takibi mutlak tavanı (25 kt) — KOŞULLU (D3 kalibrasyonu): yalnız
#: şampiyonun medyanı da tavanı sağlıyorsa (≤ 25 kt) uygulanır; şampiyon kendi
#: tabanıyla tavanı aşıyorsa (gerçek uçuşta ~107 kt) devre dışı kalır ve göreli
#: +%10 koşulu geçerlidir. Şampiyonda metrik yoksa (eski davranış) yalnız bu
#: tavan uygulanır.

MAX_DISTANCE_REL_DIFF: float = 0.02
#: Aynı senaryoda iki tarafın ``distance_nm`` göreli farkı en çok ±%2 (yakıt çifti şartı).

MIN_FUEL_COVERAGE: float = 0.5
#: Yakıt çifti kapsamı: ``n_fuel_pairs ≥ 0.5 × n_pairs`` (ve ≥ 2) — altında yakıt
#: kanıtı yetersiz sayılır (terfi yok; kademeye göre ``need_more``/``held``).

W12_CONFIDENCE: float = 0.95
#: Güven aralığı düzeyi (%95).

W12_BOOTSTRAP_SAMPLES: int = 2000
#: Eşleştirilmiş bootstrap yeniden örneklem sayısı (deterministik tohumla).

W12_BOOTSTRAP_SEED: int = 20261223
#: Bootstrap tohumu: aynı çift farkları → aynı güven aralığı (tekrarlanabilir).

# --------------------------------------------------------------- veto kodları

VETO_CRASH: str = "crash_artisi"
#: Aday kaza sayısı (``crash`` reason ya da ``crash_cause`` dolu) şampiyonunkinden fazla.

VETO_HARD_LANDING: str = "hard_landing_artisi"
#: Aday ``hard_landing`` sayısı şampiyonunkinden fazla VE izin verileni aşar:
#: ``cand_hl > max(HARD_LANDING_TOLERANCE_MIN_COUNT, RATE · n_pairs)`` (D3.2).

VETO_LANDING_G: str = "inis_g_ihlali"
#: Aday iniş G'si p90'ı (2. en yüksek) > 3.0 — YALNIZ mutlak eşik (W10 kuralı;
#: şampiyonun p90'ından yüksek olmak bilgi alanıdır, veto nedeni değildir).

VETO_TD_SPEED: str = "temas_hizi_hatasi"
#: Aday temas hızı medyan mutlak hatası > 15 kt ya da temas oranı düştü / ölçüm yok.

VETO_SPEED_TRACK: str = "hiz_takibi_yetersiz"
#: Aday hız takibi medyanı şampiyonunkinden +%10'dan kötü; ya da şampiyon da
#: ≤ 25 kt iken (ya da şampiyonda metrik yokken) aday > 25 kt; ya da adayda ölçüm yok.

_SAFETY_ORDER: tuple[str, ...] = (
    VETO_CRASH,
    VETO_HARD_LANDING,
    VETO_LANDING_G,
    VETO_TD_SPEED,
    VETO_SPEED_TRACK,
)
#: Güvenlik maddelerinin sabit rapor sırası.

# ------------------------------------------------------------- Pareto ölçütleri

PARETO_CRITERIA: tuple[str, ...] = ("fuel_per_nm_kg", "empty_kg", "landing_distance_m")
#: Pareto ölçütleri (hepsi küçük iyi): mil başına yakıt, boş kütle, iniş mesafesi.

PARETO_REQUIRED: tuple[str, ...] = ("fuel_per_nm_kg", "empty_kg")
#: Zorunlu (çekirdek) Pareto ölçütleri.

PARETO_OPTIONAL: tuple[str, ...] = ("landing_distance_m",)
#: Opsiyonel Pareto ölçütü: özet satırlarında varsa (tüm adaylarda) üçüncü ölçüt
#: olur; yoksa iki ölçütlü Pareto'ya düşülür (flight_summary şemasında bugün yok).

_EPS: float = 1e-9
#: Kayan nokta karşılaştırma toleransı (eşik sınırında yanlış veto olmasın).


# ------------------------------------------------------------------ yardımcılar


def _finite(value: Any) -> float | None:
    """Sonlu sayıyı float döndürür; bool/NaN/sonsuz/sayı dışı → None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _nonneg(value: Any) -> float | None:
    """Sonlu ve ≥ 0 sayıyı float döndürür; geçersiz/negatif → None."""
    number = _finite(value)
    if number is None or number < 0.0:
        return None
    return number


def _positive(value: Any) -> float | None:
    """Sonlu ve > 0 sayıyı float döndürür; geçersiz/sıfır/negatif → None."""
    number = _finite(value)
    if number is None or number <= 0.0:
        return None
    return number


# --------------------------------------------------------------- skor sürümü


def score_version_of(payload: Any) -> str:
    """Bir skor/karar/rapor yükünün ``score_version`` etiketini çözer.

    ``str`` verilirse aynen döner; ``Mapping`` ise boş olmayan ``score_version``
    alanı okunur, alan yoksa eski (W10) özet sayılır → ``LEGACY_SCORE_VERSION``.
    Diğer her şey ``LEGACY_SCORE_VERSION`` döner.
    """
    if isinstance(payload, str):
        return payload
    if isinstance(payload, Mapping):
        value = payload.get("score_version")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return LEGACY_SCORE_VERSION
    return LEGACY_SCORE_VERSION


def ensure_compatible_score_version(left: Any, right: Any) -> None:
    """İki skor/rapor yükünün ``score_version`` etiketi aynı değilse ``ValueError``.

    Eski (W10, ``w10-v1``) ve yeni (W12, ``w12-v2``) skorların aynı raporda /
    karşılaştırmada karışmasını engeller (plan §5 D3 A5 maddesi). Etiketler
    ``score_version_of`` ile çözülür (alanı olmayan yük → ``w10-v1``).
    """
    left_version = score_version_of(left)
    right_version = score_version_of(right)
    if left_version != right_version:
        raise ValueError(
            f"skor sürümleri uyumsuz: {left_version!r} ≠ {right_version!r} — "
            f"eski/yeni skorlar karşılaştırılamaz (W12: {SCORE_VERSION!r}, "
            f"W10 legacy: {LEGACY_SCORE_VERSION!r})"
        )


# --------------------------------------------------- satır filtreleme / eşleşme


def _row_reasons(row: Mapping[str, Any]) -> list[str]:
    """Uçuş özeti satırındaki ``failure_reasons`` listesini güvenle döndürür."""
    reasons = row.get("failure_reasons")
    if isinstance(reasons, (list, tuple)):
        return [str(reason) for reason in reasons]
    return []


def _is_crash(row: Mapping[str, Any]) -> bool:
    """Kaza tanımı (W10 ``_crash_count`` ile aynı): ``crash`` reason ya da ``crash_cause``."""
    return "crash" in _row_reasons(row) or bool(row.get("crash_cause"))


def _is_hard_landing(row: Mapping[str, Any]) -> bool:
    """Sert iniş tanımı (W10 ``_hard_landing_count`` ile aynı): ``hard_landing`` reason."""
    return "hard_landing" in _row_reasons(row)


def _is_full_success(row: Mapping[str, Any]) -> bool:
    """Uçuş tam görev başarısıyla mı tamamlandı (``outcome == "full_success"``)?"""
    outcome = row.get("outcome")
    return isinstance(outcome, str) and outcome.strip().lower() == "full_success"


def _filter_rows(rows: Any) -> tuple[list[Mapping[str, Any]], int, int]:
    """Geçerli satırları seçer: sözlük olmayanlar ve ``infra_failure`` satırları dışarıda.

    Returns:
        ``(geçerli_satırlar, infra_failure_sayısı, geçersiz_satır_sayısı)``.
    """
    kept: list[Mapping[str, Any]] = []
    infra = 0
    invalid = 0
    if rows is None:
        return kept, infra, invalid
    for row in rows:
        if not isinstance(row, Mapping):
            invalid += 1
            continue
        if row.get("infra_failure"):
            infra += 1
            continue
        kept.append(row)
    return kept, infra, invalid


def _first_by_scenario(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Mapping[str, Any]], int]:
    """Satırları ``scenario_id`` ile tekilleştirir (ilk satır kazanır; W10 kuralı)."""
    by_id: dict[str, Mapping[str, Any]] = {}
    invalid = 0
    for row in rows:
        scenario_id = row.get("scenario_id")
        if scenario_id is None or str(scenario_id).strip() == "":
            invalid += 1
            continue
        by_id.setdefault(str(scenario_id), row)
    return by_id, invalid


def _match_rows(
    candidate_rows: Any, incumbent_rows: Any
) -> dict[str, Any]:
    """Aday ve şampiyon satırlarını ``scenario_id`` kesişimiyle eşleştirir.

    ``infra_failure: True`` ve sözlük olmayan satırlar dışarıda bırakılır; aynı
    ``scenario_id`` birden çok kez geçerse ilk satır kullanılır. Eşleşmiş çiftler
    ŞAMPİYON satır sırasıyla döner (W10 ``paired_outcome_stats`` ile aynı yön).
    """
    cand_valid, cand_infra, cand_invalid_raw = _filter_rows(candidate_rows)
    inc_valid, inc_infra, inc_invalid_raw = _filter_rows(incumbent_rows)
    cand_by_id, cand_missing_id = _first_by_scenario(cand_valid)
    inc_by_id, inc_missing_id = _first_by_scenario(inc_valid)
    matched: list[tuple[str, Mapping[str, Any], Mapping[str, Any]]] = []
    for scenario_id, incumbent_row in inc_by_id.items():
        candidate_row = cand_by_id.get(scenario_id)
        if candidate_row is not None:
            matched.append((scenario_id, candidate_row, incumbent_row))
    candidate_only = sum(1 for key in cand_by_id if key not in inc_by_id)
    incumbent_only = sum(1 for key in inc_by_id if key not in cand_by_id)
    return {
        "matched": matched,
        "candidate_only": candidate_only,
        "incumbent_only": incumbent_only,
        "invalid": {
            "candidate": cand_invalid_raw + cand_missing_id,
            "incumbent": inc_invalid_raw + inc_missing_id,
        },
        "infra_excluded": {"candidate": cand_infra, "incumbent": inc_infra},
    }


def _second_highest(values: Sequence[Any]) -> float | None:
    """W10 ``second_highest`` (geçerli ≥ 0, sonlu değerlerin 2. en büyüğü)."""
    from orchestrator.selection import second_highest

    return second_highest(values)


# ------------------------------------------------------------- güvenlik kapısı


def _safety_from_pairs(
    cand_rows: Sequence[Mapping[str, Any]], inc_rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Eşleştirilmiş satır çiftleri üzerinden beş güvenlik maddesini değerlendirir.

    ``cand_rows`` ve ``inc_rows`` aynı senaryoların eşleşmiş satırlarıdır (eşit
    uzunluk). Dönüş: ``{"ok", "status", "vetoes", "n_rows", "checks",
    "thresholds"}``; ``status``: ``"ok"`` | ``"vetoed"`` (en az bir ihlal) |
    ``"unverified"`` (ihlal yok ama aday ölçümü eksik). ``vetoes`` hem ihlal
    hem doğrulanamayan maddelerin veto kodlarını sabit sırayla taşır.
    """
    thresholds = {
        "max_landing_g": float(MAX_LANDING_G),
        "max_td_speed_error_kt": float(MAX_TD_SPEED_ERROR_KT),
        "hard_landing_tolerance_rate": float(HARD_LANDING_TOLERANCE_RATE),
        "hard_landing_tolerance_min_count": float(HARD_LANDING_TOLERANCE_MIN_COUNT),
        "speed_track_rms_tolerance_pct": float(SPEED_TRACK_RMS_TOLERANCE_PCT),
        "max_speed_track_rms_kt": float(MAX_SPEED_TRACK_RMS_KT),
        "landing_g_relative_is_veto": False,
        "speed_track_abs_cap_requires_incumbent_within_cap": True,
    }
    n_rows = len(cand_rows)
    if n_rows == 0:
        return {
            "ok": False,
            "status": "unverified",
            "vetoes": [],
            "n_rows": 0,
            "checks": {},
            "thresholds": thresholds,
        }
    checks: dict[str, dict[str, Any]] = {}

    # 1) Kaza sayısı artmaz (W10 _crash_count tanımı).
    cand_crash = sum(1 for row in cand_rows if _is_crash(row))
    inc_crash = sum(1 for row in inc_rows if _is_crash(row))
    crash_violated = cand_crash > inc_crash
    checks[VETO_CRASH] = {
        "status": "violation" if crash_violated else "ok",
        "violated": bool(crash_violated),
        "candidate": int(cand_crash),
        "incumbent": int(inc_crash),
        "delta": int(cand_crash - inc_crash),
    }

    # 2) Sert iniş: sayı artmaz VE izin verilen sayıyı aşmaz (D3.2 sayı tabanlı;
    #    W10 _hard_landing_count tanımı). allowed = max(1.0, 0.01·n):
    #    20'de 1 veto yok / 2 veto; 250'de 1–2 yok / 3 veto; 100'de 1 yok / 2 veto.
    cand_hl = sum(1 for row in cand_rows if _is_hard_landing(row))
    inc_hl = sum(1 for row in inc_rows if _is_hard_landing(row))
    cand_hl_rate = float(cand_hl) / float(n_rows)
    inc_hl_rate = float(inc_hl) / float(n_rows)
    hl_allowed = float(
        max(
            HARD_LANDING_TOLERANCE_MIN_COUNT,
            HARD_LANDING_TOLERANCE_RATE * float(n_rows),
        )
    )
    hl_delta = cand_hl > inc_hl
    hl_count_exceeded = float(cand_hl) > hl_allowed
    hl_violated = bool(hl_delta and hl_count_exceeded)
    checks[VETO_HARD_LANDING] = {
        "status": "violation" if hl_violated else "ok",
        "violated": bool(hl_violated),
        "candidate": int(cand_hl),
        "incumbent": int(inc_hl),
        "delta": int(cand_hl - inc_hl),
        "candidate_rate": float(cand_hl_rate),
        "incumbent_rate": float(inc_hl_rate),
        "tolerance": float(HARD_LANDING_TOLERANCE_RATE),
        "allowed_count": float(hl_allowed),
        "count_exceeds_tolerance": bool(hl_count_exceeded),
        # Geriye uyum (D3.1 adı): D3.2'de sayı tabanlı sonucun aynısı.
        "rate_exceeded": bool(hl_count_exceeded),
    }

    # 3) İniş G'si p90'ı (2. en yüksek) ≤ 3.0 — YALNIZ mutlak eşik (W10 kuralı;
    #    D3 kalibrasyonu: şampiyonun p90'ından yüksek olmak veto nedeni değildir,
    #    yalnız ``relative_above`` bilgi alanında raporlanır).
    cand_land_vals = [
        value
        for row in cand_rows
        if (value := _nonneg(row.get("max_g_land"))) is not None
    ]
    inc_land_vals = [
        value
        for row in inc_rows
        if (value := _nonneg(row.get("max_g_land"))) is not None
    ]
    cand_land = _second_highest(cand_land_vals)
    cand_land_source: str | None = "max_g_land" if cand_land is not None else None
    if cand_land is None:
        fallback = [
            value for row in cand_rows if (value := _nonneg(row.get("max_g"))) is not None
        ]
        cand_land = _second_highest(fallback)
        cand_land_source = "max_g" if cand_land is not None else None
    inc_land = _second_highest(inc_land_vals)
    inc_land_source: str | None = "max_g_land" if inc_land is not None else None
    if inc_land is None:
        fallback = [
            value for row in inc_rows if (value := _nonneg(row.get("max_g"))) is not None
        ]
        inc_land = _second_highest(fallback)
        inc_land_source = "max_g" if inc_land is not None else None

    land_missing = cand_land is None
    land_abs = cand_land is not None and cand_land > MAX_LANDING_G + _EPS
    relative_above = (
        cand_land is not None
        and inc_land is not None
        and cand_land > inc_land + _EPS
    )
    land_violated = bool(land_missing or land_abs)
    if land_abs:
        land_status = "violation"
    elif land_missing:
        land_status = "unverified"
    else:
        land_status = "ok"
    checks[VETO_LANDING_G] = {
        "status": land_status,
        "violated": land_violated,
        "candidate_p90": None if cand_land is None else float(cand_land),
        "incumbent_p90": None if inc_land is None else float(inc_land),
        "candidate_source": cand_land_source,
        "incumbent_source": inc_land_source,
        "limit_g": float(MAX_LANDING_G),
        "abs_violation": bool(land_abs),
        "relative_above": bool(relative_above),
        "missing": bool(land_missing),
    }

    # 4) Temas hızı hatası: medyan mutlak hata ≤ 15 kt; temas oranı düşmez.
    cand_td = [
        abs(value)
        for row in cand_rows
        if (value := _finite(row.get("td_speed_error_kt"))) is not None
    ]
    inc_td = [
        abs(value)
        for row in inc_rows
        if (value := _finite(row.get("td_speed_error_kt"))) is not None
    ]
    cand_td_median = float(statistics.median(cand_td)) if cand_td else None
    inc_td_median = float(statistics.median(inc_td)) if inc_td else None
    cand_touch_ratio = (len(cand_td) / n_rows) if n_rows else 0.0
    inc_touch_ratio = (len(inc_td) / n_rows) if n_rows else 0.0
    td_missing = cand_td_median is None
    td_abs = cand_td_median is not None and cand_td_median > MAX_TD_SPEED_ERROR_KT + _EPS
    touch_drop = n_rows > 0 and cand_touch_ratio < inc_touch_ratio - 1e-12
    td_violated = bool(td_missing or td_abs or touch_drop)
    if td_abs or touch_drop:
        td_status = "violation"
    elif td_missing:
        td_status = "unverified"
    else:
        td_status = "ok"
    checks[VETO_TD_SPEED] = {
        "status": td_status,
        "violated": td_violated,
        "candidate_median_abs_kt": cand_td_median,
        "incumbent_median_abs_kt": inc_td_median,
        "limit_kt": float(MAX_TD_SPEED_ERROR_KT),
        "candidate_touchdown_ratio": float(cand_touch_ratio),
        "incumbent_touchdown_ratio": float(inc_touch_ratio),
        "candidate_touchdowns": len(cand_td),
        "incumbent_touchdowns": len(inc_td),
        "abs_violation": bool(td_abs),
        "touchdown_drop": bool(touch_drop),
        "missing": bool(td_missing),
    }

    # 5) Hız takibi: göreli +%10 (iki tarafta da medyan varsa) + KOŞULLU mutlak
    #    tavan 25 kt (yalnız şampiyon da ≤ 25 kt ise; şampiyonda metrik yoksa
    #    eski davranış: yalnız aday > 25 kt). D3 kalibrasyonu.
    cand_speed = [
        value
        for row in cand_rows
        if (value := _nonneg(row.get("speed_track_rms_kt"))) is not None
    ]
    inc_speed = [
        value
        for row in inc_rows
        if (value := _nonneg(row.get("speed_track_rms_kt"))) is not None
    ]
    cand_speed_median = float(statistics.median(cand_speed)) if cand_speed else None
    inc_speed_median = float(statistics.median(inc_speed)) if inc_speed else None
    speed_missing = cand_speed_median is None
    cap_applies = (
        inc_speed_median is None
        or inc_speed_median <= MAX_SPEED_TRACK_RMS_KT + _EPS
    )
    speed_abs = (
        cand_speed_median is not None
        and cap_applies
        and cand_speed_median > MAX_SPEED_TRACK_RMS_KT + _EPS
    )
    speed_rel = (
        cand_speed_median is not None
        and inc_speed_median is not None
        and inc_speed_median > 0.0
        and cand_speed_median
        > inc_speed_median * (1.0 + SPEED_TRACK_RMS_TOLERANCE_PCT) + _EPS
    )
    speed_violated = bool(speed_missing or speed_abs or speed_rel)
    if speed_abs or speed_rel:
        speed_status = "violation"
    elif speed_missing:
        speed_status = "unverified"
    else:
        speed_status = "ok"
    checks[VETO_SPEED_TRACK] = {
        "status": speed_status,
        "violated": speed_violated,
        "candidate_median_kt": cand_speed_median,
        "incumbent_median_kt": inc_speed_median,
        "limit_kt": float(MAX_SPEED_TRACK_RMS_KT),
        "tolerance_pct": float(SPEED_TRACK_RMS_TOLERANCE_PCT),
        "relative_limit_kt": (
            None
            if inc_speed_median is None
            else float(inc_speed_median * (1.0 + SPEED_TRACK_RMS_TOLERANCE_PCT))
        ),
        "abs_cap_applies": bool(cap_applies),
        "abs_violation": bool(speed_abs),
        "rel_violation": bool(speed_rel),
        "missing": bool(speed_missing),
    }

    vetoes = [code for code in _SAFETY_ORDER if checks[code]["violated"]]
    if any(checks[code]["status"] == "violation" for code in _SAFETY_ORDER):
        status = "vetoed"
    elif vetoes:
        status = "unverified"
    else:
        status = "ok"
    return {
        "ok": not vetoes,
        "status": status,
        "vetoes": vetoes,
        "n_rows": int(n_rows),
        "checks": checks,
        "thresholds": thresholds,
    }


def evaluate_safety(
    candidate_rows: Sequence[Mapping[str, Any]],
    incumbent_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Aday/şampiyon uçuş özetlerinden güvenlik kapısını değerlendirir (sert veto).

    Satırlar ``scenario_id`` ile eşleştirilir (``infra_failure`` satırlar
    dışarıda; ilk satır kazanır) ve tüm maddeler YALNIZ eşleşmiş çiftler
    üzerinden hesaplanır. Dönüş sözlüğü ``evaluate_promotion`` sonucundaki
    ``safety`` bloğuyla aynıdır:

    * ``ok`` / ``status`` (``"ok"`` | ``"vetoed"`` | ``"unverified"``),
    * ``vetoes`` — sabit sırayla veto kodları (ihlal ya da doğrulanamayan),
    * ``checks`` — her kod için ayrıntı: tarafların değerleri, eşik, ihlal
      bayrakları (``abs_violation`` / ``rel_violation`` / ``touchdown_drop`` /
      ``missing``; iniş G'sinde ``abs_violation`` + bilgi amaçlı
      ``relative_above``; hız takibinde ``abs_cap_applies``) ve ``status``
      (``"ok"`` | ``"violation"`` | ``"unverified"``),
    * ``n_rows`` — eşleşmiş çift sayısı, ``thresholds`` — sabit eşikler.

    Veto kodları: ``crash_artisi``, ``hard_landing_artisi``, ``inis_g_ihlali``
    (YALNIZ mutlak: p90 > 3.0), ``temas_hizi_hatasi``, ``hiz_takibi_yetersiz``
    (göreli +%10; mutlak 25 kt tavanı yalnız şampiyon da ≤ 25 kt ise / şampiyonda
    metrik yoksa). Ayrıntı ve D3 kalibrasyon notu modül docstring'indedir.
    """
    match = _match_rows(candidate_rows, incumbent_rows)
    matched = match["matched"]
    return _safety_from_pairs(
        [candidate for _, candidate, _ in matched],
        [incumbent for _, _, incumbent in matched],
    )


# ------------------------------------------------------------- yakıt çiftleri


def _row_fuel_per_nm(row: Mapping[str, Any]) -> float | None:
    """Satırın mil başına yakıtını (kg/nm) döndürür; yoksa türetir.

    Önce ``fuel_per_nm_kg`` (sonlu, ≥ 0) okunur; alan yoksa/geçersizse
    ``fuel_used_kg / distance_nm`` (ikisi de sonlu, mesafe > 0) aritmetiğiyle
    türetilir. Aksi halde ``None``.
    """
    direct = _nonneg(row.get("fuel_per_nm_kg"))
    if direct is not None:
        return direct
    fuel_used = _nonneg(row.get("fuel_used_kg"))
    distance = _positive(row.get("distance_nm"))
    if fuel_used is not None and distance is not None:
        return fuel_used / distance
    return None


def _row_route_fuel_per_nm(row: Mapping[str, Any]) -> float | None:
    """Sabit rotadaki yakıt (``fuel_route_kg``), rota mili başına; yoksa ``None``."""
    route = _nonneg(row.get("fuel_route_kg"))
    return None if route is None else route / MISSION_ROUTE_NM


def row_fuel_per_nm(row: Mapping[str, Any]) -> float | None:
    """Rapor yakıtı (kg/nm): sabit rota değeri, yoksa eski ham mil başına yakıt."""
    route = _row_route_fuel_per_nm(row)
    return _row_fuel_per_nm(row) if route is None else route


def _fuel_pairs_from_matched(
    matched: Sequence[tuple[str, Mapping[str, Any], Mapping[str, Any]]],
) -> dict[str, Any]:
    """Eşleşmiş çiftlerden yakıt kıyası setini kurar (ortak tamamlanan + mesafe ±%2).

    Kural (docstring'de ayrıntılı): çift yakıt setine girer ancak iki taraf da
    ``full_success`` ve iki tarafta da ``fuel_per_nm_kg`` geçerli (yoksa
    ``fuel_used_kg / distance_nm``) ve iki tarafta da ``distance_nm`` varsa
    göreli fark ±%2 içindeyse. Çift farkı ``d_i = aday − şampiyon`` (negatif =
    aday daha az yakıt).
    """
    pairs: list[dict[str, Any]] = []
    diffs: list[float] = []
    n_both_full = 0
    n_excluded_outcome = 0
    n_excluded_missing = 0
    n_excluded_distance = 0
    for scenario_id, cand_row, inc_row in matched:
        if not (_is_full_success(cand_row) and _is_full_success(inc_row)):
            n_excluded_outcome += 1
            continue
        n_both_full += 1
        cand_fuel = _row_route_fuel_per_nm(cand_row)
        inc_fuel = _row_route_fuel_per_nm(inc_row)
        # Sabit rota değeri yalnız iki tarafta da varsa kullanılır; karışık
        # çift ham mil başına yakıta düşer (iki ayrı ölçüt kıyaslanmaz).
        fixed_route = cand_fuel is not None and inc_fuel is not None
        if not fixed_route:
            cand_fuel = _row_fuel_per_nm(cand_row)
            inc_fuel = _row_fuel_per_nm(inc_row)
        if cand_fuel is None or inc_fuel is None:
            n_excluded_missing += 1
            continue
        cand_dist = _positive(cand_row.get("distance_nm"))
        inc_dist = _positive(inc_row.get("distance_nm"))
        distance_rel_diff: float | None = None
        if cand_dist is not None and inc_dist is not None:
            distance_rel_diff = (cand_dist - inc_dist) / inc_dist
            if (
                not fixed_route
                and abs(distance_rel_diff) > MAX_DISTANCE_REL_DIFF + 1e-12
            ):
                n_excluded_distance += 1
                continue
        delta = cand_fuel - inc_fuel
        diffs.append(delta)
        pairs.append(
            {
                "scenario_id": scenario_id,
                "candidate_fuel_per_nm_kg": float(cand_fuel),
                "incumbent_fuel_per_nm_kg": float(inc_fuel),
                "delta_kg_per_nm": float(delta),
                "candidate_fuel_used_kg": _nonneg(cand_row.get("fuel_used_kg")),
                "incumbent_fuel_used_kg": _nonneg(inc_row.get("fuel_used_kg")),
                "candidate_distance_nm": cand_dist,
                "incumbent_distance_nm": inc_dist,
                "distance_rel_diff": distance_rel_diff,
                "fixed_route": fixed_route,
            }
        )
    return {
        "pairs": pairs,
        "diffs": diffs,
        "n_matched": len(matched),
        "n_both_full_success": n_both_full,
        "n_fuel_pairs": len(diffs),
        "n_excluded_outcome": n_excluded_outcome,
        "n_excluded_missing_fuel": n_excluded_missing,
        "n_excluded_distance": n_excluded_distance,
    }


def collect_fuel_pairs(
    candidate_rows: Sequence[Mapping[str, Any]],
    incumbent_rows: Sequence[Mapping[str, Any]],
    *,
    max_pairs: int | None = None,
) -> dict[str, Any]:
    """Yakıt kıyası setini (yalnız iki tarafın da tamamladığı çiftler) döndürür.

    Eşleşme ``scenario_id`` iledir (``infra_failure`` dışarıda, ilk satır
    kazanır; şampiyon satır sırası). Yakıt çifti şartları:

    1. İki tarafta da ``outcome == "full_success"`` (tam görev tamamlandı;
       ``partial_success`` = go-around/yarım → yakıt kıyasına girmez).
    2. İki tarafta da ``fuel_per_nm_kg`` geçerli (sonlu, ≥ 0; alan yoksa
       ``fuel_used_kg / distance_nm``, mesafe > 0).
    3. İki tarafta da ``distance_nm`` varsa göreli fark ±%2 içinde
       (``MAX_DISTANCE_REL_DIFF``); dışındaki çift yakıt setinden çıkarılır.
       Distancesi eksik çift kabul edilir (hız şartı güvenlik kapısındadır).

    Args:
        candidate_rows: Aday uçuş özeti satırları.
        incumbent_rows: Şampiyonun aynı havuzdaki uçuş özeti satırları.
        max_pairs: Verilirse ilk ``max_pairs`` eşleşmiş çift değerlendirilir.

    Returns:
        ``{"pairs", "diffs", "n_matched", "n_both_full_success", "n_fuel_pairs",
        "n_excluded_outcome", "n_excluded_missing_fuel", "n_excluded_distance"}``
        — ``pairs`` her çift için tarafların yakıt/mesafe değerleri ve
        ``delta_kg_per_nm`` (aday − şampiyon) alanlarını taşır.
    """
    if max_pairs is not None and int(max_pairs) < 0:
        raise ValueError(f"max_pairs negatif olamaz: {max_pairs!r}")
    matched = _match_rows(candidate_rows, incumbent_rows)["matched"]
    if max_pairs is not None:
        matched = matched[: int(max_pairs)]
    return _fuel_pairs_from_matched(matched)


# ------------------------------------------------------------------ bootstrap


def _quantile(sorted_values: Sequence[float], q: float) -> float:
    """Sıralı dizinin ``q`` (0..1) yüzdelik değeri (doğrusal interpolasyon)."""
    count = len(sorted_values)
    if count == 1:
        return float(sorted_values[0])
    position = q * (count - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(sorted_values[lower])
    fraction = position - lower
    return float(
        sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction
    )


def _bootstrap_mean_ci(
    diffs: Sequence[float],
    *,
    samples: int,
    seed: int,
    confidence: float,
) -> list[float] | None:
    """Eşleştirilmiş farkların ortalama farkı için yüzdelik bootstrap GA'sı.

    Deterministik: aynı ``diffs`` + tohum + örneklem sayısı → aynı aralık.
    ``len(diffs) < 2`` ise ``None`` (tek çiftten güven aralığı üretilmez).
    """
    count = len(diffs)
    if count < 2:
        return None
    rng = random.Random(int(seed))
    population = [float(value) for value in diffs]
    means: list[float] = []
    choices = rng.choices
    divisor = float(count)
    for _ in range(int(samples)):
        means.append(sum(choices(population, k=count)) / divisor)
    means.sort()
    tail = (1.0 - float(confidence)) / 2.0
    return [_quantile(means, tail), _quantile(means, 1.0 - tail)]


# -------------------------------------------------------------------- Pareto


def _pareto_value(value: Any) -> float | None:
    """Pareto ölçüt değeri: sonlu sayı ya da None."""
    return _finite(value)


def pareto_dominates(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
    criteria: Sequence[str] | None = None,
) -> bool:
    """``left``, ``right``'ı Pareto anlamında baskınlıyor mu (hepsi küçük iyi)?

    Tüm ölçütlerde ``left ≤ right`` ve en az birinde ``left < right`` ise
    ``True``. Eksik/geçersiz değer ``+sonsuz`` (en kötü) sayılır: eksik değerli
    taraf baskınlık kuramaz; karşı taraf eksikse diğer ölçütler de uygunsa
    baskınlık kurulabilir. ``criteria`` verilmezse ``PARETO_CRITERIA``.
    """
    names = list(PARETO_CRITERIA if criteria is None else criteria)
    if not names:
        return False
    strictly_better = False
    for name in names:
        left_raw = _pareto_value(left.get(name))
        right_raw = _pareto_value(right.get(name))
        left_value = math.inf if left_raw is None else left_raw
        right_value = math.inf if right_raw is None else right_raw
        if left_value > right_value:
            return False
        if left_value < right_value:
            strictly_better = True
    return strictly_better


def _candidate_entries(candidates: Any) -> list[tuple[str, Mapping[str, Any]]]:
    """``pareto_rank`` girdisini ``(kimlik, sözlük)`` listesine normalleştirir."""
    entries: list[tuple[str, Mapping[str, Any]]] = []
    if isinstance(candidates, Mapping):
        for key, value in candidates.items():
            if not isinstance(value, Mapping):
                raise TypeError(
                    f"pareto_rank: aday sözlüğü olmalı ({key!r} → {type(value).__name__})"
                )
            entries.append((str(key), value))
    elif isinstance(candidates, Sequence) and not isinstance(candidates, (str, bytes)):
        for index, item in enumerate(candidates):
            if not isinstance(item, Mapping):
                raise TypeError(
                    f"pareto_rank: aday sözlüğü olmalı ({index}. öğe: {type(item).__name__})"
                )
            raw_id = item.get("candidate_id", item.get("id", item.get("name")))
            entries.append((str(index) if raw_id is None else str(raw_id), item))
    else:
        raise TypeError(
            "pareto_rank: aday listesi ya da kimlik→sözlük eşlemesi olmalı; "
            f"gelen: {type(candidates).__name__}"
        )
    ids = [entry[0] for entry in entries]
    if len(set(ids)) != len(ids):
        raise ValueError(f"pareto_rank: yinelenen aday kimliği: {ids!r}")
    return entries


def _candidate_metric(item: Mapping[str, Any], name: str) -> float | None:
    """Aday sözlüğünden ölçüt değerini okur (üst düzey ya da ``metrics``/``values``/``summary``)."""
    raw = item.get(name)
    if raw is None:
        for nested_key in ("metrics", "values", "summary"):
            nested = item.get(nested_key)
            if isinstance(nested, Mapping) and nested.get(name) is not None:
                raw = nested.get(name)
                break
    return _pareto_value(raw)


def pareto_rank(
    candidates: Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
    *,
    criteria: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Adayları Pareto katmanlarına ayırır (hepsi küçük iyi; katman 0 = ön cephe).

    Girdi: aday sözlüklerinin dizisi (kimlik ``candidate_id`` / ``id`` /
    ``name``, yoksa sıra numarası) ya da ``{kimlik: sözlük}`` eşlemesi. Ölçüt
    değerleri aday sözlüğünün üst düzeyinde (ya da ``metrics`` / ``values`` /
    ``summary`` alt sözlüğünde) aranır.

    Aktif ölçütler (``criteria=None``): ``fuel_per_nm_kg`` ve ``empty_kg``
    adaylardan en az birinde sonlu değer taşıyorsa aktif; opsiyonel
    ``landing_distance_m`` yalnız çekirdek ölçütü olan TÜM adaylarda sonluysa
    aktif (üçüncü ölçüt), değilse yok sayılır (``ignored_optional``) → iki
    ölçütlü Pareto. Açık ``criteria`` verilirse tam o liste kullanılır.

    Aktif ölçütlerden birinde değeri eksik/geçersiz aday sıralamaya girmez
    (``excluded``). Kalan adaylar ardışık baskınlık katmanlarına ayrılır:
    katman 0 = hiçbir adayın baskınlamadığı ön cephe; katman k = kalanların
    ön cephesi...

    Returns:
        ``{"criteria", "layers", "front", "ranks", "dominated_by", "values",
        "excluded", "ignored_optional"}``:

        * ``criteria`` — aktif ölçüt adları (küçük iyi),
        * ``layers`` — ``[[kimlik, ...], ...]`` katman 0 ön cephe,
        * ``front`` — ``layers[0]`` (kopya),
        * ``ranks`` — ``{kimlik: katman_indeksi}``,
        * ``dominated_by`` — ``{kimlik: [baskınlayan_kimlikler]}`` (sıralı),
        * ``values`` — ``{kimlik: {ölçüt: değer_ya_da_None}}``,
        * ``excluded`` — ``{kimlik: gerekçe}`` (ör. ``"eksik_kriter:empty_kg"``),
        * ``ignored_optional`` — kapsam dışı kalan opsiyonel ölçütler.
    """
    entries = _candidate_entries(candidates)
    requested = tuple(PARETO_CRITERIA if criteria is None else criteria)
    raw_values: dict[str, dict[str, float | None]] = {
        candidate_id: {
            name: _candidate_metric(item, name) for name in requested
        }
        for candidate_id, item in entries
    }
    if not entries:
        return {
            "criteria": [],
            "layers": [],
            "front": [],
            "ranks": {},
            "dominated_by": {},
            "values": {},
            "excluded": {},
            "ignored_optional": [],
        }

    ignored_optional: list[str] = []
    if criteria is not None:
        active = list(requested)
    else:
        active_set: set[str] = set()
        for name in PARETO_REQUIRED:
            if any(raw_values[cid][name] is not None for cid in raw_values):
                active_set.add(name)
        primary_ids = [
            cid
            for cid in raw_values
            if any(raw_values[cid][name] is not None for name in PARETO_REQUIRED)
        ]
        for name in PARETO_OPTIONAL:
            if primary_ids and all(
                raw_values[cid][name] is not None for cid in primary_ids
            ):
                active_set.add(name)
            elif any(raw_values[cid][name] is not None for cid in raw_values):
                ignored_optional.append(name)
        active = [name for name in PARETO_CRITERIA if name in active_set]
    if not active:
        raise ValueError(
            "pareto_rank: adaylarda ölçülebilir Pareto kriteri yok "
            f"(aranan: {list(requested)})"
        )

    excluded: dict[str, str] = {}
    eligible: list[str] = []
    for candidate_id in raw_values:
        missing = [name for name in active if raw_values[candidate_id][name] is None]
        if missing:
            excluded[candidate_id] = "eksik_kriter:" + ",".join(missing)
        else:
            eligible.append(candidate_id)

    dominated_by: dict[str, list[str]] = {candidate_id: [] for candidate_id in eligible}
    for other in eligible:
        for candidate_id in eligible:
            if other == candidate_id:
                continue
            if pareto_dominates(raw_values[other], raw_values[candidate_id], active):
                dominated_by[candidate_id].append(other)

    layers: list[list[str]] = []
    ranks: dict[str, int] = {}
    remaining = list(eligible)
    while remaining:
        front = [
            candidate_id
            for candidate_id in remaining
            if not any(dominator in remaining for dominator in dominated_by[candidate_id])
        ]
        if not front:  # pragma: no cover — baskınlık döngüsüz (katı kısmi sıra)
            front = [remaining[0]]
        layer_index = len(layers)
        for candidate_id in front:
            ranks[candidate_id] = layer_index
        layers.append(front)
        front_set = set(front)
        remaining = [candidate_id for candidate_id in remaining if candidate_id not in front_set]

    return {
        "criteria": active,
        "layers": layers,
        "front": list(layers[0]) if layers else [],
        "ranks": ranks,
        "dominated_by": dominated_by,
        "values": {
            candidate_id: {
                name: raw_values[candidate_id][name] for name in active
            }
            for candidate_id in raw_values
        },
        "excluded": excluded,
        "ignored_optional": ignored_optional,
    }


# ------------------------------------------------------------ metalar / Pareto özeti


def _meta_metric(meta: Any, name: str, *, positive: bool = False) -> float | None:
    """Meta sözlüğünden ölçüt değeri okur (üst düzey, ``mass``, ``aircraft_def``, ...).

    Desteklenen konumlar: ``meta[name]``, ``meta["mass"][name]``,
    ``meta["aircraft_def"][name]``, ``meta["aircraft_def"]["mass"][name]``,
    ``meta["metrics"][name]``, ``meta["summary"][name]``. İlk geçerli değer kazanır.
    """
    if not isinstance(meta, Mapping):
        return None
    parse = _positive if positive else _nonneg
    sources: list[Mapping[str, Any]] = [meta]
    for nested_key in ("mass", "aircraft_def", "metrics", "summary"):
        nested = meta.get(nested_key)
        if isinstance(nested, Mapping):
            sources.append(nested)
            if nested_key == "aircraft_def":
                deep_mass = nested.get("mass")
                if isinstance(deep_mass, Mapping):
                    sources.append(deep_mass)
    for source in sources:
        parsed = parse(source.get(name))
        if parsed is not None:
            return parsed
    return None


def _empty_mass_kg(meta: Any, rows: Sequence[Mapping[str, Any]]) -> float | None:
    """Boş kütleyi (kg) meta sözlüğünden, yoksa satırlardaki ``empty_kg`` medyanından okur.

    ``mass_kg`` (görev kütlesi, yakıt dâhil) boş kütle yerine KULLANILMAZ.
    """
    value = _meta_metric(meta, "empty_kg", positive=True)
    if value is not None:
        return value
    row_values = [
        parsed
        for row in rows
        if (parsed := _positive(row.get("empty_kg"))) is not None
    ]
    if row_values:
        return float(statistics.median(row_values))
    return None


def _landing_distance_m(meta: Any, rows: Sequence[Mapping[str, Any]]) -> float | None:
    """İniş mesafesini (m) satırlardaki ``landing_distance_m`` medyanından, yoksa metadan okur.

    ``flight_summary`` şemasında ve §4 ortak alan listesinde bu alan yoktur;
    gelmedikçe ``None`` döner (Pareto iki ölçütlü kalır).
    """
    row_values = [
        parsed
        for row in rows
        if (parsed := _positive(row.get("landing_distance_m"))) is not None
    ]
    if row_values:
        return float(statistics.median(row_values))
    return _meta_metric(meta, "landing_distance_m", positive=True)


def _pareto_summary(
    cand_fuel: float | None,
    inc_fuel: float | None,
    cand_empty: float | None,
    inc_empty: float | None,
    cand_land: float | None,
    inc_land: float | None,
) -> dict[str, Any]:
    """Aday/şampiyon Pareto bloğunu kurar (ortak ölçütler; eksikse iki ölçütlü)."""
    candidate_values: dict[str, float | None] = {
        "fuel_per_nm_kg": cand_fuel,
        "empty_kg": cand_empty,
        "landing_distance_m": cand_land,
    }
    incumbent_values: dict[str, float | None] = {
        "fuel_per_nm_kg": inc_fuel,
        "empty_kg": inc_empty,
        "landing_distance_m": inc_land,
    }
    shared = [
        name
        for name in PARETO_CRITERIA
        if candidate_values[name] is not None and incumbent_values[name] is not None
    ]
    landing_used = "landing_distance_m" in shared
    part = [name for name in PARETO_REQUIRED if name in shared]
    if not shared:
        note = (
            "ortak Pareto ölçütü yok (yakıt ve/veya boş kütle eksik) → Pareto kıyası yapılamadı"
        )
    elif landing_used:
        note = "3 ölçütlü Pareto: " + ", ".join(shared)
    else:
        note = (
            "2 ölçütlü Pareto: " + ", ".join(part)
            + " — landing_distance_m (iniş mesafesi) özet satırlarında/meta'da yok; "
            "üçüncü ölçüt bu dalgada devre dışı"
        )
    block: dict[str, Any] = {
        "criteria_all": list(PARETO_CRITERIA),
        "shared_criteria": shared,
        "candidate": candidate_values,
        "incumbent": incumbent_values,
        "candidate_dominates": None,
        "incumbent_dominates": None,
        "layers": None,
        "front": None,
        "ranks": None,
        "landing_distance_used": bool(landing_used),
        "note": note,
    }
    if not shared:
        return block
    ranking = pareto_rank(
        [
            {"candidate_id": "candidate", **{name: candidate_values[name] for name in shared}},
            {"candidate_id": "incumbent", **{name: incumbent_values[name] for name in shared}},
        ],
        criteria=shared,
    )
    block["candidate_dominates"] = pareto_dominates(
        candidate_values, incumbent_values, shared
    )
    block["incumbent_dominates"] = pareto_dominates(
        incumbent_values, candidate_values, shared
    )
    block["layers"] = ranking["layers"]
    block["front"] = ranking["front"]
    block["ranks"] = ranking["ranks"]
    return block


def _fmt(value: Any, spec: str = ".3f") -> str:
    """İsteğe bağlı sayıyı biçimler; None için kısa çizgi döner."""
    if value is None:
        return "-"
    return format(float(value), spec)


def _veto_detail_lines(safety: Mapping[str, Any]) -> list[str]:
    """Veto kodlarının insan-okur ayrıntı satırlarını üretir (``reasons`` için)."""
    checks = safety.get("checks")
    if not isinstance(checks, Mapping):
        return []
    lines: list[str] = []
    for code in safety.get("vetoes", []):
        check = checks.get(code)
        if not isinstance(check, Mapping):
            continue
        status = check.get("status")
        suffix = " [ölçüm yok → doğrulanamadı]" if status == "unverified" else ""
        if code == VETO_CRASH:
            lines.append(
                f"{code}: aday {check.get('candidate')} > şampiyon {check.get('incumbent')} "
                f"kaza{suffix}"
            )
        elif code == VETO_HARD_LANDING:
            lines.append(
                f"{code}: aday {check.get('candidate')} > şampiyon {check.get('incumbent')} "
                f"sert iniş (izin edilen {_fmt(check.get('allowed_count'), '.2f')} = "
                f"max(1, tolerans {_fmt(check.get('tolerance'), '.3f')}·n); oran "
                f"{_fmt(check.get('candidate_rate'), '.3f')}; sayı aşıldı="
                f"{check.get('count_exceeds_tolerance')}){suffix}"
            )
        elif code == VETO_LANDING_G:
            lines.append(
                f"{code}: aday p90 {_fmt(check.get('candidate_p90'))} G vs şampiyon "
                f"{_fmt(check.get('incumbent_p90'))} G "
                f"(eşik {_fmt(check.get('limit_g'), '.1f')} G; "
                f"abs={check.get('abs_violation')}, "
                f"relative_above={check.get('relative_above')}, "
                f"missing={check.get('missing')}){suffix}"
            )
        elif code == VETO_TD_SPEED:
            lines.append(
                f"{code}: aday medyan |hata| "
                f"{_fmt(check.get('candidate_median_abs_kt'), '.2f')} kt "
                f"(eşik {_fmt(check.get('limit_kt'), '.1f')} kt), temas oranı "
                f"{_fmt(check.get('candidate_touchdown_ratio'), '.3f')} vs şampiyon "
                f"{_fmt(check.get('incumbent_touchdown_ratio'), '.3f')}{suffix}"
            )
        elif code == VETO_SPEED_TRACK:
            lines.append(
                f"{code}: aday medyan {_fmt(check.get('candidate_median_kt'), '.2f')} kt "
                f"vs şampiyon "
                f"{_fmt(check.get('incumbent_median_kt'), '.2f')} kt (göreli sınır "
                f"{_fmt(check.get('relative_limit_kt'), '.2f')} kt, mutlak tavan "
                f"{_fmt(check.get('limit_kt'), '.1f')} kt, tavan uygulanır="
                f"{check.get('abs_cap_applies')}){suffix}"
            )
        else:
            lines.append(f"{code}: {status}{suffix}")
    return lines


# ------------------------------------------------------------------ terfi kararı


def evaluate_promotion(
    candidate_rows: Sequence[Mapping[str, Any]],
    incumbent_rows: Sequence[Mapping[str, Any]],
    *,
    candidate_meta: Mapping[str, Any] | None = None,
    incumbent_meta: Mapping[str, Any] | None = None,
    n_flights: int | None = None,
    max_pairs: int | None = None,
    bootstrap_seed: int = W12_BOOTSTRAP_SEED,
    bootstrap_samples: int = W12_BOOTSTRAP_SAMPLES,
    confidence: float = W12_CONFIDENCE,
) -> dict[str, Any]:
    """W12 terfi kararı: güvenlik kapısı → yakıt GA'sı → 250/500 kademesi.

    Girdi satırları uçuş özeti sözlükleridir: ``scenario_id``, ``outcome``,
    ``failure_reasons``, ``max_g_land`` (yoksa ``max_g``), ``td_speed_error_kt``,
    ``speed_track_rms_kt``, ``fuel_per_nm_kg`` (yoksa ``fuel_used_kg`` /
    ``distance_nm``), ``fuel_used_kg``, ``distance_nm``, opsiyonel
    ``landing_distance_m`` / ``empty_kg``. ``infra_failure: True`` satırlar
    dışarıda kalır. ``candidate_meta`` / ``incumbent_meta``: boş kütle
    (``empty_kg``; ``mass.empty_kg`` / ``aircraft_def.mass.empty_kg`` da kabul)
    ve opsiyonel ``landing_distance_m`` için; ikisinde de açık ``score_version``
    varsa ve farklıysa ``ValueError``.

    Örnekleme kademesi: ``n_pairs`` bu çağrıda kullanılan eşleşmiş çift sayısıdır
    (eşleşme ``scenario_id`` kesişimi; şampiyon satır sırası). ``n_flights``
    verilirse kademe bütçesi toplam uçuş sayısıdır (aday + şampiyon; çift üst
    sınırı ``n_flights // 2``), ``max_pairs`` doğrudan çift üst sınırıdır; ikisi
    de verilirse küçüğü uygulanır (ör. 500 çiftlik havuzda 250 kademesini
    sınamak için ``max_pairs=250`` ya da ``n_flights=500``). ``n_candidate_only``
    / ``n_incumbent_only`` / ``n_pairs_available`` sınırlamadan ÖNCEKİ havuzu
    anlatır.

    Karar (ayrıntı modül docstring'inde):

    * güvenlik vetosu → ``held`` (``next_n=None``),
    * ``n_pairs == 0`` → ``need_more``, ``next_n=250``,
    * yakıt GA'sı tamamen < 0 ve ``n_pairs ≥ 250`` → ``promoted``,
    * yakıt GA'sı tamamen < 0 ama ``n_pairs < 250`` → ``need_more``, ``next_n=250``,
    * yakıt GA'sı tamamen > 0 → ``held`` (anlamlı gerileme),
    * belirsiz (GA sıfırı içeriyor) ya da yakıt kanıtı yetersiz:
      ``n_pairs < 250`` → ``need_more``/``next_n=250``; ``250 ≤ n_pairs < 500`` →
      ``need_more``/``next_n=500``; ``n_pairs ≥ 500`` → ``held``.

    Returns:
        Sözlük: ``decision`` (``"promoted"`` | ``"held"`` | ``"need_more"``),
        ``next_n`` (250 | 500 | None — hedef kademedeki TOPLAM çift sayısı),
        ``flights_needed`` (``next_n − n_pairs`` ya da None), ``veto_reasons``,
        ``fuel_delta_kg_per_nm`` (aday − şampiyon; negatif = aday daha az
        yakıt; yakıt çifti yoksa None), ``fuel_ci95`` ([lo, hi] ya da None),
        ``fuel_rel_delta`` (``fuel_delta / ortalama şampiyon fuel_per_nm``),
        ``n_pairs``, ``n_candidate_only``, ``n_incumbent_only``, ``pareto``,
        ``safety``, ``score_version`` (``"w12-v2"``), ``reasons`` (Türkçe
        gerekçe satırları) ve ek rapor alanları (``n_fuel_pairs``,
        ``n_fuel_excluded_*``, ``fuel_candidate_mean_kg_per_nm``,
        ``fuel_incumbent_mean_kg_per_nm``, ``outcome_stats``, ``sample_ok``,
        ``rung``, ``fuel_coverage_ok``, ``bootstrap``, ``thresholds``, ...).
    """
    if not (0.0 < float(confidence) < 1.0):
        raise ValueError(f"confidence (0, 1) aralığında olmalı: {confidence!r}")
    if int(bootstrap_samples) < 1:
        raise ValueError(f"bootstrap_samples en az 1 olmalı: {bootstrap_samples!r}")
    if max_pairs is not None and int(max_pairs) < 0:
        raise ValueError(f"max_pairs negatif olamaz: {max_pairs!r}")
    if n_flights is not None and int(n_flights) < 0:
        raise ValueError(f"n_flights negatif olamaz: {n_flights!r}")
    if (
        isinstance(candidate_meta, Mapping)
        and isinstance(incumbent_meta, Mapping)
        and "score_version" in candidate_meta
        and "score_version" in incumbent_meta
    ):
        ensure_compatible_score_version(candidate_meta, incumbent_meta)

    match = _match_rows(candidate_rows, incumbent_rows)
    matched_all = match["matched"]
    n_pairs_available = len(matched_all)

    cap: int | None = None
    if max_pairs is not None:
        cap = int(max_pairs)
    if n_flights is not None:
        stage_cap = int(n_flights) // 2
        cap = stage_cap if cap is None else min(cap, stage_cap)
    matched = matched_all if cap is None else matched_all[:cap]
    n_pairs = len(matched)
    cand_used = [candidate for _, candidate, _ in matched]
    inc_used = [incumbent for _, _, incumbent in matched]

    # 1) Güvenlik kapısı (sert veto).
    safety = _safety_from_pairs(cand_used, inc_used)
    veto_reasons = list(safety["vetoes"]) if n_pairs > 0 else []

    # 2) Yakıt çiftleri ve güven aralığı.
    fuel = _fuel_pairs_from_matched(matched)
    diffs = fuel["diffs"]
    n_fuel_pairs = len(diffs)
    fuel_delta_kg_per_nm: float | None = None
    fuel_rel_delta: float | None = None
    fuel_ci95: list[float] | None = None
    cand_fuel_mean: float | None = None
    inc_fuel_mean: float | None = None
    if n_fuel_pairs > 0:
        fuel_delta_kg_per_nm = float(sum(diffs) / n_fuel_pairs)
        cand_fuel_mean = float(
            sum(pair["candidate_fuel_per_nm_kg"] for pair in fuel["pairs"]) / n_fuel_pairs
        )
        inc_fuel_mean = float(
            sum(pair["incumbent_fuel_per_nm_kg"] for pair in fuel["pairs"]) / n_fuel_pairs
        )
        if inc_fuel_mean > 0.0:
            fuel_rel_delta = float(fuel_delta_kg_per_nm / inc_fuel_mean)
        fuel_ci95 = _bootstrap_mean_ci(
            diffs,
            samples=int(bootstrap_samples),
            seed=int(bootstrap_seed),
            confidence=float(confidence),
        )

    # 3) İkincil: W10 eşleştirilmiş sonuç istatistikleri (b/c, SE, McNemar p).
    outcome_stats: dict[str, Any] | None = None
    if n_pairs > 0:
        from orchestrator.selection import paired_outcome_stats

        outcome_stats = paired_outcome_stats(cand_used, inc_used)

    # 4) Pareto bloğu (yakıt ortalaması + boş kütle + opsiyonel iniş mesafesi).
    cand_empty = _empty_mass_kg(candidate_meta, cand_used)
    inc_empty = _empty_mass_kg(incumbent_meta, inc_used)
    cand_land = _landing_distance_m(candidate_meta, cand_used)
    inc_land = _landing_distance_m(incumbent_meta, inc_used)
    pareto = _pareto_summary(
        cand_fuel_mean, inc_fuel_mean, cand_empty, inc_empty, cand_land, inc_land
    )

    # 5) Karar merdiveni.
    sample_ok = n_pairs >= CONFIRM_PAIRS
    fuel_coverage_ok = (
        n_pairs > 0
        and n_fuel_pairs >= 2
        and (n_fuel_pairs / n_pairs) >= MIN_FUEL_COVERAGE - 1e-12
    )
    if n_pairs < CONFIRM_PAIRS:
        rung = "insufficient"
    elif n_pairs < ESCALATE_PAIRS:
        rung = "confirm250"
    else:
        rung = "confirm500"

    next_n: int | None = None
    reasons: list[str] = []
    if n_pairs == 0:
        decision = NEED_MORE
        next_n = CONFIRM_PAIRS
        reasons.append(
            "eşleştirilmiş geçerli uçuş çifti yok (n_pairs=0; infra_failure / eksik "
            f"scenario_id dışarıda) → need_more: ilk onay kademesi {CONFIRM_PAIRS} çift"
        )
    elif veto_reasons:
        decision = DECISION_HELD
        reasons.append(
            "güvenlik vetosu: " + ", ".join(veto_reasons) + " → terfi yok (şampiyon korunur)"
        )
        reasons.extend(_veto_detail_lines(safety))
    elif fuel_coverage_ok and fuel_ci95 is not None:
        ci_lo, ci_hi = float(fuel_ci95[0]), float(fuel_ci95[1])
        delta = float(fuel_delta_kg_per_nm)  # type: ignore[arg-type]
        rel_text = (
            "—" if fuel_rel_delta is None else f"{fuel_rel_delta * 100.0:+.2f}%"
        )
        if ci_hi < 0.0:
            if sample_ok:
                decision = DECISION_PROMOTED
                reasons.append(
                    f"yakıt anlamlı iyileşme: Δ={delta:+.5f} kg/nm ({rel_text}), GA%95="
                    f"[{ci_lo:+.5f}, {ci_hi:+.5f}] tamamen < 0; güvenlik kapısı geçildi; "
                    f"n_pairs={n_pairs} ≥ {CONFIRM_PAIRS} → terfi (şampiyon değişir)"
                )
            else:
                decision = NEED_MORE
                next_n = CONFIRM_PAIRS
                reasons.append(
                    f"yakıt iyileşmesi anlamlı (Δ={delta:+.5f}, GA%95=[{ci_lo:+.5f}, "
                    f"{ci_hi:+.5f}]) ancak n_pairs={n_pairs} < {CONFIRM_PAIRS}: örneklem "
                    f"yetersiz → need_more (hedef {CONFIRM_PAIRS} çift)"
                )
        elif ci_lo > 0.0:
            decision = DECISION_HELD
            reasons.append(
                f"yakıt anlamlı gerileme: Δ={delta:+.5f} kg/nm ({rel_text}), GA%95="
                f"[{ci_lo:+.5f}, {ci_hi:+.5f}] tamamen > 0 → terfi yok"
            )
        elif n_pairs < CONFIRM_PAIRS:
            decision = NEED_MORE
            next_n = CONFIRM_PAIRS
            reasons.append(
                f"GA%95 [{ci_lo:+.5f}, {ci_hi:+.5f}] sıfırı içeriyor (belirsiz) ve "
                f"n_pairs={n_pairs} < {CONFIRM_PAIRS} → need_more (hedef {CONFIRM_PAIRS} çift)"
            )
        elif n_pairs < ESCALATE_PAIRS:
            decision = NEED_MORE
            next_n = ESCALATE_PAIRS
            reasons.append(
                f"GA%95 [{ci_lo:+.5f}, {ci_hi:+.5f}] sıfırı içeriyor (belirsiz; Δ="
                f"{delta:+.5f}, {rel_text}) → {ESCALATE_PAIRS} çifte çıkar (need_more)"
            )
        else:
            decision = DECISION_HELD
            reasons.append(
                f"GA%95 [{ci_lo:+.5f}, {ci_hi:+.5f}] sıfırı içeriyor; {ESCALATE_PAIRS} çiftte "
                f"de anlamlı değil (Δ={delta:+.5f}, {rel_text}) → terfi yok"
            )
    else:
        if n_pairs < CONFIRM_PAIRS:
            decision = NEED_MORE
            next_n = CONFIRM_PAIRS
        elif n_pairs < ESCALATE_PAIRS:
            decision = NEED_MORE
            next_n = ESCALATE_PAIRS
        else:
            decision = DECISION_HELD
        coverage_pct = MIN_FUEL_COVERAGE * 100.0
        reasons.append(
            f"yakıt kanıtı yetersiz: n_fuel_pairs={n_fuel_pairs}, n_pairs={n_pairs} "
            f"(kapsam eşiği %{coverage_pct:.0f} ve en az 2 çift) → "
            + (
                f"need_more (hedef {next_n} çift)"
                if decision == NEED_MORE
                else "terfi yok (held)"
            )
        )

    if outcome_stats is not None:
        se_value = outcome_stats.get("se")
        reasons.append(
            "ikincil (W10 paired_outcome_stats): "
            f"b={outcome_stats.get('b')}, c={outcome_stats.get('c')}, "
            f"delta_flight_score={_fmt(outcome_stats.get('delta_flight_score'), '+.5f')}, "
            f"se={_fmt(se_value, '.5f')}, p={_fmt(outcome_stats.get('p_value'), '.4f')}"
        )
    if decision == DECISION_PROMOTED:
        reasons.append(
            "Pareto: " + str(pareto["note"])
            + f" (aday_dominates={pareto['candidate_dominates']}, "
            f"şampiyon_dominates={pareto['incumbent_dominates']})"
        )

    flights_needed = None if next_n is None else int(next_n - n_pairs)
    return {
        "decision": decision,
        "next_n": next_n,
        "flights_needed": flights_needed,
        "veto_reasons": veto_reasons,
        "fuel_delta_kg_per_nm": fuel_delta_kg_per_nm,
        "fuel_ci95": fuel_ci95,
        "fuel_rel_delta": fuel_rel_delta,
        "n_pairs": int(n_pairs),
        "n_pairs_available": int(n_pairs_available),
        "n_candidate_only": int(match["candidate_only"]),
        "n_incumbent_only": int(match["incumbent_only"]),
        "n_invalid_rows": dict(match["invalid"]),
        "n_infra_excluded": dict(match["infra_excluded"]),
        "pareto": pareto,
        "safety": safety,
        "score_version": SCORE_VERSION,
        "reasons": reasons,
        "n_fuel_pairs": int(n_fuel_pairs),
        "n_both_full_success": int(fuel["n_both_full_success"]),
        "n_fuel_excluded_outcome": int(fuel["n_excluded_outcome"]),
        "n_fuel_excluded_missing_fuel": int(fuel["n_excluded_missing_fuel"]),
        "n_fuel_excluded_distance": int(fuel["n_excluded_distance"]),
        "fuel_candidate_mean_kg_per_nm": cand_fuel_mean,
        "fuel_incumbent_mean_kg_per_nm": inc_fuel_mean,
        "outcome_stats": outcome_stats,
        "sample_ok": bool(sample_ok),
        "rung": rung,
        "fuel_coverage_ok": bool(fuel_coverage_ok),
        "confidence": float(confidence),
        "bootstrap": {
            "method": "paired_percentile",
            "samples": int(bootstrap_samples),
            "seed": int(bootstrap_seed),
            "confidence": float(confidence),
        },
        "thresholds": {
            "confirm_pairs": int(CONFIRM_PAIRS),
            "escalate_pairs": int(ESCALATE_PAIRS),
            "max_landing_g": float(MAX_LANDING_G),
            "max_td_speed_error_kt": float(MAX_TD_SPEED_ERROR_KT),
            "hard_landing_tolerance_rate": float(HARD_LANDING_TOLERANCE_RATE),
            "hard_landing_tolerance_min_count": float(HARD_LANDING_TOLERANCE_MIN_COUNT),
            "speed_track_rms_tolerance_pct": float(SPEED_TRACK_RMS_TOLERANCE_PCT),
            "max_speed_track_rms_kt": float(MAX_SPEED_TRACK_RMS_KT),
            "landing_g_relative_is_veto": False,
            "speed_track_abs_cap_requires_incumbent_within_cap": True,
            "max_distance_rel_diff": float(MAX_DISTANCE_REL_DIFF),
            "min_fuel_coverage": float(MIN_FUEL_COVERAGE),
            "confidence": float(confidence),
        },
        "candidate_meta": (
            dict(candidate_meta) if isinstance(candidate_meta, Mapping) else None
        ),
        "incumbent_meta": (
            dict(incumbent_meta) if isinstance(incumbent_meta, Mapping) else None
        ),
    }
