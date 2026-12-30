"""Uçuş yasası evrimi (W12.9; W12.10'da tırmanış): tırmanış, yaklaşma ve palye.

Her nesilde önceki neslin ayarlarından türetilen adaylar iki aşamada
gerçek tam görev uçuşuyla sınanır:

1. **Seçim** — ``SELECT_*`` senaryolarında tüm adaylar + mevcut ayar ilk
   gövdede uçar; güvenliği bozmayan en iyi aday seçilir.
2. **Doğrulama** — seçilen aday, seçimde kullanılmayan ``VERIFY_*``
   senaryolarında mevcut ayarla eşli yarışır; yalnız orada da iyiyse kabul
   edilir. Kısa ve küçük havuzda ezberleyen eski parametre aramasının
   (``_PARAM_SEARCH_ENABLED``) hatası böyle önlenir.

Doğrulama bütün gövdelerde uçar (şampiyon + arşivin en iyisi; şampiyon yoksa
taban), her gövde kendi otopilotuyla. W12.9 ayarları taban gövdede de arıyordu:
40 denemenin 21'i, evrimin terk ettiği bu gövdede temas hızına takıldı.
Hız sapması sınırı başlangıç uçağına göredir (``SPEED_RMS_HEADROOM``); böylece
küçük artışlar nesiller boyunca güvenlik sınırına (+%10) birikemez. Puan = eşli yakıt farkı (%) + ``G_WEIGHT`` × iniş G p90 farkı;
küçük iyi. Tüm rastgelelik tohumdan gelir.
"""

from __future__ import annotations

import copy
import math
import random
import statistics
from collections.abc import Callable, Mapping, Sequence
from typing import Any

__all__ = [
    "LANDING_BOUNDS",
    "apply_landing_law",
    "evolve_landing_law",
    "judge_landing",
    "landing_law_of",
    "landing_scenarios",
    "propose_landing_laws",
]

#: Aranan ayarlar: (alt, üst, mutasyon adımı). ``eo_*`` yalnız motor arızasında
#: etkindir. Bantlar 77 ayarlık uçuş duyarlılık taramasından (2 gövde) alındı.
LANDING_BOUNDS: dict[str, tuple[float, float, float]] = {
    "climb_speed_kt": (365.0, 480.0, 15.0),
    "takeoff_vc_cap_kt": (220.0, 340.0, 20.0),
    "p3_speed_margin_kt": (150.0, 320.0, 30.0),
    "p5_speed_margin_kt": (20.0, 120.0, 20.0),
    "p5_flat_agl_hi_ft": (700.0, 1600.0, 100.0),
    "sb_off_kt": (120.0, 240.0, 20.0),
    "speed_cap_max_rad": (0.0, 0.12, 0.02),
    "p4_theta_min_rad": (-0.50, -0.24, 0.05),
    "flare_engage_agl_ft": (160.0, 260.0, 20.0),
    "flare_sink_fps": (5.0, 9.0, 0.5),
    "flare_td_sink_fps": (1.2, 3.0, 0.2),
    "flare_sched_agl_ft": (60.0, 140.0, 10.0),
    "flare_hold_ki": (0.003, 0.007, 0.0005),
    "eo_flare_sink_fps": (6.0, 9.5, 0.4),
    "eo_flare_sched_agl_ft": (40.0, 110.0, 8.0),
    "eo_flare_sched_agl_lo_ft": (5.0, 30.0, 4.0),
}

LANDING_CANDIDATES: int = 12
#: Dönüşümlü iki mutasyon: (ayar sayısı, adım çarpanı) — ince ve geniş.
MUTATIONS: tuple[tuple[int, float], ...] = ((2, 1.0), (4, 1.5))
#: (motor arızalı, diğer) senaryo sayıları.
SELECT_SCENARIOS: tuple[int, int] = (4, 8)
VERIFY_SCENARIOS: tuple[int, int] = (12, 28)
G_WEIGHT: float = 2.0
MIN_GAIN: float = 0.10
MAX_FUEL_COST_PCT: float = 0.10
G_SLACK_SELECT: float = 0.15
G_SLACK_VERIFY: float = 0.05
G_WARN: float = 2.8
TD_ERROR_LIMIT_KT: float = 12.0
#: W12.11: 0.06 → 0.04. Ayar bütün gövdelerle paylaşılır ve verimli gövde sapmaya
#: ~%2-3 ekler; pay ayara harcanırsa gövde onayda sınırı (+%10) aşar.
SPEED_RMS_HEADROOM: float = 0.04
REFERENCE: str = "baslangic"
MISSING_FLIGHTS: str = "eksik_ucus"
INFRA_FAILURE: str = "altyapi_hatasi"

