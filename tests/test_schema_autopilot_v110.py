"""autopilot_def.schema.json 1.1.0 alan-ekleme ve geriye-uyum testleri (A10).

W10 kapsamındaki geriye-uyumlu **minor** sürüm artışı (1.0.0 -> 1.1.0):

* opsiyonel ``gain_schedule``: faz adı → kazanç sözlüğü,
* opsiyonel ``limits``: kanal adı → sayı ya da serbest limit sözlüğü,
* opsiyonel ``fcs_blocks``: ``{id, type, params}`` blok dizisi,
* opsiyonel ``architecture``: serbest mimari etiketi.

``required`` listesi, ``family`` ve ``source`` enum'ları değişmedi; v1.0.0
örneği 1.1.0 şeması altında geçerli kalır.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "autopilot_def.schema.json"
EXAMPLE_PATH: Path = REPO_ROOT / "contracts" / "examples" / "autopilot_def.example.json"
SAMPLE_PATH: Path = REPO_ROOT / "tests" / "data" / "autopilot_def_v110_sample.json"

#: v1.0.0'daki required kümeleri (v1.1.0'da değişmedi).
V100_REQUIRED: dict[str, frozenset[str]] = {
    "": frozenset({"name", "generation", "family", "source"}),
    "properties/structure": frozenset({"blocks"}),
}

#: v1.0.0 enum değerleri (v1.1.0'da değişmedi).
FAMILIES_V100: tuple[str, ...] = ("pid", "lqr", "mpc", "adaptive", "px4_param")
SOURCES_V100: tuple[str, ...] = ("twin", "px4", "candidate")

NEW_FIELDS: tuple[str, ...] = ("gain_schedule", "limits", "fcs_blocks", "architecture")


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


def _payload(**overrides: Any) -> dict[str, Any]:
    """v1.0.0 örneğini verilen alan güncellemeleriyle kopyalar."""
    payload: dict[str, Any] = _load_json(EXAMPLE_PATH)
    payload.update(overrides)
    return payload


# ------------------------------------------------------------------ sürüm ve geriye uyum


def test_version_is_1_1_0(validator: Draft202012Validator) -> None:
    """Şema sürümü sözleşme kaydıyla aynı olmalıdır (v1.1.0 → v1.2.0 additive; W12.2).

    Dosya v1.1.0 test paketidir; W12.2'de şema additive olarak 1.2.0'a yükseldi
    için pin artık ``contracts/versions.json`` güncel sürümüyle karşılaştırılır
    (v1.1.0 alanları ve örnekleri geçerli kalır — bkz. ``test_w12_2_loop_structure``).
    """
    versions: dict[str, Any] = _load_json(REPO_ROOT / "contracts" / "versions.json")
    assert validator.schema.get("x-version") == versions["autopilot_def"]["current"]
    assert validator.schema.get("x-version") == "1.2.0"


def test_required_unchanged_from_v100() -> None:
    """Kök ve structure.blocks required kümeleri v1.0.0 ile birebir aynı kalır."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    assert set(schema.get("required", [])) == set(V100_REQUIRED[""])
    structure = schema["properties"]["structure"]
    assert set(structure.get("required", [])) == set(V100_REQUIRED["properties/structure"])


def test_family_and_source_enums_unchanged(validator: Draft202012Validator) -> None:
    """family ve source enum'ları v1.0.0 değerleriyle birebir aynıdır."""
    schema: dict[str, Any] = _load_json(SCHEMA_PATH)
    assert tuple(schema["properties"]["family"]["enum"]) == FAMILIES_V100
    assert tuple(schema["properties"]["source"]["enum"]) == SOURCES_V100


def test_v100_committed_example_still_valid(validator: Draft202012Validator) -> None:
    """Commit'lenmiş v1.0.0 era örnek 1.1.0 şemasında geçerli kalmalıdır."""
    _assert_valid(
        validator, _load_json(EXAMPLE_PATH), "contracts/examples/autopilot_def.example"
    )


def test_v110_sample_valid(validator: Draft202012Validator) -> None:
    """Yeni alanların tamamını kullanan v1.1.0 örneği şemaya tam uymalıdır."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "tests/data/autopilot_def_v110_sample.json")
    for field in NEW_FIELDS:
        assert field in sample, f"örnekte {field} alanı eksik"


def test_new_fields_are_optional(validator: Draft202012Validator) -> None:
    """Yeni alanların hiçbiri olmadan (v1.0.0 biçimi) belge geçerlidir."""
    payload = _load_json(EXAMPLE_PATH)
    for field in NEW_FIELDS:
        assert field not in payload
    _assert_valid(validator, payload, "v1.0.0 biçimi (yeni alanlar yok)")


@pytest.mark.parametrize("field", ["name", "generation", "family", "source"])
def test_required_root_fields_still_enforced(
    validator: Draft202012Validator, field: str
) -> None:
    """Zorunlu dört kök alandan biri eksikse belge reddedilir."""
    payload = _load_json(EXAMPLE_PATH)
    payload.pop(field)
    _assert_invalid(validator, payload, f"{field} eksik")


def test_structure_requires_blocks(validator: Draft202012Validator) -> None:
    """structure bloğu görünüyorsa blocks zorunlu kalır."""
    _assert_invalid(validator, _payload(structure={}), "structure={}")


@pytest.mark.parametrize("family", [*FAMILIES_V100, "bilinmeyen_aile"])
def test_family_enum_behavior_unchanged(
    validator: Draft202012Validator, family: str
) -> None:
    """v1.0.0 aile değerleri geçerli; enum dışı değer reddedilir."""
    candidate = _payload(family=family)
    if family in FAMILIES_V100:
        _assert_valid(validator, candidate, f"family={family}")
    else:
        _assert_invalid(validator, candidate, f"family={family}")


# ------------------------------------------------------------------ gain_schedule


def test_gain_schedule_valid(validator: Draft202012Validator) -> None:
    """Faz adı → kazanç sözlüğü eşlemesi (örnek, boş, boş kazanç sözlüğü) geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "gain_schedule (örnek)")
    _assert_valid(validator, _payload(gain_schedule={}), "gain_schedule={}")
    _assert_valid(
        validator,
        _payload(gain_schedule={"cruise": {}, "landing": {"mc_roll_p": 0.3, "kv": 2}}),
        "boş kazanç sözlüğü ve tamsayı kazanç",
    )


