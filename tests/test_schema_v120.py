"""flight_summary.schema.json 1.2.0 alan-ekleme ve geriye-uyum testleri (A10).

W4 plan §2f (A10) kapsamındaki geriye-uyumlu sürüm artışı (1.0.0 -> 1.2.0)
bu modülle kanıtlanır; ``tests/test_schema_v110.py``'deki W2-E çift-şema
deseni aynen izlenir (pin davranışı korunur — o modüle dokunulmaz):

* ``failure_reasons`` enum'una üç kalıntı etiketi eklendi:
  ``no_touchdown_float`` (temassız-bitmiş), ``goaround_abort`` (GA'ya kaçış),
  ``shear_energy_unmanaged`` (shear-enerji yönetimsizliği) — üretici A4
  (runner_jsbsim/flight.py), tüketici A7 (metrics RCA) / A9 (timelapse).
* Opsiyonel ``touchdown`` temas bloğu eklendi: ``agl_ft >= 0``,
  ``sink_ms >= 0``, ``vc_kt > 0``, ``timestamp >= 0``; blok görünüyorsa
  dört alan da zorunludur (W2-E ``payload.margin_kg`` deseni).

Her iki ekleme de opsiyoneldir: ``required`` listesi değişmedi, eski enum
değerlerinin tamamı geçerli kaldı. Geriye-uyum kanıtı ÇİFT-ŞEMA KOŞUMUDUR:
değişiklik-öncesi şema (1.0.0, aşağıda ``FROZEN_SUMMARY_V100`` olarak
donmuştur) ve 1.2.0 şeması aynı örnekleri ayrı ayrı doğrular — örnekler

* ``artifacts/gen4_run/flight_summaries.json`` v1.1.0-era gerçek üretimi
  (gitignore'lu; kalıcı kanıt olarak 3 örnek ``tests/data/
  flight_summaries_v110_samples.json`` altına kopyalandı — ham log dışarıda,
  özet repoda),
* commit'lenmiş ``contracts/examples/flight_summary.example.json``,
* yeni alanları kullanan sentetik örnek (``SUMMARY_V120``).

üzerinden koşturulur (aşağıdaki tablo; koordinatör onayı W4 plan §2f).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "flight_summary.schema.json"
EXAMPLE_PATH: Path = REPO_ROOT / "contracts" / "examples" / "flight_summary.example.json"
SAMPLES_V110_PATH: Path = REPO_ROOT / "tests" / "data" / "flight_summaries_v110_samples.json"
#: Canlı üretim çıktısı (gitignore'lu); varsa gerçek özetlerle ek kanıt.
ARTIFACT_SUMMARIES_PATH: Path = (
    REPO_ROOT / "artifacts" / "gen4_run" / "flight_summaries.json"
)

#: v1.0.0'daki ``failure_reasons`` enum değerleri (sürüm kuralı: enum
#: genişletmesi geriye-uyumludur; eski değerlerin tamamı geçerli kalmalıdır).
REASONS_V100: tuple[str, ...] = (
    "crash",
    "hard_landing",
    "runway_exit",
    "mission_target_missed",
)

#: 1.2.0'da enum'a EKLENEN kalıntı etiketleri (W4 plan §3 sabit tablosu;
#: adlar A4 üretimiyle birebir — kopya sabit yazmak yasak, kaynak şemadır).
REASONS_V120_NEW: tuple[str, ...] = (
    "no_touchdown_float",
    "goaround_abort",
    "shear_energy_unmanaged",
)

#: ÇİFT-ŞEMA KOŞUMUNUN eski ayağı: değişiklik-öncesi flight_summary şeması
#: (x-version 1.0.0) kelimesi kelimesine dondurulmuştur. Değişiklik kanıtı:
#: yeni enum değerleri BU şemada reddedilir, 1.2.0'da kabul edilir.
FROZEN_SUMMARY_V100: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "flight_summary.schema.json",
    "x-version": "1.0.0",
    "title": "flight_summary",
    "description": "Donmuş v1.0.0 şema (değişiklik-öncesi; çift-şema koşumu için).",
    "type": "object",
    "required": ["scenario_id", "tier", "outcome", "max_g"],
    "properties": {
        "scenario_id": {"type": "string", "minLength": 1},
        "tier": {"type": "string", "enum": ["tier1", "tier2"]},
        "outcome": {
            "type": "string",
            "enum": ["full_success", "partial_success", "failure"],
        },
        "max_g": {"type": "number", "minimum": 0},
        "failure_reasons": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [
                    "crash",
                    "hard_landing",
                    "runway_exit",
                    "mission_target_missed",
                ],
            },
            "uniqueItems": True,
        },
        "sink_rate_ms": {"type": "number", "minimum": 0},
        "tailstrike": {"type": "boolean"},
        "runway_deviation_m": {"type": "number", "minimum": 0},
        "recovery_time_s": {"type": "number", "minimum": 0},
    },
}

#: 1.2.0 alanlarını kullanan sentetik örnek: temassız-bitmiş partial uçuşun
#: (m44-000001 hattının W4-A4 hedef davranışı) kalıntı etiketi + temas bloğu.
SUMMARY_V120: dict[str, Any] = {
    "scenario_id": "m44-000001",
    "tier": "tier1",
    "outcome": "partial_success",
    "max_g": 1.62,
    "failure_reasons": ["no_touchdown_float"],
    "sink_rate_ms": 0.0,
    "tailstrike": False,
    "runway_deviation_m": 95.9,
    "recovery_time_s": 0.0,
    "touchdown": {
        "agl_ft": 5.58,
        "sink_ms": 0.0,
        "vc_kt": 151.2,
        "timestamp": 214.6,
    },
}


def _load_json(path: Path) -> Any:
    """Verilen JSON dosyasını UTF-8 olarak okuyup çözümlenmiş değer döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module", name="validator")
