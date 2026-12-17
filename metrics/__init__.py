"""A7 — Metrik & Kök Neden paketi (plan.md §14.1 A7 satırı, §6 ölçüm tanımı).

``flight_summary`` kayıtlarını nesil metriklerine çevirir
(``contracts/schemas/metrics.schema.json``), kural tabanlı kök neden
sınıflandırması (fiziksel/kontrol etiketleri) ve plateau dedektörü sunar
(plan.md §2 karar 17). RCA kuralları Faz 2'de ML/istatistikle rafine
edilecektir (plan.md §11 Faz 2).

Dışa açılan isimler tembel yüklenir (PEP 562); böylece
``python -m metrics.engine`` demo koşumunda modül çift-import uyarısı
üretilmez.

Sahiplik: A7 (plan.md §14.2) — yazma hakkı yalnızca ``metrics/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "FAILURE_REASONS",
    "OUTCOMES",
    "PLATEAU_THRESHOLD_PCT",
    "PLATEAU_WINDOW",
    "RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT",
    "RCA_LATE_FLARE",
    "RCA_RUDDER_SATURATION_CROSSWIND",
    "RCA_TAILSTRIKE_HIGH_WEIGHT",
    "RCA_TRAJECTORY_TRACKING_WEAKNESS",
    "RCA_WIND_SHEAR_ENERGY_MGMT",
    "MetricsEngine",
    "classify_root_cause",
    "detect_plateau",
    "evaluate",
]

# Dışa açık tüm isimler tek modülden gelir: metrics.engine.
_EXPORT_MODULES: dict[str, str] = {name: ".engine" for name in __all__}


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
