"""W5 — 3B Morfoloji Stüdyosu HTML/CSS/JS varlıkları (``timelapse.showcase`` için).

``showcase.py`` bu sabitleri ``PlayerBuilder._render_and_write`` çıktısına enjekte
eder: CSS ``</style>`` öncesine, bölüm ``<main>`` hemen sonrasına, veri
``<script id="morph-data">`` ve JS ``</body>`` öncesine. JS/CSS saf vanilla'dır
(harici bağımlılık yok); tüm veri gömülü ``morph-data`` JSON'undan gelir.
"""

from __future__ import annotations

#: W5 stüdyo CSS'i — mevcut 4 panelin üstüne eklenir (``#panel-mesh`` gizlenir).
W5_CSS = r"""
  /* ---- W5: 3B Morfoloji Stüdyosu ---------------------------------- */
  #panel-mesh { display: none !important; }
  #panel-w5, #panel-graph { grid-column: 1 / -1; }
  .w5-lead { margin: 0 0 10px; font-size: 12.5px; color: #9fb4d0;
             line-height: 1.55; max-width: 1280px; }
  .w5-lead b { color: #ffd166; font-weight: 600; }
  .w5-top { display: grid; grid-template-columns: minmax(0, 1fr) 340px;
            gap: 12px; align-items: start; }
  .w5-viewbox { position: relative; background:
                radial-gradient(ellipse at 50% 35%, #17253d 0%, #0b111c 72%);
                border: 1px solid #1f2b42; border-radius: 8px; overflow: hidden; }
  #w5-canvas { display: block; width: 100%; height: 580px; cursor: grab;
               touch-action: none; }
  #w5-canvas.dragging { cursor: grabbing; }
  .w5-hud { position: absolute; left: 10px; top: 8px; font-size: 11px;
            color: #9fb4d0; background: rgba(11, 17, 28, 0.74);
            padding: 4px 9px; border-radius: 6px; border: 1px solid #22314b;
            pointer-events: none; line-height: 1.5; max-width: 72%; }
  .w5-hud b { color: #ffd166; font-weight: 600; }
  .w5-hud .w5-dim { color: #5d7290; }
  .w5-side { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
  .w5-row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
  .w5-lab { font-size: 11px; color: #5d7290; margin-right: 2px; }
  .w5-btn { font-size: 11.5px; padding: 4px 10px; border-radius: 999px;
            border: 1px solid #33415e; background: #101827; color: #c7d5e8;
            cursor: pointer; transition: background 0.15s, border-color 0.15s,
            color 0.15s; }
  .w5-btn:hover { border-color: #ffd166; }
  .w5-btn.active { background: #1d4ed8; border-color: #60a5fa; color: #ffffff; }
  .w5-btn.small { padding: 3px 9px; font-size: 11px; }
  .w5-btn.play { border-color: #ffd166; color: #ffd166; background: transparent; }
  .w5-btn.play:hover { background: #2a2410; }
  .w5-toggles { font-size: 11.5px; color: #9fb4d0; gap: 12px; }
  .w5-toggles label { display: inline-flex; align-items: center; gap: 4px;
                      cursor: pointer; }
  .w5-gens { display: flex; flex-wrap: wrap; gap: 5px; }
  .w5-chip { border: 1px solid #33415e; background: #101827; color: #c7d5e8;
             border-radius: 8px; padding: 5px 8px; font-size: 11px;
             cursor: pointer; text-align: left; line-height: 1.3;
             min-width: 58px; }
  .w5-chip small { display: block; color: #6f86a6; font-size: 9.5px; }
  .w5-chip:hover { border-color: #ffd166; }
  .w5-chip.active { border-color: #ffd166; background: #2a2410;
                    color: #ffe3a3; }
  .w5-chip.active small { color: #d9b96a; }
  .w5-playrow { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
  .w5-muted { font-size: 10.5px; color: #5d7290; }
  .w5-card { background: #0f1725; border: 1px solid #1f2b42; border-radius: 8px;
             padding: 8px 10px 6px; margin-top: 8px; min-width: 0; }
  .w5-card h3 { margin: 0 0 6px; font-size: 12.5px; color: #c7d5e8;
                font-weight: 600; }
  .w5-sub { font-weight: 400; color: #5d7290; font-size: 10.5px;
            margin-left: 6px; }
  .w5-card canvas { display: block; width: 100%; }
  #w5-planform { height: 310px; }
  #w5-airfoil { height: 310px; }
  #w5-ld { height: 250px; }
  #w5-j { height: 250px; }
  .w5-note { margin: 4px 0 2px; font-size: 11px; color: #8fa3bd;
             line-height: 1.5; }
  .w5-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px;
             margin-top: 10px; }
  .w5-grid .w5-card { margin-top: 0; }
  .w5-legend { margin-top: 6px; display: flex; flex-wrap: wrap;
               gap: 4px 14px; align-items: center; font-size: 11.5px;
               color: #9fb4d0; min-height: 20px; }
  .w5-legend .sw { margin: 0 4px 0 0; width: 12px; height: 12px;
                   border-radius: 3px; display: inline-block;
                   vertical-align: -1px; }
  .w5-grad { display: inline-flex; align-items: center; gap: 6px; }
  .w5-grad .bar { width: 190px; height: 10px; border-radius: 3px;
                  border: 1px solid #33415e; display: inline-block; }
  .w5-tablewrap { overflow-x: auto; }
  #w5-table { width: 100%; border-collapse: collapse; font-size: 11.5px;
              font-variant-numeric: tabular-nums; }
  #w5-table th { text-align: right; color: #7f96b5; font-weight: 500;
                 padding: 4px 6px; border-bottom: 1px solid #26324a;
                 white-space: nowrap; }
  #w5-table td { text-align: right; padding: 4px 6px;
                 border-bottom: 1px solid #182236; white-space: nowrap;
                 color: #cfdbeb; }
  #w5-table th:first-child, #w5-table td:first-child { text-align: left; }
  #w5-table th:nth-child(2), #w5-table td:nth-child(2),
  #w5-table th:nth-child(3), #w5-table td:nth-child(3) { text-align: left; }
  #w5-table tbody tr { cursor: pointer; }
  #w5-table tbody tr:hover td { background: #16223a; }
  #w5-table tbody tr.active td { background: #262238; color: #ffe3a3; }
  .w5-up { color: #34d399; }
  .w5-down { color: #f87171; }
  .w5-info-head { display: flex; justify-content: space-between;
                  align-items: baseline; gap: 8px; font-size: 13px;
                  color: #ffd166; margin-top: 2px; }
  .w5-info-head span { font-size: 10px; color: #6f86a6; overflow: hidden;
                       text-overflow: ellipsis; white-space: nowrap;
                       max-width: 190px; direction: rtl; }
  .w5-kv { display: grid; grid-template-columns: 1fr 1fr; gap: 1px 12px;
           font-size: 11.5px; }
  .w5-kv div { display: flex; justify-content: space-between;
               border-bottom: 1px dotted #1f2b42; padding: 1.5px 0;
               gap: 6px; }
  .w5-kv span:first-child { color: #7f96b5; }
  .w5-kv span:last-child { color: #dbe4f0; font-variant-numeric: tabular-nums;
                           text-align: right; }
  .w5-sect { font-size: 10px; letter-spacing: 0.07em; text-transform: uppercase;
             color: #5d7290; margin: 8px 0 2px; }
  .w5-optline { font-size: 11px; color: #9fb4d0; line-height: 1.5; }
  .w5-optline b { color: #dbe4f0; font-weight: 600; }
  .w5-details { margin-top: 10px; background: #0f1725;
                border: 1px solid #1f2b42; border-radius: 8px;
                padding: 8px 12px; font-size: 12px; color: #9fb4d0; }
  .w5-details summary { cursor: pointer; color: #c7d5e8; }
  .w5-details ul { margin: 8px 0 4px; padding-left: 18px; line-height: 1.6; }
  .w5-empty { position: absolute; inset: 0; display: flex; align-items: center;
              justify-content: center; color: #ffd166; font-size: 13px; }
  .w5-empty[hidden] { display: none; }
  @media (max-width: 1100px) {
    .w5-top { grid-template-columns: 1fr; }
    .w5-grid { grid-template-columns: 1fr; }
  }
"""

