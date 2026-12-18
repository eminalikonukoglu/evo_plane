"""A6 — PX4 SITL Katmanı paketi (plan.md §2 karar 11/19/26, §4, §10 risk 1, §14.1).

Self-Evolving UAV projesinin Tier-2 kademesini taşıyan modül: gerçek PX4 SITL
doğrulama koşumları, Windows↔WSL2 ortam algılama, PX4-Autopilot kurulum
denetimi ve derin hazırlık taraması ile JSBSim↔PX4 köprü yapılandırması. A6'nın
sorumluluğu (plan.md §14.1): WSL2/Windows kurulumu, JSBSim köprüsü, 2–3
eşzamanlı süreç yöneticisi ve Tier-2 koşumu.

* Yazma sahipliği: yalnızca ``px4_sitl/`` klasörü (plan.md §14.2, OWNERSHIP a6).
* Üretilen çıktı: ``flight_result*.parquet`` (Tier-2) ve ``flight_summary.json``.
* Tüketilen: ``aircraft.xml`` (A2), ``scenario_pool.parquet`` (A3) ve aday
  ``autopilot_def.json`` kayıtları (A5).

Alt modüller:

* ``px4_sitl.detect`` — ``detect_wsl`` / ``wsl_distro_list``: ortam algılama.
* ``px4_sitl.sitl``  — ``Tier2Runner``: Tier-2 koşum yöneticisi.
* ``px4_sitl.readiness`` — ``full_report`` / ``setup_plan`` /
  ``ReadinessLevel``: Faz 1 derin hazırlık taraması ve SIRALI kurulum planı
  (salt-okunur; hiçbir şey kurmaz — kurulum SABAH, kullanıcı onayıyla).
* ``px4_sitl.container`` — ``container_report`` / ``container_setup_plan`` /
  ``ContainerLevel``: Tier-2 için Docker B planı (admin'siz konteyner yolu;
  salt-okunur tarama + plan metni — hiçbir şey çekmez/derlemez/koşturmaz).
* ``px4_sitl.bridge_config`` — ``BridgeConfig`` / ``launch_command``:
  JSBSim↔PX4 MAVLink port (14560 HIL / 14550 GCS), 120 Hz + lockstep kararı
  ve gerçek başlatma komut dizesi üretimi (yalnızca üretir, çalıştırmaz).
"""

from __future__ import annotations

from px4_sitl.bridge_config import BridgeConfig, launch_command
from px4_sitl.container import (
    PX4_DEV_IMAGE,
    ContainerLevel,
    container_report,
    container_setup_plan,
)
from px4_sitl.detect import detect_wsl, wsl_distro_list
from px4_sitl.readiness import ReadinessLevel, full_report, setup_plan
from px4_sitl.sitl import Tier2Runner

__all__ = [
    "PX4_DEV_IMAGE",
    "BridgeConfig",
    "ContainerLevel",
    "ReadinessLevel",
    "Tier2Runner",
    "container_report",
    "container_setup_plan",
    "detect_wsl",
    "full_report",
    "launch_command",
    "setup_plan",
    "wsl_distro_list",
]
__version__ = "0.1.0"
