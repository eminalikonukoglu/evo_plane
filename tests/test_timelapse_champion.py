"""Timelapse şampiyon bölümü + hız seçici + 8 panel (4×2 grid) testleri.

W10 kullanıcı istekleri:

* Sayfanın en altında "🏆 ŞAMPİYON" bölümü: şampiyon nesil, skor, tam başarı,
  max G p99 / sağlam G, tanım özeti, otopilot değişimi, tabana kıyas ve
  şampiyonun 3B uçağı (panel 1 renderer'ının ikinci canvas'ta yeniden
  kullanımı). Şampiyon verisi ``run_generations_report.json`` + koşum kökü yan
  dosyalarından (``aircraft_def`` / ``autopilot_def`` / ``evolution_diff`` /
  ``flight_summaries``) türetilir; rapor yoksa en iyi skorlu nesne
  "Şampiyon (tahmini)" olarak işaretlenir, ölçülebilir metrik de yoksa bölüm
  gizlenir (asla çökme).
* Oynatma hızı seçici (0.5× / 1× / 2× / 4×): ana oynatma (1×: 1,2 sn/nesil) ve
  3B morf oynatması (1×: 0,6 sn/nesil) seçilen hızla ölçeklenir, seçim
  ``localStorage``'da hatırlanır, tek nesilde gizlenir/pasifleşir.
* Ana ızgara 4 sütun × 2 satır = 8 panel; 5-8. paneller gerçek veriyle dolu
  (genom, kazançlar, seçim/skor, nedenler & uçuş kalitesi).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from timelapse.build import (
    APP_JS,
    PlayerBuilder,
    _demo_flight_rows,
    _demo_mesh,
    _demo_metrics,
    _estimate_composite_score,
)
from timelapse.mesh3d import derive_surface

# ------------------------------------------------------------------ yardımcılar


def _evo_data(html: str) -> list[dict[str, Any]]:
    match = re.search(
        r'<script id="evo-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1).replace("<\\/", "</"))


def _champion_data(html: str) -> dict[str, Any] | None:
    match = re.search(
        r'<script id="evo-champion" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1).replace("<\\/", "</"))


def _flight_rows() -> str:
    return "\n".join(
        [
            json.dumps({"t_s": 0.0, "alt_ft": 100.0, "cross_m": 0.0}),
            json.dumps({"t_s": 1.0, "alt_ft": 90.0, "cross_m": 0.2}),
            json.dumps({"t_s": 2.0, "alt_ft": 70.0, "cross_m": 0.4}),
        ]
    ) + "\n"


_MMD = (
    "flowchart LR\n  RC --> MUX\n  MUX --> pid\n  pid --> mixer\n"
    "  mixer --> act\n  GAINS --> pid\n"
)

#: Sentetik zincir: nesil başına (success, partial, crash, g_p99, g_robust, score)
_GEN_METRICS: tuple[tuple[float, float, float, float, float], ...] = (
    (0.70, 0.20, 0.10, 3.20, None, 0.52),
    (0.85, 0.10, 0.05, 3.00, 2.80, 0.61),
    (0.60, 0.30, 0.10, 3.40, 3.10, 0.40),
)

_FLIGHT_SUMMARIES: tuple[dict[str, Any], ...] = (
    {"outcome": "full_success", "failure_reasons": []},
    {"outcome": "full_success", "failure_reasons": []},
    {"outcome": "full_success", "failure_reasons": []},
    {"outcome": "partial_success", "failure_reasons": ["no_touchdown_float"]},
    {"outcome": "failure", "failure_reasons": ["crash", "hard_landing"]},
)


def _aircraft_def(gen: int) -> dict[str, Any]:
    """Nesil başına gövde tanımı (genom paneli + şampiyon tanım özeti)."""
    table = {
        0: {
            "wingspan_m": 10.0, "wing_area_m2": 28.0, "taper": 1.0,
            "tip_twist_deg": 0.0, "camber": 0.0, "camber_pos": 0.4,
            "thickness": 0.12,
        },
        1: {
            "wingspan_m": 14.0, "wing_area_m2": 29.5, "taper": 0.9,
            "tip_twist_deg": -1.2, "camber": 0.01, "camber_pos": 0.4,
            "thickness": 0.12,
        },
        2: {
            "wingspan_m": 12.0, "wing_area_m2": 28.5, "taper": 0.95,
            "tip_twist_deg": -0.6, "camber": 0.0, "camber_pos": 0.4,
            "thickness": 0.14,
        },
    }[gen]
    return {
        "aircraft_id": f"jet_f16class_g{gen:03d}",
        "generation": gen,
        "geometry": {
            "wingspan_m": table["wingspan_m"],
            "wing_area_m2": table["wing_area_m2"],
            "sweep_deg": 40.0,
        },
        "morph_genes": {
            "taper": table["taper"],
            "tip_twist_deg": table["tip_twist_deg"],
            "camber": table["camber"],
            "camber_pos": table["camber_pos"],
            "thickness": table["thickness"],
        },
    }


def _autopilot_def(gen: int) -> dict[str, Any]:
    gains = {
        0: {"fw_throttle_kp": 0.4, "steer_kp": 0.2},
        1: {"fw_throttle_kp": 0.48, "steer_kp": 0.2, "fw_approach_speed_kt": 130.0},
        2: {"fw_throttle_kp": 0.42, "steer_kp": 0.2, "fw_approach_speed_kt": 150.0},
    }[gen]
    return {
        "name": f"gen{gen:03d}-evolved" if gen else "gen000-base",
        "generation": gen,
        "family": "px4_param",
        "source": "twin",
        "gains": gains,
        "structure": {
            "blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"]
            + (["flare_speed_law_guidance"] if gen == 1 else [])
        },
    }


def _evolution_diff(gen: int) -> dict[str, Any]:
    if gen == 0:
        return {"mode": "base", "actions": [], "gains_delta": {}, "blocks_added": []}
    if gen == 1:
        return {
            "mode": "evolve",
            "actions": [
                {
                    "target_param": "throttle_pid.kp",
                    "action_type": "autopilot_gain",
                    "direction": "increase",
                    "fate": "applied",
                    "weight": 1.0,
                    "owner": "a5-autopilot",
                    "detail": "gains.fw_throttle_kp: 0.4 → 0.48",
                },
                {
                    "target_param": "flare.speed_law_block",
                    "action_type": "autopilot_structure",
                    "direction": "increase",
                    "fate": "applied_gradient",
                    "detail": "structure.blocks += flare_speed_law_guidance",
                },
                {
                    "target_param": "yaw_pid.kp",
                    "action_type": "autopilot_gain",
                    "direction": "increase",
                    "fate": "skipped",
                    "detail": "kırpıldı",
                },
            ],
            "gains_delta": {"fw_throttle_kp": {"before": 0.4, "after": 0.48}},
            "blocks_added": ["flare_speed_law_guidance"],
            "airframe_changed_fields": ["geometry.wingspan_m"],
            "profile_changes": {
                "base": "FULL_MISSION",
                "changed_phases": [
                    {"phase": "YAKLASMA", "before_kt": 180.0, "after_kt": 176.0}
                ],
            },
        }
    return {
        "mode": "evolve",
        "actions": [
            {
                "target_param": "throttle_pid.kp",
                "fate": "applied",
                "detail": "gains.fw_throttle_kp: 0.48 → 0.42",
            }
        ],
        "gains_delta": {"fw_throttle_kp": {"before": 0.48, "after": 0.42}},
        "blocks_added": [],
    }


def _report() -> dict[str, Any]:
    generations: list[dict[str, Any]] = []
    for gen, (full, partial, crash, g99, grob, score) in enumerate(_GEN_METRICS):
        entry: dict[str, Any] = {
            "generation": gen,
            "status": "ok",
            "mode": "base" if gen == 0 else "evolve",
            "seed": 43 + gen,
            "count": 20,
            "success_rate": full,
            "partial_success_rate": partial,
            "crash_rate": crash,
            "max_g_p99": g99,
            "tailstrike_rate": 0.0,
            "score": score,
            "wall_s": 40.0 + 5.0 * gen,
            "snapshot_dir": f"chain/artifacts/gen{gen}_run/gen_{gen:03d}",
        }
        if grob is not None:
            entry["max_g_robust"] = grob
        if gen == 1:
            entry["paired_incumbent_score"] = 0.52
            entry["actions_total"] = 3
            entry["actions_applied"] = 2
            entry["actions_skipped"] = 1
            entry["promotion"] = {
                "decision": "promoted",
                "candidate_score": 0.61,
                "incumbent_score": 0.52,
                "margin": 0.09,
                "threshold": 0.0001,
                "champion_generation": 1,
                "note": "aday skoru 0.610000, şampiyon 0.520000 + eşik → şampiyon değişir",
            }
        if gen == 2:
            entry["paired_incumbent_score"] = 0.61
            entry["promotion"] = {
                "decision": "held",
                "candidate_score": 0.4,
                "incumbent_score": 0.61,
                "margin": -0.21,
                "threshold": 0.0001,
                "champion_generation": 1,
                "note": "aday skoru 0.400000, şampiyon 0.610000 + eşik → şampiyon korunur",
            }
        generations.append(entry)
    return {
        "n_planned": 3,
        "count": 20,
        "generations": generations,
        "champion": {
            "generation": 1,
            "score": 0.61,
            "snapshot_dir": "chain/artifacts/gen1_run/gen_001",
        },
        "epoch_times": [
            {"generation": g, "wall_s": 40.0 + 5.0 * g} for g in range(3)
        ],
    }


def _write_run_package(run_dir: Path, gen: int) -> None:
    """Tek nesillik geçerli paket + koşum kökü yan dosyaları (sidecar) yazar."""
    gen_dir = run_dir / f"gen_{gen:03d}"
    gen_dir.mkdir(parents=True, exist_ok=True)
    full, partial, crash, g99, _grob, _score = _GEN_METRICS[gen]
    texts = {
        "aircraft_mesh.json": json.dumps(_demo_mesh(gen), ensure_ascii=False),
        "autopilot_graph.mmd": _MMD,
        "champion_flight.jsonl": _flight_rows(),
        "metrics.json": json.dumps(
            {
                "generation": gen,
                "full_success_rate": full,
                "partial_success_rate": partial,
                "crash_rate": crash,
                "max_g_p99": g99,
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
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    # Koşum kökü yan dosyaları (5-8. paneller + şampiyon kartı).
    (run_dir / "aircraft_def.json").write_text(
        json.dumps(_aircraft_def(gen), ensure_ascii=False), encoding="utf-8"
    )
    (run_dir / "autopilot_def.json").write_text(
        json.dumps(_autopilot_def(gen), ensure_ascii=False), encoding="utf-8"
    )
    (run_dir / "evolution_diff.json").write_text(
        json.dumps(_evolution_diff(gen), ensure_ascii=False), encoding="utf-8"
    )
    (run_dir / "flight_summaries.json").write_text(
        json.dumps(list(_FLIGHT_SUMMARIES), ensure_ascii=False), encoding="utf-8"
    )


def _make_chain(root: Path, *, with_report: bool = True) -> tuple[Path, ...]:
    """3 nesillik sentetik zincir: ``root/chain/run_generations_report.json`` +
    ``root/chain/artifacts/genN_run`` kökleri."""
    chain = root / "chain"
    runs: list[Path] = []
    for gen in range(3):
        run_dir = chain / "artifacts" / f"gen{gen}_run"
        _write_run_package(run_dir, gen)
        runs.append(run_dir)
    if with_report:
        (chain / "run_generations_report.json").write_text(
            json.dumps(_report(), ensure_ascii=False), encoding="utf-8"
        )
    return tuple(runs)


# --------------------------------------------------- (a) şampiyon raporla


def test_build_from_runs_embeds_champion_and_renders_section(tmp_path: Path) -> None:
    """Rapor varken şampiyon (gen 1) doğru türetilir, HTML'e ve karta gömülür."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    out_dir = tmp_path / "preview"
    target, payloads = PlayerBuilder().build_from_runs([run0, run1, run2], out_dir)
    assert target == out_dir / "index.html"
    assert [p["generation"] for p in payloads] == [0, 1, 2]
    for payload in payloads:
        champ = payload["champion"]
        assert champ["generation"] == 1
        assert champ["score"] == pytest.approx(0.61)
        assert champ["estimated"] is False
        assert champ["source"] == "run_generations_report.json"

    html = target.read_text(encoding="utf-8")
    # Statik bölüm: sayfanın en altında, main/footer'dan sonra.
    assert html.index("</main>") < html.index('id="champion"')
    assert html.index("</footer>") < html.index('id="champion"')
    for needle in (
        "🏆 ŞAMPİYON",
        "Gen 1 — Şampiyon",
        "champion-canvas",
        "champion-mesh-info",
        "Tabana kıyas (Gen 0 → Gen 1)",
        "0,6100",
        "%85,0",
        "3,000 g",
        "2,800 g",
        "morph_genes",
        "fw_throttle_kp",
        "throttle_pid.kp",
        "eklenen blok: flare_speed_law_guidance",
    ):
        assert needle in html, needle
    assert 'data-champion-gen="1"' in html
    assert 'data-champion-estimated="0"' in html

    champ = _champion_data(html)
    assert champ is not None
    assert champ["generation"] == 1
    assert champ["score"] == pytest.approx(0.61)
    assert champ["estimated"] is False
    assert champ["promotion"]["decision"] == "promoted"
    assert champ["metrics"]["full_success_rate"] == pytest.approx(0.85)
    assert champ["metrics"]["max_g_p99"] == pytest.approx(3.0)
    assert champ["metrics"]["max_g_robust"] == pytest.approx(2.8)
    assert champ["metrics"]["count"] == 20
    assert champ["definition"]["wing_span_m"] == pytest.approx(14.0)
    assert champ["definition"]["taper"] == pytest.approx(0.9)
    assert champ["definition"]["camber"] == pytest.approx(0.01)
    assert champ["autopilot"]["gains"]["fw_throttle_kp"] == pytest.approx(0.48)
    assert "flare_speed_law_guidance" in champ["autopilot"]["blocks"]
    assert len(champ["diff"]["actions"]) == 3
    assert champ["diff"]["gains_delta"]["fw_throttle_kp"] == {
        "before": pytest.approx(0.4),
        "after": pytest.approx(0.48),
    }
    assert champ["baseline"]["generation"] == 0
    assert champ["baseline"]["score"] == pytest.approx(0.52)
    assert champ["baseline"]["score_estimated"] is False
    assert champ["baseline"]["full_success_rate"] == pytest.approx(0.70)
    assert champ["baseline"]["wing_span_m"] == pytest.approx(10.0)
    # Şampiyon nesli evo-data'da olduğu için surf ikinci kez gömülmez.
    assert "surf" not in champ


