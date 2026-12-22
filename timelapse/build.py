"""A9 — Evrim Timelapse Oynatıcısı kurucu (plan.md §9, §14.1 A9 satırı).

``PlayerBuilder``, A8'in yazdığı ``evolution_snapshots/gen_NNN/`` paketlerini
okur ve tek sayfalık interaktif HTML oynatıcı üretir (plan.md §2 karar #22).
plan.md §3 gereği izleme hesabı yavaşlatmaz: oynatıcı yalnızca nesil sonunda
yazılan hafif snapshot paketlerinden beslenir, canlı bağlantı istemez.

Paket biçimi (plan.md §8)::

    evolution_snapshots/gen_NNN/
        aircraft_mesh.json       # 3D tel kafes: {"points": [...], "edges": [...]}
        autopilot_graph.mmd      # PX4 kontrol yapısı blok şeması (Mermaid)
        champion_flight.parquet  # veya .jsonl — şampiyon örnek görev kaydı
        metrics.json             # contracts/schemas/metrics.schema.json
        snapshot_manifest.json   # contracts/schemas/snapshot_manifest.schema.json

Parquet notu: ``champion_flight`` için yalnızca ``.parquet`` bulursak satırlar
boş bırakılır (Faz 1'de pyarrow okuması eklenecek; yalnız-stdlib kuralı).
O nesil alt-sol panelde açıklayıcı metinle gösterilir.

``--from-run <run_dir>`` (Faz 2): ``orchestrator run-gen0`` gibi GERÇEK koşum
çıktı kökünü okur (ör. ``artifacts/gen0_run``). ``gen_NNN`` paketleri
manifest üzerinden keşfedilir (``snapshots.reader.load_manifest`` — A8 okuma
API'si; bozuk paket Türkçe uyarıyla atlanır). 3. panel şampiyon
``champion_flight.jsonl`` gerçek zaman serisinden irtifa-zaman + yatay
sapma-zaman alt grafiklerini çizer (alan adları dosyadan tespit edilir);
uydurma (demo) referans eğrisi biçim karşılaştırması için üstte örtülür.
4. panel ``metrics.json`` gerçek sayılarını gösterir (sonuç yığını çubuğu,
max G p99, RCA dağılımı). Tel kafes/şema yer tutucu kalırsa panelde
"yer tutucu — A2/A5 devrede olunca gerçek" rozeti görünür.

Çok-nesil birleşim (W3): ``--from-run`` birden çok kez verilebilir; kökler
``collect_from_runs`` ile tek HTML'de birleşir ve panel1'de nesil seçici +
0.6 sn/nesil oynatma + önceki nesil hayaleti etkinleşir (5-nesil tasarım
evrimi animasyonu). Tek kök verildiğinde eski tek-nesil davranış aynen kalır.
Panel1 her iki modda da **dolgulu 3B uçak yüzeyini** canvas 2D yazılım
renderer'ıyla çizer (W9b): yüzey ``timelapse.mesh3d.derive_surface`` ile
mesh JSON'un ``points``/``wing``/``meta``/``morph_genes`` alanlarından
deterministik türetilir ve ``evo-data`` içinde ``surf`` olarak gömülür; mesh
JSON'un kendisi değişmez. Canvas 2D yoksa SVG tel kafes/morf yedeği devreye
girer.
Gerçeklik rozetleri dosyadan sussuz saptanır: ``aircraft_mesh.json`` için
``source`` imzası + geometri eşiği (``_mesh_is_placeholder``), ``.mmd`` için
açık imza + Mermaid bağ eşiği (``_mmd_is_placeholder``).

Sahiplik: A9 (plan.md §14.2) — yazma hakkı yalnızca ``timelapse/`` klasöründe;
``--demo`` yalnızca gitignored ``artifacts/preview_a9/``, ``--from-run``
varsayılanı gitignored ``artifacts/preview_a9_real/`` altına yazar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

from snapshots.reader import (
    ManifestDict,
    load_manifest,
    resolve_manifest_paths,
    verify_hashes,
)
from timelapse.mesh3d import derive_surface

#: Oynatıcının kullandığı tek dış bağımlılık: Mermaid 11 CDN (blok şemaları).
#: Yüklenemezse (offline) 2. panel ham ``.mmd`` metnini ``<pre>`` ile gösterir.
MERMAID_CDN_URL: str = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"

_MANIFEST_NAME: str = "snapshot_manifest.json"
_METRICS_NAME: str = "metrics.json"
_MESH_NAME: str = "aircraft_mesh.json"
_GRAPH_NAME: str = "autopilot_graph.mmd"
_FLIGHT_JSONL_NAME: str = "champion_flight.jsonl"
_FLIGHT_PARQUET_NAME: str = "champion_flight.parquet"

# Demo sabitleri (plan.md §5 evrim hikâyesini anımsatan uydurma değerler).
_DEMO_DIR: str = "artifacts/preview_a9"
_DEMO_GENERATIONS: int = 3
_DEMO_SUCCESS: tuple[float, ...] = (0.78, 0.91, 0.97)
_DEMO_G_P99: tuple[float, ...] = (4.2, 3.4, 2.9)
_DEMO_PARTIAL: tuple[float, ...] = (0.15, 0.06, 0.02)
_DEMO_CRASH: tuple[float, ...] = (0.07, 0.02, 0.005)
_DEMO_WIND: tuple[float, ...] = (18.0, 26.0, 34.0)
_DEMO_TAILSTRIKE: tuple[float, ...] = (0.22, 0.08, 0.02)
_DEMO_RCA_PHYSICAL: tuple[tuple[str, ...], ...] = (
    ("tailstrike", "rudder doyumu"),
    ("tailstrike",),
    (),
)
_DEMO_RCA_CONTROL: tuple[tuple[str, ...], ...] = (
    ("geç flare", "salınım"),
    ("geç flare",),
    (),
)

# ---- Gerçek koşum (--from-run) sabitleri -----------------------------------

#: ``--from-run`` çıktısının varsayılan dizini (gitignored ``artifacts/``).
_RUN_DEFAULT_OUT: str = "artifacts/preview_a9_real"

#: HTML'e gömülen gerçek zaman serisinin en fazla nokta sayısı (boyut bütçesi).
_REAL_MAX_POINTS: int = 600

#: Zaman alanı adayları (ilk bulunan kullanılır — dosyadan tespit kuralı).
_TIME_FIELDS: tuple[str, ...] = ("t_s", "t", "time_s", "time", "timestamp")

#: İrtifa alanı adayları; ``*_ft`` → birim ft, ``*_m`` → birim m.
_ALT_FIELDS: tuple[str, ...] = (
    "alt_ft",
    "alt_m",
    "alt",
    "altitude",
    "agl_ft",
    "agl_m",
    "agl",
)

#: Yatay sapma alanı adayları (inişte pist merkez hattı sapması).
_CROSS_FIELDS: tuple[str, ...] = (
    "cross_m",
    "cross_track_m",
    "dev_m",
    "lat_m",
    "x_m",
    "y_m",
)

#: ``run0`` yer tutucu ``autopilot_graph.mmd`` imzası (A5 gelince kalkar).
#: Not (W3): faz2'den bu yana ``orchestrator.run0._autopilot_graph_mmd``
#: koşumun GERÇEK autopilot tanımından (blok zinciri + gerçek kazanç notu)
#: türediği için ``kazançları:`` imzası artık tek başına yer tutucu kanıtı
#: değildir; etkin tarama ``_GRAPH_EXPLICIT_MARKERS`` + yapı eşiğindedir.
#: Sabit, eski paketlerin kimlik imzası ve belge amaçlı korunur.
_GRAPH_PLACEHOLDER_MARKERS: tuple[str, ...] = ("kazançları:", "yer tutucu")

#: Açık yer tutucu imzaları (büyük/küçük harfsiz taranır): metinde geçen
#: dosya her koşulda rozetlidir — eski run0 dönemi paketleri geriye-uyumlu.
_GRAPH_EXPLICIT_MARKERS: tuple[str, ...] = ("yer tutucu", "placeholder")

#: Gerçek PX4 yapı zincirinin en az Mermaid bağ sayısı: ``RC → MUX → bloklar
#: → Aktüatörler`` zinciri + GAINS girişi her gerçek türetimde ≥ 5 bağımdır
#: (gen_000: 7; demo gen 0: 5). Eşiğin altındaki metin çizilebilir şema
#: değildir — yer tutucu sayılır (rozet DURUR).
_GRAPH_MIN_EDGES: int = 5

#: Tel kafesin "gerçek" sayılması için en az geometri kaynağı toplamı
#: (``points``/``nodes`` + ``edges``/``segments`` girdileri): ``run0``'ın eski
#: 4-düğümlük ``nodes``-only yer tutucusu bu eşiğin altında kalır; gerçek
#: exporter çıktısı (28 nokta + 38 kesim) üzerindedir.
_MESH_MIN_GEOMETRY: int = 12

#: Eski (``collect``) yolun HTML üst bilgisindeki kaynak etiketi.
_LEGACY_SOURCE_LABEL: str = "evolution_snapshots/gen_NNN (A8)"


# Tip: ham dize — JS içindeki "\n" kaçışları Python tarafından yorumlanmaz.
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>KOVAN 2.0 — Evrim Timelapse Oynatıcısı</title>
<script src="%%MERMAID_CDN%%"></script>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; background: #0e1420; color: #dbe4f0;
         font-family: "Segoe UI", system-ui, sans-serif; }
  header { padding: 14px 20px 6px; }
  header h1 { margin: 0; font-size: 20px; }
  header .sub { margin: 3px 0 0; color: #8fa3bd; font-size: 13px; }
  header .stamp { margin: 3px 0 0; color: #5d7290; font-size: 11px; }
  main { display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
         padding: 12px 20px; }
  .panel { background: #141c2b; border: 1px solid #26324a; border-radius: 10px;
           padding: 10px 12px; min-height: 340px; }
  .panel h2 { margin: 0 0 8px; font-size: 14px; font-weight: 600;
              color: #9fb4d0; }
  .panel .where { float: right; font-size: 11px; color: #5d7290; }
  #mesh-canvas { width: 100%; height: auto; aspect-ratio: 560 / 330;
                 display: block; background: #0b111c; border-radius: 6px;
                 cursor: grab; touch-action: none; }
  #mesh-canvas.dragging { cursor: grabbing; }
  #mesh-svg { display: none; width: 100%; aspect-ratio: 560 / 300;
              background: #0b111c; border-radius: 6px; }
  .mesh-gens { display: flex; align-items: center; gap: 8px; margin: 6px 0 0;
               flex-wrap: wrap; }
  .mesh-gens[hidden] { display: none; }
  .mesh-chip { font-size: 11px; padding: 3px 10px; border-radius: 999px;
               border: 1px solid #33415e; background: #101827;
               color: #9fb4d0; cursor: pointer;
               transition: background 0.2s ease, border-color 0.2s ease,
                           color 0.2s ease; }
  .mesh-chip:hover { border-color: #ffd166; }
  .mesh-chip.active { background: #1d4ed8; border-color: #3b82f6;
                      color: #ffffff; }
  #btn-play-mesh { font-size: 11px; padding: 3px 12px; border-radius: 999px;
                   border: 1px solid #ffd166; background: transparent;
                   color: #ffd166; cursor: pointer; }
  #btn-play-mesh:hover { background: #2a2410; }
  .mesh-node { fill: #ffd166; transition: transform 0.45s ease; }
  .mesh-edge { stroke: #4fd1c5; stroke-width: 1.6;
               transition: x1 0.45s ease, y1 0.45s ease,
                           x2 0.45s ease, y2 0.45s ease; }
  .mesh-ghost-line { stroke: #8aa0b8; stroke-width: 1.2; opacity: 0.35;
                     stroke-dasharray: 4 3; }
  .mesh-ghost-dot { fill: #8aa0b8; opacity: 0.4; }
  .legend { font-size: 12px; color: #9fb4d0; margin-top: 6px; }
  .sw { display: inline-block; width: 18px; height: 3px; vertical-align: middle;
        margin: 0 6px 0 14px; }
  .sw.current { background: #4fd1c5; }
  .sw.ghost { background: #8aa0b8; opacity: 0.5; }
  .info { font-size: 12px; color: #ffd166; margin-top: 4px; min-height: 16px; }
  .mermaid-view { min-height: 250px; display: flex; align-items: center;
                  justify-content: center; overflow: auto; padding: 8px;
                  background: #0b111c; border-radius: 6px; }
  .mermaid-view svg { max-width: 100%; height: auto; }
  .mmd-pre { white-space: pre-wrap; font-size: 11px; color: #9fb4d0; margin: 0; }
  .ph-badge { display: inline-block; font-size: 10px; color: #ffd166;
              background: #2a2410; border: 1px solid #5a4a1e;
              border-radius: 6px; padding: 1px 7px; margin-left: 6px;
              vertical-align: middle; }
  .ph-badge[hidden] { display: none; }
  svg .axis { stroke: #33415e; stroke-width: 1; }
  svg .axis-note { fill: #8fa3bd; font-size: 11px; }
  svg .flight-ghost { stroke: #8aa0b8; stroke-width: 1.3; opacity: 0.35;
                      fill: none; }
  svg .flight-active { stroke: #ffb347; stroke-width: 2.6; fill: none; }
  svg .flight-ref { stroke: #8aa0b8; stroke-width: 1.4; opacity: 0.6;
                    fill: none; stroke-dasharray: 5 3; }
  svg .zero-line { stroke: #4a5a78; stroke-width: 1; stroke-dasharray: 3 3; }
  svg .warn-note { fill: #ffd166; font-size: 10px; }
  svg .succ-line { stroke: #34d399; stroke-width: 2.2; fill: none; }
  svg .g-line { stroke: #f87171; stroke-width: 2.2; fill: none; }
  svg .dot-succ { fill: #34d399; }
  svg .dot-g { fill: #f87171; }
  svg .dot-on { stroke: #ffffff; stroke-width: 1.6; }
  svg .cursor { stroke: #ffd166; stroke-dasharray: 4 3; stroke-width: 1; }
  footer.controls { position: sticky; bottom: 0; display: flex; gap: 14px;
                    align-items: center; padding: 12px 20px;
                    background: rgba(16, 24, 39, 0.94);
                    border-top: 1px solid #26324a; }
  #btn-play { min-width: 104px; padding: 8px 14px; border-radius: 8px;
              border: 1px solid #3b82f6; background: #1d4ed8; color: #ffffff;
              font-size: 14px; cursor: pointer; }
  #btn-play:hover { background: #2563eb; }
  #gen-slider { flex: 1; accent-color: #ffd166; }
  #gen-label { font-variant-numeric: tabular-nums; color: #ffd166;
               font-size: 13px; min-width: 150px; text-align: right; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header>
  <h1>&#9992; KOVAN 2.0 — Evrim Timelapse Oynatıcısı</h1>
  <p class="sub">Kapalı döngü eş-tasarım: gövde ve otopilot nesil nesil
    evriliyor (plan.md §9 — dört ekran senkron akar).</p>
  <p class="stamp">Üretim: %%BUILD_STAMP%% · Kaynak: %%SOURCE_LABEL%% ·
    Oynatıcı: A9</p>
</header>
<main>
  <section class="panel" id="panel-mesh">
    <h2>1 · 3D Jet Morfolojisi <span class="where">üst sol</span><span
        class="ph-badge" id="badge-mesh" hidden>yer tutucu — A2/A5 devrede
        olunca gerçek</span></h2>
    <canvas id="mesh-canvas" width="560" height="330"
            aria-label="3B uçak morfolojisi (sürükle: döndür)"></canvas>
    <svg id="mesh-svg" viewBox="0 0 560 300" role="img"
         aria-label="Kanat morfolojisi nesil geçişi (CSS morf)">
      <g id="mesh-ghost"></g>
      <g id="mesh-edges"></g>
      <g id="mesh-nodes"></g>
    </svg>
    <div id="mesh-gens" hidden class="mesh-gens">
      <button id="btn-play-mesh" type="button">▶ Oynat (0.6 sn/nesil)</button>
      <span id="mesh-chips">%%MESH_CHIPS%%</span>
    </div>
    <div class="legend"><span class="sw current"></span>Aktif nesil (3B yüzey)
      <span class="sw ghost"></span>Önceki nesil (hayalet)</div>
    <div id="mesh-info" class="info"></div>
  </section>
  <section class="panel" id="panel-graph">
    <h2>2 · Otopilot Mimari Evrimi <span class="where">üst sağ</span><span
        class="ph-badge" id="badge-graph" hidden>yer tutucu — A2/A5 devrede
        olunca gerçek</span></h2>
    <div id="mermaid-view" class="mermaid-view"></div>
    <div id="mmd-store" hidden>%%MMD_ATTRS%%</div>
  </section>
  <section class="panel" id="panel-flight">
    <h2>3 · Temsili Görev Karşılaştırması <span class="where">alt sol</span></h2>
    <svg id="flight-svg" viewBox="0 0 460 280" role="img"
         aria-label="Şampiyon iniş eğrileri"></svg>
  </section>
  <section class="panel" id="panel-perf">
    <h2>4 · Performans ve Risk Eğrisi <span class="where">alt sağ</span></h2>
    <svg id="perf-svg" viewBox="0 0 460 280" role="img"
         aria-label="Başarı ve max G eğrileri"></svg>
  </section>
</main>
<footer class="controls">
  <button id="btn-play" type="button">Oynat</button>
  <label for="gen-slider">Nesil kaydırıcı:</label>
  <input id="gen-slider" type="range" min="0" max="%%GEN_MAX%%" step="1"
         value="0">
  <span id="gen-label">Gen —</span>
</footer>
<script id="evo-data" type="application/json">%%EVO_DATA%%</script>
<script>
%%APP_JS%%
</script>
</body>
</html>
"""


