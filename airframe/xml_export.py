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
payload-taşıyıcı reset dosyası yazar. Patch dışındaki her şey (FCS, tanklar,
``STRUCTURE`` kontaklar; aero-scaling dışındaki 16 aero fonksiyonu) aynen
korunur; atalet tensörü kütle/açıklık oranıyla ölçeklenir (ankrajda no-op).
İniş takımı patch'i oran-ölçeklemedir: ``gear_height_m`` mutlak
yazılmaz, yalnız ``type="BOGEY"`` kontak z'leri Gen 0 ankrajlı çarpanla
ölçeklenir. ``verify_variant`` üretim sonrası self-check yapar (well-formed +
sha256 + patch kanıtı). Şablon katmanının ilk parçaları ``mass_balance_xml``
ve ``reset_payload_xml`` burada durur; ``jsbsim_model_name`` deterministik
model adı üretir. ``export_jsbsim_xml`` (sıfırdan ``fdm_config`` üretimi)
hâlâ Faz 1 stub'ıdır.

**Aero-scaling katmanı (``aero_scaling=True``, Faz 3 devamı + W10-PHYS):**
stok f16'nın 41 aero fonksiyonu sabit kalırsa geometri büyüyen varyant eski
katsayılarla uçar (gece bulgusu). Bu katman ``analyze_wing`` (gerçek VLM) ile
yeni geometrinin CL_α/CD0/k'sını ölçer ve **stok tabloları geometriyle
ölçekler**: (1) **24 α-eksenli tablo** (5 LIFT + W10-PHYS ile eklenen 19
LIFT dışı korunan tablo: CmDh, CmDsb, Cmq, Clp, Clr, Clb, Clda, Cldr, Cnb,
Cnp, Cnr, Cnda, Cndr, CYp, CYr, CDDlef, CDDsb, CDq, CDq_Dlef) α düğümleri
``α × (CLα_stock/CLα_new) + shift`` ile dönüştürülür (değerler korunur; 2B
α×δe / α×β tablolarında yalnız α ekseni değişir → tüm türevler yeni CLα haritası
ve kamber/burulma kaymasıyla uyumlu kalır); morph VLM ``Δcm0`` değeri CmDh
değerlerine sabit ofset yazılır (``ΔCLmax`` yalnız manifestte raporlanır);
(2) poları taşıyan ``CDDh`` tablosuna sabit CD0 ofseti + ``Δk·CL²`` düzeltmesi
yazılır (indüklenmiş dip, VLM k farkıyla hizalanır) ve α ekseni CL eğrisiyle
eşlenmiş kalır. Ölçek oranları manifest'e yazılır; **korunan 16 fonksiyon**
(9 Mach tablosu, yer etkisi kCLge ve 6 sabit değer fonksiyonu) dokunulmadan
kalır. Dürüst sınır: 41 fonksiyonun tamamı VLM'le yeniden YAZILMAZ — tablolar
GEOMETRİYLE ÖLÇEKLENİR; VLM yalın kanat olduğundan düzeltmeler referans
geometriye göre **fark** (delta) olarak uygulanır (sistematik solver
yanlılığı oranda sönümlenir). Üretim deterministiktir: aynı tanım + aynı
kwargs → birebir aynı baytlar.

**W10-PHYS fizik bağlama katmanı (varsayılanlarda no-op → bayt-eşit):**
(1) **Atalet tensörü:** ``mass_balance/ixx,iyy,izz,ixz`` (SLUG*FT2) kütle ve
açıklık oranıyla ölçeklenir: ``Ixx=Ixx0·(m/m0)·r²``, ``Iyy=Iyy0·(m/m0)``,
``Izz=Izz0·(m/m0)``, ``Ixz=Ixz0·(m/m0)·r`` (m0=7900 kg, b0=9.96 m; ankrajda
çarpan 1); (2) **``control_surface_scale``** (bant 0.6–1.6): kontrol türevi
tabloları (δe CLDh/CmDh yalnız δe farkı; δa/δr tabloları + CYdr tümü) ×cs;
FCS ``aerosurface_scale range`` dokunulmaz (çift sayım yok); (3)
**``tail_volume_ratio``** (ankraj 0.72): kuyruk etkinliği (δe farkı, Cmq, Cnb,
Cndr/Cldr + CYdr, metrics htailarea/vtailarea) ×max(ratio/0.72, 0); 0 =
tailless sıfıra kırpar; (4) **motor ``count``:** toplam itki
``count × max_thrust_n``; ``<engine>/<thruster>`` bloğu count kez klonlanır
(y simetrik ±0.12·span); count=1 no-op. Manifest yeni blokları: ``inertia``,
``control_surface_scale``, ``tail_volume_ratio``, ``propulsion``.

**Motor itki kapısı (``engine_patch=True``, Faz 2 devamı):** stok varyantta
motor dosyası (``engine/F100-PW-229.xml``) aynen kopyalanır; bu kapı tanımın
itki kollarını **motor dosyasına yazar**: ``milthrust``/``maxthrust`` motor
başına ``per_engine_thrust_scale = thrust_scale / count`` çarpanıyla
(``thrust_scale = count × max_thrust_n / Gen0_129000_N`` toplam ölçek; bant
0.30–1.60 bu toplam üzerinden denetlenir — tek motor 76000 N = 0.589 ve
``example()`` 2×76000 N = 1.178 ikisi de bant içi; W12.1 kullanıcı bulgusu:
eski dar 0.7–1.3 bandı 76 kN varsayılanını dışarıda bırakıp stok 129 kN'un
uçmasına yol açıyordu), ``tsfc``/``atsfc`` ``sfc_scale`` ile, ``bypassratio`` ise tanımın
``engine.spool_tau_s`` değerinden ölçülmüş FGSpoolUp yasasıyla (aşağıda)
çevrilerek. Yama metin-düzeyi regex cerrahisidir (``_build_reset_text``
geleneği): biçimlendirme ve yorumlar korunur, yalnız beş etiketin değeri
değişir. Kimlik denetimi sayısaldır: hesaplanan beş değer stok değerlere
eşitse (Gen 0: count=1, ölçek 1, ``spool_tau_s``/``sfc_scale`` ``None``)
dosya **bayt-bayt** korunur.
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

import copy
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
    "CONTROL_SURFACE_SCALE_BAND",
    "ENGINE_SFC_SCALE_BAND",
    "ENGINE_SPOOL_TAU_BAND_S",
    "ENGINE_THRUST_SCALE_BAND",
    "GEN0_SPOOL_TAU_S",
    "EnginePatchResult",
    "bypass_ratio_from_spool_tau",
    "engine_patch_blocker",
    "export_engine_patch",
    "export_f16_variant",
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "locate_f16_xml",
    "locate_stock_engine_xml",
    "mass_balance_xml",
    "reset_payload_xml",
    "spool_tau_from_bypass_ratio",
    "total_thrust_scale",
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

#: Gen 0 sözleşme boş kütlesi (kg) ve kanat açıklığı (m) — atalet tensörü oran-
#: ölçeklemesinin ankrajı (W10-PHYS): m/m0 kütle, r = b/b0 açıklık oranı.
_GEN0_EMPTY_MASS_KG: float = float(F16_GEN0_SOURCE["mass"]["empty_kg"])
_GEN0_WINGSPAN_M: float = float(F16_GEN0_SOURCE["geometry"]["wingspan_m"])

#: Atalet düğümlerinin birimi ve alan adları (kaynak f16.xml: SLUG*FT2;
#: ``negated_crossproduct_inertia="true"`` işareti JSBSim'e aittir — yazılan
#: ixz kaynak işaretiyle ölçeklenir, işaret çevrilmez).
_INERTIA_UNIT: str = "SLUG*FT2"
_INERTIA_FIELDS: tuple[str, ...] = ("ixx", "iyy", "izz", "ixz")
_INERTIA_VALUE_DIGITS: int = 4

#: Gen 0 sözleşme kuyruk hacim oranı — ``tail_volume_ratio`` ölçeğinin ankrajı
#: (0.72 → çarpan 1.0; 0 → tailless, kuyruk türevleri sıfıra kırpılır).
_GEN0_TAIL_VOLUME_RATIO: float = float(F16_GEN0_SOURCE["geometry"]["tail_volume_ratio"])

#: Gen 0 sözleşme kontrol yüzeyi ölçeği (1.0 → çarpan 1.0).
_GEN0_CONTROL_SURFACE_SCALE: float = float(
    F16_GEN0_SOURCE["geometry"]["control_surface_scale"]
)

#: Kontrol yüzeyi ölçeği evrim bandı (``limit_box.DEFAULT_LIMIT_BOX`` ile aynı
#: değer: 0.6–1.6). Bant dışı tanım sessizce kırpılmaz — ``ValueError``.
CONTROL_SURFACE_SCALE_BAND: tuple[float, float] = (0.6, 1.6)

#: Çok motorlu varyantta thruster y yan ofseti: komşu motorlar arası açıklık
#: kesri (× ``wingspan_m``). count=2 → y = ±0.06·b (example: ±0.5976 m),
#: count=1 → 0 (hiçbir düğüme dokunulmaz).
_ENGINE_LATERAL_SPACING_FRACTION: float = 0.12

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
#: ondalık; CDDh/değer-düzeltilmiş tablolar 6 ondalık.
_AERO_KNOT_DIGITS: int = 4
_AERO_CD_VALUE_DIGITS: int = 6

#: Kontrol türevi tabloları (W10-PHYS): δe (CLDh/CmDh — yalnız δe'ye bağlı
#: fark; δe=0 kolonu kanat-gövde tabanıdır ve korunur), δa ve δr tabloları
#: ``control_surface_scale`` çarpanıyla ölçeklenir. FCS ``aerosurface_scale``
#: ``range`` değerleri DOKUNULMAZ (çift sayım yok).
_AERO_ELEVATOR_TABLES: tuple[str, ...] = (
    "aero/coefficient/CLDh",
    "aero/coefficient/CmDh",
)
_AERO_AILERON_TABLES: tuple[str, ...] = (
    "aero/coefficient/Clda",
    "aero/coefficient/Clda_M",
    "aero/coefficient/Cnda",
    "aero/coefficient/Cnda_M",
)
_AERO_RUDDER_TABLES: tuple[str, ...] = (
    "aero/coefficient/Cldr",
    "aero/coefficient/Cldr_M",
    "aero/coefficient/Cndr",
    "aero/coefficient/Cndr_M",
)
#: Sabit değerli rudder türevi (tablo değil ``<value>``): CS × kuyruk çarpanı.
_AERO_RUDDER_CONSTANT: str = "aero/coefficient/CYdr"

#: Kuyruk hacim oranı ölçeğinin uygulandığı kuyruk etkinliği tabloları:
#: yatay kuyruk (δe farkı CLDh/CmDh + pitch sönümü Cmq ∝ S_t·l_t²) ve dikey
#: kuyruk (Cnb, Cndr/Cndr_M, Cldr/Cldr_M, CYdr sabiti). ``tail_volume_ratio``
#: tek skaler olduğundan H ve V kuyruk etkinliği birlikte ölçeklenir.
_AERO_TAIL_WHOLE_TABLES: tuple[str, ...] = (
    "aero/coefficient/Cmq",
    "aero/coefficient/Cnb",
    "aero/coefficient/Cndr",
    "aero/coefficient/Cndr_M",
    "aero/coefficient/Cldr",
    "aero/coefficient/Cldr_M",
)

#: aero-scaling kapsamına W10-PHYS ile eklenen α-eksenli 19 tablo (LIFT dışı
#: eksenler). α düğümleri aynı ``×mult + shift`` dönüşümüne girer; değerler
#: korunur (CmDh'ye ayrıca Δcm0 sabit ofseti eklenir).
_AERO_EXTENDED_ALPHA_FUNCTIONS: tuple[str, ...] = (
    "aero/coefficient/CmDh",
    "aero/coefficient/CmDsb",
    "aero/coefficient/Cmq",
    "aero/coefficient/Clp",
    "aero/coefficient/Clr",
    "aero/coefficient/Clb",
    "aero/coefficient/Clda",
    "aero/coefficient/Cldr",
    "aero/coefficient/Cnb",
    "aero/coefficient/Cnp",
    "aero/coefficient/Cnr",
    "aero/coefficient/Cnda",
    "aero/coefficient/Cndr",
    "aero/coefficient/CYp",
    "aero/coefficient/CYr",
    "aero/coefficient/CDDlef",
    "aero/coefficient/CDDsb",
    "aero/coefficient/CDq",
    "aero/coefficient/CDq_Dlef",
)
#: Δcm0 ofsetinin yazıldığı moment tablosu.
_AERO_CM_TABLE: str = "aero/coefficient/CmDh"

#: aero-scaling'in dokunmadığı 16 fonksiyon: 9 Mach tablosu, yer etkisi
#: (kCLge) ve 6 sabit değer fonksiyonu (CYdr kontrol/kuyruk bloğunda ayrıca
#: ölçeklenebilir; aero-scaling kapsamı dışıdır).
_AERO_KEPT_FUNCTIONS: tuple[str, ...] = (
    "aero/coefficient/CDmach",
    "aero/coefficient/CYb_M",
    "aero/coefficient/Clb_M",
    "aero/coefficient/Clda_M",
    "aero/coefficient/Cldr_M",
    "aero/coefficient/Cma_M",
    "aero/coefficient/Cnb_M",
    "aero/coefficient/Cnda_M",
    "aero/coefficient/Cndr_M",
    "aero/function/kCLge",
    "aero/coefficient/CDDflaps",
    "aero/coefficient/CDgear",
    "aero/coefficient/CLDflaps",
    "aero/coefficient/CYb",
    "aero/coefficient/CYDa",
    "aero/coefficient/CYdr",
)


