"""W11-AERO testleri — ``airframe/aero_model.py`` ve ``airframe/kulfan.py``.

Kapsam (plan ``docs/w11_plan.md`` §2.1 ve §5):

* Varsayılan ``AircraftDefinition.example()`` (v1.1, blok yok) → fallback
  geometri (3 istasyonlu kanat + türetilmiş kuyruk/gövde), gerçek AeroBuildup
  türevleri (CLa > 0, Cma < 0, Clp < 0, Cnb > 0, Cnr < 0), pozitif statik
  marj, trim, LiftingLine CLmax, VLM çapraz kontrolü, ızgara boyut/trendleri.
* v2 "uçan kanat" sözlüğü (sweep 40°, taper 0.6, twist −3°, kamber 0.02,
  cg_fraction 0.25, tailless, Kulfan uç profili) → ``static_margin > 0``
  (plan §5 tarifi; bu geometride ölçülen değer ≈ +0.018 MAC).
* Kontrol türevleri işaret sözleşmesi (``fcs_mixer`` ile uyumlu):
  ``elevator +`` = burun-aşağı (fiziksel TE-down) → konvansiyonel / uçan kanat
  / V-kuyrukta ``dCL/dδe > 0``, ``dCm/dδe < 0``; ``aileron +`` = sağa yatış →
  ``dCl/dδa > 0``; ``rudder +`` = burnu sağa → ``dCn/dδr > 0``. Canard
  düzeninde burun-aşağı komutu canard'ı TE-yukarı kaldırdığından
  ``dCL/dδe < 0`` (ve ``dCm/dδe < 0``) beklenir.
* Kulfan CST 8+8: ``kulfan_airfoil`` gerçekten ``asb.KulfanAirfoil`` çağırır
  (spy + tip denetimi), VLM/LiftingLine gibi bölme (blend) yollarında çalışır.
* Determinizm (önbellek temizlense de aynı sonuç), önbellek hızlanması,
  ``timing_s``, hata durumları (bozuk geometri → açık ``ValueError``),
  v1.2 örnek tanımı + ``le_x_m`` işaret uyumluluğu.

Tüm dosya ``@pytest.mark.sim`` işaretlidir: gerçek AeroSandbox (NeuralFoil,
VLM, LiftingLine) koşumları içerir; mock yoktur. Ağır tanımlar modül kapsamlı
fixture'larda bir kez hesaplanır (önbellek + az sayıda tanım).
"""

from __future__ import annotations

import copy
import itertools
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from airframe import aero_model as am
from airframe import kulfan as kf
from airframe.definition import AircraftDefinition

#: ``[sim]`` ekstrası kurulu değilse koleksiyon kırılmaz: AeroSandbox import'u
#: güvenli denemeyle yapılır ve tüm testler ``skipif`` ile atlanır. Kuruluyken
#: davranış değişmez (``airframe`` modülleri asb'yi zaten tembel import eder).
try:
    import aerosandbox as asb
except ImportError:  # pragma: no cover - aerosandbox kurulu değil
    asb = None  # type: ignore[assignment]

pytestmark = [
    pytest.mark.sim,
    pytest.mark.skipif(asb is None, reason="aerosandbox kurulu değil: pip install '.[sim]'"),
]

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_V120 = REPO_ROOT / "tests" / "data" / "aircraft_def_v120_sample.json"

#: Sözleşme (plan §2.1) tepe düzey anahtarları — istisnasız bulunmalı.
CONTRACT_KEYS: tuple[str, ...] = (
    "ok", "aircraft_id", "layout", "timing_s", "reference", "geometry_summary",
    "stability", "control", "grid", "vlm_crosscheck", "warnings",
)
CONTROL_CHANNELS: tuple[str, ...] = ("elevator", "aileron", "rudder")
STAB_KEYS: tuple[str, ...] = (
    "CLa", "CDa", "Cma", "CYb", "Clb", "Cnb", "Clp", "Cmq", "Cnr", "Cyp", "Cnp", "Cyr",
    "CL0", "CD0", "Cm0", "x_np_m", "x_cg_m", "static_margin", "alpha_trim_deg",
    "CL_trim", "LD_trim", "CL_approach", "CL_max_ll", "alpha_stall_ll_deg",
)


# =============================================================================
# Yardımcılar: v2 tanımları ve düz sayı yardımcıları
# =============================================================================


def _assert_json_clean(result: dict[str, Any]) -> None:
    """Sonuçta NaN/Inf yok: ``json.dumps(..., allow_nan=False)`` geçmeli."""
    json.dumps(result, allow_nan=False)