# --------------------------------------------------- (b) rapor yok / fallback


def test_champion_estimated_without_report_and_no_crash(tmp_path: Path) -> None:
    """Rapor yoksa en iyi skorlu nesne "Şampiyon (tahmini)" olur; çökme yok."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=False)
    out_dir = tmp_path / "preview"
    target, payloads = PlayerBuilder().build_from_runs([run0, run1, run2], out_dir)
    # Metriklerden bileşik skor: gen 1 en iyi (full 0.85, max_g_p99 3.0).
    expected = _estimate_composite_score(
        {"full_success_rate": 0.85, "partial_success_rate": 0.10,
         "max_g_p99": 3.0, "tailstrike_rate": 0.0}
    )
    assert expected is not None and expected > 0.5
    for payload in payloads:
        champ = payload["champion"]
        assert champ["generation"] == 1
        assert champ["estimated"] is True
        assert champ["score"] == pytest.approx(expected)
    html = target.read_text(encoding="utf-8")
    assert "🏆 ŞAMPİYON" in html
    assert "Gen 1 — Şampiyon (tahmini)" in html
    assert 'data-champion-estimated="1"' in html
    assert 'id="champion" class="champion" hidden' not in html
    champ = _champion_data(html)
    assert champ is not None and champ["estimated"] is True
    assert champ["generation"] == 1
    assert champ["baseline"]["generation"] == 0
    assert champ["baseline"]["score_estimated"] is True
    # Rapor yok: terfi kaydı yok, aksiyonlar yine yan dosyadan gelir.
    assert champ["promotion"] is None
    assert len(champ["diff"]["actions"]) == 3


def test_champion_section_hidden_when_no_measurable_data(tmp_path: Path) -> None:
    """Ne rapor ne ölçülebilir metrik varsa bölüm gizli kalır, build çökmez."""
    payload = {
        "generation": 0,
        "metrics": {},
        "mesh": {"points": [], "edges": []},
        "flight_rows": [],
        "mmd": "",
        "mode": "demo",
        "real": None,
        "mesh_placeholder": True,
        "graph_placeholder": True,
    }
    target = PlayerBuilder()._render_and_write([payload], tmp_path / "out", "test")
    html = target.read_text(encoding="utf-8")
    assert '<section id="champion" class="champion" hidden' in html
    assert _champion_data(html) is None
    assert "🏆 ŞAMPİYON" in html  # gizli bölüm başlığı yine güvenli


def test_demo_payloads_get_estimated_champion_and_fallback_panels(
    tmp_path: Path,
) -> None:
    """Demo (rapor/yan dosya yok): tahmini şampiyon + metrik/mesh fallback'leri."""
    payloads = [
        {
            "generation": gen,
            "metrics": _demo_metrics(gen),
            "mesh": _demo_mesh(gen),
            "flight_rows": _demo_flight_rows(gen),
            "mmd": "",
            "mode": "demo",
            "real": None,
            "mesh_placeholder": False,
            "graph_placeholder": False,
        }
        for gen in range(3)
    ]
    target = PlayerBuilder()._render_and_write(payloads, tmp_path / "demo", "demo")
    html = target.read_text(encoding="utf-8")
    assert "🏆 ŞAMPİYON" in html
    assert "Gen 2 — Şampiyon (tahmini)" in html
    champ = _champion_data(html)
    assert champ is not None
    assert champ["generation"] == 2
    assert champ["estimated"] is True
    assert champ["baseline"]["generation"] == 0
    data = _evo_data(html)
    assert data[2]["genome"]["wing_span_m"] == pytest.approx(10.0)
    assert data[0]["outcomes"]["source"] == "metrics"
    assert data[0]["outcomes"]["rates"]["full"] == pytest.approx(0.78)
    # Demo RCA etiketleri (tailstrike, rudder doyumu, ...) neden olarak listelenir.
    assert data[0]["outcomes"]["reasons"]["tailstrike"] == 1
    assert data[0]["outcomes"]["reasons"]["rudder doyumu"] == 1
    assert data[1]["selection"]["score_estimated"] is True
    assert "autopilot" not in data[0] and "actions" not in data[0]


