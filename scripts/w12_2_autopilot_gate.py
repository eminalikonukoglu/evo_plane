"""W12.2 — ara kapı: taban gövde otopilotu (5 tohum × 40 uçuş ≥ 38 tam başarı).

Kullanıcının W12.2 direktifi (3. madde): "Farklı tohumlarla üretilen 5 otopilotun
her biri, taban gövdede 40 uçuşta en az 38 tam başarı alsın." Bu betik, W12.2
sentezini (A2: taban gövdede tam görev uçuşları + geniş havuz) her tohum için
**taban gövde** (`default_aircraft_definition()`) üzerinde koşar ve üretilen
otopilotu aynı taban gövdede `--gate-seeds` (varsayılan 44,145) × `--count`
(varsayılan 20) = 40 uçuşla sınar. Tohumlar KAPI 3 seed 47 koşusunun 5 nesil
sentez tohumlarıdır: 1040–1044 (`sentez = 1000 + g + 10·offset`, ofset 4).

Akış (her tohum için):

1. ``--reuse-dir`` verilmediyse ``synthesize_autopilot(base_def,
   DEFAULT_AUTOPILOT_DEF, seed=S)`` (A2; taban gövde) çağrılır; ``ok`` ve
   ``autopilot_def`` yoksa tohum başarısız kaydedilir (kapı ``passed=False``).
   Başarılı sentezin ``autopilot_def``'i ``<json dizini>/autopilots/
   seed_<S>.json`` altına yazılır (sonraki koşu ``--reuse-dir`` ile sentezi
   atlayabilir). ``--reuse-dir`` verilirse her tohumun kayıtlı
   ``autopilot_def`` JSON'u okunur (dosya adı ``seed_<S>.json``, ``ap_<S>.json``,
   ``autopilot_<S>.json``, ``<S>.json`` ya da ``*<S>*.json``; içerik ham
   ``autopilot_def``, ``{"autopilot_def": ...}`` ya da kapı JSON'u olabilir).
2. Her gate tohumu için ``gen_mission_scenarios(count, seed=gate_seed)``
   senaryoları **aynı taban gövde** + sentezli otopilotla ``run_flights``
   (``baseline_gate`` ile aynı slim/twin yolu) koşulur.
3. ``summarize_gate_seed`` + ``aggregate_autopilot_gate``: toplam
   full/partial/failure, ``failure_reasons`` (hard_landing, goaround_abort,
   crash, no_touchdown_float, temas hızı ... ayrı), ``goaround_count``
   (``failure_reasons`` içinde ``goaround_abort`` ya da summary ``go_around``),
   ``hard_landing_count``, ``crash_count``, ``max_g`` ve ayrıca ``max_g_land``
   istatistikleri (max/mean/n), süre. ``ap_passed = full >= min_full``.
4. Üst düzey ``passed = all(ap_passed) and len(autopilots) >=
   min_autopilots`` ve Türkçe ``reason``.

JSON şeması ``w12_2_autopilot_gate/1``: ``aircraft="example"``,
``base_fingerprint``, ``seeds``, ``gate_seeds``, ``count``, ``min_full``,
``min_autopilots``, ``workers``, ``reuse_dir``, ``passed``, ``reason``,
``passed_autopilots``, ``autopilots[]`` (``seed``, ``synthesis`` kısa özet —
ok/method/margins ok/PM/GM/elapsed_s/stage1 tuning havuzu, ``autopilot_def``,
``gate`` bloğu). Varsayılan JSON yolu
``artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json``.

Çıkış kodları: 0 kapı geçti, 1 kaldı (en az bir otopilot eşiğin altında ya da
sentez başarısız / yetersiz otopilot), 2 kullanım hatası.

Örnek (koordinatör; gerçek sentez + uçuşlar)::

    python scripts/w12_2_autopilot_gate.py --seeds 1040,1041,1042,1043,1044 \\
        --gate-seeds 44,145 --count 20 --min-full 38 --workers 8 \\
        --json artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json

Aynı kapıyı sentezi tekrarlamadan koşmak::

    python scripts/w12_2_autopilot_gate.py \\
        --reuse-dir artifacts/w12_2_ap_gate/autopilots \\
        --json artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json

Kod sahipliği: A5 (``scripts/*``, ``tests/*``). Ağır bağımlılıklar
(``px4_twin.synthesis``, ``runner_jsbsim``, ``scenarios.mission``) yalnız
``main``/varsayılan çağrı yollarında tembel içe aktarılır; ``--help`` ve saf
fonksiyonlar hızlıdır. Test enjeksiyonu için ``main`` ``synthesize_fn``,
``run_flights_fn``, ``scenarios_fn``, ``aircraft_definition_fn`` ve
``base_autopilot_fn`` parametrelerini kabul eder (gerçek sentez/uçuş yok).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR: Path = Path(__file__).resolve().parent
REPO_ROOT: Path = SCRIPT_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

__all__ = [
    "DEFAULT_AIRCRAFT",
    "DEFAULT_COUNT",
    "DEFAULT_GATE_SEEDS",
    "DEFAULT_JSON_RELPATH",
    "DEFAULT_MIN_AUTOPILOTS",
    "DEFAULT_MIN_FULL",
    "DEFAULT_SEEDS",
    "GATE_SCHEMA",
    "aggregate_autopilot_gate",
    "compose_autopilot_record",
    "default_workers",
    "effective_workers",
    "evaluate_overall_gate",
    "extract_autopilot_def",
    "fingerprint_definition",
    "load_reused_autopilot",
    "main",
    "parse_int_list",
    "save_autopilot_def",
    "summarize_gate_seed",
    "synthesis_brief",
]

GATE_SCHEMA: str = "w12_2_autopilot_gate/1"
DEFAULT_SEEDS: str = "1040,1041,1042,1043,1044"
DEFAULT_GATE_SEEDS: str = "44,145"
DEFAULT_COUNT: int = 20
DEFAULT_MIN_FULL: int = 38
DEFAULT_AIRCRAFT: str = "example"
DEFAULT_MIN_AUTOPILOTS: int = 5
DEFAULT_JSON_RELPATH: str = "artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json"
DEFAULT_JSON_PATH: Path = REPO_ROOT / DEFAULT_JSON_RELPATH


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


def parse_int_list(text: str, *, name: str = "tohumlar") -> list[int]:
    """``"1040,1041"`` → ``[1040, 1041]``; boş/geçersiz/negatif/yinelenen ``ValueError``."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"--{name} boş olamaz (ör. 44,145)")
    values: list[int] = []
    for part in str(text).split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"--{name} içinde boş değer: {text!r}")
        try:
            value = int(token)
        except ValueError as exc:
            raise ValueError(f"--{name} tam sayı değil: {token!r}") from exc
        if value < 0:
            raise ValueError(f"--{name} negatif olamaz: {value}")
        if value in values:
            raise ValueError(f"--{name} yinelenen değer: {value}")
        values.append(value)
    return values


