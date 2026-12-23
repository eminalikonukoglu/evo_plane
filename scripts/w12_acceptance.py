"""W12 D4 — son denetim (KAPI 4) kabul aracı.

Bir veya iki w12 evrim koşusunun şampiyonunu **tek bir son denetim havuzunda**
(``gen_mission_scenarios(count, seed=9000)`` → ``m9000-000000 … m9000-000099``;
plan §2: 9000–9099 tohum bandı YALNIZ burada, bir kez kullanılır) tabana karşı
sınar. Tüm konfigürasyonlar aynı senaryolarda (CRN) slim ``run0.run_generation``
ile koşulur: ``use_twin_commands=True, write_telemetry=False,
write_snapshot=False, screen=False``.

Konfigürasyonlar (uçuş sırası):

1. ``baseline`` — ``default_aircraft_definition()`` + ``DEFAULT_AUTOPILOT_DEF``.
2. ``champion`` — birincil koşunun şampiyonu (gövde + otopilot).
3. ``champion_airframe_only`` — şampiyon **gövde** + ``DEFAULT_AUTOPILOT_DEF``
   (birlikte tasarım kanıtı: yeni gövde + eski otopilot).
4. ``second_champion`` — ikinci evrim tohumu koşusunun şampiyonu (yalnız
   ``--second-run-root`` verilirse; tekrarlanabilirlik).

KAPI 4 kriterleri (``evaluate_acceptance``; saf fonksiyon, uçuşsuz test edilir):

* **Güvenlik** — şampiyonun geçerli uçuşlarda tam başarı oranı
  ``full_rate ≥ 0.97`` (``infra_failure`` satırları dışarıda) **ve**
  ``selection_w12.evaluate_safety(champion, baseline)["ok"]`` (kaza / sert iniş
  artışı, iniş G p90 > 3,0 G, temas hızı hatası, hız takibi vetoları yok).
  Tabanın kendi tam başarı oranı da raporlanır.
* **Performans** — ``selection_w12.evaluate_promotion(champion, baseline,
  bootstrap_samples=2000)``: ``fuel_rel_delta ≤ −0.05`` (mil başına yakıt en az
  %5 düşük; negatif = şampiyon daha az yakıt) **ve** ``fuel_ci95[1] < 0``
  (GA %95 sıfırı içermiyor). **Not:** ``n=count=100 < 250`` olduğundan
  ``decision`` ``need_more`` (hedef 250) çıkabilir; kabul kriteri
  ``fuel_rel_delta`` + GA üst sınırıdır, ``decision`` DEĞİLDİR.
* **Birlikte tasarım kanıtı** — ``champion_airframe_only`` koşusu verilmişse:
  ``champion`` vs ``champion_airframe_only`` için yakıt medyanı daha düşük
  (ya da ``evaluate_promotion`` ``fuel_rel_delta < 0``) **ve** tam başarı oranı
  ``≥``, kaza sayısı ``≤``, sert iniş sayısı ``≤`` → ``codesign.ok``.
* **Tekrarlanabilirlik** — ``second_champion`` koşusu verilmişse: ikinci
  şampiyon tabana karşı ``fuel_rel_delta < 0`` **ve** ``fuel_ci95[1] < 0``
  **ve** (``evaluate_safety`` ok **ya da** tam başarı oranı tabandan düşük
  değil) → ``reproducibility.ok``. Eşik %5 değil, yalnız "tabanı geçme"dir
  (``fuel_rel_delta < 0`` + GA).

Eksik koşu **atlanamaz**: ``airframe_only_rows=None`` → ``codesign=None``,
``second_champion_rows=None`` → ``reproducibility=None``; her ikisi de
``gate4_passed=False`` ve ``failures`` içinde açık Türkçe satır üretir.
``gate4_passed`` dört kriterin de ``ok`` olmasıdır.

Çıkış kodları: 0 KAPI 4 geçti, 1 kaldı, 2 kullanım/girdi hatası.

Örnek::

    python scripts/w12_acceptance.py --run-root artifacts/w12_gate4 \\
        --second-run-root artifacts/w12_gate4_seed44 --seed 9000 --count 100 \\
        --workers 24 --json artifacts/w12_gate4/w12_acceptance.json

Kod sahipliği: A5 (``scripts/*``, ``tests/*``). Ağır bağımlılıklar
(``airframe``, ``runner_jsbsim``, ``scenarios``, ``orchestrator.run0``) yalnız
``main`` içinde tembel içe aktarılır; ``--help`` ve kullanım hataları hızlıdır.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import statistics
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

__all__ = [
    "ACCEPTANCE_SCHEMA",
    "AUDIT_SEED_MAX",
    "AUDIT_SEED_MIN",
    "CONFIG_AIRFRAME_ONLY",
    "CONFIG_BASELINE",
    "CONFIG_CHAMPION",
    "CONFIG_ORDER",
    "CONFIG_SECOND_CHAMPION",
    "DEFAULT_BASELINE",
    "DEFAULT_COUNT",
    "DEFAULT_SEED",
    "MIN_FUEL_REL_REDUCTION",
    "MIN_FULL_RATE",
    "AcceptanceError",
    "evaluate_acceptance",
    "load_champion",
    "main",
    "summarize_config",
    "write_json",
]

ACCEPTANCE_SCHEMA: str = "w12_acceptance/1"
AUDIT_SEED_MIN: int = 9000
AUDIT_SEED_MAX: int = 9099
DEFAULT_SEED: int = 9000
DEFAULT_COUNT: int = 100
DEFAULT_BASELINE: str = "example"
MIN_FULL_RATE: float = 0.97
MIN_FUEL_REL_REDUCTION: float = 0.05
BOOTSTRAP_SAMPLES: int = 2000

CONFIG_BASELINE: str = "baseline"
CONFIG_CHAMPION: str = "champion"
CONFIG_AIRFRAME_ONLY: str = "champion_airframe_only"
CONFIG_SECOND_CHAMPION: str = "second_champion"
CONFIG_ORDER: tuple[str, ...] = (
    CONFIG_BASELINE,
    CONFIG_CHAMPION,
    CONFIG_AIRFRAME_ONLY,
    CONFIG_SECOND_CHAMPION,
)

_EPS: float = 1e-12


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


def _fmt(value: Any, spec: str) -> str:
    """Sayıyı ``spec`` ile biçimlendirir; ``None`` → ``—``."""
    number = _finite(value)
    return "—" if number is None else format(number, spec)


def _fmt_ci(ci: Any) -> str:
    """``[lo, hi]`` güven aralığını biçimlendirir; yoksa ``—``."""
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        return "—"
    lo = _finite(ci[0])
    hi = _finite(ci[1])
    if lo is None or hi is None:
        return "—"
    return f"[{lo:+.5f}, {hi:+.5f}]"


def _row_reasons(row: Mapping[str, Any]) -> list[str]:
    """Uçuş özeti satırındaki ``failure_reasons`` listesini güvenle döndürür."""
    reasons = row.get("failure_reasons")
    if isinstance(reasons, (list, tuple)):
        return [str(reason) for reason in reasons]
    return []


def _is_crash(row: Mapping[str, Any]) -> bool:
    """Kaza tanımı (W10 ``_crash_count`` / W12 ``_is_crash`` ile aynı)."""
    return "crash" in _row_reasons(row) or bool(row.get("crash_cause"))


def _is_hard_landing(row: Mapping[str, Any]) -> bool:
    """Sert iniş tanımı (W10 ``_hard_landing_count`` / W12 ``_is_hard_landing``)."""
    return "hard_landing" in _row_reasons(row)


def _row_outcome(row: Mapping[str, Any]) -> str:
    """Satırın ``outcome`` değeri (küçük harf, kırpılmış); yoksa boş dize."""
    outcome = row.get("outcome")
    return outcome.strip().lower() if isinstance(outcome, str) else ""


def _row_fuel_per_nm(row: Mapping[str, Any]) -> float | None:
    """Satırın mil başına yakıtı (kg/nm): ``fuel_per_nm_kg`` yoksa türetir."""
    direct = _nonneg(row.get("fuel_per_nm_kg"))
    if direct is not None:
        return direct
    fuel = _nonneg(row.get("fuel_used_kg"))
    distance = _finite(row.get("distance_nm"))
    if fuel is not None and distance is not None and distance > 0.0:
        return fuel / distance
    return None


def _second_highest(values: Sequence[float]) -> float | None:
    """W10 ``second_highest`` (geçerli ≥ 0, sonlu değerlerin 2. en büyüğü)."""
    from orchestrator.selection import second_highest

    result = second_highest(values)
    return None if result is None else float(result)


def _selection_api() -> tuple[Any, Any, str]:
    """``selection_w12`` değerlendirme fonksiyonlarını ve sürümünü döndürür."""
    from orchestrator import selection_w12

    return (
        selection_w12.evaluate_safety,
        selection_w12.evaluate_promotion,
        str(selection_w12.SCORE_VERSION),
    )


def _score_version() -> str:
    """Beklenen skor sürümü (``w12-v1``)."""
    return _selection_api()[2]


def _meta_from_rows(rows: Sequence[Any]) -> dict[str, Any] | None:
    """Satırlardaki ``empty_kg`` alanından terfi meta sözlüğü üretir (varsa)."""
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        value = _nonneg(row.get("empty_kg"))
        if value is not None and value > 0.0:
            return {"empty_kg": float(value)}
    return None


def summarize_config(rows: Sequence[Any]) -> dict[str, Any]:
    """Bir konfigürasyonun uçuş özeti satırlarından kabul özeti üretir.

    ``infra_failure: True`` satırlar dışarıda kalır (``n_infra_excluded``);
    sözlük olmayan satırlar yok sayılır. Dönüş anahtarları: ``full``,
    ``partial``, ``failure``, ``full_rate``, ``crash_count``,
    ``hard_landing_count``, ``max_g_land_p90`` (W10 ``second_highest``;
    ``max_g_land`` yoksa ``max_g`` yedeği), ``td_speed_error_abs_median_kt``,
    ``fuel_per_nm_kg_median``, ``flights``, ``n_infra_excluded``.
    """
    valid: list[Mapping[str, Any]] = []
    n_infra = 0
    for row in rows or []:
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
    hard = 0
    fuel_values: list[float] = []
    td_values: list[float] = []
    land_values: list[float] = []
    g_values: list[float] = []
    for row in valid:
        outcome = _row_outcome(row)
        if outcome == "full_success":
            full += 1
        elif outcome == "partial_success":
            partial += 1
        else:
            failure += 1
        if _is_crash(row):
            crash += 1
        if _is_hard_landing(row):
            hard += 1
        fuel = _row_fuel_per_nm(row)
        if fuel is not None:
            fuel_values.append(float(fuel))
        td = _finite(row.get("td_speed_error_kt"))
        if td is not None:
            td_values.append(abs(td))
        land = _nonneg(row.get("max_g_land"))
        if land is not None:
            land_values.append(float(land))
        g_load = _nonneg(row.get("max_g"))
        if g_load is not None:
            g_values.append(float(g_load))
    land_p90 = _second_highest(land_values)
    if land_p90 is None:
        land_p90 = _second_highest(g_values)
    total = len(valid)
    return {
        "full": int(full),
        "partial": int(partial),
        "failure": int(failure),
        "full_rate": (float(full) / float(total)) if total else 0.0,
        "crash_count": int(crash),
        "hard_landing_count": int(hard),
        "max_g_land_p90": None if land_p90 is None else float(land_p90),
        "td_speed_error_abs_median_kt": (
            float(statistics.median(td_values)) if td_values else None
        ),
        "fuel_per_nm_kg_median": (
            float(statistics.median(fuel_values)) if fuel_values else None
        ),
        "flights": int(total),
        "n_infra_excluded": int(n_infra),
    }


# --------------------------------------------------------------------------- saf değerlendirme


def evaluate_acceptance(
    baseline_rows: Sequence[Mapping[str, Any]],
    champion_rows: Sequence[Mapping[str, Any]],
    airframe_only_rows: Sequence[Mapping[str, Any]] | None = None,
    second_champion_rows: Sequence[Mapping[str, Any]] | None = None,
    *,
    seed: int = DEFAULT_SEED,
    count: int = DEFAULT_COUNT,
) -> dict[str, Any]:
    """KAPI 4 kabul kriterlerini uçuş özeti satırlarından (uçuşsuz) değerlendirir.

    Args:
        baseline_rows: Taban konfigürasyonun (``default_aircraft_definition()``
            + ``DEFAULT_AUTOPILOT_DEF``) son denetim havuzu satırları.
        champion_rows: Birincil koşu şampiyonunun (gövde + otopilot) satırları.
        airframe_only_rows: Şampiyon gövde + ``DEFAULT_AUTOPILOT_DEF`` satırları
            (birlikte tasarım kanıtı). ``None`` → ``criteria["codesign"]=None``
            ve ``gate4_passed=False`` (kriter atlanamaz).
        second_champion_rows: İkinci evrim tohumu şampiyonunun satırları
            (tekrarlanabilirlik). ``None`` → ``criteria["reproducibility"]=None``
            ve ``gate4_passed=False`` (kriter atlanamaz).
        seed: Raporlanan denetim tohumu (CLI 9000–9099 bandını zorunlu kılar).
        count: Raporlanan senaryo/uçuş sayısı.

    Kriterler:

    * **safety** — ``champion`` geçerli uçuşlarda ``full_rate ≥ 0,97`` **ve**
      ``evaluate_safety(champion_rows, baseline_rows)["ok"]`` (veto yok).
    * **performance** — ``evaluate_promotion(champion_rows, baseline_rows,
      bootstrap_samples=2000)``: ``fuel_rel_delta ≤ −0,05`` **ve**
      ``fuel_ci95[1] < 0``. ``n=count`` 250'den küçükse ``decision``
      ``"need_more"`` olabilir; kabul kriteri ``decision`` değil,
      ``fuel_rel_delta`` + GA üst sınırıdır.
    * **codesign** — ``champion`` vs ``champion_airframe_only``: yakıt medyanı
      daha düşük (ya da ``evaluate_promotion`` ``fuel_rel_delta < 0``) **ve**
      tam başarı oranı ``≥``, kaza sayısı ``≤``, sert iniş sayısı ``≤``.
    * **reproducibility** — ``second_champion`` vs ``baseline``:
      ``fuel_rel_delta < 0`` **ve** ``fuel_ci95[1] < 0`` **ve**
      (``evaluate_safety`` ok **ya da** ikinci şampiyonun tam başarı oranı
      tabandan düşük değil).

    Returns:
        Sözlük: ``schema`` (``"w12_acceptance/1"``), ``score_version``
        (``"w12-v1"``), ``seed``, ``count``, ``configs`` (``baseline``,
        ``champion``; verilmişse ``champion_airframe_only``,
        ``second_champion`` — her biri :func:`summarize_config` sözlüğü),
        ``criteria`` (``safety``, ``performance``, ``codesign``,
        ``reproducibility`` — son ikisi koşu yoksa ``None``), ``gate4_passed``
        (dört kriter de ``ok``), ``failures`` (Türkçe başarısızlık satırları),
        ``thresholds`` (sabit eşikler ve kural metinleri), ``generated_at``
        (UTC ISO-8601).
    """
    evaluate_safety, evaluate_promotion, score_version = _selection_api()
    base_rows: list[Any] = list(baseline_rows) if baseline_rows is not None else []
    champ_rows: list[Any] = list(champion_rows) if champion_rows is not None else []
    af_rows: list[Any] | None = (
        None if airframe_only_rows is None else list(airframe_only_rows)
    )
    sec_rows: list[Any] | None = (
        None if second_champion_rows is None else list(second_champion_rows)
    )

    configs: dict[str, dict[str, Any]] = {
        CONFIG_BASELINE: summarize_config(base_rows),
        CONFIG_CHAMPION: summarize_config(champ_rows),
    }
    if af_rows is not None:
        configs[CONFIG_AIRFRAME_ONLY] = summarize_config(af_rows)
    if sec_rows is not None:
        configs[CONFIG_SECOND_CHAMPION] = summarize_config(sec_rows)
    base = configs[CONFIG_BASELINE]
    champ = configs[CONFIG_CHAMPION]
    base_meta = _meta_from_rows(base_rows)
    champ_meta = _meta_from_rows(champ_rows)
    failures: list[str] = []

    # 1) Güvenlik: tam başarı ≥ %97 ve tabana karşı veto yok.
    safety = evaluate_safety(champ_rows, base_rows)
    full_rate_ok = bool(
        champ["flights"] > 0 and champ["full_rate"] >= MIN_FULL_RATE - _EPS
    )
    safety_ok = bool(full_rate_ok and safety.get("ok"))
    if not full_rate_ok:
        failures.append(
            f"güvenlik: şampiyon tam başarı oranı %{champ['full_rate'] * 100.0:.1f} < "
            f"%{MIN_FULL_RATE * 100.0:.0f} ({champ['full']}/{champ['flights']})"
        )
    if not safety.get("ok"):
        vetoes = [str(code) for code in (safety.get("vetoes") or [])]
        if vetoes:
            failures.append(
                "güvenlik: şampiyon tabana karşı veto aldı: " + ", ".join(vetoes)
            )
        else:
            failures.append(
                "güvenlik: tabanla eşleşen geçerli uçuş çifti yok (güvenlik doğrulanamadı)"
            )
    safety_block: dict[str, Any] = {
        "ok": safety_ok,
        "full_rate_ok": full_rate_ok,
        "min_full_rate": MIN_FULL_RATE,
        "full": champ["full"],
        "flights": champ["flights"],
        "full_rate": champ["full_rate"],
        "n_infra_excluded": champ["n_infra_excluded"],
        "baseline_full": base["full"],
        "baseline_flights": base["flights"],
        "baseline_full_rate": base["full_rate"],
        "safety_ok": bool(safety.get("ok")),
        "safety_status": safety.get("status"),
        "vetoes": [str(code) for code in (safety.get("vetoes") or [])],
        "n_pairs": int(safety.get("n_rows", 0)),
        "checks": safety.get("checks") or {},
    }

    # 2) Performans: yakıt rel. düşüş ≤ −%5 ve GA%95 üst sınırı < 0.
    promotion = evaluate_promotion(
        champ_rows,
        base_rows,
        candidate_meta=champ_meta,
        incumbent_meta=base_meta,
        bootstrap_samples=BOOTSTRAP_SAMPLES,
    )
    raw_rel = promotion.get("fuel_rel_delta")
    fuel_rel = None if raw_rel is None else float(raw_rel)
    raw_ci = promotion.get("fuel_ci95")
    fuel_ci: list[float] | None = (
        [float(raw_ci[0]), float(raw_ci[1])]
        if isinstance(raw_ci, (list, tuple)) and len(raw_ci) == 2
        else None
    )
    fuel_ok = bool(fuel_rel is not None and fuel_rel <= -MIN_FUEL_REL_REDUCTION + _EPS)
    ci_ok = bool(fuel_ci is not None and fuel_ci[1] < 0.0)
    performance_ok = bool(fuel_ok and ci_ok)
    if fuel_rel is None:
        failures.append(
            "performans: eşleşmiş geçerli yakıt çifti yok (fuel_rel_delta=None)"
        )
    else:
        if not fuel_ok:
            failures.append(
                f"performans: mil başına yakıt düşüşü yetersiz: "
                f"fuel_rel_delta={fuel_rel:+.4f} (gereken ≤ "
                f"{-MIN_FUEL_REL_REDUCTION:+.2f}; en az "
                f"%{MIN_FUEL_REL_REDUCTION * 100.0:.0f} düşük)"
            )
        if fuel_ci is None:
            failures.append(
                "performans: yakıt güven aralığı hesaplanamadı (fuel_ci95=None)"
            )
        elif not ci_ok:
            failures.append(
                f"performans: yakıt GA %95 sıfırı içeriyor: fuel_ci95=[{fuel_ci[0]:+.5f}, "
                f"{fuel_ci[1]:+.5f}] (üst sınır < 0 değil)"
            )
    n_pairs_perf = int(promotion.get("n_pairs", 0))
    performance_block: dict[str, Any] = {
        "ok": performance_ok,
        "fuel_ok": fuel_ok,
        "ci_ok": ci_ok,
        "fuel_rel_delta": fuel_rel,
        "fuel_ci95": fuel_ci,
        "fuel_delta_kg_per_nm": promotion.get("fuel_delta_kg_per_nm"),
        "n_pairs": n_pairs_perf,
        "n_fuel_pairs": int(promotion.get("n_fuel_pairs", 0)),
        "fuel_candidate_mean_kg_per_nm": promotion.get("fuel_candidate_mean_kg_per_nm"),
        "fuel_incumbent_mean_kg_per_nm": promotion.get("fuel_incumbent_mean_kg_per_nm"),
        "fuel_per_nm_kg_median_champion": champ["fuel_per_nm_kg_median"],
        "fuel_per_nm_kg_median_baseline": base["fuel_per_nm_kg_median"],
        "decision": promotion.get("decision"),
        "next_n": promotion.get("next_n"),
        "veto_reasons": [str(code) for code in (promotion.get("veto_reasons") or [])],
        "reasons": [str(line) for line in (promotion.get("reasons") or [])],
        "bootstrap_samples": BOOTSTRAP_SAMPLES,
        "min_fuel_rel_reduction": MIN_FUEL_REL_REDUCTION,
        "ci_upper_lt": 0.0,
        "note": (
            f"n_pairs={n_pairs_perf} < 250 olduğunda decision 'need_more' olabilir; "
            "kabul kriteri fuel_rel_delta ve GA üst sınırıdır, decision değildir."
        ),
    }

    # 3) Birlikte tasarım kanıtı: şampiyon vs yeni gövde + eski otopilot.
    codesign_block: dict[str, Any] | None = None
    if af_rows is None:
        failures.append(
            "birlikte tasarım kanıtı yok: champion_airframe_only "
            "(şampiyon gövde + eski otopilot) koşusu yok"
        )
    else:
        af = configs[CONFIG_AIRFRAME_ONLY]
        af_promo = evaluate_promotion(
            champ_rows,
            af_rows,
            candidate_meta=champ_meta,
            incumbent_meta=_meta_from_rows(af_rows),
            bootstrap_samples=BOOTSTRAP_SAMPLES,
        )
        raw_af_rel = af_promo.get("fuel_rel_delta")
        af_rel = None if raw_af_rel is None else float(raw_af_rel)
        raw_af_ci = af_promo.get("fuel_ci95")
        af_ci: list[float] | None = (
            [float(raw_af_ci[0]), float(raw_af_ci[1])]
            if isinstance(raw_af_ci, (list, tuple)) and len(raw_af_ci) == 2
            else None
        )
        champ_fuel = champ["fuel_per_nm_kg_median"]
        af_fuel = af["fuel_per_nm_kg_median"]
        median_better = bool(
            champ_fuel is not None and af_fuel is not None and champ_fuel < af_fuel
        )
        delta_better = bool(af_rel is not None and af_rel < 0.0)
        fuel_better = bool(median_better or delta_better)
        full_rate_ok_co = bool(
            champ["flights"] > 0 and champ["full_rate"] >= af["full_rate"] - _EPS
        )
        crash_ok = bool(champ["crash_count"] <= af["crash_count"])
        hard_ok = bool(champ["hard_landing_count"] <= af["hard_landing_count"])
        safety_not_worse = bool(full_rate_ok_co and crash_ok and hard_ok)
        codesign_ok = bool(fuel_better and safety_not_worse)
        if not fuel_better:
            failures.append(
                "birlikte tasarım: şampiyon (yeni gövde + yeni otopilot) yeni gövde + eski "
                f"otopilottan yakıtça üstün değil (medyan {_fmt(champ_fuel, '.4f')} vs "
                f"{_fmt(af_fuel, '.4f')} kg/nm; fuel_rel_delta={_fmt(af_rel, '+.4f')})"
            )
        if not safety_not_worse:
            failures.append(
                "birlikte tasarım: şampiyon yeni gövde + eski otopilota göre güvenlik/başarıda "
                f"geride (tam başarı %{champ['full_rate'] * 100.0:.1f} vs "
                f"%{af['full_rate'] * 100.0:.1f}; kaza {champ['crash_count']} vs "
                f"{af['crash_count']}; sert iniş {champ['hard_landing_count']} vs "
                f"{af['hard_landing_count']})"
            )
        codesign_block = {
            "ok": codesign_ok,
            "fuel_better": fuel_better,
            "median_better": median_better,
            "delta_better": delta_better,
            "fuel_median_champion": champ_fuel,
            "fuel_median_airframe_only": af_fuel,
            "fuel_rel_delta_vs_airframe_only": af_rel,
            "fuel_ci95_vs_airframe_only": af_ci,
            "fuel_delta_kg_per_nm_vs_airframe_only": af_promo.get("fuel_delta_kg_per_nm"),
            "n_pairs": int(af_promo.get("n_pairs", 0)),
            "n_fuel_pairs": int(af_promo.get("n_fuel_pairs", 0)),
            "safety_not_worse": safety_not_worse,
            "full_rate_ok": full_rate_ok_co,
            "crash_ok": crash_ok,
            "hard_landing_ok": hard_ok,
            "full_rate_champion": champ["full_rate"],
            "full_rate_airframe_only": af["full_rate"],
            "crash_count_champion": champ["crash_count"],
            "crash_count_airframe_only": af["crash_count"],
            "hard_landing_count_champion": champ["hard_landing_count"],
            "hard_landing_count_airframe_only": af["hard_landing_count"],
            "decision_vs_airframe_only": af_promo.get("decision"),
            "reasons": [str(line) for line in (af_promo.get("reasons") or [])],
        }

    # 4) Tekrarlanabilirlik: ikinci evrim şampiyonu tabanı geçiyor mu?
    repro_block: dict[str, Any] | None = None
    if sec_rows is None:
        failures.append(
            "ikinci evrim tohumu koşusu yok: --second-run-root verilmedi "
            "(tekrarlanabilirlik doğrulanamadı; kriter atlanamaz)"
        )
    else:
        sec = configs[CONFIG_SECOND_CHAMPION]
        sec_promo = evaluate_promotion(
            sec_rows,
            base_rows,
            candidate_meta=_meta_from_rows(sec_rows),
            incumbent_meta=base_meta,
            bootstrap_samples=BOOTSTRAP_SAMPLES,
        )
        sec_safety = evaluate_safety(sec_rows, base_rows)
        raw_sec_rel = sec_promo.get("fuel_rel_delta")
        sec_rel = None if raw_sec_rel is None else float(raw_sec_rel)
        raw_sec_ci = sec_promo.get("fuel_ci95")
        sec_ci: list[float] | None = (
            [float(raw_sec_ci[0]), float(raw_sec_ci[1])]
            if isinstance(raw_sec_ci, (list, tuple)) and len(raw_sec_ci) == 2
            else None
        )
        rep_fuel_ok = bool(sec_rel is not None and sec_rel < 0.0)
        rep_ci_ok = bool(sec_ci is not None and sec_ci[1] < 0.0)
        full_not_worse = bool(
            sec["flights"] > 0 and sec["full_rate"] >= base["full_rate"] - _EPS
        )
        raw_safety_ok = bool(sec_safety.get("ok"))
        rep_safety_ok = bool(raw_safety_ok or full_not_worse)
        repro_ok = bool(rep_fuel_ok and rep_ci_ok and rep_safety_ok)
        sec_vetoes = [str(code) for code in (sec_safety.get("vetoes") or [])]
        if not rep_fuel_ok:
            failures.append(
                "tekrarlanabilirlik: ikinci şampiyon tabanı yakıtça geçemiyor "
                f"(fuel_rel_delta={_fmt(sec_rel, '+.4f')} ≥ 0)"
            )
        if sec_ci is None:
            failures.append(
                "tekrarlanabilirlik: yakıt güven aralığı hesaplanamadı (fuel_ci95=None)"
            )
        elif not rep_ci_ok:
            failures.append(
                f"tekrarlanabilirlik: yakıt GA %95 sıfırı içeriyor: "
                f"fuel_ci95=[{sec_ci[0]:+.5f}, {sec_ci[1]:+.5f}] (üst sınır < 0 değil)"
            )
        if not rep_safety_ok:
            detail = ", ".join(sec_vetoes) if sec_vetoes else str(
                sec_safety.get("status", "unverified")
            )
            failures.append(
                "tekrarlanabilirlik: ikinci şampiyon güvenlikte tabanın gerisinde "
                f"(vetolar: {detail}; tam başarı %{sec['full_rate'] * 100.0:.1f} vs "
                f"%{base['full_rate'] * 100.0:.1f})"
            )
        repro_block = {
            "ok": repro_ok,
            "fuel_ok": rep_fuel_ok,
            "ci_ok": rep_ci_ok,
            "safety_ok": raw_safety_ok,
            "safety_not_worse": rep_safety_ok,
            "safety_vetoes": sec_vetoes,
            "safety_status": sec_safety.get("status"),
            "full_rate_not_worse": full_not_worse,
            "fuel_rel_delta": sec_rel,
            "fuel_ci95": sec_ci,
            "fuel_delta_kg_per_nm": sec_promo.get("fuel_delta_kg_per_nm"),
            "fuel_per_nm_kg_median_second_champion": sec["fuel_per_nm_kg_median"],
            "fuel_per_nm_kg_median_baseline": base["fuel_per_nm_kg_median"],
            "n_pairs": int(sec_promo.get("n_pairs", 0)),
            "n_fuel_pairs": int(sec_promo.get("n_fuel_pairs", 0)),
            "full_rate": sec["full_rate"],
            "baseline_full_rate": base["full_rate"],
            "full": sec["full"],
            "flights": sec["flights"],
            "baseline_full": base["full"],
            "baseline_flights": base["flights"],
            "decision": sec_promo.get("decision"),
            "reasons": [str(line) for line in (sec_promo.get("reasons") or [])],
            "criteria": {
                "fuel_rel_delta_lt": 0.0,
                "fuel_ci95_upper_lt": 0.0,
                "safety": "evaluate_safety ok YA DA tam başarı oranı tabandan düşük değil",
            },
        }

    gate4_passed = bool(
        safety_ok
        and performance_ok
        and codesign_block is not None
        and codesign_block["ok"]
        and repro_block is not None
        and repro_block["ok"]
    )
    return {
        "schema": ACCEPTANCE_SCHEMA,
        "score_version": score_version,
        "seed": int(seed),
        "count": int(count),
        "configs": configs,
        "criteria": {
            "safety": safety_block,
            "performance": performance_block,
            "codesign": codesign_block,
            "reproducibility": repro_block,
        },
        "gate4_passed": gate4_passed,
        "failures": failures,
        "thresholds": {
            "min_full_rate": MIN_FULL_RATE,
            "min_fuel_rel_reduction": MIN_FUEL_REL_REDUCTION,
            "fuel_ci95_upper_lt": 0.0,
            "bootstrap_samples": BOOTSTRAP_SAMPLES,
            "codesign_rule": (
                "şampiyon yakıt medyanı < champion_airframe_only medyanı (ya da "
                "fuel_rel_delta < 0) VE tam başarı ≥ VE kaza/sert iniş ≤ "
                "champion_airframe_only"
            ),
            "reproducibility_rule": (
                "second_champion vs baseline: fuel_rel_delta < 0 VE GA%95 üst < 0 VE "
                "(evaluate_safety ok YA DA tam başarı oranı tabandan düşük değil)"
            ),
        },
        "generated_at": _utc_now(),
    }


# --------------------------------------------------------------------------- koşu kökü / şampiyon


class AcceptanceError(Exception):
    """Kabul aracı kullanım/girdi hatası (CLI çıkış kodu 2)."""


def load_champion(run_root: str | Path) -> dict[str, Any]:
    """w12 koşu kökünden şampiyon tanımlarını okur (``w12_report.json`` öncelikli).

    ``w12_report.json`` yoksa ``w12_state.json`` okunur. ``strategy`` var ve
    ``"w12"`` değilse ya da ``score_version`` var ve ``w12-v1`` değilse
    :class:`AcceptanceError`. Şampiyonun ``aircraft_def`` + ``autopilot_def``
    tanımları yoksa/bozuksa :class:`AcceptanceError`.

    Returns:
        ``run_root``, ``source`` (okunan dosya), ``aircraft_def``,
        ``autopilot_def``, ``candidate_id``, ``generation``, ``origin``,
        ``empty_kg``, ``params``, ``strategy`` (``"w12"``), ``score_version``.
    """
    root = Path(run_root)
    if not root.is_dir():
        raise AcceptanceError(f"koşu kökü bulunamadı: {root}")
    report_path = root / "w12_report.json"
    state_path = root / "w12_state.json"
    existing = [path for path in (report_path, state_path) if path.is_file()]
    if not existing:
        raise AcceptanceError(
            f"w12 koşu dosyası yok: {report_path} / {state_path} "
            "(önce run-gens --strategy w12)"
        )
    score_version = _score_version()
    problems: list[str] = []
    for path in existing:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: okunamadı ({exc})")
            continue
        if not isinstance(payload, Mapping):
            problems.append(f"{path.name}: kök sözlük değil")
            continue
        strategy = payload.get("strategy")
        if strategy is not None and strategy != "w12":
            raise AcceptanceError(
                f"{path.name}: w12 koşusu değil (strategy={strategy!r})"
            )
        declared = payload.get("score_version")
        if declared is not None and declared != score_version:
            raise AcceptanceError(
                f"{path.name}: score_version {declared!r} (beklenen {score_version!r})"
            )
        champion = payload.get("champion")
        if not isinstance(champion, Mapping):
            problems.append(f"{path.name}: champion yok")
            continue
        aircraft_def = champion.get("aircraft_def")
        autopilot_def = champion.get("autopilot_def")
        if not isinstance(aircraft_def, Mapping) or not aircraft_def:
            problems.append(f"{path.name}: champion.aircraft_def yok")
            continue
        if not isinstance(autopilot_def, Mapping) or not autopilot_def:
            problems.append(f"{path.name}: champion.autopilot_def yok")
            continue
        raw_params = payload.get("params")
        return {
            "run_root": str(root),
            "source": str(path),
            "aircraft_def": copy.deepcopy(dict(aircraft_def)),
            "autopilot_def": copy.deepcopy(dict(autopilot_def)),
            "candidate_id": champion.get("candidate_id"),
            "generation": champion.get("generation"),
            "origin": champion.get("origin"),
            "empty_kg": champion.get("empty_kg"),
            "params": (
                copy.deepcopy(dict(raw_params)) if isinstance(raw_params, Mapping) else {}
            ),
            "strategy": "w12",
            "score_version": score_version,
        }
    raise AcceptanceError("şampiyon tanımları okunamadı: " + "; ".join(problems))


# --------------------------------------------------------------------------- uçuş koşumu


def _read_flight_rows(run_dir: str | Path) -> list[dict[str, Any]]:
    """Koşum dizinindeki ``flight_summaries.json`` satırlarını okur (yoksa boş)."""
    path = Path(run_dir) / "flight_summaries.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(payload, list):
        return []
    return [dict(item) for item in payload if isinstance(item, Mapping)]


def _run_config(
    run_fn: Callable[..., dict[str, Any]],
    *,
    name: str,
    out_root: Path,
    generation: int,
    seed: int,
    count: int,
    scenarios: Sequence[Mapping[str, Any]],
    aircraft_def: Mapping[str, Any],
    autopilot_def: Mapping[str, Any],
    workers: int,
    cruise_speedup: float,
) -> dict[str, Any]:
    """Tek konfigürasyonun slim ``run_generation`` koşumu (hata yutulur, kayda).

    Çağrı imzası w12 döngüsüyle aynıdır: ``run_fn(count, seed, out_root,
    generation, aircraft_def, autopilot_def, use_twin_commands=True,
    write_telemetry=False, write_snapshot=False, screen=False, scenarios=...,
    workers=..., cruise_speedup=..., complete_event=None,
    failed_event="w12_acceptance_run_failed", error_label=...)``. Satırlar
    özet sözlüğündeki ``flight_summaries`` listesinden (test dublörü), yoksa
    ``run_dir/flight_summaries.json`` dosyasından okunur.
    """
    try:
        summary = run_fn(
            count=int(count),
            seed=int(seed),
            out_root=Path(out_root),
            generation=int(generation),
            aircraft_def=copy.deepcopy(dict(aircraft_def)),
            autopilot_def=copy.deepcopy(dict(autopilot_def)),
            use_twin_commands=True,
            write_telemetry=False,
            write_snapshot=False,
            screen=False,
            scenarios=[dict(item) for item in scenarios],
            workers=int(workers),
            cruise_speedup=float(cruise_speedup),
            complete_event=None,
            failed_event="w12_acceptance_run_failed",
            error_label=f"W12 D4 kabul ({name})",
        )
    except Exception as exc:  # noqa: BLE001 — koşum hatası rapora yazılır, çıkış 1
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "rows": [],
            "run_dir": None,
            "wall_s": None,
        }
    if not isinstance(summary, Mapping):
        return {
            "ok": False,
            "error": "run_generation sözlük döndürmedi",
            "rows": [],
            "run_dir": None,
            "wall_s": None,
        }
    run_dir = summary.get("run_dir")
    if summary.get("screened_out"):
        return {
            "ok": False,
            "error": "uçuş koşumu screen kapısında reddedildi (screen=False beklenir)",
            "rows": [],
            "run_dir": None if run_dir is None else str(run_dir),
            "wall_s": None,
        }
    inline_rows = summary.get("flight_summaries")
    if isinstance(inline_rows, list):
        rows = [dict(item) for item in inline_rows if isinstance(item, Mapping)]
    else:
        rows = _read_flight_rows(run_dir) if run_dir is not None else []
    wall_s = _finite(summary.get("wall_s"))
    return {
        "ok": True,
        "error": None,
        "rows": rows,
        "run_dir": None if run_dir is None else str(run_dir),
        "wall_s": None if wall_s is None else float(wall_s),
    }


def _json_default(value: Any) -> Any:
    """JSON kodlayıcı için Path / numpy skaler yedeği."""
    if isinstance(value, Path):
        return str(value)
    item = getattr(value, "item", None)
    if callable(item):
        return item()
    raise TypeError(f"JSON'a çevrilemedi: {type(value).__name__}")


def write_json(path: str | Path, payload: Mapping[str, Any]) -> Path:
    """JSON yükünü UTF-8, girintili biçimde yazar (üst dizini oluşturur)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default)
    target.write_text(text + "\n", encoding="utf-8")
    return target


