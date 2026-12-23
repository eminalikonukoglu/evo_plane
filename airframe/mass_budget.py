"""W11-MASS — kütle, CG ve atalet bütçesi (aircraft_def v1.1/v1.2, AeroSandbox).

Bu modül bir ``aircraft_def`` tanımından (``AircraftDefinition`` ya da sözlük)
bileşen kütlelerini, ağırlık merkezini (CG), kütle atalet tensörünü ve ıslak
alanı **geometri-duyarlı** biçimde türetir. Tüm çıktılar deterministiktir.

**Koordinat kuralı (genom v2):** ``x`` ileri pozitif, ``y`` sağa pozitif,
``z`` yukarı pozitif. Orijin **kanat kök hücum kenarıdır** (x = 0 kök LE);
``planform.stations[].le_x_m`` doğrudan bu eksendedir (geriye süpürme → uçta
negatif). Gövde ``fuselage.sections[].x_frac`` burundan kuyruğa 0→1 ölçülür
ve kanat kök LE'si gövde boyunun geleneksel düzenlerde %34'ünde
(``_WING_ROOT_LE_FRACTION``, ``morphology._WING_ROOT_LE_FRACTION`` ile aynı),
uçan kanat/BWB/lifting_body düzenlerinde %15'inde
(``_FLYING_WING_ROOT_LE_FRACTION``) varsayılır: gövde kesiti ``f`` için
``x_ileri = (a − f)·L``. ``cg_fraction = (x_LE,MAC − x_CG)/MAC``
(0 = MAC hücum kenarı, 1 = MAC firar kenarı). AeroSandbox ``Airplane``/``Wing``
nesneleri geri-pozitif x kullanır (``x_asb = −x_ileri``); bu modülde
AeroSandbox yalnız **kütle özellikleri** için çağrılır ve ``MassProperties``
eksen-göreli tanımlı olduğundan ayrıca dönüşüm gerekmez.

**Yöntem (her bileşen için):**

* **Kanat** — alan: ``planform.stations`` varsa istasyonlardan trapez
  entegrasyonu (``S = 2∫c dy``, ``MAC = ∫c²dy/∫c dy``, ``y_MAC = ∫yc dy/∫c dy``);
  yoksa ``geometry.wing_area_m2`` + ``morphology.layout_from_geometry``
  (taper/kalınlık ``morph_genes`` ya da varsayılan). Alan yoğunluğu:
  ``mass_balance.wing_kg_m2`` verilmişse o, yoksa sınıf tabanlı mühendislik
  formülü ``62·(AR/4)^0.35·(0.12/(t/c))^0.5`` kg/m² (30–160 aralığına
  kırpılır). Atalet: her yarı-kanat istasyon aralıkları 4 alt-şeride bölünür;
  her şerit AeroSandbox ``mass_properties_of_rectangular_prism`` ile
  modellenir ve ``MassProperties.__add__`` (paralel eksen teoremi dahil)
  yığılır (süpürme/dihedral/taper doğal olarak girer).
* **Gövde** — ``fuselage.sections`` varsa Ramanujan elips çevresi kesit
  boyunca entegre edilir (ıslak alan ``∫P dx``); yoksa ``length_m`` /
  ``max_width_m`` / ``max_height_m`` zarfından ``0.785·π·d_eq·L`` (prolate
  elipsoid oranı); blok hiç yoksa geleneksel düzenlerde eski F-16 sınıfı zarf
  (``L = 15.03 m``, ``1.44 m × 1.60 m``; ``morphology`` kesit tablolarının
  maksimumları), uçan kanat/BWB/lifting_body düzenlerinde kanattan türetilen
  pod zarfı (``L = 0.60·b``, ``W = 0.14·b``, ``H = 0.10·b``).
  Kütle ``22 kg/m² × ıslak alan``; atalet AeroSandbox
  ``mass_properties_of_ellipsoid(L/2, W/2, H/2)`` + öz CG'ye taşıma.
* **Kuyruk / canard** — ``tails`` bloklarından (alan, ``arm_m``,
  ``taper``, ``thickness_ratio``); blok yoksa ``geometry.tail_volume_ratio``
  ve ``morphology`` kuyruk geometrisinden türetilir. ``flying_wing`` /
  ``tailless`` düzenlerinde kuyruk yok sayılır. Kütle ``0.55 × wing_kg_m2``
  (canard ``0.60``); atalet ``mass_properties_of_rectangular_prism``.
* **Motor** — ``engine.count × (max_thrust_n / N/kg)``; sınıf katsayıları
  ``turbofan 75``, ``turbojet 55``, ``piston 20`` N/kg (F100/F110 sınıfı
  turbofan ≈ 75–78 N/kg kuru itki/ağırlık; pistonlu 180 hp sınıfı ≈ 20 N/kg
  statik itki). Her motor bir nokta kütledir
  (``MassProperties(mass, x_cg, y_cg, z_cg)``); konum ``propulsion.units``
  ``position_m`` varsa oradan, yoksa MAC %40 gerisinde (``x_LE,MAC −
  0.40·MAC``), çoklu motorda simetrik yayılmış ``y``.
* **Sabit sistemler / aviyonik** — ``mass_balance.items`` ve/veya
  ``fixed_systems_kg`` verilmişse onlar nokta kütle olarak eklenir; yoksa
  tanımdaki ``mass.empty_kg`` − ana bileşenler (artık) kullanılır (artık
  asgari payın altındaysa asgari pay konur ve uyarı yazılır).
* **Payload** — ``payload_kg > 0`` ise gövde/ekipman istasyonunda nokta
  kütledir; CG/atalet yüklü (boş + payload) konfigürasyon içindir. Dönen
  ``empty_kg`` = boş kütle + payload (plan §2.4 XML sözleşmesi: ``emptywt =
  empty_kg − payload_kg``); ``payload_kg=0`` iken gerçek boş kütledir.
  Tanımdaki ``mass.empty_kg`` karşılaştırması payload hariç boş kütleyle
  yapılır.

**Birim:** atalet içeride kg·m²; ``inertia_slug_ft2`` tek yerde
``KG_M2_PER_SLUG_FT2 = 1.35581795`` ile bölünür (1 lbf = 1 slug·ft/s²,
1 lbf = 4.4482216152605 N, 1 ft = 0.3048 m → 1 slug = 14.5939029372 kg;
1 slug·ft² = 14.5939029372 × 0.3048² = 1.3558179483 kg·m²). İşaret kuralı
standart matematiksel tensördür: ``Ixz = −Σ m (x−x_cg)(z−z_cg)`` (AeroSandbox
``MassProperties`` ile aynı; x ileri, z yukarı eksenlerde).

**Sınırlar:** bu bir kavramsal tasarım bütçesidir; katsayılar F-16 sınıfı
savaş uçağı verisinden kalibre edilmiş sınıf tabanlı mühendislik
yaklaşımlarıdır — mutlak doğruluk iddiası yoktur (ör. ±%20–30 bant).
``definition.mass.empty_kg`` / ``mtow_kg`` ile farklar ``warnings``'e yazılır,
hata değildir.

Sahiplik: W11-MASS (docs/w11_plan.md §2.2, §4).
"""

from __future__ import annotations

import dataclasses
import math
import re
from itertools import pairwise
from typing import Any, NamedTuple

from . import morphology

__all__ = [
    "KG_M2_PER_SLUG_FT2",
    "estimate_mass_budget",
    "mass_balance_block",
    "wetted_area",
]

# =============================================================================
# 1) Sabitler (tüm katsayılar tek yerde, kaynakları yorumlarda)
# =============================================================================

KG_M2_PER_SLUG_FT2: float = 1.35581795
#: 1 slug·ft² = 14.5939029372 kg × (0.3048 m)² = 1.35581794833 kg·m² (tek birim sabiti).
_SLUG_FT2_PER_KG_M2: float = 1.0 / KG_M2_PER_SLUG_FT2

_WING_ROOT_LE_FRACTION: float = 0.34
#: Kanat kök LE'sinin gövde boyunca burundan konumu (morphology._WING_ROOT_LE_FRACTION).
_FLYING_WING_ROOT_LE_FRACTION: float = 0.15
#: Uçan kanat/BWB/lifting_body düzenlerinde kök LE'nin gövde (pod) boyunca konumu: pod
#: burnu kanadın hemen önünde başlar; ekipman/pod kütle merkezi kanat CG'sine yakın kalır.
_TAILLESS_STYLE_LAYOUTS: frozenset[str] = frozenset({"flying_wing", "bwb", "lifting_body"})
_DEFAULT_CG_FRACTION: float = 0.31
#: geometry.cg_fraction yoksa tasarım CG'si (morphology varsayılanı; yalnız kuyruk kolu ankrajı).
_FUSELAGE_CG_FRACTION_LEGACY: float = 0.45
#: Eski/zarflı gövdede ekipman-kütle merkezi (burundan gövde kesri).
_WING_STRUCT_CG_FRACTION: float = 0.40
#: Kanat yapısal kütle merkezinin MAC üzerindeki kesri (0.40c; şerit CG'si).

