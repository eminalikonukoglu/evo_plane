"""aircraft_def.schema.json 1.2.0 (genom v2) ve ``AircraftDefinition`` tur testleri (A10).

W11 kapsamındaki geriye-uyumlu **minor** sürüm artışı (1.1.0 -> 1.2.0), additive:

* yeni opsiyonel kök bloklar: ``topology`` (zorunlu ``layout``), ``control_surfaces``
  (dizi; ``name``/``kind``/``surface`` zorunlu, ``side``/``span_frac``/``chord_frac``/
  ``deflection_max_deg``/``mix`` opsiyonel), ``morphing`` ve ``mass_balance``,
* ``planform.stations[].airfoil`` artık ad dizgesi **ya da** yapısal nesne
  (``naca4`` | ``kulfan`` CST 8+8); yeni opsiyonel ``planform.winglet``,
* ``tails`` ek opsiyonel alanları: ``arm_m``, ``sweep_deg``, ``dihedral_deg``,
  ``taper``, ``thickness_ratio``, ``fin_cant_deg``,
* ``fuselage.sections`` (2–16 kesit; ``x_frac``/``width_m``/``height_m`` zorunlu,
  ``z_offset_m`` opsiyonel),
* ``propulsion.units[].vector_deg`` (2 sayı) ve ``units[].name`` (dizge).

Tüm eklemeler opsiyoneldir; kök ve mevcut alt blokların ``required`` kümeleri
v1.0.0 ile birebir aynı kalır. v1.0.0 örneği ve v1.1.0 örneği 1.2.0 şeması
altında geçerli kalır. ``AircraftDefinition`` yeni blokları tipli alanlarda
(``topology``, ``control_surfaces``, ``morphing``, ``mass_balance``) kayıpsız
taşır; ``None`` iken ``to_dict`` çıktısı v1.0.0 örneğiyle bayt-eşittir.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from airframe.definition import AircraftDefinition
from airframe.limit_box import DEFAULT_LIMIT_BOX

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "aircraft_def.schema.json"
EXAMPLE_PATH: Path = REPO_ROOT / "contracts" / "examples" / "aircraft_def.example.json"
SAMPLE_V110_PATH: Path = REPO_ROOT / "tests" / "data" / "aircraft_def_v110_sample.json"
SAMPLE_PATH: Path = REPO_ROOT / "tests" / "data" / "aircraft_def_v120_sample.json"

#: v1.0.0'daki required kümeleri (sürüm kuralı: v1.2.0'da değişmedi).
V100_REQUIRED: dict[str, frozenset[str]] = {
    "": frozenset({"aircraft_id", "generation", "geometry", "mass", "engine"}),
    "properties/geometry": frozenset(
        {"wingspan_m", "wing_area_m2", "sweep_deg", "tail_volume_ratio", "gear_height_m"}
    ),
    "properties/mass": frozenset({"empty_kg", "mtow_kg"}),
    "properties/engine": frozenset({"type", "count", "max_thrust_n"}),
}

LAYOUTS: tuple[str, ...] = (
    "conventional",
    "flying_wing",
    "canard",
    "tandem",
    "v_tail",
    "bwb",
    "boxwing",
    "lifting_body",
)

SURFACE_KINDS: tuple[str, ...] = (
    "elevator",
    "aileron",
    "rudder",
    "elevon",
    "ruddervator",
    "canard",
    "flaperon",
    "speedbrake",
    "flap",
    "tvc",
)

SURFACE_MOUNTS: tuple[str, ...] = ("wing", "htail", "vtail", "canard", "engine")
SIDES: tuple[str, ...] = ("both", "left", "right", "center")
MORPH_AXES: tuple[str, ...] = ("twist", "camber", "sweep", "span", "dihedral")
MORPH_MODES: tuple[str, ...] = ("static", "quasi_static")

KULFAN_UPPER: list[float] = [0.18, 0.16, 0.15, 0.13, 0.11, 0.09, 0.07, 0.05]
KULFAN_LOWER: list[float] = [-0.12, -0.1, -0.09, -0.08, -0.07, -0.06, -0.05, -0.04]


def _load_json(path: Path) -> Any:
    """Verilen JSON dosyasını UTF-8 olarak okuyup çözümlenmiş değer döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    """1.2.0 şemasını yükleyip draft 2020-12 doğrulayıcı döndürür."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _assert_valid(validator: Draft202012Validator, instance: Any, label: str) -> None:
    """Örneği doğrular; hata varsa okunabilir bir raporla test kırar."""
    errors = sorted(validator.iter_errors(instance), key=lambda err: list(err.path))
    problem_lines = [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
    ]
    assert not errors, f"{label} şemaya uymuyor:\n" + "\n".join(problem_lines)


def _assert_invalid(validator: Draft202012Validator, instance: Any, label: str) -> None:
    """Örneğin şemaya UYMAMASI gerektiğini doğrular (negatif test)."""
    errors = list(validator.iter_errors(instance))
    assert errors, f"{label} örneği reddedilmeliydi ama şemaya uyuyor."


def _node_at(schema: dict[str, Any], path: str) -> dict[str, Any]:
    """Şema içinde verilen yolu izleyip düğümü döndürür."""
    node: Any = schema
    if not path:
        return node
    for part in path.split("/"):
        node = node[part]
    assert isinstance(node, dict)
    return node


def _with_example(**overrides: Any) -> dict[str, Any]:
    """v1.0.0 örneğini verilen güncellemelerle kopyalar (geçerlilik testleri için)."""
    payload: dict[str, Any] = copy.deepcopy(_load_json(EXAMPLE_PATH))
    for key, value in overrides.items():
        if key == "geometry":
            payload["geometry"] = {**payload["geometry"], **value}
        elif key == "engine":
            payload["engine"] = {**payload["engine"], **value}
        else:
            payload[key] = copy.deepcopy(value)
    return payload


def _sample() -> dict[str, Any]:
    """v1.2.0 örneğinin bağımsız kopyasını döndürür."""
    payload: dict[str, Any] = _load_json(SAMPLE_PATH)
    return copy.deepcopy(payload)


# ------------------------------------------------------------------ sürüm ve geriye uyum


def test_version_is_1_2_0(validator: Draft202012Validator) -> None:
    """Şema sürümü 1.2.0'a yükseltilmiş olmalıdır."""
    assert validator.schema.get("x-version") == "1.2.0"