@pytest.mark.parametrize(
    "gain_schedule",
    [
        {"takeoff": 0.4},
        {"takeoff": [0.4, 0.5]},
        {"takeoff": {"mc_roll_p": "0.4"}},
        {"takeoff": {"mc_roll_p": None}},
        {"takeoff": {"mc_roll_p": {"ic": 0.1}}},
        ["takeoff"],
        "takeoff",
        None,
    ],
)
def test_gain_schedule_invalid(validator: Draft202012Validator, gain_schedule: Any) -> None:
    """Faz değeri sözlük değilse ya da kazanç sayısal değilse reddedilir."""
    _assert_invalid(
        validator,
        _payload(gain_schedule=gain_schedule),
        f"gain_schedule={gain_schedule!r}",
    )


# ------------------------------------------------------------------ limits


def test_limits_valid(validator: Draft202012Validator) -> None:
    """Kanal → sayı ve kanal → serbest sözlük değerleri geçerlidir."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "limits (örnek)")
    _assert_valid(validator, _payload(limits={}), "limits={}")
    _assert_valid(
        validator,
        _payload(limits={"roll_rate_dps": 180, "pitch": {"min": -60, "max": 60}}),
        "sayı ve sözlük karışık",
    )
    _assert_valid(validator, _payload(limits={"pitch": {"min": -1, "max": 1, "alt": {}}}), "iç içe")


@pytest.mark.parametrize(
    "limits",
    [
        {"roll_rate_dps": "180"},
        {"roll_rate_dps": [180]},
        {"roll_rate_dps": True},
        {"pitch": None},
        ["roll_rate_dps"],
        180,
        None,
    ],
)
def test_limits_invalid(validator: Draft202012Validator, limits: Any) -> None:
    """Sayı/sözlük dışı kanal değeri ve dizi/temel tür reddedilir."""
    _assert_invalid(validator, _payload(limits=limits), f"limits={limits!r}")


# ------------------------------------------------------------------ fcs_blocks


def test_fcs_blocks_valid(validator: Draft202012Validator) -> None:
    """id+type zorunlu blok dizisi; params opsiyonel serbest sözlüktür."""
    sample: dict[str, Any] = _load_json(SAMPLE_PATH)
    _assert_valid(validator, sample, "fcs_blocks (örnek)")
    _assert_valid(validator, _payload(fcs_blocks=[]), "fcs_blocks=[]")
    _assert_valid(
        validator,
        _payload(fcs_blocks=[{"id": "pid_1", "type": "pid"}]),
        "params'sız blok",
    )
    _assert_valid(
        validator,
        _payload(
            fcs_blocks=[
                {"id": "pid_1", "type": "pid", "params": {}},
                {"id": "lqr_1", "type": "lqr", "params": {"q": [1, 2], "r": {"w": 0.5}}},
            ]
        ),
        "params'lı bloklar",
    )


@pytest.mark.parametrize(
    "fcs_blocks",
    [
        [{"type": "pid"}],
        [{"id": "pid_1"}],
        [{"id": "", "type": "pid"}],
        [{"id": "pid_1", "type": ""}],
        [{"id": "pid_1", "type": "pid", "params": [1, 2]}],
        [{"id": "pid_1", "type": "pid", "params": "kp=1"}],
        [{"id": "pid_1", "type": "pid", "bilinmeyen": 1}],
        [{"id": 1, "type": "pid"}],
        ["pid_1"],
        {"id": "pid_1", "type": "pid"},
    ],
)
def test_fcs_blocks_invalid(validator: Draft202012Validator, fcs_blocks: Any) -> None:
    """Eksik/boş id-type, sözlük olmayan params ve kapalı blok ihlali reddedilir."""
    _assert_invalid(
        validator, _payload(fcs_blocks=fcs_blocks), f"fcs_blocks={fcs_blocks!r}"
    )


# ------------------------------------------------------------------ architecture


@pytest.mark.parametrize("architecture", ["px4_mc_cascaded_pid", "lqr_augmented", ""])
def test_architecture_valid(validator: Draft202012Validator, architecture: str) -> None:
    """Serbest mimari metni geçerlidir."""
    _assert_valid(validator, _payload(architecture=architecture), f"architecture={architecture!r}")


@pytest.mark.parametrize("architecture", [7, ["pid"], {"name": "pid"}, True, None])
def test_architecture_invalid(
    validator: Draft202012Validator, architecture: Any
) -> None:
    """Metin dışı mimari değeri reddedilir."""
    _assert_invalid(
        validator, _payload(architecture=architecture), f"architecture={architecture!r}"
    )
