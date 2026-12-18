"""A3 — Senaryo Üretici paketi (plan.md §14.1 A3 satırı, §6 senaryo tanımı).

Grid + Monte Carlo hibrit senaryo havuzları; rüzgâr/gust/shear modeli,
kütle/CG aralıkları ve 4 arıza türü. ``mission`` modülü tam görev profilini
(kalkış → tırmanış → seyir → alçalma → yaklaşma → iniş) tanımlar ve A7'nin
``mission_profile`` aksiyonlarını bu profil üzerinde uygular (profil
evrimi). ``failure_profile`` modülü arıza profil dağılımını taşır: tür
başına kritik-faz öncelikli başlangıç ağırlıkları, tür başına şiddet
bantları ve tek-arıza eşlik sınırı (``FailureDistribution``); MC üretimi
ve ``gen_failure_stratified`` tür-faz dengeli set bunu kullanır. Havuz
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
    "FAILURE_KINDS",
    "FAILURE_TYPES",
    "FULL_MISSION",
    "ONSET_PHASES",
    "PHASE_NAME_TO_ONSET_PHASE",
    "PROFILE_CONTRACT_NOTE",
    "PROFILE_VALUES",
    "WIND_MAX_KT",
    "Failure",
    "FailureDistribution",
    "MissionPhase",
    "ProfileActionResult",
    "ProfileAppliedAction",
    "ProfileSkippedAction",
    "Scenario",
    "ScenarioGenerator",
    "Wind",
    "apply_profile_actions",
    "apply_wind_scale",
    "count_failure_cells",
    "format_failure_matrix",
    "gen_failure_stratified",
    "gen_mission_scenarios",
    "inject_phase",
    "sample_failure",
]

_EXPORT_MODULES: dict[str, str] = {
    "DEFAULT_FAILURE_DISTRIBUTION": ".failure_profile",
    "FAILURE_KINDS": ".failure_profile",
    "FAILURE_TYPES": ".models",
    "FULL_MISSION": ".mission",
    "ONSET_PHASES": ".models",
    "PHASE_NAME_TO_ONSET_PHASE": ".mission",
    "PROFILE_CONTRACT_NOTE": ".mission",
    "PROFILE_VALUES": ".mission",
    "WIND_MAX_KT": ".mission",
    "Failure": ".models",
    "FailureDistribution": ".failure_profile",
    "MissionPhase": ".mission",
    "ProfileAppliedAction": ".mission",
    "ProfileActionResult": ".mission",
    "ProfileSkippedAction": ".mission",
    "Scenario": ".models",
    "Wind": ".models",
    "ScenarioGenerator": ".generator",
    "apply_profile_actions": ".mission",
    "apply_wind_scale": ".mission",
    "count_failure_cells": ".failure_profile",
    "format_failure_matrix": ".failure_profile",
    "gen_failure_stratified": ".failure_profile",
    "gen_mission_scenarios": ".mission",
    "inject_phase": ".mission",
    "sample_failure": ".failure_profile",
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