FlyFn = Callable[
    [Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]],
    Mapping[str, Sequence[Mapping[str, Any]]],
]


def landing_law_of(autopilot_def: Mapping[str, Any]) -> dict[str, float]:
    """Otopilot tanımındaki iniş ayarları (eksikler ikiz varsayılanı)."""
    from px4_twin.controller import _EG_DEFAULTS

    block = autopilot_def.get("energy_guidance")
    block = block if isinstance(block, Mapping) else {}
    return {key: float(block.get(key, _EG_DEFAULTS[key])) for key in LANDING_BOUNDS}


def apply_landing_law(
    autopilot_def: Mapping[str, Any], law: Mapping[str, float]
) -> dict[str, Any]:
    """İniş ayarları yazılmış otopilot kopyası (diğer alanlar aynı kalır)."""
    definition = copy.deepcopy(dict(autopilot_def))
    block = definition.get("energy_guidance")
    if not isinstance(block, dict) or block.get("mode") != "w12":
        return definition  # iniş ayarları yalnız w12 modunda okunur
    block.update({key: float(law[key]) for key in LANDING_BOUNDS if key in law})
    return definition


def propose_landing_laws(
    parent: Mapping[str, float],
    previous: Mapping[str, float] | None,
    rng: random.Random,
    count: int = LANDING_CANDIDATES,
) -> list[dict[str, float]]:
    """Mevcut ayarın mutasyonları; son kabul edilen adımın devamı ilk adaydır."""

    def is_off(key: str, value: float) -> bool:
        return value == 0.0 and LANDING_BOUNDS[key][0] > 0.0

    def clamp(key: str, value: float) -> float:
        low, high, _ = LANDING_BOUNDS[key]
        # Mevcut değer bandın dışındaysa (elle verilmiş) bant onu kapsar.
        # 0 = kapalı bir değer değildir: kapalı ayar bandın içinde açılır.
        if not is_off(key, parent[key]):
            low, high = min(low, parent[key]), max(high, parent[key])
        return round(min(high, max(low, value)), 6)

    laws: list[dict[str, float]] = []
    if previous is not None and any(previous[k] != parent[k] for k in LANDING_BOUNDS):
        laws.append(
            {
                key: parent[key]
                if is_off(key, parent[key]) or is_off(key, previous[key])
                else clamp(key, 2.0 * parent[key] - previous[key])
                for key in LANDING_BOUNDS
            }
        )
    keys = list(LANDING_BOUNDS)
    attempts = 0
    while len(laws) < count and attempts < 20 * count:
        n_keys, scale = MUTATIONS[attempts % len(MUTATIONS)]
        attempts += 1
        law = dict(parent)
        for key in rng.sample(keys, n_keys):
            low, _, step = LANDING_BOUNDS[key]
            start = low if is_off(key, parent[key]) else parent[key]
            law[key] = clamp(key, start + rng.gauss(0.0, scale) * step)
        if law != dict(parent) and law not in laws:
            laws.append(law)
    return laws


def landing_scenarios(seed: int, counts: tuple[int, int]) -> list[dict[str, Any]]:
    """Tohumdan (motor arızalı, diğer) sayıda görev senaryosu seçer."""
    from scenarios.mission import gen_mission_scenarios

    n_engine, n_other = counts
    engine: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    for scenario in gen_mission_scenarios(12 * (n_engine + 1) + n_other, seed=int(seed)):
        failure = scenario.get("failure") or {}
        target, limit = (engine, n_engine) if failure.get("type") == "engine" else (other, n_other)
        if len(target) < limit:
            target.append(copy.deepcopy(dict(scenario)))
    return engine + other


