"""W12.6 — otopilot yakıt/güvenlik doğrulama aracı (KAPI 4 kabul aracı DEĞİL).

**Dürüst not:** Bu betik KAPI 4 kabul aracı ``scripts/w12_acceptance.py``
DEĞİLDİR; sentez öncesi/hızlı geliştirme doğrulamasıdır (40 uçuşluk ara kapı +
yakıt havuzu). KAPI 4 kararı yalnız ``scripts/w12_acceptance.py`` son denetim
havuzuyla (seed 9000–9099) verir. Bu betiğin JSON çıktısı da bunu açıkça
belirtir (``is_kapi4_acceptance: false``, ``disclaimer``).

Amaç: taban gövde (``default_aircraft_definition().to_dict()``) üzerinde
``DEFAULT_AUTOPILOT_DEF`` ile sentezlenmiş otopilotları (varsayılan tohumlar
1040–1044) aynı senaryo havuzlarında DEFAULT otopilota karşı tek komutta,
tekrarlanabilir biçimde kıyaslamak:

1. **Ara kapı (güvenlik):** her sentezli AP için ``--gate-seeds`` (varsayılan
   44,145) × ``--count`` (varsayılan 20) = 40 uçuş, ``baseline_gate.run_flights``
   ile; her AP ``full >= --min-full`` (varsayılan 38) sağlamalı.
2. **Yakıt kıyası:** ``--fuel-seeds`` (varsayılan 44,145) × ``--fuel-count``
   (varsayılan 20) aynı senaryolarda DEFAULT AP ve her sentezli AP için: full
   sayısı, ham ``fuel_per_nm_kg`` medyanı, W12.5 sabit-rota yakıtı
   ``orchestrator.selection_w12.row_fuel_per_nm`` medyanı, DEFAULT'a göre
   rel % fark, medyan ``|td_speed_error_kt|``, ``max_g_land`` medyanı/p90
   (2. en büyük)/maksimumu.
3. **Kurallar (varsayılan):** her AP için (a) ara kapı ``full >= min_full``,
   (b) sabit-rota yakıt rel farkı ``<= --fuel-max-rel`` (varsayılan −0,02 =
   %−2,0; negatif = AP daha az yakıt; parametre negatif olmalı — en azından
   < %0), (c) yakıt havuzunda ``AP full_rate >= DEFAULT full_rate``. Üst düzey
   ``passed`` = kayıt listesi boş değil + tüm AP'ler üç kuralı da sağlıyor;
   aksi hâlde Türkçe ``reasons`` listesi doldurulur. Çıkış kodu: 0 geçti,
   1 kaldı, 2 kullanım hatası.

Akış (her tohum için seri):

1. ``--reuse-dir`` verilmediyse ``synthesize_autopilot(base_def,
   DEFAULT_AUTOPILOT_DEF, seed=S)`` (A2; imza ``(aircraft_def, base_autopilot,
   *, weights=None, seed=0, flight_workers=None, flight_fn=None)``; iç paralel
   ``flight_workers`` varsayılanı A2'de; sentez ~5–8 dk) çağrılır. Başarılı
   sentezin ``autopilot_def``'i ``<json dizini>/autopilots/seed_<S>.json``
   altına kaydedilir; sonraki koşu ``--reuse-dir`` ile sentezi atlar. Reuse
   okuması ``w12_2_autopilot_gate.load_reused_autopilot`` ile yapılır
   (``seed_<S>.json`` / ``{"autopilot_def": ...}`` / kapı JSON'u; ör.
   ``--reuse-dir artifacts/w12_2_ap_gate/autopilots`` ya da
   ``--reuse-dir artifacts/w12_2_ap_gate``).
2. DEFAULT AP yakıt havuzu (başarısızsa erken durulur; sentez boşa gitmez),
   ardından her AP için ara kapı + yakıt havuzu koşulur. Gate ve yakıt
   havuzları birebir aynıysa (tohum listeleri ve sayıları eşit) AP'nin yakıt
   özeti gate uçuş satırlarından türetilir (``fuel.source="reused_gate"``),
   yeniden uçuş koşulmaz; değilse ayrı yakıt havuzu koşulur.

JSON şeması ``w12_6_ap_validation/1``; varsayılan yol
``artifacts/w12_6_ap_validation/ap_validation.json``.

Örnek (gerçek sentez + uçuşlar)::

    python scripts/w12_6_ap_validation.py --seeds 1040,1041,1042,1043,1044 \\
        --gate-seeds 44,145 --count 20 --min-full 38 \\
        --fuel-seeds 44,145 --fuel-count 20 --fuel-max-rel -0.02 \\
        --json artifacts/w12_6_ap_validation/ap_validation.json

Sentezi tekrarlamadan (W12.2 kapı çıktısındaki AP'lerle)::

    python scripts/w12_6_ap_validation.py \\
        --reuse-dir artifacts/w12_2_ap_gate/autopilots \\
        --fuel-seeds 44 --json artifacts/w12_6_ap_validation/ap_validation.json

Ağır bağımlılıklar (``px4_twin.synthesis``, ``baseline_gate``, ``runner_jsbsim``,
``scenarios.mission``, ``orchestrator.workers``, ``orchestrator.selection_w12``)
yalnız ``main``/varsayılan çağrı yollarında tembel içe aktarılır; ``--help`` ve
saf fonksiyonlar hızlıdır. Test enjeksiyonu için ``main`` ``synthesize_fn``,
``run_flights_fn``, ``scenarios_fn``, ``aircraft_definition_fn``,
``base_autopilot_fn`` ve ``default_workers_fn`` parametrelerini kabul eder
(gerçek sentez/uçuş yok).
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR: Path = Path(__file__).resolve().parent
REPO_ROOT: Path = SCRIPT_DIR.parent
for _path in (str(SCRIPT_DIR), str(REPO_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

__all__ = [
    "DEFAULT_AIRCRAFT",
    "DEFAULT_COUNT",
    "DEFAULT_FUEL_COUNT",
    "DEFAULT_FUEL_MAX_REL",
    "DEFAULT_FUEL_SEEDS",
    "DEFAULT_GATE_SEEDS",
    "DEFAULT_JSON_RELPATH",
    "DEFAULT_MIN_FULL",
    "DEFAULT_SEEDS",
    "DISCLAIMER",
    "VALIDATION_SCHEMA",
    "compose_validation_payload",
    "compose_validation_record",
    "default_workers_resolved",
    "evaluate_autopilot_checks",
    "evaluate_fuel_comparison",
    "evaluate_overall_validation",
    "format_report_lines",
    "loop_structure_label",
    "loop_structure_of",
    "main",
    "structure_brief",
    "summarize_fuel_rows",
]

VALIDATION_SCHEMA: str = "w12_6_ap_validation/1"
DEFAULT_SEEDS: str = "1040,1041,1042,1043,1044"
DEFAULT_GATE_SEEDS: str = "44,145"
DEFAULT_COUNT: int = 20
DEFAULT_MIN_FULL: int = 38
DEFAULT_FUEL_SEEDS: str = "44,145"
DEFAULT_FUEL_COUNT: int = 20
DEFAULT_FUEL_MAX_REL: float = -0.02
DEFAULT_AIRCRAFT: str = "example"
DEFAULT_FALLBACK_WORKERS: int = 12
DEFAULT_JSON_RELPATH: str = "artifacts/w12_6_ap_validation/ap_validation.json"
DEFAULT_JSON_PATH: Path = REPO_ROOT / DEFAULT_JSON_RELPATH
DEFAULT_REFERENCE_REASON: str = (
    "DEFAULT yakıt havuzu geçerli uçuş/yakıt ölçümü üretmedi; yakıt kıyası yapılamaz"
)
DISCLAIMER: str = (
    "Bu betik KAPI 4 kabul aracı (scripts/w12_acceptance.py) DEĞİLDİR; "
    "sentez öncesi/hızlı geliştirme doğrulamasıdır (ara kapı + yakıt havuzu)."
)
FLIGHT_SUMMARY_VERSION: str = "1.4.0"
DEFAULT_SCORE_VERSION: str = "w12-v2"
_EPS: float = 1e-9


# --------------------------------------------------------------------------- yardımcılar


def _utc_now() -> str:
    """ISO-8601 UTC zaman damgası (saniye duyarlı)."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _finite(value: Any) -> float | None:
    """Sonlu sayı (bool hariç) ise float, değilse ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _nonneg(value: Any) -> float | None:
    """Sonlu ve ≥ 0 sayı ise float, değilse ``None``."""
    number = _finite(value)
    if number is None or number < 0.0:
        return None
    return number


def _median(values: Sequence[float]) -> float | None:
    """Sayı dizisinin medyanı; boşsa ``None``."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _p90_second_highest(values: Sequence[float]) -> float | None:
    """Geçerli (≥ 0, sonlu) değerlerin 2. en büyüğü (W10 ``second_highest``)."""
    valid = sorted((float(v) for v in values), reverse=True)
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]
    return valid[1]


