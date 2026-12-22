"""JSBSim XML çıktı katmanı — A2 (Gövde / AeroSandbox).

plan.md §4 adım 1: gövde optimizasyonu biter, yeni uçak fiziği **JSBSim
XML'e aktarılır**; A4 (JSBSim Koşumcu) bu XML'i Tier-1 koşumlarında kullanır
(plan.md §14.1 A4 satırı).

**Faz 1 parametrik üretici (docs/jet_model_scan.md §5 madde 2):**
``export_f16_variant`` kurulu jsbsim paketinin **gerçek** ``f16.xml``
şablonunu (``locate_f16_xml``) ElementTree ile okur, ``AircraftDefinition``
değerlerini ``<metrics>``, ``<mass_balance>`` ve ``<ground_reactions>``
bloklarına patch'ler, motor/system bağımlılık dosyalarını kopyalayarak
*self-contained* bir model dizini üretir ve yanına ``reset00`` türevi
payload-taşıyıcı reset dosyası yazar. Patch dışındaki her şey (41 aero
fonksiyonu, FCS, tanklar, ataletler, ``STRUCTURE`` kontaklar) aynen
korunur. İniş takımı patch'i oran-ölçeklemedir: ``gear_height_m`` mutlak
yazılmaz, yalnız ``type="BOGEY"`` kontak z'leri Gen 0 ankrajlı çarpanla
ölçeklenir. ``verify_variant`` üretim sonrası self-check yapar (well-formed +
sha256 + patch kanıtı). Şablon katmanının ilk parçaları ``mass_balance_xml``
ve ``reset_payload_xml`` burada durur; ``jsbsim_model_name`` deterministik
model adı üretir. ``export_jsbsim_xml`` (sıfırdan ``fdm_config`` üretimi)
hâlâ Faz 1 stub'ıdır.

**Aero-scaling katmanı (``aero_scaling=True``, Faz 3 devamı):** stok f16'nın
41 aero tablosu sabit kalırsa geometri büyüyen varyant eski katsayılarla
uçar (gece bulgusu). Bu katman ``analyze_wing`` (gerçek VLM) ile yeni
geometrinin CL_α/CD0/k'sını ölçer ve **stok tabloları geometriyle
ölçekler**: (1) LIFT ekseninin α-eksenli tablolarının α düğüm noktaları
``CLα_new/CLα_stock`` oranının tersiyle yeniden örneklenir (değerler
korunur → yeni eğim VLM oranıyla hizalanır); (2) poları taşıyan ``CDDh``
tablosuna sabit CD0 ofseti + ``Δk·CL²`` düzeltmesi yazılır (indüklenmiş
dip, VLM k farkıyla hizalanır) ve α ekseni CL eğrisiyle eşlenmiş kalır.
Ölçek oranları manifest'e yazılır; ``CDmach`` (Mach etkisi) ve
konfigürasyon/rotary artık tabloları dokunulmadan korunur. Dürüst sınır:
41 tablonun tamamı VLM'le yeniden YAZILMAZ — poları taşıyan tablolar
GEOMETRİYLE ÖLÇEKLENİR; VLM yalın kanat olduğundan düzeltmeler referans
geometriye göre **fark** (delta) olarak uygulanır (sistematik solver
yanlılığı oranda sönümlenir). Üretim deterministiktir: aynı tanım + aynı
kwargs → birebir aynı baytlar.

**Motor itki kapısı (``engine_patch=True``, Faz 2 devamı):** stok varyantta
motor dosyası (``engine/F100-PW-229.xml``) aynen kopyalanır; bu kapı tanımın
itki kollarını **motor dosyasına yazar**: ``milthrust``/``maxthrust`` tek
çarpanla (``thrust_scale = engine.max_thrust_n / Gen0_129000_N``), ``tsfc``/
``atsfc`` ``sfc_scale`` ile, ``bypassratio`` ise tanımın ``engine.spool_tau_s``
değerinden ölçülmüş FGSpoolUp yasasıyla (aşağıda) çevrilerek. Yama metin-
düzeyi regex cerrahisidir (``_build_reset_text`` geleneği): biçimlendirme ve
yorumlar korunur, yalnız beş etiketin değeri değişir. Kimlik denetimi
sayısaldır: hesaplanan beş değer stok değerlere eşitse (Gen 0: ölçek 1,
``spool_tau_s``/``sfc_scale`` ``None``) dosya **bayt-bayt** korunur.
``export_engine_patch`` tek-başına motor dosyası üretir; ``export_f16_variant``
üretime entegre eder. Ölçülmüş JSBSim 1.3.3 spool yasası: N2'nin doğrusal
bandındaki (60%→95%) eğim ``r = 68/(BPR+3) %/s`` — stok F100 (BPR 0.4)
r = 20.0 %/s ölçüldü (FlightGear wiki'deki 90 sabiti ölçümle red edildi);
Gen 0 geçişi τ₀ = 35/20 = 1.75 sn, A4 koşumcusunun
``ENGINE_SPOOL_TAU_S = 1.8`` sn spool-down sabitiyle aynı ölçektedir.

**Doğrulanmış JSBSim 1.3.3 davranışları** (bu venv'deki pip tekerleği ile
deneysel olarak kanıtlandı, bkz. README "Parametrik JSBSim XML Üretimi"):

1. ``<pointmass>`` ağırlıkları ``emptywt``'ye **eklenir**: stok f16
   ``emptywt`` 17400 lb + 230 lb Pilot = 17630 lb ``inertia/weight-lbs``;
   Pilot satırı silinip yeniden yüklendiğinde 17400'e düşer. Bu nedenle
   ``mass_balance_xml`` boş gövde payını ``emptywt``'ye yazar ve CG düğümünü
   telafi eder (toplam daima sözleşme kütlesi, sonuç CG daima istenen CG).
2. IC/reset dosyasındaki ``<property>`` elemanı çalışma anında uygulanmaz
   (``load_ic`` başarılı döner ama değer sessizce yok sayılır) — payload
   değeri A3→A4 *veri taşıyıcısıdır*; A4 okuyup XML'i yeniden üretir.
3. Motor ve system dosyaları uçak XML'inin kendi ``engine/`` ve ``Systems/``
   alt dizinlerinden çözümlenir; boş root ile bile yüklenen self-contained
   dizin üretmek yeterli ve gereklidir.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import hashlib
import math
import re
import shutil
import string
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any
from xml.dom import minidom

from .conversion import F16_GEN0_SOURCE
from .definition import AircraftDefinition

__all__ = [
    "ENGINE_SFC_SCALE_BAND",
    "ENGINE_SPOOL_TAU_BAND_S",
    "ENGINE_THRUST_SCALE_BAND",
    "GEN0_SPOOL_TAU_S",
    "EnginePatchResult",
    "bypass_ratio_from_spool_tau",
    "export_engine_patch",
    "export_f16_variant",
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "locate_f16_xml",
    "locate_stock_engine_xml",
    "mass_balance_xml",
    "reset_payload_xml",
    "spool_tau_from_bypass_ratio",
    "verify_variant",
]
_ASCII_SAFE: frozenset[str] = frozenset(string.ascii_lowercase + string.digits)
# Model adında korunacak tek karakter kümesi: küçük harf ascii + rakam.

#: Birim çevirileri (tam tanımlar; JSBSim İngiliz birim dünyası ↔ sözleşme SI).
_KG_PER_LB: float = 1.0 / 0.45359237  # kg başına pound
_IN_PER_M: float = 1.0 / 0.0254  # metre başına inç
_FT_PER_M: float = 1.0 / 0.3048  # metre başına feet
_FT2_PER_M2: float = 1.0 / 0.09290304  # m² başına feet²
_M_PER_IN: float = 0.0254  # inç başına metre

#: Kaynak f16.xml'in stylesheet işlem-işlemi (serileştirmede elle geri eklenir;
#: ElementTree kök-öncesi PI'ları ayrıştıramaz).
_JSBSIM_XSL_PI: str = (
    '<?xml-stylesheet type="text/xsl" href="http://jsbsim.sourceforge.net/JSBSim.xsl"?>'
)

#: Reset dosyasında taşınan payload senaryo tohumu property'si (scan §4 Risk 2).
_PAYLOAD_PROPERTY: str = "airframe/payload-used-kg"

#: Gen 0 sözleşme CG kesri; XML CG konumunun ankraj noktası. Anlamı: kaynak
#: f16.xml'in CG x konumu (−193 in), Gen 0 sözleşmesinin ``cg_fraction``'ına
#: (0.31) karşılık gelir; kesir farkı, tanımın MAC'inde metre-longitud ofsetine
#: çevrilir (geri-pozitif yönde). Gen 0 tanımının dışa aktarımı böylece
#: kimlik işlemidir (Δ = 0 → kaynak CG aynen korunur).
_GEN0_CG_FRACTION: float = float(F16_GEN0_SOURCE["geometry"]["cg_fraction"])

#: Gen 0 sözleşme iniş takımı boyu (m); ``gear_height_m`` ölçeklesinin
#: ankrajı. Anlamı (``_GEN0_CG_FRACTION`` ile aynı ankraj kalıbı): kaynak
#: f16.xml'in takım kontak z derinlikleri, Gen 0 sözleşmesinin
#: ``gear_height_m``'ine (2.05 m) karşılık gelir; tanımın
#: ``gear_height_m / gen0`` oranı kontak z'lerine aynen uygulanır. Gen 0
#: tanımının dışa aktarımı böylece iniş takımında da kimlik işlemidir
#: (oran 1 → kaynak z aynen korunur).
_GEN0_GEAR_HEIGHT_M: float = float(F16_GEN0_SOURCE["geometry"]["gear_height_m"])

#: JSBSim kontak tipi ayrımı: ``BOGEY`` tekerlekli iniş takımı kontakıdır
#: (f16: NOSE_LG/LEFT_MLG/RIGHT_MLG; static_friction 0.8), ``STRUCTURE``
#: ise gövde/kanat ucu temas noktasıdır (friction 0.2) — kanıt: paket-içi
#: f16.xml ``<ground_reactions>`` bloğu. Ölçekleme yalnız BOGEY'e uygulanır.
_GEAR_CONTACT_TYPE: str = "BOGEY"

_MODEL_NAME_RE: re.Pattern[str] = re.compile(r"^[a-z][a-z0-9_-]*$")
# JSBSim model/dosya adı kabulü: küçük harf ile başlar; harf/rakam/_/- sürer.

# ---------------------------------------------------------------------------
# Aero-scaling katmanı (aero_scaling=True; Faz 3 devamı)
# ---------------------------------------------------------------------------

#: VLM analiz çalışma noktası: ``designer.analyze_wing`` varsayılanıyla aynı
#: (100 m/s ISA-SL); katsayılar boyutsuz olduğundan ölçek oranına etkisi
#: ikinci mertebedir (``designer`` notu).
_AERO_SCALING_VELOCITY_MPS: float = 100.0

#: Stok polar tablolarının iki-nokta uyum ankrajları (derece) — ``designer``
#: VLM'in iki AoA noktasıyla birebir aynıdır; böylece stok tablo fit'i ile
#: VLM fit'i aynı örneklem noktalarında karşılaştırılır.
_AERO_SCALING_ANCHORS_DEG: tuple[float, float] = (2.0, 6.0)

#: Poları taşıyan stok fonksiyon/tablo adları (paket-içi f16.xml'den kanıtlı):
#: ``CLDh`` toplam kaldırma ``CL(α, δe)`` yüzeyini, ``CDDh`` toplam sürüklenme
#: ``CD(α, δe)`` yüzeyini taşır; iki tablonun α ve δe ızgaraları birebir
#: aynıdır (CL↔CD eşleşmesi polar hizalamanın temelidir).
_AERO_CL_POLAR_FUNCTION: str = "aero/coefficient/CLDh"
_AERO_CD_POLAR_FUNCTION: str = "aero/coefficient/CDDh"
_AERO_ALPHA_VAR: str = "aero/alpha-rad"

#: VLM referans geometrisi: donmuş Gen 0 sözleşme çapası. Ölçek oranları
#: ``VLM(yeni geometri) / VLM(Gen 0 çapası)`` olarak alınır — aynı çözücü
#: iki tarafta olduğundan yalın-kanat solver'ının sistematik yanlılığı
#: oranda sönümlenir ve kalan fark saf GEOMETRİ etkisidir.
_AERO_REF_SOURCE: str = "F16_GEN0_SOURCE (donmuş Gen 0 sözleşme çapası)"

#: Yeniden-serileştirme basamakları: α düğüm noktaları kaynak biçimiyle 4
#: ondalık; CDDh değerleri ofset+k düzeltmesinin çözünürlüğü için 6 ondalık.
_AERO_KNOT_DIGITS: int = 4
_AERO_CD_VALUE_DIGITS: int = 6


def _find_function_table(root: ET.Element, function_name: str) -> ET.Element:
    """``<aerodynamics>`` içinde adıyla fonksiyonu bulur ve ilk ``<table>``'ını döndürür.

    Raises:
        ValueError: Aerodinamik bloğu ya da fonksiyon/tablosu yoksa (beklen-
            medik şablon; Türkçe mesaj).
    """
    aerodynamics = _require_node(root, "aerodynamics", "kaynak f16.xml")
    for function in aerodynamics.iter("function"):
        if (function.get("name") or "") == function_name:
            # <table>, fonksiyonun <product> altındadır (stok f16 düzeni):
            # descendant-arama gereklidir; yalnız direkt çocuk araması boşa düşer.
            table = function.find(".//table")
            if table is None:
                raise ValueError(f"{function_name}: <table> öğesi yok")
            return table
    raise ValueError(f"aerodynamics içinde fonksiyon bulunamadı: {function_name}")


def _parse_table_data(
    table: ET.Element, where: str
) -> tuple[tuple[float, ...] | None, list[tuple[float, tuple[float, ...]]]]:
    """``<tableData>`` metnini (kolon başlıkları, satırlar) ayrıştırır.

    Biçimler: 1D — her satır ``x y`` (kolon başlığı ``None``); 2D — ilk
    satır kolon başlıkları, sonraki satırlar ``satır_başlığı v₁ … v_N``.
    Satır uzunlukları homojen değilse beklenmedik şablon sayılır ve
    ``ValueError`` fırlatılır (sessiz veri kaybı yok).
    """
    table_data = table.find("tableData")
    if table_data is None:
        raise ValueError(f"{where}: <tableData> öğesi yok")
    lines = [
        line.strip() for line in (table_data.text or "").splitlines() if line.strip()
    ]
    if not lines:
        raise ValueError(f"{where}: <tableData> boş")
    token_rows = [line.split() for line in lines]
    try:
        numeric_rows = [[float(token) for token in row] for row in token_rows]
    except ValueError as exc:
        raise ValueError(f"{where}: tablo satırı sayısal değil ({exc})") from exc
    if all(len(row) == 2 for row in numeric_rows):
        return None, [(row[0], (row[1],)) for row in numeric_rows]
    header_len = len(numeric_rows[0])
    if header_len < 2 or any(len(row) != header_len + 1 for row in numeric_rows[1:]):
        raise ValueError(f"{where}: beklenmedik tablo satır düzeni")
    cols = tuple(numeric_rows[0])
    rows = [(row[0], tuple(row[1:])) for row in numeric_rows[1:]]
    return cols, rows


def _format_table_data(
    cols: tuple[float, ...] | None,
    rows: list[tuple[float, tuple[float, ...]]],
    *,
    value_digits: int,
) -> str:
    """``<tableData>`` metnini deterministik biçimde yeniden kurar.

    Satır düzeni ve girinti kaynağınkini izler (10 boşluk veri satırı, 8
    boşluk kapanış hizası); biçim sabit olduğundan aynı girdi her zaman
    aynı baytları üretir (determinizm).
    """
    knot = f"%.{_AERO_KNOT_DIGITS}f"
    lines: list[str] = []
    if cols is not None:
        lines.append(" " * 10 + " ".join(knot % c for c in cols))
    for header, values in rows:
        tokens = [knot % header, *(f"{value:.{value_digits}f}" for value in values)]
        lines.append(" " * 10 + " ".join(tokens))
    return "\n" + "\n".join(lines) + "\n" + " " * 8


def _interp_linear(xs: list[float], ys: list[float], x: float, where: str) -> float:
    """Sıralı düğüm noktaları arasında doğrusal enterpolasyon (kanıt: JSBSim).

    Args:
        xs: Artan düğüm noktaları.
        ys: Aynı uzunlukta değerler.
        x: Sorgu noktası; aralık dışında ``ValueError`` (sessiz kırpma yok).
        where: Hata mesajı bağlamı.
    """
    if not xs or len(xs) != len(ys):
        raise ValueError(f"{where}: enterpolasyon dizileri bozuk")
    if x < xs[0] or x > xs[-1]:
        raise ValueError(f"{where}: sorgu noktası tablo aralığı dışında: {x}")
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            span = xs[i + 1] - xs[i]
            if span <= 0.0:
                raise ValueError(f"{where}: düğüm noktaları artan değil")
            weight = (x - xs[i]) / span
            return ys[i] + weight * (ys[i + 1] - ys[i])
    return ys[-1]


def _stock_polar_fit(root: ET.Element) -> dict[str, Any]:
    """Stok f16 polarını (``CLDh``/``CDDh``, δe=0 kolonu) iki ankrajda fit'ler.

    ``designer._fit_two_points`` ile aynı yöntem (iki noktadan doğrusal CL–α
    ve parabolik CD–CL²), fakat veri kaynağı **stok tablodur**: ankraj
    açılarında δe=0 kolonu doğrusal enterpolasyonla okunur. Böylece stok
    modelin kendi CL_α/CD0/k'sı ölçeklilik hesabının taban çizgisi olur.

    Returns:
        ``cl_alpha_per_rad``, ``cd0``, ``k_induced`` ve ankraj ham değerleri.

    Raises:
        ValueError: Tablo/kolon beklenmedikse ya da dejenere polar fit ise.
    """
    lo_deg, hi_deg = _AERO_SCALING_ANCHORS_DEG
    lo_rad, hi_rad = math.radians(lo_deg), math.radians(hi_deg)
    cl_table = _find_function_table(root, _AERO_CL_POLAR_FUNCTION)
    cd_table = _find_function_table(root, _AERO_CD_POLAR_FUNCTION)
    cl_cols, cl_rows = _parse_table_data(
        cl_table, f"stok polar fit/{_AERO_CL_POLAR_FUNCTION}"
    )
    cd_cols, cd_rows = _parse_table_data(
        cd_table, f"stok polar fit/{_AERO_CD_POLAR_FUNCTION}"
    )
    if cl_cols is None or cd_cols is None:
        raise ValueError(
            "stok polar fit: CLDh/CDDh iki-boyutlu (α × δe) tablolar olmalı"
        )
    elevator_idx = _zero_column_index(cl_cols, "stok polar fit/CLDh δe kolonu")
    if cd_cols[elevator_idx] != 0.0:
        raise ValueError("stok polar fit: CDDh/CLDh δe ızgaraları uyuşmuyor")

    cl_alphas = [header for header, _ in cl_rows]
    cd_alphas = [header for header, _ in cd_rows]
    cl_at = [
        _interp_linear(
            cl_alphas, [values[elevator_idx] for _, values in cl_rows], alpha,
            "stok polar fit/CLDh",
        )
        for alpha in (lo_rad, hi_rad)
    ]
    cd_at = [
        _interp_linear(
            cd_alphas, [values[elevator_idx] for _, values in cd_rows], alpha,
            "stok polar fit/CDDh",
        )
        for alpha in (lo_rad, hi_rad)
    ]
    cl_lo, cl_hi = cl_at
    cd_lo, cd_hi = cd_at
    denom = cl_hi**2 - cl_lo**2
    if abs(denom) < 1e-9:
        raise ValueError("stok polar fit: ankraj CL değerleri dejenere")
    k_induced = (cd_hi - cd_lo) / denom
    cl_alpha_per_deg = (cl_hi - cl_lo) / (hi_deg - lo_deg)
    return {
        "cl_alpha_per_rad": cl_alpha_per_deg * 180.0 / math.pi,
        "cd0": cd_lo - k_induced * cl_lo**2,
        "k_induced": k_induced,
        "anchors_deg": [lo_deg, hi_deg],
        "cl_anchors": [cl_lo, cl_hi],
        "cd_anchors": [cd_lo, cd_hi],
        "cl_table": _AERO_CL_POLAR_FUNCTION,
        "cd_table": _AERO_CD_POLAR_FUNCTION,
        "elevator_column_rad": cl_cols[elevator_idx],
    }


def _zero_column_index(cols: tuple[float, ...], where: str) -> int:
    """δe=0 kolonunun indeksini bulur (stok ızgarada birebir 0.0000 var)."""
    for idx, value in enumerate(cols):
        if value == 0.0:
            return idx
    raise ValueError(f"{where}: sıfır kolonu bulunamadı")


def _lift_alpha_tables(root: ET.Element) -> list[tuple[str, ET.Element]]:
    """LIFT ekseninde α-eksenli tabloları (fonksiyon adıyla) listeler.

    Kapsam: toplam kaldırma eğrisini taşıyan/α ile haritalanan LIFT tabloları
    (``CLDh`` + LEF/speedbrake artıkları + rotary CL türevleri). DRAG/SIDE/
    ROLL/PITCH/YAW eksenleri, ``CDmach`` (Mach etkisi) ve FCS dışarıdadır.
    """
    aerodynamics = _require_node(root, "aerodynamics", "kaynak f16.xml")
    lift_axis = next(
        (
            axis
            for axis in aerodynamics.findall("axis")
            if (axis.get("name") or "") == "LIFT"
        ),
        None,
    )
    if lift_axis is None:
        raise ValueError("aerodynamics: LIFT ekseni bulunamadı")
    found: list[tuple[str, ET.Element]] = []
    for function in lift_axis.findall("function"):
        table = function.find(".//table")
        if table is None:
            continue  # sabit <value> fonksiyonları (ör. CLDflaps) tablosuzdur
        if not any(
            (var.text or "").strip() == _AERO_ALPHA_VAR
            for var in table.findall("independentVar")
        ):
            continue
        found.append((function.get("name") or "?", table))
    if not found:
        raise ValueError("aerodynamics/LIFT: α-eksenli tablo bulunamadı")
    return found


_WING_FIT_CACHE: dict[tuple[float, float, float, float], tuple[float, float, float]] = {}
#: ``analyze_wing`` fit önbelleği: (açıklık, alan, süpürme, hız) → (CLα, CD0, k).
#: Aynı geometri (ör. Gen 0 çapası) tekrar tekrar VLM koşturmaz; morph genleri
#: ayrı önbellekli NeuralFoil/VLM hesabından gelir.


def _wing_fit(
    definition: AircraftDefinition | dict[str, Any], velocity_mps: float
) -> tuple[float, float, float]:
    """``designer.analyze_wing`` çekirdek fit'i (CLα, CD0, k) — geometri önbellekli."""
    # Fonksiyon-düzeyi import: designer → evolve → xml_export zinciri
    # döngüsel import üretir; xml_export'un modül düzeyinde designer
    # importu YASAKTIR (ayrıca aerosandbox yalnız çağrı anında yüklenir).
    from .designer import analyze_wing

    geometry = (
        definition.geometry if isinstance(definition, AircraftDefinition) else definition["geometry"]
    )
    if isinstance(geometry, dict):
        key = (
            float(geometry["wingspan_m"]),
            float(geometry["wing_area_m2"]),
            float(geometry["sweep_deg"]),
            float(velocity_mps),
        )
    else:
        key = (
            float(geometry.wingspan_m),
            float(geometry.wing_area_m2),
            float(geometry.sweep_deg),
            float(velocity_mps),
        )
    cached = _WING_FIT_CACHE.get(key)
    if cached is None:
        analysis = analyze_wing(definition, velocity_mps=velocity_mps)
        cached = (
            float(analysis["cl_alpha_per_rad"]),
            float(analysis["cd0"]),
            float(analysis["k_induced"]),
        )
        _WING_FIT_CACHE[key] = cached
    return cached


