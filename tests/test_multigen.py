"""Çok-nesilli sürücü testleri (A10 QA & Entegrasyon — W4 plan §2f).

``orchestrator/multigen.py`` (A1, ``run_generations``) jsbsim'siz sınanır —
test_run0.py/test_evolve_generation.py deseninde yalnız koşum katmanı
(``Tier1Runner`` + ``run_flight``) stub'lanır; ``evaluate`` (A7), şampiyon
seçimi (A5 ``orchestrator.selection``), defter + plateau kararı (A8
``snapshots.ledger``), boost merdiveni (A7 ``metrics.strategy``) ve
snapshot paket yazımı (A8 ``SnapshotWriter``) GERÇEK kalır:

* şampiyon promote: aday bileşik skoru eşiği aşar → ``promoted`` +
  şampiyon nesli değişir,
* HOLD → tekrar-sarma (gen_004 gece-koşusu senaryosu): kaynak %100 → hedef
  %66.67 adayı eşiği aşamaz → ``held``; sonraki tur ŞAMPİYON tanımından
  türetilir (reddedilen adayın paketi değil) ve iyileşen son geçiş boost
  merdivenini ×1'e düşürür (kanıt: eski ``gen_events.jsonl`` L172 —
  gitignore'lu; davranış bu testle pelenir),
* plateau ``insufficient``: pencereyi dolduracak "2 ölçülebilir geçerli
  satır" kararı vermez, koşum sürer (varsayım yok),
* plan tükendiğinde durgunluk sürüyorsa ``stopped_reason="plateau"``,
  aksi halde ``completed``; boost merdiveni ×1→×2→×3→×4 tavanında
  (``BOOST_TOP_STAGNANT``) erken duruş,
* havuz ``count`` parametresi: nesil başına senaryo sayısı + tohum zinciri
  (``base_seed + g``),
* olay günlüğü ``<out_root>/artifacts/gen_events.jsonl`` altına yazılır
  (0.9.1 ``out_root`` → ``artifacts`` davranışı; 65a2f1f pelenir),
* arıza toleransı: tekil nesil patlarsa ``gen_failed`` olayı + zincir son
  sağlam paketten sürer; taban patlarsa ``base_generation_failed`` +
  dürüst rapor (istisna yükselmez),
* ``promotion`` olay yükünde skor alanlarının ``%.6f`` biçimi.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from orchestrator import run0
from orchestrator.multigen import (
    BOOST_TOP_STAGNANT,
    MULTIGEN_COMPLETE_EVENT,
    PROMOTION_EVENT,
    STOP_BASE_FAILED,
    STOP_COMPLETED,
    STOP_PLATEAU,
    run_generations,
)
from orchestrator.state import EVENTS_FILENAME

#: ``run_flight`` 100 Hz telemetri başlığı (runner_jsbsim.flight yazıcı düzeni).
TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)

FULL = "full_success"
PARTIAL = "partial_success"
FAIL = "failure"


def _seed_of(scenario_id: str) -> int:
    """``m<seed>-<sıra>`` senaryo kimliğinden havuz tohumunu çözer."""
    return int(scenario_id.split("-", 1)[0][1:])


def _fake_summary(scenario_id: str, outcome: str, max_g: float) -> dict[str, Any]:
    """Script'e uyan tek flight_summary (kaza etiketi outcome ile tutarlı)."""
    return {
        "scenario_id": scenario_id,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": ["crash"] if outcome == FAIL else [],
        "tailstrike": False,
    }