def _assert_finite_tree(value: Any, where: str = "result") -> None:
    """İç içe sözlük/listelerdeki tüm sayılar sonlu mu (None serbest)?"""
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_tree(item, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _assert_finite_tree(item, f"{where}[{i}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        assert math.isfinite(float(value)), f"{where}: sonlu olmayan sayı {value!r}"


def _flying_wing_definition() -> dict[str, Any]:
    """Plan §5 tarifi: sweep 40°, taper 0.6, twist −3°, kamber 0.02, cg 0.25, tailless.

    Kanat: b=13 m, S=21 m² (AR≈8.05), 5 istasyon; uç profili Kulfan CST 8+8
    (``KULFAN_CAMBERED_2``), gövde bloğu yok (uçan kanat gövdesiz modellenir),
    iki elevon (``elevon_left``/``elevon_right``, v1.2 ``control_surfaces``).
    """
    span, area = 13.0, 21.0
    taper, sweep_deg, twist_tip = 0.6, 40.0, -3.0
    root_chord = 2.0 * area / (span * (1.0 + taper))
    tip_chord = root_chord * taper
    tan_sweep = math.tan(math.radians(sweep_deg))
    stations = []
    for y_frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        chord = root_chord + (tip_chord - root_chord) * y_frac
        stations.append({
            "y_frac": y_frac,
            "chord_m": round(chord, 5),
            "le_x_m": round(-tan_sweep * y_frac * span / 2.0, 5),
            "z_m": 0.0,
            "twist_deg": round(twist_tip * y_frac, 4),
            "airfoil": {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.10},
        })
    stations[-1]["airfoil"] = {
        "kind": "kulfan",
        "upper": list(kf.KULFAN_CAMBERED_2["upper"]),
        "lower": list(kf.KULFAN_CAMBERED_2["lower"]),
        "trailing_edge_thickness": kf.KULFAN_CAMBERED_2["trailing_edge_thickness"],
        "name": "kulfan_cambered_2",
    }
    return {
        "aircraft_id": "fw_w11_test",
        "generation": 0,
        "geometry": {
            "wingspan_m": span, "wing_area_m2": area, "sweep_deg": sweep_deg,
            "tail_volume_ratio": 0.0, "gear_height_m": 1.5, "cg_fraction": 0.25,
            "control_surface_scale": 1.0,
        },
        "mass": {"empty_kg": 2500.0, "mtow_kg": 4200.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 12000.0},
        "topology": {"layout": "flying_wing"},
        "planform": {"stations": stations, "dihedral_deg": 0.0},
        "tails": {
            "kind": "tailless", "hstab_area_m2": 0.0, "vstab_area_m2": 0.0,
            "canard_area_m2": 0.0, "span_m": 0.0,
        },
        "control_surfaces": [
            {
                "name": "elevon_left", "kind": "elevon", "surface": "wing", "side": "left",
                "span_frac": [0.55, 0.95], "chord_frac": [0.72, 0.98],
                "deflection_max_deg": 20.0, "mix": {"elevator": 1.0, "aileron": 1.0},
            },
            {
                "name": "elevon_right", "kind": "elevon", "surface": "wing", "side": "right",
                "span_frac": [0.55, 0.95], "chord_frac": [0.72, 0.98],
                "deflection_max_deg": 20.0, "mix": {"elevator": 1.0, "aileron": -1.0},
            },
        ],
    }


def _vtail_definition() -> dict[str, Any]:
    """V-kuyruk (ruddervator): toplam 12 m² eğik fin (span 7 m, cant 45°, kol 4.8 m)."""
    data = AircraftDefinition.example().to_dict()
    data["aircraft_id"] = "vtail_w11_test"
    data["topology"] = {"layout": "v_tail"}
    data["tails"] = {
        "kind": "v_tail", "hstab_area_m2": 6.0, "vstab_area_m2": 6.0, "span_m": 7.0,
        "arm_m": 4.8, "fin_cant_deg": 45.0, "taper": 0.42, "thickness_ratio": 0.09,
    }
    return data


def _canard_definition() -> dict[str, Any]:
    """Canard düzeni: küçük ön yüzey (2 m², span 3.8 m) + dikey fin + kanat."""
    data = AircraftDefinition.example().to_dict()
    data["aircraft_id"] = "canard_w11_test"
    data["geometry"]["cg_fraction"] = 0.0
    data["topology"] = {"layout": "canard"}
    data["tails"] = {
        "kind": "canard", "canard_area_m2": 2.0, "vstab_area_m2": 5.5, "span_m": 3.8,
        "sweep_deg": 5.0, "taper": 0.5, "thickness_ratio": 0.09,
    }
    return data


# =============================================================================
# Modül kapsamlı fixture'lar (her tanım bir kez hesaplanır)
# =============================================================================


@pytest.fixture(scope="module")
def example_full() -> dict[str, Any]:
    am.clear_aero_cache()
    return am.estimate_aircraft_aero(AircraftDefinition.example())


@pytest.fixture(scope="module")
def example_light(example_full: dict[str, Any]) -> dict[str, Any]:
    return am.estimate_aircraft_aero(AircraftDefinition.example(), with_grid=False)


@pytest.fixture(scope="module")
def fw_light() -> dict[str, Any]:
    return am.estimate_aircraft_aero(_flying_wing_definition(), with_grid=False)


@pytest.fixture(scope="module")
def fw_full() -> dict[str, Any]:
    return am.estimate_aircraft_aero(_flying_wing_definition())


@pytest.fixture(scope="module")
def vtail_light() -> dict[str, Any]:
    return am.estimate_aircraft_aero(_vtail_definition(), with_grid=False)


@pytest.fixture(scope="module")
def canard_light() -> dict[str, Any]:
    return am.estimate_aircraft_aero(_canard_definition(), with_grid=False)


# =============================================================================
# 1) Varsayılan tanım (AircraftDefinition.example) — sözleşme, türevler, trim
# =============================================================================


def test_example_contract_keys_and_reference(
    example_full: dict[str, Any], example_light: dict[str, Any]
) -> None:
    """Sözleşme anahtarları, referans blok, koordinat dönüşümü, zamanlama, JSON temizliği."""
    for result in (example_full, example_light):
        for key in CONTRACT_KEYS:
            assert key in result, f"sözleşme anahtarı eksik: {key}"
        assert result["ok"] is True
        assert result["aircraft_id"] == "jet_f16class_g000"
        assert result["layout"] == "conventional"
        assert result["model_version"] == am.AERO_MODEL_VERSION
        assert isinstance(result["warnings"], list)
        _assert_json_clean(result)
    _assert_finite_tree(example_full["stability"])
    _assert_finite_tree(example_full["control"])

    ref = example_light["reference"]
    # Dikdörtgen fallback kanat (taper 1.0, NACA 0012): S=27.87, b=9.96
    assert ref["area_m2"] == pytest.approx(27.87)
    assert ref["span_m"] == pytest.approx(9.96)
    assert ref["mac_m"] == pytest.approx(27.87 / 9.96, rel=1e-6)
    assert ref["root_chord_m"] == pytest.approx(ref["mac_m"], rel=1e-6)
    assert ref["tip_chord_m"] == pytest.approx(ref["mac_m"], rel=1e-6)
    assert ref["aspect_ratio"] == pytest.approx(9.96**2 / 27.87, rel=1e-6)
    # CG: MAC %31 (geometry.cg_fraction); x_le@MAC = tan(40°)·y_MAC
    y_mac = 9.96 / 6.0 * 1.5
    x_le_mac = math.tan(math.radians(40.0)) * y_mac
    assert ref["mac_y_m"] == pytest.approx(y_mac, rel=1e-4)
    assert ref["aero_origin_x_m"] == 0.0
    assert ref["cg_x_m"] == pytest.approx(x_le_mac + 0.31 * ref["mac_m"], rel=1e-4)
    assert ref["axes"].startswith("AeroSandbox")

    summary = example_light["geometry_summary"]
    wing = summary["wing"]
    assert wing["source"] == "fallback"  # planform.stations yok → geometry + morph_genes
    assert wing["n_xsecs"] == 3  # 2–5 istasyon
    assert wing["airfoils"][0]["kind"] == "naca4"
    assert wing["airfoils"][0]["name"] == "NACA 0012"  # MorphGenes varsayılanı
    assert summary["fuselage"]["source"] == "derived" and summary["fuselage"]["included"] is True
    assert summary["fuselage"]["length_m"] == pytest.approx(15.03, rel=0.02)
    roles = {s["name"] for s in summary["surfaces"]}
    assert {"htail", "vfin"} <= roles
    assert summary["cg"]["source"] == "geometry"
    assert summary["cg"]["cg_fraction"] == pytest.approx(0.31)
    conv = summary["coordinate_transform"]
    assert conv["le_x_sign_convention"] == "body_x_forward"
    assert "asb_x = -x_body" in conv["asb"]
    # 3 ASB efektörü: kanat aileron (antisimetrik), kuyruk elevator, fin rudder
    cs_names = {cs["asb_cs"] for cs in summary["control_surfaces"]}
    assert cs_names == {"aero_wing_anti", "aero_htail_elev", "aero_fin_rudder"}

    timing = example_light["timing_s"]
    for key in ("geometry", "buildup", "grid", "total"):
        assert key in timing and timing[key] >= 0.0
    assert timing["grid"] == 0.0  # with_grid=False
    assert timing["buildup"] > 0.0
    assert timing["total"] >= timing["buildup"]
    assert example_light["grid"] == {}
    assert example_full["timing_s"]["grid"] > 0.0


def test_example_stability_derivatives_plausible(example_light: dict[str, Any]) -> None:
    """F-16 sınıfı fallback: türev işaretleri, statik marj, birim tutarlılığı."""
    stab = example_light["stability"]
    for key in STAB_KEYS:
        assert key in stab, f"stability anahtarı eksik: {key}"
    # Temel türevler (1/rad) — gerçek AeroBuildup değerleri (ölçüm: CLa≈4.04, Cma≈−1.08)
    assert 3.0 < stab["CLa"] < 5.5
    assert -2.5 < stab["Cma"] < -0.3
    assert stab["CLa_per_deg"] == pytest.approx(stab["CLa"] * math.pi / 180.0)
    assert stab["Cma_per_deg"] == pytest.approx(stab["Cma"] * math.pi / 180.0)
    assert abs(stab["CL0"]) < 0.02  # simetrik NACA 0012 → CL0 ≈ 0
    assert 0.005 < stab["CD0"] < 0.03
    assert abs(stab["Cm0"]) < 0.03
    # Kararlılık işaretleri (plan §5): Cma<0, Clp<0, Cnb>0, Cnr<0, Clb<0
    assert stab["Clb"] < 0.0
    assert stab["Cnb"] > 0.0
    assert stab["Clp"] < 0.0
    assert stab["Cmq"] < 0.0
    assert stab["Cnr"] < 0.0
    for key in ("CYb", "Cyp", "Cnp", "Cyr"):
        assert isinstance(stab[key], float) and math.isfinite(stab[key])
    assert stab["CYb"] < 0.0  # β>0 → yana kuvvet negatif yönde
    # AeroSandbox adlarıyla takma adlar
    assert stab["CYp"] == stab["Cyp"] and stab["CYr"] == stab["Cyr"]
    # Statik marj: (x_np − x_cg)/MAC = −Cma/CLa; pozitif ve makul
    x_np, x_cg, mac = stab["x_np_m"], stab["x_cg_m"], example_light["reference"]["mac_m"]
    assert x_cg == pytest.approx(example_light["reference"]["cg_x_m"])
    assert x_np > x_cg
    assert stab["static_margin"] == pytest.approx((x_np - x_cg) / mac, abs=1e-9)
    assert stab["static_margin"] == pytest.approx(-stab["Cma"] / stab["CLa"], rel=1e-4)
    assert 0.15 < stab["static_margin"] < 0.40
    # CDa küçük pozitif, türev sözlüğü birim etiketli
    assert stab["CDa"] > 0.0
    assert "1/rad" in stab["units"]["CLa/CDa/Cma/CYb/Clb/Cnb/Clp/Cmq/Cnr/Cyp/Cnp/Cyr/Clr"]


def test_example_trim_and_lifting_line(example_light: dict[str, Any]) -> None:
    """Trim (Cm=0, CL=CL_trim hedefi) ve LiftingLine CLmax / yaklaşma hızı."""
    stab = example_light["stability"]
    assert stab["trim_target_CL"] == pytest.approx(am.CL_TRIM_TARGET)
    assert stab["trim_converged"] is True
    assert stab["trim_iterations"] >= 1
    assert abs(stab["trim_residual_cm"]) < 0.02
    assert 0.0 < stab["alpha_trim_deg"] < 14.0
    assert abs(stab["delta_e_trim_deg"]) <= example_light["control"]["elevator"]["delta_max_deg"]
    assert stab["CL_trim"] == pytest.approx(am.CL_TRIM_TARGET, abs=0.02)
    assert stab["LD_trim"] is not None and stab["LD_trim"] > 5.0
    assert stab["CD_trim"] > 0.0
    assert stab["CD_trim"] == pytest.approx(stab["CL_trim"] / stab["LD_trim"], rel=1e-9)
    # LiftingLine: gerçek stall taraması (izole kanat) — CLmax trim CL'sinden büyük
    assert stab["CL_max_ll"] is not None and stab["CL_max_ll"] > stab["CL_trim"]
    assert 10.0 <= stab["alpha_stall_ll_deg"] <= 22.0
    ll = stab["lifting_line"]
    assert "LiftingLine" in ll["method"]
    assert len(ll["alpha_samples_deg"]) == len(ll["CL_samples"])
    assert 3 <= len(ll["CL_samples"]) <= 4
    assert max(ll["CL_samples"]) <= stab["CL_max_ll"] + 1e-9
    # V_ref = 1.3 · V_s → CL_approach = CL_max / 1.3²; hızlar mtow=12000 kg ile tutarlı
    assert stab["CL_approach"] == pytest.approx(stab["CL_max_ll"] / 1.3**2, rel=1e-9)
    assert stab["V_ref_ms"] == pytest.approx(1.3 * stab["V_stall_ms"], rel=1e-9)
    rho = example_light["operating_point"]["density_kg_m3"]
    expected_vs = math.sqrt(2.0 * 12000.0 * 9.80665 / (rho * 27.87 * stab["CL_max_ll"]))
    assert stab["V_stall_ms"] == pytest.approx(expected_vs, rel=1e-6)
    assert stab["wing_loading_kg_m2"] == pytest.approx(12000.0 / 27.87)


def test_example_control_derivatives_signs(example_light: dict[str, Any]) -> None:
    """Sanal kanal türevleri: işaretler ``fcs_mixer`` sözleşmesiyle uyumlu, sonlu, ölçekli.

    İşaret varsayımı (testte açık): AeroSandbox kontrol yüzeyi sapması TE-down
    pozitiftir. ``fcs_mixer`` sanal kanalları: ``elevator +`` = burun-aşağı,
    ``aileron +`` = sağa yatış, ``rudder +`` = burnu sağa. Konvansiyonel
    düzende burun-aşağı komutu kuyruk elevatorunu TE-down kaldırır → kuyruk
    taşıması artar (dCL > 0) ve kuyruk arkada olduğundan burun-aşağı moment
    (dCm < 0) doğar. Aileron + sağ yüzeyi aşağı / sol yüzeyi yukarı kaldırır →
    sağa yatış (dCl > 0). Rudder + dümeni burnu sağa çevirecek yöne iter
    (dCn > 0, yana kuvvet dCY < 0).
    """
    ctrl = example_light["control"]
    for ch in CONTROL_CHANNELS:
        assert ch in ctrl
        assert ctrl[ch]["available"] is True
        assert ctrl[ch]["delta_max_deg"] == pytest.approx(20.0)
        assert ctrl[ch]["perturbation_deg"] == pytest.approx(1.0)
        for key in ("dCL_ddelta_deg", "dCm_ddelta_deg", "dCD_ddelta_deg", "dCl_ddelta_deg",
                    "dCn_ddelta_deg", "dCY_ddelta_deg"):
            assert isinstance(ctrl[ch][key], float) and math.isfinite(ctrl[ch][key])
    elev, ail, rud = ctrl["elevator"], ctrl["aileron"], ctrl["rudder"]
    assert elev["dCL_ddelta_deg"] > 0.0
    assert elev["dCm_ddelta_deg"] < 0.0
    assert abs(elev["dCm_ddelta_deg"]) * elev["delta_max_deg"] >= 0.05  # plan §2.5 otorite
    assert abs(elev["dCl_ddelta_deg"]) < 1e-6 and abs(elev["dCn_ddelta_deg"]) < 1e-6
    assert ail["dCl_ddelta_deg"] > 0.0
    assert abs(ail["dCm_ddelta_deg"]) < 1e-3  # simetrik kanatta yalnız antisimetrik yüzey
    assert abs(ail["dCn_ddelta_deg"]) < 2e-3
    assert rud["dCn_ddelta_deg"] > 0.0
    assert rud["dCY_ddelta_deg"] < 0.0
    assert abs(rud["dCn_ddelta_deg"]) * rud["delta_max_deg"] >= 0.015
    assert abs(rud["dCL_ddelta_deg"]) < 1e-6
    # Kontrol türevleri derece başına; stabilite türevleriyle büyüklük tutarlı
    stab = example_light["stability"]
    # elevator ±20° → ΔCm ≈ ±0.62; Cma·(10°) ≈ ∓0.19 (aynı mertebe)
    assert abs(elev["dCm_ddelta_deg"]) * 20.0 > 0.2
    assert abs(stab["Cma_per_deg"]) > 0.0
    # mixer özeti sözleşmeyi taşır
    mixer = example_light["mixer"]
    assert mixer["source"] == "fcs_mixer"
    assert mixer["mixer"] == "conventional"
    assert set(mixer["channels"]) == set(CONTROL_CHANNELS)


# =============================================================================
# 2) Izgara (with_grid=True) — şekil, trender, interpolasyon doğruluğu
# =============================================================================


def test_example_grid_shapes_and_trends(example_full: dict[str, Any]) -> None:
    """α/β/δ ızgarası: varsayılan eksenler, 2B elevator tablosu, yanal türev işaretleri."""
    grid = example_full["grid"]
    stab = example_full["stability"]
    alphas = grid["alpha_deg"]
    betas = grid["beta_deg"]
    deltas = grid["delta_deg"]
    assert alphas == [float(v) for v in am.DEFAULT_ALPHA_DEG]
    assert len(alphas) == 14 and alphas[0] == -8.0 and alphas[-1] == 18.0
    assert len(betas) == 7 and betas[0] == pytest.approx(-10.0) and betas[-1] == pytest.approx(10.0)
    assert len(deltas) == 9 and deltas[0] == -20.0 and deltas[-1] == 20.0
    na, nd = len(alphas), len(deltas)
    assert len(grid["CL_alpha"]) == na and len(grid["CD_alpha"]) == na
    assert len(grid["Cm_alpha"]) == na
    for key in ("CL", "Cm", "CD"):
        table = grid["elevator"][key]
        assert len(table) == na and all(len(row) == nd for row in table)
    elev = grid["elevator"]
    assert elev["anchor_delta_deg"] == [-20.0, -10.0, 0.0, 10.0, 20.0]
    assert "AeroBuildup" in elev["method"] and "Lagrange" in elev["method"]

    # CL(α) monoton artar (α ≤ 18° doğrusal bölge); Cm(α=0) ≈ Cm0
    assert all(b > a for a, b in itertools.pairwise(grid["CL_alpha"]))
    i0 = alphas.index(0.0)
    assert grid["CL_alpha"][i0] == pytest.approx(stab["CL0"], abs=1e-6)
    assert grid["Cm_alpha"][i0] == pytest.approx(stab["Cm0"], abs=1e-6)
    assert grid["CD_alpha"][i0] == pytest.approx(stab["CD0"], abs=1e-6)
    # Eğim, stabilite türevleriyle uyumlu (CL_alpha eğimi ≈ CLa; derece başına)
    slope_cl = (grid["CL_alpha"][-1] - grid["CL_alpha"][0]) / (alphas[-1] - alphas[0])
    assert slope_cl == pytest.approx(stab["CLa_per_deg"], rel=0.08)
    slope_cm = (grid["Cm_alpha"][-1] - grid["Cm_alpha"][0]) / (alphas[-1] - alphas[0])
    assert slope_cm == pytest.approx(stab["Cma_per_deg"], rel=0.10)

    # Elevator 2B: α=0 satırında δ ile CL artar (TE-down), Cm azalır; CD dışbükey
    j0 = deltas.index(0.0)
    cl_row = [elev["CL"][i0][j] for j in range(nd)]
    cm_row = [elev["Cm"][i0][j] for j in range(nd)]
    cd_row = [elev["CD"][i0][j] for j in range(nd)]
    assert all(b > a for a, b in itertools.pairwise(cl_row))
    assert all(b < a for a, b in itertools.pairwise(cm_row))
    assert cl_row[j0] == pytest.approx(stab["CL0"], abs=1e-6)
    assert cm_row[j0] == pytest.approx(stab["Cm0"], abs=1e-6)
    assert cd_row[j0] == min(cd_row)  # en az sürükleme δ=0 civarında
    # ΔCL/Δδ (α=0, küçük δ adımı) kontrol türeviyle tutarlı
    d_cl = (cl_row[j0 + 1] - cl_row[j0]) / (deltas[j0 + 1] - deltas[j0])
    d_cm = (cm_row[j0 + 1] - cm_row[j0]) / (deltas[j0 + 1] - deltas[j0])
    assert d_cl == pytest.approx(example_full["control"]["elevator"]["dCL_ddelta_deg"], rel=0.05)
    assert d_cm == pytest.approx(example_full["control"]["elevator"]["dCm_ddelta_deg"], rel=0.05)
    # Ankraj olmayan δ=+15° tablo değerleri, doğrudan AeroBuildup koşumuna (aşağıdaki
    # yardımcı testte) yakın olmalı — burada yalnız monotonluk ve simetri:
    j_last = nd - 1
    assert elev["CL"][i0][j_last] == pytest.approx(-elev["CL"][i0][0], abs=0.01)
    assert elev["Cm"][i0][j_last] == pytest.approx(-elev["Cm"][i0][0], abs=0.01)

    # Yanal tablolar (β eksenli 1B, α=0): işaretleri stabilite türevleriyle uyumlu
    lateral = grid["lateral"]
    assert lateral["alpha_deg_ref"] == 0.0 and lateral["beta_deg"] == betas
    for key in ("Cl_beta", "Cn_beta", "CY_beta"):
        assert len(lateral[key]) == len(betas)
    assert lateral["Cl_beta"][3] == pytest.approx(0.0, abs=1e-9)
    assert lateral["Cl_beta"][-1] < lateral["Cl_beta"][0]  # Clb < 0
    assert lateral["Cn_beta"][-1] > lateral["Cn_beta"][0]  # Cnb > 0
    assert lateral["CY_beta"][-1] < lateral["CY_beta"][0]  # CYb < 0
    slope_clb = (lateral["Cl_beta"][-1] - lateral["Cl_beta"][-3]) / (
        math.radians(betas[-1] - betas[-3])
    )
    assert slope_clb == pytest.approx(stab["Clb"], rel=0.15)
    lat2d = grid["lateral_2d"]
    assert lat2d["shape"] == "[n_alpha][n_beta]"
    assert len(lat2d["Cl"]) == na and all(len(row) == len(betas) for row in lat2d["Cl"])
    assert len(lat2d["Cn"]) == na and len(lat2d["CY"]) == na
    _assert_json_clean(grid)


def test_grid_elevator_interpolation_matches_direct_buildup(
    example_full: dict[str, Any],
) -> None:
    """Ara δ değerleri (ör. +15°) interpolasyonu gerçek AeroBuildup koşumuyla karşılaştırılır.

    Izgara δ eksenini 5 çapadan (−20, −10, 0, +10, +20) ikinci derece Lagrange
    ile kurar; burada +15° için doğrudan AeroBuildup koşumu yapılır ve farkın
    makul sınırda kaldığı (küçük δ'da çok küçük, büyük δ stall bölgesinde
    kontrollü) doğrulanır.
    """
    grid = example_full["grid"]
    alphas = grid["alpha_deg"]
    deltas = grid["delta_deg"]
    j = deltas.index(15.0)
    airplane = am.build_asb_airplane(AircraftDefinition.example())
    cs_names = [name for wing in airplane.wings for name in wing.get_control_surface_names()]
    assert "aero_htail_elev" in cs_names
    atm = asb.Atmosphere(altitude=3000.0)
    velocity = 0.30 * float(atm.speed_of_sound())
    op = asb.OperatingPoint(atmosphere=atm, velocity=velocity, alpha=np.asarray(alphas), beta=0.0)
    for wing in airplane.wings:
        wing.set_control_surface_deflections({"aero_htail_elev": 15.0})
    result = asb.AeroBuildup(airplane=airplane, op_point=op).run()
    for key in ("CL", "Cm", "CD"):
        direct = np.asarray(result[key], dtype=float).reshape(-1)
        table = np.array([grid["elevator"][key][i][j] for i in range(len(alphas))])
        diff = np.abs(table - direct)
        alpha_arr = np.asarray(alphas)
        low_alpha = alpha_arr <= 8.0  # stall öncesi doğrusal bölge
        mid_alpha = alpha_arr <= 14.0
        if key == "CL":
            assert diff[low_alpha].max() < 0.02
            assert diff[mid_alpha].max() < 0.05
            assert diff.max() < 0.08
        elif key == "Cm":
            assert diff[low_alpha].max() < 0.03
            assert diff[mid_alpha].max() < 0.06
            assert diff.max() < 0.15
        else:
            assert diff[low_alpha].max() < 0.005
            assert diff[mid_alpha].max() < 0.04
            assert diff.max() < 0.06


def test_custom_grid_axes_and_cache_key(example_full: dict[str, Any]) -> None:
    """Özel eksenler onurlandırılır; farklı parametreler farklı önbellek anahtarıdır."""
    result = am.estimate_aircraft_aero(
        AircraftDefinition.example(), alpha_deg=[0.0, 4.0, 8.0], beta_deg=[-5.0, 0.0, 5.0],
        delta_deg=[-10.0, 0.0, 10.0], with_grid=True,
    )
    grid = result["grid"]
    assert grid["alpha_deg"] == [0.0, 4.0, 8.0]
    assert grid["beta_deg"] == [-5.0, 0.0, 5.0]
    assert grid["delta_deg"] == [-10.0, 0.0, 10.0]
    assert grid["elevator"]["anchor_delta_deg"] == [-10.0, -5.0, 0.0, 5.0, 10.0]
    assert len(grid["elevator"]["CL"]) == 3 and len(grid["elevator"]["CL"][0]) == 3
    # Ankraj olan δ=±10 değerleri tam doğrudan koşumdur (interpolasyon yok)
    assert grid["CL_alpha"][0] == pytest.approx(result["stability"]["CL0"], abs=1e-6)
    assert result["stability"]["alpha_trim_deg"] == pytest.approx(
        example_full["stability"]["alpha_trim_deg"], rel=1e-9
    )


def test_build_asb_airplane_structure() -> None:
    """``build_asb_airplane``: kanat/kuyruk/fin/CS/gövde yapısı ve ``include_fuselage``."""
    definition = AircraftDefinition.example()
    airplane = am.build_asb_airplane(definition)
    assert isinstance(airplane, asb.Airplane)
    assert [w.name for w in airplane.wings] == ["main_wing", "htail", "vfin"]
    assert len(airplane.fuselages) == 1 and airplane.fuselages[0].name == "fuselage"
    assert len(airplane.fuselages[0].xsecs) == 9  # türetilmiş 9 kesitli zarf
    main, htail, vfin = airplane.wings
    assert main.symmetric and htail.symmetric and not vfin.symmetric
    assert len(main.xsecs) == 3 and len(htail.xsecs) == 2 and len(vfin.xsecs) == 2
    assert main.get_control_surface_names() == ["aero_wing_anti"]
    assert htail.get_control_surface_names() == ["aero_htail_elev"]
    assert vfin.get_control_surface_names() == ["aero_fin_rudder"]
    cs = [c for x in main.xsecs for c in (x.control_surfaces or [])]
    assert len(cs) == 1 and cs[0].symmetric is False and cs[0].name == "aero_wing_anti"
    hcs = [c for x in htail.xsecs for c in (x.control_surfaces or [])]
    assert len(hcs) == 1 and hcs[0].symmetric is True and hcs[0].hinge_point == pytest.approx(0.68)
    # xyz_ref = CG (AeroSandbox x); referanslar tanımdan
    ref = am.estimate_aircraft_aero(definition, with_grid=False, with_stability=False)["reference"]
    assert float(airplane.xyz_ref[0]) == pytest.approx(ref["cg_x_m"])
    assert float(airplane.s_ref) == pytest.approx(27.87)
    assert float(airplane.b_ref) == pytest.approx(9.96)
    assert float(airplane.c_ref) == pytest.approx(ref["mac_m"])
    # Gövdesiz varyant
    no_fuse = am.build_asb_airplane(definition, include_fuselage=False)
    assert len(no_fuse.fuselages) == 0 and len(no_fuse.wings) == 3
    # Tanım nesnesi ve sözlük aynı uçağı verir
    from_dict = am.build_asb_airplane(definition.to_dict())
    assert [w.name for w in from_dict.wings] == ["main_wing", "htail", "vfin"]


# =============================================================================
# 3) v2 uçan kanat (plan §5 tarifi) — statik marj, Kulfan, ızgara
# =============================================================================


def test_flying_wing_static_margin_and_derivatives(fw_light: dict[str, Any]) -> None:
    """v2 flying_wing: statik marj > 0 (plan §5), türev işaretleri, trim, LiftingLine, VLM."""
    assert fw_light["ok"] is True
    assert fw_light["layout"] == "flying_wing"
    assert fw_light["aircraft_id"] == "fw_w11_test"
    ref = fw_light["reference"]
    assert ref["area_m2"] == pytest.approx(21.0)
    assert ref["span_m"] == pytest.approx(13.0)
    assert ref["aspect_ratio"] == pytest.approx(13.0**2 / 21.0)
    summary = fw_light["geometry_summary"]
    wing = summary["wing"]
    assert wing["source"] == "stations"
    assert [s["y_frac"] for s in wing["stations"]] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert wing["le_x_sign_convention"] == "body_x_forward"  # le_x_m uçta negatif (plan kuralı)
    assert all(s["x_le_asb_m"] >= 0.0 for s in wing["stations"])  # geriye süpürme → ASB x +
    assert wing["sweep_effective_deg"] == pytest.approx(40.0, abs=0.5)
    assert wing["taper"] == pytest.approx(0.6, abs=0.01)
    assert summary["surfaces"] == []  # tailless: kuyruk yok
    assert summary["fuselage"]["included"] is False and summary["fuselage"]["source"] == "none"
    assert summary["cg"]["source"] == "geometry"
    assert summary["cg"]["cg_fraction"] == pytest.approx(0.25)

    stab = fw_light["stability"]
    assert 3.0 < stab["CLa"] < 5.5
    assert stab["Cma"] < 0.0
    assert stab["Clp"] < 0.0
    assert stab["Cnb"] > 0.0
    assert stab["Cnr"] < 0.0
    assert stab["Cmq"] < 0.0
    assert stab["Clb"] > 0.0  # dihedralsiz süpürülmüş kanat: küçük pozitif Clb (ölçüldü)
    assert stab["static_margin"] == pytest.approx(-stab["Cma"] / stab["CLa"], rel=1e-4)
    # Plan §5: analizde VLM +0.029 MAC; bu tanımda AeroBuildup ≈ +0.018 MAC (> 0)
    assert 0.0 < stab["static_margin"] < 0.08
    assert stab["CL_max_ll"] is not None and stab["CL_max_ll"] > stab["CL_trim"]
    assert stab["CL_max_ll"] > 0.7
    assert 12.0 <= stab["alpha_stall_ll_deg"] <= 22.0
    assert stab["trim_converged"] is True
    assert stab["CL_trim"] == pytest.approx(am.CL_TRIM_TARGET, abs=0.02)
    assert abs(stab["trim_residual_cm"]) < 0.02
    assert stab["LD_trim"] is not None and stab["LD_trim"] > 8.0
    assert 0.0 < stab["alpha_trim_deg"] < 12.0
    assert abs(stab["delta_e_trim_deg"]) <= 20.0
    assert stab["CL_approach"] == pytest.approx(stab["CL_max_ll"] / 1.69, rel=1e-9)

    # Uçan kanat kontrol: elevonlar elevator (ortak) + aileron (diferansiyel); rudder yok
    ctrl = fw_light["control"]
    assert ctrl["elevator"]["available"] is True
    assert ctrl["aileron"]["available"] is True
    assert ctrl["elevator"]["delta_max_deg"] == pytest.approx(20.0)
    assert ctrl["elevator"]["dCL_ddelta_deg"] > 0.005
    assert ctrl["elevator"]["dCm_ddelta_deg"] < -0.005  # TE-down → burun-aşağı
    assert ctrl["aileron"]["dCl_ddelta_deg"] > 0.003  # sağa yatış
    assert abs(ctrl["elevator"]["dCl_ddelta_deg"]) < 1e-6  # ortak elevon: yalnız yunuslama
    assert ctrl["rudder"]["available"] is False
    assert ctrl["rudder"]["delta_max_deg"] == 0.0
    assert ctrl["rudder"]["dCn_ddelta_deg"] == 0.0
    assert any("rudder" in w for w in fw_light["warnings"])
    _assert_json_clean(fw_light)
    _assert_finite_tree(fw_light["control"])


def test_flying_wing_kulfan_airfoil_used(
    fw_light: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kulfan CST profili gerçekten ``asb.KulfanAirfoil`` olarak kurulur (spy + tip)."""
    wing = fw_light["geometry_summary"]["wing"]
    kinds = [a["kind"] for a in wing["airfoils"]]
    assert "kulfan" in kinds and "naca4" in kinds
    kulfan_info = next(a for a in wing["airfoils"] if a["kind"] == "kulfan")
    assert kulfan_info["name"] == "kulfan_cambered_2"
    assert kulfan_info["max_camber"] == pytest.approx(0.019, abs=0.003)
    assert kulfan_info["max_thickness"] == pytest.approx(0.10, abs=0.005)
    assert wing["stations"][-1]["airfoil"]["kind"] == "kulfan"
    assert all(s["airfoil"]["kind"] == "naca4" for s in wing["stations"][:-1])

    # Gerçek uçak nesnesinde uç kesit KulfanAirfoil, diğerleri Airfoil
    airplane = am.build_asb_airplane(_flying_wing_definition())
    main_wing = airplane.wings[0]
    assert isinstance(main_wing.xsecs[-1].airfoil, asb.KulfanAirfoil)
    assert all(isinstance(x.airfoil, asb.Airfoil) for x in main_wing.xsecs[:-1])
    assert len(main_wing.xsecs[-1].airfoil.upper_weights) == 8
    assert len(main_wing.xsecs[-1].airfoil.lower_weights) == 8

    # Spy: KulfanAirfoil kurucusu çağrı sayısı (önbellek temizlenmiş taze çağrı)
    calls: list[dict[str, Any]] = []
    original = asb.KulfanAirfoil

    class _SpyKulfanAirfoil(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append({"args": len(args), "kwargs": sorted(kwargs)})
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(asb, "KulfanAirfoil", _SpyKulfanAirfoil)
    am.clear_aero_cache()
    fresh = am.estimate_aircraft_aero(_flying_wing_definition(), with_grid=False)
    assert len(calls) >= 1, "KulfanAirfoil hiç çağrılmadı"
    assert fresh["ok"] is True
    assert fresh["stability"]["static_margin"] == pytest.approx(
        fw_light["stability"]["static_margin"], rel=1e-9
    )
    monkeypatch.undo()
    # Önbellek temizliği sonrası diğer testler için sonucu yeniden doldur (spy'sız)
    am.estimate_aircraft_aero(_flying_wing_definition(), with_grid=False)


def test_flying_wing_grid_shapes_and_trends(fw_full: dict[str, Any]) -> None:
    """Uçan kanat ızgarası: boyutlar, CL/Cm trenderi, elevon 2B tablosu, yanal tablo."""
    grid = fw_full["grid"]
    stab = fw_full["stability"]
    alphas, betas, deltas = grid["alpha_deg"], grid["beta_deg"], grid["delta_deg"]
    na, nd = len(alphas), len(deltas)
    assert na == 14 and len(betas) == 7 and nd == 9
    assert len(grid["CL_alpha"]) == na and len(grid["CD_alpha"]) == na
    assert len(grid["Cm_alpha"]) == na
    for key in ("CL", "Cm", "CD"):
        assert len(grid["elevator"][key]) == na
        assert all(len(row) == nd for row in grid["elevator"][key])
    # CL(α) artar (doğrusal bölge), eğim CLa_per_deg civarında
    assert all(b > a for a, b in itertools.pairwise(grid["CL_alpha"]))
    assert grid["CL_alpha"][4] == pytest.approx(stab["CL0"], abs=1e-6)
    slope = (grid["CL_alpha"][-1] - grid["CL_alpha"][0]) / (alphas[-1] - alphas[0])
    assert slope == pytest.approx(stab["CLa_per_deg"], rel=0.10)
    # α=4° satırı: elevon TE-down (δ>0) → CL artar, Cm azalır (burun-aşağı); CD dışbükey
    i4 = alphas.index(4.0)
    cl_row = [grid["elevator"]["CL"][i4][j] for j in range(nd)]
    cm_row = [grid["elevator"]["Cm"][i4][j] for j in range(nd)]
    cd_row = [grid["elevator"]["CD"][i4][j] for j in range(nd)]
    assert all(b > a for a, b in itertools.pairwise(cl_row))
    assert cm_row[-1] < cm_row[0] - 0.3
    assert cd_row[0] > min(cd_row) and cd_row[-1] > min(cd_row)
    # Yanal tablo (ruddervator/kanat dihedrali yok): β=0'da sıfır civarı, sonlu
    lateral = grid["lateral"]
    assert len(lateral["Cl_beta"]) == 7 and len(lateral["Cn_beta"]) == 7
    assert abs(lateral["Cl_beta"][3]) < 1e-9
    assert all(isinstance(v, float) and math.isfinite(v) for v in lateral["Cl_beta"])
    assert "lateral_2d" in grid and len(grid["lateral_2d"]["Cl"]) == na
    vlm = fw_full["vlm_crosscheck"]
    assert vlm["CL_buildup"] is not None and vlm["CL_vlm"] is not None
    assert vlm["rel_diff"] is not None and -0.45 < vlm["rel_diff"] < 0.0
    _assert_json_clean(grid)
    _assert_json_clean(fw_full)


# =============================================================================
# 4) V-kuyruk ve canard düzenleri — kanal efektörleri, işaretler, trim
# =============================================================================


def test_vtail_effectors_and_trim(vtail_light: dict[str, Any]) -> None:
    """V-kuyruk: 2 eğik fin, ruddervator (elevator = ortak, rudder = diferansiyel)."""
    r = vtail_light
    assert r["ok"] is True and r["layout"] == "v_tail"
    names = [w.name for w in am.build_asb_airplane(_vtail_definition()).wings]
    assert names == ["main_wing", "vtail_left", "vtail_right"]
    surfaces = {s["name"]: s for s in r["geometry_summary"]["surfaces"]}
    assert surfaces["vtail_left"]["cant_deg"] == pytest.approx(45.0)
    assert surfaces["vtail_left"]["side"] == "left"
    assert surfaces["vtail_left"]["arm_m"] == pytest.approx(4.8, abs=0.05)
    assert surfaces["vtail_right"]["arm_m"] == pytest.approx(4.8, abs=0.05)
    # Efektörler: elevator → sol −1 / sağ +1 (sol fin aynalı çerçeve); rudder → ikisi +1
    cs = {c["asb_cs"]: c for c in r["geometry_summary"]["control_surfaces"]}
    assert cs["aero_vtail_left"]["group"] == "vtail_left"
    assert cs["aero_vtail_right"]["group"] == "vtail_right"
    assert cs["aero_vtail_left"]["channel_weights"]["elevator"] == pytest.approx(-1.0)
    assert cs["aero_vtail_right"]["channel_weights"]["elevator"] == pytest.approx(1.0)
    assert cs["aero_vtail_left"]["channel_weights"]["rudder"] == pytest.approx(1.0)
    assert cs["aero_vtail_right"]["channel_weights"]["rudder"] == pytest.approx(1.0)
    ctrl = r["control"]
    # Elevator (burun-aşağı): her iki panel TE-down → CL artar, Cm azalır, yaw ≈ 0
    assert ctrl["elevator"]["dCL_ddelta_deg"] > 0.003
    assert ctrl["elevator"]["dCm_ddelta_deg"] < -0.005
    assert abs(ctrl["elevator"]["dCn_ddelta_deg"]) < 1e-3
    # Rudder (burun sağa): diferansiyel → Cn > 0, CY < 0, pitch ≈ 0
    assert ctrl["rudder"]["dCn_ddelta_deg"] > 0.003
    assert ctrl["rudder"]["dCY_ddelta_deg"] < 0.0
    assert abs(ctrl["rudder"]["dCm_ddelta_deg"]) < 1e-3
    # Aileron: fcs_mixer v_tail varsayılanı boş bırakır → aero modeli kanat aileronu ekler
    assert ctrl["aileron"]["available"] is True
    assert ctrl["aileron"]["dCl_ddelta_deg"] > 0.003
    assert any("aileron" in w for w in r["warnings"])
    # Statik marj pozitif (span 7 m, cant 45°, alan 12 m², kol 4.8 m)
    stab = r["stability"]
    assert stab["static_margin"] > 0.02
    assert stab["Cma"] < 0.0
    assert stab["trim_converged"] is True
    assert stab["CL_trim"] == pytest.approx(am.CL_TRIM_TARGET, abs=0.02)
    assert abs(stab["trim_residual_cm"]) < 0.02
    _assert_json_clean(r)


def test_canard_effectors_and_trim(canard_light: dict[str, Any]) -> None:
    """Canard: burun-aşağı komutu canard'ı TE-yukarı kaldırır → dCL < 0, dCm < 0."""
    r = canard_light
    assert r["ok"] is True and r["layout"] == "canard"
    names = [w.name for w in am.build_asb_airplane(_canard_definition()).wings]
    assert names == ["main_wing", "vfin", "canard"]
    ctrl = r["control"]
    # Canard varsayılan mix'i elevator = −1 (TE-up = burun-aşağı)
    cs = {c["asb_cs"]: c for c in r["geometry_summary"]["control_surfaces"]}
    assert cs["aero_canard_elev"]["channel_weights"]["elevator"] == pytest.approx(-1.0)
    assert ctrl["elevator"]["available"] is True
    assert ctrl["elevator"]["dCm_ddelta_deg"] < 0.0
    assert ctrl["elevator"]["dCL_ddelta_deg"] < 0.0  # canard TE-up → ön taşıma azalır
    assert ctrl["aileron"]["dCl_ddelta_deg"] > 0.003
    assert ctrl["rudder"]["dCn_ddelta_deg"] > 0.003
    assert ctrl["rudder"]["dCY_ddelta_deg"] < 0.0
    stab = r["stability"]
    assert stab["CLa"] > 0.0
    assert stab["trim_converged"] is True
    assert stab["CL_trim"] == pytest.approx(am.CL_TRIM_TARGET, abs=0.02)
    assert stab["LD_trim"] is not None and stab["LD_trim"] > 5.0
    assert stab["CLa"] == pytest.approx(stab["CLa_per_deg"] * 180.0 / math.pi, rel=1e-9)
    # Canard konumu: kanat kök LE'sinin önünde (ASB x < 0), fin kuyrukta (ASB x > wing)
    wing_summary = r["geometry_summary"]["wing"]
    canard = next(s for s in r["geometry_summary"]["surfaces"] if s["name"] == "canard")
    fin = next(s for s in r["geometry_summary"]["surfaces"] if s["name"] == "vfin")
    assert canard["x_ac_asb_m"] < 0.0
    assert fin["x_ac_asb_m"] > wing_summary["x_le_at_mac_asb_m"]
    _assert_json_clean(r)


# =============================================================================
# 5) v1.2 örnek tanımı (CONTRACTS) ve le_x_m işaret uyumluluğu
# =============================================================================


def test_v12_sample_definition_and_le_x_compat() -> None:
    """``tests/data/aircraft_def_v120_sample.json``: Kulfan + winglet + v2 bloklar çalışır.

    Örnek tanımın ``le_x_m`` işareti iki kuraldan biriyle yazılmış olabilir:
    plan kuralı (x ileri +; geriye süpürmede uçta NEGATİF ``le_x_m``) ya da
    x-geriye-pozitif (uçta pozitif). Modül ikincisini yalnız
    ``geometry.sweep_deg`` ile çeliştiğinde uyarıyla ``compat_aft_positive``
    olarak yorumlar. Test, işaretten bağımsız olarak: örneğin ve ``le_x_m``
    işareti ters çevrilmiş varyantın AYNI AeroSandbox geometrisini (uç
    konumları + statik marj) ürettiğini ve yalnız birinde uyarı çıktığını
    doğrular.
    """
    if not SAMPLE_V120.exists():  # pragma: no cover — CONTRACTS dosyası yoksa
        pytest.skip("tests/data/aircraft_def_v120_sample.json yok")
    sample = json.loads(SAMPLE_V120.read_text(encoding="utf-8"))
    am.clear_aero_cache()
    r = am.estimate_aircraft_aero(sample, with_grid=False)
    assert r["ok"] is True and r["layout"] == "flying_wing"
    _assert_json_clean(r)
    _assert_finite_tree(r["stability"])
    _assert_finite_tree(r["control"])
    wing = r["geometry_summary"]["wing"]
    assert wing["winglet"] is not None
    assert wing["winglet"]["height_m"] == pytest.approx(0.6)
    assert wing["winglet"]["cant_deg"] == pytest.approx(75.0)
    assert wing["winglet"]["area_m2"] > 0.0
    assert wing["n_xsecs"] == 5  # 3 istasyon + 2 winglet kesiti
    assert any(a["kind"] == "kulfan" for a in wing["airfoils"])
    raw_le = [float(s["le_x_m"]) for s in sample["planform"]["stations"]]
    # Uç kesitler kök LE'sinin ARKASINDA (süpürülmüş kanat): |le_x| = ASB x
    for station_summary, le_value in zip(wing["stations"], raw_le):
        assert station_summary["x_le_asb_m"] == pytest.approx(abs(le_value), abs=1e-6)
    assert wing["stations"][1]["x_le_asb_m"] == pytest.approx(1.35, abs=1e-6)
    assert wing["stations"][2]["x_le_asb_m"] == pytest.approx(2.70, abs=1e-6)
    # control_surfaces: elevon_left/right mix {elevator: 0.6, aileron: ±0.6}
    cs = {c["asb_cs"]: c for c in r["geometry_summary"]["control_surfaces"]}
    assert cs["aero_wing_sym"]["channel_weights"]["elevator"] == pytest.approx(0.6)
    assert abs(cs["aero_wing_anti"]["channel_weights"]["aileron"]) == pytest.approx(0.6)
    assert r["control"]["elevator"]["dCL_ddelta_deg"] > 0.0
    assert r["control"]["elevator"]["dCm_ddelta_deg"] < 0.0
    # Koordinatör düzeltmesi (v1.2 örnek): le_x_m uçta negatif (x ileri + kuralı) ve
    # elevon mix'i fcs_mixer varsayılanıyla aynı yönde (sol aileron +0.6, sağ −0.6)
    # → pozitif aileron komutu pozitif yatış momenti üretir.
    assert r["control"]["aileron"]["dCl_ddelta_deg"] > 0.002
    # Mix artık varsayılan yönle uyumlu → aileron işaret uyarısı yok.
    assert not any("control.aileron" in w and "işaret" in w for w in r["warnings"])
    assert r["stability"]["trim_converged"] is True
    assert r["stability"]["CL_max_ll"] is not None and r["stability"]["CL_max_ll"] > 0.5
    assert r["vlm_crosscheck"]["rel_diff"] is not None
    # winglet'li uçakta LiftingLine/VLM (Kulfan blend yolu) hatasız çalıştı
    assert not any("LiftingLine" in w or "VLM" in w for w in r["warnings"])

    # İşareti ters çevrilmiş varyant (diğer kural) → aynı ASB geometrisi
    flipped = copy.deepcopy(sample)
    flipped["aircraft_id"] = str(sample.get("aircraft_id", "sample")) + "_le_flipped"
    for station in flipped["planform"]["stations"]:
        station["le_x_m"] = -float(station["le_x_m"])
    r_flip = am.estimate_aircraft_aero(flipped, with_grid=False)
    conv_a = r["geometry_summary"]["coordinate_transform"]["le_x_sign_convention"]
    conv_b = r_flip["geometry_summary"]["coordinate_transform"]["le_x_sign_convention"]
    assert {conv_a, conv_b} == {"body_x_forward", "compat_aft_positive"}
    warn_a = any("le_x_m" in w for w in r["warnings"])
    warn_b = any("le_x_m" in w for w in r_flip["warnings"])
    assert (conv_a == "compat_aft_positive") == warn_a
    assert (conv_b == "compat_aft_positive") == warn_b
    assert warn_a != warn_b
    for a, b in zip(wing["stations"], r_flip["geometry_summary"]["wing"]["stations"]):
        assert a["x_le_asb_m"] == pytest.approx(b["x_le_asb_m"], abs=1e-9)
        assert a["z_m"] == pytest.approx(b["z_m"], abs=1e-9)
    assert r_flip["stability"]["static_margin"] == pytest.approx(
        r["stability"]["static_margin"], rel=1e-6
    )
    assert r_flip["stability"]["CLa"] == pytest.approx(r["stability"]["CLa"], rel=1e-6)

    # AircraftDefinition.from_dict (v1.2 blokları tipli alanlarda) → aynı sonuç
    definition = AircraftDefinition.from_dict(sample)
    assert definition.topology == sample["topology"]
    assert definition.control_surfaces == sample["control_surfaces"]
    assert definition.mass_balance == sample["mass_balance"]
    r_obj = am.estimate_aircraft_aero(definition, with_grid=False)
    assert r_obj["stability"]["static_margin"] == pytest.approx(
        r["stability"]["static_margin"], rel=1e-6
    )


# =============================================================================
# 6) Kulfan CST modülü (airframe/kulfan.py)
# =============================================================================


def test_kulfan_presets_and_airfoil() -> None:
    """Hazır CST setleri: gerçek ``KulfanAirfoil``, 8+8 ağırlık, kamber/kalınlık, önbellek."""
    cam, sym = kf.KULFAN_CAMBERED_2, kf.KULFAN_SYMMETRIC_12
    for preset in (cam, sym):
        assert preset["kind"] == "kulfan"
        assert len(preset["upper"]) == 8 and len(preset["lower"]) == 8
        assert 0.0 <= preset["trailing_edge_thickness"] <= 0.03
    af = kf.kulfan_airfoil(
        cam["upper"], cam["lower"], cam["trailing_edge_thickness"], "kulfan_cambered_2"
    )
    assert isinstance(af, asb.KulfanAirfoil)
    assert len(np.asarray(af.upper_weights).reshape(-1)) == 8
    assert len(np.asarray(af.lower_weights).reshape(-1)) == 8
    assert af.max_camber() == pytest.approx(0.019, abs=0.004)
    assert af.max_thickness() == pytest.approx(0.10, abs=0.006)
    # Önbellek: aynı katsayı seti → aynı örnek (KulfanAirfoil kurulumu ~50 ms)
    af_again = kf.kulfan_airfoil(
        cam["upper"], cam["lower"], cam["trailing_edge_thickness"], "kulfan_cambered_2"
    )
    assert af_again is af
    sym_af = kf.kulfan_airfoil(
        sym["upper"], sym["lower"], sym["trailing_edge_thickness"], "kulfan_symmetric_12"
    )
    assert isinstance(sym_af, asb.KulfanAirfoil)
    assert sym_af.max_camber() < 1e-4
    assert sym_af.max_thickness() == pytest.approx(0.12, abs=0.006)
    # Blending yolu (VLM/LiftingLine) numpy ağırlıklarla çalışır
    blended = af.blend_with_another_airfoil(sym_af, blend_fraction=0.5)
    assert len(np.asarray(blended.upper_weights).reshape(-1)) == 8

    coords = kf.kulfan_coordinates(cam["upper"], cam["lower"], cam["trailing_edge_thickness"])
    assert coords.shape == (399, 2)
    assert coords[:, 0].min() == pytest.approx(0.0, abs=1e-9)
    assert coords[:, 0].max() == pytest.approx(1.0, abs=1e-9)
    le = coords[int(np.argmin(coords[:, 0]))]
    assert abs(float(le[1])) < 1e-6
    coords40 = kf.kulfan_coordinates(
        cam["upper"], cam["lower"], cam["trailing_edge_thickness"], n_side=40
    )
    assert coords40.shape == (79, 2)

    spec = kf.kulfan_spec(cam["upper"], cam["lower"], cam["trailing_edge_thickness"], "kulfan_cambered_2")
    assert spec["kind"] == "kulfan" and spec["name"] == "kulfan_cambered_2"
    assert len(spec["upper"]) == 8 and len(spec["lower"]) == 8
    preset_spec = kf.kulfan_preset_spec("kulfan_cambered_2")
    assert preset_spec["kind"] == "kulfan" and "description" not in preset_spec
    assert kf.resolve_kulfan_preset("Kulfan Cambered 2")["name"] == "kulfan_cambered_2"
    assert kf.resolve_kulfan_preset("kulfan_symmetric_12")["name"] == "kulfan_symmetric_12"
    assert kf.resolve_kulfan_preset("olmayan_profil") is None
    with pytest.raises(KeyError):
        kf.kulfan_preset_spec("olmayan_profil")


def test_kulfan_polar_summary() -> None:
    """NeuralFoil polar özeti: kamberli profile CL0>0, simetrikte CL0≈0, hedef L/D, önbellek."""
    cam = kf.KULFAN_CAMBERED_2
    args = (cam["upper"], cam["lower"], cam["trailing_edge_thickness"])
    polar = kf.kulfan_polar_summary(*args, cl_target=0.45)
    assert polar["ok"] is True
    assert 0.15 < polar["cl0"] < 0.35
    assert 0.003 < polar["cd0"] < 0.009
    assert polar["cl_max"] > 1.2
    assert polar["cd_min"] > 0.0 and polar["cd_min"] <= polar["cd0"]
    assert polar["alpha_deg_at_cl_target"] is not None
    assert 0.0 < polar["alpha_deg_at_cl_target"] < 4.0
    assert polar["ld_at_cl_target"] is not None and polar["ld_at_cl_target"] > 40.0
    assert polar["max_thickness"] == pytest.approx(0.10, abs=0.006)
    assert polar["max_camber"] == pytest.approx(0.019, abs=0.004)
    assert len(polar["CL"]) == len(polar["CD"]) == len(polar["alpha_deg"]) == 10
    _assert_json_clean(polar)
    # Önbellekli ikinci çağrı anında döner
    t0 = time.perf_counter()
    polar2 = kf.kulfan_polar_summary(*args, cl_target=0.45)
    assert time.perf_counter() - t0 < 0.02
    assert polar2["ld_at_cl_target"] == polar["ld_at_cl_target"]
    # Simetrik set: CL0 ≈ 0
    sym = kf.KULFAN_SYMMETRIC_12
    polar_sym = kf.kulfan_polar_summary(
        sym["upper"], sym["lower"], sym["trailing_edge_thickness"], cl_target=0.3
    )
    assert abs(polar_sym["cl0"]) < 1e-3
    assert polar_sym["alpha_deg_at_cl_target"] is not None and polar_sym["alpha_deg_at_cl_target"] > 0.0
    # Hedef aralık dışı → None (NaN yok)
    polar_high = kf.kulfan_polar_summary(*args, cl_target=9.0)
    assert polar_high["cd_at_cl_target"] is None and polar_high["ld_at_cl_target"] is None
    assert polar_high["alpha_deg_at_cl_target"] is None
    _assert_json_clean(polar_high)


@pytest.mark.parametrize(
    ("label", "call"),
    [
        ("kisa_upper", lambda: kf.kulfan_airfoil([0.1, 0.2], [0.0] * 8, 0.0)),
        ("kisa_lower", lambda: kf.kulfan_airfoil([0.1] * 8, [-0.1] * 7, 0.0)),
        ("metin_agirlik", lambda: kf.kulfan_airfoil("abcdefgh", [-0.1] * 8, 0.0)),
        ("nan_agirlik", lambda: kf.kulfan_airfoil([float("nan")] + [0.1] * 7, [-0.1] * 8, 0.0)),
        ("te_negatif", lambda: kf.kulfan_airfoil([0.1] * 8, [-0.1] * 8, -0.001)),
        ("te_cok_kalin", lambda: kf.kulfan_airfoil([0.1] * 8, [-0.1] * 8, 0.09)),
        ("polar_negatif_re", lambda: kf.kulfan_polar_summary([0.1] * 8, [-0.1] * 8, 0.0, re=-1.0)),
        ("polar_mach", lambda: kf.kulfan_polar_summary([0.1] * 8, [-0.1] * 8, 0.0, mach=1.2)),
        ("koordinat_n_side", lambda: kf.kulfan_coordinates([0.1] * 8, [-0.1] * 8, 0.0, n_side=2)),
        ("bos_ad", lambda: kf.kulfan_airfoil([0.1] * 8, [-0.1] * 8, 0.0, "")),
    ],
)
def test_kulfan_validation_errors(label: str, call: Any) -> None:
    """Geçersiz CST girdileri açık Türkçe ``ValueError`` verir (NaN üretilmez)."""
    with pytest.raises(ValueError):
        call()


# =============================================================================
# 7) Dayanıklılık: bozuk/eksik geometri → açık ValueError
# =============================================================================


def _base_dict() -> dict[str, Any]:
    return AircraftDefinition.example().to_dict()


@pytest.mark.parametrize(
    ("label", "mutate", "kwargs"),
    [
        ("wingspan_yok", lambda d: d["geometry"].pop("wingspan_m"), {}),
        ("alan_negatif", lambda d: d["geometry"].__setitem__("wing_area_m2", -5.0), {}),
        ("alan_sonsuz", lambda d: d["geometry"].__setitem__("wing_area_m2", float("inf")), {}),
        ("cg_2", lambda d: d["geometry"].__setitem__("cg_fraction", 2.0), {}),
        ("sweep_metin", lambda d: d["geometry"].__setitem__("sweep_deg", "kirk"), {}),
        ("layout_bilinmeyen", lambda d: d.__setitem__("topology", {"layout": "ufo"}), {}),
        (
            "stations_tek",
            lambda d: d.__setitem__("planform", {"stations": [{"y_frac": 0.0, "chord_m": 1.0}]}),
            {},
        ),
        (
            "stations_kord_negatif",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [{"y_frac": 0.0, "chord_m": 1.0}, {"y_frac": 1.0, "chord_m": -0.5}]},
            ),
            {},
        ),
        (
            "stations_kok_yok",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [{"y_frac": 0.2, "chord_m": 1.0}, {"y_frac": 1.0, "chord_m": 0.5}]},
            ),
            {},
        ),
        (
            "stations_y_frac_tekrar",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [{"y_frac": 0.0, "chord_m": 1.0}, {"y_frac": 0.0, "chord_m": 0.5}]},
            ),
            {},
        ),
        (
            "sto_airfoil_naca4_t",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [
                    {"y_frac": 0.0, "chord_m": 1.0,
                     "airfoil": {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.5}},
                    {"y_frac": 1.0, "chord_m": 0.5},
                ]},
            ),
            {},
        ),
        (
            "sto_airfoil_kulfan_3",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [
                    {"y_frac": 0.0, "chord_m": 1.0,
                     "airfoil": {"kind": "kulfan", "upper": [0.1, 0.1, 0.1],
                                 "lower": [-0.1, -0.1, -0.1], "trailing_edge_thickness": 0.0}},
                    {"y_frac": 1.0, "chord_m": 0.5},
                ]},
            ),
            {},
        ),
        (
            "sto_airfoil_tur",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [
                    {"y_frac": 0.0, "chord_m": 1.0, "airfoil": {"kind": "supercritical"}},
                    {"y_frac": 1.0, "chord_m": 0.5},
                ]},
            ),
            {},
        ),
        (
            "sto_airfoil_metin_bos",
            lambda d: d.__setitem__(
                "planform",
                {"stations": [
                    {"y_frac": 0.0, "chord_m": 1.0, "airfoil": "   "},
                    {"y_frac": 1.0, "chord_m": 0.5},
                ]},
            ),
            {},
        ),
        ("morph_camber", lambda d: d.__setitem__("morph_genes", {"camber": 0.5}), {}),
        (
            "winglet_yukseklik",
            lambda d: d.__setitem__("planform", {"dihedral_deg": 0.0, "winglet": {"height_m": 9.0}}),
            {},
        ),
        (
            "tails_alan_negatif",
            lambda d: d.__setitem__("tails", {"kind": "conventional", "hstab_area_m2": -1.0}),
            {},
        ),
        (
            "control_surfaces_sozluk",
            lambda d: d.__setitem__("control_surfaces", {"name": "x"}),
            {},
        ),
        (
            "control_surfaces_kind",
            lambda d: d.__setitem__(
                "control_surfaces", [{"name": "x", "kind": "spoil", "surface": "wing"}]
            ),
            {},
        ),
        (
            "control_surfaces_span_aralik",
            lambda d: d.__setitem__(
                "control_surfaces",
                [{"name": "x", "kind": "elevator", "surface": "htail", "span_frac": [0.2, 1.5]}],
            ),
            {},
        ),
        (
            "control_surfaces_span_sifir",
            lambda d: d.__setitem__(
                "control_surfaces",
                [{"name": "x", "kind": "elevator", "surface": "htail", "span_frac": [0.5, 0.5]}],
            ),
            {},
        ),
        (
            "control_surfaces_chord_esit",
            lambda d: d.__setitem__(
                "control_surfaces",
                [{"name": "x", "kind": "elevator", "surface": "htail", "chord_frac": [0.5, 0.5]}],
            ),
            {},
        ),
        (
            "fuselage_tek_kesit",
            lambda d: d.__setitem__(
                "fuselage", {"sections": [{"x_frac": 0.0, "width_m": 1.0, "height_m": 1.0}]}
            ),
            {},
        ),
        (
            "fuselage_genislik",
            lambda d: d.__setitem__(
                "fuselage",
                {"sections": [
                    {"x_frac": 0.0, "width_m": 1.0, "height_m": 1.0},
                    {"x_frac": 1.0, "width_m": -2.0, "height_m": 1.0},
                ]},
            ),
            {},
        ),
        ("alpha_bos", lambda d: None, {"alpha_deg": []}),
        ("alpha_nan", lambda d: None, {"alpha_deg": [0.0, float("nan")]}),
        ("alpha_aralik", lambda d: None, {"alpha_deg": [0.0, 120.0]}),
        ("beta_metin", lambda d: None, {"beta_deg": ["a", "b"]}),
        ("delta_sonsuz", lambda d: None, {"delta_deg": [0.0, float("inf")]}),
        ("mach_sifir", lambda d: None, {"mach": 0.0}),
        ("mach_supersonik", lambda d: None, {"mach": 1.5}),
        ("irtifa_dusuk", lambda d: None, {"altitude_m": -1000.0}),
        ("irtifa_yuksek", lambda d: None, {"altitude_m": 50000.0}),
    ],
)
def test_invalid_inputs_raise_value_error(
    label: str, mutate: Any, kwargs: dict[str, Any]
) -> None:
    """Bozuk/eksik tanım ve parametreler sessiz NaN değil, açık Türkçe ``ValueError`` verir."""
    data = _base_dict()
    mutate(data)
    with pytest.raises(ValueError) as excinfo:
        am.estimate_aircraft_aero(data, with_grid=False, **kwargs)
    assert str(excinfo.value).strip(), label


