"""A8 — Snapshot & Veri paketi (plan.md §3, §8, §14.1).

Nesil sonunda diske yazılan 4 dosyalık "Evrim Özeti Paketi"nin (plan.md §8)
yazıcı modülü. Paket içeriği: ``aircraft_mesh.json``, ``autopilot_graph.mmd``,
``champion_flight`` (pyarrow varsa ``.parquet``, yoksa ``.jsonl`` fallback) ve
``metrics.json``; bunlara ek olarak paket indeksi ``snapshot_manifest.json``.

* Yazma sahipliği: yalnızca ``snapshots/`` klasörü (plan.md §14.2,
  ``contracts/OWNERSHIP.toml`` içinde ``a8 = ["snapshots/*"]``).
* Üretilen çıktı: ``evolution_snapshots/gen_NNN/`` paketleri +
  ``snapshot_manifest.json`` (plan.md §14.1 A8 satırı).
* Tüketilen: ``metrics.json`` (A7) ve ``aircraft_mesh.json`` (A2) — salt okuma.
* Tüketen: A9 (Timelapse Oynatıcı) manifest üzerinden paketi okur (plan.md §14.1).

Dışa aktarımlar PEP 562 ile gecikmelidir: ``snapshots.writer`` paket içe
aktarılırken yüklenmez; böylece ``python -m snapshots.writer --demo`` koşumu
"already in sys.modules" ``RuntimeWarning``'i olmadan, temiz çalışır. Kütüphane
kullanımı değişmez (``from snapshots import SnapshotWriter``).

Kullanım örneği::

    from pathlib import Path

    from snapshots import SnapshotWriter

    writer = SnapshotWriter(root=Path("evolution_snapshots"))
    manifest = writer.write_generation_snapshot(
        generation=0,
        metrics={"generation": 0, "full_success_rate": 0.91, "...": "..."},
        aircraft_mesh={"nodes": []},
        autopilot_graph_mmd="flowchart LR\\n    A --> B\\n",
        champion_flight_rows=[{"t_s": 0.0, "alt_m": 1500.0}],
    )

Bu paket yalnızca standart kütüphaneyi kullanır; ``pyarrow`` varsa yalnızca
parquet yazımı için opsiyonel olarak içe alınır (fallback kuralı için
``snapshots/README.md`` dosyasına bakınız).
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"

_LAZY_EXPORTS: dict[str, str] = {
    "CHAMPION_FLIGHT_BASENAME": "snapshots.writer",
    "HAS_PYARROW": "snapshots.writer",
    "MANIFEST_FILENAME": "snapshots.writer",
    "SnapshotWriter": "snapshots.writer",
}

# Not: ``__all__`` literalmakuldür (ruff PLE0605); _LAZY_EXPORTS ile senkron tutulur.
__all__ = ["CHAMPION_FLIGHT_BASENAME", "HAS_PYARROW", "MANIFEST_FILENAME", "SnapshotWriter"]


def __getattr__(name: str) -> Any:
    """Gecikmeli dışa aktarım (PEP 562); ``snapshots.writer``'ı ilk kullanımda yükler.

    Args:
        name: İstenen paket niteliği (ör. ``SnapshotWriter``).

    Returns:
        ``snapshots.writer`` modülündeki karşılık gelen sembol.

    Raises:
        AttributeError: İstenen ad bu pakette dışa aktarılmamışsa.
    """
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        msg = f"snapshots paketinde {name!r} yok; dışa aktarımlar: {', '.join(__all__)}"
        raise AttributeError(msg)
    import importlib

    return getattr(importlib.import_module(module_name), name)


def __dir__() -> list[str]:
    """``dir(snapshots)`` çıktısını gecikmeli dışa aktarımlarla tamamlar.

    Returns:
        Paket niteliklerinin ve gecikmeli dışa aktarımların sıralı listesi.
    """
    return sorted(set(globals()) | set(_LAZY_EXPORTS))
