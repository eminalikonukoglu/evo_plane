"""W12.2 A5 — ``scripts/w12_2_autopilot_gate.py`` (ara kapı) birim testleri.

Gerçek sentez/uçuş YOK: saf toplama/passed fonksiyonları sahte uçuş özetleriyle,
CLI ise enjekte edilen sahte ``synthesize_fn`` / ``run_flights_fn`` /
``scenarios_fn`` / ``aircraft_definition_fn`` / ``base_autopilot_fn`` ile sınanır.
Kapsam:

* ``summarize_gate_seed`` / ``aggregate_autopilot_gate``: full/partial/failure,
  ``failure_reasons`` ayrışması, ``goaround_count`` (reason + summary
  ``go_around``), ``hard_landing_count``, ``crash_count``, ``max_g`` ve
  ``max_g_land`` istatistikleri;
* ``compose_autopilot_record`` + ``evaluate_overall_gate``: 5 AP × 40 uçuş
  ≥ 38 → passed; 1 AP 37 → failed; 4 AP < 5 → failed; sentez ``ok=False`` /
  ``autopilot_def`` yok → failed;
* ``parse_int_list``, ``fingerprint_definition`` (taban parmak izi cb3cd636aed54b5f),
  ``load_reused_autopilot`` / ``save_autopilot_def`` / ``extract_autopilot_def``;
* CLI ``--help``, kullanım hataları (çıkış 2), sahte uçuşlarla geçen/kalan kapı,
  JSON şeması, ``autopilots/seed_<S>.json`` kaydı ve ``--reuse-dir`` ile sentez
  atlama.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _path in (str(SCRIPTS_DIR), str(REPO_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import w12_2_autopilot_gate as gate

TOP_KEYS = {
    "schema",
    "generated_at",
    "aircraft",
    "base_fingerprint",
    "seeds",
    "gate_seeds",
    "count",
    "min_full",
    "min_autopilots",
    "workers",
    "reuse_dir",
    "passed",
    "reason",
    "passed_autopilots",
    "failed_autopilots",
    "total_autopilots",
    "autopilots",
    "elapsed_s",
}


def _summary(
    *,
    outcome: str = "full_success",
    reasons: list[str] | None = None,
    max_g: float = 2.0,
    max_g_land: float | None = 2.0,
    go_around: bool = False,
    crash_cause: str | None = None,
    td_error: float = 3.0,
) -> dict[str, Any]:
    return {
        "scenario_id": "m44-000000",
        "outcome": outcome,
        "failure_reasons": list(reasons or []),
        "max_g": max_g,
        "max_g_land": max_g_land,
        "go_around": go_around,
        "crash_cause": crash_cause,
        "td_speed_error_kt": td_error,
    }


def _full_summaries(count: int, *, n_fail: int = 0, reason: str = "hard_landing") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index in range(count):
        if index < n_fail:
            out.append(
                _summary(
                    outcome="failure",
                    reasons=[reason],
                    max_g_land=3.4 if reason == "hard_landing" else 2.2,
                )
            )
        else:
            out.append(_summary())
    return out


def _fake_record(
    seed: int,
    *,
    full_44: int = 20,
    full_145: int = 20,
    count: int = 20,
    synth_ok: bool = True,
    min_full: int = 38,
) -> dict[str, Any]:
    seed44 = gate.summarize_gate_seed(
        44, _full_summaries(count, n_fail=count - full_44), count
    )
    seed145 = gate.summarize_gate_seed(
        145, _full_summaries(count, n_fail=count - full_145), count
    )
    synthesis = {"ok": synth_ok, "method": "structured", "reasons": ["x"], "elapsed_s": 0.1}
    ap_def = {"name": f"ap-{seed}"} if synth_ok else None
    return gate.compose_autopilot_record(
        seed=seed,
        synthesis=synthesis,
        autopilot_def=ap_def,
        per_seed=[seed44, seed145],
        min_full=min_full,
        elapsed_s=1.0,
    )


# ------------------------------------------------------------------ saf toplama


def test_summarize_gate_seed_counts_goaround_hard_landing_and_max_g_land() -> None:
    summaries = [
        _summary(),
        _summary(outcome="failure", reasons=["hard_landing"], max_g=3.5, max_g_land=3.4),
        _summary(outcome="partial_success", reasons=["goaround_abort"], max_g_land=1.5),
        _summary(outcome="failure", reasons=["crash"], crash_cause="stall", max_g_land=None),
        _summary(outcome="failure", reasons=["no_touchdown_float"], max_g_land=None),
    ]
    block = gate.summarize_gate_seed(44, summaries, 5)
    assert block["seed"] == 44 and block["count"] == 5 and block["flights"] == 5
    assert block["full"] == 1 and block["partial"] == 1 and block["failure"] == 3
    assert block["full_rate"] == pytest.approx(0.2)
    assert block["failure_reasons"] == {
        "crash": 1,
        "goaround_abort": 1,
        "hard_landing": 1,
        "no_touchdown_float": 1,
    }
    assert block["goaround_count"] == 1
    assert block["hard_landing_count"] == 1
    assert block["crash_count"] == 1  # aynı uçuşta crash reason + crash_cause → tek sayım
    assert block["max_g"]["max"] == pytest.approx(3.5)
    assert block["max_g_land"]["n"] == 3
    assert block["max_g_land"]["max"] == pytest.approx(3.4)
    assert block["max_g_land"]["mean"] == pytest.approx((2.0 + 3.4 + 1.5) / 3, abs=1e-4)

    # summary go_around True (reason olmadan) da sayılır; ikisi birlikteyse tek uçuş = 1.
    go1 = gate.summarize_gate_seed(45, [_summary(outcome="full_success", go_around=True)], 1)
    assert go1["goaround_count"] == 1
    go2 = gate.summarize_gate_seed(
        46,
        [_summary(outcome="partial_success", reasons=["goaround_abort"], go_around=True)],
        1,
    )
    assert go2["goaround_count"] == 1
    # max_g_land yoksa istatistik None/n=0; uçuşlar yine sayılır.
    no_gl = gate.summarize_gate_seed(47, [_summary(max_g_land=None)], 1)
    assert no_gl["max_g_land"] == {"max": None, "mean": None, "n": 0}
    assert no_gl["full"] == 1


def test_aggregate_autopilot_gate_merges_seeds_and_threshold() -> None:
    s44 = gate.summarize_gate_seed(44, _full_summaries(20, n_fail=1), 20)  # 19/20
    s145 = gate.summarize_gate_seed(145, _full_summaries(20, n_fail=0), 20)  # 20/20
    block = gate.aggregate_autopilot_gate([s44, s145], min_full=38, elapsed_s=2.5)
    assert block["flights"] == 40 and block["full"] == 39
    assert block["partial"] == 0 and block["failure"] == 1
    assert block["full_rate"] == pytest.approx(39 / 40)
    assert block["passed"] is True and block["min_full"] == 38
    assert block["failure_reasons"] == {"hard_landing": 1}
    assert block["hard_landing_count"] == 1 and block["goaround_count"] == 0
    assert block["max_g_land"]["n"] == 40
    assert block["max_g_land"]["max"] == pytest.approx(3.4)
    assert block["elapsed_s"] == pytest.approx(2.5)
    assert len(block["per_seed"]) == 2
    # Eşik sınırı: 37/40 → failed; 38/40 → passed.
    s44_17 = gate.summarize_gate_seed(44, _full_summaries(20, n_fail=3), 20)
    fail = gate.aggregate_autopilot_gate([s44_17, s145], min_full=38)
    assert fail["full"] == 37 and fail["passed"] is False
    s44_18 = gate.summarize_gate_seed(44, _full_summaries(20, n_fail=2), 20)
    edge = gate.aggregate_autopilot_gate([s44_18, s145], min_full=38)
    assert edge["full"] == 38 and edge["passed"] is True
    # Go-around + hard_landing toplamları ve neden ayrışması.
    bad44 = gate.summarize_gate_seed(
        44,
        [
            _summary(outcome="partial_success", reasons=["goaround_abort"]),
            _summary(outcome="partial_success", reasons=["goaround_abort"], go_around=True),
            _summary(outcome="failure", reasons=["hard_landing"]),
            _summary(outcome="failure", reasons=["crash"]),
            *[_summary() for _ in range(16)],
        ],
        20,
    )
    bad145 = gate.summarize_gate_seed(
        145,
        [_summary(outcome="partial_success", reasons=["goaround_abort"])]
        + [_summary() for _ in range(19)],
        20,
    )
    merged = gate.aggregate_autopilot_gate([bad44, bad145], min_full=38)
    assert merged["full"] == 35 and merged["partial"] == 3 and merged["failure"] == 2
    assert merged["goaround_count"] == 3
    assert merged["hard_landing_count"] == 1 and merged["crash_count"] == 1
    assert merged["failure_reasons"] == {
        "crash": 1,
        "goaround_abort": 3,
        "hard_landing": 1,
    }
    assert merged["passed"] is False
    # Boş girdi: güvenli sıfırlar.
    empty = gate.aggregate_autopilot_gate([], min_full=38)
    assert empty["flights"] == 0 and empty["full"] == 0 and empty["passed"] is False
    assert empty["max_g_land"] == {"max": None, "mean": None, "n": 0}


def test_compose_and_overall_gate_five_autopilots_thresholds() -> None:
    # 5 AP × 40 uçuş ≥ 38 (hepsi 39/40 veya 40/40) → passed.
    records = [
        _fake_record(1040, full_44=19, full_145=20),
        _fake_record(1041, full_44=20, full_145=20),
        _fake_record(1042, full_44=18, full_145=20),
        _fake_record(1043, full_44=20, full_145=20),
        _fake_record(1044, full_44=20, full_145=19),
    ]
    for record in records:
        assert record["gate"]["passed"] is True
        assert record["gate"]["min_full"] == 38
        assert record["synthesis"]["seed"] == record["seed"]
    overall = gate.evaluate_overall_gate(records, min_autopilots=5)
    assert overall["passed"] is True
    assert overall["passed_autopilots"] == 5 and overall["failed_autopilots"] == 0
    assert "5 otopilot" in overall["reason"]

    # 1 AP 37/40 → failed, reason suçlu tohumu ve sayıyı gösterir.
    one_bad = [*records[:1], _fake_record(1041, full_44=17, full_145=20), *records[2:]]
    overall_bad = gate.evaluate_overall_gate(one_bad, min_autopilots=5)
    assert overall_bad["passed"] is False
    assert overall_bad["failed_autopilots"] == 1
    assert "1041" in overall_bad["reason"] and "37/40" in overall_bad["reason"]

    # 4 AP (hepsi 40/40) ama min_autopilots=5 → failed (yetersiz otopilot).
    four = records[:4]
    overall_four = gate.evaluate_overall_gate(four, min_autopilots=5)
    assert overall_four["passed"] is False
    assert "yetersiz otopilot" in overall_four["reason"]
    assert "4 < 5" in overall_four["reason"]

    # Sentez ok=False / autopilot_def yok → o tohum failed; kapı failed.
    failed_synth = _fake_record(1042, synth_ok=False)
    assert failed_synth["autopilot_def"] is None
    assert failed_synth["gate"]["passed"] is False
    assert failed_synth["gate"]["full"] == 0 and failed_synth["gate"]["flights"] == 0
    assert failed_synth["error"]
    with_failed = [records[0], records[1], failed_synth, records[3], records[4]]
    overall_failed = gate.evaluate_overall_gate(with_failed, min_autopilots=5)
    assert overall_failed["passed"] is False
    assert "1042" in overall_failed["reason"]
    # ok=True ama autopilot_def yok → yine failed.
    missing_ap = gate.compose_autopilot_record(
        seed=1040,
        synthesis={"ok": True, "method": "structured", "elapsed_s": 0.1},
        autopilot_def=None,
        per_seed=[],
        min_full=38,
        error="sentez autopilot_def üretmedi",
    )
    assert missing_ap["gate"]["passed"] is False and missing_ap["autopilot_def"] is None
    # Boş kayıt listesi → failed.
    assert gate.evaluate_overall_gate([], min_autopilots=5)["passed"] is False


def test_parse_int_list_validation() -> None:
    assert gate.parse_int_list("1040,1041,1042,1043,1044", name="seeds") == [
        1040, 1041, 1042, 1043, 1044
    ]
    assert gate.parse_int_list("44, 145", name="gate-seeds") == [44, 145]
    assert gate.parse_int_list("0", name="seeds") == [0]
    for text in ("", "  ", "44,", ",44", "44,,145", "x", "44,x", "-1", "44,44"):
        with pytest.raises(ValueError):
            gate.parse_int_list(text, name="seeds")


def test_fingerprint_definition_and_default_base_fingerprint() -> None:
    from airframe.definition import default_aircraft_definition

    base = default_aircraft_definition().to_dict()
    fp = gate.fingerprint_definition(base)
    assert fp.startswith("cb3cd636aed54b5f")
    # aircraft_id/generation parmak izini değiştirmez; geometri değiştirir.
    renamed = {**base, "aircraft_id": "baska", "generation": 9}
    assert gate.fingerprint_definition(renamed) == fp
    changed = json.loads(json.dumps(base))
    changed["geometry"]["wingspan_m"] = 10.5
    assert gate.fingerprint_definition(changed) != fp
    # orchestrator.w12_loop ile aynı algoritma.
    from orchestrator import w12_loop

    assert w12_loop.aircraft_fingerprint(base) == fp


# ------------------------------------------------------------------ reuse


def test_save_load_reused_autopilot_and_extract_variants(tmp_path: Path) -> None:
    ap = {"name": "w12-synth-1040", "gains": {"fw_pitch_vs_kp": 1.0}, "seed": 1040}
    saved = gate.save_autopilot_def(tmp_path / "ap" / "seed_1040.json", ap)
    assert saved.is_file()
    assert json.loads(saved.read_text(encoding="utf-8")) == ap
    loaded, error, source = gate.load_reused_autopilot(tmp_path / "ap", 1040)
    assert loaded == ap and error is None and source == saved
    # Sarmalayıcı {"autopilot_def": ...}
    wrap_dir = tmp_path / "wrap"
    wrap_dir.mkdir()
    (wrap_dir / "ap_1041.json").write_text(
        json.dumps({"autopilot_def": {"name": "wrapped"}}), encoding="utf-8"
    )
    loaded, error, _ = gate.load_reused_autopilot(wrap_dir, 1041)
    assert loaded == {"name": "wrapped"} and error is None
    # Kapı JSON'u (autopilots listesi) doğrudan reuse-dir'de.
    gate_dir = tmp_path / "gate"
    gate_dir.mkdir()
    (gate_dir / "w12_2_autopilot_gate.json").write_text(
        json.dumps(
            {
                "schema": gate.GATE_SCHEMA,
                "autopilots": [
                    {"seed": 1040, "autopilot_def": {"name": "from-gate-1040"}},
                    {"seed": 1041, "autopilot_def": None},
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded, error, _ = gate.load_reused_autopilot(gate_dir, 1040)
    assert loaded == {"name": "from-gate-1040"} and error is None
    # Eksik tohum / bozuk dosya / yanlış içerik → hata metni.
    loaded, error, source = gate.load_reused_autopilot(tmp_path / "empty_dir", 1040)
    assert loaded is None and source is None and "bulunamadı" in (error or "")
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    (bad_dir / "seed_1040.json").write_text("{bozuk", encoding="utf-8")
    (bad_dir / "seed_1041.json").write_text(json.dumps({"autopilot_def": None}), encoding="utf-8")
    loaded, error, _ = gate.load_reused_autopilot(bad_dir, 1040)
    assert loaded is None and "okunamadı" in (error or "")
    loaded, error, _ = gate.load_reused_autopilot(bad_dir, 1041)
    assert loaded is None and "autopilot_def yok" in (error or "")
    # extract_autopilot_def doğrudan.
    assert gate.extract_autopilot_def({"a": 1}, 1) == {"a": 1}
    assert gate.extract_autopilot_def([], 1) is None
    assert gate.extract_autopilot_def({"schema": "x", "seeds": [1]}, 1) is None


# ------------------------------------------------------------------ CLI / main (sahte)


def _fake_world(tmp_path: Path, *, full_for: dict[int, int] | None = None,
                fail_seed: int | None = None, synth_calls: list[int] | None = None,
                run_calls: list[dict[str, Any]] | None = None):
    base_def = {
        "aircraft_id": "fake_base",
        "generation": 0,
        "geometry": {"wingspan_m": 9.96},
        "mass": {"empty_kg": 6400.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 129000.0},
    }
    calls_s = synth_calls if synth_calls is not None else []
    calls_r = run_calls if run_calls is not None else []

    def fake_definition(name: str) -> dict[str, Any]:
        assert name == "example"
        return json.loads(json.dumps(base_def))

    def fake_base_ap() -> dict[str, Any]:
        return {"name": "default-base-ap"}

    def fake_synthesize(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        calls_s.append(int(seed))
        assert aircraft_def == base_def
        assert base_autopilot == {"name": "default-base-ap"}
        if fail_seed is not None and int(seed) == int(fail_seed):
            return {
                "ok": False,
                "autopilot_def": None,
                "method": None,
                "reasons": ["sentez basarisiz: marj"],
                "elapsed_s": 0.01,
            }
        return {
            "ok": True,
            "autopilot_def": {"name": f"ap-{seed}", "seed": int(seed)},
            "method": "structured",
            "margins": {
                "ok": True,
                "worst_gain_margin_db": 100.0,
                "worst_phase_margin_deg": 47.0,
                "gain_margin_min_db": 100.0,
                "phase_margin_min_deg": 47.0,
            },
            "reasons": [],
            "objective": {"selected": 112.4, "stage1": 112.4, "stage2": None},
            "stage1": {
                "tuning_scenario_seed": 1000 + (int(seed) % 1000),
                "tuning_pool": {"descent": ["m1040-000003"], "flare": ["m1040-000004"]},
                "segment_calls": 10,
                "objective": 112.4,
                "base_objective": 120.0,
            },
            "elapsed_s": 0.01,
            "trim_points": [1, 2, 3],
        }

    def fake_scenarios(count: int, *, seed: int) -> list[dict[str, Any]]:
        return [
            {"scenario_id": f"m{seed}-{index:06d}", "seed": int(seed)}
            for index in range(int(count))
        ]

    def fake_run_flights(
        scenarios: list[dict],
        aircraft_def: dict,
        *,
        workers: int | None = None,
        autopilot_def: dict | None = None,
    ) -> list[dict[str, Any]]:
        seed = int(scenarios[0]["seed"])
        calls_r.append(
            {
                "seed": seed,
                "count": len(scenarios),
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "aircraft_def": json.loads(json.dumps(aircraft_def)),
                "autopilot_def": json.loads(json.dumps(autopilot_def)),
                "workers": workers,
            }
        )
        ap_seed = int(str((autopilot_def or {}).get("seed", 0)))
        full = len(scenarios)
        n_fail = 0
        if full_for is not None and seed == 44:
            full = int(full_for.get(ap_seed, len(scenarios)))
            n_fail = len(scenarios) - full
        summaries = []
        for index, scenario in enumerate(scenarios):
            if index < n_fail:
                summaries.append(
                    _summary(
                        outcome="failure", reasons=["hard_landing"], max_g_land=3.3
                    )
                )
            else:
                summaries.append(_summary())
        return summaries

    return {
        "base_def": base_def,
        "synthesize_fn": fake_synthesize,
        "run_flights_fn": fake_run_flights,
        "scenarios_fn": fake_scenarios,
        "aircraft_definition_fn": fake_definition,
        "base_autopilot_fn": fake_base_ap,
    }


def test_cli_help_exits_zero_without_run(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        gate.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for token in (
        "--seeds",
        "--gate-seeds",
        "--count",
        "--min-full",
        "--aircraft",
        "--workers",
        "--json",
        "--min-autopilots",
        "--reuse-dir",
        "1040,1041,1042,1043,1044",
        "44,145",
        "w12_2_autopilot_gate.json",
    ):
        assert token in out, token


def test_cli_usage_validation_exits_2(tmp_path: Path) -> None:
    def forbid(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("uçuş/sentez başlatılmamalı")

    cases = [
        ["--seeds", "1040,x"],
        ["--seeds", ""],
        ["--gate-seeds", "44,44"],
        ["--gate-seeds", "44,-1"],
        ["--count", "0"],
        ["--min-full", "-1"],
        ["--min-autopilots", "0"],
        ["--workers", "0"],
        ["--bilinmeyen"],
    ]
    for extra in cases:
        with pytest.raises(SystemExit) as excinfo:
            gate.main(
                ["--json", str(tmp_path / "x.json"), *extra],
                synthesize_fn=forbid,
                run_flights_fn=forbid,
                scenarios_fn=forbid,
                aircraft_definition_fn=forbid,
                base_autopilot_fn=forbid,
            )
        assert excinfo.value.code == 2, extra
        assert not (tmp_path / "x.json").exists()
    # Var olmayan reuse-dir → 2 (SystemExit değil; stderr mesajı).
    rc = gate.main(
        ["--reuse-dir", str(tmp_path / "yok"), "--json", str(tmp_path / "x.json")],
        synthesize_fn=forbid,
        run_flights_fn=forbid,
        scenarios_fn=forbid,
        aircraft_definition_fn=lambda name: {"aircraft_id": "x"},
        base_autopilot_fn=forbid,
    )
    assert rc == 2 and not (tmp_path / "x.json").exists()


def test_cli_fake_world_passes_and_writes_json_and_saves_autopilots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    synth_calls: list[int] = []
    run_calls: list[dict[str, Any]] = []
    world = _fake_world(tmp_path, synth_calls=synth_calls, run_calls=run_calls)
    json_path = tmp_path / "out" / "w12_2_autopilot_gate.json"
    rc = gate.main(
        [
            "--seeds", "1040,1041,1042,1043,1044",
            "--gate-seeds", "44,145",
            "--count", "20",
            "--min-full", "38",
            "--workers", "2",
            "--json", str(json_path),
        ],
        **{key: world[key] for key in (
            "synthesize_fn", "run_flights_fn", "scenarios_fn",
            "aircraft_definition_fn", "base_autopilot_fn",
        )},
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "W12.2 ara kapı: GEÇTİ" in out
    assert "seed 1040" in out and "GEÇTİ" in out
    assert json_path.is_file()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert TOP_KEYS <= set(payload)
    assert payload["schema"] == "w12_2_autopilot_gate/1"
    assert payload["aircraft"] == "example"
    assert payload["seeds"] == [1040, 1041, 1042, 1043, 1044]
    assert payload["gate_seeds"] == [44, 145]
    assert payload["count"] == 20 and payload["min_full"] == 38
    assert payload["min_autopilots"] == 5
    assert payload["passed"] is True and payload["passed_autopilots"] == 5
    assert payload["failed_autopilots"] == 0 and payload["total_autopilots"] == 5
    assert payload["base_fingerprint"] == gate.fingerprint_definition(world["base_def"])
    assert payload["reuse_dir"] is None
    assert len(payload["autopilots"]) == 5
    for idx, seed in enumerate([1040, 1041, 1042, 1043, 1044]):
        record = payload["autopilots"][idx]
        assert record["seed"] == seed
        assert record["synthesis"]["ok"] is True
        assert record["synthesis"]["method"] == "structured"
        assert record["synthesis"]["margins"]["worst_phase_margin_deg"] == 47.0
        assert record["synthesis"]["stage1"]["tuning_pool"]["descent"] == ["m1040-000003"]
        assert record["autopilot_def"] == {"name": f"ap-{seed}", "seed": seed}
        block = record["gate"]
        assert block["passed"] is True and block["full"] == 40
        assert block["partial"] == 0 and block["failure"] == 0
        assert block["flights"] == 40 and block["min_full"] == 38
        assert block["full_rate"] == pytest.approx(1.0)
        assert [item["seed"] for item in block["per_seed"]] == [44, 145]
        assert all(item["full"] == 20 for item in block["per_seed"])
        # ap dosyası kaydedildi (reuse için).
        ap_file = tmp_path / "out" / "autopilots" / f"seed_{seed}.json"
        assert ap_file.is_file()
        assert json.loads(ap_file.read_text(encoding="utf-8")) == record["autopilot_def"]
    # Sentez 5 kez, uçuş 10 kez (5 AP × 2 gate tohumu); hep taban gövde + aynı AP.
    assert synth_calls == [1040, 1041, 1042, 1043, 1044]
    assert len(run_calls) == 10
    assert [call["seed"] for call in run_calls] == [44, 145] * 5
    for idx, call in enumerate(run_calls):
        seed = 1040 + idx // 2
        assert call["aircraft_def"] == world["base_def"]
        assert call["autopilot_def"] == {"name": f"ap-{seed}", "seed": seed}
        assert call["count"] == 20 and call["workers"] == 2
        assert call["scenario_ids"] == [f"m{call['seed']}-{i:06d}" for i in range(20)]


def test_cli_fake_world_fails_one_ap_37_full_and_bad_synthesis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    synth_calls: list[int] = []
    run_calls: list[dict[str, Any]] = []
    world = _fake_world(
        tmp_path, full_for={1041: 17}, synth_calls=synth_calls, run_calls=run_calls
    )
    json_path = tmp_path / "fail37.json"
    rc = gate.main(
        ["--workers", "2", "--json", str(json_path)],
        **{key: world[key] for key in (
            "synthesize_fn", "run_flights_fn", "scenarios_fn",
            "aircraft_definition_fn", "base_autopilot_fn",
        )},
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "KALDI" in out and "1041" in out
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["passed"] is False and payload["failed_autopilots"] == 1
    assert "1041" in payload["reason"]
    by_seed = {record["seed"]: record for record in payload["autopilots"]}
    bad = by_seed[1041]["gate"]
    assert bad["passed"] is False and bad["full"] == 37 and bad["flights"] == 40
    assert bad["hard_landing_count"] == 3
    assert bad["failure_reasons"] == {"hard_landing": 3}
    assert bad["max_g_land"]["max"] == pytest.approx(3.3)
    assert by_seed[1040]["gate"]["full"] == 40 and by_seed[1040]["gate"]["passed"] is True

    # Sentez ok=False (1042): o tohum için uçuş yok, kayıt failed, kapı KALDI.
    synth_calls2: list[int] = []
    run_calls2: list[dict[str, Any]] = []
    world2 = _fake_world(
        tmp_path, fail_seed=1042, synth_calls=synth_calls2, run_calls=run_calls2
    )
    json_path2 = tmp_path / "failsynth_out" / "failsynth.json"
    rc2 = gate.main(
        ["--workers", "2", "--json", str(json_path2)],
        **{key: world2[key] for key in (
            "synthesize_fn", "run_flights_fn", "scenarios_fn",
            "aircraft_definition_fn", "base_autopilot_fn",
        )},
    )
    out2 = capsys.readouterr().out
    assert rc2 == 1 and "SENTEZ BAŞARISIZ" in out2
    payload2 = json.loads(json_path2.read_text(encoding="utf-8"))
    assert payload2["passed"] is False
    by_seed2 = {record["seed"]: record for record in payload2["autopilots"]}
    failed = by_seed2[1042]
    assert failed["synthesis"]["ok"] is False and failed["autopilot_def"] is None
    assert failed["gate"]["passed"] is False and failed["gate"]["flights"] == 0
    assert "sentez basarisiz" in failed["error"]
    assert by_seed2[1040]["gate"]["passed"] is True
    assert synth_calls2 == [1040, 1041, 1042, 1043, 1044]
    assert [call["seed"] for call in run_calls2] == [44, 145] * 4
    assert not (tmp_path / "failsynth_out" / "autopilots" / "seed_1042.json").exists()
    assert (tmp_path / "failsynth_out" / "autopilots" / "seed_1040.json").is_file()

    # 4 tohum (hepsi 40/40) ama varsayılan --min-autopilots 5 → KALDI (yetersiz).
    synth_calls3: list[int] = []
    world3 = _fake_world(tmp_path, synth_calls=synth_calls3)
    json_path3 = tmp_path / "four.json"
    rc3 = gate.main(
        ["--seeds", "1040,1041,1042,1043", "--workers", "1", "--json", str(json_path3)],
        **{key: world3[key] for key in (
            "synthesize_fn", "run_flights_fn", "scenarios_fn",
            "aircraft_definition_fn", "base_autopilot_fn",
        )},
    )
    payload3 = json.loads(json_path3.read_text(encoding="utf-8"))
    assert rc3 == 1 and payload3["passed"] is False
    assert payload3["total_autopilots"] == 4 and payload3["passed_autopilots"] == 4
    assert "yetersiz otopilot" in payload3["reason"]


def test_cli_reuse_dir_skips_synthesis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reuse_dir = tmp_path / "saved"
    for seed in (1040, 1041, 1042, 1043, 1044):
        gate.save_autopilot_def(
            reuse_dir / f"seed_{seed}.json", {"name": f"reused-{seed}", "seed": seed}
        )

    def forbidden_synth(*args: Any, **kwargs: Any) -> dict:
        raise AssertionError("reuse-dir verilince sentez çağrılmamalı")

    run_calls: list[dict[str, Any]] = []
    world = _fake_world(tmp_path, run_calls=run_calls)
    json_path = tmp_path / "reuse.json"
    rc = gate.main(
        [
            "--reuse-dir", str(reuse_dir),
            "--workers", "2",
            "--json", str(json_path),
        ],
        synthesize_fn=forbidden_synth,
        run_flights_fn=world["run_flights_fn"],
        scenarios_fn=world["scenarios_fn"],
        aircraft_definition_fn=world["aircraft_definition_fn"],
        base_autopilot_fn=world["base_autopilot_fn"],
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "Reuse dizini" in captured.out and "autopilot_def reuse" in captured.out
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["passed"] is True and payload["reuse_dir"] == str(reuse_dir)
    for idx, seed in enumerate((1040, 1041, 1042, 1043, 1044)):
        record = payload["autopilots"][idx]
        assert record["synthesis"]["ok"] is True
        assert record["synthesis"]["method"] == "reused"
        assert record["autopilot_def"] == {"name": f"reused-{seed}", "seed": seed}
        assert record["gate"]["passed"] is True and record["gate"]["full"] == 40
    for idx, call in enumerate(run_calls):
        seed = 1040 + idx // 2
        assert call["autopilot_def"] == {"name": f"reused-{seed}", "seed": seed}

    # Eksik dosya → o tohum failed, kapı KALDI (sentez yine çağrılmaz).
    partial_dir = tmp_path / "partial"
    gate.save_autopilot_def(partial_dir / "seed_1040.json", {"name": "only-1040", "seed": 1040})
    json_path2 = tmp_path / "reuse_missing.json"
    rc2 = gate.main(
        [
            "--seeds", "1040,1041",
            "--min-autopilots", "2",
            "--reuse-dir", str(partial_dir),
            "--workers", "1",
            "--json", str(json_path2),
        ],
        synthesize_fn=forbidden_synth,
        run_flights_fn=world["run_flights_fn"],
        scenarios_fn=world["scenarios_fn"],
        aircraft_definition_fn=world["aircraft_definition_fn"],
        base_autopilot_fn=world["base_autopilot_fn"],
    )
    payload2 = json.loads(json_path2.read_text(encoding="utf-8"))
    assert rc2 == 1 and payload2["passed"] is False
    by_seed = {record["seed"]: record for record in payload2["autopilots"]}
    assert by_seed[1040]["gate"]["passed"] is True
    assert by_seed[1041]["gate"]["passed"] is False
    assert "bulunamadı" in by_seed[1041]["error"]