@pytest.mark.parametrize("bad", ["metin", 42, ["liste"], None])
def test_invalid_definition_type_raises_value_error(bad: Any) -> None:
    """Tanım ne sözlük ne ``AircraftDefinition`` ise ``ValueError``."""
    with pytest.raises(ValueError):
        am.estimate_aircraft_aero(bad, with_grid=False)


# =============================================================================
# 8) Determinizm, önbellek, süre raporu, yedek mixer
# =============================================================================


def test_determinism_and_cache() -> None:
    """Aynı tanım → aynı sonuç (önbellekli ve önbellek temizliğinden sonra); önbellek hızlı."""
    definition = AircraftDefinition.example()
    am.clear_aero_cache()
    info_before = am.aero_cache_info()
    r1 = am.estimate_aircraft_aero(definition, with_grid=False)
    t0 = time.perf_counter()
    r2 = am.estimate_aircraft_aero(definition, with_grid=False)
    cached_wall = time.perf_counter() - t0
    assert r1 == r2
    assert r1 is not r2  # sonuç kopyası döner (çağıran mutasyonu önbelleği bozmaz)
    assert cached_wall < 0.05
    info_after = am.aero_cache_info()
    assert info_after.hits >= info_before.hits + 1
    r2["stability"]["CLa"] = -999.0
    r3 = am.estimate_aircraft_aero(definition, with_grid=False)
    assert r3["stability"]["CLa"] == r1["stability"]["CLa"]
    # Tanım nesnesi ile sözlük aynı anahtarı üretir (önbellek isabeti)
    r4 = am.estimate_aircraft_aero(definition.to_dict(), with_grid=False)
    assert r4 == r1
    # Önbellek temizliği → yeniden hesap; timing_s hariç birebir aynı sonuç
    am.clear_aero_cache()
    assert am.aero_cache_info().currsize == 0
    r5 = am.estimate_aircraft_aero(definition, with_grid=False)
    assert {k: v for k, v in r1.items() if k != "timing_s"} == {
        k: v for k, v in r5.items() if k != "timing_s"
    }
    # Girdi sözlüğü değiştirilmemeli
    payload = definition.to_dict()
    snapshot = copy.deepcopy(payload)
    am.estimate_aircraft_aero(payload, with_grid=False)
    assert payload == snapshot


