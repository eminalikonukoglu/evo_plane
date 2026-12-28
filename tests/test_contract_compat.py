"""Sözleşme sürüm ve geriye-uyum makine denetimleri (A10 QA & Entegrasyon).

``contracts/versions.json`` her kök şema için ``current`` ve ``min_accepted``
sürümlerini taşır. Bu modül README'deki sürüm kuralını makine denetimine çevirir:

* her şemanın ``x-version`` değeri ``versions.json`` içindeki ``current`` ile
  eşleşir ve SemVer (``MAJOR.MINOR.PATCH``) biçimindedir,
* donmuş v1.0.0 ``required`` kümelerine karşı hiçbir blokta yeni zorunlu alan
  eklenmemiştir (``required`` büyümemiştir),
* ``contracts/examples/`` altındaki donmuş örneklerin tamamı güncel şemalarda
  geçerlidir ve örnek kümesi 9 sözleşmeyle birebirdir,
* ``batch_row`` şeması kapalı (``additionalProperties: false``) ve 18 kolonun
  tamamı zorunlu kalır,
* ``aircraft_def`` 1.2.0 (genom v2, W11) additive kalır: yeni kök bloklar
  (``topology``, ``control_surfaces``, ``morphing``, ``mass_balance``) opsiyoneldir,
  v1.2.0 örneği güncel şemadan geçer ve ``AircraftDefinition`` turu kayıpsızdır;
  v1.1.0 örneği 1.2.0 şemasında geçerli kalır.
* ``scenario`` 1.2.0 (W12 D1) additive kalır: ``failure.engine_scope``
  opsiyonel enum ``["single", "all"]`` (varsayılan ``"single"``); ``required``
  kümeleri büyümedi, donmuş v1.0.0 örneği ve v1.1.0 örneği geçerli.
* ``scenario`` 1.3.0 (W12 D2) additive kalır: ``wind.turbulence`` opsiyonel
  kapalı nesne (``intensity`` zorunlu ≥ 0; ``model`` enum ``["dryden"]``;
  ``seed`` tam sayı ≥ 0); ``flight_summary`` 1.3.0 additive kalır: sekiz yeni
  opsiyonel nullable sayı alanı (``fuel_used_kg`` ... ``landing_distance_m``);
  ``required`` kümeleri büyümedi.

Kanıt testleri: ``tests/test_contracts.py`` (şema-örnek eşleşmesi),
``tests/test_schema_aircraft_v110.py`` (v1.1.0 pinleri),
``tests/test_schema_aircraft_v120.py`` (v1.2.0 genom v2),
``tests/test_schema_autopilot_v110.py`` (v1.1.0 alanları ve geriye-uyum).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from airframe.definition import AircraftDefinition

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
CONTRACTS_DIR: Path = REPO_ROOT / "contracts"
SCHEMA_DIR: Path = CONTRACTS_DIR / "schemas"
EXAMPLE_DIR: Path = CONTRACTS_DIR / "examples"
VERSIONS_PATH: Path = CONTRACTS_DIR / "versions.json"
AIRCRAFT_V110_SAMPLE_PATH: Path = REPO_ROOT / "tests" / "data" / "aircraft_def_v110_sample.json"
AIRCRAFT_V120_SAMPLE_PATH: Path = REPO_ROOT / "tests" / "data" / "aircraft_def_v120_sample.json"

#: 9 donmuş sözleşme kökü (7 çekirdek + 2 W6.3 yardımcı biçimi).
EXPECTED_STEMS: frozenset[str] = frozenset(
    {
        "aircraft_def",
        "autopilot_def",
        "batch_row",
        "flight_result",
        "flight_summary",
        "metrics",
        "queue_job",
        "scenario",
        "snapshot_manifest",
    }
)

#: SemVer 2.0.0 çekirdek biçimi (öndeki sıfır yasak).
SEMVER_RE: re.Pattern[str] = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

#: Donmuş v1.0.0 şemalarının required kümeleri (yol → alanlar).
#: Yol ``""`` kök nesnedir; ``properties/<ad>`` iç içe alt nesnedir. v1.1.0+
#: sürümlerinde eklenen yeni bloklar (ör. flight_summary.touchdown,
#: scenario.payload/phases) v1.0.0'da yoktu; bu yüzden burada listelenmez.
FROZEN_REQUIRED_V100: dict[str, dict[str, frozenset[str]]] = {
    "aircraft_def": {
        "": frozenset({"aircraft_id", "generation", "geometry", "mass", "engine"}),
        "properties/geometry": frozenset(
            {"wingspan_m", "wing_area_m2", "sweep_deg", "tail_volume_ratio", "gear_height_m"}
        ),
        "properties/mass": frozenset({"empty_kg", "mtow_kg"}),
        "properties/engine": frozenset({"type", "count", "max_thrust_n"}),
    },
    "autopilot_def": {
        "": frozenset({"name", "generation", "family", "source"}),
        "properties/structure": frozenset({"blocks"}),
    },
    "batch_row": {
        "": frozenset(
            {
                "scenario_id",
                "label",
                "notes",
                "probability",
                "seed",
                "profile",
                "wind_speed_kt",
                "wind_direction_deg",
                "wind_gust_kt",
                "wind_shear_enabled",
                "wind_shear_top_alt_m",
                "mass_kg",
                "cg_offset_m",
                "failure_type",
                "failure_onset_phase",
                "failure_severity",
                "payload_margin_kg",
                "phases_json",
            }
        ),
    },
    "flight_result": {
        "": frozenset(
            {"scenario_id", "tier", "aircraft_id", "autopilot", "telemetry_ref", "sample_rate_hz"}
        ),
    },
    "flight_summary": {
        "": frozenset({"scenario_id", "tier", "outcome", "max_g"}),
    },
    "metrics": {
        "": frozenset(
            {
                "generation",
                "full_success_rate",
                "partial_success_rate",
                "crash_rate",
                "max_g_p99",
                "plateau",
            }
        ),
        "properties/plateau": frozenset(
            {"detected", "window_generations", "improvement_pct"}
        ),
        "properties/rca": frozenset({"physical", "control"}),
    },
    "queue_job": {
        "": frozenset(
            {
                "id",
                "batch_id",
                "scenario_id",
                "label",
                "notes",
                "probability",
                "priority",
                "status",
                "attempts",
                "max_attempts",
                "worker_id",
                "reused",
                "outcome",
                "max_g",
                "failure_reasons",
                "wall_s",
                "error",
                "created_at",
                "started_at",
                "finished_at",
                "updated_at",
                "scenario_brief",
                "cancel_requested",
                "infra_failure",
            }
        ),
        "properties/scenario_brief": frozenset(
            {
                "wind_speed_kt",
                "wind_direction_deg",
                "mass_kg",
                "cg_offset_m",
                "failure_type",
                "failure_onset_phase",
                "failure_severity",
                "profile",
                "seed",
            }
        ),
    },
    "scenario": {
        "": frozenset(
            {"scenario_id", "seed", "profile", "wind", "mass_kg", "cg_offset_m", "failure"}
        ),
        "properties/wind": frozenset({"speed_kt", "direction_deg", "gust_kt", "shear"}),
        "properties/wind/properties/shear": frozenset({"enabled", "top_alt_m"}),
        "properties/failure": frozenset({"type", "onset_phase", "severity"}),
    },
    "snapshot_manifest": {
        "": frozenset({"generation", "files", "sha256", "created_utc"}),
        "properties/files": frozenset(
            {"aircraft_mesh", "autopilot_graph", "champion_flight", "metrics"}
        ),
    },
}


def _load_json(path: Path) -> Any:
    """Verilen JSON dosyasını UTF-8 olarak okuyup çözümlenmiş değer döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _schema_path(stem: str) -> Path:
    return SCHEMA_DIR / f"{stem}.schema.json"


