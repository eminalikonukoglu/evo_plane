"""Uçuş yasası evrimi (W12.12): her gövde kendi tırmanış, yaklaşma ve palye ayarını arar.

W12.9–W12.11 bütün gövdelere ortak tek ayarı 12 rastgele mutasyonla arıyordu:
540 adaydan 2'si kabul edildi ve verimli gövdeler kendilerine uymayan ayar
yüzünden inişte eleniyordu. Artık:

1. **Etki ölçümü** — 24 koşuluk dengeli bir tasarım (Plackett–Burman) her ayarın
   yakıta, hız sapmasına, temas hızına ve iniş G'sine etkisini ölçer. Her uçuş
   bütün ayarların etkisini birlikte ölçtüğü için 25 uçuşluk tek bir adayın
   gürültüsünde kaybolan etkiler görünür. Etkiler gövdeler arasında taşınır:
   ölçülmüş etki verilirse bu aşama atlanır.
2. **Adım** — yalnız anlamlı etkisi olan ayarlar, modele göre puanı düşürdükçe
   değiştirilir; öneri uçurulur, iyiyse yeni merkez olur, değilse adım küçülür.
3. **Doğrulama** — bulunan ayar, aramada kullanılmayan ``VERIFY_SCENARIOS``
   senaryoda ``evaluate_safety`` ile başlangıç uçağına karşı sınanır. Güvenli
   değilse ya da güvenli olan mevcut ayardan iyi değilse kabul edilmez.

Sonuç yalnız senaryo tohumlarına bağlıdır; arama rastgele sayı kullanmaz.
"""

from __future__ import annotations

import copy
import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .selection_w12 import evaluate_safety, row_fuel_per_nm

__all__ = [
    "LANDING_BOUNDS",
    "apply_landing_law",
    "evolve_laws",
    "landing_law_of",
    "score_law",
    "search_scenarios",
]

#: Aranan ayarlar: (alt, üst, ince adım). ``eo_*`` yalnız motor arızasında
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

#: Arama havuzunda eşit sayıda bulunan arıza türleri (``None`` = arızasız).
FAILURE_KINDS: tuple[str | None, ...] = ("engine", "sensor_noise", None, "cg_shift", "flap_gear")
SEARCH_SCENARIOS: int = 25
DESIGN_SCENARIOS: int = 15
VERIFY_SCENARIOS: int = 100
SEARCH_ROUNDS: int = 3
#: Tasarımın ve ilk adımın yarıçapı (ayar bandının oranı).
STEP: float = 0.15
#: 24 koşuluk Plackett–Burman tasarımının üreteç satırı (en çok 23 ayar).
_DESIGN_ROW: str = "+++++-+-++--++--+-+----"
#: Ölçülen etki, standart hatasının bu katından küçükse yok sayılır.
EFFECT_T: float = 2.0
#: Bir ayarın değişmesi için modelde gereken en az puan kazancı: işe yaramayan
#: ayar yerinde kalır, yan etkisi de olmaz.
MIN_STEP_GAIN: float = 0.05
#: Doğrulamada en az tam başarı oranı (KAPI 4 şartı) ve en az puan kazancı.
MIN_FULL_RATE: float = 0.97
MIN_GAIN: float = 0.10
#: Puanın yumuşak sınırları, güvenlik sınırlarının (hız sapması +%10, temas hızı
#: 15 kt, iniş 3,0 G) biraz içindedir: arama sınıra dayanan ayarı seçmesin.
SPEED_RMS_SOFT_PCT: float = 7.0
TD_ERROR_SOFT_KT: float = 11.0
G_SOFT: float = 1.9
G_HOT: float = 2.6
FAILURE_COST: float = 25.0
NO_SCORE: float = 1e6
REFERENCE: str = "baslangic"
MISSING_FLIGHTS: str = "eksik_ucus"

Rows = Sequence[Mapping[str, Any]]
FlyFn = Callable[[Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]], Mapping[str, Rows]]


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


def search_scenarios(seed: int, count: int = SEARCH_SCENARIOS) -> list[dict[str, Any]]:
    """Arıza türleri dönüşümlü dizilmiş senaryolar (her önek de dengelidir)."""
    from scenarios.mission import gen_mission_scenarios

    groups: dict[str | None, list[dict[str, Any]]] = {kind: [] for kind in FAILURE_KINDS}
    for scenario in gen_mission_scenarios(12 * count, seed=int(seed)):
        kind = (scenario.get("failure") or {}).get("type")
        groups.setdefault(None if kind == "none" else kind, []).append(dict(scenario))
    rounds = zip(*(groups[kind] for kind in FAILURE_KINDS), strict=False)
    return [scenario for turn in rounds for scenario in turn][:count]