# --------------------------------------------------------------------------- CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="w12_acceptance.py",
        description=(
            "W12 D4 son denetim (KAPI 4): şampiyonu 9000–9099 tohum bandında tek bir "
            "son denetim havuzunda tabana, yeni gövde + eski otopilota (birlikte tasarım) "
            "ve ikinci evrim tohumu şampiyonuna (tekrarlanabilirlik) karşı sınar. "
            "Çıkış kodu: 0 KAPI 4 geçti, 1 kaldı, 2 kullanım hatası."
        ),
    )
    parser.add_argument(
        "--run-root",
        required=True,
        type=Path,
        help="birincil w12 koşu kökü (w12_report.json / w12_state.json okunur)",
    )
    parser.add_argument(
        "--second-run-root",
        type=Path,
        default=None,
        help="ikinci evrim tohumu koşu kökü (tekrarlanabilirlik; verilmezse kriter KALDI)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=(
            f"son denetim tohumu ({AUDIT_SEED_MIN}–{AUDIT_SEED_MAX}; yalnız burada, "
            f"bir kez; varsayılan {DEFAULT_SEED})"
        ),
    )
    parser.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"senaryo ve uçuş sayısı (varsayılan {DEFAULT_COUNT})",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="uçuş işçi sayısı (varsayılan: resolve_workers(): EVO_WORKERS ya da cpu−4)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="uçuş çıktı dizini (varsayılan <run-root>/acceptance)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="JSON rapor yolu (varsayılan <run-root>/w12_acceptance.json)",
    )
    parser.add_argument(
        "--baseline",
        choices=("example",),
        default=DEFAULT_BASELINE,
        help=(
            "taban tanımı (varsayılan example: default_aircraft_definition() + "
            "DEFAULT_AUTOPILOT_DEF)"
        ),
    )
    parser.add_argument(
        "--cruise-speedup",
        type=float,
        default=None,
        help=(
            "seyir hızlandırma çarpanı (varsayılan: birincil koşunun "
            "params.cruise_speedup değeri, yoksa 1.0)"
        ),
    )
    return parser