def test_required_unchanged_from_v100() -> None:
    """Kök ve mevcut alt blokların required kümeleri v1.0.0 ile birebir aynı kalır."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    for path, expected in V100_REQUIRED.items():
        node = _node_at(schema, path)
        assert set(node.get("required", [])) == set(expected), f"required değişmiş: {path}"
    root_required = set(schema.get("required", []))
    for block in ("topology", "control_surfaces", "morphing", "mass_balance"):
        assert block in schema["properties"], f"{block} kök bloğu şemada yok"
        assert block not in root_required, f"{block} v1.2.0'da zorunlu olmamalı (additive)"


def test_v100_committed_example_still_valid(validator: Draft202012Validator) -> None:
    """Commit'lenmiş v1.0.0 era örnek 1.2.0 şemasında geçerli kalmalıdır."""
    _assert_valid(validator, _load_json(EXAMPLE_PATH), "contracts/examples/aircraft_def.example")


def test_v110_sample_still_valid(validator: Draft202012Validator) -> None:
    """v1.1.0 örneği (dizge airfoil, eski bloklar) 1.2.0 şemasından geçmeye devam eder."""
    sample: dict[str, Any] = _load_json(SAMPLE_V110_PATH)
    _assert_valid(validator, sample, "tests/data/aircraft_def_v110_sample.json")
    assert isinstance(sample["planform"]["stations"][0]["airfoil"], str)
    for block in ("topology", "control_surfaces", "morphing", "mass_balance"):
        assert block not in sample


def test_v120_sample_valid(validator: Draft202012Validator) -> None:
    """Genom v2 örneği tüm yeni blokları kullanır ve 1.2.0 şemasına tam uyar."""
    sample = _sample()
    _assert_valid(validator, sample, "tests/data/aircraft_def_v120_sample.json")
    for block in (
        "topology",
        "control_surfaces",
        "morphing",
        "mass_balance",
        "morph_genes",
        "planform",
        "tails",
        "fuselage",
        "propulsion",
    ):
        assert block in sample, f"örnekte {block} bloğu eksik"
    assert sample["topology"]["layout"] in LAYOUTS
    stations = sample["planform"]["stations"]
    assert len(stations) >= 3
    assert any(isinstance(st["airfoil"], dict) and st["airfoil"]["kind"] == "kulfan"
               for st in stations)
    assert "winglet" in sample["planform"]
    assert 2 <= len(sample["fuselage"]["sections"]) <= 16
    assert "vector_deg" in sample["propulsion"]["units"][0]
    surfaces = sample["control_surfaces"]
    assert any(s["kind"] == "elevon" and s.get("mix") for s in surfaces)
    for surface in surfaces:
        assert set(surface["mix"]) <= {"elevator", "aileron", "rudder"}
    assert sample["morphing"]["axis"] in MORPH_AXES
    assert sample["mass_balance"]["items"]


# ------------------------------------------------------------------ topology


@pytest.mark.parametrize("layout", LAYOUTS)
def test_topology_layouts_valid(validator: Draft202012Validator, layout: str) -> None:
    """Sekiz topoloji düzeni geçerlidir; layout zorunludur."""
    _assert_valid(
        validator, _with_example(topology={"layout": layout}), f"topology.layout={layout}"
    )


