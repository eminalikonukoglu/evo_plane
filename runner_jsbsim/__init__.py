"""A4 — JSBSim Koşumcu paketi (plan.md §14.1 A4 satırı).

Tier-1 hızlı eleme koşumu: JSBSim headless toplu koşum + PX4 ikizi
kontrolcüsü, ``multiprocessing`` ile 5 süreç (plan.md §2 karar 24),
porsiyon batching'i ve watchdog. Bu iskelette koşum mantığı Faz 1'de
etkinleşir (plan.md §11); ``chunked``, ``plan_batches`` ve ``summarize``
yardımcıları şimdiden gerçek ve test edilebilirdir. ``smoke`` modülü Faz 1
smoke-test koşumunu (``run_smoke``) ve Tier-1 maliyet sabiti ölçümünü
(``Tier1CostEstimate``) taşır. ``jsbsim`` içe aktarımı tembeldir:
``_lazy.require_jsbsim`` üzerinden yapılır.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``
klasöründedir.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_WORKERS",
    "FAILURE_REASONS",
    "OUTCOMES",
    "Tier1CostEstimate",
    "Tier1Runner",
    "chunked",
    "plan_batches",
    "require_jsbsim",
    "run_smoke",
    "summarize",
    "worker_entry",
]

_EXPORT_MODULES: dict[str, str] = {
    "DEFAULT_BATCH_SIZE": ".runner",
    "DEFAULT_TIMEOUT_S": ".runner",
    "DEFAULT_WORKERS": ".runner",
    "FAILURE_REASONS": ".runner",
    "OUTCOMES": ".runner",
    "Tier1CostEstimate": ".smoke",
    "Tier1Runner": ".runner",
    "chunked": ".runner",
    "plan_batches": ".runner",
    "require_jsbsim": "._lazy",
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
