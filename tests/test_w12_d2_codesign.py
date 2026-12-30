"""W12 D2 A3 — iki noktalı birlikte tasarım (``airframe/codesign.py``).

Kapsam (``@pytest.mark.sim`` — gerçek AeroBuildup + ``asb.Opti``/IPOPT;
çağrı pahalı ~2,4–3,0 s sıcak / ~15 s ilk soğuk çağrı, bu yüzden çağrı
sayısı sınırlı tutulur):

* imza/şekil/``json.dumps``; iki nokta sabitleri (22.000 ft/450 kt seyir +
  1500 ft yaklaşma), ``fuel_per_nm_kg == TSFC·D·1852/V``,
  ``drag_cruise_n == thrust_required_n``, ``opti["aero_buildup_calls"]["total"] ≥ 30``,
  ``solver``; kütle bütçesi (fark ≤ %2; ``estimate_mass_budget`` birebir),
  kayıpsız ``AircraftDefinition`` turu; determinizm (``timing_s`` hariç) ve
  ısınmış çağrı süresi < 6 s,
* adım sınırı (``wingspan_m=30, max_step=0.10`` → ``0.9b0 ≤ b ≤ 1.1b0``;
  ``max_step=0.01`` ölçekleme; ``max_step=0 → ValueError``),
* kutu kırpma + "kisit eksik" uyarısı (engelleyici değil),
* ekran reddi (``tail_volume_ratio=0 → ok=False``, ``constraints["screen"]["ok"] is False``),
* genler: bilinmeyen anahtar/yanlış tür → ``ok=False``/``aircraft_def=None``;
  ``AircraftDefinition`` girdisi; S9 büyüme örneği (boş kütle bütçeyle büyür).
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from airframe.codesign import (
    APPROACH_ALT_FT,
    APPROACH_SPEED_TARGET_KT,
    CODESIGN_VERSION,
    CRUISE_ALT_FT,
    CRUISE_SPEED_KT,
    GENE_KEYS,
    TSFC_KG_PER_NS,
    propose_airframe,
)
from airframe.definition import AircraftDefinition, default_aircraft_definition
from airframe.mass_budget import estimate_mass_budget

KT_TO_MS = 0.5144444444444445
NM_TO_M = 1852.0
B0 = 9.96  # varsayılan kanat açıklığı (m)
MASS_TOL_PCT = 2.0


def _strip_timing(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {key: _strip_timing(value) for key, value in obj.items() if key != "timing_s"}
    if isinstance(obj, list):
        return [_strip_timing(item) for item in obj]
    return obj


@pytest.fixture(scope="module")
def base_calls() -> dict[str, Any]:
    """Soğuk + sıcak iki taban çağrı (module kapsamında bir kez)."""
    plane = default_aircraft_definition().to_dict()
    first = propose_airframe(copy.deepcopy(plane), genes={}, max_step=0.10)
    second = propose_airframe(copy.deepcopy(plane), genes={}, max_step=0.10)
    return {"plane": plane, "first": first, "second": second}


def test_constants_and_gene_keys() -> None:
    assert CODESIGN_VERSION == "w12_codesign/1.0"
    assert GENE_KEYS == (
        "wingspan_m",
        "wing_area_m2",
        "sweep_deg",
        "taper",
        "tip_twist_deg",
        "camber",
        "thickness",
        "tail_volume_ratio",
        "cg_fraction",
        "control_surface_scale",
        "engine_thrust_n",
    )
    assert CRUISE_ALT_FT == 22000.0 and CRUISE_SPEED_KT == 450.0
    assert APPROACH_ALT_FT == 1500.0 and APPROACH_SPEED_TARGET_KT == 150.0
    assert TSFC_KG_PER_NS["turbofan"] == pytest.approx(1.8e-5)
    assert TSFC_KG_PER_NS["turbojet"] == pytest.approx(2.4e-5)
    assert TSFC_KG_PER_NS["piston"] == pytest.approx(2.0e-5)


# ------------------------------------------------------------------ gen doğrulama / hızlı hatalar


@pytest.mark.parametrize(
    ("genes", "needle"),
    [
        ({"foo": 1.0}, "bilinmeyen genes anahtarı"),
        ({"wingspan_m": "big"}, "sonlu sayısal olmalı"),
        ({"wingspan_m": True}, "sonlu sayısal olmalı"),
        ({"wingspan_m": None}, "sonlu sayısal olmalı"),
        ({"wingspan_m": float("nan")}, "sonlu sayısal olmalı"),
        ({"wingspan_m": float("inf")}, "sonlu sayısal olmalı"),
        ({"wingspan_m": 10.2, "extra": 1}, "bilinmeyen genes anahtarı"),
    ],
)
def test_invalid_genes_return_ok_false_fast(genes: dict[str, Any], needle: str) -> None:
    plane = default_aircraft_definition().to_dict()
    result = propose_airframe(copy.deepcopy(plane), genes=genes, max_step=0.10)
    assert result["ok"] is False
    assert result["aircraft_def"] is None
    assert result["predicted"] == {}
    assert set(result["constraints"]) == {"genes"}
    constraint = result["constraints"]["genes"]
    assert constraint["ok"] is False
    assert constraint["limit"] == list(GENE_KEYS)
    assert any(needle in text for text in result["reasons"]), result["reasons"]
    assert needle in constraint["reason"]
    assert result["opti"]["solver"] == "aerosandbox.Opti/ipopt"
    assert result["opti"]["solved"] is False and result["opti"]["status"] == "genes_invalid"
    assert result["codesign_version"] == CODESIGN_VERSION
    assert "total_s" in result["timing_s"]
    json.dumps(result)


@pytest.mark.parametrize("bad_step", [0, 0.0, -0.1, float("nan"), float("inf")])
def test_invalid_max_step_value_raises_value_error(bad_step: Any) -> None:
    plane = default_aircraft_definition().to_dict()
    with pytest.raises(ValueError, match="max_step"):
        propose_airframe(plane, genes={}, max_step=bad_step)


@pytest.mark.parametrize("bad_step", [True, "0.1", None])
def test_invalid_max_step_type_raises_type_error(bad_step: Any) -> None:
    plane = default_aircraft_definition().to_dict()
    with pytest.raises(TypeError, match="max_step"):
        propose_airframe(plane, genes={}, max_step=bad_step)


def test_invalid_argument_types_raise() -> None:
    plane = default_aircraft_definition().to_dict()
    with pytest.raises(TypeError, match="genes"):
        propose_airframe(plane, genes=[("wingspan_m", 10.0)])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="aircraft_def"):
        propose_airframe(["not", "a", "def"], genes={})  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="aircraft_def"):
        propose_airframe(None, genes={})  # type: ignore[arg-type]


# ------------------------------------------------------------------ taban çağrı (soğuk + sıcak)


@pytest.mark.sim
def test_sim_base_shape_two_point_fuel_formula_mass_determinism_and_timing(
    base_calls: dict[str, Any],
) -> None:
    pytest.importorskip("aerosandbox")
    first = base_calls["first"]
    second = base_calls["second"]
    plane = base_calls["plane"]

    for key in ("ok", "aircraft_def", "predicted", "constraints", "reasons", "opti",
                "timing_s", "codesign_version"):
        assert key in first, key
    assert first["codesign_version"] == CODESIGN_VERSION
    assert first["ok"] is True
    new_def = first["aircraft_def"]
    assert isinstance(new_def, dict)

    # Determinizm: timing_s dışındaki tüm alanlar birebir aynı.
    assert _strip_timing(first) == _strip_timing(second)
    assert first["aircraft_def"] == second["aircraft_def"]
    assert first["predicted"] == second["predicted"]
    # Isınmış ikinci çağrı < 6 s (ölçüm ~2,4–3,0 s).
    assert second["timing_s"]["total_s"] < 6.0
    assert second["timing_s"]["total_s"] > 0.0
    warm_wall = (
        second["timing_s"]["reference_s"]
        + second["timing_s"]["target_build_s"]
        + second["timing_s"]["target_eval_s"]
        + second["timing_s"]["sensitivity_s"]
        + second["timing_s"]["opti_s"]
        + second["timing_s"].get("candidate_eval_s", 0.0)
        + second["timing_s"].get("screen_s", 0.0)
    )
    assert warm_wall <= second["timing_s"]["total_s"] + 1e-6
    # Girdi mutasyona uğramadı.
    assert plane == default_aircraft_definition().to_dict()

    predicted = first["predicted"]
    # İki nokta sabitleri.
    assert predicted["cruise_altitude_ft"] == 22000.0
    assert predicted["cruise_speed_kt"] == 450.0
    assert predicted["approach_altitude_ft"] == 1500.0
    assert predicted["approach_speed_target_kt"] == 150.0
    assert predicted["approach_speed_target_kt"] == APPROACH_SPEED_TARGET_KT
    # Amaç formülü: fuel_per_nm_kg = TSFC·D·1852/V (V: 450 kt TAS → m/s).
    tsfc = predicted["tsfc_kg_per_ns"]
    drag = predicted["drag_cruise_n"]
    v_ms = CRUISE_SPEED_KT * KT_TO_MS
    assert tsfc == pytest.approx(TSFC_KG_PER_NS["turbofan"] * predicted["engine_sfc_scale"])
    assert predicted["fuel_flow_kg_s"] == pytest.approx(tsfc * drag)
    assert predicted["fuel_per_nm_kg"] == pytest.approx(tsfc * drag * NM_TO_M / v_ms)
    assert predicted["fuel_per_nm_kg"] == pytest.approx(
        predicted["fuel_flow_kg_s"] * NM_TO_M / v_ms
    )
    assert drag > 0.0 and predicted["fuel_per_nm_kg"] > 0.0
    assert predicted["drag_cruise_n"] == predicted["thrust_required_n"]
    assert predicted["ld_cruise"] > 5.0 and predicted["ld_approach"] > 5.0
    assert predicted["trim_converged_cruise"] is True
    assert predicted["trim_converged_approach"] is True
    assert 0.02 <= predicted["static_margin"] <= 0.40
    assert predicted["cl_approach"] >= 0.15
    assert predicted["mass_budget_diff_pct"] <= MASS_TOL_PCT
    assert predicted["mass_budget_diff_pct"] == pytest.approx(0.0, abs=1e-9)
    assert predicted["mass_budget_empty_kg"] == pytest.approx(predicted["empty_kg"])

    # Opti / AeroBuildup çağrı sayısı ve çözücü.
    opti = first["opti"]
    assert opti["solver"] == "aerosandbox.Opti/ipopt"
    assert opti["solved"] is True
    assert opti["used"] is True
    calls = opti["aero_buildup_calls"]
    assert calls["total"] >= 30
    assert calls["total"] == calls["target_eval"] + calls["sensitivities"] + calls["candidate_eval"]
    assert calls["target_eval"] > 0 and calls["sensitivities"] > 0
    # predicted.aero_buildup_calls seçilen adayın değerlendirme çağrısı sayısıdır
    # (opti kullanıldıysa candidate_eval, hedefe dönüldüyse target_eval).
    assert predicted["aero_buildup_calls"] in (calls["candidate_eval"], calls["target_eval"])
    assert predicted["aero_buildup_calls"] > 0
    assert isinstance(opti["mass_budget_write"], dict)

    # Kısıtlar: engelleyiciler ok; kutu sınırı uyarı niteliğinde (cg 0,25 alt sınırda).
    constraints = first["constraints"]
    for name in (
        "static_margin",
        "approach_speed",
        "root_bending_moment",
        "wing_loading",
        "control_authority",
        "trim",
        "limit_box",
        "mass_budget",
        "screen",
    ):
        assert constraints[name]["ok"] is True, name
    # W12.6: varsayılan taban yeniden iki motorlu hedef (2×76000 N = 152 kN);
    # kütle bütçesi ve kutu sınırı bu tanımla hesaplanır, box_boundary uyarısı yok.
    box_boundary = constraints["box_boundary"]
    assert box_boundary["ok"] is True
    assert box_boundary["blocking"] is False
    assert box_boundary["at_bound"] == []
    assert box_boundary["warning"] == ""
    assert first["reasons"] == []
    assert constraints["step_limit"]["ok"] is True
    assert constraints["step_limit"]["blocking"] is False

    # Kütle bütçesi tanıma yazılmış: fark ≤ %2 (pratikte 0) ve birebir bütçe değeri.
    defn = AircraftDefinition.from_dict(new_def)
    budget = estimate_mass_budget(defn)
    assert defn.mass.empty_kg == pytest.approx(budget["empty_kg"], abs=1e-9)
    assert defn.mass.empty_kg == new_def["mass"]["empty_kg"]
    diff_pct = 100.0 * abs(defn.mass.empty_kg - budget["empty_kg"]) / budget["empty_kg"]
    assert diff_pct <= MASS_TOL_PCT
    assert constraints["mass_budget"]["value"]["diff_pct"] == pytest.approx(0.0, abs=1e-9)
    assert constraints["mass_budget"]["value"]["defined_empty_kg"] == new_def["mass"]["empty_kg"]
    assert new_def["mass_balance"]["cg_fraction"] == defn.geometry.cg_fraction
    assert new_def["mass_balance"]["items"] == []
    # Kayıpsız tur.
    assert AircraftDefinition.from_dict(new_def).to_dict() == new_def
    # Şema-güvenli tahmin ve JSON serileştirilebilirlik (NaN yok).
    encoded = json.dumps(first, allow_nan=False)
    assert len(encoded) > 1000


# ------------------------------------------------------------------ adım sınırları


@pytest.mark.sim
def test_sim_step_limit_relative_span_and_max_step_scaling(base_calls: dict[str, Any]) -> None:
    pytest.importorskip("aerosandbox")
    plane = base_calls["plane"]
    # max_step=0.10: istek 30 m → hedef 1.1×b0 = 10.956 m'ye kırpılır; Opti bant içinde kalır.
    step10 = propose_airframe(copy.deepcopy(plane), genes={"wingspan_m": 30.0}, max_step=0.10)
    assert step10["ok"] is True
    b10 = step10["aircraft_def"]["geometry"]["wingspan_m"]
    assert 0.9 * B0 <= b10 <= 1.1 * B0 + 1e-9
    clamp = step10["constraints"]["step_limit"]["request_clamps"]["wingspan_m"]
    assert clamp["bound"] == "step_high" and clamp["step"] == 0.10
    assert clamp["applied"] == pytest.approx(1.1 * B0, rel=1e-9)
    changes = step10["constraints"]["step_limit"]["value"]
    assert set(changes) == set(GENE_KEYS)
    # Eksik genler korunur: yalnız wingspan_m istek kırpması vardır; diğer anahtarlar istek dışı.
    assert set(step10["constraints"]["step_limit"]["request_clamps"]) == {"wingspan_m"}
    assert changes["wingspan_m"]["base"] == pytest.approx(B0)
    assert changes["wingspan_m"]["ratio"] == pytest.approx(b10 / B0 - 1.0, abs=1e-9)

    # max_step=0.01: bant ±%1'e ölçeklenir (hedef 1.01×b0 = 10.0596 m).
    step001 = propose_airframe(copy.deepcopy(plane), genes={"wingspan_m": 30.0}, max_step=0.01)
    assert step001["ok"] is True
    b001 = step001["aircraft_def"]["geometry"]["wingspan_m"]
    assert 0.99 * B0 - 1e-9 <= b001 <= 1.01 * B0 + 1e-9
    clamp001 = step001["constraints"]["step_limit"]["request_clamps"]["wingspan_m"]
    assert clamp001["step"] == 0.01
    assert clamp001["applied"] == pytest.approx(1.01 * B0, rel=1e-9)
    assert b001 < b10


# ------------------------------------------------------------------ kutu kırpma + uyarı


@pytest.mark.sim
def test_sim_box_clamp_wingspan_30_max_step_10_warns_not_blocks(
    base_calls: dict[str, Any],
) -> None:
    pytest.importorskip("aerosandbox")
    result = propose_airframe(
        copy.deepcopy(base_calls["plane"]), genes={"wingspan_m": 30.0}, max_step=10.0
    )
    new_def = result["aircraft_def"]
    assert new_def is not None
    assert new_def["geometry"]["wingspan_m"] == pytest.approx(20.0)
    box_boundary = result["constraints"]["box_boundary"]
    assert box_boundary["ok"] is False
    assert box_boundary["blocking"] is False
    warning = "kisit eksik: wingspan_m üst sınırda (20)"
    assert warning in box_boundary["warning"]
    assert warning in box_boundary["reason"]
    assert warning in result["reasons"]
    clamp = result["constraints"]["step_limit"]["request_clamps"]["wingspan_m"]
    assert clamp["bound"] == "box_high" and clamp["box_clamped"] is True
    assert clamp["applied"] == pytest.approx(20.0)
    # 20 m kanatta statik marj / kök eğilme / ekran engelleri → öneri ok=False.
    assert result["ok"] is False
    assert result["constraints"]["static_margin"]["ok"] is False
    assert result["constraints"]["root_bending_moment"]["ok"] is False
    assert result["constraints"]["box_boundary"]["blocking"] is False  # uyarı engel değil


@pytest.mark.sim
def test_sim_control_surface_scale_16_boundary_warning_ok_true(
    base_calls: dict[str, Any],
) -> None:
    pytest.importorskip("aerosandbox")
    result = propose_airframe(
        copy.deepcopy(base_calls["plane"]), genes={"control_surface_scale": 1.6}, max_step=2.0
    )
    assert result["ok"] is True
    new_def = result["aircraft_def"]
    assert new_def["geometry"]["control_surface_scale"] == pytest.approx(1.6)
    box_boundary = result["constraints"]["box_boundary"]
    assert box_boundary["ok"] is False
    assert box_boundary["blocking"] is False
    assert "kisit eksik: control_surface_scale üst sınırda (1.6)" in box_boundary["warning"]
    assert any(
        "kisit eksik: control_surface_scale üst sınırda (1.6)" in text
        for text in result["reasons"]
    )
    assert result["constraints"]["limit_box"]["ok"] is True
    assert result["constraints"]["mass_budget"]["ok"] is True
    assert AircraftDefinition.from_dict(new_def).to_dict() == new_def


# ------------------------------------------------------------------ ekran reddi


@pytest.mark.sim
def test_sim_screen_rejection_tail_volume_zero(base_calls: dict[str, Any]) -> None:
    pytest.importorskip("aerosandbox")
    result = propose_airframe(
        copy.deepcopy(base_calls["plane"]),
        genes={"tail_volume_ratio": 0.0},
        max_step=1.0,
    )
    assert result["ok"] is False
    assert result["constraints"]["screen"]["ok"] is False
    screen_reason = str(result["constraints"]["screen"].get("reason", ""))
    assert "static_margin" in screen_reason and "trim_converged" in screen_reason
    assert any(text.startswith("screen:") for text in result["reasons"])
    assert result["constraints"]["static_margin"]["ok"] is False
    assert result["constraints"]["control_authority"]["ok"] is False
    new_def = result["aircraft_def"]
    assert new_def is not None
    assert new_def["geometry"]["tail_volume_ratio"] == pytest.approx(0.0)
    box_boundary = result["constraints"]["box_boundary"]
    assert box_boundary["blocking"] is False
    assert "kisit eksik: tail_volume_ratio alt sınırda (0)" in box_boundary["warning"]
    # Ekran reddinde bile tanım geçerli ve kütle bütçesi yazılmıştır.
    defn = AircraftDefinition.from_dict(new_def)
    assert defn.mass.empty_kg == pytest.approx(estimate_mass_budget(defn)["empty_kg"], abs=1e-9)


# ------------------------------------------------------------------ AircraftDefinition girdisi + S9 büyüme


@pytest.mark.sim
def test_sim_aircraft_definition_input_s9_growth_and_mass_budget(
    base_calls: dict[str, Any],
) -> None:
    pytest.importorskip("aerosandbox")
    plane_def = AircraftDefinition.from_dict(copy.deepcopy(base_calls["plane"]))
    base_empty = AircraftDefinition.from_dict(base_calls["plane"]).mass.empty_kg
    base_mtow = AircraftDefinition.from_dict(base_calls["plane"]).mass.mtow_kg

    # S9 büyüme örneği: açıklık + alan büyür (adım bandı içinde) → boş kütle bütçesi büyür.
    result = propose_airframe(
        plane_def,
        genes={"wingspan_m": 10.9, "wing_area_m2": 29.9},
        max_step=0.10,
    )
    assert result["ok"] is True
    # Girdi AircraftDefinition mutasyona uğramadı.
    assert plane_def.to_dict() == base_calls["plane"]
    new_def = result["aircraft_def"]
    defn = AircraftDefinition.from_dict(new_def)
    budget = estimate_mass_budget(defn)
    assert defn.mass.empty_kg == pytest.approx(budget["empty_kg"], abs=1e-9)
    assert defn.mass.empty_kg > base_empty  # 6400 kg'da sabit değil: bütçeyle büyür
    assert defn.mass.mtow_kg > base_mtow
    assert result["predicted"]["empty_kg"] == defn.mass.empty_kg
    assert result["predicted"]["mtow_kg"] == defn.mass.mtow_kg
    diff_pct = 100.0 * abs(defn.mass.empty_kg - budget["empty_kg"]) / budget["empty_kg"]
    assert diff_pct <= MASS_TOL_PCT
    assert result["constraints"]["mass_budget"]["ok"] is True
    assert result["constraints"]["mass_budget"]["value"]["diff_pct"] == pytest.approx(0.0, abs=1e-9)
    assert AircraftDefinition.from_dict(new_def).to_dict() == new_def
    # Yeni açıklık/alan hedef bandı içinde ve adım kırpması yalnız istekli iki gen.
    assert 0.9 * B0 <= new_def["geometry"]["wingspan_m"] <= 1.1 * B0 + 1e-9
    base_area = base_calls["plane"]["geometry"]["wing_area_m2"]
    assert 0.9 * base_area <= new_def["geometry"]["wing_area_m2"] <= 1.1 * base_area + 1e-9
    # İstekler (10.9 m, 29.9 m²) adım bandı içinde (9.96×1.1=10.956; 27.31×1.1=30.04) → kırpma yok.
    assert result["constraints"]["step_limit"]["request_clamps"] == {}
    # planform istasyonları (varsa) yeni geometriyle güncellenir ve tur korunur.
    if "planform" in new_def:
        stations = new_def["planform"]["stations"]
        assert stations and all(station["chord_m"] > 0.0 for station in stations)
        assert new_def["planform"]["stations"][0]["chord_m"] != pytest.approx(
            base_calls["plane"]["planform"]["stations"][0]["chord_m"]
        )


# ------------------------------------------------------------------ W12.7 güven bölgesi / kamber sabit


#: W12.7 Opti güven bölgesi üst sınırları (camber artık değişken değil).
_TRUST_REL_W127: dict[str, float] = {"wingspan_m": 0.01, "wing_area_m2": 0.01}
_TRUST_ABS_W127: dict[str, float] = {
    "taper": 0.015,
    "tip_twist_deg": 0.25,
    "sweep_deg": 0.5,
    "tail_volume_ratio": 0.025,
    "cg_fraction": 0.005,
    "thickness": 0.0025,
}
_OPT_DELTA_KEYS_W127 = {
    "wingspan_m", "wing_area_m2", "taper", "tip_twist_deg", "sweep_deg",
    "tail_volume_ratio", "thickness", "cg_fraction",
}


@pytest.mark.sim
def test_sim_w127_design_deltas_exclude_camber_and_fit_trust_region(
    base_calls: dict[str, Any],
) -> None:
    """W12.7: camber Opti değişkeni değil; kalan deltalar yarıya inen güven bölgesinde."""
    pytest.importorskip("aerosandbox")
    plane = base_calls["plane"]
    # Taban genleri (cg_fraction dâhil) hedef olarak verilir → cg Opti değişkeni olur.
    base_genes = {
        key: float(entry["base"])
        for key, entry in base_calls["first"]["constraints"]["step_limit"]["value"].items()
    }
    assert set(base_genes) == set(GENE_KEYS)
    result = propose_airframe(copy.deepcopy(plane), genes=base_genes, max_step=0.10)
    assert result["ok"] is True
    opti = result["opti"]
    assert opti["solver"] == "aerosandbox.Opti/ipopt"
    assert opti["solved"] is True and opti["used"] is True
    # 7 şekil değişkeni + cg_fraction + 4 trim değişkeni = 12 (camber yok).
    assert opti["variables"] == 12
    deltas = opti["design_deltas"]
    assert "camber" not in deltas
    assert set(deltas) == _OPT_DELTA_KEYS_W127
    for key, limit in _TRUST_REL_W127.items():
        assert abs(float(deltas[key])) <= limit + 1e-6, (key, deltas[key])
    for key, limit in _TRUST_ABS_W127.items():
        assert abs(float(deltas[key])) <= limit + 1e-6, (key, deltas[key])
    assert result["aircraft_def"] is not None
    assert json.dumps(result, allow_nan=False)