def _p90(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _values(rows: Sequence[Mapping[str, Any]], key: str) -> list[float]:
    return [
        float(row[key])
        for row in rows
        if isinstance(row.get(key), (int, float)) and math.isfinite(float(row[key]))
    ]


def _count(rows: Sequence[Mapping[str, Any]], reason: str) -> int:
    return sum(reason in (row.get("failure_reasons") or []) for row in rows)


def judge_landing(
    candidate: Mapping[str, Sequence[Mapping[str, Any]]],
    parent: Mapping[str, Sequence[Mapping[str, Any]]],
    reference: Sequence[Mapping[str, Any]],
    expected: int,
    g_slack: float,
) -> dict[str, Any]:
    """Adayı mevcut ayarla gövde gövde eşli karşılaştırır.

    Güvenlik her gövdede ayrı aranır (bir gövdedeki bozulma diğerinin
    kazancıyla örtülmez); yakıt tüm eşlerden hesaplanır. ``reference``:
    başlangıç uçağının aynı senaryolardaki satırları (hız sapması sınırı).
    """
    from .selection_w12 import row_fuel_per_nm

    reasons: list[str] = []
    deltas: list[float] = []
    g_changes: list[float] = []
    reference_rms = _values(reference, "speed_track_rms_kt")
    if len(reference) != expected:
        reasons.append(f"{REFERENCE}:{MISSING_FLIGHTS}")
    elif any(row.get("infra_failure") for row in reference):
        reasons.append(f"{REFERENCE}:{INFRA_FAILURE}")
    for airframe, base_rows in parent.items():
        base = {str(row["scenario_id"]): row for row in base_rows}
        rows = {str(row["scenario_id"]): row for row in candidate.get(airframe, [])}
        if len(base) != expected or set(rows) != set(base):
            reasons.append(f"{airframe}:{MISSING_FLIGHTS}")
            continue
        if any(row.get("infra_failure") for row in (*rows.values(), *base.values())):
            reasons.append(f"{airframe}:{INFRA_FAILURE}")
            continue
        cand_list = [rows[key] for key in sorted(base)]
        base_list = [base[key] for key in sorted(base)]
        full = [sum(r.get("outcome") == "full_success" for r in x) for x in (cand_list, base_list)]
        if full[0] < full[1]:
            reasons.append(f"{airframe}:tam_basari")
        for reason in ("hard_landing", "crash"):
            if _count(cand_list, reason) > _count(base_list, reason):
                reasons.append(f"{airframe}:{reason}")
        g_cand, g_base = _values(cand_list, "max_g_land"), _values(base_list, "max_g_land")
        if not g_cand or not g_base:
            reasons.append(f"{airframe}:inis_g_yok")
            continue
        change = _p90(g_cand) - _p90(g_base)
        g_changes.append(change)
        if change > g_slack:
            reasons.append(f"{airframe}:inis_g_p90")
        if sum(g > G_WARN for g in g_cand) > sum(g > G_WARN for g in g_base):
            reasons.append(f"{airframe}:inis_g_sinira_yakin")
        td = [[abs(v) for v in _values(x, "td_speed_error_kt")] for x in (cand_list, base_list)]
        if not td[0] or statistics.median(td[0]) > max(
            TD_ERROR_LIMIT_KT, statistics.median(td[1]) if td[1] else 0.0
        ):
            reasons.append(f"{airframe}:temas_hizi")
        rms = [_values(x, "speed_track_rms_kt") for x in (cand_list, base_list)]
        # Mevcut ayar payı zaten aşıyorsa (düşük sürtünmeli gövde) artış yasaktır.
        if (
            not rms[0]
            or not rms[1]
            or not reference_rms
            or statistics.median(rms[0])
            > max(
                (1.0 + SPEED_RMS_HEADROOM) * statistics.median(reference_rms),
                statistics.median(rms[1]),
            )
        ):
            reasons.append(f"{airframe}:hiz_takibi")
        for row, ref in zip(cand_list, base_list, strict=True):
            if row.get("outcome") == ref.get("outcome") == "full_success":
                fuel, ref_fuel = row_fuel_per_nm(row), row_fuel_per_nm(ref)
                if fuel and ref_fuel:
                    deltas.append(100.0 * (fuel / ref_fuel - 1.0))
    if len(deltas) < 2 or not g_changes:
        return {"ok": False, "reasons": reasons or ["olcum_yok"], "score": None}
    fuel_pct = statistics.fmean(deltas)
    half = 1.96 * statistics.stdev(deltas) / math.sqrt(len(deltas))
    g_change = max(g_changes)
    if fuel_pct > MAX_FUEL_COST_PCT:
        reasons.append("yakit_artisi")
    return {
        "ok": not reasons,
        "reasons": reasons,
        "score": fuel_pct + G_WEIGHT * g_change,
        "fuel_pct": fuel_pct,
        "fuel_ci95_pct": [fuel_pct - half, fuel_pct + half],
        "g_p90_change": g_change,
        "pairs": len(deltas),
    }


def evolve_landing_law(
    parent: Mapping[str, float],
    previous: Mapping[str, float] | None,
    airframes: Sequence[tuple[str, Mapping[str, Any], Mapping[str, Any]]],
    reference: tuple[Mapping[str, Any], Mapping[str, Any]],
    *,
    seed: int,
    select_seed: int,
    verify_seed: int,
    fly: FlyFn,
) -> dict[str, Any]:
    """Bir nesillik iniş evrimi; ``law`` kabul edilmezse ``parent`` ile aynıdır.

    Args:
        parent: Mevcut iniş ayarları.
        previous: Bir önceki kabul edilen ayar (yoksa ``None``).
        airframes: ``(ad, aircraft_def, autopilot_def)`` listesi; seçim ilkinde,
            doğrulama hepsinde uçar.
        reference: Başlangıç uçağı ``(aircraft_def, autopilot_def)``.
        seed: Mutasyon tohumu.
        select_seed: Seçim senaryoları tohumu.
        verify_seed: Doğrulama senaryoları tohumu (seçimden ayrık).
        fly: ``(configs, scenarios) -> {candidate_id: rows}`` uçuş işlevi.
    """
    parent = dict(parent)
    proposals = propose_landing_laws(parent, previous, random.Random(seed))
    flights = 0

    def run(
        laws: Mapping[str, Mapping[str, float]],
        frames: Sequence[tuple[str, Mapping[str, Any], Mapping[str, Any]]],
        scenarios: list[dict[str, Any]],
    ) -> tuple[dict[str, dict[str, Sequence[Mapping[str, Any]]]], Sequence[Mapping[str, Any]]]:
        nonlocal flights
        configs = [
            {
                "candidate_id": f"{law_id}|{name}",
                "aircraft_def": aircraft_def,
                "autopilot_def": apply_landing_law(autopilot_def, law),
            }
            for law_id, law in laws.items()
            for name, aircraft_def, autopilot_def in frames
        ]
        configs.append(
            {
                "candidate_id": REFERENCE,
                "aircraft_def": reference[0],
                "autopilot_def": reference[1],
            }
        )
        rows = fly(configs, scenarios)
        flights += sum(len(value) for value in rows.values())
        return {
            law_id: {name: rows.get(f"{law_id}|{name}", []) for name, _, _ in frames}
            for law_id in laws
        }, rows.get(REFERENCE, [])

    select_pool = landing_scenarios(select_seed, SELECT_SCENARIOS)
    laws = {"mevcut": parent, **{f"aday{i}": law for i, law in enumerate(proposals)}}
    results, start_rows = run(laws, airframes[:1], select_pool)
    select = {
        law_id: judge_landing(
            rows, results["mevcut"], start_rows, len(select_pool), G_SLACK_SELECT
        )
        for law_id, rows in results.items()
        if law_id != "mevcut"
    }
    good = [
        (verdict["score"], law_id)
        for law_id, verdict in select.items()
        if verdict["ok"] and verdict["score"] <= -MIN_GAIN
    ]
    budget = (len(laws) + 1) * len(select_pool)
    outcome: dict[str, Any] = {
        "accepted": False,
        "law": parent,
        "select": select,
        "selected": None,
        "verify": None,
        "changes": {},
    }
    if good:
        chosen = min(good)[1]
        verify_pool = landing_scenarios(verify_seed, VERIFY_SCENARIOS)
        pair, start_rows = run(
            {"mevcut": parent, chosen: laws[chosen]}, airframes, verify_pool
        )
        budget += (2 * len(airframes) + 1) * len(verify_pool)
        verdict = judge_landing(
            pair[chosen], pair["mevcut"], start_rows, len(verify_pool), G_SLACK_VERIFY
        )
        accepted = bool(verdict["ok"] and verdict["score"] <= -MIN_GAIN)
        outcome.update(selected=chosen, verify=verdict, accepted=accepted)
        outcome["changes"] = {
            key: [parent[key], laws[chosen][key]]
            for key in LANDING_BOUNDS
            if laws[chosen][key] != parent[key]
        }
        if accepted:
            outcome["law"] = dict(laws[chosen])
    verdicts = [*select.values(), *([outcome["verify"]] if outcome["verify"] else [])]
    outcome["infra_reasons"] = sorted(
        {
            reason
            for verdict in verdicts
            for reason in verdict["reasons"]
            if reason.endswith((MISSING_FLIGHTS, INFRA_FAILURE))
        }
    )
    outcome["flights"] = flights
    outcome["budget"] = budget
    return outcome
