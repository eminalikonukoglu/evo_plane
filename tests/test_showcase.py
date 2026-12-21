"""W5 — 3B Morfoloji Stüdyosu vitrin kurucu testleri (``timelapse.showcase``).

Hızlı ve izole: AeroSandbox çağrılmaz; morfoloji sidecar'ları ve timelapse
paketleri ``tmp_path`` içinde elle kurulur. Kanonik SHA-256 bağımsız bir
kopyayla değil, üretimdeki ``_canonical_sha256`` ile hesaplanır; sınanan şey
yükleme doğrulaması, enjeksiyon noktaları, veri kaçışı ve uçtan uca kurucudur.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from timelapse.showcase import (
    BUNDLE_SCHEMA,
    MORPH_SCHEMA,
    ShowcaseBuilder,
    _canonical_sha256,
    build_morph_bundle,
    inject_w5,
    load_morph_payloads,
    main,
)
from timelapse.showcase_assets import W5_HTML, W5_JS

_CREATED_UTC: str = "2026-01-01T00:00:00Z"


# ------------------------------------------------------------ sentetik kurucular


def _morph_payload(
    generation: int,
    *,
    n_vertices: int = 4,
    n_quads: int = 2,
    taper: float = 0.9,
    note: str = "",
) -> dict[str, Any]:
    """Şema-geçerli minik bir ``morph_gNNN.json`` payload'ı üretir (sha256 dahil)."""
    payload: dict[str, Any] = {
        "schema": MORPH_SCHEMA,
        "generation": generation,
        "source": {"run_dir": f"runs/gen{generation}_run", "note": note},
        "genes": {
            "airfoil": {"name": "NACA 0012", "m": 0.0, "p": 0.4, "t": 0.12},
            "taper": taper,
            "tip_twist_deg": -1.0,
            "dihedral_deg": 2.0,
        },
        "geometry": {"contract": {"wingspan_m": 9.96}, "layout": {"span_m": 9.96}},
        "aero": {
            "vlm": {"CL": 0.35, "CDi": 0.01, "cp_max": 1.0, "cp_min": 0.0},
            "airfoil": {"L_over_D": 62.8},
            "planform": {"J": 0.01},
        },
        "optimization": {"airfoil_rounds": [], "planform_rounds": []},
        "mesh": {
            "vertices": [[float(i), 0.0, 0.0] for i in range(n_vertices)],
            "quads": [[0, 1, 2, 2] for _ in range(n_quads)],
            "regions": ["wing"] * n_quads,
            "cp": [0.5] * n_quads,
            "counts": {"vertices": n_vertices, "quads": n_quads},
        },
        "streamlines": [],
    }
    payload["sha256"] = _canonical_sha256(payload)
    return payload


