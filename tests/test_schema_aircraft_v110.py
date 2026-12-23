"""aircraft_def.schema.json 1.1.0 ve ``AircraftDefinition`` kayıpsız tur testleri (A10).

W10 kapsamındaki geriye-uyumlu **minor** sürüm artışı (1.0.0 -> 1.1.0):

* ``morph_genes`` (opsiyonel, kapalı blok; sınırlar ``MorphGenes`` ile birebir),
* ``geometry.tail_volume_ratio`` ``exclusiveMinimum: 0`` → ``minimum: 0``
  (tailless / kuyruksuz uçakta 0 geçerli),
* yeni opsiyonel bloklar: ``planform``, ``tails``, ``propulsion``, ``fuselage``,
* ``engine.spool_tau_s`` / ``engine.sfc_scale`` opsiyonel motor alanları.

Tüm eklemeler opsiyoneldir; v1.0.0 örneği ve tüm eski üretimler 1.1.0 şeması
altında geçerli kalır. ``AircraftDefinition`` turu yeni blokları, motor
kollarını, ``morph_genes``'i ve tanınmayan kök anahtarları (``extra``)
kayıpsız taşır: ``from_dict(d.to_dict()) == d``.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from airframe.definition import AircraftDefinition, Engine

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "aircraft_def.schema.json"
EXAMPLE_PATH: Path = REPO_ROOT / "contracts" / "examples" / "aircraft_def.example.json"
SAMPLE_PATH: Path = REPO_ROOT / "tests" / "data" / "aircraft_def_v110_sample.json"

#: v1.0.0'daki required kümeleri (sürüm kuralı: v1.1.0'da değişmedi).
V100_REQUIRED: dict[str, frozenset[str]] = {
    "": frozenset({"aircraft_id", "generation", "geometry", "mass", "engine"}),
    "properties/geometry": frozenset(
        {"wingspan_m", "wing_area_m2", "sweep_deg", "tail_volume_ratio", "gear_height_m"}
    ),
    "properties/mass": frozenset({"empty_kg", "mtow_kg"}),
    "properties/engine": frozenset({"type", "count", "max_thrust_n"}),
}

TAIL_KINDS: tuple[str, ...] = (
    "conventional",
    "t_tail",
    "v_tail",
    "canard",
    "three_surface",
    "tailless",
)

VALID_MORPH_GENES: tuple[dict[str, float], ...] = (
    {},
    {"camber": 0.0},
    {"camber": 0.09},
    {"camber_pos": 0.2},
    {"camber_pos": 0.6},
    {"thickness": 0.05},
    {"thickness": 0.20},
    {"taper": 0.25},
    {"taper": 1.0},
    {"tip_twist_deg": -10.0},
    {"tip_twist_deg": 5.0},
    {"camber": 0.02, "taper": 0.35, "tip_twist_deg": -3.5},
)

INVALID_MORPH_GENES: tuple[Any, ...] = (
    {"camber": 9},
    {"camber": 0.10},
    {"camber": -0.01},
    {"camber_pos": 0.19},
    {"camber_pos": 0.61},
    {"thickness": 0.04},
    {"thickness": 0.21},
    {"taper": 0.24},
    {"taper": 1.01},
    {"tip_twist_deg": -10.1},
    {"tip_twist_deg": 5.1},
    {"camber": 0.02, "bilinmeyen": 1.0},
    {"airfoil": "naca2412"},
    {"camber": "0.02"},
    {"camber": None},
    "naca2412",
    [0.02],
)


def _load_json(path: Path) -> Any:
    """Verilen JSON dosyasını UTF-8 olarak okuyup çözümlenmiş değer döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    """1.1.0 şemasını yükleyip draft 2020-12 doğrulayıcı döndürür."""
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
    node: Any = schema
    if not path:
        return node
    for part in path.split("/"):
        node = node[part]
    assert isinstance(node, dict)
    return node


def _with_payload(_validator: Draft202012Validator, **overrides: Any) -> dict[str, Any]:
    """v1.0.0 örneğini verilen güncellemelerle kopyalar (geçerlilik testleri için)."""
    payload: dict[str, Any] = _load_json(EXAMPLE_PATH)
    for key, value in overrides.items():
        if key == "geometry":
            payload["geometry"] = {**payload["geometry"], **value}
        elif key == "engine":
            payload["engine"] = {**payload["engine"], **value}
        else:
            payload[key] = value
    return payload


