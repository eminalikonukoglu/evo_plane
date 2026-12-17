"""Nesil defteri testleri (A10 QA & Entegrasyon — gece katmanı A8).

``snapshots/ledger.py`` sentetik ``gen_NNN`` paketleriyle sınanır (jsbsim YOK):

* ``build_ledger`` satır alanları: generation/run_dir/sha_short (12 hane),
  success_rate/crash_rate/max_g_p99, rca_top (fiziksel önce), file_count,
  total_bytes, created_utc, valid/note
* keşif kuralları: yalnız ``gen_<3+ hane>`` dizinleri, nesil sırası, boş/ Yok
  kök → boş liste; bozuk paket ATLANMAZ (``valid=False`` + Türkçe not)
* ``plateau_check`` üç durum: evolving / plateau (eşitlik dahil) /
  insufficient; bozuk ve ölçülemez satırlar pencereye girmez; sınır denetimi
* ``ledger_table``: Türkçe hizalı tablo, OK/BOZUK etiketi, boş defter metni
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from snapshots.ledger import GenerationRow, build_ledger, ledger_table, plateau_check
from snapshots.writer import MANIFEST_FILENAME

#: Manifest ``files`` anahtarı → dosya adı (yazıcı biçimi; 4 zorunlu anahtar).
_FILE_KEYS: dict[str, str] = {
    "aircraft_mesh": "aircraft_mesh.json",
    "autopilot_graph": "autopilot_graph.mmd",
    "champion_flight": "champion_flight.jsonl",
    "metrics": "metrics.json",
}

_CREATED: str = "2026-12-17T06:00:00+00:00"


def _metrics(
    generation: int,
    rate: float = 0.4,
    crash: float = 0.1,
    max_g: float = 2.5,
    rca: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``metrics.json`` içerik üretir; rca fiziksel etiketleri varsayılandır."""
    return {
        "generation": generation,
        "full_success_rate": rate,
        "crash_rate": crash,
        "max_g_p99": max_g,
        "rca": (
            rca
            if rca is not None
            else {
                "physical": ["tailstrike_high_weight", "late_flare", "late_flare"],
                "control": [],
            }
        ),
    }


