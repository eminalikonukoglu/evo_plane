"""W11-XML — Stok şablondan bağımsız gerçek JSBSim aircraft XML üreticisi.

Plan ``docs/w11_plan.md`` §2.4: ``airframe/xml_export.py`` stok ``f16.xml``
şablonunu patch'lemek yerine, v2 gövde tanımı + aero sözlüğü + kütle bütçesi
verildiğinde **tam bir ``fdm_config``** (``<fileheader>``, ``<metrics>``,
``<mass_balance>``, ``<ground_reactions>``, ``<propulsion>``,
``<flight_control>``, ``<aerodynamics>``) ve ``reset_<ad>.xml`` üretir. Çıktı
deterministiktir: aynı girdi + aynı dizin → bayt-eşit dosyalar (sayı biçimi
sabit, düğüm sırası sabit, tarih sabit).

Girdiler
--------

* ``definition``: ``AircraftDefinition`` ya da sözleşme sözlüğü (v2 kök
  blokları ``topology``, ``control_surfaces``, ``mass_balance`` … ``extra`` /
  alanlardan okunur; ``AircraftDefinition.from_dict`` ile doğrulanır).
* ``aero``: ``airframe.aero_model.estimate_aircraft_aero`` sözleşmesi (plan
  §2.1). ``None`` ise tembel import ile çağrılır. Eksik anahtarlar güvenli
  ``.get`` varsayılanlarıyla ele alınır; ``grid["elevator"]`` tabloları yoksa
  doğrusal türev fallback'i kullanılır.
* ``mass``: ``airframe.mass_budget.estimate_mass_budget`` sözleşmesi (plan
  §2.2). ``None`` ise tembel import ile çağrılır. ``definition.mass_balance``
  bloğu atalet/CG için önceliklidir.

Koordinat sistemi (tek yerde tanımlı)
-------------------------------------

Genom v2 gövde ekseni: **x ileri, y sağa, z yukarı**; kanat kök hücum kenarı
x=0. Üreticinin JSBSim **yapısal** çerçevesi (tüm ``<location>`` düğümleri,
inç; stok f16.xml ile doğrulandı: CG z = −5.1, BOGEY kontak z = −72, EYEPOINT
z = +29.5, burun tekeri x = −299.6 < CG x = −193):

* **x**: burun ucundan geriye (pozitif = kuyruğa doğru; JSBSim yapısal X
  ekseni geriye pozitiftir, burun x=0'da iken gövde noktaları x>0'dır),
* **y**: sağa pozitif,
* **z**: **yukarı** pozitif; referans çizgi **CG** (CG z = 0).

CG ``(x_cg_in, 0, 0)``'dir; ``AERORP`` **tam CG'ye** konur (aero sözlüğünün
momentleri CG referanslıdır; JSBSim AERORP→CG aktarımı sıfırdır). İniş takımı
kontakları ``z = −gear_height_m`` (inç) yani CG'nin tam ``gear_height_m``
altındadır; ``x``/``y`` CG'den türetilir. Motor/tank/pointmass konumları aynı
çerçevededir. JSBSim **kuvvet/moment** katsayıları ise gövde eksenlerini
kullanır: X ileri, Y sağ, Z aşağı (aero fonksiyonları CL/CD/CY/Cl/Cm/Cn
standart aerodinamik işaretleriyle bu eksenlere yazılır).

Aero katsayı işaret/eksen sözleşmesi (AeroSandbox → JSBSim)
----------------------------------------------------------

Standart aerodinamik katsayı sözleşmesi iki tarafta da aynıdır: CL (yukarı),
CD (sürükleme), CY (+y sağ kuvvet), Cl (roll right +), Cm (burun yukarı +),
Cn (burun sağa +). Aero sözlüğündeki **kontrol türevi işaretleri** kaynak
modele göre farklı olabileceğinden (ör. canard'da pozitif δ burun-yukarı
moment verebilir) üretici yönü sayısal türevden belirler ve XML'i şu komut
sözleşmesine normalize eder (stok F-16 koşumcusu / ``flight.py`` otopilotu ile
uyumlu):

* ``fcs/elevator-pos-rad`` **+** → burun-aşağı moment artışı (``dCm/dδ < 0``),
* ``fcs/aileron-pos-rad`` **+** → sağa yatış (``dCl/dδ > 0``),
* ``fcs/rudder-pos-rad`` **+** → burnu sağa (``dCn/dδ > 0``).

FCS kanalları ``fcs/elevator-cmd-norm`` (+, burun-aşağı) → ``aerosurface_scale``
ile doğrudan ``fcs/elevator-pos-rad`` (± mixer ``max_deg`` rad) üretir. Aero
sözlüğünün δ ekseni (``grid["delta_deg"]`` / ``control`` türevleri) bu
sözleşmeye göre gerekirse ters çevrilir: ``e_xml = sign · δ_aero`` (sign = ±1;
``elevator`` için ``sign = −sign(dCm/dδ)``, ``aileron`` için
``sign = sign(dCl/dδ)``, ``rudder`` için ``sign = sign(dCn/dδ)``). Böylece
AeroSandbox tabanlı kanat elevonu (TE-down + → burun-aşağı) doğrudan,
kanat-önü canard (TE-down + → burun-yukarı) ters çevrilerek yazılır. İşaretler
raporda ``aero_model.control_signs`` altında kanıtlanır.

Aero fonksiyonları (``<aerodynamics>``; her biri ``aero/qbar-psf ·
metrics/Sw-sqft [· boyut] · …``):

* LIFT: ``CLtb`` (α×δe 2B tablo; yoksa doğrusal CL0+CLa·α+CLδe·δe), ``CLq``
  (q̂ = q·c̄/2V, ``aero/ci2vel``), ``CLDsb`` (δsb).
* DRAG: ``CDtb`` (α×δe 2B tablo; yoksa doğrusal), ``CDDsb`` (δsb·CDsb),
  ``CDgear`` (gear-pos-norm·CDgear).
* SIDE: ``CYb`` (β·CYβ; α-tablosu ya da sabit), ``CYp/CYr`` (p̂/r̂,
  ``aero/bi2vel``), ``CYDa/CYdr``.
* ROLL: ``Clb`` (β·Clβ, ×b), ``Clp/Clr`` (p̂/r̂), ``Clda/Cldr``.
* PITCH: ``Cmtb`` (α×δe 2B tablo; yoksa doğrusal, ×c̄), ``Cmq`` (q̂), ``CmDsb``.
* YAW: ``Cnb`` (β·Cnβ, ×b), ``Cnp/Cnr`` (p̂/r̂), ``Cnda/Cndr``.

Eksik sönümleme türevleri (Clp, Cmq, Cnr, Cyp, Cnp, Cyr, CLq) 0; eksik
hız-brake türevleri makul sabitler (``_DEFAULT_CDSB`` vb.); kuyruk/kanat
referans boyutları ``metrics`` bloğundan JSBSim tarafından hesaplanır
(``metrics/Sw-sqft``, ``metrics/bw-ft``, ``metrics/cbarw-ft``).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.dom import minidom
from xml.sax.saxutils import escape as _xml_escape

from . import fcs_mixer, xml_export
from .definition import AircraftDefinition

__all__ = [
    "GENERATED_SOURCE_LABEL",
    "export_jsbsim_aircraft",
    "verify_generated_variant",
]

#: Üretilen modellerin kaynak etiketi (``source.path``); stok şablon değil.
GENERATED_SOURCE_LABEL: str = "<generated>"

# --- birim çevirileri (JSBSim İngiliz birimi ↔ sözleşme SI) -------------------
_M_PER_IN: float = 0.0254
_IN_PER_M: float = 1.0 / 0.0254
_FT_PER_M: float = 1.0 / 0.3048
_SQFT_PER_M2: float = 1.0 / 0.09290304
_KG_PER_LB: float = 0.45359237
_LB_PER_KG: float = 1.0 / 0.45359237
#: 1 kg·m² = 0.737562149... slug·ft² (1 slug·ft² = 1.355817948 kg·m²).
_SLUGFT2_PER_KGM2: float = 0.7375621492772654
_DEG_PER_RAD: float = 180.0 / math.pi
_RAD_PER_DEG: float = math.pi / 180.0

#: Stok motor/itrüker dosyaları (out_dir'e kopyalanır; motor dosyasına tanımın
#: itki ölçeği ``xml_export`` motor yaması mekanizmasıyla yazılır, bant dışıysa
#: stok kopya kalır — bkz. ``_apply_engine_patch``).
_ENGINE_FILE: str = "F100-PW-229"
_THRUSTER_FILE: str = "direct"
#: Stok F100-PW-229 toplam itki ölçeği (çapa: 129000 N) — tank ölçeği için.
_ANCHOR_TOTAL_THRUST_N: float = 129000.0
_ANCHOR_MTOW_KG: float = 13900.0
#: flight.py'nin yazdığı tank kapasite tabanı (tank[0..1] iç, tank[2..3] dış).
_BASE_TANK_CAPACITIES_LBS: tuple[float, ...] = (3486.0, 3486.0, 2991.0, 2991.0)
_TANK_COUNT: int = 4

#: JSBSim XSL işlem-işlemi (stok f16.xml başlığıyla aynı).
_JSBSIM_XSL_PI: str = (
    '<?xml-stylesheet type="text/xsl" href="http://jsbsim.sourceforge.net/JSBSim.xsl"?>'
)
_PAYLOAD_PROPERTY: str = xml_export._PAYLOAD_PROPERTY
_RESET_NAME_RE: re.Pattern[str] = re.compile(r"^[a-z][a-z0-9_-]*$")

#: FCS kanal varsayılanları (mixer boş kanal bıraktığında kullanılır).
#: Reset IC irtifası (stok reset00 emsali); iniş takımı statik çökmesi buna göre seçilir.
_RESET_ALTITUDE_FT: float = 5.5
_DEFAULT_CHANNEL_MAX_DEG: float = 20.0
_SPEEDBRAKE_MAX_DEG: float = 45.0
_STEER_MAX_DEG: float = 60.0
_CD_GEAR: float = 0.027
_DEFAULT_CDSB_PER_RAD: float = 0.05
_DEFAULT_CMSB_PER_RAD: float = 0.02
_DEFAULT_CLSB_PER_RAD: float = 0.0

_TAILLESS_LAYOUTS: frozenset[str] = frozenset({"flying_wing", "bwb", "lifting_body"})
_AXIS_ORDER: tuple[str, ...] = ("LIFT", "DRAG", "SIDE", "ROLL", "PITCH", "YAW")
_REQUIRED_FUNCTIONS: dict[str, tuple[str, ...]] = {
    "LIFT": ("aero/coefficient/CLtb", "aero/coefficient/CLq", "aero/coefficient/CLDsb"),
    "DRAG": ("aero/coefficient/CDtb", "aero/coefficient/CDDsb", "aero/coefficient/CDgear"),
    "SIDE": (
        "aero/coefficient/CYb",
        "aero/coefficient/CYp",
        "aero/coefficient/CYr",
        "aero/coefficient/CYDa",
        "aero/coefficient/CYdr",
    ),
    "ROLL": (
        "aero/coefficient/Clb",
        "aero/coefficient/Clp",
        "aero/coefficient/Clr",
        "aero/coefficient/Clda",
        "aero/coefficient/Cldr",
    ),
    "PITCH": ("aero/coefficient/Cmtb", "aero/coefficient/Cmq", "aero/coefficient/CmDsb"),
    "YAW": (
        "aero/coefficient/Cnb",
        "aero/coefficient/Cnp",
        "aero/coefficient/Cnr",
        "aero/coefficient/Cnda",
        "aero/coefficient/Cndr",
    ),
}


# ---------------------------------------------------------------------------
# Biçimlendirme ve doğrulama yardımcıları
# ---------------------------------------------------------------------------


def _fmt(value: float, digits: int = 4) -> str:
    """Sonlu sayıyı sabit ondalıklı metne çevirir (``-0.0`` → ``0.0``).

    Raises:
        ValueError: Değer sonlu değilse (NaN/sonsuz XML'e yazılmaz).
    """
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"XML'e yazılacak sayı sonlu değil: {value!r}")
    text = f"{number:.{digits}f}"
    if text.startswith("-") and float(text) == 0.0:
        text = text[1:]
    return text


def _num(mapping: Any, key: str, default: float | None = None) -> float | None:
    """Sözlükten sonlu sayı okur; yoksa/geçersizse ``default`` döndürür."""
    if not isinstance(mapping, dict):
        return default
    value = mapping.get(key, default)
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    return number if math.isfinite(number) else default


def _positive(value: float | None, where: str) -> float:
    """Pozitif ve sonlu değeri doğrular; değilse Türkçe ``ValueError``."""
    if value is None or not math.isfinite(float(value)) or float(value) <= 0.0:
        raise ValueError(f"{where} pozitif ve sonlu olmalı: {value!r}")
    return float(value)


def _json_safe(value: Any) -> Any:
    """Değeri JSON uyumlu düz Python türlerine indirger (numpy vb. için)."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None
    item = getattr(value, "item", None)
    if callable(item) and not isinstance(value, (dict, list, tuple)):
        try:
            return _json_safe(item())
        except (TypeError, ValueError):
            return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return str(value)


def _normalize_definition(definition: AircraftDefinition | dict[str, Any]) -> dict[str, Any]:
    """Tanımı doğrular ve düz sözleşme sözlüğüne çevirir.

    ``AircraftDefinition.to_dict`` kayıpsız tur sağlar; v2 kök blokları
    (``topology``, ``control_surfaces``, ``mass_balance`` …) ``extra`` ya da
    tipli alanlardan geri gelir.

    Raises:
        TypeError: Girdi sözlük ya da ``AircraftDefinition`` değilse.
        ValueError: Zorunlu alan eksik ya da alanlar şema dışıysa.
    """
    if isinstance(definition, AircraftDefinition):
        return definition.to_dict()
    if not isinstance(definition, dict):
        raise TypeError(
            f"definition AircraftDefinition ya da sözlük olmalı; "
            f"gelen: {type(definition).__name__}"
        )
    try:
        parsed = AircraftDefinition.from_dict(definition)
    except KeyError as exc:
        raise ValueError(f"aircraft_def zorunlu alan eksik: {exc}") from exc
    return parsed.to_dict()


def _sanitize_reset_name(reset_name: str) -> str:
    """``reset_name`` değerini JSBSim dosya adı kurallarına indirger."""
    name = str(reset_name).strip().lower()
    if not _RESET_NAME_RE.match(name):
        raise ValueError(
            "reset_name küçük harf/rakam/'_'/'-' olmalı ve harf ile başlamalı: "
            f"{reset_name!r}"
        )
    return name


# ---------------------------------------------------------------------------
# Aero sözlüğü → tablo/türev çıkarımı
# ---------------------------------------------------------------------------


def _extract_elevator_tables(aero: dict[str, Any]) -> dict[str, Any] | None:
    """``grid`` bloğundan α×δe 2B tablolarını (CL, Cm, CD) çıkarır.

    Returns:
        ``alpha_deg`` / ``delta_deg`` artan sıralı (derece) ve aynı sıraya
        getirilmiş ``CL``/``Cm``/``CD`` matrisleri; blok yoksa/bozuksa ``None``
        (çağıran doğrusal türev fallback'ine düşer).
    """
    grid = aero.get("grid")
    if not isinstance(grid, dict):
        return None
    alpha_raw = grid.get("alpha_deg")
    delta_raw = grid.get("delta_deg")
    elev = grid.get("elevator")
    if not (isinstance(alpha_raw, (list, tuple)) and isinstance(delta_raw, (list, tuple))):
        return None
    if not isinstance(elev, dict) or len(alpha_raw) < 2 or len(delta_raw) < 2:
        return None
    try:
        alpha_vals = [float(x) for x in alpha_raw]
        delta_vals = [float(x) for x in delta_raw]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(x) for x in alpha_vals + delta_vals):
        return None
    if len(set(alpha_vals)) != len(alpha_vals) or len(set(delta_vals)) != len(delta_vals):
        return None
    na, nd = len(alpha_vals), len(delta_vals)
    parsed: dict[str, list[list[float]]] = {}
    for key in ("CL", "Cm", "CD"):
        rows = elev.get(key)
        if not isinstance(rows, (list, tuple)) or len(rows) != na:
            return None
        matrix: list[list[float]] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) != nd:
                return None
            try:
                values = [float(v) for v in row]
            except (TypeError, ValueError):
                return None
            if not all(math.isfinite(v) for v in values):
                return None
            matrix.append(values)
        parsed[key] = matrix
    alpha_order = sorted(range(na), key=lambda index: alpha_vals[index])
    delta_order = sorted(range(nd), key=lambda index: delta_vals[index])
    return {
        "alpha_deg": [alpha_vals[i] for i in alpha_order],
        "delta_deg": [delta_vals[j] for j in delta_order],
        "CL": [[parsed["CL"][i][j] for j in delta_order] for i in alpha_order],
        "Cm": [[parsed["Cm"][i][j] for j in delta_order] for i in alpha_order],
        "CD": [[parsed["CD"][i][j] for j in delta_order] for i in alpha_order],
    }


def _control_section(aero: dict[str, Any], channel: str) -> dict[str, Any]:
    """``aero["control"][channel]`` sözlüğünü güvenli döndürür."""
    control = aero.get("control")
    if not isinstance(control, dict):
        return {}
    section = control.get(channel)
    return section if isinstance(section, dict) else {}


def _elevator_sign(aero: dict[str, Any], tables: dict[str, Any] | None) -> float:
    """Elevator ekseni işaretini belirler: ``e_xml = sign · δ_aero``.

    ``sign = −sign(dCm/dδ)`` → XML'de pozitif ``fcs/elevator-pos-rad`` her
    zaman burun-aşağı moment (negatif Cm katkısı) üretir. Türev
    ``control.elevator.dCm_ddelta_deg`` yoksa/sıfırsa tablodan (α≈0 satırı, δ
    uçları arası eğim) tahmin edilir; o da yoksa ``+1``.
    """
    dcm = _num(_control_section(aero, "elevator"), "dCm_ddelta_deg")
    if dcm is not None and abs(dcm) > 1e-12:
        return -1.0 if dcm > 0.0 else 1.0
    if tables is not None:
        alpha = tables["alpha_deg"]
        row = tables["Cm"][min(range(len(alpha)), key=lambda i: abs(alpha[i]))]
        delta = tables["delta_deg"]
        span = delta[-1] - delta[0]
        if span > 0.0:
            slope = (row[-1] - row[0]) / span
            if abs(slope) > 1e-12:
                return -1.0 if slope > 0.0 else 1.0
    return 1.0


def _orient_elevator_tables(tables: dict[str, Any], sign_e: float) -> dict[str, Any]:
    """Aero δe eksenini XML (burun-aşağı +) eksenine çevirir.

    ``e_xml = sign_e · δ_aero`` → ``table_xml(α, e) = table_aero(α, sign_e·e)``;
    ``sign_e = −1`` iken sütunlar negatiflenip ters çevrilir, böylece sütunlar
    yine artan sıradadır.
    """
    delta = tables["delta_deg"]
    pairs = sorted(((sign_e * delta[j]), j) for j in range(len(delta)))
    columns_deg = [pair[0] for pair in pairs]
    col_index = [pair[1] for pair in pairs]
    return {
        "alpha_deg": list(tables["alpha_deg"]),
        "elevator_deg": columns_deg,
        "CL": [[row[j] for j in col_index] for row in tables["CL"]],
        "Cm": [[row[j] for j in col_index] for row in tables["Cm"]],
        "CD": [[row[j] for j in col_index] for row in tables["CD"]],
    }