#: ``<main>`` hemen sonrasına giren W5 bölümü (tamamen statik iskelet; içerik JS
#: ile ``morph-data``'dan doldurulur).
W5_HTML = r"""  <section class="panel w5" id="panel-w5">
    <h2>5 · W5 — 3B Morfoloji Stüdyosu <span class="where">tam genişlik · AeroSandbox VLM + NeuralFoil</span></h2>
    <p class="w5-lead">Kanat planformu (açıklık, alan, süpürme) <b>evrim zincirinin gerçek geometrisinden</b> gelir;
      her nesilde <b>profil</b> (NACA 4-haneli m, p, t — NeuralFoil L/D, Nelder-Mead) ve <b>planform ucu</b>
      (taper, uç burulma — VLM trim CDi + μ·eğilme, Powell) bir tur atar. 3B gövde/kanat/kuyruk yoğun quad ağı
      (<b>997 düğüm · 890 dörtgen</b>, sabit topoloji) her nesilde yeniden çözülür; nesil değişince düğümler
      enterpolasyonla morph olur. <b>Sürükle:</b> döndür · <b>Tekerlek:</b> yakınlaştır · <b>Shift+sürükle:</b> kaydır · <b>Çift tık:</b> sıfırla.</p>
    <div class="w5-top">
      <div class="w5-viewbox">
        <canvas id="w5-canvas" aria-label="3B uçak morfolojisi görüntüleyici"></canvas>
        <div class="w5-hud" id="w5-hud"></div>
        <div class="w5-empty" id="w5-empty" hidden>W5 morfoloji verisi gömülü değil — <code>--morph-dir</code> gerekli.</div>
      </div>
      <aside class="w5-side">
        <div class="w5-row" id="w5-modes">
          <button type="button" class="w5-btn active" data-mode="surface">Yüzey</button>
          <button type="button" class="w5-btn" data-mode="cp">Basınç ΔCp</button>
          <button type="button" class="w5-btn" data-mode="flow">Akış</button>
          <button type="button" class="w5-btn" data-mode="wire">Tel kafes</button>
        </div>
        <div class="w5-row" id="w5-views">
          <span class="w5-lab">Görünüm</span>
          <button type="button" class="w5-btn small" data-view="hero">Üst çapraz</button>
          <button type="button" class="w5-btn small" data-view="front">Ön çapraz</button>
          <button type="button" class="w5-btn small" data-view="side">Yan</button>
          <button type="button" class="w5-btn small" data-view="top">Üst</button>
        </div>
        <div class="w5-row w5-toggles">
          <label><input type="checkbox" id="w5-ghost" checked> Önceki nesil hayaleti</label>
          <label><input type="checkbox" id="w5-spin"> Yavaş döndür</label>
        </div>
        <div class="w5-gens" id="w5-gens"></div>
        <div class="w5-playrow">
          <button type="button" id="w5-play" class="w5-btn play">▶ Morf oynat</button>
          <button type="button" id="w5-step-back" class="w5-btn small" title="Önceki nesil">◀</button>
          <button type="button" id="w5-step-fwd" class="w5-btn small" title="Sonraki nesil">▶</button>
          <span id="w5-play-state" class="w5-muted"></span>
        </div>
        <div id="w5-info"></div>
      </aside>
    </div>
    <div class="w5-legend" id="w5-legend"></div>
    <div class="w5-grid">
      <div class="w5-card">
        <h3>a · Planform evrimi <span class="w5-sub">üstten, gerçek ölçek · seçili nesil dolgulu</span></h3>
        <canvas id="w5-planform"></canvas>
        <p class="w5-note" id="w5-planform-note"></p>
      </div>
      <div class="w5-card">
        <h3>b · Airfoil kesiti evrimi <span class="w5-sub">NACA 4-haneli (m, p, t) · eşit kord</span></h3>
        <canvas id="w5-airfoil"></canvas>
        <p class="w5-note" id="w5-airfoil-note"></p>
      </div>
      <div class="w5-card">
        <h3>c · Airfoil L/D iyileşme eğrisi <span class="w5-sub">NeuralFoil · CL=0.35 · Re=8e6 · M=0.30</span></h3>
        <canvas id="w5-ld"></canvas>
        <p class="w5-note" id="w5-ld-note"></p>
      </div>
      <div class="w5-card">
        <h3>d · Planform J eğrisi <span class="w5-sub">Powell · kanat VLM trim CDi + μ·eğilme</span></h3>
        <canvas id="w5-j"></canvas>
        <p class="w5-note" id="w5-j-note"></p>
      </div>
    </div>
    <div class="w5-card">
      <h3>e · Nesil nesil aero ve geometri <span class="w5-sub">satıra tıkla → nesli seç</span></h3>
      <div class="w5-tablewrap"><table id="w5-table"></table></div>
    </div>
    <details class="w5-details">
      <summary>Yöntem ve dürüst sınırlar</summary>
      <ul>
        <li><b>Gövde / kanopi / lüle:</b> F-16 referans çizim oranlarından sabit şablon (15.03 m, değişmez); VLM taşıyıcı yüzey yöntemidir, gövde VLM'de yoktur. Bu parçalar gerçek bir gövde aerodinamiği hesabı değil, şekil bağlamıdır.</li>
        <li><b>Taşıyıcı yüzeyler:</b> kanat, yatay kuyruk ve dikey kuyruk AeroSandbox <code>VortexLatticeMethod</code> ile çözülür (480 panel: 12 açıklık × 8 kiriş; kanat ve yatay kuyruk aynalı). Trim: CL = 0.35 hedefi sekant + düzeltme adımıyla, V = 100 m/s.</li>
        <li><b>ΔCp = F<sub>n</sub>/(q·A):</b> VLM panel yüküdür, yüzey basınç dağılımı değildir. VLM tek yüzeyli taşıma modeli olduğundan üst ve alt yoğun ağ dörtgenleri en yakın panelin yükünü paylaşır; gövde/kanopi/lülede tanımlı değildir (0).</li>
        <li><b>Profil:</b> NeuralFoil (Re = 8×10⁶, M = 0.30, n_crit = 9.0, 65 hücum açısı −4°..12°); L/D ve CD viskoz profil tahminidir. Toplam L/D = CL / (CDi<sub>VLM</sub> + CD<sub>NeuralFoil</sub>) yaklaşık birleştirmedir.</li>
        <li><b>Optimizasyon:</b> airfoil — Nelder-Mead, m∈[0, 0.06], p∈[0.25, 0.55], t∈[0.08, 0.14]; planform — Powell, tur başına güven adımı taper ±0.10, uç burulma ±1.2° (küresel kutu taper [0.35, 1.0], burulma [−3.5°, 0°]), amaç J = CDi<sub>kanat,trim</sub> + μ·eğilme indeksi (μ = 0.0013). Gen 0 = taban (NACA 0012, dikdörtgen); gen N, gen N−1 genlerinden bir tur atar.</li>
        <li><b>Zincir geometrisi:</b> açıklık/alan evrim zincirinin gerçek sözleşme geometrisidir (zincir 7: gen0 9.96 m / 27.87 m² → gen1 14.0 m / 29.64 m² → gen2–4 14.0 m / 29.60 m²).</li>
        <li><b>Akış çizgileri:</b> VLM hız alanından 8 tohum noktasıyla (44 adım, 11 m toplam) hesaplanır; noktalar AeroSandbox çıktısıdır, animasyon yalnız görselleştirmedir.</li>
        <li><b>Sayılar</b> <code>morph_gNNN.json</code> sidecar'larından gelir (şema <code>w5_morphology/1</code>, SHA-256 kanonik özetli); snapshot paketlerine ve sözleşmelere dokunulmamıştır.</li>
      </ul>
    </details>
  </section>
"""

