"""W5 — 3B gövde morfolojisi: gerçek AeroSandbox geometrisi, yoğun yüzey ağı, VLM ve NeuralFoil.

Bu modül, evrim timelapse'inin 3B morfoloji görünümünü "tel kafes çizim
kabuğu"ndan **gerçek geometri + gerçek aerodinamik** katmanına taşır (W5):

* **Yerleşim** (``layout_from_geometry``): sözleşme alanları (``wingspan_m``,
  ``wing_area_m2``, ``sweep_deg``, ``tail_volume_ratio``, ``cg_fraction``) +
  **morfoloji genleri** (kanat profili NACA 4-haneli ``m, p, t``; ``taper``;
  ``tip_twist_deg``) → F-16 sınıfı **sabit 15,03 m referans gövde**, gerçek
  hava profili kesitli kanat, kuyruk hacmi oranından boyutlanan yatay kuyruk
  (``S_h = V_H·S·MAC / l_h``) ve dikey kuyruk. Gövde uzunluğu açıklığa göre
  ÖLÇEKLENMEZ (W4 mesh_export'un aksine): açıklık büyüdüğünde gövde aynı kalır,
  kanat gerçekten yayılır.
* **Yoğun yüzey ağı** (``tessellate``): kanat, NACA 4-haneli koordinatlarla
  istasyon istasyon süpürülür; gövde süper-elips halkalar + kanopi + lüle ile
  örülür. Çıktı dörtgen (quad) ızgarası + bölge etiketleri (``wing``,
  ``wing_cs``, ``hstab``, ``hstab_cs``, ``fin``, ``fin_cs``, ``fuselage``,
  ``canopy``, ``nozzle``) ve sabit topoloji (her nesilde aynı düğüm/dörtgen
  sayısı → HTML'de yumuşak 3B morf).
* **VLM çözümü** (``analyze_vlm``): AeroSandbox ``VortexLatticeMethod`` taşıyıcı
  yüzeylerde (kanat + yatay/dikey kuyruk) koşar, hedef ``CL`` için trim hücum
  açısı sekantla bulunur; panel kuvvetlerinden ``ΔCp = F_n/(q·A)`` çıkar.
  Akış çizgileri ``calculate_streamlines`` ile gerçek VLM hız alanından gelir.
* **Profil analizi** (``airfoil_eval``): NeuralFoil (``Airfoil.
  get_aero_from_neuralfoil``) ile hedef ``CL``'de L/D, trim açısı ve CD.
* **Nesil başına optimizasyon** (``optimize_airfoil_round``,
  ``optimize_planform_round``): her evrim turu önceki neslin genlerinden
  başlayıp **güven kutusu** içinde sınırlı bir tur atar — airfoil: Nelder-Mead
  (m, p, t); planform: Powell (taper, tip burulma) + VLM trim CDi + eğilme
  malzeme indeksi cezası ``J = CDi + μ·bend_index(taper)``. Gen 0 = taban
  genler (NACA 0012, dikdörtgen, burulma yok); gen N = gen N−1'in genleri
  üzerine bir tur.
* **Nesil sürücüsü** (``evolve_morphology_series``): sıralı nesil tanımları
  (gerçek koşum ``aircraft_mesh.json`` / ``aircraft_def.json`` izlerinden
  okunur, ``collect_generation_specs``) → nesil başına ``morph_gNNN.json``
  sidecar'ı (snapshot paketine ve manifest hash'ine DOKUNMAZ).

**Dürüst sınırlar:** VLM taşıyıcı yüzey yöntemidir — gövde/kanopi/lüle VLM'e
girmez (ΔCp yalnız kanat/kuyruk dörtgenlerinde renklenir); ΔCp panel yüküdür
(yüzey basınç dağılımı değil, ``F_n/(q·A)``); yatay kuyruk boyu ampirik
``l_h`` yaklaşığıyla çözülür; lüle/kanopi/gövde kesit oranları F-16 referans
çizim oranlarıdır (fizik iddiası değil). Determinizm: aynı girdi → aynı
baytlar (tüm floatlar sabit ondalığa yuvarlanır, rastgelelik yoktur).

Sahiplik: A2 (plan.md §14.1) — yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from .definition import AircraftDefinition

__all__ = [
    "AIRCRAFT_DEF_FILENAME",
    "AIRFOIL_BOUNDS",
    "BASE_GENES",
    "BEND_PENALTY_MU",
    "CL_TARGET",
    "FUSELAGE_LENGTH_M",
    "LIFTING_GROUPS",
    "MORPH_GENE_KEYS",
    "MORPH_PROPOSALS",
    "MORPH_PROPOSAL_CYCLE",
    "MORPH_SCHEMA",
    "MORPH_STEP_METHOD",
    "PLANFORM_BOUNDS",
    "V2_MORPH_PROPOSAL_CYCLE",
    "MorphGenes",
    "MorphologyReport",
    "PlanformLayout",
    "airfoil_eval",
    "airfoil_name",
    "airfoil_polar_summary",
    "analyze_vlm",
    "bend_index",
    "build_asb_airplane",
    "collect_generation_specs",
    "evolve_morphology_series",
    "genes_to_plain",
    "layout_from_geometry",
    "map_panel_cp_to_quads",
    "morph_aero_effects",
    "morph_proposal_for_round",
    "morph_proposal_for_round_v2",
    "morph_step",
    "naca4_coordinates",
    "optimize_airfoil_round",
    "optimize_planform_round",
    "tessellate",
    "wing_planform_metrics",
    "write_morphology_series",
]

MORPH_SCHEMA: str = "w5_morphology/1"
#: Sidecar JSON şema etiketi (``morph_gNNN.json``).

FUSELAGE_LENGTH_M: float = 15.03
#: F-16 sınıfı referans gövde uzunluğu (sabit; açıklığa göre ölçeklenmez).

AIRCRAFT_DEF_FILENAME: str = "aircraft_def.json"
#: ``orchestrator.run0`` run dizinine yazdığı tanım izi (cg/kontrol yüzeyi için).

CL_TARGET: float = 0.35
#: Trim hedefi taşıma katsayısı (seyir; VLM ve NeuralFoil aynı hedefte ölçülür).

RE_REF: float = 8.0e6
#: NeuralFoil referans Reynolds sayısı (kök kord ~3 m, ~100 m/s deniz seviyesi).

MACH_REF: float = 0.3
#: NeuralFoil referans Mach sayısı (~100 m/s, ISA deniz seviyesi).

VELOCITY_REF: float = 100.0
#: VLM referans hızı (m/s, ISA deniz seviyesi).

# --- kanat yerleşimi / sabit geometri oranları --------------------------------

_WING_ROOT_LE_FRACTION: float = 0.34
#: Kanat kök ön-kenarı gövde boyununun %34'ünde (F-16 oranı).

WING_DIHEDRAL_DEG: float = 2.0
#: Kanat dihedral açısı (sabit tasarım sabiti; optimize edilmez).

_WING_SPAN_STATIONS: tuple[float, ...] = (0.0, 0.13, 0.26, 0.40, 0.54, 0.67, 0.79, 0.90, 1.0)
#: Kanat yarı-açıklık istasyon kesirleri (9 istasyon → 8 hücre; uca sıklaşır).

_WING_CS_X_MIN: float = 0.70
_WING_CS_SPAN_MIN: float = 0.42
#: Flaperon bölgesi: kord kesri ≥ 0.70 ve açıklık istasyonu ≥ 0.42 (dış kanat).

_HSTAB_SPAN_FRACTION: float = 0.56
_HSTAB_TAPER: float = 0.55
_HSTAB_SWEEP_DEG: float = 30.0
_HSTAB_AREA_REF_FRACTION: float = 0.26
_HSTAB_VOLUME_REF: float = 0.72
_HSTAB_TAIL_END_FRACTION: float = 0.985
_HSTAB_CS_X_MIN: float = 0.68
_HSTAB_STATIONS: tuple[float, ...] = (0.0, 0.25, 0.50, 0.75, 1.0)
#: Yatay kuyruk: açıklık 0.56·b, taper 0.55, süpürme 30°; alan normalize kuyruk
#: hacmi oranından ``S_h = 0.26·S·(V_H/0.72)`` (0.72 = F-16 sınıfı referans,
#: kanat alanının %26'sı); uç firar kenarı ``0.985·L``'ye oturtulur.

_FIN_HEIGHT_FRACTION: float = 0.185
_FIN_ROOT_CHORD_FRACTION: float = 0.20
_FIN_TAPER: float = 0.42
_FIN_LE_FRACTION: float = 0.77
_FIN_Z_ROOT: float = 0.36
_FIN_TE_MARGIN_FRACTION: float = 0.02
_FIN_CS_X_MIN: float = 0.62
_FIN_CS_SPAN_MIN: float = 0.20
_FIN_STATIONS: tuple[float, ...] = (0.0, 0.33, 0.67, 1.0)
#: Dikey kuyruk: yükseklik 0.185·L, kök kord 0.20·L, taper 0.42, kök LE 0.77·L.

# --- profil nokta sayıları (sabit topoloji) -----------------------------------

NACA_SIDE_POINTS: int = 13
#: Kanat profili: taraf başına 13 nokta → halka 2·13−1 = 25 nokta.

NACA_SMALL_SIDE_POINTS: int = 9
#: Kuyruk profilleri: taraf başına 9 nokta → halka 17 nokta.

# --- gövde / kanopi / lüle kesitleri (F-16 referans çizim oranları) -----------

_FUSE_S: tuple[float, ...] = (
    0.00, 0.02, 0.06, 0.11, 0.17, 0.23, 0.29, 0.35, 0.42,
    0.50, 0.58, 0.66, 0.74, 0.82, 0.89, 0.95, 1.00,
)
_FUSE_HW: tuple[float, ...] = (
    0.03, 0.12, 0.26, 0.40, 0.52, 0.60, 0.66, 0.70, 0.72,
    0.70, 0.66, 0.60, 0.54, 0.48, 0.44, 0.41, 0.39,
)
_FUSE_HH: tuple[float, ...] = (
    0.04, 0.16, 0.34, 0.52, 0.66, 0.74, 0.78, 0.80, 0.79,
    0.76, 0.70, 0.64, 0.57, 0.51, 0.47, 0.44, 0.42,
)
_FUSE_EXP: tuple[float, ...] = (
    2.0, 2.0, 2.0, 2.1, 2.3, 2.4, 2.3, 2.2, 2.1,
    2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0,
)
_FUSE_RING_POINTS: int = 14
_CANOPY_S: tuple[float, ...] = (0.150, 0.190, 0.235, 0.285, 0.340, 0.400)
_CANOPY_ARC_POINTS: int = 7
_NOZZLE_X_LEN: float = 0.35
_NOZZLE_DEPTH: float = 0.20

# --- JSON yuvarlama basamakları ------------------------------------------------

_D_VERT: int = 3
_D_CP: int = 3
_D_AERO: int = 5


def _r(value: float, digits: int) -> float:
    """Floatı ``digits`` ondalığa yuvarlar, ``-0.0`` → ``0.0`` normalize eder."""
    rounded = round(float(value), digits)
    return 0.0 if rounded == 0.0 else rounded


def _canonical_sha256(payload: dict[str, Any]) -> str:
    """``sha256`` anahtarı hariç kanonik JSON özeti (mesh_export disiplini)."""
    body = {k: v for k, v in payload.items() if k != "sha256"}
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# =============================================================================
# 1) Morfoloji genleri ve NACA 4-haneli koordinatlar
# =============================================================================


@dataclass(frozen=True, slots=True)
class MorphGenes:
    """Morfoloji genleri — sözleşme dışı ama gerçek uçağı şekillendiren serbest değişkenler.

    Attributes:
        camber: NACA 4-haneli maksimum kamber oranı ``m`` (kord kesri).
        camber_pos: Maksimum kamber konumu ``p`` (kord kesri).
        thickness: Maksimum kalınlık oranı ``t`` (kord kesri).
        taper: Uç/kök kord oranı ``λ`` (1.0 = dikdörtgen).
        tip_twist_deg: Uç kesit burulması (derece; negatif = washout, LE aşağı).
    """

    camber: float = 0.0
    camber_pos: float = 0.4
    thickness: float = 0.12
    taper: float = 1.0
    tip_twist_deg: float = 0.0

    def __post_init__(self) -> None:
        if not 0.0 <= self.camber <= 0.09:
            raise ValueError(f"camber [0, 0.09] dışında: {self.camber}")
        if not 0.20 <= self.camber_pos <= 0.60:
            raise ValueError(f"camber_pos [0.20, 0.60] dışında: {self.camber_pos}")
        if not 0.05 <= self.thickness <= 0.20:
            raise ValueError(f"thickness [0.05, 0.20] dışında: {self.thickness}")
        if not 0.25 <= self.taper <= 1.0:
            raise ValueError(f"taper [0.25, 1.0] dışında: {self.taper}")
        if not -10.0 <= self.tip_twist_deg <= 5.0:
            raise ValueError(f"tip_twist_deg [-10, 5] dışında: {self.tip_twist_deg}")

    @property
    def airfoil_name(self) -> str:
        """İnsan-okur NACA adı (ör. ``NACA 2412``; m=0 → ``NACA 0012``)."""
        return airfoil_name(self.camber, self.camber_pos, self.thickness)

    def to_dict(self) -> dict[str, Any]:
        """JSON/HTML için sözlük (ad + yuvarlanmış sayısal genler)."""
        return {
            "airfoil": {
                "name": self.airfoil_name,
                "m": _r(self.camber, 4),
                "p": _r(self.camber_pos, 4),
                "t": _r(self.thickness, 4),
            },
            "taper": _r(self.taper, 4),
            "tip_twist_deg": _r(self.tip_twist_deg, 3),
            "dihedral_deg": WING_DIHEDRAL_DEG,
        }


BASE_GENES: MorphGenes = MorphGenes()
#: Gen 0 taban genleri: NACA 0012, dikdörtgen kanat, burulma yok (W4 VLM temsili).

MORPH_GENE_KEYS: tuple[str, ...] = (
    "camber",
    "camber_pos",
    "thickness",
    "taper",
    "tip_twist_deg",
)
#: Kanonik morfoloji gen anahtarları (``MorphGenes`` alanları; sıra sabit).

MORPH_STEP_METHOD: str = (
    "morph_step/2 — iki yönlü kademeli koordinat inişi: airfoil NeuralFoil L/D "
    "(camber±, thickness±, camber_pos±) + planform VLM trim CDi + μ·bend_index "
    "(taper±, tip_twist±, çapraz ±); deterministik tohum sabit (rastgelelik yok)"
)

MORPH_PROPOSALS: frozenset[str] = frozenset({"auto", "planform", "airfoil"})
#: ``morph_step(..., proposal=...)`` öneri türleri: ``auto`` = tam adım (airfoil +
#: planform; varsayılan, eski davranış birebir), ``planform`` = yalnız planform
#: (taper/burulma; airfoil genleri sabit), ``airfoil`` = yalnız airfoil
#: (camber/kalınlık; planform genleri sabit).

MORPH_PROPOSAL_CYCLE: tuple[str, ...] = ("planform", "planform", "auto")
#: W9 morf öneri döngüsü (durgun tur → öneri). Gerekçe (ölçüm, ``gen0_run``
#: 8 senaryo): ``auto`` ilk adımı camber 0→0,01 (ΔCL0≈+0,12) + taper 0,9 +
#: twist −1,2° birden uygular; yalnız camber artışı uçağın süzülmesini
#: uzatıp 6/8 full → 2 failure + 6 partial ``no_touchdown_float`` yaparken
#: yalnız planform (taper 0,9 + twist −1,2°) 6/8 → **7/8 full** verir (temas
#: 744,9–761,9 sn). Sabit ``auto`` her turda camber'i zorladığı için adaylar
#: %100 kalıyordu; döngü planformu öne alır, ``auto`` her 3 turda bir keşif
#: olarak kalır (durgun tur 0/1 → planform, 2 → auto, 3/4 → planform, ...).

V2_MORPH_PROPOSAL_CYCLE: tuple[str, str, str, str] = (
    "planform",
    "airfoil",
    "topology",
    "auto",
)
#: W11 genom v2 (``topology`` bloklu tanım) morf öneri döngüsü: durgun tur
#: 0 → planform, 1 → airfoil, 2 → topology (``families.next_family`` ile aile
#: değişimi), 3 → auto; 4 turda bir tekrarlar. Legacy döngü
#: (``MORPH_PROPOSAL_CYCLE``) değişmedi.


def morph_proposal_for_round(round_index: int) -> str:
    """Durgun tur indeksinden deterministik morf önerisini seçer (W9).

    ``round_index`` negatif olmayan tam sayıdır (tam sayı olmayan/bool →
    ``ValueError``); öneri ``MORPH_PROPOSAL_CYCLE[round_index % 3]``.
    """
    if isinstance(round_index, bool) or not isinstance(round_index, int):
        raise TypeError(f"morph_proposal_for_round: tam sayı olmalı: {round_index!r}")
    if round_index < 0:
        raise ValueError(f"morph_proposal_for_round: negatif olamaz: {round_index}")
    return MORPH_PROPOSAL_CYCLE[round_index % len(MORPH_PROPOSAL_CYCLE)]


def morph_proposal_for_round_v2(round_index: int) -> str:
    """Genom v2 tanımlar için deterministik morf önerisini seçer (W11).

    Öneri ``V2_MORPH_PROPOSAL_CYCLE[round_index % 4]``: (planform, airfoil,
    topology, auto). Tam sayı olmayan/bool → ``TypeError``; negatif indeks
    Python modulo semantiğiyle döner (``-1 → "auto"``, ``-2 → "topology"``).
    """
    if isinstance(round_index, bool) or not isinstance(round_index, int):
        raise TypeError(
            f"morph_proposal_for_round_v2: tam sayı olmalı: {round_index!r}"
        )
    return V2_MORPH_PROPOSAL_CYCLE[round_index % len(V2_MORPH_PROPOSAL_CYCLE)]


def genes_to_plain(genes: MorphGenes) -> dict[str, float]:
    """``MorphGenes`` → kanonik 5-gen düz sözlüğü (``AircraftDefinition.morph_genes`` biçimi)."""
    return {key: float(getattr(genes, key)) for key in MORPH_GENE_KEYS}

AIRFOIL_BOUNDS: dict[str, tuple[float, float]] = {
    "m": (0.0, 0.08),
    "p": (0.20, 0.60),
    "t": (0.06, 0.16),
}
#: Airfoil optimizasyonu güven kutusu: (m, p, t) alt/üst sınırları (W10: geniş
#: kutular — m 0–0.08, p 0.20–0.60, t 0.06–0.16; ``MorphGenes`` sınırları içinde).

PLANFORM_BOUNDS: dict[str, tuple[float, float]] = {
    "taper": (0.30, 1.0),
    "tip_twist_deg": (-6.0, 2.0),
}
#: Planform optimizasyonu güven kutusu: taper ve uç burulma sınırları (W10:
#: taper 0.30–1.0, burulma −6…+2°; ``MorphGenes`` sınırları içinde).

PLANFORM_ROUND_STEP: dict[str, float] = {"taper": 0.10, "tip_twist_deg": 1.2}
#: Tur başına güven yarıçapı: her nesil taper'i en çok ±0.10, burulmayı ±1.2°
#: oynatabilir (kutu içinde kalarak) — morfoloji nesil nesil birikir.

BEND_PENALTY_MU: float = 0.0013
#: Planform amaç fonksiyonundaki eğilme malzeme cezası katsayısı (μ):
#: μ≈0.0013 ile J = CDi + μ·bend_index iç optimumu taper ≈0.70, burulma ≈−3.5°
#: çevresine çeker (dikdörtgen gen 0: J=0.0114 → ABD: 0.0106 mertebesi).


def naca4_coordinates(m: float, p: float, t: float, n: int = NACA_SIDE_POINTS) -> np.ndarray:
    """NACA 4-haneli kapalı-firar profili; halka sırası: üst TE→LE, alt LE→TE.

    Cosine dağılımlı ``n`` nokta üst yüzey (TE→LE) + ``n−1`` nokta alt yüzey
    (LE sonrası→TE) = ``2n−1`` nokta. Dönüş: ``(2n−1, 2)`` ``[x/c, z/c]``.
    """
    beta = np.linspace(0.0, math.pi, n)
    x = 0.5 * (1.0 - np.cos(beta))
    yt = 5.0 * t * (
        0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4
    )
    yt[-1] = 0.0
    if m > 0.0 and p > 0.0:
        yc = np.where(
            x < p,
            m / p**2 * (2.0 * p * x - x**2),
            m / (1.0 - p) ** 2 * ((1.0 - 2.0 * p) + 2.0 * p * x - x**2),
        )
        dyc = np.where(
            x < p,
            2.0 * m / p**2 * (p - x),
            2.0 * m / (1.0 - p) ** 2 * (p - x),
        )
    else:
        yc = np.zeros_like(x)
        dyc = np.zeros_like(x)
    theta = np.arctan(dyc)
    xu, yu = x - yt * np.sin(theta), yc + yt * np.cos(theta)
    xl, yl = x + yt * np.sin(theta), yc - yt * np.cos(theta)
    upper = np.column_stack([xu[::-1], yu[::-1]])
    lower = np.column_stack([xl[1:], yl[1:]])
    return np.vstack([upper, lower])


def airfoil_name(m: float, p: float, t: float) -> str:
    """NACA 4-haneli adlandırma (ör. ``NACA 2412``; m=0 → ``NACA 0012``)."""
    if m <= 0.0005:
        return f"NACA 00{round(t * 100.0):02d}"
    return f"NACA {round(m * 100.0)}{round(p * 10.0)}{round(t * 100.0):02d}"


# =============================================================================
# 2) Yerleşim: sözleşme geometrisi + genler → gerçek uçak ölçüleri
# =============================================================================


@dataclass(frozen=True, slots=True)
class PlanformLayout:
    """Bir neslin gerçek uçak yerleşimi (tüm ölçüler metre / derece).

    Koordinatlar AeroSandbox yönüngesi: ``x`` burundan kuyruğa (+), ``y`` sağ
    kanat (+), ``z`` yukarı (+). Gövde ``x ∈ [0, L]``; kanat kök yakası ``z=0``.
    """

    span_m: float
    area_m2: float
    sweep_deg: float
    tail_volume_ratio: float
    cg_fraction: float
    control_surface_scale: float
    taper: float
    tip_twist_deg: float
    root_chord_m: float
    tip_chord_m: float
    mac_m: float
    y_mac_m: float
    x_wing_le_m: float
    x_cg_m: float
    aspect_ratio: float
    fuselage_length_m: float
    hstab_span_m: float
    hstab_area_m2: float
    hstab_root_chord_m: float
    hstab_tip_chord_m: float
    x_hstab_le_m: float
    fin_height_m: float
    fin_root_chord_m: float
    fin_tip_chord_m: float
    x_fin_le_m: float
    fin_sweep_deg: float
    z_fin_root_m: float

    def to_dict(self) -> dict[str, float]:
        """Yuvarlanmış sözlük (JSON/HTML)."""
        keys = (
            "span_m",
            "area_m2",
            "sweep_deg",
            "tail_volume_ratio",
            "cg_fraction",
            "control_surface_scale",
            "taper",
            "tip_twist_deg",
            "root_chord_m",
            "tip_chord_m",
            "mac_m",
            "y_mac_m",
            "x_wing_le_m",
            "x_cg_m",
            "aspect_ratio",
            "fuselage_length_m",
            "hstab_span_m",
            "hstab_area_m2",
            "hstab_root_chord_m",
            "hstab_tip_chord_m",
            "x_hstab_le_m",
            "fin_height_m",
            "fin_root_chord_m",
            "fin_tip_chord_m",
            "x_fin_le_m",
            "fin_sweep_deg",
            "z_fin_root_m",
        )
        return {key: _r(getattr(self, key), 4) for key in keys}


def _geometry_mapping(geometry: Any) -> dict[str, float]:
    """``AircraftDefinition`` / ``{"geometry": {...}}`` / düz sözlüğü alanlara indirger."""
    if hasattr(geometry, "geometry"):
        geometry = geometry.geometry
    if not isinstance(geometry, dict):
        geometry = {
            name: getattr(geometry, name)
            for name in (
                "wingspan_m",
                "wing_area_m2",
                "sweep_deg",
                "tail_volume_ratio",
                "cg_fraction",
                "control_surface_scale",
            )
        }
    nested = geometry.get("geometry") if isinstance(geometry.get("geometry"), dict) else geometry
    values: dict[str, float] = {}
    defaults = {"cg_fraction": 0.31, "control_surface_scale": 1.0}
    for name in (
        "wingspan_m",
        "wing_area_m2",
        "sweep_deg",
        "tail_volume_ratio",
        "gear_height_m",
        "cg_fraction",
        "control_surface_scale",
    ):
        raw = nested.get(name, defaults.get(name))
        if raw is None:
            raw = defaults.get(name)
        if raw is None:
            continue
        values[name] = float(raw)
    return values


def layout_from_geometry(geometry: Any, genes: MorphGenes) -> PlanformLayout:
    """Sözleşme geometrisi + genlerden gerçek uçak yerleşimini çözer.

    Kanat: ``c_root = 2S/(b(1+λ))``, ``c_tip = λ·c_root``, ``MAC = (2/3)c_r
    (1+λ+λ²)/(1+λ)``, ``y_MAC = (b/6)(1+2λ)/(1+λ)``; kök LE ``0.34·L``,
    uç LE ``+tan(sweep)·b/2``. Yatay kuyruk alanı normalize kuyruk hacmi
    oranından ``S_h = 0.26·S·(V_H/0.72)`` (V_H=0.72 → F-16 sınıfı %26 referans;
    uç firar kenarı ``0.985·L``'ye oturur). Gövde uzunluğu ve gövde/kanopi/
    lüle oranları F-16 referans çizim oranlarıdır (sabit); VLM yalnız taşıyıcı
    yüzeyleri (kanat, yatay/dikey kuyruk) modeller.
    """
    g = _geometry_mapping(geometry)
    span = g["wingspan_m"]
    area = g["wing_area_m2"]
    sweep = g["sweep_deg"]
    tail_v = g["tail_volume_ratio"]
    cg_fraction = g.get("cg_fraction", 0.31)
    cs_scale = g.get("control_surface_scale", 1.0)
    if span <= 0 or area <= 0:
        raise ValueError(f"wingspan/area pozitif olmalı: {span}, {area}")
    length = FUSELAGE_LENGTH_M
    taper = genes.taper
    root_chord = 2.0 * area / (span * (1.0 + taper))
    tip_chord = root_chord * taper
    mac = (2.0 / 3.0) * root_chord * (1.0 + taper + taper**2) / (1.0 + taper)
    y_mac = (span / 6.0) * (1.0 + 2.0 * taper) / (1.0 + taper)
    x_wing_le = _WING_ROOT_LE_FRACTION * length
    tan_sweep = math.tan(math.radians(sweep))
    x_cg = x_wing_le + tan_sweep * y_mac + cg_fraction * mac

    # Yatay kuyruk: normalize kuyruk hacmi oranı → alan; uç TE 0.985·L'ye oturur.
    h_span = _HSTAB_SPAN_FRACTION * span
    tan_hs = math.tan(math.radians(_HSTAB_SWEEP_DEG))
    h_area = _HSTAB_AREA_REF_FRACTION * area * (tail_v / _HSTAB_VOLUME_REF)
    h_area = min(max(h_area, 0.03 * area), 0.45 * area)
    h_root = 2.0 * h_area / (h_span * (1.0 + _HSTAB_TAPER))
    h_tip = h_root * _HSTAB_TAPER
    x_h_le = length * _HSTAB_TAIL_END_FRACTION - tan_hs * (h_span / 2.0) - h_tip

    fin_height = _FIN_HEIGHT_FRACTION * length
    fin_root = _FIN_ROOT_CHORD_FRACTION * length
    fin_tip = fin_root * _FIN_TAPER
    x_fin_le = _FIN_LE_FRACTION * length
    x_fin_tip_le = length * (1.0 - _FIN_TE_MARGIN_FRACTION) - fin_tip
    fin_sweep = math.degrees(math.atan2(x_fin_tip_le - x_fin_le, fin_height))
    return PlanformLayout(
        span_m=span,
        area_m2=area,
        sweep_deg=sweep,
        tail_volume_ratio=tail_v,
        cg_fraction=cg_fraction,
        control_surface_scale=cs_scale,
        taper=taper,
        tip_twist_deg=genes.tip_twist_deg,
        root_chord_m=root_chord,
        tip_chord_m=tip_chord,
        mac_m=mac,
        y_mac_m=y_mac,
        x_wing_le_m=x_wing_le,
        x_cg_m=x_cg,
        aspect_ratio=span * span / area,
        fuselage_length_m=length,
        hstab_span_m=h_span,
        hstab_area_m2=h_area,
        hstab_root_chord_m=h_root,
        hstab_tip_chord_m=h_tip,
        x_hstab_le_m=x_h_le,
        fin_height_m=fin_height,
        fin_root_chord_m=fin_root,
        fin_tip_chord_m=fin_tip,
        x_fin_le_m=x_fin_le,
        fin_sweep_deg=fin_sweep,
        z_fin_root_m=_FIN_Z_ROOT,
    )


def _interp_station(table_s: tuple[float, ...], table: tuple[float, ...], s: float) -> float:
    """Gövde kesit tablosunda doğrusal ara değer (``s`` gövde kesri)."""
    if s <= table_s[0]:
        return table[0]
    if s >= table_s[-1]:
        return table[-1]
    for i in range(len(table_s) - 1):
        if table_s[i] <= s <= table_s[i + 1]:
            frac = (s - table_s[i]) / (table_s[i + 1] - table_s[i])
            return table[i] + frac * (table[i + 1] - table[i])
    return table[-1]


def _fuse_top_at(s: float, y_abs: float) -> float:
    """Gövde üst yüzeyinin ``s`` kesitinde ``|y|`` noktasındaki ``z`` yüksekliği."""
    hw = _interp_station(_FUSE_S, _FUSE_HW, s)
    hh = _interp_station(_FUSE_S, _FUSE_HH, s)
    exp = _interp_station(_FUSE_S, _FUSE_EXP, s)
    ratio = min(abs(y_abs) / hw, 1.0) if hw > 0 else 1.0
    return hh * max(1.0 - ratio**exp, 0.0) ** (1.0 / exp)


# =============================================================================
# 3) Yoğun yüzey ağı (sabit topoloji → HTML'de yumuşak 3B morf)
# =============================================================================


class _MeshBuilder:
    """Ağ kurucu: düğüm/dörtgen/bölge listelerini sırayla biriktirir."""

    def __init__(self) -> None:
        self.verts: list[tuple[float, float, float]] = []
        self.quads: list[tuple[int, int, int, int]] = []
        self.regions: list[str] = []

    def add_vertex(self, x: float, y: float, z: float) -> int:
        self.verts.append((float(x), float(y), float(z)))
        return len(self.verts) - 1

    def add_quad(self, a: int, b: int, c: int, d: int, region: str) -> None:
        self.quads.append((int(a), int(b), int(c), int(d)))
        self.regions.append(region)


def _add_horizontal_surface(
    mb: _MeshBuilder,
    *,
    station_fracs: tuple[float, ...],
    half_span: float,
    root_chord: float,
    tip_chord: float,
    x_le_root: float,
    sweep_deg: float,
    z_root: float,
    dihedral_deg: float,
    tip_twist_deg: float,
    loop: np.ndarray,
    cs_x_min: float,
    cs_span_min: float,
    region: str,
    region_cs: str,
    region_tip: str,
) -> None:
    """Yatay taşıyıcı yüzey (kanat / yatay kuyruk): iki ayna yüzey + uç kapakları."""
    n_loop = int(loop.shape[0])
    n_side = (n_loop + 1) // 2
    cell_px = 0.5 * (loop[:-1, 0] + loop[1:, 0])
    tan_sw = math.tan(math.radians(sweep_deg))
    tan_dih = math.tan(math.radians(dihedral_deg))
    twist_rad = math.radians(tip_twist_deg)
    for side in (1.0, -1.0):
        grid: list[list[int]] = []
        for f in station_fracs:
            span_y = half_span * f
            chord = root_chord + (tip_chord - root_chord) * f
            x_le = x_le_root + tan_sw * span_y
            z_le = z_root + tan_dih * span_y
            theta = twist_rad * f
            ct, st = math.cos(theta), math.sin(theta)
            row = [
                mb.add_vertex(
                    x_le + (float(loop[j, 0]) * ct + float(loop[j, 1]) * st) * chord,
                    side * span_y,
                    z_le + (-float(loop[j, 0]) * st + float(loop[j, 1]) * ct) * chord,
                )
                for j in range(n_loop)
            ]
            grid.append(row)
        for i in range(len(station_fracs) - 1):
            f_mid = 0.5 * (station_fracs[i] + station_fracs[i + 1])
            for j in range(n_loop - 1):
                reg = (
                    region_cs
                    if (cell_px[j] >= cs_x_min and f_mid >= cs_span_min)
                    else region
                )
                if side > 0:
                    mb.add_quad(grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j], reg)
                else:
                    mb.add_quad(grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1], reg)
        tip = grid[-1]
        for i in range(n_side - 1):
            u0, u1 = tip[i], tip[i + 1]
            l1, l0 = tip[n_loop - 2 - i], tip[n_loop - 1 - i]
            if side > 0:
                mb.add_quad(u0, l0, l1, u1, region_tip)
            else:
                mb.add_quad(u0, u1, l1, l0, region_tip)


def _add_vertical_fin(
    mb: _MeshBuilder,
    layout: PlanformLayout,
    *,
    loop: np.ndarray,
    cs_x_min: float,
    cs_span_min: float,
) -> None:
    """Dikey kuyruk (fin): y ekseni kalınlık, z ekseni açıklık; sağ/sol yüz + uç."""
    n_loop = int(loop.shape[0])
    n_side = (n_loop + 1) // 2
    cell_px = 0.5 * (loop[:-1, 0] + loop[1:, 0])
    tan_sw = math.tan(math.radians(layout.fin_sweep_deg))
    grid: list[list[int]] = []
    for f in _FIN_STATIONS:
        z = layout.z_fin_root_m + layout.fin_height_m * f
        chord = layout.fin_root_chord_m + (layout.fin_tip_chord_m - layout.fin_root_chord_m) * f
        x_le = layout.x_fin_le_m + tan_sw * layout.fin_height_m * f
        grid.append(
            [
                mb.add_vertex(
                    x_le + float(loop[j, 0]) * chord,
                    float(loop[j, 1]) * chord,
                    z,
                )
                for j in range(n_loop)
            ]
        )
    for i in range(len(_FIN_STATIONS) - 1):
        f_mid = 0.5 * (_FIN_STATIONS[i] + _FIN_STATIONS[i + 1])
        for j in range(n_loop - 1):
            reg = "fin_cs" if (cell_px[j] >= cs_x_min and f_mid >= cs_span_min) else "fin"
            mb.add_quad(grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j], reg)
    tip = grid[-1]
    for i in range(n_side - 1):
        mb.add_quad(
            tip[i], tip[i + 1], tip[n_loop - 2 - i], tip[n_loop - 1 - i], "fin_tip"
        )


def _add_fuselage(mb: _MeshBuilder, length: float) -> None:
    """Gövde: 17 süper-elips halka × 14 nokta → 16×14 dörtgen."""
    rings: list[list[int]] = []
    for idx, s in enumerate(_FUSE_S):
        x = s * length
        hw, hh, exp = _FUSE_HW[idx], _FUSE_HH[idx], _FUSE_EXP[idx]
        e = 2.0 / exp
        ring: list[int] = []
        for k in range(_FUSE_RING_POINTS):
            theta = 2.0 * math.pi * k / _FUSE_RING_POINTS
            sy, cz = math.sin(theta), math.cos(theta)
            y = hw * math.copysign(abs(sy) ** e, sy) if abs(sy) > 1e-12 else 0.0
            z = hh * math.copysign(abs(cz) ** e, cz) if abs(cz) > 1e-12 else 0.0
            ring.append(mb.add_vertex(x, y, z))
        rings.append(ring)
    n = _FUSE_RING_POINTS
    for i in range(len(rings) - 1):
        for k in range(n):
            k2 = (k + 1) % n
            mb.add_quad(rings[i][k], rings[i][k2], rings[i + 1][k2], rings[i + 1][k], "fuselage")


def _add_canopy(mb: _MeshBuilder, length: float) -> None:
    """Kanopi: gövde sırtına oturan 6 istasyon × 7 yay noktası kabarcık."""
    n_arc = _CANOPY_ARC_POINTS
    rows: list[list[int]] = []
    for i, s in enumerate(_CANOPY_S):
        u = i / (len(_CANOPY_S) - 1)
        env = math.sin(math.pi * u) ** 0.75
        half_w = 0.05 + 0.34 * env
        h_c = 0.02 + 0.40 * env
        z_top = _fuse_top_at(s, 0.0) - 0.03
        z_rim = _fuse_top_at(s, half_w) - 0.02
        row: list[int] = []
        for k in range(n_arc):
            phi = -0.5 * math.pi + math.pi * k / (n_arc - 1)
            cphi = math.cos(phi)
            y = half_w * math.sin(phi)
            z = (z_top + h_c * cphi) * cphi + z_rim * (1.0 - cphi)
            row.append(mb.add_vertex(s * length, y, z))
        rows.append(row)
    for i in range(len(rows) - 1):
        for k in range(n_arc - 1):
            mb.add_quad(rows[i][k], rows[i][k + 1], rows[i + 1][k + 1], rows[i + 1][k], "canopy")


def _add_nozzle(mb: _MeshBuilder, length: float) -> None:
    """Lüle: kuyruk halkası → iç halka → egzoz diski (koyu metal)."""
    n = _FUSE_RING_POINTS
    outer: list[int] = []
    inner: list[int] = []
    for k in range(n):
        theta = 2.0 * math.pi * k / n
        sy, cz = math.sin(theta), math.cos(theta)
        outer.append(mb.add_vertex(length, 0.39 * sy, 0.42 * cz))
        inner.append(
            mb.add_vertex(length - _NOZZLE_X_LEN, 0.30 * sy, 0.32 * cz - 0.01)
        )
    center = mb.add_vertex(length - _NOZZLE_X_LEN - _NOZZLE_DEPTH, 0.0, -0.02)
    for k in range(n):
        k2 = (k + 1) % n
        mb.add_quad(outer[k], outer[k2], inner[k2], inner[k], "nozzle")
        mb.add_quad(inner[k], inner[k2], center, center, "nozzle")


def tessellate(layout: PlanformLayout, genes: MorphGenes) -> dict[str, Any]:
    """Tam uçağın yoğun dörtgen yüzey ağını kurar (sabit topoloji).

    Parça sırası sabittir: sağ kanat, sol kanat, yatay kuyruk (sağ/sol), dikey
    kuyruk, gövde, kanopi, lüle. Düğüm sayısı yalnız genlere/geometriye değil
    sabitlere bağlıdır → her nesilde aynı uzunlukta ``vertices``/``quads``/
    ``regions`` (HTML'de düğüm düğüm enterpolasyonlu 3B morf).

    Returns:
        ``{"vertices": (V,3) ndarray, "quads": (Q,4) int ndarray, "regions":
        list[str] (Q), "counts": {"vertices": V, "quads": Q}}``.
    """
    loop_main = naca4_coordinates(
        genes.camber, genes.camber_pos, genes.thickness, NACA_SIDE_POINTS
    )
    loop_small = naca4_coordinates(0.0, 0.4, 0.09, NACA_SMALL_SIDE_POINTS)
    mb = _MeshBuilder()
    _add_horizontal_surface(
        mb,
        station_fracs=_WING_SPAN_STATIONS,
        half_span=layout.span_m / 2.0,
        root_chord=layout.root_chord_m,
        tip_chord=layout.tip_chord_m,
        x_le_root=layout.x_wing_le_m,
        sweep_deg=layout.sweep_deg,
        z_root=0.0,
        dihedral_deg=WING_DIHEDRAL_DEG,
        tip_twist_deg=layout.tip_twist_deg,
        loop=loop_main,
        cs_x_min=_WING_CS_X_MIN,
        cs_span_min=_WING_CS_SPAN_MIN,
        region="wing",
        region_cs="wing_cs",
        region_tip="wing_tip",
    )
    _add_horizontal_surface(
        mb,
        station_fracs=_HSTAB_STATIONS,
        half_span=layout.hstab_span_m / 2.0,
        root_chord=layout.hstab_root_chord_m,
        tip_chord=layout.hstab_tip_chord_m,
        x_le_root=layout.x_hstab_le_m,
        sweep_deg=_HSTAB_SWEEP_DEG,
        z_root=0.0,
        dihedral_deg=0.0,
        tip_twist_deg=0.0,
        loop=loop_small,
        cs_x_min=_HSTAB_CS_X_MIN,
        cs_span_min=0.0,
        region="hstab",
        region_cs="hstab_cs",
        region_tip="hstab_tip",
    )
    _add_vertical_fin(
        mb,
        layout,
        loop=loop_small,
        cs_x_min=_FIN_CS_X_MIN,
        cs_span_min=_FIN_CS_SPAN_MIN,
    )
    _add_fuselage(mb, layout.fuselage_length_m)
    _add_canopy(mb, layout.fuselage_length_m)
    _add_nozzle(mb, layout.fuselage_length_m)
    vertices = np.asarray(mb.verts, dtype=float)
    quads = np.asarray(mb.quads, dtype=int)
    return {
        "vertices": vertices,
        "quads": quads,
        "regions": mb.regions,
        "counts": {"vertices": int(vertices.shape[0]), "quads": int(quads.shape[0])},
    }


LIFTING_GROUPS: dict[str, str] = {
    "wing": "wing",
    "wing_cs": "wing",
    "wing_tip": "wing",
    "hstab": "hstab",
    "hstab_cs": "hstab",
    "hstab_tip": "hstab",
    "fin": "fin",
    "fin_cs": "fin",
    "fin_tip": "fin",
}
#: Yoğun ağ bölgesi → VLM taşıyıcı yüzey grubu (ΔCp eşleme anahtarı).


# =============================================================================
# 4) AeroSandbox köprüsü: uçak kurulumu, VLM, ΔCp eşleme, akış çizgileri, NeuralFoil
# =============================================================================


def _ropt(value: float, digits: int) -> float | None:
    """Sonlu değilse ``None`` döndüren yuvarlama (JSON ``allow_nan=False`` uyumu)."""
    number = float(value)
    if not math.isfinite(number):
        return None
    return _r(number, digits)


def _require_aerosandbox() -> Any:
    """AeroSandbox'ı tembel import eder; yoksa Türkçe ``ImportError`` fırlatır."""
    try:
        import aerosandbox as asb
    except ImportError as exc:  # pragma: no cover — sim extra'sı kurulu venv'de test edilir
        raise ImportError(
            "W5 morfoloji analizi için aerosandbox gerekli: pip install '.[sim]'"
        ) from exc
    return asb


def _scalar(value: Any) -> float:
    """AeroSandbox çıktısındaki 0-boyutlu diziyi/floatı Python floatına çevirir."""
    return float(np.asarray(value, dtype=float).reshape(-1)[0])


def _asb_airfoil(
    m: float, p: float, t: float, *, n_side: int = NACA_SIDE_POINTS
) -> Any:
    """Genlerden AeroSandbox ``Airfoil`` üretir (gerçek NACA 4-haneli koordinatlar)."""
    asb = _require_aerosandbox()
    coords = naca4_coordinates(m, p, t, n_side)
    return asb.Airfoil(name=airfoil_name(m, p, t).replace(" ", ""), coordinates=coords)


def build_asb_airplane(
    layout: PlanformLayout,
    genes: MorphGenes,
    *,
    include_tail: bool = True,
    include_fin: bool = True,
) -> Any:
    """Yerleşim + genlerden AeroSandbox ``Airplane`` kurar (VLM taşıyıcı yüzeyleri).

    Kanat (``main_wing``, symmetric) + yatay kuyruk (``hstab``, symmetric) +
    dikey kuyruk (``vfin``, symmetric değil). Gövde/kanopi/lüle VLM'e girmez
    (VLM taşıyıcı yüzey yöntemidir; dürüst sınır — modül docstring'i).
    """
    asb = _require_aerosandbox()
    af = _asb_airfoil(genes.camber, genes.camber_pos, genes.thickness)
    af_tail = _asb_airfoil(0.0, 0.4, 0.09, n_side=NACA_SMALL_SIDE_POINTS)
    half = layout.span_m / 2.0
    tan_sw = math.tan(math.radians(layout.sweep_deg))
    tan_dih = math.tan(math.radians(WING_DIHEDRAL_DEG))
    wing = asb.Wing(
        name="main_wing",
        symmetric=True,
        xsecs=[
            asb.WingXSec(
                xyz_le=[layout.x_wing_le_m, 0.0, 0.0],
                chord=layout.root_chord_m,
                twist=0.0,
                airfoil=af,
            ),
            asb.WingXSec(
                xyz_le=[
                    layout.x_wing_le_m + tan_sw * half,
                    half,
                    tan_dih * half,
                ],
                chord=layout.tip_chord_m,
                twist=layout.tip_twist_deg,
                airfoil=af,
            ),
        ],
    )
    wings: list[Any] = [wing]
    if include_tail:
        hb = layout.hstab_span_m / 2.0
        tan_hs = math.tan(math.radians(_HSTAB_SWEEP_DEG))
        wings.append(
            asb.Wing(
                name="hstab",
                symmetric=True,
                xsecs=[
                    asb.WingXSec(
                        xyz_le=[layout.x_hstab_le_m, 0.0, 0.0],
                        chord=layout.hstab_root_chord_m,
                        twist=0.0,
                        airfoil=af_tail,
                    ),
                    asb.WingXSec(
                        xyz_le=[layout.x_hstab_le_m + tan_hs * hb, hb, 0.0],
                        chord=layout.hstab_tip_chord_m,
                        twist=0.0,
                        airfoil=af_tail,
                    ),
                ],
            )
        )
    if include_fin:
        tan_f = math.tan(math.radians(layout.fin_sweep_deg))
        wings.append(
            asb.Wing(
                name="vfin",
                symmetric=False,
                xsecs=[
                    asb.WingXSec(
                        xyz_le=[layout.x_fin_le_m, 0.0, layout.z_fin_root_m],
                        chord=layout.fin_root_chord_m,
                        twist=0.0,
                        airfoil=af_tail,
                    ),
                    asb.WingXSec(
                        xyz_le=[
                            layout.x_fin_le_m + tan_f * layout.fin_height_m,
                            0.0,
                            layout.z_fin_root_m + layout.fin_height_m,
                        ],
                        chord=layout.fin_tip_chord_m,
                        twist=0.0,
                        airfoil=af_tail,
                    ),
                ],
            )
        )
    return asb.Airplane(
        name="w5_morph",
        xyz_ref=[layout.x_cg_m, 0.0, 0.0],
        s_ref=layout.area_m2,
        c_ref=layout.mac_m,
        b_ref=layout.span_m,
        wings=wings,
    )


def _run_vlm(
    airplane: Any, alpha_deg: float, spanwise: int, chordwise: int, velocity: float
) -> tuple[Any, Any, dict[str, Any]]:
    """Tek VLM koşumu: (vlm, operating_point, sonuç sözlüğü)."""
    asb = _require_aerosandbox()
    op = asb.OperatingPoint(velocity=float(velocity), alpha=float(alpha_deg), beta=0.0)
    vlm = asb.VortexLatticeMethod(
        airplane, op, spanwise_resolution=int(spanwise), chordwise_resolution=int(chordwise)
    )
    result = vlm.run()
    return vlm, op, result


def analyze_vlm(
    layout: PlanformLayout,
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    spanwise: int = 12,
    chordwise: int = 8,
    velocity: float = VELOCITY_REF,
    with_streamlines: bool = True,
    streamline_steps: int = 44,
    streamline_length: float = 11.0,
) -> dict[str, Any]:
    """Tam taşıyıcı yüzeylerde VLM: hedef ``CL`` trim açısı, ``ΔCp`` panel yükü, akış çizgileri.

    Trim: ``CL(α)`` iki noktadan sekant (1.5° ve 6.5°), yakınsarsa bir düzeltme
    adımı. Panel basınç farkı ``ΔCp = F_n/(q·A)`` (VLM panel kuvveti normal
    bileşeni); işaret: üst yüzeyde taşıma yönünde pozitif. Dönen sözlük:

    ``CL, CDi, Cm, alpha_deg, panels, q_pa, cp_panels (P,), collocation (P,3),
    panels_by_group {wing|hstab|fin: [start, end]}, streamlines (S,3,T)|None``.
    """
    airplane = build_asb_airplane(layout, genes)
    spanwise = int(spanwise)
    chordwise = int(chordwise)
    groups = {
        "wing": [0, 2 * spanwise * chordwise],
        "hstab": [2 * spanwise * chordwise, 4 * spanwise * chordwise],
        "fin": [4 * spanwise * chordwise, 5 * spanwise * chordwise],
    }
    a1, a2 = 1.5, 6.5
    _, _, r1 = _run_vlm(airplane, a1, spanwise, chordwise, velocity)
    _, _, r2 = _run_vlm(airplane, a2, spanwise, chordwise, velocity)
    cl1, cl2 = _scalar(r1["CL"]), _scalar(r2["CL"])
    alpha = a1 + (cl_target - cl1) * (a2 - a1) / (cl2 - cl1) if abs(cl2 - cl1) > 1e-9 else 3.0
    alpha = min(max(alpha, -4.0), 14.0)
    vlm, op, res = _run_vlm(airplane, alpha, spanwise, chordwise, velocity)
    cl = _scalar(res["CL"])
    if abs(cl - cl_target) > 6e-3 and abs(_scalar(res["CL"]) - cl2) > 1e-9:
        alpha2 = a2 + (cl_target - cl2) * (alpha - a2) / (cl - cl2)
        alpha2 = min(max(alpha2, -4.0), 14.0)
        vlm_b, op_b, res_b = _run_vlm(airplane, alpha2, spanwise, chordwise, velocity)
        if abs(_scalar(res_b["CL"]) - cl_target) < abs(cl - cl_target):
            vlm, op, res, cl, alpha = vlm_b, op_b, res_b, _scalar(res_b["CL"]), alpha2
    q_pa = 0.5 * float(op.atmosphere.density()) * velocity**2
    areas = np.asarray(vlm.areas, dtype=float).reshape(-1)
    forces = np.asarray(vlm.forces_geometry, dtype=float)
    normals = np.asarray(vlm.normal_directions, dtype=float)
    cp_panels = np.sum(forces * normals, axis=1) / (q_pa * areas)
    streamlines = None
    if with_streamlines:
        half = layout.span_m / 2.0
        x_seed = layout.x_wing_le_m - 2.2
        seeds = np.asarray(
            [
                [x_seed, side * frac * half, 0.25]
                for frac in (0.22, 0.50, 0.78, 0.97)
                for side in (-1.0, 1.0)
            ],
            dtype=float,
        )
        streamlines = np.asarray(
            vlm.calculate_streamlines(
                seed_points=seeds, n_steps=int(streamline_steps), length=float(streamline_length)
            ),
            dtype=float,
        )
    return {
        "CL": cl,
        "CDi": _scalar(res["CD"]),
        "Cm": _scalar(res["Cm"]),
        "alpha_deg": float(alpha),
        "panels": int(areas.shape[0]),
        "q_pa": q_pa,
        "cp_panels": cp_panels,
        "collocation": np.asarray(vlm.collocation_points, dtype=float),
        "panels_by_group": groups,
        "streamlines": streamlines,
    }


def map_panel_cp_to_quads(mesh: dict[str, Any], vlm: dict[str, Any]) -> np.ndarray:
    """VLM panel ``ΔCp``'sini yoğun ağ dörtgenlerine en yakın collocation ile eşler.

    Taşıyıcı olmayan dörtgenler (gövde/kanopi/lüle) ``0.0`` alır; HTML bu
    bölgeleri Cp modunda renklendirmez (``LIFTING_GROUPS``).
    """
    vertices = np.asarray(mesh["vertices"], dtype=float)
    quads = np.asarray(mesh["quads"], dtype=int)
    regions: list[str] = list(mesh["regions"])
    centroids = vertices[quads].mean(axis=1)
    cp_quads = np.zeros(quads.shape[0], dtype=float)
    cp_panels = np.asarray(vlm["cp_panels"], dtype=float)
    colloc = np.asarray(vlm["collocation"], dtype=float)
    for group, (start, end) in vlm["panels_by_group"].items():
        idx = np.asarray(
            [i for i, reg in enumerate(regions) if LIFTING_GROUPS.get(reg) == group], dtype=int
        )
        if idx.size == 0:
            continue
        pts = centroids[idx]
        ref = colloc[start:end]
        dist2 = ((pts[:, None, :] - ref[None, :, :]) ** 2).sum(axis=2)
        nearest = np.argmin(dist2, axis=1)
        cp_quads[idx] = cp_panels[start + nearest]
    return cp_quads


def airfoil_eval(
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    re: float = RE_REF,
    mach: float = MACH_REF,
    n_crit: float = 9.0,
) -> dict[str, Any]:
    """NeuralFoil ile hedef ``CL``'de profil performansı (L/D, trim açısı, CD).

    Tek vektörel çağrı (65 hücum açısı, −4°..12°); ``CL`` hedefi iki komşu
    açı arasında doğrusal enterpolasyonla bulunur. Geçiş yoksa ``ok=False``
    ve ``L_over_D=-1e3`` döner (optimizer bu noktayı cezalandırır).
    """
    af = _asb_airfoil(genes.camber, genes.camber_pos, genes.thickness)
    alphas = np.linspace(-4.0, 12.0, 65)
    aero = af.get_aero_from_neuralfoil(alpha=alphas, Re=float(re), mach=float(mach), n_crit=n_crit)
    cl = np.asarray(aero["CL"], dtype=float).reshape(-1)
    cd = np.asarray(aero["CD"], dtype=float).reshape(-1)
    conf = float(np.asarray(aero["analysis_confidence"], dtype=float).reshape(-1).mean())
    idx = np.where((cl[:-1] <= cl_target) & (cl[1:] >= cl_target))[0]
    if idx.size == 0:
        return {
            "ok": False,
            "L_over_D": -1e3,
            "alpha_deg": float("nan"),
            "CD": float("nan"),
            "CL": float(cl_target),
            "confidence": conf,
            "CL_max": float(cl.max()),
        }
    i = int(idx[0])
    frac = (cl_target - cl[i]) / (cl[i + 1] - cl[i])
    cd_t = float(cd[i] + frac * (cd[i + 1] - cd[i]))
    alpha_t = float(alphas[i] + frac * (alphas[i + 1] - alphas[i]))
    return {
        "ok": True,
        "L_over_D": float(cl_target / cd_t),
        "alpha_deg": alpha_t,
        "CD": cd_t,
        "CL": float(cl_target),
        "confidence": conf,
        "CL_max": float(cl.max()),
    }


@lru_cache(maxsize=256)
def _airfoil_polar_cached(
    camber: float,
    camber_pos: float,
    thickness: float,
    cl_target: float,
    re: float,
    mach: float,
    n_crit: float,
) -> tuple[bool, float, float, float, float, float, float, float]:
    """NeuralFoil polar özeti (önbellekli çekirdek; demet döner).

    Dönüş: ``(ok, cl0, cd0, cl_max, cd_min, cd_at_cl_target, alpha_deg_at_target,
    confidence)``. ``cl0`` α=0'daki kaldırma; ``cd0`` CL=0 geçişindeki sürükleme
    (geçiş yoksa minimum CD); ``cl_max``/``cd_min`` ızgara uçları; hedef CL
    kesişimi yoksa ``ok=False`` ve hedef değerler NaN'dır.
    """
    af = _asb_airfoil(camber, camber_pos, thickness)
    alphas = np.linspace(-4.0, 12.0, 65)
    aero = af.get_aero_from_neuralfoil(
        alpha=alphas, Re=float(re), mach=float(mach), n_crit=float(n_crit)
    )
    cl = np.asarray(aero["CL"], dtype=float).reshape(-1)
    cd = np.asarray(aero["CD"], dtype=float).reshape(-1)
    conf = float(np.asarray(aero["analysis_confidence"], dtype=float).reshape(-1).mean())
    cl0 = float(np.interp(0.0, alphas, cl))
    zero_idx = np.where((cl[:-1] <= 0.0) & (cl[1:] >= 0.0))[0]
    if zero_idx.size:
        i0 = int(zero_idx[0])
        frac0 = (0.0 - cl[i0]) / (cl[i0 + 1] - cl[i0])
        cd0 = float(cd[i0] + frac0 * (cd[i0 + 1] - cd[i0]))
    else:
        cd0 = float(cd.min())
    target_idx = np.where((cl[:-1] <= cl_target) & (cl[1:] >= cl_target))[0]
    if target_idx.size:
        i = int(target_idx[0])
        frac = (cl_target - cl[i]) / (cl[i + 1] - cl[i])
        cd_t = float(cd[i] + frac * (cd[i + 1] - cd[i]))
        alpha_t = float(alphas[i] + frac * (alphas[i + 1] - alphas[i]))
        ok = True
    else:
        cd_t = float("nan")
        alpha_t = float("nan")
        ok = False
    return (
        ok,
        cl0,
        cd0,
        float(cl.max()),
        float(cd.min()),
        cd_t,
        alpha_t,
        conf,
    )


def airfoil_polar_summary(
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    re: float = RE_REF,
    mach: float = MACH_REF,
    n_crit: float = 9.0,
) -> dict[str, Any]:
    """NeuralFoil profil özeti: CL0, CD0, CLmax, CDmin (önbellekli).

    W5 ``airfoil_eval`` hedef CL'de L/D odaklıdır; morfoloji geri beslemesi
    (``xml_export._patch_aero_scaling``) ise NACA 0012 tabanına göre
    ``ΔCD0``/``ΔCL0``/``ΔCLmax`` ister. Aynı 65 açılı NeuralFoil çağrısı
    ``(genes, cl_target, re, mach, n_crit)`` anahtarıyla önbelleklenir —
    aynı gen+geometri kombinasyonu ikinci kez NeuralFoil'e gitmez.
    """
    ok, cl0, cd0, cl_max, cd_min, cd_t, alpha_t, conf = _airfoil_polar_cached(
        float(genes.camber),
        float(genes.camber_pos),
        float(genes.thickness),
        float(cl_target),
        float(re),
        float(mach),
        float(n_crit),
    )
    return {
        "ok": bool(ok),
        "cl0": cl0,
        "cd0": cd0,
        "cl_max": cl_max,
        "cd_min": cd_min,
        "cd_at_cl_target": cd_t,
        "alpha_deg_at_cl_target": alpha_t,
        "confidence": conf,
    }


def bend_index(taper: float) -> float:
    """Eğilme malzeme indeksi: yarı-açıklıkta ``∫(1−f)²/c(f)² df`` (dikdörtgen = 1.0).

    Kök eğilme momenti kolu ``(1−f)``, kord ``c(f) ∝ 1−(1−λ)f``; ortalama
    kordaya göre normalize edilir. İnce (küçük λ) kanat daha hafif/ince kordlu
    olduğundan indeks düşer (λ=0.35 → ≈0.71): planform optimizasyonunda
    yapısal ödün (taper'i sonsuza dek inceltmeyi engeller).
    """
    lam = float(taper)
    if not (0.0 < lam <= 1.0):
        raise ValueError(f"bend_index: taper (0,1] aralığında olmalı: {taper}")
    if lam > 1.0 - 1e-7:
        return 1.0
    # Kapalı form: ∫₀¹ (1−f)²/(1−(1−λ)f)² df = [1−λ²+2λ·ln λ] / (1−λ)³.
    integral = (1.0 - lam * lam + 2.0 * lam * math.log(lam)) / (1.0 - lam) ** 3
    return 3.0 * integral * (1.0 + lam) ** 2 / 4.0


def _wing_cdi_trim(
    layout: PlanformLayout,
    airfoil_genes: MorphGenes,
    taper: float,
    twist_deg: float,
    *,
    cl_target: float = CL_TARGET,
    spanwise: int = 8,
    chordwise: int = 5,
    velocity: float = VELOCITY_REF,
) -> float:
    """Kanat-yalnız VLM: (taper, uç burulma) için hedef ``CL``'de trim CDi'si."""
    asb = _require_aerosandbox()
    af = _asb_airfoil(airfoil_genes.camber, airfoil_genes.camber_pos, airfoil_genes.thickness)
    root_chord = 2.0 * layout.area_m2 / (layout.span_m * (1.0 + taper))
    half = layout.span_m / 2.0
    tan_sw = math.tan(math.radians(layout.sweep_deg))
    wing = asb.Wing(
        name="main_wing",
        symmetric=True,
        xsecs=[
            asb.WingXSec(
                xyz_le=[layout.x_wing_le_m, 0.0, 0.0],
                chord=root_chord,
                twist=0.0,
                airfoil=af,
            ),
            asb.WingXSec(
                xyz_le=[layout.x_wing_le_m + tan_sw * half, half, 0.0],
                chord=root_chord * taper,
                twist=float(twist_deg),
                airfoil=af,
            ),
        ],
    )
    airplane = asb.Airplane(
        name="w5_planform",
        xyz_ref=[layout.x_wing_le_m, 0.0, 0.0],
        s_ref=layout.area_m2,
        c_ref=layout.mac_m,
        b_ref=layout.span_m,
        wings=[wing],
    )

    def run(alpha: float) -> tuple[float, float]:
        op = asb.OperatingPoint(velocity=float(velocity), alpha=float(alpha), beta=0.0)
        result = asb.VortexLatticeMethod(
            airplane,
            op,
            spanwise_resolution=int(spanwise),
            chordwise_resolution=int(chordwise),
        ).run()
        return _scalar(result["CL"]), _scalar(result["CD"])

    a1, a2 = 1.0, 5.0
    c1, _d1 = run(a1)
    c2, d2 = run(a2)
    d3 = d2
    for _ in range(4):
        if abs(c2 - c1) < 1e-9:
            break
        a3 = a1 + (cl_target - c1) * (a2 - a1) / (c2 - c1)
        a3 = min(max(a3, -3.0), 12.0)
        c3, d3 = run(a3)
        if abs(c3 - cl_target) < 2e-3:
            return d3
        a1, c1 = a2, c2
        a2, c2, d2 = a3, c3, d3
    return d3


def optimize_airfoil_round(
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    maxiter: int = 24,
    step: tuple[float, float, float] = (0.004, 0.04, 0.006),
) -> tuple[MorphGenes, dict[str, Any]]:
    """Bir nesil airfoil optimizasyon turu: NeuralFoil L/D, Nelder-Mead, güven kutusu.

    Başlangıç: önceki neslin genleri; amaç: ``CL`` hedefinde L/D maksimumu;
    kutu: ``AIRFOIL_BOUNDS`` (m, p, t). Tüm değerlendirmeler ``trace``e yazılır
    (HTML'de L/D iyileşme eğrisi).
    """
    from scipy.optimize import minimize

    lo = np.array([AIRFOIL_BOUNDS["m"][0], AIRFOIL_BOUNDS["p"][0], AIRFOIL_BOUNDS["t"][0]])
    hi = np.array([AIRFOIL_BOUNDS["m"][1], AIRFOIL_BOUNDS["p"][1], AIRFOIL_BOUNDS["t"][1]])
    x0 = np.clip(np.array([genes.camber, genes.camber_pos, genes.thickness]), lo, hi)
    trace: list[dict[str, Any]] = []

    def objective(z: np.ndarray) -> float:
        zc = np.clip(np.asarray(z, dtype=float), lo, hi)
        candidate = replace(
            genes, camber=float(zc[0]), camber_pos=float(zc[1]), thickness=float(zc[2])
        )
        value = float(airfoil_eval(candidate, cl_target=cl_target)["L_over_D"])
        trace.append(
            {
                "i": len(trace) + 1,
                "m": _r(zc[0], 4),
                "p": _r(zc[1], 4),
                "t": _r(zc[2], 4),
                "L_over_D": _r(value, 2),
            }
        )
        return -value

    before = airfoil_eval(genes, cl_target=cl_target)
    simplex = np.vstack([x0, x0 + np.diag(np.asarray(step, dtype=float))])
    result = minimize(
        objective,
        x0,
        method="Nelder-Mead",
        options={"maxiter": int(maxiter), "initial_simplex": simplex, "xatol": 1e-5, "fatol": 0.01},
    )
    z_best = np.clip(np.asarray(result.x, dtype=float), lo, hi)
    after_genes = replace(
        genes, camber=float(z_best[0]), camber_pos=float(z_best[1]), thickness=float(z_best[2])
    )
    after = airfoil_eval(after_genes, cl_target=cl_target)
    block: dict[str, Any] = {
        "kind": "airfoil",
        "method": "Nelder-Mead — NeuralFoil L/D (CL hedefi)",
        "evaluations": len(trace),
        "iterations": int(getattr(result, "nit", 0)),
        "L_over_D_before": _r(before["L_over_D"], 3),
        "L_over_D_after": _r(after["L_over_D"], 3),
        "alpha_deg_after": _ropt(after["alpha_deg"], 3),
        "CD_after": _ropt(after["CD"], 5),
        "confidence_after": _ropt(after["confidence"], 3),
        "genes_before": {
            "m": _r(genes.camber, 4),
            "p": _r(genes.camber_pos, 4),
            "t": _r(genes.thickness, 4),
        },
        "genes_after": {
            "m": _r(after_genes.camber, 4),
            "p": _r(after_genes.camber_pos, 4),
            "t": _r(after_genes.thickness, 4),
        },
        "bounds": {key: [float(v[0]), float(v[1])] for key, v in AIRFOIL_BOUNDS.items()},
        "trace": trace,
    }
    return after_genes, block


def optimize_planform_round(
    layout: PlanformLayout,
    genes: MorphGenes,
    *,
    mu: float = BEND_PENALTY_MU,
    maxiter: int = 2,
    cl_target: float = CL_TARGET,
    taper_step: float = PLANFORM_ROUND_STEP["taper"],
    twist_step_deg: float = PLANFORM_ROUND_STEP["tip_twist_deg"],
) -> tuple[MorphGenes, dict[str, Any]]:
    """Bir nesil planform turu: Powell (taper, uç burulma); VLM trim CDi + μ·eğilme.

    Amaç ``J = CDi(CL hedefi, trim) + μ·bend_index(taper)``. Arama kutusu
    küresel ``PLANFORM_BOUNDS`` ile bu turun **güven kutusunun** kesişimidir
    (``taper ± taper_step``, ``burulma ± twist_step_deg``): her nesil genleri
    sınırlı adımla oynatır, morfoloji böylece nesil nesil birikir. Airfoil
    genleri sabit tutulur (o neslin güncel profili). Tüm değerlendirmeler
    ``trace``e yazılır.
    """
    from scipy.optimize import minimize

    g_lo_t, g_hi_t = PLANFORM_BOUNDS["taper"]
    g_lo_w, g_hi_w = PLANFORM_BOUNDS["tip_twist_deg"]
    lo_t = max(g_lo_t, genes.taper - abs(taper_step))
    hi_t = min(g_hi_t, genes.taper + abs(taper_step))
    lo_w = max(g_lo_w, genes.tip_twist_deg - abs(twist_step_deg))
    hi_w = min(g_hi_w, genes.tip_twist_deg + abs(twist_step_deg))
    cache: dict[tuple[float, float], tuple[float, float]] = {}
    trace: list[dict[str, Any]] = []

    def evaluate(taper: float, twist: float) -> tuple[float, float, float, float]:
        tp = float(np.clip(taper, lo_t, hi_t))
        tw = float(np.clip(twist, lo_w, hi_w))
        key = (round(tp, 4), round(tw, 3))
        if key not in cache:
            cdi = _wing_cdi_trim(layout, genes, tp, tw, cl_target=cl_target)
            cache[key] = (cdi, cdi + mu * bend_index(tp))
        cdi_value, j_value = cache[key]
        return j_value, cdi_value, tp, tw

    def objective(z: np.ndarray) -> float:
        j_value, cdi_value, tp, tw = evaluate(float(z[0]), float(z[1]))
        trace.append(
            {
                "i": len(trace) + 1,
                "taper": _r(tp, 4),
                "twist_deg": _r(tw, 3),
                "J": _r(j_value, 6),
                "CDi": _r(cdi_value, 6),
            }
        )
        return j_value

    j0, cdi0, tp0, tw0 = evaluate(genes.taper, genes.tip_twist_deg)
    trace.append(
        {
            "i": 1,
            "taper": _r(tp0, 4),
            "twist_deg": _r(tw0, 3),
            "J": _r(j0, 6),
            "CDi": _r(cdi0, 6),
        }
    )
    result = minimize(
        objective,
        np.array([tp0, tw0], dtype=float),
        method="Powell",
        bounds=[(lo_t, hi_t), (lo_w, hi_w)],
        options={"maxiter": int(maxiter), "xtol": 1e-3, "ftol": 1e-5},
    )
    tp1 = float(np.clip(result.x[0], lo_t, hi_t))
    tw1 = float(np.clip(result.x[1], lo_w, hi_w))
    j1, cdi1, tp1, tw1 = evaluate(tp1, tw1)
    after_genes = replace(genes, taper=tp1, tip_twist_deg=tw1)
    # Değerlendirme sırası: başlangıç noktası korunur, ardından optimize edicinin
    # çağrıları (trace[0] başlangıç ölçümü; optimize edicinin ilk çağrısı aynı
    # noktayı tekrar ölçebilir — eğri için zararsız, dürüst kayıt).
    for offset, item in enumerate(trace[1:], start=2):
        item["i"] = offset
    block: dict[str, Any] = {
        "kind": "planform",
        "method": "Powell — VLM trim CDi + μ·eğilme indeksi",
        "evaluations": len(trace),
        "iterations": int(getattr(result, "nit", 0)),
        "J_before": _r(j0, 6),
        "J_after": _r(j1, 6),
        "CDi_before": _r(cdi0, 6),
        "CDi_after": _r(cdi1, 6),
        "taper_before": _r(tp0, 4),
        "taper_after": _r(tp1, 4),
        "twist_before_deg": _r(tw0, 3),
        "twist_after_deg": _r(tw1, 3),
        "bend_index_before": _r(bend_index(tp0), 5),
        "bend_index_after": _r(bend_index(tp1), 5),
        "mu": _r(mu, 5),
        "bounds": {"taper": [_r(lo_t, 4), _r(hi_t, 4)], "tip_twist_deg": [_r(lo_w, 3), _r(hi_w, 3)]},
        "global_bounds": {
            key: [float(v[0]), float(v[1])] for key, v in PLANFORM_BOUNDS.items()
        },
        "trace": trace,
    }
    return after_genes, block


# =============================================================================
# 4b) Morfoloji geri beslemesi: VLM planform metrikleri, aero deltaları, morph_step
# =============================================================================

WING_VLM_ALPHAS_DEG: tuple[float, float] = (2.0, 6.0)
#: Planform VLM fit noktaları (designer/analyze_wing ile aynı iki AoA çapası).

WING_VLM_SPANWISE: int = 8
WING_VLM_CHORDWISE: int = 5
#: Yalın kanat VLM panel çözünürlüğü (``_wing_cdi_trim`` varsayılanıyla aynı).


@lru_cache(maxsize=256)
def _wing_planform_vlm_cached(
    span: float,
    area: float,
    sweep: float,
    tail_v: float,
    cg_fraction: float,
    cs_scale: float,
    taper: float,
    tip_twist_deg: float,
    cl_target: float,
    velocity: float,
    spanwise: int,
    chordwise: int,
) -> tuple[float, float, float, float, float, float, float]:
    """Yalın kanat VLM planform çekirdeği (önbellekli; 2 AoA noktası).

    Taşıyıcı profil bilinçli NACA 0012'dir (kamber 0, kalınlık 0.12): kanat
    kamberi/CL0'ı NeuralFoil tarafından ölçülür, burada yalnız ``taper`` ve
    ``tip_twist_deg`` planform etkisi izole edilir (çift sayım yok).

    Dönüş: ``(cl_alpha_per_rad, cl0, alpha0_rad, k_induced, cd0_vlm,
    cdi_trim_at_cl_target, cm0)``.
    """
    planform_genes = MorphGenes(taper=float(taper), tip_twist_deg=float(tip_twist_deg))
    layout = layout_from_geometry(
        {
            "wingspan_m": float(span),
            "wing_area_m2": float(area),
            "sweep_deg": float(sweep),
            "tail_volume_ratio": float(tail_v),
            "cg_fraction": float(cg_fraction),
            "control_surface_scale": float(cs_scale),
        },
        planform_genes,
    )
    airplane = build_asb_airplane(
        layout, planform_genes, include_tail=False, include_fin=False
    )
    a1, a2 = WING_VLM_ALPHAS_DEG
    _, _, r1 = _run_vlm(airplane, a1, int(spanwise), int(chordwise), float(velocity))
    _, _, r2 = _run_vlm(airplane, a2, int(spanwise), int(chordwise), float(velocity))
    cl1, cd1, cm1 = _scalar(r1["CL"]), _scalar(r1["CD"]), _scalar(r1["Cm"])
    cl2, cd2, cm2 = _scalar(r2["CL"]), _scalar(r2["CD"]), _scalar(r2["Cm"])
    a1r, a2r = math.radians(a1), math.radians(a2)
    cl_alpha = (cl2 - cl1) / (a2r - a1r)
    cl0 = cl1 - cl_alpha * a1r
    alpha0_rad = -cl0 / cl_alpha if abs(cl_alpha) > 1e-12 else 0.0
    denom = cl2 * cl2 - cl1 * cl1
    k_induced = (cd2 - cd1) / denom if abs(denom) > 1e-12 else 0.0
    cd0_vlm = cd1 - k_induced * cl1 * cl1
    cdi_trim = cd0_vlm + k_induced * cl_target * cl_target
    cm0 = cm1 + (cm2 - cm1) * ((0.0 - a1) / (a2 - a1))
    return (cl_alpha, cl0, alpha0_rad, k_induced, cd0_vlm, cdi_trim, cm0)


def wing_planform_metrics(
    geometry: Any,
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    velocity: float = VELOCITY_REF,
    spanwise: int = WING_VLM_SPANWISE,
    chordwise: int = WING_VLM_CHORDWISE,
) -> dict[str, float]:
    """Yalın kanat VLM'sinden planform metrikleri (``taper`` + uç burulma etkisi).

    Önbellek anahtarı geometri + (taper, tip_twist_deg) + çözünürlük/hızdır;
    aynı kombinasyon ikinci kez VLM koşturmaz. Kamber/kalınlık bilinçli olarak
    dışarıdadır (profil etkisi NeuralFoil'den gelir).
    """
    g = _geometry_mapping(geometry)
    (
        cl_alpha,
        cl0,
        alpha0_rad,
        k_induced,
        cd0_vlm,
        cdi_trim,
        cm0,
    ) = _wing_planform_vlm_cached(
        float(g["wingspan_m"]),
        float(g["wing_area_m2"]),
        float(g["sweep_deg"]),
        float(g.get("tail_volume_ratio", 0.72)),
        float(g.get("cg_fraction", 0.31)),
        float(g.get("control_surface_scale", 1.0)),
        float(genes.taper),
        float(genes.tip_twist_deg),
        float(cl_target),
        float(velocity),
        int(spanwise),
        int(chordwise),
    )
    return {
        "cl_alpha_per_rad": cl_alpha,
        "cl0": cl0,
        "alpha0_rad": alpha0_rad,
        "alpha0_deg": math.degrees(alpha0_rad),
        "k_induced": k_induced,
        "cd0_vlm": cd0_vlm,
        "cdi_trim_at_cl_target": cdi_trim,
        "cm0": cm0,
    }


def morph_aero_effects(
    geometry: Any,
    genes: MorphGenes,
    *,
    cl_target: float = CL_TARGET,
    velocity: float = VELOCITY_REF,
) -> dict[str, Any]:
    """Morfoloji genlerinin aerodinamiğe etkisi (taban ``BASE_GENES``'e göre).

    İki gerçek hesap kaynağı:

    * **NeuralFoil (profil):** kamber/kalınlık → ``ΔCD0``, ``ΔCL0``,
      ``ΔCLmax`` (NACA 0012 tabanına göre; aynı Re/Mach).
    * **VLM (planform):** taper/uç burulma → ``CLα`` oranı, sıfır-kaldırma
      açısı kayması ``Δα0`` (burulma + kamber CL0'ı), indüklenmiş direnç
      eğimi ``Δk`` ve trim ``ΔCDi``.

    Sonuçlar saf sayısal sözlüktür; deterministiktir (VLM/NeuralFoil
    deterministik, önbellek anahtarları değişmez). ``alpha0_shift_rad``
    yalnız VLM planform (taper/burulma) kaymasıdır; kamberin CL0 kayması
    ``_patch_aero_scaling`` içinde toplam CLα ile birlikte α eksenine eklenir.
    """
    nf_before = airfoil_polar_summary(BASE_GENES, cl_target=cl_target)
    nf_after = airfoil_polar_summary(genes, cl_target=cl_target)
    vlm_before = wing_planform_metrics(geometry, BASE_GENES, cl_target=cl_target, velocity=velocity)
    vlm_after = wing_planform_metrics(geometry, genes, cl_target=cl_target, velocity=velocity)
    if vlm_before["cl_alpha_per_rad"] <= 0.0 or vlm_after["cl_alpha_per_rad"] <= 0.0:
        raise ValueError(
            "morph aero: VLM CL_α pozitif olmalı "
            f"(taban={vlm_before['cl_alpha_per_rad']}, gen={vlm_after['cl_alpha_per_rad']})"
        )
    cl_alpha_ratio = vlm_after["cl_alpha_per_rad"] / vlm_before["cl_alpha_per_rad"]
    delta_cd0 = float(nf_after["cd0"]) - float(nf_before["cd0"])
    delta_cl0 = float(nf_after["cl0"]) - float(nf_before["cl0"])
    delta_clmax = float(nf_after["cl_max"]) - float(nf_before["cl_max"])
    delta_k = float(vlm_after["k_induced"]) - float(vlm_before["k_induced"])
    delta_cdi = (
        float(vlm_after["cdi_trim_at_cl_target"]) - float(vlm_before["cdi_trim_at_cl_target"])
    )
    alpha0_shift_rad = float(vlm_after["alpha0_rad"]) - float(vlm_before["alpha0_rad"])
    delta_cm0 = float(vlm_after["cm0"]) - float(vlm_before["cm0"])
    for name, value in (
        ("cl_alpha_ratio", cl_alpha_ratio),
        ("delta_cd0", delta_cd0),
        ("delta_cl0", delta_cl0),
        ("delta_clmax", delta_clmax),
        ("delta_k_induced", delta_k),
        ("delta_cdi_trim", delta_cdi),
        ("alpha0_shift_rad", alpha0_shift_rad),
        ("delta_cm0", delta_cm0),
    ):
        if not math.isfinite(value):
            raise ValueError(f"morph aero: {name} sonlu değil ({value})")
    return {
        "genes": genes_to_plain(genes),
        "base_genes": genes_to_plain(BASE_GENES),
        "airfoil": {
            "before": nf_before,
            "after": nf_after,
            "delta_cd0": delta_cd0,
            "delta_cl0": delta_cl0,
            "delta_cl_max": delta_clmax,
            "delta_cd_at_cl_target": (
                float(nf_after["cd_at_cl_target"]) - float(nf_before["cd_at_cl_target"])
                if nf_after["ok"] and nf_before["ok"]
                else float("nan")
            ),
        },
        "planform": {
            "before": vlm_before,
            "after": vlm_after,
            "cl_alpha_ratio": cl_alpha_ratio,
            "alpha0_shift_rad": alpha0_shift_rad,
            "alpha0_shift_deg": math.degrees(alpha0_shift_rad),
            "delta_k_induced": delta_k,
            "delta_cdi_trim": delta_cdi,
            "delta_cm0": delta_cm0,
        },
        "delta_cd0": delta_cd0,
        "delta_cl0": delta_cl0,
        "delta_cl_max": delta_clmax,
        "cl_alpha_ratio": cl_alpha_ratio,
        "alpha0_shift_rad": alpha0_shift_rad,
        "delta_k_induced": delta_k,
        "delta_cdi_trim": delta_cdi,
        "delta_cm0": delta_cm0,
    }


def _clip(value: float, low: float, high: float) -> float:
    """Değeri ``[low, high]`` aralığına kırpar."""
    return min(max(float(value), float(low)), float(high))


def _safe_genes(genes: MorphGenes, **changes: float) -> MorphGenes | None:
    """Önerilen gen değişimini sınır içinde kurar; geçersizse ``None`` döner."""
    try:
        candidate = replace(genes, **changes)
    except (TypeError, ValueError):
        return None
    return candidate if candidate != genes else None


def _fallback_morph_nudge(genes: MorphGenes) -> MorphGenes:
    """Yedek deterministik küçük adım: sınırda kalan ilk uygun geni oynatır."""
    nudges: tuple[tuple[str, float], ...] = (
        ("camber", 0.005),
        ("thickness", -0.005),
        ("tip_twist_deg", -0.25),
        ("taper", -0.02),
        ("camber_pos", -0.02),
        ("camber", -0.005),
        ("thickness", 0.005),
        ("tip_twist_deg", 0.25),
        ("taper", 0.02),
        ("camber_pos", 0.02),
    )
    for key, delta in nudges:
        candidate = _safe_genes(genes, **{key: round(float(getattr(genes, key)) + delta, 4)})
        if candidate is not None:
            return candidate
    raise ValueError("morph_step: yedek adım üretilemedi (tüm genler sınırda)")


def _morph_topology_switch(
    definition: AircraftDefinition, started: float
) -> tuple[AircraftDefinition, dict[str, Any]]:
    """``proposal="topology"``: ``families.next_family`` ile aile değiştirir (W11).

    Tanımda ``topology`` yoksa (legacy) tanım değişmez ve
    ``{"ran": False, "proposal": "topology", "reason": ...}`` döner. Varsa
    hedef aile ``next_family(layout)``; yeni tanım ``family_definition(hedef,
    generation=..., aircraft_id=...)`` ile tüm v2 blokları (``topology``,
    ``planform``, ``tails``, ``fuselage``, ``control_surfaces``,
    ``mass_balance``, ``propulsion`` …) yeni preset'ten alır.
    ``definition.morph_genes`` doluysa korunur (preset'in genleri ezilir);
    yeni tanım ``AircraftDefinition.from_dict`` ile doğrulanır. Rapor
    ``ran=True``, ``proposal="topology"``, ``family_switch={"from", "to"}``,
    ``source="families.next_family"``, ``before``/``after`` taşır.
    """
    topology = getattr(definition, "topology", None)
    if not isinstance(topology, dict):
        return definition, {
            "ran": False,
            "proposal": "topology",
            "reason": "topology yok (legacy tanım)",
            "wall_s": round(time.perf_counter() - started, 4),
        }
    current_layout = str(topology.get("layout") or "").strip().lower()
    if not current_layout:
        return definition, {
            "ran": False,
            "proposal": "topology",
            "reason": "topology.layout yok",
            "wall_s": round(time.perf_counter() - started, 4),
        }
    try:
        from .families import family_definition, next_family
    except ImportError as exc:
        return definition, {
            "ran": False,
            "proposal": "topology",
            "reason": f"aile modülü (airframe.families) yok: {exc}",
            "wall_s": round(time.perf_counter() - started, 4),
        }
    next_layout = str(next_family(current_layout))
    base_id = str(definition.aircraft_id)
    if "_fam_" in base_id:
        base_id = base_id.split("_fam_", 1)[0]
    new_id = f"{base_id}_fam_{next_layout}"
    raw = family_definition(
        next_layout, generation=int(definition.generation), aircraft_id=new_id
    )
    if not isinstance(raw, dict):
        raise TypeError(
            f"family_definition sözlük döndürmeli: {type(raw).__name__}"
        )
    new_def: dict[str, Any] = copy.deepcopy(raw)
    if definition.morph_genes is not None:
        new_def["morph_genes"] = dict(definition.morph_genes)
    from .definition import AircraftDefinition

    validated = AircraftDefinition.from_dict(new_def)
    report: dict[str, Any] = {
        "ran": True,
        "proposal": "topology",
        "family_switch": {"from": current_layout, "to": next_layout},
        "source": "families.next_family",
        "method": (
            "topology — next_family ile aile değişimi: tüm v2 bloklar yeni "
            "preset'ten, morph_genes korunur"
        ),
        "before": {
            "layout": current_layout,
            "aircraft_id": definition.aircraft_id,
        },
        "after": {
            "layout": next_layout,
            "aircraft_id": validated.aircraft_id,
        },
        "morph_genes_preserved": definition.morph_genes is not None,
        "changed_genes": [],
        "wall_s": round(time.perf_counter() - started, 4),
    }
    return validated, report


def morph_step(
    definition: AircraftDefinition,
    *,
    budget: int = 10,
    proposal: str = "auto",
) -> tuple[AircraftDefinition, dict[str, Any]]:
    """Tek nesil morfoloji adımı: küçük, deterministik, güvenli koordinat inişi.

    ``definition.morph_genes`` varsa oradan, yoksa ``MorphGenes()`` tabanından
    (NACA 0012, dikdörtgen, burulma yok) başlar. İki gerçek objektifle
    (mevcut W5 yardımcıları) bir tur atar; W10'dan itibaren adaylar **iki
    yönlüdür** (tek yönlü sabit adım terkedildi):

    * **Airfoil (NeuralFoil L/D, hedef CL):** aday sırası camber +0.01,
      camber −0.01, kalınlık −0.01, kalınlık +0.01, kamber varsa
      camber_pos −0.05 ve +0.05; en iyi L/D kazanır (``airfoil_eval``; güven
      kutusu ``AIRFOIL_BOUNDS`` = m 0–0.08, p 0.20–0.60, t 0.06–0.16).
    * **Planform (VLM trim CDi + μ·bend_index):** aday sırası taper −0.10,
      taper +0.10, uç burulma −1.2°, +1.2°, ikisi birlikte
      (taper−, burulma−) ve (taper+, burulma+); en iyi J kazanır
      (``_wing_cdi_trim`` + ``bend_index``; kutu ``PLANFORM_BOUNDS`` = taper
      0.30–1.0, burulma −6…+2°).

    ``budget`` toplam aday değerlendirme tavanıdır (varsayılan 10: ``auto``
    için 4 airfoil + 6 planform denemesi; tek tür öneride tüm bütçe o türe
    gider; taban ölçümleri sayılmaz). Aday yoksa/iyileşme yoksa bile sıfır
    adım atılmaz: en iyi farklı aday ya da deterministik yedek nudge
    uygulanır. Tüm değerler ``MorphGenes`` sınırları içinde kalır; rastgelelik
    yoktur (aynı girdi → aynı yeni tanım ve aynı rapor; yalnız ``wall_s``
    ölçülen süredir).

    ``proposal`` (W9, varsayılan ``"auto"`` = eski davranış birebir):

    * ``"auto"`` — airfoil + planform birlikte (yukarıdaki tam adım).
    * ``"planform"`` — yalnız planform (taper/uç burulma); airfoil genleri
      (camber dâhil) sabit kalır. Gerekçe: ölçümde camber 0→0,01 (ΔCL0≈+0,12)
      sabit görev profilinde uçağı süzülmeye zorluyor; yalnız planform adımı
      (taper 0,9 + twist −1,2°) 8 senaryoda 6/8 → 7/8 full veriyor.
    * ``"airfoil"`` — yalnız airfoil; planform genleri sabit kalır.
    * ``"topology"`` (W11) — yalnız v2 tanımlarda (``topology`` bloklu):
      ``families.next_family`` ile aile değişir (tüm v2 bloklar yeni preset'ten,
      ``morph_genes`` korunur, rapor ``family_switch`` taşır). Legacy tanımda
      ``ran=False`` ("topology yok (legacy tanım)") döner.

    Args:
        definition: ``AircraftDefinition`` (``morph_genes`` opsiyonel).
        budget: Aday değerlendirme tavanı (≥ 1).
        proposal: Morf önerisi (``"auto"`` | ``"planform"`` | ``"airfoil"`` |
            ``"topology"``).

    Returns:
        ``(yeni_tanim, rapor)`` — ``yeni_tanim`` ``dataclasses.replace`` ile
        üretilir (diğer alanlar aynı; ``morph_genes`` kanonik 5-gen sözlüğü).
        Rapor: ``before``, ``after``, ``delta``, ``wall_s``, ``method``,
        ``changed_genes``, ``budget``, ``evaluations``, ``airfoil``, ``planform``,
        ``proposal`` (``topology`` dalında ek ``family_switch``/``source``).

    Raises:
        TypeError: ``definition`` gerekli alanları taşımıyorsa.
        ValueError: ``budget`` pozitif tam sayı değilse, ``proposal`` geçerli
            değilse ya da gen doğrulaması başarısızsa.
    """
    if budget is None or isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError(f"morph_step: budget pozitif tam sayı olmalı: {budget!r}")
    if proposal != "topology" and (
        not isinstance(proposal, str) or proposal not in MORPH_PROPOSALS
    ):
        raise ValueError(
            f"morph_step: proposal geçersiz: {proposal!r} "
            f"(geçerli: {sorted(MORPH_PROPOSALS | {'topology'})})"
        )
    if not hasattr(definition, "geometry") or not hasattr(definition, "morph_genes"):
        raise TypeError("morph_step: AircraftDefinition bekleniyor")
    started = time.perf_counter()
    if proposal == "topology":
        return _morph_topology_switch(definition, started)
    raw_genes = definition.morph_genes
    genes_before = BASE_GENES if raw_genes is None else MorphGenes(**raw_genes)
    geometry = definition.geometry

    # --- Aday bütçesi dağılımı (W10: iki yönlü adaylar) ----------------------
    # Tek tür önerisinde (planform/airfoil) tüm bütçe o listeye gider; "auto"da
    # planform önceliklidir (kombinasyon adayı dahil en az 4 deneme): bütçe 10
    # → 4 airfoil + 6 planform, bütçe 6 → 2 airfoil + 4 planform.
    if proposal == "planform":
        airfoil_trials = 0
        planform_trials = min(6, budget)
    elif proposal == "airfoil":
        airfoil_trials = min(6, budget)
        planform_trials = 0
    else:
        planform_trials = min(6, max(1, (budget * 2) // 3))
        airfoil_trials = min(6, max(0, budget - planform_trials))

    # --- 1) Airfoil: NeuralFoil L/D -----------------------------------------
    af_before = airfoil_eval(genes_before, cl_target=CL_TARGET)
    best_af_genes = genes_before
    best_af_ld = float(af_before["L_over_D"])
    af_evals = 0
    af_fallback: tuple[float, MorphGenes] | None = None
    if proposal != "planform":  # "auto" / "airfoil"
        af_candidates: list[MorphGenes] = []
        lo_m, hi_m = AIRFOIL_BOUNDS["m"]
        lo_p, hi_p = AIRFOIL_BOUNDS["p"]
        lo_t, hi_t = AIRFOIL_BOUNDS["t"]
        if genes_before.camber < hi_m:
            camber_next = round(_clip(genes_before.camber + 0.01, lo_m, hi_m), 4)
            cand = _safe_genes(genes_before, camber=camber_next)
            if cand is not None:
                af_candidates.append(cand)
        if genes_before.camber > lo_m:
            camber_next = round(_clip(genes_before.camber - 0.01, lo_m, hi_m), 4)
            cand = _safe_genes(genes_before, camber=camber_next)
            if cand is not None:
                af_candidates.append(cand)
        if genes_before.thickness > lo_t:
            thickness_next = round(_clip(genes_before.thickness - 0.01, lo_t, hi_t), 4)
            cand = _safe_genes(genes_before, thickness=thickness_next)
            if cand is not None:
                af_candidates.append(cand)
        if genes_before.thickness < hi_t:
            thickness_next = round(_clip(genes_before.thickness + 0.01, lo_t, hi_t), 4)
            cand = _safe_genes(genes_before, thickness=thickness_next)
            if cand is not None:
                af_candidates.append(cand)
        if genes_before.camber > 0.0005:
            if genes_before.camber_pos > lo_p:
                pos_next = round(_clip(genes_before.camber_pos - 0.05, lo_p, hi_p), 4)
                cand = _safe_genes(genes_before, camber_pos=pos_next)
                if cand is not None:
                    af_candidates.append(cand)
            if genes_before.camber_pos < hi_p:
                pos_next = round(_clip(genes_before.camber_pos + 0.05, lo_p, hi_p), 4)
                cand = _safe_genes(genes_before, camber_pos=pos_next)
                if cand is not None:
                    af_candidates.append(cand)
        for cand in af_candidates[:airfoil_trials]:
            evaluation = airfoil_eval(cand, cl_target=CL_TARGET)
            af_evals += 1
            value = float(evaluation["L_over_D"])
            if af_fallback is None or value > af_fallback[0]:
                af_fallback = (value, cand)
            if value > best_af_ld + 1e-9:
                best_af_ld = value
                best_af_genes = cand
    af_after = (
        af_before
        if best_af_genes == genes_before
        else airfoil_eval(best_af_genes, cl_target=CL_TARGET)
    )

    # --- 2) Planform: VLM trim CDi + μ·bend_index ---------------------------
    layout = layout_from_geometry(geometry, best_af_genes)
    pl_base = best_af_genes

    def objective(taper: float, twist_deg: float) -> tuple[float, float]:
        cdi = _wing_cdi_trim(
            layout, pl_base, taper, twist_deg, cl_target=CL_TARGET
        )
        return cdi + BEND_PENALTY_MU * bend_index(taper), cdi

    j_before, cdi_before = objective(pl_base.taper, pl_base.tip_twist_deg)
    best_pf_genes = pl_base
    best_j = j_before
    best_cdi = cdi_before
    pf_evals = 0
    pf_fallback: tuple[float, float, MorphGenes] | None = None
    if proposal != "airfoil":  # "auto" / "planform"
        lo_tp, hi_tp = PLANFORM_BOUNDS["taper"]
        lo_tw, hi_tw = PLANFORM_BOUNDS["tip_twist_deg"]
        dt = PLANFORM_ROUND_STEP["taper"]
        dw = PLANFORM_ROUND_STEP["tip_twist_deg"]
        taper_down = round(_clip(pl_base.taper - dt, lo_tp, hi_tp), 4)
        taper_up = round(_clip(pl_base.taper + dt, lo_tp, hi_tp), 4)
        twist_down = round(_clip(pl_base.tip_twist_deg - dw, lo_tw, hi_tw), 4)
        twist_up = round(_clip(pl_base.tip_twist_deg + dw, lo_tw, hi_tw), 4)
        pf_candidates: list[tuple[float, MorphGenes]] = []
        seen: list[tuple[float, float]] = [(pl_base.taper, pl_base.tip_twist_deg)]

        def add_candidate(taper: float, twist: float) -> None:
            key = (round(taper, 4), round(twist, 3))
            if key in seen:
                return
            cand_pf = _safe_genes(pl_base, taper=taper, tip_twist_deg=twist)
            if cand_pf is not None:
                seen.append(key)
                pf_candidates.append((taper, cand_pf))

        if pl_base.taper > lo_tp:
            add_candidate(taper_down, pl_base.tip_twist_deg)
        if pl_base.taper < hi_tp:
            add_candidate(taper_up, pl_base.tip_twist_deg)
        if pl_base.tip_twist_deg > lo_tw:
            add_candidate(pl_base.taper, twist_down)
        if pl_base.tip_twist_deg < hi_tw:
            add_candidate(pl_base.taper, twist_up)
        if pl_base.taper > lo_tp or pl_base.tip_twist_deg > lo_tw:
            add_candidate(taper_down, twist_down)
        if pl_base.taper < hi_tp or pl_base.tip_twist_deg < hi_tw:
            add_candidate(taper_up, twist_up)
        for taper_c, cand_pf in pf_candidates[:planform_trials]:
            cand_j, cand_cdi = objective(cand_pf.taper, cand_pf.tip_twist_deg)
            pf_evals += 1
            if pf_fallback is None or cand_j < pf_fallback[0]:
                pf_fallback = (cand_j, cand_cdi, cand_pf)
            if cand_j < best_j - 1e-12:
                best_j = cand_j
                best_cdi = cand_cdi
                best_pf_genes = cand_pf
    genes_after = best_pf_genes
    used_fallback = ""

    # --- Sıfır adım yasağı: iyileşme yoksa bile küçük güvenli değişim ------
    if genes_after == genes_before:
        if af_fallback is not None and af_fallback[1] != genes_before:
            genes_after = af_fallback[1]
            used_fallback = "best_airfoil_candidate"
        elif pf_fallback is not None and pf_fallback[2] != genes_before:
            genes_after = pf_fallback[2]
            used_fallback = "best_planform_candidate"
        else:
            genes_after = _fallback_morph_nudge(genes_before)
            used_fallback = "deterministic_nudge"
        # Yedek yolun ardından rapor objektiflerini güncel genlerle yenile.
        af_after = airfoil_eval(genes_after, cl_target=CL_TARGET)
        layout = layout_from_geometry(geometry, genes_after)
        pl_base = genes_after
        j_after_fb, cdi_after_fb = objective(genes_after.taper, genes_after.tip_twist_deg)
        best_j, best_cdi = j_after_fb, cdi_after_fb

    elapsed = time.perf_counter() - started
    before_plain = genes_to_plain(genes_before)
    after_plain = genes_to_plain(genes_after)
    delta = {
        key: round(after_plain[key] - before_plain[key], 6) for key in MORPH_GENE_KEYS
    }
    changed = [key for key in MORPH_GENE_KEYS if abs(delta[key]) > 1e-9]
    report: dict[str, Any] = {
        "before": {key: round(before_plain[key], 6) for key in MORPH_GENE_KEYS},
        "after": {key: round(after_plain[key], 6) for key in MORPH_GENE_KEYS},
        "delta": delta,
        "wall_s": round(float(elapsed), 4),
        "method": MORPH_STEP_METHOD,
        "proposal": proposal,
        "changed_genes": changed,
        "budget": int(budget),
        "evaluations": {
            "airfoil": af_evals,
            "planform": pf_evals,
            "total": af_evals + pf_evals,
        },
        "airfoil": {
            "L_over_D_before": round(float(af_before["L_over_D"]), 3),
            "L_over_D_after": round(float(af_after["L_over_D"]), 3),
            "alpha_deg_after": _ropt(af_after["alpha_deg"], 3),
            "CD_after": _ropt(af_after["CD"], 5),
        },
        "planform": {
            "J_before": round(float(j_before), 6),
            "J_after": round(float(best_j), 6),
            "CDi_before": round(float(cdi_before), 6),
            "CDi_after": round(float(best_cdi), 6),
            "bend_index_before": round(float(bend_index(genes_before.taper)), 5),
            "bend_index_after": round(float(bend_index(genes_after.taper)), 5),
            "mu": round(float(BEND_PENALTY_MU), 5),
        },
        "fallback": used_fallback,
    }
    new_definition = replace(definition, morph_genes=genes_to_plain(genes_after))
    return new_definition, report


# =============================================================================
# 5) Nesil sürücüsü: sidecar payload'ları + gerçek koşum izlerinden toplama
# =============================================================================


@dataclass(frozen=True, slots=True)
class MorphologyReport:
    """Bir neslin ``morph_gNNN.json`` sidecar'ı (snapshot paketine dokunmaz)."""

    generation: int
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Payload'ın derin kopyası."""
        return copy.deepcopy(self.payload)

    def to_json(self) -> str:
        """Kanonik-sık JSON metni (UTF-8, sondaki ``\\n``; determinizm)."""
        return (
            json.dumps(self.payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + "\n"
        )

    def write_json(self, path: str | Path) -> Path:
        """Sidecar'ı hedef yola yazar; ebeveyn dizini kurar."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_json(), encoding="utf-8", newline="\n")
        return target


def _genes_short(genes: MorphGenes) -> dict[str, float]:
    """İz bloklarında kullanılan kısa gen sözlüğü."""
    return {
        "m": _r(genes.camber, 4),
        "p": _r(genes.camber_pos, 4),
        "t": _r(genes.thickness, 4),
    }


def _baseline_blocks(
    generation: int, layout: PlanformLayout, genes: MorphGenes, cl_target: float
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Gen 0 taban blokları: optimizasyon turu yok, başlangıç ölçümü tek nokta."""
    af0 = airfoil_eval(genes, cl_target=cl_target)
    short = _genes_short(genes)
    air_block: dict[str, Any] = {
        "kind": "airfoil",
        "method": "taban (Gen 0) — optimizasyon turu yok",
        "evaluations": 1,
        "iterations": 0,
        "L_over_D_before": _r(af0["L_over_D"], 3),
        "L_over_D_after": _r(af0["L_over_D"], 3),
        "alpha_deg_after": _ropt(af0["alpha_deg"], 3),
        "CD_after": _ropt(af0["CD"], 5),
        "confidence_after": _ropt(af0["confidence"], 3),
        "genes_before": dict(short),
        "genes_after": dict(short),
        "bounds": {key: [float(v[0]), float(v[1])] for key, v in AIRFOIL_BOUNDS.items()},
        "trace": [{"i": 1, **short, "L_over_D": _r(af0["L_over_D"], 2)}],
    }
    cdi0 = _wing_cdi_trim(layout, genes, genes.taper, genes.tip_twist_deg, cl_target=cl_target)
    bend0 = bend_index(genes.taper)
    j0 = cdi0 + BEND_PENALTY_MU * bend0
    plan_block: dict[str, Any] = {
        "kind": "planform",
        "method": "taban (Gen 0) — optimizasyon turu yok",
        "evaluations": 1,
        "iterations": 0,
        "J_before": _r(j0, 6),
        "J_after": _r(j0, 6),
        "CDi_before": _r(cdi0, 6),
        "CDi_after": _r(cdi0, 6),
        "taper_before": _r(genes.taper, 4),
        "taper_after": _r(genes.taper, 4),
        "twist_before_deg": _r(genes.tip_twist_deg, 3),
        "twist_after_deg": _r(genes.tip_twist_deg, 3),
        "bend_index_before": _r(bend0, 5),
        "bend_index_after": _r(bend0, 5),
        "mu": _r(BEND_PENALTY_MU, 5),
        "bounds": {key: [float(v[0]), float(v[1])] for key, v in PLANFORM_BOUNDS.items()},
        "global_bounds": {
            key: [float(v[0]), float(v[1])] for key, v in PLANFORM_BOUNDS.items()
        },
        "trace": [
            {
                "i": 1,
                "taper": _r(genes.taper, 4),
                "twist_deg": _r(genes.tip_twist_deg, 3),
                "J": _r(j0, 6),
                "CDi": _r(cdi0, 6),
            }
        ],
    }
    return air_block, plan_block


def evolve_morphology_series(
    generation_specs: Sequence[dict[str, Any]],
    *,
    base_genes: MorphGenes = BASE_GENES,
    cl_target: float = CL_TARGET,
    spanwise: int = 12,
    chordwise: int = 8,
    airfoil_maxiter: int = 24,
    planform_maxiter: int = 2,
    with_streamlines: bool = True,
    progress: Any = None,
) -> list[MorphologyReport]:
    """Sıralı nesil tanımlarından morfoloji serisini üretir (nesil başına 1 rapor).

    Args:
        generation_specs: Artan nesil sırasında ``{"generation": int,
            "geometry": {sözleşme alanları}, "source": {...}}`` sözlükleri
            (``collect_generation_specs`` çıktısı).
        base_genes: Gen 0 taban genleri (varsayılan NACA 0012, dikdörtgen).
        cl_target: Trim/NeuralFoil hedef taşıma katsayısı.
        spanwise, chordwise: VLM panel çözünürlüğü (tam uçak).
        airfoil_maxiter, planform_maxiter: Tur başına optimize edici iterasyon bütçesi.
        with_streamlines: VLM akış çizgilerini de hesapla (önizleme için).
        progress: ``callable(str)`` ilerleme bildirimi (isteğe bağlı).

    Returns:
        Nesil sırasına göre ``MorphologyReport`` listesi.
    """
    if not generation_specs:
        raise ValueError("evolve_morphology_series: en az bir nesil tanımı gerekli")
    notify = progress if callable(progress) else (lambda _msg: None)
    genes = base_genes
    air_rounds: list[dict[str, Any]] = []
    plan_rounds: list[dict[str, Any]] = []
    reports: list[MorphologyReport] = []
    for idx, spec in enumerate(generation_specs):
        generation = int(spec["generation"])
        geometry = spec["geometry"]
        if idx == 0:
            layout0 = layout_from_geometry(geometry, genes)
            air_block, plan_block = _baseline_blocks(generation, layout0, genes, cl_target)
        else:
            notify(f"  gen {generation:03d}: airfoil turu (Nelder-Mead)…")
            genes, air_block = optimize_airfoil_round(
                genes, cl_target=cl_target, maxiter=airfoil_maxiter
            )
            notify(
                f"  gen {generation:03d}: planform turu (Powell)… airfoil L/D "
                f"{air_block['L_over_D_before']:.2f} → {air_block['L_over_D_after']:.2f}"
            )
            layout_pf = layout_from_geometry(geometry, genes)
            genes, plan_block = optimize_planform_round(
                layout_pf, genes, maxiter=planform_maxiter, cl_target=cl_target
            )
        air_block["generation"] = generation
        plan_block["generation"] = generation
        air_rounds.append(air_block)
        plan_rounds.append(plan_block)
        layout = layout_from_geometry(geometry, genes)
        notify(f"  gen {generation:03d}: yoğun ağ + VLM (ΔCp, akış)…")
        mesh = tessellate(layout, genes)
        vlm = analyze_vlm(
            layout,
            genes,
            cl_target=cl_target,
            spanwise=spanwise,
            chordwise=chordwise,
            with_streamlines=with_streamlines,
        )
        cp_quads = map_panel_cp_to_quads(mesh, vlm)
        af = airfoil_eval(genes, cl_target=cl_target)
        cl = float(vlm["CL"])
        cdi = float(vlm["CDi"])
        cd_total = cdi + float(af["CD"]) if af["ok"] else float("nan")
        ld_total = cl / cd_total if math.isfinite(cd_total) and cd_total > 0 else float("nan")
        regions: list[str] = list(mesh["regions"])
        cp_panels = np.asarray(vlm["cp_panels"], dtype=float)
        streamlines_payload: list[list[list[float]]] = []
        if vlm["streamlines"] is not None:
            sl = np.asarray(vlm["streamlines"], dtype=float)
            for line_idx in range(sl.shape[0]):
                line = sl[line_idx].T  # (adım, 3)
                streamlines_payload.append(
                    [[_r(p[0], 2), _r(p[1], 2), _r(p[2], 2)] for p in line]
                )
        contract = _geometry_mapping(geometry)
        payload: dict[str, Any] = {
            "schema": MORPH_SCHEMA,
            "generation": generation,
            "source": copy.deepcopy(spec.get("source", {})),
            "genes": genes.to_dict(),
            "geometry": {
                "contract": {key: _r(val, 4) for key, val in contract.items()},
                "layout": layout.to_dict(),
            },
            "aero": {
                "vlm": {
                    "CL": _r(cl, 4),
                    "CDi": _r(cdi, 5),
                    "Cm": _r(vlm["Cm"], 5),
                    "alpha_trim_deg": _r(vlm["alpha_deg"], 3),
                    "L_over_D_total": _ropt(ld_total, 2),
                    "panels": int(vlm["panels"]),
                    "q_pa": _r(vlm["q_pa"], 2),
                    "resolution": [int(spanwise), int(chordwise)],
                    "velocity_mps": VELOCITY_REF,
                    "cp_min": _r(float(cp_panels.min()), 3),
                    "cp_max": _r(float(cp_panels.max()), 3),
                    "cp_mean": _r(float(cp_panels.mean()), 3),
                    "cp_note": "ΔCp = F_n/(q·A): VLM panel kuvvetinin normal bileşeni (üst yüzey +)",
                },
                "airfoil": {
                    "CL_target": _r(cl_target, 4),
                    "L_over_D": _r(af["L_over_D"], 2),
                    "alpha_deg": _ropt(af["alpha_deg"], 3),
                    "CD": _ropt(af["CD"], 5),
                    "confidence": _ropt(af["confidence"], 3),
                    "CL_max": _ropt(af["CL_max"], 3),
                    "Re": RE_REF,
                    "mach": MACH_REF,
                },
                "planform": {
                    "J": plan_block["J_after"],
                    "CDi_wing": plan_block["CDi_after"],
                    "bend_index": plan_block["bend_index_after"],
                    "mu": plan_block["mu"],
                },
            },
            "optimization": {
                "airfoil_rounds": copy.deepcopy(air_rounds),
                "planform_rounds": copy.deepcopy(plan_rounds),
            },
            "mesh": {
                "vertices": [[_r(c, _D_VERT) for c in row] for row in mesh["vertices"].tolist()],
                "quads": [[int(i) for i in quad] for quad in mesh["quads"].tolist()],
                "regions": regions,
                "cp": [
                    0.0 if reg not in LIFTING_GROUPS else _r(float(cp_quads[q]), _D_CP)
                    for q, reg in enumerate(regions)
                ],
                "counts": dict(mesh["counts"]),
            },
            "streamlines": streamlines_payload,
            "provenance": {
                "generator": "airframe.morphology (W5)",
                "schema": MORPH_SCHEMA,
                "coordinate_system": "x burun→kuyruk (+), y sağ kanat (+), z yukarı (+); metre",
                "fuselage_note": (
                    "Gövde/kanopi/lüle F-16 referans çizim oranlarıdır (sabit 15,03 m); "
                    "VLM taşıyıcı yüzey yöntemidir — gövde VLM'de yoktur"
                ),
                "aero_note": (
                    "VLM: AeroSandbox VortexLatticeMethod (kanat+kuyruk); profil: NeuralFoil; "
                    "akış çizgileri VLM hız alanından; ΔCp panel yüküdür (yüzey Cp dağılımı değil)"
                ),
                "opt_note": (
                    "Gen 0 = taban genler (NACA 0012, dikdörtgen); her sonraki nesil önceki "
                    "genlerden bir tur: airfoil Nelder-Mead (m,p,t) + planform Powell (taper, twist)"
                ),
                "deterministic": True,
            },
        }
        payload["sha256"] = _canonical_sha256(payload)
        reports.append(MorphologyReport(generation=generation, payload=payload))
    return reports


def collect_generation_specs(run_dirs: Sequence[str | Path]) -> list[dict[str, Any]]:
    """Gerçek koşum köklerinden nesil tanımlarını toplar (mesh + tanım izi).

    Her kök altında ``gen_NNN/aircraft_mesh.json`` aranır; sözleşme ölçüleri
    (açıklık, alan, süpürme, kuyruk hacmi) snapshot mesh'inden, ``cg_fraction``
    ve ``control_surface_scale`` varsa ``aircraft_def.json`` izinden okunur
    (yoksa varsayılan 0.31 / 1.0). Eski paketler (izsiz) de çalışır.
    """
    specs: list[dict[str, Any]] = []
    for raw in run_dirs:
        run_dir = Path(raw)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"koşum dizini bulunamadı: {run_dir}")
        def_path = run_dir / AIRCRAFT_DEF_FILENAME
        defn: dict[str, Any] = {}
        if def_path.is_file():
            loaded = json.loads(def_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defn = loaded
        geom_def = defn.get("geometry") if isinstance(defn.get("geometry"), dict) else {}
        gen_dirs = sorted(
            p
            for p in run_dir.iterdir()
            if p.is_dir() and p.name.startswith("gen_") and (p / "aircraft_mesh.json").is_file()
        )
        for gen_dir in gen_dirs:
            mesh = json.loads((gen_dir / "aircraft_mesh.json").read_text(encoding="utf-8"))
            meta = mesh.get("meta") if isinstance(mesh.get("meta"), dict) else {}
            wing = mesh.get("wing") if isinstance(mesh.get("wing"), dict) else {}
            geometry = {
                "wingspan_m": float(mesh.get("wing_span_m", geom_def.get("wingspan_m", 9.96))),
                "wing_area_m2": float(mesh.get("wing_area_m2", geom_def.get("wing_area_m2", 27.87))),
                "sweep_deg": float(
                    meta.get("sweep_deg", wing.get("sweep_deg", geom_def.get("sweep_deg", 40.0)))
                ),
                "tail_volume_ratio": float(
                    mesh.get(
                        "tail_volume_ratio",
                        meta.get("tail_volume_ratio", geom_def.get("tail_volume_ratio", 0.72)),
                    )
                ),
                "cg_fraction": float(geom_def.get("cg_fraction", 0.31)),
                "control_surface_scale": float(geom_def.get("control_surface_scale", 1.0)),
            }
            try:
                generation = int(mesh.get("generation", int(gen_dir.name.split("_")[1])))
            except (ValueError, IndexError):
                generation = int(gen_dir.name.split("_")[1])
            specs.append(
                {
                    "generation": generation,
                    "geometry": geometry,
                    "source": {
                        "run_dir": str(run_dir),
                        "mesh_file": str(gen_dir / "aircraft_mesh.json"),
                        "mesh_sha256": str(mesh.get("sha256", "")),
                        "aircraft_def_file": str(def_path) if def_path.is_file() else "",
                        "aircraft_id": str(mesh.get("aircraft_id", defn.get("aircraft_id", ""))),
                    },
                }
            )
    specs.sort(key=lambda item: int(item["generation"]))
    generations = [int(item["generation"]) for item in specs]
    if len(set(generations)) != len(generations):
        raise ValueError(f"aynı nesil numarası birden çok kez toplandı: {generations}")
    if not specs:
        raise ValueError("verilen köklerde aircraft_mesh.json içeren gen_NNN paketi yok")
    return specs


def _brief(payload: dict[str, Any]) -> dict[str, Any]:
    """Index özeti için nesil başına kısa satır."""
    genes = payload["genes"]
    vlm = payload["aero"]["vlm"]
    return {
        "generation": payload["generation"],
        "wingspan_m": payload["geometry"]["contract"].get("wingspan_m"),
        "wing_area_m2": payload["geometry"]["contract"].get("wing_area_m2"),
        "taper": genes["taper"],
        "tip_twist_deg": genes["tip_twist_deg"],
        "airfoil": genes["airfoil"]["name"],
        "L_over_D_airfoil": payload["aero"]["airfoil"]["L_over_D"],
        "CDi_vlm": vlm["CDi"],
        "L_over_D_total": vlm["L_over_D_total"],
        "alpha_trim_deg": vlm["alpha_trim_deg"],
        "J_planform": payload["aero"]["planform"]["J"],
        "quads": payload["mesh"]["counts"]["quads"],
        "vertices": payload["mesh"]["counts"]["vertices"],
        "sha256": payload["sha256"],
    }


def write_morphology_series(
    generation_specs: Sequence[dict[str, Any]],
    out_dir: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    """Seriyi hesaplar, ``morph_gNNN.json`` dosyalarını ve ``morph_index.json``ı yazar."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    reports = evolve_morphology_series(generation_specs, **kwargs)
    files: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for report in reports:
        name = f"morph_g{report.generation:03d}.json"
        report.write_json(out / name)
        files[str(report.generation)] = name
        rows.append(_brief(report.payload))
    index_payload: dict[str, Any] = {
        "schema": MORPH_SCHEMA,
        "kind": "index",
        "generations": rows,
        "files": files,
    }
    (out / "morph_index.json").write_text(
        json.dumps(index_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return index_payload


def _format_table(index_payload: dict[str, Any]) -> str:
    """Konsol özeti: nesil başına açıklık/alan/profil/L-D/ΔCp satırları."""
    header = (
        "gen | açıklık m | alan m² | taper | burulma° | profil       | L/D af | CDi VLM |"
        " L/D top | α°   | J planform"
    )
    lines = [header, "-" * len(header)]
    for row in index_payload["generations"]:
        ld_total = row["L_over_D_total"]
        lines.append(
            f"{row['generation']:>3} | {row['wingspan_m']:>9.2f} | {row['wing_area_m2']:>6.2f} |"
            f" {row['taper']:>5.3f} | {row['tip_twist_deg']:>7.2f} | {row['airfoil']:<12} |"
            f" {row['L_over_D_airfoil']:>6.1f} | {row['CDi_vlm']:>7.5f} |"
            f" {ld_total if ld_total is not None else float('nan'):>7.1f} |"
            f" {row['alpha_trim_deg']:>4.1f} | {row['J_planform']:.5f}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m airframe.morphology --from-run ... --out-dir ...``."""
    parser = argparse.ArgumentParser(
        prog="python -m airframe.morphology",
        description="W5 — 3B morfoloji serisi (AeroSandbox VLM + NeuralFoil + optimizasyon turları)",
    )
    parser.add_argument(
        "--from-run",
        action="append",
        required=True,
        help="koşum kökü (artifacts/gen0_run ...); birden çok kez verilebilir",
    )
    parser.add_argument("--out-dir", default="artifacts/w5_morph", help="sidecar çıktı dizini")
    parser.add_argument("--cl-target", type=float, default=CL_TARGET)
    parser.add_argument("--airfoil-maxiter", type=int, default=24)
    parser.add_argument("--planform-maxiter", type=int, default=2)
    parser.add_argument("--no-streamlines", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    def _progress(message: str) -> None:
        if not args.quiet:
            print(message, flush=True)

    specs = collect_generation_specs(args.from_run)
    _progress(
        f"W5 morfoloji: {len(specs)} nesil ("
        + ", ".join(f"gen {s['generation']:03d}" for s in specs)
        + ")"
    )
    index_payload = write_morphology_series(
        specs,
        args.out_dir,
        cl_target=args.cl_target,
        airfoil_maxiter=args.airfoil_maxiter,
        planform_maxiter=args.planform_maxiter,
        with_streamlines=not args.no_streamlines,
        progress=_progress,
    )
    print(_format_table(index_payload))
    print(f"yazıldı: {Path(args.out_dir) / 'morph_index.json'}")
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
