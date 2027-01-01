"""W11-MASS — kütle/atalet bütçesi testleri (airframe/mass_budget.py).

Kapsam (docs/w11_plan.md §2.2, §5):

* ``AircraftDefinition.example()`` → makul boş kütle, CG ~0.25–0.40, pozitif
  tanımlı atalet, kg·m² ↔ slug·ft² birim dönüşümü.
* v2 uçan kanat sözlüğü (istasyonlu planform, ``fuselage.sections``, elevonlar,
  ``mass_balance`` ``wing_kg_m2`` + ``items`` + ``fixed_systems_kg``) → kanat /
  gövde kütlesi, makul boş kütle ve kanat kg/m², gövde ıslak alanı > 0.
* ``mass_balance_block`` anahtarları ve bütçeyle tutarlılığı; determinizm;
  girdi mutasyonu yok; span 10→18 m monoton kanat kütlesi/atalet artışı.
* AeroSandbox ``MassProperties`` / ``mass_properties_of_*`` gerçekten
  çağrıldığının kanıtı (sayaçlı sarmalayıcı + ``method`` alanı).
* ``payload_kg`` etkisi (CG kayması + payload bileşeni + MTOW aşımı uyarısı).
* Bozuk girdi → açık ``ValueError``; sıcak çağrı süresi < 20 ms.
"""

from __future__ import annotations

import copy
import json
import math
import time
from itertools import pairwise
from pathlib import Path

import pytest

from airframe import mass_budget as mb
from airframe.definition import AircraftDefinition

_BUDGET_KEYS = {
    "ok",
    "empty_kg",
    "mtow_kg",
    "cg_fraction",
    "cg_x_m",
    "mac_m",
    "inertia",
    "inertia_slug_ft2",
    "components",
    "wetted_area_m2",
    "wing_kg_m2",
    "method",
    "warnings",
}
_BLOCK_KEYS = {
    "cg_fraction",
    "ixx_slug_ft2",
    "iyy_slug_ft2",
    "izz_slug_ft2",
    "ixz_slug_ft2",
    "items",
}
_INERTIA_KEYS = {"ixx", "iyy", "izz", "ixz"}
_COMPONENT_KEYS = {"name", "mass_kg", "x_m", "y_m", "z_m"}
_ITEM_KEYS = {"name", "mass_kg", "x_m", "y_m", "z_m"}


def _flying_wing_definition() -> dict:
    """Uçan kanat v2 tanımı: 3 istasyon, pod gövde, pusher motor, iki elevon."""
    return {
        "aircraft_id": "jet_flying_wing_test",
        "generation": 1,
        "topology": {"layout": "flying_wing"},
        "geometry": {
            "wingspan_m": 14.0,
            "wing_area_m2": 51.1,
            "sweep_deg": 35.0,
            "tail_volume_ratio": 0.0,
            "gear_height_m": 1.2,
            "cg_fraction": 0.25,
            "control_surface_scale": 1.0,
        },
        "mass": {"empty_kg": 7500.0, "mtow_kg": 12000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 80000.0},
        "morph_genes": {
            "camber": 0.02,
            "camber_pos": 0.4,
            "thickness": 0.11,
            "taper": 0.6,
            "tip_twist_deg": -3.0,
        },
        "planform": {
            "stations": [
                {
                    "y_frac": 0.0,
                    "chord_m": 5.0,
                    "le_x_m": 0.0,
                    "z_m": 0.0,
                    "twist_deg": 0.0,
                    "airfoil": {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.12},
                },
                {
                    "y_frac": 0.5,
                    "chord_m": 3.6,
                    "le_x_m": -2.45,
                    "z_m": 0.12,
                    "twist_deg": -1.5,
                    "airfoil": {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.11},
                },
                {
                    "y_frac": 1.0,
                    "chord_m": 2.4,
                    "le_x_m": -4.9,
                    "z_m": 0.24,
                    "twist_deg": -3.0,
                    "airfoil": {
                        "kind": "kulfan",
                        "upper": [0.18, 0.16, 0.15, 0.13, 0.11, 0.09, 0.07, 0.05],
                        "lower": [-0.12, -0.1, -0.09, -0.08, -0.07, -0.06, -0.05, -0.04],
                        "trailing_edge_thickness": 0.008,
                        "name": "cst_fw_tip",
                    },
                },
            ],
            "dihedral_deg": 2.0,
        },
        "tails": {
            "kind": "tailless",
            "hstab_area_m2": 0.0,
            "vstab_area_m2": 0.0,
            "canard_area_m2": 0.0,
            "span_m": 0.0,
            "arm_m": 0.0,
        },
        "fuselage": {
            "length_m": 7.0,
            "max_width_m": 1.8,
            "max_height_m": 1.0,
            "sections": [
                {"x_frac": 0.0, "width_m": 0.3, "height_m": 0.2, "z_offset_m": 0.0},
                {"x_frac": 0.3, "width_m": 1.6, "height_m": 0.9, "z_offset_m": 0.04},
                {"x_frac": 0.7, "width_m": 1.8, "height_m": 1.0, "z_offset_m": 0.0},
                {"x_frac": 1.0, "width_m": 0.4, "height_m": 0.3, "z_offset_m": 0.06},
            ],
        },
        "propulsion": {
            "layout": "pusher",
            "units": [
                {
                    "name": "pusher_0",
                    "position_m": [-3.1, 0.0, 0.05],
                    "thrust_n": 80000.0,
                    "type": "turbofan",
                    "count": 1,
                    "vector_deg": [0.0, 0.0],
                }
            ],
        },
        "control_surfaces": [
            {
                "name": "elevon_left",
                "kind": "elevon",
                "surface": "wing",
                "side": "left",
                "span_frac": [0.55, 0.95],
                "chord_frac": [0.72, 0.98],
                "deflection_max_deg": 25.0,
                "mix": {"elevator": 0.6, "aileron": -0.6},
            },
            {
                "name": "elevon_right",
                "kind": "elevon",
                "surface": "wing",
                "side": "right",
                "span_frac": [0.55, 0.95],
                "chord_frac": [0.72, 0.98],
                "deflection_max_deg": 25.0,
                "mix": {"elevator": 0.6, "aileron": 0.6},
            },
        ],
        "mass_balance": {
            "wing_kg_m2": 90.0,
            "items": [
                {"name": "avionics", "mass_kg": 500.0, "x_m": -1.5, "y_m": 0.0, "z_m": 0.05},
                {"name": "battery", "mass_kg": 300.0, "x_m": -0.8, "y_m": 0.0, "z_m": 0.0},
            ],
            "fixed_systems_kg": 700.0,
        },
    }