def validator_fixture() -> Draft202012Validator:
    """1.2.0 şemasını yükleyip draft 2020-12 doğrulayıcı döndürür."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


@pytest.fixture(scope="module", name="frozen_validator")
def frozen_validator_fixture() -> Draft202012Validator:
    """Donmuş v1.0.0 şeması için draft 2020-12 doğrulayıcı döndürür."""
    Draft202012Validator.check_schema(FROZEN_SUMMARY_V100)
    return Draft202012Validator(
        FROZEN_SUMMARY_V100, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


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


def test_version_is_1_2_0(validator: Draft202012Validator) -> None:
    """W12 D2: şema sürümü 1.3.0'a yükseltilmiştir (1.2.0 alanları korunur).

    Eski pin x-version == "1.2.0" idi; 1.3.0 geriye-uyumlu minor sürümdür
    (v1.2.0 enum/touchdown bloğu ve v1.0.0/v1.1.0 örnekleri aynen geçerli) —
    bkz. ``tests/test_schema_flight_summary_v130.py``.
    """
    schema_version: object = validator.schema.get("x-version")
    assert schema_version == "1.3.0", f"beklenen x-version 1.3.0, bulunan: {schema_version}"


# ---------------------------------------------------------------------------
# Geriye-uyum: v1.1.0-era üretimleri 1.2.0 şeması altında geçerli kalmalıdır.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason", REASONS_V100)
def test_v100_failure_reason_values_still_accepted(
    validator: Draft202012Validator, reason: str
) -> None:
    """v1.0.0 ``failure_reasons`` değerlerinin tamamı 1.2.0'da da geçerlidir."""
    summary = {
        "scenario_id": "m1-000000",
        "tier": "tier1",
        "outcome": "failure",
        "max_g": 3.4,
        "failure_reasons": [reason],
    }
    _assert_valid(validator, summary, f"v1.0.0 reason={reason!r}")


@pytest.mark.parametrize("index", range(3))
def test_v110_artifact_samples_still_valid(
    validator: Draft202012Validator, frozen_validator: Draft202012Validator, index: int
) -> None:
    """gen4_run'dan işlenen 3 gerçek v1.1.0-era özeti 1.2.0 altında geçerlidir.

    Çift-şema koşumu: aynı örnek donmuş v1.0.0 şeması altında da geçerlidir
    (doğdukları sözleşme) — sürüm artışı örnekleri bozmamıştır.
    """
    samples: list[Any] = _load_json(SAMPLES_V110_PATH)
    summary = samples[index]
    scenario_id: object = summary.get("scenario_id")
    _assert_valid(validator, summary, f"tests/data v1.1.0-era özeti [{index}] ({scenario_id})")
    _assert_valid(frozen_validator, summary, f"v1.0.0 çift-koşum [{index}] ({scenario_id})")


def test_v110_live_artifact_summaries_still_valid(validator: Draft202012Validator) -> None:
    """Canlı artifacts üretimi (varsa) 1.2.0 altında geçerli kalmalıdır.

    ``artifacts/`` gitignore'ludur; dizin yoksa test atlanır (kalıcı kanıt
    yukarıdaki commit'lenmiş örneklerle verilir).
    """
    if not ARTIFACT_SUMMARIES_PATH.is_file():
        pytest.skip(f"canlı artifacts yok: {ARTIFACT_SUMMARIES_PATH.relative_to(REPO_ROOT)}")
    summaries: list[Any] = _load_json(ARTIFACT_SUMMARIES_PATH)
    assert summaries, "artifacts özet listesi boş."
    for index, summary in enumerate(summaries):
        _assert_valid(validator, summary, f"artifacts/gen4_run özeti [{index}]")