# ------------------------------------------------------------------ sürüm ve geriye uyum


def test_version_is_1_1_0(validator: Draft202012Validator) -> None:
    """Şema sürümü sözleşme kaydıyla aynı olmalıdır (v1.1.0 → v1.2.0 additive; W11).

    Dosya v1.1.0 test paketidir; W11'de şema additive olarak 1.2.0'a yükseldiği
    için pin artık ``contracts/versions.json`` güncel sürümüyle karşılaştırılır
    (v1.1.0 örnekleri ve blokları geçerli kalır — bkz. ``test_schema_aircraft_v120``).
    """
    versions: dict[str, Any] = _load_json(REPO_ROOT / "contracts" / "versions.json")
    assert validator.schema.get("x-version") == versions["aircraft_def"]["current"]
    assert validator.schema.get("x-version") == "1.2.0"


def test_required_unchanged_from_v100() -> None:
    """Kök ve mevcut alt blokların required kümeleri v1.0.0 ile birebir aynı kalır."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    for path, expected in V100_REQUIRED.items():
        node = _node_at(schema, path)
        assert set(node.get("required", [])) == set(expected), f"required değişmiş: {path}"


def test_tail_volume_ratio_uses_minimum_zero() -> None:
    """tail_volume_ratio exclusiveMinimum:0 yerine minimum:0 taşır (gevşeme)."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    spec = schema["properties"]["geometry"]["properties"]["tail_volume_ratio"]
    assert spec.get("minimum") == 0
    assert "exclusiveMinimum" not in spec


def test_v100_committed_example_still_valid(validator: Draft202012Validator) -> None:
    """Commit'lenmiş v1.0.0 era örnek 1.1.0 şemasında geçerli kalmalıdır."""
    _assert_valid(validator, _load_json(EXAMPLE_PATH), "contracts/examples/aircraft_def.example")


def test_v110_sample_valid(validator: Draft202012Validator) -> None:
    """Yeni blokların tamamını kullanan v1.1.0 örneği şemaya tam uymalıdır."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "tests/data/aircraft_def_v110_sample.json")
    for block in ("morph_genes", "planform", "tails", "propulsion", "fuselage"):
        assert block in sample, f"örnekte {block} bloğu eksik"
    assert sample["geometry"]["tail_volume_ratio"] == 0.0


# ------------------------------------------------------------------ tail_volume_ratio


def test_tail_volume_ratio_zero_and_positive_valid(validator: Draft202012Validator) -> None:
    """Tailless için 0 ve olağan pozitif değer geçerlidir."""
    _assert_valid(
        validator,
        _with_payload(validator, geometry={"tail_volume_ratio": 0}),
        "tail_volume_ratio=0",
    )
    _assert_valid(
        validator,
        _with_payload(validator, geometry={"tail_volume_ratio": 0.72}),
        "tail_volume_ratio=0.72",
    )


def test_tail_volume_ratio_negative_invalid(validator: Draft202012Validator) -> None:
    """Negatif kuyruk hacim oranı reddedilmelidir."""
    _assert_invalid(
        validator,
        _with_payload(validator, geometry={"tail_volume_ratio": -0.01}),
        "tail_volume_ratio=-0.01",
    )


# ------------------------------------------------------------------ morph_genes


@pytest.mark.parametrize("genes", VALID_MORPH_GENES)
def test_morph_genes_valid(validator: Draft202012Validator, genes: dict[str, float]) -> None:
    """morph_genes opsiyonel ve kapalı bloktur; sınır değerleri ve kısmi sözlük geçerlidir."""
    _assert_valid(validator, _with_payload(validator, morph_genes=genes), f"morph_genes={genes}")


def test_morph_genes_full_sample_valid(validator: Draft202012Validator) -> None:
    """Beş genin tamamı sınırlar içinde geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "tam morph_genes")


@pytest.mark.parametrize("genes", INVALID_MORPH_GENES)
def test_morph_genes_invalid(validator: Draft202012Validator, genes: Any) -> None:
    """Sınır dışı değer, bilinmeyen anahtar ve yanlış tür reddedilmelidir."""
    _assert_invalid(validator, _with_payload(validator, morph_genes=genes), f"morph_genes={genes!r}")


# ------------------------------------------------------------------ planform


