"""Timelapse 3B mesh paneli (``mesh3d`` yüzey türetimi + gömülü renderer) testleri.

Kullanıcı şikâyeti: "morfoloji arayüzde çok çirkindi, 3B bir uçağa
benzemiyordu". Panel1 artık düz 28 noktalık tel kafes yerine ``mesh3d``
modülünün ``wing``/``meta``/``morph_genes`` alanlarından türettiği dolgulu
uçak yüzeyini canvas 2D yazılım renderer'ıyla çizer. Bu testler:

* yüzey türetimini (köşe/yüz sayıları, kapalı parçaların dışa sargısı,
  kanat açıklığı = ``wing_span_m``),
* morf genlerinin (taper / uç burulması / kamber / kalınlık) geometriye
  yansıdığını ve türetimin deterministik olduğunu,
* yer tutucu/eksik mesh'in yüzey üretmeden reddedildiğini,
* gömülü HTML çıktısını (``surf`` alanı, 3B renderer fonksiyonları, korunan
  SVG yedeği, bilgi satırı) ve
* geçici bir koşum kökünden ``--from-run`` ile gerçek HTML üretimini
  (``build_from_runs`` / ``main``) doğrular.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import pytest

from timelapse import build as timelapse_build
from timelapse.build import _demo_flight_rows, _demo_mesh, _demo_metrics
from timelapse.mesh3d import (
    MAT_ACCENT,
    MAT_FIN,
    MAT_FUSELAGE,
    MAT_HSTAB,
    MAT_NOZZLE,
    MAT_WING,
    MATERIAL_NAMES,
    derive_surface,
)

RealMesh = dict[str, Any]

#: Kapalı (hacmi tanımlı) parçaların malzeme kümeleri — uç/kök kapakları
#: (accent) kanat ve dikey stabilize kapalılığına dahildir.
_CLOSED_GROUPS: tuple[tuple[str, frozenset[int]], ...] = (
    ("gövde", frozenset({MAT_FUSELAGE, MAT_NOZZLE})),
    ("kanat", frozenset({MAT_WING, MAT_ACCENT})),
    ("yatay stabilize", frozenset({MAT_HSTAB})),
    ("dikey stabilize", frozenset({MAT_FIN, MAT_ACCENT})),
)


def _make_mesh(
    generation: int = 0,
    *,
    span: float = 14.0,
    area: float = 29.6,
    sweep_deg: float = 40.0,
    taper: float = 0.9,
    twist_deg: float = -1.2,
    camber: float = 0.0,
    camber_pos: float = 0.4,
    thickness: float = 0.12,
    morph: bool = True,
) -> RealMesh:
    """Gerçek exporter mesh'ini (28 nokta/38 kenar + wing.stations + meta) taklit eder."""
    length = 1.509 * span
    nose_x, tail_x = length / 2.0, -length / 2.0
    half = span / 2.0
    mean_chord = area / span
    chord_root = 2.0 * area / (span * (1.0 + taper))
    root_le = 0.5 * mean_chord
    root_te = root_le - chord_root
    tip_offset = math.tan(math.radians(sweep_deg)) * half

    def station(f: float) -> tuple[float, float, float, float, float]:
        y = half * f
        x_le = root_le - tip_offset * f
        chord = chord_root * (1.0 - (1.0 - taper) * f)
        x_te = x_le - chord
        z_te = -chord * math.sin(math.radians(twist_deg * f))
        return y, x_le, x_te, chord, z_te

    stations: list[dict[str, float]] = []
    for f in (0.0, 0.25, 0.5, 0.75, 1.0):
        y, x_le, x_te, chord, z_te = station(f)
        stations.append(
            {
                "fraction": f,
                "y_m": round(y, 6),
                "x_le_m": round(x_le, 6),
                "x_te_m": round(x_te, 6),
                "chord_m": round(chord, 6),
                "twist_deg": round(twist_deg * f, 3),
                "local_sweep_deg": sweep_deg,
                "z_te_m": round(z_te, 6),
            }
        )
    points: list[list[float]] = [
        [nose_x, 0.0, 0.0],
        [nose_x - 0.24 * length, 0.0, 0.0372 * length],
        [0.0, 0.0, 0.0186 * length],
        [-0.40 * length, 0.0, 0.0186 * length],
        [tail_x, 0.0, 0.0223 * length],
        [root_le, 0.0, 0.0],
        [root_te, 0.0, 0.0],
    ]
    for side in (1.0, -1.0):
        for f in (0.25, 0.5, 0.75, 1.0):
            y, x_le, x_te, _, z_te = station(f)
            points.append([round(x_le, 6), round(side * y, 6), 0.0])
            points.append([round(x_te, 6), round(side * y, 6), round(z_te, 6)])
    hstab_z = 0.0159 * length
    hstab_half = 0.28 * span
    fin_height = 0.22 * length
    points.extend(
        [
            [tail_x + 0.046 * length, 0.0, hstab_z],
            [tail_x + 0.012 * length, 0.0, hstab_z],
            [tail_x + 0.029 * length, -hstab_half, hstab_z],
            [tail_x + 0.029 * length, hstab_half, hstab_z],
            [tail_x + 0.034 * length, 0.0, 0.0186 * length + fin_height],
        ]
    )
    edges = [
        [0, 1], [1, 2], [2, 3], [3, 4], [5, 6], [2, 5], [2, 6],
        [5, 7], [6, 8], [7, 9], [9, 11], [11, 13], [8, 10], [10, 12], [12, 14],
        [7, 8], [9, 10], [11, 12], [13, 14],
        [5, 15], [6, 16], [15, 17], [17, 19], [19, 21], [16, 18], [18, 20], [20, 22],
        [15, 16], [17, 18], [19, 20], [21, 22],
        [23, 24], [23, 25], [24, 25], [23, 26], [24, 26], [3, 27], [4, 27],
    ]
    meta: dict[str, Any] = {
        "wing_span_m": span,
        "wing_area_m2": area,
        "mean_chord_m": mean_chord,
        "aspect_ratio": span * span / area,
        "sweep_deg": sweep_deg,
        "taper_ratio": taper,
        "twist_tip_deg": twist_deg,
        "hstab_span_m": 2.0 * hstab_half,
        "fin_height_m": fin_height,
        "fuselage_length_m": length,
        "node_count": 28,
        "segment_count": 38,
        "tail_volume_ratio": 0.72,
    }
    if morph:
        meta["morph_genes"] = {
            "camber": camber,
            "camber_pos": camber_pos,
            "thickness": thickness,
            "taper": taper,
            "tip_twist_deg": twist_deg,
        }
    return {
        "generation": generation,
        "aircraft_id": f"jet_f16class_g{generation:03d}",
        "source": "airframe.mesh_export (VLM gerçek)",
        "units": "m",
        "wing_span_m": span,
        "wing_area_m2": area,
        "points": [[round(v, 6) for v in p] for p in points],
        "edges": edges,
        "nodes": [[round(v, 6) for v in p] for p in points],
        "segments": edges,
        "meta": meta,
        "wing": {
            "planform": "test fixture",
            "airfoil": "naca1412" if camber > 0 else "naca0012",
            "half_span_m": half,
            "mean_chord_m": mean_chord,
            "sweep_deg": sweep_deg,
            "taper_ratio": taper,
            "twist_tip_deg": twist_deg,
            "stations": stations,
        },
        "provenance": {"generator": "test.fixture"},
        "sha256": "0" * 64,
    }