def _lateral_beta_terms(aero: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Yanal β türevlerini (CYb, Clb, Cnb) çıkarır (radyan başına).

    Öncelik ``stability`` skalerleri; yoksa/sıfırsa ``grid["lateral"]``:
    vektör uzunluğu ``len(alpha_deg)`` ise α'ya bağlı tablo (değerler radyan
    başına türev kabul edilir — ``_deg`` soneki yok), ``len(beta_deg)`` ise β
    üzerinde değerler kabul edilip iki uç arası eğim derece→radyan çevrilir.
    Hiçbiri yoksa 0 (rapor notuna düşer).
    """
    stability = aero.get("stability") if isinstance(aero.get("stability"), dict) else {}
    grid = aero.get("grid") if isinstance(aero.get("grid"), dict) else {}
    lateral = grid.get("lateral") if isinstance(grid.get("lateral"), dict) else {}
    alpha_raw = grid.get("alpha_deg")
    beta_raw = grid.get("beta_deg")
    terms: dict[str, dict[str, Any]] = {}
    for scalar_key, grid_key in (("CYb", "CY_beta"), ("Clb", "Cl_beta"), ("Cnb", "Cn_beta")):
        scalar = _num(stability, scalar_key)
        if scalar is not None and abs(scalar) > 1e-12:
            terms[scalar_key] = {
                "kind": "const",
                "value": scalar,
                "source": f"stability.{scalar_key}",
            }
            continue
        vector = lateral.get(grid_key)
        if isinstance(vector, (list, tuple)) and len(vector) >= 2:
            try:
                values = [float(v) for v in vector]
            except (TypeError, ValueError):
                values = []
            if values and all(math.isfinite(v) for v in values):
                if isinstance(alpha_raw, (list, tuple)) and len(alpha_raw) == len(values):
                    try:
                        alpha_vals = [float(a) for a in alpha_raw]
                    except (TypeError, ValueError):
                        alpha_vals = []
                    if alpha_vals and all(math.isfinite(a) for a in alpha_vals):
                        order = sorted(range(len(alpha_vals)), key=lambda i: alpha_vals[i])
                        terms[scalar_key] = {
                            "kind": "alpha",
                            "alpha_deg": [alpha_vals[i] for i in order],
                            "values": [values[i] for i in order],
                            "source": f"grid.lateral.{grid_key}",
                        }
                        continue
                if isinstance(beta_raw, (list, tuple)) and len(beta_raw) == len(values):
                    try:
                        beta_vals = [float(b) for b in beta_raw]
                    except (TypeError, ValueError):
                        beta_vals = []
                    if beta_vals and all(math.isfinite(b) for b in beta_vals):
                        pairs = sorted(zip(beta_vals, values))
                        span = pairs[-1][0] - pairs[0][0]
                        if abs(span) > 1e-12:
                            slope_deg = (pairs[-1][1] - pairs[0][1]) / span
                            terms[scalar_key] = {
                                "kind": "const",
                                "value": slope_deg * _DEG_PER_RAD,
                                "source": f"grid.lateral.{grid_key} (beta egimi)",
                            }
                            continue
        terms[scalar_key] = {"kind": "const", "value": 0.0, "source": "yok (0)"}
    return terms


def _per_rad(value_deg: float, sign: float) -> float:
    """Derece başına türevi işaretle radyan başına çevirir."""
    return float(value_deg) * _DEG_PER_RAD * float(sign)


# ---------------------------------------------------------------------------
# Aero bloğu: JSBSim <function> XML parçaları
# ---------------------------------------------------------------------------


def _render_factor(spec: tuple[Any, ...], pad: str) -> list[str]:
    """Tek aero faktörünü (property/value/table/sum/product) XML satırlarına çevirir."""
    kind = spec[0]
    if kind == "prop":
        return [f"{pad}<property>{spec[1]}</property>"]
    if kind == "value":
        return [f"{pad}<value> {_fmt(spec[1], 5)} </value>"]
    if kind == "table1":
        _, var, points = spec
        lines = [
            f"{pad}<table>",
            f"{pad}  <independentVar>{var}</independentVar>",
            f"{pad}  <tableData>",
        ]
        for x_value, y_value in points:
            lines.append(f"{pad}    {_fmt(x_value, 5)}  {_fmt(y_value, 5)}")
        lines.extend([f"{pad}  </tableData>", f"{pad}</table>"])
        return lines
    if kind == "table2":
        _, row_var, col_var, cols, rows = spec
        lines = [
            f"{pad}<table>",
            f'{pad}  <independentVar lookup="row">{row_var}</independentVar>',
            f'{pad}  <independentVar lookup="column">{col_var}</independentVar>',
            f"{pad}  <tableData>",
        ]
        lines.append(f"{pad}    " + "  ".join(_fmt(col, 5) for col in cols))
        for row_value, values in rows:
            cells = "  ".join(_fmt(value, 5) for value in values)
            lines.append(f"{pad}    {_fmt(row_value, 5)}  {cells}")
        lines.extend([f"{pad}  </tableData>", f"{pad}</table>"])
        return lines
    if kind in ("sum", "product"):
        lines = [f"{pad}<{kind}>"]
        for child in spec[1]:
            lines.extend(_render_factor(child, pad + "  "))
        lines.append(f"{pad}</{kind}>")
        return lines
    raise ValueError(f"bilinmeyen aero faktörü: {spec!r}")


def _function_lines(
    name: str, description: str, factors: list[tuple[Any, ...]], indent: str = "      "
) -> list[str]:
    """``<product>`` gövdeli tek ``<function>`` bloğu üretir."""
    lines = [
        f'{indent}<function name="{name}">',
        f"{indent}  <description>{_xml_escape(description)}</description>",
        f"{indent}  <product>",
    ]
    for factor in factors:
        lines.extend(_render_factor(factor, indent + "    "))
    lines.extend([f"{indent}  </product>", f"{indent}</function>"])
    return lines


def _beta_factors(
    beta_term: dict[str, Any], lead: list[tuple[Any, ...]]
) -> list[tuple[Any, ...]]:
    """β'ya doğrusal katkı faktörleri: lead + β + (sabit türev ya da α tablosu)."""
    factors: list[tuple[Any, ...]] = [*lead, ("prop", "aero/beta-rad")]
    if beta_term["kind"] == "alpha":
        points = [
            (alpha_deg * _RAD_PER_DEG, value)
            for alpha_deg, value in zip(beta_term["alpha_deg"], beta_term["values"])
        ]
        factors.append(("table1", "aero/alpha-rad", points))
    else:
        factors.append(("value", float(beta_term["value"])))
    return factors


def _build_aerodynamics(aero: dict[str, Any], sign_e: float) -> tuple[list[str], dict[str, Any]]:
    """``aero`` sözlüğünden ``<aerodynamics>`` XML satırları + özet üretir.

    İşaret normalizasyonu: ``e_xml = sign · δ_aero`` (elevator ``sign_e``
    çağırandan; aileron ``sign(dCl/dδ)``; rudder ``sign(dCn/dδ)``). Böylece
    XML'de ``+fcs/elevator-pos-rad`` burun-aşağı, ``+fcs/aileron-pos-rad``
    sağa yatış, ``+fcs/rudder-pos-rad`` burnu sağa üretir (modül docstring'i).
    """
    stability = aero.get("stability") if isinstance(aero.get("stability"), dict) else {}
    tables_raw = _extract_elevator_tables(aero)
    tables = _orient_elevator_tables(tables_raw, sign_e) if tables_raw is not None else None
    lateral = _lateral_beta_terms(aero)
    elev_c = _control_section(aero, "elevator")
    ail_c = _control_section(aero, "aileron")
    rud_c = _control_section(aero, "rudder")
    dcl_a = _num(ail_c, "dCl_ddelta_deg", 0.0) or 0.0
    dcn_a = _num(ail_c, "dCn_ddelta_deg", 0.0) or 0.0
    dcy_a = _num(ail_c, "dCY_ddelta_deg", 0.0) or 0.0
    dcn_r = _num(rud_c, "dCn_ddelta_deg", 0.0) or 0.0
    dcy_r = _num(rud_c, "dCY_ddelta_deg", 0.0) or 0.0
    dcl_r = _num(rud_c, "dCl_ddelta_deg", 0.0) or 0.0
    dcl_e = _num(elev_c, "dCL_ddelta_deg", 0.0) or 0.0
    dcm_e = _num(elev_c, "dCm_ddelta_deg", 0.0) or 0.0
    dcd_e = _num(elev_c, "dCD_ddelta_deg", 0.0) or 0.0
    sign_a = -1.0 if dcl_a < 0.0 else 1.0
    sign_r = -1.0 if dcn_r < 0.0 else 1.0
    coeffs: dict[str, float] = {
        "CLq": _num(stability, "CLq", 0.0) or 0.0,
        "Cmq": _num(stability, "Cmq", 0.0) or 0.0,
        "Clp": _num(stability, "Clp", 0.0) or 0.0,
        "Clr": _num(stability, "Clr", 0.0) or 0.0,
        "Cnr": _num(stability, "Cnr", 0.0) or 0.0,
        "Cnp": _num(stability, "Cnp", 0.0) or 0.0,
        "Cyp": _num(stability, "Cyp", 0.0) or 0.0,
        "Cyr": _num(stability, "Cyr", 0.0) or 0.0,
        "Clda": _per_rad(dcl_a, sign_a),
        "Cnda": _per_rad(dcn_a, sign_a),
        "CYda": _per_rad(dcy_a, sign_a),
        "Cndr": _per_rad(dcn_r, sign_r),
        "CYdr": _per_rad(dcy_r, sign_r),
        "Cldr": _per_rad(dcl_r, sign_r),
    }
    sb_section = _control_section(aero, "speedbrake")
    if not sb_section and isinstance(aero.get("speedbrake"), dict):
        sb_section = aero["speedbrake"]
    cdsb = _num(sb_section, "dCD_ddelta_deg")
    cdsb = _DEFAULT_CDSB_PER_RAD if cdsb is None else abs(cdsb * _DEG_PER_RAD)
    cmsb = _num(sb_section, "dCm_ddelta_deg")
    cmsb = _DEFAULT_CMSB_PER_RAD if cmsb is None else cmsb * _DEG_PER_RAD
    clsb = _num(sb_section, "dCL_ddelta_deg")
    clsb = _DEFAULT_CLSB_PER_RAD if clsb is None else clsb * _DEG_PER_RAD
    lin: dict[str, float] = {
        "CL0": _num(stability, "CL0", 0.0) or 0.0,
        "CLa": _num(stability, "CLa", 0.0) or 0.0,
        "CD0": _num(stability, "CD0", 0.0) or 0.0,
        "CDa": _num(stability, "CDa", 0.0) or 0.0,
        "Cm0": _num(stability, "Cm0", 0.0) or 0.0,
        "Cma": _num(stability, "Cma", 0.0) or 0.0,
        "CLde": _per_rad(dcl_e, sign_e),
        "CDde": _per_rad(dcd_e, sign_e),
        "Cmde": _per_rad(dcm_e, sign_e),
    }
    if tables is not None:
        alpha_rad = [a * _RAD_PER_DEG for a in tables["alpha_deg"]]
        elev_rad = [e * _RAD_PER_DEG for e in tables["elevator_deg"]]

        def _table_factor(rows_values: list[list[float]]) -> tuple[Any, ...]:
            rows = [(alpha_rad[i], rows_values[i]) for i in range(len(alpha_rad))]
            return (
                "table2",
                "aero/alpha-rad",
                "fcs/elevator-pos-rad",
                elev_rad,
                rows,
            )

        cl_factor = _table_factor(tables["CL"])
        cd_factor = _table_factor(tables["CD"])
        cm_factor = _table_factor(tables["Cm"])
    else:

        def _linear_sum(const: float, alpha: float, delta: float) -> tuple[Any, ...]:
            return (
                "sum",
                [
                    ("value", const),
                    ("product", [("value", alpha), ("prop", "aero/alpha-rad")]),
                    ("product", [("value", delta), ("prop", "fcs/elevator-pos-rad")]),
                ],
            )

        cl_factor = _linear_sum(lin["CL0"], lin["CLa"], lin["CLde"])
        cd_factor = _linear_sum(lin["CD0"], lin["CDa"], lin["CDde"])
        cm_factor = _linear_sum(lin["Cm0"], lin["Cma"], lin["Cmde"])
    qbar = ("prop", "aero/qbar-psf")
    sw = ("prop", "metrics/Sw-sqft")
    bw = ("prop", "metrics/bw-ft")
    cbar = ("prop", "metrics/cbarw-ft")
    bi2vel = ("prop", "aero/bi2vel")
    ci2vel = ("prop", "aero/ci2vel")
    p_aero = ("prop", "velocities/p-aero-rad_sec")
    q_aero = ("prop", "velocities/q-aero-rad_sec")
    r_aero = ("prop", "velocities/r-aero-rad_sec")
    da = ("prop", "fcs/aileron-pos-rad")
    dr = ("prop", "fcs/rudder-pos-rad")
    dsb = ("prop", "fcs/speedbrake-pos-rad")
    gear = ("prop", "gear/gear-pos-norm")

    axis_functions: dict[str, list[tuple[str, str, list[tuple[Any, ...]]]]] = {
        "LIFT": [
            ("aero/coefficient/CLtb", "Lift_table_alpha_elevator", [qbar, sw, cl_factor]),
            ("aero/coefficient/CLq", "Lift_due_to_pitch_rate",
             [qbar, sw, q_aero, ci2vel, ("value", coeffs["CLq"])]),
            ("aero/coefficient/CLDsb", "Lift_due_to_speedbrake",
             [qbar, sw, dsb, ("value", clsb)]),
        ],
        "DRAG": [
            ("aero/coefficient/CDtb", "Drag_table_alpha_elevator", [qbar, sw, cd_factor]),
            ("aero/coefficient/CDDsb", "Drag_due_to_speedbrake",
             [qbar, sw, dsb, ("value", cdsb)]),
            ("aero/coefficient/CDgear", "Drag_due_to_gear", [qbar, sw, gear, ("value", _CD_GEAR)]),
        ],
        "SIDE": [
            ("aero/coefficient/CYb", "Side_force_due_to_beta",
             _beta_factors(lateral["CYb"], [qbar, sw])),
            ("aero/coefficient/CYp", "Side_force_due_to_roll_rate",
             [qbar, sw, bi2vel, p_aero, ("value", coeffs["Cyp"])]),
            ("aero/coefficient/CYr", "Side_force_due_to_yaw_rate",
             [qbar, sw, bi2vel, r_aero, ("value", coeffs["Cyr"])]),
            ("aero/coefficient/CYDa", "Side_force_due_to_aileron",
             [qbar, sw, da, ("value", coeffs["CYda"])]),
            ("aero/coefficient/CYdr", "Side_force_due_to_rudder",
             [qbar, sw, dr, ("value", coeffs["CYdr"])]),
        ],
        "ROLL": [
            ("aero/coefficient/Clb", "Roll_moment_due_to_beta",
             _beta_factors(lateral["Clb"], [qbar, sw, bw])),
            ("aero/coefficient/Clp", "Roll_moment_due_to_roll_rate",
             [qbar, sw, bw, bi2vel, p_aero, ("value", coeffs["Clp"])]),
            ("aero/coefficient/Clr", "Roll_moment_due_to_yaw_rate",
             [qbar, sw, bw, bi2vel, r_aero, ("value", coeffs["Clr"])]),
            ("aero/coefficient/Clda", "Roll_moment_due_to_aileron",
             [qbar, sw, bw, da, ("value", coeffs["Clda"])]),
            ("aero/coefficient/Cldr", "Roll_moment_due_to_rudder",
             [qbar, sw, bw, dr, ("value", coeffs["Cldr"])]),
        ],
        "PITCH": [
            ("aero/coefficient/Cmtb", "Pitch_moment_table_alpha_elevator",
             [qbar, sw, cbar, cm_factor]),
            ("aero/coefficient/Cmq", "Pitch_moment_due_to_pitch_rate",
             [qbar, sw, cbar, ci2vel, q_aero, ("value", coeffs["Cmq"])]),
            ("aero/coefficient/CmDsb", "Pitch_moment_due_to_speedbrake",
             [qbar, sw, cbar, dsb, ("value", cmsb)]),
        ],
        "YAW": [
            ("aero/coefficient/Cnb", "Yaw_moment_due_to_beta",
             _beta_factors(lateral["Cnb"], [qbar, sw, bw])),
            ("aero/coefficient/Cnp", "Yaw_moment_due_to_roll_rate",
             [qbar, sw, bw, bi2vel, p_aero, ("value", coeffs["Cnp"])]),
            ("aero/coefficient/Cnr", "Yaw_moment_due_to_yaw_rate",
             [qbar, sw, bw, bi2vel, r_aero, ("value", coeffs["Cnr"])]),
            ("aero/coefficient/Cnda", "Yaw_moment_due_to_aileron",
             [qbar, sw, bw, da, ("value", coeffs["Cnda"])]),
            ("aero/coefficient/Cndr", "Yaw_moment_due_to_rudder",
             [qbar, sw, bw, dr, ("value", coeffs["Cndr"])]),
        ],
    }
    lines: list[str] = ["  <aerodynamics>"]
    for axis_name in _AXIS_ORDER:
        lines.append(f'    <axis name="{axis_name}">')
        for function_name, description, factors in axis_functions[axis_name]:
            lines.extend(_function_lines(function_name, description, factors, indent="      "))
        lines.append("    </axis>")
    lines.append("  </aerodynamics>")

    tables_info: dict[str, Any] = {
        "mode": "grid_2d" if tables is not None else "linear_fallback",
        "shape": None,
        "alpha_deg": None,
        "elevator_deg": None,
        "sample": None,
    }
    if tables is not None:
        alphas = tables["alpha_deg"]
        elevs = tables["elevator_deg"]
        row_index = min(range(len(alphas)), key=lambda i: abs(alphas[i]))
        col_index = min(range(len(elevs)), key=lambda j: abs(elevs[j]))
        tables_info.update(
            {
                "shape": [len(alphas), len(elevs)],
                "alpha_deg": [alphas[0], alphas[-1]],
                "elevator_deg": [elevs[0], elevs[-1]],
                "sample": {
                    "row": row_index,
                    "col": col_index,
                    "alpha_deg": alphas[row_index],
                    "elevator_deg": elevs[col_index],
                    "CL": tables["CL"][row_index][col_index],
                    "CD": tables["CD"][row_index][col_index],
                    "Cm": tables["Cm"][row_index][col_index],
                },
            }
        )
    summary: dict[str, Any] = {
        "control_signs": {
            "elevator": sign_e,
            "aileron": sign_a,
            "rudder": sign_r,
            "convention": "xml_delta = sign * aero_delta (elevator + = burun-asagi, "
            "aileron + = saga yatis, rudder + = burnu saga)",
            "elevator_flipped": sign_e < 0.0,
            "aileron_flipped": sign_a < 0.0,
            "rudder_flipped": sign_r < 0.0,
        },
        "derivatives": {
            "elevator": {
                "source": {
                    "dCL_ddelta_deg": dcl_e,
                    "dCm_ddelta_deg": dcm_e,
                    "dCD_ddelta_deg": dcd_e,
                    "delta_max_deg": _num(elev_c, "delta_max_deg"),
                },
                "xml_per_rad": {
                    "dCL_ddelta_rad": lin["CLde"],
                    "dCm_ddelta_rad": lin["Cmde"],
                    "dCD_ddelta_rad": lin["CDde"],
                },
            },
            "aileron": {
                "source": {
                    "dCl_ddelta_deg": dcl_a,
                    "dCn_ddelta_deg": dcn_a,
                    "dCY_ddelta_deg": dcy_a,
                    "delta_max_deg": _num(ail_c, "delta_max_deg"),
                },
                "xml_per_rad": {
                    "dCl_ddelta_rad": coeffs["Clda"],
                    "dCn_ddelta_rad": coeffs["Cnda"],
                    "dCY_ddelta_rad": coeffs["CYda"],
                },
            },
            "rudder": {
                "source": {
                    "dCn_ddelta_deg": dcn_r,
                    "dCY_ddelta_deg": dcy_r,
                    "dCl_ddelta_deg": dcl_r,
                    "delta_max_deg": _num(rud_c, "delta_max_deg"),
                },
                "xml_per_rad": {
                    "dCn_ddelta_rad": coeffs["Cndr"],
                    "dCY_ddelta_rad": coeffs["CYdr"],
                    "dCl_ddelta_rad": coeffs["Cldr"],
                },
            },
            "damping": {
                key: coeffs[key] for key in ("Clp", "Cmq", "Cnr", "Cyp", "Cnp", "Cyr", "CLq")
            },
            "lateral_beta": lateral,
            "speedbrake": {"CDsb_per_rad": cdsb, "Cmsb_per_rad": cmsb, "CLsb_per_rad": clsb},
            "gear": {"CDgear": _CD_GEAR},
            "linear_fallback": lin,
        },
        "tables": tables_info,
    }
    return lines, summary


