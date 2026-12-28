"""W11-SCREEN testleri — ``airframe/screening.py::screen_definition``.

Kapsam (``docs/w11_plan.md`` §2.5 + §5):

* Geçerli konvansiyonel tanım (``AircraftDefinition.example()``, v1.1 fallback
  + sözlük girdisi) → ``ok=True``, ``reasons=[]``, tüm ``checks.*.ok=True``,
  metrikler dolu, ``timing_s > 0``, JSON temiz (NaN/Inf yok).
* Geçerli v2 uçan kanat (elevon, sweep 42°, SM ≈ +0.027 ≥ 0.02) → ``ok=True``
  ve rudder muafiyeti ``checks.control.yaw == {"ok": True, "waived": True,
  "reason": "yaw yüzeyi yok (tailless)"}``.
* Geçerli V-kuyruk (ruddervator) → yaw kontrolü muaf değil ve geçer.
* Ret vakaları (her biri ilgili neden kodunu içerir): negatif statik marj
  (CG geride, küçük kuyruk), limit kutusu ihlali (``wingspan_m=25``), özel
  ``box=`` ile ihlal, düşük itki/ağırlık (``max_thrust_n=2000``), aşırı kanat
  yüklemesi (``mtow_kg=60000``), yetersiz elevator otoritesi
  (``deflection_max_deg=2`` elevon), şema dışı (``topology.layout="biplane"``,
  eksik zorunlu alan, bozuk v1.2 blokları).
* Canard işaret testi: ``dCL/dδe < 0`` ve ``dCm/dδe < 0`` olan gerçek canard
  tanımında elevator otoritesi **mutlak değerle** geçer (işaretsiz hesap
  negatif çıkardı); aynı tanım statik marjdan ret alır.
* Determinizm (iki çağrı ``timing_s`` hariç eşit), girdi mutasyonu yok,
  yaklaşma hızı fallback'inin (60 m/s) neden değil ``detail`` notu olduğu,
  mod formüllerinin sayısal doğruluğu ve sıfır/negatif ayırıcıda NaN/Inf
  üretmeden ``modes:hesaplanamadı`` reddi (birim testler, aero çağrısı yok).

Tüm dosya ``@pytest.mark.sim`` işaretlidir (gerçek AeroSandbox/AeroBuildup);
tanımlar modül kapsamlı fixture'larda bir kez ekrana sokulur (aero önbellekli).
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

import pytest

from airframe import kulfan as kf
from airframe import screening as sc
from airframe.definition import AircraftDefinition
from airframe.limit_box import LimitBox

#: AeroSandbox kurulu değilse (``[dev]`` ortamı) koleksiyon kırılmaz; testler
#: ``skipif`` ile atlanır. Kuruluyken tüm testler aynı koşar (``airframe``
#: modülleri asb'yi tembel import eder).
try:
    import aerosandbox as _aerosandbox
except ImportError:  # pragma: no cover - aerosandbox kurulu değil
    _aerosandbox = None  # type: ignore[assignment]

pytestmark = [
    pytest.mark.sim,
    pytest.mark.skipif(
        _aerosandbox is None, reason="aerosandbox kurulu değil: pip install '.[sim]'"
    ),
]

CHECK_NAMES: tuple[str, ...] = (
    "schema", "limits", "mass", "aero", "stability", "control", "modes",
)
METRIC_KEYS: tuple[str, ...] = (
    "layout", "mixer", "static_margin", "alpha_trim_deg", "delta_e_trim_deg",
    "cl_trim", "cl_approach", "ld_trim", "cl_max", "roll_rate_dps",
    "yaw_authority", "elevator_authority", "empty_kg", "wing_loading_kg_m2",
    "thrust_to_weight", "modes",
)
MODE_KEYS: dict[str, set[str]] = {
    "short_period": {"wn", "zeta"},
    "phugoid": {"wn", "zeta"},
    "dutch_roll": {"wn", "zeta"},
    "spiral": {"t2_s"},
}


# =============================================================================
# Tanım kurucuları (airframe/families.py'ye bağımlı değil; kendi tanımlarımız)
# =============================================================================


def _flying_wing_definition(
    *,
    sweep_deg: float = 42.0,
    deflection_max_deg: float = 20.0,
) -> dict[str, Any]:
    """v2 uçan kanat tanımı (test_w11_aero_model'deki tanımın sweep ayarlı hâli).

    ``tests/test_w11_aero_model.py`` tarifi: b=13 m, S=21 m², taper 0.6,
    twist −3°, kamber 0.02, cg_fraction 0.25, tailless, iki elevon, Kulfan uç
    profili. 40° sweep'te AeroBuildup statik marjı +0.0177 (< 0.02) kalır;
    sweep 42° (kutu üst sınırı 45° içinde) SM'yi +0.0266'ya çıkarır → ekran
    ``ok=True``. ``deflection_max_deg=2`` + sweep 40° ret vakası için kullanılır.
    """
    span, area = 13.0, 21.0
    taper, twist_tip = 0.6, -3.0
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
        "aircraft_id": "fw_w11_screen_test",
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
                "deflection_max_deg": deflection_max_deg,
                "mix": {"elevator": 1.0, "aileron": 1.0},
            },
            {
                "name": "elevon_right", "kind": "elevon", "surface": "wing", "side": "right",
                "span_frac": [0.55, 0.95], "chord_frac": [0.72, 0.98],
                "deflection_max_deg": deflection_max_deg,
                "mix": {"elevator": 1.0, "aileron": -1.0},
            },
        ],
    }


def _vtail_definition() -> dict[str, Any]:
    """V-kuyruk (ruddervator): test_w11_aero_model'deki 12 m² eğik fin tanımı."""
    data = AircraftDefinition.example().to_dict()
    data["aircraft_id"] = "vtail_w11_screen_test"
    data["topology"] = {"layout": "v_tail"}
    data["tails"] = {
        "kind": "v_tail", "hstab_area_m2": 6.0, "vstab_area_m2": 6.0, "span_m": 7.0,
        "arm_m": 4.8, "fin_cant_deg": 45.0, "taper": 0.42, "thickness_ratio": 0.09,
    }
    return data


def _canard_definition() -> dict[str, Any]:
    """Canard tanımı (test_w11_aero_model): dCm/dδe < 0, dCL/dδe < 0, SM < 0."""
    data = AircraftDefinition.example().to_dict()
    data["aircraft_id"] = "canard_w11_screen_test"
    data["geometry"]["cg_fraction"] = 0.0
    data["topology"] = {"layout": "canard"}
    data["tails"] = {
        "kind": "canard", "canard_area_m2": 2.0, "vstab_area_m2": 5.5, "span_m": 3.8,
        "sweep_deg": 5.0, "taper": 0.5, "thickness_ratio": 0.09,
    }
    return data


def _assert_json_clean(result: dict[str, Any]) -> None:
    """Sonuçta NaN/Inf yok: ``json.dumps(..., allow_nan=False)`` geçmeli."""
    json.dumps(result, allow_nan=False)


def _without_timing(result: dict[str, Any]) -> dict[str, Any]:
    """``timing_s`` hariç sözlük kopyası (determinizm karşılaştırması)."""
    return {key: value for key, value in result.items() if key != "timing_s"}


# =============================================================================
# Modül kapsamlı fixture'lar (her tanım bir kez ekrana girer)
# =============================================================================


@pytest.fixture(scope="module")
def example_screen() -> dict[str, Any]:
    return sc.screen_definition(AircraftDefinition.example())


@pytest.fixture(scope="module")
def fw_screen() -> dict[str, Any]:
    return sc.screen_definition(_flying_wing_definition(sweep_deg=42.0))


@pytest.fixture(scope="module")
def vtail_screen() -> dict[str, Any]:
    return sc.screen_definition(_vtail_definition())


@pytest.fixture(scope="module")
def canard_screen() -> dict[str, Any]:
    return sc.screen_definition(_canard_definition())


@pytest.fixture(scope="module")
def negative_static_margin_screen() -> dict[str, Any]:
    """CG geride (cg_fraction=0.40) + küçük kuyruk → statik marj negatif.

    Limit kutusu içindedir (cg 0.40 sınırda, tail_volume_ratio 0.3); trim
    yakınsar, elevator otoritesi yeterlidir — ret yalnız kararlılık/modlardan.
    """
    data = AircraftDefinition.example().to_dict()
    data["geometry"]["cg_fraction"] = 0.40
    data["geometry"]["tail_volume_ratio"] = 0.3
    data["tails"] = {
        "kind": "conventional", "hstab_area_m2": 1.5, "vstab_area_m2": 5.5,
        "span_m": 3.0, "arm_m": 4.0,
    }
    return sc.screen_definition(data)


@pytest.fixture(scope="module")
def limit_violation_screen() -> dict[str, Any]:
    data = AircraftDefinition.example().to_dict()
    data["geometry"]["wingspan_m"] = 25.0
    return sc.screen_definition(data)


@pytest.fixture(scope="module")
def low_thrust_screen() -> dict[str, Any]:
    data = AircraftDefinition.example().to_dict()
    data["engine"]["max_thrust_n"] = 2000.0
    return sc.screen_definition(data)


@pytest.fixture(scope="module")
def high_wing_loading_screen() -> dict[str, Any]:
    data = AircraftDefinition.example().to_dict()
    data["mass"]["mtow_kg"] = 60000.0
    return sc.screen_definition(data)


@pytest.fixture(scope="module")
def elevon_authority_screen() -> dict[str, Any]:
    """40° sweep uçan kanat + elevon deflection_max_deg=2 → otorite 0.0494 < 0.05."""
    return sc.screen_definition(
        _flying_wing_definition(sweep_deg=40.0, deflection_max_deg=2.0)
    )


@pytest.fixture(scope="module")
def biplane_screen() -> dict[str, Any]:
    data = AircraftDefinition.example().to_dict()
    data["topology"] = {"layout": "biplane"}
    return sc.screen_definition(data)


# =============================================================================
# 1) Geçerli tanımlar
# =============================================================================


def test_conventional_example_passes(example_screen: dict[str, Any]) -> None:
    """``AircraftDefinition.example()`` (v1.1 fallback): tüm kontroller yeşil."""
    r = example_screen
    for key in ("ok", "reasons", "checks", "metrics", "timing_s", "summary"):
        assert key in r, f"sözleşme anahtarı eksik: {key}"
    assert r["ok"] is True
    assert r["reasons"] == []
    for name in CHECK_NAMES:
        assert name in r["checks"]
        assert r["checks"][name]["ok"] is True, f"kontrol geçmedi: {name}"
    assert r["checks"]["control"]["yaw"]["waived"] is False
    assert r["checks"]["aero"]["trim_converged"] is True

    metrics = r["metrics"]
    for key in METRIC_KEYS:
        assert key in metrics, f"metrik eksik: {key}"
    assert metrics["layout"] == "conventional"
    assert metrics["mixer"] == "conventional"
    for key in METRIC_KEYS:
        if key in ("layout", "mixer", "modes"):
            continue
        assert isinstance(metrics[key], float) and math.isfinite(metrics[key]), key
    modes = metrics["modes"]
    for mode, keys in MODE_KEYS.items():
        assert keys <= set(modes[mode]), f"mod anahtarı eksik: {mode}"
        for key in keys:
            value = modes[mode][key]
            assert isinstance(value, float) and math.isfinite(value), f"{mode}.{key}"
    # Eşikler ve fiziksel beklentiler
    assert sc.MIN_STATIC_MARGIN <= metrics["static_margin"] <= sc.MAX_STATIC_MARGIN
    assert metrics["ld_trim"] >= sc.MIN_LD_TRIM
    assert metrics["elevator_authority"] >= sc.MIN_ELEVATOR_AUTHORITY
    assert metrics["roll_rate_dps"] >= sc.MIN_ROLL_RATE_DPS
    assert metrics["yaw_authority"] >= sc.MIN_YAW_AUTHORITY
    assert modes["short_period"]["wn"] >= sc.MIN_SP_WN_RAD_S
    assert modes["short_period"]["zeta"] >= sc.MIN_SP_ZETA
    assert modes["phugoid"]["zeta"] >= sc.MIN_PHUGOID_ZETA
    assert modes["dutch_roll"]["zeta"] >= sc.MIN_DUTCH_ROLL_ZETA
    assert modes["spiral"]["t2_s"] <= sc.MAX_SPIRAL_T2_S
    assert r["timing_s"] > 0.0
    assert r["summary"].startswith("GEÇTİ:")
    assert "\n" not in r["summary"]
    _assert_json_clean(r)


def test_example_dict_input_determinism_and_no_mutation(
    example_screen: dict[str, Any],
) -> None:
    """Sözlük girdisi: mutasyon yok; iki çağrı ``timing_s`` hariç eşit."""
    data = AircraftDefinition.example().to_dict()
    snapshot = copy.deepcopy(data)
    first = sc.screen_definition(data)
    second = sc.screen_definition(copy.deepcopy(data))
    assert data == snapshot, "screen_definition girdi sözlüğünü mutasyona uğrattı"
    assert first["ok"] is True
    assert first["timing_s"] > 0.0
    assert second["timing_s"] > 0.0
    assert _without_timing(first) == _without_timing(second)
    # AircraftDefinition nesnesi ile sözlük girdisi aynı sonucu vermeli
    assert _without_timing(first) == _without_timing(example_screen)
    _assert_json_clean(first)


def test_flying_wing_passes_with_waived_rudder(fw_screen: dict[str, Any]) -> None:
    """Geçerli v2 uçan kanat: ok=True, yaw muafiyeti tam sözleşme şeklinde."""
    r = fw_screen
    assert r["ok"] is True, r["reasons"]
    assert r["reasons"] == []
    for name in CHECK_NAMES:
        assert r["checks"][name]["ok"] is True, f"kontrol geçmedi: {name}"
    yaw = r["checks"]["control"]["yaw"]
    assert yaw == {"ok": True, "waived": True, "reason": "yaw yüzeyi yok (tailless)"}
    metrics = r["metrics"]
    assert metrics["layout"] == "flying_wing"
    assert metrics["mixer"] == "tailless_elevon"
    assert metrics["static_margin"] >= sc.MIN_STATIC_MARGIN
    assert metrics["static_margin"] <= sc.MAX_STATIC_MARGIN
    assert metrics["yaw_authority"] == 0.0
    assert metrics["elevator_authority"] >= sc.MIN_ELEVATOR_AUTHORITY
    assert metrics["roll_rate_dps"] >= sc.MIN_ROLL_RATE_DPS
    assert r["checks"]["control"]["elevator"]["available"] is True
    assert r["checks"]["control"]["elevator"]["delta_max_deg"] == 20.0
    for mode, keys in MODE_KEYS.items():
        for key in keys:
            value = metrics["modes"][mode][key]
            assert isinstance(value, float) and math.isfinite(value), f"{mode}.{key}"
    assert metrics["modes"]["spiral"]["t2_s"] <= sc.MAX_SPIRAL_T2_S
    assert r["timing_s"] > 0.0
    assert r["summary"].startswith("GEÇTİ:")
    _assert_json_clean(r)


def test_vtail_passes_with_active_rudder(vtail_screen: dict[str, Any]) -> None:
    """V-kuyruk: ruddervator ile yaw kontrolü muaf değil ve otorite yeterli."""
    r = vtail_screen
    assert r["ok"] is True, r["reasons"]
    assert r["reasons"] == []
    for name in CHECK_NAMES:
        assert r["checks"][name]["ok"] is True, name
    yaw = r["checks"]["control"]["yaw"]
    assert yaw["waived"] is False
    assert yaw["ok"] is True
    assert yaw["dCn_ddelta_deg"] > 0.0
    assert yaw["authority"] >= sc.MIN_YAW_AUTHORITY
    assert r["metrics"]["layout"] == "v_tail"
    assert r["metrics"]["mixer"] == "ruddervator"
    assert r["metrics"]["yaw_authority"] >= sc.MIN_YAW_AUTHORITY
    _assert_json_clean(r)


# =============================================================================
# 2) Ret vakaları
# =============================================================================


def test_reject_negative_static_margin(
    negative_static_margin_screen: dict[str, Any],
) -> None:
    """CG geride + küçük kuyruk: statik marj negatif (kutu içi, yalnız kararlılık/mod)."""
    r = negative_static_margin_screen
    assert r["ok"] is False
    assert any(
        reason.startswith("static_margin:") and "<0.02" in reason for reason in r["reasons"]
    ), r["reasons"]
    assert any(reason.startswith("cma:") for reason in r["reasons"])
    assert r["checks"]["stability"]["ok"] is False
    assert r["checks"]["limits"]["ok"] is True, "varyant limit kutusu içinde olmalı"
    assert not any(reason.startswith("limits:") for reason in r["reasons"])
    assert r["checks"]["aero"]["ok"] is True
    assert r["checks"]["control"]["ok"] is True
    assert r["metrics"]["static_margin"] < sc.MIN_STATIC_MARGIN
    # Cma > 0 → kısa periyot ωn² negatif: NaN değil None + hesaplanamadı nedeni
    assert "modes:hesaplanamadı:short_period" in r["reasons"]
    assert r["metrics"]["modes"]["short_period"]["wn"] is None
    assert r["metrics"]["modes"]["short_period"]["zeta"] is None
    assert r["summary"].startswith("RET:")
    assert "static_margin" in r["summary"]
    _assert_json_clean(r)


def test_reject_limit_box_violation(limit_violation_screen: dict[str, Any]) -> None:
    """``geometry.wingspan_m=25.0``: limit kutusu ihlali neden koduyla ret."""
    r = limit_violation_screen
    assert r["ok"] is False
    limit_reasons = [reason for reason in r["reasons"] if reason.startswith("limits:")]
    assert limit_reasons, r["reasons"]
    assert any(
        "geometry.wingspan_m=25.0" in reason and "dışında" in reason
        for reason in limit_reasons
    ), limit_reasons
    assert r["checks"]["limits"]["ok"] is False
    assert r["checks"]["schema"]["ok"] is True
    assert r["summary"].startswith("RET: limits:")
    _assert_json_clean(r)


def test_custom_box_creates_limit_violation(example_screen: dict[str, Any]) -> None:
    """Varsayılan kutuda geçen tanım, özel ``box=`` ile sınır ihlali üretir."""
    data = AircraftDefinition.example().to_dict()
    custom = sc.screen_definition(data, box=LimitBox(wingspan_m=(10.0, 20.0)))
    assert example_screen["ok"] is True
    assert custom["ok"] is False
    assert custom["checks"]["limits"]["ok"] is False
    assert custom["checks"]["limits"]["box"] == "custom"
    assert any(
        reason.startswith("limits:") and "geometry.wingspan_m=9.96" in reason
        and "[10.0, 20.0]" in reason
        for reason in custom["reasons"]
    ), custom["reasons"]
    # Yalnız limit kutusu değişti; diğer kontroller yeşil kalır (aero önbellekli)
    for name in ("schema", "mass", "aero", "stability", "control", "modes"):
        assert custom["checks"][name]["ok"] is True, name
    assert len(custom["reasons"]) == 1
    _assert_json_clean(custom)


def test_reject_low_thrust_to_weight(low_thrust_screen: dict[str, Any]) -> None:
    """``max_thrust_n=2000``: itki/ağırlık 0.034 < 0.18 → yalnız kütle/itki reddi."""
    r = low_thrust_screen
    assert r["ok"] is False
    assert any(
        reason.startswith("thrust_to_weight:") and "<0.18" in reason
        for reason in r["reasons"]
    ), r["reasons"]
    assert len(r["reasons"]) == 1
    assert r["checks"]["mass"]["ok"] is False
    assert r["metrics"]["thrust_to_weight"] < sc.MIN_THRUST_TO_WEIGHT
    assert r["checks"]["aero"]["ok"] is True
    assert r["checks"]["stability"]["ok"] is True
    assert r["checks"]["control"]["ok"] is True
    assert r["checks"]["modes"]["ok"] is True
    _assert_json_clean(r)


def test_reject_excessive_wing_loading(high_wing_loading_screen: dict[str, Any]) -> None:
    """``mtow_kg=60000``: kanat yüklemesi 2152.9 kg/m² > 650 → ret."""
    r = high_wing_loading_screen
    assert r["ok"] is False
    assert any(
        reason.startswith("wing_loading:") and ">650" in reason for reason in r["reasons"]
    ), r["reasons"]
    assert len(r["reasons"]) == 1
    assert r["checks"]["mass"]["ok"] is False
    assert r["metrics"]["wing_loading_kg_m2"] > sc.MAX_WING_LOADING_KG_M2
    assert r["metrics"]["thrust_to_weight"] >= sc.MIN_THRUST_TO_WEIGHT
    assert r["checks"]["aero"]["ok"] is True
    _assert_json_clean(r)


def test_reject_insufficient_elevon_authority(
    elevon_authority_screen: dict[str, Any],
) -> None:
    """Elevon ``deflection_max_deg=2``: |dCm/dδe|·δe_max = 0.0494 < 0.05 → ret."""
    r = elevon_authority_screen
    assert r["ok"] is False
    authority_reasons = [
        reason for reason in r["reasons"] if reason.startswith("elevator_authority:")
    ]
    assert authority_reasons, r["reasons"]
    assert any("<0.05" in reason for reason in authority_reasons)
    elev = r["checks"]["control"]["elevator"]
    assert elev["ok"] is False
    assert elev["available"] is True
    assert elev["delta_max_deg"] == 2.0
    assert elev["authority"] == pytest.approx(abs(elev["dCm_ddelta_deg"]) * 2.0, rel=1e-9)
    assert r["checks"]["control"]["ok"] is False
    assert r["metrics"]["elevator_authority"] < sc.MIN_ELEVATOR_AUTHORITY
    # Uçan kanatta yaw yine de muaf; kütle/aero kontrolleri sağlam
    assert r["checks"]["control"]["yaw"]["waived"] is True
    assert r["checks"]["mass"]["ok"] is True
    assert r["checks"]["aero"]["ok"] is True
    _assert_json_clean(r)


def test_reject_schema_invalid_layout(biplane_screen: dict[str, Any]) -> None:
    """``topology.layout="biplane"``: şema reddi; diğer kontroller atlanır (aero yok)."""
    r = biplane_screen
    assert r["ok"] is False
    assert len(r["reasons"]) == 1
    assert r["reasons"][0].startswith("schema:")
    assert "biplane" in r["reasons"][0]
    assert r["checks"]["schema"]["ok"] is False
    for name in CHECK_NAMES[1:]:
        check = r["checks"][name]
        assert check["ok"] is False
        assert check["skipped"] is True
        assert check["reasons"] == []
    assert r["metrics"]["layout"] is None
    assert r["metrics"]["static_margin"] is None
    assert r["metrics"]["modes"]["spiral"]["t2_s"] is None
    assert r["timing_s"] > 0.0
    assert r["timing_s"] < 0.5  # aero çağrılmadı
    assert r["summary"].startswith("RET: schema:")
    assert "\n" not in r["summary"]
    _assert_json_clean(r)


def test_reject_schema_missing_field_and_bad_type() -> None:
    """Eksik zorunlu alan ve yanlış girdi türü → açık ``schema:`` nedeni (istisna yok)."""
    data = AircraftDefinition.example().to_dict()
    del data["mass"]
    missing = sc.screen_definition(data)
    assert missing["ok"] is False
    assert missing["reasons"][0].startswith("schema:")
    assert "mass" in missing["reasons"][0]
    assert missing["checks"]["schema"]["ok"] is False
    _assert_json_clean(missing)

    wrong_type = sc.screen_definition("aircraft")  # type: ignore[arg-type]
    assert wrong_type["ok"] is False
    assert wrong_type["reasons"][0].startswith("schema:")
    assert "str" in wrong_type["reasons"][0]
    assert wrong_type["checks"]["limits"]["skipped"] is True
    _assert_json_clean(wrong_type)


def test_schema_rejects_invalid_v12_blocks_without_aero() -> None:
    """Bozuk v1.2 blokları (topology/control_surfaces/morphing/mass_balance) şemada elenir."""
    base = AircraftDefinition.example().to_dict()
    cases: list[tuple[str, dict[str, Any], str]] = []

    missing_layout = copy.deepcopy(base)
    missing_layout["topology"] = {}
    cases.append(("topology.layout zorunlu", missing_layout, "topology.layout zorunlu"))

    bad_kind = copy.deepcopy(base)
    bad_kind["control_surfaces"] = [
        {"name": "spoil", "kind": "spoiler", "surface": "wing"}
    ]
    cases.append(("control kind", bad_kind, "control_surfaces[0].kind"))

    bad_deflection = copy.deepcopy(base)
    bad_deflection["control_surfaces"] = [
        {
            "name": "elev", "kind": "elevator", "surface": "htail",
            "deflection_max_deg": 60.0,
        }
    ]
    cases.append(("deflection", bad_deflection, "deflection_max_deg"))

    bad_morph = copy.deepcopy(base)
    bad_morph["morphing"] = {"enabled": True, "axis": "warp", "range_deg": 70.0}
    cases.append(("morphing", bad_morph, "morphing.axis"))

    bad_mass = copy.deepcopy(base)
    bad_mass["mass_balance"] = {"cg_fraction": 1.5, "wing_kg_m2": -3.0}
    cases.append(("mass_balance", bad_mass, "mass_balance.cg_fraction"))

    for label, data, expected in cases:
        snapshot = copy.deepcopy(data)
        result = sc.screen_definition(data)
        assert data == snapshot, f"{label}: girdi mutasyona uğradı"
        assert result["ok"] is False, label
        assert result["checks"]["schema"]["ok"] is False, label
        assert any(
            reason.startswith("schema:") and expected in reason
            for reason in result["reasons"]
        ), f"{label}: {result['reasons']}"
        assert result["checks"]["aero"]["skipped"] is True, label
        assert result["timing_s"] < 0.5, label
        _assert_json_clean(result)


# =============================================================================
# 3) Canard işaret testi — otorite mutlak değerle
# =============================================================================


def test_canard_authority_uses_absolute_value(canard_screen: dict[str, Any]) -> None:
    """Canard: dCm/dδe < 0, dCL/dδe < 0; otorite |dCm/dδe|·δe_max ile geçer."""
    r = canard_screen
    elev = r["checks"]["control"]["elevator"]
    assert elev["available"] is True
    assert elev["dCm_ddelta_deg"] < 0.0, "canard'da burun-aşağı komutu dCm < 0 vermeli"
    assert elev["dCL_ddelta_deg"] < 0.0, "canard TE-up → ön taşıma azalır (dCL < 0)"
    assert elev["ok"] is True
    assert elev["reasons"] == []
    dmax = elev["delta_max_deg"]
    expected = abs(elev["dCm_ddelta_deg"]) * dmax
    assert elev["authority"] == pytest.approx(expected, rel=1e-9)
    assert r["metrics"]["elevator_authority"] == pytest.approx(expected, rel=1e-9)
    assert r["metrics"]["elevator_authority"] >= sc.MIN_ELEVATOR_AUTHORITY
    # İşaretsiz hesap (dCm·δe_max < 0) eşiği geçemezdi → mutlak değer kanıtı
    assert elev["dCm_ddelta_deg"] * dmax < 0.0 < sc.MIN_ELEVATOR_AUTHORITY
    assert r["checks"]["control"]["ok"] is True, r["checks"]["control"]["reasons"]
    # Aynı canard tanımı statik marjdan (ve kutu dışı CG'den) ret alır
    assert r["ok"] is False
    assert any(reason.startswith("static_margin:") for reason in r["reasons"])
    assert r["checks"]["stability"]["ok"] is False
    assert r["metrics"]["static_margin"] < sc.MIN_STATIC_MARGIN
    assert r["checks"]["control"]["aileron"]["ok"] is True
    assert r["checks"]["control"]["yaw"]["ok"] is True
    _assert_json_clean(r)


# =============================================================================
# 4) Birim testler (aero çağrısı yok): referans hız, mod formülleri, sayısal güvenlik
# =============================================================================


def test_reference_speed_formula_and_fallback_note() -> None:
    """Geçersiz ``CL_approach`` → 60 m/s fallback, neden değil ``detail`` notu."""
    notes: list[str] = []
    v = sc._reference_speed(0.40047887629390316, 12000.0, 27.87, notes)
    expected = math.sqrt(2.0 * 12000.0 * sc.G0 / (sc.RHO0_KG_M3 * 27.87 * 0.40047887629390316))
    assert v == pytest.approx(expected, rel=1e-12)
    assert notes == []

    for bad in (None, float("nan"), 0.0, -0.2):
        bad_notes: list[str] = []
        fallback = sc._reference_speed(bad, 12000.0, 27.87, bad_notes)
        assert fallback == sc.FALLBACK_REFERENCE_SPEED_MS
        assert len(bad_notes) == 1
        assert "60.0 m/s varsayıldı" in bad_notes[0]
    assert sc.FALLBACK_REFERENCE_SPEED_MS == 60.0


def test_modes_formulas_with_synthetic_derivatives() -> None:
    """Mod formülleri (docstring §7) sentetik türevlerle sayısal olarak doğrulanır."""
    ref = {
        "area_m2": 21.0, "span_m": 13.0, "mac_m": 1.649,
        "aspect_ratio": 13.0**2 / 21.0,
    }
    inertia = {"ixx": 22628.0, "iyy": 6776.9, "izz": 29285.3, "ixz": 0.0}
    v_ref = 82.0
    q = 0.5 * sc.RHO0_KG_M3 * v_ref * v_ref
    stab = {
        "Cma": -0.10, "Cmq": -6.0, "CL_trim": 0.45, "CD_trim": 0.03, "CD0": 0.006,
        "Cnb": 0.001, "Cnr": -0.002, "Clb": 0.03, "Clr": 0.014, "Clp": -0.5,
        "Cnp": -0.01, "CYb": -0.004,
    }
    metrics, check, reasons = sc._evaluate_modes(
        stab, inertia, ref, mtow_kg=4200.0, v_ref=v_ref
    )
    assert reasons == []
    assert check["ok"] is True
    assert metrics["short_period"]["wn"] == pytest.approx(
        math.sqrt(-(q * 21.0 * 1.649 / 6776.9) * stab["Cma"]), rel=1e-12
    )
    sp_wn = metrics["short_period"]["wn"]
    assert metrics["short_period"]["zeta"] == pytest.approx(
        -(q * 21.0 * 1.649**2 / (2.0 * 6776.9 * v_ref)) * stab["Cmq"] / (2.0 * sp_wn),
        rel=1e-12,
    )
    assert metrics["phugoid"]["wn"] == pytest.approx(math.sqrt(2.0) * sc.G0 / v_ref, rel=1e-12)
    assert metrics["phugoid"]["zeta"] == pytest.approx(
        0.03 / (math.sqrt(2.0) * 0.45), rel=1e-12
    )
    assert metrics["dutch_roll"]["wn"] == pytest.approx(
        math.sqrt((q * 21.0 * 13.0 / 29285.3) * stab["Cnb"]), rel=1e-12
    )
    assert metrics["dutch_roll"]["zeta"] >= 0.0
    assert metrics["spiral"]["t2_s"] is not None and metrics["spiral"]["t2_s"] > 0.0
    _assert_json_clean({"metrics": metrics, "check": check})


def test_modes_numeric_safety_on_zero_and_negative_discriminants() -> None:
    """Sıfır/negatif ayırıcı → NaN/Inf yok, metrik None, ``modes:hesaplanamadı``."""
    ref = {
        "area_m2": 21.0, "span_m": 13.0, "mac_m": 1.649,
        "aspect_ratio": 13.0**2 / 21.0,
    }
    inertia = {"ixx": 22628.0, "iyy": 6776.9, "izz": 29285.3, "ixz": 0.0}
    # Cma > 0 → kısa periyot ωn² < 0; Cnb < 0 → holland roll ωn² < 0;
    # Clb=0, Clr=0 → spiral a0=0 (λ≈0, sıfır ayırıcı).
    stab = {
        "Cma": 0.12, "Cmq": -6.0, "CL_trim": 0.45, "CD_trim": 0.03, "CD0": 0.006,
        "Cnb": -0.01, "Cnr": 0.002, "Clb": 0.0, "Clr": 0.0, "Clp": -0.5,
        "Cnp": -0.01, "CYb": -0.004,
    }
    metrics, check, reasons = sc._evaluate_modes(
        stab, inertia, ref, mtow_kg=4200.0, v_ref=82.0
    )
    assert check["ok"] is False
    assert "modes:hesaplanamadı:short_period" in reasons
    assert "modes:hesaplanamadı:dutch_roll" in reasons
    assert "modes:hesaplanamadı:spiral" in reasons
    assert metrics["short_period"] == {"wn": None, "zeta": None}
    assert metrics["dutch_roll"] == {"wn": None, "zeta": None}
    assert metrics["spiral"]["t2_s"] is None
    # Phugoid bu sentetik veride hesaplanabilir ve geçer
    assert metrics["phugoid"]["wn"] is not None and metrics["phugoid"]["zeta"] is not None
    assert check["short_period"]["reasons"] == ["modes:hesaplanamadı:short_period"]
    _assert_json_clean({"metrics": metrics, "check": check, "reasons": reasons})

    # Atalet eksik (kütle bütçesi başarısız) → yine NaN/Inf yok, hepsi None
    metrics2, check2, reasons2 = sc._evaluate_modes(
        stab, None, ref, mtow_kg=4200.0, v_ref=82.0
    )
    assert check2["ok"] is False
    assert check2["short_period"]["wn"] is None
    assert metrics2["spiral"]["t2_s"] is None
    assert all(reason.startswith("modes:hesaplanamadı:") for reason in reasons2)
    _assert_json_clean({"metrics": metrics2, "check": check2})


def test_modes_threshold_reasons_unit() -> None:
    """Eşik altı modlar değerli neden kodları üretir (kısa periyot, holland roll)."""
    ref = {
        "area_m2": 21.0, "span_m": 13.0, "mac_m": 1.649,
        "aspect_ratio": 13.0**2 / 21.0,
    }
    inertia = {"ixx": 22628.0, "iyy": 6776.9, "izz": 29285.3, "ixz": 0.0}
    stab = {
        # |Cma| küçük → ωn_sp < 0.3; Cmq > 0 → ζ_sp < 0.05
        "Cma": -0.002, "Cmq": 1.0, "CL_trim": 0.45, "CD_trim": 0.03, "CD0": 0.006,
        # Cnr > 0 → holland roll sönümü negatif (ζ_dr < 0)
        "Cnb": 0.0005, "Cnr": 0.01, "Clb": 0.03, "Clr": 0.014, "Clp": -0.5,
        "Cnp": -0.01, "CYb": -0.004,
    }
    metrics, check, reasons = sc._evaluate_modes(
        stab, inertia, ref, mtow_kg=4200.0, v_ref=82.0
    )
    assert check["ok"] is False
    assert any(reason.startswith("modes:short_period_wn:") for reason in reasons), reasons
    assert any(reason.startswith("modes:short_period_zeta:") for reason in reasons), reasons
    assert any(reason.startswith("modes:dutch_roll_zeta:") for reason in reasons), reasons
    assert metrics["short_period"]["wn"] < sc.MIN_SP_WN_RAD_S
    assert metrics["short_period"]["zeta"] < sc.MIN_SP_ZETA
    assert metrics["dutch_roll"]["zeta"] < sc.MIN_DUTCH_ROLL_ZETA
    assert check["dutch_roll"]["stable"] is False
    _assert_json_clean({"metrics": metrics, "check": check})
