"""W12 D3 A5 — evrim döngüsü (``orchestrator/w12_loop.py``, ``w12_cma.py``, ``workers.py``).

Sahte ``propose_airframe`` / ``screen_definition`` / ``synthesize_autopilot`` /
``run_generation`` enjeksiyonlarıyla (gerçek aerosandbox/JSBSim/sentez yok;
tamamı hızlıdır) sınananlar:

* aday akışı/sıra (16 = 8 CMA + 4 arşiv/elit + 4 LHS; tohum bantları; ortak
  sentez tohumu ``1000 + g + 10·ofset``; **D3.1 tohum ofseti** ``base_seed mod 43``
  — 43 → ofset 0, 47 → sentez 1040+g / eval 1520+g / onay 5008+15g; uçuş ön
  elemesi ``prescreen_fn`` — 20'lik havuzdan 12 senaryo (grid 0–9 + MC 12,17;
  D3.2 ayrı tohum, W12.3 iniş uyumlu sıra); ``run_fn``
  çağrı sözleşmesi — CRN ortak senaryolar, slim bayraklar),
* **D3.1 adil kıyas (``fair_incumbent``):** her finalist için şampiyon gövde +
  adayın sentezli AP'si ile ek koşum; değerlendirme/umut veren/onay bu adil
  tabana göre (``evaluation_vs_champion`` bilgi); bütçe
  ``{base, fair_incumbent, attribution(1×count), prescreen, confirm}``; onayda
  şampiyon tarafı ``confirm/<r>/fair_incumbent``; attribution blokları
  ``airframe/autopilot/same_autopilot`` + ``baseline``, ``autopilot_only`` fair
  satırlarını yeniden kullanır,
* eleme yolları (``propose_failed`` / ``screen_failed`` / ``duplicate_fingerprint``
  + jitter / ``synth_failed`` / ``flight_error``; istisna → ``errors`` kaydı;
  gen 0 şampiyon uçuşu → ``stopped_reason="base_failed"``) + D3.1 fitness
  farklılaştırması (düz 75 yığılması yok: 60 + cezalar / ``_objective_norm_ranks``),
* seçim/onay (20 çiftte ``evaluate_promotion``; umut veren tanımı; en iyi seçim;
  250 → 500 kademesi; 250'de doğrudan promoted / held; ``held`` → şampiyon sabit;
  uçuş bütçesi 100 + adil taban 80 + atıf 20 + ön eleme ≤192 (n_ok×12) +
  onay 0/500/1000),
* katkı ayrıştırması (en iyi finalistte 4 blok; diğerlerinde yalnız combined),
* arşiv / CMA-ES güncellemesi / ``W12CmaEs`` sözleşmesi,
* determinizm, resume (kesintisizle aynı; terminal resume iş yapmaz; eksik/bozuk/
  yanlış sürüm hataları; state parametreleri argümanlara üstün; ``max_minutes`` →
  ``time_budget`` + resume),
* işçi çözümü (``resolve_workers`` / ``EVO_WORKERS``; ``resolve_synth_workers`` /
  ``W12_SYNTH_WORKERS`` ≤ 8),
* CLI (``--strategy`` varsayılanı w12; legacy yönlendirmesi; w12 dry-run; açık
  hatalar; ``status --root`` w12 özeti; ``--resume`` eksik state → çıkış 2),
* sürüm engeli (w12 report/state/events → ``w12-v2``; legacy rapor → ``w10-v1``;
  ``ensure_compatible_score_version("w10-v1", "w12-v2")`` → ``ValueError``).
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
    """Sahte sentez (W12.2: TABAN GÖVDE ile çağrılır; morph_genes içermeyebilir).

    Eski aday-gövde filtresi (camber > 0.038 → fail) yalnız ``morph_genes``
    varsa uygulanır; taban tanımda (morph_genes yok) sentez başarılı döner.
    """
    del base_autopilot
    morph = aircraft_def.get("morph_genes") or {}
    camber = float(morph.get("camber", 0.01))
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
        "td_speed_error_kt": 3.0,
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
    role: str = "other",
) -> list[dict]:
    """Sahte uçuş özetleri (D3.1 adil kıyas: ``role="fair_incumbent"`` = şampiyon gövde + aday AP).

    "good"/"held250" değerlendirmesinde iki taraf da adayın sentezli AP'sini
    kullandığından kazanç ``af(gövde) + 0.015``dir; iki taraf arasındaki fark yalnız
    gövde terimidir (``af(aday ws) − af(şampiyon ws)``). "ladder"/"bad"/
    "held250_confirm" dallarında adil taban eski "champion" tarafı gibi davranır
    (``synth_side = is_synth and not fair``): onay havuzunda aday sentezli AP ile
    anlamlı gerilerken taban sabit kalır.
    """
    rows: list[dict] = []
    wingspan = float(aircraft_def["geometry"]["wingspan_m"])
    is_synth = str(autopilot_def.get("name", "")).startswith("w12-fake")
    is_fair = role == "fair_incumbent"
    synth_side = is_synth and not is_fair
    base_fuel = 3.2
    if mode == "ladder":
        gain_factor = 0.00625 if synth_side else 0.0
    elif mode == "bad":
        gain_factor = -0.05 if synth_side else 0.02  # aday (adil tabana göre) daha kötü
    elif mode == "held250_confirm":
        gain_factor = -0.05 if synth_side else 0.0  # onay havuzunda aday anlamlı gerileme
    else:  # good / held250 (değerlendirme): adil kıyas — +0.015 iki tarafta da var
        af = 0.08 * max(0.0, min(1.0, (wingspan - 9.96) / (11.0 - 9.96)))
        gain_factor = af + (0.015 if is_synth else 0.0)
    for index, scenario in enumerate(scenarios):
        alter = 1.0 if index % 2 == 0 else -1.0
        if mode == "ladder":
            fuel = base_fuel * (1.0 - gain_factor) + (0.2 * alter if synth_side else 0.0)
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
        role = "fair_incumbent" if "fair_incumbent" in parts else "other"
        rows = _rows_for(
            list(kwargs["scenarios"]),
            aircraft_def=kwargs["aircraft_def"],
            autopilot_def=kwargs["autopilot_def"],
            mode=row_mode,
            role=role,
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
    run_wrapper = kwargs.pop("run_wrapper", None)
    if run_wrapper is not None:
        fake_run = run_wrapper(fake_run)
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
    """``run_fn`` çağrısının türü (D3.1: + ``fair_incumbent``; onayda ``confirm_fair_incumbent``)."""
    parts = call["parts"]
    if "confirm" in parts:
        if "candidate" in parts:
            return "confirm_candidate"
        if "fair_incumbent" in parts:
            return "confirm_fair_incumbent"
        if "anchor" in parts:
            return "confirm_anchor"
        return "confirm_champion"
    if "attribution" in parts:
        return "attribution_airframe_only" if "airframe_only" in parts else "attribution_autopilot_only"
    if "fair_incumbent" in parts:
        return "fair_incumbent"
    if "champion" in parts:
        return "eval_champion"
    if "w12" in parts and any(p.startswith("g0") and "-c" in p for p in parts):
        return "eval_finalist"
    return "other"


# ------------------------------------------------------------------ 1) akış ve sözleşmeler


@pytest.fixture(autouse=True)
def _fixed_candidate_mix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bu dosya döngünün işleyişini sabit bir aday kümesiyle sınar.

    Sahte koşunun kaç adayı elediği aday dağılımına ve gen kutusuna bağlıdır;
    üretimdeki değerlerin testi ``test_w12_12_coevolution.py`` içindedir.
    """
    monkeypatch.setitem(w12_loop.W12_GENE_BOUNDS, "wing_area_m2", (22.0, 36.0))
    monkeypatch.setattr(w12_loop, "CMA_CANDIDATES", 8)
    monkeypatch.setattr(w12_loop, "ARCHIVE_CANDIDATES", 4)
    monkeypatch.setattr(w12_loop, "DIVERSITY_CANDIDATES", 4)


def test_constants_seed_bands_and_helpers() -> None:
    assert w12_loop.FINALISTS == 4
    assert w12_loop.ARCHIVE_MAX == 24
    assert w12_loop.W12_MAX_GENERATIONS == 67
    assert w12_loop.MAX_STEP == 0.10
    assert w12_loop.W12_SYNTH_SEED_BASE == 1000
    # W12.1: sentez tohumu üst sınırı 1299 → 1486 (1000 + 66 + 42·10 ofsetli bant).
    assert w12_loop.W12_SYNTH_SEED_MIN == 1000 and w12_loop.W12_SYNTH_SEED_MAX == 1486
    assert w12_loop.W12_SEED_OFFSET_MOD == 43
    assert w12_loop.SYNTH_SEED_OFFSET_STRIDE == 10
    assert w12_loop.EVAL_SEED_OFFSET_STRIDE == 5
    assert w12_loop.CONFIRM_SEED_OFFSET_STRIDE == 2
    # W12.3 iniş uyumlu ön eleme: 20'lik havuzdan 12 senaryo (grid 0–9 + MC 12,17).
    assert w12_loop.PRESCREEN_POOL_SIZE == 20
    assert w12_loop.PRESCREEN_SCENARIO_INDICES == (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17)
    assert w12_loop.PRESCREEN_SCENARIOS == 12 == len(w12_loop.PRESCREEN_SCENARIO_INDICES)
    assert w12_loop.PRESCREEN_TASK_TIMEOUT_S == 180.0
    assert w12_loop.W12_EVAL_SEED_BASE == 1500
    assert w12_loop.W12_CONFIRM_SEED_BASE == 5000
    assert len(w12_loop.W12_GENE_KEYS) == 11 == CMA_DIM
    # D3.1 fitness sabitleri: düz 75 yığılması kalktı — finalist olmayan sentez-ok
    # aday 60 + 25·(1−full_rate) + 8·(crash+hard) + 6·obj_norm + 0.001·index;
    # sentez-fail 100 + 5·obj_norm; ekran 150 +; öneri 200 +.
    assert w12_loop.W12_FITNESS_NOT_FINALIST == 60.0
    assert w12_loop.W12_FITNESS_NOT_FINALIST_FULL_PENALTY == 25.0
    assert w12_loop.W12_FITNESS_NOT_FINALIST_CRASH_PENALTY == 8.0
    assert w12_loop.W12_FITNESS_NOT_FINALIST_OBJ_PENALTY == 6.0
    assert w12_loop.W12_FITNESS_SYNTH_FAILED == 100.0
    assert w12_loop.W12_FITNESS_SYNTH_FAILED_OBJ_PENALTY == 5.0
    assert w12_loop.W12_FITNESS_SCREEN_FAILED == 150.0
    assert w12_loop.W12_FITNESS_PROPOSE_FAILED == 200.0
    assert w12_loop.W12_FITNESS_INDEX_TIEBREAK == 0.001
    # Tohum ofseti: offset = base_seed mod 43 (43 → 0 varsayılan; 47 → 4; 42 → 42).
    assert w12_loop.seed_offset_for(43) == 0
    assert w12_loop.seed_offset_for(47) == 4
    assert w12_loop.seed_offset_for(42) == 42
    assert w12_loop.seed_offset_for(0) == 0
    assert w12_loop.seed_offset_for(86) == 0
    for bad_seed in (-1, True, "43", 1.5, None):
        with pytest.raises(ValueError):
            w12_loop.seed_offset_for(bad_seed)  # type: ignore[arg-type]
    # Değerli tohum bantları (base_seed=43 → ofset 0): ORTAK sentez tohumu 1000+g
    # (nesil içi TÜM adaylar aynı ayar havuzu); eval 1500+g; onay 5000+15g (+7).
    for generation in range(w12_loop.W12_MAX_GENERATIONS):
        assert 1000 <= w12_loop.eval_seed_for(generation) <= 1999
        seeds = [w12_loop.synth_seed_for(generation, j) for j in range(16)]
        assert seeds == [1000 + generation] * 16
        assert len(set(seeds)) == 1
        assert all(1000 <= seed <= 1486 for seed in seeds)
        assert 5000 <= w12_loop.confirm_seed_for(generation) <= 5999
        assert 5000 <= w12_loop.confirm_seed2_for(generation) <= 5999
        assert w12_loop.confirm_seed2_for(generation) == w12_loop.confirm_seed_for(generation) + 7
    with pytest.raises(ValueError, match="onay tohumu bandı"):
        w12_loop.confirm_seed_for(67)
    # Ofsetli bantlar (base_seed=47 → ofset 4): sentez 1040+g, eval 1520+g,
    # onay 5008+15g → 5015+15g (+7 ikinci 250).
    assert w12_loop.synth_seed_for(0, 0, 47) == 1040
    assert w12_loop.synth_seed_for(0, 15, 47) == 1040
    assert w12_loop.synth_seed_for(3, 7, 47) == 1043
    assert w12_loop.eval_seed_for(0, 47) == 1520 and w12_loop.eval_seed_for(5, 47) == 1525
    assert w12_loop.confirm_seed_for(0, 47) == 5008
    assert w12_loop.confirm_seed2_for(0, 47) == 5015
    assert w12_loop.confirm_seed_for(1, 47) == 5023
    assert w12_loop.confirm_seed2_for(65, 47) == 5990
    assert w12_loop.max_generations_for_seed(43) == 67
    assert w12_loop.max_generations_for_seed(47) == 66
    assert w12_loop.max_generations_for_seed(42) == 61
    assert w12_loop.max_generations_for_seed(0) == 67
    with pytest.raises(ValueError, match="onay tohumu bandı"):
        w12_loop.confirm_seed_for(66, 47)
    with pytest.raises(ValueError, match="onay tohumu bandı"):
        w12_loop.confirm_seed_for(61, 42)
    # Ofset 42'nin en büyük sentez tohumu: g=60 → 1480; formül üst sınırı 1486.
    assert w12_loop.synth_seed_for(60, 0, 42) == 1480
    assert w12_loop.synth_seed_for(66, 0, 42) == 1486
    max_synth = max(
        w12_loop.synth_seed_for(w12_loop.max_generations_for_seed(seed) - 1, 0, seed)
        for seed in range(43)
    )
    assert 1000 <= max_synth <= w12_loop.W12_SYNTH_SEED_MAX == 1486
    # Ortak sentez tohumu: 1000 + g; aday indeksi (j) sonucu DEĞİŞTİRMEZ.
    assert w12_loop.synth_seed_for(0, 0) == 1000
    assert w12_loop.synth_seed_for(0, 1) == 1000
    assert w12_loop.synth_seed_for(0, 15) == 1000
    assert w12_loop.synth_seed_for(1, 0) == 1001
    assert w12_loop.synth_seed_for(5, 9) == 1005 == w12_loop.synth_seed_for(5)
    assert w12_loop.synth_seed_for(66, 15) == 1066
    assert all(w12_loop.synth_seed_for(g, 3) == 1000 + g for g in range(67))
    with pytest.raises(ValueError, match="sentez tohumu"):
        w12_loop.synth_seed_for(487, 0)  # 1487 > 1486
    assert w12_loop.eval_seed_for(0) == 1500 and w12_loop.eval_seed_for(5) == 1505
    assert w12_loop.confirm_seed_for(0) == 5000 and w12_loop.confirm_seed_for(1) == 5015
    # derive_seed deterministik ve süreç bağımsız (sha256); farklı girdi → farklı tohum.
    assert w12_loop.derive_seed(43, 0, "cma") == w12_loop.derive_seed(43, 0, "cma")
    assert w12_loop.derive_seed(43, 0, "cma") != w12_loop.derive_seed(43, 1, "cma")
    assert w12_loop.derive_seed(43, 0, "cma") != w12_loop.derive_seed(43, 0, "elite")
    # encode/decode turu ve kırpım: sınır içi genler birebir, x → decode → encode aynı.
    genes = w12_loop.genes_from_definition(BASE_DEF)
    x = w12_loop.encode_genes(genes)
    assert len(x) == 11 and all(0.0 <= value <= 1.0 for value in x)
    decoded = w12_loop.decode_x(x)
    assert set(decoded) == set(w12_loop.W12_GENE_KEYS)
    assert w12_loop.encode_genes(decoded) == pytest.approx(x, abs=1e-12)
    for key in w12_loop.W12_GENE_KEYS:
        low, high = w12_loop.W12_GENE_BOUNDS[key]
        assert low - 1e-9 <= decoded[key] <= high + 1e-9
    in_box = {key: 0.5 * (low + high) for key, (low, high) in w12_loop.W12_GENE_BOUNDS.items()}
    assert w12_loop.decode_x(w12_loop.encode_genes(in_box)) == pytest.approx(in_box, abs=1e-9)
    assert all(0.0 <= value <= 1.0 for value in w12_loop.encode_genes({k: 1e6 for k in w12_loop.W12_GENE_KEYS}))
    clipped = w12_loop.decode_x([2.0] * 11)
    assert clipped["wingspan_m"] == pytest.approx(w12_loop.W12_GENE_BOUNDS["wingspan_m"][1])
    with pytest.raises(ValueError):
        w12_loop.decode_x([0.5] * 10)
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