def test_partial_runs_embed_champion_surf_for_3d_canvas(tmp_path: Path) -> None:
    """Şampiyon nesli verilen kökler arasında değilse surf şampiyon kartına gömülür."""
    run0, _run1, run2 = _make_chain(tmp_path, with_report=True)
    out_dir = tmp_path / "partial"
    # Rapor şampiyonu gen 1; verilen köklerde yok (0 ve 2) ama zincirdeki
    # gen1_run'dan tanım + surf okunur.
    target, payloads = PlayerBuilder().build_from_runs([run0, run2], out_dir)
    assert [p["generation"] for p in payloads] == [0, 2]
    champ = payloads[0]["champion"]
    assert champ["generation"] == 1
    assert champ["estimated"] is False
    assert "surf" in champ and len(champ["surf"]["v"]) > 100
    assert "mesh" in champ and champ["mesh"]["points"]
    embedded = _champion_data(target.read_text(encoding="utf-8"))
    assert embedded is not None and "surf" in embedded
    assert embedded["generation"] == 1
    assert embedded["definition"]["wing_span_m"] == pytest.approx(14.0)
    # Şampiyon nesli evo-data'da yok: yalnız verilen 2 nesil gömülü.
    assert [g["generation"] for g in _evo_data(target.read_text(encoding="utf-8"))] == [0, 2]