# ---------------------------------------------------------------------------
# Geometri / kütle / itki planlama yardımcıları
# ---------------------------------------------------------------------------


def _resolve_reference(definition: dict[str, Any], aero: dict[str, Any]) -> dict[str, float]:
    """Referans geometriyi aero sözlüğünden (yoksa tanım geometrisinden) çıkarır."""
    geom = definition.get("geometry") if isinstance(definition.get("geometry"), dict) else {}
    ref = aero.get("reference") if isinstance(aero.get("reference"), dict) else {}
    area = _positive(_num(ref, "area_m2", _num(geom, "wing_area_m2")), "aero.reference.area_m2")
    span = _positive(_num(ref, "span_m", _num(geom, "wingspan_m")), "aero.reference.span_m")
    mac = _num(ref, "mac_m")
    if mac is None or mac <= 0.0:
        mac = area / span
    mac = _positive(mac, "aero.reference.mac_m")
    root = _num(ref, "root_chord_m")
    tip = _num(ref, "tip_chord_m")
    if root is None or root <= 0.0:
        root = 1.5 * mac
    if tip is None or tip <= 0.0:
        tip = max(0.05 * root, 2.0 * mac - root)
    return {
        "area_m2": area,
        "span_m": span,
        "mac_m": mac,
        "aspect_ratio": span * span / area,
        "root_chord_m": float(root),
        "tip_chord_m": float(tip),
        "cg_x_m": _num(ref, "cg_x_m"),
        "aero_origin_x_m": _num(ref, "aero_origin_x_m", 0.0) or 0.0,
    }


def _fuselage_length_m(
    definition: dict[str, Any], layout: str, span_m: float, mac_m: float
) -> float:
    """Gövde boyu (m): ``fuselage.length_m`` varsa o, yoksa düzen katsayısı."""
    fus = definition.get("fuselage") if isinstance(definition.get("fuselage"), dict) else {}
    length = _num(fus, "length_m")
    if length is not None and length > 0.0:
        return float(length)
    if layout in _TAILLESS_LAYOUTS:
        return 0.55 * span_m
    if layout == "canard":
        return 1.25 * span_m
    return 1.45 * span_m


def _resolve_mass(
    definition: dict[str, Any], mass: dict[str, Any], payload_kg: Any, ref: dict[str, float]
) -> dict[str, Any]:
    """Kütle, atalet ve CG bilgisini çözer (``mass_balance`` bloğu öncelikli).

    ``emptywt`` = ``empty_kg − payload_kg`` (lbs); payload ayrı pointmass
    olarak yazılır (JSBSim nokta-kütleleri ``emptywt``'ye ekler). Atalet
    önceliği: ``definition.mass_balance.{ixx,iyy,izz,ixz}_slug_ft2`` →
    ``mass.inertia_slug_ft2`` → ``mass.inertia`` (kg·m² → slug·ft²).
    """
    mb_block = (
        definition.get("mass_balance")
        if isinstance(definition.get("mass_balance"), dict)
        else {}
    )
    geom = definition.get("geometry") if isinstance(definition.get("geometry"), dict) else {}
    known_mass = definition.get("mass") if isinstance(definition.get("mass"), dict) else {}
    if (
        isinstance(payload_kg, bool)
        or not isinstance(payload_kg, (int, float))
        or not math.isfinite(float(payload_kg))
        or float(payload_kg) < 0.0
    ):
        raise ValueError(f"payload_kg negatif olamaz ve sonlu olmalı: {payload_kg!r}")
    payload = float(payload_kg)
    empty_kg = _positive(
        _num(mass, "empty_kg", _num(known_mass, "empty_kg")), "mass.empty_kg"
    )
    mtow_kg = _positive(_num(mass, "mtow_kg", _num(known_mass, "mtow_kg")), "mass.mtow_kg")
    base_empty_kg = empty_kg - payload
    if base_empty_kg <= 0.0:
        raise ValueError(
            f"payload_kg ({payload}) mass.empty_kg ({empty_kg}) değerinden küçük olmalı"
        )
    cg_fraction = _num(mb_block, "cg_fraction")
    if cg_fraction is None:
        cg_fraction = _num(mass, "cg_fraction")
    if cg_fraction is None:
        cg_fraction = _num(geom, "cg_fraction")
    inertia: dict[str, float] | None = None
    inertia_source = ""
    block_values = {
        key: _num(mb_block, key)
        for key in ("ixx_slug_ft2", "iyy_slug_ft2", "izz_slug_ft2")
    }
    if all(value is not None for value in block_values.values()):
        ixx = float(block_values["ixx_slug_ft2"] or 0.0)
        iyy = float(block_values["iyy_slug_ft2"] or 0.0)
        izz = float(block_values["izz_slug_ft2"] or 0.0)
        ixz = _num(mb_block, "ixz_slug_ft2", 0.0) or 0.0
        inertia = {"ixx": ixx, "iyy": iyy, "izz": izz, "ixz": ixz}
        inertia_source = "definition.mass_balance"
    if inertia is None:
        slug = mass.get("inertia_slug_ft2")
        if isinstance(slug, dict) and all(
            _num(slug, key) is not None for key in ("ixx", "iyy", "izz")
        ):
            inertia = {
                "ixx": float(_num(slug, "ixx") or 0.0),
                "iyy": float(_num(slug, "iyy") or 0.0),
                "izz": float(_num(slug, "izz") or 0.0),
                "ixz": float(_num(slug, "ixz", 0.0) or 0.0),
            }
            inertia_source = "mass.inertia_slug_ft2"
    if inertia is None:
        kg = mass.get("inertia")
        if isinstance(kg, dict) and all(_num(kg, key) is not None for key in ("ixx", "iyy", "izz")):
            inertia = {
                key: float(_num(kg, key) or 0.0) * _SLUGFT2_PER_KGM2
                for key in ("ixx", "iyy", "izz")
            }
            inertia["ixz"] = float(_num(kg, "ixz", 0.0) or 0.0) * _SLUGFT2_PER_KGM2
            inertia_source = "mass.inertia (kg*m2 -> slug*ft2)"
    if inertia is None:
        raise ValueError(
            "atalet bilgisi bulunamadı: definition.mass_balance (ixx/iyy/izz_slug_ft2), "
            "mass['inertia_slug_ft2'] ya da mass['inertia'] (kg*m2) gerekli"
        )
    for key in ("ixx", "iyy", "izz"):
        if inertia[key] <= 0.0 or not math.isfinite(inertia[key]):
            raise ValueError(f"atalet {key} pozitif ve sonlu olmalı: {inertia[key]!r}")
    if not math.isfinite(inertia["ixz"]):
        raise ValueError(f"atalet ixz sonlu olmalı: {inertia['ixz']!r}")
    determinant = inertia["ixx"] * inertia["izz"] - inertia["ixz"] ** 2
    if determinant <= 0.0:
        raise ValueError(
            "atalet tensörü pozitif tanımlı değil (Ixx*Izz - Ixz^2 <= 0): " f"{determinant!r}"
        )
    cg_root: float | None = None
    ref_cg = ref.get("cg_x_m")
    if ref_cg is not None:
        candidate = float(ref_cg) - float(ref.get("aero_origin_x_m") or 0.0)
        if 0.0 < candidate < 4.0 * max(ref["span_m"], ref["mac_m"]):
            cg_root = candidate
    if cg_root is None:
        fraction = cg_fraction if cg_fraction is not None else 0.30
        cg_root = (0.25 + float(fraction)) * ref["mac_m"]
    return {
        "empty_kg": empty_kg,
        "base_empty_kg": base_empty_kg,
        "emptywt_lbs": base_empty_kg * _LB_PER_KG,
        "mtow_kg": mtow_kg,
        "payload_kg": payload,
        "payload_lbs": payload * _LB_PER_KG,
        "cg_fraction": cg_fraction,
        "cg_x_root_le_m": cg_root,
        "inertia_slug_ft2": inertia,
        "inertia_source": inertia_source,
    }


def _tail_geometry(
    definition: dict[str, Any],
    layout: str,
    ref: dict[str, float],
    fus_length_m: float,
    tail_volume_ratio: float,
) -> dict[str, Any]:
    """Kuyruk/canard alan ve kollarını çıkarır (``tails`` bloğu ya da türetim).

    Klasik kuyruk hacmi: ``V_H → S_h·l_h/(S·c)``; sözleşme
    ``tail_volume_ratio`` (Gen 0 = 0.72) ölçekli ``V_H = 0.43·tvr``,
    ``V_V = 0.135·tvr``, canard ``V_C = 0.12·tvr``. Açık alanlar
    (``hstab_area_m2``, ``vstab_area_m2``, ``canard_area_m2``) varsa onlar
    kullanılır. Tailless düzenlerde (``flying_wing``/``bwb``/``lifting_body``/
    ``tails.kind=tailless``/``tvr=0``) alanlar sıfırdır.
    """
    tails = definition.get("tails") if isinstance(definition.get("tails"), dict) else {}
    tail_kind = str(tails.get("kind") or "").strip().lower()
    area, span, mac = ref["area_m2"], ref["span_m"], ref["mac_m"]
    tvr = float(tail_volume_ratio)
    explicit_h = _num(tails, "hstab_area_m2", 0.0) or 0.0
    explicit_v = _num(tails, "vstab_area_m2", 0.0) or 0.0
    explicit_c = _num(tails, "canard_area_m2", 0.0) or 0.0
    arm_user = _num(tails, "arm_m")
    if arm_user is not None and arm_user <= 0.0:
        arm_user = None
    tailless = layout in _TAILLESS_LAYOUTS or tail_kind == "tailless"
    has_h = (not tailless) and layout != "canard" and (explicit_h > 0.0 or tvr > 0.0)
    has_v = (not tailless) and layout != "canard" and (explicit_v > 0.0 or tvr > 0.0)
    has_canard = layout == "canard" and (not tailless) and (explicit_c > 0.0 or tvr > 0.0)
    arm_h = arm_user if arm_user is not None else 0.33 * fus_length_m
    arm_v = arm_user if arm_user is not None else 0.32 * fus_length_m
    arm_c = arm_user if arm_user is not None else 0.24 * fus_length_m
    h_area = explicit_h if explicit_h > 0.0 else (0.43 * tvr) * area * mac / arm_h
    v_area = explicit_v if explicit_v > 0.0 else (0.135 * tvr) * area * span / arm_v
    c_area = explicit_c if explicit_c > 0.0 else (0.12 * tvr) * area * mac / arm_c
    return {
        "has_h": has_h,
        "has_v": has_v,
        "has_canard": has_canard,
        "h_area_m2": h_area if has_h else 0.0,
        "v_area_m2": v_area if has_v else 0.0,
        "canard_area_m2": c_area if has_canard else 0.0,
        "h_arm_m": arm_h if has_h else 0.0,
        "v_arm_m": arm_v if has_v else 0.0,
        "canard_arm_m": arm_c if has_canard else 0.0,
    }


def _plan_geometry(
    definition: dict[str, Any],
    layout: str,
    ref: dict[str, float],
    mass_info: dict[str, Any],
    tail: dict[str, Any],
    fus_length_m: float,
) -> dict[str, Any]:
    """Yerleşim planını (konumlar, iniş takımı, yay/sönüm) hesaplar (metre/inç)."""
    span = ref["span_m"]
    mac = ref["mac_m"]
    if layout in _TAILLESS_LAYOUTS:
        nose_len = 0.20 * fus_length_m
    elif layout == "canard":
        nose_len = 0.30 * fus_length_m
    else:
        nose_len = 0.40 * fus_length_m
    x_cg_from_nose = nose_len + mass_info["cg_x_root_le_m"]
    x_cg_from_nose = min(max(x_cg_from_nose, 0.12 * fus_length_m), 0.65 * fus_length_m)
    x_cg_in = x_cg_from_nose * _IN_PER_M
    geom = definition.get("geometry") if isinstance(definition.get("geometry"), dict) else {}
    gear_m = _positive(_num(geom, "gear_height_m"), "geometry.gear_height_m")
    gear_in = gear_m * _IN_PER_M
    half_track_m = max(0.45, 0.11 * span)
    wheelbase_m = min(max(0.28 * fus_length_m, 1.6), 0.55 * fus_length_m)
    # Stok F-16 oranı: ana teker CG'nin ~%24 wheelbase gerisinde → burun yükü %24.
    main_behind_m = 0.24 * wheelbase_m
    nose_ahead_m = 0.76 * wheelbase_m
    nose_load_fraction = main_behind_m / wheelbase_m
    tail_len_m = (
        tail["h_arm_m"] + 0.8 * mac if tail["has_h"] else 0.42 * fus_length_m
    )
    tail_len_m = min(max(tail_len_m, 0.25 * fus_length_m), 0.62 * fus_length_m)
    sweep_deg = _num(geom, "sweep_deg", 0.0) or 0.0
    tip_aft_m = (
        0.5 * span * math.tan(sweep_deg * _RAD_PER_DEG)
        + 0.25 * ref["tip_chord_m"]
        - mass_info["cg_x_root_le_m"]
    )
    tip_aft_m = max(tip_aft_m, -0.2 * span)
    # İniş takımı yay/sönüm: statik çökme ``sag_ft`` öyle seçilir ki reset
    # irtifası 5.5 ft'te (stok reset00 emsali) CG yerde dengede dursun:
    # gear_height > 5.5 ft ise sag = H − 5.5 ft (tam denge), değilse 0.25·H.
    weight_ref_lbs = max(mass_info["mtow_kg"], mass_info["empty_kg"]) * _LB_PER_KG
    gear_ft = gear_m * _FT_PER_M
    if gear_ft > _RESET_ALTITUDE_FT:
        sag_ft = gear_ft - _RESET_ALTITUDE_FT
    else:
        sag_ft = 0.25 * gear_ft
    sag_ft = min(max(sag_ft, 0.05), 0.45 * gear_ft)
    spring_nose = nose_load_fraction * weight_ref_lbs / sag_ft
    spring_main = 0.5 * (1.0 - nose_load_fraction) * weight_ref_lbs / sag_ft
    return {
        "fuselage_length_m": fus_length_m,
        "nose_to_root_le_m": nose_len,
        "x_cg_from_nose_m": x_cg_from_nose,
        "x_cg_in": x_cg_in,
        "gear_height_m": gear_m,
        "gear_height_in": gear_in,
        "half_track_m": half_track_m,
        "wheelbase_m": wheelbase_m,
        "nose_ahead_m": nose_ahead_m,
        "main_behind_m": main_behind_m,
        "nose_load_fraction": nose_load_fraction,
        "static_sag_ft": sag_ft,
        "tail_len_m": tail_len_m,
        "tip_aft_m": tip_aft_m,
        "spring_nose_lbs_ft": spring_nose,
        "spring_main_lbs_ft": spring_main,
        "damping_nose": 0.22 * spring_nose,
        "damping_main": 0.22 * spring_main,
        "sweep_deg": sweep_deg,
    }


def _propulsion_plan(
    definition: dict[str, Any],
    mass_info: dict[str, Any],
    layout: str,
    ref: dict[str, float],
    placed: dict[str, Any],
) -> dict[str, Any]:
    """Motor sayısı, thruster konumları, vektör açıları ve 4 yakıt tankı."""
    engine = definition.get("engine") if isinstance(definition.get("engine"), dict) else {}
    count = engine.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"engine.count en az 1 tam sayı olmalı: {count!r}")
    max_thrust_n = _positive(_num(engine, "max_thrust_n"), "engine.max_thrust_n")
    fus_length_m = placed["fuselage_length_m"]
    span_m = ref["span_m"]
    x_cg_in = placed["x_cg_in"]
    aft_m = 0.34 * fus_length_m
    x_thruster_in = x_cg_in + aft_m * _IN_PER_M
    spacing_m = 0.12 * span_m
    prop_block = (
        definition.get("propulsion")
        if isinstance(definition.get("propulsion"), dict)
        else {}
    )
    units = prop_block.get("units") if isinstance(prop_block.get("units"), list) else []
    thrusters: list[dict[str, Any]] = []
    for index in range(count):
        unit = None
        if len(units) == count:
            unit = units[index]
        elif len(units) == 1:
            unit = units[0]
        pitch_deg, yaw_deg = 0.0, 0.0
        vector = unit.get("vector_deg") if isinstance(unit, dict) else None
        if isinstance(vector, (list, tuple)) and len(vector) == 2:
            try:
                pitch_candidate, yaw_candidate = float(vector[0]), float(vector[1])
                if math.isfinite(pitch_candidate) and math.isfinite(yaw_candidate):
                    pitch_deg, yaw_deg = pitch_candidate, yaw_candidate
            except (TypeError, ValueError):
                pass
        y_m = spacing_m * (index - (count - 1) / 2.0)
        location_in = {"x": x_thruster_in, "y": y_m * _IN_PER_M, "z": 0.0}
        thrusters.append(
            {
                "index": index,
                "location_in": location_in,
                "location_m": {k: v * _M_PER_IN for k, v in location_in.items()},
                "vector_deg": [pitch_deg, yaw_deg],
            }
        )
    tank_scale = (count * max_thrust_n / _ANCHOR_TOTAL_THRUST_N) * (
        mass_info["mtow_kg"] / _ANCHOR_MTOW_KG
    )
    tank_scale = min(2.5, max(1.0, tank_scale))
    capacities = [round(cap * tank_scale, 1) for cap in _BASE_TANK_CAPACITIES_LBS]
    gear_m = placed["gear_height_m"]
    offsets = (
        (0.03, 0.06, 0.08),
        (0.03, -0.06, 0.08),
        (-0.03, 0.06, 0.10),
        (-0.03, -0.06, 0.10),
    )
    tanks: list[dict[str, Any]] = []
    for index, (x_frac, y_frac, z_frac) in enumerate(offsets):
        location_in = {
            "x": x_cg_in + x_frac * fus_length_m * _IN_PER_M,
            "y": y_frac * span_m * _IN_PER_M,
            "z": -z_frac * gear_m * _IN_PER_M,  # tanklar CG'nin hafif altında (z yukarı)
        }
        tanks.append(
            {
                "index": index,
                "capacity_lbs": capacities[index],
                "contents_lbs": 0.0,
                "location_in": location_in,
                "location_m": {k: v * _M_PER_IN for k, v in location_in.items()},
            }
        )
    return {
        "count": count,
        "engine_file": _ENGINE_FILE,
        "thruster_file": _THRUSTER_FILE,
        "thrust_per_engine_n": max_thrust_n,
        "total_thrust_n": count * max_thrust_n,
        "layout": layout,
        "tank_scale": tank_scale,
        "tanks": tanks,
        "thrusters": thrusters,
    }


