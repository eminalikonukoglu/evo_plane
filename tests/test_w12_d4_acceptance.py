"""W12 D4 — ``scripts/w12_acceptance.py`` (KAPI 4 son denetim) birim testleri.

``evaluate_acceptance`` sentetik uçuş özeti satırlarıyla (gerçek sim YOK)
sınanır: geçen tam senaryo, güvenlik düşüşleri (full < %97, kaza artışı, G p90 >
3,0), yakıt −%4, GA sıfırı içeriyor, birlikte tasarım ve tekrarlanabilirlik
başarısızlıkları, eksik koşu (``None`` → kriter atlanamaz). CLI ``main`` uçuş
kısmı sahte ``run_fn`` ile sınanır: ``--help``/eksik argüman/geçersiz değer
çıkış 2, JSON şeması, çıkış kodları 0/1/2. Ağır sim testi EKLEME (gerçek 100
uçuşluk son denetim koordinatörce ``scripts/w12_acceptance.py`` ile koşulur).
"""

from __future__ import annotations

import copy
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import w12_acceptance as wa

CONFIG_SUMMARY_KEYS = {
    "full",
    "partial",
    "failure",
    "full_rate",
    "crash_count",
    "hard_landing_count",
    "max_g_land_p90",
    "td_speed_error_abs_median_kt",
    "fuel_per_nm_kg_median",
    "flights",
    "n_infra_excluded",
}
TOP_KEYS = {
    "schema",
    "score_version",
    "seed",
    "count",
    "configs",
    "criteria",
    "gate4_passed",
    "failures",
    "thresholds",
    "generated_at",
}
CRITERIA_KEYS = {"safety", "performance", "codesign", "reproducibility"}

# ------------------------------------------------------------------ sentetik satırlar


def _rows(
    count: int = 100,
    *,
    fuel: float | None = 3.0,
    full: int = 100,
    partial: int = 0,
    crash_idx: Sequence[int] = (),
    hard_idx: Sequence[int] = (),
    g_map: dict[int, float] | None = None,
    td: float | None = 3.0,
    speed: float | None = 8.0,
    distance: float = 80.0,
    empty_kg: float = 6400.0,
    fuel_fn: Callable[[int], float | None] | None = None,
) -> list[dict[str, Any]]:
    """Sentetik uçuş özeti satırları (``scenario_id`` = ``m9000-000000`` …)."""
    crash_set = {int(i) for i in crash_idx}
    hard_set = {int(i) for i in hard_idx}
    out: list[dict[str, Any]] = []
    for i in range(count):
        if i < full:
            outcome = "full_success"
            reasons: list[str] = []
        elif i < full + partial:
            outcome = "partial_success"
            reasons = ["no_touchdown_float"]
        else:
            outcome = "failure"
            if i in crash_set:
                reasons = ["crash"]
            elif i in hard_set:
                reasons = ["hard_landing"]
            else:
                reasons = ["no_touchdown_float"]
        value = fuel_fn(i) if fuel_fn is not None else fuel
        g_load = float(g_map[i]) if g_map and i in g_map else 2.2
        out.append(
            {
                "scenario_id": f"m9000-{i:06d}",
                "outcome": outcome,
                "failure_reasons": list(reasons),
                "crash_cause": None,
                "max_g_land": g_load,
                "max_g": g_load + 0.5,
                "td_speed_error_kt": td,
                "speed_track_rms_kt": speed,
                "fuel_per_nm_kg": value,
                "fuel_used_kg": None if value is None else float(value) * distance,
                "distance_nm": distance,
                "empty_kg": empty_kg,
                "infra_failure": False,
            }
        )
    return out


def _passing() -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """KAPI 4'ü geçen sentetik set: (taban, şampiyon, airframe_only, ikinci)."""
    return (
        _rows(),  # taban: 100/100, 3,00 kg/nm
        _rows(fuel=2.82, full=98, partial=2),  # şampiyon: 98/100, −%6
        _rows(fuel=2.95, full=96, partial=4),  # yeni gövde + eski otopilot
        _rows(fuel=2.85, full=99, partial=1),  # ikinci evrim şampiyonu: −%5
    )


# ------------------------------------------------------------------ saf değerlendirme


