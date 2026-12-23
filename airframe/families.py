"""W11-FAMILIES — fütüristik aile presetleri (``aircraft_def`` v1.2.0, genom v2).

Plan ``docs/w11_plan.md`` §2.6 + §1 + §5: farklı konfigürasyon düzenleri için
tam ``aircraft_def`` v1.2.0 sözlükleri (``topology``, ``control_surfaces``,
``mass_balance``, ``planform.stations``, ``tails``, ``fuselage``, ``propulsion``,
``morph_genes``) sunar. Her preset, ``DEFAULT_LIMIT_BOX`` içinde kalır ve
``airframe/screening.py::screen_definition`` kapısından geçecek biçimde
boyutlandırılmıştır (ölçümler ve gerekçeler aşağıda).

Birincil aileler (ekran hedefli; uçuş doğrulaması entegrasyon/W12 kapsamı)
-----------------------------------------------------------------------
* ``conventional`` — F-16 sınıfı v2 bloklu düzen: 3 istasyonlu trapez kanat
  (b=10.4 m, S=28 m², sweep 40°, taper 0.45, uç burulması −2°), klasik yatay
  kuyruk + dikey fin, ayrı elevator/aileron/rudder yüzeyleri, tek motor.
* ``flying_wing`` — tailless uçan kanat (b=13 m, S=21 m², sweep 45°, taper
  0.55, uç burulması −3°, kamber 0.02, cg 0.25): iki elevon
  (elevator+aileron ±0.6), Kulfan CST uç profili (``KULFAN_CAMBERED_2``),
  gövde bloğu yok (AeroBuildup'ta uzun tüp gövde statik marjı bozar), küçük
  winglet (0.5 m, 75°) yanal kararlılık (Cnb > 0, Cnr < 0) ve holland roll
  için; twist morfingi (statik, 4°) genom alanı olarak işaretlidir.
* ``v_tail`` — V-kuyruk: toplam 12 m² eğik fin (iki panel 6+6 m², span 7 m,
  cant 45°, kol 4.8 m, taper 0.42); iki ruddervator (elevator ortak, rudder
  diferansiyel) + kanatta iki aileron (roll kanalı).
* ``canard`` — canard düzeni: yüksek AR delta-benzeri kanat (b=18 m, S=28 m²,
  sweep 44°, taper 0.3, uç burulması −2°, kamber 0.02, cg 0.25), küçük canard
  (1.2 m², span 1.2 m; TE-yukarı elevator −1), kanat aileronları ve dikey
  fin/rudder; kısa ince gövde (L=0.8·span=14.4 m, 0.7×0.65 m kesit). Box
  içinde (cg=0.25) SM ≥ 0.02 ancak yüksek AR + küçük canard + kısa gövde ile
  mümkündür: düşük AR'li (AR≈3.9) delta kanatta 1.2 m² canard + 7.8 m ince
  gövde bile SM'yi −0.09'a çeker (ölçüm; b15/S26/t.4/sweep45/arc1.2 → −0.092).

İkincil aileler (şema + kutu + ekran hedefli; uçuşları W12/Tier-2 kapsamı)
-------------------------------------------------------------------------
* ``tandem`` — ana kanat + arkada ikinci taşıyıcı kanat (9.5 m², kol 4.6 m,
  cg 0.37), dikey fin, motor 2×.
* ``bwb`` — blended wing body: kalın profilli (t 16→11) geniş kök, tailless
  elevonlar + küçük fin/rudder.
* ``boxwing`` — ana kanat + üst/arka ikinci kanat (8 m², kol 4.7 m; elevator
  bu yüzeyi sürer) + dikey fin, cg 0.38.
* ``lifting_body`` — kısa-geniş gövde (6.5 m × 1.6 m × 1.0 m) + kalın delta
  kanat (b=13 m, S=30 m², sweep 45°, taper 0.25), elevonlar + fin/rudder.

Kullanım (diğer ajanlar için)
-----------------------------
* ``FAMILIES[layout]`` → tam ``aircraft_def`` sözlüğü (şablon kimlik
  ``jet_<layout>_g000``, ``generation=0``). Doğrudan mutasyona uğratmayın;
  kopya için ``family_definition(layout, generation=..., aircraft_id=...)``.
* ``family_definition`` derin kopya döndürür, ``aircraft_id`` (verilmezse
  ``jet_<layout>_g<generation:03d>``) ve ``generation`` alanlarını günceller;
  bilinmeyen düzen Türkçe ``ValueError`` (geçerli liste ile).
* ``next_family(layout)`` deterministik döngü: ``FAMILY_ORDER`` sırası
  (conventional → flying_wing → v_tail → canard → tandem → bwb → boxwing →
  lifting_body → conventional); topoloji morfingi (``morphology.morph_step``)
  ve CLI zincir başlangıcı bunu kullanır.
* ``list_families()`` her aile için ``{"layout", "family", "description",
  "mixer", "aircraft_id"}`` özetini döndürür (``mixer`` = ``fcs_mixer``
  sözleşmesi; ör. flying_wing → ``tailless_elevon``).

Notlar
------
* Uçan kanatta ``fuselage`` bloğu bilinçli olarak yoktur (plan §2.6; AERO
  notu: gövde eklenince SM düşer); kütle bütçesi pod zarfını kendisi türetir.
  Diğer tüm ailelerde ``fuselage.sections`` açıktır.
* ``mass_balance.cg_fraction`` her preset'te ``geometry.cg_fraction`` ile
  aynıdır (tasarım CG'si kütle bütçesine/XML'e sabitlenir; aero modeli de
  aynı değeri kullanır).
* Kanat istasyonlarında ``le_x_m`` genom v2 kuralına uyar: x ileri +, uçta
  geriye süpürme negatif; ``z_m`` dihedral ile tutarlı (yukarı +).
* Tüm sayılar deterministiktir; rastgelelik/ortam bağımlılığı yoktur.

Ölçüm özeti (``screen_definition``; 2026-12-23, AeroSandbox 4.2.10)
-------------------------------------------------------------------
layout          SM     α_trim  δe_trim  L/D    CL_app  T/W   boş/MTOW   ekran
conventional    0.241   4.75°   −3.48°  14.1   0.487   0.65  6400/12000  geçti
flying_wing     0.245   7.39°   −5.49°  32.0   0.449   0.29  2900/4200   geçti
v_tail          0.167   4.75°   −2.03°  14.1   0.487   0.65  6400/12000  geçti
canard          0.060   3.73°   −4.29°  29.5   0.461   0.82  5200/9500   geçti
tandem          0.333   4.05°   −5.97°  14.2   0.561   1.29  6400/12000  geçti
bwb             0.055   6.64°   −4.55°  22.7   0.487   0.67  6800/11500  geçti
boxwing         0.315   3.88°   −5.99°  14.3   0.592   1.35  6200/11500  geçti
lifting_body    0.052   6.65°   −3.88°  20.4   0.426   0.77  5600/10000  geçti

Uçan kanat winglet'i (0.5 m, cant 75°): winglet'siz dihedral 2°'de Cnb ≈
−0.0003 (holland roll ωn² ≤ 0 → ekran reddi); winglet ile Cnb = +0.0013,
Cnr = −0.0029, Clb = −0.013 (ölçüm). Canard'da Cnb = +0.057, Cnr = −0.035.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from .fcs_mixer import layout_mixer
from .kulfan import kulfan_preset_spec

__all__ = [
    "FAMILIES",
    "FAMILY_ORDER",
    "PRIMARY_FAMILIES",
    "SECONDARY_FAMILIES",
    "family_definition",
    "list_families",
    "next_family",
]

#: Birincil aileler (plan §2.6/§5: şema + ekran hedefli; bu modülde hepsi geçer).
PRIMARY_FAMILIES: tuple[str, ...] = ("conventional", "flying_wing", "v_tail", "canard")

#: İkincil aileler (şema + kutu + ekran hedefli; uçuş doğrulaması W12/Tier-2).
SECONDARY_FAMILIES: tuple[str, ...] = ("tandem", "bwb", "boxwing", "lifting_body")

#: Deterministik aile döngüsü sırası (``next_family`` bu sırayı izler).
FAMILY_ORDER: tuple[str, ...] = PRIMARY_FAMILIES + SECONDARY_FAMILIES

#: Aile türü etiketleri (``list_families()["family"]``).
_FAMILY_KIND: dict[str, str] = {
    **{layout: "primary" for layout in PRIMARY_FAMILIES},
    **{layout: "secondary" for layout in SECONDARY_FAMILIES},
}

#: Türkçe tek satırlık aile açıklamaları (``list_families()``).
_DESCRIPTIONS: dict[str, str] = {
    "conventional": (
        "F-16 sınıfı konvansiyonel düzen: 3 istasyonlu trapez kanat, klasik yatay "
        "kuyruk + dikey fin, ayrı elevator/aileron/rudder yüzeyleri, tek motor."
    ),
    "flying_wing": (
        "Tailless uçan kanat: iki elevon (elevator+aileron ±0.6), Kulfan CST uç profili, "
        "küçük winglet (0.5 m, 75°), gövde bloğu yok; statik twist morfingi işaretli."
    ),
    "v_tail": (
        "V-kuyruk: iki eğik fin (toplam 12 m², cant 45°) üzerinde ruddervator "
        "(elevator ortak + rudder diferansiyel) ve kanatta iki aileron."
    ),
    "canard": (
        "Canard düzeni: küçük ön yüzey (1.2 m², TE-yukarı elevator), yüksek AR "
        "delta-benzeri kanat, aileronlar ve dikey fin/rudder; kısa ince gövde."
    ),
    "tandem": (
        "Tandem kanat: ana kanat + arkada ikinci taşıyıcı kanat (9.5 m², kol 4.6 m; "
        "elevator bu yüzeyi sürer), dikey fin, iki motor."
    ),
    "bwb": (
        "Blended wing body: kalın profilli (t 16→11) geniş kök, tailless elevonlar "
        "ve küçük dikey fin/rudder; gövde bloğu yok."
    ),
    "boxwing": (
        "Kutu kanat: ana kanat + üst/arka ikinci kanat (8 m², kol 4.7 m; elevator bu "
        "yüzeyi sürer) ve dikey fin, cg 0.38."
    ),
    "lifting_body": (
        "Lifting body: kısa-geniş gövde (6.5 × 1.6 × 1.0 m) + kalın delta kanat, "
        "elevonlar ve dikey fin/rudder."
    ),
}


# =============================================================================
# 1) Yardımcı kurucular (istasyon, gövde, itki, kontrol yüzeyi)
# =============================================================================


def _stations(
    *,
    span_m: float,
    area_m2: float,
    taper: float,
    sweep_deg: float,
    twist_tip_deg: float,
    camber: float,
    t_root: float,
    t_tip: float,
    n_stations: int,
    dihedral_deg: float = 2.0,
    camber_pos: float = 0.4,
    twist_root_deg: float = 0.0,
    tip_airfoil: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Trapez kanadı v2 ``planform.stations`` listesine çevirir (kökten uca).

    ``le_x_m`` işareti genom v2 kuralıdır (x ileri +; geriye süpürme → uçta
    negatif), ``z_m`` dihedral ile tutarlıdır (yukarı +). Profil: her istasyon
    ``naca4`` nesnesi; ``tip_airfoil`` verilirse uç istasyonda o (ör. Kulfan
    CST) kullanılır.
    """
    root_chord = 2.0 * area_m2 / (span_m * (1.0 + taper))
    tip_chord = root_chord * taper
    tan_sweep = math.tan(math.radians(sweep_deg))
    tan_dihedral = math.tan(math.radians(dihedral_deg))
    out: list[dict[str, Any]] = []
    for index in range(n_stations):
        y_frac = index / (n_stations - 1)
        chord = root_chord + (tip_chord - root_chord) * y_frac
        thickness = t_root + (t_tip - t_root) * y_frac
        airfoil: dict[str, Any] = {
            "kind": "naca4", "m": float(camber), "p": float(camber_pos),
            "t": round(thickness, 4),
        }
        if index == n_stations - 1 and tip_airfoil is not None:
            airfoil = copy.deepcopy(tip_airfoil)
        out.append({
            "y_frac": round(y_frac, 6),
            "chord_m": round(chord, 5),
            "le_x_m": round(-tan_sweep * y_frac * span_m / 2.0, 5),
            "z_m": round(tan_dihedral * y_frac * span_m / 2.0, 5),
            "twist_deg": round(twist_root_deg + (twist_tip_deg - twist_root_deg) * y_frac, 4),
            "airfoil": airfoil,
        })
    return out