@pytest.mark.sim
def test_two_generation_flow_report_state_events(tmp_path: Path) -> None:
    report, _calls = run_fake(
        tmp_path / "flow", n_generations=2, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=2,
    )
    assert report["strategy"] == "w12" and report["score_version"] == "w12-v2"
    assert report["schema"] == "w12_report/1"
    assert report["n_planned"] == 2 and report["completed"] == 2 and report["failed"] == 0
    assert report["next_generation"] == 2 and report["resumed"] is False
    assert report["stopped_reason"] == "completed" and report["errors"] == []
    assert report["params"] == {
        "n_generations": 2, "count": 20, "base_seed": 43, "max_minutes": 0.0,
        "layout": "conventional", "cruise_speedup": 1.0, "guided_pool": 0,
        "landing_evolution": False,
    }
    assert report["distinct_airframes_flown"] == 9
    assert isinstance(report["distinct_airframe_fingerprints"], list)
    assert len(report["distinct_airframe_fingerprints"]) == 9
    assert len(set(report["distinct_airframe_fingerprints"])) == 9
    assert report["safety_finalists"] == {"total": 8, "passed": 8}
    assert report["safety_pass_rate"] == pytest.approx(1.0)
    # Bütçe (D3.1 adil kıyas dâhil; W12.3 ön eleme 12 senaryo): taban 200 (5×20 × 2)
    # + adil taban 160 (4×20 × 2) + atıf 40 (1×20 × 2: yalnız airframe_only) + ön eleme 336
    # (gen0 14×12=168, gen1 14×12=168) + onay 1500 (gen0 500 + çapa 250 promoted, gen1 1000) = 2486.
    assert report["flights_total"] == 2486
    assert report["flight_budget"] == 2486
    assert report["flight_budget_breakdown"] == {
        "base": 200, "fair_incumbent": 160, "attribution": 40, "prescreen": 336,
        "confirm": 1750,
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
    # Şampiyon: gen 0'da terfi etti (c01: en iyi yakıt deltası −0,256, eşitlikte
    # c03'e göre daha düşük boş kütle), gen 1'de held → şampiyon sabit.
    champion = report["champion"]
    assert champion["generation"] == 0 and champion["origin"] == "candidate"
    assert champion["promoted"] is True
    assert "aircraft_def" in champion and "autopilot_def" in champion
    assert champion["candidate_id"] == "g000-c01"
    assert champion["confirm"]["decision"] == "promoted"
    # D3.1: onay adil tabana göre (şampiyon gövde + aday AP); baseline etiketleri kayıtta.
    assert champion["confirm"]["baseline"] == "fair_incumbent_same_autopilot"
    assert champion["confirm"]["pools"][0]["baseline"] == "fair_incumbent"
    assert report["champion"]["promotion_history"]
    assert report["champion"]["promotion_history"][0]["score_version"] == "w12-v2"
    assert report["champion"]["promotion_history"][0]["decision"] == "promoted"
    assert report["champion"]["promotion_history"][0]["baseline"] == "fair_incumbent_same_autopilot"
    assert [h["event"] for h in report["champion_history"]] == ["initial", "promoted", "held"]
    assert [h["generation"] for h in report["champion_history"]] == [0, 0, 1]
    assert report["archive"] and len(report["archive"]) <= w12_loop.ARCHIVE_MAX

    # Her nesil kaydı.
    for generation, record in enumerate(report["generations"]):
        assert record["generation"] == generation and record["status"] == "ok"
        assert record["score_version"] == "w12-v2" and record["strategy"] == "w12"
        assert record["eval_seed"] == 1500 + generation
        assert record["timings"]["prescreen_s"] >= 0.0
        assert record["timings"]["fair_incumbent_s"] >= 0.0
        assert set(record["timings"]) == {
            "propose_s", "screen_s", "synth_s", "prescreen_s", "eval_s",
            "fair_incumbent_s", "attribution_s", "confirm_s",
        }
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
        # D3.1 adil kıyas: her finalist için (a) kendi koşumu (eval, count=20),
        # (b) fair_incumbent (şampiyon gövde + aday AP, count=20) ve iki değerlendirme:
        # screening == evaluation (adil taban) + evaluation_vs_champion (bilgi).
        for c in finalists:
            assert c["eval_flights"] == 20 and c["fair_flights"] == 20
            fair_summary = c["fair_incumbent_rows_summary"]
            assert set(fair_summary) == {
                "n_flights", "full", "partial", "failure", "full_rate", "fuel_per_nm_kg",
                "td_speed_error_abs_median_kt", "max_g_land_p90",
            }
            assert fair_summary["n_flights"] == 20 and fair_summary["full"] == 20
            assert c["evaluation"] == c["screening"]
            assert c["evaluation_vs_champion"] is not None
            assert c["evaluation_vs_champion"]["n_pairs"] == 20
            assert c["screening"]["n_pairs"] == 20
            assert c["screening"]["safety"]["ok"] is True
            assert c["screening"]["veto_reasons"] == []
            # Adil taban ortalama yakıtı: gen0 af(şampiyon 9,96)=0 → 3.2·(1−0,015) = 3.152;
            # gen1 şampiyon g000-c02 (ws ≈ 11,256 ≥ 11) → af=0,08 → 3.2·(1−0,08−0,015) = 2.896.
            fair_mean = 3.152 if generation == 0 else 2.896
            assert c["screening"]["fuel_rel_delta"] == pytest.approx(
                c["screening"]["fuel_delta_kg_per_nm"] / fair_mean
            )
        for c in candidates:
            if c["candidate_id"] not in finalist_ids:
                assert c["fair_flights"] is None
                assert c["fair_incumbent_rows_summary"] is None
                assert c["evaluation"] is None and c["evaluation_vs_champion"] is None
        # Adil kıyas kanıtı (gen0): aday AP'si iki tarafta da aynı (+0.015×3.2 = 0.048);
        # adil tabana göre fark yalnız gövdeden (en iyi finalist −0.256), gerçek
        # şampiyona göre fark AP katkısını da içerir (−0.304).
        if generation == 0:
            best_id = record["attribution"]["candidate_id"]
            best_c = by_id[best_id]
            assert best_c["screening"]["fuel_delta_kg_per_nm"] == pytest.approx(-0.256, abs=1e-9)
            assert best_c["evaluation_vs_champion"]["fuel_delta_kg_per_nm"] == pytest.approx(
                -0.304, abs=1e-9
            )
            assert best_c["screening"]["fuel_delta_kg_per_nm"] != pytest.approx(
                best_c["evaluation_vs_champion"]["fuel_delta_kg_per_nm"]
            )
            assert record["promising"] and set(record["promising"]) == set(finalist_ids)
        # Ön eleme (W12.3): sentez-ok her aday ilişkili 12 senaryoda full; finalist
        # sırası _prescreen_sort_key (all-full → objective_selected asc, index asc).
        prescreened = [c for c in candidates if c["prescreen"] is not None]
        assert [c["candidate_id"] for c in prescreened] == [
            c["candidate_id"] for c in candidates
            if c["synthesis"] is not None and c["synthesis"]["ok"]
        ]
        expected_order = sorted(prescreened, key=w12_loop._prescreen_sort_key)
        assert finalist_ids == [c["candidate_id"] for c in expected_order[:4]]
        # W12.2 ön eleme AYRI tohum havuzu: prescreen_seed = 1800 + g + 3·offset.
        ps_ids = [
            f"m{1800 + generation}-{i:06d}"
            for i in w12_loop.PRESCREEN_SCENARIO_INDICES
        ]
        for c in candidates:
            ps = c["prescreen"]
            if c["synthesis"] is not None and c["synthesis"]["ok"]:
                assert set(ps) == {
                    "flights", "full", "partial", "failure", "crash_count",
                    "hard_landing_count", "no_touchdown_count", "goaround_count",
                    "touchdown_count", "touchdown_ratio", "full_rate", "scenario_ids",
                    "scenarios_expected", "error",
                    "fuel_route_kg_mean", "td_speed_error_abs_median_kt",
                }
                assert ps == {
                    "flights": 12, "full": 12, "partial": 0, "failure": 0, "crash_count": 0,
                    "hard_landing_count": 0, "no_touchdown_count": 0, "goaround_count": 0,
                    "touchdown_count": 12, "touchdown_ratio": 1.0, "full_rate": 1.0,
                    "scenario_ids": ps_ids, "scenarios_expected": 12, "error": None,
                    "fuel_route_kg_mean": None, "td_speed_error_abs_median_kt": 3.0,
                }
            else:
                assert ps is None  # sentez-ok olmayan aday ön elemeye girmez
        assert record["prescreen"] == {
            "candidates": counts["synthesized_ok"],
            "scenarios": 12,
            "pool_size": 20,
            "indices": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17],
            "seed": 1800 + generation,
            "eval_seed": 1500 + generation,
            "scenario_ids": ps_ids,
            "flights": counts["synthesized_ok"] * 12,
            "full": counts["synthesized_ok"] * 12,
            "budget": counts["synthesized_ok"] * 12,
        }
        assert record["prescreen_seed"] == 1800 + generation
        assert record["eval_seed"] == 1500 + generation
        assert record["timings"]["prescreen_s"] >= 0.0
        for c in candidates:
            if c["candidate_id"] not in finalist_ids and c["stage"] == "not_in_top4":
                assert finalists[0]["synthesis"]["objective_selected"] <= c["synthesis"]["objective_selected"] + 1e-9
                assert not c["is_finalist"] and not c["flown"]
        # Attribution (D3.1): her finalistte combined+champion; yalnız en iyide 4 blok
        # + baseline etiketi; bloklar airframe/autopilot/same_autopilot bayrakları taşır;
        # autopilot_only = fair_incumbent satırları (ek uçuş yok, same_autopilot True).
        attribution = record["attribution"]
        assert attribution is not None and attribution["candidate_id"] in finalist_ids
        assert attribution["baseline"] == "fair_incumbent_same_autopilot"
        assert attribution["errors"] == []
        for name in ("combined", "champion", "airframe_only", "autopilot_only"):
            assert isinstance(attribution[name], dict), name
            assert attribution[name]["n_flights"] == 20
            assert {"airframe", "autopilot", "same_autopilot"} <= set(attribution[name]), name
        assert attribution["combined"]["airframe"] == "candidate"
        assert attribution["combined"]["autopilot"] == "candidate"
        assert attribution["combined"]["same_autopilot"] is True
        assert attribution["champion"]["airframe"] == "champion"
        assert attribution["champion"]["autopilot"] == "champion"
        assert attribution["champion"]["same_autopilot"] is False
        assert attribution["airframe_only"]["airframe"] == "candidate"
        assert attribution["airframe_only"]["autopilot"] == "default"
        assert attribution["airframe_only"]["same_autopilot"] is False
        assert attribution["autopilot_only"]["airframe"] == "champion"
        assert attribution["autopilot_only"]["autopilot"] == "candidate"
        assert attribution["autopilot_only"]["same_autopilot"] is True
        best_candidate = next(c for c in finalists if c["candidate_id"] == attribution["candidate_id"])
        assert best_candidate["attribution"] == attribution
        # autopilot_only blok özeti, fair_incumbent uçuş özetiyle birebir aynı (yeniden kullanım).
        for key in ("n_flights", "full", "partial", "failure", "full_rate", "fuel_per_nm_kg",
                    "td_speed_error_abs_median_kt", "max_g_land_p90"):
            assert attribution["autopilot_only"][key] == best_candidate["fair_incumbent_rows_summary"][key], key
        assert attribution["combined"]["fuel_per_nm_kg"] == best_candidate["eval_rows_summary"]["fuel_per_nm_kg"]
        for c in finalists:
            if c["candidate_id"] == attribution["candidate_id"]:
                continue
            assert c["attribution"]["combined"]["n_flights"] == 20
            assert c["attribution"]["combined"]["same_autopilot"] is True
            assert c["attribution"]["autopilot_only"] is None
            assert c["attribution"]["champion"] is None
            # D3.1: ikinci/üçüncü finalistlerin eski yol gövde-yalnız bloğu artık yok.
            assert c["attribution"]["airframe_only"] is None
        assert record["cma_after"]["generation"] == generation + 1
        assert len(record["cma_after"]["mean"]) == 11
        assert record["cma_after"]["update"] is not None
        assert record["score_version"] == "w12-v2" and record["strategy"] == "w12"
        # Bütçe: taban 100, adil taban 80 (4×20), atıf 20 (1×20), ön eleme n_ok×12;
        # onay gen0'da 250→promoted (500), gen1'de 250→500→held (1000).
    gen0, gen1 = report["generations"]
    # Gen0'da 14 sentez-ok (2 ekran reddi) → ön eleme 14×12=168; gen1'de de 14
    # sentez-ok (2 ekran reddi) → ön eleme 168.
    assert gen0["counts"]["synthesized_ok"] == 14 and gen0["counts"]["screen_failed"] == 2
    assert gen1["counts"]["synthesized_ok"] == 14 and gen1["counts"]["screen_failed"] == 2
    assert gen0["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "prescreen": 168,
        "confirm": 750,
    }
    assert gen1["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "prescreen": 168,
        "confirm": 1000,
    }
    assert gen0["flights"] == 1118 and gen1["flights"] == 1368
    assert gen0["flight_budget"] == 1118 and gen1["flight_budget"] == 1368
    assert gen0["flights"] == sum(gen0["flight_budget_breakdown"].values())
    assert gen1["flights"] == sum(gen1["flight_budget_breakdown"].values())
    assert gen0["promoted"] is True and gen1["promoted"] is False
    assert gen0["selected_candidate_id"] == "g000-c01"
    assert gen0["confirmation"]["decision"] == "promoted"
    assert [pool["stage"] for pool in gen0["confirmation"]["pools"]] == ["confirm250"]
    assert gen0["confirmation"]["pools"][0]["seed"] == 5000
    assert gen0["confirmation"]["baseline"] == "fair_incumbent_same_autopilot"
    # Gen1: adil kıyas — finalistler c00..c03; c00 ve c03 aynı yakıt (Δ=0) ve şampiyondan
    # (g000-c01, boş 6611,7 kg) daha düşük boş kütle (6526,59 ve 6565,17 kg) → Pareto
    # domine eder; en hafifi c00 seçilir; onay 250'de belirsiz (Δ=0, GA [0,0]) → 500'de de anlamsız → held.
    assert gen1["promising"] == ["g001-c00", "g001-c03"]
    assert gen1["selected_candidate_id"] == "g001-c00"
    assert gen1["confirmation"]["decision"] == "held"
    assert gen1["confirmation"]["raw_decision"] == "held"
    assert [pool["stage"] for pool in gen1["confirmation"]["pools"]] == ["confirm250", "confirm500"]
    assert [pool["seed"] for pool in gen1["confirmation"]["pools"]] == [5015, 5022]
    assert [pool["result"]["decision"] for pool in gen1["confirmation"]["pools"]] == [
        "need_more", "held"
    ]
    assert [pool["result"]["n_pairs"] for pool in gen1["confirmation"]["pools"]] == [250, 500]
    assert gen1["confirmation"]["pools"][0]["result"]["fuel_delta_kg_per_nm"] == pytest.approx(0.0)
    assert gen1["confirmation"]["pools"][0]["result"]["fuel_ci95"] == pytest.approx([0.0, 0.0])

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
    assert on_disk["score_version"] == "w12-v2" and on_disk["strategy"] == "w12"
    for key in (
        "schema", "schema_version", "strategy", "score_version", "params", "next_generation",
        "cma", "archive", "champion", "champion_history", "generations", "errors",
        "flights_total", "flight_budget", "flight_budget_breakdown", "stopped_reason",
        "elapsed_s", "niches",
    ):
        assert key in state, key
    assert state["schema"] == "w12_state/1" and state["schema_version"] == 1
    assert state["strategy"] == "w12" and state["score_version"] == "w12-v2"
    assert state["next_generation"] == 2 and state["params"]["n_generations"] == 2
    assert state["params"]["layout"] == "conventional"
    assert state["cma"]["generation"] == 2 and len(state["cma"]["mean"]) == 11
    for key in ("mean", "sigma", "C", "pc", "ps", "generation"):
        assert key in state["cma"]
    assert len(state["cma"]["C"]) == 11 and len(state["cma"]["C"][0]) == 11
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
    assert all(event.get("score_version") == "w12-v2" and event.get("strategy") == "w12" for event in events)
    assert events[-1]["event"] == "stopped"
    for generation, gen_record in enumerate((gen0, gen1)):
        event = next(
            e for e in events
            if e["event"] == "candidates_prescreened" and e["generation"] == f"{generation:03d}"
        )
        assert event["n"] == str(gen_record["prescreen"]["candidates"])
        assert event["scenarios"] == "12"
        assert event["pool_size"] == "20"
        assert event["indices"] == "0,1,2,3,4,5,6,7,8,9,12,17"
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
    fair_calls = [c for c in calls if _call_kind(c) == "fair_incumbent"]
    attr_calls = [c for c in calls if _call_kind(c) == "attribution_airframe_only"
                  or _call_kind(c) == "attribution_autopilot_only"]
    # D3.1: 1 şampiyon + 4 finalist + 4 adil taban (fair_incumbent) + 1 atıf
    # (yalnız airframe_only; autopilot_only fair satırlarını yeniden kullanır) = 10.
    assert len(eval_calls) == 5 and len(fair_calls) == 4 and len(attr_calls) == 1
    assert len(calls) == 10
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
    # CRN: şampiyon + 4 finalist + 4 adil taban + atıf koşumları aynı 20 senaryo
    # (birebir aynı kimlikler).
    reference = eval_calls[0]["scenarios"]
    assert all(call["scenarios"] == reference for call in eval_calls + fair_calls + attr_calls)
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
    # Adil taban (fair_incumbent) çağrıları: ŞAMPİYON GÖVDE + ADAYIN SENTEZLİ AP'Sİ
    # (aynı otopilot; gövde etkisi izole). Her finalist için bir adil koşum + bir finalist
    # koşumu aynı AP tanımını paylaşır; gövde tanımları farklıdır (aday vs şampiyon).
    fair_by_cid = {Path(c["out_root"]).parts[-1]: c for c in fair_calls}
    eval_by_cid = {Path(c["out_root"]).parts[-1]: c for c in finalist_calls}
    assert set(fair_by_cid) == set(eval_by_cid) == set(gen["finalist_ids"])
    for cid in gen["finalist_ids"]:
        fair_call = fair_by_cid[cid]
        eval_call = eval_by_cid[cid]
        assert fair_call["aircraft_def"] == champion_call["aircraft_def"]
        assert fair_call["aircraft_id"] == "jet_f16class_g000"
        assert fair_call["aircraft_def"] != eval_call["aircraft_def"]
        assert fair_call["aircraft_def"]["geometry"]["wingspan_m"] == pytest.approx(9.96)
        assert fair_call["autopilot_def"] == eval_call["autopilot_def"]
        assert fair_call["autopilot_name"] == eval_call["autopilot_name"]
        assert "fair_incumbent" in Path(fair_call["out_root"]).parts
    # Atıf çağrısı (tek koşum): gövde-yalnız = aday gövde + DEFAULT_AUTOPILOT_DEF.
    # otopilot-yalnız için EK KOŞUM YOK — fair satırları yeniden kullanılır.
    assert len(attr_calls) == 1
    airframe_call = attr_calls[0]
    assert _call_kind(airframe_call) == "attribution_airframe_only"
    best_id = gen["attribution"]["candidate_id"]
    best_call = eval_by_cid[best_id]
    best_fair = fair_by_cid[best_id]
    assert airframe_call["autopilot_name"] == "gen0-baseline"
    assert airframe_call["aircraft_def"] == best_call["aircraft_def"]
    assert not any(_call_kind(c) == "attribution_autopilot_only" for c in calls)
    # autopilot_only blok özeti = şampiyon gövde + aday AP (fair) koşumunun özeti.
    best_cand = by_id[best_id]
    assert gen["attribution"]["autopilot_only"]["fuel_per_nm_kg"] == pytest.approx(
        best_cand["fair_incumbent_rows_summary"]["fuel_per_nm_kg"]
    )
    assert gen["attribution"]["autopilot_only"]["same_autopilot"] is True
    assert gen["attribution"]["airframe_only"]["same_autopilot"] is False
    assert best_fair["autopilot_def"] == best_call["autopilot_def"]
    # W12.2: sentez TABAN GÖVDE için nesil başına TEK çağrı (seri) — ekrandan geçen
    # 14 aday için 14 çağrı DEĞİL, 1 çağrı; tohum 1000; tüm adaylar aynı AP'yi paylaşır.
    screened_indices = [
        c["index"] for c in gen["candidates"] if c["stage"] != "screen_failed"
    ]
    assert len(screened_indices) == gen["counts"]["synthesized_ok"] == 14
    assert synth_seeds == [1000]
    assert gen["synthesis"]["calls"] == 1 and gen["synthesis"]["seed"] == 1000
    assert gen["synthesis"]["eligible"] == 14
    assert gen["synthesis"]["ok"] == 14 and gen["synthesis"]["failed"] == 0
    assert gen["synthesis"]["airframe"] == "base"
    assert gen["synthesis"]["autopilot_source"] == "base_airframe"
    base_fp = w12_loop.aircraft_fingerprint(w12_loop._default_base_aircraft_def())
    assert gen["synthesis"]["airframe_fingerprint"] == base_fp
    assert gen["autopilot_source"] == "base_airframe"
    assert all(c["synth_seed"] == 1000 for c in gen["candidates"])
    assert all(
        c["autopilot_source"] == "base_airframe" and c["synthesis"]["seed"] == 1000
        for c in gen["candidates"] if c["synthesis"] is not None
    )
    assert all(
        c["autopilot_source"] is None for c in gen["candidates"] if c["synthesis"] is None
    )
    # Aday/fair/onay uçuş çağrılarının hepsi aynı ortak sentezli AP'yi taşır.
    assert [c["autopilot_name"] for c in finalist_calls] == ["w12-fake-1000"] * len(finalist_calls)
    assert {c["autopilot_name"] for c in fair_calls} == {"w12-fake-1000"}
    assert all(fair_call["autopilot_def"] == best_call["autopilot_def"] for fair_call in fair_calls)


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
    # W12.3: ön eleme AYRI tohum havuzu (prescreen_seed=1800; 20'lik havuzdan 12
    # senaryo: grid 0–9 + MC 12,17), değerlendirme havuzunun (eval_seed=1500 →
    # m1500-*) ilk 4'ü DEĞİL.
    ps_ids_1800 = [
        f"m1800-{i:06d}" for i in w12_loop.PRESCREEN_SCENARIO_INDICES
    ]
    assert call["scenarios"] == ps_ids_1800
    assert call["scenario_seeds"][0] == 1800
    assert gen["prescreen"]["pool_size"] == 20
    assert gen["prescreen"]["indices"] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17]
    assert gen["prescreen_seed"] == 1800 and gen["eval_seed"] == 1500
    assert gen["prescreen"]["seed"] == 1800 and gen["prescreen"]["eval_seed"] == 1500
    assert set(call["scenarios"]).isdisjoint(
        f"m1500-{i:06d}" for i in range(20)
    )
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
    # Ön eleme, değerlendirme uçuşlarından ÖNCE ve run_fn çağrısı üretmeden:
    # 1 şampiyon + 4 finalist + 4 adil taban (fair_incumbent) + 1 atıf (airframe_only) = 10.
    kinds = [_call_kind(c) for c in run_calls]
    assert len(run_calls) == 10
    assert kinds.count("eval_champion") == 1 and kinds.count("eval_finalist") == 4
    assert kinds.count("fair_incumbent") == 4
    assert kinds.count("attribution_airframe_only") == 1
    assert kinds.count("attribution_autopilot_only") == 0
    events = _events(report)
    ps_events = [e for e in events if e["event"] == "candidates_prescreened"]
    assert len(ps_events) == 1
    event = ps_events[0]
    assert event["generation"] == "000" and event["n"] == "14" and event["scenarios"] == "12"
    assert event["pool_size"] == "20"
    assert event["indices"] == "0,1,2,3,4,5,6,7,8,9,12,17"
    assert event["flights"] == "168" and event["full"] == "168" and event["budget"] == "168"
    assert event["prescreen_seed"] == "1800"
    assert float(event["wall_s"]) >= 0.0
    assert event["score_version"] == "w12-v2" and event["strategy"] == "w12"
    gen_started = next(e for e in events if e["event"] == "gen_started")
    assert gen_started["eval_seed"] == "1500" and gen_started["prescreen_seed"] == "1800"
    names = [e["event"] for e in events]
    assert (
        names.index("candidates_synthesized")
        < names.index("candidates_prescreened")
        < names.index("finalists_flown")
    )