def test_gate4_passes_full_scenario() -> None:
    base, champ, af, sec = _passing()
    result = wa.evaluate_acceptance(base, champ, af, sec)
    assert set(result.keys()) == TOP_KEYS
    assert result["schema"] == "w12_acceptance/1"
    assert result["score_version"] == "w12-v2"
    assert result["seed"] == 9000
    assert result["count"] == 100
    assert isinstance(result["generated_at"], str) and result["generated_at"]
    assert result["gate4_passed"] is True
    assert result["failures"] == []

    assert set(result["configs"].keys()) == {
        "baseline",
        "champion",
        "champion_airframe_only",
        "second_champion",
    }
    for summary in result["configs"].values():
        assert set(summary.keys()) == CONFIG_SUMMARY_KEYS
    assert result["configs"]["baseline"]["full"] == 100
    assert result["configs"]["baseline"]["full_rate"] == 1.0
    assert result["configs"]["baseline"]["fuel_per_nm_kg_median"] == pytest.approx(3.0)
    assert result["configs"]["champion"] == {
        "full": 98,
        "partial": 2,
        "failure": 0,
        "full_rate": pytest.approx(0.98),
        "crash_count": 0,
        "hard_landing_count": 0,
        "max_g_land_p90": pytest.approx(2.2),
        "td_speed_error_abs_median_kt": pytest.approx(3.0),
        "fuel_per_nm_kg_median": pytest.approx(2.82),
        "flights": 100,
        "n_infra_excluded": 0,
    }

    criteria = result["criteria"]
    assert set(criteria.keys()) == CRITERIA_KEYS
    safety = criteria["safety"]
    assert safety["ok"] is True
    assert safety["full_rate_ok"] is True
    assert safety["safety_ok"] is True
    assert safety["vetoes"] == []
    assert safety["min_full_rate"] == 0.97
    assert safety["full"] == 98
    assert safety["flights"] == 100
    assert safety["n_pairs"] == 100
    assert safety["baseline_full_rate"] == pytest.approx(1.0)

    perf = criteria["performance"]
    assert perf["ok"] is True
    assert perf["fuel_ok"] is True
    assert perf["ci_ok"] is True
    assert perf["fuel_rel_delta"] == pytest.approx(-0.06, abs=1e-9)
    assert perf["fuel_ci95"] == pytest.approx([-0.18, -0.18], abs=1e-9)
    assert perf["fuel_ci95"][1] < 0.0
    assert perf["n_pairs"] == 100
    assert perf["n_fuel_pairs"] == 98
    assert perf["veto_reasons"] == []
    # n=100 < 250 → decision need_more olabilir; kabul kriteri fuel_rel_delta + GA'dır.
    assert perf["decision"] == "need_more"
    assert perf["next_n"] == 250
    assert "need_more" in perf["note"] and "decision değildir" in perf["note"]
    assert perf["bootstrap_samples"] == 2000
    assert perf["min_fuel_rel_reduction"] == 0.05

    codesign = criteria["codesign"]
    assert codesign["ok"] is True
    assert codesign["fuel_better"] is True
    assert codesign["median_better"] is True
    assert codesign["delta_better"] is True
    assert codesign["safety_not_worse"] is True
    assert codesign["fuel_median_champion"] == pytest.approx(2.82)
    assert codesign["fuel_median_airframe_only"] == pytest.approx(2.95)
    assert codesign["fuel_rel_delta_vs_airframe_only"] == pytest.approx(
        -0.13 / 2.95, abs=1e-9
    )
    assert codesign["n_pairs"] == 100
    assert codesign["n_fuel_pairs"] == 96

    repro = criteria["reproducibility"]
    assert repro["ok"] is True
    assert repro["fuel_ok"] is True
    assert repro["ci_ok"] is True
    assert repro["safety_ok"] is True
    assert repro["safety_not_worse"] is True
    assert repro["safety_vetoes"] == []
    assert repro["fuel_rel_delta"] == pytest.approx(-0.05, abs=1e-9)
    assert repro["fuel_ci95"][1] < 0.0
    assert repro["fuel_ci95"] == pytest.approx([-0.15, -0.15], abs=1e-9)
    assert repro["full_rate"] == pytest.approx(0.99)
    assert repro["baseline_full_rate"] == pytest.approx(1.0)

    thresholds = result["thresholds"]
    assert thresholds["min_full_rate"] == 0.97
    assert thresholds["min_fuel_rel_reduction"] == 0.05
    assert thresholds["fuel_ci95_upper_lt"] == 0.0
    assert thresholds["bootstrap_samples"] == 2000
    assert "codesign_rule" in thresholds and "reproducibility_rule" in thresholds


def test_pure_function_deterministic_except_timestamp() -> None:
    base, champ, af, sec = _passing()
    first = wa.evaluate_acceptance(base, champ, af, sec, seed=9000, count=100)
    second = wa.evaluate_acceptance(base, champ, af, sec, seed=9000, count=100)
    first.pop("generated_at")
    second.pop("generated_at")
    assert first == second


def test_safety_full_rate_96_fails() -> None:
    base, _, af, sec = _passing()
    result = wa.evaluate_acceptance(base, _rows(fuel=2.82, full=96, partial=4), af, sec)
    assert result["gate4_passed"] is False
    safety = result["criteria"]["safety"]
    assert safety["ok"] is False
    assert safety["full_rate_ok"] is False
    assert safety["safety_ok"] is True
    assert safety["full"] == 96
    assert safety["full_rate"] == pytest.approx(0.96)
    assert result["criteria"]["performance"]["ok"] is True
    assert result["criteria"]["codesign"]["ok"] is True
    assert result["criteria"]["reproducibility"]["ok"] is True
    assert len(result["failures"]) == 1
    assert "güvenlik" in result["failures"][0]
    assert "%96.0" in result["failures"][0] and "(96/100)" in result["failures"][0]


def test_safety_full_rate_97_boundary_passes() -> None:
    base, _, af, sec = _passing()
    result = wa.evaluate_acceptance(base, _rows(fuel=2.82, full=97, partial=3), af, sec)
    assert result["criteria"]["safety"]["ok"] is True
    assert result["criteria"]["safety"]["full_rate_ok"] is True
    assert result["criteria"]["performance"]["n_fuel_pairs"] == 97
    assert result["gate4_passed"] is True
    assert result["failures"] == []


def test_safety_crash_increase_veto_fails() -> None:
    base, _, af, sec = _passing()
    result = wa.evaluate_acceptance(base, _rows(fuel=2.82, full=99, crash_idx=(99,)), af, sec)
    safety = result["criteria"]["safety"]
    assert safety["ok"] is False
    assert safety["full_rate_ok"] is True  # 99/100 ≥ %97; kalan sorun veto
    assert safety["safety_ok"] is False
    assert safety["vetoes"] == ["crash_artisi"]
    assert safety["safety_status"] == "vetoed"
    assert result["configs"]["champion"]["crash_count"] == 1
    assert result["gate4_passed"] is False
    assert any("güvenlik" in line and "crash_artisi" in line for line in result["failures"])


def test_safety_landing_g_p90_veto_and_boundary() -> None:
    base, _, af, sec = _passing()
    over = wa.evaluate_acceptance(
        base, _rows(fuel=2.82, g_map={10: 3.5, 20: 3.3}), af, sec
    )
    assert over["configs"]["champion"]["max_g_land_p90"] == pytest.approx(3.3)
    assert over["criteria"]["safety"]["ok"] is False
    assert over["criteria"]["safety"]["vetoes"] == ["inis_g_ihlali"]
    assert over["gate4_passed"] is False
    assert any("inis_g_ihlali" in line for line in over["failures"])

    # 2. en yüksek tam 3,0 → ihlal yok (eşik > 3,0).
    at_limit = wa.evaluate_acceptance(
        base, _rows(fuel=2.82, g_map={10: 3.5, 20: 3.0}), af, sec
    )
    assert at_limit["configs"]["champion"]["max_g_land_p90"] == pytest.approx(3.0)
    assert at_limit["criteria"]["safety"]["vetoes"] == []
    assert at_limit["criteria"]["safety"]["ok"] is True
    assert at_limit["gate4_passed"] is True