def _write_package(
    root: Path,
    generation: int,
    *,
    metrics: dict[str, Any] | None = None,
    drop: str | None = None,
    corrupt: str | None = None,
) -> Path:
    """Minik bir ``gen_NNN`` paketi kurar; bozukluk/eksik senaryoları taşır.

    Args:
        root: ``gen_NNN`` paketlerinin üst dizini.
        generation: Nesil numarası (dizin adı ``gen_{n:03d}``).
        metrics: ``metrics.json`` içeriği; ``None`` varsayılan içerik.
        drop: Manifestte LISTELENIP diske yazilmayacak anahtar (eksik dosya).
        corrupt: Özet hesaplandıktan SONRA baytları bozulacak dosya adı.
    """
    gen_name = f"gen_{generation:03d}"
    gen_dir = root / gen_name
    gen_dir.mkdir(parents=True, exist_ok=True)
    payloads: dict[str, bytes] = {
        "aircraft_mesh.json": json.dumps({"generation": generation, "nodes": []}).encode(
            "utf-8"
        ),
        "autopilot_graph.mmd": b"flowchart LR\n",
        "champion_flight.jsonl": b'{"t": 0.0}\n',
        "metrics.json": json.dumps(
            metrics if metrics is not None else _metrics(generation)
        ).encode("utf-8"),
    }
    present: list[Path] = []
    files: dict[str, str] = {}
    for key, filename in _FILE_KEYS.items():
        if key == drop:
            files[key] = f"{gen_name}/{filename}"  # listede var, diskte yok
            continue
        path = gen_dir / filename
        path.write_bytes(payloads[filename])
        present.append(path)
        files[key] = f"{gen_name}/{filename}"
    digest = hashlib.sha256()
    for path in sorted(present, key=lambda item: item.name):
        digest.update(path.read_bytes())
    if corrupt is not None:
        (gen_dir / corrupt).write_bytes(b"bozulmus\n")
    manifest = {
        "generation": generation,
        "files": files,
        "sha256": digest.hexdigest(),
        "created_utc": _CREATED,
    }
    (gen_dir / MANIFEST_FILENAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return gen_dir


def _row(generation: int, rate: float | None, valid: bool = True) -> GenerationRow:
    """plateau_check için doğrudan ``GenerationRow`` kurar (dosyasız)."""
    return GenerationRow(
        generation=generation,
        run_dir=Path(".") / f"gen_{generation:03d}",
        sha_short="a" * 12,
        success_rate=rate,
        crash_rate=0.0,
        max_g_p99=2.5,
        rca_top="late_flare",
        file_count=4,
        total_bytes=120,
        created_utc=_CREATED,
        valid=valid,
        note="" if valid else "bozuk paket",
    )


# ------------------------------------------------------------------ build_ledger


def test_build_ledger_row_fields_from_synthetic_package(tmp_path: Path) -> None:
    """Geçerli paket: tüm satır alanları disk gerçeklerinden okunur."""
    gen_dir = _write_package(tmp_path, 1)

    (row,) = build_ledger(tmp_path)

    assert row.generation == 1
    assert row.run_dir == gen_dir
    manifest_sha = json.loads((gen_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))[
        "sha256"
    ]
    assert row.sha_short == manifest_sha[:12]
    assert len(row.sha_short) == 12
    assert row.success_rate == pytest.approx(0.4)
    assert row.crash_rate == pytest.approx(0.1)
    assert row.max_g_p99 == pytest.approx(2.5)
    assert row.rca_top == "late_flare"  # fiziksel etiketler önce, en sık seçilir
    assert row.file_count == 4
    assert row.total_bytes == sum(
        (gen_dir / name).stat().st_size for name in _FILE_KEYS.values()
    )
    assert row.created_utc == _CREATED
    assert row.valid is True
    assert row.note == ""


def test_build_ledger_discovery_ordering_and_empty_roots(tmp_path: Path) -> None:
    """Yalnız gen_NNN dizinleri keşfedilir; sıra nesil numarasına göredir."""
    root = tmp_path / "root"
    root.mkdir()
    (root / "plan.json").write_text("{}", encoding="utf-8")  # dosya: kapsam dışı
    (root / "snapshots").mkdir()  # gen_ deseni yok
    (root / "gen_bad").mkdir()  # hane deseni yok
    (root / "gen_10").mkdir()  # 3 hane altı: desen dışı
    _write_package(root, 2)
    (root / "gen_010").mkdir()  # manifestsiz paket: satır ATLANMAZ, BOZUK olur

    rows = build_ledger(root)

    assert [row.generation for row in rows] == [2, 10]
    assert rows[0].valid is True
    assert rows[1].valid is False
    assert "manifest okunamadı" in rows[1].note
    assert build_ledger(tmp_path / "bos_kok") == []  # boş kök → boş liste
    assert build_ledger(tmp_path / "hic_yok") == []  # kök dizin yok → boş liste


def test_build_ledger_marks_broken_packages_instead_of_skipping(tmp_path: Path) -> None:
    """Bozuk paket satırı ATLANMAZ: valid=False + Türkçe gerekçe taşınır."""
    root = tmp_path / "root"
    _write_package(root, 1, corrupt="autopilot_graph.mmd")  # bütünlük ihlali
    _write_package(root, 2, drop="metrics")  # eksik metrics.json

    tampered, missing = build_ledger(root)

    assert tampered.valid is False
    assert "birleşik sha256 eşleşmiyor" in tampered.note
    assert tampered.success_rate == pytest.approx(0.4)  # metrics hâlâ okunur
    assert tampered.rca_top == "late_flare"
    assert tampered.file_count == 4

    assert missing.valid is False
    assert "eksik dosya" in missing.note
    assert missing.success_rate is None
    assert len(missing.sha_short) == 12  # manifest okundu: beyan özeti taşınır


# ----------------------------------------------------------------- plateau_check


def test_plateau_check_reports_all_three_states() -> None:
    """evolving / plateau (eşitlik dahil) / insufficient üç durumu birebir."""
    evolving = plateau_check([_row(1, 0.10), _row(2, 0.30), _row(3, 0.50)])
    assert evolving.status == "evolving"
    assert evolving.detected is False
    assert evolving.improvement_pct == pytest.approx(40.0)
    assert evolving.evaluated == (1, 2, 3)
    assert evolving.window_generations == 3
    assert evolving.threshold_pct == pytest.approx(0.05)

    plateau = plateau_check([_row(1, 0.5), _row(2, 0.5), _row(3, 0.5)])
    assert plateau.status == "plateau"
    assert plateau.detected is True
    assert plateau.improvement_pct == pytest.approx(0.0)

    edge = plateau_check(
        [_row(1, 0.5), _row(2, 0.6), _row(3, 0.75)], threshold_pct=25.0
    )
    assert edge.status == "plateau"  # tam eşitlik (25.0 pp ≤ 25.0) da plateau sayılır

    short = plateau_check([_row(1, 0.4), _row(2, 0.6)])
    assert short.status == "insufficient"
    assert short.detected is None
    assert short.improvement_pct is None
    assert short.evaluated == ()

    with pytest.raises(ValueError, match="en az 1"):
        plateau_check([], window=0)
    with pytest.raises(ValueError, match="negatif"):
        plateau_check([], threshold_pct=-0.01)


def test_plateau_check_window_excludes_unusable_rows() -> None:
    """Bozuk satır ve success_rate'i ölçülemeyen satır pencereye giremez."""
    rows = [
        _row(1, 0.5),
        _row(2, 0.9, valid=False),  # bozuk paket: karara giremez
        _row(3, 0.5),
        _row(4, 0.5),
        _row(5, None),  # success_rate yok: karara giremez
    ]

    verdict = plateau_check(rows)

    assert verdict.status == "plateau"
    assert verdict.evaluated == (1, 3, 4)


# ------------------------------------------------------------------ ledger_table


def test_ledger_table_formats_rows_and_empty_case() -> None:
    """Tablo: Türkçe başlık, OK/BOZUK etiketi, eksik değer — işareti."""
    lines = ledger_table([_row(1, 0.4), _row(2, None, valid=False)]).splitlines()

    assert lines[0].split()[0] == "Nesil"
    assert any("BOZUK" in line for line in lines[2:])
    assert any(line.rstrip().endswith(" OK") for line in lines[2:])
    assert any("—" in line for line in lines[2:])
    assert ledger_table([]) == "(defter boş: run_root altında gen_NNN paketi bulunamadı)"
