"""W6 — Yönetim paneli gömülü HTML/CSS/JS varlıkları (``admin.server`` için).

Tek sayfa: Panel (dashboard) · Senaryo Listesi (oluşturucu + CSV yükle) ·
Değerlendirme (metrik kartları, RCA, outcome, tablo, iş detayı + telemetri
grafiği) · Kuyruk (iş listesi, retry/iptal). Harici bağımlılık yoktur; tüm
veri ``/api/*`` uçlarından gelir. ``__TOKEN__`` yer tutucusu sunucu tarafından
token (ya da boş dize) ile değiştirilir.
"""

from __future__ import annotations

ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>KOVAN 2.0 — Yönetim Paneli (W6)</title>
<style>
  :root { color-scheme: dark; --bg: #0e1420; --panel: #141c2b; --card: #0f1725; --line: #26324a;
          --line2: #1f2b42; --text: #dbe4f0; --mut: #8fa3bd; --dim: #5d7290; --gold: #ffd166;
          --green: #34d399; --red: #f87171; --blue: #60a5fa; --amber: #f59e0b; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text);
         font-family: "Segoe UI", system-ui, sans-serif; font-size: 13.5px; }
  code, .mono { font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; }
  header { display: flex; gap: 18px; align-items: center; padding: 12px 20px 8px;
           flex-wrap: wrap; border-bottom: 1px solid var(--line2); }
  header h1 { margin: 0; font-size: 19px; }
  header .sub { margin: 3px 0 0; color: var(--mut); font-size: 12.5px; }
  .brand { flex: 1 1 380px; }
  .pills { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .pill { font-size: 11.5px; padding: 4px 9px; border-radius: 999px; border: 1px solid var(--line);
          background: #101827; color: var(--mut); white-space: nowrap; }
  .pill b { color: var(--text); font-weight: 600; }
  .pill.good { border-color: #1f6f55; color: #9ce8c8; }
  .pill.warn { border-color: #7a5a17; color: #ffd98a; }
  .pill.bad { border-color: #7f2d2d; color: #ffb3b3; }
  .refresh { display: flex; gap: 8px; align-items: center; font-size: 12px; color: var(--mut); }
  nav.tabs { display: flex; gap: 6px; padding: 10px 20px 0; flex-wrap: wrap; }
  nav.tabs button { background: transparent; border: 1px solid var(--line); border-bottom: none;
                    border-radius: 8px 8px 0 0; color: var(--mut); padding: 8px 16px; cursor: pointer;
                    font-size: 13px; }
  nav.tabs button.active { background: var(--panel); color: var(--gold); border-color: #3b4c6e;
                           font-weight: 600; }
  main { padding: 0 20px 30px; }
  section.tab { background: var(--panel); border: 1px solid var(--line); border-radius: 0 10px 10px 10px;
                padding: 14px 16px; }
  section.tab[hidden] { display: none; }
  .card { background: var(--card); border: 1px solid var(--line2); border-radius: 9px;
          padding: 10px 12px 10px; margin-bottom: 12px; }
  .card h2 { margin: 0 0 8px; font-size: 13.5px; color: #c7d5e8; font-weight: 600; }
  .card h3 { margin: 10px 0 5px; font-size: 12px; color: #9fb4d0; font-weight: 600; }
  .hint { font-weight: 400; color: var(--dim); font-size: 11px; margin-left: 6px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px;
           margin-bottom: 12px; }
  .stat { background: var(--card); border: 1px solid var(--line2); border-radius: 9px;
          padding: 9px 12px; }
  .stat .k { font-size: 11px; color: var(--dim); text-transform: uppercase; letter-spacing: .06em; }
  .stat .v { font-size: 22px; font-weight: 600; color: var(--text); margin-top: 2px;
             font-variant-numeric: tabular-nums; }
  .stat .n { font-size: 11px; color: var(--mut); margin-top: 2px; }
  .stat.gold .v { color: var(--gold); } .stat.green .v { color: var(--green); }
  .stat.red .v { color: var(--red); } .stat.blue .v { color: var(--blue); }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }
  .grid-builder { display: grid; grid-template-columns: 1.25fr 1fr; gap: 12px; align-items: start; }
  @media (max-width: 1150px) { .grid2, .grid-builder { grid-template-columns: 1fr; } }
  .tablewrap { overflow-x: auto; }
  table.tbl { width: 100%; border-collapse: collapse; font-size: 12px;
              font-variant-numeric: tabular-nums; }
  table.tbl th { text-align: left; color: #7f96b5; font-weight: 500; padding: 4px 6px;
                 border-bottom: 1px solid var(--line); white-space: nowrap; }
  table.tbl td { padding: 4px 6px; border-bottom: 1px solid #182236; white-space: nowrap;
                 color: #cfdbeb; }
  table.tbl td.num, table.tbl th.num { text-align: right; }
  table.tbl tr.click { cursor: pointer; }
  table.tbl tr.click:hover td { background: #16223a; }
  table.tbl tr.sel td { background: #262238; color: #ffe3a3; }
  table.kv { border-collapse: collapse; font-size: 12px; width: 100%; }
  table.kv td { padding: 2px 6px 2px 0; border-bottom: 1px dotted #1f2b42; vertical-align: top; }
  table.kv td:first-child { color: var(--dim); width: 42%; }
  table.kv td:last-child { color: var(--text); font-variant-numeric: tabular-nums; }
  .badge { display: inline-block; font-size: 10.5px; padding: 1px 7px; border-radius: 999px;
           border: 1px solid var(--line); color: var(--mut); background: #101827; }
  .badge.ok, .badge.done, .badge.full_success { border-color: #1f6f55; color: #86efac; }
  .badge.warn, .badge.running, .badge.partial_success { border-color: #7a5a17; color: #fcd34d; }
  .badge.bad, .badge.failed, .badge.failure { border-color: #7f2d2d; color: #fca5a5; }
  .badge.pending { border-color: #33415e; color: #9fb4d0; }
  .badge.canceled { border-color: #3d3d4d; color: #7d8496; }
  .muted { color: var(--dim); }
  input, select, textarea { background: #0b111c; color: var(--text); border: 1px solid #33415e;
                            border-radius: 6px; padding: 5px 8px; font-size: 12.5px;
                            font-family: inherit; }
  input[type=checkbox] { accent-color: var(--gold); }
  input[type=file] { padding: 3px; }
  .form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; margin-bottom: 8px; }
  .form-row label { display: flex; flex-direction: column; gap: 3px; font-size: 11.5px;
                    color: var(--mut); }
  .form-row label.chk { flex-direction: row; align-items: center; gap: 5px; color: var(--mut); }
  .form-row .lbl { font-size: 11.5px; color: var(--mut); }
  .axes-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
               gap: 7px 12px; margin-bottom: 8px; }
  .axes-grid label { display: flex; flex-direction: column; gap: 3px; font-size: 11.5px;
                     color: var(--mut); }
  #ax-failures { display: inline-flex; gap: 10px; flex-wrap: wrap; font-size: 12px; }
  #ax-failures label { flex-direction: row; align-items: center; gap: 4px; color: var(--mut); }
  .btn { font-size: 12px; padding: 6px 12px; border-radius: 7px; border: 1px solid #33415e;
         background: #101827; color: #c7d5e8; cursor: pointer; }
  .btn:hover { border-color: var(--gold); }
  .btn.primary { background: #1d4ed8; border-color: #60a5fa; color: #fff; }
  .btn.primary:hover { background: #2563eb; }
  .btn.danger { border-color: #7f2d2d; color: #fca5a5; }
  .btn.small { padding: 2px 8px; font-size: 11px; }
  .btn[disabled] { opacity: .45; cursor: default; }
  .estimate { font-size: 12px; color: var(--mut); min-height: 18px; margin: 4px 0 6px; }
  .estimate b { color: var(--gold); }
  .result { font-size: 12px; color: var(--mut); line-height: 1.55; }
  .result b { color: var(--text); }
  .result .errlist { color: #fca5a5; }
  .bar { height: 8px; background: #1a2438; border-radius: 4px; overflow: hidden; min-width: 90px; }
  .bar > span { display: block; height: 100%; background: var(--green); }
  .bar > span.part { background: var(--amber); }
  .legend { font-size: 11px; color: var(--dim); margin-top: 4px; }
  .help { font-size: 12px; color: var(--mut); line-height: 1.6; }
  .help p { margin: 4px 0; }
  .help code { background: #0b111c; padding: 1px 5px; border-radius: 4px; color: #c7d5e8; }
  pre.code { background: #0b111c; border: 1px solid var(--line2); border-radius: 6px; padding: 8px;
             font-size: 11px; color: #b9c8dd; max-height: 260px; overflow: auto; margin: 0;
             white-space: pre-wrap; word-break: break-word; }
  canvas#d-chart { width: 100%; height: 360px; background: #0b111c; border-radius: 6px;
                   border: 1px solid var(--line2); display: block; }
  #toast { position: fixed; right: 18px; bottom: 18px; max-width: 420px; background: #1c2740;
           border: 1px solid #3b4c6e; color: var(--text); padding: 9px 14px; border-radius: 8px;
           font-size: 12.5px; box-shadow: 0 6px 24px rgba(0,0,0,.45); z-index: 50; }
  #toast.err { border-color: #7f2d2d; color: #fecaca; }
  #toast[hidden] { display: none; }
  .barrow { display: flex; align-items: center; gap: 8px; margin: 3px 0; font-size: 12px; }
  .barrow .lbl { width: 150px; color: var(--mut); }
  .barrow .bar { flex: 1; }
  .barrow .n { width: 110px; text-align: right; color: var(--text); font-variant-numeric: tabular-nums; }
  .presets { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .delta-good { color: var(--green); font-weight: 600; }
  .delta-bad { color: var(--red); font-weight: 600; }
  .delta-zero { color: var(--mut); }
  .pager { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px;
           font-size: 12px; color: var(--mut); }
  .pager .pinfo { font-variant-numeric: tabular-nums; color: #c7d5e8; }
  .identity { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  #ro-note { margin: 10px 20px 0; padding: 7px 11px; border: 1px solid #7a5a17; border-radius: 8px;
             background: #241d10; color: #ffd98a; font-size: 12px; }
  #ro-note[hidden] { display: none; }
  #login-overlay { position: fixed; inset: 0; z-index: 100; display: flex; align-items: center;
                   justify-content: center; padding: 20px; background: rgba(8, 12, 20, .93); }
  #login-overlay[hidden] { display: none; }
  .login-card { width: 340px; max-width: 100%; display: flex; flex-direction: column; gap: 10px;
                background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
                padding: 22px; box-shadow: 0 12px 40px rgba(0, 0, 0, .5); }
  .login-card h2 { margin: 0; font-size: 17px; }
  .login-card p { margin: 0; }
  .login-card label { display: flex; flex-direction: column; gap: 4px; font-size: 12px;
                      color: var(--mut); }
  .login-card input { width: 100%; padding: 8px 10px; font-size: 13.5px; }
  .login-err { min-height: 18px; color: #fca5a5; font-size: 12px; }
  #login-btn { width: 100%; padding: 8px 12px; font-size: 13px; }
  .btn[hidden] { display: none; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>&#128736;&#65039; KOVAN 2.0 — Yönetim Paneli <span class="mono muted">W6</span></h1>
    <p class="sub">Tek kuyruk &middot; ayrı motor süreçleri &middot; senaryo listesi + CSV + değerlendirme HTML</p>
  </div>
  <div class="pills" id="head-pills"><span class="pill">yükleniyor…</span></div>
  <div class="refresh">
    <label><input type="checkbox" id="auto-refresh" checked> otomatik yenile (3 sn)</label>
    <button class="btn small" id="btn-refresh" type="button">&#8635; Yenile</button>
  </div>
  <div class="identity" id="identity">
    <span class="pill" id="who">—</span>
    <button class="btn small" id="btn-logout" type="button" hidden>Çıkış</button>
  </div>
</header>
<nav class="tabs" id="tabs">
  <button type="button" data-tab="dash" class="active">Panel</button>
  <button type="button" data-tab="builder">Senaryo Listesi</button>
  <button type="button" data-tab="eval">Değerlendirme</button>
  <button type="button" data-tab="queue">Kuyruk</button>
</nav>
<div id="ro-note" hidden><b>salt-okunur rol</b> — yalnız görüntüleme ve indirme yapabilirsiniz; değişiklik kontrolleri gizlendi.</div>
<main>
  <!-- ============================================================ PANEL -->
  <section class="tab" id="tab-dash">
    <div class="cards" id="stat-cards"></div>
    <div class="grid2">
      <div class="card">
        <h2>Engine'ler (motor süreçleri) <span class="hint">kalp atışı 30 sn içindeyse yeşil nokta</span></h2>
        <div class="tablewrap" id="workers-table"></div>
      </div>
      <div class="card">
        <h2>Nasıl çalışır?</h2>
        <div class="help">
          <p><b>1)</b> Motoru ayrı bir terminalde başlat:
            <code>python -m engine.worker --workers 5 --chunk 10</code></p>
          <p><b>2)</b> <b>Senaryo Listesi</b> sekmesinde eksenlerden liste üret (tam çarpım / ağırlıklı)
            ya da CSV yükle; istersen yalnız CSV indir.</p>
          <p><b>3)</b> Kuyruğa eklenen her senaryoyu engine'ler sahiplenir, gerçek JSBSim uçuşuyla koşar;
            sonuçlar <b>Değerlendirme</b> sekmesinde birikir.</p>
          <p class="small">Panel ile motor ayrı süreçlerdir; tek ortak nokta kuyruk dosyasıdır
            (<code id="help-queue-path">—</code>). Panel kapansa da engine çalışır; motorlar kapansa da
            buradan kuyruğa iş ekleyebilirsin.</p>
        </div>
      </div>
    </div>
    <div class="card">
      <h2>Partiler <span class="hint">senaryo listeleri ve ilerlemeleri</span></h2>
      <div class="tablewrap" id="batches-table"></div>
    </div>
    <div class="card">
      <h2>Son işlemler <span class="hint">denetim kaydı (audit)</span></h2>
      <div class="tablewrap" id="audit-table"></div>
    </div>
  </section>

  <!-- ==================================================== SENARYO LİSTESİ -->
  <section class="tab" id="tab-builder" hidden>
    <div class="grid-builder">
      <div class="card">
        <h2>Senaryo Listesi Oluşturucu <span class="hint">eksen listelerinden tam çarpım ya da ağırlıklı örneklem</span></h2>
        <div class="form-row">
          <label>Etiket <input id="b-label" placeholder="ör. Rüzgâr × arıza taraması" style="width:230px"></label>
          <label>Mod
            <select id="b-mode">
              <option value="factorial">Tam çarpım (factorial) — tüm kombinasyonlar</option>
              <option value="weighted">Ağırlıklı örneklem (weighted)</option>
            </select>
          </label>
          <label>Örnek sayısı (weighted) <input id="b-count" type="number" min="1" value="200" style="width:90px"></label>
          <label>Tohum <input id="b-seed" type="number" value="42" style="width:80px"></label>
        </div>
        <div class="form-row">
          <label>Tanım paketi <select id="b-def-key"></select></label>
          <label class="chk"><input type="checkbox" id="b-opt-twins" checked> twin komutları (use_twin_commands)</label>
          <label>cruise_speedup <input id="b-opt-speedup" type="number" step="0.1" min="0.1" value="1" style="width:80px"></label>
          <span class="hint" id="b-def-info"></span>
        </div>
        <div class="axes-grid">
          <label>Rüzgâr hızı (kt) <input id="ax-speeds" value="0,10,20,30,40"></label>
          <label>Rüzgâr yönü (°) <input id="ax-dirs" value="0,45,90,135,180"></label>
          <label>Kütle kesirleri <input id="ax-mass" value="0,0.5,1,1.2"></label>
          <label>CG ofsetleri (m) <input id="ax-cg" value="-0.05,0,0.05"></label>
          <label>Arıza şiddetleri (0..1) <input id="ax-sev" value="1"></label>
          <label>Başlangıç fazları <input id="ax-phases" value="" placeholder="boş = tohumlu otomatik çizim"></label>
        </div>
        <div class="form-row"><span class="lbl">Arıza türleri:</span><span id="ax-failures"></span></div>
        <div class="form-row">
          <label class="chk"><input type="checkbox" id="b-enqueue" checked> Kuyruğa ekle (engine'ler hemen alsın)</label>
          <label class="chk"><input type="checkbox" id="b-reuse" checked> reuse (aynı senaryo + tanım koşulduysa sonucu kullan)</label>
          <label>Öncelik <input id="b-priority" type="number" value="0" style="width:70px"></label>
          <label>Deneme hakkı <input id="b-attempts" type="number" value="2" min="1" style="width:60px"></label>
        </div>
        <div class="form-row presets" id="b-presets"></div>
        <div class="form-row">
          <button id="b-estimate" class="btn" type="button">Kombinasyon sayısını hesapla</button>
          <button id="b-export" class="btn" type="button">&#11015; CSV indir</button>
          <button id="b-generate" class="btn primary" type="button">&#10133; Üret ve kuyruğa ekle</button>
        </div>
        <div id="b-estimate-out" class="estimate"></div>
        <div id="b-result" class="result"></div>
      </div>
      <div class="card">
        <h2>CSV Yükle <span class="hint">düz CSV; zorunlu: hız, yön, kütle, arıza türü</span></h2>
        <div class="form-row"><label>Etiket <input id="u-label" placeholder="ör. dış CSV listesi" style="width:230px"></label></div>
        <div class="form-row"><input type="file" id="u-file" accept=".csv,text/csv"></div>
        <div class="form-row">
          <label class="chk"><input type="checkbox" id="u-enqueue" checked> Kuyruğa ekle</label>
          <label class="chk"><input type="checkbox" id="u-reuse" checked> reuse</label>
          <button id="u-submit" class="btn primary" type="button">&#11014; CSV yükle ve kuyruğa ekle</button>
        </div>
        <div id="u-result" class="result"></div>
        <details class="help" style="margin-top:8px">
          <summary>CSV kolon düzeni (CSV_COLUMNS)</summary>
          <pre id="csv-cols" class="code"></pre>
          <p>Boş bırakılabilen kolonlar varsayılan/türetimle dolar: <code>seed</code> (42),
            <code>profile</code> (full_mission), <code>wind_gust_kt</code> ve <code>wind_shear_*</code>
            (üretici formülleri), <code>cg_offset_m</code> (0), <code>failure_onset_phase</code> (cruise),
            <code>failure_severity</code> (none→0, diğer→1), <code>payload_margin_kg</code> (MTOW üstü:
            kütle−MTOW), <code>scenario_id</code> (içerikten <code>c-…</code>).</p>
        </details>
      </div>
    </div>
  </section>

  <!-- ==================================================== DEĞERLENDİRME -->
  <section class="tab" id="tab-eval" hidden>
    <div class="card">
      <div class="form-row">
        <label>Parti <select id="e-batch" style="min-width:280px"></select></label>
        <label>Karşılaştır <select id="e-compare-batch" style="min-width:200px"></select></label>
        <button id="e-compare" class="btn" type="button">&#8644; Karşılaştır</button>
        <button id="e-refresh" class="btn" type="button">&#8635; Yenile</button>
        <button id="e-csv" class="btn" type="button">&#11015; CSV</button>
        <button id="e-retry" class="btn" type="button">&#8635; Hatalı/iptalleri yeniden dene</button>
        <button id="e-cancel" class="btn" type="button">&#9209; Bekleyenleri iptal et</button>
        <button id="e-delete" class="btn danger" type="button">&#128465; Partiyi sil</button>
      </div>
      <div id="e-head" class="batchhead"></div>
    </div>
    <div id="e-empty" class="card help">Değerlendirilecek parti seçin (ya da <b>Senaryo Listesi</b>'nden yeni bir liste üretin).</div>
    <div id="e-body" hidden>
      <div class="cards" id="e-cards"></div>
      <div class="grid2">
        <div class="card"><h2>Kök neden (RCA) ve başarısızlık sebepleri</h2><div id="e-rca"></div></div>
        <div class="card"><h2>Outcome dağılımı <span class="hint">tamamlanan işler</span></h2><div id="e-outcomes"></div></div>
      </div>
      <div class="card" id="e-compare-out" hidden></div>
      <div class="card"><h2>Kırılım <span class="hint">boyut bazında başarı (tamamlanan işler)</span></h2><div id="e-breakdown" class="grid2"></div></div>
      <div class="card">
        <div class="form-row">
          <label>Durum <select id="e-filter-status">
            <option value="">tümü</option><option value="pending">bekliyor</option>
            <option value="running">koşuyor</option><option value="done">bitti</option>
            <option value="failed">hata</option><option value="canceled">iptal</option></select></label>
          <label>Outcome <select id="e-filter-outcome">
            <option value="">tümü</option><option value="full_success">tam başarı</option>
            <option value="partial_success">yarı başarı</option><option value="failure">başarısız</option>
          </select></label>
          <label>Ara <input id="e-search" placeholder="scenario_id / etiket"></label>
          <span class="hint" id="e-rowcount"></span>
        </div>
        <div class="tablewrap"><table class="tbl" id="e-table"></table></div>
        <div class="pager">
          <button id="e-prev" class="btn small" type="button" disabled>&#9664; Önceki</button>
          <span id="e-page-info" class="pinfo"></span>
          <button id="e-next" class="btn small" type="button" disabled>Sonraki &#9654;</button>
        </div>
      </div>
      <div class="card" id="e-detail-card" hidden>
        <h2>Seçili iş: <span id="d-title" class="mono"></span> <span id="d-infra"></span>
          <button class="btn small" id="d-close" type="button" style="margin-left:8px">kapat</button></h2>
        <div class="grid2">
          <div>
            <h3>Senaryo</h3>
            <table class="kv" id="d-scenario"></table>
            <h3>Özet (flight_summary)</h3>
            <pre class="code" id="d-summary"></pre>
          </div>
          <div>
            <h3>Telemetri (100 Hz CSV)</h3>
            <div id="d-telemetry-msg" class="hint"></div>
            <canvas id="d-chart"></canvas>
          </div>
        </div>
      </div>
    </div>
  </section>

  <!-- ========================================================= KUYRUK -->
  <section class="tab" id="tab-queue" hidden>
    <div class="card">
      <div class="form-row">
        <label>Durum <select id="q-status">
          <option value="">tümü</option><option value="pending">bekliyor</option>
          <option value="running">koşuyor</option><option value="done">bitti</option>
          <option value="failed">hata</option><option value="canceled">iptal</option></select></label>
        <label>Ara <input id="q-search" placeholder="scenario_id / etiket"></label>
        <button id="q-refresh" class="btn" type="button">&#8635; Yenile</button>
        <button id="q-retry-all" class="btn" type="button">&#8635; Tüm hatalı/iptalleri yeniden dene</button>
        <span class="hint" id="q-count"></span>
      </div>
      <div class="tablewrap"><table class="tbl" id="q-table"></table></div>
    </div>
  </section>
</main>
<div id="login-overlay" hidden>
  <form class="login-card" id="login-form" autocomplete="on">
    <h2>&#128736;&#65039; KOVAN 2.0 — Yönetim Paneli</h2>
    <p class="muted">Bu panel için oturum açın.</p>
    <label>Kullanıcı adı
      <input id="login-user" name="username" autocomplete="username" autocapitalize="none" spellcheck="false">
    </label>
    <label>Parola
      <input id="login-pass" name="password" type="password" autocomplete="current-password">
    </label>
    <div id="login-err" class="login-err" role="alert"></div>
    <button id="login-btn" class="btn primary" type="submit">Giriş yap</button>
  </form>
</div>
<div id="toast" hidden></div>
<script>
(function () {
  "use strict";
  var TOKEN = "__TOKEN__";
  var STATE = null, META = null, ME = null, ACTIVE_TAB = "dash";
  var EVAL_BATCH = null, EVAL_DATA = null, EVAL_ROWS = [], SELECTED_JOB = null;
  var EVAL_BREAKDOWN = null, COMPARE = null;
  var EVAL_PAGE = { offset: 0, limit: 100, total: 0, loading: false };
  var EVAL_FILTERS = { status: "", outcome: "", search: "" };
  var EVAL_PAGE_BATCH = null, EVAL_ROWS_SEQ = 0, evalSearchTimer = null;
  var toastTimer = null;

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function fmt(v, d) { return isNum(v) ? v.toFixed(d) : "—"; }
  function pct(v, d) { return isNum(v) ? (100 * v).toFixed(d === undefined ? 1 : d) + "%" : "—"; }
  function dur(sec) {
    if (!isNum(sec) || sec < 0) return "—";
    if (sec < 90) return sec.toFixed(0) + " sn";
    if (sec < 5400) return (sec / 60).toFixed(1) + " dk";
    return (sec / 3600).toFixed(1) + " sa";
  }
  function fmtTime(ts) {
    if (!isNum(ts)) return "—";
    try { return new Date(ts * 1000).toLocaleString("tr-TR"); } catch (e) { return String(ts); }
  }
  function shortHash(h) { return h ? String(h).slice(0, 10) : "—"; }
  function toast(msg, isErr) {
    var el = $("toast");
    el.textContent = msg;
    el.className = isErr ? "err" : "";
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, isErr ? 6500 : 3500);
  }
  function badgeStatus(s) {
    var map = { pending: "bekliyor", running: "koşuyor", done: "bitti", failed: "hata", canceled: "iptal" };
    return '<span class="badge ' + esc(s) + '">' + esc(map[s] || s) + "</span>";
  }
  function workerBadge(s) {
    var map = { idle: ["pending", "boşta"], running: ["running", "koşuyor"], stopped: ["canceled", "durdu"] };
    var it = map[s] || ["pending", s];
    return '<span class="badge ' + it[0] + '">' + esc(it[1]) + "</span>";
  }
  function badgeOutcome(o) {
    if (!o) return '<span class="muted">—</span>';
    var map = { full_success: "tam başarı", partial_success: "yarı başarı", failure: "başarısız" };
    return '<span class="badge ' + esc(o) + '">' + esc(map[o] || o) + "</span>";
  }
  function infraBadge(job) {
    if (!job || !job.infra_failure) return "";
    return '<span class="badge warn" title="watchdog/istisna düşmesi olabilir: failure_reasons boş, max_g 0">altyapı?</span>';
  }
  function statusCell(job) {
    var h = badgeStatus(job.status);
    if (job.cancel_requested && job.status === "running") h += ' <span class="badge warn">iptal istendi</span>';
    var ib = infraBadge(job);
    if (ib) h += " " + ib;
    return h;
  }

  function canWrite() { return !ME || ME.can_write !== false; }
  function canDelete() { return !ME || ME.can_delete !== false; }
  function setControlAllowed(id, allowed) {
    var el = $(id);
    if (!el) return;
    el.hidden = !allowed;
    el.disabled = !allowed;
  }
  function applyRoleUi() {
    var who = $("who"), logout = $("btn-logout"), note = $("ro-note");
    if (who) {
      if (!ME) who.textContent = "giriş gerekli";
      else if (ME.auth_mode === "users") who.textContent = ME.username + " · " + ME.role;
      else if (ME.auth_mode === "token") who.textContent = "token";
      else who.textContent = "açık mod";
    }
    if (logout) logout.hidden = !(ME && ME.auth_mode === "users");
    if (note) note.hidden = !(ME && ME.can_write === false);
    var w = canWrite(), d = canDelete();
    ["b-generate", "u-submit", "e-retry", "e-cancel", "q-retry-all", "b-export"].forEach(function (id) {
      setControlAllowed(id, w);
    });
    setControlAllowed("e-delete", w && d);
  }
  function showLogin(message) {
    var ov = $("login-overlay");
    if (ov) ov.hidden = false;
    if ($("login-err")) $("login-err").textContent = message || "";
    var u = $("login-user");
    if (u) setTimeout(function () {
      if (u.value) $("login-pass").focus(); else u.focus();
    }, 0);
  }
  function requireLogin() {
    var was = !!ME;
    var already = $("login-overlay") && !$("login-overlay").hidden;
    var keep = (already && $("login-err") && $("login-err").textContent) || "";
    ME = null;
    applyRoleUi();
    showLogin(was ? "Oturumun süresi doldu; yeniden giriş yapın." : (already ? keep : ""));
  }
  async function apiFetch(path, body, method) {
    var headers = {};
    if (TOKEN) headers["X-Admin-Token"] = TOKEN;
    var opts = {
      method: method || (body !== undefined ? "POST" : "GET"),
      headers: headers,
      credentials: "same-origin"
    };
    if (body !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    var res = await fetch(path, opts);
    var data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    return { res: res, data: data };
  }
  async function api(path, body, method) {
    var r = await apiFetch(path, body, method), res = r.res, data = r.data;
    if (!res.ok) {
      var msg = (data && data.error) ? data.error : ("HTTP " + res.status);
      var err = new Error(msg);
      err.status = res.status;
      err.data = data;
      if (res.status === 401 && data && data.auth_required) requireLogin();
      throw err;
    }
    return data;
  }
  async function downloadPost(path, body, filename) {
    var headers = {};
    if (TOKEN) headers["X-Admin-Token"] = TOKEN;
    headers["Content-Type"] = "application/json";
    var res = await fetch(path, {
      method: "POST", headers: headers, body: JSON.stringify(body), credentials: "same-origin"
    });
    if (!res.ok) {
      var msg = "HTTP " + res.status, data = null;
      try { data = await res.json(); if (data && data.error) msg = data.error; } catch (e) { /* yok */ }
      var derr = new Error(msg);
      derr.status = res.status;
      derr.data = data;
      if (res.status === 401 && data && data.auth_required) requireLogin();
      throw derr;
    }
    saveBlob(await res.blob(), filename);
  }
  function saveBlob(blob, filename) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 800);
  }
  function csvUrl(batchId) {
    var base = "/api/batches/" + encodeURIComponent(batchId) + "/csv";
    return TOKEN ? base + "?token=" + encodeURIComponent(TOKEN) : base;
  }

  /* ------------------------------------------------------------ sekmeler */
  function switchTab(name) {
    ACTIVE_TAB = name;
    var tabs = document.querySelectorAll("#tabs button");
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].className = tabs[i].getAttribute("data-tab") === name ? "active" : "";
    }
    var sections = ["dash", "builder", "eval", "queue"];
    for (var k = 0; k < sections.length; k++) {
      var el = $("tab-" + sections[k]);
      if (el) el.hidden = sections[k] !== name;
    }
    if (name === "dash") refreshState();
    if (name === "eval") { if (EVAL_BATCH) loadEval(EVAL_BATCH, true); else renderEval(); }
    if (name === "queue") loadQueue();
    if (name === "builder") updateEstimateLocal();
    try {
      var hash = "#tab=" + name + (name === "eval" && EVAL_BATCH ?
        "&batch=" + encodeURIComponent(EVAL_BATCH) : "");
      if (location.hash !== hash) history.replaceState(null, "", hash);
    } catch (e) { /* file:// vb. */ }
  }
  $("tabs").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-tab]") : null;
    if (b) switchTab(b.getAttribute("data-tab"));
  });

  /* ------------------------------------------------------------ panel */
  function renderHeader() {
    var q = STATE.queue, w = STATE.workers || [];
    var alive = 0;
    for (var i = 0; i < w.length; i++) if (w[i].alive) alive++;
    var pills = [];
    pills.push('<span class="pill">kuyruk: <b>' + q.counts.total + '</b> iş</span>');
    pills.push('<span class="pill ' + (q.counts.pending > 0 ? "warn" : "") + '">bekleyen <b>' + q.counts.pending + '</b></span>');
    pills.push('<span class="pill ' + (q.counts.running > 0 ? "warn" : "") + '">koşan <b>' + q.counts.running + '</b></span>');
    pills.push('<span class="pill good">bitti <b>' + q.counts.done + '</b></span>');
    if (q.counts.failed > 0) pills.push('<span class="pill bad">hata <b>' + q.counts.failed + '</b></span>');
    if (q.infra_failures > 0) pills.push('<span class="pill bad">altyapı şüpheli <b>' + esc(q.infra_failures) + '</b></span>');
    pills.push('<span class="pill ' + (alive > 0 ? "good" : "") + '">engine: <b>' + alive + '</b> canlı</span>');
    pills.push('<span class="pill">şema <b>' + esc(q.schema_version) + '</b></span>');
    $("head-pills").innerHTML = pills.join("");
    if ($("help-queue-path")) $("help-queue-path").textContent = q.path || "—";
  }
  function statCard(k, v, n, cls) {
    return '<div class="stat ' + (cls || "") + '"><div class="k">' + esc(k) + '</div><div class="v">' +
      v + '</div><div class="n">' + (n || "&nbsp;") + "</div></div>";
  }
  function renderDashboard() {
    var q = STATE.queue, w = STATE.workers || [], b = STATE.batches || [];
    var cards = [];
    cards.push(statCard("Toplam iş", String(q.counts.total), (q.reused || 0) + " reuse (önceden koşulmuş)", ""));
    cards.push(statCard("Bekleyen", String(q.counts.pending),
      isNum(q.oldest_pending_age_s) ? ("en eski " + dur(q.oldest_pending_age_s) + " önce eklendi") : "kuyruk boş",
      q.counts.pending > 0 ? "gold" : ""));
    cards.push(statCard("Koşan", String(q.counts.running), q.workers_alive + " canlı engine", "blue"));
    cards.push(statCard("Biten", String(q.counts.done),
      "tam " + q.outcomes.full_success + " · yarı " + q.outcomes.partial_success + " · başarısız " + q.outcomes.failure, "green"));
    cards.push(statCard("Hatalı / iptal", q.counts.failed + " / " + q.counts.canceled,
      q.counts.failed > 0 ? "hatalıları Kuyruk sekmesinden yeniden dene" : "", q.counts.failed > 0 ? "red" : ""));
    cards.push(statCard("Tam başarı", pct(q.full_success_rate), "tamamlanan işler üzerinden", "green"));
    cards.push(statCard("Ort. max G", fmt(q.avg_max_g, 2), "tamamlanan uçuşlar", ""));
    cards.push(statCard("Son 60 sn", String(q.done_last_60s),
      "uçuş/dk ≈ " + fmt(q.throughput_per_min, 1) + " · ort. " + fmt(q.avg_wall_s, 1) + " sn/iş", ""));
    $("stat-cards").innerHTML = cards.join("");

    var wh = '<table class="tbl"><thead><tr><th></th><th>worker_id</th><th>pid</th><th>durum</th>' +
      '<th>kalp atışı</th><th>şu an</th><th class="num">parça</th><th class="num">iş (tamam/hata)</th>' +
      "<th>başladı</th></tr></thead><tbody>";
    if (!w.length) {
      wh += '<tr><td colspan="9" class="muted">Henüz engine kaydı yok — ayrı terminalde ' +
        "<code>python -m engine.worker</code> başlatın.</td></tr>";
    }
    for (var i = 0; i < w.length; i++) {
      var x = w[i];
      wh += "<tr><td>" + (x.alive ? '<span style="color:var(--green)">&#9679;</span>' :
        '<span style="color:var(--dim)">&#9675;</span>') + "</td><td class=\"mono\">" + esc(x.worker_id) +
        "</td><td>" + esc(x.pid) + "</td><td>" + workerBadge(x.status) + ' <span class="muted">' +
        esc(x.status) + "</span></td><td>" + fmt(x.heartbeat_age_s, 0) + " sn önce</td><td>" +
        esc(x.current_job || "—") +
        '</td><td class="num">' + x.chunks_done + '</td><td class="num">' + x.jobs_done + " / " +
        x.jobs_failed + "</td><td>" + fmtTime(x.started_at) + "</td></tr>";
    }
    $("workers-table").innerHTML = wh + "</tbody></table>";

    var bh = '<table class="tbl"><thead><tr><th>Etiket / parti</th><th>oluşturma</th><th>kaynak</th>' +
      '<th class="num">senaryo</th><th>ilerleme</th><th class="num">tam başarı</th><th>durum</th><th></th></tr></thead><tbody>';
    if (!b.length) {
      bh += '<tr><td colspan="8" class="muted">Henüz parti yok — <b>Senaryo Listesi</b> sekmesinden üretin ya da CSV yükleyin.</td></tr>';
    }
    for (var j = 0; j < b.length; j++) {
      var it = b[j], c = it.counts;
      var finished = c.done + c.failed + c.canceled;
      var pDone = c.total ? Math.round(100 * c.done / c.total) : 0;
      var pPart = c.total ? Math.round(100 * (c.failed + c.canceled) / c.total) : 0;
      bh += '<tr><td><b>' + esc(it.label || "(etiket yok)") + '</b><br><span class="mono muted">' +
        esc(it.batch_id) + " · " + esc(it.mode || "—") + " · seed " + esc(it.seed === null ? "—" : it.seed) +
        '</span></td><td>' + fmtTime(it.created_at) + '</td><td><span class="badge">' + esc(it.source) +
        '</span></td><td class="num">' + c.total + (c.reused ? ' <span class="muted">(' + c.reused + ' reuse)</span>' : "") +
        '</td><td><div class="bar" title="' + finished + "/" + c.total + '"><span style="width:' + pDone +
        '%"></span><span class="part" style="width:' + pPart + '%"></span></div><span class="legend">bitti ' + c.done +
        " · bekleyen " + c.pending + " · koşan " + c.running + " · hata " + c.failed + " · iptal " + c.canceled +
        '</span></td><td class="num">' + pct(c.full_success_rate) + '</td><td>' +
        (c.running > 0 ? badgeStatus("running") : (c.pending > 0 ? badgeStatus("pending") :
          (c.failed > 0 && c.done === 0 ? badgeStatus("failed") : badgeStatus("done")))) +
        '</td><td><button class="btn small" data-act="eval" data-id="' + esc(it.batch_id) +
        '" type="button">Değerlendir</button> <a class="btn small" href="' + esc(csvUrl(it.batch_id)) +
        '">CSV</a></td></tr>';
    }
    $("batches-table").innerHTML = bh + "</tbody></table>";

    if ($("audit-table")) {
      var au = (STATE && STATE.audit) || [];
      var ah = '<table class="tbl"><thead><tr><th>Zaman</th><th>Aktör</th><th>İşlem</th>' +
        '<th>Hedef</th><th>Ayrıntı</th></tr></thead><tbody>';
      if (!au.length) {
        ah += '<tr><td colspan="5" class="muted">kayıt yok</td></tr>';
      }
      for (var k = 0; k < au.length; k++) {
        var ae = au[k] || {};
        ah += "<tr><td>" + esc(fmtTime(ae.at)) + "</td><td>" + esc(ae.actor || "—") +
          '</td><td><span class="badge">' + esc(ae.action || "—") + "</span></td><td>" +
          esc(ae.target || "—") + "</td><td>" + esc(auditDetail(ae.detail)) + "</td></tr>";
      }
      $("audit-table").innerHTML = ah + "</tbody></table>";
    }
  }
  function auditDetail(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "object") {
      try { return JSON.stringify(v); } catch (e) { return String(v); }
    }
    return String(v);
  }
  $("batches-table").addEventListener("click", async function (ev) {
    var btn = ev.target.closest ? ev.target.closest('button[data-act="eval"]') : null;
    if (!btn) return;
    EVAL_BATCH = btn.getAttribute("data-id");
    $("e-batch").value = EVAL_BATCH;
    switchTab("eval");
    await loadEval(EVAL_BATCH, true);
  });

  async function refreshState() {
    if (!ME) return;
    try {
      STATE = await api("/api/state");
      renderHeader();
      renderDashboard();
      fillBatchSelect();
    } catch (err) {
      toast("Durum alınamadı: " + err.message, true);
    }
  }
  $("btn-refresh").addEventListener("click", function () {
    refreshState();
    if (ACTIVE_TAB === "eval" && EVAL_BATCH) loadEval(EVAL_BATCH, true);
    if (ACTIVE_TAB === "queue") loadQueue();
  });

  /* --------------------------------------------------- senaryo listesi */
  function parseNumList(text, label) {
    var parts = String(text || "").split(",");
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var t = parts[i].trim().replace(",", ".");
      if (t === "") continue;
      var n = Number(t);
      if (!isFinite(n)) throw new Error(label + ": sayı değil — '" + parts[i].trim() + "'");
      out.push(n);
    }
    if (!out.length) throw new Error(label + ": liste boş");
    return out;
  }
  function parseStrList(text) {
    var parts = String(text || "").split(",");
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var t = parts[i].trim();
      if (t !== "") out.push(t);
    }
    return out;
  }
  function checkedFailures() {
    var boxes = document.querySelectorAll("#ax-failures input[type=checkbox]");
    var out = [];
    for (var i = 0; i < boxes.length; i++) if (boxes[i].checked) out.push(boxes[i].value);
    if (!out.length) throw new Error("En az bir arıza türü seçin");
    return out;
  }
  function collectAxes() {
    var phases = parseStrList($("ax-phases").value);
    return {
      speeds_kt: parseNumList($("ax-speeds").value, "Rüzgâr hızı"),
      directions_deg: parseNumList($("ax-dirs").value, "Rüzgâr yönü"),
      mass_fractions: parseNumList($("ax-mass").value, "Kütle kesirleri"),
      cg_offsets_m: parseNumList($("ax-cg").value, "CG ofsetleri"),
      severities: parseNumList($("ax-sev").value, "Şiddetler"),
      onset_phases: phases.length ? phases : null,
      failure_types: checkedFailures()
    };
  }
  function defChoice() {
    var sel = $("b-def-key");
    return {
      def_key: (sel && sel.value) || "__default__",
      options_override: {
        use_twin_commands: $("b-opt-twins").checked,
        cruise_speedup: Number($("b-opt-speedup").value) || 1.0
      }
    };
  }
  function defPresetByKey(key) {
    var list = (META && META.def_presets) || [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].def_key === key) return list[i];
    return null;
  }
  function applyDefOptions(preset) {
    var o = (preset && preset.options) || {};
    var twins = $("b-opt-twins"), sp = $("b-opt-speedup");
    if (twins) twins.checked = (o.use_twin_commands === undefined || o.use_twin_commands === null) ? true : !!o.use_twin_commands;
    if (sp) {
      var v = Number(o.cruise_speedup);
      sp.value = (isNum(v) && v > 0) ? String(v) : "1";
    }
  }
  function renderDefInfo() {
    var sel = $("b-def-key"), info = $("b-def-info");
    if (!sel || !info) return;
    var p = defPresetByKey(sel.value);
    if (!p) { info.textContent = ""; return; }
    var o = p.options || {};
    var parts = [];
    if (p.autopilot_name) parts.push("autopilot " + p.autopilot_name);
    parts.push("nesil " + (p.generation === null || p.generation === undefined ? "—" : p.generation));
    if (p.source) parts.push("kaynak " + p.source);
    parts.push("twin " + (o.use_twin_commands ? "açık" : "kapalı"));
    parts.push("cruise_speedup " + fmt(Number(o.cruise_speedup), 2));
    info.textContent = parts.join(" · ");
  }
  function renderDefPresets() {
    var sel = $("b-def-key");
    if (!sel) return;
    var presets = (META && META.def_presets) || [];
    var html = "";
    if (!presets.length) {
      html = '<option value="__default__">varsayılan paket (sunucu listesi yok)</option>';
    } else {
      for (var i = 0; i < presets.length; i++) {
        var p = presets[i] || {};
        html += '<option value="' + esc(p.def_key) + '">' +
          esc((p.label || p.def_key) + " · " + p.def_key + " · " + shortHash(p.def_hash)) + "</option>";
      }
    }
    sel.innerHTML = html;
    sel.title = (META && META.defs_root) ? ("Tanım paketleri kökü: " + META.defs_root) : "";
    var want = "__default__", hasDefault = false;
    for (var j = 0; j < presets.length; j++) {
      if (presets[j] && presets[j].def_key === "__default__") hasDefault = true;
    }
    if (!hasDefault && presets.length) want = presets[0].def_key;
    sel.value = want;
    applyDefOptions(defPresetByKey(sel.value));
    renderDefInfo();
  }
  function collectBuilder() {
    var mode = $("b-mode").value;
    var defc = defChoice();
    var payload = {
      label: $("b-label").value.trim(),
      notes: "",
      mode: mode,
      seed: Math.trunc(Number($("b-seed").value) || 0),
      axes: collectAxes(),
      weights: null,
      enqueue: $("b-enqueue").checked,
      reuse: $("b-reuse").checked,
      priority: Math.trunc(Number($("b-priority").value) || 0),
      max_attempts: Math.max(1, Math.trunc(Number($("b-attempts").value) || 1)),
      def_key: defc.def_key,
      options_override: defc.options_override
    };
    if (mode === "weighted") {
      payload.count = Math.trunc(Number($("b-count").value) || 0);
      if (payload.count < 1) throw new Error("weighted modda örnek sayısı ≥ 1 olmalı");
    }
    return payload;
  }
  function estimateLocal(payload) {
    var ax = payload.axes, n = 1;
    n *= ax.speeds_kt.length * ax.directions_deg.length * ax.mass_fractions.length * ax.cg_offsets_m.length;
    if (payload.mode === "weighted") return { mode: "weighted", total: payload.count, weighted: true };
    var nPhase = ax.onset_phases ? ax.onset_phases.length : 1;
    var variants = 0;
    for (var i = 0; i < ax.failure_types.length; i++) {
      variants += ax.failure_types[i] === "none" ? 1 : ax.severities.length * nPhase;
    }
    return { mode: "factorial", total: n * variants, weighted: false,
      breakdown: { speeds: ax.speeds_kt.length, directions: ax.directions_deg.length,
        mass: ax.mass_fractions.length, cg: ax.cg_offsets_m.length, failure_variants: variants,
        severities: ax.severities.length, onset_phases: ax.onset_phases ? ax.onset_phases.length : 0 } };
  }
  function updateEstimateLocal() {
    var out = $("b-estimate-out");
    try {
      var payload = collectBuilder();
      var est = estimateLocal(payload);
      var total = est.total, secs = total / 0.44;
      var s = "Kombinasyon: <b>" + total.toLocaleString("tr-TR") + "</b>";
      if (!est.weighted) {
        var b = est.breakdown;
        s += " (hız " + b.speeds + " × yön " + b.directions + " × kütle " + b.mass + " × CG " + b.cg +
          " · arıza-çeşidi " + b.failure_variants + " · şiddet " + b.severities + " · faz " +
          (b.onset_phases || "otomatik") + ")";
      }
      s += " · tahmini süre ≈ <b>" + dur(secs) + "</b> (5 işçi, ≈0,44 uçuş/sn)";
      out.innerHTML = s;
    } catch (err) {
      out.textContent = err.message;
    }
  }
  ["ax-speeds", "ax-dirs", "ax-mass", "ax-cg", "ax-sev", "ax-phases", "b-mode", "b-count", "b-seed"]
    .forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener("input", updateEstimateLocal);
      if (el) el.addEventListener("change", updateEstimateLocal);
    });
  $("ax-failures").addEventListener("change", updateEstimateLocal);
  $("b-def-key").addEventListener("change", function () {
    applyDefOptions(defPresetByKey($("b-def-key").value));
    renderDefInfo();
  });

  function renderBuilderMeta() {
    var fh = "";
    for (var i = 0; i < META.failure_types.length; i++) {
      var f = META.failure_types[i];
      fh += '<label><input type="checkbox" value="' + esc(f) + '"' + (f === "none" || f === "engine" || f === "flap_gear" || f === "cg_shift" || f === "sensor_noise" ? " checked" : "") + "> " + esc(f) + "</label>";
    }
    $("ax-failures").innerHTML = fh;
    var ph = "";
    for (var j = 0; j < META.presets.length; j++) {
      ph += '<button class="btn small" type="button" data-preset="' + j + '">' + esc(META.presets[j].label) + "</button>";
    }
    $("b-presets").innerHTML = '<span class="lbl">Hazır seçimler:</span>' + ph;
    $("csv-cols").textContent = (META.csv_columns || []).join(",");
    if (!META.loaded_defaults) {
      // Varsayılanları forma yaz (sunucudaki DEFAULT_AXES).
      var d = META.axes_default;
      $("ax-speeds").value = d.speeds_kt.join(",");
      $("ax-dirs").value = d.directions_deg.join(",");
      $("ax-mass").value = d.mass_fractions.join(",");
      $("ax-cg").value = d.cg_offsets_m.join(",");
      $("ax-sev").value = d.severities.join(",");
      $("ax-phases").value = d.onset_phases ? d.onset_phases.join(",") : "";
      var boxes = document.querySelectorAll("#ax-failures input[type=checkbox]");
      for (var b = 0; b < boxes.length; b++) {
        boxes[b].checked = d.failure_types.indexOf(boxes[b].value) >= 0;
      }
      META.loaded_defaults = true;
    }
    updateEstimateLocal();
  }
  $("b-presets").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-preset]") : null;
    if (!btn) return;
    var preset = META.presets[Number(btn.getAttribute("data-preset"))];
    var a = preset.axes;
    $("ax-speeds").value = a.speeds_kt.join(",");
    $("ax-dirs").value = a.directions_deg.join(",");
    $("ax-mass").value = a.mass_fractions.join(",");
    $("ax-cg").value = a.cg_offsets_m.join(",");
    $("ax-sev").value = a.severities.join(",");
    $("ax-phases").value = a.onset_phases ? a.onset_phases.join(",") : "";
    var boxes = document.querySelectorAll("#ax-failures input[type=checkbox]");
    for (var b = 0; b < boxes.length; b++) boxes[b].checked = a.failure_types.indexOf(boxes[b].value) >= 0;
    if (preset.mode) $("b-mode").value = preset.mode;
    if (!$("b-label").value.trim()) $("b-label").value = preset.label;
    updateEstimateLocal();
  });
  $("b-estimate").addEventListener("click", async function () {
    try {
      var payload = collectBuilder();
      var res = await api("/api/batches/estimate", { mode: payload.mode, count: payload.count || null, axes: payload.axes });
      var e = res.estimate, b = e.breakdown || {};
      $("b-estimate-out").innerHTML = "Sunucu hesabı: kombinasyon <b>" + e.total.toLocaleString("tr-TR") +
        "</b> · tahmini süre ≈ <b>" + dur(res.estimated_seconds) + "</b> · güvenlik sınırı " +
        res.max_rows.toLocaleString("tr-TR") + " satır" + (e.mode === "factorial" ?
        " · kırılım hız " + b.speeds + " × yön " + b.directions + " × kütle " + b.mass + " × CG " + b.cg +
        " · arıza-çeşidi " + b.failure_variants + " · şiddet " + b.severities + " · faz " +
        (b.onset_phases || "otomatik") : "");
      if (e.total > res.max_rows) $("b-estimate-out").innerHTML += ' <span class="errlist">— sınır aşılıyor!</span>';
    } catch (err) {
      $("b-estimate-out").textContent = err.message;
      toast(err.message, true);
    }
  });
  $("b-export").addEventListener("click", async function () {
    try {
      var payload = collectBuilder();
      payload.notes = "";
      await downloadPost("/api/csv/export", payload, "senaryolar_seed" + payload.seed + ".csv");
      toast("CSV indirildi");
    } catch (err) { toast("CSV indirilemedi: " + err.message, true); }
  });
  $("b-generate").addEventListener("click", async function () {
    var out = $("b-result");
    try {
      var payload = collectBuilder();
      var chosen = defPresetByKey(payload.def_key);
      var defLabel = chosen ? (esc(chosen.label || chosen.def_key) + ' <span class="mono">' + esc(chosen.def_key) + "</span>") :
        '<span class="mono">' + esc(payload.def_key) + "</span>";
      out.innerHTML = "Üretiliyor…";
      var res = await api("/api/batches/generate", payload);
      var extra = "";
      if (!payload.enqueue) extra = " · kuyruğa eklenmedi (parti hazır/iptal durumunda; Değerlendirme sekmesinden &#8635; ile başlatılabilir)";
      out.innerHTML = 'Parti oluşturuldu: <b class="mono">' + esc(res.batch_id) + "</b> · " +
        res.count.toLocaleString("tr-TR") + " senaryo · " + (res.enqueued ? ("kuyruğa eklendi: " + res.pending + " bekleyen") :
          "kuyruğa eklenmedi") + " · reuse " + res.reused + " · tanım <b>" + defLabel +
        "</b> · tanım özeti <span class=\"mono\">" + esc(shortHash(res.def_hash)) + "</span>" + extra +
        '<br><button class="btn small" type="button" id="go-eval">Değerlendirmeye git &rarr;</button>';
      var go = $("go-eval");
      if (go) go.addEventListener("click", function () {
        EVAL_BATCH = res.batch_id; $("e-batch").value = EVAL_BATCH; switchTab("eval");
      });
      toast("Parti " + res.batch_id + " oluşturuldu (" + res.count + " senaryo)");
      refreshState();
    } catch (err) {
      out.innerHTML = '<span class="errlist">Hata: ' + esc(err.message) + "</span>";
      toast(err.message, true);
    }
  });
  $("u-submit").addEventListener("click", async function () {
    var out = $("u-result");
    var fileEl = $("u-file");
    if (!fileEl.files || !fileEl.files.length) { toast("Önce bir CSV dosyası seçin", true); return; }
    try {
      var text = await fileEl.files[0].text();
      out.innerHTML = "Yükleniyor ve doğrulanıyor…";
      var defc = defChoice();
      var chosen = defPresetByKey(defc.def_key);
      var defLabel = chosen ? (esc(chosen.label || chosen.def_key) + ' <span class="mono">' + esc(chosen.def_key) + "</span>") :
        '<span class="mono">' + esc(defc.def_key) + "</span>";
      var res = await api("/api/batches/import", {
        label: $("u-label").value.trim() || fileEl.files[0].name,
        csv: text,
        enqueue: $("u-enqueue").checked,
        reuse: $("u-reuse").checked,
        seed: Math.trunc(Number($("b-seed").value) || 42),
        def_key: defc.def_key,
        options_override: defc.options_override
      });
      var html = 'Parti <b class="mono">' + esc(res.batch_id) + "</b> · " + res.total_rows +
        " veri satırı · <b>" + res.count + "</b> geçerli · kuyruğa eklenen " + res.pending +
        " · reuse " + res.reused + " · hatalı satır " + res.invalid + " · tanım <b>" + defLabel +
        "</b> · tanım özeti <span class=\"mono\">" + esc(shortHash(res.def_hash)) + "</span>";
      if (res.errors && res.errors.length) {
        html += '<div class="errlist" style="margin-top:6px">Hatalı satırlar (ilk 30):<br>';
        for (var i = 0; i < Math.min(30, res.errors.length); i++) {
          var e = res.errors[i];
          html += "satır " + e.row + " (" + esc(e.scenario_id || "-") + "): " + esc(e.errors.join("; ")) + "<br>";
        }
        if (res.errors.length > 30) html += "… ve " + (res.errors.length - 30) + " satır daha";
        html += "</div>";
      }
      out.innerHTML = html;
      toast("CSV içe aktarıldı: " + res.count + " geçerli, " + res.invalid + " hatalı");
      refreshState();
    } catch (err) {
      out.innerHTML = '<span class="errlist">Hata: ' + esc(err.message) + "</span>";
      toast(err.message, true);
    }
  });
  /* --------------------------------------------------- değerlendirme */
  function fillBatchSelect() {
    var sel = $("e-batch");
    var cur = sel.value || EVAL_BATCH || "";
    var batches = (STATE && STATE.batches) || [];
    var html = "";
    for (var i = 0; i < batches.length; i++) {
      var b = batches[i];
      html += '<option value="' + esc(b.batch_id) + '">' + esc(b.label || "(etiket yok)") + " · " +
        esc(b.batch_id) + " · " + b.counts.total + " iş</option>";
    }
    sel.innerHTML = html || '<option value="">(parti yok)</option>';
    var found = false;
    for (var j = 0; j < batches.length; j++) if (batches[j].batch_id === cur) found = true;
    if (found) sel.value = cur;
    else if (batches.length) sel.value = batches[batches.length - 1].batch_id;
    if (!EVAL_BATCH && batches.length) EVAL_BATCH = sel.value;
    fillCompareSelect();
  }
  function fillCompareSelect() {
    var sel = $("e-compare-batch"), btn = $("e-compare");
    if (!sel) return;
    var batches = (STATE && STATE.batches) || [];
    var cur = sel.value || "";
    var html = "", n = 0, keep = false;
    for (var i = 0; i < batches.length; i++) {
      var b = batches[i];
      if (!b || b.batch_id === EVAL_BATCH) continue;
      html += '<option value="' + esc(b.batch_id) + '">' + esc(b.label || "(etiket yok)") + " · " +
        esc(b.batch_id) + " · " + b.counts.total + " iş</option>";
      n++;
      if (b.batch_id === cur) keep = true;
    }
    if (!n) {
      sel.innerHTML = '<option value="">(karşılaştırılacak başka parti yok)</option>';
      sel.setAttribute("data-opts", "");
      sel.value = "";
      sel.disabled = true;
      if (btn) btn.disabled = true;
      return;
    }
    sel.disabled = false;
    if (btn) btn.disabled = false;
    if (sel.getAttribute("data-opts") !== html) {
      sel.innerHTML = html;
      sel.setAttribute("data-opts", html);
    }
    if (keep) sel.value = cur;
  }
  async function loadEval(batchId, keepDetail) {
    if (!ME) return;
    EVAL_BATCH = batchId || null;
    if (!EVAL_BATCH) {
      EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
      resetEvalRows();
      renderEval(false); return;
    }
    var bid = EVAL_BATCH;
    if (EVAL_PAGE_BATCH !== bid) { EVAL_PAGE_BATCH = bid; EVAL_PAGE.offset = 0; }
    fillCompareSelect();
    var ev = null;
    try {
      ev = await api("/api/batches/" + encodeURIComponent(bid) + "/evaluation");
    } catch (err) {
      if (EVAL_BATCH !== bid) return;
      EVAL_DATA = null; EVAL_BREAKDOWN = null;
      resetEvalRows();
      toast("Değerlendirme alınamadı: " + err.message, true);
      renderEval(false);
      return;
    }
    var bd = null;
    try {
      bd = await api("/api/batches/" + encodeURIComponent(bid) + "/breakdown");
    } catch (err2) {
      bd = null; // kırılım ucu yoksa/hata verirse ana değerlendirme yine gösterilir
    }
    if (EVAL_BATCH !== bid) return;
    EVAL_DATA = ev;
    EVAL_BREAKDOWN = bd;
    if (COMPARE && COMPARE.a !== bid) COMPARE = null;
    renderEval(!!keepDetail);
    await loadEvalRows();
  }
  function eStat(k, v, n, cls) { return statCard(k, v, n, cls); }
  function barRow(label, count, total, color) {
    var p = total > 0 ? Math.max(0, Math.min(100, 100 * count / total)) : 0;
    return '<div class="barrow"><div class="lbl">' + esc(label) + '</div><div class="bar"><span style="width:' +
      p.toFixed(1) + "%;background:" + (color || "var(--green)") + '"></span></div><div class="n">' + count +
      " (" + (total > 0 ? (100 * count / total).toFixed(1) : "0.0") + "%)</div></div>";
  }
  function renderEval(keepDetail) {
    var d = EVAL_DATA;
    var empty = $("e-empty"), body = $("e-body");
    if (!d) { empty.hidden = false; body.hidden = true; $("e-head").innerHTML = ""; return; }
    empty.hidden = true; body.hidden = false;
    var b = d.batch, c = d.counts;
    $("e-head").innerHTML = "<b>" + esc(b.label || "(etiket yok)") + '</b> <span class="mono muted">' +
      esc(b.batch_id) + "</span> · oluşturma " + fmtTime(b.created_at) + " · kaynak <span class=\"badge\">" +
      esc(b.source) + "</span> · mod " + esc(b.mode || "—") + " · seed " + esc(b.seed === null ? "—" : b.seed) +
      ' · tanım özeti <span class="mono">' + esc(shortHash(b.def_hash)) + "</span> · " +
      esc(b.scenario_count) + " senaryo" + (b.notes ? " · not: " + esc(b.notes) : "") +
      (b.meta && b.meta.import_errors ? ' · <span class="errlist">CSV içe aktarımında ' + b.meta.import_errors + " hatalı satır atlandı</span>" : "");
    var m = d.metrics || {};
    var out = d.outcomes || { full_success: 0, partial_success: 0, failure: 0 };
    var cards = [];
    cards.push(eStat("Değerlendirilen", d.evaluated + " / " + c.total,
      "bitti " + c.done + " · hata " + c.failed + " · iptal " + c.canceled, ""));
    cards.push(eStat("Tam başarı", isNum(m.full_success_rate) ? pct(m.full_success_rate) : pct(d.evaluated ? out.full_success / d.evaluated : null),
      out.full_success + " / " + d.evaluated + " tamamlanan", "green"));
    cards.push(eStat("Yarı başarı", isNum(m.partial_success_rate) ? pct(m.partial_success_rate) : pct(d.evaluated ? out.partial_success / d.evaluated : null),
      out.partial_success + " go-around / kısmi", "gold"));
    cards.push(eStat("Başarısız", isNum(m.crash_rate) ? pct(m.crash_rate) : pct(d.evaluated ? out.failure / d.evaluated : null),
      out.failure + " başarısız (kaza " + (isNum(m.crash_rate) ? pct(m.crash_rate) : "—") + ")", "red"));
    cards.push(eStat("max G p99", fmt(m.max_g_p99, 2), d.max_g ? ("ort " + fmt(d.max_g.mean, 2) + " · en yüksek " + fmt(d.max_g.max, 2)) : "", "blue"));
    cards.push(eStat("Tailstrike", isNum(m.tailstrike_rate) ? pct(m.tailstrike_rate) : "—", "metrics.evaluate çıktısı", ""));
    var wt = d.weighted;
    if (wt && wt.full_success_rate !== null && wt.full_success_rate !== undefined) {
      cards.push(eStat("Ağırlıklı tam başarı", pct(wt.full_success_rate),
        "olasılık kütlesi " + fmt(wt.probability_mass, 3) + " · ağırlıksız " +
        pct(wt.unweighted_full_success_rate) + " · ort ağırlıklı max G " + fmt(wt.avg_max_g, 2), "gold"));
    }
    var infraN = isNum(d.infra_failures) ? d.infra_failures : null;
    cards.push(eStat("Altyapı şüpheli", infraN === null ? "—" : String(infraN),
      "failure_reasons boş + max_g 0 → watchdog/istisna düşmesi olabilir", infraN > 0 ? "red" : ""));
    cards.push(eStat("Bekleyen / koşan", c.pending + " / " + c.running, "engine'ler kuyruktan çeker", ""));
    $("e-cards").innerHTML = cards.join("");

    var rca = (m.rca && typeof m.rca === "object") ? m.rca : {};
    var html = "";
    var phys = (rca.physical && rca.physical.length) ? rca.physical : [];
    var ctrl = (rca.control && rca.control.length) ? rca.control : [];
    html += "<h3>Fiziksel kök nedenler (A2)</h3>" + (phys.length ?
      phys.map(function (x) { return '<span class="badge bad" style="margin:2px">' + esc(x) + "</span>"; }).join("") :
      '<span class="muted">yok</span>');
    html += "<h3>Kontrol kök nedenleri (A5/A6)</h3>" + (ctrl.length ?
      ctrl.map(function (x) { return '<span class="badge warn" style="margin:2px">' + esc(x) + "</span>"; }).join("") :
      '<span class="muted">yok</span>');
    var fr = d.top_failure_reasons || [];
    html += "<h3>Başarısızlık sebepleri (flight_summary.failure_reasons)</h3>";
    if (!fr.length) html += '<span class="muted">kayıt yok</span>';
    else {
      var maxN = 1;
      for (var k = 0; k < fr.length; k++) if (fr[k].count > maxN) maxN = fr[k].count;
      for (var q = 0; q < fr.length; q++) html += barRow(fr[q].reason, fr[q].count, maxN, "var(--red)") +
        '<div class="legend" style="margin:-4px 0 4px 158px">toplam ' + d.evaluated + " uçuş içinde</div>";
    }
    $("e-rca").innerHTML = html;

    var oh = barRow("tam başarı (full_success)", out.full_success, d.evaluated, "var(--green)") +
      barRow("yarı başarı (partial_success)", out.partial_success, d.evaluated, "var(--amber)") +
      barRow("başarısız (failure)", out.failure, d.evaluated, "var(--red)");
    oh += "<h3>İş durumları</h3>" +
      barRow("bitti", c.done, c.total, "var(--green)") + barRow("bekliyor", c.pending, c.total, "#64748b") +
      barRow("koşuyor", c.running, c.total, "var(--blue)") + barRow("hata", c.failed, c.total, "var(--red)") +
      barRow("iptal", c.canceled, c.total, "#475569");
    $("e-outcomes").innerHTML = oh;

    renderBreakdown(EVAL_BREAKDOWN);
    renderCompare();
    /* Tablo satırları burada çizilmez: loadEval bitince loadEvalRows() sunucudan sayfa çeker. */
  }
  function renderBreakdown(data) {
    var host = $("e-breakdown");
    if (!host) return;
    var dims = (data && data.dimensions) || [];
    if (!dims.length) {
      host.innerHTML = '<div class="muted">Kırılım verisi yok.</div>';
      return;
    }
    var html = "";
    for (var i = 0; i < dims.length; i++) {
      var dim = dims[i] || {};
      var buckets = dim.buckets || [];
      var hasW = false;
      for (var w = 0; w < buckets.length; w++) {
        var bw = buckets[w] || {};
        if (bw.weighted_full_success_rate !== null && bw.weighted_full_success_rate !== undefined) hasW = true;
      }
      var head = '<tr><th>Kova</th><th class="num">n</th><th class="num">Değ.</th>' +
        '<th class="num">Tam başarı</th><th class="num">Ort. max G</th>' +
        (hasW ? '<th class="num">Ağırlıklı</th>' : "") + "</tr>";
      var rows = "";
      for (var b = 0; b < buckets.length; b++) {
        var k = buckets[b] || {};
        rows += '<tr><td class="mono">' + esc(k.key) + '</td><td class="num">' + esc(k.n) +
          '</td><td class="num">' + esc(k.evaluated) +
          '</td><td class="num" title="tam ' + esc(k.full_success) + " · yarı " + esc(k.partial_success) +
          " · başarısız " + esc(k.failure) + '">' + pct(k.full_success_rate) +
          '</td><td class="num">' + fmt(k.avg_max_g, 2) + "</td>" +
          (hasW ? '<td class="num">' + pct(k.weighted_full_success_rate) + "</td>" : "") + "</tr>";
      }
      if (!buckets.length) {
        rows = '<tr><td colspan="' + (hasW ? 6 : 5) + '" class="muted">Kova yok.</td></tr>';
      }
      html += '<div class="bd-dim"><h3>' + esc(dim.label || dim.dimension || "boyut") +
        '</h3><div class="tablewrap"><table class="tbl"><thead>' + head +
        "</thead><tbody>" + rows + "</tbody></table></div></div>";
    }
    host.innerHTML = html;
  }
  function fmtDelta(v, d, unit) {
    if (!isNum(v)) return "—";
    var x = v;
    if (Math.abs(x) < Math.pow(10, -(d + 1)) / 2) x = 0;
    var s = x.toFixed(d);
    if (x > 0) s = "+" + s;
    return s + (unit || "");
  }
  function deltaClass(v, goodWhenUp) {
    if (!isNum(v) || Math.abs(v) < 1e-9) return "delta-zero";
    return ((v > 0) === !!goodWhenUp) ? "delta-good" : "delta-bad";
  }
  function intText(v) { return isNum(v) ? String(v) : "—"; }
  function renderCompare() {
    var out = $("e-compare-out");
    if (!out) return;
    if (!COMPARE || COMPARE.a !== EVAL_BATCH || !COMPARE.data) {
      out.hidden = true; out.innerHTML = ""; return;
    }
    var d = COMPARE.data, a = d.a || {}, b = d.b || {}, dl = d.deltas || {};
    function delta(key, av, bv) {
      if (isNum(dl[key])) return dl[key];
      return (isNum(av) && isNum(bv)) ? bv - av : null;
    }
    var dEv = delta("evaluated", a.evaluated, b.evaluated);
    var dFull = delta("full_success_rate", a.full_success_rate, b.full_success_rate);
    var dPart = delta("partial_success_rate", a.partial_success_rate, b.partial_success_rate);
    var dCrash = delta("crash_rate", a.crash_rate, b.crash_rate);
    var dP99 = delta("max_g_p99", a.max_g_p99, b.max_g_p99);
    var dAvg = delta("avg_max_g", a.avg_max_g, b.avg_max_g);
    function row(label, av, bv, dv, cls) {
      return "<tr><td>" + esc(label) + '</td><td class="num">' + av + '</td><td class="num">' + bv +
        '</td><td class="num"><span class="' + cls + '">' + dv + "</span></td></tr>";
    }
    var html = '<h2>Karşılaştırma <span class="hint">A: ' + esc(a.label || "(etiket yok)") + " (" +
      esc(a.batch_id || COMPARE.a) + ") · B: " + esc(b.label || "(etiket yok)") + " (" +
      esc(b.batch_id || COMPARE.b) + ") · fark = B − A</span></h2>" +
      '<div class="tablewrap"><table class="tbl"><thead><tr><th>Satır</th><th class="num">A</th>' +
      '<th class="num">B</th><th class="num">Fark (B−A)</th></tr></thead><tbody>';
    html += row("Değerlendirilen", esc(intText(a.evaluated)), esc(intText(b.evaluated)),
      fmtDelta(dEv, 0), deltaClass(dEv, true));
    html += row("Tam başarı %", pct(a.full_success_rate), pct(b.full_success_rate),
      fmtDelta(isNum(dFull) ? dFull * 100 : null, 1, " pp"), deltaClass(dFull, true));
    html += row("Yarı başarı %", pct(a.partial_success_rate), pct(b.partial_success_rate),
      fmtDelta(isNum(dPart) ? dPart * 100 : null, 1, " pp"), deltaClass(dPart, true));
    html += row("Kaza %", pct(a.crash_rate), pct(b.crash_rate),
      fmtDelta(isNum(dCrash) ? dCrash * 100 : null, 1, " pp"), deltaClass(dCrash, false));
    html += row("max G p99", fmt(a.max_g_p99, 2), fmt(b.max_g_p99, 2),
      fmtDelta(dP99, 2), deltaClass(dP99, false));
    html += row("Ort. max G", fmt(a.avg_max_g, 2), fmt(b.avg_max_g, 2),
      fmtDelta(dAvg, 2), deltaClass(dAvg, false));
    out.innerHTML = html + "</tbody></table></div>";
    out.hidden = false;
  }
  function readEvalFilters() {
    EVAL_FILTERS.status = $("e-filter-status").value || "";
    EVAL_FILTERS.outcome = $("e-filter-outcome").value || "";
    EVAL_FILTERS.search = ($("e-search").value || "").trim();
    return EVAL_FILTERS;
  }
  function evalPageCount(total, limit) {
    var lim = limit > 0 ? limit : 1;
    return Math.max(1, Math.ceil(Math.max(0, total || 0) / lim));
  }
  function updateEvalPager() {
    var total = isNum(EVAL_PAGE.total) ? EVAL_PAGE.total : 0;
    var limit = EVAL_PAGE.limit || 100;
    var offset = EVAL_PAGE.offset || 0;
    var pages = evalPageCount(total, limit);
    var page = Math.floor(offset / limit) + 1;
    if (page > pages) page = pages;
    var busy = !!EVAL_PAGE.loading;
    if ($("e-prev")) $("e-prev").disabled = busy || offset <= 0;
    if ($("e-next")) $("e-next").disabled = busy || (offset + limit) >= total;
    if ($("e-page-info")) $("e-page-info").textContent = "Sayfa " + page + " / " + pages;
  }
  function resetEvalRows() {
    EVAL_ROWS = [];
    EVAL_PAGE.offset = 0;
    EVAL_PAGE.total = 0;
    EVAL_PAGE.loading = false;
    EVAL_PAGE_BATCH = null;
    EVAL_ROWS_SEQ++;
    renderEvalRows();
  }
  function renderEvalRows() {
    var rows = EVAL_ROWS || [];
    var total = isNum(EVAL_PAGE.total) ? EVAL_PAGE.total : rows.length;
    var offset = EVAL_PAGE.offset || 0;
    var html = '<thead><tr><th class="num">#</th><th>scenario_id</th><th>etiket</th><th>durum</th>' +
      '<th>outcome</th><th class="num">max G</th><th>sebepler</th><th class="num">öncelik</th>' +
      '<th class="num">deneme</th><th class="num">duvar sn</th><th>reuse</th><th></th></tr></thead><tbody>';
    if (!rows.length) html += '<tr><td colspan="12" class="muted">Filtreye uyan iş yok.</td></tr>';
    for (var j = 0; j < rows.length; j++) {
      var x = rows[j];
      var act = "";
      if (canWrite()) {
        if (x.status === "pending") {
          act = '<button class="btn small" data-eact="cancel" data-id="' + esc(x.id) + '" type="button">iptal</button>';
        } else if (x.status === "running") {
          act = '<button class="btn small" data-eact="cancel" data-id="' + esc(x.id) + '" type="button">iptal iste</button>';
        }
      }
      html += '<tr class="click' + (SELECTED_JOB === x.id ? " sel" : "") + '" data-job="' + esc(x.id) + '"><td class="num">' +
        esc(x.id) + '</td><td class="mono">' + esc(x.scenario_id) + '</td><td>' + esc(x.label || "") +
        "</td><td>" + statusCell(x) + " " + (x.attempts > 1 ? '<span class="muted">(' + esc(x.attempts) +
        ".</span>)" : "") + "</td><td>" + badgeOutcome(x.outcome) + '</td><td class="num">' +
        fmt(x.max_g, 2) + "</td><td>" + esc((x.failure_reasons || []).join(", ") || (x.error ? "hata: " + x.error : "")) +
        '</td><td class="num">' + esc(x.priority) + '</td><td class="num">' + esc(x.attempts) + " / " + esc(x.max_attempts) +
        '</td><td class="num">' + fmt(x.wall_s, 1) + "</td><td>" + (x.reused ? "&#10003;" : "") +
        "</td><td>" + act + "</td></tr>";
    }
    $("e-table").innerHTML = html + "</tbody>";
    $("e-rowcount").textContent = EVAL_PAGE.loading ? "yükleniyor…" :
      (rows.length ? (offset + 1) + "–" + (offset + rows.length) + " / " + total + " iş" :
        "0 / " + total + " iş");
    updateEvalPager();
  }
  async function loadEvalRows() {
    if (!ME) return;
    if (!EVAL_BATCH) { resetEvalRows(); return; }
    var bid = EVAL_BATCH;
    var seq = ++EVAL_ROWS_SEQ;
    var f = readEvalFilters();
    var params = [
      "limit=" + encodeURIComponent(EVAL_PAGE.limit),
      "offset=" + encodeURIComponent(EVAL_PAGE.offset),
      "order=asc"
    ];
    if (f.status) params.push("status=" + encodeURIComponent(f.status));
    if (f.outcome) params.push("outcome=" + encodeURIComponent(f.outcome));
    if (f.search) params.push("search=" + encodeURIComponent(f.search));
    EVAL_PAGE.loading = true;
    if ($("e-rowcount")) $("e-rowcount").textContent = "yükleniyor…";
    updateEvalPager();
    try {
      var res = await api("/api/batches/" + encodeURIComponent(bid) + "/jobs?" + params.join("&"));
      if (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid) return;
      EVAL_ROWS = (res && res.jobs) || [];
      EVAL_PAGE.total = (res && isNum(res.total)) ? res.total :
        ((res && isNum(res.count)) ? res.count : EVAL_ROWS.length);
      EVAL_PAGE.loading = false;
      if (EVAL_PAGE.offset > 0 && EVAL_PAGE.offset >= EVAL_PAGE.total) {
        EVAL_PAGE.offset = 0;
        await loadEvalRows();
        return;
      }
      renderEvalRows();
    } catch (err) {
      if (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid) return;
      EVAL_PAGE.loading = false;
      EVAL_ROWS = [];
      EVAL_PAGE.total = 0;
      toast("İş listesi alınamadı: " + err.message, true);
      renderEvalRows();
    }
  }
  $("e-table").addEventListener("click", async function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-eact]") : null;
    if (btn) {
      var cid = Number(btn.getAttribute("data-id"));
      try {
        var cres = await api("/api/jobs/" + cid + "/cancel", {});
        if (cres && cres.status === "cancel_requested") toast("İptal istendi — motor parçayı bitirince uygular");
        else if (cres && cres.status === "canceled") toast("İptal edildi");
        else toast("İş #" + cid + " iptal edildi");
        await loadEval(EVAL_BATCH, true);
        refreshState();
      } catch (err) { toast(err.message, true); }
      return;
    }
    var tr = ev.target.closest ? ev.target.closest("tr[data-job]") : null;
    if (!tr) return;
    selectJob(Number(tr.getAttribute("data-job")));
  });
  ["e-filter-status", "e-filter-outcome"].forEach(function (id) {
    $(id).addEventListener("change", function () {
      EVAL_PAGE.offset = 0;
      if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
    });
  });
  $("e-search").addEventListener("input", function () {
    if (evalSearchTimer) clearTimeout(evalSearchTimer);
    evalSearchTimer = setTimeout(function () {
      evalSearchTimer = null;
      EVAL_PAGE.offset = 0;
      if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
    }, 250);
  });
  $("e-prev").addEventListener("click", function () {
    if (EVAL_PAGE.offset <= 0) return;
    EVAL_PAGE.offset = Math.max(0, EVAL_PAGE.offset - EVAL_PAGE.limit);
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  });
  $("e-next").addEventListener("click", function () {
    if (EVAL_PAGE.offset + EVAL_PAGE.limit >= EVAL_PAGE.total) return;
    EVAL_PAGE.offset += EVAL_PAGE.limit;
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  });
  $("e-batch").addEventListener("change", function () {
    SELECTED_JOB = null; $("e-detail-card").hidden = true; COMPARE = null;
    loadEval($("e-batch").value, false);
  });
  $("e-refresh").addEventListener("click", function () { if (EVAL_BATCH) loadEval(EVAL_BATCH, true); });
  $("e-compare").addEventListener("click", async function () {
    if (!EVAL_BATCH) return;
    var otherSel = $("e-compare-batch");
    var other = otherSel ? otherSel.value : "";
    if (!other) { toast("Karşılaştırılacak başka parti yok", true); return; }
    var aId = EVAL_BATCH;
    var out = $("e-compare-out");
    if (out) { out.hidden = false; out.innerHTML = '<span class="muted">Karşılaştırılıyor…</span>'; }
    try {
      var res = await api("/api/compare?a=" + encodeURIComponent(aId) + "&b=" + encodeURIComponent(other));
      if (EVAL_BATCH !== aId) return;
      COMPARE = { a: aId, b: other, data: res };
      renderCompare();
    } catch (err) {
      COMPARE = null;
      if (EVAL_BATCH === aId) renderCompare();
      toast("Karşılaştırma alınamadı: " + err.message, true);
    }
  });
  $("e-csv").addEventListener("click", function () {
    if (EVAL_BATCH) window.open(csvUrl(EVAL_BATCH), "_blank");
  });
  $("e-retry").addEventListener("click", async function () {
    if (!EVAL_BATCH) return;
    try {
      var r = await api("/api/batches/" + encodeURIComponent(EVAL_BATCH) + "/retry-failed", {});
      toast(r.retried + " iş yeniden kuyruğa alındı");
      await loadEval(EVAL_BATCH, true); refreshState();
    } catch (err) { toast(err.message, true); }
  });
  $("e-cancel").addEventListener("click", async function () {
    if (!EVAL_BATCH) return;
    if (!window.confirm("Bu partinin bekleyen işleri iptal edilsin mi?")) return;
    try {
      var r = await api("/api/batches/" + encodeURIComponent(EVAL_BATCH) + "/cancel", {});
      toast(r.canceled + " bekleyen iş iptal edildi");
      await loadEval(EVAL_BATCH, true); refreshState();
    } catch (err) { toast(err.message, true); }
  });
  $("e-delete").addEventListener("click", async function () {
    if (!EVAL_BATCH) return;
    if (!window.confirm("Parti ve tüm işleri silinsin mi? (" + EVAL_BATCH + ")")) return;
    try {
      await api("/api/batches/" + encodeURIComponent(EVAL_BATCH) + "/delete", {});
      toast("Parti silindi");
      EVAL_BATCH = null; EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
      SELECTED_JOB = null; $("e-detail-card").hidden = true;
      resetEvalRows();
      await refreshState(); fillBatchSelect();
      if ($("e-batch").value) await loadEval($("e-batch").value, false); else renderEval(false);
    } catch (err) { toast(err.message, true); }
  });

  /* --------------------------------------------------- iş detayı + telemetri */
  function kvRow(k, v) { return "<tr><td>" + esc(k) + "</td><td>" + esc(v) + "</td></tr>"; }
  function flatten(obj, prefix, out) {
    out = out || [];
    if (obj === null || obj === undefined) { out.push([prefix, "—"]); return out; }
    if (typeof obj !== "object") { out.push([prefix, String(obj)]); return out; }
    if (Array.isArray(obj)) {
      if (!obj.length) { out.push([prefix, "[]"]); return out; }
      if (typeof obj[0] !== "object") { out.push([prefix, obj.join(", ")]); return out; }
      for (var i = 0; i < obj.length; i++) out.push([prefix + "[" + i + "]", JSON.stringify(obj[i])]);
      return out;
    }
    var keys = Object.keys(obj);
    for (var k = 0; k < keys.length; k++) flatten(obj[keys[k]], prefix ? (prefix + "." + keys[k]) : keys[k], out);
    return out;
  }
  async function selectJob(id) {
    SELECTED_JOB = id;
    renderEvalRows();
    var card = $("e-detail-card");
    card.hidden = false;
    if ($("d-infra")) $("d-infra").innerHTML = "";
    try {
      var d = await api("/api/jobs/" + id);
      var job = d.job;
      $("d-title").textContent = "#" + job.id + " · " + job.scenario_id + " · " + job.status +
        (job.outcome ? " / " + job.outcome : "");
      if ($("d-infra")) $("d-infra").innerHTML = infraBadge(job);
      var flat = flatten(job.scenario, "", []);
      var kv = "";
      for (var i = 0; i < flat.length; i++) kv += kvRow(flat[i][0], flat[i][1]);
      kv += kvRow("durum", job.status + " · deneme " + job.attempts + "/" + job.max_attempts + " · öncelik " + job.priority);
      kv += kvRow("altyapı", job.infra_failure ? "evet — watchdog/istisna düşmesi olabilir" : "hayır");
      if (job.cancel_requested && job.status === "running") kv += kvRow("iptal", "istendi — motor parçayı bitirince uygular");
      kv += kvRow("olasılık (probability)", job.probability === null ? "—" : job.probability);
      kv += kvRow("parti", job.batch_id + " · etiket: " + (job.label || "—") + (job.notes ? " · not: " + job.notes : ""));
      kv += kvRow("worker / run_dir", (job.worker_id || "—") + " · " + (job.run_dir || "—"));
      if (job.error) kv += kvRow("hata", job.error);
      $("d-scenario").innerHTML = kv;
      $("d-summary").textContent = job.summary ? JSON.stringify(job.summary, null, 2) : "(özet yok — iş henüz tamamlanmadı)";
      $("d-telemetry-msg").textContent = "yükleniyor…";
      drawTelemetryBlank();
      if (job.status === "done") {
        try {
          var tel = await api("/api/jobs/" + id + "/telemetry");
          if (SELECTED_JOB !== id) return;
          var ok = drawTelemetry(tel);
          $("d-telemetry-msg").textContent = ok ? (tel.rows.length + " / " + tel.total + " satır (seyreltilmiş) · kolonlar: " + (tel.columns || []).join(", ")) :
            "çizilecek sayısal kolon bulunamadı";
        } catch (err) {
          $("d-telemetry-msg").textContent = "Telemetri yok (" + err.message + "). Motor --telemetry bayrağıyla koşulmamış olabilir.";
        }
      } else {
        $("d-telemetry-msg").textContent = "İş tamamlanınca telemetri (motor --telemetry ile koştuysa) burada çizilir.";
      }
    } catch (err) {
      toast("İş detayı alınamadı: " + err.message, true);
    }
  }
  $("d-close").addEventListener("click", function () {
    SELECTED_JOB = null; $("e-detail-card").hidden = true; renderEvalRows();
  });
  function chartCtx(cv) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = cv.clientWidth || 600, h = cv.clientHeight || 360;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    var ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx: ctx, w: w, h: h };
  }
  function drawTelemetryBlank() {
    var cv = $("d-chart"), c = chartCtx(cv);
    c.ctx.fillStyle = "#3a4a63"; c.ctx.font = "12px 'Segoe UI', system-ui, sans-serif";
    c.ctx.fillText("telemetri grafiği", 12, 22);
  }
  function drawTelemetry(data) {
    var cv = $("d-chart"), c = chartCtx(cv), ctx = c.ctx, w = c.w, h = c.h;
    ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
    var cols = data.columns || [], rows = data.rows || [];
    function idx(name) { return cols.indexOf(name); }
    var iT = idx("t_s"), iAlt = idx("alt_ft") >= 0 ? idx("alt_ft") : idx("alt_m");
    var iG = idx("nz"), iV = idx("vc_kt"), iAgl = idx("agl_ft");
    if (iT < 0 || rows.length < 2) {
      ctx.fillStyle = "#7f96b5"; ctx.fillText("sayısal telemetri kolonu yok ya da yetersiz satır", 12, 22);
      return false;
    }
    var panels = [];
    if (iAlt >= 0) panels.push({ i: iAlt, label: "İrtifa (ft)", color: "#60a5fa" });
    if (iAgl >= 0 && iAgl !== iAlt) panels.push({ i: iAgl, label: "AGL (ft)", color: "#93c5fd" });
    if (iV >= 0) panels.push({ i: iV, label: "Hız (kt)", color: "#34d399" });
    if (iG >= 0) panels.push({ i: iG, label: "Yük faktörü nz (g)", color: "#f59e0b" });
    if (!panels.length) { ctx.fillStyle = "#7f96b5"; ctx.fillText("tanınan kolon yok", 12, 22); return false; }
    var tMin = Infinity, tMax = -Infinity, i, k;
    for (i = 0; i < rows.length; i++) {
      var tv = rows[i][iT];
      if (isNum(tv)) { if (tv < tMin) tMin = tv; if (tv > tMax) tMax = tv; }
    }
    if (!(tMax > tMin)) { tMax = tMin + 1; }
    var mL = 58, mR = 12, mT = 8, gap = 14, mB = 20;
    var ph = (h - mT - mB - gap * (panels.length - 1)) / panels.length;
    for (k = 0; k < panels.length; k++) {
      var p = panels[k], top = mT + k * (ph + gap), bot = top + ph;
      var vMin = Infinity, vMax = -Infinity;
      for (i = 0; i < rows.length; i++) {
        var vv = rows[i][p.i];
        if (isNum(vv)) { if (vv < vMin) vMin = vv; if (vv > vMax) vMax = vv; }
      }
      if (!isFinite(vMin)) { vMin = 0; vMax = 1; }
      if (vMax - vMin < 1e-9) { vMax = vMin + 1; }
      var padV = (vMax - vMin) * 0.08; vMin -= padV; vMax += padV;
      function X(t) { return mL + (t - tMin) / (tMax - tMin) * (w - mL - mR); }
      function Y(v) { return bot - (v - vMin) / (vMax - vMin) * ph; }
      ctx.strokeStyle = "rgba(70,90,125,0.35)"; ctx.lineWidth = 1;
      for (var g = 0; g <= 2; g++) {
        var gy = top + ph * g / 2, gv = vMax - (vMax - vMin) * g / 2;
        ctx.beginPath(); ctx.moveTo(mL, gy); ctx.lineTo(w - mR, gy); ctx.stroke();
        ctx.fillStyle = "#7f96b5"; ctx.textAlign = "right"; ctx.textBaseline = "middle";
        ctx.fillText(gv.toFixed(Math.abs(gv) >= 100 ? 0 : 1), mL - 5, gy);
      }
      ctx.fillStyle = p.color; ctx.textAlign = "left"; ctx.textBaseline = "top";
      ctx.fillText(p.label, mL + 4, top + 2);
      ctx.strokeStyle = p.color; ctx.lineWidth = 1.8;
      ctx.beginPath();
      var started = false;
      for (i = 0; i < rows.length; i++) {
        var t2 = rows[i][iT], v2 = rows[i][p.i];
        if (!isNum(t2) || !isNum(v2)) { started = false; continue; }
        if (!started) { ctx.moveTo(X(t2), Y(v2)); started = true; } else { ctx.lineTo(X(t2), Y(v2)); }
      }
      ctx.stroke();
    }
    ctx.fillStyle = "#5d7290"; ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillText("t = " + tMin.toFixed(1) + " sn", mL, h - 16);
    ctx.textAlign = "center";
    ctx.fillText("t = " + ((tMin + tMax) / 2).toFixed(1) + " sn", (mL + w - mR) / 2, h - 16);
    ctx.textAlign = "right";
    ctx.fillText("t = " + tMax.toFixed(1) + " sn", w - mR, h - 16);
    return true;
  }

  /* --------------------------------------------------- kuyruk sekmesi */
  function jobActions(j) {
    var h = "";
    if (canWrite()) {
      if (j.status === "failed" || j.status === "canceled") {
        h += '<button class="btn small" data-qa="retry" data-id="' + j.id + '" type="button">&#8635; dene</button> ';
      }
      if (j.status === "pending") {
        h += '<button class="btn small" data-qa="cancel" data-id="' + j.id + '" type="button">&#9209; iptal</button> ';
      } else if (j.status === "running") {
        h += '<button class="btn small" data-qa="cancel" data-id="' + j.id + '" type="button">&#9209; iptal iste</button> ';
      }
    }
    h += '<button class="btn small" data-qa="detay" data-id="' + j.id + '" data-batch="' + esc(j.batch_id) + '" type="button">detay</button>';
    return h;
  }
  async function loadQueue() {
    if (!ME) return;
    var params = [];
    var st = $("q-status").value, qtext = $("q-search").value.trim();
    if (st) params.push("status=" + encodeURIComponent(st));
    if (qtext) params.push("search=" + encodeURIComponent(qtext));
    params.push("limit=400");
    try {
      var res = await api("/api/jobs?" + params.join("&"));
      var jobs = (res && res.jobs) || [];
      var qtotal = (res && isNum(res.total)) ? res.total : null;
      var html = '<thead><tr><th class="num">#</th><th>parti</th><th>scenario_id</th><th>etiket</th><th>durum</th>' +
        "<th>outcome</th><th class=\"num\">max G</th><th class=\"num\">deneme</th><th class=\"num\">öncelik</th>" +
        "<th>worker</th><th>hata / sebepler</th><th>güncelleme</th><th></th></tr></thead><tbody>";
      if (!jobs.length) html += '<tr><td colspan="13" class="muted">Bu filtreye uyan iş yok.</td></tr>';
      for (var i = 0; i < jobs.length; i++) {
        var j = jobs[i];
        html += '<tr><td class="num">' + j.id + '</td><td class="mono">' + esc(j.batch_id) + '</td><td class="mono">' +
          esc(j.scenario_id) + "</td><td>" + esc(j.label || "") + "</td><td>" + statusCell(j) +
          "</td><td>" + badgeOutcome(j.outcome) + '</td><td class="num">' + fmt(j.max_g, 2) +
          '</td><td class="num">' + j.attempts + " / " + j.max_attempts + '</td><td class="num">' + j.priority +
          "</td><td>" + esc(j.worker_id || "—") + "</td><td>" +
          esc(j.error || (j.failure_reasons || []).join(", ") || "") + "</td><td>" + fmtTime(j.updated_at) +
          "</td><td>" + jobActions(j) + "</td></tr>";
      }
      $("q-table").innerHTML = html + "</tbody>";
      $("q-count").textContent = qtotal === null ?
        (jobs.length + " iş gösteriliyor" + (jobs.length >= 400 ? " (ilk 400)" : "")) :
        (jobs.length + " / " + qtotal + " iş gösteriliyor");
    } catch (err) {
      toast("Kuyruk alınamadı: " + err.message, true);
    }
  }
  $("q-table").addEventListener("click", async function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-qa]") : null;
    if (!btn) return;
    var id = Number(btn.getAttribute("data-id")), act = btn.getAttribute("data-qa");
    try {
      if (act === "retry") {
        await api("/api/jobs/" + id + "/retry", {});
        toast("İş #" + id + " yeniden kuyruğa alındı");
      } else if (act === "cancel") {
        var cres = await api("/api/jobs/" + id + "/cancel", {});
        if (cres && cres.status === "cancel_requested") toast("İptal istendi — motor parçayı bitirince uygular");
        else if (cres && cres.status === "canceled") toast("İptal edildi");
        else toast("İş #" + id + " iptal edildi");
      } else if (act === "detay") {
        EVAL_BATCH = btn.getAttribute("data-batch");
        $("e-batch").value = EVAL_BATCH;
        switchTab("eval");
        await loadEval(EVAL_BATCH, false);
        await selectJob(id);
        return;
      }
      loadQueue(); refreshState();
    } catch (err) { toast(err.message, true); }
  });
  $("q-status").addEventListener("change", loadQueue);
  $("q-search").addEventListener("input", function () { clearTimeout(window.__qTimer); window.__qTimer = setTimeout(loadQueue, 250); });
  $("q-refresh").addEventListener("click", loadQueue);
  $("q-retry-all").addEventListener("click", async function () {
    if (!window.confirm("Tüm hatalı/iptal işler yeniden kuyruğa alınsın mı?")) return;
    try {
      var r = await api("/api/queue/retry-failed", {});
      toast(r.retried + " iş yeniden kuyruğa alındı");
      loadQueue(); refreshState();
    } catch (err) { toast(err.message, true); }
  });

  /* --------------------------------------------------- başlatma + otomatik yenile */
  async function loadDefaults() {
    if (!ME) return;
    try {
      META = await api("/api/defaults");
      if (!Array.isArray(META.def_presets)) META.def_presets = [];
      if (META.defs_root === undefined || META.defs_root === null) META.defs_root = "";
      renderBuilderMeta();
      renderDefPresets();
    } catch (err) {
      toast("Varsayılanlar alınamadı: " + err.message, true);
    }
  }
  async function loadMe() {
    try {
      ME = await api("/api/me");
      applyRoleUi();
      return true;
    } catch (err) {
      if (!(err.data && err.data.auth_required)) {
        toast("Oturum bilgisi alınamadı: " + err.message, true);
      }
      return false;
    }
  }
  function parseHash() {
    var out = {};
    var h = String(location.hash || "").replace(/^#/, "");
    if (!h) return out;
    var parts = h.split("&");
    for (var i = 0; i < parts.length; i++) {
      var kv = parts[i].split("=");
      if (kv[0]) out[decodeURIComponent(kv[0])] = decodeURIComponent(kv.slice(1).join("=") || "");
    }
    return out;
  }
  async function afterAuth() {
    var h = parseHash();
    if (h.batch) EVAL_BATCH = h.batch;
    var tab = h.tab || "dash";
    if (["dash", "builder", "eval", "queue"].indexOf(tab) < 0) tab = "dash";
    await loadDefaults();
    await refreshState();
    fillBatchSelect();
    switchTab(tab);
    if (tab === "eval" && EVAL_BATCH) {
      $("e-batch").value = EVAL_BATCH;
      await loadEval(EVAL_BATCH, false);
      if (h.job) await selectJob(Number(h.job));
    }
  }
  async function submitLogin(ev) {
    if (ev) ev.preventDefault();
    var userEl = $("login-user"), passEl = $("login-pass");
    var errEl = $("login-err"), btn = $("login-btn");
    var username = (userEl.value || "").trim(), password = passEl.value || "";
    errEl.textContent = "";
    if (!username || !password) {
      errEl.textContent = "Kullanıcı adı ve parola gerekli";
      return;
    }
    btn.disabled = true;
    try {
      var r = await apiFetch("/api/login", { username: username, password: password }, "POST");
      if (!r.res.ok || !r.data || !r.data.ok) {
        errEl.textContent = (r.data && r.data.error) ? r.data.error : ("HTTP " + r.res.status);
        return;
      }
      passEl.value = "";
      var meR = await apiFetch("/api/me");
      if (!meR.res.ok || !meR.data) {
        errEl.textContent = (meR.data && meR.data.error) ? meR.data.error : "Oturum doğrulanamadı";
        return;
      }
      ME = meR.data;
      errEl.textContent = "";
      $("login-overlay").hidden = true;
      applyRoleUi();
      await afterAuth();
    } catch (err) {
      errEl.textContent = "Giriş isteği başarısız: " + err.message;
    } finally {
      btn.disabled = false;
    }
  }
  $("login-form").addEventListener("submit", submitLogin);
  $("btn-logout").addEventListener("click", async function () {
    try {
      var headers = {};
      if (TOKEN) headers["X-Admin-Token"] = TOKEN;
      await fetch("/api/logout", { method: "POST", headers: headers, credentials: "same-origin" });
    } catch (e) { /* ağ hatasında da sayfayı yenile */ }
    location.reload();
  });
  setInterval(function () {
    if (!ME) return;
    if (!$("auto-refresh").checked) return;
    if (document.hidden) return;
    refreshState();
    if (ACTIVE_TAB === "eval" && EVAL_BATCH && !SELECTED_JOB) loadEval(EVAL_BATCH, true);
    if (ACTIVE_TAB === "queue") loadQueue();
  }, 3000);
  (async function init() {
    var ok = await loadMe();
    if (!ok) return;
    await afterAuth();
  })();
})();
</script>
</body>
</html>
"""