class _ScriptedRunner:
    """Tohuma göre senaryolanmış özet havuzu döndüren Tier1Runner dublörü.

    Nesil g havuzu tohumu ``base_seed + g`` olduğundan senaryo kimliği
    önekinden nesil belirlenir; script her tohum için ``count`` uzunlukta
    ``(outcome, max_g)`` çiftleri taşır. ``fail_seeds``'teki tohumlar
    katman çöküşünü taklit etmek için yükseltir.
    """

    def __init__(
        self,
        workers: int,
        script: dict[int, tuple[tuple[str, float], ...]],
        fail_seeds: frozenset[int] = frozenset(),
    ) -> None:
        self.workers = workers
        self.script = script
        self.fail_seeds = fail_seeds
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        use_twin_commands: bool = False,
    ) -> list[dict]:
        """Çağrıyı kaydeder; script'teki davranışı uygular (çöküş dahil)."""
        assert scenarios, "koşum katmanı boş senaryo listesi almamalı"
        seed = _seed_of(str(scenarios[0]["scenario_id"]))
        self.calls.append(
            {
                "seed": seed,
                "scenario_ids": [str(item["scenario_id"]) for item in scenarios],
                "workers": self.workers,
                "tag": tag,
                "twin": bool(use_twin_commands),
            }
        )
        if seed in self.fail_seeds:
            raise ValueError(f"sahte koşum çöktü (tohum {seed})")
        scripted = self.script[seed]
        assert len(scripted) == len(scenarios), "script/count uyumsuz"
        return [
            _fake_summary(str(item["scenario_id"]), outcome, max_g)
            for item, (outcome, max_g) in zip(scenarios, scripted, strict=True)
        ]


