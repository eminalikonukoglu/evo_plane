"""W12 D1 — Taban kapısı (KAPI 1) ölçüm betiği.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D1 A5 + KAPI 1. Dört ölçüm
tek betikte toplanır; her biri JSON üretir ve eşik altında sıfırdan farklı
çıkış kodu döndürür:

* ``--mode gate`` (varsayılan): tohum başına ``--count`` görev senaryosu
  (varsayılan 44 ve 145 × 20 = 40 uçuş). Varsayılan tanım
  ``default_aircraft_definition()`` = ``AircraftDefinition.example()``
  (**W12.6: 2 × 76000 N = 152 kN iki motorlu taban**, parmak izi
  ``cb3cd636aed54b5f...``; W12 D1 KAPI 1 fallback'indeki geçici tek motor
  1 × 129000 N kaldırıldı) + ``DEFAULT_AUTOPILOT_DEF``,
  ``use_twin_commands=True``, gerçek JSBSim. Eşik: toplam
  ``full_success >= --min-full`` (varsayılan 38/40). ``--aircraft example``
  ve ``example_two_engine`` artık birebir aynı 2 × 76000 N tanımıdır (alias
  korunur); ``symmetry`` ve ``static-thrust`` kipleri bu iki motorlu itkiyi
  ölçer (W12.6: statik itki 151 978.55 N / 152 000 N = 0.999859, simetri
  farkı 0).
* ``--mode continuity``: aynı ``--count`` (varsayılan 20, tohum ``--seeds``
  ilk değeri = 44) senaryoda seyir 450 kt vs 449 kt profili karşılaştırılır
  (senaryolar yalnız ``phases[2].speed_kt`` ile ayrılır). Fark = outcome ya
  da ``failure_reasons`` farkı; eşik en çok 1 uçuş (``passed``).
* ``--mode symmetry``: rüzgârsız düz koşuda iki motorun itkisi — legacy
  varyant yüklenir, tüm motorlar ``set-running=1``, ``flight.py::_write``
  fan-out kuralıyla gaz 0.5 (skaler 0.5, ``[0]`` 0.5, ``[1]`` 1.0), 2 s
  beklenir, ``propulsion/engine[i]/thrust-lbs`` okunur. Eşik: göreli fark
  ``< %1``.
* ``--mode static-thrust``: legacy varyantta statik toplam itki (öteleme
  integratörü kapalı, tam gaz fan-out, 2 s) → ``thrust_n`` toplamının tanım
  ``count × max_thrust_n`` değerine oranı ±%3 içinde olmalı.
* ``--mode all``: dördünü sırayla koşar, tek JSON yazar; herhangi biri
  başarısızsa çıkış kodu 1.

JSON çıktısı ``--json <yol>`` ile yazılır (verilmezse
``<repo>/artifacts/w12_gate1/<mode>.json``; ``all`` için ``gate1.json``).
Uçuşlar ``ProcessPoolExecutor`` + ``runner_jsbsim.runner.worker_entry`` ile
senaryo başına paralel koşar (varsayılan işçi: ``min(max(1, cpu − 4),
uçuş sayısı)``; ``--workers`` ile değiştirilir). Varyant havuz başlamadan
ana süreçte bir kez hazırlanır (önbellek ısınması; işçiler önbellekten okur).

**W12 D2 — ``--autopilot {default,synthesized}`` + ``--synth-seed``:** gate
(ve continuity) ölçümü taban otopilot ``DEFAULT_AUTOPILOT_DEF`` (``default``,
varsayılan) yerine KAPI 2 "sentez" ölçümü için
``px4_twin.synthesis.synthesize_autopilot(aircraft_def, DEFAULT_AUTOPILOT_DEF,
seed=--synth-seed)`` çıktısının ``autopilot_def``'i ile koşulabilir
(``synthesized``; varsayılan ``--synth-seed 0``). JSON üst düzeyinde
``autopilot`` (``"default"`` | ``"synthesized"``), ``synth_seed`` (int | None)
ve sentezlide ``synthesis`` özeti (ok/method/objective/margins/stage1/stage2/
elapsed_s) taşınır. Gate özeti ayrıca KAPI 2 "temas hızı" satırı için
``per_seed[].td_speed_error_abs_median_kt`` ve üst düzey
``td_speed_error_abs_median_kt`` (tüm uçuşların medyan |td_speed_error_kt|)
alanlarını raporlar; her uçuş kaydı ``td_speed_error_kt`` taşır.

Çıkış kodları: 0 geçti, 1 eşik altı (kapı başarısız), 2 kullanım hatası ya
da eksik simülasyon bağımlılığı (``jsbsim``).

Kullanım::

    python scripts/baseline_gate.py --mode gate --seeds 44,145 --count 20 \\
        --min-full 38 --json artifacts/w12_gate1/gate.json
    python scripts/baseline_gate.py --mode all --json artifacts/w12_gate1/gate1.json
    python scripts/baseline_gate.py --mode gate --autopilot synthesized \\
        --seeds 44,145 --count 20 --min-full 38 --workers 20 \\
        --json artifacts/w12_gate2/default_synth_gate.json
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR: Path = Path(__file__).resolve().parent
REPO_ROOT: Path = SCRIPT_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_SEEDS: str = "44,145"
DEFAULT_COUNT: int = 20
DEFAULT_MIN_FULL: int = 38
DEFAULT_MAX_DIFF: int = 1
DEFAULT_AIRCRAFT: str = "example"
DEFAULT_AUTOPILOT: str = "default"
DEFAULT_SYNTH_SEED: int = 0
AUTOPILOT_MODES: tuple[str, ...] = ("default", "synthesized")
GATE_RUNS_DEFAULTS: tuple[str, ...] = ("gate", "continuity", "symmetry", "static-thrust", "all")

SYMMETRY_THROTTLE: float = 0.5
SYMMETRY_SECONDS: float = 2.0
SYMMETRY_MAX_REL_DIFF: float = 0.01
STATIC_THROTTLE: float = 1.0
STATIC_SECONDS: float = 2.0
STATIC_TOLERANCE: float = 0.03
LBF_TO_N: float = 4.4482216152605

CRUISE_SPEED_A_KT: float = 450.0
CRUISE_SPEED_B_KT: float = 449.0


# --------------------------------------------------------------------------- yardımcılar


def _utc_now() -> str:
    """ISO-8601 UTC zaman damgası (saniye duyarlı)."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def parse_seeds(text: str) -> list[int]:
    """``"44,145"`` → ``[44, 145]``; boş/geçersiz/negatif değer ``ValueError``."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("--seeds boş olamaz (ör. 44,145)")
    seeds: list[int] = []
    for part in text.split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"--seeds içinde boş değer: {text!r}")
        try:
            value = int(token)
        except ValueError as exc:
            raise ValueError(f"--seeds tam sayı değil: {token!r}") from exc
        if value < 0:
            raise ValueError(f"--seeds negatif olamaz: {value}")
        if value in seeds:
            raise ValueError(f"--seeds yinelenen tohum: {value}")
        seeds.append(value)
    return seeds


def default_workers(flight_count: int) -> int:
    """Varsayılan işçi sayısı: ``min(max(1, cpu − 4), uçuş sayısı)``."""
    cpu = os.cpu_count() or 1
    return max(1, min(max(1, cpu - 4), max(1, int(flight_count))))


def _effective_workers(workers: int | None, flight_count: int) -> int:
    """İstenen işçiyi uçuş sayısına kırpar (en az 1)."""
    requested = default_workers(flight_count) if workers is None else int(workers)
    if requested < 1:
        raise ValueError(f"workers en az 1 olmalı: {requested}")
    return max(1, min(requested, max(1, flight_count)))


def aircraft_definition(name: str) -> dict[str, Any]:
    """``--aircraft`` adını ``aircraft_def`` sözlüğüne çevirir.

    ``"example"`` → ``default_aircraft_definition().to_dict()`` (varsayılan;
    W12.6: ``example()`` ile birebir aynı 2 × 76000 N iki motorlu taban).
    ``"example_two_engine"`` (alias ``"example2"``) → donmuş sözleşme
    örneği ``AircraftDefinition.example().to_dict()`` (2 × 76000 N; artık
    ``"example"`` ile birebir aynı). Diğer adlar ``airframe.families`` aile
    presetleridir (``conventional``, ``flying_wing``, ... — generated yol).
    """
    from airframe.definition import AircraftDefinition, default_aircraft_definition

    key = str(name).strip()
    if key == "example":
        return default_aircraft_definition().to_dict()
    if key in ("example_two_engine", "example2"):
        return AircraftDefinition.example().to_dict()
    from airframe.families import FAMILY_ORDER, family_definition

    if key in FAMILY_ORDER:
        return family_definition(key, generation=0)
    raise ValueError(
        f"bilinmeyen --aircraft: {name!r} "
        f"(izinli: example, example_two_engine, {', '.join(FAMILY_ORDER)})"
    )


def _median(values: Sequence[float]) -> float | None:
    """Sayı dizisinin medyanı; boşsa ``None``."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _synthesis_brief(result: Any) -> dict[str, Any]:
    """``synthesize_autopilot`` dönüşünü JSON'a uygun kısa sentez özetine çevirir."""
    if not isinstance(result, dict):
        return {"ok": False, "method": None, "reasons": ["sentez sözlük dönmedi"]}
    margins_raw = result.get("margins") if isinstance(result.get("margins"), dict) else {}
    stage1_raw = result.get("stage1") if isinstance(result.get("stage1"), dict) else None
    stage2_raw = result.get("stage2") if isinstance(result.get("stage2"), dict) else None

    def _num(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    brief: dict[str, Any] = {
        "ok": bool(result.get("ok", False)),
        "method": result.get("method"),
        "reasons": [str(item) for item in (result.get("reasons") or [])],
        "margins": {
            "ok": bool(margins_raw.get("ok", False)),
            "worst_gain_margin_db": _num(margins_raw.get("worst_gain_margin_db")),
            "worst_phase_margin_deg": _num(margins_raw.get("worst_phase_margin_deg")),
            "gain_margin_min_db": _num(margins_raw.get("gain_margin_min_db")),
            "phase_margin_min_deg": _num(margins_raw.get("phase_margin_min_deg")),
        },
        "trim_points": len(result.get("trim_points") or []),
        "objective": (
            copy.deepcopy(result.get("objective"))
            if isinstance(result.get("objective"), dict)
            else None
        ),
        "elapsed_s": _num(result.get("elapsed_s")),
    }
    if stage1_raw is not None:
        brief["stage1"] = {
            "objective": _num(stage1_raw.get("objective")),
            "base_objective": _num(stage1_raw.get("base_objective")),
            "segment_calls": stage1_raw.get("segment_calls"),
            "improved": list(stage1_raw.get("improved") or []),
            "tuning_scenario_seed": stage1_raw.get("tuning_scenario_seed"),
            "tuning_pool": copy.deepcopy(stage1_raw.get("tuning_pool")),
        }
    if stage2_raw is not None:
        brief["stage2"] = {
            "attempted": bool(stage2_raw.get("attempted", False)),
            "points_ok": stage2_raw.get("points_ok"),
            "points_total": stage2_raw.get("points_total"),
            "margin_ok": bool(stage2_raw.get("margin_ok", False)),
            "objective": _num(stage2_raw.get("objective")),
            "selected": bool(stage2_raw.get("selected", False)),
            "reason": stage2_raw.get("reason"),
            "segment_calls": stage2_raw.get("segment_calls"),
            "elapsed_s": _num(stage2_raw.get("elapsed_s")),
        }
    return brief


def synthesized_autopilot(
    aircraft_def: dict[str, Any], *, seed: int = DEFAULT_SYNTH_SEED
) -> tuple[dict[str, Any], dict[str, Any]]:
    """KAPI 2 sentez otopilotu: ``synthesize_autopilot(aircraft_def, DEFAULT, seed)``.

    Returns:
        ``(autopilot_def, synthesis_brief)``. Sentez ``autopilot_def``
        üretemezse ``RuntimeError`` (çağıran kullanım hatası olarak raporlar).
    """
    from px4_twin.synthesis import synthesize_autopilot
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    result = synthesize_autopilot(
        copy.deepcopy(dict(aircraft_def)),
        copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF)),
        seed=int(seed),
    )
    autopilot_def = result.get("autopilot_def") if isinstance(result, dict) else None
    if not isinstance(autopilot_def, dict):
        reasons = result.get("reasons") if isinstance(result, dict) else None
        # Sözleşme: sentez çıktısı eksikse çağıran kullanım hatası (rc 2) raporlar.
        raise RuntimeError(f"sentez autopilot_def üretmedi: {reasons}")  # noqa: TRY004
    return copy.deepcopy(autopilot_def), _synthesis_brief(result)


