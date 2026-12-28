"""W11-FAMILIES testleri — ``airframe/families.py`` aile presetleri (v1.2.0).

Kapsam (``docs/w11_plan.md`` §2.6 + §1 + §5):

* Tüm presetler (8 aile): ``aircraft_def.schema.json`` v1.2.0 doğrulaması
  (``Draft202012Validator``; ``$schema`` + ``x-version``), ``AircraftDefinition``
  kayıpsız tur (``from_dict(...).to_dict() == preset``) ve
  ``validate_limits(DEFAULT_LIMIT_BOX) == []``.
* Birincil aileler (``conventional``, ``flying_wing``, ``v_tail``, ``canard``):
  gerçek ``screen_definition`` ile ``ok=True`` (tek ekran turu, modül kapsamlı
  fixture), metrik makullüğü (SM ≥ 0.03 hedefi, L/D, trim α/δe, roll hızı,
  otorite, modlar) ve ``fcs_mixer.layout_mixer`` türleri
  (conventional / tailless_elevon / ruddervator / canard_elevon).
* Uçan kanat özellikleri: Kulfan CST uç profili, ``tails.kind == "tailless"``,
  ``tail_volume_ratio == 0``, elevon (elevator+aileron ±0.6), gövde bloğu yok;
  canard: ``kind == "canard"`` yüzeyi + aileron + rudder, TE-yukarı elevator
  işaretleri (``dCL/dδe < 0``, ``dCm/dδe < 0`` — önbellekli aero çağrısı);
  V-kuyruk: iki ruddervator (elevator ortak, rudder diferansiyel) + aileronlar.
* ``family_definition``: derin kopya bağımsızlığı, ``aircraft_id`` /
  ``generation`` güncellemesi, bilinmeyen aile hatası; ``next_family``
  deterministik döngüsü tüm aileleri kapsar; ``list_families`` özeti.
* İkincil aileler (``tandem``, ``bwb``, ``boxwing``, ``lifting_body``):
  şema + kutu zorunlu; ekran sözleşmesi ve sonuçları denetlenir (bu modüldeki
  dört ikincil preset de ekranı geçer; ayrıntılı sonuçlar raporda).

Tüm dosya ``@pytest.mark.sim`` işaretlidir (gerçek AeroSandbox/AeroBuildup
``screen_definition`` üzerinden); birincil ve ikincil aileler birer kez
ekrana sokulur, diğer aero çağrıları önbellekten döner.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from airframe import families as fam
from airframe.aero_model import estimate_aircraft_aero
from airframe.definition import AircraftDefinition
from airframe.fcs_mixer import layout_mixer, mixer_kind_for_layout
from airframe.kulfan import kulfan_preset_spec
from airframe.limit_box import DEFAULT_LIMIT_BOX
from airframe.mass_budget import estimate_mass_budget
from airframe.screening import screen_definition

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

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "aircraft_def.schema.json"

PRIMARY_LAYOUTS: tuple[str, ...] = ("conventional", "flying_wing", "v_tail", "canard")
SECONDARY_LAYOUTS: tuple[str, ...] = ("tandem", "bwb", "boxwing", "lifting_body")
ALL_LAYOUTS: tuple[str, ...] = PRIMARY_LAYOUTS + SECONDARY_LAYOUTS

EXPECTED_MIXERS: dict[str, str] = {
    "conventional": "conventional",
    "flying_wing": "tailless_elevon",
    "v_tail": "ruddervator",
    "canard": "canard_elevon",
    "tandem": "conventional",
    "bwb": "tailless_elevon",
    "boxwing": "conventional",
    "lifting_body": "tailless_elevon",
}

CHECK_NAMES: tuple[str, ...] = (
    "schema", "limits", "mass", "aero", "stability", "control", "modes",
)

METRIC_KEYS: tuple[str, ...] = (
    "layout", "mixer", "static_margin", "alpha_trim_deg", "delta_e_trim_deg",
    "cl_trim", "cl_approach", "ld_trim", "cl_max", "roll_rate_dps",
    "yaw_authority", "elevator_authority", "empty_kg", "wing_loading_kg_m2",
    "thrust_to_weight", "modes",
)


# =============================================================================
# Yardımcılar ve modül kapsamlı fixture'lar
# =============================================================================


def _load_schema() -> dict[str, Any]:
    """``aircraft_def.schema.json`` dosyasını UTF-8 olarak okur."""
    with SCHEMA_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    """v1.2.0 şemasını doğrulayan draft 2020-12 doğrulayıcısı."""
    schema = _load_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _assert_schema_valid(
    validator: Draft202012Validator, payload: Any, label: str
) -> None:
    """Örneği şemaya karşı doğrular; hataları okunabilir raporla test kırar."""
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.path))
    if errors:
        lines = [
            f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
        ]
        pytest.fail(f"{label} v1.2.0 şemasına uymuyor:\n" + "\n".join(lines))


def _assert_finite_tree(value: Any, where: str = "value") -> None:
    """İç içe sözlük/listelerdeki tüm sayılar sonlu mu (bool hariç)?"""
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_tree(item, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_tree(item, f"{where}[{index}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        assert math.isfinite(float(value)), f"{where}: sonlu olmayan sayı {value!r}"


@pytest.fixture(scope="module", name="primary_screens")
def primary_screens_fixture() -> dict[str, dict[str, Any]]:
    """Birincil 4 aile için tek ekran turu (``screen_definition``; aero önbellekli)."""
    return {layout: screen_definition(fam.FAMILIES[layout]) for layout in PRIMARY_LAYOUTS}


@pytest.fixture(scope="module", name="secondary_screens")
def secondary_screens_fixture() -> dict[str, dict[str, Any]]:
    """İkincil 4 aile için tek ekran turu (sonuçlar raporda; hedef: geçer)."""
    return {
        layout: screen_definition(fam.FAMILIES[layout]) for layout in SECONDARY_LAYOUTS
    }


# =============================================================================
# 1) Şema v1.2.0, kimlik ve kayıpsız tur (tüm aileler)
# =============================================================================


def test_schema_version_is_1_2_0(validator: Draft202012Validator) -> None:
    """Test edilen sözleşme şeması draft 2020-12 ve ``x-version`` 1.2.0 olmalı."""
    schema = validator.schema
    assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
    assert schema.get("x-version") == "1.2.0"
    assert set(ALL_LAYOUTS) <= set(
        schema["properties"]["topology"]["properties"]["layout"]["enum"]
    )


def test_family_registry_keys_and_order() -> None:
    """``FAMILIES`` ve ``FAMILY_ORDER`` aynı 8 aileyi kapsar; birincil 4 başta."""
    assert tuple(fam.FAMILIES) == fam.FAMILY_ORDER
    assert len(fam.FAMILY_ORDER) == len(set(fam.FAMILY_ORDER)) == 8
    assert fam.FAMILY_ORDER == ALL_LAYOUTS
    assert fam.PRIMARY_FAMILIES == PRIMARY_LAYOUTS
    assert set(fam.SECONDARY_FAMILIES) == set(SECONDARY_LAYOUTS)
    assert set(fam.FAMILIES) == set(ALL_LAYOUTS)


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_preset_schema_valid_and_identity(
    validator: Draft202012Validator, layout: str
) -> None:
    """Her preset v1.2.0 şemasına uyar; topoloji/kimlik/nesil şablon değerleri tutarlı."""
    preset = fam.FAMILIES[layout]
    _assert_schema_valid(validator, preset, f"FAMILIES[{layout!r}]")
    assert preset["topology"] == {"layout": layout}
    assert preset["aircraft_id"] == f"jet_{layout}_g000"
    assert preset["generation"] == 0
    assert isinstance(preset["generation"], int) and not isinstance(preset["generation"], bool)
    json.dumps(preset, allow_nan=False)  # NaN/Inf yok


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_preset_roundtrip_lossless(
    validator: Draft202012Validator, layout: str
) -> None:
    """``AircraftDefinition.from_dict(preset).to_dict()`` kayıpsız ve şema uyumlu."""
    preset = fam.FAMILIES[layout]
    definition = AircraftDefinition.from_dict(preset)
    roundtrip = definition.to_dict()
    assert roundtrip == preset
    _assert_schema_valid(validator, roundtrip, f"{layout} to_dict()")
    assert AircraftDefinition.from_dict(roundtrip).to_dict() == roundtrip
    # v1.2 blokları tipli alanlarda yaşıyor (extra'ya kaçmamış)
    assert definition.topology == preset["topology"]
    assert definition.control_surfaces == preset["control_surfaces"]
    assert definition.planform == preset["planform"]
    assert definition.tails == preset["tails"]
    assert definition.mass_balance == preset["mass_balance"]
    assert definition.extra == {}


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_preset_limits_inside_default_box(layout: str) -> None:
    """Her preset ``DEFAULT_LIMIT_BOX`` içinde kalır (``validate_limits`` boş)."""
    preset = fam.FAMILIES[layout]
    definition = AircraftDefinition.from_dict(preset)
    assert definition.validate_limits(DEFAULT_LIMIT_BOX) == []
    geometry = preset["geometry"]
    for name in DEFAULT_LIMIT_BOX.field_names():
        low, high = getattr(DEFAULT_LIMIT_BOX, name)
        value = float(geometry[name])
        assert low <= value <= high, f"{layout}: geometry.{name}={value} [{low}, {high}] dışı"


# =============================================================================
# 2) v2 blok bütünlüğü (şema dışı tutarlılıklar; aero çağrısı yok)
# =============================================================================


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_preset_v2_blocks_consistent(layout: str) -> None:
    """Zorunlu v2 blokları tam; planform/tails/fuselage/propulsion/kontrol tutarlı."""
    preset = fam.FAMILIES[layout]
    geometry = preset["geometry"]
    for key in (
        "wingspan_m", "wing_area_m2", "sweep_deg", "tail_volume_ratio",
        "gear_height_m", "cg_fraction", "control_surface_scale",
    ):
        assert key in geometry, f"{layout}: geometry.{key} eksik"
    mass = preset["mass"]
    assert 0.0 < mass["empty_kg"] <= mass["mtow_kg"]
    engine = preset["engine"]
    assert engine["count"] >= 1 and engine["max_thrust_n"] > 0.0
    genes = preset["morph_genes"]
    assert set(genes) == {
        "camber", "camber_pos", "thickness", "taper", "tip_twist_deg"
    }
    # Planform: 3–6 istasyon, kökten uca, le_x_m işareti (uçta negatif = geriye süpürme)
    stations = preset["planform"]["stations"]
    assert 3 <= len(stations) <= 6, f"{layout}: {len(stations)} istasyon"
    # morph_genes planformla tutarlı: taper = uç/kök kord, uç burulması = uç twist
    chord_ratio = float(stations[-1]["chord_m"]) / float(stations[0]["chord_m"])
    assert chord_ratio == pytest.approx(genes["taper"], rel=1e-3)
    assert float(stations[-1]["twist_deg"]) == pytest.approx(genes["tip_twist_deg"], abs=1e-3)
    root_airfoil = stations[0]["airfoil"]
    assert isinstance(root_airfoil, dict) and root_airfoil["kind"] == "naca4"
    assert float(root_airfoil["m"]) == pytest.approx(genes["camber"], abs=1e-9)
    y_fracs = [float(st["y_frac"]) for st in stations]
    assert y_fracs[0] == 0.0 and y_fracs[-1] == 1.0
    assert y_fracs == sorted(y_fracs) and len(set(y_fracs)) == len(y_fracs)
    for st in stations:
        for key in ("y_frac", "chord_m", "le_x_m", "z_m", "twist_deg", "airfoil"):
            assert key in st, f"{layout}: istasyon alanı {key} eksik"
        assert st["chord_m"] > 0.0
        airfoil = st["airfoil"]
        if isinstance(airfoil, dict):
            assert airfoil["kind"] in ("naca4", "kulfan")
    assert stations[-1]["le_x_m"] < stations[0]["le_x_m"]  # süpürme geriye
    assert geometry["sweep_deg"] > 0.0
    # Kuyruk bloğu
    tails = preset["tails"]
    assert tails["kind"] in ("conventional", "v_tail", "canard", "tailless")
    if tails["kind"] == "tailless":
        assert tails["hstab_area_m2"] == 0.0 and tails["canard_area_m2"] == 0.0
    # İtki birimleri: en az bir birim, vector_deg [0, 0]
    units = preset["propulsion"]["units"]
    assert len(units) >= 1
    assert sum(int(unit["count"]) for unit in units) == engine["count"]
    for unit in units:
        assert unit["vector_deg"] == [0.0, 0.0]
        assert unit["thrust_n"] > 0.0 and unit["type"]
    # Kontrol yüzeyleri: benzersiz ad, geçerli mix
    surfaces = preset["control_surfaces"]
    assert surfaces
    names = [s["name"] for s in surfaces]
    assert len(names) == len(set(names))
    for surf in surfaces:
        assert surf["mix"], f"{layout}: {surf['name']} mix boş"
        assert all(-2.0 <= float(weight) <= 2.0 for weight in surf["mix"].values())
        assert all(abs(float(weight)) > 0.0 for weight in surf["mix"].values())
    # Gövde: tailless uçan kanat/BWB dışında açık kesitli; tailless'lerde tvr=0
    if "fuselage" in preset:
        sections = preset["fuselage"]["sections"]
        assert 2 <= len(sections) <= 16
        xs = [float(sec["x_frac"]) for sec in sections]
        assert xs == sorted(xs) and len(set(xs)) == len(xs)
        assert xs[0] == 0.0 and xs[-1] == 1.0
        assert preset["fuselage"]["length_m"] > 0.0
    else:
        assert layout in ("flying_wing", "bwb")
        assert tails["kind"] == "tailless"
        assert geometry["tail_volume_ratio"] == 0.0
    # Tasarım CG'si mass_balance ile geometry'de aynı
    assert preset["mass_balance"]["cg_fraction"] == pytest.approx(geometry["cg_fraction"])


# =============================================================================
# 3) FCS mixer türleri
# =============================================================================


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_mixer_kind_and_channels(layout: str) -> None:
    """``layout_mixer`` beklenen mixer türünü ve dolu temel kanalları verir."""
    preset = fam.FAMILIES[layout]
    mixer = layout_mixer(preset)
    assert mixer["mixer"] == EXPECTED_MIXERS[layout]
    assert mixer_kind_for_layout(layout, preset["control_surfaces"]) == EXPECTED_MIXERS[layout]
    assert mixer["layout"] == layout
    assert mixer["physical"] == [s["name"] for s in preset["control_surfaces"]]
    channels = mixer["channels"]
    assert channels["elevator"]["surfaces"], f"{layout}: elevator kanalı boş"
    assert channels["elevator"]["max_deg"] > 0.0
    assert channels["aileron"]["surfaces"], f"{layout}: aileron kanalı boş"
    assert channels["aileron"]["max_deg"] > 0.0
    if layout == "flying_wing":
        assert channels["rudder"]["surfaces"] == []  # yaw yüzeyi yok (muaf)
    else:
        assert channels["rudder"]["surfaces"], f"{layout}: rudder kanalı boş"


# =============================================================================
# 4) Birincil aileler — gerçek ekran (tek tur) ve metrik makullüğü
# =============================================================================


@pytest.mark.parametrize("layout", PRIMARY_LAYOUTS)
def test_primary_family_passes_screen(
    primary_screens: dict[str, dict[str, Any]], layout: str
) -> None:
    """Birincil 4 aile ``screen_definition`` kapısından geçer; metrikler makul."""
    result = primary_screens[layout]
    assert result["ok"] is True, f"{layout} ekran reddi: {result['reasons']}"
    assert result["reasons"] == []
    assert result["summary"].startswith("GEÇTİ:")
    assert result["timing_s"] > 0.0
    for name in CHECK_NAMES:
        assert name in result["checks"], f"{layout}: checks.{name} yok"
        assert result["checks"][name]["ok"] is True, (
            layout, name, result["checks"][name].get("reasons")
        )

    metrics = result["metrics"]
    for key in METRIC_KEYS:
        assert key in metrics, f"{layout}: metrics.{key} yok"
    assert metrics["layout"] == layout
    assert metrics["mixer"] == EXPECTED_MIXERS[layout]
    _assert_finite_tree(
        {k: v for k, v in metrics.items() if k not in ("layout", "mixer")},
        f"{layout}.metrics",
    )
    json.dumps(result, allow_nan=False)

    # Kararlılık / aero: SM hedefi ≥ 0.03 (ekran bandı 0.02–0.40)
    assert 0.03 <= metrics["static_margin"] <= 0.40
    assert metrics["ld_trim"] >= 5.0
    assert 0.15 <= metrics["cl_trim"] <= 0.95
    assert 0.15 <= metrics["cl_approach"] <= 0.95
    assert metrics["cl_max"] is not None and metrics["cl_max"] > metrics["cl_trim"]
    # Trim: α makul bantta, δe doygunluk payı içinde (|δe| ≤ 0.85·δe_max)
    assert -10.0 <= metrics["alpha_trim_deg"] <= 25.0
    elev = result["checks"]["control"]["elevator"]
    assert elev["delta_max_deg"] > 0.0
    assert abs(metrics["delta_e_trim_deg"]) <= 0.85 * elev["delta_max_deg"]
    # Kontrol otoritesi ve modlar
    assert metrics["elevator_authority"] >= 0.05
    assert metrics["roll_rate_dps"] >= 25.0
    if layout == "flying_wing":
        assert metrics["yaw_authority"] == 0.0
        yaw_check = result["checks"]["control"]["yaw"]
        assert yaw_check["ok"] is True and yaw_check.get("waived") is True
    else:
        assert metrics["yaw_authority"] >= 0.015
    assert 80.0 <= metrics["wing_loading_kg_m2"] <= 650.0
    assert metrics["thrust_to_weight"] >= 0.18
    assert 0.0 < metrics["empty_kg"] <= fam.FAMILIES[layout]["mass"]["mtow_kg"]

    modes = metrics["modes"]
    assert modes["short_period"]["wn"] >= 0.3
    assert modes["short_period"]["zeta"] >= 0.05
    assert modes["phugoid"]["zeta"] >= -0.05
    assert modes["dutch_roll"]["wn"] > 0.0
    assert modes["dutch_roll"]["zeta"] >= 0.0
    spiral_check = result["checks"]["modes"]["spiral"]
    assert spiral_check["ok"] is True
    if spiral_check["criterion"] != "spiral_t2<=200":
        assert spiral_check["dutch_roll_stable"] is True


def test_primary_screen_is_deterministic(
    primary_screens: dict[str, dict[str, Any]],
) -> None:
    """Ekran deterministik (``timing_s`` dışında eşit) ve girdiyi mutasyona uğratmaz."""
    preset = fam.FAMILIES["flying_wing"]
    snapshot = copy.deepcopy(preset)
    first = primary_screens["flying_wing"]
    second = screen_definition(preset)
    assert fam.FAMILIES["flying_wing"] == snapshot
    first_core = {k: v for k, v in first.items() if k != "timing_s"}
    second_core = {k: v for k, v in second.items() if k != "timing_s"}
    assert first_core == second_core


def test_flying_wing_kulfan_tailless_elevon(
    primary_screens: dict[str, dict[str, Any]],
) -> None:
    """Uçan kanat: Kulfan CST profili, tailless kuyruk, elevon ±0.6, gövdesiz."""
    del primary_screens  # ekran turunun aynı tanımla ısıttığı aero önbelleğini kullan
    preset = fam.FAMILIES["flying_wing"]
    assert preset["topology"]["layout"] == "flying_wing"
    assert preset["tails"]["kind"] == "tailless"
    assert preset["tails"]["hstab_area_m2"] == 0.0
    assert preset["tails"]["vstab_area_m2"] == 0.0
    assert preset["tails"]["canard_area_m2"] == 0.0
    assert preset["geometry"]["tail_volume_ratio"] == 0.0
    assert "fuselage" not in preset  # gövde bloğu yok: uçan kanat gövdesiz modellenir

    stations = preset["planform"]["stations"]
    kulfan_stations = [
        st for st in stations
        if isinstance(st["airfoil"], dict) and st["airfoil"].get("kind") == "kulfan"
    ]
    assert kulfan_stations, "uçan kanat en az bir Kulfan CST profili kullanmalı"
    assert stations[-1]["airfoil"]["kind"] == "kulfan"  # uç profili Kulfan
    spec = stations[-1]["airfoil"]
    assert len(spec["upper"]) == 8 and len(spec["lower"]) == 8
    assert 0.0 <= spec["trailing_edge_thickness"] <= 0.03
    expected_spec = kulfan_preset_spec("kulfan_cambered_2")
    assert spec["upper"] == expected_spec["upper"]
    assert spec["lower"] == expected_spec["lower"]
    assert spec["trailing_edge_thickness"] == pytest.approx(
        expected_spec["trailing_edge_thickness"]
    )
    assert spec["name"] == "kulfan_cambered_2"

    elevons = [c for c in preset["control_surfaces"] if c["kind"] == "elevon"]
    assert len(elevons) == 2
    assert {c["side"] for c in elevons} == {"left", "right"}
    for elevon in elevons:
        assert elevon["mix"]["elevator"] == pytest.approx(0.6)
        assert abs(elevon["mix"]["aileron"]) == pytest.approx(0.6)
        assert elevon["deflection_max_deg"] >= 20.0
    left = next(c for c in elevons if c["side"] == "left")
    right = next(c for c in elevons if c["side"] == "right")
    assert left["mix"]["aileron"] == pytest.approx(-right["mix"]["aileron"])
    assert layout_mixer(preset)["mixer"] == "tailless_elevon"

    aero = estimate_aircraft_aero(preset, with_grid=False)
    assert aero["ok"] is True
    assert aero["layout"] == "flying_wing"
    assert aero["mixer"]["mixer"] == "tailless_elevon"
    assert aero["control"]["rudder"]["available"] is False
    assert aero["stability"]["static_margin"] >= 0.03
    assert aero["stability"]["Cma"] < 0.0
    assert aero["stability"]["trim_converged"] is True
    airfoil_kinds = {
        info.get("kind") for info in aero["geometry_summary"]["wing"]["airfoils"]
    }
    assert "kulfan" in airfoil_kinds
    assert aero["geometry_summary"]["fuselage"]["included"] is False


def test_canard_surface_mix_and_control_signs(
    primary_screens: dict[str, dict[str, Any]],
) -> None:
    """Canard: küçük ön yüzey (mix −1), kanat aileronları, fin/rudder; işaretler fiziksel."""
    del primary_screens  # ekran turunun aero önbelleğini kullan (aynı tanım)
    preset = fam.FAMILIES["canard"]
    canards = [c for c in preset["control_surfaces"] if c["kind"] == "canard"]
    assert len(canards) == 1
    assert canards[0]["surface"] == "canard"
    assert canards[0]["mix"] == {"elevator": -1.0}
    kinds = [c["kind"] for c in preset["control_surfaces"]]
    assert kinds.count("aileron") == 2
    assert "rudder" in kinds
    assert layout_mixer(preset)["mixer"] == "canard_elevon"

    aero = estimate_aircraft_aero(preset, with_grid=False)
    elevator = aero["control"]["elevator"]
    assert elevator["available"] is True
    # Canard önde: burun-aşağı komutu (elevator +) canard'ı TE-yukarı kaldırır →
    # dCL/dδe < 0 ve dCm/dδe < 0 (fiziksel canard davranışı; otorite mutlak değerle).
    assert elevator["dCL_ddelta_deg"] < 0.0
    assert elevator["dCm_ddelta_deg"] < 0.0
    assert abs(elevator["dCm_ddelta_deg"]) * elevator["delta_max_deg"] >= 0.05
    assert aero["control"]["aileron"]["dCl_ddelta_deg"] > 0.0
    assert aero["control"]["rudder"]["dCn_ddelta_deg"] > 0.0
    assert aero["stability"]["static_margin"] >= 0.03
    assert aero["stability"]["trim_converged"] is True
    assert aero["layout"] == "canard"
    assert aero["mixer"]["mixer"] == "canard_elevon"


def test_v_tail_ruddervator_surfaces() -> None:
    """V-kuyruk: iki ruddervator (elevator ortak, rudder diferansiyel) + aileronlar."""
    preset = fam.FAMILIES["v_tail"]
    assert preset["tails"]["kind"] == "v_tail"
    assert preset["tails"]["fin_cant_deg"] == pytest.approx(45.0)
    total_area = preset["tails"]["hstab_area_m2"] + preset["tails"]["vstab_area_m2"]
    assert 10.0 <= total_area <= 14.0
    assert 6.0 <= preset["tails"]["span_m"] <= 8.0
    ruddervators = [c for c in preset["control_surfaces"] if c["kind"] == "ruddervator"]
    assert len(ruddervators) == 2
    by_side = {c["side"]: c for c in ruddervators}
    assert by_side["left"]["mix"] == {"elevator": 1.0, "rudder": -1.0}
    assert by_side["right"]["mix"] == {"elevator": 1.0, "rudder": 1.0}
    ailerons = [c for c in preset["control_surfaces"] if c["kind"] == "aileron"]
    assert len(ailerons) == 2
    mixer = layout_mixer(preset)
    assert mixer["mixer"] == "ruddervator"
    assert mixer["channels"]["aileron"]["surfaces"]
    assert mixer["channels"]["rudder"]["surfaces"]


def test_conventional_v2_structure() -> None:
    """Konvansiyonel: 3 istasyonlu kanat, klasik kuyruk, gövde kesitleri, tek motor."""
    preset = fam.FAMILIES["conventional"]
    assert preset["topology"] == {"layout": "conventional"}
    assert preset["tails"]["kind"] == "conventional"
    assert len(preset["planform"]["stations"]) == 3
    assert "fuselage" in preset and len(preset["fuselage"]["sections"]) >= 2
    kinds = {c["kind"] for c in preset["control_surfaces"]}
    assert {"elevator", "aileron", "rudder"} <= kinds
    assert layout_mixer(preset)["mixer"] == "conventional"
    assert preset["propulsion"]["layout"] == "single"
    assert len(preset["propulsion"]["units"]) == 1
    assert preset["engine"]["count"] == 1


# =============================================================================
# 5) İkincil aileler — şema + kutu + ekran sözleşmesi/sonuçları
# =============================================================================


@pytest.mark.parametrize("layout", SECONDARY_LAYOUTS)
def test_secondary_family_screen_contract(
    secondary_screens: dict[str, dict[str, Any]], layout: str
) -> None:
    """İkincil aile ekran sonucu sözleşmeye uyar; bu presetler hedefli olarak geçer."""
    result = secondary_screens[layout]
    for key in ("ok", "reasons", "checks", "metrics", "timing_s", "summary"):
        assert key in result, f"{layout}: ekran sonucu {key} alanı eksik"
    for name in CHECK_NAMES:
        assert name in result["checks"]
    assert result["checks"]["schema"]["ok"] is True, result["checks"]["schema"]["reasons"]
    assert result["checks"]["limits"]["ok"] is True, result["checks"]["limits"]["reasons"]
    assert result["checks"]["mass"]["ok"] is True, result["checks"]["mass"]["reasons"]
    assert isinstance(result["ok"], bool)
    assert result["ok"] == (not result["reasons"])
    assert isinstance(result["summary"], str) and result["summary"]
    assert result["timing_s"] > 0.0
    assert result["metrics"]["layout"] == layout
    assert result["metrics"]["mixer"] == EXPECTED_MIXERS[layout]
    json.dumps(result, allow_nan=False)
    # Bu modüldeki dört ikincil preset de şema + kutu + ekranı geçecek biçimde
    # boyutlandırıldı (uçuş doğrulaması W12/Tier-2 kapsamı; plan §2.6).
    assert result["ok"] is True, f"{layout} ekran reddi: {result['reasons']}"
    for name in CHECK_NAMES:
        assert result["checks"][name]["ok"] is True, (
            layout, name, result["checks"][name].get("reasons")
        )


# =============================================================================
# 6) family_definition / next_family / list_families
# =============================================================================


def test_family_definition_deep_copy_and_identity() -> None:
    """``family_definition`` derin kopya, kimlik/nesil günceller; FAMILIES bozulmaz."""
    snapshot = copy.deepcopy(fam.FAMILIES)
    for layout in fam.FAMILY_ORDER:
        fresh = fam.family_definition(layout)
        assert fresh == fam.FAMILIES[layout]
        assert fresh is not fam.FAMILIES[layout]
        assert fresh["aircraft_id"] == f"jet_{layout}_g000"
        assert fresh["generation"] == 0

    mutated = fam.family_definition("flying_wing", generation=4)
    assert mutated["aircraft_id"] == "jet_flying_wing_g004"
    assert mutated["generation"] == 4
    mutated["aircraft_id"] = "bozuk"
    mutated["generation"] = 99
    mutated["geometry"]["wingspan_m"] = 3.0
    mutated["planform"]["stations"][0]["chord_m"] = 0.1
    mutated["planform"]["stations"].append({"y_frac": 9.0})
    mutated["control_surfaces"][0]["mix"]["elevator"] = 2.0
    mutated["mass_balance"]["cg_fraction"] = 0.9
    mutated["bilinmeyen_anahtar"] = True
    assert fam.FAMILIES == snapshot

    expected = copy.deepcopy(fam.FAMILIES["flying_wing"])
    expected["aircraft_id"] = "jet_flying_wing_g004"
    expected["generation"] = 4
    assert fam.family_definition("flying_wing", generation=4) == expected

    assert fam.family_definition("v_tail", generation=12)["aircraft_id"] == "jet_v_tail_g012"
    assert (
        fam.family_definition("canard", generation=1000)["aircraft_id"]
        == "jet_canard_g1000"
    )
    custom = fam.family_definition("canard", generation=3, aircraft_id="  jet_ozel  ")
    assert custom["aircraft_id"] == "jet_ozel"
    assert custom["generation"] == 3
    assert fam.FAMILIES == snapshot  # tüm çağrılar sonrası hâlâ değişmemiş


def test_family_definition_rejects_unknown_and_bad_args() -> None:
    """Bilinmeyen aile ve geçersiz nesil/kimlik Türkçe ``ValueError`` fırlatır."""
    with pytest.raises(ValueError) as excinfo:
        fam.family_definition("biplane")
    message = str(excinfo.value)
    assert "bilinmeyen" in message and "biplane" in message
    for layout in fam.FAMILY_ORDER:
        assert layout in message  # geçerli aile listesi mesajda
    for bad_layout in (None, "", "delta_wing", 3, ["canard"]):
        with pytest.raises(ValueError):
            fam.family_definition(bad_layout)  # type: ignore[arg-type]
    for bad_generation in (-1, True, 1.5, "1", None):
        with pytest.raises(ValueError):
            fam.family_definition(
                "conventional", generation=bad_generation  # type: ignore[arg-type]
            )
    for bad_id in ("", "   ", 123, ["x"]):
        with pytest.raises(ValueError):
            fam.family_definition("conventional", aircraft_id=bad_id)  # type: ignore[arg-type]


def test_next_family_cycle_covers_all_and_is_deterministic() -> None:
    """``next_family`` deterministik döngüsü tüm aileleri bir kez gezer, başa döner."""
    assert fam.next_family("conventional") == "flying_wing"
    assert fam.next_family("flying_wing") == "v_tail"
    assert fam.next_family("v_tail") == "canard"
    assert fam.next_family("canard") == "tandem"
    for layout in fam.FAMILY_ORDER:
        nxt = fam.next_family(layout)
        assert nxt in fam.FAMILIES
        assert nxt == fam.next_family(layout)  # determinizm
    for start in fam.FAMILY_ORDER:
        seen: list[str] = []
        current = start
        for _ in range(len(fam.FAMILIES)):
            seen.append(current)
            current = fam.next_family(current)
        assert current == start
        assert len(seen) == len(set(seen)) == len(fam.FAMILIES)
        assert set(seen) == set(fam.FAMILIES)
    for bad in ("delta_wing", "", None, 5):
        with pytest.raises(ValueError) as excinfo:
            fam.next_family(bad)  # type: ignore[arg-type]
        assert fam.FAMILY_ORDER[0] in str(excinfo.value)


def test_list_families_summary_and_copy() -> None:
    """``list_families`` özet listesi: sıra, tür, açıklama, mixer; kopya güvenli."""
    rows = fam.list_families()
    assert isinstance(rows, list)
    assert [row["layout"] for row in rows] == list(fam.FAMILY_ORDER)
    assert rows == fam.list_families()
    for row in rows:
        layout = row["layout"]
        assert row["family"] == (
            "primary" if layout in PRIMARY_LAYOUTS else "secondary"
        )
        assert isinstance(row["description"], str) and len(row["description"]) > 20
        assert row["mixer"] == EXPECTED_MIXERS[layout]
        assert row["mixer"] == layout_mixer(fam.FAMILIES[layout])["mixer"]
        assert row["aircraft_id"] == fam.FAMILIES[layout]["aircraft_id"]
    rows[0]["mixer"] = "bozuk"
    rows[0]["description"] = ""
    rows.append({"layout": "sahte"})
    fresh = fam.list_families()
    assert len(fresh) == len(fam.FAMILIES)
    assert fresh[0]["mixer"] == EXPECTED_MIXERS["conventional"]
    assert fresh[0]["description"] != ""


# =============================================================================
# 7) Kütle bütçesi tutarlılığı (tüm aileler; hızlı)
# =============================================================================


@pytest.mark.parametrize("layout", ALL_LAYOUTS)
def test_mass_budget_consistent_with_declared_mass(layout: str) -> None:
    """Kütle bütçesi boş kütlesi tanımla uyumlu, atalet pozitif, MTOW aşılmıyor."""
    preset = fam.FAMILIES[layout]
    declared = preset["mass"]
    budget = estimate_mass_budget(preset)
    assert budget["ok"] is True
    assert budget["empty_kg"] == pytest.approx(declared["empty_kg"], rel=1e-6)
    assert budget["empty_kg"] <= declared["mtow_kg"]
    assert budget["mtow_kg"] == pytest.approx(declared["mtow_kg"], rel=1e-6)
    inertia = budget["inertia"]
    for key in ("ixx", "iyy", "izz"):
        assert isinstance(inertia[key], float) and inertia[key] > 0.0
    assert isinstance(inertia["ixz"], float) and math.isfinite(inertia["ixz"])
    assert abs(inertia["ixz"]) < math.sqrt(inertia["ixx"] * inertia["izz"])
    assert budget["cg_fraction"] == pytest.approx(preset["geometry"]["cg_fraction"])