_WING_AREAL_BASE_KG_M2: float = 62.0
#: wing_kg_m2 tabanı: AR=4, t/c=0.12 sınıfı için 62 kg/m² (F-16 sınıfı kanat ~60–80).
_WING_AR_EXPONENT: float = 0.35
#: Kanat alan yoğunluğunun açıklık oranına (AR) bağımlılığı (eğilme yükü ~AR^0.5 sınıfı).
_WING_THICKNESS_EXPONENT: float = 0.5
#: Kanat alan yoğunluğunun kalınlık oranına bağımlılığı ((0.12/t)^0.5).
_WING_KG_M2_MIN: float = 30.0
_WING_KG_M2_MAX: float = 160.0
#: Formül çıktısının makul bant kırpması (aşırı AR/kalınlıkta sayısal koruma).
_TAIL_AREAL_FACTOR: float = 0.55
#: Kuyruk yüzeyi kg/m² katsayısı (kanat alan yoğunluğunun 0.55'i).
_CANARD_AREAL_FACTOR: float = 0.60
#: Canard yüzeyi kg/m² katsayısı (kanat alan yoğunluğunun 0.60'ı).
_FUSELAGE_AREAL_KG_M2: float = 22.0
#: Gövde kabuk/çerçeve kütlesi ıslak alan başına 22 kg/m² (F-16 sınıfı ~55 m² → ~1.2 t).
_FUSELAGE_WETTED_FACTOR: float = 0.785
#: Prolate elipsoid ıslak alan / (π·d_eq·L) oranı ≈ π/4 (ince gövde sınırı).
_LEGACY_FUSE_MAX_WIDTH_M: float = 1.44
_LEGACY_FUSE_MAX_HEIGHT_M: float = 1.60
#: Eski F-16 sınıfı gövde zarfı: morphology._FUSE_HW max 0.72 → 1.44 m; _FUSE_HH 0.80 → 1.60 m.
_TAILLESS_FUSE_LENGTH_SPAN: float = 0.60
_TAILLESS_FUSE_WIDTH_SPAN: float = 0.14
_TAILLESS_FUSE_HEIGHT_SPAN: float = 0.10
#: fuselage bloğu olmayan uçan kanat/BWB/lifting_body pod zarfı (açıklık oranıyla).
_LEGACY_HSTAB_SWEEP_DEG: float = 30.0
#: morphology._HSTAB_SWEEP_DEG ile aynı (eski kuyruk konumu türetimi).
_LEGACY_TAIL_THICKNESS: float = 0.09
#: Eski kuyruk profili kalınlık oranı (morphology naca 0009 eşdeğeri).
_TAIL_TAPER_DEFAULT: float = 0.5
_TAIL_THICKNESS_DEFAULT: float = 0.09
#: tails bloğu alanları verip taper/thickness vermezse varsayılanlar.
_TAIL_DEFAULT_ARM_FRACTION: float = 0.30
#: tails.arm_m yoksa kuyruk kolu (CG'den) = 0.30·L.
_CANARD_LE_FRACTION: float = 0.14
#: Canard LE konumu burundan gövde kesri (0.14·L; kök LE 0.34·L'nin önünde).
_CANARD_AREAL_AR: float = 3.0
_HTAIL_AREAL_AR: float = 4.0
_VTAIL_AREAL_AR: float = 2.5
#: tails.span_m yoksa alandan açıklık/yükseklik tahmini için varsayılan AR'ler.

_ENGINE_THRUST_PER_KG: dict[str, float] = {
    "turbofan": 75.0,
    "turbojet": 55.0,
    "piston": 20.0,
}
#: Motor sınıfı başına özgül itki (N/kg). Turbofan: F100-PW-229 129 kN / 1660 kg ≈ 78 N/kg,
#: F110-GE-129 ≈ 75 N/kg → 75 N/kg; turbojet eski nesil ≈ 55 N/kg; piston (180 hp ~130 kg,
#: statik itki ~2.6 kN) ≈ 20 N/kg.
_ENGINE_X_MAC_FRACTION: float = 0.40
#: propulsion.units konumu yoksa motor CG'si MAC'in %40 gerisi (kanat yapısal CG'siyle aynı x).
_ENGINE_TWIN_Y_FRACTION: float = 0.06
#: Çift motor y yarı-konumu = 0.06·b (xml_export._patch_propulsion_count ile aynı 0.12·b aralık).
_ENGINE_MULTI_SPAN_FRACTION: float = 0.30
#: İkiden çok motorda y kapsamı ±0.30·b (eşit aralıklı).

_WING_STRIP_SUBDIV: int = 4
#: Kanat ataleti şerit entegrasyonunda istasyon aralığı başına alt-şerit sayısı.
_MIN_SYSTEMS_FRACTION: float = 0.06
_MIN_SYSTEMS_KG: float = 40.0
#: Sabit sistemler artığı asgari payı (ana bileşenlerin %6'sı ya da 40 kg, hangisi büyükse).

_OPTIONAL_BLOCKS: tuple[str, ...] = (
    "planform",
    "tails",
    "propulsion",
    "fuselage",
    "topology",
    "morphing",
    "mass_balance",
)

# =============================================================================
# 2) AeroSandbox MassProperties API (tembel import + süreç-içi önbellek)
# =============================================================================


class _AsbMassApi(NamedTuple):
    """AeroSandbox 4.2.10 kütle API'si (yalnız gerçekten çağrılanlar)."""

    MassProperties: Any
    prism: Any
    ellipsoid: Any


_ASB_API: _AsbMassApi | None = None
_ASB_API_SOURCE: str = (
    "aerosandbox 4.2.10: MassProperties (weights.mass_properties), "
    "mass_properties_of_rectangular_prism + mass_properties_of_ellipsoid "
    "(weights.mass_properties_of_shapes)"
)


def _asb_mass_api() -> _AsbMassApi:
    """AeroSandbox kütle API'sini tembel yükler (ilk çağrıda ~0.9 s import).

    AeroSandbox 4.2.10'da ``mass_properties_wing`` / ``mass_properties_fuselage``
    / ``mass_properties_propulsor`` **yoktur** (venv'de doğrulandı: yalnız
    ``MassProperties``, ``mass_properties_from_radius_of_gyration``,
    ``mass_properties_of_cube``, ``mass_properties_of_ellipsoid``,
    ``mass_properties_of_rectangular_prism``, ``mass_properties_of_sphere``).
    Bu nedenle bileşen şekilleri bu üç gerçek API ile kurulur; toplama ve
    paralel eksen ``MassProperties.__add__`` / ``get_inertia_tensor_about_point``
    ile yapılır. Testler bu fonksiyonu sayaçlı sarmalayıcıyla monkeypatch eder.
    """
    global _ASB_API
    if _ASB_API is None:
        try:
            from aerosandbox.weights.mass_properties import MassProperties
            from aerosandbox.weights.mass_properties_of_shapes import (
                mass_properties_of_ellipsoid,
                mass_properties_of_rectangular_prism,
            )
        except ImportError as exc:  # pragma: no cover — sim extra'sı venv'de kurulu
            raise ImportError(
                "W11 kütle bütçesi için aerosandbox gerekli: pip install '.[sim]'"
            ) from exc
        _ASB_API = _AsbMassApi(
            MassProperties=MassProperties,
            prism=mass_properties_of_rectangular_prism,
            ellipsoid=mass_properties_of_ellipsoid,
        )
    return _ASB_API


# =============================================================================
# 3) Girdi doğrulama yardımcıları (Türkçe ValueError)
# =============================================================================


def _is_number(value: Any) -> bool:
    """``bool`` hariç gerçek sayı mı (int/float)?"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(
    value: Any,
    name: str,
    *,
    positive: bool = False,
    nonnegative: bool = False,
    lo: float | None = None,
    hi: float | None = None,
) -> float:
    """Sayısal alanı doğrular ve ``float``'a çevirir; bozuk girdide Türkçe ``ValueError``."""
    if not _is_number(value):
        raise ValueError(f"{name} sayısal olmalı: {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} sonlu olmalı: {value!r}")
    if positive and number <= 0.0:
        raise ValueError(f"{name} pozitif olmalı: {value!r}")
    if nonnegative and number < 0.0:
        raise ValueError(f"{name} negatif olamaz: {value!r}")
    if lo is not None and number < lo:
        raise ValueError(f"{name} en az {lo} olmalı: {value!r}")
    if hi is not None and number > hi:
        raise ValueError(f"{name} en çok {hi} olmalı: {value!r}")
    return number


def _as_dict(value: Any, name: str) -> dict[str, Any]:
    """Sözlük ya da dataclass örneğini düz sözlüğe çevirir (girdiyi mutasyona uğratmaz)."""
    if isinstance(value, dict):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
    raise ValueError(f"{name} sözlük olmalı; gelen: {type(value).__name__}")


def _root_mapping(definition: Any) -> dict[str, Any]:
    """``AircraftDefinition`` / sözlük / nitelik taşıyıcıyı kök sözlüğe indirger.

    Girdi sözlüğü **kopyalanmaz ve değiştirilmez**; yalnız okunur. ``to_dict()``
    varsa o kullanılır; eksik v1.2 blokları nitelikten/``extra``'dan tamamlanır.
    """
    if isinstance(definition, dict):
        root = definition
        if "aircraft_id" not in root and "geometry" not in root:
            raise ValueError("definition aircraft_def sözlüğü olmalı (geometry/mass/engine eksik)")
        return root
    if hasattr(definition, "to_dict") and callable(definition.to_dict):
        raw = definition.to_dict()
        if not isinstance(raw, dict):
            raise ValueError(f"definition.to_dict() sözlük döndürmeli: {type(raw).__name__}")
        root = dict(raw)
        for key in _OPTIONAL_BLOCKS:
            if key not in root:
                value = getattr(definition, key, None)
                if value is not None:
                    root[key] = value
        extra = getattr(definition, "extra", None)
        if isinstance(extra, dict):
            for key, value in extra.items():
                root.setdefault(key, value)
        return root
    if hasattr(definition, "geometry") and hasattr(definition, "mass") and hasattr(
        definition, "engine"
    ):
        root = {
            "geometry": definition.geometry,
            "mass": definition.mass,
            "engine": definition.engine,
        }
        for key in _OPTIONAL_BLOCKS:
            value = getattr(definition, key, None)
            if value is not None:
                root[key] = value
        return root
    raise ValueError(
        "definition AircraftDefinition ya da aircraft_def sözlüğü olmalı; "
        f"gelen: {type(definition).__name__}"
    )


def _clean(value: float) -> float:
    """``-0.0`` ve 1e-12 altı gürültüyü 0.0'a normalize eder (deterministik çıktı)."""
    number = float(value)
    if abs(number) < 1e-12:
        return 0.0
    return number


# =============================================================================
# 4) Geometri çözümleme: kanat, gövde, kuyruk/canard
# =============================================================================

_NACA_TAIL_RE = re.compile(r"(\d{4})\s*$")


def _resolve_genes(root: dict[str, Any]) -> morphology.MorphGenes:
    """``morph_genes`` bloğunu ``MorphGenes``'e çözer (yoksa varsayılan genler)."""
    raw = root.get("morph_genes")
    if raw is None:
        return morphology.MorphGenes()
    if not isinstance(raw, dict):
        raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
            f"morph_genes sözlük ya da None olmalı; gelen: {type(raw).__name__}"
        )
    unknown = sorted(str(key) for key in raw if key not in morphology.MORPH_GENE_KEYS)
    if unknown:
        raise ValueError(
            f"morph_genes bilinmeyen anahtar içeriyor: {unknown}; geçerli: "
            f"{morphology.MORPH_GENE_KEYS}"
        )
    values: dict[str, float] = {}
    for key, value in raw.items():
        values[key] = _number(value, f"morph_genes.{key}")
    try:
        return morphology.MorphGenes(**values)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"morph_genes geçersiz: {exc}") from exc