#: A9 oynatıcının gömülü JS'i (bölüm A): veri yükleme + 3D tel kafes çizimi.
APP_JS = r"""(function () {
  "use strict";
  var GEN = [];
  try {
    GEN = JSON.parse(document.getElementById("evo-data").textContent);
  } catch (err) { GEN = []; }
  var N = GEN.length;
  if (!N) {
    document.getElementById("gen-label").textContent = "veri yok";
    return;
  }

  var MMD = {};
  document.querySelectorAll("#mmd-store .mmd-src").forEach(function (el) {
    MMD[el.getAttribute("data-gen")] = el.getAttribute("data-mmd");
  });

  /* Panel1 (3B Jet Morfolojisi): --from-run birden çok kökle üretildiğinde
     nesil seçici + 0.6 sn/nesil yerel oynatma + hayalet overlay açılır.
     Çizim her iki modda da canvas 2D yazılım 3B renderer'ıdır (dolgulu uçak
     yüzeyi evo-data'daki "surf" alanında gömülüdür); canvas 2D yoksa eski
     SVG tel kafes/morf yedeği devreye girer. */
  var canvas = document.getElementById("mesh-canvas");
  var svgMesh = document.getElementById("mesh-svg");
  var gensRow = document.getElementById("mesh-gens");
  var chipsBox = document.getElementById("mesh-chips");
  var btnMesh = document.getElementById("btn-play-mesh");
  var MESH_PERIOD_MS = 600;   /* nesil başına 0.6 sn (çok-nesil morf) */
  var multiGen = N > 1;
  var ctx2d = null;
  try {
    ctx2d = (canvas && canvas.getContext) ? canvas.getContext("2d") : null;
  } catch (err) { ctx2d = null; }
  var svgMode = !ctx2d;
  if (svgMode) {
    canvas.style.display = "none";
    svgMesh.style.display = "block";
  } else {
    canvas.style.display = "block";
    svgMesh.style.display = "none";
  }
  if (multiGen) gensRow.hidden = false;

  var slider = document.getElementById("gen-slider");
  var label = document.getElementById("gen-label");
  var btn = document.getElementById("btn-play");
  var PERIOD_MS = 1200;
  var idx = 0;
  var timer = null;

  function num(v) { return typeof v === "number" && isFinite(v); }

  /* ---- 1. panel: 3D tel kafes — sabit açılı izometrik projeksiyon ---- */
  var RX = -0.48;
  var RY = 0.62;
  function iso(p) {
    var cy = Math.cos(RY), sy = Math.sin(RY);
    var cx = Math.cos(RX), sx = Math.sin(RX);
    var x1 = p[0] * cy + p[2] * sy;
    var z1 = -p[0] * sy + p[2] * cy;
    return [x1, p[1] * cx - z1 * sx];
  }
  function makeMap(meshes, w, h) {
    var proj = [];
    meshes.forEach(function (m) {
      /* Gerçek koşum yer tutucu mesh'i "nodes" anahtarını kullanabilir. */
      ((m && m.points) || (m && m.nodes) || []).forEach(function (p) {
        proj.push(iso(p));
      });
    });
    if (!proj.length) return null;
    var x0 = 1e9, xa = -1e9, y0 = 1e9, ya = -1e9;
    proj.forEach(function (q) {
      x0 = Math.min(x0, q[0]); xa = Math.max(xa, q[0]);
      y0 = Math.min(y0, q[1]); ya = Math.max(ya, q[1]);
    });
    var s = Math.min(w, h) * 0.78 / Math.max(xa - x0, ya - y0, 1e-6);
    var dx = w / 2 - s * (x0 + xa) / 2;
    var dy = h / 2 + s * (y0 + ya) / 2;
    return function (p) {
      var q = iso(p);
      return [dx + s * q[0], dy - s * q[1]];
    };
  }
  function drawWire(ctx, mesh, map, color, alpha, dash, lw) {
    var pts = meshPts(mesh);
    if (!pts.length) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = color;
    ctx.lineWidth = lw || 1.5;
    ctx.lineJoin = "round";
    if (dash) ctx.setLineDash([4, 3]);
    meshEdgeList(mesh).forEach(function (e) {
      if (!e) return;
      var a = pts[e[0]], b = pts[e[1]];
      if (!a || !b) return;
      var pa = map(a), pb = map(b);
      if (!isFinite(pa[0]) || !isFinite(pb[0])) return;
      ctx.beginPath();
      ctx.moveTo(pa[0], pa[1]);
      ctx.lineTo(pb[0], pb[1]);
      ctx.stroke();
    });
    ctx.restore();
  }
  function drawDots(ctx, mesh, map, color, radius) {
    var pts = meshPts(mesh);
    if (!pts.length) return;
    var r = radius || 2.2;
    ctx.save();
    ctx.fillStyle = color;
    pts.forEach(function (p) {
      var q = map(p);
      if (!isFinite(q[0]) || !isFinite(q[1])) return;
      ctx.beginPath();
      ctx.arc(q[0], q[1], r, 0, 6.2832);
      ctx.fill();
    });
    ctx.restore();
  }
  /* Sayı biçimi: Türkçe ondalık virgül; eksik/geçersiz değer "—". */
  function fmtNum(v, digits) {
    return num(v) ? v.toFixed(digits).replace(".", ",") : "—";
  }
  function meshGenes(mesh) {
    var meta = (mesh && mesh.meta) || mesh || {};
    var g = meta.morph_genes || (mesh && mesh.morph_genes) || null;
    return (g && typeof g === "object") ? g : null;
  }
  /* #mesh-info metni: açıklık, alan, taper, uç burulma, morph_genes özeti ve
     tel kafes boyutu (gerçek paket alanları üst düzeyde de olabilir). */
  function meshInfoText(mesh, ptsCount, edgesCount) {
    var meta = (mesh && mesh.meta) || mesh || {};
    var genes = meshGenes(mesh);
    var parts = [];
    parts.push("kanat açıklığı " + (num(meta.wing_span_m) ?
      fmtNum(meta.wing_span_m, 2) + " m" : "—"));
    parts.push("kanat alanı " + (num(meta.wing_area_m2) ?
      fmtNum(meta.wing_area_m2, 2) + " m²" : "—"));
    parts.push("taper " + (num(meta.taper_ratio) ?
      fmtNum(meta.taper_ratio, 2) : "—"));
    parts.push("uç burulma " + (num(meta.twist_tip_deg) ?
      fmtNum(meta.twist_tip_deg, 1) + "°" : "—"));
    if (genes) {
      parts.push("kamber " + (num(genes.camber) ?
        "%" + fmtNum(100 * genes.camber, 1) : "—") +
        " (x" + (num(genes.camber_pos) ? fmtNum(genes.camber_pos, 2) : "—") +
        ") · kalınlık " + (num(genes.thickness) ?
          "%" + fmtNum(100 * genes.thickness, 0) : "—"));
      parts.push("morf geni: taper " + (num(genes.taper) ?
        fmtNum(genes.taper, 2) : "—") + " · uç burulma " + (num(genes.tip_twist_deg) ?
        fmtNum(genes.tip_twist_deg, 1) + "°" : "—"));
    } else {
      parts.push("morf geni yok (taban geometri)");
    }
    if (num(ptsCount) && num(edgesCount)) {
      parts.push("tel kafes " + ptsCount + " nokta/" + edgesCount + " kesim");
    }
    return parts.join(" · ");
  }
  /* Eski tek-nesil SVG/canvas tel kafes yedeği (yalnız svgMode'da çizilir). */
  function drawMeshCanvas() {
    var cv = document.getElementById("mesh-canvas");
    var ctx = cv.getContext("2d");
    ctx.clearRect(0, 0, cv.width, cv.height);
    var cur = GEN[idx].mesh || {};
    var prev = idx > 0 ? (GEN[idx - 1].mesh || null) : null;
    var map = makeMap(prev ? [cur, prev] : [cur], cv.width, cv.height);
    var info = document.getElementById("mesh-info");
    if (!map) { info.textContent = "Bu nesil için tel kafes verisi yok."; return; }
    if (prev) drawWire(ctx, prev, map, "#8aa0b8", 0.35, true);
    drawWire(ctx, cur, map, "#4fd1c5", 1.0, false);
    drawDots(ctx, cur, map, "#ffd166");
    var pts = meshPts(cur);
    info.textContent = "Gen " + GEN[idx].generation + " · " +
      meshInfoText(cur, pts.length, meshEdgeList(cur).length);
  }

  /* ---- 1b. panel (çoklu nesil): SVG morf + nesil seçici + 0.6 sn oynatma --
     Tek HTML'de birleşik nesiller arasında kanat istasyon düğümleri CSS
     geçişiyle (transform 0.45 s) morflanır; WebGL gerekmez. Ölçek, TÜM
     nesillerin birleşik sınırlarından bir kez hesaplanır (rezidyel zıplama
     olmaz). Metin etiketi nesil başına açıklık + alan + tel kafes boyutu
     gösterir. */
  var SVG_W = 560, SVG_H = 300;
  var gGhost = document.getElementById("mesh-ghost");
  var gEdges = document.getElementById("mesh-edges");
  var gNodes = document.getElementById("mesh-nodes");
  var nodeEls = [], edgeEls = [];
  var morphSig = "";
  var morphMapCache = null;
  var chipEls = [];
  function meshPts(m) {
    return (m && m.points) || (m && m.nodes) || [];
  }
  function meshEdgeList(m) {
    return (m && m.edges) || (m && m.segments) || [];
  }
  function svgElNS(tag, cls) {
    var e = document.createElementNS(NSVG, tag);
    e.setAttribute("class", cls);
    return e;
  }
  function morphMap() {
    /* Tüm nesillerin birleşik sınırlarına göre tek seferlik projeksiyon. */
    if (morphMapCache !== null) return morphMapCache;
    var all = [];
    GEN.forEach(function (g) {
      if (meshPts(g.mesh || {}).length) all.push(g.mesh);
    });
    morphMapCache = all.length ? makeMap(all, SVG_W, SVG_H) : false;
    return morphMapCache;
  }
  function buildGhostLayer(prev, map) {
    gGhost.textContent = "";
    var pts = meshPts(prev);
    if (!pts.length) return;
    meshEdgeList(prev).forEach(function (e) {
      var a = pts[e[0]], b = pts[e[1]];
      if (!a || !b) return;
      var pa = map(a), pb = map(b);
      var ln = svgElNS("line", "mesh-ghost-line");
      ln.setAttribute("x1", pa[0].toFixed(1));
      ln.setAttribute("y1", pa[1].toFixed(1));
      ln.setAttribute("x2", pb[0].toFixed(1));
      ln.setAttribute("y2", pb[1].toFixed(1));
      gGhost.appendChild(ln);
    });
    pts.forEach(function (p) {
      var q = map(p);
      var dot = svgElNS("circle", "mesh-ghost-dot");
      dot.setAttribute("cx", q[0].toFixed(1));
      dot.setAttribute("cy", q[1].toFixed(1));
      dot.setAttribute("r", "1.8");
      gGhost.appendChild(dot);
    });
  }
  function buildMorphLayers(nPts, nEdges) {
    gNodes.textContent = "";
    gEdges.textContent = "";
    nodeEls = [];
    for (var i = 0; i < nPts; i += 1) {
      var c = svgElNS("circle", "mesh-node");
      c.setAttribute("r", "2.4");
      c.setAttribute("cx", "0");
      c.setAttribute("cy", "0");
      gNodes.appendChild(c);
      nodeEls.push(c);
    }
    edgeEls = [];
    for (var k = 0; k < nEdges; k += 1) {
      var ln = svgElNS("line", "mesh-edge");
      gEdges.appendChild(ln);
      edgeEls.push(ln);
    }
  }
  function updateMorphPositions(pts, edges, map) {
    var pos = pts.map(function (p) { return map(p); });
    nodeEls.forEach(function (c, i) {
      if (!pos[i]) return;
      c.style.transform =
        "translate(" + pos[i][0].toFixed(1) + "px," +
        pos[i][1].toFixed(1) + "px)";
    });
    edgeEls.forEach(function (ln, i) {
      var e = edges[i];
      if (!e) return;
      var a = pos[e[0]], b = pos[e[1]];
      if (!a || !b) return;
      ln.setAttribute("x1", a[0].toFixed(1));
      ln.setAttribute("y1", a[1].toFixed(1));
      ln.setAttribute("x2", b[0].toFixed(1));
      ln.setAttribute("y2", b[1].toFixed(1));
      /* CSS geçişini destekleyen tarayıcılarda kenarlar da yumuşak morflar. */
      ln.style.x1 = a[0].toFixed(1) + "px";
      ln.style.y1 = a[1].toFixed(1) + "px";
      ln.style.x2 = b[0].toFixed(1) + "px";
      ln.style.y2 = b[1].toFixed(1) + "px";
    });
  }
  function drawMeshMorph() {
    var info = document.getElementById("mesh-info");
    var cur = GEN[idx].mesh || {};
    var prev = idx > 0 ? (GEN[idx - 1].mesh || null) : null;
    var pts = meshPts(cur);
    var edges = meshEdgeList(cur);
    if (!pts.length || !morphMap()) {
      morphSig = "";
      gGhost.textContent = "";
      gEdges.textContent = "";
      gNodes.textContent = "";
      nodeEls = [];
      edgeEls = [];
      info.textContent = "Bu nesil için tel kafes verisi yok.";
      return;
    }
    var map = morphMap();
    gGhost.textContent = "";
    if (prev && meshPts(prev).length) buildGhostLayer(prev, map);
    var sig = pts.length + "x" + edges.length;
    if (sig !== morphSig) {
      buildMorphLayers(pts.length, edges.length);
      morphSig = sig;
    }
    updateMorphPositions(pts, edges, map);
    /* Metrik etiketi nesil başına değişir: açıklık + alan + morf + tel kafes */
    info.textContent = "Gen " + GEN[idx].generation + " · " +
      meshInfoText(cur, pts.length, edges.length);
  }

  /* ---- 1c. 3B sahne — canvas 2D yazılım renderer'ı ----------------------
     Yüzey verisi Python tarafında (timelapse/mesh3d.py) mesh JSON'dan
     türetilip evo-data'ya "surf" olarak gömülür: {"v": [[x,y,z]...],
     "q": [[mat,i,j,k,l]...], "t": [[mat,i,j,k]...]}. Burada perspektif
     projeksiyon, arka yüz eleme, ressam sıralaması (uzaktan yakına), Lambert
     + speküler ışık, zemin ızgarası, eğik gölge, hayalet nesil yüzeyi, ince
     tel kafes overlay'i ve eksen üçlüsü çizilir. Etkileşim: sürükle→orbit,
     tekerlek→zoom, çift tık→sıfırla; boştayken yavaş turntable. */
  var MESH_W = 560, MESH_H = 330;
  var MATS = [
    { base: [120, 136, 162], spec: 0.42, shin: 22, amb: 0.34, sf: 1.0 }, /* gövde */
    { base: [152, 168, 194], spec: 0.50, shin: 26, amb: 0.36, sf: 1.0 }, /* kanat */
    { base: [128, 144, 172], spec: 0.42, shin: 22, amb: 0.34, sf: 1.0 }, /* yatay stab. */
    { base: [126, 142, 170], spec: 0.42, shin: 22, amb: 0.34, sf: 1.0 }, /* dikey stab. */
    { base: [24, 42, 74],    spec: 1.00, shin: 46, amb: 0.30, sf: 1.0 }, /* kokpit camı */
    { base: [44, 50, 64],    spec: 0.55, shin: 18, amb: 0.26, sf: 1.0 }, /* nozzle */
    { base: [255, 158, 64],  spec: 0.55, shin: 28, amb: 0.40, sf: 1.0 }  /* vurgu */
  ];
  var LIGHT3D = [0.42, 0.72, -0.55];    /* görünüm uzayı: ışığa doğru (sağ-üst-ön) */
  var FILL3D = [-0.62, 0.18, -0.62];    /* dolgu ışığı (sol-alt-ön) */
  var HALF3D = [0.0, 0.0, 0.0];
  (function () {
    function unit(v) {
      var l = Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) || 1;
      return [v[0] / l, v[1] / l, v[2] / l];
    }
    LIGHT3D = unit(LIGHT3D);
    FILL3D = unit(FILL3D);
    HALF3D = unit([LIGHT3D[0], LIGHT3D[1], LIGHT3D[2] - 1.0]);
  })();
  var DEFAULT_YAW = 0.84, DEFAULT_PITCH = 0.36;
  var view3D = { yaw: DEFAULT_YAW, pitch: DEFAULT_PITCH, zoom: 1 };
  var scene3D = null;
  var prefersReduced = false;
  try {
    prefersReduced = !!(window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  } catch (err) { prefersReduced = false; }
  var meshAnim = {
    dragging: false, active: false, last: 0, idleUntil: 0,
    auto: !prefersReduced
  };

  function clampByte(v) {
    var n = Math.round(v);
    return n < 0 ? 0 : (n > 255 ? 255 : n);
  }
  function rgbStr(r, g, b) {
    return "rgb(" + clampByte(r) + "," + clampByte(g) + "," + clampByte(b) + ")";
  }

  /* Surf verilerini bir kez hazırla: düz köşe dizisi + dünya normali/merkezli
     yüzler + tüm nesiller için ortak sahne sınırları (tek ölçek, zıplama yok). */
  function buildScene3D() {
    if (scene3D) return scene3D;
    var minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9, minZ = 1e9, maxZ = -1e9;
    var gens = [];
    GEN.forEach(function (g) {
      var surf = g && g.surf;
      if (!surf || !surf.v || !surf.v.length) { gens.push(null); return; }
      var src = surf.v;
      var flat = new Float64Array(src.length * 3);
      var i;
      for (i = 0; i < src.length; i += 1) {
        var p = src[i];
        flat[i * 3] = p[0]; flat[i * 3 + 1] = p[1]; flat[i * 3 + 2] = p[2];
        if (p[0] < minX) minX = p[0];
        if (p[0] > maxX) maxX = p[0];
        if (p[1] < minY) minY = p[1];
        if (p[1] > maxY) maxY = p[1];
        if (p[2] < minZ) minZ = p[2];
        if (p[2] > maxZ) maxZ = p[2];
      }
      var faces = [];
      function addFace(raw) {
        if (!raw || raw.length < 4) return;
        var m = raw[0], idxs = raw.slice(1), n = idxs.length;
        var nx = 0, ny = 0, nz = 0, k;
        for (k = 0; k < n; k += 1) {
          var a = idxs[k] * 3, b = idxs[(k + 1) % n] * 3;
          var ax = flat[a], ay = flat[a + 1], az = flat[a + 2];
          var bx = flat[b], by = flat[b + 1], bz = flat[b + 2];
          nx += (ay - by) * (az + bz);
          ny += (az - bz) * (ax + bx);
          nz += (ax - bx) * (ay + by);
        }
        var len = Math.sqrt(nx * nx + ny * ny + nz * nz);
        if (len < 1e-9) return;
        faces.push({ m: m, a: idxs, nx: nx / len, ny: ny / len, nz: nz / len });
      }
      (surf.q || []).forEach(addFace);
      (surf.t || []).forEach(addFace);
      gens.push({ v: flat, faces: faces });
    });
    if (minX > maxX) { scene3D = { gens: gens, bounds: null }; return scene3D; }
    var cx = (minX + maxX) / 2, cy = (minY + maxY) / 2, cz = (minZ + maxZ) / 2;
    var radius = 1e-6;
    gens.forEach(function (b) {
      if (!b) return;
      for (var k = 0; k < b.v.length; k += 3) {
        var dx = b.v[k] - cx, dy = b.v[k + 1] - cy, dz = b.v[k + 2] - cz;
        var d = Math.sqrt(dx * dx + dy * dy + dz * dz);
        if (d > radius) radius = d;
      }
    });
    scene3D = {
      gens: gens, bounds: {
        cx: cx, cy: cy, cz: cz, radius: radius, minZ: minZ, maxZ: maxZ,
        ground: minZ - 0.10 * radius
      }
    };
    return scene3D;
  }

  /* Perspektif kamera: hedef sahne merkezi, yaw/pitch yörüngesi, sabit FOV. */
  function makeCamera(W, H) {
    var b = scene3D.bounds;
    var cp = Math.cos(view3D.pitch), sp = Math.sin(view3D.pitch);
    var dist = b.radius * 1.90 / (view3D.zoom || 1);
    var ox = Math.cos(view3D.yaw) * cp, oy = Math.sin(view3D.yaw) * cp, oz = sp;
    var cx = b.cx + ox * dist, cy = b.cy + oy * dist, cz = b.cz + oz * dist;
    var fx = -ox, fy = -oy, fz = -oz;               /* ileri: kameradan hedefe */
    var rx = fy, ry = -fx, rz = 0;                  /* sağ = normalize(ileri × yukarı) */
    var rl = Math.sqrt(rx * rx + ry * ry) || 1;
    rx /= rl; ry /= rl;
    var ux = ry * fz - rz * fy, uy = rz * fx - rx * fz, uz = rx * fy - ry * fx;
    var focal = (H / 2) / Math.tan(20 * Math.PI / 180);   /* dikey FOV 40° */
    return {
      fx: fx, fy: fy, fz: fz, rx: rx, ry: ry, rz: rz, ux: ux, uy: uy, uz: uz,
      /* dünya noktası → [ekran x, ekran y, derinlik] */
      at: function (x, y, z) {
        var dx = x - cx, dy = y - cy, dz = z - cz;
        var depth = dx * fx + dy * fy + dz * fz;
        if (depth < 0.02) depth = 0.02;
        var s = focal / depth;
        return [W / 2 + (dx * rx + dy * ry + dz * rz) * s,
                H / 2 - (dx * ux + dy * uy + dz * uz) * s, depth];
      },
      /* dünya yön vektörü → görünüm uzayı [sağ, yukarı, ileri] */
      dir: function (x, y, z) {
        return [x * rx + y * ry + z * rz, x * ux + y * uy + z * uz,
                x * fx + y * fy + z * fz];
      }
    };
  }

  function niceStep(raw) {
    if (!(raw > 0)) return 1;
    var exp = Math.floor(Math.log(raw) / Math.LN10);
    var f = raw / Math.pow(10, exp);
    var nf = f < 1.5 ? 1 : (f < 3.5 ? 2 : (f < 7.5 ? 5 : 10));
    return nf * Math.pow(10, exp);
  }

  /* Zemin: perspektif ızgara (uçak altında, ince + ana çizgiler). */
  function drawGround(ctx, cam) {
    var b = scene3D.bounds;
    var gz = b.ground;
    var step = niceStep(b.radius / 5.5);
    var count = Math.max(3, Math.min(11, Math.floor(1.85 * b.radius / step)));
    var gx0 = Math.round(b.cx / step) * step;
    var gy0 = Math.round(b.cy / step) * step;
    var ext = count * step;
    ctx.save();
    ctx.lineWidth = 1;
    var pass, i;
    for (pass = 0; pass < 2; pass += 1) {
      ctx.strokeStyle = pass === 0 ? "rgba(50, 76, 116, 0.36)" :
        "rgba(88, 126, 184, 0.30)";
      ctx.beginPath();
      for (i = -count; i <= count; i += 1) {
        var major = (i % 3 === 0);
        if ((pass === 0) === major) continue;
        var xs = gx0 + i * step;
        var a1 = cam.at(xs, gy0 - ext, gz);
        var a2 = cam.at(xs, gy0 + ext, gz);
        ctx.moveTo(a1[0], a1[1]); ctx.lineTo(a2[0], a2[1]);
        var ys = gy0 + i * step;
        var b1 = cam.at(gx0 - ext, ys, gz);
        var b2 = cam.at(gx0 + ext, ys, gz);
        ctx.moveTo(b1[0], b1[1]); ctx.lineTo(b2[0], b2[1]);
      }
      ctx.stroke();
    }
    ctx.restore();
  }

  /* Zemin ışık halesi: ızgaranın altına yumuşak aydınlık disk; koyu gölgenin
     üzerinde okunabilmesini sağlar (koyu zeminde gölge kaybolmasın). */
  function drawFloorGlow(ctx, cam, W) {
    var b = scene3D.bounds;
    var p = cam.at(b.cx, b.cy, b.ground);
    var rad = W * 0.46;
    var g = ctx.createRadialGradient(p[0], p[1], rad * 0.04, p[0], p[1], rad);
    g.addColorStop(0, "rgba(76, 118, 178, 0.36)");
    g.addColorStop(0.5, "rgba(48, 80, 130, 0.17)");
    g.addColorStop(1, "rgba(10, 18, 32, 0)");
    ctx.save();
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.ellipse(p[0], p[1], rad, rad * 0.44, 0, 0, 6.2832);
    ctx.fill();
    ctx.restore();
  }

  /* Eğik gölge: tüm yüz köşeleri zemin düzlemine izdüşürülür, tek birleşik
     yol olarak (alfa yığılması olmadan) bulanık koyu dolgu. */
  function drawShadow(ctx, cam, built) {
    var b = built.v, gz = scene3D.bounds.ground;
    var path = new Path2D();
    var any = false, fi, k;
    for (fi = 0; fi < built.faces.length; fi += 1) {
      var idxs = built.faces[fi].a, n = idxs.length;
      for (k = 0; k < n; k += 1) {
        var base = idxs[k] * 3;
        var h = Math.max(0, b[base + 2] - gz);
        var q = cam.at(b[base] + 0.62 * h, b[base + 1] - 0.30 * h, gz);
        if (k === 0) path.moveTo(q[0], q[1]); else path.lineTo(q[0], q[1]);
      }
      path.closePath();
      any = true;
    }
    if (!any) return;
    ctx.save();
    if ("filter" in ctx) ctx.filter = "blur(2px)";
    ctx.fillStyle = "rgba(2, 5, 11, 0.70)";
    ctx.fill(path);
    ctx.restore();
  }

  /* Önceki neslin yüzeyi: soluk yarı saydam dolgu (morfo hacim farkı). */
  function drawGhostSurface(ctx, cam, built) {
    var b = built.v;
    var path = new Path2D();
    var any = false, fi, k;
    for (fi = 0; fi < built.faces.length; fi += 1) {
      var f = built.faces[fi];
      var nv = cam.dir(f.nx, f.ny, f.nz);
      if (nv[2] >= 0) continue;
      var idxs = f.a, n = idxs.length;
      for (k = 0; k < n; k += 1) {
        var base = idxs[k] * 3;
        var q = cam.at(b[base], b[base + 1], b[base + 2]);
        if (k === 0) path.moveTo(q[0], q[1]); else path.lineTo(q[0], q[1]);
      }
      path.closePath();
      any = true;
    }
    if (!any) return;
    ctx.save();
    ctx.fillStyle = "rgba(150, 174, 210, 0.15)";
    ctx.fill(path);
    ctx.strokeStyle = "rgba(160, 184, 220, 0.26)";
    ctx.lineWidth = 0.7;
    ctx.stroke(path);
    ctx.restore();
  }

  /* Eksen üçlüsü (X burun, Y kanat, Z yukarı) — sol alt köşe. */
  function drawAxes(ctx, W, H, cam) {
    var ox = 44, oy = H - 34, len = 22;
    ctx.save();
    ctx.fillStyle = "rgba(8, 13, 22, 0.58)";
    ctx.strokeStyle = "rgba(72, 96, 132, 0.55)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.rect(22, H - 58, 48, 46);
    ctx.fill();
    ctx.stroke();
    ctx.lineCap = "round";
    ctx.font = "600 9px 'Segoe UI', system-ui, sans-serif";
    function axis(dx, dy, dz, color, label) {
      var v = cam.dir(dx, dy, dz);
      var ex = ox + v[0] * len, ey = oy - v[1] * len;
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(ox, oy);
      ctx.lineTo(ex, ey);
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.fillText(label, ox + v[0] * (len + 8) - 3, oy - v[1] * (len + 8) + 3);
    }
    axis(1, 0, 0, "#ff8577", "X");
    axis(0, 1, 0, "#6fdd93", "Y");
    axis(0, 0, 1, "#74b2ff", "Z");
    ctx.restore();
  }

  function drawHint(ctx, W, H, text) {
    ctx.save();
    ctx.font = "10px 'Segoe UI', system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.fillStyle = "rgba(143, 163, 189, 0.82)";
    ctx.fillText(text, W - 10, H - 9);
    ctx.restore();
  }

  /* Boş/yer tutucu mesh: tuval ortasında bilgilendirici not. */
  function drawCenterNote(ctx, W, H, line1, line2) {
    ctx.save();
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(143, 163, 189, 0.90)";
    ctx.font = "600 13px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(line1, W / 2, H / 2 - 4);
    ctx.fillStyle = "rgba(93, 114, 144, 0.95)";
    ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(line2, W / 2, H / 2 + 16);
    ctx.restore();
  }

  function sizeMeshCanvas() {
    if (!ctx2d || !canvas) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var cssW = canvas.clientWidth || MESH_W;
    var cssH = canvas.clientHeight || Math.round(cssW * MESH_H / MESH_W);
    var bw = Math.max(1, Math.round(cssW * dpr));
    var bh = Math.max(1, Math.round(cssH * dpr));
    if (canvas.width !== bw || canvas.height !== bh) {
      canvas.width = bw;
      canvas.height = bh;
    }
    canvas._meshW = cssW;
    canvas._meshH = cssH;
    canvas._meshDpr = dpr;
  }

  /* Sahnenin tamamını çizen ana 3B render fonksiyonu. */
  function render3D() {
    if (!ctx2d) return;
    var W = canvas._meshW || MESH_W, H = canvas._meshH || MESH_H;
    var dpr = canvas._meshDpr || 1;
    var ctx = ctx2d;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    var bg = ctx.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, "#0c1626");
    bg.addColorStop(0.62, "#0a121f");
    bg.addColorStop(1, "#070c15");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
    var halo = ctx.createRadialGradient(W * 0.5, H * 0.42, 8, W * 0.5, H * 0.42,
      W * 0.62);
    halo.addColorStop(0, "rgba(56, 92, 146, 0.30)");
    halo.addColorStop(0.55, "rgba(32, 54, 92, 0.12)");
    halo.addColorStop(1, "rgba(8, 12, 20, 0)");
    ctx.fillStyle = halo;
    ctx.fillRect(0, 0, W, H);

    var curGen = GEN[idx];
    var curMesh = curGen.mesh || {};
    var curPts = meshPts(curMesh);
    var curEdges = meshEdgeList(curMesh);
    var info = document.getElementById("mesh-info");
    var scene = buildScene3D();
    var built = scene.gens[idx];
    if (!scene.bounds) {
      meshAnim.active = false;
      info.textContent = "Bu nesil için tel kafes verisi yok.";
      drawCenterNote(ctx, W, H, "Bu nesil için 3B yüzey verisi yok",
        "aircraft_mesh.json eksik veya yer tutucu");
      return;
    }
    var cam = makeCamera(W, H);
    var map = function (p) {
      var q = cam.at(p[0], p[1], p[2]);
      return [q[0], q[1]];
    };
    drawFloorGlow(ctx, cam, W);
    drawGround(ctx, cam);
    if (!built) {
      /* Yüzey türetilemedi (ör. eski/yer tutucu stub): kamerayla tel kafes. */
      meshAnim.active = false;
      drawWire(ctx, curMesh, map, "#4fd1c5", 0.95, false, 1.5);
      drawDots(ctx, curMesh, map, "#ffd166", 2.0);
      drawAxes(ctx, W, H, cam);
      drawHint(ctx, W, H, "yüzey türetilemedi — tel kafes");
      if (!curPts.length) {
        info.textContent = "Bu nesil için tel kafes verisi yok.";
        drawCenterNote(ctx, W, H, "Bu nesil için 3B yüzey verisi yok",
          "aircraft_mesh.json eksik veya yer tutucu");
      } else {
        info.textContent = "Gen " + curGen.generation + " · " +
          meshInfoText(curMesh, curPts.length, curEdges.length);
      }
      return;
    }
    meshAnim.active = true;
    var hasPrevGen = multiGen && idx > 0;
    var prevBuilt = hasPrevGen ? scene.gens[idx - 1] : null;
    drawShadow(ctx, cam, built);
    if (prevBuilt) drawGhostSurface(ctx, cam, prevBuilt);

    /* Görünür yüzler: arka yüz eleme + köşe projeksiyonu + gölgeleme. */
    var visible = [], fi, k;
    /* Kokpit camı gövde sırtının üstündedir; painter sıralamasında gövde
       dörtgenlerinin camı örtmemesi için kameraya hafif öncelik verilir. */
    var canopyBias = 0.055 * scene.bounds.radius;
    for (fi = 0; fi < built.faces.length; fi += 1) {
      var f = built.faces[fi];
      var nv = cam.dir(f.nx, f.ny, f.nz);
      if (nv[2] >= -0.0001) continue;               /* arka yüz (kameraya dönük değil) */
      var mat = MATS[f.m] || MATS[0];
      var diff = Math.max(0, nv[0] * LIGHT3D[0] + nv[1] * LIGHT3D[1] +
        nv[2] * LIGHT3D[2]);
      var fill = Math.max(0, nv[0] * FILL3D[0] + nv[1] * FILL3D[1] +
        nv[2] * FILL3D[2]);
      var shade = mat.amb + 0.74 * diff + 0.22 * fill;
      var specD = Math.max(0, nv[0] * HALF3D[0] + nv[1] * HALF3D[1] +
        nv[2] * HALF3D[2]);
      var spec = Math.pow(specD, mat.shin) * mat.spec;
      var rim = Math.pow(1 - Math.min(1, -nv[2]), 2.4) * 0.16;
      var color = rgbStr(
        mat.base[0] * shade + 66 * rim + 255 * spec,
        mat.base[1] * shade + 108 * rim + 255 * spec,
        mat.base[2] * shade + 164 * rim + 255 * spec
      );
      var idxs = f.a, n = idxs.length;
      var xs = [], ys = [], depth = 0;
      for (k = 0; k < n; k += 1) {
        var base = idxs[k] * 3;
        var q = cam.at(built.v[base], built.v[base + 1], built.v[base + 2]);
        xs.push(q[0]); ys.push(q[1]); depth += q[2];
      }
      visible.push({ xs: xs, ys: ys,
        d: depth / n - (f.m === 4 ? canopyBias : 0), c: color });
    }
    /* Ressam algoritması: uzaktan yakına. */
    visible.sort(function (a, b) { return b.d - a.d; });
    ctx.lineJoin = "round";
    for (fi = 0; fi < visible.length; fi += 1) {
      var vf = visible[fi];
      ctx.beginPath();
      ctx.moveTo(vf.xs[0], vf.ys[0]);
      for (k = 1; k < vf.xs.length; k += 1) ctx.lineTo(vf.xs[k], vf.ys[k]);
      ctx.closePath();
      ctx.fillStyle = vf.c;
      ctx.fill();
      ctx.strokeStyle = vf.c;      /* döşemeler arasında ince dikiş boşluğu kalmasın */
      ctx.lineWidth = 0.6;
      ctx.stroke();
    }
    /* Önceki nesil hayalet: gri kesikli iskelet + yüzey (soluk) üstte. */
    if (hasPrevGen) {
      var prevMesh = GEN[idx - 1].mesh || {};
      if (meshPts(prevMesh).length) {
        drawWire(ctx, prevMesh, map, "#9fb4d0", 0.34, true, 1.1);
      }
    }
    /* Aktif nesil tel kafes overlay'i (orijinal 28 nokta / 38 kesim). */
    drawWire(ctx, curMesh, map, "#4fd1c5", 0.34, false, 1.0);
    drawDots(ctx, curMesh, map, "#ffd166", 1.6);
    drawAxes(ctx, W, H, cam);
    drawHint(ctx, W, H, "sürükle: döndür · tekerlek: zoom · çift tık: sıfırla");
    info.textContent = "Gen " + curGen.generation + " · " +
      meshInfoText(curMesh, curPts.length, curEdges.length);
  }

  function drawMesh3D() {
    if (!ctx2d) return;
    sizeMeshCanvas();
    render3D();
  }

  function drawMesh() {
    if (svgMode) {
      if (multiGen) drawMeshMorph(); else drawMeshCanvas();
      return;
    }
    drawMesh3D();
  }

  if (!svgMode && canvas) {
    /* Orbit (sürükle-döndür), tekerlek zoom, çift tık sıfırla. */
    var dragState = null;
    canvas.addEventListener("pointerdown", function (ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      dragState = { x: ev.clientX, y: ev.clientY };
      meshAnim.dragging = true;
      if (canvas.setPointerCapture && ev.pointerId !== undefined) {
        try { canvas.setPointerCapture(ev.pointerId); } catch (err) { /* yok */ }
      }
      canvas.className = "dragging";
      if (ev.preventDefault) ev.preventDefault();
    });
    canvas.addEventListener("pointermove", function (ev) {
      if (!dragState || !meshAnim.dragging) return;
      var dx = ev.clientX - dragState.x, dy = ev.clientY - dragState.y;
      dragState.x = ev.clientX;
      dragState.y = ev.clientY;
      view3D.yaw -= dx * 0.0075;
      view3D.pitch = Math.max(0.06, Math.min(1.35,
        view3D.pitch + dy * 0.006));
      render3D();
    });
    function endDrag(ev) {
      if (!dragState) return;
      dragState = null;
      meshAnim.dragging = false;
      canvas.className = "";
      var nowMs = (window.performance && performance.now) ?
        performance.now() : Date.now();
      meshAnim.idleUntil = nowMs + 1800;
      if (ev && canvas.releasePointerCapture && ev.pointerId !== undefined) {
        try { canvas.releasePointerCapture(ev.pointerId); } catch (err) { /* yok */ }
      }
    }
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener("wheel", function (ev) {
      if (ev.preventDefault) ev.preventDefault();
      var factor = ev.deltaY > 0 ? 0.92 : 1.08;
      view3D.zoom = Math.max(0.55, Math.min(2.2, view3D.zoom * factor));
      render3D();
    }, { passive: false });
    canvas.addEventListener("dblclick", function () {
      view3D.yaw = DEFAULT_YAW;
      view3D.pitch = DEFAULT_PITCH;
      view3D.zoom = 1;
      render3D();
    });
    window.addEventListener("resize", function () {
      sizeMeshCanvas();
      if (meshAnim.active) render3D();
    });
    if (typeof ResizeObserver !== "undefined") {
      try {
        new ResizeObserver(function () {
          sizeMeshCanvas();
          if (meshAnim.active) render3D();
        }).observe(canvas);
      } catch (err) { /* yok */ }
    }
    /* Boştayken yavaş turntable (sürükleme/etkileşimde durur). */
    function tick(now) {
      window.requestAnimationFrame(tick);
      var prevT = meshAnim.last || now;
      var dt = Math.min(0.06, Math.max(0, (now - prevT) / 1000));
      meshAnim.last = now;
      if (!meshAnim.active || meshAnim.dragging) return;
      if (!canvas.clientWidth) return;   /* panel gizli (ör. W5): boşuna çizme */
      if (meshAnim.auto && now >= meshAnim.idleUntil) {
        view3D.yaw += 0.16 * dt;
        render3D();
      }
    }
    if (window.requestAnimationFrame) window.requestAnimationFrame(tick);
  }
  /* Test/görsel doğrulama kancası: window.Mesh3D (jump/setView/state). */
  window.Mesh3D = {
    setView: function (yaw, pitch, zoom) {
      if (num(yaw)) view3D.yaw = yaw;
      if (num(pitch)) view3D.pitch = Math.max(0.06, Math.min(1.35, pitch));
      if (num(zoom)) view3D.zoom = Math.max(0.55, Math.min(2.2, zoom));
      if (!svgMode && meshAnim.active) render3D();
    },
    getView: function () {
      return { yaw: view3D.yaw, pitch: view3D.pitch, zoom: view3D.zoom };
    },
    setAuto: function (on) { meshAnim.auto = !!on; },
    redraw: function () { if (!svgMode) { sizeMeshCanvas(); render3D(); } },
    getState: function () {
      var scene = buildScene3D();
      var built = scene.gens[idx];
      return {
        is3D: !svgMode, active: meshAnim.active,
        surface: !!built, faces: built ? built.faces.length : 0,
        verts: built ? built.v.length / 3 : 0,
        multiGen: multiGen, svgFallback: svgMode
      };
    }
  };
  if (multiGen) {
    /* Statik HTML'den gelen nesil çiplerini bağla (nesil seçici). */
    chipsBox.querySelectorAll(".mesh-chip").forEach(function (b, i) {
      b.addEventListener("click", function () {
        stopPlay();
        setIndex(i);
      });
      chipEls.push(b);
    });
  }

  /* ---- 2. panel: Mermaid blok şeması (CDN yoksa <pre> fallback) ---- */
  function preFallback(title, text) {
    var view = document.getElementById("mermaid-view");
    view.innerHTML = "";
    var pre = document.createElement("pre");
    pre.className = "mmd-pre";
    pre.textContent = title + "\n\n" + text;
    view.appendChild(pre);
  }
  var mmdSeq = 0;
  function renderGraph() {
    var text = MMD[String(GEN[idx].generation)] || MMD[String(idx)] || "";
    if (!text) { preFallback("Bu nesil için mmd verisi yok.", ""); return; }
    if (typeof mermaid === "undefined") {
      preFallback("Mermaid CDN yüklenemedi — ham kaynak gösteriliyor:", text);
      return;
    }
    mmdSeq += 1;
    mermaid.render("evo-mmd-" + mmdSeq, text).then(function (out) {
      document.getElementById("mermaid-view").innerHTML = out.svg;
    }).catch(function () {
      preFallback("Mermaid çizilemedi — ham kaynak gösteriliyor:", text);
    });
  }
  if (typeof mermaid !== "undefined") {
    mermaid.initialize({ startOnLoad: false, theme: "dark" });
  }

  /* ---- SVG yardımcıları ---- */
  var NSVG = "http://www.w3.org/2000/svg";
  function svgEl(tag, attrs, parent, text) {
    var e = document.createElementNS(NSVG, tag);
    Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }

  /* ---- 3. panel: şampiyon iniş — gerçek zaman serisi + uydurma overlay -- */
  var FL = { padL: 46, padR: 14, padT: 16, padB: 34, w: 460, h: 280 };
  function extents() {
    var mx = 1, my = 1;
    GEN.forEach(function (g) {
      (g.flight || []).forEach(function (r) {
        if (num(r.dist)) mx = Math.max(mx, r.dist);
        if (num(r.alt)) my = Math.max(my, r.alt);
      });
    });
    return [mx, my];
  }
  function drawFlightLegacy(note) {
    var svg = document.getElementById("flight-svg");
    svg.textContent = "";
    var l = FL.padL, r = FL.w - FL.padR, t = FL.padT, b = FL.h - FL.padB;
    var pw = r - l, ph = b - t;
    var hasData = GEN.some(function (g) { return (g.flight || []).length > 0; });
    if (note) {
      svgEl("text", { x: l, y: 12, "class": "warn-note" }, svg, note);
    }
    if (!hasData) {
      svgEl("text", { x: FL.w / 2, y: FL.h / 2, "text-anchor": "middle",
        "class": "axis-note" }, svg,
        "champion_flight yalnız .parquet — satır okuma Faz 1'de eklenir");
      return;
    }
    var ex = extents();
    var mx = ex[0], my = ex[1];
    svgEl("line", { x1: l, y1: t, x2: l, y2: b, "class": "axis" }, svg);
    svgEl("line", { x1: l, y1: b, x2: r, y2: b, "class": "axis" }, svg);
    svgEl("text", { x: (l + r) / 2, y: FL.h - 8, "text-anchor": "middle",
      "class": "axis-note" }, svg, "Mesafe (m)");
    svgEl("text", { x: 12, y: (t + b) / 2, "text-anchor": "middle",
      transform: "rotate(-90 12 " + (t + b) / 2 + ")",
      "class": "axis-note" }, svg, "İrtifa (m)");
    [0, 0.5, 1].forEach(function (f) {
      svgEl("text", { x: l - 6, y: b - f * ph + 4, "text-anchor": "end",
        "class": "axis-note" }, svg, String(Math.round(f * my)));
      svgEl("text", { x: l + f * pw, y: b + 14, "text-anchor": "middle",
        "class": "axis-note" }, svg, String(Math.round(f * mx)));
    });
    GEN.forEach(function (g, i) {
      var pts = (g.flight || []).filter(function (rr) {
        return num(rr.dist) && num(rr.alt);
      }).map(function (rr) {
        var x = (l + (rr.dist / mx) * pw).toFixed(1);
        var y = (b - (rr.alt / my) * ph).toFixed(1);
        return x + "," + y;
      }).join(" ");
      if (!pts) return;
      svgEl("polyline", { points: pts, "class": i === idx ?
        "flight-active" : "flight-ghost" }, svg);
    });
    svgEl("text", { x: r, y: t + 2, "text-anchor": "end", "class": "axis-note" },
      svg, "turuncu: aktif nesil · gri: diğer nesiller");
  }

  /* Gerçek mod: irtifa-zaman (üst) + yatay sapma-zaman (alt) alt grafikleri. */
  function hasReal(g) {
    return !!(g.real && g.real.points && g.real.points.length > 1);
  }
  function drawFlightReal() {
    var svg = document.getElementById("flight-svg");
    svg.textContent = "";
    var l = 54, r = FL.w - 12;
    var aT = 30, aB = 124;   /* üst alt grafik: irtifa-zaman */
    var cT = 168, cB = 240;  /* alt alt grafik: yatay sapma-zaman */
    var act = GEN[idx].real;
    var schema = act.schema || {};
    var meta = act.meta || {};
    var tMax = 1, altMax = 1, crAbs = 0;
    GEN.forEach(function (g) {
      if (!hasReal(g)) return;
      (g.real.points || []).forEach(function (p) {
        if (num(p[0])) tMax = Math.max(tMax, p[0]);
        if (num(p[1])) altMax = Math.max(altMax, p[1]);
        if (num(p[2])) crAbs = Math.max(crAbs, Math.abs(p[2]));
      });
    });
    if (crAbs < 0.5) crAbs = 0.5;
    function xT(tt) { return l + (tt / tMax) * (r - l); }
    function yA(v) { return aB - (v / altMax) * (aB - aT); }
    function yC(v) {
      return (cT + cB) / 2 - (v / crAbs) * ((cB - cT) / 2) * 0.88;
    }
    svgEl("text", { x: l, y: 13, "class": "axis-note" }, svg,
      "GERÇEK alanlar: " + (meta.fields || "?") + " · " +
      meta.raw_rows + " satır → " + act.points.length + " nokta (~" +
      Math.round(meta.sample_rate_hz || 0) + " Hz)");
    /* --- üst alt grafik eksenleri --- */
    svgEl("line", { x1: l, y1: aT, x2: l, y2: aB, "class": "axis" }, svg);
    svgEl("line", { x1: l, y1: aB, x2: r, y2: aB, "class": "axis" }, svg);
    svgEl("text", { x: 13, y: (aT + aB) / 2, "text-anchor": "middle",
      transform: "rotate(-90 13 " + (aT + aB) / 2 + ")",
      "class": "axis-note" }, svg, "İrtifa (" + (schema.alt_unit || "?") + ")");
    [0, 0.5, 1].forEach(function (f) {
      svgEl("text", { x: l - 5, y: aB - f * (aB - aT) + 4, "text-anchor": "end",
        "class": "axis-note" }, svg, String(Math.round(f * altMax)));
    });
    svgEl("text", { x: r, y: aT - 4, "text-anchor": "end",
      "class": "axis-note" }, svg,
      "turuncu: GERÇEK · gri kesik: uydurma referans (ölçekli)");
    /* --- uydurma referans overlay (biçim karşılaştırması, ölçekli) --- */
    var ref = GEN[idx].flight || [];
    var refOk = ref.filter(function (rr) { return num(rr.t) && num(rr.alt); });
    if (refOk.length > 1) {
      var rMax = 1;
      refOk.forEach(function (rr) { rMax = Math.max(rMax, rr.alt); });
      var rp = refOk.map(function (rr) {
        var fx = rr.t / refOk[refOk.length - 1].t;
        var fy = aB - 0.45 * (rr.alt / rMax) * (aB - aT);
        return (l + fx * (r - l)).toFixed(1) + "," + fy.toFixed(1);
      }).join(" ");
      svgEl("polyline", { points: rp, "class": "flight-ref" }, svg);
    }
    /* --- gerçek irtifa eğrileri: aktif turuncu, diğerleri hayalet --- */
    GEN.forEach(function (g, i) {
      if (!hasReal(g)) return;
      var ptsStr = g.real.points.filter(function (p) {
        return num(p[0]) && num(p[1]);
      }).map(function (p) {
        return xT(p[0]).toFixed(1) + "," + yA(p[1]).toFixed(1);
      }).join(" ");
      if (!ptsStr) return;
      svgEl("polyline", { points: ptsStr, "class": i === idx ?
        "flight-active" : "flight-ghost" }, svg);
    });
    /* --- alt alt grafik: yatay sapma --- */
    svgEl("text", { x: 13, y: (cT + cB) / 2, "text-anchor": "middle",
      transform: "rotate(-90 13 " + (cT + cB) / 2 + ")",
      "class": "axis-note" }, svg, "Yatay sapma (m)");
    if (schema.cross) {
      svgEl("line", { x1: l, y1: cT, x2: l, y2: cB, "class": "axis" }, svg);
      svgEl("line", { x1: l, y1: cB, x2: r, y2: cB, "class": "axis" }, svg);
      svgEl("line", { x1: l, y1: yC(0), x2: r, y2: yC(0),
        "class": "zero-line" }, svg);
      [[-1, -crAbs], [0, 0], [1, crAbs]].forEach(function (tick) {
        svgEl("text", { x: l - 5, y: yC(tick[1]) + 4, "text-anchor": "end",
          "class": "axis-note" }, svg, tick[1].toFixed(1));
      });
      GEN.forEach(function (g, i) {
        if (!hasReal(g)) return;
        var ptsStr = g.real.points.filter(function (p) {
          return num(p[0]) && num(p[2]);
        }).map(function (p) {
          return xT(p[0]).toFixed(1) + "," + yC(p[2]).toFixed(1);
        }).join(" ");
        if (!ptsStr) return;
        svgEl("polyline", { points: ptsStr, "class": i === idx ?
          "flight-active" : "flight-ghost" }, svg);
      });
      svgEl("text", { x: r, y: cT - 4, "text-anchor": "end",
        "class": "axis-note" }, svg,
        "iniş anı sapması: " + (function () {
          var last = act.points[act.points.length - 1];
          return num(last[2]) ? last[2].toFixed(1) + " m" : "—";
        })());
    } else {
      svgEl("text", { x: (l + r) / 2, y: (cT + cB) / 2,
        "text-anchor": "middle", "class": "axis-note" }, svg,
        "yatay sapma alanı bulunamadı (alanlar: " + (meta.fields || "?") + ")");
    }
    /* --- ortak zaman ekseni --- */
    [0, 0.5, 1].forEach(function (f) {
      svgEl("text", { x: l + f * (r - l), y: cB + 16, "text-anchor": "middle",
        "class": "axis-note" }, svg, String(Math.round(f * tMax)) + " s");
    });
    svgEl("text", { x: (l + r) / 2, y: FL.h - 8, "text-anchor": "middle",
      "class": "axis-note" }, svg, "Zaman (sn) — tam görev");
  }
  function drawFlight() {
    if (hasReal(GEN[idx])) { drawFlightReal(); return; }
    var note = GEN[idx].mode === "real" ?
      "GERÇEK champion_flight dosyası yok — uydurma referans gösteriliyor" :
      null;
    drawFlightLegacy(note);
  }

  /* ---- 4. panel: performans — gerçek mod (yığın + RCA + nesil eğrisi) --- */
  var PF = { padL: 46, padR: 52, padT: 20, padB: 34, w: 460, h: 280 };
  function badge() {
    var m = GEN[idx].metrics || {};
    var s = num(m.full_success_rate) ?
      "%" + Math.round(100 * m.full_success_rate) : "—";
    var g = num(m.max_g_p99) ? m.max_g_p99.toFixed(1) : "—";
    return "Gen " + GEN[idx].generation + " · başarı " + s + " · max G " + g;
  }
  function drawPerfLegacy() {
    var svg = document.getElementById("perf-svg");
    svg.textContent = "";
    var l = PF.padL, r = PF.w - PF.padR, t = PF.padT, b = PF.h - PF.padB;
    var pw = r - l, ph = b - t;
    var n = GEN.length;
    function gx(i) { return n === 1 ? l + pw / 2 : l + (i / (n - 1)) * pw; }
    function ySucc(v) { return b - v * ph; }
    var gMax = 0;
    GEN.forEach(function (g) {
      var v = (g.metrics || {}).max_g_p99;
      if (num(v)) gMax = Math.max(gMax, v);
    });
    if (!gMax) gMax = 1;
    function yG(v) { return t + (v / gMax) * ph; } /* ters eksen: 0 üstte */
    svgEl("line", { x1: l, y1: t, x2: l, y2: b, "class": "axis" }, svg);
    svgEl("line", { x1: l, y1: b, x2: r, y2: b, "class": "axis" }, svg);
    svgEl("line", { x1: r, y1: t, x2: r, y2: b, "class": "axis" }, svg);
    [0, 0.5, 1].forEach(function (f) {
      svgEl("text", { x: l - 6, y: b - f * ph + 4, "text-anchor": "end",
        "class": "axis-note" }, svg, "%" + Math.round(f * 100));
      svgEl("text", { x: r + 6, y: t + f * ph + 4, "class": "axis-note" }, svg,
        (gMax * f).toFixed(1) + " g");
    });
    svgEl("text", { x: (l + r) / 2, y: PF.h - 8, "text-anchor": "middle",
      "class": "axis-note" }, svg, "Nesil");
    var succ = [], gser = [];
    GEN.forEach(function (g, i) {
      var m = g.metrics || {};
      var on = i === idx ? " dot-on" : "";
      if (num(m.full_success_rate)) {
        succ.push(gx(i).toFixed(1) + "," +
          ySucc(m.full_success_rate).toFixed(1));
        svgEl("circle", { cx: gx(i).toFixed(1),
          cy: ySucc(m.full_success_rate).toFixed(1), r: 3.2,
          "class": "dot-succ" + on }, svg);
      }
      if (num(m.max_g_p99)) {
        gser.push(gx(i).toFixed(1) + "," + yG(m.max_g_p99).toFixed(1));
        svgEl("circle", { cx: gx(i).toFixed(1),
          cy: yG(m.max_g_p99).toFixed(1), r: 3.2, "class": "dot-g" + on }, svg);
      }
      if (n <= 16) svgEl("text", { x: gx(i).toFixed(1), y: b + 14,
        "text-anchor": "middle", "class": "axis-note" }, svg,
        String(g.generation));
    });
    if (succ.length > 1) svgEl("polyline", { points: succ.join(" "),
      "class": "succ-line" }, svg);
    if (gser.length > 1) svgEl("polyline", { points: gser.join(" "),
      "class": "g-line" }, svg);
    svgEl("line", { x1: gx(idx).toFixed(1), y1: t, x2: gx(idx).toFixed(1),
      y2: b, "class": "cursor" }, svg);
    svgEl("text", { x: l, y: t - 6, "class": "axis-note" }, svg,
      "yeşil: tam başarı ↑ · kırmızı: max G p99 (ters eksen)");
    svgEl("text", { x: r, y: t - 6, "text-anchor": "end",
      "class": "axis-note" }, svg, badge());
  }
  function drawPerfReal() {
    var svg = document.getElementById("perf-svg");
    svg.textContent = "";
    var l = 46, r = PF.w - 30;
    var m = GEN[idx].metrics || {};
    /* 1) sonuç dağılım yığını çubuğu (metrics.json gerçek oranları) */
    var by0 = 18, by1 = 40;
    var full = num(m.full_success_rate) ? m.full_success_rate : 0;
    var part = num(m.partial_success_rate) ? m.partial_success_rate : 0;
    var crash = num(m.crash_rate) ? m.crash_rate : 0;
    var other = Math.max(0, 1 - full - part - crash);
    var segs = [
      ["tam", full, "#34d399"], ["kısmi", part, "#fbbf24"],
      ["kaza", crash, "#f87171"], ["diğer başarısız", other, "#55617a"],
    ];
    var x = l;
    segs.forEach(function (s) {
      if (s[1] <= 0) return;
      var w = (r - l) * s[1];
      svgEl("rect", { x: x.toFixed(1), y: by0, width: w.toFixed(1),
        height: (by1 - by0).toFixed(1), fill: s[2], stroke: "#0e1420",
        "stroke-width": 1 }, svg);
      if (s[1] >= 0.12) {
        svgEl("text", { x: (x + w / 2).toFixed(1), y: (by0 + by1) / 2 + 4,
          "text-anchor": "middle", "font-size": "11", "font-weight": "600",
          fill: "#0e1420" }, svg, "%" + Math.round(100 * s[1]));
      }
      x += w;
    });
    svgEl("text", { x: l, y: by1 + 13, "class": "axis-note" }, svg,
      segs.map(function (s) {
        return s[0] + " %" + Math.round(100 * s[1]);
      }).join(" · ") + "  (GERÇEK success_rate)");
    /* 2) istatistik rozetleri */
    var chips = [];
    if (num(m.max_g_p99)) {
      chips.push("max G p99 " + m.max_g_p99.toFixed(2) + " g");
    }
    if (num(m.tailstrike_rate)) {
      chips.push("tailstrike %" + (100 * m.tailstrike_rate).toFixed(1));
    }
    if (m.plateau && typeof m.plateau.detected === "boolean") {
      chips.push("plateau: " + (m.plateau.detected ? "evet" : "hayır"));
    }
    svgEl("text", { x: l, y: 66, "class": "axis-note" }, svg,
      chips.join(" · "));
    /* 3) RCA dağılımı (varsa) */
    var rca = m.rca || {};
    var rows = [];
    (rca.physical || []).sort().forEach(function (lab) {
      rows.push([lab, "fiziksel"]);
    });
    (rca.control || []).sort().forEach(function (lab) {
      rows.push([lab, "kontrol"]);
    });
    svgEl("text", { x: l, y: 82, "class": "axis-note" }, svg,
      "RCA dağılımı — turuncu: fiziksel · mavi: kontrol");
    if (!rows.length) {
      svgEl("text", { x: l, y: 98, "class": "axis-note" }, svg,
        "RCA kaydı yok");
    }
    var maxCount = 1;
    var agg = {};
    rows.forEach(function (item) {
      var key = item[1] + ":" + item[0];
      agg[key] = (agg[key] || 0) + 1;
      maxCount = Math.max(maxCount, agg[key]);
    });
    var keys = Object.keys(agg).sort().slice(0, 6);
    keys.forEach(function (key, i) {
      var kind = key.split(":")[0];
      var lab = key.slice(kind.length + 1);
      var count = agg[key];
      var yy = 92 + i * 15;
      var shown = lab.length > 28 ? lab.slice(0, 27) + "…" : lab;
      var bar = svgEl("text", { x: l, y: yy, "class": "axis-note" }, svg,
        shown);
      var tip = document.createElementNS(NSVG, "title");
      tip.textContent = lab + " (" + kind + ") ×" + count;
      bar.appendChild(tip);
      var bw = ((r - l - 60) * count / maxCount).toFixed(1);
      svgEl("rect", { x: (l + 160).toFixed(1), y: (yy - 8).toFixed(1),
        width: bw, height: 9, rx: 2,
        fill: kind === "fiziksel" ? "#ff9f5a" : "#60a5fa" }, svg);
      svgEl("text", { x: (l + 164 + Number(bw)).toFixed(1), y: yy,
        "class": "axis-note" }, svg, "×" + count);
    });
    if (Object.keys(agg).length > 6) {
      svgEl("text", { x: l, y: 92 + 6 * 15, "class": "axis-note" }, svg,
        "+" + (Object.keys(agg).length - 6) + " RCA daha…");
    }
    /* 4) nesil-arası eğri (tek nesilde tek nokta + bekleniyor notu) */
    var ct = 180, cb = 246;
    svgEl("line", { x1: l, y1: ct, x2: l, y2: cb, "class": "axis" }, svg);
    svgEl("line", { x1: l, y1: cb, x2: r, y2: cb, "class": "axis" }, svg);
    svgEl("text", { x: r, y: ct - 4, "text-anchor": "end",
      "class": "axis-note" }, svg,
      "yeşil: tam başarı ↑ · kırmızı: max G p99 (ters eksen)");
    var n = GEN.length;
    function gx(i) {
      return n === 1 ? (l + r) / 2 : l + (i / (n - 1)) * (r - l);
    }
    var gMax = 0;
    GEN.forEach(function (g) {
      var v = (g.metrics || {}).max_g_p99;
      if (num(v)) gMax = Math.max(gMax, v);
    });
    if (!gMax) gMax = 1;
    function yS(v) { return cb - v * (cb - ct); }
    function yG(v) { return ct + (v / gMax) * (cb - ct); }
    var succ = [], gser = [];
    GEN.forEach(function (g, i) {
      var mm = g.metrics || {};
      var on = i === idx ? " dot-on" : "";
      if (num(mm.full_success_rate)) {
        succ.push(gx(i).toFixed(1) + "," + yS(mm.full_success_rate).toFixed(1));
        svgEl("circle", { cx: gx(i).toFixed(1),
          cy: yS(mm.full_success_rate).toFixed(1), r: 3.2,
          "class": "dot-succ" + on }, svg);
      }
      if (num(mm.max_g_p99)) {
        gser.push(gx(i).toFixed(1) + "," + yG(mm.max_g_p99).toFixed(1));
        svgEl("circle", { cx: gx(i).toFixed(1),
          cy: yG(mm.max_g_p99).toFixed(1), r: 3.2, "class": "dot-g" + on }, svg);
      }
      if (n <= 16) {
        svgEl("text", { x: gx(i).toFixed(1), y: cb + 15,
          "text-anchor": "middle", "class": "axis-note" }, svg,
          "Gen " + g.generation);
      }
    });
    if (succ.length > 1) {
      svgEl("polyline", { points: succ.join(" "), "class": "succ-line" }, svg);
    }
    if (gser.length > 1) {
      svgEl("polyline", { points: gser.join(" "), "class": "g-line" }, svg);
    }
    if (n === 1) {
      var mc = GEN[0].metrics || {};
      svgEl("text", { x: (l + r) / 2, y: ct + 14, "text-anchor": "middle",
        "class": "warn-note" }, svg,
        "Gen 1 bekleniyor — nesil-arası eğri en az 2 nesilde çizilir");
      if (num(mc.full_success_rate)) {
        svgEl("text", { x: (gx(0) + 7).toFixed(1),
          y: (yS(mc.full_success_rate) - 5).toFixed(1),
          "class": "axis-note" }, svg,
          "%" + Math.round(100 * mc.full_success_rate));
      }
      if (num(mc.max_g_p99)) {
        svgEl("text", { x: (gx(0) + 7).toFixed(1),
          y: (yG(mc.max_g_p99) + 4).toFixed(1), "class": "axis-note" }, svg,
          mc.max_g_p99.toFixed(2) + " g");
      }
    }
  }
  function drawPerf() {
    if (GEN[idx].mode === "real") { drawPerfReal(); return; }
    drawPerfLegacy();
  }

  /* ---- senkronizasyon: slider + Oynat/Duraklat (setInterval) ---- */
  function setIndex(i) {
    idx = Math.max(0, Math.min(N - 1, i));
    slider.value = String(idx);
    var wallNote = "";
    if (typeof GEN[idx].wall_s === "number" && isFinite(GEN[idx].wall_s)) {
      wallNote = " · süre " + GEN[idx].wall_s.toFixed(1).replace(".", ",") + " sn";
    }
    label.textContent = "Gen " + GEN[idx].generation +
      " · " + (idx + 1) + "/" + N + wallNote;
    var badgeMesh = document.getElementById("badge-mesh");
    var badgeGraph = document.getElementById("badge-graph");
    if (badgeMesh) badgeMesh.hidden = !GEN[idx].mesh_placeholder;
    if (badgeGraph) badgeGraph.hidden = !GEN[idx].graph_placeholder;
    chipEls.forEach(function (chip, ci) {
      chip.className = ci === idx ? "mesh-chip active" : "mesh-chip";
    });
    drawMesh();
    drawFlight();
    drawPerf();
    renderGraph();
  }
  var playPeriod = PERIOD_MS;
  function stopPlay() {
    if (timer) { clearInterval(timer); timer = null; }
    btn.textContent = "Oynat";
    if (btnMesh) btnMesh.textContent = "▶ Oynat (0.6 sn/nesil)";
  }
  function startPlay(period) {
    stopPlay();
    playPeriod = period;
    timer = setInterval(function () { setIndex((idx + 1) % N); }, period);
    btn.textContent = "Duraklat";
    if (btnMesh) btnMesh.textContent = "⏸ Duraklat";
  }
  /* İki oynatma hızı: altta genel 1.2 sn/nesil; panel1'de 0.6 sn/nesil
     (çoklu-nesil morf). Farklı hızda düğmeye basmak o hızda yeniden başlatır. */
  function togglePlay(period) {
    if (timer && playPeriod === period) { stopPlay(); return; }
    startPlay(period);
  }
  slider.addEventListener("input", function () {
    setIndex(Number(slider.value));
  });
  btn.addEventListener("click", function () { togglePlay(PERIOD_MS); });
  if (btnMesh) {
    btnMesh.addEventListener("click", function () {
      togglePlay(MESH_PERIOD_MS);
    });
  }
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowRight") setIndex(idx + 1);
    if (ev.key === "ArrowLeft") setIndex(idx - 1);
  });
  setIndex(0);
})();
"""


