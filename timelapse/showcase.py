"""W5 — 3B Morfoloji Stüdyosu vitrin kurucusu (``timelapse.showcase``).

``ShowcaseBuilder`` mevcut A9 ``PlayerBuilder`` çıktısını (4 panel: 3B tel kafes,
otopilot mimarisi, uçuş, performans) alır; W5 morfoloji sidecar'larını
(``morph_gNNN.json`` — ``airframe.morphology``) gömüp 5. bölüm olarak **3B
Morfoloji Stüdyosu**'nu ekler:

- Canvas2D painter sıralı 3B görüntüleyici (997 düğüm / 890 dörtgen, sabit
  topoloji): **Yüzey** (bölge renkleri + Lambert/parlaklık), **Basınç ΔCp**
  (VLM panel yükü ısı skalası), **Akış** (animasyonlu VLM akış çizgileri),
  **Tel kafes**; sürükle-döndür, tekerlek-yakınlaştır, Shift+sürükle-kaydır,
  ön ayarlı görünümler, önceki nesil hayaleti, düğüm enterpolasyonlu **morf
  oynatma**.
- Planform evrimi (üstten, gerçek ölçek), airfoil kesiti evrimi (NACA 4-haneli),
  NeuralFoil L/D iyileşme eğrisi, planform J / CDi eğrisi, nesil nesil
  aero+geometri tablosu ve seçili nesil gen/aero kartı.

Sahiplik: A9 — yalnız ``timelapse/`` klasörüne yazar; çıktı gitignored
``artifacts/preview_w5/`` altındadır. Python tarafı yalnız stdlib kullanır
(numpy/AeroSandbox importu yok; SHA-256 kanonik özet yerel olarak doğrulanır).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from timelapse.build import PlayerBuilder
from timelapse.showcase_assets import W5_CSS, W5_HTML, W5_JS

#: Sidecar şeması (``airframe.morphology.MORPH_SCHEMA`` ile aynı olmalı).
MORPH_SCHEMA: str = "w5_morphology/1"
#: Gömülü ``morph-data`` paket şeması.
BUNDLE_SCHEMA: str = "w5_showcase/1"
#: ``--out`` varsayılanı (gitignored).
DEFAULT_OUT: str = "artifacts/preview_w5"
#: ``--morph-dir`` varsayılanı (gitignored sidecar dizini).
DEFAULT_MORPH_DIR: str = "artifacts/w5_morph"

_INDEX_NAME: str = "morph_index.json"
_MORPH_DATA_ID: str = "morph-data"


def _canonical_sha256(payload: dict[str, Any]) -> str:
    """``sha256`` anahtarı hariç kanonik JSON özeti (``airframe.morphology`` aynısı)."""
    body = {k: v for k, v in payload.items() if k != "sha256"}
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_morph_index(morph_dir: Path) -> dict[str, Any]:
    """``morph_index.json``ı okur ve temel alanları doğrular."""
    index_path = morph_dir / _INDEX_NAME
    if not index_path.is_file():
        raise FileNotFoundError(f"W5 morfoloji indeksi bulunamadı: {index_path}")
    loaded: Any = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise TypeError(f"{index_path} bir JSON nesnesi olmalı")
    if loaded.get("schema") != MORPH_SCHEMA:
        raise ValueError(
            f"{index_path}: şema {loaded.get('schema')!r}, beklenen {MORPH_SCHEMA!r}"
        )
    files = loaded.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError(f"{index_path}: 'files' eşlemesi boş/eksik")
    return loaded


def load_morph_payloads(morph_dir: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """W5 sidecar'larını okur, şema + SHA-256 + ağ tutarlılığını doğrular.

    Args:
        morph_dir: ``morph_index.json`` ve ``morph_gNNN.json`` dosyalarının dizini
            (``python -m airframe.morphology --out-dir`` çıktısı).

    Returns:
        ``(index_payload, payloads)`` — payload'lar nesil numarasına göre artan.

    Raises:
        FileNotFoundError: İndeks veya listelenen sidecar dosyası yoksa.
        ValueError: Şema uyuşmuyorsa, SHA-256 tutmuyorsa ya da ağ sayaçları
            (``counts``) düğüm/dörtgen/bölge uzunluklarıyla çelişiyorsa.
    """
    directory = Path(morph_dir)
    index_payload = _load_morph_index(directory)
    files: dict[str, str] = index_payload["files"]
    payloads: list[dict[str, Any]] = []
    for key in sorted(files, key=lambda item: int(item)):
        name = files[key]
        if not isinstance(name, str) or not name:
            raise ValueError(f"morph_index.json: gen {key} için dosya adı geçersiz")
        path = directory / name
        if not path.is_file():
            raise FileNotFoundError(f"W5 morfoloji sidecar'ı bulunamadı: {path}")
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise TypeError(f"{path}: bir JSON nesnesi olmalı")
        if payload.get("schema") != MORPH_SCHEMA:
            raise ValueError(f"{path}: şema {payload.get('schema')!r}, beklenen {MORPH_SCHEMA!r}")
        expected_sha = payload.get("sha256")
        actual_sha = _canonical_sha256(payload)
        if expected_sha != actual_sha:
            raise ValueError(
                f"{path}: sha256 tutmuyor (dosya {expected_sha!r}, hesaplanan {actual_sha!r})"
            )
        mesh = payload.get("mesh")
        counts = mesh.get("counts") if isinstance(mesh, dict) else None
        if not isinstance(mesh, dict) or not isinstance(counts, dict):
            raise TypeError(f"{path}: 'mesh'/'mesh.counts' eksik")
        vertices = mesh.get("vertices")
        quads = mesh.get("quads")
        regions = mesh.get("regions")
        cp = mesh.get("cp")
        if not isinstance(vertices, list) or len(vertices) != counts.get("vertices"):
            raise ValueError(f"{path}: mesh.vertices sayısı counts.vertices ile uyuşmuyor")
        if not isinstance(quads, list) or len(quads) != counts.get("quads"):
            raise ValueError(f"{path}: mesh.quads sayısı counts.quads ile uyuşmuyor")
        if not isinstance(regions, list) or len(regions) != len(quads):
            raise ValueError(f"{path}: mesh.regions uzunluğu dörtgen sayısıyla uyuşmuyor")
        if not isinstance(cp, list) or len(cp) != len(quads):
            raise ValueError(f"{path}: mesh.cp uzunluğu dörtgen sayısıyla uyuşmuyor")
        if "genes" not in payload or "aero" not in payload or "optimization" not in payload:
            raise ValueError(f"{path}: genes/aero/optimization bloklarından biri eksik")
        payloads.append(payload)
    payloads.sort(key=lambda item: int(item["generation"]))
    return index_payload, payloads


def build_morph_bundle(payloads: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """HTML'e gömülecek ``morph-data`` paketini kurar (nesiller + sayaç özeti)."""
    if not payloads:
        raise ValueError("morph-data için en az bir nesil payload'ı gerekli")
    counts = payloads[0]["mesh"]["counts"]
    for payload in payloads[1:]:
        if payload["mesh"]["counts"] != counts:
            raise ValueError(
                "nesiller arası ağ topolojisi farklı: "
                f"gen {payloads[0]['generation']} {counts} vs "
                f"gen {payload['generation']} {payload['mesh']['counts']}"
            )
    return {
        "schema": BUNDLE_SCHEMA,
        "generations": list(payloads),
        "counts": {"generations": len(payloads), "vertices": counts["vertices"],
                   "quads": counts["quads"]},
    }