def test_safety_relative_landing_g_above_incumbent_not_veto() -> None:
    # D3 kalibrasyonu: göreli G üstünlüğü tek başına veto değildir (mutlak ≤ 3,0).
    base = _rows(g_map={0: 2.0, 1: 2.0})
    champ = _rows(fuel=2.82, full=98, partial=2, g_map={0: 2.9, 1: 2.8})
    result = wa.evaluate_acceptance(base, champ)
    check = result["criteria"]["safety"]["checks"]["inis_g_ihlali"]
    assert check["relative_above"] is True
    assert check["abs_violation"] is False
    assert result["criteria"]["safety"]["vetoes"] == []
    assert result["criteria"]["safety"]["ok"] is True


def test_performance_fuel_reduction_4pct_fails() -> None:
    base, _, af, sec = _passing()
    result = wa.evaluate_acceptance(base, _rows(fuel=2.88, full=98, partial=2), af, sec)
    perf = result["criteria"]["performance"]
    assert perf["fuel_rel_delta"] == pytest.approx(-0.04, abs=1e-9)
    assert perf["fuel_ok"] is False
    assert perf["ci_ok"] is True
    assert perf["ok"] is False
    assert result["gate4_passed"] is False
    assert any("performans" in line and "yetersiz" in line for line in result["failures"])
    assert any("-0.0400" in line for line in result["failures"])


def test_performance_ci_including_zero_fails() -> None:
    base, _, af, sec = _passing()
    champ = _rows(fuel_fn=lambda i: 1.5 if i % 2 == 0 else 4.1)
    result = wa.evaluate_acceptance(base, champ, af, sec)
    perf = result["criteria"]["performance"]
    assert perf["fuel_rel_delta"] == pytest.approx(-0.2 / 3.0, abs=1e-9)
    assert perf["fuel_rel_delta"] <= -0.05
    assert perf["fuel_ok"] is True  # ortalama düşüş ≥ %5
    assert perf["ci_ok"] is False  # ama GA sıfırı içeriyor
    assert perf["fuel_ci95"][0] < 0.0 < perf["fuel_ci95"][1]
    assert perf["ok"] is False
    assert result["gate4_passed"] is False
    assert any("performans" in line and "GA %95" in line for line in result["failures"])


def test_performance_missing_fuel_fails_cleanly() -> None:
    base = _rows(fuel=None)
    _, champ, af, sec = _passing()
    result = wa.evaluate_acceptance(base, champ, af, sec)
    perf = result["criteria"]["performance"]
    assert perf["fuel_rel_delta"] is None
    assert perf["fuel_ci95"] is None
    assert perf["fuel_ok"] is False and perf["ci_ok"] is False and perf["ok"] is False
    assert result["gate4_passed"] is False
    assert any("eşleşmiş geçerli yakıt çifti yok" in line for line in result["failures"])


def test_codesign_airframe_only_better_fails() -> None:
    base, champ, _, sec = _passing()
    better_af = _rows(fuel=2.80, full=96, partial=4)
    result = wa.evaluate_acceptance(base, champ, better_af, sec)
    codesign = result["criteria"]["codesign"]
    assert codesign["ok"] is False
    assert codesign["fuel_better"] is False
    assert codesign["median_better"] is False
    assert codesign["delta_better"] is False
    assert codesign["safety_not_worse"] is True
    assert codesign["fuel_rel_delta_vs_airframe_only"] == pytest.approx(
        0.02 / 2.80, abs=1e-9
    )
    assert result["criteria"]["safety"]["ok"] is True
    assert result["criteria"]["performance"]["ok"] is True
    assert result["criteria"]["reproducibility"]["ok"] is True
    assert result["gate4_passed"] is False
    assert any(
        "birlikte tasarım" in line and "yakıtça üstün değil" in line
        for line in result["failures"]
    )
    assert not any("güvenlik/başarıda geride" in line for line in result["failures"])


def test_codesign_safety_regression_fails() -> None:
    base, champ, _, sec = _passing()
    result = wa.evaluate_acceptance(base, champ, _rows(fuel=2.95, full=100), sec)
    codesign = result["criteria"]["codesign"]
    assert codesign["fuel_better"] is True
    assert codesign["safety_not_worse"] is False
    assert codesign["full_rate_ok"] is False
    assert codesign["crash_ok"] is True
    assert codesign["hard_landing_ok"] is True
    assert codesign["ok"] is False
    assert result["gate4_passed"] is False
    assert any("güvenlik/başarıda geride" in line for line in result["failures"])


def test_codesign_none_when_airframe_only_missing() -> None:
    base, champ, _, sec = _passing()
    result = wa.evaluate_acceptance(base, champ, None, sec)
    assert result["criteria"]["codesign"] is None
    assert "champion_airframe_only" not in result["configs"]
    assert result["criteria"]["safety"]["ok"] is True
    assert result["criteria"]["performance"]["ok"] is True
    assert result["criteria"]["reproducibility"]["ok"] is True
    assert result["gate4_passed"] is False
    assert any("birlikte tasarım kanıtı yok" in line for line in result["failures"])


def test_reproducibility_second_worse_fails() -> None:
    base, champ, af, _ = _passing()
    result = wa.evaluate_acceptance(base, champ, af, _rows(fuel=3.05))
    repro = result["criteria"]["reproducibility"]
    assert repro["fuel_ok"] is False
    assert repro["ci_ok"] is False
    assert repro["safety_ok"] is True
    assert repro["safety_not_worse"] is True
    assert repro["ok"] is False
    assert result["criteria"]["codesign"]["ok"] is True
    assert result["gate4_passed"] is False
    assert any("tabanı yakıtça geçemiyor" in line for line in result["failures"])


def test_reproducibility_second_ci_including_zero_fails() -> None:
    base, champ, af, _ = _passing()
    second = _rows(fuel_fn=lambda i: 2.5 if i % 2 == 0 else 3.4)
    result = wa.evaluate_acceptance(base, champ, af, second)
    repro = result["criteria"]["reproducibility"]
    assert repro["fuel_rel_delta"] == pytest.approx(-0.05 / 3.0, abs=1e-9)
    assert repro["fuel_ok"] is True
    assert repro["ci_ok"] is False
    assert repro["fuel_ci95"][0] < 0.0 < repro["fuel_ci95"][1]
    assert repro["ok"] is False
    assert result["gate4_passed"] is False
    assert any(
        "tekrarlanabilirlik" in line and "GA %95" in line for line in result["failures"]
    )