def test_planform_valid(validator: Draft202012Validator) -> None:
    """İstasyonlu planform, dihedral ve minimal blok geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "planform (örnek)")
    _assert_valid(validator, _with_payload(validator, planform={}), "planform={}")
    _assert_valid(
        validator,
        _with_payload(validator, planform={"dihedral_deg": 3.0}),
        "planform yalnız dihedral",
    )
    minimal_station = {"stations": [{"y_frac": 0.0, "chord_m": 2.0}]}
    _assert_valid(validator, _with_payload(validator, planform=minimal_station), "minimal istasyon")
    edge_station = {
        "stations": [
            {"y_frac": 0, "chord_m": 1e-3, "le_x_m": -0.5, "z_m": -0.1, "twist_deg": 2.0,
             "airfoil": "naca0012"},
            {"y_frac": 1, "chord_m": 3.0, "le_x_m": 1.2, "z_m": 0.3, "twist_deg": -2.0,
             "airfoil": "kulfan_2412"},
        ]
    }
    _assert_valid(validator, _with_payload(validator, planform=edge_station), "sınır istasyonları")


@pytest.mark.parametrize(
    "planform",
    [
        {"stations": [{"y_frac": -0.1, "chord_m": 2.0}]},
        {"stations": [{"y_frac": 1.01, "chord_m": 2.0}]},
        {"stations": [{"y_frac": 0.5, "chord_m": 0.0}]},
        {"stations": [{"y_frac": 0.5, "chord_m": -1.0}]},
        {"stations": [{"y_frac": 0.5, "chord_m": 2.0, "airfoil": 2412}]},
        {"stations": [{"y_frac": 0.5, "chord_m": 2.0, "bilinmeyen": 1.0}]},
        {"stations": "kök-uca"},
        {"stations": [{"y_frac": 0.5, "chord_m": 2.0}], "bilinmeyen": 1.0},
        {"dihedral_deg": "3"},
        "planform",
    ],
)
def test_planform_invalid(validator: Draft202012Validator, planform: Any) -> None:
    """Sınır dışı y_frac, pozitif olmayan kord, bilinmeyen anahtar ve yanlış tür reddedilir."""
    _assert_invalid(validator, _with_payload(validator, planform=planform), f"planform={planform!r}")


# ------------------------------------------------------------------ tails


@pytest.mark.parametrize("kind", TAIL_KINDS)
def test_tails_kinds_valid(validator: Draft202012Validator, kind: str) -> None:
    """Altı kuyruk düzeni türünün tamamı geçerlidir (tailless alanları 0 ile)."""
    tails = {
        "kind": kind,
        "hstab_area_m2": 0.0,
        "vstab_area_m2": 0.0,
        "canard_area_m2": 0.0,
        "span_m": 0.0,
    }
    if kind != "tailless":
        tails["hstab_area_m2"] = 4.5
        tails["vstab_area_m2"] = 2.0
        tails["span_m"] = 4.0
    _assert_valid(validator, _with_payload(validator, tails=tails), f"tails kind={kind}")


def test_tails_invalid(validator: Draft202012Validator) -> None:
    """Bilinmeyen kuyruk türü, negatif alan ve bilinmeyen anahtar reddedilir."""
    for tails in (
        {"kind": "twin_boom"},
        {"kind": "conventional", "hstab_area_m2": -1.0},
        {"kind": "canard", "canard_area_m2": -0.1},
        {"kind": "t_tail", "span_m": -2.0},
        {"kind": "v_tail", "bilinmeyen": 1.0},
        "tailless",
    ):
        _assert_invalid(validator, _with_payload(validator, tails=tails), f"tails={tails!r}")


# ------------------------------------------------------------------ propulsion


def test_propulsion_valid(validator: Draft202012Validator) -> None:
    """Birim listesi, sayı/vektör konum ve minimal blok geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "propulsion (örnek)")
    _assert_valid(validator, _with_payload(validator, propulsion={}), "propulsion={}")
    scalar_position = {
        "layout": "pusher",
        "units": [{"position_m": 0.5, "thrust_n": 1200.0, "type": "piston", "count": 1}],
    }
    _assert_valid(
        validator, _with_payload(validator, propulsion=scalar_position), "skaler position_m"
    )
    zero_thrust = {"units": [{"position_m": [0.0, 0.0, 0.0], "thrust_n": 0.0}]}
    _assert_valid(validator, _with_payload(validator, propulsion=zero_thrust), "itkisiz birim")


