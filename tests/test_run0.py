"""Mini-nesil orkestrasyon testleri (A10 QA & Entegrasyon — Faz 2/1).

``orchestrator/run0.py`` (A1'in uçtan uca mini-nesil koşumu) sahte katman
enjeksiyonuyla sınar — GERÇEK jsbsim koşumu testte YOKTUR:

* ``run_mini_generation`` imzası + ``GEN0_RUN_DIRNAME``/``WORKERS_CEILING``
* ``_select_champion``: en zorlu uçuş sıralaması (failure < partial < full;
  eşitlikte yüksek max_g; o da eşitlikte küçük scenario_id — determinizm)
* özet aggregasyonu: Tier1Runner + run_flight stub'lanır, ``evaluate`` GERÇEK
  kalır → success/partial/crash oranları, max_g_p99/peak, çıktı dosyaları
* hata sarmalama: katman hatası → Türkçe RuntimeError + ``gen0_run_failed``
* ``_telemetry_rows``: 100 Hz CSV → snapshot satır dönüşümü (phase int)

Stub'lanan ``run_flight`` kendi küçük telemetri CSV'sini yazar; böylece
şampiyon CSV → snapshot veri yolu da uçtan uca yaşar.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest

from orchestrator import run0
from orchestrator.run0 import (
    GEN0_RUN_DIRNAME,
    WORKERS_CEILING,
    _select_champion,
    _telemetry_rows,
    run_generation,
    run_mini_generation,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

#: ``run_flight`` 100 Hz telemetri başlığı (runner_jsbsim.flight yazıcı düzeni).
TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)

_OUTCOMES_BY_INDEX: tuple[str, str, str] = (
    "full_success",
    "partial_success",
    "failure",
)


def _fake_summary(index: int, scenario_id: str) -> dict[str, Any]:
    """Deterministik sahte flight_summary üretir: outcome i%3, max_g 2+0.5i."""
    outcome = _OUTCOMES_BY_INDEX[index % 3]
    return {
        "scenario_id": scenario_id,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": 2.0 + 0.5 * index,
        "failure_reasons": ["crash"] if outcome == "failure" else [],
        "tailstrike": False,
    }


class _StubTier1Runner:
    """Gerçek koşum yerine sahte özet havuzu döndüren Tier1Runner dublörü."""

    def __init__(self, workers: int = 5) -> None:
        self.workers = workers
        self.calls: list[tuple[list[dict], str, dict]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        aircraft_def: dict | None = None,
    ) -> list[dict]:
        """Çağrıyı kaydeder; senaryo sırasına göre sahte özetler üretir."""
        self.calls.append((list(scenarios), tag, dict(autopilot_def)))
        return [
            _fake_summary(index, str(item["scenario_id"]))
            for index, item in enumerate(scenarios)
        ]


def _stub_run_flight(calls: list[dict]) -> Any:
    """Şampiyon uçuşu taklit eden run_flight dublörü üretir (CSV yazar)."""

    def stub(
        scenario: dict, autopilot_def: dict, *, telemetry_path=None, aircraft_def=None
    ) -> dict:
        calls.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "autopilot_def": dict(autopilot_def),
                "telemetry_path": telemetry_path,
            }
        )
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
) -> tuple[list[_StubTier1Runner], list[dict]]:
    """Tier1Runner + run_flight'ı sahteyle değiştirir; kurulan örnekleri döndürür."""
    created: list[_StubTier1Runner] = []
    flight_calls: list[dict] = []

    def factory(workers: int) -> _StubTier1Runner:
        runner = _StubTier1Runner(workers)
        created.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", _stub_run_flight(flight_calls))
    return created, flight_calls


def _read_json(path: Path) -> Any:
    """Yol altındaki UTF-8 JSON dosyasını okur."""
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- imza/sabitler


def test_run_mini_generation_signature_and_constants() -> None:
    """İmza: count=3, seed=42, out_root=None; sabitler plan kararlarına uygun."""
    parameters = inspect.signature(run_mini_generation).parameters

    assert list(parameters) == ["count", "seed", "out_root"]
    assert parameters["count"].default == 3
    assert parameters["seed"].default == 42
    assert parameters["out_root"].default is None
    assert GEN0_RUN_DIRNAME == "gen0_run"
    assert WORKERS_CEILING == 5


def test_select_champion_prefers_most_challenging_outcome() -> None:
    """Kaza, yüksek G'li tam başarıdan zorludur: severity sıralaması önce gelir."""
    easy_win = {"scenario_id": "a", "outcome": "full_success", "max_g": 9.0}
    hard_fail = {"scenario_id": "b", "outcome": "failure", "max_g": 1.0}

    assert _select_champion([easy_win, hard_fail]) is hard_fail