def _script_json(bundle: dict[str, Any]) -> str:
    """JSON'u ``<script>`` bloğuna güvenle gömer (``</`` → ``<\\/``)."""
    return json.dumps(
        bundle, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("</", "<\\/")


def inject_w5(base_html: str, payloads: Sequence[dict[str, Any]]) -> str:
    """A9 oynatıcı HTML'ine W5 stüdyosunu (CSS + bölüm + veri + JS) enjekte eder.

    Enjeksiyon noktaları: CSS ``</head>`` öncesi, bölüm ``<main>`` hemen sonrası,
    veri+JS ``</body>`` öncesi. ``#panel-mesh`` CSS ile gizlenir; ``#panel-w5`` ve
    ``#panel-graph`` tam genişlik olur.

    Raises:
        ValueError: Şablonda beklenen ek noktası (``</head>``, ``<main>``,
            ``</body>``) yoksa ya da birden çok geçiyorsa.
    """
    bundle = build_morph_bundle(payloads)
    data_json = _script_json(bundle)
    markers = ("</head>", "<main>", "</body>")
    for marker in markers:
        hits = base_html.count(marker)
        if hits != 1:
            raise ValueError(f"şablonda {marker!r} {hits} kez geçiyor (1 beklenirdi)")
    html_text = base_html.replace(
        "</head>", f"<style>\n{W5_CSS}\n</style>\n</head>", 1
    )
    html_text = html_text.replace("<main>", "<main>\n" + W5_HTML.rstrip("\n"), 1)
    tail = (
        f'<script id="{_MORPH_DATA_ID}" type="application/json">{data_json}</script>\n'
        f"<script>\n{W5_JS.rstrip()}\n</script>\n</body>"
    )
    html_text = html_text.replace("</body>", tail, 1)
    return html_text


@dataclass(slots=True)
class ShowcaseBuilder:
    """A9 oynatıcı + W5 morfoloji stüdyosu tek HTML vitrini derler.

    Attributes:
        player: Temel 4 panelli oynatıcıyı üreten ``PlayerBuilder`` (A9).
    """

    player: PlayerBuilder = field(default_factory=PlayerBuilder)

    def build(
        self,
        run_dirs: Sequence[str | Path],
        morph_dir: str | Path,
        out_path: str | Path,
    ) -> tuple[Path, dict[str, Any]]:
        """Gerçek koşum kökleri + morfoloji sidecar'larından W5 vitrinini yazar.

        Args:
            run_dirs: Koşum çıktı kökleri (``--from-run``; artan nesil sırası).
            morph_dir: ``morph_index.json`` + ``morph_gNNN.json`` dizini.
            out_path: Çıktı dizini (``index.html`` yazılır) ya da ``.html`` yolu.

        Returns:
            ``(yazılan HTML yolu, rapor sözlüğü)``. Rapor: ``bytes``,
            ``generations`` (morfoloji nesil numaraları), ``timelapse_payloads``,
            ``morph_index_kb``, ``counts``.

        Raises:
            FileNotFoundError: Koşum kökü ya da morfoloji dosyası yoksa.
            ValueError: Timelapse ve morfoloji nesil kümeleri uyuşmuyorsa ya da
                hiçbir timelapse payload'ı toplanamadıysa.
        """
        run_paths = [Path(item) for item in run_dirs]
        payloads = self.player.collect_from_runs(run_paths)
        if not payloads:
            raise ValueError(
                "Verilen koşum köklerinde timelapse'e alınabilir gen_NNN paketi yok: "
                + ", ".join(str(d) for d in run_paths)
            )
        index_payload, morph_payloads = load_morph_payloads(morph_dir)
        tl_gens = [int(p["generation"]) for p in payloads]
        morph_gens = [int(p["generation"]) for p in morph_payloads]
        if tl_gens != morph_gens:
            raise ValueError(
                "Timelapse ve morfoloji nesil kümeleri uyuşmuyor: "
                f"timelapse {tl_gens} vs morfoloji {morph_gens}"
            )
        source = (
            " + ".join(str(d) for d in run_paths)
            + f" (GERÇEK koşum — {len(payloads)} nesil birleşik + W5 morfoloji sidecar)"
        )
        target = Path(out_path)
        target = target if target.suffix else target / "index.html"
        html_path = self.player._render_and_write(payloads, target, source)
        base_html = html_path.read_text(encoding="utf-8")
        final_html = inject_w5(base_html, morph_payloads)
        html_path.write_text(final_html, encoding="utf-8", newline="\n")
        bundle = build_morph_bundle(morph_payloads)
        morph_json = _script_json(bundle)
        report: dict[str, Any] = {
            "html": str(html_path),
            "bytes": len(final_html.encode("utf-8")),
            "generations": morph_gens,
            "timelapse_payloads": len(payloads),
            "morph_json_kb": len(morph_json.encode("utf-8")) / 1024.0,
            "counts": bundle["counts"],
            "timelapse_source_label": source,
            "morph_index_files": dict(index_payload["files"]),
        }
        return html_path, report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m timelapse.showcase --from-run ... --morph-dir ... --out ...``."""
    parser = argparse.ArgumentParser(
        prog="python -m timelapse.showcase",
        description="W5 — 3B Morfoloji Stüdyosu vitrini (A9 oynatıcı + W5 morfoloji sidecar'ları)",
    )
    parser.add_argument(
        "--from-run",
        action="append",
        required=True,
        help="koşum kökü (ör. artifacts/w5_chain/artifacts/gen0_run); birden çok kez",
    )
    parser.add_argument(
        "--morph-dir",
        default=DEFAULT_MORPH_DIR,
        help=f"W5 sidecar dizini (varsayılan: {DEFAULT_MORPH_DIR})",
    )
    parser.add_argument(
        "--out",
        default=DEFAULT_OUT,
        help=f"çıktı dizini (index.html) veya .html dosyası (varsayılan: {DEFAULT_OUT})",
    )
    args = parser.parse_args(argv)
    builder = ShowcaseBuilder()
    path, report = builder.build(args.from_run, args.morph_dir, args.out)
    print(f"W5 vitrin yazıldı: {path} ({report['bytes'] / 1024.0:.0f} KB)")
    print(
        "  nesiller: "
        + ", ".join(f"gen {g:03d}" for g in report["generations"])
        + f" · morf verisi {report['morph_json_kb']:.0f} KB"
        + f" · ağ {report['counts']['vertices']} düğüm / {report['counts']['quads']} dörtgen"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
