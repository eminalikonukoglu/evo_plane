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
korunur — aero tablolarının parametrik bağlanması Faz 2'dir. İniş takımı
patch'i oran-ölçeklemedir: ``gear_height_m`` mutlak yazılmaz, yalnız
``type="BOGEY"`` kontak z'leri Gen 0 ankrajlı çarpanla ölçeklenir. ``verify_variant`` üretim sonrası self-check yapar (well-formed +
sha256 + patch kanıtı). Şablon katmanının ilk parçaları ``mass_balance_xml``
ve ``reset_payload_xml`` burada durur; ``jsbsim_model_name`` deterministik
model adı üretir. ``export_jsbsim_xml`` (sıfırdan ``fdm_config`` üretimi)
hâlâ Faz 1 stub'ıdır.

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
import re
import shutil
import string
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from xml.dom import minidom

from .conversion import F16_GEN0_SOURCE
from .definition import AircraftDefinition

__all__ = [
    "export_f16_variant",
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "locate_f16_xml",
    "mass_balance_xml",
    "reset_payload_xml",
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


def export_f16_variant(
    definition: AircraftDefinition | dict[str, Any],
    out_dir: str | Path,
    *,
    reset_name: str = "gen_variant",
    payload_kg: float = 0.0,
    payload_station_m: float = 0.0,
    avionics_kg: float = 0.0,
    avionics_station_m: float = 0.0,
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

    Korunanlar (aynen): 41 aero fonksiyonu/tablo (Faz 2), FCS, ``STRUCTURE``
    kontak konumları, takım yay/damper/sürtünme değerleri, yakıt tankları,
    atalet değerleri (SLUG*FT2; kütle-oranı ölçeklemesi
    Faz 2), ``system``/``engine`` referansları. Motor itkisi uçak XML'inde
    değil ``engine/F100-PW-229.xml`` dosyasında olduğundan itki alanı bu
    fazda patch'lenemez — motor dosyası kaynak hâliyle kopyalanır ve
    ``engine.max_thrust_n`` sözleşme değeri raporda kaydedilir (Faz 2'de
    engine dosyası üretimi). ``mtow_kg``'nin XML karşılığı yoktur; kütle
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
        avionics_station_m: Aviyonik istasyon (CG'den ileri-pozitif metre).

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
        * ``engine`` / ``tanks`` / ``notes``: koruma kararı notları.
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
                "itki uçak XML'inde değil motor dosyasında olduğundan "
                f"({', '.join(engine_names)}) korunur; engine üretimi Faz 2"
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
    return report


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
    return True
