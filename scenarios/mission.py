"""Tam görev profili motoru — A3 (Senaryo Üretici).

plan.md §2 karar 3'ün "tam görev profili" gereğini karşılar: kalkış →
tırmanış → seyir → alçalma → yaklaşma → iniş şeklinde altı fazlı, F-16
ölçeğinde gerçekçi bir görev profili. Her ``MissionPhase`` süreyi, hedef
irtifa/hızı, bu fazda tutulması gereken değerlendirme kapısını ve 0-40 kt
rüzgâr aralığından bu faza düşen zarfı taşar (plan.md §2 karar 5: 0-40 kt +
gust + shear; karar 6: MTOW+%20; karar 4: 4 arıza türü — bu üçü
``gen_mission_scenarios`` içinde mevcut grid + MC altyapısından gelir).

Faz süre gerekçeleri (F-16 sınıfı jet, plan.md §2 karar 1-2):

* KALKIS   ~40 sn: F-16 kalkış yuvarlanması + ilk tırmanış payı; MTOW+%20
  kütlede yuvarlanma mesafesi uzadığı için cömert tutulur.
* TIRMANIS ~120 sn: 500 → 22.000 ft; askeri güçle ~10.000 fpm ortalama
  tırmanış, F-16 sınıfı için gerçekçi.
* SEYIR    ~300 sn: görev bölgesinde ~5 dk bekleme/devriye (FL250 bandı).
* ALCALMA  ~150 sn: 22.000 → 8.000 ft seyir hızından kontrollü alçalma
  (~5.600 fpm ortalama).
* YAKLASMA ~90 sn: 8.000 → 1.500 ft + 300 → 180 kt konfigürasyon ve
  glideslope yakalama; F-16 yaklaşma hızı bandı.
* INIS     ~60 sn: flare + dokunma + rollout başlangıcı.

Toplam 760 sn ≈ 12,7 dk — planın 12-13 dk tam görev hedefiyle uyumlu.

Rüzgâr zarfı gerekçesi (``wind_envelope_kt``, 0-40 kt ölçekli): kalkış ve
iniş %100 (40 kt; düşük hız, yer etkisi ve pist kenar boşluğu rüzgâr
etkisini tam boyutta hissettirir); tırmanış %80 (32 kt) ve alçalma %70
(28 kt; yüksek hız marjı bir miktar pay bırakır); yaklaşma %90 (36 kt;
düşük hız + glideslope hassasiyeti); seyir %60 (24 kt; yüksek irtifada
gust genliği hız marjına karşı küçük kalır).

Profil evrimi (``apply_profile_actions``): A7 kök neden aksiyonlarından
``mission_profile`` türündekiler bu modülde uygulanabilir hale gelmiştir —
``approach.speed_margin_kt`` ve ``profile.approach_speed`` hedefleri YAKLAŞMA
fazının hedef hızına aynı kuralla uygulanır (adım = yön × ağırlık × 5 kt ×
``step_scale``; mutlak hız bandı 40-200 kt, gerekçeler fonksiyon
docstring'inde). ``step_scale`` (varsayılan 1.0 — geriye uyum) durgunluk
boost merdivenini (×1/×2/×3/×4) profile taşır (W9-B2). Fazlar
donmuş dataclass olduğundan değişim ``dataclasses.replace`` ile kopya
üzerinde yapılır; ``FULL_MISSION`` asla değiştirilmez. Sahiplik dışı türler
(gövde → A2, otopilot → A5, kütle → A2/A1) gerekçeyle ``skipped`` listesine
düşer.

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from metrics.actions import ActionType, Direction, EvolutionAction

from .generator import ScenarioGenerator

WIND_MAX_KT: float = 40.0
#: plan.md §2 karar 5: senaryo rüzgâr aralığının üst sınırı (kt).

PROFILE_VALUES: tuple[str, ...] = (
    "takeoff",
    "climb",
    "cruise",
    "approach",
    "landing",
    "full_mission",
)
#: ``scenario.schema.json`` (1.0.0) ``profile`` alanının enum değerleri;
#: şema DONMUŞ durumdadır, bu demet onunla birebir hizalı tutulur.

_REQUIRED_SCENARIO_KEYS: tuple[str, ...] = (
    "scenario_id",
    "seed",
    "profile",
    "wind",
    "mass_kg",
    "cg_offset_m",
    "failure",
)
#: Şemanın ``required`` listesi; ``inject_phase`` bunun varlığını denetler.

PHASE_NAME_TO_ONSET_PHASE: dict[str, str] = {
    "KALKIS": "takeoff",
    "TIRMANIS": "climb",
    "SEYIR": "cruise",
    "ALCALMA": "cruise",
    "YAKLASMA": "approach",
    "INIS": "landing",
}
#: Görev faz adı → şema ``failure.onset_phase`` enum karşılığı (GERİYE-UYUM
#: eşlemesi). Şema 1.1.0 ``descent`` değerini ``onset_phase`` enum'una
#: ekledi; ancak arıza başlangıç-fazı örneklemesi 5 klasik fazda kaldığından
#: ALCALMA eşlemesi ``cruise``ta bırakılmıştır — davranış değişmez,
#: ``descent`` onset'i üretici tarafında A4'ün enjeksiyon seçimine açık
#: kalır (şema tarafı: ``tests/test_schema_v110``).

PHASE_NAME_TO_SCHEMA_PHASE: dict[str, str] = {
    "KALKIS": "takeoff",
    "TIRMANIS": "climb",
    "SEYIR": "cruise",
    "ALCALMA": "descent",
    "YAKLASMA": "approach",
    "INIS": "landing",
}
#: Görev faz adı → şema v1.1.0 ``phases[].name`` enum karşılığı (şema söz
#: dağarcığı İngilizce'dir). ``ALCALMA`` artık KENDİ ``descent`` değerine
#: eşlenir; ``failure.onset_phase`` tarafındaki eski ``cruise`` eşlemesi
#: (``PHASE_NAME_TO_ONSET_PHASE``) geriye-uyum için aynen yaşar — arıza
#: başlangıç-fazı örneklemesi 5 klasik fazda kalır (determinizm korunur).

PROFILE_CONTRACT_NOTE: str = (
    "scenario.schema.json 1.1.0 profil bilgisini 'profile' enum string'i "
    "YANINDA opsiyonel 'phases' detay dizisi olarak da tasir: üretim akışı "
    "artık her kayda 6 fazlı detayı yazıyor (bkz. phases_to_schema; alan "
    "yoksa tüketici v1.0.0 davranışıyla koddaki FULL_MISSION'dan okur). "
    "1.0.0 döneminde faz-detay alanı YOKTU ve inject_phase yalnızca "
    "'profile' alanını yazardı; tüm eklemeler opsiyonel olduğundan eski "
    "üretimler 1.1.0 altında geçerli kalır."
)
#: Sözleşme notu: şema v1.1.0 (geriye-uyumlu) faz detayını opsiyonel
#: ``phases`` dizisinde taşır; üretici bu diziyi doldurur, ``inject_phase``
#: ise yalnızca ``profile`` alanını yazmaya devam eder (donmuş davranış).


@dataclass(frozen=True, slots=True)
class MissionPhase:
    """Tek görev fazının tanımı (donmuş; örnekler değiştirilemez).

    Alanlar:

    * ``name``: faz adı (KALKIS/TIRMANIS/SEYIR/ALCALMA/YAKLASMA/INIS).
    * ``duration_s``: faz süresi (saniye).
    * ``altitude_ft``: faz sonunda hedeflenen irtifa (feet, MSL).
    * ``speed_kt``: faz hedef hızı (kt; alçak irtifada IAS, seyirde TAS
      yorumu koşumcu A4'ün model bağlamına düşer).
    * ``evaluation_gate``: bu fazda tutulması gereken başarı kapısı; koşumcu
      fazı kapatırken bu koşulu değerlendirir (örn. "glim_slip < 5 deg").
    * ``wind_envelope_kt``: 0-40 kt aralığından bu faza ölçeklenen zarf
      (kalkış/iniş 40, seyir 24 ...; gerekçe modül docstring'inde).
    * ``effective_wind_kt``: ``apply_wind_scale`` ile doldurulan mutlak
      etkin rüzgâr (kt); varsayılan 0.0 (henüz ölçeklenmemiş).
    """

    name: str
    duration_s: float
    altitude_ft: float
    speed_kt: float
    evaluation_gate: str
    wind_envelope_kt: float
    effective_wind_kt: float = 0.0

    @property
    def wind_exposure(self) -> float:
        """Zarfın 0-40 kt aralığındaki payı (0..1)."""
        return self.wind_envelope_kt / WIND_MAX_KT

    def __post_init__(self) -> None:
        """Fiziksel ve sözcük dağarcığı aralıklarını doğrular."""
        if not self.name:
            raise ValueError("name boş olamaz")
        if self.duration_s <= 0.0:
            raise ValueError(f"duration_s pozitif olmalı: {self.duration_s}")
        if self.altitude_ft < 0.0:
            raise ValueError(f"altitude_ft negatif olamaz: {self.altitude_ft}")
        if self.speed_kt <= 0.0:
            raise ValueError(f"speed_kt pozitif olmalı: {self.speed_kt}")
        if not self.evaluation_gate:
            raise ValueError("evaluation_gate boş olamaz")
        if not 0.0 <= self.wind_envelope_kt <= WIND_MAX_KT:
            raise ValueError(
                f"wind_envelope_kt [0, {WIND_MAX_KT}] dışında: {self.wind_envelope_kt}"
            )
        if not 0.0 <= self.effective_wind_kt <= self.wind_envelope_kt + 1e-9:
            raise ValueError(
                f"effective_wind_kt zarfı aşamaz: {self.effective_wind_kt} "
                f"> {self.wind_envelope_kt}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Alan adlarıyla sözlük döndürür (koşumcu A4'ün faz yorumu için)."""
        return {
            "name": self.name,
            "duration_s": self.duration_s,
            "altitude_ft": self.altitude_ft,
            "speed_kt": self.speed_kt,
            "evaluation_gate": self.evaluation_gate,
            "wind_envelope_kt": self.wind_envelope_kt,
            "effective_wind_kt": self.effective_wind_kt,
            "wind_exposure": round(self.wind_exposure, 2),
        }


FULL_MISSION: tuple[MissionPhase, ...] = (
    MissionPhase(
        name="KALKIS",
        duration_s=40.0,
        altitude_ft=500.0,
        speed_kt=180.0,
        evaluation_gate="lateral_dev < 15 ft",
        wind_envelope_kt=40.0,  # %100 maruz: yer etkisi + düşük hız.
    ),
    MissionPhase(
        name="TIRMANIS",
        duration_s=120.0,
        altitude_ft=22000.0,
        speed_kt=350.0,
        evaluation_gate="vspeed > 500 fpm",
        wind_envelope_kt=32.0,  # %80: yüksek tırmanma hızı pay bırakır.
    ),
    MissionPhase(
        name="SEYIR",
        duration_s=300.0,
        altitude_ft=22000.0,
        speed_kt=450.0,
        evaluation_gate="alt_dev < 200 ft",
        wind_envelope_kt=24.0,  # %60: yüksek irtifa, geniş hız marjı.
    ),
    MissionPhase(
        name="ALCALMA",
        duration_s=150.0,
        altitude_ft=8000.0,
        speed_kt=300.0,
        evaluation_gate="sink_rate < 3000 fpm",
        wind_envelope_kt=28.0,  # %70: kontrollü alçalma, hız marjı yüksek.
    ),
    MissionPhase(
        name="YAKLASMA",
        duration_s=90.0,
        altitude_ft=1500.0,
        speed_kt=180.0,
        evaluation_gate="glim_slip < 5 deg",
        wind_envelope_kt=36.0,  # %90: düşük hız + glideslope hassasiyeti.
    ),
    MissionPhase(
        name="INIS",
        duration_s=60.0,
        altitude_ft=0.0,
        speed_kt=140.0,
        evaluation_gate="sink_rate < 600 fpm",
        wind_envelope_kt=40.0,  # %100 maruz: flare/rollout rüzgâra açık.
    ),
)
#: Tam görev profili (plan.md §2 karar 3, §6): 6 faz, toplam 760 sn.


def mission_total_s(phases: tuple[MissionPhase, ...] = FULL_MISSION) -> float:
    """Verilen faz listesinin toplam süresini döndürür (varsayılan: tam görev)."""
    return sum((phase.duration_s for phase in phases), 0.0)


def apply_wind_scale(phase: MissionPhase, wind_kt: float) -> MissionPhase:
    """Fazın rüzgâr zarfını mutlak rüzgârla ölçekler.

    ``wind_kt`` senaryonun ortalama rüzgârıdır (0-40 kt, plan.md §2 karar 5);
    etkin rüzgâr = ``wind_kt × faz maruziyeti``. Maruziyet katsayılarının
    (kalkış/iniş %100, seyir %60 ...) gerekçesi modül docstring'indedir:
    yerde ve düşük hızda rüzgâr düzeltme payı tamdır; yüksek irtifada hız
    marjı gust genliğini emdiği için seyirde etki %60'a iner.

    Args:
        phase: Ölçeklenecek görev fazı.
        wind_kt: Ortalama rüzgâr hızı (kt); [0, 40] aralığında olmalı.

    Returns:
        ``effective_wind_kt`` doldurulmuş YENİ ``MissionPhase``; faz donmuş
        olduğu için özgün örnek değişmez.

    Raises:
        ValueError: ``wind_kt`` [0, 40] aralığının dışındaysa.
    """
    if not 0.0 <= wind_kt <= WIND_MAX_KT:
        raise ValueError(f"wind_kt [0, {WIND_MAX_KT}] dışında: {wind_kt}")
    effective = round(wind_kt * phase.wind_exposure, 1)
    return replace(phase, effective_wind_kt=effective)


APPROACH_PHASE_NAME: str = "YAKLASMA"
#: Profil aksiyonlarının uygulandığı faz: rüzgâr kesmesi en çok düşük hız +
#: glideslope hassasiyeti olan yaklaşmayı vurur (plan.md §6 faz tablosu).

SPEED_MARGIN_STEP_KT: float = 5.0
#: Tam ağırlıkta (1.0) tek aksiyonun eklediği/azalttığı hız marjı (kt).
#: Havacılık pratiğinde hız tamponları 5 kt kademeleriyle konuşulur (Vref+5);
#: ağırlık (0-1) RCA önceliğini payın büyüklüğüne çevirir (0.90 → 4.5 kt).

APPROACH_SPEED_MIN_KT: float = WIND_MAX_KT
#: YAKLAŞMA hızının mutlak alt sınırı (kt): havuzun 0-40 kt rüzgâr bandıyla
#: tutarlılık — en güçlü havuz rüzgârı (40 kt) yaklaşma hızına erişiyorsa
#: yaklaşma uçulamaz; hız bandın altına inmez.

APPROACH_SPEED_MAX_KT: float = 200.0
#: YAKLAŞMA hızının mutlak üst sınırı (kt): taban 180 + 20 kt pay. Bandı
#: aşan istenen değer sınıra kırpılır (``bound`` alanıyla şeffaf); kırpım
#: sıfır hareket üretirse aksiyon gerekçeyle atlanır.

PROFILE_MIN_STEP_SCALE: float = 0.25
#: Etkin adım çarpanı alt sınırı (metrics.strategy.MIN_STEP_SCALE ile aynı).

PROFILE_MAX_STEP_SCALE: float = 4.0
#: Etkin adım çarpanı üst sınırı: durgunluk boost tavanı ×4.

MAX_APPROACH_STEP_KT: float = SPEED_MARGIN_STEP_KT * PROFILE_MAX_STEP_SCALE
#: Tek aksiyonun hız adımı tavanı (20 kt = 5 kt × ×4): weight ≤ 1 ve
#: step_scale ≤ 4 ile istenen adım bunu aşamaz (aşım ValueError).

APPROACH_SPEED_MARGIN_TARGET: str = "approach.speed_margin_kt"
#: A7 ``wind_shear_energy_mgmt`` hedefi (A7 ACTION_TABLE): YAKLAŞMA fazı
#: hızına rüzgâr kesmesi payı ekler/azaltır.

PROFILE_APPROACH_SPEED_TARGET: str = "profile.approach_speed"
#: A7 W4 ``mission_profile`` hedefi (``approach_energy_excess`` /
#: ``shear_energy_mgmt`` / ``heavy_shear_crash`` satırları): YAKLAŞMA fazı
#: hızına ``approach.speed_margin_kt`` ile aynı kuralla uygulanır.

APPROACH_SPEED_TARGETS: tuple[str, ...] = (
    APPROACH_SPEED_MARGIN_TARGET,
    PROFILE_APPROACH_SPEED_TARGET,
)
#: Bu modülde uygulanan ``mission_profile`` hedefleri: iki ad da aynı YAKLAŞMA
#: faz hızına eşlenir (adım = yön × ağırlık × 5 kt; bant [40, 200] kt).

_FOREIGN_TYPE_REASONS: dict[ActionType, str] = {
    # Sahiplik dışı aksiyon türlerinin Türkçe skip gerekçeleri; A7'nin A2/A5
    # yönlendirmesi sürer, bu modülde uygulanmaz (sessiz kayıp yok).
    ActionType.AIRFRAME_GEOMETRY: "gövde geometrisi A2 (AeroSandbox) sahipliğindedir",
    ActionType.AUTOPILOT_GAIN: "otopilot kazancı A5 (PX4 ikizi) sahipliğindedir",
    ActionType.AUTOPILOT_STRUCTURE: "otopilot yapısı A5 (PX4 ikizi) sahipliğindedir",
    ActionType.WEIGHT_BUDGET: "kütle bütçesi A2/A1 sahipliğindedir",
}

_CANONICAL_PHASE_NAMES: tuple[str, ...] = tuple(
    phase.name for phase in FULL_MISSION
)
#: ``profile`` enum'unun "full_mission" sözünün gerektirdiği kanonik faz
#: adları ve sırası; profil girdileri buna göre doğrulanır.


@dataclass(frozen=True, slots=True)
class ProfileAppliedAction:
    """Uygulanan tek profil aksiyonunun kaydı (kırpım dahil, şeffaf).

    Attributes:
        target_param: Uygulanan aksiyonun A7 hedef dizgesi
            (``approach.speed_margin_kt`` ya da ``profile.approach_speed``).
        phase_name: Güncellenen faz adı (``YAKLASMA``).
        action_type: Aksiyon türü (A7 ``ActionType``; her zaman
            ``mission_profile``).
        direction: Uygulanan yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1 aralığında).
        signed_step_kt: İşaretli adım (kt): yön × ağırlık × 5.0.
        before_kt: Uygulama öncesi faz hızı (kt).
        requested_kt: İstenen hız (kt; mutlak bant kırpımı öncesi).
        after_kt: Uygulanan hız (kt; mutlak bant içinde).
        bound: Kırpım yönü: ``"high"``/``"low"``; kırpım yoksa ``None``.
    """

    target_param: str
    phase_name: str
    action_type: ActionType
    direction: Direction
    weight: float
    signed_step_kt: float
    before_kt: float
    requested_kt: float
    after_kt: float
    bound: str | None


@dataclass(frozen=True, slots=True)
class ProfileSkippedAction:
    """Uygulanamayan tek profil aksiyonunun kaydı (gerekçe zorunlu).

    Sahiplik dışı türler (gövde → A2, otopilot → A5, kütle → A2/A1), bu
    modülde eşlenmeyen ``mission_profile`` hedefleri (ör.
    ``engine_out.glide_profile``), ağırlık/yön ihlali ve mutlak bantta
    sıfır hareket üreten istekler buraya düşer; sayıları nesil günlüğüne
    ``ProfileActionResult.skipped`` üzerinden taşınır.

    Attributes:
        target_param: A7 hedef dizgesi.
        action_type: Aksiyon türü (A7 ``ActionType``).
        direction: İstenen yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı.
        reason: Türkçe gerekçe (sahiplik / eşlenmeyen hedef / bant).
    """

    target_param: str
    action_type: ActionType
    direction: Direction
    weight: float
    reason: str


@dataclass(frozen=True, slots=True)
class ProfileActionResult:
    """``apply_profile_actions`` çıktısı: kayıt listeleri + evrilmiş profil.

    Attributes:
        applied: Uygulanan aksiyon kayıtları; mutlak banda kırpılanlar da
            buradadır, ``bound`` alanı kırpımı ayırt eder.
        skipped: Uygulanamayan aksiyonlar (Türkçe gerekçeyle).
        changed_phases: Hızı gerçekten değişen fazların YENİ örnekleri
            (görev sırasını izler); hiçbir değişim yoksa boş demet.
        profile: Evrilmiş profilin TAMAMI (girdi sırasını korur);
            ``gen_mission_scenarios(profile=...)``'a doğrudan verilir.
    """

    applied: tuple[ProfileAppliedAction, ...]
    skipped: tuple[ProfileSkippedAction, ...]
    changed_phases: tuple[MissionPhase, ...]
    profile: tuple[MissionPhase, ...]


def _as_profile_tuple(
    profile: Sequence[MissionPhase], arg: str
) -> tuple[MissionPhase, ...]:
    """Profil girdisini doğrulayıp demete çevirir (kanonik 6 faz sözleşmesi).

    ``str`` de bir ``Sequence`` olduğundan (ve tek ``MissionPhase`` yaygın
    bir karışıklık olduğundan) açıkça reddedilir. Faz adları ve sırası
    ``FULL_MISSION`` kanonik sırasıyla birebir olmalıdır: kayıtlara yazılan
    ``profile`` enum değeri ``"full_mission"`` sözü verir; 6 fazlı tam görev
    olmayan bir demet bu sözü yalanlar.

    Args:
        profile: Faz demeti ya da listesi.
        arg: Hata mesajlarında kullanılacak girdi adı.

    Returns:
        Doğrulanmış faz demeti.

    Raises:
        TypeError: Demet/liste değilse ya da öğeleri ``MissionPhase``
            değilse.
        ValueError: Boşsa ya da kanonik faz adları/sırası tutmuyorsa.
    """
    if isinstance(profile, (str, bytes, MissionPhase)):
        raise TypeError(f"{arg} MissionPhase demeti olmalı; gelen: {type(profile).__name__}")
    if not isinstance(profile, (list, tuple)):
        raise TypeError(f"{arg} MissionPhase demeti olmalı; gelen: {type(profile).__name__}")
    items = tuple(profile)
    if not items:
        raise ValueError(f"{arg} boş olamaz; 'full_mission' 6 fazlı tam görevdir")
    for item in items:
        if not isinstance(item, MissionPhase):
            raise TypeError(f"{arg} öğeleri MissionPhase olmalı: {item!r}")
    names = tuple(phase.name for phase in items)
    if names != _CANONICAL_PHASE_NAMES:
        raise ValueError(
            f"{arg} kanonik 6 fazı taşımıyor: {names} (beklenen: {_CANONICAL_PHASE_NAMES})"
        )
    return items


def phases_to_schema(profile: Sequence[MissionPhase] | None = None) -> list[dict[str, Any]]:
    """Profil demetini şema v1.1.0 ``phases`` dizisine çevirir (üretim dolgusu).

    ``scenario.schema.json`` 1.1.0'ın opsiyonel ``phases`` alanı, A3'ün
    ``PROFILE_CONTRACT`` notundaki faz-bazlı detay dizisinin şema
    karşılığıdır; bu fonksiyon o çeviriyi TEK noktada yapar:

    * ``name``: ``PHASE_NAME_TO_SCHEMA_PHASE`` ile şema söz dağarcığına
      (İngilizce) çevrilir; ``ALCALMA`` → ``descent`` — A4'ün ``descent``
      faz enjeksiyonu gerçek faz üstünde ifade edilebilir.
    * ``duration_s``: faz süresi (şemada ZORUNLU alan).
    * ``altitude_ft``/``speed_kt``: fazın hedef irtifası/hızı (opsiyonel).
    * ``wind_envelope_kt``: fazın mission zarf payı (kalkış/iniş 40, seyir
      24 ...). Bu SABİT paydır — senaryo rüzgârından ölçeklenmez; senaryoya
      özgü etkin rüzgâr (``apply_wind_scale``) şema ``phases`` alanı
      olmadığından YAZILMAZ (üretici çıktısı şema söz dağarcığının dışına
      çıkmaz).
    * ``evaluation_gate``: faz kapanış başarı kapısı (A4/A6 değerlendirme
      izi için).

    Args:
        profile: Çevrilecek faz demeti; ``None`` → ``FULL_MISSION``.
            ``apply_profile_actions`` çıktısı gibi evrilmiş bir demet de
            verilebilir (girdi değiştirilmez).

    Returns:
        Şema v1.1.0 ``phases`` dizisi: JSON-uyumlu faz sözlükleri listesi
        (görev sırasında).

    Raises:
        TypeError: ``profile`` demet/liste değilse ya da öğeleri
            ``MissionPhase`` değilse.
        ValueError: Boş ya da kanonik 6 faz adını/sırasını taşmayan demette.
    """
    return [
        {
            "name": PHASE_NAME_TO_SCHEMA_PHASE[phase.name],
            "duration_s": phase.duration_s,
            "altitude_ft": phase.altitude_ft,
            "speed_kt": phase.speed_kt,
            "wind_envelope_kt": phase.wind_envelope_kt,
            "evaluation_gate": phase.evaluation_gate,
        }
        for phase in _as_profile_tuple(FULL_MISSION if profile is None else profile, "profile")
    ]


def _validate_step_scale(value: Any, label: str = "step_scale") -> float:
    """Etkin adım çarpanını [PROFILE_MIN_STEP_SCALE, PROFILE_MAX_STEP_SCALE] bandında doğrular."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} sayısal olmalı; gelen: {value!r}")
    scale = float(value)
    if not math.isfinite(scale):
        raise ValueError(f"{label} sonlu olmalı; gelen: {value!r}")
    if not PROFILE_MIN_STEP_SCALE <= scale <= PROFILE_MAX_STEP_SCALE:
        raise ValueError(
            f"{label} [{PROFILE_MIN_STEP_SCALE}, {PROFILE_MAX_STEP_SCALE}] dışında: {scale} "
            "(durgunluk boost'u ×1/×2/×3/×4 adım çarpanıdır)"
        )
    return scale


def apply_profile_actions(
    actions: Sequence[EvolutionAction],
    profile: Sequence[MissionPhase] | None = None,
    *,
    step_scale: float = 1.0,
) -> ProfileActionResult:
    """A7 evrim aksiyonlarını görev profiline uygular (mission_profile bacağı).

    ``metrics.actions.recommend`` çıktısındaki aksiyonları kural tablosuyla
    uygular; diğer uygulayıcıların (A2 gövde, A5 otopilot) sahiplik
    desenini izler:

    * ``airframe_geometry`` / ``autopilot_*`` / ``weight_budget`` → sahiplik
      dışı; gerekçeyle ``skipped`` (A7'nin A2/A5 yönlendirmesi sürer).
    * ``mission_profile`` + ``approach.speed_margin_kt`` ya da
      ``profile.approach_speed`` → YAKLAŞMA fazının ``speed_kt``'si işaretli
      adım kadar kaydırılır. İki hedef adı da aynı faza aynı kuralla
      uygulanır; hangisinin uygulandığı ``ProfileAppliedAction.target_param``
      alanında korunur.
    * ``mission_profile`` + diğer hedefler (ör. ``engine_out.glide_profile``)
      → bu modülde uygulama alanı yok; gerekçeyle ``skipped`` (gerekçe iki
      bilinen hedefi listeler).

    Adım boyu (gerekçe): ``signed_step_kt = yön × ağırlık × 5.0 kt ×
    step_scale``. Havacılık pratiğinde hız tamponları 5 kt kademeleriyle
    konuşulur (Vref+5); shear enerji marjı tek nesilde bu kademiyi
    aşmamalıdır. Ağırlık (0-1) RCA önceliğini payın büyüklüğüne çevirir:
    birincil 0.90 → 4.5 kt, destekleyici 0.60 → 3.0 kt, yardımcı 0.40 → 2.0 kt
    (step_scale=1.0). Durgunluk boost'u ``step_scale`` ×1/×2/×3/×4 ile adımı
    büyütür (0.90 × 5 kt × ×2 = 9.0 kt ... ×4 = 18.0 kt; güvenlik tavanı
    ``MAX_APPROACH_STEP_KT`` = 20 kt, bant [0.25, 4.0] dışı ``ValueError``);
    mutlak hız bandı kırpımı yine her adımda uygulanır.

    Mutlak limitler: YAKLAŞMA hızı ``[APPROACH_SPEED_MIN_KT,
    APPROACH_SPEED_MAX_KT]`` = ``[40.0, 200.0]`` kt bandında tutulur. Alt
    sınır havuzun 0-40 kt rüzgâr bandıyla tutarlılıktır: en güçlü havuz
    rüzgârı (40 kt) yaklaşma hızına erişiyorsa yaklaşma uçulamaz. Üst
    sınır 200.0 kt (taban 180 + 20 kt pay). Bandı aşan istenen değer
    sınıra kırpılır; ``bound`` alanı ve requested/after farkı kırpımı
    şeffaf raporlar (A2 ``ClampedAction`` ilkesinin tek sınıflı
    karşılığı). Kırpım sıfır hareket üretirse (before == after) aksiyon
    gerekçeyle ``skipped`` olur — uygulanmamış aksiyon "applied" sayılmaz.

    Donmuşluk: fazlar ``dataclasses.replace`` ile KOPYA üzerinde
    güncellenir; girdi profili (ve ``FULL_MISSION``) asla değiştirilmez.
    ``recommend`` aynı (tür, hedef) çiftini tek aksiyonda birleştirir; ancak
    iki hedef adı aynı YAKLAŞMA hızına eşlendiğinden aynı çağrıda ikisi de
    varsa aksiyonlar listedeki sırayla ardışık uygulanır (istifleme) ve her
    adım yine bant içinde kırpılır.

    Args:
        actions: A7 ``recommend`` çıktısı gibi ``EvolutionAction`` listesi.
        profile: Uygulama tabanı profil demeti; ``None`` → ``FULL_MISSION``.
        step_scale: Etkin adım çarpanı (varsayılan 1.0 — geriye uyum);
            durgunluk boost merdiveni ×1/×2/×3/×4'ü apply katmanına taşır.
            ``[PROFILE_MIN_STEP_SCALE, PROFILE_MAX_STEP_SCALE]`` dışı
            ``ValueError``; adım ``MAX_APPROACH_STEP_KT`` tavanını aşamaz.

    Returns:
        ``ProfileActionResult``: uygulanan/atlanan kayıtlar, değişen fazlar
        ve evrilmiş profil demeti.

    Raises:
        TypeError: ``actions``/``profile`` tipi uyumsuzsa.
        ValueError: ``profile`` boş ya da kanonik 6 fazı taşımıyorsa.
    """
    if not isinstance(actions, (list, tuple)):
        raise TypeError(f"actions liste olmalı; gelen: {type(actions).__name__}")
    for item in actions:
        if not isinstance(item, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {item!r}")
    scale = _validate_step_scale(step_scale)
    base = _as_profile_tuple(FULL_MISSION if profile is None else profile, "profile")
    approach_index = next(
        index for index, phase in enumerate(base) if phase.name == APPROACH_PHASE_NAME
    )

    phases: list[MissionPhase] = list(base)
    applied: list[ProfileAppliedAction] = []
    skipped: list[ProfileSkippedAction] = []
    mutated: list[str] = []

    for action in actions:

        def _skip(reason: str, _action: EvolutionAction = action) -> ProfileSkippedAction:
            return ProfileSkippedAction(
                target_param=_action.target_param,
                action_type=_action.action_type,
                direction=_action.direction,
                weight=_action.weight,
                reason=reason,
            )

        if action.action_type != ActionType.MISSION_PROFILE:
            skipped.append(
                _skip(
                    _FOREIGN_TYPE_REASONS.get(
                        action.action_type, "bilinmeyen aksiyon türü"
                    )
                )
            )
            continue
        if action.target_param not in APPROACH_SPEED_TARGETS:
            known = ", ".join(repr(target) for target in APPROACH_SPEED_TARGETS)
            skipped.append(
                _skip(
                    f"mission_profile hedefi bu modülde eşlenmedi: "
                    f"{action.target_param!r} (bilinen: {known})"
                )
            )
            continue
        if not 0.0 < action.weight <= 1.0:
            skipped.append(
                _skip(f"ağırlık (0, 1] dışında: {action.weight}; adım hesaplanamaz")
            )
            continue
        if action.direction not in (Direction.INCREASE, Direction.DECREASE):
            skipped.append(
                _skip(
                    f"bilinmeyen yön: {action.direction!r} (izinli: increase/decrease)"
                )
            )
            continue

        phase = phases[approach_index]
        before = phase.speed_kt
        sign = 1.0 if action.direction == Direction.INCREASE else -1.0
        raw_step = sign * action.weight * SPEED_MARGIN_STEP_KT * scale
        if abs(raw_step) > MAX_APPROACH_STEP_KT + 1e-9:
            raise ValueError(
                f"{action.target_param}: hız adımı {raw_step:+.2f} kt güvenlik tavanı "
                f"±{MAX_APPROACH_STEP_KT:.0f} kt'yi aşıyor (weight={action.weight}, "
                f"step_scale={scale})"
            )
        step = round(raw_step, 1)
        requested = round(before + step, 1)
        clamped = round(
            min(max(requested, APPROACH_SPEED_MIN_KT), APPROACH_SPEED_MAX_KT), 1
        )
        if clamped == before:
            if requested == before:
                zero_reason = (
                    f"adım yuvarlamayla sıfırlandı (ağırlık {action.weight}); "
                    f"hız {before} kt değişmedi"
                )
            else:
                side = "üst" if requested > before else "alt"
                zero_reason = (
                    f"istenen {requested} kt mutlak {side} sınırda sıfır hareket "
                    f"üretir (mevcut {before} kt; bant "
                    f"[{APPROACH_SPEED_MIN_KT}, {APPROACH_SPEED_MAX_KT}] kt)"
                )
            skipped.append(_skip(zero_reason))
            continue
        bound: str | None = None
        if clamped != requested:
            bound = "high" if requested > clamped else "low"
        phases[approach_index] = replace(phase, speed_kt=clamped)
        if phase.name not in mutated:
            mutated.append(phase.name)
        applied.append(
            ProfileAppliedAction(
                target_param=action.target_param,
                phase_name=phase.name,
                action_type=action.action_type,
                direction=action.direction,
                weight=action.weight,
                signed_step_kt=step,
                before_kt=before,
                requested_kt=requested,
                after_kt=clamped,
                bound=bound,
            )
        )

    changed = tuple(phase for phase in phases if phase.name in mutated)
    return ProfileActionResult(
        applied=tuple(applied),
        skipped=tuple(skipped),
        changed_phases=changed,
        profile=tuple(phases),
    )


def inject_phase(profile: str, scenario: dict[str, Any]) -> dict[str, Any]:
    """Scenario sözlüğüne profil bilgisini sözleşmeye uygun biçimde yazar.

    ``inject_phase`` bilinçli olarak YALNIZCA ``profile`` alanını yazar ve
    başka hiçbir anahtara dokunmaz (pin'li davranış: girdi + ``profile``
    dışında birebir aynı sözlük döner). Şema v1.1.0'daki opsiyonel
    ``phases`` dolgusu üretim akışının işidir (``Scenario.to_dict`` ve
    ``gen_mission_scenarios``); bu fonksiyon onları değiştirmez.

    Args:
        profile: Yazılacak profil değeri; ``PROFILE_VALUES`` içinde olmalı.
        scenario: Şema alanlarını taşıyan Scenario sözlüğü
            (örn. ``Scenario.to_dict()`` çıktısı).

    Returns:
        ``profile`` yazılmış YENİ sözlük; girdi sözlük değiştirilmez.

    Raises:
        TypeError: ``scenario`` sözlük değilse.
        ValueError: ``profile`` enum dışıysa veya zorunlu şema anahtarları
            eksikse.
    """
    if not isinstance(scenario, dict):
        raise TypeError(f"scenario sözlük olmalı: {type(scenario).__name__}")
    if profile not in PROFILE_VALUES:
        raise ValueError(f"bilinmeyen profil: {profile!r} (izinli: {PROFILE_VALUES})")
    missing = [key for key in _REQUIRED_SCENARIO_KEYS if key not in scenario]
    if missing:
        raise ValueError(f"scenario sözlüğünde zorunlu anahtarlar eksik: {missing}")
    updated = dict(scenario)
    updated["profile"] = profile
    return updated


SCENARIO_EMPTY_KG: float = 6400.0
#: SCENARIO üreticisinin boş ağırlık varsayılanı (``ScenarioGenerator()``
#: ``base_empty_kg=6400``; W10 kütle kırpımı tabanı; tanım uçağının boş
#: kütlesiyle uyumlu — ``aircraft_def`` örneği de 6400 kg).
LB_TO_KG: float = 0.45359237
#: lb → kg (flight.py tank/sabitleriyle aynı çevrim).
SCENARIO_MTOW_KG: float = 12000.0
#: SCENARIO üreticisinin MTOW varsayılanı (``ScenarioGenerator()`` ``mtow_kg``);
#: ``payload.margin_kg`` kütle kırpımı sonrası bunun üzerinden türetilir.


def _scenario_mass_bounds_kg(empty_kg: float = SCENARIO_EMPTY_KG) -> tuple[float, float]:
    """W10 senaryo kütle bandı (kg): ``[empty + min_fuel, empty + tank]``.

    ``runner_jsbsim.flight`` sabitleri TEK KAYNAK olarak tembel import
    edilir (modül düzeyinde import flight → mission döngüsü yaratırdı):
    ``MIN_FUEL_LBS=3000`` (≈ 1360,8 kg) ve ``TANK_INT_LBS + TANK_EXT_LBS``
    (12954 lb ≈ 5875,8 kg). Varsayılan boş 6400 kg ile bant ≈
    **[7760,8, 12275,8] kg** — eski havuzun 6400 kg (150 köşe) ve 13296 /
    14388 kg (MTOW+%20) uçları ``flight.py``'da kırpılıp beyan dışı kütleyle
    uçuyordu (%49,3 senaryo). ``flight.py`` kırpımı güvenlik ağı olarak kalır.
    """
    from runner_jsbsim.flight import MIN_FUEL_LBS, TANK_EXT_LBS, TANK_INT_LBS

    min_kg = empty_kg + float(MIN_FUEL_LBS) * LB_TO_KG
    max_kg = empty_kg + (float(TANK_INT_LBS) + float(TANK_EXT_LBS)) * LB_TO_KG
    return min_kg, max_kg


#: Sabit rota uzunluğu (nm): ``fuel_route_kg`` bütün uçakları bu mesafeye indirger.
#: Görev saatle bittiği için ham mesafe gövdeye göre değişir (~80 nm).
MISSION_ROUTE_NM: float = 80.0


def _effective_scenario_key(record: dict[str, Any]) -> tuple[Any, ...]:
    """Uçuşu gerçekten değiştiren alanlar (rüzgâr 0 iken yön, arızasızken faz etkisizdir)."""
    wind, failure = record["wind"], record["failure"]
    calm = float(wind["speed_kt"]) == 0.0
    healthy = failure["type"] == "none"
    return (
        float(wind["speed_kt"]),
        0.0 if calm else float(wind["direction_deg"]),
        float(record["mass_kg"]),
        float(record["cg_offset_m"]),
        failure["type"],
        None if healthy else failure["onset_phase"],
        None if healthy else float(failure["severity"]),
    )


def gen_mission_scenarios(
    count: int,
    seed: int = 42,
    profile: Sequence[MissionPhase] | None = None,
) -> list[dict[str, Any]]:
    """Görev profili senaryoları üretir (grid + MC altyapısı yeniden kullanılır).

    Rüzgâr/kütle/CG/arıza örneklemesi ``ScenarioGenerator.build_pool(...,
    small_ok=True)`` ile yapılır: küçük sayılarda modüler adımlı grid alt
    kümesi + Monte Carlo karışımı; ``count`` ≥ grid boyutunda tam grid +
    MC. Faz bilgisi her kayda ``inject_phase(..., "full_mission")`` ile
    işlenir; kimlikler ``m{seed}-{index:06d}`` biçimindedir (generator
    havuzunun ``s{seed}-...`` kimliklerinden ayrışsın diye).

    ``profile`` parametresi havuzun üretildiği profil sürümünü seçer:
    ``None`` (varsayılan) → ``FULL_MISSION``; ``apply_profile_actions``
    çıktısı gibi evrilmiş bir demet verilebilir (A1 evrim zinciri havuzu
    evrilmiş profille üretir). Girdi doğrulanır: ``MissionPhase`` demeti,
    boş olamaz ve kanonik 6 faz adını/sırasını taşımak zorundadır —
    kayıtlara yazılan ``profile`` enum değeri ``"full_mission"`` sözü
    verir; başka bir demet bu sözü yalanlar. Şema v1.1.0 dolgusu: her
    kayıt 6 fazlı opsiyonel ``phases`` dizisi taşır — varsayımda kanonik
    ``FULL_MISSION`` detayı (``Scenario.to_dict``), evrilmiş profil
    verildiğinde o profilin GERÇEK detayı (``phases_to_schema(profile)``;
    artık kayıt profil sürümünü taşır, dürüstlük notu v1.0.0'daki
    "kayıtlar profilden bağımsızdır" kısıtını kaldırmıştır). Fazların
    kayıtlara yazılması RNG zincirini etkilemez: tohum ve çekirdek alanlar
    aynı seed'de birebir aynıdır.

    W10 kütle kırpımı: her kaydın ``mass_kg``'i ``[empty_kg + min_fuel,
    empty_kg + tank]`` bandına (varsayılan ≈ [7760,8, 12275,8] kg) çekilir;
    ``payload.margin_kg`` bant sonrası kütleyle tutarlı yeniden türetilir.
    Rüzgâr/CG/arıza çekilişleri generator'ın aynı RNG zincirinden gelir
    (yalnız kütle değerleri değişir).

    Args:
        count: Üretilecek senaryo sayısı (0 → boş liste).
        seed: Örnekleme tohumu; MC alt havuzu generator kuralı gereği
            ``seed + 1`` kullanır — aynı seed aynı havuzu verir.
        profile: Havuzun üretildiği profil; ``None`` → ``FULL_MISSION``.

    Returns:
        ``scenario.schema.json`` alanlarıyla birebir uyumlu sözlük listesi.

    Raises:
        ValueError: ``count`` negatifse ya da ``profile`` doğrulamayı
            geçmezse.
    """
    if count < 0:
        raise ValueError(f"count negatif olamaz: {count}")
    _as_profile_tuple(FULL_MISSION if profile is None else profile, "profile")
    if count == 0:
        return []
    generator = ScenarioGenerator(seed=seed)
    pool = generator.build_pool(count, small_ok=True)
    #: Kopya kayıtların yerine geçecek ek Monte Carlo çekilişleri: havuzun kendi
    #: MC zincirinin devamı (ilk ``n_mc`` çekiliş havuzdakiyle aynıdır, atlanır).
    n_mc = sum(1 for item in pool if item.seed == seed + 1)
    spares = iter(generator.build_monte_carlo(n_mc + count)[n_mc:])
    seen: set[tuple[Any, ...]] = set()
    # Şema v1.1.0: evrilmiş profil verildiyse phases, o profilin gerçek
    # detayıyla yazılır (varsayımda Scenario.to_dict kanonik detayı yazar).
    # Şablon kayıt başına izole kopyalanır (paylaşılan nesne mutasyonu yok).
    phases_detail = (
        [dict(phase) for phase in phases_to_schema(profile)]
        if profile is not None
        else None
    )
    mass_min_kg, mass_max_kg = _scenario_mass_bounds_kg()
    #: W10 kütle kırpımı: generator havuzu (rüzgâr/CG/arıza çekilişleri AYNI
    #: RNG zinciriyle) üretildikten sonra yalnız ``mass_kg`` beyan edilen bant
    #: [empty + min_fuel, empty + tank] içine çekilir (6400 → ≈7760,8;
    #: 13296/14388 → ≈12275,8). ``payload.margin_kg`` kütle ile tutarlı
    #: yeniden türetilir (MTOW üstü → kütle − MTOW; altı → alan kaldırılır).
    #: Rüzgâr/arıza dağılımı ve seed eşlemesi değişmez; yalnız kütle değerleri
    #: (ve türetilmiş payload marjı) değişir.
    scenarios: list[dict[str, Any]] = []

    def _clamped_record(item: Any) -> dict[str, Any]:
        record = item.to_dict()
        raw_mass = float(record["mass_kg"])
        if raw_mass < mass_min_kg:
            record["mass_kg"] = mass_min_kg
        elif raw_mass > mass_max_kg:
            record["mass_kg"] = mass_max_kg
        else:
            record["mass_kg"] = raw_mass
        clamped_mass = float(record["mass_kg"])
        if clamped_mass > SCENARIO_MTOW_KG + 1e-9:
            record["payload"] = {
                "margin_kg": round(clamped_mass - SCENARIO_MTOW_KG, 3)
            }
        else:
            record.pop("payload", None)
        return record

    for index, item in enumerate(pool):
        record = _clamped_record(item)
        if _effective_scenario_key(record) in seen:
            for spare in spares:
                replacement = _clamped_record(spare)
                if _effective_scenario_key(replacement) not in seen:
                    record = replacement
                    break
        seen.add(_effective_scenario_key(record))
        record["scenario_id"] = f"m{seed}-{index:06d}"
        if phases_detail is not None:
            record["phases"] = [dict(phase) for phase in phases_detail]
        scenarios.append(inject_phase("full_mission", record))
    return scenarios


def _format_phase_row(phase: MissionPhase) -> str:
    """Faz özet satırı: ad, süre, irtifa, hız, zarf ve kapı."""
    return (
        f"{phase.name:<9} {phase.duration_s:6.0f} sn  {phase.altitude_ft:8.0f} ft  "
        f"{phase.speed_kt:4.0f} kt  zarf={phase.wind_envelope_kt:4.1f} kt "
        f"(%{phase.wind_exposure * 100:.0f})  gate={phase.evaluation_gate}"
    )


def _print_record(record: dict[str, Any], prefix: str = "") -> None:
    """Tek senaryo sözlüğünü iki satırda özetler (ASCII, CLI dostu)."""
    wind = record["wind"]
    failure = record["failure"]
    shear = "acik" if wind["shear"]["enabled"] else "kapali"
    print(
        f"{prefix}{record['scenario_id']}: profil={record['profile']} "
        f"ruzgar={wind['speed_kt']:.1f}kt@{wind['direction_deg']:.0f}deg "
        f"gust={wind['gust_kt']:.1f} shear={shear}"
    )
    print(
        f"{prefix}  kutle={record['mass_kg']:.1f}kg cg={record['cg_offset_m']:+.3f}m "
        f"ariza={failure['type']}@{failure['onset_phase']} "
        f"sev={failure['severity']:.2f} seed={record['seed']}"
    )


def _run_profile_evolution_demo() -> None:
    """A7 aksiyonlarının profil uygulamasını örneklendirir (recommend → apply)."""
    from metrics.actions import recommend  # tembel import: demo hafif kalsın

    actions = recommend({"root_causes": ["wind_shear"]})
    result = apply_profile_actions(actions)
    print("\nProfil evrimi ornegi: recommend({'root_causes': ['wind_shear']})")
    for record in result.applied:
        print(
            f"  {record.target_param}: {record.before_kt} -> {record.after_kt} kt "
            f"({record.phase_name}, adim={record.signed_step_kt:+.1f} kt, "
            f"agirlik={record.weight:.2f})"
        )
    for record in result.skipped:
        print(f"  {record.target_param}: atlandi ({record.reason})")
    approach = next(p for p in result.profile if p.name == APPROACH_PHASE_NAME)
    print(
        f"  evrilmis profil: {mission_total_s(result.profile):.0f} sn, "
        f"YAKLASMA hizi={approach.speed_kt} kt, degisen faz={len(result.changed_phases)}"
    )
    pool = gen_mission_scenarios(3, profile=result.profile)
    print(f"  gen_mission_scenarios(3, profile=evrilmis): {len(pool)} kayit")


def _run_demo() -> None:
    """Profil tablosu + örnek senaryolar + rüzgâr ölçekleme + profil evrimi."""
    total_s = mission_total_s()
    print(
        f"Tam Gorev Profili (F-16 olcegi, 6 faz, "
        f"toplam {total_s:.0f} sn = {total_s / 60.0:.1f} dk):"
    )
    for phase in FULL_MISSION:
        print(f"  {_format_phase_row(phase)}")
    print()
    sample = gen_mission_scenarios(3, seed=42)
    print("gen_mission_scenarios(3, seed=42) ornek ciktisi:")
    for record in sample:
        _print_record(record, prefix="  ")
    windiest = max(sample, key=lambda record: record["wind"]["speed_kt"])
    demo_wind = float(windiest["wind"]["speed_kt"])
    print(
        f"\nRuzgar olcekleme ornegi ({windiest['scenario_id']}, "
        f"ruzgar={demo_wind:.1f} kt):"
    )
    for phase in FULL_MISSION:
        scaled = apply_wind_scale(phase, demo_wind)
        print(
            f"  {phase.name:<9} zarf={phase.wind_envelope_kt:4.1f} kt "
            f"-> etkin={scaled.effective_wind_kt:5.1f} kt"
        )
    print(f"\nSozlesme notu: {PROFILE_CONTRACT_NOTE}")
    _run_profile_evolution_demo()


def _run_pool(count: int, seed: int) -> None:
    """``count`` adet tam görev senaryosu üretip özetini yazar."""
    records = gen_mission_scenarios(count, seed)
    print(f"Tam gorev senaryolari (count={count}, seed={seed})")
    for record in records:
        _print_record(record, prefix="  ")
    if records:
        speeds = [float(record["wind"]["speed_kt"]) for record in records]
        masses = [float(record["mass_kg"]) for record in records]
        print(f"ruzgar araligi: {min(speeds):.1f}..{max(speeds):.1f} kt")
        print(f"kutle araligi: {min(masses):.1f}..{max(masses):.1f} kg")


def main(argv: list[str] | None = None) -> int:
    """CLI giriş noktası: ``--demo`` profili gösterir, ``N --seed S`` havuz üretir."""
    parser = argparse.ArgumentParser(
        prog="python -m scenarios.mission",
        description="Tam gorev profili (6 faz) ve gorev senaryo uretimi (A3).",
    )
    parser.add_argument(
        "count",
        nargs="?",
        type=int,
        default=None,
        help="uretilecek gorev senaryosu sayisi (verilmezse demo calisir)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="ornekleme tohumu (varsayilan: 42)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="profil tablosu + ornek senaryolar + sozlesme notu (demo modu)",
    )
    args = parser.parse_args(argv)
    if args.demo or args.count is None:
        _run_demo()
        return 0
    if args.count < 1:
        parser.error("count en az 1 olmalidir")
    _run_pool(args.count, args.seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
