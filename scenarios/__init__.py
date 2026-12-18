"""A3 — Senaryo Üretici paketi (plan.md §14.1 A3 satırı, §6 senaryo tanımı).

Grid + Monte Carlo hibrit senaryo havuzları; rüzgâr/gust/shear modeli,
kütle/CG aralıkları ve 4 arıza türü. ``mission`` modülü tam görev profilini
(kalkış → tırmanış → seyir → alçalma → yaklaşma → iniş) tanımlar ve A7'nin
``mission_profile`` aksiyonlarını bu profil üzerinde uygular (profil
evrimi). ``failure_profile`` modülü arıza profil dağılımını taşır: tür
başına kritik-faz öncelikli başlangıç ağırlıkları, tür başına şiddet
bantları, tek-arıza eşlik sınırı (``FailureDistribution``); MC üretimi
ve ``gen_failure_stratified`` tür-faz dengeli set bunu kullanır.
``tier2_priority`` modülü plan risk 2 önlemini taşır: Tier-2 dar gerçek
PX4 SITL bütçesini aşırılık skoru + tür-faz hücre kapsaması + tohumlu
eşitlik bozma ile sınırda senaryolara harcar. Havuz
bellek içi ``list[Scenario]`` döner; parquet serileştirme tüketici
agent'ın (A4) işidir.

Dışa açılan isimler tembel yüklenir (PEP 562); böylece
``python -m scenarios.generator`` çalışırken modül çift-import uyarısı
üretilmez.

Sahiplik: A3 (plan.md §14.2) — yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "DEFAULT_FAILURE_DISTRIBUTION",
    "DEFAULT_PRIORITY_WEIGHTS",
    "FAILURE_KINDS",
    "FAILURE_TYPES",
    "FULL_MISSION",
    "ONSET_PHASES",
    "PHASE_CRITICALITY",
    "PHASE_NAME_TO_ONSET_PHASE",
    "PROFILE_CONTRACT_NOTE",
    "PROFILE_VALUES",
    "TIER2_CELLS",
    "TIER2_CELL_COUNT",
    "TYPE_CRITICALITY",
    "WIND_MAX_KT",
    "Failure",
    "FailureDistribution",
    "MissionPhase",
    "PriorityWeights",
    "ProfileActionResult",
    "ProfileAppliedAction",
    "ProfileSkippedAction",
    "RejectionEntry",
    "Scenario",
    "ScenarioGenerator",
    "SelectionReport",
    "Wind",
    "apply_profile_actions",
    "apply_wind_scale",
    "count_failure_cells",
    "coverage_report",
    "format_coverage",
    "format_failure_matrix",
    "gen_failure_stratified",
    "gen_mission_scenarios",
    "inject_phase",
    "sample_failure",
    "score_components",
    "score_scenario",
    "select_for_tier2",
]

_EXPORT_MODULES: dict[str, str] = {
    "DEFAULT_FAILURE_DISTRIBUTION": ".failure_profile",
    "DEFAULT_PRIORITY_WEIGHTS": ".tier2_priority",
    "FAILURE_KINDS": ".failure_profile",
    "FAILURE_TYPES": ".models",
    "FULL_MISSION": ".mission",
    "ONSET_PHASES": ".models",
    "PHASE_CRITICALITY": ".tier2_priority",
    "PHASE_NAME_TO_ONSET_PHASE": ".mission",
    "PROFILE_CONTRACT_NOTE": ".mission",
    "PROFILE_VALUES": ".mission",
    "WIND_MAX_KT": ".mission",
    "Failure": ".models",
    "FailureDistribution": ".failure_profile",
    "MissionPhase": ".mission",
    "PriorityWeights": ".tier2_priority",
    "ProfileAppliedAction": ".mission",
    "ProfileActionResult": ".mission",
    "ProfileSkippedAction": ".mission",
    "RejectionEntry": ".tier2_priority",
    "Scenario": ".models",
    "Wind": ".models",
    "ScenarioGenerator": ".generator",
    "SelectionReport": ".tier2_priority",
    "TIER2_CELL_COUNT": ".tier2_priority",
    "TIER2_CELLS": ".tier2_priority",
    "TYPE_CRITICALITY": ".tier2_priority",
    "apply_profile_actions": ".mission",
    "apply_wind_scale": ".mission",
    "count_failure_cells": ".failure_profile",
    "coverage_report": ".tier2_priority",
    "format_coverage": ".tier2_priority",
    "format_failure_matrix": ".failure_profile",
    "gen_failure_stratified": ".failure_profile",
    "gen_mission_scenarios": ".mission",
    "inject_phase": ".mission",
    "sample_failure": ".failure_profile",
    "score_components": ".tier2_priority",
    "score_scenario": ".tier2_priority",
    "select_for_tier2": ".tier2_priority",
}


def __getattr__(name: str) -> Any:
    """Paket düzeyinde tembel dışa aktarım (PEP 562)."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"scenarios paketinde {name!r} yok")
    import importlib

    return getattr(importlib.import_module(module_name, __name__), name)


def __dir__() -> list[str]:
    """``dir(scenarios)`` için dışa açık isimleri döndürür."""
    return sorted(__all__)