def _raw_fuel_per_nm(row: Mapping[str, Any]) -> float | None:
    """Ham mil başına yakıt (kg/nm): ``fuel_per_nm_kg``; yoksa ``fuel_used_kg/distance_nm``."""
    direct = _nonneg(row.get("fuel_per_nm_kg"))
    if direct is not None:
        return direct
    used = _nonneg(row.get("fuel_used_kg"))
    distance = _finite(row.get("distance_nm"))
    if used is not None and distance is not None and distance > 0.0:
        return used / distance
    return None


def _relative_delta(candidate: float | None, reference: float | None) -> float | None:
    """Göreli fark ``(aday − referans) / referans``; geçersizse ``None``."""
    if candidate is None or reference is None or reference <= 0.0:
        return None
    return (candidate - reference) / reference


def _fmt(value: Any, spec: str) -> str:
    """Sayıyı ``spec`` ile biçimlendirir; ``None``/geçersiz → ``—``."""
    number = _finite(value)
    return "—" if number is None else format(number, spec)


def _empty_fuel_summary() -> dict[str, Any]:
    """Boş yakıt havuzu özeti (sıfır uçuş; tüm medyanlar ``None``)."""
    return {
        "flights": 0,
        "n_infra_excluded": 0,
        "full": 0,
        "partial": 0,
        "failure": 0,
        "full_rate": 0.0,
        "crash_count": 0,
        "hard_landing_count": 0,
        "fuel_per_nm_kg_median": None,
        "fuel_per_nm_kg_n": 0,
        "route_fuel_per_nm_kg_median": None,
        "route_fuel_per_nm_kg_n": 0,
        "td_speed_error_abs_median_kt": None,
        "td_speed_error_kt_n": 0,
        "max_g_land_median": None,
        "max_g_land_p90": None,
        "max_g_land_max": None,
        "max_g_land_n": 0,
    }


def _default_reference_ok(block: Mapping[str, Any] | None) -> bool:
    """DEFAULT yakıt bloğu kıyas için geçerli mi (uçuş, yakıt medyanı, full oranı)?"""
    if not isinstance(block, Mapping):
        return False
    flights = _finite(block.get("flights"))
    return bool(
        flights is not None
        and flights > 0
        and _finite(block.get("route_fuel_per_nm_kg_median")) is not None
        and _finite(block.get("full_rate")) is not None
    )


# --------------------------------------------------------------------------- yakıt özeti (saf)


def summarize_fuel_rows(summaries: Sequence[Any]) -> dict[str, Any]:
    """Yakıt havuzu uçuş özetlerini istatistik bloğuna çevirir (saf).

    ``infra_failure: True`` ve sözlük olmayan satırlar dışarıda kalır
    (``n_infra_excluded``); geçerli satırlarda ``outcome`` sayıları
    (``full``/``partial``/``failure``), ``full_rate``, kaza/sert iniş sayıları,
    ham ``fuel_per_nm_kg`` medyanı (yoksa ``fuel_used_kg / distance_nm``),
    sabit-rota öncelikli ``row_fuel_per_nm`` medyanı
    (``orchestrator.selection_w12``), medyan ``|td_speed_error_kt|`` ve
    ``max_g_land`` için medyan / p90 (2. en büyük) / maksimum raporlanır.
    """
    from orchestrator.selection_w12 import row_fuel_per_nm

    n_infra = 0
    valid: list[Mapping[str, Any]] = []
    for row in summaries or []:
        if not isinstance(row, Mapping):
            continue
        if row.get("infra_failure"):
            n_infra += 1
            continue
        valid.append(row)
    full = 0
    partial = 0
    failure = 0
    crash = 0
    hard_landing = 0
    raw_values: list[float] = []
    route_values: list[float] = []
    td_values: list[float] = []
    land_values: list[float] = []
    for row in valid:
        outcome = str(row.get("outcome") or "").strip().lower()
        if outcome == "full_success":
            full += 1
        elif outcome == "partial_success":
            partial += 1
        else:
            failure += 1
        raw_reasons = row.get("failure_reasons")
        reasons = (
            [str(reason) for reason in raw_reasons]
            if isinstance(raw_reasons, (list, tuple))
            else []
        )
        if "crash" in reasons or row.get("crash_cause"):
            crash += 1
        if "hard_landing" in reasons:
            hard_landing += 1
        raw_fuel = _raw_fuel_per_nm(row)
        if raw_fuel is not None:
            raw_values.append(raw_fuel)
        route_fuel = _nonneg(row_fuel_per_nm(row))
        if route_fuel is not None:
            route_values.append(route_fuel)
        td_error = _finite(row.get("td_speed_error_kt"))
        if td_error is not None:
            td_values.append(abs(td_error))
        max_g_land = _nonneg(row.get("max_g_land"))
        if max_g_land is not None:
            land_values.append(max_g_land)
    total = len(valid)
    return {
        "flights": total,
        "n_infra_excluded": n_infra,
        "full": full,
        "partial": partial,
        "failure": failure,
        "full_rate": round(full / total, 6) if total else 0.0,
        "crash_count": crash,
        "hard_landing_count": hard_landing,
        "fuel_per_nm_kg_median": _median(raw_values),
        "fuel_per_nm_kg_n": len(raw_values),
        "route_fuel_per_nm_kg_median": _median(route_values),
        "route_fuel_per_nm_kg_n": len(route_values),
        "td_speed_error_abs_median_kt": _median(td_values),
        "td_speed_error_kt_n": len(td_values),
        "max_g_land_median": _median(land_values),
        "max_g_land_p90": _p90_second_highest(land_values),
        "max_g_land_max": max(land_values) if land_values else None,
        "max_g_land_n": len(land_values),
    }


def evaluate_fuel_comparison(
    default_block: Mapping[str, Any] | None,
    ap_block: Mapping[str, Any] | None,
    *,
    max_rel: float = DEFAULT_FUEL_MAX_REL,
    require_full_rate_ge_default: bool = True,
) -> dict[str, Any]:
    """AP yakıt havuzu özetini DEFAULT ile kıyaslar (saf).

    Birincil ölçüt ``row_fuel_per_nm`` medyanıdır (W12.5 sabit-rota yakıtı
    öncelikli; ``fuel_route_kg`` yoksa ham yakıta düşer). ``fuel_rel =
    (AP − DEFAULT) / DEFAULT``; negatif = AP daha az yakıt. Ham
    ``fuel_per_nm_kg`` medyanı bilgi amaçlı ``raw_fuel_rel`` olarak raporlanır.
    ``fuel_target_met = fuel_rel <= max_rel``; ``full_rate_met = AP full_rate
    >= DEFAULT full_rate`` (``require_full_rate_ge_default`` açıkken).
    """
    default = default_block if isinstance(default_block, Mapping) else {}
    ap = ap_block if isinstance(ap_block, Mapping) else {}
    default_route = _nonneg(default.get("route_fuel_per_nm_kg_median"))
    ap_route = _nonneg(ap.get("route_fuel_per_nm_kg_median"))
    default_raw = _nonneg(default.get("fuel_per_nm_kg_median"))
    ap_raw = _nonneg(ap.get("fuel_per_nm_kg_median"))
    route_rel = _relative_delta(ap_route, default_route)
    raw_rel = _relative_delta(ap_raw, default_raw)
    default_flights = int(_finite(default.get("flights")) or 0)
    ap_flights = int(_finite(ap.get("flights")) or 0)
    default_full = int(_finite(default.get("full")) or 0)
    ap_full = int(_finite(ap.get("full")) or 0)
    default_full_rate = _finite(default.get("full_rate"))
    ap_full_rate = _finite(ap.get("full_rate"))
    fuel_ok = bool(
        ap_flights > 0
        and route_rel is not None
        and route_rel <= float(max_rel) + _EPS
    )
    if require_full_rate_ge_default:
        full_rate_ok = bool(
            ap_flights > 0
            and default_flights > 0
            and default_full_rate is not None
            and ap_full_rate is not None
            and ap_full_rate + _EPS >= default_full_rate
        )
    else:
        full_rate_ok = True
    return {
        "metric": "row_fuel_per_nm_median",
        "max_rel": float(max_rel),
        "route_fuel_rel": route_rel,
        "route_fuel_rel_pct": (
            None if route_rel is None else round(100.0 * route_rel, 4)
        ),
        "raw_fuel_rel": raw_rel,
        "raw_fuel_rel_pct": (None if raw_rel is None else round(100.0 * raw_rel, 4)),
        "default_route_fuel_per_nm_kg_median": default_route,
        "ap_route_fuel_per_nm_kg_median": ap_route,
        "default_raw_fuel_per_nm_kg_median": default_raw,
        "ap_raw_fuel_per_nm_kg_median": ap_raw,
        "default_full": default_full,
        "default_flights": default_flights,
        "default_full_rate": default_full_rate,
        "ap_full": ap_full,
        "ap_flights": ap_flights,
        "ap_full_rate": ap_full_rate,
        "fuel_target_met": bool(fuel_ok),
        "full_rate_met": bool(full_rate_ok),
        "passed": bool(fuel_ok and full_rate_ok),
    }