def _td_abs_values(summaries: Sequence[dict[str, Any]]) -> list[float]:
    """Özetlerdeki temas hızı hatalarının (``td_speed_error_kt``) mutlak değerleri."""
    values: list[float] = []
    for summary in summaries:
        error = summary.get("td_speed_error_kt")
        if (
            isinstance(error, (int, float))
            and not isinstance(error, bool)
            and math.isfinite(float(error))
        ):
            values.append(abs(float(error)))
    return values


def _infra_failure_summary(scenario: dict[str, Any], exc: BaseException) -> dict[str, Any]:
    """İşçi görevi istisnayla düşerse kapı kaydı (altyapı hatası)."""
    return {
        "scenario_id": scenario.get("scenario_id"),
        "tier": "tier1",
        "outcome": "failure",
        "max_g": 0.0,
        "failure_reasons": [],
        "infra_failure": True,
        "infra_error": f"{type(exc).__name__}: {exc}"[:500],
    }


# --------------------------------------------------------------------------- uçuş havuzu


def _flight_task(
    scenario: dict[str, Any],
    aircraft_def: dict[str, Any],
    autopilot_def: dict[str, Any],
) -> dict[str, Any]:
    """Tek senaryoyu ``worker_entry`` ile koşar ve özetini döndürür (picklable).

    ``worker_entry`` senaryo başına istisnayı izole edip bir kez yeniden dener;
    başarısızsa ``infra_failure: True`` özeti döner. Burada yalnız jsbsim
    eksikliği gibi görev düzeyi istisnalar yakalanır.
    """
    from runner_jsbsim.runner import worker_entry

    try:
        summaries = worker_entry(
            [scenario],
            "",
            dict(autopilot_def),
            None,
            True,
            1.0,
            None,
            aircraft_def,
        )
    except Exception as exc:  # noqa: BLE001 — kapı kaydı düşsün, havuz çökmesin
        return _infra_failure_summary(scenario, exc)
    if summaries:
        return summaries[0]
    return {
        "scenario_id": scenario.get("scenario_id"),
        "tier": "tier1",
        "outcome": "failure",
        "max_g": 0.0,
        "failure_reasons": [],
        "infra_failure": True,
        "infra_error": "worker_entry özet döndürmedi",
    }