def _finite_round(value: Any, digits: int) -> float | None:
    """Sonlu sayıyı ``digits`` ondalığa yuvarlar; sonlu değilse ``None`` (JSON güvenli)."""
    if isinstance(value, bool):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    rounded = round(number, digits)
    return 0.0 if rounded == 0.0 else rounded


def _round_manifest(value: Any, digits: int) -> Any:
    """İç içe sözlük/listelerde sonlu sayıları sabit ondalığa yuvarlar (deterministik manifest)."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return _finite_round(value, digits)
    if isinstance(value, dict):
        return {str(key): _round_manifest(item, digits) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_round_manifest(item, digits) for item in value]
    return value


def _morph_manifest_block(
    definition: AircraftDefinition, cl_alpha_geometry_new_rad: float
) -> tuple[dict[str, Any], dict[str, float]]:
    """Morfoloji genlerinin aero etkisini gerçek hesapla çıkarır (manifest + deltalar).

    Gerçek kaynaklar (``airframe.morphology``; önbellekli):

    * **NeuralFoil** (profil): kamber/kalınlık → ``ΔCD0``, ``ΔCL0``, ``ΔCLmax``
      (NACA 0012 tabanına göre aynı Re/Mach).
    * **VLM** (yalın kanat, planform-profili NACA 0012): taper/uç burulma →
      ``CLα`` oranı, sıfır-kaldırma açısı kayması ``Δα0``, ``Δk``, ``ΔCDi``.

    Uygulanacak (ham) deltalar:

    * ``cl_alpha_ratio``: planform VLM oranı (geometri oranına çarpan).
    * ``cd0_offset``: NeuralFoil ``ΔCD0`` (stok VLM CD0 farkına eklenir).
    * ``k_correction``: VLM ``Δk`` (stok indüklenmiş eğim farkına eklenir).
    * ``alpha_axis_shift_rad``: ``Δα0_VLM + (−ΔCL0_NF / CLα_toplam)`` —
      burulma (washout → pozitif) + kamber (pozitif CL0 → negatif) kayması;
      LIFT/CDDh α düğümlerine toplam kaydırma olarak eklenir.

    Dönüş: ``(manifest bloğu, ham uygulama deltaları)``.
    """
    from .morphology import (
        BASE_GENES,
        CL_TARGET,
        MorphGenes,
        genes_to_plain,
        morph_aero_effects,
    )

    if definition.morph_genes is None:  # pragma: no cover — çağıran kapılı
        raise ValueError("_morph_manifest_block: definition.morph_genes None")
    genes = MorphGenes(**definition.morph_genes)
    effects = morph_aero_effects(definition.geometry, genes, cl_target=CL_TARGET)
    cl_alpha_morph_ratio = float(effects["cl_alpha_ratio"])
    cl_alpha_total_new = float(cl_alpha_geometry_new_rad) * cl_alpha_morph_ratio
    if not math.isfinite(cl_alpha_total_new) or cl_alpha_total_new <= 0.0:
        raise ValueError(
            f"aero-scaling/morph: toplam CL_α pozitif/sonlu olmalı: {cl_alpha_total_new}"
        )
    delta_cl0 = float(effects["delta_cl0"])
    # Pozitif kamber CL0'ı artırır → sıfır-kaldırma açısı negatife kayar.
    alpha0_camber_rad = -delta_cl0 / cl_alpha_total_new
    alpha_axis_shift_rad = float(effects["alpha0_shift_rad"]) + alpha0_camber_rad
    if not math.isfinite(alpha_axis_shift_rad):
        raise ValueError(f"aero-scaling/morph: α kayması sonlu değil: {alpha_axis_shift_rad}")
    airfoil = effects["airfoil"]
    planform = effects["planform"]
    block: dict[str, Any] = {
        "genes": _round_manifest(genes_to_plain(genes), 6),
        "airfoil_name": genes.airfoil_name,
        "baseline": "BASE_GENES (NACA 0012, dikdörtgen kanat, uç burulma 0)",
        "before": {
            "genes": _round_manifest(genes_to_plain(BASE_GENES), 6),
            "neuralfoil": _round_manifest(airfoil["before"], 7),
            "vlm_planform": _round_manifest(planform["before"], 7),
        },
        "after": {
            "genes": _round_manifest(genes_to_plain(genes), 6),
            "neuralfoil": _round_manifest(airfoil["after"], 7),
            "vlm_planform": _round_manifest(planform["after"], 7),
        },
        "delta": {
            "cd0_neuralfoil": _finite_round(effects["delta_cd0"], 8),
            "cl0_neuralfoil": _finite_round(delta_cl0, 8),
            "cl_max_neuralfoil": _finite_round(effects["delta_cl_max"], 8),
            "cl_alpha_ratio_vlm": _finite_round(cl_alpha_morph_ratio, 8),
            "alpha0_shift_deg_vlm": _finite_round(planform["alpha0_shift_deg"], 6),
            "k_induced_vlm": _finite_round(effects["delta_k_induced"], 8),
            "cdi_trim_vlm": _finite_round(effects["delta_cdi_trim"], 8),
            "cm0_vlm": _finite_round(effects["delta_cm0"], 7),
            "camber_alpha0_shift_deg": _finite_round(math.degrees(alpha0_camber_rad), 6),
            "alpha_axis_shift_rad": _finite_round(alpha_axis_shift_rad, 8),
            "alpha_axis_shift_deg": _finite_round(math.degrees(alpha_axis_shift_rad), 6),
        },
        "applied": {
            "cl_alpha_ratio_morph": _finite_round(cl_alpha_morph_ratio, 8),
            "cd0_offset_morph": _finite_round(effects["delta_cd0"], 8),
            "k_correction_morph": _finite_round(effects["delta_k_induced"], 8),
            "alpha_axis_shift_rad": _finite_round(alpha_axis_shift_rad, 8),
        },
        "method": (
            "NeuralFoil (kamber/kalınlık → ΔCD0/ΔCL0/ΔCLmax) + AeroSandbox VLM "
            "yalın kanat (taper/burulma → CLα oranı, Δα0, Δk, ΔCDi); taban BASE_GENES"
        ),
        "notes": [
            "ΔCD0 NeuralFoil profil ölçümüdür; stok VLM CD0 farkına eklenir",
            "Δk VLM polar fit farkıdır; CDDh'ye Δk·CL² olarak yazılır",
            (
                "Δα0 = VLM burulma kayması + kamber CL0 kayması (−ΔCL0/CLα); "
                "LIFT ve CDDh α düğümlerine toplam kaydırma olarak eklenir"
            ),
            "dürüst sınır: VLM yalın kanat (gövde/kuyruk yok), NeuralFoil 2B profil",
        ],
    }
    applied: dict[str, float] = {
        "cl_alpha_ratio": cl_alpha_morph_ratio,
        "cd0_offset": float(effects["delta_cd0"]),
        "k_correction": float(effects["delta_k_induced"]),
        "alpha_axis_shift_rad": float(alpha_axis_shift_rad),
    }
    return block, applied


def _patch_aero_scaling(
    root: ET.Element, definition: AircraftDefinition
) -> dict[str, Any]:
    """Stok f16 aero tablolarını VLM ölçümleriyle geometrik ölçekler.

    Zincir: ``analyze_wing`` (gerçek VLM) yeni geometri + Gen 0 çapa
    geometrisi için koşturulur → oranlar/deltalar çıkarılır → stok tablolar
    düzeltilir:

    1. **LIFT α ekseni:** α-eksenli LIFT tablolarının düğüm noktaları
       ``α × (CLα_stock/CLα_new)`` ile yeniden örneklenir (değerler
       korunur) — tablo artık ``CL_new(α) = CL_stock(α·CLα_new/CLα_stock)``
       okur ve yeni eğim VLM oranıyla hizalanır.
    2. **CD polar hizalaması:** ``CDDh``'nin α ekseni aynı çarpanla
       yeniden örneklenir (CL↔CD eşleniği korunur), her hücreye
       ``ΔCD0`` sabit ofseti ve ``Δk·CL_pair²`` düzeltmesi yazılır
       (``CL_pair`` aynı ızgara noktasındaki stok CL'dir) — böylece model
       polarının (CD0, k) katsayıları VLM farkıyla hizalanır (indüklenmiş
       dip VLM k'siyle taşınır).
    3. **Korunanlar:** ``CDmach`` (Mach etkisi), konfigürasyon artıkları
       (``CDDlef``/``CDDsb``/``CDgear``/flap sabiti), rotary DRAG türevleri
       (``CDq``/``CDq_Dlef``), LIFT dışı eksenler, FCS, tanklar, ataletler.

    **Morfoloji geri beslemesi (``definition.morph_genes`` doluysa):** yukarıdaki
    geometri ölçeklemesine ek olarak NeuralFoil (kamber/kalınlık → ΔCD0, ΔCL0,
    ΔCLmax) ve VLM (taper/burulma → CLα oranı, Δα0, Δk, ΔCDi) deltaları eklenir:
    ``cl_alpha_ratio`` çarpılır, ``cd0_offset``/``k_correction`` toplanır ve α
    düğümleri ``α × (1/cl_alpha_ratio) + Δα0`` ile kaydırılır. ``morph_genes``
    ``None`` ise bu dal hiç çalışmaz — mevcut davranış (kimlik kısa devresi
    dâhil) bayt-bayt aynıdır.

    Katsayılar manifest'e (rapora) tam sayılarla yazılır; ``CL_pair`` eş
    tablosundan gelmezse beklenmedik şablon ``ValueError`` ile yalanlanır.

    Raises:
        ImportError: AeroSandbox kurulu değilse (``analyze_wing`` tembel
            import; ``pip install -e '.[sim]'`` ipucuyla).
        ValueError: Beklenmedik stok şablonu ya da dejenere ölçek oranı.
    """
    cl_alpha_new, cd0_new, k_new = _wing_fit(definition, _AERO_SCALING_VELOCITY_MPS)
    cl_alpha_ref, cd0_ref, k_ref = _wing_fit(F16_GEN0_SOURCE, _AERO_SCALING_VELOCITY_MPS)
    if not (math.isfinite(cl_alpha_new) and math.isfinite(cl_alpha_ref)):
        raise ValueError("aero-scaling: VLM CL_α sonluluk dışı")
    if cl_alpha_ref <= 0.0 or cl_alpha_new <= 0.0:
        raise ValueError(
            f"aero-scaling: CL_α pozitif olmalı (yeni={cl_alpha_new}, "
            f"referans={cl_alpha_ref})"
        )
    cl_alpha_ratio = cl_alpha_new / cl_alpha_ref
    cd0_offset = cd0_new - cd0_ref
    k_correction = k_new - k_ref
    alpha_axis_shift_rad = 0.0
    morph_block: dict[str, Any] | None = None
    if definition.morph_genes is not None:
        morph_block, morph_applied = _morph_manifest_block(definition, cl_alpha_new)
        cl_alpha_ratio *= morph_applied["cl_alpha_ratio"]
        cd0_offset += morph_applied["cd0_offset"]
        k_correction += morph_applied["k_correction"]
        alpha_axis_shift_rad = morph_applied["alpha_axis_shift_rad"]
        if cl_alpha_ratio <= 0.0 or not math.isfinite(cl_alpha_ratio):
            raise ValueError(f"aero-scaling: morph sonrası CL_α oranı geçersiz: {cl_alpha_ratio}")
    alpha_axis_multiplier = 1.0 / cl_alpha_ratio

    stock_fit = _stock_polar_fit(root)

    # Kimlik kısa devresi: tanım Gen 0 çapasıyla aynıysa oran/deltalar 0'a
    # çöker; tablolara DOKUNULMAZ (birebir kimlik dışa aktarımı — yeniden
    # biçimlendirme bile yapılmaz, bayt düzeyinde plain-export ile eşittir).
    if (
        abs(cl_alpha_ratio - 1.0) <= 1e-12
        and abs(cd0_offset) <= 1e-12
        and abs(k_correction) <= 1e-12
        and abs(alpha_axis_shift_rad) <= 1e-12
    ):
        identity: dict[str, Any] = {
            "enabled": True,
            "identity": True,
            "velocity_mps": _AERO_SCALING_VELOCITY_MPS,
            "anchors_deg": list(_AERO_SCALING_ANCHORS_DEG),
            "reference_source": _AERO_REF_SOURCE,
            "vlm_new": {
                "cl_alpha_per_rad": cl_alpha_new,
                "cd0": cd0_new,
                "k_induced": k_new,
            },
            "vlm_reference": {
                "cl_alpha_per_rad": cl_alpha_ref,
                "cd0": cd0_ref,
                "k_induced": k_ref,
            },
            "stock_table_fit": stock_fit,
            "scale_factors": {
                "cl_alpha_ratio": cl_alpha_ratio,
                "alpha_axis_multiplier": alpha_axis_multiplier,
                "cd0_offset": cd0_offset,
                "k_correction": k_correction,
            },
            "tables": [],
            "kept": ["tüm tablolar (kimlik: tanım Gen 0 çapası; ölçek 1, delta 0)"],
            "notes": [
                (
                    "kimlik dışa aktarımı: geometri Gen 0 çapası — VLM "
                    "oranı/deltaları 1/0'a çöktü, aero tabloları kaynak "
                    "hâliyle korundu"
                ),
                (
                    "determinizm: aynı tanım + aynı kwargs → birebir aynı "
                    "baytlar"
                ),
            ],
        }
        if morph_block is not None:
            identity["scale_factors"]["alpha_axis_shift_rad"] = alpha_axis_shift_rad
            identity["morph_genes"] = morph_block
            identity["notes"].append(
                "morph_genes taban (BASE_GENES) değerlerinde: morph deltaları "
                "0'a çöktü, tablolara dokunulmadı"
            )
        return identity

    cl_cols, cl_rows = _parse_table_data(
        _find_function_table(root, _AERO_CL_POLAR_FUNCTION),
        f"aero-scaling/{_AERO_CL_POLAR_FUNCTION}",
    )
    elevator_idx = _zero_column_index(cl_cols or (), "aero-scaling/CLDh δe kolonu")

    table_records: list[dict[str, Any]] = []

    def _scale_rows(
        rows: list[tuple[float, tuple[float, ...]]],
    ) -> list[tuple[float, tuple[float, ...]]]:
        """α düğüm noktalarını ölçekler (+morph α kayması) ve benzersizliği denetler."""
        scaled = [
            (header * alpha_axis_multiplier + alpha_axis_shift_rad, values)
            for header, values in rows
        ]
        headers = [round(header, _AERO_KNOT_DIGITS) for header, _ in scaled]
        if any(b <= a for a, b in pairwise(headers)):
            raise ValueError(
                f"aero-scaling: ölçekli α düğüm noktaları benzersiz/artan değil "
                f"(çarpan {alpha_axis_multiplier:.6g})"
            )
        return scaled

    def _record(
        name: str,
        rows: list[tuple[float, tuple[float, ...]]],
        scaled: list[tuple[float, tuple[float, ...]]],
        columns: int | None,
        values_modified: bool,
        sample: dict[str, Any] | None,
    ) -> None:
        table_records.append(
            {
                "function": name,
                "rows": len(rows),
                "columns": columns,
                "alpha_axis_multiplier": alpha_axis_multiplier,
                "values_modified": values_modified,
                "alpha_first": {
                    "old": rows[0][0],
                    "new": round(scaled[0][0], _AERO_KNOT_DIGITS),
                },
                "alpha_last": {
                    "old": rows[-1][0],
                    "new": round(scaled[-1][0], _AERO_KNOT_DIGITS),
                },
                "value_sample": sample,
            }
        )

    for name, table in _lift_alpha_tables(root):
        cols, rows = _parse_table_data(table, f"aero-scaling/{name}")
        scaled = _scale_rows(rows)
        table.find("tableData").text = _format_table_data(
            cols, scaled, value_digits=_AERO_KNOT_DIGITS
        )
        _record(name, rows, scaled, len(cols) if cols is not None else None, False, None)

    cd_table = _find_function_table(root, _AERO_CD_POLAR_FUNCTION)
    cd_cols, cd_rows = _parse_table_data(cd_table, f"aero-scaling/{_AERO_CD_POLAR_FUNCTION}")
    if cd_cols is None or cl_cols is None:
        raise ValueError("aero-scaling: CDDh iki-boyutlu (α × δe) tablo olmalı")
    if len(cd_rows) != len(cl_rows) or cd_cols != cl_cols:
        raise ValueError(
            "aero-scaling: CDDh/CLDh ızgaraları uyuşmuyor (CL↔CD eşleniği yok)"
        )
    cd_scaled: list[tuple[float, tuple[float, ...]]] = []
    cd_samples: dict[str, Any] | None = None
    mid_index = len(cd_rows) // 2
    for row_index, ((header, values), (cl_header, cl_values)) in enumerate(
        zip(cd_rows, cl_rows)
    ):
        if abs(header - cl_header) > 1e-9:
            raise ValueError(
                f"aero-scaling: CDDh/CLDh α düğümleri uyuşmuyor (satır {row_index})"
            )
        corrected = tuple(
            value + cd0_offset + k_correction * cl_values[col] ** 2
            for col, value in enumerate(values)
        )
        cd_scaled.append((header * alpha_axis_multiplier + alpha_axis_shift_rad, corrected))
        if row_index == mid_index:
            cd_samples = {
                "row_index": mid_index,
                "column_index": elevator_idx,
                "row_alpha_old": header,
                "column_elevator_rad": cd_cols[elevator_idx],
                "old": values[elevator_idx],
                "new": round(corrected[elevator_idx], _AERO_CD_VALUE_DIGITS),
            }
    scaled_headers = [round(header, _AERO_KNOT_DIGITS) for header, _ in cd_scaled]
    if any(b <= a for a, b in pairwise(scaled_headers)):
        raise ValueError("aero-scaling: ölçekli CDDh α düğümleri artan değil")
    cd_table.find("tableData").text = _format_table_data(
        cd_cols, cd_scaled, value_digits=_AERO_CD_VALUE_DIGITS
    )
    _record(
        _AERO_CD_POLAR_FUNCTION,
        cd_rows,
        cd_scaled,
        len(cd_cols),
        True,
        cd_samples,
    )

    scale_factors: dict[str, float] = {
        "cl_alpha_ratio": cl_alpha_ratio,
        "alpha_axis_multiplier": alpha_axis_multiplier,
        "cd0_offset": cd0_offset,
        "k_correction": k_correction,
    }
    notes: list[str] = [
        (
            "Faz 3 devam notu: 41 aero fonksiyonunun tamamı VLM'le "
            "yeniden yazılmaz — LIFT α-eksenli tablolar ve polar tablo "
            "(CDDh) GEOMETRİYLE ölçeklenir; kalan tablolar korunur"
        ),
        (
            "dürüst sınır: VLM yalın kanattır; düzeltmeler Gen 0 çapa "
            "geometrisine göre FARK (delta) olarak uygulanır — sistematik "
            "solver yanlılığı oranda sönümlenir"
        ),
        (
            "determinizm: aynı tanım + aynı kwargs → birebir aynı baytlar "
            "(VLM deterministiktir; biçim sabit, zaman ölçümleri XML'e "
            "yazılmaz)"
        ),
    ]
    result: dict[str, Any] = {
        "enabled": True,
        "velocity_mps": _AERO_SCALING_VELOCITY_MPS,
        "anchors_deg": list(_AERO_SCALING_ANCHORS_DEG),
        "reference_source": _AERO_REF_SOURCE,
        "vlm_new": {
            "cl_alpha_per_rad": cl_alpha_new,
            "cd0": cd0_new,
            "k_induced": k_new,
        },
        "vlm_reference": {
            "cl_alpha_per_rad": cl_alpha_ref,
            "cd0": cd0_ref,
            "k_induced": k_ref,
        },
        "stock_table_fit": stock_fit,
        "scale_factors": scale_factors,
        "tables": table_records,
        "kept": [
            "CDmach (Mach etkisi korunur)",
            "konfigürasyon artıkları: CDDlef/CDDsb/CDgear/CLDflaps sabiti",
            "rotary türevler: CDq/CDq_Dlef",
            "LIFT dışı eksenler (SIDE/ROLL/PITCH/YAW), FCS, tanklar, ataletler",
        ],
        "notes": notes,
    }
    if morph_block is not None:
        scale_factors["alpha_axis_shift_rad"] = alpha_axis_shift_rad
        result["morph_genes"] = morph_block
        notes.append(
            "morph_genes aktif: NeuralFoil profil deltaları (ΔCD0/ΔCL0/ΔCLmax) + "
            "VLM planform deltaları (CLα oranı, Δα0, Δk) aero tablolara işlendi; "
            "α düğümleri ×mult + Δα0 kaydırıldı; ayrıntı 'morph_genes' bloğunda"
        )
    return result


def export_jsbsim_xml(definition: dict[str, Any], out_path: str | Path) -> None:
    """Gövde tanımını JSBSim aircraft XML dosyasına yazar.

    plan.md §11 Faz 1'de etkinleşir; bugün ``NotImplementedError`` fırlatır.
    Hedef JSBSim yapı anahattı (``fdm_config`` kök öğesi):

    - ``<metrics>``: ``wingspan_m`` → ``wingspan``, ``wing_area_m2`` →
      ``wingarea``, kord/iç stratı ve iniş takımı konumları (``gear_height_m``
      ile); AeroSandbox mesh'inden türetilen referans geometri.
    - ``<aerodynamics>``: eksen bazlı (lift/lateral/drag/side) türev ve tablo
      kümesi; AeroSandbox aero modelinin katsayıları buraya serileştirilir
      (CL_alpha, CD0, e, ok açısına bağlı yan kuvvet türevleri...).
    - ``<flight_control>``: kanatçık/rotter/elevatör/zayi kanalları;
      ``control_surface_scale`` etkin yüzey sınırlarını ölçekler.
    - ``<propulsion>``: ``engine.type``/``count``/``max_thrust_n`` karşılığı
      turbofan/turbojet/piston motor + thruster tanımı.

    Sıfırdan üretim istenmiyorsa **kullanımdaki yol** ``export_f16_variant``
    fonksiyonudur: gerçek f16 şablonunu patch'leyip korumalı varyant üretir.

    Args:
        definition: ``aircraft_def.schema.json`` biçiminde gövde sözlüğü.
        out_path: Yazılacak XML dosyası (ör. ``artifacts/gen_000/aircraft.xml``).

    Raises:
        NotImplementedError: Faz 1'e kadar stub.
    """
    raise NotImplementedError("Faz 1'de etkinleşir: JSBSim aircraft XML üretimi")


def jsbsim_model_name(definition: dict[str, Any]) -> str:
    """``aircraft_id`` değerinden temiz bir JSBSim model adı üretir.

    Kurallar: küçük harf, yalnızca ascii harf/rakam/alt çizgi; ascii olmayan
    ve noktalama karakterleri alt çizgiye dönüşür; ardışık alt çizgiler tek
    alt çizgiye iner; baş/son alt çizgiler kırpılır; rakamla başlıyorsa
    ``aircraft_`` öneki eklenir.

    Args:
        definition: ``aircraft_id`` alanı içeren gövde sözlüğü.

    Returns:
        JSBSim model adı (aynı ``aircraft_id`` her zaman aynı adı üretir).

    Raises:
        KeyError: ``aircraft_id`` alanı yoksa.
        ValueError: ``aircraft_id`` model adına dönüştürülemeyecek kadar
            zayıfsa (ör. yalnızca simge içeriyorsa).
    """
    try:
        raw = definition["aircraft_id"]
    except KeyError as exc:
        raise KeyError(
            "definition sözlüğünde 'aircraft_id' alanı yok "
            "(contracts/schemas/aircraft_def.schema.json zorunlu alan)"
        ) from exc
    cleaned: list[str] = []
    pending_underscore = False
    for char in str(raw).lower():
        if char in _ASCII_SAFE:
            if pending_underscore and cleaned:
                cleaned.append("_")
            pending_underscore = False
            cleaned.append(char)
        elif cleaned:
            pending_underscore = True
    name = "".join(cleaned)
    if not name:
        raise ValueError(f"aircraft_id JSBSim model adına dönüştürülemedi: {raw!r}")
    if name[0].isdigit():
        name = f"aircraft_{name}"
    return name


def mass_balance_xml(
    empty_mass_kg: float,
    cg_x_m: float,
    inertia_ixx: float,
    inertia_iyy: float,
    inertia_izz: float,
    inertia_ixz: float,
    *,
    cg_y_m: float = 0.0,
    cg_z_m: float = 0.0,
    avionics_mass_kg: float = 0.0,
    avionics_station_m: float = 0.0,
    payload_mass_kg: float = 0.0,
    payload_station_m: float = 0.0,
) -> str:
    """JSBSim ``<mass_balance>`` bloğu şablonu üretir (parametrik XML üretici).

    plan.md §11 Faz 1 madde 2 ve docs/jet_model_scan.md §4 Risk 2: kütle
    modeli sabit noktalı olduğu için f16 tabanlı uçaklarda boş kütle
    ``emptywt`` düğümü + nokta-kütle satırlarıyla ifade edilir: **boş gövde
    payı + aviyonik paketi + (isteğe bağlı) payload**.

    **JSBSim semantiği (1.3.3'te deneysel olarak doğrulandı):** JSBSim
    nokta-kütle ağırlıklarını ``emptywt``'ye **EKLER** — stok f16:
    ``emptywt`` 17400 lb + 230 lb Pilot = 17630 lb ``inertia/weight-lbs``.
    Bu nedenle şablon şöyle kurulur:

    * ``emptywt`` = ``empty_mass_kg − avionics − payload`` (yalnız boş gövde
      payı; pozitif olmalı),
    * aviyonik/payload satırları kalan payı nokta-kütle olarak taşır;
      ``emptywt + Σ pointmass = empty_mass_kg`` daima sağlanır,
    * CG düğüm konumu **telafi edilir**: nokta-kütler CG'den ileri
      istasyonlarda durduğu için düğüm konumu geriye itilir ve bileşke CG
      tam ``cg_x_m``'de kalır (m = M·p_hedef − Σ mᵢ·pᵢ denklemi).

    Atalet değerleri **zorunlu argümandır**: f16.xml'den kesin değerler
    buraya GÖMÜLMEZ; ``export_f16_variant`` kaynak XML'deki ataletleri
    aynen korur (kütle-oranı ölçeklemesi Faz 2). f16'da ``ixz ≠ 0`` çapraz
    atalet vardır; bu nedenle ``inertia_ixz`` zorunludur.

    Birimler JSBSim birim öznitelikleriyle açıkça SI verilir (``KG``, ``M``,
    ``KG*M2``). İstasyonlar ``ConversionSpec`` ile aynı sözleşmededir:
    nominal CG'den **ileri-pozitif** metre; JSBSim yapısal x ekseni
    geriye-pozitif olduğundan çeviri ``x = cg_x_m − station``'dır.

    Args:
        empty_mass_kg: Dönüştürülmüş toplam boş kütle (kg; > 0).
        cg_x_m: CG'nin yapısal x konumu (m; burundan geriye-pozitif).
        inertia_ixx: Eksen ataleti Ixx (kg·m²; > 0).
        inertia_iyy: Eksen ataleti Iyy (kg·m²; > 0).
        inertia_izz: Eksen ataleti Izz (kg·m²; > 0).
        inertia_ixz: Çapraz atalet Ixz (kg·m²; işareti korunur).
        cg_y_m: CG'nin y konumu (m; varsayılan 0.0).
        cg_z_m: CG'nin z konumu (m; varsayılan 0.0).
        avionics_mass_kg: Aviyonik paket pointmass'ı (kg; ≥ 0; 0 ise yazılmaz).
        avionics_station_m: Aviyonik paketin CG'den ileri ofseti (m).
        payload_mass_kg: Payload pointmass'ı (kg; ≥ 0; 0 ise satır yazılmaz).
        payload_station_m: Payload'un CG'den ileri ofseti (m).

    Returns:
        Girintili ``<mass_balance>`` XML bloğu (sonunda satır sonu ile).

    Raises:
        ValueError: Kütle/atalet koşulları ihlal edilirse (Türkçe mesaj).
    """
    if empty_mass_kg <= 0.0:
        raise ValueError(f"empty_mass_kg pozitif olmalı: {empty_mass_kg}")
    for name, value in (
        ("ixx", inertia_ixx),
        ("iyy", inertia_iyy),
        ("izz", inertia_izz),
    ):
        if value <= 0.0:
            raise ValueError(f"inertia_{name} pozitif olmalı: {value}")
    if avionics_mass_kg < 0.0 or payload_mass_kg < 0.0:
        raise ValueError("avionics_mass_kg ve payload_mass_kg negatif olamaz")
    structure_kg = empty_mass_kg - avionics_mass_kg - payload_mass_kg
    if structure_kg <= 0.0:
        raise ValueError(
            f"boş gövde pointmass payı pozitif olmalı: {empty_mass_kg} - "
            f"{avionics_mass_kg} - {payload_mass_kg} = {structure_kg}"
        )

    def pointmass(name: str, mass_kg: float, station_fwd_m: float) -> list[str]:
        """Tek pointmass bloğu; ileri-pozitif station → yapısal x çevirisi."""
        x_m = cg_x_m - station_fwd_m
        return [
            f'    <pointmass name="{name}">',
            f'      <weight unit="KG"> {mass_kg:.3f} </weight>',
            f'      <location name="{name}_loc" unit="M">',
            f"        <x> {x_m:.4f} </x>",
            "        <y> 0.0 </y>",
            "        <z> 0.0 </z>",
            "      </location>",
            "    </pointmass>",
        ]

    extras = [
        ("avionics-package", avionics_mass_kg, avionics_station_m),
        ("payload-bay", payload_mass_kg, payload_station_m),
    ]
    extras = [(name, mass, station) for name, mass, station in extras if mass > 0.0]

    # Sonuç CG'nin (cg_x, cg_y, cg_z)'de kalması için düğüm konumu telafisi:
    # structure·p_düğüm + Σ mᵢ·pᵢ = empty_mass_kg·p_hedef.
    node_x, node_y, node_z = cg_x_m, cg_y_m, cg_z_m
    if extras:
        positions = [(cg_x_m - station, 0.0, 0.0) for _, _, station in extras]
        node_pos = [
            (
                empty_mass_kg * target
                - sum(mass * pos[i] for (_, mass, _), pos in zip(extras, positions))
            )
            / structure_kg
            for i, target in enumerate((cg_x_m, cg_y_m, cg_z_m))
        ]
        node_x, node_y, node_z = node_pos

    lines: list[str] = [
        "  <mass_balance>",
        f'    <ixx unit="KG*M2"> {inertia_ixx:.6g} </ixx>',
        f'    <iyy unit="KG*M2"> {inertia_iyy:.6g} </iyy>',
        f'    <izz unit="KG*M2"> {inertia_izz:.6g} </izz>',
        f'    <ixz unit="KG*M2"> {inertia_ixz:.6g} </ixz>',
        f'    <emptywt unit="KG"> {structure_kg:.3f} </emptywt>',
        '    <location name="CG" unit="M">',
        f"      <x> {node_x:.4f} </x>",
        f"      <y> {node_y:.4f} </y>",
        f"      <z> {node_z:.4f} </z>",
        "    </location>",
    ]
    for name, mass_kg, station_m in extras:
        lines += pointmass(name, mass_kg, station_m)
    lines.append("  </mass_balance>")
    return "\n".join(lines) + "\n"


def reset_payload_xml(payload_used_kg: float) -> str:
    """Reset00 şablonuna eklenecek payload snippet'ini üretir (Risk 2 yolu).

    docs/jet_model_scan.md §4 Risk 2: boş kütle tek ``emptywt`` düğümünde
    sabit noktalı olduğu için MTOW+%20 ve payload senaryolarının kütle
    farkı reset dosyasına XML-eklemeyle taşınır; A3 senaryo üreticisi
    ``reset00`` şablonuna buradan bağlanır.

    **Doğrulanmış JSBSim 1.3.3 davranışı:** ``load_ic`` bu ``<property>``
    elemanıyla başarılı döner ancak değeri **çalışma anında uygulamaz**
    (sessizce yok sayılır — deneysel kanıt: elle atanan değer IC yüklendikten
    sonra da korunur). Bu yüzden snippet iki iş görür ve ikisi de
    *dosya-düzeyidir*: (1) senaryo tohumunu yeniden-üretilebilir kılar
    (payload değeri property olarak yazılır); (2) A4 koşumcu bu değeri
    okuyup ``mass_balance_xml``/``export_f16_variant`` ile ``aircraft.xml``'i
    payload'a göre yeniden üretir (plan.md §4 adım 1, Faz 1 hattı).
    Çalışma-anı uygulaması gereken değerler A4'te ``set_property_value``
    ile atanır.

    Args:
        payload_used_kg: Yüklü payload kütlesi (kg; negatif olamaz).

    Returns:
        ``reset00.xml`` şablonuna eklenecek girintili ``<property>``
        snippet'i.

    Raises:
        ValueError: ``payload_used_kg`` negatifse.
    """
    if payload_used_kg < 0.0:
        raise ValueError(f"payload_used_kg negatif olamaz: {payload_used_kg}")
    return (
        "  <!-- A2 payload eki (plan.md §2 karar 29;"
        " docs/jet_model_scan.md §4 Risk 2) -->\n"
        "  <!-- A3 senaryo tohumu; A4 değeri okuyup XML'i yeniden üretir -->\n"
        f'  <property value="{payload_used_kg:.3f}">'
        f" {_PAYLOAD_PROPERTY} </property>\n"
    )


# ---------------------------------------------------------------------------
# Faz 1 parametrik JSBSim XML üretici — gerçek üretim (scan §5 madde 2)
# ---------------------------------------------------------------------------


def _jsbsim_package_root() -> Path:
    """Kurulu jsbsim paket dizinini döndürür (tembel import; kural 4).

    Returns:
        jsbsim paketinin kurulu olduğu dizin (``aircraft/``, ``engine/`` ve
        ``systems/`` alt dizinlerini barındıran kök).

    Raises:
        ValueError: jsbsim kurulu değilse; mesajda ``pip install -e '.[sim]'``
            kurulum ipucu vardır.
    """
    try:
        # Tembel import kasıtlıdır; jsbsim yalnızca [sim] extra'sındadır.
        import jsbsim
    except ImportError as exc:
        raise ValueError(
            "jsbsim kurulu değil; kaynak f16.xml paket içinden bulunamaz. Depo "
            "kökünden şununla kurun: \"pip install -e '.[sim]'\" "
            "(pyproject.toml [sim] extra)."
        ) from exc
    return Path(jsbsim.__file__).resolve().parent


def locate_f16_xml() -> Path:
    """Kurulu jsbsim paketinden ``aircraft/f16/f16.xml`` yolunu bulur.

    docs/jet_model_scan.md §5 madde 2: parametrik üreticinin kaynak şablonu,
    pip paketinin yanında gelen **gerçek** ``f16.xml``'dir (JSBSim-Team
    deposunun PRODUCTION etiketli F-16A modeli, rev 1.95). Fonksiyon tembel
    import kullanır; jsbsim yalnızca ``[sim]`` extra'sında olduğundan
    çekirdek modüller onsuz yüklenmeye devam eder.

    Returns:
        ``f16.xml`` dosyasının mutlak yolu.

    Raises:
        ValueError: jsbsim kurulu değilse ya da pakette ``f16.xml`` yoksa;
            her iki mesajda da ``pip install -e '.[sim]'`` ipucu vardır.
    """
    candidate = _jsbsim_package_root() / "aircraft" / "f16" / "f16.xml"
    if not candidate.is_file():
        raise ValueError(
            f"jsbsim paketinde aircraft/f16/f16.xml bulunamadı: {candidate}; "
            "pip paketi aircraft verisiyle gelir — kurulumu doğrulayın: "
            "\"pip install -e '.[sim]'\""
        )
    return candidate


def _sha256_file(path: Path) -> str:
    """Dosyanın sha256 özetini onaltılık metin olarak döndürür (imza)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sanitize_model_name(raw: str) -> str:
    """Reset/model adını JSBSim dosya adı kurallarına indirger.

    JSBSim model adı, uçak XML'inin dosya adıyla eşleşmek zorundadır;
    burada küçük harf + ``[a-z0-9_-]`` kümesi ve harf-le-başlama kuralı
    uygulanır.

    Raises:
        ValueError: Ad kurallara indirgenemezse (Türkçe mesaj).
    """
    name = raw.strip().lower().replace(" ", "_")
    if not _MODEL_NAME_RE.match(name):
        raise ValueError(
            f"reset_name JSBSim model adı olmalı (küçük harf, rakam, '_' ya da "
            f"'-'; harf ile başlamalı): {raw!r}"
        )
    return name


def _parse_preserving(path: Path) -> ET.ElementTree:
    """XML'i yorum ve işlem-işlemlerini koruyarak ayrıştırır.

    ElementTree varsayılan olarak yorumları/PI'ları atar; ``insert_comments``
    ve ``insert_pis`` ile deterministik, sadık bir round-trip sağlanır
    (kök-öncesi stylesheet PI'sı ayrıştırmada yine düşer ve serileştirmede
    elle geri eklenir).
    """
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    return ET.parse(path, parser=parser)


def _require_node(parent: ET.Element, tag: str, where: str) -> ET.Element:
    """Zorunlu alt öğeyi bulur; yoksa Türkçe ``ValueError`` fırlatır."""
    node = parent.find(tag)
    if node is None:
        raise ValueError(f"{where}: <{tag}> öğesi bulunamadı")
    return node


def _expect_unit(node: ET.Element, expected: str, where: str) -> None:
    """Kaynak düğümün birim özniteliğini denetler (beklenmedik şablona karşı)."""
    unit = node.get("unit")
    if unit != expected:
        raise ValueError(f"{where}: beklenmeyen birim {unit!r} (beklenen {expected!r})")


def _number(node: ET.Element, where: str) -> float:
    """Düğüm metnini sayıya çevirir; ayrışamazsa Türkçe ``ValueError``."""
    text = (node.text or "").strip()
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"{where}: sayısal metin okunamadı: {text!r}") from exc


def _patch(patches: list[dict[str, str]], field: str, node: ET.Element,
           new_value: float, *, digits: int = 4) -> None:
    """Düğüm metnini sabit biçimde günceller; sayısal değişim varsa kaydeder.

    Kayıt biçimi ``{"field", "old", "new"}`` sözlükleridir; ``verify_variant``
    bu kayıtları üretim sonrası kanıt kontrolünde kullanır. Değişmemiş değer
    (mutlak fark ≤ 1e-9) kaydedilmez — böylece Gen 0 kimlik-dışa aktarımı
    sessiz no-op olur.
    """
    old_text = (node.text or "").strip()
    try:
        changed = abs(float(old_text) - new_value) > 1e-9
    except ValueError:
        changed = True
    if not changed:
        return
    node.text = f" {new_value:.{digits}f} "
    patches.append({"field": field, "old": old_text, "new": f"{new_value:.{digits}f}"})


def _pointmass_element(name: str, mass_kg: float, position_m: tuple[float, float, float]
                       ) -> ET.Element:
    """Kaynak dosya konvansiyonunda (LBS/IN) tek ``<pointmass>`` öğesi üretir.

    Çocuk öğelere kaynak tarzı girinti kuyrukları (tail) verilir; böylece
    serileştirilen satırlar şablonun 1-boşluk girinti düzenine oturur.
    """
    node = ET.Element("pointmass", {"name": name})
    node.text = "\n   "
    weight = ET.SubElement(node, "weight", {"unit": "LBS"})
    weight.text = f" {mass_kg * _KG_PER_LB:.4f} "
    weight.tail = "\n   "
    location = ET.SubElement(node, "location", {"name": f"{name}_loc", "unit": "IN"})
    for index, (axis, value_m) in enumerate(zip(("x", "y", "z"), position_m)):
        child = ET.SubElement(location, axis)
        child.text = f" {value_m * _IN_PER_M:.4f} "
        child.tail = "\n   " if index == 2 else "\n    "
    location.tail = "\n  "
    return node


def _referenced_dependencies(root: ET.Element) -> tuple[list[str], list[str]]:
    """Uçak XML'inin referans verdiği motor/itrüker ve system dosya adları.

    Returns:
        ``(motor_dosyaları, system_dosyaları)`` — ``.xml`` eki olmadan,
        sıralı ve tekrarsız listeler (determinizm için).
    """
    engines: set[str] = set()
    for tag in ("engine", "thruster"):
        for node in root.iter(tag):
            name = node.get("file")
            if name:
                engines.add(name)
    systems = {node.get("file") for node in root.iter("system") if node.get("file")}
    return sorted(engines), sorted(systems)


def _copy_dependencies(names: Iterable[str], search_dirs: Sequence[Path],
                       dest_dir: Path) -> list[str]:
    """Referans verilen XML dosyalarını üretim dizinine kopyalar.

    JSBSim motor/system dosyalarını uçak XML'inin kendi alt dizinlerinden
    çözer (doğrulanmış davranış 3); bu yüzden üretilen varyant dizini
    *self-contained* olmak zorundadır. Arama sırası ``search_dirs`` düzenidir.

    Returns:
        ``out_dir``-göreli kopyalanan dosya yolları (sıralı).

    Raises:
        ValueError: Bir bağımlılık hiçbir arama dizininde bulunamazsa — koşum
            anında ``load_model`` zaten başarısız olacağından üretimde
            erken düşülür.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in sorted(set(names)):
        file_name = f"{name}.xml"
        for base in search_dirs:
            source = base / file_name
            if source.is_file():
                shutil.copyfile(source, dest_dir / file_name)
                copied.append(f"{dest_dir.name}/{file_name}")
                break
        else:
            searched = ", ".join(str(base) for base in search_dirs)
            raise ValueError(
                f"Bağımlı XML bulunamadı: {file_name} (aranan: {searched})"
            )
    return copied


def _build_reset_text(source_text: str, model: str, payload_kg: float) -> str:
    """``reset00.xml`` metninden varyant reset dosyası metni üretir.

    Metin-düzeyi cerrahi bilinçli tercihtir: orijinal biçimlendirme ve yorum
    bayt-bayt korunur; yalnızca ``<initialize>`` ``name`` özniteliği modele
    çevrilir ve payload > 0 iken ``reset_payload_xml`` snippet'i
    ``</initialize>`` kapanışından önce eklenir (A3→A4 veri taşıyıcısı).
    """
    text, replaced = re.subn(
        r'(<initialize\b[^>]*?\bname=")[^"]*(")', rf"\g<1>{model}\g<2>", source_text, count=1
    )
    if replaced != 1:
        raise ValueError("reset00 şablonunda <initialize name=...> bulunamadı")
    if payload_kg > 0.0:
        closing = text.rfind("</initialize>")
        if closing < 0:
            raise ValueError("reset00 şablonunda </initialize> kapanışı yok")
        snippet = reset_payload_xml(payload_kg).rstrip("\n")
        text = text[:closing] + snippet + "\n" + text[closing:]
    return text


def _patch_gear_height(
    ground: ET.Element, gear_height_m: float, patches: list[dict[str, str]]
) -> dict[str, Any]:
    """``<ground_reactions>`` takım kontak z'lerini oranla ölçekler.

    Yöntem (``gear_height_m`` patch'i; paket-içi f16.xml'den doğrulanan yapı):

    * Takım kontakları **tip ile** seçilir: ``<contact type="BOGEY">`` tekerlek
      kontaklarıdır (f16: NOSE_LG/LEFT_MLG/RIGHT_MLG; static_friction 0.8);
      ``type="STRUCTURE"`` kontakları (kanat ucu, radom, dikey stabilizatör
      vb.; friction 0.2) takım değildir ve z'lerine dokunulmaz — toplam
      kontak sayısı değişmez (nokta eklenmez/silinmez, yalnız z metni güncellenir).
    * ``gear_height_m`` **mutlak inch yazılmaz**: kontak z'leri kaynak
      değerlerinden oran korunarak ölçeklenir. Ölçek çarpanı, tanımın Gen 0
      sözleşme ankrajına oranıdır: ``s = gear_height_m / _GEN0_GEAR_HEIGHT_M``
      (Gen 0 → s = 1, kimlik: ``_patch`` değişim kaydetmez). Her BOGEY
      kontakın kendi z'si ayrı ayrı ``z·s`` olur; kaynakteki burun/ana teker
      z oranı (f16: 72/71.6 in) böylece aynen korunur — burun ve ana takım
      ayrı satırlar hâlinde ölçeklenir, tek değere eşlenmez.
    * Yapısal z ekseni yukarı-pozitiftir; takım z'leri negatiftir (kontak
      noktası yapısal orijinin altında). ``s > 1`` derinliği büyütür: takım
      uzar, yerde duruş yüksekliği artar (tailstrike aksiyonunun etkisi).

    Args:
        ground: Kaynak XML'in ``<ground_reactions>`` öğesi.
        gear_height_m: Tanımın iniş takımı boyu (m; > 0).
        patches: ``_patch`` kayıt listesi (yeni kayıtlar buraya eklenir).

    Returns:
        Manifest kaydı: ölçek çarpanı, ankraj, kaynak duruş derinliği (en
        derin takım kontakının |z|'si, inch), burun/ana grup etiketli eski/
        yeni z tablosu ve korunulan kontak sayıları.

    Raises:
        ValueError: BOGEY kontak yoksa ya da konum/z düğümü/birimi
            beklenmedikse (Türkçe mesaj).
    """
    gears: list[tuple[str, ET.Element, str, float]] = []
    for contact in ground.findall("contact"):
        if (contact.get("type") or "") != _GEAR_CONTACT_TYPE:
            continue
        name = contact.get("name") or "?"
        where = f"ground_reactions/contact[@name='{name}']"
        location = _require_node(contact, "location", where)
        _expect_unit(location, "IN", f"{where}/location")
        z_node = _require_node(location, "z", f"{where}/location")
        brake = contact.find("brake_group")
        group = (
            "nose"
            if brake is not None and (brake.text or "").strip().upper() == "NOSE"
            else "main"
        )
        gears.append((name, z_node, group, _number(z_node, f"{where}/location/z")))
    if not gears:
        raise ValueError(
            f"ground_reactions: type='{_GEAR_CONTACT_TYPE}' iniş takımı kontak noktası yok"
        )
    scale = gear_height_m / _GEN0_GEAR_HEIGHT_M
    contacts: list[dict[str, Any]] = []
    for name, z_node, group, old_in in gears:
        field = f"ground_reactions/contact[@name='{name}']/location/z"
        _patch(patches, field, z_node, old_in * scale)
        contacts.append(
            {
                "name": name,
                "group": group,
                "z_old_in": old_in,
                "z_new_in": float(f"{old_in * scale:.4f}"),
                "field": field,
            }
        )
    return {
        "gear_height_m": gear_height_m,
        "gen0_reference_m": _GEN0_GEAR_HEIGHT_M,
        "scale": scale,
        "stance_source_in": max(abs(entry[3]) for entry in gears),
        "contacts": contacts,
        "contact_count_total": len(ground.findall("contact")),
        "contact_count_gear": len(gears),
    }


# ---------------------------------------------------------------------------
# Motor itki kapısı (engine_patch=True; Faz 2 devamı)
# ---------------------------------------------------------------------------

#: Gen 0 sözleşme motor ankajı (N): ``thrust_scale`` çarpanının paydası.
#: Stok F100-PW-229 şablonu (17.8k/29k lbf) bu değere denk gelir; Gen 0
#: tanımı (129000 N) ölçek 1.0 üretir ve motor dosyası bayt-bayt korunur.
_GEN0_MAX_THRUST_N: float = float(F16_GEN0_SOURCE["engine"]["max_thrust_n"])

#: İtki kapısı evrim bantları — ``evolve.apply_actions`` kırpması ve bu
#: modülün üretim doğrulaması TEK kaynak kullanır (kopya sabit yasaktır):
#: ``thrust_scale`` stok itkiye oran, ``spool_tau_s`` N2 60→95% geçiş süresi
#: (sn), ``sfc_scale`` tsfc/atsfc çarpanı. Gen 0 ankajında üçü de kimliktir.
ENGINE_THRUST_SCALE_BAND: tuple[float, float] = (0.7, 1.3)
ENGINE_SPOOL_TAU_BAND_S: tuple[float, float] = (1.6, 2.6)
ENGINE_SFC_SCALE_BAND: tuple[float, float] = (0.7, 1.4)

#: Stok F100 bypass oranı — FGSpoolUp spool hız girdisi (birimsiz) ve
#: ``spool_tau_s=None`` (Gen 0 baseline) demektir.
_STOCK_BYPASS_RATIO: float = 0.4

#: Ölçülmüş JSBSim 1.3.3 FGSpoolUp yasası (README "Motor İtki Kapısı";
#: probe kanıtı artifacts/a2_engine_evidence): N2'nin doğrusal bandındaki
#: (60%→95%) eğim ``r = 68/(BPR+3) %/s``. Stok F100 (BPR 0.4): r = 20.0 %/s
#: ölçüldü; BPR 2.4 → 12.6 %/s, BPR 0.0 → 22.6 %/s (yasa üç noktada oturur).
_SPOOL_RATE_NUM: float = 68.0  # r = _SPOOL_RATE_NUM / (BPR + 3)  [%/s]
#: N2 doğrusal bandın genişliği (95% − 60%); τ tanımı bu bandın geçiş süresi.
_SPOOL_TRANSIT_PCT: float = 35.0

#: Gen 0 spool zaman ölçeği (sn): ``spool_tau_from_bypass_ratio(0.4) = 1.75``.
#: A4 koşumcusunun ``runner_jsbsim.flight.ENGINE_SPOOL_TAU_S = 1.8`` sn
#: spool-down sabitiyle aynı ölçektir (bağımsız kalibrasyon).
GEN0_SPOOL_TAU_S: float = _SPOOL_TRANSIT_PCT * (_STOCK_BYPASS_RATIO + 3.0) / _SPOOL_RATE_NUM

#: Patch edilen turbine XML etiketleri (stok F100-PW-229.xml düzeni):
#: kuru/art-yakıcı statik SL itkisi (lbf), dry/AB SFC (lb/(lbf·h)) ve
#: bypass oranı (spool hızı). ``idlen2``/``maxn2``/``augmethod`` korunur.
_ENGINE_PATCH_TAGS: tuple[str, ...] = (
    "milthrust",
    "maxthrust",
    "tsfc",
    "atsfc",
    "bypassratio",
)

#: Kimlik toleransı: hesaplanan değer stok değere bu tolerans içinde eşitse
#: dosyaya DOKUNULMAZ, kaynak baytları aynen yazılır (Gen 0 kimlik garantisi).
_ENGINE_IDENTITY_TOL: float = 1e-9


def spool_tau_from_bypass_ratio(bypass_ratio: float) -> float:
    """JSBSim ``<bypassratio>`` değerini N2 60→95% spool geçiş süresine çevirir.

    Ölçülmüş yasa (``_SPOOL_RATE_NUM``): ``τ = 35·(BPR+3)/68`` sn. Negatif
    bypass oranı JSBSim'de anlamsızdır (``ValueError``).
    """
    if bypass_ratio < 0.0:
        raise ValueError(f"bypass_ratio negatif olamaz: {bypass_ratio}")
    return _SPOOL_TRANSIT_PCT * (bypass_ratio + 3.0) / _SPOOL_RATE_NUM


def bypass_ratio_from_spool_tau(spool_tau_s: float) -> float:
    """N2 60→95% spool geçiş süresini (sn) JSBSim ``<bypassratio>``'ya çevirir.

    ``spool_tau_from_bypass_ratio``'nın tersi: ``BPR = 68·τ/35 − 3``. τ bandın
    altına inerse (Gen 0'da ~1.5441 sn) bypass oranı negatife düşer; bu, spool
    hızının FGSpoolUp modelinin taşıyabileceğinden hızlı olduğu anlamına gelir
    ve ``ValueError`` ile reddedilir (sessiz kırpma yok).
    """
    ratio = _SPOOL_RATE_NUM * spool_tau_s / _SPOOL_TRANSIT_PCT - 3.0
    if ratio < 0.0:
        raise ValueError(
            f"spool_tau_s çok küçük: {spool_tau_s} sn — bypass oranı negatife düşer "
            f"(alt sınır {_SPOOL_TRANSIT_PCT * 3.0 / _SPOOL_RATE_NUM:.4f} sn)"
        )
    return ratio


@dataclass(frozen=True, slots=True)
class EnginePatchResult:
    """Motor dosyası yama sonucu (manifest ``engine_patch`` bloğunun kaynağı).

    Attributes:
        engine_file: Yazılan dosyanın ``out_dir``-göreli yolu (ör.
            ``"engine/F100-PW-229.xml"``).
        engine_name: Motor dosya adı (uzantısız; uçak XML'inin
            ``<engine file=...>`` referansıyla aynı).
        source_sha256: Stok şablonun içerik imzası (Gen 0 taban çizgisi).
        output_sha256: Yazılan dosyanın içerik imzası (determinizm kanıtı).
        identity: ``True`` → hesaplanan beş değer stokla özdeş; kaynak
            baytları aynen yazıldı (Gen 0 kimlik dışa aktarımı).
        thrust_scale: İtki ölçeği (``max_thrust_n / Gen0_129000_N``).
        max_thrust_n: Tanımın motor itkisi (N).
        spool_tau_s: Tanımın spool zaman ölçeği (sn); ``None`` = stok bypass
            davranışı (Gen 0 baseline).
        bypass_ratio: Yazılan ``<bypassratio>`` değeri.
        sfc_scale: Etkin SFC çarpanı (``None`` tanım alanı → 1.0).
        values: Yazılan beş etiketin sayısal değerleri (etiket → değer).
        changes: Değişen etiketlerin eski/yeni kayıtları
            (etiket → ``{"old", "new"}``; kimlikte boş).
    """

    engine_file: str
    engine_name: str
    source_sha256: str
    output_sha256: str
    identity: bool
    thrust_scale: float
    max_thrust_n: float
    spool_tau_s: float | None
    bypass_ratio: float
    sfc_scale: float
    values: dict[str, float]
    changes: dict[str, dict[str, float]]


def _fmt_engine_value(value: float) -> str:
    """Motor XML sayısını deterministik yazar (6 ondalık, gereksiz sıfırsız).

    ``18868.0 → "18868"``, ``0.814 → "0.814"``, ``0.8857142857… → "0.885714"``.
    Biçim sabit olduğundan aynı girdi her zaman aynı baytları üretir.
    """
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text else "0"


def _engine_tag_values(text: str, tags: Sequence[str]) -> dict[str, float]:
    """Motor şablon metnindeki etiket değerlerini sayısal okur.

    Her etiketin şablonda **tam bir** eşleşmesi beklenir; sıfır/çoklu
    eşleşme beklenmedik şablondur ve ``ValueError`` fırlatılır (sessiz
    veri kaybı yok). Birim özniteliği olsa da olur (``<milthrust unit="LBS">``).
    """
    values: dict[str, float] = {}
    for tag in tags:
        pattern = re.compile(rf"<{tag}\b[^>]*>\s*([^\s<]+)\s*</{tag}>")
        matches = pattern.findall(text)
        if len(matches) != 1:
            raise ValueError(
                f"motor şablonunda <{tag}> tam bir kez bekleniyordu; bulunan: {len(matches)}"
            )
        try:
            values[tag] = float(matches[0])
        except ValueError as exc:
            raise ValueError(f"motor şablonunda <{tag}> sayısal değil: {matches[0]!r}") from exc
    return values


def _patch_engine_tags(
    source_text: str, stock: dict[str, float], new: dict[str, float]
) -> tuple[str, dict[str, dict[str, float]]]:
    """Turbine XML metnine etiket yamalarını uygular (metin-düzeyi cerrahi).

    Yalnız sayısal olarak değişen etiketler yazılır (kimlik no-op); grup
    yakalamayla etiket çevresindeki girinti/birim/yorumlar aynen korunur
    (``_build_reset_text`` geleneği). Her etiketin tek eşleşme olduğu
    ``_engine_tag_values`` ile zaten doğrulanmıştır; yine de ``subn`` sayısı
    denetlenir — beklenmedik şablon sessizce yalanlanmaz.
    """
    text = source_text
    changes: dict[str, dict[str, float]] = {}
    for tag in _ENGINE_PATCH_TAGS:
        if abs(new[tag] - stock[tag]) <= _ENGINE_IDENTITY_TOL:
            continue
        replacement = _fmt_engine_value(new[tag])
        pattern = re.compile(rf"(<{tag}\b[^>]*>\s*)([^\s<]+)(\s*</{tag}>)")
        text, count = pattern.subn(
            lambda match, repl=replacement: f"{match.group(1)}{repl}{match.group(3)}", text
        )
        if count != 1:
            raise ValueError(f"motor şablonunda <{tag}> tek kez bekleniyordu; yazılan: {count}")
        changes[tag] = {"old": stock[tag], "new": new[tag]}
    return text, changes


def _resolve_turbine_template() -> tuple[str, Path, bytes]:
    """Uçak XML'inin turbine motor şablonunu bulur: (ad, yol, baytlar).

    ``f16.xml``'in ``<engine file=...>`` referansları toplanır (``<thruster>``
    dışarıda kalır) ve her ad ``_copy_dependencies`` ile aynı sırayla
    aranır: uçak dizininin ``engine/`` alt dizini, sonra paket ``engine/``.
    Kök öğesi ``turbine_engine`` olan ilk şablon döner — turbofan/turbojet
    kapısı yalnız turbine dosyasına yazılabilir.

    Raises:
        ValueError: Motor referansı yoksa, şablon bulunamazsa ya da hiçbiri
            turbine değilse (Türkçe mesaj).
    """
    source = locate_f16_xml()
    names = sorted(
        {
            (node.get("file") or "").strip()
            for node in _parse_preserving(source).getroot().iter("engine")
            if (node.get("file") or "").strip()
        }
    )
    if not names:
        raise ValueError(f"kaynak f16.xml: <engine file=...> referansı yok ({source})")
    pkg_root = _jsbsim_package_root()
    for name in names:
        for base in (source.parent / "engine", pkg_root / "engine"):
            candidate = base / f"{name}.xml"
            if not candidate.is_file():
                continue
            raw = candidate.read_bytes()
            try:
                root_tag = ET.fromstring(raw).tag
            except ET.ParseError as exc:
                raise ValueError(f"motor şablonu ayrıştırılamadı: {candidate} ({exc})") from exc
            if root_tag == "turbine_engine":
                return name, candidate, raw
    searched = ", ".join(str(base) for name in names for base in
                         (source.parent / "engine", pkg_root / "engine"))
    raise ValueError(
        f"turbine_engine motor şablonu bulunamadı (motor referansları: {names}; "
        f"aranan: {searched})"
    )


def locate_stock_engine_xml() -> tuple[str, Path]:
    """Stok turbine motor şablonunu bulur: ``(motor_adı, şablon_yolu)``.

    ``export_engine_patch`` üretiminin ve ``evolve.roundtrip_verify`` XML
    kanıtının ortak kaynağı; stok değerleri (17.8k/29k lbf, tsfc 0.74,
    bypass 0.4) kanıt tarafları buradan okur ve böylece yama/kanıt çifti
    tek şablon gerçeğine bağlanır.
    """
    name, path, _raw = _resolve_turbine_template()
    return name, path


def _engine_patch_values(parsed: AircraftDefinition) -> tuple[float, float | None, float]:
    """Tanımdan itki kol değerlerini okur ve bantlara karşı doğrular.

    Returns:
        ``(thrust_scale, spool_tau_s | None, sfc_scale)`` — ``sfc_scale``
        etkindir (``None`` alan → 1.0); ``spool_tau_s``'in ``None``'luğu
        bilgilendiricidir (stok bypass davranışı) ve aynen taşınır.

    Raises:
        ValueError: ``engine.type`` turbofan değilse ya da bir kol
            bant dışındaysa (Türkçe mesaj).
    """
    if parsed.engine.type != "turbofan":
        raise ValueError(
            f"engine_patch yalnızca turbofan motoru destekler; engine.type="
            f"{parsed.engine.type!r}"
        )
    scale = parsed.engine.max_thrust_n / _GEN0_MAX_THRUST_N
    scale_low, scale_high = ENGINE_THRUST_SCALE_BAND
    if not scale_low - 1e-12 <= scale <= scale_high + 1e-12:
        raise ValueError(
            f"thrust_scale bant dışı: {scale:.6g} (engine.max_thrust_n="
            f"{parsed.engine.max_thrust_n} N; bant [{scale_low}, {scale_high}]; "
            f"Gen 0 ankajı {_GEN0_MAX_THRUST_N} N)"
        )
    tau = parsed.engine.spool_tau_s
    if tau is not None:
        tau_low, tau_high = ENGINE_SPOOL_TAU_BAND_S
        if not tau_low <= tau <= tau_high:
            raise ValueError(
                f"engine.spool_tau_s bant dışı: {tau} sn (bant [{tau_low}, {tau_high}])"
            )
    sfc = parsed.engine.sfc_scale
    if sfc is not None:
        sfc_low, sfc_high = ENGINE_SFC_SCALE_BAND
        if not sfc_low <= sfc <= sfc_high:
            raise ValueError(
                f"engine.sfc_scale bant dışı: {sfc} (bant [{sfc_low}, {sfc_high}])"
            )
    return scale, tau, 1.0 if sfc is None else sfc


def _compute_engine_patch(
    source_text: str, parsed: AircraftDefinition
) -> tuple[dict[str, Any], str | None]:
    """İtki kapısı hesabı: stok değerleri oku, hedefleri üret, metni yama.

    Stok etiket değerleri şablondan **okunur** (varsayılmaz); hedef değerler:
    ``milthrust/maxthrust × thrust_scale``, ``tsfc/atsfc × sfc_scale``,
    ``bypassratio = stock`` (``spool_tau_s=None``) ya da
    ``bypass_ratio_from_spool_tau(τ)``.

    Returns:
        ``(core, patched_text)`` — ``core`` manifest ``engine_patch`` bloğunun
        değer alanlarıdır (dosya yazımı ve sha imzası çağırana aittir);
        ``patched_text`` kimlikte ``None``'dır (kaynak baytları yazılır).
    """
    scale, tau, sfc = _engine_patch_values(parsed)
    stock = _engine_tag_values(source_text, _ENGINE_PATCH_TAGS)
    new = {
        "milthrust": stock["milthrust"] * scale,
        "maxthrust": stock["maxthrust"] * scale,
        "tsfc": stock["tsfc"] * sfc,
        "atsfc": stock["atsfc"] * sfc,
        "bypassratio": (
            stock["bypassratio"] if tau is None else bypass_ratio_from_spool_tau(tau)
        ),
    }
    identity = all(
        abs(new[tag] - stock[tag]) <= _ENGINE_IDENTITY_TOL for tag in _ENGINE_PATCH_TAGS
    )
    if identity:
        patched_text = None
        changes: dict[str, dict[str, float]] = {}
    else:
        patched_text, changes = _patch_engine_tags(source_text, stock, new)
    core: dict[str, Any] = {
        "identity": identity,
        "thrust_scale": scale,
        "max_thrust_n": parsed.engine.max_thrust_n,
        "spool_tau_s": tau,
        "bypass_ratio": new["bypassratio"],
        "sfc_scale": sfc,
        "values": {tag: new[tag] for tag in _ENGINE_PATCH_TAGS},
        "changes": changes,
    }
    return core, patched_text


def _write_engine_patch(
    parsed: AircraftDefinition, out_dir_path: Path
) -> tuple[EnginePatchResult, dict[str, Any]]:
    """Motor dosyasına itki kapısı yamasını yazıp kanıtlarını üretir.

    ``out_dir/engine/<motor_adı>.xml`` yazılır (gerekirse ``engine/`` dizini
    kurulur); kimlikte kaynak baytları aynen, aksi hâlde yamalı metin yazılır
    (bayt düzeyinde determinizm: bayt oku → bayt yaz, satır sonu çevirisi yok).

    Returns:
        ``(sonuç, manifest_bloğu)`` — manifest bloğu ``EnginePatchResult``
        alanlarının sözlük hâli + spool-model notudur.
    """
    name, _template_path, raw = _resolve_turbine_template()
    core, patched_text = _compute_engine_patch(raw.decode("utf-8"), parsed)
    payload = raw if core["identity"] else patched_text.encode("utf-8")
    engine_rel = f"engine/{name}.xml"
    target = out_dir_path / engine_rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    result = EnginePatchResult(
        engine_file=engine_rel,
        engine_name=name,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        output_sha256=hashlib.sha256(payload).hexdigest(),
        identity=bool(core["identity"]),
        thrust_scale=float(core["thrust_scale"]),
        max_thrust_n=float(core["max_thrust_n"]),
        spool_tau_s=core["spool_tau_s"],
        bypass_ratio=float(core["bypass_ratio"]),
        sfc_scale=float(core["sfc_scale"]),
        values=dict(core["values"]),
        changes={tag: dict(entry) for tag, entry in core["changes"].items()},
    )
    block: dict[str, Any] = {
        "engine_name": result.engine_name,
        "engine_file": result.engine_file,
        "source_sha256": result.source_sha256,
        "output_sha256": result.output_sha256,
        "identity": result.identity,
        "thrust_scale": result.thrust_scale,
        "max_thrust_n": result.max_thrust_n,
        "spool_tau_s": result.spool_tau_s,
        "bypass_ratio": result.bypass_ratio,
        "sfc_scale": result.sfc_scale,
        "values": result.values,
        "changes": result.changes,
        "spool_model": (
            "FGSpoolUp (JSBSim 1.3.3, ölçülmüş): N2 doğrusal bandı 60→95% "
            "eğimi r = 68/(BPR+3) %/s; τ = 35/r sn — Gen 0 τ = 1.75 sn "
            "(runner ENGINE_SPOOL_TAU_S = 1.8 ile aynı ölçek)"
        ),
        "notes": [
            (
                "milthrust/maxthrust tek çarpanla ölçeklenir: "
                "thrust_scale = engine.max_thrust_n / 129000 N (Gen 0 ankajı)"
            ),
            (
                "tsfc/atsfc sfc_scale ile ölçeklenir; oturmuş itkiye etkisi "
                "ölçümde sıfır (oran 1.000)"
            ),
            (
                "bypassratio yalnız spool hızını sürer; oturmuş çalışma "
                "noktası itkisinde etkisi yok"
            ),
            (
                "kimlikte (Gen 0) kaynak baytları aynen yazılır; aynı tanım + "
                "aynı kwargs → birebir aynı baytlar"
            ),
        ],
    }
    return result, block


def export_engine_patch(
    definition: AircraftDefinition | dict[str, Any],
    out_dir: str | Path,
) -> EnginePatchResult:
    """Tanımdan F100 uyumlu turbofan motor XML yaması üretip yazar.

    plan.md §4 adım 1'in motor kanadı: ``export_f16_variant``'ın motor
    dosyasını aynen kopyalayan Faz 1 davranışının devamı — motor dosyası
    uçak XML'inde değil ``engine/<motor>.xml``'de olduğundan itki kolları
    buraya yazılır:

    * ``engine.max_thrust_n`` → ``milthrust`` + ``maxthrust`` tek çarpanla
      (``thrust_scale = max_thrust_n / 129000 N``; Gen 0'da 1.0).
    * ``engine.spool_tau_s`` → ``bypassratio`` (ölçülmüş FGSpoolUp yasası;
      ``None`` = stok bypass davranışı korunur).
    * ``engine.sfc_scale`` → ``tsfc`` + ``atsfc`` çarpanı (``None`` = 1.0).

    Yama metin-düzeyi regex cerrahisidir: biçimlendirme/yorumlar korunur,
    yalnız beş etiketin değeri değişir. Kimlik denetimi sayısaldır: beş
    hedef değer stokla özdeşse (Gen 0) dosya **bayt-bayt** korunur —
    yeniden üretim bile fark yaratmaz. Üretim deterministiktir: aynı tanım
    → birebir aynı baytlar (zaman/dizi sırası XML'e sızmaz).

    Args:
        definition: Sözleşme tanımı; sözlük verilirse
            ``AircraftDefinition.from_dict`` ile katı biçimde ayrıştırılır.
        out_dir: Üretim dizini (ör. ``artifacts/gen_001/jsbsim``); gerekirse
            oluşturulur. Motor dosyası ``out_dir/engine/<motor_adı>.xml``
            olarak yazılır.

    Returns:
        ``EnginePatchResult``: yazılan dosya, imzalar, kimlik bayrağı,
        ölçekler ve etiket bazlı eski/yeni kayıtları.

    Raises:
        ValueError: ``engine.type`` turbofan değilse, bir kol evrim bandının
            (thrust_scale 0.7-1.3; τ 1.6-2.6 sn; sfc 0.7-1.4) dışındaysa,
            turbine şablonu bulunamazsa ya da şablon beklenmedikse (Türkçe
            mesaj).
        KeyError: Sözlük tanımda zorunlu alan eksikse (Türkçe mesaj).
    """
    parsed = (
        definition
        if isinstance(definition, AircraftDefinition)
        else AircraftDefinition.from_dict(definition)
    )
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    result, _block = _write_engine_patch(parsed, out_dir_path)
    return result


def export_f16_variant(
    definition: AircraftDefinition | dict[str, Any],
    out_dir: str | Path,
    *,
    reset_name: str = "gen_variant",
    payload_kg: float = 0.0,
    payload_station_m: float = 0.0,
    avionics_kg: float = 0.0,
    avionics_station_m: float = 0.0,
    aero_scaling: bool = False,
    engine_patch: bool = False,
) -> dict[str, Any]:
    """Gerçek f16.xml şablonundan parametrik JSBSim varyant dizini üretir.

    docs/jet_model_scan.md §5 madde 2'nin Faz 1 karşılığı: kurulu jsbsim
    paketindeki PRODUCTION ``f16.xml`` şablonu ElementTree ile okunur,
    ``AircraftDefinition`` değerleri aşağıdaki alanlara patch'lenir ve
    *self-contained* bir model dizini yazılır. Üretim **deterministiktir**:
    aynı tanım + aynı kwargs → birebir aynı baytlar (attribute sırası
    ElementTree'de ekleme sırasıyla korunur; sayı biçimi sabittir).

    Patch edilen alanlar (Faz 1 kapsamı):

    * ``metrics/wingarea`` (FT2) — ``geometry.wing_area_m2``.
    * ``metrics/wingspan`` (FT) — ``geometry.wingspan_m``.
    * ``metrics/chord`` (FT) — ortalama kord = alan/açıklık (first-pass
      MAC yaklaşımı; gerçek MAC Faz 2'de rafine edilir).
    * ``mass_balance/emptywt`` (LBS) — JSBSim nokta-kütleri ``emptywt``'ye
      **eklediği** için (doğrulanmış davranış 1) düğüme yalnız boş gövde
      payı yazılır: ``empty_kg − avionics_kg − payload_kg``.
    * ``mass_balance/CG x`` (IN) — ``cg_fraction`` ankraj modeliyle: kaynak
      CG x'i Gen 0 sözleşme kesrine (0.31) bağlanır; kesir farkı tanımın
      MAC'inde metre-longitud ofsetine çevrilir (geri-pozitif). Nokta-kütle
      varsa düğüm konumu bileşke CG hedefte kalacak şekilde telafi edilir
      (``mass_balance_xml`` ile aynı mantık). ``cg_fraction`` yoksa CG
      korunur.
    * Kaynak ``<pointmass>`` satırları (f16'da yalnız Pilot, 230 lb) kaldırılır:
      insanlı referans kütlesi sözleşme ``empty_kg``'ine zaten gömülüdür
      (17,400 lb boş+pilot ≈ 7,900 kg); ayrı satır kalsaydı toplam kütle
      fazladan 230 lb artardı.
    * ``avionics_kg``/``payload_kg`` > 0 ise pointmass satırları eklenir
      (merkez hattı, y=z=0; istasyonlar CG'den ileri-pozitif metre).
    * ``ground_reactions/contact location/z`` (IN, yalnız ``type="BOGEY"``)
      — ``geometry.gear_height_m`` **oran-ölçeklemesi**: mutlak inch yazılmaz;
      ölçek çarpanı ``s = gear_height_m / Gen0_gear_height_m`` (Gen 0 →
      s = 1, kimlik) her takım kontakının kaynak z'sine ayrı ayrı çarpılır
      (burun tekeri + ana tekerler ayrı satırlar); kaynaktaki burun/ana z
      oranı (f16: 72/71.6 in) aynen korunur. ``type="STRUCTURE"`` kontaklar
      (kanat ucu, radom vb.) dokunulmadan kalır; toplam kontak sayısı
      değişmez (bkz. ``_patch_gear_height``).

    **Aero-scaling (``aero_scaling=True``):** stok f16 aero tabloları VLM
    ölçümleriyle geometrik ölçeklenir — LIFT ekseninin α-eksenli
    tablolarının α düğümleri ``CLα_new/CLα_stock`` oranının tersiyle
    yeniden örneklenir (değerler korunur), polar tablo ``CDDh``'ye sabit
    ``ΔCD0`` ofseti + ``Δk·CL²`` düzeltmesi yazılır (indüklenmiş dip VLM
    k'siyle hizalanır; α ekseni CL eğrisiyle eşlenmiş kalır). Ölçek
    oranları, stok tablo fit'i ve per-tablo eski/yeni örnekleri manifest'in
    ``aero_scaling`` bloğuna yazılır; ``CDmach`` (Mach etkisi) ve
    konfigürasyon/rotary artıkları korunur. Dürüst sınır: 41 fonksiyonun
    tamamı yeniden yazılmaz — poları taşıyan tablolar GEOMETRİYLE
    ölçeklenir (Faz 3 devam notu). ``definition.morph_genes`` doluysa
    NeuralFoil (kamber/kalınlık → ΔCD0/ΔCL0/ΔCLmax) + VLM (taper/burulma →
    CLα oranı, Δα0, Δk) deltaları eklenir ve α düğümleri
    ``×mult + Δα0`` kaydırılır; blok ``aero_scaling.morph_genes`` (üst düzey
    kopya ``report["morph_genes"]``) altına yazılır. ``morph_genes=None``
    iken bu dal çalışmaz — çıktı bayt-bayt daha önceki davranışla aynıdır.
    ``False`` (varsayılan) aero tablolara hiç dokunmaz ve çıktı, bu
    parametrenin tanımlanmasından önceki davranışla birebir aynıdır
    (bayt-uyumluluk). VLM deterministiktir ve zaman ölçümleri XML'e sızmaz:
    aynı tanım + aynı kwargs → birebir aynı baytlar bu modda da geçerlidir.

    **Motor itki kapısı (``engine_patch=True``):** motor dosyası uçak XML'inde
    değil ``engine/<motor>.xml``'de olduğundan itki kolları o dosyaya yazılır:
    ``milthrust``/``maxthrust`` tek çarpanla (``thrust_scale =
    engine.max_thrust_n / 129000 N``; Gen 0'da 1.0), ``tsfc``/``atsfc``
    ``sfc_scale`` ile, ``bypassratio`` tanımın ``engine.spool_tau_s``'inden
    ölçülmüş FGSpoolUp yasasıyla (modül docstring'inde). Yama metin-düzeyi
    cerrahidir; kimlikte (Gen 0: ölçek 1, ``spool_tau_s``/``sfc_scale``
    ``None``) motor dosyası **bayt-bayt** korunur. Kanıtlar manifest'in
    ``engine_patch`` bloğuna yazılır (imzalar, ölçekler, etiket eski/yeni
    tablosu; ``values`` doğrulamada etiket-değer kaynağıdır). ``False``
    (varsayılan) motor dosyasına hiç dokunmaz ve çıktı, bu parametrenin
    tanımlanmasından önceki davranışla birebir aynıdır (bayt-uyumluluk).

    Korunanlar (aynen): kalan aero fonksiyonları/tablolar, FCS, ``STRUCTURE``
    kontak konumları, takım yay/damper/sürtünme değerleri, yakıt tankları,
    atalet değerleri (SLUG*FT2; kütle-oranı ölçeklemesi
    Faz 2), ``system``/``engine`` referansları. ``engine_patch=False``
    iken motor dosyası kaynak hâliyle kopyalanır ve ``engine.max_thrust_n``
    sözleşme değeri raporda kaydedilir (itki üretimi motor kapısındadır).
    ``mtow_kg``'nin XML karşılığı yoktur; kütle
    bütçesi A3 senaryolarında tüketilir.

    Bağımlılık kopyaları: ``<engine file=...>``/``<thruster file=...>`` için
    jsbsim paketinin ``engine/`` dizini, ``<system file=...>`` için kaynak
    uçak dizininin ``Systems/`` (yoksa paket ``systems/``) dizini taranır ve
    dosyalar üretim dizinine aynen kopyalanır (doğrulanmış davranış 3:
    JSBSim bunları model dizininden çözer; eksikse ``load_model`` başarısız
    olur).

    Reset dosyası: ``reset00.xml`` metninden türetilir (biçimlendirme bayt-
    bayt korunur); ``<initialize name=...>`` modele çevrilir, ``payload_kg``
    > 0 iken ``reset_payload_xml`` snippet'i eklenir. Not: JSBSim 1.3.3 IC
    ``<property>`` elemanını çalışma anında uygulamaz (doğrulanmış davranış
    2); değer A3→A4 veri taşıyıcısıdır.

    Args:
        definition: Sözleşme tanımı; sözlük verilirse
            ``AircraftDefinition.from_dict`` ile katı biçimde ayrıştırılır
            (eksik zorunlu alan → Türkçe ``KeyError``; Gen 0 varsayılanıyla
            sessiz doldurma yapılmaz).
        out_dir: Üretim dizini (ör. ``artifacts/gen_000/jsbsim``); gerekirse
            oluşturulur, var olan dosyalar üstüne yazılır.
        reset_name: Model/reset adı — üretim dosya adları buradan türetilir:
            ``<reset_name>.xml`` ve ``reset_<reset_name>.xml`` (varsayılan
            ``gen_variant`` → görev sözleşmesindeki dosya adları). Küçük
            harf/rakam/``_``/``-`` ve harf-le-başlama kuralı uygulanır.
        payload_kg: Payload nokta-kütlesi (kg; ≥ 0; 0 = satır yok).
        payload_station_m: Payload istasyonu (CG'den ileri-pozitif metre).
        avionics_kg: Aviyonik paket nokta-kütlesi (kg; ≥ 0; 0 = satır yok,
            kütle boş gövde payında kalır).
        avionics_station_m: Aviyonik istasyonu (CG'den ileri-pozitif metre).
        aero_scaling: Aero tablolarının VLM ölçümleriyle geometrik
            ölçeklenmesi (varsayılan ``False`` = aero tablolar aynen
            korunur; ayrıntı yukarıda ve modül docstring'inde).
        engine_patch: İtki kollarının motor dosyasına yazılması
            (varsayılan ``False`` = motor dosyası aynen korunur; ayrıntı
            yukarıda ve modül docstring'inde). ``True`` iken
            ``engine.type`` turbofan olmalıdır.

    Returns:
        Üretim raporu (JSON'a dökülebilir manifest; anahtarlar makine-yönelimli
        İngilizcedir, ``conversion.compare`` geleneği):

        * ``aircraft_id``: tanım kimliği; ``model``: JSBSim model adı.
        * ``out_dir``: mutlak üretim dizini.
        * ``files``: ``{"aircraft_xml", "reset_xml", "copied"}`` — yazılan/
          kopyalanan ``out_dir``-göreli adlar.
        * ``paths``: ``{"aircraft", "reset"}`` — mutlak dosya yolları.
        * ``patched_count`` / ``patches``: sayısal alan patch'lerinin sayısı
          ve kayıtları (``{"field", "old", "new"}``; ``field`` doğrulamada
          ElementTree find yolu olarak da kullanılır).
        * ``removed_pointmasses``: kaldırılan kaynak pointmass adları.
        * ``payload``: ``{"kg", "property", "value_text", "note"}`` ya da
          ``None`` (payload 0 ise).
        * ``cg``: ``{"source_x_in", "variant_x_in", "mac_m", "cg_fraction"}``
          — kaynak ve yazılan CG düğüm konumları (inç).
        * ``gear``: ``{"gear_height_m", "gen0_reference_m", "scale",
          "stance_source_in", "contacts", "contact_count_total",
          "contact_count_gear"}`` — iniş takımı z ölçekleme kanıtı (burun/
          ana gruplu eski/yeni z tablosu, inch; ``contacts`` kayıtlarındaki
          ``field`` doğrulamada ElementTree find yolu olarak da kullanılır).
        * ``expected_empty_lb`` / ``expected_empty_kg``: bileşen toplamının
          eşit olması beklenen boş kütle (additif muhasebe kanıtı).
        * ``engine`` / ``tanks`` / ``notes``: koruma kararı notları;
          ``engine_patch=True`` iken ``engine_patch`` bloğu eklenir
          (``{"engine_name", "engine_file", "source_sha256", "output_sha256",
          "identity", "thrust_scale", "max_thrust_n", "spool_tau_s",
          "bypass_ratio", "sfc_scale", "values", "changes", "spool_model",
          "notes"}``).
        * ``source``: ``{"path", "sha256"}`` — Gen 0 taban çizgisi dondurma.
        * ``sha256``: yazılan/kopyalanan her dosyanın içerik imzası (imza).
        * ``load_recipe``: JSBSim ``load_model`` kullanım adımları.

    Raises:
        ValueError: Geçersiz model adı, negatif kütle, boş gövde payının
            pozitifliğinin bozulması, beklenmedik kaynak birimi/eksik şablon
            öğesi ya da bulunamayan bağımlılık dosyası (Türkçe mesaj).
        KeyError: Sözlük tanımda zorunlu alan eksikse (Türkçe mesaj).
    """
    model = _sanitize_model_name(reset_name)
    parsed = (
        definition
        if isinstance(definition, AircraftDefinition)
        else AircraftDefinition.from_dict(definition)
    )
    source = locate_f16_xml()
    source_sha256 = _sha256_file(source)
    root = _parse_preserving(source).getroot()
    patches: list[dict[str, str]] = []
    geometry = parsed.geometry
    mac_m = geometry.wing_area_m2 / geometry.wingspan_m

    # --- <metrics>: kanat referans geometrisi ----------------------------
    metrics = _require_node(root, "metrics", "kaynak f16.xml")
    area_node = _require_node(metrics, "wingarea", "metrics")
    _expect_unit(area_node, "FT2", "metrics/wingarea")
    span_node = _require_node(metrics, "wingspan", "metrics")
    _expect_unit(span_node, "FT", "metrics/wingspan")
    _patch(patches, "metrics/wingarea", area_node, geometry.wing_area_m2 * _FT2_PER_M2)
    _patch(patches, "metrics/wingspan", span_node, geometry.wingspan_m * _FT_PER_M)
    chord_node = metrics.find("chord")
    if chord_node is not None:
        _expect_unit(chord_node, "FT", "metrics/chord")
        _patch(patches, "metrics/chord", chord_node, mac_m * _FT_PER_M)

    # --- <mass_balance>: kütle + CG + pointmass kırılımı ------------------
    mass_balance = _require_node(root, "mass_balance", "kaynak f16.xml")
    empty_node = _require_node(mass_balance, "emptywt", "mass_balance")
    _expect_unit(empty_node, "LBS", "mass_balance/emptywt")
    location = mass_balance.find("location[@name='CG']")
    if location is None:
        location = _require_node(mass_balance, "location", "mass_balance")
    _expect_unit(location, "IN", "mass_balance/CG")
    position_nodes = [_require_node(location, axis, "mass_balance/CG") for axis in ("x", "y", "z")]
    source_position_m = [_number(node, "mass_balance/CG") * _M_PER_IN for node in position_nodes]

    total_kg = parsed.mass.empty_kg
    if payload_kg < 0.0 or avionics_kg < 0.0:
        raise ValueError("payload_kg ve avionics_kg negatif olamaz")
    extras: list[tuple[str, float, float]] = []
    if avionics_kg > 0.0:
        extras.append(("avionics-package", avionics_kg, avionics_station_m))
    if payload_kg > 0.0:
        extras.append(("payload-bay", payload_kg, payload_station_m))
    structure_kg = total_kg - sum(mass for _, mass, _ in extras)
    if structure_kg <= 0.0:
        raise ValueError(
            f"boş gövde payı pozitif olmalı: empty_kg({total_kg}) - "
            f"avionics({avionics_kg}) - payload({payload_kg}) = {structure_kg}"
        )

    removed = [
        pointmass.get("name") or "?" for pointmass in mass_balance.findall("pointmass")
    ]
    for pointmass in list(mass_balance.findall("pointmass")):
        mass_balance.remove(pointmass)

    # CG hedefi: kaynak CG'yi Gen 0 sözleşme kesrine bağla; kesir farkını
    # tanımın MAC'inde geri-pozitif metreye çevir (mas_balance_xml mantığı).
    x_target_m = source_position_m[0]
    if geometry.cg_fraction is not None:
        x_target_m += (geometry.cg_fraction - _GEN0_CG_FRACTION) * mac_m

    # Nokta-kütle varsa düğüm konumu telafisi: bileşke CG hedefte kalır.
    # x hedefi ankraj modelinden gelir; y/z hedefleri kaynak değerleridir
    # (nokta-kütler merkez hattında, y=z=0).
    node_position_m = [x_target_m, *source_position_m[1:]]
    if extras:
        positions = [(x_target_m - station, 0.0, 0.0) for _, _, station in extras]
        node_position_m = [
            (
                total_kg * target
                - sum(mass * pos[i] for (_, mass, _), pos in zip(extras, positions))
            )
            / structure_kg
            for i, target in enumerate(
                (x_target_m, source_position_m[1], source_position_m[2])
            )
        ]

    _patch(patches, "mass_balance/emptywt", empty_node, structure_kg * _KG_PER_LB)
    for axis, node, value_m in zip(("x", "y", "z"), position_nodes, node_position_m):
        _patch(
            patches,
            f"mass_balance/location[@name='CG']/{axis}",
            node,
            value_m * _IN_PER_M,
        )
    if extras:
        mass_balance.append(
            ET.Comment(
                " A2: nokta-kütle satırları — JSBSim bunları emptywt'ye EKLER; "
                "emptywt = boş gövde payı; toplam = sözleşme empty_kg "
            )
        )
        mass_balance[-1].tail = "\n  "
        for name, mass_kg, station_m in extras:
            element = _pointmass_element(name, mass_kg, (x_target_m - station_m, 0.0, 0.0))
            element.tail = "\n  "
            mass_balance.append(element)

    # --- <ground_reactions>: iniş takımı z ölçeklemesi (gear_height_m) ----
    ground = _require_node(root, "ground_reactions", "kaynak f16.xml")
    gear_info = _patch_gear_height(ground, geometry.gear_height_m, patches)

    # --- <aerodynamics>: aero-scaling katmanı (yalnız istekçe) -------------
    aero_scaling_info: dict[str, Any] | None = None
    if aero_scaling:
        aero_scaling_info = _patch_aero_scaling(root, parsed)

    # --- Kendi kendine yeten (self-contained) üretim dizini ---------------
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    pkg_root = _jsbsim_package_root()
    engine_names, system_names = _referenced_dependencies(root)
    engine_copies = _copy_dependencies(
        engine_names,
        (source.parent / "engine", pkg_root / "engine"),
        out_dir_path / "engine",
    )
    system_copies = _copy_dependencies(
        system_names,
        (source.parent / "Systems", source.parent / "systems", pkg_root / "systems"),
        out_dir_path / "Systems",
    )

    # --- Motor itki kapısı (yalnız istekçe; kopya SONRASI üzerine yazma) ---
    # Motor dosyası _copy_dependencies ile aynen kopyalanmıştır; kapı açıkken
    # itki kolları bu dosyaya yazılır (kimlikte baytlar zaten aynıdır).
    engine_patch_result: EnginePatchResult | None = None
    engine_patch_info: dict[str, Any] | None = None
    if engine_patch:
        engine_patch_result, engine_patch_info = _write_engine_patch(parsed, out_dir_path)

    # --- Yazım: aircraft XML + reset XML -----------------------------------
    aircraft_rel = f"{model}.xml"
    reset_rel = f"reset_{model}.xml"
    body = ET.tostring(root, encoding="unicode")
    aircraft_text = (
        '<?xml version="1.0"?>\n'
        f"{_JSBSIM_XSL_PI}\n"
        f"<!-- A2 parametrik varyant | model: {model} | "
        f"kaynak f16.xml sha256: {source_sha256[:16]} -->\n"
        f"{body}"
    )
    if not aircraft_text.endswith("\n"):
        aircraft_text += "\n"
    reset_template = source.parent / "reset00.xml"
    if not reset_template.is_file():
        raise ValueError(f"reset00 şablonu bulunamadı: {reset_template}")
    reset_text = _build_reset_text(reset_template.read_text(encoding="utf-8"), model, payload_kg)

    (out_dir_path / aircraft_rel).write_text(
        aircraft_text, encoding="utf-8", newline="\n"
    )
    (out_dir_path / reset_rel).write_text(reset_text, encoding="utf-8", newline="\n")

    # --- Manifest / imza ---------------------------------------------------
    sha256_map: dict[str, str] = {
        aircraft_rel: _sha256_file(out_dir_path / aircraft_rel),
        reset_rel: _sha256_file(out_dir_path / reset_rel),
    }
    for copied_rel in (*engine_copies, *system_copies):
        sha256_map[copied_rel] = _sha256_file(out_dir_path / copied_rel)

    payload_info: dict[str, Any] | None = None
    if payload_kg > 0.0:
        payload_info = {
            "kg": payload_kg,
            "property": _PAYLOAD_PROPERTY,
            "value_text": f"{payload_kg:.3f}",
            "note": (
                "IC <property> JSBSim 1.3.3'te çalışma anında uygulanmaz "
                "(doğrulanmış davranış 2); değer A3→A4 veri taşıyıcısıdır"
            ),
        }

    report: dict[str, Any] = {
        "aircraft_id": parsed.aircraft_id,
        "model": model,
        "out_dir": str(out_dir_path.resolve()),
        "files": {
            "aircraft_xml": aircraft_rel,
            "reset_xml": reset_rel,
            "copied": [*engine_copies, *system_copies],
        },
        "paths": {
            "aircraft": str((out_dir_path / aircraft_rel).resolve()),
            "reset": str((out_dir_path / reset_rel).resolve()),
        },
        "patched_count": len(patches),
        "patches": patches,
        "removed_pointmasses": removed,
        "payload": payload_info,
        "cg": {
            "source_x_in": source_position_m[0] * _IN_PER_M,
            "variant_x_in": node_position_m[0] * _IN_PER_M,
            "mac_m": mac_m,
            "cg_fraction": geometry.cg_fraction,
        },
        "gear": gear_info,
        "expected_empty_kg": total_kg,
        "expected_empty_lb": total_kg * _KG_PER_LB,
        "engine": {
            "requested": parsed.to_dict()["engine"],
            "note": (
                "itki motor dosyasına yazıldı "
                f"({engine_patch_result.engine_file}; thrust_scale="
                f"{engine_patch_result.thrust_scale:.6g}, spool_tau_s="
                f"{engine_patch_result.spool_tau_s}, sfc_scale="
                f"{engine_patch_result.sfc_scale:.6g}); ayrıntı 'engine_patch' bloğunda"
                if engine_patch_result is not None
                else (
                    "itki uçak XML'inde değil motor dosyasında olduğundan "
                    f"({', '.join(engine_names)}) korunur; engine üretimi Faz 2"
                )
            ),
        },
        "tanks": (
            "yakıt tankları aynen korunur; sözleşmede yakıt/payload alanı yok — "
            "payload reset property'si + pointmass ile taşınır (Risk 2)"
        ),
        "notes": [
            (
                "atalet değerleri (SLUG*FT2) kaynak hâliyle korunur; "
                "kütle-oranı ölçeklemesi Faz 2"
            ),
            (
                "aero tabloları ve FCS aynen korunur; parametrik bağlama "
                "Faz 2 (scan §5 madde 2)"
            ),
            (
                "mtow_kg'nin JSBSim XML karşılığı yoktur; kütle bütçesi A3 "
                "senaryolarında tüketilir"
            ),
        ],
        "source": {"path": str(source), "sha256": source_sha256},
        "sha256": sha256_map,
        "load_recipe": [
            "import jsbsim",
            "fdm = jsbsim.FGFDMExec(None)",
            "fdm.set_root_dir(str(Path(jsbsim.__file__).parent))",
            f"fdm.set_aircraft_path(r\"{out_dir_path.resolve()}\")",
            f'fdm.load_model("{model}", False)',
        ],
    }
    if aero_scaling_info is not None:
        report["aero_scaling"] = aero_scaling_info
        report["notes"].append(
            "aero-scaling aktif: LIFT α-eksenli tablolar + CDDh polar hizalaması "
            "VLM ölçümleriyle ölçeklendi; ayrıntı 'aero_scaling' bloğunda"
        )
        if "morph_genes" in aero_scaling_info:
            report["morph_genes"] = aero_scaling_info["morph_genes"]
            report["notes"].append(
                "morph-genes aktif: morfoloji genleri (kamber/kalınlık → NeuralFoil, "
                "taper/burulma → VLM) aero scaling deltalarına ve α kaymasına işlendi; "
                "ayrıntı 'aero_scaling.morph_genes' (kopya: 'morph_genes') bloğunda"
            )
    if engine_patch_info is not None:
        report["engine_patch"] = engine_patch_info
        report["notes"].append(
            "engine-patch aktif: itki kolları motor dosyasına yazıldı "
            "(milthrust/maxthrust, tsfc/atsfc, bypassratio); kimlikte motor "
            "dosyası bayt-bayta korunur; ayrıntı 'engine_patch' bloğunda"
        )
    return report


def _verify_aero_scaling_tables(
    aircraft_root: ET.Element, info: dict[str, Any]
) -> None:
    """Manifest'teki aero-scaling örneklerini üretilmiş XML'de kanılar.

    Kontrol zinciri (``verify_variant``'ın 7. adımı): her kayıtlı tablo
    üretilmiş XML'de bulunur; ilk/son α düğüm noktası manifest'teki
    ``alpha_first.new``/``alpha_last.new`` ile (4 ondalık biçim tavanıyla)
    tutarlıdır; değer-düzeltilmiş tablonun (CDDh) örnek hücresi manifest'teki
    ``value_sample.new`` ile (6 ondalık biçim tavanıyla) eşittir. Aynı
    muhasebe ``patches`` kanıt kalıbının aero-scaling karşılığıdır.
    """
    for record in info["tables"]:
        name = str(record["function"])
        table = _find_function_table(aircraft_root, name)
        _cols, rows = _parse_table_data(table, f"verify aero-scaling/{name}")
        if not rows:
            raise ValueError(f"verify aero-scaling/{name}: satır yok")
        first_new = float(record["alpha_first"]["new"])
        last_new = float(record["alpha_last"]["new"])
        if abs(rows[0][0] - first_new) > 5e-5:
            raise ValueError(
                f"verify aero-scaling/{name}: ilk α düğümü uyuşmuyor "
                f"(beklenen {first_new}, üretilen {rows[0][0]})"
            )
        if abs(rows[-1][0] - last_new) > 5e-5:
            raise ValueError(
                f"verify aero-scaling/{name}: son α düğümü uyuşmuyor "
                f"(beklenen {last_new}, üretilen {rows[-1][0]})"
            )
        sample = record.get("value_sample")
        if sample is not None:
            row = rows[int(sample["row_index"])]
            actual = row[1][int(sample["column_index"])]
            expected = float(sample["new"])
            if abs(actual - expected) > 5e-7:
                raise ValueError(
                    f"verify aero-scaling/{name}: örnek hücre uyuşmuyor "
                    f"(beklenen {expected}, üretilen {actual})"
                )


def _verify_engine_patch(out_dir_path: Path, info: dict[str, Any]) -> None:
    """Manifest ``engine_patch`` bloğunu üretilen motor dosyasında kanılar.

    Kontrol zinciri (``verify_variant``'ın 8. adımı): motor dosyası diskte
    durur (sha256 zaten genel imza döngüsünde denetlenir), well-formed'dır
    ve beş etiketin değeri manifest ``values`` kaydıyla örtüşür (etiketler
    6 ondalık yazıldığından tolerans 1e-6'dır). ``values`` stok şablondan
    okunduğu için kimlik (Gen 0) kaydı da burada kanılanır.
    """
    engine_file = out_dir_path / str(info["engine_file"])
    try:
        text = engine_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"engine_patch dosyası okunamadı: {engine_file} ({exc})") from exc
    try:
        minidom.parseString(text)
    except Exception as exc:  # well-formedilik her hata türünde yalanlanır
        raise ValueError(f"{engine_file} well-formed değil: {exc}") from exc
    actual = _engine_tag_values(text, _ENGINE_PATCH_TAGS)
    for tag, expected in sorted(info["values"].items()):
        if tag not in actual:
            raise ValueError(f"engine_patch doğrulaması: <{tag}> etiketi motor dosyasında yok")
        if abs(actual[tag] - float(expected)) > 1e-6:
            raise ValueError(
                f"engine_patch doğrulanamadı: {tag} beklenen={expected} gerçek={actual[tag]}"
            )


def verify_variant(report: dict[str, Any]) -> bool:
    """Üretilen varyantı doğrular (self-check): imza + well-formed + patch.

    Kontrol zinciri:

    1. ``report["sha256"]`` manifestindeki her dosya diskte aynı içerikle
       duruyor mu (imza bütünlüğü)?
    2. Üretilen aircraft ve reset XML'leri ``xml.dom.minidom`` ile
       well-formed mı?
    3. ``report["patches"]`` kayıtlarındaki her alan, üretilen dosyada
       gerçekten yazılan değeri taşıyor mu (patch kanıtı)?
    4. Kaldırılan pointmass'lar gerçekten yok mu ve varsa payload
       nokta-kütlesi/reset property'si gerçekten duruyor mu?
    5. Additif kütle muhasebesi: ``emptywt + Σ pointmass`` beklenen toplam
       boş kütleye eşit mi (JSBSim'in yükleyeceği ağırlık)?
    6. CG düğüm konumu rapordaki ``variant_x_in`` ile tutarlı mı?
    7. Aero-scaling aktifse manifest'teki tablo örnekleri üretilmiş XML'de
       gerçekten yazılı mı (``_verify_aero_scaling_tables``)?
    8. Engine-patch aktifse motor dosyası well-formed mı ve etiket değerleri
       manifest ``engine_patch.values`` ile örtüşüyor mu
       (``_verify_engine_patch``)?

    Args:
        report: ``export_f16_variant`` tarafından döndürülen rapor sözlüğü.

    Returns:
        ``True`` — tüm kontroller geçti.

    Raises:
        ValueError: Herhangi bir kontrol başarısız olursa (Türkçe mesaj).
        KeyError: Raporda beklenen anahtar eksikse.
    """
    out_dir_path = Path(report["out_dir"])
    manifest: dict[str, str] = report["sha256"]
    for relative, expected in sorted(manifest.items()):
        candidate = out_dir_path / relative
        if not candidate.is_file():
            raise ValueError(f"manifest dosyası yok: {candidate}")
        actual = _sha256_file(candidate)
        if actual != expected:
            raise ValueError(
                f"sha256 uyuşmuyor: {relative} beklenen={expected} gerçek={actual}"
            )

    for key in ("aircraft_xml", "reset_xml"):
        xml_file = out_dir_path / report["files"][key]
        try:
            minidom.parseString(xml_file.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"{xml_file} well-formed değil: {exc}") from exc

    aircraft_root = _parse_preserving(
        out_dir_path / report["files"]["aircraft_xml"]
    ).getroot()
    for entry in report["patches"]:
        node = aircraft_root.find(entry["field"])
        if node is None:
            raise ValueError(f"patch alanı üretilen XML'de yok: {entry['field']}")
        actual = _number(node, f"verify {entry['field']}")
        if abs(actual - float(entry["new"])) > 1e-9:
            raise ValueError(
                f"patch doğrulanamadı: {entry['field']} beklenen={entry['new']} "
                f"gerçek={actual}"
            )

    for name in report["removed_pointmasses"]:
        still = aircraft_root.findall(f"mass_balance/pointmass[@name='{name}']")
        if still:
            raise ValueError(f"kaldırılması gereken pointmass hâlâ duruyor: {name}")

    mass_balance = _require_node(aircraft_root, "mass_balance", "üretilen varyant")
    weights = [_number(node, "verify pointmass/weight")
               for node in mass_balance.findall("pointmass/weight")]
    total_lb = _number(
        _require_node(mass_balance, "emptywt", "üretilen varyant"), "verify emptywt"
    ) + sum(weights)
    if abs(total_lb - float(report["expected_empty_lb"])) > 0.02:
        raise ValueError(
            f"additif kütle muhasebesi bozuk: emptywt+Σpointmass={total_lb} lb, "
            f"beklenen={report['expected_empty_lb']} lb"
        )

    payload_info = report["payload"]
    if payload_info is not None:
        found = aircraft_root.findall("mass_balance/pointmass[@name='payload-bay']")
        if not found:
            raise ValueError("payload pointmass satırı üretilen XML'de yok")
        reset_root = _parse_preserving(
            out_dir_path / report["files"]["reset_xml"]
        ).getroot()
        property_nodes = [
            node
            for node in reset_root.findall("property")
            if (node.text or "").strip() == payload_info["property"]
        ]
        if not property_nodes:
            raise ValueError(
                f"reset dosyasında {payload_info['property']} property'si yok"
            )
        if property_nodes[0].get("value") != payload_info["value_text"]:
            raise ValueError(
                "reset payload değeri uyuşmuyor: beklenen="
                f"{payload_info['value_text']} gerçek={property_nodes[0].get('value')}"
            )

    cg_info = report["cg"]
    cg_node = aircraft_root.find("mass_balance/location[@name='CG']/x")
    if cg_node is None:
        raise ValueError("üretilen varyantta CG x düğümü yok")
    actual_x = _number(cg_node, "verify CG x")
    if abs(actual_x - float(cg_info["variant_x_in"])) > 1e-3:
        raise ValueError(
            f"CG düğüm konumu uyuşmuyor: beklenen={cg_info['variant_x_in']} "
            f"gerçek={actual_x}"
        )

    aero_scaling_info = report.get("aero_scaling")
    if aero_scaling_info is not None:
        _verify_aero_scaling_tables(aircraft_root, aero_scaling_info)

    engine_patch_info = report.get("engine_patch")
    if engine_patch_info is not None:
        _verify_engine_patch(out_dir_path, engine_patch_info)
    return True