def test_select_champion_breaks_ties_deterministically() -> None:
    """Eşitlikte yüksek max_g; o da eşitlikte alfabetik küçük scenario_id."""
    by_g = [
        {"scenario_id": "a", "outcome": "failure", "max_g": 2.0},
        {"scenario_id": "b", "outcome": "failure", "max_g": 3.0},
    ]
    by_id = [
        {"scenario_id": "b", "outcome": "failure", "max_g": 3.0},
        {"scenario_id": "a", "outcome": "failure", "max_g": 3.0},
    ]

    assert _select_champion(by_g)["scenario_id"] == "b"
    assert _select_champion(by_id)["scenario_id"] == "a"


# ----------------------------------------------------------------- aggregasyon


def test_mini_generation_aggregates_stubbed_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sahte koşumla uçtan uca: oranlar, şampiyon, dosyalar ve olay günlüğü."""
    # W12 D3: varsayılan işçi resolve_workers()'a bağlı; düşük çekirdekli CI'da da
    # count=3'ün işçiye dönüşmesi için ortam açıkça verilir.
    monkeypatch.setenv("EVO_WORKERS", "8")
    runners, flight_calls = _install_stubs(monkeypatch)
    out_root = tmp_path / "run"

    summary = run_mini_generation(count=3, seed=7, out_root=out_root)

    # Aggregasyon: gerçek evaluate üzerinden oranlar.
    assert summary["generation"] == 0
    assert summary["count"] == 3 and summary["seed"] == 7
    assert summary["workers"] == 3
    assert summary["success_rate"] == pytest.approx(1 / 3)
    assert summary["partial_success_rate"] == pytest.approx(1 / 3)
    assert summary["crash_rate"] == pytest.approx(1 / 3)
    assert summary["outcomes"] == {
        "failure": 1,
        "full_success": 1,
        "partial_success": 1,
    }
    assert summary["max_g_p99"] == pytest.approx(3.0)
    assert summary["max_g_peak"] == pytest.approx(3.0)
    assert summary["wall_s"] >= 0.0
    assert summary["champion_scenario_id"] == "m7-000002"

    # Runner enjeksiyonu: workers + senaryo havuzu + donmuş def.
    assert len(runners) == 1 and runners[0].workers == 3
    got_scenarios, got_tag, got_def = runners[0].calls[0]
    assert [item["scenario_id"] for item in got_scenarios] == [
        "m7-000000",
        "m7-000001",
        "m7-000002",
    ]
    assert got_tag == ""
    assert got_def == DEFAULT_AUTOPILOT_DEF

    # Şampiyon uçuşu: failure senaryosu, donmuş def, ayrılmış CSV yolu.
    run_dir = out_root / "artifacts" / GEN0_RUN_DIRNAME
    assert len(flight_calls) == 1
    assert flight_calls[0]["scenario_id"] == "m7-000002"
    assert flight_calls[0]["autopilot_def"] == DEFAULT_AUTOPILOT_DEF
    assert flight_calls[0]["telemetry_path"] == run_dir / "champion_flight_m7-000002.csv"

    # Çıktı ağacı: tüm bildirilen yollar gerçekten var.
    for claimed in (
        summary["plan_path"],
        summary["scenarios_path"],
        summary["flight_summaries_path"],
        summary["champion_csv_path"],
        summary["champion_result_path"],
        summary["manifest_path"],
        summary["metrics_path"],
        summary["events_path"],
    ):
        assert Path(claimed).exists(), claimed

    # Manifest: sha256 64 hane; snapshot paketi şampiyon kaydını taşır.
    assert re.fullmatch(r"[0-9a-f]{64}", summary["manifest_sha256"])
    manifest = _read_json(run_dir / "gen_000" / "snapshot_manifest.json")
    champion_rel = manifest["files"]["champion_flight"]
    assert champion_rel and (run_dir / champion_rel).exists()

    # Olay günlüğü: başarı kaydı en son satır.
    events = (out_root / "gen_events.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(events[-1])["event"] == "gen0_run_complete"


def test_mini_generation_persists_plan_scenarios_and_champion_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan/scenarios/summaries/result JSON'ları koşumla tutarlı kalmalı."""
    monkeypatch.setenv("EVO_WORKERS", "8")
    _install_stubs(monkeypatch)
    out_root = tmp_path / "run"
    run_dir = out_root / "artifacts" / GEN0_RUN_DIRNAME

    run_mini_generation(count=3, seed=7, out_root=out_root)

    plan = _read_json(run_dir / "plan.json")
    assert plan["scenario_pool_size"] == 3
    assert plan["workers"] == 3
    assert plan["plan_version"] == "1.0.0"

    scenarios = _read_json(run_dir / "scenarios.json")
    assert [item["scenario_id"] for item in scenarios] == [
        "m7-000000",
        "m7-000001",
        "m7-000002",
    ]
    assert all(item["profile"] == "full_mission" for item in scenarios)

    summaries = _read_json(run_dir / "flight_summaries.json")
    champion = _select_champion(summaries)
    assert champion["outcome"] == "failure"

    result = _read_json(run_dir / "champion_flight_result.json")
    assert result["scenario_id"] == champion["scenario_id"]


