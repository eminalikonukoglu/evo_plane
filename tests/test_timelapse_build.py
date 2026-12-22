"""Timelapse yer tutucu saptama birim testleri (A10 QA & Entegrasyon — W4 §2f).

``timelapse/build.py`` rozet matrisinin birim katmanı sussuz biçimde
sınanır (timelapse/README rozet matrisinin kod karşılığı; A9 modülü
DEĞİŞTİRİLMEZ — yalnız okunur):

* ``_mesh_is_placeholder``: (1) gerçek exporter çıktısı (28 nokta + 38
  kesim, ``airframe.mesh_export`` imzalı) rozetsizdir; (2) ``run0``'ın eski
  4-düğümlük ``nodes``-only stub'ı ``_MESH_MIN_GEOMETRY`` (12) eşiğinin
  altında kaldığı için rozetlidir; (3) eşik sınırı (11 = yer tutucu,
  12 = gerçek) birebir pelenir; (4) açık ``source`` imzası her koşulda
  rozetlendirir (geriye-uyum).
* ``_mmd_is_placeholder``: gerçek PX4 yapı zinciri (≥5 Mermaid bağı) rozetsiz;
  açık imza ve eşiğin altındaki dejenere metin rozetlidir.

Kanıt bağlantısı: 28/38 gerçek üretim değerleri
``tests/data/proof/a2_mesh_evidence_summary.json`` özetinden gelir (A2
koşum kanıtı; ham log dışarıda).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from timelapse.build import (
    _GRAPH_MIN_EDGES,
    _MESH_MIN_GEOMETRY,
    _mesh_is_placeholder,
    _mmd_is_placeholder,
)

#: Gerçek A2 exporter çıktısının imza değerleri (a2_mesh_evidence özeti:
#: node_count=28, edge_count=38 — rozet matrisindeki "gerçek" hücresi).
REAL_NODES: int = 28
REAL_EDGES: int = 38


def _mesh(nodes: int, edges: int, source: str = "airframe.mesh_export") -> dict[str, Any]:
    """Verilen geometri boyutlarında sahte mesh sözleşme sözlüğü üretir."""
    return {
        "source": source,
        "points": [{"x": index, "y": index} for index in range(nodes)],
        "segments": [
            {"a": index % max(nodes, 1), "b": (index + 1) % max(nodes, 1)}
            for index in range(edges)
        ],
    }


def test_real_mesh_28_nodes_38_edges_is_not_placeholder() -> None:
    """28/38 gerçek exporter çıktısı rozetsizdir (rozet matrisi 'gerçek')."""
    assert _mesh_is_placeholder(_mesh(REAL_NODES, REAL_EDGES)) is False


def test_nodes_only_stub_below_threshold_is_placeholder() -> None:
    """run0'ın eski 4-düğümlük nodes-only stub'ı yer tutucu sayılır."""
    stub = _mesh(4, 0, source="orchestrator.run0 yer tutucu")
    assert _mesh_is_placeholder(stub) is True
    # Açık imza olmasa bile 4 < 12 eşiği rozetlendirir (dürüstlük düzeltmesi).
    anonymous = {"nodes": [{"id": index} for index in range(4)], "source": "x"}
    assert _mesh_is_placeholder(anonymous) is True


def test_mesh_geometry_threshold_boundary_is_exact() -> None:
    """Eşik birebirdir: 11 girdi → yer tutucu, 12 girdi → gerçek."""
    assert _MESH_MIN_GEOMETRY == 12
    assert _mesh_is_placeholder(_mesh(11, 0)) is True
    assert _mesh_is_placeholder(_mesh(11, 1)) is False  # 11 + 1 = 12 → gerçek
    assert _mesh_is_placeholder(_mesh(0, 11)) is True
    assert _mesh_is_placeholder(_mesh(0, 12)) is False
    # nodes/segments sözcükleri de kabul edilir (geriye-uyum anahtar adları).
    legacy = {"nodes": [{}] * 10, "segments": [{}] * 2}
    assert _mesh_is_placeholder(legacy) is False


def test_mesh_explicit_source_marker_always_badges() -> None:
    """Açık 'yer tutucu'/'placeholder' imzası, geometri fazla olsa da rozetler."""
    big_but_marked = _mesh(REAL_NODES, REAL_EDGES, source="yer tutucu (stub)")
    assert _mesh_is_placeholder(big_but_marked) is True
    english = _mesh(REAL_NODES, REAL_EDGES, source="Placeholder Exporter")
    assert _mesh_is_placeholder(english) is True
    assert _mesh_is_placeholder({}) is True  # boş sözleşme = geometri yok


def test_real_mmd_with_min_edges_or_more_is_not_placeholder() -> None:
    """Gerçek PX4 yapı zinciri (≥5 bağ) rozetsizdir; eşik sayısı pinlenir."""
    assert _GRAPH_MIN_EDGES == 5
    real_chain = (
        "flowchart LR\n"
        "RC --> MUX\n"
        "MUX --> roll_pid\n"
        "roll_pid --> mixer\n"
        "mixer --> actuators\n"
        "GAINS --> roll_pid"
    )
    assert real_chain.count("-->") == 5
    assert _mmd_is_placeholder(real_chain) is False


def test_mmd_explicit_marker_and_degenerate_text_badged() -> None:
    """Açık imza her koşulda rozetler; <5 bağlı dejenere metin rozetlidir."""
    assert _mmd_is_placeholder("") is True
    assert _mmd_is_placeholder("A --> B") is True  # 1 bağ < 5 → çizilemez
    assert _mmd_is_placeholder("yer tutucu graf") is True
    marked = "\n".join([f"N{index} --> N{index + 1}" for index in range(6)])
    assert marked.count("-->") == 6 >= _GRAPH_MIN_EDGES
    assert _mmd_is_placeholder(marked + " (yer tutucu)") is True


def test_epoch_wall_times_loaded_from_chain_root(tmp_path: Path) -> None:
    """Zincir kökündeki ``epoch_times.json`` → nesil süresi haritası (oynatıcı etiketi)."""
    import json

    from timelapse.build import _load_epoch_wall_times

    chain = tmp_path / "chain"
    run_dir = chain / "artifacts" / "gen0_run"
    run_dir.mkdir(parents=True)
    (chain / "epoch_times.json").write_text(
        json.dumps(
            {
                "n_planned": 2,
                "epochs": [
                    {"generation": 0, "wall_s": 86.8},
                    {"generation": 1, "wall_s": 71.25},
                ],
            }
        ),
        encoding="utf-8",
    )
    assert _load_epoch_wall_times(run_dir) == {0: 86.8, 1: 71.25}
    # Bozuk/eksik kayıt oynatıcıyı düşürmez
    assert _load_epoch_wall_times(tmp_path / "yalniz") == {}


def test_epoch_wall_times_fallback_to_report_file(tmp_path: Path) -> None:
    """``run_generations_report.json`` (epoch_times/generations) yedeği okunur."""
    import json

    from timelapse.build import _load_epoch_wall_times

    chain = tmp_path / "chain2"
    run_dir = chain / "artifacts" / "gen1_run"
    run_dir.mkdir(parents=True)
    (chain / "run_generations_report.json").write_text(
        json.dumps(
            {
                "epoch_times": [{"generation": 1, "wall_s": 64.0}],
                "generations": [{"generation": 0, "wall_s": 70.0}],
            }
        ),
        encoding="utf-8",
    )
    assert _load_epoch_wall_times(run_dir) == {1: 64.0}


def test_player_js_shows_epoch_duration_when_present() -> None:
    """Oynatıcı JS'i ``wall_s`` varsa nesil etiketine süre ekler."""
    from timelapse.build import APP_JS

    assert "wall_s" in APP_JS
    assert "sn" in APP_JS and "süre" in APP_JS