def _example_path(stem: str) -> Path:
    return EXAMPLE_DIR / f"{stem}.example.json"


def _node_at(schema: dict[str, Any], path: str) -> dict[str, Any] | None:
    """Şema içinde ``properties/...`` yolunu izler; yoksa ``None`` döndürür."""
    node: Any = schema
    if not path:
        return node if isinstance(node, dict) else None
    for part in path.split("/"):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def _semver(value: object) -> tuple[int, int, int]:
    """SemVer dizgesini ``(major, minor, patch)`` üçlüsüne çevirir; geçersizse hata."""
    assert isinstance(value, str) and SEMVER_RE.fullmatch(value), f"geçersiz SemVer: {value!r}"
    major, minor, patch = value.split(".")
    return int(major), int(minor), int(patch)


def test_versions_json_structure_and_complete_coverage() -> None:
    """versions.json tam olarak 9 kökü içerir; her giriş yalnız current/min_accepted taşır."""
    versions: object = _load_json(VERSIONS_PATH)
    assert isinstance(versions, dict), "versions.json kök nesne olmalı."
    assert set(versions) == EXPECTED_STEMS, (
        f"versions.json kökleri 9 sözleşmeyle birebir olmalı. Bulunan: {sorted(versions)}, "
        f"Beklenen: {sorted(EXPECTED_STEMS)}"
    )
    schema_stems = {path.name[: -len(".schema.json")] for path in SCHEMA_DIR.glob("*.schema.json")}
    assert schema_stems == EXPECTED_STEMS
    for stem, entry in versions.items():
        assert isinstance(entry, dict), f"{stem}: giriş nesne olmalı"
        assert set(entry) == {"current", "min_accepted"}, (
            f"{stem}: versions.json girişi yalnız current/min_accepted taşır; bulunan: {sorted(entry)}"
        )
        assert isinstance(entry["current"], str) and isinstance(entry["min_accepted"], str)