def _find_function(root: ET.Element, function_name: str) -> ET.Element:
    """``<aerodynamics>`` içinde adıyla fonksiyonu bulur (eksen bağımsız).

    Raises:
        ValueError: Aerodinamik bloğu ya da fonksiyon yoksa (beklenmedik
            şablon; Türkçe mesaj).
    """
    aerodynamics = _require_node(root, "aerodynamics", "kaynak f16.xml")
    for function in aerodynamics.iter("function"):
        if (function.get("name") or "") == function_name:
            return function
    raise ValueError(f"aerodynamics içinde fonksiyon bulunamadı: {function_name}")


def _find_function_table(root: ET.Element, function_name: str) -> ET.Element:
    """``<aerodynamics>`` içinde adıyla fonksiyonu bulur ve ilk ``<table>``'ını döndürür.

    Raises:
        ValueError: Aerodinamik bloğu ya da fonksiyon/tablosu yoksa (beklen-
            medik şablon; Türkçe mesaj).
    """
    function = _find_function(root, function_name)
    # <table>, fonksiyonun <product> altındadır (stok f16 düzeni):
    # descendant-arama gereklidir; yalnız direkt çocuk araması boşa düşer.
    table = function.find(".//table")
    if table is None:
        raise ValueError(f"{function_name}: <table> öğesi yok")
    return table


def _function_axis_name(root: ET.Element, function_name: str) -> str | None:
    """Fonksiyonun bağlı olduğu ``<axis name=...>`` adını döndürür (yoksa ``None``)."""
    aerodynamics = _require_node(root, "aerodynamics", "kaynak f16.xml")
    for axis in aerodynamics.findall("axis"):
        for function in axis.findall("function"):
            if (function.get("name") or "") == function_name:
                return axis.get("name") or ""
    return None


def _alpha_axis_layout(table: ET.Element, where: str) -> str:
    """Tabloda α ekseninin konumunu döndürür: ``"row"`` (satır başlığı) ya da
    ``"column"`` (kolon başlığı).

    Stok f16'da tüm α tablolarında α **satır** eksenidir (2B tablolarda
    ``<independentVar lookup="row">aero/alpha-rad</independentVar>``; ör.
    α×β Clb/Clda/Cnb, α×δe CLDh/CmDh/CDDh). Yine de yön ``independentVar``
    ``lookup`` özniteliğinden okunur — eksen sırası farklı bir şablon sessizce
    yanlış eksene uygulanmaz.

    Raises:
        ValueError: Tabloda α bağımsız değişkeni yoksa ya da düzen beklenmedikse.
    """
    ivars = table.findall("independentVar")
    names = [(var.text or "").strip() for var in ivars]
    if _AERO_ALPHA_VAR not in names:
        raise ValueError(f"{where}: tabloda {_AERO_ALPHA_VAR} bağımsız değişkeni yok")
    if len(names) == 1:
        return "row"
    if len(names) != 2:
        raise ValueError(f"{where}: beklenmedik bağımsız değişken sayısı: {len(names)}")
    alpha_index = names.index(_AERO_ALPHA_VAR)
    lookups = [(var.get("lookup") or "").strip().lower() for var in ivars]
    if lookups[alpha_index] in ("row", "column"):
        return "row" if lookups[alpha_index] == "row" else "column"
    if all(not item for item in lookups):
        # lookup özniteliği yoksa ET sırası: ilk değişken satır, ikincisi kolon.
        return "row" if alpha_index == 0 else "column"
    raise ValueError(f"{where}: α ekseni belirlenemedi (lookup={lookups})")


def _scale_alpha_axis(
    cols: tuple[float, ...] | None,
    rows: list[tuple[float, tuple[float, ...]]],
    layout: str,
    multiplier: float,
    shift_rad: float,
    where: str,
) -> tuple[tuple[float, ...] | None, list[tuple[float, tuple[float, ...]]]]:
    """α eksen düğümlerini ``×multiplier + shift_rad`` ile dönüştürür.

    Yalnız α'ya ait başlıklar değişir; diğer eksen (β/δe kolonları) ve
    değerler aynen kalır. Dönüşüm sonrası eksen kesin artan olmalıdır.
    """
    if layout == "row":
        scaled_rows = [(header * multiplier + shift_rad, values) for header, values in rows]
        headers = [round(header, _AERO_KNOT_DIGITS) for header, _ in scaled_rows]
        if any(b <= a for a, b in pairwise(headers)):
            raise ValueError(
                f"{where}: ölçekli α düğüm noktaları benzersiz/artan değil "
                f"(çarpan {multiplier:.6g})"
            )
        return cols, scaled_rows
    if cols is None:
        raise ValueError(f"{where}: α kolon ekseni için kolon başlığı yok")
    scaled_cols = tuple(col * multiplier + shift_rad for col in cols)
    headers = [round(col, _AERO_KNOT_DIGITS) for col in scaled_cols]
    if any(b <= a for a, b in pairwise(headers)):
        raise ValueError(
            f"{where}: ölçekli α düğüm noktaları benzersiz/artan değil "
            f"(çarpan {multiplier:.6g})"
        )
    return scaled_cols, rows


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
      tüm α-eksenli tabloların α düğümlerine toplam kaydırma olarak eklenir.
    * ``delta_cm0``: VLM planform sıfır-moment farkı (``ΔCm0``); ``CmDh``
      tablosunun tüm değerlerine sabit ofset olarak eklenir (W10-PHYS).
    * ``delta_cl_max``: NeuralFoil ``ΔCLmax``; yalnız manifestte raporlanır
      (uygulanmaz — gerekçe ``notes`` içinde).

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
            "delta_cm0_offset": _finite_round(effects["delta_cm0"], 8),
            "delta_cl_max_manifest_only": _finite_round(effects["delta_cl_max"], 8),
        },
        "method": (
            "NeuralFoil (kamber/kalınlık → ΔCD0/ΔCL0/ΔCLmax) + AeroSandbox VLM "
            "yalın kanat (taper/burulma → CLα oranı, Δα0, Δk, ΔCDi, ΔCm0); taban BASE_GENES"
        ),
        "notes": [
            "ΔCD0 NeuralFoil profil ölçümüdür; stok VLM CD0 farkına eklenir",
            "Δk VLM polar fit farkıdır; CDDh'ye Δk·CL² olarak yazılır",
            (
                "Δα0 = VLM burulma kayması + kamber CL0 kayması (−ΔCL0/CLα); "
                "tüm α-eksenli tabloların (5 LIFT + 19 korunan) ve CDDh α düğümlerine "
                "toplam kaydırma olarak eklenir"
            ),
            (
                "Δcm0 (VLM planform) CmDh tablosunun tüm değerlerine sabit ofset "
                "olarak eklenir (δe=0 dâhil)"
            ),
            (
                "ΔCLmax (NeuralFoil) yalnız manifestte raporlanır, tabloya "
                "UYGULANMAZ: 2B profil ΔCLmax'ı 3B sonlu kanada doğrudan taşınamaz; "
                "CLDh'ye dikey ofset trim/cruise CL'ini bozar (stall kapısı W11)"
            ),
            "dürüst sınır: VLM yalın kanat (gövde/kuyruk yok), NeuralFoil 2B profil",
        ],
    }
    applied: dict[str, float] = {
        "cl_alpha_ratio": cl_alpha_morph_ratio,
        "cd0_offset": float(effects["delta_cd0"]),
        "k_correction": float(effects["delta_k_induced"]),
        "alpha_axis_shift_rad": float(alpha_axis_shift_rad),
        "delta_cm0": float(effects["delta_cm0"]),
        "delta_cl_max": float(effects["delta_cl_max"]),
    }
    return block, applied


