"""W12 D1 — ``scripts/baseline_gate.py`` (KAPI 1 taban kapısı) birim testleri.

Simülasyon gerektirmeyen saf yardımcılar (tohum ayrıştırma, işçi hesabı, tohum
özeti, süreklilik karşılaştırması, CLI çıkış kodu / JSON yazımı) sahte uçuş
özetleriyle sınanır; gerçek JSBSim koşumu betiğin kendisiyle (KAPI 1) yapılır.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import baseline_gate as bg

# ------------------------------------------------------------------ saf yardımcılar


def test_parse_seeds() -> None:
    assert bg.parse_seeds("44,145") == [44, 145]
    assert bg.parse_seeds(" 7 ") == [7]
    assert bg.parse_seeds("0,1000") == [0, 1000]
    for bad in ("", "   ", "44,", ",44", "44,,145", "a,44", "-1", "44,44"):
        with pytest.raises(ValueError):
            bg.parse_seeds(bad)


def test_default_and_effective_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bg.os, "cpu_count", lambda: 28)
    assert bg.default_workers(40) == 24  # 28 − 4
    assert bg.default_workers(3) == 3  # uçuş sayısıyla kırpılır
    monkeypatch.setattr(bg.os, "cpu_count", lambda: 4)
    assert bg.default_workers(40) == 1  # max(1, 4−4)
    monkeypatch.setattr(bg.os, "cpu_count", lambda: None)
    assert bg.default_workers(40) == 1
    assert bg._effective_workers(None, 40) == 1
    monkeypatch.setattr(bg.os, "cpu_count", lambda: 28)
    assert bg._effective_workers(None, 40) == 24
    assert bg._effective_workers(5, 2) == 2
    with pytest.raises(ValueError):
        bg._effective_workers(0, 5)


def test_aircraft_definition_example_and_family() -> None:
    # W12 D1 KAPI 1 fallback: varsayılan "example" geçici olarak tek motor
    # (count=1, 76000 N — tek motorlu taban 39/40); donmuş sözleşme örneği
    # 2 motorlu example_two_engine alias'ı ile ölçülür.
    example = bg.aircraft_definition("example")
    assert example["aircraft_id"] == "jet_f16class_g000"
    assert example["engine"]["count"] == 1
    assert example["engine"]["max_thrust_n"] == pytest.approx(76000.0)
    assert "topology" not in example
    two_engine = bg.aircraft_definition("example_two_engine")
    assert two_engine["engine"]["count"] == 2
    assert two_engine["engine"]["max_thrust_n"] == pytest.approx(76000.0)
    assert bg.aircraft_definition("example2") == two_engine
    tandem = bg.aircraft_definition("tandem")
    assert tandem["aircraft_id"] == "jet_tandem_g000"
    assert "topology" in tandem
    with pytest.raises(ValueError, match="bilinmeyen --aircraft"):
        bg.aircraft_definition("olmayan_aile")


# ------------------------------------------------------------------ gate özeti


def _summary(
    sid: str,
    outcome: str,
    max_g: float = 2.0,
    reasons: list[str] | None = None,
    vc_kt: float | None = 180.0,
    infra: bool = False,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "scenario_id": sid,
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": list(reasons or []),
        "infra_failure": infra,
    }
    if vc_kt is not None:
        data["touchdown"] = {
            "agl_ft": 5.6,
            "sink_ms": 0.5,
            "vc_kt": vc_kt,
            "timestamp": 770.0,
        }
    return data


def test_summarize_seed_counts_rates_median_and_failures() -> None:
    summaries = [
        _summary("m44-000000", "full_success", 2.0, vc_kt=180.0),
        _summary("m44-000001", "full_success", 2.5, vc_kt=190.0),
        _summary("m44-000002", "partial_success", 2.2, ["no_touchdown_float"], vc_kt=None),
        _summary("m44-000003", "failure", 3.5, ["hard_landing"], vc_kt=205.0),
    ]
    out = bg.summarize_seed(44, summaries, 4)
    assert out["seed"] == 44 and out["count"] == 4 and len(out["flights"]) == 4
    assert out["full"] == 2 and out["partial"] == 1 and out["failure"] == 1
    assert out["full_rate"] == pytest.approx(0.5)
    assert out["outcomes"] == {"full_success": 2, "partial_success": 1, "failure": 1}
    assert out["failure_reasons"] == {"hard_landing": 1, "no_touchdown_float": 1}
    # Touchdown'u olan 3 uçuşun temas hızı medyanı: [180, 190, 205] → 190.
    assert out["touchdown_speed_kt_median"] == pytest.approx(190.0)
    assert out["touchdown_speed_kt_n"] == 3
    assert out["max_g"]["max"] == pytest.approx(3.5)
    assert out["max_g"]["mean"] == pytest.approx((2.0 + 2.5 + 2.2 + 3.5) / 4.0)
    assert [f["scenario_id"] for f in out["failures"]] == ["m44-000002", "m44-000003"]
    assert out["failures"][0]["outcome"] == "partial_success"
    assert out["flights"][3]["touchdown_vc_kt"] == pytest.approx(205.0)
    # Sıfır uçuş / boş özet güvenli (None median, max None).
    empty = bg.summarize_seed(1, [], 1)
    assert empty["full"] == 0 and empty["full_rate"] == 0.0
    assert empty["touchdown_speed_kt_median"] is None
    assert empty["max_g"] == {"max": None, "mean": None}


def test_aggregate_gate_threshold_and_exit_condition() -> None:
    seed44 = bg.summarize_seed(
        44,
        [
            _summary("a", "full_success"),
            _summary("b", "failure", 3.4, ["hard_landing"], vc_kt=None),
        ],
        2,
    )
    seed145 = bg.summarize_seed(
        145,
        [
            _summary("c", "full_success"),
            _summary("d", "partial_success", 2.1, ["no_touchdown_float"], vc_kt=None),
        ],
        2,
    )
    totals = bg.aggregate_gate([seed44, seed145], min_full=3)
    assert totals["flights"] == 4
    assert totals["full"] == 2 and totals["partial"] == 1 and totals["failure"] == 1
    assert totals["full_rate"] == pytest.approx(0.5)
    assert totals["min_full"] == 3
    assert totals["passed"] is False  # 2 < 3
    assert bg.aggregate_gate([seed44, seed145], min_full=2)["passed"] is True
    assert bg.aggregate_gate([seed44, seed145], min_full=4)["passed"] is False


def test_pairs_identical_except_cruise() -> None:
    from scenarios.mission import gen_mission_scenarios

    scenarios_a = gen_mission_scenarios(3, seed=44)
    scenarios_b = gen_mission_scenarios(3, seed=44, profile=bg.cruise_profile(449.0))
    assert bg.pairs_identical_except_cruise(scenarios_a, scenarios_b) is True
    # Farklı tohum → eşleşmez; ek alan farkı da yakalanır.
    other = gen_mission_scenarios(3, seed=145, profile=bg.cruise_profile(449.0))
    assert bg.pairs_identical_except_cruise(scenarios_a, other) is False
    assert bg.pairs_identical_except_cruise(scenarios_a, scenarios_b[:2]) is False
    mutated = [dict(item) for item in scenarios_b]
    mutated[0] = {**mutated[0], "mass_kg": mutated[0]["mass_kg"] + 1.0}
    assert bg.pairs_identical_except_cruise(scenarios_a, mutated) is False
    no_phases = [{k: v for k, v in item.items() if k != "phases"} for item in scenarios_a]
    assert bg.pairs_identical_except_cruise(no_phases, scenarios_b) is False


def test_evaluate_continuity_diff_definition_and_threshold() -> None:
    scenarios = [{"scenario_id": "m44-000000"}, {"scenario_id": "m44-000001"}]
    a = [_summary("m44-000000", "full_success"), _summary("m44-000001", "full_success")]
    # Aynı outcome/reason; yalnız touchdown zamanı farklı → fark sayılmaz.
    b_touchdown = [
        {**_summary("m44-000000", "full_success"),
         "touchdown": {"agl_ft": 5.7, "sink_ms": 0.6, "vc_kt": 181.0, "timestamp": 770.5}},
        _summary("m44-000001", "full_success"),
    ]
    result = bg.evaluate_continuity(scenarios, scenarios, a, b_touchdown)
    assert result["diff_count"] == 0
    assert result["diffs"] == []
    assert result["touchdown_different_count"] == 1
    assert result["passed"] is True
    assert result["full_450"] == 2 and result["full_449"] == 2

    # Bir uçuşta outcome farkı → diff 1, eşik 1 → geçer.
    b_one = [_summary("m44-000000", "failure", 3.4, ["hard_landing"], vc_kt=200.0),
             _summary("m44-000001", "full_success")]
    one = bg.evaluate_continuity(scenarios, scenarios, a, b_one, max_diff=1)
    assert one["diff_count"] == 1
    assert one["passed"] is True
    assert one["diffs"][0]["scenario_id"] == "m44-000000"
    assert one["diffs"][0]["a_450"]["outcome"] == "full_success"
    assert one["diffs"][0]["b_449"]["outcome"] == "failure"
    assert one["diffs"][0]["b_449"]["failure_reasons"] == ["hard_landing"]
    assert one["outcomes_450"]["full_success"] == 2
    assert one["outcomes_449"]["full_success"] == 1

    # Aynı outcome ama failure_reasons farklı → yine fark sayılır.
    b_reason = [_summary("m44-000000", "full_success"), _summary("m44-000001", "full_success")]
    a_reason = [_summary("m44-000000", "full_success"), _summary("m44-000001", "partial_success", reasons=["goaround_abort"], vc_kt=None)]
    reason = bg.evaluate_continuity(scenarios, scenarios, a_reason, b_reason)
    assert reason["diff_count"] == 1

    # İki uçuş farklı → eşik 1 ile kalır, max_diff=2 ile geçer.
    b_two = [_summary("m44-000000", "failure", 3.4, ["hard_landing"], vc_kt=None),
             _summary("m44-000001", "failure", 3.2, ["hard_landing"], vc_kt=None)]
    two = bg.evaluate_continuity(scenarios, scenarios, a, b_two, max_diff=1)
    assert two["diff_count"] == 2 and two["passed"] is False
    assert bg.evaluate_continuity(scenarios, scenarios, a, b_two, max_diff=2)["passed"] is True
    with pytest.raises(ValueError):
        bg.evaluate_continuity(scenarios, scenarios[:1], a, b_two)


# ------------------------------------------------------------------ CLI


def _fake_gate_payload(*, passed: bool, mode: str = "gate") -> dict[str, Any]:
    return {
        "mode": mode,
        "aircraft": "example",
        "aircraft_id": "jet_f16class_g000",
        "flights": 4,
        "full": 4 if passed else 1,
        "partial": 0,
        "failure": 0 if passed else 3,
        "full_rate": 1.0 if passed else 0.25,
        "min_full": 3,
        "passed": passed,
        "per_seed": [],
        "workers": 2,
        "elapsed_s": 0.01,
        "generated_at": "2026-12-23T00:00:00+00:00",
    }


def test_main_gate_writes_json_and_returns_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runner_jsbsim._lazy as lazy

    monkeypatch.setattr(lazy, "require_jsbsim", lambda: object())
    calls: list[dict[str, Any]] = []

    def fake_run_gate(seeds: Any, count: int, min_full: int, aircraft_name: str,
                      aircraft_def: dict[str, Any], *, workers: Any = None) -> dict[str, Any]:
        calls.append({"seeds": list(seeds), "count": count, "min_full": min_full,
                      "aircraft": aircraft_name, "workers": workers})
        return _fake_gate_payload(passed=True)

    monkeypatch.setattr(bg, "run_gate", fake_run_gate)
    out_path = tmp_path / "gate.json"
    rc = bg.main(
        ["--mode", "gate", "--seeds", "44,145", "--count", "2", "--min-full", "3",
         "--workers", "2", "--json", str(out_path)]
    )
    assert rc == 0
    assert out_path.is_file()
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["passed"] is True and payload["full"] == 4
    assert calls == [{"seeds": [44, 145], "count": 2, "min_full": 3,
                      "aircraft": "example", "workers": 2}]

    # Eşik altı: çıkış kodu 1 (sıfırdan farklı) ve JSON yine yazılır.
    monkeypatch.setattr(bg, "run_gate", lambda *a, **k: _fake_gate_payload(passed=False))
    out_fail = tmp_path / "gate_fail.json"
    rc_fail = bg.main(["--mode", "gate", "--json", str(out_fail)])
    assert rc_fail == 1
    assert json.loads(out_fail.read_text(encoding="utf-8"))["passed"] is False


def test_main_all_aggregates_modes_and_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runner_jsbsim._lazy as lazy

    monkeypatch.setattr(lazy, "require_jsbsim", lambda: object())
    monkeypatch.setattr(bg, "_print_summary", lambda mode, payload: None)
    results = {
        "gate": _fake_gate_payload(passed=True),
        "continuity": {"mode": "continuity", "passed": True, "elapsed_s": 0.0},
        "symmetry": {"mode": "symmetry", "passed": True, "elapsed_s": 0.0},
        "static-thrust": {"mode": "static-thrust", "passed": True, "elapsed_s": 0.0},
    }
    monkeypatch.setattr(bg, "run_gate", lambda *a, **k: results["gate"])
    monkeypatch.setattr(bg, "run_continuity", lambda *a, **k: results["continuity"])
    monkeypatch.setattr(bg, "run_symmetry", lambda *a, **k: results["symmetry"])
    monkeypatch.setattr(bg, "run_static_thrust", lambda *a, **k: results["static-thrust"])
    out_path = tmp_path / "all.json"
    rc = bg.main(["--mode", "all", "--seeds", "44", "--count", "1", "--min-full", "0",
                  "--json", str(out_path)])
    assert rc == 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["mode"] == "all"
    assert payload["passed"] is True
    assert set(payload["modes"]) == {"gate", "continuity", "symmetry", "static-thrust"}
    assert payload["seeds"] == [44] and payload["count"] == 1

    # Tek mod başarısızsa all çıkış kodu 1.
    results["symmetry"] = {"mode": "symmetry", "passed": False, "elapsed_s": 0.0}
    monkeypatch.setattr(bg, "run_symmetry", lambda *a, **k: results["symmetry"])
    rc_fail = bg.main(["--mode", "all", "--seeds", "44", "--count", "1", "--min-full", "0",
                       "--json", str(tmp_path / "all_fail.json")])
    assert rc_fail == 1


def test_main_usage_and_missing_dependency_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Geçersiz --count → argparse hatası (SystemExit 2).
    with pytest.raises(SystemExit) as excinfo:
        bg.main(["--mode", "gate", "--count", "0"])
    assert excinfo.value.code == 2
    # Bilinmeyen --aircraft → stderr'de Hata, çıkış 2.
    rc = bg.main(["--mode", "gate", "--aircraft", "olmayan", "--json", str(tmp_path / "x.json")])
    assert rc == 2
    assert "bilinmeyen --aircraft" in capsys.readouterr().err

    # jsbsim yok → ImportError → açık mesaj, çıkış 2.
    import runner_jsbsim._lazy as lazy

    def missing() -> Any:
        raise ImportError("jsbsim paketi kurulu değil")

    monkeypatch.setattr(lazy, "require_jsbsim", missing)
    rc_dep = bg.main(["--mode", "symmetry", "--json", str(tmp_path / "y.json")])
    assert rc_dep == 2
    assert "jsbsim" in capsys.readouterr().err
