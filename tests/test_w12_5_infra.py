"""W12.5 — sabit rota yakıtı, kopyasız senaryo ve koşu sağlamlığı testleri."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from orchestrator import run_guard, workers
from orchestrator.selection_w12 import collect_fuel_pairs, row_fuel_per_nm
from px4_twin import synthesis
from runner_jsbsim import runner as runner_module
from scenarios.mission import (
    MISSION_ROUTE_NM,
    _effective_scenario_key,
    gen_mission_scenarios,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------ sabit rota yakıtı


def _row(used: float, distance: float, route: float | None) -> dict[str, Any]:
    return {
        "scenario_id": "m1-000000",
        "outcome": "full_success",
        "fuel_used_kg": used,
        "distance_nm": distance,
        "fuel_per_nm_kg": used / distance,
        "fuel_route_kg": route,
    }


def test_flying_farther_is_not_an_improvement() -> None:
    """Yalnız daha uzağa uçan aday (kg/nm düşük, rota yakıtı aynı) kazanç göstermez."""
    pairs = collect_fuel_pairs([_row(273.0, 84.0, 270.0)], [_row(270.0, 80.0, 270.0)])
    assert pairs["n_fuel_pairs"] == 1, "sabit rotada ±%2 mesafe filtresi uygulanmaz"
    assert pairs["diffs"] == [0.0]


def test_mixed_rows_fall_back_to_one_common_measure() -> None:
    """Rota yakıtı tek tarafta varsa iki taraf da ham kg/nm ile kıyaslanır."""
    pairs = collect_fuel_pairs([_row(240.0, 80.0, 100.0)], [_row(240.0, 80.0, None)])
    assert pairs["diffs"] == [0.0]
    assert row_fuel_per_nm(_row(240.0, 80.0, 160.0)) == 160.0 / MISSION_ROUTE_NM
    assert row_fuel_per_nm(_row(240.0, 80.0, None)) == 3.0


def test_summarize_rows_route_first_fuel_median_and_raw_fallback() -> None:
    """``w12_loop.summarize_rows`` yakıt medyanı: rota yakıtı (``fuel_route_kg/80``) öncelikli, yoksa ham."""
    from orchestrator import w12_loop

    # Rota varsa: rota değerleri [3.0, 2.7, 2.8] → medyan 2.8; ham [3.25, 3.375, 3.0] → 3.25.
    with_route = w12_loop.summarize_rows([
        _row(273.0, 84.0, 240.0),
        _row(270.0, 80.0, 216.0),
        _row(240.0, 80.0, 224.0),
    ])
    assert with_route["fuel_per_nm_kg"] == pytest.approx(2.8)
    assert with_route["fuel_per_nm_kg"] != pytest.approx(3.25)
    # Rota yoksa ham ``fuel_per_nm_kg`` / ``fuel_used_kg / distance_nm`` medyanı.
    without_route = w12_loop.summarize_rows([
        _row(240.0, 80.0, None),
        _row(280.0, 80.0, None),
        _row(260.0, 80.0, None),
    ])
    assert without_route["fuel_per_nm_kg"] == pytest.approx(3.25)
    # Infra satırı medyana girmez; yalnız rota yakıtı olan satırlar da rota değerini kullanır.
    mixed_rows = [
        _row(273.0, 84.0, 240.0),
        {**_row(999.0, 1.0, 8.0), "infra_failure": True},
    ]
    assert w12_loop.summarize_rows(mixed_rows)["fuel_per_nm_kg"] == pytest.approx(3.0)


# ------------------------------------------------------------ senaryolar


@pytest.mark.parametrize("seed", [5201, 5015, 1500])
def test_confirm_pool_has_no_effective_duplicates(seed: int) -> None:
    pool = gen_mission_scenarios(250, seed=seed)
    assert len({_effective_scenario_key(item) for item in pool}) == 250
    assert [item["scenario_id"] for item in pool] == [
        f"m{seed}-{index:06d}" for index in range(250)
    ]
    assert pool == gen_mission_scenarios(250, seed=seed)


# ------------------------------------------------------------ uçuş havuzu


def _marker(xml: str, scenario: dict[str, Any]) -> Path:
    return Path(xml) / scenario["scenario_id"]


def _fake_entry(batch: list[dict[str, Any]], xml: str, *_args: Any, **_kw: Any) -> list[dict]:
    """``mode``: hang_once / die_once / hang (hep takılır) / ok."""
    for scenario in batch:
        mode, marker = scenario["mode"], _marker(xml, scenario)
        first = not marker.exists()
        marker.touch()
        if mode == "hang" or (mode == "hang_once" and first):
            time.sleep(60)
        if mode == "die_once" and first:
            os._exit(1)
    return [{"scenario_id": item["scenario_id"], "outcome": "full_success"} for item in batch]


def _run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, modes: list[str]) -> list[dict]:
    monkeypatch.setattr(runner_module, "worker_entry", _fake_entry)
    scenarios = [{"scenario_id": f"s{i}", "mode": mode} for i, mode in enumerate(modes)]
    runner = runner_module.Tier1Runner(workers=2, batch_size=2, timeout_s=6.0)
    return runner.run(scenarios, str(tmp_path), {})


@pytest.mark.parametrize("mode", ["hang_once", "die_once"])
def test_hung_or_killed_worker_loses_no_flight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    rows = _run(monkeypatch, tmp_path, [mode, "ok", "ok", "ok", "ok", "ok"])
    assert [row["outcome"] for row in rows] == ["full_success"] * 6


def test_permanently_hung_flight_drops_only_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rows = _run(monkeypatch, tmp_path, ["hang", "ok", "ok", "ok"])
    assert [bool(row.get("infra_failure")) for row in rows] == [True, False, False, False]


# ------------------------------------------------------------ otopilot ayarı


def _fake_flight(scenario: dict[str, Any], *_args: Any) -> dict[str, Any]:
    return _fake_entry([scenario], scenario["dir"])[0]


@pytest.mark.parametrize(
    ("mode", "failed"), [("hang_once", False), ("die_once", False), ("hang", True)]
)
def test_synthesis_survives_hung_or_killed_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str, failed: bool
) -> None:
    monkeypatch.setattr(synthesis, "_flight_task", _fake_flight)
    monkeypatch.setattr(synthesis, "FLIGHT_TIMEOUT_S", 5.0)
    cases = [
        ({"scenario_id": f"s{i}", "mode": m, "dir": str(tmp_path)}, {}, {})
        for i, m in enumerate([mode, "ok"])
    ]
    with synthesis._FlightRunner(2) as flights:
        rows = flights.run(cases)
        assert flights.infra_events >= 1
        assert flights.run(cases[1:])[0]["outcome"] == "full_success"
    assert bool(rows[0].get("infra_failure")) is failed
    assert rows[1]["outcome"] == "full_success"


def test_synthesis_cache_reuses_only_clean_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from orchestrator import w12_loop

    monkeypatch.setenv(run_guard.SYNTH_CACHE_ENV, str(tmp_path))
    calls: list[int] = []

    def fake(_ac: dict, _ap: dict, *, seed: int) -> dict[str, Any]:
        calls.append(seed)
        extra = {2: {"infra_events": 1}, 3: {"ok": False}}.get(seed, {})
        return {"ok": True, "autopilot_def": {"seed": seed}, **extra}

    monkeypatch.setattr(synthesis, "synthesize_autopilot", fake)
    for seed in (1, 1, 2, 2, 3, 3):
        assert w12_loop._raw_synthesis({"a": 1}, {}, seed)["autopilot_def"] == {"seed": seed}
    w12_loop._raw_synthesis({"a": 2}, {}, 1)
    assert calls == [1, 2, 2, 3, 3, 1]


# ------------------------------------------------------------ koşu koruması


def test_second_run_in_same_folder_is_rejected_and_lock_is_released(tmp_path: Path) -> None:
    from orchestrator.w12_loop import run_w12_generations

    code = (
        "import sys, time\n"
        "from orchestrator.run_guard import run_lock\n"
        "with run_lock(sys.argv[1]):\n"
        "    print('kilit', flush=True)\n"
        "    time.sleep(60)\n"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "kilit"
        with pytest.raises(run_guard.RunLockedError, match="başka bir koşu"):
            run_w12_generations(1, 1, out_root=tmp_path)
    finally:
        holder.kill()
        holder.wait()
    # Çöken süreç kilidi bırakır (Windows'ta süreç kısa gecikmeyle kapanabilir).
    deadline = time.monotonic() + 15.0
    while True:
        try:
            with run_guard.run_lock(tmp_path):
                break
        except run_guard.RunLockedError:
            assert time.monotonic() < deadline, "kilit bırakılmadı"
            time.sleep(0.2)


def test_unwritable_state_stops_the_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(run_guard, "atomic_write_json", lambda *_a: False)
    monkeypatch.setattr(run_guard.time, "sleep", lambda _s: None)
    with pytest.raises(run_guard.StateWriteError, match="yazılamadı"):
        run_guard.write_json_or_raise(tmp_path / "x.json", {})


def test_temporary_write_failure_is_retried(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real, answers = run_guard.atomic_write_json, iter([False, False])
    monkeypatch.setattr(run_guard.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        run_guard, "atomic_write_json", lambda p, d: next(answers, None) is None and real(p, d)
    )
    run_guard.write_json_or_raise(tmp_path / "x.json", {"a": 1})
    assert json.loads((tmp_path / "x.json").read_text(encoding="utf-8")) == {"a": 1}


# ------------------------------------------------------------ bellek


def test_worker_count_follows_free_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVO_WORKERS", raising=False)
    monkeypatch.setattr(workers.os, "cpu_count", lambda: 28)
    for free_mb, expected in ((100000.0, 24), (600.0, 4), (10.0, 1), (None, 24)):
        monkeypatch.setattr(workers, "available_memory_mb", lambda value=free_mb: value)
        assert workers.resolve_workers() == expected
    assert workers.resolve_workers(9) == 9


def test_available_memory_is_readable() -> None:
    value = workers.available_memory_mb()
    assert value is not None
    assert value > 0


def test_thread_cap_is_set_before_numpy_and_inherited() -> None:
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    code = "import orchestrator, os; print(os.environ['OPENBLAS_NUM_THREADS'])"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
        check=True,
    )
    assert out.stdout.strip() == "1"