def _patch_aero_scaling(
    root: ET.Element, definition: AircraftDefinition
) -> dict[str, Any]:
    """Stok f16 aero tablolarını VLM ölçümleriyle geometrik ölçekler.

    Zincir: ``analyze_wing`` (gerçek VLM) yeni geometri + Gen 0 çapa
    geometrisi için koşturulur → oranlar/deltalar çıkarılır → stok tablolar
    düzeltilir (W10-PHYS kapsamı):

    1. **α eksenli 24 tablo (5 LIFT + 19 LIFT dışı korunan):** her tablonun
       α düğümleri ``α × α_axis_multiplier + α_axis_shift_rad`` ile
       dönüştürülür; değerler korunur. 2B tablolarda (α×δe, α×β) yalnız α
       ekseni değişir (eksen yönü ``independentVar`` ``lookup``'ından okunur).
       Böylece tüm türev tabloları yeni ``CLα`` ölçeği + kamber/burulma
       kaymasıyla aynı α haritasında kalır (statik marj tutarlı).
    2. **Δcm0 (morph VLM):** ``definition.morph_genes`` doluysa VLM planform
       ``delta_cm0`` değeri ``CmDh`` tablosunun tüm hücrelerine sabit ofset
       olarak eklenir (kimlikte 0 → dokunulmaz).
    3. **CD polar hizalaması:** ``CDDh``'nin α ekseni aynı çarpanla
       yeniden örneklenir (CL↔CD eşleniği korunur), her hücreye ``ΔCD0``
       sabit ofseti ve ``Δk·CL_pair²`` düzeltmesi yazılır.
    4. **Korunan 16 fonksiyon:** 9 Mach tablosu (CDmach, CYb_M, Clb_M,
       Clda_M, Cldr_M, Cma_M, Cnb_M, Cnda_M, Cndr_M), yer etkisi kCLge ve 6
       sabit değer fonksiyonu (CDDflaps, CDgear, CLDflaps, CYb, CYDa, CYdr)
       aero-scaling tarafından değiştirilmez (CYdr kontrol/kuyruk bloğunda
       ayrıca ölçeklenebilir).

    **Morfoloji geri beslemesi (``definition.morph_genes`` doluysa):** yukarıdaki
    geometri ölçeklemesine ek olarak NeuralFoil (kamber/kalınlık → ΔCD0, ΔCL0,
    ΔCLmax) ve VLM (taper/burulma → CLα oranı, Δα0, Δk, ΔCm0) deltaları eklenir:
    ``cl_alpha_ratio`` çarpılır, ``cd0_offset``/``k_correction`` toplanır,
    ``delta_cm0`` CmDh değerlerine yazılır ve α düğümleri
    ``α × mult + Δα0`` ile kaydırılır. ``ΔCLmax`` yalnız manifestte raporlanır
    (uygulanmaz). ``morph_genes`` ``None`` ise bu dal hiç çalışmaz — mevcut
    davranış (kimlik kısa devresi dâhil) bayt-bayt aynıdır.

    Katsayılar manifest'e yazılır; ``CL_pair`` eş tablosundan gelmezse
    beklenmedik şablon ``ValueError`` ile yalanlanır.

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
    delta_cm0 = 0.0
    delta_cl_max = 0.0
    morph_block: dict[str, Any] | None = None
    if definition.morph_genes is not None:
        morph_block, morph_applied = _morph_manifest_block(definition, cl_alpha_new)
        cl_alpha_ratio *= morph_applied["cl_alpha_ratio"]
        cd0_offset += morph_applied["cd0_offset"]
        k_correction += morph_applied["k_correction"]
        alpha_axis_shift_rad = morph_applied["alpha_axis_shift_rad"]
        delta_cm0 = morph_applied["delta_cm0"]
        delta_cl_max = morph_applied["delta_cl_max"]
        if cl_alpha_ratio <= 0.0 or not math.isfinite(cl_alpha_ratio):
            raise ValueError(f"aero-scaling: morph sonrası CL_α oranı geçersiz: {cl_alpha_ratio}")
        if not math.isfinite(alpha_axis_shift_rad):
            raise ValueError(f"aero-scaling: morph α kayması sonlu değil: {alpha_axis_shift_rad}")
        if not math.isfinite(delta_cm0):
            raise ValueError(f"aero-scaling: morph Δcm0 sonlu değil: {delta_cm0}")
        if not math.isfinite(delta_cl_max):
            raise ValueError(f"aero-scaling: morph ΔCLmax sonlu değil: {delta_cl_max}")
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
        and abs(delta_cm0) <= 1e-12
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
                "alpha_axis_shift_rad": alpha_axis_shift_rad,
                "delta_cm0": delta_cm0,
                "delta_cl_max_manifest_only": delta_cl_max,
            },
            "tables": [],
            "tables_applied_count": 0,
            "kept": list(_AERO_KEPT_FUNCTIONS),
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
            identity["morph_genes"] = morph_block
            identity["notes"].append(
                "morph_genes taban (BASE_GENES) değerlerinde: morph deltaları "
                "0'a çöktü, tablolara dokunulmadı"
            )
        return identity

    cl_table = _find_function_table(root, _AERO_CL_POLAR_FUNCTION)
    cd_table = _find_function_table(root, _AERO_CD_POLAR_FUNCTION)
    cl_cols, cl_rows = _parse_table_data(
        cl_table, f"aero-scaling/{_AERO_CL_POLAR_FUNCTION}"
    )
    elevator_idx = _zero_column_index(cl_cols or (), "aero-scaling/CLDh δe kolonu")

    table_records: list[dict[str, Any]] = []
    scaled_functions: set[str] = set()

    def _record(
        name: str,
        old_cols: tuple[float, ...] | None,
        old_rows: list[tuple[float, tuple[float, ...]]],
        new_cols: tuple[float, ...] | None,
        new_rows: list[tuple[float, tuple[float, ...]]],
        *,
        layout: str,
        values_modified: bool,
        sample: dict[str, Any] | None,
        applied: dict[str, Any],
        value_digits: int,
    ) -> None:
        if layout == "row":
            old_first, old_last = old_rows[0][0], old_rows[-1][0]
            new_first, new_last = new_rows[0][0], new_rows[-1][0]
        else:
            if old_cols is None or new_cols is None:  # pragma: no cover — kolon düzeni
                raise ValueError(f"aero-scaling/{name}: kolon ekseni için başlık yok")
            old_first, old_last = old_cols[0], old_cols[-1]
            new_first, new_last = new_cols[0], new_cols[-1]
        table_records.append(
            {
                "function": name,
                "rows": len(old_rows),
                "columns": len(old_cols) if old_cols is not None else None,
                "alpha_axis": layout,
                "alpha_axis_multiplier": alpha_axis_multiplier,
                "alpha_axis_shift_rad": alpha_axis_shift_rad,
                "values_modified": values_modified,
                "value_digits": value_digits,
                "alpha_first": {
                    "old": old_first,
                    "new": round(new_first, _AERO_KNOT_DIGITS),
                },
                "alpha_last": {
                    "old": old_last,
                    "new": round(new_last, _AERO_KNOT_DIGITS),
                },
                "value_sample": sample,
                "applied": applied,
            }
        )

    def _scale_alpha_table(name: str, table: ET.Element) -> None:
        where = f"aero-scaling/{name}"
        cols, rows = _parse_table_data(table, where)
        layout = _alpha_axis_layout(table, where)
        new_cols: tuple[float, ...] | None = cols
        new_rows = rows
        values_modified = False
        sample: dict[str, Any] | None = None
        value_digits = _AERO_KNOT_DIGITS
        applied: dict[str, Any] = {
            "alpha_axis": True,
            "alpha_axis_multiplier": alpha_axis_multiplier,
            "alpha_axis_shift_rad": alpha_axis_shift_rad,
            "values": "kept",
        }
        if name == _AERO_CM_TABLE and abs(delta_cm0) > 0.0:
            if layout != "row":
                raise ValueError(
                    f"{where}: Δcm0 ofseti için α satır ekseni bekleniyordu ({layout})"
                )
            shifted_rows = [
                (header, tuple(value + delta_cm0 for value in values))
                for header, values in rows
            ]
            mid_index = len(rows) // 2
            sample_col = _zero_column_index(cols or (), f"{where} δe=0 kolonu")
            sample = {
                "row_index": mid_index,
                "column_index": sample_col,
                "row_alpha_old": rows[mid_index][0],
                "column_label_rad": cols[sample_col] if cols is not None else None,
                "old": rows[mid_index][1][sample_col],
                "new": round(
                    shifted_rows[mid_index][1][sample_col], _AERO_CD_VALUE_DIGITS
                ),
            }
            new_rows = shifted_rows
            values_modified = True
            value_digits = _AERO_CD_VALUE_DIGITS
            applied["values"] = "cm0_offset"
            applied["value_offset"] = delta_cm0
        scaled_cols, scaled_rows = _scale_alpha_axis(
            new_cols, new_rows, layout, alpha_axis_multiplier, alpha_axis_shift_rad, where
        )
        table.find("tableData").text = _format_table_data(
            scaled_cols, scaled_rows, value_digits=value_digits
        )
        _record(
            name,
            cols,
            rows,
            scaled_cols,
            scaled_rows,
            layout=layout,
            values_modified=values_modified,
            sample=sample,
            applied=applied,
            value_digits=value_digits,
        )
        scaled_functions.add(name)

    for name, table in _lift_alpha_tables(root):
        _scale_alpha_table(name, table)
    for name in _AERO_EXTENDED_ALPHA_FUNCTIONS:
        if name in scaled_functions:
            raise ValueError(f"aero-scaling: tablo iki kez listelendi: {name}")
        _scale_alpha_table(name, _find_function_table(root, name))

    aerodynamics = _require_node(root, "aerodynamics", "kaynak f16.xml")
    all_functions = [(node.get("name") or "?") for node in aerodynamics.iter("function")]
    expected_functions = (
        set(scaled_functions) | set(_AERO_KEPT_FUNCTIONS) | {_AERO_CD_POLAR_FUNCTION}
    )
    if set(all_functions) != expected_functions:
        unexpected = sorted(set(all_functions) - expected_functions)
        missing = sorted(expected_functions - set(all_functions))
        raise ValueError(
            "aero-scaling: beklenmedik aero fonksiyon kümesi "
            f"(fazla: {unexpected}, eksik: {missing})"
        )

    cd_cols, cd_rows = _parse_table_data(
        cd_table, f"aero-scaling/{_AERO_CD_POLAR_FUNCTION}"
    )
    if cd_cols is None or cl_cols is None:
        raise ValueError("aero-scaling: CDDh iki-boyutlu (α × δe) tablo olmalı")
    if len(cd_rows) != len(cl_rows) or cd_cols != cl_cols:
        raise ValueError(
            "aero-scaling: CDDh/CLDh ızgaraları uyuşmuyor (CL↔CD eşleniği yok)"
        )
    cd_layout = _alpha_axis_layout(cd_table, f"aero-scaling/{_AERO_CD_POLAR_FUNCTION}")
    if cd_layout != "row":
        raise ValueError("aero-scaling: CDDh α ekseni satır olmalı")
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
        cd_cols,
        cd_rows,
        cd_cols,
        cd_scaled,
        layout="row",
        values_modified=True,
        sample=cd_samples,
        applied={
            "alpha_axis": True,
            "alpha_axis_multiplier": alpha_axis_multiplier,
            "alpha_axis_shift_rad": alpha_axis_shift_rad,
            "values": "polar_cd0_k_delta",
            "cd0_offset": cd0_offset,
            "k_correction": k_correction,
        },
        value_digits=_AERO_CD_VALUE_DIGITS,
    )
    scaled_functions.add(_AERO_CD_POLAR_FUNCTION)

    scale_factors: dict[str, float] = {
        "cl_alpha_ratio": cl_alpha_ratio,
        "alpha_axis_multiplier": alpha_axis_multiplier,
        "cd0_offset": cd0_offset,
        "k_correction": k_correction,
        "alpha_axis_shift_rad": alpha_axis_shift_rad,
        "delta_cm0": delta_cm0,
        "delta_cl_max_manifest_only": delta_cl_max,
    }
    notes: list[str] = [
        (
            "W10-PHYS: 41 aero fonksiyonunun 24 α-eksenli tablosu (5 LIFT + 19 "
            "LIFT dışı) α düğümleri ×mult + shift ile dönüştürüldü; değerler "
            "korundu (CmDh'ye Δcm0 sabit ofseti eklendi); CDDh poları α eşleniği "
            "+ ΔCD0 + Δk·CL² ile hizalandı"
        ),
        (
            "korunan 16 fonksiyon: 9 Mach tablosu, kCLge (yer etkisi) ve 6 sabit "
            "değer fonksiyonu (CDDflaps, CDgear, CLDflaps, CYb, CYDa, CYdr)"
        ),
        (
            "dürüst sınır: VLM yalın kanattır; düzeltmeler Gen 0 çapa "
            "geometrisine göre FARK (delta) olarak uygulanır — sistematik "
            "solver yanlılığı oranda sönümlenir"
        ),
        (
            "ΔCLmax (NeuralFoil) yalnız manifestte raporlanır, CLDh'ye "
            "UYGULANMAZ: 2B profil ΔCLmax'ı 3B sonlu kanada taşınamaz; dikey "
            "ofset trim/cruise CL'ini bozar (stall kapısı W11)"
        ),
        (
            "determinizm: aynı tanım + aynı kwargs → birebir aynı baytlar "
            "(VLM deterministiktir; biçim sabit, zaman ölçümleri XML'e "
            "yazılmaz)"
        ),
    ]
    result: dict[str, Any] = {
        "enabled": True,
        "identity": False,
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
        "tables_applied_count": len(table_records),
        "kept": list(_AERO_KEPT_FUNCTIONS),
        "notes": notes,
    }
    if morph_block is not None:
        result["morph_genes"] = morph_block
        notes.append(
            "morph_genes aktif: NeuralFoil profil deltaları (ΔCD0/ΔCL0/ΔCLmax) + "
            "VLM planform deltaları (CLα oranı, Δα0, Δk, ΔCm0) aero tablolara işlendi; "
            "α düğümleri ×mult + Δα0 kaydırıldı, Δcm0 CmDh'ye eklendi; ΔCLmax yalnız "
            "manifestte; ayrıntı 'morph_genes' bloğunda"
        )
    return result


def _patch_control_and_tail(
    root: ET.Element, definition: AircraftDefinition, patches: list[dict[str, str]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``control_surface_scale`` + ``tail_volume_ratio``'yu aero tablolarına bağlar.

    W10-PHYS fizik bağlama katmanı (varsayılanlarda no-op → XML bayt-eşit):

    * **``control_surface_scale`` (cs; varsayılan 1.0, bant 0.6–1.6):** kontrol
      türevi tabloları ``cs`` çarpanıyla ölçeklenir — δa (``Clda``, ``Clda_M``,
      ``Cnda``, ``Cnda_M``), δr (``Cldr``, ``Cldr_M``, ``Cndr``, ``Cndr_M``)
      ve ``CYdr`` sabiti tüm değerleri ×cs; δe (``CLDh``, ``CmDh``) ise yalnız
      **δe'ye bağlı fark** ×cs (``değer(α,δe) = değer(α,0) + cs·(değer(α,δe) −
      değer(α,0))``) — δe=0 kolonu kanat-gövde tabanıdır (CLα, Cm0, statik
      marj) ve korunur. FCS ``aerosurface_scale`` ``range`` değerleri
      DOKUNULMAZ; böylece çift sayım olmaz ve δe tablo ızgarası (±0.436 rad)
      stok sınırında kalır.
    * **``tail_volume_ratio`` (varsayılan/ankraj 0.72):** çarpan
      ``max(ratio / 0.72, 0)`` — 0 (tailless) kuyruk türevlerini sıfıra
      kırpar. Kuyruk etkinliği: ``CLDh``/``CmDh`` δe farkı (yatay kuyruk
      elevatör etkisi), ``Cmq`` (yatay kuyruk pitch sönümü ∝ S_t·l_t²),
      ``Cnb``/``Cndr``/``Cndr_M``/``Cldr``/``Cldr_M``/``CYdr`` (dikey kuyruk
      türevleri). Toplam çarpan ``cs × tail`` (iki bağımsız fiziksel etki).
      Ayrıca ``metrics/htailarea`` ve ``metrics/vtailarea`` (FT2) ×tail
      ölçeklenir ve ``patches`` listesine yazılır.

    Varsayılan değerlerde (cs=1.0, ratio=0.72) hiçbir düğüme dokunulmaz.
    Değişen her tablo/sabit manifest bloklarında örnek hücre (``value_sample``)
    ve faktörlerle kaydedilir; ``verify_variant`` bunları XML'de kanıtlar.

    Args:
        root: Kaynak XML kökü (üzerinde yerinde değişiklik yapılır).
        definition: Sözleşme tanımı (``geometry`` kolları okunur).
        patches: ``_patch`` kayıt listesi (CYdr + metrics kayıtları eklenir).

    Returns:
        ``(control_surface_scale_bloğu, tail_volume_ratio_bloğu)``.

    Raises:
        ValueError: cs bant dışı/sonlu değilse, tail oranı negatifse ya da
            beklenen tablo/sabit şablonda yoksa (Türkçe mesaj).
    """
    geometry = definition.geometry
    cs_raw = geometry.control_surface_scale
    cs = _GEN0_CONTROL_SURFACE_SCALE if cs_raw is None else float(cs_raw)
    if not math.isfinite(cs):
        raise ValueError(f"control_surface_scale sonlu olmalı: {cs_raw!r}")
    cs_low, cs_high = CONTROL_SURFACE_SCALE_BAND
    if not cs_low - 1e-12 <= cs <= cs_high + 1e-12:
        raise ValueError(
            f"control_surface_scale bant dışı: {cs:.6g} (bant [{cs_low}, {cs_high}])"
        )
    if abs(cs - 1.0) <= 1e-12:
        cs = 1.0
    ratio = float(geometry.tail_volume_ratio)
    if not math.isfinite(ratio) or ratio < 0.0:
        raise ValueError(f"tail_volume_ratio negatif/sonlu değil olamaz: {ratio}")
    tail_factor = max(ratio / _GEN0_TAIL_VOLUME_RATIO, 0.0)
    if abs(tail_factor - 1.0) <= 1e-12:
        tail_factor = 1.0
    cs_factor = cs
    control_identity = cs_factor == 1.0
    tail_identity = tail_factor == 1.0

    control_block: dict[str, Any] = {
        "control_surface_scale": cs,
        "anchor": _GEN0_CONTROL_SURFACE_SCALE,
        "band": [cs_low, cs_high],
        "factor": cs_factor,
        "identity": control_identity,
        "modified": [],
        "notes": [
            (
                "δa/δr tabloları (Clda/Clda_M/Cnda/Cnda_M/Cldr/Cldr_M/Cndr/"
                "Cndr_M) ve CYdr sabiti ×cs; δe (CLDh/CmDh) yalnız δe'ye bağlı "
                "fark ×cs — δe=0 kolonu kanat-gövde tabanı korunur"
            ),
            "FCS aerosurface_scale range değerleri DOKUNULMAZ (çift sayım yok)",
            (
                "dürüst sınır: CYDa (aileron yan kuvvet sabiti) ve CDDh δe "
                "kolonları kontrol bloğu dışıdır"
            ),
        ],
    }
    tail_block: dict[str, Any] = {
        "tail_volume_ratio": ratio,
        "anchor": _GEN0_TAIL_VOLUME_RATIO,
        "factor": tail_factor,
        "identity": tail_identity,
        "tailless_zero_clamp": ratio == 0.0,
        "modified": [],
        "metrics": {},
        "notes": [
            (
                "kuyruk etkinliği çarpanı = max(tail_volume_ratio/0.72, 0); "
                "0 → tailless (kuyruk türevleri sıfıra kırpılır)"
            ),
            (
                "CLDh/CmDh yalnız δe farkı; Cmq (yatay kuyruk pitch sönümü) + "
                "Cnb/Cndr/Cndr_M/Cldr/Cldr_M/CYdr (dikey kuyruk) tamamı ölçeklenir"
            ),
            (
                "dürüst sınır: δe=0 kolonu ile CYβ/Clβ gibi gövde+kuyruk "
                "karışık türevler ölçeklenmez"
            ),
        ],
    }
    if control_identity and tail_identity:
        return control_block, tail_block

    targets: list[tuple[str, bool, bool, str, bool]] = []
    for name in _AERO_ELEVATOR_TABLES:
        targets.append((name, True, True, "elevator_delta", False))
    for name in _AERO_AILERON_TABLES:
        targets.append((name, True, False, "whole", False))
    for name in _AERO_RUDDER_TABLES:
        targets.append((name, True, name in _AERO_TAIL_WHOLE_TABLES, "whole", False))
    for name in _AERO_TAIL_WHOLE_TABLES:
        if name not in _AERO_RUDDER_TABLES:
            targets.append((name, False, True, "whole", False))
    targets.append((_AERO_RUDDER_CONSTANT, True, True, "constant", True))

    modified_entries: list[dict[str, Any]] = []
    for name, control_part, tail_part, mode, is_constant in targets:
        cf = cs_factor if control_part else 1.0
        tf = tail_factor if tail_part else 1.0
        factor = cf * tf
        if abs(factor - 1.0) <= 1e-12:
            continue
        if is_constant:
            function = _find_function(root, name)
            value_node = _require_node(function, "product/value", name)
            old_value = _number(value_node, f"{name}/value")
            new_value = old_value * factor
            axis_name = _function_axis_name(root, name)
            prefix = (
                f"aerodynamics/axis[@name='{axis_name}']"
                if axis_name is not None
                else "aerodynamics"
            )
            field = f"{prefix}/function[@name='{name}']/product/value"
            _patch(
                patches,
                field,
                value_node,
                new_value,
                digits=_AERO_CD_VALUE_DIGITS,
            )
            modified_entries.append(
                {
                    "function": name,
                    "kind": "value",
                    "mode": "constant",
                    "control_factor": cf,
                    "tail_factor": tf,
                    "factor": factor,
                    "field": field,
                    "value": {
                        "old": old_value,
                        "new": round(new_value, _AERO_CD_VALUE_DIGITS),
                    },
                }
            )
            continue
        table = _find_function_table(root, name)
        where = f"control-tail/{name}"
        cols, rows = _parse_table_data(table, where)
        if mode == "elevator_delta":
            if cols is None:
                raise ValueError(f"{where}: δe kolonu için 2B (α × δe) tablo bekleniyordu")
            zero_idx = _zero_column_index(cols, f"{where} δe=0 kolonu")
            new_rows: list[tuple[float, tuple[float, ...]]] = []
            for header, values in rows:
                base = values[zero_idx]
                new_rows.append(
                    (
                        header,
                        tuple(base + factor * (value - base) for value in values),
                    )
                )
            sample_row = len(rows) // 2
            sample_col = len(cols) - 1
            if sample_col == zero_idx:
                sample_col = 0 if zero_idx != 0 else len(cols) - 1
        else:
            new_rows = [
                (header, tuple(factor * value for value in values))
                for header, values in rows
            ]
            sample_row = len(rows) // 2
            sample_col = 0
            if cols is not None:
                try:
                    sample_col = _zero_column_index(cols, where)
                except ValueError:
                    sample_col = 0
        for _header, values in new_rows:
            if not all(math.isfinite(value) for value in values):
                raise ValueError(f"{where}: ölçekli değer sonlu değil")
        table.find("tableData").text = _format_table_data(
            cols, new_rows, value_digits=_AERO_CD_VALUE_DIGITS
        )
        modified_entries.append(
            {
                "function": name,
                "kind": "table",
                "mode": mode,
                "control_factor": cf,
                "tail_factor": tf,
                "factor": factor,
                "rows": len(rows),
                "columns": len(cols) if cols is not None else None,
                "value_sample": {
                    "row_index": sample_row,
                    "column_index": sample_col,
                    "column_label": cols[sample_col] if cols is not None else None,
                    "row_header": rows[sample_row][0],
                    "old": rows[sample_row][1][sample_col],
                    "new": round(
                        new_rows[sample_row][1][sample_col], _AERO_CD_VALUE_DIGITS
                    ),
                },
            }
        )

    control_block["modified"] = [
        entry for entry in modified_entries if entry["control_factor"] != 1.0
    ]
    tail_block["modified"] = [
        entry for entry in modified_entries if entry["tail_factor"] != 1.0
    ]

    if not tail_identity:
        metrics = _require_node(root, "metrics", "kaynak f16.xml")
        for tag in ("htailarea", "vtailarea"):
            node = _require_node(metrics, tag, "metrics")
            _expect_unit(node, "FT2", f"metrics/{tag}")
            old_value = _number(node, f"metrics/{tag}")
            new_value = old_value * tail_factor
            _patch(patches, f"metrics/{tag}", node, new_value)
            tail_block["metrics"][tag] = {
                "old": old_value,
                "new": _number(node, f"metrics/{tag}"),
                "factor": tail_factor,
                "field": f"metrics/{tag}",
            }
    return control_block, tail_block