def test_versions_json_values_are_semver_and_ordered() -> None:
    """Her sürüm SemVer'dir; current, min_accepted'tan küçük değildir."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    for stem, entry in versions.items():
        current = _semver(entry["current"])
        minimum = _semver(entry["min_accepted"])
        assert current >= minimum, (
            f"{stem}: current {entry['current']} < min_accepted {entry['min_accepted']}"
        )


@pytest.mark.parametrize("stem", sorted(EXPECTED_STEMS))
def test_schema_x_version_matches_versions_json(stem: str) -> None:
    """Şemanın x-version değeri versions.json current değeriyle aynı ve SemVer olmalıdır."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    schema: dict[str, Any] = _load_json(_schema_path(stem))
    x_version: object = schema.get("x-version")
    _semver(x_version)
    assert x_version == versions[stem]["current"], (
        f"{stem}: x-version {x_version!r} != versions.json current {versions[stem]['current']!r}"
    )


@pytest.mark.parametrize("stem", sorted(EXPECTED_STEMS))
def test_required_sets_do_not_grow_since_v100(stem: str) -> None:
    """Donmuş v1.0.0 required kümelerine karşı hiçbir blokta yeni zorunlu alan yoktur."""
    schema: dict[str, Any] = _load_json(_schema_path(stem))
    frozen_paths: dict[str, frozenset[str]] = FROZEN_REQUIRED_V100[stem]
    for path, frozen_required in frozen_paths.items():
        node = _node_at(schema, path)
        assert node is not None, f"{stem}: v1.0.0'da var olan blok şemada kaybolmuş: {path or '<root>'}"
        current_required = set(node.get("required", []))
        added = sorted(current_required - frozen_required)
        assert not added, (
            f"{stem} [{path or '<root>'}]: v1.0.0'a göre required büyümüş; eklenen: {added}"
        )