def _span_definition(span_m: float) -> dict:
    """Span monotonluk testi için sade konvansiyonel v1.1 sözlüğü (alan sabit 30 m²)."""
    return {
        "aircraft_id": f"span_{span_m:g}",
        "generation": 0,
        "geometry": {
            "wingspan_m": span_m,
            "wing_area_m2": 30.0,
            "sweep_deg": 30.0,
            "tail_volume_ratio": 0.7,
            "gear_height_m": 1.8,
            "cg_fraction": 0.30,
        },
        "mass": {"empty_kg": 6500.0, "mtow_kg": 11000.0},
        "engine": {"type": "turbofan", "count": 2, "max_thrust_n": 50000.0},
    }


def _assert_positive_definite(inertia: dict[str, float]) -> None:
    """Ixx, Iyy, Izz > 0 ve |Ixz| < sqrt(Ixx·Izz) (pozitif tanımlılık)."""
    assert set(inertia) == _INERTIA_KEYS
    for key in _INERTIA_KEYS:
        assert isinstance(inertia[key], float)
        assert math.isfinite(inertia[key])
    assert inertia["ixx"] > 0.0
    assert inertia["iyy"] > 0.0
    assert inertia["izz"] > 0.0
    assert abs(inertia["ixz"]) < math.sqrt(inertia["ixx"] * inertia["izz"])
    assert inertia["ixx"] * inertia["izz"] - inertia["ixz"] ** 2 > 0.0


def _weighted_x(components: list[dict]) -> float:
    """Bileşen kütlelerinden ağırlıklı x CG'si (ileri pozitif)."""
    total = sum(c["mass_kg"] for c in components)
    return sum(c["mass_kg"] * c["x_m"] for c in components) / total


# ------------------------------------------------------------------ example()