def export_jsbsim_xml(definition: dict[str, Any], out_path: str | Path) -> None:
    """Gövde tanımını stok şablondan bağımsız JSBSim aircraft XML'ine yazar (W11).

    ``airframe/aircraft_xml.py::export_jsbsim_aircraft`` gerçek üreticisine
    delege eder (plan §2.4): tam ``fdm_config`` (``<fileheader>``,
    ``<metrics>``, ``<mass_balance>``, ``<ground_reactions>``,
    ``<propulsion>``, ``<flight_control>``, ``<aerodynamics>``) +
    ``reset_<ad>.xml`` + kopyalanan motor/thruster dosyaları; aero/kütle
    sözlükleri ``aero_model``/``mass_budget`` modüllerinden tembel import ile
    alınır (dosyalar yoksa açık Türkçe hata). Çıktı deterministiktir; sıfırdan
    üretim yapılmayan eski yol ``export_f16_variant`` olarak kalır.

    Args:
        definition: ``aircraft_def`` sözlüğü (v2 kök blokları dâhil).
        out_path: Yazılacak aircraft XML dosyası (ör.
            ``artifacts/gen_000/aircraft.xml``); model dizini ``out_path``'in
            üst dizinidir, reset adı dosya gövdesinden türetilir (uygun değilse
            ``gen_variant``).

    Raises:
        ValueError: Tanım/aero/kütle tutarsızsa (Türkçe mesaj).
        TypeError: ``definition`` sözlük değilse.
        RuntimeError: ``aero_model``/``mass_budget`` modülleri yoksa.
    """
    from . import aircraft_xml  # tembel import: döngüsel import yok

    target = Path(out_path)
    stem = target.stem.lower()
    reset_name = stem if _MODEL_NAME_RE.match(stem) else "gen_variant"
    aircraft_xml.export_jsbsim_aircraft(
        definition, target.parent, reset_name=reset_name
    )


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
#: W12.1 (kullanıcı bulgusu): bant 0.7–1.3 iken W12.1 döneminin tek motorlu
#: varsayılan tanımı (1×76000 N → 0.589147) bant dışı sayılıyor, motor dosyası
#: yamalanmıyor ve stok F100-PW-229 (129 kN) uçuyordu — tanım itkisi sonucu
#: değiştirmiyordu. Fiziksel aralık 0.30–1.60 (toplam 38700–206400 N):
#: 1×76000 = 0.589147, 2×76000 = 1.178295, 1×129000 = 1.0, 1×60000 = 0.465116,
#: 1×48000 = 0.372093 bant içi; 1×20000 = 0.155039 hâlâ bant dışı (sessiz kırpma
#: yok, yama atlanır). W12.6 güncel varsayılan tanım ``example()`` ile birebir
#: 2×76000 N = 1.178295 (bant içi → motor yaması uygulanır); tek motorlu
#: 1×129000/1×76000 yalnız tarihsel/ölçüm amaçlıdır.
ENGINE_THRUST_SCALE_BAND: tuple[float, float] = (0.30, 1.60)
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