def _stub_run_flight() -> Any:
    """Şampiyon uçuşu taklit eden run_flight dublörü (küçük CSV yazar)."""

    def stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
    ) -> dict[str, Any]:
        if telemetry_path is not None:
            telemetry_path.write_text(
                TELEMETRY_HEADER
                + "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
                "0.0200,0.0000,0.3000,1.2000,3.4000\n"
                "0.0100,2,22000.1000,20000.1000,284.1000,506.1000,0.0000,"
                "0.0201,0.0000,0.3000,1.2000,3.4001\n",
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


def _install_stubs(
    monkeypatch: pytest.MonkeyPatch,
    script: dict[int, tuple[tuple[str, float], ...]],
    fail_seeds: frozenset[int] = frozenset(),
) -> list[_ScriptedRunner]:
    """Tier1Runner + run_flight stub'larını run0 modülüne bağlar."""
    created: list[_ScriptedRunner] = []

    def factory(workers: int) -> _ScriptedRunner:
        runner = _ScriptedRunner(workers, script, fail_seeds)
        created.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", _stub_run_flight())
    return created


def _read_events(out_root: Path) -> list[dict[str, Any]]:
    """``<out_root>/artifacts/gen_events.jsonl`` (sürücü günlüğü) okunur."""
    path = out_root / "artifacts" / EVENTS_FILENAME
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _read_run0_events(out_root: Path) -> list[dict[str, Any]]:
    """``<out_root>/gen_events.jsonl`` (run0 koşum katmanı günlüğü) okunur."""
    path = out_root / EVENTS_FILENAME
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _events_by_name(events: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """Verilen olay adına ait kayıtları sırayla döndürür."""
    return [record for record in events if record.get("event") == name]


# ------------------------------------------------------------------ şampiyon


def test_champion_promoted_when_candidate_beats_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aday bileşik skoru eşikten fazla geçerse şampiyon değişir (promoted)."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),  # gen_000: tam %50 → skor 0.485
            102: ((FULL, 1.2), (FULL, 1.2)),  # gen_001: tam %100 → skor 0.735
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    promotion = report["generations"][1]["promotion"]
    assert promotion["decision"] == "promoted"
    assert promotion["candidate_score"] == pytest.approx(0.735)
    assert promotion["incumbent_score"] == pytest.approx(0.485)
    assert promotion["margin"] == pytest.approx(0.25)
    assert promotion["margin"] > promotion["threshold"]  # eşik %0.01 pp aşılır
    assert promotion["champion_generation"] == 1
    assert report["champion"] == {
        "generation": 1,
        "score": pytest.approx(0.735),
        "snapshot_dir": report["generations"][1]["snapshot_dir"],
    }


def test_promotion_event_score_formatting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``promotion`` olay yükü skorları %.6f biçimiyle taşır (JSONL güvenliği)."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),
            102: ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    (promotion_event,) = _events_by_name(_read_events(tmp_path), PROMOTION_EVENT)
    assert promotion_event["generation"] == "001"
    assert promotion_event["decision"] == "promoted"
    assert re.fullmatch(r"\d\.\d{6}", promotion_event["candidate_score"])
    assert re.fullmatch(r"\d\.\d{6}", promotion_event["incumbent_score"])
    assert re.fullmatch(r"[+-]\d\.\d{6}", promotion_event["margin"])
    assert promotion_event["threshold"] == "0.000100"
    assert promotion_event["champion_generation"] == "001"


# ----------------------------------------------------------- HOLD/tekrar-sarma


def test_hold_rewraps_from_champion_and_boost_resets_to_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """gen_004 senaryosu: kaynak %100 → hedef %66.67 held; tekrar-sarma + ×1.

    Gece koşusu kanıtındaki (gen_events.jsonl L172) zincir şekli: aday
    eşiği aşamaz (held) → sonraki tur ŞAMPİYON tanımından türetilir; son
    geçiş iyileşme olduğundan boost merdiveni ×1'e düşer (birikim yok).
    """
    two_thirds = ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2))  # tam %66.67
    perfect = ((FULL, 1.2), (FULL, 1.2), (FULL, 1.2))  # tam %100
    perfect_soft = ((FULL, 1.0), (FULL, 1.0), (FULL, 1.0))  # %100 + yumuşak G
    _install_stubs(
        monkeypatch,
        {
            200: two_thirds,  # gen_000
            201: perfect,  # gen_001: promoted (şampiyon)
            202: two_thirds,  # gen_002: held (aday geriledi)
            203: perfect_soft,  # gen_003: promoted (G bileşeni eşikten geçirir)
            204: two_thirds,  # gen_004: held — kaynak 1.0 → hedef 0.6667
        },
    )

    report = run_generations(n_generations=5, count=3, base_seed=200, out_root=tmp_path)

    records = {record["generation"]: record for record in report["generations"]}
    # gen_004: aday eşiği aşamadı → şampiyon korundu (gerileme koruması).
    gen4 = records[4]
    assert gen4["promotion"]["decision"] == "held"
    assert gen4["promotion"]["candidate_score"] < gen4["promotion"]["incumbent_score"]
    assert gen4["promotion"]["champion_generation"] == 3
    # Boost merdiveni ×1'e düştü: son geçiş (0.6667 → 1.0) iyileşmedir.
    assert gen4["strategy_boost"] == 1.0
    assert gen4["strategy_stagnant"] == 0

    events = _read_events(tmp_path)
    started = {
        int(record["generation"]): record for record in _events_by_name(events, "gen_started")
    }
    # Tekrar-sarma: gen_003 turu, REDDEDİLEN gen_002 adayından değil,
    # ŞAMPİYON gen_001 tanımından türetilmiştir.
    assert started[3]["source"] == records[1]["snapshot_dir"]
    assert started[3]["source"] != records[2]["snapshot_dir"]
    # gen_004 turu şampiyon gen_003 paketinden türetilir.
    assert started[4]["source"] == records[3]["snapshot_dir"]
    # Aynı zincirde strateji olayı boost ×1.0'ı raporlar (run0 katmanı kendi
    # günlüğüne yazar: <out_root>/gen_events.jsonl — sürücü günlüğünden ayrı).
    strategy_events = _events_by_name(_read_run0_events(tmp_path), "strategy_applied")
    boost_by_target = {
        int(record["target_generation"]): record["boost_factor"]
        for record in strategy_events
    }
    assert boost_by_target[4] == "1.0"
    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["champion"]["generation"] == 3


# ------------------------------------------------------------------- plateau