def _volume_by_material(surface: dict[str, Any]) -> dict[int, float]:
    """Yüzeyin malzeme başına işaretli hacmi (6V toplamı; dışa sargı pozitif)."""

    def cross(a: list[float], b: list[float]) -> tuple[float, float, float]:
        return (
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        )

    volumes: dict[int, float] = {}
    verts = surface["v"]
    for face in surface["q"] + surface["t"]:
        mat = face[0]
        idx = face[1:]
        a = verts[idx[0]]
        total = 0.0
        for k in range(1, len(idx) - 1):
            b = verts[idx[k]]
            c = verts[idx[k + 1]]
            n = cross(b, c)
            total += a[0] * n[0] + a[1] * n[1] + a[2] * n[2]
        volumes[mat] = volumes.get(mat, 0.0) + total / 6.0
    return volumes


def _evo_data(html: str) -> list[dict[str, Any]]:
    match = re.search(
        r'<script id="evo-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))


def _flight_rows() -> str:
    rows = []
    for i in range(12):
        x = i / 11.0
        rows.append(
            json.dumps(
                {
                    "t_s": round(i * 0.5, 1),
                    "alt_ft": round(300.0 * (1.0 - x), 1),
                    "cross_m": round(5.0 * x, 2),
                }
            )
        )
    return "\n".join(rows) + "\n"


def _write_run(run_dir: Path, gen: int, mesh: dict[str, Any]) -> Path:
    """Geçerli manifestli (birleşik SHA-256) tek nesillik koşum kökü yazar."""
    gen_dir = run_dir / f"gen_{gen:03d}"
    gen_dir.mkdir(parents=True, exist_ok=True)
    texts = {
        "aircraft_mesh.json": json.dumps(mesh, ensure_ascii=False, indent=1),
        "autopilot_graph.mmd": (
            "flowchart LR\n  RC --> MUX\n  MUX --> pid\n  pid --> mixer\n"
            "  mixer --> act\n  GAINS --> pid\n"
        ),
        "champion_flight.jsonl": _flight_rows(),
        "metrics.json": json.dumps(
            {
                "generation": gen,
                "full_success_rate": 0.8,
                "partial_success_rate": 0.1,
                "crash_rate": 0.05,
                "max_g_p99": 3.1,
            },
            ensure_ascii=False,
        ),
    }
    paths: list[Path] = []
    for name, text in texts.items():
        path = gen_dir / name
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.name):
        digest.update(path.read_bytes())
    manifest = {
        "generation": gen,
        "files": {
            "aircraft_mesh": f"{gen_dir.name}/aircraft_mesh.json",
            "autopilot_graph": f"{gen_dir.name}/autopilot_graph.mmd",
            "champion_flight": f"{gen_dir.name}/champion_flight.jsonl",
            "metrics": f"{gen_dir.name}/metrics.json",
        },
        "sha256": digest.hexdigest(),
        "created_utc": "2026-01-01T00:00:00Z",
    }
    (gen_dir / "snapshot_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return run_dir


# ----------------------------------------------------------- yüzey türetimi


def test_derive_surface_real_mesh_has_closed_shaded_parts() -> None:
    """Gerçek mesh şekli: gövde/kanat/stabilizeler/cam/nozzle/vurgu dolu yüzeyi."""
    mesh = _make_mesh(taper=0.8, twist_deg=-2.4, camber=0.01, morph=True)
    surf = derive_surface(mesh)
    assert surf is not None
    assert set(surf) == {"v", "q", "t"}
    assert len(surf["v"]) > 400
    assert len(surf["q"]) > 350
    assert len(surf["t"]) > 0
    mats = {face[0] for face in surf["q"] + surf["t"]}
    assert mats == set(range(len(MATERIAL_NAMES)))
    ys = [p[1] for p in surf["v"]]
    xs = [p[0] for p in surf["v"]]
    # Açıklık birebir wing_span_m; burun iskelet noktası [0]'da; kuyruk ötesi
    # yalnızca dikey stabilize firar kenarı kadar taşar.
    assert max(ys) == pytest.approx(mesh["wing_span_m"] / 2.0, abs=0.01)
    assert min(ys) == pytest.approx(-mesh["wing_span_m"] / 2.0, abs=0.01)
    assert max(xs) == pytest.approx(mesh["points"][0][0], abs=0.01)
    assert min(xs) < mesh["points"][4][0]
    # Kapalı parçaların sargısı dışa bakar (pozitif işaretli hacim) → JS
    # renderer'ı arka yüz eleme yapabilir.
    volumes: dict[str, float] = {}
    for mat, total in _volume_by_material(surf).items():
        volumes[MATERIAL_NAMES[mat]] = total
    raw = _volume_by_material(surf)
    for name, group in _CLOSED_GROUPS:
        volume = sum(raw.get(mat, 0.0) for mat in group)
        assert volume > 0.0, (name, volumes)


def test_taper_twist_and_camber_morph_genes_change_geometry() -> None:
    """morph_genes yüzeye yansır: taper uç kordunu, uç burulması TE z'sini değiştirir."""
    base_mesh = _make_mesh(taper=0.9, twist_deg=-1.2, camber=0.0, morph=True)
    morf_mesh = _make_mesh(taper=0.8, twist_deg=-2.4, camber=0.01, morph=True)
    base = derive_surface(base_mesh)
    morf = derive_surface(morf_mesh)
    again = derive_surface(_make_mesh(taper=0.9, twist_deg=-1.2, camber=0.0, morph=True))
    assert base is not None and morf is not None and again is not None
    # determinizm: aynı girdi → bayt-aynı JSON
    assert json.dumps(base, separators=(",", ":")) == json.dumps(
        again, separators=(",", ":")
    )
    # aynı topoloji, farklı geometri
    assert [len(base[k]) for k in ("v", "q", "t")] == [
        len(morf[k]) for k in ("v", "q", "t")
    ]
    assert base["v"] != morf["v"]
    half = 14.0 / 2.0
    tip_base = [p for p in base["v"] if abs(p[1]) > half * 0.995]
    tip_morf = [p for p in morf["v"] if abs(p[1]) > half * 0.995]
    chord_base = max(p[0] for p in tip_base) - min(p[0] for p in tip_base)
    chord_morf = max(p[0] for p in tip_morf) - min(p[0] for p in tip_morf)
    # Alan korunur: c_kök = 2S/(b(1+taper)) → uç kord = c_kök·taper; oran:
    # (0.8/1.8)/(0.9/1.9) ≈ 0.9386 (taper 0.9→0.8 uç kordunu daraltır).
    expected_ratio = (0.8 / 1.8) / (0.9 / 1.9)
    assert chord_morf == pytest.approx(chord_base * expected_ratio, rel=0.02)
    assert chord_morf < chord_base
    # uç burulması (washout): firar kenarı (en küçük x'li uç köşesi) daha yukarı
    te_base = min(tip_base, key=lambda p: p[0])
    te_morf = min(tip_morf, key=lambda p: p[0])
    z_te_morf = morf_mesh["wing"]["stations"][-1]["z_te_m"]
    z_te_base = base_mesh["wing"]["stations"][-1]["z_te_m"]
    assert te_morf[2] == pytest.approx(z_te_morf, abs=0.005)
    assert te_base[2] == pytest.approx(z_te_base, abs=0.005)
    assert te_morf[2] > te_base[2] + 0.02


def test_camber_and_thickness_genes_are_visible_in_section() -> None:
    """Kamber kesiti yukarı kaydırır, kalınlık kesit z-aralığını büyütür."""
    zero = derive_surface(_make_mesh(taper=0.9, twist_deg=0.0, camber=0.0, thickness=0.12))
    cambered = derive_surface(
        _make_mesh(taper=0.9, twist_deg=0.0, camber=0.01, thickness=0.12)
    )
    thick = derive_surface(
        _make_mesh(taper=0.9, twist_deg=0.0, camber=0.0, thickness=0.18)
    )
    assert zero is not None and cambered is not None and thick is not None

    def mid_section(surf: dict[str, Any]) -> list[list[float]]:
        return [p for p in surf["v"] if abs(abs(p[1]) - 3.5) < 1e-6]

    def mean_z(pts: list[list[float]]) -> float:
        return sum(p[2] for p in pts) / len(pts)

    def z_range(pts: list[list[float]]) -> float:
        return max(p[2] for p in pts) - min(p[2] for p in pts)

    mid_zero = mid_section(zero)
    mid_camber = mid_section(cambered)
    mid_thick = mid_section(thick)
    assert len(mid_zero) == len(mid_camber) == len(mid_thick) == 20
    assert mean_z(mid_camber) > mean_z(mid_zero) + 0.004
    assert z_range(mid_thick) > z_range(mid_zero) + 0.10


def test_derive_surface_rejects_placeholder_and_missing_meshes() -> None:
    """Eksik/yer tutucu/sayısal olmayan iskelet yüzey üretmez (None)."""
    assert derive_surface({}) is None
    assert derive_surface(None) is None
    assert derive_surface({"points": [], "edges": []}) is None
    stub = {"source": "orchestrator.run0 yer tutucu"}
    stub["nodes"] = [{"id": index} for index in range(4)]
    assert derive_surface(stub) is None
    assert derive_surface({"points": [[0.0, 0.0, 0.0]] * 10, "edges": []}) is None
    truncated = _make_mesh()
    truncated["points"] = truncated["points"][:6]
    assert derive_surface(truncated) is None


def test_demo_mesh_derives_surface_with_growing_span() -> None:
    """Uydurma demo iskeleti (16 nokta, wing.stations yok) da 3B yüzey üretir."""
    surfaces = [derive_surface(_demo_mesh(gen)) for gen in range(3)]
    assert all(surface is not None for surface in surfaces)
    spans = [
        max(p[1] for p in surface["v"]) - min(p[1] for p in surface["v"])
        for surface in surfaces
        if surface is not None
    ]
    assert spans == [
        pytest.approx(6.0, abs=0.01),
        pytest.approx(8.0, abs=0.01),
        pytest.approx(10.0, abs=0.01),
    ]


# ----------------------------------------------------- HTML / --from-run


def test_build_from_runs_embeds_3d_surface_and_keeps_svg_fallback(tmp_path: Path) -> None:
    """İki kökten gerçek HTML: surf gömülü, mesh değişmemiş, renderer+yedek tam."""
    mesh0 = _make_mesh(0, taper=0.9, twist_deg=-1.2, camber=0.0, morph=True)
    mesh1 = _make_mesh(1, taper=0.8, twist_deg=-2.4, camber=0.01, morph=True)
    run0 = _write_run(tmp_path / "gen0_run", 0, mesh0)
    run1 = _write_run(tmp_path / "gen1_run", 1, mesh1)
    out_dir = tmp_path / "preview"
    target, payloads = timelapse_build.PlayerBuilder().build_from_runs(
        [run0, run1], out_dir
    )
    assert target == out_dir / "index.html" and target.is_file()
    assert [p["generation"] for p in payloads] == [0, 1]
    html = target.read_text(encoding="utf-8")
    data = _evo_data(html)
    assert len(data) == 2
    for entry, mesh in zip(data, (mesh0, mesh1), strict=True):
        assert entry["mesh"] == mesh  # mesh JSON'un kendisi değişmedi
        surf = entry["surf"]
        assert set(surf) == {"v", "q", "t"}
        assert len(surf["v"]) > 400 and len(surf["q"]) > 350
        assert surf == derive_surface(mesh)  # deterministik gömme
        assert entry["mesh_placeholder"] is False
    assert data[0]["surf"]["v"] != data[1]["surf"]["v"]  # taper/twist/kamber farkı
    # 3B renderer + bilgi satırı + korunan SVG yedeği + çok-nesil çipleri
    for needle in (
        'id="mesh-canvas"',
        'id="mesh-svg"',
        'id="mesh-ghost"',
        'id="mesh-edges"',
        'id="mesh-nodes"',
        'id="mesh-info"',
        'id="mesh-gens"',
        'id="btn-play-mesh"',
        'class="mesh-chip"',
        "function buildScene3D",
        "function makeCamera",
        "function render3D",
        "function drawShadow",
        "function drawGhostSurface",
        "function drawWire",
        "function meshInfoText",
        "window.Mesh3D",
        "requestAnimationFrame",
        'addEventListener("pointerdown"',
        'addEventListener("wheel"',
        "function drawMeshMorph",
        "function buildMorphLayers",
        "function updateMorphPositions",
        "function drawMeshCanvas",
        "wing_span_m",
        "wing_area_m2",
        "taper_ratio",
        "twist_tip_deg",
        "morph_genes",
        "kamber",
        "morf geni yok",
        "uç burulma",
    ):
        assert needle in html, needle


def test_cli_from_run_single_generates_3d_html_in_tmp(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``main(["--from-run", ...])`` tek kökten tmp çıktıya 3B surf'lü HTML yazar."""
    mesh = _make_mesh(0, taper=0.9, twist_deg=-1.2, camber=0.0, morph=True)
    run0 = _write_run(tmp_path / "run0", 0, mesh)
    out = tmp_path / "single_out"
    code = timelapse_build.main(["--from-run", str(run0), "--out", str(out)])
    assert code == 0
    html = (out / "index.html").read_text(encoding="utf-8")
    data = _evo_data(html)
    assert len(data) == 1
    assert data[0]["surf"] == derive_surface(mesh)
    assert 'class="mesh-chip"' not in html  # tek nesilde çipler yok (eski davranış)
    assert "üretildi" in capsys.readouterr().out


def test_build_keeps_placeholder_badge_and_skips_surface_for_stub(tmp_path: Path) -> None:
    """Eski 4-düğümlük stub: rozet korunur, surf gömülmez (bilgi mesajı yolu)."""
    stub: dict[str, Any] = {
        "source": "orchestrator.run0 yer tutucu",
        "nodes": [{"id": index} for index in range(4)],
        "segments": [],
    }
    run0 = _write_run(tmp_path / "stub_run", 0, stub)
    target, payloads = timelapse_build.PlayerBuilder().build_from_run(
        run0, tmp_path / "out"
    )
    assert payloads[0]["mesh_placeholder"] is True
    data = _evo_data(target.read_text(encoding="utf-8"))
    assert data[0]["mesh_placeholder"] is True
    assert "surf" not in data[0]


# ------------------------------------- W10 ölçek: --compact / surf_ref + EVO_SURFS


def _json_script(html: str, sid: str) -> Any:
    match = re.search(
        rf'<script id="{sid}" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None, sid
    return json.loads(match.group(1))


def test_compact_flag_dedupes_surfaces_into_evo_surfs_and_refs(
    tmp_path: Path,
) -> None:
    """--compact: surf_ref + küçük EVO_SURFS sözlüğü; aynı yüzey tek kez gömülür."""
    mesh_a = _make_mesh(0, taper=0.9, twist_deg=-1.2, camber=0.0, morph=True)
    mesh_a2 = _make_mesh(1, taper=0.9, twist_deg=-1.2, camber=0.0, morph=True)
    mesh_b = _make_mesh(2, taper=0.8, twist_deg=-2.4, camber=0.01, morph=True)
    # gen 0 ve gen 1 farklı mesh JSON'u (generation/aircraft_id) ama AYNI yüzey.
    assert mesh_a != mesh_a2
    runs = [
        _write_run(tmp_path / "gen0_run", 0, mesh_a),
        _write_run(tmp_path / "gen1_run", 1, mesh_a2),
        _write_run(tmp_path / "gen2_run", 2, mesh_b),
    ]
    out_compact = tmp_path / "compact"
    target, _payloads = timelapse_build.PlayerBuilder().build_from_runs(
        runs, out_compact, compact=True
    )
    html = target.read_text(encoding="utf-8")
    data = _evo_data(html)
    surfs = _json_script(html, "evo-surfs")
    assert len(data) == 3
    assert set(surfs) == {"s0", "s1"}  # 3 nesil, 2 benzersiz yüzey
    for entry, mesh in zip(data, (mesh_a, mesh_a2, mesh_b), strict=True):
        assert "surf" not in entry  # satır içi yüzey yok
        assert "surf_ref" in entry
        assert entry["mesh"] == mesh  # tam nesilde mesh aynen korunur
        assert surfs[entry["surf_ref"]] == derive_surface(mesh)
        assert set(surfs[entry["surf_ref"]]) == {"v", "q", "t"}
    assert data[0]["surf_ref"] == data[1]["surf_ref"] == "s0"
    assert data[2]["surf_ref"] == "s1"
    # JS çözümü: g.surf || EVO_SURFS[g.surf_ref]
    for needle in (
        'id="evo-surfs"',
        "var EVO_SURFS = {};",
        "function surfOf(g)",
        "g.surf || EVO_SURFS[g.surf_ref]",
        "var surf = surfOf(g);",
        "CHAMP.surf || EVO_SURFS[CHAMP.surf_ref]",
    ):
        assert needle in html, needle

    # --compact KAPALI: eski satır içi biçim ve pinler aynen korunur.
    out_inline = tmp_path / "inline"
    target2, _ = timelapse_build.PlayerBuilder().build_from_runs(
        runs, out_inline, compact=False
    )
    html2 = target2.read_text(encoding="utf-8")
    data2 = _evo_data(html2)
    for entry, mesh in zip(data2, (mesh_a, mesh_a2, mesh_b), strict=True):
        assert "surf_ref" not in entry
        assert entry["mesh"] == mesh
        assert set(entry["surf"]) == {"v", "q", "t"}
        assert entry["surf"] == derive_surface(mesh)
    assert _json_script(html2, "evo-surfs") == {}
    assert _json_script(html2, "evo-flights") == {}
    assert target.stat().st_size < target2.stat().st_size  # tekilleştirme küçültür


def test_compact_dedupes_demo_flight_curves_into_evo_flights(tmp_path: Path) -> None:
    """--compact: 30 nesilde 3 demo eğri EVO_FLIGHTS'ta bir kez, flight_ref ile."""
    mesh = _demo_mesh(0)
    payloads: list[dict[str, Any]] = []
    for gen in range(5):
        metrics = dict(_demo_metrics(gen % 3))
        metrics["generation"] = gen
        payloads.append(
            {
                "generation": gen,
                "metrics": metrics,
                "mesh": mesh,
                "flight_rows": _demo_flight_rows(min(gen, 2)),
                "mmd": "flowchart LR\n  A --> B\n",
                "mode": "real",
                "real": None,
                "mesh_placeholder": False,
                "graph_placeholder": False,
            }
        )
    builder = timelapse_build.PlayerBuilder()
    target = builder._render_and_write(
        payloads, tmp_path / "compact", "test", compact=True
    )
    html = target.read_text(encoding="utf-8")
    data = _evo_data(html)
    flights = _json_script(html, "evo-flights")
    assert set(flights) == {"f0", "f1", "f2"}
    assert flights["f0"] == _demo_flight_rows(0)
    assert flights["f1"] == _demo_flight_rows(1)
    assert flights["f2"] == _demo_flight_rows(2)
    refs = [entry["flight_ref"] for entry in data]
    assert refs == ["f0", "f1", "f2", "f2", "f2"]  # gen 2-4 aynı eğriyi paylaşır
    assert all("flight" not in entry for entry in data)
    for needle in (
        'id="evo-flights"',
        "var EVO_FLIGHTS = {};",
        "function flightOf(g)",
        "var shared = EVO_FLIGHTS[g.flight_ref];",
        "flightOf(g).forEach",
        "var ref = flightOf(GEN[idx]);",
    ):
        assert needle in html, needle

    # --compact KAPALI: demo eğri her nesilde satır içi (eski davranış).
    target2 = builder._render_and_write(
        payloads, tmp_path / "inline", "test", compact=False
    )
    html2 = target2.read_text(encoding="utf-8")
    data2 = _evo_data(html2)
    assert all("flight_ref" not in entry for entry in data2)
    assert data2[4]["flight"] == _demo_flight_rows(2)
    assert _json_script(html2, "evo-flights") == {}


def test_auto_compact_activates_above_sixty_generations(tmp_path: Path) -> None:
    """60 nesilde satır içi, 61 nesilde otomatik compact (surf_ref + EVO_SURFS)."""
    assert timelapse_build._AUTO_COMPACT_GENS == 60
    payloads: list[dict[str, Any]] = []
    for gen in range(61):
        metrics = dict(_demo_metrics(gen % 3))
        metrics["generation"] = gen
        payloads.append(
            {
                "generation": gen,
                "metrics": metrics,
                "mesh": _demo_mesh(gen % 3),
                "flight_rows": _demo_flight_rows(gen % 3),
                "mmd": "flowchart LR\n  RC --> MUX\n",
                "mode": "real",
                "real": None,
                "mesh_placeholder": False,
                "graph_placeholder": False,
            }
        )
    builder = timelapse_build.PlayerBuilder()
    html60 = builder._render_and_write(
        payloads[:60], tmp_path / "p60", "test"
    ).read_text(encoding="utf-8")
    html61 = builder._render_and_write(
        payloads, tmp_path / "p61", "test"
    ).read_text(encoding="utf-8")
    data60 = _evo_data(html60)
    data61 = _evo_data(html61)
    assert all("surf" in entry and "surf_ref" not in entry for entry in data60)
    assert all("flight" in entry and "flight_ref" not in entry for entry in data60)
    assert _json_script(html60, "evo-surfs") == {}
    assert all("surf_ref" in entry and "surf" not in entry for entry in data61)
    assert all("flight_ref" in entry and "flight" not in entry for entry in data61)
    surfs61 = _json_script(html61, "evo-surfs")
    flights61 = _json_script(html61, "evo-flights")
    assert len(surfs61) == 3  # _demo_mesh 0/1/2 → 3 benzersiz yüzey
    assert len(flights61) == 3
    assert all(entry["surf_ref"] in surfs61 for entry in data61)
    assert all(entry["flight_ref"] in flights61 for entry in data61)


def _real_series(n_points: int) -> dict[str, Any]:
    points = [
        [round(i * 0.5, 2), round(300.0 * (1.0 - i / (n_points - 1)), 1), round(i * 0.01, 2)]
        for i in range(n_points)
    ]
    return {
        "schema": {"t": "t_s", "alt": "alt_ft", "alt_unit": "ft", "cross": "cross_m"},
        "points": points,
        "meta": {
            "raw_rows": n_points,
            "sample_rate_hz": 2.0,
            "fields": "t_s, alt_ft, cross_m",
            "stride": 1,
        },
    }


def test_max_full_gens_keeps_anchors_full_and_thins_the_rest(tmp_path: Path) -> None:
    """--max-full-gens: şampiyon/promoted/ilk/son + her k. nesil tam, diğerleri hafif."""
    meshes = [
        _make_mesh(0, taper=0.9, twist_deg=-1.2, camber=0.0, morph=True),
        _make_mesh(1, taper=0.8, twist_deg=-2.4, camber=0.01, morph=True),
    ]
    payloads: list[dict[str, Any]] = []
    for gen in range(10):
        metrics = {
            "generation": gen,
            # gen 4 en iyi skor → tahmini şampiyon; ayrıca promoted işaretli.
            "full_success_rate": 0.95 if gen == 4 else 0.8,
            "partial_success_rate": 0.1,
            "crash_rate": 0.02,
            "max_g_p99": 3.0,
            "tailstrike_rate": 0.0,
        }
        selection: dict[str, Any] = {"score": 0.5 + 0.01 * gen}
        if gen == 4:
            selection["promotion"] = "promoted"
        payloads.append(
            {
                "generation": gen,
                "metrics": metrics,
                "mesh": meshes[gen % 2],
                "flight_rows": _demo_flight_rows(gen % 3),
                "mmd": "flowchart LR\n  RC --> MUX\n",
                "mode": "real",
                "real": _real_series(200),
                "mesh_placeholder": False,
                "graph_placeholder": False,
                "selection": selection,
            }
        )
    builder = timelapse_build.PlayerBuilder()
    target = builder._render_and_write(
        payloads, tmp_path / "light", "test", compact=True, max_full_gens=3
    )
    html = target.read_text(encoding="utf-8")
    data = _evo_data(html)
    surfs = _json_script(html, "evo-surfs")
    flights = _json_script(html, "evo-flights")
    assert len(surfs) == 2 and len(flights) == 3
    # n=10, K=3 → k=ceil(10/3)=4 → {0,4,8} + çapalar {0,9,şampiyon 4, promoted 4}
    full_gens = {0, 4, 8, 9}
    light_gens = set(range(10)) - full_gens
    for entry in data:
        gen = entry["generation"]
        assert "surf" not in entry and entry["surf_ref"] in surfs
        assert "flight" not in entry and entry["flight_ref"] in flights
        assert surfs[entry["surf_ref"]] == derive_surface(meshes[gen % 2])
        real = entry["real"]
        if gen in light_gens:
            assert set(entry["mesh"]) <= {"points", "edges", "meta", "morph_genes"}
            assert "generation" not in entry["mesh"]  # hafif özet
            # 200 nokta → k=ceil(200/48)=5 → 40 + son = 41 nokta
            assert len(real["points"]) == 41
            assert real["points"][0] == payloads[gen]["real"]["points"][0]
            assert real["points"][-1] == payloads[gen]["real"]["points"][-1]
            assert real["meta"]["light"] is True
            assert real["meta"]["stride"] == 5
            assert real["meta"]["raw_rows"] == 200
        else:
            assert entry["mesh"] == meshes[gen % 2]  # tam mesh aynen
            assert real["points"] == payloads[gen]["real"]["points"]
            assert "light" not in real["meta"]
    champ = _json_script(html, "evo-champion")
    assert champ is not None and champ["generation"] == 4
    assert "surf" not in champ and "mesh" not in champ  # nesil girdisinde var
    assert 'data-champion-gen="4"' in html

    # Aynı içerik compact+max-full olmadan daha büyük olmalı (boyut kazancı).
    target_full = builder._render_and_write(
        payloads, tmp_path / "full", "test", compact=False
    )
    assert target.stat().st_size < target_full.stat().st_size