def _kulfan_thickness_ratio(airfoil: dict[str, Any], label: str) -> float | None:
    """Kulfan CST (8+8 Bernstein katsayısı) profilinden maksimum ``t/c`` tahmini.

    Kulfan sınıf fonksiyonu ``C(x) = sqrt(x)(1−x)``; ``z = C(x)·Σ A_i·B_i^7(x)``.
    Maksimum kalınlık 20 örnek noktada değerlendirilir; arka kenar kalınlığı
    ``te·x`` olarak eklenir. Sonuç 0.02'nin altındaysa ``None`` (varsayılana düş).
    """
    upper = airfoil.get("upper")
    lower = airfoil.get("lower")
    if not isinstance(upper, list) or not isinstance(lower, list):
        raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
            f"{label}: kulfan airfoil upper/lower 8'er sayılık liste olmalı"
        )
    if len(upper) != 8 or len(lower) != 8:
        raise ValueError(f"{label}: kulfan airfoil upper/lower 8'er sayı olmalı")
    upper_values = [_number(v, f"{label}.upper[{i}]") for i, v in enumerate(upper)]
    lower_values = [_number(v, f"{label}.lower[{i}]") for i, v in enumerate(lower)]
    te_raw = airfoil.get("trailing_edge_thickness", 0.0)
    te = 0.0 if te_raw is None else _number(
        te_raw, f"{label}.trailing_edge_thickness", nonnegative=True
    )
    degree = 7
    best = 0.0
    for step in range(1, 20):
        x = step / 20.0
        class_fn = math.sqrt(x) * (1.0 - x)
        shape_u = 0.0
        shape_l = 0.0
        for i in range(8):
            bernstein = math.comb(degree, i) * (x**i) * ((1.0 - x) ** (degree - i))
            shape_u += upper_values[i] * bernstein
            shape_l += lower_values[i] * bernstein
        local = class_fn * (shape_u - shape_l) + te * x
        best = max(best, local)
    if best < 0.02:
        return None
    return min(max(best, 0.05), 0.20)


def _airfoil_thickness_ratio(airfoil: Any, label: str = "airfoil") -> float | None:
    """Profil tanımından kalınlık oranı ``t/c`` tahmini (yoksa ``None``).

    Desteklenenler: ``naca4`` nesnesi (``t``), ``kulfan`` nesnesi (CST Bernstein
    değerlendirmesi), ad dizgesi (``naca0012`` / ``NACA 2412`` / ``kulfan_2412``
    gibi son 4 haneli NACA adı → son iki hane kalınlık yüzdesi).
    """
    if airfoil is None:
        return None
    if isinstance(airfoil, dict):
        kind = airfoil.get("kind")
        if kind == "naca4":
            if "t" not in airfoil:
                raise ValueError(f"{label}: naca4 airfoil.t eksik")
            return _number(airfoil["t"], f"{label}.t", positive=True)
        if kind == "kulfan":
            return _kulfan_thickness_ratio(airfoil, label)
        raise ValueError(f"{label}: bilinmeyen airfoil.kind: {kind!r} (naca4|kulfan bekleniyor)")
    if isinstance(airfoil, str):
        match = _NACA_TAIL_RE.search(airfoil.strip())
        if match is None:
            return None
        percent = int(match.group(1)[-2:])
        if 3 <= percent <= 25:
            return percent / 100.0
        return None
    raise ValueError(f"{label} dizge ya da nesne olmalı; gelen: {type(airfoil).__name__}")


def _wing_from_stations(
    raw_stations: Any,
    span_m: float,
    geometry_area_m2: float,
    dihedral_deg: float,
    genes: morphology.MorphGenes,
) -> dict[str, Any]:
    """``planform.stations`` → alan, MAC, MAC LE/konumu ve eşdeğer kalınlık.

    İntegraller yarım kanatta (y: 0 → b/2) analitik trapez entegrasyonudur:
    ``∫c dy``, ``∫c² dy``, ``∫y·c dy``. ``x_le_m`` ileri-pozitif kök LE'ye
    göredir (süpürme geriye → negatif). İstasyonlar ``y_frac``'a göre sıralanır.
    """
    if not isinstance(raw_stations, list) or len(raw_stations) < 2:
        raise ValueError("planform.stations en az 2 istasyonluk liste olmalı")
    parsed: list[tuple[float, float, float, float, dict[str, Any]]] = []
    for index, station in enumerate(raw_stations):
        label = f"planform.stations[{index}]"
        if not isinstance(station, dict):
            raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
                f"{label} sözlük olmalı; gelen: {type(station).__name__}"
            )
        y_frac = _number(station.get("y_frac"), f"{label}.y_frac", lo=0.0, hi=1.0)
        chord = _number(station.get("chord_m"), f"{label}.chord_m", positive=True)
        le_x = _number(station.get("le_x_m", 0.0), f"{label}.le_x_m")
        y_m = y_frac * span_m / 2.0
        z_raw = station.get("z_m")
        if z_raw is None:
            z_m = math.tan(math.radians(dihedral_deg)) * y_m
        else:
            z_m = _number(z_raw, f"{label}.z_m")
        parsed.append((y_m, chord, le_x, z_m, station))
    parsed.sort(key=lambda item: item[0])
    warnings: list[str] = []
    half_span = span_m / 2.0
    if parsed[0][0] > 1e-6 or parsed[-1][0] < half_span - 1e-6:
        warnings.append(
            "planform.stations y_frac 0–1 aralığını kapsamıyor; alan yalnız verilen "
            "istasyon aralığından hesaplandı"
        )
    int_c = 0.0
    int_c2 = 0.0
    int_yc = 0.0
    for first, second in pairwise(parsed):
        y0, c0 = first[0], first[1]
        y1, c1 = second[0], second[1]
        dy = y1 - y0
        if dy <= 0.0:
            continue
        int_c += 0.5 * (c0 + c1) * dy
        int_c2 += (c0 * c0 + c0 * c1 + c1 * c1) / 3.0 * dy
        int_yc += dy * (c0 * (y0 + 0.5 * dy) + (c1 - c0) * (0.5 * y0 + dy / 3.0))
    if int_c <= 0.0 or int_c2 <= 0.0:
        raise ValueError("planform.stations sıfır alan veriyor (y_frac değerleri aynı mı?)")
    area_m2 = 2.0 * int_c
    mac_m = int_c2 / int_c
    y_mac = int_yc / int_c
    y_mac = min(max(y_mac, parsed[0][0]), parsed[-1][0])
    x_le_mac = parsed[-1][2]
    z_mac = parsed[-1][3]
    if parsed[0][0] <= y_mac <= parsed[-1][0]:
        for first, second in pairwise(parsed):
            if first[0] <= y_mac <= second[0] and second[0] > first[0]:
                frac = (y_mac - first[0]) / (second[0] - first[0])
                x_le_mac = first[2] + frac * (second[2] - first[2])
                z_mac = first[3] + frac * (second[3] - first[3])
                break
    thickness_samples: list[tuple[float, float]] = []
    for y_m, chord, _le_x, _z_m, station in parsed:
        ratio = _airfoil_thickness_ratio(station.get("airfoil"), "planform.stations[].airfoil")
        if ratio is not None:
            thickness_samples.append((ratio, chord))
    if thickness_samples:
        t_ratio = sum(t * c for t, c in thickness_samples) / sum(c for _t, c in thickness_samples)
    else:
        t_ratio = genes.thickness
    if abs(area_m2 - geometry_area_m2) > 0.02 * geometry_area_m2:
        area_diff_pct = 100.0 * abs(area_m2 - geometry_area_m2) / geometry_area_m2
        warnings.append(
            f"planform.stations alanı {area_m2:.3f} m², geometry.wing_area_m2 "
            f"{geometry_area_m2:.3f} m²'den %{area_diff_pct:.1f} farklı; "
            "istasyon alanı kullanıldı"
        )
    stations = [(row[0], row[1], row[2], row[3]) for row in parsed]
    return {
        "area_m2": area_m2,
        "mac_m": mac_m,
        "y_mac_m": y_mac,
        "x_le_mac_m": x_le_mac,
        "z_mac_m": z_mac,
        "thickness_ratio": t_ratio,
        "stations": stations,
        "warnings": warnings,
    }


def _resolve_wing(
    root: dict[str, Any],
    geo: dict[str, Any],
    genes: morphology.MorphGenes,
    wing_kg_m2_override: float | None,
) -> dict[str, Any]:
    """Kanat geometrisi + alan yoğunluğu (istasyon ya da eski geometri)."""
    planform_raw = root.get("planform")
    if planform_raw is not None and not isinstance(planform_raw, dict):
        raise ValueError(f"planform sözlük ya da None olmalı; gelen: {type(planform_raw).__name__}")
    planform = planform_raw or {}
    geometry_input = {
        "wingspan_m": geo["wingspan_m"],
        "wing_area_m2": geo["wing_area_m2"],
        "sweep_deg": geo["sweep_deg"],
        "tail_volume_ratio": geo["tail_volume_ratio"],
        "gear_height_m": geo["gear_height_m"],
        "cg_fraction": (
            geo["cg_fraction"] if geo["cg_fraction"] is not None else _DEFAULT_CG_FRACTION
        ),
        "control_surface_scale": geo["control_surface_scale"],
    }
    legacy_layout = morphology.layout_from_geometry(geometry_input, genes)
    span = geo["wingspan_m"]
    warnings: list[str] = []
    stations_raw = planform.get("stations")
    if stations_raw is not None:
        dihedral_raw = planform.get("dihedral_deg", 0.0)
        dihedral_deg = 0.0 if dihedral_raw is None else _number(
            dihedral_raw, "planform.dihedral_deg"
        )
        result = _wing_from_stations(
            stations_raw, span, geo["wing_area_m2"], dihedral_deg, genes
        )
        warnings.extend(result["warnings"])
        area_m2 = result["area_m2"]
        mac_m = result["mac_m"]
        x_le_mac = result["x_le_mac_m"]
        z_mac = result["z_mac_m"]
        thickness_ratio = result["thickness_ratio"]
        stations = result["stations"]
        source = f"planform.stations ({len(stations)} istasyon)"
    else:
        area_m2 = geo["wing_area_m2"]
        mac_m = legacy_layout.mac_m
        tan_sweep = math.tan(math.radians(geo["sweep_deg"]))
        x_le_mac = -tan_sweep * legacy_layout.y_mac_m
        z_mac = 0.0
        thickness_ratio = genes.thickness
        stations = [
            (0.0, legacy_layout.root_chord_m, 0.0, 0.0),
            (span / 2.0, legacy_layout.tip_chord_m, -tan_sweep * span / 2.0, 0.0),
        ]
        source = "legacy (geometry + morph_genes)"
    if mac_m <= 0.0 or area_m2 <= 0.0:
        raise ValueError(f"kanat geometrisi geçersiz: alan={area_m2}, MAC={mac_m}")
    thickness_ratio = min(max(float(thickness_ratio), 0.05), 0.20)
    aspect_ratio = span * span / area_m2
    if wing_kg_m2_override is not None:
        wing_kg_m2 = float(wing_kg_m2_override)
        kg_formula = "mass_balance.wing_kg_m2 girdisi"
    else:
        raw_kg_m2 = (
            _WING_AREAL_BASE_KG_M2
            * (aspect_ratio / 4.0) ** _WING_AR_EXPONENT
            * (0.12 / thickness_ratio) ** _WING_THICKNESS_EXPONENT
        )
        wing_kg_m2 = min(max(raw_kg_m2, _WING_KG_M2_MIN), _WING_KG_M2_MAX)
        kg_formula = (
            f"{_WING_AREAL_BASE_KG_M2:g}·(AR/4)^{_WING_AR_EXPONENT:g}·"
            f"(0.12/t)^{_WING_THICKNESS_EXPONENT:g}"
        )
    return {
        "area_m2": area_m2,
        "span_m": span,
        "aspect_ratio": aspect_ratio,
        "mac_m": mac_m,
        "x_le_mac_m": x_le_mac,
        "z_mac_m": z_mac,
        "thickness_ratio": thickness_ratio,
        "stations": stations,
        "source": source,
        "kg_m2": wing_kg_m2,
        "kg_formula": kg_formula,
        "legacy_layout": legacy_layout,
        "warnings": warnings,
    }


