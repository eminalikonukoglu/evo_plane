"""flight_summary.schema.json 1.3.0 (W12 D2) — yeni opsiyonel özet alanları.

v1.3.0 geriye-uyumlu minor sürüm artışıdır: sekiz yeni **opsiyonel**,
nullable sayı alanı eklendi (plan §4 A1/A4 + A1'in ek ``landing_distance_m``
alanı):

``fuel_used_kg``, ``distance_nm``, ``fuel_per_nm_kg``, ``td_speed_error_kt``,
``speed_track_rms_kt``, ``alt_track_rms_ft``, ``control_saturation_frac``,
``landing_distance_m``.

``required`` listesi değişmedi; v1.0.0/v1.1.0/v1.2.0 biçimindeki özetler
(alanlar yokken) 1.3.0 altında geçerli kalır. ``sink_rate_ms`` mevcut hâliyle
(number ≥ 0) korunur.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from runner_jsbsim.runner import _dropped_summary, summarize

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "flight_summary.schema.json"
VERSIONS_PATH: Path = REPO_ROOT / "contracts" / "versions.json"
EXAMPLE_PATH: Path = REPO_ROOT / "contracts" / "examples" / "flight_summary.example.json"
SAMPLES_V110_PATH: Path = REPO_ROOT / "tests" / "data" / "flight_summaries_v110_samples.json"

NEW_FIELDS: tuple[str, ...] = (
    "fuel_used_kg",
    "distance_nm",
    "fuel_per_nm_kg",
    "td_speed_error_kt",
    "speed_track_rms_kt",
    "alt_track_rms_ft",
    "control_saturation_frac",
    "landing_distance_m",
)
NONNEG_FIELDS: tuple[str, ...] = (
    "fuel_used_kg",
    "distance_nm",
    "fuel_per_nm_kg",
    "speed_track_rms_kt",
    "alt_track_rms_ft",
    "landing_distance_m",
)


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


def _base_summary() -> dict[str, Any]:
    return {
        "scenario_id": "m44-000000",
        "tier": "tier1",
        "outcome": "full_success",
        "max_g": 2.1,
        "failure_reasons": [],
        "sink_rate_ms": 0.6,
    }


def _summary_with(**overrides: Any) -> dict[str, Any]:
    summary = copy.deepcopy(_base_summary())
    summary.update(overrides)
    return summary


FULL_V130: dict[str, Any] = {
    "scenario_id": "m44-000000",
    "tier": "tier1",
    "outcome": "full_success",
    "max_g": 2.35,
    "failure_reasons": [],
    "sink_rate_ms": 0.62,
    "touchdown": {"agl_ft": 0.0, "sink_ms": 0.62, "vc_kt": 147.4, "timestamp": 230.4},
    "fuel_used_kg": 1210.5,
    "distance_nm": 420.35,
    "fuel_per_nm_kg": 2.87982,
    "td_speed_error_kt": -2.6,
    "speed_track_rms_kt": 8.42,
    "alt_track_rms_ft": 61.25,
    "control_saturation_frac": 0.0125,
    "landing_distance_m": 0.0,
}


def test_version_is_1_4_0_and_versions_json_updated(validator: Draft202012Validator) -> None:
    """Şema x-version 1.4.0; versions.json current 1.4.0, min_accepted 1.0.0."""
    assert validator.schema.get("x-version") == "1.4.0"
    versions = _load_json(VERSIONS_PATH)
    assert versions["flight_summary"] == {"current": "1.4.0", "min_accepted": "1.0.0"}


def test_fuel_route_kg_v140_schema_shape_and_nullable(
    validator: Draft202012Validator,
) -> None:
    """1.4.0 ``fuel_route_kg``: opsiyonel, nullable, negatif olamaz, açıklamalı."""
    schema = _load_json(SCHEMA_PATH)
    assert schema.get("x-version") == "1.4.0"
    assert "fuel_route_kg" not in schema["required"]
    props = schema["properties"]
    assert "fuel_route_kg" in props
    spec = props["fuel_route_kg"]
    assert spec["type"] == ["number", "null"]
    assert spec["minimum"] == 0
    assert "maximum" not in spec
    assert isinstance(spec.get("description"), str) and spec["description"]
    # null kabul; alan hiç yokken (eski özetler) de geçerli.
    assert not _errors(validator, _summary_with(fuel_route_kg=None))
    assert not _errors(validator, _base_summary())


@pytest.mark.parametrize("value", [0.0, 0.001, 270.5, 1000.25])
def test_fuel_route_kg_v140_valid_values(
    validator: Draft202012Validator, value: float
) -> None:
    summary = _summary_with(fuel_route_kg=value)
    assert not _errors(validator, summary), f"fuel_route_kg={value!r} reddedildi"


@pytest.mark.parametrize(
    "bad",
    [
        -0.001,
        -1.0,
        -270.0,
        "270.5",
        "0",
        True,
        False,
        [],
        {"kg": 1.0},
    ],
)
def test_fuel_route_kg_v140_invalid_values_rejected(
    validator: Draft202012Validator, bad: Any
) -> None:
    summary = _summary_with(fuel_route_kg=bad)
    assert _errors(validator, summary), f"fuel_route_kg={bad!r} reddedilmeliydi"


def test_fuel_route_kg_v140_summarize_valid_and_nan_rejected(
    validator: Draft202012Validator,
) -> None:
    """``summarize`` çıktısı 1.4.0 şemasına uyar; NaN/Inf/negatif açık ValueError."""
    scenario = {"scenario_id": "m44-000000"}
    summary = summarize(
        scenario,
        "full_success",
        2.2,
        fuel_used_kg=1100.0,
        distance_nm=400.0,
        fuel_route_kg=270.5,
    )
    assert summary["fuel_route_kg"] == pytest.approx(270.5)
    assert summary["fuel_per_nm_kg"] == pytest.approx(2.75)
    assert not _errors(validator, summary), _errors(validator, summary)[:2]

    minimal = summarize(scenario, "full_success", 1.9)
    assert "fuel_route_kg" in minimal and minimal["fuel_route_kg"] is None
    assert not _errors(validator, minimal), _errors(validator, minimal)[:2]
    assert not _errors(validator, _dropped_summary(scenario))

    # NaN/Inf JSON şemasının "number" türünden geçebilir; summarize açıkça reddeder.
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="fuel_route_kg"):
            summarize(scenario, "full_success", 1.9, fuel_route_kg=bad)
    with pytest.raises(ValueError, match="fuel_route_kg"):
        summarize(scenario, "full_success", 1.9, fuel_route_kg=-0.1)


def test_new_fields_schema_shape_and_required_unchanged() -> None:
    schema = _load_json(SCHEMA_PATH)
    assert set(schema["required"]) == {"scenario_id", "tier", "outcome", "max_g"}
    props = schema["properties"]
    for field in NEW_FIELDS:
        assert field in props, f"{field} şemada yok"
        assert field not in schema["required"], f"{field} required olmamalı"
        spec = props[field]
        assert spec["type"] == ["number", "null"], field
        assert isinstance(spec.get("description"), str) and spec["description"], field
    for field in NONNEG_FIELDS:
        assert props[field]["minimum"] == 0, field
        assert "maximum" not in props[field], field
    assert "minimum" not in props["td_speed_error_kt"]
    assert "maximum" not in props["td_speed_error_kt"]
    assert props["control_saturation_frac"]["minimum"] == 0
    assert props["control_saturation_frac"]["maximum"] == 1
    # 1.2.0'dan gelen alanlar korunur.
    assert props["sink_rate_ms"]["type"] == "number"
    assert props["sink_rate_ms"]["minimum"] == 0
    assert "touchdown" in props
    assert "failure_reasons" in props


def test_full_v130_summary_valid(validator: Draft202012Validator) -> None:
    assert not _errors(validator, FULL_V130), _errors(validator, FULL_V130)[:2]


def test_summary_without_new_fields_still_valid(validator: Draft202012Validator) -> None:
    """v1.0.0–v1.2.0 biçimi (yeni alanlar yok) 1.3.0'da geçerli."""
    assert not _errors(validator, _base_summary())


