"""W12 D3 A5 — evrim döngüsü (``orchestrator/w12_loop.py``, ``w12_cma.py``, ``workers.py``).

Sahte ``propose_airframe`` / ``screen_definition`` / ``synthesize_autopilot`` /
``run_generation`` enjeksiyonlarıyla (gerçek aerosandbox/JSBSim/sentez yok;
tamamı hızlıdır) sınananlar:

* aday akışı/sıra (16 = 8 CMA + 4 arşiv/elit + 4 LHS; tohum bantları; ortak
  sentez tohumu ``1000 + g``; uçuş ön elemesi ``prescreen_fn`` — ilk 4 senaryo,
  yeni finalist sırası; ``run_fn`` çağrı sözleşmesi — CRN ortak senaryolar, slim
  bayraklar),
* eleme yolları (``propose_failed`` / ``screen_failed`` / ``duplicate_fingerprint``
  + jitter / ``synth_failed`` / ``flight_error``; istisna → ``errors`` kaydı;
  gen 0 şampiyon uçuşu → ``stopped_reason="base_failed"``),
* seçim/onay (20 çiftte ``evaluate_promotion``; umut veren tanımı; en iyi seçim;
  250 → 500 kademesi; 250'de doğrudan promoted / held; ``held`` → şampiyon sabit;
  uçuş bütçesi 100/40/ön eleme ≤64/0-500-1000),
* katkı ayrıştırması (en iyi finalistte 4 blok; diğerlerinde yalnız combined),
* arşiv / CMA-ES güncellemesi / ``W12CmaEs`` sözleşmesi,
* determinizm, resume (kesintisizle aynı; terminal resume iş yapmaz; eksik/bozuk/
  yanlış sürüm hataları; state parametreleri argümanlara üstün; ``max_minutes`` →
  ``time_budget`` + resume),
* işçi çözümü (``resolve_workers`` / ``EVO_WORKERS``; ``resolve_synth_workers`` /
  ``W12_SYNTH_WORKERS`` ≤ 8),
* CLI (``--strategy`` varsayılanı w12; legacy yönlendirmesi; w12 dry-run; açık
  hatalar; ``status --root`` w12 özeti; ``--resume`` eksik state → çıkış 2),
* sürüm engeli (w12 report/state/events → ``w12-v1``; legacy rapor → ``w10-v1``;
  ``ensure_compatible_score_version("w10-v1", "w12-v1")`` → ``ValueError``).
"""

from __future__ import annotations

import copy
import json
import math
import os
import random
from pathlib import Path
from typing import Any

import pytest

from orchestrator import cli, w12_loop
from orchestrator import selection_w12 as w12_sel
from orchestrator.w12_cma import CMA_DIM, CMA_LAMBDA, CMA_MU, CMA_SIGMA0, W12CmaEs
from orchestrator.workers import EVO_WORKERS_ENV, resolve_workers

BASE_DEF: dict[str, Any] = {
    "aircraft_id": "jet_f16class_g000",
    "generation": 0,
    "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
    "geometry": {
        "wingspan_m": 9.96,
        "wing_area_m2": 27.87,
        "sweep_deg": 40.0,
        "tail_volume_ratio": 0.72,
        "cg_fraction": 0.31,
        "control_surface_scale": 1.0,
    },
    "mass": {"empty_kg": 6400.0, "mtow_kg": 12000.0},
}


# ------------------------------------------------------------------ sahte modüller


def fake_propose(parent: dict, *, genes: dict, max_step: float = 0.10) -> dict:
    """Genleri doğrudan tanıma yazan sahte öneri (parmak izi genlere bağlı)."""
    if genes["wingspan_m"] < 8.2:
        return {
            "ok": False,
            "aircraft_def": None,
            "predicted": {},
            "constraints": {},
            "reasons": ["kisit: cok kucuk kanat acikligi"],
        }
    out = copy.deepcopy(BASE_DEF)
    out["geometry"].update(
        {
            "wingspan_m": float(genes["wingspan_m"]),
            "wing_area_m2": float(genes["wing_area_m2"]),
            "sweep_deg": float(genes["sweep_deg"]),
            "tail_volume_ratio": float(genes["tail_volume_ratio"]),
            "cg_fraction": float(genes["cg_fraction"]),
            "control_surface_scale": float(genes["control_surface_scale"]),
        }
    )
    out["morph_genes"] = {
        "taper": float(genes["taper"]),
        "tip_twist_deg": float(genes["tip_twist_deg"]),
        "camber": float(genes["camber"]),
        "thickness": float(genes["thickness"]),
    }
    out["mass"]["empty_kg"] = 6400.0 + (float(genes["wingspan_m"]) - 9.96) * 100.0
    return {
        "ok": True,
        "aircraft_def": out,
        "predicted": {"fuel_per_nm_kg": 3.2 - 0.1 * float(genes["wingspan_m"])},
        "constraints": {"screen": {"ok": True}, "box_boundary": {"ok": True, "blocking": False}},
        "reasons": [],
        "timing_s": {"total_s": 0.0},
    }


def fake_screen(defn: dict) -> dict:
    sweep = float(defn["geometry"]["sweep_deg"])
    if sweep > 43.5:
        return {"ok": False, "reasons": ["ekran: supurme cok yuksek"], "summary": "fail"}
    return {"ok": True, "reasons": [], "summary": "ok"}