def _apply_engine_patch(
    parsed: AircraftDefinition,
    out_dir_path: Path,
    propulsion: dict[str, Any],
) -> dict[str, Any]:
    """Kopyalanan motor dosyasına itki kapısı yamasını uygular (legacy ile aynı kural).

    Uygulanabilirlik kararı ``xml_export.engine_patch_blocker`` ile tek
    kaynaktan gelir (yalnız turbofan; toplam itki ölçeği
    ``total_thrust_scale(count, max_thrust_n) = count × max_thrust_n / 129000``
    ``ENGINE_THRUST_SCALE_BAND`` içinde (W12.1: 0.30–1.60; tek motor 76000 N
    = 0.589 ve 2×76000 N = 1.178 bant içi, 1×20000 N = 0.155 bant dışı);
    ``spool_tau_s``/``sfc_scale`` bantları). Uygulanabilirse legacy yolun aynı mekanizması
    ``xml_export._write_engine_patch`` çağrılır: ``out_dir/engine/<motor>.xml``
    motor-başı ölçekle yeniden yazılır — ``milthrust``/``maxthrust`` ×
    ``per_engine_thrust_scale = thrust_scale / count = max_thrust_n / 129000``,
    ``tsfc``/``atsfc`` × ``sfc_scale``, ``bypassratio`` ``spool_tau_s``'ten
    ölçülmüş FGSpoolUp yasasıyla (kimlikte kaynak baytları aynen kalır).
    Formül, biçim ve imza hesabı ``xml_export``'ten gelir (kopya yok).

    Bant dışıysa sessiz kırpma yapılmaz: kopyalanan stok motor dosyasına
    dokunulmaz; dönen blok ``applied=False``, açık ``skip_reason`` ve diskteki
    stok ``values`` ile rapora yazılır (``verify_generated_variant`` stok
    bayt-eşitliğini ve gerçek bir engelin varlığını denetler).

    Returns:
        Rapordaki ``engine_patch`` bloğu: legacy blok alanları (``engine_name``,
        ``engine_file``, imzalar, ``identity``, ``thrust_scale``,
        ``per_engine_thrust_scale``, ``count``, ``max_thrust_n``,
        ``per_engine_thrust_n``, ``total_thrust_n``, ``thrust_scale_band``,
        ``spool_tau_s``, ``bypass_ratio``, ``sfc_scale``, ``values``,
        ``changes``, ``notes``) + ``applied``, ``skip_reason``, ``engine_type``.
    """
    engine_rel = f"engine/{propulsion['engine_file']}.xml"
    stock_name, stock_path = xml_export.locate_stock_engine_xml()
    raw = stock_path.read_bytes()
    stock_sha = hashlib.sha256(raw).hexdigest()
    stock_values = xml_export._engine_tag_values(
        raw.decode("utf-8"), xml_export._ENGINE_PATCH_TAGS
    )
    if propulsion["engine_file"] != stock_name:
        blocker: str | None = (
            f"motor dosyası {propulsion['engine_file']!r} stok turbine "
            f"şablonu {stock_name!r} değil"
        )
    else:
        blocker = xml_export.engine_patch_blocker(parsed, count=parsed.engine.count)
    if blocker is None:
        result, block = xml_export._write_engine_patch(
            parsed, out_dir_path, count=parsed.engine.count
        )
        if result.engine_file != engine_rel:
            raise ValueError(
                f"engine_patch motor dosyası yolu uyuşmuyor: "
                f"{result.engine_file!r} != {engine_rel!r}"
            )
        block = dict(block)
        block["applied"] = True
        block["skip_reason"] = None
        block["engine_type"] = parsed.engine.type
        return block
    count = int(parsed.engine.count)
    max_thrust_n = float(parsed.engine.max_thrust_n)
    scale = xml_export.total_thrust_scale(count, max_thrust_n)
    return {
        "engine_name": stock_name,
        "engine_file": engine_rel,
        "source_sha256": stock_sha,
        "output_sha256": stock_sha,
        "identity": True,
        "applied": False,
        "skip_reason": blocker,
        "engine_type": parsed.engine.type,
        "thrust_scale": scale,
        "per_engine_thrust_scale": scale / count,
        "count": count,
        "max_thrust_n": max_thrust_n,
        "per_engine_thrust_n": max_thrust_n,
        "total_thrust_n": count * max_thrust_n,
        "thrust_scale_band": list(xml_export.ENGINE_THRUST_SCALE_BAND),
        "spool_tau_s": None,
        "bypass_ratio": stock_values["bypassratio"],
        "sfc_scale": 1.0,
        "requested": {
            "spool_tau_s": parsed.engine.spool_tau_s,
            "sfc_scale": parsed.engine.sfc_scale,
        },
        "values": dict(stock_values),
        "changes": {},
        "notes": [
            "engine_patch atlandı: stok motor dosyası aynen kopyalandı (sessiz kırpma yok)",
            f"skip_reason: {blocker}",
            "itki kolları tanım değerine zorlanmadı; motor dosyası stok değerlerde",
        ],
    }


# ---------------------------------------------------------------------------
# XML bölümleri
# ---------------------------------------------------------------------------


def _loc_lines(name: str | None, x: float, y: float, z: float, indent: str = "    ") -> list[str]:
    """``<location [name=...] unit="IN">`` bloğu üretir."""
    attrs = f' name="{name}"' if name else ""
    return [
        f'{indent}<location{attrs} unit="IN">',
        f"{indent}  <x> {_fmt(x, 4)} </x>",
        f"{indent}  <y> {_fmt(y, 4)} </y>",
        f"{indent}  <z> {_fmt(z, 4)} </z>",
        f"{indent}</location>",
    ]


def _fileheader_lines(ctx: dict[str, Any]) -> list[str]:
    """``<fileheader>`` (sabit tarih/sürüm — determinizm)."""
    aircraft_id = _xml_escape(str(ctx["aircraft_id"]))
    layout = _xml_escape(str(ctx["layout"]))
    mixer_name = _xml_escape(str(ctx["mixer"]["mixer"]))
    return [
        "  <fileheader>",
        "    <author> evo_plane W11-XML (generated) </author>",
        "    <filecreationdate> 2026-12-23 </filecreationdate>",
        "    <version> 1.0 </version>",
        f"    <description> {aircraft_id} | layout: {layout} | mixer: {mixer_name} </description>",
        (
            "    <note> Stok sablondan bagimsiz uretilmis JSBSim fdm_config "
            "(airframe/aircraft_xml.py); deterministik cikti. </note>"
        ),
        "  </fileheader>",
    ]


def _metrics_lines(ctx: dict[str, Any]) -> list[str]:
    """``<metrics>``: kanat/kuyruk referans boyutları + AERORP/EYEPOINT/VRP."""
    ref = ctx["reference"]
    tail = ctx["tail"]
    placed = ctx["placed"]
    x_cg_in = placed["x_cg_in"]
    mac_in = ref["mac_m"] * _IN_PER_M
    x_eye = max(0.15 * x_cg_in, x_cg_in - 0.9 * mac_in)
    z_eye = 0.30 * mac_in  # yapısal z yukarı pozitif: kokpit CG'nin üstünde
    lines = [
        "  <metrics>",
        f'    <wingarea unit="FT2"> {_fmt(ref["area_m2"] * _SQFT_PER_M2, 4)} </wingarea>',
        f'    <wingspan unit="FT"> {_fmt(ref["span_m"] * _FT_PER_M, 4)} </wingspan>',
        f'    <chord unit="FT"> {_fmt(ref["mac_m"] * _FT_PER_M, 4)} </chord>',
        f'    <htailarea unit="FT2"> {_fmt(tail["h_area_m2"] * _SQFT_PER_M2, 4)} </htailarea>',
        f'    <htailarm unit="FT"> {_fmt(tail["h_arm_m"] * _FT_PER_M, 4)} </htailarm>',
        f'    <vtailarea unit="FT2"> {_fmt(tail["v_area_m2"] * _SQFT_PER_M2, 4)} </vtailarea>',
        f'    <vtailarm unit="FT"> {_fmt(tail["v_arm_m"] * _FT_PER_M, 4)} </vtailarm>',
    ]
    lines += _loc_lines("AERORP", x_cg_in, 0.0, 0.0)
    lines += _loc_lines("EYEPOINT", x_eye, 0.0, z_eye)
    lines += _loc_lines("VRP", x_cg_in, 0.0, 0.0)
    lines.append("  </metrics>")
    return lines


def _mass_balance_lines(ctx: dict[str, Any]) -> list[str]:
    """``<mass_balance>``: atalet, ``emptywt`` (boş gövde payı), CG, cg_trim, payload.

    W12.2: her zaman sıfır-kütleli ``cg_trim`` pointmass'i **ilk** sırada yazılır
    (JSBSim indeksi 0) — senaryo ``cg_offset_m`` kayması A1 ``flight.py``'de
    ``inertia/pointmass-weight-lbs[0]`` + ``inertia/pointmass-location-X-inches[0]``
    ile fiziksel uygulanır. Payload pointmass'i (varsa) ondan sonra gelir.
    Ağırlık 0 olduğundan kütle muhasebesi (emptywt + Σ pointmass) değişmez.
    """
    mass_info = ctx["mass"]
    placed = ctx["placed"]
    inertia = mass_info["inertia_slug_ft2"]
    x_cg_in = placed["x_cg_in"]
    lines = [
        '  <mass_balance negated_crossproduct_inertia="true">',
        f'    <ixx unit="SLUG*FT2"> {_fmt(inertia["ixx"], 4)} </ixx>',
        f'    <iyy unit="SLUG*FT2"> {_fmt(inertia["iyy"], 4)} </iyy>',
        f'    <izz unit="SLUG*FT2"> {_fmt(inertia["izz"], 4)} </izz>',
        '    <ixy unit="SLUG*FT2"> 0.0000 </ixy>',
        f'    <ixz unit="SLUG*FT2"> {_fmt(inertia["ixz"], 4)} </ixz>',
        '    <iyz unit="SLUG*FT2"> 0.0000 </iyz>',
        f'    <emptywt unit="LBS"> {_fmt(mass_info["emptywt_lbs"], 3)} </emptywt>',
    ]
    lines += _loc_lines("CG", x_cg_in, 0.0, 0.0)
    # W12.2: sıfır-kütleli trim pointmass'i — ilk pointmass (JSBSim indeksi 0).
    lines += [
        '    <pointmass name="cg_trim">',
        '      <weight unit="LBS"> 0.000 </weight>',
    ]
    lines += _loc_lines("cg_trim_loc", 0.0, 0.0, 0.0, indent="      ")
    lines.append("    </pointmass>")
    if mass_info["payload_kg"] > 0.0:
        payload_x_in = x_cg_in - float(ctx["payload_station_m"]) * _IN_PER_M
        lines += [
            '    <pointmass name="payload-bay">',
            f'      <weight unit="LBS"> {_fmt(mass_info["payload_lbs"], 3)} </weight>',
        ]
        lines += _loc_lines("payload_bay_loc", payload_x_in, 0.0, 0.0, indent="      ")
        lines.append("    </pointmass>")
    lines.append("  </mass_balance>")
    return lines


def _contact_plan(ref: dict[str, float], placed: dict[str, Any]) -> list[dict[str, Any]]:
    """İniş takımı (3 BOGEY) + yapı (3 STRUCTURE) kontaklarını planlar (inç)."""
    x_cg = placed["x_cg_in"]
    gear_in = placed["gear_height_in"]
    contact_z = -gear_in  # yapısal z yukarı pozitif: tekerler CG'nin altında (negatif)
    span_in = ref["span_m"] * _IN_PER_M
    half_track_in = placed["half_track_m"] * _IN_PER_M
    nose_x = x_cg - placed["nose_ahead_m"] * _IN_PER_M
    main_x = x_cg + placed["main_behind_m"] * _IN_PER_M
    base = {
        "type": "BOGEY",
        "static_friction": 0.8,
        "dynamic_friction": 0.5,
        "rolling_friction": 0.02,
        "retractable": True,
    }
    contacts: list[dict[str, Any]] = [
        {
            **base,
            "name": "NOSE_LG",
            "x_in": nose_x,
            "y_in": 0.0,
            "z_in": contact_z,
            "spring_coeff": placed["spring_nose_lbs_ft"],
            "damping_coeff": placed["damping_nose"],
            "max_steer_deg": _STEER_MAX_DEG,
            "brake_group": "NOSE",
        },
        {
            **base,
            "name": "LEFT_MLG",
            "x_in": main_x,
            "y_in": -half_track_in,
            "z_in": contact_z,
            "spring_coeff": placed["spring_main_lbs_ft"],
            "damping_coeff": placed["damping_main"],
            "max_steer_deg": 0.0,
            "brake_group": "LEFT",
        },
        {
            **base,
            "name": "RIGHT_MLG",
            "x_in": main_x,
            "y_in": half_track_in,
            "z_in": contact_z,
            "spring_coeff": placed["spring_main_lbs_ft"],
            "damping_coeff": placed["damping_main"],
            "max_steer_deg": 0.0,
            "brake_group": "RIGHT",
        },
    ]
    structure_spring = max(1000.0, 0.3 * placed["spring_main_lbs_ft"])
    structure_damping = 0.2 * structure_spring
    structure = {
        "type": "STRUCTURE",
        "static_friction": 0.2,
        "dynamic_friction": 0.2,
        "rolling_friction": 0.2,
        "spring_coeff": structure_spring,
        "damping_coeff": structure_damping,
        "retractable": False,
    }
    tail_x = x_cg + placed["tail_len_m"] * _IN_PER_M
    wingtip_x = x_cg + placed["tip_aft_m"] * _IN_PER_M
    wingtip_z = 0.10 * gear_in  # CG'nin hafif üstünde (yapısal z yukarı)
    contacts.extend(
        [
            {
                **structure,
                "name": "TAIL_SKID",
                "x_in": tail_x,
                "y_in": 0.0,
                "z_in": -0.55 * gear_in,
            },
            {
                **structure,
                "name": "LEFT_WINGTIP",
                "x_in": wingtip_x,
                "y_in": -0.5 * span_in,
                "z_in": wingtip_z,
            },
            {
                **structure,
                "name": "RIGHT_WINGTIP",
                "x_in": wingtip_x,
                "y_in": 0.5 * span_in,
                "z_in": wingtip_z,
            },
        ]
    )
    return contacts


def _ground_reactions_lines(contacts: list[dict[str, Any]]) -> list[str]:
    """``<ground_reactions>`` bloğu (planlanan kontak listesinden)."""
    lines = ["  <ground_reactions>"]
    for contact in contacts:
        lines.append(f'    <contact type="{contact["type"]}" name="{contact["name"]}">')
        lines += _loc_lines(
            None, contact["x_in"], contact["y_in"], contact["z_in"], indent="      "
        )
        lines.append(
            f'      <static_friction> {_fmt(contact["static_friction"], 2)} </static_friction>'
        )
        lines.append(
            f'      <dynamic_friction> {_fmt(contact["dynamic_friction"], 2)} </dynamic_friction>'
        )
        lines.append(
            f'      <rolling_friction> {_fmt(contact["rolling_friction"], 3)} </rolling_friction>'
        )
        lines.append(
            f'      <spring_coeff unit="LBS/FT"> {_fmt(contact["spring_coeff"], 1)} </spring_coeff>'
        )
        lines.append(
            f'      <damping_coeff unit="LBS/FT/SEC"> {_fmt(contact["damping_coeff"], 1)} '
            "</damping_coeff>"
        )
        if contact.get("max_steer_deg") is not None:
            lines.append(
                f'      <max_steer unit="DEG"> {_fmt(contact["max_steer_deg"], 2)} </max_steer>'
            )
        if contact.get("brake_group"):
            lines.append(f'      <brake_group> {contact["brake_group"]} </brake_group>')
        if contact.get("retractable"):
            lines.append("      <retractable>1</retractable>")
        lines.append("    </contact>")
    lines.append("  </ground_reactions>")
    return lines


def _propulsion_lines(propulsion: dict[str, Any]) -> list[str]:
    """``<propulsion>``: motor+thruster klonları, 4 FUEL tankı."""
    lines = ["  <propulsion>"]
    for thruster in propulsion["thrusters"]:
        loc = thruster["location_in"]
        vector = thruster["vector_deg"]
        lines += [
            f'    <engine file="{propulsion["engine_file"]}">',
            "      <feed>0</feed>",
            "      <feed>1</feed>",
            "      <feed>2</feed>",
            "      <feed>3</feed>",
            f'      <thruster file="{propulsion["thruster_file"]}">',
        ]
        lines += _loc_lines(None, loc["x"], loc["y"], loc["z"], indent="        ")
        lines += [
            '        <orient unit="DEG">',
            f"          <roll> {_fmt(0.0, 2)} </roll>",
            f"          <pitch> {_fmt(vector[0], 2)} </pitch>",
            f"          <yaw> {_fmt(vector[1], 2)} </yaw>",
            "        </orient>",
            "      </thruster>",
            "    </engine>",
        ]
    for tank in propulsion["tanks"]:
        loc = tank["location_in"]
        lines.append(
            f'    <tank type="FUEL"> <!-- Tank number {tank["index"]}; '
            f'kapasite {_fmt(tank["capacity_lbs"], 1)} lbs -->'
        )
        lines += _loc_lines(None, loc["x"], loc["y"], loc["z"], indent="      ")
        lines += [
            f'      <capacity unit="LBS"> {_fmt(tank["capacity_lbs"], 1)} </capacity>',
            f'      <contents unit="LBS"> {_fmt(tank["contents_lbs"], 1)} </contents>',
            "    </tank>",
        ]
    lines.append("  </propulsion>")
    return lines


