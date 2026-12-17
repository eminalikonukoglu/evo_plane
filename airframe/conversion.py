"""F-16 → F-16U insansızlaştırma dönüşüm hattı — A2 (Gövde / AeroSandbox).

plan.md §2 karar 29 ve §5 Gen 1: insanlı F-16 referans taban çizgisinden
insansız F-16U varyantına geçiş. Kaldırılan/eklenen kütleler: pilot +
fırlatma koltuğu + yaşam desteği ~136 kg (−), otonomi + datalink + sensör
işleme +45 kg (+), payload bölmesi 0–200 kg parametrik. CG kayması station
moment dengesinden metre olarak hesaplanır ve MAC kesrine çevrilir (işaret
sözleşmesi ``ConversionSpec`` ve ``convert`` belgelerinde).

Kütle modeli sabit noktalıdır (docs/jet_model_scan.md §4 Risk 2): f16.xml
boş kütleyi tek ``emptywt`` düğümünde tutar; bu nedenle kaldırma/ekleme önce
sözleşme kütlelerinde (``AircraftDefinition``) uygulanır, XML karşılıkları
``xml_export.mass_balance_xml`` ve ``xml_export.reset_payload_xml`` ile
üretilir (Faz 1 parametrik XML üreticisinin ilk parçaları, scan §5 madde 2).

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .definition import AircraftDefinition, Engine, Geometry, Mass

__all__ = [
    "F16_GEN0_SOURCE",
    "ConversionSpec",
    "compare",
    "convert",
    "validate_spec",
]

#: Gen 0 insanlı F-16 referans kaynağı (docs/jet_model_scan.md §2 ölçümleri):
#: 17,400 lb boş+pilot → 7,900 kg; ~30,584 lb MTOW → 13,900 kg; tek
#: F100-PW-229 turbofan 29k lbf ≈ 129 kN. Geometri değerleri temsilidir ve
#: ``contracts/examples/aircraft_def.example.json`` ile aynıdır; kesin
#: f16.xml ölçüleri Faz 1'de otomatik parse ile bağlanacak (scan §5 madde 2).
F16_GEN0_SOURCE: dict[str, Any] = {
    "aircraft_id": "jet_f16class_g000",
    "generation": 0,
    "base_model": "f16",
    "geometry": {
        "wingspan_m": 9.96,
        "wing_area_m2": 27.87,
        "sweep_deg": 40.0,
        "tail_volume_ratio": 0.72,
        "gear_height_m": 2.05,
        "cg_fraction": 0.31,
        "control_surface_scale": 1.0,
    },
    "mass": {"empty_kg": 7900.0, "mtow_kg": 13900.0},
    "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 129000.0},
}

#: Şema sözlüğünde iç içe gelen ve anahtar düzeyinde birleştirilen alt nesneler.
_NESTED_KEYS: tuple[str, ...] = ("geometry", "mass", "engine")


@dataclass(slots=True, frozen=True)
class ConversionSpec:
    """F-16U dönüşüm parametreleri (plan.md §2 karar 29, §5 Gen 1).

    İstasyonlar (``*_station_m``) nominal CG'den **ileri-pozitif** metre
    ofsetlerdir; %MAC kesri ise geriye-pozitiftir — metre→kesir çevirisi
    ``convert`` içinde işaret değiştirerek yapılır (gerekçe orada).

    Attributes:
        pilot_removal_kg: Kaldırılan pilot + fırlatma koltuğu + yaşam desteği
            kütlesi. Varsayılan 136 kg: F-16 pilotu + koltuk + survival
            ekipmanı literatürde ~300 lb (~136 kg) bandındadır (plan.md §2
            karar 29 "~136 kg"); Faz 1 XML moment analiziyle rafine edilecek.
        pilot_station_m: Pilot/koltuk kütlesinin nominal CG'nin önündeki
            (ileri yönde) istasyonu; varsayılan 1.10 m.
        avionics_add_kg: Eklenen otonomi + datalink + sensör işleme paketi.
        avionics_station_m: Aviyonik paket istasyonu; 0.0 = CG'ye yakın.
        payload_capacity_kg: Payload bölmesi kapasitesi (parametrik
            0–200 kg, plan.md §2 karar 29).
        payload_used_kg: Yüklü payload kütlesi (A3 senaryo seçimi).
        payload_station_m: Payload istasyonu (ileri-pozitif metre).
        cg_shift_extra_m: Moment dengesi dışı ek CG kayması (ileri-pozitif
            metre; örn. kanopi/kablaj kütle düzeltmeleri için pay).
    """

    pilot_removal_kg: float = 136.0
    pilot_station_m: float = 1.10
    avionics_add_kg: float = 45.0
    avionics_station_m: float = 0.0
    payload_capacity_kg: float = 200.0
    payload_used_kg: float = 0.0
    payload_station_m: float = 0.35
    cg_shift_extra_m: float = 0.0


def validate_spec(spec: ConversionSpec) -> list[str]:
    """Dönüşüm spec'inin tutarlılığını denetler; Türkçe ihlal mesajları üretir.

    Denetlenen koşullar: kütleler negatif olamaz; ``payload_used_kg``
    ``payload_capacity_kg``'yi aşamaz (plan.md §2 karar 29: 0–200 kg bandı).

    Args:
        spec: Denetlenecek dönüşüm parametreleri.

    Returns:
        Türkçe ihlal mesajlarının listesi; boş liste = spec geçerli.
    """
    problems: list[str] = []
    if spec.pilot_removal_kg < 0.0:
        problems.append(f"pilot_removal_kg negatif olamaz: {spec.pilot_removal_kg}")
    if spec.avionics_add_kg < 0.0:
        problems.append(f"avionics_add_kg negatif olamaz: {spec.avionics_add_kg}")
    if spec.payload_capacity_kg < 0.0:
        problems.append(
            f"payload_capacity_kg negatif olamaz: {spec.payload_capacity_kg}"
        )
    if spec.payload_used_kg < 0.0:
        problems.append(f"payload_used_kg negatif olamaz: {spec.payload_used_kg}")
    if spec.payload_used_kg > spec.payload_capacity_kg:
        problems.append(
            f"payload_used_kg ({spec.payload_used_kg}) payload_capacity_kg'yi "
            f"({spec.payload_capacity_kg}) aşamaz"
        )
    return problems


def _normalize(source: dict[str, Any] | AircraftDefinition) -> AircraftDefinition:
    """Kaynağı ``AircraftDefinition``'a normalize eder (girdi değişmez).

    Sözlük girdilerinde eksik alanlar ``F16_GEN0_SOURCE`` ile tamamlanır:
    kök anahtarlar (kimlik/jenerasyon) anahtar bazında, ``geometry`` /
    ``mass`` / ``engine`` alt sözlükleri anahtar düzeyinde birleştirilir.
    Böylece ``convert({})`` doğrudan Gen 0 F-16 referansını dönüştürür.
    """
    if isinstance(source, AircraftDefinition):
        return source
    if not isinstance(source, dict):
        raise TypeError(
            "source sözlük ya da AircraftDefinition olmalı; "
            f"aldığı tür: {type(source).__name__}"
        )
    merged: dict[str, Any] = dict(F16_GEN0_SOURCE)
    for key in _NESTED_KEYS:
        if key in source:
            merged[key] = {**merged[key], **source[key]}
    for key in ("aircraft_id", "generation", "base_model"):
        if key in source:
            merged[key] = source[key]
    return AircraftDefinition.from_dict(merged)


def _mac_estimate_m(geometry: Geometry) -> float:
    """MAC'i wing_area/wingspan ortalama kord yaklaşımıyla tahmin eder.

    **First-pass estimate:** trapez kanat için taper düzeltmeli gerçek MAC
    ve gerçek moment kolları Faz 1 XML moment analiziyle rafine edilecek
    (plan.md §11 Faz 1; docs/jet_model_scan.md §5 madde 2).
    """
    return geometry.wing_area_m2 / geometry.wingspan_m


def convert(
    source: dict[str, Any] | AircraftDefinition,
    spec: ConversionSpec | None = None,
) -> AircraftDefinition:
    """Kaynağı F-16U insansız varyantına dönüştürür (plan.md §2 karar 29).

    Dönüşüm matematiği (first-pass; Faz 1 XML moment analiziyle rafine):

    * ``delta_kg = -pilot_removal + avionics_add + payload_used``
    * ``mass.empty_kg += delta_kg``; ``mass.mtow_kg += delta_kg`` — MTOW aynı
      deltayla kayar (yapısal kütle bütçesi dönüşümle güncellenir; Mass
      sözleşmesi empty ≤ mtow koşulunu korur).
    * İleri-pozitif metre kayması: ``shift_m = (-(pilot_removal ×
      pilot_station) + avionics_add × avionics_station + payload_used ×
      payload_station) / yeni_empty + cg_shift_extra_m``.
    * ``cg_fraction += -shift_m / MAC``: %MAC kesri geriye-pozitif olduğu
      için ileri-pozitif metre kayması işaret değiştirir; böylece CG'nin
      önündeki pilotun kaldırılması CG'yi geriye taşır (plan.md §2 karar 29:
      "CG ileri→geri kayar"). MAC ≈ wing_area/wingspan ortalama kordudur ve
      kaynak ``cg_fraction`` da mutlaka metre cinsinden station varsayımıyla
      tahmini sayılır — **first-pass estimate**, Faz 1 XML moment analiziyle
      rafine edilecek. Kaynak ``cg_fraction`` tanımsızsa (şemada opsiyonel)
      CG kaydırılamaz ve None kalır.
    * Motor korunur (tek turbofan F100-PW-229, docs/jet_model_scan.md §2);
      ``base_model = "f16 (JSBSim PRODUCTION)"``,
      ``aircraft_id = f"f16u_g{generation:03d}"``.
    * Geometri korunur: kanopi/kokpit kaldırma geometrisi Faz 3 gövde
      evrimine bırakılır (plan.md §11 Faz 3). Limit kutusu denetimi ayrı
      adımdır (``AircraftDefinition.validate_limits``).

    Args:
        source: Şema biçiminde gövde sözlüğü ya da ``AircraftDefinition``;
            eksik alanlar Gen 0 F-16 referansından (``F16_GEN0_SOURCE``)
            tamamlanır, boş sözlük = doğrudan referans.
        spec: Dönüşüm parametreleri; ``None`` ise varsayılan spec.

    Returns:
        Dönüştürülmüş F-16U tanımı; hem nitelik hem şema-sözlük erişimiyle
        okunabilir (``d["mass"]["empty_kg"]``, bkz. ``AircraftDefinition``).

    Raises:
        ValueError: Spec geçersizse ya da türetilen CG MAC [0, 1] bandını
            aşarsa (Türkçe mesaj).
        KeyError: Sözlük kaynağında zorunlu alt alan eksikse (Türkçe mesaj).

    Examples:
        >>> d = convert({})  # boş sözlük = gömülü Gen 0 F-16 referansı
        >>> d.mass.empty_kg, d["mass"]["mtow_kg"]
        (7809.0, 13809.0)
        >>> d.aircraft_id, d.base_model
        ('f16u_g000', 'f16 (JSBSim PRODUCTION)')
        >>> c = convert({}, ConversionSpec(payload_used_kg=200.0))
        >>> c.mass.empty_kg, round(c.geometry.cg_fraction, 4)
        (8009.0, 0.3136)
    """
    spec = spec if spec is not None else ConversionSpec()
    problems = validate_spec(spec)
    if problems:
        raise ValueError("Geçersiz ConversionSpec: " + "; ".join(problems))
    base = _normalize(source)

    delta_kg = -spec.pilot_removal_kg + spec.avionics_add_kg + spec.payload_used_kg
    new_empty = base.mass.empty_kg + delta_kg
    new_mtow = base.mass.mtow_kg + delta_kg

    # İleri-pozitif station moment dengesi (kg·m): kaldırma negatif Δm katkısı,
    # ekleme pozitif Δm katkısı taşır (ConversionSpec işaret sözleşmesi).
    moment_forward = (
        -spec.pilot_removal_kg * spec.pilot_station_m
        + spec.avionics_add_kg * spec.avionics_station_m
        + spec.payload_used_kg * spec.payload_station_m
    )
    shift_forward_m = moment_forward / new_empty + spec.cg_shift_extra_m

    old_cg = base.geometry.cg_fraction
    new_cg: float | None = None
    if old_cg is not None:
        new_cg = old_cg - shift_forward_m / _mac_estimate_m(base.geometry)
    geometry = replace(base.geometry, cg_fraction=new_cg)
    return AircraftDefinition(
        aircraft_id=f"f16u_g{base.generation:03d}",
        generation=base.generation,
        geometry=geometry,
        mass=Mass(empty_kg=new_empty, mtow_kg=new_mtow),
        # Motor korunur: tek turbofan F100-PW-229 (docs/jet_model_scan.md §2).
        engine=Engine(
            type=base.engine.type,
            count=base.engine.count,
            max_thrust_n=base.engine.max_thrust_n,
        ),
        base_model="f16 (JSBSim PRODUCTION)",
    )


def compare(
    source: dict[str, Any] | AircraftDefinition,
    converted: dict[str, Any] | AircraftDefinition,
) -> dict[str, Any]:
    """Dönüşüm öncesi/sonrası kütle ve CG farklarının özet sözlüğü.

    Args:
        source: Dönüşüm öncesi kayıt (şema sözlüğü ya da tanım).
        converted: Dönüşüm sonrası kayıt (``convert`` çıktısı beklenir).

    Returns:
        Özet sözlüğü; anahtarların anlamı:

        * ``source_aircraft_id`` / ``converted_aircraft_id``: kimlikler.
        * ``generation``: dönüştürülmüş tanımın nesli.
        * ``delta_empty_kg``: Δempty = yeni boş kütle − eski boş kütle (kg).
        * ``delta_mtow_kg``: Δmtow (kg).
        * ``delta_cg_fraction``: Δcg, MAC kesrinde (geri-pozitif; pozitif
          değer = CG geriye kaydı); taraf tanımsızsa ``None``.

    Raises:
        TypeError: Kayıt ne sözlük ne ``AircraftDefinition`` ise.
    """
    before = _normalize(source)
    after = _normalize(converted)
    before_cg = before.geometry.cg_fraction
    after_cg = after.geometry.cg_fraction
    return {
        "source_aircraft_id": before.aircraft_id,
        "converted_aircraft_id": after.aircraft_id,
        "generation": after.generation,
        "delta_empty_kg": after.mass.empty_kg - before.mass.empty_kg,  # Δempty
        "delta_mtow_kg": after.mass.mtow_kg - before.mass.mtow_kg,  # Δmtow
        # Δcg_fraction: MAC kesri farkı (geri-pozitif); CG tanımsızsa None:
        "delta_cg_fraction": (
            None if before_cg is None or after_cg is None else after_cg - before_cg
        ),
    }