def test_propulsion_invalid(validator: Draft202012Validator) -> None:
    """Adet < 1, negatif itki, geçersiz konum ve bilinmeyen anahtar reddedilir."""
    for propulsion in (
        {"units": [{"position_m": [0.0, 0.0, 0.0], "thrust_n": 1000.0, "count": 0}]},
        {"units": [{"position_m": [0.0, 0.0, 0.0], "thrust_n": -5.0}]},
        {"units": [{"position_m": "burun", "thrust_n": 1000.0}]},
        {"units": [{"position_m": [0.0, "bir", 0.0], "thrust_n": 1000.0}]},
        {"units": [{"position_m": [0.0, 0.0, 0.0], "bilinmeyen": 1}]},
        {"layout": 7},
        "twin",
    ):
        _assert_invalid(
            validator, _with_payload(validator, propulsion=propulsion), f"propulsion={propulsion!r}"
        )


# ------------------------------------------------------------------ fuselage


def test_fuselage_valid(validator: Draft202012Validator) -> None:
    """Gövde zarf ölçüleri ve boş blok geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "fuselage (örnek)")
    _assert_valid(validator, _with_payload(validator, fuselage={}), "fuselage={}")
    _assert_valid(
        validator,
        _with_payload(validator, fuselage={"length_m": 12.8}),
        "tek ölçülü fuselage",
    )


def test_fuselage_invalid(validator: Draft202012Validator) -> None:
    """Pozitif olmayan ölçü ve bilinmeyen anahtar reddedilir."""
    for fuselage in (
        {"length_m": 0.0},
        {"max_width_m": -1.0},
        {"max_height_m": 0},
        {"length_m": 12.8, "bilinmeyen": 1.0},
        {"length_m": "12.8"},
        [12.8, 1.6, 1.9],
    ):
        _assert_invalid(
            validator, _with_payload(validator, fuselage=fuselage), f"fuselage={fuselage!r}"
        )


@pytest.mark.parametrize("block", ["planform", "tails", "propulsion", "fuselage", "morph_genes"])
def test_new_blocks_reject_unknown_keys(
    validator: Draft202012Validator, block: str
) -> None:
    """Yeni blokların tamamı kapalıdır (additionalProperties: false)."""
    payload = _with_payload(validator, **{block: {"bilinmeyen": 1}})
    _assert_invalid(validator, payload, f"{block} bilinmeyen anahtar")


# ------------------------------------------------------------------ AircraftDefinition kayıpsız tur


def _sample_payload() -> dict[str, Any]:
    """v1.1.0 örnek sözlüğünün bağımsız kopyasını döndürür."""
    payload: dict[str, Any] = _load_json(SAMPLE_PATH)
    return copy.deepcopy(payload)


def test_definition_example_output_byte_equal() -> None:
    """Varsayılan örnek çıktısı v1.0.0 örneğiyle bayt-eşittir (yeni alanlar None → yazılmaz)."""
    example: dict[str, Any] = _load_json(EXAMPLE_PATH)
    definition = AircraftDefinition.example()
    payload = definition.to_dict()
    assert payload == example
    assert json.dumps(payload, ensure_ascii=False) == json.dumps(example, ensure_ascii=False)
    assert set(payload) == {"aircraft_id", "generation", "geometry", "mass", "engine"}
    assert set(payload["engine"]) == {"type", "count", "max_thrust_n"}
    assert definition.planform is None and definition.tails is None
    assert definition.propulsion is None and definition.fuselage is None
    assert definition.extra == {}


def test_definition_roundtrip_lossless_with_all_v110_fields(
    validator: Draft202012Validator,
) -> None:
    """Yeni bloklar + spool/sfc + morph_genes + bilinmeyen kök anahtarlar kayıpsız döner."""
    payload = _sample_payload()
    # W11 (v1.2.0): bu üç blok artık tipli alanlardır; değerler v1.2 şemasına uygun
    # olmalı (çıktı yine şema doğrulamalı). Bilinmeyen anahtar kaybı ``extra``
    # testinde ayrıca sınanır.
    payload["control_surfaces"] = [
        {
            "name": "elevon_l",
            "kind": "elevon",
            "surface": "wing",
            "side": "left",
            "span_frac": [0.55, 0.95],
            "chord_frac": [0.7, 0.98],
            "deflection_max_deg": 20,
        }
    ]
    payload["topology"] = {"layout": "flying_wing"}
    payload["morphing"] = {"enabled": True, "axis": "twist", "range_deg": 3.0}

    definition = AircraftDefinition.from_dict(payload)

    assert definition.planform == payload["planform"]
    assert definition.tails == payload["tails"]
    assert definition.propulsion == payload["propulsion"]
    assert definition.fuselage == payload["fuselage"]
    assert definition.engine.spool_tau_s == pytest.approx(0.85)
    assert definition.engine.sfc_scale == pytest.approx(1.05)
    assert definition.morph_genes == payload["morph_genes"]
    # W11: v1.2 blokları tipli alanlarda; extra boş kalır.
    assert definition.control_surfaces == payload["control_surfaces"]
    assert definition.topology == payload["topology"]
    assert definition.morphing == payload["morphing"]
    assert definition.extra == {}

    output = definition.to_dict()
    assert output["engine"]["spool_tau_s"] == pytest.approx(0.85)
    assert output["engine"]["sfc_scale"] == pytest.approx(1.05)
    assert output["planform"] == payload["planform"]
    assert output["tails"] == payload["tails"]
    assert output["propulsion"] == payload["propulsion"]
    assert output["fuselage"] == payload["fuselage"]
    assert output["control_surfaces"] == payload["control_surfaces"]
    assert output["topology"] == payload["topology"]
    assert output["morphing"] == payload["morphing"]
    assert "base_model" not in output
    _assert_valid(validator, output, "tanım to_dict çıktısı")

    roundtrip = AircraftDefinition.from_dict(definition.to_dict())
    assert roundtrip == definition
    assert roundtrip.to_dict() == output
    assert AircraftDefinition.from_dict(roundtrip.to_dict()) == roundtrip


def test_definition_roundtrip_from_sample_matches_source(
    validator: Draft202012Validator,
) -> None:
    """Şema örneği doğrudan tanıma dönüşür ve to_dict örnekle birebir eşleşir."""
    payload = _sample_payload()
    definition = AircraftDefinition.from_dict(payload)
    assert definition.to_dict() == payload
    assert AircraftDefinition.from_dict(definition.to_dict()) == definition
    _assert_valid(validator, definition.to_dict(), "örnek to_dict")


def test_definition_engine_spool_and_sfc_optional_roundtrip(
    validator: Draft202012Validator,
) -> None:
    """spool_tau_s/sfc_scale yalnız set edilmişse motor bloğuna yazılır; None ise yazılmaz."""
    base = AircraftDefinition.example()
    assert base.engine.spool_tau_s is None and base.engine.sfc_scale is None
    assert "spool_tau_s" not in base.to_dict()["engine"]

    spool_only = replace(base, engine=Engine(
        type="turbofan", count=2, max_thrust_n=76000.0, spool_tau_s=0.85
    ))
    engine_payload = spool_only.to_dict()["engine"]
    assert engine_payload["spool_tau_s"] == pytest.approx(0.85)
    assert "sfc_scale" not in engine_payload
    _assert_valid(validator, spool_only.to_dict(), "yalnız spool_tau_s")

    sfc_only = replace(base, engine=Engine(
        type="turbofan", count=2, max_thrust_n=76000.0, sfc_scale=1.1
    ))
    engine_payload = sfc_only.to_dict()["engine"]
    assert engine_payload["sfc_scale"] == pytest.approx(1.1)
    assert "spool_tau_s" not in engine_payload
    _assert_valid(validator, sfc_only.to_dict(), "yalnız sfc_scale")

    both = replace(base, engine=Engine(
        type="turbofan", count=2, max_thrust_n=76000.0, spool_tau_s=0.85, sfc_scale=1.05
    ))
    parsed = AircraftDefinition.from_dict(both.to_dict())
    assert parsed.engine == both.engine
    assert parsed.to_dict()["engine"] == both.to_dict()["engine"]
    assert parsed.base_model == ""  # base_model to_dict dışıdır (v1.0.0 davranışı)
    _assert_valid(validator, both.to_dict(), "spool + sfc")

    with pytest.raises(ValueError, match="spool_tau_s"):
        Engine(type="turbofan", count=2, max_thrust_n=76000.0, spool_tau_s=0.0)
    with pytest.raises(ValueError, match="sfc_scale"):
        Engine(type="turbofan", count=2, max_thrust_n=76000.0, sfc_scale=-1.0)


@pytest.mark.parametrize("block", ["planform", "tails", "propulsion", "fuselage"])
def test_definition_optional_blocks_none_omitted_set_roundtrip(block: str) -> None:
    """Opsiyonel blok None iken yazılmaz; set edilince to_dict/from_dict turunda korunur."""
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
    # Dış sözlük mutasyonu tanımı etkilemez (derin kopya).
    value["ornek"].append("sonradan")
    assert getattr(definition, block) == {"ornek": [1, 2, {"x": 0.5}]}
    # to_dict çıktısı mutasyonu da tanımı etkilemez.
    payload[block]["ornek"].append("çıktı")
    assert getattr(parsed, block) == {"ornek": [1, 2, {"x": 0.5}]}

    with pytest.raises(ValueError, match=block):
        replace(base, **{block: ["sözlük-değil"]})


def test_definition_tail_volume_ratio_zero_accepted_negative_rejected() -> None:
    """tail_volume_ratio=0 (tailless) tanımda kabul edilir; negatif reddedilir."""
    base = AircraftDefinition.example()
    zero = replace(base, geometry=replace(base.geometry, tail_volume_ratio=0.0))
    assert zero.geometry.tail_volume_ratio == 0.0
    payload = zero.to_dict()
    assert payload["geometry"]["tail_volume_ratio"] == 0.0
    parsed = AircraftDefinition.from_dict(payload)
    assert parsed.geometry.tail_volume_ratio == 0.0
    assert parsed.to_dict() == payload
    assert AircraftDefinition.from_dict(parsed.to_dict()) == parsed

    with pytest.raises(ValueError, match="tail_volume_ratio"):
        replace(base.geometry, tail_volume_ratio=-0.01)
    with pytest.raises(ValueError, match="tail_volume_ratio"):
        AircraftDefinition.from_dict(
            {**payload, "geometry": {**payload["geometry"], "tail_volume_ratio": -0.01}}
        )


def test_definition_morph_genes_partial_normalized_and_invalid_rejected() -> None:
    """Kısmi morph_genes kanonik 5-gen'e tamamlanır; sınır dışı değer ValueError verir."""
    # base_model to_dict dışıdır (v1.0.0 davranışı); kayıpsız tur için sözlükten başla.
    base = AircraftDefinition.from_dict(_load_json(EXAMPLE_PATH))
    partial = replace(base, morph_genes={"camber": 0.02, "taper": 0.35})
    assert partial.morph_genes == {
        "camber": 0.02,
        "camber_pos": 0.4,
        "thickness": 0.12,
        "taper": 0.35,
        "tip_twist_deg": 0.0,
    }
    assert AircraftDefinition.from_dict(partial.to_dict()) == partial
    # Şema sınırı ile tanım sınırı aynı: camber 9 ikisinde de geçersiz.
    with pytest.raises(ValueError, match="morph_genes"):
        replace(base, morph_genes={"camber": 9})
    with pytest.raises(ValueError, match="morph_genes"):
        replace(base, morph_genes={"bilinmeyen": 1.0})