def test_prescreen_record_and_sort_key_helpers() -> None:
    """``_prescreen_record`` sayaçları (W12.3 alanları dâhil) + ``_prescreen_sort_key`` sırası."""
    scenarios = [{"scenario_id": f"m1500-{i:06d}"} for i in range(4)]
    scenario_ids = [s["scenario_id"] for s in scenarios]
    full_rows = [_prescreen_row(s) for s in scenarios]
    fuels = [row["fuel_route_kg"] for row in full_rows if row.get("fuel_route_kg")]
    full_mean = sum(fuels) / len(fuels) if fuels else None
    td_median = abs(full_rows[0]["td_speed_error_kt"])
    assert w12_loop._prescreen_record(full_rows, expected_scenarios=4) == {
        "flights": 4, "full": 4, "partial": 0, "failure": 0, "crash_count": 0,
        "hard_landing_count": 0, "no_touchdown_count": 0, "goaround_count": 0,
        "touchdown_count": 4, "touchdown_ratio": 1.0, "full_rate": 1.0,
        "fuel_route_kg_mean": full_mean, "td_speed_error_abs_median_kt": td_median,
        "scenario_ids": scenario_ids, "scenarios_expected": 4, "error": None,
    }
    # Karışık (5 satır): full; kaza (reason); kaza (crash_cause); partial (float);
    # infra_failure (full/partial değil → failure sayılır; hiçbir sayaca girmez).
    mixed_scenarios = [{"scenario_id": f"m1500-{i:06d}"} for i in range(5)]
    mixed = [
        _prescreen_row(mixed_scenarios[0]),
        _prescreen_row(mixed_scenarios[1], outcome="failure", failure_reasons=["crash"]),
        _prescreen_row(mixed_scenarios[2], outcome="failure", crash_cause="terrain"),
        _prescreen_row(
            mixed_scenarios[3], outcome="partial_success",
            failure_reasons=["no_touchdown_float"],
        ),
        _prescreen_row(mixed_scenarios[4], outcome="full_success", infra_failure=True),
    ]
    rec = w12_loop._prescreen_record(mixed, expected_scenarios=5)
    assert rec["flights"] == 5 and rec["full"] == 1 and rec["partial"] == 1
    assert rec["failure"] == 3  # 2 failure + infra_failure (full/partial değil)
    assert rec["crash_count"] == 2 and rec["hard_landing_count"] == 0
    # no_touchdown: crash reason + no_touchdown_float; crash_cause satırı td sonlu
    # olduğundan temas sayılır (W12.3 tanımı: td sonlu değil YA DA reason listesi).
    assert rec["no_touchdown_count"] == 2
    assert rec["goaround_count"] == 0
    assert rec["touchdown_count"] == 2
    assert rec["touchdown_ratio"] == pytest.approx(0.4)
    assert rec["full_rate"] == pytest.approx(0.2)  # 1 full / 5 beklenen senaryo
    assert rec["scenario_ids"] == [s["scenario_id"] for s in mixed_scenarios]
    assert rec["scenarios_expected"] == 5 and rec["error"] is None
    # td_speed_error_kt None YA DA goaround_abort → no_touchdown; goaround ayrı sayılır.
    nt = w12_loop._prescreen_record(
        [
            _prescreen_row(
                scenarios[0], outcome="failure", failure_reasons=["no_touchdown_float"],
                td_speed_error_kt=None,
            ),
            _prescreen_row(
                scenarios[1], outcome="partial_success", failure_reasons=["goaround_abort"]
            ),
        ],
        expected_scenarios=2,
    )
    assert nt["no_touchdown_count"] == 2 and nt["goaround_count"] == 1
    assert nt["touchdown_count"] == 0 and nt["touchdown_ratio"] == 0.0
    # Sert iniş reason'ı (td sonlu) temas sayılır: no_touchdown 0, touchdown 1/4.
    hard = w12_loop._prescreen_record(
        [_prescreen_row(scenarios[0], outcome="failure", failure_reasons=["hard_landing"])],
        expected_scenarios=4,
    )
    assert hard["hard_landing_count"] == 1 and hard["crash_count"] == 0
    assert hard["no_touchdown_count"] == 0 and hard["touchdown_count"] == 1
    assert hard["touchdown_ratio"] == pytest.approx(0.25)
    assert hard["failure"] == 1 and hard["full"] == 0 and hard["partial"] == 0
    assert w12_loop._prescreen_record(["satır-değil", None], expected_scenarios=4)["flights"] == 0
    # Eksik satır: error "eksik_satir: x/y", full_rate ve touchdown_ratio beklenen paydalı.
    short = w12_loop._prescreen_record(full_rows[:2], expected_scenarios=4)
    assert short["flights"] == 2 and short["full"] == 2 and short["error"] == "eksik_satir: 2/4"
    assert short["full_rate"] == pytest.approx(0.5)
    assert short["touchdown_count"] == 2 and short["touchdown_ratio"] == pytest.approx(0.5)
    assert short["scenario_ids"] == scenario_ids[:2]
    none = w12_loop._prescreen_record([], expected_scenarios=4)
    assert none["flights"] == 0 and none["full_rate"] == 0.0
    assert none["touchdown_count"] == 0 and none["touchdown_ratio"] == 0.0
    assert none["no_touchdown_count"] == 0 and none["goaround_count"] == 0
    assert none["error"] == "eksik_satir: 0/4" and none["scenario_ids"] == []

    def cand(
        cid: str, index: int, *, flights: int = 12, crash: int = 0,
        no_touchdown: int = 0, hard: int = 0, full: int = 12,
        objective: float | None = 100.0, stage: str = "synthesized",
        stage1: float | None = None,
    ) -> dict[str, Any]:
        return {
            "candidate_id": cid, "index": index, "stage": stage,
            "synthesis": {"objective_selected": objective, "objective_stage1": stage1},
            "prescreen": {
                "flights": flights, "crash_count": crash,
                "no_touchdown_count": no_touchdown, "hard_landing_count": hard,
                "full": full,
            },
        }

    no_rows = cand("a", 0, flights=0, full=0, objective=1.0)
    crash_full = cand("b", 1, crash=1, no_touchdown=1, full=11, objective=2.0)
    hard_full = cand("c", 2, hard=1, full=11, objective=3.0)
    no_td_partial = cand("d", 3, no_touchdown=1, full=11, objective=4.0)
    plain_worse = cand("e", 4, full=12, objective=50.0)
    plain_best = cand("f", 5, full=12, objective=10.0)
    plain_tie = cand("g", 6, full=12, objective=10.0)
    ordered = sorted(
        [no_rows, crash_full, hard_full, no_td_partial, plain_worse, plain_best, plain_tie],
        key=w12_loop._prescreen_sort_key,
    )
    # W12.3 7'li sıra: satırsız sonda; crash az → no_touchdown az → sert iniş az →
    # full çok → objective → index. c (hard 1, no_td 0) d'den (no_td 1) önce;
    # d (crash 0) b'den (crash 1) önce.
    assert [c["candidate_id"] for c in ordered] == ["f", "g", "e", "c", "d", "b", "a"]
    assert len(w12_loop._prescreen_sort_key(plain_best)) == 9
    # W12.8: güvenlikte eşit adaylarda düşük yakıt, objective'den ve indeksten önce.
    thrifty = cand("t", 9, objective=99.0)
    thrifty["prescreen"]["fuel_route_kg_mean"] = 280.0
    hungry = cand("u", 1, objective=1.0)
    hungry["prescreen"]["fuel_route_kg_mean"] = 290.0
    assert min([hungry, thrifty], key=w12_loop._prescreen_sort_key) is thrifty
    # Güvenlik yakıttan önce gelir: temas hızı sınırını aşan ya da 11/12 kalan
    # ucuz aday, 12/12 aday varken geriye düşer.
    fast_td = cand("v", 2)
    fast_td["prescreen"].update(
        {"fuel_route_kg_mean": 250.0, "td_speed_error_abs_median_kt": 15.5}
    )
    unsafe = cand("w", 3, full=11)
    unsafe["prescreen"]["fuel_route_kg_mean"] = 240.0
    assert sorted([unsafe, fast_td, hungry], key=w12_loop._prescreen_sort_key) == [
        hungry, unsafe, fast_td
    ]
    # objective_selected yoksa objective_stage1 yedeği, o da yoksa +inf (tuple[7]).
    assert w12_loop._prescreen_sort_key(
        cand("h", 7, objective=None, stage1=5.0)
    )[7] == pytest.approx(5.0)
    assert w12_loop._prescreen_sort_key(
        cand("i", 8, objective=None, stage1=None)
    )[7] == math.inf
    assert w12_loop._prescreen_sort_key(
        {**cand("j", 9), "prescreen": None}
    ) == (1, 0, 0, 0, 0, 0, math.inf, 100.0, 9)

    # _select_finalists: sentez-ok olmayanlar seçilmez; ilk 4; AYNI sözlük nesneleri döner.
    excluded = cand("x", 10, stage="screen_failed")
    pool = [excluded, plain_worse, plain_tie, plain_best, no_td_partial, crash_full, no_rows]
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
    """Ön eleme kanıtı finalist sırasını belirler (W12.3: crash → no_touchdown → hard → full → objective)."""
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
    best_hard_id = ranked[0 + 1]["candidate_id"]  # 2. en iyi objective → sert iniş
    third_id = ranked[2]["candidate_id"]  # 3. en iyi objective → 11/12 full (float)
    top_plain = [c["candidate_id"] for c in ranked[3:7]]  # 12/12 full + 0 kaza/no_td/hard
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
    # En iyi objective'li 3 aday (kaza / sert iniş / float) ve satırsız aday finalist DIŞI;
    # 12/12 full + 0 kaza/no_touchdown/hard 4 aday objective sırasıyla finalist olur.
    assert gen["finalist_ids"] == top_plain
    for cid in top_plain:
        assert by_id[cid]["is_finalist"] and by_id[cid]["stage"] == "flown"
        ps = by_id[cid]["prescreen"]
        assert ps["full"] == 12 and ps["crash_count"] == 0
        assert ps["hard_landing_count"] == 0 and ps["no_touchdown_count"] == 0
        assert ps["touchdown_count"] == 12 and ps["touchdown_ratio"] == pytest.approx(1.0)
    crash_cand = by_id[best_crash_id]
    assert crash_cand["stage"] == "not_in_top4" and not crash_cand["is_finalist"]
    ps_crash = crash_cand["prescreen"]
    assert ps_crash["flights"] == 12 and ps_crash["full"] == 11
    assert ps_crash["failure"] == 1 and ps_crash["partial"] == 0
    assert ps_crash["crash_count"] == 1 and ps_crash["hard_landing_count"] == 0
    assert ps_crash["no_touchdown_count"] == 1 and ps_crash["goaround_count"] == 0
    assert ps_crash["touchdown_count"] == 11
    assert ps_crash["touchdown_ratio"] == pytest.approx(11 / 12)
    assert ps_crash["full_rate"] == pytest.approx(11 / 12)
    assert ps_crash["error"] is None
    hard_cand = by_id[best_hard_id]
    assert hard_cand["stage"] == "not_in_top4"
    ps_hard = hard_cand["prescreen"]
    assert ps_hard["crash_count"] == 0 and ps_hard["hard_landing_count"] == 1
    assert ps_hard["full"] == 11 and ps_hard["failure"] == 1
    assert ps_hard["no_touchdown_count"] == 0 and ps_hard["touchdown_count"] == 12
    assert ps_hard["touchdown_ratio"] == pytest.approx(1.0)
    third = by_id[third_id]
    assert third["stage"] == "not_in_top4"
    ps_third = third["prescreen"]
    assert ps_third["full"] == 11 and ps_third["partial"] == 1
    assert ps_third["failure"] == 0 and ps_third["crash_count"] == 0
    assert ps_third["no_touchdown_count"] == 1 and ps_third["touchdown_count"] == 11
    assert ps_third["touchdown_ratio"] == pytest.approx(11 / 12)
    assert ps_third["full_rate"] == pytest.approx(11 / 12)
    # Boş satırlı aday en sonda: flights 0, full_rate 0, error "eksik_satir: 0/12".
    miss = by_id[missing_id]["prescreen"]
    assert by_id[missing_id]["stage"] == "not_in_top4"
    assert miss == {
        "flights": 0, "full": 0, "partial": 0, "failure": 0, "crash_count": 0,
        "hard_landing_count": 0, "no_touchdown_count": 0, "goaround_count": 0,
        "touchdown_count": 0, "touchdown_ratio": 0.0, "full_rate": 0.0,
        "fuel_route_kg_mean": None, "td_speed_error_abs_median_kt": None,
        "scenario_ids": [], "scenarios_expected": 12, "error": "eksik_satir: 0/12",
    }
    # infra_failure satırı full sayılmaz / hiçbir sayaca girmez: 12 satır, 11 full,
    # failure 1; touchdown 11/12; kaza/no_touchdown/hard 0.
    inf = by_id[infra_id]["prescreen"]
    assert inf["flights"] == 12 and inf["full"] == 11 and inf["failure"] == 1
    assert inf["partial"] == 0 and inf["crash_count"] == 0 and inf["hard_landing_count"] == 0
    assert inf["no_touchdown_count"] == 0 and inf["touchdown_count"] == 11
    assert inf["touchdown_ratio"] == pytest.approx(11 / 12)
    assert inf["full_rate"] == pytest.approx(11 / 12) and inf["error"] is None
    # Sıra kuralı: 12/12 sağlıklı < infra (11 full) < sert iniş (hard 1) <
    # float (no_touchdown 1) < kaza (crash 1) < satırsız.
    key = w12_loop._prescreen_sort_key
    assert key(by_id[top_plain[0]]) < key(by_id[infra_id])
    assert key(by_id[infra_id]) < key(by_id[best_hard_id])
    assert key(by_id[best_hard_id]) < key(by_id[third_id])
    assert key(by_id[third_id]) < key(by_id[best_crash_id])
    assert key(by_id[best_crash_id]) < key(by_id[missing_id])
    assert [c["candidate_id"] for c in sorted(
        [c for c in gen["candidates"] if c["prescreen"] is not None], key=key
    )[:4]] == top_plain
    # Bütçe 14×12=168; gerçek satır 168 − 12 (eksik aday) = 156; full = 168 − 12 −
    # 1 (crash) − 1 (hard) − 1 (float) − 1 (infra) = 152. Onay yok (bad) → bütçe =
    # taban 100 + adil taban 80 (4×20) + atıf 20 (1×20 airframe_only) + ön eleme 168
    # = 368; uçuş = 100 + 80 + 20 + 156 = 356.
    assert gen["prescreen"]["candidates"] == 14 and gen["prescreen"]["budget"] == 168
    assert gen["prescreen"]["scenarios"] == 12 and gen["prescreen"]["pool_size"] == 20
    assert gen["prescreen"]["indices"] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17]
    assert gen["prescreen"]["flights"] == 156 and gen["prescreen"]["full"] == 152
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "prescreen": 168,
        "confirm": 0,
    }
    assert gen["flights"] == 356 and gen["flight_budget"] == 368
    assert report["flights_total"] == 356 and report["flight_budget"] == 368
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())


