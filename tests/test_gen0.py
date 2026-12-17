"""Gen 0 plan üretici iş mantığı testleri (A10 QA & Entegrasyon).

``orchestrator/gen0.py`` modülünün gerçek davranışını denetler:

* ``build_plan`` varsayılanları (plan.md karar 29 + §5/§6: f16_base,
  px4_default, 1500 havuz, 1M/30k bütçe, 5 işçi)
* ``validate_plan`` kuralları: Tier-2 huni oranı (%5), pozitiflik, havuz
  bütçesi, boş kimlik alanları
* ``to_json`` determinizmi ve JSON yuvarlama gezisi
"""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from orchestrator.gen0 import (
    AIRCRAFT_ID_DEFAULT,
    AUTOPILOT_DEFAULT,
    CONTRACT_SCHEMAS,
    MISSION_PROFILE_DEFAULT,
    PLAN_VERSION,
    SCENARIO_POOL_DEFAULT,
    TIER1_BUDGET_DEFAULT,
    TIER2_BUDGET_DEFAULT,
    WORKERS_DEFAULT,
    Gen0Plan,
    build_plan,
    to_json,
    validate_plan,
)


def test_default_plan_values_match_plan_md() -> None:
    """Varsayılan plan plan.md kararlarına birebir uymalı (f16_base, 1500/1M/30k/5)."""
    plan = build_plan()

    assert plan.aircraft_id == AIRCRAFT_ID_DEFAULT == "f16_base"
    assert plan.autopilot == AUTOPILOT_DEFAULT == "px4_default"
    assert plan.mission_profile == MISSION_PROFILE_DEFAULT == "full_mission_v1"
    assert plan.scenario_pool_size == SCENARIO_POOL_DEFAULT == 1500
    assert plan.tier1_budget == TIER1_BUDGET_DEFAULT == 1_000_000
    assert plan.tier2_budget == TIER2_BUDGET_DEFAULT == 30_000
    assert plan.workers == WORKERS_DEFAULT == 5
    assert plan.plan_version == PLAN_VERSION == "1.0.0"


def test_default_plan_references_all_frozen_contracts() -> None:
    """Plan, §14.3'teki 7 donmuş sözleşmenin tamamını referanslamalı."""
    plan = build_plan()

    assert plan.contracts == CONTRACT_SCHEMAS
    assert len(plan.contracts) == 7


def test_default_plan_passes_validation() -> None:
    """Varsayılan plan (30k ≤ %5 × 1M = 50k) tüm kurallardan geçmeli."""
    assert validate_plan(build_plan()) == []


def test_tier2_over_five_percent_of_tier1_is_rejected() -> None:
    """Tier-2, Tier-1'in %5'ini aşarsa hata raporlanmalı (huni oranı, plan.md §4)."""
    plan = Gen0Plan(tier1_budget=1_000, tier2_budget=51, scenario_pool_size=1_000)

    issues = validate_plan(plan)

    tier2_issues = [issue for issue in issues if "tier2_budget" in issue]
    assert tier2_issues, "aşan tier2 bütçesi raporlanmalı"
    assert any("aşamaz" in issue for issue in tier2_issues)


def test_tier2_at_exact_ceiling_is_accepted() -> None:
    """Tier-2 tam tavan değerdeyse (%5 × tier1) ihlal OLMAMALI (kapalı aralık)."""
    plan = Gen0Plan(tier1_budget=1_000, tier2_budget=50, scenario_pool_size=1_000)

    assert validate_plan(plan) == []


def test_scenario_pool_over_tier1_budget_is_rejected() -> None:
    """Senaryo havuzu Tier-1 bütçesini aşamaz (havuz ⊆ bütçe)."""
    plan = Gen0Plan(tier1_budget=1_000, scenario_pool_size=1_001)

    issues = validate_plan(plan)

    assert any("scenario_pool_size" in issue for issue in issues)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("scenario_pool_size", 0),
        ("tier1_budget", 0),
        ("tier2_budget", 0),
        ("workers", 0),
        ("workers", -3),
    ],
)
def test_nonpositive_fields_are_flagged(field: str, value: int) -> None:
    """Bütçe/havuz/işçi alanları en az 1 olmalı; 0 ve negatifler raporlanmalı."""
    plan = Gen0Plan(**{field: value})

    issues = validate_plan(plan)

    assert any(field in issue for issue in issues), f"{field}={value} raporlanmalı"
    assert any("en az 1" in issue for issue in issues)


@pytest.mark.parametrize("field", ["aircraft_id", "autopilot", "mission_profile"])
def test_empty_identity_fields_are_flagged(field: str) -> None:
    """Kimlik alanları boş olamaz (karar 29 / §5 / §6 referanslı ihlal mesajı)."""
    plan = Gen0Plan(**{field: ""})

    issues = validate_plan(plan)

    assert any(field in issue for issue in issues), f"boş {field} raporlanmalı"


def test_build_plan_maps_config_aliases_and_ignores_unknowns() -> None:
    """Takma adlar (tier1_scenarios...) alanlara eşlenir; bilinmeyenler yoksayılır."""
    plan = build_plan(
        {
            "tier1_scenarios": 500,
            "tier2_validations": 10,
            "max_processes": 2,
            "bilinmeyen_anahtar": "yoksay",
        }
    )

    assert plan.tier1_budget == 500
    assert plan.tier2_budget == 10
    assert plan.workers == 2
    assert plan.aircraft_id == AIRCRAFT_ID_DEFAULT, "dokunulmayan alan varsayılanda kalmalı"


def test_build_plan_cannot_override_version_or_contracts_shape() -> None:
    """``plan_version`` koddan gelir (geçersiz kılınamaz); ``contracts`` list→tuple."""
    plan = build_plan({"plan_version": "9.9.9", "contracts": ["a.json", "b.json"]})

    assert plan.plan_version == PLAN_VERSION
    assert plan.contracts == ("a.json", "b.json")


def test_build_plan_none_and_empty_config_give_same_defaults() -> None:
    """``None`` ve boş sözlük aynı varsayılan planı üretmeli."""
    assert build_plan(None) == build_plan({})
    assert build_plan({}) == Gen0Plan()


def test_to_json_is_deterministic_and_round_trips() -> None:
    """Aynı plan iki kez aynı JSON'u üretmeli; metin JSON'a geri okunabilmeli."""
    plan = build_plan()

    first = to_json(plan)
    second = to_json(plan)

    assert first == second, "to_json deterministik olmalı"
    assert first.endswith("\n"), "sondaki satır sonu dahil olmalı"
    # JSON'da demet (contracts) liste olur; yuvarlama gezisi alanları korumalı.
    expected = asdict(plan)
    expected["contracts"] = list(expected["contracts"])
    assert json.loads(first) == expected
    assert '"f16_base"' in first  # ensure_ascii=False Türkçe/UTF-8 dostu çıktı