@dataclass(slots=True)
class PlayerBuilder:
    """Snapshot paketlerini tek sayfalık HTML oynatıcıya derleyen sınıf.

    Attributes:
        snapshots_root: A8 çıktısı ``gen_NNN`` paketlerinin kök dizini
            (plan.md §14.2: ``evolution_snapshots/`` — A9 salt okur).
    """

    snapshots_root: Path = Path("evolution_snapshots")

    def collect(self) -> list[dict[str, Any]]:
        """Tüm ``gen_*`` paketlerini okuyup nesil payload'larına paketler.

        Her payload sözlüğü::

            {
                "generation": int,          # manifest (yoksa dizin numarası)
                "directory": str,           # gen_NNN dizin adı
                "manifest": dict,           # snapshot_manifest.json (yoksa minimum)
                "metrics": dict,            # metrics.json — zorunlu
                "mesh": dict,               # aircraft_mesh.json (yoksa boş kafes)
                "mmd": str,                 # autopilot_graph.mmd metni (yoksa "")
                "flight_rows": list[dict],  # champion_flight.jsonl satırları
                "flight_source": str,       # "jsonl" | "parquet" | "yok"
            }

        Parquet notu: ``champion_flight`` için yalnızca ``.parquet`` varsa
        satırlar ``[]`` bırakılır ve ``flight_source="parquet"`` döner; pyarrow
        ile okuma Faz 1'de eklenecek (yalnız-stdlib kuralı). ``metrics.json``
        eksik/bozuk nesiller ise uydurma boş metriklerle doldurulmak yerine
        stderr uyarısıyla tamamen atlanır.

        Returns:
            Dizin adına göre artan sırada nesil payload sözlükleri.

        Raises:
            FileNotFoundError: ``snapshots_root`` dizini hiç yoksa.
        """
        root = self.snapshots_root
        if not root.is_dir():
            raise FileNotFoundError(f"Snapshot kök dizini bulunamadı: {root.resolve()}")
        payloads: list[dict[str, Any]] = []
        gen_dirs = sorted(
            p for p in root.iterdir() if p.is_dir() and p.name.startswith("gen_")
        )
        for gen_dir in gen_dirs:
            metrics = self._load_metrics(gen_dir)
            if metrics is None:
                print(
                    f"UYARI: {gen_dir.name}/metrics.json yok/bozuk — "
                    "nesil timelapse'e alınmadı.",
                    file=sys.stderr,
                )
                continue
            manifest = self._load_manifest(gen_dir, metrics)
            rows, source = self._load_flight(gen_dir, manifest)
            payloads.append(
                {
                    "generation": int(
                        manifest.get("generation", _dir_number(gen_dir))
                    ),
                    "directory": gen_dir.name,
                    "manifest": manifest,
                    "metrics": metrics,
                    "mesh": self._load_mesh(gen_dir),
                    "mmd": self._load_mmd(gen_dir),
                    "flight_rows": rows,
                    "flight_source": source,
                    # Eski (legacy) yol: uydurma/demo şemasında çizim yapılır.
                    "mode": "demo",
                    "real": None,
                    "mesh_placeholder": False,
                    "graph_placeholder": False,
                }
            )
        return payloads

    def build(self, out_path: Path) -> Path:
        """Payload'ları ``HTML_TEMPLATE``'e gömüp tek sayfalık HTML yazar.

        Gömme biçimi: metrikler + tel kafes + uçuş satırları
        ``<script id="evo-data" type="application/json">`` bloğuna; her neslin
        Mermaid metni ayrı ``data-mmd`` özniteliklerine gider. ``out_path``
        uzantılıysa dosya yolu, değilse dizin sayılır (dizine ``index.html``
        yazılır).

        Args:
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).

        Returns:
            Yazılan HTML dosyasının gerçek yolu.

        Raises:
            ValueError: Hiç uygun nesil payload'ı toplanamadıysa.
        """
        payloads = self.collect()
        return self._render_and_write(payloads, out_path, _LEGACY_SOURCE_LABEL)

    def build_from_run(
        self, run_dir: Path, out_path: Path
    ) -> tuple[Path, list[dict[str, Any]]]:
        """GERÇEK koşum kökünden oynatıcı üretir; rapor için payload döner.

        Args:
            run_dir: Koşum çıktı kökü (ör. ``artifacts/gen0_run``); altındaki
                ``gen_NNN`` paketleri manifest üzerinden keşfedilir.
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).

        Returns:
            ``(yazılan HTML yolu, nesil payload sözlükleri)``.

        Raises:
            FileNotFoundError: ``run_dir`` dizini yoksa.
            ValueError: Geçerli hiçbir nesil payload'ı toplanamadıysa.
        """
        payloads = self.collect_from_run(run_dir)
        if not payloads:
            raise ValueError(
                f"{run_dir} altında timelapse'e alınabilir gen_NNN paketi yok"
            )
        source = f"{run_dir} (GERÇEK koşum — orchestrator run-gen0)"
        return self._render_and_write(payloads, out_path, source), payloads

    def collect_from_runs(
        self, run_dirs: Sequence[Path]
    ) -> list[dict[str, Any]]:
        """Birden çok gerçek koşum kökünü BİRLEŞTİRİP payload listesi döner.

        5-nesil tasarım-evrimi animasyonunun veri kaynağıdır: her kök
        ``collect_from_run`` ile okunur, payload'lar nesil numarasına göre
        artan sıralanır ve tek HTML'e gömülür. Aynı nesil numarası iki kökte
        de bulunursa İLK kökteki payload kullanılır ve Türkçe uyarı basılır
        (deterministik birleşim; sonradan gelen kök sessizce ezmez).

        Args:
            run_dirs: Koşum çıktı kökleri (``--from-run`` birden çok kez).

        Returns:
            Nesil numarasına göre artan payload sözlükleri; manifesti/
            bütünlüğü/metrikleri bozuk paketler ``collect_from_run`` kuralları
            gereği Türkçe uyarıyla düşer.

        Raises:
            FileNotFoundError: Köklerden herhangi biri dizin değilse (ilk
                hatada).
        """
        merged: list[dict[str, Any]] = []
        seen: set[int] = set()
        for run_dir in run_dirs:
            for payload in self.collect_from_run(run_dir):
                gen = int(payload["generation"])
                if gen in seen:
                    print(
                        f"UYARI: {run_dir}/{payload['directory']} nesil {gen} "
                        "birleşik listede zaten var — ilk kökteki veri "
                        "kullanılıyor.",
                        file=sys.stderr,
                    )
                    continue
                seen.add(gen)
                merged.append(payload)
        merged.sort(key=lambda p: (int(p["generation"]), str(p["directory"])))
        return merged

    def build_from_runs(
        self, run_dirs: Sequence[Path], out_path: Path
    ) -> tuple[Path, list[dict[str, Any]]]:
        """Birden çok gerçek koşum kökünü TEK oynatıcıda birleştirir.

        Çoklu kök verildiğinde oynatıcı çok-nesil moda geçer: panel1'de nesil
        seçici + 0.6 sn/nesil oynatma + CSS geçişli kanat morfu etkinleşir
        (gömülü JS ``GEN.length > 1`` dalı). Tek kök verildiğinde
        ``build_from_run`` davranışı aynen korunur.

        Args:
            run_dirs: Koşum çıktı kökleri (ör. ``artifacts/gen0_run``,
                ``artifacts/gen1_run``, ...).
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).

        Returns:
            ``(yazılan HTML yolu, birleşik nesil payload sözlükleri)``.

        Raises:
            FileNotFoundError: Köklerden biri dizin değilse.
            ValueError: Hiçbir kökten geçerli nesil payload'ı toplanamadıysa.
        """
        payloads = self.collect_from_runs(run_dirs)
        if not payloads:
            raise ValueError(
                "Verilen koşum köklerinde timelapse'e alınabilir gen_NNN "
                "paketi yok: " + ", ".join(str(d) for d in run_dirs)
            )
        source = (
            " + ".join(str(d) for d in run_dirs)
            + f" (GERÇEK koşum — {len(payloads)} nesil birleşik)"
        )
        return self._render_and_write(payloads, out_path, source), payloads

    def _render_and_write(
        self, payloads: list[dict[str, Any]], out_path: Path, source_label: str
    ) -> Path:
        """Payload'ları şablona gömüp yazar (``build``/``build_from_run`` ortak).

        Args:
            payloads: ``collect``/``collect_from_run`` çıktısı nesil payload'ları.
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).
            source_label: Üst bilgiye yazılan veri kaynağı etiketi.

        Returns:
            Yazılan HTML dosyasının gerçek yolu.

        Raises:
            ValueError: Hiç uygun nesil payload'ı toplanamadıysa.
        """
        if not payloads:
            raise ValueError("Timelapse için en az bir nesil snapshot gerekli")
        data: list[dict[str, Any]] = []
        for p in payloads:
            entry: dict[str, Any] = {
                "generation": p["generation"],
                "metrics": p["metrics"],
                "mesh": p["mesh"],
                "flight": p["flight_rows"],
                "mode": p.get("mode", "demo"),
                "real": p.get("real"),
                "mesh_placeholder": bool(p.get("mesh_placeholder")),
                "graph_placeholder": bool(p.get("graph_placeholder")),
            }
            # 3B panel yüzeyi: mesh JSON'dan deterministik türetim (mesh'in
            # kendisi değişmez; iskelet sayısal değilse/eksikse alan eklenmez).
            surf = derive_surface(p.get("mesh"))
            if surf is not None:
                entry["surf"] = surf
            wall = p.get("wall_s")
            if (
                isinstance(wall, (int, float))
                and not isinstance(wall, bool)
                and math.isfinite(float(wall))
            ):
                entry["wall_s"] = float(wall)
            data.append(entry)
        # "</" kaçışı: JSON'un <script> bloğunu erken kapatmasını engeller.
        data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

        attrs: list[str] = []
        for p in payloads:
            esc = escape(p["mmd"], quote=True).replace("\r", "").replace("\n", "&#10;")
            attrs.append(
                f'<div class="mmd-src" data-gen="{p["generation"]}" '
                f'data-mmd="{esc}"></div>'
            )

        # Çok-nesil mod: panel1 nesil seçici çipleri statik HTML'de yazılır.
        # Tek-nesilde boş bırakılır — davranış değişmez (geriye uyum).
        # Kanıt değeri: çipler index.html kaynağında doğrudan sayılabilir.
        chips: list[str] = (
            [
                f'<button type="button" class="mesh-chip" data-idx="{i}">'
                f"Gen {escape(str(p['generation']), quote=True)}</button>"
                for i, p in enumerate(payloads)
            ]
            if len(payloads) > 1
            else []
        )

        html_text = (
            HTML_TEMPLATE
            .replace("%%MERMAID_CDN%%", MERMAID_CDN_URL)
            .replace("%%BUILD_STAMP%%", _utc_stamp())
            .replace("%%SOURCE_LABEL%%", escape(source_label, quote=True))
            .replace("%%GEN_MAX%%", str(len(payloads) - 1))
            .replace("%%MESH_CHIPS%%", "".join(chips))
            .replace("%%MMD_ATTRS%%", "\n".join(attrs))
            .replace("%%APP_JS%%", APP_JS.rstrip())
            .replace("%%EVO_DATA%%", data_json)
        )

        target = out_path if out_path.suffix else out_path / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html_text, encoding="utf-8")
        return target

    # ------------------------------------------------------------------ okuma

    def _load_metrics(self, gen_dir: Path) -> dict[str, Any] | None:
        """``metrics.json`` okur; yoksa/bozuksa ``None`` döner (nesil atlanır)."""
        path = gen_dir / _METRICS_NAME
        if not path.is_file():
            return None
        loaded: Any = _safe_json(path)
        if isinstance(loaded, dict):
            return loaded
        print(f"UYARI: {gen_dir.name}/metrics.json bozuk.", file=sys.stderr)
        return None

    def _load_manifest(
        self, gen_dir: Path, metrics: dict[str, Any]
    ) -> dict[str, Any]:
        """Manifest okur; yoksa ``metrics.json``'dan minimum sözlük kurar."""
        loaded: Any = _safe_json(gen_dir / _MANIFEST_NAME)
        if isinstance(loaded, dict):
            return loaded
        print(
            f"UYARI: {gen_dir.name} manifest yok — minimum manifest kuruldu.",
            file=sys.stderr,
        )
        return {
            "generation": metrics.get("generation", _dir_number(gen_dir)),
            "files": {
                "aircraft_mesh": _MESH_NAME,
                "autopilot_graph": _GRAPH_NAME,
                "champion_flight": _FLIGHT_JSONL_NAME,
                "metrics": _METRICS_NAME,
            },
            "sha256": "",
            "created_utc": None,
        }

    def _load_mesh(self, gen_dir: Path) -> dict[str, Any]:
        """``aircraft_mesh.json`` okur; yoksa/bozuksa boş tel kafes döner."""
        loaded: Any = _safe_json(gen_dir / _MESH_NAME)
        if isinstance(loaded, dict):
            return loaded
        print(
            f"UYARI: {gen_dir.name}/aircraft_mesh.json yok/bozuk — "
            "boş tel kafes kullanılacak.",
            file=sys.stderr,
        )
        return {"points": [], "edges": []}

    def _load_mmd(self, gen_dir: Path) -> str:
        """``autopilot_graph.mmd`` metnini okur; yoksa boş string döner."""
        path = gen_dir / _GRAPH_NAME
        if not path.is_file():
            print(
                f"UYARI: {gen_dir.name}/autopilot_graph.mmd yok — panel boş.",
                file=sys.stderr,
            )
            return ""
        return path.read_text(encoding="utf-8")

    def _load_flight(
        self, gen_dir: Path, manifest: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], str]:
        """Şampiyon uçuş kaydını okur; kaynağı ``"jsonl"|"parquet"|"yok"`` döner.

        Önce manifestin bildirdiği dosya adı, sonra standart adlar denenir.
        ``.jsonl`` satır satır okunur; yalnızca ``.parquet`` varsa satırlar
        ``[]`` bırakılır — pyarrow okuması Faz 1'de eklenecek (yalnız-stdlib
        kuralı) ve panelde açıklayıcı metin gösterilir.
        """
        files = manifest.get("files")
        candidates: list[Path] = []
        declared = files.get("champion_flight") if isinstance(files, dict) else None
        if isinstance(declared, str) and declared:
            candidates.append(gen_dir / Path(declared).name)
        candidates.append(gen_dir / _FLIGHT_JSONL_NAME)
        candidates.append(gen_dir / _FLIGHT_PARQUET_NAME)
        for path in candidates:
            if not path.is_file():
                continue
            if path.suffix.lower() == ".jsonl":
                return _read_jsonl_rows(path), "jsonl"
            print(
                f"UYARI: {gen_dir.name} şampiyon uçuş .parquet — satır okuma "
                "Faz 1'de (pyarrow); panel boş gösterilecek.",
                file=sys.stderr,
            )
            return [], "parquet"
        return [], "yok"

    # ------------------------------------------------------- gerçek koşum (--from-run)

    def collect_from_run(self, run_dir: Path) -> list[dict[str, Any]]:
        """GERÇEK koşum kökündeki ``gen_NNN`` paketlerini manifestle keşfeder.

        Keşif ve yol çözümü A8 okuma API'siyledir (
        ``snapshots.reader.load_manifest`` + ``resolve_manifest_paths``);
        bütünlük ``verify_hashes`` ile yeniden hesaplanır. Manifesti okunamayan,
        bütünlüğü bozulan veya ``metrics.json``'u okunamayan paket **Türkçe
        uyarıyla tamamen atlanır** (uydurma veriyle doldurulmaz).

        Payload alanları ``collect()`` ile ortaktır; gerçek koşuma özgü olanlar::

            "mode": "real"
            "real": {"schema": {...}, "points": [[t, alt, cross]...],
                     "meta": {...}} | None
            "flight": list[dict]     # uydurma referans (overlay karşılaştırma)
            "mesh_placeholder": bool
            "graph_placeholder": bool

        Args:
            run_dir: Koşum çıktı kökü (ör. ``artifacts/gen0_run``).

        Returns:
            Dizin adına göre artan sırada nesil payload sözlükleri.

        Raises:
            FileNotFoundError: ``run_dir`` dizini hiç yoksa.
        """
        if not run_dir.is_dir():
            raise FileNotFoundError(
                f"Koşum kök dizini bulunamadı: {run_dir.resolve()}"
            )
        payloads: list[dict[str, Any]] = []
        gen_dirs = sorted(
            p for p in run_dir.iterdir()
            if p.is_dir() and p.name.startswith("gen_")
        )
        for gen_dir in gen_dirs:
            try:
                manifest: ManifestDict = load_manifest(gen_dir)
                report = verify_hashes(gen_dir)
                paths = resolve_manifest_paths(manifest, gen_dir)
            except (OSError, TypeError, ValueError) as exc:
                print(
                    f"UYARI: {gen_dir.name} paketi atlandı "
                    f"(manifest/bütünlük hatası: {exc})",
                    file=sys.stderr,
                )
                continue
            if not report.valid:
                print(
                    f"UYARI: {gen_dir.name} paketi atlandı — SHA-256 bütünlüğü "
                    f"bozuk (eksik {len(report.missing)}, şüpheli "
                    f"{len(report.broken)} dosya).",
                    file=sys.stderr,
                )
                continue
            metrics = self._read_run_metrics(paths)
            if metrics is None:
                print(
                    f"UYARI: {gen_dir.name}/metrics.json yok/bozuk — "
                    "nesil timelapse'e alınmadı.",
                    file=sys.stderr,
                )
                continue
            mesh, mesh_placeholder = self._read_run_mesh(gen_dir, paths)
            mmd, graph_placeholder = self._read_run_mmd(gen_dir, paths)
            rows = self._read_run_flight(gen_dir, paths)
            real = _extract_real_series(rows) if rows else None
            if rows and real is None:
                print(
                    f"UYARI: {gen_dir.name} champion_flight satırlarında "
                    "tanınan zaman/irtifa alanı yok — gerçek seri kullanılmayacak.",
                    file=sys.stderr,
                )
            payloads.append(
                {
                    "generation": int(manifest["generation"]),
                    "directory": gen_dir.name,
                    "manifest": dict(manifest),
                    "metrics": metrics,
                    "mesh": mesh,
                    "mmd": mmd,
                    # Uydurma referans: gerçek eğriyle biçim karşılaştırması.
                    "flight_rows": _demo_flight_rows(
                        min(int(manifest["generation"]), _DEMO_GENERATIONS - 1)
                    ),
                    "flight_source": "jsonl" if rows else "yok",
                    "mode": "real",
                    "real": real,
                    "mesh_placeholder": mesh_placeholder,
                    "graph_placeholder": graph_placeholder,
                }
            )
        wall_times = _load_epoch_wall_times(run_dir)
        if wall_times:
            for payload in payloads:
                wall = wall_times.get(int(payload["generation"]))
                if wall is not None:
                    payload["wall_s"] = float(wall)
        return payloads

    def _read_run_metrics(
        self, paths: dict[str, Path]
    ) -> dict[str, Any] | None:
        """Manifestle çözülen ``metrics.json`` yolunu okur; bozuksa ``None``."""
        path = paths.get("metrics")
        loaded = _safe_json(path) if path is not None else None
        return loaded if isinstance(loaded, dict) else None

    def _read_run_mesh(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> tuple[dict[str, Any], bool]:
        """Gerçek ``aircraft_mesh.json`` okur; yer tutucu rozet bayrağı üretir."""
        path = paths.get("aircraft_mesh")
        loaded = _safe_json(path) if path is not None else None
        if isinstance(loaded, dict):
            return loaded, _mesh_is_placeholder(loaded)
        print(
            f"UYARI: {gen_dir.name}/aircraft_mesh.json yok/bozuk — "
            "boş tel kafes kullanılacak (yer tutucu rozeti gösterilir).",
            file=sys.stderr,
        )
        return {"points": [], "edges": []}, True

    def _read_run_mmd(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> tuple[str, bool]:
        """Gerçek ``autopilot_graph.mmd`` okur; yer tutucu imzasını arar."""
        path = paths.get("autopilot_graph")
        if path is None or not path.is_file():
            print(
                f"UYARI: {gen_dir.name}/autopilot_graph.mmd yok — "
                "panel boş (yer tutucu rozeti gösterilir).",
                file=sys.stderr,
            )
            return "", True
        text = path.read_text(encoding="utf-8")
        return text, _mmd_is_placeholder(text)

    def _read_run_flight(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> list[dict[str, Any]]:
        """Gerçek ``champion_flight.jsonl`` satırlarını okur (yoksa boş liste).

        ``.parquet`` yalnız-stdlib kuralı gereği okunamaz; uyarıyla boş liste
        döner ve panelde uydurma referans notu gösterilir.
        """
        path = paths.get("champion_flight")
        if path is None:
            print(
                f"UYARI: {gen_dir.name} manifest'te champion_flight kaydı "
                "yok — gerçek seri yerine uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return []
        if not path.is_file():
            print(
                f"UYARI: {gen_dir.name} champion_flight dosyası diskte yok — "
                "gerçek seri yerine uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return []
        if path.suffix.lower() == ".parquet":
            print(
                f"UYARI: {gen_dir.name} champion_flight .parquet — satır "
                "okuma Faz 1'de (pyarrow); uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return []
        return _read_jsonl_rows(path)


# --------------------------------------------------------------------- yardımcı


def _load_epoch_wall_times(run_dir: Path) -> dict[int, float]:
    """Zincir kökündeki süre kaydından ``nesil → duvar süresi (sn)`` haritası.

    ``run_generations`` her nesil sonunda ``<out_root>/epoch_times.json``
    (``epochs[].wall_s``) ve zincir sonunda ``<out_root>/run_generations_report.json``
    yazar. Bir koşum kökü ``<out_root>/artifacts/genN_run`` olduğundan zincir
    kökü ``run_dir.parent.parent``'dır; geriye uyum için ``run_dir.parent`` ve
    ``run_dir`` da denenir. Dosya yoksa/bozuksa boş harita döner (oynatıcı
    süre olmadan normal çalışır).
    """
    for base in (run_dir.parent.parent, run_dir.parent, run_dir):
        for name in ("epoch_times.json", "run_generations_report.json"):
            path = base / name
            if not path.is_file():
                continue
            data = _safe_json(path)
            if not isinstance(data, dict):
                continue
            entries: Any = None
            for key in ("epochs", "epoch_times", "generations"):
                candidate = data.get(key)
                if isinstance(candidate, list):
                    entries = candidate
                    break
            if not isinstance(entries, list):
                continue
            out: dict[int, float] = {}
            for item in entries:
                if not isinstance(item, dict):
                    continue
                gen = item.get("generation")
                wall = item.get("wall_s")
                if (
                    isinstance(gen, int)
                    and not isinstance(gen, bool)
                    and isinstance(wall, (int, float))
                    and not isinstance(wall, bool)
                    and math.isfinite(float(wall))
                    and float(wall) >= 0.0
                ):
                    out[int(gen)] = float(wall)
            if out:
                return out
    return {}


def _dir_number(gen_dir: Path) -> int:
    """``gen_NNN`` dizin adındaki nesil numarasını döndürür (çözemezse -1)."""
    tail = gen_dir.name.split("_", 1)[-1]
    try:
        return int(tail)
    except ValueError:
        return -1


def _safe_json(path: Path) -> Any:
    """JSON dosyasını okur; yoksa/bozuksa ``None`` döner (uyarı basmaz)."""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _read_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    """JSONL şampiyon uçuş satırlarını okur; bozuk satırlar uyarıyla atlanır."""
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            loaded: Any = json.loads(line)
        except json.JSONDecodeError as exc:
            print(
                f"UYARI: {path.name}:{lineno} satırı bozuk, atlandı ({exc}).",
                file=sys.stderr,
            )
            continue
        if isinstance(loaded, dict):
            rows.append(loaded)
    return rows


def _detect_series_schema(rows: list[dict[str, Any]]) -> dict[str, str | None] | None:
    """Satırlardan zaman/irtifa/sapma alan adlarını dosyadan tespit eder.

    Alan adı zincirleri sabitlerde listelenir (ör. irtifa: ``alt_ft`` →
    ``alt_m`` → ``alt`` → ...); ilk tipi sayısal olan aday kazanır. Zaman ve
    irtifa zorunludur; yatay sapma bulunamazsa ``cross=None`` döner ve 3.
    panelin alt grafik yerine açıklama notu göstermesi istenir.

    Args:
        rows: ``champion_flight.jsonl`` sözlük satırları (ilk ~50 satır taranır).

    Returns:
        ``{"t": ..., "alt": ..., "alt_unit": "ft"|"m"|"", "cross": ...|None}``
        ya da hiç tanınan alan yoksa ``None``.
    """
    for row in rows[:50]:
        if not isinstance(row, dict):
            continue
        t_field = next(
            (f for f in _TIME_FIELDS if isinstance(row.get(f), (int, float))),
            None,
        )
        alt_field = next(
            (f for f in _ALT_FIELDS if isinstance(row.get(f), (int, float))),
            None,
        )
        if t_field is None or alt_field is None:
            continue
        cross_field = next(
            (f for f in _CROSS_FIELDS if isinstance(row.get(f), (int, float))),
            None,
        )
        alt_unit = "ft" if alt_field.endswith("_ft") else (
            "m" if alt_field.endswith("_m") else ""
        )
        return {
            "t": t_field,
            "alt": alt_field,
            "alt_unit": alt_unit,
            "cross": cross_field,
        }
    return None


def _extract_real_series(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Gerçek zaman serisini tespit edip HTML bütçesine göre seyreltir.

    100 Hz telemetri (ör. 76.000 satır) tarayıcıya gömmek için uniform
    adımla ``_REAL_MAX_POINTS`` civarına seyreltilir; ilk ve son satır her
    zaman korunur (kalkış ve temas anları). Sonuç biçimi::

        {"schema": {"t": "t_s", "alt": "alt_ft", "alt_unit": "ft",
                    "cross": "cross_m"},
         "points": [[t, alt, cross], ...],          # seyreltilmiş
         "meta": {"raw_rows": int, "sample_rate_hz": float | None,
                  "fields": "t_s, alt_ft, cross_m", "stride": int}}

    Args:
        rows: Ham JSONL satırları (``_read_jsonl_rows`` çıktısı).

    Returns:
        Yukarıdaki sözlük; tanınan alan yoksa ya da 2'den az nokta kaldıysa
        ``None`` (arayan Türkçe uyarı basar).
    """
    schema = _detect_series_schema(rows)
    if schema is None:
        return None
    stride = max(1, math.ceil(len(rows) / _REAL_MAX_POINTS))
    picked = rows[::stride]
    if rows and picked[-1] is not rows[-1]:
        picked.append(rows[-1])
    t_key, alt_key, cross_key = schema["t"], schema["alt"], schema["cross"]
    points: list[list[float | None]] = []
    for row in picked:
        t_value = row.get(t_key)
        alt_value = row.get(alt_key)
        if not isinstance(t_value, (int, float)):
            continue
        if not isinstance(alt_value, (int, float)):
            continue
        cross_value = row.get(cross_key) if cross_key else None
        points.append(
            [
                round(float(t_value), 2),
                round(float(alt_value), 1),
                round(float(cross_value), 2)
                if isinstance(cross_value, (int, float))
                else None,
            ]
        )
    if len(points) < 2:
        return None
    span = points[-1][0] - points[0][0]
    rate = round(len(rows) / span, 1) if isinstance(span, float) and span > 0 else None
    fields_note = f"{t_key}, {alt_key}" + (f", {cross_key}" if cross_key else "")
    return {
        "schema": schema,
        "points": points,
        "meta": {
            "raw_rows": len(rows),
            "sample_rate_hz": rate,
            "fields": fields_note,
            "stride": stride,
        },
    }


def _mesh_is_placeholder(mesh: dict[str, Any]) -> bool:
    """Tel kafesin yer tutucu olup olmadığını sussuz biçimde saptar.

    Sıralı kurallar (geriye-uyumlu; rozet matrisi timelapse/README'de):

    1. ``source`` alanında açık imza ("yer tutucu"/"placeholder") varsa yer
       tutucudur — eski paketlerdeki rozet böylece DURUR.
    2. Çizilebilir geometri kaynağı (``points``/``nodes`` + ``edges``/
       ``segments``) toplam ``_MESH_MIN_GEOMETRY`` altındaysa yer tutucudur.
       ``run0``'ın eski 4-düğümlük ``nodes``-only stub'ı bu eşiğin altında
       kaldığı için artık rozetlenir; eski kural (``not points and not
       edges``) stub'ı rozetsiz geçiriyordu — dürüstlük düzeltmesi budur.

    Gerçek exporter çıktısı (ör. 28 nokta / 38 kesim,
    ``source: airframe.mesh_export``) eşiğin üzerinde olduğu için rozetsizdir.
    """
    source = str(mesh.get("source", "")).lower()
    if "yer tutucu" in source or "placeholder" in source:
        return True
    points = mesh.get("points") or mesh.get("nodes") or []
    edges = mesh.get("edges") or mesh.get("segments") or []
    return len(points) + len(edges) < _MESH_MIN_GEOMETRY


def _mmd_is_placeholder(text: str) -> bool:
    """Mermaid metninin yer tutucu olup olmadığını sussuz biçimde saptar.

    Sıralı kurallar (rozet matrisi timelapse/README'de):

    1. Metin boşsa (dosya yok/boş) yer tutucudur.
    2. Metinde AÇIK "yer tutucu"/"placeholder" imzası varsa yer tutucudur —
       eski run0 dönemi dosyalarda rozet DURUR (geriye uyumluluk).
    3. Mermaid bağ sayısı ``_GRAPH_MIN_EDGES`` üzeriyse graf gerçek sayılır ve
       rozet GİZLENİR: ``orchestrator.run0._autopilot_graph_mmd`` koşumun
       GERÇEK autopilot tanımından (blok zinciri + gerçek kazanç notu)
       türediği için ``kazançları:`` düğümü yer tutucu kanıtı değildir.
    4. Eşiğin altındaki dejenere metin çizilebilir şema olmadığı için
       rozetlidir (imzası da olsa da olmasa da).
    """
    stripped = text.strip()
    if not stripped:
        return True
    lowered = stripped.lower()
    if any(marker in lowered for marker in _GRAPH_EXPLICIT_MARKERS):
        return True
    return stripped.count("-->") < _GRAPH_MIN_EDGES


def _utc_stamp() -> str:
    """HTML üst bilgisinde gösterilen UTC zaman damgası."""
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


# ------------------------------------------------------------------ demo verisi


def _demo_metrics(gen: int) -> dict[str, Any]:
    """Uydurma nesil metrikleri (contracts/schemas/metrics.schema.json uyumlu)."""
    return {
        "generation": gen,
        "full_success_rate": _DEMO_SUCCESS[gen],
        "partial_success_rate": _DEMO_PARTIAL[gen],
        "crash_rate": _DEMO_CRASH[gen],
        "max_g_p99": _DEMO_G_P99[gen],
        "wind_limit_kt": _DEMO_WIND[gen],
        "tailstrike_rate": _DEMO_TAILSTRIKE[gen],
        "plateau": {
            "detected": False,
            "window_generations": 3,
            "improvement_pct": (0.0, 16.7, 6.6)[gen],
        },
        "rca": {
            "physical": list(_DEMO_RCA_PHYSICAL[gen]),
            "control": list(_DEMO_RCA_CONTROL[gen]),
        },
    }


def _demo_mesh(gen: int) -> dict[str, Any]:
    """Uydurma 3D tel kafes: kanat (2 uzunluk × ± uçlar) + gövde; açıklık büyür.

    Nokta dizini JS tarafındaki ``edges`` üçlülerine bağlıdır; kanat hücum/
    firar kenarı köşeleri ``±span/2`` uçlarında, gövde omurga 5 noktadır.
    """
    span = 6.0 + 2.0 * gen   # kanat açıklığı (m) — nesiller arası açıklık büyür
    hspan = 2.2 + 0.5 * gen  # yatay kuyruk açıklığı (m)
    fin = 1.0 + 0.3 * gen    # dikey kuyruk yüksekliği (m)
    s = span / 2.0
    points = [
        [4.6, 0.0, 0.0],         # 0 burun
        [2.2, 0.0, 0.55],        # 1 kokpit
        [0.0, 0.0, 0.35],        # 2 gövde ortası
        [-3.9, 0.0, 0.30],       # 3 kuyruk başlangıcı
        [-4.8, 0.0, 0.35],       # 4 kuyruk sonu
        [0.9, 0.0, 0.05],        # 5 kanat kökü hücum kenarı
        [-1.1, 0.0, 0.05],       # 6 kanat kökü firar kenarı
        [0.1, -s, 0.10],         # 7 sol kanat ucu hücum
        [-1.5, -s, 0.10],        # 8 sol kanat ucu firar
        [0.1, s, 0.10],          # 9 sağ kanat ucu hücum
        [-1.5, s, 0.10],         # 10 sağ kanat ucu firar
        [-3.4, 0.0, 0.32],       # 11 yatay kuyruk kökü hücum
        [-4.3, 0.0, 0.32],       # 12 yatay kuyruk kökü firar
        [-3.9, -hspan, 0.34],    # 13 sol yatay kuyruk ucu
        [-3.9, hspan, 0.34],     # 14 sağ yatay kuyruk ucu
        [-4.3, 0.0, 0.30 + fin], # 15 dikey kuyruk tepesi
    ]
    edges = [
        [0, 1], [1, 2], [2, 3], [3, 4],
        [5, 6], [2, 5], [2, 6],
        [5, 7], [6, 8], [7, 8],
        [5, 9], [6, 10], [9, 10],
        [11, 12], [3, 11], [3, 12],
        [11, 13], [12, 13], [11, 14], [12, 14],
        [3, 15], [4, 15],
    ]
    return {
        "generation": gen,
        "points": points,
        "edges": edges,
        "meta": {"wing_span_m": span, "hstab_span_m": hspan, "fin_height_m": fin},
    }


def _demo_mmd(gen: int) -> str:
    """Uydurma Mermaid blok şeması: otopilot mimarisi nesillerle zenginleşir."""
    if gen == 0:
        return (
            "flowchart TD\n"
            '  S["Sensörler: IMU + GPS + baro"] --> F["EKF filtre"]\n'
            '  F --> P["PID kazanç seti<br/>Kp 0.80 · Kd 0.40"]\n'
            '  P --> A["Aktüatör komutları"]\n'
            '  A --> U["Uçak dinamiği"]\n'
            "  U --> S\n"
        )
    if gen == 1:
        return (
            "flowchart TD\n"
            '  S["Sensörler: IMU + GPS + baro"] --> F["EKF filtre"]\n'
            '  F --> L["LQR kazanç planlama<br/>q 2.1 · r 0.7"]\n'
            '  F --> M{"Yaklaşım modu?"}\n'
            "  M -- evet --> FL[\"Flare denetleyici\"]\n"
            "  M -- hayır --> L\n"
            '  L --> A["Aktüatör komutları"]\n'
            "  FL --> A\n"
            '  A --> U["Uçak dinamiği"]\n'
            "  U --> S\n"
        )
    return (
        "flowchart TD\n"
        '  S["Sensörler: IMU + GPS + baro"] --> F["EKF filtre"]\n'
        '  F --> MPC["MPC yatay yörünge<br/>ufuk 12 adım"]\n'
        '  F --> AD["Adaptif kazanç<br/>rüzgâr tahmini"]\n'
        '  MPC --> GS{"Go-around kararı"}\n'
        '  GS -- "arıza + düşük enerji" --> GA["Go-around davranışı"]\n'
        "  GS -- devam --> A[\"Aktüatör komutları\"]\n"
        "  AD --> A\n"
        "  GA --> A\n"
        '  A --> U["Uçak dinamiği"]\n'
        "  U --> S\n"
    )


def _demo_flight_rows(gen: int) -> list[dict[str, float]]:
    """Uydurma şampiyon görev kaydı: 100 satır (t, alt, dist, gsat).

    Aynı ekstrem yaklaşma senaryosunda üç iniş davranışı (plan.md §9, 3. ekran):
    gen 0 sert temas + sekme, gen 1 orta, gen 2 yumuşak flare.
    """
    flare_exp = (0.8, 1.3, 2.1)[gen]  # üs büyüdükçe flare yumuşar (1-x)^üs
    v_ref = (78.0, 72.0, 68.0)[gen]   # yaklaşım hızı göstergesi
    decay = (0.80, 0.88, 0.94)[gen]   # hızın rampa boyunca erime oranı
    rows: list[dict[str, float]] = []
    for i in range(100):
        x = i / 99.0
        alt = 300.0 * (1.0 - x) ** flare_exp
        if gen == 0 and x > 0.92:  # sert temasta sekme
            alt += 2.5 * math.sin((x - 0.92) / 0.08 * math.pi)
        gsat = max(0.0, v_ref * (1.0 - decay * x * x))
        rows.append(
            {
                "t": round(i * 0.5, 1),
                "alt": round(alt, 2),
                "dist": round(2400.0 * x, 1),
                "gsat": round(gsat, 2),
            }
        )
    return rows


def _write_demo_generation(gen_dir: Path, gen: int) -> None:
    """Tek uydurma nesil paketini (manifest + 4 dosya) diske yazar.

    A8 yazıcısının mantığı kopyalanmaz; düz dosyalar elle yazılır ve manifest
    SHA-256 özeti gerçek dosya baytlarından hesaplanır.
    """
    gen_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {
        "aircraft_mesh": json.dumps(_demo_mesh(gen), ensure_ascii=False, indent=1),
        "autopilot_graph": _demo_mmd(gen),
        "champion_flight": "\n".join(
            json.dumps(r, ensure_ascii=False) for r in _demo_flight_rows(gen)
        )
        + "\n",
        "metrics": json.dumps(_demo_metrics(gen), ensure_ascii=False, indent=1),
    }
    names = {
        "aircraft_mesh": _MESH_NAME,
        "autopilot_graph": _GRAPH_NAME,
        "champion_flight": _FLIGHT_JSONL_NAME,
        "metrics": _METRICS_NAME,
    }
    digest = hashlib.sha256()
    for key, text in files.items():
        payload = text.encode("utf-8")
        (gen_dir / names[key]).write_bytes(payload)
        digest.update(payload)
    manifest = {
        "generation": gen,
        "files": {
            key: f"evolution_snapshots/{gen_dir.name}/{names[key]}"
            for key in names
        },
        "sha256": digest.hexdigest(),
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (gen_dir / _MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def _run_demo(out: Path | None) -> int:
    """``--demo``: 3 uydurma nesil yazıp oynatıcıyı üretir, yolu yazdırır."""
    base = Path(_DEMO_DIR)
    snap_root = base / "evolution_snapshots"
    for gen in range(_DEMO_GENERATIONS):
        _write_demo_generation(snap_root / f"gen_{gen:03d}", gen)
    builder = PlayerBuilder(snapshots_root=snap_root)
    written = builder.build(out if out is not None else base / "index.html")
    print(f"Timelapse oynatıcı üretildi: {written.resolve()}")
    return 0


def _run_from_run(run_dirs: Sequence[Path], out: Path | None) -> int:
    """``--from-run``: gerçek koşum paketlerinden oynatıcı üretir ve raporlar.

    Tek kök verildiyse eski davranış AYNEN çalışır (etiket + rapor satırları);
    birden çok kök verildiyse kökler ``collect_from_runs`` ile birleştirilir
    ve panel1 çok-nesil moda geçer (nesil seçici + 0.6 sn/nesil oynatma).

    Rapor satırları: yazılan ``index.html`` boyutu ve nesil başına panel
    durumları (tel kafes/şema: yer tutucu mu, uçuş: gerçek satır→nokta
    seyreltmesi ve tespit edilen alanlar, metrik: gerçek).
    """
    builder = PlayerBuilder()
    single = len(run_dirs) == 1
    default_out = Path(_RUN_DEFAULT_OUT)
    if single:
        target, payloads = builder.build_from_run(run_dirs[0], out or default_out)
    else:
        target, payloads = builder.build_from_runs(run_dirs, out or default_out)
    size_kb = target.stat().st_size / 1024
    print(
        f"Timelapse oynatıcı (GERÇEK{' · BİRLEŞİK' if not single else ''}) "
        f"üretildi: {target.resolve()} ({size_kb:.1f} KB)"
    )
    for payload in payloads:
        real = payload.get("real")
        if real:
            meta = real["meta"]
            flight_note = (
                f"GERÇEK ({meta['raw_rows']} satır → {len(real['points'])} "
                f"nokta; alanlar: {meta['fields']})"
            )
        else:
            flight_note = "gerçek dosya yok — uydurma referans"
        mesh_note = "yer tutucu" if payload["mesh_placeholder"] else "gerçek"
        graph_note = "yer tutucu" if payload["graph_placeholder"] else "gerçek"
        print(
            f"  {payload['directory']}: panel1(mesh)={mesh_note} · "
            f"panel2(graph)={graph_note} · panel3(uçuş)={flight_note} · "
            "panel4(metrics)=GERÇEK"
        )
    if not single:
        print(
            f"  panel1 çok-nesil modu: {len(payloads)} nesil · nesil seçici + "
            "0.6 sn/nesil morf oynatma"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Komut satırı arayüzü (plan.md §9: nesiller bitince tek komutla üretim)."""
    # Windows konsolları (cp1254) Türkçe/ok karakterlerinde patlamasın:
    # repo deseni snapshots.reader.main ile aynıdır.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="timelapse.build",
        description=(
            "Evrim snapshot'larından tek sayfalık HTML timelapse oynatıcı üretir "
            "(plan.md §9)."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Çıktı HTML yolu; dizin verilirse içine index.html yazılır.",
    )
    parser.add_argument(
        "--from-run",
        dest="from_run",
        type=Path,
        action="append",
        default=None,
        metavar="RUN_DIR",
        help=(
            "GERÇEK koşum kökü (ör. artifacts/gen0_run): gen_NNN paketleri "
            "manifest üzerinden keşfedilir, 3. ve 4. panel gerçek veriyle "
            "çizilir. Birden çok kez verilebilir (5-nesil evrim animasyonu): "
            "kökler tek HTML'de birleşir, panel1'de nesil seçici + 0.6 "
            "sn/nesil oynatma etkinleşir. Varsayılan çıktı: "
            "artifacts/preview_a9_real/"
        ),
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="artifacts/preview_a9 altına 3 uydurma nesil yazıp oynatıcı üretir.",
    )
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo(args.out)
    if args.from_run is not None:
        return _run_from_run(list(args.from_run), args.out)
    builder = PlayerBuilder()
    out = args.out if args.out is not None else Path("timelapse/index.html")
    print(f"Timelapse oynatıcı üretildi: {builder.build(out).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