def test_prescreen_few_synthesized_all_finalists(tmp_path: Path) -> None:
    """≤4 sentez-ok → hepsi finalist (ekran yalnız 3 adayı geçirir; tek ortak sentez)."""
    synth_calls: list[int] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls.append(int(seed))
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    screen_calls = {"n": 0}

    def screen_first3(defn: dict) -> dict:
        screen_calls["n"] += 1
        if screen_calls["n"] > 3:
            return {"ok": False, "reasons": ["ekran: sinirli"], "summary": "fail"}
        return {"ok": True, "reasons": [], "summary": "ok"}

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
        mode="bad", workers=1, synth_workers=1, screen_fn=screen_first3,
        synthesize_fn=recording_synth,
        prescreen_fn=make_fake_prescreen(rules, calls=ps_calls),
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    assert counts["screen_failed"] == 13 and counts["synthesized_ok"] == 3
    assert counts["synth_failed"] == 0
    assert counts["synthesized_ok"] + counts["screen_failed"] == 16
    # W12.2: taban gövde için nesil başına TEK sentez çağrısı (3 aday için 3 çağrı değil).
    assert synth_calls == [1000]
    assert gen["synthesis"]["calls"] == 1
    assert gen["synthesis"]["eligible"] == 3
    assert gen["synthesis"]["ok"] == 3 and gen["synthesis"]["failed"] == 0
    assert gen["autopilot_source"] == "base_airframe"
    failed_screen = [c for c in gen["candidates"] if c["stage"] == "screen_failed"]
    assert len(failed_screen) == 13
    assert all(c["synthesis"] is None and c["autopilot_source"] is None for c in failed_screen)
    assert counts["prescreened"] == 3
    assert counts["finalists"] == 3 and counts["not_in_top4"] == 0
    # Prescreen yine koşuldu: 3 aday × 12 senaryo (ayrı havuz m1800-*); hepsi finalist.
    ps_ids_1800 = [
        f"m1800-{i:06d}" for i in w12_loop.PRESCREEN_SCENARIO_INDICES
    ]
    assert len(ps_calls) == 1 and len(ps_calls[0]["candidate_ids"]) == 3
    assert ps_calls[0]["scenarios"] == ps_ids_1800
    assert ps_calls[0]["autopilot_names"] == ["w12-fake-1000"] * 3
    crashed_id = ps_calls[0]["candidate_ids"][1]  # 2. sentez-ok aday (kaza kuralı)
    prescreened = [c for c in gen["candidates"] if c["prescreen"] is not None]
    assert sorted(c["candidate_id"] for c in prescreened) == sorted(ps_calls[0]["candidate_ids"])
    assert gen["finalist_ids"] == [
        c["candidate_id"] for c in sorted(prescreened, key=w12_loop._prescreen_sort_key)
    ]
    assert sorted(gen["finalist_ids"]) == sorted(ps_calls[0]["candidate_ids"])
    # 12/12 full + 0 kaza/no_touchdown/hard adaylar önce; 11/12 kazalı aday en sonda.
    assert gen["finalist_ids"][-1] == crashed_id
    assert all(c["stage"] == "flown" and c["is_finalist"] for c in prescreened)
    assert gen["prescreen"] == {
        "candidates": 3, "scenarios": 12, "pool_size": 20,
        "indices": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17],
        "seed": 1800, "eval_seed": 1500,
        "scenario_ids": ps_ids_1800,
        "flights": 36, "full": 35, "budget": 36,
    }
    # Bütçe (D3.1): taban 40 (5×8) + adil taban 24 (3 finalist × 8) + atıf 8 (1×8) +
    # ön eleme 36 (3×12) + onay 0 = 108. Uçuş: 4 değerlendirme çağrısı (şampiyon + 3
    # finalist = 32) + adil taban 24 + atıf 8 + ön eleme 36 = 100; taban bütçesi
    # 5×count olduğundan (4 finalist varsayımı) 8 uçuşluk fark bütçede kalır.
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 24, "attribution": 8, "prescreen": 36,
        "confirm": 0,
    }
    assert gen["flight_budget"] == 108 and gen["flights"] == 100
    assert gen["flight_budget"] == sum(gen["flight_budget_breakdown"].values())
    assert report["flights_total"] == 100 and report["flight_budget"] == 108
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())
    # Onay yok (bad: aday adil tabana göre daha kötü) → umut veren yok, 3 finalist de kendi
    # adil tabanıyla eşleştirildi (fair_flights = 8 her finalistte).
    assert gen["promising"] == [] and gen["confirmation"] is None
    assert all(c["fair_flights"] == 8 for c in prescreened)


def test_budget_and_flights_consistency_with_missing_prescreen_rows(tmp_path: Path) -> None:
    """Eksik ön eleme satırları: bütçe n_ok×12, uçuş gerçek satır; toplamlar tutarlı."""
    def rules(config: dict[str, Any], _scenario: dict[str, Any], index: int) -> Any:
        index_num = int(str(config["candidate_id"]).rsplit("-c", 1)[1])
        if index_num % 5 == 0:
            return PRESCREEN_SKIP  # c00/c05/c10/c15: hiç satır yok
        if index_num % 5 == 1 and index == 3:
            return PRESCREEN_SKIP  # c01/c06/c11: son senaryo eksik (11/12)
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
        assert gen["prescreen"]["budget"] == len(synth) * 12
        assert gen["flight_budget_breakdown"]["prescreen"] == len(synth) * 12
        breakdown = gen["flight_budget_breakdown"]
        assert gen["flight_budget"] == sum(breakdown.values())
        # D3.1: uçuş = taban + adil taban (4 finalist × count) + atıf + onay + ön eleme
        # gerçek satırları (eksik satırlar yalnız bütçede kalır).
        assert gen["flights"] == (
            breakdown["base"] + breakdown["fair_incumbent"] + breakdown["attribution"]
            + breakdown["confirm"] + actual_rows
        )
        assert breakdown["fair_incumbent"] == gen["counts"]["finalists"] * gen["count"]
        assert breakdown["attribution"] == gen["count"]
        assert gen["flights"] <= gen["flight_budget"]
        gap += breakdown["prescreen"] - actual_rows
        zero_rows = 0
        partial_rows = 0
        for c in synth:
            ps = c["prescreen"]
            assert ps["scenarios_expected"] == 12
            assert len(ps["scenario_ids"]) == ps["flights"]
            assert ps["full"] + ps["partial"] <= ps["flights"]
            assert ps["failure"] == ps["flights"] - ps["full"] - ps["partial"]
            assert ps["full_rate"] == pytest.approx(ps["full"] / 12.0)
            if ps["flights"] < 12:
                assert ps["error"] == f"eksik_satir: {ps['flights']}/12"
            else:
                assert ps["error"] is None
            zero_rows += int(ps["flights"] == 0)
            partial_rows += int(0 < ps["flights"] < 12)
        assert zero_rows >= 1 and partial_rows >= 1
        events = [e for e in _events(report) if e["event"] == "candidates_prescreened"]
        ev = next(e for e in events if e["generation"] == f"{gen['generation']:03d}")
        assert ev["flights"] == str(actual_rows) and ev["budget"] == str(len(synth) * 12)
        assert ev["full"] == str(actual_full)
    assert report["flight_budget"] - report["flights_total"] == gap
    assert gap == sum(
        gen["prescreen"]["budget"] - gen["prescreen"]["flights"] for gen in report["generations"]
    )


@pytest.mark.sim
def test_resume_old_state_without_prescreen_breakdown_loads_zero(tmp_path: Path) -> None:
    """Eski (D3.1 öncesi) state: breakdown'da prescreen + fair_incumbent 0 yüklenir; gen 1 eklenir."""
    root = tmp_path / "old_state"
    first, _ = run_fake(
        root, n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
    )
    # 1 nesil good (count=20): taban 100 + adil taban 80 + atıf 20 + ön eleme 168
    # (14×12) + onay 500 + çapa 250 = 1118.
    assert first["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "prescreen": 168,
        "confirm": 750,
    }
    assert first["flight_budget"] == first["flights_total"] == 1118
    state_path = root / "w12_state.json"
    state = _read_json(state_path)
    # Eski state taklidi: üst düzey breakdown'da prescreen ve fair_incumbent anahtarları YOK
    # (prescreen D3'te, fair_incumbent D3.1'de eklendi — ikisi de 0 ile yüklenmeli).
    state["flight_budget_breakdown"].pop("prescreen")
    state["flight_budget_breakdown"].pop("fair_incumbent")
    assert "prescreen" not in state["flight_budget_breakdown"]
    assert "fair_incumbent" not in state["flight_budget_breakdown"]
    state["params"]["n_generations"] = 2
    state["next_generation"] = 1
    state["stopped_reason"] = ""
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    resumed, calls = run_fake(root, resume=True, mode="good", workers=1, synth_workers=1)
    assert resumed["resumed"] is True
    assert resumed["completed"] == 2 and resumed["stopped_reason"] == "completed"
    gen0, gen1 = resumed["generations"]
    # Eski nesil kaydı korunur; gen 1 (good, count=20) — 2 nesil good akışının gen1'i:
    # adil taban 80, atıf 20, ön eleme 168 (14 sentez-ok × 12), onay 1000
    # (250 need_more → 500 held) → 1368.
    assert gen0["flight_budget_breakdown"]["prescreen"] == 168
    assert gen0["flight_budget_breakdown"]["fair_incumbent"] == 80
    assert gen1["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "prescreen": 168,
        "confirm": 1000,
    }
    assert gen1["flights"] == 1368
    # Eski state'te prescreen ve fair_incumbent 0 yüklendi → toplam breakdown'da gen0'ın
    # 168 + 80'i YOK; gen1'inkiler (80 + 168) var.
    expected_breakdown = {
        "base": 200, "fair_incumbent": 80, "attribution": 40, "prescreen": 168,
        "confirm": 1750,
    }
    assert resumed["flight_budget_breakdown"] == expected_breakdown
    # flight_budget state'ten 1118 olarak okunur + gen 1 bütçesi 1368 = 2486; breakdown
    # toplamı 2238 (fark 248 = eski state'in raporlayamadığı gen0 ön elemesi 168 + adil taban 80).
    assert resumed["flight_budget"] == 2486
    assert sum(expected_breakdown.values()) == 2238
    assert resumed["flight_budget"] - sum(expected_breakdown.values()) == 248
    assert resumed["flights_total"] == gen0["flights"] + gen1["flights"] == 1118 + 1368
    state_after = _read_json(state_path)
    assert state_after["flight_budget_breakdown"] == expected_breakdown
    assert state_after["flight_budget"] == 2486
    # Resume yalnız gen 1'i koştu (eval_seed=1501); gen1'de 16 aday sentez-ok.
    eval_seeds = [
        c["seed"] for c in calls
        if _call_kind(c) in ("eval_champion", "eval_finalist", "fair_incumbent")
    ]
    assert eval_seeds and set(eval_seeds) == {1501}
    assert not any(_call_kind(c) == "eval_champion" and c["generation"] == 0 for c in calls)
    assert gen1["counts"]["synthesized_ok"] == 14
    assert [c["synth_seed"] for c in gen1["candidates"]] == [1001] * 16
    assert gen1["promising"] == ["g001-c00", "g001-c03"]
    assert gen1["confirmation"]["decision"] == "held"


