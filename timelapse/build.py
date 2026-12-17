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

Sahiplik: A9 (plan.md §14.2) — yazma hakkı yalnızca ``timelapse/`` klasöründe;
``--demo`` yalnızca gitignored ``artifacts/preview_a9/`` altına yazar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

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
  #mesh-canvas { width: 100%; height: auto; background: #0b111c;
                 border-radius: 6px; }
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
  svg .axis { stroke: #33415e; stroke-width: 1; }
  svg .axis-note { fill: #8fa3bd; font-size: 11px; }
  svg .flight-ghost { stroke: #8aa0b8; stroke-width: 1.3; opacity: 0.35;
                      fill: none; }
  svg .flight-active { stroke: #ffb347; stroke-width: 2.6; fill: none; }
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
  <p class="stamp">Üretim: %%BUILD_STAMP%% · Kaynak:
    evolution_snapshots/gen_NNN (A8) · Oynatıcı: A9</p>
</header>
<main>
  <section class="panel" id="panel-mesh">
    <h2>1 · 3D Jet Morfolojisi <span class="where">üst sol</span></h2>
    <canvas id="mesh-canvas" width="560" height="300"></canvas>
    <div class="legend"><span class="sw current"></span>Aktif nesil
      <span class="sw ghost"></span>Önceki nesil (hayalet)</div>
    <div id="mesh-info" class="info"></div>
  </section>
  <section class="panel" id="panel-graph">
    <h2>2 · Otopilot Mimari Evrimi <span class="where">üst sağ</span></h2>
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
      (m.points || []).forEach(function (p) { proj.push(iso(p)); });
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
  function drawWire(ctx, mesh, map, color, alpha, dash) {
    if (!mesh || !mesh.points) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6;
    if (dash) ctx.setLineDash([4, 3]);
    (mesh.edges || []).forEach(function (e) {
      var a = mesh.points[e[0]], b = mesh.points[e[1]];
      if (!a || !b) return;
      var pa = map(a), pb = map(b);
      ctx.beginPath();
      ctx.moveTo(pa[0], pa[1]);
      ctx.lineTo(pb[0], pb[1]);
      ctx.stroke();
    });
    ctx.restore();
  }
  function drawDots(ctx, mesh, map, color) {
    if (!mesh || !mesh.points) return;
    ctx.fillStyle = color;
    mesh.points.forEach(function (p) {
      var q = map(p);
      ctx.beginPath();
      ctx.arc(q[0], q[1], 2.2, 0, 6.2832);
      ctx.fill();
    });
  }
  function drawMesh() {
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
    var meta = cur.meta || {};
    var span = num(meta.wing_span_m) ? meta.wing_span_m.toFixed(1) + " m" : "—";
    info.textContent = "Gen " + GEN[idx].generation +
      " · kanat açıklığı ≈ " + span;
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

  /* ---- 3. panel: şampiyon iniş karşılaştırması (X=mesafe, Y=irtifa) ---- */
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
  function drawFlight() {
    var svg = document.getElementById("flight-svg");
    svg.textContent = "";
    var l = FL.padL, r = FL.w - FL.padR, t = FL.padT, b = FL.h - FL.padB;
    var pw = r - l, ph = b - t;
    var hasData = GEN.some(function (g) { return (g.flight || []).length > 0; });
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

  /* ---- 4. panel: performans ve risk eğrisi (X=nesil, dikey imleç) ---- */
  var PF = { padL: 46, padR: 52, padT: 20, padB: 34, w: 460, h: 280 };
  function badge() {
    var m = GEN[idx].metrics || {};
    var s = num(m.full_success_rate) ?
      "%" + Math.round(100 * m.full_success_rate) : "—";
    var g = num(m.max_g_p99) ? m.max_g_p99.toFixed(1) : "—";
    return "Gen " + GEN[idx].generation + " · başarı " + s + " · max G " + g;
  }
  function drawPerf() {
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

  /* ---- senkronizasyon: slider + Oynat/Duraklat (setInterval) ---- */
  function setIndex(i) {
    idx = Math.max(0, Math.min(N - 1, i));
    slider.value = String(idx);
    label.textContent = "Gen " + GEN[idx].generation +
      " · " + (idx + 1) + "/" + N;
    drawMesh();
    drawFlight();
    drawPerf();
    renderGraph();
  }
  function stopPlay() {
    if (timer) { clearInterval(timer); timer = null; }
    btn.textContent = "Oynat";
  }
  function togglePlay() {
    if (timer) { stopPlay(); return; }
    btn.textContent = "Duraklat";
    timer = setInterval(function () { setIndex((idx + 1) % N); }, PERIOD_MS);
  }
  slider.addEventListener("input", function () {
    setIndex(Number(slider.value));
  });
  btn.addEventListener("click", togglePlay);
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
        if not payloads:
            raise ValueError("Timelapse için en az bir nesil snapshot gerekli")

        data = [
            {
                "generation": p["generation"],
                "metrics": p["metrics"],
                "mesh": p["mesh"],
                "flight": p["flight_rows"],
            }
            for p in payloads
        ]
        # "</" kaçışı: JSON'un <script> bloğunu erken kapatmasını engeller.
        data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

        attrs: list[str] = []
        for p in payloads:
            esc = escape(p["mmd"], quote=True).replace("\r", "").replace("\n", "&#10;")
            attrs.append(
                f'<div class="mmd-src" data-gen="{p["generation"]}" '
                f'data-mmd="{esc}"></div>'
            )

        html_text = (
            HTML_TEMPLATE
            .replace("%%MERMAID_CDN%%", MERMAID_CDN_URL)
            .replace("%%BUILD_STAMP%%", _utc_stamp())
            .replace("%%GEN_MAX%%", str(len(payloads) - 1))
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


# --------------------------------------------------------------------- yardımcı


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


def main(argv: list[str] | None = None) -> int:
    """Komut satırı arayüzü (plan.md §9: nesiller bitince tek komutla üretim)."""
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
        "--demo",
        action="store_true",
        help="artifacts/preview_a9 altına 3 uydurma nesil yazıp oynatıcı üretir.",
    )
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo(args.out)
    builder = PlayerBuilder()
    out = args.out if args.out is not None else Path("timelapse/index.html")
    print(f"Timelapse oynatıcı üretildi: {builder.build(out).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
