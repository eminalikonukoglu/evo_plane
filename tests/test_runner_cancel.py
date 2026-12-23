"""W6.3 — Parça-içi kooperatif iptal (``runner_jsbsim.runner``) testleri.

JSBSim YOK: ``require_jsbsim`` ve ``run_flight`` monkeypatch edilir.
``worker_entry`` iptal işareti dosyası bulunan senaryoyu uçuş koşmadan atlar
(özet üretmez, telemetri yazmaz); ``_cancel_name`` kuralı
``engine.worker.safe_name`` ile birebirdir (Windows'ta ``:`` güvenle eşlenir);
``Tier1Runner.run`` ``cancel_dir``'ı sıralı yolda anahtar sözcükle, havuz
yolunda 7. konumsal argüman olarak geçirir.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import engine.worker as worker_mod
import runner_jsbsim.runner as runner_mod
from runner_jsbsim.runner import Tier1Runner, _cancel_name, worker_entry


def _scenario(sid: str) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "wind": {"speed_kt": 0.0, "direction_deg": 0.0},
        "failure": {"type": "none"},
    }


def _metrics() -> dict[str, Any]:
    return {
        "outcome": "full_success",
        "max_g": 2.4,
        "reasons": [],
        "sink_rate_ms": 0.8,
        "tailstrike": False,
        "runway_deviation_m": 12.0,
        "recovery_time_s": 0.0,
        "flight_result": {"scenario_id": "x", "rows": 1},
    }


@pytest.fixture()
def fake_flight(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """``require_jsbsim``'i no-op, ``run_flight``'ı çağrı kaydeden sahte uçuş yapar."""
    calls: list[dict[str, Any]] = []

    def fake_require_jsbsim() -> None:
        return None

    def fake_run_flight(
        scenario: dict[str, Any],
        autopilot_def: dict[str, Any] | None = None,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        aircraft_def: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        calls.append(
            {
                "scenario_id": scenario["scenario_id"],
                "telemetry_path": telemetry_path,
                "use_twin_commands": use_twin_commands,
                "cruise_speedup": cruise_speedup,
                "aircraft_def": aircraft_def,
            }
        )
        if telemetry_path is not None:
            telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            telemetry_path.write_text("t,0\n", encoding="utf-8")
        return _metrics()

    monkeypatch.setattr(runner_mod, "require_jsbsim", fake_require_jsbsim)
    monkeypatch.setattr(runner_mod, "run_flight", fake_run_flight)
    return calls


def test_cancel_name_matches_worker_safe_name() -> None:
    """``_cancel_name`` kuralı ``engine.worker.safe_name`` ile birebir (``:`` dâhil)."""
    for sid in ("sc_001", "a:b", "a/b\\c", "  ...  ", "", "x" * 300, "uçak:1", "a b.c-d_e"):
        assert _cancel_name(sid) == worker_mod.safe_name(sid)
    assert _cancel_name("sc:2") == "sc_2"
    assert _cancel_name("") == "x" and _cancel_name("...") == "x"
    assert len(_cancel_name("a" * 300)) == 120


def test_worker_entry_skips_marked_scenario_without_flight(
    tmp_path: Path, fake_flight: list[dict[str, Any]]
) -> None:
    """2. senaryo işaretliyken yalnız 1. ve 3. uçar; ``:`` içeren kimlik güvenle eşlenir."""
    scenarios = [_scenario("sc:1"), _scenario("sc:2"), _scenario("sc:3")]
    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    marker = cancel_dir / f"{_cancel_name('sc:2')}.cancel"
    marker.write_text("cancel\n", encoding="utf-8")
    assert marker.name == "sc_2.cancel"
    # 7. konumsal argüman (havuz apply_async sırasıyla aynı): cancel_dir.
    summaries = worker_entry(scenarios, "", {"name": "ap"}, None, False, 1.0, cancel_dir)
    assert [c["scenario_id"] for c in fake_flight] == ["sc:1", "sc:3"]
    assert [s["scenario_id"] for s in summaries] == ["sc:1", "sc:3"]
    assert all(s["outcome"] == "full_success" for s in summaries)


def test_worker_entry_skipped_scenario_writes_no_telemetry(
    tmp_path: Path, fake_flight: list[dict[str, Any]]
) -> None:
    """Atlanan senaryo için telemetri/flight_result yazılmaz; ``cancel_dir=None`` hepsini koşar."""
    scenarios = [_scenario("safe1"), _scenario("safe2"), _scenario("safe3")]
    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    (cancel_dir / f"{_cancel_name('safe2')}.cancel").write_text("cancel\n", encoding="utf-8")
    telemetry_dir = tmp_path / "telemetry"
    telemetry_dir.mkdir()
    summaries = worker_entry(
        scenarios,
        "",
        {"name": "ap"},
        telemetry_dir=telemetry_dir,
        use_twin_commands=True,
        cruise_speedup=2.0,
        cancel_dir=cancel_dir,
    )
    assert [c["scenario_id"] for c in fake_flight] == ["safe1", "safe3"]
    assert [s["scenario_id"] for s in summaries] == ["safe1", "safe3"]
    assert all(c["use_twin_commands"] is True and c["cruise_speedup"] == 2.0 for c in fake_flight)
    assert sorted(p.name for p in telemetry_dir.iterdir()) == [
        "safe1.csv",
        "safe1.flight_result.json",
        "safe3.csv",
        "safe3.flight_result.json",
    ]
    # cancel_dir verilmezse eski davranış: işaret dizini yok sayılır, tüm senaryolar koşar.
    fake_flight.clear()
    all_summaries = worker_entry(scenarios, "", {"name": "ap"})
    assert [c["scenario_id"] for c in fake_flight] == ["safe1", "safe2", "safe3"]
    assert len(all_summaries) == 3


def test_worker_entry_telemetry_and_flight_result_names_use_safe_name(
    tmp_path: Path, fake_flight: list[dict[str, Any]]
) -> None:
    """H06: ``sc:1`` gibi kimlikler dosya adında ``safe_name`` (``sc_1``) olur; ADS oluşmaz."""
    scenarios = [_scenario("sc:1"), _scenario("sc:2")]
    telemetry_dir = tmp_path / "telemetry"
    telemetry_dir.mkdir()
    summaries = worker_entry(
        scenarios, "", {"name": "ap"}, telemetry_dir=telemetry_dir
    )
    assert [s["scenario_id"] for s in summaries] == ["sc:1", "sc:2"]
    assert [c["telemetry_path"].name for c in fake_flight] == ["sc_1.csv", "sc_2.csv"]
    assert sorted(p.name for p in telemetry_dir.iterdir()) == [
        "sc_1.csv",
        "sc_1.flight_result.json",
        "sc_2.csv",
        "sc_2.flight_result.json",
    ]
    assert all(":" not in p.name for p in telemetry_dir.iterdir())
    # Worker'ın aday listesi runner'ın yazdığı iki dosyayı da bulur.
    candidates = worker_mod._telemetry_candidates(telemetry_dir, "sc:1")
    assert sorted(p.name for p in candidates) == ["sc_1.csv", "sc_1.flight_result.json"]
    worker_mod._discard_telemetry(telemetry_dir, "sc:1")
    assert sorted(p.name for p in telemetry_dir.iterdir()) == [
        "sc_2.csv",
        "sc_2.flight_result.json",
    ]


def test_tier1_runner_sequential_forwards_cancel_dir(
    tmp_path: Path, fake_flight: list[dict[str, Any]]
) -> None:
    """``Tier1Runner(workers=1).run(cancel_dir=...)`` işaretli senaryoyu atlar."""
    scenarios = [_scenario("seq1"), _scenario("seq2"), _scenario("seq3")]
    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    (cancel_dir / f"{_cancel_name('seq2')}.cancel").write_text("cancel\n", encoding="utf-8")
    runner = Tier1Runner(workers=1)
    summaries = runner.run(scenarios, "", {"name": "ap"}, cancel_dir=cancel_dir)
    assert [c["scenario_id"] for c in fake_flight] == ["seq1", "seq3"]
    assert [s["scenario_id"] for s in summaries] == ["seq1", "seq3"]


class _FakeAsync:
    def __init__(self, result: Any) -> None:
        self._result = result

    def get(self, timeout: float | None = None) -> Any:
        return self._result


class _FakePool:
    """``apply_async`` çağrılarını kaydeden; işaretli senaryoları atlayan sahte havuz."""

    def __init__(self, cancel_dir: Path | None = None) -> None:
        self.calls: list[tuple[Any, tuple[Any, ...]]] = []
        self.terminated = 0
        self.joined = 0
        self.cancel_dir = cancel_dir

    def apply_async(self, func: Any, args: tuple[Any, ...] = ()) -> _FakeAsync:
        self.calls.append((func, args))
        chunk = args[0]
        out: list[dict[str, Any]] = []
        for scenario in chunk:
            if self.cancel_dir is not None and (
                self.cancel_dir / f"{_cancel_name(scenario['scenario_id'])}.cancel"
            ).exists():
                continue
            out.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "tier": "tier1",
                    "outcome": "full_success",
                    "max_g": 2.0,
                }
            )
        return _FakeAsync(out)

    def terminate(self) -> None:
        self.terminated += 1

    def join(self) -> None:
        self.joined += 1


def test_tier1_runner_pool_path_passes_cancel_dir_and_aircraft_def_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Havuz yolu: 7. ``cancel_dir``, 8. ``aircraft_def`` (None olabilir); args 8'li."""
    scenarios = [_scenario(f"pool{i}") for i in range(6)]
    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    (cancel_dir / f"{_cancel_name('pool4')}.cancel").write_text("cancel\n", encoding="utf-8")
    fake_pool = _FakePool(cancel_dir=cancel_dir)
    monkeypatch.setattr(runner_mod.multiprocessing, "Pool", lambda processes: fake_pool)
    runner = Tier1Runner(workers=2, batch_size=512, timeout_s=1.0)
    summaries = runner.run(scenarios, "f16.xml", {"name": "ap"}, cancel_dir=cancel_dir)
    assert [s["scenario_id"] for s in summaries] == [f"pool{i}" for i in (0, 1, 2, 3, 5)]
    # W12 D3: plan_batches artık self.workers'ı kullanır → 6 senaryo / 2 işçi = 2 dilim × 3.
    assert len(fake_pool.calls) == 2
    for func, args in fake_pool.calls:
        assert func is worker_entry
        assert len(args) == 8
        assert args[1] == "f16.xml" and args[2] == {"name": "ap"}
        assert args[6] == cancel_dir and args[7] is None
    assert fake_pool.terminated == 1 and fake_pool.joined == 1
    # cancel_dir verilmezse 7. argüman None olur ve tüm senaryolar döner.
    fake_pool.cancel_dir = None
    fake_pool.calls.clear()
    all_summaries = runner.run(scenarios, "f16.xml", {"name": "ap"})
    assert [s["scenario_id"] for s in all_summaries] == [f"pool{i}" for i in range(6)]
    assert all(
        len(args) == 8 and args[6] is None and args[7] is None
        for _func, args in fake_pool.calls
    )