def test_render_embeds_wall_s_into_evo_data(tmp_path: Path) -> None:
    """``wall_s`` payload'dan gömülü ``evo-data`` JSON'una aktarılır (süre etiketi)."""
    import json
    import re

    from timelapse.build import PlayerBuilder

    payload = {
        "generation": 3,
        "metrics": {"generation": 3, "full_success_rate": 0.9, "max_g_p99": 3.2},
        "mesh": {"points": [], "edges": []},
        "flight_rows": [],
        "mmd": "",
        "mode": "real",
        "real": None,
        "mesh_placeholder": True,
        "graph_placeholder": True,
        "wall_s": 42.25,
    }
    builder = PlayerBuilder()
    out = builder._render_and_write([payload], tmp_path / "out", "test")
    html = out.read_text(encoding="utf-8")
    match = re.search(
        r'<script id="evo-data" type="application/json">(.*?)</script>', html, re.DOTALL
    )
    assert match is not None
    data = json.loads(match.group(1))
    assert data[0]["wall_s"] == 42.25

    # wall_s yoksa alan eklenmez (eski davranış)
    payload.pop("wall_s")
    out2 = builder._render_and_write([payload], tmp_path / "out2", "test")
    html2 = out2.read_text(encoding="utf-8")
    match2 = re.search(
        r'<script id="evo-data" type="application/json">(.*?)</script>', html2, re.DOTALL
    )
    assert match2 is not None
    assert "wall_s" not in json.loads(match2.group(1))[0]