def _by_scenario(rows: Rows) -> dict[str, Mapping[str, Any]]:
    return {str(row["scenario_id"]): row for row in rows if not row.get("infra_failure")}


def _magnitudes(rows: Rows, key: str) -> list[float]:
    return [
        abs(float(row[key]))
        for row in rows
        if isinstance(row.get(key), (int, float)) and math.isfinite(float(row[key]))
    ]


def _measures(rows: Rows, reference: Rows, expected: int) -> np.ndarray | None:
    """Başlangıç uçağına göre [yakıt %, başarısızlık, hız sapması %, temas kt, G, G fazlası].

    G ortalaması kullanılır: 12 uçuşluk p90 tek uçuşa bağlıydı ve gürültüsü
    aranan kazançtan büyüktü. Uçuş eksikse ``None``.
    """
    flown, base = _by_scenario(rows), _by_scenario(reference)
    ids = [key for key in flown if key in base]
    if len(ids) != expected:
        return None
    own, ref = [flown[key] for key in ids], [base[key] for key in ids]
    fuel = [
        100.0 * (mine / other - 1.0)
        for mine, other in zip(map(row_fuel_per_nm, own), map(row_fuel_per_nm, ref), strict=True)
        if mine and other
    ]
    landing_g = _magnitudes(own, "max_g_land")
    speed, ref_speed = _magnitudes(own, "speed_track_rms_kt"), _magnitudes(ref, "speed_track_rms_kt")
    touchdown = _magnitudes(own, "td_speed_error_kt")
    if min(len(fuel), len(landing_g), len(speed), len(ref_speed), len(touchdown)) < expected / 2:
        return None
    return np.array(
        [
            statistics.fmean(fuel),
            sum(row.get("outcome") != "full_success" for row in own) / expected,
            100.0 * (statistics.median(speed) / statistics.median(ref_speed) - 1.0),
            statistics.median(touchdown),
            statistics.fmean(landing_g),
            sum(max(0.0, value - G_HOT) for value in landing_g) / expected,
        ]
    )


def _cost(measures: np.ndarray | None) -> float:
    """Ölçülerin puanı (küçük iyi): yakıt %'si + güvenlik cezaları."""
    if measures is None:
        return NO_SCORE
    fuel, failed, speed, touchdown, landing_g, hot = map(float, measures)
    return (
        fuel
        + FAILURE_COST * max(0.0, failed)
        + 0.6 * max(0.0, speed - SPEED_RMS_SOFT_PCT)
        + 0.3 * max(0.0, touchdown - TD_ERROR_SOFT_KT)
        + 1.5 * max(0.0, landing_g - G_SOFT)
        + 20.0 * max(0.0, hot)
    )


def score_law(rows: Rows, reference: Rows, expected: int) -> float:
    """Ayarın puanı (küçük iyi); eksik uçuşlu ayar ``NO_SCORE`` alır."""
    return _cost(_measures(rows, reference, expected))


def _design() -> np.ndarray:
    """24 × ayar sayısı ±1 matrisi; sütunlar birbirine diktir."""
    row = np.array([1.0 if sign == "+" else -1.0 for sign in _DESIGN_ROW])
    runs = [np.roll(row, shift) for shift in range(len(row))]
    return np.array([*runs, -np.ones(len(row))])[:, : len(LANDING_BOUNDS)]


def _law_effects(points: np.ndarray, measured: np.ndarray) -> np.ndarray:
    """Ayar başına (bandın tamamı için) ölçü değişimi; anlamsız etkiler sıfırdır."""
    design = np.c_[np.ones(len(points)), points]
    effects = np.linalg.lstsq(design, measured, rcond=None)[0]
    residual = measured - design @ effects
    variance = (residual**2).sum(axis=0) / (len(points) - design.shape[1])
    error = np.sqrt(np.outer(np.diag(np.linalg.inv(design.T @ design)), variance))
    return np.where(np.abs(effects) > EFFECT_T * error, effects, 0.0)[1:]


def _improve(center: np.ndarray, measures: np.ndarray, effects: np.ndarray, step: float) -> np.ndarray:
    """Modele göre puanı en çok düşüren ayarları sırayla, ``step`` içinde değiştirir."""
    low, high = np.clip(center - step, 0.0, 1.0), np.clip(center + step, 0.0, 1.0)
    point, cost = center.copy(), _cost(measures)
    while True:
        best = (cost - MIN_STEP_GAIN, None)
        for index in range(len(center)):
            for value in np.linspace(low[index], high[index], 9):
                trial = point.copy()
                trial[index] = value
                trial_cost = _cost(measures + (trial - center) @ effects)
                if trial_cost < best[0]:
                    best = (trial_cost, trial)
        if best[1] is None:
            return point
        cost, point = best