@pytest.mark.sim
def test_example_budget_contract_values_and_components() -> None:
    """Örnek tanım: anahtarlar, makul boş kütle, CG ~0.25–0.40, bileşen toplamı."""
    definition = AircraftDefinition.example()
    budget = mb.estimate_mass_budget(definition)

    assert set(budget) == _BUDGET_KEYS
    assert budget["ok"] is True
    assert 5000.0 <= budget["empty_kg"] <= 9000.0  # örnek 6400 kg; makul aralık
    assert budget["empty_kg"] > 0.0
    assert budget["mtow_kg"] == pytest.approx(12000.0)
    assert budget["mtow_kg"] >= budget["empty_kg"]
    assert 0.25 <= budget["cg_fraction"] <= 0.40
    assert budget["mac_m"] > 0.0
    assert budget["cg_x_m"] < 0.0  # kök LE orijini; CG MAC LE'nin gerisinde
    assert budget["wetted_area_m2"] > 100.0
    assert 40.0 <= budget["wing_kg_m2"] <= 150.0
    assert isinstance(budget["method"], str) and budget["method"]
    assert isinstance(budget["warnings"], list)

    for component in budget["components"]:
        assert set(component) == _COMPONENT_KEYS
        assert isinstance(component["name"], str) and component["name"]
        assert all(
            math.isfinite(component[key])
            for key in ("mass_kg", "x_m", "y_m", "z_m")
        )
        assert component["mass_kg"] >= 0.0
    names = {c["name"] for c in budget["components"]}
    assert {"wing", "fuselage", "htail", "vtail", "engine_1", "engine_2", "fixed_systems"} <= names
    # Payload yokken bileşen toplamı boş kütleye eşit; ağırlıklı CG raporla tutarlı.
    assert sum(c["mass_kg"] for c in budget["components"]) == pytest.approx(budget["empty_kg"])
    assert budget["cg_x_m"] == pytest.approx(_weighted_x(budget["components"]), abs=1e-6)
    # cg_fraction = (x_LE,MAC − x_CG)/MAC → x_LE,MAC sabiti.
    x_le_mac = budget["cg_x_m"] + budget["cg_fraction"] * budget["mac_m"]
    assert x_le_mac < 0.0


@pytest.mark.sim
def test_example_inertia_positive_definite_and_unit_conversion() -> None:
    """Atalet pozitif tanımlı; kg·m² → slug·ft² tek sabitle (1.35581795) tutarlı."""
    budget = mb.estimate_mass_budget(AircraftDefinition.example())
    inertia = budget["inertia"]
    slug = budget["inertia_slug_ft2"]
    _assert_positive_definite(inertia)
    assert set(slug) == _INERTIA_KEYS
    assert mb.KG_M2_PER_SLUG_FT2 == pytest.approx(1.35581795)
    for key in _INERTIA_KEYS:
        assert slug[key] == pytest.approx(inertia[key] / 1.35581795, rel=1e-9)
        assert inertia[key] == pytest.approx(slug[key] * 1.35581795, rel=1e-9)
    for key in ("ixx", "iyy", "izz"):
        assert slug[key] > 0.0
    # Fiziksel büyüklük sırası: roll/pitch/yaw ataletleri on binlerce kg·m².
    assert inertia["ixx"] > 1.0e3
    assert inertia["iyy"] > 1.0e3
    assert inertia["izz"] > 1.0e3