@pytest.mark.parametrize(
    "topology",
    [
        {},
        {"layout": "biplane"},
        {"layout": ""},
        {"layout": 7},
        {"layout": "canard", "bilinmeyen": 1},
        {"layout": "canard", "notes": ["ekstra"]},
        "flying_wing",
        ["flying_wing"],
        None,
    ],
)
def test_topology_invalid(validator: Draft202012Validator, topology: Any) -> None:
    """Eksik/geçersiz layout, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(validator, _with_example(topology=topology), f"topology={topology!r}")


# ------------------------------------------------------------------ control_surfaces


def test_control_surfaces_valid(validator: Draft202012Validator) -> None:
    """Minimal öğe, boş dizi, tam örnek, sınır değerleri ve mix geçerlidir."""
    sample = _sample()
    _assert_valid(validator, sample, "control_surfaces (örnek)")
    _assert_valid(validator, _with_example(control_surfaces=[]), "control_surfaces=[]")
    minimal = [{"name": "elevator", "kind": "elevator", "surface": "htail"}]
    _assert_valid(validator, _with_example(control_surfaces=minimal), "minimal yüzey")
    full = [
        {
            "name": "rudder",
            "kind": "rudder",
            "surface": "vtail",
            "side": "both",
            "span_frac": [0.0, 1.0],
            "chord_frac": [0.7, 1.0],
            "deflection_max_deg": 45.0,
            "mix": {"elevator": -2.0, "aileron": 0.0, "rudder": 2.0},
        }
    ]
    _assert_valid(validator, _with_example(control_surfaces=full), "tam yüzey (sınırlar)")
    # Aralık şemada tek tek denetlenir; [başlangıç, bitiş] sırası şemada zorlanmaz.
    reversed_span = [
        {
            "name": "elevon",
            "kind": "elevon",
            "surface": "wing",
            "span_frac": [0.8, 0.2],
            "chord_frac": [0.95, 0.7],
            "deflection_max_deg": 1.0,
            "mix": {},
        }
    ]
    _assert_valid(
        validator, _with_example(control_surfaces=reversed_span), "ters sıralı aralık (kabul)"
    )


@pytest.mark.parametrize("kind", SURFACE_KINDS)
def test_control_surface_kinds_valid(validator: Draft202012Validator, kind: str) -> None:
    """On kontrol yüzeyi türünün tamamı geçerlidir."""
    item = {"name": f"yuzey_{kind}", "kind": kind, "surface": "wing"}
    _assert_valid(validator, _with_example(control_surfaces=[item]), f"kind={kind}")


@pytest.mark.parametrize("surface", SURFACE_MOUNTS)
def test_control_surface_mounts_valid(validator: Draft202012Validator, surface: str) -> None:
    """Beş fiziksel montaj yüzeyinin tamamı geçerlidir."""
    item = {"name": f"yuzey_{surface}", "kind": "elevator", "surface": surface}
    _assert_valid(validator, _with_example(control_surfaces=[item]), f"surface={surface}")


@pytest.mark.parametrize("side", SIDES)
def test_control_surface_sides_valid(validator: Draft202012Validator, side: str) -> None:
    """Dört yan seçimi de geçerlidir."""
    item = {"name": "yuzey", "kind": "aileron", "surface": "wing", "side": side}
    _assert_valid(validator, _with_example(control_surfaces=[item]), f"side={side}")


@pytest.mark.parametrize(
    "control_surfaces",
    [
        "elevon",
        {"name": "elevon", "kind": "elevon", "surface": "wing"},
        None,
        [{"kind": "elevon", "surface": "wing"}],
        [{"name": "elevon", "surface": "wing"}],
        [{"name": "elevon", "kind": "elevon"}],
        [{"name": "", "kind": "elevon", "surface": "wing"}],
        [{"name": "elevon", "kind": "spoiler", "surface": "wing"}],
        [{"name": "elevon", "kind": "elevon", "surface": "fuselage"}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "side": "top"}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "bilinmeyen": 1}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "deflection_max_deg": 0}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "deflection_max_deg": 0.99}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "deflection_max_deg": 45.1}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "deflection_max_deg": "20"}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "span_frac": [0.5]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "span_frac": [0, 0.5, 1]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "span_frac": [-0.1, 1.0]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "span_frac": [0.2, 1.1]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "span_frac": "0.5-1"}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "chord_frac": [0.7]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "chord_frac": [0.7, 1.1]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "chord_frac": [-0.01, 1.0]}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "mix": {"flap": 0.5}}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "mix": {"elevator": 2.1}}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "mix": {"aileron": -2.1}}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "mix": {"rudder": "0.5"}}],
        [{"name": "elevon", "kind": "elevon", "surface": "wing", "mix": "elevator"}],
        ["elevon"],
    ],
)
def test_control_surfaces_invalid(
    validator: Draft202012Validator, control_surfaces: Any
) -> None:
    """Eksik zorunlu alan, enum dışı değer, aralık ihlali, mix bilinmeyen anahtar reddedilir."""
    _assert_invalid(
        validator,
        _with_example(control_surfaces=control_surfaces),
        f"control_surfaces={control_surfaces!r}",
    )


# ------------------------------------------------------------------ morphing


@pytest.mark.parametrize(
    "morphing",
    [
        {},
        {"enabled": True},
        {"enabled": False},
        {"axis": "twist"},
        {"axis": "camber"},
        {"axis": "sweep"},
        {"axis": "span"},
        {"axis": "dihedral"},
        {"range_deg": 0},
        {"range_deg": 45},
        {"mode": "static"},
        {"mode": "quasi_static"},
        {"enabled": True, "axis": "twist", "range_deg": 3.0, "mode": "static"},
        {"enabled": False, "axis": "camber", "range_deg": 45, "mode": "quasi_static"},
    ],
)
def test_morphing_valid(validator: Draft202012Validator, morphing: dict[str, Any]) -> None:
    """morphing tüm alanları opsiyoneldir; sınır değerleri geçerlidir."""
    _assert_valid(validator, _with_example(morphing=morphing), f"morphing={morphing}")


@pytest.mark.parametrize(
    "morphing",
    [
        {"enabled": "true"},
        {"enabled": 1},
        {"axis": "pitch"},
        {"range_deg": -0.1},
        {"range_deg": 45.1},
        {"range_deg": "3"},
        {"mode": "dynamic"},
        {"axis": "twist", "bilinmeyen": 1},
        "twist",
        ["twist"],
        None,
    ],
)
def test_morphing_invalid(validator: Draft202012Validator, morphing: Any) -> None:
    """Enum dışı eksen/kip, aralık ihlali, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(validator, _with_example(morphing=morphing), f"morphing={morphing!r}")


