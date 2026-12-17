"""A8 — Snapshot yazıcı (plan.md §3, §8, §14.1).

Nesil sonunda üretilen 4 dosyalık "Evrim Özeti Paketi"ni diske yazan ve okuyan
modül. Plan.md §3 gereği izleme hesabı yavaşlatmaz: diske yazma nesil başına
bir kez, nesil sonunda yapılır. Paket içeriği plan.md §8'de tanımlıdır:

* ``aircraft_mesh.json``  — o nesildeki uçağın 3B kanat/gövde koordinatları.
* ``autopilot_graph.mmd`` — PX4 kontrol yapısı blok şeması (Mermaid).
* ``champion_flight.*``   — en zorlu senaryodaki örnek görev kaydı (100 Hz).
* ``metrics.json``        — tam/yarı başarı %, max G, tailstrike oranı vb.

Parquet/JSONL fallback kuralı: ``pyarrow`` içe alınabiliyorsa şampiyon görev
kaydı ``champion_flight.parquet`` olarak yazılır; alınamıyorsa her satırı bir
JSON nesnesi olan ``champion_flight.jsonl`` yazılır. Faz 1'de pyarrow devreye
girince yazıcı otomatik olarak parquet'e döner. Manifest'teki
``files.champion_flight`` alanı serbest metin olduğu için her iki dosya adı da
``snapshot_manifest.schema.json`` sözleşmesine uygundur (şema ihlali değildir).

Manifest şeması: ``contracts/schemas/snapshot_manifest.schema.json`` (v1.0.0).
Sahiplik (plan.md §14.2, ``contracts/OWNERSHIP.toml``): ``snapshots/`` klasörü
yalnızca A8 tarafından yazılır; ``evolution_snapshots/`` A8'in çıktı dizinidir
(A9 timelapse salt okur). Bu modül yalnızca standart kütüphaneyi kullanır;
``pyarrow`` varsa yalnızca parquet yazımı için opsiyonel olarak içe alınır.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    import pyarrow as pa
    import pyarrow.parquet as pq

    HAS_PYARROW = True
except ImportError:
    HAS_PYARROW = False

__all__ = [
    "CHAMPION_FLIGHT_BASENAME",
    "CHAMPION_FLIGHT_JSONL",
    "CHAMPION_FLIGHT_PARQUET",
    "DEMO_ROOT",
    "HAS_PYARROW",
    "MANIFEST_FILENAME",
    "SnapshotWriter",
    "combined_sha256",
]

MANIFEST_FILENAME = "snapshot_manifest.json"
CHAMPION_FLIGHT_PARQUET = "champion_flight.parquet"
CHAMPION_FLIGHT_JSONL = "champion_flight.jsonl"
CHAMPION_FLIGHT_BASENAME = CHAMPION_FLIGHT_PARQUET if HAS_PYARROW else CHAMPION_FLIGHT_JSONL
DEMO_ROOT = Path("artifacts") / "preview_a8"

_GEN_DIR_PATTERN = re.compile(r"^gen_(\d{3,})$")


def combined_sha256(files: list[Path]) -> str:
    """Dosya baytlarını dosya adına göre alfabetik sırayla birleştirip SHA-256 üretir.

    Kural (bkz. ``snapshots/README.md``): paketteki içerik dosyaları adlarına
    göre alfabetik sıralanır, ham baytları sırayla tek bir ``hashlib.sha256()``
    özetine beslenir ve 64 haneli onaltılık dize döndürülür. Manifestin kendisi
    bu özete dahil değildir (döngüsel bağımlılık olmaması için); dosyayı
    manifestte listelenmeyen geçici dosyalar da karıştırmamalıdır.

    Args:
        files: Özetlenecek dosyaların yolları (aynı paket dizininden).

    Returns:
        64 haneli küçük harfli onaltılık SHA-256 özeti.
    """
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda item: item.name):
        digest.update(path.read_bytes())
    return digest.hexdigest()


@dataclass(slots=True)
class SnapshotWriter:
    """Nesil snapshot paketini yazan/okuyan sınıf (plan.md §7 "Snapshot yazıcı").

    Attributes:
        root: Snapshot kök dizini; varsayılan ``evolution_snapshots``
            (plan.md §8, §14.2). Demo koşularında ``artifacts/preview_a8``
            gibi geçici bir kök verilir (gerçek arşive dokunulmaz).
    """

    root: Path = Path("evolution_snapshots")

    # ---------------------------------------------------------------- yazma

    def write_generation_snapshot(
        self,
        generation: int,
        metrics: dict[str, Any],
        aircraft_mesh: dict[str, Any],
        autopilot_graph_mmd: str,
        champion_flight_rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Nesil paketini yazar ve manifest sözlüğünü döndürür (plan.md §8).

        ``gen_{generation:03d}`` dizini yoksa oluşturulur; ardından içerik
        dosyaları yazılır ve en son ``snapshot_manifest.json`` üretilir.
        Manifest alan adları ``snapshot_manifest.schema.json`` (v1.0.0) ile
        birebir aynıdır: ``generation``, ``files``, ``sha256``, ``created_utc``.

        Args:
            generation: Nesil numarası (0 ve üstü; negatif değer reddedilir).
            metrics: ``metrics.json`` içeriği (A7 üretimi, metrics.schema.json).
            aircraft_mesh: ``aircraft_mesh.json`` içeriği (A2 üretimi).
            autopilot_graph_mmd: Ham Mermaid metni (``autopilot_graph.mmd``).
            champion_flight_rows: Şampiyon görev kaydı satırları (satır = dict,
                100 Hz örneklem taklidi). ``None`` veya boş listede dosya
                yazılmaz ve manifestte ``files.champion_flight`` boş string
                (``""``) olur.

        Returns:
            Diske yazılan manifest sözlüğünün aynısı.

        Raises:
            ValueError: ``generation`` negatifse.
            TypeError: ``metrics``/``aircraft_mesh`` sözlük, ``autopilot_graph_mmd``
                metin değilse.
        """
        _validate_generation(generation)
        if not isinstance(metrics, dict) or not isinstance(aircraft_mesh, dict):
            msg = "metrics ve aircraft_mesh sözlük (dict) olmalıdır."
            raise TypeError(msg)
        if not isinstance(autopilot_graph_mmd, str):
            msg = "autopilot_graph_mmd bir metin (str) olmalıdır."
            raise TypeError(msg)

        gen_name = f"gen_{generation:03d}"
        gen_dir = self.root / gen_name
        gen_dir.mkdir(parents=True, exist_ok=True)

        mesh_rel = f"{gen_name}/aircraft_mesh.json"
        graph_rel = f"{gen_name}/autopilot_graph.mmd"
        metrics_rel = f"{gen_name}/metrics.json"
        self._write_json(self.root / mesh_rel, aircraft_mesh)
        graph_text = autopilot_graph_mmd
        if not graph_text.endswith("\n"):
            graph_text += "\n"
        (self.root / graph_rel).write_text(graph_text, encoding="utf-8", newline="\n")
        self._write_json(self.root / metrics_rel, metrics)
        flight_rel = self._write_champion_flight(gen_dir, gen_name, champion_flight_rows)

        files: dict[str, str] = {
            "aircraft_mesh": mesh_rel,
            "autopilot_graph": graph_rel,
            "champion_flight": flight_rel,
            "metrics": metrics_rel,
        }
        present = [self.root / rel for rel in files.values() if rel]
        manifest: dict[str, Any] = {
            "generation": generation,
            "files": files,
            "sha256": combined_sha256(present),
            # Kontrakt örneğiyle aynı "Z" sonekli RFC 3339 UTC biçimi kullanılır.
            "created_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
        self._write_json(gen_dir / MANIFEST_FILENAME, manifest)
        return manifest

    def _write_champion_flight(
        self,
        gen_dir: Path,
        gen_name: str,
        rows: list[dict[str, Any]] | None,
    ) -> str:
        """Şampiyon görev kaydını parquet (pyarrow varsa) ya da jsonl olarak yazar.

        Fallback kuralı: ``pyarrow`` içe alılabiliyorsa ``champion_flight.parquet``,
        alınamıyorsa ``champion_flight.jsonl`` yazılır (her satır bir JSON
        nesnesi; Faz 1'de pyarrow devreye girince otomatik parquet'e döner —
        bkz. ``snapshots/README.md``). Satır listesi ``None`` veya boşsa boş
        ``champion_flight.jsonl`` yazılır; manifestteki yol her zaman doludur.

        Args:
            gen_dir: Paket dizini (``self.root / gen_name``).
            gen_name: Paket dizini adı (``gen_NNN``).
            rows: Görev kaydı satırları; her satır bir JSON nesnesi (dict).

        Returns:
            Kök dizine göre relatif dosya yolu (posix ayracıyla) ya da ``""``.
        """
        if not rows:
            # Sözleşmede files.champion_flight minLength: 1: boş payload için de
            # dosya yazılır (sıfır satırlık jsonl) ve yol dolu kalır.
            path = gen_dir / CHAMPION_FLIGHT_JSONL
            path.write_text("", encoding="utf-8", newline="\n")
            return f"{gen_name}/{CHAMPION_FLIGHT_JSONL}"
        rel = f"{gen_name}/{CHAMPION_FLIGHT_BASENAME}"
        path = gen_dir / CHAMPION_FLIGHT_BASENAME
        if HAS_PYARROW:
            table = pa.Table.from_pylist(rows)
            pq.write_table(table, path)
        else:
            lines = [json.dumps(row, ensure_ascii=False) for row in rows]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return rel

    # ---------------------------------------------------------------- okuma

    def load_generation_manifest(self, generation: int) -> dict[str, Any]:
        """Nesil manifestini okur; yoksa Türkçe mesajla ``FileNotFoundError`` fırlatır.

        Args:
            generation: Nesil numarası.

        Returns:
            ``snapshot_manifest.json`` içeriği (sözlük).

        Raises:
            FileNotFoundError: Manifest dosyası henüz yazılmamışsa.
            TypeError: Dosya JSON kök olarak bir nesne içermiyorsa.
        """
        path = self._generation_dir(generation) / MANIFEST_FILENAME
        if not path.is_file():
            msg = (
                f"Snapshot manifesti bulunamadı: {path} "
                "(önce SnapshotWriter.write_generation_snapshot çağrılmalı; plan.md §8)"
            )
            raise FileNotFoundError(msg)
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            msg = f"Manifest beklenen biçimde değil (JSON nesnesi beklenir): {path}"
            raise TypeError(msg)
        return payload

    def list_generations(self) -> list[int]:
        """Kök altındaki geçerli ``gen_NNN`` dizinlerini sıralı liste olarak döndürür.

        "Geçerli" tanımı: dizin adı ``gen_<en az 3 hane>`` desenine uyar ve
        içinde ``snapshot_manifest.json`` vardır (tamamlanmış paket). Manifesti
        olmayan dizinler (yarıda kalan koşular) listeye alınmaz.

        Returns:
            Artan sıralı nesil numaraları; kök dizin yoksa boş liste.
        """
        if not self.root.is_dir():
            return []
        generations: list[int] = []
        for entry in self.root.iterdir():
            match = _GEN_DIR_PATTERN.match(entry.name)
            if entry.is_dir() and match and (entry / MANIFEST_FILENAME).is_file():
                generations.append(int(match.group(1)))
        return sorted(generations)

    # ------------------------------------------------------------ yardımcı

    def _generation_dir(self, generation: int) -> Path:
        """Nesil dizin yolunu döndürür; negatif nesil numarasını reddeder."""
        _validate_generation(generation)
        return self.root / f"gen_{generation:03d}"

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        """Sözlüğü UTF-8, ``indent=2`` JSON olarak yazar (plan.md §8 paket biçimi)."""
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        path.write_text(text + "\n", encoding="utf-8", newline="\n")


def _validate_generation(generation: int) -> None:
    """Nesil numarasını doğrular; negatif veya tamsayı değilse ``ValueError`` fırlatır.

    Args:
        generation: Doğrulanacak nesil numarası.

    Raises:
        ValueError: Değer negatif veya tamsayı değilse (şema: ``minimum: 0``).
    """
    if not isinstance(generation, int) or generation < 0:
        msg = f"generation negatif olmayan bir tamsayı olmalı; gelen: {generation!r}"
        raise ValueError(msg)


# -------------------------------------------------------------------- demo


def _demo_mesh(generation: int) -> dict[str, Any]:
    """Demo için uydurma AeroSandbox benzeri gövde mesh'i üretir (A2 üretim taklidi).

    Args:
        generation: Nesil numarası (kanat açıklığı nesille hafifçe büyür).

    Returns:
        ``aircraft_mesh.json`` içeriği olarak yazılacak sözlük.
    """
    span = 9.0 + 0.25 * generation
    return {
        "generation": generation,
        "source": "demo-a8 (gerçek üretici A2'dir; plan.md §14.1)",
        "units": "m",
        "wing_span_m": span,
        "nodes": [
            [-0.5 * span, 0.0, 0.0],
            [0.0, 0.0, 0.0],
            [0.5 * span, 0.0, 0.0],
            [0.0, 4.0, 0.1],
        ],
    }


def _demo_autopilot_graph() -> str:
    """Demo PX4 kontrol yapısı Mermaid metnini üretir (A5 üretim taklidi).

    Returns:
        ``autopilot_graph.mmd`` dosyasına yazılacak ham Mermaid metni.
    """
    lines = [
        "flowchart LR",
        "    RC[RC/Telemetri] --> MUX[Mode Mux]",
        "    MUX --> POS[Position Controller]",
        "    POS --> VEL[Velocity Controller]",
        "    VEL --> ATT[Attitude Controller]",
        "    ATT --> RATE[Rate Controller]",
        "    RATE --> ACT[Actuator Mixer]",
        "    TECS[TECS] --> THR[Throttle]",
        '    GAIN["Kazanç özeti: p=0.45 i=0.10 d=0.05 (demo)"] --> RATE',
    ]
    return "\n".join(lines) + "\n"


def _demo_metrics(generation: int) -> dict[str, Any]:
    """Demo için uydurma nesil metrikleri üretir (A7 üretim taklidi).

    Alanlar ``contracts/schemas/metrics.schema.json`` (v1.0.0) gerekliliklerini
    izler: ``generation``, ``full_success_rate``, ``partial_success_rate``,
    ``crash_rate``, ``max_g_p99``, ``plateau`` (+ opsiyonel alanlar).

    Args:
        generation: Nesil numarası (metrikler nesille iyileşir).

    Returns:
        ``metrics.json`` içeriği olarak yazılacak sözlük.
    """
    return {
        "generation": generation,
        "full_success_rate": round(0.912 + 0.03 * generation, 4),
        "partial_success_rate": round(max(0.0, 0.06 - 0.01 * generation), 4),
        "crash_rate": round(max(0.0, 0.028 - 0.008 * generation), 4),
        "max_g_p99": round(3.4 - 0.2 * generation, 2),
        "plateau": {
            "detected": False,
            "window_generations": 3,
            "improvement_pct": round(max(0.0, 0.31 - 0.1 * generation), 4),
        },
        "wind_limit_kt": 22.0 + 6.0 * generation,
        "tailstrike_rate": round(max(0.0, 0.04 - 0.015 * generation), 4),
        "rca": {
            "physical": ["tailstrike"] if generation == 0 else [],
            "control": ["gec_flare"] if generation == 0 else ["salinim"],
        },
    }


def _demo_flight_rows(generation: int, count: int = 20) -> list[dict[str, Any]]:
    """Demo şampiyon görev kaydı satırlarını üretir (100 Hz örneklem taklidi).

    Veri tamamen deterministiktir (rastgelelik yok); böylece aynı demo
    koşusunda ``sha256`` özeti de tekrarlanabilir olur.

    Args:
        generation: Nesil numarası (mini evrim hikâyesi için kullanılır).
        count: Üretilecek satır sayısı (varsayılan 20).

    Returns:
        Satır başına bir JSON nesnesi olacak kayıt listesi.
    """
    rows: list[dict[str, Any]] = []
    for index in range(count):
        rows.append(
            {
                "t_s": round(index * 0.01, 3),
                "alt_m": round(1500.0 + 2.5 * generation - 0.8 * index, 3),
                "ias_kt": round(140.0 + 0.05 * index + 0.5 * generation, 2),
                "g_load": round(1.0 + 0.01 * ((index % 7) - 3) + 0.02 * generation, 3),
                "wind_kt": 35.0,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    """Komut satırı arayüzü: ``--demo`` (demo paketleri üretir) + ``--clean`` (temizler).

    Demo kökü repodaki gerçek ``evolution_snapshots/`` DEĞİLDİR; ``DEMO_ROOT``
    (``artifacts/preview_a8``) kullanılır. Bu dizin gitignored olduğu için
    temizlik derdi yoktur (plan.md §14.2: ``artifacts/`` koşum çıktı alanıdır).

    Args:
        argv: Komut satırı argümanları; ``None`` ise ``sys.argv`` kullanılır.

    Returns:
        Süreç çıkış kodu (0 = başarılı).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python -m snapshots.writer",
        description="A8 snapshot yazıcı demo (plan.md §8).",
    )
    parser.add_argument("--demo", action="store_true", help="Demo snapshot paketleri üretir.")
    parser.add_argument(
        "--clean",
        action="store_true",
        help=f"Demo kökünü ({DEMO_ROOT}) siler; --demo ile birleşince önce siler sonra yazar.",
    )
    args = parser.parse_args(argv)
    if args.clean:
        shutil.rmtree(DEMO_ROOT, ignore_errors=True)
        print(f"Temizlendi: {DEMO_ROOT}")
        if not args.demo:
            return 0
    if not args.demo:
        parser.error("En az bir eylem gerekli: --demo (veya tek başına --clean)")

    writer = SnapshotWriter(root=DEMO_ROOT)
    manifests: list[dict[str, Any]] = []
    for generation in (0, 1, 2):
        # Gen 2, champion_flight_rows=None örneğidir: dosya yazılmaz, manifestte "" olur.
        rows = None if generation == 2 else _demo_flight_rows(generation)
        manifest = writer.write_generation_snapshot(
            generation=generation,
            metrics=_demo_metrics(generation),
            aircraft_mesh=_demo_mesh(generation),
            autopilot_graph_mmd=_demo_autopilot_graph(),
            champion_flight_rows=rows,
        )
        manifests.append(manifest)

    print("== A8 Snapshot Demo (plan.md §8) ==")
    print(f"Kök: {DEMO_ROOT}")
    print(f"Görev kaydı biçimi: {CHAMPION_FLIGHT_BASENAME} (pyarrow kurulu: {HAS_PYARROW})")
    for manifest in manifests:
        generation = int(manifest["generation"])
        gen_dir = DEMO_ROOT / f"gen_{generation:03d}"
        note = "  (champion_flight yok -> files.champion_flight=\"\")" if generation == 2 else ""
        print(f"-- {gen_dir.name}{note}")
        for item in sorted(gen_dir.iterdir()):
            print(f"   {item.name:<24} {item.stat().st_size:>7} bayt")
        print(f"   sha256={manifest['sha256']}")
    print(f"list_generations(): {writer.list_generations()}")
    loaded = writer.load_generation_manifest(1)
    print("load_generation_manifest(1):")
    print(json.dumps(loaded, ensure_ascii=False, indent=2))
    # Bütünlük: manifestteki sha256'yı diskteki dosyalardan yeniden hesaplayıp karşılaştır.
    files = [DEMO_ROOT / rel for rel in loaded["files"].values() if rel]
    recomputed = combined_sha256(files) == loaded["sha256"]
    print(f"sha256 yeniden hesap doğrulaması: {'OK' if recomputed else 'HATA'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