def test_aircraft_def_v120_is_additive_and_optional() -> None:
    """aircraft_def 1.2.0 (genom v2) additive: yeni kök bloklar opsiyonel, required büyümedi."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    assert versions["aircraft_def"] == {"current": "1.2.0", "min_accepted": "1.0.0"}
    schema: dict[str, Any] = _load_json(_schema_path("aircraft_def"))
    assert schema.get("x-version") == "1.2.0"
    root = _node_at(schema, "")
    assert root is not None
    frozen_required = FROZEN_REQUIRED_V100["aircraft_def"][""]
    assert set(root.get("required", [])) == frozen_required
    for block in ("topology", "control_surfaces", "morphing", "mass_balance"):
        assert block in root.get("properties", {}), f"aircraft_def.{block} şemada yok"
        assert block not in frozen_required, f"{block} v1.2.0'da zorunlu olamaz (additive)"
    properties = root["properties"]
    assert properties["topology"].get("additionalProperties") is False
    assert properties["topology"].get("required") == ["layout"]
    assert properties["control_surfaces"]["items"].get("additionalProperties") is False
    assert set(properties["control_surfaces"]["items"].get("required", [])) == {
        "name",
        "kind",
        "surface",
    }
    assert properties["morphing"].get("additionalProperties") is False
    assert properties["mass_balance"].get("additionalProperties") is False


def test_aircraft_def_v120_sample_valid_and_definition_roundtrip() -> None:
    """v1.2.0 örneği güncel şemadan geçer; AircraftDefinition turu kayıpsızdır."""
    schema: dict[str, Any] = _load_json(_schema_path("aircraft_def"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    sample: dict[str, Any] = _load_json(AIRCRAFT_V120_SAMPLE_PATH)
    errors = sorted(validator.iter_errors(sample), key=lambda err: list(err.path))
    problem_lines = [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
    ]
    assert not errors, "v1.2.0 örneği şemaya uymuyor:\n" + "\n".join(problem_lines)

    definition = AircraftDefinition.from_dict(sample)
    assert definition.extra == {}
    assert definition.topology == sample["topology"]
    assert definition.control_surfaces == sample["control_surfaces"]
    assert definition.morphing == sample["morphing"]
    assert definition.mass_balance == sample["mass_balance"]
    output = definition.to_dict()
    assert output == sample
    roundtrip = AircraftDefinition.from_dict(output)
    assert roundtrip == definition
    assert roundtrip.to_dict() == output


def test_aircraft_def_v110_sample_still_valid_under_v120() -> None:
    """v1.1.0 örneği 1.2.0 şemasında geçerli kalır (additive sürüm kanıtı)."""
    schema: dict[str, Any] = _load_json(_schema_path("aircraft_def"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    sample: dict[str, Any] = _load_json(AIRCRAFT_V110_SAMPLE_PATH)
    errors = sorted(validator.iter_errors(sample), key=lambda err: list(err.path))
    problem_lines = [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
    ]
    assert not errors, "v1.1.0 örneği 1.2.0 şemasına uymuyor:\n" + "\n".join(problem_lines)


def test_autopilot_def_v120_is_additive_and_optional() -> None:
    """autopilot_def 1.2.0 (W12.2) additive: ``loop_structure`` opsiyonel, required büyümedi."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    assert versions["autopilot_def"] == {"current": "1.2.0", "min_accepted": "1.0.0"}
    schema: dict[str, Any] = _load_json(_schema_path("autopilot_def"))
    assert schema.get("x-version") == "1.2.0"
    root = _node_at(schema, "")
    assert root is not None
    assert set(root.get("required", [])) == FROZEN_REQUIRED_V100["autopilot_def"][""]
    assert "loop_structure" in root["properties"]
    assert "loop_structure" not in root.get("required", [])
    spec = root["properties"]["loop_structure"]
    assert spec["type"] == "object" and spec["additionalProperties"] is False
    assert set(spec["properties"]) == {
        "pitch_vertical", "pitch_rate", "flare", "speed", "low_alt_guard"
    }
    assert spec["properties"]["pitch_vertical"]["enum"] == ["direct", "cascade_vs"]
    assert spec["properties"]["pitch_rate"]["enum"] == ["p", "pi"]
    assert spec["properties"]["flare"]["enum"] == ["sink_pi", "sink_pi_hddot"]
    assert spec["properties"]["speed"]["enum"] == ["pi", "pi_accel"]
    assert spec["properties"]["low_alt_guard"]["type"] == "boolean"
    assert spec["properties"]["low_alt_guard"]["default"] is False
    assert "loop_structure" not in root["properties"]["architecture"].get("enum", [])
    # Donmuş v1.0.0 örneği ve v1.1.0 örneği 1.2.0 şemasında geçerli kalır.
    validator = Draft202012Validator(schema)
    for path in (
        EXAMPLE_DIR / "autopilot_def.example.json",
        REPO_ROOT / "tests" / "data" / "autopilot_def_v110_sample.json",
    ):
        sample = _load_json(path)
        errors = sorted(validator.iter_errors(sample), key=lambda err: list(err.path))
        assert not errors, f"{path.name} 1.2.0 şemasına uymuyor: {errors[:1]}"


