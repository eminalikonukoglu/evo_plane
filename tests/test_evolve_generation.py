"""Evrim turu orkestrasyon testleri (A10 QA & Entegrasyon — gece katmanı A1).

``orchestrator/run0.py → evolve_generation`` jsbsim'siz sınanır — koşum
katmanı ``Tier1Runner`` + ``run_flight`` stub'larıyla değiştirilir; kanıt →
aksiyon → uygulama zincirinin SAYILARI (apply/clamp/skip dağılımı),
``gen_evolved`` olay kaydı ve ``gen_001`` paket kurgusu geçici dizinde
doğrulanır:

* tüm 6 kök neden kanıtı → A7 ``recommend`` 14 birleşik aksiyon → 12
  uygulandı (4 gövde + 5 kazanç + 2 blok + 1 profil) / 0 kırpıldı / 2 atlandı
* evrilmiş görev profili ``profile.json`` izine yazılır (A3 ``apply_profile_
  actions`` bacağı; YAKLASMA hızı 180 → 184.5 kt, ``owner="a3-mission"``)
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
from orchestrator.run0 import (
    EVOLVE_EVENT,
    EVOLVE_FAILED_EVENT,
    PROFILE_TRACE_FILENAME,
    evolve_generation,
)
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
        cruise_speedup: float = 1.0,
        aircraft_def: dict | None = None,
    ) -> list[dict]:
        """Koşum çağrısını kaydeder; senaryo sırasına göre özet üretir."""
        self.calls.append(
            {
                "scenarios": [str(item["scenario_id"]) for item in scenarios],
                "tag": tag,
                "workers": self.workers,
                "autopilot": dict(autopilot_def),
                "aircraft_def": None if aircraft_def is None else dict(aircraft_def),
                "twin": bool(use_twin_commands),
                "cruise_speedup": float(cruise_speedup),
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
        cruise_speedup: float = 1.0,
        aircraft_def: dict | None = None,
    ) -> dict[str, Any]:
        calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "autopilot": dict(autopilot_def),
                "aircraft_def": None if aircraft_def is None else dict(aircraft_def),
                "twin": bool(use_twin_commands),
                "cruise_speedup": float(cruise_speedup),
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
    """Kanıt→aksiyon→uygulama zinciri: 14 aksiyon → 12/0/2 dağılım + olay + paket."""
    runners, flight_calls = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root)

    summary = evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )

    # Aksiyon dağılımı (W10 A7 tablosu: kalan 19 kazanç eklendi): 25 birleşik
    # aksiyon → 23 uygulandı (22 apply + 1 gradyan) / 0 kırpıldı / 2 skip.
    # (Doğrulama: _action_fates zinciri stub kanıtla koşuldu — mission_profile
    # hedefleri artık A3 bacağına gider; approach.speed_margin_kt uygulanır.)
    assert summary["mode"] == "evolve"
    assert summary["source_generation"] == 0
    assert summary["target_generation"] == 1
    assert summary["actions_total"] == 25
    assert summary["actions_applied"] == 23
    assert summary["actions_clamped"] == 0
    assert summary["actions_skipped"] == 2

    fates = {record["target_param"]: record for record in summary["actions"]}
    assert len(fates) == 25
    assert {
        target
        for target, record in fates.items()
        if record["fate"] == "skipped"
    } == {"payload.margin_kg", "engine_out.glide_profile"}
    gear = fates["landing_gear.height"]
    assert gear["fate"] == "applied" and gear["owner"] == "a2-airframe"
    assert "geometry.gear_height_m" in gear["detail"]
    yaw = fates["yaw_pid.kp"]
    assert yaw["fate"] == "applied" and yaw["owner"] == "a5-autopilot"
    assert "gains.fw_yaw_rate_kp" in yaw["detail"]
    approach_fate = fates["approach.speed_margin_kt"]
    assert approach_fate["fate"] == "applied" and approach_fate["owner"] == "a3-mission"
    assert "profile.YAKLASMA" in approach_fate["detail"]
    assert "184.5" in approach_fate["detail"]
    payload_skip = fates["payload.margin_kg"]
    assert payload_skip["fate"] == "skipped"
    assert "payload marjı" in payload_skip["detail"]
    glide_skip = fates["engine_out.glide_profile"]
    assert glide_skip["fate"] == "skipped" and glide_skip["owner"] == "-"
    assert "eşlenmedi" in glide_skip["detail"]

    # Profil bacağı özeti: 1 uygulama (YAKLAŞMA hızı) + 1 skip (glide_profile).
    assert summary["profile_applied"] == 1
    assert summary["profile_skipped"] == 1
    assert "YAKLASMA 180→184.5 kt" in summary["profile_line"]
    assert summary["profile_changes"]["base"] == "FULL_MISSION"

    # Evrilmiş kimlikler + koşuma ulaşan tanım/otopilot.
    assert summary["aircraft_id"] == "jet_f16class_g001"
    assert summary["autopilot_name"] == "gen001-evolved"
    (runner,) = runners
    (runner_call,) = runner.calls
    assert runner_call["workers"] == 1 and runner_call["twin"] is True
    ap_def = runner_call["autopilot"]
    assert ap_def["name"] == "gen001-evolved" and ap_def["generation"] == 1
    assert ap_def["gains"]["fw_yaw_rate_kp"] == pytest.approx(0.5 * 1.08)  # w=0.8
    # W10-CORE: tek kaynak DEFAULT_GAINS (fw_throttle_kp 0.001); eski 0.4 kopyası kalktı.
    assert ap_def["gains"]["fw_throttle_kp"] == pytest.approx(
        DEFAULT_GAINS["fw_throttle_kp"] * 1.06
    )  # w=0.6
    assert ap_def["structure"]["blocks"][-2:] == [
        "engine_out_recovery_guidance",
        "flare_trigger_phase_gate",
    ]
    (flight_call,) = flight_calls
    assert flight_call["scenario_id"] == "m43-000000"
    assert flight_call["twin"] is True
    assert flight_call["autopilot"]["name"] == "gen001-evolved"
    # W9-B2/B1: evrilmiş aircraft_def (dict) hem toplu koşuma hem şampiyon
    # telemetri uçuşuna geçirilir; snapshot iziyle aynı kimliği taşır.
    assert runner_call["aircraft_def"]["aircraft_id"] == "jet_f16class_g001"
    assert runner_call["aircraft_def"]["generation"] == 1
    assert flight_call["aircraft_def"]["aircraft_id"] == "jet_f16class_g001"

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

    # Evrilmiş görev profilinin iz dosyası: A3 bacağı profil yazdı; kanonik 6
    # faz korunur ve YAKLASMA hızı profil aksiyonuyla 184.5 kt'a taşınır.
    trace_path = Path(summary["profile_trace_path"])
    assert trace_path.name == PROFILE_TRACE_FILENAME and trace_path.is_file()
    profile_trace = _read_json(trace_path)
    assert "apply_profile_actions" in profile_trace["source"]
    assert profile_trace["total_s"] == pytest.approx(760.0)  # toplam süre korunur
    assert len(profile_trace["phases"]) == 6
    approach_phase = next(
        phase for phase in profile_trace["phases"] if phase["name"] == "YAKLASMA"
    )
    assert approach_phase["speed_kt"] == pytest.approx(184.5)  # 180 + 0.90 × 5.0
    others = [
        phase for phase in profile_trace["phases"] if phase["name"] != "YAKLASMA"
    ]
    assert all(phase["speed_kt"] != pytest.approx(184.5) for phase in others)

    # Olay günlüğü: tek satır gen_evolved, aksiyon dağılımı metinle taşınır.
    (event,) = _read_events(out_root)
    assert event["event"] == EVOLVE_EVENT == "gen_evolved"
    assert event["source_generation"] == "000"
    assert event["target_generation"] == "001"
    assert event["actions_total"] == "25 (23 uygulandı, 0 kırpıldı, 2 atlandı)"
    assert "landing_gear.height:applied" in event["actions"]
    assert "approach.speed_margin_kt:applied" in event["actions"]
    assert "payload.margin_kg:skipped" in event["actions"]
    assert "engine_out.glide_profile:skipped" in event["actions"]
    assert event["profile"] == "YAKLASMA 180→184.5 kt"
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
    assert len(diff["actions"]) == 25
    # wing.area hedefi gradyan bacağını tetikler (optimizer bu ortamda
    # koşabildiyse wingspan_m + wing_area_m2 gradyan deltası da eklenir;
    # bağımlılık yoksa düşüş modu yalnız küçük-adım alanlarını bırakır).
    expected_fields = {
        "geometry.control_surface_scale",
        "geometry.gear_height_m",
        "geometry.tail_volume_ratio",
        "geometry.wing_area_m2",
    }
    assert expected_fields <= set(diff["airframe_changed_fields"])
    assert set(diff["airframe_changed_fields"]) <= expected_fields | {"geometry.wingspan_m"}
    if "gradient_optimizer" in diff:
        assert diff["gradient_optimizer"]["impose_structural"] is True
        assert "morph_optimizer" in diff
    assert set(diff["gains_delta"]) == {
        "fw_pitch_alt_kp",
        "fw_pitch_att_ki",
        "fw_pitch_vs_kp",
        "fw_roll_att_ki",
        "fw_roll_att_kp",
        "fw_roll_head_ki",
        "fw_roll_head_kp",
        "fw_roll_rate_kp",
        "fw_roll_xtk_kd",
        "fw_roll_xtk_ki",
        "fw_roll_xtk_kp",
        "fw_throttle_ki",
        "fw_throttle_kp",
        "fw_yaw_head_kp",
        "fw_yaw_rate_ki",
        "fw_yaw_rate_kp",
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
    assert "aircraft_def" in diff["tier1_note"]
    assert "göstergesel" in diff["scenario_pool"]["note"]
    assert "morph_optimizer" in diff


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
    # W10-CORE: DEFAULT_AUTOPILOT_DEF["gains"] = dict(DEFAULT_GAINS) — tek Gen-0 tabanı.
    assert DEFAULT_AUTOPILOT_DEF["gains"]["fw_throttle_kp"] == pytest.approx(
        DEFAULT_GAINS["fw_throttle_kp"]
    )
    assert DEFAULT_AUTOPILOT_DEF["gains"] == DEFAULT_GAINS


# ------------------------------------------------- W5: tanım/kazanç birikimi


def test_second_evolution_accumulates_definition_and_gains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5 birikim: 2. tur tabanı 1. turun izleridir; evrilmiş değerler sıfırlanmaz."""
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root)

    first = evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )
    run1 = out_root / "artifacts" / "gen1_run"
    def1 = _read_json(run1 / "aircraft_def.json")
    ap1 = _read_json(run1 / "autopilot_def.json")
    assert def1["generation"] == 1 and def1["aircraft_id"] == "jet_f16class_g001"
    assert ap1["gains"]["fw_yaw_rate_kp"] == pytest.approx(0.5 * 1.08)
    # İlk tur: kaynak run dizininde iz yok → taban example() / DEFAULT olarak raporlanır.
    assert first["evolution_base"]["aircraft_def"]["path"] == ""
    assert first["evolution_base"]["autopilot_def"]["path"] == ""
    assert first["evolution_base"]["geometry_before"]["wingspan_m"] == pytest.approx(9.96)
    assert (run1 / "gen_001" / "snapshot_manifest.json").is_file()
    # Snapshot paketi değişmedi: iz dosyaları paketin/manifestin dışında kalır.
    manifest = _read_json(run1 / "gen_001" / "snapshot_manifest.json")
    assert set(manifest["files"]) == {
        "aircraft_mesh",
        "autopilot_graph",
        "champion_flight",
        "metrics",
    }

    second = evolve_generation(
        source_run_dir=run1 / "gen_001",
        count=1,
        seed=44,
        use_twin=True,
        out_root=out_root,
    )
    base_info = second["evolution_base"]
    assert base_info["aircraft_def"]["path"].endswith("aircraft_def.json")
    assert base_info["autopilot_def"]["path"].endswith("autopilot_def.json")
    assert base_info["aircraft_id_before"] == "jet_f16class_g001"
    assert base_info["geometry_before"]["tail_volume_ratio"] == pytest.approx(
        def1["geometry"]["tail_volume_ratio"]
    )
    run2 = out_root / "artifacts" / "gen2_run"
    def2 = _read_json(run2 / "aircraft_def.json")
    ap2 = _read_json(run2 / "autopilot_def.json")
    assert def2["generation"] == 2 and def2["aircraft_id"] == "jet_f16class_g002"
    # 2. tur tek senaryoda tam başarı üretti (RCA boş) → yeni aksiyon yok;
    # tanım/kazanç 1. turun evrilmiş değerlerini KORUR (eski kod example()'a dönerdi).
    assert second["actions_total"] == 0
    assert def2["geometry"] == pytest.approx(def1["geometry"])
    assert ap2["gains"]["fw_yaw_rate_kp"] == pytest.approx(ap1["gains"]["fw_yaw_rate_kp"])
    assert ap2["gains"]["fw_throttle_kp"] == pytest.approx(ap1["gains"]["fw_throttle_kp"])
    assert ap2["structure"]["blocks"][-2:] == [
        "engine_out_recovery_guidance",
        "flare_trigger_phase_gate",
    ]
    diff2 = _read_json(run2 / "evolution_diff.json")
    assert diff2["airframe_changed_fields"] == []
    assert diff2["evolution_base"]["aircraft_def"]["path"].endswith("aircraft_def.json")