def test_timing_report_and_warm_performance() -> None:
    """``timing_s`` alanları tutarlı; ısınmış çağrılar makul sürede, önbellekli tekrar ≤ 0.05 s."""
    definition = AircraftDefinition.example()
    # Isınma: ilk AeroSandbox/NeuralFoil çağrısı JIT/import ısınmasını içerir (ölçüme girmez)
    am.clear_aero_cache()
    am.estimate_aircraft_aero(
        definition, with_grid=False, with_stability=False,
        alpha_deg=[0.0], beta_deg=[0.0], delta_deg=[0.0],
    )
    am.clear_aero_cache()
    t0 = time.perf_counter()
    light = am.estimate_aircraft_aero(definition, with_grid=False)
    wall_light = time.perf_counter() - t0
    am.clear_aero_cache()
    t0 = time.perf_counter()
    full = am.estimate_aircraft_aero(definition)
    wall_full = time.perf_counter() - t0
    for result, wall in ((light, wall_light), (full, wall_full)):
        timing = result["timing_s"]
        for key in ("geometry", "buildup", "grid", "total"):
            assert timing[key] >= 0.0
        assert timing["total"] <= wall + 0.05
        assert timing["buildup"] > 0.0 and timing["geometry"] > 0.0
    assert light["timing_s"]["grid"] == 0.0
    assert full["timing_s"]["grid"] > 0.0
    assert light["timing_s"]["total"] < full["timing_s"]["total"]
    # Termal süre sınırı: makine yüküne (eşzamanlı ajanlar) göre geniş; plan hedefi ~0.5 s
    assert wall_light < 5.0, f"with_grid=False beklenenden yavaş: {wall_light:.2f} s"
    assert wall_full < 8.0, f"tam ızgara beklenenden yavaş: {wall_full:.2f} s"
    t0 = time.perf_counter()
    again = am.estimate_aircraft_aero(definition)
    cached_wall = time.perf_counter() - t0
    assert cached_wall < 0.05
    assert again["stability"]["static_margin"] == full["stability"]["static_margin"]
    print(
        f"\n[W11-AERO süre] with_grid=False: {wall_light:.3f} s | "
        f"with_grid=True: {wall_full:.3f} s | önbellekli: {cached_wall:.4f} s"
    )
    print("  timing_s(light) =", light["timing_s"])
    print("  timing_s(full)  =", full["timing_s"])