# --------------------------------------------------- (c) hız seçici


def test_speed_selector_controls_exist_in_html(tmp_path: Path) -> None:
    """Hız seçici: id'ler, Türkçe 'Hız' etiketi ve 0.5×/1×/2×/4× seçenekleri."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs([run0, run1, run2], tmp_path / "out")
    html = target.read_text(encoding="utf-8")
    for needle in (
        'id="speed-box"',
        'id="speed-select"',
        'for="speed-select">Hız</label>',
        'aria-label="Oynatma hızı"',
        'value="0.5">0.5×</option>',
        'value="1" selected>1×</option>',
        'value="2">2×</option>',
        'value="4">4×</option>',
        'id="speed-note"',
        ".speed-box[hidden] { display: none; }",
    ):
        assert needle in html, needle
    # Şablon başlangıcı: tek nesil varsayımına karşı gizli + pasif.
    assert 'id="speed-box" class="speed-box" hidden' in html
    assert 'id="speed-select" aria-label="Oynatma hızı" disabled' in html


def test_speed_scales_main_and_mesh_periods_in_js() -> None:
    """APP_JS: taban süreler / hız, localStorage hatırlama, tek nesilde gizleme."""
    for needle in (
        "PERIOD_MS = 1200",
        "MESH_PERIOD_MS = 600",
        "function periodFor(speed)",
        "function meshPeriodFor(speed)",
        "Math.round(PERIOD_MS / speed)",
        "Math.round(MESH_PERIOD_MS / speed)",
        "var SPEEDS = [0.5, 1, 2, 4]",
        "var SPEED_STORAGE_KEY = \"kovan_timelapse_speed\"",
        "window.localStorage.getItem(SPEED_STORAGE_KEY)",
        "window.localStorage.setItem(SPEED_STORAGE_KEY, String(v))",
        "function loadStoredSpeed()",
        "function saveStoredSpeed(v)",
        "function updateSpeedUi()",
        "function setSpeed(v, persist)",
        "function initSpeed()",
        "speedBox.hidden = !multiGen",
        "speedSelect.disabled = !multiGen",
        "speedSelect.addEventListener(\"change\"",
        "togglePlay(\"main\")",
        "togglePlay(\"mesh\")",
        "restartIfPlaying()",
        "prefersReduced",
        "prefers-reduced-motion: reduce",
        "meshPlayLabel()",
    ):
        assert needle in APP_JS, needle
    # Etiket hızla güncellenir: mesh düğmesi etkin süreyi gösterir (0,6 → 0,3 → 0,15).
    assert '"▶ Oynat (" + fmtSec(meshPeriodFor(playSpeed)) + " sn/nesil)"' in APP_JS
    assert "String(playSpeed) + \"× · ana \" + fmtSec(periodFor(playSpeed))" in APP_JS
    # Tek nesilde otomatik oynatma yok; hız göstergesi boş kalır.
    assert 'speedNote.textContent = multiGen ? (' in APP_JS


# --------------------------------------------------- (d)-(e) şampiyon canvas + Mesh3D


def test_champion_canvas_reuses_shared_3d_renderer(tmp_path: Path) -> None:
    """Şampiyon tuvali panel 1'in 3B renderer'ını (paint3D/bindOrbit3D) kullanır."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs([run0, run1, run2], tmp_path / "out")
    html = target.read_text(encoding="utf-8")
    for needle in (
        'id="champion-canvas"',
        "function buildScene3DFor",
        "function buildScene3D()",
        "function paint3D(",
        "function makeCamera(W, H, scene, view)",
        "function bindOrbit3D(",
        "function resolveChampionEntry()",
        "function renderChampion3D()",
        "function initChampion3D()",
        "window.Champion3D = {",
        "CHAMP.surf",
        "champCtx",
        "champView",
        "champAnim",
        "paint3D(champCtx, W, H, champGens, champScene, champView, 0, false,",
        "paint3D(ctx2d, W, H, GEN, buildScene3D(), view3D, idx, multiGen,",
        "bindOrbit3D(champCanvas, champView, champAnim, renderChampion3D,",
        "window.Mesh3D = {",
        "function drawShadow(ctx, cam, built, scene)",
        "function drawGhostSurface(ctx, cam, built)",
    ):
        assert needle in html, needle
    # Tek renderer: paint3D yalnız bir kez tanımlanır, iki tuval de onu çağırır.
    assert APP_JS.count("function paint3D(") == 1
    assert APP_JS.count("paint3D(") == 3  # tanım + panel 1 + şampiyon çağrısı
    # Panel 1 etkileşimi korunur.
    assert "window.Mesh3D" in APP_JS and "addEventListener(\"pointerdown\"" in APP_JS
    assert "getState: function ()" in APP_JS