def _ellipse_perimeter(width_m: float, height_m: float) -> float:
    """Elips çevresi (Ramanujan yaklaşımı; %0.04'ten iyi)."""
    a = width_m / 2.0
    b = height_m / 2.0
    return math.pi * (3.0 * (a + b) - math.sqrt((3.0 * a + b) * (a + 3.0 * b)))


def _resolve_fuselage(
    root: dict[str, Any],
    geo: dict[str, Any],
    root_le_fraction: float,
    tailless_style: bool,
) -> dict[str, Any]:
    """Gövde ıslak alanı, kütle merkezi ve eşdeğer elipsoid yarıçapları.

    ``tailless_style`` (uçan kanat/BWB/lifting_body) iken blok yoksa eski F-16
    gövdesi yerine kanattan türetilen kompakt pod zarfı kullanılır.
    """
    raw = root.get("fuselage")
    warnings: list[str] = []
    if raw is not None and not isinstance(raw, dict):
        raise ValueError(f"fuselage sözlük ya da None olmalı; gelen: {type(raw).__name__}")
    block = raw or {}
    legacy_length = morphology.FUSELAGE_LENGTH_M
    sections = block.get("sections")
    if sections is not None:
        if not isinstance(sections, list) or not (2 <= len(sections) <= 16):
            raise ValueError("fuselage.sections 2–16 kesitlik liste olmalı")
        length_raw = block.get("length_m")
        if length_raw is None:
            length = legacy_length
            warnings.append(
                "fuselage.length_m yok; morphology.FUSELAGE_LENGTH_M="
                f"{legacy_length:g} m varsayıldı"
            )
        else:
            length = _number(length_raw, "fuselage.length_m", positive=True)
        parsed: list[tuple[float, float, float, float]] = []
        for index, section in enumerate(sections):
            label = f"fuselage.sections[{index}]"
            if not isinstance(section, dict):
                raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
                    f"{label} sözlük olmalı; gelen: {type(section).__name__}"
                )
            x_frac = _number(section.get("x_frac"), f"{label}.x_frac", lo=0.0, hi=1.0)
            width = _number(section.get("width_m"), f"{label}.width_m", positive=True)
            height = _number(section.get("height_m"), f"{label}.height_m", positive=True)
            z_offset_raw = section.get("z_offset_m", 0.0)
            z_offset = 0.0 if z_offset_raw is None else _number(
                z_offset_raw, f"{label}.z_offset_m"
            )
            parsed.append((x_frac, width, height, z_offset))
        parsed.sort(key=lambda item: item[0])
        int_p = 0.0
        int_fp = 0.0
        int_zp = 0.0
        prev_f, prev_w, prev_h, prev_z = parsed[0]
        prev_p = _ellipse_perimeter(prev_w, prev_h)
        for x_frac, width, height, z_offset in parsed[1:]:
            perim = _ellipse_perimeter(width, height)
            delta = x_frac - prev_f
            if delta > 0.0:
                int_p += 0.5 * (prev_p + perim) * delta
                int_fp += 0.5 * (prev_f * prev_p + x_frac * perim) * delta
                int_zp += 0.5 * (prev_z * prev_p + z_offset * perim) * delta
            prev_f, prev_p, prev_z = x_frac, perim, z_offset
        if int_p <= 0.0:
            raise ValueError("fuselage.sections sıfır ıslak alan veriyor (x_frac değerleri aynı)")
        wetted_m2 = int_p * length
        f_cg = int_fp / int_p
        z_cg = int_zp / int_p
        x_cg = (root_le_fraction - f_cg) * length
        max_width = max(row[1] for row in parsed)
        max_height = max(row[2] for row in parsed)
        if block.get("max_width_m") is not None:
            max_width = max(
                max_width, _number(block["max_width_m"], "fuselage.max_width_m", positive=True)
            )
        if block.get("max_height_m") is not None:
            max_height = max(
                max_height, _number(block["max_height_m"], "fuselage.max_height_m", positive=True)
            )
        return {
            "wetted_m2": wetted_m2,
            "x_m": x_cg,
            "z_m": z_cg,
            "length_m": length,
            "max_width_m": max_width,
            "max_height_m": max_height,
            "source": f"fuselage.sections ({len(parsed)} kesit, L={length:.2f} m)",
            "warnings": warnings,
        }
    # Kesit yok: zarf alanları (varsa) ya da eski/tailless varsayılan zarf.
    envelope = bool(block)
    span = geo["wingspan_m"]
    if tailless_style:
        default_length = _TAILLESS_FUSE_LENGTH_SPAN * span
        default_width = _TAILLESS_FUSE_WIDTH_SPAN * span
        default_height = _TAILLESS_FUSE_HEIGHT_SPAN * span
        default_label = "uçan kanat pod zarfı (0.60·b × 0.14·b × 0.10·b)"
    else:
        default_length = legacy_length
        default_width = _LEGACY_FUSE_MAX_WIDTH_M
        default_height = _LEGACY_FUSE_MAX_HEIGHT_M
        default_label = "F-16 sınıfı zarf"
    length_raw = block.get("length_m")
    if length_raw is not None:
        length = _number(length_raw, "fuselage.length_m", positive=True)
    else:
        length = default_length
    if block.get("max_width_m") is not None:
        max_width = _number(block["max_width_m"], "fuselage.max_width_m", positive=True)
    else:
        max_width = default_width
        if envelope:
            warnings.append(
                f"fuselage.max_width_m yok; {default_label} genişliği {default_width:.2f} m "
                "varsayıldı"
            )
    if block.get("max_height_m") is not None:
        max_height = _number(block["max_height_m"], "fuselage.max_height_m", positive=True)
    else:
        max_height = default_height
        if envelope:
            warnings.append(
                f"fuselage.max_height_m yok; {default_label} yüksekliği {default_height:.2f} m "
                "varsayıldı"
            )
    diameter_eq = 0.5 * (max_width + max_height)
    wetted_m2 = _FUSELAGE_WETTED_FACTOR * math.pi * diameter_eq * length
    x_cg = (root_le_fraction - _FUSELAGE_CG_FRACTION_LEGACY) * length
    if envelope:
        source = (
            f"fuselage zarfı ({length:.2f} m × {max_width:.2f} m × {max_height:.2f} m; "
            "0.785·π·d_eq·L)"
        )
    elif tailless_style:
        source = (
            f"legacy uçan kanat pod zarfı ({length:.2f} m × {max_width:.2f} m × "
            f"{max_height:.2f} m; 0.785·π·d_eq·L)"
        )
    else:
        source = f"legacy F-16 zarfı (L={length:g} m; 0.785·π·d_eq·L)"
    return {
        "wetted_m2": wetted_m2,
        "x_m": x_cg,
        "z_m": 0.0,
        "length_m": length,
        "max_width_m": max_width,
        "max_height_m": max_height,
        "source": source,
        "warnings": warnings,
    }


def _optional_nonneg(raw: Any, name: str) -> float:
    """İsteğe bağlı negatif olmayan sayısal alan (yoksa 0.0)."""
    if raw is None:
        return 0.0
    return _number(raw, name, nonnegative=True)


def _tail_entry(
    name: str,
    area_m2: float,
    span_m: float,
    taper: float,
    thickness_ratio: float,
    x_m: float,
    y_m: float,
    z_m: float,
    kg_m2: float,
) -> dict[str, Any]:
    """Tek kuyruk/canard yüzeyi bileşen kaydı (kütle + prism ataleti için geometri)."""
    return {
        "kind": "surface",
        "name": name,
        "mass_kg": area_m2 * kg_m2,
        "x_m": x_m,
        "y_m": y_m,
        "z_m": z_m,
        "area_m2": area_m2,
        "span_m": span_m,
        "taper": taper,
        "thickness_ratio": thickness_ratio,
    }


