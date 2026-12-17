"""A5 — PX4 İkizi paketi (plan.md §2 karar 18, §4 Tier-1, §14.1 A5 satırı).

Şampiyon PX4 kontrol yasalarının yüksek sadakatli hızlı Python replikası:
Tier-1'de ~1M koşu hızını koruyarak senaryo havuzunu eleler; sınırda kalan
adaylar Tier-2'de gerçek PX4 SITL ile doğrulanır (iki kademeli huni,
plan.md §4). Her nesilde ikiz, gerçek PX4 sonuçlarıyla yeniden kalibre
edilir (plan.md §10 risk 3, §14.5 steady-state).

Alt modüller:

* ``px4_twin.controller`` — ``PX4Twin``: ``autopilot_def`` sözleşme kaydı,
  gerçek Faz 1 ``step`` (PID kaskadı, sentetik doğrulamalı) ve Faz 1
  ``calibrate`` iskeleti.
* ``px4_twin.channel_map`` — ``F16_CHANNEL_MAP``: f16 FCS ↔ PX4 kanal
  haritası (10 gerçek XML kanalı); ``validate_mapping`` + ``bypass_report``
  (jet_model_scan.md §4 Risk 1 çözümü).
* ``px4_twin.utils``      — saf kontrol yardımcıları (saturation,
  slew_limiter, pid_step, wrap_angle_deg); bugün tam işlevsel.
* ``px4_twin._lazy``      — CasADi tembel yükleme köprüsü (plan.md §2 karar 20).

Kaldırım kuralı: çekirdek modüller yalnızca stdlib kullanır; numpy/casadi
pakete import edilmez, gerektiğinde ``_lazy.require_casadi`` devreye girer.

Sahiplik: A5 (plan.md §14.2) — yazma hakkı yalnızca ``px4_twin/`` klasöründe.
"""

from __future__ import annotations

from px4_twin.channel_map import (
    F16_CHANNEL_MAP,
    ChannelMap,
    FcsChannel,
    FcsRole,
    bypass_report,
    validate_mapping,
)
from px4_twin.controller import PX4Twin
from px4_twin.utils import pid_step, saturation, slew_limiter, wrap_angle_deg

__all__ = [
    "F16_CHANNEL_MAP",
    "ChannelMap",
    "FcsChannel",
    "FcsRole",
    "PX4Twin",
    "bypass_report",
    "pid_step",
    "saturation",
    "slew_limiter",
    "validate_mapping",
    "wrap_angle_deg",
]
__version__ = "0.1.0"
