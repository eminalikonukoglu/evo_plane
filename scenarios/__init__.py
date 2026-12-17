"""A3 — Senaryo Üretici paketi (plan.md §14.1 A3 satırı, §6 senaryo tanımı).

Grid + Monte Carlo hibrit senaryo havuzları; rüzgâr/gust/shear modeli,
kütle/CG aralıkları ve 4 arıza türü. Havuz bellek içi ``list[Scenario]``
döner; parquet serileştirme tüketici agent'ın (A4) işidir.

Dışa açılan isimler tembel yüklenir (PEP 562); böylece
``python -m scenarios.generator`` çalışırken modül çift-import uyarısı
üretilmez.

Sahiplik: A3 (plan.md §14.2) — yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "FAILURE_TYPES",
    "ONSET_PHASES",
    "Failure",
    "Scenario",
    "ScenarioGenerator",
    "Wind",
]

_EXPORT_MODULES: dict[str, str] = {
    "FAILURE_TYPES": ".models",
    "ONSET_PHASES": ".models",
    "Failure": ".models",
    "Scenario": ".models",
    "Wind": ".models",
    "ScenarioGenerator": ".generator",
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