# ---------------------------------------------------------------------------
# 1.2.0 alan eklemeleri.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason", REASONS_V120_NEW)
def test_v120_new_failure_reasons_accepted(
    validator: Draft202012Validator, frozen_validator: Draft202012Validator, reason: str
) -> None:
    """Üç yeni kalıntı etiketi 1.2.0'da kabul edilir; v1.0.0'da reddedilir.

    Çift-şema koşumu değişikliğin GERÇEKTEN yapıldığını kanıtlar: etiket
    donmuş v1.0.0 şemasında enum dışıdır.
    """
    summary = {
        "scenario_id": "m2-000000",
        "tier": "tier1",
        "outcome": "partial_success",
        "max_g": 1.6,
        "failure_reasons": [reason],
    }
    _assert_valid(validator, summary, f"1.2.0 reason={reason!r}")
    _assert_invalid(frozen_validator, summary, f"v1.0.0 reason={reason!r} (reddedilmeli)")


def test_v120_example_with_new_fields_valid(validator: Draft202012Validator) -> None:
    """Yeni etiket + temas bloğu birlikte kullanılan örnek 1.2.0'a tam uyar."""
    _assert_valid(validator, SUMMARY_V120, "1.2.0 örnek özeti")


def test_committed_example_valid_in_both_schemas(
    validator: Draft202012Validator, frozen_validator: Draft202012Validator
) -> None:
    """Commit'lenmiş sözleşme örneği HER İKİ şemada da geçerli kalmalıdır."""
    example = _load_json(EXAMPLE_PATH)
    _assert_valid(validator, example, "contracts/examples/flight_summary.example (1.2.0)")
    _assert_valid(frozen_validator, example, "contracts/examples/flight_summary.example (1.0.0)")


def test_touchdown_block_absent_still_valid(validator: Draft202012Validator) -> None:
    """``touchdown`` bloğu yoksa özet geçerli kalır (opsiyonellik; v1.0.0 davranışı)."""
    summary = {key: value for key, value in SUMMARY_V120.items() if key != "touchdown"}
    _assert_valid(validator, summary, "touchdown yok")


def test_touchdown_block_requires_all_fields(validator: Draft202012Validator) -> None:
    """``touchdown`` bloğu görünüyorsa dört alan da zorunludur (boş blok geçersiz)."""
    summary = {**SUMMARY_V120, "touchdown": {}}
    _assert_invalid(validator, summary, "touchdown={} (alanlar yok)")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("agl_ft", -0.1),
        ("sink_ms", -1.0),
        ("vc_kt", 0.0),
        ("timestamp", -2.5),
    ],
)
def test_touchdown_field_bounds_rejected(
    validator: Draft202012Validator, field: str, value: float
) -> None:
    """``touchdown`` aralık ihlalleri reddedilir (agl/sink/timestamp ≥0, vc >0)."""
    touchdown = dict(SUMMARY_V120["touchdown"])
    touchdown[field] = value
    summary = {**SUMMARY_V120, "touchdown": touchdown}
    _assert_invalid(validator, summary, f"touchdown.{field}={value}")


def test_touchdown_partial_field_set_rejected(validator: Draft202012Validator) -> None:
    """Eksik alanlı temas bloğu reddedilir (vc_kt silinmiş örnek)."""
    touchdown = dict(SUMMARY_V120["touchdown"])
    touchdown.pop("vc_kt")
    summary = {**SUMMARY_V120, "touchdown": touchdown}
    _assert_invalid(validator, summary, "touchdown (vc_kt eksik)")


def test_failure_reasons_rejects_duplicates(validator: Draft202012Validator) -> None:
    """``failure_reasons`` uniqueItems kuralı 1.2.0'da da geçerlidir."""
    summary = {
        "scenario_id": "m3-000000",
        "tier": "tier1",
        "outcome": "failure",
        "max_g": 3.6,
        "failure_reasons": ["crash", "crash"],
    }
    _assert_invalid(validator, summary, "failure_reasons çift 'crash'")


def test_failure_reasons_mixed_old_and_new_valid(validator: Draft202012Validator) -> None:
    """Eski + yeni etiketler birlikte taşınabilir (kombinasyon örneği)."""
    summary = {
        "scenario_id": "m3-000001",
        "tier": "tier2",
        "outcome": "failure",
        "max_g": 3.8,
        "failure_reasons": ["hard_landing", "shear_energy_unmanaged"],
        "touchdown": {
            "agl_ft": 0.0,
            "sink_ms": 3.2,
            "vc_kt": 142.5,
            "timestamp": 231.0,
        },
    }
    _assert_valid(validator, summary, "karışık etiketler + temas bloğu")