def default_workers(flight_count: int) -> int:
    """Varsayılan uçuş işçisi: ``min(max(1, cpu − 4), uçuş sayısı)``."""
    cpu = os.cpu_count() or 1
    return max(1, min(max(1, cpu - 4), max(1, int(flight_count))))


def effective_workers(workers: int | None, flight_count: int) -> int:
    """İstenen işçiyi uçuş sayısına kırpar (en az 1); ``None`` → :func:`default_workers`."""
    requested = default_workers(flight_count) if workers is None else int(workers)
    if requested < 1:
        raise ValueError(f"workers en az 1 olmalı: {requested}")
    return max(1, min(requested, max(1, int(flight_count))))


def fingerprint_definition(aircraft_def: Mapping[str, Any]) -> str:
    """Gövde tanımının kanonik sha256 parmak izi (``aircraft_id``/``generation`` hariç).

    ``orchestrator.w12_loop.aircraft_fingerprint`` ile birebir aynı algoritma;
    güncel taban tanım (W12.6: ``default_aircraft_definition()`` = 2 × 76000 N)
    için ``cb3cd636aed54b5f...`` verir (W12.6 sentezi bu tanımı kullanır); eski
    1 × 129000 N tek motorlu taban ``9b8ffda2d75f...`` idi (W12 D1–W12.5,
    tarihsel).
    """
    stripped = {
        str(key): value
        for key, value in aircraft_def.items()
        if str(key) not in ("aircraft_id", "generation")
    }
    try:
        blob = json.dumps(
            stripped, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str
        )
    except (TypeError, ValueError):
        blob = json.dumps(stripped, ensure_ascii=True, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def synthesis_brief(result: Any, *, seed: int, elapsed_s: float) -> dict[str, Any]:
    """``synthesize_autopilot`` dönüşünü kısa sentez özetine çevirir (JSON güvenli).

    ``baseline_gate._synthesis_brief`` taban alınır (ok, method, reasons,
    margins ok/worst GM/PM, objective, elapsed_s, stage1 tuning havuzu/tohumu,
    stage2); ``seed`` ve ölçülen ``elapsed_s`` (sonuçta yoksa) eklenir.
    """
    import baseline_gate as bg

    if isinstance(result, dict):
        brief = bg._synthesis_brief(result)
    else:
        brief = {
            "ok": False,
            "method": None,
            "reasons": ["sentez sözlük dönmedi"],
            "margins": {
                "ok": False,
                "worst_gain_margin_db": None,
                "worst_phase_margin_deg": None,
                "gain_margin_min_db": None,
                "phase_margin_min_deg": None,
            },
            "trim_points": 0,
            "objective": None,
            "elapsed_s": None,
        }
    brief["seed"] = int(seed)
    if brief.get("elapsed_s") is None:
        brief["elapsed_s"] = round(float(elapsed_s), 3)
    if not isinstance(brief.get("margins"), dict):
        brief["margins"] = {
            "ok": False,
            "worst_gain_margin_db": None,
            "worst_phase_margin_deg": None,
        }
    return brief


# --------------------------------------------------------------------------- toplama (saf)


def summarize_gate_seed(
    seed: int, summaries: Sequence[dict[str, Any]], count: int
) -> dict[str, Any]:
    """Bir gate tohumunun ``flight_summary`` listesini kapı bloğuna çevirir (saf).

    ``baseline_gate.summarize_seed`` temel alanları verir (outcome sayıları,
    failure_reasons, medyanlar, max_g, flights listesi); burada ek olarak
    ayrı ``flights`` (toplam), ``goaround_count``, ``hard_landing_count``,
    ``crash_count`` ve ``max_g_land`` istatistikleri eklenir.
    """
    import baseline_gate as bg

    rows = [item for item in summaries if isinstance(item, dict)]
    base = dict(bg.summarize_seed(int(seed), rows, int(count)))
    base["flights"] = int(count)
    goaround_count = 0
    hard_landing_count = 0
    crash_count = 0
    g_land_values: list[float] = []
    for summary in rows:
        reasons = [str(reason) for reason in (summary.get("failure_reasons") or [])]
        if "goaround_abort" in reasons or summary.get("go_around") is True:
            goaround_count += 1
        if "hard_landing" in reasons:
            hard_landing_count += 1
        if "crash" in reasons or summary.get("crash_cause"):
            crash_count += 1
        g_land = _finite(summary.get("max_g_land"))
        if g_land is not None:
            g_land_values.append(g_land)
    base["goaround_count"] = goaround_count
    base["hard_landing_count"] = hard_landing_count
    base["crash_count"] = crash_count
    base["max_g_land"] = {
        "max": round(max(g_land_values), 4) if g_land_values else None,
        "mean": (
            round(sum(g_land_values) / len(g_land_values), 4) if g_land_values else None
        ),
        "n": len(g_land_values),
    }
    return base


def _merge_reason_counts(entries: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    merged: dict[str, int] = {}
    for entry in entries:
        reasons = entry.get("failure_reasons")
        if not isinstance(reasons, dict):
            continue
        for key, value in reasons.items():
            count = _finite(value)
            if count is None or count <= 0:
                continue
            merged[str(key)] = merged.get(str(key), 0) + int(count)
    return dict(sorted(merged.items(), key=lambda kv: (-kv[1], kv[0])))


def _merge_stat_max_mean(
    entries: Sequence[Mapping[str, Any]], key: str, *, weight_key: str = "count"
) -> dict[str, Any]:
    """Birden çok özetin ``max``/``mean`` istatistiğini birleştirir."""
    max_value: float | None = None
    weighted_sum = 0.0
    total_weight = 0.0
    total_n = 0
    for entry in entries:
        stat = entry.get(key)
        if not isinstance(stat, dict):
            continue
        top = _finite(stat.get("max"))
        mean = _finite(stat.get("mean"))
        if top is None and mean is None:
            continue
        if top is not None:
            max_value = top if max_value is None else max(max_value, top)
        weight = _finite(entry.get(weight_key))
        if weight is None or weight <= 0:
            weight = _finite(stat.get("n"))
        if weight is None or weight <= 0:
            weight = 1.0
        if mean is not None:
            weighted_sum += mean * weight
            total_weight += weight
        total_n += int(weight) if weight >= 1 else 1
    return {
        "max": round(max_value, 4) if max_value is not None else None,
        "mean": round(weighted_sum / total_weight, 4) if total_weight > 0 else None,
        "n": total_n,
    }


def aggregate_autopilot_gate(
    per_seed: Sequence[Mapping[str, Any]],
    *,
    min_full: int,
    elapsed_s: float = 0.0,
) -> dict[str, Any]:
    """Bir otopilotun gate tohumu özetlerini tek gate bloğuna indirger (saf).

    ``passed = full >= min_full``; ``failure_reasons`` toplanır; ``goaround_count``
    / ``hard_landing_count`` / ``crash_count`` toplanır; ``max_g`` ve
    ``max_g_land`` birleştirilir (max + ağırlıklı ortalama + n).
    """
    entries = [entry for entry in per_seed if isinstance(entry, dict)]
    flights = sum(int(_finite(entry.get("flights", entry.get("count"))) or 0) for entry in entries)
    full = sum(int(_finite(entry.get("full")) or 0) for entry in entries)
    partial = sum(int(_finite(entry.get("partial")) or 0) for entry in entries)
    failure = sum(int(_finite(entry.get("failure")) or 0) for entry in entries)
    outcomes: dict[str, int] = {}
    for entry in entries:
        block = entry.get("outcomes")
        if isinstance(block, dict):
            for name, value in block.items():
                count = _finite(value)
                if count is not None:
                    outcomes[str(name)] = outcomes.get(str(name), 0) + int(count)
    return {
        "flights": int(flights),
        "full": int(full),
        "partial": int(partial),
        "failure": int(failure),
        "full_rate": round(full / flights, 6) if flights else 0.0,
        "min_full": int(min_full),
        "passed": bool(full >= int(min_full)),
        "outcomes": outcomes,
        "failure_reasons": _merge_reason_counts(entries),
        "goaround_count": sum(
            int(_finite(entry.get("goaround_count")) or 0) for entry in entries
        ),
        "hard_landing_count": sum(
            int(_finite(entry.get("hard_landing_count")) or 0) for entry in entries
        ),
        "crash_count": sum(int(_finite(entry.get("crash_count")) or 0) for entry in entries),
        "max_g": _merge_stat_max_mean(entries, "max_g"),
        "max_g_land": _merge_stat_max_mean(entries, "max_g_land", weight_key="n"),
        "per_seed": [copy.deepcopy(entry) for entry in entries],
        "elapsed_s": round(float(elapsed_s), 3),
    }


def compose_autopilot_record(
    *,
    seed: int,
    synthesis: Mapping[str, Any],
    autopilot_def: Mapping[str, Any] | None,
    per_seed: Sequence[Mapping[str, Any]],
    min_full: int,
    elapsed_s: float = 0.0,
    error: str | None = None,
) -> dict[str, Any]:
    """Tek tohumun AP kaydını üretir (saf): sentez ok değilse/AP yoksa gate failed."""
    synth_ok = bool(
        isinstance(synthesis, Mapping)
        and synthesis.get("ok") is True
        and isinstance(autopilot_def, Mapping)
        and len(autopilot_def) > 0
        and not error
    )
    brief = copy.deepcopy(dict(synthesis))
    brief.setdefault("seed", int(seed))
    if synth_ok:
        gate = aggregate_autopilot_gate(per_seed, min_full=min_full)
        gate["passed"] = bool(gate["passed"] and gate["flights"] >= int(min_full))
        gate_error = None
    else:
        gate = aggregate_autopilot_gate([], min_full=min_full)
        gate["passed"] = False
        gate_error = error or "sentez başarısız / autopilot_def yok"
    record: dict[str, Any] = {
        "seed": int(seed),
        "synthesis": brief,
        "autopilot_def": copy.deepcopy(dict(autopilot_def)) if synth_ok else None,
        "gate": gate,
        "elapsed_s": round(float(elapsed_s), 3),
    }
    if gate_error is not None:
        record["error"] = str(gate_error)
    return record


def evaluate_overall_gate(
    autopilot_records: Sequence[Mapping[str, Any]], *, min_autopilots: int
) -> dict[str, Any]:
    """Üst düzey ``passed = all(ap_passed) and len(aps) >= min_autopilots`` (saf)."""
    records = [record for record in autopilot_records if isinstance(record, Mapping)]
    required = int(min_autopilots)
    n_records = len(records)
    passed_records: list[Mapping[str, Any]] = []
    failed_records: list[Mapping[str, Any]] = []
    for record in records:
        gate = record.get("gate") if isinstance(record.get("gate"), Mapping) else {}
        gate_passed = bool(gate.get("passed") is True)
        if gate_passed:
            passed_records.append(record)
        else:
            failed_records.append(record)
    passed = bool(records) and n_records >= required and not failed_records
    if passed:
        reason = (
            f"tüm {n_records} otopilot her biri 40 uçuşta en az eşik tam başarıyı "
            f"geçti (en az {required} otopilot)"
        )
    else:
        parts: list[str] = []
        if failed_records:
            details: list[str] = []
            for record in failed_records:
                gate = record.get("gate") if isinstance(record.get("gate"), Mapping) else {}
                seed = record.get("seed", "?")
                error = record.get("error")
                if error:
                    details.append(f"seed {seed}: sentez/autopilot yok ({error})")
                else:
                    details.append(
                        f"seed {seed}: {gate.get('full', 0)}/{gate.get('flights', 0)} "
                        f"(eşik {gate.get('min_full', '?')})"
                    )
            parts.append(
                f"{len(failed_records)}/{n_records} otopilot eşiği geçemedi: "
                + "; ".join(details)
            )
        if n_records < required:
            parts.append(f"yetersiz otopilot: {n_records} < {required}")
        if not records:
            parts.append("hiç otopilot kaydı yok")
        reason = " | ".join(parts) if parts else "kapı geçmedi"
    return {
        "passed": bool(passed),
        "reason": reason,
        "passed_autopilots": len(passed_records),
        "failed_autopilots": len(failed_records),
        "total_autopilots": n_records,
        "min_autopilots": required,
    }


# --------------------------------------------------------------------------- reuse / JSON


def extract_autopilot_def(payload: Any, seed: int) -> dict[str, Any] | None:
    """JSON içeriğinden ``autopilot_def`` çıkarır (ham / sarmalayıcı / kapı JSON'u)."""
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("autopilot_def"), dict):
        candidate = payload["autopilot_def"]
        return copy.deepcopy(dict(candidate)) if candidate else None
    autopilots = payload.get("autopilots")
    if isinstance(autopilots, list):
        for item in autopilots:
            if not isinstance(item, dict):
                continue
            try:
                item_seed = int(item.get("seed"))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            if item_seed == int(seed) and isinstance(item.get("autopilot_def"), dict):
                candidate = item["autopilot_def"]
                return copy.deepcopy(dict(candidate)) if candidate else None
        return None
    # Ham autopilot_def sözlüğü (boş olmayan dict; kapı şeması değil).
    if payload and not any(key in payload for key in ("schema", "seeds", "autopilots")):
        if "autopilot_def" in payload and payload.get("autopilot_def") is None:
            return None
        return copy.deepcopy(payload)
    return None


def load_reused_autopilot(
    reuse_dir: str | Path, seed: int
) -> tuple[dict[str, Any] | None, str | None, Path | None]:
    """``--reuse-dir`` içinden tohumun kayıtlı ``autopilot_def``'ini okur.

    Returns:
        ``(autopilot_def, error, source_path)``; başarısızsa ilk ikisinden biri
        None ve Türkçe hata metni dolu olur.
    """
    directory = Path(reuse_dir)
    if not directory.is_dir():
        return None, f"reuse-dir bulunamadı: {directory}", None
    candidates: list[Path] = []
    for name in (
        f"seed_{int(seed)}.json",
        f"ap_{int(seed)}.json",
        f"autopilot_{int(seed)}.json",
        f"{int(seed)}.json",
    ):
        path = directory / name
        if path.is_file() and path not in candidates:
            candidates.append(path)
    for path in sorted(directory.glob(f"*{int(seed)}*.json")):
        if path.is_file() and path not in candidates:
            candidates.append(path)
    # Kapı JSON'u doğrudan reuse-dizini olarak verilebilir (autopilots listesi).
    for path in sorted(directory.glob("*gate*.json")) + [directory / "w12_2_autopilot_gate.json"]:
        if path.is_file() and path not in candidates:
            candidates.append(path)
    errors: list[str] = []
    for path in candidates:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{path.name}: okunamadı ({exc})")
            continue
        ap_def = extract_autopilot_def(payload, seed)
        if ap_def:
            return ap_def, None, path
        errors.append(f"{path.name}: autopilot_def yok/boş")
    detail = f" ({'; '.join(errors[:3])})" if errors else ""
    return (
        None,
        f"seed {int(seed)} için kayıtlı autopilot_def JSON bulunamadı: {directory}{detail}",
        None,
    )


def save_autopilot_def(path: str | Path, autopilot_def: Mapping[str, Any]) -> Path:
    """``autopilot_def``'i JSON olarak diske yazar (reuse dizini için)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(autopilot_def), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target


# --------------------------------------------------------------------------- CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="w12_2_autopilot_gate.py",
        description=(
            "W12.2 ara kapı: farklı tohumlarla üretilen 5 otopilotun her biri taban "
            "gövdede 40 uçuşta en az 38 tam başarı almalı. Varsayılan tohumlar "
            "KAPI 3 seed 47'nin 5 nesil sentez tohumlarıdır (1040–1044). "
            "Çıkış: 0 geçti, 1 kaldı, 2 kullanım hatası."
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
        help=f"virgülle ayrılmış uçuş havuzu tohumları (varsayılan {DEFAULT_GATE_SEEDS})",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"gate tohumu başına senaryo/uçuş sayısı (varsayılan {DEFAULT_COUNT})",
    )
    parser.add_argument(
        "--min-full",
        type=int,
        default=DEFAULT_MIN_FULL,
        help=f"otopilot başına en az tam başarı sayısı (varsayılan {DEFAULT_MIN_FULL})",
    )
    parser.add_argument(
        "--aircraft",
        default=DEFAULT_AIRCRAFT,
        help=(
            "taban gövde tanımı (varsayılan example = default_aircraft_definition(); "
            "baseline_gate.aircraft_definition mantığı)"
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="uçuş işçi sayısı (varsayılan baseline_gate.default_workers: min(cpu−4, uçuş))",
    )
    parser.add_argument(
        "--json",
        default=None,
        help=f"JSON çıktı yolu (varsayılan {DEFAULT_JSON_RELPATH})",
    )
    parser.add_argument(
        "--min-autopilots",
        type=int,
        default=DEFAULT_MIN_AUTOPILOTS,
        help=f"en az kaç otopilot kaydı gerekli (varsayılan {DEFAULT_MIN_AUTOPILOTS})",
    )
    parser.add_argument(
        "--reuse-dir",
        type=Path,
        default=None,
        help=(
            "daha önce kaydedilmiş autopilot_def JSON dizini (verilirse sentez "
            "atlanır; seed_<S>.json / ap_<S>.json / <S>.json / *<S>*.json)"
        ),
    )
    return parser


def _default_synthesize(
    aircraft_def: dict[str, Any], base_autopilot: dict[str, Any], *, seed: int = 0
) -> dict[str, Any]:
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
        autopilot_def=copy.deepcopy(dict(autopilot_def)) if autopilot_def is not None else None,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    synthesize_fn: Callable[..., dict[str, Any]] | None = None,
    run_flights_fn: Callable[..., list[dict[str, Any]]] | None = None,
    scenarios_fn: Callable[..., list[dict[str, Any]]] | None = None,
    aircraft_definition_fn: Callable[[str], dict[str, Any]] | None = None,
    base_autopilot_fn: Callable[[], dict[str, Any]] | None = None,
) -> int:
    """CLI girişi: 0 kapı geçti, 1 kaldı, 2 kullanım hatası.

    Test enjeksiyonu: ``synthesize_fn(aircraft_def, base_autopilot, seed=...)``,
    ``run_flights_fn(scenarios, aircraft_def, workers=..., autopilot_def=...)``,
    ``scenarios_fn(count, seed=...)``, ``aircraft_definition_fn(name)``,
    ``base_autopilot_fn()``. Verilmezse gerçek A2 sentezi / JSBSim uçuşları
    kullanılır (tembel içe aktarma).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        seeds = parse_int_list(args.seeds, name="seeds")
        gate_seeds = parse_int_list(args.gate_seeds, name="gate-seeds")
    except ValueError as exc:
        parser.error(str(exc))
    if int(args.count) < 1:
        parser.error("--count en az 1 olmalı")
    if int(args.min_full) < 0:
        parser.error("--min-full negatif olamaz")
    if int(args.min_autopilots) < 1:
        parser.error("--min-autopilots en az 1 olmalı")
    if args.workers is not None and int(args.workers) < 1:
        parser.error("--workers en az 1 olmalı")
    reuse_dir = Path(args.reuse_dir) if args.reuse_dir is not None else None
    if reuse_dir is not None and not reuse_dir.is_dir():
        print(f"HATA: --reuse-dir bulunamadı: {reuse_dir}", file=sys.stderr)
        return 2

    count = int(args.count)
    min_full = int(args.min_full)
    min_autopilots = int(args.min_autopilots)
    json_path = Path(args.json) if args.json is not None else DEFAULT_JSON_PATH
    if not json_path.is_absolute():
        json_path = Path.cwd() / json_path
    synthesis_call = synthesize_fn if synthesize_fn is not None else _default_synthesize
    flights_call = run_flights_fn if run_flights_fn is not None else _default_run_flights
    scenarios_call = scenarios_fn if scenarios_fn is not None else _default_scenarios
    definition_call = (
        aircraft_definition_fn if aircraft_definition_fn is not None else _default_aircraft_definition
    )
    ap_default_call = base_autopilot_fn if base_autopilot_fn is not None else _default_base_autopilot
    try:
        base_def = copy.deepcopy(dict(definition_call(str(args.aircraft))))
    except Exception as exc:  # noqa: BLE001 — kullanım/girdi hatası
        print(f"HATA: taban gövde tanımı alınamadı: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    base_fingerprint = fingerprint_definition(base_def)
    save_dir = json_path.parent / "autopilots"
    print(
        f"W12.2 ara kapı (otopilot): uçak={args.aircraft} · taban parmak izi="
        f"{base_fingerprint[:16]} · tohumlar={seeds} · gate tohumları={gate_seeds} · "
        f"count={count} · eşik={min_full} tam · en az {min_autopilots} otopilot"
    )
    if reuse_dir is not None:
        print(f"Reuse dizini: {reuse_dir} (sentez atlanır)")
    total_started = time.perf_counter()
    records: list[dict[str, Any]] = []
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
            ap_def, load_error, reused_path = load_reused_autopilot(reuse_dir, seed)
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
                base_autopilot = ap_default_call()
                result = synthesis_call(
                    copy.deepcopy(base_def), base_autopilot, seed=int(seed)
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
                error = "; ".join(
                    str(reason) for reason in (
                        (result.get("reasons") if isinstance(result, dict) else None) or []
                    )[:3]
                ) or "sentez başarısız"
        brief = synthesis_brief(result, seed=seed, elapsed_s=synth_elapsed)
        if ap_def is None or error is not None:
            brief["ok"] = False
            if error and error not in brief.get("reasons", []):
                brief.setdefault("reasons", []).append(error)
            record = compose_autopilot_record(
                seed=seed,
                synthesis=brief,
                autopilot_def=None,
                per_seed=[],
                min_full=min_full,
                elapsed_s=time.perf_counter() - seed_started,
                error=error or "sentez başarısız / autopilot_def yok",
            )
            print(
                f"[{index}/{len(seeds)}] seed {seed}: SENTEZ BAŞARISIZ — {record.get('error')}",
                flush=True,
            )
            records.append(record)
            continue
        if reuse_dir is None:
            saved = save_autopilot_def(save_dir / f"seed_{seed}.json", ap_def)
            print(f"  autopilot_def kaydedildi: {saved}")
        elif reused_path is not None:
            print(f"  autopilot_def reuse: {reused_path}")
        per_seed: list[dict[str, Any]] = []
        gate_elapsed = 0.0
        gate_error: str | None = None
        for gate_seed in gate_seeds:
            gate_started = time.perf_counter()
            try:
                scenarios = list(scenarios_call(count, seed=int(gate_seed)))
                workers_eff = effective_workers(args.workers, len(scenarios))
                summaries = flights_call(
                    scenarios,
                    copy.deepcopy(base_def),
                    workers=workers_eff,
                    autopilot_def=copy.deepcopy(ap_def),
                )
                seed_block = summarize_gate_seed(gate_seed, summaries, len(scenarios))
                seed_block["elapsed_s"] = round(time.perf_counter() - gate_started, 3)
                per_seed.append(seed_block)
                print(
                    f"  gate tohumu {gate_seed}: full {seed_block['full']}/{seed_block['flights']} "
                    f"· partial {seed_block['partial']} · failure {seed_block['failure']} "
                    f"· HL {seed_block.get('hard_landing_count', 0)} · GA "
                    f"{seed_block.get('goaround_count', 0)} "
                    f"({seed_block['elapsed_s']:.1f} sn)",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001 — gate hatası kayda geçer
                gate_error = f"gate tohumu {gate_seed} hatası: {type(exc).__name__}: {exc}"
                print(f"  {gate_error}", flush=True)
                break
            finally:
                gate_elapsed += time.perf_counter() - gate_started
        if gate_error is not None:
            record = compose_autopilot_record(
                seed=seed,
                synthesis=brief,
                autopilot_def=ap_def,
                per_seed=[],
                min_full=min_full,
                elapsed_s=time.perf_counter() - seed_started,
                error=gate_error,
            )
        else:
            record = compose_autopilot_record(
                seed=seed,
                synthesis=brief,
                autopilot_def=ap_def,
                per_seed=per_seed,
                min_full=min_full,
                elapsed_s=time.perf_counter() - seed_started,
            )
            record["gate"]["elapsed_s"] = round(gate_elapsed, 3)
        gate = record["gate"]
        print(
            f"[{index}/{len(seeds)}] seed {seed}: {gate['full']}/{gate['flights']} tam · "
            f"{'GEÇTİ' if gate['passed'] else 'KALDI'} "
            f"({time.perf_counter() - seed_started:.1f} sn)",
            flush=True,
        )
        records.append(record)
    overall = evaluate_overall_gate(records, min_autopilots=min_autopilots)
    payload: dict[str, Any] = {
        "schema": GATE_SCHEMA,
        "generated_at": _utc_now(),
        "aircraft": str(args.aircraft),
        "base_fingerprint": base_fingerprint,
        "seeds": [int(seed) for seed in seeds],
        "gate_seeds": [int(seed) for seed in gate_seeds],
        "count": count,
        "min_full": min_full,
        "min_autopilots": min_autopilots,
        "workers": args.workers,
        "reuse_dir": str(reuse_dir) if reuse_dir is not None else None,
        "passed": bool(overall["passed"]),
        "reason": str(overall["reason"]),
        "passed_autopilots": int(overall["passed_autopilots"]),
        "failed_autopilots": int(overall["failed_autopilots"]),
        "total_autopilots": int(overall["total_autopilots"]),
        "autopilots": records,
        "elapsed_s": round(time.perf_counter() - total_started, 3),
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"W12.2 ara kapı: {'GEÇTİ' if payload['passed'] else 'KALDI'} — {payload['reason']}"
    )
    print(
        f"JSON: {json_path} · süre {payload['elapsed_s']:.1f} sn · "
        f"geçen otopilot {payload['passed_autopilots']}/{payload['total_autopilots']}"
    )
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
