"""scenario.schema.json 1.1.0 alan-ekleme ve geriye-uyum testleri (A10).

Gece bulguları (C1/C2/C3) üzerine koordinatör onayıyla yapılan geriye-uyumlu
sürüm artışı (1.0.0 -> 1.1.0) bu modülle kanıtlanır:

* ``payload.margin_kg``: opsiyonel faydalı yük marjı (A2 hedef parametresi
  ``payload.margin_kg`` artık sözleşmeye bağlı; alan yokken ilgili aksiyonlar
  ``pending`` kalıyordu).
* ``failure.onset_phase`` enum'una ``descent``: alçalma artık ``cruise``'a
  yaklaşık eşlenmek zorunda değil (bkz. scenarios/mission.py
  ``PHASE_NAME_TO_ONSET_PHASE``).
* opsiyonel ``phases`` dizisi: görev faz detayı (A3 ``PROFILE_CONTRACT`` notu;
  profil izi artık şemada taşınabilir).

Tüm eklemeler opsiyoneldir; v1.0.0 üretimleri 1.1.0 şeması altında geçerli
kalmalıdır (bu modülün geriye-uyum testleri bunu gerçek örneklerle kanıtlar).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "scenario.schema.json"
EXAMPLE_V100_PATH: Path = REPO_ROOT / "contracts" / "examples" / "scenario.example.json"
SAMPLES_V100_PATH: Path = REPO_ROOT / "tests" / "data" / "scenarios_v100_samples.json"
#: Canlı üretim çıktısı (gitignore'lu); varsa gerçek senaryolarla ek kanıt.
ARTIFACT_SCENARIOS_PATH: Path = REPO_ROOT / "artifacts" / "gen0_run" / "scenarios.json"

#: v1.0.0'daki ``failure.onset_phase`` enum değerleri (sürüm kuralı: enum
#: genişletmesi geriye-uyumludur; eski değerlerin tamamı geçerli kalmalıdır).
ONSET_PHASES_V100: tuple[str, ...] = ("takeoff", "climb", "cruise", "approach", "landing")

#: 1.1.0 alanlarını kullanan örnek senaryo: ``phases`` dizisi A3'ün kod
#: tanımındaki (scenarios/mission.py ``FULL_MISSION``) gerçek faz değerlerinin
#: şema söz dağarcığına (İngilizce) çevrilmiş halidir.
SCENARIO_V110: dict[str, Any] = {
    "scenario_id": "sc_v110_payload_descent_phases",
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
    "phases": [
        {
            "name": "takeoff",
            "duration_s": 40.0,
            "altitude_ft": 500.0,
            "speed_kt": 180.0,
            "wind_envelope_kt": 40.0,
            "evaluation_gate": "lateral_dev < 15 ft",
        },
        {
            "name": "climb",
            "duration_s": 120.0,
            "altitude_ft": 22000.0,
            "speed_kt": 350.0,
            "wind_envelope_kt": 32.0,
            "evaluation_gate": "vspeed > 500 fpm",
        },
        {
            "name": "cruise",
            "duration_s": 300.0,
            "altitude_ft": 22000.0,
            "speed_kt": 450.0,
            "wind_envelope_kt": 24.0,
            "evaluation_gate": "alt_dev < 200 ft",
        },
        {
            "name": "descent",
            "duration_s": 150.0,
            "altitude_ft": 8000.0,
            "speed_kt": 300.0,
            "wind_envelope_kt": 28.0,
            "evaluation_gate": "sink_rate < 3000 fpm",
        },
        {
            "name": "approach",
            "duration_s": 90.0,
            "altitude_ft": 1500.0,
            "speed_kt": 180.0,
            "wind_envelope_kt": 36.0,
            "evaluation_gate": "glim_slip < 5 deg",
        },
        {
            "name": "landing",
            "duration_s": 60.0,
            "altitude_ft": 0.0,
            "speed_kt": 140.0,
            "wind_envelope_kt": 40.0,
            "evaluation_gate": "sink_rate < 600 fpm",
        },
    ],
}


def _load_json(path: Path) -> Any:
    """Verilen JSON dosyasını UTF-8 olarak okuyup çözümlenmiş değer döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    """1.1.0 şemasını yükleyip draft 2020-12 doğrulayıcı döndürür."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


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


def test_version_is_1_3_0(validator: Draft202012Validator) -> None:
    """W12 D2: şema sürümü 1.3.0 (wind.turbulence opsiyonel eklendi).

    Eski pinler sırasıyla ``test_version_is_1_1_0`` (x-version == "1.1.0") ve
    ``test_version_is_1_2_0`` (1.2.0: failure.engine_scope) idi; her iki sürüm
    de geriye-uyumlu minor sürümdür (v1.1.0/v1.2.0 alanları ve v1.0.0 örnekleri
    aynen geçerli) — bkz. ``tests/test_schema_scenario_v120.py`` ve
    ``tests/test_schema_scenario_v130.py``.
    """
    schema_version: object = validator.schema.get("x-version")
    assert schema_version == "1.3.0", f"beklenen x-version 1.3.0, bulunan: {schema_version}"


# ---------------------------------------------------------------------------
# Geriye-uyum: v1.0.0 era üretimleri 1.1.0 şeması altında geçerli kalmalıdır.
# ---------------------------------------------------------------------------


def test_v100_committed_example_still_valid(validator: Draft202012Validator) -> None:
    """Commit'lenmiş v1.0.0 era sözleşme örneği 1.1.0 altında geçerli kalmalıdır."""
    _assert_valid(validator, _load_json(EXAMPLE_V100_PATH), "contracts/examples/scenario.example")


