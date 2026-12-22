"""Sözleşme şema-örnek eşleşme testleri (A10 QA & Entegrasyon).

``contracts/schemas/`` altındaki her JSON Schema (draft 2020-12) ile
``contracts/examples/`` altındaki örnek, dosya adı kökü üzerinden eşleştirilir
(``aircraft_def.schema.json`` <-> ``aircraft_def.example.json``) ve her örnek
kendi şemasına göre doğrulanır. Ayrıca şema-örnek simetrisi (her şemanın örneği,
her örneğin şeması) ve 9 sözleşmenin (7 çekirdek + 2 W6 yardımcı biçimi)
bütünlüğü denetlenir.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_DIR: Path = REPO_ROOT / "contracts" / "schemas"
EXAMPLE_DIR: Path = REPO_ROOT / "contracts" / "examples"

DRAFT_2020_12_URI: str = "https://json-schema.org/draft/2020-12/schema"

#: 9 donmuş sözleşmenin kök adları: plan.md §14.3'teki 7 çekirdek sözleşme +
#: W6.3'te donan 2 yardımcı biçim (batch_row, queue_job).
EXPECTED_STEMS: frozenset[str] = frozenset(
    {
        "aircraft_def",
        "scenario",
        "autopilot_def",
        "flight_result",
        "flight_summary",
        "metrics",
        "snapshot_manifest",
        "batch_row",
        "queue_job",
    }
)


def _load_json(path: Path) -> dict[str, object]:
    """Verilen JSON dosyasını UTF-8 olarak okuyup sözlük döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _collect_by_stem(directory: Path, suffix: str) -> dict[str, Path]:
    """Dizindeki ``<kök><suffix>`` dosyalarını kök ad anahtarıyla toplar."""
    if not directory.is_dir():
        return {}
    return {
        path.name[: -len(suffix)]: path for path in sorted(directory.glob(f"*{suffix}"))
    }


SCHEMAS: dict[str, Path] = _collect_by_stem(SCHEMA_DIR, ".schema.json")
EXAMPLES: dict[str, Path] = _collect_by_stem(EXAMPLE_DIR, ".example.json")

#: Şema ve örneği aynı kök adla buluşan sözleşme çiftleri.
PAIRED_STEMS: list[str] = sorted(set(SCHEMAS) & set(EXAMPLES))


@pytest.mark.parametrize("stem", PAIRED_STEMS)
def test_example_matches_schema(stem: str) -> None:
    """Her örnek, aynı kök adlı şemaya göre draft 2020-12 doğrulamasını geçmelidir."""
    schema: dict[str, object] = _load_json(SCHEMAS[stem])
    example: dict[str, object] = _load_json(EXAMPLES[stem])

    # Şemanın kendisi geçerli bir draft 2020-12 şeması olmalıdır.
    Draft202012Validator.check_schema(schema)

    validator = Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    errors = sorted(validator.iter_errors(example), key=lambda err: list(err.path))
    problem_lines = [f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors]
    assert not errors, f"{stem} örneği şemaya uymuyor:\n" + "\n".join(problem_lines)


@pytest.mark.parametrize("stem", PAIRED_STEMS)
def test_schema_declares_draft_2020_12(stem: str) -> None:
    """Her şema ``$schema`` alanında draft 2020-12 metasemasını bildirmelidir."""
    schema: dict[str, object] = _load_json(SCHEMAS[stem])
    assert schema.get("$schema") == DRAFT_2020_12_URI, (
        f"{stem}.schema.json beklenen metasemayı ($schema) bildirmiyor."
    )


def test_every_schema_has_example() -> None:
    """Her şemanın aynı kök adlı bir örneği bulunmalıdır."""
    orphan_schemas: list[str] = sorted(set(SCHEMAS) - set(EXAMPLES))
    assert not orphan_schemas, f"örneği olmayan şemalar: {orphan_schemas}"


def test_every_example_has_schema() -> None:
    """Her örneğin aynı kök adlı bir şeması bulunmalıdır."""
    orphan_examples: list[str] = sorted(set(EXAMPLES) - set(SCHEMAS))
    assert not orphan_examples, f"şeması olmayan örnekler: {orphan_examples}"


def test_expected_contract_set_complete() -> None:
    """9 sözleşmenin (7 çekirdek + 2 W6 yardımcı biçimi) tamamı şema+örnek çifti olmalıdır."""
    assert set(PAIRED_STEMS) == EXPECTED_STEMS, (
        f"Eksik fazla sözleşme çifti. Bulunan: {sorted(PAIRED_STEMS)}, "
        f"Beklenen: {sorted(EXPECTED_STEMS)}"
    )


def test_schema_descriptions_name_agents() -> None:
    """Her şemanın açıklaması üretici/tüketici agent kimliklerini içermelidir."""
    missing: list[str] = []
    for stem in PAIRED_STEMS:
        schema: dict[str, object] = _load_json(SCHEMAS[stem])
        description: object = schema.get("description", "")
        if not isinstance(description, str) or "A" not in description:
            missing.append(stem)
    assert not missing, f"agent kimliği içermeyen şema açıklamaları: {missing}"
