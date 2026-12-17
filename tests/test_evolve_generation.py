"""Evrim turu orkestrasyon testleri (A10 QA & Entegrasyon — gece katmanı A1).

``orchestrator/run0.py → evolve_generation`` jsbsim'siz sınanır — koşum
katmanı ``Tier1Runner`` + ``run_flight`` stub'larıyla değiştirilir; kanıt →
aksiyon → uygulama zincirinin SAYILARI (apply/clamp/skip dağılımı),
``gen_evolved`` olay kaydı ve ``gen_001`` paket kurgusu geçici dizinde
doğrulanır:

* tüm 6 kök neden kanıtı → A7 ``recommend`` 14 birleşik aksiyon → 11
  uygulandı (4 gövde + 5 kazanç + 2 blok) / 0 kırpıldı / 3 atlandı
* evrilmiş tanım/otopilot izleri: ``jet_f16class_g001`` / ``gen001-evolved``,
  malzelenmiş kazançlar ve yapı blokları stub runner'a ulaşır
* ``gen_001`` paketi (SnapshotWriter) + ``evolution_ledger.txt`` +
  ``evolution_diff.json`` geçici dizinde üretilir
* kanıt aşaması hataları Türkçe ``RuntimeError`` + ``gen_evolve_failed`` olayı
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from metrics.engine import (
    RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
    RCA_LATE_FLARE,
    RCA_RUDDER_SATURATION_CROSSWIND,
    RCA_TAILSTRIKE_HIGH_WEIGHT,
    RCA_TRAJECTORY_TRACKING_WEAKNESS,
    RCA_WIND_SHEAR_ENERGY_MGMT,
)
from orchestrator import run0
from orchestrator.run0 import EVOLVE_EVENT, EVOLVE_FAILED_EVENT, evolve_generation
from px4_twin.controller import DEFAULT_GAINS
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

#: ``run_flight`` 100 Hz telemetri başlığı (runner_jsbsim.flight yazıcı düzeni).
TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)

#: Altı RCA etiketi (metrics.engine); tamamı kanıt olarak verilir → 14 aksiyon.
_RCA_LABELS: tuple[str, ...] = (
    RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
    RCA_LATE_FLARE,
    RCA_RUDDER_SATURATION_CROSSWIND,
    RCA_TAILSTRIKE_HIGH_WEIGHT,
    RCA_TRAJECTORY_TRACKING_WEAKNESS,
    RCA_WIND_SHEAR_ENERGY_MGMT,
)

#: Kaynak gen_000 paketinin kanıt içeriği (tam başarı %25 taban çizgisi).
_SOURCE_METRICS: dict[str, Any] = {
    "generation": 0,
    "full_success_rate": 0.25,
    "partial_success_rate": 0.25,
    "crash_rate": 0.25,
    "max_g_p99": 2.8,
    "rca": {"physical": list(_RCA_LABELS), "control": []},
}

_OUTCOMES: tuple[str, str, str] = ("full_success", "partial_success", "failure")


def _fake_summary(index: int, scenario_id: str) -> dict[str, Any]:
    """Deterministik sahte flight_summary: outcome i%3, max_g 2+0.5i."""
    outcome = _OUTCOMES[index % 3]
    return {
        "scenario_id": scenario_id,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": 2.0 + 0.5 * index,
        "failure_reasons": ["crash"] if outcome == "failure" else [],
        "tailstrike": False,
    }


class _StubRunner:
    """Tier1Runner dublörü: çağrıyı kaydeder, sahte özet havuzu döndürür."""

    def __init__(self, workers: int = 5) -> None:
        self.workers = workers
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        use_twin_commands: bool = False,
    ) -> list[dict]:
        """Koşum çağrısını kaydeder; senaryo sırasına göre özet üretir."""
        self.calls.append(
            {
                "scenarios": [str(item["scenario_id"]) for item in scenarios],
                "tag": tag,
                "workers": self.workers,
                "autopilot": dict(autopilot_def),
                "twin": bool(use_twin_commands),
            }
        )
        return [
            _fake_summary(index, str(item["scenario_id"]))
            for index, item in enumerate(scenarios)
        ]


def _stub_run_flight(calls: list[dict[str, Any]]) -> Any:
    """Şampiyon uçuşu taklit eden run_flight dublörü üretir (meta satırlı CSV)."""

    def stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
    ) -> dict[str, Any]:
        calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "autopilot": dict(autopilot_def),
                "twin": bool(use_twin_commands),
            }
        )
        if telemetry_path is not None:
            telemetry_path.write_text(
                TELEMETRY_HEADER
                + "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
                "0.0200,0.0000,0.3000,1.2000,3.4000\n"
                "0.0100,2,22000.1000,20000.1000,284.1000,506.1000,0.0000,"
                "0.0201,0.0000,0.3000,1.2000,3.4001\n"
                "# meta twin_mode=real twin_stub=False twin_fault=False data_rows=2\n",
                encoding="utf-8",
            )
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    return stub


def _install_stubs(monkeypatch: pytest.MonkeyPatch) -> tuple[list[_StubRunner], list[dict]]:
    """Tier1Runner + run_flight stub'larını run0 modülüne bağlar."""
    created: list[_StubRunner] = []
    flight_calls: list[dict] = []

    def factory(workers: int) -> _StubRunner:
        runner = _StubRunner(workers)
        created.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", _stub_run_flight(flight_calls))
    return created, flight_calls


