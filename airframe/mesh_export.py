"""Per-nesil gerçek geometri mesh export'u — A2 (Gövde / AeroSandbox).

plan.md §14.1'e göre ``aircraft_mesh.json``'un gerçek üreticisi A2'dir; bu
güne dek snapshot paketindeki dosyayı ``orchestrator.run0._aircraft_mesh`` /
``_generation_mesh`` **yer tutucusu** yazıyordu (4 düğüm, ``nodes`` anahtarı,
``edges`` yok). Bu modül o eksik halkayı kapatır: sözleşme tanımından (ya da
Tier-2 varyant XML'inden) **gerçek VLM kanat temsilinin + gövde omurgasının**
tel kafesini üretir ve ``aircraft_mesh.json`` şemasıyla uyumlu, tüketici
(``timelapse/build.py`` mesh paneli) tarafından çizilebilir biçimde dışa
aktarır.

**Tüketici sözleşmesi (points/edges birincildir):** ``timelapse/build.py``
panel1'i ``mesh.points`` + ``mesh.edges`` anahtarlarını okur (``_demo_mesh``
ve JS ``drawWire``/``drawDots`` biçimi); ``nodes`` anahtarını yalnız
sınır kutusu için kabul eder. Bu yüzden çıktıda:

* ``points`` = ``[[x, y, z], ...]`` düğüm listesi (birincil; JS ``iso``/çizim),
* ``edges``   = ``[[i, j], ...]`` segment indeks çiftleri (birincil; tel kafes),
* ``nodes`` = ``points`` ve ``segments`` = ``edges`` (run0 yer tutucu şeması
  ve A8/A9 okuyucularıyla şema-uyum takma adları).

Ek alanlar (``wing_span_m``, ``wing_area_m2``, ``source``, ``sha256``, ...)
tüketicinin okumadığı bilgidir; zarar vermez, kanıt değeri taşır.

**Geometri temsili (VLM ile birebir):** kanat, ``designer.analyze_wing``'in
VLM'e verdiği temsilin birebir serileştirimidir (``designer._build_airplane``):
yalın dikdörtgen planform — ortalama kord ``c = S/b`` (kök = uç kordu), kök
kesit ``y=0``, uç kesit ``y=b/2``, öncü-kenar süpürmesi uca doğru
``tan(sweep)·b/2`` ötelemesi, kamber/torsiyon yok (NACA0012; taper oranı 1.0).
Kord formülü genel yazılır: ``chord(y) = c_root·(1 − (1 − t)·y/(b/2))`` ve
``c_root = 2·(S/b)/(1 + t)`` — bugünkü t = 1.0 (dikdörtgen); gelecekte
sözleşmeye taper girerse mesh bunu kayıpsız gösterir (alan korunumu analitik).
VLM **çözücüsü koşturulmaz**: tel kafes, çözücünün okuduğu geometrinin
düğüm/segment serileştirimidir (ağır import yok; zaman/sürüm ölçümleri
çıktıya sızmaz → determinizm bozulmaz). AeroSandbox temsiliyle çapraz
doğrulama kanıtı: ``artifacts/a2_mesh_evidence/`` koşum kayıtları.

**Koordinatlar (``timelapse`` demo biçimiyle aynı):** ``[x, y, z]`` metre;
``x`` boyuna (burun +), ``y`` span (sağ kanat +), ``z`` yukarı. Kanat
yakası ``z=0`` düzleminde; kök öncü kenarı ``x = +c/2``'de (¼-kord ≈ x=0).

**Gövde omurgası / kuyruk (dürüst sınır):** VLM modeli yalın kanattır
(gövde/dikey kuyruk yok — ``analyze_wing`` docstring'i); omurga, yatay kuyruk
ve dikey kuyruk düğümleri F-16 referans orantılarından ölçeklenen **çizim
kabuğudur** (sabitler aşağıda kaynak orantılarıyla belgeli) ve kanat
ölçüleriyle (b, c) tutarlı ölçeklenir; fizik iddiası taşımaz.

**Gen 0 çapası (bilinçli kırılma):** stok F-16 tanımının gerçek export'u,
``orchestrator.run0`` yer tutucusuyla (4 düğüm, span 9.45) **birebir uyuşmaz**;
yer tutucu VLM temsilini hiç içermediği için bu uyumsuzluk beklentinin kendisi
ve yer tutucunun görevinin bittiğinin kanıtıdır. Panel rozeti
(``timelapse._mesh_is_placeholder``) ``points``/``edges`` dolu ve ``source``
imzası temiz olduğu için artık "gerçek" tarafına düşer. Yer tutucuyu yazan
``orchestrator.run0`` A2 sahipliği dışındadır — dokunulmamıştır (A1 geçiş
kararı: run0 ``_generation_mesh``'i bu modüle devretmeli).

**Determinizm:** aynı girdi → birebir aynı baytlar. Tüm floatlar 6 ondalığa
yuvarlanır (``-0.0`` → ``0.0`` normalizasyonu dahil), düğüm/segment sırası
sabit blok sırasıyla üretilir ve ``sha256`` anahtar-hariç kanonik JSON
(``sort_keys`` + sık ayracı) üzerinden hesaplanır; zaman damgası/çevre
bilgisi çıktıya girmez.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .definition import AircraftDefinition

__all__ = ["MeshExport", "export_aircraft_mesh"]

#: Çıktı ``source`` imzası — yer tutucu dedektörü (``timelapse/build.py``
#: ``_mesh_is_placeholder``: "yer tutucu"/"placeholder" araması) temizdir ve
#: ``points``/``edges`` dolu olduğu sürece rozet "gerçek" gösterir.
SOURCE_TAG: str = "airframe.mesh_export (VLM gerçek)"

# --- VLM planform temsili (designer._build_airplane ile birebir) -------------

#: Tel kafes istasyon kesirleri: yarı-açıklık boyunca chord/twist/sweep
#: düğümleri. 0.0 kök (VLM ``WingXSec`` kökü), 1.0 uç (VLM ``WingXSec`` ucu);
#: aradaki istasyonlar düzeltme/ötelemeyi doğrusal örnekler (taper/twist
#: gelse de formül aynıdır).
STATION_FRACTIONS: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0)

#: Profil (VLM ``analyze_wing`` ile aynı nötr seçim; docstring'de gerekçe).
AIRFOIL_NAME: str = "naca0012"

# --- Gövde/kuyruk çizim kabuğu orantıları (F-16 referansı; fizik iddiası yok)
#
# Kaynak: insanlı F-16 referans gövdesi (plan.md §2 karar 29; uzunluk 15.03 m,
# kanat açıklığı 9.96 m, yatay kuyruk açıklığı ≈ 0.56·b, dikey kuyruk yüksekliği
# ≈ 0.22·L). VLM modeli gövdeyi modellemediği için bunlar çizim orantısıdır;
# kanat düğümleri ise gerçek sözleşme/VLM ölçüleridir.

#: Gövde uzunluğu / kanat açıklığı (F-16: 15.03 / 9.96).
_FUSELAGE_LENGTH_PER_SPAN: float = 15.03 / 9.96

#: Yatay kuyruk yarı-açıklığı / kanat yarı-açıklığı (F-16 ≈ 0.56 tam oran).
_HSTAB_HALF_SPAN_FRACTION: float = 0.56 / 2.0

#: Yatay kuyruk kök kordu / kanat ortalama kordu.
_HSTAB_CHORD_FRACTION: float = 0.34

#: Dikey kuyruk (fin) yüksekliği / gövde uzunluğu.
_FIN_HEIGHT_PER_LENGTH: float = 0.22

# --- Birimler (xml_export ile aynı değerler; JSBSim metrics FT/FT2 yazılır) --

#: feet → metre
_M_PER_FT: float = 0.3048
#: feet² → metre²
_M2_PER_FT2: float = 0.09290304

#: Varyant XML'i süpürme açısı taşımadığından süpürme Gen 0 çapasından okunur
#: (``conversion.F16_GEN0_SOURCE``: 40°); kanıt ``provenance.sweep_source``
#: alanında açıkça raporlanır.
_GEN0_ANCHOR_SWEEP_DEG: float = 40.0

#: JSON sayı hassasiyeti: tüm floatlar 6 ondalığa yuvarlanır (determinizm).
_DECIMALS: int = 6


def _r6(value: float) -> float:
    """Floatı 6 ondalığa yuvarlar ve ``-0.0``'ı ``0.0``'a normalize eder."""
    rounded = round(float(value), _DECIMALS)
    return 0.0 if rounded == 0.0 else rounded


@dataclass(frozen=True, slots=True)
class MeshExport:
    """``export_aircraft_mesh`` çıktısı: şema-uyumlu mesh + determinizm imzası.

    Attributes:
        generation: Nesil numarası (tanımdan; XML girişinde çağıran geçer).
        aircraft_id: Gövde kimliği (tanımdan; XML girişinde dosya adı kökü).
        payload: ``aircraft_mesh.json`` içeriği — ``points``/``edges`` birincil
            wireframe, ``nodes``/``segments`` şema-uyum takma adları, ``sha256``
            kanonik JSON içerik imzası dahil. Doğrudan değiştirmeyin; determinizm
            garantisi payload'ın değişmezliğine dayanır.
    """

    generation: int
    aircraft_id: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Payload'ın derin kopyasını döndürür (çağıran değişikliği izole eder)."""
        return copy.deepcopy(self.payload)

    def to_json(self) -> str:
        """Proje JSON üslubuyla (UTF-8, ``indent=2`` + sondaki ``\\n``) metin."""
        return json.dumps(self.payload, ensure_ascii=False, indent=2) + "\n"

    def write_json(self, path: str | Path) -> Path:
        """``aircraft_mesh.json``'ı hedef yola yazar; yol döner (ebeveyn kurulur)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_json(), encoding="utf-8")
        return target


def _as_definition(value: Any, arg: str) -> AircraftDefinition:
    """Tanım girdisini normalleştirir: sözlükse katı biçimde ayrıştırır."""
    if isinstance(value, AircraftDefinition):
        return value
    if isinstance(value, dict):
        return AircraftDefinition.from_dict(value)
    raise TypeError(
        f"{arg} AircraftDefinition ya da şema sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def _canonical_sha256(payload: dict[str, Any]) -> str:
    """``sha256`` anahtarı hariç payload'ın kanonik JSON özetini hesaplar.

    Kanonik biçim: ``sort_keys=True``, sık ayraçlar, ``allow_nan=False`` —
    alan sırası/girinti farkları özeti etkilemez; aynı girdi → aynı özet.
    """
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --- varyant XML girişi -------------------------------------------------------


def _xml_metric_number(parent: ET.Element, tag: str, where: str) -> tuple[float, str]:
    """Tek ``<tag unit="...">değer</tag>`` öğesini okur; (değer, birim) döner."""
    node = parent.find(tag)
    if node is None or node.text is None:
        raise ValueError(f"varyant XML'inde {where}/{tag} öğesi yok ya da boş")
    unit = (node.get("unit") or "").strip()
    try:
        return float(node.text.strip()), unit
    except ValueError as exc:
        raise ValueError(f"varyant XML'inde {where}/{tag} sayısal değil") from exc


def _require_xml_unit(actual: str, expected: str, where: str) -> None:
    """JSBSim birim etiketini doğrular (``xml_export._expect_unit`` disiplini)."""
    if actual != expected:
        raise ValueError(
            f"varyant XML'inde {where} birimi {actual!r}; beklenen {expected!r} "
            "(JSBSim metrics FT/FT2 sözleşmesi)"
        )


def _geometry_from_variant_xml(path: str | Path) -> dict[str, Any]:
    """Varyant uçak XML'inden (``export_f16_variant`` çıktısı) ölçüleri okur.

    ``<metrics>`` düğümünden: ``wingspan`` (FT → m), ``wingarea`` (FT2 → m²),
    ``chord`` (FT → m; yoksa ``S/b``). XML süpürme açısı taşımadığından
    süpürme Gen 0 çapası alınır ve ``sweep_source`` ile raporlanır. Sayılar
    XML'de 4 ondalıkla yazıldığından (``xml_export._patch``) geri dönüşte
    mikro kalanlar ``_r6`` yuvarlamasının altındadır.

    Returns:
        ``{"wingspan_m", "wing_area_m2", "mean_chord_m", "sweep_deg",
        "sweep_source", "xml_file"}`` sözlüğü.

    Raises:
        FileNotFoundError: XML dosyası yoksa.
        ValueError: ``<metrics>`` alanları eksik/bozuk/birim uyumsuzsa.
    """
    xml_path = Path(path)
    if not xml_path.is_file():
        raise FileNotFoundError(f"varyant XML'i bulunamadı: {xml_path}")
    root = ET.parse(xml_path).getroot()
    metrics = root.find("metrics")
    if metrics is None:
        raise ValueError("varyant XML'inde <metrics> düğümü yok")

    span_ft, span_unit = _xml_metric_number(metrics, "wingspan", "metrics")
    _require_xml_unit(span_unit, "FT", "metrics/wingspan")
    area_ft2, area_unit = _xml_metric_number(metrics, "wingarea", "metrics")
    _require_xml_unit(area_unit, "FT2", "metrics/wingarea")
    span = span_ft * _M_PER_FT
    area = area_ft2 * _M2_PER_FT2
    if span <= 0.0 or area <= 0.0:
        raise ValueError(
            f"varyant XML ölçüleri pozitif olmalı: wingspan={span} m, wingarea={area} m²"
        )

    chord_ft: float | None = None
    chord_node = metrics.find("chord")
    if chord_node is not None and chord_node.text:
        chord_value, chord_unit = _xml_metric_number(metrics, "chord", "metrics")
        if chord_unit and chord_unit != "FT":
            _require_xml_unit(chord_unit, "FT", "metrics/chord")
        chord_ft = chord_value
    chord = chord_ft * _M_PER_FT if chord_ft is not None else area / span

    return {
        "wingspan_m": span,
        "wing_area_m2": area,
        "mean_chord_m": chord,
        "sweep_deg": _GEN0_ANCHOR_SWEEP_DEG,
        "sweep_source": "Gen 0 çapa 40° (varyant XML süpürme taşımaz; f16 şablonu)",
        "xml_file": xml_path.name,
    }


# --- geometri kurulumu --------------------------------------------------------


def _wing_stations(
    span: float, area: float, sweep_deg: float, taper: float, twist_tip_deg: float
) -> list[dict[str, float]]:
    """Yarı-açıklık istasyonlarını VLM planformundan hesaplar (kanıt bloğu).

    İstasyon ``f`` için: ``y = f·b/2``; öncü kenar ``x_le = c/2 − tan(sweep)·y``
    (süpürme geriye = burun + yönünde kökten uca öteleme); kord
    ``c_root·(1 − (1 − t)·f)``; burulma ``twist_tip·f``. Taper kimliği (t=1)
    dikdörtgen kanada, alan korunumuna indirgenir (modül docstring'i).
    """
    half_span = span / 2.0
    mean_chord = area / span
    root_chord = 2.0 * mean_chord / (1.0 + taper)
    sweep_offset = math.tan(math.radians(sweep_deg)) * half_span
    stations: list[dict[str, float]] = []
    for fraction in STATION_FRACTIONS:
        chord = root_chord * (1.0 - (1.0 - taper) * fraction)
        x_le = mean_chord / 2.0 - sweep_offset * fraction
        stations.append(
            {
                "fraction": fraction,
                "y_m": half_span * fraction,
                "x_le_m": x_le,
                "x_te_m": x_le - chord,
                "chord_m": chord,
                "twist_deg": twist_tip_deg * fraction,
                "local_sweep_deg": sweep_deg,
            }
        )
    return stations


def _wireframe(
    span: float,
    area: float,
    sweep_deg: float,
    tail_volume_ratio: float | None,
    *,
    taper: float = 1.0,
    tip_twist_deg: float = 0.0,
    morph_block: dict[str, Any] | None = None,
    airfoil_tag: str = AIRFOIL_NAME,
) -> tuple[list[list[float]], list[list[int]], dict[str, Any], dict[str, Any]]:
    """Tel kafesi kurar: ``[points, edges, wing_blok, meta]``.

    Düğüm/segment sırası sabittir (modül docstring'i): gövde omurgası 0-4,
    kanat kökü 5-6, sağ kanat istasyonları 7-14, sol ayna 15-22, yatay
    kuyruk 23-26, dikey kuyruk 27 — toplam 28 düğüm / 38 segment (morph
    genleri düğüm sayısını/topolojiyi değiştirmez). ``taper`` ve
    ``tip_twist_deg`` verildiğinde kanat istasyon kordu taper ile daralır
    (alan korunumu: ``c_root = 2(S/b)/(1+taper)``, ``c_tip = taper·c_root``)
    ve uç firar kenarı burulma açısı kadar x–z düzleminde LE etrafında
    döner (``z_te = −chord·sin(twist)``; negatif twist = washout, TE yukarı).
    Varsayılanlar (1.0 / 0.0 / ``None``) eski çıktıyı bayt-bayt korur.
    """
    stations = _wing_stations(span, area, sweep_deg, taper, tip_twist_deg)
    half_span = span / 2.0
    mean_chord = area / span
    tip_le_offset = math.tan(math.radians(sweep_deg)) * half_span
    length = _FUSELAGE_LENGTH_PER_SPAN * span
    nose_x = length / 2.0
    tail_end_x = -nose_x
    cockpit_x = nose_x - 0.26 * length
    tail_start_x = tail_end_x + 0.10 * length
    cockpit_z = 0.20 * mean_chord
    mid_z = 0.10 * mean_chord
    tail_z = 0.12 * mean_chord

    points: list[list[float]] = [
        [nose_x, 0.0, 0.0],                # 0 burun
        [cockpit_x, 0.0, cockpit_z],       # 1 kokpit sırtı
        [0.0, 0.0, mid_z],                 # 2 gövde ortası (kanat yakası)
        [tail_start_x, 0.0, mid_z],        # 3 kuyruk başlangıcı
        [tail_end_x, 0.0, tail_z],         # 4 kuyruk sonu
    ]

    def _station_xz(station: dict[str, float]) -> tuple[float, float]:
        """İstasyon firar kenarı (x, z): burulma LE etrafında döndürülür."""
        theta = math.radians(station["twist_deg"])
        x_te = station["x_le_m"] - station["chord_m"] * math.cos(theta)
        z_te = -station["chord_m"] * math.sin(theta)
        return x_te, z_te

    # Kanat: kök (paylaşılan) + sağ istasyonlar + sol ayna (sıra sabit).
    root_le_idx, root_te_idx = 5, 6
    points.append([stations[0]["x_le_m"], 0.0, 0.0])            # 5 kök hücum kenarı
    points.append([stations[0]["x_te_m"], 0.0, 0.0])            # 6 kök firar kenarı
    right_start = len(points)
    for station in stations[1:]:
        y = station["y_m"]
        x_te, z_te = _station_xz(station)
        points.append([station["x_le_m"], y, 0.0])              # sağ LE
        points.append([x_te, y, z_te])                          # sağ TE (burulma z)
    left_start = len(points)
    for station in stations[1:]:
        y = station["y_m"]
        x_te, z_te = _station_xz(station)
        points.append([station["x_le_m"], -y, 0.0])             # sol LE
        points.append([x_te, -y, z_te])                         # sol TE (burulma z)

    edges: list[list[int]] = [
        [0, 1], [1, 2], [2, 3], [3, 4],        # gövde omurgası
        [root_le_idx, root_te_idx],            # kök kaburga
        [2, root_le_idx], [2, root_te_idx],    # kanat ↔ omurga bağlantısı
    ]
    for base in (right_start, left_start):
        lead = [base + 2 * i for i in range(len(stations) - 1)]
        trail = [base + 2 * i + 1 for i in range(len(stations) - 1)]
        edges.append([root_le_idx, lead[0]])
        edges.append([root_te_idx, trail[0]])
        edges.extend([lead[i], lead[i + 1]] for i in range(len(lead) - 1))
        edges.extend([trail[i], trail[i + 1]] for i in range(len(trail) - 1))
        edges.extend([lead[i], trail[i]] for i in range(len(lead)))

    # Yatay kuyruk (çizim kabuğu): kök kordu + ±uyç üçgeni.
    h_chord = _HSTAB_CHORD_FRACTION * mean_chord
    h_le_x = tail_end_x + 1.35 * h_chord
    h_te_x = tail_end_x + 0.35 * h_chord
    h_tip_x = h_le_x - 0.50 * h_chord
    h_half_span = _HSTAB_HALF_SPAN_FRACTION * span
    h_le_idx, h_te_idx, h_left_idx, h_right_idx = (
        len(points),
        len(points) + 1,
        len(points) + 2,
        len(points) + 3,
    )
    points.append([h_le_x, 0.0, tail_z])                        # 23 kök hücum
    points.append([h_te_x, 0.0, tail_z])                        # 24 kök firar
    points.append([h_tip_x, -h_half_span, tail_z])              # 25 sol uyç
    points.append([h_tip_x, h_half_span, tail_z])               # 26 sağ uyç
    edges.append([h_le_idx, h_te_idx])
    edges.append([h_le_idx, h_left_idx])
    edges.append([h_te_idx, h_left_idx])
    edges.append([h_le_idx, h_right_idx])
    edges.append([h_te_idx, h_right_idx])

    # Dikey kuyruk (fin): tek tepe düğümü, omurga kuyruğuna bağlanır.
    fin_height = _FIN_HEIGHT_PER_LENGTH * length
    fin_idx = len(points)
    points.append([tail_end_x + 1.0 * h_chord, 0.0, tail_z + fin_height])  # 27
    edges.append([3, fin_idx])
    edges.append([4, fin_idx])

    if morph_block is None:
        planform_text = "yalın dikdörtgen (analyze_wing._build_airplane ile birebir VLM temsili)"
        wing_note = (
            "istasyonlar yarı-açıklıkta (VLM symmetric kanat); sol kanat y işareti "
            "aynadır; taper/burulma bugünkü A2 VLM modelinde yoktur (1.0 / 0.0)"
        )
    else:
        planform_text = (
            f"morph_genes: taper {_r6(taper)} (uç/kök kord), uç burulma "
            f"{_r6(tip_twist_deg)}° (layout_from_geometry ile aynı yerleşim)"
        )
        wing_note = (
            "istasyonlar yarı-açıklıkta; kord taper ile daralır "
            "(c_root=2(S/b)/(1+taper), alan korunur) ve firar kenarı uç burulması "
            "kadar x–z düzleminde LE etrafında döner (negatif = washout, TE yukarı); "
            "kamber/kalınlık airfoil adı + meta.morph_genes'te raporlanır, "
            "tel kafes topolojisi (28 düğüm / 38 segment) sabittir"
        )
    if morph_block is None:
        station_rows = [{key: _r6(station[key]) for key in station} for station in stations]
    else:
        # Morph'lu istasyonda firar kenarı dönmüş konumuyla raporlanır (z_te_m ek).
        station_rows = []
        for station in stations:
            x_te, z_te = _station_xz(station)
            row = {key: _r6(station[key]) for key in station}
            row["x_te_m"] = _r6(x_te)
            row["z_te_m"] = _r6(z_te)
            station_rows.append(row)
    wing_block: dict[str, Any] = {
        "planform": planform_text,
        "airfoil": airfoil_tag,
        "half_span_m": _r6(half_span),
        "mean_chord_m": _r6(mean_chord),
        "sweep_deg": _r6(sweep_deg),
        "taper_ratio": _r6(taper),
        "twist_tip_deg": _r6(tip_twist_deg),
        "aspect_ratio": _r6(span * span / area),
        "tip_le_offset_m": _r6(tip_le_offset),
        "root_le_x_m": _r6(stations[0]["x_le_m"]),
        "stations": station_rows,
        "note": wing_note,
    }
    meta: dict[str, Any] = {
        "wing_span_m": _r6(span),
        "wing_area_m2": _r6(area),
        "mean_chord_m": _r6(mean_chord),
        "aspect_ratio": _r6(span * span / area),
        "sweep_deg": _r6(sweep_deg),
        "taper_ratio": _r6(taper),
        "twist_tip_deg": _r6(tip_twist_deg),
        "hstab_span_m": _r6(2.0 * h_half_span),
        "fin_height_m": _r6(fin_height),
        "fuselage_length_m": _r6(length),
        "node_count": len(points),
        "segment_count": len(edges),
    }
    if tail_volume_ratio is not None:
        meta["tail_volume_ratio"] = _r6(tail_volume_ratio)
    if morph_block is not None:
        meta["morph_genes"] = dict(morph_block)
    return (
        [[_r6(axis) for axis in node] for node in points],
        edges,
        wing_block,
        meta,
    )


def export_aircraft_mesh(
    definition: AircraftDefinition | dict[str, Any] | None = None,
    *,
    variant_xml: str | Path | None = None,
    generation: int | None = None,
    aircraft_id: str | None = None,
) -> MeshExport:
    """Sözleşme tanımından (ya da varyant XML'inden) gerçek tel kafes üretir.

    plan.md §14.1'de A2'ye ait ``aircraft_mesh.json`` halkası: kanat, VLM
    temsilinin (``designer.analyze_wing`` planformu) birebir düğüm/segment
    serileştirimidir — açıklık/alan/süpürme değiştiğinde istasyon düğümleri
    ve segment uçları gerçek ölçüyü izler (nesil arttıkça açıklık yayılır).
    Gövde omurgası ve kuyruk F-16 referans orantılı çizim kabuğudur (dürüst
    sınır; modül docstring'i). ``points``/``edges`` birincil anahtarlardır
    (``timelapse/build.py`` panel1 tüketimi); ``nodes``/``segments`` aynı
    verinin şema-uyum takma adlarıdır.

    Args:
        definition: ``AircraftDefinition`` ya da ``aircraft_def.schema.json``
            sözlüğü; **değiştirilmez**.
        variant_xml: ``export_f16_variant`` üretimi uçak XML dosyası;
            ``<metrics>``'ten wingspan/wingarea(/chord) okunur. ``definition``
            ile aynı anda verilemez. XML süpürme/nesil/kimlik taşımaz:
            süpürme Gen 0 çapasından okunur ve ``provenance.sweep_source``
            ile raporlanır; ``generation`` varsayılanı 0,
            ``aircraft_id`` varsayılanı dosya adı köküdür.
        generation: XML girişinde nesil numarası zorunlu kılınmasını gevşeten
            açık geçiş (``None`` → 0).
        aircraft_id: XML girişinde kimlik açık geçişi (``None`` → dosya kökü).

    Returns:
        ``MeshExport``: payload'da tam şema + ``sha256`` içerik imzası.

    Raises:
        TypeError: ``definition`` tanım/sözlük değilse ya da ne tanım ne XML
            verildiyse.
        ValueError: Hem tanım hem XML verilmişse; XML alanları eksik/bozuksa.
        FileNotFoundError: XML dosyası yoksa.
    """
    if definition is not None and variant_xml is not None:
        raise ValueError(
            "definition ve variant_xml aynı anda verilemez; tek kaynak seçin"
        )
    taper = 1.0
    tip_twist_deg = 0.0
    morph_block: dict[str, Any] | None = None
    airfoil_tag = AIRFOIL_NAME
    if definition is not None:
        defn = _as_definition(definition, "definition")
        geometry = defn.geometry
        span = float(geometry.wingspan_m)
        area = float(geometry.wing_area_m2)
        sweep_deg = float(geometry.sweep_deg)
        tail_volume_ratio: float | None = float(geometry.tail_volume_ratio)
        resolved_generation = defn.generation if generation is None else int(generation)
        resolved_id = defn.aircraft_id if aircraft_id is None else str(aircraft_id)
        provenance: dict[str, Any] = {
            "generator": "airframe.mesh_export",
            "input": "definition",
            "representation": (
                "gerçek VLM planform temsili (designer.analyze_wing ile birebir): "
                "yalın dikdörtgen kanat, NACA0012, kök y=0 / uç y=b/2, uç LE "
                "ötelemesi tan(sweep)·b/2; gövde omurgası F-16 referans orantılı "
                "çizim kabuğu (VLM gövdeyi modellemez)"
            ),
            "vlm_solver_run": False,
            "sweep_source": "sözleşme geometry.sweep_deg",
            "station_fractions": list(STATION_FRACTIONS),
        }
        if defn.morph_genes is not None:
            # Tembel import: morph_genes yoksa mesh yolu numpy'ye dokunmaz.
            from .morphology import MorphGenes, airfoil_name, genes_to_plain

            genes = MorphGenes(**defn.morph_genes)
            taper = float(genes.taper)
            tip_twist_deg = float(genes.tip_twist_deg)
            name = airfoil_name(genes.camber, genes.camber_pos, genes.thickness)
            airfoil_tag = name.replace(" ", "").lower()
            morph_block = {
                key: _r6(value) for key, value in genes_to_plain(genes).items()
            }
            provenance["representation"] = (
                "gerçek VLM planform temsili (designer.analyze_wing + "
                "morphology.layout_from_geometry): "
                f"taper={_r6(taper)}, uç burulma={_r6(tip_twist_deg)}°, "
                f"profil={name}; kök y=0 / uç y=b/2, uç LE ötelemesi "
                "tan(sweep)·b/2, uç firar kenarı burulma açısı kadar döner; "
                "gövde omurgası F-16 referans orantılı çizim kabuğu "
                "(VLM gövdeyi modellemez)"
            )
            provenance["morph_genes_applied"] = True
    elif variant_xml is not None:
        measures = _geometry_from_variant_xml(variant_xml)
        span = float(measures["wingspan_m"])
        area = float(measures["wing_area_m2"])
        sweep_deg = float(measures["sweep_deg"])
        tail_volume_ratio = None
        resolved_generation = 0 if generation is None else int(generation)
        resolved_id = str(aircraft_id) if aircraft_id is not None else Path(
            str(variant_xml)
        ).stem
        provenance = {
            "generator": "airframe.mesh_export",
            "input": "variant_xml",
            "xml_file": measures["xml_file"],
            "representation": (
                "gerçek VLM planform temsili (designer.analyze_wing ile birebir); "
                "ölçüler varyant XML <metrics>'ten okundu"
            ),
            "vlm_solver_run": False,
            "sweep_source": measures["sweep_source"],
            "station_fractions": list(STATION_FRACTIONS),
        }
    else:
        raise TypeError(
            "export_aircraft_mesh: definition ya da variant_xml verilmeli "
            "(export_aircraft_mesh(definition) | export_aircraft_mesh(variant_xml=...))"
        )

    points, edges, wing_block, meta = _wireframe(
        span,
        area,
        sweep_deg,
        tail_volume_ratio,
        taper=taper,
        tip_twist_deg=tip_twist_deg,
        morph_block=morph_block,
        airfoil_tag=airfoil_tag,
    )
    payload: dict[str, Any] = {
        "generation": resolved_generation,
        "aircraft_id": resolved_id,
        "source": SOURCE_TAG,
        "units": "m",
        "wing_span_m": _r6(span),
        "wing_area_m2": _r6(area),
        "points": points,
        "edges": edges,
        "nodes": points,      # şema-uyum: run0 yer tutucu alan adı
        "segments": edges,    # şema-uyum: A8/A9 segment adı
        "meta": meta,
        "wing": wing_block,
        "provenance": provenance,
    }
    if tail_volume_ratio is not None:
        payload["tail_volume_ratio"] = _r6(tail_volume_ratio)
    payload["sha256"] = _canonical_sha256(payload)
    return MeshExport(
        generation=resolved_generation, aircraft_id=resolved_id, payload=payload
    )