def test_plateau_insufficient_keeps_chain_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pencereyi dolduracak satır yokken karar 'insufficient'; koşum sürer.

    A8 kuralı birebir: "2 ölçülebilir geçerli satır" 3 nesillik pencereyi
    doldurmaz → karar VERİLEMEZ (``detected=None``), erken duruş YOKTUR.
    """
    _install_stubs(
        monkeypatch,
        {
            110: ((FAIL, 1.2),),  # gen_000: tam %0
            111: ((FULL, 1.2),),  # gen_001: tam %100 → promoted
        },
    )

    report = run_generations(n_generations=2, count=1, base_seed=110, out_root=tmp_path)

    assert report["plateau"]["status"] == "insufficient"
    assert report["plateau"]["detected"] is None
    assert "2 ölçülebilir geçerli satır" in report["plateau"]["note"]
    assert all(
        record["plateau_status"] == "insufficient" for record in report["generations"]
    )
    assert report["stopped_reason"] == STOP_COMPLETED
    assert (report["completed"], report["failed"]) == (2, 0)


def test_completed_cycle_reports_final_champion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan tükenince 'completed'; son pencere iyileşiyorsa plateau sayılmaz."""
    _install_stubs(
        monkeypatch,
        {
            120: ((FAIL, 1.2), (PARTIAL, 1.2)),  # gen_000: skor 0.360
            121: ((FULL, 1.2), (FAIL, 1.2)),  # gen_001: skor 0.485 → promoted
            122: ((FULL, 1.2), (FULL, 1.2)),  # gen_002: skor 0.735 → promoted
        },
    )

    report = run_generations(n_generations=3, count=2, base_seed=120, out_root=tmp_path)

    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["completed"] == 3 and report["failed"] == 0
    assert report["champion"]["generation"] == 2
    assert report["plateau"]["status"] == "evolving"
    decisions = [
        record["promotion"]["decision"]
        for record in report["generations"]
        if "promotion" in record
    ]
    assert decisions == ["promoted", "promoted"]


def test_boost_ladder_climbs_and_stops_at_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Durgunlukta merdiven ×1→×2→×3→×4 tırmanır; tavan turunda erken durur.

    Şampiyon skoru sabit kalır (her nesil aynı oranlarda uçar) → plateau
    kararları birikir; ``stagnant_rounds >= BOOST_TOP_STAGNANT (3)`` olan
    turun SONUNDA zincir ``stopped_reason="plateau"`` ile durur.
    """
    stagnant_script: dict[int, tuple[tuple[str, float], ...]] = {
        seed: ((FULL, 1.2), (FAIL, 1.2)) for seed in range(130, 136)
    }
    _install_stubs(monkeypatch, stagnant_script)

    report = run_generations(n_generations=6, count=2, base_seed=130, out_root=tmp_path)

    boosts = [record.get("strategy_boost") for record in report["generations"][1:]]
    assert [round(boost, 1) for boost in boosts if boost is not None][:4] == [
        1.0,
        2.0,
        3.0,
        4.0,
    ]
    assert report["stopped_reason"] == STOP_PLATEAU
    assert report["completed"] == 5 and report["failed"] == 0
    assert report["n_planned"] == 6
    assert report["plateau"]["status"] == "plateau"
    assert report["plateau"]["detected"] is True
    assert report["champion"]["generation"] == 0
    # Tavan tura sayısı kurala bağlıdır (kopya sabit yasak).
    assert BOOST_TOP_STAGNANT == 3


# --------------------------------------------------------------- havuz/olaylar


def test_pool_count_and_seed_chain_per_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``count`` havuzu nesil başına uygulanır; tohum zinciri ``seed + g``dir."""
    runners = _install_stubs(
        monkeypatch,
        {
            55: tuple((FULL, 1.2) for _ in range(4)),
            56: tuple((FAIL, 1.2) for _ in range(4)),
        },
    )

    report = run_generations(n_generations=2, count=4, base_seed=55, out_root=tmp_path)

    assert report["count"] == 4 and report["base_seed"] == 55
    assert len(runners) == 2
    assert runners[0].calls[0]["scenario_ids"] == [
        "m55-000000",
        "m55-000001",
        "m55-000002",
        "m55-000003",
    ]
    assert runners[1].calls[0]["scenario_ids"] == [
        f"m56-{index:06d}" for index in range(4)
    ]
    assert runners[0].calls[0]["workers"] == 4  # min(count, WORKERS_CEILING)
    assert report["generations"][0]["seed"] == 55
    assert report["generations"][1]["seed"] == 56