def _write_morph_dir(root: Path, payloads: list[dict[str, Any]]) -> Path:
    """``morph_gNNN.json`` + ``morph_index.json`` dosyalarını yazar."""
    root.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    generations: list[dict[str, Any]] = []
    for payload in payloads:
        name = f"morph_g{int(payload['generation']):03d}.json"
        (root / name).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        files[str(payload["generation"])] = name
        generations.append({"generation": payload["generation"], "sha256": payload["sha256"]})
    index = {
        "schema": MORPH_SCHEMA,
        "kind": "index",
        "generations": generations,
        "files": files,
    }
    (root / "morph_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return root


def _write_run_package(run_root: Path, generation: int) -> None:
    """Minik geçerli bir A9 snapshot paketi (``gen_NNN``) kurar."""
    gen_name = f"gen_{generation:03d}"
    gen_dir = run_root / gen_name
    gen_dir.mkdir(parents=True, exist_ok=True)
    contents: dict[str, bytes] = {
        "aircraft_mesh.json": json.dumps(
            {
                "generation": generation,
                "aircraft_id": f"jet_f16class_g{generation:03d}",
                "wing_span_m": 9.96 + generation,
                "wing_area_m2": 27.87 + generation,
                "sha256": "mesh",
                "meta": {"sweep_deg": 40.0},
                "points": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                "edges": [[0, 1], [1, 2], [2, 0]],
            }
        ).encode("utf-8"),
        "autopilot_graph.mmd": (
            "graph TD\n  RC[RC] --> MUX[Mux]\n  MUX --> A[Aktüatörler]\n"
            "  G[GAINS] --> MUX\n  P[position_ctrl] --> A\n"
        ).encode(),
        "champion_flight.jsonl": (
            b'{"t_s": 0.0, "alt_ft": 100.0, "cross_m": 0.0}\n'
            b'{"t_s": 1.0, "alt_ft": 95.0, "cross_m": 0.4}\n'
        ),
        "metrics.json": json.dumps(
            {"generation": generation, "full_success_rate": 0.5, "max_g_p99": 4.0}
        ).encode("utf-8"),
    }
    for filename, data in contents.items():
        (gen_dir / filename).write_bytes(data)
    digest = hashlib.sha256()
    for filename in sorted(contents):
        digest.update(contents[filename])
    manifest = {
        "generation": generation,
        "files": {
            "aircraft_mesh": f"{gen_name}/aircraft_mesh.json",
            "autopilot_graph": f"{gen_name}/autopilot_graph.mmd",
            "champion_flight": f"{gen_name}/champion_flight.jsonl",
            "metrics": f"{gen_name}/metrics.json",
        },
        "sha256": digest.hexdigest(),
        "created_utc": _CREATED_UTC,
    }
    (gen_dir / "snapshot_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


_BASE_HTML = (
    '<!DOCTYPE html><html lang="tr"><head><style>:root{color-scheme:dark;}</style></head>'
    '<body><main>\n  <section class="panel" id="panel-mesh"></section>\n</main>'
    "<footer></footer></body></html>"
)


# ------------------------------------------------------------------ sidecar yükleme


def test_load_morph_payloads_roundtrip_and_generation_order(tmp_path: Path) -> None:
    """Geçerli sidecar'lar nesil sırasına göre döner; indeks sırası önemsiz."""
    morph_dir = _write_morph_dir(
        tmp_path / "morph", [_morph_payload(2, taper=0.8), _morph_payload(0), _morph_payload(1)]
    )
    # İndeks anahtarlarını karışık yaz (dosya adı sırası nesil sırası değil).
    index_path = morph_dir / "morph_index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["files"] = {"2": "morph_g002.json", "0": "morph_g000.json", "1": "morph_g001.json"}
    index_path.write_text(json.dumps(index), encoding="utf-8")
    loaded_index, payloads = load_morph_payloads(morph_dir)
    assert [p["generation"] for p in payloads] == [0, 1, 2]
    assert payloads[2]["genes"]["taper"] == 0.8
    assert loaded_index["files"]["2"] == "morph_g002.json"
    for payload in payloads:
        assert payload["sha256"] == _canonical_sha256(payload)


def test_load_morph_payloads_rejects_tampered_missing_and_bad_schema(tmp_path: Path) -> None:
    """Bozuk iz sessizce yutulmaz: sha, eksik dosya, şema ve tip hataları açık."""
    morph_dir = _write_morph_dir(tmp_path / "morph", [_morph_payload(0)])
    path = morph_dir / "morph_g000.json"
    original = json.loads(path.read_text(encoding="utf-8"))

    tampered = json.loads(json.dumps(original))
    tampered["genes"]["taper"] = 0.5  # sha256 güncellenmedi
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="sha256"):
        load_morph_payloads(morph_dir)

    bad_schema = json.loads(json.dumps(original))
    bad_schema["schema"] = "w5_morphology/0"
    bad_schema["sha256"] = _canonical_sha256(bad_schema)
    path.write_text(json.dumps(bad_schema), encoding="utf-8")
    with pytest.raises(ValueError, match="şema"):
        load_morph_payloads(morph_dir)

    bad_counts = json.loads(json.dumps(original))
    bad_counts["mesh"]["counts"]["vertices"] = 99
    bad_counts["sha256"] = _canonical_sha256(bad_counts)
    path.write_text(json.dumps(bad_counts), encoding="utf-8")
    with pytest.raises(ValueError, match="vertices"):
        load_morph_payloads(morph_dir)

    no_quads = json.loads(json.dumps(original))
    no_quads["mesh"]["quads"] = [[0, 1, 2, 2]]
    no_quads["mesh"]["counts"]["quads"] = 2
    no_quads["sha256"] = _canonical_sha256(no_quads)
    path.write_text(json.dumps(no_quads), encoding="utf-8")
    with pytest.raises(ValueError, match="quads"):
        load_morph_payloads(morph_dir)

    no_mesh = json.loads(json.dumps(original))
    no_mesh["mesh"] = "yok"
    no_mesh["sha256"] = _canonical_sha256(no_mesh)
    path.write_text(json.dumps(no_mesh), encoding="utf-8")
    with pytest.raises(TypeError, match="mesh"):
        load_morph_payloads(morph_dir)

    path.write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError):
        load_morph_payloads(morph_dir)

    path.unlink()
    with pytest.raises(FileNotFoundError, match="morph_g000.json"):
        load_morph_payloads(morph_dir)

    with pytest.raises(FileNotFoundError, match="morph_index.json"):
        load_morph_payloads(tmp_path / "olmayan")

    (morph_dir / "morph_index.json").write_text(
        json.dumps({"schema": "baska", "files": {"0": "morph_g000.json"}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="şema"):
        load_morph_payloads(morph_dir)


def test_build_morph_bundle_counts_and_topology_guard() -> None:
    """Paket sayacı ve nesiller arası ağ topolojisi eşitliği denetlenir."""
    bundle = build_morph_bundle([_morph_payload(0), _morph_payload(1)])
    assert bundle["schema"] == BUNDLE_SCHEMA
    assert bundle["counts"] == {"generations": 2, "vertices": 4, "quads": 2}
    assert [g["generation"] for g in bundle["generations"]] == [0, 1]
    with pytest.raises(ValueError, match="topoloji"):
        build_morph_bundle([_morph_payload(0), _morph_payload(1, n_vertices=5)])
    with pytest.raises(ValueError, match="topoloji"):
        build_morph_bundle([_morph_payload(0), _morph_payload(1, n_quads=3)])
    with pytest.raises(ValueError, match="en az bir"):
        build_morph_bundle([])


# ---------------------------------------------------------------------- enjeksiyon


def test_inject_w5_positions_css_section_data_and_script() -> None:
    """CSS ``</head>`` öncesi, bölüm ``<main>`` sonrası, veri+JS ``</body>`` öncesi."""
    payloads = [_morph_payload(0), _morph_payload(1, note="</script><script>alert(1)</script>")]
    out = inject_w5(_BASE_HTML, payloads)
    assert out.index("/* ---- W5: 3B Morfoloji Stüdyosu") < out.index("</head>")
    assert out.index("#panel-mesh { display: none !important; }") < out.index("</head>")
    assert "#panel-w5, #panel-graph { grid-column: 1 / -1; }" in out
    main_pos = out.index("<main>")
    w5_pos = out.index('id="panel-w5"')
    assert main_pos < w5_pos < out.index("</main>")
    assert out.count('id="panel-w5"') == 1
    # Gizlenen eski panel DOM'da kalır (A9 APP_JS kimlikleri bozulmaz).
    assert 'id="panel-mesh"' in out
    assert out.index('id="morph-data"') < out.index("</body>")
    assert out.index("window.W5Studio = {") < out.index("</body>")
    assert out.rstrip().endswith("</html>")
    # Gömülü veri: script bloğu erken kapanmaz, JSON payload'ların aynısıdır.
    start_tag = '<script id="morph-data" type="application/json">'
    start = out.index(start_tag) + len(start_tag)
    end = out.index("</script>", start)
    raw = out[start:end]
    assert "</script" not in raw
    assert "<\\/script>" in raw  # kaynaktaki </script> kaçırıldı
    loaded = json.loads(raw.replace("<\\/", "</"))
    assert loaded["generations"] == payloads
    assert loaded["counts"]["generations"] == 2


def test_inject_w5_rejects_template_without_unique_markers() -> None:
    """Şablon ek noktaları tekil değilse enjeksiyon sessizce bozulmaz."""
    with pytest.raises(ValueError, match="</body>"):
        inject_w5("<html><head></head><body><main></main></html>", [_morph_payload(0)])
    with pytest.raises(ValueError, match="<main>"):
        inject_w5("<html><head></head><body></body><body></body></html>", [_morph_payload(0)])
    with pytest.raises(ValueError, match="</head>"):
        inject_w5("<html><main></main></body></html>", [_morph_payload(0)])


def test_showcase_assets_are_self_contained_vanilla() -> None:
    """Varlıklar harici bağımlılık (CDN/fetch/import) kullanmaz; bölüm iskeleti tam."""
    assert "http://" not in W5_JS and "https://" not in W5_JS
    assert "fetch(" not in W5_JS and "XMLHttpRequest" not in W5_JS and "import(" not in W5_JS
    for element_id in (
        'id="w5-canvas"',
        'id="w5-planform"',
        'id="w5-airfoil"',
        'id="w5-ld"',
        'id="w5-j"',
        'id="w5-table"',
        'id="w5-legend"',
        'id="w5-info"',
        'id="w5-gens"',
        'id="w5-play"',
        'data-mode="surface"',
        'data-mode="cp"',
        'data-mode="flow"',
        'data-mode="wire"',
        'data-view="hero"',
        'data-view="front"',
        'data-view="side"',
        'data-view="top"',
    ):
        assert element_id in W5_HTML, f"W5 bölüm iskeletinde eksik: {element_id}"
    # Dürüstlük notları: ΔCp panel yükü (yüzey basıncı değil), gövde VLM dışı.
    assert "ΔCp = F<sub>n</sub>/(q·A)" in W5_HTML
    assert "yüzey basınç dağılımı değildir" in W5_HTML
    assert "gövde VLM'de yoktur" in W5_HTML
    assert "window.W5Studio = {" in W5_JS


# ------------------------------------------------------------------ uçtan uca kurucu


def test_showcase_builder_end_to_end_synthetic_run(tmp_path: Path) -> None:
    """Sentetik koşum kökü + sidecar → tek HTML (A9 verisi + W5 stüdyosu gömülü)."""
    run_root = tmp_path / "runs"
    _write_run_package(run_root, 0)
    _write_run_package(run_root, 1)
    morph_dir = _write_morph_dir(
        tmp_path / "morph", [_morph_payload(0), _morph_payload(1, taper=0.8)]
    )
    out_dir = tmp_path / "preview"
    path, report = ShowcaseBuilder().build([run_root], morph_dir, out_dir)
    assert path == out_dir / "index.html" and path.is_file()
    html = path.read_text(encoding="utf-8")
    assert 'id="evo-data"' in html and 'id="morph-data"' in html
    assert 'id="panel-w5"' in html and html.count('id="panel-w5"') == 1
    assert "#panel-mesh { display: none !important; }" in html
    assert report["generations"] == [0, 1]
    assert report["timelapse_payloads"] == 2
    assert report["counts"] == {"generations": 2, "vertices": 4, "quads": 2}
    assert report["bytes"] == len(html.encode("utf-8"))
    assert report["morph_index_files"] == {"0": "morph_g000.json", "1": "morph_g001.json"}
    assert "W5 morfoloji sidecar" in report["timelapse_source_label"]
    # Timelapse verisi ev sahibi şablondan, morf verisi sidecar'lardan gelir.
    evo_tag = '<script id="evo-data" type="application/json">'
    evo_start = html.index(evo_tag) + len(evo_tag)
    evo = json.loads(html[evo_start:html.index("</script>", evo_start)].replace("<\\/", "</"))
    assert [g["generation"] for g in evo] == [0, 1]
    morph_tag = '<script id="morph-data" type="application/json">'
    morph_start = html.index(morph_tag) + len(morph_tag)
    morph = json.loads(html[morph_start:html.index("</script>", morph_start)].replace("<\\/", "</"))
    assert morph["generations"][1]["genes"]["taper"] == 0.8
    # Aynı çıktı yolu ikinci kez yazılabilir (yeniden üretilebilir).
    path2, report2 = ShowcaseBuilder().build([run_root], morph_dir, path)
    assert path2 == path and report2["bytes"] == report["bytes"]


def test_showcase_builder_rejects_generation_mismatch_and_bad_sidecar(tmp_path: Path) -> None:
    """Timelapse ve morfoloji nesil kümeleri uyuşmazsa ya da sidecar bozuksa hata."""
    run_root = tmp_path / "runs"
    _write_run_package(run_root, 0)
    _write_run_package(run_root, 1)
    morph_missing = _write_morph_dir(tmp_path / "morph_eksik", [_morph_payload(0)])
    with pytest.raises(ValueError, match="uyuşmuyor"):
        ShowcaseBuilder().build([run_root], morph_missing, tmp_path / "out1")
    assert not (tmp_path / "out1" / "index.html").exists()

    morph_bad = _write_morph_dir(tmp_path / "morph_bozuk", [_morph_payload(0), _morph_payload(1)])
    sidecar = morph_bad / "morph_g001.json"
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    data["aero"]["vlm"]["CL"] = 9.99  # sha256 güncellenmedi
    sidecar.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="sha256"):
        ShowcaseBuilder().build([run_root], morph_bad, tmp_path / "out2")
    assert not (tmp_path / "out2" / "index.html").exists()

    with pytest.raises(FileNotFoundError):
        ShowcaseBuilder().build([tmp_path / "olmayan_kok"], morph_missing, tmp_path / "out3")


def test_showcase_cli_main_smoke(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``python -m timelapse.showcase`` eşdeğeri ``main`` çıktıyı yazar ve özet basar."""
    run_root = tmp_path / "runs"
    _write_run_package(run_root, 0)
    morph_dir = _write_morph_dir(tmp_path / "morph", [_morph_payload(0)])
    out_html = tmp_path / "w5.html"
    rc = main(
        ["--from-run", str(run_root), "--morph-dir", str(morph_dir), "--out", str(out_html)]
    )
    assert rc == 0
    assert out_html.is_file()
    captured = capsys.readouterr().out
    assert "W5 vitrin yazıldı" in captured
    assert "gen 000" in captured
    assert 'id="morph-data"' in out_html.read_text(encoding="utf-8")