def _encode(law: Mapping[str, float]) -> np.ndarray:
    return np.array(
        [
            min(1.0, max(0.0, (law[key] - low) / (high - low)))
            for key, (low, high, _) in LANDING_BOUNDS.items()
        ]
    )


def _decode(point: Sequence[float]) -> dict[str, float]:
    return {
        key: round(low + float(value) * (high - low), 6)
        for value, (key, (low, high, _)) in zip(point, LANDING_BOUNDS.items(), strict=True)
    }


def _changed(old: np.ndarray, new: np.ndarray) -> dict[str, float]:
    """Yalnız değişen ayarlar: bant dışı ya da kapalı (0) ayar dokunulmadan kalır."""
    law = _decode(new)
    return {key: law[key] for key, a, b in zip(law, old, new, strict=True) if a != b}


@dataclass(frozen=True)
class _Center:
    """Aramanın o anki en iyi ayarı ve uçuştaki ölçüleri."""

    law: dict[str, float]
    measures: np.ndarray


def _verdict(rows: Rows, reference: Rows, expected: int) -> dict[str, Any]:
    safety = evaluate_safety(rows, reference)
    full = sum(row.get("outcome") == "full_success" for row in rows)
    flown = set(_by_scenario(rows))
    complete = len(flown) == expected and flown == set(_by_scenario(reference))
    score = score_law(rows, reference, expected)
    return {
        "ok": bool(
            complete and safety["ok"] and full >= MIN_FULL_RATE * expected and score < NO_SCORE
        ),
        "vetoes": list(safety["vetoes"]) if complete else [MISSING_FLIGHTS],
        "full": full,
        "score": score,
    }


def _fuel_change_pct(rows: Rows, current: Rows) -> float | None:
    """İki ayarın ikisinde de tam başarılı senaryolardaki ortalama yakıt farkı (%)."""
    base = _by_scenario(current)
    changes = []
    for key, row in _by_scenario(rows).items():
        other = base.get(key)
        if other and row.get("outcome") == other.get("outcome") == "full_success":
            fuel, ref_fuel = row_fuel_per_nm(row), row_fuel_per_nm(other)
            if fuel and ref_fuel:
                changes.append(100.0 * (fuel / ref_fuel - 1.0))
    return statistics.fmean(changes) if changes else None


