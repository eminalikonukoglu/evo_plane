"""W6 — Yönetim paneli (``admin``): motor süreçlerinden AYRI HTTP paneli.

* ``admin.server`` — ``ThreadingHTTPServer`` tabanlı JSON API + tek sayfa HTML.
  Kuyruk dosyasını (``engine.store.QueueStore``) okur/yazar; **uçuş koşmaz**
  (motor ayrı süreçtir: ``python -m engine.worker``).
* ``admin.assets`` — gömülü HTML/CSS/JS (vanilla; harici bağımlılık yok).

Komut::

    python -m admin.server --queue artifacts/w6_queue/queue.sqlite3 --port 8765

Sahiplik: A1 (W6 genişletmesi) — yalnız ``admin/`` klasörüne yazar.
"""

from __future__ import annotations

__all__ = ["AdminApp", "create_server", "default_def_bundle"]


def __getattr__(name: str):  # pragma: no cover — tembel dışa aktarım
    if name in ("AdminApp", "create_server", "default_def_bundle"):
        from . import server

        return getattr(server, name)
    raise AttributeError(name)
