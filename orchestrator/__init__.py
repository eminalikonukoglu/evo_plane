"""A1 — Orkestratör paketi (plan.md §3, §4, §14.1).

Self-Evolving UAV projesinin nesil döngüsünü yöneten orkestratör modülü.
A1'in sorumluluğu: nesil döngüsü durum makinesi, yapılandırma (config),
CLI, gen dizin yönetimi ve agent dağıtımı.

* Yazma sahipliği: yalnızca ``orchestrator/`` klasörü (plan.md §14.2).
* Üretilen çıktı: ``gen_state.json`` (plan.md §14.1).
* Tüketilen: tüm sözleşmeler yalnızca okuma amaçlı (plan.md §14.3).

Alt modüller:

* ``orchestrator.config``  — ``OrchestratorConfig``: eşikler + doğrulama.
* ``orchestrator.state``   — ``GenState``: nesil durum makinesi.
* ``orchestrator.cli``     — ``status`` / ``run`` komut satırı arayüzü.
"""

from __future__ import annotations

from orchestrator.config import OrchestratorConfig
from orchestrator.state import PHASES, GenState

__all__ = ["PHASES", "GenState", "OrchestratorConfig"]
__version__ = "0.1.0"