def _resolve_tails(
    root: dict[str, Any],
    geo: dict[str, Any],
    layout_name: str | None,
    wing: dict[str, Any],
    design_cg_x: float,
    fuselage_length_m: float,
    root_le_fraction: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Kuyruk/canard yüzeylerini (kütle + konum) çözer."""
    warnings: list[str] = []
    raw_tails = root.get("tails")
    if raw_tails is not None and not isinstance(raw_tails, dict):
        raise ValueError(f"tails sözlük ya da None olmalı; gelen: {type(raw_tails).__name__}")
    no_tail_layouts = {"flying_wing", "tailless", "bwb", "lifting_body"}
    tailless_layout = layout_name in {"flying_wing", "tailless"}
    use_block = raw_tails is not None
    if use_block:
        kind = raw_tails.get("kind")
        if kind is not None and not isinstance(kind, str):
            raise ValueError(f"tails.kind dizge olmalı; gelen: {type(kind).__name__}")
        area_keys = ("hstab_area_m2", "vstab_area_m2", "canard_area_m2")
        has_area_key = any(raw_tails.get(key) is not None for key in area_keys)
        if (
            not has_area_key
            and kind != "tailless"
            and layout_name not in no_tail_layouts
            and geo["tail_volume_ratio"] > 0.0
        ):
            use_block = False
    if use_block:
        kind_name = raw_tails.get("kind") or layout_name or "conventional"
        h_area = _optional_nonneg(raw_tails.get("hstab_area_m2"), "tails.hstab_area_m2")
        v_area = _optional_nonneg(raw_tails.get("vstab_area_m2"), "tails.vstab_area_m2")
        c_area = _optional_nonneg(raw_tails.get("canard_area_m2"), "tails.canard_area_m2")
        if kind_name == "tailless" or tailless_layout:
            if h_area > 0.0 or v_area > 0.0 or c_area > 0.0:
                warnings.append(
                    "topology.layout/tails.kind tailless (uçan kanat): kuyruk/canard alanları "
                    "yok sayıldı"
                )
            h_area = v_area = c_area = 0.0
        span_raw = raw_tails.get("span_m")
        tail_span = 0.0 if span_raw is None else _number(
            span_raw, "tails.span_m", nonnegative=True
        )
        taper_raw = raw_tails.get("taper")
        taper = _TAIL_TAPER_DEFAULT if taper_raw is None else _number(
            taper_raw, "tails.taper", positive=True, hi=1.0
        )
        thickness_raw = raw_tails.get("thickness_ratio")
        thickness_ratio = _TAIL_THICKNESS_DEFAULT if thickness_raw is None else _number(
            thickness_raw, "tails.thickness_ratio", positive=True
        )
        arm_raw = raw_tails.get("arm_m")
        arm = None if arm_raw is None else _number(arm_raw, "tails.arm_m", nonnegative=True)
        arm_aft = (
            arm
            if arm is not None and arm > 0.0
            else _TAIL_DEFAULT_ARM_FRACTION * fuselage_length_m
        )
        entries: list[dict[str, Any]] = []
        if h_area > 0.0:
            span_h = tail_span if tail_span > 0.0 else math.sqrt(_HTAIL_AREAL_AR * h_area)
            entries.append(
                _tail_entry(
                    "htail",
                    h_area,
                    span_h,
                    taper,
                    thickness_ratio,
                    design_cg_x - arm_aft,
                    0.0,
                    0.0,
                    _TAIL_AREAL_FACTOR * wing["kg_m2"],
                )
            )
        if v_area > 0.0:
            if kind_name == "v_tail" and tail_span > 0.0:
                span_v = tail_span
            else:
                span_v = math.sqrt(_VTAIL_AREAL_AR * v_area)
            entries.append(
                _tail_entry(
                    "vtail",
                    v_area,
                    span_v,
                    taper,
                    thickness_ratio,
                    design_cg_x - arm_aft,
                    0.0,
                    0.40 * span_v,
                    _TAIL_AREAL_FACTOR * wing["kg_m2"],
                )
            )
        if c_area > 0.0:
            if kind_name == "canard" and tail_span > 0.0:
                span_c = tail_span
            else:
                span_c = math.sqrt(_CANARD_AREAL_AR * c_area)
            x_canard = fuselage_length_m * (root_le_fraction - _CANARD_LE_FRACTION)
            entries.append(
                _tail_entry(
                    "canard",
                    c_area,
                    span_c,
                    taper,
                    thickness_ratio,
                    x_canard,
                    0.0,
                    0.0,
                    _CANARD_AREAL_FACTOR * wing["kg_m2"],
                )
            )
        return entries, warnings
    # Blok yok (ya da yalnız arm/kind var): eski kuyruk türetimi.
    if layout_name in no_tail_layouts or geo["tail_volume_ratio"] <= 0.0:
        return [], warnings
    legacy = wing["legacy_layout"]
    entries = []
    h_area = float(legacy.hstab_area_m2)
    if h_area > 0.0:
        h_root = legacy.hstab_root_chord_m
        h_tip = legacy.hstab_tip_chord_m
        taper_h = h_tip / h_root if h_root > 0.0 else _TAIL_TAPER_DEFAULT
        h_mac = (2.0 / 3.0) * h_root * (1.0 + taper_h + taper_h**2) / (1.0 + taper_h)
        y_mac_h = (legacy.hstab_span_m / 6.0) * (1.0 + 2.0 * taper_h) / (1.0 + taper_h)
        x_h_le_asb = legacy.x_hstab_le_m + math.tan(
            math.radians(_LEGACY_HSTAB_SWEEP_DEG)
        ) * y_mac_h
        x_h = legacy.x_wing_le_m - (x_h_le_asb + _WING_STRUCT_CG_FRACTION * h_mac)
        entries.append(
            _tail_entry(
                "htail",
                h_area,
                legacy.hstab_span_m,
                taper_h,
                _LEGACY_TAIL_THICKNESS,
                x_h,
                0.0,
                0.0,
                _TAIL_AREAL_FACTOR * wing["kg_m2"],
            )
        )
    fin_area = 0.5 * (legacy.fin_root_chord_m + legacy.fin_tip_chord_m) * legacy.fin_height_m
    if fin_area > 0.0:
        f_root = legacy.fin_root_chord_m
        f_tip = legacy.fin_tip_chord_m
        taper_f = f_tip / f_root if f_root > 0.0 else _TAIL_TAPER_DEFAULT
        f_mac = (2.0 / 3.0) * f_root * (1.0 + taper_f + taper_f**2) / (1.0 + taper_f)
        z_local = (legacy.fin_height_m / 6.0) * (1.0 + 2.0 * taper_f) / (1.0 + taper_f)
        x_f_le_asb = legacy.x_fin_le_m + math.tan(
            math.radians(legacy.fin_sweep_deg)
        ) * z_local
        x_f = legacy.x_wing_le_m - (x_f_le_asb + _WING_STRUCT_CG_FRACTION * f_mac)
        entries.append(
            _tail_entry(
                "vtail",
                fin_area,
                legacy.fin_height_m,
                taper_f,
                _LEGACY_TAIL_THICKNESS,
                x_f,
                0.0,
                legacy.z_fin_root_m + z_local,
                _TAIL_AREAL_FACTOR * wing["kg_m2"],
            )
        )
    return entries, warnings


# =============================================================================
# 5) Motor, mass_balance ve tüm bileşenlerin çözümlenmesi
# =============================================================================


def _unique_name(name: str, used: set[str]) -> str:
    """Bileşen adını benzersiz yapar (çakışmada ``_2``, ``_3`` … ekler)."""
    candidate = name
    suffix = 2
    while candidate in used:
        candidate = f"{name}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _resolve_engine(root: dict[str, Any]) -> dict[str, Any]:
    """``engine`` bloğunu doğrular: tür, adet, itki ve sınıf katsayısı."""
    raw = root.get("engine")
    if raw is None:
        raise ValueError("aircraft_def.engine bloğu zorunlu")
    engine = _as_dict(raw, "engine")
    engine_type = engine.get("type")
    if not isinstance(engine_type, str) or engine_type not in _ENGINE_THRUST_PER_KG:
        raise ValueError(
            f"engine.type {engine_type!r} geçersiz; geçerli: {tuple(_ENGINE_THRUST_PER_KG)}"
        )
    count_raw = engine.get("count")
    if isinstance(count_raw, bool) or not isinstance(count_raw, int) or count_raw < 1:
        raise ValueError(f"engine.count en az 1 tam sayı olmalı: {count_raw!r}")
    thrust_n = _number(engine.get("max_thrust_n"), "engine.max_thrust_n", positive=True)
    return {
        "type": engine_type,
        "count": int(count_raw),
        "thrust_n": thrust_n,
        "coeff": _ENGINE_THRUST_PER_KG[engine_type],
    }


def _unit_position(position: Any, label: str) -> tuple[float | None, float | None, float | None]:
    """``propulsion.units[].position_m`` → (x, y, z); eksik eksen ``None`` (varsayılan gelir)."""
    if position is None:
        return None, None, None
    if _is_number(position):
        return _number(position, label), None, None
    if isinstance(position, (list, tuple)):
        if len(position) == 1:
            return _number(position[0], f"{label}[0]"), None, None
        if len(position) == 2:
            return _number(position[0], f"{label}[0]"), _number(position[1], f"{label}[1]"), None
        if len(position) == 3:
            return (
                _number(position[0], f"{label}[0]"),
                _number(position[1], f"{label}[1]"),
                _number(position[2], f"{label}[2]"),
            )
        raise ValueError(f"{label} 1, 2 ya da 3 sayı olmalı: {position!r}")
    raise ValueError(f"{label} sayı ya da sayı listesi olmalı: {position!r}")


def _resolve_engines(
    root: dict[str, Any],
    engine: dict[str, Any],
    wing: dict[str, Any],
    span_m: float,
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Motor nokta kütlelerini (ad, kütle, konum) üretir.

    Kütle her motor için ``max_thrust_n / sınıf_katsayısı``; konum
    ``propulsion.units[].position_m`` varsa oradan (x ileri pozitif, kök LE
    orijinli), yoksa ``x = x_LE,MAC − 0.40·MAC``, çift motorda ``y = ±0.06·b``.
    """
    count = engine["count"]
    unit_mass = engine["thrust_n"] / engine["coeff"]
    propulsion_raw = root.get("propulsion")
    if propulsion_raw is not None and not isinstance(propulsion_raw, dict):
        raise ValueError(
            f"propulsion sözlük ya da None olmalı; gelen: {type(propulsion_raw).__name__}"
        )
    positions: list[tuple[float | None, float | None, float | None, str | None, bool, int]] = []
    if isinstance(propulsion_raw, dict):
        units_raw = propulsion_raw.get("units")
        if units_raw is not None:
            if not isinstance(units_raw, list):
                raise ValueError(
                    f"propulsion.units liste olmalı; gelen: {type(units_raw).__name__}"
                )
            total_units = 0
            for index, unit in enumerate(units_raw):
                label = f"propulsion.units[{index}]"
                if not isinstance(unit, dict):
                    raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
                        f"{label} sözlük olmalı; gelen: {type(unit).__name__}"
                    )
                count_u = unit.get("count", 1)
                if isinstance(count_u, bool) or not isinstance(count_u, int) or count_u < 1:
                    raise ValueError(f"{label}.count en az 1 tam sayı olmalı: {count_u!r}")
                px, py, pz = _unit_position(unit.get("position_m"), f"{label}.position_m")
                unit_name = unit.get("name")
                if unit_name is not None and (
                    not isinstance(unit_name, str) or not unit_name.strip()
                ):
                    raise ValueError(f"{label}.name boş olmayan dizge olmalı: {unit_name!r}")
                for k in range(count_u):
                    positions.append((px, py, pz, unit_name, count_u > 1, k))
                    total_units += 1
            if total_units != count:
                warnings.append(
                    f"propulsion.units toplam adedi {total_units}, engine.count {count}; "
                    "engine.count kadar motor modellendi"
                )
    x_default = wing["x_le_mac_m"] - _ENGINE_X_MAC_FRACTION * wing["mac_m"]
    if count == 1:
        y_defaults = [0.0]
    elif count == 2:
        y_defaults = [-_ENGINE_TWIN_Y_FRACTION * span_m, _ENGINE_TWIN_Y_FRACTION * span_m]
    else:
        y_defaults = [
            _ENGINE_MULTI_SPAN_FRACTION * span_m * (2.0 * i / (count - 1) - 1.0)
            for i in range(count)
        ]
    entries: list[dict[str, Any]] = []
    used: set[str] = set()
    for index in range(count):
        y_default = y_defaults[index]
        if index < len(positions):
            px, py, pz, unit_name, multi, k = positions[index]
            x_m = px if px is not None else x_default
            y_m = py if py is not None else y_default
            z_m = pz if pz is not None else 0.0
            if unit_name:
                base_name = f"{unit_name}_{k + 1}" if multi else unit_name
            else:
                base_name = f"engine_{index + 1}"
        else:
            x_m, y_m, z_m = x_default, y_default, 0.0
            base_name = f"engine_{index + 1}"
        entries.append(
            {
                "kind": "point",
                "block_item": True,
                "name": _unique_name(base_name, used),
                "mass_kg": unit_mass,
                "x_m": x_m,
                "y_m": y_m,
                "z_m": z_m,
            }
        )
    return entries