def run_flights(
    scenarios: Sequence[dict[str, Any]],
    aircraft_def: dict[str, Any],
    *,
    workers: int | None = None,
    autopilot_def: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Senaryoları paralel gerçek JSBSim uçuşlarıyla koşar; sıra korunur.

    ``ProcessPoolExecutor`` her senaryoyu ayrı görev olarak ``_flight_task``'e
    verir (``worker_entry`` + ``use_twin_commands=True`` + ``aircraft_def``).
    Sonuç listesi girdi sırasıyla hizalıdır; aynı ``scenario_id`` iki kez
    geçse bile (süreklilik A/B çifti) çakışma olmaz.
    """
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    items = [copy.deepcopy(dict(scenario)) for scenario in scenarios]
    if not items:
        return []
    ap_def = copy.deepcopy(
        dict(DEFAULT_AUTOPILOT_DEF) if autopilot_def is None else dict(autopilot_def)
    )
    definition = copy.deepcopy(dict(aircraft_def))
    effective = _effective_workers(workers, len(items))
    if effective == 1:
        return [_flight_task(scenario, definition, ap_def) for scenario in items]

    ordered: list[dict[str, Any] | None] = [None] * len(items)
    with ProcessPoolExecutor(max_workers=effective) as executor:
        futures = {
            executor.submit(_flight_task, item, definition, ap_def): index
            for index, item in enumerate(items)
        }
        for future in as_completed(futures):
            index = futures[future]
            try:
                ordered[index] = future.result()
            except Exception as exc:  # noqa: BLE001 — işçi çökmesi kayda geçer
                ordered[index] = _infra_failure_summary(items[index], exc)
    return [
        summary if summary is not None else _infra_failure_summary(items[i], RuntimeError("özet yok"))
        for i, summary in enumerate(ordered)
    ]


def _prewarm_variant(aircraft_def: dict[str, Any]) -> dict[str, Any]:
    """Varyantı ana süreçte hazırlar (önbellek ısınır) ve kanıt özetini döner."""
    from runner_jsbsim import flight as flight_mod

    entry = flight_mod.prepare_aircraft_variant(copy.deepcopy(aircraft_def))
    manifest = entry.get("manifest") if isinstance(entry, dict) else None
    manifest = manifest if isinstance(manifest, dict) else {}
    block = manifest.get("engine_patch") if isinstance(manifest.get("engine_patch"), dict) else None
    applied: bool | None = None
    skip_reason: str | None = None
    if block is not None:
        applied = bool(block.get("applied", True))
        raw_skip = block.get("skip_reason")
        skip_reason = raw_skip if isinstance(raw_skip, str) and raw_skip else None
    if entry.get("engine_patch") is False:
        applied = False
        entry_skip = entry.get("engine_patch_skip_reason")
        if isinstance(entry_skip, str) and entry_skip:
            skip_reason = entry_skip
    return {
        "aircraft_id": entry.get("aircraft_id"),
        "model": entry.get("model"),
        "cache_key": entry.get("cache_key"),
        "from_cache": bool(entry.get("from_cache", False)),
        "export_s": entry.get("export_s"),
        "engine_patch_applied": applied,
        "engine_patch_skip_reason": skip_reason,
    }


# --------------------------------------------------------------------------- gate


def summarize_seed(
    seed: int, summaries: Sequence[dict[str, Any]], count: int
) -> dict[str, Any]:
    """Bir tohumun ``flight_summary`` listesini kapı özetine çevirir (saf)."""
    outcomes: dict[str, int] = {"full_success": 0, "partial_success": 0, "failure": 0}
    reasons: dict[str, int] = {}
    speeds: list[float] = []
    gs: list[float] = []
    td_abs = _td_abs_values(summaries)
    flights: list[dict[str, Any]] = []
    for summary in summaries:
        outcome = str(summary.get("outcome"))
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        summary_reasons = [str(r) for r in (summary.get("failure_reasons") or [])]
        for reason in summary_reasons:
            reasons[reason] = reasons.get(reason, 0) + 1
        max_g = summary.get("max_g")
        if (
            isinstance(max_g, (int, float))
            and not isinstance(max_g, bool)
            and math.isfinite(float(max_g))
        ):
            gs.append(float(max_g))
        touchdown = summary.get("touchdown")
        vc_kt = touchdown.get("vc_kt") if isinstance(touchdown, dict) else None
        if (
            isinstance(vc_kt, (int, float))
            and not isinstance(vc_kt, bool)
            and math.isfinite(float(vc_kt))
        ):
            speeds.append(float(vc_kt))
        td_error = summary.get("td_speed_error_kt")
        if (
            isinstance(td_error, bool)
            or not isinstance(td_error, (int, float))
            or not math.isfinite(float(td_error))
        ):
            td_error = None
        else:
            td_error = float(td_error)
        flights.append(
            {
                "scenario_id": summary.get("scenario_id"),
                "outcome": outcome,
                "failure_reasons": summary_reasons,
                "max_g": max_g,
                "touchdown_vc_kt": vc_kt,
                "td_speed_error_kt": td_error,
                "infra_failure": bool(summary.get("infra_failure", False)),
            }
        )
    full = outcomes.get("full_success", 0)
    partial = outcomes.get("partial_success", 0)
    failure = outcomes.get("failure", 0)
    median_speed = _median(speeds)
    median_abs_td = _median(td_abs)
    return {
        "seed": int(seed),
        "count": int(count),
        "full": full,
        "partial": partial,
        "failure": failure,
        "full_rate": round(full / count, 6) if count else 0.0,
        "outcomes": outcomes,
        "failure_reasons": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
        "touchdown_speed_kt_median": round(median_speed, 3) if median_speed is not None else None,
        "touchdown_speed_kt_n": len(speeds),
        "td_speed_error_abs_median_kt": (
            round(median_abs_td, 3) if median_abs_td is not None else None
        ),
        "td_speed_error_kt_n": len(td_abs),
        "max_g": {
            "max": round(max(gs), 4) if gs else None,
            "mean": round(sum(gs) / len(gs), 4) if gs else None,
        },
        "failures": [flight for flight in flights if flight["outcome"] != "full_success"],
        "flights": flights,
    }


def aggregate_gate(
    seed_results: Sequence[dict[str, Any]], *, min_full: int
) -> dict[str, Any]:
    """Tohum özetlerinden toplam alanları üretir (saf; zaman/işçi dışı)."""
    total_count = sum(int(item["count"]) for item in seed_results)
    full = sum(int(item["full"]) for item in seed_results)
    partial = sum(int(item["partial"]) for item in seed_results)
    failure = sum(int(item["failure"]) for item in seed_results)
    return {
        "flights": total_count,
        "full": full,
        "partial": partial,
        "failure": failure,
        "full_rate": round(full / total_count, 6) if total_count else 0.0,
        "min_full": int(min_full),
        "passed": bool(full >= min_full),
    }


def run_gate(
    seeds: Sequence[int],
    count: int,
    min_full: int,
    aircraft_name: str,
    aircraft_def: dict[str, Any],
    *,
    workers: int | None = None,
    autopilot_def: dict[str, Any] | None = None,
    autopilot_mode: str = DEFAULT_AUTOPILOT,
    synth_seed: int | None = None,
    synthesis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """KAPI 1 taban kapısı: tohum başına ``count`` uçuş (gerçek JSBSim)."""
    from scenarios.mission import gen_mission_scenarios

    started = time.perf_counter()
    variant = _prewarm_variant(aircraft_def)
    per_seed: list[dict[str, Any]] = []
    all_summaries: list[dict[str, Any]] = []
    effective = 0
    for seed in seeds:
        scenarios = gen_mission_scenarios(int(count), seed=int(seed))
        effective = _effective_workers(workers, len(scenarios))
        summaries = run_flights(
            scenarios, aircraft_def, workers=workers, autopilot_def=autopilot_def
        )
        all_summaries.extend(summaries)
        per_seed.append(summarize_seed(int(seed), summaries, int(count)))
    totals = aggregate_gate(per_seed, min_full=min_full)
    overall_abs_td = _median(_td_abs_values(all_summaries))
    payload: dict[str, Any] = {
        "mode": "gate",
        "aircraft": aircraft_name,
        "aircraft_id": variant.get("aircraft_id"),
        "autopilot": autopilot_mode,
        "synth_seed": None if synth_seed is None else int(synth_seed),
        "variant": variant,
        "seeds": [int(seed) for seed in seeds],
        "count": int(count),
        **totals,
        "td_speed_error_abs_median_kt": (
            round(overall_abs_td, 3) if overall_abs_td is not None else None
        ),
        "per_seed": per_seed,
        "workers": effective,
        "elapsed_s": round(time.perf_counter() - started, 2),
        "generated_at": _utc_now(),
    }
    if synthesis is not None:
        payload["synthesis"] = copy.deepcopy(synthesis)
    return payload


# --------------------------------------------------------------------------- continuity


def cruise_profile(speed_kt: float) -> tuple[Any, ...]:
    """``FULL_MISSION`` kopyası; yalnız SEYIR fazı hızı ``speed_kt`` yapılır."""
    from scenarios.mission import FULL_MISSION

    return tuple(
        replace(phase, speed_kt=float(speed_kt)) if phase.name == "SEYIR" else phase
        for phase in FULL_MISSION
    )


def pairs_identical_except_cruise(
    scenarios_a: Sequence[dict[str, Any]], scenarios_b: Sequence[dict[str, Any]]
) -> bool:
    """A/B senaryo çiftleri yalnız ``phases[2].speed_kt`` ile mi ayrılıyor?"""
    if len(scenarios_a) != len(scenarios_b):
        return False
    for left, right in zip(scenarios_a, scenarios_b):
        a = copy.deepcopy(left)
        b = copy.deepcopy(right)
        try:
            phase_a = a["phases"][2]
            phase_b = b["phases"][2]
        except (KeyError, IndexError, TypeError):
            return False
        if not isinstance(phase_a, dict) or not isinstance(phase_b, dict):
            return False
        if phase_a.get("name") != "cruise" or phase_b.get("name") != "cruise":
            return False
        phase_a["speed_kt"] = 0.0
        phase_b["speed_kt"] = 0.0
        if a != b:
            return False
    return True


def _flight_brief(summary: dict[str, Any]) -> dict[str, Any]:
    """Süreklilik karşılaştırması için kompakt uçuş kaydı."""
    touchdown = summary.get("touchdown")
    vc_kt = touchdown.get("vc_kt") if isinstance(touchdown, dict) else None
    return {
        "outcome": summary.get("outcome"),
        "failure_reasons": [str(r) for r in (summary.get("failure_reasons") or [])],
        "touchdown_vc_kt": vc_kt,
        "max_g": summary.get("max_g"),
    }


def evaluate_continuity(
    scenarios_a: Sequence[dict[str, Any]],
    scenarios_b: Sequence[dict[str, Any]],
    summaries_a: Sequence[dict[str, Any]],
    summaries_b: Sequence[dict[str, Any]],
    *,
    max_diff: int = DEFAULT_MAX_DIFF,
) -> dict[str, Any]:
    """450 vs 449 kt koşularını karşılaştırır (saf; sim yok).

    Fark ölçütü: ``(outcome, failure_reasons)`` çifti farklıysa uçuş farklı
    sayılır (KAPI 1: "450 ve 449 kt farkı en çok 1 uçuş"). Touchdown anı
    farkları (ör. 0,04 sn zaman damgası) sonucu değiştirmiyorsa ayrıca
    ``touchdown_different_count`` alanında bilgi olarak raporlanır.
    """
    if len(scenarios_a) != len(scenarios_b):
        raise ValueError("continuity: A ve B senaryo sayıları eşit olmalı")
    if len(summaries_a) != len(scenarios_a) or len(summaries_b) != len(scenarios_b):
        raise ValueError("continuity: özet sayıları senaryo sayılarıyla eşit olmalı")
    diffs: list[dict[str, Any]] = []
    touchdown_diffs = 0
    for scenario_a, scenario_b, summary_a, summary_b in zip(
        scenarios_a, scenarios_b, summaries_a, summaries_b
    ):
        brief_a = _flight_brief(summary_a)
        brief_b = _flight_brief(summary_b)
        if (
            brief_a["outcome"],
            tuple(brief_a["failure_reasons"]),
        ) != (
            brief_b["outcome"],
            tuple(brief_b["failure_reasons"]),
        ):
            diffs.append(
                {
                    "scenario_id": scenario_a.get("scenario_id"),
                    "a_450": brief_a,
                    "b_449": brief_b,
                }
            )
        if summary_a.get("touchdown") != summary_b.get("touchdown"):
            touchdown_diffs += 1

    def outcome_counts(summaries: Sequence[dict[str, Any]]) -> dict[str, Any]:
        counts: dict[str, int] = {"full_success": 0, "partial_success": 0, "failure": 0}
        for summary in summaries:
            outcome = str(summary.get("outcome"))
            counts[outcome] = counts.get(outcome, 0) + 1
        return counts

    return {
        "diff_count": len(diffs),
        "diffs": diffs,
        "max_diff": int(max_diff),
        "passed": bool(len(diffs) <= max_diff),
        "touchdown_different_count": touchdown_diffs,
        "outcomes_450": outcome_counts(summaries_a),
        "outcomes_449": outcome_counts(summaries_b),
        "full_450": outcome_counts(summaries_a).get("full_success", 0),
        "full_449": outcome_counts(summaries_b).get("full_success", 0),
    }


def run_continuity(
    seed: int,
    count: int,
    aircraft_name: str,
    aircraft_def: dict[str, Any],
    *,
    workers: int | None = None,
    autopilot_def: dict[str, Any] | None = None,
    max_diff: int = DEFAULT_MAX_DIFF,
    autopilot_mode: str = DEFAULT_AUTOPILOT,
    synth_seed: int | None = None,
    synthesis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Seyir 450 vs 449 kt: aynı ``count`` senaryoda süreklilik ölçümü."""
    from scenarios.mission import gen_mission_scenarios

    started = time.perf_counter()
    scenarios_a = gen_mission_scenarios(int(count), seed=int(seed))
    scenarios_b = gen_mission_scenarios(
        int(count), seed=int(seed), profile=cruise_profile(CRUISE_SPEED_B_KT)
    )
    identical = pairs_identical_except_cruise(scenarios_a, scenarios_b)
    variant = _prewarm_variant(aircraft_def)
    combined = list(scenarios_a) + list(scenarios_b)
    effective = _effective_workers(workers, len(combined))
    summaries = run_flights(
        combined, aircraft_def, workers=workers, autopilot_def=autopilot_def
    )
    summaries_a = summaries[: len(scenarios_a)]
    summaries_b = summaries[len(scenarios_a) :]
    evaluation = evaluate_continuity(
        scenarios_a, scenarios_b, summaries_a, summaries_b, max_diff=max_diff
    )
    payload: dict[str, Any] = {
        "mode": "continuity",
        "aircraft": aircraft_name,
        "aircraft_id": variant.get("aircraft_id"),
        "autopilot": autopilot_mode,
        "synth_seed": None if synth_seed is None else int(synth_seed),
        "seed": int(seed),
        "count": int(count),
        "flights": len(combined),
        "cruise_speeds_kt": [CRUISE_SPEED_A_KT, CRUISE_SPEED_B_KT],
        "pairs_identical_except_cruise": identical,
        **evaluation,
        "workers": effective,
        "elapsed_s": round(time.perf_counter() - started, 2),
        "generated_at": _utc_now(),
    }
    if synthesis is not None:
        payload["synthesis"] = copy.deepcopy(synthesis)
    return payload


# --------------------------------------------------------------------------- motor probu


def _engine_thrust_probe(
    aircraft_def: dict[str, Any],
    *,
    throttle: float,
    seconds: float,
    hold_position: bool,
) -> dict[str, Any]:
    """Legacy varyantı yükler, gazı ``_BaselineAutopilot._write`` ile yazar,
    ``seconds`` boyunca koşar ve motor itkilerini okur (gerçek JSBSim)."""
    from runner_jsbsim import flight as flight_mod

    jsbsim = flight_mod.require_jsbsim()
    entry = flight_mod.prepare_aircraft_variant(copy.deepcopy(aircraft_def))
    scenario: dict[str, Any] = {
        "scenario_id": "gate-probe-000001",
        "seed": 1,
        "profile": "full_mission",
        "mass_kg": 9000.0,
        "cg_offset_m": 0.0,
        "wind": {
            "speed_kt": 0.0,
            "direction_deg": 0.0,
            "gust_kt": 0.0,
            "shear": {"enabled": False, "top_alt_m": 0.0},
        },
        "failure": {"type": "none", "onset_phase": "takeoff", "severity": 0.0},
    }
    fdm, psi0, _lat0, _lon0, _mass_real, _mass_frac, _mass_info = flight_mod._setup_fdm(
        jsbsim, scenario, entry
    )
    engine_count = flight_mod._resolve_engine_count(aircraft_def, entry, fdm)
    autopilot = flight_mod._BaselineAutopilot(
        psi0, dict(scenario["failure"]), engine_count=engine_count
    )
    for index in range(engine_count):
        fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)
    if hold_position:
        fdm.set_property_value("simulation/integrator/rate/translational", 0)
    autopilot._write(fdm, "fcs/throttle-cmd-norm", float(throttle))
    steps = max(1, round(float(seconds) / flight_mod.DT))
    for _ in range(steps):
        fdm.run()
    thrust_lbs = [
        float(fdm.get_property_value(f"propulsion/engine[{index}]/thrust-lbs"))
        for index in range(engine_count)
    ]
    cmd_norm = float(fdm.get_property_value("fcs/throttle-cmd-norm"))
    cmd_per_engine: list[float] = []
    pos_norm: list[float] = []
    for index in range(engine_count):
        try:
            cmd_per_engine.append(
                float(fdm.get_property_value(f"fcs/throttle-cmd-norm[{index}]"))
            )
        except Exception:  # noqa: BLE001 — bilgi alanı; yoksa 0
            cmd_per_engine.append(0.0)
        try:
            pos_norm.append(
                float(fdm.get_property_value(f"fcs/throttle-pos-norm[{index}]"))
            )
        except Exception:  # noqa: BLE001
            pos_norm.append(0.0)
    return {
        "aircraft_id": entry.get("aircraft_id"),
        "cache_key": entry.get("cache_key"),
        "engine_count": engine_count,
        "thrust_lbs": thrust_lbs,
        "throttle_cmd_norm": cmd_norm,
        "throttle_cmd_norm_per_engine": cmd_per_engine,
        "throttle_pos_norm": pos_norm,
        "mach": float(fdm.get_property_value("velocities/mach")),
    }