def test_tier1_runner_forwards_aircraft_def_sequential_and_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_flight: list[dict[str, Any]]
) -> None:
    """``aircraft_def`` sıralı yolda run_flight'a, havuz yolunda 8. argümana geçer."""
    scenario = [_scenario("ad1")]
    aircraft_def = {"aircraft_id": "jet_test", "geometry": {"wingspan_m": 10.0}}
    # Sıralı yol: worker_entry → run_flight(aircraft_def=...)
    Tier1Runner(workers=1).run(scenario, "", {"name": "ap"}, aircraft_def=aircraft_def)
    assert fake_flight[-1]["aircraft_def"] == aircraft_def
    # Varsayılan: aircraft_def=None → run_flight'a None.
    Tier1Runner(workers=1).run(scenario, "", {"name": "ap"})
    assert fake_flight[-1]["aircraft_def"] is None
    # Havuz yolu: 8. konumsal argüman aircraft_def.
    fake_pool = _FakePool()
    monkeypatch.setattr(runner_mod.multiprocessing, "Pool", lambda processes: fake_pool)
    Tier1Runner(workers=2, batch_size=512, timeout_s=1.0).run(
        [_scenario(f"ad{i}") for i in range(6)], "", {"name": "ap"},
        aircraft_def=aircraft_def,
    )
    # W12 D3: 2 işçi → 2 dilim × 3 senaryo (plan_batches(workers=2)).
    assert len(fake_pool.calls) == 2
    assert all(args[7] == aircraft_def for _func, args in fake_pool.calls)