def _fuselage(
    length_m: float, width_m: float, height_m: float, *, wide_at: float = 0.35
) -> dict[str, Any]:
    """5 kesitli gövde zarfı (``fuselage.sections``; x_frac 0 burun → 1 kuyruk)."""
    return {
        "length_m": round(length_m, 4),
        "max_width_m": round(width_m, 4),
        "max_height_m": round(height_m, 4),
        "sections": [
            {"x_frac": 0.0, "width_m": round(0.25 * width_m, 4),
             "height_m": round(0.25 * height_m, 4), "z_offset_m": 0.0},
            {"x_frac": 0.25, "width_m": round(0.90 * width_m, 4),
             "height_m": round(0.90 * height_m, 4), "z_offset_m": 0.0},
            {"x_frac": wide_at, "width_m": round(width_m, 4),
             "height_m": round(height_m, 4), "z_offset_m": 0.0},
            {"x_frac": 0.75, "width_m": round(0.85 * width_m, 4),
             "height_m": round(0.85 * height_m, 4), "z_offset_m": 0.0},
            {"x_frac": 1.0, "width_m": round(0.20 * width_m, 4),
             "height_m": round(0.20 * height_m, 4), "z_offset_m": 0.0},
        ],
    }


def _propulsion(
    layout: str, thrust_n: float, count: int = 1, *, pusher: bool = False
) -> dict[str, Any]:
    """İtki birimleri bloğu (``units[].vector_deg = [0, 0]``; TVC W12'de)."""
    units: list[dict[str, Any]] = []
    for index in range(count):
        units.append({
            "name": "pusher_0" if (pusher and index == 0) else f"engine_{index}",
            "thrust_n": float(thrust_n),
            "type": "turbofan",
            "count": 1,
            "vector_deg": [0.0, 0.0],
        })
    return {"layout": layout, "units": units}


