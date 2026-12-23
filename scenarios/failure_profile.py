"""Arıza profil dağılımı — A3 (Senaryo Üretici), plan karar 4 senaryo tarafı.

plan.md §2 karar 4'ün (4 arıza türü) senaryo tarafı derinleştirmesi: arıza
enjeksiyonunun **hangi görev fazında** başlayacağı ve **hangi şiddet
bandında** örnekleneceği artık tek bir donmuş dağılım nesnesinde
(``FailureDistribution``) yaşar. A4 koşum tarafının (spool-down, mekanik
gecikme) derinleştirmesi ``runner_jsbsim/flight.py`` enjeksiyon alanlarını
etkiler; bu modül yalnızca SENARYO parametrelerini zenginleştirir ve şema
alan setini (''type'', ''onset_phase'', ''severity'') asla değiştirmez —
``scenario.schema.json`` 1.0.0 DONMUŞTUR.

Başlangıç-faz ağırlıkları (gerekçe: kritik fazlar riskli). Şema
``onset_phase`` enum'u 1.1.0'da 6 değerlidir (``descent`` eklendi);
ÖRNEKLEME evreni ise geriye-uyum ve determinizm için 5 klasik fazda kalır
(``models.ONSET_PHASES``) — ``mission.PHASE_NAME_TO_ONSET_PHASE`` ALCALMA'yı
yine ``cruise``a eşler, alçalma payı seyir/yaklaşma ağırlıklarına
yansıtılmıştır:

* ``engine``: tırmanış %30 (motor kaybında irtifa+hız enerji marjı en dar,
  tek motorlu tırmanış gradyanı en kritik), seyir %25 (süre uzun, enerji
  marjı geniş), yaklaşma %20 (glideslope + itki marjı), kalkış %15 (pist
  performansı), iniş %10 (flare kısa, itki zaten düşük).
* ``flap_gear``: konfigürasyon değişim fazları: yaklaşma %55 (takım+flap
  uzatma anı), iniş %25 (go-around/takım dönüşü), kalkış %10 (takım geri
  çekilememe sürükleme cezası), tırmanış/seyir %5 (takım/flep kullanılmaz;
  yalnız sınır örnekleri).
* ``cg_shift``: düşük hız + yüksek hücum açısında trim yetkisi dar:
  kalkış %25, yaklaşma %25, iniş %20 (flare trim), tırmanış %20,
  seyir %10 (yüksek hız CG kaymasını kompanize eder).
* ``sensor_noise``: sensör her fazda açıktır; zarar kapı hassasiyeti ve
  hız marjının en dar olduğu yerde zirve yapar: yaklaşma %35, iniş %20,
  seyir %20 (uzun süre, birikim), tırmanış %15, kalkış %10.

Şiddet bantları (A4 enjeksiyon semantiğine göre; ``flight.py`` salt-okunur
okunarak hizalandı):

* ``engine`` (0.60-1.00): A4 itki tavanını ``max(0.05, 1 - sev)`` ile
  kırpar; %60 altı itki kaybı otopilotun itki marjı içinde kompanize
  edilip profil bilgisi taşımaz. 1.00 = tam kayıp (%5 taban itki zemini).
  W12 D1 (A1, ``runner_jsbsim/flight.py``): çok motorlu uçakta varsayılan
  kapsam **tek motor kaybıdır** (engine[0] ``ENGINE_SPOOL_TAU_S`` ile
  kalıntıya söner, diğer motor(lar) komut edilen gazda kalır); tek motorlu
  uçakta davranış eskisiyle aynıdır (toplam kayıp). Eski toplam itki kaybı
  senaryo ``failure`` sözlüğünde opsiyonel ``engine_scope: "all"`` (ya da
  ``scope: "all"``) alanıyla seçilir — alan şema sözleşmesine henüz
  eklenmedi (A5 şema notu; ``Failure.to_dict`` şimdilik yazmaz, flight.py
  yalnız ``failure.get`` ile opsiyonel okur; varsayılan ``"single"``).
* ``flap_gear`` (0.20-1.00): A4 0.3 eşiği altında takımı normal indirir
  (sağlıklı davranış); bant, sınır davranışı da örneklensin diye eşiğin
  hemen altına iner, ağırlık eşiğin üstündedir.
* ``cg_shift`` (0.15-1.00): A4 elevator biası ``0.08 × sev``; 0.15 altı
  bias 0.012 rad'ın altında komut payında kaybolur.
* ``sensor_noise`` (0.25-1.00): "sigma bandı" — A4 gürültü ölçekleri sabit
  sigma × severity'dir (örn. hdot sigma 2.0 fps); 0.25 altı kalibrasyon
  toleransı içinde etkisiz kalır, 1.00 = tam sigma.

Eşlik sınırlaması: ``max_concurrent_failures = 1`` — iki arıza aynı anda
olmaz (tek arıza/senaryo, mevcut desen). Şema ``failure`` nesnesi zaten
tek arıza üçlüsü taşır; kısıt hem şema biçimi hem bu sabitle iki taraftan
zorlanır.

Tür dağılımı: ``none`` payı 0.40 KORUNUR (temiz köşe oranı değişmez);
kalan olasılık 4 arıza türü arasında EŞİT bölünür (eski 20/15/15/10
ağırlıklarının yerine eşitlik — stratified mantığıyla tutarlı, tür
kapsaması dengelenir).

Determinizm kırılması (KABUL EDİLMİŞ): ``ScenarioGenerator.build_monte_carlo``
arıza çizimini artık bu dağılımdan yapar. Eski zincir (ağırlıklı tür +
izinli-faz uniform seçimi + şiddet uniform 0.1-1.0) arşivlenmiştir; AYNI
seed eski havuzu birebir üretemez. Kabul gerekçesi: eski dağılım faz-
şiddet eksenlerinde information-poor idi (faz uniform, şiddet uniform);
stratified/bantlı yeni taban Tier-1 filtresinin arıza kapsamasını gerçek
olarak iyileştirir. Yeni tabanın gerekçesi bu docstring'dedir ve
koordinatöre rapor edilmiştir.

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from .models import FAILURE_TYPES, ONSET_PHASES, Failure

FAILURE_KINDS: tuple[str, ...] = ("engine", "flap_gear", "cg_shift", "sensor_noise")
#: Eşlik Dağıtımı'nın kapsadığı 4 arıza türü; şema ``failure.type`` enum
#: sırasının "none" sonrası bölümüyle birebir hizalıdır. "none" arızasız
#: köşedir ve faz-şiddet profili taşımaz (severity daima 0.0).

_NONE_ONSET_PHASE: str = "cruise"
#: ``none`` için nötr başlangıç fazı (generator'un eski varsayılanı ile aynı).


@dataclass(frozen=True, slots=True)
class FailureDistribution:
    """Arıza profil dağılımı (donmuş): faz ağırlıkları + şiddet bantları.

    Alanlar:

    * ``none_weight``: temiz (arızasız) senaryo payı [0, 1].
    * ``*_phase_weights``: tür başına başlangıç-faz ağırlıkları; DEMET SIRASI
      ``models.ONSET_PHASES`` = (takeoff, climb, cruise, approach, landing)
      ile birebir hizalıdır ve her tür için 1.0'a toplanır (ağırlıklar
      olasılık kütle fonksiyonudur).
    * ``*_severity_band``: tür başına şiddet bandı ``(alt, üst)``;
      şiddet bant içinde tekdüze örneklenir ve 3 ondalığa yuvarlanır.
    * ``max_concurrent_failures``: eşlik sınırlaması — senaryo başına en
      fazla arıza sayısı; 1 = iki arıza aynı anda olmaz (şema ``failure``
      nesnesi tek arıza üçlüsü taşıdığından veri biçimi de bunu zorlar).

    Donmuşluktur; örnekler değiştirilemez, yeni davranış için yeni örnek
    kurulur (``models.Scenario``/``Wind``/``Failure`` deseni).
    """

    none_weight: float = 0.40
    engine_phase_weights: tuple[float, ...] = (0.15, 0.30, 0.25, 0.20, 0.10)
    flap_gear_phase_weights: tuple[float, ...] = (0.10, 0.05, 0.05, 0.55, 0.25)
    cg_shift_phase_weights: tuple[float, ...] = (0.25, 0.20, 0.10, 0.25, 0.20)
    sensor_noise_phase_weights: tuple[float, ...] = (0.10, 0.15, 0.20, 0.35, 0.20)
    engine_severity_band: tuple[float, float] = (0.60, 1.00)
    flap_gear_severity_band: tuple[float, float] = (0.20, 1.00)
    cg_shift_severity_band: tuple[float, float] = (0.15, 1.00)
    sensor_noise_severity_band: tuple[float, float] = (0.25, 1.00)
    max_concurrent_failures: int = 1

    def __post_init__(self) -> None:
        """Ağırlık/bant aralıklarını ve eşlik sınırlamasını doğrular."""
        if not 0.0 <= self.none_weight <= 1.0:
            raise ValueError(f"none_weight [0, 1] dışında: {self.none_weight}")
        if self.max_concurrent_failures < 1:
            raise ValueError(
                f"max_concurrent_failures en az 1 olmalı: {self.max_concurrent_failures}"
            )
        for kind in FAILURE_KINDS:
            weights = self.phase_weights(kind)
            if len(weights) != len(ONSET_PHASES):
                raise ValueError(
                    f"{kind} faz ağırlıkları {len(ONSET_PHASES)} elemanlı olmalı: {weights}"
                )
            if any(weight < 0.0 for weight in weights):
                raise ValueError(f"{kind} faz ağırlıkları negatif olamaz: {weights}")
            if abs(sum(weights) - 1.0) > 1e-9:
                raise ValueError(
                    f"{kind} faz ağırlıkları 1.0'a toplanmalı: toplam={sum(weights)}"
                )
            low, high = self.severity_band(kind)
            if not 0.0 <= low <= high <= 1.0:
                raise ValueError(
                    f"{kind} şiddet bandı [0, 1] içinde (alt ≤ üst) olmalı: {(low, high)}"
                )

    def phase_weights(self, kind: str) -> tuple[float, ...]:
        """Türün başlangıç-faz ağırlık demetini döndürür (ONSET_PHASES sırası)."""
        match kind:
            case "engine":
                return self.engine_phase_weights
            case "flap_gear":
                return self.flap_gear_phase_weights
            case "cg_shift":
                return self.cg_shift_phase_weights
            case "sensor_noise":
                return self.sensor_noise_phase_weights
            case _:
                raise ValueError(
                    f"bilinmeyen arıza türü: {kind!r} (izinli: {FAILURE_KINDS})"
                )

    def severity_band(self, kind: str) -> tuple[float, float]:
        """Türün şiddet bandını ``(alt, üst)`` olarak döndürür."""
        match kind:
            case "engine":
                return self.engine_severity_band
            case "flap_gear":
                return self.flap_gear_severity_band
            case "cg_shift":
                return self.cg_shift_severity_band
            case "sensor_noise":
                return self.sensor_noise_severity_band
            case _:
                raise ValueError(
                    f"bilinmeyen arıza türü: {kind!r} (izinli: {FAILURE_KINDS})"
                )

    def sample_kind(self, rng: random.Random) -> str:
        """Arıza türü çizer: önce ``none`` piyangosu, kalan 4 tür eşit paylaşır."""
        if rng.random() < self.none_weight:
            return "none"
        return FAILURE_KINDS[rng.randrange(len(FAILURE_KINDS))]

    def sample_phase(self, rng: random.Random, kind: str) -> str:
        """Türün faz ağırlıklarına göre başlangıç fazı çizer (şema enum içi)."""
        weights = self.phase_weights(kind)
        roll = rng.random() * sum(weights)
        cumulative = 0.0
        for phase, weight in zip(ONSET_PHASES, weights, strict=True):
            cumulative += weight
            if roll < cumulative:
                return phase
        return ONSET_PHASES[-1]  # yuvarlama payı: son faz garantisi

    def sample_severity(self, rng: random.Random, kind: str) -> float:
        """Şiddeti tür bandından tekdüze çizer ve 3 ondalığa yuvarlar."""
        low, high = self.severity_band(kind)
        return round(rng.uniform(low, high), 3)

    def sample_failure(self, rng: random.Random) -> dict[str, Any]:
        """Sözleşmeye-uygun failure sözlüğü çizer (şema alan seti aynen).

        Çizim sırası sabittir (determinizm): tür → faz → şiddet. Şema
        ``failure`` alanları {type, onset_phase, severity} aynen
        kullanılır: faz şema enum içindir, şiddet alanı mevcut olduğu
        için KULLANILMIŞTIR (band içi) — eksik/eklenen alan yoktur.
        ``none`` için severity 0.0 ve nötr faz ``cruise`` sabittir.
        """
        kind = self.sample_kind(rng)
        if kind == "none":
            return {"type": "none", "onset_phase": _NONE_ONSET_PHASE, "severity": 0.0}
        return {
            "type": kind,
            "onset_phase": self.sample_phase(rng, kind),
            "severity": self.sample_severity(rng, kind),
        }


DEFAULT_FAILURE_DISTRIBUTION: FailureDistribution = FailureDistribution()
#: Üretimin varsayılan arıza profili; gerekçeler sınıf docstring'indedir.


def sample_failure(rng: random.Random) -> dict[str, Any]:
    """Varsayılan dağılımdan sözleşmeye-uygun failure sözlüğü çizer.

    ``DEFAULT_FAILURE_DISTRIBUTION.sample_failure(rng)`` delegasyonudur;
    alan seti şema ``failure`` ile birebirdir (ek/eksik alan yok).
    """
    return DEFAULT_FAILURE_DISTRIBUTION.sample_failure(rng)


def gen_failure_stratified(count: int, seed: int = 42) -> list[dict[str, Any]]:
    """Tür-faz dağılımını EŞİT dağıtmış senaryo seti üretir (şema sözlükleri).

    Amaç: Tier-1 filtresinin arıza kapsaması — arıza türü × başlangıç
    fazı matrisinin (4 × 5 = 20 hücre) her hücresi eşit dolmalıdır ki
    filtre hiçbir arıza hücresini açlıktan kırmasın. Hücre seçimi diyagonal
    (Latin benzeri) dolaşımdır: ``tür = index % 4``,
    ``faz = (index // 4 + index % 4) % 5``. ``count ≥ 20`` iken tüm hücreler
    bire bir dolar; ``count < 20`` iken hücreler tek dolu/boş ayrımıyla
    dengelenir ve dolaşım her türü ve olabildiğince çok fayı kapsar.
    ``count > 20``'de ikinci tur baştan dolaşır (hücre başına ±1 dengesi).

    Gövde (rüzgâr/kütle/CG) mevcut MC zincirinden gelir:
    ``ScenarioGenerator.build_monte_carlo(count)`` (etkin tohum ``seed + 1``)
    gövdeleri üretir; MC'nin kendi arıza çizimi atılıp her kayda hücrenin
    arızası ``dataclasses.replace`` ile YAZILIR (kaynak senaryo değişmez).
    Hücre şiddeti tür bandından ayrı akışla (``random.Random(seed)``)
    çizilir — gövde ve şiddet akışları çakışmaz. Set ARIZA ODAKLI
    olduğundan ``none`` üretmez; temiz köşeler grid'in ``none`` hücrelerinden
    gelir. Kimlikler ``f{seed}-{index:06d}`` (f: failure-stratified) ile
    ``s``/``m`` havuzlarından ayrışır.

    Şema v1.1.0 dolgusu: kayıtlar ``Scenario.to_dict`` üzerinden opsiyonel
    6 fazlı ``phases`` dizisiyle ve MTOW üstü kütlelerde
    ``payload.margin_kg`` ile gelir; onset hücre evreni 5 klasik fazda
    kalır (determinizm korunur).

    Args:
        count: Üretilecek senaryo sayısı (0 → boş liste).
        seed: Örnekleme tohumu; aynı seed aynı seti verir (determinizm).

    Returns:
        ``scenario.schema.json`` ile birebir uyumlu sözlük listesi.

    Raises:
        ValueError: ``count`` negatifse.
    """
    if count < 0:
        raise ValueError(f"count negatif olamaz: {count}")
    if count == 0:
        return []
    distribution = DEFAULT_FAILURE_DISTRIBUTION
    from .generator import ScenarioGenerator  # tembel import: döngüyü kırar

    pool = ScenarioGenerator(seed=seed).build_monte_carlo(count)
    severity_rng = random.Random(seed)
    records: list[dict[str, Any]] = []
    for index, scenario in enumerate(pool):
        kind = FAILURE_KINDS[index % len(FAILURE_KINDS)]
        phase = ONSET_PHASES[
            (index // len(FAILURE_KINDS) + index % len(FAILURE_KINDS))
            % len(ONSET_PHASES)
        ]
        failure = Failure(
            type=kind,
            onset_phase=phase,
            severity=distribution.sample_severity(severity_rng, kind),
        )
        updated = replace(scenario, scenario_id=f"f{seed}-{index:06d}", failure=failure)
        records.append(updated.to_dict())
    return records


def count_failure_cells(
    records: Sequence[dict[str, Any]],
) -> dict[str, dict[str, int]]:
    """Kayıt listesinin tür-faz matrisini sayar (rapor/doğrulama yardımcısı).

    Dönen sözlük ``{arıza_türü: {faz: sayı}}`` biçimindedir ve yalnızca
    kayıtlarda GEÇEN hücreleri içerir; tüm matris için çağıran
    ``FAILURE_KINDS × ONSET_PHASES`` ile doldurur. Boş kayıt listesinde
    boş sözlük döner.
    """
    matrix: dict[str, dict[str, int]] = {}
    for record in records:
        failure = record["failure"]
        row = matrix.setdefault(str(failure["type"]), {})
        row[str(failure["onset_phase"])] = row.get(str(failure["onset_phase"]), 0) + 1
    return matrix


def format_failure_matrix(records: Sequence[dict[str, Any]]) -> str:
    """Tür-faz matrisini hizalı ASCII tablo olarak biçimlendirir (rapor).

    Satırlar ``FAILURE_KINDS`` (+ ``none``), sütunlar ``ONSET_PHASES``
    sırasındadır; eksik hücreler 0 yazılır. Boş kayıt listesinde sadece
    sıfır satırları döner. Matris hesabı ``count_failure_cells``
    üzerinden yapılır.
    """
    matrix = count_failure_cells(records)
    known = sum(sum(row.values()) for row in matrix.values())
    lines: list[str] = [
        "tur\\faz      " + " ".join(f"{phase:>9}" for phase in ONSET_PHASES)
    ]
    for kind in (*FAILURE_KINDS, "none"):
        row = matrix.get(kind, {})
        cells = " ".join(f"{row.get(phase, 0):>9}" for phase in ONSET_PHASES)
        lines.append(f"{kind:<12}{cells}")
    lines.append(f"(toplam {len(records)}; tur hücre toplami {known})")
    return "\n".join(lines)


__all__ = [
    "DEFAULT_FAILURE_DISTRIBUTION",
    "FAILURE_KINDS",
    "FailureDistribution",
    "count_failure_cells",
    "format_failure_matrix",
    "gen_failure_stratified",
    "sample_failure",
]

# Şema uyum notu (RAPOR): scenario.schema.json 1.0.0 ``failure`` alanları
# {type, onset_phase, severity} AYNEN kullanılır; şemada faz-başına ayrı
# şiddet/olasılık alanı YOKTUR, bu yüzden faz ağırlıkları ve şiddet
# bantları kod içinde (bu modülde) yaşar ve kayıtlara yansımaz. Alan
# eklemek donmuş sözleşmeyi kırardı (sürüm artışı + A1 onayı gerekir);
# karar koordinatöre raporlanmıştır.

if any(kind not in FAILURE_TYPES for kind in FAILURE_KINDS):
    raise ValueError("FAILURE_KINDS şema failure.type enum'uyla hizasız")  # pragma: no cover