#: W5 stüdyo JS'i (tek IIFE): veri, biçimleme, 3B görüntüleyici, grafikler, olaylar.
W5_JS = r"""(function () {
  "use strict";
  var DATA = null;
  try {
    DATA = JSON.parse(document.getElementById("morph-data").textContent);
  } catch (err) { DATA = null; }
  var G = DATA && DATA.generations ? DATA.generations : [];
  var M = G.length;
  var emptyEl = document.getElementById("w5-empty");
  if (!emptyEl) { return; }
  if (!M) { emptyEl.hidden = false; return; }
  emptyEl.hidden = true;

  var DEG = Math.PI / 180;
  var REG = {
    fuselage: { label: "Gövde", rgb: [116, 131, 156], spec: 0.16 },
    canopy: { label: "Kanopi", rgb: [84, 168, 222], spec: 0.95 },
    nozzle: { label: "Lüle", rgb: [66, 74, 92], spec: 0.55 },
    wing: { label: "Kanat", rgb: [62, 130, 214], spec: 0.22 },
    wing_cs: { label: "Flaperon", rgb: [255, 176, 72], spec: 0.24 },
    wing_tip: { label: "Kanat ucu", rgb: [98, 158, 230], spec: 0.2 },
    hstab: { label: "Yatay kuyruk", rgb: [56, 176, 164], spec: 0.2 },
    hstab_cs: { label: "Elevatör", rgb: [255, 198, 96], spec: 0.22 },
    hstab_tip: { label: "Yatay kuyruk ucu", rgb: [80, 194, 184], spec: 0.18 },
    fin: { label: "Dikey kuyruk", rgb: [138, 122, 220], spec: 0.2 },
    fin_cs: { label: "Rudder", rgb: [255, 198, 96], spec: 0.22 },
    fin_tip: { label: "Dikey kuyruk ucu", rgb: [158, 144, 234], spec: 0.18 }
  };
  var REG_ORDER = ["fuselage", "canopy", "nozzle", "wing", "wing_cs", "wing_tip",
    "hstab", "hstab_cs", "hstab_tip", "fin", "fin_cs", "fin_tip"];
  var LIFT = {
    wing: 1, wing_cs: 1, wing_tip: 1, hstab: 1, hstab_cs: 1, hstab_tip: 1,
    fin: 1, fin_cs: 1, fin_tip: 1
  };
  /* ΔCp ısı skalası: 0 (düşük panel yükü) → 1 (yüksek panel yükü). */
  var CP_STOPS = [
    [0.0, [22, 38, 88]], [0.2, [0, 118, 170]], [0.42, [30, 196, 160]],
    [0.6, [250, 204, 21]], [0.8, [249, 115, 22]], [1.0, [226, 29, 72]]
  ];
  var LIGHT = (function () {
    var v = [-0.42, -0.38, 0.82];
    var n = Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    return [v[0] / n, v[1] / n, v[2] / n];
  })();

  function num(v) { return typeof v === "number" && isFinite(v); }
  function clockNow() {
    return (window.performance && performance.now) ? performance.now() : Date.now();
  }
  function fx(v, d) { return num(v) ? v.toFixed(d) : "—"; }
  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function genHue(i) { return M > 1 ? 212 - 170 * (i / (M - 1)) : 200; }
  function genCss(i, a) {
    return "hsla(" + genHue(i).toFixed(0) + ",84%,63%," + (a === undefined ? 1 : a) + ")";
  }
  function cpRgb(v) {
    if (!(v > 0)) { v = 0; }
    if (v > 1) { v = 1; }
    for (var i = 1; i < CP_STOPS.length; i++) {
      if (v <= CP_STOPS[i][0]) {
        var a = CP_STOPS[i - 1], b = CP_STOPS[i];
        var t = (v - a[0]) / (b[0] - a[0]);
        return [a[1][0] + (b[1][0] - a[1][0]) * t,
                a[1][1] + (b[1][1] - a[1][1]) * t,
                a[1][2] + (b[1][2] - a[1][2]) * t];
      }
    }
    return CP_STOPS[CP_STOPS.length - 1][1];
  }
  function cpCss(v) {
    var c = cpRgb(v);
    return "rgb(" + Math.round(c[0]) + "," + Math.round(c[1]) + "," + Math.round(c[2]) + ")";
  }
  function genCpMax(g) {
    var m = g.aero && g.aero.vlm ? g.aero.vlm.cp_max : 1;
    if (!num(m) || m < 0.2) { m = 0.2; }
    return Math.ceil(m * 10) / 10;
  }
  function deltaSpan(curV, baseV, digits, lowerIsBetter, pct) {
    if (!num(curV) || !num(baseV)) { return "—"; }
    var diff = curV - baseV;
    if (Math.abs(diff) < 1e-12) { return "<span>=</span>"; }
    var good = lowerIsBetter ? diff < 0 : diff > 0;
    var cls = good ? "w5-up" : "w5-down";
    var arrow = diff > 0 ? "▲" : "▼";
    if (pct) {
      var rel = baseV !== 0 ? Math.abs(diff) / Math.abs(baseV) * 100 : NaN;
      return '<span class="' + cls + '">' + arrow + " " + fx(rel, 1) + "%</span>";
    }
    return '<span class="' + cls + '">' + arrow + " " + (diff > 0 ? "+" : "") +
      fx(diff, digits) + "</span>";
  }

  /* NACA 4-haneli kapalı-firar halkası: üst TE→LE, alt LE→TE (2n−1 nokta).
     Python ``airframe.morphology.naca4_coordinates`` ile aynı formül. */
  function naca4Loop(m, p, t, n) {
    var up = [], lo = [], i, j;
    for (i = 0; i < n; i++) {
      var beta = Math.PI * i / (n - 1);
      var x = 0.5 * (1 - Math.cos(beta));
      var yt = 5 * t * (0.2969 * Math.sqrt(x) - 0.1260 * x - 0.3516 * x * x +
        0.2843 * x * x * x - 0.1036 * x * x * x * x);
      if (i === n - 1) { yt = 0; }
      var yc = 0, dyc = 0;
      if (m > 0 && p > 0) {
        if (x < p) {
          yc = m / (p * p) * (2 * p * x - x * x);
          dyc = 2 * m / (p * p) * (p - x);
        } else {
          yc = m / ((1 - p) * (1 - p)) * ((1 - 2 * p) + 2 * p * x - x * x);
          dyc = 2 * m / ((1 - p) * (1 - p)) * (p - x);
        }
      }
      var th = Math.atan(dyc);
      up.push([x - yt * Math.sin(th), yc + yt * Math.cos(th)]);
      lo.push([x + yt * Math.sin(th), yc - yt * Math.cos(th)]);
    }
    var loop = up.slice();
    for (j = n - 2; j >= 0; j--) { loop.push(lo[j]); }
    return loop;
  }
  function airfoilLoop(g, n) {
    var af = g.genes.airfoil;
    return naca4Loop(af.m, af.p, af.t, n);
  }

  /* ---- durum ---- */
  var cur = 0;
  var morph = null;
  var mode = "surface";
  var yaw = 212, pitch = 23, dist = 17.5, tx = 0, ty = 0, tz = 0;
  var showGhost = true, spin = false;
  var playTimer = null, playOn = false;
  var dirty = true;
  var D0 = 17.5;
  var VIEWS = {
    hero: { yaw: 212, pitch: 23 },
    front: { yaw: 238, pitch: 9 },
    side: { yaw: 270, pitch: 6 },
    top: { yaw: 0, pitch: 88 }
  };

  /* ---- yardımcı: tablo / bilgi / çipler / açıklama ---- */
  var elChips = document.getElementById("w5-gens");
  var elInfo = document.getElementById("w5-info");
  var elHud = document.getElementById("w5-hud");
  var elLegend = document.getElementById("w5-legend");
  var elTable = document.getElementById("w5-table");
  var elNotePlan = document.getElementById("w5-planform-note");
  var elNoteAir = document.getElementById("w5-airfoil-note");
  var elNoteLd = document.getElementById("w5-ld-note");
  var elNoteJ = document.getElementById("w5-j-note");
  var evoGens = [];
  try {
    var evo = JSON.parse(document.getElementById("evo-data").textContent);
    if (evo && evo.length) { evoGens = evo.map(function (e) { return e.generation; }); }
  } catch (err2) { evoGens = []; }

  function buildChips() {
    var html = "";
    for (var i = 0; i < M; i++) {
      var g = G[i], ge = g.genes;
      html += '<button type="button" class="w5-chip" data-i="' + i + '">Gen ' +
        g.generation + "<small>" + esc(ge.airfoil.name) + " · λ " +
        fx(ge.taper, 2) + "</small></button>";
    }
    elChips.innerHTML = html;
  }
  function buildTable() {
    var h = "<thead><tr><th>Gen</th><th>Profil</th><th>Açıklık m</th><th>Alan m²</th>" +
      "<th>AR</th><th>λ</th><th>Burulma °</th><th>m</th><th>t</th>" +
      "<th>CL VLM</th><th>CDi VLM</th><th>L/D top</th><th>Δ L/D</th><th>α trim °</th>" +
      "<th>L/D af</th><th>güven</th><th>J planform</th><th>Δ J</th><th>Değ. (af+pf)</th></tr></thead><tbody>";
    var g0 = G[0];
    for (var i = 0; i < M; i++) {
      var g = G[i], ge = g.genes, lay = g.geometry.layout;
      var v = g.aero.vlm, af = g.aero.airfoil, pf = g.aero.planform;
      var arA = g.optimization.airfoil_rounds;
      var arP = g.optimization.planform_rounds;
      var evA = arA.length ? arA[arA.length - 1].evaluations : 0;
      var evP = arP.length ? arP[arP.length - 1].evaluations : 0;
      var evTxt = g.generation === g0.generation ? "taban" : (evA + " + " + evP);
      var ldD = i === 0 ? "—" : deltaSpan(v.L_over_D_total, g0.aero.vlm.L_over_D_total, 2, false, true);
      var jD = i === 0 ? "—" : deltaSpan(pf.J, g0.aero.planform.J, 5, true, true);
      h += '<tr data-i="' + i + '"><td>Gen ' + g.generation + "</td><td>" +
        esc(ge.airfoil.name) + "</td><td>" + fx(lay.span_m, 2) + "</td><td>" +
        fx(lay.area_m2, 2) + "</td><td>" + fx(lay.aspect_ratio, 2) + "</td><td>" +
        fx(ge.taper, 3) + "</td><td>" + fx(ge.tip_twist_deg, 2) + "</td><td>" +
        fx(ge.airfoil.m, 4) + "</td><td>" + fx(ge.airfoil.t, 4) + "</td><td>" +
        fx(v.CL, 4) + "</td><td>" + fx(v.CDi, 5) + "</td><td>" + fx(v.L_over_D_total, 2) +
        "</td><td>" + ldD + "</td><td>" + fx(v.alpha_trim_deg, 2) + "</td><td>" +
        fx(af.L_over_D, 2) + "</td><td>" + fx(af.confidence, 3) + "</td><td>" +
        fx(pf.J, 6) + "</td><td>" + jD + "</td><td>" + evTxt + "</td></tr>";
    }
    elTable.innerHTML = h + "</tbody>";
  }
  function kv(label, value) {
    return "<div><span>" + label + "</span><span>" + value + "</span></div>";
  }
  function buildInfo(i) {
    var g = G[i], g0 = G[0], ge = g.genes, lay = g.geometry.layout;
    var v = g.aero.vlm, af = g.aero.airfoil, pf = g.aero.planform;
    var src = (g.source && g.source.run_dir) ? String(g.source.run_dir) : "";
    var h = '<div class="w5-info-head">Gen ' + g.generation + " · " + esc(ge.airfoil.name) +
      '<span title="' + esc(src) + '">' + esc(src) + "</span></div>";
    h += '<div class="w5-sect">Genler (morfoloji)</div><div class="w5-kv">' +
      kv("Kamber m", fx(ge.airfoil.m, 4)) + kv("Kamber konumu p", fx(ge.airfoil.p, 3)) +
      kv("Kalınlık t", fx(ge.airfoil.t, 4)) + kv("Taper λ", fx(ge.taper, 4)) +
      kv("Uç burulma", fx(ge.tip_twist_deg, 2) + "°") + kv("Dihedral", fx(ge.dihedral_deg, 2) + "°") +
      "</div>";
    h += '<div class="w5-sect">Geometri (sözleşme + yerleşim)</div><div class="w5-kv">' +
      kv("Açıklık", fx(lay.span_m, 2) + " m") + kv("Kanat alanı", fx(lay.area_m2, 2) + " m²") +
      kv("Aspect ratio", fx(lay.aspect_ratio, 2)) + kv("Süpürme", fx(lay.sweep_deg, 1) + "°") +
      kv("Kök kord", fx(lay.root_chord_m, 3) + " m") + kv("Uç kord", fx(lay.tip_chord_m, 3) + " m") +
      kv("MAC", fx(lay.mac_m, 3) + " m") + kv("Yatay kuyruk", fx(lay.hstab_area_m2, 2) + " m²") +
      "</div>";
    h += '<div class="w5-sect">Aero — VLM (tam uçak) + NeuralFoil (profil)</div><div class="w5-kv">' +
      kv("CL (trim)", fx(v.CL, 4)) + kv("CDi VLM", fx(v.CDi, 5)) +
      kv("L/D toplam", fx(v.L_over_D_total, 2)) + kv("Cm", fx(v.Cm, 4)) +
      kv("α trim", fx(v.alpha_trim_deg, 2) + "°") + kv("Panel", String(v.panels)) +
      kv("L/D profil", fx(af.L_over_D, 2)) + kv("CD profil", fx(af.CD, 5)) +
      kv("α profil", fx(af.alpha_deg, 2) + "°") + kv("Güven", fx(af.confidence, 3)) +
      kv("ΔCp aralığı", fx(v.cp_min, 2) + " … " + fx(v.cp_max, 2)) + kv("J planform", fx(pf.J, 6)) +
      "</div>";
    var ar = g.optimization.airfoil_rounds;
    var pr = g.optimization.planform_rounds;
    var air = ar.length ? ar[ar.length - 1] : null;
    var pln = pr.length ? pr[pr.length - 1] : null;
    h += '<div class="w5-sect">Bu neslin optimizasyon turu</div><div class="w5-optline">';
    if (air) {
      h += "<b>Airfoil</b> (" + esc(air.method.split(" — ")[0]) + "): L/D " +
        fx(air.L_over_D_before, 2) + " → <b>" + fx(air.L_over_D_after, 2) +
        "</b> · " + air.evaluations + " değ., " + air.iterations + " iter.<br>";
    }
    if (pln) {
      h += "<b>Planform</b> (" + esc(pln.method.split(" — ")[0]) + "): J " +
        fx(pln.J_before, 5) + " → <b>" + fx(pln.J_after, 5) + "</b> · taper " +
        fx(pln.taper_before, 3) + " → " + fx(pln.taper_after, 3) + ", burulma " +
        fx(pln.twist_before_deg, 2) + "° → " + fx(pln.twist_after_deg, 2) +
        "° · " + pln.evaluations + " değ.";
    }
    h += "</div>";
    if (i > 0) {
      h += '<div class="w5-sect">Gen ' + g0.generation + "'a göre değişim</div><div class=\"w5-kv\">" +
        kv("L/D toplam", deltaSpan(v.L_over_D_total, g0.aero.vlm.L_over_D_total, 2, false, true)) +
        kv("CDi VLM", deltaSpan(v.CDi, g0.aero.vlm.CDi, 5, true, true)) +
        kv("L/D profil", deltaSpan(af.L_over_D, g0.aero.airfoil.L_over_D, 2, false, true)) +
        kv("J planform", deltaSpan(pf.J, g0.aero.planform.J, 5, true, true)) +
        kv("Taper", deltaSpan(ge.taper, g0.genes.taper, 3, false, false)) +
        kv("Açıklık", deltaSpan(lay.span_m, g0.geometry.layout.span_m, 2, false, false)) +
        "</div>";
    }
    elInfo.innerHTML = h;
  }
  function buildLegend() {
    var g = G[cur];
    var h = "";
    if (mode === "cp" || mode === "flow") {
      var mx = genCpMax(g);
      var bar = "linear-gradient(90deg";
      for (var s = 0; s <= 6; s++) { bar += ", " + cpCss(s / 6) + " " + (s / 6 * 100).toFixed(0) + "%"; }
      bar += ")";
      h += '<span><span class="sw" style="background:' + cpCss(0.02) +
        '"></span>ΔCp panel yükü (VLM): <span class="w5-grad"><b>0.00</b><span class="bar" style="background:' +
        bar + '"></span><b>' + mx.toFixed(2) + "</b></span> " +
        '<span class="w5-muted">— F<sub>n</sub>/(q·A); yüzey basıncı değil, üst/alt yüzey aynı paneli paylaşır; gövde/kanopi/lüle renksiz</span></span>';
      if (mode === "flow") {
        h += '<span><span class="sw" style="background:#7dd3fc"></span>VLM akış çizgileri: 8 tohum × 44 adım, 11 m (V = ' +
          fx(g.aero.vlm.velocity_mps, 0) + " m/s, α = " + fx(g.aero.vlm.alpha_trim_deg, 2) + "°)</span>";
      }
      elLegend.innerHTML = h;
      return;
    }
    var present = {};
    var regs = g.mesh.regions;
    for (var i = 0; i < regs.length; i++) { present[regs[i]] = 1; }
    for (var r = 0; r < REG_ORDER.length; r++) {
      var key = REG_ORDER[r];
      if (!present[key]) { continue; }
      var c = REG[key].rgb;
      var col = "rgb(" + c[0] + "," + c[1] + "," + c[2] + ")";
      h += '<span><span class="sw" style="background:' + col + '"></span>' + REG[key].label +
        ' <span class="w5-muted">(' + key + ")</span></span>";
    }
    elLegend.innerHTML = h;
  }
  function updateHud() {
    var g = G[cur], ge = g.genes;
    var modeName = { surface: "Yüzey (bölge renkleri)", cp: "Basınç ΔCp (VLM panel yükü)",
      flow: "Akış (ΔCp + VLM akış çizgileri)", wire: "Tel kafes" }[mode];
    var h = "<b>Gen " + g.generation + "</b> · " + esc(ge.airfoil.name) + " · λ " +
      fx(ge.taper, 2) + " · burulma " + fx(ge.tip_twist_deg, 2) + "° · " +
      fx(g.geometry.layout.span_m, 2) + " m · " + fx(g.geometry.layout.area_m2, 2) + " m²<br>" +
      "<span class=\"w5-dim\">" + modeName + "</span>";
    if (morph) {
      var pct = Math.round(morph.f * 100);
      h += "<br><span class=\"w5-dim\">morf: Gen " + G[morph.from].generation + " → Gen " +
        G[morph.to].generation + " (%" + pct + ")</span>";
    }
    elHud.innerHTML = h;
  }
  /* ---- 3B görüntüleyici: kamera, izdüşüm, painter sıralı çizim ---- */
  var cv = document.getElementById("w5-canvas");
  var ctx = cv.getContext("2d");
  var W = 0, H = 0, DPR = 1;
  var NV = G[0].mesh.vertices.length, NQ = G[0].mesh.quads.length;
  var WV = new Float32Array(NV * 3);
  var P = new Float32Array(NV * 3);
  var PG = new Float32Array(NV * 3);
  var CPQ = new Float32Array(NQ);
  var qDepth = new Float32Array(NQ);
  var order = new Array(NQ);
  var GP = new Float32Array(6);
  var dragging = false;
  (function () {
    for (var gi = 0; gi < M; gi++) {
      var g = G[gi], pm = g.mesh;
      g._v = pm.vertices; g._q = pm.quads; g._r = pm.regions; g._cp = pm.cp;
      g._nq = pm.quads.length; g._cpMax = genCpMax(g);
    }
    for (var k = 0; k < NQ; k++) { order[k] = k; }
  })();

  function resize3D() {
    var cw = cv.clientWidth || 800;
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    W = cw; H = cv.clientHeight || 580;
    var pw = Math.max(1, Math.round(W * DPR)), ph = Math.max(1, Math.round(H * DPR));
    if (cv.width !== pw || cv.height !== ph) { cv.width = pw; cv.height = ph; }
    dirty = true;
  }
  function makeCam() {
    var psi = yaw * DEG, phi = pitch * DEG;
    var cp = Math.cos(phi), sp = Math.sin(phi), cy = Math.cos(psi), sy = Math.sin(psi);
    var d = [cp * cy, cp * sy, sp];
    var r = [-sy, cy, 0];
    var u = [-cy * sp, -sy * sp, cp];
    var f = [-d[0], -d[1], -d[2]];
    var tgt = [7.5 + tx, ty, 0.35 + tz];
    var eye = [tgt[0] + d[0] * dist, tgt[1] + d[1] * dist, tgt[2] + d[2] * dist];
    var hx = LIGHT[0] + d[0], hy = LIGHT[1] + d[1], hz = LIGHT[2] + d[2];
    var hn = Math.sqrt(hx * hx + hy * hy + hz * hz) || 1;
    return { d: d, r: r, u: u, f: f, eye: eye, focal: 1.15 * H, cx: W / 2,
      cy: H / 2 + 4, half: [hx / hn, hy / hn, hz / hn] };
  }
  function projPoint(cam, x, y, z, out, o) {
    var px = x - cam.eye[0], py = y - cam.eye[1], pz = z - cam.eye[2];
    var zs = px * cam.f[0] + py * cam.f[1] + pz * cam.f[2];
    if (zs < 0.1) { out[o + 2] = -1e9; return; }
    var s = cam.focal / zs;
    out[o] = cam.cx + (px * cam.r[0] + py * cam.r[1] + pz * cam.r[2]) * s;
    out[o + 1] = cam.cy - (px * cam.u[0] + py * cam.u[1] + pz * cam.u[2]) * s;
    out[o + 2] = zs;
  }
  function drawGrid(cam) {
    var z = -1.05;
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(120,150,190,0.14)";
    ctx.beginPath();
    var x, y;
    for (x = -1; x <= 17; x += 2) {
      projPoint(cam, x, -8, z, GP, 0); projPoint(cam, x, 8, z, GP, 3);
      if (GP[2] > 0.1 && GP[5] > 0.1) { ctx.moveTo(GP[0], GP[1]); ctx.lineTo(GP[3], GP[4]); }
    }
    for (y = -8; y <= 8; y += 2) {
      projPoint(cam, -1, y, z, GP, 0); projPoint(cam, 17, y, z, GP, 3);
      if (GP[2] > 0.1 && GP[5] > 0.1) { ctx.moveTo(GP[0], GP[1]); ctx.lineTo(GP[3], GP[4]); }
    }
    ctx.stroke();
  }
  function sortQuads(q, nq) {
    for (var j = 0; j < nq; j++) {
      var qq = q[j];
      qDepth[j] = (P[3 * qq[0] + 2] + P[3 * qq[1] + 2] + P[3 * qq[2] + 2] + P[3 * qq[3] + 2]) * 0.25;
      order[j] = j;
    }
    order.sort(function (a, b) { return qDepth[b] - qDepth[a]; });
  }
  function drawGhost(cam, gh) {
    var v = gh._v, q = gh._q, nq = gh._nq, i, k;
    for (i = 0, k = 0; i < v.length; i++, k += 3) {
      projPoint(cam, v[i][0], v[i][1], v[i][2], PG, k);
    }
    ctx.strokeStyle = "rgba(170,192,220,0.24)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (var j = 0; j < nq; j++) {
      var qq = q[j];
      var ka = 3 * qq[0], kb = 3 * qq[1], kc = 3 * qq[2], kd = 3 * qq[3];
      if (PG[ka + 2] < 0.1 || PG[kb + 2] < 0.1 || PG[kc + 2] < 0.1 || PG[kd + 2] < 0.1) { continue; }
      ctx.moveTo(PG[ka], PG[ka + 1]); ctx.lineTo(PG[kb], PG[kb + 1]);
      ctx.lineTo(PG[kc], PG[kc + 1]); ctx.lineTo(PG[kd], PG[kd + 1]);
      ctx.closePath();
    }
    ctx.stroke();
  }
  function drawSolid(cam, tg) {
    var q = tg._q, regs = tg._r, nq = tg._nq;
    sortQuads(q, nq);
    var lx = LIGHT[0], ly = LIGHT[1], lz = LIGHT[2];
    var hx = cam.half[0], hy = cam.half[1], hz = cam.half[2];
    var ex = cam.eye[0], ey = cam.eye[1], ez = cam.eye[2];
    var cpMode = (mode === "cp" || mode === "flow");
    var cpMax = tg._cpMax;
    var flowDim = (mode === "flow");
    for (var oi = 0; oi < nq; oi++) {
      var qi = order[oi];
      var quad = q[qi];
      var k0 = 3 * quad[0], k1 = 3 * quad[1], k2 = 3 * quad[2], k3 = 3 * quad[3];
      if (P[k0 + 2] < 0.1 || P[k1 + 2] < 0.1 || P[k2 + 2] < 0.1 || P[k3 + 2] < 0.1) { continue; }
      var ax = WV[k2] - WV[k0], ay = WV[k2 + 1] - WV[k0 + 1], az = WV[k2 + 2] - WV[k0 + 2];
      var bx = WV[k3] - WV[k1], by = WV[k3 + 1] - WV[k1 + 1], bz = WV[k3 + 2] - WV[k1 + 2];
      var nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
      var nl = Math.sqrt(nx * nx + ny * ny + nz * nz);
      var reg = regs[qi];
      var base, specK;
      if (cpMode) {
        if (!LIFT[reg]) { base = [32, 42, 60]; specK = 0.12; }
        else { base = cpRgb(CPQ[qi] / cpMax); specK = 0.28; }
      } else {
        var RR = REG[reg] || REG.fuselage;
        base = RR.rgb; specK = RR.spec;
      }
      var bright = 0.45, spec = 0;
      if (nl > 1e-9) {
        nx /= nl; ny /= nl; nz /= nl;
        var cx = 0.25 * (WV[k0] + WV[k1] + WV[k2] + WV[k3]);
        var cy = 0.25 * (WV[k0 + 1] + WV[k1 + 1] + WV[k2 + 1] + WV[k3 + 1]);
        var cz = 0.25 * (WV[k0 + 2] + WV[k1 + 2] + WV[k2 + 2] + WV[k3 + 2]);
        if (nx * (ex - cx) + ny * (ey - cy) + nz * (ez - cz) < 0) { nx = -nx; ny = -ny; nz = -nz; }
        var lam = nx * lx + ny * ly + nz * lz;
        if (lam < 0) { lam = 0; }
        bright = 0.40 + 0.62 * lam;
        var hdot = nx * hx + ny * hy + nz * hz;
        if (hdot > 0 && specK > 0) { spec = Math.pow(hdot, 26) * specK; }
        if (flowDim) { bright = bright * 0.82 + 0.12; }
      }
      var r = base[0] * bright + spec * 235, g = base[1] * bright + spec * 240,
        b = base[2] * bright + spec * 255;
      if (r > 255) { r = 255; } if (g > 255) { g = 255; } if (b > 255) { b = 255; }
      ctx.beginPath();
      ctx.moveTo(P[k0], P[k0 + 1]); ctx.lineTo(P[k1], P[k1 + 1]);
      ctx.lineTo(P[k2], P[k2 + 1]); ctx.lineTo(P[k3], P[k3 + 1]);
      ctx.closePath();
      ctx.fillStyle = "rgb(" + (r | 0) + "," + (g | 0) + "," + (b | 0) + ")";
      ctx.fill();
      ctx.strokeStyle = "rgba(8,12,20,0.30)";
      ctx.lineWidth = 0.55;
      ctx.stroke();
    }
  }
  function drawWire(cam, tg) {
    var q = tg._q, regs = tg._r, nq = tg._nq;
    sortQuads(q, nq);
    ctx.lineWidth = 1.05;
    ctx.lineJoin = "round";
    var dref = dist * 1.45;
    for (var oi = 0; oi < nq; oi++) {
      var qi = order[oi];
      var quad = q[qi];
      var k0 = 3 * quad[0], k1 = 3 * quad[1], k2 = 3 * quad[2], k3 = 3 * quad[3];
      if (P[k0 + 2] < 0.1 || P[k1 + 2] < 0.1 || P[k2 + 2] < 0.1 || P[k3 + 2] < 0.1) { continue; }
      var reg = regs[qi];
      var RR = REG[reg] || REG.fuselage;
      var cue = 1.58 - qDepth[qi] / dref;
      if (cue < 0.26) { cue = 0.26; } if (cue > 1) { cue = 1; }
      var al = cue * (LIFT[reg] ? 0.95 : 0.78);
      ctx.strokeStyle = "rgba(" + RR.rgb[0] + "," + RR.rgb[1] + "," + RR.rgb[2] + "," + al.toFixed(2) + ")";
      ctx.beginPath();
      ctx.moveTo(P[k0], P[k0 + 1]); ctx.lineTo(P[k1], P[k1 + 1]);
      ctx.lineTo(P[k2], P[k2 + 1]); ctx.lineTo(P[k3], P[k3 + 1]);
      ctx.closePath();
      ctx.stroke();
    }
    ctx.lineJoin = "miter";
  }
  function slPos(pts, n, pos, out) {
    if (pos <= 0) { out[0] = pts[0]; out[1] = pts[1]; out[2] = pts[2]; return out[2] > 0.1; }
    if (pos >= n - 1) {
      var e = 3 * (n - 1);
      out[0] = pts[e]; out[1] = pts[e + 1]; out[2] = pts[e + 2];
      return out[2] > 0.1;
    }
    var ix = Math.floor(pos), fr = pos - ix, k0 = 3 * ix, k1 = k0 + 3;
    if (pts[k0 + 2] < 0.1 || pts[k1 + 2] < 0.1) { return false; }
    out[0] = pts[k0] + (pts[k1] - pts[k0]) * fr;
    out[1] = pts[k0 + 1] + (pts[k1 + 1] - pts[k0 + 1]) * fr;
    out[2] = pts[k0 + 2];
    return true;
  }
  function drawStreamlines(cam, sr, tg, f, now) {
    var SA = sr.streamlines || [], SB = tg.streamlines || [];
    var nl = Math.max(SA.length, SB.length);
    if (!nl) { return; }
    var lines = [], l, k;
    for (l = 0; l < nl; l++) {
      var la = SA[l] || null, lb = SB[l] || null;
      var n = la && lb ? Math.min(la.length, lb.length) : (la ? la.length : lb.length);
      if (n < 2) { continue; }
      var pts = new Float32Array(n * 3);
      for (k = 0; k < n; k++) {
        var pa = la && la[k] ? la[k] : lb[k];
        var pb = lb && lb[k] ? lb[k] : la[k];
        projPoint(cam, pa[0] + (pb[0] - pa[0]) * f, pa[1] + (pb[1] - pa[1]) * f,
          pa[2] + (pb[2] - pa[2]) * f, pts, k * 3);
      }
      lines.push({ pts: pts, n: n });
    }
    ctx.lineCap = "round";
    for (l = 0; l < lines.length; l++) {
      var L = lines[l], q = L.pts, started = false;
      ctx.beginPath();
      for (k = 0; k < L.n; k++) {
        if (q[3 * k + 2] < 0.1) { started = false; continue; }
        if (!started) { ctx.moveTo(q[3 * k], q[3 * k + 1]); started = true; }
        else { ctx.lineTo(q[3 * k], q[3 * k + 1]); }
      }
      ctx.strokeStyle = "rgba(125,211,252,0.30)";
      ctx.lineWidth = 1.3;
      ctx.stroke();
    }
    var phase = (now * 0.00042) % 1;
    var A = [0, 0, 0], B = [0, 0, 0];
    for (l = 0; l < lines.length; l++) {
      var Ln = lines[l], qp = Ln.pts, nn = Ln.n;
      var spanLen = Math.max(3.5, (nn - 1) * 0.11);
      for (var pu = 0; pu < 2; pu++) {
        var s = ((phase + l * 0.091 + pu * 0.5) % 1) * (nn - 1);
        var steps = 6;
        for (var st = 0; st < steps; st++) {
          var w = (st + 1) / steps;
          var a0 = s - spanLen * (1 - st / steps), a1 = s - spanLen * (1 - (st + 1) / steps);
          if (a1 < 0 || a0 > nn - 1.0001) { continue; }
          if (!slPos(qp, nn, a0, A) || !slPos(qp, nn, Math.min(a1, nn - 1.0001), B)) { continue; }
          ctx.beginPath();
          ctx.moveTo(A[0], A[1]); ctx.lineTo(B[0], B[1]);
          ctx.strokeStyle = "rgba(224,242,254," + (0.10 + 0.85 * w * w).toFixed(3) + ")";
          ctx.lineWidth = 1.1 + 2.4 * w;
          ctx.stroke();
        }
        if (s >= 0 && s <= nn - 1 && slPos(qp, nn, Math.min(s, nn - 1.0001), A)) {
          ctx.save();
          ctx.shadowColor = "rgba(125,211,252,0.95)";
          ctx.shadowBlur = 10;
          ctx.fillStyle = "#fff7d6";
          ctx.beginPath();
          ctx.arc(A[0], A[1], 2.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }
    }
    ctx.lineCap = "butt";
  }
  function drawScene() {
    var now = clockNow();
    if (!W) { resize3D(); }
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.clearRect(0, 0, W, H);
    var cam = makeCam();
    var tg = G[cur];
    var sr = tg, f = 1, finished = false;
    if (morph) {
      var raw = (now - morph.t0) / morph.dur;
      if (raw < 0) { raw = 0; }
      if (raw >= 1) { f = 1; finished = true; }
      else {
        f = raw < 0.5 ? 2 * raw * raw : 1 - 2 * (1 - raw) * (1 - raw);
        sr = G[morph.from];
      }
      morph.f = f;
    }
    var VA = sr._v, VB = tg._v;
    var i, k;
    if (f >= 1) {
      for (i = 0, k = 0; i < NV; i++, k += 3) {
        var a = VA[i]; WV[k] = a[0]; WV[k + 1] = a[1]; WV[k + 2] = a[2];
      }
    } else {
      for (i = 0, k = 0; i < NV; i++, k += 3) {
        var a2 = VA[i], b2 = VB[i];
        WV[k] = a2[0] + (b2[0] - a2[0]) * f;
        WV[k + 1] = a2[1] + (b2[1] - a2[1]) * f;
        WV[k + 2] = a2[2] + (b2[2] - a2[2]) * f;
      }
    }
    var cpA = sr._cp, cpB = tg._cp;
    for (i = 0; i < NQ; i++) {
      CPQ[i] = f >= 1 ? cpB[i] : cpA[i] + (cpB[i] - cpA[i]) * f;
    }
    for (i = 0, k = 0; i < NV; i++, k += 3) {
      projPoint(cam, WV[k], WV[k + 1], WV[k + 2], P, k);
    }
    drawGrid(cam);
    var ghostIdx = -1;
    if (showGhost && !morph && cur > 0) { ghostIdx = cur - 1; }
    if (ghostIdx >= 0) { drawGhost(cam, G[ghostIdx]); }
    if (mode === "wire") { drawWire(cam, tg); } else { drawSolid(cam, tg); }
    if (mode === "flow") { drawStreamlines(cam, sr, tg, f, now); }
    if (finished) { morph = null; }
    updateHud();
  }
  /* ---- grafikler: planform, airfoil, L/D eğrisi, J eğrisi ---- */
  function chartCtx(cvx) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = cvx.clientWidth || 500, h = cvx.clientHeight || 280;
    var pw = Math.max(1, Math.round(w * dpr)), ph = Math.max(1, Math.round(h * dpr));
    if (cvx.width !== pw || cvx.height !== ph) { cvx.width = pw; cvx.height = ph; }
    var c = cvx.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, w, h);
    return { c: c, w: w, h: h };
  }
  function niceTicks(lo, hi, count) {
    if (!(hi > lo)) { hi = lo + 1; }
    var span = hi - lo;
    var step = Math.pow(10, Math.floor(Math.log(span / count) / Math.LN10));
    var err = span / count / step;
    if (err >= 7.5) { step *= 10; } else if (err >= 3.5) { step *= 5; } else if (err >= 1.5) { step *= 2; }
    var start = Math.ceil(lo / step - 1e-9) * step;
    var out = [];
    for (var v = start; v <= hi + step * 1e-6; v += step) { out.push(v); }
    return { ticks: out, step: step };
  }
  function fmtTick(v, step) {
    var d = step >= 1 ? 0 : (step >= 0.1 ? 1 : (step >= 0.01 ? 2 : (step >= 0.001 ? 3 : (step >= 0.0001 ? 4 : 5))));
    return v.toFixed(d);
  }
  function wingPoly(lay) {
    var half = lay.span_m / 2, ts = Math.tan(lay.sweep_deg * DEG);
    var xr = lay.x_wing_le_m, cr = lay.root_chord_m, ct = lay.tip_chord_m;
    var xte = xr + ts * half;
    return [[xr, 0], [xte, half], [xte + ct, half], [xr + cr, 0], [xte + ct, -half], [xte, -half]];
  }
  function hstabPoly(lay) {
    var half = lay.hstab_span_m / 2, ts = Math.tan(30 * DEG);
    var xr = lay.x_hstab_le_m, cr = lay.hstab_root_chord_m, ct = lay.hstab_tip_chord_m;
    var xte = xr + ts * half;
    return [[xr, 0], [xte, half], [xte + ct, half], [xr + cr, 0], [xte + ct, -half], [xte, -half]];
  }
  function tracePoly(c, pts, X, Y, fillCss, strokeCss, lw) {
    c.beginPath();
    for (var i = 0; i < pts.length; i++) {
      if (i === 0) { c.moveTo(X(pts[i][0]), Y(pts[i][1])); }
      else { c.lineTo(X(pts[i][0]), Y(pts[i][1])); }
    }
    c.closePath();
    if (fillCss) { c.fillStyle = fillCss; c.fill(); }
    if (strokeCss) { c.strokeStyle = strokeCss; c.lineWidth = lw || 1.5; c.stroke(); }
  }
  function drawPlanform() {
    var o = chartCtx(document.getElementById("w5-planform")), c = o.c, w = o.w, h = o.h;
    var g = G[cur], lay = g.geometry.layout, i, k;
    var maxSpan = 0;
    for (i = 0; i < M; i++) { maxSpan = Math.max(maxSpan, G[i].geometry.layout.span_m); }
    var xmin = -0.6, xmax = 15.8, yhalf = maxSpan / 2 + 0.65;
    var sc = Math.min((w - 24) / (xmax - xmin), (h - 26) / (2 * yhalf));
    var ox = (w - (xmax - xmin) * sc) / 2 - xmin * sc;
    var oy = h / 2 + 2;
    function X(x) { return ox + x * sc; }
    function Y(y) { return oy - y * sc; }
    c.fillStyle = "rgba(120,140,170,0.14)";
    c.strokeStyle = "rgba(120,140,170,0.35)";
    c.lineWidth = 1;
    c.beginPath();
    c.ellipse(X(7.515), oy, 7.515 * sc, Math.max(5, 0.66 * sc), 0, 0, Math.PI * 2);
    c.fill(); c.stroke();
    c.strokeStyle = "rgba(120,140,170,0.30)";
    c.setLineDash([4, 4]);
    c.beginPath(); c.moveTo(X(0), oy); c.lineTo(X(15.03), oy); c.stroke();
    c.setLineDash([]);
    for (i = 0; i < M; i++) {
      if (i === cur) { continue; }
      tracePoly(c, wingPoly(G[i].geometry.layout), X, Y, genCss(i, 0.05), genCss(i, 0.62), 1.4);
      tracePoly(c, hstabPoly(G[i].geometry.layout), X, Y, null, genCss(i, 0.26), 1);
    }
    tracePoly(c, hstabPoly(lay), X, Y, "rgba(56,176,164,0.14)", "rgba(80,200,186,0.85)", 1.6);
    tracePoly(c, wingPoly(lay), X, Y, genCss(cur, 0.26), genCss(cur, 1), 2.4);
    var half = lay.span_m / 2, ts = Math.tan(lay.sweep_deg * DEG);
    var xte = lay.x_wing_le_m + ts * half;
    c.strokeStyle = "rgba(255,255,255,0.55)"; c.lineWidth = 1;
    c.beginPath(); c.moveTo(X(xte), Y(half)); c.lineTo(X(xte + lay.tip_chord_m), Y(half)); c.stroke();
    c.beginPath(); c.moveTo(X(xte), Y(-half)); c.lineTo(X(xte + lay.tip_chord_m), Y(-half)); c.stroke();
    var ym = lay.y_mac_m, xm = lay.x_wing_le_m + ts * ym;
    c.strokeStyle = "rgba(255,255,255,0.75)"; c.lineWidth = 1.2; c.setLineDash([5, 3]);
    c.beginPath(); c.moveTo(X(xm), Y(ym)); c.lineTo(X(xm + lay.mac_m), Y(ym)); c.stroke();
    c.beginPath(); c.moveTo(X(xm), Y(-ym)); c.lineTo(X(xm + lay.mac_m), Y(-ym)); c.stroke();
    c.setLineDash([]);
    c.fillStyle = "#ffd166";
    c.strokeStyle = "#1b2434"; c.lineWidth = 1.5;
    c.beginPath(); c.arc(X(lay.x_cg_m), oy, 4, 0, Math.PI * 2); c.fill(); c.stroke();
    c.font = "10.5px 'Segoe UI', system-ui, sans-serif";
    c.textBaseline = "top"; c.textAlign = "left";
    c.fillStyle = genCss(cur, 1);
    c.fillText("Gen " + g.generation + " · λ " + fx(g.genes.taper, 3) + " · b " + fx(lay.span_m, 2) +
      " m · süpürme " + fx(lay.sweep_deg, 0) + "°", 6, 4);
    c.fillStyle = "#7f96b5";
    c.fillText("kök kiriş " + fx(lay.root_chord_m, 2) + " m → uç kiriş " + fx(lay.tip_chord_m, 2) +
      " m · MAC " + fx(lay.mac_m, 2) + " m · CG x = " + fx(lay.x_cg_m, 2) + " m", 6, 18);
    var sbx = 10, sby = h - 10;
    c.strokeStyle = "#9fb4d0"; c.lineWidth = 1.5;
    c.beginPath(); c.moveTo(sbx, sby); c.lineTo(sbx + 5 * sc, sby); c.stroke();
    c.beginPath();
    c.moveTo(sbx, sby - 4); c.lineTo(sbx, sby + 4);
    c.moveTo(sbx + 5 * sc, sby - 4); c.lineTo(sbx + 5 * sc, sby + 4);
    c.stroke();
    c.textBaseline = "bottom"; c.fillStyle = "#9fb4d0";
    c.fillText("5 m", sbx + 5 * sc + 6, sby + 4);
    var note = "";
    for (i = 0; i < M; i++) {
      var la = G[i].geometry.layout;
      note += '<span style="white-space:nowrap;margin-right:10px"><span style="display:inline-block;width:9px;height:9px;border-radius:2px;background:' +
        genCss(i, 0.95) + ';margin-right:4px"></span>Gen ' + G[i].generation + ": b " + fx(la.span_m, 2) +
        " m, S " + fx(la.area_m2, 2) + " m², λ " + fx(G[i].genes.taper, 3) + "</span>";
    }
    elNotePlan.innerHTML = note +
      '<br><span class="w5-muted">Üstten bakış (x sağa, yukarı = sağ kanat +y); dihedral ve burulma izdüşümde görünmez. ' +
      "Sarı nokta referans CG (x = kök LE + tan(Λ)·y<sub>MAC</sub> + cg_fraction·MAC), kesikli beyaz kısa çizgi MAC kirişi; " +
      "turkuaz: yatay kuyruk. Genişlik ölçeği iki panelde ortaktır.</span>";
  }
  function drawAirfoil() {
    var o = chartCtx(document.getElementById("w5-airfoil")), c = o.c, w = o.w, h = o.h;
    var g = G[cur], af = g.genes.airfoil, i, k;
    var x0 = 44, x1 = w - 26;
    var chordPx = Math.min(x1 - x0, 440);
    var vx = 2.4;
    var baseY = h * 0.60;
    var sx = chordPx, sy = chordPx * vx;
    function PX(u) { return x0 + u * sx; }
    function PZ(z) { return baseY - z * sy; }
    c.font = "10px 'Segoe UI', system-ui, sans-serif";
    c.strokeStyle = "rgba(70,90,125,0.30)"; c.lineWidth = 1;
    c.fillStyle = "#5d7290"; c.textAlign = "center"; c.textBaseline = "top";
    for (k = 0; k <= 4; k++) {
      var u = k / 4;
      c.beginPath(); c.moveTo(PX(u), 32); c.lineTo(PX(u), h - 22); c.stroke();
      c.fillText("x/c " + u.toFixed(2), PX(u), h - 18);
    }
    c.strokeStyle = "rgba(159,180,208,0.55)"; c.setLineDash([5, 4]);
    c.beginPath(); c.moveTo(PX(0), baseY); c.lineTo(PX(1), baseY); c.stroke();
    c.setLineDash([]);
    for (i = 0; i < M; i++) {
      if (i === cur) { continue; }
      var lp = airfoilLoop(G[i], 13);
      c.beginPath();
      for (k = 0; k < lp.length; k++) {
        if (k === 0) { c.moveTo(PX(lp[k][0]), PZ(lp[k][1])); }
        else { c.lineTo(PX(lp[k][0]), PZ(lp[k][1])); }
      }
      c.closePath();
      c.strokeStyle = genCss(i, 0.58); c.lineWidth = 1.4; c.stroke();
    }
    var lpS = airfoilLoop(g, 13);
    c.beginPath();
    for (k = 0; k < lpS.length; k++) {
      if (k === 0) { c.moveTo(PX(lpS[k][0]), PZ(lpS[k][1])); }
      else { c.lineTo(PX(lpS[k][0]), PZ(lpS[k][1])); }
    }
    c.closePath();
    c.fillStyle = genCss(cur, 0.16); c.fill();
    c.strokeStyle = genCss(cur, 1); c.lineWidth = 2.5; c.stroke();
    var nc = 13;
    c.beginPath();
    for (k = 0; k < nc; k++) {
      var up = lpS[k], lo = lpS[lpS.length - 1 - k];
      var mx = 0.5 * (up[0] + lo[0]), mz = 0.5 * (up[1] + lo[1]);
      if (k === 0) { c.moveTo(PX(mx), PZ(mz)); } else { c.lineTo(PX(mx), PZ(mz)); }
    }
    c.strokeStyle = "rgba(255,255,255,0.65)"; c.setLineDash([3, 3]); c.lineWidth = 1.2; c.stroke();
    c.setLineDash([]);
    var maxT = 0, maxK = 0;
    for (k = 0; k < nc; k++) {
      var tv = lpS[k][1] - lpS[lpS.length - 1 - k][1];
      if (tv > maxT) { maxT = tv; maxK = k; }
    }
    var pT = lpS[maxK], pB = lpS[lpS.length - 1 - maxK];
    var bx = PX(0.5 * (pT[0] + pB[0]));
    c.strokeStyle = "#ffd166"; c.lineWidth = 1.2;
    c.beginPath(); c.moveTo(bx, PZ(pT[1])); c.lineTo(bx, PZ(pB[1])); c.stroke();
    c.beginPath();
    c.moveTo(bx - 3, PZ(pT[1]) + 4); c.lineTo(bx, PZ(pT[1])); c.lineTo(bx + 3, PZ(pT[1]) + 4);
    c.moveTo(bx - 3, PZ(pB[1]) - 4); c.lineTo(bx, PZ(pB[1])); c.lineTo(bx + 3, PZ(pB[1]) - 4);
    c.stroke();
    c.fillStyle = "#ffd166"; c.textAlign = "left"; c.textBaseline = "middle";
    c.fillText("t " + fx(af.t, 4) + " (%" + fx(af.t * 100, 1) + ")", bx + 7, PZ(0.5 * (pT[1] + pB[1])));
    c.textAlign = "left"; c.textBaseline = "top"; c.fillStyle = genCss(cur, 1);
    c.fillText("Gen " + g.generation + " · " + af.name + " — m " + fx(af.m, 4) + ", p " + fx(af.p, 3) +
      ", t " + fx(af.t, 4), 6, 4);
    c.fillStyle = "#7f96b5";
    c.fillText("NeuralFoil: L/D " + fx(g.aero.airfoil.L_over_D, 2) + " · CD " + fx(g.aero.airfoil.CD, 5) +
      " · α " + fx(g.aero.airfoil.alpha_deg, 2) + "° (CL = " + fx(g.aero.airfoil.CL_target, 2) +
      ") · dikey ölçek ×" + vx.toFixed(1), 6, 17);
    var note = "";
    for (i = 0; i < M; i++) {
      var ga = G[i].genes.airfoil;
      note += '<span style="white-space:nowrap;margin-right:10px"><span style="display:inline-block;width:9px;height:9px;border-radius:2px;background:' +
        genCss(i, 0.95) + ';margin-right:4px"></span>Gen ' + G[i].generation + " " + esc(ga.name) +
        " (L/D " + fx(G[i].aero.airfoil.L_over_D, 1) + ")</span>";
    }
    elNoteAir.innerHTML = note +
      '<br><span class="w5-muted">Kesikli beyaz: kamber çizgisi; sarı: en kalın kesit (t). Eşit kord (1.0); ' +
      "görünürlük için dikey eksen " + vx.toFixed(1) + "× büyütülmüştür.</span>";
  }
  function plotXY(c, w, h, cfg) {
    var mL = 52, mR = 18, mT = 24, mB = 36;
    var pw = w - mL - mR, ph = h - mT - mB;
    var xmax = cfg.xmax, ymin = cfg.ymin, ymax = cfg.ymax;
    function X(x) { return mL + (xmax > 0 ? x / xmax : 0) * pw; }
    function Y(y) { return mT + (1 - (y - ymin) / (ymax - ymin)) * ph; }
    c.font = "10px 'Segoe UI', system-ui, sans-serif";
    var yt = niceTicks(ymin, ymax, 4);
    yt.ticks.forEach(function (v) {
      if (v < ymin - 1e-9 || v > ymax + 1e-9) { return; }
      var py = Y(v);
      c.strokeStyle = "rgba(70,90,125,0.30)"; c.lineWidth = 1;
      c.beginPath(); c.moveTo(mL, py); c.lineTo(mL + pw, py); c.stroke();
      c.fillStyle = "#7f96b5"; c.textAlign = "right"; c.textBaseline = "middle";
      c.fillText(fmtTick(v, yt.step), mL - 6, py);
    });
    c.textBaseline = "top";
    var nt = 5, prev = -1;
    for (var t = 0; t <= nt; t++) {
      var xv = Math.round(xmax * t / nt);
      if (xv === prev) { continue; }
      prev = xv;
      var px = X(xv);
      c.strokeStyle = "rgba(70,90,125,0.16)"; c.lineWidth = 1;
      c.beginPath(); c.moveTo(px, mT); c.lineTo(px, mT + ph); c.stroke();
      c.fillStyle = "#5d7290"; c.textAlign = "center"; c.fillText(String(xv), px, mT + ph + 5);
    }
    c.fillStyle = "#5d7290"; c.textAlign = "right";
    c.fillText(cfg.xlabel || "değerlendirme #", mL + pw, mT + ph + 19);
    (cfg.genMarks || []).forEach(function (gm) {
      var px2 = X(gm.x);
      if (gm.line !== false) {
        c.strokeStyle = "rgba(255,209,102,0.30)"; c.setLineDash([4, 3]); c.lineWidth = 1;
        c.beginPath(); c.moveTo(px2, mT); c.lineTo(px2, mT + ph); c.stroke(); c.setLineDash([]);
      }
      if (gm.label) {
        c.fillStyle = "#b79a55"; c.textBaseline = "bottom";
        if (gm.center) { c.textAlign = "center"; c.fillText(gm.label, px2, mT - 4); }
        else { c.textAlign = "left"; c.fillText(gm.label, px2 + 3, mT - 4); }
      }
    });
    cfg.series.forEach(function (s) {
      c.strokeStyle = s.color; c.lineWidth = s.width || 2; c.setLineDash(s.dash || []);
      c.beginPath();
      var started = false;
      s.points.forEach(function (p) {
        if (!num(p[1])) { started = false; return; }
        var px3 = X(p[0]), py3 = Y(p[1]);
        if (!started) { c.moveTo(px3, py3); started = true; } else { c.lineTo(px3, py3); }
      });
      c.stroke(); c.setLineDash([]);
      if (s.dots) {
        c.fillStyle = s.color;
        s.points.forEach(function (p) {
          if (!num(p[1])) { return; }
          c.beginPath(); c.arc(X(p[0]), Y(p[1]), s.dotR || 1.8, 0, Math.PI * 2); c.fill();
        });
      }
    });
    return { X: X, Y: Y, mL: mL, mT: mT, pw: pw, ph: ph };
  }
  function drawRoundDots(c, map, ends, labelFn, digits) {
    ends.forEach(function (e) {
      if (!num(e.y)) { return; }
      var px = map.X(e.x), py = map.Y(e.y);
      c.beginPath(); c.arc(px, py, 4.2, 0, Math.PI * 2);
      c.fillStyle = genCss(e.gi, 1); c.fill();
      c.strokeStyle = "#ffffff"; c.lineWidth = 1.4; c.stroke();
    });
    ends.forEach(function (e) {
      if (!num(e.y)) { return; }
      var px = map.X(e.x), py = map.Y(e.y);
      var txt = labelFn(e, digits);
      c.font = "10px 'Segoe UI', system-ui, sans-serif"; c.fillStyle = "#dbe4f0";
      c.textBaseline = "bottom";
      var est = txt.length * 5.8 + 14;
      if (px - map.mL < est) {
        c.textAlign = "left"; c.fillText(txt, px + 7, py - 4);
      } else {
        c.textAlign = "right"; c.fillText(txt, px - 6, py - 4);
      }
    });
  }
  function genMarkCfg(marks) {
    var out = [];
    for (var i = 0; i < marks.length; i++) {
      if (i > 0) { out.push({ x: marks[i].x0, label: "", line: true }); }
      out.push({ x: 0.5 * (marks[i].x0 + marks[i].x1), label: marks[i].label, line: false, center: true });
    }
    return out;
  }
  function drawLdChart() {
    var o = chartCtx(document.getElementById("w5-ld")), c = o.c, w = o.w, h = o.h;
    var raw = [], best = [], ends = [], marks = [], x = 0, gbest = -1e9, i, j, r;
    for (i = 0; i < M; i++) {
      var g = G[i], allRounds = g.optimization.airfoil_rounds || [];
      /* Payload'daki turlar kümülatiftir (gen0..gen i); eğriye yalnız bu neslin
         kendi turu girer (son eleman). */
      var rounds = allRounds.length ? [allRounds[allRounds.length - 1]] : [];
      var xStart = x;
      for (r = 0; r < rounds.length; r++) {
        var rd = rounds[r], tr = rd.trace || [];
        for (j = 0; j < tr.length; j++) {
          var val = tr[j].L_over_D;
          x += 1;
          if (!num(val) || val < -100) { continue; }
          raw.push([x, val]);
          if (val > gbest) { gbest = val; }
          best.push([x, gbest]);
        }
        var after = rd.L_over_D_after;
        if (num(after) && after > gbest) { gbest = after; best.push([x, gbest]); }
        ends.push({ x: x, y: after, gen: g.generation, gi: i });
      }
      marks.push({ x0: xStart, x1: x, label: "Gen " + g.generation });
    }
    var vals = raw.map(function (p) { return p[1]; });
    ends.forEach(function (e) { if (num(e.y)) { vals.push(e.y); } });
    var ymin = Math.min.apply(null, vals), ymax = Math.max.apply(null, vals);
    var pad = Math.max(2, (ymax - ymin) * 0.12);
    ymin -= pad; ymax += pad;
    var cfgMarks = genMarkCfg(marks);
    var map = plotXY(c, w, h, { xmax: x, ymin: ymin, ymax: ymax, genMarks: cfgMarks, series: [
      { color: "rgba(125,211,252,0.55)", width: 1.2, dots: true, dotR: 1.8, points: raw },
      { color: "#ffd166", width: 2.4, points: best }
    ] });
    drawRoundDots(c, map, ends, function (e, d) { return fx(e.y, d); }, 2);
    var g0 = G[0].aero.airfoil.L_over_D, gN = G[M - 1].aero.airfoil.L_over_D;
    var pct = g0 ? (gN - g0) / Math.abs(g0) * 100 : 0;
    var parts = [];
    for (i = 0; i < M; i++) { parts.push("Gen " + G[i].generation + " " + fx(G[i].aero.airfoil.L_over_D, 2)); }
    elNoteLd.innerHTML = "Toplam <b>" + x + "</b> NeuralFoil değerlendirmesi (her nokta bir (m, p, t) adayı) · en iyi L/D: " +
      parts.join(" → ") + " · toplam <b>" + (pct >= 0 ? "+" : "") + fx(pct, 1) + "%</b><br>" +
      '<span class="w5-muted"><span style="display:inline-block;width:16px;height:3px;background:#ffd166;vertical-align:2px;margin-right:4px"></span>o ana kadarki en iyi L/D · ' +
      '<span style="display:inline-block;width:16px;height:3px;background:rgba(125,211,252,0.7);vertical-align:2px;margin:0 4px 0 10px"></span>ham değerlendirme izi · kesikli dikey çizgi: nesil başı (her nesil önceki en iyiden başlar)</span>';
  }
  function drawJChart() {
    var o = chartCtx(document.getElementById("w5-j")), c = o.c, w = o.w, h = o.h;
    var pj = [], pcd = [], ends = [], marks = [], x = 0, i, j, r;
    for (i = 0; i < M; i++) {
      var g = G[i], allRounds = g.optimization.planform_rounds || [];
      var rounds = allRounds.length ? [allRounds[allRounds.length - 1]] : [];
      var xStart = x;
      for (r = 0; r < rounds.length; r++) {
        var rd = rounds[r], tr = rd.trace || [];
        for (j = 0; j < tr.length; j++) {
          x += 1;
          if (num(tr[j].J)) { pj.push([x, tr[j].J]); }
          if (num(tr[j].CDi)) { pcd.push([x, tr[j].CDi]); }
        }
        ends.push({ x: x, y: rd.J_after, gen: g.generation, gi: i, taper: rd.taper_after });
      }
      marks.push({ x0: xStart, x1: x, label: "Gen " + g.generation });
    }
    var vals = pj.map(function (p) { return p[1]; }).concat(pcd.map(function (p) { return p[1]; }));
    var ymin = Math.min.apply(null, vals), ymax = Math.max.apply(null, vals);
    var pad = Math.max(0.0004, (ymax - ymin) * 0.10);
    ymin -= pad; ymax += pad;
    var cfgMarks = genMarkCfg(marks);
    var map = plotXY(c, w, h, { xmax: x, ymin: ymin, ymax: ymax, genMarks: cfgMarks, series: [
      { color: "rgba(125,211,252,0.75)", width: 1.4, dash: [5, 3], points: pcd },
      { color: "#ffd166", width: 2.2, dots: true, dotR: 1.3, points: pj }
    ] });
    drawRoundDots(c, map, ends, function (e, d) { return fx(e.y, 5) + " (λ " + fx(e.taper, 2) + ")"; }, 5);
    var j0 = G[0].aero.planform.J, jN = G[M - 1].aero.planform.J;
    var j1 = M > 1 ? G[1].aero.planform.J : j0;
    var l0 = G[0].geometry.layout, l1 = G[M > 1 ? 1 : 0].geometry.layout;
    var pct = j0 ? (jN - j0) / Math.abs(j0) * 100 : 0;
    var parts = [];
    for (i = 0; i < M; i++) { parts.push(fx(G[i].aero.planform.J, 5)); }
    elNoteJ.innerHTML = "Toplam <b>" + x + "</b> planform değerlendirmesi (Powell; her nokta bir (taper, burulma) adayı) · J: " +
      parts.join(" → ") + " · toplam <b>" + (pct >= 0 ? "+" : "") + fx(pct, 1) + "%</b><br>" +
      '<span class="w5-muted"><span style="display:inline-block;width:16px;height:3px;background:#ffd166;vertical-align:2px;margin-right:4px"></span>J = CDi<sub>kanat,trim</sub> + μ·eğilme (μ ' +
      fx(G[0].aero.planform.mu, 4) + ') · <span style="display:inline-block;width:16px;height:0;border-top:2px dashed rgba(125,211,252,0.85);vertical-align:3px;margin:0 4px 0 10px"></span>CDi<sub>kanat,trim</sub> · ' +
      "gen0→gen1 düşüşünün büyük kısmı açıklık " + fx(l0.span_m, 2) + "→" + fx(l1.span_m, 2) +
      " m (AR " + fx(l0.aspect_ratio, 2) + "→" + fx(l1.aspect_ratio, 2) + ") etkisidir; gen1→gen" +
      G[M - 1].generation + " J " + fx(j1, 5) + " → " + fx(jN, 5) + " (taper/burulma turları).</span>";
  }
  function drawCharts() {
    drawPlanform();
    drawAirfoil();
    drawLdChart();
    drawJChart();
  }

  /* ---- arayüz olayları ---- */
  var btnPlay = document.getElementById("w5-play");
  var elPlayState = document.getElementById("w5-play-state");
  var mainSlider = document.getElementById("gen-slider");
  function updateChrome() {
    var chips = elChips.querySelectorAll(".w5-chip"), i;
    for (i = 0; i < chips.length; i++) {
      chips[i].className = "w5-chip" + (Number(chips[i].getAttribute("data-i")) === cur ? " active" : "");
    }
    var rows = elTable.querySelectorAll("tbody tr");
    for (i = 0; i < rows.length; i++) {
      rows[i].className = Number(rows[i].getAttribute("data-i")) === cur ? "active" : "";
    }
    buildInfo(cur);
    buildLegend();
    updateHud();
    drawCharts();
  }
  function morphIdxForGen(gen) {
    for (var k = 0; k < M; k++) { if (G[k].generation === gen) { return k; } }
    return -1;
  }
  function syncMain() {
    if (!mainSlider || !evoGens.length) { return; }
    var ei = evoGens.indexOf(G[cur].generation);
    if (ei < 0) { return; }
    if (Number(mainSlider.value) !== ei) {
      mainSlider.value = String(ei);
      try { mainSlider.dispatchEvent(new Event("input", { bubbles: true })); } catch (e) { /* eski tarayıcı */ }
    }
  }
  function setGen(i, animate, fromUser) {
    i = Math.max(0, Math.min(M - 1, i));
    if (i === cur && !morph) { updateChrome(); return; }
    var prev = cur;
    cur = i;
    if (animate && prev !== i) {
      morph = { from: prev, to: i, t0: clockNow(), dur: 750, f: 0 };
    } else {
      morph = null;
    }
    updateChrome();
    if (fromUser) { syncMain(); }
    dirty = true;
  }
  function stopPlay() {
    if (playTimer) { clearInterval(playTimer); playTimer = null; }
    playOn = false;
    btnPlay.textContent = "▶ Morf oynat";
    elPlayState.textContent = "";
  }
  function togglePlay() {
    if (playOn) { stopPlay(); return; }
    playOn = true;
    btnPlay.textContent = "⏸ Duraklat";
    elPlayState.textContent = "0.75 sn morph + 0.85 sn bekleme";
    if (cur >= M - 1) { setGen(0, false, true); }
    playTimer = setInterval(function () { setGen((cur + 1) % M, true, true); }, 1600);
  }
  elChips.addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest(".w5-chip") : null;
    if (!b) { return; }
    stopPlay();
    setGen(Number(b.getAttribute("data-i")), true, true);
  });
  elTable.addEventListener("click", function (ev) {
    var tr = ev.target.closest ? ev.target.closest("tr[data-i]") : null;
    if (!tr) { return; }
    stopPlay();
    setGen(Number(tr.getAttribute("data-i")), true, true);
  });
  document.getElementById("w5-modes").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-mode]") : null;
    if (!b) { return; }
    mode = b.getAttribute("data-mode");
    var btns = this.querySelectorAll("button[data-mode]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].className = "w5-btn" + (btns[i] === b ? " active" : "");
    }
    buildLegend(); updateHud(); dirty = true;
  });
  document.getElementById("w5-views").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-view]") : null;
    if (!b) { return; }
    var v = VIEWS[b.getAttribute("data-view")];
    if (!v) { return; }
    yaw = v.yaw; pitch = v.pitch; dist = D0; tx = 0; ty = 0; tz = 0;
    dirty = true;
  });
  document.getElementById("w5-ghost").addEventListener("change", function () { showGhost = this.checked; dirty = true; });
  document.getElementById("w5-spin").addEventListener("change", function () { spin = this.checked; dirty = true; });
  document.getElementById("w5-step-back").addEventListener("click", function () { stopPlay(); setGen(cur - 1, true, true); });
  document.getElementById("w5-step-fwd").addEventListener("click", function () { stopPlay(); setGen(cur + 1, true, true); });
  btnPlay.addEventListener("click", function () { togglePlay(); });
  if (mainSlider) {
    mainSlider.addEventListener("input", function () {
      if (!evoGens.length) { return; }
      var gi = evoGens[Number(mainSlider.value)];
      var mi = morphIdxForGen(gi);
      if (mi >= 0 && mi !== cur) { stopPlay(); setGen(mi, false, false); }
    });
  }

  /* ---- 3B fare/tekerlek denetimleri ---- */
  var dragState = null;
  cv.addEventListener("pointerdown", function (ev) {
    dragState = { x: ev.clientX, y: ev.clientY, pan: (ev.button === 2 || ev.shiftKey), id: ev.pointerId };
    dragging = true;
    cv.classList.add("dragging");
    if (cv.setPointerCapture) { try { cv.setPointerCapture(ev.pointerId); } catch (e) { /* yok */ } }
    ev.preventDefault();
  });
  cv.addEventListener("pointermove", function (ev) {
    if (!dragState) { return; }
    var dx = ev.clientX - dragState.x, dy = ev.clientY - dragState.y;
    dragState.x = ev.clientX; dragState.y = ev.clientY;
    if (dragState.pan) {
      var cam = makeCam();
      var k = dist / cam.focal;
      tx -= (cam.r[0] * dx - cam.u[0] * dy) * k;
      ty -= (cam.r[1] * dx - cam.u[1] * dy) * k;
      tz -= (cam.r[2] * dx - cam.u[2] * dy) * k;
    } else {
      yaw -= dx * 0.42;
      pitch += dy * 0.36;
      if (pitch > 89) { pitch = 89; }
      if (pitch < -80) { pitch = -80; }
    }
    dirty = true;
  });
  function endDrag() {
    if (!dragState) { return; }
    dragState = null;
    dragging = false;
    cv.classList.remove("dragging");
  }
  cv.addEventListener("pointerup", endDrag);
  cv.addEventListener("pointercancel", endDrag);
  cv.addEventListener("contextmenu", function (ev) { ev.preventDefault(); });
  cv.addEventListener("wheel", function (ev) {
    ev.preventDefault();
    dist *= Math.exp(ev.deltaY * 0.0011);
    if (dist < 9) { dist = 9; }
    if (dist > 75) { dist = 75; }
    dirty = true;
  }, { passive: false });
  cv.addEventListener("dblclick", function () {
    yaw = VIEWS.hero.yaw; pitch = VIEWS.hero.pitch; dist = D0; tx = 0; ty = 0; tz = 0;
    dirty = true;
  });
  window.addEventListener("resize", function () {
    resize3D();
    drawCharts();
    dirty = true;
  });

  /* ---- döngü + başlatma ---- */
  var lastT = 0;
  function loop() {
    var now = clockNow();
    if (!lastT) { lastT = now; }
    var dt = Math.min(64, Math.max(0, now - lastT));
    lastT = now;
    if (spin && !dragState) {
      yaw += dt * 0.008;
      if (yaw > 360) { yaw -= 360; }
      dirty = true;
    }
    if (morph) { dirty = true; }
    if (mode === "flow" || dirty) {
      drawScene();
      dirty = false;
    }
    window.requestAnimationFrame(loop);
  }

  /* Test/otomasyon kancası: W5Studio.jump(3), W5Studio.setMode("cp"), ... */
  window.W5Studio = {
    jump: function (i) { stopPlay(); setGen(i, false, true); },
    setGen: function (i, animate) { stopPlay(); setGen(i, animate !== false, true); },
    setMode: function (m) {
      var b = document.querySelector('#w5-modes button[data-mode="' + m + '"]');
      if (b) { b.click(); }
    },
    setView: function (name) {
      var b = document.querySelector('#w5-views button[data-view="' + name + '"]');
      if (b) { b.click(); }
    },
    setAngles: function (y, p, d) {
      yaw = y; pitch = p;
      if (num(d)) { dist = d; }
      dirty = true;
    },
    setGhost: function (on) {
      var el = document.getElementById("w5-ghost");
      el.checked = !!on; showGhost = !!on; dirty = true;
    },
    state: function () {
      return { cur: cur, gen: G[cur].generation, mode: mode, yaw: yaw, pitch: pitch,
        dist: dist, morph: morph ? morph.f : null, count: M };
    }
  };

  buildChips();
  buildTable();
  resize3D();
  updateChrome();
  dirty = true;
  window.requestAnimationFrame(loop);
})();
"""