# --------------------------------------------------------------------------- yapı özeti (saf)

_LOOP_KEYS: tuple[str, ...] = (
    "pitch_vertical",
    "pitch_rate",
    "flare",
    "speed",
    "low_alt_guard",
)


def loop_structure_of(
    synthesis: Mapping[str, Any] | None, autopilot_def: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """``loop_structure`` bloğunu ``autopilot_def``'ten (yoksa sentezden) çıkarır."""
    for source in (autopilot_def, synthesis):
        if not isinstance(source, Mapping):
            continue
        direct = source.get("loop_structure")
        if isinstance(direct, Mapping) and direct:
            return copy.deepcopy(dict(direct))
        stage1 = source.get("stage1")
        if isinstance(stage1, Mapping):
            block = stage1.get("loop_structure")
            if isinstance(block, Mapping) and block:
                return copy.deepcopy(dict(block))
    return None


def loop_structure_label(loop_structure: Mapping[str, Any] | None) -> str:
    """Kısa ``loop_structure`` etiketi: ``direct/p/sink_pi/pi[+guard]``; boşsa ``—``."""
    if not isinstance(loop_structure, Mapping) or not loop_structure:
        return "—"
    label = (
        f"{loop_structure.get('pitch_vertical', 'direct')}/"
        f"{loop_structure.get('pitch_rate', 'p')}/"
        f"{loop_structure.get('flare', 'sink_pi')}/"
        f"{loop_structure.get('speed', 'pi')}"
    )
    if loop_structure.get("low_alt_guard"):
        label += "+guard"
    extras = sorted(str(key) for key in loop_structure if key not in _LOOP_KEYS)
    if extras:
        label += "+" + "+".join(f"{key}={loop_structure[key]}" for key in extras)
    return label


def structure_brief(
    synthesis: Mapping[str, Any] | None, autopilot_def: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Sentez/yapı özeti: ``loop_structure``, etiket, yöntem, uçuş çağrısı (saf)."""
    synth = synthesis if isinstance(synthesis, Mapping) else {}
    stage1 = synth.get("stage1") if isinstance(synth.get("stage1"), Mapping) else {}
    loop = loop_structure_of(synth, autopilot_def)
    loop_id = stage1.get("loop_structure_id")
    if not isinstance(loop_id, str) or not loop_id:
        search = stage1.get("loop_search")
        selected = search.get("selected") if isinstance(search, Mapping) else None
        loop_id = selected if isinstance(selected, str) and selected else None
    tuning_pool = stage1.get("tuning_pool")
    return {
        "ok": bool(synth.get("ok") is True),
        "method": synth.get("method"),
        "loop_structure": loop,
        "loop_structure_id": loop_id,
        "loop_structure_label": loop_structure_label(loop),
        "flight_calls": _finite(stage1.get("flight_calls")),
        "full_successes": _finite(stage1.get("full_successes")),
        "tuning_pool_size": (
            _finite(tuning_pool.get("size")) if isinstance(tuning_pool, Mapping) else None
        ),
        "source": synth.get("source"),
    }


# --------------------------------------------------------------------------- AP kaydı (saf)


def evaluate_autopilot_checks(
    record: Mapping[str, Any],
    *,
    min_full: int,
    fuel_max_rel: float,
    require_full_rate_ge_default: bool = True,
) -> dict[str, Any]:
    """Bir AP kaydının üç kuralını değerlendirir (saf).

    Kurallar: (1) ara kapı ``full >= min_full`` (gate hatasız, uçuş > 0),
    (2) yakıt ``route_fuel_rel <= fuel_max_rel``, (3) yakıt havuzu
    ``AP full_rate >= DEFAULT full_rate`` (``require_full_rate_ge_default``
    açıkken). ``failures`` Türkçe gerekçe satırlarıdır.
    """
    seed = record.get("seed", "?")
    gate = record.get("gate") if isinstance(record.get("gate"), Mapping) else {}
    fuel = record.get("fuel") if isinstance(record.get("fuel"), Mapping) else {}
    vs_default = (
        fuel.get("vs_default") if isinstance(fuel.get("vs_default"), Mapping) else {}
    )
    synth_brief = (
        record.get("synthesis") if isinstance(record.get("synthesis"), Mapping) else {}
    )
    error = record.get("error")
    ap_missing = "autopilot_def" in record and not (
        isinstance(record.get("autopilot_def"), Mapping) and record.get("autopilot_def")
    )
    if error or ap_missing or (synth_brief.get("ok") is False and not gate.get("flights")):
        detail = error or ("autopilot_def yok" if ap_missing else "sentez başarısız")
        return {
            "gate_passed": False,
            "fuel_passed": False,
            "full_rate_passed": False,
            "passed": False,
            "failures": [f"seed {seed}: sentez/yükleme başarısız ({detail})"],
        }
    failures: list[str] = []
    gate_flights = int(_finite(gate.get("flights")) or 0)
    gate_full = int(_finite(gate.get("full")) or 0)
    gate_error = gate.get("error")
    gate_ok = bool(not gate_error and gate_flights > 0 and gate_full >= int(min_full))
    if not gate_ok:
        if gate_error:
            failures.append(f"seed {seed}: ara kapı koşulamadı ({gate_error})")
        else:
            failures.append(
                f"seed {seed}: ara kapı {gate_full}/{gate_flights} < eşik "
                f"{int(min_full)} tam başarı"
            )
    fuel_flights = int(_finite(fuel.get("flights")) or 0)
    fuel_error = fuel.get("error")
    route_rel = _finite(vs_default.get("route_fuel_rel"))
    fuel_ok = bool(
        not fuel_error
        and fuel_flights > 0
        and route_rel is not None
        and route_rel <= float(fuel_max_rel) + _EPS
    )
    if not fuel_ok:
        if fuel_error:
            failures.append(f"seed {seed}: yakıt havuzu koşulamadı ({fuel_error})")
        elif fuel_flights <= 0:
            failures.append(f"seed {seed}: yakıt havuzunda geçerli uçuş yok")
        elif route_rel is None:
            failures.append(
                f"seed {seed}: yakıt rel farkı hesaplanamadı "
                "(DEFAULT/AP sabit rota yakıt medyanı yok)"
            )
        else:
            failures.append(
                f"seed {seed}: yakıt rel {100.0 * route_rel:+.2f}% > hedef "
                f"{100.0 * float(fuel_max_rel):+.2f}% (DEFAULT "
                f"{_fmt(vs_default.get('default_route_fuel_per_nm_kg_median'), '.4f')} → AP "
                f"{_fmt(vs_default.get('ap_route_fuel_per_nm_kg_median'), '.4f')} kg/nm)"
            )
    if require_full_rate_ge_default:
        default_rate = _finite(vs_default.get("default_full_rate"))
        ap_rate = _finite(vs_default.get("ap_full_rate"))
        full_rate_ok = bool(
            not fuel_error
            and fuel_flights > 0
            and default_rate is not None
            and ap_rate is not None
            and ap_rate + _EPS >= default_rate
        )
        if not full_rate_ok and not fuel_error and fuel_flights > 0:
            if default_rate is None or ap_rate is None:
                failures.append(
                    f"seed {seed}: full oranı karşılaştırılamadı "
                    "(DEFAULT/AP full oranı yok)"
                )
            else:
                failures.append(
                    f"seed {seed}: yakıt havuzu full oranı {ap_rate:.4f} < DEFAULT "
                    f"{default_rate:.4f} (AP {vs_default.get('ap_full', '?')}/"
                    f"{vs_default.get('ap_flights', '?')} vs DEFAULT "
                    f"{vs_default.get('default_full', '?')}/"
                    f"{vs_default.get('default_flights', '?')})"
                )
    else:
        full_rate_ok = True
    return {
        "gate_passed": bool(gate_ok),
        "fuel_passed": bool(fuel_ok),
        "full_rate_passed": bool(full_rate_ok),
        "passed": bool(gate_ok and fuel_ok and full_rate_ok),
        "failures": failures,
    }


def compose_validation_record(
    *,
    seed: int,
    synthesis: Mapping[str, Any],
    structure: Mapping[str, Any] | None,
    autopilot_def: Mapping[str, Any] | None,
    gate_block: Mapping[str, Any] | None,
    fuel_summary: Mapping[str, Any] | None,
    fuel_vs_default: Mapping[str, Any] | None,
    fuel_source: str | None = None,
    fuel_pool: Mapping[str, Any] | None = None,
    fuel_error: str | None = None,
    elapsed_s: float = 0.0,
    error: str | None = None,
    min_full: int = DEFAULT_MIN_FULL,
    fuel_max_rel: float = DEFAULT_FUEL_MAX_REL,
    require_full_rate_ge_default: bool = True,
) -> dict[str, Any]:
    """Tek AP'nin doğrulama kaydını üretir (saf): sentez başarısızsa boş gate/fuel."""
    import w12_2_autopilot_gate as gate_api

    synth_ok = bool(
        isinstance(synthesis, Mapping)
        and synthesis.get("ok") is True
        and isinstance(autopilot_def, Mapping)
        and autopilot_def
        and not error
    )
    brief: dict[str, Any] = (
        copy.deepcopy(dict(synthesis))
        if isinstance(synthesis, Mapping)
        else {"ok": False, "method": None, "reasons": []}
    )
    brief.setdefault("seed", int(seed))
    if not synth_ok:
        brief["ok"] = False
        known = [str(item) for item in (brief.get("reasons") or [])]
        if error and error not in known:
            brief.setdefault("reasons", []).append(str(error))
    if isinstance(gate_block, Mapping) and gate_block and synth_ok:
        gate = copy.deepcopy(dict(gate_block))
    else:
        gate = gate_api.aggregate_autopilot_gate([], min_full=int(min_full))
        gate["passed"] = False
        if not synth_ok:
            gate["error"] = gate.get("error") or "sentez başarısız / autopilot_def yok"
    if isinstance(fuel_summary, Mapping):
        fuel: dict[str, Any] = copy.deepcopy(dict(fuel_summary))
        fuel["vs_default"] = (
            copy.deepcopy(dict(fuel_vs_default))
            if isinstance(fuel_vs_default, Mapping)
            else None
        )
    else:
        fuel = _empty_fuel_summary()
        fuel["vs_default"] = None
    fuel["source"] = fuel_source
    fuel["pool"] = (
        copy.deepcopy(dict(fuel_pool))
        if isinstance(fuel_pool, Mapping)
        else {"seeds": [], "count": 0}
    )
    if fuel_error is not None:
        fuel["error"] = str(fuel_error)
    elif not synth_ok:
        fuel["error"] = "sentez başarısız / autopilot_def yok"
    structure_block = (
        copy.deepcopy(dict(structure))
        if isinstance(structure, Mapping)
        else structure_brief(brief, autopilot_def)
    )
    record: dict[str, Any] = {
        "seed": int(seed),
        "synthesis": brief,
        "structure": structure_block,
        "autopilot_def": copy.deepcopy(dict(autopilot_def)) if synth_ok else None,
        "gate": gate,
        "fuel": fuel,
        "elapsed_s": round(float(elapsed_s), 3),
    }
    if error is not None:
        record["error"] = str(error)
    record["checks"] = evaluate_autopilot_checks(
        record,
        min_full=int(min_full),
        fuel_max_rel=float(fuel_max_rel),
        require_full_rate_ge_default=bool(require_full_rate_ge_default),
    )
    return record


# --------------------------------------------------------------------------- üst düzey (saf)


def evaluate_overall_validation(
    autopilot_records: Sequence[Mapping[str, Any]] | None,
    *,
    min_full: int,
    fuel_max_rel: float,
    default_fuel: Mapping[str, Any] | None = None,
    require_full_rate_ge_default: bool = True,
    blocking_reasons: Sequence[str] = (),
) -> dict[str, Any]:
    """Tüm AP kayıtlarından üst düzey ``passed``/``reasons``/``checks`` üretir (saf).

    ``passed`` = kayıt listesi boş değil + tüm AP'ler üç kuralı da geçiyor
    (ara kapı ``full >= min_full``, yakıt ``rel <= fuel_max_rel``, yakıt
    havuzu ``AP full_rate >= DEFAULT full_rate``) + engelleyici gerekçe yok +
    (verilmişse) DEFAULT yakıt referansı geçerli.
    """
    records = [record for record in (autopilot_records or []) if isinstance(record, Mapping)]
    reasons: list[str] = [str(item) for item in blocking_reasons]
    default_ok: bool | None = None
    if default_fuel is not None:
        default_ok = _default_reference_ok(default_fuel)
        if not default_ok:
            reasons.append(DEFAULT_REFERENCE_REASON)
    gate_failed: list[Any] = []
    fuel_failed: list[Any] = []
    full_rate_failed: list[Any] = []
    failed_seeds: list[Any] = []
    passed_count = 0
    for record in records:
        seed = record.get("seed", "?")
        checks = evaluate_autopilot_checks(
            record,
            min_full=min_full,
            fuel_max_rel=fuel_max_rel,
            require_full_rate_ge_default=require_full_rate_ge_default,
        )
        if checks["passed"]:
            passed_count += 1
        else:
            failed_seeds.append(seed)
        if not checks["gate_passed"]:
            gate_failed.append(seed)
        if not checks["fuel_passed"]:
            fuel_failed.append(seed)
        if not checks["full_rate_passed"]:
            full_rate_failed.append(seed)
        reasons.extend(checks["failures"])
    if not records:
        reasons.append("hiç otopilot kaydı yok")
    reasons = list(dict.fromkeys(reasons))
    passed = bool(
        records
        and passed_count == len(records)
        and not blocking_reasons
        and (default_ok is None or default_ok is True)
    )
    return {
        "passed": passed,
        "reasons": reasons,
        "passed_autopilots": int(passed_count),
        "failed_autopilots": int(len(records) - passed_count),
        "total_autopilots": len(records),
        "failed_seeds": failed_seeds,
        "checks": {
            "all_gate_passed": bool(records) and not gate_failed,
            "all_fuel_passed": bool(records) and not fuel_failed,
            "all_full_rate_passed": bool(records) and not full_rate_failed,
            "gate_failed_seeds": gate_failed,
            "fuel_failed_seeds": fuel_failed,
            "full_rate_failed_seeds": full_rate_failed,
            "failed_seeds": failed_seeds,
            "default_reference_ok": default_ok,
        },
    }


def compose_validation_payload(
    *,
    aircraft: str,
    base_fingerprint: str,
    seeds: Sequence[int],
    gate_seeds: Sequence[int],
    count: int,
    min_full: int,
    fuel_seeds: Sequence[int],
    fuel_count: int,
    fuel_max_rel: float,
    workers_requested: int | None,
    workers_resolved: int,
    reuse_dir: str | None,
    default_block: Mapping[str, Any],
    autopilot_records: Sequence[Mapping[str, Any]],
    elapsed_s: float,
    score_version: str = DEFAULT_SCORE_VERSION,
    flight_summary_version: str = FLIGHT_SUMMARY_VERSION,
    blocking_reasons: Sequence[str] = (),
    generated_at: str | None = None,
) -> dict[str, Any]:
    """JSON yükünü birleştirir; üst düzey ``passed``/``reasons``/``checks`` (saf)."""
    records = [record for record in autopilot_records if isinstance(record, Mapping)]
    overall = evaluate_overall_validation(
        records,
        min_full=min_full,
        fuel_max_rel=fuel_max_rel,
        default_fuel=default_block,
        blocking_reasons=blocking_reasons,
    )
    gate_seed_list = [int(seed) for seed in gate_seeds]
    fuel_seed_list = [int(seed) for seed in fuel_seeds]
    return {
        "schema": VALIDATION_SCHEMA,
        "tool": "scripts/w12_6_ap_validation.py",
        "generated_at": generated_at or _utc_now(),
        "disclaimer": DISCLAIMER,
        "is_kapi4_acceptance": False,
        "kapi4_acceptance_tool": "scripts/w12_acceptance.py",
        "aircraft": str(aircraft),
        "base_fingerprint": str(base_fingerprint),
        "score_version": str(score_version),
        "flight_summary_version": str(flight_summary_version),
        "seeds": [int(seed) for seed in seeds],
        "gate_seeds": gate_seed_list,
        "count": int(count),
        "min_full": int(min_full),
        "fuel_seeds": fuel_seed_list,
        "fuel_count": int(fuel_count),
        "fuel_max_rel": float(fuel_max_rel),
        "require_full_rate_ge_default": True,
        "workers": workers_requested,
        "workers_resolved": int(workers_resolved),
        "reuse_dir": reuse_dir,
        "passed": bool(overall["passed"]),
        "reasons": list(overall["reasons"]),
        "passed_autopilots": int(overall["passed_autopilots"]),
        "failed_autopilots": int(overall["failed_autopilots"]),
        "total_autopilots": int(overall["total_autopilots"]),
        "checks": copy.deepcopy(overall["checks"]),
        "thresholds": {
            "min_full": int(min_full),
            "gate_flights_expected": len(gate_seed_list) * int(count),
            "fuel_max_rel": float(fuel_max_rel),
            "fuel_max_rel_pct": round(100.0 * float(fuel_max_rel), 4),
            "fuel_metric": (
                "orchestrator.selection_w12.row_fuel_per_nm medyanı "
                "(sabit rota yakıtı öncelikli; yoksa ham)"
            ),
            "full_rate_rule": "ap_full_rate >= default_full_rate (yakıt havuzu)",
            "require_full_rate_ge_default": True,
            "passed_rule": (
                "tüm AP'ler: ara kapı full >= min_full VE yakıt rel <= fuel_max_rel "
                "VE yakıt havuzu full_rate(AP) >= full_rate(DEFAULT)"
            ),
        },
        "default": copy.deepcopy(dict(default_block)),
        "autopilots": [copy.deepcopy(dict(record)) for record in records],
        "elapsed_s": round(float(elapsed_s), 3),
    }


# --------------------------------------------------------------------------- konsol raporu (saf)


def format_report_lines(payload: Mapping[str, Any]) -> list[str]:
    """JSON yükünden konsol raporu satırlarını üretir (saf; yazdırmaz)."""
    lines: list[str] = []
    lines.append(
        "== W12.6 otopilot yakıt/güvenlik doğrulaması =="
        " KAPI 4 kabul aracı DEĞİL (hızlı geliştirme doğrulaması)"
    )
    fingerprint = str(payload.get("base_fingerprint") or "")
    lines.append(
        f"uçak={payload.get('aircraft')} · taban parmak izi={fingerprint[:16]} · "
        f"skor={payload.get('score_version')} · "
        f"flight_summary={payload.get('flight_summary_version')}"
    )
    gate_seeds = list(payload.get("gate_seeds") or [])
    fuel_seeds = list(payload.get("fuel_seeds") or [])
    count = int(payload.get("count") or 0)
    fuel_count = int(payload.get("fuel_count") or 0)
    lines.append(
        f"tohumlar={payload.get('seeds')} · ara kapı: tohumlar={gate_seeds} × {count} = "
        f"{len(gate_seeds) * count} uçuş (eşik ≥ {payload.get('min_full')} tam) · "
        f"yakıt havuzu: tohumlar={fuel_seeds} × {fuel_count} = "
        f"{len(fuel_seeds) * fuel_count} uçuş"
    )
    lines.append(
        f"hedef: AP yakıt rel ≤ {100.0 * float(payload.get('fuel_max_rel') or 0.0):+.2f}% "
        "(DEFAULT'a göre; negatif = daha az) · AP full_rate ≥ DEFAULT full_rate · "
        f"işçi={payload.get('workers_resolved')} · "
        f"reuse={payload.get('reuse_dir') or '—'}"
    )
    default = payload.get("default") if isinstance(payload.get("default"), Mapping) else {}
    lines.append(
        f"DEFAULT (yakıt havuzu): full {default.get('full', 0)}/{default.get('flights', 0)} "
        f"({100.0 * float(default.get('full_rate') or 0.0):.1f}%) · sabit rota medyan "
        f"{_fmt(default.get('route_fuel_per_nm_kg_median'), '.4f')} kg/nm · ham medyan "
        f"{_fmt(default.get('fuel_per_nm_kg_median'), '.4f')} kg/nm · |td hata| medyan "
        f"{_fmt(default.get('td_speed_error_abs_median_kt'), '.2f')} kt · "
        f"max_g_land p90 {_fmt(default.get('max_g_land_p90'), '.2f')} · "
        f"süre {_fmt(default.get('elapsed_s'), '.1f')} sn"
    )
    records = [record for record in (payload.get("autopilots") or []) if isinstance(record, Mapping)]
    if records:
        header = (
            "Tohum",
            "Sentez",
            "Süre sn",
            "Yapı (loop_structure)",
            "Kapı",
            "Yakıt rel%",
            "Full D→AP",
            "|td| kt",
            "G iniş p90",
            "Durum",
        )
        rows: list[tuple[str, ...]] = []
        for record in records:
            synthesis = (
                record.get("synthesis") if isinstance(record.get("synthesis"), Mapping) else {}
            )
            structure = (
                record.get("structure") if isinstance(record.get("structure"), Mapping) else {}
            )
            gate = record.get("gate") if isinstance(record.get("gate"), Mapping) else {}
            fuel = record.get("fuel") if isinstance(record.get("fuel"), Mapping) else {}
            vs_default = (
                fuel.get("vs_default") if isinstance(fuel.get("vs_default"), Mapping) else {}
            )
            checks = record.get("checks") if isinstance(record.get("checks"), Mapping) else {}
            synth_ok = bool(synthesis.get("ok") is True and not record.get("error"))
            if not synth_ok:
                synth_text = "HAYIR"
            elif synthesis.get("method") == "reused":
                synth_text = "reuse"
            else:
                synth_text = "ok"
            structure_text = str(
                structure.get("loop_structure_id")
                or structure.get("loop_structure_label")
                or "—"
            )
            gate_flights = int(_finite(gate.get("flights")) or 0) or len(gate_seeds) * count
            gate_text = (
                f"{int(_finite(gate.get('full')) or 0)}/{gate_flights} "
                f"{'GEÇTİ' if checks.get('gate_passed') else 'KALDI'}"
                if synth_ok
                else "—"
            )
            route_rel = _finite(vs_default.get("route_fuel_rel"))
            fuel_text = "—" if route_rel is None else f"{100.0 * route_rel:+.2f}%"
            if synth_ok:
                full_text = (
                    f"{vs_default.get('default_full', '—')}/"
                    f"{vs_default.get('default_flights', '—')}→"
                    f"{vs_default.get('ap_full', '—')}/"
                    f"{vs_default.get('ap_flights', '—')}"
                )
            else:
                full_text = "—"
            td_text = (
                _fmt(fuel.get("td_speed_error_abs_median_kt"), ".2f") if synth_ok else "—"
            )
            g_text = _fmt(fuel.get("max_g_land_p90"), ".2f") if synth_ok else "—"
            status = "GEÇTİ" if checks.get("passed") else "KALDI"
            rows.append(
                (
                    str(record.get("seed", "?")),
                    synth_text,
                    _fmt(synthesis.get("elapsed_s"), ".1f"),
                    structure_text,
                    gate_text,
                    fuel_text,
                    full_text,
                    td_text,
                    g_text,
                    status,
                )
            )
        widths = [len(header[i]) for i in range(len(header))]
        for row in rows:
            for index, cell in enumerate(row):
                widths[index] = max(widths[index], len(cell))
        lines.append("")
        lines.append("  ".join(header[i].ljust(widths[i]) for i in range(len(header))).rstrip())
        lines.append("  ".join("-" * widths[i] for i in range(len(header))))
        for row in rows:
            lines.append(
                "  ".join(row[i].ljust(widths[i]) for i in range(len(header))).rstrip()
            )
        lines.append("")
    reasons = [str(reason) for reason in (payload.get("reasons") or [])]
    if reasons:
        lines.append("Nedenler:")
        lines.extend(f"  - {reason}" for reason in reasons)
    lines.append(
        f"W12.6 otopilot doğrulaması: {'GEÇTİ' if payload.get('passed') else 'KALDI'} — "
        f"{payload.get('passed_autopilots', 0)}/{payload.get('total_autopilots', 0)} otopilot "
        f"geçti · süre {_fmt(payload.get('elapsed_s'), '.1f')} sn"
    )
    return lines


# --------------------------------------------------------------------------- varsayılan çağrılar


def _default_synthesize(
    aircraft_def: dict[str, Any], base_autopilot: dict[str, Any], *, seed: int = 0
) -> dict[str, Any]:
    """Gerçek A2 sentezi: ``synthesize_autopilot(aircraft_def, base_autopilot, seed=seed)``."""
    from px4_twin.synthesis import synthesize_autopilot

    return synthesize_autopilot(aircraft_def, base_autopilot, seed=int(seed))


def _default_base_autopilot() -> dict[str, Any]:
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    return copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))