def test_corrupt_source_aircraft_def_trace_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bozuk ``aircraft_def.json`` izi sessizce tabana düşmez: Türkçe hata."""
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _write_source(out_root)
    (source.parent / "aircraft_def.json").write_text(
        json.dumps({"aircraft_id": "x"}), encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="Evrim turu başarısız") as info:
        evolve_generation(source_run_dir=source, count=1, out_root=out_root)
    assert isinstance(info.value.__cause__, ValueError)
    assert "aircraft_def" in str(info.value.__cause__)
    assert not (out_root / "artifacts" / "gen1_run").exists()


# ------------------------------------------- W9-B2/B5: morph_step aktarımı


def _empty_rca_source(out_root: Path) -> Path:
    """Aksiyonsuz kaynak (RCA boş): yalnız morph entegrasyonunu izole eder."""
    return _write_source(
        out_root,
        payload={
            "generation": 0,
            "full_success_rate": 0.5,
            "partial_success_rate": 0.0,
            "crash_rate": 0.0,
            "max_g_p99": 2.5,
            "rca": {"physical": [], "control": []},
        },
    )


def test_evolve_generation_applies_morph_step_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """morph_step varsa tanımı (morph_genes) günceller; rapor özet + diff'e yazılır."""
    from dataclasses import fields, replace

    morphology = pytest.importorskip("airframe.morphology")
    runners, flight_calls = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _empty_rca_source(out_root)
    calls: list[str] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        calls.append(definition.aircraft_id)
        updates: dict[str, Any] = {
            "geometry": replace(definition.geometry, wing_area_m2=27.95),
        }
        if "morph_genes" in {f.name for f in fields(definition)}:
            updates["morph_genes"] = {
                "camber": 0.02,
                "camber_pos": 0.4,
                "thickness": 0.12,
                "taper": 0.88,
                "tip_twist_deg": -1.2,
            }
        evolved = replace(definition, **updates)
        report = {
            "before": {"wing_area_m2": 27.87},
            "after": {"wing_area_m2": 27.95},
            "delta": {"wing_area_m2": 0.08},
            "wall_s": 0.004,
            "yontem": "test-stub",
        }
        return evolved, report

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step, raising=False)

    summary = evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )

    assert calls == ["jet_f16class_g001"]  # turda bir kez, evrilmiş tanım üzerinde
    report = summary["morph_optimizer"]
    assert report["ran"] is True
    assert report["yontem"] == "test-stub"
    assert report["wall_s"] == pytest.approx(0.004)
    assert report["after"] == {"wing_area_m2": 27.95}
    run_dir = out_root / "artifacts" / "gen1_run"
    diff = _read_json(run_dir / "evolution_diff.json")
    assert diff["morph_optimizer"] == report
    aircraft_def = _read_json(run_dir / "aircraft_def.json")
    assert aircraft_def["geometry"]["wing_area_m2"] == pytest.approx(27.95)
    if "morph_genes" in aircraft_def:
        genes = aircraft_def["morph_genes"]
        assert genes["camber"] == pytest.approx(0.02)
        assert genes["taper"] == pytest.approx(0.88)
        assert genes["tip_twist_deg"] == pytest.approx(-1.2)
    # Dönen tanım Tier-1 koşumuna da geçer (B1 zinciri).
    (runner,) = runners
    assert runner.calls[0]["aircraft_def"]["geometry"]["wing_area_m2"] == pytest.approx(27.95)
    assert runner.calls[0]["aircraft_def"].get("morph_genes", {}).get("camber") in (None, 0.02)
    (flight_call,) = flight_calls
    assert flight_call["aircraft_def"]["geometry"]["wing_area_m2"] == pytest.approx(27.95)


