"""A1 — Orkestratör paketi (plan.md §3, §4, §14.1).

Self-Evolving UAV projesinin nesil döngüsünü yöneten orkestratör modülü.
A1'in sorumluluğu: nesil döngüsü durum makinesi, yapılandırma (config),
CLI, gen dizin yönetimi ve agent dağıtımı.

* Yazma sahipliği: yalnızca ``orchestrator/`` klasörü (plan.md §14.2).
* Üretilen çıktı: ``gen_state.json`` (plan.md §14.1).
* Tüketilen: tüm sözleşmeler yalnızca okuma amaçlı (plan.md §14.3).

Alt modüller:

* ``orchestrator.config``  — ``OrchestratorConfig``: eşikler + doğrulama.
* ``orchestrator.state``   — ``GenState``: nesil durum makinesi + olay günlüğü.
* ``orchestrator.gen0``    — ``Gen0Plan``: Gen 0 taban çizgisi plan üretici.
* ``orchestrator.run0``    — ``run_mini_generation``: uçtan uca mini-nesil koşumu.
* ``orchestrator.multigen`` — ``run_generations``: çok-nesilli otomatik koşu sürücüsü.
* ``orchestrator.selection`` — şampiyon/seçim kuralı: ``CompositeScore`` +
  ``decide_promotion`` (plan A5 maddesi; gerileme koruması).
* ``orchestrator.cli``     — ``status`` / ``run`` / ``plan-gen0`` / ``run-gen0`` / ``run-gens`` komutları.
"""

from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError, version

# Her uçuş işçisi ayrı süreçtir; matematik kütüphanesinin çekirdek başına
# bellek ayırması işçi başına ~770 MB boşa tutuyordu. numpy yüklenmeden önce
# ayarlanır, işçiler ortamdan devralır. Elle verilen değer korunur.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from orchestrator.config import OrchestratorConfig
from orchestrator.gen0 import Gen0Plan, build_plan, to_json, validate_plan
from orchestrator.selection import (
    HOLD,
    PROMOTE,
    CompositeScore,
    PromotionDecision,
    decide_promotion,
    score,
)
from orchestrator.state import (
    EVENTS_FILENAME,
    PHASES,
    GenState,
    append_event,
    read_events,
)

__all__ = [
    "EVENTS_FILENAME",
    "HOLD",
    "PHASES",
    "PROMOTE",
    "CompositeScore",
    "Gen0Plan",
    "GenState",
    "OrchestratorConfig",
    "PromotionDecision",
    "__version__",
    "append_event",
    "build_plan",
    "decide_promotion",
    "read_events",
    "score",
    "to_json",
    "validate_plan",
]

try:
    #: Tek sürüm kaynağı: kurulu ``evo-plane`` paket metaverisi (pyproject.toml).
    __version__ = version("evo-plane")
except PackageNotFoundError:  # paket kurulu değilse (ör. saf kaynak ağacı)
    __version__ = "0.0.0"