def _resolve_mass_balance(root: dict[str, Any]) -> dict[str, Any]:
    """``mass_balance`` bloğunu doğrular (tüm alanlar isteğe bağlı)."""
    result: dict[str, Any] = {
        "cg_fraction": None,
        "wing_kg_m2": None,
        "fixed_systems_kg": None,
        "items": [],
        "given_inertia": {},
    }
    raw = root.get("mass_balance")
    if raw is None:
        return result
    if not isinstance(raw, dict):
        raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
            f"mass_balance sözlük ya da None olmalı; gelen: {type(raw).__name__}"
        )
    if raw.get("cg_fraction") is not None:
        result["cg_fraction"] = _number(
            raw["cg_fraction"], "mass_balance.cg_fraction", lo=0.0, hi=1.0
        )
    if raw.get("wing_kg_m2") is not None:
        result["wing_kg_m2"] = _number(raw["wing_kg_m2"], "mass_balance.wing_kg_m2", positive=True)
    if raw.get("fixed_systems_kg") is not None:
        result["fixed_systems_kg"] = _number(
            raw["fixed_systems_kg"], "mass_balance.fixed_systems_kg", nonnegative=True
        )
    items_raw = raw.get("items")
    if items_raw is not None:
        if not isinstance(items_raw, list):
            raise ValueError(
                f"mass_balance.items liste olmalı; gelen: {type(items_raw).__name__}"
            )
        for index, item in enumerate(items_raw):
            label = f"mass_balance.items[{index}]"
            if not isinstance(item, dict):
                raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz girdi → ValueError
                    f"{label} sözlük olmalı; gelen: {type(item).__name__}"
                )
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError(f"{label}.name boş olmayan dizge olmalı: {name!r}")
            result["items"].append(
                {
                    "name": name,
                    "mass_kg": _number(item.get("mass_kg"), f"{label}.mass_kg", nonnegative=True),
                    "x_m": _number(item.get("x_m"), f"{label}.x_m"),
                    "y_m": _number(item.get("y_m"), f"{label}.y_m"),
                    "z_m": _number(item.get("z_m"), f"{label}.z_m"),
                }
            )
    for key in ("ixx_slug_ft2", "iyy_slug_ft2", "izz_slug_ft2", "ixz_slug_ft2"):
        if raw.get(key) is not None:
            result["given_inertia"][key] = _number(
                raw[key], f"mass_balance.{key}", positive=(key != "ixz_slug_ft2")
            )
    return result


def _analyse(definition: Any, payload_kg: float) -> dict[str, Any]:
    """Tanımı çözer: bileşen kütleleri, konumları, uyarılar (AeroSandbox import etmez)."""
    payload = _number(payload_kg, "payload_kg", nonnegative=True)
    root = _root_mapping(definition)

    geometry_raw = root.get("geometry")
    if geometry_raw is None:
        raise ValueError("aircraft_def.geometry bloğu zorunlu")
    geometry = _as_dict(geometry_raw, "geometry")
    span = _number(geometry.get("wingspan_m"), "geometry.wingspan_m", positive=True)
    geometry_area = _number(geometry.get("wing_area_m2"), "geometry.wing_area_m2", positive=True)
    sweep_raw = geometry.get("sweep_deg", 0.0)
    sweep = 0.0 if sweep_raw is None else _number(sweep_raw, "geometry.sweep_deg")
    tail_v_raw = geometry.get("tail_volume_ratio", 0.0)
    tail_v = 0.0 if tail_v_raw is None else _number(
        tail_v_raw, "geometry.tail_volume_ratio", nonnegative=True
    )
    gear_raw = geometry.get("gear_height_m", 0.0)
    gear = (
        0.0
        if gear_raw is None
        else _number(gear_raw, "geometry.gear_height_m", nonnegative=True)
    )
    cg_design_raw = geometry.get("cg_fraction")
    cg_design = None if cg_design_raw is None else _number(
        cg_design_raw, "geometry.cg_fraction", lo=0.0, hi=1.0
    )
    cs_raw = geometry.get("control_surface_scale")
    cs_scale = None if cs_raw is None else _number(
        cs_raw, "geometry.control_surface_scale", positive=True
    )
    geo = {
        "wingspan_m": span,
        "wing_area_m2": geometry_area,
        "sweep_deg": sweep,
        "tail_volume_ratio": tail_v,
        "gear_height_m": gear,
        "cg_fraction": cg_design,
        "control_surface_scale": cs_scale,
    }

    mass_raw = root.get("mass")
    if mass_raw is None:
        raise ValueError("aircraft_def.mass bloğu zorunlu")
    mass_block = _as_dict(mass_raw, "mass")
    declared_empty = _number(mass_block.get("empty_kg"), "mass.empty_kg", positive=True)
    declared_mtow = _number(mass_block.get("mtow_kg"), "mass.mtow_kg", positive=True)
    if declared_empty > declared_mtow:
        raise ValueError(
            f"mass.empty_kg ({declared_empty}) mass.mtow_kg ({declared_mtow}) "
            "değerinden büyük olamaz"
        )

    engine = _resolve_engine(root)
    topology_raw = root.get("topology")
    if topology_raw is not None and not isinstance(topology_raw, dict):
        raise ValueError(
            f"topology sözlük ya da None olmalı; gelen: {type(topology_raw).__name__}"
        )
    layout_name = topology_raw.get("layout") if isinstance(topology_raw, dict) else None
    if layout_name is not None and not isinstance(layout_name, str):
        raise ValueError(f"topology.layout dizge olmalı; gelen: {type(layout_name).__name__}")
    genes = _resolve_genes(root)
    mb = _resolve_mass_balance(root)
    wing = _resolve_wing(root, geo, genes, mb["wing_kg_m2"])
    tailless_style = layout_name in _TAILLESS_STYLE_LAYOUTS
    root_le_fraction = (
        _FLYING_WING_ROOT_LE_FRACTION if tailless_style else _WING_ROOT_LE_FRACTION
    )
    fuselage = _resolve_fuselage(root, geo, root_le_fraction, tailless_style)
    cg_design_fraction = cg_design if cg_design is not None else _DEFAULT_CG_FRACTION
    design_cg_x = wing["x_le_mac_m"] - cg_design_fraction * wing["mac_m"]
    tail_entries, tail_warnings = _resolve_tails(
        root, geo, layout_name, wing, design_cg_x, fuselage["length_m"], root_le_fraction
    )
    warnings: list[str] = []
    warnings.extend(wing["warnings"])
    warnings.extend(fuselage["warnings"])
    warnings.extend(tail_warnings)

    used: set[str] = set()
    entries: list[dict[str, Any]] = []
    wing_mass = wing["kg_m2"] * wing["area_m2"]
    entries.append(
        {
            "kind": "wing",
            "block_item": False,
            "name": _unique_name("wing", used),
            "mass_kg": wing_mass,
            "x_m": wing["x_le_mac_m"] - _WING_STRUCT_CG_FRACTION * wing["mac_m"],
            "y_m": 0.0,
            "z_m": wing["z_mac_m"],
            "stations": wing["stations"],
            "thickness_ratio": wing["thickness_ratio"],
        }
    )
    fuselage_mass = _FUSELAGE_AREAL_KG_M2 * fuselage["wetted_m2"]
    entries.append(
        {
            "kind": "fuselage",
            "block_item": False,
            "name": _unique_name("fuselage", used),
            "mass_kg": fuselage_mass,
            "x_m": fuselage["x_m"],
            "y_m": 0.0,
            "z_m": fuselage["z_m"],
            "length_m": fuselage["length_m"],
            "max_width_m": fuselage["max_width_m"],
            "max_height_m": fuselage["max_height_m"],
        }
    )
    for tail in tail_entries:
        entry = dict(tail)
        entry["name"] = _unique_name(entry["name"], used)
        entry["block_item"] = False
        entries.append(entry)
    tail_total_mass = sum(entry["mass_kg"] for entry in tail_entries)
    if tail_entries:
        tail_parts = ", ".join(
            f"{entry['name']} {entry['area_m2']:.2f} m² × "
            f"{entry['mass_kg'] / entry['area_m2']:.1f} kg/m²"
            for entry in tail_entries
        )
        tail_method = (
            f"{tail_parts} = {tail_total_mass:.1f} kg; atalet "
            "mass_properties_of_rectangular_prism"
        )
    else:
        tail_method = "yok (tailless/uçan kanat ya da tail_volume_ratio=0) = 0.0 kg"
    engine_entries = _resolve_engines(root, engine, wing, span, warnings)
    for engine_entry in engine_entries:
        entry = dict(engine_entry)
        entry["name"] = _unique_name(entry["name"], used)
        entries.append(entry)
    engine_total_mass = sum(entry["mass_kg"] for entry in engine_entries)
    primary_mass = wing_mass + fuselage_mass + tail_total_mass + engine_total_mass

    x_equip = fuselage["x_m"]
    z_equip = fuselage["z_m"]
    explicit_systems = bool(mb["items"]) or mb["fixed_systems_kg"] is not None
    residual_used = False
    if explicit_systems:
        for item in mb["items"]:
            entries.append(
                {
                    "kind": "point",
                    "block_item": False,
                    "name": _unique_name(item["name"], used),
                    "mass_kg": item["mass_kg"],
                    "x_m": item["x_m"],
                    "y_m": item["y_m"],
                    "z_m": item["z_m"],
                }
            )
        if mb["fixed_systems_kg"] is not None and mb["fixed_systems_kg"] > 0.0:
            entries.append(
                {
                    "kind": "point",
                    "block_item": False,
                    "name": _unique_name("fixed_systems", used),
                    "mass_kg": mb["fixed_systems_kg"],
                    "x_m": x_equip,
                    "y_m": 0.0,
                    "z_m": z_equip,
                }
            )
        systems_total = sum(item["mass_kg"] for item in mb["items"]) + (
            mb["fixed_systems_kg"] or 0.0
        )
        parts = []
        if mb["items"]:
            parts.append(f"mass_balance.items ({len(mb['items'])} kalem)")
        if mb["fixed_systems_kg"] is not None:
            parts.append(f"mass_balance.fixed_systems_kg={mb['fixed_systems_kg']:g}")
        systems_method = " + ".join(parts) if parts else "mass_balance boş"
        base_empty_kg = primary_mass + systems_total
    else:
        residual = declared_empty - primary_mass
        floor = max(_MIN_SYSTEMS_FRACTION * primary_mass, _MIN_SYSTEMS_KG)
        if residual >= floor:
            fixed_mass = residual
            residual_used = True
            base_empty_kg = declared_empty
            systems_method = "tanımdaki mass.empty_kg − ana bileşenler (artık)"
            if fixed_mass > 0.45 * declared_empty:
                share_pct = 100.0 * fixed_mass / declared_empty
                warnings.append(
                    f"sabit sistemler artığı boş kütlenin %{share_pct:.1f}'i "
                    "(yüksek; ana bileşen katsayıları bu geometri için düşük olabilir)"
                )
        else:
            fixed_mass = floor
            base_empty_kg = primary_mass + fixed_mass
            systems_method = (
                f"asgari sabit sistem payı max({_MIN_SYSTEMS_FRACTION:g}×ana bileşenler, "
                f"{_MIN_SYSTEMS_KG:g} kg)"
            )
            warnings.append(
                f"ana bileşenler ({primary_mass:.1f} kg) tanımdaki boş kütleyi "
                f"({declared_empty:.1f} kg) aşıyor; sabit sistemlere asgari "
                f"{fixed_mass:.1f} kg eklendi"
            )
        systems_total = fixed_mass
        entries.append(
            {
                "kind": "point",
                "block_item": False,
                "name": _unique_name("fixed_systems", used),
                "mass_kg": fixed_mass,
                "x_m": x_equip,
                "y_m": 0.0,
                "z_m": z_equip,
            }
        )
    if payload > 0.0:
        entries.append(
            {
                "kind": "point",
                "block_item": True,
                "name": _unique_name("payload", used),
                "mass_kg": payload,
                "x_m": x_equip,
                "y_m": 0.0,
                "z_m": z_equip,
            }
        )
    # XML sözleşmesi (plan §2.4): dönen empty_kg = boş kütle + payload_kg; XML üreticisi
    # emptywt = empty_kg − payload_kg yazıp payload'ı ayrı pointmass olarak ekler.
    empty_kg = base_empty_kg + payload
    empty_diff = base_empty_kg - declared_empty
    if abs(empty_diff) > max(1e-6, 1e-3 * declared_empty):
        warnings.append(
            f"bütçe boş kütlesi (payload hariç) {base_empty_kg:.1f} kg, tanımdaki mass.empty_kg "
            f"{declared_empty:.1f} kg'den {empty_diff:+.1f} kg "
            f"(%{100.0 * empty_diff / declared_empty:+.1f}) farklı"
        )
    required_mtow = empty_kg
    mtow_kg = declared_mtow
    if required_mtow > declared_mtow + 1e-9:
        warnings.append(
            f"boş kütle + payload ({required_mtow:.1f} kg) tanımdaki mass.mtow_kg "
            f"({declared_mtow:.1f} kg) değerini aşıyor; mtow_kg {required_mtow:.1f} kg raporlandı"
        )
        mtow_kg = required_mtow
    wetted_total = (
        fuselage["wetted_m2"]
        + 2.0 * wing["area_m2"]
        + 2.0 * sum(entry["area_m2"] for entry in tail_entries)
    )
    return {
        "entries": entries,
        "warnings": warnings,
        "topology_layout": layout_name,
        "wing": wing,
        "wing_mass_kg": wing_mass,
        "fuselage": fuselage,
        "fuselage_mass_kg": fuselage_mass,
        "tail_method": tail_method,
        "engine": engine,
        "mass_balance": mb,
        "payload_kg": payload,
        "systems_total": systems_total,
        "systems_method": systems_method,
        "base_empty_kg": base_empty_kg,
        "empty_kg": empty_kg,
        "mtow_kg": mtow_kg,
        "declared_empty_kg": declared_empty,
        "declared_mtow_kg": declared_mtow,
        "residual_used": residual_used,
        "wetted_area_m2": wetted_total,
    }