@pytest.mark.parametrize("field", NEW_FIELDS)
def test_each_new_field_nullable(validator: Draft202012Validator, field: str) -> None:
    summary = _summary_with(**{field: None})
    assert not _errors(validator, summary), f"{field}=null reddedildi"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("fuel_used_kg", 0.0),
        ("fuel_used_kg", 1500.25),
        ("distance_nm", 0.0),
        ("distance_nm", 420.0),
        ("fuel_per_nm_kg", 0.0),
        ("fuel_per_nm_kg", 3.1),
        ("td_speed_error_kt", 0.0),
        ("td_speed_error_kt", -15.0),
        ("td_speed_error_kt", 25.5),
        ("td_speed_error_kt", -40.0),
        ("speed_track_rms_kt", 0.0),
        ("speed_track_rms_kt", 12.3),
        ("alt_track_rms_ft", 0.0),
        ("alt_track_rms_ft", 180.5),
        ("control_saturation_frac", 0.0),
        ("control_saturation_frac", 1),
        ("control_saturation_frac", 0.375),
        ("landing_distance_m", 0.0),
        ("landing_distance_m", 950.4),
    ],
)
def test_new_field_valid_boundaries_and_values(
    validator: Draft202012Validator, field: str, value: float
) -> None:
    summary = _summary_with(**{field: value})
    assert not _errors(validator, summary), f"{field}={value!r} reddedildi"


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("fuel_used_kg", -0.01),
        ("fuel_used_kg", "100"),
        ("fuel_used_kg", True),
        ("distance_nm", -1.0),
        ("distance_nm", False),
        ("fuel_per_nm_kg", -0.5),
        ("fuel_per_nm_kg", "2.9"),
        ("td_speed_error_kt", "0"),
        ("td_speed_error_kt", True),
        ("speed_track_rms_kt", -0.1),
        ("speed_track_rms_kt", "8"),
        ("alt_track_rms_ft", -2.0),
        ("alt_track_rms_ft", []),
        ("control_saturation_frac", -0.001),
        ("control_saturation_frac", 1.001),
        ("control_saturation_frac", 2),
        ("control_saturation_frac", "0.1"),
        ("control_saturation_frac", True),
        ("landing_distance_m", -0.1),
        ("landing_distance_m", {"m": 10.0}),
    ],
)
def test_new_field_invalid_values_rejected(
    validator: Draft202012Validator, field: str, bad: Any
) -> None:
    summary = _summary_with(**{field: bad})
    assert _errors(validator, summary), f"{field}={bad!r} reddedilmeliydi"