def test_events_log_written_under_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Olay günlüğü ``<out_root>/artifacts/`` altına yazılır (65a2f1f davranışı).

    0.9.1'de ``out_root`` köküne değil ``artifacts`` altına taşındı; sürücü
    raporu ile disk aynı yolu göstermeli, kökte kopya OLMAMALIDIR.
    """
    _install_stubs(monkeypatch, {60: ((FULL, 1.2),), 61: ((FULL, 1.0),)})

    report = run_generations(n_generations=2, count=1, base_seed=60, out_root=tmp_path)

    expected = tmp_path / "artifacts" / EVENTS_FILENAME
    assert report["events_path"] == str(expected)
    assert expected.is_file()
    events = _read_events(tmp_path)
    names = [record["event"] for record in events]
    assert names[0] == "gen_started"
    assert MULTIGEN_COMPLETE_EVENT == "multigen_complete"
    assert names[-1] == MULTIGEN_COMPLETE_EVENT
    # Sürücü olayları kökteki (run0 katmanı) günlüğe SIZMAZ: 0.9.1'de sürücü
    # günlüğü artifacts altına taşındı (65a2f1f); koşum katmanının kendi
    # olayları (gen0_run_complete ...) ayrı dosyada sürer.
    root_log = tmp_path / EVENTS_FILENAME
    if root_log.is_file():
        root_events = [
            json.loads(line)
            for line in root_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert "multigen_complete" not in {r["event"] for r in root_events}
    complete = _events_by_name(events, MULTIGEN_COMPLETE_EVENT)[-1]
    assert complete["n_planned"] == "2"
    assert complete["completed"] == "2" and complete["failed"] == "0"
    assert complete["stopped_reason"] == STOP_COMPLETED
    assert complete["champion_generation"] == "001"


# ---------------------------------------------------------------- hata toleransı


def test_mid_chain_failure_records_and_continues_from_last_good(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tekil nesil patlarsa: ``gen_failed`` olayı + zincir son sağlam paketten."""
    _install_stubs(
        monkeypatch,
        {
            300: ((FULL, 1.2), (FULL, 1.2)),  # gen_000 sağlam
            301: ((FULL, 1.2), (FULL, 1.2)),  # gen_001 ÇÖKER (fail_seeds)
            302: ((FULL, 1.2), (FAIL, 1.2)),  # gen_002 held
        },
        fail_seeds=frozenset({301}),
    )

    report = run_generations(n_generations=3, count=2, base_seed=300, out_root=tmp_path)

    assert (report["completed"], report["failed"]) == (2, 1)
    error_record = report["generations"][1]
    assert error_record["status"] == "error"
    assert error_record["generation"] == 1
    assert "sahte koşum çöktü" in error_record["error"]
    assert report["errors"][0]["generation"] == 1
    # Zincir durmaz: gen_002 son sağlam paketten (şampiyon gen_000) türetilir.
    events = _read_events(tmp_path)
    started = {
        int(record["generation"]): record for record in _events_by_name(events, "gen_started")
    }
    assert started[2]["source"] == report["generations"][0]["snapshot_dir"]
    (failed_event,) = _events_by_name(events, "gen_failed")
    assert failed_event["generation"] == "001"
    assert "sahte koşum çöktü" in failed_event["error"]
    assert report["champion"]["generation"] == 0