def run_symmetry(
    aircraft_name: str,
    aircraft_def: dict[str, Any],
    *,
    throttle: float = SYMMETRY_THROTTLE,
    seconds: float = SYMMETRY_SECONDS,
    hold_position: bool = False,
) -> dict[str, Any]:
    """Rüzgârsız düz koşuda iki motorun itki simetrisi (gaz 0.5, 2 s)."""
    started = time.perf_counter()
    probe = _engine_thrust_probe(
        aircraft_def, throttle=throttle, seconds=seconds, hold_position=hold_position
    )
    thrusts = probe["thrust_lbs"]
    if len(thrusts) >= 2:
        highest = max(abs(thrusts[0]), 1e-9)
        rel_diff = max(
            abs(thrust - thrusts[0]) / max(abs(thrust), highest) for thrust in thrusts[1:]
        )
    else:
        rel_diff = 0.0
    passed = bool(len(thrusts) >= 2 and rel_diff < SYMMETRY_MAX_REL_DIFF)
    result: dict[str, Any] = {
        "mode": "symmetry",
        "aircraft": aircraft_name,
        "aircraft_id": probe["aircraft_id"],
        "engine_count": probe["engine_count"],
        "throttle_cmd": float(throttle),
        "seconds": float(seconds),
        "hold_position": bool(hold_position),
        "thrust_lbs": [round(value, 4) for value in thrusts],
        "thrust_n": [round(value * LBF_TO_N, 3) for value in thrusts],
        "rel_diff": round(rel_diff, 8),
        "max_rel_diff": SYMMETRY_MAX_REL_DIFF,
        "passed": passed,
        "throttle_cmd_norm": probe["throttle_cmd_norm"],
        "throttle_cmd_norm_per_engine": probe["throttle_cmd_norm_per_engine"],
        "throttle_pos_norm": probe["throttle_pos_norm"],
        "mach": probe["mach"],
        "elapsed_s": round(time.perf_counter() - started, 2),
        "generated_at": _utc_now(),
    }
    if len(thrusts) < 2:
        result["note"] = "tek motorlu tanım: iki motor simetrisi ölçülemez"
    return result