def test_reproducibility_none_without_second_run() -> None:
    base, champ, af, _ = _passing()
    result = wa.evaluate_acceptance(base, champ, af, None)
    assert result["criteria"]["reproducibility"] is None
    assert "second_champion" not in result["configs"]
    assert result["criteria"]["safety"]["ok"] is True
    assert result["criteria"]["performance"]["ok"] is True
    assert result["criteria"]["codesign"]["ok"] is True
    assert result["gate4_passed"] is False
    assert any(
        "ikinci evrim tohumu koşusu yok" in line for line in result["failures"]
    )
    # Hiçbir opsiyonel koşu yoksa iki kriter de None + iki başarısızlık satırı.
    bare = wa.evaluate_acceptance(base, champ)
    assert bare["criteria"]["codesign"] is None
    assert bare["criteria"]["reproducibility"] is None
    assert bare["gate4_passed"] is False
    assert sum("yok" in line for line in bare["failures"]) == 2


def test_reproducibility_safety_or_full_rate_rule() -> None:
    _, champ, af, _ = _passing()
    # A) İkinci şampiyonda kaza vetosu var AMA tam başarı tabandan yüksek (0.97 ≥ 0.95).
    base_low = _rows(full=95, partial=5)
    second_veto = _rows(fuel=2.85, full=97, partial=2, crash_idx=(99,))
    result_a = wa.evaluate_acceptance(base_low, champ, af, second_veto)
    repro_a = result_a["criteria"]["reproducibility"]
    assert repro_a["safety_ok"] is False
    assert repro_a["safety_vetoes"] == ["crash_artisi"]
    assert repro_a["safety_status"] == "vetoed"
    assert repro_a["full_rate_not_worse"] is True
    assert repro_a["safety_not_worse"] is True  # OR kuralı: full_rate ≥ taban
    assert repro_a["fuel_ok"] is True and repro_a["ci_ok"] is True
    assert repro_a["ok"] is True
    assert result_a["gate4_passed"] is True
    assert result_a["failures"] == []

    # B) Veto + tam başarı tabandan düşük → tekrarlanabilirlik KALDI.
    # D3.1 sert iniş toleransı: 100 çiftte 1 hard_landing (%1) veto ETMEZ (eşitlik
    # aşılmaz); 2/100 = %2 > %1 → hard_landing_artisi vetosu. Burada 2 sert iniş
    # (full 98) → veto + tam başarı tabandan (1.0) düşük → KALDI.
    base = _rows()
    one_hard = _rows(fuel=2.85, full=99, hard_idx=(99,))
    one_hard_result = wa.evaluate_acceptance(base, champ, af, one_hard)
    assert one_hard_result["criteria"]["reproducibility"]["safety_ok"] is True
    assert one_hard_result["criteria"]["reproducibility"]["safety_vetoes"] == []
    assert one_hard_result["criteria"]["reproducibility"]["safety_not_worse"] is True
    assert one_hard_result["criteria"]["reproducibility"]["ok"] is True
    assert one_hard_result["gate4_passed"] is True
    second_bad = _rows(fuel=2.85, full=98, hard_idx=(98, 99))
    result_b = wa.evaluate_acceptance(base, champ, af, second_bad)
    repro_b = result_b["criteria"]["reproducibility"]
    assert repro_b["fuel_ok"] is True and repro_b["ci_ok"] is True
    assert repro_b["safety_ok"] is False
    assert repro_b["safety_vetoes"] == ["hard_landing_artisi"]
    assert repro_b["full_rate_not_worse"] is False
    assert repro_b["safety_not_worse"] is False
    assert repro_b["ok"] is False
    assert result_b["gate4_passed"] is False
    assert any(
        "tekrarlanabilirlik" in line and "hard_landing_artisi" in line
        for line in result_b["failures"]
    )


def test_infra_failure_rows_excluded() -> None:
    base, champ, af, sec = _passing()
    infra = copy.deepcopy(base[0])
    infra.update(
        {
            "scenario_id": "m9000-999999",
            "outcome": "failure",
            "failure_reasons": ["crash"],
            "infra_failure": True,
            "fuel_per_nm_kg": None,
            "fuel_used_kg": None,
        }
    )
    champ_extra = copy.deepcopy(champ[0])
    champ_extra.update(
        {
            "scenario_id": "m9000-999998",
            "outcome": "failure",
            "failure_reasons": ["crash"],
            "infra_failure": True,
        }
    )
    result = wa.evaluate_acceptance(
        base + [infra], champ + [champ_extra], af, sec
    )
    assert result["configs"]["baseline"]["flights"] == 100
    assert result["configs"]["baseline"]["n_infra_excluded"] == 1
    assert result["configs"]["champion"]["flights"] == 100
    assert result["configs"]["champion"]["n_infra_excluded"] == 1
    assert result["configs"]["champion"]["crash_count"] == 0
    assert result["criteria"]["safety"]["n_pairs"] == 100
    assert result["criteria"]["safety"]["n_infra_excluded"] == 1
    assert result["gate4_passed"] is True
    assert result["failures"] == []


def test_empty_champion_rows_fails_cleanly() -> None:
    base, _, af, sec = _passing()
    result = wa.evaluate_acceptance(base, [], af, sec)
    champ = result["configs"]["champion"]
    assert champ["flights"] == 0
    assert champ["full_rate"] == 0.0
    assert champ["max_g_land_p90"] is None
    assert champ["fuel_per_nm_kg_median"] is None
    assert result["criteria"]["safety"]["ok"] is False
    assert result["criteria"]["safety"]["safety_ok"] is False
    assert result["criteria"]["performance"]["ok"] is False
    assert result["criteria"]["performance"]["fuel_ci95"] is None
    assert result["gate4_passed"] is False
    assert len(result["failures"]) >= 3


