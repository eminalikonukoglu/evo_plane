"""A6 — PX4 SITL Katmanı paketi (plan.md §2 karar 11/19/26, §4, §10 risk 1, §14.1).

Self-Evolving UAV projesinin Tier-2 kademesini taşıyan modül: gerçek PX4 SITL
doğrulama koşumları, Windows↔WSL2 ortam algılama ve PX4-Autopilot kurulum
denetimi. A6'nın sorumluluğu (plan.md §14.1): WSL2/Windows kurulumu, JSBSim
köprüsü, 2–3 eşzamanlı süreç yöneticisi ve Tier-2 koşumu.

* Yazma sahipliği: yalnızca ``px4_sitl/`` klasörü (plan.md §14.2, OWNERSHIP a6).
* Üretilen çıktı: ``flight_result*.parquet`` (Tier-2) ve ``flight_summary.json``.
* Tüketilen: ``aircraft.xml`` (A2), ``scenario_pool.parquet`` (A3) ve aday
  ``autopilot_def.json`` kayıtları (A5).

Alt modüller:

* ``px4_sitl.detect`` — ``detect_wsl`` / ``wsl_distro_list``: ortam algılama.
* ``px4_sitl.sitl``  — ``Tier2Runner``: Tier-2 koşum yöneticisi.
"""

from __future__ import annotations

from px4_sitl.detect import detect_wsl, wsl_distro_list
from px4_sitl.sitl import Tier2Runner

__all__ = ["Tier2Runner", "detect_wsl", "wsl_distro_list"]
__version__ = "0.1.0"