def test_scenario_v120_is_additive_and_optional() -> None:
    """scenario 1.2.0 (W12 D1) kazanımı korunur: failure.engine_scope opsiyonel.

    W12 D2'de scenario 1.3.0'a yükseldi (wind.turbulence additive); 1.2.0'ın
    required kümeleri ve engine_scope şekli değişmedi.
    """
    schema: dict[str, Any] = _load_json(_schema_path("scenario"))
    root = _node_at(schema, "")
    assert root is not None
    assert set(root.get("required", [])) == FROZEN_REQUIRED_V100["scenario"][""]
    failure = _node_at(schema, "properties/failure")
    assert failure is not None
    assert set(failure.get("required", [])) == FROZEN_REQUIRED_V100["scenario"][
        "properties/failure"
    ]
    spec = failure["properties"]["engine_scope"]
    assert spec["type"] == "string"
    assert spec["enum"] == ["single", "all"]
    assert spec["default"] == "single"
    assert "engine_scope" not in failure.get("required", [])


def test_scenario_v130_is_additive_and_optional() -> None:
    """scenario 1.3.0 (W12 D2) additive: wind.turbulence opsiyonel, required büyümedi."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    assert versions["scenario"] == {"current": "1.3.0", "min_accepted": "1.0.0"}
    schema: dict[str, Any] = _load_json(_schema_path("scenario"))
    assert schema.get("x-version") == "1.3.0"
    root = _node_at(schema, "")
    wind = _node_at(schema, "properties/wind")
    assert root is not None and wind is not None
    assert set(root.get("required", [])) == FROZEN_REQUIRED_V100["scenario"][""]
    assert set(wind.get("required", [])) == FROZEN_REQUIRED_V100["scenario"][
        "properties/wind"
    ]
    assert "turbulence" in wind["properties"]
    assert "turbulence" not in wind.get("required", [])
    turb = wind["properties"]["turbulence"]
    assert turb["type"] == "object"
    assert turb.get("additionalProperties") is False
    assert turb.get("required") == ["intensity"]
    assert set(turb["properties"]) == {"model", "intensity", "seed"}
    assert turb["properties"]["model"]["enum"] == ["dryden"]
    assert turb["properties"]["model"]["default"] == "dryden"
    assert turb["properties"]["intensity"]["type"] == "number"
    assert turb["properties"]["intensity"]["minimum"] == 0
    assert turb["properties"]["seed"]["type"] == "integer"
    assert turb["properties"]["seed"]["minimum"] == 0


def test_flight_summary_v130_is_additive_and_optional() -> None:
    """flight_summary 1.3.0 (W12 D2) additive: 8 yeni alan opsiyonel/nullable."""
    versions: dict[str, dict[str, str]] = _load_json(VERSIONS_PATH)
    assert versions["flight_summary"] == {"current": "1.4.0", "min_accepted": "1.0.0"}
    schema: dict[str, Any] = _load_json(_schema_path("flight_summary"))
    assert schema.get("x-version") == "1.4.0"
    root = _node_at(schema, "")
    assert root is not None
    assert set(root.get("required", [])) == FROZEN_REQUIRED_V100["flight_summary"][""]
    new_fields = (
        "fuel_used_kg",
        "distance_nm",
        "fuel_per_nm_kg",
        "td_speed_error_kt",
        "speed_track_rms_kt",
        "alt_track_rms_ft",
        "control_saturation_frac",
        "landing_distance_m",
        "fuel_route_kg",
    )
    for field in new_fields:
        assert field in root["properties"], f"flight_summary.{field} şemada yok"
        assert field not in root.get("required", []), f"{field} zorunlu olamaz (additive)"
        spec = root["properties"][field]
        assert spec["type"] == ["number", "null"], f"{field} nullable number olmalı"
        assert isinstance(spec.get("description"), str) and spec["description"]
    assert root["properties"]["td_speed_error_kt"].get("minimum") is None
    assert root["properties"]["td_speed_error_kt"].get("maximum") is None
    for field in ("fuel_used_kg", "distance_nm", "fuel_per_nm_kg", "speed_track_rms_kt",
                  "alt_track_rms_ft", "landing_distance_m"):
        assert root["properties"][field]["minimum"] == 0, field
    assert root["properties"]["control_saturation_frac"]["minimum"] == 0
    assert root["properties"]["control_saturation_frac"]["maximum"] == 1
    # 1.2.0'dan gelen sink_rate_ms (number >= 0, null değil) ve touchdown bloğu korunur.
    assert root["properties"]["sink_rate_ms"]["type"] == "number"
    assert root["properties"]["sink_rate_ms"]["minimum"] == 0
    assert "touchdown" in root["properties"]


def test_examples_directory_is_exactly_the_contract_set() -> None:
    """contracts/examples/ yalnız 9 donmuş kök örneği içerir (yeni örnekler tests/data/ altında)."""
    example_stems = {
        path.name[: -len(".example.json")] for path in EXAMPLE_DIR.glob("*.example.json")
    }
    assert example_stems == EXPECTED_STEMS, (
        f"Örnek kökleri beklenen 9 sözleşmeyle birebir olmalı. Bulunan: {sorted(example_stems)}"
    )


@pytest.mark.parametrize("stem", sorted(EXPECTED_STEMS))
def test_frozen_examples_validate_against_current_schemas(stem: str) -> None:
    """Donmuş contracts/examples/* örneği güncel şemada geçerli olmalıdır."""
    schema: dict[str, Any] = _load_json(_schema_path(stem))
    example: dict[str, Any] = _load_json(_example_path(stem))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(example), key=lambda err: list(err.path))
    problem_lines = [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
    ]
    assert not errors, (
        f"donmuş {stem} örneği güncel ({schema.get('x-version')}) şemaya uymuyor:\n"
        + "\n".join(problem_lines)
    )


def test_batch_row_stays_closed_and_required() -> None:
    """batch_row additionalProperties:false ve 18 kolonluk required kümesini korur."""
    schema: dict[str, Any] = _load_json(_schema_path("batch_row"))
    frozen_required = FROZEN_REQUIRED_V100["batch_row"][""]
    assert schema.get("additionalProperties") is False, (
        "batch_row kapalı (additionalProperties: false) kalmalıdır"
    )
    assert frozenset(schema.get("required", [])) == frozen_required
    assert len(frozen_required) == 18
    assert set(schema.get("properties", {})) == set(frozen_required)
    for column, spec in schema["properties"].items():
        assert spec.get("type") == "string", f"batch_row.{column} hücresi string olmalı"