def test_summarize_config_metrics_and_fallback() -> None:
    rows: list[Any] = [
        {
            "outcome": "full_success",
            "fuel_used_kg": 200.0,
            "distance_nm": 100.0,
            "max_g": 2.4,
            "max_g_land": None,
            "td_speed_error_kt": 4.0,
        },
        {
            "outcome": "full_success",
            "fuel_per_nm_kg": 2.5,
            "distance_nm": 100.0,
            "fuel_used_kg": 250.0,
            "max_g": 2.2,
            "max_g_land": None,
            "td_speed_error_kt": -2.0,
        },
        {
            "outcome": "partial_success",
            "fuel_per_nm_kg": 3.0,
            "max_g": 1.8,
            "max_g_land": None,
            "td_speed_error_kt": 6.0,
        },
        {
            "outcome": "failure",
            "failure_reasons": [],
            "crash_cause": "terrain",
            "max_g": 1.6,
            "max_g_land": None,
        },
        {
            "outcome": "failure",
            "failure_reasons": ["crash"],
            "infra_failure": True,
            "fuel_per_nm_kg": 9.9,
        },
        "satır-değil",
        None,
    ]
    summary = wa.summarize_config(rows)
    assert set(summary.keys()) == CONFIG_SUMMARY_KEYS
    assert summary["full"] == 2
    assert summary["partial"] == 1
    assert summary["failure"] == 1
    assert summary["full_rate"] == pytest.approx(0.5)
    assert summary["crash_count"] == 1  # crash_cause yeterli
    assert summary["hard_landing_count"] == 0
    assert summary["max_g_land_p90"] == pytest.approx(2.2)  # max_g yedeği: 2.4, 2.2, …
    assert summary["td_speed_error_abs_median_kt"] == pytest.approx(4.0)
    assert summary["fuel_per_nm_kg_median"] == pytest.approx(2.5)
    assert summary["flights"] == 4
    assert summary["n_infra_excluded"] == 1
    # Boş girdi → sıfırlar ve None metrikler.
    empty = wa.summarize_config([])
    assert empty["flights"] == 0 and empty["full_rate"] == 0.0
    assert empty["max_g_land_p90"] is None and empty["fuel_per_nm_kg_median"] is None

    hard = wa.summarize_config(
        [
            {
                "outcome": "failure",
                "failure_reasons": ["hard_landing", "inis_g_ihlali"],
                "max_g_land": 3.4,
                "td_speed_error_kt": 1.0,
                "fuel_per_nm_kg": 2.0,
            }
        ]
    )
    assert hard["hard_landing_count"] == 1
    assert hard["crash_count"] == 0
    assert hard["failure"] == 1
    assert hard["max_g_land_p90"] == pytest.approx(3.4)  # tek değer → kendisi


# ------------------------------------------------------------------ koşu kökü / şampiyon


def _champion_defs(tag: str, empty_kg: float = 6300.0) -> dict[str, Any]:
    return {
        "aircraft_def": {
            "aircraft_id": tag,
            "mass": {"empty_kg": empty_kg},
            "geometry": {"wingspan_m": 9.0},
        },
        "autopilot_def": {"name": f"{tag}-ap", "family": "structured", "gains": {}},
        "candidate_id": f"g000-{tag}",
        "generation": 0,
        "origin": "cma",
        "empty_kg": empty_kg,
    }


def _write_run_root(
    root: Path,
    *,
    champion: dict[str, Any] | None,
    params: dict[str, Any] | None = None,
    strategy: str | None = "w12",
    score_version: str | None = "w12-v2",
    file_name: str = "w12_report.json",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "params": params
        if params is not None
        else {"base_seed": 43, "cruise_speedup": 1.0, "count": 20},
        "champion": champion,
    }
    if strategy is not None:
        payload["strategy"] = strategy
    if score_version is not None:
        payload["score_version"] = score_version
    path = root / file_name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_champion_report_priority_and_state_fallback(tmp_path: Path) -> None:
    report_root = tmp_path / "report_root"
    _write_run_root(
        report_root,
        champion=_champion_defs("report-champ", 6200.0),
        params={"base_seed": 43, "cruise_speedup": 2.0},
        file_name="w12_report.json",
    )
    _write_run_root(
        report_root,
        champion=_champion_defs("state-champ", 6100.0),
        params={"base_seed": 43, "cruise_speedup": 2.0},
        file_name="w12_state.json",
    )
    loaded = wa.load_champion(report_root)
    assert Path(loaded["source"]).name == "w12_report.json"
    assert loaded["aircraft_def"]["aircraft_id"] == "report-champ"
    assert loaded["autopilot_def"]["name"] == "report-champ-ap"
    assert loaded["candidate_id"] == "g000-report-champ"
    assert loaded["empty_kg"] == 6200.0
    assert loaded["params"]["cruise_speedup"] == 2.0
    assert loaded["strategy"] == "w12"
    assert loaded["score_version"] == "w12-v2"

    state_root = tmp_path / "state_root"
    _write_run_root(
        state_root,
        champion=_champion_defs("state-only", 6150.0),
        file_name="w12_state.json",
    )
    state_loaded = wa.load_champion(state_root)
    assert Path(state_loaded["source"]).name == "w12_state.json"
    assert state_loaded["aircraft_def"]["aircraft_id"] == "state-only"


def test_load_champion_errors(tmp_path: Path) -> None:
    with pytest.raises(wa.AcceptanceError, match="koşu kökü bulunamadı"):
        wa.load_champion(tmp_path / "yok")
    empty = tmp_path / "bos"
    empty.mkdir()
    with pytest.raises(wa.AcceptanceError, match="w12 koşu dosyası yok"):
        wa.load_champion(empty)
    legacy = tmp_path / "legacy"
    _write_run_root(
        legacy,
        champion=_champion_defs("x"),
        strategy="legacy",
        score_version="w10-v1",
    )
    with pytest.raises(wa.AcceptanceError, match="w12 koşusu değil"):
        wa.load_champion(legacy)
    old_score = tmp_path / "old_score"
    _write_run_root(old_score, champion=_champion_defs("x"), score_version="w10-v1")
    with pytest.raises(wa.AcceptanceError, match="score_version"):
        wa.load_champion(old_score)
    # W12.6: eski W12 skor sürümü (w12-v1) de reddedilir; beklenen güncel sürüm w12-v2.
    old_w12_score = tmp_path / "old_w12_score"
    _write_run_root(old_w12_score, champion=_champion_defs("x"), score_version="w12-v1")
    with pytest.raises(wa.AcceptanceError, match="score_version"):
        wa.load_champion(old_w12_score)
    no_champ = tmp_path / "no_champ"
    _write_run_root(no_champ, champion=None)
    with pytest.raises(wa.AcceptanceError, match="şampiyon tanımları okunamadı") as exc:
        wa.load_champion(no_champ)
    assert "champion yok" in str(exc.value)
    partial = tmp_path / "partial"
    bad_defs = {"aircraft_def": {}, "autopilot_def": {"name": "ap"}}
    _write_run_root(partial, champion=bad_defs)
    with pytest.raises(wa.AcceptanceError, match="aircraft_def yok"):
        wa.load_champion(partial)
    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    (corrupt / "w12_report.json").write_text("{bozuk", encoding="utf-8")
    with pytest.raises(wa.AcceptanceError, match="okunamadı") as exc2:
        wa.load_champion(corrupt)
    assert "w12_report.json" in str(exc2.value)