# --------------------------------------------------- 8 panel / 4×2 grid


def test_eight_panel_grid_markup_and_breakpoints(tmp_path: Path) -> None:
    """Ana ızgara 4 sütun × 2 satır = 8 panel; <1400 → 2, <800 → 1 sütun."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs([run0, run1, run2], tmp_path / "out")
    html = target.read_text(encoding="utf-8")
    panel_ids = (
        "panel-mesh", "panel-graph", "panel-flight", "panel-perf",
        "panel-genome", "panel-gains", "panel-selection", "panel-outcomes",
    )
    positions = []
    main_start = html.index("<main>")
    main_end = html.index("</main>")
    for panel_id in panel_ids:
        pos = html.index(f'id="{panel_id}"')
        assert main_start < pos < main_end, panel_id
        positions.append(pos)
    assert positions == sorted(positions)  # 1-4 üst satır, 5-8 alt satır
    assert html.count('<section class="panel" id="panel-') == 8
    for needle in (
        "grid-template-columns: repeat(4, minmax(0, 1fr))",
        "grid-auto-rows: 1fr",
        "@media (max-width: 1399px) { main { grid-template-columns: repeat(2, minmax(0, 1fr)); } }",
        "@media (max-width: 799px)",
        "grid-template-columns: 1fr;",
    ):
        assert needle in html, needle
    for element_id in (
        'id="genome-svg"', 'id="genome-info"',
        'id="gains-svg"', 'id="gains-legend"', 'id="gains-actions"',
        'id="selection-svg"', 'id="selection-info"',
        'id="outcomes-svg"', 'id="outcomes-info"', 'id="outcomes-reasons"',
    ):
        assert element_id in html, element_id
    # Şampiyon bölümü grid dışında ve en altta.
    assert html.index("</main>") < html.index('id="champion"')
    assert html.index("</footer>") < html.index('id="champion"')
    # Yeni panel çizicileri setIndex ile senkron çağrılır + seyreltme yardımcısı.
    for needle in (
        "function drawGenome()", "function drawGains()",
        "function drawSelection()", "function drawOutcomes()",
        "function sampleIdx(n, maxPts)",
        "function outcomeRates(g)",
        "drawGenome();", "drawGains();", "drawSelection();", "drawOutcomes();",
        "window.Champion3D",
    ):
        assert needle in APP_JS, needle


def test_new_panels_are_fed_by_run_sidecars(tmp_path: Path) -> None:
    """5-8. panellerin evo-data alanları koşum kökü yan dosyalarından gelir."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs([run0, run1, run2], tmp_path / "out")
    data = _evo_data(target.read_text(encoding="utf-8"))
    assert len(data) == 3
    g0, g1, g2 = data

    # 5 · Morfoloji Genomu — aircraft_def.json (geometry + morph_genes)
    assert g0["genome"]["wing_span_m"] == pytest.approx(10.0)
    assert g0["genome"]["taper"] == pytest.approx(1.0)
    assert g0["genome"]["camber"] == pytest.approx(0.0)
    assert g1["genome"]["wing_span_m"] == pytest.approx(14.0)
    assert g1["genome"]["wing_area_m2"] == pytest.approx(29.5)
    assert g1["genome"]["taper"] == pytest.approx(0.9)
    assert g1["genome"]["tip_twist_deg"] == pytest.approx(-1.2)
    assert g1["genome"]["camber"] == pytest.approx(0.01)
    assert g1["genome"]["thickness"] == pytest.approx(0.12)
    assert g2["genome"]["wing_span_m"] == pytest.approx(12.0)

    # 6 · Otopilot Kazançları — autopilot_def.json + evolution_diff.json
    assert g0["autopilot"]["gains"]["fw_throttle_kp"] == pytest.approx(0.4)
    assert g1["autopilot"]["gains"]["fw_throttle_kp"] == pytest.approx(0.48)
    assert g1["autopilot"]["gains"]["fw_approach_speed_kt"] == pytest.approx(130.0)
    assert g1["autopilot"]["name"] == "gen001-evolved"
    assert g1["actions"][0]["target_param"] == "throttle_pid.kp"
    assert g1["actions"][0]["fate"] == "applied"
    assert len(g1["actions"]) == 3
    assert g1["blocks_added"] == ["flare_speed_law_guidance"]
    assert g1["profile_changes"] == [
        {"phase": "YAKLASMA", "before_kt": 180.0, "after_kt": 176.0}
    ]
    assert "actions" not in g0  # gen 0 taban: boş aksiyon listesi gömülmez

    # 7 · Seçim & Skor — run_generations_report.json generations[]
    assert g0["selection"]["score"] == pytest.approx(0.52)
    assert "promotion" not in g0["selection"]  # taban koşumda terfi kararı yok
    assert g1["selection"]["score"] == pytest.approx(0.61)
    assert g1["selection"]["paired_incumbent_score"] == pytest.approx(0.52)
    assert g1["selection"]["success_rate"] == pytest.approx(0.85)
    assert g1["selection"]["promotion"] == "promoted"
    assert g1["selection"]["margin"] == pytest.approx(0.09)
    assert g1["selection"]["champion_generation"] == 1
    assert g2["selection"]["promotion"] == "held"
    assert g2["selection"]["paired_incumbent_score"] == pytest.approx(0.61)

    # 8 · Nedenler & Uçuş Kalitesi — flight_summaries.json sayımları
    assert g0["outcomes"] == {
        "total": 5,
        "full": 3,
        "partial": 1,
        "failure": 1,
        "reasons": {"no_touchdown_float": 1, "crash": 1, "hard_landing": 1},
        "source": "flight_summaries",
    }
    assert g1["outcomes"]["total"] == 5
    assert g1["outcomes"]["reasons"]["no_touchdown_float"] == 1


