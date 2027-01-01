"""W11-XML — ``airframe.aircraft_xml`` testleri (plan §2.4).

Birim testleri (JSBSim gerektirmez): XML yapısı/blokları, determinizm (iki
ayrı dizine bayt-eşit çıktı), rapor alanları, ``verify_variant(report)``
(``kind == "generated"`` dalı) ve bozulma kanıtları, tank/motor sayıları,
mixer bloğu, payload pointmass + reset property, ``mass_balance`` bloğu
önceliği, işaret normalizasyonu, doğrusal fallback, ``export_jsbsim_xml``
delegasyonu ve tembel import hataları.

``@pytest.mark.sim`` testleri (gerçek ``jsbsim.FGFDMExec``): sentetik ve
gerçek (``aero_model`` + ``mass_budget``) tanımlarla dört düzen
(conventional, flying_wing, v_tail, canard) için yükleme → ``load_ic`` →
tank yakıtı → ``run_ic()`` → ağırlık kanıtı → 5 s açık döngü (dt=1/120, gaz
0.6, elevator 0) → tüm durumlar sonlu, ``aero/coefficient/CLtb`` (
``aero/clsq`` JSBSim 1.3.3'te her zaman 0 kaldığından) / (``qbar``·``Sw``)
oranı XML'deki CL tablosuyla tutarlı.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.dom import minidom

import pytest

from airframe import fcs_mixer, xml_export
from airframe.aircraft_xml import (
    GENERATED_SOURCE_LABEL,
    export_jsbsim_aircraft,
    verify_generated_variant,
)
from airframe.definition import AircraftDefinition

RAD_PER_DEG = math.pi / 180.0
RAD2DEG = 180.0 / math.pi
SLUGFT2_PER_KGM2 = 0.7375621492772654
LAYOUTS = ("conventional", "flying_wing", "v_tail", "canard")

#: JSBSim 1.3.3'te okunabilir açık döngü durum property'leri (test kanıtı).
_STATE_KEYS = (
    "aero/alpha-rad",
    "aero/alpha-deg",
    "aero/beta-rad",
    "aero/qbar-psf",
    "aero/clsq",
    "attitude/pitch-deg",
    "attitude/roll-deg",
    "attitude/psi-deg",
    "position/h-sl-ft",
    "velocities/vc-kts",
    "velocities/p-aero-rad_sec",
    "velocities/q-aero-rad_sec",
    "velocities/r-aero-rad_sec",
    "fcs/elevator-pos-rad",
    "fcs/aileron-pos-rad",
    "fcs/rudder-pos-rad",
    "fcs/speedbrake-pos-rad",
    "aero/coefficient/CLtb",
    "aero/coefficient/CLq",
    "aero/coefficient/CLDsb",
    "aero/coefficient/CDtb",
    "aero/coefficient/Cmtb",
    "aero/ci2vel",
    "metrics/Sw-sqft",
    "inertia/weight-lbs",
)


# ---------------------------------------------------------------------------
# Test tanımları (v2 sözlükleri; dosya bağımsız, kendi içinde)
# ---------------------------------------------------------------------------

_WING_STATIONS: list[dict[str, Any]] = [
    {"y_frac": 0.0, "chord_m": 4.2, "le_x_m": 0.0, "z_m": 0.0, "twist_deg": 0.0,
     "airfoil": "naca0012"},
    {"y_frac": 0.5, "chord_m": 3.2, "le_x_m": -1.05, "z_m": 0.0, "twist_deg": -1.0,
     "airfoil": "naca0012"},
    {"y_frac": 1.0, "chord_m": 2.4, "le_x_m": -2.4, "z_m": 0.0, "twist_deg": -2.0,
     "airfoil": "naca0012"},
]


def _make_def(layout: str, *, aircraft_id: str | None = None) -> dict[str, Any]:
    """Dört düzen için v2 sözleşme sözlüğü (planform + tails + fuselage + yüzeyler)."""
    base: dict[str, Any] = {
        "aircraft_id": aircraft_id or f"w11_{layout}_g000",
        "generation": 0,
        "topology": {"layout": layout},
        "geometry": {
            "wingspan_m": 9.96,
            "wing_area_m2": 31.0,
            "sweep_deg": 30.0,
            "tail_volume_ratio": 0.72,
            "gear_height_m": 2.0,
            "cg_fraction": 0.31,
            "control_surface_scale": 1.0,
        },
        "planform": {"stations": [dict(station) for station in _WING_STATIONS]},
        "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 100000.0},
    }
    if layout == "conventional":
        base["tails"] = {"kind": "conventional", "hstab_area_m2": 5.6, "vstab_area_m2": 4.8,
                         "span_m": 4.2, "arm_m": 4.8}
        base["fuselage"] = {"length_m": 14.0, "max_width_m": 1.4, "max_height_m": 1.5}
        base["control_surfaces"] = [
            {"name": "elevator", "kind": "elevator", "surface": "htail", "side": "both",
             "deflection_max_deg": 20.0},
            {"name": "aileron_left", "kind": "aileron", "surface": "wing", "side": "left",
             "deflection_max_deg": 20.0},
            {"name": "aileron_right", "kind": "aileron", "surface": "wing", "side": "right",
             "deflection_max_deg": 20.0},
            {"name": "rudder", "kind": "rudder", "surface": "vtail", "side": "center",
             "deflection_max_deg": 20.0},
        ]
    elif layout == "flying_wing":
        base["geometry"].update(
            {"wingspan_m": 10.8, "wing_area_m2": 32.0, "sweep_deg": 40.0,
             "tail_volume_ratio": 0.0, "cg_fraction": 0.25}
        )
        base["planform"] = {
            "stations": [
                {"y_frac": 0.0, "chord_m": 4.2, "le_x_m": 0.0, "z_m": 0.0, "twist_deg": 0.0,
                 "airfoil": "naca0012"},
                {"y_frac": 0.5, "chord_m": 3.2, "le_x_m": -1.35, "z_m": 0.0, "twist_deg": -1.5,
                 "airfoil": "naca0012"},
                {"y_frac": 1.0, "chord_m": 2.52, "le_x_m": -2.7, "z_m": 0.0,
                 "twist_deg": -3.0, "airfoil": "naca0012"},
            ]
        }
        base["tails"] = {"kind": "tailless", "hstab_area_m2": 0.0, "vstab_area_m2": 0.0,
                         "canard_area_m2": 0.0, "span_m": 0.0, "arm_m": 0.0}
        base["fuselage"] = {"length_m": 7.6, "max_width_m": 1.8, "max_height_m": 1.2}
        base["control_surfaces"] = [
            {"name": "left_elevon", "kind": "elevon", "surface": "wing", "side": "left",
             "deflection_max_deg": 25.0},
            {"name": "right_elevon", "kind": "elevon", "surface": "wing", "side": "right",
             "deflection_max_deg": 25.0},
        ]
        base["mass"] = {"empty_kg": 5600.0, "mtow_kg": 11200.0}
    elif layout == "v_tail":
        base["tails"] = {"kind": "v_tail", "hstab_area_m2": 5.2, "vstab_area_m2": 5.2,
                         "span_m": 4.2, "arm_m": 4.8}
        base["fuselage"] = {"length_m": 14.0, "max_width_m": 1.4, "max_height_m": 1.5}
        base["control_surfaces"] = [
            {"name": "left_ruddervator", "kind": "ruddervator", "surface": "vtail",
             "side": "left", "deflection_max_deg": 20.0},
            {"name": "right_ruddervator", "kind": "ruddervator", "surface": "vtail",
             "side": "right", "deflection_max_deg": 20.0},
            {"name": "aileron_left", "kind": "aileron", "surface": "wing", "side": "left",
             "deflection_max_deg": 20.0},
            {"name": "aileron_right", "kind": "aileron", "surface": "wing", "side": "right",
             "deflection_max_deg": 20.0},
        ]
    elif layout == "canard":
        base["tails"] = {"kind": "canard", "canard_area_m2": 3.2, "vstab_area_m2": 4.2,
                         "span_m": 3.6, "arm_m": 3.6}
        base["fuselage"] = {"length_m": 13.0, "max_width_m": 1.4, "max_height_m": 1.5}
        base["control_surfaces"] = [
            {"name": "canard", "kind": "canard", "surface": "canard", "side": "both",
             "deflection_max_deg": 20.0},
            {"name": "aileron_left", "kind": "aileron", "surface": "wing", "side": "left",
             "deflection_max_deg": 20.0},
            {"name": "aileron_right", "kind": "aileron", "surface": "wing", "side": "right",
             "deflection_max_deg": 20.0},
            {"name": "rudder", "kind": "rudder", "surface": "vtail", "side": "center",
             "deflection_max_deg": 20.0},
        ]
    else:  # pragma: no cover — test hatası
        raise ValueError(layout)
    return base


# ---------------------------------------------------------------------------
# Sentetik aero/mass (plan §2.1 / §2.2 sözleşme anahtarları)
# ---------------------------------------------------------------------------


def _make_aero(
    definition: dict[str, Any],
    *,
    with_grid: bool = True,
    lateral_mode: str = "alpha",
    stability_scalars: bool = True,
    elev_sign: float | None = None,
) -> dict[str, Any]:
    """Sentetik ``estimate_aircraft_aero`` çıktısı (küçük, kapalı form).

    ``elev_sign``: aero δ ekseninin ham işareti (+1: pozitif δ burun-aşağı;
    −1: pozitif δ burun-yukarı — canard ham konvansiyonu; XML işaret
    normalizasyonunu test eder). ``lateral_mode``: ``"alpha"`` (α'ya bağlı
    türev tablosu) / ``"beta"`` (β üzerinde değerler) / ``"none"`` (yok).
    """
    geom = definition["geometry"]
    layout = (definition.get("topology") or {}).get("layout", "conventional")
    area = float(geom["wing_area_m2"])
    span = float(geom["wingspan_m"])
    mac = area / span
    aspect = span * span / area
    cg_fraction = float(geom.get("cg_fraction", 0.31))
    cg_x = (0.15 + cg_fraction) * mac
    if elev_sign is None:
        elev_sign = -1.0 if layout == "canard" else 1.0
    if layout == "flying_wing":
        cl_alpha, cma, cl_de, cm_de, cl0, cd0 = 3.6, -0.35, 0.55, -1.30, 0.10, 0.020
    elif layout == "canard":
        cl_alpha, cma, cl_de, cm_de, cl0, cd0 = 4.6, -0.45, 0.40, -1.00, 0.20, 0.022
    elif layout == "v_tail":
        cl_alpha, cma, cl_de, cm_de, cl0, cd0 = 4.5, -0.55, 0.35, -0.95, 0.20, 0.022
    else:
        cl_alpha, cma, cl_de, cm_de, cl0, cd0 = 4.8, -0.60, 0.35, -0.95, 0.20, 0.022
    cm0 = 0.0
    alpha = [-8.0, -4.0, 0.0, 4.0, 8.0, 12.0, 16.0]
    delta = [-20.0, -10.0, 0.0, 10.0, 20.0]
    beta = [-10.0, -5.0, 0.0, 5.0, 10.0]
    cl_tab: list[list[float]] = []
    cm_tab: list[list[float]] = []
    cd_tab: list[list[float]] = []
    for alpha_deg in alpha:
        row_cl: list[float] = []
        row_cm: list[float] = []
        row_cd: list[float] = []
        for delta_deg in delta:
            delta_eff = elev_sign * math.radians(delta_deg)
            cl = cl0 + cl_alpha * math.radians(alpha_deg) + cl_de * delta_eff
            cm = cm0 + cma * math.radians(alpha_deg) + cm_de * delta_eff
            cd = cd0 + cl * cl / (math.pi * aspect * 0.85) + 0.06 * abs(delta_eff)
            row_cl.append(round(cl, 6))
            row_cm.append(round(cm, 6))
            row_cd.append(round(cd, 6))
        cl_tab.append(row_cl)
        cm_tab.append(row_cm)
        cd_tab.append(row_cd)
    stability: dict[str, Any] = {
        "CLa": cl_alpha,
        "CDa": 0.0,
        "Cma": cma,
        "CYb": -0.85,
        "Clb": -0.09,
        "Cnb": 0.10,
        "Clp": -0.45,
        "Cmq": -6.5,
        "Cnr": -0.22,
        "Cyp": 0.0,
        "Cnp": -0.03,
        "Cyr": 0.16,
        "CL0": cl0,
        "CD0": cd0,
        "Cm0": cm0,
        "x_np_m": cg_x - cma / cl_alpha * mac,
        "x_cg_m": cg_x,
        "static_margin": -cma / cl_alpha,
        "alpha_trim_deg": 0.0,
        "CL_trim": cl0,
        "LD_trim": cl0 / cd0,
        "CL_approach": 0.6,
        "CL_max_ll": 1.2,
        "alpha_stall_ll_deg": 14.0,
    }
    if not stability_scalars:
        for key in ("CYb", "Clb", "Cnb"):
            stability[key] = None
    control = {
        "elevator": {
            "available": True,
            # derece başına türev: per-rad türev × π/180
            "dCL_ddelta_deg": cl_de * elev_sign * RAD_PER_DEG,
            "dCm_ddelta_deg": cm_de * elev_sign * RAD_PER_DEG,
            "dCD_ddelta_deg": 0.0025,
            "delta_max_deg": 20.0,
        },
        "aileron": {
            "available": True,
            "dCl_ddelta_deg": 0.0042,
            "dCn_ddelta_deg": -0.0006,
            "dCY_ddelta_deg": 0.0004,
            "delta_max_deg": 20.0,
        },
        "rudder": {
            "available": True,
            "dCn_ddelta_deg": 0.0022,
            "dCY_ddelta_deg": -0.0018,
            "dCl_ddelta_deg": 0.0003,
            "delta_max_deg": 20.0,
        },
    }
    if lateral_mode == "alpha":
        lateral: dict[str, Any] = {
            "alpha_deg_ref": 0.0,
            "beta_deg": beta,
            "Cl_beta": [-0.085] * len(alpha),
            "Cn_beta": [0.10] * len(alpha),
            "CY_beta": [-0.85] * len(alpha),
        }
    elif lateral_mode == "beta":
        lateral = {
            "alpha_deg_ref": 0.0,
            "beta_deg": beta,
            "Cl_beta": [round(-0.09 * math.radians(b), 8) for b in beta],
            "Cn_beta": [round(0.10 * math.radians(b), 8) for b in beta],
            "CY_beta": [round(-0.85 * math.radians(b), 8) for b in beta],
        }
    else:
        lateral = {}
    grid: dict[str, Any] = {}
    if with_grid:
        grid = {
            "alpha_deg": alpha,
            "beta_deg": beta,
            "delta_deg": delta,
            "CL_alpha": [cl0 + cl_alpha * math.radians(a) for a in alpha],
            "CD_alpha": [cd0] * len(alpha),
            "Cm_alpha": [cm0 + cma * math.radians(a) for a in alpha],
            "elevator": {"CL": cl_tab, "Cm": cm_tab, "CD": cd_tab},
            "lateral": lateral,
        }
    return {
        "ok": True,
        "aircraft_id": definition["aircraft_id"],
        "layout": layout,
        "timing_s": {"geometry": 0.0, "buildup": 0.0, "grid": 0.0, "total": 0.0},
        "reference": {
            "area_m2": area,
            "span_m": span,
            "mac_m": mac,
            "aspect_ratio": aspect,
            "root_chord_m": 1.5 * mac,
            "tip_chord_m": 0.7 * mac,
            "cg_x_m": cg_x,
            "aero_origin_x_m": 0.0,
        },
        "geometry_summary": {},
        "stability": stability,
        "control": control,
        "grid": grid,
        "vlm_crosscheck": {},
        "warnings": [],
    }


def _make_mass(definition: dict[str, Any], payload_kg: float = 0.0) -> dict[str, Any]:
    """Sentetik ``estimate_mass_budget`` çıktısı (empty_kg payload'ı içerir)."""
    geom = definition["geometry"]
    area = float(geom["wing_area_m2"])
    span = float(geom["wingspan_m"])
    mac = area / span
    length = 1.45 * span
    empty = float(definition["mass"]["empty_kg"]) + float(payload_kg)
    mtow = float(definition["mass"]["mtow_kg"]) + float(payload_kg)
    inertia = {
        "ixx": 0.05 * empty * span * span,
        "iyy": 0.10 * empty * length * length,
        "izz": 0.09 * empty * span * span,
        "ixz": 0.0,
    }
    return {
        "ok": True,
        "empty_kg": empty,
        "mtow_kg": mtow,
        "cg_fraction": float(geom.get("cg_fraction", 0.31)),
        "cg_x_m": (0.15 + float(geom.get("cg_fraction", 0.31))) * mac,
        "mac_m": mac,
        "inertia": inertia,
        "inertia_slug_ft2": {key: value * SLUGFT2_PER_KGM2 for key, value in inertia.items()},
        "components": [],
        "wetted_area_m2": 100.0,
        "wing_kg_m2": 20.0,
        "method": "synthetic",
        "warnings": [],
    }


def _export_synthetic(
    tmp_path: Path,
    layout: str,
    *,
    aero_kwargs: dict[str, Any] | None = None,
    payload_kg: float = 0.0,
    payload_station_m: float = 0.0,
    reset_name: str = "gen_variant",
    definition: dict[str, Any] | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Sentetik aero/mass ile ``export_jsbsim_aircraft`` (hızlı, JSBSim gerekmez)."""
    defn = definition if definition is not None else _make_def(layout)
    return export_jsbsim_aircraft(
        defn,
        out_dir if out_dir is not None else tmp_path / f"model_{layout}",
        reset_name=reset_name,
        aero=_make_aero(defn, **(aero_kwargs or {})),
        mass=_make_mass(defn, payload_kg=payload_kg),
        payload_kg=payload_kg,
        payload_station_m=payload_station_m,
    )


# ---------------------------------------------------------------------------
# XML okuma yardımcıları (testin kendi bağımsız ayrıştırıcıları)
# ---------------------------------------------------------------------------


def _parse(path: Path) -> ET.Element:
    """Dosyayı okur, ``minidom`` + ElementTree ile ayrıştırır (well-formed kanıtı)."""
    text = path.read_text(encoding="utf-8")
    minidom.parseString(text)
    return ET.fromstring(text)


def _read_table2(xml_path: Path, axis_name: str, function_name: str) -> dict[str, Any]:
    """XML'deki 2B ``<table>`` düğümünü bağımsız olarak ayrıştırır."""
    root = _parse(xml_path)
    for axis in root.findall("aerodynamics/axis"):
        if axis.get("name") != axis_name:
            continue
        for function in axis.findall("function"):
            if function.get("name") != function_name:
                continue
            table = function.find(".//table")
            assert table is not None
            variables = {}
            for var in table.findall("independentVar"):
                variables[var.get("lookup")] = (var.text or "").strip()
            data = table.find("tableData")
            assert data is not None and (data.text or "").strip()
            lines = [
                line.strip() for line in (data.text or "").strip().splitlines() if line.strip()
            ]
            cols = [float(token) for token in lines[0].split()]
            rows = []
            for line in lines[1:]:
                values = [float(token) for token in line.split()]
                assert len(values) == len(cols) + 1
                rows.append((values[0], values[1:]))
            return {
                "row_var": variables.get("row"),
                "col_var": variables.get("column"),
                "cols": cols,
                "rows": rows,
            }
    raise AssertionError(f"tablo bulunamadı: {axis_name}/{function_name}")


def _bilinear(table: dict[str, Any], row_x: float, col_x: float) -> float:
    """JSBSim 2B tablo araması (satır=α, sütun=δ) — doğrusal interpolasyon."""
    rows_x = [row[0] for row in table["rows"]]
    cols_x = table["cols"]

    def _bracket(xs: list[float], value: float) -> tuple[int, int, float]:
        if value <= xs[0]:
            return 0, 0, 0.0
        if value >= xs[-1]:
            return len(xs) - 1, len(xs) - 1, 0.0
        for index in range(len(xs) - 1):
            if xs[index] <= value <= xs[index + 1]:
                t = (value - xs[index]) / (xs[index + 1] - xs[index])
                return index, index + 1, t
        return len(xs) - 1, len(xs) - 1, 0.0  # pragma: no cover

    i0, i1, ti = _bracket(rows_x, row_x)
    j0, j1, tj = _bracket(cols_x, col_x)

    def cell(i: int, j: int) -> float:
        return float(table["rows"][i][1][j])

    low = cell(i0, j0) * (1.0 - tj) + cell(i0, j1) * tj
    high = cell(i1, j0) * (1.0 - tj) + cell(i1, j1) * tj
    return low * (1.0 - ti) + high * ti


def _function_value_nodes(xml_path: Path, function_name: str) -> list[float]:
    """Fonksiyonun ``<value>`` sabitlerini döndürür (yanal türev kanıtı)."""
    root = _parse(xml_path)
    for function in root.iter("function"):
        if function.get("name") == function_name:
            values = []
            for node in function.iter("value"):
                text = (node.text or "").strip()
                if text:
                    values.append(float(text))
            return values
    raise AssertionError(f"fonksiyon yok: {function_name}")


# ---------------------------------------------------------------------------
# Birim testleri: yapı, rapor, doğrulama, determinizm
# ---------------------------------------------------------------------------


@pytest.mark.sim
def test_export_builds_complete_fdm_config_and_report(tmp_path: Path) -> None:
    """Tam ``fdm_config`` blokları + rapor alanları (plan §2.4)."""
    defn = _make_def("conventional")
    report = _export_synthetic(tmp_path, "conventional")

    assert report["kind"] == "generated"
    assert report["aircraft_id"] == defn["aircraft_id"]
    assert report["model"] == xml_export.jsbsim_model_name({"aircraft_id": defn["aircraft_id"]})
    assert report["model"] == "w11_conventional_g000"
    assert report["reset_ic"] == "reset_gen_variant"
    assert Path(report["out_dir"]).is_dir()
    assert Path(report["paths"]["aircraft"]).is_file()
    assert Path(report["paths"]["reset"]).is_file()
    assert Path(report["paths"]["aircraft"]).name == f"{report['model']}.xml"
    assert Path(report["paths"]["reset"]).name == "reset_gen_variant.xml"
    assert report["files"]["aircraft_xml"] == f"{report['model']}.xml"
    assert report["files"]["reset_xml"] == "reset_gen_variant.xml"
    assert report["files"]["copied"] == ["engine/F100-PW-229.xml", "engine/direct.xml"]
    assert report["source"]["path"] == GENERATED_SOURCE_LABEL == "<generated>"
    aircraft_path = Path(report["paths"]["aircraft"])
    actual_sha = hashlib.sha256(aircraft_path.read_bytes()).hexdigest()
    assert report["source"]["sha256"] == actual_sha
    assert report["sha256"][f"{report['model']}.xml"] == actual_sha
    assert set(report["sha256"]) == {
        f"{report['model']}.xml",
        "reset_gen_variant.xml",
        "engine/F100-PW-229.xml",
        "engine/direct.xml",
    }
    # kopyalanan motor dosyası gerçekten stok dosyayla aynı
    assert (Path(report["out_dir"]) / "engine/F100-PW-229.xml").is_file()
    assert (Path(report["out_dir"]) / "engine/direct.xml").is_file()
    # rapor blokları
    assert report["mixer"]["mixer"] == "conventional"
    assert report["mass_balance"]["empty_kg"] == pytest.approx(6400.0)
    assert report["aero_model"]["source"] == "caller"
    assert report["aero_model"]["mixer"] == "conventional"
    assert report["aero_model"]["tables"]["mode"] == "grid_2d"
    assert report["aero_model"]["tables"]["shape"] == [7, 5]
    assert report["payload"] is None
    assert report["propulsion"]["count"] == 1
    assert report["propulsion"]["tanks"]["count"] == 4
    assert report["notes"] and all(isinstance(note, str) for note in report["notes"])
    assert report["verification"]["ok"] is True
    assert "aerodynamics" in report["verification"]["checks"]

    # XML yapısı
    root = _parse(aircraft_path)
    assert root.tag == "fdm_config"
    assert root.get("version") == "2.0"
    for tag in ("fileheader", "metrics", "mass_balance", "ground_reactions",
                "propulsion", "flight_control", "aerodynamics"):
        assert root.find(tag) is not None, tag
    assert root.find("system") is None  # stok pushback/hook yok
    metrics = root.find("metrics")
    assert metrics.find("wingarea").get("unit") == "FT2"
    assert float(metrics.findtext("wingarea")) == pytest.approx(31.0 / 0.09290304, rel=1e-4)
    assert float(metrics.findtext("wingspan")) == pytest.approx(9.96 / 0.3048, rel=1e-4)
    assert float(metrics.findtext("chord")) == pytest.approx(
        (31.0 / 9.96) / 0.3048, rel=1e-4
    )
    for name in ("AERORP", "EYEPOINT", "VRP"):
        loc = metrics.find(f"location[@name='{name}']")
        assert loc is not None and loc.get("unit") == "IN"
    # htail/vtail alan+kol: tails bloğundan
    assert float(metrics.findtext("htailarea")) == pytest.approx(5.6 / 0.09290304, rel=1e-4)
    assert float(metrics.findtext("htailarm")) == pytest.approx(4.8 / 0.3048, rel=1e-4)
    assert float(metrics.findtext("vtailarea")) == pytest.approx(4.8 / 0.09290304, rel=1e-4)
    assert float(metrics.findtext("vtailarm")) == pytest.approx(4.8 / 0.3048, rel=1e-4)
    # mass_balance: SLUG*FT2 + LBS
    mass_el = root.find("mass_balance")
    assert mass_el.get("negated_crossproduct_inertia") == "true"
    for field in ("ixx", "iyy", "izz", "ixz"):
        assert mass_el.find(field).get("unit") == "SLUG*FT2"
    assert mass_el.find("emptywt").get("unit") == "LBS"
    assert float(mass_el.findtext("emptywt")) == pytest.approx(6400.0 / 0.45359237, abs=2e-3)
    pointmasses = mass_el.findall("pointmass")
    assert len(pointmasses) == 1
    assert pointmasses[0].get("name") == "cg_trim"  # W12.2: sıfır-kütle trim pointmass
    assert float(pointmasses[0].findtext("weight")) == pytest.approx(0.0)
    cg = mass_el.find("location[@name='CG']")
    assert cg is not None and cg.get("unit") == "IN"
    assert float(cg.findtext("z")) == 0.0
    # ground_reactions: 3 BOGEY + 3 STRUCTURE
    contacts = root.find("ground_reactions").findall("contact")
    bogeys = [c for c in contacts if c.get("type") == "BOGEY"]
    structures = [c for c in contacts if c.get("type") == "STRUCTURE"]
    assert [c.get("name") for c in bogeys] == ["NOSE_LG", "LEFT_MLG", "RIGHT_MLG"]
    assert len(structures) == 3
    gear_z = -2.0 / 0.0254  # yapısal z yukarı pozitif → kontak negatif z'de
    for contact in bogeys:
        loc = contact.find("location")
        assert loc.get("unit") == "IN"
        assert float(loc.findtext("z")) == pytest.approx(gear_z, abs=0.01)
        assert float(contact.findtext("spring_coeff")) > 0.0
        assert float(contact.findtext("damping_coeff")) > 0.0
        assert contact.find("retractable") is not None
    assert [c.findtext("brake_group").strip() for c in bogeys] == ["NOSE", "LEFT", "RIGHT"]
    assert float(bogeys[0].findtext("max_steer")) > 0.0
    assert float(bogeys[1].find("location").findtext("y")) < 0.0
    assert float(bogeys[2].find("location").findtext("y")) > 0.0
    # nose tekeri ana tekerlerin önünde (x küçük = burun)
    assert float(bogeys[0].find("location").findtext("x")) < float(
        bogeys[1].find("location").findtext("x")
    )
    # propulsion: 1 motor + 4 feed + thruster direct + 4 tank
    propulsion = root.find("propulsion")
    engines = propulsion.findall("engine")
    assert len(engines) == 1
    assert engines[0].get("file") == "F100-PW-229"
    assert [f.text.strip() for f in engines[0].findall("feed")] == ["0", "1", "2", "3"]
    thruster = engines[0].find("thruster")
    assert thruster.get("file") == "direct"
    assert thruster.find("location").get("unit") == "IN"
    tanks = propulsion.findall("tank")
    assert len(tanks) == 4
    assert all(t.get("type") == "FUEL" for t in tanks)
    assert [float(t.findtext("capacity")) for t in tanks] == pytest.approx(
        [3486.0, 3486.0, 2991.0, 2991.0], abs=0.11
    )
    # flight_control: kanal çıkışları + brake/steer/gear
    fcs = root.find("flight_control")
    outputs = {(node.text or "").strip() for node in fcs.iter("output")}
    for expected_output in (
        "fcs/elevator-pos-rad",
        "fcs/aileron-pos-rad",
        "fcs/rudder-pos-rad",
        "fcs/speedbrake-pos-rad",
        "gear/gear-pos-norm",
        "fcs/throttle-pos-norm",
        "fcs/steer-pos-rad",
        "fcs/steer-pos-deg",
        "fcs/left-brake-cmd-norm",
        "fcs/right-brake-cmd-norm",
        "fcs/center-brake-cmd-norm",
    ):
        assert expected_output in outputs, expected_output
    assert "fcs/brake-cmd" in [p.text.strip() for p in fcs.findall("property")]
    # aerodynamics: 6 eksen + zorunlu fonksiyonlar
    aero_el = root.find("aerodynamics")
    axes = {axis.get("name"): axis for axis in aero_el.findall("axis")}
    assert set(axes) == {"LIFT", "DRAG", "SIDE", "ROLL", "PITCH", "YAW"}
    for axis_node in axes.values():
        assert axis_node.findall("function")
    for function_name in (
        "aero/coefficient/CLtb",
        "aero/coefficient/CDtb",
        "aero/coefficient/Cmtb",
        "aero/coefficient/CLq",
        "aero/coefficient/Cmq",
        "aero/coefficient/Clp",
        "aero/coefficient/Clb",
        "aero/coefficient/CYb",
        "aero/coefficient/Cnb",
        "aero/coefficient/Clda",
        "aero/coefficient/Cndr",
    ):
        assert any(fn.get("name") == function_name for fn in aero_el.iter("function"))


@pytest.mark.sim
def test_verify_variant_generated_branch_and_tampering(tmp_path: Path) -> None:
    """``verify_variant`` generated dalı True döner; bozulmalar yakalanır."""
    report = _export_synthetic(tmp_path, "conventional")
    assert xml_export.verify_variant(report) is True
    assert verify_generated_variant(report) is True
    assert report["verification"]["ok"] is True

    aircraft_rel = f"{report['model']}.xml"
    aircraft_path = Path(report["paths"]["aircraft"])
    original_bytes = aircraft_path.read_bytes()
    original = original_bytes.decode("utf-8")

    # 1) manifest imza uyuşmazlığı (dosya sonradan değiştirildi)
    aircraft_path.write_bytes(original_bytes + b" ")
    with pytest.raises(ValueError, match="sha256"):
        xml_export.verify_variant(report)
    aircraft_path.write_bytes(original_bytes)
    assert xml_export.verify_variant(report) is True

    # 2) XML içeriği bozuk (sha256 güncellendi) → metrics değeri tutmaz
    tampered = original.replace('<wingarea unit="FT2"> ', '<wingarea unit="FT2"> 999 ', 1)
    assert tampered != original
    tampered_bytes = tampered.encode("utf-8")
    aircraft_path.write_bytes(tampered_bytes)
    bad_report = copy.deepcopy(report)
    bad_report["sha256"][aircraft_rel] = hashlib.sha256(tampered_bytes).hexdigest()
    bad_report["source"]["sha256"] = bad_report["sha256"][aircraft_rel]
    with pytest.raises(ValueError, match="wingarea"):
        xml_export.verify_variant(bad_report)
    aircraft_path.write_bytes(original_bytes)

    # 3) manifest dışı dosya eksik (motor bağımlılığı silindi)
    engine_copy = Path(report["out_dir"]) / "engine/F100-PW-229.xml"
    engine_bytes = engine_copy.read_bytes()
    engine_copy.unlink()
    with pytest.raises(ValueError, match="manifest"):
        xml_export.verify_variant(report)
    engine_copy.write_bytes(engine_bytes)
    assert xml_export.verify_variant(report) is True

    # 4) rapor içi mixer max_deg ile XML range tutarsızlığı
    tampered_report = copy.deepcopy(report)
    tampered_report["mixer"]["channels"]["elevator"]["max_deg"] = 35.0
    with pytest.raises(ValueError, match="mixer"):
        verify_generated_variant(tampered_report)

    # 5) reset dosyası bozulursa (sha güncel) yakalanır
    reset_path = Path(report["paths"]["reset"])
    reset_bytes = reset_path.read_bytes()
    reset_text = reset_bytes.decode("utf-8")
    bad_reset = reset_text.replace("180.0", "90.0", 1)
    bad_reset_bytes = bad_reset.encode("utf-8")
    reset_path.write_bytes(bad_reset_bytes)
    bad_report2 = copy.deepcopy(report)
    bad_report2["sha256"]["reset_gen_variant.xml"] = hashlib.sha256(
        bad_reset_bytes
    ).hexdigest()
    with pytest.raises(ValueError, match="reset/psi"):
        verify_generated_variant(bad_report2)
    reset_path.write_bytes(reset_bytes)

    # 6) yanlış kind → hata; legacy rapor generated dalına girmez
    with pytest.raises(ValueError, match="generated"):
        verify_generated_variant({"kind": "legacy"})
    with pytest.raises(ValueError):
        verify_generated_variant({"kind": "legacy", "out_dir": str(tmp_path), "sha256": {}})


@pytest.mark.sim
def test_determinism_two_directories_byte_equal(tmp_path: Path) -> None:
    """İki ayrı dizine aynı girdi → bayt-eşit XML'ler ve aynı sha256 haritası."""
    defn = _make_def("flying_wing")
    aero = _make_aero(defn)
    mass = _make_mass(defn)
    report_a = export_jsbsim_aircraft(defn, tmp_path / "a", reset_name="gen_variant",
                                      aero=aero, mass=mass)
    report_b = export_jsbsim_aircraft(copy.deepcopy(defn), tmp_path / "b",
                                      reset_name="gen_variant", aero=copy.deepcopy(aero),
                                      mass=copy.deepcopy(mass))
    assert report_a["sha256"] == report_b["sha256"]
    for relative in report_a["sha256"]:
        bytes_a = (tmp_path / "a" / relative).read_bytes()
        bytes_b = (tmp_path / "b" / relative).read_bytes()
        assert bytes_a == bytes_b, relative
    # üçüncü çağrı aynı dizine: yine bayt-eşit (üstüne yazma deterministik)
    report_c = export_jsbsim_aircraft(defn, tmp_path / "a", reset_name="gen_variant",
                                      aero=aero, mass=mass)
    assert report_c["sha256"] == report_a["sha256"]
    # reset ve aircraft XML metin olarak da eşit
    assert (tmp_path / "a" / report_a["files"]["aircraft_xml"]).read_text(
        encoding="utf-8"
    ) == (tmp_path / "b" / report_b["files"]["aircraft_xml"]).read_text(encoding="utf-8")


@pytest.mark.sim
def test_payload_pointmass_and_reset_property(tmp_path: Path) -> None:
    """Payload: ``emptywt = empty_kg − payload``; pointmass + reset property."""
    report = _export_synthetic(
        tmp_path, "conventional", payload_kg=250.0, payload_station_m=1.5
    )
    # sentetik mass empty_kg = 6400 + 250 = 6650; emptywt = 6400 kg → lbs
    mb = report["mass_balance"]
    assert mb["empty_kg"] == pytest.approx(6650.0)
    assert mb["emptywt_lbs"] == pytest.approx(6400.0 / 0.45359237)
    assert mb["payload_lbs"] == pytest.approx(250.0 / 0.45359237)
    assert mb["expected_weight_lbs"] == pytest.approx(6650.0 / 0.45359237)
    assert report["payload"]["kg"] == 250.0
    assert report["payload"]["property"] == "airframe/payload-used-kg"
    assert report["payload"]["value_text"] == "250.000"
    root = _parse(Path(report["paths"]["aircraft"]))
    pointmasses = root.findall("mass_balance/pointmass")
    assert len(pointmasses) == 2
    assert [node.get("name") for node in pointmasses] == ["cg_trim", "payload-bay"]
    assert float(pointmasses[0].findtext("weight")) == pytest.approx(0.0)
    assert float(pointmasses[1].findtext("weight")) == pytest.approx(
        250.0 / 0.45359237, abs=2e-3
    )
    payload_x = float(pointmasses[1].find("location").findtext("x"))
    cg_x = float(root.find("mass_balance/location[@name='CG']/x").text)
    assert payload_x == pytest.approx(cg_x - 1.5 / 0.0254, abs=1e-3)
    reset_root = _parse(Path(report["paths"]["reset"]))
    assert reset_root.tag == "initialize"
    assert reset_root.get("name") == "reset_gen_variant"
    props = reset_root.findall("property")
    assert len(props) == 1
    assert props[0].get("value") == "250.000"
    assert (props[0].text or "").strip() == "airframe/payload-used-kg"
    assert xml_export.verify_variant(report) is True
    # payload_station_m sayısal değilse hata
    with pytest.raises(ValueError, match="payload_station_m"):
        _export_synthetic(tmp_path, "conventional", payload_kg=10.0,
                          payload_station_m=float("nan"))


@pytest.mark.sim
def test_mass_balance_block_precedence_and_kg_fallback(tmp_path: Path) -> None:
    """``definition.mass_balance`` atalet/CG önceliği; ``mass.inertia`` kg·m² yedeği."""
    defn = _make_def("conventional")
    defn["mass_balance"] = {
        "cg_fraction": 0.33,
        "ixx_slug_ft2": 5000.0,
        "iyy_slug_ft2": 8000.0,
        "izz_slug_ft2": 11000.0,
        "ixz_slug_ft2": -300.0,
    }
    report = export_jsbsim_aircraft(
        defn,
        tmp_path / "mb_block",
        aero=_make_aero(defn),
        mass=_make_mass(defn),
    )
    assert report["mass_balance"]["inertia_source"] == "definition.mass_balance"
    assert report["mass_balance"]["inertia_slug_ft2"] == pytest.approx(
        {"ixx": 5000.0, "iyy": 8000.0, "izz": 11000.0, "ixz": -300.0}
    )
    assert report["mass_balance"]["cg_fraction"] == pytest.approx(0.33)
    root = _parse(Path(report["paths"]["aircraft"]))
    mb = root.find("mass_balance")
    assert float(mb.findtext("ixx")) == pytest.approx(5000.0, abs=1e-3)
    assert float(mb.findtext("iyy")) == pytest.approx(8000.0, abs=1e-3)
    assert float(mb.findtext("izz")) == pytest.approx(11000.0, abs=1e-3)
    assert float(mb.findtext("ixz")) == pytest.approx(-300.0, abs=1e-3)
    assert xml_export.verify_variant(report) is True

    # yalnız cg_fraction: atalet mass tahmininden gelir, CG bloğun kesrini kullanır
    cg_only = _make_def("conventional")
    cg_only["mass_balance"] = {"cg_fraction": 0.36}
    report_cg = export_jsbsim_aircraft(
        cg_only, tmp_path / "cg_only", aero=_make_aero(cg_only), mass=_make_mass(cg_only)
    )
    assert report_cg["mass_balance"]["inertia_source"] == "mass.inertia_slug_ft2"
    assert report_cg["mass_balance"]["cg_fraction"] == pytest.approx(0.36)
    assert xml_export.verify_variant(report_cg) is True

    # mass yalnız kg·m² inertia taşıyorsa slug·ft²'ye çevrilir
    mass_kg = _make_mass(defn)
    mass_kg.pop("inertia_slug_ft2")
    report_kg = export_jsbsim_aircraft(
        _make_def("conventional"),
        tmp_path / "kg_fallback",
        aero=_make_aero(_make_def("conventional")),
        mass=mass_kg,
    )
    expected = {k: v * SLUGFT2_PER_KGM2 for k, v in mass_kg["inertia"].items()}
    assert report_kg["mass_balance"]["inertia_source"].startswith("mass.inertia (kg*m2")
    assert report_kg["mass_balance"]["inertia_slug_ft2"] == pytest.approx(expected)
    assert xml_export.verify_variant(report_kg) is True


@pytest.mark.sim
def test_engine_count_tanks_and_multi_engine_throttle_outputs(tmp_path: Path) -> None:
    """``engine.count=2``: 2 motor + simetrik thruster + ölçekli tank + indeksli gaz."""
    defn = _make_def("conventional")
    defn["engine"] = {"type": "turbofan", "count": 2, "max_thrust_n": 76000.0}
    defn["propulsion"] = {
        "layout": "twin",
        "units": [
            {"name": "eng_l", "vector_deg": [0.0, 0.0]},
            {"name": "eng_r", "vector_deg": [2.0, -1.0]},
        ],
    }
    report = export_jsbsim_aircraft(
        defn, tmp_path / "twin", aero=_make_aero(defn), mass=_make_mass(defn)
    )
    prop_info = report["propulsion"]
    assert prop_info["count"] == 2
    assert prop_info["total_thrust_n"] == pytest.approx(152000.0)
    expected_scale = min(2.5, max(1.0, (2 * 76000.0 / 129000.0) * (12000.0 / 13900.0)))
    assert prop_info["tank_scale"] == pytest.approx(expected_scale)
    expected_caps = [round(base * expected_scale, 1) for base in (3486.0, 3486.0, 2991.0, 2991.0)]
    assert prop_info["tanks"]["capacities_lbs"] == expected_caps
    assert all(
        actual >= base - 1e-6
        for actual, base in zip(expected_caps, (3486.0, 3486.0, 2991.0, 2991.0))
    )
    root = _parse(Path(report["paths"]["aircraft"]))
    engines = root.findall("propulsion/engine")
    assert len(engines) == 2
    assert all(e.get("file") == "F100-PW-229" for e in engines)
    y_left = float(engines[0].find("thruster/location/y").text)
    y_right = float(engines[1].find("thruster/location/y").text)
    assert y_left < 0.0 < y_right
    assert y_left == pytest.approx(-y_right, abs=1e-3)
    # ikinci motorun vektör açısı orient'e yazılır
    orient = engines[1].find("thruster/orient")
    assert float(orient.findtext("pitch")) == pytest.approx(2.0)
    assert float(orient.findtext("yaw")) == pytest.approx(-1.0)
    assert float(engines[0].find("thruster/orient/pitch").text) == 0.0
    outputs = {
        (node.text or "").strip()
        for node in root.find("flight_control").iter("output")
        if (node.text or "").strip()
    }
    assert "fcs/throttle-pos-norm[0]" in outputs
    assert "fcs/throttle-pos-norm[1]" in outputs
    assert "fcs/throttle-pos-norm" not in outputs
    assert xml_export.verify_variant(report) is True


@pytest.mark.sim
def test_controls_signs_normalization_and_tables(tmp_path: Path) -> None:
    """İşaret normalizasyonu: aero δ ekseni tersken de XML'de + = burun-aşağı."""
    # conventional: ham aero işareti +1 → çevirme yok
    conv = _export_synthetic(tmp_path, "conventional")
    signs = conv["aero_model"]["control_signs"]
    assert signs["elevator"] == 1.0 and signs["elevator_flipped"] is False
    assert signs["aileron"] == 1.0 and signs["rudder"] == 1.0
    table_cl = _read_table2(
        Path(conv["paths"]["aircraft"]), "LIFT", "aero/coefficient/CLtb"
    )
    table_cm = _read_table2(
        Path(conv["paths"]["aircraft"]), "PITCH", "aero/coefficient/Cmtb"
    )
    table_cd = _read_table2(
        Path(conv["paths"]["aircraft"]), "DRAG", "aero/coefficient/CDtb"
    )
    for table in (table_cl, table_cm, table_cd):
        assert table["row_var"] == "aero/alpha-rad"
        assert table["col_var"] == "fcs/elevator-pos-rad"
    # sütunlar radyan (5 ondalık yazım) ve artan
    assert table_cl["cols"] == pytest.approx(
        [d * RAD_PER_DEG for d in (-20.0, -10.0, 0.0, 10.0, 20.0)], abs=1e-5
    )
    assert table_cl["cols"] == sorted(table_cl["cols"])
    assert [row[0] for row in table_cl["rows"]] == pytest.approx(
        [a * RAD_PER_DEG for a in (-8.0, -4.0, 0.0, 4.0, 8.0, 12.0, 16.0)], abs=1e-5
    )
    # δe > 0 → Cm azalır (burun-aşağı), CL artar
    mid = table_cm["rows"][2]  # α = 0
    assert mid[1][-1] < mid[1][0]
    mid_cl = table_cl["rows"][2]
    assert mid_cl[1][-1] > mid_cl[1][0]
    # örnek hücre rapordaki grid değeriyle birebir (α=0, δ=0)
    sample = conv["aero_model"]["tables"]["sample"]
    assert sample["alpha_deg"] == 0.0 and sample["elevator_deg"] == 0.0
    assert table_cl["rows"][sample["row"]][1][sample["col"]] == pytest.approx(
        sample["CL"], abs=1e-5
    )
    assert table_cm["rows"][sample["row"]][1][sample["col"]] == pytest.approx(
        sample["Cm"], abs=1e-5
    )
    assert table_cd["rows"][sample["row"]][1][sample["col"]] == pytest.approx(
        sample["CD"], abs=1e-5
    )

    # canard: sentetik ham aero işareti −1 (pozitif δ burun-yukarı) → çevrilir
    canard = _export_synthetic(tmp_path, "canard")
    signs = canard["aero_model"]["control_signs"]
    assert signs["elevator"] == -1.0 and signs["elevator_flipped"] is True
    assert any("ters cevrildi" in note for note in canard["notes"])
    cm_table = _read_table2(
        Path(canard["paths"]["aircraft"]), "PITCH", "aero/coefficient/Cmtb"
    )
    assert cm_table["cols"] == pytest.approx(
        [d * RAD_PER_DEG for d in (-20.0, -10.0, 0.0, 10.0, 20.0)], abs=1e-5
    )
    assert cm_table["rows"][2][1][-1] < cm_table["rows"][2][1][0]  # +e → Cm negatif
    # aero kaynak tablosuyla ilişki: XML(α, +10°) == aero(α, −10°)
    aero_def = _make_def("canard")
    aero = _make_aero(aero_def)
    raw_cm = aero["grid"]["elevator"]["Cm"]
    delta_index = aero["grid"]["delta_deg"].index(-10.0)
    assert cm_table["rows"][2][1][-2] == pytest.approx(raw_cm[2][delta_index], abs=1e-5)
    assert xml_export.verify_variant(canard) is True

    # aileron/rudder ham işareti tersse de düzeltilir (dCl/dδa < 0, dCn/dδr < 0)
    defn = _make_def("conventional")
    aero_flip = _make_aero(defn)
    aero_flip["control"]["aileron"]["dCl_ddelta_deg"] = -0.0042
    aero_flip["control"]["aileron"]["dCn_ddelta_deg"] = -0.0006
    aero_flip["control"]["rudder"]["dCn_ddelta_deg"] = -0.0022
    aero_flip["control"]["rudder"]["dCl_ddelta_deg"] = 0.0003
    report_flip = export_jsbsim_aircraft(
        defn, tmp_path / "flip_ail_rud", aero=aero_flip, mass=_make_mass(defn)
    )
    signs = report_flip["aero_model"]["control_signs"]
    assert signs["aileron"] == -1.0 and signs["aileron_flipped"] is True
    assert signs["rudder"] == -1.0 and signs["rudder_flipped"] is True
    xml_path = Path(report_flip["paths"]["aircraft"])
    clda = (_function_value_nodes(xml_path, "aero/coefficient/Clda") or [0.0])[-1]
    cndr = (_function_value_nodes(xml_path, "aero/coefficient/Cndr") or [0.0])[-1]
    assert clda == pytest.approx(0.0042 * RAD2DEG, rel=1e-4)
    assert cndr == pytest.approx(0.0022 * RAD2DEG, rel=1e-4)
    assert xml_export.verify_variant(report_flip) is True


@pytest.mark.sim
def test_lateral_beta_derivatives_alpha_table_beta_slope_and_const(
    tmp_path: Path,
) -> None:
    """Yanal β türevleri: α tablosu, β-değer eğimi (stability yokken) ve sabit."""
    # (a) stability skalerleri → sabit <value> (stability.CYb/Clb/Cnb)
    conv = _export_synthetic(tmp_path, "conventional", aero_kwargs={"lateral_mode": "alpha"})
    xml_path = Path(conv["paths"]["aircraft"])
    assert _function_value_nodes(xml_path, "aero/coefficient/CYb")[-1] == pytest.approx(-0.85)
    assert _function_value_nodes(xml_path, "aero/coefficient/Clb")[-1] == pytest.approx(-0.09)
    assert _function_value_nodes(xml_path, "aero/coefficient/Cnb")[-1] == pytest.approx(0.10)

    # (b) stability skalerleri yok + β üzerinde değerler → uç eğimi (1/rad)
    slope_report = _export_synthetic(
        tmp_path,
        "conventional",
        aero_kwargs={"lateral_mode": "beta", "stability_scalars": False},
    )
    xml_path = Path(slope_report["paths"]["aircraft"])
    assert _function_value_nodes(xml_path, "aero/coefficient/CYb")[-1] == pytest.approx(
        -0.85, rel=2e-3
    )
    assert _function_value_nodes(xml_path, "aero/coefficient/Clb")[-1] == pytest.approx(
        -0.09, rel=2e-3
    )
    assert _function_value_nodes(xml_path, "aero/coefficient/Cnb")[-1] == pytest.approx(
        0.10, rel=2e-3
    )
    lateral_summary = slope_report["aero_model"]["derivatives"]["lateral_beta"]
    assert lateral_summary["Clb"]["kind"] == "const"
    assert "beta egimi" in lateral_summary["Clb"]["source"]
    assert xml_export.verify_variant(slope_report) is True

    # (c) stability yok + α'ya bağlı türev vektörü → α tablosu
    alpha_report = _export_synthetic(
        tmp_path,
        "conventional",
        aero_kwargs={"lateral_mode": "alpha", "stability_scalars": False},
    )
    assert alpha_report["aero_model"]["derivatives"]["lateral_beta"]["Clb"]["kind"] == "alpha"
    root = _parse(Path(alpha_report["paths"]["aircraft"]))
    clb_fn = next(
        fn for fn in root.iter("function") if fn.get("name") == "aero/coefficient/Clb"
    )
    table = clb_fn.find(".//table")
    assert table is not None
    assert (table.find("independentVar").text or "").strip() == "aero/alpha-rad"
    assert len((table.find("tableData").text or "").strip().splitlines()) == 7
    assert xml_export.verify_variant(alpha_report) is True

    # (d) hiçbiri yok → 0 (güvenli varsayılan)
    none_report = _export_synthetic(
        tmp_path,
        "conventional",
        aero_kwargs={"lateral_mode": "none", "stability_scalars": False},
    )
    xml_path = Path(none_report["paths"]["aircraft"])
    assert _function_value_nodes(xml_path, "aero/coefficient/Clb")[-1] == pytest.approx(0.0)
    assert none_report["aero_model"]["derivatives"]["lateral_beta"]["Clb"]["source"] == "yok (0)"


@pytest.mark.sim
def test_linear_fallback_without_grid(tmp_path: Path) -> None:
    """``grid`` yoksa doğrusal türev fallback'i (CL0+CLa·α+CLδe·δe) yazılır."""
    report = _export_synthetic(
        tmp_path, "flying_wing", aero_kwargs={"with_grid": False, "lateral_mode": "none"}
    )
    assert report["aero_model"]["tables"]["mode"] == "linear_fallback"
    assert report["aero_model"]["tables"]["shape"] is None
    assert any("fallback" in note for note in report["notes"])
    xml_path = Path(report["paths"]["aircraft"])
    root = _parse(xml_path)
    cl_fn = next(
        fn for fn in root.iter("function") if fn.get("name") == "aero/coefficient/CLtb"
    )
    assert cl_fn.find(".//table") is None
    assert cl_fn.find(".//sum") is not None
    props = {(node.text or "").strip() for node in cl_fn.iter("property")}
    assert {"aero/qbar-psf", "metrics/Sw-sqft", "aero/alpha-rad",
            "fcs/elevator-pos-rad"} <= props
    values = [float(node.text) for node in cl_fn.iter("value")]
    # CL0, CLa (1/rad), CLde (1/rad; +e = burun-aşağı = CL artışı)
    assert values[0] == pytest.approx(0.10)
    assert values[1] == pytest.approx(3.6)
    assert values[2] == pytest.approx(0.55)
    assert xml_export.verify_variant(report) is True


@pytest.mark.sim
def test_export_jsbsim_xml_delegation_with_synthetic_modules(tmp_path: Path) -> None:
    """``xml_export.export_jsbsim_xml`` aircraft_xml'e delege eder (stub değil)."""
    defn = _make_def("conventional", aircraft_id="jet delegasyon g000")
    model = xml_export.jsbsim_model_name({"aircraft_id": defn["aircraft_id"]})
    out_path = tmp_path / "aircraft.xml"
    calls: dict[str, Any] = {}

    def fake_aero(definition: Any, *, with_grid: bool = True, **_: Any) -> dict[str, Any]:
        calls["aero"] = {"with_grid": with_grid, "aircraft_id": definition["aircraft_id"]}
        return _make_aero(definition, with_grid=with_grid)

    def fake_mass(definition: Any, *, payload_kg: float = 0.0) -> dict[str, Any]:
        calls["mass"] = {"payload_kg": payload_kg}
        return _make_mass(definition, payload_kg=payload_kg)

    monkey_aero = type(sys)("airframe.aero_model")
    monkey_aero.estimate_aircraft_aero = fake_aero
    monkey_mass = type(sys)("airframe.mass_budget")
    monkey_mass.estimate_mass_budget = fake_mass
    previous_aero = sys.modules.get("airframe.aero_model")
    previous_mass = sys.modules.get("airframe.mass_budget")
    try:
        sys.modules["airframe.aero_model"] = monkey_aero
        sys.modules["airframe.mass_budget"] = monkey_mass
        result = xml_export.export_jsbsim_xml(defn, out_path)
        assert result is None
        assert calls["aero"]["with_grid"] is True
        assert calls["aero"]["aircraft_id"] == defn["aircraft_id"]
        assert calls["mass"]["payload_kg"] == 0.0
        # model dosyası out_path'in üst dizinine <model>.xml olarak yazılır
        model_path = tmp_path / f"{model}.xml"
        assert model_path.is_file()
        assert out_path.exists() is False
        # reset adı dosya gövdesinden türetilir: "aircraft.xml" → reset_aircraft.xml
        assert (tmp_path / "reset_aircraft.xml").is_file()
        assert (tmp_path / "engine/F100-PW-229.xml").is_file()
        root = _parse(model_path)
        assert root.tag == "fdm_config"
        reset_root = _parse(tmp_path / "reset_aircraft.xml")
        assert reset_root.get("name") == "reset_aircraft"
        # geçersiz dosya gövdesi → reset_name gen_variant'a düşer
        weird = tmp_path / "weird dir" / "9 bad name.xml"
        weird.parent.mkdir(parents=True, exist_ok=True)
        xml_export.export_jsbsim_xml(defn, weird)
        assert (weird.parent / "reset_gen_variant.xml").is_file()
        assert (weird.parent / f"{model}.xml").is_file()
    finally:
        if previous_aero is None:
            sys.modules.pop("airframe.aero_model", None)
        else:
            sys.modules["airframe.aero_model"] = previous_aero
        if previous_mass is None:
            sys.modules.pop("airframe.mass_budget", None)
        else:
            sys.modules["airframe.mass_budget"] = previous_mass


def test_missing_aero_or_mass_module_raises_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``aero``/``mass`` verilmeden modüller yoksa açık Türkçe ``RuntimeError``."""
    defn = _make_def("conventional")
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "airframe.aero_model", None)
        with pytest.raises(RuntimeError, match="aero_model"):
            export_jsbsim_aircraft(defn, tmp_path / "no_aero")
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "airframe.mass_budget", None)
        with pytest.raises(RuntimeError, match="mass_budget"):
            export_jsbsim_aircraft(defn, tmp_path / "no_mass", aero=_make_aero(defn))


def test_input_validation_errors(tmp_path: Path) -> None:
    """Geçersiz girdiler Türkçe hata fırlatır (sessiz bozuk XML yok)."""
    defn = _make_def("conventional")
    aero = _make_aero(defn)
    mass = _make_mass(defn)
    with pytest.raises(ValueError, match="reset_name"):
        export_jsbsim_aircraft(defn, tmp_path / "r1", reset_name="9bad name",
                               aero=aero, mass=mass)
    with pytest.raises(ValueError, match="payload_kg"):
        export_jsbsim_aircraft(defn, tmp_path / "r2", aero=aero, mass=mass, payload_kg=-1.0)
    with pytest.raises(ValueError, match="payload_kg"):
        export_jsbsim_aircraft(defn, tmp_path / "r3", aero=aero, mass=mass, payload_kg=7000.0)
    with pytest.raises(TypeError, match="aero"):
        export_jsbsim_aircraft(defn, tmp_path / "r4", aero="aero", mass=mass)
    with pytest.raises(TypeError, match="mass"):
        export_jsbsim_aircraft(defn, tmp_path / "r5", aero=aero, mass="mass")
    bad_aero = copy.deepcopy(aero)
    bad_aero["ok"] = False
    bad_aero["warnings"] = ["buildup başarısız"]
    with pytest.raises(ValueError, match="ok=False"):
        export_jsbsim_aircraft(defn, tmp_path / "r6", aero=bad_aero, mass=mass)
    # atalet bilgisi yok (ne mass_balance bloğu ne mass inertia)
    mass_no_inertia = _make_mass(defn)
    mass_no_inertia.pop("inertia_slug_ft2")
    mass_no_inertia.pop("inertia")
    with pytest.raises(ValueError, match="atalet"):
        export_jsbsim_aircraft(defn, tmp_path / "r7", aero=aero, mass=mass_no_inertia)
    # atalet pozitif tanımlı değil
    mass_bad_inertia = _make_mass(defn)
    mass_bad_inertia["inertia_slug_ft2"]["ixz"] = 1e9
    with pytest.raises(ValueError, match="pozitif tanımlı"):
        export_jsbsim_aircraft(defn, tmp_path / "r8", aero=aero, mass=mass_bad_inertia)
    # eksik zorunlu alan
    broken = copy.deepcopy(defn)
    del broken["geometry"]
    with pytest.raises(ValueError, match="zorunlu"):
        export_jsbsim_aircraft(broken, tmp_path / "r9", aero=aero, mass=mass)
    with pytest.raises(TypeError):
        export_jsbsim_aircraft(123, tmp_path / "r10", aero=aero, mass=mass)


@pytest.mark.sim
def test_aircraft_definition_object_input_equivalent(tmp_path: Path) -> None:
    """``AircraftDefinition`` nesnesi ile sözlük aynı XML'i üretir."""
    defn = _make_def("canard")
    parsed = AircraftDefinition.from_dict(defn)
    aero = _make_aero(defn)
    mass = _make_mass(defn)
    report_dict = export_jsbsim_aircraft(defn, tmp_path / "dict", aero=aero, mass=mass)
    report_obj = export_jsbsim_aircraft(parsed, tmp_path / "obj", aero=aero, mass=mass)
    assert report_dict["sha256"] == report_obj["sha256"]
    assert report_obj["layout"] == "canard"
    assert report_obj["mixer"]["mixer"] == "canard_elevon"
    assert xml_export.verify_variant(report_obj) is True


@pytest.mark.sim
def test_tailless_metrics_tails_zero_and_tail_volume_derivation(tmp_path: Path) -> None:
    """Tailless → htail/vtail 0; tails/fuselage yoksa türetim (tvr + L_fus)."""
    fw = _export_synthetic(tmp_path, "flying_wing")
    root = _parse(Path(fw["paths"]["aircraft"]))
    metrics = root.find("metrics")
    assert float(metrics.findtext("htailarea")) == 0.0
    assert float(metrics.findtext("vtailarea")) == 0.0
    assert float(metrics.findtext("htailarm")) == 0.0
    assert fw["geometry"]["tail"]["has_h"] is False
    assert fw["geometry"]["tail"]["canard_area_m2"] == 0.0

    # tails + fuselage bloğu olmayan conventional: türetim (V_H = 0.43·tvr, L=1.45·span)
    defn = _make_def("conventional")
    defn.pop("tails")
    defn.pop("fuselage")
    report = export_jsbsim_aircraft(
        defn, tmp_path / "derived_tail", aero=_make_aero(defn), mass=_make_mass(defn)
    )
    tail = report["geometry"]["tail"]
    assert tail["has_h"] and tail["has_v"]
    area = report["geometry"]["reference"]["area_m2"]
    span = report["geometry"]["reference"]["span_m"]
    mac = report["geometry"]["reference"]["mac_m"]
    length = 1.45 * span
    assert report["geometry"]["fuselage_length_m"] == pytest.approx(length)
    assert tail["h_area_m2"] == pytest.approx(0.43 * 0.72 * area * mac / (0.33 * length))
    assert tail["v_area_m2"] == pytest.approx(0.135 * 0.72 * area * span / (0.32 * length))
    assert tail["h_arm_m"] == pytest.approx(0.33 * length)
    assert tail["v_arm_m"] == pytest.approx(0.32 * length)
    assert xml_export.verify_variant(report) is True

    # canard: htail 0, canard alanı ayrı raporlanır (V_C = 0.12·tvr, kol 0.24·L)
    canard_def = _make_def("canard")
    canard_def.pop("tails")
    canard_def.pop("fuselage")
    canard_report = export_jsbsim_aircraft(
        canard_def, tmp_path / "canard_tail", aero=_make_aero(canard_def),
        mass=_make_mass(canard_def),
    )
    canard_tail = canard_report["geometry"]["tail"]
    assert canard_tail["has_canard"] is True and canard_tail["has_h"] is False
    canard_area = report["geometry"]["reference"]["area_m2"]
    canard_mac = report["geometry"]["reference"]["mac_m"]
    canard_length = 1.25 * 9.96  # canard layout → 1.25·span
    assert canard_tail["canard_area_m2"] == pytest.approx(
        0.12 * 0.72 * canard_area * canard_mac / (0.24 * canard_length)
    )
    canard_root = _parse(Path(canard_report["paths"]["aircraft"]))
    assert float(canard_root.find("metrics/htailarea").text) == 0.0
    assert canard_report["fcs"]["channels"]["elevator"]["source"] == "mixer"
    assert xml_export.verify_variant(canard_report) is True


@pytest.mark.sim
def test_tail_volume_zero_geometry_suppresses_tail_even_with_tails_block(
    tmp_path: Path,
) -> None:
    """``tail_volume_ratio=0`` → kuyruk alanları 0 (tailless konvansiyon)."""
    defn = _make_def("conventional")
    defn["geometry"]["tail_volume_ratio"] = 0.0
    defn["tails"] = {"kind": "conventional"}
    report = export_jsbsim_aircraft(
        defn, tmp_path / "tvr0", aero=_make_aero(defn), mass=_make_mass(defn)
    )
    assert report["geometry"]["tail"]["h_area_m2"] == 0.0
    assert report["geometry"]["tail"]["v_area_m2"] == 0.0
    assert xml_export.verify_variant(report) is True


@pytest.mark.sim
def test_flight_control_ranges_follow_mixer_and_defaults(tmp_path: Path) -> None:
    """FCS kanal ``range`` sınırları mixer ``max_deg``'den (rad) gelir; boş kanal varsayılanı."""
    # flying_wing: elevonlar 25° → elevator/aileron ±25°; rudder boş kanal →
    # aero.control.rudder.delta_max_deg (20°)
    fw = _export_synthetic(tmp_path, "flying_wing")
    fcs = fw["fcs"]["channels"]
    assert fcs["elevator"]["max_deg"] == 25.0 and fcs["elevator"]["source"] == "mixer"
    assert fcs["aileron"]["max_deg"] == 25.0 and fcs["aileron"]["source"] == "mixer"
    assert fcs["rudder"]["max_deg"] == 20.0
    assert fcs["rudder"]["source"] == "aero.control.rudder.delta_max_deg"
    # aero.control'de delta_max_deg yoksa _DEFAULT_CHANNEL_MAX_DEG (20) kullanılır
    defn_default = _make_def("flying_wing")
    aero_no_dmax = _make_aero(defn_default)
    del aero_no_dmax["control"]["rudder"]["delta_max_deg"]
    report_default = export_jsbsim_aircraft(
        defn_default, tmp_path / "fw_default_rudder", aero=aero_no_dmax,
        mass=_make_mass(defn_default),
    )
    assert report_default["fcs"]["channels"]["rudder"]["max_deg"] == 20.0
    assert report_default["fcs"]["channels"]["rudder"]["source"] == "default"
    assert xml_export.verify_variant(report_default) is True
    root = _parse(Path(fw["paths"]["aircraft"]))
    scales = {}
    for component in root.find("flight_control").iter("aerosurface_scale"):
        output = component.find("output")
        if output is not None and (output.text or "").strip():
            scales[(output.text or "").strip()] = component
    elev_range = scales["fcs/elevator-pos-rad"].find("range")
    assert float(elev_range.findtext("max")) == pytest.approx(25.0 * RAD_PER_DEG, abs=1e-4)
    assert float(elev_range.findtext("min")) == pytest.approx(-25.0 * RAD_PER_DEG, abs=1e-4)
    assert (
        scales["fcs/elevator-pos-rad"].findtext("input").strip() == "fcs/elevator-cmd-norm"
    )
    sb_range = scales["fcs/speedbrake-pos-rad"].find("range")
    assert float(sb_range.findtext("min")) == 0.0
    assert float(sb_range.findtext("max")) == pytest.approx(45.0 * RAD_PER_DEG, abs=1e-3)
    # aero.control.delta_max_deg boş kanal için kaynak olur (mixer max 0 iken)
    defn = _make_def("v_tail")
    defn["control_surfaces"] = [
        {"name": "left_ruddervator", "kind": "ruddervator", "surface": "vtail",
         "side": "left", "deflection_max_deg": 18.0},
        {"name": "right_ruddervator", "kind": "ruddervator", "surface": "vtail",
         "side": "right", "deflection_max_deg": 18.0},
    ]
    aero = _make_aero(defn)
    aero["control"]["aileron"]["delta_max_deg"] = 14.0
    report = export_jsbsim_aircraft(
        defn, tmp_path / "vt_no_aileron", aero=aero, mass=_make_mass(defn)
    )
    aileron_ch = report["fcs"]["channels"]["aileron"]
    assert aileron_ch["max_deg"] == 14.0
    assert aileron_ch["source"] == "aero.control.aileron.delta_max_deg"
    assert report["fcs"]["channels"]["elevator"]["max_deg"] == 18.0
    assert xml_export.verify_variant(report) is True


# ---------------------------------------------------------------------------
# Yardımcı: JSBSim açık döngü koşumu
# ---------------------------------------------------------------------------


def _jsbsim_open_loop(
    report: dict[str, Any],
    *,
    fuel_lbs: float = 3000.0,
    throttle: float = 0.6,
    seconds: float = 5.0,
    dt: float = 1.0 / 120.0,
) -> dict[str, Any]:
    """Modeli yükler, ``load_ic`` + tank yakıtı + ``run_ic`` → açık döngü koşar.

    Returns:
        ``fdm``, ``weight_lbs`` (run_ic sonrası ilk okuma), ``expected_lbs``,
        ``samples`` (her ~1 s + son adım).
    """
    jsbsim = pytest.importorskip("jsbsim")
    out_dir = Path(report["out_dir"])
    fdm = jsbsim.FGFDMExec(None)
    fdm.set_debug_level(0)
    fdm.set_root_dir(str(Path(jsbsim.__file__).resolve().parent))
    fdm.set_aircraft_path(str(out_dir))
    loaded = bool(fdm.load_model(report["model"], False))
    ic_loaded = fdm.load_ic(report["reset_ic"], True)
    assert loaded is True
    assert ic_loaded is not False
    engine_count = int(report["propulsion"]["count"])
    for index in range(engine_count):
        fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)
    fdm.set_property_value("propulsion/tank[0]/contents-lbs", fuel_lbs / 2.0)
    fdm.set_property_value("propulsion/tank[1]/contents-lbs", fuel_lbs / 2.0)
    fdm.set_property_value("propulsion/tank[2]/contents-lbs", 0.0)
    fdm.set_property_value("propulsion/tank[3]/contents-lbs", 0.0)
    fdm.run_ic()
    fdm.set_dt(dt)
    weight_lbs = float(fdm.get_property_value("inertia/weight-lbs"))
    empty_kg = float(report["mass_balance"]["empty_kg"])
    expected_lbs = empty_kg / 0.45359237 + fuel_lbs
    fdm.set_property_value("fcs/throttle-cmd-norm", throttle)
    fdm.set_property_value("fcs/elevator-cmd-norm", 0.0)
    fdm.set_property_value("fcs/aileron-cmd-norm", 0.0)
    fdm.set_property_value("fcs/rudder-cmd-norm", 0.0)
    steps = round(seconds / dt)
    samples: list[dict[str, float]] = []
    for step in range(steps):
        fdm.run()
        if (step + 1) % 120 == 0 or step == steps - 1:
            samples.append(
                {key: float(fdm.get_property_value(key)) for key in _STATE_KEYS}
            )
    return {
        "fdm": fdm,
        "weight_lbs": weight_lbs,
        "expected_lbs": expected_lbs,
        "samples": samples,
        "dt": dt,
    }


def _assert_open_loop_evidence(
    report: dict[str, Any], flight: dict[str, Any], *, min_speed_kt: float = 8.0
) -> dict[str, float]:
    """Açık döngü kanıtı: ağırlık, sonluluk, yerde makul duruş, CL tablosu."""
    weight_lbs = flight["weight_lbs"]
    expected_lbs = flight["expected_lbs"]
    # kütle: inertia/weight-lbs = (empty_kg + yakıt) lbs (yazım 3 ondalık; tolerans %0.1)
    assert weight_lbs == pytest.approx(expected_lbs, rel=1e-3, abs=1.0)
    samples = flight["samples"]
    assert len(samples) >= 5
    for sample in samples:
        for key, value in sample.items():
            assert math.isfinite(value), f"{report['model']}: {key} sonlu değil: {value}"
    # 5 s sonunda hâlâ yerde, düz, rüzgâra karşı (psi 180), gazla hızlanmış
    last = samples[-1]
    first = samples[0]
    assert last["attitude/psi-deg"] == pytest.approx(180.0, abs=1.0)
    assert 4.0 <= last["position/h-sl-ft"] <= 8.0
    assert abs(last["attitude/pitch-deg"]) < 5.0
    assert abs(last["attitude/roll-deg"]) < 5.0
    assert abs(last["velocities/q-aero-rad_sec"]) < 0.5
    assert abs(last["velocities/p-aero-rad_sec"]) < 0.5
    assert abs(last["velocities/r-aero-rad_sec"]) < 0.5
    assert last["velocities/vc-kts"] > min_speed_kt
    assert last["velocities/vc-kts"] > first["velocities/vc-kts"]
    assert last["aero/qbar-psf"] > 0.5
    # CL kanıtı: aero/coefficient/CLtb / (qbar · Sw) == XML CL tablosu (α, δe)
    xml_path = Path(report["paths"]["aircraft"])
    table = _read_table2(xml_path, "LIFT", "aero/coefficient/CLtb")
    qbar = last["aero/qbar-psf"]
    sw = last["metrics/Sw-sqft"]
    cl_force = last["aero/coefficient/CLtb"] / (qbar * sw)
    cl_table = _bilinear(table, last["aero/alpha-rad"], last["fcs/elevator-pos-rad"])
    assert cl_force == pytest.approx(cl_table, abs=2e-3)
    # CLq + CLsb (δsb=0) terimleriyle toplam CL de tabloyla makul uyuşur
    cl_total = (
        last["aero/coefficient/CLtb"]
        + last["aero/coefficient/CLq"]
        + last["aero/coefficient/CLDsb"]
    ) / (qbar * sw)
    assert cl_total == pytest.approx(cl_table, abs=2e-2)
    # CD/Cm tabloları da JSBSim tarafından değerlendirilmiş olmalı
    assert abs(last["aero/coefficient/CDtb"]) > 0.0
    assert math.isfinite(last["aero/coefficient/Cmtb"])
    # JSBSim 1.3.3'te aero/clsq pratikte 0 kalır (vestigial); doluysa CL ile uyuşmalı
    if abs(last["aero/clsq"]) > 1e-9:
        assert last["aero/clsq"] == pytest.approx(cl_table, abs=5e-2)
    return {
        "weight_lbs": weight_lbs,
        "expected_lbs": expected_lbs,
        "final_alt_ft": last["position/h-sl-ft"],
        "final_vc_kt": last["velocities/vc-kts"],
        "final_alpha_deg": last["aero/alpha-deg"],
        "final_qbar_psf": qbar,
        "cl_force": cl_force,
        "cl_table": cl_table,
        "cl_diff": cl_force - cl_table,
        "clsq": last["aero/clsq"],
    }


# ---------------------------------------------------------------------------
# @pytest.mark.sim — sentetik dört düzen (JSBSim gerekir, AeroSandbox gerekmez)
# ---------------------------------------------------------------------------


@pytest.mark.sim
@pytest.mark.parametrize("layout", LAYOUTS)
def test_sim_synthetic_layout_loads_flys_5s_and_matches_cl_table(
    tmp_path: Path, layout: str
) -> None:
    """Sentetik aero ile dört düzen: yükle → run_ic → 5 s açık döngü → CL tablosu."""
    report = _export_synthetic(tmp_path, layout)
    assert xml_export.verify_variant(report) is True
    flight = _jsbsim_open_loop(report, seconds=5.0, throttle=0.6)
    evidence = _assert_open_loop_evidence(report, flight)
    assert abs(evidence["cl_diff"]) < 2e-3, evidence
    # mixer bloğu raporla uyumlu ve doğru tür
    expected_mixer = {
        "conventional": "conventional",
        "flying_wing": "tailless_elevon",
        "v_tail": "ruddervator",
        "canard": "canard_elevon",
    }[layout]
    assert report["mixer"]["mixer"] == expected_mixer
    assert report["mixer"] == fcs_mixer.layout_mixer(_make_def(layout))


@pytest.mark.sim
def test_sim_synthetic_elevator_sign_is_nose_down_for_all_layouts(tmp_path: Path) -> None:
    """Açık döngüde +elevator-cmd-norm → +pos-rad → Cm azalır (burun-aşağı), tüm düzenler."""
    jsbsim = pytest.importorskip("jsbsim")
    for layout in LAYOUTS:
        report = _export_synthetic(tmp_path / layout, layout)
        out_dir = Path(report["out_dir"])
        fdm = jsbsim.FGFDMExec(None)
        fdm.set_debug_level(0)
        fdm.set_root_dir(str(Path(jsbsim.__file__).resolve().parent))
        fdm.set_aircraft_path(str(out_dir))
        assert fdm.load_model(report["model"], False)
        assert fdm.load_ic(report["reset_ic"], True) is not False
        fdm.set_property_value("propulsion/engine[0]/set-running", 1)
        fdm.set_property_value("propulsion/tank[0]/contents-lbs", 1000.0)
        fdm.set_property_value("propulsion/tank[1]/contents-lbs", 1000.0)
        fdm.run_ic()
        fdm.set_dt(1.0 / 120.0)
        fdm.set_property_value("fcs/throttle-cmd-norm", 0.6)
        for _ in range(180):
            fdm.run()
        cm_before = fdm.get_property_value("aero/coefficient/Cmtb")
        elev_max_rad = report["fcs"]["channels"]["elevator"]["max_rad"]
        fdm.set_property_value("fcs/elevator-cmd-norm", 0.5)
        fdm.run()
        fdm.run()
        pos_rad = fdm.get_property_value("fcs/elevator-pos-rad")
        cm_after = fdm.get_property_value("aero/coefficient/Cmtb")
        assert pos_rad == pytest.approx(0.5 * elev_max_rad, rel=1e-4)
        assert cm_after < cm_before - 1.0, f"{layout}: +elevator Cm azaltmadı"
        fdm.set_property_value("fcs/elevator-cmd-norm", -0.5)
        fdm.run()
        fdm.run()
        cm_neg = fdm.get_property_value("aero/coefficient/Cmtb")
        assert cm_neg > cm_before + 1.0, f"{layout}: -elevator Cm artırmadı"


@pytest.mark.sim
def test_sim_synthetic_payload_weight_and_twin_engine_thrust(tmp_path: Path) -> None:
    """Payload kütlesi JSBSim ağırlığına eklenir; 2 motor da gaz alır (indeksli çıkış)."""
    jsbsim = pytest.importorskip("jsbsim")
    # --- payload ---
    report = _export_synthetic(
        tmp_path, "conventional", payload_kg=300.0, payload_station_m=0.5
    )
    flight = _jsbsim_open_loop(report, fuel_lbs=2000.0, seconds=1.0, throttle=0.6)
    # empty_kg (payload dâhil) = 6700 kg → 6700/0.45359237 + 2000 lbs
    assert report["mass_balance"]["empty_kg"] == pytest.approx(6700.0)
    assert flight["weight_lbs"] == pytest.approx(6700.0 / 0.45359237 + 2000.0, rel=1e-3)
    # --- twin engine ---
    defn = _make_def("conventional", aircraft_id="w11_twin_synthetic_g000")
    defn["engine"] = {"type": "turbofan", "count": 2, "max_thrust_n": 76000.0}
    twin = export_jsbsim_aircraft(
        defn, tmp_path / "twin", reset_name="gen_variant",
        aero=_make_aero(defn), mass=_make_mass(defn),
    )
    assert xml_export.verify_variant(twin) is True
    fdm = jsbsim.FGFDMExec(None)
    fdm.set_debug_level(0)
    fdm.set_root_dir(str(Path(jsbsim.__file__).resolve().parent))
    fdm.set_aircraft_path(str(Path(twin["out_dir"])))
    assert fdm.load_model(twin["model"], False)
    assert fdm.load_ic(twin["reset_ic"], True) is not False
    for index in range(2):
        fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)
    fdm.set_property_value("propulsion/tank[0]/contents-lbs", 2000.0)
    fdm.set_property_value("propulsion/tank[1]/contents-lbs", 2000.0)
    fdm.run_ic()
    fdm.set_dt(1.0 / 120.0)
    fdm.set_property_value("fcs/throttle-cmd-norm", 0.6)
    for _ in range(60):
        fdm.run()
    thrust_0 = fdm.get_property_value("propulsion/engine[0]/thrust-lbs")
    thrust_1 = fdm.get_property_value("propulsion/engine[1]/thrust-lbs")
    assert thrust_0 > 1000.0 and thrust_1 > 1000.0
    assert thrust_1 == pytest.approx(thrust_0, rel=0.05)