def test_base_generation_failure_stops_chain_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taban nesil patlarsa: zincir kurulamaz, dürüst rapor + istisna yok."""
    _install_stubs(
        monkeypatch,
        {400: ((FULL, 1.2), (FULL, 1.2))},
        fail_seeds=frozenset({400}),
    )

    report = run_generations(n_generations=2, count=2, base_seed=400, out_root=tmp_path)

    assert report["stopped_reason"] == STOP_BASE_FAILED
    assert report["champion"] is None
    assert (report["completed"], report["failed"]) == (0, 1)
    assert report["generations"][0]["status"] == "error"
    assert report["plateau"]["status"] == "insufficient"  # nötr başlangıç
    events = _read_events(tmp_path)
    (failed_event,) = _events_by_name(events, "gen_failed")
    assert failed_event["generation"] == "000"
    complete = _events_by_name(events, MULTIGEN_COMPLETE_EVENT)[-1]
    assert complete["stopped_reason"] == STOP_BASE_FAILED
    assert "champion_generation" not in complete  # dürüst rapor: şampiyon yok


# --------------------------------------------------- W8: süre kaydı + bayraklar


def test_epoch_times_and_report_are_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her nesil süresi ``epoch_times.json``'a yazılır; tam rapor diske düşer."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),
            102: ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    times_path = tmp_path / "epoch_times.json"
    assert times_path.is_file()
    assert report["epoch_times_path"] == str(times_path)
    data = json.loads(times_path.read_text(encoding="utf-8"))
    assert data["n_planned"] == 2 and data["completed_epochs"] == 2
    epochs = data["epochs"]
    assert [item["generation"] for item in epochs] == [0, 1]
    assert [item["mode"] for item in epochs] == ["base", "evolve"]
    assert all(item["status"] == "ok" for item in epochs)
    assert all(isinstance(item["wall_s"], float) and item["wall_s"] >= 0.0 for item in epochs)
    assert all("run_wall_s" in item for item in epochs)
    assert data["total_wall_s"] >= epochs[-1]["wall_s"]
    assert report["epoch_times"] == epochs

    report_file = tmp_path / "run_generations_report.json"
    assert report_file.is_file()
    assert report["report_path"] == str(report_file)
    saved = json.loads(report_file.read_text(encoding="utf-8"))
    assert saved["completed"] == 2 and saved["n_planned"] == 2
    assert saved["epoch_times"] == epochs
    assert saved["early_stop"] is True and saved["base_use_twin"] is True


def test_base_generation_uses_twin_real_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gen 0 tabanı varsayılan olarak twin-real koşar (evrilmiş nesillerle aynı mod)."""
    runners = _install_stubs(
        monkeypatch,
        {
            60: ((FULL, 1.2),),
            61: ((FULL, 1.0),),
        },
    )

    run_generations(n_generations=2, count=1, base_seed=60, out_root=tmp_path)

    calls = [call for runner in runners for call in runner.calls]
    assert any(call["seed"] == 60 and call["twin"] is True for call in calls)
    assert all(call["twin"] is True for call in calls)


def test_base_fallback_flag_restores_old_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``base_use_twin=False`` gen 0'ı fallback, evrilmiş nesilleri twin-real koşar."""
    runners = _install_stubs(
        monkeypatch,
        {
            70: ((FULL, 1.2),),
            71: ((FULL, 1.0),),
        },
    )

    report = run_generations(
        n_generations=2, count=1, base_seed=70, out_root=tmp_path, base_use_twin=False
    )

    calls = [call for runner in runners for call in runner.calls]
    assert any(call["seed"] == 70 and call["twin"] is False for call in calls)
    assert any(call["seed"] == 71 and call["twin"] is True for call in calls)
    assert report["base_use_twin"] is False


def test_no_early_stop_runs_all_planned_generations_on_plateau(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``early_stop=False``: tavan boost'ta durgunluk sürse de planlanan nesil sayısı koşulur."""
    stagnant_script: dict[int, tuple[tuple[str, float], ...]] = {
        seed: ((FULL, 1.2), (FAIL, 1.2)) for seed in range(140, 146)
    }
    _install_stubs(monkeypatch, stagnant_script)

    report = run_generations(
        n_generations=6, count=2, base_seed=140, out_root=tmp_path, early_stop=False
    )

    assert report["completed"] == 6 and report["failed"] == 0
    assert report["n_planned"] == 6
    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["plateau"]["detected"] is True
    assert len(report["epoch_times"]) == 6
    saved = json.loads((tmp_path / "epoch_times.json").read_text(encoding="utf-8"))
    assert saved["completed_epochs"] == 6 and len(saved["epochs"]) == 6