def test_panels_and_champion_survive_missing_sidecars(tmp_path: Path) -> None:
    """Yan dosyalar yoksa (eski koşum): paneller metrik/mesh fallback'iyle dolar."""
    chain = tmp_path / "chain"
    runs: list[Path] = []
    for gen in range(2):
        run_dir = chain / "artifacts" / f"gen{gen}_run"
        _write_run_package(run_dir, gen)
        # Yan dosyaları sil: yalnız manifestli gen_NNN paketi kalsın.
        for name in (
            "aircraft_def.json", "autopilot_def.json",
            "evolution_diff.json", "flight_summaries.json",
        ):
            (run_dir / name).unlink()
        runs.append(run_dir)
    target, payloads = PlayerBuilder().build_from_runs(runs, tmp_path / "out")
    assert payloads[0]["champion"]["estimated"] is True
    html = target.read_text(encoding="utf-8")
    assert "🏆 ŞAMPİYON" in html and "tahmini" in html
    data = _evo_data(html)
    # Genom mesh meta'dan (demo mesh: wing_span_m 6/8) gelir.
    assert data[0]["genome"]["wing_span_m"] == pytest.approx(6.0)
    assert data[1]["genome"]["wing_span_m"] == pytest.approx(8.0)
    # Otopilot/aksiyon yok → alanlar gömülmez; seçim/skor metrikten tahmin.
    assert "autopilot" not in data[0] and "actions" not in data[0]
    assert data[0]["selection"]["score_estimated"] is True
    assert data[0]["outcomes"]["source"] == "metrics"


