"""W12 D2 A1 — yeni ``flight_summary`` özet alanları (üretici: ``runner_jsbsim``).

Kapsam (plan §4 + §5 D2 A1):

* ``runner.summarize`` yeni kw-only alanları (``fuel_used_kg``, ``distance_nm``,
  ``fuel_per_nm_kg``, ``td_speed_error_kt``, ``speed_track_rms_kt``,
  ``alt_track_rms_ft``, ``control_saturation_frac``, ``landing_distance_m``)
  varsayılan/türetim/doğrulama davranışı,
* ``_dropped_summary`` (altyapı hatası) güvenliği ve şema geçerliliği,
* ``worker_entry`` alan aktarımı (sahte ``run_flight`` ile),
* ``@pytest.mark.sim`` tek gerçek uçuş: anahtarlar, türetim eşitlikleri,
  aralıklar ve şema geçerliliği.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

import runner_jsbsim.runner as runner_mod
from runner_jsbsim.runner import _dropped_summary, summarize

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = REPO_ROOT / "contracts" / "schemas" / "flight_summary.schema.json"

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


def _validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _scenario(scenario_id: str = "m44-000000") -> dict[str, Any]:
    return {"scenario_id": scenario_id}


def _schema_errors(summary: dict[str, Any]) -> list[str]:
    validator = _validator()
    return [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}"
        for err in validator.iter_errors(summary)
    ]


# ------------------------------------------------------------------ varsayılan / türetim


def test_summarize_defaults_new_fields_present_and_safe() -> None:
    summary = summarize(_scenario(), "full_success", 2.1)
    for field in NEW_FIELDS:
        assert field in summary, field
    assert summary["fuel_used_kg"] is None
    assert summary["distance_nm"] is None
    assert summary["fuel_per_nm_kg"] is None
    assert summary["td_speed_error_kt"] is None
    assert summary["speed_track_rms_kt"] is None
    assert summary["alt_track_rms_ft"] is None
    assert summary["control_saturation_frac"] == 0.0
    assert summary["landing_distance_m"] is None
    # Mevcut alanlar değişmedi.
    assert summary["outcome"] == "full_success"
    assert summary["failure_reasons"] == []
    assert summary["sink_rate_ms"] == 0.0
    assert summary["max_g"] == 2.1
    assert not _schema_errors(summary)


def test_summarize_derives_fuel_per_nm_and_td_speed_error() -> None:
    touchdown = {"agl_ft": 0.0, "sink_ms": 0.45, "vc_kt": 146.8, "timestamp": 231.5}
    summary = summarize(
        _scenario(),
        "full_success",
        2.0,
        touchdown=touchdown,
        fuel_used_kg=1200.0,
        distance_nm=400.0,
    )
    assert summary["fuel_used_kg"] == pytest.approx(1200.0)
    assert summary["distance_nm"] == pytest.approx(400.0)
    assert summary["fuel_per_nm_kg"] == pytest.approx(3.0)
    assert summary["td_speed_error_kt"] == pytest.approx(-3.2)
    assert summary["fuel_per_nm_kg"] == pytest.approx(
        summary["fuel_used_kg"] / summary["distance_nm"]
    )

    # Açık değer türetmeyi ezer.
    explicit = summarize(
        _scenario(),
        "full_success",
        2.0,
        touchdown=touchdown,
        fuel_used_kg=1200.0,
        distance_nm=400.0,
        fuel_per_nm_kg=2.5,
        td_speed_error_kt=4.0,
        speed_track_rms_kt=6.5,
        alt_track_rms_ft=42.25,
        control_saturation_frac=0.125,
        landing_distance_m=312.5,
    )
    assert explicit["fuel_per_nm_kg"] == pytest.approx(2.5)
    assert explicit["td_speed_error_kt"] == pytest.approx(4.0)
    assert explicit["speed_track_rms_kt"] == pytest.approx(6.5)
    assert explicit["alt_track_rms_ft"] == pytest.approx(42.25)
    assert explicit["control_saturation_frac"] == pytest.approx(0.125)
    assert explicit["landing_distance_m"] == pytest.approx(312.5)


def test_summarize_fuel_per_nm_none_when_distance_zero_or_missing() -> None:
    zero = summarize(_scenario(), "full_success", 2.0, fuel_used_kg=50.0, distance_nm=0.0)
    assert zero["distance_nm"] == 0.0
    assert zero["fuel_per_nm_kg"] is None
    missing = summarize(_scenario(), "full_success", 2.0, fuel_used_kg=50.0)
    assert missing["fuel_per_nm_kg"] is None
    explicit_zero = summarize(
        _scenario(), "full_success", 2.0, fuel_used_kg=10.0, distance_nm=0.0, fuel_per_nm_kg=1.5
    )
    assert explicit_zero["fuel_per_nm_kg"] is None


def test_summarize_td_speed_error_none_without_touchdown() -> None:
    assert summarize(_scenario(), "partial_success", 2.0)["td_speed_error_kt"] is None
    # Açık değer verilmişse temas bloğu olmasa da korunur.
    summary = summarize(_scenario(), "full_success", 2.0, td_speed_error_kt=-1.5)
    assert summary["td_speed_error_kt"] == pytest.approx(-1.5)
    # Temas + vc_kt tam 150 → 0.0 hatası.
    at_target = summarize(
        _scenario(),
        "full_success",
        2.0,
        touchdown={"agl_ft": 0.0, "sink_ms": 0.3, "vc_kt": 150.0, "timestamp": 200.0},
    )
    assert at_target["td_speed_error_kt"] == pytest.approx(0.0)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("fuel_used_kg", -0.1),
        ("distance_nm", -1.0),
        ("fuel_per_nm_kg", -0.01),
        ("speed_track_rms_kt", -0.5),
        ("alt_track_rms_ft", -10.0),
        ("landing_distance_m", -0.01),
        ("control_saturation_frac", -0.001),
        ("control_saturation_frac", 1.001),
        ("fuel_used_kg", float("nan")),
        ("distance_nm", float("inf")),
        ("td_speed_error_kt", float("nan")),
        ("td_speed_error_kt", "2.0"),
        ("td_speed_error_kt", True),
        ("speed_track_rms_kt", "fast"),
        ("control_saturation_frac", None),
        ("control_saturation_frac", False),
        ("landing_distance_m", []),
    ],
)
def test_summarize_rejects_invalid_new_field_values(field: str, bad: Any) -> None:
    with pytest.raises(ValueError, match=field):
        summarize(_scenario(), "full_success", 2.0, **{field: bad})


def test_summarize_accepts_zero_and_saturation_bounds() -> None:
    summary = summarize(
        _scenario(),
        "full_success",
        2.0,
        fuel_used_kg=0.0,
        distance_nm=0.0,
        speed_track_rms_kt=0.0,
        alt_track_rms_ft=0.0,
        control_saturation_frac=1.0,
        landing_distance_m=0.0,
        td_speed_error_kt=-30.0,
    )
    assert summary["control_saturation_frac"] == 1.0
    assert summary["td_speed_error_kt"] == -30.0
    assert summary["landing_distance_m"] == 0.0
    assert not _schema_errors(summary)


# ------------------------------------------------------------------ _dropped_summary / worker_entry


def test_dropped_summary_safe_and_schema_valid() -> None:
    dropped = _dropped_summary(_scenario("m44-000099"), error="RuntimeError: boom")
    assert dropped["outcome"] == "failure"
    assert dropped["infra_failure"] is True
    assert dropped["infra_error"] == "RuntimeError: boom"
    for field in NEW_FIELDS:
        assert field in dropped
    assert dropped["fuel_used_kg"] is None
    assert dropped["distance_nm"] is None
    assert dropped["fuel_per_nm_kg"] is None
    assert dropped["td_speed_error_kt"] is None
    assert dropped["speed_track_rms_kt"] is None
    assert dropped["alt_track_rms_ft"] is None
    assert dropped["control_saturation_frac"] == 0.0
    assert dropped["landing_distance_m"] is None
    assert not _schema_errors(dropped)
    no_error = _dropped_summary(_scenario())
    assert "infra_error" not in no_error
    assert not _schema_errors(no_error)


def test_worker_entry_forwards_new_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """``worker_entry`` ``run_flight`` metriklerindeki yeni alanları özete aktarır."""
    monkeypatch.setattr(runner_mod, "require_jsbsim", lambda: object())
    captured: dict[str, Any] = {}

    def fake_run_flight(scenario: dict[str, Any], autopilot_def: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        captured.update({"scenario": scenario, "autopilot_def": autopilot_def, **kwargs})
        return {
            "outcome": "full_success",
            "reasons": [],
            "max_g": 2.2,
            "max_g_flight": 2.2,
            "max_g_land": 1.8,
            "crash_cause": None,
            "sink_rate_ms": 0.5,
            "tailstrike": False,
            "runway_deviation_m": 1.2,
            "recovery_time_s": 0.0,
            "touchdown": {"agl_ft": 0.0, "sink_ms": 0.5, "vc_kt": 152.5, "timestamp": 230.0},
            "fuel_used_kg": 1234.5,
            "distance_nm": 410.25,
            "fuel_per_nm_kg": 3.00914,
            "td_speed_error_kt": 2.5,
            "speed_track_rms_kt": 7.25,
            "alt_track_rms_ft": 50.5,
            "control_saturation_frac": 0.03125,
            "landing_distance_m": 0.0,
        }

    monkeypatch.setattr(runner_mod, "run_flight", fake_run_flight)
    scenario = _scenario("m44-000000")
    autopilot_def = {"name": "stub", "generation": 0, "family": "px4_param", "source": "twin"}
    aircraft_def = {"aircraft_id": "x"}
    out = runner_mod.worker_entry(
        [scenario], "", autopilot_def, None, True, 1.0, None, aircraft_def
    )
    assert len(out) == 1
    summary = out[0]
    assert captured["scenario"] == scenario
    assert captured["aircraft_def"] == aircraft_def
    assert captured["use_twin_commands"] is True
    assert captured["telemetry_path"] is None
    assert summary["fuel_used_kg"] == pytest.approx(1234.5)
    assert summary["distance_nm"] == pytest.approx(410.25)
    assert summary["fuel_per_nm_kg"] == pytest.approx(3.00914)
    assert summary["td_speed_error_kt"] == pytest.approx(2.5)
    assert summary["speed_track_rms_kt"] == pytest.approx(7.25)
    assert summary["alt_track_rms_ft"] == pytest.approx(50.5)
    assert summary["control_saturation_frac"] == pytest.approx(0.03125)
    assert summary["landing_distance_m"] == 0.0
    assert not _schema_errors(summary)


def test_worker_entry_drops_to_safe_summary_on_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_mod, "require_jsbsim", lambda: object())

    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("sim patladi")

    monkeypatch.setattr(runner_mod, "run_flight", boom)
    out = runner_mod.worker_entry([_scenario("m44-000077")], "", {"name": "stub"}, None, True, 1.0)
    assert len(out) == 1
    summary = out[0]
    assert summary["infra_failure"] is True
    assert "sim patladi" in summary["infra_error"]
    assert summary["fuel_per_nm_kg"] is None and summary["td_speed_error_kt"] is None
    assert not _schema_errors(summary)


# ------------------------------------------------------------------ gerçek uçuş (sim)


@pytest.mark.sim
def test_sim_single_flight_summary_new_fields() -> None:
    """Gerçek JSBSim uçuşu: yeni alanlar dolu, türetim eşitlikleri tutar, şema geçerli."""
    jsbsim = pytest.importorskip("jsbsim")  # noqa: F841 — bağımlılık kapısı
    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
    from scenarios.mission import gen_mission_scenarios

    scenario = gen_mission_scenarios(20, seed=44)[0]
    aircraft_def = default_aircraft_definition().to_dict()
    summaries = runner_mod.worker_entry(
        [scenario],
        "",
        copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF)),
        None,
        True,
        1.0,
        None,
        aircraft_def,
    )
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary["infra_failure"] is False, summary.get("infra_error")
    for field in NEW_FIELDS:
        assert field in summary, field
    assert summary["fuel_used_kg"] is not None and summary["fuel_used_kg"] > 0.0
    assert summary["distance_nm"] is not None and summary["distance_nm"] > 0.0
    assert summary["fuel_per_nm_kg"] == pytest.approx(
        summary["fuel_used_kg"] / summary["distance_nm"], rel=2e-3
    )
    assert summary["speed_track_rms_kt"] is not None and summary["speed_track_rms_kt"] >= 0.0
    assert summary["alt_track_rms_ft"] is not None and summary["alt_track_rms_ft"] >= 0.0
    assert 0.0 <= summary["control_saturation_frac"] <= 1.0
    touchdown = summary.get("touchdown")
    if touchdown is not None:
        # flight.py hatayı ham td_vc_kt'den hesaplar; touchdown.vc_kt 1 ondalığa
        # yuvarlandığından yuvarlama payı (≤ 0,05 + 0,005) kadar sapabilir.
        assert summary["td_speed_error_kt"] == pytest.approx(
            float(touchdown["vc_kt"]) - 150.0, abs=0.06
        )
        assert summary["landing_distance_m"] is not None
        assert summary["landing_distance_m"] >= 0.0
    else:
        assert summary["td_speed_error_kt"] is None
        assert summary["landing_distance_m"] is None
    errors = _schema_errors(summary)
    assert not errors, "\n".join(errors)