def evolve_laws(
    targets: Sequence[Mapping[str, Any]],
    reference: tuple[Mapping[str, Any], Mapping[str, Any]],
    *,
    search_seed: int,
    verify_seed: int,
    fly: FlyFn,
    effects: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    """Her hedef gövdeye kendi uçuş yasasını arar ve görülmemiş uçuşlarda doğrular.

    Args:
        targets: ``name``, ``aircraft_def``, ``autopilot_def`` (mevcut ayarı taşır)
            ve isteğe bağlı ``starts`` (başka başlangıç ayarları) alanlı hedefler.
        reference: Başlangıç uçağı ``(aircraft_def, autopilot_def)``.
        search_seed: Arama senaryoları tohumu.
        verify_seed: Doğrulama senaryoları tohumu (aramadan ayrık).
        fly: ``(configs, scenarios) -> {candidate_id: rows}`` uçuş işlevi.
        effects: Önceki bir aramanın döndürdüğü etkiler; ``None`` ise ölçülür.

    Returns:
        ``laws`` hedef başına ``accepted``, ``law``, ``changes``, ``search``,
        ``current``, ``verify`` ve ``fuel_pct`` (mevcut ayara göre); ayrıca
        ``effects``, ``flights``, ``budget`` ve ``infra_reasons``.
    """
    from scenarios.mission import gen_mission_scenarios

    flights = budget = 0
    frames = {str(target["name"]): target for target in targets}

    def run(
        laws: Mapping[str, Sequence[Mapping[str, float]]],
        scenarios: Sequence[Mapping[str, Any]],
        *,
        with_reference: bool = False,
    ) -> tuple[dict[str, list[Rows]], Rows]:
        nonlocal flights, budget
        configs = [
            {
                "candidate_id": f"{name}|{index}",
                "aircraft_def": frames[name]["aircraft_def"],
                "autopilot_def": apply_landing_law(frames[name]["autopilot_def"], law),
            }
            for name, group in laws.items()
            for index, law in enumerate(group)
        ]
        if with_reference:
            configs.append(
                {
                    "candidate_id": REFERENCE,
                    "aircraft_def": reference[0],
                    "autopilot_def": reference[1],
                }
            )
        rows = fly(configs, scenarios)
        flights += sum(len(value) for value in rows.values())
        budget += len(configs) * len(scenarios)
        return {
            name: [rows.get(f"{name}|{index}", []) for index in range(len(group))]
            for name, group in laws.items()
        }, rows.get(REFERENCE, [])

    pool = search_scenarios(search_seed)
    current = {name: landing_law_of(target["autopilot_def"]) for name, target in frames.items()}
    starts: dict[str, list[dict[str, float]]] = {}
    for name, target in frames.items():
        starts[name] = [current[name]]
        for law in target.get("starts") or ():
            if law not in starts[name]:
                starts[name].append(dict(law))
    rows, start_rows = run(starts, pool, with_reference=True)
    centers: dict[str, _Center] = {}
    for name, group in starts.items():
        flown = [_measures(item, start_rows, len(pool)) for item in rows[name]]
        index = min(range(len(group)), key=lambda i: _cost(flown[i]))
        if flown[index] is not None:
            centers[name] = _Center(group[index], flown[index])
    current_score = {name: score_law(rows[name][0], start_rows, len(pool)) for name in frames}

    if effects is None and centers:
        # Etkiler ilk hedefte ölçülür; öteki hedefler aynı yasanın yakın gövdeleridir.
        name, center = next(iter(centers.items()))
        middle = np.clip(_encode(center.law), STEP, 1.0 - STEP)
        points = middle + STEP * _design()
        part = pool[:DESIGN_SCENARIOS]
        rows, _ = run({name: [_decode(point) for point in points]}, part)
        measured = [_measures(item, start_rows, len(part)) for item in rows[name]]
        if all(item is not None for item in measured):
            effects = _law_effects(points, np.array(measured))

    steps = dict.fromkeys(centers, STEP)
    for _ in range(SEARCH_ROUNDS if effects is not None else 0):
        proposals = {}
        for name, center in centers.items():
            point = _encode(center.law)
            moved = _improve(point, center.measures, np.asarray(effects), steps[name])
            if not np.allclose(moved, point):
                proposals[name] = [{**center.law, **_changed(point, moved)}]
        if not proposals:
            break
        rows, _ = run(proposals, pool)
        for name, (law,) in proposals.items():
            measures = _measures(rows[name][0], start_rows, len(pool))
            if _cost(measures) < _cost(centers[name].measures):
                centers[name] = _Center(law, measures)
            else:
                steps[name] /= 2.0

    best = {
        name: (_cost(centers[name].measures), centers[name].law)
        if name in centers
        else (NO_SCORE, current[name])
        for name in frames
    }
    verify_pool = gen_mission_scenarios(VERIFY_SCENARIOS, seed=int(verify_seed))
    rows, start_rows = run(
        {name: [current[name], best[name][1]] for name in frames}, verify_pool, with_reference=True
    )
    results: dict[str, Any] = {}
    infra: set[str] = set()
    for name in frames:
        old_rows, new_rows = rows[name]
        old = _verdict(old_rows, start_rows, len(verify_pool))
        new = _verdict(new_rows, start_rows, len(verify_pool))
        # Uçuşu eksik ayar kıyaslanamaz: mevcut ayar korunur, hata yazılır.
        comparable = MISSING_FLIGHTS not in (*old["vetoes"], *new["vetoes"])
        if not comparable:
            infra.add(f"{name}:{MISSING_FLIGHTS}")
        law = best[name][1]
        changed = law != current[name]
        better = not old["ok"] or (
            new["full"] >= old["full"] and new["score"] <= old["score"] - MIN_GAIN
        )
        accepted = bool(changed and comparable and new["ok"] and better)
        results[name] = {
            "accepted": accepted,
            "law": dict(law if accepted else current[name]),
            "changes": {
                key: [current[name][key], law[key]]
                for key in LANDING_BOUNDS
                if law[key] != current[name][key]
            },
            "search": {"current": current_score[name], "best": best[name][0]},
            "current": old,
            "verify": new,
            "fuel_pct": _fuel_change_pct(new_rows, old_rows),
        }
    if flights < budget and not infra:
        infra.add(f"arama:{MISSING_FLIGHTS}")
    return {
        "laws": results,
        "effects": None if effects is None else np.asarray(effects).tolist(),
        "flights": flights,
        "budget": budget,
        "infra_reasons": sorted(infra),
    }