def total_thrust_scale(count: int, max_thrust_n: float) -> float:
    """``count × max_thrust_n`` toplam itkisinin Gen 0 ankajına oranı (129000 N).

    ``engine.max_thrust_n`` sözleşmede **motor başına** itkidir (şema:
    "Motor başına maksimum itki (newton)"); toplam itki
    ``count × max_thrust_n``'dir ve evrim bant denetimi
    (``ENGINE_THRUST_SCALE_BAND`` 0.30–1.60; W12.1) bu **toplam** oran
    üzerinden yapılır. Örnek: ``example()`` 2 × 76000 N = 152000 N → 1.178
    (bant içi) ve W12.6 güncel varsayılan ``default_aircraft_definition()``
    bununla birebirdir; W12.1 döneminin tek motorlu tanımları 1 × 76000 N →
    0.589 ve 1 × 129000 N → 1.0 da bant içiydi (tarihsel; 0.7–1.3 bandında
    1 × 76000 dışarıdaydı ve stok 129 kN uçuyordu).
    Motor dosyasına yazılan motor-başı ölçek ``total_thrust_scale / count``
    (= ``max_thrust_n / 129000``)'tur.

    Args:
        count: Motor sayısı (≥ 1 tam sayı).
        max_thrust_n: Motor başına maksimum itki (N; > 0).

    Returns:
        Toplam itki ölçeği (birimsiz; Gen 0 ankajı 129000 N).

    Raises:
        ValueError: ``count`` pozitif tam sayı değilse ya da ``max_thrust_n``
            pozitif/sonlu değilse (Türkçe mesaj).
    """
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"engine.count en az 1 tam sayı olmalı: {count!r}")
    try:
        thrust = float(max_thrust_n)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"engine.max_thrust_n sayısal olmalı: {max_thrust_n!r}") from exc
    if not math.isfinite(thrust) or thrust <= 0.0:
        raise ValueError(f"engine.max_thrust_n pozitif/sonlu olmalı: {max_thrust_n!r}")
    return count * thrust / _GEN0_MAX_THRUST_N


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
        thrust_scale: Toplam itki ölçeği (``count × max_thrust_n /
            Gen0_129000_N``; bant bu toplam oran üzerinden denetlenir).
        max_thrust_n: Tanımın motor **başına** itkisi (N).
        spool_tau_s: Tanımın spool zaman ölçeği (sn); ``None`` = stok bypass
            davranışı (Gen 0 baseline).
        bypass_ratio: Yazılan ``<bypassratio>`` değeri.
        sfc_scale: Etkin SFC çarpanı (``None`` tanım alanı → 1.0).
        values: Yazılan beş etiketin sayısal değerleri (etiket → değer;
            motor dosyası motor-başı ölçeklidir).
        changes: Değişen etiketlerin eski/yeni kayıtları
            (etiket → ``{"old", "new"}``; kimlikte boş).
        count: Motor sayısı (``engine.count``; dosya tek şablon, motor başına
            ölçek ``per_engine_thrust_scale``'dir).
        per_engine_thrust_scale: Motor dosyasına yazılan motor-başı itki
            ölçeği (``thrust_scale / count`` = ``max_thrust_n / 129000``).
        total_thrust_n: Toplam itki (``count × max_thrust_n``, N).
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
    count: int = 1
    per_engine_thrust_scale: float = 0.0
    total_thrust_n: float = 0.0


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


def engine_patch_blocker(
    parsed: AircraftDefinition, *, count: int | None = None
) -> str | None:
    """Motor itki yaması bu tanımla uygulanabilir mi? Uygulanamazsa Türkçe neden.

    Bant kurallarının **tek kaynağı** (``ENGINE_THRUST_SCALE_BAND`` toplam itki
    ölçeği ``total_thrust_scale(count, max_thrust_n)`` üzerinden — W12.1:
    0.30–1.60, toplam 38700–206400 N; ``ENGINE_SPOOL_TAU_BAND_S``,
    ``ENGINE_SFC_SCALE_BAND``, yalnız turbofan):
    ``_engine_patch_values`` bant dışında ``ValueError`` fırlatır;
    ``aircraft_xml.export_jsbsim_aircraft`` aynı engeli görünce yamayı atlar,
    stok motoru kopyalar ve nedeni rapora yazar (sessiz kırpma yok).
    ``flight.py`` motor yaması ön kontrolü de bu kuralı kullanır.

    Args:
        parsed: Doğrulanmış sözleşme tanımı.
        count: Opsiyonel motor sayısı override'ı (``None`` →
            ``parsed.engine.count``).

    Returns:
        Uygulanamazsa Türkçe engel nedeni; uygulanabilirse ``None``.
    """
    engine = parsed.engine
    if engine.type != "turbofan":
        return (
            f"engine_patch yalnızca turbofan motoru destekler; engine.type="
            f"{engine.type!r}"
        )
    count_eff = engine.count if count is None else count
    try:
        scale = total_thrust_scale(count_eff, engine.max_thrust_n)
    except ValueError as exc:
        return str(exc)
    scale_low, scale_high = ENGINE_THRUST_SCALE_BAND
    if not scale_low - 1e-12 <= scale <= scale_high + 1e-12:
        return (
            f"thrust_scale bant dışı: {scale:.6g} (toplam={count_eff}×"
            f"{engine.max_thrust_n} N; bant [{scale_low}, {scale_high}]; "
            f"Gen 0 ankajı {_GEN0_MAX_THRUST_N:g} N)"
        )
    tau = engine.spool_tau_s
    if tau is not None:
        tau_low, tau_high = ENGINE_SPOOL_TAU_BAND_S
        if not tau_low <= tau <= tau_high:
            return f"engine.spool_tau_s bant dışı: {tau} sn (bant [{tau_low}, {tau_high}])"
    sfc = engine.sfc_scale
    if sfc is not None:
        sfc_low, sfc_high = ENGINE_SFC_SCALE_BAND
        if not sfc_low <= sfc <= sfc_high:
            return f"engine.sfc_scale bant dışı: {sfc} (bant [{sfc_low}, {sfc_high}])"
    return None


def _engine_patch_values(
    parsed: AircraftDefinition, *, count: int | None = None
) -> tuple[float, float | None, float]:
    """Tanımdan itki kol değerlerini okur ve bantlara karşı doğrular.

    ``count`` verilmezse ``parsed.engine.count`` kullanılır (opsiyonel override
    geriye uyumlu API'dir). Toplam itki ölçeği ``total_thrust_scale(count,
    max_thrust_n) = count × max_thrust_n / 129000`` üzerinden bant denetlenir
    (W10-PHYS: ``example()`` 2×76000 N → 1.178 bant içi; W12.1: bant
    0.30–1.60, tek motor 76000 N → 0.589 da bant içi); dönen
    ``thrust_scale`` bu **toplam** ölçektir. Motor dosyasına yazılan motor-başı
    ölçek ``thrust_scale / count``'tur. Bant kuralları
    ``engine_patch_blocker`` ile tek kaynaktan gelir.

    Returns:
        ``(thrust_scale, spool_tau_s | None, sfc_scale)`` — ``thrust_scale``
        toplam itki ölçeğidir (``count × max_thrust_n / 129000 N``);
        ``sfc_scale`` etkindir (``None`` alan → 1.0); ``spool_tau_s``'in
        ``None``'luğu bilgilendiricidir (stok bypass davranışı) ve aynen taşınır.

    Raises:
        ValueError: ``engine.type`` turbofan değilse, ``count`` geçersizse ya
            da bir kol bant dışındaysa (Türkçe mesaj).
    """
    blocker = engine_patch_blocker(parsed, count=count)
    if blocker is not None:
        raise ValueError(blocker)
    count_eff = parsed.engine.count if count is None else count
    scale = total_thrust_scale(count_eff, parsed.engine.max_thrust_n)
    tau = parsed.engine.spool_tau_s
    sfc = parsed.engine.sfc_scale
    return scale, tau, 1.0 if sfc is None else sfc


def _compute_engine_patch(
    source_text: str, parsed: AircraftDefinition, *, count: int | None = None
) -> tuple[dict[str, Any], str | None]:
    """İtki kapısı hesabı: stok değerleri oku, hedefleri üret, metni yama.

    Stok etiket değerleri şablondan **okunur** (varsayılmaz); hedefler motor
    dosyasına **motor başına** yazılır (``count`` motor aynı dosyayı paylaşır):

    * ``milthrust/maxthrust × per_engine_scale``, ``per_engine_scale =
      thrust_scale / count = max_thrust_n / 129000`` (toplam itki
      ``count × max_thrust_n``; ``thrust_scale`` bant üzerinden toplam ölçek).
    * ``tsfc/atsfc × sfc_scale``.
    * ``bypassratio = stock`` (``spool_tau_s=None``) ya da
      ``bypass_ratio_from_spool_tau(τ)``.

    Returns:
        ``(core, patched_text)`` — ``core`` manifest ``engine_patch`` bloğunun
        değer alanlarıdır (dosya yazımı ve sha imzası çağırana aittir);
        ``patched_text`` kimlikte ``None``'dır (kaynak baytları yazılır).
    """
    scale_total, tau, sfc = _engine_patch_values(parsed, count=count)
    count_eff = parsed.engine.count if count is None else count
    per_engine_scale = scale_total / count_eff
    stock = _engine_tag_values(source_text, _ENGINE_PATCH_TAGS)
    new = {
        "milthrust": stock["milthrust"] * per_engine_scale,
        "maxthrust": stock["maxthrust"] * per_engine_scale,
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
        "thrust_scale": scale_total,
        "per_engine_thrust_scale": per_engine_scale,
        "count": count_eff,
        "max_thrust_n": parsed.engine.max_thrust_n,
        "total_thrust_n": count_eff * float(parsed.engine.max_thrust_n),
        "spool_tau_s": tau,
        "bypass_ratio": new["bypassratio"],
        "sfc_scale": sfc,
        "values": {tag: new[tag] for tag in _ENGINE_PATCH_TAGS},
        "changes": changes,
    }
    return core, patched_text


def _write_engine_patch(
    parsed: AircraftDefinition, out_dir_path: Path, *, count: int | None = None
) -> tuple[EnginePatchResult, dict[str, Any]]:
    """Motor dosyasına itki kapısı yamasını yazıp kanıtlarını üretir.

    ``out_dir/engine/<motor_adı>.xml`` yazılır (gerekirse ``engine/`` dizini
    kurulur); kimlikte kaynak baytları aynen, aksi hâlde yamalı metin yazılır
    (bayt düzeyinde determinizm: bayt oku → bayt yaz, satır sonu çevirisi yok).
    Dosya motor-başı ölçeklidir (``per_engine_thrust_scale = thrust_scale /
    count``); ``count > 1`` iken uçak XML'inde ``count`` motor bu dosyayı
    paylaşır.

    Returns:
        ``(sonuç, manifest_bloğu)`` — manifest bloğu ``EnginePatchResult``
        alanlarının sözlük hâli + spool-model ve count toplam-itki notlarıdır.
    """
    name, _template_path, raw = _resolve_turbine_template()
    core, patched_text = _compute_engine_patch(raw.decode("utf-8"), parsed, count=count)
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
        count=int(core["count"]),
        per_engine_thrust_scale=float(core["per_engine_thrust_scale"]),
        total_thrust_n=float(core["total_thrust_n"]),
    )
    block: dict[str, Any] = {
        "engine_name": result.engine_name,
        "engine_file": result.engine_file,
        "source_sha256": result.source_sha256,
        "output_sha256": result.output_sha256,
        "identity": result.identity,
        "thrust_scale": result.thrust_scale,
        "per_engine_thrust_scale": result.per_engine_thrust_scale,
        "count": result.count,
        "max_thrust_n": result.max_thrust_n,
        "per_engine_thrust_n": result.max_thrust_n,
        "total_thrust_n": result.total_thrust_n,
        "thrust_scale_band": list(ENGINE_THRUST_SCALE_BAND),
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
                "thrust_scale = count × max_thrust_n / 129000 N (TOPLAM; bant "
                "0.30–1.60 bu oran üzerinden denetlenir)"
            ),
            (
                "motor dosyasına motor-başı ölçek yazılır: "
                "per_engine_thrust_scale = thrust_scale / count = max_thrust_n / 129000 N"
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
                "kimlikte (Gen 0: count=1, 129000 N) kaynak baytları aynen "
                "yazılır; aynı tanım + aynı kwargs → birebir aynı baytlar"
            ),
        ],
    }
    return result, block


def export_engine_patch(
    definition: AircraftDefinition | dict[str, Any],
    out_dir: str | Path,
    *,
    count: int | None = None,
) -> EnginePatchResult:
    """Tanımdan F100 uyumlu turbofan motor XML yaması üretip yazar.

    plan.md §4 adım 1'in motor kanadı: ``export_f16_variant``'ın motor
    dosyasını aynen kopyalayan Faz 1 davranışının devamı — motor dosyası
    uçak XML'inde değil ``engine/<motor>.xml``'de olduğundan itki kolları
    buraya yazılır:

    * ``engine.count × engine.max_thrust_n`` **toplam** itkisi bant denetimi
      ve itki ölçeğinin temelidir (``thrust_scale = count × max_thrust_n /
      129000 N``; Gen 0'da 1.0). Motor dosyasına motor-başı ölçek
      ``per_engine_thrust_scale = thrust_scale / count`` yazılır
      (``milthrust`` + ``maxthrust``).
    * ``engine.spool_tau_s`` → ``bypassratio`` (ölçülmüş FGSpoolUp yasası;
      ``None`` = stok bypass davranışı korunur).
    * ``engine.sfc_scale`` → ``tsfc`` + ``atsfc`` çarpanı (``None`` = 1.0).

    Yama metin-düzeyi regex cerrahisidir: biçimlendirme/yorumlar korunur,
    yalnız beş etiketin değeri değişir. Kimlik denetimi sayısaldır: beş
    hedef değer stokla özdeşse (Gen 0: count=1, 129000 N) dosya **bayt-bayt**
    korunur — yeniden üretim bile fark yaratmaz. Üretim deterministiktir: aynı
    tanım → birebir aynı baytlar (zaman/dizi sırası XML'e sızmaz).

    Args:
        definition: Sözleşme tanımı; sözlük verilirse
            ``AircraftDefinition.from_dict`` ile katı biçimde ayrıştırılır.
        out_dir: Üretim dizini (ör. ``artifacts/gen_001/jsbsim``); gerekirse
            oluşturulur. Motor dosyası ``out_dir/engine/<motor_adı>.xml``
            olarak yazılır.
        count: Opsiyonel motor sayısı override'ı (``None`` → tanımın
            ``engine.count`` değeri); geriye uyumlu anahtar-kelime argümanı.

    Returns:
        ``EnginePatchResult``: yazılan dosya, imzalar, kimlik bayrağı,
        ölçekler (toplam + motor başına), count ve etiket bazlı eski/yeni
        kayıtları.

    Raises:
        ValueError: ``engine.type`` turbofan değilse, ``count`` geçersizse,
            bir kol evrim bandının (thrust_scale 0.30-1.60; τ 1.6-2.6 sn; sfc
            0.7-1.4) dışındaysa, turbine şablonu bulunamazsa ya da şablon
            beklenmedikse (Türkçe mesaj).
        KeyError: Sözlük tanımda zorunlu alan eksikse (Türkçe mesaj).
    """
    parsed = (
        definition
        if isinstance(definition, AircraftDefinition)
        else AircraftDefinition.from_dict(definition)
    )
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    result, _block = _write_engine_patch(parsed, out_dir_path, count=count)
    return result