def _default_aircraft_definition(name: str) -> dict[str, Any]:
    import baseline_gate as bg

    return copy.deepcopy(dict(bg.aircraft_definition(str(name))))


def _default_scenarios(count: int, *, seed: int) -> list[dict[str, Any]]:
    from scenarios.mission import gen_mission_scenarios

    return list(gen_mission_scenarios(int(count), seed=int(seed)))


def _default_run_flights(
    scenarios: Sequence[dict[str, Any]],
    aircraft_def: dict[str, Any],
    *,
    workers: int | None = None,
    autopilot_def: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    import baseline_gate as bg

    return bg.run_flights(
        list(scenarios),
        copy.deepcopy(dict(aircraft_def)),
        workers=workers,
        autopilot_def=(
            copy.deepcopy(dict(autopilot_def)) if autopilot_def is not None else None
        ),
    )


def default_workers_resolved() -> int:
    """Varsayılan uçuş işçisi: ``orchestrator.workers.resolve_workers()``; yoksa 12."""
    try:
        from orchestrator.workers import resolve_workers

        value = int(resolve_workers())
    except Exception:  # noqa: BLE001 — orchestrator yoksa güvenli varsayılan
        return DEFAULT_FALLBACK_WORKERS
    return value if value >= 1 else DEFAULT_FALLBACK_WORKERS


def _score_version() -> str:
    """W12 skor sürümü (``w12-v2``); okunamazsa varsayılan etiket."""
    try:
        from orchestrator.selection_w12 import SCORE_VERSION

        return str(SCORE_VERSION)
    except Exception:  # noqa: BLE001
        return DEFAULT_SCORE_VERSION


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """JSON'u UTF-8 yazar (üst dizin gerekirse oluşturulur)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dict(payload), ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="w12_6_ap_validation.py",
        description=(
            "W12.6 otopilot yakıt/güvenlik doğrulaması (KAPI 4 kabul aracı DEĞİL; "
            "hızlı geliştirme doğrulaması): taban gövde üzerinde sentezli otopilotları "
            "DEFAULT_AUTOPILOT_DEF'e karşı 40 uçuşluk ara kapı + yakıt havuzunda "
            "kıyaslar. Çıkış: 0 geçti, 1 kaldı, 2 kullanım hatası."
        ),
    )
    parser.add_argument(
        "--seeds",
        default=DEFAULT_SEEDS,
        help=f"virgülle ayrılmış otopilot sentez tohumları (varsayılan {DEFAULT_SEEDS})",
    )
    parser.add_argument(
        "--gate-seeds",
        default=DEFAULT_GATE_SEEDS,
        help=f"virgülle ayrılmış ara kapı uçuş havuzu tohumları (varsayılan {DEFAULT_GATE_SEEDS})",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"ara kapıda tohum başına senaryo/uçuş sayısı (varsayılan {DEFAULT_COUNT})",
    )
    parser.add_argument(
        "--min-full",
        type=int,
        default=DEFAULT_MIN_FULL,
        help=f"ara kapıda otopilot başına en az tam başarı (varsayılan {DEFAULT_MIN_FULL})",
    )
    parser.add_argument(
        "--fuel-seeds",
        default=DEFAULT_FUEL_SEEDS,
        help=(
            "virgülle ayrılmış yakıt havuzu tohumları (varsayılan "
            f"{DEFAULT_FUEL_SEEDS}; hızlı havuz için ör. 44)"
        ),
    )
    parser.add_argument(
        "--fuel-count",
        type=int,
        default=DEFAULT_FUEL_COUNT,
        help=f"yakıt havuzunda tohum başına senaryo/uçuş sayısı (varsayılan {DEFAULT_FUEL_COUNT})",
    )
    parser.add_argument(
        "--fuel-max-rel",
        type=float,
        default=DEFAULT_FUEL_MAX_REL,
        help=(
            "AP için DEFAULT'a göre izinli en yüksek yakıt rel farkı (varsayılan "
            f"{DEFAULT_FUEL_MAX_REL} = yüzde -2,0; negatif olmalı — kural yüzde 0'dan küçük)"
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help=(
            "uçuş işçi sayısı (varsayılan orchestrator.workers.resolve_workers(); "
            f"okunamazsa {DEFAULT_FALLBACK_WORKERS})"
        ),
    )
    parser.add_argument(
        "--json",
        default=None,
        help=f"JSON çıktı yolu (varsayılan {DEFAULT_JSON_RELPATH})",
    )
    parser.add_argument(
        "--reuse-dir",
        type=Path,
        default=None,
        help=(
            "daha önce kaydedilmiş autopilot_def JSON dizini (verilirse sentez atlanır; "
            "seed_<S>.json / ap_<S>.json / <S>.json / *<S>*.json / kapı JSON'u)"
        ),
    )
    parser.add_argument(
        "--aircraft",
        default=DEFAULT_AIRCRAFT,
        help=(
            "taban gövde tanımı (varsayılan example = default_aircraft_definition(); "
            "baseline_gate.aircraft_definition mantığı)"
        ),
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    synthesize_fn: Callable[..., dict[str, Any]] | None = None,
    run_flights_fn: Callable[..., list[dict[str, Any]]] | None = None,
    scenarios_fn: Callable[..., list[dict[str, Any]]] | None = None,
    aircraft_definition_fn: Callable[[str], dict[str, Any]] | None = None,
    base_autopilot_fn: Callable[[], dict[str, Any]] | None = None,
    default_workers_fn: Callable[[], int] | None = None,
) -> int:
    """CLI girişi: 0 doğrulama geçti, 1 kaldı, 2 kullanım hatası.

    Test enjeksiyonu: ``synthesize_fn(aircraft_def, base_autopilot, seed=...)``,
    ``run_flights_fn(scenarios, aircraft_def, workers=..., autopilot_def=...)``,
    ``scenarios_fn(count, seed=...)``, ``aircraft_definition_fn(name)``,
    ``base_autopilot_fn()``, ``default_workers_fn()``. Verilmezse gerçek A2
    sentezi / JSBSim uçuşları kullanılır (tembel içe aktarma).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    import w12_2_autopilot_gate as gate_api

    try:
        seeds = gate_api.parse_int_list(args.seeds, name="seeds")
        gate_seeds = gate_api.parse_int_list(args.gate_seeds, name="gate-seeds")
        fuel_seeds = gate_api.parse_int_list(args.fuel_seeds, name="fuel-seeds")
    except ValueError as exc:
        parser.error(str(exc))
    count = int(args.count)
    min_full = int(args.min_full)
    fuel_count = int(args.fuel_count)
    if count < 1:
        parser.error("--count en az 1 olmalı")
    if min_full < 0:
        parser.error("--min-full negatif olamaz")
    if min_full > len(gate_seeds) * count:
        parser.error(
            f"--min-full ({min_full}) ara kapı uçuş sayısını "
            f"({len(gate_seeds) * count}) aşamaz"
        )
    if fuel_count < 1:
        parser.error("--fuel-count en az 1 olmalı")
    fuel_max_rel = float(args.fuel_max_rel)
    if not math.isfinite(fuel_max_rel) or fuel_max_rel >= 0.0:
        parser.error(
            "--fuel-max-rel negatif sonlu bir sayı olmalı (ör. -0.02; kural: yakıt rel < %0)"
        )
    if args.workers is not None and int(args.workers) < 1:
        parser.error("--workers en az 1 olmalı")
    reuse_dir = Path(args.reuse_dir) if args.reuse_dir is not None else None
    if reuse_dir is not None and not reuse_dir.is_dir():
        print(f"HATA: --reuse-dir bulunamadı: {reuse_dir}", file=sys.stderr)
        return 2

    json_path = Path(args.json) if args.json is not None else DEFAULT_JSON_PATH
    if not json_path.is_absolute():
        json_path = Path.cwd() / json_path
    save_dir = json_path.parent / "autopilots"
    synthesis_call = synthesize_fn if synthesize_fn is not None else _default_synthesize
    flights_call = run_flights_fn if run_flights_fn is not None else _default_run_flights
    scenarios_call = scenarios_fn if scenarios_fn is not None else _default_scenarios
    definition_call = (
        aircraft_definition_fn
        if aircraft_definition_fn is not None
        else _default_aircraft_definition
    )
    ap_default_call = (
        base_autopilot_fn if base_autopilot_fn is not None else _default_base_autopilot
    )
    workers_default_call = (
        default_workers_fn if default_workers_fn is not None else default_workers_resolved
    )
    try:
        base_def = copy.deepcopy(dict(definition_call(str(args.aircraft))))
    except Exception as exc:  # noqa: BLE001 — kullanım/girdi hatası
        print(
            f"HATA: taban gövde tanımı alınamadı: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    try:
        default_ap = copy.deepcopy(dict(ap_default_call()))
    except Exception as exc:  # noqa: BLE001 — kullanım/girdi hatası
        print(
            f"HATA: DEFAULT otopilot tanımı alınamadı: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    base_fingerprint = gate_api.fingerprint_definition(base_def)
    if args.workers is not None:
        workers_requested: int | None = int(args.workers)
        workers_resolved = int(args.workers)
    else:
        workers_requested = None
        try:
            workers_resolved = max(1, int(workers_default_call()))
        except Exception:  # noqa: BLE001 — güvenli varsayılan
            workers_resolved = DEFAULT_FALLBACK_WORKERS
    score_version = _score_version()
    print(
        "W12.6 otopilot yakıt/güvenlik doğrulaması (KAPI 4 kabul aracı DEĞİL) · "
        f"uçak={args.aircraft} · taban parmak izi={base_fingerprint[:16]} · "
        f"skor={score_version} · tohumlar={seeds} · ara kapı {gate_seeds} × {count} "
        f"(eşik ≥ {min_full}) · yakıt havuzu {fuel_seeds} × {fuel_count} "
        f"(hedef rel ≤ {100.0 * fuel_max_rel:+.2f}%) · işçi={workers_resolved}"
    )
    if reuse_dir is not None:
        print(f"Reuse dizini: {reuse_dir} (sentez atlanır)", flush=True)

    # ---- DEFAULT AP yakıt havuzu (kıyas referansı; başarısızsa erken dur) ----
    total_started = time.perf_counter()
    default_started = time.perf_counter()
    default_rows: list[dict[str, Any]] = []
    default_error: str | None = None
    try:
        for fuel_seed in fuel_seeds:
            default_seed_started = time.perf_counter()
            scenarios = list(scenarios_call(fuel_count, seed=int(fuel_seed)))
            workers_eff = gate_api.effective_workers(workers_resolved, len(scenarios))
            summaries = flights_call(
                scenarios,
                copy.deepcopy(base_def),
                workers=workers_eff,
                autopilot_def=copy.deepcopy(default_ap),
            )
            default_rows.extend(list(summaries))
            seed_summary = summarize_fuel_rows(summaries)
            print(
                f"  DEFAULT yakıt tohumu {fuel_seed}: full {seed_summary['full']}/"
                f"{seed_summary['flights']} · sabit rota medyan "
                f"{_fmt(seed_summary['route_fuel_per_nm_kg_median'], '.4f')} kg/nm · "
                f"ham medyan {_fmt(seed_summary['fuel_per_nm_kg_median'], '.4f')} kg/nm "
                f"({time.perf_counter() - default_seed_started:.1f} sn)",
                flush=True,
            )
    except Exception as exc:  # noqa: BLE001 — ortam/kullanım hatası
        default_error = f"DEFAULT yakıt havuzu hatası: {type(exc).__name__}: {exc}"
    if default_error is not None:
        print(f"HATA: {default_error}", file=sys.stderr)
        return 2
    default_summary = summarize_fuel_rows(default_rows)
    default_block: dict[str, Any] = {
        **default_summary,
        "label": "DEFAULT_AUTOPILOT_DEF",
        "pool": {"seeds": [int(seed) for seed in fuel_seeds], "count": fuel_count},
        "elapsed_s": round(time.perf_counter() - default_started, 3),
    }
    if not _default_reference_ok(default_block):
        payload = compose_validation_payload(
            aircraft=str(args.aircraft),
            base_fingerprint=base_fingerprint,
            seeds=seeds,
            gate_seeds=gate_seeds,
            count=count,
            min_full=min_full,
            fuel_seeds=fuel_seeds,
            fuel_count=fuel_count,
            fuel_max_rel=fuel_max_rel,
            workers_requested=workers_requested,
            workers_resolved=workers_resolved,
            reuse_dir=str(reuse_dir) if reuse_dir is not None else None,
            default_block=default_block,
            autopilot_records=[],
            elapsed_s=time.perf_counter() - total_started,
            score_version=score_version,
            blocking_reasons=[DEFAULT_REFERENCE_REASON],
        )
        _write_json(json_path, payload)
        for line in format_report_lines(payload):
            print(line)
        print(f"JSON: {json_path}")
        return 1

    # ---- AP döngüsü: sentez/reuse -> ara kapı -> yakıt kıyası ----
    records: list[dict[str, Any]] = []
    pools_same = bool(list(gate_seeds) == list(fuel_seeds) and count == fuel_count)
    fuel_pool_info = {"seeds": [int(seed) for seed in fuel_seeds], "count": fuel_count}
    for index, seed in enumerate(seeds, start=1):
        seed_started = time.perf_counter()
        print(f"[{index}/{len(seeds)}] seed {seed}: ...", flush=True)
        reused_path: Path | None = None
        error: str | None = None
        ap_def: dict[str, Any] | None = None
        result: Any = None
        synth_elapsed = 0.0
        if reuse_dir is not None:
            load_started = time.perf_counter()
            ap_def, load_error, reused_path = gate_api.load_reused_autopilot(reuse_dir, seed)
            synth_elapsed = time.perf_counter() - load_started
            if load_error is not None or ap_def is None:
                error = load_error or "reuse: autopilot_def yok"
                result = {
                    "ok": False,
                    "autopilot_def": None,
                    "method": "reused",
                    "reasons": [error],
                }
            else:
                result = {
                    "ok": True,
                    "autopilot_def": ap_def,
                    "method": "reused",
                    "reasons": [],
                    "source": str(reused_path),
                }
        else:
            started = time.perf_counter()
            try:
                result = synthesis_call(
                    copy.deepcopy(base_def), copy.deepcopy(default_ap), seed=int(seed)
                )
            except Exception as exc:  # noqa: BLE001 — tohum başarısız kaydedilir
                result = {
                    "ok": False,
                    "autopilot_def": None,
                    "method": None,
                    "reasons": [f"{type(exc).__name__}: {exc}"],
                }
                error = f"sentez istisnası: {type(exc).__name__}: {exc}"
            synth_elapsed = time.perf_counter() - started
            if isinstance(result, dict) and result.get("ok") is True:
                candidate_def = result.get("autopilot_def")
                if isinstance(candidate_def, dict) and candidate_def:
                    ap_def = copy.deepcopy(candidate_def)
                else:
                    error = "sentez autopilot_def üretmedi"
            else:
                error = (
                    "; ".join(
                        str(reason)
                        for reason in (
                            (result.get("reasons") if isinstance(result, dict) else None) or []
                        )[:3]
                    )
                    or "sentez başarısız"
                )
        brief = gate_api.synthesis_brief(result, seed=seed, elapsed_s=synth_elapsed)
        structure = structure_brief(result if isinstance(result, Mapping) else None, ap_def)
        if ap_def is None or error is not None:
            brief["ok"] = False
            known_reasons = [str(item) for item in (brief.get("reasons") or [])]
            if error and error not in known_reasons:
                brief.setdefault("reasons", []).append(error)
            record = compose_validation_record(
                seed=seed,
                synthesis=brief,
                structure=structure,
                autopilot_def=None,
                gate_block=None,
                fuel_summary=None,
                fuel_vs_default=None,
                fuel_source=None,
                fuel_pool=fuel_pool_info,
                elapsed_s=time.perf_counter() - seed_started,
                error=error or "sentez başarısız / autopilot_def yok",
                min_full=min_full,
                fuel_max_rel=fuel_max_rel,
                require_full_rate_ge_default=True,
            )
            print(
                f"[{index}/{len(seeds)}] seed {seed}: SENTEZ BAŞARISIZ — {record.get('error')}",
                flush=True,
            )
            records.append(record)
            continue
        if reuse_dir is None:
            saved = gate_api.save_autopilot_def(save_dir / f"seed_{seed}.json", ap_def)
            print(f"  autopilot_def kaydedildi: {saved}")
        elif reused_path is not None:
            print(f"  autopilot_def reuse: {reused_path}")
        print(
            f"  sentez: ok={brief.get('ok')} yöntem={brief.get('method')} "
            f"süre={synth_elapsed:.1f} sn yapı="
            f"{structure.get('loop_structure_id') or structure.get('loop_structure_label')}",
            flush=True,
        )
        # ---- ara kapı (güvenlik): gate_seeds × count ----
        per_seed: list[dict[str, Any]] = []
        gate_raw: dict[int, list[dict[str, Any]]] = {}
        gate_elapsed = 0.0
        gate_error: str | None = None
        for gate_seed in gate_seeds:
            gate_started = time.perf_counter()
            try:
                scenarios = list(scenarios_call(count, seed=int(gate_seed)))
                workers_eff = gate_api.effective_workers(workers_resolved, len(scenarios))
                summaries = flights_call(
                    scenarios,
                    copy.deepcopy(base_def),
                    workers=workers_eff,
                    autopilot_def=copy.deepcopy(ap_def),
                )
                seed_block = gate_api.summarize_gate_seed(gate_seed, summaries, len(scenarios))
                seed_block["elapsed_s"] = round(time.perf_counter() - gate_started, 3)
                per_seed.append(seed_block)
                gate_raw[gate_seed] = [row for row in summaries if isinstance(row, dict)]
                print(
                    f"  ara kapı tohumu {gate_seed}: full {seed_block['full']}/"
                    f"{seed_block['flights']} · partial {seed_block['partial']} · failure "
                    f"{seed_block['failure']} · HL {seed_block.get('hard_landing_count', 0)} "
                    f"· GA {seed_block.get('goaround_count', 0)} "
                    f"({seed_block['elapsed_s']:.1f} sn)",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001 — kapı hatası kayda geçer
                gate_error = (
                    f"ara kapı tohumu {gate_seed} hatası: {type(exc).__name__}: {exc}"
                )
                print(f"  {gate_error}", flush=True)
                break
            finally:
                gate_elapsed += time.perf_counter() - gate_started
        if gate_error is not None:
            gate_block = gate_api.aggregate_autopilot_gate([], min_full=min_full)
            gate_block["passed"] = False
            gate_block["error"] = gate_error
            gate_block["elapsed_s"] = round(gate_elapsed, 3)
        else:
            gate_block = gate_api.aggregate_autopilot_gate(
                per_seed, min_full=min_full, elapsed_s=gate_elapsed
            )
        # ---- yakıt kıyası: DEFAULT ile aynı havuz ----
        fuel_summary: dict[str, Any] | None = None
        fuel_vs_default: dict[str, Any] | None = None
        fuel_error: str | None = None
        fuel_source: str
        if pools_same and gate_error is None:
            fuel_rows: list[dict[str, Any]] = [
                row for fuel_seed in fuel_seeds for row in gate_raw.get(fuel_seed, [])
            ]
            fuel_source = "reused_gate"
            try:
                fuel_summary = summarize_fuel_rows(fuel_rows)
                fuel_vs_default = evaluate_fuel_comparison(
                    default_block, fuel_summary, max_rel=fuel_max_rel
                )
            except Exception as exc:  # noqa: BLE001 — özet hatası kayda geçer
                fuel_error = f"yakıt özeti hatası: {type(exc).__name__}: {exc}"
                fuel_summary = None
                fuel_vs_default = None
                print(f"  {fuel_error}", flush=True)
        else:
            fuel_source = "fuel_pool"
            fuel_rows = []
            try:
                for fuel_seed in fuel_seeds:
                    fuel_started = time.perf_counter()
                    scenarios = list(scenarios_call(fuel_count, seed=int(fuel_seed)))
                    workers_eff = gate_api.effective_workers(workers_resolved, len(scenarios))
                    summaries = flights_call(
                        scenarios,
                        copy.deepcopy(base_def),
                        workers=workers_eff,
                        autopilot_def=copy.deepcopy(ap_def),
                    )
                    fuel_rows.extend(list(summaries))
                    seed_summary = summarize_fuel_rows(summaries)
                    print(
                        f"  yakıt tohumu {fuel_seed}: full {seed_summary['full']}/"
                        f"{seed_summary['flights']} · sabit rota medyan "
                        f"{_fmt(seed_summary['route_fuel_per_nm_kg_median'], '.4f')} kg/nm "
                        f"({time.perf_counter() - fuel_started:.1f} sn)",
                        flush=True,
                    )
            except Exception as exc:  # noqa: BLE001 — yakıt havuzu hatası kayda geçer
                fuel_error = (
                    f"yakıt tohumu {fuel_seed} hatası: {type(exc).__name__}: {exc}"
                )
                print(f"  {fuel_error}", flush=True)
            if fuel_error is None:
                fuel_summary = summarize_fuel_rows(fuel_rows)
                fuel_vs_default = evaluate_fuel_comparison(
                    default_block, fuel_summary, max_rel=fuel_max_rel
                )
        record = compose_validation_record(
            seed=seed,
            synthesis=brief,
            structure=structure,
            autopilot_def=ap_def,
            gate_block=gate_block,
            fuel_summary=fuel_summary,
            fuel_vs_default=fuel_vs_default,
            fuel_source=fuel_source,
            fuel_pool=fuel_pool_info,
            fuel_error=fuel_error,
            elapsed_s=time.perf_counter() - seed_started,
            min_full=min_full,
            fuel_max_rel=fuel_max_rel,
            require_full_rate_ge_default=True,
        )
        checks = record["checks"]
        vs = fuel_vs_default if isinstance(fuel_vs_default, Mapping) else {}
        route_rel = _finite(vs.get("route_fuel_rel"))
        rel_text = "—" if route_rel is None else f"{100.0 * route_rel:+.2f}%"
        print(
            f"[{index}/{len(seeds)}] seed {seed}: kapı {gate_block['full']}/"
            f"{gate_block['flights']} · yakıt rel {rel_text} (kaynak {fuel_source}) · "
            f"full {vs.get('default_full', '—')}→{vs.get('ap_full', '—')} · "
            f"{'GEÇTİ' if checks['passed'] else 'KALDI'} "
            f"({time.perf_counter() - seed_started:.1f} sn)",
            flush=True,
        )
        records.append(record)

    payload = compose_validation_payload(
        aircraft=str(args.aircraft),
        base_fingerprint=base_fingerprint,
        seeds=seeds,
        gate_seeds=gate_seeds,
        count=count,
        min_full=min_full,
        fuel_seeds=fuel_seeds,
        fuel_count=fuel_count,
        fuel_max_rel=fuel_max_rel,
        workers_requested=workers_requested,
        workers_resolved=workers_resolved,
        reuse_dir=str(reuse_dir) if reuse_dir is not None else None,
        default_block=default_block,
        autopilot_records=records,
        elapsed_s=time.perf_counter() - total_started,
        score_version=score_version,
    )
    _write_json(json_path, payload)
    for line in format_report_lines(payload):
        print(line)
    print(f"JSON: {json_path}")
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
