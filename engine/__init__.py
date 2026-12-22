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

Sahiplik: A1 (plan.md §14.2, W6 genişletmesi) — yalnız ``engine/`` klasörüne
yazar.
"""

from __future__ import annotations

__all__ = ["QUEUE_SCHEMA_VERSION", "QueueStore"]

#: Kuyruk şeması sürümü (``meta.schema_version``).
QUEUE_SCHEMA_VERSION: str = "w6_queue/3"


def __getattr__(name: str):  # pragma: no cover — tembel dışa aktarım
    if name in ("QueueStore",):
        from .store import QueueStore

        return QueueStore
    raise AttributeError(name)