# =============================================================================
# 6) AeroSandbox MassProperties ile atalet birleştirme ve çıktı
# =============================================================================


def _wing_mass_properties(
    api: _AsbMassApi,
    wing_mass_kg: float,
    stations: list[tuple[float, float, float, float]],
    thickness_ratio: float,
):
    """Kanat ataleti: istasyon aralıkları alt-şeritlere bölünüp MassProperties yığılır.

    Her alt-şerit (yarı-açıklıkta ``c_mid × dy``) ``mass_properties_of_rectangular_prism``
    ile modellenir; iki yana (``y = ±y_mid``) aynı kütle konur ve tümü
    ``MassProperties.__add__`` (paralel eksen teoremi) ile toplanır.
    """
    MassProperties = api.MassProperties
    total_half_area = 0.0
    for first, second in pairwise(stations):
        dy = second[0] - first[0]
        if dy > 0.0:
            total_half_area += 0.5 * (first[1] + second[1]) * dy
    if total_half_area <= 0.0:
        raise ValueError("kanat ataleti: istasyon alanı sıfır")
    pieces = []
    for first, second in pairwise(stations):
        y0, c0, x0, z0 = first
        y1, c1, x1, z1 = second
        dy_total = y1 - y0
        if dy_total <= 0.0:
            continue
        for k in range(_WING_STRIP_SUBDIV):
            frac = (k + 0.5) / _WING_STRIP_SUBDIV
            y_mid = y0 + dy_total * frac
            c_mid = c0 + (c1 - c0) * frac
            x_le = x0 + (x1 - x0) * frac
            z_mid = z0 + (z1 - z0) * frac
            dy = dy_total / _WING_STRIP_SUBDIV
            mass_strip = 0.5 * wing_mass_kg * (c_mid * dy) / total_half_area
            if mass_strip <= 0.0:
                continue
            base = api.prism(mass_strip, c_mid, dy, thickness_ratio * c_mid)
            x_cg = x_le - _WING_STRUCT_CG_FRACTION * c_mid
            for side in (1.0, -1.0):
                pieces.append(
                    MassProperties(
                        mass=mass_strip,
                        x_cg=x_cg,
                        y_cg=side * y_mid,
                        z_cg=z_mid,
                        Ixx=base.Ixx,
                        Iyy=base.Iyy,
                        Izz=base.Izz,
                    )
                )
    combined = pieces[0]
    for piece in pieces[1:]:
        combined = combined + piece
    return combined


