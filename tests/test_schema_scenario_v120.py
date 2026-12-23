"""scenario.schema.json 1.2.0 (W12 D1) — ``failure.engine_scope`` opsiyonel alanı.

v1.2.0 geriye-uyumlu minor sürüm artışıdır: ``failure`` bloğuna opsiyonel
``engine_scope`` (enum ``["single", "all"]``, varsayılan ``"single"``) eklendi.
Anlamı (``runner_jsbsim/flight.py::_engine_failure_scope``):

* ``single`` (varsayılan): çok motorlu uçakta tek motor kaybı — yalnız
  ``engine[0]`` söner, diğer motor(lar) komutta; tek motorluda toplam kayıpla
  aynıdır.
* ``all``: eski toplam itki kaybı — tüm motorlar spool-down ile söner.

``required`` listesi büyümedi; v1.0.0 ve v1.1.0 üretimleri bu şema altında
geçerli kalır (donmuş ``contracts/examples/scenario.example.json``,
``tests/data/scenarios_v100_samples.json`` ve ``SCENARIO_V110``).
"""

from __future__ import annotations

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


def _scenario_v110() -> dict[str, Any]:
    """v1.1.0 alanlarını (payload.margin_kg, descent, phases) taşıyan taban kayıt."""
    return {
        "scenario_id": "sc_v120_base",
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
        "failure": {"type": "engine", "onset_phase": "descent", "severity": 0.7},
        "phases": phases_to_schema(),
    }


def _scenario_with_failure(failure: dict[str, Any]) -> dict[str, Any]:
    scenario = _scenario_v110()
    scenario["failure"] = failure
    return scenario


def test_version_is_1_2_0_and_versions_json_updated(validator: Draft202012Validator) -> None:
    """W12 D2: şema 1.3.0 (x-version 1.3.0; versions.json current 1.3.0).

    Eski pin 1.2.0 idi; 1.3.0 geriye-uyumlu minor sürümdür (1.2.0'ın
    engine_scope alanı ve v1.0.0/v1.1.0 üretimleri aynen geçerli) — bkz.
    ``tests/test_schema_scenario_v130.py``.
    """
    schema = validator.schema
    assert schema.get("x-version") == "1.3.0"
    versions = _load_json(VERSIONS_PATH)
    assert versions["scenario"] == {"current": "1.3.0", "min_accepted": "1.0.0"}


def test_failure_engine_scope_schema_shape() -> None:
    """``engine_scope`` failure.properties içinde opsiyonel enum [single, all]."""
    schema = _load_json(SCHEMA_PATH)
    failure = schema["properties"]["failure"]
    assert set(failure["required"]) == {"type", "onset_phase", "severity"}
    assert "engine_scope" not in failure["required"]
    spec = failure["properties"]["engine_scope"]
    assert spec["type"] == "string"
    assert spec["enum"] == ["single", "all"]
    assert spec["default"] == "single"
    assert isinstance(spec["description"], str) and spec["description"]


@pytest.mark.parametrize("scope", ["single", "all"])
def test_engine_scope_accepts_single_and_all(
    validator: Draft202012Validator, scope: str
) -> None:
    scenario = _scenario_with_failure(
        {"type": "engine", "onset_phase": "cruise", "severity": 1.0, "engine_scope": scope}
    )
    assert not _errors(validator, scenario), f"engine_scope={scope!r} geçerli olmalıydı"


def test_engine_scope_absent_is_valid_default_single(validator: Draft202012Validator) -> None:
    """Alan yokken (v1.1.0/v1.0.0 biçimi) şema geçerli; tüketici varsayılanı 'single'."""
    scenario = _scenario_with_failure(
        {"type": "engine", "onset_phase": "cruise", "severity": 0.8}
    )
    assert not _errors(validator, scenario)
    assert "engine_scope" not in scenario["failure"]


@pytest.mark.parametrize("bad", ["both", "one", "SINGLE", "", 1, True, None, ["single"]])
def test_engine_scope_rejects_invalid_values(
    validator: Draft202012Validator, bad: Any
) -> None:
    scenario = _scenario_with_failure(
        {"type": "engine", "onset_phase": "cruise", "severity": 1.0, "engine_scope": bad}
    )
    assert _errors(validator, scenario), f"engine_scope={bad!r} reddedilmeliydi"


def test_v100_and_v110_records_still_valid(validator: Draft202012Validator) -> None:
    """Geriye-uyum: donmuş v1.0.0 örneği, 3 gerçek v1.0.0 kaydı ve v1.1.0 örneği."""
    assert not _errors(validator, _load_json(EXAMPLE_V100_PATH))
    for index, sample in enumerate(_load_json(SAMPLES_V100_PATH)):
        assert not _errors(validator, sample), f"v1.0.0 örnek [{index}]"
    base = _scenario_v110()
    assert not _errors(validator, base)
    assert "engine_scope" not in base["failure"]


def test_generated_mission_scenarios_valid_under_v120(validator: Draft202012Validator) -> None:
    """``gen_mission_scenarios`` üretimi (engine_scope yazmaz) 1.2.0'da geçerli."""
    for scenario in gen_mission_scenarios(3, seed=44):
        errors = _errors(validator, scenario)
        assert not errors, f"{scenario.get('scenario_id')}: {errors[:1]}"
        assert "engine_scope" not in scenario["failure"]