def fake_synthesize(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
    del base_autopilot
    camber = float(aircraft_def["morph_genes"]["camber"])
    if camber > 0.038:
        return {
            "ok": False,
            "autopilot_def": None,
            "method": "structured",
            "margins": {"ok": False},
            "trim_points": [],
            "reasons": ["marj gecmedi"],
            "objective": {"selected": None, "stage1": None},
            "elapsed_s": 0.0,
        }
    wingspan = float(aircraft_def["geometry"]["wingspan_m"])
    objective = 100.0 + abs(wingspan - 11.2) * 10.0 + (seed % 7) * 0.01
    return {
        "ok": True,
        "autopilot_def": {
            "name": f"w12-fake-{seed}",
            "generation": 1,
            "gains": {"fw_pitch_vs_kp": 1.0},
            "fake_seed": seed,
        },
        "method": "structured",
        "margins": {"ok": True, "worst_gain_margin_db": 100.0, "worst_phase_margin_deg": 80.0},
        "trim_points": [],
        "reasons": [],
        "stage1": {"segment_calls": 0},
        "stage2": {"selected": False},
        "objective": {"weights": {}, "stage1": objective, "stage2": None, "selected": objective},
        "elapsed_s": 0.0,
    }


PRESCREEN_SKIP = "skip"


def _prescreen_row(scenario: dict, **overrides: Any) -> dict:
    """Tek ön eleme satırı (varsayılan: tam başarı)."""
    row: dict[str, Any] = {
        "scenario_id": str(scenario["scenario_id"]),
        "outcome": "full_success",
        "failure_reasons": [],
    }
    row.update(overrides)
    row["scenario_id"] = str(scenario["scenario_id"])
    return row


def make_fake_prescreen(rules: Any = None, *, calls: list[dict[str, Any]] | None = None):
    """Sahte uçuş ön elemesi (gerçek JSBSim havuzu AÇILMAZ).

    ``rules(config, scenario, index)`` → satır alanları sözlüğü (varsayılan
    ``{"outcome": "full_success", "failure_reasons": []}`` üzerine eklenir; ör.
    ``{"outcome": "failure", "failure_reasons": ["crash"]}``), ``PRESCREEN_SKIP``
    (o aday × senaryo için satır üretilmez → eksik satır) ya da ``None`` /
    ``{}`` (varsayılan tam başarı). ``rules=None`` → tüm aday × senaryolar
    ``full_success``. ``calls`` verilirse her çağrının sözleşmesi kaydedilir.
    """

    def fake_prescreen(
        configs: Any, scenarios: Any, *, workers: int | None = None
    ) -> dict[str, list[dict]]:
        config_list = list(configs)
        scenario_list = list(scenarios)
        if calls is not None:
            calls.append(
                {
                    "candidate_ids": [str(c["candidate_id"]) for c in config_list],
                    "config_keys": [set(c.keys()) for c in config_list],
                    "aircraft_defs": [
                        copy.deepcopy(dict(c["aircraft_def"])) for c in config_list
                    ],
                    "autopilot_names": [
                        str((c.get("autopilot_def") or {}).get("name"))
                        for c in config_list
                    ],
                    "scenarios": [str(s["scenario_id"]) for s in scenario_list],
                    "scenario_seeds": [s.get("seed") for s in scenario_list],
                    "workers": workers,
                }
            )
        result: dict[str, list[dict]] = {}
        for config in config_list:
            rows: list[dict] = []
            for index, scenario in enumerate(scenario_list):
                spec = rules(config, scenario, index) if rules is not None else None
                if spec == PRESCREEN_SKIP:
                    continue
                row = _prescreen_row(scenario)
                if isinstance(spec, dict):
                    row.update(spec)
                    row["scenario_id"] = str(scenario["scenario_id"])
                rows.append(row)
            result[str(config["candidate_id"])] = rows
        return result

    return fake_prescreen


fake_prescreen = make_fake_prescreen()


def _rows_for(
    scenarios: list[dict],
    *,
    aircraft_def: dict,
    autopilot_def: dict,
    mode: str,
) -> list[dict]:
    rows: list[dict] = []
    wingspan = float(aircraft_def["geometry"]["wingspan_m"])
    is_synth = str(autopilot_def.get("name", "")).startswith("w12-fake")
    base_fuel = 3.2
    if mode == "ladder":
        gain_factor = 0.00625 if is_synth else 0.0
    elif mode == "bad":
        gain_factor = -0.05 if is_synth else 0.02  # aday daha kötü
    elif mode == "held250_confirm":
        gain_factor = -0.05 if is_synth else 0.0  # onay havuzunda aday anlamlı gerileme
    else:  # good
        af = 0.08 * max(0.0, min(1.0, (wingspan - 9.96) / (11.0 - 9.96)))
        gain_factor = af + (0.015 if is_synth else 0.0)
    for index, scenario in enumerate(scenarios):
        alter = 1.0 if index % 2 == 0 else -1.0
        if mode == "ladder":
            fuel = base_fuel * (1.0 - gain_factor) + (0.2 * alter if is_synth else 0.0)
        else:
            fuel = base_fuel * (1.0 - gain_factor)
        distance = 420.0
        rows.append(
            {
                "scenario_id": str(scenario["scenario_id"]),
                "tier": "tier1",
                "outcome": "full_success",
                "failure_reasons": [],
                "max_g": 2.0,
                "max_g_land": 2.0 + 0.01 * (index % 5),
                "fuel_used_kg": fuel * distance,
                "distance_nm": distance,
                "fuel_per_nm_kg": fuel,
                "td_speed_error_kt": 3.0 if is_synth else 5.0,
                "speed_track_rms_kt": 8.0 if is_synth else 10.0,
                "alt_track_rms_ft": 50.0,
                "sink_rate_ms": 1.0,
                "landing_distance_m": 500.0 + index,
                "control_saturation_frac": 0.02,
            }
        )
    return rows


def make_fake_run(mode: str, *, fail_predicate: Any = None):
    """Sahte ``run_generation``: satırları ``flight_summaries.json``'a yazar."""
    calls: list[dict[str, Any]] = []

    def fake_run(**kwargs: Any) -> dict:
        out_root = Path(kwargs["out_root"])
        parts = set(out_root.parts)
        generation = int(kwargs["generation"])
        call = {
            "out_root": str(out_root),
            "parts": sorted(parts),
            "seed": int(kwargs["seed"]),
            "count": int(kwargs["count"]),
            "generation": generation,
            "workers": kwargs.get("workers"),
            "scenarios": [str(item["scenario_id"]) for item in kwargs["scenarios"]],
            "twin": kwargs.get("use_twin_commands"),
            "telemetry": kwargs.get("write_telemetry"),
            "snapshot": kwargs.get("write_snapshot"),
            "screen": kwargs.get("screen"),
            "cruise_speedup": kwargs.get("cruise_speedup"),
            "complete_event": kwargs.get("complete_event"),
            "failed_event": kwargs.get("failed_event"),
            "error_label": kwargs.get("error_label"),
            "aircraft_id": kwargs["aircraft_def"].get("aircraft_id"),
            "autopilot_name": kwargs["autopilot_def"].get("name"),
            "aircraft_def": copy.deepcopy(kwargs["aircraft_def"]),
            "autopilot_def": copy.deepcopy(kwargs["autopilot_def"]),
        }
        calls.append(call)
        if fail_predicate is not None and fail_predicate(call):
            raise RuntimeError("sahte run patladi")
        run_name = "gen0_run" if generation == 0 else f"gen{generation}_run"
        run_dir = out_root / "artifacts" / run_name
        run_dir.mkdir(parents=True, exist_ok=True)
        row_mode = mode
        if mode == "held250" and "confirm" in parts:
            row_mode = "held250_confirm"
        rows = _rows_for(
            list(kwargs["scenarios"]),
            aircraft_def=kwargs["aircraft_def"],
            autopilot_def=kwargs["autopilot_def"],
            mode=row_mode,
        )
        (run_dir / "flight_summaries.json").write_text(json.dumps(rows), encoding="utf-8")
        return {
            "generation": generation,
            "count": len(rows),
            "seed": int(kwargs["seed"]),
            "workers": kwargs.get("workers"),
            "success_rate": 1.0,
            "wall_s": 0.001,
            "run_dir": str(run_dir),
        }

    return fake_run, calls


def run_fake(root: Path, **kwargs: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Sahte fonksiyonlarla ``run_w12_generations`` koşar; (rapor, run_fn çağrıları)."""
    mode = kwargs.pop("mode", "good")
    fail_predicate = kwargs.pop("fail_predicate", None)
    fake_run, calls = make_fake_run(mode, fail_predicate=fail_predicate)
    report = w12_loop.run_w12_generations(
        out_root=root,
        propose_fn=kwargs.pop("propose_fn", fake_propose),
        screen_fn=kwargs.pop("screen_fn", fake_screen),
        synthesize_fn=kwargs.pop("synthesize_fn", fake_synthesize),
        run_fn=fake_run,
        # Varsayılan sahte ön eleme ŞART: verilmezse döngü gerçek JSBSim
        # havuzunu (_prescreen_candidates → worker_entry) açar.
        prescreen_fn=kwargs.pop("prescreen_fn", fake_prescreen),
        workers=kwargs.pop("workers", 2),
        synth_workers=kwargs.pop("synth_workers", 1),
        **kwargs,
    )
    return report, calls


def strip_timing(payload: Any) -> Any:
    """Süre alanları (``*_s``) + ``resumed``/yol alanları hariç karşılaştırma kopyası."""
    if isinstance(payload, dict):
        return {
            key: strip_timing(value)
            for key, value in payload.items()
            if not (
                key.endswith("_s")
                or key
                in (
                    "resumed",
                    "elapsed_s",
                    "time_utc",
                    "state_path",
                    "report_path",
                    "events_path",
                    "run_dir",
                )
            )
        }
    if isinstance(payload, list):
        return [strip_timing(item) for item in payload]
    return payload


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _events(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in Path(report["events_path"]).read_text(encoding="utf-8").splitlines()
    ]


def _call_kind(call: dict[str, Any]) -> str:
    parts = call["parts"]
    if "confirm" in parts:
        return "confirm_candidate" if "candidate" in parts else "confirm_champion"
    if "attribution" in parts:
        return "attribution_airframe_only" if "airframe_only" in parts else "attribution_autopilot_only"
    if "champion" in parts:
        return "eval_champion"
    if "w12" in parts and any(p.startswith("g0") and "-c" in p for p in parts):
        return "eval_finalist"
    return "other"


# ------------------------------------------------------------------ 1) akış ve sözleşmeler


def test_constants_seed_bands_and_helpers() -> None:
    assert w12_loop.CANDIDATES_PER_GENERATION == 16
    assert w12_loop.CMA_CANDIDATES == 8
    assert w12_loop.ARCHIVE_CANDIDATES == 4
    assert w12_loop.DIVERSITY_CANDIDATES == 4
    assert w12_loop.FINALISTS == 4
    assert w12_loop.ARCHIVE_MAX == 24
    assert w12_loop.W12_MAX_GENERATIONS == 67
    assert w12_loop.MAX_STEP == 0.10
    assert w12_loop.W12_SYNTH_SEED_BASE == 1000
    assert w12_loop.W12_SYNTH_SEED_MIN == 1000 and w12_loop.W12_SYNTH_SEED_MAX == 1299
    assert w12_loop.PRESCREEN_SCENARIOS == 4
    assert w12_loop.PRESCREEN_TASK_TIMEOUT_S == 180.0
    assert w12_loop.W12_EVAL_SEED_BASE == 1500
    assert w12_loop.W12_CONFIRM_SEED_BASE == 5000
    assert len(w12_loop.W12_GENE_KEYS) == 10 == CMA_DIM
    # Değerli tohum bantları: ORTAK sentez tohumu 1000+g (KAPI 3 düzeltmesi: nesil
    # içi TÜM adaylar aynı ayar havuzu → 16 aday aynı tohum); eval 1500+g; onay
    # 5000+15g (+7).
    for generation in range(w12_loop.W12_MAX_GENERATIONS):
        assert 1000 <= w12_loop.eval_seed_for(generation) <= 1999
        seeds = [w12_loop.synth_seed_for(generation, j) for j in range(16)]
        assert seeds == [1000 + generation] * 16
        assert len(set(seeds)) == 1
        assert all(1000 <= seed <= 1299 for seed in seeds)
        assert 5000 <= w12_loop.confirm_seed_for(generation) <= 5999
        assert 5000 <= w12_loop.confirm_seed2_for(generation) <= 5999
        assert w12_loop.confirm_seed2_for(generation) == w12_loop.confirm_seed_for(generation) + 7
    with pytest.raises(ValueError, match="onay tohumu bandı"):
        w12_loop.confirm_seed_for(67)
    # Ortak sentez tohumu: 1000 + g; aday indeksi (j) sonucu DEĞİŞTİRMEZ.
    assert w12_loop.synth_seed_for(0, 0) == 1000
    assert w12_loop.synth_seed_for(0, 1) == 1000
    assert w12_loop.synth_seed_for(0, 15) == 1000
    assert w12_loop.synth_seed_for(1, 0) == 1001
    assert w12_loop.synth_seed_for(5, 9) == 1005 == w12_loop.synth_seed_for(5)
    assert w12_loop.synth_seed_for(66, 15) == 1066
    assert all(w12_loop.synth_seed_for(g, 3) == 1000 + g for g in range(67))
    with pytest.raises(ValueError, match="sentez tohumu"):
        w12_loop.synth_seed_for(300, 0)
    assert w12_loop.eval_seed_for(0) == 1500 and w12_loop.eval_seed_for(5) == 1505
    assert w12_loop.confirm_seed_for(0) == 5000 and w12_loop.confirm_seed_for(1) == 5015
    # derive_seed deterministik ve süreç bağımsız (sha256); farklı girdi → farklı tohum.
    assert w12_loop.derive_seed(43, 0, "cma") == w12_loop.derive_seed(43, 0, "cma")
    assert w12_loop.derive_seed(43, 0, "cma") != w12_loop.derive_seed(43, 1, "cma")
    assert w12_loop.derive_seed(43, 0, "cma") != w12_loop.derive_seed(43, 0, "elite")
    # encode/decode turu ve kırpım: sınır içi genler birebir, x → decode → encode aynı.
    genes = w12_loop.genes_from_definition(BASE_DEF)
    x = w12_loop.encode_genes(genes)
    assert len(x) == 10 and all(0.0 <= value <= 1.0 for value in x)
    decoded = w12_loop.decode_x(x)
    assert set(decoded) == set(w12_loop.W12_GENE_KEYS)
    assert w12_loop.encode_genes(decoded) == pytest.approx(x, abs=1e-12)
    for key in w12_loop.W12_GENE_KEYS:
        low, high = w12_loop.W12_GENE_BOUNDS[key]
        assert low - 1e-9 <= decoded[key] <= high + 1e-9
    in_box = {key: 0.5 * (low + high) for key, (low, high) in w12_loop.W12_GENE_BOUNDS.items()}
    assert w12_loop.decode_x(w12_loop.encode_genes(in_box)) == pytest.approx(in_box, abs=1e-9)
    assert all(0.0 <= value <= 1.0 for value in w12_loop.encode_genes({k: 1e6 for k in w12_loop.W12_GENE_KEYS}))
    clipped = w12_loop.decode_x([2.0] * 10)
    assert clipped["wingspan_m"] == pytest.approx(w12_loop.W12_GENE_BOUNDS["wingspan_m"][1])
    with pytest.raises(ValueError):
        w12_loop.decode_x([0.5] * 9)
    with pytest.raises(ValueError):
        w12_loop.encode_genes({})
    # Parmak izi: aircraft_id/generation hariç kanonik; metadata değişimi farkı yok.
    fp1 = w12_loop.aircraft_fingerprint(BASE_DEF)
    renamed = {**copy.deepcopy(BASE_DEF), "aircraft_id": "baska", "generation": 9}
    assert w12_loop.aircraft_fingerprint(renamed) == fp1
    changed = copy.deepcopy(BASE_DEF)
    changed["geometry"]["wingspan_m"] = 10.5
    assert w12_loop.aircraft_fingerprint(changed) != fp1
    # summarize_rows: sayaçlar, medyanlar, p90 (2. en yüksek), infra_failure dışarıda.
    rows = _rows_for([{"scenario_id": f"s{i}"} for i in range(4)], aircraft_def=BASE_DEF,
                     autopilot_def={"name": "w12-fake-0"}, mode="good")
    rows[0]["outcome"] = "partial_success"
    rows[1]["outcome"] = "failure"
    rows[2]["infra_failure"] = True
    rows[3]["max_g_land"] = 2.5
    summary = w12_loop.summarize_rows(rows)
    assert summary["n_flights"] == 3
    assert summary["full"] == 1 and summary["partial"] == 1 and summary["failure"] == 1
    assert summary["full_rate"] == pytest.approx(1 / 3)
    assert summary["td_speed_error_abs_median_kt"] == pytest.approx(3.0)
    assert summary["max_g_land_p90"] is not None
    assert set(summary) == {
        "n_flights", "full", "partial", "failure", "full_rate", "fuel_per_nm_kg",
        "td_speed_error_abs_median_kt", "max_g_land_p90",
    }


def test_two_generation_flow_report_state_events(tmp_path: Path) -> None:
    report, _calls = run_fake(
        tmp_path / "flow", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2,
    )
    assert report["strategy"] == "w12" and report["score_version"] == "w12-v1"
    assert report["schema"] == "w12_report/1"
    assert report["n_planned"] == 2 and report["completed"] == 2 and report["failed"] == 0
    assert report["next_generation"] == 2 and report["resumed"] is False
    assert report["stopped_reason"] == "completed" and report["errors"] == []
    assert report["params"] == {
        "n_generations": 2, "count": 20, "base_seed": 43, "max_minutes": 0.0,
        "layout": "conventional", "cruise_speedup": 1.0,
    }
    assert report["distinct_airframes_flown"] == 9
    assert isinstance(report["distinct_airframe_fingerprints"], list)
    assert len(report["distinct_airframe_fingerprints"]) == 9
    assert len(set(report["distinct_airframe_fingerprints"])) == 9
    assert report["safety_finalists"] == {"total": 8, "passed": 8}
    assert report["safety_pass_rate"] == pytest.approx(1.0)
    # Bütçe (KAPI 3 düzeltmesi: ön eleme dâhil): taban 200 + atıf 80 + onay 1500 +
    # ön eleme 120 (gen0 14×4=56, gen1 16×4=64) = 1900.
    assert report["flights_total"] == 1900
    assert report["flight_budget"] == 1900
    assert report["flight_budget_breakdown"] == {
        "base": 200, "attribution": 80, "confirm": 1500, "prescreen": 120,
    }
    assert report["flights_total"] == sum(gen["flights"] for gen in report["generations"])
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())
    assert report["flight_budget"] >= report["flights_total"]
    assert "sabit aksiyon tablosu" in report["actions_info"]
    assert report["actions_coverage"]["used_for_direction"] is False
    assert "conventional" in report["niches"]
    nickname = report["niches"]["conventional"]
    assert nickname["champion"]["fingerprint"] == report["champion"]["fingerprint"]
    assert nickname["generations"] == [0, 1]
    assert len(nickname["archive"]) == len(report["archive"])
    # Şampiyon: gen 0'da terfi etti (c07), gen 1'de held → şampiyon sabit.
    champion = report["champion"]
    assert champion["generation"] == 0 and champion["origin"] == "candidate"
    assert champion["promoted"] is True
    assert "aircraft_def" in champion and "autopilot_def" in champion
    assert champion["candidate_id"] == "g000-c07"
    assert champion["confirm"]["decision"] == "promoted"
    assert [h["event"] for h in report["champion_history"]] == ["initial", "promoted", "held"]
    assert report["champion"]["promotion_history"]
    assert report["champion"]["promotion_history"][0]["score_version"] == "w12-v1"
    assert report["champion"]["promotion_history"][0]["decision"] == "promoted"
    assert [h["generation"] for h in report["champion_history"]] == [0, 0, 1]
    assert report["archive"] and len(report["archive"]) <= w12_loop.ARCHIVE_MAX

    # Her nesil kaydı.
    for generation, record in enumerate(report["generations"]):
        assert record["generation"] == generation and record["status"] == "ok"
        assert record["score_version"] == "w12-v1" and record["strategy"] == "w12"
        assert record["eval_seed"] == 1500 + generation
        counts = record["counts"]
        assert counts["sampled"] == 16 and counts["cma"] == 8
        assert counts["archive"] == 4 and counts["diversity"] == 4
        assert counts["synthesized_ok"] + counts["synth_failed"] + counts["propose_failed"] \
            + counts["screen_failed"] + counts["duplicate_fingerprint"] == 16
        assert counts["prescreened"] == counts["synthesized_ok"]
        assert counts["finalists"] <= 4 and counts["finalists"] >= 1
        assert counts["not_in_top4"] == counts["synthesized_ok"] - counts["finalists"]
        assert len(record["candidates"]) == 16
        candidates = record["candidates"]
        assert [c["candidate_id"] for c in candidates] == [f"g{generation:03d}-c{i:02d}" for i in range(16)]
        assert [c["source"] for c in candidates] == ["cma"] * 8 + ["archive"] * 4 + ["diversity"] * 4
        # ORTAK sentez tohumu (KAPI 3 düzeltmesi): nesil içi TÜM adaylar 1000+g.
        seeds = [c["synth_seed"] for c in candidates]
        assert seeds == [1000 + generation] * 16
        assert all(
            c["synthesis"] is None or c["synthesis"]["seed"] == 1000 + generation
            for c in candidates
        )
        finalist_ids = record["finalist_ids"]
        by_id = {c["candidate_id"]: c for c in candidates}
        finalists = [by_id[cid] for cid in finalist_ids]  # finalist sırasıyla (sıra kuralı)
        assert len(finalists) == counts["finalists"] == 4
        assert all(c["is_finalist"] and c["flown"] and c["stage"] == "flown" for c in finalists)
        assert all(c["screening"] is not None and c["eval_rows_summary"] is not None for c in finalists)
        # Ön eleme: sentez-ok her aday ilişkili 4 senaryoda full; finalist sırası
        # _prescreen_sort_key (all-full → objective_selected asc, index asc).
        prescreened = [c for c in candidates if c["prescreen"] is not None]
        assert [c["candidate_id"] for c in prescreened] == [
            c["candidate_id"] for c in candidates
            if c["synthesis"] is not None and c["synthesis"]["ok"]
        ]
        expected_order = sorted(prescreened, key=w12_loop._prescreen_sort_key)
        assert finalist_ids == [c["candidate_id"] for c in expected_order[:4]]
        ps_ids = [f"m{1500 + generation}-{i:06d}" for i in range(4)]
        for c in candidates:
            ps = c["prescreen"]
            if c["synthesis"] is not None and c["synthesis"]["ok"]:
                assert set(ps) == {
                    "flights", "full", "partial", "failure", "crash_count",
                    "hard_landing_count", "full_rate", "scenario_ids",
                    "scenarios_expected", "error",
                }
                assert ps == {
                    "flights": 4, "full": 4, "partial": 0, "failure": 0, "crash_count": 0,
                    "hard_landing_count": 0, "full_rate": 1.0, "scenario_ids": ps_ids,
                    "scenarios_expected": 4, "error": None,
                }
            else:
                assert ps is None  # sentez-ok olmayan aday ön elemeye girmez
        assert record["prescreen"] == {
            "candidates": counts["synthesized_ok"],
            "scenarios": 4,
            "scenario_ids": ps_ids,
            "flights": counts["synthesized_ok"] * 4,
            "full": counts["synthesized_ok"] * 4,
            "budget": counts["synthesized_ok"] * 4,
        }
        assert record["timings"]["prescreen_s"] >= 0.0
        for c in candidates:
            if c["candidate_id"] not in finalist_ids and c["stage"] == "not_in_top4":
                assert finalists[0]["synthesis"]["objective_selected"] <= c["synthesis"]["objective_selected"] + 1e-9
                assert not c["is_finalist"] and not c["flown"]
        # Attribution: her finalistte combined+champion; yalnız en iyide 4 blok.
        attribution = record["attribution"]
        assert attribution is not None and attribution["candidate_id"] in finalist_ids
        for name in ("combined", "champion", "airframe_only", "autopilot_only"):
            assert isinstance(attribution[name], dict), name
            assert attribution[name]["n_flights"] == 20
        best_candidate = next(c for c in finalists if c["candidate_id"] == attribution["candidate_id"])
        assert best_candidate["attribution"] == attribution
        for c in finalists:
            if c["candidate_id"] == attribution["candidate_id"]:
                continue
            assert c["attribution"]["combined"]["n_flights"] == 20
            assert c["attribution"]["airframe_only"] is None
            assert c["attribution"]["autopilot_only"] is None
            assert c["attribution"]["champion"] is None
        assert record["cma_after"]["generation"] == generation + 1
        assert len(record["cma_after"]["mean"]) == 10
        assert record["cma_after"]["update"] is not None
        assert record["score_version"] == "w12-v1" and record["strategy"] == "w12"
        # Bütçe: taban 100, atıf 40, ön eleme n_ok×4; onay gen0'da 250→promoted (500),
        # gen1'de 250→500→held (1000).
    gen0, gen1 = report["generations"]
    # Gen0'da 14 sentez-ok (2 ekran reddi: g000-c08, g000-c11 — sweep > 43,5) → ön eleme 56;
    # gen1'de 16 sentez-ok → ön eleme 64.
    assert gen0["counts"]["synthesized_ok"] == 14 and gen0["counts"]["screen_failed"] == 2
    assert gen1["counts"]["synthesized_ok"] == 16 and gen1["counts"]["screen_failed"] == 0
    assert gen0["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    assert gen1["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 1000, "prescreen": 64,
    }
    assert gen0["flights"] == 696 and gen1["flights"] == 1204
    assert gen0["flight_budget"] == 696 and gen1["flight_budget"] == 1204
    assert gen0["flights"] == sum(gen0["flight_budget_breakdown"].values())
    assert gen1["flights"] == sum(gen1["flight_budget_breakdown"].values())
    assert gen0["promoted"] is True and gen1["promoted"] is False
    assert gen0["confirmation"]["decision"] == "promoted"
    assert [pool["stage"] for pool in gen0["confirmation"]["pools"]] == ["confirm250"]
    assert gen1["confirmation"]["decision"] == "held"
    assert gen1["confirmation"]["raw_decision"] == "held"
    assert [pool["stage"] for pool in gen1["confirmation"]["pools"]] == ["confirm250", "confirm500"]

    # State / rapor / olay dosyaları.
    state_path = Path(report["state_path"])
    report_path = Path(report["report_path"])
    events_path = Path(report["events_path"])
    assert state_path.is_file() and report_path.is_file() and events_path.is_file()
    assert state_path.name == "w12_state.json"
    assert report_path.name == "w12_report.json"
    assert events_path.name == "w12_events.jsonl"
    state = _read_json(state_path)
    on_disk = _read_json(report_path)
    assert on_disk["score_version"] == "w12-v1" and on_disk["strategy"] == "w12"
    for key in (
        "schema", "schema_version", "strategy", "score_version", "params", "next_generation",
        "cma", "archive", "champion", "champion_history", "generations", "errors",
        "flights_total", "flight_budget", "flight_budget_breakdown", "stopped_reason",
        "elapsed_s", "niches",
    ):
        assert key in state, key
    assert state["schema"] == "w12_state/1" and state["schema_version"] == 1
    assert state["strategy"] == "w12" and state["score_version"] == "w12-v1"
    assert state["next_generation"] == 2 and state["params"]["n_generations"] == 2
    assert state["params"]["layout"] == "conventional"
    assert state["cma"]["generation"] == 2 and len(state["cma"]["mean"]) == 10
    for key in ("mean", "sigma", "C", "pc", "ps", "generation"):
        assert key in state["cma"]
    assert len(state["cma"]["C"]) == 10 and len(state["cma"]["C"][0]) == 10
    assert "conventional" in state["niches"]
    assert state["champion"]["promotion_history"]

    events = _events(report)
    names = [event["event"] for event in events]
    for expected in (
        "gen_started", "candidate_screened", "candidates_synthesized", "candidates_prescreened",
        "finalists_flown", "confirm_started", "confirm_done", "promotion", "held",
        "gen_completed", "stopped",
    ):
        assert expected in names, expected
    assert names.count("gen_started") == 2 and names.count("gen_completed") == 2
    assert names.count("candidates_prescreened") == 2
    assert names.count("promotion") == 1 and names.count("held") == 1
    assert names.count("confirm_started") == 3 and names.count("confirm_done") == 3
    assert names.index("gen_started") < names.index("gen_completed")
    assert names.index("candidates_synthesized") < names.index("candidates_prescreened")
    assert names.index("candidates_prescreened") < names.index("finalists_flown")
    assert all(event.get("score_version") == "w12-v1" and event.get("strategy") == "w12" for event in events)
    assert events[-1]["event"] == "stopped"
    for generation, gen_record in enumerate((gen0, gen1)):
        event = next(
            e for e in events
            if e["event"] == "candidates_prescreened" and e["generation"] == f"{generation:03d}"
        )
        assert event["n"] == str(gen_record["prescreen"]["candidates"])
        assert event["scenarios"] == "4"
        assert event["flights"] == str(gen_record["prescreen"]["flights"])
        assert event["full"] == str(gen_record["prescreen"]["full"])
        assert event["budget"] == str(gen_record["prescreen"]["budget"])
        assert float(event["wall_s"]) >= 0.0


def test_run_fn_call_contract_crn_finalist_order_and_synth_seeds(tmp_path: Path) -> None:
    synth_seeds: list[int] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_seeds.append(int(seed))
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    report, calls = run_fake(
        tmp_path / "calls", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=3, synth_workers=1, synthesize_fn=recording_synth,
    )
    gen = report["generations"][0]
    eval_calls = [c for c in calls if _call_kind(c) == "eval_champion" or _call_kind(c) == "eval_finalist"]
    attr_calls = [c for c in calls if _call_kind(c) == "attribution_airframe_only"
                  or _call_kind(c) == "attribution_autopilot_only"]
    assert len(eval_calls) == 5 and len(attr_calls) == 2 and len(calls) == 7
    # Tüm çağrıların ortak kwarg sözleşmesi (slim, twin, ekran kapalı, işçi).
    for call in calls:
        assert call["twin"] is True
        assert call["telemetry"] is False
        assert call["snapshot"] is False
        assert call["screen"] is False
        assert call["workers"] == 3
        assert call["cruise_speedup"] == 1.0
        assert call["complete_event"] is None
        assert call["failed_event"] == "w12_run_failed"
        assert call["error_label"] == "W12 uçuş koşumu"
        assert call["generation"] == 0
        assert call["count"] == 20
        assert call["seed"] == 1500
        assert len(call["scenarios"]) == 20
    # CRN: şampiyon + 4 finalist + atıf koşumları aynı 20 senaryo (birebir aynı kimlikler).
    reference = eval_calls[0]["scenarios"]
    assert all(call["scenarios"] == reference for call in eval_calls + attr_calls)
    # Şampiyon ilk çağrı: taban tanım + taban otopilot.
    champion_call = next(c for c in eval_calls if _call_kind(c) == "eval_champion")
    assert champion_call["aircraft_id"] == "jet_f16class_g000"
    assert champion_call["autopilot_name"] == "gen0-baseline"
    # Finalist sırası: all-full ön elemede _prescreen_sort_key → (full eşit, objective
    # küçük iyi, index); finalist_ids bu sırayla.
    by_id = {c["candidate_id"]: c for c in gen["candidates"]}
    finalists = [by_id[cid] for cid in gen["finalist_ids"]]
    prescreened = [c for c in gen["candidates"] if c["prescreen"] is not None]
    assert [c["candidate_id"] for c in prescreened] == [
        c["candidate_id"] for c in gen["candidates"] if c["stage"] != "screen_failed"
    ]
    assert gen["finalist_ids"] == [
        c["candidate_id"] for c in sorted(prescreened, key=w12_loop._prescreen_sort_key)[:4]
    ]
    objectives = [c["synthesis"]["objective_selected"] for c in finalists]
    assert objectives == sorted(objectives)
    non_finalists = [
        c for c in gen["candidates"] if c["stage"] == "not_in_top4"
    ]
    assert all(c["synthesis"]["objective_selected"] >= objectives[-1] - 1e-9 for c in non_finalists)
    assert all(by_id[cid]["stage"] == "flown" for cid in gen["finalist_ids"])
    # Her finalistin eval çağrısı: kendi tanımı + sentezli otopilot; finalist sayısı kadar.
    finalist_calls = [c for c in eval_calls if _call_kind(c) == "eval_finalist"]
    assert len(finalist_calls) == len(finalists)
    assert all(call["autopilot_name"].startswith("w12-fake-") for call in finalist_calls)
    assert {call["out_root"].rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for call in finalist_calls} == set(
        gen["finalist_ids"]
    )
    # Atıf çağrıları: gövde-yalnız = aday gövde + DEFAULT_AUTOPILOT_DEF; otopilot-yalnız = şampiyon gövde + aday otopilot.
    airframe_call = next(c for c in attr_calls if _call_kind(c) == "attribution_airframe_only")
    autopilot_call = next(c for c in attr_calls if _call_kind(c) == "attribution_autopilot_only")
    best_id = gen["attribution"]["candidate_id"]
    best_call = next(c for c in finalist_calls if best_id in c["out_root"])
    assert airframe_call["autopilot_name"] == "gen0-baseline"
    assert airframe_call["aircraft_def"] == best_call["aircraft_def"]
    assert autopilot_call["aircraft_id"] == "jet_f16class_g000"
    assert autopilot_call["autopilot_name"] == best_call["autopilot_name"]
    assert autopilot_call["autopilot_def"] == best_call["autopilot_def"]
    # Sentez çağrıları: ekrandan geçen her aday için bir kez, ORTAK tohum 1000
    # (gen 0; nesil içi tüm adaylar aynı ayar havuzu — KAPI 3 düzeltmesi).
    screened_indices = [
        c["index"] for c in gen["candidates"] if c["stage"] != "screen_failed"
    ]
    assert len(screened_indices) == gen["counts"]["synthesized_ok"] == 14
    assert synth_seeds == [1000] * len(screened_indices)
    assert all(w12_loop.synth_seed_for(0, idx) == 1000 for idx in screened_indices)
    assert all(c["synth_seed"] == 1000 for c in gen["candidates"])
    assert [c["autopilot_name"] for c in finalist_calls] == ["w12-fake-1000"] * len(finalist_calls)


# ------------------------------------------- 1b) uçuş ön elemesi (KAPI 3 düzeltmesi)


def test_prescreen_fn_call_contract_and_event(tmp_path: Path) -> None:
    """``prescreen_fn(configs, scenarios, *, workers)`` sözleşmesi + olay + ortak tohum."""
    ps_calls: list[dict[str, Any]] = []
    report, run_calls = run_fake(
        tmp_path / "ps_contract", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=3, synth_workers=1,
        prescreen_fn=make_fake_prescreen(calls=ps_calls),
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert len(ps_calls) == 1
    call = ps_calls[0]
    # Senaryolar: değerlendirme havuzunun İLK 4 senaryosu (eval_seed=1500 → m1500-000000..3).
    assert call["scenarios"] == [f"m1500-{i:06d}" for i in range(4)]
    assert call["scenario_seeds"][0] == 1500
    assert call["workers"] == 3
    assert all(keys == {"candidate_id", "aircraft_def", "autopilot_def"} for keys in call["config_keys"])
    synthesized_ids = [
        c["candidate_id"] for c in gen["candidates"]
        if c["synthesis"] is not None and c["synthesis"]["ok"]
    ]
    assert call["candidate_ids"] == synthesized_ids == [
        c["candidate_id"] for c in gen["candidates"] if c["prescreen"] is not None
    ]
    assert len(call["candidate_ids"]) == counts["synthesized_ok"] == counts["prescreened"] == 14
    assert len(call["aircraft_defs"]) == 14
    assert all(isinstance(item, dict) and item for item in call["aircraft_defs"])
    # Ortak sentez tohumu: ön elemedeki tüm adayların otopilotu 1000 tohumuyla sentezlendi.
    assert call["autopilot_names"] == ["w12-fake-1000"] * 14
    assert all(c["synth_seed"] == 1000 for c in gen["candidates"])
    # Ön eleme, değerlendirme uçuşlarından ÖNCE ve run_fn çağrısı üretmeden (5 eval + 2 atıf).
    assert len(run_calls) == 7
    events = _events(report)
    ps_events = [e for e in events if e["event"] == "candidates_prescreened"]
    assert len(ps_events) == 1
    event = ps_events[0]
    assert event["generation"] == "000" and event["n"] == "14" and event["scenarios"] == "4"
    assert event["flights"] == "56" and event["full"] == "56" and event["budget"] == "56"
    assert float(event["wall_s"]) >= 0.0
    assert event["score_version"] == "w12-v1" and event["strategy"] == "w12"
    names = [e["event"] for e in events]
    assert (
        names.index("candidates_synthesized")
        < names.index("candidates_prescreened")
        < names.index("finalists_flown")
    )


def test_prescreen_record_and_sort_key_helpers() -> None:
    """``_prescreen_record`` sayaçları + ``_prescreen_sort_key`` / ``_select_finalists`` sırası."""
    scenarios = [{"scenario_id": f"m1500-{i:06d}"} for i in range(4)]
    scenario_ids = [s["scenario_id"] for s in scenarios]
    full_rows = [_prescreen_row(s) for s in scenarios]
    assert w12_loop._prescreen_record(full_rows, expected_scenarios=4) == {
        "flights": 4, "full": 4, "partial": 0, "failure": 0, "crash_count": 0,
        "hard_landing_count": 0, "full_rate": 1.0, "scenario_ids": scenario_ids,
        "scenarios_expected": 4, "error": None,
    }
    # Karışık (5 satır): full; kaza (reason); kaza (crash_cause); partial; infra_failure
    # (full/partial değil → failure sayılır).
    mixed_scenarios = [{"scenario_id": f"m1500-{i:06d}"} for i in range(5)]
    mixed = [
        _prescreen_row(mixed_scenarios[0]),
        _prescreen_row(mixed_scenarios[1], outcome="failure", failure_reasons=["crash"]),
        _prescreen_row(mixed_scenarios[2], outcome="failure", crash_cause="terrain"),
        _prescreen_row(mixed_scenarios[3], outcome="partial_success", failure_reasons=["no_touchdown_float"]),
        _prescreen_row(mixed_scenarios[4], outcome="full_success", infra_failure=True),
    ]
    rec = w12_loop._prescreen_record(mixed, expected_scenarios=5)
    assert rec["flights"] == 5 and rec["full"] == 1 and rec["partial"] == 1
    assert rec["failure"] == 3  # 2 failure + infra_failure (full/partial değil)
    assert rec["crash_count"] == 2 and rec["hard_landing_count"] == 0
    assert rec["full_rate"] == pytest.approx(0.2)  # 1 full / 5 beklenen senaryo
    assert rec["scenario_ids"] == [s["scenario_id"] for s in mixed_scenarios]
    assert rec["scenarios_expected"] == 5 and rec["error"] is None
    # Eksik satır: error "eksik_satir: x/y", full_rate beklenen senaryo paydalı.
    short = w12_loop._prescreen_record(full_rows[:2], expected_scenarios=4)
    assert short["flights"] == 2 and short["full"] == 2 and short["error"] == "eksik_satir: 2/4"
    assert short["full_rate"] == pytest.approx(0.5)
    assert short["scenario_ids"] == scenario_ids[:2]
    none = w12_loop._prescreen_record([], expected_scenarios=4)
    assert none["flights"] == 0 and none["full_rate"] == 0.0
    assert none["error"] == "eksik_satir: 0/4" and none["scenario_ids"] == []
    hard = w12_loop._prescreen_record(
        [_prescreen_row(scenarios[0], outcome="failure", failure_reasons=["hard_landing"])],
        expected_scenarios=4,
    )
    assert hard["hard_landing_count"] == 1 and hard["crash_count"] == 0
    assert hard["failure"] == 1 and hard["full"] == 0 and hard["partial"] == 0
    assert w12_loop._prescreen_record(["satır-değil", None], expected_scenarios=4)["flights"] == 0

    def cand(
        cid: str, index: int, *, flights: int = 4, crash: int = 0, hard: int = 0,
        full: int = 4, objective: float | None = 100.0, stage: str = "synthesized",
        stage1: float | None = None,
    ) -> dict[str, Any]:
        return {
            "candidate_id": cid, "index": index, "stage": stage,
            "synthesis": {"objective_selected": objective, "objective_stage1": stage1},
            "prescreen": {
                "flights": flights, "crash_count": crash, "hard_landing_count": hard,
                "full": full,
            },
        }

    no_rows = cand("a", 0, flights=0, full=0, objective=1.0)
    crash_full = cand("b", 1, crash=1, full=4, objective=2.0)
    hard_full = cand("c", 2, hard=1, full=4, objective=3.0)
    partial_nocrash = cand("d", 3, full=3, objective=4.0)
    plain_worse = cand("e", 4, full=4, objective=50.0)
    plain_best = cand("f", 5, full=4, objective=10.0)
    plain_tie = cand("g", 6, full=4, objective=10.0)
    ordered = sorted(
        [no_rows, crash_full, hard_full, partial_nocrash, plain_worse, plain_best, plain_tie],
        key=w12_loop._prescreen_sort_key,
    )
    # 4/4 full + 0 kaza/sert iniş (objective asc, index asc) → 3/4 full 0 kaza →
    # 4/4 full kazalı/sert inişli (kaza+sert iniş asc, objective asc) → satırsız en sonda.
    assert [c["candidate_id"] for c in ordered] == ["f", "g", "e", "d", "b", "c", "a"]
    # objective_selected yoksa objective_stage1 yedeği, o da yoksa +inf.
    assert w12_loop._prescreen_sort_key(
        cand("h", 7, objective=None, stage1=5.0)
    )[3] == pytest.approx(5.0)
    assert w12_loop._prescreen_sort_key(
        cand("i", 8, objective=None, stage1=None)
    )[3] == math.inf
    assert w12_loop._prescreen_sort_key(
        {**cand("j", 9), "prescreen": None}
    ) == (1, 0, 0, 100.0, 9)

    # _select_finalists: sentez-ok olmayanlar seçilmez; ilk 4; AYNI sözlük nesneleri döner.
    excluded = cand("x", 10, stage="screen_failed")
    pool = [excluded, plain_worse, plain_tie, plain_best, partial_nocrash, crash_full, no_rows]
    picked = w12_loop._select_finalists(pool)
    assert [c["candidate_id"] for c in picked] == ["f", "g", "e", "d"]
    assert len(picked) == w12_loop.FINALISTS == 4
    assert all(any(p is item for item in pool) for p in picked)
    # ≤4 sentez-ok → hepsi (kural sırasıyla) döner.
    few = w12_loop._select_finalists([excluded, crash_full, no_rows, plain_best])
    assert [c["candidate_id"] for c in few] == ["f", "b", "a"]
    assert w12_loop._select_finalists([excluded]) == []
    # Boş girdiyle gerçek havuz açılmaz (JSBSim import edilmeden erken dönüş).
    assert w12_loop._prescreen_candidates([], [{"scenario_id": "m1500-000000"}], workers=1) == {}


def test_prescreen_finalist_order_end_to_end(tmp_path: Path) -> None:
    """Ön eleme kanıtı finalist sırasını belirler: kaza/sert iniş → full → objective → index."""
    probe, _ = run_fake(
        tmp_path / "probe", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1,
    )
    probe_gen = probe["generations"][0]
    synth_ok = [
        c for c in probe_gen["candidates"]
        if c["synthesis"] is not None and c["synthesis"]["ok"]
    ]
    assert len(synth_ok) == probe_gen["counts"]["synthesized_ok"] == 14
    ranked = sorted(
        synth_ok, key=lambda c: (c["synthesis"]["objective_selected"], c["index"])
    )
    best_crash_id = ranked[0]["candidate_id"]  # en iyi objective → prescreen'de kaza
    best_hard_id = ranked[1]["candidate_id"]  # 2. en iyi objective → sert iniş
    third_id = ranked[2]["candidate_id"]  # 3. en iyi objective → 3/4 full (partial)
    top_plain = [c["candidate_id"] for c in ranked[3:7]]  # 4/4 full + 0 kaza/sert iniş
    missing_id = ranked[7]["candidate_id"]  # hiç satır yok → en sonda
    infra_id = ranked[8]["candidate_id"]  # infra_failure satırı full sayılmaz

    def rules(config: dict[str, Any], _scenario: dict[str, Any], index: int) -> Any:
        cid = str(config["candidate_id"])
        if cid == best_crash_id and index == 0:
            return {"outcome": "failure", "failure_reasons": ["crash"]}
        if cid == best_hard_id and index == 0:
            return {"outcome": "failure", "failure_reasons": ["hard_landing"]}
        if cid == third_id and index == 2:
            return {"outcome": "partial_success", "failure_reasons": ["no_touchdown_float"]}
        if cid == missing_id:
            return PRESCREEN_SKIP
        if cid == infra_id and index == 0:
            return {"outcome": "full_success", "failure_reasons": [], "infra_failure": True}
        return None

    report, _ = run_fake(
        tmp_path / "order", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1,
        prescreen_fn=make_fake_prescreen(rules),
    )
    gen = report["generations"][0]
    by_id = {c["candidate_id"]: c for c in gen["candidates"]}
    # En iyi objective'li 2 aday (kaza / sert iniş) ve 3/4 full aday finalist DIŞI;
    # 4/4 full + 0 kaza/sert iniş 4 aday objective sırasıyla finalist olur.
    assert gen["finalist_ids"] == top_plain
    for cid in top_plain:
        assert by_id[cid]["is_finalist"] and by_id[cid]["stage"] == "flown"
        assert by_id[cid]["prescreen"]["full"] == 4
        assert by_id[cid]["prescreen"]["crash_count"] == 0
        assert by_id[cid]["prescreen"]["hard_landing_count"] == 0
    crash_cand = by_id[best_crash_id]
    assert crash_cand["stage"] == "not_in_top4" and not crash_cand["is_finalist"]
    assert crash_cand["prescreen"]["flights"] == 4 and crash_cand["prescreen"]["full"] == 3
    assert crash_cand["prescreen"]["failure"] == 1 and crash_cand["prescreen"]["partial"] == 0
    assert crash_cand["prescreen"]["crash_count"] == 1
    assert crash_cand["prescreen"]["hard_landing_count"] == 0
    assert crash_cand["prescreen"]["full_rate"] == pytest.approx(0.75)
    assert crash_cand["prescreen"]["error"] is None
    hard_cand = by_id[best_hard_id]
    assert hard_cand["stage"] == "not_in_top4"
    assert hard_cand["prescreen"]["crash_count"] == 0
    assert hard_cand["prescreen"]["hard_landing_count"] == 1
    assert hard_cand["prescreen"]["full"] == 3 and hard_cand["prescreen"]["failure"] == 1
    third = by_id[third_id]
    assert third["stage"] == "not_in_top4"
    assert third["prescreen"]["full"] == 3 and third["prescreen"]["partial"] == 1
    assert third["prescreen"]["failure"] == 0 and third["prescreen"]["crash_count"] == 0
    assert third["prescreen"]["full_rate"] == pytest.approx(0.75)
    # Boş satırlı aday en sonda: flights 0, full_rate 0, error "eksik_satir: 0/4".
    miss = by_id[missing_id]["prescreen"]
    assert by_id[missing_id]["stage"] == "not_in_top4"
    assert miss == {
        "flights": 0, "full": 0, "partial": 0, "failure": 0, "crash_count": 0,
        "hard_landing_count": 0, "full_rate": 0.0, "scenario_ids": [],
        "scenarios_expected": 4, "error": "eksik_satir: 0/4",
    }
    # infra_failure satırı full sayılmaz: 4 satır, 3 full, 1 failure, full_rate 0,75.
    inf = by_id[infra_id]["prescreen"]
    assert inf["flights"] == 4 and inf["full"] == 3 and inf["failure"] == 1
    assert inf["partial"] == 0 and inf["crash_count"] == 0
    assert inf["full_rate"] == pytest.approx(0.75) and inf["error"] is None
    # Sıra kuralı sırasıyla: 4/4 full 0 kaza < 3/4 full 0 kaza < kazalı 4/4 < satırsız.
    key = w12_loop._prescreen_sort_key
    assert key(by_id[top_plain[0]]) < key(by_id[third_id])
    assert key(by_id[third_id]) < key(by_id[best_hard_id])
    assert key(by_id[best_hard_id]) < key(by_id[missing_id])
    assert [c["candidate_id"] for c in sorted(
        [c for c in gen["candidates"] if c["prescreen"] is not None], key=key
    )[:4]] == top_plain
    # Bütçe 14×4=56; gerçek satır 56 − 4 (eksik aday) = 52; full = 52 − 2 (kaza/sert) − 1
    # (partial) − 1 (infra satırı) = 48. Onay yok (bad): uçuş 100 + 40 + 52 = 192.
    assert gen["prescreen"]["candidates"] == 14 and gen["prescreen"]["budget"] == 56
    assert gen["prescreen"]["flights"] == 52 and gen["prescreen"]["full"] == 48
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 0, "prescreen": 56,
    }
    assert gen["flights"] == 192 and gen["flight_budget"] == 196
    assert report["flights_total"] == 192 and report["flight_budget"] == 196
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())


def test_prescreen_few_synthesized_all_finalists(tmp_path: Path) -> None:
    """≤4 sentez-ok → hepsi finalist (yine prescreen koşulur, sıra kuralı uygulanır)."""
    state = {"calls": 0}

    def limited_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        state["calls"] += 1
        if state["calls"] > 3:
            return {
                "ok": False, "autopilot_def": None, "method": "structured",
                "margins": {"ok": False}, "trim_points": [], "reasons": ["sinirli sentez"],
                "objective": {"selected": None, "stage1": None}, "elapsed_s": 0.0,
            }
        result = fake_synthesize(aircraft_def, base_autopilot, seed=seed)
        if result["ok"]:
            return result
        # İlk 3 aday her zaman sentez-ok (camber sınırına takılsa bile).
        ws = float(aircraft_def["geometry"]["wingspan_m"])
        objective = 100.0 + abs(ws - 11.2) * 10.0
        return {
            "ok": True,
            "autopilot_def": {
                "name": f"w12-fake-{seed}", "generation": 1,
                "gains": {"fw_pitch_vs_kp": 1.0}, "fake_seed": seed,
            },
            "method": "structured",
            "margins": {"ok": True, "worst_gain_margin_db": 100.0, "worst_phase_margin_deg": 80.0},
            "trim_points": [], "reasons": [],
            "objective": {"weights": {}, "stage1": objective, "stage2": None, "selected": objective},
            "elapsed_s": 0.0,
        }

    order: list[str] = []

    def rules(config: dict[str, Any], _scenario: dict[str, Any], index: int) -> Any:
        cid = str(config["candidate_id"])
        if cid not in order:
            order.append(cid)
        if order.index(cid) == 1 and index == 0:
            return {"outcome": "failure", "failure_reasons": ["crash"]}
        return None

    ps_calls: list[dict[str, Any]] = []
    report, _ = run_fake(
        tmp_path / "few", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1, synthesize_fn=limited_synth,
        prescreen_fn=make_fake_prescreen(rules, calls=ps_calls),
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert counts["synthesized_ok"] == 3
    assert counts["synth_failed"] == counts["sampled"] - counts["screen_failed"] - 3
    assert state["calls"] == counts["synthesized_ok"] + counts["synth_failed"]
    assert counts["prescreened"] == 3
    assert counts["finalists"] == 3 and counts["not_in_top4"] == 0
    # Prescreen yine koşuldu: 3 aday × 4 senaryo; hepsi finalist.
    assert len(ps_calls) == 1 and len(ps_calls[0]["candidate_ids"]) == 3
    assert ps_calls[0]["scenarios"] == [f"m1500-{i:06d}" for i in range(4)]
    crashed_id = ps_calls[0]["candidate_ids"][1]  # 2. sentez-ok aday (kaza kuralı)
    prescreened = [c for c in gen["candidates"] if c["prescreen"] is not None]
    assert sorted(c["candidate_id"] for c in prescreened) == sorted(ps_calls[0]["candidate_ids"])
    assert gen["finalist_ids"] == [
        c["candidate_id"] for c in sorted(prescreened, key=w12_loop._prescreen_sort_key)
    ]
    assert sorted(gen["finalist_ids"]) == sorted(ps_calls[0]["candidate_ids"])
    # 4/4 full + 0 kaza/sert iniş adaylar önce; 3/4 kazalı aday (objective'den bağımsız) en sonda.
    assert gen["finalist_ids"][-1] == crashed_id
    assert all(c["stage"] == "flown" and c["is_finalist"] for c in prescreened)
    assert gen["prescreen"] == {
        "candidates": 3, "scenarios": 4,
        "scenario_ids": [f"m1500-{i:06d}" for i in range(4)],
        "flights": 12, "full": 11, "budget": 12,
    }
    # Bütçe: taban 40 (5×8) + atıf 16 + ön eleme 12 + onay 0 = 68. Uçuş: 4 değerlendirme
    # çağrısı (şampiyon + 3 finalist = 32) + atıf 16 + ön eleme 12 = 60; taban bütçesi
    # 5×count olduğundan (4 finalist varsayımı) 8 uçuşluk fark bütçede kalır.
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "attribution": 16, "confirm": 0, "prescreen": 12,
    }
    assert gen["flight_budget"] == 68 and gen["flights"] == 60
    assert gen["flight_budget"] == sum(gen["flight_budget_breakdown"].values())
    assert report["flights_total"] == 60 and report["flight_budget"] == 68
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())


def test_budget_and_flights_consistency_with_missing_prescreen_rows(tmp_path: Path) -> None:
    """Eksik ön eleme satırları: bütçe n_ok×4, uçuş gerçek satır; toplamlar tutarlı."""
    def rules(config: dict[str, Any], _scenario: dict[str, Any], index: int) -> Any:
        index_num = int(str(config["candidate_id"]).rsplit("-c", 1)[1])
        if index_num % 5 == 0:
            return PRESCREEN_SKIP  # c00/c05/c10/c15: hiç satır yok
        if index_num % 5 == 1 and index == 3:
            return PRESCREEN_SKIP  # c01/c06/c11: son senaryo eksik (3/4)
        return None

    report, _ = run_fake(
        tmp_path / "missing", n_generations=2, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1, prescreen_fn=make_fake_prescreen(rules),
    )
    assert report["flights_total"] == sum(gen["flights"] for gen in report["generations"])
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())
    assert report["flight_budget"] > report["flights_total"]  # eksik satırlar bütçede, uçuşta değil
    gap = 0
    for gen in report["generations"]:
        synth = [c for c in gen["candidates"] if c["prescreen"] is not None]
        assert gen["counts"]["prescreened"] == gen["counts"]["synthesized_ok"] == len(synth)
        actual_rows = sum(c["prescreen"]["flights"] for c in synth)
        actual_full = sum(c["prescreen"]["full"] for c in synth)
        assert gen["prescreen"]["candidates"] == len(synth)
        assert gen["prescreen"]["flights"] == actual_rows
        assert gen["prescreen"]["full"] == actual_full
        assert gen["prescreen"]["budget"] == len(synth) * 4
        assert gen["flight_budget_breakdown"]["prescreen"] == len(synth) * 4
        breakdown = gen["flight_budget_breakdown"]
        assert gen["flight_budget"] == sum(breakdown.values())
        assert gen["flights"] == (
            breakdown["base"] + breakdown["attribution"] + breakdown["confirm"] + actual_rows
        )
        assert gen["flights"] <= gen["flight_budget"]
        gap += breakdown["prescreen"] - actual_rows
        zero_rows = 0
        partial_rows = 0
        for c in synth:
            ps = c["prescreen"]
            assert ps["scenarios_expected"] == 4
            assert len(ps["scenario_ids"]) == ps["flights"]
            assert ps["full"] + ps["partial"] <= ps["flights"]
            assert ps["failure"] == ps["flights"] - ps["full"] - ps["partial"]
            assert ps["full_rate"] == pytest.approx(ps["full"] / 4.0)
            if ps["flights"] < 4:
                assert ps["error"] == f"eksik_satir: {ps['flights']}/4"
            else:
                assert ps["error"] is None
            zero_rows += int(ps["flights"] == 0)
            partial_rows += int(0 < ps["flights"] < 4)
        assert zero_rows >= 1 and partial_rows >= 1
        events = [e for e in _events(report) if e["event"] == "candidates_prescreened"]
        ev = next(e for e in events if e["generation"] == f"{gen['generation']:03d}")
        assert ev["flights"] == str(actual_rows) and ev["budget"] == str(len(synth) * 4)
        assert ev["full"] == str(actual_full)
    assert report["flight_budget"] - report["flights_total"] == gap
    assert gap == sum(
        gen["prescreen"]["budget"] - gen["prescreen"]["flights"] for gen in report["generations"]
    )


def test_resume_old_state_without_prescreen_breakdown_loads_zero(tmp_path: Path) -> None:
    """Eski (prescreen'siz) state: breakdown'da prescreen 0 yüklenir; gen 1 ön elemesi eklenir."""
    root = tmp_path / "old_state"
    first, _ = run_fake(
        root, n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
    )
    assert first["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    state_path = root / "w12_state.json"
    state = _read_json(state_path)
    # Eski state taklidi: üst düzey breakdown'da prescreen anahtarı YOK.
    state["flight_budget_breakdown"].pop("prescreen")
    assert "prescreen" not in state["flight_budget_breakdown"]
    state["params"]["n_generations"] = 2
    state["next_generation"] = 1
    state["stopped_reason"] = ""
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    resumed, calls = run_fake(root, resume=True, mode="good", workers=1, synth_workers=1)
    assert resumed["resumed"] is True
    assert resumed["completed"] == 2 and resumed["stopped_reason"] == "completed"
    gen0, gen1 = resumed["generations"]
    # Eski nesil kaydı korunur; gen 1'in ön elemesi 16×4 = 64 olarak eklenir.
    assert gen0["flight_budget_breakdown"]["prescreen"] == 56
    assert gen1["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 1000, "prescreen": 64,
    }
    # Eski state'te prescreen 0 yüklendi → toplam breakdown'da 56 (gen0) YOK, 64 (gen1) var.
    expected_breakdown = {"base": 200, "attribution": 80, "confirm": 1500, "prescreen": 64}
    assert resumed["flight_budget_breakdown"] == expected_breakdown
    # flight_budget state'ten 696 olarak okunur + gen 1 bütçesi 1204 = 1900; breakdown
    # toplamı 1844 (fark 56 = eski state'in raporlayamadığı gen0 ön elemesi).
    assert resumed["flight_budget"] == 1900
    assert sum(expected_breakdown.values()) == 1844
    assert resumed["flight_budget"] - sum(expected_breakdown.values()) == 56
    assert resumed["flights_total"] == gen0["flights"] + gen1["flights"] == 696 + 1204
    state_after = _read_json(state_path)
    assert state_after["flight_budget_breakdown"] == expected_breakdown
    assert state_after["flight_budget"] == 1900
    # Resume yalnız gen 1'i koştu (eval_seed=1501); gen1'de 16 aday sentez-ok.
    eval_seeds = [c["seed"] for c in calls if _call_kind(c) in ("eval_champion", "eval_finalist")]
    assert eval_seeds and set(eval_seeds) == {1501}
    assert gen1["counts"]["synthesized_ok"] == 16
    assert [c["synth_seed"] for c in gen1["candidates"]] == [1001] * 16


def test_common_synth_seed_per_generation(tmp_path: Path) -> None:
    """Ortak sentez tohumu: gen 0'da tüm adaylar 1000, gen 1'de 1001 (aynı ayar havuzu)."""
    synth_calls: list[int] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls.append(int(seed))
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    report, run_calls = run_fake(
        tmp_path / "common_seed", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1, synthesize_fn=recording_synth,
    )
    gen0, gen1 = report["generations"]
    n0, n1 = gen0["counts"]["synthesized_ok"], gen1["counts"]["synthesized_ok"]
    assert (n0, n1) == (14, 16)
    assert synth_calls[:n0] == [1000] * n0
    assert synth_calls[n0:n0 + n1] == [1001] * n1
    assert len(synth_calls) == n0 + n1
    for gen, expected in ((gen0, 1000), (gen1, 1001)):
        assert [c["synth_seed"] for c in gen["candidates"]] == [expected] * 16
        assert all(
            c["synthesis"] is not None and c["synthesis"]["seed"] == expected
            for c in gen["candidates"]
            if c["synthesis"] is not None
        )
        flown = [c for c in gen["candidates"] if c["stage"] == "flown"]
        assert flown and all(c["synthesis"]["seed"] == expected for c in flown)
    # Finalist değerlendirme çağrıları aynı otopilot adını (ortak tohum) taşır.
    names_g0 = {
        c["autopilot_name"] for c in run_calls
        if _call_kind(c) == "eval_finalist" and "gen_000" in c["out_root"]
    }
    names_g1 = {
        c["autopilot_name"] for c in run_calls
        if _call_kind(c) == "eval_finalist" and "gen_001" in c["out_root"]
    }
    assert names_g0 == {"w12-fake-1000"}
    assert names_g1 == {"w12-fake-1001"}


# ------------------------------------------------------------------ 2) eleme yolları


def test_elimination_propose_screen_duplicate_and_jitter(tmp_path: Path) -> None:
    fixed_genes = {
        "wingspan_m": 9.01, "wing_area_m2": 27.0, "sweep_deg": 38.0, "taper": 0.75,
        "tip_twist_deg": -1.0, "camber": 0.01, "thickness": 0.11,
        "tail_volume_ratio": 0.7, "cg_fraction": 0.31, "control_surface_scale": 1.0,
    }

    def propose_dup(parent: dict, *, genes: dict, max_step: float = 0.10) -> dict:
        if genes["taper"] > 0.9:
            bad = dict(genes)
            bad["wingspan_m"] = 8.05  # propose fail yolu (küçük kanat)
            return fake_propose(parent, genes=bad, max_step=max_step)
        # Diğer adaylar BİREBİR aynı tanımı üretir → parmak izi çakışması → jitter → yine aynı.
        return fake_propose(parent, genes=dict(fixed_genes), max_step=max_step)

    report, _calls = run_fake(
        tmp_path / "elim", n_generations=1, count=8, base_seed=7, max_minutes=0.0,
        mode="good", propose_fn=propose_dup, workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert counts["propose_failed"] >= 1
    assert counts["duplicate_fingerprint"] >= 1
    assert counts["jitter_applied"] == 0  # jitter da aynı tanımı üretti → kabul edilmedi
    assert report["errors"] == []
    assert counts["finalists"] >= 1 and counts["flown"] >= 1
    dup_candidates = [c for c in gen["candidates"] if c["stage"] == "duplicate_fingerprint"]
    assert dup_candidates and all(c["unique"] is False for c in dup_candidates)
    assert all(c["jitter_applied"] is False for c in dup_candidates)
    propose_failed = [c for c in gen["candidates"] if c["stage"] == "propose_failed"]
    assert propose_failed and all(
        "cok kucuk kanat acikligi" in (c["propose"]["reasons"] or [""])[0] for c in propose_failed
    )
    assert counts["synthesized_ok"] >= 1
    assert report["generations"][0]["finalist_ids"]

    # Jitter'ın kabul edildiği yol: ilk aday sabit tanım; her tekrarda jitter farklı tanım üretir.
    state = {"calls": 0}

    def propose_jitter(parent: dict, *, genes: dict, max_step: float = 0.10) -> dict:
        state["calls"] += 1
        if state["calls"] == 1 or state["calls"] % 2 == 0:
            return fake_propose(parent, genes=dict(fixed_genes), max_step=max_step)
        return fake_propose(parent, genes=dict(genes), max_step=max_step)

    report_j, _ = run_fake(
        tmp_path / "jitter", n_generations=1, count=8, base_seed=7, max_minutes=0.0,
        mode="good", propose_fn=propose_jitter, workers=1, synth_workers=1,
    )
    gen_j = report_j["generations"][0]
    counts_j = gen_j["counts"]
    assert counts_j["jitter_applied"] >= 1
    assert counts_j["duplicate_fingerprint"] == 0
    assert report_j["errors"] == []
    jittered = [c for c in gen_j["candidates"] if c["jitter_applied"]]
    assert jittered and all(c["unique"] is True for c in jittered)
    assert all(c["stage"] != "duplicate_fingerprint" for c in jittered)
    # Jitter sonrası kabul edilen adayın x'i [0,1]'de kalır ve genleri x'ten çözülür.
    for c in jittered:
        assert all(0.0 <= value <= 1.0 for value in c["x"])
        assert c["genes"] == pytest.approx(w12_loop.decode_x(c["x"]))


def test_screen_failure_eliminates_candidate_without_error(tmp_path: Path) -> None:
    """Ekran reddi: ``screen_failed`` sayılır, sentez çağrılmaz, errors boş kalır."""
    synth_calls: list[int] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls.append(int(seed))
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    def screen_strict(defn: dict) -> dict:
        if float(defn["geometry"]["sweep_deg"]) > 39.0:
            return {"ok": False, "reasons": ["ekran: supurme sinirda"], "summary": "fail"}
        return {"ok": True, "reasons": [], "summary": "ok"}

    ps_calls: list[dict[str, Any]] = []
    report, _ = run_fake(
        tmp_path / "screen_fail", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", screen_fn=screen_strict, synthesize_fn=recording_synth,
        prescreen_fn=make_fake_prescreen(calls=ps_calls), workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert counts["screen_failed"] == 8 and counts["synthesized_ok"] == 8
    assert counts["synthesized_ok"] + counts["screen_failed"] == 16
    assert report["errors"] == []
    failed = [c for c in gen["candidates"] if c["stage"] == "screen_failed"]
    assert failed and all(c["screen"]["ok"] is False for c in failed)
    assert all("supurme sinirda" in c["screen"]["reasons"][0] for c in failed)
    assert all(c.get("synthesis") is None for c in failed)  # sentez çağrılmadı
    assert all(c["prescreen"] is None and c["synth_seed"] == 1000 for c in failed)
    # Ortak sentez tohumu: ekrandan geçen her aday 1000 ile sentezlenir; ekran reddi
    # sentez çağırmaz (çağrı sayısı = sentez-ok = 8, hepsi tohum 1000).
    assert synth_calls == [1000] * counts["synthesized_ok"]
    assert len(synth_calls) == counts["synthesized_ok"] == 8
    # Ön eleme yalnız sentez-ok adaylara uygulanır; ekran reddi ön elemede YOK.
    assert counts["prescreened"] == counts["synthesized_ok"] == 8
    assert len(ps_calls) == 1
    failed_ids = {c["candidate_id"] for c in failed}
    assert ps_calls[0]["candidate_ids"] == [
        c["candidate_id"] for c in gen["candidates"] if c["stage"] != "screen_failed"
    ]
    assert set(ps_calls[0]["candidate_ids"]).isdisjoint(failed_ids)
    assert all(c["prescreen"] is not None for c in gen["candidates"] if c["candidate_id"] not in failed_ids)
    # Bütçe: taban 40 (5×8) + atıf 16 (2×8) + ön eleme 32 (8×4) + onay 0 = 88.
    assert gen["prescreen"]["candidates"] == 8 and gen["prescreen"]["budget"] == 32
    assert gen["prescreen"]["flights"] == 32 and gen["prescreen"]["full"] == 32
    assert report["flight_budget_breakdown"] == {
        "base": 40, "attribution": 16, "confirm": 0, "prescreen": 32,
    }
    assert report["flights_total"] == report["flight_budget"] == 88


def test_elimination_synth_failed_and_flight_error_are_recorded(tmp_path: Path) -> None:
    # Sentez başarısızlığı (errors'a GİRMEZ; uyarı alanı yok → error yok).
    synth_calls = {"n": 0}

    def synth_second_fails(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls["n"] += 1
        if synth_calls["n"] == 2:
            return {
                "ok": False, "autopilot_def": None, "method": "structured",
                "margins": {"ok": False}, "trim_points": [], "reasons": ["marj gecmedi"],
                "objective": {"selected": None, "stage1": None}, "elapsed_s": 0.0,
            }
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    report, _ = run_fake(
        tmp_path / "synth_fail", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", synthesize_fn=synth_second_fails, workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert counts["synth_failed"] == 1 and counts["synthesized_ok"] == counts["sampled"] - counts["screen_failed"] - 1
    assert report["errors"] == []
    failed = [c for c in gen["candidates"] if c["stage"] == "synth_failed"]
    assert len(failed) == 1
    assert failed[0]["synthesis"]["ok"] is False
    assert failed[0]["synthesis"]["error"] is None
    assert "marj gecmedi" in failed[0]["synthesis"]["reasons"]
    assert failed[0]["flown"] is False
    # Sentez reddi ön elemeye girmez: prescreen alanı None, sayaç sentez-ok ile eşit.
    assert failed[0]["prescreen"] is None and failed[0]["synth_seed"] == 1000
    assert counts["prescreened"] == counts["synthesized_ok"] == 13
    assert gen["prescreen"]["candidates"] == 13 and gen["prescreen"]["budget"] == 52
    assert gen["flight_budget_breakdown"]["prescreen"] == 52
    # count=8, bad mod (onay yok): 40 + 16 + 52 = 108.
    assert gen["flights"] == 108 and report["flight_budget"] == 108

    # Finalist uçuşu istisnası → errors kaydı + stage=flight_error; nesil devam eder.
    state_fail = {"done": False}

    def fail_predicate(call: dict[str, Any]) -> bool:
        if _call_kind(call) == "eval_finalist" and not state_fail["done"]:
            state_fail["done"] = True
            return True
        return False

    report_err, calls_err = run_fake(
        tmp_path / "flight_err", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", fail_predicate=fail_predicate, workers=1, synth_workers=1,
    )
    gen_err = report_err["generations"][0]
    assert gen_err["status"] == "ok"  # nesil çökmedi
    errors = report_err["errors"]
    assert len(errors) == 1
    assert errors[0]["stage"] == "eval_finalist" and errors[0]["generation"] == 0
    assert "sahte run patladi" in errors[0]["error"]
    flight_errors = [c for c in gen_err["candidates"] if c["stage"] == "flight_error"]
    assert len(flight_errors) == 1
    assert flight_errors[0]["flown"] is False and flight_errors[0]["eval_error"] is not None
    assert "sahte run patladi" in flight_errors[0]["eval_error"]
    assert gen_err["counts"]["flight_error"] == 1
    assert gen_err["counts"]["flown"] == gen_err["counts"]["finalists"] - 1
    # Diğer finalistler uçtu; attribution uçan en iyi finalist için yapıldı.
    assert gen_err["attribution"] is not None and gen_err["attribution"]["candidate_id"] != flight_errors[0]["candidate_id"]
    # Başarısız finalistin istisnası run_fn çağrısı yapılmış ama satır yok; candidates listesinde.
    # (fail_predicate yalnız bir kez true döndü → attribution/confirm çağrıları çalıştı.)
    assert any(_call_kind(c) == "attribution_airframe_only" for c in calls_err)


def test_gen0_champion_flight_failure_stops_with_base_failed(tmp_path: Path) -> None:
    def fail_champion(call: dict[str, Any]) -> bool:
        return _call_kind(call) == "eval_champion" and call["generation"] == 0

    report, calls = run_fake(
        tmp_path / "base_failed", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="good", fail_predicate=fail_champion, workers=1, synth_workers=1,
    )
    assert report["stopped_reason"] == "base_failed"
    assert report["completed"] == 0 and report["failed"] == 1
    assert report["next_generation"] == 0
    assert report["errors"] and report["errors"][0]["stage"] == "eval_champion"
    gen = report["generations"][0]
    assert gen["status"] == "error" and gen["base_failed"] is True
    assert gen["champion_flight"]["ok"] is False and "sahte run patladi" in gen["champion_flight"]["error"]
    assert gen["promoted"] is False and gen["confirmation"] is None and gen["attribution"] is None
    # Ön eleme şampiyon uçuşundan ÖNCE koşuldu: base_failed kaydında da prescreen bloğu,
    # aday prescreen alanları ve ön eleme bütçesi (14 sentez-ok × 4 = 56; 16 adaydan
    # 2'si ekran reddi) vardır.
    assert gen["prescreen"] == {
        "candidates": 14, "scenarios": 4,
        "scenario_ids": [f"m1500-{i:06d}" for i in range(4)],
        "flights": 56, "full": 56, "budget": 56,
    }
    assert gen["counts"]["prescreened"] == gen["counts"]["synthesized_ok"] == 14
    assert sum(1 for c in gen["candidates"] if c["prescreen"] is not None) == 14
    assert all(c["prescreen"] is None for c in gen["candidates"] if c["synthesis"] is None)
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "attribution": 0, "confirm": 0, "prescreen": 56,
    }
    assert gen["flights"] == 56 and gen["flight_budget"] == 96
    assert report["flight_budget_breakdown"] == {
        "base": 40, "attribution": 0, "confirm": 0, "prescreen": 56,
    }
    assert report["champion"]["generation"] == 0 and report["champion"]["origin"] == "base"
    assert [h["event"] for h in report["champion_history"]] == ["initial"]
    # Şampiyon uçuşu patladıktan sonra başka uçuş çağrısı yapılmadı (finalist/atıf/onay yok).
    assert [c["parts"] for c in calls].count(calls[0]["parts"]) == 1
    assert not any(_call_kind(c) in ("eval_finalist", "attribution_airframe_only", "confirm_candidate") for c in calls)
    # Terminal durum: resume yeni iş yapmaz.
    report_again, calls_again = run_fake(
        tmp_path / "base_failed", resume=True, mode="good", workers=1, synth_workers=1
    )
    assert calls_again == []
    assert report_again["stopped_reason"] == "base_failed"
    assert report_again["resumed"] is True
    assert report_again["completed"] == 0


# ------------------------------------------------------------------ 3) onay / seçim


def test_confirmation_ladder_250_to_500_seeds_budget_and_archive(tmp_path: Path) -> None:
    report, calls = run_fake(
        tmp_path / "ladder", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="ladder", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    confirmation = gen["confirmation"]
    assert confirmation is not None
    assert confirmation["trigger"] == "best_promising"
    stages = [pool["stage"] for pool in confirmation["pools"]]
    assert stages == ["confirm250", "confirm500"]
    assert [pool["seed"] for pool in confirmation["pools"]] == [5000, 5007]
    first, second = confirmation["pools"]
    assert first["result"]["decision"] == "need_more" and first["result"]["next_n"] == 500
    assert first["result"]["n_pairs"] == 250
    assert first["result"]["fuel_ci95"][0] <= 0.0 <= first["result"]["fuel_ci95"][1]
    assert second["result"]["decision"] == "promoted" and second["result"]["next_n"] is None
    assert second["result"]["n_pairs"] == 500
    assert second["result"]["fuel_ci95"][1] < 0.0
    assert confirmation["decision"] == "promoted"
    assert confirmation["raw_decision"] == "promoted"
    assert confirmation["flights"] == 1000
    assert confirmation["final"] == second["result"]
    assert gen["promoted"] is True and gen["selected_candidate_id"] == confirmation["candidate_id"]
    assert report["champion"]["generation"] == 0 and report["champion"]["origin"] == "candidate"
    assert report["champion"]["candidate_id"] == gen["selected_candidate_id"]
    assert report["champion"]["confirm"]["decision"] == "promoted"
    assert [h["event"] for h in report["champion_history"]] == ["initial", "promoted"]
    # Bütçe: taban 100 + atıf 40 + ön eleme 56 (14 sentez-ok × 4) + onay 1000 = 1196.
    assert report["flight_budget"] == 1196
    assert report["flights_total"] == 1196
    assert report["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 1000, "prescreen": 56,
    }
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 1000, "prescreen": 56,
    }
    assert gen["flights"] == 1196
    assert gen["prescreen"]["flights"] == 56 and gen["prescreen"]["candidates"] == 14
    # Onay çağrıları: 250 aday + 250 şampiyon × 2 havuz; n_flights VERİLMEDİ → n_pairs=250/500.
    confirm_calls = [c for c in calls if _call_kind(c).startswith("confirm_")]
    assert len(confirm_calls) == 4
    assert [c["count"] for c in confirm_calls] == [250, 250, 250, 250]
    assert [c["seed"] for c in confirm_calls] == [5000, 5000, 5007, 5007]
    assert all(len(c["scenarios"]) == 250 for c in confirm_calls)
    assert confirm_calls[0]["scenarios"] == confirm_calls[1]["scenarios"]
    assert confirm_calls[2]["scenarios"] == confirm_calls[3]["scenarios"]
    assert confirm_calls[0]["scenarios"] != confirm_calls[2]["scenarios"]
    # Arşiv: terfi → eski şampiyon + terfi eden/güvenliği geçen finalistler; kayıt alanları.
    state = _read_json(report["state_path"])
    archive = state["archive"]
    assert len(archive) >= 1 and len(archive) == gen["archive_size"]
    required = {
        "fingerprint", "genes", "x", "aircraft_def", "autopilot_def", "gen", "eval_full_rate",
        "fuel_per_nm_kg", "empty_kg", "promoted", "score",
    }
    assert all(required <= set(entry) for entry in archive)
    fingerprints = [entry["fingerprint"] for entry in archive]
    assert len(fingerprints) == len(set(fingerprints))  # tekilleştirme
    promoted_entries = [entry for entry in archive if entry["promoted"]]
    assert promoted_entries
    old_champion_fp = report["champion_history"][0]["fingerprint"]
    assert any(entry["fingerprint"] == old_champion_fp and entry["promoted"] for entry in archive)
    # Report arşiv özeti tanımları taşımaz.
    assert all("aircraft_def" not in entry for entry in report["archive"])
    assert all({"fingerprint", "gen", "genes", "x", "promoted", "score"} <= set(entry)
               for entry in report["archive"])
    # Olaylar: confirm_started ×2, confirm_done ×2, promotion.
    events = _events(report)
    names = [event["event"] for event in events]
    assert names.count("confirm_started") == 2 and names.count("confirm_done") == 2
    assert names.count("promotion") == 1 and "held" not in names
    done = [event for event in events if event["event"] == "confirm_done"]
    assert [event["stage"] for event in done] == ["confirm250", "confirm500"]
    assert [event["decision"] for event in done] == ["need_more", "promoted"]
    assert all(event["score_version"] == "w12-v1" for event in events)


def test_promotion_meta_helper_and_evaluate_promotion_call_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """20 çift değerlendirme + 250/500 onay: meta ``{empty_kg, score_version}``; ``n_flights`` yok."""
    assert w12_loop._promotion_meta(BASE_DEF) == {
        "score_version": "w12-v1",
        "empty_kg": 6400.0,
    }
    no_mass = copy.deepcopy(BASE_DEF)
    no_mass.pop("mass")
    assert w12_loop._promotion_meta(no_mass) == {"score_version": "w12-v1"}
    assert w12_loop._promotion_meta({}) == {"score_version": "w12-v1"}

    captured: list[dict[str, Any]] = []
    real = w12_loop.evaluate_promotion

    def wrapper(cand_rows: Any, inc_rows: Any, **kwargs: Any) -> dict[str, Any]:
        captured.append({"n": len(cand_rows), "n_inc": len(inc_rows), "kwargs": kwargs})
        return real(cand_rows, inc_rows, **kwargs)

    monkeypatch.setattr(w12_loop, "evaluate_promotion", wrapper)
    report, _ = run_fake(
        tmp_path / "meta", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="ladder", workers=1, synth_workers=1,
    )
    assert len(captured) == 6  # 4 finalist (20 çift) + onay 250 çift + onay 500 çift
    for call in captured:
        kwargs = call["kwargs"]
        assert "n_flights" not in kwargs and "max_pairs" not in kwargs
        assert call["n"] == call["n_inc"]
        for side in ("candidate_meta", "incumbent_meta"):
            meta = kwargs[side]
            assert meta["score_version"] == "w12-v1"
            assert isinstance(meta["empty_kg"], float) and meta["empty_kg"] > 0.0
    assert [c["n"] for c in captured] == [20, 20, 20, 20, 250, 500]
    confirmation = report["generations"][0]["confirmation"]
    assert [pool["result"]["n_pairs"] for pool in confirmation["pools"]] == [250, 500]
    assert [pool["result"]["score_version"] for pool in confirmation["pools"]] == ["w12-v1", "w12-v1"]


def test_confirmation_direct_promoted_at_250(tmp_path: Path) -> None:
    report, calls = run_fake(
        tmp_path / "direct_promoted", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    confirmation = gen["confirmation"]
    assert confirmation["decision"] == "promoted" and confirmation["raw_decision"] == "promoted"
    assert len(confirmation["pools"]) == 1
    pool = confirmation["pools"][0]
    assert pool["stage"] == "confirm250" and pool["seed"] == 5000
    assert pool["result"]["decision"] == "promoted" and pool["result"]["n_pairs"] == 250
    assert confirmation["flights"] == 500
    assert gen["flight_budget"] == 696
    assert gen["flights"] == 696
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    assert report["flight_budget"] == 696 and report["flights_total"] == 696
    assert report["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    assert gen["promoted"] is True
    confirm_calls = [c for c in calls if _call_kind(c).startswith("confirm_")]
    assert len(confirm_calls) == 2  # ikinci havuz yok
    assert all(c["count"] == 250 and c["seed"] == 5000 for c in confirm_calls)
    events = _events(report)
    assert [e["event"] for e in events].count("confirm_done") == 1
    assert [e["event"] for e in events].count("promotion") == 1


def test_confirmation_direct_held_at_250_keeps_champion(tmp_path: Path) -> None:
    report, calls = run_fake(
        tmp_path / "held250", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="held250", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    assert gen["promising"], "aday değerlendirmede umut vermeliydi"
    confirmation = gen["confirmation"]
    assert confirmation is not None
    assert len(confirmation["pools"]) == 1  # 250'de doğrudan held → ikinci havuz yok
    pool = confirmation["pools"][0]
    assert pool["stage"] == "confirm250" and pool["seed"] == 5000
    assert pool["result"]["decision"] == "held"
    assert pool["result"]["fuel_ci95"][0] > 0.0
    assert confirmation["decision"] == "held" and confirmation["raw_decision"] == "held"
    assert confirmation["flights"] == 500
    assert gen["promoted"] is False
    assert gen["flight_budget"] == 696
    assert gen["flights"] == 696
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    assert report["flight_budget"] == 696 and report["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 500, "prescreen": 56,
    }
    assert report["champion"]["generation"] == 0 and report["champion"]["origin"] == "base"
    assert report["champion"]["promoted"] is False
    assert [h["event"] for h in report["champion_history"]] == ["initial", "held"]
    assert report["champion_history"][1]["candidate_id"] == gen["selected_candidate_id"]
    assert len([c for c in calls if _call_kind(c).startswith("confirm_")]) == 2
    names = [e["event"] for e in _events(report)]
    assert names.count("held") == 1 and "promotion" not in names


def test_no_promising_candidate_no_confirmation_and_champion_unchanged(tmp_path: Path) -> None:
    report, calls = run_fake(
        tmp_path / "bad", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    assert gen["confirmation"] is None
    assert gen["promising"] == [] and gen["selected_candidate_id"] is None
    assert gen["promoted"] is False
    assert report["champion"]["generation"] == 0 and report["champion"]["origin"] == "base"
    # Bütçe: taban 100 + atıf 40 + ön eleme 56 + onay 0 = 196.
    assert report["flight_budget"] == 196
    assert report["flights_total"] == 196
    assert report["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 0, "prescreen": 56,
    }
    assert gen["flights"] == 196 and gen["flight_budget"] == 196
    assert not any(_call_kind(c).startswith("confirm_") for c in calls)
    events = _events(report)
    held = [e for e in events if e["event"] == "held"]
    assert len(held) == 1 and held[0]["raw_decision"] == "no_promising"
    assert "umut veren finalist yok" in held[0]["reason"]
    # Güvenlik geçen finalistler (yakıt daha kötü olsa da) arşive girer; promoted=False.
    state = _read_json(report["state_path"])
    assert len(state["archive"]) == 4
    assert all(entry["promoted"] is False for entry in state["archive"])


def test_is_promising_definition_and_best_promising_selection() -> None:
    base = {
        "safety": {"ok": True}, "veto_reasons": [], "fuel_delta_kg_per_nm": -0.01,
        "pareto": {"candidate_dominates": False},
    }
    assert w12_loop._is_promising(base) is True
    assert w12_loop._is_promising({**base, "fuel_delta_kg_per_nm": 0.0}) is False
    assert w12_loop._is_promising(
        {**base, "fuel_delta_kg_per_nm": 0.01, "pareto": {"candidate_dominates": True}}
    ) is True
    assert w12_loop._is_promising({**base, "safety": {"ok": False}}) is False
    assert w12_loop._is_promising({**base, "veto_reasons": ["crash_artisi"]}) is False
    # en iyi: en düşük delta, beraberlikte en düşük empty_kg, sonra sıra.
    def cand(cid: str, index: int, delta: float, empty: float) -> dict[str, Any]:
        return {
            "candidate_id": cid, "index": index, "empty_kg": empty,
            "screening": {"fuel_delta_kg_per_nm": delta},
        }
    picks = w12_loop._best_promising(
        [cand("a", 0, -0.01, 6400.0), cand("b", 1, -0.02, 6500.0), cand("c", 2, -0.02, 6450.0)]
    )
    assert picks["candidate_id"] == "c"
    assert w12_loop._best_promising([]) is None
    assert w12_loop._best_promising([cand("a", 0, -0.01, 6400.0), cand("b", 1, -0.01, 6400.0)])["candidate_id"] == "a"
    # _best_finalist: umut veren önce, sonra delta/empty/sıra.
    def finalist(cid: str, index: int, delta: float, promising: bool) -> dict[str, Any]:
        return {
            "candidate_id": cid, "index": index, "empty_kg": 6400.0, "promising": promising,
            "stage": "flown", "screening": {"fuel_delta_kg_per_nm": delta},
        }
    best = w12_loop._best_finalist([
        finalist("a", 0, -0.05, False), finalist("b", 1, -0.01, True), finalist("c", 2, 0.02, False),
    ])
    assert best["candidate_id"] == "b"
    best2 = w12_loop._best_finalist([finalist("a", 0, -0.05, False), finalist("c", 2, 0.02, False)])
    assert best2["candidate_id"] == "a"
    assert w12_loop._best_finalist([]) is None


# ------------------------------------------------------------------ 4) attribution / arşiv / CMA


def test_attribution_blocks_and_other_finalists_only_combined(tmp_path: Path) -> None:
    report, calls = run_fake(
        tmp_path / "attr", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    attribution = gen["attribution"]
    assert attribution is not None
    required_block_keys = {
        "n_flights", "full", "partial", "failure", "full_rate", "fuel_per_nm_kg",
        "td_speed_error_abs_median_kt", "max_g_land_p90", "safety_ok", "vetoes",
    }
    for name in ("combined", "champion", "airframe_only", "autopilot_only"):
        block = attribution[name]
        assert isinstance(block, dict), name
        assert required_block_keys <= set(block), name
        assert block["n_flights"] == 20
    assert attribution["errors"] == []
    best_id = attribution["candidate_id"]
    by_id = {c["candidate_id"]: c for c in gen["candidates"]}
    best = by_id[best_id]
    assert best["is_finalist"] and best["flown"]
    # combined = en iyi finalistin kendi değerlendirmesi + güvenlik özeti.
    assert attribution["combined"]["n_flights"] == best["eval_rows_summary"]["n_flights"]
    assert attribution["combined"]["safety_ok"] == best["screening"]["safety"]["ok"]
    assert attribution["combined"]["vetoes"] == best["screening"]["veto_reasons"]
    # champion bloğu: şampiyon uçuş özeti (safety_ok=True, veto yok).
    assert attribution["champion"]["safety_ok"] is True and attribution["champion"]["vetoes"] == []
    # airframe_only (gövde yalnız) daha ucuz yakıt: autopilot farkı = combined − airframe_only (bad modda
    # aday otopilot yakıtı bozuyor → combined > airframe_only).
    assert attribution["airframe_only"]["fuel_per_nm_kg"] < attribution["combined"]["fuel_per_nm_kg"]
    # Diğer finalistler: yalnız combined; diğer bloklar None.
    for c in gen["candidates"]:
        if c["is_finalist"] and c["flown"] and c["candidate_id"] != best_id:
            assert c["attribution"] is not None
            assert set(c["attribution"]) == {"combined", "airframe_only", "autopilot_only", "champion"}
            assert c["attribution"]["combined"]["n_flights"] == 20
            assert c["attribution"]["airframe_only"] is None
            assert c["attribution"]["autopilot_only"] is None
            assert c["attribution"]["champion"] is None
    # En iyi finalist = umut veren yokken _best_finalist kuralı (delta, empty, index).
    flown = [c for c in gen["candidates"] if c["is_finalist"] and c["flown"]]
    expected_best = min(
        flown,
        key=lambda c: (
            c["screening"]["fuel_delta_kg_per_nm"],
            c["empty_kg"],
            c["index"],
        ),
    )
    assert best_id == expected_best["candidate_id"]
    # Atıf çağrıları (2) + 5 değerlendirme çağrısı = 7; atıf bütçesi 40 uçuş.
    # Ön eleme ayrı bütçe kalemi (14×4=56 satır, fake prescreen run_fn çağırmaz).
    assert len(calls) == 7
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "attribution": 40, "confirm": 0, "prescreen": 56,
    }
    assert gen["flights"] == 196
    assert gen["prescreen"]["flights"] == 56 and gen["prescreen"]["full"] == 56
    # Atıf hata yolu: airframe_only koşumu patlarsa blok None + errors kaydı, nesil devam eder.
    def fail_attr(call: dict[str, Any]) -> bool:
        return _call_kind(call) == "attribution_airframe_only"

    report2, _ = run_fake(
        tmp_path / "attr_err", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="bad", fail_predicate=fail_attr, workers=1, synth_workers=1,
    )
    gen2 = report2["generations"][0]
    attr2 = gen2["attribution"]
    assert attr2["airframe_only"] is None and len(attr2["errors"]) == 1
    assert "sahte run patladi" in attr2["errors"][0]
    assert any(e["stage"] == "attribution_airframe_only" for e in report2["errors"])
    assert attr2["autopilot_only"] is not None  # diğer blok yine dolu
    assert gen2["status"] == "ok"


def test_archive_add_dedupe_sort_and_cap(tmp_path: Path) -> None:
    loop = w12_loop._W12Loop(
        root=tmp_path, n_generations=1, count=1, base_seed=0, max_minutes=0.0,
        layout="conventional", workers=1, synth_workers=1, cruise_speedup=1.0,
        propose_fn=None, screen_fn=None, synthesize_fn=None, run_fn=None, resume=False,
    )

    def entry(fp: str, score: float, promoted: bool = False) -> dict[str, Any]:
        return {
            "fingerprint": fp, "genes": {}, "x": [0.5] * 10, "aircraft_def": {},
            "autopilot_def": {}, "gen": 0, "eval_full_rate": 1.0, "fuel_per_nm_kg": 3.0,
            "empty_kg": 6400.0, "promoted": promoted, "score": score,
        }

    loop._archive_add(entry("fp-a", 5.0))
    loop._archive_add(entry("fp-b", 2.0))
    loop._archive_add(entry("fp-c", 9.0))
    assert [e["fingerprint"] for e in loop.archive] == ["fp-b", "fp-a", "fp-c"]  # skor küçük iyi
    # Aynı parmak izi daha iyi skorla gelirse kaydı günceller (tekilleştirme).
    loop._archive_add(entry("fp-a", 1.0))
    assert [e["fingerprint"] for e in loop.archive] == ["fp-a", "fp-b", "fp-c"]
    # Daha kötü skor mevcut kaydı ezmez; promoted bayrağı birleştirilir.
    loop._archive_add(entry("fp-b", 8.0))
    assert next(e for e in loop.archive if e["fingerprint"] == "fp-b")["score"] == 2.0
    loop._archive_add(entry("fp-b", 8.0, promoted=True))
    merged = next(e for e in loop.archive if e["fingerprint"] == "fp-b")
    assert merged["promoted"] is True and merged["score"] == 2.0
    # En fazla ARCHIVE_MAX (24) kayıt; en iyi skorlar kalır.
    for index in range(40):
        loop._archive_add(entry(f"fp-{index:02d}", 100.0 + index))
    assert len(loop.archive) == w12_loop.ARCHIVE_MAX == 24
    scores = [e["score"] for e in loop.archive]
    assert scores == sorted(scores)
    assert scores[-1] <= 100.0 + 40  # en kötüler elendi
    # Geçersiz parmak izi eklenmez.
    before = len(loop.archive)
    loop._archive_add({"fingerprint": "", "score": 0.0})
    loop._archive_add({"score": 0.0})
    assert len(loop.archive) == before


def test_candidate_genome_sampling_cma_archive_fill_and_diversity() -> None:
    cma = W12CmaEs([0.5] * 10, sigma=CMA_SIGMA0)
    specs = w12_loop._sample_candidate_genomes(cma, [], 0, 43)
    assert len(specs) == 16
    assert [spec["source"] for spec in specs] == ["cma"] * 8 + ["archive"] * 4 + ["diversity"] * 4
    assert [spec["index"] for spec in specs] == list(range(16))
    # Arşiv boşken elitler CMA dağılımıyla doldurulur (archive_fill="cma").
    elites = specs[8:12]
    assert all(spec["archive_fill"] == "cma" and spec["parent_fingerprint"] is None for spec in elites)
    assert specs[0].get("archive_fill") is None and specs[0].get("parent_fingerprint") is None
    assert specs[4].get("archive_fill") is None  # CMA örnekleri elit alanı taşımaz
    # Tüm x'ler [0,1]^10; genler çözülmüş ve sınırlar içinde.
    for spec in specs:
        assert len(spec["x"]) == 10 and all(0.0 <= value <= 1.0 for value in spec["x"])
        assert set(spec["genes"]) == set(w12_loop.W12_GENE_KEYS)
        for key in w12_loop.W12_GENE_KEYS:
            low, high = w12_loop.W12_GENE_BOUNDS[key]
            assert low - 1e-9 <= spec["genes"][key] <= high + 1e-9
    # Determinizm: aynı cma + aynı tohum → birebir aynı örnekler.
    specs_again = w12_loop._sample_candidate_genomes(W12CmaEs([0.5] * 10, sigma=CMA_SIGMA0), [], 0, 43)
    assert specs == specs_again
    # Arşiv doluysa elitler arşiv genlerine tohumlu mutasyonla türetilir.
    archive = [
        {"fingerprint": f"fp-{i}", "x": [0.2 + 0.1 * i] * 10} for i in range(6)
    ]
    specs_filled = w12_loop._sample_candidate_genomes(
        W12CmaEs([0.5] * 10, sigma=CMA_SIGMA0), archive, 1, 43
    )
    filled_elites = specs_filled[8:12]
    assert [spec["parent_fingerprint"] for spec in filled_elites] == ["fp-0", "fp-1", "fp-2", "fp-3"]
    assert all(spec["archive_fill"] is None for spec in filled_elites)
    assert all(all(0.0 <= v <= 1.0 for v in spec["x"]) for spec in specs_filled)
    assert all(any(abs(v - 0.5) > 1e-6 for v in spec["x"]) for spec in specs_filled[8:])


def test_cma_es_contract_and_cma_update_per_generation(tmp_path: Path) -> None:
    cma = W12CmaEs([0.5] * 10, sigma=CMA_SIGMA0)
    assert cma.dim == 10 and cma.lam == CMA_LAMBDA == 8 and cma.mu == CMA_MU == 4
    rng = random.Random(123)
    xs = cma.ask(rng)
    assert len(xs) == 8 and all(len(x) == 10 and all(0.0 <= v <= 1.0 for v in x) for x in xs)
    before = cma.to_dict()
    assert before["generation"] == 0 and before["sigma"] == pytest.approx(0.25)
    update = cma.tell(xs, [float(i) for i in range(8)])
    after = cma.to_dict()
    assert set(update) == {"sigma", "norm_ps", "hsig", "generation", "mean"}
    assert update["generation"] == 1 and after["generation"] == 1
    assert after["mean"] != before["mean"] and after["sigma"] != before["sigma"]
    assert 1e-4 <= after["sigma"] <= 1.0
    assert all(0.0 <= value <= 1.0 for value in after["mean"])
    assert len(after["C"]) == 10 and len(after["C"][0]) == 10
    # Sıralama önemli: ters uygunluk ters yöne çeker.
    other = W12CmaEs([0.5] * 10, sigma=CMA_SIGMA0)
    other.tell(xs, [float(7 - i) for i in range(8)])
    assert other.to_dict()["mean"] != after["mean"]
    # Roundtrip ve deterministik örnekleme (aynı tohum aynı örnekler).
    restored = W12CmaEs.from_dict(json.loads(json.dumps(after)))
    assert restored.to_dict() == after
    assert cma.sample(random.Random(7), 3) == restored.sample(random.Random(7), 3)
    # Geniş sigma'da bile [0,1] kırpımı korunur.
    wide = W12CmaEs([0.0, 1.0] + [0.5] * 8, sigma=1.0)
    samples = wide.sample(random.Random(5), 20)
    assert all(all(0.0 <= v <= 1.0 for v in row) for row in samples)
    # Hatalar / varsayılan lambda-mu.
    older = W12CmaEs.from_dict({k: before[k] for k in ("mean", "sigma", "C", "pc", "ps", "generation")})
    assert older.to_dict()["lambda"] == CMA_LAMBDA and older.to_dict()["mu"] == CMA_MU
    with pytest.raises(TypeError):
        W12CmaEs.from_dict(["not", "dict"])  # type: ignore[arg-type]
    for missing in ("mean", "sigma", "C", "pc", "ps", "generation"):
        payload = {k: v for k, v in after.items() if k != missing}
        with pytest.raises(ValueError, match="zorunlu alan eksik"):
            W12CmaEs.from_dict(payload)
    bad_dim = dict(after)
    bad_dim["dim"] = 4
    with pytest.raises(ValueError):
        W12CmaEs.from_dict(bad_dim)
    bad_c = dict(after)
    bad_c["C"] = [[1.0, 0.0, 0.0]]
    with pytest.raises(ValueError):
        W12CmaEs.from_dict(bad_c)
    nan_mean = dict(after)
    nan_mean["mean"] = [float("nan")] * 10
    with pytest.raises(ValueError):
        W12CmaEs.from_dict(nan_mean)
    with pytest.raises(ValueError):
        W12CmaEs([0.5] * 10, sigma=0.0)
    with pytest.raises(ValueError):
        W12CmaEs([0.5] * 10, lam=1)
    with pytest.raises(ValueError):
        cma.sample(random.Random(1), -1)
    with pytest.raises(ValueError):
        cma.tell(xs[:3], [1.0, 2.0, 3.0])  # μ=4'ten az örnek
    with pytest.raises(ValueError):
        cma.tell(xs, [1.0] * 7)
    with pytest.raises(TypeError):
        cma.tell(xs, [True] * 8)
    with pytest.raises(ValueError):
        cma.tell(xs, [float("nan")] * 8)

    # Döngüde CMA her nesil yalnız kendi 8 örneğiyle güncellenir (gen başına 1 güncelleme).
    report, _ = run_fake(
        tmp_path / "cma_runtime", n_generations=2, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", workers=1, synth_workers=1,
    )
    for generation, record in enumerate(report["generations"]):
        assert record["cma_after"]["generation"] == generation + 1
        assert len(record["cma_after"]["mean"]) == 10
        assert record["cma_after"]["sigma"] != pytest.approx(CMA_SIGMA0) or generation > 0
        cma_candidates = [c for c in record["candidates"] if c["source"] == "cma"]
        assert len(cma_candidates) == 8
        assert all(isinstance(c["fitness"], (int, float)) for c in record["candidates"])
        # Uygunluk değerleri: uçan + güvenlik geçti → fuel_rel_delta; vetolu → 10+0.1·kod.
        for c in cma_candidates:
            if c["stage"] == "flown" and c["screening"]["safety"]["ok"]:
                assert c["fitness"] == pytest.approx(c["screening"]["fuel_rel_delta"])
            elif c["stage"] == "flown":
                assert c["fitness"] == pytest.approx(10.0 + 0.1 * len(c["screening"]["veto_reasons"]))
    state = _read_json(report["state_path"])
    assert state["cma"]["generation"] == 2
    assert state["cma"]["sigma"] == pytest.approx(report["generations"][-1]["cma_after"]["sigma"])


# ------------------------------------------------------------------ 5) determinizm / resume / bütçe


def test_determinism_two_fresh_runs_equal(tmp_path: Path) -> None:
    report_a, _ = run_fake(
        tmp_path / "a", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2, synth_workers=1,
    )
    report_b, _ = run_fake(
        tmp_path / "b", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2, synth_workers=1,
    )
    assert report_a["resumed"] is False and report_b["resumed"] is False
    assert strip_timing(report_a) == strip_timing(report_b)
    assert report_a["champion"] == report_b["champion"]
    assert report_a["generations"] == report_b["generations"] or (
        strip_timing(report_a["generations"]) == strip_timing(report_b["generations"])
    )
    # Farklı tohum farklı akış üretir (CMA/elit/çeşitlilik tohumları base_seed'e bağlı).
    report_c, _ = run_fake(
        tmp_path / "c", n_generations=1, count=20, base_seed=44, max_minutes=0.0,
        mode="good", workers=2, synth_workers=1,
    )
    assert strip_timing(report_c["generations"]) != strip_timing(report_a["generations"][:1])


def test_resume_equals_uninterrupted_and_terminal_resume_no_work(tmp_path: Path) -> None:
    full_report, _ = run_fake(
        tmp_path / "full", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2, synth_workers=1,
    )
    # 1 nesil koş, state'i kesilmiş gibi düzenle (next_generation=1, n_generations=2, terminal değil).
    root = tmp_path / "partial"
    partial_report, _ = run_fake(
        root, n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2, synth_workers=1,
    )
    assert partial_report["completed"] == 1 and partial_report["next_generation"] == 1
    state_path = root / "w12_state.json"
    state = _read_json(state_path)
    state["params"]["n_generations"] = 2
    state["next_generation"] = 1
    state["stopped_reason"] = ""
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    # Resume: argümanlar (99/99/999) state parametrelerine ÜSTÜN DEĞİL.
    resumed_report, calls = run_fake(
        root, n_generations=99, count=99, base_seed=999, max_minutes=0.0,
        resume=True, mode="good", workers=2, synth_workers=1,
    )
    assert resumed_report["resumed"] is True and partial_report["resumed"] is False
    assert resumed_report["params"]["n_generations"] == 2
    assert resumed_report["params"]["count"] == 20
    assert resumed_report["params"]["base_seed"] == 43
    assert resumed_report["completed"] == 2 and resumed_report["next_generation"] == 2
    assert resumed_report["stopped_reason"] == "completed"
    assert strip_timing(resumed_report) == strip_timing(full_report)
    # Resume yalnız gen 1'i koştu (eval_seed=1501).
    eval_seeds = [c["seed"] for c in calls if _call_kind(c) in ("eval_champion", "eval_finalist")]
    assert eval_seeds and set(eval_seeds) == {1501}
    # Terminal durumdaki state'e resume: yeni iş yok (çağrı yok), rapor yeniden yazılır.
    again, calls_again = run_fake(root, resume=True, mode="good", workers=2, synth_workers=1)
    assert calls_again == []
    assert again["resumed"] is True
    assert strip_timing(again) == strip_timing(full_report)
    assert (root / "w12_state.json").is_file() and (root / "w12_report.json").is_file()


def test_resume_state_errors_and_validation(tmp_path: Path) -> None:
    root = tmp_path / "base"
    report, _ = run_fake(
        root, n_generations=1, count=8, base_seed=43, max_minutes=0.0, mode="bad",
        workers=1, synth_workers=1,
    )
    state = _read_json(report["state_path"])
    # Eksik state → FileNotFoundError açık mesajla.
    missing = tmp_path / "missing"
    missing.mkdir()
    with pytest.raises(FileNotFoundError, match="w12_state.json bulunamadı"):
        run_fake(missing, resume=True, mode="bad", workers=1, synth_workers=1)
    # Bozuk JSON → ValueError ("okunamadı/bozuk").
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "w12_state.json").write_text("{bozuk", encoding="utf-8")
    with pytest.raises(ValueError, match="okunamadı/bozuk"):
        run_fake(corrupt, resume=True, mode="bad", workers=1, synth_workers=1)
    (corrupt / "w12_state.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="okunamadı/bozuk"):
        run_fake(corrupt, resume=True, mode="bad", workers=1, synth_workers=1)

    def expect_value_error(name: str, mutate: Any, match: str) -> None:
        case_root = tmp_path / name
        case_root.mkdir()
        payload = copy.deepcopy(state)
        mutate(payload)
        (case_root / "w12_state.json").write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            run_fake(case_root, resume=True, mode="bad", workers=1, synth_workers=1)

    expect_value_error("wrong_sv", lambda s: s.__setitem__("score_version", "w10-v1"), "score_version uyumsuz")
    expect_value_error("wrong_strategy", lambda s: s.__setitem__("strategy", "legacy"), "strateji uyumsuz")
    expect_value_error("wrong_schema", lambda s: s.__setitem__("schema", "w12_state/9"), "şema uyumsuz")
    expect_value_error("wrong_schema_v", lambda s: s.__setitem__("schema_version", 9), "şema sürümü uyumsuz")
    expect_value_error("missing_key", lambda s: s.pop("cma"), "zorunlu alanlar eksik")
    expect_value_error("bad_cma", lambda s: s.__setitem__("cma", {"mean": [0.5]}), "cma bloğu geçersiz")
    expect_value_error("bad_next", lambda s: s.__setitem__("next_generation", 5), "next_generation geçersiz")
    expect_value_error("bad_layout", lambda s: s["params"].__setitem__("layout", "flying_wing"), "layout desteklenmiyor")
    expect_value_error("bad_n", lambda s: s["params"].__setitem__("n_generations", 0), "n_generations geçersiz")
    expect_value_error("bad_flights", lambda s: s.__setitem__("flights_total", -1), "flights_total")


def test_max_minutes_time_budget_and_resume(tmp_path: Path) -> None:
    root = tmp_path / "budget"
    partial, _ = run_fake(
        root, n_generations=2, count=8, base_seed=43, max_minutes=0.0001, mode="good",
        workers=1, synth_workers=1,
    )
    assert partial["stopped_reason"] == "time_budget"
    assert partial["completed"] == 1 and partial["next_generation"] == 1
    assert partial["n_planned"] == 2 and partial["failed"] == 0
    state = _read_json(partial["state_path"])
    assert state["stopped_reason"] == "time_budget" and state["params"]["max_minutes"] == 0.0001
    # Resume taze bütçeyle sürer ve tamamlar; kesintisiz 2 nesil koşuyla aynı sonuç.
    continued, _ = run_fake(
        root, resume=True, mode="good", workers=1, synth_workers=1,
        max_minutes=0.0,  # resume'da state max_minutes=0.0001 kullanılır; nesil 1 hemen biter
    )
    assert continued["stopped_reason"] == "completed"
    assert continued["completed"] == 2 and continued["next_generation"] == 2
    state_after = _read_json(continued["state_path"])
    assert state_after["params"]["max_minutes"] == 0.0001  # state parametreleri korunur
    # Aynı parametrelerle kesintisiz koşu (max_minutes=0.0001 ilk nesilden sonra durmasın diye
    # max_minutes=0 ile aynı kök/tohumda ayrı koşu — state parametresi farklı olsa da nesil içeriği aynı).
    full, _ = run_fake(
        tmp_path / "unlimited", n_generations=2, count=8, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
    )
    assert strip_timing(continued)["generations"] == strip_timing(full)["generations"]
    assert strip_timing(continued)["champion"] == strip_timing(full)["champion"]


def test_parameter_validation_errors(tmp_path: Path) -> None:
    fake_run, _ = make_fake_run("good")
    base_kwargs = {
        "out_root": tmp_path / "invalid", "propose_fn": fake_propose, "screen_fn": fake_screen,
        "synthesize_fn": fake_synthesize, "run_fn": fake_run, "prescreen_fn": fake_prescreen,
        "workers": 1, "synth_workers": 1,
    }
    cases: list[tuple[str, dict[str, Any]]] = [
        ("layout", {"n_generations": 1, "count": 4, "layout": "flying_wing"}),
        ("n0", {"n_generations": 0, "count": 4}),
        ("n68", {"n_generations": 68, "count": 4}),
        ("count0", {"n_generations": 1, "count": 0}),
        ("seedneg", {"n_generations": 1, "count": 4, "base_seed": -1}),
        ("cruise0", {"n_generations": 1, "count": 4, "cruise_speedup": 0.0}),
        ("maxnan", {"n_generations": 1, "count": 4, "max_minutes": float("nan")}),
        ("n_type", {"n_generations": "2", "count": 4}),
        ("n_bool", {"n_generations": True, "count": 4}),
    ]
    for name, kwargs in cases:
        with pytest.raises((ValueError, TypeError), match="."):
            w12_loop.run_w12_generations(**base_kwargs, **kwargs)
    with pytest.raises(ValueError):
        w12_loop.run_w12_generations(n_generations=1, count=4, **{**base_kwargs, "synth_workers": 0})
    with pytest.raises(ValueError):
        w12_loop.run_w12_generations(n_generations=1, count=4, **{**base_kwargs, "workers": 0})
    # layout=None → conventional kabul edilir.
    report, _ = run_fake(
        tmp_path / "layout_none", n_generations=1, count=4, base_seed=43, max_minutes=0.0,
        mode="bad", layout=None, workers=1, synth_workers=1,
    )
    assert report["params"]["layout"] == "conventional"


# ------------------------------------------------------------------ 6) işçi çözümü


def test_resolve_workers_and_synth_workers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(EVO_WORKERS_ENV, raising=False)
    monkeypatch.delenv(w12_loop.W12_SYNTH_WORKERS_ENV, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 28)
    assert resolve_workers() == 24
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    assert resolve_workers() == 1
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert resolve_workers() == 1
    # EVO_WORKERS geçerli → onu kullanır; 0 / negatif / geçersiz / boş → CPU kuralına düşer.
    monkeypatch.setattr(os, "cpu_count", lambda: 28)
    for raw, expected in (("3", 3), (" 7 ", 7), ("0", 24), ("-2", 24), ("abc", 24), ("", 24), ("1.5", 24)):
        monkeypatch.setenv(EVO_WORKERS_ENV, raw)
        assert resolve_workers() == expected, raw
    # Açık değer önceliklidir (ortamı yok sayar).
    monkeypatch.setenv(EVO_WORKERS_ENV, "3")
    assert resolve_workers(5) == 5
    for bad in (0, -1, True, "3", 1.5, False):
        with pytest.raises(ValueError):
            resolve_workers(bad)  # type: ignore[arg-type]
    # W12_SYNTH_WORKERS: 1..8; geçersiz/0 yok sayılır → resolve_workers() (≤ 8).
    monkeypatch.setenv(EVO_WORKERS_ENV, "2")
    assert w12_loop.resolve_synth_workers() == 2
    for raw, expected in (("1", 1), ("2", 2), ("20", 8), ("0", 2), ("abc", 2), ("-3", 2), ("", 2)):
        monkeypatch.setenv(w12_loop.W12_SYNTH_WORKERS_ENV, raw)
        assert w12_loop.resolve_synth_workers() == expected, raw
    monkeypatch.setenv(w12_loop.W12_SYNTH_WORKERS_ENV, "5")
    monkeypatch.setenv(EVO_WORKERS_ENV, "12")
    assert w12_loop.resolve_synth_workers() == 5  # synth env öncelikli
    assert w12_loop.resolve_synth_workers(1) == 1
    assert w12_loop.resolve_synth_workers(12) == 8
    for bad in (0, -1, True, "2", 1.5):
        with pytest.raises(ValueError):
            w12_loop.resolve_synth_workers(bad)  # type: ignore[arg-type]
    assert 1 <= w12_loop.resolve_synth_workers(3) <= 8
    # Döngü workers değerini run_fn'e geçirir (açık değer).
    _report, calls = run_fake(
        tmp_path / "workers", n_generations=1, count=4, base_seed=43, max_minutes=0.0,
        mode="bad", workers=5, synth_workers=1,
    )
    assert calls and all(call["workers"] == 5 for call in calls)


# ------------------------------------------------------------------ 7) CLI


def _fake_w12_report(root: Path, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "strategy": "w12",
        "score_version": "w12-v1",
        "schema": "w12_report/1",
        "params": {"n_generations": 1, "count": 4, "base_seed": 43},
        "n_planned": 1,
        "completed": 1,
        "failed": 0,
        "next_generation": 1,
        "resumed": False,
        "stopped_reason": "completed",
        "errors": [],
        "safety_pass_rate": 0.5,
        "safety_finalists": {"total": 2, "passed": 1},
        "distinct_airframes_flown": 3,
        "flights_total": 140,
        "flight_budget": 140,
        "flight_budget_breakdown": {"base": 100, "attribution": 40, "confirm": 0, "prescreen": 0},
        "elapsed_s": 1.25,
        "champion": {
            "generation": 0, "origin": "base", "candidate_id": None,
            "empty_kg": 6400.0, "fingerprint": "abc123def4567890",
        },
        "generations": [
            {
                "generation": 0, "status": "ok", "promoted": False, "flights": 140,
                "wall_s": 1.2, "counts": {"sampled": 16, "synthesized_ok": 16, "finalists": 4, "flown": 4},
                "champion_flight": {"summary": {"full_rate": 0.9}},
            }
        ],
        "state_path": str(root / "w12_state.json"),
        "report_path": str(root / "w12_report.json"),
        "events_path": str(root / "w12_events.jsonl"),
    }
    payload.update(overrides)
    return payload


def test_cli_w12_dry_run_and_rejections(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "dry"
    root.mkdir()
    code = cli.main(
        ["run-gens", "--n", "2", "--count", "20", "--root", str(root), "--dry-run"]
    )
    out = capsys.readouterr().out
    assert code == cli.EXIT_OK == 0
    assert "W12 evrim koşum planı" in out
    assert "Strateji         : w12 (score_version=w12-v1)" in out
    assert "Nesil sayısı     : 2" in out
    assert "eval_seed = 1500+g" in out and "gen_000:1500" in out and "gen_001:1501" in out
    assert "Onay havuzu      : confirm_seed = 5000+15g (+7 ikinci 250)" in out
    assert "gen_000:5000+7" in out and "gen_001:5015+7" in out
    assert "Süre bütçesi     : 30 dk" in out
    assert "Süre bütçesi     : sınırsız" not in out
    assert "Sentez tohumları : 1000 + g (nesil içi TÜM adaylar aynı ayar havuzu)" in out
    assert "1000–1299 bandı" in out
    assert "((g·40" not in out  # eski aday-başına tohum formülü kalktı
    assert (
        "Aday akışı       : 16 aday = 8 CMA-ES + 4 arşiv/elit + 4 çeşitlilik → screen → "
        "sentez (ortak havuz) → uçuş ön elemesi (ilk 4 senaryo) → 4 finalist"
    ) in out
    assert (
        "Ön eleme         : finalist sırası = (kaza+sert iniş az, 4/4 full, "
        "ortak-havuz objective, aday sırası); bütçe n_ok×4 ≤ 64 uçuş/nesil"
    ) in out
    assert (
        "Uçuş bütçesi     : nesil başına 100 (5×20) + atıf 40 + ön eleme ≤ 64 (n_ok×4) "
        "+ onay 0/500/1000"
    ) in out
    assert "python -m orchestrator.cli run-gens --strategy w12 --n 2 --count 20 --seed 43" in out
    assert not (root / "w12_state.json").exists()
    assert not (root / "run_state.json").exists()
    assert not (root / "w12_events.jsonl").exists()
    assert not (root / "artifacts").exists()

    # --no-early-stop yok sayılır (dry-run'da bilgi satırı; gerçek koşuda stderr notu).
    code_es = cli.main(
        ["run-gens", "--n", "1", "--dry-run", "--no-early-stop", "--max-minutes", "0",
         "--root", str(root)]
    )
    out_es = capsys.readouterr().out
    assert code_es == cli.EXIT_OK
    assert "yok sayılır" in out_es and "Süre bütçesi     : sınırsız (--max-minutes 0)" in out_es
    # --resume + eksik state dry-run notu.
    code_res = cli.main(
        ["run-gens", "--n", "1", "--dry-run", "--resume", "--root", str(root)]
    )
    out_res = capsys.readouterr().out
    assert code_res == cli.EXIT_OK
    assert "Sürdürme         : --resume açık" in out_res and "(YOK — --resume hata verir)" in out_res

    # Açık hatalar (çıkış 2 + Türkçe mesaj).
    error_cases = [
        (["--layout", "flying_wing"], "yalnız konvansiyonel aile"),
        (["--no-paired"], "--no-paired"),
        (["--init-from", "X"], "--init-from"),
        (["--base-fallback"], "--base-fallback"),
        (["--n", "0"], "--n 1..67"),
        (["--n", "68"], "--n 1..67"),
        (["--count", "0"], "--count en az 1"),
        (["--workers", "0"], "workers pozitif tamsayı"),
    ]
    for extra, needle in error_cases:
        args = ["run-gens", "--root", str(root)] + extra
        if "--dry-run" not in args:
            args.append("--dry-run")
        code_bad = cli.main(args)
        captured = capsys.readouterr()
        assert code_bad == cli.EXIT_ERROR == 2, extra
        assert needle in captured.out, (extra, captured.out)
    assert not (root / "w12_state.json").exists()


def test_cli_w12_runs_fake_loop_and_legacy_routes_to_multigen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from orchestrator import multigen

    # 1) --strategy legacy → multigen.run_generations (w12 çağrılmaz).
    legacy_calls: list[dict[str, Any]] = []

    def fake_legacy(**kwargs: Any) -> dict[str, Any]:
        legacy_calls.append(kwargs)
        root = Path(kwargs.get("out_root", tmp_path))
        return {
            "strategy": "legacy",
            "score_version": "w10-v1",
            "n_planned": 1,
            "completed": 1,
            "failed": 0,
            "paired": True,
            "early_stop": True,
            "init_from": None,
            "cruise_speedup": 1.0,
            "generations": [],
            "champion": None,
            "errors": [],
            "plateau": {"status": "insufficient", "note": "yetersiz veri"},
            "stopped_reason": "completed",
            "wall_s": 0.1,
            "events_path": str(root / "artifacts" / "gen_events.jsonl"),
            "epoch_times": [],
            "epoch_times_path": str(root / "epoch_times.json"),
            "report_path": str(root / "run_generations_report.json"),
            "state_path": str(root / "run_state.json"),
        }

    def forbidden_w12(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("legacy çağrısında w12 yolu çalışmamalı")

    monkeypatch.setattr(multigen, "run_generations", fake_legacy)
    monkeypatch.setattr(w12_loop, "run_w12_generations", forbidden_w12)
    code_legacy = cli.main(
        ["run-gens", "--strategy", "legacy", "--n", "1", "--count", "1", "--workers", "4",
         "--root", str(tmp_path / "legacy")]
    )
    out_legacy = capsys.readouterr().out
    assert code_legacy == cli.EXIT_OK
    assert len(legacy_calls) == 1
    assert legacy_calls[0]["workers"] == 4
    assert legacy_calls[0]["n_generations"] == 1
    assert "Durum dosyası" in out_legacy
    assert not (tmp_path / "legacy" / "w12_state.json").exists()

    # 2) Varsayılan (w12) → run_w12_generations; kalanlar CLI çağrısına geçer.
    w12_calls: list[dict[str, Any]] = []

    def fake_w12(**kwargs: Any) -> dict[str, Any]:
        w12_calls.append(kwargs)
        return _fake_w12_report(Path(str(kwargs["out_root"])))

    monkeypatch.setattr(w12_loop, "run_w12_generations", fake_w12)
    root_w12 = tmp_path / "w12_run"
    code_w12 = cli.main(
        ["run-gens", "--n", "3", "--count", "5", "--seed", "7", "--workers", "6",
         "--cruise-speedup", "2", "--max-minutes", "12", "--no-early-stop",
         "--root", str(root_w12)]
    )
    captured = capsys.readouterr()
    assert code_w12 == cli.EXIT_OK
    assert len(w12_calls) == 1
    kwargs = w12_calls[0]
    assert kwargs["n_generations"] == 3 and kwargs["count"] == 5 and kwargs["base_seed"] == 7
    assert kwargs["max_minutes"] == 12.0 and kwargs["resume"] is False
    assert kwargs["layout"] is None and kwargs["workers"] == 6 and kwargs["cruise_speedup"] == 2.0
    assert Path(kwargs["out_root"]) == root_w12
    assert "yok sayıldı" in captured.err  # --no-early-stop stderr notu
    assert "W12 evrim koşumu tamamlandı" in captured.out
    assert "Strateji         : w12 (score_version=w12-v1)" in captured.out
    assert "Plan / sonuç     : 1 nesil → 1 tamam, 0 hata" in captured.out
    assert "gen_000: held" in captured.out
    assert "Güvenlik geçen   : %50.0 (1/2)" in captured.out
    assert "Uçan farklı gövde: 3" in captured.out
    assert "Uçuş / bütçe     : 140 / 140 (taban 100, atıf 40, ön eleme 0, onay 0)" in captured.out
    assert "Durma nedeni     : completed" in captured.out

    # 3) base_failed → çıkış 2.
    monkeypatch.setattr(
        w12_loop, "run_w12_generations",
        lambda **kwargs: _fake_w12_report(Path(str(kwargs["out_root"])), stopped_reason="base_failed",
                                          errors=[{"generation": 0, "stage": "eval_champion",
                                                   "config": "g000-champion", "error": "patladi"}]),
    )
    code_failed = cli.main(["run-gens", "--n", "1", "--count", "1", "--root", str(root_w12)])
    out_failed = capsys.readouterr().out
    assert code_failed == cli.EXIT_ERROR == 2
    assert "Durma nedeni     : base_failed" in out_failed
    assert "Hata listesi     : 1 hata" in out_failed
    assert "eval_champion" in out_failed and "patladi" in out_failed


def test_cli_w12_resume_missing_state_and_status_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # --resume eksik state → çıkış 2 + Türkçe "w12_state.json bulunamadı".
    missing = tmp_path / "missing"
    missing.mkdir()
    code = cli.main(["run-gens", "--resume", "--root", str(missing)])
    out = capsys.readouterr().out
    assert code == cli.EXIT_ERROR == 2
    assert "Hata:" in out and "w12_state.json bulunamadı" in out
    assert not (missing / "w12_state.json").exists()

    # status --root: w12_state.json olan kökte özet basar (rapor dosyası olmadan state'ten).
    root = tmp_path / "state_only"
    root.mkdir()
    state = {
        "schema": "w12_state/1",
        "schema_version": 1,
        "strategy": "w12",
        "score_version": "w12-v1",
        "params": {"n_generations": 2, "count": 20, "base_seed": 43},
        "next_generation": 1,
        "champion": {
            "generation": 0, "origin": "candidate", "candidate_id": "g000-c07",
            "empty_kg": 6450.5, "fingerprint": "abcdef0123456789",
        },
        "generations": [
            {"generation": 0, "status": "ok", "promoted": True,
             "champion_flight": {"summary": {"full_rate": 0.95}}}
        ],
        "flights_total": 640,
        "flight_budget": 640,
        "distinct_airframes_flown": 5,
        "stopped_reason": "time_budget",
    }
    (root / "w12_state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    code_status = cli.main(["status", "--root", str(root)])
    out_status = capsys.readouterr().out
    assert code_status == cli.EXIT_OK == 0
    assert "W12 evrim durumu" in out_status and "w12_state.json" in out_status
    assert "Strateji          : w12 (score_version=w12-v1)" in out_status
    assert "Tamamlanan/planlanan: 1 / 2" in out_status
    assert "Şampiyon          : gen_000/g000-c07 (empty_kg=6450.50" in out_status
    assert "Son nesil kararları: gen_000=promoted/full 0.95" in out_status
    assert "Uçuşlar           : 640 / bütçe 640" in out_status
    assert "Uçan farklı gövde : 5" in out_status
    assert "W12 durumu        : time_budget" in out_status

    # Rapor dosyası da varsa (state kopyası): status yine çalışır; terminal olmayan durum notu.
    report = _fake_w12_report(root, stopped_reason="", next_generation=1)
    (root / "w12_report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    code_status2 = cli.main(["status", "--root", str(root)])
    out_status2 = capsys.readouterr().out
    assert code_status2 == cli.EXIT_OK
    assert "Strateji          : w12 (score_version=w12-v1)" in out_status2
    assert "Tamamlanan/planlanan: 1 / 1" in out_status2
    assert "W12 durumu        : devam ediyor / kesintiye uğramış (--resume)" in out_status2
    # Yalnız rapor dosyası olan kök: satır rapor yolunu gösterir.
    report_only = tmp_path / "report_only"
    report_only.mkdir()
    (report_only / "w12_report.json").write_text(
        json.dumps(_fake_w12_report(report_only), ensure_ascii=False), encoding="utf-8"
    )
    code_status3 = cli.main(["status", "--root", str(report_only)])
    out_status3 = capsys.readouterr().out
    assert code_status3 == cli.EXIT_OK
    assert "w12_report.json" in out_status3
    assert "W12 durumu        : completed" in out_status3


# ------------------------------------------------------------------ 8) sürüm engeli / legacy


def test_score_version_gate_and_legacy_report_strategy_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from orchestrator import multigen, run0

    with pytest.raises(ValueError, match="uyumsuz"):
        w12_sel.ensure_compatible_score_version("w10-v1", "w12-v1")
    w12_sel.ensure_compatible_score_version({"score_version": "w12-v1"}, {"score_version": "w12-v1"})
    w12_sel.ensure_compatible_score_version("w10-v1", "w10-v1")

    # Legacy (W10) sürücü: stub koşumla rapor strategy="legacy" + score_version="w10-v1" taşır.
    created: list[Any] = []

    class _StubRunner:
        def __init__(self, workers: int = 5) -> None:
            self.workers = workers
            created.append(self)

        def run(self, scenarios: list[dict], tag: str, autopilot_def: dict,
                use_twin_commands: bool = False, aircraft_def: dict | None = None,
                **kwargs: Any) -> list[dict]:
            del tag, autopilot_def, use_twin_commands, aircraft_def, kwargs
            return [
                {
                    "scenario_id": str(item["scenario_id"]),
                    "tier": "tier1",
                    "outcome": "full_success",
                    "max_g": 1.5,
                    "max_g_land": 1.5,
                    "max_g_flight": 1.5,
                    "failure_reasons": [],
                    "tailstrike": False,
                }
                for item in scenarios
            ]

    def stub_run_flight(scenario: dict, autopilot_def: dict, *,
                        telemetry_path: Path | None = None, **kwargs: Any) -> dict:
        del autopilot_def, kwargs
        if telemetry_path is not None:
            telemetry_path.write_text(
                "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
                "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
                "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
                "0.0200,0.0000,0.3000,1.2000,3.4000\n",
                encoding="utf-8",
            )
        return {
            "outcome": "failure", "reasons": ["crash"], "max_g": 9.9,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    monkeypatch.setattr(run0, "Tier1Runner", _StubRunner)
    monkeypatch.setattr(run0, "run_flight", stub_run_flight)
    monkeypatch.setenv(EVO_WORKERS_ENV, "4")
    # _StubRunner her koşumda tam başarı döndürür → gen0 taban %100, gen1 aday %100 → held/promoted fark etmez.
    report = multigen.run_generations(
        n_generations=2, count=4, base_seed=101, out_root=tmp_path / "legacy", workers=3
    )
    assert report["strategy"] == "legacy"
    assert report["score_version"] == "w10-v1"
    assert created and all(runner.workers == 3 for runner in created)  # işçi sayısı aktarıldı
    report_file = tmp_path / "legacy" / "run_generations_report.json"
    assert report_file.is_file()
    on_disk = _read_json(report_file)
    assert on_disk["strategy"] == "legacy" and on_disk["score_version"] == "w10-v1"
    # Eski/yeni skor aynı raporda karşılaştırılamaz.
    with pytest.raises(ValueError, match="uyumsuz"):
        w12_sel.ensure_compatible_score_version(on_disk, {"score_version": "w12-v1"})
    with pytest.raises(ValueError):
        multigen.run_generations(n_generations=1, count=2, out_root=tmp_path / "bad", workers=0)
