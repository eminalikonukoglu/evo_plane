"""W12.2 — ``autopilot_def`` şeması 1.2.0 (``loop_structure``) ve PX4Twin turu.

W12.2'de A2'nin çevrim yapısı sentezi opsiyonel ``loop_structure`` bloğunu
kullanır (``pitch_vertical``, ``pitch_rate``, ``flare``, ``speed``,
``low_alt_guard``). Bu testler şema sürümü/geriye-uyumunu ve jsonschema
doğrulamasını sınar:

* ``contracts/versions.json`` ``autopilot_def`` = 1.2.0, ``x-version`` = 1.2.0,
  ``required`` kümeleri v1.0.0'dan beri büyümedi;
* donmuş ``contracts/examples/autopilot_def.example.json`` (v1.0.0) ve
  ``tests/data/autopilot_def_v110_sample.json`` (v1.1.0) 1.2.0 şemasında
  geçerli (loop_structure yokken eski tanımlar geçerli);
* ``loop_structure`` tam/kısmi/boş geçerli; bilinmeyen alan, enum dışı değer,
  yanlış tip reddedilir;
* PX4Twin ``loop_structure`` bloğunu kayıpsız taşır; blok yokken eski
  davranış (``_loop`` varsayılanları) korunur.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError, validate

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "contracts" / "schemas" / "autopilot_def.schema.json"
VERSIONS_PATH = REPO_ROOT / "contracts" / "versions.json"
EXAMPLE_PATH = REPO_ROOT / "contracts" / "examples" / "autopilot_def.example.json"
V110_SAMPLE_PATH = REPO_ROOT / "tests" / "data" / "autopilot_def_v110_sample.json"

LOOP_DEFAULTS = {
    "pitch_vertical": "direct",
    "pitch_rate": "p",
    "flare": "sink_pi",
    "speed": "pi",
    "low_alt_guard": False,
}
LOOP_FULL = {
    "pitch_vertical": "cascade_vs",
    "pitch_rate": "pi",
    "flare": "sink_pi_hddot",
    "speed": "pi_accel",
    "low_alt_guard": True,
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    data = _load(SCHEMA_PATH)
    Draft202012Validator.check_schema(data)
    return data


def _base_ap() -> dict[str, Any]:
    return copy.deepcopy(_load(EXAMPLE_PATH))


def test_schema_version_1_2_0_and_versions_json(schema: dict[str, Any]) -> None:
    versions = _load(VERSIONS_PATH)
    assert versions["autopilot_def"] == {"current": "1.2.0", "min_accepted": "1.0.0"}
    assert schema.get("x-version") == "1.2.0"
    assert schema.get("x-version") == versions["autopilot_def"]["current"]
    assert set(schema.get("required", [])) == {"name", "generation", "family", "source"}
    structure = schema["properties"]["structure"]
    assert set(structure.get("required", [])) == {"blocks"}
    # Diğer sözleşmelerin sürümleri bu değişiklikten etkilenmez.
    assert versions["aircraft_def"]["current"] == "1.2.0"
    assert versions["flight_summary"]["current"] == "1.3.0"
    assert versions["scenario"]["current"] == "1.3.0"


def test_loop_structure_schema_shape(schema: dict[str, Any]) -> None:
    root = schema["properties"]
    assert "loop_structure" in root
    spec = root["loop_structure"]
    assert spec["type"] == "object"
    assert spec.get("additionalProperties") is False
    assert "loop_structure" not in schema.get("required", [])
    assert set(spec["properties"]) == set(LOOP_DEFAULTS)
    assert spec["properties"]["pitch_vertical"]["enum"] == ["direct", "cascade_vs"]
    assert spec["properties"]["pitch_vertical"]["default"] == "direct"
    assert spec["properties"]["pitch_rate"]["enum"] == ["p", "pi"]
    assert spec["properties"]["pitch_rate"]["default"] == "p"
    assert spec["properties"]["flare"]["enum"] == ["sink_pi", "sink_pi_hddot"]
    assert spec["properties"]["flare"]["default"] == "sink_pi"
    assert spec["properties"]["speed"]["enum"] == ["pi", "pi_accel"]
    assert spec["properties"]["speed"]["default"] == "pi"
    assert spec["properties"]["low_alt_guard"]["type"] == "boolean"
    assert spec["properties"]["low_alt_guard"]["default"] is False
    assert isinstance(spec.get("description"), str) and "W12.2" in spec["description"]


def test_frozen_and_v110_examples_still_valid_without_loop_structure(
    schema: dict[str, Any],
) -> None:
    for path in (EXAMPLE_PATH, V110_SAMPLE_PATH):
        instance = _load(path)
        assert "loop_structure" not in instance
        validate(instance=instance, schema=schema)
    # Eski tanımlar loop_structure olmadan geçerli (v1.0.0/v1.1.0 biçimi).
    base = _base_ap()
    base.pop("loop_structure", None)
    validate(instance=base, schema=schema)
    # Boş sözlük de geçerli (tüm alanlar opsiyonel; tüketici varsayılana düşer).
    validate(instance={**base, "loop_structure": {}}, schema=schema)


def test_loop_structure_valid_variants_validate(schema: dict[str, Any]) -> None:
    base = _base_ap()
    for block in (
        dict(LOOP_DEFAULTS),
        dict(LOOP_FULL),
        {"pitch_rate": "pi"},
        {"flare": "sink_pi_hddot", "low_alt_guard": True},
        {"pitch_vertical": "cascade_vs"},
        {"speed": "pi_accel"},
    ):
        validate(instance={**base, "loop_structure": block}, schema=schema)
    # A2'nin sentez çıktısı biçimi: gains içinde 12 fw_* çevrim kazanımı serbest.
    loop_gains = {
        "fw_vs_alt_kp": 0.05, "fw_vs_kp": 0.008, "fw_vs_ki": 0.0005,
        "fw_vs_hdot_max_fps": 80.0, "fw_vs_low_agl_fps": 12.0,
        "fw_vs_blend_agl_ft": 2500.0, "fw_pitch_rate_ki": 0.06,
        "fw_flare_hddot_kp": 0.0012, "fw_throttle_accel_ff": 0.02,
        "fw_sink_guard_kp": 0.02, "fw_sink_guard_agl_ft": 400.0,
        "fw_sink_guard_sink_fps": 12.0,
    }
    candidate = {
        **base,
        "gains": {**base.get("gains", {}), **loop_gains},
        "loop_structure": dict(LOOP_FULL),
        "energy_guidance": {"mode": "w12", "low_speed_thr_kp": 0.03},
    }
    validate(instance=candidate, schema=schema)


@pytest.mark.parametrize(
    "bad_block",
    [
        {"pitch_vertical": "bilinmeyen"},
        {"pitch_rate": "pid"},
        {"flare": "sink_pd"},
        {"speed": "accel"},
        {"low_alt_guard": "yes"},
        {"low_alt_guard": 1},
        {"pitch_rate": 1},
        {"bilinmeyen": "x"},
        {"pitch_rate": "pi", "extra": True},
        "cascade_vs",
        [],
        None,
    ],
)
def test_loop_structure_invalid_rejected_by_schema(
    schema: dict[str, Any], bad_block: Any
) -> None:
    instance = {**_base_ap(), "loop_structure": bad_block}
    with pytest.raises(ValidationError):
        validate(instance=instance, schema=schema)


def test_px4_twin_roundtrip_with_and_without_loop_structure() -> None:
    from px4_twin.controller import _LOOP_DEFAULTS, PX4Twin
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    base = copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))
    legacy = PX4Twin.from_definition(copy.deepcopy(base))
    assert legacy._loop == _LOOP_DEFAULTS
    legacy_out = legacy.to_definition()
    assert "loop_structure" not in legacy_out
    assert PX4Twin.from_definition(legacy_out)._loop == _LOOP_DEFAULTS
    modern_def = {**copy.deepcopy(base), "loop_structure": dict(LOOP_FULL)}
    modern = PX4Twin.from_definition(modern_def)
    assert modern._loop == LOOP_FULL
    roundtrip = modern.to_definition()
    assert roundtrip["loop_structure"] == LOOP_FULL
    assert PX4Twin.from_definition(roundtrip)._loop == LOOP_FULL
    # Şema doğrulaması: modern tanım geçerli, güncel sürüm 1.2.0.
    schema = _load(SCHEMA_PATH)
    validate(instance=roundtrip, schema=schema)
