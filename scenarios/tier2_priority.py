"""Tier-2 önceliklendirme — A3 (Senaryo Üretici), plan risk 2'nin senaryo önlemi.

plan.md §10 bilinen riskler madde 2: "30–50k Tier-2 hacmi: 16 GB RAM'de
nesil süresini uzatabilir ... gerekirse Tier-2 örnekleme stratejisi
(sınırda senaryoların önceliklendirilmesi) ayarlanır." Bu modül o
stratejinin senaryo tarafıdır: Tier-1 (hızlı PX4 ikizi, plan.md §2 karar
18) havuzu eledikten sonra Tier-2'nin dar gerçek PX4 SITL bütçesi
(plan.md §2 karar 19: 30–50k koşu/nesil; §4 huni: "sınırda kalanlar"
gerçek SITL'e gider) en BİLGİLENDİRİCİ senaryolara harcanır — tam
başarı/tam başarısız köşeler yerine kenar durumlarda (outcome'un
``full_success`` ↔ ``partial_success``/``failure`` arasında kırıldığı
bölgeler; bkz. ``runner_jsbsim/flight.py`` outcome semantiği: crash /
go-around / hard_landing / runway_exit) yoğunlaşır.

Sınırda/aşırılık skoru (``score_scenario``): dört bileşenin ağırlıklı
toplamı; aralık 0 (köşe değil) .. 1 (tam sınırda) ve bileşen girdileri
arttıkça skor MONOTON artar. Aynı girdi her zaman aynı skoru verir
(deterministik; rastgelelik yalnızca eşitlik bozmada ve tohumludur):

* ``rüzgâr``: hız / 40 kt (plan.md §2 karar 5 bandının üst bölgesi). Gust
  ``min(wind_max × 0.5, 0.15 × hız)`` ve shear eşiği (hız ≥ 15 kt) hızın
  monoton fonksiyonudur; ayrı terim çift sayım olacağından eklenmez. Yön
  döngüsel (0-360°) olduğundan aşırılık ekseni değildir; yön kapsaması
  grid/MC örnekleminde yaşar.
* ``aşırı yük``: (kütle − boş ağırlık) / (MTOW × 1.2 − boş ağırlık); boş
  ağırlıkta 0.0, MTOW+%20 tavanında 1.0 (plan.md §2 karar 6). MTOW üstü
  aşırı yük alt bandı ölçeğin üst %30'una denk gelir — kaza-eşdeğeri
  bölge en üstte aranır (çapa değerleri ``ScenarioGenerator``
  varsayılanlarıyla birebirdir: 6400 / 12000 kg).
* ``arıza şiddeti``: severity × tür kritikliği. Şiddet bantlarının alt
  ucu A4 enjeksiyonunda "kompanize edilemez" bölgeye denk gelir (örn.
  engine %60 altı itki kaybı otopilot marjıyla silinir); bant içi şiddet,
  sonucu kıran en güçlü tek değişkendir.
* ``görev fazı kritikliği``: şema ``onset_phase``'inin görev-faz riski.
  Kayıt şema v1.1.0 opsiyonel ``phases`` dizisi TAŞIYORSA kritiklik
  KAYITTAN okunur: başlangıç fazıyla eşleşen giriin ``wind_envelope_kt``
  payının 40 kt'ye oranı (üreticinin GERÇEK mission payları — örn. seyir
  24/40 = 0.60; eski muhafazakâr %70 tablo değerinden ayrışır). Girişte
  zarf alanı yoksa ya da faz ``phases`` içinde bulunamazsa tablo değerine
  DÜŞÜLÜR (sessiz sıfır yok). Kayıt ``phases`` taşımıyorsa (v1.0.0
  üretimi) bugünkü ``PHASE_CRITICALITY`` tablosu aynen kullanılır — iki
  kaynak da deterministiktir: aynı kayıt her zaman aynı bileşeni verir.
  Arızasız (``none``) senaryoda faz aşırılık taşımaz → bileşen 0.0'dır;
  temiz köşeler skor sırasında doğal olarak dibe düşer (Tier-2 bütçesi
  temiz köşeye harcanmamalı).

Seçim stratejisi (``select_for_tier2``), plan risk 2 önleminin üç ayağı:

(a) **Skor sırası:** bütçe, skorları büyükten küçüğe doldurulur.
(b) **Hücre kapsama zorunluluğu:** havuzda BULUNAN her ``(failure.type,
    onset_phase)`` hücresinden (stratified matris: 4 arıza türü × 5 faz =
    20 hücre, ``gen_failure_stratified`` ile uyumlu) en az bir temsilci
    seçilir; temsilci hücrenin en yüksek skorlu üyesidir. Bütçe hücre
    sayısından azsa hücreler en iyi üyelerinin skoruyla önceliklenir ve
    kapsanamayanlar raporda DÜRÜSTÇE listelenir (sessiz kayıp yok).
    ``none/cruise`` hücresi (ve şema 1.1.0'ın opsiyonel ``descent`` fazı
    gibi evren dışı hücreler) garanti dışıdır: temiz köşe Tier-2
    bütçesini harcatmamalı; skor sırasıyla girebilir.
(c) **Eşitlik bozma RNG:** birebir eşit skorlar (örn. el ile kurulmuş
    dikteler veya grid köşeleri) tohumlu ``random.Random(seed)`` ile
    çözülür; aynı havuz + bütçe + seed → birebir aynı seçim. Final
    gösterim sırası skor sırasıdır, eşitliklerde kimlik (determinizm).

Seçimin amacı, sabit Tier-2 bütçesiyle defter göstergelerini
(``snapshots/ledger``: nesil başına ``full_success_rate`` / ``crash_rate``
/ ``max_g_p99``) en hızlı hareket ettiren koşuları öne almak
(System-Level Acceptance Tests fikrinin bütçe uyarlamasıdır).

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .failure_profile import FAILURE_KINDS
from .models import ONSET_PHASES

_WIND_MAX_KT: float = 40.0
#: Rüzgâr bandı üst sınırı (plan.md §2 karar 5; ``mission.WIND_MAX_KT`` ile aynı).

_BASE_EMPTY_KG: float = 6400.0
#: Kütle alt çapası — ``ScenarioGenerator`` varsayılanı (boş ağırlık, kg).

_MTOW_KG: float = 12000.0
#: Azami kalkış ağırlığı çapası — ``ScenarioGenerator`` varsayılanı (kg).

_MASS_SPAN_KG: float = _MTOW_KG * 1.2 - _BASE_EMPTY_KG
#: Skor ölçek genişliği: MTOW × 1.2 (aşırı yük tavanı, plan karar 6) − boş
#: ağırlık = 8000 kg; bileşen bu aralıkta 0.0 → 1.0 lineer ölçeklenir.

TYPE_CRITICALITY: dict[str, float] = {
    "engine": 1.00,
    "cg_shift": 0.95,
    "flap_gear": 0.90,
    "sensor_noise": 0.80,
    "none": 0.00,
}
#: Arıza türü kritikliği çarpanı (A4 ``flight.py`` enjeksiyon semantiği
#: SALT-okunarak hizalandı):
#:
#: * ``engine`` 1.00 — itki tavanı ``max(0.05, 1 − sev)``; şiddet bandının
#:   üst yarısında kayıp kompanize edilemez, tırmanış gradyanı kapısı
#:   (``vspeed > 500 fpm``) doğrudan risk altında.
#: * ``cg_shift`` 0.95 — elevator bias ``0.08 × sev``; kalıcı trim bozulması
#:   kontrol yetkisini aşındırır, otomatik telafisi yoktur.
#: * ``flap_gear`` 0.90 — 0.3 eşiği üstünde takım/flap normal inmez
#:   (sürükleme/kaldırma sürprizi); etkisi yaklaşma-iniş konfigürasyonuna
#:   yoğunlaşır ama fazdan bağımsız tür riski engine/cg'nin altında kalır.
#: * ``sensor_noise`` 0.80 — gürültü ``sigma × sev``; kılavuzluk sinyalini
#:   bozar ama otopilot filtrelemesi kısmen tolere eder (en yumuşak tür).
#: * ``none`` 0.00 — arızasız köşe; şiddet bileşeni taşımaz.

PHASE_CRITICALITY: dict[str, float] = {
    "takeoff": 1.00,
    "climb": 0.80,
    "cruise": 0.70,
    "descent": 0.70,
    "approach": 0.90,
    "landing": 1.00,
}
#: Şema başlangıç fazı kritikliği — ``mission.FULL_MISSION`` rüzgâr zarfı
#: paylarından (SALT): KALKIS %100 (yer etkisi + düşük hız + lateral_dev
#: dar kapı), INIS %100 (flare + ``sink_rate < 600 fpm`` en dar dikey kapı),
#: YAKLASMA %90 (glideslope ``glim_slip < 5°``), TIRMANIS %80, SEYIR %60.
#: Şema 1.0.0'da ayrı ``descent`` yoktu; ALCALMA (%70) ``cruise``a
#: eşleniyordu (``mission.PHASE_NAME_TO_ONSET_PHASE``) — cruise hücresi
#: ikisini de temsil ettiğinden MUHAFAZAKAR ÜST (%70) alınmıştı. Şema
#: 1.1.0 (geriye-uyumlu) ``descent``'i enum'a ekledi: aynı %70 zarf payı
#: değeri kendi anahtarına yazıldı; 1.0.0 üretimleri etkilenmez. Kapsama
#: evreni (``TIER2_CELLS``) stratified matrisle uyumlu 20 hücrede kalır
#: (``models.ONSET_PHASES``); ``descent`` hücreleri evren dışıdır ve skor
#: sırasıyla seçilir (hücre garantisi yoktur).
#:
#: v1.1.0 üretim dolgusuyla gelen kayıtlar ``phases`` dizisi taşıdığında
#: kritiklik TABLODAN DEĞİL, kayıttaki fazın ``wind_envelope_kt`` mission
#: payından okunur (``_phase_criticality_value``; örn. seyir 24/40 = 0.60
#: — bu tablodaki muhafazakâr %70 üst yalnızca ``phases``'siz kayıtlarda
#: geçerli kalır). Tablo, faz detayı taşmayan kayıtların yedeğidir.

TIER2_CELLS: tuple[str, ...] = tuple(
    f"{kind}/{phase}" for kind in FAILURE_KINDS for phase in ONSET_PHASES
)
#: Kapsama evreni: 4 arıza türü × 5 başlangıç fazı = 20 hücre (anahtar
#: biçimi ``"tür/faz"``); stratified havuzun matrisiyle birebir uyumlu.

TIER2_CELL_COUNT: int = len(TIER2_CELLS)
#: Kapsama evreni boyu (20); ``uncovered_cells`` ve rapor alanlarında kullanılır.

_TIER2_CELL_SET: frozenset[str] = frozenset(TIER2_CELLS)

_REASON_BUDGET: str = "bütçe doldu: skor sırasında seçilemedi"
_REASON_UNCOVERED: str = "hücre kapsaması bütçeyi aştı: {cell} temsil edilmedi"
_REASON_OUTSIDE: str = "kapsama evreni dışı hücre: skor sırasında seçilemedi"


@dataclass(frozen=True, slots=True)
class PriorityWeights:
    """Aşırılık bileşenlerinin ağırlıkları (donmuş; toplam 1.0'a normalize).

    Alanlar ve gerekçeleri (plan kararlarına hizalı; ayrıntı modül
    docstring'inde):

    * ``wind`` (rüzgâr): 0-40 kt bandın üst bölgesi lateral dar kapıyı
      (``lateral_dev < 15 ft``) ve shear enerjisini vurur; plan.md §2
      karar 5. Varsayılan 0.20: ortam stresi sürekli ama tek başına
      outcome kırmaktan uzak (gust/shear hızla monoton olduğundan ayrı
      bileşen yoktur).
    * ``mass_overload`` (aşırı yük): MTOW+%20 alt bandı (plan.md §2 karar
      6) kalkış yuvarlanması ve tırmanış gradyanını uzatır; nadir ama
      yapısal sınırda. Varsayılan 0.15: en dar aralıklı bileşen, MC
      havuzunda üst %30'u MTOW üstüdür.
    * ``failure_severity`` (arıza şiddeti): A4 enjeksiyon bantlarının
      (engine 0.60+, sensor 0.25+ ...) alt ucundan itibaren
      kompanize edilemez etki; sonucu ``full_success`` ↔
      ``partial_success``/``failure`` arasında çeviren en güçlü tek
      değişken (tier-2'nin aradığı "sınırda" sinyalinin çekirdeği).
      Varsayılan 0.35 (en büyük ağırlık).
    * ``phase_criticality`` (görev fazı kritikliği): aynı şiddet farklı
      fazda farklı bilgi taşır; kapı marjları yaklaşma/inişte en dar
      (``mission.FULL_MISSION`` zarf payları SALT). Varsayılan 0.30.

    Toplam 1.0'a toplanmalıdır (ağırlıklı toplamın [0, 1] aralığını
    koruması için); donmuşluktur, yeni davranış için yeni örnek kurulur.
    """

    wind: float = 0.20
    mass_overload: float = 0.15
    failure_severity: float = 0.35
    phase_criticality: float = 0.30

    def __post_init__(self) -> None:
        """Ağırlık aralıklarını ve 1.0 normalizasyonunu doğrular."""
        for name in ("wind", "mass_overload", "failure_severity", "phase_criticality"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} [0, 1] dışında: {value}")
        total = (
            self.wind + self.mass_overload + self.failure_severity + self.phase_criticality
        )
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"ağırlıklar 1.0'a toplanmalı: toplam={total}")


DEFAULT_PRIORITY_WEIGHTS: PriorityWeights = PriorityWeights()
#: Skorun varsayılan ağırlıkları; gerekçeler sınıf docstring'indedir.


@dataclass(frozen=True, slots=True)
class RejectionEntry:
    """Reddedilen tek senaryonun kaydı (Türkçe gerekçe zorunlu).

    Attributes:
        scenario_id: Senaryo kimliği (``f42-000007`` biçimi).
        score: Senaryonun aşırılık skoru (0..1).
        reason: Türkçe red gerekçesi (bütçe / hücre kapsaması / none hücresi).
    """

    scenario_id: str
    score: float
    reason: str


@dataclass(frozen=True, slots=True)
class SelectionReport:
    """``select_for_tier2`` çıktısı: seçim + red gerekçeleri + kapsama özeti.

    Attributes:
        selected: Seçilen senaryo sözlükleri; SKOR SIRASINDA (büyükten
            küçüğe, eşitlikte kimlik) — Tier-2 bütçesi bu sırayla harcanır.
        selected_scores: ``selected`` ile birebir paralel skor demeti.
        guaranteed_ids: Hücre kapsama zorunluluğundan (b ayağı) seçilen
            temsilcilerin kimlikleri; kalanlar skor doldurmasından (a ayağı).
        rejected: Seçilmeyenlerin Türkçe gerekçeli kayıtları (skor sırasında).
        budget: İstenen bütçe (N).
        seed: Eşitlik-bozma tohumu.
        pool_size: Girdi havuzunun boyu.
        cells_total: Kapsama evreni boyu (20).
        cells_covered: Seçimle kapanan evren hücre sayısı.
        uncovered_cells: Havuzda BULUNUP temsil edilemeyen hücreler
            (``"tür/faz"``; yalnız bütçe yetersizliğinden). Havuzda hiç
            bulunmayan hücreler ``coverage_report``'ta ayrıca görünür.
    """

    selected: tuple[dict[str, Any], ...]
    selected_scores: tuple[float, ...]
    guaranteed_ids: tuple[str, ...]
    rejected: tuple[RejectionEntry, ...]
    budget: int
    seed: int
    pool_size: int
    cells_total: int
    cells_covered: int
    uncovered_cells: tuple[str, ...]

    def summary(self) -> str:
        """İnsan-okur ASCII özet döndürür (CLI ve README örnekleri için)."""
        fill_count = len(self.selected) - len(self.guaranteed_ids)
        lines = [
            (
                f"Tier-2 secim raporu: havuz={self.pool_size} "
                f"butce={self.budget} seed={self.seed}"
            ),
            (
                f"secilen={len(self.selected)} "
                f"(hucre garantisinden={len(self.guaranteed_ids)}, "
                f"skor doldurmadan={fill_count}) red={len(self.rejected)}"
            ),
            f"hucre kapsamasi: {self.cells_covered}/{self.cells_total}",
        ]
        if self.uncovered_cells:
            lines[-1] += f"; kapsanmayan={len(self.uncovered_cells)}"
        if self.selected_scores:
            ordered = sorted(self.selected_scores)
            mean = sum(ordered) / len(ordered)
            lines.append(
                f"skor (secilen): min={ordered[0]:.4f} orta={ordered[len(ordered) // 2]:.4f} "
                f"maks={ordered[-1]:.4f} ort={mean:.4f}"
            )
            top = ", ".join(
                f"{entry_id}={score:.4f}" for entry_id, score in _id_score_pairs(self)[:3]
            )
            lines.append(f"ust 3: {top}")
        else:
            lines.append("skor (secilen): secilen yok")
        return "\n".join(lines)


def _id_score_pairs(report: SelectionReport) -> list[tuple[str, float]]:
    """Seçilenlerin (kimlik, skor) çiftlerini rapor sırasıyla döndürür."""
    pairs: list[tuple[str, float]] = []
    for scenario, score in zip(report.selected, report.selected_scores, strict=True):
        identifier = scenario.get("scenario_id", "?")
        pairs.append((str(identifier), float(score)))
    return pairs


def _clamp01(value: float) -> float:
    """Değeri [0, 1] aralığına kırpar (bileşen aralık güvencesi)."""
    return min(1.0, max(0.0, value))


def _phase_criticality_value(scenario: dict[str, Any], phase: str) -> float:
    """Görev-faz kritikliğini kayıttan okur: ``phases`` varsa zarf payı.

    Şema v1.1.0 üretim dolgusuyla gelen kayıtlar ``phases`` dizisinde her
    fazın ``wind_envelope_kt`` mission payını taşır; kritiklik bu payın
    40 kt rüzgâr bandına oranıdır (üreticinin gerçek değerleri; tablo
    gerekçesinin kaynağıyla birebir aynı ölçek). Okuma kuralları:

    * ``phases`` yok / dizi değil → ``PHASE_CRITICALITY[phase]`` (v1.0.0
      davranışı aynen).
    * Başlangıç fazıyla eşleşen giriş YOK → tablo değeri (sessiz sıfır
      yok; ``descent`` onset'i ``phases``'siz eski kayıtta tablodan 0.70).
    * Eşleşen girişte ``wind_envelope_kt`` sayısal değil → tablo değeri.
    * Sayısal → ``_clamp01(zarf / 40)`` (örn. SEYIR 24/40 = 0.60).

    Args:
        scenario: Senaryo sözlüğü (opsiyonel ``phases`` anahtarı taşuyabilir).
        phase: Doğrulanmış ``failure.onset_phase`` değeri (tablo anahtarı).

    Returns:
        [0, 1] aralığında faz kritikliği; deterministik (rastgelelik yok).
    """
    table_value = PHASE_CRITICALITY[phase]
    phases = scenario.get("phases")
    if not isinstance(phases, list):
        return table_value
    for item in phases:
        if not isinstance(item, dict) or item.get("name") != phase:
            continue
        envelope = item.get("wind_envelope_kt")
        if isinstance(envelope, bool) or not isinstance(envelope, (int, float)):
            return table_value
        return _clamp01(float(envelope) / _WIND_MAX_KT)
    return table_value


def _validated_scenario(scenario: dict[str, Any]) -> tuple[float, float, str, str, float]:
    """Senaryo sözlüğünü doğrulayıp skor girdilerini düz veriye indirger.

    Returns:
        ``(rüzgâr_hızı, kütle, arıza_türü, faz, şiddet)`` beşlisi.

    Raises:
        TypeError: ``scenario`` sözlük değilse; ``failure`` sözlük değilse ya
            da ``wind.speed_kt`` / ``mass_kg`` / ``severity`` sayısal değilse.
        ValueError: Zorunlu alanlar eksikse ya da tür/faz sözlük dışındaysa.
    """
    if not isinstance(scenario, dict):
        raise TypeError(f"scenario sözlük olmalı: {type(scenario).__name__}")
    for key in ("wind", "mass_kg", "failure"):
        if key not in scenario:
            raise ValueError(f"scenario '{key}' alanını taşımalı (şema 1.0.0)")
    wind = scenario["wind"]
    failure = scenario["failure"]
    if not isinstance(wind, dict) or "speed_kt" not in wind:
        raise ValueError("wind sözlüğü 'speed_kt' alanını taşımalı (şema 1.0.0)")
    if not isinstance(failure, dict):
        raise TypeError(f"failure sözlük olmalı: {type(failure).__name__}")
    speed_raw = wind["speed_kt"]
    mass_raw = scenario["mass_kg"]
    severity_raw = failure.get("severity", 0.0)
    for label, value in (("wind.speed_kt", speed_raw), ("mass_kg", mass_raw)):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise TypeError(f"{label} sayısal olmalı: {value!r}")
    kind = str(failure.get("type", ""))
    phase = str(failure.get("onset_phase", ""))
    if kind not in TYPE_CRITICALITY:
        raise ValueError(
            f"bilinmeyen arıza türü: {kind!r} (izinli: {sorted(TYPE_CRITICALITY)})"
        )
    if phase not in PHASE_CRITICALITY:
        raise ValueError(
            f"bilinmeyen görev fazı: {phase!r} (izinli: {sorted(PHASE_CRITICALITY)})"
        )
    if not isinstance(severity_raw, (int, float)) or isinstance(severity_raw, bool):
        raise TypeError(f"severity sayısal olmalı: {severity_raw!r}")
    return float(speed_raw), float(mass_raw), kind, phase, float(severity_raw)


def score_components(scenario: dict[str, Any]) -> dict[str, float]:
    """Senaryonun dört aşırılık bileşenini sözlük olarak döndürür (0..1).

    Anahtarlar ``PriorityWeights`` alanlarıyla birebir eşleşir:
    ``wind``, ``mass_overload``, ``failure_severity``, ``phase_criticality``.
    Hata ayıklama ve rapor amaçlıdır; ``score_scenario`` bu bileşenleri
    varsayılan ağırlıklarla birleştirir. Deterministiktir (rastgelelik yok).

    Faz kritikliği kaynağı (şema v1.1.0): kayıt opsiyonel ``phases``
    dizisi taşıyorsa bileşen kayıttan okunur (başlangıç fazının
    ``wind_envelope_kt`` mission payı / 40 kt — örn. seyir 0.60, alçalma
    0.70); taşımayan kayıtlarda ``PHASE_CRITICALITY`` tablosu aynen
    kullanılır (v1.0.0 davranışı; cruise muhafazakâr %70 üst). Ayrıntı:
    ``_phase_criticality_value``.
    """
    speed_kt, mass_kg, kind, phase, severity = _validated_scenario(scenario)
    wind_component = _clamp01(speed_kt / _WIND_MAX_KT)
    mass_component = _clamp01((mass_kg - _BASE_EMPTY_KG) / _MASS_SPAN_KG)
    failure_component = _clamp01(severity * TYPE_CRITICALITY[kind])
    phase_gate = 0.0 if kind == "none" else 1.0
    phase_component = _clamp01(_phase_criticality_value(scenario, phase) * phase_gate)
    return {
        "wind": wind_component,
        "mass_overload": mass_component,
        "failure_severity": failure_component,
        "phase_criticality": phase_component,
    }


def score_scenario(scenario: dict[str, Any]) -> float:
    """Senaryonun sınırda/aşırılık skorunu döndürür (0..1; mono yukarı).

    ``DEFAULT_PRIORITY_WEIGHTS`` ile bileşenlerin ağırlıklı toplamı:
    rüzgâr 0.20 + aşırı yük 0.15 + arıza şiddeti 0.35 + faz kritikliği
    0.30. Bileşenler ``score_components`` dokümantasyonundaki gibi
    hesaplanır; skor arttıkça senaryo Tier-2 bütçesi için daha
    "sınırda/bilgilendirici"dir. Deterministiktir: aynı sözlük her zaman
    aynı skoru verir.

    Args:
        scenario: ``scenario.schema.json`` alanlarını taşıyan sözlük
            (en az ``wind.speed_kt``, ``mass_kg``, ``failure.{type,
            onset_phase, severity}``).

    Returns:
        [0, 1] aralığında bileşik aşırılık skoru.

    Raises:
        TypeError: ``scenario`` sözlük değilse.
        ValueError: Zorunlu alan eksik ya da tür/faz sözlük dışıysa.
    """
    components = score_components(scenario)
    weights = DEFAULT_PRIORITY_WEIGHTS
    total = (
        weights.wind * components["wind"]
        + weights.mass_overload * components["mass_overload"]
        + weights.failure_severity * components["failure_severity"]
        + weights.phase_criticality * components["phase_criticality"]
    )
    return _clamp01(total)


def _percentile(sorted_values: list[float], quantile: float) -> float:
    """Sıralı değerler üzerinde lineer interpolasyonlu yüzdelik döndürür."""
    if not sorted_values:
        raise ValueError("yüzdelik için en az bir değer gerekli")
    position = quantile * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def select_for_tier2(
    pool: Sequence[dict[str, Any]],
    budget: int,
    seed: int = 42,
) -> SelectionReport:
    """Havuzdan Tier-2 bütçesi kadar senaryo seçer (skor + kapsama + RNG).

    Strateji (plan.md §10 risk 2 önlemi):

    1. **Hücre garantisi (b ayağı):** havuzda bulunan her tür-faz hücresi
       (``TIER2_CELLS`` evreninden) en iyi üyesiyle temsil edilir; hücreler
       en iyi üye skoruna göre önceliklenir, temsilcinin eşitlik bozması
       tohumlu RNG'dedir. Bütçe hücre sayısından azsa kalan hücreler
       kapsanamaz ve raporda listelenir.
    2. **Skor doldurması (a ayağı):** kalan bütçe, seçilmemişlerin skor
       sırasıyla doldurulur; eşit skor gruplarının iç sırası tohumlu
       RNG ile karılır (c ayağı).
    3. **Final sıra:** seçilenler skor sırasına konur (eşitlikte kimlik) —
       bütçe harcama sırası öylece okunabilir.

    ``none/cruise`` hücresi (ve şema 1.1.0'ın opsiyonel ``descent`` fazı
    gibi kapsama evreni dışı hücreler) garanti dışıdır; üyeleri yalnız
    skor sırasıyla girebilir. ``budget`` havuzdan büyükse havuzun tamamı
    seçilir (red yok). Fonksiyon saftır: havuzu değiştirmez ve aynı
    girdilerle birebir aynı ``SelectionReport``'u döndürür.

    Args:
        pool: Senaryo sözlükleri (örn. ``gen_failure_stratified`` çıktısı
            ya da ``build_pool`` sözlükleşmiş hali).
        budget: Seçilecek senaryo sayısı (≥ 0).
        seed: Eşitlik-bozma tohumu; aynı seed aynı seçimi verir.

    Returns:
        Seçim + red gerekçeleri + hücre kapsama özeti taşıyan
        ``SelectionReport``.

    Raises:
        TypeError: ``budget`` int değilse.
        ValueError: ``budget`` negatifse ya da havuz öğeleri şema alanlarını
            taşımıyorsa (``score_scenario`` doğrulaması).
    """
    if not isinstance(budget, int) or isinstance(budget, bool):
        raise TypeError(f"budget int olmalı: {type(budget).__name__}")
    if budget < 0:
        raise ValueError(f"budget negatif olamaz: {budget}")
    scored: list[tuple[float, str, dict[str, Any]]] = []
    for index, scenario in enumerate(pool):
        identifier = str(scenario.get("scenario_id", f"idx-{index:04d}"))
        scored.append((score_scenario(scenario), identifier, scenario))

    rng = random.Random(seed)
    cells: dict[str, list[tuple[float, str, dict[str, Any]]]] = {}
    for item in scored:
        _, _, kind, phase, _ = _validated_scenario(item[2])
        cells.setdefault(f"{kind}/{phase}", []).append(item)

    cell_best = {key: max(entry[0] for entry in members) for key, members in cells.items()}
    cell_order = sorted(
        (key for key in cells if key in _TIER2_CELL_SET),
        key=lambda key: (-cell_best[key], key),
    )

    chosen: list[tuple[float, str, dict[str, Any], bool]] = []
    chosen_ids: set[str] = set()
    covered_cells: list[str] = []
    uncovered_cells: list[str] = []
    for cell in cell_order:
        if len(chosen) >= budget:
            uncovered_cells.append(cell)
            continue
        members = cells[cell]
        best = cell_best[cell]
        tied = sorted(identifier for score, identifier, _ in members if score == best)
        representative = rng.choice(tied) if len(tied) > 1 else tied[0]
        entry = next(item for item in members if item[1] == representative)
        chosen.append((entry[0], entry[1], entry[2], True))
        chosen_ids.add(entry[1])
        covered_cells.append(cell)

    remaining = budget - len(chosen)
    if remaining > 0:
        candidates = [item for item in scored if item[1] not in chosen_ids]
        candidates.sort(key=lambda entry: (-entry[0], entry[1]))
        ranked: list[tuple[float, str, dict[str, Any]]] = []
        for score, group_iterator in itertools.groupby(candidates, key=lambda e: e[0]):
            group = list(group_iterator)
            rng.shuffle(group)
            ranked.extend(group)
        for entry in ranked[:remaining]:
            chosen.append((entry[0], entry[1], entry[2], False))
            chosen_ids.add(entry[1])

    chosen.sort(key=lambda entry: (-entry[0], entry[1]))
    rejected: list[RejectionEntry] = []
    for score, identifier, scenario in scored:
        if identifier in chosen_ids:
            continue
        _, _, kind, phase, _ = _validated_scenario(scenario)
        cell = f"{kind}/{phase}"
        if cell in covered_cells:
            reason = _REASON_BUDGET
        elif cell in uncovered_cells:
            reason = _REASON_UNCOVERED.format(cell=cell)
        else:
            reason = _REASON_OUTSIDE
        rejected.append(RejectionEntry(scenario_id=identifier, score=score, reason=reason))
    rejected.sort(key=lambda entry: (-entry.score, entry.scenario_id))

    return SelectionReport(
        selected=tuple(entry[2] for entry in chosen),
        selected_scores=tuple(entry[0] for entry in chosen),
        guaranteed_ids=tuple(entry[1] for entry in chosen if entry[3]),
        rejected=tuple(rejected),
        budget=budget,
        seed=seed,
        pool_size=len(scored),
        cells_total=TIER2_CELL_COUNT,
        cells_covered=len(covered_cells),
        uncovered_cells=tuple(uncovered_cells),
    )


def coverage_report(
    selected: Sequence[dict[str, Any]],
    pool: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Seçimin hücre kapsamasını ve skor dağılımını sözlük olarak özetler.

    Kapsama evreni ``TIER2_CELLS`` (4 arıza türü × 5 faz = 20 hücre)
    üzerindendir: ``cells_covered / cells_total`` seçimin kapattığı
    hücre oranını, ``uncovered_cells`` boş kalanları verir (havuzda hiç
    bulunmayan hücreler de burada görünür; havuz kapsamı ayrıca
    ``pool_cells_present`` ile bildirilir). ``score_summary`` seçilenlerin
    skor dağılım özetidir (min/p25/medyan/p75/maks/ortalama; boş seçimde
    alanlar ``None``). Deterministiktir: aynı girdiler aynı sözlüğü verir.

    Args:
        selected: Seçilen senaryo sözlükleri (örn. ``SelectionReport.selected``).
        pool: Seçimin yapıldığı tam havuz (boyut ve hücre varlığı için).

    Returns:
        JSON-uyumlu özet sözlüğü: ``pool_size``, ``selected_size``,
        ``cells_total``, ``cells_covered``, ``coverage_ratio``,
        ``uncovered_cells``, ``pool_cells_present``, ``matrix``
        (tür → faz → seçim sayısı) ve ``score_summary``.

    Raises:
        ValueError: Havuz/seçim öğeleri şema alanlarını taşımıyorsa.
    """
    selected_counts: dict[str, dict[str, int]] = {
        kind: {phase: 0 for phase in ONSET_PHASES} for kind in FAILURE_KINDS
    }
    covered_keys: set[str] = set()
    selected_scores: list[float] = []
    for scenario in selected:
        selected_scores.append(score_scenario(scenario))
        _, _, kind, phase, _ = _validated_scenario(scenario)
        if kind in selected_counts and phase in selected_counts[kind]:
            selected_counts[kind][phase] += 1
            covered_keys.add(f"{kind}/{phase}")
    cells_covered = len(covered_keys)
    pool_cells: set[str] = set()
    for scenario in pool:
        _, _, kind, phase, _ = _validated_scenario(scenario)
        pool_cells.add(f"{kind}/{phase}")
    uncovered = [cell for cell in TIER2_CELLS if cell not in covered_keys]
    summary: dict[str, float | None] = {
        "min": None,
        "p25": None,
        "median": None,
        "p75": None,
        "max": None,
        "mean": None,
    }
    if selected_scores:
        ordered = sorted(selected_scores)
        summary = {
            "min": round(ordered[0], 4),
            "p25": round(_percentile(ordered, 0.25), 4),
            "median": round(_percentile(ordered, 0.50), 4),
            "p75": round(_percentile(ordered, 0.75), 4),
            "max": round(ordered[-1], 4),
            "mean": round(sum(ordered) / len(ordered), 4),
        }
    return {
        "pool_size": len(pool),
        "selected_size": len(selected),
        "cells_total": TIER2_CELL_COUNT,
        "cells_covered": cells_covered,
        "coverage_ratio": round(cells_covered / TIER2_CELL_COUNT, 4),
        "uncovered_cells": uncovered,
        "pool_cells_present": len(pool_cells & _TIER2_CELL_SET),
        "matrix": selected_counts,
        "score_summary": summary,
    }


def format_coverage(report: dict[str, Any]) -> str:
    """Kapsama raporunu hizalı ASCII tablo + özet satırlarına çevirir.

    ``coverage_report`` çıktısını CLI ve README örnekleri için okunur
    metne çevirir: kapsama oranı, kapsanmayan hücreler (ilk 8), seçim
    matrisi (satır: arıza türü, sütun: faz) ve skor dağılım özeti.
    """
    lines = [
        (
            f"hucre kapsama: {report['cells_covered']}/{report['cells_total']} "
            f"(%{report['coverage_ratio'] * 100:.1f}); "
            f"havuzda bulunan hucre={report['pool_cells_present']}"
        )
    ]
    uncovered: list[str] = report["uncovered_cells"]
    if uncovered:
        shown = ", ".join(uncovered[:8])
        extra = len(uncovered) - len(uncovered[:8])
        suffix = f" ...(+{extra})" if extra > 0 else ""
        lines.append(f"kapsanmayan: {shown}{suffix}")
    lines.append("secim matrisi (sayilar secilen adedi):")
    lines.append(
        "tur\\faz      " + " ".join(f"{phase:>9}" for phase in ONSET_PHASES)
    )
    matrix: dict[str, dict[str, int]] = report["matrix"]
    for kind in FAILURE_KINDS:
        row = matrix.get(kind, {})
        cells = " ".join(f"{row.get(phase, 0):>9}" for phase in ONSET_PHASES)
        lines.append(f"{kind:<12}{cells}")
    summary: dict[str, float | None] = report["score_summary"]
    if summary.get("min") is None:
        lines.append("skor (secilen): secilen yok")
    else:
        lines.append(
            f"skor (secilen): min={summary['min']:.4f} p25={summary['p25']:.4f} "
            f"orta={summary['median']:.4f} p75={summary['p75']:.4f} "
            f"maks={summary['max']:.4f} ort={summary['mean']:.4f}"
        )
    return "\n".join(lines)


__all__ = [
    "DEFAULT_PRIORITY_WEIGHTS",
    "PHASE_CRITICALITY",
    "TIER2_CELLS",
    "TIER2_CELL_COUNT",
    "TYPE_CRITICALITY",
    "PriorityWeights",
    "RejectionEntry",
    "SelectionReport",
    "coverage_report",
    "format_coverage",
    "score_components",
    "score_scenario",
    "select_for_tier2",
]
