"""scenario.schema.json 1.3.0 (W12 D2) — ``wind.turbulence`` opsiyonel bloğu.

v1.3.0 geriye-uyumlu minor sürüm artışıdır: ``wind`` altına kapalı
(``additionalProperties: false``) opsiyonel ``turbulence`` nesnesi eklendi:

* ``model`` — enum ``["dryden"]``, varsayılan ``"dryden"`` (tek desteklenen
  model; MIL-F-8785C / MIL-HDBK-1797 biçimi),
* ``intensity`` — sayı ≥ 0, **zorunlu** (dikey rüzgâr bileşeninin standart
  sapması σ_w, knot; 0 = türbülans yok),
* ``seed`` — negatif olmayan tam sayı, opsiyonel (verilmezse senaryonun kök
  ``seed`` alanı kullanılır; tüketici:
  ``runner_jsbsim/turbulence.py::turbulence_from_scenario``).

``required`` listeleri (kök ve ``wind``) büyümedi; v1.0.0/v1.1.0/v1.2.0
üretimleri bu şema altında geçerli kalır (blok yoksa eski sinüs rüzgâr/gust/
shear modeli bayt-eşit).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from scenarios.mission import gen_mission_scenarios, phases_to_schema

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "scenario.schema.json"
VERSIONS_PATH: Path = REPO_ROOT / "contracts" / "versions.json"
EXAMPLE_V100_PATH: Path = REPO_ROOT / "contracts" / "examples" / "scenario.example.json"
SAMPLES_V100_PATH: Path = REPO_ROOT / "tests" / "data" / "scenarios_v100_samples.json"


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _errors(validator: Draft202012Validator, instance: Any) -> list[Any]:
    return sorted(validator.iter_errors(instance), key=lambda err: list(err.path))


def _base_scenario() -> dict[str, Any]:
    """v1.2.0 alanlarını (payload, descent, phases, engine_scope) taşıyan taban kayıt."""
    return {
        "scenario_id": "sc_v130_base",
        "seed": 44,
        "profile": "full_mission",
        "wind": {
            "speed_kt": 16.34,
            "direction_deg": 195.11,
            "gust_kt": 2.5,
            "shear": {"enabled": True, "top_alt_m": 600.0},
        },
        "mass_kg": 12000.0,
        "cg_offset_m": 0.05,
        "payload": {"margin_kg": 400.0},
        "failure": {
            "type": "engine",
            "onset_phase": "descent",
            "severity": 0.7,
            "engine_scope": "single",
        },
        "phases": phases_to_schema(),
    }


def _with_turbulence(turbulence: Any) -> dict[str, Any]:
    scenario = copy.deepcopy(_base_scenario())
    scenario["wind"]["turbulence"] = turbulence
    return scenario


def test_version_is_1_3_0_and_versions_json_updated(validator: Draft202012Validator) -> None:
    """Şema x-version 1.3.0; versions.json current 1.3.0, min_accepted 1.0.0."""
    assert validator.schema.get("x-version") == "1.3.0"
    versions = _load_json(VERSIONS_PATH)
    assert versions["scenario"] == {"current": "1.3.0", "min_accepted": "1.0.0"}


def test_turbulence_schema_shape_closed_and_optional() -> None:
    """``wind.turbulence`` kapalı nesne; intensity zorunlu, model/seed opsiyonel."""
    schema = _load_json(SCHEMA_PATH)
    wind = schema["properties"]["wind"]
    assert set(wind["required"]) == {"speed_kt", "direction_deg", "gust_kt", "shear"}
    assert "turbulence" not in wind["required"]
    turb = wind["properties"]["turbulence"]
    assert turb["type"] == "object"
    assert turb["additionalProperties"] is False
    assert turb["required"] == ["intensity"]
    assert set(turb["properties"]) == {"model", "intensity", "seed"}
    assert "turbulence" not in turb["properties"]

    model = turb["properties"]["model"]
    assert model["type"] == "string"
    assert model["enum"] == ["dryden"]
    assert model["default"] == "dryden"

    intensity = turb["properties"]["intensity"]
    assert intensity["type"] == "number"
    assert intensity["minimum"] == 0
    assert "maximum" not in intensity

    seed = turb["properties"]["seed"]
    assert seed["type"] == "integer"
    assert seed["minimum"] == 0

    root = schema
    assert set(root["required"]) == {
        "scenario_id",
        "seed",
        "profile",
        "wind",
        "mass_kg",
        "cg_offset_m",
        "failure",
    }
    assert isinstance(turb["description"], str) and turb["description"]
    for name in ("model", "intensity", "seed"):
        assert isinstance(turb["properties"][name]["description"], str)
        assert turb["properties"][name]["description"]


@pytest.mark.parametrize(
    "turbulence",
    [
        {"intensity": 3.0},
        {"intensity": 0},
        {"intensity": 0.0},
        {"intensity": 12.5, "seed": 0},
        {"model": "dryden", "intensity": 3.0, "seed": 12345},
        {"intensity": 2, "seed": 7},
        {"model": "dryden", "intensity": 5.5},
    ],
)
def test_turbulence_valid_blobs_accepted(
    validator: Draft202012Validator, turbulence: dict[str, Any]
) -> None:
    scenario = _with_turbulence(turbulence)
    assert not _errors(validator, scenario), f"geçerli turbulence reddedildi: {turbulence!r}"


def test_turbulence_absent_is_valid_and_not_emitted_by_generator(
    validator: Draft202012Validator,
) -> None:
    """Blok yokken (v1.0.0–v1.2.0 biçimi) geçerli; üretici blok yazmaz."""
    base = _base_scenario()
    assert not _errors(validator, base)
    assert "turbulence" not in base["wind"]
    for scenario in gen_mission_scenarios(3, seed=44):
        errors = _errors(validator, scenario)
        assert not errors, f"{scenario.get('scenario_id')}: {errors[:1]}"
        assert "turbulence" not in scenario["wind"]


@pytest.mark.parametrize(
    "turbulence",
    [
        {},
        {"model": "dryden"},
        {"seed": 42},
        {"intensity": -0.1},
        {"intensity": -3},
        {"intensity": True},
        {"intensity": False},
        {"intensity": "3.0"},
        {"intensity": None},
        {"intensity": [3.0]},
        {"intensity": 3.0, "model": "vonkarman"},
        {"intensity": 3.0, "model": "DRYDEN"},
        {"intensity": 3.0, "model": "dryden "},
        {"intensity": 3.0, "model": ""},
        {"intensity": 3.0, "model": None},
        {"intensity": 3.0, "model": 1},
        {"intensity": 3.0, "seed": -1},
        {"intensity": 3.0, "seed": 1.5},
        {"intensity": 3.0, "seed": "42"},
        {"intensity": 3.0, "seed": True},
        {"intensity": 3.0, "seed": None},
        {"intensity": 3.0, "gust_kt": 2.0},
        {"intensity": 3.0, "extra": 1},
    ],
)
def test_turbulence_invalid_blobs_rejected(
    validator: Draft202012Validator, turbulence: dict[str, Any]
) -> None:
    scenario = _with_turbulence(turbulence)
    assert _errors(validator, scenario), f"geçersiz turbulence kabul edildi: {turbulence!r}"


@pytest.mark.parametrize("bad", [None, [], "dryden", 3.0, True, [{"intensity": 3.0}]])
def test_turbulence_non_object_rejected(validator: Draft202012Validator, bad: Any) -> None:
    scenario = _with_turbulence(bad)
    assert _errors(validator, scenario), f"nesne olmayan turbulence kabul edildi: {bad!r}"


def test_v100_v110_v120_records_still_valid(validator: Draft202012Validator) -> None:
    """Geriye-uyum: donmuş v1.0.0 örneği, 3 gerçek v1.0.0 kaydı ve v1.2.0 tabanı."""
    assert not _errors(validator, _load_json(EXAMPLE_V100_PATH))
    for index, sample in enumerate(_load_json(SAMPLES_V100_PATH)):
        assert not _errors(validator, sample), f"v1.0.0 örnek [{index}]"
    base = _base_scenario()
    assert not _errors(validator, base)
    assert base["failure"]["engine_scope"] == "single"
    # 1.1.0 örneği (phases + payload.margin_kg + descent) da geçerli kalır.
    legacy_110 = copy.deepcopy(base)
    legacy_110.pop("payload")
    legacy_110["failure"] = {"type": "engine", "onset_phase": "descent", "severity": 0.7}
    legacy_110["phases"] = [{"name": "descent", "duration_s": 150.0, "altitude_ft": 8000.0}]
    assert not _errors(validator, legacy_110)


def test_turbulence_scenario_is_json_roundtrip_stable(validator: Draft202012Validator) -> None:
    """Turbulence'lı örnek JSON turundan sonra da geçerli (üretici/tüketici turu)."""
    scenario = _with_turbulence({"model": "dryden", "intensity": 3.0, "seed": 99})
    restored = json.loads(json.dumps(scenario, ensure_ascii=False))
    assert restored == scenario
    assert not _errors(validator, restored)