def _patch_inertia(
    mass_balance: ET.Element,
    definition: AircraftDefinition,
    patches: list[dict[str, str]],
) -> dict[str, Any]:
    """``<mass_balance>`` atalet tensörünü kütle ve kanat açıklığı oranıyla ölçekler.

    W10-PHYS formülü (ankraj ``F16_GEN0_SOURCE``: ``m0 = 7900 kg``,
    ``b0 = 9.96 m``; stok değerler kaynak XML'den ``_parse_preserving`` ile
    okunur, gömülü kopya yoktur):

    * ``m/m0``: kütle ölçeği (``mass.empty_kg / m0``); ``r = b/b0``: açıklık
      oranı (``wingspan_m / b0``).
    * ``Ixx = Ixx0·(m/m0)·r²`` — roll ataleti kanat açıklığı² ile büyür.
    * ``Iyy = Iyy0·(m/m0)``, ``Izz = Izz0·(m/m0)`` — pitch/yaw ataletleri
      yalnız kütleyle ölçeklenir: gövde boyu (kütle dağılımının x kolu) sabit
      kalır; kanat açıklığının pitch/yaw ataletine katkısı jet için ikinci
      mertebedir (kanat kütlesi gövdeye göre küçük).
    * ``Ixz = Ixz0·(m/m0)·r`` — çapraz çarpım kütle × doğrusal açıklık ölçeği
      (işaret korunur; kaynak ``negated_crossproduct_inertia="true"`` aynen
      kalır).

    Ankraj tanımda (m=m0, b=b0) tüm çarpanlar 1'dir → ``_patch`` değişim
    kaydetmez, XML metni bayt-bayt korunur. Birim ``SLUG*FT2`` kaynakla
    aynıdır (boyutsuz oranla ölçekleme).

    Args:
        mass_balance: Kaynak XML'in ``<mass_balance>`` öğesi (yerinde güncellenir).
        definition: Sözleşme tanımı (kütle + açıklık okunur).
        patches: ``_patch`` kayıt listesi (değişen atalet alanları eklenir).

    Returns:
        Manifest ``inertia`` bloğu: birim, ankraj, m_kg/b_m, before/after,
        scale (mass, span, ixx, iyy, izz, ixz), formül, identity ve notlar.

    Raises:
        ValueError: Atalet düğümü/birimi beklenmedikse ya da ölçekli tensör
            pozitif tanımlı değilse (Türkçe mesaj).
    """
    m_kg = float(definition.mass.empty_kg)
    b_m = float(definition.geometry.wingspan_m)
    mass_scale = m_kg / _GEN0_EMPTY_MASS_KG
    span_scale = b_m / _GEN0_WINGSPAN_M
    field_scales: dict[str, float] = {
        "ixx": mass_scale * span_scale**2,
        "iyy": mass_scale,
        "izz": mass_scale,
        "ixz": mass_scale * span_scale,
    }
    before: dict[str, float] = {}
    after: dict[str, float] = {}
    for field in _INERTIA_FIELDS:
        node = _require_node(mass_balance, field, "mass_balance")
        _expect_unit(node, _INERTIA_UNIT, f"mass_balance/{field}")
        old_value = _number(node, f"mass_balance/{field}")
        new_value = old_value * field_scales[field]
        if not math.isfinite(new_value):
            raise ValueError(f"mass_balance/{field}: ölçekli atalet sonlu değil")
        before[field] = old_value
        _patch(
            patches,
            f"mass_balance/{field}",
            node,
            new_value,
            digits=_INERTIA_VALUE_DIGITS,
        )
        after[field] = _number(node, f"mass_balance/{field}")
    for field in ("ixx", "iyy", "izz"):
        if after[field] <= 0.0:
            raise ValueError(
                f"mass_balance/{field}: ölçekli atalet pozitif değil: {after[field]}"
            )
    determinant = after["ixx"] * after["izz"] - after["ixz"] ** 2
    if determinant <= 0.0:
        raise ValueError(
            "mass_balance: atalet tensörü pozitif tanımlı değil "
            f"(Ixx·Izz − Ixz² = {determinant})"
        )
    return {
        "unit": _INERTIA_UNIT,
        "anchor": {"m0_kg": _GEN0_EMPTY_MASS_KG, "b0_m": _GEN0_WINGSPAN_M},
        "m_kg": m_kg,
        "b_m": b_m,
        "scale": {
            "mass": mass_scale,
            "span": span_scale,
            "ixx": field_scales["ixx"],
            "iyy": field_scales["iyy"],
            "izz": field_scales["izz"],
            "ixz": field_scales["ixz"],
        },
        "before": before,
        "after": after,
        "identity": all(
            abs(after[field] - before[field]) <= 1e-9 for field in _INERTIA_FIELDS
        ),
        "formula": (
            "Ixx=Ixx0*(m/m0)*r^2; Iyy=Iyy0*(m/m0); Izz=Izz0*(m/m0); "
            f"Ixz=Ixz0*(m/m0)*r; m0={_GEN0_EMPTY_MASS_KG:g} kg, "
            f"b0={_GEN0_WINGSPAN_M:g} m, r=b/b0"
        ),
        "notes": [
            (
                "Ixx (roll) kanat açıklığı² ile; Iyy/Izz yalnız kütleyle (gövde "
                "boyu sabit); Ixz kütle × doğrusal açıklık"
            ),
            (
                "kaynak ixz işareti korunur (negated_crossproduct_inertia=true "
                "özniteliği aynen kalır); birim SLUG*FT2"
            ),
            "ankraj tanımda (m=m0, b=b0) çarpan 1 → XML metni bayt-bayt korunur",
        ],
    }