def test_evolve_generation_without_morph_step_skips_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """morph_step yoksa çökmez; rapor {'ran': False, 'reason': 'morph_step yok'}."""
    morphology = pytest.importorskip("airframe.morphology")
    monkeypatch.delattr(morphology, "morph_step", raising=False)
    runners, _ = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _empty_rca_source(out_root)

    summary = evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )

    assert summary["morph_optimizer"] == {"ran": False, "reason": "morph_step yok"}
    run_dir = out_root / "artifacts" / "gen1_run"
    diff = _read_json(run_dir / "evolution_diff.json")
    assert diff["morph_optimizer"] == {"ran": False, "reason": "morph_step yok"}
    aircraft_def = _read_json(run_dir / "aircraft_def.json")
    assert aircraft_def["geometry"]["wing_area_m2"] == pytest.approx(27.87)
    (runner,) = runners
    assert runner.calls[0]["aircraft_def"]["geometry"]["wing_area_m2"] == pytest.approx(27.87)


def test_evolve_generation_use_morph_false_skips_with_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """use_morph=False → morph_step çağrılmaz; rapor gerekçeli ran=False."""
    morphology = pytest.importorskip("airframe.morphology")
    called: list[Any] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        called.append(definition)
        return definition, {"yontem": "should-not-run"}

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step, raising=False)
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _empty_rca_source(out_root)

    summary = evolve_generation(
        source_run_dir=source,
        count=1,
        seed=43,
        use_twin=True,
        out_root=out_root,
        use_morph=False,
    )

    assert called == []
    assert summary["morph_optimizer"] == {"ran": False, "reason": "use_morph=False"}