def _compute(definition: Any, payload_kg: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Ana hesaplayıcı: (bütçe sözlüğü, mass_balance_block items listesi)."""
    analysis = _analyse(definition, payload_kg)
    api = _asb_mass_api()
    MassProperties = api.MassProperties
    entries = analysis["entries"]
    warnings = analysis["warnings"]
    pieces = []
    for entry in entries:
        mass = entry["mass_kg"]
        if mass <= 0.0:
            continue
        kind = entry["kind"]
        if kind == "wing":
            mp = _wing_mass_properties(api, mass, entry["stations"], entry["thickness_ratio"])
            entry["x_m"] = mp.x_cg
            entry["y_m"] = mp.y_cg
            entry["z_m"] = mp.z_cg
        elif kind == "fuselage":
            base = api.ellipsoid(
                mass,
                entry["length_m"] / 2.0,
                entry["max_width_m"] / 2.0,
                entry["max_height_m"] / 2.0,
            )
            mp = MassProperties(
                mass=mass,
                x_cg=entry["x_m"],
                y_cg=entry["y_m"],
                z_cg=entry["z_m"],
                Ixx=base.Ixx,
                Iyy=base.Iyy,
                Izz=base.Izz,
            )
        elif kind == "surface":
            taper = entry["taper"]
            root_chord = 2.0 * entry["area_m2"] / (entry["span_m"] * (1.0 + taper))
            mac = (2.0 / 3.0) * root_chord * (1.0 + taper + taper**2) / (1.0 + taper)
            base = api.prism(mass, mac, entry["span_m"], entry["thickness_ratio"] * mac)
            mp = MassProperties(
                mass=mass,
                x_cg=entry["x_m"],
                y_cg=entry["y_m"],
                z_cg=entry["z_m"],
                Ixx=base.Ixx,
                Iyy=base.Iyy,
                Izz=base.Izz,
            )
        elif kind == "point":
            mp = MassProperties(
                mass=mass, x_cg=entry["x_m"], y_cg=entry["y_m"], z_cg=entry["z_m"]
            )
        else:
            raise ValueError(f"bilinmeyen bileşen türü: {kind!r}")
        pieces.append(mp)
    if not pieces:
        raise ValueError("kütle bütçesi: hiç pozitif kütleli bileşen yok")
    combined = pieces[0]
    for piece in pieces[1:]:
        # AeroSandbox MassProperties.__add__: ağırlıklı CG + paralel eksen teoremi.
        combined = combined + piece

    wing = analysis["wing"]
    x_le_mac = wing["x_le_mac_m"]
    mac = wing["mac_m"]
    raw_cg_x = float(combined.x_cg)
    raw_cg_fraction = (x_le_mac - raw_cg_x) / mac
    mb = analysis["mass_balance"]
    override = mb["cg_fraction"]
    if override is not None:
        cg_fraction = override
        cg_x = x_le_mac - override * mac
        if abs(cg_x - raw_cg_x) > 1e-12:
            jxx, jyy, jzz, jxy, jyz, jxz = combined.get_inertia_tensor_about_point(
                x=cg_x, y=combined.y_cg, z=combined.z_cg, return_tensor=False
            )
            combined = MassProperties(
                mass=combined.mass,
                x_cg=cg_x,
                y_cg=combined.y_cg,
                z_cg=combined.z_cg,
                Ixx=jxx,
                Iyy=jyy,
                Izz=jzz,
                Ixy=jxy,
                Iyz=jyz,
                Ixz=jxz,
            )
        if abs(override - raw_cg_fraction) > 0.005:
            warnings.append(
                f"mass_balance.cg_fraction={override:.3f} tanımdan raporlandı; ham bileşen CG'si "
                f"{raw_cg_fraction:.3f} (cg_fraction farkı {raw_cg_fraction - override:+.3f}) — "
                "components ham kütle konumlarını gösterir"
            )
    else:
        cg_fraction = raw_cg_fraction
        cg_x = raw_cg_x
    if not 0.0 <= raw_cg_fraction <= 1.0:
        warnings.append(
            f"ham CG MAC dışında: cg_fraction={raw_cg_fraction:.3f} (0–1 beklenir)"
        )
    inertia = {
        "ixx": _clean(float(combined.Ixx)),
        "iyy": _clean(float(combined.Iyy)),
        "izz": _clean(float(combined.Izz)),
        "ixz": _clean(float(combined.Ixz)),
    }
    for key in ("ixx", "iyy", "izz"):
        if not math.isfinite(inertia[key]) or inertia[key] <= 0.0:
            raise ValueError(f"atalet tensörü geçersiz: {key}={inertia[key]} (pozitif olmalı)")
    determinant = inertia["ixx"] * inertia["izz"] - inertia["ixz"] ** 2
    if determinant <= 0.0 or abs(inertia["ixz"]) >= math.sqrt(
        inertia["ixx"] * inertia["izz"]
    ):
        raise ValueError(
            f"atalet tensörü pozitif tanımlı değil: Ixx·Izz − Ixz² = {determinant}"
        )
    inertia_slug = {
        key: _clean(value * _SLUG_FT2_PER_KG_M2) for key, value in inertia.items()
    }
    for key, given in mb["given_inertia"].items():
        computed = inertia_slug[key[: -len("_slug_ft2")]]
        scale = max(abs(given), abs(computed), 1e-9)
        if abs(given - computed) / scale > 0.10:
            warnings.append(
                f"mass_balance.{key}={given:.4g} tanımdaki değer, hesaplanan "
                f"{computed:.4g} slug·ft² değerinden >%10 farklı; hesaplanan değer raporlandı"
            )

    components = [
        {
            "name": entry["name"],
            "mass_kg": _clean(float(entry["mass_kg"])),
            "x_m": _clean(float(entry["x_m"])),
            "y_m": _clean(float(entry["y_m"])),
            "z_m": _clean(float(entry["z_m"])),
        }
        for entry in entries
    ]
    engine = analysis["engine"]
    fuselage = analysis["fuselage"]
    method = (
        "W11-MASS v1; koordinat: x ileri pozitif, orijin kanat kök LE (x=0), y sağa, "
        "z yukarı; "
        f"kanat [{wing['source']}]: S={wing['area_m2']:.2f} m², MAC={wing['mac_m']:.3f} m, "
        f"AR={wing['aspect_ratio']:.2f}, t/c={wing['thickness_ratio']:.3f}, "
        f"wing_kg_m2={wing['kg_m2']:.2f} [{wing['kg_formula']}] → "
        f"{analysis['wing_mass_kg']:.1f} kg; atalet: AeroSandbox MassProperties(__add__, "
        "paralel eksen) + mass_properties_of_rectangular_prism şerit entegrasyonu; "
        f"gövde [{fuselage['source']}]: ıslak alan {fuselage['wetted_m2']:.2f} m² × "
        f"{_FUSELAGE_AREAL_KG_M2:g} kg/m² → {analysis['fuselage_mass_kg']:.1f} kg; atalet "
        "mass_properties_of_ellipsoid(L/2, W/2, H/2); "
        f"kuyruk/canard: {analysis['tail_method']}; "
        f"motor: {engine['count']} × ({engine['thrust_n']:g} N / {engine['coeff']:g} N/kg "
        f"{engine['type']}) = "
        f"{engine['count'] * engine['thrust_n'] / engine['coeff']:.1f} kg; nokta kütle "
        "MassProperties; "
        f"sabit sistemler: {analysis['systems_method']} = {analysis['systems_total']:.1f} kg; "
        f"payload: {analysis['payload_kg']:.1f} kg (boş kütle {analysis['base_empty_kg']:.1f} kg, "
        f"dönen empty_kg = boş + payload = {analysis['empty_kg']:.1f} kg); CG/atalet: AeroSandbox "
        f"MassProperties.__add__ ({len(pieces)} bileşen; ağırlıklı CG + paralel eksen); "
        f"birim: 1 slug·ft² = {KG_M2_PER_SLUG_FT2:g} kg·m²; API: {_ASB_API_SOURCE}"
    )
    budget: dict[str, Any] = {
        "ok": True,
        "empty_kg": _clean(float(analysis["empty_kg"])),
        "mtow_kg": _clean(float(analysis["mtow_kg"])),
        "cg_fraction": _clean(float(cg_fraction)),
        "cg_x_m": _clean(float(cg_x)),
        "mac_m": _clean(float(mac)),
        "inertia": inertia,
        "inertia_slug_ft2": inertia_slug,
        "components": components,
        "wetted_area_m2": _clean(float(analysis["wetted_area_m2"])),
        "wing_kg_m2": _clean(float(wing["kg_m2"])),
        "method": method,
        "warnings": list(warnings),
    }
    point_items = [
        {
            "name": entry["name"],
            "mass_kg": _clean(float(entry["mass_kg"])),
            "x_m": _clean(float(entry["x_m"])),
            "y_m": _clean(float(entry["y_m"])),
            "z_m": _clean(float(entry["z_m"])),
        }
        for entry in entries
        if entry.get("block_item")
    ]
    return budget, point_items


# =============================================================================
# 7) Genel API
# =============================================================================


def estimate_mass_budget(
    definition: Any, *, payload_kg: float = 0.0
) -> dict[str, Any]:
    """Aircraft tanımından kütle/atalet bütçesi çıkarır (docs/w11_plan.md §2.2).

    Args:
        definition: ``AircraftDefinition`` ya da ``aircraft_def`` sözlüğü (v1.1
            zorunlu blokları + v1.2 opsiyonel ``topology``, ``planform``,
            ``tails``, ``fuselage``, ``propulsion``, ``control_surfaces``,
            ``mass_balance``). Girdi mutasyona uğratılmaz.
        payload_kg: Yüklü payload kütlesi (kg; ≥ 0). Bileşen, CG ve atalet
            yüklü (boş + payload) konfigürasyona yansır; dönen ``empty_kg`` =
            boş kütle + payload (plan §2.4: XML ``emptywt = empty_kg −
            payload_kg``). Tanımdaki ``mass.empty_kg`` ile fark uyarısı
            payload hariç boş kütle üzerinden hesaplanır.

    Returns:
        ``{"ok": True, "empty_kg", "mtow_kg", "cg_fraction", "cg_x_m", "mac_m",
        "inertia": {"ixx", "iyy", "izz", "ixz"} (kg·m²),
        "inertia_slug_ft2": {...} (slug·ft²), "components": [{"name",
        "mass_kg", "x_m", "y_m", "z_m"}], "wetted_area_m2", "wing_kg_m2",
        "method", "warnings"}``. ``x_m`` ileri pozitiftir; orijin kanat kök
        hücum kenarıdır (kanat kök LE x=0). ``cg_fraction`` MAC üzerinde
        0 = LE, 1 = TE. ``mass_balance.cg_fraction`` verilmişse raporlanan CG
        odur (atalet o CG'ye paralel eksenle taşınır) ve ham fark ``warnings``'e
        yazılır; ``components`` her zaman ham bileşenleri gösterir.

    Raises:
        ValueError: Zorunlu blok/alan eksik, tür/aralık/sayısal değer bozuksa
            (Türkçe mesaj); atalet tensörü pozitif tanımlı çıkmazsa.
        ImportError: AeroSandbox kurulu değilse (``pip install '.[sim]'``).
    """
    budget, _point_items = _compute(definition, payload_kg)
    return budget


def mass_balance_block(definition: Any, *, payload_kg: float = 0.0) -> dict[str, Any]:
    """Tanıma/XML'e yazılabilir ``mass_balance`` bloğu üretir (v1.2 şemasına uyumlu).

    Dönüş anahtarları: ``cg_fraction``, ``ixx_slug_ft2``, ``iyy_slug_ft2``,
    ``izz_slug_ft2``, ``ixz_slug_ft2``, ``items``. ``items`` yalnızca ayrık
    nokta kütlelerdir: motor birimleri (``engine_*`` ya da
    ``propulsion.units[].name``) ve ``payload_kg > 0`` ise ``payload`` —
    kanat/gövde/kuyruk/sabit sistemler burada tekrarlanmaz (bütçenin
    ``components`` listesinde görünürler). Bloğun CG ve ataleti, bu motor ve
    payload nokta kütleleri **dahil** toplam kütleye (``empty_kg``; boş +
    payload) göredir. XML üreticisi ``items``'ı ayrıca ``<pointmass>`` olarak yazarsa
    bunların kütlesini ``emptywt``'den düşmeli ya da yalnız CG/atalet
    alanlarını kullanmalıdır (çift sayım olmaması için).
    """
    budget, point_items = _compute(definition, payload_kg)
    cg_fraction = min(max(float(budget["cg_fraction"]), 0.0), 1.0)
    slug = budget["inertia_slug_ft2"]
    return {
        "cg_fraction": _clean(cg_fraction),
        "ixx_slug_ft2": _clean(float(slug["ixx"])),
        "iyy_slug_ft2": _clean(float(slug["iyy"])),
        "izz_slug_ft2": _clean(float(slug["izz"])),
        "ixz_slug_ft2": _clean(float(slug["ixz"])),
        "items": [dict(item) for item in point_items],
    }


def wetted_area(definition: Any) -> float:
    """Toplam ıslak alan (m²): gövde + kanat (2×S) + kuyruk/canard (2×alan).

    Gövde ``fuselage.sections`` varsa Ramanujan çevre entegrasyonu, yoksa
    zarf/legacy ``0.785·π·d_eq·L``; kanat/kuyruk ince-kanat yaklaşımıyla iki
    yüzey (üst + alt) alınır. AeroSandbox import etmez (yalnız geometri).
    """
    analysis = _analyse(definition, 0.0)
    return _clean(float(analysis["wetted_area_m2"]))


