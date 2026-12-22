"""W6 — Simülasyon motoru (engine): tek kuyruk + kuyruktan çeken işçi.

İki modül:

* ``engine.store`` — SQLite (WAL) tek kuyruk: partiler, işler (senaryo başına
  bir satır), işçi kayıtları, denetim kayıtları (``audit``); atomik
  claim/lease (yaşlanmalı öncelik), retry, iptal, yineleme (reuse) ve
  istatistikler.
* ``engine.worker`` — uzun ömürlü işçi: kuyruktan parça (chunk) çeker,
  ``Tier1Runner`` (gerçek JSBSim + PX4 ikizi) ya da kalıcı işçi havuzuyla
  koşturur, sonuçları ``flight_summary`` olarak kuyruğa ve ``runs/``
  dizinine yazar.

Admin paneli (``admin``) ile motor ayrı süreçlerdir; tek temas noktası kuyruk
dosyası + koşum dizinidir. Sağlayıcı tarafında yeni sözleşme dosyası yoktur:
senaryo kayıtları ``scenario.schema.json`` (v1.1.0), uçuş özetleri
``flight_summary.schema.json`` (v1.2.0) biçimindedir.

Sürüm tek kaynaktan (``pyproject.toml`` → kurulu paket meta verisi
``evo-plane``) okunur (``__version__``). Varsayılan kuyruk/koşum yolları
``EVO_QUEUE`` / ``EVO_RUNS_DIR`` ortam değişkenlerinden gelir
(``env_queue_default`` / ``env_runs_default``); değişken yoksa eski sabitler
kullanılır.

Sahiplik: A1 (plan.md §14.2, W6 genişletmesi) — yalnız ``engine/`` klasörüne
yazar.
"""

from __future__ import annotations

import os
from importlib import metadata as _metadata

__all__ = [
    "DEFAULT_QUEUE_PATH",
    "DEFAULT_RUNS_ROOT",
    "QUEUE_SCHEMA_VERSION",
    "QueueStore",
    "__version__",
    "env_queue_default",
    "env_runs_default",
]

#: Kuyruk şeması sürümü (``meta.schema_version``).
QUEUE_SCHEMA_VERSION: str = "w6_queue/3"
#: Varsayılan kuyruk dosyası yolu (``EVO_QUEUE`` yoksa).
DEFAULT_QUEUE_PATH: str = "artifacts/w6_queue/queue.sqlite3"
#: Varsayılan koşum çıktı kökü (``EVO_RUNS_DIR`` yoksa).
DEFAULT_RUNS_ROOT: str = "artifacts/w6_runs"


def _dist_version() -> str:
    """Kurulu ``evo-plane`` paketinin sürümü (meta veri yoksa ``"0.0.0"``)."""
    try:
        return str(_metadata.version("evo-plane"))
    except _metadata.PackageNotFoundError:  # pragma: no cover — paket meta verisi yok
        return "0.0.0"


#: Paket sürümü (tek kaynak: kurulu paket meta verisi).
__version__: str = _dist_version()


def env_queue_default() -> str:
    """Varsayılan kuyruk yolu: ``EVO_QUEUE`` (boş/yoksa eski sabit)."""
    value = os.environ.get("EVO_QUEUE", "")
    return value if value.strip() else DEFAULT_QUEUE_PATH


def env_runs_default() -> str:
    """Varsayılan koşum kökü: ``EVO_RUNS_DIR`` (boş/yoksa eski sabit)."""
    value = os.environ.get("EVO_RUNS_DIR", "")
    return value if value.strip() else DEFAULT_RUNS_ROOT


def __getattr__(name: str):  # pragma: no cover — tembel dışa aktarım
    if name in ("QueueStore",):
        from .store import QueueStore

        return QueueStore
    raise AttributeError(name)