def test_estimate_composite_score_matches_selection_formula() -> None:
    """Tahmini skor W10 formülü: (tam×1.0 + yarı×0.25 + G×0.20 + TS×0.10) / 1.55.

    G cezası yalnız g > 3,0 için (3,0 altında ödül yok); TS −min(1, 10·rate);
    G anahtarı önceliği max_g_land_p90 → max_g_robust → max_g_p99 → max_g_peak.
    """
    metrics = {"full_success_rate": 0.9, "partial_success_rate": 0.1,
               "max_g_p99": 3.6, "max_g_robust": 2.0, "tailstrike_rate": 0.0}
    expected = (1.0 * 0.9 + 0.25 * 0.1) / 1.55  # her iki G ≤ 3,0 → ceza 0
    assert _estimate_composite_score(metrics) == pytest.approx(expected)
    # Öncelikli G (land_p90): 3,5 → bileşen −0,5 → −0,10/1,55.
    with_land = dict(metrics, max_g_land_p90=3.5)
    assert _estimate_composite_score(with_land) == pytest.approx(
        (0.9 + 0.025 - 0.20 * 0.5) / 1.55
    )
    # g ≥ 4,0 → bileşen −1,0 → −0,20/1,55.
    hard_g = dict(metrics, max_g_land_p90=4.2)
    assert _estimate_composite_score(hard_g) == pytest.approx((0.9 + 0.025 - 0.20) / 1.55)
    # 3,0 altında ödül yok: g=1,0 ile g=3,0 aynı skor.
    assert _estimate_composite_score(
        dict(metrics, max_g_robust=1.0, max_g_p99=1.0)
    ) == pytest.approx(expected)
    assert _estimate_composite_score({}) is None
    assert _estimate_composite_score({"full_success_rate": "x"}) is None
    # Tailstrike 1/20 → TS −0,5 → −0,05/1,55 (doğrusal; 2/20 → −0,10/1,55).
    penal = dict(metrics, tailstrike_rate=0.05)
    assert _estimate_composite_score(penal) == pytest.approx((0.9 + 0.025 - 0.05) / 1.55)
    assert _estimate_composite_score(penal) < _estimate_composite_score(metrics)