def _fcs_plan(mixer: dict[str, Any], aero: dict[str, Any]) -> dict[str, Any]:
    """FCS kanal sınırlarını (rad) mixer ``max_deg``'den çıkarır.

    Boş kanal (ör. varsayılan ``v_tail`` setinde aileron) için sınır
    ``aero["control"][kanal]["delta_max_deg"]`` değerinden, o da yoksa
    ``_DEFAULT_CHANNEL_MAX_DEG``'den alınır (kaynak ``source`` alanında).
    """
    channels: dict[str, dict[str, Any]] = {}
    for channel in fcs_mixer.CHANNEL_NAMES:
        channel_def = mixer["channels"].get(channel) or {}
        max_deg = float(channel_def.get("max_deg") or 0.0)
        source = "mixer"
        if max_deg <= 0.0:
            candidate = _num(_control_section(aero, channel), "delta_max_deg")
            if candidate is not None and candidate > 0.0:
                max_deg = float(candidate)
                source = f"aero.control.{channel}.delta_max_deg"
            else:
                max_deg = _DEFAULT_CHANNEL_MAX_DEG
                source = "default"
        channels[channel] = {
            "max_deg": max_deg,
            "max_rad": max_deg * _RAD_PER_DEG,
            "source": source,
        }
    return {
        "channels": channels,
        "speedbrake": {
            "max_deg": _SPEEDBRAKE_MAX_DEG,
            "max_rad": _SPEEDBRAKE_MAX_DEG * _RAD_PER_DEG,
        },
        "steer": {"max_deg": _STEER_MAX_DEG, "max_rad": _STEER_MAX_DEG * _RAD_PER_DEG},
        # Stok f16 `fcs/throttle1` pure_gain kazancı (2 = 1 / THR_MIL): flight.py
        # gaz komutunu THR_MIL=0.5'te askerî güce (pos-norm 1.0), 1.0'da tam
        # art-yakıcıya (pos-norm 2.0) eşler. Üretilen FCS aynı sözleşmeyi
        # kullanır: skaler `fcs/throttle-cmd-norm` ×2, her motorun kendi
        # `fcs/throttle-pos-norm[i]` çıkışına yazılır (çok motorlu uçakta da
        # skaler komut tüm motorları eşit sürer; flight.py'nin ek `[i]`
        # yazımları FCS çıkışıyla ezilir — zararsız).
        "throttle_gain": 2.0,
        "brake_property": "fcs/brake-cmd",
    }


def _flight_control_lines(ctx: dict[str, Any]) -> list[str]:
    """``<flight_control>``: sade doğrudan kanallar (FBW yok).

    Kanallar: Pitch (``fcs/elevator-cmd-norm`` → ``fcs/elevator-pos-rad``),
    Roll (aileron), Yaw (rudder), Throttle (skaler ``fcs/throttle-cmd-norm``
    ×2 gain — stok f16 ``fcs/throttle1`` sözleşmesi: 0.5 = askerî güç, 1.0 =
    tam art-yakıcı — tek motorda ``fcs/throttle-pos-norm``, çok motorda her
    motor için ``fcs/throttle-pos-norm[i]``),
    Speedbrake (``fcs/speedbrake-pos-rad``), Landing Gear (kinematic
    ``gear/gear-pos-norm``, ``fcs/steer-pos-rad`` + ``fcs/steer-pos-deg``),
    Brakes (``fcs/brake-cmd`` → ``fcs/{left,right,center}-brake-cmd-norm``).
    """
    fcs = ctx["fcs"]
    channels = fcs["channels"]

    def scale(
        name: str,
        input_prop: str,
        output_prop: str,
        lo_in: float,
        hi_in: float,
        lo_out: float,
        hi_out: float,
    ) -> list[str]:
        return [
            f'      <aerosurface_scale name="{name}">',
            f"        <input>{input_prop}</input>",
            "        <domain>",
            f"          <min>{_fmt(lo_in, 4)}</min>",
            f"          <max>{_fmt(hi_in, 4)}</max>",
            "        </domain>",
            "        <range>",
            f"          <min>{_fmt(lo_out, 5)}</min>",
            f"          <max>{_fmt(hi_out, 5)}</max>",
            "        </range>",
            f"        <output>{output_prop}</output>",
            "      </aerosurface_scale>",
        ]

    elev_rad = channels["elevator"]["max_rad"]
    ail_rad = channels["aileron"]["max_rad"]
    rud_rad = channels["rudder"]["max_rad"]
    sb_rad = fcs["speedbrake"]["max_rad"]
    steer_rad = fcs["steer"]["max_rad"]
    engine_count = max(1, int(ctx["propulsion"]["count"]))
    throttle_outputs = (
        ["fcs/throttle-pos-norm"]
        if engine_count == 1
        else [f"fcs/throttle-pos-norm[{index}]" for index in range(engine_count)]
    )
    throttle_lines: list[str] = []
    for index, output_prop in enumerate(throttle_outputs):
        suffix = "" if engine_count == 1 else f"-{index}"
        throttle_lines += [
            f'      <pure_gain name="fcs/throttle-control{suffix}">',
            "        <input>fcs/throttle-cmd-norm</input>",
            f'        <gain>{_fmt(fcs["throttle_gain"], 2)}</gain>',
            f"        <output>{output_prop}</output>",
            "      </pure_gain>",
        ]
    lines = [
        f'  <flight_control name="{ctx["model"]}_fcs">',
        "    <property>fcs/brake-cmd</property>",
        '    <channel name="Pitch">',
        *scale(
            "fcs/elevator-control",
            "fcs/elevator-cmd-norm",
            "fcs/elevator-pos-rad",
            -1.0,
            1.0,
            -elev_rad,
            elev_rad,
        ),
        "    </channel>",
        '    <channel name="Roll">',
        *scale(
            "fcs/aileron-control",
            "fcs/aileron-cmd-norm",
            "fcs/aileron-pos-rad",
            -1.0,
            1.0,
            -ail_rad,
            ail_rad,
        ),
        "    </channel>",
        '    <channel name="Yaw">',
        *scale(
            "fcs/rudder-control",
            "fcs/rudder-cmd-norm",
            "fcs/rudder-pos-rad",
            -1.0,
            1.0,
            -rud_rad,
            rud_rad,
        ),
        "    </channel>",
        '    <channel name="Throttle">',
        *throttle_lines,
        "    </channel>",
        '    <channel name="Speedbrake">',
        *scale(
            "fcs/speedbrake-control",
            "fcs/speedbrake-cmd-norm",
            "fcs/speedbrake-pos-rad",
            0.0,
            1.0,
            0.0,
            sb_rad,
        ),
        "    </channel>",
        '    <channel name="Landing Gear">',
        '      <kinematic name="fcs/gear-control">',
        "        <input>gear/gear-cmd-norm</input>",
        "        <traverse>",
        "          <setting>",
        "            <position>0</position>",
        "            <time>0</time>",
        "          </setting>",
        "          <setting>",
        "            <position>1</position>",
        "            <time>5</time>",
        "          </setting>",
        "        </traverse>",
        "        <output>gear/gear-pos-norm</output>",
        "      </kinematic>",
        *scale(
            "fcs/steer-control",
            "fcs/steer-cmd-norm",
            "fcs/steer-pos-rad",
            -1.0,
            1.0,
            -steer_rad,
            steer_rad,
        ),
        '      <pure_gain name="fcs/steer-deg">',
        "        <input>fcs/steer-pos-rad</input>",
        "        <gain>57.29578</gain>",
        "        <output>fcs/steer-pos-deg</output>",
        "      </pure_gain>",
        "    </channel>",
        '    <channel name="Brakes">',
        *scale(
            "fcs/brake-left",
            "fcs/brake-cmd",
            "fcs/left-brake-cmd-norm",
            0.0,
            1.0,
            0.0,
            1.0,
        ),
        *scale(
            "fcs/brake-right",
            "fcs/brake-cmd",
            "fcs/right-brake-cmd-norm",
            0.0,
            1.0,
            0.0,
            1.0,
        ),
        *scale(
            "fcs/brake-center",
            "fcs/brake-cmd",
            "fcs/center-brake-cmd-norm",
            0.0,
            1.0,
            0.0,
            1.0,
        ),
        "    </channel>",
        "  </flight_control>",
    ]
    return lines


def _reset_text(reset_ic: str, payload_kg: float) -> str:
    """``reset_<ad>.xml`` içeriği (stok ``reset00`` emsali + payload property)."""
    lines = [
        '<?xml version="1.0"?>',
        f'<initialize name="{reset_ic}">',
        "  <!--",
        "    W11-XML üretilmiş model IC dosyası (stok reset00 emsali): pistte,",
        "    durgun hava; lat 47, lon 122, psi 180, alt 5.5 ft.",
        "  -->",
        '  <ubody unit="FT/SEC">    0.0  </ubody>',
        '  <vbody unit="FT/SEC">    0.0  </vbody>',
        '  <wbody unit="FT/SEC">    0.0  </wbody>',
        '  <latitude unit="DEG">   47.0  </latitude>',
        '  <longitude unit="DEG"> 122.0  </longitude>',
        '  <phi unit="DEG">         0.0  </phi>',
        '  <theta unit="DEG">       0.0  </theta>',
        '  <psi unit="DEG">       180.0  </psi>',
        f'  <altitude unit="FT">     {_fmt(_RESET_ALTITUDE_FT, 1)}  </altitude>',
    ]
    if payload_kg > 0.0:
        lines += [
            "  <!-- A2 payload eki (A3 senaryo tohumu; A4 değeri okuyup XML'i yeniden üretir) -->",
            f'  <property value="{_fmt(payload_kg, 3)}"> {_PAYLOAD_PROPERTY} </property>',
        ]
    lines.append("</initialize>")
    return "\n".join(lines) + "\n"


