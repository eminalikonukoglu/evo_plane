"""Snapshot okuyucu/doğrulayıcı iş mantığı testleri (A10 QA & Entegrasyon).

``snapshots/reader.py`` modülünü **elle kurulmuş minik paketlerle** sınar
(``writer --demo`` CLI'ı subprocess ile çağrılmaz; paketler tmp_path içinde
utf-8 dosyalarla ve ``combined_sha256`` kuralının bağımsız bir kopyasıyla
kurulur — hızlı ve izole):

* ``verify_hashes``: doğru paket → ``valid=True``; bozuk dosya → ``broken``
* ``load_manifest``: sözleşme ihlalleri (şema v1.0.0 alan seti)
* ``resolve_manifest_paths``: kökten kaçış (``..``) reddi
* ``diff_generation``: metrics alan farkları (düzleştirilmiş delta)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from snapshots.reader import (
    diff_generation,
    load_manifest,
    resolve_manifest_paths,
    verify_hashes,
)
from snapshots.writer import MANIFEST_FILENAME, combined_sha256

#: Paket içeriği sabitleri (küçük; özet hesabı ucuz kalsın).
MESH_CONTENT: dict[str, Any] = {"wingspan_m": 9.96, "wing_area_m2": 27.87}
GRAPH_CONTENT: str = "graph TD\n  A[f16] --> B[PX4]\n"
CREATED_UTC: str = "2026-01-01T00:00:00Z"

#: döngü 0: taban çizgisi; döngü 1: iyileşme (%10 → %15).
METRICS_V0: dict[str, Any] = {
    "generation": 0,
    "plateau": {"improvement_pct": 0.10},
    "rca": {"physical": ["late_flare"], "control": []},
}
METRICS_V1: dict[str, Any] = {
    "generation": 1,
    "plateau": {"improvement_pct": 0.15},
    "rca": {"physical": ["late_flare"], "control": []},
    "yeni_alan": 3,
}


def _manual_combined_sha256(paths: list[Path]) -> str:
    """Yazıcı kuralının bağımsız kopyası: ada göre alfabetik sırayla bayt besleme."""
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.name):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _write_package(
    root: Path,
    generation: int,
    *,
    metrics: dict[str, Any] | None = None,
    include_champion: bool = True,
    drop_file: str | None = None,
    corrupt_metrics: bool = False,
) -> Path:
    """Geçici dizinde minik bir ``gen_NNN`` paketi kurar ve dizinini döndürür.

    Args:
        root: Snapshot kök dizini (``gen_NNN`` bunun altında yaratılır).
        generation: Nesil numarası (``gen_{n:03d}`` adı).
        metrics: ``metrics.json`` içeriği; ``None`` ise ``METRICS_V0`` kopyası.
        include_champion: ``champion_flight.jsonl`` yazılsın mı?
        drop_file: Manifestte listelenip diske YAZILMAYACAK anahtar (eksik dosya
            senaryosu; ``aircraft_mesh`` | ``autopilot_graph`` | ``metrics``).
        corrupt_metrics: True ise manifest özeti hesaplandıktan SONRA
            ``metrics.json`` baytları bozulur (bütünlük ihlali senaryosu).
    """
    gen_name = f"gen_{generation:03d}"
    gen_dir = root / gen_name
    gen_dir.mkdir(parents=True, exist_ok=True)

    payload: dict[str, bytes] = {
        "aircraft_mesh": json.dumps(MESH_CONTENT).encode("utf-8"),
        "autopilot_graph": GRAPH_CONTENT.encode("utf-8"),
        "metrics": json.dumps(metrics if metrics is not None else dict(METRICS_V0)).encode("utf-8"),
    }
    if include_champion:
        payload["champion_flight"] = b'{"t": 0.0, "alt_ft": 0.0}\n'

    present: list[Path] = []
    manifest_files: dict[str, str] = {}
    filenames: dict[str, str] = {
        "aircraft_mesh": "aircraft_mesh.json",
        "autopilot_graph": "autopilot_graph.mmd",
        "champion_flight": "champion_flight.jsonl",
        "metrics": "metrics.json",
    }
    for key, filename in filenames.items():
        rel = f"{gen_name}/{filename}"
        path = gen_dir / filename
        if key in payload and key != drop_file:
            path.write_bytes(payload[key])
            present.append(path)
            manifest_files[key] = rel
        else:
            manifest_files[key] = "" if key == "champion_flight" else rel

    package_sha = _manual_combined_sha256(present)

    if corrupt_metrics:
        # Özet HESAPLANDIKTAN sonra boz: manifest artık disk gerçeğinden eskidir.
        (gen_dir / "metrics.json").write_bytes(
            (gen_dir / "metrics.json").read_bytes() + b"# bozuldu\n"
        )

    manifest: dict[str, Any] = {
        "generation": generation,
        "files": manifest_files,
        "sha256": package_sha,
        "created_utc": CREATED_UTC,
    }
    (gen_dir / MANIFEST_FILENAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return gen_dir


def test_manual_digest_matches_writer_rule(tmp_path: Path) -> None:
    """Elle kurulan paketin özeti yazıcı kuralıyla (``combined_sha256``) eşleşmeli."""
    gen_dir = _write_package(tmp_path, 0)
    files = [gen_dir / "aircraft_mesh.json", gen_dir / "metrics.json", gen_dir / "autopilot_graph.mmd"]

    assert _manual_combined_sha256(files) == combined_sha256(files)


def test_verify_hashes_accepts_intact_package(tmp_path: Path) -> None:
    """Doğru paket: ok = 4 dosya, broken/missing boş, valid True, boyutlar toplanır."""
    gen_dir = _write_package(tmp_path, 0)

    report = verify_hashes(gen_dir)

    assert report.generation == 0
    assert report.valid is True
    assert report.missing == ()
    assert report.broken == ()
    assert len(report.ok) == 4
    assert report.manifest_sha256 == report.recomputed_sha256
    assert report.total_bytes == sum(report.file_sizes.values())
    assert set(report.file_digests) == set(report.ok)


def test_verify_hashes_flags_corrupted_file(tmp_path: Path) -> None:
    """Bozuk dosya: valid False; şüpheli listesi boş olmayan; özet uyuşmaz."""
    gen_dir = _write_package(tmp_path, 3, corrupt_metrics=True)

    report = verify_hashes(gen_dir)

    assert report.valid is False
    assert report.recomputed_sha256 != report.manifest_sha256
    assert report.missing == ()
    assert report.broken, "birleşik özet uyuşmazlığında mevcut dosyalar şüphelidir"
    assert any(rel.endswith("metrics.json") for rel in report.broken)
    assert report.ok == ()


def test_verify_hashes_flags_missing_file(tmp_path: Path) -> None:
    """Eksik dosya: missing listesi dolar; özet hesaplanmaz (None) ve valid False.

    Donmuş sözleşmede dosya-bazlı özet olmadığından kalan her dosya
    ``broken`` içinde **şüpheli** olarak listelenir (okuyucu dokümantasyonu).
    """
    gen_dir = _write_package(tmp_path, 4, drop_file="autopilot_graph")

    report = verify_hashes(gen_dir)

    assert report.valid is False
    assert report.missing == ("gen_004/autopilot_graph.mmd",)
    assert report.recomputed_sha256 is None
    assert report.ok == ()
    assert len(report.broken) == 3, "mevcut 3 dosya şüpheli sayılır"
    assert all(rel.endswith((".json", ".jsonl")) for rel in report.broken)


def test_verify_hashes_skips_absent_champion_flight(tmp_path: Path) -> None:
    """``champion_flight=""`` (kayıt yok) geçerli pakettir; 3 dosya doğrulanır."""
    gen_dir = _write_package(tmp_path, 5, include_champion=False)

    report = verify_hashes(gen_dir)

    assert report.valid is True
    assert len(report.ok) == 3
    assert "champion_flight.jsonl" not in " ".join(report.ok)


def test_load_manifest_missing_file_raises(tmp_path: Path) -> None:
    """Manifest yoksa FileNotFoundError Türkçe ipucuyla yükselmeli."""
    with pytest.raises(FileNotFoundError, match="Snapshot manifesti bulunamadı"):
        load_manifest(tmp_path / "gen_999")


def test_load_manifest_rejects_contract_violations(tmp_path: Path) -> None:
    """Şema v1.0.0 zorunlu alanları: eksik alan, bozuk özet/tarih ve bool nesil."""
    gen_dir = _write_package(tmp_path, 0)
    good = json.loads((gen_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))

    bad_cases: list[dict[str, Any]] = [
        {key: value for key, value in good.items() if key != "created_utc"},  # alan yok
        {**good, "sha256": "ABCDEF"},  # 64 haneli küçük-hex değil
        {**good, "created_utc": "yarin sabah"},  # RFC 3339 değil
        {**good, "generation": -1},  # negatif nesil
        {**good, "generation": True},  # bool tamsayı kabul edilmez
        {**good, "files": {**good["files"], "metrics": ""}},  # metrics boş olamaz
    ]
    for index, bad in enumerate(bad_cases):
        broken_dir = tmp_path / f"broken_{index}"
        broken_dir.mkdir()
        (broken_dir / MANIFEST_FILENAME).write_text(
            json.dumps(bad, ensure_ascii=False), encoding="utf-8"
        )
        with pytest.raises((ValueError, TypeError)):
            load_manifest(broken_dir)


def test_resolve_manifest_paths_rejects_root_escape(tmp_path: Path) -> None:
    """``..`` ile paket kökünden kaçış ValueError olmalı (güvenilir okuyucu taahhüdü)."""
    manifest: dict[str, Any] = {
        "generation": 0,
        "files": {
            "aircraft_mesh": "../disari.json",
            "autopilot_graph": "",
            "champion_flight": "",
            "metrics": "gen_000/metrics.json",
        },
        "sha256": "0" * 64,
        "created_utc": CREATED_UTC,
    }
    gen_dir = tmp_path / "gen_000"
    gen_dir.mkdir()

    with pytest.raises(ValueError, match="kaçmaya çalışıyor"):
        resolve_manifest_paths(manifest, gen_dir)  # type: ignore[arg-type]


def test_diff_generation_reports_metric_delta(tmp_path: Path) -> None:
    """İki nesil arası metrics farkı: sayısal alan delta'sı + eklenen alan."""
    root = tmp_path / "snapshots"
    a_dir = _write_package(root, 0, metrics=dict(METRICS_V0))
    b_dir = _write_package(root, 1, metrics=dict(METRICS_V1))

    report = diff_generation(a_dir, b_dir)

    assert report.a_generation == 0
    assert report.b_generation == 1
    assert report.same_package_sha256 is False
    changed_fields = {item.field for item in report.metrics_changed}
    assert "plateau.improvement_pct" in changed_fields
    delta_item = next(
        item for item in report.metrics_changed if item.field == "plateau.improvement_pct"
    )
    assert delta_item.old == pytest.approx(0.10)
    assert delta_item.new == pytest.approx(0.15)
    assert delta_item.delta == pytest.approx(0.05)
    assert report.metrics_added == ("yeni_alan",)
    assert report.metrics_removed == ()
    assert "rca.physical" not in changed_fields, "değişmeyen liste alanı raporlanmaz"