# ---------------------------------------- W10 ölçek: --compact + şampiyon kartı


def _evo_script(html: str, sid: str) -> Any:
    match = re.search(
        rf'<script id="{sid}" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None, sid
    return json.loads(match.group(1))


def test_compact_partial_champion_embeds_surf_ref_in_evo_surfs(
    tmp_path: Path,
) -> None:
    """--compact + kısmi kökler: şampiyon yüzeyi EVO_SURFS'ta, kart surf_ref taşır."""
    run0, _run1, run2 = _make_chain(tmp_path, with_report=True)
    target, payloads = PlayerBuilder().build_from_runs(
        [run0, run2], tmp_path / "out", compact=True
    )
    # collect_from_runs payload'ı değişmez: şampiyon sözlüğünde satır içi surf durur.
    assert "surf" in payloads[0]["champion"]
    html = target.read_text(encoding="utf-8")
    champ = _champion_data(html)
    assert champ is not None and champ["generation"] == 1
    assert "surf" not in champ and "mesh" not in champ
    assert "surf_ref" in champ
    surfs = _evo_script(html, "evo-surfs")
    assert champ["surf_ref"] in surfs
    assert surfs[champ["surf_ref"]] == derive_surface(_demo_mesh(1))
    assert "CHAMP.surf || EVO_SURFS[CHAMP.surf_ref]" in html
    assert 'data-champion-gen="1"' in html
    assert [entry["generation"] for entry in _evo_data(html)] == [0, 2]


def test_compact_chain_keeps_champion_section_speed_and_panels(
    tmp_path: Path,
) -> None:
    """--compact tam zincirde şampiyon (surf_ref), hız seçici ve 8 panel tam."""
    run0, run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs(
        [run0, run1, run2], tmp_path / "out", compact=True
    )
    html = target.read_text(encoding="utf-8")
    data = _evo_data(html)
    surfs = _evo_script(html, "evo-surfs")
    assert len(surfs) == 3  # _demo_mesh(0/1/2) → 3 benzersiz yüzey
    for entry, gen in zip(data, (0, 1, 2), strict=True):
        assert "surf" not in entry
        assert entry["surf_ref"] in surfs
        assert surfs[entry["surf_ref"]] == derive_surface(_demo_mesh(gen))
        assert entry["mesh"] == _demo_mesh(gen)
    champ = _champion_data(html)
    assert champ is not None and champ["generation"] == 1
    # Şampiyon nesli listede: kart surf/mesh tekrarı taşımaz (GEN[1] surf_ref'i).
    assert "surf" not in champ and "mesh" not in champ and "surf_ref" not in champ
    for needle in (
        "🏆 ŞAMPİYON",
        "Gen 1 — Şampiyon",
        'data-champion-gen="1"',
        'id="champion-canvas"',
        'id="speed-select"',
        'id="speed-box"',
        "EVO_SURFS",
        "function surfOf(g)",
    ):
        assert needle in html, needle
    assert html.count('<section class="panel" id="panel-') == 8
    assert html.index("</footer>") < html.index('id="champion"')


def test_compact_off_keeps_champion_pins_inline(tmp_path: Path) -> None:
    """--compact KAPALI: kısmi şampiyonda satır içi surf/mesh pinleri korunur."""
    run0, _run1, run2 = _make_chain(tmp_path, with_report=True)
    target, _ = PlayerBuilder().build_from_runs(
        [run0, run2], tmp_path / "out", compact=False
    )
    html = target.read_text(encoding="utf-8")
    champ = _champion_data(html)
    assert champ is not None and "surf" in champ and "mesh" in champ
    assert "surf_ref" not in champ
    data = _evo_data(html)
    assert all("surf" in entry and "surf_ref" not in entry for entry in data)
    assert _evo_script(html, "evo-surfs") == {}