@pytest.mark.sim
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
    assert (n0, n1) == (14, 14)
    # W12.2: taban gövde için nesil başına TEK sentez çağrısı (14/14 değil).
    assert synth_calls == [1000, 1001]
    assert gen0["synthesis"]["calls"] == 1 and gen1["synthesis"]["calls"] == 1
    assert gen0["synthesis"]["eligible"] == n0 and gen1["synthesis"]["eligible"] == n1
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
    assert counts["screen_failed"] == 5 and counts["synthesized_ok"] == 11
    assert counts["synthesized_ok"] + counts["screen_failed"] == 16
    assert report["errors"] == []
    failed = [c for c in gen["candidates"] if c["stage"] == "screen_failed"]
    assert failed and all(c["screen"]["ok"] is False for c in failed)
    assert all("supurme sinirda" in c["screen"]["reasons"][0] for c in failed)
    assert all(c.get("synthesis") is None for c in failed)  # sentez çağrılmadı
    assert all(c["prescreen"] is None and c["synth_seed"] == 1000 for c in failed)
    # W12.2: TABAN GÖVDE için nesil başına TEK sentez çağrısı (ekran reddi 5 aday
    # için ayrı çağrı yok); çağrılan tohum 1000, ekran reddi sentez üretmez.
    assert synth_calls == [1000]
    assert gen["synthesis"]["calls"] == 1
    assert gen["synthesis"]["eligible"] == counts["synthesized_ok"] == 11
    assert gen["synthesis"]["ok"] == 11 and gen["synthesis"]["failed"] == 0
    assert all(c["autopilot_source"] == "base_airframe" for c in gen["candidates"] if c["stage"] != "screen_failed")
    # Ön eleme yalnız sentez-ok adaylara uygulanır; ekran reddi ön elemede YOK.
    assert counts["prescreened"] == counts["synthesized_ok"] == 11
    assert len(ps_calls) == 1
    failed_ids = {c["candidate_id"] for c in failed}
    assert ps_calls[0]["candidate_ids"] == [
        c["candidate_id"] for c in gen["candidates"] if c["stage"] != "screen_failed"
    ]
    assert set(ps_calls[0]["candidate_ids"]).isdisjoint(failed_ids)
    assert all(c["prescreen"] is not None for c in gen["candidates"] if c["candidate_id"] not in failed_ids)
    # Bütçe (D3.1): taban 40 (5×8) + adil taban 32 (4×8) + atıf 8 (1×8: airframe_only)
    # + ön eleme 132 (11×12) + onay 0 (bad: umut veren yok) = 212; uçuş = 212.
    assert gen["prescreen"]["candidates"] == 11 and gen["prescreen"]["budget"] == 132
    assert gen["prescreen"]["flights"] == 132 and gen["prescreen"]["full"] == 132
    assert report["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 32, "attribution": 8, "prescreen": 132,
        "confirm": 0,
    }
    assert report["flights_total"] == report["flight_budget"] == 212
    assert gen["flights"] == gen["flight_budget"] == 212


def test_elimination_synth_failed_and_flight_error_are_recorded(tmp_path: Path) -> None:
    """W12.2: ortak sentez (taban gövde) fail → tüm screened synth_failed + TEK hata."""
    synth_calls = {"n": 0}

    def synth_always_fails(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls["n"] += 1
        return {
            "ok": False, "autopilot_def": None, "method": "structured",
            "margins": {"ok": False}, "trim_points": [], "reasons": ["marj gecmedi"],
            "objective": {"selected": None, "stage1": None}, "elapsed_s": 0.0,
        }

    ps_calls: list[dict[str, Any]] = []
    report, run_calls = run_fake(
        tmp_path / "synth_fail", n_generations=1, count=8, base_seed=43, max_minutes=0.0,
        mode="bad", synthesize_fn=synth_always_fails,
        prescreen_fn=make_fake_prescreen(calls=ps_calls), workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    n_screened = gen["synthesis"]["eligible"]
    assert synth_calls["n"] == 1
    assert gen["synthesis"]["calls"] == 1 and gen["synthesis"]["seed"] == 1000
    assert gen["synthesis"]["ok"] == 0 and gen["synthesis"]["failed"] == n_screened
    assert gen["synthesis"]["airframe"] == "base"
    assert gen["synthesis"]["reasons"] == ["marj gecmedi"]
    assert gen["autopilot_source"] == "base_airframe"
    assert counts["synthesized_ok"] == 0 and counts["synth_failed"] == n_screened
    assert counts["screen_failed"] == 16 - n_screened and n_screened == 14
    assert counts["prescreened"] == 0 and counts["finalists"] == 0 and counts["flown"] == 0
    # Ortak fail → errors'a TEK kayıt (config="base"), aday başına hata yok.
    assert len(report["errors"]) == 1
    error = report["errors"][0]
    assert error["generation"] == 0 and error["stage"] == "synthesis"
    assert error["config"] == "base" and "marj gecmedi" in error["error"]
    failed = [c for c in gen["candidates"] if c["stage"] == "synth_failed"]
    assert len(failed) == n_screened
    for cand in failed:
        assert cand["synthesis"]["ok"] is False
        assert cand["synthesis"]["error"] is None
        assert "marj gecmedi" in cand["synthesis"]["reasons"]
        assert cand["synthesis"]["seed"] == 1000
        assert cand["autopilot_source"] == "base_airframe"
        assert cand["prescreen"] is None and cand["synth_seed"] == 1000
        assert cand["flown"] is False
        # D3.1 fitness: sentez-fail 100 (+5·obj_norm; objective yoksa 100.0).
        assert cand["fitness"] == 100.0
    other = [
        c for c in gen["candidates"]
        if c["stage"] in ("screen_failed", "propose_failed", "duplicate_fingerprint")
    ]
    assert len(other) == 16 - n_screened
    assert all(c["autopilot_source"] is None and c["synthesis"] is None for c in other)
    assert ps_calls == []
    assert gen["prescreen"]["candidates"] == 0
    assert gen["prescreen"]["flights"] == 0 and gen["prescreen"]["budget"] == 0
    assert gen["finalist_ids"] == [] and gen["promising"] == []
    assert gen["confirmation"] is None and gen["attribution"] is None
    # Yalnız şampiyon uçuşu (count=8): taban 40; adil taban/atıf/ön eleme/onay 0.
    assert [_call_kind(c) for c in run_calls] == ["eval_champion"]
    assert gen["flights"] == 8 and gen["flight_budget"] == 40
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 0, "attribution": 0, "prescreen": 0,
        "confirm": 0,
    }
    assert report["flights_total"] == 8 and report["flight_budget"] == 40
    assert report["flight_budget_breakdown"] == gen["flight_budget_breakdown"]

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
    # aday prescreen alanları ve ön eleme bütçesi (14 sentez-ok × 12 = 168; 16 adaydan
    # 2'si ekran reddi) vardır. W12.3: ön eleme AYRI havuz (20'lik havuzdan 12 senaryo).
    ps_ids_1800 = [
        f"m1800-{i:06d}" for i in w12_loop.PRESCREEN_SCENARIO_INDICES
    ]
    assert gen["prescreen"] == {
        "candidates": 14, "scenarios": 12, "pool_size": 20,
        "indices": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17],
        "seed": 1800, "eval_seed": 1500,
        "scenario_ids": ps_ids_1800,
        "flights": 168, "full": 168, "budget": 168,
    }
    assert gen["prescreen_seed"] == 1800
    assert gen["counts"]["prescreened"] == gen["counts"]["synthesized_ok"] == 14
    assert sum(1 for c in gen["candidates"] if c["prescreen"] is not None) == 14
    assert all(c["prescreen"] is None for c in gen["candidates"] if c["synthesis"] is None)
    # Şampiyon uçuşu düşünce değerlendirme/adil taban/atıf hiç başlamaz: breakdown'da
    # yalnız taban 40 + ön eleme 168 vardır (D3.1 kalemi fair_incumbent: 0).
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 0, "attribution": 0, "prescreen": 168,
        "confirm": 0,
    }
    assert gen["flights"] == 168 and gen["flight_budget"] == 208
    assert report["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 0, "attribution": 0, "prescreen": 168,
        "confirm": 0,
    }
    assert report["flights_total"] == 168 and report["flight_budget"] == 208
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
    assert confirmation["flights"] == 1250
    assert confirmation["final"] == second["result"]
    assert confirmation["baseline"] == "fair_incumbent_same_autopilot"
    assert [pool["baseline"] for pool in confirmation["pools"]] == [
        "fair_incumbent", "fair_incumbent"
    ]
    assert gen["promoted"] is True and gen["selected_candidate_id"] == confirmation["candidate_id"]
    # ladder: tüm finalistlerin (c00..c03) adil yakıt deltası eşit (−0.02) → beraberlikte
    # en düşük boş kütle = g000-c02 (6304,00 kg; c00 6500,57; c01 6611,70; c03 6668,48).
    assert gen["selected_candidate_id"] == "g000-c02"
    assert report["champion"]["generation"] == 0 and report["champion"]["origin"] == "candidate"
    assert report["champion"]["candidate_id"] == "g000-c02"
    assert report["champion"]["confirm"]["decision"] == "promoted"
    assert [h["event"] for h in report["champion_history"]] == ["initial", "promoted"]
    # Bütçe (D3.1): taban 100 + adil taban 80 (4×20) + atıf 20 (1×20) + ön eleme 168
    # (14×12) + onay 1000 + çapa 250 = 1618.
    assert report["flight_budget"] == 1618
    assert report["flights_total"] == 1618
    expected_breakdown = {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "confirm": 1250,
        "prescreen": 168,
    }
    assert report["flight_budget_breakdown"] == expected_breakdown
    assert gen["flight_budget_breakdown"] == expected_breakdown
    assert gen["flights"] == 1618
    assert gen["prescreen"]["flights"] == 168 and gen["prescreen"]["candidates"] == 14
    # Onay çağrıları: 250 aday + 250 adil taban × 2 havuz; n_flights VERİLMEDİ → n_pairs=250/500.
    # Adil taban tarafı = ŞAMPİYON GÖVDE + ADAYIN AP'Sİ (aynı otopilot).
    confirm_calls = [c for c in calls if _call_kind(c).startswith("confirm_")]
    assert len(confirm_calls) == 5
    assert [_call_kind(c) for c in confirm_calls] == [
        "confirm_candidate", "confirm_fair_incumbent", "confirm_candidate",
        "confirm_fair_incumbent", "confirm_anchor",
    ]
    assert [c["count"] for c in confirm_calls] == [250] * 5
    assert [c["seed"] for c in confirm_calls] == [5000, 5000, 5007, 5007, 5000]
    assert all(len(c["scenarios"]) == 250 for c in confirm_calls)
    assert confirm_calls[0]["scenarios"] == confirm_calls[1]["scenarios"]
    assert confirm_calls[2]["scenarios"] == confirm_calls[3]["scenarios"]
    assert confirm_calls[0]["scenarios"] != confirm_calls[2]["scenarios"]
    assert confirm_calls[1]["aircraft_id"] == "jet_f16class_g000"
    assert confirm_calls[1]["aircraft_def"] == confirm_calls[3]["aircraft_def"]
    assert confirm_calls[1]["autopilot_name"] == confirm_calls[0]["autopilot_name"]
    assert confirm_calls[1]["autopilot_def"] == confirm_calls[0]["autopilot_def"]
    assert confirm_calls[0]["aircraft_def"] != confirm_calls[1]["aircraft_def"]
    assert "fair_incumbent" in Path(confirm_calls[1]["out_root"]).parts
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
    assert all(event["score_version"] == "w12-v2" for event in events)