def _surface(
    name: str,
    kind: str,
    surface: str,
    *,
    side: str = "both",
    span_frac: tuple[float, float] = (0.50, 0.98),
    chord_frac: tuple[float, float] = (0.66, 0.98),
    deflection_max_deg: float = 25.0,
    mix: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Tek ``control_surfaces`` öğesi (v1.2 şemasına birebir uyumlu)."""
    return {
        "name": name,
        "kind": kind,
        "surface": surface,
        "side": side,
        "span_frac": [float(span_frac[0]), float(span_frac[1])],
        "chord_frac": [float(chord_frac[0]), float(chord_frac[1])],
        "deflection_max_deg": float(deflection_max_deg),
        "mix": dict(mix or {}),
    }


def _elevator_ailerons_rudder(
    *, span: tuple[float, float] = (0.50, 0.98), dmax: float = 25.0
) -> list[dict[str, Any]]:
    """Klasik düzen yüzeyleri: elevator (htail) + sol/sağ aileron + rudder."""
    return [
        _surface("elevator", "elevator", "htail", side="both", span_frac=(0.08, 0.92),
                 chord_frac=(0.62, 0.98), deflection_max_deg=dmax, mix={"elevator": 1.0}),
        _surface("aileron_left", "aileron", "wing", side="left", span_frac=span,
                 chord_frac=(0.66, 0.98), deflection_max_deg=dmax, mix={"aileron": 1.0}),
        _surface("aileron_right", "aileron", "wing", side="right", span_frac=span,
                 chord_frac=(0.66, 0.98), deflection_max_deg=dmax, mix={"aileron": -1.0}),
        _surface("rudder", "rudder", "vtail", side="center", span_frac=(0.10, 0.88),
                 chord_frac=(0.60, 0.98), deflection_max_deg=dmax, mix={"rudder": 1.0}),
    ]


def _elevons(
    *, span: tuple[float, float] = (0.45, 0.98), dmax: float = 28.0
) -> list[dict[str, Any]]:
    """Tailless elevon çifti: elevator ±0.6 ortak, aileron ±0.6 diferansiyel."""
    return [
        _surface("elevon_left", "elevon", "wing", side="left", span_frac=span,
                 chord_frac=(0.62, 0.98), deflection_max_deg=dmax,
                 mix={"elevator": 0.6, "aileron": 0.6}),
        _surface("elevon_right", "elevon", "wing", side="right", span_frac=span,
                 chord_frac=(0.62, 0.98), deflection_max_deg=dmax,
                 mix={"elevator": 0.6, "aileron": -0.6}),
    ]


# =============================================================================
# 2) Aile presetleri (layout → tam aircraft_def v1.2.0 sözlüğü)
# =============================================================================


def _conventional() -> dict[str, Any]:
    """F-16 sınıfı konvansiyonel aile (v2 bloklu; tek motor, 3 istasyonlu kanat)."""
    span, area, taper, sweep = 10.4, 28.0, 0.45, 40.0
    return {
        "aircraft_id": "jet_conventional_g000",
        "generation": 0,
        "topology": {"layout": "conventional"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            # V_H = S_h·l_h / (S·MAC) = 7.0·5.0 / (28·2.82) ≈ 0.44
            "tail_volume_ratio": 0.44,
            "gear_height_m": 2.0,
            "cg_fraction": 0.31,
            "control_surface_scale": 1.1,
        },
        "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.11, "taper": taper,
            "tip_twist_deg": -2.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-2.0,
                camber=0.02, t_root=0.12, t_tip=0.10, n_stations=3, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "conventional", "hstab_area_m2": 7.0, "vstab_area_m2": 5.0,
            "canard_area_m2": 0.0, "span_m": 5.2, "arm_m": 5.0, "sweep_deg": 30.0,
            "dihedral_deg": 0.0, "taper": 0.55, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        "fuselage": _fuselage(15.6, 1.3, 1.15),
        "propulsion": _propulsion("single", 76000.0),
        "control_surfaces": _elevator_ailerons_rudder(span=(0.50, 0.98), dmax=25.0),
        "mass_balance": {"cg_fraction": 0.31},
    }


def _flying_wing() -> dict[str, Any]:
    """Tailless uçan kanat (elevon ±0.6, Kulfan CST uç profili, küçük winglet)."""
    span, area, taper, sweep = 13.0, 21.0, 0.55, 45.0
    return {
        "aircraft_id": "jet_flying_wing_g000",
        "generation": 0,
        "topology": {"layout": "flying_wing"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            "tail_volume_ratio": 0.0,
            "gear_height_m": 1.5,
            "cg_fraction": 0.25,
            "control_surface_scale": 1.3,
        },
        "mass": {"empty_kg": 2900.0, "mtow_kg": 4200.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 12000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.10, "taper": taper,
            "tip_twist_deg": -3.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-3.0,
                camber=0.02, t_root=0.10, t_tip=0.10, n_stations=5, dihedral_deg=2.0,
                tip_airfoil=kulfan_preset_spec("kulfan_cambered_2"),
            ),
            "dihedral_deg": 2.0,
            "winglet": {"height_m": 0.5, "cant_deg": 75.0, "toe_deg": 0.0, "sweep_deg": 45.0},
        },
        "tails": {
            "kind": "tailless", "hstab_area_m2": 0.0, "vstab_area_m2": 0.0,
            "canard_area_m2": 0.0, "span_m": 0.0, "arm_m": 0.0, "sweep_deg": sweep,
            "dihedral_deg": 2.0, "taper": taper, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        # Gövde bloğu yok: tailless uçan kanat gövdesiz modellenir (AERO notu).
        "propulsion": _propulsion("pusher", 12000.0, pusher=True),
        "control_surfaces": _elevons(span=(0.45, 0.98), dmax=28.0),
        "morphing": {"enabled": True, "axis": "twist", "range_deg": 4.0, "mode": "static"},
        "mass_balance": {"cg_fraction": 0.25},
    }


def _v_tail() -> dict[str, Any]:
    """V-kuyruk: iki ruddervator (12 m² eğik fin, cant 45°) + iki aileron."""
    span, area, taper, sweep = 10.4, 28.0, 0.45, 40.0
    return {
        "aircraft_id": "jet_v_tail_g000",
        "generation": 0,
        "topology": {"layout": "v_tail"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            # V_H ≈ (S_vtopl·cos 45°)·l / (S·MAC) = 8.49·4.8 / (28·2.82) ≈ 0.52
            "tail_volume_ratio": 0.52,
            "gear_height_m": 2.0,
            "cg_fraction": 0.31,
            "control_surface_scale": 1.1,
        },
        "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.11, "taper": taper,
            "tip_twist_deg": -2.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-2.0,
                camber=0.02, t_root=0.12, t_tip=0.10, n_stations=3, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "v_tail", "hstab_area_m2": 6.0, "vstab_area_m2": 6.0,
            "canard_area_m2": 0.0, "span_m": 7.0, "arm_m": 4.8, "sweep_deg": 35.0,
            "dihedral_deg": 0.0, "taper": 0.42, "thickness_ratio": 0.09, "fin_cant_deg": 45.0,
        },
        "fuselage": _fuselage(15.6, 1.3, 1.15),
        "propulsion": _propulsion("single", 76000.0),
        "control_surfaces": [
            _surface("left_ruddervator", "ruddervator", "vtail", side="left",
                     span_frac=(0.12, 0.88), chord_frac=(0.62, 0.98), deflection_max_deg=25.0,
                     mix={"elevator": 1.0, "rudder": -1.0}),
            _surface("right_ruddervator", "ruddervator", "vtail", side="right",
                     span_frac=(0.12, 0.88), chord_frac=(0.62, 0.98), deflection_max_deg=25.0,
                     mix={"elevator": 1.0, "rudder": 1.0}),
            _surface("aileron_left", "aileron", "wing", side="left", span_frac=(0.50, 0.98),
                     chord_frac=(0.66, 0.98), deflection_max_deg=25.0, mix={"aileron": 1.0}),
            _surface("aileron_right", "aileron", "wing", side="right", span_frac=(0.50, 0.98),
                     chord_frac=(0.66, 0.98), deflection_max_deg=25.0, mix={"aileron": -1.0}),
        ],
        "mass_balance": {"cg_fraction": 0.31},
    }


def _canard() -> dict[str, Any]:
    """Canard: küçük ön yüzey (1.2 m²) + yüksek AR delta-benzeri kanat + fin."""
    span, area, taper, sweep = 18.0, 28.0, 0.30, 44.0
    return {
        "aircraft_id": "jet_canard_g000",
        "generation": 0,
        "topology": {"layout": "canard"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            # Canard hacim oranı V_c = S_c·l_c / (S·MAC) = 1.2·6.30 / (28·1.707) ≈ 0.16
            "tail_volume_ratio": 0.16,
            "gear_height_m": 1.8,
            "cg_fraction": 0.25,
            "control_surface_scale": 1.2,
        },
        "mass": {"empty_kg": 5200.0, "mtow_kg": 9500.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.105, "taper": taper,
            "tip_twist_deg": -2.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-2.0,
                camber=0.02, t_root=0.11, t_tip=0.10, n_stations=4, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "canard", "hstab_area_m2": 0.0, "vstab_area_m2": 4.5,
            "canard_area_m2": 1.2, "span_m": 1.2, "arm_m": 4.2, "sweep_deg": 30.0,
            "dihedral_deg": 0.0, "taper": 0.45, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        "fuselage": _fuselage(14.4, 0.7, 0.65, wide_at=0.30),
        "propulsion": _propulsion("single", 76000.0),
        "control_surfaces": [
            _surface("canard", "canard", "canard", side="both", span_frac=(0.10, 0.90),
                     chord_frac=(0.60, 0.98), deflection_max_deg=30.0,
                     mix={"elevator": -1.0}),
            _surface("aileron_left", "aileron", "wing", side="left", span_frac=(0.50, 0.98),
                     chord_frac=(0.68, 0.98), deflection_max_deg=25.0, mix={"aileron": 1.0}),
            _surface("aileron_right", "aileron", "wing", side="right", span_frac=(0.50, 0.98),
                     chord_frac=(0.68, 0.98), deflection_max_deg=25.0, mix={"aileron": -1.0}),
            _surface("rudder", "rudder", "vtail", side="center", span_frac=(0.10, 0.85),
                     chord_frac=(0.60, 0.98), deflection_max_deg=25.0, mix={"rudder": 1.0}),
        ],
        "mass_balance": {"cg_fraction": 0.25},
    }


def _tandem() -> dict[str, Any]:
    """Tandem kanat: ana kanat + arkada ikinci taşıyıcı kanat (9.5 m²), fin."""
    span, area, taper, sweep = 10.4, 27.0, 0.50, 32.0
    return {
        "aircraft_id": "jet_tandem_g000",
        "generation": 0,
        "topology": {"layout": "tandem"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            # V_H = 9.5·4.6 / (27·2.693) ≈ 0.60
            "tail_volume_ratio": 0.60,
            "gear_height_m": 2.0,
            "cg_fraction": 0.37,
            "control_surface_scale": 1.1,
        },
        "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
        "engine": {"type": "turbofan", "count": 2, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.11, "taper": taper,
            "tip_twist_deg": -1.5,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-1.5,
                camber=0.02, t_root=0.12, t_tip=0.10, n_stations=4, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "conventional", "hstab_area_m2": 9.5, "vstab_area_m2": 4.8,
            "canard_area_m2": 0.0, "span_m": 7.6, "arm_m": 4.6, "sweep_deg": 30.0,
            "dihedral_deg": 0.0, "taper": 0.50, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        "fuselage": _fuselage(13.5, 1.3, 1.15),
        "propulsion": _propulsion("twin_fuselage", 76000.0, 2),
        "control_surfaces": _elevator_ailerons_rudder(span=(0.50, 0.98), dmax=25.0),
        "mass_balance": {"cg_fraction": 0.37},
    }


def _bwb() -> dict[str, Any]:
    """Blended wing body: kalın profilli tailless gövde-kanat + elevonlar + fin."""
    span, area, taper, sweep = 14.0, 34.0, 0.28, 40.0
    return {
        "aircraft_id": "jet_bwb_g000",
        "generation": 0,
        "topology": {"layout": "bwb"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            "tail_volume_ratio": 0.0,
            "gear_height_m": 2.0,
            "cg_fraction": 0.25,
            "control_surface_scale": 1.3,
        },
        "mass": {"empty_kg": 6800.0, "mtow_kg": 11500.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.135, "taper": taper,
            "tip_twist_deg": -3.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-3.0,
                camber=0.02, t_root=0.16, t_tip=0.11, n_stations=4, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "tailless", "hstab_area_m2": 0.0, "vstab_area_m2": 4.0,
            "canard_area_m2": 0.0, "span_m": 0.0, "arm_m": 4.5, "sweep_deg": 35.0,
            "dihedral_deg": 0.0, "taper": 0.50, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        # BWB gövdesiz (blended) modellenir; kütle bütçesi pod zarfını türetir.
        "propulsion": _propulsion("single", 76000.0),
        "control_surfaces": _elevons(span=(0.45, 0.98), dmax=28.0) + [
            _surface("rudder", "rudder", "vtail", side="center", span_frac=(0.10, 0.88),
                     chord_frac=(0.60, 0.98), deflection_max_deg=25.0, mix={"rudder": 1.0}),
        ],
        "mass_balance": {"cg_fraction": 0.25},
    }


def _boxwing() -> dict[str, Any]:
    """Kutu kanat: ana kanat + üst/arka ikinci kanat (8 m²) + dikey fin."""
    span, area, taper, sweep = 10.2, 26.0, 0.55, 28.0
    return {
        "aircraft_id": "jet_boxwing_g000",
        "generation": 0,
        "topology": {"layout": "boxwing"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            # V_H = 8.0·4.7 / (26·2.616) ≈ 0.55
            "tail_volume_ratio": 0.55,
            "gear_height_m": 2.0,
            "cg_fraction": 0.38,
            "control_surface_scale": 1.1,
        },
        "mass": {"empty_kg": 6200.0, "mtow_kg": 11500.0},
        "engine": {"type": "turbofan", "count": 2, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.11, "taper": taper,
            "tip_twist_deg": -1.5,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-1.5,
                camber=0.02, t_root=0.12, t_tip=0.10, n_stations=4, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "conventional", "hstab_area_m2": 8.0, "vstab_area_m2": 4.8,
            "canard_area_m2": 0.0, "span_m": 10.2, "arm_m": 4.7, "sweep_deg": 28.0,
            "dihedral_deg": 0.0, "taper": 0.55, "thickness_ratio": 0.10, "fin_cant_deg": 0.0,
        },
        "fuselage": _fuselage(13.0, 1.25, 1.1),
        "propulsion": _propulsion("twin_fuselage", 76000.0, 2),
        "control_surfaces": _elevator_ailerons_rudder(span=(0.50, 0.98), dmax=25.0),
        "mass_balance": {"cg_fraction": 0.38},
    }


def _lifting_body() -> dict[str, Any]:
    """Lifting body: kısa-geniş gövde + kalın delta kanat, elevonlar + fin."""
    span, area, taper, sweep = 13.0, 30.0, 0.25, 45.0
    return {
        "aircraft_id": "jet_lifting_body_g000",
        "generation": 0,
        "topology": {"layout": "lifting_body"},
        "geometry": {
            "wingspan_m": span,
            "wing_area_m2": area,
            "sweep_deg": sweep,
            "tail_volume_ratio": 0.0,
            "gear_height_m": 1.8,
            "cg_fraction": 0.25,
            "control_surface_scale": 1.3,
        },
        "mass": {"empty_kg": 5600.0, "mtow_kg": 10000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
        "morph_genes": {
            "camber": 0.02, "camber_pos": 0.4, "thickness": 0.13, "taper": taper,
            "tip_twist_deg": -3.0,
        },
        "planform": {
            "stations": _stations(
                span_m=span, area_m2=area, taper=taper, sweep_deg=sweep, twist_tip_deg=-3.0,
                camber=0.02, t_root=0.15, t_tip=0.11, n_stations=4, dihedral_deg=2.0,
            ),
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "tailless", "hstab_area_m2": 0.0, "vstab_area_m2": 3.0,
            "canard_area_m2": 0.0, "span_m": 0.0, "arm_m": 4.0, "sweep_deg": 35.0,
            "dihedral_deg": 0.0, "taper": 0.50, "thickness_ratio": 0.09, "fin_cant_deg": 0.0,
        },
        "fuselage": _fuselage(6.5, 1.6, 1.0, wide_at=0.50),
        "propulsion": _propulsion("single", 76000.0),
        "control_surfaces": _elevons(span=(0.45, 0.98), dmax=28.0) + [
            _surface("rudder", "rudder", "vtail", side="center", span_frac=(0.10, 0.88),
                     chord_frac=(0.60, 0.98), deflection_max_deg=25.0, mix={"rudder": 1.0}),
        ],
        "mass_balance": {"cg_fraction": 0.25},
    }


# =============================================================================
# 3) Genel API
# =============================================================================

#: layout adı → tam ``aircraft_def`` v1.2.0 sözlüğü (``FAMILY_ORDER`` sırasında).
FAMILIES: dict[str, dict[str, Any]] = {
    "conventional": _conventional(),
    "flying_wing": _flying_wing(),
    "v_tail": _v_tail(),
    "canard": _canard(),
    "tandem": _tandem(),
    "bwb": _bwb(),
    "boxwing": _boxwing(),
    "lifting_body": _lifting_body(),
}

#: Geçerli aile adları (hata mesajlarında kullanılır).
_VALID_LIST_TEXT: str = ", ".join(FAMILY_ORDER)


def family_definition(
    layout: str, *, generation: int = 0, aircraft_id: str | None = None
) -> dict[str, Any]:
    """Aile presetinin bağımsız (derin kopya) ``aircraft_def`` sözlüğünü döndürür.

    Args:
        layout: ``FAMILY_ORDER`` içindeki aile adı (ör. ``"flying_wing"``).
        generation: Nesil numarası (≥ 0 tam sayı); ``aircraft_id`` verilmezse
            kimlik ``jet_<layout>_g<generation:03d>`` olur.
        aircraft_id: İsteğe bağlı açık kimlik (boş olmayan dizge).

    Returns:
        ``FAMILIES[layout]`` derin kopyası; ``aircraft_id`` ve ``generation``
        güncellenmiş tam ``aircraft_def`` v1.2.0 sözlüğü. Döndürülen sözlüğü
        değiştirmek ``FAMILIES`` içeriğini etkilemez.

    Raises:
        ValueError: ``layout`` bilinmiyorsa, ``generation`` negatif/tam sayı
            değilse ya da ``aircraft_id`` boş/geçersizse (Türkçe mesaj).
    """
    if not isinstance(layout, str) or layout not in FAMILIES:
        raise ValueError(
            f"bilinmeyen aile düzeni: {layout!r}; geçerli aileler: {_VALID_LIST_TEXT}"
        )
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
        raise ValueError(
            f"generation 0 veya daha büyük bir tam sayı olmalı: {generation!r}"
        )
    if aircraft_id is not None and (
        not isinstance(aircraft_id, str) or not aircraft_id.strip()
    ):
        raise ValueError(
            f"aircraft_id boş olmayan bir dizge ya da None olmalı: {aircraft_id!r}"
        )
    definition = copy.deepcopy(FAMILIES[layout])
    definition["aircraft_id"] = (
        aircraft_id.strip() if aircraft_id is not None
        else f"jet_{layout}_g{generation:03d}"
    )
    definition["generation"] = generation
    return definition


def list_families() -> list[dict[str, Any]]:
    """Tüm ailelerin özet listesini ``FAMILY_ORDER`` sırasında döndürür.

    Her öğe ``{"layout", "family": "primary"|"secondary", "description",
    "mixer", "aircraft_id"}`` içerir; ``mixer`` ``fcs_mixer.layout_mixer``
    sözleşmesinden gelir (ör. ``conventional``, ``tailless_elevon``,
    ``ruddervator``, ``canard_elevon``). Liste ve sözlükler her çağrıda yeni
    üretilir (iç durum mutasyona uğratılamaz).
    """
    out: list[dict[str, Any]] = []
    for layout in FAMILY_ORDER:
        preset = FAMILIES[layout]
        out.append({
            "layout": layout,
            "family": _FAMILY_KIND[layout],
            "description": _DESCRIPTIONS[layout],
            "mixer": layout_mixer(preset)["mixer"],
            "aircraft_id": preset["aircraft_id"],
        })
    return out


def next_family(layout: str) -> str:
    """Deterministik aile döngüsünde bir sonraki düzeni döndürür.

    Sıra ``FAMILY_ORDER``'dır: conventional → flying_wing → v_tail → canard →
    tandem → bwb → boxwing → lifting_body → conventional.

    Raises:
        ValueError: ``layout`` bilinmiyorsa (Türkçe mesaj, geçerli liste ile).
    """
    if not isinstance(layout, str) or layout not in FAMILIES:
        raise ValueError(
            f"bilinmeyen aile düzeni: {layout!r}; geçerli aileler: {_VALID_LIST_TEXT}"
        )
    return FAMILY_ORDER[(FAMILY_ORDER.index(layout) + 1) % len(FAMILY_ORDER)]
