"""W7 — Yönetim paneli gömülü HTML/CSS/JS varlıkları (``admin.server`` için).

Tek sayfa: Panel (dashboard + sistem/depolama + partiler + audit) · Senaryo Listesi
(oluşturucu + ağırlık tablosu + CSV yükle/önizleme) · Değerlendirme (metrik kartları,
RCA, outcome, kırılım, iş tablosu + sayfalama, dışa aktarma, iş detayı + etkileşimli
telemetri) · Kuyruk (filtreler + sayfalama + toplu işlemler) · Kullanıcılar (yalnız
admin, users modu) · Denetim kaydı çekmecesi · Terim sözlüğü. Harici bağımlılık yoktur;
tüm veri ``/api/*`` uçlarından gelir. ``__TOKEN__`` yer tutucusu sunucu tarafından token
(ya da boş dize) ile değiştirilir.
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
  [hidden] { display: none !important; }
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
  table.tbl td.ellip { max-width: 280px; overflow: hidden; text-overflow: ellipsis; }
  table.tbl tr.click { cursor: pointer; }
  table.tbl tr.click:hover td { background: #16223a; }
  table.tbl tr.sel td { background: #262238; color: #ffe3a3; }
  table.tbl tr.errrow td { color: #fca5a5; background: #2a1417; white-space: normal; }
  table.tbl tr.sub td { color: var(--mut); }
  table.kv { border-collapse: collapse; font-size: 12px; width: 100%; }
  table.kv td { padding: 2px 6px 2px 0; border-bottom: 1px dotted #1f2b42; vertical-align: top; }
  table.kv td:first-child { color: var(--dim); width: 42%; }
  table.kv td:last-child { color: var(--text); font-variant-numeric: tabular-nums;
                           word-break: break-word; }
  .badge { display: inline-block; font-size: 10.5px; padding: 1px 7px; border-radius: 999px;
           border: 1px solid var(--line); color: var(--mut); background: #101827; }
  .badge.ok, .badge.done, .badge.full_success { border-color: #1f6f55; color: #86efac; }
  .badge.warn, .badge.running, .badge.partial_success { border-color: #7a5a17; color: #fcd34d; }
  .badge.bad, .badge.failed, .badge.failure { border-color: #7f2d2d; color: #fca5a5; }
  .badge.pending { border-color: #33415e; color: #9fb4d0; }
  .badge.canceled { border-color: #3d3d4d; color: #7d8496; }
  .badge.kismi { border-color: #8a5a2b; color: #fdba74; }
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
  .axes-grid label .hint { margin-left: 0; }
  #ax-failures { display: inline-flex; gap: 10px; flex-wrap: wrap; font-size: 12px; }
  #ax-failures label { flex-direction: row; align-items: center; gap: 4px; color: var(--mut); }
  .weights { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 8px 14px; }
  .weights .wg { border: 1px solid var(--line2); border-radius: 7px; padding: 6px 8px; }
  .weights .wg h4 { margin: 0 0 4px; font-size: 11.5px; color: var(--mut); font-weight: 600; }
  .weights .wg .wrow { display: flex; align-items: center; gap: 6px; margin: 2px 0; font-size: 11.5px; }
  .weights .wg .wrow span { color: var(--mut); min-width: 70px; }
  .weights .wg .wrow input { width: 86px; padding: 3px 6px; }
  .btn { font-size: 12px; padding: 6px 12px; border-radius: 7px; border: 1px solid #33415e;
         background: #101827; color: #c7d5e8; cursor: pointer; text-decoration: none;
         display: inline-block; }
  .btn:hover { border-color: var(--gold); }
  .btn.primary { background: #1d4ed8; border-color: #60a5fa; color: #fff; }
  .btn.primary:hover { background: #2563eb; }
  .btn.danger { border-color: #7f2d2d; color: #fca5a5; }
  .btn.small { padding: 2px 8px; font-size: 11px; }
  .btn[disabled] { opacity: .45; cursor: default; }
  .btn[disabled]:hover { border-color: #33415e; }
  .btn:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible,
  a:focus-visible, summary:focus-visible, tr.click:focus-visible, canvas:focus-visible,
  aside.drawer:focus-visible, nav.tabs button:focus-visible {
    outline: 2px solid var(--gold); outline-offset: 1px; }
  .estimate { font-size: 12px; color: var(--mut); min-height: 18px; margin: 4px 0 6px; }
  .estimate b { color: var(--gold); }
  .result { font-size: 12px; color: var(--mut); line-height: 1.55; }
  .result b { color: var(--text); }
  .result .errlist { color: #fca5a5; }
  .bar { height: 10px; background: #1a2438; border-radius: 5px; overflow: hidden; min-width: 90px;
         display: flex; }
  .bar > span { display: block; height: 100%; flex: 0 0 auto; background: var(--green); }
  .bar > span.done { background: var(--green); }
  .bar > span.fail { background: var(--red); }
  .bar > span.cancel { background: #64748b; }
  .bar > span.run { background: var(--blue); }
  .bar > span.part { background: var(--amber); }
  .legend { font-size: 11px; color: var(--dim); margin-top: 4px; line-height: 1.45; }
  .help { font-size: 12px; color: var(--mut); line-height: 1.6; }
  .help p { margin: 4px 0; }
  .help code { background: #0b111c; padding: 1px 5px; border-radius: 4px; color: #c7d5e8; }
  pre.code { background: #0b111c; border: 1px solid var(--line2); border-radius: 6px; padding: 8px;
             font-size: 11px; color: #b9c8dd; max-height: 260px; overflow: auto; margin: 0;
             white-space: pre-wrap; word-break: break-word; }
  canvas#d-chart { width: 100%; height: 340px; background: #0b111c; border-radius: 6px;
                   border: 1px solid var(--line2); display: block; cursor: crosshair; }
  .chart-wrap { position: relative; }
  .hoverbox { position: absolute; pointer-events: none; background: rgba(11,17,28,.96);
              border: 1px solid #3b4c6e; border-radius: 6px; padding: 4px 7px; font-size: 11px;
              color: var(--text); white-space: nowrap; z-index: 5; font-variant-numeric: tabular-nums; }
  #d-legend label.lg { display: inline-flex; align-items: center; gap: 4px; margin-right: 10px;
                       cursor: pointer; color: var(--mut); font-size: 11px; }
  #toast { position: fixed; right: 18px; bottom: 18px; max-width: 460px; background: #1c2740;
           border: 1px solid #3b4c6e; color: var(--text); padding: 9px 14px; border-radius: 8px;
           font-size: 12.5px; box-shadow: 0 6px 24px rgba(0,0,0,.45); z-index: 220; }
  #toast.err { border-color: #7f2d2d; color: #fecaca; }
  .barrow { display: flex; align-items: center; gap: 8px; margin: 3px 0; font-size: 12px; }
  .barrow .lbl { width: 150px; color: var(--mut); overflow-wrap: anywhere; }
  .barrow .bar { flex: 1; }
  .barrow .n { width: 120px; text-align: right; color: var(--text); font-variant-numeric: tabular-nums; }
  .barrow.click, .badgebtn { cursor: pointer; }
  .barrow.click:hover .lbl { color: var(--gold); }
  .barrow.click:focus-visible { outline: 2px solid var(--gold); outline-offset: 1px; }
  .presets { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .delta-good { color: var(--green); font-weight: 600; }
  .delta-bad { color: var(--red); font-weight: 600; }
  .delta-zero { color: var(--mut); }
  .pager { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px;
           font-size: 12px; color: var(--mut); }
  .pager .pinfo { font-variant-numeric: tabular-nums; color: #c7d5e8; }
  .pager label { display: inline-flex; align-items: center; gap: 5px; }
  .bulkbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 6px 8px;
             margin: 6px 0; border: 1px solid #3b4c6e; border-radius: 8px; background: #101a2c;
             font-size: 12px; }
  .identity { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .dropdown { position: relative; display: inline-block; }
  .dropdown > summary { list-style: none; cursor: pointer; }
  .dropdown > summary::-webkit-details-marker { display: none; }
  .dropdown .menu { position: absolute; top: calc(100% + 4px); left: 0; z-index: 40; display: flex;
                    flex-direction: column; gap: 4px; background: var(--card);
                    border: 1px solid var(--line); border-radius: 8px; padding: 6px;
                    min-width: 220px; box-shadow: 0 8px 24px rgba(0,0,0,.5); }
  .dropdown .menu .btn { text-align: left; }
  .batchhead { font-size: 12px; color: var(--mut); line-height: 1.55; margin-top: 4px; }
  .batchhead .bh-line { margin-top: 2px; }
  .batchhead .bh-notes { color: #c7d5e8; }
  .batchhead .bh-actions { margin-top: 6px; display: flex; gap: 6px; flex-wrap: wrap; }
  #ro-note { margin: 10px 20px 0; padding: 7px 11px; border: 1px solid #7a5a17; border-radius: 8px;
             background: #241d10; color: #ffd98a; font-size: 12px; }
  #login-overlay { position: fixed; inset: 0; z-index: 130; display: flex; align-items: center;
                   justify-content: center; padding: 20px; background: rgba(8, 12, 20, .93); }
  .login-card { width: 360px; max-width: 100%; display: flex; flex-direction: column; gap: 10px;
                background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
                padding: 22px; box-shadow: 0 12px 40px rgba(0, 0, 0, .5); }
  .login-card h2 { margin: 0; font-size: 17px; }
  .login-card p { margin: 0; }
  #login-fields, #login-token-row { display: flex; flex-direction: column; gap: 10px; }
  .login-card label { display: flex; flex-direction: column; gap: 4px; font-size: 12px;
                      color: var(--mut); }
  .login-card input { width: 100%; padding: 8px 10px; font-size: 13.5px; }
  .pw-wrap { display: flex; gap: 6px; align-items: stretch; }
  .pw-wrap input { flex: 1; min-width: 0; }
  .pw-wrap .btn { flex: 0 0 auto; }
  .login-err { min-height: 18px; color: #fca5a5; font-size: 12px; }
  #login-btn { width: 100%; padding: 8px 12px; font-size: 13px; }
  #login-token-btn { width: 100%; padding: 8px 12px; font-size: 13px; }
  aside.drawer { position: fixed; top: 0; right: 0; bottom: 0; width: min(780px, 96vw); z-index: 70;
                 background: var(--panel); border-left: 1px solid var(--line);
                 box-shadow: -12px 0 40px rgba(0, 0, 0, .55); overflow-y: auto;
                 padding: 12px 16px 26px; }
  aside#e-detail-card { width: min(920px, 96vw); }
  aside#audit-drawer { width: min(880px, 96vw); }
  aside#glossary-drawer { width: min(540px, 96vw); }
  .drawer-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
                 position: sticky; top: -12px; z-index: 3; background: var(--panel);
                 padding: 12px 0 8px; margin-top: -12px; border-bottom: 1px solid var(--line2);
                 margin-bottom: 8px; }
  .drawer-head h2 { margin: 0; font-size: 14px; }
  #modal { position: fixed; inset: 0; z-index: 120; display: flex; align-items: center;
           justify-content: center; padding: 20px; background: rgba(8, 12, 20, .72); }
  .modal-card { width: 480px; max-width: 100%; background: var(--panel); border: 1px solid var(--line);
                border-radius: 12px; padding: 18px; display: flex; flex-direction: column; gap: 10px;
                box-shadow: 0 12px 40px rgba(0, 0, 0, .55); }
  .modal-card h2 { margin: 0; font-size: 15px; }
  .modal-card p { margin: 0; color: var(--text); font-size: 13px; line-height: 1.5;
                  white-space: pre-line; }
  .modal-card input, .modal-card textarea { width: 100%; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }
  .glossary dt { color: var(--gold); font-weight: 600; margin-top: 9px; font-size: 12.5px; }
  .glossary dd { margin: 2px 0 0 0; color: var(--text); line-height: 1.5; font-size: 12px; }
  .users-role-sel { padding: 2px 5px; font-size: 11.5px; }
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
    <span class="pill" id="session-pill" hidden></span>
    <button class="btn small" id="btn-logout" type="button" hidden>Çıkış</button>
  </div>
</header>
<nav class="tabs" id="tabs" role="tablist" aria-label="Panel sekmeleri">
  <button type="button" role="tab" id="tabbtn-dash" data-tab="dash" aria-controls="tab-dash" aria-selected="true" class="active">Panel</button>
  <button type="button" role="tab" id="tabbtn-builder" data-tab="builder" aria-controls="tab-builder" aria-selected="false" tabindex="-1">Senaryo Listesi</button>
  <button type="button" role="tab" id="tabbtn-eval" data-tab="eval" aria-controls="tab-eval" aria-selected="false" tabindex="-1">Değerlendirme</button>
  <button type="button" role="tab" id="tabbtn-queue" data-tab="queue" aria-controls="tab-queue" aria-selected="false" tabindex="-1">Kuyruk</button>
  <button type="button" role="tab" id="tabbtn-users" data-tab="users" aria-controls="tab-users" aria-selected="false" tabindex="-1" hidden>Kullanıcılar</button>
</nav>
<div id="ro-note" hidden><b>salt-okunur rol (viewer)</b> — yalnız görüntüleme, indirme ve salt hesaplama yapabilirsiniz; oluşturma, kuyruğa ekleme, iptal, yeniden deneme, not düzenleme ve silme kontrolleri gizlendi.</div>
<main>
  <!-- ============================================================ PANEL -->
  <section class="tab" id="tab-dash" role="tabpanel" aria-labelledby="tabbtn-dash">
    <div class="cards" id="stat-cards"></div>
    <div class="grid2">
      <div class="card">
        <h2>Engine'ler (motor süreçleri)
          <label class="hint chk" style="margin-left:10px"><input type="checkbox" id="w-alive" checked> yalnız canlı</label>
          <span class="hint">kalp atışı 30 sn içindeyse yeşil nokta</span></h2>
        <div class="tablewrap" id="workers-table"></div>
      </div>
      <div class="card">
        <h2>Nasıl çalışır?</h2>
        <div class="help">
          <p><b>1)</b> Motoru ayrı bir terminalde başlat:
            <code id="help-worker-cmd">python -m engine.worker --workers 5 --chunk 10</code>
            <button class="btn small" id="btn-copy-cmd" type="button" title="Komutu panoya kopyala">&#10697; kopyala</button></p>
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
      <h2>Sistem ve depolama <span class="hint">kuyruk yolu, kökler, kimlik doğrulama, telemetri disk kullanımı</span></h2>
      <div id="system-body"></div>
      <div class="form-row" id="prune-row" style="margin-top:8px">
        <label>Telemetri budama: günden eski <input id="prune-days" type="number" min="0" step="1" value="7" style="width:84px"></label>
        <label class="chk"><input type="checkbox" id="prune-dry" checked> yalnız göster (dry-run)</label>
        <button id="btn-prune" class="btn small" type="button">&#129529; Telemetriyi buda</button>
        <span id="prune-info" class="hint"></span>
      </div>
    </div>
    <div class="card">
      <h2>Partiler <span class="hint">senaryo listeleri ve ilerlemeleri</span></h2>
      <div class="bulkbar" id="batch-bulk" hidden>
        <span id="batch-bulk-info">0 parti seçildi</span>
        <button id="batch-bulk-del" class="btn small danger" type="button">&#128465; Seçilen partileri sil</button>
        <button id="batch-bulk-clear" class="btn small" type="button">Seçimi temizle</button>
      </div>
      <div class="tablewrap" id="batches-table"></div>
    </div>
    <div class="card">
      <h2>Son işlemler <span class="hint">denetim kaydı (audit) — son 10 kayıt</span>
        <button id="audit-all" class="btn small" type="button" style="margin-left:8px">Tümünü gör &rarr;</button></h2>
      <div class="tablewrap" id="audit-table"></div>
    </div>
  </section>

  <!-- ==================================================== SENARYO LİSTESİ -->
  <section class="tab" id="tab-builder" role="tabpanel" aria-labelledby="tabbtn-builder" hidden>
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
          <label>Örnek sayısı (weighted) <input id="b-count" type="number" min="1" value="200" style="width:90px" title="Yalnız ağırlıklı modda; 1 veya üzeri"></label>
          <label>Tohum <input id="b-seed" type="number" step="1" value="42" style="width:84px" title="Aynı tohum + aynı eksenler aynı listeyi üretir"></label>
        </div>
        <div class="form-row">
          <label>Parti notu <input id="b-notes" placeholder="isteğe bağlı not (değerlendirme başlığında görünür)" style="width:360px" maxlength="500"></label>
        </div>
        <div class="form-row">
          <label>Tanım paketi <select id="b-def-key"></select></label>
          <label class="chk"><input type="checkbox" id="b-opt-twins" checked> twin komutları (use_twin_commands)</label>
          <label>cruise_speedup <input id="b-opt-speedup" type="number" step="0.1" min="0.1" max="5" value="1" style="width:84px" title="0,1–5 arası; 1 = değişiklik yok"></label>
          <span class="hint" id="b-def-info"></span>
        </div>
        <div class="axes-grid">
          <label>Rüzgâr hızı (kt) <span class="hint">0–80 kt · ör. 0,10,20,30,40</span>
            <input id="ax-speeds" value="0,10,20,30,40" title="0–80 kt arası sayı listesi"></label>
          <label>Rüzgâr yönü (°) <span class="hint">0–360° · 0 baş, 90 yan, 180 kuyruk</span>
            <input id="ax-dirs" value="0,45,90,135,180" title="0–360 derece"></label>
          <label>Kütle kesirleri <span class="hint">≥ 0 (0 boş, 1 MTOW, 1.2 aşırı yük)</span>
            <input id="ax-mass" value="0,0.5,1,1.2" title="MTOW kesri; negatif olamaz"></label>
          <label>CG ofsetleri (m) <span class="hint">ör. -0.05,0,0.05</span>
            <input id="ax-cg" value="-0.05,0,0.05" title="Metre; ör. -0.05, 0, 0.05"></label>
          <label>Arıza şiddetleri (0..1) <span class="hint">0–1 arası</span>
            <input id="ax-sev" value="1" title="0 ile 1 arasında"></label>
          <label>Başlangıç fazları <span class="hint">boş = tohumlu otomatik çizim</span>
            <input id="ax-phases" value="" list="phase-list" placeholder="boş = otomatik; ör. cruise,landing"></label>
        </div>
        <datalist id="phase-list"></datalist>
        <div id="ax-note" class="hint" style="margin:2px 0 6px"></div>
        <div class="form-row"><span class="lbl">Arıza türleri:</span><span id="ax-failures"></span></div>
        <div id="b-weights-wrap" hidden>
          <h3>Ağırlık tablosu (weighted) <span class="hint">boş = eşit ağırlık; doldurursanız her eksen değeri için ağırlık (≥ 0, toplam &gt; 0)</span></h3>
          <div id="b-weights" class="weights"></div>
        </div>
        <div class="form-row">
          <label class="chk"><input type="checkbox" id="b-enqueue" checked> Kuyruğa ekle (engine'ler hemen alsın)</label>
          <label class="chk"><input type="checkbox" id="b-reuse" checked> reuse (aynı senaryo + tanım koşulduysa sonucu kullan)</label>
          <label>Öncelik <input id="b-priority" type="number" step="1" value="0" style="width:72px" title="Büyük öncelik önce koşar (yaşlanma +1/saat)"></label>
          <label>Deneme hakkı <input id="b-attempts" type="number" value="2" min="1" max="20" step="1" style="width:64px" title="≥ 1"></label>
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
        <div class="form-row">
          <label>Etiket <input id="u-label" placeholder="ör. dış CSV listesi" style="width:230px"></label>
          <label>Parti notu <input id="u-notes" placeholder="isteğe bağlı not" style="width:230px" maxlength="500"></label>
        </div>
        <div class="form-row">
          <input type="file" id="u-file" accept=".csv,text/csv">
          <button id="u-template" class="btn small" type="button" title="Yalnız başlık satırıyla boş CSV şablonu indir">&#11015; Boş şablon indir</button>
        </div>
        <div id="u-preview-info" class="hint"></div>
        <div class="tablewrap" id="u-preview"></div>
        <div class="form-row" style="margin-top:8px">
          <label>Tohum <input id="u-seed" type="number" step="1" value="42" style="width:84px" title="Satırlarda seed boşsa kullanılır"></label>
          <label>Öncelik <input id="u-priority" type="number" step="1" value="0" style="width:72px"></label>
          <label>Deneme hakkı <input id="u-attempts" type="number" value="2" min="1" max="20" step="1" style="width:64px"></label>
        </div>
        <div class="form-row">
          <label class="chk"><input type="checkbox" id="u-enqueue" checked> Kuyruğa ekle</label>
          <label class="chk"><input type="checkbox" id="u-reuse" checked> reuse</label>
          <button id="u-submit" class="btn primary" type="button">&#11014; CSV yükle ve kuyruğa ekle</button>
          <button id="u-err-csv" class="btn small" type="button" hidden>&#11015; Hata raporunu indir (CSV)</button>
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
  <section class="tab" id="tab-eval" role="tabpanel" aria-labelledby="tabbtn-eval" hidden>
    <div class="card">
      <div class="form-row">
        <label>Parti <select id="e-batch" style="min-width:280px"></select></label>
        <label>Karşılaştır <select id="e-compare-batch" style="min-width:200px"></select></label>
        <button id="e-compare" class="btn" type="button">&#8644; Karşılaştır</button>
        <button id="e-refresh" class="btn" type="button">&#8635; Yenile</button>
        <button id="e-csv" class="btn" type="button" title="Partinin senaryo CSV'sini indir">&#11015; CSV</button>
        <details class="dropdown" id="e-export-menu">
          <summary class="btn" id="e-export">&#11015; Değerlendirmeyi indir &#9662;</summary>
          <div class="menu">
            <button type="button" class="btn small" data-export="json">Değerlendirme JSON</button>
            <button type="button" class="btn small" data-export="breakdown">Kırılım CSV</button>
            <button type="button" class="btn small" data-export="jobs">İşler CSV (filtreli)</button>
            <button type="button" class="btn small" data-export="compare">Karşılaştırma CSV</button>
            <button type="button" class="btn small" data-export="telemetry">Telemetri CSV (seçili iş)</button>
          </div>
        </details>
        <button id="e-help" class="btn" type="button" title="Terim sözlüğü">? Terimler</button>
      </div>
      <div class="form-row">
        <label>Yeniden dene <select id="e-retry-status">
          <option value="both">hepsi (hata + iptal)</option>
          <option value="failed">yalnız hata</option>
          <option value="canceled">yalnız iptal</option></select></label>
        <button id="e-retry" class="btn" type="button">&#8635; Seçilenleri yeniden dene</button>
        <button id="e-cancel" class="btn" type="button">&#9209; Bekleyenleri iptal et</button>
        <button id="e-delete" class="btn danger" type="button">&#128465; Partiyi sil</button>
        <button id="e-notes-edit" class="btn" type="button" title="Parti notunu düzenle">&#9998; Notu düzenle</button>
        <button id="e-clone" class="btn" type="button" title="Bu partinin eksen/tanım/not ayarlarını oluşturucuya yükle">&#10697; Bu ayarları yükle</button>
      </div>
      <div id="e-head" class="batchhead"></div>
    </div>
    <div id="e-empty" class="card help">Değerlendirilecek parti seçin (ya da <b>Senaryo Listesi</b>'nden yeni bir liste üretin).</div>
    <div id="e-body" hidden>
      <div class="cards" id="e-cards"></div>
      <div class="grid2">
        <div class="card"><h2>Kök neden (RCA) ve başarısızlık sebepleri <span class="hint">etikete tıkla → işleri süz</span></h2><div id="e-rca"></div></div>
        <div class="card"><h2>Outcome dağılımı <span class="hint">tamamlanan işler · çubuğa tıkla → süz</span></h2><div id="e-outcomes"></div></div>
      </div>
      <div class="card" id="e-compare-out" hidden></div>
      <div class="card"><h2>Kırılım <span class="hint">boyut bazında başarı (tamamlanan işler) · kovaya tıkla → işleri süz</span></h2><div id="e-breakdown" class="grid2"></div></div>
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
          <button id="e-reset" class="btn small" type="button" title="Durum/outcome/arama ve hızlı süzgeci sıfırla">Süzgeçleri sıfırla</button>
          <button id="e-quick" class="btn small" type="button" hidden title="Hızlı süzgeci kaldır"></button>
          <span class="hint" id="e-rowcount"></span>
        </div>
        <div class="bulkbar" id="e-bulk" hidden>
          <span id="e-bulk-info">0 iş seçildi</span>
          <button id="e-bulk-retry" class="btn small" type="button">&#8635; Seçilenleri yeniden dene</button>
          <button id="e-bulk-cancel" class="btn small" type="button">&#9209; Seçilenleri iptal et</button>
          <button id="e-bulk-clear" class="btn small" type="button">Seçimi temizle</button>
        </div>
        <div class="tablewrap"><table class="tbl" id="e-table"></table></div>
        <div class="pager">
          <button id="e-first" class="btn small" type="button" disabled title="İlk sayfa">&#9664;&#9664; İlk</button>
          <button id="e-prev" class="btn small" type="button" disabled>&#9664; Önceki</button>
          <span id="e-page-info" class="pinfo"></span>
          <button id="e-next" class="btn small" type="button" disabled>Sonraki &#9654;</button>
          <button id="e-last" class="btn small" type="button" disabled title="Son sayfa">Son &#9654;&#9654;</button>
          <label>Sayfa boyutu <select id="e-pagesize">
            <option value="25">25</option><option value="50">50</option>
            <option value="100" selected>100</option><option value="200">200</option>
            <option value="500">500</option></select></label>
          <button id="e-order" class="btn small" type="button" title="Sıralamayı ters çevir">Sıra: artan &#9650;</button>
        </div>
      </div>
    </div>
  </section>

  <!-- ========================================================= KUYRUK -->
  <section class="tab" id="tab-queue" role="tabpanel" aria-labelledby="tabbtn-queue" hidden>
    <div class="card">
      <div class="form-row">
        <label>Durum <select id="q-status">
          <option value="">tümü</option><option value="pending">bekliyor</option>
          <option value="running">koşuyor</option><option value="done">bitti</option>
          <option value="failed">hata</option><option value="canceled">iptal</option></select></label>
        <label>Outcome <select id="q-outcome">
          <option value="">tümü</option><option value="full_success">tam başarı</option>
          <option value="partial_success">yarı başarı</option><option value="failure">başarısız</option>
        </select></label>
        <label>Parti <select id="q-batch" style="max-width:250px"></select></label>
        <label>Altyapı <select id="q-infra">
          <option value="">tümü</option><option value="1">altyapı şüpheli</option>
          <option value="0">normal</option></select></label>
        <label>Reuse <select id="q-reused">
          <option value="">tümü</option><option value="1">reuse (kopyalanmış)</option>
          <option value="0">gerçek koşum</option></select></label>
        <label>Ara <input id="q-search" placeholder="scenario_id / etiket"></label>
        <button id="q-refresh" class="btn" type="button">&#8635; Yenile</button>
        <button id="q-retry-all" class="btn" type="button">&#8635; Tüm hatalı/iptalleri yeniden dene</button>
        <span class="hint" id="q-count"></span>
      </div>
      <div class="bulkbar" id="q-bulk" hidden>
        <span id="q-bulk-info">0 iş seçildi</span>
        <button id="q-bulk-retry" class="btn small" type="button">&#8635; Seçilenleri yeniden dene</button>
        <button id="q-bulk-cancel" class="btn small" type="button">&#9209; Seçilenleri iptal et</button>
        <button id="q-bulk-clear" class="btn small" type="button">Seçimi temizle</button>
      </div>
      <div class="tablewrap"><table class="tbl" id="q-table"></table></div>
      <div class="pager">
        <button id="q-first" class="btn small" type="button" disabled title="İlk sayfa">&#9664;&#9664; İlk</button>
        <button id="q-prev" class="btn small" type="button" disabled>&#9664; Önceki</button>
        <span id="q-page-info" class="pinfo"></span>
        <button id="q-next" class="btn small" type="button" disabled>Sonraki &#9654;</button>
        <button id="q-last" class="btn small" type="button" disabled title="Son sayfa">Son &#9654;&#9654;</button>
        <label>Sayfa boyutu <select id="q-pagesize">
          <option value="25">25</option><option value="50">50</option>
          <option value="100" selected>100</option><option value="200">200</option>
          <option value="400">400</option></select></label>
      </div>
    </div>
  </section>

  <!-- ======================================================= KULLANICILAR -->
  <section class="tab" id="tab-users" role="tabpanel" aria-labelledby="tabbtn-users" hidden>
    <div class="card">
      <h2>Kullanıcılar <span class="hint">yalnız admin · kullanıcı (users) modu</span></h2>
      <div id="users-note" class="help" hidden></div>
      <div id="users-body">
        <div class="form-row">
          <label>Kullanıcı adı <input id="usr-new-name" autocomplete="off" spellcheck="false" style="width:170px"></label>
          <label>Parola <input id="usr-new-pass" type="password" autocomplete="new-password" style="width:170px"></label>
          <label>Rol <select id="usr-new-role">
            <option value="operator">operatör</option>
            <option value="viewer">salt-okunur</option>
            <option value="admin">yönetici</option></select></label>
          <button id="usr-add" class="btn primary" type="button">&#10133; Kullanıcı ekle</button>
          <button id="usr-refresh" class="btn" type="button">&#8635; Yenile</button>
        </div>
        <div id="users-msg" class="result"></div>
        <div class="tablewrap" id="users-table"></div>
      </div>
    </div>
  </section>
</main>

<!-- ==================================================== İŞ DETAY ÇEKMECESİ -->
<aside id="e-detail-card" class="drawer" role="dialog" aria-modal="false" aria-labelledby="d-title" tabindex="-1" hidden>
  <div class="drawer-head">
    <h2>Seçili iş: <span id="d-title" class="mono"></span> <span id="d-infra"></span></h2>
    <button class="btn small" id="d-close" type="button" title="Kapat (Esc)" aria-label="Detayı kapat">&#10005; kapat</button>
  </div>
  <div class="form-row">
    <button id="d-retry" class="btn small" type="button" hidden>&#8635; Yeniden dene</button>
    <button id="d-cancel" class="btn small" type="button" hidden>&#9209; İptal</button>
    <button id="d-open-batch" class="btn small" type="button" hidden>Partiyi aç</button>
    <button id="d-copy" class="btn small" type="button" title="İş kaydını JSON olarak kopyala">&#10697; JSON kopyala</button>
    <button id="d-copy-id" class="btn small" type="button" title="İş numarası ve senaryo kimliğini kopyala">&#10697; #id kopyala</button>
    <button id="d-delete" class="btn small danger" type="button" hidden>&#128465; İşi sil</button>
    <span id="d-busy-msg" class="hint"></span>
  </div>
  <div class="grid2">
    <div>
      <h3>Zaman çizelgesi</h3>
      <table class="kv" id="d-timeline"></table>
      <h3>Senaryo</h3>
      <table class="kv" id="d-scenario"></table>
      <h3>Özet (flight_summary)</h3>
      <pre class="code" id="d-summary"></pre>
    </div>
    <div>
      <h3>Telemetri <span class="hint" id="d-tel-src"></span></h3>
      <div id="d-telemetry-msg" class="hint" style="margin:0 0 4px"></div>
      <div id="d-legend" class="legend" style="margin:0 0 4px"></div>
      <div class="chart-wrap">
        <canvas id="d-chart" tabindex="0" aria-label="Telemetri grafiği: tekerlek yakınlaştır, sürükle kaydır, çift tıkla sıfırla"></canvas>
        <div id="d-hover" class="hoverbox" hidden></div>
      </div>
      <div class="form-row" style="margin-top:6px">
        <button id="d-tel-reset" class="btn small" type="button" title="Yakınlaştırmayı sıfırla">&#10530; Yakınlaştırmayı sıfırla</button>
        <a id="d-tel-csv" class="btn small" href="#" target="_blank" rel="noopener">&#11015; Telemetri CSV indir</a>
      </div>
      <div class="hint" style="margin-left:0">Grafik: tekerlek = yakınlaştır, sürükle = kaydır, çift tık = sıfırla, legend = seri aç/kapat.</div>
    </div>
  </div>
</aside>

<!-- ==================================================== DENETİM ÇEKMECESİ -->
<aside id="audit-drawer" class="drawer" role="dialog" aria-modal="false" aria-labelledby="audit-title" tabindex="-1" hidden>
  <div class="drawer-head">
    <h2 id="audit-title">Denetim kaydı (audit)</h2>
    <button id="audit-close" class="btn small" type="button" title="Kapat (Esc)" aria-label="Denetim kaydını kapat">&#10005; kapat</button>
  </div>
  <div class="form-row">
    <label>Eylem <input id="audit-action" placeholder="ör. batch.generate" list="audit-actions" style="width:190px"></label>
    <label>Aktör <input id="audit-actor" placeholder="ör. admin" style="width:140px"></label>
    <label>Limit <select id="audit-limit">
      <option value="100">100</option><option value="250" selected>250</option>
      <option value="500">500</option></select></label>
    <button id="audit-load" class="btn small" type="button">&#8635; Getir</button>
    <span id="audit-info" class="hint"></span>
  </div>
  <datalist id="audit-actions"></datalist>
  <div class="tablewrap" id="audit-full"></div>
</aside>

<!-- ==================================================== TERİM SÖZLÜĞÜ -->
<aside id="glossary-drawer" class="drawer" role="dialog" aria-modal="false" aria-labelledby="glossary-title" tabindex="-1" hidden>
  <div class="drawer-head">
    <h2 id="glossary-title">Terim sözlüğü</h2>
    <button id="glossary-close" class="btn small" type="button" title="Kapat (Esc)" aria-label="Sözlüğü kapat">&#10005; kapat</button>
  </div>
  <dl class="glossary">
    <dt>Değerlendirilen</dt><dd>Durumu <b>done</b> (bitti) olan iş sayısı. Oranlar bu sayı üzerinden hesaplanır.</dd>
    <dt>tam başarı (full_success)</dt><dd>Uçuşun tüm hedef ve güvenlik ölçütlerini geçtiği outcome.</dd>
    <dt>yarı başarı (partial_success)</dt><dd>Uçuşun kısmi başarıyla (ör. go-around) bittiği outcome.</dd>
    <dt>başarısız (failure)</dt><dd>Kaza ya da hedefin kaçırıldığı outcome.</dd>
    <dt>max G</dt><dd>Uçuştaki en yüksek dikey yük faktörü. p99 değeri dağılımın üst %1 sınırıdır.</dd>
    <dt>Tailstrike</dt><dd>Kuyruk çarpması olayı; oran tamamlanan uçuşlar üzerinden hesaplanır.</dd>
    <dt>Kök neden (RCA)</dt><dd>Başarısızlık özetlerinden kural tabanlı çıkarılan fiziksel/kontrol kök neden etiketleri.
      Etikete tıklayınca iş tablosu ilgili sebeplere göre süzülür.</dd>
    <dt>Kırılım kovası (bucket)</dt><dd>Bir boyutun (rüzgâr hızı, yön, kütle, arıza türü, faz) aralığı/değeri.
      Kovaya tıklayınca iş tablosu o kovaya göre süzülür.</dd>
    <dt>Altyapı şüpheli (infra_failure)</dt><dd>Watchdog/istisna düşmesiyle sonuçlanan iş: başarısızlık sebepleri boş ve max G 0 olabilir; uçuş sonucu sayılmaz.</dd>
    <dt>reuse</dt><dd>Aynı fiziksel senaryo + aynı tanım paketi daha önce başarıyla koşulduysa sonucun yeni işe kopyalanması.</dd>
    <dt>probability (olasılık)</dt><dd>Ağırlıklı örneklemde senaryonun seçilme olasılığı; ağırlıklı metriklerde kullanılır.</dd>
    <dt>Ağırlıklı tam başarı</dt><dd>Tam başarı oranının olasılık kütlesiyle ağırlıklandırılmış hâli.</dd>
    <dt>Öncelik</dt><dd>Büyük değer önce koşar; bekleyen işler her saat +1 etkin öncelik kazanır (yaşlanma).</dd>
    <dt>Deneme hakkı (max_attempts)</dt><dd>Bir işin en fazla kaç kez koşulabileceği; hata sonrası yeniden denenebilir.</dd>
    <dt>Telemetri seyreltme (stride)</dt><dd>Grafikte çok satırlı 100 Hz CSV'nin her stride'inci satırı gösterilir; ham veri "Telemetri CSV indir" ile alınır.</dd>
    <dt>ETA</dt><dd>Parti ilerlemesinde kalan işlerin son 60 sn hızına ve canlı engine sayısına göre tahmini kalan süresi.</dd>
  </dl>
</aside>

<!-- ==================================================== ONAY / GİRDİ MODALI -->
<div id="modal" hidden role="dialog" aria-modal="true" aria-labelledby="modal-title" tabindex="-1">
  <div class="modal-card">
    <h2 id="modal-title">Onay</h2>
    <p id="modal-msg"></p>
    <div id="modal-input-wrap" hidden>
      <input id="modal-input" type="text" autocomplete="off">
      <textarea id="modal-textarea" rows="4" hidden></textarea>
    </div>
    <div id="modal-err" class="login-err" role="alert"></div>
    <div class="modal-actions">
      <button id="modal-cancel" class="btn" type="button">Vazgeç</button>
      <button id="modal-ok" class="btn primary" type="button">Tamam</button>
    </div>
  </div>
</div>

<!-- ==================================================== GİRİŞ KATMANI -->
<div id="login-overlay" hidden role="dialog" aria-modal="true" aria-labelledby="login-title">
  <form class="login-card" id="login-form" autocomplete="on">
    <h2 id="login-title">&#128736;&#65039; KOVAN 2.0 — Yönetim Paneli</h2>
    <p class="muted" id="login-sub">Bu panel için oturum açın.</p>
    <div id="login-fields">
      <label>Kullanıcı adı
        <input id="login-user" name="username" autocomplete="username" autocapitalize="none" spellcheck="false">
      </label>
      <label>Parola
        <span class="pw-wrap">
          <input id="login-pass" name="password" type="password" autocomplete="current-password">
          <button id="login-show" class="btn small" type="button" aria-pressed="false" title="Parolayı göster/gizle">göster</button>
        </span>
      </label>
      <div id="login-caps" class="hint" style="margin-left:0" hidden>&#9888; Caps Lock açık</div>
    </div>
    <div id="login-token-row" hidden>
      <label>Yönetici token'ı
        <input id="login-token" type="password" autocomplete="off" spellcheck="false">
      </label>
      <button id="login-token-btn" class="btn primary" type="button">Token ile giriş</button>
    </div>
    <div id="login-err" class="login-err" role="alert"></div>
    <button id="login-btn" class="btn primary" type="submit">Giriş yap</button>
  </form>
</div>
<div id="toast" role="status" aria-live="polite" aria-atomic="true" hidden></div>
<script>
(function () {
  "use strict";
  var TOKEN = "__TOKEN__";
  var STATE = null, META = null, ME = null, ACTIVE_TAB = "dash";
  var TABS = ["dash", "builder", "eval", "queue", "users"];
  var DEFAULTS_LOADED = false;
  var EVAL_BATCH = null, EVAL_DATA = null, EVAL_ROWS = [], SELECTED_JOB = null;
  var EVAL_BREAKDOWN = null, COMPARE = null;
  var EVAL_PAGE = { offset: 0, limit: 100, total: 0, loading: false, silent: false };
  var EVAL_FILTERS = { status: "", outcome: "", search: "" };
  var EVAL_ORDER = "asc";
  var EVAL_QUICK = null, EVAL_ROWS_ERR = null;
  var EVAL_PAGE_BATCH = null, EVAL_ROWS_SEQ = 0, EVAL_SEQ = 0, evalSearchTimer = null;
  var EVAL_SEL = {};
  var QUEUE_ROWS = [], QUEUE_ERR = null;
  var QUEUE_PAGE = { offset: 0, limit: 100, total: 0, loading: false, silent: false };
  var QUEUE_SEQ = 0, STATE_SEQ = 0, DETAIL_SEQ = 0, AUDIT_SEQ = 0, STORAGE_SEQ = 0;
  var QUEUE_SEL = {}, BATCH_SEL = {};
  var INFLIGHT = {};
  var toastTimer = null, LAST_TOAST = {};
  var NOT_FOUND_BATCH = null;
  var STORAGE = null, STORAGE_ERR = null, STORAGE_AT = 0;
  var CURRENT_JOB = null;
  var TEL = { data: null, jobId: null, series: [], tIdx: -1, zoom: null, hoverT: null,
    hoverX: 0, hoverY: 0, drag: null };
  var MODAL = null;
  var LOGIN_MODE = "users";
  var USERS = [];
  var LAST_IMPORT_ERRORS = [];
  var WEIGHTS_CACHE = {}, WEIGHTS_SIG = "";
  var TEL_COLORS = ["#60a5fa", "#93c5fd", "#34d399", "#f59e0b", "#f87171", "#c084fc",
    "#facc15", "#2dd4bf", "#fb923c", "#a3e635"];

  var TR = {
    status: { pending: "bekliyor", running: "koşuyor", done: "bitti", failed: "hata", canceled: "iptal" },
    outcome: { full_success: "tam başarı", partial_success: "yarı başarı", failure: "başarısız" },
    source: { generated: "üretici", csv: "CSV", manual: "elle" },
    mode: { factorial: "tam çarpım", weighted: "ağırlıklı", csv: "CSV" },
    auth: { users: "kullanıcı", token: "token", open: "açık" },
    role: { admin: "yönetici", operator: "operatör", viewer: "salt-okunur" },
    worker: { idle: "boşta", running: "koşuyor", stopped: "durdu" },
    failure: { none: "arıza yok", engine: "motor", flap_gear: "flap/iniş takımı",
      cg_shift: "CG kayması", sensor_noise: "sensör gürültüsü" },
    phase: { takeoff: "kalkış", climb: "tırmanış", cruise: "seyir", descent: "alçalma",
      approach: "yaklaşma", landing: "iniş" },
    profile: { takeoff: "kalkış", climb: "tırmanış", cruise: "seyir", approach: "yaklaşma",
      landing: "iniş", full_mission: "tam görev" },
    batchState: { running: "koşuyor", pending: "bekliyor", failed: "hata", canceled: "iptal",
      partial: "kısmi", done: "bitti" }
  };
  var RCA_TR = {
    rudder_saturation_crosswind: "dümen doyumu (yan rüzgâr)",
    tailstrike_high_weight: "ağırlıkta tailstrike",
    wind_shear_energy_mgmt: "rüzgâr shear enerji yönetimi",
    late_flare: "geç flare",
    trajectory_tracking_weakness: "yörünge takip zayıflığı",
    engine_out_recovery_insufficient: "motor arızasından toparlanma yetersiz",
    flare_speed_law: "flare hız yasası",
    approach_energy_excess: "fazla yaklaşma enerjisi",
    lateral_energy_mgmt: "yanal enerji yönetimi",
    shear_energy_mgmt: "shear enerji yönetimsizliği",
    heavy_shear_crash: "ağır shear çakışması"
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function nf(v, d) {
    if (!isNum(v)) return "—";
    var digits = d === undefined ? 0 : d;
    try {
      return v.toLocaleString("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    } catch (e) {
      return v.toFixed(digits).replace(".", ",");
    }
  }
  function fmt(v, d) { return isNum(v) ? nf(v, d) : "—"; }
  function pct(v, d) {
    if (!isNum(v)) return "—";
    return nf(100 * v, d === undefined ? 1 : d) + "%";
  }
  function dur(sec) {
    if (!isNum(sec) || sec < 0) return "—";
    if (sec < 90) return nf(sec, 0) + " sn";
    if (sec < 5400) return nf(sec / 60, 1) + " dk";
    return nf(sec / 3600, 1) + " sa";
  }
  function fmtBytes(n) {
    if (!isNum(n) || n < 0) return "—";
    if (n < 1024) return nf(n, 0) + " B";
    if (n < 1024 * 1024) return nf(n / 1024, 1) + " KB";
    if (n < 1024 * 1024 * 1024) return nf(n / (1024 * 1024), 1) + " MB";
    return nf(n / (1024 * 1024 * 1024), 2) + " GB";
  }
  function fmtTime(ts) {
    if (!isNum(ts)) return "—";
    try { return new Date(ts * 1000).toLocaleString("tr-TR"); } catch (e) { return String(ts); }
  }
  function shortHash(h) { return h ? String(h).slice(0, 10) : "—"; }
  function trOf(kind, v) {
    if (v === null || v === undefined || v === "") return "—";
    var m = TR[kind] || {};
    return m[v] || String(v);
  }
  function trEnum(kind, v) {
    if (v === null || v === undefined || v === "") return "—";
    var m = TR[kind] || {};
    var t = m[v];
    if (!t || t === v) return String(v);
    return t + " (" + v + ")";
  }
  function toast(msg, isErr) {
    var el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.className = isErr ? "err" : "";
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, isErr ? 6500 : 3500);
  }
  function toastOnce(key, msg, isErr) {
    var now = Date.now();
    if (LAST_TOAST[key] && now - LAST_TOAST[key] < 8000) return;
    LAST_TOAST[key] = now;
    toast(msg, isErr);
  }
  function badgeStatus(s) {
    var m = { pending: "bekliyor", running: "koşuyor", done: "bitti", failed: "hata", canceled: "iptal" };
    return '<span class="badge ' + esc(s) + '">' + esc(m[s] || s) + "</span>";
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
  function badgeSource(s) {
    return '<span class="badge" title="' + esc(s) + '">' + esc(trOf("source", s)) + "</span>";
  }
  function badgeBatchState(st) {
    var map = { running: "running", pending: "pending", failed: "failed", canceled: "canceled",
      partial: "kismi", done: "done" };
    return '<span class="badge ' + (map[st] || "pending") + '">' + esc(trOf("batchState", st)) + "</span>";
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
  function kvRow(k, v) { return "<tr><td>" + esc(k) + "</td><td>" + esc(v) + "</td></tr>"; }
  function setHtmlIfChanged(el, html) {
    if (!el) return false;
    if (el.__html === html) return false;
    el.__html = html;
    el.innerHTML = html;
    return true;
  }
  function copyText(text, okMsg) {
    if (text === null || text === undefined || text === "") { toast("Kopyalanacak metin yok", true); return; }
    var s = String(text);
    var done = function () { toast(okMsg || "Panoya kopyalandı"); };
    var fail = function () { toast("Kopyalanamadı (pano izni yok)", true); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        navigator.clipboard.writeText(s).then(done, function () {
          if (fallbackCopy(s)) done(); else fail();
        });
      } catch (e) { if (fallbackCopy(s)) done(); else fail(); }
    } else if (fallbackCopy(s)) done(); else fail();
  }
  function fallbackCopy(text) {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "readonly");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (e) { return false; }
  }
  /* --------------------------------------------------------- görünürlük + odak */
  function isVisible(el) {
    var n = el;
    while (n && n.nodeType === 1) {
      if (n.hidden) return false;
      if (n.style && n.style.display === "none") return false;
      n = n.parentNode;
    }
    return true;
  }
  function trapFocus(container, ev) {
    if (!container || !ev || ev.key !== "Tab") return;
    var nodes = container.querySelectorAll("button, input, select, textarea, a[href], [tabindex]");
    var list = [];
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (el.disabled) continue;
      if (el.getAttribute && el.getAttribute("tabindex") === "-1") continue;
      if (!isVisible(el)) continue;
      list.push(el);
    }
    if (!list.length) { ev.preventDefault(); return; }
    var first = list[0], last = list[list.length - 1];
    var active = document.activeElement;
    var idx = list.indexOf(active);
    if (ev.shiftKey) {
      if (idx <= 0) { ev.preventDefault(); last.focus(); }
    } else if (idx < 0 || idx === list.length - 1) {
      ev.preventDefault(); first.focus();
    }
  }

  /* --------------------------------------------------------- onay / girdi modalı */
  function openModal(opts) {
    return new Promise(function (resolve) {
      if (MODAL) closeModal(null);
      var m = $("modal");
      $("modal-title").textContent = opts.title || "Onay";
      $("modal-msg").textContent = opts.message || "";
      var wrap = $("modal-input-wrap"), inp = $("modal-input"), ta = $("modal-textarea");
      wrap.hidden = !(opts.input || opts.multiline);
      inp.hidden = !opts.input;
      ta.hidden = !opts.multiline;
      if (opts.input) {
        inp.type = opts.type || "text";
        inp.value = opts.value === null || opts.value === undefined ? "" : String(opts.value);
        inp.placeholder = opts.placeholder || "";
      }
      if (opts.multiline) {
        ta.value = opts.value === null || opts.value === undefined ? "" : String(opts.value);
        ta.placeholder = opts.placeholder || "";
      }
      $("modal-err").textContent = "";
      var ok = $("modal-ok"), cancel = $("modal-cancel");
      ok.textContent = opts.okText || "Tamam";
      cancel.textContent = opts.cancelText || "Vazgeç";
      ok.className = "btn " + (opts.danger ? "danger" : "primary");
      m.hidden = false;
      MODAL = { opts: opts, resolve: resolve };
      setTimeout(function () {
        if (opts.multiline) { ta.focus(); } else if (opts.input) { inp.focus(); if (inp.select) inp.select(); }
        else { cancel.focus(); }
      }, 0);
    });
  }
  function closeModal(result) {
    var m = $("modal");
    if (m) m.hidden = true;
    var cur = MODAL;
    MODAL = null;
    if (cur) cur.resolve(result);
  }
  function modalOk() {
    if (!MODAL) return;
    var opts = MODAL.opts, val = true;
    if (opts.input || opts.multiline) {
      var inp = opts.multiline ? $("modal-textarea") : $("modal-input");
      var text = inp.value;
      if (opts.required && !String(text || "").trim()) {
        $("modal-err").textContent = opts.requiredMsg || "Bu alan boş olamaz";
        inp.focus();
        return;
      }
      if (opts.input && opts.type === "number") {
        var raw = String(text || "").trim().replace(",", ".");
        var n = Number(raw);
        if (raw === "" || !isFinite(n) || (opts.min !== undefined && n < opts.min) ||
            (opts.max !== undefined && n > opts.max)) {
          $("modal-err").textContent = opts.errMsg || "Geçerli bir sayı girin";
          inp.focus();
          return;
        }
        val = n;
      } else {
        val = text;
      }
    }
    closeModal(val);
  }
  function uiConfirm(message, opts) {
    opts = opts || {};
    return openModal({
      title: opts.title || "Onay", message: message, danger: !!opts.danger,
      okText: opts.okText || "Evet", cancelText: opts.cancelText || "Vazgeç"
    }).then(function (v) { return v === true; });
  }
  function uiPrompt(title, message, opts) {
    opts = opts || {};
    return openModal({
      title: title, message: message, input: !opts.multiline, multiline: !!opts.multiline,
      type: opts.type || "text", value: opts.value || "", placeholder: opts.placeholder || "",
      required: !!opts.required, requiredMsg: opts.requiredMsg, okText: opts.okText || "Kaydet",
      cancelText: opts.cancelText || "Vazgeç"
    }).then(function (v) { return v === null || v === undefined ? null : v; });
  }
  $("modal-ok").addEventListener("click", modalOk);
  $("modal-cancel").addEventListener("click", function () { closeModal(null); });
  $("modal").addEventListener("mousedown", function (ev) {
    if (ev.target === $("modal")) closeModal(null);
  });
  $("modal").addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      ev.preventDefault(); ev.stopPropagation(); closeModal(null); return;
    }
    if (ev.key === "Enter" && ev.target !== $("modal-textarea")) {
      ev.preventDefault(); ev.stopPropagation(); modalOk(); return;
    }
    trapFocus($("modal"), ev);
  });

  /* --------------------------------------------------------- görev kilidi (H10) */
  async function busyRun(btn, key, fn) {
    if (key && INFLIGHT[key]) return undefined;
    if (btn && btn.disabled) return undefined;
    if (key) INFLIGHT[key] = true;
    if (btn) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }
    try {
      return await fn();
    } finally {
      if (key) delete INFLIGHT[key];
      if (btn) { btn.disabled = false; btn.removeAttribute("aria-busy"); }
    }
  }
  function disAttr(key) { return INFLIGHT[key] ? " disabled" : ""; }

  /* --------------------------------------------------------- API + indirme */
  function apiHeaders(extra) {
    var headers = extra || {};
    if (TOKEN) headers["X-Admin-Token"] = TOKEN;
    return headers;
  }
  async function apiFetch(path, body, method) {
    var headers = apiHeaders({});
    var opts = {
      method: method || (body !== undefined ? "POST" : "GET"),
      headers: headers,
      credentials: "same-origin"
    };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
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
      else if (res.status === 401 && ME && ME.auth_mode === "token") requireTokenLogin();
      throw err;
    }
    return data;
  }
  async function downloadPost(path, body, filename) {
    var headers = apiHeaders({ "Content-Type": "application/json" });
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
      else if (res.status === 401 && ME && ME.auth_mode === "token") requireTokenLogin();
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
  function downloadText(filename, text, mime) {
    saveBlob(new Blob([text], { type: mime || "text/csv;charset=utf-8" }), filename);
  }
  function csvUrl(batchId) {
    var base = "/api/batches/" + encodeURIComponent(batchId) + "/csv";
    return TOKEN ? base + "?token=" + encodeURIComponent(TOKEN) : base;
  }
  function telemetryCsvUrl(jobId) {
    var base = "/api/jobs/" + encodeURIComponent(jobId) + "/telemetry?format=csv";
    return TOKEN ? base + "&token=" + encodeURIComponent(TOKEN) : base;
  }
  function safeFile(s) {
    return String(s === null || s === undefined ? "x" : s).replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 80) || "x";
  }
  function csvCell(v) {
    if (v === null || v === undefined) return "";
    var s = typeof v === "object" ? JSON.stringify(v) : String(v);
    if (/[",\r\n]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }
  function toCsv(header, rows) {
    var lines = [header.map(csvCell).join(",")];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i], cells = [];
      for (var j = 0; j < header.length; j++) cells.push(csvCell(r[j]));
      lines.push(cells.join(","));
    }
    return "\ufeff" + lines.join("\r\n") + "\r\n";
  }

  /* --------------------------------------------------------- hash + sekmeler */
  function safeDecode(s) {
    try { return decodeURIComponent(String(s || "")); } catch (e) { return String(s || ""); }
  }
  function parseHash() {
    var out = {};
    try {
      var h = String(location.hash || "").replace(/^#/, "");
      if (!h) return out;
      var parts = h.split("&");
      for (var i = 0; i < parts.length; i++) {
        var kv = parts[i].split("=");
        var key = safeDecode(kv[0]);
        if (key) out[key] = safeDecode(kv.slice(1).join("=") || "");
      }
    } catch (e) { return out; }
    return out;
  }
  function updateHash() {
    try {
      var h = "#tab=" + ACTIVE_TAB;
      if (EVAL_BATCH && (ACTIVE_TAB === "eval" || SELECTED_JOB)) {
        h += "&batch=" + encodeURIComponent(EVAL_BATCH);
      }
      if (SELECTED_JOB) h += "&job=" + encodeURIComponent(SELECTED_JOB);
      if (location.hash !== h) history.replaceState(null, "", h);
    } catch (e) { /* file:// vb. */ }
  }
  function switchTab(name, opts) {
    if (TABS.indexOf(name) < 0) name = "dash";
    if (name === "users" && !canAdmin()) name = "dash";
    ACTIVE_TAB = name;
    var tabs = document.querySelectorAll("#tabs button[data-tab]");
    for (var i = 0; i < tabs.length; i++) {
      var on = tabs[i].getAttribute("data-tab") === name;
      tabs[i].className = on ? "active" : "";
      tabs[i].setAttribute("aria-selected", on ? "true" : "false");
      tabs[i].tabIndex = on ? 0 : -1;
    }
    for (var k = 0; k < TABS.length; k++) {
      var el = $("tab-" + TABS[k]);
      if (el) el.hidden = TABS[k] !== name;
    }
    updateHash();
    if (opts && opts.noLoad) return;
    if (name === "dash") refreshState();
    if (name === "eval") { if (EVAL_BATCH) loadEval(EVAL_BATCH, true); else renderEval(false); }
    if (name === "queue") loadQueue();
    if (name === "builder") updateEstimateLocal();
    if (name === "users") loadUsers();
  }
  $("tabs").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-tab]") : null;
    if (b) switchTab(b.getAttribute("data-tab"));
  });
  $("tabs").addEventListener("keydown", function (ev) {
    var btns = document.querySelectorAll("#tabs button[data-tab]");
    var list = [];
    for (var i = 0; i < btns.length; i++) if (!btns[i].hidden) list.push(btns[i]);
    if (!list.length) return;
    var idx = list.indexOf(document.activeElement);
    var next = null;
    if (ev.key === "ArrowRight") next = list[(idx + 1) % list.length];
    else if (ev.key === "ArrowLeft") next = list[(idx - 1 + list.length) % list.length];
    else if (ev.key === "Home") next = list[0];
    else if (ev.key === "End") next = list[list.length - 1];
    if (next) { ev.preventDefault(); next.focus(); switchTab(next.getAttribute("data-tab")); }
  });

  /* --------------------------------------------------------- kimlik + roller */
  function canWrite() { return !!ME && ME.can_write !== false; }
  function canDelete() { return !!ME && ME.can_delete !== false; }
  function canAdmin() { return !!ME && ME.can_admin === true; }
  function setControlAllowed(id, allowed) {
    var el = $(id);
    if (!el) return;
    el.hidden = !allowed;
    el.disabled = !allowed;
  }
  function updateSessionPill() {
    var el = $("session-pill");
    if (!el) return;
    if (!ME || !isNum(ME.expires_at)) { el.hidden = true; return; }
    var left = ME.expires_at - Date.now() / 1000;
    el.hidden = false;
    el.title = "Oturum bitişi: " + fmtTime(ME.expires_at);
    if (left <= 0) { el.className = "pill bad"; el.textContent = "oturum doldu"; return; }
    var hh = Math.floor(left / 3600), mm = Math.floor((left % 3600) / 60), ss = Math.floor(left % 60);
    var txt = (hh > 0 ? hh + " sa " : "") + (hh > 0 || mm > 0 ? mm + " dk" : "") +
      (hh > 0 ? "" : " " + (ss < 10 ? "0" : "") + ss + " sn");
    el.className = "pill " + (left < 300 ? "warn" : "");
    el.textContent = "oturum: " + txt + " kaldı";
  }
  function applyRoleUi() {
    var who = $("who"), logout = $("btn-logout"), note = $("ro-note");
    var usersTab = $("tabbtn-users");
    if (who) {
      if (!ME) who.textContent = "giriş gerekli";
      else if (ME.auth_mode === "users") who.textContent = ME.username + " · " + trOf("role", ME.role);
      else if (ME.auth_mode === "token") who.textContent = "token" + (ME.username && ME.username !== "token" ? " · " + ME.username : "");
      else who.textContent = "açık mod" + (ME.username ? " · " + ME.username : "");
    }
    if (logout) {
      var showLogout = !!(ME && (ME.auth_mode === "users" || ME.auth_mode === "token"));
      logout.hidden = !showLogout;
      logout.textContent = (ME && ME.auth_mode === "token") ? "Tokenı temizle" : "Çıkış";
    }
    if (note) note.hidden = !(ME && ME.can_write === false);
    if (usersTab) usersTab.hidden = !canAdmin();
    if (ACTIVE_TAB === "users" && !canAdmin()) switchTab("dash", { noLoad: true });
    var w = canWrite(), d = canDelete();
    ["b-generate", "b-export", "b-estimate", "u-submit", "e-retry", "e-cancel", "q-retry-all",
      "e-notes-edit", "e-bulk-retry", "e-bulk-cancel", "q-bulk-retry", "q-bulk-cancel"]
      .forEach(function (id) { setControlAllowed(id, w); });
    setControlAllowed("e-delete", w && d);
    setControlAllowed("batch-bulk-del", w && d);
    setControlAllowed("btn-prune", canAdmin());
    if ($("prune-row")) $("prune-row").hidden = !canAdmin();
    setControlAllowed("usr-add", canAdmin());
    if ($("batch-bulk")) $("batch-bulk").hidden = !(w && d && selectedBatchIds().length > 0);
    renderBulkBars();
    updateSessionPill();
  }
  function showLogin(message, mode) {
    var ov = $("login-overlay");
    LOGIN_MODE = mode === "token" ? "token" : "users";
    var tokenMode = LOGIN_MODE === "token";
    if ($("login-fields")) $("login-fields").hidden = tokenMode;
    if ($("login-token-row")) $("login-token-row").hidden = !tokenMode;
    if ($("login-btn")) $("login-btn").hidden = tokenMode;
    if ($("login-sub")) {
      $("login-sub").textContent = tokenMode ?
        "Bu sunucu token ile korunuyor; yönetici token'ını girin." : "Bu panel için oturum açın.";
    }
    if (ov) ov.hidden = false;
    if ($("login-err")) $("login-err").textContent = message || "";
    setTimeout(function () {
      var u = tokenMode ? $("login-token") : $("login-user");
      if (!tokenMode && u && u.value) u = $("login-pass");
      if (u) u.focus();
    }, 0);
  }
  function requireLogin() {
    var was = !!ME;
    var already = $("login-overlay") && !$("login-overlay").hidden;
    var keep = (already && $("login-err") && $("login-err").textContent) || "";
    if (MODAL) closeModal(null);
    ME = null;
    applyRoleUi();
    /* H31: oturum bitince satır içi/detay yazma düğmeleri de gizlenir */
    ["d-retry", "d-cancel", "d-delete", "d-open-batch"].forEach(function (id) {
      if ($(id)) $(id).hidden = true;
    });
    try { renderEvalRows(); renderQueueRows(); if (STATE) renderDashboard(); } catch (e) { /* yok */ }
    showLogin(was ? "Oturumun süresi doldu; yeniden giriş yapın." : (already ? keep : ""), "users");
  }
  function requireTokenLogin(msg) {
    if (MODAL) closeModal(null);
    ME = null;
    applyRoleUi();
    try { renderEvalRows(); renderQueueRows(); if (STATE) renderDashboard(); } catch (e) { /* yok */ }
    showLogin(msg || "Token geçersiz; yeniden girin.", "token");
  }
  function updateWorkerCommand() {
    var el = $("help-worker-cmd");
    if (!el) return;
    var qp = (STATE && STATE.queue && STATE.queue.path) || "artifacts/w6_queue/queue.sqlite3";
    el.textContent = 'python -m engine.worker --workers 5 --chunk 10 --queue "' + qp + '"';
  }
  function clearEvalSelection() {
    DETAIL_SEQ++;
    SELECTED_JOB = null;
    CURRENT_JOB = null;
    if ($("e-detail-card")) $("e-detail-card").hidden = true;
    hideHoverBox();
    TEL.data = null;
    EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
    EVAL_QUICK = null; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
    EVAL_PAGE_BATCH = null;
    resetEvalRows();
    renderQuickChip();
    renderBulkBars();
  }

  /* ============================================================ PANEL (dashboard) */
  function findBatch(id) {
    var b = (STATE && STATE.batches) || [];
    for (var i = 0; i < b.length; i++) if (b[i] && b[i].batch_id === id) return b[i];
    return null;
  }
  function renderHeader() {
    var q = STATE.queue, w = STATE.workers || [];
    var alive = 0;
    for (var i = 0; i < w.length; i++) if (w[i].alive) alive++;
    var c = q.counts;
    var pills = [];
    pills.push('<span class="pill">kuyruk: <b>' + nf(c.total, 0) + "</b> iş</span>");
    pills.push('<span class="pill ' + (c.pending > 0 ? "warn" : "") + '">bekleyen <b>' + nf(c.pending, 0) + "</b></span>");
    pills.push('<span class="pill ' + (c.running > 0 ? "warn" : "") + '">koşan <b>' + nf(c.running, 0) + "</b></span>");
    pills.push('<span class="pill good">bitti <b>' + nf(c.done, 0) + "</b></span>");
    if (c.failed > 0) pills.push('<span class="pill bad">hata <b>' + nf(c.failed, 0) + "</b></span>");
    if (q.infra_failures > 0) {
      pills.push('<span class="pill bad">altyapı şüpheli <b>' + nf(q.infra_failures, 0) + "</b></span>");
    }
    pills.push('<span class="pill ' + (alive > 0 ? "good" : "") + '">engine: <b>' + alive + "</b> canlı</span>");
    pills.push('<span class="pill">şema <b>' + esc(q.schema_version) + "</b></span>");
    setHtmlIfChanged($("head-pills"), pills.join(""));
    if ($("help-queue-path")) $("help-queue-path").textContent = q.path || "—";
    updateWorkerCommand();
  }
  function statCard(k, v, n, cls) {
    return '<div class="stat ' + (cls || "") + '"><div class="k">' + esc(k) + '</div><div class="v">' +
      v + '</div><div class="n">' + (n || "&nbsp;") + "</div></div>";
  }
  function workerInfoShort(info) {
    if (!info || typeof info !== "object") return "—";
    var parts = [];
    if (info.workers !== undefined) parts.push("işçi=" + info.workers);
    if (info.chunk !== undefined) parts.push("parça=" + info.chunk);
    if (info.telemetry !== undefined) {
      parts.push("telemetri=" + (info.telemetry ? "açık" : "kapalı") +
        (info.telemetry_mode ? "(" + info.telemetry_mode + ")" : ""));
    }
    if (info.pool_mode) parts.push("havuz=" + info.pool_mode);
    if (info.heartbeat_interval_s !== undefined) {
      parts.push("kalp=" + nf(Number(info.heartbeat_interval_s), 1) + " sn");
    }
    if (info.aging_s !== undefined) parts.push("yaşlanma=" + nf(Number(info.aging_s), 0) + " sn");
    if (info.runs_root) parts.push("runs=" + info.runs_root);
    return parts.length ? parts.join(" · ") : "—";
  }
  function batchState(c) {
    var total = c.total || 0;
    if ((c.running || 0) > 0) return "running";
    if ((c.pending || 0) > 0) return "pending";
    if (!total) return "done";
    var fin = c.failed || 0, can = c.canceled || 0, done = c.done || 0;
    if (done === 0 && fin === 0 && can > 0) return "canceled";
    if (done === 0 && fin > 0) return "failed";
    if (done > 0 && (fin > 0 || can > 0)) return "partial";
    if (done > 0) return "done";
    return "canceled";
  }
  function batchEtaText(c, q) {
    var finished = (c.done || 0) + (c.failed || 0) + (c.canceled || 0);
    var remaining = Math.max(0, (c.total || 0) - finished);
    if (remaining <= 0) return "tamamlandı";
    var qq = q || (STATE && STATE.queue) || {};
    var alive = isNum(qq.workers_alive) ? qq.workers_alive : 0;
    if (!alive && STATE && STATE.workers) {
      for (var i = 0; i < STATE.workers.length; i++) if (STATE.workers[i].alive) alive++;
    }
    var rates = [];
    if (isNum(qq.done_last_60s) && qq.done_last_60s > 0) rates.push(qq.done_last_60s / 60);
    if (isNum(qq.throughput_per_min) && qq.throughput_per_min > 0) rates.push(qq.throughput_per_min / 60);
    if (alive > 0 && isNum(qq.avg_wall_s) && qq.avg_wall_s > 0) rates.push(alive / qq.avg_wall_s);
    if (!rates.length) {
      return ((c.running || 0) > 0 || alive > 0) ? "kalan süre hesaplanıyor (hız ölçülüyor)" : "engine bekleniyor";
    }
    var rate = Math.max.apply(null, rates);
    return "kalan ≈ " + dur(remaining / rate);
  }
  function batchProgressHtml(it, q) {
    var c = it.counts || {}, total = c.total || 0;
    function w(n) { return total > 0 ? Math.max(0, Math.min(100, 100 * (n || 0) / total)) : 0; }
    var bar = '<div class="bar" title="bitti ' + (c.done || 0) + " · hata " + (c.failed || 0) +
      " · iptal " + (c.canceled || 0) + " · koşan " + (c.running || 0) + " · bekleyen " + (c.pending || 0) + '">' +
      ((c.done || 0) > 0 ? '<span class="done" style="width:' + w(c.done).toFixed(2) + '%"></span>' : "") +
      ((c.failed || 0) > 0 ? '<span class="fail" style="width:' + w(c.failed).toFixed(2) + '%"></span>' : "") +
      ((c.canceled || 0) > 0 ? '<span class="cancel" style="width:' + w(c.canceled).toFixed(2) + '%"></span>' : "") +
      ((c.running || 0) > 0 ? '<span class="run" style="width:' + w(c.running).toFixed(2) + '%"></span>' : "") +
      "</div>";
    var pctDone = total > 0 ? nf(100 * (c.done || 0) / total, 1) + "% tamam" : "—";
    var legend = esc(pctDone) + " · " + esc(batchEtaText(c, q)) + '<br><span class="muted">bitti ' +
      nf(c.done || 0, 0) + " · koşan " + nf(c.running || 0, 0) + " · bekleyen " + nf(c.pending || 0, 0) +
      " · hata " + nf(c.failed || 0, 0) + " · iptal " + nf(c.canceled || 0, 0) + "</span>";
    return bar + '<div class="legend">' + legend + "</div>";
  }
  function auditTargetHtml(e) {
    var t = (e && e.target !== null && e.target !== undefined) ? String(e.target) : "";
    if (!t || t === "-") return '<span class="muted">—</span>';
    var h = '<span title="' + esc(t) + '">' + esc(t) + "</span>";
    var batches = (STATE && STATE.batches) || [];
    for (var i = 0; i < batches.length; i++) {
      if (batches[i].batch_id === t) {
        h += ' <button class="btn small" type="button" data-audit-batch="' + esc(t) +
          '" title="Partiyi değerlendirmede aç">aç</button>';
        return h;
      }
    }
    var m = /^iş #(\d+)$/.exec(t) || /^#?(\d+)$/.exec(t);
    if (m) {
      h += ' <button class="btn small" type="button" data-audit-job="' + esc(m[1]) +
        '" title="İş detayını aç">aç</button>';
    }
    return h;
  }
  function auditTableHtml(entries, withId) {
    var ah = '<table class="tbl"><thead><tr>' + (withId ? '<th class="num">#</th>' : "") +
      "<th>Zaman</th><th>Aktör</th><th>İşlem</th><th>Hedef</th><th>Ayrıntı</th></tr></thead><tbody>";
    var ncol = withId ? 6 : 5;
    if (!entries.length) {
      ah += '<tr><td colspan="' + ncol + '" class="muted">kayıt yok</td></tr>';
      return ah + "</tbody></table>";
    }
    for (var k = 0; k < entries.length; k++) {
      var ae = entries[k] || {};
      var detail = auditDetail(ae.detail);
      ah += "<tr>" + (withId ? '<td class="num">' + esc(ae.id === undefined ? "" : ae.id) + "</td>" : "") +
        "<td>" + esc(fmtTime(ae.at)) + "</td><td>" + esc(ae.actor || "—") +
        '</td><td><span class="badge">' + esc(ae.action || "—") + "</span></td><td>" +
        auditTargetHtml(ae) + '</td><td class="ellip" title="' + esc(detail) + '">' + esc(detail) + "</td></tr>";
    }
    return ah + "</tbody></table>";
  }
  function auditDetail(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "object") {
      try { return JSON.stringify(v); } catch (e) { return String(v); }
    }
    return String(v);
  }
  function renderDashboard() {
    var q = STATE.queue, w = STATE.workers || [], b = STATE.batches || [];
    var cards = [];
    cards.push(statCard("Toplam iş", nf(q.counts.total, 0), nf(q.reused || 0, 0) + " reuse (önceden koşulmuş)", ""));
    cards.push(statCard("Bekleyen", nf(q.counts.pending, 0),
      isNum(q.oldest_pending_age_s) ? ("en eski " + dur(q.oldest_pending_age_s) + " önce eklendi") : "kuyruk boş",
      q.counts.pending > 0 ? "gold" : ""));
    cards.push(statCard("Koşan", nf(q.counts.running, 0), nf(q.workers_alive || 0, 0) + " canlı engine", "blue"));
    cards.push(statCard("Biten", nf(q.counts.done, 0),
      "tam " + nf(q.outcomes.full_success, 0) + " · yarı " + nf(q.outcomes.partial_success, 0) +
      " · başarısız " + nf(q.outcomes.failure, 0), "green"));
    cards.push(statCard("Hatalı / iptal", nf(q.counts.failed, 0) + " / " + nf(q.counts.canceled, 0),
      q.counts.failed > 0 ? "hatalıları Kuyruk sekmesinden yeniden dene" : "",
      q.counts.failed > 0 ? "red" : ""));
    cards.push(statCard("Tam başarı", pct(q.full_success_rate), "tamamlanan işler üzerinden", "green"));
    cards.push(statCard("Ort. max G", fmt(q.avg_max_g, 2), "tamamlanan uçuşlar", ""));
    cards.push(statCard("Son 60 sn", nf(q.done_last_60s, 0),
      "uçuş/dk ≈ " + fmt(q.throughput_per_min, 1) + " · ort. " + fmt(q.avg_wall_s, 1) + " sn/iş", ""));
    setHtmlIfChanged($("stat-cards"), cards.join(""));

    var onlyAlive = $("w-alive") ? $("w-alive").checked : false;
    var shown = [];
    for (var wi = 0; wi < w.length; wi++) if (!onlyAlive || w[wi].alive) shown.push(w[wi]);
    var wh = '<table class="tbl"><thead><tr><th></th><th>worker_id</th><th>pid / host</th><th>durum</th>' +
      '<th>kalp atışı</th><th>şu an</th><th>yapılandırma</th><th class="num">parça</th>' +
      '<th class="num">iş (tamam/hata)</th><th>başladı</th></tr></thead><tbody>';
    if (!w.length) {
      wh += '<tr><td colspan="10" class="muted">Henüz engine kaydı yok — ayrı terminalde ' +
        "<code>python -m engine.worker</code> başlatın (komut yandaki kartta).</td></tr>";
    } else if (!shown.length) {
      wh += '<tr><td colspan="10" class="muted">Bu süzgece uyan canlı engine yok (toplam ' +
        nf(w.length, 0) + " kayıt; “yalnız canlı” işaretini kaldırın).</td></tr>";
    }
    for (var i = 0; i < shown.length; i++) {
      var x = shown[i];
      var info = x.info || {};
      var infoTxt = workerInfoShort(info);
      var infoJson = "";
      try { infoJson = JSON.stringify(info); } catch (e) { infoJson = String(info); }
      var cj = x.current_job;
      var cjHtml = (cj !== null && cj !== undefined && /^\d+$/.test(String(cj))) ?
        '<button class="btn small" type="button" data-job-open="' + esc(cj) + '">iş #' + esc(cj) + "</button>" :
        '<span class="muted">—</span>';
      wh += "<tr><td>" + (x.alive ? '<span style="color:var(--green)" title="canlı">&#9679;</span>' :
        '<span style="color:var(--dim)" title="bayat/durmuş">&#9675;</span>') + '</td><td class="mono">' +
        esc(x.worker_id) + "</td><td>" + esc(x.pid) + ' <span class="muted">/ ' + esc(x.host || "—") +
        "</span></td><td>" + workerBadge(x.status) + " " + workerBadgeRaw(x.status) + '</td><td title="' +
        esc(fmtTime(x.heartbeat_at)) + '">' + fmt(x.heartbeat_age_s, 0) + " sn önce</td><td>" + cjHtml +
        '</td><td class="ellip" title="' + esc(infoJson) + '">' + esc(infoTxt) + '</td><td class="num">' +
        esc(x.chunks_done) + '</td><td class="num">' + esc(x.jobs_done) + " / " + esc(x.jobs_failed) +
        "</td><td>" + fmtTime(x.started_at) + "</td></tr>";
    }
    setHtmlIfChanged($("workers-table"), wh + "</tbody></table>");

    var adminD = canDelete();
    var bh = '<table class="tbl"><thead><tr>' +
      (adminD ? '<th><input type="checkbox" data-bselall aria-label="Tüm partileri seç"></th>' : "") +
      '<th>Etiket / parti</th><th>oluşturma</th><th>kaynak</th><th class="num">senaryo</th>' +
      '<th>ilerleme</th><th class="num">tam başarı</th><th>durum</th><th>işlemler</th></tr></thead><tbody>';
    var ncol = adminD ? 9 : 8;
    if (!b.length) {
      bh += '<tr><td colspan="' + ncol + '" class="muted">Henüz parti yok — <b>Senaryo Listesi</b> sekmesinden üretin ya da CSV yükleyin.</td></tr>';
    }
    for (var j = 0; j < b.length; j++) {
      var it = b[j], c = it.counts || {};
      var sel = !!BATCH_SEL[it.batch_id];
      var st = batchState(c);
      var notes = it.notes ? '<br><span class="muted ellip" style="display:inline-block;max-width:260px" title="' +
        esc(it.notes) + '">not: ' + esc(it.notes) + "</span>" : "";
      var actions = '<button class="btn small" data-act="eval" data-id="' + esc(it.batch_id) +
        '" type="button">Değerlendir</button> <a class="btn small" href="' + esc(csvUrl(it.batch_id)) +
        '" title="Senaryo CSV indir">CSV</a>';
      if (canWrite()) {
        var nRetry = (c.failed || 0) + (c.canceled || 0);
        actions += ' <button class="btn small" data-act="retry" data-id="' + esc(it.batch_id) +
          '" type="button" title="' + (nRetry ? nf(nRetry, 0) + " hatalı/iptal işi yeniden dene" : "Yeniden denenecek iş yok") +
          '"' + (nRetry ? "" : " disabled") + ">&#8635; dene</button>";
        if ((c.pending || 0) > 0) {
          actions += ' <button class="btn small" data-act="cancel" data-id="' + esc(it.batch_id) +
            '" type="button" title="' + nf(c.pending, 0) + ' bekleyen işi iptal et">&#9209; iptal</button>';
        }
      }
      if (adminD) {
        actions += ' <button class="btn small danger" data-act="delete" data-id="' + esc(it.batch_id) +
          '" type="button" title="Partiyi sil">&#128465; sil</button>';
      }
      bh += '<tr data-batch="' + esc(it.batch_id) + '"' + (sel ? ' class="sel"' : "") + ">" +
        (adminD ? '<td><input type="checkbox" data-bsel="' + esc(it.batch_id) + '"' + (sel ? " checked" : "") +
          ' aria-label="Partiyi seç"></td>' : "") +
        "<td><b>" + esc(it.label || "(etiket yok)") + '</b><br><span class="mono muted">' +
        esc(it.batch_id) + " · " + esc(trOf("mode", it.mode || "")) + " · seed " +
        esc(it.seed === null || it.seed === undefined ? "—" : it.seed) + "</span>" + notes + "</td><td>" +
        fmtTime(it.created_at) + "</td><td>" + badgeSource(it.source) + '</td><td class="num">' +
        nf(c.total || 0, 0) + (c.reused ? ' <span class="muted">(' + nf(c.reused, 0) + " reuse)</span>" : "") +
        "</td><td>" + batchProgressHtml(it, q) + '</td><td class="num">' + pct(c.full_success_rate) +
        "</td><td>" + badgeBatchState(st) + "</td><td>" + actions + "</td></tr>";
    }
    setHtmlIfChanged($("batches-table"), bh + "</tbody></table>");
    renderBatchBulk();
    if ($("audit-table")) {
      var au = (STATE && STATE.audit) || [];
      setHtmlIfChanged($("audit-table"), auditTableHtml(au, false));
    }
    renderSystem();
  }
  function workerBadgeRaw(s) {
    return '<span class="muted">' + esc(s) + "</span>";
  }
  function kvRowHtml(k, valHtml) {
    return "<tr><td>" + esc(k) + "</td><td>" + valHtml + "</td></tr>";
  }
  function sysRow(k, v, copyVal) {
    var txt = (v === null || v === undefined || v === "") ? "—" : String(v);
    var valHtml = esc(txt);
    if (copyVal) {
      valHtml += ' <button class="btn small" type="button" data-copy="' + esc(copyVal) +
        '" title="Panoya kopyala" aria-label="' + esc(k) + ' değerini kopyala">&#10697;</button>';
    }
    return kvRowHtml(k, valHtml);
  }
  function renderSystem() {
    if (!$("system-body")) return;
    var srv = (STATE && STATE.server) || {}, q = (STATE && STATE.queue) || {};
    var st = STORAGE || null;
    var tls = null;
    if (srv.tls !== undefined) tls = srv.tls;
    else if (srv.tls_enabled !== undefined) tls = srv.tls_enabled;
    else if (srv.ssl_enabled !== undefined) tls = srv.ssl_enabled;
    else if (srv.ssl !== undefined) tls = srv.ssl;
    var tlsTxt = tls === null ? "— (sunucu bildirmiyor)" : (tls ? "açık (HTTPS)" : "kapalı (HTTP)");
    var qp = q.path || "";
    var defsRoot = (srv.defs_root !== undefined ? srv.defs_root : (META && META.defs_root)) || "";
    var rows = "";
    rows += sysRow("Kuyruk yolu", qp || "—", qp);
    rows += sysRow("runs_root", srv.runs_root || "—", srv.runs_root || "");
    rows += sysRow("defs_root", defsRoot || "—", defsRoot);
    rows += kvRowHtml("Kimlik doğrulama", esc(trEnum("auth", srv.auth_mode || (ME && ME.auth_mode))));
    rows += kvRowHtml("TLS", esc(tlsTxt));
    rows += kvRowHtml("Şema", esc(q.schema_version || (STATE && STATE.schema) || "—"));
    rows += kvRowHtml("Hız tahmini", esc(fmt(META && META.estimate_flights_per_second, 2)) + " uçuş/sn");
    if (st) {
      var filesTxt = isNum(st.telemetry_files) ? nf(st.telemetry_files, 0) + " dosya" : "—";
      var bytesTxt = isNum(st.telemetry_bytes) ? fmtBytes(st.telemetry_bytes) : "—";
      rows += kvRowHtml("Telemetri deposu", esc(filesTxt + " · " + bytesTxt));
      if (st.runs_root) rows += sysRow("Depolama kökü", st.runs_root, st.runs_root);
    } else if (STORAGE_ERR) {
      rows += kvRowHtml("Telemetri deposu", '<span class="muted">— (' + esc(STORAGE_ERR) + ")</span>");
    } else if (!ME) {
      rows += kvRowHtml("Telemetri deposu", '<span class="muted">—</span>');
    } else {
      rows += kvRowHtml("Telemetri deposu", '<span class="muted">yükleniyor…</span>');
    }
    setHtmlIfChanged($("system-body"), '<table class="kv">' + rows + "</table>");
    if ($("prune-row")) $("prune-row").hidden = !canAdmin();
  }
  async function loadStorage(force) {
    if (!ME) { STORAGE = null; STORAGE_ERR = null; renderSystem(); return; }
    var now = Date.now();
    if (!force && STORAGE_AT && (now - STORAGE_AT) < 8000) return;
    STORAGE_AT = now;
    var seq = ++STORAGE_SEQ;
    try {
      var res = await api("/api/storage");
      if (seq !== STORAGE_SEQ) return;
      STORAGE = res || {};
      STORAGE_ERR = null;
    } catch (err) {
      if (seq !== STORAGE_SEQ) return;
      STORAGE = null;
      STORAGE_ERR = err.status === 404 ? "uç yok" : err.message;
    }
    renderSystem();
  }
  function pruneCount(v) {
    if (Array.isArray(v)) return v.length;
    return isNum(v) ? v : null;
  }
  function pruneSummary(res) {
    if (!res || typeof res !== "object") return "tamam";
    var cand = pruneCount(res.candidates !== undefined ? res.candidates : res.candidate_files);
    var delRaw = res.deleted !== undefined ? res.deleted : (res.removed !== undefined ? res.removed : res.deleted_files);
    var del = pruneCount(delRaw);
    var freed = isNum(res.freed_bytes) ? fmtBytes(res.freed_bytes) : null;
    var parts = [];
    if (cand !== null) parts.push("aday " + nf(cand, 0));
    if (del !== null) parts.push("silinen " + nf(del, 0));
    if (freed !== null) parts.push("boşalan " + freed);
    if (res.dry_run === true) parts.push("(dry-run)");
    if (!parts.length) {
      try { return JSON.stringify(res).slice(0, 200); } catch (e) { return "tamam"; }
    }
    return parts.join(" · ");
  }
  async function refreshState(opts) {
    if (!ME) return;
    var seq = ++STATE_SEQ;
    try {
      var st = await api("/api/state");
      if (seq !== STATE_SEQ) return;
      STATE = st;
      renderHeader();
      renderDashboard();
      fillBatchSelect();
      if (ACTIVE_TAB === "dash") loadStorage(false);
    } catch (err) {
      if (seq !== STATE_SEQ) return;
      toastOnce("state-" + err.status, "Durum alınamadı: " + err.message, true);
    }
  }
  async function refreshAfterJobChange() {
    if (EVAL_BATCH) loadEval(EVAL_BATCH, true, true);
    if (ACTIVE_TAB === "queue") loadQueue({ silent: true });
    refreshState({ silent: true });
  }
  async function openBatchInEval(id, opts) {
    if (!id) return;
    var keep = !!(opts && opts.keepDetail);
    var changed = EVAL_BATCH !== id || !EVAL_DATA;
    EVAL_BATCH = id;
    var sel = $("e-batch");
    if (sel) {
      var exists = false;
      for (var i = 0; i < sel.options.length; i++) if (sel.options[i].value === id) exists = true;
      if (exists) sel.value = id;
    }
    if (changed) {
      if (!keep) closeDetail(true);
      EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
      EVAL_QUICK = null; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
      EVAL_PAGE.offset = 0; EVAL_PAGE_BATCH = null;
      resetEvalRows();
      renderQuickChip();
      renderEval(false);
    }
    switchTab("eval", { noLoad: true });
    await loadEval(id, keep);
  }
  async function deleteBatchById(id, quiet) {
    try {
      await api("/api/batches/" + encodeURIComponent(id) + "/delete", {});
      if (!quiet) toast("Parti silindi: " + id);
      delete BATCH_SEL[id];
      if (EVAL_BATCH === id) {
        clearEvalSelection();
        EVAL_BATCH = null;
        renderEval(false);
      }
      if (quiet) return true;
      await refreshState({ silent: true });
      if (ACTIVE_TAB === "eval") {
        if (EVAL_BATCH) await loadEval(EVAL_BATCH, true); else renderEval(false);
      }
      if (ACTIVE_TAB === "queue") loadQueue({ silent: true });
      return true;
    } catch (err) {
      toast("Parti silinemedi: " + err.message, true);
      return false;
    }
  }
  function selectedBatchIds() {
    var b = (STATE && STATE.batches) || [];
    var out = [];
    for (var i = 0; i < b.length; i++) if (BATCH_SEL[b[i].batch_id]) out.push(b[i].batch_id);
    return out;
  }
  function renderBatchBulk() {
    var bar = $("batch-bulk");
    if (!bar) return;
    var ids = selectedBatchIds();
    bar.hidden = !(ids.length > 0 && canWrite() && canDelete());
    if ($("batch-bulk-info")) $("batch-bulk-info").textContent = nf(ids.length, 0) + " parti seçildi";
    var host = $("batches-table");
    if (!host) return;
    var boxes = host.querySelectorAll("input[data-bsel]");
    var checked = 0;
    for (var i = 0; i < boxes.length; i++) if (boxes[i].checked) checked++;
    var all = host.querySelector("input[data-bselall]");
    if (all) {
      all.checked = boxes.length > 0 && checked === boxes.length;
      all.indeterminate = checked > 0 && checked < boxes.length;
    }
  }
  $("batches-table").addEventListener("click", async function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-act]") : null;
    if (!btn) return;
    var act = btn.getAttribute("data-act"), id = btn.getAttribute("data-id");
    if (act === "eval") { await openBatchInEval(id, { keepDetail: false }); return; }
    var it = findBatch(id);
    if (!it) {
      toast("Parti bulunamadı (liste eski olabilir) — yenileniyor", true);
      refreshState({ silent: true });
      return;
    }
    var c = it.counts || {};
    var label = it.label || "(etiket yok)";
    if (act === "retry") {
      var n = (c.failed || 0) + (c.canceled || 0);
      if (!n) { toast("Bu partide yeniden denenecek hatalı/iptal iş yok", true); return; }
      busyRun(btn, "batch-retry-" + id, async function () {
        var ok = await uiConfirm('"' + label + '" partisindeki ' + nf(n, 0) +
          " hatalı/iptal iş yeniden kuyruğa alınsın mı?", { title: "Yeniden dene", okText: "Yeniden dene" });
        if (!ok) return;
        try {
          var r = await api("/api/batches/" + encodeURIComponent(id) + "/retry-failed", { status: "both" });
          toast(nf(r && isNum(r.retried) ? r.retried : 0, 0) + " iş yeniden kuyruğa alındı");
          refreshAfterJobChange();
        } catch (err) { toast(err.message, true); }
      });
    } else if (act === "cancel") {
      var np = c.pending || 0;
      if (!np) { toast("Bu partide bekleyen iş yok", true); return; }
      busyRun(btn, "batch-cancel-" + id, async function () {
        var ok = await uiConfirm('"' + label + '" partisinin ' + nf(np, 0) +
          " bekleyen işi iptal edilsin mi?", { title: "Bekleyenleri iptal et", okText: "İptal et", danger: true });
        if (!ok) return;
        try {
          var r2 = await api("/api/batches/" + encodeURIComponent(id) + "/cancel", {});
          toast(nf(r2 && isNum(r2.canceled) ? r2.canceled : 0, 0) + " bekleyen iş iptal edildi");
          refreshAfterJobChange();
        } catch (err) { toast(err.message, true); }
      });
    } else if (act === "delete") {
      busyRun(btn, "batch-del-" + id, async function () {
        var ok = await uiConfirm('"' + label + '" partisi ve tüm işleri silinsin mi?\n' + id + " · " +
          nf(c.total || 0, 0) + " iş kalıcı olarak silinecek. Bu işlem geri alınamaz.",
          { title: "Partiyi sil", okText: "Sil", danger: true });
        if (!ok) return;
        await deleteBatchById(id);
      });
    }
  });
  $("batches-table").addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    if (t.hasAttribute("data-bselall")) {
      var boxes = $("batches-table").querySelectorAll("input[data-bsel]");
      for (var i = 0; i < boxes.length; i++) {
        boxes[i].checked = t.checked;
        BATCH_SEL[boxes[i].getAttribute("data-bsel")] = t.checked;
      }
      renderBatchBulk();
      return;
    }
    if (t.hasAttribute("data-bsel")) {
      var id = t.getAttribute("data-bsel");
      if (t.checked) BATCH_SEL[id] = true; else delete BATCH_SEL[id];
      renderBatchBulk();
    }
  });
  $("batch-bulk-clear").addEventListener("click", function () {
    BATCH_SEL = {};
    var boxes = $("batches-table").querySelectorAll("input[data-bsel]");
    for (var i = 0; i < boxes.length; i++) boxes[i].checked = false;
    renderBatchBulk();
  });
  $("batch-bulk-del").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "batch-bulk-del", async function () {
      var ids = selectedBatchIds();
      if (!ids.length) return;
      var total = 0;
      for (var i = 0; i < ids.length; i++) {
        var it = findBatch(ids[i]);
        if (it && it.counts) total += it.counts.total || 0;
      }
      var ok = await uiConfirm(ids.length + " parti ve toplam " + nf(total, 0) +
        " iş kalıcı olarak silinsin mi?\n" + ids.slice(0, 12).join(", ") +
        (ids.length > 12 ? " …" : "") + "\nBu işlem geri alınamaz.",
        { title: "Seçilen partileri sil", okText: "Sil", danger: true });
      if (!ok) return;
      var okN = 0, failN = 0;
      for (var k = 0; k < ids.length; k++) {
        var res = await deleteBatchById(ids[k], true);
        if (res) okN++; else failN++;
      }
      BATCH_SEL = {};
      toast(okN + " parti silindi" + (failN ? ", " + failN + " başarısız" : ""), failN > 0);
      await refreshState({ silent: true });
      if (ACTIVE_TAB === "eval") {
        if (EVAL_BATCH) await loadEval(EVAL_BATCH, true); else renderEval(false);
      }
      if (ACTIVE_TAB === "queue") loadQueue({ silent: true });
    });
  });
  $("workers-table").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-job-open]") : null;
    if (b) selectJob(Number(b.getAttribute("data-job-open")));
  });
  if ($("w-alive")) $("w-alive").addEventListener("change", function () { if (STATE) renderDashboard(); });
  $("btn-refresh").addEventListener("click", function (ev) {
    busyRun(ev.currentTarget, "btn-refresh", async function () {
      await refreshState();
      if (ACTIVE_TAB === "eval" && EVAL_BATCH) await loadEval(EVAL_BATCH, true);
      if (ACTIVE_TAB === "queue") await loadQueue();
      if (ACTIVE_TAB === "dash") await loadStorage(true);
      toast("Yenilendi");
    });
  });
  $("btn-copy-cmd").addEventListener("click", function () {
    copyText($("help-worker-cmd").textContent, "Motor komutu kopyalandı");
  });
  $("system-body").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-copy]") : null;
    if (b) copyText(b.getAttribute("data-copy"), "Kopyalandı");
  });
  $("btn-prune").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "prune", async function () {
      var raw = String($("prune-days").value || "").trim().replace(",", ".");
      var days = Number(raw);
      if (raw === "" || !isFinite(days) || days < 0) {
        toast("Budama gün sayısı 0 veya daha büyük sonlu bir sayı olmalı", true);
        return;
      }
      var dry = $("prune-dry").checked;
      var ok = await uiConfirm(
        (dry ? "Budama simülasyonu (dry-run) çalıştırılsın mı?\n" :
          "Telemetri dosyaları kalıcı olarak silinsin mi?\n") +
        nf(days, 0) + " günden eski telemetri dosyaları" +
        (dry ? " listelenecek (silinmeyecek)." : " SİLİNECEK. Bu işlem geri alınamaz."),
        { title: "Telemetri budama", danger: !dry, okText: dry ? "Listele" : "Sil" });
      if (!ok) return;
      try {
        var res = await api("/api/telemetry/prune", { older_than_days: days, dry_run: dry });
        var txt = pruneSummary(res);
        if ($("prune-info")) $("prune-info").textContent = txt;
        toast((dry ? "Dry-run: " : "Budama: ") + txt);
        await loadStorage(true);
        await refreshState({ silent: true });
      } catch (err) { toast("Budama başarısız: " + err.message, true); }
    });
  });

  /* --------------------------------------------------------- denetim çekmecesi (F06) */
  function fillAuditActions(entries) {
    var dl = $("audit-actions");
    if (!dl) return;
    var seen = {}, html = "";
    for (var i = 0; i < entries.length; i++) {
      var a = entries[i] && entries[i].action;
      if (a && !seen[a]) { seen[a] = true; html += '<option value="' + esc(a) + '"></option>'; }
    }
    dl.innerHTML = html;
  }
  function openAuditDrawer() {
    var d = $("audit-drawer");
    if (!d) return;
    d.hidden = false;
    try { d.focus(); } catch (e) { /* yok */ }
    loadAudit();
  }
  function closeAuditDrawer() {
    var d = $("audit-drawer");
    if (d) d.hidden = true;
  }
  async function loadAudit() {
    var seq = ++AUDIT_SEQ;
    var params = ["limit=" + encodeURIComponent($("audit-limit").value || "250")];
    var act = ($("audit-action").value || "").trim();
    var actor = ($("audit-actor").value || "").trim();
    if (act) params.push("action=" + encodeURIComponent(act));
    if (actor) params.push("actor=" + encodeURIComponent(actor));
    if ($("audit-info")) $("audit-info").textContent = "yükleniyor…";
    try {
      var res = await api("/api/audit?" + params.join("&"));
      if (seq !== AUDIT_SEQ) return;
      var entries = (res && res.entries) || [];
      setHtmlIfChanged($("audit-full"), auditTableHtml(entries, true));
      if ($("audit-info")) {
        $("audit-info").textContent = nf(entries.length, 0) + " kayıt" +
          (act ? " · eylem=" + act : "") + (actor ? " · aktör=" + actor : "");
      }
      fillAuditActions(entries);
    } catch (err) {
      if (seq !== AUDIT_SEQ) return;
      if ($("audit-info")) $("audit-info").textContent = "alınamadı";
      setHtmlIfChanged($("audit-full"),
        '<div class="errlist">Denetim kaydı alınamadı: ' + esc(err.message) + "</div>");
    }
  }
  function handleAuditLinkClick(ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-audit-batch],button[data-audit-job]") : null;
    if (!b) return false;
    if (b.hasAttribute("data-audit-batch")) {
      closeAuditDrawer();
      openBatchInEval(b.getAttribute("data-audit-batch"), { keepDetail: false });
    } else {
      closeAuditDrawer();
      selectJob(Number(b.getAttribute("data-audit-job")));
    }
    return true;
  }
  $("audit-table").addEventListener("click", handleAuditLinkClick);
  $("audit-full").addEventListener("click", handleAuditLinkClick);
  $("audit-all").addEventListener("click", openAuditDrawer);
  $("audit-close").addEventListener("click", closeAuditDrawer);
  $("audit-load").addEventListener("click", function (ev) {
    busyRun(ev.currentTarget, "audit-load", loadAudit);
  });
  ["audit-action", "audit-actor", "audit-limit"].forEach(function (id) {
    var el = $(id);
    if (!el) return;
    el.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); loadAudit(); }
    });
    if (id === "audit-limit") el.addEventListener("change", loadAudit);
  });

  /* ============================================================ SENARYO LİSTESİ */
  var WEIGHT_GROUPS = [
    { key: "speeds_kt", label: "Rüzgâr hızı (kt)", ax: "ax-speeds", kind: "num" },
    { key: "directions_deg", label: "Rüzgâr yönü (°)", ax: "ax-dirs", kind: "num" },
    { key: "mass_fractions", label: "Kütle kesirleri", ax: "ax-mass", kind: "num" },
    { key: "cg_offsets_m", label: "CG ofsetleri (m)", ax: "ax-cg", kind: "num" },
    { key: "failure_types", label: "Arıza türleri", ax: "ax-failures", kind: "chk" },
    { key: "severities", label: "Arıza şiddetleri", ax: "ax-sev", kind: "num" },
    { key: "onset_phases", label: "Başlangıç fazları", ax: "ax-phases", kind: "str" }
  ];
  function numTokenToNumber(tok) {
    var t = String(tok).trim();
    if (t.charAt(t.length - 1) === ",") t = t.slice(0, -1);
    if (t === "") return null;
    var s = t.indexOf(",") >= 0 ? t.replace(/,/g, ".") : t;
    if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(s)) {
      throw new Error("sayı değil — '" + String(tok).trim() + "'");
    }
    var n = Number(s);
    if (!isFinite(n)) throw new Error("sonlu sayı değil — '" + String(tok).trim() + "'");
    return n;
  }
  function parseNumList(text, label) {
    var raw = String(text === null || text === undefined ? "" : text).trim();
    if (raw === "") throw new Error(label + ": liste boş");
    var tokens = [], i;
    if (raw.indexOf(";") >= 0) {
      var semi = raw.split(";");
      for (i = 0; i < semi.length; i++) if (semi[i].trim() !== "") tokens.push(semi[i].trim());
    } else if (/\s/.test(raw)) {
      var ws = raw.split(/\s+/);
      for (i = 0; i < ws.length; i++) if (ws[i].trim() !== "") tokens.push(ws[i].trim());
    } else {
      var parts = raw.split(",");
      for (i = 0; i < parts.length; i++) if (parts[i].trim() !== "") tokens.push(parts[i].trim());
    }
    if (!tokens.length) throw new Error(label + ": liste boş");
    var out = [];
    for (i = 0; i < tokens.length; i++) {
      var n;
      try { n = numTokenToNumber(tokens[i]); } catch (e) { throw new Error(label + ": " + e.message); }
      if (n !== null) out.push(n);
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
  function ambiguousComma(text) {
    var raw = String(text || "").trim();
    if (!raw || raw.indexOf(";") >= 0 || /\s/.test(raw) || raw.indexOf(".") >= 0) return false;
    return /^[+-]?0,\d{1,3}$/.test(raw);
  }
  function renderAxisNote() {
    var el = $("ax-note");
    if (!el) return;
    var flds = [["ax-speeds", "Rüzgâr hızı"], ["ax-dirs", "Rüzgâr yönü"],
      ["ax-mass", "Kütle kesirleri"], ["ax-cg", "CG ofsetleri"], ["ax-sev", "Şiddetler"]];
    var warns = [];
    for (var i = 0; i < flds.length; i++) {
      var v = $(flds[i][0]) ? $(flds[i][0]).value : "";
      if (ambiguousComma(v)) {
        warns.push(flds[i][1] + ': "' + v.trim() + '" virgülle iki ayrı değer (0 ve N) sayılır; ondalık için 0.5 ya da 0,5; yazın');
      }
    }
    var phases = (META && META.onset_phases) || [];
    var phTxt = "";
    for (var p = 0; p < phases.length; p++) {
      phTxt += (p ? ", " : "") + phases[p] + " (" + trOf("phase", phases[p]) + ")";
    }
    var base = "Liste ayırıcı virgüldür; ondalık virgül için ; ya da boşluk ayırıcı kullanın: 0,5; 1,0. " +
      "Geçerli fazlar: " + esc(phTxt || "—") + ".";
    el.innerHTML = base + (warns.length ? '<br><span class="errlist">&#9888; ' + esc(warns.join(" · ")) + "</span>" : "");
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
    var spRaw = $("b-opt-speedup") ? String($("b-opt-speedup").value === null ? "" : $("b-opt-speedup").value).trim().replace(",", ".") : "1";
    var sp = Number(spRaw === "" ? "1" : spRaw);
    if (!isFinite(sp) || sp <= 0) throw new Error("cruise_speedup 0'dan büyük sonlu bir sayı olmalı");
    return {
      def_key: (sel && sel.value) || "__default__",
      options_override: {
        use_twin_commands: $("b-opt-twins").checked,
        cruise_speedup: sp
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
  function optionExists(sel, val) {
    if (!sel) return false;
    for (var i = 0; i < sel.options.length; i++) if (sel.options[i].value === val) return true;
    return false;
  }
  function renderDefPresets() {
    var sel = $("b-def-key");
    if (!sel) return;
    var presets = (META && META.def_presets) || [];
    var keep = sel.value;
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
    if (sel.getAttribute("data-opts") !== html) {
      sel.innerHTML = html;
      sel.setAttribute("data-opts", html);
      if (keep && optionExists(sel, keep)) {
        sel.value = keep;
      } else {
        var want = "__default__", hasDefault = false;
        for (var j = 0; j < presets.length; j++) {
          if (presets[j] && presets[j].def_key === "__default__") hasDefault = true;
        }
        if (!hasDefault && presets.length) want = presets[0].def_key;
        sel.value = want;
      }
      applyDefOptions(defPresetByKey(sel.value));
    } else if (keep && optionExists(sel, keep)) {
      sel.value = keep;
    }
    sel.title = (META && META.defs_root) ? ("Tanım paketleri kökü: " + META.defs_root) : "";
    renderDefInfo();
  }
  function setAxesInputs(a) {
    if (!a) return;
    $("ax-speeds").value = (a.speeds_kt || []).join(",");
    $("ax-dirs").value = (a.directions_deg || []).join(",");
    $("ax-mass").value = (a.mass_fractions || []).join(",");
    $("ax-cg").value = (a.cg_offsets_m || []).join(",");
    $("ax-sev").value = (a.severities || []).join(",");
    $("ax-phases").value = a.onset_phases ? a.onset_phases.join(",") : "";
    var boxes = document.querySelectorAll("#ax-failures input[type=checkbox]");
    var types = a.failure_types || [];
    for (var b = 0; b < boxes.length; b++) boxes[b].checked = types.indexOf(boxes[b].value) >= 0;
    updateEstimateLocal();
  }
  function weightGroupValues() {
    var out = [];
    for (var g = 0; g < WEIGHT_GROUPS.length; g++) {
      var grp = WEIGHT_GROUPS[g];
      var vals = [];
      try {
        if (grp.kind === "num") vals = parseNumList($(grp.ax).value, grp.label);
        else if (grp.kind === "chk") vals = checkedFailures();
        else vals = parseStrList($(grp.ax).value);
      } catch (e) { vals = []; }
      if (!vals.length) continue;
      out.push({ key: grp.key, label: grp.label, kind: grp.kind, values: vals });
    }
    return out;
  }
  function renderWeights() {
    var wrap = $("b-weights-wrap"), host = $("b-weights");
    if (!wrap || !host) return;
    var mode = $("b-mode") ? $("b-mode").value : "factorial";
    if (mode !== "weighted") { wrap.hidden = true; WEIGHTS_SIG = ""; return; }
    wrap.hidden = false;
    var groups = weightGroupValues();
    var sigParts = [];
    for (var i = 0; i < groups.length; i++) {
      var vv = [];
      for (var v = 0; v < groups[i].values.length; v++) vv.push(String(groups[i].values[v]));
      sigParts.push(groups[i].key + ":" + vv.join("|"));
    }
    var sig = sigParts.join(";");
    if (sig === WEIGHTS_SIG) return;
    WEIGHTS_SIG = sig;
    var html = "";
    for (var g = 0; g < groups.length; g++) {
      var grp = groups[g];
      html += '<div class="wg"><h4>' + esc(grp.label) + "</h4>";
      for (var k = 0; k < grp.values.length; k++) {
        var rawVal = String(grp.values[k]);
        var disp = grp.kind === "num" ? rawVal :
          (grp.kind === "chk" ? trOf("failure", rawVal) : trOf("phase", rawVal));
        var ck = grp.key + "#" + k + "=" + rawVal;
        var old = WEIGHTS_CACHE[ck] || "";
        html += '<label class="wrow"><span title="' + esc(rawVal) + '">' + esc(disp) + "</span>" +
          '<input type="number" min="0" step="any" data-wkey="' + esc(grp.key) + '" data-widx="' + k +
          '" data-wcache="' + esc(ck) + '" value="' + esc(old) +
          '" placeholder="eşit" title="Ağırlık (≥ 0); boş = eşit ağırlık"></label>';
      }
      html += "</div>";
    }
    if (!html) html = '<div class="muted">Ağırlık için geçerli eksen değeri yok (önce eksenleri düzeltin).</div>';
    host.innerHTML = html;
  }
  function collectWeights() {
    var host = $("b-weights");
    if (!host) return null;
    var inputs = host.querySelectorAll("input[data-wkey]");
    if (!inputs.length) return null;
    var groups = {}, order = [], any = false;
    for (var i = 0; i < inputs.length; i++) {
      var inp = inputs[i], key = inp.getAttribute("data-wkey");
      if (!groups[key]) { groups[key] = []; order.push(key); }
      var raw = String(inp.value === null ? "" : inp.value).trim().replace(",", ".");
      if (raw === "") { groups[key].push(null); continue; }
      var n = Number(raw);
      if (!isFinite(n) || n < 0) throw new Error("Ağırlık tablosu: geçersiz ağırlık '" + inp.value + "'");
      groups[key].push(n);
      any = true;
    }
    if (!any) return null;
    var out = {};
    for (var k = 0; k < order.length; k++) {
      var arr = groups[order[k]];
      var filled = 0;
      for (var j = 0; j < arr.length; j++) if (arr[j] !== null) filled++;
      if (filled === 0) continue; /* tamamen boş eksen → eşit ağırlık */
      if (filled < arr.length) {
        throw new Error("Ağırlık tablosu: bir eksenin tüm alanları dolu ya da tümü boş olmalı");
      }
      var sum = 0;
      for (var m = 0; m < arr.length; m++) sum += arr[m];
      if (!(sum > 0)) throw new Error("Ağırlık tablosu: ağırlık toplamı 0'dan büyük olmalı");
      out[order[k]] = arr;
    }
    return out;
  }
  function collectBuilder() {
    var mode = $("b-mode").value;
    var defc = defChoice();
    var payload = {
      label: $("b-label").value.trim(),
      notes: $("b-notes") ? $("b-notes").value.trim() : "",
      mode: mode,
      seed: Math.trunc(Number($("b-seed").value) || 0),
      axes: collectAxes(),
      weights: mode === "weighted" ? collectWeights() : null,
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
    renderWeights();
    renderAxisNote();
    if (!out) return;
    try {
      var payload = collectBuilder();
      var est = estimateLocal(payload);
      var total = est.total;
      var rate = (META && isNum(META.estimate_flights_per_second) && META.estimate_flights_per_second > 0) ?
        META.estimate_flights_per_second : 0.44;
      var maxRows = (META && isNum(META.max_factorial_rows)) ? META.max_factorial_rows : 1500;
      var s = "Kombinasyon: <b>" + nf(total, 0) + "</b>";
      if (!est.weighted) {
        var b = est.breakdown;
        s += " (hız " + b.speeds + " × yön " + b.directions + " × kütle " + b.mass + " × CG " + b.cg +
          " · arıza-çeşidi " + b.failure_variants + " · şiddet " + b.severities + " · faz " +
          (b.onset_phases || "otomatik") + ")";
      }
      s += " · canlı tahmini süre ≈ <b>" + dur(total / rate) + "</b> (" + nf(rate, 2) + " uçuş/sn";
      if (STATE && STATE.queue && isNum(STATE.queue.workers_alive)) s += "; canlı engine " + STATE.queue.workers_alive;
      s += ")";
      if (total > maxRows) {
        s += '<br><span class="errlist">&#9888; Güvenlik sınırı ' + nf(maxRows, 0) +
          " satırı aşıyor — sunucu bu listeyi reddeder; eksenleri daraltın.</span>";
      }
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
  $("b-weights").addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    var ck = t.getAttribute("data-wcache");
    if (ck) WEIGHTS_CACHE[ck] = t.value;
    updateEstimateLocal();
  });
  $("b-def-key").addEventListener("change", function () {
    applyDefOptions(defPresetByKey($("b-def-key").value));
    renderDefInfo();
  });
  function renderBuilderMeta() {
    var fh = "";
    for (var i = 0; i < META.failure_types.length; i++) {
      var f = META.failure_types[i];
      var lbl = trOf("failure", f);
      fh += '<label title="' + esc(f) + '"><input type="checkbox" value="' + esc(f) + '"' +
        (f === "none" || f === "engine" || f === "flap_gear" || f === "cg_shift" || f === "sensor_noise" ? " checked" : "") +
        "> " + esc(lbl) + (lbl !== f ? ' <span class="muted mono">' + esc(f) + "</span>" : "") + "</label>";
    }
    if (!$("ax-failures").children.length) $("ax-failures").innerHTML = fh;
    var presets = META.presets || [];
    var ph = "";
    for (var j = 0; j < presets.length; j++) {
      ph += '<button class="btn small" type="button" data-preset="' + j + '">' + esc(presets[j].label) + "</button>";
    }
    if (!$("b-presets").children.length) $("b-presets").innerHTML = '<span class="lbl">Hazır seçimler:</span>' + ph;
    var dl = $("phase-list");
    if (dl) {
      var dh = "", phases = META.onset_phases || [];
      for (var p = 0; p < phases.length; p++) {
        dh += '<option value="' + esc(phases[p]) + '">' + esc(trOf("phase", phases[p])) + "</option>";
      }
      dl.innerHTML = dh;
    }
    $("csv-cols").textContent = (META.csv_columns || []).join(",");
    if (!DEFAULTS_LOADED) {
      setAxesInputs(META.axes_default);
      DEFAULTS_LOADED = true;
    }
    updateEstimateLocal();
  }
  $("b-presets").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-preset]") : null;
    if (!btn) return;
    var preset = META.presets[Number(btn.getAttribute("data-preset"))];
    if (!preset) return;
    setAxesInputs(preset.axes);
    if (preset.mode) $("b-mode").value = preset.mode;
    if (!$("b-label").value.trim()) $("b-label").value = preset.label;
    updateEstimateLocal();
  });
  $("b-estimate").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "b-estimate", async function () {
      try {
        var payload = collectBuilder();
        var res = await api("/api/batches/estimate",
          { mode: payload.mode, count: payload.mode === "weighted" ? payload.count : null, axes: payload.axes });
        var e = res.estimate, b = e.breakdown || {};
        $("b-estimate-out").innerHTML = "Sunucu hesabı: kombinasyon <b>" + nf(e.total, 0) +
          "</b> · tahmini süre ≈ <b>" + dur(res.estimated_seconds) + "</b> · güvenlik sınırı " +
          nf(res.max_rows, 0) + " satır" + (e.mode === "factorial" ?
            " · kırılım hız " + b.speeds + " × yön " + b.directions + " × kütle " + b.mass + " × CG " + b.cg +
            " · arıza-çeşidi " + b.failure_variants + " · şiddet " + b.severities + " · faz " +
            (b.onset_phases || "otomatik") : "");
        if (e.total > res.max_rows) {
          $("b-estimate-out").innerHTML += ' <span class="errlist">— sınır aşılıyor!</span>';
        }
      } catch (err) {
        $("b-estimate-out").textContent = err.message;
        toast(err.message, true);
      }
    });
  });
  $("b-export").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "b-export", async function () {
      try {
        var payload = collectBuilder();
        payload.notes = "";
        await downloadPost("/api/csv/export", payload, "senaryolar_seed" + payload.seed + ".csv");
        toast("CSV indirildi");
      } catch (err) { toast("CSV indirilemedi: " + err.message, true); }
    });
  });
  $("b-generate").addEventListener("click", function (ev) {
    var btn = ev.currentTarget, out = $("b-result");
    busyRun(btn, "b-generate", async function () {
      try {
        var payload = collectBuilder();
        var chosen = defPresetByKey(payload.def_key);
        var defLabel = chosen ? (esc(chosen.label || chosen.def_key) + ' <span class="mono">' + esc(chosen.def_key) + "</span>") :
          '<span class="mono">' + esc(payload.def_key) + "</span>";
        out.innerHTML = "Üretiliyor…";
        var res = await api("/api/batches/generate", payload);
        var extra = "";
        if (!payload.enqueue) {
          extra = " · kuyruğa eklenmedi (parti hazır/iptal durumunda; Değerlendirme sekmesinden &#8635; ile başlatılabilir)";
        }
        out.innerHTML = 'Parti oluşturuldu: <b class="mono">' + esc(res.batch_id) + "</b> · " +
          nf(res.count, 0) + " senaryo · " + (res.enqueued ? ("kuyruğa eklendi: " + nf(res.pending, 0) + " bekleyen") :
            "kuyruğa eklenmedi") + " · reuse " + nf(res.reused || 0, 0) + " · tanım <b>" + defLabel +
          '</b> · tanım özeti <span class="mono">' + esc(shortHash(res.def_hash)) + "</span>" + extra +
          '<br><button class="btn small" type="button" data-go-eval="' + esc(res.batch_id) +
          '">Değerlendirmeye git &rarr;</button>';
        toast("Parti " + res.batch_id + " oluşturuldu (" + res.count + " senaryo)");
        refreshState({ silent: true });
      } catch (err) {
        out.innerHTML = '<span class="errlist">Hata: ' + esc(err.message) + "</span>";
        toast(err.message, true);
      }
    });
  });
  $("b-result").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-go-eval]") : null;
    if (b) openBatchInEval(b.getAttribute("data-go-eval"), { keepDetail: false });
  });

  /* --------------------------------------------------------- CSV yükleme (F11) */
  function parseCsvLite(text) {
    var rows = [], row = [], cur = "", inQ = false;
    var s = String(text || "").replace(/^\ufeff/, "");
    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i);
      if (inQ) {
        if (ch === '"') {
          if (s.charAt(i + 1) === '"') { cur += '"'; i++; } else { inQ = false; }
        } else { cur += ch; }
      } else if (ch === '"') { inQ = true; }
      else if (ch === ",") { row.push(cur); cur = ""; }
      else if (ch === "\r") {
        if (s.charAt(i + 1) === "\n") i++;
        row.push(cur); cur = ""; rows.push(row); row = [];
      } else if (ch === "\n") { row.push(cur); cur = ""; rows.push(row); row = []; }
      else { cur += ch; }
    }
    if (cur !== "" || row.length) { row.push(cur); rows.push(row); }
    return rows;
  }
  async function previewCsvFile() {
    var fileEl = $("u-file"), info = $("u-preview-info"), host = $("u-preview");
    if (!info || !host) return;
    if (!fileEl || !fileEl.files || !fileEl.files.length) { info.textContent = ""; host.innerHTML = ""; return; }
    try {
      var text = await fileEl.files[0].text();
      var rows = parseCsvLite(text);
      var clean = [];
      for (var i = 0; i < rows.length; i++) {
        var has = false;
        for (var j = 0; j < rows[i].length; j++) if (String(rows[i][j]).trim() !== "") { has = true; break; }
        if (has) clean.push(rows[i]);
      }
      if (!clean.length) { info.textContent = "Dosya boş görünüyor."; host.innerHTML = ""; return; }
      var header = clean[0], dataRows = clean.slice(1);
      var ncol = header.length;
      var html = '<table class="tbl"><thead><tr><th class="num">#</th>';
      for (var c = 0; c < ncol; c++) html += "<th>" + esc(String(header[c]).trim()) + "</th>";
      html += "</tr></thead><tbody>";
      var max = Math.min(20, dataRows.length);
      for (var r = 0; r < max; r++) {
        html += '<tr><td class="num muted">' + (r + 1) + "</td>";
        for (var k = 0; k < ncol; k++) {
          var cell = dataRows[r][k] === undefined ? "" : String(dataRows[r][k]);
          html += '<td class="ellip" style="max-width:140px" title="' + esc(cell) + '">' + esc(cell) + "</td>";
        }
        html += "</tr>";
      }
      html += "</tbody></table>";
      host.innerHTML = html;
      info.textContent = nf(dataRows.length, 0) + " veri satırı · " + ncol + " kolon" +
        (dataRows.length > max ? " · ilk " + max + " satır önizleniyor" : " (tümü önizlemede)");
    } catch (err) {
      info.textContent = "";
      host.innerHTML = '<div class="errlist">Önizleme yapılamadı: ' + esc(err.message) + "</div>";
    }
  }
  function renderImportErrors(errors, truncated, total) {
    var list = errors || [];
    if (!list.length) return "";
    var html = '<div class="errlist" style="margin-top:6px">Hatalı satırlar' +
      (total ? " (" + nf(total, 0) + " toplam)" : "") + ":<br>";
    var lim = Math.min(30, list.length);
    for (var i = 0; i < lim; i++) {
      var e = list[i] || {};
      var errs = Array.isArray(e.errors) ? e.errors.join("; ") : String(e.errors || e.error || "");
      html += "satır " + esc(e.row) + " (" + esc(e.scenario_id || "-") + "): " + esc(errs) + "<br>";
    }
    var rest = (isNum(truncated) && truncated > 0) ? truncated : Math.max(0, list.length - lim);
    if (rest > 0) html += "… ve " + nf(rest, 0) + " satır daha (tam liste için hata raporu CSV'sini indirin)";
    html += "</div>";
    return html;
  }
  function storeImportErrors(errors) {
    LAST_IMPORT_ERRORS = Array.isArray(errors) ? errors : [];
    if ($("u-err-csv")) $("u-err-csv").hidden = LAST_IMPORT_ERRORS.length === 0;
  }
  $("u-file").addEventListener("change", function () { previewCsvFile(); });
  $("u-template").addEventListener("click", function () {
    var cols = (META && META.csv_columns) || [];
    if (!cols.length) { toast("Kolon listesi henüz yüklenmedi (/api/defaults)", true); return; }
    downloadText("senaryo_sablonu.csv", "\ufeff" + cols.join(",") + "\r\n");
    toast("Boş CSV şablonu indirildi (" + cols.length + " kolon)");
  });
  $("u-submit").addEventListener("click", function (ev) {
    var btn = ev.currentTarget, out = $("u-result"), fileEl = $("u-file");
    if (!fileEl.files || !fileEl.files.length) { toast("Önce bir CSV dosyası seçin", true); return; }
    busyRun(btn, "u-submit", async function () {
      try {
        var text = await fileEl.files[0].text();
        out.innerHTML = "Yükleniyor ve doğrulanıyor…";
        var defc = defChoice();
        var chosen = defPresetByKey(defc.def_key);
        var defLabel = chosen ? (esc(chosen.label || chosen.def_key) + ' <span class="mono">' + esc(chosen.def_key) + "</span>") :
          '<span class="mono">' + esc(defc.def_key) + "</span>";
        var seedRaw = String($("u-seed").value === null ? "" : $("u-seed").value).trim();
        var seed = seedRaw === "" ? 42 : Math.trunc(Number(seedRaw));
        if (!isFinite(seed)) seed = 42;
        var res = await api("/api/batches/import", {
          label: $("u-label").value.trim() || fileEl.files[0].name,
          notes: $("u-notes") ? $("u-notes").value.trim() : "",
          csv: text,
          enqueue: $("u-enqueue").checked,
          reuse: $("u-reuse").checked,
          seed: seed,
          priority: Math.trunc(Number($("u-priority").value) || 0),
          max_attempts: Math.max(1, Math.trunc(Number($("u-attempts").value) || 2)),
          def_key: defc.def_key,
          options_override: defc.options_override
        });
        var html = 'Parti <b class="mono">' + esc(res.batch_id) + "</b> · " + nf(res.total_rows || 0, 0) +
          " veri satırı · <b>" + nf(res.count || 0, 0) + "</b> geçerli · kuyruğa eklenen " +
          nf(res.pending || 0, 0) + " · reuse " + nf(res.reused || 0, 0) + " · hatalı satır " +
          nf(res.invalid || 0, 0) + " · tanım <b>" + defLabel + '</b> · tanım özeti <span class="mono">' +
          esc(shortHash(res.def_hash)) + "</span>" +
          (!res.enqueued ? " · kuyruğa eklenmedi (parti iptal durumunda)" : "");
        html += renderImportErrors(res.errors, res.errors_truncated, res.invalid);
        html += '<div style="margin-top:6px"><button class="btn small" type="button" data-go-batch="' +
          esc(res.batch_id) + '">Kuyruğa git &rarr;</button> <button class="btn small" type="button" data-go-eval="' +
          esc(res.batch_id) + '">Değerlendirmeye git &rarr;</button></div>';
        out.innerHTML = html;
        storeImportErrors(res.errors || []);
        toast("CSV içe aktarıldı: " + res.count + " geçerli, " + res.invalid + " hatalı");
        refreshState({ silent: true });
      } catch (err) {
        var d = err.data || {};
        var html2 = '<span class="errlist">Hata: ' + esc(err.message) + "</span>";
        if (d.errors && d.errors.length) {
          var trunc = d.errors_truncated !== undefined ? d.errors_truncated :
            (isNum(d.errors_total) ? Math.max(0, d.errors_total - d.errors.length) : 0);
          html2 += renderImportErrors(d.errors, trunc, d.errors_total || d.total_rows || 0);
        }
        out.innerHTML = html2;
        storeImportErrors(d.errors || []);
        toast(err.message, true);
      }
    });
  });
  $("u-err-csv").addEventListener("click", function () {
    if (!LAST_IMPORT_ERRORS.length) { toast("İndirilecek hata yok", true); return; }
    var rows = [];
    for (var i = 0; i < LAST_IMPORT_ERRORS.length; i++) {
      var e = LAST_IMPORT_ERRORS[i] || {};
      var errs = Array.isArray(e.errors) ? e.errors.join("; ") : String(e.errors || e.error || "");
      rows.push([e.row === undefined ? "" : e.row, e.scenario_id || "", errs]);
    }
    downloadText("csv_hata_raporu.csv", toCsv(["satir", "scenario_id", "hatalar"], rows));
    toast(rows.length + " hata satırı CSV olarak indirildi");
  });
  $("u-result").addEventListener("click", function (ev) {
    var b = ev.target.closest ? ev.target.closest("button[data-go-batch],button[data-go-eval]") : null;
    if (!b) return;
    if (b.hasAttribute("data-go-eval")) {
      openBatchInEval(b.getAttribute("data-go-eval"), { keepDetail: false });
      return;
    }
    var bid = b.getAttribute("data-go-batch");
    switchTab("queue", { noLoad: true });
    if ($("q-batch") && optionExists($("q-batch"), bid)) $("q-batch").value = bid;
    QUEUE_PAGE.offset = 0;
    loadQueue();
  });

  /* ============================================================ KULLANICILAR (F05) */
  function renderUsers() {
    var host = $("users-table");
    if (!host) return;
    if (!USERS.length) {
      host.innerHTML = '<div class="muted">Kullanıcı yok — kullanıcı modunda giriş yapılamaz; yukarıdan ekleyin ya da CLI kullanın (admin.auth add-user).</div>';
      return;
    }
    var roles = ["admin", "operator", "viewer"];
    var html = '<table class="tbl"><thead><tr><th>Kullanıcı adı</th><th>Rol</th>' +
      '<th class="num">PBKDF2 tur</th><th>oluşturma</th><th>işlemler</th></tr></thead><tbody>';
    for (var i = 0; i < USERS.length; i++) {
      var u = USERS[i] || {};
      var uname = String(u.username || "");
      var self = !!(ME && ME.username === uname);
      var sel = '<select class="users-role-sel" data-urole="' + esc(uname) + '" aria-label="' +
        esc(uname) + ' rolü">';
      for (var r = 0; r < roles.length; r++) {
        sel += '<option value="' + roles[r] + '"' + (u.role === roles[r] ? " selected" : "") + ">" +
          esc(trOf("role", roles[r])) + "</option>";
      }
      sel += "</select>";
      html += "<tr><td><b>" + esc(uname) + "</b>" + (self ? ' <span class="badge">siz</span>' : "") +
        "</td><td>" + sel + ' <button class="btn small" type="button" data-uact="role" data-user="' +
        esc(uname) + '">Rolü uygula</button></td><td class="num">' +
        esc(u.iterations === undefined ? "—" : nf(u.iterations, 0)) + "</td><td>" +
        esc(fmtTime(u.created_at)) + '</td><td><button class="btn small" type="button" data-uact="pass" data-user="' +
        esc(uname) + '">Parola sıfırla</button> <button class="btn small danger" type="button" data-uact="remove" data-user="' +
        esc(uname) + '"' + (self ? ' disabled title="Kendi hesabınızı silemezsiniz"' : "") + ">Sil</button></td></tr>";
    }
    host.innerHTML = html + "</tbody></table>";
  }
  async function loadUsers() {
    if (!canAdmin()) return;
    var note = $("users-note"), body = $("users-body");
    if (!note || !body) return;
    if (!ME || ME.auth_mode !== "users") {
      note.hidden = false;
      note.innerHTML = "<b>Kullanıcı yönetimi bu sunucuda kullanılamıyor.</b> Sunucu <b>" +
        esc(trOf("auth", ME ? ME.auth_mode : "—")) + "</b> modunda çalışıyor; kullanıcı ekleme, silme, rol değiştirme ve parola sıfırlama yalnız kullanıcı (<code>users</code>) modunda kullanılabilir (sunucuyu <code>--users-file</code> ile başlatın).";
      body.hidden = true;
      return;
    }
    note.hidden = true;
    body.hidden = false;
    try {
      var res = await api("/api/users");
      USERS = (res && res.users) || [];
      if ($("users-msg")) $("users-msg").textContent = "";
      renderUsers();
    } catch (err) {
      if ($("users-msg")) {
        $("users-msg").innerHTML = '<span class="errlist">Kullanıcılar alınamadı: ' + esc(err.message) + "</span>";
      }
    }
  }
  async function usersAction(payload, okMsg) {
    var res = await api("/api/users", payload);
    if (res && Array.isArray(res.users)) USERS = res.users;
    if ($("users-msg")) $("users-msg").innerHTML = '<span style="color:var(--green)">' + esc(okMsg) + "</span>";
    renderUsers();
    toast(okMsg);
  }
  async function reloadMeAfterSelfChange() {
    try {
      var r = await apiFetch("/api/me");
      if (r.res.ok && r.data) { ME = r.data; applyRoleUi(); }
      else if (r.res.status === 401) requireLogin();
    } catch (e) { /* yoksay */ }
  }
  $("usr-add").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "usr-add", async function () {
      var uname = ($("usr-new-name").value || "").trim();
      var pass = $("usr-new-pass").value || "";
      var role = $("usr-new-role").value || "operator";
      if (!uname) { toast("Kullanıcı adı gerekli", true); $("usr-new-name").focus(); return; }
      if (!pass) { toast("Parola gerekli", true); $("usr-new-pass").focus(); return; }
      try {
        await usersAction({ action: "add", username: uname, password: pass, role: role }, uname + " eklendi");
        $("usr-new-name").value = "";
        $("usr-new-pass").value = "";
      } catch (err) {
        if ($("users-msg")) {
          $("users-msg").innerHTML = '<span class="errlist">Eklenemedi: ' + esc(err.message) + "</span>";
        }
        toast(err.message, true);
      }
    });
  });
  $("usr-refresh").addEventListener("click", function (ev) {
    busyRun(ev.currentTarget, "usr-refresh", loadUsers);
  });
  $("users-table").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-uact]") : null;
    if (!btn) return;
    var act = btn.getAttribute("data-uact"), uname = btn.getAttribute("data-user");
    busyRun(btn, "usr-" + act + "-" + uname, async function () {
      try {
        if (act === "role") {
          var newRole = null;
          var sels = $("users-table").querySelectorAll("select[data-urole]");
          for (var i = 0; i < sels.length; i++) {
            if (sels[i].getAttribute("data-urole") === uname) newRole = sels[i].value;
          }
          if (!newRole) return;
          var self = !!(ME && ME.username === uname);
          var ok = await uiConfirm(uname + " kullanıcısının rolü " + trOf("role", newRole) +
            " olarak değiştirilsin mi?" +
            (self ? "\nKendi rolünüzü düşürürseniz oturumunuz sona erebilir." : ""),
            { title: "Rol değiştir", okText: "Uygula", danger: self && newRole !== "admin" });
          if (!ok) { renderUsers(); return; }
          await usersAction({ action: "set-role", username: uname, role: newRole },
            uname + " rolü " + trOf("role", newRole) + " yapıldı");
          if (self) await reloadMeAfterSelfChange();
        } else if (act === "pass") {
          var np = await uiPrompt(uname + " için yeni parola",
            "Yeni parola girin (en az 10 karakter önerilir).",
            { type: "password", required: true, requiredMsg: "Parola boş olamaz", okText: "Parolayı sıfırla" });
          if (np === null) return;
          await usersAction({ action: "set-password", username: uname, password: np },
            uname + " parolası güncellendi");
          if (ME && ME.username === uname) await reloadMeAfterSelfChange();
        } else if (act === "remove") {
          var ok2 = await uiConfirm(uname + " kullanıcısı silinsin mi?\nKullanıcının mevcut oturumu geçersiz olur.",
            { title: "Kullanıcıyı sil", okText: "Sil", danger: true });
          if (!ok2) return;
          await usersAction({ action: "remove", username: uname }, uname + " silindi");
        }
      } catch (err) {
        if ($("users-msg")) $("users-msg").innerHTML = '<span class="errlist">' + esc(err.message) + "</span>";
        toast(err.message, true);
        renderUsers();
      }
    });
  });

  /* ============================================================ DEĞERLENDİRME */
  function fillBatchSelect() {
    var sel = $("e-batch");
    if (!sel) return;
    var batches = (STATE && STATE.batches) || [];
    var ids = {}, html = "";
    for (var i = 0; i < batches.length; i++) {
      var b = batches[i];
      ids[b.batch_id] = true;
      html += '<option value="' + esc(b.batch_id) + '">' + esc(b.label || "(etiket yok)") + " · " +
        esc(b.batch_id) + " · " + nf((b.counts && b.counts.total) || 0, 0) + " iş</option>";
    }
    html = html || '<option value="">(parti yok)</option>';
    if (sel.getAttribute("data-opts") !== html) {
      sel.innerHTML = html;
      sel.setAttribute("data-opts", html);
    }
    if (EVAL_BATCH && !ids[EVAL_BATCH]) {
      /* silinmiş/bilinmeyen parti: durumu sıfırla (her tikte 404 toast tekrarı olmaz, H28) */
      clearEvalSelection();
      EVAL_BATCH = null;
      renderEval(false);
    }
    if (EVAL_BATCH && ids[EVAL_BATCH]) {
      if (sel.value !== EVAL_BATCH) sel.value = EVAL_BATCH;
    } else if (batches.length) {
      sel.value = batches[0].batch_id; /* en yeni parti (H29) */
      if (!EVAL_BATCH) EVAL_BATCH = sel.value;
    } else {
      sel.value = "";
    }
    fillCompareSelect();
    fillQueueBatchSelect();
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
        esc(b.batch_id) + " · " + nf((b.counts && b.counts.total) || 0, 0) + " iş</option>";
      n++;
      if (b.batch_id === cur) keep = true;
    }
    if (!n) {
      if (sel.getAttribute("data-opts") !== "") {
        sel.innerHTML = '<option value="">(karşılaştırılacak başka parti yok)</option>';
        sel.setAttribute("data-opts", "");
      }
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
      keep = false;
    }
    if (keep && cur && optionExists(sel, cur)) sel.value = cur;
    else if (!optionExists(sel, sel.value)) sel.selectedIndex = 0;
  }
  function fillQueueBatchSelect() {
    var sel = $("q-batch");
    if (!sel) return;
    var batches = (STATE && STATE.batches) || [];
    var cur = sel.value || "";
    var html = '<option value="">tüm partiler</option>';
    var ids = { "": true };
    for (var i = 0; i < batches.length; i++) {
      var b = batches[i];
      ids[b.batch_id] = true;
      html += '<option value="' + esc(b.batch_id) + '">' + esc(b.label || "(etiket yok)") +
        " · " + esc(b.batch_id) + "</option>";
    }
    if (sel.getAttribute("data-opts") !== html) {
      sel.innerHTML = html;
      sel.setAttribute("data-opts", html);
    }
    if (ids[cur]) sel.value = cur; else sel.value = "";
  }

  /* --------------------------------------------------------- hızlı süzgeç (F13) */
  function quickLabel(q) {
    if (!q) return "";
    if (q.label) return q.label;
    if (q.kind === "bucket") return (q.dim || "") + " = " + (q.key || "");
    if (q.kind === "reason") return "sebep: " + q.key;
    if (q.kind === "rca") return "RCA: " + q.key;
    return "";
  }
  function briefNum(v) {
    if (typeof v === "number" && isFinite(v)) return v;
    if (typeof v === "string" && v.trim() !== "" && isFinite(Number(v))) return Number(v);
    return null;
  }
  function reasonList(job) {
    return Array.isArray(job && job.failure_reasons) ? job.failure_reasons : [];
  }
  function rcaMatches(tag, job) {
    var reasons = reasonList(job).map(function (x) { return String(x); });
    function has(r) { return reasons.indexOf(r) >= 0; }
    var brief = job.scenario_brief || {};
    if (tag === "rudder_saturation_crosswind") return has("runway_exit");
    if (tag === "tailstrike_high_weight") return has("tailstrike");
    if (tag === "wind_shear_energy_mgmt" || tag === "late_flare") return has("hard_landing");
    if (tag === "trajectory_tracking_weakness") return has("mission_target_missed");
    if (tag === "engine_out_recovery_insufficient") {
      return brief.failure_type === "engine" && job.outcome === "failure";
    }
    if (tag === "flare_speed_law" || tag === "approach_energy_excess") return has("no_touchdown_float");
    if (tag === "lateral_energy_mgmt") return has("goaround_abort");
    if (tag === "shear_energy_mgmt") return has("shear_energy_unmanaged");
    if (tag === "heavy_shear_crash") return has("crash");
    var t = String(tag).toLowerCase();
    var blob = (reasons.join(" ") + " " + (job.scenario_id || "") + " " + (job.label || "")).toLowerCase();
    return blob.indexOf(t) >= 0;
  }
  function quickMatch(job, q) {
    if (!q || !job) return true;
    if (q.kind === "reason") return reasonList(job).indexOf(q.key) >= 0;
    if (q.kind === "rca") return rcaMatches(q.key, job);
    if (q.kind === "bucket") {
      var brief = job.scenario_brief || {};
      var key = String(q.key || "");
      if (q.dim === "wind_speed_kt") {
        var v = briefNum(brief.wind_speed_kt);
        if (v === null) return false;
        if (key.indexOf("+") >= 0) {
          var loP = parseFloat(key);
          return isFinite(loP) ? v >= loP : false;
        }
        var lo = parseFloat(key);
        if (!isFinite(lo)) return false;
        return v >= lo && v < lo + 10;
      }
      if (q.dim === "wind_direction_deg") {
        var d = briefNum(brief.wind_direction_deg);
        if (d === null) return false;
        var deg = ((d % 360) + 360) % 360;
        if (key.indexOf("baş") === 0) return deg <= 45 || deg >= 315;
        if (key.indexOf("yan") === 0) return (deg > 45 && deg < 135) || (deg > 225 && deg < 315);
        if (key.indexOf("kuyruk") === 0) return deg >= 135 && deg <= 225;
        return false;
      }
      if (q.dim === "mass_kg") {
        var m = briefNum(brief.mass_kg);
        if (m === null) return false;
        if (key.indexOf(">") >= 0) return m > 12000;
        if (key.indexOf("MTOW") >= 0) return m <= 12000;
        return false;
      }
      if (q.dim === "failure_type") return String(brief.failure_type || "") === key;
      if (q.dim === "failure_onset_phase") return String(brief.failure_onset_phase || "") === key;
      return true;
    }
    return true;
  }
  function renderQuickChip() {
    var el = $("e-quick");
    if (!el) return;
    if (!EVAL_QUICK) { el.hidden = true; el.textContent = ""; return; }
    el.hidden = false;
    el.innerHTML = "&#10005; Hızlı süzgeç: " + esc(quickLabel(EVAL_QUICK)) + " (kaldır)";
    el.title = "Hızlı süzgeci kaldır";
  }
  function evalQuickEqual(a, b) {
    if (!a || !b) return false;
    return a.kind === b.kind && a.dim === b.dim && a.key === b.key;
  }
  function setEvalQuick(q) {
    EVAL_QUICK = q;
    EVAL_PAGE.offset = 0;
    EVAL_SEL = {};
    EVAL_ROWS_ERR = null;
    renderQuickChip();
    renderEval(true);
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  }
  function toggleEvalQuick(q) {
    if (evalQuickEqual(EVAL_QUICK, q)) setEvalQuick(null); else setEvalQuick(q);
  }

  /* --------------------------------------------------------- süzgeçler + sayfalama */
  function readEvalFilters() {
    EVAL_FILTERS.status = $("e-filter-status") ? ($("e-filter-status").value || "") : "";
    EVAL_FILTERS.outcome = $("e-filter-outcome") ? ($("e-filter-outcome").value || "") : "";
    EVAL_FILTERS.search = $("e-search") ? ($("e-search").value || "").trim() : "";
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
    var busy = !!EVAL_PAGE.loading && !EVAL_PAGE.silent;
    var atFirst = offset <= 0, atLast = (offset + limit) >= total;
    if ($("e-first")) $("e-first").disabled = busy || atFirst;
    if ($("e-prev")) $("e-prev").disabled = busy || atFirst;
    if ($("e-next")) $("e-next").disabled = busy || atLast;
    if ($("e-last")) $("e-last").disabled = busy || atLast;
    if ($("e-page-info")) {
      $("e-page-info").textContent = "Sayfa " + page + " / " + pages + " · " + nf(total, 0) + " iş";
    }
    if ($("e-pagesize") && String(EVAL_PAGE.limit) !== String($("e-pagesize").value)) {
      $("e-pagesize").value = String(EVAL_PAGE.limit);
    }
    if ($("e-order")) {
      $("e-order").innerHTML = "Sıra: " + (EVAL_ORDER === "asc" ? "artan &#9650;" : "azalan &#9660;");
      $("e-order").title = "Şu an " + (EVAL_ORDER === "asc" ? "ID artan" : "ID azalan") + " — tıklayınca ters çevir";
    }
  }
  function resetEvalRows() {
    EVAL_ROWS = [];
    EVAL_PAGE.offset = 0;
    EVAL_PAGE.total = 0;
    EVAL_PAGE.loading = false;
    EVAL_ROWS_ERR = null;
    EVAL_PAGE_BATCH = null;
    EVAL_ROWS_SEQ++;
    renderEvalRows();
  }
  async function fetchAllBatchJobs(bid, f, seq) {
    var out = [], off = 0, lim = 2000, guard = 0;
    while (guard++ < 25) {
      var params = ["limit=" + lim, "offset=" + off, "order=" + EVAL_ORDER];
      if (f.status) params.push("status=" + encodeURIComponent(f.status));
      if (f.outcome) params.push("outcome=" + encodeURIComponent(f.outcome));
      if (f.search) params.push("search=" + encodeURIComponent(f.search));
      var res = await api("/api/batches/" + encodeURIComponent(bid) + "/jobs?" + params.join("&"));
      if (seq !== null && seq !== undefined && (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid)) return out;
      var chunk = (res && res.jobs) || [];
      for (var i = 0; i < chunk.length; i++) out.push(chunk[i]);
      var total = res && isNum(res.total) ? res.total : out.length;
      off += chunk.length;
      if (!chunk.length || off >= total || out.length >= 20000) break;
    }
    return out;
  }
  async function loadEvalRows(opts) {
    if (!ME) return;
    if (!EVAL_BATCH) { resetEvalRows(); return; }
    var bid = EVAL_BATCH;
    var seq = ++EVAL_ROWS_SEQ;
    var silent = !!(opts && opts.silent);
    var f = readEvalFilters();
    var quick = EVAL_QUICK;
    EVAL_PAGE.silent = silent;
    EVAL_PAGE.loading = true;
    if (!silent) {
      if ($("e-rowcount")) $("e-rowcount").textContent = "yükleniyor…";
      updateEvalPager();
    }
    try {
      var rows = [], total = 0;
      if (quick) {
        var all = await fetchAllBatchJobs(bid, f, seq);
        if (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid) return;
        var matched = [];
        for (var i = 0; i < all.length; i++) if (quickMatch(all[i], quick)) matched.push(all[i]);
        total = matched.length;
        rows = matched.slice(EVAL_PAGE.offset, EVAL_PAGE.offset + EVAL_PAGE.limit);
      } else {
        var params = [
          "limit=" + encodeURIComponent(EVAL_PAGE.limit),
          "offset=" + encodeURIComponent(EVAL_PAGE.offset),
          "order=" + encodeURIComponent(EVAL_ORDER)
        ];
        if (f.status) params.push("status=" + encodeURIComponent(f.status));
        if (f.outcome) params.push("outcome=" + encodeURIComponent(f.outcome));
        if (f.search) params.push("search=" + encodeURIComponent(f.search));
        var res = await api("/api/batches/" + encodeURIComponent(bid) + "/jobs?" + params.join("&"));
        if (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid) return;
        rows = (res && res.jobs) || [];
        total = (res && isNum(res.total)) ? res.total :
          ((res && isNum(res.count)) ? res.count : rows.length);
      }
      if (EVAL_PAGE.offset > 0 && EVAL_PAGE.offset >= total) {
        EVAL_PAGE.offset = Math.max(0, (evalPageCount(total, EVAL_PAGE.limit) - 1) * EVAL_PAGE.limit);
        EVAL_PAGE.loading = false;
        return loadEvalRows(opts);
      }
      EVAL_PAGE.loading = false;
      EVAL_ROWS = rows;
      EVAL_PAGE.total = total;
      EVAL_ROWS_ERR = null;
      var keepSel = {};
      for (var si = 0; si < rows.length; si++) if (EVAL_SEL[rows[si].id]) keepSel[rows[si].id] = true;
      EVAL_SEL = keepSel;
      renderEvalRows();
    } catch (err) {
      if (seq !== EVAL_ROWS_SEQ || EVAL_BATCH !== bid) return;
      EVAL_PAGE.loading = false;
      if (err.status === 404) { handleMissingBatch(bid); return; }
      EVAL_ROWS_ERR = "İş listesi alınamadı: " + err.message;
      if (!silent) toastOnce("evalrows-" + bid + "-" + err.status, EVAL_ROWS_ERR, true);
      renderEvalRows(); /* önceki satırlar korunur (H49) */
    }
  }
  function handleMissingBatch(bid) {
    if (NOT_FOUND_BATCH !== bid) {
      NOT_FOUND_BATCH = bid;
      toast("Parti bulunamadı (silinmiş olabilir): " + bid, true);
    }
    DETAIL_SEQ++;
    SELECTED_JOB = null;
    CURRENT_JOB = null;
    if ($("e-detail-card")) $("e-detail-card").hidden = true;
    hideHoverBox();
    TEL.data = null;
    EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
    EVAL_QUICK = null; EVAL_SEL = {}; EVAL_ROWS_ERR = null; EVAL_PAGE_BATCH = null;
    EVAL_BATCH = null;
    resetEvalRows();
    renderQuickChip();
    renderEval(false);
    if (STATE) fillBatchSelect();
    refreshState({ silent: true });
  }
  async function loadEval(batchId, keepDetail, silent) {
    if (!ME) return;
    EVAL_BATCH = batchId || null;
    if (!EVAL_BATCH) {
      EVAL_DATA = null; EVAL_BREAKDOWN = null; COMPARE = null;
      resetEvalRows();
      renderEval(false);
      return;
    }
    var bid = EVAL_BATCH;
    var seq = ++EVAL_SEQ;
    if (!keepDetail) closeDetail(true);
    if (EVAL_PAGE_BATCH !== bid) {
      EVAL_PAGE_BATCH = bid; EVAL_PAGE.offset = 0; EVAL_SEL = {};
      EVAL_ROWS_ERR = null; EVAL_QUICK = null;
      renderQuickChip();
    }
    fillCompareSelect();
    updateHash();
    var ev = null;
    try {
      ev = await api("/api/batches/" + encodeURIComponent(bid) + "/evaluation?rows_limit=1");
    } catch (err) {
      if (seq !== EVAL_SEQ || EVAL_BATCH !== bid) return;
      if (err.status === 404) { handleMissingBatch(bid); return; }
      EVAL_DATA = null; EVAL_BREAKDOWN = null;
      resetEvalRows();
      toastOnce("eval-" + bid + "-" + err.status, "Değerlendirme alınamadı: " + err.message, true);
      renderEval(false);
      return;
    }
    var bd = null;
    try {
      bd = await api("/api/batches/" + encodeURIComponent(bid) + "/breakdown");
    } catch (err2) { bd = null; }
    if (seq !== EVAL_SEQ || EVAL_BATCH !== bid) return;
    NOT_FOUND_BATCH = null;
    EVAL_DATA = ev;
    EVAL_BREAKDOWN = bd;
    if (COMPARE && COMPARE.a !== bid) COMPARE = null;
    renderEval(!!keepDetail);
    await loadEvalRows({ silent: !!silent });
  }
  function eStat(k, v, n, cls) { return statCard(k, v, n, cls); }
  function barRow(label, count, total, color, attrs) {
    var p = total > 0 ? Math.max(0, Math.min(100, 100 * (count || 0) / total)) : 0;
    var extra = attrs ? (" " + attrs) : "";
    var cls = attrs ? "barrow click" : "barrow";
    var role = attrs ? ' role="button" tabindex="0"' : "";
    return '<div class="' + cls + '"' + role + extra + "><div class=\"lbl\">" + esc(label) +
      '</div><div class="bar"><span style="width:' + p.toFixed(1) + "%;background:" +
      (color || "var(--green)") + '"></span></div><div class="n">' + nf(count || 0, 0) + " (" +
      nf(total > 0 ? 100 * (count || 0) / total : 0, 1) + "%)</div></div>";
  }
  function axesSummary(a) {
    if (!a) return "";
    function list(arr) { return (arr || []).join(", "); }
    var parts = [];
    parts.push("hız [" + list(a.speeds_kt) + "] kt");
    parts.push("yön [" + list(a.directions_deg) + "]°");
    parts.push("kütle [" + list(a.mass_fractions) + "]");
    parts.push("CG [" + list(a.cg_offsets_m) + "] m");
    parts.push("şiddet [" + list(a.severities) + "]");
    parts.push("faz " + (a.onset_phases ? "[" + list(a.onset_phases) + "]" : "otomatik"));
    parts.push("arıza [" + (a.failure_types || []).map(function (f) { return trOf("failure", f); }).join(", ") + "]");
    return parts.join(" · ");
  }
  function renderEvalHead(b) {
    var opts = b.options || {};
    var meta = b.meta || {};
    var optParts = [];
    if (opts.use_twin_commands !== undefined) {
      optParts.push("twin " + (opts.use_twin_commands ? "açık" : "kapalı"));
    }
    if (opts.cruise_speedup !== undefined) {
      optParts.push("cruise_speedup " + fmt(Number(opts.cruise_speedup), 2));
    }
    var defKey = meta.def_key || "__default__";
    var html = "<b>" + esc(b.label || "(etiket yok)") + '</b> <span class="mono muted">' +
      esc(b.batch_id) + "</span> · oluşturma " + fmtTime(b.created_at) + " · kaynak " +
      badgeSource(b.source) + " · mod " + esc(trOf("mode", b.mode || "")) + " · seed " +
      esc(b.seed === null || b.seed === undefined ? "—" : b.seed) +
      ' · tanım özeti <span class="mono">' + esc(shortHash(b.def_hash)) + "</span> · " +
      nf(b.scenario_count || 0, 0) + " senaryo" +
      (meta.import_errors ? ' · <span class="errlist">CSV içe aktarımında ' + nf(meta.import_errors, 0) +
        " hatalı satır atlandı</span>" : "");
    html += '<div class="bh-line"><span class="hint" style="margin-left:0">tanım</span> <code>' +
      esc(defKey) + "</code>" + (optParts.length ? " · " + esc(optParts.join(" · ")) : "") + "</div>";
    if (b.axes) {
      html += '<div class="bh-line"><span class="hint" style="margin-left:0">eksenler</span> ' +
        esc(axesSummary(b.axes)) + "</div>";
    }
    html += '<div class="bh-line bh-notes">not: ' +
      (b.notes ? esc(b.notes) : '<span class="muted">(yok)</span>') + "</div>";
    setHtmlIfChanged($("e-head"), html);
  }
  function updateRetryStatusLabels(c) {
    var sel = $("e-retry-status");
    if (!sel) return;
    var f = (c && c.failed) || 0, ca = (c && c.canceled) || 0;
    var labels = {
      both: "hepsi (hata " + f + " + iptal " + ca + ")",
      failed: "yalnız hata (" + f + ")",
      canceled: "yalnız iptal (" + ca + ")"
    };
    for (var i = 0; i < sel.options.length; i++) {
      var v = sel.options[i].value;
      if (labels[v]) sel.options[i].textContent = labels[v];
    }
  }
  function breakdownKeyLabel(dim, key) {
    if (dim === "failure_type") return trOf("failure", key);
    if (dim === "failure_onset_phase") return trOf("phase", key);
    return String(key);
  }
  function renderEval(keepDetail) {
    var d = EVAL_DATA;
    var empty = $("e-empty"), body = $("e-body");
    if (!d) {
      if (empty) empty.hidden = false;
      if (body) body.hidden = true;
      setHtmlIfChanged($("e-head"), "");
      return;
    }
    readEvalFilters();
    if (empty) empty.hidden = true;
    if (body) body.hidden = false;
    var b = d.batch || {}, c = d.counts || {};
    renderEvalHead(b);
    updateRetryStatusLabels(c);
    var m = d.metrics || {};
    var out = d.outcomes || { full_success: 0, partial_success: 0, failure: 0 };
    var cards = [];
    cards.push(eStat("Değerlendirilen", nf(d.evaluated || 0, 0) + " / " + nf(c.total || 0, 0),
      "bitti " + nf(c.done || 0, 0) + " · hata " + nf(c.failed || 0, 0) + " · iptal " + nf(c.canceled || 0, 0), ""));
    cards.push(eStat("Tam başarı",
      isNum(m.full_success_rate) ? pct(m.full_success_rate) : pct(d.evaluated ? out.full_success / d.evaluated : null),
      nf(out.full_success || 0, 0) + " / " + nf(d.evaluated || 0, 0) + " tamamlanan", "green"));
    cards.push(eStat("Yarı başarı",
      isNum(m.partial_success_rate) ? pct(m.partial_success_rate) : pct(d.evaluated ? out.partial_success / d.evaluated : null),
      nf(out.partial_success || 0, 0) + " go-around / kısmi", "gold"));
    cards.push(eStat("Başarısız",
      isNum(m.crash_rate) ? pct(m.crash_rate) : pct(d.evaluated ? out.failure / d.evaluated : null),
      nf(out.failure || 0, 0) + " başarısız (kaza " + (isNum(m.crash_rate) ? pct(m.crash_rate) : "—") + ")", "red"));
    cards.push(eStat("max G p99", fmt(m.max_g_p99, 2),
      d.max_g ? ("ort " + fmt(d.max_g.mean, 2) + " · en yüksek " + fmt(d.max_g.max, 2)) : "", "blue"));
    cards.push(eStat("Tailstrike", isNum(m.tailstrike_rate) ? pct(m.tailstrike_rate) : "—",
      "metrics.evaluate çıktısı", ""));
    var wt = d.weighted;
    if (wt && wt.full_success_rate !== null && wt.full_success_rate !== undefined) {
      cards.push(eStat("Ağırlıklı tam başarı", pct(wt.full_success_rate),
        "olasılık kütlesi " + fmt(wt.probability_mass, 3) + " · ağırlıksız " +
        pct(wt.unweighted_full_success_rate) + " · ort ağırlıklı max G " + fmt(wt.avg_max_g, 2), "gold"));
    }
    var infraN = isNum(d.infra_failures) ? d.infra_failures : null;
    cards.push(eStat("Altyapı şüpheli", infraN === null ? "—" : nf(infraN, 0),
      "failure_reasons boş + max_g 0 → watchdog/istisna düşmesi olabilir", infraN > 0 ? "red" : ""));
    cards.push(eStat("Bekleyen / koşan", nf(c.pending || 0, 0) + " / " + nf(c.running || 0, 0),
      "engine'ler kuyruktan çeker", ""));
    setHtmlIfChanged($("e-cards"), cards.join(""));

    var rca = (m.rca && typeof m.rca === "object") ? m.rca : {};
    var html = "";
    var phys = (rca.physical && rca.physical.length) ? rca.physical : [];
    var ctrl = (rca.control && rca.control.length) ? rca.control : [];
    function rcaBtn(x) {
      var active = EVAL_QUICK && EVAL_QUICK.kind === "rca" && EVAL_QUICK.key === x;
      return '<button type="button" class="btn small" data-rca="' + esc(x) +
        '" title="İşleri bu kök nedene göre süz: ' + esc(x) + '"' +
        (active ? ' style="border-color:var(--gold);color:var(--gold)"' : "") + ">" +
        esc(RCA_TR[x] || x) + (active ? " ✓" : "") + "</button>";
    }
    html += "<h3>Fiziksel kök nedenler (A2)</h3>" + (phys.length ?
      '<div style="display:flex;gap:4px;flex-wrap:wrap">' + phys.map(rcaBtn).join("") + "</div>" :
      '<span class="muted">yok</span>');
    html += "<h3>Kontrol kök nedenleri (A5/A6)</h3>" + (ctrl.length ?
      '<div style="display:flex;gap:4px;flex-wrap:wrap">' + ctrl.map(rcaBtn).join("") + "</div>" :
      '<span class="muted">yok</span>');
    var fr = d.top_failure_reasons || [];
    html += '<h3>Başarısızlık sebepleri (flight_summary.failure_reasons) <span class="hint">çubuğa tıkla → süz</span></h3>';
    if (!fr.length) html += '<span class="muted">kayıt yok</span>';
    else {
      for (var q = 0; q < fr.length; q++) {
        var activeR = EVAL_QUICK && EVAL_QUICK.kind === "reason" && EVAL_QUICK.key === fr[q].reason;
        html += barRow(fr[q].reason, fr[q].count, d.evaluated,
          activeR ? "var(--gold)" : "var(--red)",
          'data-reason="' + esc(fr[q].reason) + '" title="İşleri bu sebebe göre süz"');
      }
      html += '<div class="legend">yüzdeler değerlendirilen (' + nf(d.evaluated || 0, 0) +
        ") uçuş üzerinden</div>";
    }
    setHtmlIfChanged($("e-rca"), html);

    var fOut = EVAL_FILTERS.outcome || "", fSt = EVAL_FILTERS.status || "";
    function obar(label, count, color, val, active) {
      return barRow(label + (active ? " ✓" : ""), count, d.evaluated, color,
        'data-ofilter="outcome" data-oval="' + val + '" title="İş tablosunu bu outcome\'a süz (tekrar tıkla = kaldır)"');
    }
    function sbar(label, count, color, val, active) {
      return barRow(label + (active ? " ✓" : ""), count, c.total || 0, color,
        'data-ofilter="status" data-oval="' + val + '" title="İş tablosunu bu duruma süz (tekrar tıkla = kaldır)"');
    }
    var oh = obar("tam başarı (full_success)", out.full_success, "var(--green)", "full_success", fOut === "full_success") +
      obar("yarı başarı (partial_success)", out.partial_success, "var(--amber)", "partial_success", fOut === "partial_success") +
      obar("başarısız (failure)", out.failure, "var(--red)", "failure", fOut === "failure");
    oh += "<h3>İş durumları</h3>" +
      sbar("bitti", c.done, "var(--green)", "done", fSt === "done") +
      sbar("bekliyor", c.pending, "#64748b", "pending", fSt === "pending") +
      sbar("koşuyor", c.running, "var(--blue)", "running", fSt === "running") +
      sbar("hata", c.failed, "var(--red)", "failed", fSt === "failed") +
      sbar("iptal", c.canceled, "#475569", "canceled", fSt === "canceled");
    setHtmlIfChanged($("e-outcomes"), oh);

    renderBreakdown(EVAL_BREAKDOWN);
    renderCompare();
    /* Tablo satırları burada çizilmez: loadEval bitince loadEvalRows() sunucudan sayfa çeker. */
  }
  function renderBreakdown(data) {
    var host = $("e-breakdown");
    if (!host) return;
    var dims = (data && data.dimensions) || [];
    if (!dims.length) {
      setHtmlIfChanged(host, '<div class="muted">Kırılım verisi yok.</div>');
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
        '<th class="num">Tam başarı (satır içi sayaçlar)</th><th class="num">Ort. max G</th>' +
        (hasW ? '<th class="num">Ağırlıklı</th>' : "") + "</tr>";
      var rows = "";
      for (var b = 0; b < buckets.length; b++) {
        var k = buckets[b] || {};
        var active = EVAL_QUICK && EVAL_QUICK.kind === "bucket" &&
          EVAL_QUICK.dim === dim.dimension && EVAL_QUICK.key === k.key;
        var lbl = (dim.label || dim.dimension || "") + ": " + breakdownKeyLabel(dim.dimension, k.key);
        rows += '<tr class="click' + (active ? " sel" : "") + '" tabindex="0" data-bd-dim="' +
          esc(dim.dimension || "") + '" data-bd-key="' + esc(k.key) + '" data-bd-label="' + esc(lbl) +
          '" title="İş tablosunu bu kovaya göre süz (tekrar tıkla = kaldır)"><td class="mono">' +
          esc(breakdownKeyLabel(dim.dimension, k.key)) + '</td><td class="num">' + nf(k.n || 0, 0) +
          '</td><td class="num">' + nf(k.evaluated || 0, 0) + '</td><td class="num">' +
          pct(k.full_success_rate) + '<br><span class="legend" style="margin:0">tam ' +
          nf(k.full_success || 0, 0) + " · yarı " + nf(k.partial_success || 0, 0) + " · başarısız " +
          nf(k.failure || 0, 0) + "</span></td><td class=\"num\">" + fmt(k.avg_max_g, 2) + "</td>" +
          (hasW ? '<td class="num">' + pct(k.weighted_full_success_rate) + "</td>" : "") + "</tr>";
      }
      if (!buckets.length) {
        rows = '<tr><td colspan="' + (hasW ? 6 : 5) + '" class="muted">Kova yok.</td></tr>';
      }
      html += '<div class="bd-dim"><h3>' + esc(dim.label || dim.dimension || "boyut") +
        '</h3><div class="tablewrap"><table class="tbl"><thead>' + head +
        "</thead><tbody>" + rows + "</tbody></table></div></div>";
    }
    setHtmlIfChanged(host, html);
  }
  function fmtDelta(v, d, unit) {
    if (!isNum(v)) return "—";
    var x = v;
    if (Math.abs(x) < Math.pow(10, -(d + 1)) / 2) x = 0;
    var s = nf(Math.abs(x), d);
    if (x > 0) s = "+" + s;
    else if (x < 0) s = "-" + s;
    return s + (unit || "");
  }
  function deltaClass(v, goodWhenUp) {
    if (!isNum(v) || Math.abs(v) < 1e-9) return "delta-zero";
    return ((v > 0) === !!goodWhenUp) ? "delta-good" : "delta-bad";
  }
  function intText(v) { return isNum(v) ? nf(v, 0) : "—"; }
  function renderCompare() {
    var out = $("e-compare-out");
    if (!out) return;
    if (!COMPARE || COMPARE.a !== EVAL_BATCH || !COMPARE.data) {
      out.hidden = true; out.innerHTML = ""; out.__html = ""; return;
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
    out.__html = out.innerHTML;
    out.hidden = false;
  }
  function renderEvalRows() {
    var table = $("e-table");
    if (!table) return;
    var rows = EVAL_ROWS || [];
    var total = isNum(EVAL_PAGE.total) ? EVAL_PAGE.total : rows.length;
    var offset = EVAL_PAGE.offset || 0;
    var html = '<thead><tr><th><input type="checkbox" data-eselall aria-label="Bu sayfadaki tüm işleri seç"></th>' +
      '<th class="num">#</th><th>scenario_id</th><th>etiket</th><th>durum</th>' +
      '<th>outcome</th><th class="num">max G</th><th>sebepler</th><th class="num">öncelik</th>' +
      '<th class="num">deneme</th><th class="num">duvar sn</th><th>reuse</th><th>işlem</th></tr></thead><tbody>';
    if (EVAL_ROWS_ERR) {
      html += '<tr class="errrow"><td colspan="13">&#9888; ' + esc(EVAL_ROWS_ERR) +
        (rows.length ? " — önceki satırlar korunuyor." : "") + "</td></tr>";
    }
    if (!rows.length && !EVAL_ROWS_ERR) {
      var emptyMsg = EVAL_QUICK ?
        "Hızlı süzgece uyan iş yok (kaldırmak için üstteki hızlı süzgeç çipine tıklayın)." :
        "Filtreye uyan iş yok.";
      html += '<tr><td colspan="13" class="muted">' + esc(emptyMsg) + "</td></tr>";
    }
    for (var j = 0; j < rows.length; j++) {
      var x = rows[j];
      var act = "";
      if (canWrite()) {
        if (x.status === "pending") {
          act += '<button class="btn small" data-eact="cancel" data-id="' + esc(x.id) + '" type="button"' +
            disAttr("eact-cancel-" + x.id) + ">iptal</button> ";
        } else if (x.status === "running") {
          act += '<button class="btn small" data-eact="cancel" data-id="' + esc(x.id) + '" type="button"' +
            disAttr("eact-cancel-" + x.id) + ">iptal iste</button> ";
        } else if (x.status === "failed" || x.status === "canceled") {
          act += '<button class="btn small" data-eact="retry" data-id="' + esc(x.id) + '" type="button"' +
            disAttr("eact-retry-" + x.id) + ">&#8635; dene</button> ";
        }
      }
      var reasons = (x.failure_reasons || []).join(", ");
      var reasonTxt = reasons || (x.error ? "hata: " + x.error : "");
      var checked = EVAL_SEL[x.id] ? " checked" : "";
      html += '<tr class="click' + (SELECTED_JOB === x.id ? " sel" : "") + '" data-job="' + esc(x.id) +
        '" tabindex="0"><td><input type="checkbox" data-esel="' + esc(x.id) + '"' + checked +
        ' aria-label="İş #' + esc(x.id) + ' seç"></td><td class="num">' + esc(x.id) +
        '</td><td class="mono">' + esc(x.scenario_id) + '</td><td class="ellip" title="' +
        esc(x.label || "") + '">' + esc(x.label || "") + "</td><td>" + statusCell(x) +
        (x.attempts > 1 ? ' <span class="muted">(' + esc(x.attempts) + ". deneme)</span>" : "") +
        "</td><td>" + badgeOutcome(x.outcome) + '</td><td class="num">' + fmt(x.max_g, 2) +
        '</td><td class="ellip" title="' + esc(reasonTxt) + '">' + esc(reasonTxt) +
        '</td><td class="num">' + esc(x.priority) + '</td><td class="num">' + esc(x.attempts) + " / " +
        esc(x.max_attempts) + '</td><td class="num">' + fmt(x.wall_s, 1) + "</td><td>" +
        (x.reused ? "&#10003;" : "") + "</td><td>" + act + "</td></tr>";
    }
    setHtmlIfChanged(table, html + "</tbody>");
    var rc = $("e-rowcount");
    if (rc) {
      if (EVAL_PAGE.loading && !EVAL_PAGE.silent) rc.textContent = "yükleniyor…";
      else if (EVAL_ROWS_ERR) rc.textContent = "liste alınamadı" + (rows.length ? " (önceki satırlar)" : "");
      else if (rows.length) {
        rc.textContent = (offset + 1) + "–" + (offset + rows.length) + " / " + nf(total, 0) + " iş" +
          (EVAL_QUICK ? " (hızlı süzgeç; tüm liste tarandı)" : "");
      } else rc.textContent = "0 / " + nf(total, 0) + " iş";
    }
    updateEvalPager();
    renderEvalBulk();
  }
  function evalSelectedIds() {
    var rows = EVAL_ROWS || [], out = [];
    for (var i = 0; i < rows.length; i++) if (EVAL_SEL[rows[i].id]) out.push(rows[i].id);
    return out;
  }
  function renderBulkBars() { renderEvalBulk(); renderQueueBulk(); }
  function renderEvalBulk() {
    var bar = $("e-bulk");
    if (!bar) return;
    var ids = evalSelectedIds();
    bar.hidden = !(ids.length > 0 && canWrite());
    if ($("e-bulk-info")) $("e-bulk-info").textContent = nf(ids.length, 0) + " iş seçildi";
    if ($("e-bulk-retry")) $("e-bulk-retry").disabled = !ids.length || !!INFLIGHT["e-bulk-retry"];
    if ($("e-bulk-cancel")) $("e-bulk-cancel").disabled = !ids.length || !!INFLIGHT["e-bulk-cancel"];
    var host = $("e-table");
    if (!host) return;
    var all = host.querySelector("input[data-eselall]");
    if (all) {
      var boxes = host.querySelectorAll("input[data-esel]");
      var n = 0;
      for (var i = 0; i < boxes.length; i++) if (boxes[i].checked) n++;
      all.checked = boxes.length > 0 && n === boxes.length;
      all.indeterminate = n > 0 && n < boxes.length;
    }
  }

  /* --------------------------------------------------------- değerlendirme olayları */
  function applyEvalSelectFilter(kind, val) {
    var el = kind === "outcome" ? $("e-filter-outcome") : $("e-filter-status");
    if (!el) return;
    el.value = (el.value === val) ? "" : val;
    EVAL_PAGE.offset = 0;
    EVAL_SEL = {};
    EVAL_ROWS_ERR = null;
    renderEval(true);
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  }
  function gotoEvalPage(off) {
    var pages = evalPageCount(EVAL_PAGE.total, EVAL_PAGE.limit);
    var maxOff = (pages - 1) * EVAL_PAGE.limit;
    var target = Math.max(0, Math.min(maxOff, off));
    if (target === EVAL_PAGE.offset) return;
    EVAL_PAGE.offset = target;
    EVAL_SEL = {};
    EVAL_ROWS_ERR = null;
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  }
  async function runBulkJobs(kind, rows, ids) {
    var targets = [];
    for (var i = 0; i < rows.length; i++) {
      if (!ids[rows[i].id]) continue;
      var st = rows[i].status;
      if (kind === "retry" && (st === "failed" || st === "canceled")) targets.push(rows[i].id);
      if (kind === "cancel" && (st === "pending" || st === "running")) targets.push(rows[i].id);
    }
    if (!targets.length) {
      toast(kind === "retry" ? "Seçilenler arasında hatalı/iptal iş yok" :
        "Seçilenler arasında bekleyen/koşan iş yok", true);
      return false;
    }
    var listTxt = targets.slice(0, 15).join(", ") + (targets.length > 15 ? " …" : "");
    var msg = kind === "retry" ?
      nf(targets.length, 0) + " iş yeniden kuyruğa alınsın mı?\nİşler: " + listTxt :
      nf(targets.length, 0) + " iş iptal edilsin mi?\nKoşan işler için iptal istenir (motor parçayı bitirince uygular).\nİşler: " + listTxt;
    var ok = await uiConfirm(msg, {
      title: kind === "retry" ? "Seçilenleri yeniden dene" : "Seçilenleri iptal et",
      okText: kind === "retry" ? "Yeniden dene" : "İptal et", danger: kind === "cancel"
    });
    if (!ok) return false;
    var okN = 0, failMsgs = [];
    for (var k = 0; k < targets.length; k++) {
      try {
        if (kind === "retry") await api("/api/jobs/" + targets[k] + "/retry", {});
        else await api("/api/jobs/" + targets[k] + "/cancel", {});
        okN++;
      } catch (err) { failMsgs.push("#" + targets[k] + ": " + err.message); }
    }
    toast(okN + " iş " + (kind === "retry" ? "yeniden kuyruğa alındı" : "için iptal istendi") +
      (failMsgs.length ? " · " + failMsgs.length + " başarısız: " + failMsgs[0] : ""), failMsgs.length > 0);
    return true;
  }
  $("e-table").addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    if (t.hasAttribute("data-eselall")) {
      var boxes = $("e-table").querySelectorAll("input[data-esel]");
      for (var i = 0; i < boxes.length; i++) {
        boxes[i].checked = t.checked;
        var id = Number(boxes[i].getAttribute("data-esel"));
        if (t.checked) EVAL_SEL[id] = true; else delete EVAL_SEL[id];
      }
      renderEvalBulk();
      return;
    }
    if (t.hasAttribute("data-esel")) {
      var jid = Number(t.getAttribute("data-esel"));
      if (t.checked) EVAL_SEL[jid] = true; else delete EVAL_SEL[jid];
      renderEvalBulk();
    }
  });
  $("e-table").addEventListener("click", function (ev) {
    var target = ev.target;
    if (target && target.getAttribute && target.getAttribute("data-esel") !== null) return;
    var btn = target.closest ? target.closest("button[data-eact]") : null;
    if (btn) {
      var cid = Number(btn.getAttribute("data-id")), act = btn.getAttribute("data-eact");
      if (act === "cancel") {
        busyRun(btn, "eact-cancel-" + cid, async function () {
          var row = null;
          for (var i = 0; i < (EVAL_ROWS || []).length; i++) if (EVAL_ROWS[i].id === cid) row = EVAL_ROWS[i];
          var running = !!(row && row.status === "running");
          var okc = await uiConfirm("İş #" + cid + " iptal edilsin mi?" +
            (running ? "\nİş koşuyor: iptal istenir, motor parçayı bitirince uygular." : ""),
            { title: running ? "İptal iste" : "İşi iptal et", okText: running ? "İptal iste" : "İptal et",
              danger: true });
          if (!okc) return;
          try {
            var cres = await api("/api/jobs/" + cid + "/cancel", {});
            if (cres && cres.status === "cancel_requested") toast("İptal istendi — motor parçayı bitirince uygular");
            else if (cres && cres.status === "canceled") toast("İptal edildi");
            else toast("İş #" + cid + " iptal edildi");
            refreshAfterJobChange();
            if (SELECTED_JOB === cid) selectJob(cid);
          } catch (err) { toast(err.message, true); }
        });
      } else if (act === "retry") {
        busyRun(btn, "eact-retry-" + cid, async function () {
          try {
            await api("/api/jobs/" + cid + "/retry", {});
            toast("İş #" + cid + " yeniden kuyruğa alındı");
            refreshAfterJobChange();
            if (SELECTED_JOB === cid) selectJob(cid);
          } catch (err) { toast(err.message, true); }
        });
      }
      return;
    }
    var tr = target.closest ? target.closest("tr[data-job]") : null;
    if (!tr) return;
    selectJob(Number(tr.getAttribute("data-job")));
  });
  $("e-table").addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var t = ev.target;
    if (t && t.tagName && (t.tagName === "INPUT" || t.tagName === "BUTTON" ||
        t.tagName === "SELECT" || t.tagName === "A")) return;
    var tr = t.closest ? t.closest("tr[data-job]") : null;
    if (!tr) return;
    ev.preventDefault();
    selectJob(Number(tr.getAttribute("data-job")));
  });
  ["e-filter-status", "e-filter-outcome"].forEach(function (id) {
    var el = $(id);
    if (el) el.addEventListener("change", function () {
      EVAL_PAGE.offset = 0; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
      renderEval(true);
      if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
    });
  });
  $("e-search").addEventListener("input", function () {
    if (evalSearchTimer) clearTimeout(evalSearchTimer);
    evalSearchTimer = setTimeout(function () {
      evalSearchTimer = null;
      EVAL_PAGE.offset = 0; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
      if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
    }, 250);
  });
  $("e-reset").addEventListener("click", function () {
    if ($("e-filter-status")) $("e-filter-status").value = "";
    if ($("e-filter-outcome")) $("e-filter-outcome").value = "";
    if ($("e-search")) $("e-search").value = "";
    EVAL_QUICK = null;
    EVAL_PAGE.offset = 0; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
    renderQuickChip();
    renderEval(true);
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  });
  $("e-quick").addEventListener("click", function () {
    EVAL_QUICK = null;
    EVAL_PAGE.offset = 0; EVAL_SEL = {}; EVAL_ROWS_ERR = null;
    renderQuickChip();
    renderEval(true);
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  });
  $("e-prev").addEventListener("click", function () { gotoEvalPage(EVAL_PAGE.offset - EVAL_PAGE.limit); });
  $("e-next").addEventListener("click", function () { gotoEvalPage(EVAL_PAGE.offset + EVAL_PAGE.limit); });
  $("e-first").addEventListener("click", function () { gotoEvalPage(0); });
  $("e-last").addEventListener("click", function () {
    gotoEvalPage((evalPageCount(EVAL_PAGE.total, EVAL_PAGE.limit) - 1) * EVAL_PAGE.limit);
  });
  $("e-pagesize").addEventListener("change", function () {
    var lim = Math.max(1, Math.trunc(Number($("e-pagesize").value) || 100));
    EVAL_PAGE.limit = lim;
    EVAL_PAGE.offset = 0; EVAL_SEL = {};
    if (EVAL_BATCH) loadEvalRows(); else renderEvalRows();
  });
  $("e-order").addEventListener("click", function () {
    EVAL_ORDER = EVAL_ORDER === "asc" ? "desc" : "asc";
    EVAL_PAGE.offset = 0; EVAL_SEL = {};
    if (EVAL_BATCH) loadEvalRows(); else updateEvalPager();
  });
  $("e-bulk-retry").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-bulk-retry", async function () {
      var done = await runBulkJobs("retry", EVAL_ROWS || [], EVAL_SEL);
      if (done) { EVAL_SEL = {}; renderEvalRows(); refreshAfterJobChange(); }
    });
  });
  $("e-bulk-cancel").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-bulk-cancel", async function () {
      var done = await runBulkJobs("cancel", EVAL_ROWS || [], EVAL_SEL);
      if (done) { EVAL_SEL = {}; renderEvalRows(); refreshAfterJobChange(); }
    });
  });
  $("e-bulk-clear").addEventListener("click", function () {
    EVAL_SEL = {};
    var boxes = $("e-table").querySelectorAll("input[data-esel]");
    for (var i = 0; i < boxes.length; i++) boxes[i].checked = false;
    renderEvalBulk();
  });
  $("e-batch").addEventListener("change", function () {
    openBatchInEval($("e-batch").value, { keepDetail: false });
  });
  $("e-refresh").addEventListener("click", function (ev) {
    busyRun(ev.currentTarget, "e-refresh", async function () {
      await refreshState({ silent: true });
      if (EVAL_BATCH) await loadEval(EVAL_BATCH, true);
    });
  });
  $("e-compare").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-compare", async function () {
      try {
        if (!EVAL_BATCH) return;
        var otherSel = $("e-compare-batch");
        var other = otherSel ? otherSel.value : "";
        if (!other) { toast("Karşılaştırılacak başka parti yok", true); return; }
        var aId = EVAL_BATCH;
        var out = $("e-compare-out");
        if (out) { out.hidden = false; out.innerHTML = '<span class="muted">Karşılaştırılıyor…</span>'; out.__html = out.innerHTML; }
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
      } finally {
        fillCompareSelect();
      }
    });
  });
  $("e-csv").addEventListener("click", function () {
    if (EVAL_BATCH) window.open(csvUrl(EVAL_BATCH), "_blank");
  });
  $("e-retry").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-retry", async function () {
      if (!EVAL_BATCH) return;
      var c = (EVAL_DATA && EVAL_DATA.counts) || {};
      var status = ($("e-retry-status") && $("e-retry-status").value) || "both";
      var n = status === "failed" ? (c.failed || 0) :
        (status === "canceled" ? (c.canceled || 0) : ((c.failed || 0) + (c.canceled || 0)));
      if (!n) { toast("Seçilen ölçütte yeniden denenecek iş yok", true); return; }
      var label = status === "failed" ? "hatalı" : (status === "canceled" ? "iptal" : "hatalı/iptal");
      var ok = await uiConfirm(nf(n, 0) + " " + label + " iş yeniden kuyruğa alınsın mı?\nParti: " +
        EVAL_BATCH, { title: "Yeniden dene", okText: "Yeniden dene" });
      if (!ok) return;
      try {
        var r = await api("/api/batches/" + encodeURIComponent(EVAL_BATCH) + "/retry-failed", { status: status });
        toast(nf(r && isNum(r.retried) ? r.retried : 0, 0) + " iş yeniden kuyruğa alındı");
        await loadEval(EVAL_BATCH, true); refreshState({ silent: true });
      } catch (err) { toast(err.message, true); }
    });
  });
  $("e-cancel").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-cancel", async function () {
      if (!EVAL_BATCH) return;
      var c = (EVAL_DATA && EVAL_DATA.counts) || {};
      var np = c.pending || 0;
      if (!np) { toast("Bu partide bekleyen iş yok", true); return; }
      var ok = await uiConfirm('"' + ((EVAL_DATA.batch && EVAL_DATA.batch.label) || EVAL_BATCH) +
        '" partisinin ' + nf(np, 0) + " bekleyen işi iptal edilsin mi?",
        { title: "Bekleyenleri iptal et", okText: "İptal et", danger: true });
      if (!ok) return;
      try {
        var r = await api("/api/batches/" + encodeURIComponent(EVAL_BATCH) + "/cancel", {});
        toast(nf(r && isNum(r.canceled) ? r.canceled : 0, 0) + " bekleyen iş iptal edildi");
        await loadEval(EVAL_BATCH, true); refreshState({ silent: true });
      } catch (err) { toast(err.message, true); }
    });
  });
  $("e-delete").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-delete", async function () {
      if (!EVAL_BATCH) return;
      var bid = EVAL_BATCH;
      var b = (EVAL_DATA && EVAL_DATA.batch) || {};
      var total = (EVAL_DATA && EVAL_DATA.counts && EVAL_DATA.counts.total) || 0;
      var ok = await uiConfirm('"' + (b.label || "(etiket yok)") + '" partisi ve tüm işleri silinsin mi?\n' +
        bid + " · " + nf(total, 0) + " iş kalıcı olarak silinecek. Bu işlem geri alınamaz.",
        { title: "Partiyi sil", okText: "Sil", danger: true });
      if (!ok) return;
      await deleteBatchById(bid);
    });
  });
  $("e-notes-edit").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "e-notes-edit", async function () {
      if (!EVAL_BATCH || !EVAL_DATA) { toast("Önce bir parti değerlendirin", true); return; }
      var bid = EVAL_BATCH;
      var cur = (EVAL_DATA.batch && EVAL_DATA.batch.notes) || "";
      var val = await uiPrompt("Parti notunu düzenle",
        "Not değerlendirme başlığında ve parti listesinde görünür.",
        { multiline: true, value: cur, placeholder: "isteğe bağlı not", okText: "Kaydet" });
      if (val === null) return;
      try {
        var res = await api("/api/batches/" + encodeURIComponent(bid) + "/notes", { notes: String(val) });
        if (EVAL_DATA && EVAL_BATCH === bid) {
          EVAL_DATA.batch.notes = (res && res.notes !== undefined) ? res.notes : String(val);
          renderEval(true);
        }
        toast("Parti notu güncellendi");
        refreshState({ silent: true });
      } catch (err) { toast("Not kaydedilemedi: " + err.message, true); }
    });
  });
  function applyBatchToBuilder(b) {
    if (!b) return;
    if (!b.axes) { toast("Bu parti eksen ayarı taşımıyor (CSV partisi)", true); return; }
    setAxesInputs(b.axes);
    if (b.mode && $("b-mode")) $("b-mode").value = b.mode;
    if (b.seed !== null && b.seed !== undefined && $("b-seed")) $("b-seed").value = String(b.seed);
    if ($("b-label")) $("b-label").value = (b.label || "") ? (b.label + " (kopya)") : "";
    if ($("b-notes")) $("b-notes").value = b.notes || "";
    var key = (b.meta && b.meta.def_key) || "";
    if (key && $("b-def-key") && optionExists($("b-def-key"), key)) $("b-def-key").value = key;
    var opts = b.options || {};
    if (opts.use_twin_commands !== undefined && opts.use_twin_commands !== null && $("b-opt-twins")) {
      $("b-opt-twins").checked = !!opts.use_twin_commands;
    }
    var sp = Number(opts.cruise_speedup);
    if (isNum(sp) && sp > 0 && $("b-opt-speedup")) $("b-opt-speedup").value = String(sp);
    renderDefInfo();
    updateEstimateLocal();
    switchTab("builder", { noLoad: true });
    toast("Parti ayarları oluşturucuya yüklendi — etiketi değiştirip üretebilirsiniz");
  }
  $("e-clone").addEventListener("click", function () {
    if (EVAL_DATA && EVAL_DATA.batch) applyBatchToBuilder(EVAL_DATA.batch);
    else toast("Önce bir parti değerlendirin", true);
  });
  $("e-rca").addEventListener("click", function (ev) {
    var t = ev.target;
    var b = t.closest ? t.closest("button[data-rca]") : null;
    if (b) {
      var tag = b.getAttribute("data-rca");
      toggleEvalQuick({ kind: "rca", key: tag, label: "RCA: " + (RCA_TR[tag] || tag) });
      return;
    }
    var rb = t.closest ? t.closest(".barrow[data-reason]") : null;
    if (rb) {
      var r = rb.getAttribute("data-reason");
      toggleEvalQuick({ kind: "reason", key: r, label: "Sebep: " + r });
    }
  });
  $("e-rca").addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var rb = ev.target.closest ? ev.target.closest(".barrow[data-reason]") : null;
    if (!rb) return;
    ev.preventDefault();
    var r = rb.getAttribute("data-reason");
    toggleEvalQuick({ kind: "reason", key: r, label: "Sebep: " + r });
  });
  $("e-outcomes").addEventListener("click", function (ev) {
    var el = ev.target.closest ? ev.target.closest("[data-ofilter]") : null;
    if (!el) return;
    applyEvalSelectFilter(el.getAttribute("data-ofilter"), el.getAttribute("data-oval"));
  });
  $("e-outcomes").addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var el = ev.target.closest ? ev.target.closest("[data-ofilter]") : null;
    if (!el) return;
    ev.preventDefault();
    applyEvalSelectFilter(el.getAttribute("data-ofilter"), el.getAttribute("data-oval"));
  });
  $("e-breakdown").addEventListener("click", function (ev) {
    var tr = ev.target.closest ? ev.target.closest("tr[data-bd-key]") : null;
    if (!tr) return;
    toggleEvalQuick({
      kind: "bucket", dim: tr.getAttribute("data-bd-dim"), key: tr.getAttribute("data-bd-key"),
      label: tr.getAttribute("data-bd-label")
    });
  });
  $("e-breakdown").addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var tr = ev.target.closest ? ev.target.closest("tr[data-bd-key]") : null;
    if (!tr) return;
    ev.preventDefault();
    toggleEvalQuick({
      kind: "bucket", dim: tr.getAttribute("data-bd-dim"), key: tr.getAttribute("data-bd-key"),
      label: tr.getAttribute("data-bd-label")
    });
  });

  /* --------------------------------------------------------- dışa aktarma (F03) */
  function compareRow(a, b, dl, key, av, bv) {
    if (isNum(dl[key])) return dl[key];
    return (isNum(av) && isNum(bv)) ? bv - av : null;
  }
  async function handleExport(kind) {
    if (kind === "telemetry") {
      if (!SELECTED_JOB) { toast("Önce bir işin detayını açın (seçili iş yok)", true); return; }
      window.open(telemetryCsvUrl(SELECTED_JOB), "_blank");
      toast("Telemetri CSV yeni sekmede açılıyor (iş #" + SELECTED_JOB + ")");
      return;
    }
    if (kind === "json") {
      if (!EVAL_DATA) { toast("Önce bir parti değerlendirin", true); return; }
      var bid = (EVAL_DATA.batch && EVAL_DATA.batch.batch_id) || EVAL_BATCH || "parti";
      downloadText("degerlendirme_" + safeFile(bid) + ".json", JSON.stringify(EVAL_DATA, null, 2),
        "application/json;charset=utf-8");
      toast("Değerlendirme JSON indirildi");
      return;
    }
    if (kind === "breakdown") {
      if (!EVAL_BREAKDOWN || !EVAL_BREAKDOWN.dimensions || !EVAL_BREAKDOWN.dimensions.length) {
        toast("Kırılım verisi yok", true); return;
      }
      var h1 = ["boyut", "boyut_etiketi", "kova", "n", "degerlendirilen", "tam_basari", "yari_basari",
        "basarisiz", "tam_basari_orani", "ort_max_g", "agirlikli_tam_basari"];
      var r1 = [];
      EVAL_BREAKDOWN.dimensions.forEach(function (dim) {
        (dim.buckets || []).forEach(function (b) {
          r1.push([dim.dimension || "", dim.label || "", b.key, b.n, b.evaluated, b.full_success,
            b.partial_success, b.failure, b.full_success_rate, b.avg_max_g, b.weighted_full_success_rate]);
        });
      });
      downloadText("kirilim_" + safeFile(EVAL_BATCH || "parti") + ".csv", toCsv(h1, r1));
      toast(nf(r1.length, 0) + " kırılım satırı CSV olarak indirildi");
      return;
    }
    if (kind === "compare") {
      if (!COMPARE || COMPARE.a !== EVAL_BATCH || !COMPARE.data) {
        toast("Önce 'Karşılaştır' düğmesiyle bir karşılaştırma yapın", true); return;
      }
      var d = COMPARE.data, a = d.a || {}, b = d.b || {}, dl = d.deltas || {};
      var h2 = ["metrik", "A", "B", "fark_B_minus_A"];
      var r2 = [
        ["degerlendirilen", a.evaluated, b.evaluated, compareRow(a, b, dl, "evaluated", a.evaluated, b.evaluated)],
        ["tam_basari_orani", a.full_success_rate, b.full_success_rate,
          compareRow(a, b, dl, "full_success_rate", a.full_success_rate, b.full_success_rate)],
        ["yari_basari_orani", a.partial_success_rate, b.partial_success_rate,
          compareRow(a, b, dl, "partial_success_rate", a.partial_success_rate, b.partial_success_rate)],
        ["kaza_orani", a.crash_rate, b.crash_rate, compareRow(a, b, dl, "crash_rate", a.crash_rate, b.crash_rate)],
        ["max_g_p99", a.max_g_p99, b.max_g_p99, compareRow(a, b, dl, "max_g_p99", a.max_g_p99, b.max_g_p99)],
        ["ort_max_g", a.avg_max_g, b.avg_max_g, compareRow(a, b, dl, "avg_max_g", a.avg_max_g, b.avg_max_g)]
      ];
      downloadText("karsilastirma_" + safeFile(COMPARE.a) + "_vs_" + safeFile(COMPARE.b) + ".csv", toCsv(h2, r2));
      toast("Karşılaştırma CSV indirildi");
      return;
    }
    if (kind === "jobs") {
      if (!EVAL_BATCH) { toast("Önce bir parti seçin", true); return; }
      var f = readEvalFilters();
      var all = await fetchAllBatchJobs(EVAL_BATCH, f, null);
      var quick = EVAL_QUICK;
      if (quick) all = all.filter(function (j) { return quickMatch(j, quick); });
      var h3 = ["id", "batch_id", "scenario_id", "label", "status", "outcome", "max_g", "attempts",
        "max_attempts", "priority", "reused", "infra_failure", "cancel_requested", "wall_s",
        "failure_reasons", "error", "worker_id", "created_at", "started_at", "finished_at", "updated_at"];
      var r3 = [];
      for (var i = 0; i < all.length; i++) {
        var j = all[i] || {};
        r3.push([j.id, j.batch_id, j.scenario_id, j.label, j.status, j.outcome, j.max_g, j.attempts,
          j.max_attempts, j.priority, j.reused ? 1 : 0, j.infra_failure ? 1 : 0, j.cancel_requested ? 1 : 0,
          j.wall_s, reasonList(j).join("; "), j.error, j.worker_id, j.created_at, j.started_at,
          j.finished_at, j.updated_at]);
      }
      downloadText("isler_" + safeFile(EVAL_BATCH) + ".csv", toCsv(h3, r3));
      toast(nf(r3.length, 0) + " iş CSV olarak indirildi");
    }
  }
  $("e-export-menu").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-export]") : null;
    if (!btn) return;
    var kind = btn.getAttribute("data-export");
    var menu = $("e-export-menu");
    if (menu) menu.open = false;
    busyRun(btn, "export-" + kind, async function () {
      try { await handleExport(kind); } catch (err) { toast("Dışa aktarma başarısız: " + err.message, true); }
    });
  });

  /* --------------------------------------------------------- terim sözlüğü (F13) */
  function openGlossaryDrawer() {
    var d = $("glossary-drawer");
    if (!d) return;
    d.hidden = false;
    try { d.focus(); } catch (e) { /* yok */ }
  }
  function closeGlossaryDrawer() {
    var d = $("glossary-drawer");
    if (d) d.hidden = true;
  }
  $("e-help").addEventListener("click", function () {
    if ($("glossary-drawer").hidden) openGlossaryDrawer(); else closeGlossaryDrawer();
  });
  $("glossary-close").addEventListener("click", closeGlossaryDrawer);

  /* ============================================================ İŞ DETAYI 2.0 (F04) */
  function flatten(obj, prefix, out) {
    out = out || [];
    if (obj === null || obj === undefined) { out.push([prefix, "—"]); return out; }
    if (typeof obj !== "object") { out.push([prefix, String(obj)]); return out; }
    if (Array.isArray(obj)) {
      if (!obj.length) { out.push([prefix, "[]"]); return out; }
      if (typeof obj[0] !== "object" || obj[0] === null) {
        out.push([prefix, obj.join(", ")]); return out;
      }
      for (var i = 0; i < obj.length; i++) out.push([prefix + "[" + i + "]", JSON.stringify(obj[i])]);
      return out;
    }
    var keys = Object.keys(obj);
    for (var k = 0; k < keys.length; k++) {
      flatten(obj[keys[k]], prefix ? (prefix + "." + keys[k]) : keys[k], out);
    }
    return out;
  }
  function openDetailDrawer() {
    var card = $("e-detail-card");
    if (!card) return;
    card.hidden = false;
    try {
      card.scrollTop = 0;
      if (card.focus) card.focus();
      if (card.scrollIntoView) card.scrollIntoView({ block: "nearest" });
    } catch (e) { /* yok */ }
  }
  function closeDetail(skipHash) {
    DETAIL_SEQ++;
    SELECTED_JOB = null;
    CURRENT_JOB = null;
    var card = $("e-detail-card");
    if (card) card.hidden = true;
    hideHoverBox();
    TEL = { data: null, jobId: null, series: [], tIdx: -1, zoom: null, hoverT: null,
      hoverX: 0, hoverY: 0, drag: null };
    if ($("d-legend")) $("d-legend").innerHTML = "";
    if (!skipHash) updateHash();
    renderEvalRows();
    renderQueueRows();
  }
  function clearDetailContent() {
    if ($("d-title")) $("d-title").textContent = "yükleniyor…";
    if ($("d-infra")) $("d-infra").innerHTML = "";
    if ($("d-timeline")) $("d-timeline").innerHTML = '<tr><td class="muted">yükleniyor…</td></tr>';
    if ($("d-scenario")) $("d-scenario").innerHTML = "";
    if ($("d-summary")) $("d-summary").textContent = "";
    if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = "";
    if ($("d-legend")) $("d-legend").innerHTML = "";
    if ($("d-tel-src")) $("d-tel-src").textContent = "";
    if ($("d-busy-msg")) $("d-busy-msg").textContent = "";
    if ($("d-hover")) $("d-hover").hidden = true;
    ["d-retry", "d-cancel", "d-open-batch", "d-delete"].forEach(function (id) {
      if ($(id)) $(id).hidden = true;
    });
    TEL = { data: null, jobId: null, series: [], tIdx: -1, zoom: null, hoverT: null,
      hoverX: 0, hoverY: 0, drag: null };
    drawTelemetryBlank();
  }
  function jobTimelineHtml(job) {
    var rows = "";
    rows += kvRow("Oluşturuldu", fmtTime(job.created_at));
    if (job.started_at) {
      var wait = (isNum(job.created_at) && isNum(job.started_at)) ?
        Math.max(0, job.started_at - job.created_at) : null;
      rows += kvRow("Engine aldı (başladı)", fmtTime(job.started_at) +
        (wait !== null ? " · kuyrukta bekleme " + dur(wait) : ""));
    } else if (job.status === "pending") {
      rows += kvRow("Engine aldı", "henüz alınmadı (bekliyor)");
    }
    if (job.finished_at) {
      var runS = isNum(job.wall_s) ? job.wall_s :
        ((isNum(job.started_at) && isNum(job.finished_at)) ? Math.max(0, job.finished_at - job.started_at) : null);
      rows += kvRow("Bitti", fmtTime(job.finished_at) + (runS !== null ? " · koşu " + dur(runS) : ""));
    } else if (isNum(job.wall_s)) {
      rows += kvRow("Koşu süresi", dur(job.wall_s));
    } else if (job.status === "running") {
      rows += kvRow("Bitti", "henüz koşuyor");
    }
    rows += kvRow("Son güncelleme", fmtTime(job.updated_at));
    rows += kvRow("Deneme", job.attempts + " / " + job.max_attempts);
    rows += kvRow("Worker", job.worker_id || "—");
    rows += kvRow("Reuse", job.reused ? "evet (önceden koşulmuş sonuç)" : "hayır");
    if (job.cancel_requested) {
      rows += kvRow("İptal istendi", "evet" + (job.status === "running" ? " — motor parçayı bitirince uygular" : ""));
    }
    return rows;
  }
  function renderJobDetail(job) {
    CURRENT_JOB = job;
    var title = "#" + job.id + " · " + job.scenario_id + " · " + trOf("status", job.status) +
      (job.outcome ? " / " + trOf("outcome", job.outcome) : "");
    if ($("d-title")) {
      $("d-title").textContent = title;
      $("d-title").title = "#" + job.id + " · " + job.status + (job.outcome ? " / " + job.outcome : "");
    }
    if ($("d-infra")) $("d-infra").innerHTML = infraBadge(job);
    var terminal = job.status === "done" || job.status === "failed" || job.status === "canceled";
    if ($("d-retry")) {
      $("d-retry").hidden = !(canWrite() && (job.status === "failed" || job.status === "canceled"));
    }
    if ($("d-cancel")) {
      $("d-cancel").hidden = !(canWrite() && (job.status === "pending" || job.status === "running"));
      $("d-cancel").textContent = job.status === "running" ? "⏹ İptal iste" : "⏹ İptal";
    }
    if ($("d-delete")) $("d-delete").hidden = !(canDelete() && terminal);
    if ($("d-open-batch")) {
      var showOpen = !!(job.batch_id && job.batch_id !== EVAL_BATCH);
      $("d-open-batch").hidden = !showOpen;
      $("d-open-batch").setAttribute("data-batch", job.batch_id || "");
    }
    if ($("d-tel-csv")) {
      $("d-tel-csv").hidden = !terminal;
      if (terminal) $("d-tel-csv").href = telemetryCsvUrl(job.id);
    }
    if ($("d-timeline")) $("d-timeline").innerHTML = jobTimelineHtml(job);
    var flat = flatten(job.scenario, "", []);
    var kv = "";
    for (var i = 0; i < flat.length; i++) kv += kvRow(flat[i][0], flat[i][1]);
    kv += kvRow("durum", trEnum("status", job.status) + " · deneme " + job.attempts + "/" +
      job.max_attempts + " · öncelik " + job.priority);
    kv += kvRow("outcome", job.outcome ? trEnum("outcome", job.outcome) : "—");
    kv += kvRow("altyapı", job.infra_failure ?
      "evet — watchdog/istisna düşmesi olabilir (max_g 0, failure_reasons boş)" : "hayır");
    if (job.cancel_requested && job.status === "running") {
      kv += kvRow("iptal", "istendi — motor parçayı bitirince uygular");
    }
    kv += kvRow("olasılık (probability)", job.probability === null || job.probability === undefined ?
      "—" : fmt(job.probability, 6));
    kv += kvRow("parti", job.batch_id + " · etiket: " + (job.label || "—") +
      (job.notes ? " · not: " + job.notes : ""));
    kv += kvRow("worker / run_dir", (job.worker_id || "—") + " · " + (job.run_dir || "—"));
    if (job.error) kv += kvRow("hata", job.error);
    if (job.failure_reasons && job.failure_reasons.length) {
      kv += kvRow("başarısızlık sebepleri", job.failure_reasons.join(", "));
    }
    if (job.max_g !== null && job.max_g !== undefined) kv += kvRow("max G", fmt(job.max_g, 2));
    if ($("d-scenario")) $("d-scenario").innerHTML = kv;
    if ($("d-summary")) {
      $("d-summary").textContent = job.summary ? JSON.stringify(job.summary, null, 2) :
        "(özet yok — iş henüz tamamlanmadı)";
    }
  }
  async function selectJob(id, opts) {
    id = Number(id);
    if (!isFinite(id)) return;
    SELECTED_JOB = id;
    var seq = ++DETAIL_SEQ;
    renderEvalRows();
    renderQueueRows();
    openDetailDrawer();
    clearDetailContent();
    updateHash();
    try {
      var d = await api("/api/jobs/" + id);
      if (SELECTED_JOB !== id || seq !== DETAIL_SEQ) return;
      var job = d && d.job;
      if (!job) throw new Error("iş kaydı boş");
      renderJobDetail(job);
      var terminal = job.status === "done" || job.status === "failed" || job.status === "canceled";
      if (!terminal) {
        var why = job.status === "pending" ?
          "İş henüz bekliyor: engine aldığında ve tamamlandığında telemetri (motor --telemetry ile koştuysa) burada çizilir." :
          "İş şu an koşuyor: tamamlandığında telemetri (motor --telemetry ile koştuysa) burada çizilir.";
        if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = why;
        drawTelemetryBlank();
        return;
      }
      if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = "yükleniyor…";
      try {
        var tel = await api("/api/jobs/" + id + "/telemetry");
        if (SELECTED_JOB !== id || seq !== DETAIL_SEQ) return;
        setupTelemetry(job, tel);
      } catch (err) {
        if (SELECTED_JOB !== id || seq !== DETAIL_SEQ) return;
        var msg2;
        if (err.status === 404) {
          msg2 = job.status === "done" ?
            "Telemetri dosyası yok (motor --telemetry bayrağıyla koşulmamış olabilir; dosya henüz yazılmamış da olabilir)." :
            "İş " + trOf("status", job.status) + " olduğu için telemetri dosyası yok (kısmi telemetri kaydedilmemiş).";
        } else {
          msg2 = "Telemetri alınamadı: " + err.message;
        }
        if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = msg2;
        drawTelemetryBlank();
      }
    } catch (err) {
      if (SELECTED_JOB !== id || seq !== DETAIL_SEQ) return;
      toast("İş detayı alınamadı: " + err.message, true);
      if ($("d-title")) $("d-title").textContent = "#" + id + " (alınamadı)";
      if ($("d-scenario")) {
        $("d-scenario").innerHTML = '<tr><td class="errlist" colspan="2">' + esc(err.message) + "</td></tr>";
      }
      if ($("d-timeline")) $("d-timeline").innerHTML = "";
      if ($("d-summary")) $("d-summary").textContent = "";
      if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = "";
      drawTelemetryBlank();
    }
  }
  $("d-close").addEventListener("click", function () { closeDetail(); });
  $("d-copy").addEventListener("click", function () {
    if (!CURRENT_JOB) { toast("Kopyalanacak iş yok", true); return; }
    copyText(JSON.stringify(CURRENT_JOB, null, 2), "İş kaydı JSON olarak kopyalandı");
  });
  $("d-copy-id").addEventListener("click", function () {
    if (!CURRENT_JOB) { toast("Kopyalanacak iş yok", true); return; }
    copyText("#" + CURRENT_JOB.id + " " + CURRENT_JOB.scenario_id, "İş kimliği kopyalandı");
  });
  $("d-open-batch").addEventListener("click", function () {
    var bid = CURRENT_JOB && CURRENT_JOB.batch_id;
    if (bid) openBatchInEval(bid, { keepDetail: true });
  });
  $("d-retry").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "d-retry", async function () {
      if (!CURRENT_JOB) return;
      var id = CURRENT_JOB.id;
      try {
        await api("/api/jobs/" + id + "/retry", {});
        toast("İş #" + id + " yeniden kuyruğa alındı");
        if (SELECTED_JOB === id) await selectJob(id);
        refreshAfterJobChange();
      } catch (err) { toast(err.message, true); }
    });
  });
  $("d-cancel").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "d-cancel", async function () {
      if (!CURRENT_JOB) return;
      var id = CURRENT_JOB.id;
      var running = CURRENT_JOB.status === "running";
      var ok = await uiConfirm("İş #" + id + " iptal edilsin mi?" +
        (running ? "\nİş şu an koşuyor: iptal istenir, motor parçayı bitirince uygular." : ""),
        { title: "İşi iptal et", okText: "İptal et", danger: true });
      if (!ok) return;
      try {
        var cres = await api("/api/jobs/" + id + "/cancel", {});
        if (cres && cres.status === "cancel_requested") toast("İptal istendi — motor parçayı bitirince uygular");
        else if (cres && cres.status === "canceled") toast("İptal edildi");
        else toast("İş #" + id + " iptal edildi");
        if (SELECTED_JOB === id) await selectJob(id);
        refreshAfterJobChange();
      } catch (err) { toast(err.message, true); }
    });
  });
  $("d-delete").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "d-delete", async function () {
      if (!CURRENT_JOB) return;
      var id = CURRENT_JOB.id;
      var terminal = CURRENT_JOB.status === "done" || CURRENT_JOB.status === "failed" ||
        CURRENT_JOB.status === "canceled";
      if (!terminal) { toast("Yalnız bitmiş (done/failed/canceled) işler silinebilir", true); return; }
      var ok = await uiConfirm("İş #" + id + " (" + CURRENT_JOB.scenario_id + ") kalıcı olarak silinsin mi?\nBu işlem geri alınamaz.",
        { title: "İşi sil", okText: "Sil", danger: true });
      if (!ok) return;
      try {
        await api("/api/jobs/" + id, undefined, "DELETE");
        toast("İş #" + id + " silindi");
        closeDetail();
        refreshAfterJobChange();
      } catch (err) { toast("İş silinemedi: " + err.message, true); }
    });
  });

  /* --------------------------------------------------------- telemetri grafiği (F14) */
  var TEL_LABELS = {
    t_s: "t (sn)", alt_ft: "İrtifa (ft)", alt_m: "İrtifa (m)", agl_ft: "AGL (ft)", agl_m: "AGL (m)",
    vc_kt: "Hız (kt)", nz: "Yük faktörü nz (g)", pitch_deg: "Pitch (°)", roll_deg: "Roll (°)",
    yaw_deg: "Yaw (°)", alpha_deg: "Hücum açısı α (°)", beta_deg: "Yan kayma β (°)", mach: "Mach",
    vs_fps: "Dikey hız (ft/sn)", gamma_deg: "Uçuş yolu açısı γ (°)"
  };
  function seriesLabel(name) {
    if (TEL_LABELS[name]) return TEL_LABELS[name];
    if (/_ft$/.test(name)) return name.replace(/_ft$/, " (ft)");
    if (/_m$/.test(name)) return name.replace(/_m$/, " (m)");
    if (/_kt$/.test(name)) return name.replace(/_kt$/, " (kt)");
    if (/_deg$/.test(name)) return name.replace(/_deg$/, " (°)");
    if (/_fps$/.test(name)) return name.replace(/_fps$/, " (ft/sn)");
    return name;
  }
  function analyzeTelemetry(data) {
    var cols = (data && data.columns) || [];
    var rows = (data && data.rows) || [];
    var numeric = {};
    for (var c = 0; c < cols.length; c++) {
      var num = 0, nonNull = 0;
      for (var r = 0; r < rows.length && r < 200; r++) {
        var v = rows[r][c];
        if (v === null || v === undefined) continue;
        nonNull++;
        if (typeof v === "number" && isFinite(v)) num++;
      }
      if (nonNull > 0 && num >= Math.ceil(nonNull * 0.6)) numeric[cols[c]] = true;
    }
    var tIdx = cols.indexOf("t_s");
    if (tIdx < 0 || !numeric[cols[tIdx]]) {
      tIdx = -1;
      for (var k = 0; k < cols.length; k++) if (numeric[cols[k]]) { tIdx = k; break; }
    }
    var series = [], colorI = 0;
    for (var i = 0; i < cols.length; i++) {
      if (i === tIdx || !numeric[cols[i]]) continue;
      series.push({ idx: i, name: cols[i], color: TEL_COLORS[colorI % TEL_COLORS.length] });
      colorI++;
    }
    return { cols: cols, rows: rows, numeric: numeric, tIdx: tIdx, series: series };
  }
  function pickDefaultSeries(series) {
    var pref = ["alt_ft", "alt_m", "agl_ft", "agl_m", "vc_kt", "nz"];
    var active = {}, found = 0, altChosen = false;
    for (var p = 0; p < pref.length; p++) {
      for (var i = 0; i < series.length; i++) {
        if (series[i].name !== pref[p]) continue;
        if ((pref[p] === "alt_ft" || pref[p] === "alt_m")) {
          if (altChosen) continue;
          altChosen = true;
        }
        active[series[i].idx] = true;
        found++;
      }
    }
    if (!found && series.length) active[series[0].idx] = true;
    return active;
  }
  function activeTelemetrySeries() {
    var out = [];
    for (var i = 0; i < TEL.series.length; i++) if (TEL.active[TEL.series[i].idx]) out.push(TEL.series[i]);
    return out;
  }
  function telemetryInfo(data) {
    var rows = data.rows || [], total = isNum(data.total) ? data.total : rows.length;
    var stride = isNum(data.stride) ? data.stride : 1;
    var parts = [];
    parts.push(nf(rows.length, 0) + " / " + nf(total, 0) + " satır");
    parts.push("seyreltme: " + (stride > 1 ? "her " + nf(stride, 0) + ". satır" : "yok (1)"));
    parts.push("kaynak: " + (data.compressed ? ".csv.gz (sıkıştırılmış)" : ".csv"));
    parts.push("kolonlar: " + (data.columns || []).join(", "));
    return parts.join(" · ");
  }
  function chartCtx(cv) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = cv.clientWidth || 600, h = cv.clientHeight || 340;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    var ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return { ctx: ctx, w: w, h: h };
  }
  function drawTelemetryBlank() {
    var cv = $("d-chart");
    if (!cv || !cv.getContext) return;
    try {
      var c = chartCtx(cv);
      c.ctx.fillStyle = "#3a4a63";
      c.ctx.font = "12px 'Segoe UI', system-ui, sans-serif";
      c.ctx.fillText("telemetri grafiği", 12, 22);
    } catch (e) { /* tuval yok */ }
  }
  /* drawTelemetry: çizer ve neden bilgisini döndürür → {ok, reason, hover} (H46) */
  function drawTelemetry(data, view) {
    var cv = $("d-chart");
    if (!cv || !cv.getContext) return { ok: false, reason: "grafik tuvali yok" };
    if (!data || !Array.isArray(data.columns) || !Array.isArray(data.rows) || !data.rows.length) {
      return { ok: false, reason: "telemetri verisi yok" };
    }
    var info = analyzeTelemetry(data);
    var rows = info.rows;
    if (info.tIdx < 0) return { ok: false, reason: "sayısal zaman kolonu (t_s) bulunamadı" };
    if (rows.length < 2) {
      return { ok: false, reason: "yetersiz satır (" + rows.length + " nokta; grafik için en az 2)" };
    }
    if (!info.series.length) return { ok: false, reason: "sayısal telemetri kolonu bulunamadı" };
    var activeMap = (view && view.active) ? view.active : pickDefaultSeries(info.series);
    var panels = [];
    for (var i = 0; i < info.series.length; i++) if (activeMap[info.series[i].idx]) panels.push(info.series[i]);
    if (!panels.length) return { ok: false, reason: "hiç seri seçili değil (legend'den seri açın)" };
    var tIdx = info.tIdx;
    var tMin = Infinity, tMax = -Infinity, r;
    for (r = 0; r < rows.length; r++) {
      var tv = rows[r][tIdx];
      if (isNum(tv)) { if (tv < tMin) tMin = tv; if (tv > tMax) tMax = tv; }
    }
    if (!isFinite(tMin)) return { ok: false, reason: "zaman kolonunda sayısal değer yok" };
    if (!(tMax > tMin)) tMax = tMin + 1;
    var fullLo = tMin, fullHi = tMax, lo = fullLo, hi = fullHi;
    var z = view && view.zoom;
    if (z && isNum(z.lo) && isNum(z.hi) && z.hi > z.lo) {
      lo = Math.max(fullLo, z.lo); hi = Math.min(fullHi, z.hi);
      if (!(hi > lo)) { lo = fullLo; hi = fullHi; }
    }
    var c = chartCtx(cv), ctx = c.ctx, w = c.w, h = c.h;
    ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
    var mL = 64, mR = 14, mT = 8, mB = 22, gap = 12;
    var plotW = Math.max(10, w - mL - mR);
    var n = panels.length;
    var ph = Math.max(20, (h - mT - mB - gap * (n - 1)) / n);
    function X(t) { return mL + ((t - lo) / (hi - lo)) * plotW; }
    var hover = null, hoverIdx = -1;
    if (view && isNum(view.hoverT)) {
      var best = Infinity;
      for (r = 0; r < rows.length; r++) {
        var tt = rows[r][tIdx];
        if (!isNum(tt)) continue;
        var dd = Math.abs(tt - view.hoverT);
        if (dd < best) { best = dd; hoverIdx = r; }
      }
      if (hoverIdx >= 0) {
        var ht = rows[hoverIdx][tIdx];
        if (!isNum(ht) || ht < lo || ht > hi) hoverIdx = -1;
      }
    }
    for (var k = 0; k < n; k++) {
      var p = panels[k];
      var top = mT + k * (ph + gap), bot = top + ph;
      var vMin = Infinity, vMax = -Infinity;
      for (r = 0; r < rows.length; r++) {
        var t1 = rows[r][tIdx];
        if (!isNum(t1) || t1 < lo || t1 > hi) continue;
        var vv = rows[r][p.idx];
        if (isNum(vv)) { if (vv < vMin) vMin = vv; if (vv > vMax) vMax = vv; }
      }
      if (!isFinite(vMin)) {
        for (r = 0; r < rows.length; r++) {
          var vv2 = rows[r][p.idx];
          if (isNum(vv2)) { if (vv2 < vMin) vMin = vv2; if (vv2 > vMax) vMax = vv2; }
        }
      }
      if (!isFinite(vMin)) { vMin = 0; vMax = 1; }
      if (vMax - vMin < 1e-9) vMax = vMin + 1;
      var padV = (vMax - vMin) * 0.08;
      vMin -= padV; vMax += padV;
      var Y = makeY(top, ph, vMin, vMax);
      ctx.strokeStyle = "rgba(70,90,125,0.35)"; ctx.lineWidth = 1;
      for (var g = 0; g <= 2; g++) {
        var gy = top + (ph * g / 2), gv = vMax - (vMax - vMin) * g / 2;
        ctx.beginPath(); ctx.moveTo(mL, gy); ctx.lineTo(w - mR, gy); ctx.stroke();
        ctx.fillStyle = "#7f96b5"; ctx.textAlign = "right"; ctx.textBaseline = "middle";
        ctx.fillText(nf(gv, Math.abs(gv) >= 100 ? 0 : 1), mL - 5, gy);
      }
      ctx.fillStyle = p.color; ctx.textAlign = "left"; ctx.textBaseline = "top";
      ctx.fillText(seriesLabel(p.name), mL + 4, top + 2);
      ctx.save();
      ctx.beginPath(); ctx.rect(mL, top, plotW, ph); ctx.clip();
      ctx.strokeStyle = p.color; ctx.lineWidth = 1.8;
      ctx.beginPath();
      var started = false;
      for (r = 0; r < rows.length; r++) {
        var t2 = rows[r][tIdx], v2 = rows[r][p.idx];
        if (!isNum(t2) || !isNum(v2)) { started = false; continue; }
        if (!started) { ctx.moveTo(X(t2), Y(v2)); started = true; } else { ctx.lineTo(X(t2), Y(v2)); }
      }
      ctx.stroke();
      ctx.restore();
      if (hoverIdx >= 0) {
        var hx = X(rows[hoverIdx][tIdx]);
        var hv = rows[hoverIdx][p.idx];
        ctx.strokeStyle = "rgba(255,209,102,0.55)"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(hx, top); ctx.lineTo(hx, bot); ctx.stroke();
        if (isNum(hv)) {
          ctx.fillStyle = p.color;
          ctx.beginPath(); ctx.arc(hx, Y(hv), 3, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
    if (hoverIdx >= 0) {
      var ht2 = rows[hoverIdx][tIdx];
      hover = { t: ht2, idx: hoverIdx, values: [] };
      for (var q = 0; q < panels.length; q++) {
        hover.values.push({
          name: panels[q].name, label: seriesLabel(panels[q].name),
          value: rows[hoverIdx][panels[q].idx], color: panels[q].color
        });
      }
      var hx2 = X(ht2);
      ctx.strokeStyle = "rgba(255,209,102,0.55)"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(hx2, mT); ctx.lineTo(hx2, h - mB); ctx.stroke();
    }
    ctx.fillStyle = "#5d7290"; ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillText("t = " + nf(lo, 1) + " sn", mL, h - 16);
    ctx.textAlign = "center";
    ctx.fillText("t = " + nf((lo + hi) / 2, 1) + " sn", mL + plotW / 2, h - 16);
    ctx.textAlign = "right";
    ctx.fillText("t = " + nf(hi, 1) + " sn", w - mR, h - 16);
    return { ok: true, reason: "", hover: hover, lo: lo, hi: hi };
  }
  function makeY(top, ph, vMin, vMax) {
    var bot = top + ph, span = vMax - vMin;
    return function (v) { return bot - ((v - vMin) / span) * ph; };
  }
  function hideHoverBox() {
    var el = $("d-hover");
    if (el) el.hidden = true;
  }
  function showHover(hover, mx, my) {
    var el = $("d-hover"), wrap = el && el.parentNode;
    if (!el) return;
    var html = "<b>t = " + esc(nf(hover.t, 2)) + " sn</b>";
    for (var i = 0; i < hover.values.length; i++) {
      var v = hover.values[i];
      html += '<br><span style="color:' + v.color + '">&#9632;</span> ' + esc(v.label) +
        ": <b>" + esc(fmt(v.value, 2)) + "</b>";
    }
    el.innerHTML = html;
    el.hidden = false;
    if (wrap && wrap.clientWidth) {
      var bw = el.offsetWidth || 190, bh = el.offsetHeight || 70;
      var x = Math.min(Math.max(4, mx + 12), Math.max(4, wrap.clientWidth - bw - 4));
      var y = Math.min(Math.max(4, my + 12), Math.max(4, wrap.clientHeight - bh - 4));
      el.style.left = x + "px";
      el.style.top = y + "px";
    }
  }
  function renderTelemetry() {
    var data = TEL.data;
    if (!data) { drawTelemetryBlank(); hideHoverBox(); return; }
    var act = activeTelemetrySeries();
    var cv = $("d-chart");
    if (cv) cv.style.height = Math.max(260, act.length * 70 + 56) + "px";
    var res;
    try {
      res = drawTelemetry(data, { active: TEL.active, zoom: TEL.zoom, hoverT: TEL.hoverT });
    } catch (e) {
      res = { ok: false, reason: "çizim hatası: " + e.message };
    }
    if (!res.ok) {
      if ($("d-telemetry-msg")) {
        $("d-telemetry-msg").textContent = "Grafik çizilemedi: " + res.reason + " · " + telemetryInfo(data);
      }
      hideHoverBox();
      return;
    }
    if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = telemetryInfo(data);
    if (res.hover && TEL.hoverT !== null && TEL.hoverT !== undefined) {
      showHover(res.hover, TEL.hoverX, TEL.hoverY);
    } else {
      hideHoverBox();
    }
  }
  function setupTelemetry(job, tel) {
    if (!tel || !Array.isArray(tel.columns) || !Array.isArray(tel.rows)) {
      if ($("d-telemetry-msg")) $("d-telemetry-msg").textContent = "Telemetri yanıtı geçersiz.";
      drawTelemetryBlank();
      return;
    }
    TEL.data = tel;
    TEL.jobId = job ? job.id : null;
    TEL.zoom = null;
    TEL.hoverT = null;
    TEL.drag = null;
    var info = analyzeTelemetry(tel);
    TEL.tIdx = info.tIdx;
    TEL.series = info.series;
    TEL.active = pickDefaultSeries(info.series);
    if ($("d-tel-src")) {
      var stride = isNum(tel.stride) ? tel.stride : 1;
      $("d-tel-src").textContent = (tel.compressed ? ".csv.gz (sıkıştırılmış)" : ".csv") +
        (stride > 1 ? " · seyreltme 1/" + nf(stride, 0) : "");
    }
    renderTelemetryLegend();
    renderTelemetry();
  }
  function renderTelemetryLegend() {
    var host = $("d-legend");
    if (!host) return;
    var series = TEL.series || [];
    if (!series.length) { host.innerHTML = '<span class="muted">sayısal kolon yok</span>'; return; }
    var html = "";
    for (var i = 0; i < series.length; i++) {
      var s = series[i];
      var on = !!TEL.active[s.idx];
      html += '<label class="lg" title="Seriyi aç/kapat: ' + esc(s.name) + '"><input type="checkbox" data-telcol="' +
        s.idx + '"' + (on ? " checked" : "") + '><span style="color:' + s.color + '">&#9632;</span> ' +
        esc(seriesLabel(s.name)) + "</label>";
    }
    host.innerHTML = html;
  }
  $("d-legend").addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    var col = t.getAttribute("data-telcol");
    if (col === null) return;
    var idx = Number(col);
    if (t.checked) TEL.active[idx] = true; else delete TEL.active[idx];
    renderTelemetry();
  });
  function chartMouse(ev) {
    var cv = $("d-chart");
    var rect = (cv && cv.getBoundingClientRect) ? cv.getBoundingClientRect() :
      { left: 0, top: 0, width: 600, height: 340 };
    return {
      x: ev.clientX - (rect.left || 0), y: ev.clientY - (rect.top || 0),
      w: rect.width || (cv && cv.clientWidth) || 600, h: rect.height || (cv && cv.clientHeight) || 340
    };
  }
  function telemetryRange() {
    if (!TEL.data) return null;
    var info = analyzeTelemetry(TEL.data);
    if (info.tIdx < 0) return null;
    var tMin = Infinity, tMax = -Infinity, rows = info.rows;
    for (var r = 0; r < rows.length; r++) {
      var tv = rows[r][info.tIdx];
      if (isNum(tv)) { if (tv < tMin) tMin = tv; if (tv > tMax) tMax = tv; }
    }
    if (!isFinite(tMin)) return null;
    if (!(tMax > tMin)) tMax = tMin + 1;
    var lo = tMin, hi = tMax;
    if (TEL.zoom && isNum(TEL.zoom.lo) && isNum(TEL.zoom.hi) && TEL.zoom.hi > TEL.zoom.lo) {
      lo = Math.max(tMin, TEL.zoom.lo); hi = Math.min(tMax, TEL.zoom.hi);
      if (!(hi > lo)) { lo = tMin; hi = tMax; }
    }
    return { fullLo: tMin, fullHi: tMax, lo: lo, hi: hi };
  }
  function timeAtChartX(x) {
    var rg = telemetryRange();
    if (!rg) return null;
    var cv = $("d-chart");
    var w = (cv && cv.clientWidth) || 600;
    var mL = 64, mR = 14, plotW = Math.max(10, w - mL - mR);
    if (x < mL || x > w - mR) return null;
    return {
      t: rg.lo + ((x - mL) / plotW) * (rg.hi - rg.lo), lo: rg.lo, hi: rg.hi,
      fullLo: rg.fullLo, fullHi: rg.fullHi, plotW: plotW, mL: mL, mR: mR, w: w
    };
  }
  function zoomTelemetry(factor) {
    var rg = telemetryRange();
    if (!rg) return;
    var full = rg.fullHi - rg.fullLo, span = rg.hi - rg.lo;
    var newSpan = Math.max(full * 0.002, Math.min(full, span * factor));
    var mid = (rg.lo + rg.hi) / 2;
    var lo = mid - newSpan / 2, hi = mid + newSpan / 2;
    if (lo < rg.fullLo) { lo = rg.fullLo; hi = lo + newSpan; }
    if (hi > rg.fullHi) { hi = rg.fullHi; lo = hi - newSpan; }
    TEL.zoom = (newSpan >= full * 0.999) ? null : { lo: lo, hi: hi };
    TEL.hoverT = null;
    renderTelemetry();
  }
  function panTelemetry(frac) {
    var rg = telemetryRange();
    if (!rg) return;
    var full = rg.fullHi - rg.fullLo, span = rg.hi - rg.lo;
    if (span >= full * 0.999) return;
    var dt = frac * span;
    var lo = rg.lo + dt, hi = rg.hi + dt;
    if (lo < rg.fullLo) { lo = rg.fullLo; hi = lo + span; }
    if (hi > rg.fullHi) { hi = rg.fullHi; lo = hi - span; }
    TEL.zoom = { lo: lo, hi: hi };
    TEL.hoverT = null;
    renderTelemetry();
  }
  $("d-chart").addEventListener("mousemove", function (ev) {
    if (!TEL.data || TEL.drag) return;
    var m = chartMouse(ev);
    var tx = timeAtChartX(m.x);
    if (!tx) {
      TEL.hoverT = null; TEL.hoverX = m.x; TEL.hoverY = m.y;
      renderTelemetry();
      return;
    }
    TEL.hoverT = tx.t; TEL.hoverX = m.x; TEL.hoverY = m.y;
    renderTelemetry();
  });
  $("d-chart").addEventListener("mouseleave", function () {
    if (TEL.drag) return;
    TEL.hoverT = null;
    renderTelemetry();
  });
  $("d-chart").addEventListener("mousedown", function (ev) {
    if (!TEL.data) return;
    var tx = timeAtChartX(chartMouse(ev).x);
    if (!tx) return;
    TEL.drag = {
      x: ev.clientX, origLo: tx.lo, origHi: tx.hi, fullLo: tx.fullLo, fullHi: tx.fullHi, plotW: tx.plotW
    };
    TEL.hoverT = null;
    var cv = $("d-chart");
    if (cv) cv.style.cursor = "grabbing";
    if (ev.preventDefault) ev.preventDefault();
  });
  window.addEventListener("mousemove", function (ev) {
    if (!TEL.drag || !TEL.data) return;
    var d = TEL.drag;
    var span = d.origHi - d.origLo;
    if (span >= (d.fullHi - d.fullLo) * 0.999) return;
    var dx = ev.clientX - d.x;
    var dt = -(dx / Math.max(10, d.plotW)) * span;
    var lo = d.origLo + dt, hi = d.origHi + dt;
    if (lo < d.fullLo) { lo = d.fullLo; hi = lo + span; }
    if (hi > d.fullHi) { hi = d.fullHi; lo = hi - span; }
    TEL.zoom = { lo: lo, hi: hi };
    renderTelemetry();
  });
  window.addEventListener("mouseup", function () {
    if (!TEL.drag) return;
    TEL.drag = null;
    var cv = $("d-chart");
    if (cv) cv.style.cursor = "";
    if (TEL.data) renderTelemetry();
  });
  $("d-chart").addEventListener("wheel", function (ev) {
    if (!TEL.data) return;
    var m = chartMouse(ev);
    var tx = timeAtChartX(m.x);
    if (!tx) return;
    if (ev.preventDefault) ev.preventDefault();
    var span = tx.hi - tx.lo, full = tx.fullHi - tx.fullLo;
    var factor = ev.deltaY < 0 ? 0.8 : 1.25;
    var newSpan = Math.max(full * 0.002, Math.min(full, span * factor));
    var ratio = Math.min(0.999, Math.max(0.001, (m.x - tx.mL) / tx.plotW));
    var anchor = tx.lo + ratio * span;
    var lo = anchor - ratio * newSpan, hi = lo + newSpan;
    if (lo < tx.fullLo) { lo = tx.fullLo; hi = lo + newSpan; }
    if (hi > tx.fullHi) { hi = tx.fullHi; lo = hi - newSpan; }
    TEL.zoom = (newSpan >= full * 0.999) ? null : { lo: lo, hi: hi };
    TEL.hoverT = null;
    renderTelemetry();
  }, { passive: false });
  $("d-chart").addEventListener("dblclick", function () {
    if (!TEL.data) return;
    TEL.zoom = null;
    TEL.hoverT = null;
    renderTelemetry();
  });
  $("d-chart").addEventListener("keydown", function (ev) {
    if (!TEL.data) return;
    var handled = true;
    if (ev.key === "+" || ev.key === "=") zoomTelemetry(0.8);
    else if (ev.key === "-" || ev.key === "_") zoomTelemetry(1.25);
    else if (ev.key === "0") { TEL.zoom = null; TEL.hoverT = null; renderTelemetry(); }
    else if (ev.key === "ArrowLeft") panTelemetry(-0.15);
    else if (ev.key === "ArrowRight") panTelemetry(0.15);
    else handled = false;
    if (handled && ev.preventDefault) ev.preventDefault();
  });
  $("d-tel-reset").addEventListener("click", function () {
    TEL.zoom = null;
    TEL.hoverT = null;
    renderTelemetry();
  });
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      resizeTimer = null;
      if (TEL.data && $("e-detail-card") && !$("e-detail-card").hidden) renderTelemetry();
    }, 120);
  });

  /* ============================================================ KUYRUK (F01) */
  function readQueueFilters() {
    return {
      status: $("q-status") ? ($("q-status").value || "") : "",
      outcome: $("q-outcome") ? ($("q-outcome").value || "") : "",
      batch: $("q-batch") ? ($("q-batch").value || "") : "",
      infra: $("q-infra") ? ($("q-infra").value || "") : "",
      reused: $("q-reused") ? ($("q-reused").value || "") : "",
      search: $("q-search") ? ($("q-search").value || "").trim() : ""
    };
  }
  function queueSelectedIds() {
    var jobs = QUEUE_ROWS || [], out = [];
    for (var i = 0; i < jobs.length; i++) if (QUEUE_SEL[jobs[i].id]) out.push(jobs[i].id);
    return out;
  }
  function renderQueueBulk() {
    var bar = $("q-bulk");
    if (!bar) return;
    var ids = queueSelectedIds();
    bar.hidden = !(ids.length > 0 && canWrite());
    if ($("q-bulk-info")) $("q-bulk-info").textContent = nf(ids.length, 0) + " iş seçildi";
    if ($("q-bulk-retry")) $("q-bulk-retry").disabled = !ids.length || !!INFLIGHT["q-bulk-retry"];
    if ($("q-bulk-cancel")) $("q-bulk-cancel").disabled = !ids.length || !!INFLIGHT["q-bulk-cancel"];
    var host = $("q-table");
    if (!host) return;
    var all = host.querySelector("input[data-qselall]");
    if (all) {
      var boxes = host.querySelectorAll("input[data-qsel]");
      var n = 0;
      for (var i = 0; i < boxes.length; i++) if (boxes[i].checked) n++;
      all.checked = boxes.length > 0 && n === boxes.length;
      all.indeterminate = n > 0 && n < boxes.length;
    }
  }
  function updateQueuePager() {
    var total = isNum(QUEUE_PAGE.total) ? QUEUE_PAGE.total : 0;
    var limit = QUEUE_PAGE.limit || 100;
    var offset = QUEUE_PAGE.offset || 0;
    var pages = evalPageCount(total, limit);
    var page = Math.floor(offset / limit) + 1;
    if (page > pages) page = pages;
    var busy = !!QUEUE_PAGE.loading && !QUEUE_PAGE.silent;
    var atFirst = offset <= 0, atLast = (offset + limit) >= total;
    if ($("q-first")) $("q-first").disabled = busy || atFirst;
    if ($("q-prev")) $("q-prev").disabled = busy || atFirst;
    if ($("q-next")) $("q-next").disabled = busy || atLast;
    if ($("q-last")) $("q-last").disabled = busy || atLast;
    if ($("q-page-info")) {
      $("q-page-info").textContent = "Sayfa " + page + " / " + pages + " · " + nf(total, 0) + " iş";
    }
    if ($("q-pagesize") && String(QUEUE_PAGE.limit) !== String($("q-pagesize").value)) {
      $("q-pagesize").value = String(QUEUE_PAGE.limit);
    }
  }
  function renderQueueRows() {
    var table = $("q-table");
    if (!table) return;
    var jobs = QUEUE_ROWS || [];
    var total = isNum(QUEUE_PAGE.total) ? QUEUE_PAGE.total : jobs.length;
    var offset = QUEUE_PAGE.offset || 0;
    var html = '<thead><tr><th><input type="checkbox" data-qselall aria-label="Bu sayfadaki tüm işleri seç"></th>' +
      '<th class="num">#</th><th>parti</th><th>scenario_id</th><th>etiket</th><th>durum</th>' +
      '<th>outcome</th><th class="num">max G</th><th class="num">deneme</th><th class="num">öncelik</th>' +
      '<th>worker</th><th>hata / sebepler</th><th>güncelleme</th><th>işlemler</th></tr></thead><tbody>';
    if (QUEUE_ERR) {
      html += '<tr class="errrow"><td colspan="14">&#9888; ' + esc(QUEUE_ERR) +
        (jobs.length ? " — önceki satırlar korunuyor." : "") + "</td></tr>";
    }
    if (!jobs.length && !QUEUE_ERR) {
      html += '<tr><td colspan="14" class="muted">Bu filtreye uyan iş yok.</td></tr>';
    }
    for (var i = 0; i < jobs.length; i++) {
      var j = jobs[i];
      var act = "";
      if (canWrite()) {
        if (j.status === "failed" || j.status === "canceled") {
          act += '<button class="btn small" data-qa="retry" data-id="' + esc(j.id) + '" type="button"' +
            disAttr("qact-retry-" + j.id) + ' title="Yeniden kuyruğa al">&#8635; dene</button> ';
        }
        if (j.status === "pending") {
          act += '<button class="btn small" data-qa="cancel" data-id="' + esc(j.id) + '" type="button"' +
            disAttr("qact-cancel-" + j.id) + ' title="İptal et">&#9209; iptal</button> ';
        } else if (j.status === "running") {
          act += '<button class="btn small" data-qa="cancel" data-id="' + esc(j.id) + '" type="button"' +
            disAttr("qact-cancel-" + j.id) + ' title="İptal iste">&#9209; iptal iste</button> ';
        }
      }
      var terminal = j.status === "done" || j.status === "failed" || j.status === "canceled";
      if (canDelete() && terminal) {
        act += '<button class="btn small danger" data-qa="delete" data-id="' + esc(j.id) + '" type="button"' +
          disAttr("qact-delete-" + j.id) + ' title="İşi sil">&#128465;</button> ';
      }
      act += '<button class="btn small" data-qa="detay" data-id="' + esc(j.id) + '" type="button">detay</button>';
      var reasonTxt = j.error || (j.failure_reasons || []).join(", ") || "";
      var checked = QUEUE_SEL[j.id] ? " checked" : "";
      html += '<tr class="click' + (SELECTED_JOB === j.id ? " sel" : "") + '" data-qjob="' + esc(j.id) +
        '" tabindex="0"><td><input type="checkbox" data-qsel="' + esc(j.id) + '"' + checked +
        ' aria-label="İş #' + esc(j.id) + ' seç"></td><td class="num">' + esc(j.id) + '</td><td class="mono">' +
        esc(j.batch_id) + '</td><td class="mono">' + esc(j.scenario_id) + '</td><td class="ellip" title="' +
        esc(j.label || "") + '">' + esc(j.label || "") + "</td><td>" + statusCell(j) + "</td><td>" +
        badgeOutcome(j.outcome) + '</td><td class="num">' + fmt(j.max_g, 2) + '</td><td class="num">' +
        esc(j.attempts) + " / " + esc(j.max_attempts) + '</td><td class="num">' + esc(j.priority) +
        "</td><td>" + esc(j.worker_id || "—") + '</td><td class="ellip" title="' + esc(reasonTxt) + '">' +
        esc(reasonTxt) + '</td><td title="' + esc(fmtTime(j.updated_at)) + '">' + fmtTime(j.updated_at) +
        "</td><td>" + act + "</td></tr>";
    }
    setHtmlIfChanged(table, html + "</tbody>");
    var qc = $("q-count");
    if (qc) {
      if (QUEUE_PAGE.loading && !QUEUE_PAGE.silent && !jobs.length) qc.textContent = "yükleniyor…";
      else if (QUEUE_ERR) qc.textContent = "kuyruk alınamadı" + (jobs.length ? " (önceki satırlar)" : "");
      else if (jobs.length) qc.textContent = (offset + 1) + "–" + (offset + jobs.length) + " / " + nf(total, 0) + " iş";
      else qc.textContent = "0 / " + nf(total, 0) + " iş";
    }
    updateQueuePager();
    renderQueueBulk();
  }
  async function loadQueue(opts) {
    if (!ME) return;
    var seq = ++QUEUE_SEQ;
    var silent = !!(opts && opts.silent);
    var f = readQueueFilters();
    var params = ["limit=" + encodeURIComponent(QUEUE_PAGE.limit),
      "offset=" + encodeURIComponent(QUEUE_PAGE.offset), "order=desc"];
    if (f.status) params.push("status=" + encodeURIComponent(f.status));
    if (f.outcome) params.push("outcome=" + encodeURIComponent(f.outcome));
    if (f.batch) params.push("batch_id=" + encodeURIComponent(f.batch));
    if (f.infra !== "") params.push("infra_failure=" + encodeURIComponent(f.infra));
    if (f.reused !== "") params.push("reused=" + encodeURIComponent(f.reused));
    if (f.search) params.push("search=" + encodeURIComponent(f.search));
    QUEUE_PAGE.silent = silent;
    QUEUE_PAGE.loading = true;
    if (!silent) {
      if ($("q-count")) $("q-count").textContent = "yükleniyor…";
      updateQueuePager();
    }
    try {
      var res = await api("/api/jobs?" + params.join("&"));
      if (seq !== QUEUE_SEQ) return;
      QUEUE_PAGE.loading = false;
      var jobs = (res && res.jobs) || [];
      var total = (res && isNum(res.total)) ? res.total : jobs.length;
      if (QUEUE_PAGE.offset > 0 && QUEUE_PAGE.offset >= total) {
        QUEUE_PAGE.offset = Math.max(0, (evalPageCount(total, QUEUE_PAGE.limit) - 1) * QUEUE_PAGE.limit);
        return loadQueue(opts);
      }
      QUEUE_ROWS = jobs;
      QUEUE_PAGE.total = total;
      QUEUE_ERR = null;
      var keep = {};
      for (var i = 0; i < jobs.length; i++) if (QUEUE_SEL[jobs[i].id]) keep[jobs[i].id] = true;
      QUEUE_SEL = keep;
      renderQueueRows();
    } catch (err) {
      if (seq !== QUEUE_SEQ) return;
      QUEUE_PAGE.loading = false;
      QUEUE_ERR = "Kuyruk alınamadı: " + err.message;
      toastOnce("queue-" + err.status + "-" + err.message, QUEUE_ERR, true);
      renderQueueRows(); /* önceki satırlar korunur */
    }
  }
  function gotoQueuePage(off) {
    var pages = evalPageCount(QUEUE_PAGE.total, QUEUE_PAGE.limit);
    var maxOff = (pages - 1) * QUEUE_PAGE.limit;
    var target = Math.max(0, Math.min(maxOff, off));
    if (target === QUEUE_PAGE.offset) return;
    QUEUE_PAGE.offset = target;
    QUEUE_SEL = {};
    QUEUE_ERR = null;
    loadQueue();
  }
  function reloadQueueFromFilters() {
    QUEUE_PAGE.offset = 0;
    QUEUE_SEL = {};
    QUEUE_ERR = null;
    loadQueue();
  }
  $("q-table").addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    if (t.hasAttribute("data-qselall")) {
      var boxes = $("q-table").querySelectorAll("input[data-qsel]");
      for (var i = 0; i < boxes.length; i++) {
        boxes[i].checked = t.checked;
        var id = Number(boxes[i].getAttribute("data-qsel"));
        if (t.checked) QUEUE_SEL[id] = true; else delete QUEUE_SEL[id];
      }
      renderQueueBulk();
      return;
    }
    if (t.hasAttribute("data-qsel")) {
      var jid = Number(t.getAttribute("data-qsel"));
      if (t.checked) QUEUE_SEL[jid] = true; else delete QUEUE_SEL[jid];
      renderQueueBulk();
    }
  });
  $("q-table").addEventListener("click", function (ev) {
    var target = ev.target;
    if (target && target.getAttribute && target.getAttribute("data-qsel") !== null) return;
    var btn = target.closest ? target.closest("button[data-qa]") : null;
    if (btn) {
      var id = Number(btn.getAttribute("data-id")), act = btn.getAttribute("data-qa");
      if (act === "detay") { selectJob(id); return; }
      if (act === "retry") {
        busyRun(btn, "qact-retry-" + id, async function () {
          try {
            await api("/api/jobs/" + id + "/retry", {});
            toast("İş #" + id + " yeniden kuyruğa alındı");
            if (SELECTED_JOB === id) selectJob(id);
            refreshAfterJobChange();
          } catch (err) { toast(err.message, true); }
        });
      } else if (act === "cancel") {
        busyRun(btn, "qact-cancel-" + id, async function () {
          var row = null;
          for (var i = 0; i < (QUEUE_ROWS || []).length; i++) if (QUEUE_ROWS[i].id === id) row = QUEUE_ROWS[i];
          var running = !!(row && row.status === "running");
          var okc = await uiConfirm("İş #" + id + " iptal edilsin mi?" +
            (running ? "\nİş koşuyor: iptal istenir, motor parçayı bitirince uygular." : ""),
            { title: running ? "İptal iste" : "İşi iptal et", okText: running ? "İptal iste" : "İptal et",
              danger: true });
          if (!okc) return;
          try {
            var cres = await api("/api/jobs/" + id + "/cancel", {});
            if (cres && cres.status === "cancel_requested") toast("İptal istendi — motor parçayı bitirince uygular");
            else if (cres && cres.status === "canceled") toast("İptal edildi");
            else toast("İş #" + id + " iptal edildi");
            if (SELECTED_JOB === id) selectJob(id);
            refreshAfterJobChange();
          } catch (err) { toast(err.message, true); }
        });
      } else if (act === "delete") {
        busyRun(btn, "qact-delete-" + id, async function () {
          var row2 = null;
          for (var i = 0; i < (QUEUE_ROWS || []).length; i++) if (QUEUE_ROWS[i].id === id) row2 = QUEUE_ROWS[i];
          if (row2 && !(row2.status === "done" || row2.status === "failed" || row2.status === "canceled")) {
            toast("Yalnız bitmiş (done/failed/canceled) işler silinebilir", true);
            return;
          }
          var ok = await uiConfirm("İş #" + id + " kalıcı olarak silinsin mi?\nBu işlem geri alınamaz.",
            { title: "İşi sil", okText: "Sil", danger: true });
          if (!ok) return;
          try {
            await api("/api/jobs/" + id, undefined, "DELETE");
            toast("İş #" + id + " silindi");
            if (SELECTED_JOB === id) closeDetail();
            refreshAfterJobChange();
          } catch (err) { toast("İş silinemedi: " + err.message, true); }
        });
      }
      return;
    }
    var tr = target.closest ? target.closest("tr[data-qjob]") : null;
    if (!tr) return;
    selectJob(Number(tr.getAttribute("data-qjob")));
  });
  $("q-table").addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var t = ev.target;
    if (t && t.tagName && (t.tagName === "INPUT" || t.tagName === "BUTTON" ||
        t.tagName === "SELECT" || t.tagName === "A")) return;
    var tr = t.closest ? t.closest("tr[data-qjob]") : null;
    if (!tr) return;
    ev.preventDefault();
    selectJob(Number(tr.getAttribute("data-qjob")));
  });
  ["q-status", "q-outcome", "q-batch", "q-infra", "q-reused"].forEach(function (id) {
    var el = $(id);
    if (el) el.addEventListener("change", reloadQueueFromFilters);
  });
  var queueSearchTimer = null;
  $("q-search").addEventListener("input", function () {
    if (queueSearchTimer) clearTimeout(queueSearchTimer);
    queueSearchTimer = setTimeout(function () {
      queueSearchTimer = null;
      reloadQueueFromFilters();
    }, 250);
  });
  $("q-refresh").addEventListener("click", function (ev) {
    busyRun(ev.currentTarget, "q-refresh", async function () {
      await refreshState({ silent: true });
      await loadQueue();
    });
  });
  $("q-retry-all").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "q-retry-all", async function () {
      var c = (STATE && STATE.queue && STATE.queue.counts) || {};
      var n = (c.failed || 0) + (c.canceled || 0);
      if (!n) { toast("Kuyrukta hatalı/iptal iş yok", true); return; }
      var ok = await uiConfirm("Tüm partilerdeki " + nf(n, 0) +
        " hatalı/iptal iş yeniden kuyruğa alınsın mı?", { title: "Tümünü yeniden dene", okText: "Yeniden dene" });
      if (!ok) return;
      try {
        var r = await api("/api/queue/retry-failed", {});
        toast(nf(r && isNum(r.retried) ? r.retried : 0, 0) + " iş yeniden kuyruğa alındı");
        refreshAfterJobChange();
      } catch (err) { toast(err.message, true); }
    });
  });
  $("q-prev").addEventListener("click", function () { gotoQueuePage(QUEUE_PAGE.offset - QUEUE_PAGE.limit); });
  $("q-next").addEventListener("click", function () { gotoQueuePage(QUEUE_PAGE.offset + QUEUE_PAGE.limit); });
  $("q-first").addEventListener("click", function () { gotoQueuePage(0); });
  $("q-last").addEventListener("click", function () {
    gotoQueuePage((evalPageCount(QUEUE_PAGE.total, QUEUE_PAGE.limit) - 1) * QUEUE_PAGE.limit);
  });
  $("q-pagesize").addEventListener("change", function () {
    QUEUE_PAGE.limit = Math.max(1, Math.trunc(Number($("q-pagesize").value) || 100));
    QUEUE_PAGE.offset = 0;
    QUEUE_SEL = {};
    QUEUE_ERR = null;
    loadQueue();
  });
  $("q-bulk-retry").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "q-bulk-retry", async function () {
      var done = await runBulkJobs("retry", QUEUE_ROWS || [], QUEUE_SEL);
      if (done) { QUEUE_SEL = {}; renderQueueRows(); refreshAfterJobChange(); }
    });
  });
  $("q-bulk-cancel").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    busyRun(btn, "q-bulk-cancel", async function () {
      var done = await runBulkJobs("cancel", QUEUE_ROWS || [], QUEUE_SEL);
      if (done) { QUEUE_SEL = {}; renderQueueRows(); refreshAfterJobChange(); }
    });
  });
  $("q-bulk-clear").addEventListener("click", function () {
    QUEUE_SEL = {};
    var boxes = $("q-table").querySelectorAll("input[data-qsel]");
    for (var i = 0; i < boxes.length; i++) boxes[i].checked = false;
    renderQueueBulk();
  });

  /* ============================================================ BAŞLATMA + GİRİŞ */
  function initToken() {
    try {
      var qs = null;
      if (typeof URLSearchParams !== "undefined") qs = new URLSearchParams(location.search || "");
      if (qs && qs.get("token")) {
        TOKEN = qs.get("token");
        try { sessionStorage.setItem("evo_admin_token", TOKEN); } catch (e) { /* yok */ }
        qs.delete("token");
        var rest = qs.toString();
        history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + (location.hash || ""));
      } else if (!TOKEN) {
        try { TOKEN = sessionStorage.getItem("evo_admin_token") || ""; } catch (e2) { TOKEN = ""; }
      }
    } catch (e3) { /* yoksay */ }
  }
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
      if (err.data && err.data.auth_required) {
        requireLogin();
        return false;
      }
      if (err.status === 401) {
        ME = null;
        applyRoleUi();
        showLogin(TOKEN ? "Token geçersiz; yeniden girin." : "Bu sunucu token modunda çalışıyor.", "token");
        return false;
      }
      toast("Oturum bilgisi alınamadı: " + err.message, true);
      return false;
    }
  }
  async function afterAuth() {
    var h = parseHash();
    var wantBatch = h.batch || null;
    var wantJob = h.job ? Number(h.job) : null;
    EVAL_BATCH = wantBatch;
    var tab = h.tab || (wantJob ? "eval" : "dash");
    if (TABS.indexOf(tab) < 0) tab = "dash";
    if (tab === "users" && !canAdmin()) tab = "dash";
    await loadDefaults();
    await refreshState();
    switchTab(tab, { noLoad: true });
    if (tab === "eval") {
      if (EVAL_BATCH) {
        if ($("e-batch") && optionExists($("e-batch"), EVAL_BATCH)) $("e-batch").value = EVAL_BATCH;
        await loadEval(EVAL_BATCH, false);
      } else {
        renderEval(false);
      }
      if (wantJob && isFinite(wantJob)) await selectJob(wantJob);
    } else if (tab === "queue") {
      await loadQueue();
      if (wantJob && isFinite(wantJob)) await selectJob(wantJob);
    } else if (tab === "users") {
      await loadUsers();
    } else if (tab === "builder") {
      updateEstimateLocal();
    } else if (wantJob && isFinite(wantJob)) {
      await selectJob(wantJob);
    }
    if (wantBatch && !EVAL_BATCH) {
      toastOnce("missing-batch-" + wantBatch, "Parti bulunamadı: " + wantBatch, true);
    }
  }
  async function submitLogin(ev) {
    if (ev) ev.preventDefault();
    if (LOGIN_MODE === "token") { submitTokenLogin(); return; }
    var userEl = $("login-user"), passEl = $("login-pass");
    var errEl = $("login-err"), btn = $("login-btn");
    if (btn && btn.disabled) return;
    var username = (userEl.value || "").trim(), password = passEl.value || "";
    if (errEl) errEl.textContent = "";
    if (!username || !password) {
      if (errEl) errEl.textContent = "Kullanıcı adı ve parola gerekli";
      return;
    }
    if (btn) btn.disabled = true;
    try {
      var r = await apiFetch("/api/login", { username: username, password: password }, "POST");
      if (!r.res.ok || !r.data || !r.data.ok) {
        if (errEl) errEl.textContent = (r.data && r.data.error) ? r.data.error : ("HTTP " + r.res.status);
        return;
      }
      passEl.value = "";
      if ($("login-pass")) $("login-pass").type = "password";
      if ($("login-show")) {
        $("login-show").textContent = "göster";
        $("login-show").setAttribute("aria-pressed", "false");
      }
      var meR = await apiFetch("/api/me");
      if (!meR.res.ok || !meR.data) {
        if (errEl) errEl.textContent = (meR.data && meR.data.error) ? meR.data.error : "Oturum doğrulanamadı";
        return;
      }
      ME = meR.data;
      applyRoleUi();
      try {
        await afterAuth(); /* H43: overlay gizlenmeden önce çalıştır */
      } catch (err2) {
        if (errEl) errEl.textContent = "Panel yüklenemedi: " + err2.message;
        toast("Panel yüklenemedi: " + err2.message, true);
        return;
      }
      if (errEl) errEl.textContent = "";
      $("login-overlay").hidden = true;
      toast("Giriş başarılı: " + (ME.username || ""));
    } catch (err) {
      if (errEl) errEl.textContent = "Giriş isteği başarısız: " + err.message;
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  async function submitTokenLogin() {
    var btn = $("login-token-btn"), errEl = $("login-err"), tokEl = $("login-token");
    if (btn && btn.disabled) return;
    var t = (tokEl.value || "").trim();
    if (!t) { if (errEl) errEl.textContent = "Token gerekli"; return; }
    if (btn) btn.disabled = true;
    var prev = TOKEN;
    TOKEN = t;
    try {
      var r = await apiFetch("/api/me");
      if (!r.res.ok || !r.data) {
        TOKEN = prev;
        if (errEl) errEl.textContent = (r.data && r.data.error) ? r.data.error : "Token doğrulanamadı";
        return;
      }
      try { sessionStorage.setItem("evo_admin_token", t); } catch (e) { /* yok */ }
      ME = r.data;
      applyRoleUi();
      try {
        await afterAuth();
      } catch (err2) {
        if (errEl) errEl.textContent = "Panel yüklenemedi: " + err2.message;
        toast("Panel yüklenemedi: " + err2.message, true);
        return;
      }
      if (errEl) errEl.textContent = "";
      if (tokEl) tokEl.value = "";
      $("login-overlay").hidden = true;
      toast("Token ile giriş yapıldı");
    } catch (err) {
      TOKEN = prev;
      if (errEl) errEl.textContent = "Giriş isteği başarısız: " + err.message;
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  $("login-form").addEventListener("submit", submitLogin);
  $("login-token-btn").addEventListener("click", function () { submitTokenLogin(); });
  $("login-token").addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); submitTokenLogin(); }
  });
  $("login-show").addEventListener("click", function () {
    var p = $("login-pass"), b = $("login-show");
    if (!p) return;
    var show = p.type === "password";
    p.type = show ? "text" : "password";
    b.textContent = show ? "gizle" : "göster";
    b.setAttribute("aria-pressed", show ? "true" : "false");
    try { p.focus(); } catch (e) { /* yok */ }
  });
  function capsCheck(ev) {
    var on = false;
    try { on = !!(ev.getModifierState && ev.getModifierState("CapsLock")); } catch (e) { on = false; }
    if ($("login-caps")) $("login-caps").hidden = !on;
  }
  $("login-pass").addEventListener("keyup", capsCheck);
  $("login-pass").addEventListener("keydown", capsCheck);
  $("login-overlay").addEventListener("keydown", function (ev) {
    trapFocus($("login-overlay"), ev);
  });
  $("btn-logout").addEventListener("click", function (ev) {
    var btn = ev.currentTarget;
    if (!ME) return;
    busyRun(btn, "btn-logout", async function () {
      if (!ME) return;
      if (ME.auth_mode === "token") {
        var okT = await uiConfirm("Token oturumu bu sekmede temizlensin mi?", { title: "Çıkış", okText: "Temizle" });
        if (!okT) return;
        TOKEN = "";
        try { sessionStorage.removeItem("evo_admin_token"); } catch (e) { /* yok */ }
        location.reload();
        return;
      }
      var ok = await uiConfirm("Oturum kapatılsın mı?", { title: "Çıkış", okText: "Çıkış yap" });
      if (!ok) return;
      try {
        await fetch("/api/logout", { method: "POST", headers: apiHeaders({}), credentials: "same-origin" });
      } catch (e) { /* ağ hatasında da sayfayı yenile */ }
      location.reload();
    });
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (ev.defaultPrevented) return;
    if ($("login-overlay") && !$("login-overlay").hidden) return;
    if ($("modal") && !$("modal").hidden) { closeModal(null); return; }
    if ($("e-detail-card") && !$("e-detail-card").hidden) { closeDetail(); return; }
    if ($("audit-drawer") && !$("audit-drawer").hidden) { closeAuditDrawer(); return; }
    if ($("glossary-drawer") && !$("glossary-drawer").hidden) { closeGlossaryDrawer(); return; }
  });
  setInterval(function () {
    if (!ME) return;
    if (!$("auto-refresh").checked) return;
    if (document.hidden) return;
    refreshState({ silent: true });
    if (ACTIVE_TAB === "eval" && EVAL_BATCH) loadEval(EVAL_BATCH, true, true);
    if (ACTIVE_TAB === "queue") loadQueue({ silent: true });
  }, 3000);
  (async function init() {
    initToken();
    updateSessionPill();
    setInterval(updateSessionPill, 1000);
    var ok = await loadMe();
    if (!ok) return;
    try {
      await afterAuth();
    } catch (err) {
      if ($("login-err")) $("login-err").textContent = "Panel yüklenemedi: " + err.message;
      toast("Panel yüklenemedi: " + err.message, true);
    }
  })();
})();
</script>
</body>
</html>
"""