def test_sink_rate_ms_stays_non_nullable_number(validator: Draft202012Validator) -> None:
    summary = _summary_with(sink_rate_ms=None)
    assert _errors(validator, summary), "sink_rate_ms=null reddedilmeliydi (1.2.0 sözleşmesi)"


@pytest.mark.parametrize("index", range(3))
def test_committed_v110_samples_still_valid(validator: Draft202012Validator, index: int) -> None:
    samples = _load_json(SAMPLES_V110_PATH)
    assert not _errors(validator, samples[index]), f"v1.1.0 örneği [{index}]"


def test_committed_v100_example_still_valid(validator: Draft202012Validator) -> None:
    assert not _errors(validator, _load_json(EXAMPLE_PATH))


def test_summarize_output_with_new_fields_valid(validator: Draft202012Validator) -> None:
    """``runner.summarize`` türetilmiş çıktısı 1.3.0 şemasından geçer."""
    scenario = {"scenario_id": "m44-000000"}
    summary = summarize(
        scenario,
        "full_success",
        2.2,
        touchdown={"agl_ft": 0.0, "sink_ms": 0.5, "vc_kt": 147.4, "timestamp": 230.0},
        fuel_used_kg=1100.0,
        distance_nm=400.0,
        speed_track_rms_kt=7.5,
        alt_track_rms_ft=55.0,
        control_saturation_frac=0.02,
        landing_distance_m=0.0,
    )
    assert summary["fuel_per_nm_kg"] == pytest.approx(2.75)
    assert summary["td_speed_error_kt"] == pytest.approx(-2.6)
    assert not _errors(validator, summary), _errors(validator, summary)[:2]

    # Yalnız temel alanlar + yeni alanlar None/0.0 (varsayılan).
    minimal = summarize(scenario, "full_success", 1.9)
    for field in NEW_FIELDS:
        assert field in minimal
    assert minimal["control_saturation_frac"] == 0.0
    assert minimal["fuel_per_nm_kg"] is None
    assert minimal["td_speed_error_kt"] is None
    assert not _errors(validator, minimal), _errors(validator, minimal)[:2]

    dropped = _dropped_summary(scenario)
    assert not _errors(validator, dropped), _errors(validator, dropped)[:2]

    # NaN içeren özet JSON şemasından geçmez (sayı değil) — summarize zaten reddeder.
    with pytest.raises(ValueError):
        summarize(scenario, "full_success", 1.9, fuel_used_kg=float("nan"))