def _sha256_text(text: str) -> str:
    """Metnin UTF-8 baytlarının sha256 özeti (onaltılık)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Ana üretici
# ---------------------------------------------------------------------------


def export_jsbsim_aircraft(
    definition: AircraftDefinition | dict[str, Any],
    out_dir: str | Path,
    *,
    reset_name: str = "gen_variant",
    aero: dict[str, Any] | None = None,
    mass: dict[str, Any] | None = None,
    payload_kg: float = 0.0,
    payload_station_m: float = 0.0,
) -> dict[str, Any]:
    """Stok şablondan bağımsız tam JSBSim uçak modeli üretir (plan §2.4).

    Args:
        definition: ``AircraftDefinition`` ya da sözleşme sözlüğü (v2 kök
            blokları ``topology``, ``control_surfaces``, ``mass_balance`` …).
        out_dir: Model dizini; ``<model>.xml``, ``reset_<reset_name>.xml`` ve
            kopyalanan ``engine/<motor>.xml`` buraya yazılır (oluşturulur).
        reset_name: Reset dosyası adı (``reset_<ad>.xml``; küçük harf kuralı).
        aero: ``estimate_aircraft_aero`` sözleşmesi (plan §2.1); ``None`` ise
            ``airframe.aero_model.estimate_aircraft_aero(definition,
            with_grid=True)`` çağrılır (tembel import).
        mass: ``estimate_mass_budget`` sözleşmesi (plan §2.2); ``None`` ise
            ``airframe.mass_budget.estimate_mass_budget(definition,
            payload_kg=payload_kg)`` çağrılır (tembel import).
        payload_kg: Payload kütlesi (kg ≥ 0). ``mass.empty_kg`` payload'ı
            içerir; XML'de ``emptywt = empty_kg − payload_kg`` (lbs) yazılır
            ve payload ayrı ``pointmass`` olur (JSBSim nokta-kütleleri
            ``emptywt``'ye ekler → ``inertia/weight-lbs`` = empty_kg).
        payload_station_m: Payload istasyonu (CG'den ileri pozitif, m); yalnız
            ``payload_kg > 0`` iken kullanılır.

    Returns:
        Rapor sözlüğü (``prepare_aircraft_variant`` alanlarıyla uyumlu):
        ``kind: "generated"``, ``aircraft_id``, ``model``, ``out_dir``,
        ``files``, ``paths: {"aircraft", "reset"}``, ``reset_ic``,
        ``source: {"path": "<generated>", "sha256"}``, ``sha256`` (üretilen/
        kopyalanan tüm dosyaların out_dir-göreli özetleri), ``mass_balance``,
        ``aero_model`` (özet: stability, mixer, timing_s, aero_sha256, işaretler,
        tablo örnekleri), ``mixer``, ``geometry``, ``propulsion``,
        ``engine_patch`` (motor dosyası itki kapısı: ``applied``,
        ``skip_reason``, ``engine_type``, ``engine_file``, ``identity``,
        ``thrust_scale``, ``per_engine_thrust_scale``, ``count``,
        ``max_thrust_n``, ``total_thrust_n``, ``values``, ``changes`` …;
        legacy ``export_f16_variant`` bloğuyla aynı alanlar), ``payload``,
        ``fcs``, ``notes``, ``verification`` (``verify_generated_variant``).

        Motor kuralı (legacy ``export_f16_variant(engine_patch=True)`` ile
        aynı): toplam itki ölçeği ``total_thrust_scale(engine.count,
        engine.max_thrust_n)`` ``ENGINE_THRUST_SCALE_BAND`` (W12.1:
        0.30–1.60) içindeyse
        ``out_dir/engine/<motor>.xml`` motor-başı ölçekle yamalanır
        (``milthrust``/``maxthrust`` × ``max_thrust_n / 129000``,
        ``tsfc``/``atsfc`` × ``engine.sfc_scale``, ``bypassratio``
        ``engine.spool_tau_s``'ten). Bant dışıysa (ya da turbofan değilse)
        sessiz kırpma yoktur: yama atlanır, stok motor kopyası kalır ve neden
        ``engine_patch.skip_reason`` + ``notes`` alanlarına yazılır.

    Raises:
        ValueError: Tanım/aero/mass tutarsız ya da eksikse (Türkçe mesaj).
        TypeError: ``definition`` sözlük ya da ``AircraftDefinition`` değilse.
        RuntimeError: ``aero``/``mass`` verilmeden ilgili modül yoksa (tembel
            import hatası Türkçe mesajla sarılır).
    """
    defn = _normalize_definition(definition)
    reset_name_clean = _sanitize_reset_name(reset_name)
    reset_ic = f"reset_{reset_name_clean}"
    model = xml_export.jsbsim_model_name({"aircraft_id": defn["aircraft_id"]})
    topology = defn.get("topology") if isinstance(defn.get("topology"), dict) else {}
    layout = str(topology.get("layout") or "conventional").strip().lower() or "conventional"
    if (
        isinstance(payload_kg, bool)
        or not isinstance(payload_kg, (int, float))
        or not math.isfinite(float(payload_kg))
        or float(payload_kg) < 0.0
    ):
        raise ValueError(f"payload_kg negatif olamaz ve sonlu olmalı: {payload_kg!r}")
    if (
        isinstance(payload_station_m, bool)
        or not isinstance(payload_station_m, (int, float))
        or not math.isfinite(float(payload_station_m))
    ):
        raise ValueError(f"payload_station_m sonlu bir sayı olmalı: {payload_station_m!r}")
    payload_station = float(payload_station_m)

    # --- aero (tembel import) ------------------------------------------------
    aero_source = "caller"
    if aero is None:
        try:
            from .aero_model import estimate_aircraft_aero
        except ImportError as exc:
            raise RuntimeError(
                "aero_model modülü bulunamadı: `aero` parametresi verilmeden XML üretmek "
                "için airframe/aero_model.py (estimate_aircraft_aero) gerekli"
            ) from exc
        aero = estimate_aircraft_aero(defn, with_grid=True)
        aero_source = "estimate_aircraft_aero"
    if not isinstance(aero, dict):
        raise TypeError(f"aero sözlük olmalı; gelen: {type(aero).__name__}")
    if aero.get("ok") is False:
        raise ValueError(
            f"aero sözlüğü ok=False: {_json_safe(aero.get('warnings'))!r}"
        )

    # --- mass (tembel import) ------------------------------------------------
    mass_source = "caller"
    if mass is None:
        try:
            from .mass_budget import estimate_mass_budget
        except ImportError as exc:
            raise RuntimeError(
                "mass_budget modülü bulunamadı: `mass` parametresi verilmeden XML üretmek "
                "için airframe/mass_budget.py (estimate_mass_budget) gerekli"
            ) from exc
        mass = estimate_mass_budget(defn, payload_kg=float(payload_kg))
        mass_source = "estimate_mass_budget"
    if not isinstance(mass, dict):
        raise TypeError(f"mass sözlük olmalı; gelen: {type(mass).__name__}")

    ref = _resolve_reference(defn, aero)
    fus_length_m = _fuselage_length_m(defn, layout, ref["span_m"], ref["mac_m"])
    mass_info = _resolve_mass(defn, mass, payload_kg, ref)
    geometry_block = defn.get("geometry") if isinstance(defn.get("geometry"), dict) else {}
    tail_volume = _num(geometry_block, "tail_volume_ratio", 0.0) or 0.0
    tail = _tail_geometry(defn, layout, ref, fus_length_m, tail_volume)
    placed = _plan_geometry(defn, layout, ref, mass_info, tail, fus_length_m)
    propulsion = _propulsion_plan(defn, mass_info, layout, ref, placed)
    mixer = fcs_mixer.layout_mixer(defn)
    fcs_info = _fcs_plan(mixer, aero)
    tables_raw = _extract_elevator_tables(aero)
    sign_e = _elevator_sign(aero, tables_raw)
    aero_lines, aero_build = _build_aerodynamics(aero, sign_e)
    contacts = _contact_plan(ref, placed)

    ctx: dict[str, Any] = {
        "aircraft_id": defn["aircraft_id"],
        "model": model,
        "layout": layout,
        "mixer": mixer,
        "reference": ref,
        "tail": tail,
        "mass": mass_info,
        "placed": placed,
        "propulsion": propulsion,
        "fcs": fcs_info,
        "payload_station_m": payload_station,
    }
    name_attr = _xml_escape(
        f"{defn['aircraft_id']} ({layout})", {'"': "&quot;"}
    )
    comment_id = _xml_escape(str(defn["aircraft_id"])).replace("--", "- -")
    lines: list[str] = [
        '<?xml version="1.0"?>',
        _JSBSIM_XSL_PI,
        (
            f"<!-- evo_plane W11-XML generated model | aircraft_id: {comment_id} | "
            f"model: {model} -->"
        ),
        f'<fdm_config name="{name_attr}" version="2.0" release="PRODUCTION"',
        ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        ' xsi:noNamespaceSchemaLocation="http://jsbsim.sourceforge.net/JSBSim.xsd">',
    ]
    lines += _fileheader_lines(ctx)
    lines += _metrics_lines(ctx)
    lines += _mass_balance_lines(ctx)
    lines += _ground_reactions_lines(contacts)
    lines += _propulsion_lines(propulsion)
    lines += _flight_control_lines(ctx)
    lines += aero_lines
    lines.append("</fdm_config>")
    aircraft_text = "\n".join(lines) + "\n"
    reset_text = _reset_text(reset_ic, mass_info["payload_kg"])

    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    aircraft_rel = f"{model}.xml"
    reset_rel = f"{reset_ic}.xml"
    (out_dir_path / aircraft_rel).write_text(aircraft_text, encoding="utf-8", newline="\n")
    (out_dir_path / reset_rel).write_text(reset_text, encoding="utf-8", newline="\n")

    # --- bağımlılıklar (motor/thruster) out_dir'e kopyalanır ------------------
    root_element = ET.fromstring(aircraft_text)
    engine_names, system_names = xml_export._referenced_dependencies(root_element)
    pkg_root = xml_export._jsbsim_package_root()
    engine_copies = xml_export._copy_dependencies(
        engine_names, (pkg_root / "engine",), out_dir_path / "engine"
    )
    system_copies: list[str] = []
    if system_names:  # üretilen modelde <system> yok; boş Systems/ dizini açılmaz
        system_copies = xml_export._copy_dependencies(
            system_names, (pkg_root / "systems",), out_dir_path / "Systems"
        )
    # --- motor itki kapısı (legacy ile aynı kural; stok kopya SONRASI) --------
    # Bant içiyse motor dosyası motor-başı ölçekle yamalanır; bant dışıysa stok
    # kopya dokunulmadan kalır ve nedeni engine_patch bloğuna yazılır.
    parsed_definition = AircraftDefinition.from_dict(defn)
    engine_patch_info = _apply_engine_patch(parsed_definition, out_dir_path, propulsion)
    sha256_map: dict[str, str] = {
        aircraft_rel: _sha256_text(aircraft_text),
        reset_rel: _sha256_text(reset_text),
    }
    for copied_rel in (*engine_copies, *system_copies):
        sha256_map[copied_rel] = hashlib.sha256(
            (out_dir_path / copied_rel).read_bytes()
        ).hexdigest()

    # --- rapor blokları ------------------------------------------------------
    inertia = dict(mass_info["inertia_slug_ft2"])
    mass_balance_info: dict[str, Any] = {
        "empty_kg": mass_info["empty_kg"],
        "base_empty_kg": mass_info["base_empty_kg"],
        "emptywt_lbs": mass_info["emptywt_lbs"],
        "payload_kg": mass_info["payload_kg"],
        "payload_lbs": mass_info["payload_lbs"],
        "pointmass_lbs": mass_info["payload_lbs"],
        "expected_weight_lbs": mass_info["empty_kg"] * _LB_PER_KG,
        "mtow_kg": mass_info["mtow_kg"],
        "cg_fraction": mass_info["cg_fraction"],
        "cg_in": {"x": placed["x_cg_in"], "y": 0.0, "z": 0.0},
        "inertia_slug_ft2": inertia,
        "inertia_source": mass_info["inertia_source"],
        "estimate_source": mass_source,
        "jsbsim_semantics": (
            "emptywt = (empty_kg - payload_kg) lbs; JSBSim pointmass'leri emptywt'ye ekler; "
            "inertia/weight-lbs = emptywt + pointmass + yakit"
        ),
    }
    payload_info: dict[str, Any] | None = None
    if mass_info["payload_kg"] > 0.0:
        payload_info = {
            "kg": mass_info["payload_kg"],
            "lbs": mass_info["payload_lbs"],
            "station_m": payload_station,
            "property": _PAYLOAD_PROPERTY,
            "value_text": _fmt(mass_info["payload_kg"], 3),
            "location_in": {
                "x": placed["x_cg_in"] - payload_station * _IN_PER_M,
                "y": 0.0,
                "z": 0.0,
            },
            "note": (
                "IC <property> JSBSim 1.3.3'te çalışma anında uygulanmaz (veri taşıyıcısı); "
                "kütle etkisi XML pointmass'ındadır"
            ),
        }
    stability = aero.get("stability") if isinstance(aero.get("stability"), dict) else {}
    stability_summary = {
        str(key): _json_safe(value)
        for key, value in stability.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    try:
        aero_canonical = json.dumps(
            _json_safe(aero), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        aero_sha: str | None = hashlib.sha256(aero_canonical.encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        aero_sha = None
    aero_summary: dict[str, Any] = {
        "source": aero_source,
        "layout": str(aero.get("layout") or layout),
        "reference": {
            key: ref[key]
            for key in (
                "area_m2",
                "span_m",
                "mac_m",
                "aspect_ratio",
                "root_chord_m",
                "tip_chord_m",
                "cg_x_m",
                "aero_origin_x_m",
            )
        },
        "stability": stability_summary,
        "control_signs": aero_build["control_signs"],
        "derivatives": _json_safe(aero_build["derivatives"]),
        "tables": _json_safe(aero_build["tables"]),
        "mixer": mixer["mixer"],
        "warnings": _json_safe(aero.get("warnings") or [])[:20],
        "timing_s": _json_safe(aero.get("timing_s")),
        "aero_sha256": aero_sha,
        "notes": [
            "aero momentleri CG referanslı kabul edildi; XML'de AERORP = CG",
            "isaret normalizasyonu: xml_delta = sign * aero_delta (clamp/sum motoru)",
            "eksik sonumleme turevleri 0; eksik hiz-brake turevleri varsayilan sabit",
        ],
    }
    geometry_info: dict[str, Any] = {
        "layout": layout,
        "reference": {
            key: ref[key]
            for key in ("area_m2", "span_m", "mac_m", "aspect_ratio", "root_chord_m", "tip_chord_m")
        },
        "metrics_xml": {
            "wingarea_ft2": ref["area_m2"] * _SQFT_PER_M2,
            "wingspan_ft": ref["span_m"] * _FT_PER_M,
            "chord_ft": ref["mac_m"] * _FT_PER_M,
            "htailarea_ft2": tail["h_area_m2"] * _SQFT_PER_M2,
            "htailarm_ft": tail["h_arm_m"] * _FT_PER_M,
            "vtailarea_ft2": tail["v_area_m2"] * _SQFT_PER_M2,
            "vtailarm_ft": tail["v_arm_m"] * _FT_PER_M,
        },
        "tail": tail,
        "tail_volume_ratio": tail_volume,
        "fuselage_length_m": fus_length_m,
        "nose_to_root_le_m": placed["nose_to_root_le_m"],
        "x_cg_from_nose_m": placed["x_cg_from_nose_m"],
        "x_cg_in": placed["x_cg_in"],
        "gear": {
            "height_m": placed["gear_height_m"],
            "height_in": placed["gear_height_in"],
            "wheelbase_m": placed["wheelbase_m"],
            "nose_ahead_m": placed["nose_ahead_m"],
            "main_behind_m": placed["main_behind_m"],
            "half_track_m": placed["half_track_m"],
            "nose_load_fraction": placed["nose_load_fraction"],
            "static_sag_ft": placed["static_sag_ft"],
            "reset_altitude_ft": _RESET_ALTITUDE_FT,
            "spring_nose_lbs_ft": placed["spring_nose_lbs_ft"],
            "spring_main_lbs_ft": placed["spring_main_lbs_ft"],
            "damping_nose": placed["damping_nose"],
            "damping_main": placed["damping_main"],
        },
        "contacts": [
            {
                "name": contact["name"],
                "type": contact["type"],
                "x_in": contact["x_in"],
                "y_in": contact["y_in"],
                "z_in": contact["z_in"],
                "spring_coeff": contact["spring_coeff"],
                "damping_coeff": contact["damping_coeff"],
                "brake_group": contact.get("brake_group"),
                "max_steer_deg": contact.get("max_steer_deg"),
            }
            for contact in contacts
        ],
    }
    propulsion_info: dict[str, Any] = {
        "count": propulsion["count"],
        "engine_file": propulsion["engine_file"],
        "thruster_file": propulsion["thruster_file"],
        "thrust_per_engine_n": propulsion["thrust_per_engine_n"],
        "total_thrust_n": propulsion["total_thrust_n"],
        "tank_scale": propulsion["tank_scale"],
        "tanks": {
            "count": len(propulsion["tanks"]),
            "type": "FUEL",
            "capacities_lbs": [tank["capacity_lbs"] for tank in propulsion["tanks"]],
            "contents_lbs": [tank["contents_lbs"] for tank in propulsion["tanks"]],
            "locations_in": [tank["location_in"] for tank in propulsion["tanks"]],
        },
        "thrusters": propulsion["thrusters"],
        "notes": [
            (
                "motor dosyasi F100-PW-229 out_dir/engine altina kopyalanip motor-basi "
                f"itki olcegi {engine_patch_info['per_engine_thrust_scale']:.6f} ile "
                f"yamalandi (count={engine_patch_info['count']}, toplam "
                f"{engine_patch_info['total_thrust_n']:g} N); ayrinti 'engine_patch' blogunda"
                if engine_patch_info["applied"]
                else (
                    "motor dosyasi stok F100-PW-229 aynen kopyalandi; engine_patch "
                    f"atlandi: {engine_patch_info['skip_reason']}"
                )
            ),
            "tank[0..3] flight.py sozlesmesiyle uyumlu (2 ic + 2 dis); kapasite >= stok taban",
        ],
    }
    notes: list[str] = [
        "stok f16 sablonu kullanilmadi: fdm_config tamamen bu tanimdan uretildi",
        "AERORP = CG; agirlik merkezi z=0 referans, inis takimi z=+gear_height",
        "deterministik cikti: sabit tarih/bicim/dugum sirasi; ayni girdi -> bayt-esit XML",
        (
            "motor dosyasi F100-PW-229 + thruster direct out_dir/engine altina kopyalanir; "
            "engine_patch uygulandi (per_engine_thrust_scale="
            f"{engine_patch_info['per_engine_thrust_scale']:.6f}, count="
            f"{engine_patch_info['count']}, toplam {engine_patch_info['total_thrust_n']:g} N)"
            if engine_patch_info["applied"]
            else (
                "motor dosyasi F100-PW-229 + thruster direct out_dir/engine altina kopyalanir; "
                f"engine_patch atlandi: {engine_patch_info['skip_reason']}"
            )
        ),
        (
            "fcs/brake-cmd -> left/right/center-brake-cmd-norm eslemesi; fcs/steer-pos-deg "
            "JSBSim direksiyon okuyucusu icin ayrica yazilir"
        ),
        f"tank olcegi {propulsion['tank_scale']:.4f}; kapasiteler {propulsion_info['tanks']['capacities_lbs']}",
    ]
    signs = aero_build["control_signs"]
    if signs["elevator_flipped"]:
        notes.append("aero elevator ekseni ters cevrildi (sign=-1): pozitif elevator-pos-rad = burun-asagi")
    if signs["aileron_flipped"]:
        notes.append("aero aileron ekseni ters cevrildi (sign=-1): pozitif aileron-pos-rad = saga yatis")
    if signs["rudder_flipped"]:
        notes.append("aero rudder ekseni ters cevrildi (sign=-1): pozitif rudder-pos-rad = burnu saga")
    if aero_build["tables"]["mode"] == "linear_fallback":
        notes.append("grid[elevator] tablolari yok/gecersiz: dogrusal turev fallback kullanildi")
    else:
        elev_range = aero_build["tables"].get("elevator_deg")
        elev_cmd_deg = float(fcs_info["channels"]["elevator"]["max_deg"])
        if elev_range is not None and elev_cmd_deg > max(abs(elev_range[0]), abs(elev_range[1])):
            notes.append(
                f"elevator kanal siniri ({elev_cmd_deg:g} deg) tablo kapsamini "
                f"(+-{max(abs(elev_range[0]), abs(elev_range[1])):g} deg) asiyor: "
                "JSBSim tabloyu kenarda kirpar"
            )
    if engine_patch_info["applied"]:
        notes.append(
            "engine-patch aktif: motor dosyasi motor-basi itki olcegi "
            f"{engine_patch_info['per_engine_thrust_scale']:.6f} ile yamalandi "
            f"(count={engine_patch_info['count']}, toplam "
            f"{engine_patch_info['total_thrust_n']:g} N); ayrinti 'engine_patch' blogunda"
        )
    else:
        notes.append(
            f"engine-patch atlandi: {engine_patch_info['skip_reason']}; "
            "motor dosyasi stok kopya olarak kaldi"
        )

    report: dict[str, Any] = {
        "kind": "generated",
        "aircraft_id": defn["aircraft_id"],
        "generation": int(defn.get("generation", 0)),
        "model": model,
        "layout": layout,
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
        "reset_ic": reset_ic,
        "source": {"path": GENERATED_SOURCE_LABEL, "sha256": _sha256_text(aircraft_text)},
        "sha256": sha256_map,
        "mass_balance": mass_balance_info,
        "aero_model": aero_summary,
        "mixer": mixer,
        "geometry": geometry_info,
        "propulsion": propulsion_info,
        "engine_patch": engine_patch_info,
        "payload": payload_info,
        "fcs": fcs_info,
        "notes": notes,
        "load_recipe": [
            "import jsbsim",
            "fdm = jsbsim.FGFDMExec(None)",
            "fdm.set_root_dir(str(Path(jsbsim.__file__).parent))",
            f"fdm.set_aircraft_path(r\"{out_dir_path.resolve()}\")",
            f'fdm.load_model("{model}", False)',
            f'fdm.load_ic("{reset_ic}", True)',
        ],
    }
    verify_generated_variant(report)
    return report


# ---------------------------------------------------------------------------
# Üretim sonrası self-check (verify_variant kind="generated" dalı)
# ---------------------------------------------------------------------------


def _parse_xml_file(path: Path) -> ET.Element:
    """Dosyayı okur, ``minidom`` + ElementTree ile ayrıştırır (well-formed kanıtı)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"XML dosyası okunamadı: {path} ({exc})") from exc
    try:
        minidom.parseString(text)
    except Exception as exc:
        raise ValueError(f"{path} well-formed değil: {exc}") from exc
    return ET.fromstring(text)


def _require(parent: ET.Element | None, tag: str, where: str) -> ET.Element:
    """Zorunlu alt düğüm; yoksa Türkçe ``ValueError``."""
    if parent is None:
        raise ValueError(f"{where}: üst düğüm yok")
    node = parent.find(tag)
    if node is None:
        raise ValueError(f"{where}: <{tag}> öğesi yok")
    return node


def _node_number(node: ET.Element | None, where: str) -> float:
    """Düğüm metnini sonlu sayıya çevirir; değilse Türkçe ``ValueError``."""
    if node is None:
        raise ValueError(f"{where}: düğüm yok")
    text = (node.text or "").strip()
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{where}: sayısal metin okunamadı: {text!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"{where}: sonlu olmayan değer: {text!r}")
    return value


def _close(actual: float, expected: float, tol: float, where: str) -> None:
    """İki sayıyı toleransla karşılaştırır; dışındaysa Türkçe ``ValueError``."""
    if not math.isfinite(actual) or abs(actual - expected) > tol:
        raise ValueError(
            f"{where} uyuşmuyor: beklenen={expected!r}, üretilen={actual!r} (tolerans {tol})"
        )


def _parse_table2(function: ET.Element, where: str) -> dict[str, Any]:
    """``<function>`` içindeki 2B ``<table>`` düğümünü ayrıştırır."""
    table = function.find(".//table")
    if table is None:
        raise ValueError(f"{where}: <table> öğesi yok")
    row_var: str | None = None
    col_var: str | None = None
    for var in table.findall("independentVar"):
        lookup = var.get("lookup")
        if lookup == "row":
            row_var = (var.text or "").strip()
        elif lookup == "column":
            col_var = (var.text or "").strip()
    data = table.find("tableData")
    if data is None or not (data.text or "").strip():
        raise ValueError(f"{where}: <tableData> boş")
    raw_lines = [
        line.strip() for line in (data.text or "").strip().splitlines() if line.strip()
    ]
    try:
        cols = [float(token) for token in raw_lines[0].split()]
        rows: list[tuple[float, list[float]]] = []
        for line in raw_lines[1:]:
            parts = [float(token) for token in line.split()]
            if len(parts) != len(cols) + 1:
                raise ValueError(f"{where}: satır genişliği {len(parts)}, beklenen {len(cols) + 1}")
            rows.append((parts[0], parts[1:]))
    except ValueError as exc:
        raise ValueError(f"{where}: tableData sayısal ayrıştırılamadı: {exc}") from exc
    return {"row_var": row_var, "col_var": col_var, "cols": cols, "rows": rows}


def _verify_generated_engine_patch(
    out_dir_path: Path, prop_info: dict[str, Any], info: dict[str, Any]
) -> dict[str, Any]:
    """``engine_patch`` bloğunu motor dosyası + stok şablon karşısında kanıtlar.

    Kontroller (``verify_generated_variant``'ın 7. adımı):

    1. ``engine_file`` = ``engine/<motor>.xml`` ve ``propulsion.engine_file``
       ile uyumlu; ``count`` = ``propulsion.count``; ``max_thrust_n`` =
       ``propulsion.thrust_per_engine_n``; ``thrust_scale = total_thrust_scale(
       count, max_thrust_n)``; ``per_engine_thrust_scale = thrust_scale / count``;
       ``total_thrust_n = count × max_thrust_n`` (propulsion ile tutarlı).
    2. Motor dosyası diskte, well-formed; beş etiketin değeri ``values`` ile
       (6 ondalık yazım → 1e-6) ve ``source_sha256``/``output_sha256`` gerçek
       baytlarla (stok şablon + yazılan dosya) uyumlu.
    3. ``applied=True``: yama bant içi (turbofan, thrust ölçeği
       ``ENGINE_THRUST_SCALE_BAND``, spool/sfc bantları); ``milthrust``/
       ``maxthrust`` oranı motor-başı ölçek, ``tsfc``/``atsfc`` oranı
       ``sfc_scale``, ``bypassratio`` spool yasası (ya da stok) ile uyumlu;
       ``identity=True`` ise motor dosyası stok bayt-eşit ve ``changes`` boş.
    4. ``applied=False``: ``skip_reason`` boş değil; motor dosyası stok şablonun
       bayt-eşit kopyası, ``values`` stok etiket değerleri, ``identity=True``,
       ``changes`` boş ve tanım gerçekten engelli (turbofan değil ya da
       ``requested`` içindeki spool/sfc ya da thrust ölçeği bant dışı — sessiz
       atlama yakalanır).

    Returns:
        Doğrulama özeti (``report["verification"]["engine_patch"]``).
    """
    if not isinstance(info, dict):
        raise TypeError("engine_patch doğrulaması: rapor bloğu sözlük olmalı")
    engine_file = str(info["engine_file"])
    expected_rel = f"engine/{prop_info['engine_file']}.xml"
    if engine_file != expected_rel:
        raise ValueError(
            f"engine_patch doğrulaması: engine_file {engine_file!r}, beklenen {expected_rel!r}"
        )
    count = int(info["count"])
    if count < 1:
        raise ValueError(f"engine_patch doğrulaması: count geçersiz: {count}")
    if count != int(prop_info["count"]):
        raise ValueError(
            f"engine_patch doğrulaması: count {count}, propulsion.count "
            f"{prop_info['count']} ile uyuşmuyor"
        )
    max_thrust_n = float(info["max_thrust_n"])
    if abs(max_thrust_n - float(prop_info["thrust_per_engine_n"])) > 1e-6:
        raise ValueError(
            "engine_patch doğrulaması: max_thrust_n "
            f"{max_thrust_n} != propulsion.thrust_per_engine_n "
            f"{prop_info['thrust_per_engine_n']}"
        )
    expected_total = count * max_thrust_n
    if abs(float(info["total_thrust_n"]) - expected_total) > 1e-6:
        raise ValueError(
            "engine_patch doğrulaması: total_thrust_n = count × max_thrust_n değil "
            f"({info['total_thrust_n']} != {expected_total})"
        )
    if abs(float(prop_info["total_thrust_n"]) - expected_total) > 1e-6:
        raise ValueError(
            "engine_patch doğrulaması: propulsion.total_thrust_n, engine_patch "
            f"toplamı ({expected_total}) ile uyuşmuyor: {prop_info['total_thrust_n']}"
        )
    thrust_scale = float(info["thrust_scale"])
    expected_scale = xml_export.total_thrust_scale(count, max_thrust_n)
    if abs(thrust_scale - expected_scale) > 1e-9:
        raise ValueError(
            "engine_patch doğrulaması: thrust_scale = count × max_thrust_n / 129000 "
            f"değil ({thrust_scale} != {expected_scale})"
        )
    per_engine_scale = float(info["per_engine_thrust_scale"])
    if abs(per_engine_scale - thrust_scale / count) > 1e-9:
        raise ValueError(
            "engine_patch doğrulaması: per_engine_thrust_scale = thrust_scale/count "
            f"değil ({per_engine_scale} != {thrust_scale / count})"
        )
    engine_path = out_dir_path / engine_file
    try:
        engine_bytes = engine_path.read_bytes()
        text = engine_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"engine_patch dosyası okunamadı: {engine_path} ({exc})") from exc
    try:
        minidom.parseString(text)
    except Exception as exc:
        raise ValueError(f"{engine_path} well-formed değil: {exc}") from exc
    actual = xml_export._engine_tag_values(text, xml_export._ENGINE_PATCH_TAGS)
    stock_name, _stock_path, raw = xml_export._resolve_turbine_template()
    if stock_name != str(prop_info["engine_file"]) or stock_name != str(info["engine_name"]):
        raise ValueError(
            f"engine_patch doğrulaması: motor şablonu {stock_name!r}, propulsion "
            f"{prop_info['engine_file']!r}, manifest {info['engine_name']!r}"
        )
    stock_sha = hashlib.sha256(raw).hexdigest()
    actual_sha = hashlib.sha256(engine_bytes).hexdigest()
    if str(info["source_sha256"]) != stock_sha:
        raise ValueError(
            "engine_patch doğrulaması: source_sha256 stok şablon imzasıyla uyuşmuyor"
        )
    if str(info["output_sha256"]) != actual_sha:
        raise ValueError(
            "engine_patch doğrulaması: output_sha256 yazılan motor dosyasıyla uyuşmuyor"
        )
    stock = xml_export._engine_tag_values(raw.decode("utf-8"), xml_export._ENGINE_PATCH_TAGS)
    values = info.get("values")
    if not isinstance(values, dict) or set(values) != set(xml_export._ENGINE_PATCH_TAGS):
        raise ValueError(
            "engine_patch doğrulaması: values beş motor etiketini (milthrust, maxthrust, "
            "tsfc, atsfc, bypassratio) içermeli"
        )
    for tag in xml_export._ENGINE_PATCH_TAGS:
        if abs(actual[tag] - float(values[tag])) > 1e-6:
            raise ValueError(
                f"engine_patch doğrulaması: {tag} beklenen={values[tag]} gerçek={actual[tag]}"
            )
    applied = bool(info.get("applied", True))
    if applied:
        if str(info.get("engine_type", "turbofan")) != "turbofan":
            raise ValueError(
                "engine_patch doğrulaması: applied=True ama engine_type turbofan değil: "
                f"{info.get('engine_type')!r}"
            )
        scale_low, scale_high = xml_export.ENGINE_THRUST_SCALE_BAND
        if not scale_low - 1e-12 <= thrust_scale <= scale_high + 1e-12:
            raise ValueError(
                "engine_patch doğrulaması: uygulanmış yama bant dışı thrust_scale "
                f"{thrust_scale:.6g} (bant [{scale_low}, {scale_high}])"
            )
        spool_tau = info.get("spool_tau_s")
        if spool_tau is not None:
            tau_low, tau_high = xml_export.ENGINE_SPOOL_TAU_BAND_S
            if not tau_low <= float(spool_tau) <= tau_high:
                raise ValueError(
                    f"engine_patch doğrulaması: spool_tau_s bant dışı: {spool_tau} "
                    f"(bant [{tau_low}, {tau_high}])"
                )
        sfc_scale = float(info.get("sfc_scale", 1.0))
        sfc_low, sfc_high = xml_export.ENGINE_SFC_SCALE_BAND
        if not sfc_low - 1e-12 <= sfc_scale <= sfc_high + 1e-12:
            raise ValueError(
                f"engine_patch doğrulaması: sfc_scale bant dışı: {sfc_scale} "
                f"(bant [{sfc_low}, {sfc_high}])"
            )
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
                    "engine_patch doğrulaması: "
                    f"{tag} motor-başı ölçekle uyuşmuyor (gerçek={actual[tag]}, "
                    f"beklenen={expected} = stok {stock[tag]} × {ratio})"
                )
        bypass_expected = (
            stock["bypassratio"]
            if spool_tau is None
            else xml_export.bypass_ratio_from_spool_tau(float(spool_tau))
        )
        if (
            "bypass_ratio" in info
            and abs(float(info["bypass_ratio"]) - bypass_expected) > 1e-6
        ):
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
        identity = bool(info.get("identity", False))
        if identity:
            if engine_bytes != raw:
                raise ValueError(
                    "engine_patch doğrulaması: identity=True ama motor dosyası stok "
                    "şablon baytlarından farklı"
                )
            if info.get("changes"):
                raise ValueError(
                    "engine_patch doğrulaması: identity=True iken changes boş olmalı"
                )
        elif engine_bytes == raw:
            raise ValueError(
                "engine_patch doğrulaması: identity=False ama motor dosyası stok "
                "şablonla bayt-eşit"
            )
        return {
            "applied": True,
            "identity": identity,
            "values": {tag: actual[tag] for tag in xml_export._ENGINE_PATCH_TAGS},
        }
    skip_reason = info.get("skip_reason")
    if not isinstance(skip_reason, str) or not skip_reason.strip():
        raise ValueError(
            "engine_patch doğrulaması: applied=False için boş olmayan skip_reason gerekli"
        )
    if engine_bytes != raw:
        raise ValueError(
            "engine_patch doğrulaması: atlanan yamada motor dosyası stok şablonun "
            "bayt-eşit kopyası olmalı"
        )
    if not bool(info.get("identity", True)):
        raise ValueError("engine_patch doğrulaması: atlanan yamada identity True olmalı")
    if info.get("changes"):
        raise ValueError("engine_patch doğrulaması: atlanan yamada changes boş olmalı")
    for tag in xml_export._ENGINE_PATCH_TAGS:
        if abs(actual[tag] - stock[tag]) > 1e-9:
            raise ValueError(
                f"engine_patch doğrulaması: atlanan yamada {tag} stok değerde değil "
                f"(gerçek={actual[tag]}, stok={stock[tag]})"
            )
    requested = info.get("requested") if isinstance(info.get("requested"), dict) else {}
    spool_req = requested.get("spool_tau_s", info.get("spool_tau_s"))
    sfc_req = requested.get("sfc_scale", info.get("sfc_scale"))
    engine_type = str(info.get("engine_type", "turbofan"))
    scale_low, scale_high = xml_export.ENGINE_THRUST_SCALE_BAND
    tau_low, tau_high = xml_export.ENGINE_SPOOL_TAU_BAND_S
    sfc_low, sfc_high = xml_export.ENGINE_SFC_SCALE_BAND
    in_band = (
        engine_type == "turbofan"
        and scale_low - 1e-12 <= thrust_scale <= scale_high + 1e-12
        and (spool_req is None or tau_low <= float(spool_req) <= tau_high)
        and (sfc_req is None or sfc_low <= float(sfc_req) <= sfc_high)
    )
    if in_band:
        raise ValueError(
            "engine_patch doğrulaması: yama atlanmış ama tanım bant içi/turbofan "
            "(gizli atlama?)"
        )
    return {
        "applied": False,
        "identity": True,
        "skip_reason": skip_reason,
        "values": {tag: actual[tag] for tag in xml_export._ENGINE_PATCH_TAGS},
    }