def test_mini_generation_caps_workers_at_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """count çözümlenen işçiyi aşarsa workers ``min(count, resolve_workers())`` olur.

    W12 D3: eski sabit tavan ``WORKERS_CEILING=5`` yerine işçi sayısı
    ``orchestrator.workers.resolve_workers()`` ile çözülür (``EVO_WORKERS`` ya da
    ``max(1, cpu−4)``). ``EVO_WORKERS=5`` ile eski tavan değeri pinlenir.
    """
    monkeypatch.setenv("EVO_WORKERS", "5")
    runners, _ = _install_stubs(monkeypatch)

    summary = run_mini_generation(count=9, seed=1, out_root=tmp_path)

    assert summary["workers"] == WORKERS_CEILING == 5
    assert summary["count"] == 9
    assert runners[0].workers == 5


def test_mini_generation_default_workers_follow_resolve_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W12 D3: varsayılan işçi sayısı ``min(count, resolve_workers())`` — 5 tavanı kalktı."""
    monkeypatch.setenv("EVO_WORKERS", "9")
    runners, _ = _install_stubs(monkeypatch)

    summary = run_mini_generation(count=9, seed=1, out_root=tmp_path)

    assert summary["workers"] == 9
    assert runners[0].workers == 9


def test_generation_explicit_workers_kwarg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W12 D3: ``run_generation(..., workers=3)`` açık değeri ortamı yok sayar."""
    monkeypatch.setenv("EVO_WORKERS", "8")
    runners, _ = _install_stubs(monkeypatch)

    summary = run_generation(count=9, seed=1, out_root=tmp_path, workers=3)

    assert summary["workers"] == 3
    assert runners[0].workers == 3
    plan = _read_json(tmp_path / "artifacts" / GEN0_RUN_DIRNAME / "plan.json")
    assert plan["workers"] == 3 and plan["scenario_pool_size"] == 9


def test_mini_generation_rejects_nonpositive_count(tmp_path: Path) -> None:
    """count < 1 sokulamaz: Türkçe ValueError (katmanlar hiç başlamaz)."""
    with pytest.raises(ValueError, match="en az 1"):
        run_mini_generation(count=0, out_root=tmp_path)


def test_mini_generation_wraps_layer_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Katman hatası: Türkçe RuntimeError + gen0_run_failed olay kaydı."""

    class _BrokenRunner:
        def __init__(self, workers: int = 5) -> None:
            pass

        def run(
            self,
            scenarios: list[dict],
            tag: str,
            autopilot_def: dict,
            aircraft_def: dict | None = None,
        ) -> list:
            raise ValueError("pilot güvertesi yandı")

    monkeypatch.setattr(run0, "Tier1Runner", _BrokenRunner)

    with pytest.raises(RuntimeError, match="Mini-nesil koşumu başarısız") as info:
        run_mini_generation(count=2, seed=3, out_root=tmp_path)

    assert isinstance(info.value.__cause__, ValueError)
    events = (tmp_path / "gen_events.jsonl").read_text(encoding="utf-8").splitlines()
    last = json.loads(events[-1])
    assert last["event"] == "gen0_run_failed"
    assert "pilot güvertesi yandı" in last["error"]


# ------------------------------------------------------------------ telemetri


def test_telemetry_rows_converts_writer_csv(tmp_path: Path) -> None:
    """CSV satırları: phase tam sayıya, float sütunlar sayıya çevrilir."""
    path = tmp_path / "champion_flight_m1-000000.csv"
    path.write_text(
        TELEMETRY_HEADER
        + "0.0000,0,100.0000,50.0000,180.0000,303.8000,2.5000,"
        "0.1500,0.0100,0.3000,1.0000,0.5000\n",
        encoding="utf-8",
    )

    rows = _telemetry_rows(path)

    assert len(rows) == 1
    assert rows[0]["phase"] == 0 and isinstance(rows[0]["phase"], int)
    assert rows[0]["alt_ft"] == pytest.approx(100.0)
    assert rows[0]["nz"] == pytest.approx(1.0)
    assert rows[0]["cross_m"] == pytest.approx(0.5)
    assert rows[0]["vc_kt"] == pytest.approx(180.0)
