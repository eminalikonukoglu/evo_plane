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

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from typing import Any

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
#: Görev faz adı → şema ``failure.onset_phase`` enum karşılığı. Şemada ayrı
#: bir "descent" değeri yoktur; ALCALMA en yakın faz olan "cruise"a
#: eşlenir (bu kısıt koordinatör kararına raporlanmıştır).

PROFILE_CONTRACT_NOTE: str = (
    "scenario.schema.json 1.0.0 profil bilgisini yalnizca 'profile' enum "
    "string'i olarak tasir; faz-bazli detay dizisi (phases/segments) YOKTUR. "
    "inject_phase bu yuzden yalnizca 'profile' alanini yazar; 6 fazli detay "
    "kodda (FULL_MISSION) yasar ve tuketiciler (A4/A6) profili buradan "
    "genisletir. Faz-detay alani eklemek donmus sozlesmeyi kirar (surum "
    "artisi + A1 onayi gerekir); karar koordinatore raporlanmistir."
)
#: Sözleşme kısıtı notu: şemada faz-detay alanı bulunmadığı için ayrıntılı
#: profil kodda yaşar; bu engel koordinatör kararına raporlanmıştır.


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


def inject_phase(profile: str, scenario: dict[str, Any]) -> dict[str, Any]:
    """Scenario sözlüğüne profil bilgisini sözleşmeye uygun biçimde yazar.

    Donmuş ``scenario.schema.json`` (1.0.0) profil bilgisini yalnızca
    ``profile`` enum string'i olarak taşır (bkz. ``PROFILE_CONTRACT_NOTE``);
    bu nedenle faz detayı sözlüğe eklenmez, yalnızca ``profile`` alanı
    yazılır. Şemada faz-detay alanı olmadığı için alternatif yol yoktur; bu
    engel koordinatör kararına raporlanmıştır.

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


def gen_mission_scenarios(count: int, seed: int = 42) -> list[dict[str, Any]]:
    """Tam görev profili senaryoları üretir (grid + MC altyapısı yeniden kullanılır).

    Rüzgâr/kütle/CG/arıza örneklemesi ``ScenarioGenerator.build_pool(...,
    small_ok=True)`` ile yapılır: küçük sayılarda modüler adımlı grid alt
    kümesi + Monte Carlo karışımı; ``count`` ≥ grid boyutunda tam grid +
    MC. Faz bilgisi her kayda ``inject_phase(..., "full_mission")`` ile
    işlenir; kimlikler ``m{seed}-{index:06d}`` biçimindedir (generator
    havuzunun ``s{seed}-...`` kimliklerinden ayrışsın diye).

    Args:
        count: Üretilecek senaryo sayısı (0 → boş liste).
        seed: Örnekleme tohumu; MC alt havuzu generator kuralı gereği
            ``seed + 1`` kullanır — aynı seed aynı havuzu verir.

    Returns:
        ``scenario.schema.json`` alanlarıyla birebir uyumlu sözlük listesi.

    Raises:
        ValueError: ``count`` negatifse.
    """
    if count < 0:
        raise ValueError(f"count negatif olamaz: {count}")
    if count == 0:
        return []
    generator = ScenarioGenerator(seed=seed)
    pool = generator.build_pool(count, small_ok=True)
    scenarios: list[dict[str, Any]] = []
    for index, item in enumerate(pool):
        record = item.to_dict()
        record["scenario_id"] = f"m{seed}-{index:06d}"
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


def _run_demo() -> None:
    """Profil tablosu + örnek senaryolar + rüzgâr ölçekleme + sözleşme notu."""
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