def verify_generated_variant(report: dict[str, Any]) -> bool:
    """``kind="generated"`` export raporunu ve üretilen dosyaları doğrular.

    ``airframe.xml_export.verify_variant`` bu fonksiyona delege eder. Kontrol
    zinciri (herhangi biri başarısızsa Türkçe ``ValueError``):

    1. Rapor zorunlu alanları + ``kind == "generated"``.
    2. ``sha256`` manifestindeki her dosya diskte aynı içerikle duruyor mu?
    3. Aircraft + reset XML'leri ``minidom``/ElementTree ile well-formed mı;
       kök ``fdm_config`` ve zorunlu bloklar (fileheader, metrics,
       mass_balance, ground_reactions, propulsion, flight_control,
       aerodynamics) var mı?
    4. ``<metrics>``: kanat/kuyruk alan-kol değerleri + birimler raporla ve
       aero referansıyla (alan/açıklık/MAC) tutarlı; AERORP = CG;
       EYEPOINT/VRP konumları IN birimli.
    5. ``<mass_balance>``: atalet düğümleri ``SLUG*FT2`` + rapordaki değerler;
       ``emptywt`` ``LBS`` = (empty_kg − payload_kg); pointmass toplamı =
       payload; ``emptywt + pointmass == empty_kg`` (lbs); CG konumu raporla.
    6. ``<ground_reactions>``: tam 3 BOGEY (NOSE_LG, LEFT_MLG, RIGHT_MLG;
       brake_group NOSE/LEFT/RIGHT; z = gear_height; burun ana tekerlerin
       önünde; sol/sağ simetrik; pozitif yay/sönüm; burun ``max_steer`` > 0)
       + 2–4 STRUCTURE kontağı; rappordaki kontak konumlarıyla uyum.
    7. ``engine_patch`` bloğu (``_verify_generated_engine_patch``): motor
       dosyası ``engine/<motor>.xml`` tanımın itki ölçeğiyle mi yamalı
       (``values`` + motor-başı oranlar + imzalar) ya da bant dışı diye
       atlanıp stok kopya mı bırakılmış (``applied=False`` + ``skip_reason`` +
       stok bayt-eşitlik); tüm motor klonları aynı dosyaya bakıyor.
    8. ``<flight_control>``: ``fcs/brake-cmd`` tanımlı; Pitch/Roll/Yaw
       ``aerosurface_scale`` çıkışları ``fcs/*-pos-rad`` sınırları mixer
       ``max_deg`` (rad) ile uyumlu; speedbrake, steer (rad + deg), gear
       kinematic, throttle, brake çıkışları var.
    9. ``<aerodynamics>``: altı eksen (LIFT/DRAG/SIDE/ROLL/PITCH/YAW) ve
       zorunlu fonksiyonlar; her fonksiyon ``aero/qbar-psf`` +
       ``metrics/Sw-sqft`` içerir; grid modunda α×δe tablolarının eksen
       adları/boyutu ve raporlanan örnek hücre (CL/Cm/CD) XML ile eşit.
    10. Reset dosyası: ``<initialize name="{reset_ic}">``, 0 hız, lat 47, lon
        122, psi 180, alt 5.5 ft; payload varsa ``<property>`` değeri.

    Başarıda ``report["verification"]`` özeti güncellenir ve ``True`` döner.
    """
    if not isinstance(report, dict):
        raise TypeError(f"rapor sözlük olmalı; gelen: {type(report).__name__}")
    if report.get("kind") != "generated":
        raise ValueError(
            f"verify_generated_variant yalnız kind='generated' raporu doğrular: "
            f"{report.get('kind')!r}"
        )
    for key in (
        "aircraft_id",
        "model",
        "out_dir",
        "files",
        "paths",
        "reset_ic",
        "source",
        "sha256",
        "mass_balance",
        "aero_model",
        "mixer",
        "geometry",
        "propulsion",
        "engine_patch",
        "fcs",
    ):
        if key not in report:
            raise KeyError(f"generated raporunda eksik alan: {key!r}")
    out_dir = Path(str(report["out_dir"]))
    manifest = report["sha256"]
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("sha256 manifesti boş ya da geçersiz")
    checks: list[str] = []

    # 1) sha256 manifest bütünlüğü
    for relative, expected in sorted(manifest.items()):
        candidate = out_dir / relative
        if not candidate.is_file():
            raise ValueError(f"manifest dosyası yok: {candidate}")
        actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(
                f"sha256 uyuşmuyor: {relative} beklenen={expected} gerçek={actual}"
            )
    checks.append("sha256")

    # 2) dosyalar + well-formed + kök bloklar
    files = report["files"]
    if not isinstance(files, dict) or "aircraft_xml" not in files or "reset_xml" not in files:
        raise ValueError("report['files'] aircraft_xml/reset_xml içermeli")
    aircraft_rel = str(files["aircraft_xml"])
    reset_rel = str(files["reset_xml"])
    if aircraft_rel not in manifest or reset_rel not in manifest:
        raise ValueError("aircraft/reset XML sha256 manifestinde kayıtlı değil")
    aircraft_path = out_dir / aircraft_rel
    reset_path = out_dir / reset_rel
    if Path(str(report["paths"].get("aircraft", ""))).resolve() != aircraft_path.resolve():
        raise ValueError("report['paths']['aircraft'] dosya yoluyla uyuşmuyor")
    if Path(str(report["paths"].get("reset", ""))).resolve() != reset_path.resolve():
        raise ValueError("report['paths']['reset'] dosya yoluyla uyuşmuyor")
    aircraft_root = _parse_xml_file(aircraft_path)
    reset_root = _parse_xml_file(reset_path)
    checks.append("well_formed")
    if aircraft_root.tag != "fdm_config":
        raise ValueError(f"kök öğe fdm_config değil: {aircraft_root.tag!r}")
    for tag in (
        "fileheader",
        "metrics",
        "mass_balance",
        "ground_reactions",
        "propulsion",
        "flight_control",
        "aerodynamics",
    ):
        _require(aircraft_root, tag, "fdm_config")
    checks.append("fdm_config_blocks")

    # 3) metrics
    geometry = report["geometry"]
    metrics_expected = geometry["metrics_xml"]
    metrics = _require(aircraft_root, "metrics", "fdm_config")
    for tag, unit, expected in (
        ("wingarea", "FT2", float(metrics_expected["wingarea_ft2"])),
        ("wingspan", "FT", float(metrics_expected["wingspan_ft"])),
        ("chord", "FT", float(metrics_expected["chord_ft"])),
        ("htailarea", "FT2", float(metrics_expected["htailarea_ft2"])),
        ("htailarm", "FT", float(metrics_expected["htailarm_ft"])),
        ("vtailarea", "FT2", float(metrics_expected["vtailarea_ft2"])),
        ("vtailarm", "FT", float(metrics_expected["vtailarm_ft"])),
    ):
        node = _require(metrics, tag, "metrics")
        if node.get("unit") != unit:
            raise ValueError(f"metrics/{tag}: birim {node.get('unit')!r} (beklenen {unit!r})")
        _close(_node_number(node, f"metrics/{tag}"), expected, 2e-3, f"metrics/{tag}")
    ref = report["aero_model"]["reference"]
    _close(
        _node_number(_require(metrics, "wingarea", "metrics"), "metrics/wingarea"),
        float(ref["area_m2"]) * _SQFT_PER_M2,
        2e-3,
        "metrics/wingarea vs aero.reference.area_m2",
    )
    _close(
        _node_number(_require(metrics, "wingspan", "metrics"), "metrics/wingspan"),
        float(ref["span_m"]) * _FT_PER_M,
        2e-3,
        "metrics/wingspan vs aero.reference.span_m",
    )
    _close(
        _node_number(_require(metrics, "chord", "metrics"), "metrics/chord"),
        float(ref["mac_m"]) * _FT_PER_M,
        2e-3,
        "metrics/chord vs aero.reference.mac_m",
    )
    bogeys = {}
    for loc_name in ("AERORP", "EYEPOINT", "VRP"):
        loc = metrics.find(f"location[@name='{loc_name}']")
        if loc is None or loc.get("unit") != "IN":
            raise ValueError(f"metrics/{loc_name}: location (IN birimli) yok")
        values = {
            axis: _node_number(loc.find(axis), f"metrics/{loc_name}/{axis}")
            for axis in ("x", "y", "z")
        }
        bogeys[loc_name] = values
    cg_info = report["mass_balance"]["cg_in"]
    _close(bogeys["AERORP"]["x"], float(cg_info["x"]), 0.01, "metrics/AERORP x != CG x")
    _close(bogeys["AERORP"]["z"], float(cg_info["z"]), 0.01, "metrics/AERORP z != CG z")
    checks.append("metrics")

    # 4) mass_balance
    mb_info = report["mass_balance"]
    mb = _require(aircraft_root, "mass_balance", "fdm_config")
    inertia_expected = mb_info["inertia_slug_ft2"]
    for field in ("ixx", "iyy", "izz", "ixz"):
        node = _require(mb, field, "mass_balance")
        if node.get("unit") != "SLUG*FT2":
            raise ValueError(
                f"mass_balance/{field}: birim {node.get('unit')!r} (beklenen 'SLUG*FT2')"
            )
        _close(
            _node_number(node, f"mass_balance/{field}"),
            float(inertia_expected[field]),
            5e-3,
            f"mass_balance/{field}",
        )
    empty_node = _require(mb, "emptywt", "mass_balance")
    if empty_node.get("unit") != "LBS":
        raise ValueError(f"mass_balance/emptywt: birim {empty_node.get('unit')!r} (beklenen 'LBS')")
    emptywt = _node_number(empty_node, "mass_balance/emptywt")
    _close(emptywt, float(mb_info["emptywt_lbs"]), 5e-3, "mass_balance/emptywt")
    weights = [
        _node_number(node, "mass_balance/pointmass/weight")
        for node in mb.findall("pointmass/weight")
    ]
    total_pointmass = sum(weights)
    _close(total_pointmass, float(mb_info["pointmass_lbs"]), 5e-3, "mass_balance pointmass toplamı")
    _close(
        emptywt + total_pointmass,
        float(mb_info["expected_weight_lbs"]),
        0.01,
        "mass_balance emptywt + pointmass == empty_kg (lbs)",
    )
    payload_info = report.get("payload")
    pointmass_nodes = mb.findall("pointmass")
    if not pointmass_nodes or pointmass_nodes[0].get("name") != "cg_trim":
        raise ValueError(
            "mass_balance: pointmass[0] cg_trim olmalı (W12.2 sıfır-kütle trim "
            "pointmass'i; JSBSim indeksi 0)"
        )
    cg_trim_weight = _node_number(
        pointmass_nodes[0].find("weight"), "mass_balance/cg_trim/weight"
    )
    _close(cg_trim_weight, 0.0, 1e-9, "mass_balance cg_trim ağırlığı")
    if float(mb_info["payload_kg"]) > 0.0:
        if [node.get("name") for node in pointmass_nodes] != ["cg_trim", "payload-bay"]:
            raise ValueError(
                "mass_balance: pointmass sırası [cg_trim, payload-bay] olmalı"
            )
        payload_nodes = mb.findall("pointmass[@name='payload-bay']")
        if len(payload_nodes) != 1:
            raise ValueError("mass_balance: payload-bay pointmass yok/çoklu")
        _close(
            _node_number(payload_nodes[0].find("weight"), "mass_balance/payload/weight"),
            float(mb_info["payload_lbs"]),
            5e-3,
            "mass_balance payload-bay ağırlığı",
        )
        if payload_info is None:
            raise ValueError("rapor payload_kg>0 iken payload bloğu yok")
    elif [node.get("name") for node in pointmass_nodes] != ["cg_trim"]:
        raise ValueError("payload_kg=0 iken yalnız cg_trim <pointmass> beklenir")
    cg_loc = mb.find("location[@name='CG']")
    if cg_loc is None or cg_loc.get("unit") != "IN":
        raise ValueError("mass_balance/CG: location (IN birimli) yok")
    for axis in ("x", "y", "z"):
        _close(
            _node_number(cg_loc.find(axis), f"mass_balance/CG/{axis}"),
            float(cg_info[axis]),
            5e-3,
            f"mass_balance/CG/{axis}",
        )
    checks.append("mass_balance")

    # 5) ground_reactions
    ground = _require(aircraft_root, "ground_reactions", "fdm_config")
    contacts = ground.findall("contact")
    bogey_contacts = [c for c in contacts if c.get("type") == "BOGEY"]
    structure_contacts = [c for c in contacts if c.get("type") == "STRUCTURE"]
    if [c.get("name") for c in bogey_contacts] != ["NOSE_LG", "LEFT_MLG", "RIGHT_MLG"]:
        raise ValueError(
            "ground_reactions: BOGEY kontakları NOSE_LG/LEFT_MLG/RIGHT_MLG olmalı; "
            f"gelen: {[c.get('name') for c in bogey_contacts]}"
        )
    if not 2 <= len(structure_contacts) <= 4:
        raise ValueError(
            f"ground_reactions: 2-4 STRUCTURE kontağı beklenir; gelen: {len(structure_contacts)}"
        )
    if len(bogey_contacts) + len(structure_contacts) != len(contacts):
        raise ValueError("ground_reactions: bilinmeyen kontak tipi var")
    gear_expected_in = float(geometry["gear"]["height_m"]) * _IN_PER_M
    report_contacts = {c["name"]: c for c in geometry["contacts"]}
    bogey_pos: dict[str, dict[str, float]] = {}
    brake_groups: list[str] = []
    for contact in bogey_contacts:
        name = str(contact.get("name"))
        loc = _require(contact, "location", f"ground_reactions/{name}")
        if loc.get("unit") != "IN":
            raise ValueError(f"ground_reactions/{name}: location birimi IN değil")
        pos = {
            axis: _node_number(loc.find(axis), f"ground_reactions/{name}/{axis}")
            for axis in ("x", "y", "z")
        }
        # Yapısal z yukarı pozitiftir: BOGEY kontağı CG'nin gear_height altında.
        _close(pos["z"], -gear_expected_in, 0.01, f"ground_reactions/{name} z (-gear_height)")
        recorded = report_contacts.get(name)
        if recorded is None:
            raise ValueError(f"ground_reactions: {name} raporda yok")
        for axis in ("x", "y", "z"):
            _close(pos[axis], float(recorded[axis + "_in"]), 5e-3, f"contact {name} {axis}")
        for tag in ("spring_coeff", "damping_coeff"):
            value = _node_number(_require(contact, tag, f"ground_reactions/{name}"), f"{name}/{tag}")
            if value <= 0.0:
                raise ValueError(f"ground_reactions/{name}/{tag} pozitif olmalı: {value}")
        bogey_pos[name] = pos
        brake_groups.append((contact.findtext("brake_group") or "").strip())
    if brake_groups != ["NOSE", "LEFT", "RIGHT"]:
        raise ValueError(f"ground_reactions brake_group sırası yanlış: {brake_groups}")
    if not bogey_pos["NOSE_LG"]["x"] < bogey_pos["LEFT_MLG"]["x"]:
        raise ValueError("ground_reactions: burun tekeri ana tekerlerin önünde değil")
    _close(
        bogey_pos["LEFT_MLG"]["x"], bogey_pos["RIGHT_MLG"]["x"], 1e-6, "ana teker x simetrisi"
    )
    if not bogey_pos["LEFT_MLG"]["y"] < 0.0 < bogey_pos["RIGHT_MLG"]["y"]:
        raise ValueError("ground_reactions: sol/sağ ana teker y işaretleri yanlış")
    nose_steer = _node_number(
        _require(bogey_contacts[0], "max_steer", "ground_reactions/NOSE_LG"),
        "ground_reactions/NOSE_LG/max_steer",
    )
    if nose_steer <= 0.0:
        raise ValueError(f"ground_reactions: burun max_steer pozitif olmalı: {nose_steer}")
    for contact in structure_contacts:
        name = str(contact.get("name"))
        loc = _require(contact, "location", f"ground_reactions/{name}")
        if loc.get("unit") != "IN":
            raise ValueError(f"ground_reactions/{name}: location birimi IN değil")
        recorded = report_contacts.get(name)
        if recorded is None:
            raise ValueError(f"ground_reactions: STRUCTURE {name} raporda yok")
        for axis in ("x", "y", "z"):
            _close(
                _node_number(loc.find(axis), f"ground_reactions/{name}/{axis}"),
                float(recorded[axis + "_in"]),
                5e-3,
                f"contact {name} {axis}",
            )
    checks.append("ground_reactions")

    # 6) propulsion
    propulsion_el = _require(aircraft_root, "propulsion", "fdm_config")
    prop_info = report["propulsion"]
    engines = propulsion_el.findall("engine")
    expected_count = int(prop_info["count"])
    if len(engines) != expected_count:
        raise ValueError(
            f"propulsion: <engine> sayısı {len(engines)}, beklenen {expected_count}"
        )
    thrusters_info = prop_info["thrusters"]
    for index, engine in enumerate(engines):
        if engine.get("file") != str(prop_info["engine_file"]):
            raise ValueError(
                f"propulsion/engine[{index}]: dosya {engine.get('file')!r}, "
                f"beklenen {prop_info['engine_file']!r}"
            )
        feeds = [(feed.text or "").strip() for feed in engine.findall("feed")]
        if feeds != ["0", "1", "2", "3"]:
            raise ValueError(f"propulsion/engine[{index}]: feed listesi {feeds} (!= 0..3)")
        thruster = _require(engine, "thruster", f"propulsion/engine[{index}]")
        if thruster.get("file") != str(prop_info["thruster_file"]):
            raise ValueError(
                f"propulsion/engine[{index}]/thruster: dosya {thruster.get('file')!r}"
            )
        loc = _require(thruster, "location", f"propulsion/engine[{index}]/thruster")
        if loc.get("unit") != "IN":
            raise ValueError(f"propulsion/engine[{index}]/thruster/location birimi IN değil")
        for axis in ("x", "y", "z"):
            _close(
                _node_number(loc.find(axis), f"thruster[{index}]/{axis}"),
                float(thrusters_info[index]["location_in"][axis]),
                5e-3,
                f"propulsion/engine[{index}]/thruster/{axis}",
            )
        orient = _require(thruster, "orient", f"propulsion/engine[{index}]/thruster")
        if orient.get("unit") != "DEG":
            raise ValueError(f"propulsion/engine[{index}]/thruster/orient birimi DEG değil")
    tanks = [tank for tank in propulsion_el.findall("tank") if tank.get("type") == "FUEL"]
    if len(tanks) != _TANK_COUNT:
        raise ValueError(f"propulsion: {_TANK_COUNT} FUEL tankı beklenir; gelen: {len(tanks)}")
    capacities_expected = prop_info["tanks"]["capacities_lbs"]
    tank_capacities: list[float] = []
    for index, tank in enumerate(tanks):
        cap_node = _require(tank, "capacity", f"propulsion/tank[{index}]")
        if cap_node.get("unit") != "LBS":
            raise ValueError(f"propulsion/tank[{index}]: capacity birimi LBS değil")
        capacity = _node_number(cap_node, f"propulsion/tank[{index}]/capacity")
        _close(capacity, float(capacities_expected[index]), 0.06, f"tank[{index}] kapasitesi")
        if capacity < _BASE_TANK_CAPACITIES_LBS[index] - 1e-6:
            raise ValueError(
                f"propulsion/tank[{index}]: kapasite {capacity} stok taban "
                f"{_BASE_TANK_CAPACITIES_LBS[index]} altında"
            )
        loc = _require(tank, "location", f"propulsion/tank[{index}]")
        if loc.get("unit") != "IN":
            raise ValueError(f"propulsion/tank[{index}]: location birimi IN değil")
        for axis in ("x", "y", "z"):
            _node_number(loc.find(axis), f"propulsion/tank[{index}]/{axis}")
        tank_capacities.append(capacity)
    checks.append("propulsion")

    # 6b) engine_patch: motor dosyası itki ölçeği (ya da bant dışı stok kopya)
    engine_patch_summary = _verify_generated_engine_patch(
        out_dir, prop_info, report["engine_patch"]
    )
    checks.append("engine_patch")

    # 7) flight_control
    fcs_el = _require(aircraft_root, "flight_control", "fdm_config")
    declared = [((prop.text or "").strip()) for prop in fcs_el.findall("property")]
    if "fcs/brake-cmd" not in declared:
        raise ValueError("flight_control: fcs/brake-cmd property'si tanımlı değil")
    scales: dict[str, ET.Element] = {}
    for component in fcs_el.iter("aerosurface_scale"):
        output_node = component.find("output")
        if output_node is not None and (output_node.text or "").strip():
            scales[(output_node.text or "").strip()] = component
    fcs_info = report["fcs"]
    channel_inputs = {
        "elevator": ("fcs/elevator-pos-rad", "fcs/elevator-cmd-norm"),
        "aileron": ("fcs/aileron-pos-rad", "fcs/aileron-cmd-norm"),
        "rudder": ("fcs/rudder-pos-rad", "fcs/rudder-cmd-norm"),
    }
    for channel, (output_prop, input_prop) in channel_inputs.items():
        component = scales.get(output_prop)
        if component is None:
            raise ValueError(f"flight_control: {output_prop} üreten aerosurface_scale yok")
        input_node = _require(component, "input", output_prop)
        if (input_node.text or "").strip() != input_prop:
            raise ValueError(
                f"flight_control/{output_prop}: input {(input_node.text or '').strip()!r}, "
                f"beklenen {input_prop!r}"
            )
        rng = _require(component, "range", output_prop)
        low = _node_number(rng.find("min"), f"{output_prop}/range/min")
        high = _node_number(rng.find("max"), f"{output_prop}/range/max")
        expected_rad = float(fcs_info["channels"][channel]["max_rad"])
        _close(high, expected_rad, 1e-4, f"{output_prop} range max")
        _close(-low, expected_rad, 1e-4, f"{output_prop} range min")
        mixer_max_deg = float(report["mixer"]["channels"].get(channel, {}).get("max_deg", 0.0))
        if mixer_max_deg > 0.0:
            _close(
                high,
                mixer_max_deg * _RAD_PER_DEG,
                1e-4,
                f"{output_prop} range max vs mixer {channel} max_deg",
            )
    sb_scale = scales.get("fcs/speedbrake-pos-rad")
    if sb_scale is None:
        raise ValueError("flight_control: fcs/speedbrake-pos-rad üreten kanal yok")
    sb_range = _require(sb_scale, "range", "fcs/speedbrake-pos-rad")
    sb_max = _node_number(sb_range.find("max"), "speedbrake/range/max")
    _close(sb_max, float(fcs_info["speedbrake"]["max_rad"]), 1e-4, "speedbrake range max")
    sb_input = _require(sb_scale, "input", "fcs/speedbrake-pos-rad")
    if (sb_input.text or "").strip() != "fcs/speedbrake-cmd-norm":
        raise ValueError("flight_control: speedbrake input fcs/speedbrake-cmd-norm değil")
    if "fcs/steer-pos-rad" not in scales:
        raise ValueError("flight_control: fcs/steer-pos-rad kanalı yok")
    outputs = {
        (node.text or "").strip()
        for node in fcs_el.iter("output")
        if (node.text or "").strip()
    }
    for required_output in (
        "gear/gear-pos-norm",
        "fcs/steer-pos-deg",
        "fcs/left-brake-cmd-norm",
        "fcs/right-brake-cmd-norm",
        "fcs/center-brake-cmd-norm",
    ):
        if required_output not in outputs:
            raise ValueError(f"flight_control: {required_output} çıkışı yok")
    engine_count = int(prop_info["count"])
    if engine_count <= 1:
        if "fcs/throttle-pos-norm" not in outputs:
            raise ValueError("flight_control: fcs/throttle-pos-norm çıkışı yok")
    else:
        for index in range(engine_count):
            throttle_output = f"fcs/throttle-pos-norm[{index}]"
            if throttle_output not in outputs:
                raise ValueError(
                    f"flight_control: {throttle_output} çıkışı yok (motor sayısı {engine_count})"
                )
    gear_kinematic = [
        comp
        for comp in fcs_el.iter("kinematic")
        if ((comp.findtext("output") or "").strip()) == "gear/gear-pos-norm"
    ]
    if not gear_kinematic:
        raise ValueError("flight_control: gear/gear-pos-norm kinematic kanalı yok")
    if ((gear_kinematic[0].findtext("input")) or "").strip() != "gear/gear-cmd-norm":
        raise ValueError("flight_control: gear kinematic input gear/gear-cmd-norm değil")
    checks.append("flight_control")

    # 8) aerodynamics
    aero_el = _require(aircraft_root, "aerodynamics", "fdm_config")
    axes: dict[str, ET.Element] = {}
    for axis in aero_el.findall("axis"):
        name = str(axis.get("name"))
        if name in axes:
            raise ValueError(f"aerodynamics: eksen tekrarı: {name!r}")
        axes[name] = axis
    if set(axes) != set(_AXIS_ORDER) or len(aero_el.findall("axis")) != len(_AXIS_ORDER):
        raise ValueError(
            f"aerodynamics: eksenler {sorted(axes)} != beklenen {sorted(_AXIS_ORDER)}"
        )
    for axis_name, required_names in _REQUIRED_FUNCTIONS.items():
        functions = {fn.get("name"): fn for fn in axes[axis_name].findall("function")}
        for function_name in required_names:
            if function_name not in functions:
                raise ValueError(
                    f"aerodynamics/{axis_name}: zorunlu fonksiyon yok: {function_name}"
                )
        for function in axes[axis_name].findall("function"):
            props = {(p.text or "").strip() for p in function.iter("property")}
            if "aero/qbar-psf" not in props or "metrics/Sw-sqft" not in props:
                raise ValueError(
                    f"aerodynamics/{function.get('name')}: aero/qbar-psf + metrics/Sw-sqft yok"
                )
    tables_info = report["aero_model"]["tables"]
    sample_checked: dict[str, float] = {}
    if tables_info.get("mode") == "grid_2d":
        sample = tables_info["sample"]
        if not isinstance(sample, dict):
            raise ValueError("aero_model.tables.sample eksik (grid_2d)")
        shape = tables_info.get("shape")
        targets = (
            ("LIFT", "aero/coefficient/CLtb", "CL"),
            ("PITCH", "aero/coefficient/Cmtb", "Cm"),
            ("DRAG", "aero/coefficient/CDtb", "CD"),
        )
        for axis_name, function_name, key in targets:
            function = next(
                fn
                for fn in axes[axis_name].findall("function")
                if fn.get("name") == function_name
            )
            parsed = _parse_table2(function, function_name)
            if parsed["row_var"] != "aero/alpha-rad":
                raise ValueError(
                    f"{function_name}: satır ekseni {parsed['row_var']!r} (aero/alpha-rad olmalı)"
                )
            if parsed["col_var"] != "fcs/elevator-pos-rad":
                raise ValueError(
                    f"{function_name}: sütun ekseni {parsed['col_var']!r} "
                    "(fcs/elevator-pos-rad olmalı)"
                )
            if shape is not None and (
                len(parsed["rows"]) != int(shape[0]) or len(parsed["cols"]) != int(shape[1])
            ):
                raise ValueError(
                    f"{function_name}: tablo boyutu {len(parsed['rows'])}x{len(parsed['cols'])}, "
                    f"beklenen {shape[0]}x{shape[1]}"
                )
            actual = parsed["rows"][int(sample["row"])][1][int(sample["col"])]
            expected = float(sample[key])
            if abs(actual - expected) > 1e-4:
                raise ValueError(
                    f"{function_name}: örnek hücre uyuşmuyor ({key} beklenen={expected}, "
                    f"üretilen={actual})"
                )
            sample_checked[key] = actual
    checks.append("aerodynamics")

    # 9) reset dosyası
    if reset_root.tag != "initialize":
        raise ValueError(f"reset kök öğesi initialize değil: {reset_root.tag!r}")
    if reset_root.get("name") != str(report["reset_ic"]):
        raise ValueError(
            f"reset adı {reset_root.get('name')!r} != {report['reset_ic']!r}"
        )
    for tag, expected_value in (
        ("ubody", 0.0),
        ("vbody", 0.0),
        ("wbody", 0.0),
        ("latitude", 47.0),
        ("longitude", 122.0),
        ("phi", 0.0),
        ("theta", 0.0),
        ("psi", 180.0),
        ("altitude", 5.5),
    ):
        node = _require(reset_root, tag, "reset")
        _close(_node_number(node, f"reset/{tag}"), expected_value, 1e-6, f"reset/{tag}")
    if payload_info is not None:
        matches = [
            prop
            for prop in reset_root.findall("property")
            if (prop.text or "").strip() == payload_info["property"]
        ]
        if not matches:
            raise ValueError(
                f"reset: {payload_info['property']} property'si yok (payload_kg>0)"
            )
        if matches[0].get("value") != payload_info["value_text"]:
            raise ValueError(
                "reset payload değeri uyuşmuyor: beklenen="
                f"{payload_info['value_text']} gerçek={matches[0].get('value')}"
            )
    checks.append("reset")

    report["verification"] = {
        "ok": True,
        "checks": checks,
        "aircraft_sha256": manifest[aircraft_rel],
        "reset_sha256": manifest[reset_rel],
        "emptywt_lbs": emptywt,
        "pointmass_lbs": total_pointmass,
        "expected_weight_lbs": emptywt + total_pointmass,
        "boogey_contacts": [str(c.get("name")) for c in bogey_contacts],
        "structure_contacts": [str(c.get("name")) for c in structure_contacts],
        "engines": len(engines),
        "tanks": len(tanks),
        "tank_capacities_lbs": tank_capacities,
        "engine_patch": engine_patch_summary,
        "aero_table_mode": tables_info.get("mode"),
        "aero_sample_checked": sample_checked,
    }
    return True