def test_performance_uses_route_fuel_instead_of_raw_kg_per_nm() -> None:
    """Performans hesabı ``row_fuel_per_nm`` kullanır: ``fuel_route_kg/80`` ham kg/nm'ye üstündür."""
    # Ham medyanlar: taban 3.20, şampiyon 3.30 (ham ile performans BAŞARISIZ olurdu).
    # Sabit rota (fuel_route_kg, 80 nm): taban 240→3.00, şampiyon 216→2.70 (−%10).
    base = _rows(fuel=3.20)
    champ = _rows(fuel=3.30)
    for row in base:
        row["fuel_route_kg"] = 240.0
    for row in champ:
        row["fuel_route_kg"] = 216.0
    result = wa.evaluate_acceptance(base, champ)
    perf = result["criteria"]["performance"]
    assert perf["ok"] is True
    assert perf["fuel_ok"] is True and perf["ci_ok"] is True
    assert perf["fuel_rel_delta"] == pytest.approx(-0.10, abs=1e-9)
    assert perf["fuel_ci95"][1] < 0.0
    assert perf["fuel_candidate_mean_kg_per_nm"] == pytest.approx(2.70)
    assert perf["fuel_incumbent_mean_kg_per_nm"] == pytest.approx(3.00)
    assert perf["n_fuel_pairs"] == 100
    # Kabul özeti medyanları da rota yakıtından gelir (ham 3.20/3.30 değil).
    assert result["configs"]["baseline"]["fuel_per_nm_kg_median"] == pytest.approx(3.00)
    assert result["configs"]["champion"]["fuel_per_nm_kg_median"] == pytest.approx(2.70)
    # Belge amaçlı: ham değerlerle rel. fark pozitif (+%3.125) olurdu.
    raw_rel = (3.30 - 3.20) / 3.20
    assert raw_rel > 0.0 and perf["fuel_rel_delta"] < 0.0


# ------------------------------------------------------------------ CLI


def _forbid_flights(**kwargs: Any) -> dict[str, Any]:
    raise AssertionError(f"uçuş başlatılmamalı: {sorted(kwargs)}")