def run_static_thrust(
    aircraft_name: str,
    aircraft_def: dict[str, Any],
    *,
    throttle: float = STATIC_THROTTLE,
    seconds: float = STATIC_SECONDS,
    hold_position: bool = True,
) -> dict[str, Any]:
    """Legacy varyantta statik toplam itki (tam gaz fan-out, 2 s)."""
    started = time.perf_counter()
    probe = _engine_thrust_probe(
        aircraft_def, throttle=throttle, seconds=seconds, hold_position=hold_position
    )
    engine = aircraft_def.get("engine") if isinstance(aircraft_def.get("engine"), dict) else {}
    declared_count = int(engine.get("count", probe["engine_count"]))
    max_thrust_n = float(engine.get("max_thrust_n", 0.0))
    expected_n = declared_count * max_thrust_n
    thrust_n = sum(probe["thrust_lbs"]) * LBF_TO_N
    ratio = (thrust_n / expected_n) if expected_n > 0.0 else 0.0
    passed = bool(expected_n > 0.0 and abs(ratio - 1.0) <= STATIC_TOLERANCE)
    return {
        "mode": "static-thrust",
        "aircraft": aircraft_name,
        "aircraft_id": probe["aircraft_id"],
        "engine_count": probe["engine_count"],
        "declared_engine_count": declared_count,
        "thrust_lbs": [round(value, 4) for value in probe["thrust_lbs"]],
        "per_engine_n": [round(value * LBF_TO_N, 3) for value in probe["thrust_lbs"]],
        "thrust_n": round(thrust_n, 2),
        "expected_n": round(expected_n, 2),
        "ratio": round(ratio, 6),
        "tolerance": STATIC_TOLERANCE,
        "passed": passed,
        "throttle_cmd": float(throttle),
        "seconds": float(seconds),
        "hold_position": bool(hold_position),
        "throttle_cmd_norm": probe["throttle_cmd_norm"],
        "throttle_cmd_norm_per_engine": probe["throttle_cmd_norm_per_engine"],
        "throttle_pos_norm": probe["throttle_pos_norm"],
        "mach": probe["mach"],
        "elapsed_s": round(time.perf_counter() - started, 2),
        "generated_at": _utc_now(),
    }