def _write_source(out_root: Path, payload: dict[str, Any] | None = None) -> Path:
    """Kaynak gen_000 paketini (metrics.json kanıtı) geçici dizine yazar."""
    source = out_root / "artifacts" / "gen0_run" / "gen_000"
    source.mkdir(parents=True, exist_ok=True)
    metrics = payload if payload is not None else dict(_SOURCE_METRICS)
    (source / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False), encoding="utf-8"
    )
    return source


def _read_json(path: Path) -> Any:
    """Yol altındaki UTF-8 JSON dosyasını okur."""
    return json.loads(path.read_text(encoding="utf-8"))


def _read_events(out_root: Path) -> list[dict[str, Any]]:
    """Olay günlüğü satırlarını sözlük listesine çevirir."""
    lines = (out_root / "gen_events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


# ------------------------------------------------------------------ tam tur


def test_evolve_generation_full_turn_numbers_event_and_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kanıt→aksiyon→uygulama zinciri: 14 aksiyon → 11/0/3 dağılım + olay + paket."""
    runners, flight_calls = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root)

    summary = evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )

    # Aksiyon dağılımı: 14 birleşik aksiyon → 11 uygulandı / 0 kırpıldı / 3 skip.
    assert summary["mode"] == "evolve"
    assert summary["source_generation"] == 0
    assert summary["target_generation"] == 1
    assert summary["actions_total"] == 14
    assert summary["actions_applied"] == 11
    assert summary["actions_clamped"] == 0
    assert summary["actions_skipped"] == 3

    fates = {record["target_param"]: record for record in summary["actions"]}
    assert len(fates) == 14
    assert {
        target
        for target, record in fates.items()
        if record["fate"] == "skipped"
    } == {"payload.margin_kg", "engine_out.glide_profile", "approach.speed_margin_kt"}
    gear = fates["landing_gear.height"]
    assert gear["fate"] == "applied" and gear["owner"] == "a2-airframe"
    assert "geometry.gear_height_m" in gear["detail"]
    yaw = fates["yaw_pid.kp"]
    assert yaw["fate"] == "applied" and yaw["owner"] == "a5-autopilot"
    assert "gains.fw_yaw_rate_kp" in yaw["detail"]
    payload_skip = fates["payload.margin_kg"]
    assert payload_skip["fate"] == "skipped"
    assert "payload marjı" in payload_skip["detail"]

    # Evrilmiş kimlikler + koşuma ulaşan tanım/otopilot.
    assert summary["aircraft_id"] == "jet_f16class_g001"
    assert summary["autopilot_name"] == "gen001-evolved"
    (runner,) = runners
    (runner_call,) = runner.calls
    assert runner_call["workers"] == 1 and runner_call["twin"] is True
    ap_def = runner_call["autopilot"]
    assert ap_def["name"] == "gen001-evolved" and ap_def["generation"] == 1
    assert ap_def["gains"]["fw_yaw_rate_kp"] == pytest.approx(0.5 * 1.08)  # w=0.8
    assert ap_def["gains"]["fw_throttle_kp"] == pytest.approx(0.4 * 1.06)  # w=0.6
    assert ap_def["structure"]["blocks"][-2:] == [
        "engine_out_recovery_guidance",
        "flare_trigger_phase_gate",
    ]
    (flight_call,) = flight_calls
    assert flight_call["scenario_id"] == "m43-000000"
    assert flight_call["twin"] is True
    assert flight_call["autopilot"]["name"] == "gen001-evolved"

    # Ölçü deltaları: kaynak kanıtı %25 → hedef stub koşumu (tek senaryo) %100.
    assert summary["source_success_rate"] == pytest.approx(0.25)
    assert summary["target_success_rate"] == pytest.approx(1.0)
    assert summary["success_rate_delta"] == pytest.approx(0.75, abs=1e-12)
    assert summary["source_max_g_p99"] == pytest.approx(2.8)
    assert summary["target_max_g_p99"] == pytest.approx(2.0)
    assert summary["source_max_g_peak"] is None  # kaynak pakette summaries yok

    # gen_001 paketi geçici dizinde: manifest + listelenen dosyalar diskte.
    run_dir = out_root / "artifacts" / "gen1_run"
    manifest = _read_json(run_dir / "gen_001" / "snapshot_manifest.json")
    assert manifest["generation"] == 1
    for rel in manifest["files"].values():
        if rel:
            assert (run_dir / rel).is_file(), rel
    assert _read_json(run_dir / "gen_001" / "metrics.json")["full_success_rate"] == (
        pytest.approx(1.0)
    )
    plan = _read_json(run_dir / "plan.json")
    assert plan["aircraft_id"] == "jet_f16class_g001"
    assert plan["autopilot"] == "gen001-evolved"
    assert "Gen 1" in plan["notes"]

    # Olay günlüğü: tek satır gen_evolved, aksiyon dağılımı metinle taşınır.
    (event,) = _read_events(out_root)
    assert event["event"] == EVOLVE_EVENT == "gen_evolved"
    assert event["source_generation"] == "000"
    assert event["target_generation"] == "001"
    assert event["actions_total"] == "14 (11 uygulandı, 0 kırpıldı, 3 atlandı)"
    assert "landing_gear.height:applied" in event["actions"]
    assert "payload.margin_kg:skipped" in event["actions"]
    assert event["twin_mode"] == "real"
    assert event["source_success_rate"] == "0.2500"


def test_evolve_generation_writes_ledger_and_diff_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """evolution_ledger.txt + evolution_diff.json: iki nesil kıyası ve plateau."""
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root)

    evolve_generation(source_run_dir=source, count=1, seed=43, out_root=out_root)

    run_dir = out_root / "artifacts" / "gen1_run"
    ledger_text = (run_dir / "evolution_ledger.txt").read_text(encoding="utf-8")
    assert "Plateau Kararı" in ledger_text
    assert "insufficient" in ledger_text  # 2 nesil < pencere 3: karar verilmez
    assert "000" in ledger_text and "001" in ledger_text

    diff = _read_json(run_dir / "evolution_diff.json")
    assert diff["mode"] == "evolve"
    assert len(diff["actions"]) == 14
    assert diff["airframe_changed_fields"] == [
        "geometry.control_surface_scale",
        "geometry.gear_height_m",
        "geometry.tail_volume_ratio",
        "geometry.wing_area_m2",
    ]
    assert set(diff["gains_delta"]) == {
        "fw_roll_rate_kp",
        "fw_roll_head_kp",
        "fw_yaw_rate_kp",
        "fw_throttle_kp",
        "fw_pitch_vs_kp",
    }
    assert diff["blocks_added"] == [
        "engine_out_recovery_guidance",
        "flare_trigger_phase_gate",
    ]
    assert diff["source"]["generation"] == 0
    assert diff["target"]["generation"] == 1
    assert diff["deltas"]["success_rate"] == pytest.approx(0.75, abs=1e-12)
    assert diff["plateau"]["status"] == "insufficient"
    assert diff["plateau"]["detected"] is None
    assert "Tier-1" in diff["tier1_note"]
    assert "göstergesel" in diff["scenario_pool"]["note"]


# --------------------------------------------------------------- hata yolları


def test_evolve_generation_wraps_evidence_stage_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kanıtta kök neden alanı yoksa: Türkçe RuntimeError + gen_evolve_failed."""
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root, payload={"generation": 0, "full_success_rate": 0.5})

    with pytest.raises(RuntimeError, match="Evrim turu başarısız") as info:
        evolve_generation(source_run_dir=source, out_root=out_root)

    assert isinstance(info.value.__cause__, ValueError)
    (event,) = _read_events(out_root)
    assert event["event"] == EVOLVE_FAILED_EVENT == "gen_evolve_failed"
    assert event["stage"] == "evidence_or_apply"
    assert "kök neden alanı yok" in event["error"]
    assert not (out_root / "artifacts" / "gen1_run").exists()  # koşum hiç başlamaz


def test_evolve_generation_missing_source_package_fails_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kaynak paket yoksa FileNotFoundError sarmalanır ve olaya yazılır."""
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    missing = out_root / "artifacts" / "gen0_run" / "gen_000"

    with pytest.raises(RuntimeError, match="Evrim turu başarısız") as info:
        evolve_generation(source_run_dir=missing, out_root=out_root)

    assert isinstance(info.value.__cause__, FileNotFoundError)
    (event,) = _read_events(out_root)
    assert event["stage"] == "evidence_or_apply"
    assert "bulunamadı" in event["error"]


def test_default_autopilot_def_is_the_evolution_base() -> None:
    """Evrim tabanı: DEFAULT_AUTOPILOT_DEF kazançlarından malzeme doğrulanır."""
    assert DEFAULT_GAINS["fw_roll_rate_kp"] == pytest.approx(1.0)
    assert DEFAULT_GAINS["fw_yaw_rate_kp"] == pytest.approx(0.5)
    assert DEFAULT_AUTOPILOT_DEF["gains"]["fw_throttle_kp"] == pytest.approx(0.4)