def _print_summary(payload: Mapping[str, Any]) -> None:
    """Kabul JSON yükünün kısa Türkçe özetini basar."""
    configs = payload.get("configs") or {}
    print(f"W12 D4 kabul (seed={payload.get('seed')}, count={payload.get('count')}):")
    for name in CONFIG_ORDER:
        summary = configs.get(name)
        if not isinstance(summary, Mapping):
            continue
        print(
            f"  {name:<24} tam %{summary['full_rate'] * 100.0:5.1f} "
            f"({summary['full']}/{summary['flights']}), yakıt medyan "
            f"{_fmt(summary.get('fuel_per_nm_kg_median'), '.4f')} kg/nm, "
            f"kaza {summary['crash_count']}, sert iniş {summary['hard_landing_count']}, "
            f"G p90 {_fmt(summary.get('max_g_land_p90'), '.2f')}, "
            f"infra {summary['n_infra_excluded']}"
        )
    criteria = payload.get("criteria") or {}
    print("Kriterler:")
    for label, key in (
        ("güvenlik", "safety"),
        ("performans", "performance"),
        ("birlikte tasarım", "codesign"),
        ("tekrarlanabilirlik", "reproducibility"),
    ):
        block = criteria.get(key)
        if block is None:
            print(f"  {label:<18}: YOK (atlanamaz)")
        else:
            print(f"  {label:<18}: {'GEÇTİ' if block.get('ok') else 'KALDI'}")
    perf = criteria.get("performance") or {}
    print(
        f"  performans ayrıntı : fuel_rel_delta={_fmt(perf.get('fuel_rel_delta'), '+.4f')} "
        f"GA%95={_fmt_ci(perf.get('fuel_ci95'))} n_pairs={perf.get('n_pairs')} "
        f"decision={perf.get('decision')}"
    )
    print(f"KAPI 4: {'GEÇTİ' if payload.get('gate4_passed') else 'KALDI'}")
    for failure in payload.get("failures") or []:
        print(f"  - {failure}")
    for warning in payload.get("warnings") or []:
        print(f"  ! {warning}")