def test_cli_help_exits_zero_without_flights(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        wa.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for token in (
        "--run-root",
        "--second-run-root",
        "--seed",
        "--count",
        "--workers",
        "--out",
        "--json",
        "--baseline",
        "--cruise-speedup",
        "9000–9099",
    ):
        assert token in out
    assert "--skip-flights" not in out


def test_cli_missing_required_run_root_exits_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        wa.main([])
    assert excinfo.value.code == 2
    assert "--run-root" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra",
    [
        ["--seed", "8999"],
        ["--seed", "9100"],
        ["--count", "0"],
        ["--workers", "0"],
        ["--cruise-speedup", "0"],
        ["--cruise-speedup", "nan"],
        ["--baseline", "family"],
        ["--bilinmeyen"],
    ],
)
def test_cli_usage_validation_exits_2(tmp_path: Path, extra: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        wa.main(["--run-root", str(tmp_path), *extra], run_fn=_forbid_flights)
    assert excinfo.value.code == 2
    assert not (tmp_path / "w12_acceptance.json").exists()


def test_cli_missing_run_files_returns_2_without_flights(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_dir = tmp_path / "yok"
    assert wa.main(["--run-root", str(missing_dir)], run_fn=_forbid_flights) == 2
    assert "koşu kökü bulunamadı" in capsys.readouterr().err

    empty = tmp_path / "bos"
    empty.mkdir()
    assert wa.main(["--run-root", str(empty)], run_fn=_forbid_flights) == 2
    assert "w12 koşu dosyası yok" in capsys.readouterr().err

    legacy = tmp_path / "legacy"
    _write_run_root(
        legacy, champion=_champion_defs("x"), strategy="legacy", score_version="w10-v1"
    )
    assert wa.main(["--run-root", str(legacy)], run_fn=_forbid_flights) == 2
    assert "w12 koşusu değil" in capsys.readouterr().err

    no_champ = tmp_path / "no_champ"
    _write_run_root(no_champ, champion=None)
    assert wa.main(["--run-root", str(no_champ)], run_fn=_forbid_flights) == 2
    assert "şampiyon tanımları okunamadı" in capsys.readouterr().err

    good = tmp_path / "good"
    _write_run_root(good, champion=_champion_defs("ok"))
    # İkinci koşu kökü bozuk → yine kullanım hatası (çıkış 2), hiç uçuş yok.
    bad_second = tmp_path / "bad_second"
    bad_second.mkdir()
    assert (
        wa.main(
            ["--run-root", str(good), "--second-run-root", str(bad_second)],
            run_fn=_forbid_flights,
        )
        == 2
    )
    assert "w12 koşu dosyası yok" in capsys.readouterr().err
    assert not (good / "w12_acceptance.json").exists()
    assert not (empty / "w12_acceptance.json").exists()


def test_cli_main_fake_run_fn_passing_gate4(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "run43"
    _write_run_root(
        root,
        champion=_champion_defs("champ43", 6300.0),
        params={"base_seed": 43, "cruise_speedup": 2.0, "count": 20},
    )
    root2 = tmp_path / "run44"
    _write_run_root(
        root2,
        champion=_champion_defs("champ44", 6350.0),
        params={"base_seed": 44, "cruise_speedup": 2.0, "count": 20},
    )
    base_rows, champ_rows, af_rows, sec_rows = _passing()
    rows_for = {
        "baseline": base_rows,
        "champion": champ_rows,
        "champion_airframe_only": af_rows,
        "second_champion": sec_rows,
    }
    calls: list[dict[str, Any]] = []

    def fake_run_fn(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        name = Path(kwargs["out_root"]).name
        return {
            "run_dir": str(Path(kwargs["out_root"]) / "gen0_run"),
            "flight_summaries": rows_for[name],
            "wall_s": 0.25,
        }

    rc = wa.main(
        [
            "--run-root",
            str(root),
            "--second-run-root",
            str(root2),
            "--workers",
            "3",
        ],
        run_fn=fake_run_fn,
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert [Path(call["out_root"]).name for call in calls] == [
        "baseline",
        "champion",
        "champion_airframe_only",
        "second_champion",
    ]
    for call in calls:
        assert call["seed"] == 9000
        assert call["count"] == 100
        assert call["generation"] == 0
        assert call["workers"] == 3
        assert call["cruise_speedup"] == pytest.approx(2.0)
        assert call["use_twin_commands"] is True
        assert call["write_telemetry"] is False
        assert call["write_snapshot"] is False
        assert call["screen"] is False
        assert call["complete_event"] is None
        assert call["failed_event"] == "w12_acceptance_run_failed"
        assert call["error_label"].startswith("W12 D4 kabul")
        scenarios = call["scenarios"]
        assert len(scenarios) == 100
        assert scenarios[0]["scenario_id"] == "m9000-000000"
        assert scenarios[-1]["scenario_id"] == "m9000-000099"
        assert scenarios[0]["seed"] == 9000
        assert len({s["scenario_id"] for s in scenarios}) == 100
    # Aynı senaryolar (CRN) ama her çağrıya ayrı kopya.
    assert [s["scenario_id"] for s in calls[0]["scenarios"]] == [
        s["scenario_id"] for s in calls[3]["scenarios"]
    ]
    assert calls[0]["scenarios"] is not calls[1]["scenarios"]
    by_name = {Path(call["out_root"]).name: call for call in calls}
    assert by_name["baseline"]["aircraft_def"]["aircraft_id"] != "champ43"
    assert by_name["champion"]["aircraft_def"]["aircraft_id"] == "champ43"
    assert by_name["champion"]["autopilot_def"]["name"] == "champ43-ap"
    # Birlikte tasarım: şampiyon gövde + TABAN otopilot.
    assert (
        by_name["champion_airframe_only"]["aircraft_def"]["aircraft_id"] == "champ43"
    )
    assert (
        by_name["champion_airframe_only"]["autopilot_def"]["name"]
        == by_name["baseline"]["autopilot_def"]["name"]
        == "gen0-baseline"
    )
    assert by_name["second_champion"]["aircraft_def"]["aircraft_id"] == "champ44"
    assert by_name["second_champion"]["autopilot_def"]["name"] == "champ44-ap"
    for call in calls:
        assert Path(call["out_root"]).parent == root / "acceptance"

    json_path = root / "w12_acceptance.json"
    assert json_path.is_file()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "w12_acceptance/1"
    assert payload["score_version"] == "w12-v2"
    assert payload["seed"] == 9000
    assert payload["count"] == 100
    assert payload["workers"] == 3
    assert payload["cruise_speedup"] == pytest.approx(2.0)
    assert payload["baseline"] == "example"
    assert payload["run_root"] == str(root)
    assert payload["second_run_root"] == str(root2)
    assert payload["out_root"] == str(root / "acceptance")
    assert payload["gate4_passed"] is True
    assert payload["failures"] == []
    assert payload["run_errors"] == {}
    assert payload["warnings"] == []
    assert payload["champion"]["candidate_id"] == "g000-champ43"
    assert payload["champion"]["source"] == str(root / "w12_report.json")
    assert payload["second_champion"]["candidate_id"] == "g000-champ44"
    assert set(payload["configs"].keys()) == set(rows_for.keys())
    assert set(payload["criteria"].keys()) == CRITERIA_KEYS
    assert payload["criteria"]["safety"]["ok"] is True
    assert payload["criteria"]["performance"]["fuel_rel_delta"] == pytest.approx(
        -0.06, abs=1e-9
    )
    assert payload["criteria"]["codesign"]["ok"] is True
    assert payload["criteria"]["reproducibility"]["ok"] is True
    assert set(payload["runs"].keys()) == set(rows_for.keys())
    for name in rows_for:
        run = payload["runs"][name]
        assert set(run.keys()) == {
            "ok",
            "error",
            "run_dir",
            "wall_s",
            "out_root",
            "flights",
        }
        assert run["ok"] is True
        assert run["error"] is None
        assert run["flights"] == 100
        assert run["wall_s"] == pytest.approx(0.25)
        assert run["out_root"] == str(root / "acceptance" / name)
        assert run["run_dir"] == str(root / "acceptance" / name / "gen0_run")
    assert set(payload.keys()) == TOP_KEYS | {
        "run_root",
        "second_run_root",
        "out_root",
        "workers",
        "cruise_speedup",
        "baseline",
        "champion",
        "second_champion",
        "runs",
        "run_errors",
        "warnings",
    }
    assert "KAPI 4: GEÇTİ" in captured.out
    assert f"JSON: {json_path}" in captured.out


def test_cli_main_without_second_run_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EVO_WORKERS", "6")
    root = tmp_path / "run43"
    _write_run_root(root, champion=_champion_defs("champ43"))
    out_dir = tmp_path / "custom_out"
    json_path = tmp_path / "reports" / "kabul.json"
    base_rows, champ_rows, af_rows, _ = _passing()
    rows_for = {
        "baseline": base_rows,
        "champion": champ_rows,
        "champion_airframe_only": af_rows,
    }
    calls: list[dict[str, Any]] = []

    def fake_run_fn(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        name = Path(kwargs["out_root"]).name
        return {"run_dir": None, "flight_summaries": rows_for[name], "wall_s": 1.5}

    rc = wa.main(
        [
            "--run-root",
            str(root),
            "--out",
            str(out_dir),
            "--json",
            str(json_path),
        ],
        run_fn=fake_run_fn,
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert [Path(call["out_root"]).name for call in calls] == [
        "baseline",
        "champion",
        "champion_airframe_only",
    ]
    for call in calls:
        assert Path(call["out_root"]).parent == out_dir
        assert call["workers"] == 6  # EVO_WORKERS ortamı (--workers yok)
        assert call["cruise_speedup"] == pytest.approx(1.0)
    assert json_path.is_file()
    assert not (root / "w12_acceptance.json").exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["gate4_passed"] is False
    assert payload["workers"] == 6
    assert payload["out_root"] == str(out_dir)
    assert payload["second_run_root"] is None
    assert payload["second_champion"] is None
    assert payload["criteria"]["reproducibility"] is None
    assert "second_champion" not in payload["configs"]
    assert "second_champion" not in payload["runs"]
    assert payload["criteria"]["safety"]["ok"] is True
    assert payload["criteria"]["performance"]["ok"] is True
    assert payload["criteria"]["codesign"]["ok"] is True
    assert any(
        "ikinci evrim tohumu koşusu yok" in line for line in payload["failures"]
    )
    assert "KAPI 4: KALDI" in captured.out
    assert "YOK (atlanamaz)" in captured.out
    assert f"JSON: {json_path}" in captured.out


def test_cli_fake_run_error_returns_1_and_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "run43"
    _write_run_root(root, champion=_champion_defs("champ43"))
    base_rows, _, af_rows, _ = _passing()

    def fake_run_fn(**kwargs: Any) -> dict[str, Any]:
        name = Path(kwargs["out_root"]).name
        if name == "champion":
            raise RuntimeError("patladı")
        rows = base_rows if name == "baseline" else af_rows
        return {
            "run_dir": str(Path(kwargs["out_root"]) / "gen0_run"),
            "flight_summaries": rows,
            "wall_s": 0.1,
        }

    rc = wa.main(["--run-root", str(root), "--workers", "2"], run_fn=fake_run_fn)
    captured = capsys.readouterr()
    assert rc == 1
    payload = json.loads((root / "w12_acceptance.json").read_text(encoding="utf-8"))
    assert payload["gate4_passed"] is False
    assert payload["runs"]["champion"]["ok"] is False
    assert "RuntimeError: patladı" in payload["runs"]["champion"]["error"]
    assert payload["runs"]["baseline"]["ok"] is True
    assert payload["runs"]["champion_airframe_only"]["ok"] is True
    assert payload["run_errors"] == {"champion": "RuntimeError: patladı"}
    assert payload["failures"][0] == "koşum hatası: champion: RuntimeError: patladı"
    assert payload["configs"]["champion"]["flights"] == 0
    assert "koşum hatası: RuntimeError: patladı" in captured.err
    assert "KAPI 4: KALDI" in captured.out


def test_cli_state_only_root_and_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "run43"
    _write_run_root(
        root,
        champion=_champion_defs("state-champ"),
        params={"base_seed": 43, "cruise_speedup": 1.0},
        file_name="w12_state.json",
    )
    root2 = tmp_path / "run43b"
    _write_run_root(
        root2,
        champion=_champion_defs("other-champ"),
        params={"base_seed": 43, "cruise_speedup": 4.0},
    )
    base_rows, champ_rows, af_rows, sec_rows = _passing()
    rows_for = {
        "baseline": base_rows,
        "champion": champ_rows,
        "champion_airframe_only": af_rows,
        "second_champion": sec_rows,
    }
    calls: list[dict[str, Any]] = []

    def fake_run_fn(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {
            "run_dir": None,
            "flight_summaries": rows_for[Path(kwargs["out_root"]).name],
            "wall_s": 0.0,
        }

    rc = wa.main(
        [
            "--run-root",
            str(root),
            "--second-run-root",
            str(root2),
            "--workers",
            "2",
        ],
        run_fn=fake_run_fn,
    )
    capsys.readouterr()
    assert rc == 0
    assert all(call["cruise_speedup"] == pytest.approx(1.0) for call in calls)
    payload = json.loads((root / "w12_acceptance.json").read_text(encoding="utf-8"))
    assert payload["gate4_passed"] is True
    assert Path(payload["champion"]["source"]).name == "w12_state.json"
    assert Path(payload["second_champion"]["source"]).name == "w12_report.json"
    warnings = payload["warnings"]
    assert any("cruise_speedup" in line for line in warnings)
    assert any("aynı base_seed" in line for line in warnings)
    assert payload["runs"]["champion"]["run_dir"] is None
    assert payload["runs"]["champion"]["flights"] == 100


def test_cli_fake_run_fn_missing_inline_rows_reads_flight_summaries_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "run43"
    _write_run_root(root, champion=_champion_defs("champ43"))
    base_rows, champ_rows, af_rows, sec_rows = _passing()
    rows_for = {
        "baseline": base_rows,
        "champion": champ_rows,
        "champion_airframe_only": af_rows,
        "second_champion": sec_rows,
    }

    def fake_run_fn(**kwargs: Any) -> dict[str, Any]:
        out_root = Path(kwargs["out_root"])
        run_dir = out_root / "gen0_run"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "flight_summaries.json").write_text(
            json.dumps(rows_for[out_root.name], ensure_ascii=False), encoding="utf-8"
        )
        return {"run_dir": str(run_dir), "wall_s": 0.2}

    rc = wa.main(
        [
            "--run-root",
            str(root),
            "--second-run-root",
            str(root),
            "--workers",
            "2",
        ],
        run_fn=fake_run_fn,
    )
    assert rc == 0
    payload = json.loads((root / "w12_acceptance.json").read_text(encoding="utf-8"))
    assert payload["gate4_passed"] is True
    assert payload["configs"]["champion"]["flights"] == 100
    assert payload["runs"]["baseline"]["flights"] == 100
    # Aynı kök iki kez verilince aynı base_seed uyarısı düşer.
    assert any("aynı base_seed" in line for line in payload["warnings"])


def test_write_json_creates_parent_and_roundtrips(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "kabul.json"
    rel_path = Path("artifacts") / "x"
    payload = {"x": 1, "yol": rel_path, "tr": "ğüşiöç", "none": None}
    written = wa.write_json(target, payload)
    assert written == target
    loaded = json.loads(target.read_text(encoding="utf-8"))
    assert loaded == {"x": 1, "yol": str(rel_path), "tr": "ğüşiöç", "none": None}
