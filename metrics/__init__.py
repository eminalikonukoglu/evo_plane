"""A7 — Metrik & Kök Neden paketi (plan.md §14.1 A7 satırı, §6 ölçüm tanımı).

``flight_summary`` kayıtlarını nesil metriklerine çevirir
(``contracts/schemas/metrics.schema.json``), kural tabanlı kök neden
sınıflandırması (fiziksel/kontrol etiketleri) ve plateau dedektörü sunar
(plan.md §2 karar 17). ``actions`` modülü kök neden etiketlerini plan.md
§4 Adım 6'daki evrim aksiyonlarına haritalar: fiziksel kök neden gövdeye
(A2), kontrol kök neden otopilota (A5) gider. ``strategy`` modülü ise
gece koşusu bulgusuna (G −%53.9, başarı ±0.0) yanıt olarak aksiyon
ağırlıklarını uyarlar: durgunlukta adım boost'u ve iniş-lehine öncelik
eğimi (plan.md §7-§8; karar 16-17). RCA kuralları Faz 2'de
ML/istatistikle rafine edilecektir (plan.md §11 Faz 2).

Dışa açılan isimler tembel yüklenir (PEP 562); böylece
``python -m metrics.engine`` demo koşumunda modül çift-import uyarısı
üretilmez.

Sahiplik: A7 (plan.md §14.2) — yazma hakkı yalnızca ``metrics/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

_ENGINE_NAMES: tuple[str, ...] = (
    "FAILURE_REASONS",
    "OUTCOMES",
    "PLATEAU_THRESHOLD_PCT",
    "PLATEAU_WINDOW",
    "RCA_APPROACH_ENERGY_EXCESS",
    "RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT",
    "RCA_FLARE_SPEED_LAW",
    "RCA_HEAVY_SHEAR_CRASH",
    "RCA_LATE_FLARE",
    "RCA_LATERAL_ENERGY_MGMT",
    "RCA_RUDDER_SATURATION_CROSSWIND",
    "RCA_SHEAR_ENERGY_MGMT",
    "RCA_TAILSTRIKE_HIGH_WEIGHT",
    "RCA_TRAJECTORY_TRACKING_WEAKNESS",
    "RCA_WIND_SHEAR_ENERGY_MGMT",
    "MetricsEngine",
    "classify_root_cause",
    "detect_plateau",
    "evaluate",
)

_ACTION_NAMES: tuple[str, ...] = (
    "ACTION_TABLE",
    "RCA_ALIASES",
    "ActionType",
    "Direction",
    "EvolutionAction",
    "explain",
    "recommend",
)

_STRATEGY_NAMES: tuple[str, ...] = (
    "BOOST_CEILING",
    "BOOST_FIRST",
    "BOOST_SECOND",
    "CRUISE_TILT_DOWN",
    "DOMINANCE_MASS_SHARE",
    "LANDING_TILT_UP",
    "MAX_G_LIMIT",
    "PLATEAU_STATUS_EVOLVING",
    "PLATEAU_STATUS_INSUFFICIENT",
    "PLATEAU_STATUS_PLATEAU",
    "STAGNATION_IMPROVEMENT_PCT",
    "SUCCESS_TARGET_RATE",
    "AdaptiveActions",
    "StrategyInput",
    "adapt_actions",
    "boost_factor",
    "next_objective_focus",
    "stagnant_rounds",
)

# PLE0605: __all__ statik liste literal'i olmalı; sıralama (üst harf önce)
# ruff/geliştirme geleneğiyle uyumludur ve elle korunur.
__all__ = [
    "ACTION_TABLE",
    "BOOST_CEILING",
    "BOOST_FIRST",
    "BOOST_SECOND",
    "CRUISE_TILT_DOWN",
    "DOMINANCE_MASS_SHARE",
    "FAILURE_REASONS",
    "LANDING_TILT_UP",
    "MAX_G_LIMIT",
    "OUTCOMES",
    "PLATEAU_STATUS_EVOLVING",
    "PLATEAU_STATUS_INSUFFICIENT",
    "PLATEAU_STATUS_PLATEAU",
    "PLATEAU_THRESHOLD_PCT",
    "PLATEAU_WINDOW",
    "RCA_ALIASES",
    "RCA_APPROACH_ENERGY_EXCESS",
    "RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT",
    "RCA_FLARE_SPEED_LAW",
    "RCA_HEAVY_SHEAR_CRASH",
    "RCA_LATERAL_ENERGY_MGMT",
    "RCA_LATE_FLARE",
    "RCA_RUDDER_SATURATION_CROSSWIND",
    "RCA_SHEAR_ENERGY_MGMT",
    "RCA_TAILSTRIKE_HIGH_WEIGHT",
    "RCA_TRAJECTORY_TRACKING_WEAKNESS",
    "RCA_WIND_SHEAR_ENERGY_MGMT",
    "STAGNATION_IMPROVEMENT_PCT",
    "SUCCESS_TARGET_RATE",
    "ActionType",
    "AdaptiveActions",
    "Direction",
    "EvolutionAction",
    "MetricsEngine",
    "StrategyInput",
    "adapt_actions",
    "boost_factor",
    "classify_root_cause",
    "detect_plateau",
    "evaluate",
    "explain",
    "next_objective_focus",
    "recommend",
    "stagnant_rounds",
]

# Dışa açık isimler üç modülden gelir: metrics.engine, metrics.actions ve
# metrics.strategy.
_EXPORT_MODULES: dict[str, str] = (
    {name: ".engine" for name in _ENGINE_NAMES}
    | {name: ".actions" for name in _ACTION_NAMES}
    | {name: ".strategy" for name in _STRATEGY_NAMES}
)


def __getattr__(name: str) -> Any:
    """Paket düzeyinde tembel dışa aktarım (PEP 562)."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"metrics paketinde {name!r} yok")
    import importlib

    return getattr(importlib.import_module(module_name, __name__), name)


def __dir__() -> list[str]:
    """``dir(metrics)`` için dışa açık isimleri döndürür."""
    return sorted(__all__)
