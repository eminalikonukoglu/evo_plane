"""A8 — Snapshot & Veri paketi (plan.md §3, §8, §14.1).

Nesil sonunda diske yazılan 4 dosyalık "Evrim Özeti Paketi"nin (plan.md §8)
yazıcı ve okuyucu modülleri. Paket içeriği: ``aircraft_mesh.json``,
``autopilot_graph.mmd``, ``champion_flight`` (pyarrow varsa ``.parquet``,
yoksa ``.jsonl`` fallback) ve ``metrics.json``; bunlara ek olarak paket
indeksi ``snapshot_manifest.json``.

* Yazma sahipliği: yalnızca ``snapshots/`` klasörü (plan.md §14.2,
  ``contracts/OWNERSHIP.toml`` içinde ``a8 = ["snapshots/*"]``).
* Üretilen çıktı: ``evolution_snapshots/gen_NNN/`` paketleri +
  ``snapshot_manifest.json`` (plan.md §14.1 A8 satırı).
* Tüketilen: ``metrics.json`` (A7) ve ``aircraft_mesh.json`` (A2) — salt okuma.
* Tüketen: A9 (Timelapse Oynatıcı) manifest üzerinden paketi okur (plan.md §14.1).

Okuma tarafı ``snapshots.reader`` modülündedir: ``load_manifest`` (manifest
doğrulama), ``verify_hashes`` (SHA-256 bütünlük) ve ``diff_generation`` (iki
nesil arası fark) — A9 timelapse'in ve A1 orkestratörün güvenebileceği
salt-okur API (plan.md §14.1). ``snapshots.ledger`` ise bu okuma katmanının
üzerine kurulan **nesil defteridir**: ``gen_NNN`` paketlerini keşfedip tek
kaynak tabloya (``GenerationRow`` satırları) indirger, plan.md §2 karar 17
plateau kuralını defter üzerinde oynatır (``plateau_check``) ve Türkçe
hizalı tabloyu üretir (``ledger_table``).

Dışa aktarımlar PEP 562 ile gecikmelidir: ``snapshots.writer`` ve
``snapshots.reader`` paket içe aktarılırken yüklenmez; böylece
``python -m snapshots.writer --demo`` ve ``python -m snapshots.reader``
koşumları "already in sys.modules" ``RuntimeWarning``'i olmadan, temiz
çalışır. Kütüphane kullanımı değişmez (``from snapshots import SnapshotWriter``).

Kullanım örneği::

    from pathlib import Path

    from snapshots import SnapshotWriter, verify_hashes

    writer = SnapshotWriter(root=Path("evolution_snapshots"))
    manifest = writer.write_generation_snapshot(
        generation=0,
        metrics={"generation": 0, "full_success_rate": 0.91, "...": "..."},
        aircraft_mesh={"nodes": []},
        autopilot_graph_mmd="flowchart LR\\n    A --> B\\n",
        champion_flight_rows=[{"t_s": 0.0, "alt_m": 1500.0}],
    )
    report = verify_hashes(writer.root / "gen_000")  # bütünlük doğrulaması (reader)

Bu paket yalnızca standart kütüphaneyi kullanır; ``pyarrow`` varsa yalnızca
parquet yazımı için opsiyonel olarak içe alınır (fallback kuralı için
``snapshots/README.md`` dosyasına bakınız).
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"

_LAZY_EXPORTS: dict[str, str] = {
    "CHAMPION_FLIGHT_BASENAME": "snapshots.writer",
    "DiffReport": "snapshots.reader",
    "FieldDelta": "snapshots.reader",
    "FileDiff": "snapshots.reader",
    "GenerationRow": "snapshots.ledger",
    "HAS_PYARROW": "snapshots.writer",
    "MANIFEST_FILENAME": "snapshots.writer",
    "ManifestDict": "snapshots.reader",
    "ManifestFilesDict": "snapshots.reader",
    "PlateauVerdict": "snapshots.ledger",
    "SnapshotWriter": "snapshots.writer",
    "VerifyReport": "snapshots.reader",
    "build_ledger": "snapshots.ledger",
    "combined_sha256": "snapshots.writer",
    "diff_generation": "snapshots.reader",
    "ledger_table": "snapshots.ledger",
    "load_manifest": "snapshots.reader",
    "plateau_check": "snapshots.ledger",
    "verify_hashes": "snapshots.reader",
}

# Not: ``__all__`` literalmakuldür (ruff PLE0605); _LAZY_EXPORTS ile senkron tutulur.
__all__ = [
    "CHAMPION_FLIGHT_BASENAME",
    "HAS_PYARROW",
    "MANIFEST_FILENAME",
    "DiffReport",
    "FieldDelta",
    "FileDiff",
    "GenerationRow",
    "ManifestDict",
    "ManifestFilesDict",
    "PlateauVerdict",
    "SnapshotWriter",
    "VerifyReport",
    "build_ledger",
    "combined_sha256",
    "diff_generation",
    "ledger_table",
    "load_manifest",
    "plateau_check",
    "verify_hashes",
]


def __getattr__(name: str) -> Any:
    """Gecikmeli dışa aktarım (PEP 562); ``snapshots.writer``/``.reader``'ı ilk kullanımda yükler.

    Args:
        name: İstenen paket niteliği (ör. ``SnapshotWriter``, ``verify_hashes``).

    Returns:
        İlgili alt modüldeki (``_LAZY_EXPORTS`` eşlemesi) karşılık gelen sembol.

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