@pytest.mark.sim
def test_example_deterministic_and_warm_call_fast() -> None:
    """İki çağrı birebir eşit; ısınmış çağrı < 20 ms (hedef)."""
    definition = AircraftDefinition.example()
    first = mb.estimate_mass_budget(definition)  # soğuk çağrı (AeroSandbox import)
    second = mb.estimate_mass_budget(definition)
    assert first == second
    samples = []
    for _ in range(7):
        start = time.perf_counter()
        mb.estimate_mass_budget(definition)
        samples.append(time.perf_counter() - start)
    median = sorted(samples)[len(samples) // 2]
    assert median < 0.020, f"sıcak çağrı medyanı {median * 1000:.2f} ms (hedef < 20 ms)"


# ------------------------------------------------------------------ v2 uçan kanat


@pytest.mark.sim
def test_flying_wing_v2_budget_and_mass_balance_inputs() -> None:
    """v2 uçan kanat: istasyon alanı, wing_kg_m2, items, fixed_systems, gövde."""
    definition = _flying_wing_definition()
    snapshot = copy.deepcopy(definition)
    budget = mb.estimate_mass_budget(definition)
    assert definition == snapshot  # girdi mutasyona uğramadı
    assert set(budget) == _BUDGET_KEYS
    assert budget["ok"] is True
    assert 6000.0 <= budget["empty_kg"] <= 10000.0
    assert 40.0 <= budget["wing_kg_m2"] <= 150.0
    assert budget["wing_kg_m2"] == pytest.approx(90.0)  # mass_balance.wing_kg_m2
    assert budget["mtow_kg"] == pytest.approx(12000.0)
    assert 0.0 <= budget["cg_fraction"] <= 1.0
    assert budget["mac_m"] == pytest.approx(3.805, abs=0.01)

    components = {c["name"]: c for c in budget["components"]}
    assert {"wing", "fuselage", "pusher_0", "avionics", "battery", "fixed_systems"} <= set(
        components
    )
    # Tailless: kuyruk yüzeyi yok.
    assert "htail" not in components
    assert "vtail" not in components
    # İstasyonlardan kanat alanı 51.1 m²; wing_kg_m2=90 → 4599 kg kanat.
    assert components["wing"]["mass_kg"] == pytest.approx(90.0 * 51.1, rel=1e-9)
    assert components["fuselage"]["mass_kg"] > 0.0
    # mass_balance.items ve fixed_systems_kg aynen kullanıldı.
    assert components["avionics"]["mass_kg"] == pytest.approx(500.0)
    assert components["avionics"]["x_m"] == pytest.approx(-1.5)
    assert components["avionics"]["y_m"] == pytest.approx(0.0)
    assert components["avionics"]["z_m"] == pytest.approx(0.05)
    assert components["battery"]["mass_kg"] == pytest.approx(300.0)
    assert components["battery"]["x_m"] == pytest.approx(-0.8)
    assert components["fixed_systems"]["mass_kg"] == pytest.approx(700.0)
    # pusher motor propulsion.units[].position_m'den; itki/75 N/kg = 1066.7 kg.
    assert components["pusher_0"]["mass_kg"] == pytest.approx(80000.0 / 75.0)
    assert components["pusher_0"]["x_m"] == pytest.approx(-3.1)
    # Boş kütle = bileşen toplamı (payload yok).
    assert sum(c["mass_kg"] for c in budget["components"]) == pytest.approx(budget["empty_kg"])
    assert budget["empty_kg"] == pytest.approx(7667.3, abs=0.5)
    # Tanımdaki boş kütle (7500) ile fark warnings'e yazılır, hata değil.
    assert budget["warnings"]
    assert any("mass.empty_kg" in w and "farklı" in w for w in budget["warnings"])
    _assert_positive_definite(budget["inertia"])
    _assert_positive_definite(budget["inertia_slug_ft2"])
    assert budget["cg_x_m"] == pytest.approx(_weighted_x(budget["components"]), abs=1e-6)

    # Islak alan: kanat (2×51.1) + gövde (> 0) + kuyruk yok.
    wetted = mb.wetted_area(definition)
    assert wetted == pytest.approx(budget["wetted_area_m2"])
    assert wetted > 2.0 * 51.1
    fuselage_wetted = wetted - 2.0 * 51.1
    assert fuselage_wetted == pytest.approx(22.8, abs=0.5)  # bölüm entegrasyonu


@pytest.mark.sim
def test_flying_wing_without_mass_balance_uses_formula_and_residual() -> None:
    """mass_balance yokken wing_kg_m2 formülü (40–150) ve artık sabit sistemler."""
    definition = _flying_wing_definition()
    definition.pop("mass_balance")
    budget = mb.estimate_mass_budget(definition)
    assert 40.0 <= budget["wing_kg_m2"] <= 150.0
    assert budget["wing_kg_m2"] != pytest.approx(90.0)
    assert budget["empty_kg"] == pytest.approx(7500.0)  # artık = tanımdaki boş kütle
    names = {c["name"] for c in budget["components"]}
    assert "avionics" not in names and "battery" not in names
    assert {"wing", "fuselage", "pusher_0", "fixed_systems"} <= names
    assert 0.2 <= budget["cg_fraction"] <= 0.35  # uçan kanat: makul CG
    _assert_positive_definite(budget["inertia"])
    assert budget["warnings"] == []
    wing = next(c for c in budget["components"] if c["name"] == "wing")
    assert wing["mass_kg"] == pytest.approx(budget["wing_kg_m2"] * 51.1, rel=1e-9)


@pytest.mark.sim
def test_mass_balance_block_keys_values_and_items() -> None:
    """mass_balance_block: anahtarlar, bütçeyle tutarlılık, motor+payload items."""
    definition = _flying_wing_definition()
    block = mb.mass_balance_block(definition, payload_kg=500.0)
    assert set(block) == _BLOCK_KEYS
    assert isinstance(block["cg_fraction"], float)
    assert 0.0 <= block["cg_fraction"] <= 1.0
    for key in ("ixx_slug_ft2", "iyy_slug_ft2", "izz_slug_ft2"):
        assert isinstance(block[key], float) and math.isfinite(block[key])
        assert block[key] > 0.0
    assert isinstance(block["ixz_slug_ft2"], float) and math.isfinite(block["ixz_slug_ft2"])
    assert abs(block["ixz_slug_ft2"]) < math.sqrt(
        block["ixx_slug_ft2"] * block["izz_slug_ft2"]
    )
    assert isinstance(block["items"], list) and len(block["items"]) == 2
    names = [item["name"] for item in block["items"]]
    assert "pusher_0" in names and "payload" in names
    for item in block["items"]:
        assert set(item) == _ITEM_KEYS
        assert isinstance(item["name"], str) and item["name"]
        assert all(
            math.isfinite(item[key]) for key in ("mass_kg", "x_m", "y_m", "z_m")
        )
        assert item["mass_kg"] >= 0.0
    payload_item = next(item for item in block["items"] if item["name"] == "payload")
    assert payload_item["mass_kg"] == pytest.approx(500.0)
    # Bütçeyle birebir tutarlı.
    budget = mb.estimate_mass_budget(definition, payload_kg=500.0)
    assert block["cg_fraction"] == pytest.approx(budget["cg_fraction"])
    for block_key, inertia_key in (
        ("ixx_slug_ft2", "ixx"),
        ("iyy_slug_ft2", "iyy"),
        ("izz_slug_ft2", "izz"),
        ("ixz_slug_ft2", "ixz"),
    ):
        assert block[block_key] == pytest.approx(budget["inertia_slug_ft2"][inertia_key])
    json.dumps(block)  # JSON serileştirilebilir
    # payload_kg=0 → yalnız motor item'ı; block deterministik.
    block_zero = mb.mass_balance_block(definition)
    assert [item["name"] for item in block_zero["items"]] == ["pusher_0"]
    assert block_zero == mb.mass_balance_block(definition)


@pytest.mark.sim
def test_span_increase_monotonic_wing_mass_and_inertia() -> None:
    """Span 10→14→18 m: kanat kütlesi, kg/m² ve Ixx/Iyy/Izz kesin artar."""
    rows = []
    for span in (10.0, 14.0, 18.0):
        budget = mb.estimate_mass_budget(_span_definition(span))
        wing = next(c for c in budget["components"] if c["name"] == "wing")
        rows.append(
            {
                "span": span,
                "wing_mass": wing["mass_kg"],
                "wing_kg_m2": budget["wing_kg_m2"],
                "ixx": budget["inertia"]["ixx"],
                "iyy": budget["inertia"]["iyy"],
                "izz": budget["inertia"]["izz"],
            }
        )
    for smaller, larger in pairwise(rows):
        assert larger["wing_mass"] > smaller["wing_mass"]
        assert larger["wing_kg_m2"] > smaller["wing_kg_m2"]
        assert larger["ixx"] > smaller["ixx"]  # roll ataleti kanat açıklığı² ile
        assert larger["iyy"] > smaller["iyy"]  # pitch ataleti (süpürme kolu + motor y)
        assert larger["izz"] > smaller["izz"]  # yaw ataleti
    # 10→18 m uçtan uca: Ixx belirgin şekilde artar (≈ açıklık² oranından az da olsa).
    assert rows[-1]["ixx"] > 2.0 * rows[0]["ixx"]
    assert rows[-1]["wing_mass"] > rows[0]["wing_mass"]


# ------------------------------------------------------------------ payload


@pytest.mark.sim
def test_payload_shifts_cg_and_adds_component() -> None:
    """payload_kg > 0: payload bileşeni eklenir, CG öne kayar, boş kütle değişmez."""
    definition = AircraftDefinition.example()
    empty = mb.estimate_mass_budget(definition)
    loaded = mb.estimate_mass_budget(definition, payload_kg=600.0)
    # XML sözleşmesi (plan §2.4): dönen empty_kg = boş + payload; emptywt = empty_kg − payload.
    assert loaded["empty_kg"] == pytest.approx(empty["empty_kg"] + 600.0)
    assert loaded["mtow_kg"] == pytest.approx(empty["mtow_kg"])
    # Payload hariç boş kütle farkı uyarısı yok (bütçe tanımla aynı).
    assert not any("mass.empty_kg" in w for w in loaded["warnings"])
    assert "payload" not in {c["name"] for c in empty["components"]}
    payload_components = [c for c in loaded["components"] if c["name"] == "payload"]
    assert len(payload_components) == 1
    assert payload_components[0]["mass_kg"] == pytest.approx(600.0)
    assert sum(c["mass_kg"] for c in loaded["components"]) == pytest.approx(loaded["empty_kg"])
    # Payload gövde istasyonunda, CG'nin önünde: cg_x büyür (ileri), cg_fraction düşer.
    assert loaded["cg_x_m"] > empty["cg_x_m"]
    assert loaded["cg_fraction"] < empty["cg_fraction"] - 0.01
    # çift kontrol: cg_fraction = (x_LE,MAC − x_CG)/MAC, x_LE,MAC aynı kalır.
    x_le_empty = empty["cg_x_m"] + empty["cg_fraction"] * empty["mac_m"]
    x_le_loaded = loaded["cg_x_m"] + loaded["cg_fraction"] * loaded["mac_m"]
    assert x_le_loaded == pytest.approx(x_le_empty, abs=1e-9)
    assert loaded["cg_x_m"] == pytest.approx(_weighted_x(loaded["components"]), abs=1e-6)
    _assert_positive_definite(loaded["inertia"])
    # Atalet yeni (öne kayan) CG'ye göre taşınır: Iyy değişir (paralel eksen).
    assert loaded["inertia"]["iyy"] != pytest.approx(empty["inertia"]["iyy"], abs=1.0)

    # MTOW aşımı: uyarı + mtow_kg = empty_kg (boş + payload) ≥ 6400 + 7000.
    overloaded = mb.estimate_mass_budget(definition, payload_kg=7000.0)
    assert overloaded["empty_kg"] == pytest.approx(empty["empty_kg"] + 7000.0)
    assert overloaded["mtow_kg"] >= 13400.0
    assert overloaded["mtow_kg"] == pytest.approx(overloaded["empty_kg"])
    assert any("mtow_kg" in w for w in overloaded["warnings"])


# ------------------------------------------------------------------ mass_balance


@pytest.mark.sim
def test_mass_balance_cg_override_and_given_inertia_warnings() -> None:
    """cg_fraction verilmişse raporlanır, ham bileşenler kalır, fark uyarılır."""
    definition = _span_definition(10.0)
    raw = mb.estimate_mass_budget(definition)
    x_le_mac = raw["cg_x_m"] + raw["cg_fraction"] * raw["mac_m"]
    assert abs(raw["cg_fraction"] - 0.25) > 0.05  # ham CG 0.25'ten belirgin farklı

    adjusted = copy.deepcopy(definition)
    adjusted["mass_balance"] = {
        "cg_fraction": 0.25,
        "ixx_slug_ft2": 1.0,  # hesaplanandan çok farklı → uyarı
        "iyy_slug_ft2": raw["inertia_slug_ft2"]["iyy"],
        "izz_slug_ft2": raw["inertia_slug_ft2"]["izz"],
        "ixz_slug_ft2": raw["inertia_slug_ft2"]["ixz"],
    }
    budget = mb.estimate_mass_budget(adjusted)
    assert budget["cg_fraction"] == pytest.approx(0.25)
    assert budget["cg_x_m"] == pytest.approx(x_le_mac - 0.25 * budget["mac_m"], abs=1e-9)
    assert budget["components"] == raw["components"]  # ham hesap görünür kalır
    assert any("cg_fraction" in w and "raporlandı" in w for w in budget["warnings"])
    assert any("ixx_slug_ft2" in w and "farklı" in w for w in budget["warnings"])
    # Atalet yeni CG'ye paralel eksenle taşındı (x kayması → Iyy/Izz değişir, Ixx aynı).
    _assert_positive_definite(budget["inertia"])
    _assert_positive_definite(budget["inertia_slug_ft2"])
    assert budget["inertia"]["iyy"] > raw["inertia"]["iyy"]  # paralel eksen: +m·Δx²
    assert budget["inertia"]["izz"] > raw["inertia"]["izz"]
    assert budget["inertia"]["iyy"] == pytest.approx(
        raw["inertia"]["iyy"]
        + raw["empty_kg"] * (raw["cg_x_m"] - budget["cg_x_m"]) ** 2,
        rel=1e-9,
    )
    assert budget["inertia"]["ixx"] == pytest.approx(raw["inertia"]["ixx"], rel=1e-9)


@pytest.mark.sim
def test_empty_mass_mismatch_and_underdeclared_warnings() -> None:
    """Açık sabit sistemler bütçeyi bağımsız kılar; fark ve aşım uyarılır."""
    explicit = _span_definition(12.0)
    explicit["mass_balance"] = {"fixed_systems_kg": 1500.0}
    budget = mb.estimate_mass_budget(explicit)
    assert any("mass.empty_kg" in w and "farklı" in w for w in budget["warnings"])
    assert abs(budget["empty_kg"] - explicit["mass"]["empty_kg"]) > 10.0
    # Boş kütle + sabit sistemler bileşen toplamına eşit.
    assert sum(c["mass_kg"] for c in budget["components"]) == pytest.approx(budget["empty_kg"])
    fixed = next(c for c in budget["components"] if c["name"] == "fixed_systems")
    assert fixed["mass_kg"] == pytest.approx(1500.0)

    under = _span_definition(12.0)
    under["mass"] = {"empty_kg": 1000.0, "mtow_kg": 2000.0}
    under_budget = mb.estimate_mass_budget(under)
    assert under_budget["empty_kg"] > 1000.0  # asgari sabit sistem payı eklendi
    assert any("aşıyor" in w for w in under_budget["warnings"])
    assert any("farklı" in w for w in under_budget["warnings"])
    assert under_budget["mtow_kg"] >= under_budget["empty_kg"]


# ------------------------------------------------------------------ AeroSandbox kanıtı


@pytest.mark.sim
def test_aerosandbox_mass_properties_really_called(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sayaçlı sarmalayıcı: MassProperties, __add__, prism ve ellipsoid çağrıldı."""
    api = mb._asb_mass_api()
    real_mass_properties = api.MassProperties
    calls = {"MassProperties": 0, "prism": 0, "ellipsoid": 0, "add": 0}

    def counting_mass_properties(*args, **kwargs):
        calls["MassProperties"] += 1
        return real_mass_properties(*args, **kwargs)

    original_add = real_mass_properties.__add__

    def counting_add(self, other):
        calls["add"] += 1
        return original_add(self, other)

    def counting_prism(*args, **kwargs):
        calls["prism"] += 1
        return api.prism(*args, **kwargs)

    def counting_ellipsoid(*args, **kwargs):
        calls["ellipsoid"] += 1
        return api.ellipsoid(*args, **kwargs)

    wrapped = mb._AsbMassApi(
        MassProperties=counting_mass_properties,
        prism=counting_prism,
        ellipsoid=counting_ellipsoid,
    )
    monkeypatch.setattr(real_mass_properties, "__add__", counting_add)
    monkeypatch.setattr(mb, "_asb_mass_api", lambda: wrapped)

    budget = mb.estimate_mass_budget(_flying_wing_definition())
    assert calls["MassProperties"] > 0
    assert calls["prism"] > 0  # kanat şeritleri (+ yüzeyler)
    assert calls["ellipsoid"] > 0  # gövde
    assert calls["add"] > 0  # MassProperties.__add__ / paralel eksen
    method = budget["method"]
    assert "MassProperties" in method
    assert "mass_properties_of_rectangular_prism" in method
    assert "mass_properties_of_ellipsoid" in method
    assert "aerosandbox" in method.lower()
    assert budget["ok"] is True
    _assert_positive_definite(budget["inertia"])

    # Örnek (legacy) da aynı API'yi kullanır: gövde ellipsoid + kanat şeritleri.
    calls_before = dict(calls)
    mb.estimate_mass_budget(AircraftDefinition.example())
    assert calls["ellipsoid"] > calls_before["ellipsoid"]
    assert calls["prism"] > calls_before["prism"]


@pytest.mark.sim
def test_wing_strip_mass_properties_conserves_mass() -> None:
    """Kanat şerit entegrasyonu toplam kanat kütlesini korur (çift sayım yok)."""
    api = mb._asb_mass_api()
    stations = [(0.0, 4.0, 0.0, 0.0), (5.0, 2.0, -3.0, 0.2)]
    mp = mb._wing_mass_properties(api, 1000.0, stations, 0.12)
    assert float(mp.mass) == pytest.approx(1000.0, rel=1e-9)
    assert abs(float(mp.y_cg)) < 1e-9
    assert float(mp.Ixx) > 0.0
    assert float(mp.Iyy) > 0.0
    assert float(mp.Izz) > 0.0
    # İki kat kütle → iki kat atalet (doğrusallık).
    doubled = mb._wing_mass_properties(api, 2000.0, stations, 0.12)
    assert float(doubled.Ixx) == pytest.approx(2.0 * float(mp.Ixx), rel=1e-9)
    assert float(doubled.Izz) == pytest.approx(2.0 * float(mp.Izz), rel=1e-9)


# ------------------------------------------------------------------ bozuk girdi


def test_invalid_definitions_raise_value_error() -> None:
    """Bozuk geometri/kütle/motor/planform/mass_balance → açık Türkçe ValueError."""
    base = AircraftDefinition.example().to_dict()
    cases: list[tuple[str, dict]] = []

    def add(label: str, mutate) -> None:
        data = copy.deepcopy(base)
        mutate(data)
        cases.append((label, data))

    add("eksik geometry", lambda d: d.pop("geometry"))
    add("sıfır açıklık", lambda d: d["geometry"].__setitem__("wingspan_m", 0.0))
    add("negatif alan", lambda d: d["geometry"].__setitem__("wing_area_m2", -1.0))
    add("nan alan", lambda d: d["geometry"].__setitem__("wing_area_m2", float("nan")))
    add("bool açıklık", lambda d: d["geometry"].__setitem__("wingspan_m", True))
    add("cg_fraction > 1", lambda d: d["geometry"].__setitem__("cg_fraction", 1.2))
    add("empty > mtow", lambda d: d.__setitem__("mass", {"empty_kg": 13000.0, "mtow_kg": 12000.0}))
    add("sıfır boş kütle", lambda d: d["mass"].__setitem__("empty_kg", 0.0))
    add("motor sayısı 0", lambda d: d["engine"].__setitem__("count", 0))
    add("bilinmeyen motor türü", lambda d: d["engine"].__setitem__("type", "nuclear"))
    add("negatif itki", lambda d: d["engine"].__setitem__("max_thrust_n", -5.0))
    add("tek istasyon", lambda d: d.__setitem__(
        "planform", {"stations": [{"y_frac": 0.0, "chord_m": 2.0}]}
    ))
    add("sıfır kord", lambda d: d.__setitem__(
        "planform",
        {
            "stations": [
                {"y_frac": 0.0, "chord_m": 0.0},
                {"y_frac": 1.0, "chord_m": 1.0},
            ]
        },
    ))
    add("bilinmeyen airfoil türü", lambda d: d.__setitem__(
        "planform",
        {
            "stations": [
                {"y_frac": 0.0, "chord_m": 2.0, "airfoil": {"kind": "naca5"}},
                {"y_frac": 1.0, "chord_m": 1.0},
            ]
        },
    ))
    add("tek gövde kesiti", lambda d: d.__setitem__(
        "fuselage", {"sections": [{"x_frac": 0.0, "width_m": 1.0, "height_m": 1.0}]}
    ))
    add("negatif item kütlesi", lambda d: d.__setitem__(
        "mass_balance",
        {"items": [{"name": "x", "mass_kg": -1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
    ))
    add("eksik item alanı", lambda d: d.__setitem__(
        "mass_balance", {"items": [{"name": "x", "mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0}]}
    ))
    add("boş item adı", lambda d: d.__setitem__(
        "mass_balance",
        {"items": [{"name": "", "mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
    ))
    add("cg_fraction > 1 (mass_balance)", lambda d: d.__setitem__(
        "mass_balance", {"cg_fraction": 1.5}
    ))
    add("wing_kg_m2 = 0", lambda d: d.__setitem__("mass_balance", {"wing_kg_m2": 0.0}))
    add("negatif fixed_systems", lambda d: d.__setitem__(
        "mass_balance", {"fixed_systems_kg": -10.0}
    ))
    add("geçersiz morph_genes", lambda d: d.__setitem__("morph_genes", {"thickness": 0.5}))
    add("planform sözlük değil", lambda d: d.__setitem__("planform", ["stations"]))
    add("ixx_slug_ft2 negatif", lambda d: d.__setitem__(
        "mass_balance", {"ixx_slug_ft2": -1.0}
    ))

    for label, data in cases:
        with pytest.raises(ValueError, match=r"."):
            mb.estimate_mass_budget(data)
        with pytest.raises(ValueError):
            mb.mass_balance_block(data)
        with pytest.raises(ValueError):
            mb.wetted_area(data)
        assert label  # etiket kullanımı

    with pytest.raises(ValueError):
        mb.estimate_mass_budget("bu bir tanım değil")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        mb.estimate_mass_budget(base, payload_kg=-1.0)
    with pytest.raises(ValueError):
        mb.estimate_mass_budget(base, payload_kg=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        mb.estimate_mass_budget(base, payload_kg=float("nan"))


# ------------------------------------------------------------------ örnek v1.2


@pytest.mark.sim
def test_v120_contract_sample_if_present() -> None:
    """Sözleşme v1.2 örnek JSON'u (varsa) bütçeden geçer: override CG + wing_kg_m2."""
    path = Path(__file__).resolve().parent / "data" / "aircraft_def_v120_sample.json"
    if not path.exists():  # pragma: no cover — CONTRACTS ajanı örneği eklemediyse
        pytest.skip("tests/data/aircraft_def_v120_sample.json yok")
    definition = json.loads(path.read_text(encoding="utf-8"))
    snapshot = copy.deepcopy(definition)
    budget = mb.estimate_mass_budget(definition)
    assert definition == snapshot
    assert set(budget) == _BUDGET_KEYS
    assert budget["ok"] is True
    assert budget["cg_fraction"] == pytest.approx(0.25)  # mass_balance.cg_fraction
    assert budget["wing_kg_m2"] == pytest.approx(48.0)  # mass_balance.wing_kg_m2
    assert budget["empty_kg"] > 0.0
    assert budget["wetted_area_m2"] > 0.0
    _assert_positive_definite(budget["inertia"])
    _assert_positive_definite(budget["inertia_slug_ft2"])
    block = mb.mass_balance_block(definition)
    assert set(block) == _BLOCK_KEYS
    assert block["cg_fraction"] == pytest.approx(budget["cg_fraction"])
