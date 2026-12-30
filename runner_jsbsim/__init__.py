"""A4 — JSBSim Koşumcu paketi (plan.md §14.1 A4 satırı).

Tier-1 hızlı eleme koşumu: JSBSim headless toplu koşum + PX4 ikizi
kontrolcüsü, ``multiprocessing`` ile 5 süreç (plan.md §2 karar 24),
porsiyon batching'i ve watchdog. Gerçek uçuş koşumu ``flight`` modülündedir
(``run_flight``: tek senaryo = gerçek JSBSim fiziği + PX4 ikizi çağrısı +
Gen-0 taban yedeği); ``runner`` modülü havuzu işçilere dağıtır ve sonuçları
``flight_summary`` sözleşmesine eşler. ``smoke`` modülü Faz 1 smoke-test
koşumunu (``run_smoke``) ve Tier-1 maliyet sabiti ölçümünü
(``Tier1CostEstimate``) taşır. ``profile`` modülü paralel ölçekleme
eğrisini (``run_scaling_profile``) ve 1M ekstrapolasyonunu (``extrapolate``)
taşır. ``jsbsim`` içe aktarımı tembeldir: ``_lazy.require_jsbsim``
üzerinden yapılır.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``
klasöründedir.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "DEFAULT_AUTOPILOT_DEF",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_WORKERS",
    "DRIVABLE_FCS_CHANNELS",
    "FAILURE_REASONS",
    "LEGACY_AUTOPILOT_DEF",
    "NEW_FAILURE_REASONS",
    "OUTCOMES",
    "Tier1CostEstimate",
    "Tier1Runner",
    "chunked",
    "extrapolate",
    "main",
    "plan_batches",
    "require_jsbsim",
    "run_flight",
    "run_scaling_profile",
    "run_smoke",
    "summarize",
    "worker_entry",
]

_EXPORT_MODULES: dict[str, str] = {
    "DEFAULT_AUTOPILOT_DEF": ".flight",
    "DEFAULT_BATCH_SIZE": ".runner",
    "DEFAULT_TIMEOUT_S": ".runner",
    "DEFAULT_WORKERS": ".runner",
    "DRIVABLE_FCS_CHANNELS": ".flight",
    "FAILURE_REASONS": ".runner",
    "LEGACY_AUTOPILOT_DEF": ".flight",
    "NEW_FAILURE_REASONS": ".flight",
    "OUTCOMES": ".runner",
    "Tier1CostEstimate": ".smoke",
    "Tier1Runner": ".runner",
    "chunked": ".runner",
    "extrapolate": ".profile",
    "main": ".runner",
    "plan_batches": ".runner",
    "require_jsbsim": "._lazy",
    "run_flight": ".flight",
    "run_scaling_profile": ".profile",
    "run_smoke": ".smoke",
    "summarize": ".runner",
    "worker_entry": ".runner",
}


def __getattr__(name: str) -> Any:
    """Paket düzeyinde tembel dışa aktarım (PEP 562)."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"runner_jsbsim paketinde {name!r} yok")
    import importlib

    return getattr(importlib.import_module(module_name, __name__), name)


def __dir__() -> list[str]:
    """``dir(runner_jsbsim)`` için dışa açık isimleri döndürür."""
    return sorted(__all__)