# --------------------------------------------------------------------------- CLI


def _default_json_path(mode: str) -> Path:
    """``--json`` verilmezse yazılacak varsayılan dosya (repo artifacts altı)."""
    name = "gate1.json" if mode == "all" else f"{mode}.json"
    return REPO_ROOT / "artifacts" / "w12_gate1" / name


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    """JSON'u UTF-8 olarak yazar (üst dizin gerekirse oluşturulur)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _print_summary(mode: str, payload: dict[str, Any]) -> None:
    """İnsan-okur kısa özet basar."""
    if mode == "all":
        print("== W12 D1 TABAN KAPISI (KAPI 1) ==")
        for name in ("gate", "continuity", "symmetry", "static-thrust"):
            block = payload["modes"].get(name)
            if isinstance(block, dict):
                _print_summary(name, block)
        print(
            f"KAPI 1: {'GEÇTİ' if payload['passed'] else 'KALDI'} · "
            f"süre {payload['elapsed_s']} sn"
        )
        return
    if mode == "gate":
        autopilot_label = payload.get("autopilot", DEFAULT_AUTOPILOT)
        if autopilot_label == "synthesized":
            autopilot_label = f"synthesized (seed={payload.get('synth_seed')})"
        print(
            f"== gate == uçak {payload.get('aircraft')} ({payload.get('aircraft_id')}) · "
            f"otopilot {autopilot_label} · "
            f"{payload['flights']} uçuş · {payload['workers']} işçi · "
            f"{payload['elapsed_s']} sn"
        )
        for item in payload.get("per_seed", []):
            print(
                f"  tohum {item['seed']}: full {item['full']}/{item['count']} · "
                f"partial {item['partial']} · failure {item['failure']} · "
                f"medyan temas {item['touchdown_speed_kt_median']} kt · "
                f"medyan |hata| {item.get('td_speed_error_abs_median_kt')} kt · "
                f"max G {item['max_g']['max']} · "
                f"sebepler {json.dumps(item['failure_reasons'], ensure_ascii=False)}"
            )
            for failure in item.get("failures", []):
                print(
                    f"    başarısız: {failure['scenario_id']} · {failure['outcome']} · "
                    f"{failure['failure_reasons']} · maxG {failure['max_g']}"
                )
        print(
            f"  TOPLAM: full {payload['full']}/{payload['flights']} "
            f"({100.0 * payload['full_rate']:.1f}%) · eşik {payload['min_full']} · "
            f"medyan |hata| {payload.get('td_speed_error_abs_median_kt')} kt · "
            f"{'GEÇTİ' if payload['passed'] else 'KALDI'}"
        )
    elif mode == "continuity":
        print(
            f"== continuity == tohum {payload['seed']} · {payload['count']} senaryo × "
            f"2 (450 vs 449 kt) · {payload['elapsed_s']} sn"
        )
        print(
            f"  450 kt full {payload['full_450']}/{payload['count']} · "
            f"449 kt full {payload['full_449']}/{payload['count']} · "
            f"fark {payload['diff_count']} (eşik ≤ {payload['max_diff']}) · "
            f"{'GEÇTİ' if payload['passed'] else 'KALDI'}"
        )
        for diff in payload.get("diffs", []):
            print(
                f"    fark: {diff['scenario_id']} · 450={diff['a_450']['outcome']} "
                f"{diff['a_450']['failure_reasons']} · 449={diff['b_449']['outcome']} "
                f"{diff['b_449']['failure_reasons']}"
            )
    elif mode == "symmetry":
        print(
            f"== symmetry == uçak {payload.get('aircraft')} · "
            f"{payload['engine_count']} motor · gaz {payload['throttle_cmd']} · "
            f"{payload['elapsed_s']} sn"
        )
        print(
            f"  itki (lbf): {payload['thrust_lbs']} · göreli fark "
            f"{100.0 * payload['rel_diff']:.4f}% (eşik < {100.0 * payload['max_rel_diff']:.1f}%) · "
            f"{'GEÇTİ' if payload['passed'] else 'KALDI'}"
        )
    elif mode == "static-thrust":
        print(
            f"== static-thrust == uçak {payload.get('aircraft')} · "
            f"{payload['engine_count']} motor · {payload['elapsed_s']} sn"
        )
        print(
            f"  toplam itki {payload['thrust_n'] / 1000.0:.2f} kN / beklenen "
            f"{payload['expected_n'] / 1000.0:.2f} kN · oran {payload['ratio']:.4f} "
            f"(tolerans ±{100.0 * payload['tolerance']:.1f}%) · "
            f"{'GEÇTİ' if payload['passed'] else 'KALDI'}"
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/baseline_gate.py",
        description=(
            "W12 D1 taban kapısı (KAPI 1): 40 uçuşluk taban, 450↔449 kt süreklilik, "
            "motor itki simetrisi ve statik itki ölçümü (gerçek JSBSim)."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=GATE_RUNS_DEFAULTS,
        default="gate",
        help="ölçüm kipi (varsayılan gate; all hepsini sırayla koşar)",
    )
    parser.add_argument(
        "--seeds",
        default=DEFAULT_SEEDS,
        help=f"virgülle ayrılmış tohumlar (varsayılan {DEFAULT_SEEDS})",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"tohum başına senaryo sayısı (varsayılan {DEFAULT_COUNT})",
    )
    parser.add_argument(
        "--min-full",
        type=int,
        default=DEFAULT_MIN_FULL,
        help=f"gate için en az tam başarı sayısı (varsayılan {DEFAULT_MIN_FULL})",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="uçuş işçi süreç sayısı (varsayılan min(max(1, cpu-4), uçuş sayısı))",
    )
    parser.add_argument(
        "--aircraft",
        default=DEFAULT_AIRCRAFT,
        help=(
            "tanım: example (varsayılan; W12 fallback tek motor), "
            "example_two_engine (2×76000 N sözleşme örneği) ya da aile adı "
            "(conventional, tandem, ...)"
        ),
    )
    parser.add_argument(
        "--max-diff",
        type=int,
        default=DEFAULT_MAX_DIFF,
        help=f"continuity için izinli en çok farklı uçuş (varsayılan {DEFAULT_MAX_DIFF})",
    )
    parser.add_argument(
        "--autopilot",
        choices=AUTOPILOT_MODES,
        default=DEFAULT_AUTOPILOT,
        help=(
            "gate/continuity otopilotu: default (DEFAULT_AUTOPILOT_DEF) ya da "
            "synthesized (W12 D2 KAPI 2: synthesize_autopilot(aircraft_def, DEFAULT, "
            "seed=--synth-seed))"
        ),
    )
    parser.add_argument(
        "--synth-seed",
        type=int,
        default=DEFAULT_SYNTH_SEED,
        help=f"--autopilot synthesized için sentez tohumu (varsayılan {DEFAULT_SYNTH_SEED})",
    )
    parser.add_argument(
        "--json",
        default=None,
        help="JSON çıktı yolu (verilmezse <repo>/artifacts/w12_gate1/<mode>.json)",
    )
    return parser


def _run_mode(
    mode: str,
    *,
    seeds: Sequence[int],
    count: int,
    min_full: int,
    workers: int | None,
    aircraft_name: str,
    aircraft_def: dict[str, Any],
    max_diff: int,
    autopilot_def: dict[str, Any] | None = None,
    autopilot_mode: str = DEFAULT_AUTOPILOT,
    synth_seed: int | None = None,
    synthesis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tek ölçüm kipini koşar ve JSON sözlüğünü döndürür."""
    if mode == "gate":
        return run_gate(
            seeds,
            count,
            min_full,
            aircraft_name,
            aircraft_def,
            workers=workers,
            autopilot_def=autopilot_def,
            autopilot_mode=autopilot_mode,
            synth_seed=synth_seed,
            synthesis=synthesis,
        )
    if mode == "continuity":
        return run_continuity(
            int(seeds[0]),
            count,
            aircraft_name,
            aircraft_def,
            workers=workers,
            autopilot_def=autopilot_def,
            max_diff=max_diff,
            autopilot_mode=autopilot_mode,
            synth_seed=synth_seed,
            synthesis=synthesis,
        )
    if mode in ("symmetry", "static-thrust") and aircraft_name == "example":
        # İki motorlu itki ölçütleri (simetri, 2×76000 N statik itki) W12 D1
        # fallback'inden (tek motorlu varsayılan) bağımsızdır: sözleşme örneği
        # iki motorlu tanımla ölçülür.
        aircraft_name = "example_two_engine"
        aircraft_def = aircraft_definition("example_two_engine")
    if mode == "symmetry":
        return run_symmetry(aircraft_name, aircraft_def)
    if mode == "static-thrust":
        return run_static_thrust(aircraft_name, aircraft_def)
    raise ValueError(f"bilinmeyen kip: {mode!r}")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI girişi: 0 geçti, 1 eşik altı, 2 kullanım/bağımlılık hatası."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        seeds = parse_seeds(args.seeds)
    except ValueError as exc:
        parser.error(str(exc))
    if args.count < 1:
        parser.error("--count en az 1 olmalı")
    if args.min_full < 0:
        parser.error("--min-full negatif olamaz")
    if args.max_diff < 0:
        parser.error("--max-diff negatif olamaz")
    if args.workers is not None and args.workers < 1:
        parser.error("--workers en az 1 olmalı")
    if args.synth_seed < 0:
        parser.error("--synth-seed negatif olamaz")
    if args.autopilot == "synthesized" and args.mode in ("symmetry", "static-thrust"):
        print(
            "Hata: --autopilot synthesized yalnız gate, continuity ve all kiplerinde "
            "kullanılır (symmetry/static-thrust otopilot kullanmaz).",
            file=sys.stderr,
        )
        return 2
    try:
        aircraft_def = aircraft_definition(args.aircraft)
    except ValueError as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2

    from runner_jsbsim._lazy import require_jsbsim

    try:
        require_jsbsim()
    except ImportError as exc:
        print(f'Hata: {exc} (pip install -e ".[sim]")', file=sys.stderr)
        return 2

    autopilot_def: dict[str, Any] | None = None
    synthesis: dict[str, Any] | None = None
    synth_seed: int | None = None
    if args.autopilot == "synthesized":
        synth_seed = int(args.synth_seed)
        try:
            autopilot_def, synthesis = synthesized_autopilot(aircraft_def, seed=synth_seed)
        except Exception as exc:  # noqa: BLE001 — sentez hatası kullanım hatası olarak raporlanır
            print(
                f"Hata: otopilot sentezi başarısız: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 2
        print(
            f"otopilot sentezi: method={synthesis.get('method')} ok={synthesis.get('ok')} "
            f"seed={synth_seed} süre={synthesis.get('elapsed_s')} sn"
        )

    started = time.perf_counter()
    mode = args.mode
    try:
        if mode == "all":
            modes: dict[str, Any] = {}
            for name in ("gate", "continuity", "symmetry", "static-thrust"):
                modes[name] = _run_mode(
                    name,
                    seeds=seeds,
                    count=args.count,
                    min_full=args.min_full,
                    workers=args.workers,
                    aircraft_name=args.aircraft,
                    aircraft_def=aircraft_def,
                    max_diff=args.max_diff,
                    autopilot_def=autopilot_def,
                    autopilot_mode=args.autopilot,
                    synth_seed=synth_seed if name in ("gate", "continuity") else None,
                    synthesis=synthesis if name in ("gate", "continuity") else None,
                )
            payload: dict[str, Any] = {
                "mode": "all",
                "aircraft": args.aircraft,
                "aircraft_id": aircraft_def.get("aircraft_id"),
                "autopilot": args.autopilot,
                "synth_seed": synth_seed,
                "seeds": list(seeds),
                "count": args.count,
                "min_full": args.min_full,
                "passed": all(bool(block.get("passed")) for block in modes.values()),
                "modes": modes,
                "elapsed_s": round(time.perf_counter() - started, 2),
                "generated_at": _utc_now(),
            }
            if synthesis is not None:
                payload["synthesis"] = copy.deepcopy(synthesis)
        else:
            payload = _run_mode(
                mode,
                seeds=seeds,
                count=args.count,
                min_full=args.min_full,
                workers=args.workers,
                aircraft_name=args.aircraft,
                aircraft_def=aircraft_def,
                max_diff=args.max_diff,
                autopilot_def=autopilot_def,
                autopilot_mode=args.autopilot,
                synth_seed=synth_seed,
                synthesis=synthesis,
            )
    except ImportError as exc:
        print(f'Hata: {exc} (pip install -e ".[sim]")', file=sys.stderr)
        return 2

    out_path = Path(args.json) if args.json else _default_json_path(mode)
    _write_json(out_path, payload)
    _print_summary(mode, payload)
    print(f"JSON: {out_path}")
    return 0 if payload.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