def test_internal_mixer_fallback_equivalent(monkeypatch: pytest.MonkeyPatch) -> None:
    """``fcs_mixer`` yok/bozukken yerel yedek mixer aynı kanal türevlerini üretir."""
    from airframe import fcs_mixer

    definition = AircraftDefinition.example()
    am.clear_aero_cache()
    reference = am.estimate_aircraft_aero(definition, with_grid=False)
    assert reference["mixer"]["source"] == "fcs_mixer"

    def _boom(_definition: Any) -> dict[str, Any]:
        raise AttributeError("fcs_mixer yok simülasyonu")

    monkeypatch.setattr(fcs_mixer, "layout_mixer", _boom)
    am.clear_aero_cache()
    fallback = am.estimate_aircraft_aero(definition, with_grid=False)
    assert fallback["mixer"]["source"] == "internal"
    assert fallback["mixer"]["mixer"] == "conventional"
    assert any("fcs_mixer" in w for w in fallback["warnings"])
    assert fallback["control"] == reference["control"]
    assert fallback["stability"]["CLa"] == pytest.approx(reference["stability"]["CLa"], rel=1e-9)
    assert fallback["stability"]["static_margin"] == pytest.approx(
        reference["stability"]["static_margin"], rel=1e-9
    )
    monkeypatch.undo()
    am.clear_aero_cache()


