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

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from timelapse import build as timelapse_build
from timelapse.build import (
    _GRAPH_MIN_EDGES,
    _MESH_MIN_GEOMETRY,
    _demo_flight_rows,
    _demo_mesh,
    _demo_metrics,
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


# ------------------------ W10 ölçek: akışlı okuma + --from-chain + --step

_MMD_OK = (
    "flowchart LR\n  RC --> MUX\n  MUX --> pid\n  pid --> mixer\n"
    "  mixer --> act\n  GAINS --> pid\n"
)
_STAMP_RE = re.compile(r"Üretim: \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC")


def _without_stamp(html: str) -> str:
    """Üretim damgasını sabitler (iki komutun çıktısı damga dışında bayt-eşit)."""
    return _STAMP_RE.sub("Üretim: <STAMP> UTC", html)


def _evo_data(html: str) -> list[dict[str, Any]]:
    match = re.search(
        r'<script id="evo-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))


def _script_json(html: str, sid: str) -> Any:
    match = re.search(
        rf'<script id="{sid}" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))


def _champion_data(html: str) -> dict[str, Any] | None:
    return _script_json(html, "evo-champion")


def _flight_rows_text(n: int, *, alt_scale: float = 1000.0) -> str:
    rows: list[str] = []
    for i in range(n):
        x = i / max(n - 1, 1)
        rows.append(
            json.dumps(
                {
                    "t_s": round(i * 0.01, 2),
                    "alt_ft": round(alt_scale * (1.0 - x), 2),
                    "cross_m": round(4.0 * x, 3),
                    "nz": 1.0,
                }
            )
        )
    return "\n".join(rows) + "\n"


def _write_package(
    run_dir: Path,
    gen: int,
    *,
    flight_text: str | None = None,
    mesh: dict[str, Any] | None = None,
) -> Path:
    """Geçerli manifestli (birleşik SHA-256) tek nesillik koşum kökü yazar."""
    gen_dir = run_dir / f"gen_{gen:03d}"
    gen_dir.mkdir(parents=True, exist_ok=True)
    texts = {
        "aircraft_mesh.json": json.dumps(
            mesh if mesh is not None else _demo_mesh(gen % 3), ensure_ascii=False
        ),
        "autopilot_graph.mmd": _MMD_OK,
        "champion_flight.jsonl": (
            flight_text if flight_text is not None else _flight_rows_text(12)
        ),
        "metrics.json": json.dumps(
            {
                "generation": gen,
                "full_success_rate": 0.8,
                "partial_success_rate": 0.1,
                "crash_rate": 0.05,
                "max_g_p99": 3.1,
                "tailstrike_rate": 0.0,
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
    for path in sorted(paths, key=lambda item: item.name):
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
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return run_dir


def _write_chain(
    chain: Path,
    gens: list[int],
    *,
    champion_gen: int | None = None,
    promoted: tuple[int, ...] = (),
    flight_rows: int = 12,
) -> Path:
    """Sentetik zincir: ``artifacts/genN_run`` + kökte rapor ve süre kaydı."""
    for gen in gens:
        _write_package(
            chain / "artifacts" / f"gen{gen}_run",
            gen,
            flight_text=_flight_rows_text(flight_rows, alt_scale=500.0 + gen),
        )
    champ = champion_gen if champion_gen is not None else gens[0]
    report_gens: list[dict[str, Any]] = []
    for gen in gens:
        entry: dict[str, Any] = {
            "generation": gen,
            "status": "ok",
            "mode": "base" if gen == 0 else "evolve",
            "count": 20,
            "success_rate": 0.8,
            "score": round(0.5 + 0.001 * gen, 5),
            "wall_s": 40.0 + gen,
            "snapshot_dir": (
                f"artifacts/chain/artifacts/gen{gen}_run/gen_{gen:03d}"
            ),
        }
        if gen in promoted:
            entry["promotion"] = {
                "decision": "promoted",
                "margin": 0.05,
                "champion_generation": gen,
            }
        elif gen != 0:
            entry["promotion"] = {
                "decision": "held",
                "margin": -0.05,
                "champion_generation": champ,
            }
        report_gens.append(entry)
    report = {
        "n_planned": len(gens),
        "count": len(gens),
        "generations": report_gens,
        "champion": {
            "generation": champ,
            "score": round(0.5 + 0.001 * champ, 5),
            "snapshot_dir": (
                f"artifacts/chain/artifacts/gen{champ}_run/gen_{champ:03d}"
            ),
        },
        "epoch_times": [{"generation": g, "wall_s": 40.0 + g} for g in gens],
    }
    (chain / "run_generations_report.json").write_text(
        json.dumps(report, ensure_ascii=False), encoding="utf-8"
    )
    (chain / "epoch_times.json").write_text(
        json.dumps(
            {
                "n_planned": len(gens),
                "completed_epochs": len(gens),
                "total_wall_s": sum(40.0 + g for g in gens),
                "epochs": [{"generation": g, "wall_s": 40.0 + g} for g in gens],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return chain


# ------------------------------------------------- akışlı jsonl eşdeğerliği


@pytest.mark.parametrize("n_rows", [3, 50, 599, 600, 601, 1200, 1500])
def test_stream_real_series_matches_legacy_point_for_point(
    tmp_path: Path, n_rows: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """Akışlı seyreltme eski tam okumayla birebir aynı seriyi/sayımı verir."""
    path = tmp_path / "champion_flight.jsonl"
    text = _flight_rows_text(n_rows)
    lines = text.splitlines()
    # Gerçek dosyalardaki gibi boş satır + sözlük olmayan geçerli JSON +
    # bozuk (sözlük adayı olmayan) satır karışımı ekle.
    lines.insert(min(1, len(lines)), "")
    lines.insert(min(len(lines), 5), "   ")
    lines.insert(min(len(lines), 7), "[1, 2, 3]")
    lines.insert(min(len(lines), 9), "bozuk satir")
    path.write_text("\r\n".join("  " + ln if ln else ln for ln in lines), encoding="utf-8")
    legacy_rows = timelapse_build._read_jsonl_rows(path)
    legacy_err = capsys.readouterr().err
    legacy_real = timelapse_build._extract_real_series(legacy_rows)
    stream_real, stream_count = timelapse_build._stream_real_series(path)
    stream_err = capsys.readouterr().err
    assert stream_count == len(legacy_rows) == n_rows
    assert stream_real == legacy_real
    assert stream_err == legacy_err  # bozuk satır uyarısı birebir aynı
    assert stream_real is not None
    assert stream_real["meta"]["raw_rows"] == n_rows
    assert len(stream_real["points"]) <= 601
    assert stream_real["points"][0] == legacy_real["points"][0]
    assert stream_real["points"][-1] == legacy_real["points"][-1]


def test_stream_real_series_parses_only_probe_and_picked_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1500 satırın tamamı değil, ilk 50 sonda + stride satırları parse edilir."""
    path = tmp_path / "champion_flight.jsonl"
    path.write_text(_flight_rows_text(1500), encoding="utf-8")
    calls = {"n": 0}
    real_loads = json.loads

    def counting_loads(text: str, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        return real_loads(text, *args, **kwargs)

    monkeypatch.setattr(timelapse_build.json, "loads", counting_loads)
    real, count = timelapse_build._stream_real_series(path)
    monkeypatch.undo()
    assert count == 1500 and real is not None
    assert real["meta"]["stride"] == 3  # ceil(1500 / 600)
    assert len(real["points"]) == 501  # 0,3,...,1497 + son satır 1499
    # 50 sonda + 500 seçilen + son satır (sonda içindekiler tekrar sayılmaz).
    assert calls["n"] <= 50 + 502
    assert calls["n"] < 700  # 1500 satırın tamamı parse edilmedi
    legacy = timelapse_build._extract_real_series(
        timelapse_build._read_jsonl_rows(path)
    )
    assert real == legacy


@pytest.mark.parametrize(
    ("n_rows", "corrupt_index"),
    [
        (40, 7),     # ilk 50 aday içinde bozuk {...} → 1. geçişte yakalanır
        (700, 100),  # stride 2; 100 seçilen indekstir → 2. geçişte yakalanır
    ],
)
def test_stream_real_series_falls_back_on_corrupt_object_lines(
    tmp_path: Path,
    n_rows: int,
    corrupt_index: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Bozuk ``{...}`` satırı eski tam okuma yoluna düşürür; sonuç birebir."""
    path = tmp_path / "champion_flight.jsonl"
    lines = _flight_rows_text(n_rows).splitlines()
    lines.insert(corrupt_index, '{"t_s": bozuk}')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    legacy_rows = timelapse_build._read_jsonl_rows(path)
    legacy_real = timelapse_build._extract_real_series(legacy_rows)
    legacy_err = capsys.readouterr().err
    stream_real, stream_count = timelapse_build._stream_real_series(path)
    stream_err = capsys.readouterr().err
    assert stream_count == len(legacy_rows) == n_rows
    assert stream_real == legacy_real
    assert stream_err == legacy_err
    assert "bozuk, atlandı" in stream_err  # uyarı ne kayboldu ne çiftlendi


def test_stream_real_series_empty_and_schema_less_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Boş dosya / yalnız sözlük-dışı / alan tanınmayan dosya eskiyle aynı."""
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert timelapse_build._stream_real_series(empty) == (None, 0)

    odd = tmp_path / "odd.jsonl"
    odd.write_text('[1, 2]\n"metin"\nbozuk\n', encoding="utf-8")
    assert timelapse_build._read_jsonl_rows(odd) == []
    assert timelapse_build._stream_real_series(odd) == (None, 0)

    schema_less = tmp_path / "schema_less.jsonl"
    schema_less.write_text(
        "\n".join(json.dumps({"foo": index}) for index in range(4)) + "\n",
        encoding="utf-8",
    )
    legacy_rows = timelapse_build._read_jsonl_rows(schema_less)
    assert timelapse_build._extract_real_series(legacy_rows) is None
    assert timelapse_build._stream_real_series(schema_less) == (None, 4)


def test_collect_from_run_streams_and_keeps_integrity_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """collect_from_run akışlı seriyi kullanır; varsayılan SHA denetler, --fast atlar."""
    run_dir = _write_package(
        tmp_path / "gen0_run", 0, flight_text=_flight_rows_text(1300)
    )
    payloads = timelapse_build.PlayerBuilder().collect_from_run(run_dir)
    assert len(payloads) == 1
    flight_path = run_dir / "gen_000" / "champion_flight.jsonl"
    expected = timelapse_build._extract_real_series(
        timelapse_build._read_jsonl_rows(flight_path)
    )
    assert payloads[0]["real"] == expected
    assert payloads[0]["real"]["meta"]["raw_rows"] == 1300
    assert payloads[0]["real"]["meta"]["stride"] == 3
    assert payloads[0]["flight_source"] == "jsonl"

    # Paketi boz (manifest sha tutmaz): varsayılan atlar, verify_integrity=False alır.
    with flight_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"t_s": 99.0, "alt_ft": 0.0, "cross_m": 0.0}) + "\n")
    assert timelapse_build.PlayerBuilder().collect_from_run(run_dir) == []
    assert "SHA-256 bütünlüğü bozuk" in capsys.readouterr().err
    fast = timelapse_build.PlayerBuilder(verify_integrity=False)
    fast_payloads = fast.collect_from_run(run_dir)
    assert len(fast_payloads) == 1
    assert fast_payloads[0]["real"]["meta"]["raw_rows"] == 1301


# ---------------------------------------------- --from-chain / --step / bayraklar


def test_discover_chain_runs_numeric_order_and_filters(tmp_path: Path) -> None:
    """gen2_run < gen10_run (sayısal); artifacts dışı/desen dışı dizinler alınmaz."""
    chain = _write_chain(tmp_path / "chain", [0, 1, 2, 10])
    artifacts = chain / "artifacts"
    (artifacts / "incumbent_eval" / "gen9_run").mkdir(parents=True)
    (artifacts / "genX_run").mkdir()
    (artifacts / "notes.txt").write_text("x", encoding="utf-8")
    runs = timelapse_build._discover_chain_runs(chain)
    assert [run.name for run in runs] == [
        "gen0_run", "gen1_run", "gen2_run", "gen10_run",
    ]
    with pytest.raises(FileNotFoundError):
        timelapse_build._discover_chain_runs(tmp_path / "yok")


def test_cli_from_chain_matches_from_run_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from-chain çıktısı --from-run ×N ile damga dışında bayt-eşittir."""
    chain = _write_chain(tmp_path / "chain", [0, 1, 2, 10], champion_gen=2)
    runs = [chain / "artifacts" / f"gen{gen}_run" for gen in (0, 1, 2, 10)]
    out_from_run = tmp_path / "out_from_run"
    out_chain = tmp_path / "out_chain"
    args_from_run: list[str] = []
    for run in runs:
        args_from_run += ["--from-run", str(run)]
    assert timelapse_build.main(args_from_run + ["--out", str(out_from_run)]) == 0
    capsys.readouterr()
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--out", str(out_chain)]
        )
        == 0
    )
    chain_stdout = capsys.readouterr().out
    html_a = (out_from_run / "index.html").read_text(encoding="utf-8")
    html_b = (out_chain / "index.html").read_text(encoding="utf-8")
    assert _without_stamp(html_a) == _without_stamp(html_b)
    data = _evo_data(html_b)
    assert [entry["generation"] for entry in data] == [0, 1, 2, 10]  # sayısal sıra
    assert [entry["wall_s"] for entry in data] == [40.0, 41.0, 42.0, 50.0]  # kökten
    champ = _champion_data(html_b)
    assert champ is not None and champ["generation"] == 2
    assert 'data-champion-gen="2"' in html_b
    # 4 nesilde otomatik compact eşiği (60) altında: satır içi biçim korunur.
    assert _script_json(html_b, "evo-surfs") == {}
    assert all("surf" in entry and "surf_ref" not in entry for entry in data)
    assert "ZİNCİR" in chain_stdout and "üretildi" in chain_stdout


def test_cli_from_chain_step_keeps_every_nth_and_anchors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--step N: her N. nesil + ilk + son + şampiyon (3) kalır."""
    chain = _write_chain(
        tmp_path / "chain", list(range(12)), champion_gen=3, promoted=(3,)
    )
    out = tmp_path / "out_step4"
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--step", "4", "--out", str(out)]
        )
        == 0
    )
    stdout = capsys.readouterr().out
    assert "--step 4: 12 koşumdan 5 nesil seçildi" in stdout
    assert "şampiyon Gen 3" in stdout
    html = (out / "index.html").read_text(encoding="utf-8")
    data = _evo_data(html)
    assert [entry["generation"] for entry in data] == [0, 3, 4, 8, 11]
    champ = _champion_data(html)
    assert champ is not None and champ["generation"] == 3
    assert all(entry["wall_s"] == 40.0 + entry["generation"] for entry in data)

    out3 = tmp_path / "out_step3"
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--step", "3", "--out", str(out3)]
        )
        == 0
    )
    data3 = _evo_data((out3 / "index.html").read_text(encoding="utf-8"))
    assert [entry["generation"] for entry in data3] == [0, 3, 6, 9, 11]

    out99 = tmp_path / "out_step99"
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--step", "99", "--out", str(out99)]
        )
        == 0
    )
    data99 = _evo_data((out99 / "index.html").read_text(encoding="utf-8"))
    assert [entry["generation"] for entry in data99] == [0, 3, 11]  # ilk+şampiyon+son

    out1 = tmp_path / "out_step1"
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--step", "1", "--out", str(out1)]
        )
        == 0
    )
    data1 = _evo_data((out1 / "index.html").read_text(encoding="utf-8"))
    assert [entry["generation"] for entry in data1] == list(range(12))


def test_cli_from_chain_errors_return_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Eksik/boş zincir, geçersiz --step / --max-full-gens ve çakışma → kod 2."""
    out = tmp_path / "out"
    assert (
        timelapse_build.main(
            ["--from-chain", str(tmp_path / "yok"), "--out", str(out)]
        )
        == 2
    )
    assert "HATA" in capsys.readouterr().err
    empty = tmp_path / "empty_chain"
    empty.mkdir()
    assert (
        timelapse_build.main(["--from-chain", str(empty), "--out", str(out)]) == 2
    )
    assert "gen*_run" in capsys.readouterr().err
    chain = _write_chain(tmp_path / "chain", [0, 1])
    assert (
        timelapse_build.main(
            ["--from-chain", str(chain), "--step", "0", "--out", str(out)]
        )
        == 2
    )
    assert "--step" in capsys.readouterr().err
    assert (
        timelapse_build.main(
            [
                "--from-chain", str(chain),
                "--max-full-gens", "0",
                "--out", str(out),
            ]
        )
        == 2
    )
    assert "--max-full-gens" in capsys.readouterr().err
    assert (
        timelapse_build.main(
            [
                "--from-chain", str(chain),
                "--from-run", str(chain / "artifacts" / "gen0_run"),
                "--out", str(out),
            ]
        )
        == 2
    )
    assert "birlikte verilemez" in capsys.readouterr().err
    assert not (out / "index.html").exists()


def test_cli_from_run_keeps_behaviour_and_warns_for_chain_flags(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--from-run davranışı aynen; zincire özgü bayraklar uyarıyla yok sayılır."""
    chain = _write_chain(tmp_path / "chain", [0, 1])
    run0 = chain / "artifacts" / "gen0_run"
    out = tmp_path / "out"
    assert (
        timelapse_build.main(
            ["--from-run", str(run0), "--step", "5", "--out", str(out)]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "yalnız --from-chain" in captured.err
    assert "üretildi" in captured.out
    data = _evo_data((out / "index.html").read_text(encoding="utf-8"))
    assert [entry["generation"] for entry in data] == [0]
    assert "surf" in data[0]  # compact uygulanmadı, eski davranış


def test_cli_from_chain_max_full_gens_and_fast(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--max-full-gens: çapalar+her k. nesil tam, diğerleri hafif; --fast bilgisi."""
    chain = _write_chain(
        tmp_path / "chain",
        list(range(6)),
        champion_gen=2,
        promoted=(2,),
        flight_rows=700,
    )
    out = tmp_path / "out"
    assert (
        timelapse_build.main(
            [
                "--from-chain", str(chain),
                "--max-full-gens", "2",
                "--fast",
                "--out", str(out),
            ]
        )
        == 0
    )
    stdout = capsys.readouterr().out
    assert "max-full-gens=2" in stdout and "fast" in stdout
    html = (out / "index.html").read_text(encoding="utf-8")
    data = _evo_data(html)
    surfs = _script_json(html, "evo-surfs")
    flights = _script_json(html, "evo-flights")
    assert len(data) == 6
    assert all("surf" not in entry and entry["surf_ref"] in surfs for entry in data)
    assert all("flight" not in entry and entry["flight_ref"] in flights for entry in data)
    assert len(surfs) == 3  # _demo_mesh(gen % 3) → 3 benzersiz yüzey
    # n=6, K=2 → k=ceil(6/2)=3 → {0,3} + çapalar {0,5,şampiyon 2, promoted 2}
    # tam = {0,2,3,5}; hafif = {1,4}
    light_gens = [
        entry["generation"]
        for entry in data
        if isinstance(entry.get("real"), dict)
        and entry["real"].get("meta", {}).get("light") is True
    ]
    assert light_gens == [1, 4]
    for entry in data:
        real = entry["real"]
        if entry["generation"] in light_gens:
            assert set(entry["mesh"]) <= {"points", "edges", "meta", "morph_genes"}
            assert "generation" not in entry["mesh"]  # hafif özet (tam mesh değil)
            assert len(real["points"]) <= 48
            # 700 satır → özgün stride 2 → 351 nokta; hafifte k=ceil(351/48)=8
            # → etkin stride 2×8=16, ~45 nokta (ilk/son korunur).
            assert real["meta"]["stride"] == 16
            assert len(real["points"]) == 45
            assert real["meta"]["raw_rows"] == 700
        else:
            assert "generation" in entry["mesh"]  # tam mesh aynen korunur
            assert len(real["points"]) == 351  # 700 satır, stride 2 (+son satır)
            assert "light" not in real["meta"]


def test_build_from_runs_uses_chain_root_label_for_large_chains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """60+ koşumda üst bilgi etiketi kök özeti (500 dizin yolu değil)."""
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
    monkeypatch.setattr(
        timelapse_build.PlayerBuilder,
        "collect_from_runs",
        lambda self, run_dirs, chain_root=None: list(payloads),
    )
    runs = [tmp_path / f"gen{gen}_run" for gen in range(61)]
    chain_root = tmp_path / "buyuk_chain"
    out = tmp_path / "out"
    target, _ = timelapse_build.PlayerBuilder().build_from_runs(
        runs, out, chain_root=chain_root
    )
    html = target.read_text(encoding="utf-8")
    assert "61 nesil · zincir" in html
    assert "nesil birleşik" not in html
    assert str(runs[30]) not in html  # koşum yolları üst bilgiye dizilmez
    assert len(_evo_data(html)) == 61
    # 61 > 60: compact örtük açıldı.
    assert all("surf_ref" in entry and "surf" not in entry for entry in _evo_data(html))