def test_promotion_meta_helper_and_evaluate_promotion_call_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D3.1: 4 finalist × (adil taban + gerçek şampiyon) 20'lik + 250/500 onay = 10 çağrı.

    Meta ``{empty_kg, score_version}``; ``n_flights``/``max_pairs`` kwarg'ı yok.
    """
    assert w12_loop._promotion_meta(BASE_DEF) == {
        "score_version": "w12-v2",
        "empty_kg": 6400.0,
    }
    no_mass = copy.deepcopy(BASE_DEF)
    no_mass.pop("mass")
    assert w12_loop._promotion_meta(no_mass) == {"score_version": "w12-v2"}
    assert w12_loop._promotion_meta({}) == {"score_version": "w12-v2"}

    captured: list[dict[str, Any]] = []
    real = w12_loop.evaluate_promotion

    def wrapper(cand_rows: Any, inc_rows: Any, **kwargs: Any) -> dict[str, Any]:
        captured.append(
            {
                "n": len(cand_rows),
                "n_inc": len(inc_rows),
                "kwargs": kwargs,
                "cand_id": id(cand_rows),
                "inc_id": id(inc_rows),
            }
        )
        return real(cand_rows, inc_rows, **kwargs)

    monkeypatch.setattr(w12_loop, "evaluate_promotion", wrapper)
    report, _ = run_fake(
        tmp_path / "meta", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="ladder", workers=1, synth_workers=1,
    )
    # 4 finalist × 2 değerlendirme (adil taban = fair_incumbent + bilgi: gerçek şampiyon)
    # = 8 çağrı (20'lik) + onay 250 + onay 500 + çapa 250 = 11 çağrı.
    assert len(captured) == 11
    assert captured[-1]["kwargs"] == {}  # çapa yalnız güvenlik kıyası: meta verilmez
    for call in captured[:-1]:
        kwargs = call["kwargs"]
        assert "n_flights" not in kwargs and "max_pairs" not in kwargs
        assert call["n"] == call["n_inc"]
        for side in ("candidate_meta", "incumbent_meta"):
            meta = kwargs[side]
            assert meta["score_version"] == "w12-v2"
            assert isinstance(meta["empty_kg"], float) and meta["empty_kg"] > 0.0
    # İlk 8 çağrı finalist çiftleri: aynı aday satırları iki kez — önce adil taban
    # (fair_incumbent satırları), sonra gerçek şampiyon satırları (nesil başına aynı nesne).
    assert [c["n"] for c in captured] == [20] * 8 + [250, 500, 250]
    for pair_start in range(0, 8, 2):
        assert captured[pair_start]["cand_id"] == captured[pair_start + 1]["cand_id"]
        assert captured[pair_start]["inc_id"] != captured[pair_start + 1]["inc_id"]
        assert captured[pair_start]["inc_id"] != captured[pair_start]["cand_id"]
    # Çiftler arasında aday satırları farklı finalistlere aittir (4 farklı aday).
    assert len({captured[k]["cand_id"] for k in range(0, 8, 2)}) == 4
    # İkinci çağrıların taban satırı tüm nesilde aynı şampiyon satır listesidir.
    assert len({captured[k]["inc_id"] for k in range(1, 8, 2)}) == 1
    confirmation = report["generations"][0]["confirmation"]
    assert [pool["result"]["n_pairs"] for pool in confirmation["pools"]] == [250, 500]
    assert [pool["result"]["score_version"] for pool in confirmation["pools"]] == ["w12-v2", "w12-v2"]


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
    assert pool["baseline"] == "fair_incumbent"
    assert pool["result"]["decision"] == "promoted" and pool["result"]["n_pairs"] == 250
    assert pool["result"]["fuel_delta_kg_per_nm"] == pytest.approx(-0.256)
    assert pool["result"]["fuel_rel_delta"] == pytest.approx(-0.256 / 3.152)
    assert confirmation["flights"] == 750
    assert confirmation["baseline"] == "fair_incumbent_same_autopilot"
    expected_breakdown = {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "confirm": 750,
        "prescreen": 168,
    }
    assert gen["flight_budget"] == 1118
    assert gen["flights"] == 1118
    assert gen["flight_budget_breakdown"] == expected_breakdown
    assert report["flight_budget"] == 1118 and report["flights_total"] == 1118
    assert report["flight_budget_breakdown"] == expected_breakdown
    assert gen["promoted"] is True
    # good (gen0): +0.015 AP katkısı iki tarafta da var → fark yalnız gövde; W12.2'de
    # tüm adaylar aynı ortak AP'yi paylaşır → finalistler c00..c03; en iyi delta −0.256
    # (af 0,08'de doyan c01 ve c03); beraberlikte en düşük boş kütle → c01 (6611,70 kg).
    assert gen["selected_candidate_id"] == "g000-c01"
    assert report["champion"]["candidate_id"] == "g000-c01"
    confirm_calls = [c for c in calls if _call_kind(c).startswith("confirm_")]
    assert len(confirm_calls) == 3  # ikinci havuz yok; terfi → çapa
    assert [_call_kind(c) for c in confirm_calls] == [
        "confirm_candidate", "confirm_fair_incumbent", "confirm_anchor"
    ]
    assert all(c["count"] == 250 and c["seed"] == 5000 for c in confirm_calls)
    assert confirm_calls[0]["aircraft_def"] != confirm_calls[1]["aircraft_def"]
    assert confirm_calls[0]["autopilot_def"] == confirm_calls[1]["autopilot_def"]
    assert confirm_calls[1]["aircraft_id"] == "jet_f16class_g000"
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
    expected_breakdown = {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "confirm": 500,
        "prescreen": 168,
    }
    assert gen["flight_budget"] == 868
    assert gen["flights"] == 868
    assert gen["flight_budget_breakdown"] == expected_breakdown
    assert report["flight_budget"] == 868
    assert report["flight_budget_breakdown"] == expected_breakdown
    # Değerlendirme (good) adil tabana göre iyi → umut veren 4 finalist (c00..c03);
    # onay havuzunda aday anlamlı geriler (+0.16 kg/nm) → 250'de doğrudan held.
    # Seçilen en iyi: delta −0,256 (c01/c03) → eşitlikte daha düşük boş kütle c01.
    assert gen["promising"] and gen["selected_candidate_id"] == "g000-c01"
    assert pool["result"]["fuel_delta_kg_per_nm"] == pytest.approx(0.16)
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
    # Bütçe (D3.1): taban 100 + adil taban 80 + atıf 20 + ön eleme 168 (14×12) + onay 0 = 368.
    assert report["flight_budget"] == 368
    assert report["flights_total"] == 368
    assert report["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "confirm": 0,
        "prescreen": 168,
    }
    assert gen["flights"] == 368 and gen["flight_budget"] == 368
    assert not any(_call_kind(c).startswith("confirm_") for c in calls)
    # Adil kıyas (bad): aday 3.36 vs adil taban 3.136 → delta +0.224 (kötü) → umut veren yok.
    assert all(
        c["screening"]["fuel_delta_kg_per_nm"] == pytest.approx(0.224)
        for c in gen["candidates"] if c["is_finalist"]
    )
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
        "airframe", "autopilot", "same_autopilot",
    }
    for name in ("combined", "champion", "airframe_only", "autopilot_only"):
        block = attribution[name]
        assert isinstance(block, dict), name
        assert required_block_keys <= set(block), name
        assert block["n_flights"] == 20
    assert attribution["errors"] == []
    assert attribution["baseline"] == "fair_incumbent_same_autopilot"
    # D3.1 blok semantiği: aynı otopilot bayrağı (combined & autopilot_only True) ve gövde/AP rolleri.
    assert (attribution["combined"]["airframe"], attribution["combined"]["autopilot"],
            attribution["combined"]["same_autopilot"]) == ("candidate", "candidate", True)
    assert (attribution["champion"]["airframe"], attribution["champion"]["autopilot"],
            attribution["champion"]["same_autopilot"]) == ("champion", "champion", False)
    assert (attribution["airframe_only"]["airframe"], attribution["airframe_only"]["autopilot"],
            attribution["airframe_only"]["same_autopilot"]) == ("candidate", "default", False)
    assert (attribution["autopilot_only"]["airframe"], attribution["autopilot_only"]["autopilot"],
            attribution["autopilot_only"]["same_autopilot"]) == ("champion", "candidate", True)
    best_id = attribution["candidate_id"]
    by_id = {c["candidate_id"]: c for c in gen["candidates"]}
    best = by_id[best_id]
    assert best["is_finalist"] and best["flown"]
    # combined = en iyi finalistin kendi değerlendirmesi + güvenlik özeti.
    assert attribution["combined"]["n_flights"] == best["eval_rows_summary"]["n_flights"]
    assert attribution["combined"]["safety_ok"] == best["screening"]["safety"]["ok"]
    assert attribution["combined"]["vetoes"] == best["screening"]["veto_reasons"]
    # autopilot_only = fair_incumbent satırları (şampiyon gövde + aday AP) — ek uçuş yok,
    # blok özeti finalistin fair_incumbent_rows_summary'siyle birebir.
    assert attribution["autopilot_only"]["fuel_per_nm_kg"] == pytest.approx(
        best["fair_incumbent_rows_summary"]["fuel_per_nm_kg"]
    )
    assert attribution["autopilot_only"]["full"] == best["fair_incumbent_rows_summary"]["full"]
    assert best["fair_flights"] == 20
    # champion bloğu: şampiyon uçuş özeti (safety_ok=True, veto yok).
    assert attribution["champion"]["safety_ok"] is True and attribution["champion"]["vetoes"] == []
    # airframe_only (gövde yalnız) daha ucuz yakıt: bad modda aday AP'si sentezli tarafta
    # −0.05 (3.36), varsayılan AP'li airframe_only +0.02 (3.136) → combined > airframe_only.
    assert attribution["airframe_only"]["fuel_per_nm_kg"] < attribution["combined"]["fuel_per_nm_kg"]
    assert attribution["airframe_only"]["fuel_per_nm_kg"] == pytest.approx(3.136, abs=1e-9)
    assert attribution["combined"]["fuel_per_nm_kg"] == pytest.approx(3.36, abs=1e-9)
    # Diğer finalistler: yalnız combined (+ bayraklar); diğer bloklar None.
    for c in gen["candidates"]:
        if c["is_finalist"] and c["flown"] and c["candidate_id"] != best_id:
            assert c["attribution"] is not None
            assert set(c["attribution"]) == {"combined", "airframe_only", "autopilot_only", "champion"}
            assert c["attribution"]["combined"]["n_flights"] == 20
            assert c["attribution"]["combined"]["same_autopilot"] is True
            assert c["attribution"]["combined"]["airframe"] == "candidate"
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
    # Çağrılar (D3.1): 1 şampiyon + 4 finalist + 4 adil taban (fair_incumbent) + 1 atıf
    # (airframe_only) = 10; atıf bütçesi 20 uçuş (1×count), adil taban 80 (4×20).
    # Ön eleme ayrı bütçe kalemi (14×12=168 satır, fake prescreen run_fn çağırmaz).
    assert len(calls) == 10
    kinds = [_call_kind(c) for c in calls]
    assert kinds.count("eval_champion") == 1 and kinds.count("eval_finalist") == 4
    assert kinds.count("fair_incumbent") == 4
    assert kinds.count("attribution_airframe_only") == 1
    assert kinds.count("attribution_autopilot_only") == 0
    assert gen["flight_budget_breakdown"] == {
        "base": 100, "fair_incumbent": 80, "attribution": 20, "confirm": 0,
        "prescreen": 168,
    }
    assert gen["flights"] == 368 and report["flight_budget"] == 368
    assert gen["prescreen"]["flights"] == 168 and gen["prescreen"]["full"] == 168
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
            "fingerprint": fp, "genes": {}, "x": [0.5] * 11, "aircraft_def": {},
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
    cma = W12CmaEs([0.5] * 11, sigma=CMA_SIGMA0)
    specs = w12_loop._sample_candidate_genomes(cma, [], 0, 43)
    assert len(specs) == 16
    assert [spec["source"] for spec in specs] == ["cma"] * 8 + ["archive"] * 4 + ["diversity"] * 4
    assert [spec["index"] for spec in specs] == list(range(16))
    # Arşiv boşken elitler CMA dağılımıyla doldurulur (archive_fill="cma").
    elites = specs[8:12]
    assert all(spec["archive_fill"] == "cma" and spec["parent_fingerprint"] is None for spec in elites)
    assert specs[0].get("archive_fill") is None and specs[0].get("parent_fingerprint") is None
    assert specs[4].get("archive_fill") is None  # CMA örnekleri elit alanı taşımaz
    # Tüm x'ler [0,1]^11; genler çözülmüş ve sınırlar içinde.
    for spec in specs:
        assert len(spec["x"]) == 11 and all(0.0 <= value <= 1.0 for value in spec["x"])
        assert set(spec["genes"]) == set(w12_loop.W12_GENE_KEYS)
        for key in w12_loop.W12_GENE_KEYS:
            low, high = w12_loop.W12_GENE_BOUNDS[key]
            assert low - 1e-9 <= spec["genes"][key] <= high + 1e-9
    # Determinizm: aynı cma + aynı tohum → birebir aynı örnekler.
    specs_again = w12_loop._sample_candidate_genomes(W12CmaEs([0.5] * 11, sigma=CMA_SIGMA0), [], 0, 43)
    assert specs == specs_again
    # Arşiv doluysa elitler arşiv genlerine tohumlu mutasyonla türetilir.
    archive = [
        {"fingerprint": f"fp-{i}", "x": [0.2 + 0.1 * i] * 11} for i in range(6)
    ]
    specs_filled = w12_loop._sample_candidate_genomes(
        W12CmaEs([0.5] * 11, sigma=CMA_SIGMA0), archive, 1, 43
    )
    filled_elites = specs_filled[8:12]
    assert [spec["parent_fingerprint"] for spec in filled_elites] == ["fp-0", "fp-1", "fp-2", "fp-3"]
    assert all(spec["archive_fill"] is None for spec in filled_elites)
    assert all(all(0.0 <= v <= 1.0 for v in spec["x"]) for spec in specs_filled)
    assert all(any(abs(v - 0.5) > 1e-6 for v in spec["x"]) for spec in specs_filled[8:])


def test_cma_es_contract_and_cma_update_per_generation(tmp_path: Path) -> None:
    cma = W12CmaEs([0.5] * 11, sigma=CMA_SIGMA0)
    assert cma.dim == 11 and cma.lam == CMA_LAMBDA == 8 and cma.mu == CMA_MU == 4
    rng = random.Random(123)
    xs = cma.ask(rng)
    assert len(xs) == 8 and all(len(x) == 11 and all(0.0 <= v <= 1.0 for v in x) for x in xs)
    before = cma.to_dict()
    assert before["generation"] == 0 and before["sigma"] == pytest.approx(0.25)
    update = cma.tell(xs, [float(i) for i in range(8)])
    after = cma.to_dict()
    assert set(update) == {"sigma", "norm_ps", "hsig", "generation", "mean"}
    assert update["generation"] == 1 and after["generation"] == 1
    assert after["mean"] != before["mean"] and after["sigma"] != before["sigma"]
    assert 1e-4 <= after["sigma"] <= 1.0
    assert all(0.0 <= value <= 1.0 for value in after["mean"])
    assert len(after["C"]) == 11 and len(after["C"][0]) == 11
    # Sıralama önemli: ters uygunluk ters yöne çeker.
    other = W12CmaEs([0.5] * 11, sigma=CMA_SIGMA0)
    other.tell(xs, [float(7 - i) for i in range(8)])
    assert other.to_dict()["mean"] != after["mean"]
    # Roundtrip ve deterministik örnekleme (aynı tohum aynı örnekler).
    restored = W12CmaEs.from_dict(json.loads(json.dumps(after)))
    assert restored.to_dict() == after
    assert cma.sample(random.Random(7), 3) == restored.sample(random.Random(7), 3)
    # Geniş sigma'da bile [0,1] kırpımı korunur.
    wide = W12CmaEs([0.0, 1.0] + [0.5] * 9, sigma=1.0)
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
    nan_mean["mean"] = [float("nan")] * 11
    with pytest.raises(ValueError):
        W12CmaEs.from_dict(nan_mean)
    with pytest.raises(ValueError):
        W12CmaEs([0.5] * 11, sigma=0.0)
    with pytest.raises(ValueError):
        W12CmaEs([0.5] * 11, lam=1)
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
        assert len(record["cma_after"]["mean"]) == 11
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
        # D3.1 tohum ofseti onay bandını daraltır: seed 47 (ofset 4) → 66, seed 42 (ofset 42) → 61.
        ("n67_s47", {"n_generations": 67, "count": 4, "base_seed": 47}),
        ("n62_s42", {"n_generations": 62, "count": 4, "base_seed": 42}),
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
    # Boş bellek payı ayrı testte (test_w12_5_infra); burada yalnız CPU/ortam kuralı ölçülür.
    monkeypatch.setattr("orchestrator.workers.available_memory_mb", lambda: None)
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
        "score_version": "w12-v2",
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
        "flight_budget_breakdown": {
            "base": 100, "fair_incumbent": 0, "attribution": 40, "confirm": 0,
            "prescreen": 0,
        },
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
    assert "Strateji         : w12 (score_version=w12-v2)" in out
    assert "Nesil sayısı     : 2" in out
    # D3.1 dry-run metinleri: adil taban + tohum ofseti + güncel bütçe/seçim satırları.
    assert (
        "Nesil başına uçuş: 20 senaryo/config × 5 config (4 finalist + şampiyon) + "
        "adil taban 4×count (şampiyon gövde + aday AP)"
    ) in out
    assert "Tohum ofseti     : offset = base_seed mod 43 = 43 mod 43 = 0" in out
    assert (
        "Sentez tohumları : 1000 + g + 10·offset (= 1000 + g; taban gövde, nesil başına "
        "1 sentez; adaylar aynı AP'yi paylaşır) → 1000–1486 bandı"
    ) in out
    assert "nesil içi TÜM adaylar aynı ayar havuzu" not in out
    assert "1000–1299 bandı" not in out and "((g·40" not in out
    assert (
        "Ön eleme tohumu  : prescreen_seed = 1800 + g + 3·offset (= 1800 + g; ayrı havuz, "
        "eval'den bağımsız 20'lik havuzdan 12 senaryo: grid 0–9 + MC 12,17; "
        "1800–1992 bandı) (gen_000:1800, gen_001:1801)"
    ) in out
    assert (
        "eval_seed = 1500 + g + 5·offset (= 1500 + g) (gen_000:1500, gen_001:1501)"
    ) in out
    assert (
        "Adil kıyas       : fair_incumbent = şampiyon gövde + ortak sentezli AP "
        "(taban gövde sentezi; aynı otopilot; 4×count uçuş); onayda şampiyon tarafı da "
        "şampiyon gövde + aynı AP"
    ) in out
    assert "İşçiler          : uçuş " in out and "sentez seri (taban gövde, nesil başına 1 sentez;" in out
    assert "kullanılmaz; W12_SYNTH_WORKERS/EVO_WORKERS" in out
    assert (
        "Onay havuzu      : confirm_seed = 5000 + 15g + 2·offset (= 5000 + 15g; "
        "+7 ikinci 250) (gen_000:5000+7, gen_001:5015+7)"
    ) in out
    assert "Süre bütçesi     : 30 dk" in out
    assert "Süre bütçesi     : sınırsız" not in out
    assert (
        "Aday akışı       : 16 aday = 8 CMA-ES + 4 arşiv/elit + 4 çeşitlilik → screen → "
        "sentez (TABAN GÖVDE, nesil başına 1 sentez; adaylar aynı AP'yi paylaşır) → "
        "uçuş ön elemesi (ayrı havuz: 12 senaryo = grid 0–9 + MC 12,17) → 4 finalist"
    ) in out
    assert (
        "Ön eleme         : finalist sırası = (kaza az, temas etmeyen az, sert iniş az, "
        "12/12 full, ortak-havuz objective, aday sırası); bütçe n_ok×12 ≤ 192 uçuş/nesil"
    ) in out
    assert (
        "Uçuş bütçesi     : nesil başına 100 (5×20: şampiyon + 4 finalist) + adil taban "
        "80 (4×20 fair_incumbent) + atıf 20 (airframe_only) + ön eleme ≤ 192 (n_ok×12) "
        "+ onay 0/500/1000"
    ) in out
    assert (
        "Seçim kuralı     : w12-v2 — güvenlik kapısı (crash/hard_landing sayı tabanlı "
        "tolerans: izin=max(1, %1·n)/G≤3.0/temas≤15kt/hız takibi) → yakıt GA'sı "
        "(250 çift, belirsizse 500) → terfi"
    ) in out
    assert "python -m orchestrator.cli run-gens --strategy w12 --n 2 --count 20 --seed 43" in out
    assert not (root / "w12_state.json").exists()
    assert not (root / "run_state.json").exists()
    assert not (root / "w12_events.jsonl").exists()
    assert not (root / "artifacts").exists()

    # --seed 47 → ofset 4: sentez 1040+g, eval 1520+g, onay 5008+15g (+7 ikinci 250).
    code_47 = cli.main(
        ["run-gens", "--n", "2", "--count", "20", "--seed", "47", "--root", str(root),
         "--dry-run"]
    )
    out_47 = capsys.readouterr().out
    assert code_47 == cli.EXIT_OK
    assert "Tohum ofseti     : offset = base_seed mod 43 = 47 mod 43 = 4" in out_47
    assert "10·offset (= 1040 + g; taban gövde" in out_47
    assert (
        "prescreen_seed = 1800 + g + 3·offset (= 1812 + g; ayrı havuz, eval'den bağımsız "
        "20'lik havuzdan 12 senaryo: grid 0–9 + MC 12,17; 1800–1992 bandı) "
        "(gen_000:1812, gen_001:1813)"
    ) in out_47
    assert "5·offset (= 1520 + g) (gen_000:1520, gen_001:1521)" in out_47
    assert "2·offset (= 5008 + 15g; +7 ikinci 250) (gen_000:5008+7, gen_001:5023+7)" in out_47
    assert "run-gens --strategy w12 --n 2 --count 20 --seed 47" in out_47
    assert not (root / "w12_state.json").exists()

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
        # D3.1: ofsetli tohumda üst sınır daralır (seed 47 → ofset 4 → en fazla 66 nesil).
        (["--seed", "47", "--n", "67"], "--n 1..66"),
        (["--seed", "-1"], "negatif olmayan tamsayı"),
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
    assert "Strateji         : w12 (score_version=w12-v2)" in captured.out
    assert "Plan / sonuç     : 1 nesil → 1 tamam, 0 hata" in captured.out
    assert "gen_000: held" in captured.out
    assert "Güvenlik geçen   : %50.0 (1/2)" in captured.out
    assert "Uçan farklı gövde: 3" in captured.out
    assert (
        "Uçuş / bütçe     : 140 / 140 (taban 100, adil taban 0, atıf 40, ön eleme 0, onay 0)"
    ) in captured.out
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
        "score_version": "w12-v2",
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
    assert "Strateji          : w12 (score_version=w12-v2)" in out_status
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
    assert "Strateji          : w12 (score_version=w12-v2)" in out_status2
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
        w12_sel.ensure_compatible_score_version("w10-v1", "w12-v2")
    w12_sel.ensure_compatible_score_version({"score_version": "w12-v2"}, {"score_version": "w12-v2"})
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
        w12_sel.ensure_compatible_score_version(on_disk, {"score_version": "w12-v2"})
    with pytest.raises(ValueError):
        multigen.run_generations(n_generations=1, count=2, out_root=tmp_path / "bad", workers=0)


# ------------------------------------------------------------------ 9) D3.1 — tohum ofseti / fitness


def test_seed_offset_47_shifts_synth_eval_confirm_and_generation_limit(tmp_path: Path) -> None:
    """``base_seed=47`` (ofset 4): sentez 1040+g, eval 1520+g, onay 5008+15g (+7); n ≤ 66."""
    synth_calls: list[int] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls.append(int(seed))
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    report, calls = run_fake(
        tmp_path / "seed47", n_generations=1, count=8, base_seed=47, max_minutes=0.0,
        mode="ladder", workers=1, synth_workers=1, synthesize_fn=recording_synth,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    n_ok = counts["synthesized_ok"]
    assert n_ok == 13 and counts["screen_failed"] == 3 and counts["synth_failed"] == 0
    # W12.2: sentez TABAN GÖVDE için nesil başına TEK çağrı (tohum 1040, gen0/ofset 4).
    assert [c["synth_seed"] for c in gen["candidates"]] == [1040] * 16
    assert synth_calls == [1040]
    assert gen["synthesis"]["calls"] == 1 and gen["synthesis"]["seed"] == 1040
    assert gen["synthesis"]["eligible"] == 13 and gen["synthesis"]["ok"] == 13
    assert gen["autopilot_source"] == "base_airframe"
    assert all(
        c["synthesis"] is None or c["synthesis"]["seed"] == 1040 for c in gen["candidates"]
    )
    # Değerlendirme tohumu 1520: eval/fair çağrıları m1520-...; ön eleme AYRI havuz 1812
    # (W12.2 sızıntı düzeltmesi: m1520-* DEĞİL, m1812-*).
    assert gen["eval_seed"] == 1520 and gen["prescreen_seed"] == 1812
    eval_like = [
        c for c in calls
        if _call_kind(c) in ("eval_champion", "eval_finalist", "fair_incumbent")
    ]
    assert eval_like and all(c["seed"] == 1520 for c in eval_like)
    assert all(c["scenarios"][0].startswith("m1520-") for c in eval_like)
    ps_ids_1812 = [
        f"m1812-{i:06d}" for i in w12_loop.PRESCREEN_SCENARIO_INDICES
    ]
    assert gen["prescreen"]["scenario_ids"] == ps_ids_1812
    assert gen["prescreen"]["seed"] == 1812 and gen["prescreen"]["eval_seed"] == 1520
    assert gen["prescreen"]["pool_size"] == 20
    assert gen["prescreen"]["indices"] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17]
    assert all(
        set(c["scenarios"]).isdisjoint(ps_ids_1812)
        for c in eval_like
    )
    events = _events(report)
    gen_started = next(e for e in events if e["event"] == "gen_started")
    assert gen_started["eval_seed"] == "1520" and gen_started["prescreen_seed"] == "1812"
    ev_pre = next(e for e in events if e["event"] == "candidates_prescreened")
    assert ev_pre["prescreen_seed"] == "1812"
    assert ev_pre["scenarios"] == "12" and ev_pre["pool_size"] == "20"
    assert ev_pre["indices"] == "0,1,2,3,4,5,6,7,8,9,12,17"
    # Onay tohumları: confirm250 = 5008, confirm500 = 5015 (+7 ikinci 250).
    confirmation = gen["confirmation"]
    assert confirmation is not None
    assert [pool["stage"] for pool in confirmation["pools"]] == ["confirm250", "confirm500"]
    assert [pool["seed"] for pool in confirmation["pools"]] == [5008, 5015]
    assert [pool["result"]["decision"] for pool in confirmation["pools"]] == [
        "need_more", "promoted"
    ]
    assert confirmation["decision"] == "promoted"
    confirm_calls = [c for c in calls if _call_kind(c).startswith("confirm_")]
    assert [_call_kind(c) for c in confirm_calls] == [
        "confirm_candidate", "confirm_fair_incumbent", "confirm_candidate",
        "confirm_fair_incumbent", "confirm_anchor",
    ]
    assert [c["seed"] for c in confirm_calls] == [5008, 5008, 5015, 5015, 5008]
    assert all(c["scenarios"][0].startswith("m5008-") for c in confirm_calls[:2])
    assert all(c["scenarios"][0].startswith("m5015-") for c in confirm_calls[2:4])
    # Bütçe: taban 40 + adil taban 32 + atıf 8 + ön eleme n_ok×12 (= 156) + onay 1000 + çapa 250 = 1486.
    prescreen_budget = n_ok * 12
    assert prescreen_budget == 156 and gen["prescreen"]["budget"] == prescreen_budget
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 32, "attribution": 8,
        "prescreen": prescreen_budget, "confirm": 1250,
    }
    assert report["flight_budget"] == 1330 + prescreen_budget == 1486
    assert report["flight_budget"] == sum(report["flight_budget_breakdown"].values())
    assert report["flights_total"] == report["flight_budget"]
    # Sınır: ofset 4 → en fazla 66 nesil; ofset 42 → 61; aşan istek açık ValueError.
    assert w12_loop.max_generations_for_seed(47) == 66
    assert w12_loop.max_generations_for_seed(42) == 61
    fake_run, _ = make_fake_run("bad")
    base_kwargs = {
        "out_root": tmp_path / "limit", "propose_fn": fake_propose, "screen_fn": fake_screen,
        "synthesize_fn": fake_synthesize, "run_fn": fake_run, "prescreen_fn": fake_prescreen,
        "workers": 1, "synth_workers": 1, "count": 4,
    }
    with pytest.raises(ValueError, match="en fazla 66"):
        w12_loop.run_w12_generations(n_generations=67, base_seed=47, **base_kwargs)
    with pytest.raises(ValueError, match="en fazla 61"):
        w12_loop.run_w12_generations(n_generations=62, base_seed=42, **base_kwargs)
    assert not (tmp_path / "limit" / "w12_state.json").exists()


def test_fitness_differentiation_objective_norm_and_stage_values(tmp_path: Path) -> None:
    """D3.1 fitness: düz 75 yığılması yok — 60+cezalar (sentez-ok finalist değil), 100+5·norm, 150+, 200+."""
    ranks, ok_objectives = w12_loop._objective_norm_ranks(
        [
            {"index": 0, "synthesis": {"ok": True, "objective_selected": 30.0}},
            {"index": 1, "synthesis": {"ok": True, "objective_selected": 10.0}},
            {"index": 2, "synthesis": {"ok": True, "objective_selected": 20.0}},
            {"index": 3, "synthesis": {"ok": True, "objective_selected": None, "objective_stage1": 40.0}},
            {"index": 4, "synthesis": {"ok": True, "objective_selected": None, "objective_stage1": None}},
            {"index": 5, "synthesis": {"ok": False, "objective_selected": 5.0}},
            {"index": 6, "synthesis": None},
        ]
    )
    assert ok_objectives == [10.0, 20.0, 30.0, 40.0]
    assert set(ranks) == {0, 1, 2, 3}
    assert ranks[1] == 0.0
    assert ranks[2] == pytest.approx(1 / 3)
    assert ranks[0] == pytest.approx(2 / 3)
    assert ranks[3] == pytest.approx(1.0)
    single_norm, single_objs = w12_loop._objective_norm_ranks(
        [{"index": 0, "synthesis": {"ok": True, "objective_selected": 5.0}}]
    )
    assert single_norm == {0: 0.0} and single_objs == [5.0]
    assert w12_loop._objective_norm_ranks([]) == ({}, [])

    f = w12_loop._candidate_fitness
    flown_ok = {
        "stage": "flown", "index": 0,
        "screening": {
            "safety": {"ok": True}, "veto_reasons": [],
            "fuel_rel_delta": -0.05, "fuel_coverage_ok": True,
        },
    }
    assert f(flown_ok) == pytest.approx(-0.05)
    # Yakıt kanıtı yok (delta None) ya da kapsam yetersiz (coverage False) → 1.0.
    assert f({**flown_ok, "screening": {
        "safety": {"ok": True}, "veto_reasons": [], "fuel_rel_delta": None,
        "fuel_coverage_ok": True,
    }}) == 1.0
    assert f({**flown_ok, "screening": {
        "safety": {"ok": True}, "veto_reasons": [], "fuel_rel_delta": -0.05,
        "fuel_coverage_ok": False,
    }}) == 1.0
    assert f({**flown_ok, "screening": {
        "safety": {"ok": False}, "veto_reasons": ["crash_artisi"]
    }}) == pytest.approx(10.1)
    assert f({**flown_ok, "screening": {
        "safety": {"ok": False}, "veto_reasons": ["a", "b", "c"]
    }}) == pytest.approx(10.3)
    assert f({"stage": "flight_error", "index": 2}) == 50.0

    def not_finalist(index: int, full_rate: float, crash: int, hard: int) -> dict[str, Any]:
        return {
            "stage": "not_in_top4", "index": index,
            "prescreen": {
                "full_rate": full_rate, "crash_count": crash,
                "hard_landing_count": hard,
            },
        }

    best_nf = not_finalist(3, 1.0, 0, 0)
    assert f(best_nf, obj_norm=0.0) == pytest.approx(60.003)
    assert f(best_nf, obj_norm=None) == pytest.approx(60.003)  # obj_norm yoksa 0
    worst_nf = not_finalist(7, 0.75, 1, 1)
    assert f(worst_nf, obj_norm=1.0) == pytest.approx(60.0 + 6.25 + 16.0 + 6.0 + 0.007)
    assert f(worst_nf, obj_norm=0.0) == pytest.approx(60.0 + 6.25 + 16.0 + 0.007)
    # Tam 3/4 full: 25·(1−0,75) = 6,25; 3 kaza/sert: 3×8 = 24; obj_norm 1 → 6.
    assert f(not_finalist(15, 0.75, 2, 1), obj_norm=1.0) == pytest.approx(
        60.0 + 6.25 + 24.0 + 6.0 + 0.015
    )
    # İndeks tie-break: aynı ölçüm/norm, farklı indeks → farklı değer; düz 75 yok.
    assert f(best_nf, obj_norm=0.0) != f(not_finalist(4, 1.0, 0, 0), obj_norm=0.0)
    assert f(best_nf, obj_norm=0.0) < 70.0
    assert f(worst_nf, obj_norm=1.0) > 85.0
    # Sentez-fail 100 + 5·obj_norm; ekran 150+; öneri 200+ (0.001·index tie-break).
    assert f({"stage": "synth_failed", "index": 3}) == 100.0
    assert f({"stage": "synth_failed", "index": 3}, obj_norm=0.5) == pytest.approx(102.5)
    assert f({"stage": "screen_failed", "index": 4}) == pytest.approx(150.004)
    assert f({"stage": "propose_failed", "index": 5}) == pytest.approx(200.005)
    assert f({"stage": "duplicate_fingerprint", "index": 6}) == pytest.approx(200.006)

    # Uçtan uca (good, gen0, count=20): finalist olmayan 10 sentez-ok adayın fitness'ı
    # tekil ve [60, 100); formül = 60 + 6·obj_norm + 0.001·index (hepsi 12/12 full, 0 kaza).
    report, _ = run_fake(
        tmp_path / "fitness", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
    )
    gen = report["generations"][0]
    candidates = gen["candidates"]
    synthesized_ok = [
        c for c in candidates
        if c["synthesis"] is not None and c["synthesis"]["ok"]
    ]
    assert len(synthesized_ok) == 14
    ordered = sorted(
        synthesized_ok, key=lambda c: (c["synthesis"]["objective_selected"], c["index"])
    )
    n_ok = len(ordered)
    expected_norm = {
        c["candidate_id"]: rank / (n_ok - 1) for rank, c in enumerate(ordered)
    }
    not_top = [c for c in candidates if c["stage"] == "not_in_top4"]
    assert len(not_top) == 10
    values = [c["fitness"] for c in not_top]
    assert len(set(values)) == len(values)  # düz 75 yığılması yok
    assert all(60.0 <= v < 100.0 and v != 75.0 for v in values)
    for c in not_top:
        assert c["prescreen"]["full"] == 12 and c["prescreen"]["crash_count"] == 0
        assert c["fitness"] == pytest.approx(
            60.0 + 6.0 * expected_norm[c["candidate_id"]] + 0.001 * c["index"], abs=1e-6
        )
    # Finalistler: uçan + güvenli + yakıt deltası → fitness == fuel_rel_delta (adil tabana göre).
    for c in candidates:
        if c["is_finalist"]:
            assert c["fitness"] == pytest.approx(c["screening"]["fuel_rel_delta"])
    # Ekran reddi (gen0 c10, c11): 150 + 0.001·index.
    screen_failed = [c for c in candidates if c["stage"] == "screen_failed"]
    assert sorted(c["index"] for c in screen_failed) == [10, 11]
    for c in screen_failed:
        assert c["fitness"] == pytest.approx(150.0 + 0.001 * c["index"])
    # CMA güncellemesi yalnız 8 CMA örneğiyle yapılır (kayıt: cma_after.update).
    cma_values = [c["fitness"] for c in candidates if c["source"] == "cma"]
    assert len(cma_values) == 8 and all(isinstance(v, (int, float)) for v in cma_values)


# ------------------------------------------------------------------ 10) W12.2 — taban gövde sentezi + ayrı ön eleme havuzu


def test_base_airframe_single_synthesis_and_shared_autopilot_contract(
    tmp_path: Path,
) -> None:
    """W12.2: sentez TABAN GÖVDE + nesil başına TEK çağrı (synth_workers=4 olsa da);
    tüm screened adaylar aynı AP'yi paylaşır; aday/fair/onay çağrıları aynı AP'dedir.
    """
    base_def = w12_loop._default_base_aircraft_def()
    base_fp = w12_loop.aircraft_fingerprint(base_def)
    assert "morph_genes" not in base_def
    assert base_fp.startswith("cb3cd636aed54b5f")
    assert base_def == w12_loop._default_base_aircraft_def()
    default_ap_name = w12_loop._default_autopilot_def().get("name")
    synth_calls: list[dict[str, Any]] = []

    def recording_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        synth_calls.append(
            {
                "aircraft_def": copy.deepcopy(aircraft_def),
                "aircraft_fp": w12_loop.aircraft_fingerprint(aircraft_def),
                "base_autopilot": copy.deepcopy(base_autopilot),
                "seed": int(seed),
            }
        )
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    report, calls = run_fake(
        tmp_path / "w122_single", n_generations=2, count=8, base_seed=43,
        max_minutes=0.0, mode="good", workers=2, synth_workers=4,
        synthesize_fn=recording_synth,
    )
    gens = report["generations"]
    # (a) 2 nesil → TAM 2 sentez çağrısı (synth_workers=4 olsa bile seri/tek çağrı).
    assert len(synth_calls) == 2
    assert [c["seed"] for c in synth_calls] == [1000, 1001]
    for call in synth_calls:
        # (b) çağrılan tanım TABAN gövde (aday tanımı değil): morph_genes yok, fp taban.
        assert call["aircraft_def"] == base_def
        assert call["aircraft_fp"] == base_fp
        assert call["aircraft_def"].get("morph_genes") is None
        assert call["base_autopilot"].get("name") == default_ap_name
    events = _events(report)
    for gi, gen in enumerate(gens):
        counts = gen["counts"]
        synth = gen["synthesis"]
        screened_count = counts["synthesized_ok"] + counts["synth_failed"]
        assert screened_count >= 1
        assert gen["autopilot_source"] == "base_airframe"
        assert synth["autopilot_source"] == "base_airframe" and synth["airframe"] == "base"
        assert synth["airframe_fingerprint"] == base_fp and synth["seed"] == 1000 + gi
        assert synth["calls"] == 1 and synth["eligible"] == screened_count
        assert synth["ok"] == counts["synthesized_ok"] == screened_count
        assert synth["failed"] == counts["synth_failed"] == 0
        assert synth["method"] == "structured"
        assert isinstance(synth["objective_selected"], (int, float))
        screened = [c for c in gen["candidates"] if c["synthesis"] is not None]
        other = [c for c in gen["candidates"] if c["synthesis"] is None]
        assert len(screened) == screened_count and len(other) == 16 - screened_count
        assert all(c["autopilot_source"] == "base_airframe" for c in screened)
        assert all(c["autopilot_source"] is None for c in other)
        # Aynı sentez kaydı (ayrı kopya) ve aynı tohum tüm screened adaylarda.
        assert len({json.dumps(c["synthesis"], sort_keys=True) for c in screened}) == 1
        assert all(c["synthesis"]["seed"] == 1000 + gi and c["synthesis"]["ok"] is True for c in screened)
        assert all(c["synth_seed"] == 1000 + gi for c in gen["candidates"])
        # (c/d) eval/fair/onay uçuşlarının hepsi aynı ortak AP'yi (ad + tanım) taşır.
        tag = f"gen_{gi:03d}"
        ev_calls = [
            c for c in calls if _call_kind(c) == "eval_finalist" and tag in c["out_root"]
        ]
        fair_calls = [
            c for c in calls if _call_kind(c) == "fair_incumbent" and tag in c["out_root"]
        ]
        champ_calls = [
            c for c in calls if _call_kind(c) == "eval_champion" and tag in c["out_root"]
        ]
        confirm_calls = [
            c for c in calls
            if _call_kind(c) in ("confirm_candidate", "confirm_fair_incumbent")
            and tag in c["out_root"]
        ]
        ap_name = f"w12-fake-{1000 + gi}"
        assert len(champ_calls) == 1
        assert len(ev_calls) == counts["finalists"] and len(fair_calls) == counts["finalists"]
        assert {c["autopilot_name"] for c in ev_calls} == {ap_name}
        assert {c["autopilot_name"] for c in fair_calls} == {ap_name}
        fair_by = {Path(c["out_root"]).parts[-1]: c for c in fair_calls}
        eval_by = {Path(c["out_root"]).parts[-1]: c for c in ev_calls}
        assert set(fair_by) == set(eval_by)
        for cid in eval_by:
            assert fair_by[cid]["autopilot_def"] == eval_by[cid]["autopilot_def"]
            assert fair_by[cid]["autopilot_name"] == eval_by[cid]["autopilot_name"] == ap_name
            # Adil taban = şampiyon gövde + ortak AP (aynı otopilot, gövde farklı).
            assert fair_by[cid]["aircraft_def"] == champ_calls[0]["aircraft_def"]
            assert fair_by[cid]["aircraft_def"] != eval_by[cid]["aircraft_def"]
        # Ön eleme çağrıları da aynı ortak AP'yi taşır (config listesi).
        if confirm_calls:
            assert {c["autopilot_name"] for c in confirm_calls} == {ap_name}
            assert {c["autopilot_def"]["name"] for c in confirm_calls} == {ap_name}
        ev_synth = [
            e for e in events
            if e["event"] == "candidates_synthesized" and e.get("generation") == f"{gi:03d}"
        ]
        assert len(ev_synth) == 1
        ev = ev_synth[0]
        assert ev["airframe"] == "base"
        assert ev["synthesis_airframe_fingerprint"] == base_fp
        assert ev["autopilot_source"] == "base_airframe"
        assert ev["synth_calls"] == "1" and ev["synth_seed"] == str(1000 + gi)
        assert ev["eligible"] == str(screened_count)
        assert ev["ok"] == str(counts["synthesized_ok"]) and ev["failed"] == "0"
        assert ev["workers"] == "4"


def test_common_synthesis_failure_single_error_and_screened_zero_no_call(
    tmp_path: Path,
) -> None:
    """Ortak sentez fail → tüm screened synth_failed + errors TEK kayıt (config=base);
    screened=0 (tüm adaylar ekran reddi) → sentez HİÇ çağrılmaz."""
    base_fp = w12_loop.aircraft_fingerprint(w12_loop._default_base_aircraft_def())
    fail_counter = {"n": 0}

    def always_fail_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        fail_counter["n"] += 1
        return {
            "ok": False, "autopilot_def": None, "method": "structured",
            "margins": {"ok": False}, "trim_points": [], "reasons": ["marj gecmedi"],
            "objective": {"selected": None, "stage1": None}, "elapsed_s": 0.0,
        }

    ps_calls: list[dict[str, Any]] = []
    report, run_calls = run_fake(
        tmp_path / "synth_common_fail", n_generations=1, count=8, base_seed=43,
        max_minutes=0.0, mode="bad", synthesize_fn=always_fail_synth,
        prescreen_fn=make_fake_prescreen(calls=ps_calls), workers=1, synth_workers=4,
    )
    gen = report["generations"][0]
    counts = gen["counts"]
    n_screened = gen["synthesis"]["eligible"]
    assert fail_counter["n"] == 1
    assert gen["synthesis"]["calls"] == 1 and gen["synthesis"]["seed"] == 1000
    assert gen["synthesis"]["airframe"] == "base"
    assert gen["synthesis"]["airframe_fingerprint"] == base_fp
    assert gen["synthesis"]["ok"] == 0 and gen["synthesis"]["failed"] == n_screened
    assert counts["synthesized_ok"] == 0 and counts["synth_failed"] == n_screened == 14
    assert counts["screen_failed"] == 2 and counts["prescreened"] == 0
    assert counts["finalists"] == 0 and counts["flown"] == 0
    # Ortak fail → errors TEK kayıt (config="base"), aday başına hata kaydı yok.
    assert len(report["errors"]) == 1
    err = report["errors"][0]
    assert err["generation"] == 0 and err["stage"] == "synthesis"
    assert err["config"] == "base" and "marj gecmedi" in err["error"]
    failed_cands = [c for c in gen["candidates"] if c["stage"] == "synth_failed"]
    assert len(failed_cands) == n_screened
    for cand in failed_cands:
        assert cand["synthesis"]["ok"] is False
        assert cand["synthesis"]["seed"] == 1000
        assert "marj gecmedi" in cand["synthesis"]["reasons"]
        assert cand["autopilot_source"] == "base_airframe"
        assert cand["prescreen"] is None and cand["flown"] is False
    other_cands = [c for c in gen["candidates"] if c["stage"] == "screen_failed"]
    assert len(other_cands) == 2
    assert all(c["autopilot_source"] is None and c["synthesis"] is None for c in other_cands)
    assert gen["finalist_ids"] == [] and gen["promising"] == []
    assert gen["confirmation"] is None and gen["attribution"] is None
    # Ön eleme çağrılmadı; yalnız şampiyon uçuşu (count=8).
    assert ps_calls == []
    assert [_call_kind(c) for c in run_calls] == ["eval_champion"]
    assert gen["prescreen"]["candidates"] == 0 and gen["prescreen"]["flights"] == 0
    assert gen["prescreen"]["budget"] == 0
    assert gen["flight_budget_breakdown"] == {
        "base": 40, "fair_incumbent": 0, "attribution": 0, "prescreen": 0,
        "confirm": 0,
    }
    assert gen["flights"] == 8 and gen["flight_budget"] == 40
    assert report["flights_total"] == 8 and report["flight_budget"] == 40
    # (b) screened=0 (tüm 16 aday ekran reddi) → sentez HİÇ çağrılmaz.
    zero_counter = {"n": 0}

    def counting_synth(aircraft_def: dict, base_autopilot: dict, *, seed: int = 0) -> dict:
        zero_counter["n"] += 1
        return fake_synthesize(aircraft_def, base_autopilot, seed=seed)

    def screen_all_fail(defn: dict) -> dict:
        return {"ok": False, "reasons": ["ekran: hepsi red"], "summary": "fail"}

    report_z, _ = run_fake(
        tmp_path / "synth_no_screened", n_generations=1, count=8, base_seed=43,
        max_minutes=0.0, mode="bad", screen_fn=screen_all_fail,
        synthesize_fn=counting_synth, workers=1, synth_workers=4,
    )
    gen_z = report_z["generations"][0]
    assert zero_counter["n"] == 0
    assert gen_z["synthesis"]["calls"] == 0 and gen_z["synthesis"]["eligible"] == 0
    assert gen_z["synthesis"]["ok"] == 0 and gen_z["synthesis"]["failed"] == 0
    assert gen_z["synthesis"]["seed"] == 1000
    assert gen_z["synthesis"]["airframe"] == "base"
    assert gen_z["synthesis"]["airframe_fingerprint"] == base_fp
    assert gen_z["counts"]["screen_failed"] == 16
    assert gen_z["counts"]["synthesized_ok"] == 0 and gen_z["counts"]["synth_failed"] == 0
    assert gen_z["autopilot_source"] == "base_airframe"
    assert all(c["stage"] == "screen_failed" and c["autopilot_source"] is None
               and c["synthesis"] is None for c in gen_z["candidates"])
    assert report_z["errors"] == []
    assert gen_z["flight_budget_breakdown"]["prescreen"] == 0
    assert gen_z["flight_budget_breakdown"]["base"] == 40
    ev_zero = next(e for e in _events(report_z) if e["event"] == "candidates_synthesized")
    assert ev_zero["eligible"] == "0" and ev_zero["ok"] == "0" and ev_zero["failed"] == "0"
    assert ev_zero["synth_calls"] == "0" and ev_zero["airframe"] == "base"
    assert ev_zero["autopilot_source"] == "base_airframe"


def test_prescreen_pool_separate_from_eval_and_always_twelve(tmp_path: Path) -> None:
    """W12.3 ön eleme AYRI havuz: count=2'de bile 12 senaryo (20'lik havuzdan grid 0–9 +
    MC 12,17); eval/fair/atıf m1500-* ve ayrık; seed 47 → ön eleme m1812-*, eval m1520-*,
    onay 5008."""
    ps_indices = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17]
    ps_ids_1800 = [f"m1800-{i:06d}" for i in ps_indices]
    ps_calls: list[dict[str, Any]] = []
    report, calls = run_fake(
        tmp_path / "ps_count2", n_generations=1, count=2, base_seed=43,
        max_minutes=0.0, mode="good", workers=1, synth_workers=1,
        prescreen_fn=make_fake_prescreen(calls=ps_calls),
    )
    gen = report["generations"][0]
    assert ps_calls[0]["scenarios"] == ps_ids_1800
    assert gen["prescreen"]["scenarios"] == 12
    assert gen["prescreen"]["pool_size"] == 20 and gen["prescreen"]["indices"] == ps_indices
    assert gen["prescreen"]["seed"] == 1800 and gen["prescreen"]["eval_seed"] == 1500
    assert gen["prescreen_seed"] == 1800 and gen["eval_seed"] == 1500
    assert gen["prescreen"]["scenario_ids"] == ps_ids_1800
    assert gen["champion_flight"]["flights"] == 2
    eval_like = [
        c for c in calls
        if _call_kind(c) in (
            "eval_champion", "eval_finalist", "fair_incumbent", "attribution_airframe_only",
        )
    ]
    assert eval_like and all(
        c["count"] == 2
        and c["seed"] == 1500
        and c["scenarios"] == [f"m1500-{i:06d}" for i in range(2)]
        for c in eval_like
    )
    assert all(
        set(ps_calls[0]["scenarios"]).isdisjoint(c["scenarios"]) for c in eval_like
    )
    # seed 47 (ofset 4): ön eleme 1812, eval 1520, onay 5008 (+7 ikinci 250).
    ps_calls47: list[dict[str, Any]] = []
    report47, calls47 = run_fake(
        tmp_path / "ps_seed47", n_generations=1, count=4, base_seed=47,
        max_minutes=0.0, mode="good", workers=1, synth_workers=1,
        prescreen_fn=make_fake_prescreen(calls=ps_calls47),
    )
    gen47 = report47["generations"][0]
    ps_ids_1812 = [f"m1812-{i:06d}" for i in ps_indices]
    assert ps_calls47[0]["scenarios"] == ps_ids_1812
    assert gen47["prescreen"]["scenario_ids"] == ps_ids_1812
    assert gen47["prescreen"]["scenarios"] == 12 and gen47["prescreen"]["pool_size"] == 20
    assert gen47["prescreen"]["indices"] == ps_indices
    assert gen47["prescreen"]["seed"] == 1812 and gen47["prescreen"]["eval_seed"] == 1520
    assert gen47["prescreen_seed"] == 1812 and gen47["eval_seed"] == 1520
    non_confirm47 = [
        c for c in calls47
        if _call_kind(c) in (
            "eval_champion", "eval_finalist", "fair_incumbent", "attribution_airframe_only",
        )
    ]
    assert non_confirm47 and all(
        c["seed"] == 1520
        and c["scenarios"] == [f"m1520-{i:06d}" for i in range(4)]
        for c in non_confirm47
    )
    confirm47 = [c for c in calls47 if _call_kind(c).startswith("confirm_")]
    # Bu tohumda ilk 250 kararsız kalır → ikinci havuz (5008 + 7) da uçar.
    assert [c["seed"] for c in confirm47] == [5008, 5008, 5015, 5015]
    assert all(set(ps_calls47[0]["scenarios"]).isdisjoint(c["scenarios"]) for c in calls47)
    events47 = _events(report47)
    started47 = next(e for e in events47 if e["event"] == "gen_started")
    assert started47["eval_seed"] == "1520" and started47["prescreen_seed"] == "1812"
    presc47 = next(e for e in events47 if e["event"] == "candidates_prescreened")
    assert presc47["prescreen_seed"] == "1812"
    assert presc47["scenarios"] == "12" and presc47["pool_size"] == "20"
    assert presc47["indices"] == "0,1,2,3,4,5,6,7,8,9,12,17"


def test_promotion_requires_safety_against_starting_aircraft(tmp_path: Path) -> None:
    """Önceki şampiyonu geçen aday, başlangıç uçağına göre vetoluysa terfi etmez."""

    def wrapper(run_fn: Any) -> Any:
        def anchored(**kwargs: Any) -> dict:
            result = run_fn(**kwargs)
            out_root = Path(kwargs["out_root"])
            if "anchor" in out_root.parts:
                assert kwargs["autopilot_def"]["name"] == "gen0-baseline"
                path = next(out_root.rglob("flight_summaries.json"))
                rows = json.loads(path.read_text(encoding="utf-8"))
                for row in rows:
                    row["speed_track_rms_kt"] = 7.0  # aday 8.0 → +%14 > +%10
                path.write_text(json.dumps(rows), encoding="utf-8")
            return result

        return anchored

    report, _ = run_fake(
        tmp_path / "start_veto", n_generations=1, count=20, base_seed=43, max_minutes=0.0,
        mode="good", workers=1, synth_workers=1,
        run_wrapper=wrapper,
    )
    gen = report["generations"][0]
    confirmation = gen["confirmation"]
    assert confirmation["raw_decision"] == "promoted"
    assert confirmation["anchor"]["veto_reasons"] == ["hiz_takibi_yetersiz"]
    assert confirmation["decision"] == "held" and gen["promoted"] is False
    assert "başlangıç uçağına göre" in confirmation["reason"]
    assert report["champion"]["origin"] != "candidate"
