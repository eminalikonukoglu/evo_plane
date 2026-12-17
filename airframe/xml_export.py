"""JSBSim XML çıktı katmanı — A2 (Gövde / AeroSandbox).

plan.md §4 adım 1: gövde optimizasyonu biter, yeni uçak fiziği **JSBSim
XML'e aktarılır**; A4 (JSBSim Koşumcu) bu XML'i ``aircraft.xml`` olarak
Tier-1 koşumlarında kullanır (plan.md §14.1 A4 satırı).

**Bugün çalışan kısım:** ``jsbsim_model_name`` — ``aircraft_id`` değerinden
geçerli ve deterministik bir JSBSim model adı üretir; ayrıca Faz 1
parametrik XML üreticisinin ilk parçaları: ``mass_balance_xml`` (kütle-denge
bloğu şablonu) ve ``reset_payload_xml`` (reset00 payload eki,
docs/jet_model_scan.md §4 Risk 2 çözüm yolu). Tam ``export_jsbsim_xml`` hâlâ
Faz 1 stub'ıdır.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import string
from pathlib import Path
from typing import Any

__all__ = [
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "mass_balance_xml",
    "reset_payload_xml",
]

_ASCII_SAFE: frozenset[str] = frozenset(string.ascii_lowercase + string.digits)
# Model adında korunacak tek karakter kümesi: küçük harf ascii + rakam.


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

    plan.md §11 Faz 1 madde 2 ve docs/jet_model_scan.md §4 Risk 2: f16.xml
    boş kütleyi tek ``emptywt`` (17,400 lb) düğümünde tutar; F-16U dönüşümünün
    kaldırma/ekleme kütleleri bu şablonla nokta-kütle (pointmass) satırlarına
    ayrıştırılır: **boş gövde + aviyonik paketi + (isteğe bağlı) payload**.
    JSBSim'de pointmass'lar ``emptywt`` İÇİNDE sayılır; bu nedenle üç
    satırın toplamı ``empty_mass_kg``'ye eşitlenir (boş gövde payı = kalan
    kütle).

    Atalet değerleri **zorunlu argümandır**: f16.xml'den kesin değerler
    (ixx ≈ 49,624 slug·ft² mertebesi gibi) buraya GÖMÜLMEZ; Faz 1'de f16.xml
    otomatik parse edilip bu parametrelere bağlanacak (scan §2: f16'da
    ``ixz ≠ 0`` çapraz atalet vardır; bu nedenle ``inertia_ixz`` de zorunludur).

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
        avionics_mass_kg: Aviyonik paket pointmass'ı (kg; ≥ 0).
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

    lines: list[str] = [
        "  <mass_balance>",
        f'    <ixx unit="KG*M2"> {inertia_ixx:.6g} </ixx>',
        f'    <iyy unit="KG*M2"> {inertia_iyy:.6g} </iyy>',
        f'    <izz unit="KG*M2"> {inertia_izz:.6g} </izz>',
        f'    <ixz unit="KG*M2"> {inertia_ixz:.6g} </ixz>',
        f'    <emptywt unit="KG"> {empty_mass_kg:.3f} </emptywt>',
        '    <location name="CG" unit="M">',
        f"      <x> {cg_x_m:.4f} </x>",
        f"      <y> {cg_y_m:.4f} </y>",
        f"      <z> {cg_z_m:.4f} </z>",
        "    </location>",
    ]
    lines += pointmass("airframe-structure", structure_kg, 0.0)
    if avionics_mass_kg > 0.0:
        lines += pointmass("avionics-package", avionics_mass_kg, avionics_station_m)
    if payload_mass_kg > 0.0:
        lines += pointmass("payload-bay", payload_mass_kg, payload_station_m)
    lines.append("  </mass_balance>")
    return "\n".join(lines) + "\n"


def reset_payload_xml(payload_used_kg: float) -> str:
    """Reset00 şablonuna eklenecek payload snippet'ini üretir (Risk 2 yolu).

    docs/jet_model_scan.md §4 Risk 2: boş kütle tek ``emptywt`` düğümünde
    sabit noktalı olduğu için MTOW+%20 ve payload senaryolarının kütle
    farkı reset dosyasına XML-eklemeyle taşınır; A3 senaryo üreticisi
    ``reset00`` şablonuna buradan bağlanır. JSBSim nokta-kütlesi çalışma
    anında property ile değişmediği için snippet iki iş görür: (1) senaryo
    tohumunu yeniden-üretilebilir kılar (payload değeri property olarak
    yazılır); (2) A4 koşumcu bu değeri okuyup ``mass_balance_xml`` ile
    ``aircraft.xml``'i payload'a göre yeniden üretir (plan.md §4 adım 1,
    Faz 1 parametrik XML üretici hattı).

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
        "  <!-- A3 senaryo tohumu; A4 değeri mass_balance_xml ile XML'e taşır -->\n"
        f'  <property value="{payload_used_kg:.3f}">'
        " airframe/payload-used-kg </property>\n"
    )
