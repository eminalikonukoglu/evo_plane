"""W11 entegrasyon testleri (W11-EVOL): generated varyant, screen kapısı, layout, topoloji.

Kapsam:

* ``runner_jsbsim.flight.prepare_aircraft_variant``: ``topology`` bloklu v2
  tanımlar ``aircraft_xml.export_jsbsim_aircraft`` ile üretilmiş (generated)
  varyant yolundan geçer (``kind="generated"``, ``variant_cache.export_kind=
  "generated"``, motor yaması yok, ikinci çağrı önbellekten); legacy
  ``AircraftDefinition.example()`` eski ``export_f16_variant`` yolundan
  geçer ve ``variant_cache_key`` legacy anahtarı bayt-eşit kalır.
* ``orchestrator.run0.run_generation`` screen kapısı: legacy tanımda screen
  çağrılmaz; v2 tanımda otomatik (``None``) veya ``screen=True`` ile çağrılır;
  ret → uçuş yok, ``screened_out`` özeti, ``screening.json``, ``GEN_SCREENED``
  olayı; ``screen=False`` v2'de kapatır; ``evolve_generation(..., screen=...)``
  reddi ``screened_out`` özetiyle döndürür.
* ``orchestrator.multigen.run_generations``: screened_out aday → uçuşsuz
  ``held`` (``veto_reasons=["screen_reddi"]``, ``errors=[]``, paired koşu
  yok, ``morph_attempt += 1``); ``layout="flying_wing"`` gen_000 tabanı
  ``family_definition``; bilinmeyen layout ``ValueError``; state/resume
  ``layout`` kalıcılığı.
* ``orchestrator.cli`` ``run-gens --layout``: parser/aktarım/--help/bilinmeyen
  layout hata kodu.
* ``airframe.morphology``: legacy döngü değişmedi; ``morph_proposal_for_round_v2``
  döngüsü; ``morph_step(..., proposal="topology")`` ``next_family`` ile aile
  değiştirir, ``morph_genes`` korunur, ``family_switch`` raporlanır; legacy
  tanımda ``ran=False``; ``run0._morph_leg`` v2'de v2 döngüsünü kullanır;
  ``evolve_generation`` aile değişimini ``aircraft_def.json``/özet/diff'e yazar.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import pytest

from orchestrator import multigen, run0
from orchestrator.chain_state import load_run_state
from orchestrator.multigen import run_generations
from orchestrator.state import EVENTS_FILENAME, GEN_SCREENED

TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)


def _read_events(path: Path) -> list[dict[str, Any]]:
    """JSONL olay günlüğünü satır listesine çevirir (dosya yoksa boş liste)."""
    if not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _read_json(path: Path) -> Any:
    """UTF-8 JSON dosyasını okur."""
    return json.loads(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------ runner/run_flight stub


class _RecordingRunner:
    """Tier1Runner dublörü: çağrıları kaydeder, tam başarılı özet döner."""

    def __init__(self, workers: int, outcome: str = "full_success") -> None:
        self.workers = workers
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
        **kwargs: Any,
    ) -> list[dict]:
        """Çağrıyı kaydeder; her senaryo için deterministik özet satırı üretir."""
        self.calls.append(
            {
                "tag": tag,
                "workers": self.workers,
                "seed": int(str(scenarios[0]["scenario_id"]).split("-", 1)[0][1:]),
                "scenario_ids": [str(item["scenario_id"]) for item in scenarios],
                "twin": bool(use_twin_commands),
                "aircraft_def": copy.deepcopy(aircraft_def),
                "cruise_speedup": kwargs.get("cruise_speedup"),
            }
        )
        rows: list[dict[str, Any]] = []
        for index, item in enumerate(scenarios):
            rows.append(
                {
                    "scenario_id": str(item["scenario_id"]),
                    "tier": "tier1",
                    "outcome": self.outcome,
                    "max_g": 2.0 + 0.1 * index,
                    "max_g_land": 2.0 + 0.1 * index,
                    "max_g_flight": 2.0 + 0.1 * index,
                    "failure_reasons": [],
                    "tailstrike": False,
                }
            )
        return rows


def _stub_run_flight(calls: list[dict[str, Any]]) -> Any:
    """Şampiyon uçuşu stub'ı: çağrıyı kaydeder, telemetri CSV'si yazar."""

    def stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "aircraft_def": copy.deepcopy(aircraft_def),
                "twin": bool(use_twin_commands),
                "cruise_speedup": kwargs.get("cruise_speedup"),
            }
        )
        if telemetry_path is not None:
            telemetry_path.write_text(
                TELEMETRY_HEADER
                + "0.0000,2,22000.0,20000.0,284.0,506.0,0.0,0.02,0.0,0.3,1.2,3.4\n",
                encoding="utf-8",
            )
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {
                "scenario_id": str(scenario["scenario_id"]),
                "tier": "tier1",
            },
        }

    return stub


def _install_runner_stubs(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[_RecordingRunner], list[dict[str, Any]]]:
    """``run0.Tier1Runner`` + ``run0.run_flight`` stub'larını bağlar."""
    created: list[_RecordingRunner] = []
    flight_calls: list[dict[str, Any]] = []

    def factory(workers: int) -> _RecordingRunner:
        runner = _RecordingRunner(workers)
        created.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", _stub_run_flight(flight_calls))
    return created, flight_calls


def _stub_screen(
    monkeypatch: pytest.MonkeyPatch,
    *,
    ok: bool = True,
    reasons: list[str] | None = None,
) -> list[dict[str, Any]]:
    """``airframe.screening.screen_definition`` stub'ı (çağrı kayıtlı)."""
    from airframe import screening

    calls: list[dict[str, Any]] = []

    def fake(definition: Any, *, box: Any = None) -> dict[str, Any]:
        del box
        calls.append(copy.deepcopy(definition))
        reason_list = list(reasons or ([] if ok else ["static_margin:-0.02<0.02"]))
        return {
            "ok": bool(ok),
            "reasons": reason_list,
            "checks": {"schema": {"ok": True}},
            "metrics": {},
            "timing_s": 0.001,
            "summary": "OK" if ok else "RET: " + "; ".join(reason_list),
        }

    monkeypatch.setattr(screening, "screen_definition", fake)
    return calls