def _patch_propulsion_count(
    root: ET.Element, definition: AircraftDefinition
) -> dict[str, Any]:
    """``engine.count`` kadar ``<engine>/<thruster>`` bloğu üretir (W10-PHYS).

    Stok f16.xml ``<propulsion>`` içinde tek ``<engine file="F100-PW-229">``
    + iç içe ``<thruster file="direct">`` bloğu taşır. ``count == 1`` ise
    hiçbir düğüme dokunulmaz (ankraj bayt-eşit). ``count > 1`` ise ilk motor
    şablonu ``copy.deepcopy`` ile klonlanır; her motorun thruster y konumu
    ``±0.5·0.12·açıklık`` (komşu motorlar arası ``0.12·wingspan_m``; ör.
    count=2, b=9.96 m → ∓0.5976 m) simetrik dizilir, x/z ve ``<orient>``
    stok kalır, klonlar ilk motorun hemen ardına eklenir (tanklar yerinde).

    Args:
        root: Kaynak XML kökü (üzerinde yerinde değişiklik yapılır).
        definition: Sözleşme tanımı (``engine.count`` + ``wingspan_m``).

    Returns:
        Manifest ``propulsion`` bloğu: count, motor/thruster dosyaları,
        motor örnek sayısı, motor-başı ve toplam itki, thruster konumları
        (inç + metre), kimlik bayrağı ve notlar.

    Raises:
        ValueError: Stok şablonda tek ``<engine>``/``<thruster>``/``<location>``
            beklenmedikse ya da ``engine.count`` geçersizse (Türkçe mesaj).
    """
    propulsion = _require_node(root, "propulsion", "kaynak f16.xml")
    engines = propulsion.findall("engine")
    if len(engines) != 1:
        raise ValueError(
            f"propulsion: stok şablonda tek <engine> bekleniyordu; bulunan: {len(engines)}"
        )
    template = engines[0]
    engine_file = (template.get("file") or "").strip()
    if not engine_file:
        raise ValueError("propulsion/engine: 'file' özniteliği yok")
    template_thruster = template.find("thruster")
    if template_thruster is None:
        raise ValueError("propulsion/engine: <thruster> öğesi yok")
    thruster_file = (template_thruster.get("file") or "").strip()
    count = definition.engine.count
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"engine.count en az 1 tam sayı olmalı: {count!r}")
    span_m = float(definition.geometry.wingspan_m)
    if count == 1:
        engine_nodes = [template]
    else:
        base_index = list(propulsion).index(template)
        engine_nodes = [template]
        for _ in range(count - 1):
            engine_nodes.append(copy.deepcopy(template))
        for offset, clone in enumerate(engine_nodes[1:], start=1):
            propulsion.insert(base_index + offset, clone)
        for index, engine in enumerate(engine_nodes):
            thruster = engine.find("thruster")
            if thruster is None:
                raise ValueError(f"propulsion/engine[{index}]: <thruster> öğesi yok")
            where = f"propulsion/engine[{index}]/thruster/location"
            location = _require_node(thruster, "location", where.rsplit("/", 1)[0])
            _expect_unit(location, "IN", where)
            y_node = _require_node(location, "y", where)
            y_m = (
                span_m
                * _ENGINE_LATERAL_SPACING_FRACTION
                * (index - (count - 1) / 2.0)
            )
            y_node.text = f" {y_m * _IN_PER_M:.4f} "

    thruster_records: list[dict[str, Any]] = []
    for index, engine in enumerate(engine_nodes):
        thruster = engine.find("thruster")
        if thruster is None:
            raise ValueError(f"propulsion/engine[{index}]: <thruster> öğesi yok")
        where = f"propulsion/engine[{index}]/thruster/location"
        location = _require_node(thruster, "location", where.rsplit("/", 1)[0])
        _expect_unit(location, "IN", where)
        coords_in: dict[str, float] = {}
        coords_m: dict[str, float] = {}
        for axis in ("x", "y", "z"):
            node = _require_node(location, axis, where)
            value_in = _number(node, f"{where}/{axis}")
            coords_in[axis] = value_in
            coords_m[axis] = value_in * _M_PER_IN
        thruster_records.append(
            {"index": index, "location_in": coords_in, "location_m": coords_m}
        )
    max_thrust_n = float(definition.engine.max_thrust_n)
    return {
        "count": count,
        "engine_file": engine_file,
        "thruster_file": thruster_file,
        "engine_instances": len(engine_nodes),
        "cloned": count > 1,
        "identity": count == 1,
        "thrust_per_engine_n": max_thrust_n,
        "total_thrust_n": count * max_thrust_n,
        "lateral_spacing_fraction": _ENGINE_LATERAL_SPACING_FRACTION,
        "thrusters": thruster_records,
        "notes": [
            (
                "count semantiği: toplam itki = count × max_thrust_n "
                "(max_thrust_n motor başınadır)"
            ),
            (
                "count>1: <engine>/<thruster> bloğu count kez klonlanır; "
                "y = ±0.12·span simetrik; <orient> ve tanklar korunur"
            ),
            "count=1: hiçbir düğüme dokunulmaz (ankraj bayt-eşit)",
        ],
    }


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
    * **W12.2:** her varyanta sıfır-kütleli ``cg_trim`` pointmass'i **ilk**
      sırada (JSBSim indeksi 0) eklenir — senaryo ``cg_offset_m`` kaymasını A1
      ``runner_jsbsim/flight.py`` içinde ``inertia/pointmass-weight-lbs[0]`` +
      ``inertia/pointmass-location-X-inches[0]`` ile fiziksel uygular; aviyonik/
      payload satırları ondan sonra gelir (isimle bulunur). Ağırlık 0 olduğundan
      additif kütle muhasebesi ve CG dengesi değişmez; ``patches``'e yazılmaz.
    * ``mass_balance/ixx,iyy,izz,ixz`` (SLUG*FT2; W10-PHYS) — atalet tensörü
      kütle (m/m0) ve açıklık (r=b/b0) oranıyla ölçeklenir: ``Ixx ×(m/m0)·r²``,
      ``Iyy/Izz ×(m/m0)``, ``Ixz ×(m/m0)·r`` (m0=7900 kg, b0=9.96 m ankrajı;
      ankrajda çarpan 1 → no-op). Stok değerler kaynak XML'den okunur; manifest
      ``inertia`` bloğu + ``patches`` kayıtları; ``verify_variant`` pozitif
      tanımlılık + formül tutarlılığını denetler.
    * ``ground_reactions/contact location/z`` (IN, yalnız ``type="BOGEY"``)
      — ``geometry.gear_height_m`` **oran-ölçeklemesi**: mutlak inch yazılmaz;
      ölçek çarpanı ``s = gear_height_m / Gen0_gear_height_m`` (Gen 0 →
      s = 1, kimlik) her takım kontakının kaynak z'sine ayrı ayrı çarpılır
      (burun tekeri + ana tekerler ayrı satırlar); kaynaktaki burun/ana z
      oranı (f16: 72/71.6 in) aynen korunur. ``type="STRUCTURE"`` kontaklar
      (kanat ucu, radom vb.) dokunulmadan kalır; toplam kontak sayısı
      değişmez (bkz. ``_patch_gear_height``).

    **Aero-scaling (``aero_scaling=True``):** stok f16 aero tabloları VLM
    ölçümleriyle geometrik ölçeklenir — **24 α-eksenli tablo** (5 LIFT +
    W10-PHYS ile eklenen 19 LIFT dışı tablo) α düğümleri
    ``α × (CLα_stock/CLα_new) + shift`` ile dönüştürülür (değerler korunur; 2B
    α×δe / α×β tablolarında yalnız α ekseni değişir), polar tablo ``CDDh``'ye
    sabit ``ΔCD0`` ofseti + ``Δk·CL²`` düzeltmesi yazılır (indüklenmiş dip VLM
    k'siyle hizalanır; α ekseni CL eğrisiyle eşlenmiş kalır). Ölçek oranları,
    stok tablo fit'i ve per-tablo eski/yeni örnekleri manifest'in
    ``aero_scaling`` bloğuna yazılır (25 kayıt); korunan 16 fonksiyon (9 Mach
    tablosu, yer etkisi kCLge, 6 sabit değer) listede ``kept`` olarak durur.
    Dürüst sınır: 41 fonksiyonun tamamı yeniden yazılmaz — tablolar
    GEOMETRİYLE ölçeklenir (Faz 3 devam notu). ``definition.morph_genes``
    doluysa NeuralFoil (kamber/kalınlık → ΔCD0/ΔCL0/ΔCLmax) + VLM
    (taper/burulma → CLα oranı, Δα0, Δk, ΔCm0) deltaları eklenir, α düğümleri
    ``×mult + Δα0`` kaydırılır ve ``Δcm0`` CmDh değerlerine sabit ofset olarak
    eklenir (``ΔCLmax`` yalnız manifestte raporlanır); blok
    ``aero_scaling.morph_genes`` (üst düzey kopya ``report["morph_genes"]``)
    altına yazılır. ``morph_genes=None`` iken bu dal çalışmaz — çıktı
    bayt-bayt daha önceki davranışla aynıdır. ``False`` (varsayılan) aero
    tablolara hiç dokunmaz ve çıktı, bu parametrenin tanımlanmasından önceki
    davranışla birebir aynıdır (bayt-uyumluluk). VLM deterministiktir ve
    zaman ölçümleri XML'e sızmaz: aynı tanım + aynı kwargs → birebir aynı
    baytlar bu modda da geçerlidir.

    **Kontrol yüzeyi + kuyruk hacmi (W10-PHYS; her zaman, varsayılanda no-op):**
    ``geometry.control_surface_scale`` (None → 1.0; bant 0.6–1.6) δa/δr
    kontrol türevi tabloları + CYdr sabitini ×cs, δe (CLDh/CmDh) ise yalnız
    δe'ye bağlı farkı ×cs ölçer (δe=0 kolonu korunur); FCS ``range`` değerleri
    dokunulmaz. ``geometry.tail_volume_ratio`` (ankraj 0.72) kuyruk etkinliği
    tablolarını (δe farkı, Cmq, Cnb, Cndr/Cldr, CYdr) ve metrics
    htailarea/vtailarea'yı ×max(ratio/0.72, 0) ölçer (0 → tailless sıfıra
    kırpılır). Manifest blokları: ``control_surface_scale``,
    ``tail_volume_ratio``.

    **Motor sayısı + motor itki kapısı (``engine_patch=True``):**
    ``engine.count`` kadar ``<engine>/<thruster>`` bloğu üretilir (stok
    şablonun deepcopy klonu; thruster y = ±0.12·açıklık simetrik, count=1
    no-op; manifest ``propulsion`` bloğu + ``verify_variant`` propulsion
    kontrolü). Motor dosyası uçak XML'inde değil ``engine/<motor>.xml``'de
    olduğundan itki kolları bu dosyaya **motor başına** yazılır:
    ``milthrust``/``maxthrust`` ``per_engine_thrust_scale = thrust_scale /
    count`` çarpanıyla (``thrust_scale = count × max_thrust_n / 129000 N``
    toplam ölçek; bant 0.30–1.60 toplam üzerinden — ``example()`` 2×76000 N =
    1.178 bant içi, tek motor 76000 N = 0.589 da bant içi (W12.1), motor-başı
    0.589; 1×20000 N = 0.155 bant dışı), ``tsfc``/``atsfc`` ``sfc_scale`` ile,
    ``bypassratio`` tanımın ``engine.spool_tau_s``'inden ölçülmüş FGSpoolUp
    yasasıyla (modül docstring'inde). Yama metin-düzeyi cerrahidir; kimlikte
    (Gen 0: count=1, ölçek 1, ``spool_tau_s``/``sfc_scale`` ``None``) motor
    dosyası **bayt-bayt** korunur. Kanıtlar manifest'in ``engine_patch``
    bloğuna yazılır (imzalar, toplam + motor-başı ölçekler, count, etiket
    eski/yeni tablosu; ``values`` doğrulamada etiket-değer kaynağıdır).
    ``verify_variant`` motor etiketlerini motor-başı ölçekle karşılaştırır.
    ``False`` (varsayılan) motor dosyasına hiç dokunmaz ve çıktı, bu
    parametrenin tanımlanmasından önceki davranışla birebir aynıdır
    (bayt-uyumluluk).

    Korunanlar (aynen): korunan 16 aero fonksiyonu (``aero_scaling`` dışı),
    FCS (``aerosurface_scale`` range dâhil), ``STRUCTURE`` kontak konumları,
    takım yay/damper/sürtünme değerleri, yakıt tankları, ``system``/``engine``
    referansları. ``engine_patch=False`` iken motor dosyası kaynak hâliyle
    kopyalanır ve ``engine.max_thrust_n`` sözleşme değeri raporda kaydedilir
    (itki üretimi motor kapısındadır). ``mtow_kg``'nin XML karşılığı yoktur;
    kütle bütçesi A3 senaryolarında tüketilir.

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
        * ``inertia``: ``{"unit", "anchor", "m_kg", "b_m", "scale", "before",
          "after", "identity", "formula", "notes"}`` — atalet tensörü oran-
          ölçekleme kanıtı (formül + önce/sonra SLUG*FT2).
        * ``control_surface_scale`` / ``tail_volume_ratio``: faktör, kimlik
          bayrağı, değişen tablo/sabitlerin örnek hücreleri (``modified``) ve
          kuyruk bloğunda ``metrics`` (htailarea/vtailarea) kaydı.
        * ``propulsion``: ``{"count", "engine_file", "thruster_file",
          "engine_instances", "cloned", "identity", "thrust_per_engine_n",
          "total_thrust_n", "thrusters", "notes"}`` — motor kopyalama ve
          thruster konumları (inç + metre).
        * ``expected_empty_lb`` / ``expected_empty_kg``: bileşen toplamının
          eşit olması beklenen boş kütle (additif muhasebe kanıtı).
        * ``engine`` / ``tanks`` / ``notes``: koruma kararı notları;
          ``engine_patch=True`` iken ``engine_patch`` bloğu eklenir
          (``{"engine_name", "engine_file", "source_sha256", "output_sha256",
          "identity", "thrust_scale", "per_engine_thrust_scale", "count",
          "max_thrust_n", "per_engine_thrust_n", "total_thrust_n",
          "thrust_scale_band", "spool_tau_s", "bypass_ratio", "sfc_scale",
          "values", "changes", "spool_model", "notes"}``).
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
    # --- W12.2: senaryo cg_offset_m için sıfır-kütleli cg_trim pointmass ----
    # Her varyanta eklenir ve ilk <pointmass> olur → JSBSim indeksi 0.
    # Ağırlık 0: emptywt + Σ pointmass ve CG dengesi değişmez; patch değildir.
    cg_trim = _pointmass_element("cg_trim", 0.0, (0.0, 0.0, 0.0))
    cg_trim.tail = "\n  "
    mass_balance.append(cg_trim)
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

    # --- <mass_balance>/<inertia>: kütle + açıklık oran-ölçeklemesi (W10) ------
    inertia_info = _patch_inertia(mass_balance, parsed, patches)

    # --- <ground_reactions>: iniş takımı z ölçeklemesi (gear_height_m) ----
    ground = _require_node(root, "ground_reactions", "kaynak f16.xml")
    gear_info = _patch_gear_height(ground, geometry.gear_height_m, patches)

    # --- <aerodynamics>: aero-scaling katmanı (yalnız istekçe) -------------
    aero_scaling_info: dict[str, Any] | None = None
    if aero_scaling:
        aero_scaling_info = _patch_aero_scaling(root, parsed)

    # --- Kontrol yüzeyi + kuyruk hacmi (W10-PHYS; varsayılanda no-op) ------
    control_info, tail_info = _patch_control_and_tail(root, parsed, patches)

    # --- Motor sayısı: <engine>/<thruster> klonları (W10-PHYS; count=1 no-op) -
    propulsion_info = _patch_propulsion_count(root, parsed)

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
        engine_patch_result, engine_patch_info = _write_engine_patch(
            parsed, out_dir_path, count=parsed.engine.count
        )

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
        "inertia": inertia_info,
        "control_surface_scale": control_info,
        "tail_volume_ratio": tail_info,
        "propulsion": propulsion_info,
        "expected_empty_kg": total_kg,
        "expected_empty_lb": total_kg * _KG_PER_LB,
        "engine": {
            "requested": parsed.to_dict()["engine"],
            "count": parsed.engine.count,
            "total_thrust_n": propulsion_info["total_thrust_n"],
            "note": (
                "itki motor dosyasına yazıldı "
                f"({engine_patch_result.engine_file}; thrust_scale="
                f"{engine_patch_result.thrust_scale:.6g} toplam [count="
                f"{engine_patch_result.count}], per_engine_thrust_scale="
                f"{engine_patch_result.per_engine_thrust_scale:.6g}, spool_tau_s="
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
                "atalet tensörü (SLUG*FT2) kütle (m/m0) ve kanat açıklığı (b/b0) "
                "oranıyla ölçeklendi; ankrajda (m0, b0) çarpan 1 → no-op; ayrıntı "
                "'inertia' bloğunda"
            ),
            (
                "kontrol yüzeyi (control_surface_scale) + kuyruk hacmi "
                "(tail_volume_ratio) aero türev tablolarına bağlandı; varsayılan "
                "değerlerde no-op; ayrıntı kendi bloklarında"
            ),
            (
                "motor sayısı (engine.count): <engine>/<thruster> count kez "
                "klonlanır; toplam itki count × max_thrust_n; count=1 no-op; "
                "ayrıntı 'propulsion' bloğunda"
            ),
            (
                "mtow_kg'nin JSBSim XML karşılığı yoktur; kütle bütçesi A3 "
                "senaryolarında tüketilir"
            ),
            "cg_trim sıfır-kütle pointmass (senaryo cg_offset_m için; W12.2)",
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
            "aero-scaling aktif: 24 α-eksenli tablo + CDDh polar hizalaması VLM "
            "ölçümleriyle ölçeklendi (CmDh'ye Δcm0); ayrıntı 'aero_scaling' bloğunda"
        )
        if "morph_genes" in aero_scaling_info:
            report["morph_genes"] = aero_scaling_info["morph_genes"]
            report["notes"].append(
                "morph-genes aktif: morfoloji genleri (kamber/kalınlık → NeuralFoil, "
                "taper/burulma → VLM) aero scaling deltalarına ve α kaymasına işlendi; "
                "ayrıntı 'aero_scaling.morph_genes' (kopya: 'morph_genes') bloğunda"
            )
    if not control_info["identity"]:
        report["notes"].append(
            "control-surface-scale aktif: kontrol türevi tabloları ×"
            f"{control_info['factor']:.6g} ölçeklendi; ayrıntı "
            "'control_surface_scale' bloğunda"
        )
    if not tail_info["identity"]:
        report["notes"].append(
            "tail-volume-ratio aktif: kuyruk etkinliği tabloları + htailarea/"
            f"vtailarea ×{tail_info['factor']:.6g} ölçeklendi; ayrıntı "
            "'tail_volume_ratio' bloğunda"
        )
    if propulsion_info["count"] > 1:
        report["notes"].append(
            f"motor sayısı {propulsion_info['count']}: <engine>/<thruster> bloğu "
            f"{propulsion_info['count']} kez klonlandı (y simetrik ±0.12·span); "
            "ayrıntı 'propulsion' bloğunda"
        )
    if engine_patch_info is not None:
        report["engine_patch"] = engine_patch_info
        report["notes"].append(
            "engine-patch aktif: itki kolları motor dosyasına yazıldı "
            "(milthrust/maxthrust motor-başı, tsfc/atsfc, bypassratio); kimlikte "
            "motor dosyası bayt-bayta korunur; ayrıntı 'engine_patch' bloğunda"
        )
    return report


def _verify_aero_scaling_tables(
    aircraft_root: ET.Element, info: dict[str, Any]
) -> None:
    """Manifest'teki aero-scaling örneklerini üretilmiş XML'de kanılar.

    Kontrol zinciri (``verify_variant``'ın 7. adımı): her kayıtlı tablo
    (24 α-eksenli tablo + CDDh poları) üretilmiş XML'de bulunur; ilk/son α
    düğüm noktası manifest'teki ``alpha_first.new``/``alpha_last.new`` ile
    (4 ondalık biçim tavanıyla, ``alpha_axis`` satır/kolon yönüne göre)
    tutarlıdır; değer-düzeltilmiş tablonun (CDDh, Δcm0'lı CmDh) örnek hücresi
    manifest'teki ``value_sample.new`` ile (6 ondalık biçim tavanıyla)
    eşittir. Aynı muhasebe ``patches`` kanıt kalıbının aero-scaling
    karşılığıdır.
    """
    for record in info["tables"]:
        name = str(record["function"])
        table = _find_function_table(aircraft_root, name)
        cols, rows = _parse_table_data(table, f"verify aero-scaling/{name}")
        if not rows:
            raise ValueError(f"verify aero-scaling/{name}: satır yok")
        layout = str(record.get("alpha_axis", "row"))
        first_new = float(record["alpha_first"]["new"])
        last_new = float(record["alpha_last"]["new"])
        if layout == "row":
            actual_first, actual_last = rows[0][0], rows[-1][0]
        else:
            if cols is None:
                raise ValueError(
                    f"verify aero-scaling/{name}: kolon ekseni için kolon başlığı yok"
                )
            actual_first, actual_last = cols[0], cols[-1]
        if abs(actual_first - first_new) > 5e-5:
            raise ValueError(
                f"verify aero-scaling/{name}: ilk α düğümü uyuşmuyor "
                f"(beklenen {first_new}, üretilen {actual_first})"
            )
        if abs(actual_last - last_new) > 5e-5:
            raise ValueError(
                f"verify aero-scaling/{name}: son α düğümü uyuşmuyor "
                f"(beklenen {last_new}, üretilen {actual_last})"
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

    Kontrol zinciri (``verify_variant``'ın 8. adımı; W10-PHYS count semantiği):

    1. Motor dosyası diskte durur (sha256 genel imza döngüsünde denetlenir),
       well-formed'dır ve beş etiketin değeri manifest ``values`` kaydıyla
       örtüşür (etiketler 6 ondalık yazıldığından tolerans 1e-6'dır).
    2. ``thrust_scale`` **toplam** ölçektir: ``count × max_thrust_n / 129000``;
       ``per_engine_thrust_scale = thrust_scale / count`` ve
       ``total_thrust_n = count × max_thrust_n`` tutarlılığı denetlenir.
    3. Motor dosyası motor-başı ölçeklidir: stok şablona göre
       ``milthrust/maxthrust`` oranı ``per_engine_thrust_scale``,
       ``tsfc/atsfc`` oranı ``sfc_scale`` olmalıdır (kimlikte oran 1).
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
    count = int(info.get("count", 1))
    if count < 1:
        raise ValueError(f"engine_patch doğrulaması: count geçersiz: {count}")
    thrust_scale = float(info["thrust_scale"])
    per_engine_scale = float(info.get("per_engine_thrust_scale", thrust_scale / count))
    if abs(per_engine_scale - thrust_scale / count) > 1e-9:
        raise ValueError(
            "engine_patch doğrulaması: per_engine_thrust_scale = thrust_scale/count "
            f"değil ({per_engine_scale} != {thrust_scale / count})"
        )
    max_thrust_n = float(info["max_thrust_n"])
    expected_total = count * max_thrust_n
    if abs(float(info.get("total_thrust_n", expected_total)) - expected_total) > 1e-6:
        raise ValueError(
            "engine_patch doğrulaması: total_thrust_n = count × max_thrust_n değil "
            f"({info.get('total_thrust_n')} != {expected_total})"
        )
    name, _template_path, raw = _resolve_turbine_template()
    if name != str(info["engine_name"]):
        raise ValueError(
            f"engine_patch doğrulaması: motor şablonu {name!r}, manifest "
            f"{info['engine_name']!r}"
        )
    stock = _engine_tag_values(raw.decode("utf-8"), _ENGINE_PATCH_TAGS)
    sfc_scale = float(info.get("sfc_scale", 1.0))
    ratios = {
        "milthrust": per_engine_scale,
        "maxthrust": per_engine_scale,
        "tsfc": sfc_scale,
        "atsfc": sfc_scale,
    }
    for tag, ratio in sorted(ratios.items()):
        expected = stock[tag] * ratio
        tolerance = max(1e-6, abs(expected) * 1e-6)
        if abs(actual[tag] - expected) > tolerance:
            raise ValueError(
                f"engine_patch doğrulaması: {tag} motor-başı ölçekle uyuşmuyor "
                f"(gerçek={actual[tag]}, beklenen={expected} = stok {stock[tag]} × {ratio})"
            )
    expected_scale = total_thrust_scale(count, max_thrust_n)
    if abs(thrust_scale - expected_scale) > 1e-9:
        raise ValueError(
            "engine_patch doğrulaması: thrust_scale = count × max_thrust_n / 129000 "
            f"değil ({thrust_scale} != {expected_scale})"
        )
    spool_tau = info.get("spool_tau_s")
    bypass_expected = (
        stock["bypassratio"]
        if spool_tau is None
        else bypass_ratio_from_spool_tau(float(spool_tau))
    )
    if "bypass_ratio" in info and abs(float(info["bypass_ratio"]) - bypass_expected) > 1e-6:
        raise ValueError(
            "engine_patch doğrulaması: bypass_ratio spool_tau_s/stok ile uyuşmuyor "
            f"(manifest={info['bypass_ratio']}, beklenen={bypass_expected})"
        )
    bypass_tol = max(1e-6, abs(bypass_expected) * 1e-6)
    if abs(actual["bypassratio"] - bypass_expected) > bypass_tol:
        raise ValueError(
            "engine_patch doğrulaması: bypassratio motor dosyası değeri uyuşmuyor "
            f"(gerçek={actual['bypassratio']}, beklenen={bypass_expected})"
        )


def _verify_inertia(aircraft_root: ET.Element, info: dict[str, Any]) -> None:
    """Manifest ``inertia`` bloğunu üretilen XML'de kanıtlar (W10-PHYS).

    Kontroller: dört düğüm (ixx, iyy, izz, ixz) ``SLUG*FT2`` biriminde ve
    pozitif tanımlı (Ixx, Iyy, Izz > 0; Ixx·Izz − Ixz² > 0); manifest
    ``scale`` alanları formülle (m/m0, r=b/b0) tutarlı; XML değerleri
    ``before × formül`` ve manifest ``after`` ile (4 ondalık yazım toleransı)
    örtüşür.
    """
    mass_balance = _require_node(aircraft_root, "mass_balance", "üretilen varyant")
    actual: dict[str, float] = {}
    for field in _INERTIA_FIELDS:
        node = _require_node(mass_balance, field, "üretilen varyant/mass_balance")
        _expect_unit(node, _INERTIA_UNIT, f"mass_balance/{field}")
        actual[field] = _number(node, f"verify mass_balance/{field}")
    for field in ("ixx", "iyy", "izz"):
        if actual[field] <= 0.0:
            raise ValueError(f"inertia doğrulaması: {field} pozitif değil: {actual[field]}")
    determinant = actual["ixx"] * actual["izz"] - actual["ixz"] ** 2
    if determinant <= 0.0:
        raise ValueError(
            "inertia doğrulaması: atalet tensörü pozitif tanımlı değil "
            f"(Ixx·Izz − Ixz² = {determinant})"
        )
    anchor = info["anchor"]
    mass_scale = float(info["m_kg"]) / float(anchor["m0_kg"])
    span_scale = float(info["b_m"]) / float(anchor["b0_m"])
    expected_scales = {
        "ixx": mass_scale * span_scale**2,
        "iyy": mass_scale,
        "izz": mass_scale,
        "ixz": mass_scale * span_scale,
    }
    scale = info["scale"]
    for field in _INERTIA_FIELDS:
        if abs(float(scale[field]) - expected_scales[field]) > 1e-9:
            raise ValueError(
                f"inertia doğrulaması: {field} ölçeği formülle uyuşmuyor "
                f"(manifest {scale[field]}, beklenen {expected_scales[field]})"
            )
        expected_after = float(info["before"][field]) * expected_scales[field]
        if abs(actual[field] - expected_after) > 5e-4:
            raise ValueError(
                f"inertia doğrulaması: {field} XML değeri formülle uyuşmuyor "
                f"(XML {actual[field]}, beklenen {expected_after})"
            )
        if abs(actual[field] - float(info["after"][field])) > 1e-6:
            raise ValueError(
                f"inertia doğrulaması: {field} XML değeri manifest after ile uyuşmuyor "
                f"(XML {actual[field]}, manifest {info['after'][field]})"
            )


def _verify_control_tail(aircraft_root: ET.Element, report: dict[str, Any]) -> None:
    """``control_surface_scale`` + ``tail_volume_ratio`` bloklarını XML'de kanıtlar.

    Her blok için: ``identity`` ise ``modified`` boş olmalı; değilse kayıtlı
    her tablo/sabit için örnek hücre/değer manifest'teki ``new`` ile (6
    ondalık biçim tavanıyla 5e-7) eşleşir, ``factor == control_factor ×
    tail_factor`` tutarlıdır ve kuyruk bloğundaki ``metrics`` alanları
    (htailarea/vtailarea) XML'deki değerle örtüşür.
    """
    for key in ("control_surface_scale", "tail_volume_ratio"):
        block = report.get(key)
        if not isinstance(block, dict):
            continue
        modified = block.get("modified") or []
        if block.get("identity") and modified:
            raise ValueError(f"verify {key}: identity blokta değişiklik kaydı var")
        for entry in modified:
            factor = float(entry["factor"])
            expected_factor = float(entry["control_factor"]) * float(entry["tail_factor"])
            if abs(factor - expected_factor) > 1e-9:
                raise ValueError(
                    f"verify {key}/{entry['function']}: çarpan tutarsız "
                    f"({factor} != {expected_factor})"
                )
            if entry["kind"] == "value":
                node = aircraft_root.find(str(entry["field"]))
                if node is None:
                    raise ValueError(
                        f"verify {key}: değer alanı üretilen XML'de yok: {entry['field']}"
                    )
                actual = _number(node, f"verify {key}/{entry['function']}")
                expected = float(entry["value"]["new"])
            else:
                name = str(entry["function"])
                table = _find_function_table(aircraft_root, name)
                _cols, rows = _parse_table_data(table, f"verify {key}/{name}")
                sample = entry["value_sample"]
                row = rows[int(sample["row_index"])]
                actual = row[1][int(sample["column_index"])]
                expected = float(sample["new"])
            if abs(actual - expected) > 5e-7:
                raise ValueError(
                    f"verify {key}/{entry['function']}: örnek değer uyuşmuyor "
                    f"(beklenen {expected}, üretilen {actual})"
                )
        for tag, record in (block.get("metrics") or {}).items():
            node = aircraft_root.find(str(record["field"]))
            if node is None:
                raise ValueError(
                    f"verify {key}: metrics/{tag} alanı üretilen XML'de yok"
                )
            actual = _number(node, f"verify {key}/metrics/{tag}")
            if abs(actual - float(record["new"])) > 1e-4:
                raise ValueError(
                    f"verify {key}/metrics/{tag}: değer uyuşmuyor "
                    f"(beklenen {record['new']}, üretilen {actual})"
                )


def _verify_propulsion(aircraft_root: ET.Element, info: dict[str, Any]) -> None:
    """Manifest ``propulsion`` bloğunu üretilen uçak XML'inde kanıtlar (W10-PHYS).

    Kontroller: ``<propulsion>`` altında ``count`` kadar ``<engine>`` var ve
    her biri manifest ``engine_file``'ına referans veriyor; her motorda aynı
    ``thruster_file`` ile bir ``<thruster>`` ve ``IN`` birimli konum var;
    thruster konumları manifest ``thrusters[i].location_m`` ile (→ inç,
    4 ondalık yazım toleransı) örtüşüyor.
    """
    propulsion = _require_node(aircraft_root, "propulsion", "üretilen varyant")
    engines = propulsion.findall("engine")
    count = int(info["count"])
    if len(engines) != count:
        raise ValueError(
            f"propulsion doğrulaması: motor bloğu sayısı {len(engines)}, beklenen {count}"
        )
    engine_file = str(info["engine_file"])
    thruster_file = str(info.get("thruster_file") or "")
    thruster_records = info.get("thrusters") or []
    if len(thruster_records) != count:
        raise ValueError(
            f"propulsion doğrulaması: thruster kaydı {len(thruster_records)}, beklenen {count}"
        )
    for index, (engine, record) in enumerate(zip(engines, thruster_records)):
        if (engine.get("file") or "") != engine_file:
            raise ValueError(
                f"propulsion doğrulaması: motor[{index}] dosyası "
                f"{engine.get('file')!r}, beklenen {engine_file!r}"
            )
        thruster = engine.find("thruster")
        if thruster is None:
            raise ValueError(f"propulsion doğrulaması: motor[{index}] <thruster> yok")
        if (thruster.get("file") or "") != thruster_file:
            raise ValueError(
                f"propulsion doğrulaması: motor[{index}] thruster dosyası "
                f"{thruster.get('file')!r}, beklenen {thruster_file!r}"
            )
        where = f"propulsion/engine[{index}]/thruster/location"
        location = _require_node(thruster, "location", where.rsplit("/", 1)[0])
        _expect_unit(location, "IN", where)
        for axis in ("x", "y", "z"):
            node = _require_node(location, axis, where)
            actual = _number(node, f"verify propulsion/thruster[{index}]/{axis}")
            expected_in = float(record["location_m"][axis]) * _IN_PER_M
            if abs(actual - expected_in) > 5e-3:
                raise ValueError(
                    f"propulsion doğrulaması: thruster[{index}] {axis} "
                    f"beklenen={expected_in} in gerçek={actual} in"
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
    8. Engine-patch aktifse motor dosyası well-formed mı, etiket değerleri
       manifest ``engine_patch.values`` ve motor-başı ölçekle örtüşüyor mu
       (``_verify_engine_patch``)?
    9. ``inertia`` bloğu: atalet düğümleri birim/pozitif tanımlı/formül
       tutarlı mı (``_verify_inertia``)?
    10. ``control_surface_scale`` / ``tail_volume_ratio`` blokları: kayıtlı
        tablo/sabit örnekleri + metrics alanları XML'de mi
        (``_verify_control_tail``)?
    11. ``propulsion`` bloğu: ``count`` kadar motor/thruster klonu ve
        thruster konumları manifestle tutarlı mı (``_verify_propulsion``)?
        (Son üç kontrol, bu blokları taşıyan yeni raporlarda çalışır; eski
        raporlarda atlanır.)

    **W11 üretilmiş modeller:** ``report["kind"] == "generated"`` ise (stok
    şablon kullanılmadan ``aircraft_xml.export_jsbsim_aircraft`` ile üretilen
    model) doğrulama ``aircraft_xml.verify_generated_variant(report)``
    fonksiyonuna delege edilir ve erken dönülür; aşağıdaki legacy zincir
    (``export_f16_variant`` raporları) birebir aynı kalır.

    Args:
        report: ``export_f16_variant`` (ya da ``kind="generated"`` için
            ``export_jsbsim_aircraft``) tarafından döndürülen rapor sözlüğü.

    Returns:
        ``True`` — tüm kontroller geçti.

    Raises:
        ValueError: Herhangi bir kontrol başarısız olursa (Türkçe mesaj).
        KeyError: Raporda beklenen anahtar eksikse.
    """
    if report.get("kind") == "generated":
        from . import aircraft_xml  # tembel import: döngüsel import yok

        return aircraft_xml.verify_generated_variant(report)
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
    pointmass_nodes = mass_balance.findall("pointmass")
    if not pointmass_nodes or pointmass_nodes[0].get("name") != "cg_trim":
        raise ValueError(
            "mass_balance/pointmass[0] cg_trim olmalı (W12.2 sıfır-kütle "
            "trim pointmass'i; JSBSim indeksi 0)"
        )
    cg_trim_weight = _require_node(pointmass_nodes[0], "weight", "mass_balance/cg_trim")
    if abs(_number(cg_trim_weight, "verify cg_trim/weight")) > 1e-9:
        raise ValueError("mass_balance cg_trim pointmass ağırlığı 0 olmalı (W12.2)")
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

    inertia_info = report.get("inertia")
    if inertia_info is not None:
        _verify_inertia(aircraft_root, inertia_info)

    if "control_surface_scale" in report or "tail_volume_ratio" in report:
        _verify_control_tail(aircraft_root, report)

    propulsion_info = report.get("propulsion")
    if propulsion_info is not None:
        _verify_propulsion(aircraft_root, propulsion_info)
    return True