def main(
    argv: Sequence[str] | None = None,
    run_fn: Callable[..., dict[str, Any]] | None = None,
) -> int:
    """CLI girişi: 0 KAPI 4 geçti, 1 kaldı, 2 kullanım/girdi hatası.

    Args:
        argv: Komut satırı argümanları (``None`` → ``sys.argv[1:]``).
        run_fn: Test enjeksiyonu için uçuş koşum fonksiyonu (varsayılan
            ``orchestrator.run0.run_generation``); w12 döngüsünün çağrı
            imzasıyla çağrılır (bkz. :func:`_run_config`).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not (AUDIT_SEED_MIN <= int(args.seed) <= AUDIT_SEED_MAX):
        parser.error(
            f"--seed son denetim bandında olmalı ({AUDIT_SEED_MIN}–{AUDIT_SEED_MAX}): "
            f"{args.seed}"
        )
    if int(args.count) < 1:
        parser.error("--count en az 1 olmalı")
    if args.workers is not None and int(args.workers) < 1:
        parser.error("--workers en az 1 olmalı")
    if args.cruise_speedup is not None and not (
        math.isfinite(float(args.cruise_speedup)) and float(args.cruise_speedup) > 0.0
    ):
        parser.error("--cruise-speedup pozitif sonlu sayı olmalı")

    seed = int(args.seed)
    count = int(args.count)
    run_root = Path(args.run_root)
    try:
        primary = load_champion(run_root)
        second = (
            load_champion(args.second_run_root)
            if args.second_run_root is not None
            else None
        )
    except AcceptanceError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 2

    from orchestrator.workers import resolve_workers

    workers = int(resolve_workers(args.workers))
    primary_params = primary.get("params") or {}
    warnings: list[str] = []
    if args.cruise_speedup is not None:
        cruise_speedup = float(args.cruise_speedup)
    else:
        raw_speedup = primary_params.get("cruise_speedup", 1.0)
        speedup_value = _finite(raw_speedup)
        cruise_speedup = (
            float(speedup_value) if speedup_value is not None and speedup_value > 0.0 else 1.0
        )
    if second is not None:
        second_params = second.get("params") or {}
        second_speedup = _finite(second_params.get("cruise_speedup", 1.0))
        if second_speedup is not None and abs(second_speedup - cruise_speedup) > 1e-12:
            warnings.append(
                f"ikinci koşunun cruise_speedup değeri ({second_speedup:g}) birincilden "
                f"({cruise_speedup:g}) farklı"
            )
        second_seed = second_params.get("base_seed")
        if (
            second_seed is not None
            and primary_params.get("base_seed") is not None
            and second_seed == primary_params.get("base_seed")
        ):
            warnings.append(
                f"ikinci koşu aynı base_seed ile üretilmiş ({primary_params.get('base_seed')})"
            )

    out_root = Path(args.out) if args.out is not None else run_root / "acceptance"
    json_path = (
        Path(args.json) if args.json is not None else run_root / "w12_acceptance.json"
    )

    from airframe.definition import default_aircraft_definition
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
    from scenarios.mission import gen_mission_scenarios

    baseline_aircraft = copy.deepcopy(default_aircraft_definition().to_dict())
    baseline_autopilot = copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF))
    scenarios = [dict(item) for item in gen_mission_scenarios(count, seed)]
    jobs: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
        (CONFIG_BASELINE, baseline_aircraft, baseline_autopilot),
        (CONFIG_CHAMPION, primary["aircraft_def"], primary["autopilot_def"]),
        (CONFIG_AIRFRAME_ONLY, primary["aircraft_def"], baseline_autopilot),
    ]
    if second is not None:
        jobs.append(
            (CONFIG_SECOND_CHAMPION, second["aircraft_def"], second["autopilot_def"])
        )
    if run_fn is None:
        from orchestrator import run0

        run_fn = run0.run_generation

    rows_by_config: dict[str, list[Mapping[str, Any]]] = {}
    runs: dict[str, dict[str, Any]] = {}
    run_errors: dict[str, str] = {}
    for name, aircraft_def, autopilot_def in jobs:
        job_out = out_root / name
        outcome = _run_config(
            run_fn,
            name=name,
            out_root=job_out,
            generation=0,
            seed=seed,
            count=count,
            scenarios=scenarios,
            aircraft_def=aircraft_def,
            autopilot_def=autopilot_def,
            workers=workers,
            cruise_speedup=cruise_speedup,
        )
        rows = outcome["rows"]
        rows_by_config[name] = rows
        runs[name] = {
            "ok": bool(outcome["ok"]),
            "error": outcome["error"],
            "run_dir": outcome["run_dir"],
            "wall_s": outcome["wall_s"],
            "out_root": str(job_out),
            "flights": len(rows),
        }
        if not outcome["ok"]:
            run_errors[name] = str(outcome["error"])
            print(f"[{name}] koşum hatası: {outcome['error']}", file=sys.stderr)
        else:
            print(
                f"[{name}] koşum tamam: {len(rows)} uçuş özeti ({job_out})",
                flush=True,
            )

    result = evaluate_acceptance(
        rows_by_config.get(CONFIG_BASELINE, []),
        rows_by_config.get(CONFIG_CHAMPION, []),
        rows_by_config.get(CONFIG_AIRFRAME_ONLY),
        rows_by_config.get(CONFIG_SECOND_CHAMPION),
        seed=seed,
        count=count,
    )
    failures = [
        f"koşum hatası: {name}: {error}" for name, error in run_errors.items()
    ] + list(result["failures"])
    champion_info = {
        key: primary.get(key)
        for key in ("candidate_id", "generation", "origin", "empty_kg", "source")
    }
    second_info = (
        None
        if second is None
        else {
            key: second.get(key)
            for key in ("candidate_id", "generation", "origin", "empty_kg", "source")
        }
    )
    payload: dict[str, Any] = {
        "schema": result["schema"],
        "score_version": result["score_version"],
        "seed": seed,
        "count": count,
        "run_root": str(run_root),
        "second_run_root": (
            None if args.second_run_root is None else str(args.second_run_root)
        ),
        "out_root": str(out_root),
        "workers": workers,
        "cruise_speedup": cruise_speedup,
        "baseline": args.baseline,
        "champion": champion_info,
        "second_champion": second_info,
        "configs": result["configs"],
        "criteria": result["criteria"],
        "gate4_passed": result["gate4_passed"],
        "failures": failures,
        "thresholds": result["thresholds"],
        "runs": runs,
        "run_errors": dict(run_errors),
        "warnings": warnings,
        "generated_at": result["generated_at"],
    }
    try:
        write_json(json_path, payload)
    except OSError as exc:
        print(f"HATA: JSON yazılamadı ({json_path}): {exc}", file=sys.stderr)
        return 2
    _print_summary(payload)
    print(f"JSON: {json_path}")
    return 0 if payload["gate4_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