def _v2_definition(layout: str = "flying_wing") -> dict[str, Any]:
    """Legacy örnek + ``topology`` bloğu (v2 tanım; screen stub testleri için)."""
    from airframe.definition import AircraftDefinition

    data = AircraftDefinition.example().to_dict()
    data["aircraft_id"] = f"jet_w11_{layout}_stub"
    data["topology"] = {"layout": layout}
    return data


# ----------------------------------------------- 1) varyant seçici (flight.py)


def test_variant_cache_key_legacy_byte_equal_and_generated_distinct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legacy anahtar eski formülle bayt-eşit; generated anahtar farklı."""
    from airframe import xml_export
    from airframe.definition import AircraftDefinition
    from runner_jsbsim import flight as flight_mod

    legacy = AircraftDefinition.example().to_dict()

    def legacy_formula(definition: dict[str, Any], *, engine_patch: bool) -> str:
        payload = {
            "cache_schema": flight_mod.VARIANT_CACHE_SCHEMA,
            "export": {
                "aero_scaling": flight_mod._VARIANT_AERO_SCALING,
                "engine_patch": bool(engine_patch),
            },
            "exporter_sha256": hashlib.sha256(
                Path(xml_export.__file__).read_bytes()
            ).hexdigest(),
            "aircraft_def": definition,
        }
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    assert flight_mod.variant_cache_key(legacy) == legacy_formula(
        legacy, engine_patch=True
    )
    assert flight_mod.variant_cache_key(legacy, engine_patch=False) == legacy_formula(
        legacy, engine_patch=False
    )
    assert flight_mod.variant_cache_key(
        legacy, export_kind="legacy", engine_patch=False
    ) == flight_mod.variant_cache_key(legacy, engine_patch=False)
    generated = flight_mod.variant_cache_key(legacy, export_kind="generated")
    assert generated != flight_mod.variant_cache_key(legacy)
    assert generated == flight_mod.variant_cache_key(
        legacy, engine_patch=False, export_kind="generated"
    )
    with pytest.raises(ValueError):
        flight_mod.variant_cache_key(legacy, export_kind="bilinmeyen")


def test_prepare_aircraft_variant_legacy_path_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legacy (topology yok) tanım eski ``export_f16_variant`` yolundan geçer."""
    from airframe import xml_export
    from airframe.definition import AircraftDefinition
    from runner_jsbsim import flight as flight_mod

    monkeypatch.setenv(flight_mod.VARIANT_CACHE_ENV, str(tmp_path / "vcache"))
    calls: list[dict[str, Any]] = []

    def fake_export(
        definition: Any,
        out_dir: str | Path,
        *,
        reset_name: str = "gen_variant",
        payload_kg: float = 0.0,
        payload_station_m: float = 0.0,
        avionics_kg: float = 0.0,
        avionics_station_m: float = 0.0,
        aero_scaling: bool = False,
        engine_patch: bool = False,
    ) -> dict[str, Any]:
        del payload_kg, payload_station_m, avionics_kg, avionics_station_m
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{reset_name}.xml").write_text("<fdm_config/>", encoding="utf-8")
        (out / f"reset_{reset_name}.xml").write_text(
            "<initialize/>", encoding="utf-8"
        )
        calls.append(
            {
                "aircraft_id": definition.aircraft_id,
                "engine_patch": engine_patch,
                "aero_scaling": aero_scaling,
            }
        )
        report: dict[str, Any] = {
            "aircraft_id": definition.aircraft_id,
            "model": reset_name,
            "out_dir": str(out.resolve()),
            "files": {
                "aircraft_xml": f"{reset_name}.xml",
                "reset_xml": f"reset_{reset_name}.xml",
                "copied": [],
            },
            "paths": {
                "aircraft": str((out / f"{reset_name}.xml").resolve()),
                "reset": str((out / f"reset_{reset_name}.xml").resolve()),
            },
            "sha256": {f"{reset_name}.xml": "x", f"reset_{reset_name}.xml": "y"},
            "aero_scaling": {
                "enabled": bool(aero_scaling),
                "identity": False,
                "scale_factors": {"cl_alpha_ratio": 1.05},
            },
        }
        if engine_patch:
            report["engine_patch"] = {
                "identity": False,
                "thrust_scale": 1.05,
                "changes": {},
            }
        return report

    monkeypatch.setattr(xml_export, "export_f16_variant", fake_export)
    monkeypatch.setattr(xml_export, "verify_variant", lambda report: True)

    legacy = AircraftDefinition.example().to_dict()
    entry = flight_mod.prepare_aircraft_variant(legacy)
    assert len(calls) == 1
    assert calls[0]["aircraft_id"] == legacy["aircraft_id"]
    assert calls[0]["aero_scaling"] is True
    # W12 D1: example 2×76000 N = 152 kN toplam ölçek 1.178294 bant içidir →
    # motor yaması istenir (eski W10 pini "76000 N bant dışı → yama yok" idi).
    assert calls[0]["engine_patch"] is True
    assert entry["manifest"].get("kind") != "generated"
    assert "export_kind" not in entry["manifest"]["variant_cache"]
    assert entry["manifest"]["variant_cache"]["engine_patch_requested"] is True
    assert entry["manifest"]["variant_cache"]["engine_patch_applied"] is True
    assert entry["manifest"]["variant_cache"]["engine_patch_skip_reason"] is None
    assert "variant_cache" not in entry  # generated yolda eklenir
    assert "engine_patch" not in entry  # uygulanan legacy yamada entry alanı eklenmez
    assert "engine_patch_skip_reason" not in entry
    assert entry["cache_key"] == flight_mod.variant_cache_key(
        legacy, engine_patch=True
    )
    second = flight_mod.prepare_aircraft_variant(copy.deepcopy(legacy))
    assert second["from_cache"] is True
    assert len(calls) == 1
    assert second["manifest"]["variant_cache"]["engine_patch_applied"] is True
    assert "engine_patch_skip_reason" not in second