@pytest.mark.parametrize("index", range(3))
def test_v100_artifact_samples_still_valid(
    validator: Draft202012Validator, index: int
) -> None:
    """gen0_run'dan işlenen 3 gerçek v1.0.0 senaryosu 1.1.0 altında geçerlidir."""
    samples: list[Any] = _load_json(SAMPLES_V100_PATH)
    scenario_id: object = samples[index].get("scenario_id")
    _assert_valid(validator, samples[index], f"tests/data v1.0.0 örneği [{index}] ({scenario_id})")


def test_v100_live_artifact_scenarios_still_valid(validator: Draft202012Validator) -> None:
    """Canlı artifacts üretimi (varsa) 1.1.0 altında geçerli kalmalıdır.

    ``artifacts/`` gitignore'ludur; dizin yoksa test atlanır (kalıcı kanıt
    yukarıdaki commit'lenmiş örneklerle verilir).
    """
    if not ARTIFACT_SCENARIOS_PATH.is_file():
        pytest.skip(f"canlı artifacts yok: {ARTIFACT_SCENARIOS_PATH.relative_to(REPO_ROOT)}")
    scenarios: list[Any] = _load_json(ARTIFACT_SCENARIOS_PATH)
    assert scenarios, "artifacts senaryo listesi boş."
    for index, scenario in enumerate(scenarios):
        _assert_valid(validator, scenario, f"artifacts/gen0_run senaryosu [{index}]")


@pytest.mark.parametrize("phase", ONSET_PHASES_V100)
def test_v100_onset_phase_values_still_accepted(
    validator: Draft202012Validator, phase: str
) -> None:
    """v1.0.0 ``onset_phase`` değerlerinin tamamı 1.1.0'da da geçerli kalmalıdır."""
    failure = {"type": "engine", "onset_phase": phase, "severity": 0.5}
    scenario = {**SCENARIO_V110, "failure": failure}
    scenario.pop("phases")
    _assert_valid(validator, scenario, f"v1.0.0 onset_phase={phase!r}")


# ---------------------------------------------------------------------------
# 1.1.0 alan eklemeleri.
# ---------------------------------------------------------------------------


def test_v110_example_with_new_fields_valid(validator: Draft202012Validator) -> None:
    """Üç yeni alanı birlikte kullanan örnek 1.1.0 şemasına tam uymalıdır."""
    _assert_valid(validator, SCENARIO_V110, "1.1.0 örnek senaryosu")


def test_payload_margin_kg_zero_is_valid(validator: Draft202012Validator) -> None:
    """``payload.margin_kg = 0`` (marj yok) geçerli olmalıdır."""
    scenario = {**SCENARIO_V110, "payload": {"margin_kg": 0.0}}
    _assert_valid(validator, scenario, "payload.margin_kg=0")


def test_payload_margin_kg_rejects_negative(validator: Draft202012Validator) -> None:
    """Negatif faydalı yük marjı reddedilmelidir."""
    scenario = {**SCENARIO_V110, "payload": {"margin_kg": -1.0}}
    _assert_invalid(validator, scenario, "payload.margin_kg=-1.0")


def test_payload_block_requires_margin_kg(validator: Draft202012Validator) -> None:
    """``payload`` bloğu görünüyorsa ``margin_kg`` zorunludur (boş blok geçersiz)."""
    scenario = {**SCENARIO_V110, "payload": {}}
    _assert_invalid(validator, scenario, "payload={} (margin_kg yok)")


def test_onset_phase_accepts_descent(validator: Draft202012Validator) -> None:
    """``failure.onset_phase: "descent"`` 1.1.0'da kabul edilmelidir."""
    scenario = {
        **SCENARIO_V110,
        "failure": {"type": "engine", "onset_phase": "descent", "severity": 0.7},
    }
    _assert_valid(validator, scenario, "onset_phase=descent")


def test_phases_descent_entry_valid(validator: Draft202012Validator) -> None:
    """``phases`` dizisinde ``descent`` fazı kabul edilmelidir."""
    scenario = {
        **SCENARIO_V110,
        "phases": [{"name": "descent", "duration_s": 150.0, "altitude_ft": 8000.0}],
    }
    _assert_valid(validator, scenario, "phases: descent girişi")


def test_phases_rejects_unknown_phase_name(validator: Draft202012Validator) -> None:
    """Şema söz dağarcığı dışındaki faz adı reddedilmelidir (ör. 'ALCALMA')."""
    scenario = {**SCENARIO_V110, "phases": [{"name": "ALCALMA", "duration_s": 150.0}]}
    _assert_invalid(validator, scenario, "phases: name='ALCALMA'")


def test_phases_item_requires_name_and_duration(validator: Draft202012Validator) -> None:
    """``phases`` girişinde ``name`` ve ``duration_s`` zorunludur."""
    scenario = {**SCENARIO_V110, "phases": [{"altitude_ft": 8000.0}]}
    _assert_invalid(validator, scenario, "phases: name/duration_s yok")


def test_phases_rejects_non_array(validator: Draft202012Validator) -> None:
    """``phases`` yalnızca dizi olabilir."""
    scenario = {**SCENARIO_V110, "phases": "takeoff-climb-cruise"}
    _assert_invalid(validator, scenario, "phases: dizi değil")