# ------------------------------------------------------------------ mass_balance


def test_mass_balance_valid(validator: Draft202012Validator) -> None:
    """Tam örnek, boş blok, kısmi alanlar ve sınır değerleri geçerlidir."""
    sample = _sample()
    _assert_valid(validator, sample, "mass_balance (örnek)")
    _assert_valid(validator, _with_example(mass_balance={}), "mass_balance={}")
    minimal = {
        "cg_fraction": 0,
        "ixx_slug_ft2": 0.001,
        "iyy_slug_ft2": 1.0,
        "izz_slug_ft2": 1.0,
        "ixz_slug_ft2": -120.5,
        "items": [{"name": "bileşen", "mass_kg": 0.0, "x_m": -1.5, "y_m": 0.0, "z_m": 0.0}],
        "wing_kg_m2": 0.001,
        "fixed_systems_kg": 0,
    }
    _assert_valid(validator, _with_example(mass_balance=minimal), "mass_balance (sınırlar)")
    empty_items = {"cg_fraction": 1, "items": []}
    _assert_valid(validator, _with_example(mass_balance=empty_items), "mass_balance (boş items)")


@pytest.mark.parametrize(
    "mass_balance",
    [
        "mass_balance",
        ["cg_fraction"],
        None,
        {"cg_fraction": -0.01},
        {"cg_fraction": 1.01},
        {"ixx_slug_ft2": 0},
        {"ixx_slug_ft2": -5.0},
        {"iyy_slug_ft2": 0},
        {"izz_slug_ft2": 0},
        {"izz_slug_ft2": "100"},
        {"ixz_slug_ft2": "0"},
        {"wing_kg_m2": 0},
        {"wing_kg_m2": -1.0},
        {"fixed_systems_kg": -0.1},
        {"items": "kalemler"},
        {"items": ["kalem"]},
        {"items": [{"mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "a", "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "a", "mass_kg": 1.0, "y_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "a", "mass_kg": 1.0, "x_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "a", "mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0}]},
        {"items": [{"name": "a", "mass_kg": -0.1, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "", "mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0}]},
        {"items": [{"name": "a", "mass_kg": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0,
                    "bilinmeyen": 1}]},
        {"ixx_slug_ft2": 1.0, "bilinmeyen": 1},
    ],
)
def test_mass_balance_invalid(validator: Draft202012Validator, mass_balance: Any) -> None:
    """Aralık ihlali, eksik kalem alanı, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(
        validator, _with_example(mass_balance=mass_balance), f"mass_balance={mass_balance!r}"
    )


# ------------------------------------------------------------------ planform: airfoil + winglet


def _station(airfoil: Any) -> dict[str, Any]:
    """Tek istasyonluk planform gövdesi döndürür."""
    return {"stations": [{"y_frac": 0.5, "chord_m": 2.0, "airfoil": airfoil}]}


@pytest.mark.parametrize(
    "airfoil",
    [
        "naca2412",
        "NACA 0012",
        "kulfan_2412",
        {"kind": "naca4", "m": 0, "p": 0.2, "t": 0.05},
        {"kind": "naca4", "m": 0.09, "p": 0.6, "t": 0.2},
        {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.12},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER,
         "trailing_edge_thickness": 0},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER,
         "trailing_edge_thickness": 0.03, "name": "cst_profil"},
        {"kind": "kulfan", "upper": [0] * 8, "lower": [0] * 8},
    ],
)
def test_planform_airfoil_valid(validator: Draft202012Validator, airfoil: Any) -> None:
    """Ad dizgesi, naca4 ve kulfan (8+8 katsayı, sınır değerler) geçerlidir."""
    _assert_valid(
        validator, _with_example(planform=_station(airfoil)), f"airfoil={airfoil!r}"
    )


@pytest.mark.parametrize(
    "airfoil",
    [
        2412,
        True,
        None,
        {},
        {"m": 0.02, "p": 0.4, "t": 0.12},
        {"kind": "naca5", "m": 0.02, "p": 0.4, "t": 0.12},
        {"kind": "naca4", "m": 0.02, "p": 0.4},
        {"kind": "naca4", "p": 0.4, "t": 0.12},
        {"kind": "naca4", "m": 0.02, "t": 0.12},
        {"kind": "naca4", "m": -0.001, "p": 0.4, "t": 0.12},
        {"kind": "naca4", "m": 0.091, "p": 0.4, "t": 0.12},
        {"kind": "naca4", "m": 0.02, "p": 0.19, "t": 0.12},
        {"kind": "naca4", "m": 0.02, "p": 0.61, "t": 0.12},
        {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.049},
        {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.201},
        {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.12, "bilinmeyen": 1},
        {"kind": "naca4", "m": 0.02, "p": 0.4, "t": 0.12, "name": "naca2412"},
        {"kind": "kulfan", "upper": KULFAN_UPPER},
        {"kind": "kulfan", "lower": KULFAN_LOWER},
        {"kind": "kulfan", "upper": KULFAN_UPPER[:7], "lower": KULFAN_LOWER},
        {"kind": "kulfan", "upper": KULFAN_UPPER + [0.01], "lower": KULFAN_LOWER},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER[:7]},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER + [0.01]},
        {"kind": "kulfan", "upper": ["0.18"] + KULFAN_UPPER[1:], "lower": KULFAN_LOWER},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER,
         "trailing_edge_thickness": -0.001},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER,
         "trailing_edge_thickness": 0.031},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER, "name": ""},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER, "name": 7},
        {"kind": "kulfan", "upper": KULFAN_UPPER, "lower": KULFAN_LOWER,
         "bilinmeyen": 1},
        {"kind": "kulfan", "m": 0.02, "p": 0.4, "t": 0.12},
    ],
)
def test_planform_airfoil_invalid(validator: Draft202012Validator, airfoil: Any) -> None:
    """Eksik/fazla katsayı, aralık ihlali, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(
        validator, _with_example(planform=_station(airfoil)), f"airfoil={airfoil!r}"
    )


@pytest.mark.parametrize(
    "winglet",
    [
        {},
        {"height_m": 0},
        {"height_m": 3},
        {"cant_deg": 0},
        {"cant_deg": 90},
        {"toe_deg": -15},
        {"toe_deg": 15},
        {"sweep_deg": -10},
        {"sweep_deg": 60},
        {"height_m": 0.6, "cant_deg": 75.0, "toe_deg": 0.0, "sweep_deg": 35.0},
    ],
)
def test_planform_winglet_valid(validator: Draft202012Validator, winglet: dict[str, Any]) -> None:
    """winglet opsiyonel ve tüm alanları opsiyoneldir; sınır değerleri geçerlidir."""
    planform = {"dihedral_deg": 2.0, "winglet": winglet}
    _assert_valid(validator, _with_example(planform=planform), f"winglet={winglet}")


@pytest.mark.parametrize(
    "winglet",
    [
        {"height_m": -0.1},
        {"height_m": 3.1},
        {"cant_deg": -0.1},
        {"cant_deg": 90.1},
        {"toe_deg": -15.1},
        {"toe_deg": 15.1},
        {"sweep_deg": -10.1},
        {"sweep_deg": 60.1},
        {"height_m": "0.6"},
        {"bilinmeyen": 1},
        "winglet",
        ["0.6", 75.0],
        None,
    ],
)
def test_planform_winglet_invalid(validator: Draft202012Validator, winglet: Any) -> None:
    """winglet aralık ihlali, bilinmeyen anahtar ve yanlış tür reddedilir."""
    planform = {"dihedral_deg": 2.0, "winglet": winglet}
    _assert_invalid(validator, _with_example(planform=planform), f"winglet={winglet!r}")


# ------------------------------------------------------------------ tails (v1.2.0 ek alanları)


@pytest.mark.parametrize(
    "tails",
    [
        {"kind": "conventional", "arm_m": 0},
        {"kind": "conventional", "arm_m": 5.2, "sweep_deg": 38.0, "dihedral_deg": -2.0},
        {"kind": "v_tail", "taper": 0.1},
        {"kind": "v_tail", "taper": 1.0},
        {"kind": "v_tail", "thickness_ratio": 0.03},
        {"kind": "v_tail", "thickness_ratio": 0.18},
        {"kind": "v_tail", "fin_cant_deg": 0},
        {"kind": "v_tail", "fin_cant_deg": 45},
        {
            "kind": "canard",
            "hstab_area_m2": 0.0,
            "vstab_area_m2": 0.0,
            "canard_area_m2": 2.5,
            "span_m": 3.2,
            "arm_m": 3.4,
            "sweep_deg": 5.0,
            "dihedral_deg": 4.0,
            "taper": 0.45,
            "thickness_ratio": 0.09,
            "fin_cant_deg": 0.0,
        },
    ],
)
def test_tails_v120_fields_valid(validator: Draft202012Validator, tails: dict[str, Any]) -> None:
    """tails ek alanları opsiyoneldir; sınır değerleri geçerlidir."""
    _assert_valid(validator, _with_example(tails=tails), f"tails={tails}")


@pytest.mark.parametrize(
    "tails",
    [
        {"kind": "conventional", "arm_m": -0.01},
        {"kind": "conventional", "sweep_deg": "38"},
        {"kind": "conventional", "dihedral_deg": "2"},
        {"kind": "conventional", "taper": 0.09},
        {"kind": "conventional", "taper": 1.01},
        {"kind": "conventional", "thickness_ratio": 0.02},
        {"kind": "conventional", "thickness_ratio": 0.19},
        {"kind": "v_tail", "fin_cant_deg": -0.1},
        {"kind": "v_tail", "fin_cant_deg": 45.1},
        {"kind": "v_tail", "arm_m": 1.0, "bilinmeyen": 1},
        {"kind": "v_tail", "taper": 0.5, "fin_cant_deg": "30"},
    ],
)
def test_tails_v120_fields_invalid(validator: Draft202012Validator, tails: Any) -> None:
    """tails ek alanlarında aralık ihlali, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(validator, _with_example(tails=tails), f"tails={tails!r}")


# ------------------------------------------------------------------ fuselage.sections


def test_fuselage_sections_valid(validator: Draft202012Validator) -> None:
    """2 ve 16 kesit sınırları, eksik/negatif z_offset_m ve örnek geçerlidir."""
    sample = _sample()
    _assert_valid(validator, sample, "fuselage.sections (örnek)")
    two = [
        {"x_frac": 0, "width_m": 0.2, "height_m": 0.2},
        {"x_frac": 1, "width_m": 0.1, "height_m": 0.1, "z_offset_m": -0.05},
    ]
    _assert_valid(validator, _with_example(fuselage={"sections": two}), "2 kesit (sınır)")
    sixteen = [
        {"x_frac": index / 15, "width_m": 1.0 + 0.01 * index, "height_m": 1.0}
        for index in range(16)
    ]
    _assert_valid(
        validator, _with_example(fuselage={"sections": sixteen}), "16 kesit (üst sınır)"
    )


@pytest.mark.parametrize(
    "fuselage",
    [
        {"sections": [{"x_frac": 0.5, "width_m": 1.0, "height_m": 1.0}]},
        {
            "sections": [
                {"x_frac": 0.5, "width_m": 1.0, "height_m": 1.0}
                for _ in range(17)
            ]
        },
        {"sections": "kesitler"},
        {"sections": {"x_frac": 0.5, "width_m": 1.0, "height_m": 1.0}},
        {"sections": ["kesit"]},
        {"sections": [{"x_frac": -0.1, "width_m": 1.0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 1.01, "width_m": 1.0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": 0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": -1.0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": 1.0, "height_m": 0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"width_m": 1.0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": 1.0, "height_m": 1.0, "bilinmeyen": 1},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
        {"sections": [{"x_frac": 0.0, "width_m": "1.0", "height_m": 1.0},
                      {"x_frac": 1.0, "width_m": 1.0, "height_m": 1.0}]},
    ],
)
def test_fuselage_sections_invalid(validator: Draft202012Validator, fuselage: Any) -> None:
    """Kesit sayısı sınırı, aralık ihlali, eksik alan ve bilinmeyen anahtar reddedilir."""
    _assert_invalid(
        validator, _with_example(fuselage=fuselage), f"fuselage={fuselage!r}"
    )


# ------------------------------------------------------------------ propulsion (vector_deg / name)


@pytest.mark.parametrize(
    "propulsion",
    [
        {"units": [{"name": "motor_0"}]},
        {"units": [{"name": "motor_0", "vector_deg": [0, 0]}]},
        {"units": [{"name": "gimbal", "vector_deg": [-10.0, 15.5], "count": 1}]},
        {"layout": "pusher", "units": [
            {"name": "pusher_0", "position_m": [0.0, 0.0, 0.1], "thrust_n": 1200.0,
             "type": "piston", "count": 1, "vector_deg": [0.0, 0.0]}
        ]},
    ],
)
def test_propulsion_v120_fields_valid(
    validator: Draft202012Validator, propulsion: dict[str, Any]
) -> None:
    """units[].name ve units[].vector_deg opsiyoneldir; 2 sayılı vektör geçerlidir."""
    _assert_valid(validator, _with_example(propulsion=propulsion), f"propulsion={propulsion}")


@pytest.mark.parametrize(
    "propulsion",
    [
        {"units": [{"vector_deg": [0]}]},
        {"units": [{"vector_deg": [0, 0, 0]}]},
        {"units": [{"vector_deg": ["0", 0]}]},
        {"units": [{"vector_deg": 5}]},
        {"units": [{"vector_deg": "0,0"}]},
        {"units": [{"name": ""}]},
        {"units": [{"name": 7}]},
        {"units": [{"name": "motor_0", "bilinmeyen": 1}]},
        {"units": [{"vector_deg": [0, 0], "bilinmeyen": 1}]},
    ],
)
def test_propulsion_v120_fields_invalid(validator: Draft202012Validator, propulsion: Any) -> None:
    """vector_deg uzunluğu/türü, name türü ve bilinmeyen anahtar reddedilir."""
    _assert_invalid(
        validator, _with_example(propulsion=propulsion), f"propulsion={propulsion!r}"
    )


# ------------------------------------------------------------------ kapalı yeni bloklar


@pytest.mark.parametrize(
    "payload",
    [
        {"topology": {"layout": "canard", "bilinmeyen": 1}},
        {"morphing": {"axis": "twist", "bilinmeyen": 1}},
        {"mass_balance": {"cg_fraction": 0.3, "bilinmeyen": 1}},
        {"control_surfaces": [
            {"name": "elevon", "kind": "elevon", "surface": "wing", "bilinmeyen": 1}
        ]},
    ],
)
def test_new_blocks_reject_unknown_keys(
    validator: Draft202012Validator, payload: dict[str, Any]
) -> None:
    """Yeni kök bloklar ve control_surfaces öğeleri kapalıdır (additionalProperties: false)."""
    _assert_invalid(validator, _with_example(**payload), f"{payload!r} bilinmeyen anahtar")


def test_schema_closed_blocks_declared() -> None:
    """topology, control_surfaces öğesi, morphing ve mass_balance kapalı olduğunu ilan eder."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    props = schema["properties"]
    assert props["topology"].get("additionalProperties") is False
    assert props["control_surfaces"]["items"].get("additionalProperties") is False
    assert props["morphing"].get("additionalProperties") is False
    assert props["mass_balance"].get("additionalProperties") is False
    assert props["planform"]["properties"]["winglet"].get("additionalProperties") is False
    assert props["planform"]["properties"]["stations"]["items"]["properties"]["airfoil"].get(
        "oneOf"
    )


# ------------------------------------------------------------------ AircraftDefinition kayıpsız tur


def test_definition_example_output_byte_equal() -> None:
    """Varsayılan örnek çıktısı v1.0.0 örneğiyle bayt-eşittir (yeni alanlar None → yazılmaz)."""
    example: dict[str, Any] = _load_json(EXAMPLE_PATH)
    definition = AircraftDefinition.example()
    payload = definition.to_dict()
    assert payload == example
    assert json.dumps(payload, ensure_ascii=False) == json.dumps(example, ensure_ascii=False)
    assert set(payload) == {"aircraft_id", "generation", "geometry", "mass", "engine"}
    assert definition.topology is None and definition.control_surfaces is None
    assert definition.morphing is None and definition.mass_balance is None
    assert definition.extra == {}


def test_definition_v120_sample_roundtrip_lossless(
    validator: Draft202012Validator,
) -> None:
    """Genom v2 örneği tipli alanlara çözülür, to_dict örnekle birebir eşleşir ve tur kayıpsız."""
    sample = _sample()
    definition = AircraftDefinition.from_dict(sample)
    assert definition.topology == sample["topology"]
    assert definition.control_surfaces == sample["control_surfaces"]
    assert definition.morphing == sample["morphing"]
    assert definition.mass_balance == sample["mass_balance"]
    assert definition.extra == {}
    output = definition.to_dict()
    assert output == sample
    assert json.dumps(output, ensure_ascii=False) == json.dumps(sample, ensure_ascii=False)
    _assert_valid(validator, output, "v1.2 örnek to_dict")
    roundtrip = AircraftDefinition.from_dict(output)
    assert roundtrip == definition
    assert roundtrip.to_dict() == output
    assert AircraftDefinition.from_dict(roundtrip.to_dict()) == roundtrip


@pytest.mark.parametrize("block", ["topology", "morphing", "mass_balance"])
def test_definition_dict_blocks_none_omitted_set_roundtrip(block: str) -> None:
    """Yeni sözlük blokları None iken yazılmaz; set edilince turda korunur, derin kopyalanır."""
    base = AircraftDefinition.example()
    assert getattr(base, block) is None
    assert block not in base.to_dict()

    value: dict[str, Any] = {"ornek": [1, 2, {"x": 0.5}]}
    definition = replace(base, **{block: value})
    payload = definition.to_dict()
    assert payload[block] == value
    assert definition.to_dict() is not payload
    parsed = AircraftDefinition.from_dict(payload)
    assert getattr(parsed, block) == value
    assert parsed.to_dict() == payload

    value["ornek"].append("sonradan")
    assert getattr(definition, block) == {"ornek": [1, 2, {"x": 0.5}]}
    payload[block]["ornek"].append("çıktı")
    assert getattr(parsed, block) == {"ornek": [1, 2, {"x": 0.5}]}

    for bad in (["sözlük-değil"], "sözlük-değil", 5, ("demet",)):
        with pytest.raises(ValueError, match=block):
            replace(base, **{block: bad})


def test_definition_control_surfaces_list_roundtrip_and_type_validation(
    validator: Draft202012Validator,
) -> None:
    """control_surfaces yalnız sözlük listesidir; None iken yazılmaz, değilse ValueError."""
    # base_model to_dict dışıdır (v1.0.0 davranışı); tur karşılaştırması için sözlükten başla.
    base = AircraftDefinition.from_dict(_load_json(EXAMPLE_PATH))
    assert base.control_surfaces is None
    assert "control_surfaces" not in base.to_dict()

    surfaces: list[dict[str, Any]] = [
        {"name": "elevon_left", "kind": "elevon", "surface": "wing", "side": "left",
         "mix": {"elevator": 0.6, "aileron": -0.6}},
        {"name": "elevon_right", "kind": "elevon", "surface": "wing", "side": "right",
         "mix": {"elevator": 0.6, "aileron": 0.6}},
    ]
    definition = replace(base, control_surfaces=surfaces)
    payload = definition.to_dict()
    assert payload["control_surfaces"] == surfaces
    _assert_valid(validator, payload, "control_surfaces to_dict")
    parsed = AircraftDefinition.from_dict(payload)
    assert parsed.control_surfaces == surfaces
    assert parsed.to_dict() == payload
    assert AircraftDefinition.from_dict(parsed.to_dict()) == parsed

    # Dış liste/sözlük mutasyonu tanımı etkilemez (derin kopya).
    surfaces[0]["mix"]["elevator"] = 2.0
    assert definition.control_surfaces is not None
    assert definition.control_surfaces[0]["mix"]["elevator"] == 0.6
    payload["control_surfaces"][1]["side"] = "left"
    assert parsed.control_surfaces is not None
    assert parsed.control_surfaces[1]["side"] == "right"

    # Boş liste geçerlidir ve yazılır (None'dan farklı).
    empty = replace(base, control_surfaces=[])
    assert empty.to_dict()["control_surfaces"] == []
    assert AircraftDefinition.from_dict(empty.to_dict()) == empty

    for bad in ({"name": "elevon"}, "elevon", 5, ("elevon",)):
        with pytest.raises(ValueError, match="control_surfaces"):
            replace(base, control_surfaces=bad)  # type: ignore[arg-type]
    for bad_list in (["elevon"], [{"name": "elevon"}, "ikinci"], [None]):
        with pytest.raises(ValueError, match="control_surfaces"):
            replace(base, control_surfaces=bad_list)  # type: ignore[arg-type]
    raw = _load_json(EXAMPLE_PATH)
    raw["control_surfaces"] = {"name": "elevon"}
    with pytest.raises(ValueError, match="control_surfaces"):
        AircraftDefinition.from_dict(raw)


def test_definition_new_blocks_do_not_leak_to_extra(
    validator: Draft202012Validator,
) -> None:
    """Yeni bloklar tipli alanlara gider, extra'ya düşmez; bilinmeyen anahtar extra'da kalır."""
    raw = _load_json(EXAMPLE_PATH)
    raw["topology"] = {"layout": "canard"}
    raw["control_surfaces"] = [{"name": "canard_l", "kind": "canard", "surface": "canard"}]
    raw["morphing"] = {"enabled": False}
    raw["mass_balance"] = {"cg_fraction": 0.3}
    raw["future_block"] = {"x": 1}
    definition = AircraftDefinition.from_dict(raw)
    assert definition.extra == {"future_block": {"x": 1}}
    assert definition.topology == {"layout": "canard"}
    assert definition.control_surfaces == [
        {"name": "canard_l", "kind": "canard", "surface": "canard"}
    ]
    assert definition.morphing == {"enabled": False}
    assert definition.mass_balance == {"cg_fraction": 0.3}
    output = definition.to_dict()
    assert output == raw
    assert AircraftDefinition.from_dict(output) == definition
    _assert_valid(validator, output, "yeni bloklar + bilinmeyen kök anahtar")

    base = AircraftDefinition.example()
    for reserved in ("topology", "control_surfaces", "morphing", "mass_balance"):
        with pytest.raises(ValueError, match="extra"):
            replace(base, extra={reserved: {}})


# ------------------------------------------------------------------ limit_box (W11)


def test_limit_box_allows_tailless_tail_volume_ratio_zero() -> None:
    """W11: tail_volume_ratio alt sınırı 0.0; tailless tanım limit kutusunu ihlal etmez."""
    assert DEFAULT_LIMIT_BOX.tail_volume_ratio == (0.0, 1.2)
    assert DEFAULT_LIMIT_BOX.wingspan_m == (8.0, 20.0)
    assert DEFAULT_LIMIT_BOX.wing_area_m2 == (20.0, 40.0)
    assert DEFAULT_LIMIT_BOX.sweep_deg == (0.0, 45.0)
    assert DEFAULT_LIMIT_BOX.gear_height_m == (1.2, 2.6)
    assert DEFAULT_LIMIT_BOX.cg_fraction == (0.25, 0.40)
    assert DEFAULT_LIMIT_BOX.control_surface_scale == (0.6, 1.6)

    definition = AircraftDefinition.from_dict(_sample())
    assert definition.geometry.tail_volume_ratio == 0.0
    assert definition.validate_limits(DEFAULT_LIMIT_BOX) == []

    # Küçük pozitif değer artık 0.5'e yukarı kırpılmaz (alt sınır 0.0).
    clamped = DEFAULT_LIMIT_BOX.clamp({"geometry": {"tail_volume_ratio": 0.2}})
    assert clamped["geometry"]["tail_volume_ratio"] == pytest.approx(0.2)