def test_definition_extra_rejects_reserved_keys_and_non_dict() -> None:
    """extra ayrılmış sözleşme anahtarlarını ve sözlük olmayan değeri reddeder."""
    base = AircraftDefinition.example()
    for reserved in ("aircraft_id", "geometry", "mass", "engine", "planform", "morph_genes"):
        with pytest.raises(ValueError, match="extra"):
            replace(base, extra={reserved: 1})
    with pytest.raises(ValueError, match="extra"):
        replace(base, extra=["x"])  # type: ignore[arg-type]


def test_definition_extra_preserved_without_mutating_source() -> None:
    """Bilinmeyen kök anahtarlar from_dict'te extra'ya derin kopyalanır; to_dict geri yazar."""
    raw: dict[str, Any] = _load_json(EXAMPLE_PATH)
    # W11: "topology" v1.2.0'da tipli alan oldu; bilinmeyen kök anahtar örneği
    # gelecekteki bir blok adıyla sınanır (extra kayıpsız taşınır).
    raw["future_block"] = {"layout": "canard", "surfaces": [{"id": "canard_l"}]}
    definition = AircraftDefinition.from_dict(raw)
    raw["future_block"]["surfaces"][0]["id"] = "degisti"
    assert definition.extra["future_block"]["surfaces"][0]["id"] == "canard_l"
    output = definition.to_dict()
    assert output["future_block"] == {"layout": "canard", "surfaces": [{"id": "canard_l"}]}
    output["future_block"]["layout"] = "degisti"
    assert definition.extra["future_block"]["layout"] == "canard"
    assert AircraftDefinition.from_dict(definition.to_dict()) == definition
