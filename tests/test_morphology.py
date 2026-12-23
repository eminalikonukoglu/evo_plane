"""W5 — 3B morfoloji (AeroSandbox VLM + NeuralFoil) birim ve entegrasyon testleri.

Saf geometri testleri (NACA koordinatları, yerleşim, yoğun ağ, eğilme indeksi)
AeroSandbox importu gerektirmez; tek entegrasyon testi gerçek VLM + NeuralFoil
çağrısını düşük çözünürlükte koşar (``importorskip``).
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from airframe.morphology import (
    AIRFOIL_BOUNDS,
    BASE_GENES,
    BEND_PENALTY_MU,
    CL_TARGET,
    FUSELAGE_LENGTH_M,
    LIFTING_GROUPS,
    MORPH_SCHEMA,
    NACA_SIDE_POINTS,
    PLANFORM_BOUNDS,
    MorphGenes,
    _canonical_sha256,
    airfoil_name,
    bend_index,
    collect_generation_specs,
    layout_from_geometry,
    naca4_coordinates,
    tessellate,
)

_GEOM0: dict[str, float] = {
    "wingspan_m": 9.96,
    "wing_area_m2": 27.87,
    "sweep_deg": 40.0,
    "tail_volume_ratio": 0.72,
    "gear_height_m": 2.05,
    "cg_fraction": 0.31,
    "control_surface_scale": 1.0,
}
_GEOM1: dict[str, float] = {**_GEOM0, "wingspan_m": 14.0, "wing_area_m2": 29.6362}


# ------------------------------------------------------------ saf geometri


def test_naca4_coordinates_ring_order_and_shape() -> None:
    """Halka: üst TE→LE, alt LE→TE; 2n−1 nokta; LE (0,0), TE (1,0) kapalı."""
    loop = naca4_coordinates(0.0, 0.4, 0.12, n=13)
    assert loop.shape == (2 * 13 - 1, 2) == (NACA_SIDE_POINTS * 2 - 1, 2)
    assert loop[0, 0] == pytest.approx(1.0) and loop[0, 1] == pytest.approx(0.0, abs=1e-9)
    le = loop[12]
    assert le[0] == pytest.approx(0.0, abs=1e-12) and le[1] == pytest.approx(0.0, abs=1e-12)
    assert loop[-1, 0] == pytest.approx(1.0) and loop[-1, 1] == pytest.approx(0.0, abs=1e-9)
    # Simetrik profil: üst ve alt ayna (i ↔ 2n−2−i).
    upper = loop[:13]
    lower = loop[12:][::-1]
    assert np.allclose(upper[:, 0], lower[:, 0])
    assert np.allclose(upper[:, 1], -lower[:, 1], atol=1e-12)
    # Maksimum kalınlık ~ t (cosine dağılımı örneklemesiyle %2 tolerans).
    thick = upper[:, 1] - lower[:, 1]
    assert float(thick.max()) == pytest.approx(0.12, rel=0.03)
    # Kamberli profil: orta hat pozitif, üst yüzey ortalaması alttan yukarıda.
    cambered = naca4_coordinates(0.04, 0.4, 0.12, n=13)
    cam_upper = cambered[:13][::-1]
    cam_lower = cambered[12:]
    assert float(np.mean(cam_upper[:, 1] + cam_lower[:, 1])) > 0.0


def test_morph_genes_validation_and_airfoil_name() -> None:
    """Gen sınırları ve NACA adlandırması."""
    assert BASE_GENES.airfoil_name == "NACA 0012"
    assert airfoil_name(0.02, 0.4, 0.12) == "NACA 2412"
    assert airfoil_name(0.0, 0.3, 0.08) == "NACA 0008"
    assert MorphGenes(camber=0.03, camber_pos=0.45, thickness=0.09, taper=0.6).taper == 0.6
    with pytest.raises(ValueError):
        MorphGenes(camber=0.5)
    with pytest.raises(ValueError):
        MorphGenes(taper=0.1)
    with pytest.raises(ValueError):
        MorphGenes(tip_twist_deg=-20.0)
    with pytest.raises(ValueError):
        MorphGenes(thickness=0.01)
    # W10: geniş güven kutuları (m 0–0.08, p 0.20–0.60, t 0.06–0.16;
    # taper 0.30–1.0, burulma −6…+2°).
    assert AIRFOIL_BOUNDS == {"m": (0.0, 0.08), "p": (0.20, 0.60), "t": (0.06, 0.16)}
    assert PLANFORM_BOUNDS == {"taper": (0.30, 1.0), "tip_twist_deg": (-6.0, 2.0)}


def test_layout_scales_wing_not_fuselage_and_tail_volume() -> None:
    """Açıklık büyür → gövde sabit 15,03 m, kök kord küçülür, alan korunur."""
    g = replace(BASE_GENES, taper=0.6)
    l0 = layout_from_geometry(_GEOM0, g)
    l1 = layout_from_geometry(_GEOM1, g)
    assert l0.fuselage_length_m == pytest.approx(FUSELAGE_LENGTH_M) == l1.fuselage_length_m
    assert l1.span_m > l0.span_m
    assert l1.root_chord_m < l0.root_chord_m
    assert l1.tip_chord_m / l1.root_chord_m == pytest.approx(0.6)
    # Alan korunumu: yamuk planform alanı = (cr+ct)/2 · b.
    for lay in (l0, l1):
        area = 0.5 * (lay.root_chord_m + lay.tip_chord_m) * lay.span_m
        assert area == pytest.approx(lay.area_m2, rel=1e-9)
        assert lay.mac_m < lay.root_chord_m and lay.mac_m > lay.tip_chord_m
    # Yatay kuyruk: normalize kuyruk hacmi oranı alanı ölçekler (V_H=0.72 → %26).
    big_tail = layout_from_geometry({**_GEOM0, "tail_volume_ratio": 1.0}, g)
    assert big_tail.hstab_area_m2 > l0.hstab_area_m2
    assert l0.hstab_area_m2 == pytest.approx(0.26 * l0.area_m2)
    assert big_tail.hstab_area_m2 == pytest.approx(0.26 * l0.area_m2 / 0.72)
    # Uç firar kenarı gövde kuyruğuna oturur (0.985·L) ve gövde içinde kalır.
    tip_te = (
        l0.x_hstab_le_m
        + math.tan(math.radians(30.0)) * (l0.hstab_span_m / 2.0)
        + l0.hstab_tip_chord_m
    )
    assert tip_te == pytest.approx(0.985 * FUSELAGE_LENGTH_M, rel=1e-9)
    assert l0.x_hstab_le_m > l0.x_wing_le_m
    # Kanat uç LE'si süpürme ile geriye gider; geniş kanatta uç TE gövdeyi aşmaz.
    assert l1.x_wing_le_m == pytest.approx(0.34 * FUSELAGE_LENGTH_M)
    tip_le_x = l1.x_wing_le_m + math.tan(math.radians(40.0)) * (l1.span_m / 2.0)
    assert tip_le_x + l1.tip_chord_m < FUSELAGE_LENGTH_M
    # Genlerden bağımsız: taper 1.0'da kök = uç kord = ortalama kord.
    l_rect = layout_from_geometry(_GEOM0, BASE_GENES)
    assert l_rect.root_chord_m == pytest.approx(l_rect.mac_m)
    assert l_rect.y_mac_m == pytest.approx(l_rect.span_m / 4.0)


def test_tessellate_fixed_topology_regions_and_extents() -> None:
    """Ağ topolojisi her nesilde aynı; bölgeler ve uç ölçüleri gerçek geometriyi izler."""
    g0 = BASE_GENES
    g1 = replace(BASE_GENES, camber=0.02, camber_pos=0.4, thickness=0.09, taper=0.6, tip_twist_deg=-3.0)
    m0 = tessellate(layout_from_geometry(_GEOM0, g0), g0)
    m1 = tessellate(layout_from_geometry(_GEOM1, g1), g1)
    assert m0["counts"] == m1["counts"]
    assert m0["vertices"].shape == (m0["counts"]["vertices"], 3)
    assert m0["quads"].shape == (m0["counts"]["quads"], 4)
    assert len(m0["regions"]) == m0["counts"]["quads"]
    assert m0["regions"] == m1["regions"]  # sabit bölge sırası
    assert np.array_equal(m0["quads"], m1["quads"])
    assert int(m0["quads"].max()) == m0["counts"]["vertices"] - 1
    assert min(m0["counts"].values()) > 500
    for mesh in (m0, m1):
        v = mesh["vertices"]
        assert np.isfinite(v).all()
        assert float(v[:, 0].min()) == pytest.approx(0.0, abs=1e-6)
        assert float(v[:, 0].max()) == pytest.approx(FUSELAGE_LENGTH_M, abs=1e-6)
    names = set(m0["regions"])
    expected = {
        "wing", "wing_cs", "wing_tip", "hstab", "hstab_cs", "hstab_tip",
        "fin", "fin_cs", "fin_tip", "fuselage", "canopy", "nozzle",
    }
    assert names == expected
    # Kanat uçları gerçek yarı-açıklıkta: geniş kanatta daha dışarıda.
    for mesh, span in ((m0, 9.96), (m1, 14.0)):
        wing_idx = [
            i for i, reg in enumerate(mesh["regions"]) if reg in {"wing", "wing_cs", "wing_tip"}
        ]
        y_abs = np.abs(mesh["vertices"][mesh["quads"][wing_idx].reshape(-1), 1])
        assert float(y_abs.max()) == pytest.approx(span / 2.0, abs=1e-6)
    # Konik kanatta uç kord kök korddan kısa: uç kapak dörtgenleri daha dar.
    def tip_cap_chord(mesh: dict[str, Any]) -> float:
        idx = [i for i, reg in enumerate(mesh["regions"]) if reg == "wing_tip"]
        pts = mesh["vertices"][mesh["quads"][idx[0]]]
        return float(pts[:, 0].max() - pts[:, 0].min())

    assert tip_cap_chord(m1) < tip_cap_chord(m0)
    # Uç kapağı dörtgenleri kapanır: her hücrede üst ve alt yüzey noktaları eşleşir,
    # son hücrede LE'de iki düğüm çakışır (üçgen) — sıfır alanlı dörtgen yok.
    tip_idx = [i for i, reg in enumerate(m0["regions"]) if reg == "wing_tip"]
    for qi in tip_idx[:6]:
        p = m0["vertices"][m0["quads"][qi]]
        area2 = float(np.linalg.norm(np.cross(p[2] - p[0], p[3] - p[1])))
        assert area2 > 1e-9
    # Taşıyıcı olmayan bölgeler ΔCp renklendirmesine girmez.
    assert LIFTING_GROUPS["wing_cs"] == "wing" and "fuselage" not in LIFTING_GROUPS


def test_bend_index_and_planform_constants() -> None:
    """Eğilme indeksi dikdörtgende 1.0, taper arttıkça artar; katsayılar tutarlı."""
    assert bend_index(1.0) == pytest.approx(1.0, abs=1e-9)
    assert bend_index(0.35) < bend_index(0.5) < bend_index(0.7) < bend_index(1.0)
    assert bend_index(0.35) == pytest.approx(0.710, abs=0.01)
    assert 0.0005 < BEND_PENALTY_MU < 0.003


def test_collect_generation_specs_from_synthetic_run(tmp_path: Path) -> None:
    """Koşum kökünden nesil tanımları: mesh sözleşme ölçüleri + tanım izi."""
    run0 = tmp_path / "artifacts" / "gen0_run"
    run1 = tmp_path / "artifacts" / "gen1_run"
    for run_dir, gen, span, area, tid in (
        (run0, 0, 9.96, 27.87, 0.72),
        (run1, 1, 12.5, 29.0, 0.80),
    ):
        gen_dir = run_dir / f"gen_{gen:03d}"
        gen_dir.mkdir(parents=True)
        (gen_dir / "aircraft_mesh.json").write_text(
            json.dumps(
                {
                    "generation": gen,
                    "aircraft_id": f"jet_f16class_g{gen:03d}",
                    "wing_span_m": span,
                    "wing_area_m2": area,
                    "sha256": f"mesh-{gen}",
                    "meta": {"sweep_deg": 40.0, "tail_volume_ratio": tid},
                }
            ),
            encoding="utf-8",
        )
    (run1 / "aircraft_def.json").write_text(
        json.dumps(
            {
                "aircraft_id": "jet_f16class_g001",
                "generation": 1,
                "geometry": {**_GEOM1, "wing_area_m2": 29.0, "cg_fraction": 0.33,
                             "control_surface_scale": 1.2},
            }
        ),
        encoding="utf-8",
    )
    specs = collect_generation_specs([run0, run1])
    assert [s["generation"] for s in specs] == [0, 1]
    assert specs[0]["geometry"]["wingspan_m"] == pytest.approx(9.96)
    assert specs[0]["geometry"]["cg_fraction"] == pytest.approx(0.31)  # iz yok → varsayılan
    assert specs[0]["source"]["aircraft_def_file"] == ""
    assert specs[1]["geometry"]["wingspan_m"] == pytest.approx(12.5)
    assert specs[1]["geometry"]["wing_area_m2"] == pytest.approx(29.0)
    assert specs[1]["geometry"]["cg_fraction"] == pytest.approx(0.33)
    assert specs[1]["geometry"]["control_surface_scale"] == pytest.approx(1.2)
    assert specs[1]["geometry"]["tail_volume_ratio"] == pytest.approx(0.80)
    assert specs[1]["source"]["mesh_sha256"] == "mesh-1"
    with pytest.raises(FileNotFoundError):
        collect_generation_specs([tmp_path / "yok"])


# ------------------------------------------------- gerçek AeroSandbox entegrasyonu


def test_real_aerosandbox_series_baseline_and_one_round(tmp_path: Path) -> None:
    """Gerçek VLM + NeuralFoil: 2 nesil seri; gen1 genlerini iyileştirir, ağ sabit."""
    pytest.importorskip("aerosandbox")
    from airframe.morphology import (
        airfoil_eval,
        evolve_morphology_series,
        write_morphology_series,
    )

    # NeuralFoil: kamberli NACA 2412, simetrik NACA 0012'den yüksek L/D.
    naca0012 = airfoil_eval(BASE_GENES)
    naca2412 = airfoil_eval(replace(BASE_GENES, camber=0.02, camber_pos=0.4, thickness=0.10))
    assert naca0012["ok"] and naca2412["ok"]
    assert naca2412["L_over_D"] > naca0012["L_over_D"]
    assert naca0012["L_over_D"] == pytest.approx(62.8, abs=1.5)

    specs = [
        {"generation": 0, "geometry": dict(_GEOM0), "source": {"run_dir": "x"}},
        {"generation": 1, "geometry": dict(_GEOM1), "source": {"run_dir": "y"}},
    ]
    reports = evolve_morphology_series(
        specs,
        spanwise=6,
        chordwise=4,
        airfoil_maxiter=6,
        planform_maxiter=1,
        with_streamlines=False,
    )
    assert [r.generation for r in reports] == [0, 1]
    p0, p1 = reports[0].payload, reports[1].payload
    for payload in (p0, p1):
        assert payload["schema"] == MORPH_SCHEMA
        assert payload["sha256"] == _canonical_sha256(payload)
        assert len(payload["sha256"]) == 64
        vlm = payload["aero"]["vlm"]
        assert vlm["CL"] == pytest.approx(CL_TARGET, abs=0.02)
        assert vlm["panels"] == 5 * 6 * 4  # kanat(2) + yatay(2) + dikey(1) × 6 × 4
        assert payload["provenance"]["deterministic"] is True
        assert payload["streamlines"] == []
        # JSON güvenli: NaN/Inf yok.
        json.dumps(payload, allow_nan=False)
    assert p0["mesh"]["counts"] == p1["mesh"]["counts"]
    assert p0["mesh"]["regions"] == p1["mesh"]["regions"]
    # ΔCp: taşıyıcı yüzeylerde sıfır dışı, gövde/kanopi/lülede tam sıfır.
    for payload in (p0, p1):
        cp = payload["mesh"]["cp"]
        regions = payload["mesh"]["regions"]
        lift = [c for c, reg in zip(cp, regions) if reg in LIFTING_GROUPS]
        solid = [c for c, reg in zip(cp, regions) if reg not in LIFTING_GROUPS]
        assert any(c != 0.0 for c in lift)
        assert all(c == 0.0 for c in solid)
        assert max(abs(c) for c in lift) < 5.0

    # Gen 0 = taban genler; gen 1 bir tur attı: L/D arttı, taper/burulma güncellendi.
    assert p0["genes"]["airfoil"]["name"] == "NACA 0012"
    assert p0["genes"]["taper"] == pytest.approx(1.0)
    assert p0["optimization"]["airfoil_rounds"][0]["evaluations"] == 1
    assert p1["genes"]["airfoil"]["t"] < 0.12 or p1["genes"]["airfoil"]["m"] > 0.0
    assert (
        p1["aero"]["airfoil"]["L_over_D"]
        > p0["aero"]["airfoil"]["L_over_D"] + 5.0
    )
    assert p1["genes"]["taper"] < p0["genes"]["taper"]
    assert p1["genes"]["tip_twist_deg"] < 0.0
    assert len(p1["optimization"]["airfoil_rounds"]) == 2
    assert len(p1["optimization"]["planform_rounds"]) == 2
    assert p1["optimization"]["airfoil_rounds"][-1]["evaluations"] >= 2
    # Dikdörtgen geniş kanat (gen1: 14 m) CDi'si gen0'dan düşük olmalı (AR 3.56 → 6.6).
    assert p1["aero"]["vlm"]["CDi"] < p0["aero"]["vlm"]["CDi"]

    index = write_morphology_series(
        specs[:1],
        tmp_path / "morph",
        spanwise=6,
        chordwise=4,
        airfoil_maxiter=2,
        planform_maxiter=1,
        with_streamlines=False,
    )
    assert (tmp_path / "morph" / "morph_g000.json").is_file()
    assert (tmp_path / "morph" / "morph_index.json").is_file()
    loaded = json.loads((tmp_path / "morph" / "morph_g000.json").read_text(encoding="utf-8"))
    assert loaded["sha256"] == index["generations"][0]["sha256"]
    assert index["files"] == {"0": "morph_g000.json"}