# ---------------------------------------------------------------------------
# @pytest.mark.sim — gerçek aero_model + mass_budget entegrasyonu
# ---------------------------------------------------------------------------


def _require_real_modules() -> None:
    """Gerçek ``aero_model``/``mass_budget`` + AeroSandbox yoksa testi atla."""
    for module_name in ("airframe.aero_model", "airframe.mass_budget"):
        if importlib.util.find_spec(module_name) is None:
            pytest.skip(f"{module_name} henüz yok")
    try:
        import aerosandbox  # noqa: F401
    except ImportError as exc:  # pragma: no cover — opsiyonel sim bağımlılığı
        pytest.skip(f"aerosandbox yok: {exc}")


@pytest.fixture(scope="module")
def real_models(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    """Dört düzen için GERÇEK ``estimate_aircraft_aero`` + ``estimate_mass_budget``."""
    _require_real_modules()
    out_root = tmp_path_factory.mktemp("w11_real_models")
    reports: dict[str, dict[str, Any]] = {}
    for layout in LAYOUTS:
        defn = _make_def(layout)
        reports[layout] = export_jsbsim_aircraft(
            defn, out_root / layout, reset_name="gen_variant"
        )
    return reports


@pytest.mark.sim
def test_sim_real_modules_four_layouts_load_fly_and_match_cl(
    real_models: dict[str, dict[str, Any]]
) -> None:
    """GERÇEK aero_model/mass_budget ile dört düzen: yükle, 5 s uç, kanıtla."""
    for layout in LAYOUTS:
        report = real_models[layout]
        assert report["kind"] == "generated"
        assert report["aero_model"]["source"] == "estimate_aircraft_aero"
        assert report["mass_balance"]["estimate_source"] == "estimate_mass_budget"
        assert xml_export.verify_variant(report) is True
        assert report["aero_model"]["tables"]["mode"] == "grid_2d"
        assert report["aero_model"]["tables"]["shape"] == [14, 9]
        # gerçek türevler sonlu ve işaretçe makul
        stability = report["aero_model"]["stability"]
        assert stability["CLa"] > 0.0
        assert stability["Cmq"] < 0.0 and stability["Clp"] < 0.0
        flight = _jsbsim_open_loop(report, fuel_lbs=3000.0, seconds=5.0, throttle=0.6)
        evidence = _assert_open_loop_evidence(report, flight)
        assert abs(evidence["cl_diff"]) < 2e-3, (layout, evidence)


@pytest.mark.sim
def test_sim_real_modules_export_jsbsim_xml_delegation(tmp_path: Path) -> None:
    """Gerçek modüllerle ``xml_export.export_jsbsim_xml`` → yüklenebilir model."""
    _require_real_modules()
    jsbsim = pytest.importorskip("jsbsim")
    defn = _make_def("conventional", aircraft_id="w11_delegate_real_g000")
    model = xml_export.jsbsim_model_name({"aircraft_id": defn["aircraft_id"]})
    out_path = tmp_path / "aircraft.xml"
    assert xml_export.export_jsbsim_xml(defn, out_path) is None
    model_path = tmp_path / f"{model}.xml"
    reset_path = tmp_path / "reset_aircraft.xml"
    assert model_path.is_file() and reset_path.is_file()
    root = _parse(model_path)
    assert root.tag == "fdm_config"
    emptywt = float(root.findtext("mass_balance/emptywt"))
    fdm = jsbsim.FGFDMExec(None)
    fdm.set_debug_level(0)
    fdm.set_root_dir(str(Path(jsbsim.__file__).resolve().parent))
    fdm.set_aircraft_path(str(tmp_path))
    assert fdm.load_model(model, False) is True
    assert fdm.load_ic("reset_aircraft", True) is not False
    fdm.set_property_value("propulsion/engine[0]/set-running", 1)
    fdm.set_property_value("propulsion/tank[0]/contents-lbs", 1000.0)
    fdm.set_property_value("propulsion/tank[1]/contents-lbs", 1000.0)
    fdm.run_ic()  # tek run_ic (stok akışı): tank yakıtı ağırlığa burada katılır
    # cg_trim 0 lb (W12.2) → ağırlık = emptywt + tank (2000 lbs); tolerans yazım 3 ondalık
    weight = fdm.get_property_value("inertia/weight-lbs")
    assert weight == pytest.approx(emptywt + 2000.0, abs=0.05)
    fdm.set_dt(1.0 / 120.0)
    fdm.set_property_value("fcs/throttle-cmd-norm", 0.6)
    for _ in range(240):
        fdm.run()
    for key in ("aero/alpha-deg", "attitude/pitch-deg", "attitude/roll-deg",
                "attitude/psi-deg", "position/h-sl-ft", "velocities/vc-kts",
                "aero/qbar-psf"):
        assert math.isfinite(fdm.get_property_value(key))
    assert fdm.get_property_value("velocities/vc-kts") > 3.0


@pytest.mark.sim
def test_sim_real_modules_grid_matches_source_aero(
    real_models: dict[str, dict[str, Any]]
) -> None:
    """Gerçek modül tanımlarında XML tablosu kaynak ``aero.grid`` ile örtüşür."""
    _require_real_modules()
    from airframe.aero_model import estimate_aircraft_aero

    for layout in LAYOUTS:
        report = real_models[layout]
        aero = estimate_aircraft_aero(_make_def(layout), with_grid=True)  # lru_cache isabeti
        grid = aero["grid"]
        sign_e = report["aero_model"]["control_signs"]["elevator"]
        xml_path = Path(report["paths"]["aircraft"])
        for axis_name, function_name, key in (
            ("LIFT", "aero/coefficient/CLtb", "CL"),
            ("PITCH", "aero/coefficient/Cmtb", "Cm"),
            ("DRAG", "aero/coefficient/CDtb", "CD"),
        ):
            table = _read_table2(xml_path, axis_name, function_name)
            assert len(table["rows"]) == len(grid["alpha_deg"])
            assert len(table["cols"]) == len(grid["delta_deg"])
            assert len(table["cols"]) == report["aero_model"]["tables"]["shape"][1]
            sample = report["aero_model"]["tables"]["sample"]
            assert table["rows"][sample["row"]][1][sample["col"]] == pytest.approx(
                float(sample[key]), abs=1e-5
            )
            # tablo sütun ekseni: e_xml = sign_e · δ_aero (artan sırada radyan)
            expected_cols = sorted(sign_e * d * RAD_PER_DEG for d in grid["delta_deg"])
            assert table["cols"] == pytest.approx(expected_cols, abs=1e-5)
            # hücre kanıtı: XML(α_i, e_j) == aero(α_i, δ_aero = sign_e·e_j)
            row_index = len(grid["alpha_deg"]) // 2
            for col_xml in (0, len(table["cols"]) // 2, len(table["cols"]) - 1):
                e_deg = table["cols"][col_xml] / RAD_PER_DEG
                delta_aero = sign_e * e_deg
                col_aero = min(
                    range(len(grid["delta_deg"])),
                    key=lambda j: abs(grid["delta_deg"][j] - delta_aero),
                )
                # 5 ondalık radyan yazımı → dereceye dönüşte ~3e-4° yuvarlama
                assert abs(grid["delta_deg"][col_aero] - delta_aero) < 1e-3
                assert table["rows"][row_index][1][col_xml] == pytest.approx(
                    float(grid["elevator"][key][row_index][col_aero]), abs=1e-4
                )