def test_diff_generation_detects_file_growth(tmp_path: Path) -> None:
    """İçerik değişen dosya ``changed``/``grew`` listelerine girer; boyut farkı pozitif."""
    root = tmp_path / "snapshots"
    a_dir = _write_package(root, 0)
    b_dir = _write_package(root, 1, metrics={**METRICS_V0, "ek_not": "uzun metin eklenir"})

    report = diff_generation(a_dir, b_dir)

    changed_labels = [label for label in report.changed if label.endswith("metrics.json")]
    assert changed_labels, "metrics içeriği değişmiş olmalı"
    assert any(label.endswith("metrics.json") for label in report.grew)
    assert report.total_byte_delta > 0
    assert report.b_total_bytes > report.a_total_bytes


def test_diff_generation_identical_packages_are_equal(tmp_path: Path) -> None:
    """Aynı içerikli iki paket: özetler eşit, dosya/metrics farkı boş."""
    root = tmp_path / "snapshots"
    a_dir = _write_package(root, 0)
    b_dir = _write_package(root, 1)

    report = diff_generation(a_dir, b_dir)

    assert report.same_package_sha256 is True
    assert report.changed == ()
    assert report.metrics_changed == ()
    assert report.metrics_added == () and report.metrics_removed == ()
    assert report.total_byte_delta == 0
