"""Gövde tasarımcısı (AeroSandbox köprüsü) — A2 (Gövde / AeroSandbox).

plan.md §2 karar 4/13: gövde evrimi AeroSandbox ile **gradyan tabanlıdır**;
plan.md §4 adım 1 ve §6: yeniden-parametreleştirme + optimizasyon AeroSandbox
ile yapılır ve çıktı JSBSim XML'e aktarılır (``xml_export``). Kök neden
analizinin (A7) "fiziksel" etiketleri, hangi geometri alanlarının
objective/kısıtlara gireceğini belirler.

**Bugün çalışan kısım (AeroSandbox köprüsünün ilk gerçek turu — Faz 3 temeli):**

- ``apply_limit_box`` — sabit limit kutusunu (plan.md §2 karar 15) düz/iç içe
  sözleşme sözlüğüne uygular.
- ``analyze_wing`` — sözleşme geometrisinden AeroSandbox kanadı kurar
  (dikdörtgen planform, NACA0012) ve **gerçek VLM** analizi (``AeroBuildup``)
  iki AoA noktasında (2° ve 6°) koşturur; CL_α, CL0, CD0 ve indüklenmiş
  direnç sayıları doğrudan VLM çıktısından türetilir (aşağıda "Sayıların
  türetimi"). Sonuç JSON-dönüştürülebilir düz sözlüktür.
- ``sensitivity_check`` — kanat alanını **evrim adım boyu ±%2** ile iki uca
  taşır (``ACTION_TARGET_MAP["wing.area"].step_fraction`` ile aynı sabit) ve
  iki ucun VLM analizini karşılaştırır: evrim döngüsünün "bu adım fiziksel
  olarak neyi ne kadar değiştirir?" kanıtı.

``optimize()`` (``AirframeDesigner``) RCA→gövde tam döngüsüdür (W4 planı
§2d): A7 fiziksel kök neden etiketlerinden ağırlık seti kurulur,
``optimizer.optimize_wing`` (mevcut gradyan motoru; ``impose_structural=
True`` varsayılan) koşturulur ve ``optimizer.apply_optimized`` sonucu
döndürülür. RCA gövde-kanıt taşımıyorsa eski stub sinyali
(``NotImplementedError``) birebir korunur (davranış değişmez). AeroSandbox
tembel yüklenir (``airframe._lazy.require_aerosandbox``); aerosandbox
kurulu olmasa da bu modül içe aktarılabilir kalır.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ._lazy import require_aerosandbox
from .definition import AircraftDefinition
from .evolve import ACTION_TARGET_MAP
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox

if TYPE_CHECKING:
    # Çevrim kırıcı: ``optimizer`` bu modülden ``analyze_wing`` import eder;
    # modül düzeyinde import döngü kurardı. Çalışma-zamanı importu
    # ``AirframeDesigner.optimize`` içinde tembel yapılır (aynı zamanda
    # W4 planı §2d'nin "erken-modül bağımlılığı değil" kuralına uyar).
    from .optimizer import ApplyOptimizedResult, OptimizeResult

__all__ = [
    "AirframeDesigner",
    "RcaOptimizeResult",
    "analyze_wing",
    "apply_limit_box",
    "sensitivity_check",
]

#: VLM'de kullanılan profil: simetrik NACA0012 — ilk turlar için nötr seçim
#: (kamber etkisi CL0'ı bozmasın; Faz 3'te gerçek profil verisine geçilir).
_AIRFOIL_NAME: str = "naca0012"

#: VLM AoA noktaları (derece). İki nokta = (CL–α doğrusu ∪ CD–CL² poları)
#: için yeterli minimum; genişletilmesi Faz 3 optimizasyonunun işidir.
_ALPHA_POINTS_DEG: tuple[float, float] = (2.0, 6.0)

#: Kanat alanı duyarlılık adımı: ``evolve.ACTION_TARGET_MAP["wing.area"]``
#: ile birebir aynı sabit — duyarlılık kanıtı, evrimin uyguladığı adımın
#: aynısını ölçer (birebir sabit kopya değil, tek kaynak: ACTION_TARGET_MAP).
_WING_AREA_STEP_FRACTION: float = ACTION_TARGET_MAP["wing.area"].step_fraction

#: Eski stub sinyali (W4 planı §2d: boş/etkisiz RCA'da davranış değişmez —
#: mesaj birebir korunur; kanıt: ``artifacts/a2_w4/stub_signal_before.json``
#: ↔ ``empty_rca_equivalence.json``).
_STUB_SIGNAL: str = (
    "Faz 3'te etkinleşir: AeroSandbox gradyan optimizasyonu (plan.md §11 Faz 3)"
)

#: RCA ağırlık seti — plan.md §3 pinli fiziksel etiketler (A7 üretir, bu
#: modül tüketir). Ağırlık ölçeği ``metrics.actions`` öncelik geleneğini
#: izler: kaza 1.00 (karar 8'in en ağır başarısızlığı), birincil 0.90,
#: destek 0.80. A7 sabit modülü paralel dalda olduğundan adlar plan §3
#: tablosundan birebir alınır; eşleşme koordinatörün çapraz-uyum grepiyle
#: denetlenir (kopya sabit değil, pinli sözleşme adı).
RCA_PHYSICAL_WEIGHTS: dict[str, float] = {
    "heavy_shear_crash": 1.00,
    "approach_energy_excess": 0.90,
    "shear_energy_mgmt": 0.80,
}

#: Kontrol etiketleri (plan.md §3 pinli adlar): gövde kapsamı DIŞI — A5
#: kazanç/yapı yolu (``flare_speed_law`` → flare hız yasası,
#: ``lateral_energy_mgmt`` → yan kanal enerji yönetimi). Tanınırlar ama
#: geometri ağırlığı TAŞIMAZLAR; çıktıda ayrı raporlanırlar.
RCA_CONTROL_LABELS: frozenset[str] = frozenset({"flare_speed_law", "lateral_energy_mgmt"})

#: Taban iterasyon bütçesi — zincir konvansiyonu
#: (``orchestrator.run0.GRADIENT_BUDGET_ITERS`` ile aynı 20; bağlama A1'de).
_RCA_BASE_BUDGET_ITERS: int = 20


def _rca_labels(
    rca_report: dict[str, Any] | None,
) -> tuple[list[str], list[str], list[str]]:
    """RCA raporundan etiket listelerini çıkarır: ``(physical, control, unknown)``.

    Kabul edilen biçimler (``metrics.actions._collect_causes`` ailesiyle
    aynı): ``{"physical": [...], "control": [...]}`` (``evaluate`` çıktısı —
    canonical), ``{"rca": {...}}`` sarmalayıcısı, ``{"root_causes": [...]}``
    düz listesi ve düz liste. Dizi olmayan alanlar ve dizge olmayan öğeler
    sessizce yoksayılır (varsayım yok — ``metrics.engine`` geleneği);
    etiketin tarafı kabından değil AİRLİĞİNDEN okunur: ağırlık
    tablosunda fiziksel etiketse physical, ``RCA_CONTROL_LABELS``
    kümesindeyse control, ikisinde de değilse unknown. Tekilleştirme sıra
    koruyarak yapılır (frekans ağırlıklandırması Faz 3 devamıdır).
    """
    payload: Any = rca_report
    if isinstance(payload, dict) and isinstance(payload.get("rca"), dict):
        payload = payload["rca"]  # evaluate çıktısı sarmalanmış gelebilir

    raw: list[tuple[str, str]] = []
    if isinstance(payload, dict):
        for side in ("physical", "control"):
            value = payload.get(side)
            if isinstance(value, (list, tuple)):
                raw.extend((side, str(item)) for item in value if isinstance(item, str))
        flat = payload.get("root_causes")
        if isinstance(flat, (list, tuple)):
            raw.extend(("root_causes", str(item)) for item in flat if isinstance(item, str))
    elif isinstance(payload, (list, tuple)):
        raw.extend(("root_causes", str(item)) for item in payload if isinstance(item, str))

    physical: list[str] = []
    control: list[str] = []
    unknown: list[str] = []
    for _side, label in raw:
        if label in RCA_PHYSICAL_WEIGHTS:
            physical.append(label)
        elif label in RCA_CONTROL_LABELS:
            control.append(label)
        else:
            unknown.append(label)
    return (
        list(dict.fromkeys(physical)),
        list(dict.fromkeys(control)),
        list(dict.fromkeys(unknown)),
    )


def _as_definition(value: AircraftDefinition | dict[str, Any], arg: str) -> AircraftDefinition:
    """Tanım girdisini normalleştirir: sözlükse katı biçimde ayrıştırır."""
    if isinstance(value, AircraftDefinition):
        return value
    if isinstance(value, dict):
        return AircraftDefinition.from_dict(value)
    raise TypeError(
        f"{arg} AircraftDefinition ya da şema sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def _build_airplane(definition: AircraftDefinition) -> tuple[Any, float, float, float]:
    """Sözleşme geometrisinden AeroSandbox ``Airplane`` kurar.

    İlk tur modeli bilinçli olarak **yalın kanat**tır (plan.md §4 adım 1'in
    ilk koşusu): dikdörtgen planform — ortalama kord ``c = S/b`` (kök=uç
    kord), kök kesit ``y=0``'da, uç kesit ``y=b/2``'de ve süpürme açısı
    öncü kenara ``tan(sweep)·b/2`` öteleme olarak uygulanır (sabit kord
    planformunda öncü-kenar ve ¼-kord süpürmesi eşittir). Kamber/torsiyon/
    dihedral yok; profil ``NACA0012`` (nötr: CL0'ı kamber bozmasın).
    Referans büyüklükler sözleşmeden: ``s_ref=S``, ``c_ref=c``, ``b_ref=b`` —
    CL/CD katsayıları sözleşme kanat alanına referanslı çıkar.

    Returns:
        ``(airplane, b, S, c)`` — kurulan uçak ve sözleşme ölçüleri (m, m², m).

    Raises:
        ImportError: AeroSandbox kurulu değilse (``require_aerosandbox``).
    """
    asb = require_aerosandbox()
    geometry = definition.geometry
    span = float(geometry.wingspan_m)
    area = float(geometry.wing_area_m2)
    chord = area / span
    sweep_rad = math.radians(float(geometry.sweep_deg))
    airplane = asb.Airplane(
        name=definition.aircraft_id,
        xyz_ref=[0.0, 0.0, 0.0],
        s_ref=area,
        c_ref=chord,
        b_ref=span,
        wings=[
            asb.Wing(
                name="main_wing",
                symmetric=True,
                xsecs=[
                    asb.WingXSec(
                        xyz_le=[0.0, 0.0, 0.0],
                        chord=chord,
                        airfoil=asb.Airfoil(_AIRFOIL_NAME),
                    ),
                    asb.WingXSec(
                        xyz_le=[math.tan(sweep_rad) * span / 2.0, span / 2.0, 0.0],
                        chord=chord,
                        airfoil=asb.Airfoil(_AIRFOIL_NAME),
                    ),
                ],
            )
        ],
    )
    return airplane, span, area, chord


def _vlm_point(airplane: Any, alpha_deg: float, velocity_mps: float) -> dict[str, float]:
    """Tek bir AoA noktasında gerçek VLM çalıştırır ve düz sayı sözlüğü döndürür.

    ``AeroBuildup`` (VLM + sayısal profil direnci) çalıştırılır; katsayılar
    sözleşme referans alanına (``s_ref``) göre AeroSandbox'ın kendi
    normalizasyonuyla alınır. Profil/indüklenmiş direnç ayrımı AeroBuildup'un
    **kendi kuvvet ayrımından** (``D_profile``/``D_induced``, N) gelir:
    ``CD = D/(q·S)`` — deneysel olarak ``CD_profile + CD_induced = CD``
    birebir doğrulanmıştır (bu venv, aerosandbox 4.2.10, 17 Aralık 2026).

    Args:
        airplane: ``_build_airplane`` çıktısı (AeroSandbox Airplane).
        alpha_deg: Hücum açısı (derece).
        velocity_mps: Serbest akış hızı (m/s); deniz seviyesi ISA op noktası.

    Returns:
        JSON-dönüştürülebilir nokta sözlüğü: ``alpha_deg``, ``velocity_mps``,
        ``CL``, ``CD``, ``Cm``, ``CD_profile``, ``CD_induced``.
    """
    asb = require_aerosandbox()
    op_point = asb.OperatingPoint(velocity=float(velocity_mps), alpha=float(alpha_deg))
    q = 0.5 * float(op_point.atmosphere.density()) * float(velocity_mps) ** 2
    s_ref = float(airplane.s_ref)
    result = asb.AeroBuildup(airplane=airplane, op_point=op_point).run()
    return {
        "alpha_deg": float(alpha_deg),
        "velocity_mps": float(velocity_mps),
        "CL": float(result["CL"][0]),
        "CD": float(result["CD"][0]),
        "Cm": float(result["Cm"][0]),
        "CD_profile": float(result["D_profile"][0]) / (q * s_ref),
        "CD_induced": float(result["D_induced"][0]) / (q * s_ref),
    }


def _fit_two_points(low: dict[str, float], high: dict[str, float]) -> dict[str, float]:
    """İki VLM noktasından doğrusal CL–α ve parabolik CD–CL² uyumu çıkarır.

    İki nokta ile: (1) ``CL_α`` doğrusunun eğimi ve ``CL0`` eksen kesiti,
    (2) polar parabolünün ``CD = CD0 + k·CL²`` katsayıları belirlenir.
    Katsayılar **VLM çıktısından türetilmiştir**; ikinci bir model katmanı
    yoktur. ``CD0`` polar-fit kesitidir; AeroBuildup'un profil direnci
    ayrımıyla bağımsız doğrulaması ``analyze_wing`` çıktısında yan yana
    raporlanır (``cd0`` ↔ ``operating_points[i].CD_profile``).

    Raises:
        ValueError: İki AoA noktasının CL'leri ayırt edilemezse (dejenere
            polar fit; tanı/hata mesajı Türkçe).
    """
    cl_diff = high["CL"] - low["CL"]
    cl_sq_denom = high["CL"] ** 2 - low["CL"] ** 2
    if abs(cl_diff) < 1e-9 or abs(cl_sq_denom) < 1e-9:
        raise ValueError(
            f"VLM noktaları dejenere: CL({low['alpha_deg']}°)={low['CL']:.6g}, "
            f"CL({high['alpha_deg']}°)={high['CL']:.6g} — CL–α/polar fit kurulamaz"
        )
    cl_alpha_per_deg = cl_diff / (high["alpha_deg"] - low["alpha_deg"])
    k_induced = (high["CD"] - low["CD"]) / cl_sq_denom
    return {
        "cl_alpha_per_deg": cl_alpha_per_deg,
        "cl_alpha_per_rad": cl_alpha_per_deg * 180.0 / math.pi,
        "cl0": low["CL"] - cl_alpha_per_deg * low["alpha_deg"],
        "k_induced": k_induced,
        "cd0": low["CD"] - k_induced * low["CL"] ** 2,
    }


def analyze_wing(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = 100.0,
) -> dict[str, Any]:
    """Sözleşme geometrisini gerçek AeroSandbox VLM'siyle analiz eder.

    AeroSandbox köprüsünün ilk gerçek turu (plan.md §2 karar 4): sözleşme
    geometrisi (``wingspan_m``, ``wing_area_m2``, ``sweep_deg``) yalın
    dikdörtgen kanada çevrilir, ``AeroBuildup`` VLM iki AoA noktasında
    (2° ve 6°) koşturulur ve aerodinamik türevler çıkarılır:

    * ``cl_alpha_per_deg`` / ``cl_alpha_per_rad``: (CL(6°) − CL(2°)) / 4° —
      iki noktalı doğrusal uyumun eğimi.
    * ``cl0``: aynı doğrunun CL-ekseni kesiti (α=0 kaldırma katsayısı).
    * ``cd0``: iki noktalı parabolik polar uyumu ``CD = CD0 + k·CL²``'nin
      kesiti; ``k_induced`` = eğim. AeroBuildup'un kendi profil/indüklenmiş
      ayrımı (``operating_points[*].CD_profile`` / ``.CD_induced``) bağımsız
      çapraz doğrulama olarak yan yana durur.
    * ``cdi_base`` / ``cd_base`` / ``cm_base``: taban AoA noktasındaki (2°)
      indüklenmiş direnç, toplam direnç ve pitch moment katsayısı.

    **Kapsam notu (dürüst sınırlar):** model yalın kanattır (gövde/dikey
    kuyruk/motor yok); mutlak ``cd0`` "temel kanat profil direnci" olarak
    okunmalıdır. Tüm uçağa genişleme Faz 3 optimizasyonunun işidir
    (plan.md §4 adım 1). AeroSandbox ara temsilleri bu sözlüğe sızmaz —
    çıktı JSON-dönüştürülebilir düz sayılardır.

    Args:
        definition: Sözleşme biçiminde gövde tanımı (``AircraftDefinition``
            ya da ``aircraft_def.schema.json`` sözlüğü); değiştirilmez.
        velocity_mps: VLM çalışma noktası hızı (m/s); varsayılan 100 m/s
            deniz seviyesi ISA. Katsayılar boyutsuz olduğundan sonuçlara
            etkisi ikinci mertebedir (profil direnci Reynolds etkiydi).

    Returns:
        Makine-okur analiz sözlüğü (anahtarlar İngilizce, JSON-dönüştürülebilir):

        * ``aircraft_id``, ``generation``: kimlik (sözleşmeden).
        * ``geometry``: sözleşme ölçüleri + türetilmiş ``mean_chord_m`` ve
          ``aspect_ratio`` (= b²/S).
        * ``operating_points``: iki AoA noktasının ham VLM katsayıları
          (``alpha_deg``, ``CL``, ``CD``, ``Cm``, ``CD_profile``, ``CD_induced``).
        * ``cl_alpha_per_deg`` / ``cl_alpha_per_rad`` / ``cl0`` / ``cd0`` /
          ``k_induced`` / ``cdi_base`` / ``cd_base`` / ``cm_base``: türetilmiş
          büyüklükler (yukarıda).
        * ``solver``: araç/sürüm/yöntem + **maliyet verisi**: ``import_time_s``
          (ilk çağrıda AeroSandbox modül yükleme süresi; sonraki çağrılarda ~0),
          ``vlm_time_s`` (iki VLM koşusu), ``total_time_s``.

    Raises:
        TypeError: ``definition`` tanım/sözlük değilse.
        ImportError: AeroSandbox kurulu değilse (Türkçe kurulum ipucuyla).
        ValueError: Şema doğrulaması ya da dejenere VLM noktası durumunda.
    """
    defn = _as_definition(definition, "definition")
    t0 = time.perf_counter()
    asb = require_aerosandbox()  # ilk çağrıda ağır modül yükleme — maliyet verisi
    import_time = time.perf_counter() - t0

    airplane, span, area, chord = _build_airplane(defn)
    vlm_start = time.perf_counter()
    points = [_vlm_point(airplane, alpha, velocity_mps) for alpha in _ALPHA_POINTS_DEG]
    vlm_time = time.perf_counter() - vlm_start

    fitted = _fit_two_points(points[0], points[1])
    return {
        "aircraft_id": defn.aircraft_id,
        "generation": defn.generation,
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": float(defn.geometry.sweep_deg),
            "mean_chord_m": chord,
            "aspect_ratio": span * span / area,
        },
        "operating_points": points,
        "cl_alpha_per_deg": fitted["cl_alpha_per_deg"],
        "cl_alpha_per_rad": fitted["cl_alpha_per_rad"],
        "cl0": fitted["cl0"],
        "cd0": fitted["cd0"],
        "k_induced": fitted["k_induced"],
        "cdi_base": points[0]["CD_induced"],
        "cd_base": points[0]["CD"],
        "cm_base": points[0]["Cm"],
        "solver": {
            "tool": "aerosandbox",
            "version": str(asb.__version__),
            "method": "AeroBuildup (VLM)",
            "airfoil": _AIRFOIL_NAME,
            "alpha_points_deg": [float(_ALPHA_POINTS_DEG[0]), float(_ALPHA_POINTS_DEG[1])],
            "velocity_mps": float(velocity_mps),
            "import_time_s": import_time,
            "vlm_time_s": vlm_time,
        },
    }


def sensitivity_check(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = 100.0,
) -> dict[str, Any]:
    """Kanat alanı ±%2 evrim adımının VLM duyarlılık kanıtını üretir.

    Evrim döngüsü kanat alanını nesil başına en fazla ±%2 değiştirir
    (``evolve.ACTION_TARGET_MAP["wing.area"].step_fraction``); bu fonksiyon
    sözleşme alanını o adım boyuyla **iki uca** taşır (alan × (1−s) ve
    alan × (1+s), açıklık sabit → kord ölçeklenir) ve iki ucun tam
    ``analyze_wing`` analizini gerçek VLM ile koşturur. Deltalar, "alan
    arttığında fizik ne diyor?" sorusunun kanıtıdır: kamber yokken CL0/CL_α
    neredeyse sabit kalır, indüklenmiş direnç eğimi ``k`` düşen AR ile
    artar/CD kayar — sayılar evrim ağırlıklandırmasına girecek Faz 3
    gradyan sinyalinin ilk ölçümüdür.

    Args:
        definition: Baz gövde tanımı (``analyze_wing`` ile aynı kabul; alan
            ±%2 kopyaları üzerinde çalışılır, girdi değiştirilmez).
        velocity_mps: VLM çalışma noktası hızı (m/s); ``analyze_wing`` ile
            aynı varsayılan.

    Returns:
        Makine-okur duyarlılık sözlüğü (JSON-dönüştürülebilir):

        * ``aircraft_id``, ``step_fraction`` (adım kaynağı: A2 evrim haritası),
          ``low_area_m2`` / ``high_area_m2``: uç alan değerleri.
        * ``low`` / ``high``: iki ucun **tam** ``analyze_wing`` çıktıları.
        * ``deltas``: uç farkları — ``delta_cl0``, ``delta_cl_alpha_per_deg``,
          ``delta_cd0``, ``delta_k_induced``, ``delta_cd_base``,
          ``delta_cdi_base``, ``delta_cm_base``, ``delta_aspect_ratio``.

    Raises:
        TypeError / ImportError / ValueError: ``analyze_wing`` ile aynı.
    """
    defn = _as_definition(definition, "definition")
    area = float(defn.geometry.wing_area_m2)
    low_def = replace(
        defn, geometry=replace(defn.geometry, wing_area_m2=area * (1.0 - _WING_AREA_STEP_FRACTION))
    )
    high_def = replace(
        defn, geometry=replace(defn.geometry, wing_area_m2=area * (1.0 + _WING_AREA_STEP_FRACTION))
    )
    low = analyze_wing(low_def, velocity_mps=velocity_mps)
    high = analyze_wing(high_def, velocity_mps=velocity_mps)
    delta_keys = (
        "cl0",
        "cl_alpha_per_deg",
        "cd0",
        "k_induced",
        "cd_base",
        "cdi_base",
        "cm_base",
    )
    return {
        "aircraft_id": defn.aircraft_id,
        "step_fraction": _WING_AREA_STEP_FRACTION,
        "step_source": "airframe.evolve.ACTION_TARGET_MAP['wing.area'].step_fraction",
        "low_area_m2": low["geometry"]["wing_area_m2"],
        "high_area_m2": high["geometry"]["wing_area_m2"],
        "low": low,
        "high": high,
        "deltas": {
            **{f"delta_{key}": high[key] - low[key] for key in delta_keys},
            "delta_aspect_ratio": (
                high["geometry"]["aspect_ratio"] - low["geometry"]["aspect_ratio"]
            ),
        },
    }


@dataclass(frozen=True, slots=True)
class RcaOptimizeResult:
    """``AirframeDesigner.optimize`` çıktısı: apply sonucu + optimize kanıtı.

    Attributes:
        definition: Optimize edilen yeni tanım (``apply.definition`` ile
            aynı nesne; kolaylık alanı).
        apply: ``optimizer.apply_optimized`` çıktısı — W4 planı §2d'nin
            "``ApplyResult``"ı: yazılan alan deltaları (``changes``), kutu
            kırpma raporu, ``validate_limits`` onayı.
        optimize: ``optimizer.OptimizeResult`` — J eğrisi, iyileşme %,
            iterasyon/maliyet verisi (kanıt; run0 bağlaması blok üretirken
            bunu okur).
        rca_weights: Fiziksel etiket → ağırlık (plan.md §3 pinli adlar;
            alfabetik sıralı demet demeti).
        rca_control: Kontrol etiketleri (A5 yolu; gövde ağırlığı yok).
        rca_unknown: Tanınmayan etiketler (varsayım yok — yalnız rapor).
        budget_iters: Etkin iterasyon bütçesi (ağırlık kütlelesiyle ölçekli
            ya da çağıranın zorladığı değer).
        rca_mass: Etkin ağırlık kütlelesi ``min(1, Σw)`` — bütçe ölçeği.
    """

    definition: AircraftDefinition
    apply: ApplyOptimizedResult
    optimize: OptimizeResult
    rca_weights: tuple[tuple[str, float], ...]
    rca_control: tuple[str, ...]
    rca_unknown: tuple[str, ...]
    budget_iters: int
    rca_mass: float


class AirframeDesigner:
    """AeroSandbox tabanlı gövde yeniden-parametreleştirme ve optimizasyon.

    plan.md §2 karar 13: optimizasyon **gradyan tabanlıdır** (AeroSandbox);
    plan.md §2 karar 15: geometri **sabit limit kutusu** içine hapsolur.
    Araç bağımlılığı tembel yüklenir (``airframe._lazy.require_aerosandbox``);
    aerosandbox kurulu olmasa da bu sınıf içe aktarılabilir kalır.

    Sınıfın bugünkü işi RCA→gövde optimizasyon kabuğudur (``optimize``):
    etiket → ağırlık seti → ``optimize_wing`` (yapısal mod) →
    ``apply_optimized``. Gerçek VLM analiz/duyarlılık kanıtı modül
    düzeyindeki ``analyze_wing`` ve ``sensitivity_check`` fonksiyonlarındadır.
    """

    def optimize(
        self,
        base_definition: AircraftDefinition | dict[str, Any],
        rca_report: dict[str, Any] | None,
        *,
        budget_iters: int | None = None,
        impose_structural: bool = True,
        limit_box: LimitBox | None = None,
    ) -> RcaOptimizeResult:
        """Baz gövdeyi RCA etiketlerinden türeyen ağırlık setiyle optimize eder.

        W4 planı §2d (RCA→gövde tam döngü): A7 fiziksel kök neden
        etiketleri → ağırlık seti → ``optimizer.optimize_wing`` (mevcut
        gradyan motoru; ``impose_structural=True`` varsayılan — kütle
        geri-beslemesi + karar 16 max-G cezası) → ``optimizer.apply_optimized``
        sonucu. Zincir: RCA kanıtı → gradyan kanat bacağı → kutu onaylı
        tanım; ``evolve.apply_actions`` aksiyon katmanı kullanılmaz
        (optimizer yolunun mevcut kuralı — ``airframe.optimizer`` docstring).

        Ağırlık seti (``RCA_PHYSICAL_WEIGHTS``, plan.md §3 pinli adlar):
        ``heavy_shear_crash`` 1.00, ``approach_energy_excess`` 0.90,
        ``shear_energy_mgmt`` 0.80; etkin kütle ``min(1, Σw)``. Kanıt
        kütlesinin tüketimi bu dalda üç dürüst koldadır: (1) **kapı** —
        kütle 0 (boş/etkisiz/şekil-bozuk RCA) → eski stub sinyali BİREBİR
        fırlar (``_STUB_SIGNAL``; davranış değişmez kanıtı zorunlu ve
        mevcut: ``artifacts/a2_w4/empty_rca_equivalence.json``); (2)
        **mod** — kütle > 0 → yapısal mod (fiziksel etiketler yapısal ve
        kaldırma-marjı talebidir); (3) **bütçe** — ``budget_iters=None``
        iken etkin bütçe ``_RCA_BASE_BUDGET_ITERS·(1 + kütle)`` (kanıt
        ağırlığı arama derinliğini ölçekler; yön kutu + cezayla sabittir).
        Etiket frekansının çok-amaçlı J'ye ağırlıklandırılması Faz 3
        devamıdır (eski stub docstring'inin 3. madde anahattı; bu daldaki
        motor tek amaçlıdır). Kontrol etiketleri (``flare_speed_law``,
        ``lateral_energy_mgmt``) A5 yolundadır: tanınır, ağırlık taşımaz,
        ``rca_control``'de raporlanır; bilinmeyen etiketler için varsayım
        YOKTUR (``rca_unknown``'da raporlanır).

        Args:
            base_definition: Şema biçiminde baz gövde sözlüğü (önceki nesil
                şampiyonu ya da Gen 0 taban çizgisi); dolu-RCA yolunda
                **değiştirilmez**.
            rca_report: A7 kök neden raporu — ``{"physical": [...],
                "control": [...]}`` (``evaluate`` çıktısı), ``{"rca": {...}}``
                sarmalayıcısı ya da ``{"root_causes": [...]}`` düz listesi.
            budget_iters: Sabit bütçe zorlaması; ``None`` (varsayılan)
                ağırlık kütlelesiyle ölçeklenmiş bütçeyi kullanır.
            impose_structural: Yapısal/max-G ceza modu; varsayılan ``True``
                (W4 planı §2d pinli default).
            limit_box: Onay kutusu; ``None`` → ``DEFAULT_LIMIT_BOX`` (kutu
                nesiller arası sabittir — karar 15).

        Returns:
            ``RcaOptimizeResult``: ``apply`` (``ApplyOptimizedResult`` —
            plan §2d'nin "ApplyResult"ı), ``optimize`` (``OptimizeResult`` —
            J eğrisi/iyileşme kanıtı) ve RCA provenance'ı (ağırlıklar,
            kontrol/bilinmeyen etiketler, kütle, etkin bütçe).

        Raises:
            NotImplementedError: RCA gövde-kanıt taşımıyorsa (ağırlık
                kütlelesi 0) — eski stub sinyali birebir.
            TypeError: Dolu RCA yolunda tanım sözlük/tanım değilse ya da
                kutu ``LimitBox`` değilse (``optimize_wing``/``apply_optimized``).
            ValueError: ``budget_iters < 1`` zorlanmışsa.
            ImportError: AeroSandbox/casadi kurulu değilse (tembel import,
                Türkçe kurulum ipucuyla).
        """
        physical, control, unknown = _rca_labels(rca_report)
        weights = {label: RCA_PHYSICAL_WEIGHTS[label] for label in physical}
        mass = min(1.0, sum(weights.values()))
        if mass <= 0.0:
            # ESKİ SİNYAL (W4 planı §2d: boş RCA → davranış değişmez): tanım
            # bile doğrulanmaz — eski stub her girdide buradan geçiyordu.
            raise NotImplementedError(_STUB_SIGNAL)

        defn = _as_definition(base_definition, "base_definition")
        effective_budget = (
            budget_iters
            if budget_iters is not None
            else _RCA_BASE_BUDGET_ITERS + round(_RCA_BASE_BUDGET_ITERS * mass)
        )
        # Tembel import (çevrim kırıcı): optimizer bu modülden analyze_wing
        # import eder; modül düzeyinde import döngü kurardı (bkz. TYPE_CHECKING).
        from .optimizer import apply_optimized, optimize_wing

        result = optimize_wing(
            defn,
            effective_budget,
            limit_box=limit_box,
            impose_structural=impose_structural,
        )
        applied = apply_optimized(result, defn, limit_box=limit_box)
        return RcaOptimizeResult(
            definition=applied.definition,
            apply=applied,
            optimize=result,
            rca_weights=tuple(sorted(weights.items())),
            rca_control=tuple(sorted(control)),
            rca_unknown=tuple(sorted(unknown)),
            budget_iters=effective_budget,
            rca_mass=mass,
        )


def apply_limit_box(
    definition: dict[str, Any],
    box: LimitBox | None,
) -> dict[str, Any]:
    """Sözleşme sözlüğündeki geometriyi sabit limit kutusuna sıkıştırır.

    ``LimitBox.clamp`` ince sarmalayıcısıdır: hem düz (geometri alanları kök
    sözlükte) hem iç içe (``definition["geometry"]`` altında) yapıyı kabul
    eder ve girdiyle aynı yapıyı döndürür; girdi değiştirilmez.

    Args:
        definition: Şema biçiminde gövde sözlüğü (düz ya da iç içe).
        box: Uygulanacak kutu; ``None`` ise ``DEFAULT_LIMIT_BOX`` kullanılır
            (plan.md §2 karar 15: kutu nesiller arası sabittir).

    Returns:
        Geometrisi kutu sınırlarına sıkıştırılmış yeni sözlük.

    Examples:
        >>> apply_limit_box({"geometry": {"wingspan_m": 99.0}}, None)
        {'geometry': {'wingspan_m': 14.0}}
    """
    return (box if box is not None else DEFAULT_LIMIT_BOX).clamp(definition)