# ------------------------------------------- W10: morph_round + cruise_speedup


def test_evolve_generation_morph_round_and_cruise_speedup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W10: morph_round → morph_proposal_for_round(morph_round); hız çarpanı geçer."""
    from dataclasses import replace

    morphology = pytest.importorskip("airframe.morphology")
    runners, flight_calls = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _empty_rca_source(out_root)
    seen: list[dict[str, Any]] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        seen.append({"budget": budget, "proposal": proposal})
        return replace(definition), {"before": {}, "after": {}, "delta": {}, "wall_s": 0.0}

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step, raising=False)

    summary = evolve_generation(
        source_run_dir=source,
        count=1,
        seed=43,
        use_twin=True,
        out_root=out_root,
        morph_round=5,
        cruise_speedup=2.5,
    )

    # morph_round=5 açıkça verildi: target_generation−1=0 ("planform") değil,
    # morph_proposal_for_round(5) = "auto" uygulanır.
    assert morphology.morph_proposal_for_round(5) == "auto"
    assert seen == [{"budget": 10, "proposal": "auto"}]
    assert summary["morph_optimizer"]["proposal"] == "auto"
    (runner,) = runners
    assert runner.calls[0]["cruise_speedup"] == pytest.approx(2.5)
    (flight_call,) = flight_calls
    assert flight_call["cruise_speedup"] == pytest.approx(2.5)


def test_evolve_generation_default_morph_round_is_target_generation_minus_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """morph_round=None → eski davranış target_generation−1 (gen_001 → round 0)."""
    from dataclasses import replace

    morphology = pytest.importorskip("airframe.morphology")
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    source = _empty_rca_source(out_root)
    seen: list[dict[str, Any]] = []

    def fake_morph_step(
        definition: Any, *, budget: int = 10, proposal: str = "auto"
    ) -> tuple[Any, dict[str, Any]]:
        seen.append({"budget": budget, "proposal": proposal})
        return replace(definition), {"before": {}, "after": {}, "delta": {}, "wall_s": 0.0}

    monkeypatch.setattr(morphology, "morph_step", fake_morph_step, raising=False)

    evolve_generation(
        source_run_dir=source, count=1, seed=43, use_twin=True, out_root=out_root
    )

    assert morphology.morph_proposal_for_round(0) == "planform"
    assert seen == [{"budget": 10, "proposal": "planform"}]