@pytest.mark.sim
@pytest.mark.parametrize("layout", ["conventional", "flying_wing"])
def test_prepare_aircraft_variant_generated_path_and_cache(
    layout: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v2 tanım → generated export (aircraft_xml) + manifest + önbellek isabeti."""
    from airframe.families import family_definition
    from runner_jsbsim import flight as flight_mod

    monkeypatch.setenv(flight_mod.VARIANT_CACHE_ENV, str(tmp_path / "vcache"))
    definition = family_definition(layout, generation=0)
    first = flight_mod.prepare_aircraft_variant(definition)
    assert first["from_cache"] is False
    assert first["race_lost"] is False
    assert first["aircraft_id"] == definition["aircraft_id"]
    assert first["reset_ic"] == f"reset_{first['model']}"
    assert first["empty_mass_kg"] == pytest.approx(
        float(definition["mass"]["empty_kg"])
    )
    xml_path = Path(first["aircraft_xml"])
    reset_path = Path(first["reset_xml"])
    assert xml_path.is_file() and xml_path.name == f"{first['model']}.xml"
    assert reset_path.is_file() and reset_path.name == f"reset_{first['model']}.xml"
    assert Path(first["out_dir"]).is_dir()
    manifest_path = Path(first["out_dir"]) / "manifest.json"
    assert manifest_path.is_file()
    manifest = _read_json(manifest_path)
    assert manifest["kind"] == "generated"
    assert manifest["genome_version"] == 2
    assert manifest["variant_cache"]["export_kind"] == "generated"
    # W12 D1 (A3 + A1) + W12.1: generated yol da motor yaması bloğu taşır.
    # W12.1 bant 0.30–1.60 → conventional 1×76000 N (0.589) bant İÇİ: applied
    # True, identity False, motor dosyası yamalı (changes milthrust/maxthrust).
    # flying_wing 1×12000 N (0.093) hâlâ bant DIŞI: applied False, identity
    # True (stok motor kopyası) ve açık skip_reason.
    expect_applied = layout == "conventional"
    assert manifest["variant_cache"]["engine_patch_requested"] is True
    assert manifest["variant_cache"]["engine_patch_applied"] is expect_applied
    skip_reason = manifest["variant_cache"]["engine_patch_skip_reason"]
    assert manifest["variant_cache"]["key"] == first["cache_key"]
    assert "engine_patch" in manifest
    engine_patch = manifest["engine_patch"]
    assert engine_patch["applied"] is expect_applied
    assert engine_patch["identity"] is (not expect_applied)
    assert engine_patch["skip_reason"] == skip_reason
    assert engine_patch["count"] == definition["engine"]["count"]
    assert engine_patch["total_thrust_n"] == pytest.approx(
        float(definition["engine"]["count"]) * float(definition["engine"]["max_thrust_n"])
    )
    assert engine_patch["per_engine_thrust_scale"] == pytest.approx(
        float(definition["engine"]["max_thrust_n"]) / 129000.0
    )
    assert engine_patch["thrust_scale"] == pytest.approx(
        float(definition["engine"]["count"])
        * float(definition["engine"]["max_thrust_n"])
        / 129000.0
    )
    if expect_applied:
        assert skip_reason is None
        assert set(engine_patch["changes"]) == {"milthrust", "maxthrust"}
        assert engine_patch["values"]["maxthrust"] == pytest.approx(
            29000.0 * float(definition["engine"]["max_thrust_n"]) / 129000.0
        )
    else:
        assert isinstance(skip_reason, str) and "thrust_scale bant dışı" in skip_reason
        assert engine_patch["changes"] == {}
    assert manifest["out_dir"] == first["out_dir"]
    assert manifest["paths"]["aircraft"] == str(xml_path.resolve())
    assert manifest["paths"]["reset"] == str(reset_path.resolve())
    # Entry (A1 ek düzeltmesi): atlanan yamada legacy ile aynı alanlar; uygulanan
    # yamada entry'ye engine_patch alanı eklenmez (kanıt manifest["engine_patch"]).
    if expect_applied:
        assert "engine_patch" not in first
        assert "engine_patch_skip_reason" not in first
    else:
        assert first["engine_patch"] is False
        assert first["engine_patch_skip_reason"] == skip_reason
    assert first["manifest"]["kind"] == "generated"
    assert first["variant_cache"]["export_kind"] == "generated"
    assert first["variant_cache"]["engine_patch_requested"] is True
    assert first["variant_cache"]["engine_patch_applied"] is expect_applied
    assert first["variant_cache"]["engine_patch_skip_reason"] == skip_reason
    assert first["cache_key"] == flight_mod.variant_cache_key(
        definition, export_kind="generated"
    )
    assert first["cache_key"] != flight_mod.variant_cache_key(definition)
    assert xml_path.read_text(encoding="utf-8").find("evo_plane W11-XML") >= 0
    from airframe import xml_export

    _name, stock_engine = xml_export.locate_stock_engine_xml()
    engine_bytes = (Path(first["out_dir"]) / "engine/F100-PW-229.xml").read_bytes()
    if expect_applied:
        # Yamalı motor dosyası stok şablondan farklı (milthrust/maxthrust değişti).
        assert engine_bytes != stock_engine.read_bytes()
        disk_values = xml_export._engine_tag_values(
            engine_bytes.decode("utf-8"), xml_export._ENGINE_PATCH_TAGS
        )
        assert disk_values == pytest.approx(engine_patch["values"])
        assert disk_values["maxthrust"] == pytest.approx(29000.0 * 76000.0 / 129000.0)
    else:
        # Atlanan yamada motor dosyası stok şablonun bayt-eşit kopyasıdır.
        assert engine_bytes == stock_engine.read_bytes()

    started = time.perf_counter()
    second = flight_mod.prepare_aircraft_variant(copy.deepcopy(definition))
    cached_s = time.perf_counter() - started
    assert second["from_cache"] is True
    assert second["export_s"] == 0.0
    assert second["cache_key"] == first["cache_key"]
    assert second["out_dir"] == first["out_dir"]
    assert second["variant_cache"]["export_kind"] == "generated"
    assert second["variant_cache"]["engine_patch_applied"] is expect_applied
    assert second["variant_cache"]["engine_patch_skip_reason"] == skip_reason
    if expect_applied:
        assert "engine_patch" not in second
        assert "engine_patch_skip_reason" not in second
    else:
        assert second["engine_patch"] is False
        assert second["engine_patch_skip_reason"] == skip_reason
    assert second["race_lost"] is False
    assert cached_s < 2.0  # önbellek isabeti export yapmaz


# ------------------------------------------------------- 2) run0 screen kapısı


def test_run_generation_legacy_does_not_call_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legacy tanım (topology yok) → screen hiç çağrılmaz (varsayılan None)."""
    from airframe.definition import AircraftDefinition

    screen_calls = _stub_screen(monkeypatch, ok=False)
    runners, flight_calls = _install_runner_stubs(monkeypatch)
    definition = AircraftDefinition.example().to_dict()
    summary = run0.run_generation(
        count=2,
        seed=7,
        out_root=tmp_path,
        aircraft_def=definition,
        write_telemetry=False,
        write_snapshot=False,
    )
    assert screen_calls == []
    assert runners and len(runners[0].calls) == 1
    assert flight_calls == []
    assert "screened_out" not in summary
    assert "screening_path" not in summary
    assert not (tmp_path / "artifacts" / "gen0_run" / "screening.json").exists()
    assert summary["success_rate"] == pytest.approx(1.0)


@pytest.mark.parametrize("layout", ["flying_wing", "conventional"])
def test_run_generation_v2_screen_ok_runs_runner_and_writes_screening(
    layout: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v2 tanım + screen OK → screening.json yazılır, runner çağrılır."""
    screen_calls = _stub_screen(monkeypatch, ok=True)
    runners, _ = _install_runner_stubs(monkeypatch)
    definition = _v2_definition(layout)
    summary = run0.run_generation(
        count=2,
        seed=11,
        out_root=tmp_path,
        generation=1,
        aircraft_def=definition,
        write_telemetry=False,
        write_snapshot=False,
    )
    run_dir = tmp_path / "artifacts" / "gen1_run"
    screening_path = run_dir / "screening.json"
    assert len(screen_calls) == 1
    assert screen_calls[0]["topology"]["layout"] == layout
    assert screening_path.is_file()
    report = _read_json(screening_path)
    assert report["ok"] is True
    assert len(runners) == 1 and len(runners[0].calls) == 1
    assert "screened_out" not in summary
    assert summary["screening_path"] == str(screening_path)
    assert summary["success_rate"] == pytest.approx(1.0)
    assert (run_dir / "plan.json").is_file()
    assert (run_dir / "aircraft_def.json").is_file()
    assert (run_dir / "flight_summaries.json").is_file()


def test_run_generation_v2_screen_reject_no_flights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v2 tanım + screen RET → uçuş yok, screened_out özeti + GEN_SCREENED olayı."""
    reasons = ["static_margin:-0.021<0.02", "modes:hesaplanamadı:short_period"]
    screen_calls = _stub_screen(monkeypatch, ok=False, reasons=reasons)
    runners, flight_calls = _install_runner_stubs(monkeypatch)
    definition = _v2_definition("flying_wing")
    summary = run0.run_generation(
        count=3,
        seed=5,
        out_root=tmp_path,
        aircraft_def=definition,
        write_telemetry=True,
        write_snapshot=True,
    )
    run_dir = tmp_path / "artifacts" / "gen0_run"
    assert len(screen_calls) == 1
    assert runners == []  # Tier1Runner hiç kurulmadı
    assert flight_calls == []
    assert summary["screened_out"] is True
    assert summary["screen_reasons"] == reasons
    assert summary["success_rate"] == 0.0
    assert summary["partial_success_rate"] == 0.0
    assert summary["crash_rate"] == 0.0
    assert summary["max_g_p99"] == 0.0
    assert summary["max_g_peak"] == 0.0
    assert summary["tailstrike_rate"] == 0.0
    assert summary["count"] == 3
    assert summary["generation"] == 0
    assert summary["seed"] == 5
    assert summary["outcomes"] == {}
    assert summary["champion_scenario_id"] == ""
    assert summary["run_dir"] == str(run_dir)
    assert summary["screening_path"] == str(run_dir / "screening.json")
    assert "schema" in summary["screened"]
    assert summary["snapshot_dir"] is None
    assert summary["manifest_path"] == ""
    assert summary["metrics_path"] == ""
    assert summary["manifest_sha256"] == ""
    assert (run_dir / "screening.json").is_file()
    assert _read_json(run_dir / "screening.json")["ok"] is False
    assert (run_dir / "plan.json").is_file()
    assert (run_dir / "scenarios.json").is_file()
    assert (run_dir / "aircraft_def.json").is_file()
    assert not (run_dir / "flight_summaries.json").exists()
    assert list(run_dir.glob("champion_flight_*")) == []
    assert not (run_dir / "gen_000").exists()
    events = _read_events(tmp_path / EVENTS_FILENAME)
    screened_events = [item for item in events if item["event"] == GEN_SCREENED]
    assert len(screened_events) == 1
    assert screened_events[0]["generation"] == "0"
    assert "static_margin:-0.021<0.02" in screened_events[0]["reasons"]
    assert screened_events[0]["screening_path"] == str(run_dir / "screening.json")
    assert not any(item["event"] == "gen0_run_complete" for item in events)


def test_run_generation_screen_false_skips_v2_and_true_forces_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``screen=False`` v2'de ekranı kapatır; ``screen=True`` legacy'de de çalışır."""
    from airframe.definition import AircraftDefinition

    screen_calls = _stub_screen(monkeypatch, ok=True)
    runners, _ = _install_runner_stubs(monkeypatch)
    summary_v2 = run0.run_generation(
        count=1,
        seed=1,
        out_root=tmp_path / "v2",
        aircraft_def=_v2_definition("flying_wing"),
        screen=False,
        write_telemetry=False,
        write_snapshot=False,
    )
    assert screen_calls == []
    assert len(runners) == 1 and len(runners[0].calls) == 1
    assert "screened_out" not in summary_v2
    assert not (tmp_path / "v2" / "artifacts" / "gen0_run" / "screening.json").exists()

    legacy = AircraftDefinition.example().to_dict()
    summary_legacy = run0.run_generation(
        count=1,
        seed=1,
        out_root=tmp_path / "legacy",
        aircraft_def=legacy,
        screen=True,
        write_telemetry=False,
        write_snapshot=False,
    )
    assert len(screen_calls) == 1
    assert len(runners) == 2 and len(runners[1].calls) == 1
    screening_path = tmp_path / "legacy" / "artifacts" / "gen0_run" / "screening.json"
    assert screening_path.is_file()
    assert summary_legacy["screening_path"] == str(screening_path)
    assert "screened_out" not in summary_legacy


def test_run_generation_real_screen_with_family_definition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gerçek screen_definition + family_definition('flying_wing') (uçuş stub)."""
    from airframe.families import family_definition

    runners, _ = _install_runner_stubs(monkeypatch)
    definition = family_definition("flying_wing", generation=0)
    summary = run0.run_generation(
        count=1,
        seed=43,
        out_root=tmp_path,
        aircraft_def=definition,
        screen=True,
        write_telemetry=False,
        write_snapshot=False,
    )
    run_dir = tmp_path / "artifacts" / "gen0_run"
    screening_path = run_dir / "screening.json"
    assert screening_path.is_file()
    report = _read_json(screening_path)
    assert isinstance(report["ok"], bool)
    assert isinstance(report["reasons"], list)
    for key in ("schema", "limits", "mass", "aero", "stability", "control", "modes"):
        assert key in report["checks"]
    assert "metrics" in report
    if report["ok"]:
        assert "screened_out" not in summary
        assert len(runners) == 1 and len(runners[0].calls) == 1
        assert summary["screening_path"] == str(screening_path)
    else:
        assert summary["screened_out"] is True
        assert summary["screen_reasons"] == report["reasons"]
        assert summary["success_rate"] == 0.0
        assert runners == []


def test_evolve_generation_screen_reject_returns_screened_out_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``evolve_generation(..., screen=True)`` ret → uçuşsuz screened_out özeti."""
    out_root = tmp_path / "run"
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True)
    (source / "metrics.json").write_text(
        json.dumps(
            {
                "generation": 0,
                "full_success_rate": 0.5,
                "partial_success_rate": 0.0,
                "crash_rate": 0.0,
                "max_g_p99": 2.5,
                "rca": {"physical": [], "control": []},
            }
        ),
        encoding="utf-8",
    )
    _stub_screen(monkeypatch, ok=False, reasons=["cma:+0.092>=0"])
    runners, flight_calls = _install_runner_stubs(monkeypatch)
    summary = run0.evolve_generation(
        source,
        count=1,
        seed=44,
        out_root=out_root,
        use_gradient=False,
        use_morph=False,
        screen=True,
    )
    assert summary["screened_out"] is True
    assert summary["screen_reasons"] == ["cma:+0.092>=0"]
    assert summary["mode"] == "evolve"
    assert summary["source_generation"] == 0
    assert summary["target_generation"] == 1
    assert summary["success_rate"] == 0.0
    assert "actions_total" in summary
    assert "actions_skipped" in summary
    assert "morph_optimizer" in summary
    assert "diff_path" not in summary
    assert "ledger_path" not in summary
    assert runners == [] and flight_calls == []
    events = _read_events(out_root / "gen_events.jsonl")
    assert any(item["event"] == GEN_SCREENED for item in events)
    assert not any(item["event"] == "gen_evolved" for item in events)


# -------------------------------------------------------------- 3) multigen


def _write_source_metrics(out_root: Path) -> Path:
    """Kaynak gen_000 paketi (RCA boş, aksiyonsuz) yazar."""
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True, exist_ok=True)
    (source / "metrics.json").write_text(
        json.dumps(
            {
                "generation": 0,
                "full_success_rate": 0.5,
                "partial_success_rate": 0.0,
                "crash_rate": 0.0,
                "max_g_p99": 2.5,
                "rca": {"physical": [], "control": []},
            }
        ),
        encoding="utf-8",
    )
    return source


def _fake_screened_evolve(
    prev_package: Any, *, out_root: Path | None = None, target_generation: int = 1, **kwargs: Any
) -> dict[str, Any]:
    """``evolve_generation`` dublörü: uçuşsuz screened_out özeti döndürür."""
    del prev_package, kwargs
    root = Path.cwd() if out_root is None else Path(out_root)
    generation = int(target_generation)
    run_dir = root / "artifacts" / f"gen{generation}_run"
    run_dir.mkdir(parents=True, exist_ok=True)
    reasons = ["static_margin:-0.02<0.02"]
    (run_dir / "plan.json").write_text("{}", encoding="utf-8")
    (run_dir / "screening.json").write_text(
        json.dumps({"ok": False, "reasons": reasons}), encoding="utf-8"
    )
    return {
        "generation": generation,
        "count": 1,
        "seed": 44,
        "workers": 1,
        "use_twin_commands": False,
        "success_rate": 0.0,
        "partial_success_rate": 0.0,
        "crash_rate": 0.0,
        "max_g_p99": 0.0,
        "tailstrike_rate": 0.0,
        "max_g_peak": 0.0,
        "outcomes": {},
        "champion_scenario_id": "",
        "wall_s": 0.02,
        "run_dir": str(run_dir),
        "snapshot_dir": None,
        "manifest_path": "",
        "metrics_path": "",
        "manifest_sha256": "",
        "screened_out": True,
        "screen_reasons": reasons,
        "screening_path": str(run_dir / "screening.json"),
        "mode": "evolve",
        "source_generation": 0,
        "target_generation": generation,
        "actions_total": 2,
        "actions_applied": 1,
        "actions_skipped": 1,
        "actions": [],
    }


def test_multigen_screened_out_candidate_is_held_without_flights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """screened_out aday → held + veto screen_reddi, hata değil, paired koşu yok."""
    _stub_screen(monkeypatch, ok=True)
    runners, flight_calls = _install_runner_stubs(monkeypatch)
    monkeypatch.setattr(multigen, "evolve_generation", _fake_screened_evolve)
    report = run_generations(
        n_generations=2,
        count=1,
        base_seed=901,
        out_root=tmp_path,
        early_stop=False,
    )
    assert report["errors"] == []
    assert report["failed"] == 0
    assert report["completed"] == 2
    assert report["stopped_reason"] == "completed"
    assert report["champion"]["generation"] == 0
    record = next(r for r in report["generations"] if r["generation"] == 1)
    assert record["status"] == "ok"
    assert record["screened_out"] is True
    assert record["screen_reasons"] == ["static_margin:-0.02<0.02"]
    assert record["score"] == 0.0
    promotion = record["promotion"]
    assert promotion["decision"] == "held"
    assert "screen_reddi" in promotion["veto_reasons"]
    assert promotion["screened_out"] is True
    assert promotion["screen_reasons"] == ["static_margin:-0.02<0.02"]
    assert promotion["candidate_score"] == 0.0
    assert promotion["paired"] is False
    assert promotion["veto_reasons"] == ["screen_reddi"]
    assert "audit_score" not in record
    # Yalnız gen_000 koşuldu: paired/incumbent/onay uçuşu YOK.
    assert len(runners) == 1
    assert len(runners[0].calls) == 1
    assert runners[0].calls[0]["seed"] == 901
    assert len(flight_calls) == 1
    assert flight_calls[0]["scenario_id"].startswith("m901-")
    assert not (tmp_path / "incumbent_eval").exists()
    assert not (tmp_path / "confirm_eval").exists()
    report_path = tmp_path / multigen.RUN_REPORT_FILENAME
    assert report_path.is_file()
    saved = _read_json(report_path)
    assert saved["errors"] == []
    assert saved["layout"] is None
    state = load_run_state(tmp_path / "run_state.json")
    assert state["errors"] == []
    assert state["morph_attempt"] == 1
    assert state["champion_generation"] == 0
    state_record = next(r for r in state["generations"] if r["generation"] == 1)
    assert state_record["screened_out"] is True
    events = _read_events(tmp_path / "artifacts" / EVENTS_FILENAME)
    screened = [item for item in events if item["event"] == GEN_SCREENED]
    assert len(screened) == 1
    assert screened[0]["generation"] == "001"
    assert "static_margin:-0.02<0.02" in screened[0]["reasons"]
    promos = [
        item
        for item in events
        if item["event"] == multigen.PROMOTION_EVENT and item["generation"] == "001"
    ]
    assert len(promos) == 1
    assert promos[0]["decision"] == "held"
    assert promos[0]["veto_reasons"] == "screen_reddi"
    assert promos[0]["screened_out"] == "True"


def test_multigen_real_evolve_screen_reject_held_without_paired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gerçek evolve_generation + screen ret → multigen held; paired koşu yok."""
    from airframe import screening

    responses = [
        {"ok": True, "reasons": [], "checks": {}, "metrics": {}, "timing_s": 0.0,
         "summary": "OK"},
        {"ok": False, "reasons": ["cma:+0.092>=0"], "checks": {}, "metrics": {},
         "timing_s": 0.0, "summary": "RET: cma:+0.092>=0"},
    ]
    screen_calls: list[dict[str, Any]] = []

    def fake_screen(definition: Any, *, box: Any = None) -> dict[str, Any]:
        del box
        screen_calls.append(copy.deepcopy(definition))
        return dict(responses[min(len(screen_calls) - 1, len(responses) - 1)])

    monkeypatch.setattr(screening, "screen_definition", fake_screen)
    runners, flight_calls = _install_runner_stubs(monkeypatch)
    real_evolve = run0.evolve_generation

    def wrapped_evolve(prev_package: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["use_gradient"] = False
        kwargs["use_morph"] = False
        return real_evolve(prev_package, **kwargs)

    monkeypatch.setattr(multigen, "evolve_generation", wrapped_evolve)
    report = run_generations(
        n_generations=2,
        count=1,
        base_seed=930,
        out_root=tmp_path,
        early_stop=False,
        layout="flying_wing",
    )
    assert report["errors"] == []
    assert report["failed"] == 0
    assert report["layout"] == "flying_wing"
    assert report["champion"]["generation"] == 0
    record = next(r for r in report["generations"] if r["generation"] == 1)
    assert record["screened_out"] is True
    assert record["promotion"]["decision"] == "held"
    assert record["promotion"]["veto_reasons"] == ["screen_reddi"]
    assert record["promotion"]["screen_reasons"] == ["cma:+0.092>=0"]
    assert record["promotion"]["paired"] is False
    assert record["mode"] == "evolve"
    # Yalnız taban gen_000 koşuldu (runner 1 + şampiyon telemetri uçuşu 1).
    assert len(screen_calls) == 2
    assert len(runners) == 1
    assert len(runners[0].calls) == 1
    assert len(flight_calls) == 1
    assert not (tmp_path / "incumbent_eval").exists()
    assert not (tmp_path / "confirm_eval").exists()
    state = load_run_state(tmp_path / "run_state.json")
    assert state["errors"] == []
    assert state["morph_attempt"] == 1
    assert state["layout"] == "flying_wing"
    assert (tmp_path / multigen.RUN_REPORT_FILENAME).is_file()


def test_multigen_layout_base_is_family_definition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``layout='flying_wing'`` → gen_000 tabanı family_definition'dan gelir."""
    from airframe.families import family_definition

    screen_calls = _stub_screen(monkeypatch, ok=True)
    runners, _ = _install_runner_stubs(monkeypatch)
    report = run_generations(
        n_generations=1,
        count=1,
        base_seed=910,
        out_root=tmp_path,
        early_stop=False,
        layout="flying_wing",
    )
    assert report["layout"] == "flying_wing"
    assert report["errors"] == []
    expected = family_definition("flying_wing", generation=0)
    assert len(runners) == 1 and len(runners[0].calls) == 1
    sent = runners[0].calls[0]["aircraft_def"]
    assert sent["topology"]["layout"] == "flying_wing"
    assert sent["aircraft_id"] == expected["aircraft_id"]
    assert sent["planform"] == expected["planform"]
    run_dir = tmp_path / "artifacts" / "gen0_run"
    saved = _read_json(run_dir / "aircraft_def.json")
    assert saved["topology"]["layout"] == "flying_wing"
    assert saved["aircraft_id"] == expected["aircraft_id"]
    assert saved["control_surfaces"] == expected["control_surfaces"]
    assert saved["mass_balance"] == expected["mass_balance"]
    assert len(screen_calls) == 1  # v2 tanımda otomatik screen (stub OK)
    state = load_run_state(tmp_path / "run_state.json")
    assert state["layout"] == "flying_wing"
    events = _read_events(tmp_path / "artifacts" / EVENTS_FILENAME)
    started = [item for item in events if item["event"] == multigen.GEN_STARTED_EVENT]
    assert started and started[0]["layout"] == "flying_wing"
    completed = [
        item for item in events if item["event"] == multigen.GEN_COMPLETED_EVENT
    ]
    assert completed and completed[0]["layout"] == "flying_wing"
    report_saved = _read_json(tmp_path / multigen.RUN_REPORT_FILENAME)
    assert report_saved["layout"] == "flying_wing"


def test_multigen_layout_state_resume_and_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bilinmeyen layout ValueError; layout state'e yazılır, resume'da state üstün."""
    with pytest.raises(ValueError) as excinfo:
        run_generations(
            n_generations=1,
            count=1,
            out_root=tmp_path / "bozuk",
            layout="ucan_daire",
        )
    text = str(excinfo.value)
    assert "bilinmeyen layout" in text
    assert "ucan_daire" in text and "flying_wing" in text
    assert not (tmp_path / "bozuk" / "run_state.json").exists()

    _stub_screen(monkeypatch, ok=True)
    _install_runner_stubs(monkeypatch)
    root = tmp_path / "zincir"
    first = run_generations(
        n_generations=1,
        count=1,
        base_seed=920,
        out_root=root,
        layout="flying_wing",
    )
    assert first["layout"] == "flying_wing"
    state = load_run_state(root / "run_state.json")
    assert state["layout"] == "flying_wing"
    # Resume: state parametreleri üstün (farklı layout argümanı yok sayılır).
    resumed = run_generations(
        n_generations=2,
        count=3,
        base_seed=999,
        out_root=root,
        resume=True,
        layout="canard",
    )
    assert resumed["resumed"] is True
    assert resumed["layout"] == "flying_wing"
    assert resumed["n_planned"] == 1
    assert resumed["errors"] == []


def test_multigen_layout_with_init_from_prefers_init_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``layout`` + ``init_from`` birlikte: init_from kazanır, layout yalnız raporda."""
    screen_calls = _stub_screen(monkeypatch, ok=True)
    runners, _ = _install_runner_stubs(monkeypatch)
    source_root = tmp_path / "kaynak"
    run_generations(
        n_generations=1,
        count=1,
        base_seed=940,
        out_root=source_root,
        layout="flying_wing",
    )
    snapshot = source_root / "artifacts" / "gen0_run" / "gen_000"
    assert snapshot.is_dir()
    runners_before = len(runners)
    screens_before = len(screen_calls)
    target_root = tmp_path / "hedef"
    report = run_generations(
        n_generations=1,
        count=1,
        base_seed=941,
        out_root=target_root,
        init_from=str(snapshot),
        layout="canard",
    )
    assert report["init_from"] == str(snapshot)
    assert report["layout"] == "canard"
    assert report["generations"][0]["init_from"] == str(snapshot)
    assert report["errors"] == []
    # init_from kazandı: gen_000 taban koşusu yapılmadı, yeni runner/screen yok.
    assert len(runners) == runners_before
    assert len(screen_calls) == screens_before
    assert not (target_root / "artifacts" / "gen0_run").exists()


# ------------------------------------------------------------------ 4) CLI


def test_cli_run_gens_layout_passed_help_and_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``run-gens --layout`` aktarımı, --help görünürlüğü, bilinmeyen layout hatası."""
    from orchestrator import cli

    parser = cli._build_parser()
    assert parser.parse_args(["run-gens"]).layout is None
    parsed = parser.parse_args(["run-gens", "--layout", "flying_wing"])
    assert parsed.layout == "flying_wing"

    calls: list[dict[str, Any]] = []

    def fake_run_generations(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {
            "n_planned": 1,
            "completed": 1,
            "failed": 0,
            "paired": True,
            "early_stop": True,
            "init_from": kwargs.get("init_from"),
            "cruise_speedup": 1.0,
            "layout": kwargs.get("layout"),
            "generations": [],
            "champion": None,
            "errors": [],
            "plateau": {"status": "insufficient", "note": "yetersiz veri"},
            "stopped_reason": "completed",
            "wall_s": 0.1,
            "events_path": str(tmp_path / "artifacts" / "gen_events.jsonl"),
            "epoch_times": [],
            "epoch_times_path": str(tmp_path / "epoch_times.json"),
            "report_path": str(tmp_path / "run_generations_report.json"),
            "state_path": str(tmp_path / "run_state.json"),
        }

    monkeypatch.setattr(multigen, "run_generations", fake_run_generations)
    # W12 D3: varsayılan strateji w12; layout/legacy akışı --strategy legacy ile sınanır.
    code = cli.main(
        [
            "run-gens",
            "--strategy",
            "legacy",
            "--n",
            "1",
            "--count",
            "1",
            "--root",
            str(tmp_path),
            "--layout",
            "flying_wing",
        ]
    )
    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert calls and calls[0]["layout"] == "flying_wing"
    assert "Aile (layout)    : flying_wing" in out

    with pytest.raises(SystemExit) as info:
        cli.main(["run-gens", "--help"])
    assert info.value.code == 0
    help_text = capsys.readouterr().out
    assert "--layout" in help_text and "flying_wing" in help_text

    code_bad = cli.main(
        [
            "run-gens",
            "--strategy",
            "legacy",
            "--n",
            "1",
            "--count",
            "1",
            "--root",
            str(tmp_path),
            "--layout",
            "ucan_daire",
        ]
    )
    out_bad = capsys.readouterr().out
    assert code_bad == cli.EXIT_ERROR == 2
    assert "Hata: bilinmeyen layout" in out_bad
    assert "ucan_daire" in out_bad and "flying_wing" in out_bad
    assert len(calls) == 1

    code_bad_dry = cli.main(
        ["run-gens", "--strategy", "legacy", "--n", "1", "--root", str(tmp_path),
         "--layout", "ucan_daire", "--dry-run"]
    )
    assert code_bad_dry == cli.EXIT_ERROR
    assert "bilinmeyen layout" in capsys.readouterr().out

    code_dry = cli.main(
        ["run-gens", "--strategy", "legacy", "--n", "1", "--root", str(tmp_path),
         "--layout", "flying_wing", "--dry-run"]
    )
    out_dry = capsys.readouterr().out
    assert code_dry == cli.EXIT_OK
    assert "family_definition('flying_wing', generation=0)" in out_dry


# -------------------------------------------------------------- 5) morphology


def test_morph_proposal_cycles_legacy_and_v2() -> None:
    """Legacy döngü değişmedi; v2 döngüsü 4'lü ve negatifte Python modulo."""
    from airframe import morphology

    assert morphology.MORPH_PROPOSAL_CYCLE == ("planform", "planform", "auto")
    assert morphology.MORPH_PROPOSALS == frozenset({"auto", "planform", "airfoil"})
    assert [morphology.morph_proposal_for_round(i) for i in range(6)] == [
        "planform",
        "planform",
        "auto",
        "planform",
        "planform",
        "auto",
    ]
    with pytest.raises(ValueError):
        morphology.morph_proposal_for_round(-1)
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round("1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round(True)

    assert morphology.V2_MORPH_PROPOSAL_CYCLE == (
        "planform",
        "airfoil",
        "topology",
        "auto",
    )
    assert [morphology.morph_proposal_for_round_v2(i) for i in range(8)] == [
        "planform",
        "airfoil",
        "topology",
        "auto",
        "planform",
        "airfoil",
        "topology",
        "auto",
    ]
    assert morphology.morph_proposal_for_round_v2(-1) == "auto"
    assert morphology.morph_proposal_for_round_v2(-2) == "topology"
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round_v2("1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        morphology.morph_proposal_for_round_v2(True)


def test_morph_step_topology_switches_family_and_preserves_morph_genes() -> None:
    """v2 tanımda proposal='topology' → next_family; tüm v2 bloklar yeni preset."""
    from airframe.definition import AircraftDefinition
    from airframe.families import family_definition, next_family
    from airframe.morphology import morph_step

    raw = family_definition("conventional", generation=3, aircraft_id="jet_w11_aile")
    raw["morph_genes"] = {
        "camber": 0.03,
        "camber_pos": 0.45,
        "thickness": 0.11,
        "taper": 0.8,
        "tip_twist_deg": -2.0,
    }
    before = AircraftDefinition.from_dict(raw)
    target = next_family("conventional")
    evolved, report = morph_step(before, proposal="topology")
    assert report["ran"] is True
    assert report["proposal"] == "topology"
    assert report["source"] == "families.next_family"
    assert report["family_switch"] == {"from": "conventional", "to": target}
    assert report["before"]["layout"] == "conventional"
    assert report["after"]["layout"] == target
    assert report["morph_genes_preserved"] is True
    assert isinstance(evolved, AircraftDefinition)
    assert evolved.topology == {"layout": target}
    assert evolved.generation == 3
    assert "_fam_" in evolved.aircraft_id and target in evolved.aircraft_id
    assert evolved.aircraft_id != before.aircraft_id
    assert evolved.morph_genes == before.morph_genes
    target_raw = family_definition(target, generation=3)
    assert evolved.planform == target_raw["planform"]
    assert evolved.control_surfaces == target_raw.get("control_surfaces")
    assert evolved.topology == target_raw["topology"]
    roundtrip = AircraftDefinition.from_dict(evolved.to_dict())
    assert roundtrip.to_dict() == evolved.to_dict()


def test_morph_step_topology_legacy_returns_ran_false() -> None:
    """Legacy tanımda proposal='topology' → ran=False, tanım değişmez."""
    from airframe.definition import AircraftDefinition
    from airframe.morphology import morph_step

    legacy = AircraftDefinition.example()
    same, report = morph_step(legacy, proposal="topology")
    assert same is legacy
    assert report["ran"] is False
    assert report["proposal"] == "topology"
    assert "topology yok" in report["reason"]


def test_morph_leg_uses_v2_cycle_for_v2_and_legacy_cycle_for_legacy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_morph_leg`` v2 tanımda ``morph_proposal_for_round_v2`` döngüsünü seçer."""
    from airframe import morphology
    from airframe.definition import AircraftDefinition

    recorded: list[str] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        del budget
        recorded.append(proposal)
        return definition, {"ran": True, "proposal": proposal}

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step)
    legacy = AircraftDefinition.example()
    for index in range(4):
        _, report = run0._morph_leg(legacy, round_index=index)
        assert report["proposal"] == morphology.morph_proposal_for_round(index)
    v2 = AircraftDefinition.from_dict(_v2_definition("flying_wing"))
    for index in (0, 1, 2, 3, -1):
        _, report = run0._morph_leg(v2, round_index=index)
        assert report["proposal"] == morphology.morph_proposal_for_round_v2(index)
    assert recorded[:4] == ["planform", "planform", "auto", "planform"]
    assert recorded[4:] == ["planform", "airfoil", "topology", "auto", "auto"]


def test_morph_leg_v2_topology_changes_definition() -> None:
    """Gerçek ``morph_step(proposal='topology')`` ``_morph_leg`` üzerinden aile değiştirir."""
    from airframe.definition import AircraftDefinition
    from airframe.families import family_definition, next_family

    v2 = AircraftDefinition.from_dict(family_definition("flying_wing", generation=0))
    evolved, report = run0._morph_leg(v2, round_index=2)
    assert report["ran"] is True
    assert report["proposal"] == "topology"
    target = next_family("flying_wing")
    assert report["family_switch"] == {"from": "flying_wing", "to": target}
    assert evolved.topology == {"layout": target}


def test_evolve_generation_v2_topology_switch_written_to_aircraft_def(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``evolve_generation`` (v2, morf_round=2) aile değişimini tanım/diff/özet yazar."""
    from airframe.families import family_definition, next_family

    _install_runner_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source_metrics(out_root)
    base_def = family_definition("conventional", generation=0, aircraft_id="jet_w11_base")
    base_def["morph_genes"] = {
        "camber": 0.02,
        "camber_pos": 0.4,
        "thickness": 0.11,
        "taper": 0.75,
        "tip_twist_deg": -2.5,
    }
    (source.parent / "aircraft_def.json").write_text(
        json.dumps(base_def), encoding="utf-8"
    )
    summary = run0.evolve_generation(
        source,
        count=1,
        seed=43,
        out_root=out_root,
        use_gradient=False,
        use_morph=True,
        morph_round=2,
        screen=False,
    )
    target = next_family("conventional")
    assert summary["family_switch"] == {"from": "conventional", "to": target}
    run_dir = out_root / "artifacts" / "gen1_run"
    saved = _read_json(run_dir / "aircraft_def.json")
    assert saved["topology"]["layout"] == target
    assert "_fam_" in saved["aircraft_id"]
    assert saved["morph_genes"] == base_def["morph_genes"]
    target_raw = family_definition(target, generation=1)
    assert saved["planform"] == target_raw["planform"]
    diff = _read_json(run_dir / "evolution_diff.json")
    assert diff["morph_optimizer"]["family_switch"] == {
        "from": "conventional",
        "to": target,
    }
    assert diff["morph_optimizer"]["ran"] is True
    assert summary["morph_optimizer"]["proposal"] == "topology"
