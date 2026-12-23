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

500 nesil ölçekleme (W10 ölçek): ``--from-chain <zincir_kökü>`` zincirdeki
``artifacts/gen*_run`` dizinlerini sayısal sıralayıp tek komutta birleştirir
(``--from-run`` ×N yerine; rapor/süre kayıtları kökten okunur); ``--step N``
her N. nesli (+ şampiyon/ilk/son) tutar. ``champion_flight.jsonl`` akışlı
seyreltilir (``_stream_real_series``: yalnız seçilen ``stride`` satırları +
şema sondası parse edilir; nokta seçimi eski yolla birebir aynıdır); ``--fast``
SHA-256 bütünlük taramasını atlar (varsayılan doğrular). ``--compact`` (60+
nesilde otomatik) ``surf``/``flight`` tekrarlarını ``#evo-surfs`` /
``#evo-flights`` sözlüklerine indirger (nesiller ``surf_ref``/``flight_ref``
taşır; JS ``g.surf || EVO_SURFS[g.surf_ref]``); ``--max-full-gens K`` çapalar
(şampiyon/promoted/ilk/son) + her k. nesil dışındakileri hafifletir
(500 nesilde dosya hedefi ≤ ~8 MB). ``--compact`` kapalıyken eski satır içi
biçim ve mevcut test pinleri aynen korunur.

Sahiplik: A9 (plan.md §14.2) — yazma hakkı yalnızca ``timelapse/`` klasöründe;
``--demo`` yalnızca gitignored ``artifacts/preview_a9/``, ``--from-run``
varsayılanı gitignored ``artifacts/preview_a9_real/`` altına yazar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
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

# ---- Koşum kökü yan dosyaları (şampiyon + 5-8. paneller) -------------------
_REPORT_NAME: str = "run_generations_report.json"
_AIRCRAFT_DEF_NAME: str = "aircraft_def.json"
_AUTOPILOT_DEF_NAME: str = "autopilot_def.json"
_DIFF_NAME: str = "evolution_diff.json"
_FLIGHT_SUMMARIES_NAME: str = "flight_summaries.json"

#: Şampiyon kartındaki kader etiketleri (evolution_diff actions[].fate).
_FATE_TR: dict[str, str] = {
    "applied": "uygulandı",
    "applied_gradient": "gradyan",
    "skipped": "atlandı",
    "pending": "bekliyor",
}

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

#: Otomatik tekilleştirme eşiği (W10 ölçek): bu sayıdan FAZLA nesilde
#: ``--compact`` verilmese bile surf/uçuş tekilleştirmesi örtük açılır.
_AUTO_COMPACT_GENS: int = 60

#: ``--max-full-gens`` hafif nesillerinde gerçek uçuş serisi nokta üst sınırı.
_LIGHT_REAL_MAX_POINTS: int = 48

#: Zincir kökündeki koşum dizini deseni: ``artifacts/gen<N>_run`` (sayısal sıralanır).
_CHAIN_RUN_RE: re.Pattern[str] = re.compile(r"^gen(\d+)_run$")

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
  main { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
         grid-auto-rows: 1fr; gap: 12px; padding: 12px 20px;
         align-items: stretch; }
  .panel { background: #141c2b; border: 1px solid #26324a; border-radius: 10px;
           padding: 10px 12px; min-height: 340px; min-width: 0;
           display: flex; flex-direction: column; }
  .panel h2 { margin: 0 0 8px; font-size: 14px; font-weight: 600;
              color: #9fb4d0; }
  .panel .where { float: right; font-size: 11px; color: #5d7290; }
  .panel > svg { width: 100%; height: auto; display: block; }
  .panel > .mermaid-view, .panel > .actions-list { flex: 1; }
  .panel .info { min-height: 16px; }
  .panel-info { line-height: 1.35; }
  #mesh-canvas, #champion-canvas { width: 100%; height: auto;
                 aspect-ratio: 560 / 330; display: block; background: #0b111c;
                 border-radius: 6px; cursor: grab; touch-action: none; }
  #mesh-canvas.dragging, #champion-canvas.dragging { cursor: grabbing; }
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
  .speed-box { display: inline-flex; align-items: center; gap: 6px;
               font-size: 12px; color: #9fb4d0; white-space: nowrap; }
  .speed-box[hidden] { display: none; }
  .speed-box label { color: #9fb4d0; font-size: 12px; }
  #speed-select { background: #101827; color: #ffd166;
                  border: 1px solid #33415e; border-radius: 6px;
                  padding: 4px 6px; font-size: 12px; cursor: pointer; }
  #speed-select:disabled { opacity: 0.5; cursor: default; }
  #speed-note { color: #8fa3bd; font-size: 11px; font-variant-numeric: tabular-nums; }
  #btn-play:focus-visible, #btn-play-mesh:focus-visible, #speed-select:focus-visible,
  .mesh-chip:focus-visible { outline: 2px solid #ffd166; outline-offset: 2px; }
  /* 5-8. paneller: ortak bilgi/lejant/aksiyon/çip satırları */
  .legend-row { display: flex; flex-wrap: wrap; gap: 4px 10px; margin: 4px 0 2px;
                font-size: 11px; color: #9fb4d0; font-variant-numeric: tabular-nums; }
  .lg-item { display: inline-flex; align-items: center; gap: 4px; }
  .lg-item i { display: inline-block; width: 10px; height: 3px; border-radius: 2px; }
  .actions-list { margin-top: 4px; font-size: 11px; color: #b9c7db;
                  overflow-y: auto; max-height: 150px; line-height: 1.45; }
  .act { padding: 1px 0; border-top: 1px solid #1e2940; }
  .act:first-child { border-top: 0; }
  .act code { color: #dbe4f0; font-size: 10px; }
  .fate { display: inline-block; font-size: 9px; padding: 0 5px; border-radius: 999px;
          border: 1px solid #33415e; margin-right: 4px; vertical-align: middle; }
  .fate-applied, .fate-applied_gradient { color: #34d399; border-color: #1f5a48; }
  .fate-skipped { color: #8fa3bd; }
  .fate-pending { color: #ffd166; border-color: #5a4a1e; }
  .reason-chips { display: flex; flex-wrap: wrap; gap: 4px 6px; margin-top: 4px; }
  .reason-chip { font-size: 10px; padding: 2px 7px; border-radius: 999px;
                 background: #2a1a1a; border: 1px solid #5a2a2a; color: #fca5a5;
                 font-variant-numeric: tabular-nums; }
  .reason-chip.rca { background: #101827; border-color: #33415e; color: #9fb4d0; }
  .reason-chip b { color: #ffffff; font-weight: 600; }
  .chips-empty { font-size: 11px; color: #6f83a0; }
  /* ---- 🏆 ŞAMPİYON bölümü (sayfanın en altı, tam genişlik) ---- */
  .champion { margin: 6px 20px 28px; padding: 16px 18px; border-radius: 12px;
              background: linear-gradient(135deg, #1a2438 0%, #141c2b 55%, #1c1a10 100%);
              border: 1px solid #6b5820; box-shadow: 0 8px 26px rgba(0, 0, 0, 0.35); }
  .champion[hidden] { display: none; }
  .champion h2 { margin: 0 0 6px; font-size: 21px; color: #ffd166;
                 display: flex; flex-wrap: wrap; align-items: baseline; gap: 12px; }
  .champion-tag { font-size: 16px; color: #ffffff; font-weight: 600; }
  .champion-src { font-size: 11px; color: #8fa3bd; font-weight: 400; }
  .champion-note { margin: 2px 0 10px; font-size: 12px; color: #c9b57a; }
  .champion-empty { margin: 4px 0 0; font-size: 12px; color: #8fa3bd; }
  .champion-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
                   gap: 16px; align-items: start; }
  .champion-canvas-wrap { min-width: 0; }
  .champion-right { min-width: 0; display: flex; flex-direction: column; gap: 10px; }
  .champion-tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
                    gap: 8px; }
  .c-tile { background: #0f1727; border: 1px solid #26324a; border-radius: 8px;
            padding: 8px 10px; min-width: 0; }
  .c-lab { display: block; font-size: 10px; text-transform: uppercase;
           letter-spacing: 0.04em; color: #8fa3bd; }
  .c-val { display: block; font-size: 19px; color: #ffd166; margin: 2px 0;
           font-variant-numeric: tabular-nums; }
  .c-sub { display: block; font-size: 10px; color: #7f93ae; line-height: 1.3; }
  .champion-block { background: #101827; border: 1px solid #26324a;
                    border-radius: 8px; padding: 8px 10px; }
  .champion-block h3 { margin: 0 0 6px; font-size: 12px; font-weight: 600;
                       color: #9fb4d0; text-transform: uppercase;
                       letter-spacing: 0.04em; }
  .champion-kv { list-style: none; margin: 0 0 6px; padding: 0;
                 display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
                 gap: 2px 12px; font-size: 12px; }
  .champion-kv li { display: flex; justify-content: space-between; gap: 8px;
                    border-bottom: 1px dashed #1e2940; padding: 1px 0; }
  .champion-kv span { color: #8fa3bd; }
  .champion-kv b { color: #dbe4f0; font-weight: 600; font-variant-numeric: tabular-nums; }
  .champion-line { margin: 4px 0 0; font-size: 11px; color: #a9b9cf;
                   line-height: 1.4; }
  .champion-gains { list-style: none; margin: 4px 0; padding: 0;
                    display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 11px; }
  .champion-gains code, .champion-actions code { color: #dbe4f0; font-size: 10px; }
  .champion-gains b { color: #34d399; }
  .champion-actions { list-style: none; margin: 4px 0 0; padding: 0;
                      font-size: 11px; color: #b9c7db; line-height: 1.5; }
  .champion-actions li { padding: 1px 0; }
  .champion-cmp { width: 100%; border-collapse: collapse; font-size: 11px;
                  font-variant-numeric: tabular-nums; }
  .champion-cmp th { text-align: left; color: #8fa3bd; font-weight: 600;
                     padding: 2px 4px; border-bottom: 1px solid #26324a; }
  .champion-cmp td { padding: 2px 4px; border-bottom: 1px dashed #1e2940;
                     color: #dbe4f0; }
  .champion-cmp td.delta { font-weight: 600; color: #9fb4d0; }
  .champion-cmp td.delta.up { color: #34d399; }
  .champion-cmp td.delta.down { color: #f87171; }
  @media (max-width: 1399px) { main { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 1099px) {
    .champion-grid { grid-template-columns: 1fr; }
    .champion-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 799px) {
    main { grid-template-columns: 1fr; }
    .champion-tiles { grid-template-columns: 1fr; }
    .champion-kv { grid-template-columns: 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    .mesh-chip, .mesh-node, .mesh-edge { transition: none; }
  }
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
    <h2>1 · 3D Jet Morfolojisi <span class="where">üst 1</span><span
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
      <button id="btn-play-mesh" type="button">▶ Oynat (0,6 sn/nesil)</button>
      <span id="mesh-chips">%%MESH_CHIPS%%</span>
    </div>
    <div class="legend"><span class="sw current"></span>Aktif nesil (3B yüzey)
      <span class="sw ghost"></span>Önceki nesil (hayalet)</div>
    <div id="mesh-info" class="info"></div>
  </section>
  <section class="panel" id="panel-graph">
    <h2>2 · Otopilot Mimari Evrimi <span class="where">üst 2</span><span
        class="ph-badge" id="badge-graph" hidden>yer tutucu — A2/A5 devrede
        olunca gerçek</span></h2>
    <div id="mermaid-view" class="mermaid-view"></div>
    <div id="mmd-store" hidden>%%MMD_ATTRS%%</div>
  </section>
  <section class="panel" id="panel-flight">
    <h2>3 · Temsili Görev Karşılaştırması <span class="where">üst 3</span></h2>
    <svg id="flight-svg" viewBox="0 0 460 280" role="img"
         aria-label="Şampiyon iniş eğrileri"></svg>
  </section>
  <section class="panel" id="panel-perf">
    <h2>4 · Performans ve Risk Eğrisi <span class="where">üst 4</span></h2>
    <svg id="perf-svg" viewBox="0 0 460 280" role="img"
         aria-label="Başarı ve max G eğrileri"></svg>
  </section>
  <section class="panel" id="panel-genome">
    <h2>5 · Morfoloji Genomu <span class="where">alt 1</span></h2>
    <svg id="genome-svg" viewBox="0 0 360 230" role="img"
         aria-label="Morfoloji genleri: açıklık, alan, taper, uç burulma, kamber"></svg>
    <div id="genome-info" class="info panel-info"></div>
  </section>
  <section class="panel" id="panel-gains">
    <h2>6 · Otopilot Kazançları <span class="where">alt 2</span></h2>
    <svg id="gains-svg" viewBox="0 0 360 190" role="img"
         aria-label="Otopilot kazanç değişimi (gen 0'a göre %)"></svg>
    <div id="gains-legend" class="legend-row"></div>
    <div id="gains-actions" class="actions-list"></div>
  </section>
  <section class="panel" id="panel-selection">
    <h2>7 · Seçim &amp; Skor <span class="where">alt 3</span></h2>
    <svg id="selection-svg" viewBox="0 0 360 230" role="img"
         aria-label="Aday skoru, eşleştirilmiş şampiyon skoru ve tam başarı"></svg>
    <div id="selection-info" class="info panel-info"></div>
  </section>
  <section class="panel" id="panel-outcomes">
    <h2>8 · Nedenler &amp; Uçuş Kalitesi <span class="where">alt 4</span></h2>
    <svg id="outcomes-svg" viewBox="0 0 360 220" role="img"
         aria-label="Nesil başına sonuç dağılımı (tam, kısmi, başarısız)"></svg>
    <div id="outcomes-info" class="info panel-info"></div>
    <div id="outcomes-reasons" class="reason-chips"></div>
  </section>
</main>
<footer class="controls">
  <button id="btn-play" type="button">Oynat</button>
  <label for="gen-slider">Nesil kaydırıcı:</label>
  <input id="gen-slider" type="range" min="0" max="%%GEN_MAX%%" step="1"
         value="0">
  <span id="gen-label">Gen —</span>
  <span id="speed-box" class="speed-box" hidden>
    <label for="speed-select">Hız</label>
    <select id="speed-select" aria-label="Oynatma hızı" disabled>
      <option value="0.5">0.5×</option>
      <option value="1" selected>1×</option>
      <option value="2">2×</option>
      <option value="4">4×</option>
    </select>
    <span id="speed-note" class="speed-note"></span>
  </span>
</footer>
%%CHAMPION_SECTION%%
<script id="evo-data" type="application/json">%%EVO_DATA%%</script>
<script id="evo-champion" type="application/json">%%CHAMPION_DATA%%</script>
<script id="evo-surfs" type="application/json">%%EVO_SURFS%%</script>
<script id="evo-flights" type="application/json">%%EVO_FLIGHTS%%</script>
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
  /* Şampiyon bilgisi (Python tarafından gömülür; yoksa null — bölüm gizli
     ya da "tahmini" işaretli gelir; JS her durumda çökmeden devam eder). */
  var CHAMP = null;
  try {
    var champDataEl = document.getElementById("evo-champion");
    if (champDataEl) CHAMP = JSON.parse(champDataEl.textContent || "null");
  } catch (err) { CHAMP = null; }
  /* --compact (W10 ölçek): tekilleştirilmiş yüzeyler ve demo uçuş eğrileri.
     Nesil girdisi gömülü "surf"/"flight" yerine "surf_ref"/"flight_ref"
     taşır; çözüm burada yapılır (g.surf || EVO_SURFS[g.surf_ref]).
     Etiket yoksa (eski HTML) sözlükler boş kalır, satır içi veri kullanılır. */
  var EVO_SURFS = {};
  try {
    var evoSurfsEl = document.getElementById("evo-surfs");
    if (evoSurfsEl) EVO_SURFS = JSON.parse(evoSurfsEl.textContent || "{}") || {};
  } catch (err) { EVO_SURFS = {}; }
  var EVO_FLIGHTS = {};
  try {
    var evoFlightsEl = document.getElementById("evo-flights");
    if (evoFlightsEl) EVO_FLIGHTS = JSON.parse(evoFlightsEl.textContent || "{}") || {};
  } catch (err) { EVO_FLIGHTS = {}; }
  function surfOf(g) {
    if (!g) return null;
    var surf = g.surf || EVO_SURFS[g.surf_ref];
    return (surf && surf.v && surf.v.length) ? surf : null;
  }
  function flightOf(g) {
    if (!g) return [];
    if (g.flight && g.flight.length) return g.flight;
    var shared = EVO_FLIGHTS[g.flight_ref];
    return shared || [];
  }
  var prefersReduced = false;
  try {
    prefersReduced = !!(window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  } catch (err) { prefersReduced = false; }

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
    if (num(ptsCount) && num(edgesCount) && (ptsCount > 0 || edgesCount > 0)) {
      parts.push("tel kafes " + ptsCount + " nokta/" + edgesCount + " kesim");
    }
    return parts.join(" · ");
  }
  /* Bilgi satırı için mesh özeti: --compact hafif nesillerde tel kafes dizileri
     gömülmez; meta alanları neslin genom özetinden türetilir (uydurma yok). */
  function meshInfoSource(gen, mesh) {
    if (mesh && (mesh.meta || meshPts(mesh).length)) return mesh;
    var gm = gen && gen.genome;
    if (gm && typeof gm === "object") {
      return {
        wing_span_m: gm.wing_span_m, wing_area_m2: gm.wing_area_m2,
        taper_ratio: gm.taper, twist_tip_deg: gm.tip_twist_deg,
        morph_genes: {
          camber: gm.camber, camber_pos: gm.camber_pos,
          thickness: gm.thickness, taper: gm.taper,
          tip_twist_deg: gm.tip_twist_deg
        }
      };
    }
    return mesh || {};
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
     yüzler + tüm nesiller için ortak sahne sınırları (tek ölçek, zıplama yok).
     buildScene3DFor kaynak nesil listesini parametre alır (şampiyon tuvali
     tek nesillik kendi sahnesini aynı fonksiyonla kurar). */
  function buildScene3DFor(sourceGens) {
    var minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9, minZ = 1e9, maxZ = -1e9;
    var gens = [];
    (sourceGens || []).forEach(function (g) {
      var surf = surfOf(g);
      if (!surf) { gens.push(null); return; }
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
    if (minX > maxX) return { gens: gens, bounds: null };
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
    return {
      gens: gens, bounds: {
        cx: cx, cy: cy, cz: cz, radius: radius, minZ: minZ, maxZ: maxZ,
        ground: minZ - 0.10 * radius
      }
    };
  }
  function buildScene3D() {
    if (scene3D) return scene3D;
    scene3D = buildScene3DFor(GEN);
    return scene3D;
  }

  /* Perspektif kamera: hedef sahne merkezi, yaw/pitch yörüngesi, sabit FOV. */
  function makeCamera(W, H, scene, view) {
    scene = scene || scene3D;
    view = view || view3D;
    var b = scene.bounds;
    var cp = Math.cos(view.pitch), sp = Math.sin(view.pitch);
    var dist = b.radius * 1.90 / (view.zoom || 1);
    var ox = Math.cos(view.yaw) * cp, oy = Math.sin(view.yaw) * cp, oz = sp;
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
  function drawGround(ctx, cam, scene) {
    var b = (scene || scene3D).bounds;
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
  function drawFloorGlow(ctx, cam, W, scene) {
    var b = (scene || scene3D).bounds;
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
  function drawShadow(ctx, cam, built, scene) {
    var b = built.v, gz = (scene || scene3D).bounds.ground;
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

  function sizeCanvasFor(cv) {
    if (!cv) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var cssW = cv.clientWidth || MESH_W;
    var cssH = cv.clientHeight || Math.round(cssW * MESH_H / MESH_W);
    var bw = Math.max(1, Math.round(cssW * dpr));
    var bh = Math.max(1, Math.round(cssH * dpr));
    if (cv.width !== bw || cv.height !== bh) {
      cv.width = bw;
      cv.height = bh;
    }
    cv._meshW = cssW;
    cv._meshH = cssH;
    cv._meshDpr = dpr;
  }
  function sizeMeshCanvas() {
    if (!ctx2d || !canvas) return;
    sizeCanvasFor(canvas);
  }

  /* Sahnenin tamamını çizen ana 3B render fonksiyonu (panel 1 ve şampiyon
     tuvali ortak kullanır: sahne, görünüm, nesil listesi, aktif sıra ve
     bilgi öğesi parametredir). */
  function paint3D(ctx, W, H, gens, scene, view, genIndex, multiGenView,
      info, anim) {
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

    var curGen = gens[genIndex];
    var curMesh = curGen.mesh || {};
    var curPts = meshPts(curMesh);
    var curEdges = meshEdgeList(curMesh);
    var infoMesh = meshInfoSource(curGen, curMesh);
    var built = scene.gens[genIndex];
    var sceneBounds = scene.bounds;
    if (!sceneBounds) {
      anim.active = false;
      if (info) info.textContent = "Bu nesil için tel kafes verisi yok.";
      drawCenterNote(ctx, W, H, "Bu nesil için 3B yüzey verisi yok",
        "aircraft_mesh.json eksik veya yer tutucu");
      return;
    }
    var cam = makeCamera(W, H, scene, view);
    var map = function (p) {
      var q = cam.at(p[0], p[1], p[2]);
      return [q[0], q[1]];
    };
    drawFloorGlow(ctx, cam, W, scene);
    drawGround(ctx, cam, scene);
    if (!built) {
      /* Yüzey türetilemedi (ör. eski/yer tutucu stub): kamerayla tel kafes. */
      anim.active = false;
      drawWire(ctx, curMesh, map, "#4fd1c5", 0.95, false, 1.5);
      drawDots(ctx, curMesh, map, "#ffd166", 2.0);
      drawAxes(ctx, W, H, cam);
      drawHint(ctx, W, H, "yüzey türetilemedi — tel kafes");
      if (!curPts.length) {
        if (info) info.textContent = "Bu nesil için tel kafes verisi yok.";
        drawCenterNote(ctx, W, H, "Bu nesil için 3B yüzey verisi yok",
          "aircraft_mesh.json eksik veya yer tutucu");
      } else if (info) {
        info.textContent = "Gen " + curGen.generation + " · " +
          meshInfoText(infoMesh, curPts.length, curEdges.length);
      }
      return;
    }
    anim.active = true;
    var hasPrevGen = multiGenView && genIndex > 0;
    var prevBuilt = hasPrevGen ? scene.gens[genIndex - 1] : null;
    drawShadow(ctx, cam, built, scene);
    if (prevBuilt) drawGhostSurface(ctx, cam, prevBuilt);

    /* Görünür yüzler: arka yüz eleme + köşe projeksiyonu + gölgeleme. */
    var visible = [], fi, k;
    /* Kokpit camı gövde sırtının üstündedir; painter sıralamasında gövde
       dörtgenlerinin camı örtmemesi için kameraya hafif öncelik verilir. */
    var canopyBias = 0.055 * sceneBounds.radius;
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
      var prevMesh = gens[genIndex - 1].mesh || {};
      if (meshPts(prevMesh).length) {
        drawWire(ctx, prevMesh, map, "#9fb4d0", 0.34, true, 1.1);
      }
    }
    /* Aktif nesil tel kafes overlay'i (orijinal 28 nokta / 38 kesim). */
    drawWire(ctx, curMesh, map, "#4fd1c5", 0.34, false, 1.0);
    drawDots(ctx, curMesh, map, "#ffd166", 1.6);
    drawAxes(ctx, W, H, cam);
    drawHint(ctx, W, H, "sürükle: döndür · tekerlek: zoom · çift tık: sıfırla");
    if (info) {
      info.textContent = "Gen " + curGen.generation + " · " +
        meshInfoText(infoMesh, curPts.length, curEdges.length);
    }
  }

  /* Panel 1 tuvali: ortak paint3D'yi tüm nesillerin ortak sahnesiyle çizer. */
  function render3D() {
    if (!ctx2d) return;
    var W = canvas._meshW || MESH_W, H = canvas._meshH || MESH_H;
    var dpr = canvas._meshDpr || 1;
    ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    paint3D(ctx2d, W, H, GEN, buildScene3D(), view3D, idx, multiGen,
      document.getElementById("mesh-info"), meshAnim);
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

  /* Orbit (sürükle-döndür), tekerlek zoom, çift tık sıfırla + boşta yavaş
     turntable. Panel 1 ve şampiyon tuvali aynı bağlayıcıyı kullanır. */
  function bindOrbit3D(cv, view, anim, render, resizeCb) {
    var dragState = null;
    cv.addEventListener("pointerdown", function (ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      dragState = { x: ev.clientX, y: ev.clientY };
      anim.dragging = true;
      if (cv.setPointerCapture && ev.pointerId !== undefined) {
        try { cv.setPointerCapture(ev.pointerId); } catch (err) { /* yok */ }
      }
      cv.className = "dragging";
      if (ev.preventDefault) ev.preventDefault();
    });
    cv.addEventListener("pointermove", function (ev) {
      if (!dragState || !anim.dragging) return;
      var dx = ev.clientX - dragState.x, dy = ev.clientY - dragState.y;
      dragState.x = ev.clientX;
      dragState.y = ev.clientY;
      view.yaw -= dx * 0.0075;
      view.pitch = Math.max(0.06, Math.min(1.35, view.pitch + dy * 0.006));
      render();
    });
    function endDrag(ev) {
      if (!dragState) return;
      dragState = null;
      anim.dragging = false;
      cv.className = "";
      var nowMs = (window.performance && performance.now) ?
        performance.now() : Date.now();
      anim.idleUntil = nowMs + 1800;
      if (ev && cv.releasePointerCapture && ev.pointerId !== undefined) {
        try { cv.releasePointerCapture(ev.pointerId); } catch (err) { /* yok */ }
      }
    }
    cv.addEventListener("pointerup", endDrag);
    cv.addEventListener("pointercancel", endDrag);
    cv.addEventListener("wheel", function (ev) {
      if (ev.preventDefault) ev.preventDefault();
      var factor = ev.deltaY > 0 ? 0.92 : 1.08;
      view.zoom = Math.max(0.55, Math.min(2.2, view.zoom * factor));
      render();
    }, { passive: false });
    cv.addEventListener("dblclick", function () {
      view.yaw = DEFAULT_YAW;
      view.pitch = DEFAULT_PITCH;
      view.zoom = 1;
      render();
    });
    window.addEventListener("resize", function () {
      if (resizeCb) resizeCb();
    });
    if (typeof ResizeObserver !== "undefined") {
      try {
        new ResizeObserver(function () {
          if (resizeCb) resizeCb();
        }).observe(cv);
      } catch (err) { /* yok */ }
    }
    /* Boştayken yavaş turntable (sürükleme/etkileşimde durur). */
    function tick(now) {
      window.requestAnimationFrame(tick);
      var prevT = anim.last || now;
      var dt = Math.min(0.06, Math.max(0, (now - prevT) / 1000));
      anim.last = now;
      if (!anim.active || anim.dragging) return;
      if (!cv.clientWidth) return;   /* panel gizli (ör. W5): boşuna çizme */
      if (anim.inView === false) return;   /* şampiyon bölümü ekran dışı */
      if (anim.auto && now >= anim.idleUntil) {
        view.yaw += 0.16 * dt;
        render();
      }
    }
    if (window.requestAnimationFrame) window.requestAnimationFrame(tick);
  }
  if (!svgMode && canvas) {
    bindOrbit3D(canvas, view3D, meshAnim, render3D, function () {
      sizeMeshCanvas();
      if (meshAnim.active) render3D();
    });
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

  /* ---- 🏆 Şampiyon bölümü: şampiyonun 3B uçağı (ikinci canvas) --------
     Panel 1'in 3B renderer'ı (buildScene3DFor + paint3D + makeCamera +
     bindOrbit3D) aynı stille şampiyonun kendi tek nesillik sahnesinde
     yeniden kullanılır; sürükle-döndür/zoom/otomatik turntable panel 1 ile
     aynıdır. Şampiyon yüzeyi önce evo-data'daki nesil girdisinden (aynı
     generation) alınır; nesil listede yoksa gömülü champ.surf kullanılır;
     hiçbiri yoksa boş tuval notu çizilir (çökme yok). */
  var champSection = document.getElementById("champion");
  var champCanvas = document.getElementById("champion-canvas");
  var champInfoEl = document.getElementById("champion-mesh-info");
  var champView = { yaw: DEFAULT_YAW, pitch: DEFAULT_PITCH, zoom: 1 };
  var champAnim = {
    dragging: false, active: false, last: 0, idleUntil: 0,
    auto: !prefersReduced, inView: true
  };
  var champGens = null;
  var champScene = null;
  var champCtx = null;

  function resolveChampionEntry() {
    if (!CHAMP || typeof CHAMP !== "object") return null;
    var cg = CHAMP.generation;
    if (typeof cg === "number" && isFinite(cg)) {
      for (var i = 0; i < GEN.length; i += 1) {
        if (Number(GEN[i].generation) === cg) {
          var g = GEN[i];
          if (surfOf(g)) return g;
        }
      }
    }
    var champSurf = CHAMP.surf || EVO_SURFS[CHAMP.surf_ref];
    if (champSurf && champSurf.v && champSurf.v.length) {
      return {
        generation: cg, mesh: CHAMP.mesh || {}, surf: champSurf,
        genome: CHAMP.definition || null
      };
    }
    return null;
  }
  function renderChampion3D() {
    if (!champCtx || !champGens || !champScene) return;
    var W = champCanvas._meshW || MESH_W;
    var H = champCanvas._meshH || MESH_H;
    var dpr = champCanvas._meshDpr || 1;
    champCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    paint3D(champCtx, W, H, champGens, champScene, champView, 0, false,
      champInfoEl, champAnim);
  }
  function initChampion3D() {
    if (!champSection || champSection.hidden || !champCanvas) return;
    try {
      champCtx = champCanvas.getContext ? champCanvas.getContext("2d") : null;
    } catch (err) { champCtx = null; }
    if (!champCtx) {
      if (champInfoEl) {
        champInfoEl.textContent =
          "3B tuval (canvas 2D) bu tarayıcıda yok — şampiyon uçağı çizilemedi.";
      }
      return;
    }
    var entry = resolveChampionEntry();
    if (entry) {
      champGens = [entry];
    } else {
      /* Yüzey yok: paint3D aynı stilde boş tuval notunu çizer. */
      champGens = [{
        generation: (CHAMP && CHAMP.generation !== undefined) ?
          CHAMP.generation : null,
        mesh: (CHAMP && CHAMP.mesh) || {},
        surf: null
      }];
    }
    champScene = buildScene3DFor(champGens);
    sizeCanvasFor(champCanvas);
    renderChampion3D();
    bindOrbit3D(champCanvas, champView, champAnim, renderChampion3D,
      function () {
        sizeCanvasFor(champCanvas);
        if (champAnim.active) renderChampion3D();
      });
    if (typeof IntersectionObserver !== "undefined") {
      try {
        new IntersectionObserver(function (entries) {
          entries.forEach(function (en) {
            champAnim.inView = !!en.isIntersecting;
          });
        }).observe(champSection);
      } catch (err) { champAnim.inView = true; }
    }
    /* Test/görsel doğrulama kancası: window.Champion3D. */
    window.Champion3D = {
      setView: function (yaw, pitch, zoom) {
        if (num(yaw)) champView.yaw = yaw;
        if (num(pitch)) champView.pitch = Math.max(0.06, Math.min(1.35, pitch));
        if (num(zoom)) champView.zoom = Math.max(0.55, Math.min(2.2, zoom));
        renderChampion3D();
      },
      getView: function () {
        return { yaw: champView.yaw, pitch: champView.pitch, zoom: champView.zoom };
      },
      setAuto: function (on) { champAnim.auto = !!on; },
      redraw: function () {
        sizeCanvasFor(champCanvas);
        renderChampion3D();
      },
      getState: function () {
        var built = champScene && champScene.gens ? champScene.gens[0] : null;
        return {
          is3D: !!champCtx, active: champAnim.active,
          generation: champGens ? champGens[0].generation : null,
          surface: !!built, faces: built ? built.faces.length : 0,
          verts: built ? built.v.length / 3 : 0,
          auto: champAnim.auto, inView: champAnim.inView,
          hidden: !!(champSection && champSection.hidden)
        };
      }
    };
  }
  initChampion3D();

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
      flightOf(g).forEach(function (r) {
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
    var hasData = GEN.some(function (g) { return flightOf(g).length > 0; });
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
      var pts = flightOf(g).filter(function (rr) {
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
    var ref = flightOf(GEN[idx]);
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

  /* ---- 5-8. paneller: ortak yardımcılar -------------------------------- */
  function fmtSignedTr(v, digits, unit) {
    if (!num(v)) return "—";
    var a = Math.abs(v);
    if (a < 0.5 * Math.pow(10, -digits)) return fmtNum(0, digits) + (unit || "");
    return (v > 0 ? "+" : "-") + fmtNum(a, digits) + (unit || "");
  }
  function sampleIdx(n, maxPts) {
    var step = Math.max(1, Math.ceil(n / Math.max(1, maxPts)));
    var out = [];
    for (var i = 0; i < n; i += step) out.push(i);
    if (n > 0 && out[out.length - 1] !== n - 1) out.push(n - 1);
    return out;
  }
  function maxPointsFor(n) { return Math.min(180, Math.max(2, n)); }
  function champIdx() {
    if (!CHAMP || typeof CHAMP !== "object") return -1;
    var cg = Number(CHAMP.generation);
    if (!isFinite(cg)) return -1;
    for (var i = 0; i < N; i += 1) {
      if (Number(GEN[i].generation) === cg) return i;
    }
    return -1;
  }
  function xAt(i, n, x0, x1) {
    return n <= 1 ? (x0 + x1) / 2 : x0 + (i / (n - 1)) * (x1 - x0);
  }
  function svgText(svg, attrs, text) { return svgEl("text", attrs, svg, text); }
  function genAxisTicks(svg, y, x0, x1) {
    [0, Math.floor((N - 1) / 2), N - 1].forEach(function (i, k) {
      if (N <= 1 || (k === 1 && (i === 0 || i === N - 1))) return;
      svgText(svg, {
        x: xAt(i, N, x0, x1).toFixed(1), y: y,
        "text-anchor": k === 0 ? "start" : (k === 2 ? "end" : "middle"),
        "class": "axis-note", "font-size": 9
      }, "Gen " + GEN[i].generation);
    });
  }
  function champMarker(svg, x0, x1, yTop, yBot, labelY, W) {
    var ci = champIdx();
    if (ci < 0) return;
    var cx = xAt(ci, N, x0, x1);
    svgEl("line", { x1: cx.toFixed(1), y1: yTop, x2: cx.toFixed(1), y2: yBot,
      stroke: "#ffd166", "stroke-width": 1.2, "stroke-dasharray": "3 2",
      opacity: 0.85 }, svg);
    svgText(svg, {
      x: Math.max(26, Math.min(W - 26, cx)).toFixed(1), y: labelY,
      "text-anchor": "middle", "class": "warn-note", "font-size": 10
    }, "♛ Gen " + GEN[ci].generation);
  }
  function emptyChart(svg, W, H, l1, l2) {
    svgText(svg, { x: W / 2, y: H / 2 - 6, "text-anchor": "middle",
      "class": "axis-note" }, l1);
    svgText(svg, { x: W / 2, y: H / 2 + 10, "text-anchor": "middle",
      "class": "axis-note", "font-size": 10 }, l2);
  }
  function seriesLine(svg, N, x0, x1, yBase, yTop, lo, hi, idxs, valsFn, color, dash) {
    var pts = [];
    idxs.forEach(function (i) {
      var v = valsFn(i);
      if (!num(v)) return;
      var yy = yBase - ((v - lo) / (hi - lo)) * (yBase - yTop);
      pts.push(xAt(i, N, x0, x1).toFixed(1) + "," + yy.toFixed(1));
    });
    if (pts.length > 1) {
      var attrs = { points: pts.join(" "), fill: "none", stroke: color,
        "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" };
      if (dash) attrs["stroke-dasharray"] = dash;
      svgEl("polyline", attrs, svg);
    } else if (pts.length === 1) {
      var xy = pts[0].split(",");
      svgEl("circle", { cx: xy[0], cy: xy[1], r: 2.6, fill: color }, svg);
    }
  }

  /* ---- 5. panel: Morfoloji Genomu --------------------------------------
     Nesil başına açıklık (m), kanat alanı (m²), taper, uç burulma (°) ve
     kamber (%); her seri kendi min–maks aralığına ölçeklenir, şampiyon
     nesli altın kesikli çizgi + ♛ ile işaretlenir. */
  var GENOME_SERIES = [
    { key: "wing_span_m", short: "açıklık", color: "#4fd1c5", camber: false },
    { key: "wing_area_m2", short: "alan", color: "#ffd166", camber: false },
    { key: "taper", short: "taper", color: "#f472b6", camber: false },
    { key: "tip_twist_deg", short: "burulma", color: "#60a5fa", camber: false },
    { key: "camber", short: "kamber", color: "#34d399", camber: true }
  ];
  function genomeVal(g, s) {
    var gen = g && g.genome;
    if (!gen || typeof gen !== "object") return null;
    var v = gen[s.key];
    if (!num(v)) return null;
    return s.camber ? v * 100 : v;
  }
  function drawGenome() {
    var svg = document.getElementById("genome-svg");
    var info = document.getElementById("genome-info");
    if (!svg) return;
    var W = 360, H = 230;
    svg.textContent = "";
    var series = [];
    GENOME_SERIES.forEach(function (s) {
      var vals = GEN.map(function (g) { return genomeVal(g, s); });
      var lo = null, hi = null, any = false;
      vals.forEach(function (v) {
        if (!num(v)) return;
        any = true;
        if (lo === null || v < lo) lo = v;
        if (hi === null || v > hi) hi = v;
      });
      if (any) series.push({ def: s, vals: vals, lo: lo, hi: hi });
    });
    var g = GEN[idx];
    if (!series.length) {
      emptyChart(svg, W, H, "Morfoloji genom verisi yok",
        "(aircraft_def.json / mesh meta eksik)");
      if (info) info.textContent = "Gen " + g.generation + " · genom verisi yok";
      return;
    }
    var x0 = 10, x1 = W - 10, y0 = 38, y1 = 192;
    var slotW = (x1 - x0) / series.length;
    series.forEach(function (ser, k) {
      var lx = x0 + 2 + k * slotW;
      svgEl("line", { x1: lx, y1: 13, x2: lx + 10, y2: 13, stroke: ser.def.color,
        "stroke-width": 2.4, "stroke-linecap": "round" }, svg);
      svgText(svg, { x: lx + 13, y: 16, "class": "axis-note", "font-size": 9.5 },
        ser.def.short);
    });
    [0, 0.5, 1].forEach(function (f) {
      var yy = (y1 - f * (y1 - y0)).toFixed(1);
      svgEl("line", { x1: x0, y1: yy, x2: x1, y2: yy, stroke: "#33415e",
        "stroke-width": 1, opacity: f === 0 ? 1 : 0.45 }, svg);
    });
    svgText(svg, {
      x: x0 + 2, y: H - 6, "class": "axis-note", "font-size": 9
    }, "her çizgi kendi min–maks aralığına ölçekli · Gen " +
      GEN[0].generation + " → " + GEN[N - 1].generation);
    champMarker(svg, x0, x1, y0 - 6, y1, y0 - 8, W);
    var idxs = sampleIdx(N, maxPointsFor(N));
    series.forEach(function (ser) {
      var span = ser.hi - ser.lo;
      var pts = [];
      idxs.forEach(function (i) {
        var v = ser.vals[i];
        if (!num(v)) return;
        var norm = span > 1e-12 ? (v - ser.lo) / span : 0.5;
        pts.push(xAt(i, N, x0, x1).toFixed(1) + "," +
          (y1 - norm * (y1 - y0)).toFixed(1));
      });
      if (pts.length > 1) {
        svgEl("polyline", { points: pts.join(" "), fill: "none",
          stroke: ser.def.color, "stroke-width": 2, "stroke-linejoin": "round",
          "stroke-linecap": "round" }, svg);
      } else if (pts.length === 1) {
        var xy = pts[0].split(",");
        svgEl("circle", { cx: xy[0], cy: xy[1], r: 2.6, fill: ser.def.color }, svg);
      }
    });
    var ax = xAt(idx, N, x0, x1);
    svgEl("line", { x1: ax.toFixed(1), y1: y0 - 2, x2: ax.toFixed(1), y2: y1,
      "class": "cursor" }, svg);
    series.forEach(function (ser) {
      var v = ser.vals[idx];
      if (!num(v)) return;
      var span = ser.hi - ser.lo;
      var norm = span > 1e-12 ? (v - ser.lo) / span : 0.5;
      svgEl("circle", { cx: ax.toFixed(1), cy: (y1 - norm * (y1 - y0)).toFixed(1),
        r: 3.2, fill: ser.def.color, stroke: "#ffffff", "stroke-width": 1.3 }, svg);
    });
    genAxisTicks(svg, y1 + 13, x0, x1);
    if (info) {
      var parts = [];
      GENOME_SERIES.forEach(function (s) {
        var v = genomeVal(g, s);
        if (!num(v)) return;
        if (s.key === "camber") parts.push("kamber %" + fmtNum(v, 1));
        else if (s.key === "tip_twist_deg") parts.push("uç burulma " + fmtNum(v, 1) + "°");
        else if (s.key === "wing_span_m") parts.push("açıklık " + fmtNum(v, 2) + " m");
        else if (s.key === "wing_area_m2") parts.push("alan " + fmtNum(v, 2) + " m²");
        else parts.push(s.short + " " + fmtNum(v, 2));
      });
      if (g && g.genome && num(g.genome.thickness)) {
        parts.push("kalınlık %" + fmtNum(100 * g.genome.thickness, 0));
      }
      info.textContent = "Gen " + g.generation + " · " +
        (parts.length ? parts.join(" · ") : "genom verisi yok");
    }
  }

  /* ---- 6. panel: Otopilot Kazançları -----------------------------------
     autopilot_def.json gains: gen 0'a göre % değişim (en çok değişen 4
     anahtar); altında aktif neslin evolution_diff aksiyonları + kaderleri. */
  var GAIN_COLORS = ["#ffd166", "#4fd1c5", "#f472b6", "#60a5fa"];
  var FATE_TR = {
    applied: "uygulandı", applied_gradient: "gradyan", skipped: "atlandı",
    pending: "bekliyor"
  };
  function gainsOf(g) {
    var ap = g && g.autopilot;
    return (ap && ap.gains && typeof ap.gains === "object") ? ap.gains : null;
  }
  function gainSeries() {
    var keys = [], seen = {};
    GEN.forEach(function (g) {
      var gains = gainsOf(g);
      if (!gains) return;
      Object.keys(gains).forEach(function (k) {
        if (!seen[k] && num(gains[k])) { seen[k] = true; keys.push(k); }
      });
    });
    keys.sort();
    var out = [];
    keys.forEach(function (key) {
      var base = null, lo = null, hi = null, vals = [], pct = [];
      GEN.forEach(function (g) {
        var gains = gainsOf(g);
        var v = gains && num(gains[key]) ? gains[key] : null;
        vals.push(v);
        if (v !== null && base === null) base = v;
      });
      if (base === null) return;
      vals.forEach(function (v) {
        var p = (v === null || Math.abs(base) < 1e-12) ? null :
          ((v - base) / base) * 100;
        pct.push(p);
        if (!num(p)) return;
        if (lo === null || p < lo) lo = p;
        if (hi === null || p > hi) hi = p;
      });
      if (lo === null) return;
      out.push({ key: key, vals: vals, pct: pct, lo: lo, hi: hi, range: hi - lo });
    });
    out.sort(function (a, b) {
      if (Math.abs(b.range - a.range) > 1e-9) return b.range - a.range;
      return a.key < b.key ? -1 : 1;
    });
    return out;
  }
  function fmtGain(v) {
    if (!num(v)) return "—";
    var a = Math.abs(v);
    var d = a >= 100 ? 1 : (a >= 1 ? 2 : 3);
    var txt = v.toFixed(d);
    if (txt.indexOf(".") >= 0) txt = txt.replace(/0+$/, "").replace(/\.$/, "");
    return txt.replace(".", ",");
  }
  function drawGains() {
    var svg = document.getElementById("gains-svg");
    var legend = document.getElementById("gains-legend");
    var box = document.getElementById("gains-actions");
    if (!svg) return;
    var W = 360, H = 190;
    svg.textContent = "";
    if (legend) legend.innerHTML = "";
    var all = gainSeries();
    var varied = all.filter(function (s) { return s.range > 1e-9; });
    var shown = (varied.length ? varied : all).slice(0, 4);
    var g = GEN[idx];
    if (!all.length) {
      emptyChart(svg, W, H, "Otopilot kazanç verisi yok", "(autopilot_def.json yok)");
    } else if (!varied.length) {
      emptyChart(svg, W, H, "Kazançlar gen 0 ile aynı — değişim yok",
        "(" + all.length + " kazanç anahtarı sabit)");
    } else {
      var x0 = 38, x1 = W - 10, y0 = 32, y1 = 158;
      var lo = 0, hi = 0;
      shown.forEach(function (s) {
        s.pct.forEach(function (p) {
          if (!num(p)) return;
          if (p < lo) lo = p;
          if (p > hi) hi = p;
        });
      });
      var pad = Math.max(2, (hi - lo) * 0.12);
      lo -= pad;
      hi += pad;
      function yAt(p) { return y1 - ((p - lo) / (hi - lo)) * (y1 - y0); }
      [lo, 0, hi].forEach(function (t) {
        var yy = yAt(t).toFixed(1);
        svgEl("line", { x1: x0, y1: yy, x2: x1, y2: yy,
          "class": t === 0 ? "zero-line" : "axis" }, svg);
        svgText(svg, {
          x: x0 - 4, y: (Number(yy) + 3).toFixed(1),
          "text-anchor": "end", "class": "axis-note", "font-size": 9
        }, fmtSignedTr(t, 0, "%"));
      });
      svgText(svg, { x: x0 + 2, y: 11, "class": "axis-note", "font-size": 9 },
        "gen 0'a göre kazanç değişimi (%)");
      champMarker(svg, x0, x1, y0 - 8, y1, y0 - 10, W);
      var idxs = sampleIdx(N, maxPointsFor(N));
      shown.forEach(function (s, k) {
        s.color = GAIN_COLORS[k % GAIN_COLORS.length];
        seriesLine(svg, N, x0, x1, y1, y0, lo, hi, idxs, function (i) {
          return s.pct[i];
        }, s.color, null);
      });
      var ax = xAt(idx, N, x0, x1);
      svgEl("line", { x1: ax.toFixed(1), y1: y0 - 2, x2: ax.toFixed(1), y2: y1,
        "class": "cursor" }, svg);
      shown.forEach(function (s) {
        var p = s.pct[idx];
        if (!num(p)) return;
        svgEl("circle", { cx: ax.toFixed(1), cy: yAt(p).toFixed(1), r: 3.2,
          fill: s.color, stroke: "#ffffff", "stroke-width": 1.3 }, svg);
      });
      genAxisTicks(svg, y1 + 12, x0, x1);
      if (legend) {
        shown.forEach(function (s) {
          var wrap = document.createElement("span");
          wrap.className = "lg-item";
          var sw = document.createElement("i");
          sw.style.background = s.color;
          wrap.appendChild(sw);
          var p = s.pct[idx];
          var v = s.vals[idx];
          wrap.appendChild(document.createTextNode(
            s.key + " " + (num(v) ? fmtGain(v) : "—") +
            (num(p) ? " (" + fmtSignedTr(p, 1, "%") + ")" : "")));
          legend.appendChild(wrap);
        });
      }
    }
    drawGainsActions(box, g);
  }
  function drawGainsActions(box, g) {
    if (!box) return;
    box.innerHTML = "";
    var actions = (g && g.actions) || [];
    var blocks = (g && g.blocks_added) || [];
    var prof = (g && g.profile_changes) || [];
    var ap = g && g.autopilot;
    var head = document.createElement("div");
    head.className = "act";
    if (actions.length) {
      var applied = actions.filter(function (a) {
        return a.fate === "applied" || a.fate === "applied_gradient";
      }).length;
      head.textContent = "Gen " + g.generation + " aksiyonları: " + applied + "/" +
        actions.length + " uygulandı";
    } else if (idx === 0) {
      head.textContent = "Gen " + g.generation + " (taban): evrim aksiyonu yok";
    } else {
      head.textContent = "Gen " + g.generation + " · aksiyon kaydı yok";
    }
    box.appendChild(head);
    actions.slice(0, 5).forEach(function (a) {
      var row = document.createElement("div");
      row.className = "act";
      var fate = document.createElement("span");
      var fkey = String(a.fate || "kayit").toLowerCase()
        .replace(/[^a-z0-9_]+/g, "_");
      fate.className = "fate fate-" + fkey;
      fate.textContent = FATE_TR[fkey] || a.fate || "—";
      row.appendChild(fate);
      if (a.target_param) {
        var code = document.createElement("code");
        code.textContent = a.target_param;
        row.appendChild(code);
        row.appendChild(document.createTextNode(" "));
      }
      if (a.detail) {
        row.appendChild(document.createTextNode("— " + a.detail));
        row.title = a.detail;
      }
      box.appendChild(row);
    });
    if (actions.length > 5) {
      var more = document.createElement("div");
      more.className = "act";
      more.textContent = "+" + (actions.length - 5) + " aksiyon daha…";
      box.appendChild(more);
    }
    var extras = [];
    if (blocks.length) extras.push("eklenen blok: " + blocks.join(", "));
    prof.forEach(function (p) {
      if (!p || !p.phase) return;
      extras.push("profil " + p.phase + " " +
        (num(p.before_kt) ? fmtNum(p.before_kt, 1) : "—") + " → " +
        (num(p.after_kt) ? fmtNum(p.after_kt, 1) : "—") + " kt");
    });
    if (ap && ap.name && extras.length) extras.unshift("otopilot " + ap.name);
    if (extras.length) {
      var ex = document.createElement("div");
      ex.className = "act";
      ex.textContent = extras.join(" · ");
      box.appendChild(ex);
    }
  }

  /* ---- 7. panel: Seçim & Skor ------------------------------------------
     run_generations_report.json generations[]: aday skoru (sarı çizgi),
     eşleştirilmiş şampiyon skoru (mavi kesik), tam başarı (yeşil bar);
     ★ promoted işaretleri; rapor yoksa aday metriklerinden tahmini skor. */
  function drawSelection() {
    var svg = document.getElementById("selection-svg");
    var info = document.getElementById("selection-info");
    if (!svg) return;
    var W = 360, H = 230;
    svg.textContent = "";
    var sel = GEN.map(function (g) {
      return (g && g.selection && typeof g.selection === "object") ? g.selection : null;
    });
    var hasScore = sel.some(function (s) { return s && num(s.score); });
    var hasPaired = sel.some(function (s) { return s && num(s.paired_incumbent_score); });
    var hasSucc = sel.some(function (s) { return s && num(s.success_rate); });
    var g = GEN[idx];
    if (!hasScore && !hasPaired && !hasSucc) {
      emptyChart(svg, W, H, "Seçim/skor verisi yok",
        "(run_generations_report.json ve metrik yok)");
      if (info) info.textContent = "Gen " + g.generation + " · seçim verisi yok";
      return;
    }
    var x0 = 30, x1 = W - 10, y0 = 36, y1 = 190;
    function yAt(v) { return y1 - Math.max(0, Math.min(1, v)) * (y1 - y0); }
    [0, 0.5, 1].forEach(function (f) {
      var yy = yAt(f).toFixed(1);
      svgEl("line", { x1: x0, y1: yy, x2: x1, y2: yy,
        "class": f === 0 ? "axis" : "zero-line", opacity: f === 0 ? 1 : 0.5 }, svg);
      svgText(svg, { x: x0 - 4, y: (Number(yy) + 3).toFixed(1), "text-anchor": "end",
        "class": "axis-note", "font-size": 9 }, fmtNum(f, 1));
    });
    svgText(svg, { x: x0 + 2, y: 11, "class": "axis-note", "font-size": 9 },
      "bar: tam başarı % · sarı: aday skoru · mavi kesik: eşleş. şampiyon · ★ terfi");
    var idxs = sampleIdx(N, Math.min(160, Math.max(2, N)));
    var slot = (x1 - x0) / Math.max(1, N);
    var bw = Math.max(1.2, Math.min(12, slot * 0.6));
    idxs.forEach(function (i) {
      var s = sel[i];
      if (!s || !num(s.success_rate)) return;
      var x = xAt(i, N, x0, x1) - bw / 2;
      var yy = yAt(s.success_rate);
      svgEl("rect", { x: x.toFixed(1), y: yy.toFixed(1), width: bw.toFixed(1),
        height: Math.max(0, y1 - yy).toFixed(1), rx: 1.2,
        fill: i === idx ? "rgba(52, 211, 153, 0.62)" : "rgba(52, 211, 153, 0.26)" }, svg);
    });
    champMarker(svg, x0, x1, y0 - 6, y1, y0 - 9, W);
    function lineFor(getter, color, dash) {
      var pts = [];
      idxs.forEach(function (i) {
        var s = sel[i];
        var v = s ? getter(s) : null;
        if (!num(v)) return;
        pts.push(xAt(i, N, x0, x1).toFixed(1) + "," + yAt(v).toFixed(1));
      });
      if (pts.length > 1) {
        var attrs = { points: pts.join(" "), fill: "none", stroke: color,
          "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" };
        if (dash) attrs["stroke-dasharray"] = dash;
        svgEl("polyline", attrs, svg);
      }
    }
    if (hasPaired) {
      lineFor(function (s) { return s.paired_incumbent_score; }, "#60a5fa", "4 3");
    }
    if (hasScore) {
      lineFor(function (s) { return s.score; }, "#ffd166", null);
    }
    idxs.forEach(function (i) {
      var s = sel[i];
      if (!s || s.promotion !== "promoted") return;
      svgText(svg, { x: xAt(i, N, x0, x1).toFixed(1), y: y0 + 8,
        "text-anchor": "middle", fill: "#34d399", "font-size": 11,
        "font-weight": 700 }, "★");
    });
    var ax = xAt(idx, N, x0, x1);
    svgEl("line", { x1: ax.toFixed(1), y1: y0 - 2, x2: ax.toFixed(1), y2: y1,
      "class": "cursor" }, svg);
    var cur = sel[idx];
    [["paired_incumbent_score", "#60a5fa"], ["score", "#ffd166"]].forEach(function (p) {
      if (!cur || !num(cur[p[0]])) return;
      svgEl("circle", { cx: ax.toFixed(1), cy: yAt(cur[p[0]]).toFixed(1), r: 3.2,
        fill: p[1], stroke: "#ffffff", "stroke-width": 1.3 }, svg);
    });
    genAxisTicks(svg, y1 + 14, x0, x1);
    if (info) {
      var parts = [];
      if (cur && num(cur.score)) {
        parts.push("aday skoru " + fmtNum(cur.score, 4) +
          (cur.score_estimated ? " (tahmini)" : ""));
      }
      if (cur && num(cur.paired_incumbent_score)) {
        parts.push("eşleş. şampiyon " + fmtNum(cur.paired_incumbent_score, 4));
      }
      if (cur && num(cur.success_rate)) {
        parts.push("tam başarı %" + fmtNum(100 * cur.success_rate, 1));
      }
      if (cur && cur.promotion) {
        var tr = cur.promotion === "promoted" ? "★ promoted" :
          (cur.promotion === "held" ? "held (korundu)" : cur.promotion);
        if (num(cur.margin)) tr += " (" + fmtSignedTr(cur.margin, 4) + ")";
        parts.push(tr);
      } else if (idx === 0 && !cur) {
        parts.push("seçim kaydı yok");
      } else if (cur && cur.promotion === undefined && idx === 0) {
        parts.push("taban koşum");
      }
      info.textContent = "Gen " + g.generation + " · " +
        (parts.length ? parts.join(" · ") : "seçim verisi yok");
    }
  }

  /* ---- 8. panel: Nedenler & Uçuş Kalitesi ------------------------------
     flight_summaries.json: nesil başına yığılmış sonuç barı (tam/kısmi/
     başarısız) + aktif neslin failure_reasons çipleri. Dosya yoksa
     metrics.json oranları + rca listesi (rozet "metrikten"). */
  var REASON_TR = {
    no_touchdown_float: "temas yok (süzülme)",
    goaround_abort: "pas geçme iptali",
    shear_energy_unmanaged: "rüzgâr kayması — enerji yönetilemedi",
    crash: "kaza",
    hard_landing: "sert iniş",
    tailstrike: "kuyruk vuruşu"
  };
  function outcomeRates(g) {
    var o = g && g.outcomes;
    if (!o || typeof o !== "object") return null;
    var full = 0, partial = 0, failure = 0;
    if (num(o.total) && o.total > 0) {
      full = num(o.full) ? o.full / o.total : 0;
      partial = num(o.partial) ? o.partial / o.total : 0;
      failure = num(o.failure) ? o.failure / o.total : 0;
    } else if (o.rates && typeof o.rates === "object") {
      full = num(o.rates.full) ? o.rates.full : 0;
      partial = num(o.rates.partial) ? o.rates.partial : 0;
      failure = num(o.rates.failure) ? o.rates.failure : 0;
    } else {
      return null;
    }
    return { full: Math.max(0, full), partial: Math.max(0, partial),
      failure: Math.max(0, failure) };
  }
  function drawOutcomes() {
    var svg = document.getElementById("outcomes-svg");
    var info = document.getElementById("outcomes-info");
    var chips = document.getElementById("outcomes-reasons");
    if (!svg) return;
    var W = 360, H = 220;
    svg.textContent = "";
    if (chips) chips.innerHTML = "";
    var g = GEN[idx];
    var rates = GEN.map(outcomeRates);
    var any = rates.some(function (r) { return !!r; });
    if (!any) {
      emptyChart(svg, W, H, "Sonuç/neden verisi yok",
        "(flight_summaries.json ve metrik özeti eksik)");
      if (info) info.textContent = "Gen " + g.generation + " · uçuş kalitesi verisi yok";
      return;
    }
    var x0 = 30, x1 = W - 10, y0 = 34, y1 = 182;
    [0, 0.5, 1].forEach(function (f) {
      var yy = (y1 - f * (y1 - y0)).toFixed(1);
      svgEl("line", { x1: x0, y1: yy, x2: x1, y2: yy,
        "class": f === 0 ? "axis" : "zero-line", opacity: f === 0 ? 1 : 0.5 }, svg);
      svgText(svg, { x: x0 - 4, y: (Number(yy) + 3).toFixed(1), "text-anchor": "end",
        "class": "axis-note", "font-size": 9 }, "%" + Math.round(100 * f));
    });
    svgText(svg, { x: x0 + 2, y: 11, "class": "axis-note", "font-size": 9 },
      "yığılmış bar: yeşil tam · sarı kısmi · kırmızı başarısız");
    var idxs = sampleIdx(N, Math.min(160, Math.max(2, N)));
    var slot = (x1 - x0) / Math.max(1, N);
    var bw = Math.max(1.2, Math.min(12, slot * 0.62));
    idxs.forEach(function (i) {
      var r = rates[i];
      if (!r) return;
      var cx = xAt(i, N, x0, x1);
      var sum = r.full + r.partial + r.failure;
      var scale = Math.min(1, sum) / Math.max(0.0001, sum);
      var segs = [
        ["#34d399", r.full * scale * (y1 - y0)],
        ["#fbbf24", r.partial * scale * (y1 - y0)],
        ["#f87171", r.failure * scale * (y1 - y0)]
      ];
      var yy = y1;
      segs.forEach(function (seg) {
        if (seg[1] <= 0.01) return;
        yy -= seg[1];
        var attrs = { x: (cx - bw / 2).toFixed(1), y: yy.toFixed(1),
          width: bw.toFixed(1), height: Math.max(0.4, seg[1]).toFixed(1),
          fill: seg[0], opacity: i === idx ? 1 : 0.72 };
        if (i === idx) { attrs.stroke = "#ffffff"; attrs["stroke-width"] = 0.8; }
        svgEl("rect", attrs, svg);
      });
    });
    champMarker(svg, x0, x1, y0 - 6, y1, y0 - 8, W);
    var ax = xAt(idx, N, x0, x1);
    svgEl("line", { x1: ax.toFixed(1), y1: y0 - 2, x2: ax.toFixed(1), y2: y1,
      "class": "cursor", opacity: 0.8 }, svg);
    genAxisTicks(svg, y1 + 13, x0, x1);
    var o = g.outcomes || {};
    var r = rates[idx];
    var srcNote = o.source === "metrics" ? " (metrikten — flight_summaries.json yok)" : "";
    if (info) {
      if (r) {
        var line = "Gen " + g.generation;
        if (num(o.total) && o.total > 0) {
          line += " · " + o.total + " uçuş: " + (o.full || 0) + " tam (%" +
            fmtNum(100 * r.full, 1) + ") · " + (o.partial || 0) + " kısmi (%" +
            fmtNum(100 * r.partial, 1) + ") · " + (o.failure || 0) + " başarısız (%" +
            fmtNum(100 * r.failure, 1) + ")";
        } else {
          line += " · tam %" + fmtNum(100 * r.full, 1) + " · kısmi %" +
            fmtNum(100 * r.partial, 1) + " · başarısız %" + fmtNum(100 * r.failure, 1);
        }
        info.textContent = line + srcNote;
      } else {
        info.textContent = "Gen " + g.generation + " · sonuç verisi yok";
      }
    }
    if (chips) {
      var reasons = (o.reasons && typeof o.reasons === "object") ? o.reasons : {};
      var keys = Object.keys(reasons).filter(function (k) {
        return num(reasons[k]) && reasons[k] > 0;
      }).sort(function (a, b) {
        if (reasons[b] !== reasons[a]) return reasons[b] - reasons[a];
        return a < b ? -1 : 1;
      });
      if (!keys.length) {
        var none = document.createElement("span");
        none.className = "chips-empty";
        none.textContent = "Bu nesilde başarısızlık / RCA nedeni kaydı yok.";
        chips.appendChild(none);
      } else {
        var lab = document.createElement("span");
        lab.className = "chips-empty";
        lab.textContent = "Nedenler:";
        chips.appendChild(lab);
        keys.slice(0, 10).forEach(function (k) {
          var chip = document.createElement("span");
          chip.className = "reason-chip" + (o.source === "metrics" ? " rca" : "");
          chip.title = REASON_TR[k] || k;
          var b = document.createElement("b");
          b.textContent = k;
          chip.appendChild(b);
          chip.appendChild(document.createTextNode(" ×" + reasons[k] +
            (REASON_TR[k] ? " · " + REASON_TR[k] : "")));
          chips.appendChild(chip);
        });
      }
    }
  }

  /* ---- senkronizasyon: slider + Oynat/Duraklat (setInterval) + hız ---- */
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
    drawGenome();
    drawGains();
    drawSelection();
    drawOutcomes();
    renderGraph();
  }

  /* ---- oynatma hızı: 0.5× / 1× / 2× / 4× (ana + 3B morf) --------------
     Taban: ana oynatma 1×'te 1.2 sn/nesil (PERIOD_MS), 3B morf 1×'te
     0.6 sn/nesil (MESH_PERIOD_MS); etkin süre = taban / hız (en az 30 ms).
     Seçim localStorage'da hatırlanır; tek nesilde (N === 1) kontrol gizlenir
     ve pasifleşir. */
  var speedBox = document.getElementById("speed-box");
  var speedSelect = document.getElementById("speed-select");
  var speedNote = document.getElementById("speed-note");
  var SPEEDS = [0.5, 1, 2, 4];
  var SPEED_STORAGE_KEY = "kovan_timelapse_speed";
  var playSpeed = 1;
  var activePlay = null;
  function speedIsValid(v) {
    return SPEEDS.indexOf(v) >= 0;
  }
  function fmtSec(ms) {
    var s = ms / 1000;
    return String(Math.round(s * 100) / 100).replace(".", ",");
  }
  function periodFor(speed) {
    return Math.max(30, Math.round(PERIOD_MS / speed));
  }
  function meshPeriodFor(speed) {
    return Math.max(30, Math.round(MESH_PERIOD_MS / speed));
  }
  function loadStoredSpeed() {
    try {
      var raw = window.localStorage ?
        window.localStorage.getItem(SPEED_STORAGE_KEY) : null;
      if (raw === null || raw === undefined || raw === "") return null;
      var v = Number(raw);
      if (speedIsValid(v)) return v;
    } catch (err) { /* localStorage yok/engelli */ }
    return null;
  }
  function saveStoredSpeed(v) {
    try {
      if (window.localStorage) {
        window.localStorage.setItem(SPEED_STORAGE_KEY, String(v));
      }
    } catch (err) { /* yoksay */ }
  }
  function meshPlayLabel() {
    return "▶ Oynat (" + fmtSec(meshPeriodFor(playSpeed)) + " sn/nesil)";
  }
  function updateSpeedUi() {
    if (speedBox) speedBox.hidden = !multiGen;
    if (speedSelect) {
      speedSelect.disabled = !multiGen;
      speedSelect.value = String(playSpeed);
    }
    if (speedNote) {
      speedNote.textContent = multiGen ? (
        String(playSpeed) + "× · ana " + fmtSec(periodFor(playSpeed)) +
        " sn/nesil · 3B " + fmtSec(meshPeriodFor(playSpeed)) + " sn/nesil") : "";
    }
    if (btnMesh && activePlay !== "mesh") btnMesh.textContent = meshPlayLabel();
    if (btn && activePlay !== "main") btn.textContent = "Oynat";
  }
  function restartIfPlaying() {
    if (!timer || !activePlay) return;
    var kind = activePlay;
    var period = kind === "mesh" ? meshPeriodFor(playSpeed) : periodFor(playSpeed);
    clearInterval(timer);
    timer = setInterval(function () { setIndex((idx + 1) % N); }, period);
  }
  function setSpeed(v, persist) {
    var numVal = Number(v);
    if (!speedIsValid(numVal)) return;
    playSpeed = numVal;
    if (persist !== false) saveStoredSpeed(playSpeed);
    updateSpeedUi();
    restartIfPlaying();
  }
  function initSpeed() {
    var stored = loadStoredSpeed();
    playSpeed = stored !== null ? stored : 1;
    updateSpeedUi();
    if (speedSelect) {
      speedSelect.addEventListener("change", function () {
        setSpeed(speedSelect.value, true);
      });
    }
    if (prefersReduced && speedBox) {
      speedBox.title =
        "Hareket azaltma açık: otomatik dönüş kapalı, oynatma yalnız elle başlar.";
    }
  }
  function stopPlay() {
    if (timer) { clearInterval(timer); timer = null; }
    activePlay = null;
    btn.textContent = "Oynat";
    if (btnMesh) btnMesh.textContent = meshPlayLabel();
  }
  function startPlay(kind) {
    stopPlay();
    activePlay = kind;
    var period = kind === "mesh" ? meshPeriodFor(playSpeed) : periodFor(playSpeed);
    timer = setInterval(function () { setIndex((idx + 1) % N); }, period);
    if (kind === "mesh") {
      if (btnMesh) btnMesh.textContent = "⏸ Duraklat";
    } else {
      btn.textContent = "Duraklat";
    }
  }
  /* İki oynatma kaynağı: altta genel (1×: 1.2 sn/nesil); panel1'de 3B morf
     (1×: 0.6 sn/nesil). Etkin süre seçili hızla ölçeklenir; farklı kaynakta
     düğmeye basmak o kaynağı kendi hızında başlatır. */
  function togglePlay(kind) {
    if (timer && activePlay === kind) { stopPlay(); return; }
    startPlay(kind);
  }
  slider.addEventListener("input", function () {
    setIndex(Number(slider.value));
  });
  btn.addEventListener("click", function () { togglePlay("main"); });
  if (btnMesh) {
    btnMesh.addEventListener("click", function () {
      togglePlay("mesh");
    });
  }
  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target && ev.target.tagName) ?
      ev.target.tagName.toLowerCase() : "";
    if (tag === "input" || tag === "select" || tag === "textarea" ||
      tag === "button") return;
    if (ev.key === "ArrowRight") setIndex(idx + 1);
    if (ev.key === "ArrowLeft") setIndex(idx - 1);
  });
  initSpeed();
  setIndex(0);
})();
"""


@dataclass(slots=True)
class PlayerBuilder:
    """Snapshot paketlerini tek sayfalık HTML oynatıcıya derleyen sınıf.

    Attributes:
        snapshots_root: A8 çıktısı ``gen_NNN`` paketlerinin kök dizini
            (plan.md §14.2: ``evolution_snapshots/`` — A9 salt okur).
        verify_integrity: ``True`` (varsayılan) ise her paketin SHA-256
            bütünlüğü ``verify_hashes`` ile yeniden hesaplanır (bozuk paket
            Türkçe uyarıyla atlanır). ``False`` (``--fast``) yalnız bu taramayı
            atlar; manifest doğrulaması ve okuma kuralları aynı kalır.
    """

    snapshots_root: Path = Path("evolution_snapshots")
    verify_integrity: bool = True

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
        self,
        run_dir: Path,
        out_path: Path,
        *,
        chain_root: Path | None = None,
        compact: bool | None = None,
        max_full_gens: int | None = None,
    ) -> tuple[Path, list[dict[str, Any]]]:
        """GERÇEK koşum kökünden oynatıcı üretir; rapor için payload döner.

        Args:
            run_dir: Koşum çıktı kökü (ör. ``artifacts/gen0_run``); altındaki
                ``gen_NNN`` paketleri manifest üzerinden keşfedilir.
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).
            chain_root: Zincir kökü ipucu (``--from-chain``); rapordaki
                ``run_generations_report.json`` ve ``epoch_times.json`` önce
                burada aranır.
            compact: ``True`` surf/uçuş tekilleştirmesi (``surf_ref`` +
                ``evo-surfs``); ``None`` → 60'tan fazla nesilde otomatik.
            max_full_gens: Çapa seyreltmesi (tam nesil üst sınırı; diğerleri
                hafif). Verilirse ``compact`` örtük açılır.

        Returns:
            ``(yazılan HTML yolu, nesil payload sözlükleri)``.

        Raises:
            FileNotFoundError: ``run_dir`` dizini yoksa.
            ValueError: Geçerli hiçbir nesil payload'ı toplanamadıysa.
        """
        payloads = self.collect_from_run(run_dir, chain_root=chain_root)
        if not payloads:
            raise ValueError(
                f"{run_dir} altında timelapse'e alınabilir gen_NNN paketi yok"
            )
        source = f"{run_dir} (GERÇEK koşum — orchestrator run-gen0)"
        rendered = self._render_and_write(
            payloads, out_path, source, compact=compact, max_full_gens=max_full_gens
        )
        return rendered, payloads

    def collect_from_runs(
        self, run_dirs: Sequence[Path], *, chain_root: Path | None = None
    ) -> list[dict[str, Any]]:
        """Birden çok gerçek koşum kökünü BİRLEŞTİRİP payload listesi döner.

        5-nesil tasarım-evrimi animasyonunun veri kaynağıdır: her kök
        ``collect_from_run`` ile okunur, payload'lar nesil numarasına göre
        artan sıralanır ve tek HTML'e gömülür. Aynı nesil numarası iki kökte
        de bulunursa İLK kökteki payload kullanılır ve Türkçe uyarı basılır
        (deterministik birleşim; sonradan gelen kök sessizce ezmez).

        Args:
            run_dirs: Koşum çıktı kökleri (``--from-run`` birden çok kez).
            chain_root: Zincir kökü ipucu (``--from-chain``); her kök için
                rapor/süre dosyaları önce burada aranır.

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
            for payload in self.collect_from_run(run_dir, chain_root=chain_root):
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
        # Şampiyon: köklerin raporlarından gelen adaylar arasından render
        # edilen nesillerde bulunan rapor şampiyonu kazanır; yalnız tahmini
        # adaylar varsa tüm birleşik liste üzerinden tekrar hesaplanır.
        champs: list[dict[str, Any]] = []
        for payload in merged:
            champ = payload.get("champion")
            if isinstance(champ, dict) and champ not in champs:
                champs.append(champ)
        gens_in = {_payload_generation(p) for p in merged}
        chosen: dict[str, Any] | None = None
        non_estimated = [ch for ch in champs if not ch.get("estimated")]
        if non_estimated:
            for champ in non_estimated:
                if _int_or_none(champ.get("generation")) in gens_in:
                    chosen = champ
                    break
            if chosen is None:
                chosen = non_estimated[0]
        elif any(ch.get("estimated") for ch in champs):
            chosen = _estimate_champion(merged)
        for payload in merged:
            payload["champion"] = chosen
        return merged

    def build_from_runs(
        self,
        run_dirs: Sequence[Path],
        out_path: Path,
        *,
        chain_root: Path | None = None,
        compact: bool | None = None,
        max_full_gens: int | None = None,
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
            chain_root: Zincir kökü ipucu (``--from-chain``).
            compact: ``True`` surf/uçuş tekilleştirmesi (``surf_ref`` +
                ``evo-surfs``/``evo-flights``); ``None`` → 60'tan fazla nesilde
                otomatik; ``False`` → eski satır içi biçim. 60'tan fazla
                koşumda ``chain_root`` verilmişse üst bilgi etiketi kök özeti
                olur (500 dizin yolu yerine).
            max_full_gens: Çapa seyreltmesi: şampiyon/promoted/ilk/son + her
                k. nesil tam, diğerleri hafif (bkz. ``_full_generation_indexes``).
                Verilirse ``compact`` örtük açılır.

        Returns:
            ``(yazılan HTML yolu, birleşik nesil payload sözlükleri)``.

        Raises:
            FileNotFoundError: Köklerden biri dizin değilse.
            ValueError: Hiçbir kökten geçerli nesil payload'ı toplanamadıysa.
        """
        payloads = self.collect_from_runs(run_dirs, chain_root=chain_root)
        if not payloads:
            raise ValueError(
                "Verilen koşum köklerinde timelapse'e alınabilir gen_NNN "
                "paketi yok: " + ", ".join(str(d) for d in run_dirs)
            )
        if chain_root is not None and len(run_dirs) > _AUTO_COMPACT_GENS:
            # 60+ koşumluk zincirde (ör. 500 nesil) üst bilgiye 500 dizin yolu
            # dizmek yerine kök özeti yazılır; küçük zincirlerde etiket
            # --from-run ×N ile birebir aynı kalır (bayt benzer çıktı).
            source = f"{chain_root} (GERÇEK koşum — {len(payloads)} nesil · zincir)"
        else:
            source = (
                " + ".join(str(d) for d in run_dirs)
                + f" (GERÇEK koşum — {len(payloads)} nesil birleşik)"
            )
        rendered = self._render_and_write(
            payloads, out_path, source, compact=compact, max_full_gens=max_full_gens
        )
        return rendered, payloads

    def _render_and_write(
        self,
        payloads: list[dict[str, Any]],
        out_path: Path,
        source_label: str,
        *,
        compact: bool | None = None,
        max_full_gens: int | None = None,
    ) -> Path:
        """Payload'ları şablona gömüp yazar (``build``/``build_from_run`` ortak).

        Args:
            payloads: ``collect``/``collect_from_run`` çıktısı nesil payload'ları.
            out_path: Çıktı HTML dosyası (veya ``index.html`` yazılacak dizin).
            source_label: Üst bilgiye yazılan veri kaynağı etiketi.
            compact: ``True`` → ``surf_ref``/``EVO_SURFS`` + ``flight_ref``/
                ``EVO_FLIGHTS`` tekilleştirmesi (``<script id="evo-surfs">``).
                ``None`` → 60'tan fazla nesilde otomatik; ``False`` → eski
                satır içi biçim (``entry["mesh"]``, ``entry["surf"]``,
                ``entry["flight"]`` korunur).
            max_full_gens: Çapa seyreltmesi (``_full_generation_indexes``):
                çapa + her k. nesil tam, diğerleri hafif (tel kafes özeti,
                seyreltik uçuş noktaları); verilirse ``compact`` örtük açılır.

        Returns:
            Yazılan HTML dosyasının gerçek yolu.

        Raises:
            ValueError: Hiç uygun nesil payload'ı toplanamadıysa.
        """
        if not payloads:
            raise ValueError("Timelapse için en az bir nesil snapshot gerekli")
        use_compact = (
            len(payloads) > _AUTO_COMPACT_GENS if compact is None else bool(compact)
        )
        if max_full_gens is not None:
            use_compact = True
        # 🏆 Şampiyon bölümü (sayfanın en altı): veri payload'lardaki
        # "champion" alanından; yoksa (demo/eski çıktı) en iyi skorlu nesne
        # "tahmini" olarak seçilir; ölçülebilir metrik yoksa bölüm hidden.
        champion = _champion_for_render(_resolve_champion(payloads), payloads)
        full_indexes = _full_generation_indexes(
            payloads,
            max_full_gens,
            _int_or_none(champion.get("generation"))
            if isinstance(champion, dict)
            else None,
        )
        surfs: dict[str, Any] = {}
        surf_ids: dict[str, str] = {}
        flights: dict[str, Any] = {}
        flight_ids: dict[str, str] = {}
        data: list[dict[str, Any]] = []
        for index, p in enumerate(payloads):
            light = full_indexes is not None and index not in full_indexes
            entry: dict[str, Any] = {
                "generation": p["generation"],
                "metrics": p["metrics"],
            }
            # Hafif nesilde tel kafesin yalnız nokta/kesim + meta özeti gömülür
            # (kopya nodes/segments/provenance yok); tam nesilde mesh aynen.
            entry["mesh"] = _slim_mesh(p.get("mesh")) if light else p["mesh"]
            if use_compact:
                # Demo uçuş eğrisi tekilleştirilir: 30 nesilde 3 benzersiz
                # eğri EVO_FLIGHTS sözlüğünde bir kez, nesillerde flight_ref.
                rows = p.get("flight_rows")
                if isinstance(rows, list) and rows:
                    entry["flight_ref"] = _shared_ref("f", rows, flights, flight_ids)
                else:
                    entry["flight"] = rows if isinstance(rows, list) else []
            else:
                entry["flight"] = p["flight_rows"]
            entry["mode"] = p.get("mode", "demo")
            entry["real"] = _thin_real_series(p.get("real")) if light else p.get("real")
            entry["mesh_placeholder"] = bool(p.get("mesh_placeholder"))
            entry["graph_placeholder"] = bool(p.get("graph_placeholder"))
            # 3B panel yüzeyi: mesh JSON'dan deterministik türetim (mesh'in
            # kendisi değişmez; iskelet sayısal değilse/eksikse alan eklenmez).
            # --compact: aynı yüzey (içerik özeti aynı) tek kez EVO_SURFS'a
            # girer, nesil yalnız surf_ref taşır (g.surf || EVO_SURFS[...]).
            surf = derive_surface(p.get("mesh"))
            if surf is not None:
                if use_compact:
                    entry["surf_ref"] = _shared_ref("s", surf, surfs, surf_ids)
                else:
                    entry["surf"] = surf
            wall = p.get("wall_s")
            if (
                isinstance(wall, (int, float))
                and not isinstance(wall, bool)
                and math.isfinite(float(wall))
            ):
                entry["wall_s"] = float(wall)
            # 5-8. paneller: gerçek koşum kökünün yan dosyaları payload'dan
            # gelir (aircraft_def / autopilot_def / evolution_diff /
            # flight_summaries); yoksa (demo/eski çıktı) mesh + metriklerden
            # dürüst fallback türetilir.
            genome = p.get("genome")
            if not isinstance(genome, dict):
                genome = _derive_genome(None, p.get("mesh"))
            if isinstance(genome, dict) and genome:
                entry["genome"] = genome
            selection = p.get("selection")
            if not isinstance(selection, dict):
                selection = _summarize_selection(None, p.get("metrics"))
            if isinstance(selection, dict) and selection:
                entry["selection"] = selection
            outcomes = p.get("outcomes")
            if not isinstance(outcomes, dict):
                outcomes = _summarize_outcomes(None, p.get("metrics"))
            if isinstance(outcomes, dict) and outcomes:
                entry["outcomes"] = outcomes
            autopilot = p.get("autopilot")
            if isinstance(autopilot, dict) and autopilot:
                entry["autopilot"] = autopilot
            for list_key in ("actions", "blocks_added", "profile_changes"):
                value = p.get(list_key)
                if isinstance(value, list) and value:
                    entry[list_key] = value
            data.append(entry)
        if use_compact and isinstance(champion, dict):
            # Şampiyon nesli listede değilse gömülen surf da tekilleştirilir
            # (CHAMP.surf || EVO_SURFS[CHAMP.surf_ref]); mesh özeti genomdan.
            champion = _compact_champion(champion, surfs, surf_ids)
        # "</" kaçışı: JSON'un <script> bloğunu erken kapatmasını engeller.
        data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        champion_html = _render_champion_section(champion)
        champion_data = _champion_json(champion)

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
            .replace("%%CHAMPION_SECTION%%", champion_html)
            .replace("%%CHAMPION_DATA%%", champion_data)
            .replace("%%EVO_SURFS%%", _embed_json(surfs))
            .replace("%%EVO_FLIGHTS%%", _embed_json(flights))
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

    def collect_from_run(
        self, run_dir: Path, *, chain_root: Path | None = None
    ) -> list[dict[str, Any]]:
        """GERÇEK koşum kökündeki ``gen_NNN`` paketlerini manifestle keşfeder.

        Keşif ve yol çözümü A8 okuma API'siyledir (
        ``snapshots.reader.load_manifest`` + ``resolve_manifest_paths``);
        ``verify_integrity`` açıkken (varsayılan) bütünlük ``verify_hashes`` ile
        yeniden hesaplanır. Manifesti okunamayan, bütünlüğü bozulan veya
        ``metrics.json``'u okunamayan paket **Türkçe uyarıyla tamamen atlanır**
        (uydurma veriyle doldurulmaz). ``--fast`` (``verify_integrity=False``)
        yalnız SHA-256 taramasını atlar; bozuk paket o zaman atlanmaz.

        ``champion_flight.jsonl`` artık TAMAMI ``json.loads`` edilmez: akışlı
        seyreltme (``_stream_real_series``) satırları sayar, yalnız seçilen
        ``stride`` satırları + şema sondası ilk 50 satırı parse eder; nokta
        seçimi eski yolla (``_read_jsonl_rows`` + ``_extract_real_series``)
        birebir aynıdır.

        Payload alanları ``collect()`` ile ortaktır; gerçek koşuma özgü olanlar::

            "mode": "real"
            "real": {"schema": {...}, "points": [[t, alt, cross]...],
                     "meta": {...}} | None
            "flight_rows": list[dict]  # uydurma referans (overlay karşılaştırma)
            "mesh_placeholder": bool
            "graph_placeholder": bool

        Args:
            run_dir: Koşum çıktı kökü (ör. ``artifacts/gen0_run``).
            chain_root: Zincir kökü ipucu (``--from-chain``); ``epoch_times.json``
                ve ``run_generations_report.json`` önce burada aranır.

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
        # Zincir kökü raporu (şampiyon + seçim/skor) ve koşum kökü yan
        # dosyaları (otopilot tanımı + evrim farkı) bu kök için bir kez okunur.
        chain_report, report_root = _find_run_report(run_dir, chain_root)
        report_entries = _report_generations(chain_report)
        autopilot = _summarize_autopilot(run_dir)
        diff = _summarize_diff_file(run_dir / _DIFF_NAME)
        diff_actions = diff["actions"] if diff else []
        diff_blocks = diff["blocks_added"] if diff else []
        diff_profile = diff["profile_changes"] if diff else []
        gen_dirs = sorted(
            p for p in run_dir.iterdir()
            if p.is_dir() and p.name.startswith("gen_")
        )
        for gen_dir in gen_dirs:
            try:
                manifest: ManifestDict = load_manifest(gen_dir)
                paths = resolve_manifest_paths(manifest, gen_dir)
                if self.verify_integrity:
                    report = verify_hashes(gen_dir)
                else:
                    report = None
            except (OSError, TypeError, ValueError) as exc:
                print(
                    f"UYARI: {gen_dir.name} paketi atlandı "
                    f"(manifest/bütünlük hatası: {exc})",
                    file=sys.stderr,
                )
                continue
            if report is not None and not report.valid:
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
            real, row_count = self._read_run_flight_series(gen_dir, paths)
            if row_count and real is None:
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
                    "flight_source": "jsonl" if row_count else "yok",
                    "mode": "real",
                    "real": real,
                    "mesh_placeholder": mesh_placeholder,
                    "graph_placeholder": graph_placeholder,
                    # 5-8. paneller + şampiyon kartı verisi (koşum kökü yan
                    # dosyaları; yoksa mesh/metrikten nazik fallback).
                    "genome": _derive_genome(run_dir, mesh),
                    "autopilot": autopilot,
                    "actions": diff_actions,
                    "blocks_added": diff_blocks,
                    "profile_changes": diff_profile,
                    "selection": _summarize_selection(
                        report_entries.get(int(manifest["generation"])), metrics
                    ),
                    "outcomes": _summarize_outcomes(run_dir, metrics),
                }
            )
        wall_times = _load_epoch_wall_times(run_dir, chain_root)
        if wall_times:
            for payload in payloads:
                wall = wall_times.get(int(payload["generation"]))
                if wall is not None:
                    payload["wall_s"] = float(wall)
        champion: dict[str, Any] | None = None
        if chain_report is not None:
            champion = _champion_from_report(
                chain_report, run_dir, report_root, payloads
            )
        if champion is None:
            champion = _estimate_champion(payloads, chain_report)
        for payload in payloads:
            payload["champion"] = champion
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

    def _resolve_flight_path(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> Path | None:
        """Okunabilir ``champion_flight.jsonl`` yolunu çözer; yoksa uyarır."""
        path = paths.get("champion_flight")
        if path is None:
            print(
                f"UYARI: {gen_dir.name} manifest'te champion_flight kaydı "
                "yok — gerçek seri yerine uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return None
        if not path.is_file():
            print(
                f"UYARI: {gen_dir.name} champion_flight dosyası diskte yok — "
                "gerçek seri yerine uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return None
        if path.suffix.lower() == ".parquet":
            print(
                f"UYARI: {gen_dir.name} champion_flight .parquet — satır "
                "okuma Faz 1'de (pyarrow); uydurma referans gösterilecek.",
                file=sys.stderr,
            )
            return None
        return path

    def _read_run_flight(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> list[dict[str, Any]]:
        """Gerçek ``champion_flight.jsonl`` satırlarının TAMAMI (eski yol).

        Toplu okuma: yalnız tanılama/karşılaştırma için tutulur; üretim yolu
        ``_read_run_flight_series`` (akışlı seyreltme) kullanır.
        """
        path = self._resolve_flight_path(gen_dir, paths)
        if path is None:
            return []
        return _read_jsonl_rows(path)

    def _read_run_flight_series(
        self, gen_dir: Path, paths: dict[str, Path]
    ) -> tuple[dict[str, Any] | None, int]:
        """Gerçek ``champion_flight.jsonl`` → ``(gerçek seri, satır sayısı)``.

        Akışlı seyreltme (``_stream_real_series``): dosyanın tamamı parse
        edilmez, yalnız şema sondası + seçilen ``stride`` satırları parse
        edilir. Dosya yok/parquet ise uyarı basılır, ``(None, 0)`` döner.
        """
        path = self._resolve_flight_path(gen_dir, paths)
        if path is None:
            return None, 0
        return _stream_real_series(path)


# --------------------------------------------------------------------- yardımcı


def _load_epoch_wall_times(
    run_dir: Path, chain_hint: Path | None = None
) -> dict[int, float]:
    """Zincir kökündeki süre kaydından ``nesil → duvar süresi (sn)`` haritası.

    ``run_generations`` her nesil sonunda ``<out_root>/epoch_times.json``
    (``epochs[].wall_s``) ve zincir sonunda ``<out_root>/run_generations_report.json``
    yazar. Bir koşum kökü ``<out_root>/artifacts/genN_run`` olduğundan zincir
    kökü ``run_dir.parent.parent``'dır; ``--from-chain`` bu kökü
    ``chain_hint`` olarak açıkça verir (ilk sırada denenir). Geriye uyum için
    ``run_dir.parent`` ve ``run_dir`` de denenir. Dosya yoksa/bozuksa boş
    harita döner (oynatıcı süre olmadan normal çalışır).
    """
    bases: list[Path] = [run_dir.parent.parent, run_dir.parent, run_dir]
    if chain_hint is not None:
        bases.insert(0, chain_hint)
    for base in dict.fromkeys(bases):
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


# ------------------------------------------- 5-8. paneller + şampiyon yardımcıları


def _finite_num(value: Any) -> float | None:
    """Sonlu sayıysa ``float`` döndürür; bool/NaN/inf/eksik değer → ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _first_num(*values: Any) -> float | None:
    """Verilen değerlerden ilk sonlu sayıyı döndürür (yoksa ``None``)."""
    for value in values:
        number = _finite_num(value)
        if number is not None:
            return number
    return None


def _int_or_none(value: Any) -> int | None:
    """``bool`` olmayan tam sayıysa ``int`` döndürür; değilse ``None``."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _payload_generation(payload: Any) -> int | None:
    """Payload sözlüğündeki nesil numarası (tam sayı değilse ``None``)."""
    if not isinstance(payload, dict):
        return None
    gen = payload.get("generation")
    if isinstance(gen, bool):
        return None
    if isinstance(gen, int):
        return gen
    if isinstance(gen, float) and math.isfinite(gen) and gen.is_integer():
        return int(gen)
    return None


def _g_component(max_g: float) -> float:
    """G ceza bileşeni (W10, ``orchestrator.selection._g_component`` kopyası).

    ``g <= 3.0`` → 0.0 (3,0 altında ödül YOK); ``3.0 < g < 4.0`` → ``−(g−3)``;
    ``g >= 4.0`` → −1.0. Yalnız rapor yokken tahmini skor içindir.
    """
    if max_g <= 3.0:
        return 0.0
    return max(-1.0, -(max_g - 3.0))


def _estimate_composite_score(metrics: Any) -> float | None:
    """``metrics.json`` sözlüğünden W10 bileşik skorunu tahmin eder (rapor yoksa).

    ``orchestrator.selection`` W10 formülünün stdlib kopyası:
    ``(1.0·tam + 0.25·yarı + 0.20·G_içerik + 0.10·TS_içerik) / 1.55`` (sabit
    payda; eksik anahtar 0). G anahtarı önceliği ``max_g_land_p90`` →
    ``max_g_robust`` → ``max_g_p99`` → ``max_g_peak``; G cezası yalnız g > 3,0
    için; tailstrike bileşeni ``−min(1.0, 10.0·rate)``. Hiçbir başarı/G
    bileşeni yoksa ``None``.
    """
    if not isinstance(metrics, dict):
        return None

    def rate(value: Any) -> float | None:
        number = _finite_num(value)
        return None if number is None else min(1.0, max(0.0, number))

    success = rate(metrics.get("success_rate"))
    if success is None:
        success = rate(metrics.get("full_success_rate"))
    partial = rate(metrics.get("partial_success_rate"))
    tail = rate(metrics.get("tailstrike_rate"))
    g_val = None
    for key in ("max_g_land_p90", "max_g_robust", "max_g_p99", "max_g_peak"):
        g_val = _finite_num(metrics.get(key))
        if g_val is not None:
            break
    if success is None and partial is None and g_val is None:
        return None
    pay = 0.0
    if success is not None:
        pay += 1.0 * success
    if partial is not None:
        pay += 0.25 * partial
    if g_val is not None:
        pay += 0.20 * _g_component(max(0.0, g_val))
    if tail is not None and tail > 0.0:
        pay += 0.10 * (-min(1.0, 10.0 * tail))
    return min(1.0, max(0.0, pay / 1.55))


def _derive_genome(
    run_dir: Path | None, mesh: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Nesil genomu: açıklık/alan/taper/uç burulma/kamber (+ kalınlık).

    Öncelik: ``<run_dir>/aircraft_def.json`` (``geometry`` + ``morph_genes``),
    yoksa mesh ``meta``/``wing``/``morph_genes`` alanları. Yalnız sonlu
    sayılar gömülür; hiç alan yoksa ``None``.
    """
    geom: dict[str, Any] = {}
    genes: dict[str, Any] = {}
    if run_dir is not None:
        adef = _safe_json(run_dir / _AIRCRAFT_DEF_NAME)
        if isinstance(adef, dict):
            if isinstance(adef.get("geometry"), dict):
                geom = adef["geometry"]
            if isinstance(adef.get("morph_genes"), dict):
                genes = adef["morph_genes"]
    m = mesh if isinstance(mesh, dict) else {}
    meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
    wing = m.get("wing") if isinstance(m.get("wing"), dict) else {}
    mgenes: dict[str, Any] = {}
    if isinstance(meta.get("morph_genes"), dict):
        mgenes = meta["morph_genes"]
    elif isinstance(m.get("morph_genes"), dict):
        mgenes = m["morph_genes"]
    raw = {
        "wing_span_m": _first_num(
            geom.get("wingspan_m"), meta.get("wing_span_m"), m.get("wing_span_m")
        ),
        "wing_area_m2": _first_num(
            geom.get("wing_area_m2"), meta.get("wing_area_m2"), m.get("wing_area_m2")
        ),
        "sweep_deg": _first_num(
            geom.get("sweep_deg"), meta.get("sweep_deg"), wing.get("sweep_deg")
        ),
        "taper": _first_num(
            genes.get("taper"),
            mgenes.get("taper"),
            meta.get("taper_ratio"),
            wing.get("taper_ratio"),
        ),
        "tip_twist_deg": _first_num(
            genes.get("tip_twist_deg"),
            mgenes.get("tip_twist_deg"),
            meta.get("twist_tip_deg"),
            wing.get("twist_tip_deg"),
        ),
        "camber": _first_num(genes.get("camber"), mgenes.get("camber")),
        "camber_pos": _first_num(genes.get("camber_pos"), mgenes.get("camber_pos")),
        "thickness": _first_num(genes.get("thickness"), mgenes.get("thickness")),
    }
    out = {key: value for key, value in raw.items() if value is not None}
    return out or None


def _summarize_autopilot_file(path: Path | None) -> dict[str, Any] | None:
    """``autopilot_def.json`` → kazançlar + bloklar + ad/kategori özeti."""
    if path is None:
        return None
    data = _safe_json(path)
    if not isinstance(data, dict):
        return None
    raw_gains = data.get("gains") if isinstance(data.get("gains"), dict) else {}
    gains: dict[str, float] = {}
    for key, value in raw_gains.items():
        number = _finite_num(value)
        if number is not None:
            gains[str(key)] = number
    structure = data.get("structure") if isinstance(data.get("structure"), dict) else {}
    raw_blocks = (
        structure.get("blocks") if isinstance(structure.get("blocks"), list) else []
    )
    blocks = [str(block) for block in raw_blocks if isinstance(block, str)]
    out: dict[str, Any] = {"gains": gains, "blocks": blocks}
    for key in ("name", "family", "source"):
        if isinstance(data.get(key), str) and data[key]:
            out[key] = data[key]
    if not gains and not blocks:
        return None
    return out


def _summarize_autopilot(run_dir: Path | None) -> dict[str, Any] | None:
    """Koşum kökündeki ``autopilot_def.json`` özeti (yoksa ``None``)."""
    if run_dir is None:
        return None
    return _summarize_autopilot_file(run_dir / _AUTOPILOT_DEF_NAME)


def _summarize_diff(data: Any) -> dict[str, Any] | None:
    """``evolution_diff.json`` → aksiyonlar, kazanç farkları, blok/profil izi.

    Yalnız panel 6 ve şampiyon kartının ihtiyaç duyduğu hafif alanlar tutulur
    (ham dosya 5-10 KB; gömülen özet ≈ 1 KB).
    """
    if not isinstance(data, dict):
        return None
    actions: list[dict[str, Any]] = []
    raw_actions = data.get("actions")
    if isinstance(raw_actions, list):
        for action in raw_actions[:12]:
            if not isinstance(action, dict):
                continue
            item: dict[str, Any] = {}
            for key in ("target_param", "action_type", "direction", "fate", "detail"):
                value = action.get(key)
                if isinstance(value, str) and value:
                    item[key] = value
            if item:
                actions.append(item)
    gains_delta: dict[str, dict[str, float | None]] = {}
    raw_delta = data.get("gains_delta")
    if isinstance(raw_delta, dict):
        for key, value in raw_delta.items():
            if not isinstance(value, dict):
                continue
            before = _finite_num(value.get("before"))
            after = _finite_num(value.get("after"))
            if before is not None or after is not None:
                gains_delta[str(key)] = {"before": before, "after": after}
    raw_blocks = data.get("blocks_added")
    blocks_added = (
        [block for block in raw_blocks if isinstance(block, str)]
        if isinstance(raw_blocks, list)
        else []
    )
    raw_airframe = data.get("airframe_changed_fields")
    airframe = (
        [field for field in raw_airframe if isinstance(field, str)]
        if isinstance(raw_airframe, list)
        else []
    )
    profile_changes: list[dict[str, Any]] = []
    profile = data.get("profile_changes")
    if isinstance(profile, dict) and isinstance(profile.get("changed_phases"), list):
        for change in profile["changed_phases"][:6]:
            if not isinstance(change, dict):
                continue
            phase = change.get("phase")
            if not isinstance(phase, str) or not phase:
                continue
            item = {"phase": phase}
            for key in ("before_kt", "after_kt"):
                number = _finite_num(change.get(key))
                if number is not None:
                    item[key] = number
            if len(item) > 1:
                profile_changes.append(item)
    out: dict[str, Any] = {
        "actions": actions,
        "gains_delta": gains_delta,
        "blocks_added": blocks_added,
        "airframe_changed_fields": airframe,
        "profile_changes": profile_changes,
    }
    if isinstance(data.get("mode"), str) and data["mode"]:
        out["mode"] = data["mode"]
    return out


def _summarize_diff_file(path: Path | None) -> dict[str, Any] | None:
    """Dosyadan ``_summarize_diff`` (yok/bozuksa ``None``)."""
    if path is None:
        return None
    return _summarize_diff(_safe_json(path))


def _summarize_selection(
    gen_entry: dict[str, Any] | None, metrics: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Panel 7 verisi: aday skoru, eşleş. şampiyon skoru, tam başarı, terfi.

    Rapor ``generations[]`` kaydı varsa oradan; yoksa ``metrics`` üzerinden
    tahmini bileşik skor (``score_estimated: True``).
    """
    entry = gen_entry if isinstance(gen_entry, dict) else {}
    met = metrics if isinstance(metrics, dict) else {}
    out: dict[str, Any] = {}
    score = _finite_num(entry.get("score"))
    if score is not None:
        out["score"] = score
    else:
        estimated = _estimate_composite_score(met)
        if estimated is not None:
            out["score"] = estimated
            out["score_estimated"] = True
    paired = _finite_num(entry.get("paired_incumbent_score"))
    if paired is not None:
        out["paired_incumbent_score"] = paired
    success = _first_num(entry.get("success_rate"), met.get("full_success_rate"))
    if success is not None:
        out["success_rate"] = success
    promo = entry.get("promotion")
    if isinstance(promo, dict):
        decision = promo.get("decision")
        if isinstance(decision, str) and decision:
            out["promotion"] = decision
        margin = _finite_num(promo.get("margin"))
        if margin is not None:
            out["margin"] = margin
        champ_gen = _int_or_none(promo.get("champion_generation"))
        if champ_gen is not None:
            out["champion_generation"] = champ_gen
    return out or None


def _summarize_outcomes(run_dir: Path | None, metrics: Any) -> dict[str, Any] | None:
    """Panel 8 verisi: ``flight_summaries.json`` sayımları; yoksa metrik oranı.

    ``flight_summaries.json`` varsa gerçek uçuş başına ``outcome`` ve
    ``failure_reasons`` sayılır (``source: "flight_summaries"``). Yoksa
    ``metrics.json`` oranları (tam/kısmi/başarısız) + ``rca`` etiketleri
    ``source: "metrics"`` ile dürüstçe işaretlenir.
    """
    if run_dir is not None:
        raw = _safe_json(run_dir / _FLIGHT_SUMMARIES_NAME)
        if isinstance(raw, list) and raw:
            full = partial = failure = 0
            reasons: dict[str, int] = {}
            counted = 0
            for row in raw:
                if not isinstance(row, dict):
                    continue
                outcome = str(row.get("outcome") or "").lower()
                if outcome == "full_success":
                    full += 1
                elif outcome == "partial_success":
                    partial += 1
                elif outcome == "failure":
                    failure += 1
                else:
                    continue
                counted += 1
                row_reasons = row.get("failure_reasons")
                if isinstance(row_reasons, list):
                    for reason in row_reasons:
                        if isinstance(reason, str) and reason:
                            reasons[reason] = reasons.get(reason, 0) + 1
            if counted > 0:
                return {
                    "total": counted,
                    "full": full,
                    "partial": partial,
                    "failure": failure,
                    "reasons": reasons,
                    "source": "flight_summaries",
                }
    return _outcomes_from_metrics(metrics)


def _outcomes_from_metrics(metrics: Any) -> dict[str, Any] | None:
    """``metrics.json`` oranlarından yığılmış bar verisi (fallback)."""
    if not isinstance(metrics, dict):
        return None
    full = _finite_num(metrics.get("full_success_rate"))
    partial = _finite_num(metrics.get("partial_success_rate"))
    crash = _finite_num(metrics.get("crash_rate"))
    if full is None and partial is None and crash is None:
        return None
    f = max(0.0, full or 0.0)
    p = max(0.0, partial or 0.0)
    failure = min(1.0, max(0.0, 1.0 - f - p))
    reasons: dict[str, int] = {}
    rca = metrics.get("rca")
    if isinstance(rca, dict):
        for group in ("physical", "control"):
            labels = rca.get(group)
            if isinstance(labels, list):
                for label in labels:
                    if isinstance(label, str) and label:
                        reasons[label] = reasons.get(label, 0) + 1
    return {
        "total": None,
        "rates": {"full": round(f, 6), "partial": round(p, 6),
                  "failure": round(failure, 6)},
        "reasons": reasons,
        "source": "metrics",
    }


# ----------------------------------------------------- şampiyon (rapor + yedek)


def _find_run_report(
    run_dir: Path, chain_hint: Path | None = None
) -> tuple[dict[str, Any] | None, Path | None]:
    """Zincir kökündeki ``run_generations_report.json``'u bulur (yoksa None).

    ``--from-run`` kökü ``<zincir>/artifacts/genN_run`` biçimindedir; zincir
    kökü ``run_dir.parent.parent``'dır. ``--from-chain`` kökü açıkça
    ``chain_hint`` olarak verilir ve İLK sırada denenir; ardından geriye uyum
    için ``run_dir.parent.parent``, ``run_dir.parent`` ve ``run_dir`` gelir
    (``_load_epoch_wall_times`` ile aynı sıra).
    """
    bases: list[Path] = [run_dir.parent.parent, run_dir.parent, run_dir]
    if chain_hint is not None:
        bases.insert(0, chain_hint)
    for base in dict.fromkeys(bases):
        path = base / _REPORT_NAME
        if not path.is_file():
            continue
        data = _safe_json(path)
        if isinstance(data, dict):
            return data, base
    return None, None


def _report_generations(report: Any) -> dict[int, dict[str, Any]]:
    """Rapor ``generations[]`` listesini ``nesil → kayıt`` sözlüğüne çevirir."""
    out: dict[int, dict[str, Any]] = {}
    if not isinstance(report, dict):
        return out
    entries = report.get("generations")
    if not isinstance(entries, list):
        return out
    for item in entries:
        if not isinstance(item, dict):
            continue
        gen = _int_or_none(item.get("generation"))
        if gen is not None:
            out[gen] = item
    return out


def _load_snapshot_mesh(
    run_dir: Path | None,
    chain_root: Path | None,
    generation: int,
    snapshot_dir: Any = None,
) -> dict[str, Any] | None:
    """Şampiyon/taban neslin ``aircraft_mesh.json``'unu diskten bulur."""
    if run_dir is None:
        return None
    name = f"gen_{generation:03d}"
    cands: list[Path] = [run_dir / name]
    if run_dir.name == f"gen{generation}_run":
        cands.append(run_dir)
    cands.append(run_dir.parent / f"gen{generation}_run" / name)
    if chain_root is not None:
        cands.append(chain_root / "artifacts" / f"gen{generation}_run" / name)
    if isinstance(snapshot_dir, str) and snapshot_dir.strip():
        snap = Path(snapshot_dir.replace("\\", "/"))
        cands.append(snap)
        if chain_root is not None:
            parts = snap.parts
            for i in range(len(parts)):
                cands.append(chain_root.joinpath(*parts[i:]))
    seen: set[Path] = set()
    for cand in cands:
        if cand in seen:
            continue
        seen.add(cand)
        loaded = _safe_json(cand / _MESH_NAME)
        if isinstance(loaded, dict):
            return loaded
    return None


def _find_run_dir_for_generation(
    run_dir: Path | None,
    chain_root: Path | None,
    generation: int,
    snapshot_dir: Any = None,
) -> Path | None:
    """Neslin koşum kökünü (``genN_run`` — autopilot_def/evolution_diff) bulur."""
    if run_dir is None:
        return None
    names = (f"gen{generation}_run", f"gen_{generation:03d}_run")
    cands: list[Path] = []
    if run_dir.name in names:
        cands.append(run_dir)
    for name in names:
        cands.append(run_dir.parent / name)
    if chain_root is not None:
        for name in names:
            cands.append(chain_root / "artifacts" / name)
    if isinstance(snapshot_dir, str) and snapshot_dir.strip():
        snap = Path(snapshot_dir.replace("\\", "/"))
        cands.append(snap.parent)
        if chain_root is not None:
            parts = snap.parts
            for i in range(len(parts)):
                cands.append(chain_root.joinpath(*parts[i:]).parent)
    seen: set[Path] = set()
    for cand in cands:
        if cand in seen:
            continue
        seen.add(cand)
        if cand.is_dir() and (
            (cand / _DIFF_NAME).is_file() or (cand / _AUTOPILOT_DEF_NAME).is_file()
        ):
            return cand
    return None


def _champion_metrics(
    entry: dict[str, Any], metrics: dict[str, Any]
) -> dict[str, Any]:
    """Şampiyonun sayısal özeti: rapor nesil kaydı öncelikli, yoksa metrics."""
    def pick(*keys: str) -> float | None:
        for key in keys:
            for source in (entry, metrics):
                number = _finite_num(source.get(key))
                if number is not None:
                    return number
        return None

    out: dict[str, Any] = {}
    values = {
        "full_success_rate": pick("success_rate", "full_success_rate"),
        "partial_success_rate": pick("partial_success_rate"),
        "crash_rate": pick("crash_rate"),
        "max_g_p99": pick("max_g_p99"),
        "max_g_robust": _first_num(entry.get("max_g_robust")),
        "max_g_peak": pick("max_g_peak"),
        "tailstrike_rate": pick("tailstrike_rate"),
        "wall_s": _first_num(entry.get("wall_s")),
        "score": _first_num(entry.get("score")),
    }
    for key, value in values.items():
        if value is not None:
            out[key] = value
    for key in (
        "count",
        "seed",
        "actions_total",
        "actions_applied",
        "actions_skipped",
        "source_generation",
    ):
        int_val = _int_or_none(entry.get(key))
        if int_val is not None:
            out[key] = int_val
    for key in ("mode", "status"):
        if isinstance(entry.get(key), str) and entry[key]:
            out[key] = entry[key]
    return out


def _champion_promotion(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Rapor nesil kaydındaki ``promotion`` bloğunun hafif kopyası."""
    promo = entry.get("promotion")
    if not isinstance(promo, dict):
        return None
    out: dict[str, Any] = {}
    for key in ("decision", "note"):
        if isinstance(promo.get(key), str) and promo[key]:
            out[key] = promo[key]
    for key in ("candidate_score", "incumbent_score", "margin", "threshold"):
        number = _finite_num(promo.get(key))
        if number is not None:
            out[key] = number
    champ_gen = _int_or_none(promo.get("champion_generation"))
    if champ_gen is not None:
        out["champion_generation"] = champ_gen
    return out or None


def _baseline_summary(
    run_dir: Path | None,
    chain_root: Path | None,
    report: dict[str, Any] | None,
    payloads: list[dict[str, Any]],
    champion_generation: int | None,
) -> dict[str, Any] | None:
    """Tabana (gen 0; yoksa en küçük nesil) kıyas için özet."""
    by_gen: dict[int, dict[str, Any]] = {}
    for payload in payloads:
        gen = _payload_generation(payload)
        if gen is not None and gen not in by_gen:
            by_gen[gen] = payload
    entries = _report_generations(report)
    base_gen: int | None = None
    if 0 in by_gen or 0 in entries:
        base_gen = 0
    elif by_gen:
        base_gen = min(by_gen)
    elif entries:
        base_gen = min(entries)
    elif champion_generation is not None:
        base_gen = 0
    if base_gen is None:
        return None
    payload = by_gen.get(base_gen)
    entry = entries.get(base_gen, {})
    metrics = (
        payload.get("metrics")
        if isinstance(payload, dict) and isinstance(payload.get("metrics"), dict)
        else {}
    )
    mesh: dict[str, Any] | None = None
    if isinstance(payload, dict) and isinstance(payload.get("mesh"), dict):
        candidate = payload["mesh"]
        if candidate.get("points") or candidate.get("nodes"):
            mesh = candidate
    snapshot_dir = entry.get("snapshot_dir")
    if mesh is None:
        mesh = _load_snapshot_mesh(run_dir, chain_root, base_gen, snapshot_dir)
    base_run = _find_run_dir_for_generation(run_dir, chain_root, base_gen, snapshot_dir)
    genome = _derive_genome(base_run, mesh) or {}
    score = _finite_num(entry.get("score"))
    estimated = False
    if score is None:
        score = _estimate_composite_score(metrics)
        estimated = score is not None
    out: dict[str, Any] = {"generation": base_gen}
    if score is not None:
        out["score"] = score
        out["score_estimated"] = estimated
    full = _first_num(entry.get("success_rate"), metrics.get("full_success_rate"))
    partial = _first_num(
        entry.get("partial_success_rate"), metrics.get("partial_success_rate")
    )
    crash = _first_num(entry.get("crash_rate"), metrics.get("crash_rate"))
    g_p99 = _first_num(entry.get("max_g_p99"), metrics.get("max_g_p99"))
    g_rob = _first_num(entry.get("max_g_robust"), metrics.get("max_g_robust"))
    for key, value in (
        ("full_success_rate", full),
        ("partial_success_rate", partial),
        ("crash_rate", crash),
        ("max_g_p99", g_p99),
        ("max_g_robust", g_rob),
    ):
        if value is not None:
            out[key] = value
    for key in ("wing_span_m", "wing_area_m2", "taper", "tip_twist_deg"):
        value = genome.get(key)
        if value is not None:
            out[key] = value
    return out


def _champion_from_report(
    report: dict[str, Any],
    run_dir: Path,
    chain_root: Path | None,
    payloads: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """``run_generations_report.json`` → şampiyon sözlüğü (rapor yoksa None)."""
    raw = report.get("champion")
    if not isinstance(raw, dict):
        return None
    generation = _int_or_none(raw.get("generation"))
    if generation is None or generation < 0:
        return None
    entries = _report_generations(report)
    entry = entries.get(generation, {})
    payload = next(
        (p for p in payloads if _payload_generation(p) == generation), None
    )
    payload_metrics = (
        payload.get("metrics")
        if isinstance(payload, dict) and isinstance(payload.get("metrics"), dict)
        else {}
    )
    score = _finite_num(raw.get("score"))
    if score is None:
        score = _finite_num(entry.get("score"))
    snapshot_dir = raw.get("snapshot_dir")
    if not isinstance(snapshot_dir, str) or not snapshot_dir:
        snapshot_dir = entry.get("snapshot_dir")
    mesh: dict[str, Any] | None = None
    if isinstance(payload, dict) and isinstance(payload.get("mesh"), dict):
        candidate = payload["mesh"]
        if candidate.get("points") or candidate.get("nodes"):
            mesh = candidate
    if mesh is None:
        mesh = _load_snapshot_mesh(run_dir, chain_root, generation, snapshot_dir)
    champ_run = _find_run_dir_for_generation(
        run_dir, chain_root, generation, snapshot_dir
    )
    champion: dict[str, Any] = {
        "generation": generation,
        "score": score,
        "estimated": False,
        "source": _REPORT_NAME,
        "snapshot_dir": snapshot_dir if isinstance(snapshot_dir, str) else None,
        "generation_score": _finite_num(entry.get("score")),
        "promotion": _champion_promotion(entry),
        "metrics": _champion_metrics(entry, payload_metrics),
        "definition": _derive_genome(champ_run or run_dir, mesh),
        "autopilot": _summarize_autopilot(champ_run or run_dir),
        "diff": _summarize_diff_file(
            (champ_run or run_dir) / _DIFF_NAME
        ),
        "baseline": _baseline_summary(
            run_dir, chain_root, report, payloads, generation
        ),
    }
    gens_in = {_payload_generation(p) for p in payloads}
    if generation not in gens_in and isinstance(mesh, dict):
        # Şampiyon nesli render edilen kökler arasında değilse (kısmi seçim)
        # 3B yüzeyi şampiyon kartı için ayrıca gömülür.
        surf = derive_surface(mesh)
        if surf is not None:
            champion["surf"] = surf
            champion["mesh"] = {
                "points": mesh.get("points") or mesh.get("nodes") or [],
                "edges": mesh.get("edges") or mesh.get("segments") or [],
            }
    return champion


def _estimate_champion(
    payloads: list[dict[str, Any]], report: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Rapor yoksa en iyi skorlu (bileşik skor tahmini) nesneyi şampiyon seçer.

    Sonuç ``estimated: True`` ile işaretlenir; HTML'de "Şampiyon (tahmini)"
    olarak görünür. Hiçbir nesnede ölçülebilir metrik yoksa ``None``.
    """
    entries = _report_generations(report)
    best_idx: int | None = None
    best_score: float | None = None
    for index, payload in enumerate(payloads):
        if not isinstance(payload, dict):
            continue
        metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else {}
        gen = _payload_generation(payload)
        entry = entries.get(gen, {}) if gen is not None else {}
        score = _finite_num(entry.get("score"))
        if score is None:
            score = _estimate_composite_score(metrics)
        if score is None:
            continue
        if best_score is None or score > best_score + 1e-12:
            best_score, best_idx = score, index
    if best_idx is None or best_score is None:
        return None
    payload = payloads[best_idx]
    gen = _payload_generation(payload)
    entry = entries.get(gen, {}) if gen is not None else {}
    metrics = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else {}
    mesh = payload.get("mesh") if isinstance(payload.get("mesh"), dict) else None
    actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
    blocks = (
        payload.get("blocks_added")
        if isinstance(payload.get("blocks_added"), list)
        else []
    )
    profile = (
        payload.get("profile_changes")
        if isinstance(payload.get("profile_changes"), list)
        else []
    )
    diff: dict[str, Any] | None = None
    if actions or blocks or profile:
        diff = {
            "actions": actions,
            "gains_delta": {},
            "blocks_added": blocks,
            "airframe_changed_fields": [],
            "profile_changes": profile,
        }
    autopilot = payload.get("autopilot")
    champion: dict[str, Any] = {
        "generation": gen,
        "score": best_score,
        "estimated": True,
        "source": "tahmini — rapor yok, en iyi skorlu nesne",
        "snapshot_dir": (
            entry.get("snapshot_dir")
            if isinstance(entry.get("snapshot_dir"), str)
            else None
        ),
        "generation_score": _finite_num(entry.get("score")),
        "promotion": _champion_promotion(entry),
        "metrics": _champion_metrics(entry, metrics),
        "definition": _derive_genome(None, mesh),
        "autopilot": autopilot if isinstance(autopilot, dict) else None,
        "diff": diff,
        "baseline": _baseline_summary(None, None, report, payloads, gen),
    }
    return champion


def _resolve_champion(
    payloads: list[dict[str, Any]], report: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Payload'lardan şampiyon sözlüğünü seçer (yoksa tahmini/en iyi)."""
    gens_in = {
        gen for p in payloads if (gen := _payload_generation(p)) is not None
    }
    champs: list[dict[str, Any]] = []
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        champ = payload.get("champion")
        if isinstance(champ, dict) and champ not in champs:
            champs.append(champ)
    non_estimated = [ch for ch in champs if not ch.get("estimated")]
    if non_estimated:
        for champ in non_estimated:
            if _int_or_none(champ.get("generation")) in gens_in:
                return champ
        return non_estimated[0]
    return _estimate_champion(payloads, report)


def _champion_for_render(
    champion: dict[str, Any] | None, payloads: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Gömülecek şampiyon kopyası: nesil evo-data'da varsa surf tekrarı atılır."""
    if not isinstance(champion, dict):
        return None
    out = dict(champion)
    gens_in = {_payload_generation(p) for p in payloads}
    if _int_or_none(out.get("generation")) in gens_in:
        out.pop("surf", None)
        out.pop("mesh", None)
    cleaned = _json_clean(out)
    return cleaned if isinstance(cleaned, dict) else None


def _json_clean(value: Any) -> Any:
    """JSON-güvenli kopya: sonlu olmayan float'lar ``None``'a çevrilir."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_clean(item) for item in value]
    return str(value)


def _champion_json(champion: dict[str, Any] | None) -> str:
    """``<script id="evo-champion">`` gövdesi: JSON ya da ``null``."""
    if not isinstance(champion, dict):
        return "null"
    cleaned = _json_clean(champion)
    return json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )


# ------------------------------------------ gömülü veri tekilleştirme (W10 ölçek)


def _embed_json(value: Any) -> str:
    """``<script type="application/json">`` gövdesi: kompakt + ``</`` kaçışlı."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )


def _shared_ref(
    kind: str, value: Any, store: dict[str, Any], index: dict[str, str]
) -> str:
    """İçerik özetiyle tekilleştirilmiş referans (``s0``/``f0``...) döndürür.

    Aynı içerik (ör. 30 nesilde 9 benzersiz ``surf``) sözlükte tek kez
    tutulur; sonraki nesiller aynı ``*_ref`` dizesini paylaşır. ``kind``
    referans önekidir (``"s"`` surf, ``"f"`` uçuş eğrisi).
    """
    digest = hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()
    ref = index.get(digest)
    if ref is None:
        ref = f"{kind}{len(store)}"
        index[digest] = ref
        store[ref] = value
    return ref


def _compact_champion(
    champion: dict[str, Any], surfs: dict[str, Any], surf_ids: dict[str, str]
) -> dict[str, Any]:
    """``--compact``: şampiyon kartındaki satır içi ``surf``/``mesh`` yerine
    ``surf_ref`` koyar (şampiyon nesli listede yoksa gömülen yüzey EVO_SURFS'a
    girer; 3B bilgi satırı genomdan türetilir)."""
    out = dict(champion)
    surf = out.pop("surf", None)
    out.pop("mesh", None)
    if isinstance(surf, dict):
        out["surf_ref"] = _shared_ref("s", surf, surfs, surf_ids)
    return out


def _thin_real_series(
    real: Any, max_points: int = _LIGHT_REAL_MAX_POINTS
) -> Any:
    """Hafif nesil girdisi için gerçek uçuş serisini seyreltir.

    İlk ve son nokta korunur; ``meta.stride`` etkin adımla güncellenir ve
    ``meta.light = True`` işaretlenir (ham ``raw_rows``/``sample_rate_hz``
    değişmez). Nokta sayısı zaten ``max_points`` altındaysa aynen döner.
    """
    if not isinstance(real, dict):
        return real
    points = real.get("points")
    if not isinstance(points, list) or len(points) <= max_points:
        return real
    step = max(1, math.ceil(len(points) / max_points))
    thinned = points[::step]
    if thinned and thinned[-1] is not points[-1]:
        thinned.append(points[-1])
    out = dict(real)
    out["points"] = thinned
    meta = dict(real["meta"]) if isinstance(real.get("meta"), dict) else {}
    stride = meta.get("stride")
    if isinstance(stride, int) and not isinstance(stride, bool) and stride > 0:
        meta["stride"] = stride * step
    meta["light"] = True
    out["meta"] = meta
    return out


def _slim_mesh(mesh: Any) -> dict[str, Any]:
    """Hafif nesil için tel kafes özeti: nokta/kesim + meta (kopya diziler yok).

    Gerçek mesh JSON'u ``points``/``edges`` dizilerini ``nodes``/``segments``
    altında birebir tekrarlar + ``provenance``/``wing`` taşır; hafif girdide
    yalnız çizim için gerekli nokta/kesim + meta (ve varsa üst düzey
    ``morph_genes``) kalır (~5 KB → ~1,4 KB).
    """
    if not isinstance(mesh, dict):
        return {}
    out: dict[str, Any] = {}
    points = mesh.get("points") or mesh.get("nodes")
    edges = mesh.get("edges") or mesh.get("segments")
    if isinstance(points, list):
        out["points"] = points
    if isinstance(edges, list):
        out["edges"] = edges
    if isinstance(mesh.get("meta"), dict):
        out["meta"] = mesh["meta"]
    if isinstance(mesh.get("morph_genes"), dict):
        out["morph_genes"] = mesh["morph_genes"]
    return out


def _full_generation_indexes(
    payloads: Sequence[dict[str, Any]],
    max_full_gens: int | None,
    champion_generation: int | None,
) -> set[int] | None:
    """``--max-full-gens K``: tam gömülecek nesil indeksleri (None → hepsi tam).

    Çapalar her zaman tamdır: ilk nesil, son nesil, şampiyon nesli ve terfi
    edilen (``selection.promotion == "promoted"``) nesiller. Kalan bütçe
    ``k = ceil(N / K)`` adımla eşit aralıklı dağıtılır (indeks 0, k, 2k, ...);
    çapa dışındaki nesiller hafif gömülür (bkz. ``_render_and_write``: tel
    kafes özeti + seyreltik uçuş noktaları + ``surf_ref``/``flight_ref``).
    Not: çapalar K'ya dâhil değildir; tam nesil sayısı K'yı çapa kadar aşabilir.
    """
    n = len(payloads)
    if max_full_gens is None or n == 0:
        return None
    full: set[int] = {0, n - 1}
    for i, payload in enumerate(payloads):
        if champion_generation is not None and (
            _payload_generation(payload) == champion_generation
        ):
            full.add(i)
        selection = payload.get("selection")
        if isinstance(selection, dict) and (
            str(selection.get("promotion", "")).lower() == "promoted"
        ):
            full.add(i)
    step = max(1, math.ceil(n / max(1, int(max_full_gens))))
    full.update(range(0, n, step))
    return full


def _fmt_tr(value: Any, digits: int = 2) -> str:
    """Türkçe ondalık virgüllü sayı; eksik/geçersiz değer "—"."""
    number = _finite_num(value)
    if number is None:
        return "—"
    return f"{number:.{digits}f}".replace(".", ",")


def _fmt_pct(rate: Any, digits: int = 1) -> str:
    """Oranı (0..1) yüzde metnine çevirir: 0.9 → "%90,0"."""
    number = _finite_num(rate)
    if number is None:
        return "—"
    return "%" + _fmt_tr(100.0 * number, digits)


def _fmt_signed(value: Any, digits: int, unit: str = "") -> str:
    """İşaretli fark metni: +15,0 puan / -0,154 g / 0,000."""
    number = _finite_num(value)
    if number is None:
        return "—"
    if abs(number) < 0.5 * 10 ** (-digits):
        return _fmt_tr(0.0, digits) + unit
    sign = "+" if number > 0 else "-"
    return sign + _fmt_tr(abs(number), digits) + unit


def _fmt_gain(value: Any) -> str:
    """Kazanç değeri: gereksiz sıfırlar atılır (0.48 → "0,48"; 150.0 → "150")."""
    number = _finite_num(value)
    if number is None:
        return "—"
    magnitude = abs(number)
    digits = 1 if magnitude >= 100 else (2 if magnitude >= 1 else 3)
    text = f"{number:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _champion_cmp_row(
    label: str, base_txt: str, champ_txt: str, delta_cls: str, delta_txt: str
) -> str:
    """Taban→şampiyon kıyas tablosunun tek satırı."""
    cls = ("delta " + delta_cls).strip()
    return (
        "<tr>"
        f"<td>{escape(label)}</td>"
        f"<td>{escape(base_txt)}</td>"
        f"<td>{escape(champ_txt)}</td>"
        f'<td class="{escape(cls, quote=True)}">{escape(delta_txt)}</td>'
        "</tr>"
    )


def _render_champion_section(champion: dict[str, Any] | None) -> str:
    """Sayfanın en altındaki "🏆 ŞAMPİYON" bölümünü statik HTML olarak üretir.

    Metinler Python'da üretilir (JS kapalıyken de okunur); JS yalnız
    ``#champion-canvas`` 3B sahnesini çizer. Şampiyon bilgisi yoksa bölüm
    ``hidden`` işaretlenir. Eksik her alan "—" ya da nazik boş notla karşılanır.
    """
    if (
        not isinstance(champion, dict)
        or _int_or_none(champion.get("generation")) is None
    ):
        return (
            '<section id="champion" class="champion" hidden '
            'aria-labelledby="champion-title">\n'
            '  <h2 id="champion-title">🏆 ŞAMPİYON</h2>\n'
            '  <p class="champion-empty">Şampiyon bilgisi yok (rapor ve '
            "ölçülebilir metrik bulunamadı) — bölüm gizlendi.</p>\n"
            "</section>"
        )
    gen = int(_int_or_none(champion.get("generation")) or 0)
    estimated = bool(champion.get("estimated"))
    tag = f"Gen {gen} — Şampiyon" + (" (tahmini)" if estimated else "")
    source_note = str(champion.get("source") or _REPORT_NAME)
    metrics = (
        champion.get("metrics") if isinstance(champion.get("metrics"), dict) else {}
    )
    definition = (
        champion.get("definition")
        if isinstance(champion.get("definition"), dict)
        else {}
    )
    autopilot = (
        champion.get("autopilot")
        if isinstance(champion.get("autopilot"), dict)
        else None
    )
    diff = champion.get("diff") if isinstance(champion.get("diff"), dict) else None
    baseline = (
        champion.get("baseline")
        if isinstance(champion.get("baseline"), dict)
        else None
    )
    promotion = (
        champion.get("promotion")
        if isinstance(champion.get("promotion"), dict)
        else None
    )

    parts: list[str] = []
    parts.append(
        '<section id="champion" class="champion" aria-labelledby="champion-title" '
        f'data-champion-gen="{gen}" '
        f'data-champion-estimated="{1 if estimated else 0}">'
    )
    parts.append(
        '  <h2 id="champion-title">🏆 ŞAMPİYON <span class="champion-tag">'
        f'{escape(tag)}</span> <span class="champion-src">kaynak: '
        f"{escape(source_note)}</span></h2>"
    )
    if promotion and isinstance(promotion.get("note"), str) and promotion["note"]:
        decision = promotion.get("decision")
        parts.append(
            '  <p class="champion-note">Terfi kararı: '
            f'<b>{escape(str(decision or "—"))}</b> — '
            f'{escape(promotion["note"])}</p>'
        )
    parts.append('  <div class="champion-grid">')
    parts.append('    <div class="champion-canvas-wrap">')
    parts.append(
        '      <canvas id="champion-canvas" width="560" height="330" '
        f'aria-label="Şampiyon 3B uçağı (Gen {gen}) — sürükle: döndür"></canvas>'
    )
    est_note = " · tahmini" if estimated else ""
    parts.append(
        '      <div class="legend"><span class="sw current"></span>Şampiyon 3B '
        f"yüzeyi (Gen {gen}{est_note}) — sürükle: döndür · tekerlek: zoom · "
        "çift tık: sıfırla</div>"
    )
    parts.append('      <div id="champion-mesh-info" class="info"></div>')
    parts.append("    </div>")
    parts.append('    <div class="champion-right">')

    # ---- istatistik kutuları
    score = _finite_num(champion.get("score"))
    gen_score = _finite_num(champion.get("generation_score"))
    if score is not None:
        score_txt = ("≈" if estimated else "") + _fmt_tr(score, 4)
    else:
        score_txt = "—"
    if estimated:
        score_sub = "rapor yok — metrikten bileşik skor (tahmini)"
    elif (
        gen_score is not None
        and score is not None
        and abs(gen_score - score) > 1e-9
    ):
        score_sub = "rapor şampiyon skoru · nesil kaydı " + _fmt_tr(gen_score, 4)
    else:
        score_sub = "rapor şampiyon skoru"
    full = _finite_num(metrics.get("full_success_rate"))
    partial = _finite_num(metrics.get("partial_success_rate"))
    crash = _finite_num(metrics.get("crash_rate"))
    g99 = _finite_num(metrics.get("max_g_p99"))
    grob = _finite_num(metrics.get("max_g_robust"))
    gpeak = _finite_num(metrics.get("max_g_peak"))
    count = _int_or_none(metrics.get("count"))
    seed = _int_or_none(metrics.get("seed"))
    a_total = _int_or_none(metrics.get("actions_total"))
    a_applied = _int_or_none(metrics.get("actions_applied"))
    wall = _finite_num(metrics.get("wall_s"))
    full_sub = (
        f"kısmi {_fmt_pct(partial)} · kaza {_fmt_pct(crash)}"
        if partial is not None or crash is not None
        else "—"
    )
    g99_sub_parts: list[str] = []
    if grob is not None:
        g99_sub_parts.append("sağlam G " + _fmt_tr(grob, 3) + " g")
    else:
        g99_sub_parts.append("sağlam G —")
    if gpeak is not None:
        g99_sub_parts.append("zirve " + _fmt_tr(gpeak, 3) + " g")
    eval_sub_parts: list[str] = []
    if seed is not None:
        eval_sub_parts.append(f"tohum {seed}")
    if a_total is not None:
        eval_sub_parts.append(f"aksiyon {a_applied or 0}/{a_total}")
    if wall is not None:
        eval_sub_parts.append("koşu " + _fmt_tr(wall, 1) + " sn")
    tiles = [
        ("Şampiyon skoru", score_txt, score_sub),
        ("Tam başarı", _fmt_pct(full), full_sub),
        (
            "max G p99",
            (f"{_fmt_tr(g99, 3)} g" if g99 is not None else "—"),
            " · ".join(g99_sub_parts),
        ),
        (
            "Değerlendirme",
            (f"{count} uçuş" if count else "—"),
            " · ".join(eval_sub_parts) if eval_sub_parts else "—",
        ),
    ]
    parts.append('      <div class="champion-tiles">')
    for label, value, sub in tiles:
        parts.append(
            '        <div class="c-tile">'
            f'<span class="c-lab">{escape(label)}</span>'
            f'<b class="c-val">{escape(value)}</b>'
            f'<span class="c-sub">{escape(sub)}</span></div>'
        )
    parts.append("      </div>")

    # ---- tanım özeti
    span = _finite_num(definition.get("wing_span_m"))
    area = _finite_num(definition.get("wing_area_m2"))
    taper = _finite_num(definition.get("taper"))
    twist = _finite_num(definition.get("tip_twist_deg"))
    sweep = _finite_num(definition.get("sweep_deg"))
    camber = _finite_num(definition.get("camber"))
    camber_pos = _finite_num(definition.get("camber_pos"))
    thickness = _finite_num(definition.get("thickness"))
    def_rows: list[tuple[str, str]] = []
    if span is not None:
        def_rows.append(("Kanat açıklığı", _fmt_tr(span, 2) + " m"))
    if area is not None:
        def_rows.append(("Kanat alanı", _fmt_tr(area, 2) + " m²"))
    if taper is not None:
        def_rows.append(("Taper", _fmt_tr(taper, 2)))
    if twist is not None:
        def_rows.append(("Uç burulma", _fmt_tr(twist, 1) + "°"))
    if camber is not None:
        camber_txt = "%" + _fmt_tr(100.0 * camber, 1)
        if camber_pos is not None:
            camber_txt += " (x" + _fmt_tr(camber_pos, 2) + ")"
        def_rows.append(("Kamber", camber_txt))
    if thickness is not None:
        def_rows.append(("Kalınlık", "%" + _fmt_tr(100.0 * thickness, 0)))
    if sweep is not None:
        def_rows.append(("Süpürme", _fmt_tr(sweep, 1) + "°"))
    morph_line = ""
    if camber is not None or camber_pos is not None or thickness is not None:
        gene_parts: list[str] = []
        if camber is not None or camber_pos is not None:
            camber_txt = "kamber " + (
                "%" + _fmt_tr(100.0 * camber, 1) if camber is not None else "—"
            )
            if camber_pos is not None:
                camber_txt += " (x" + _fmt_tr(camber_pos, 2) + ")"
            gene_parts.append(camber_txt)
        if thickness is not None:
            gene_parts.append("kalınlık %" + _fmt_tr(100.0 * thickness, 0))
        if taper is not None:
            gene_parts.append("taper " + _fmt_tr(taper, 2))
        if twist is not None:
            gene_parts.append("uç burulma " + _fmt_tr(twist, 1) + "°")
        morph_line = "morph_genes: " + " · ".join(gene_parts)
    elif def_rows:
        morph_line = (
            "morph_genes kaydı yok (taban geometri — taper/uç burulma mesh "
            "meta'dan)"
        )
    parts.append('      <div class="champion-block">')
    parts.append("        <h3>Tanım özeti</h3>")
    if def_rows:
        kv = "".join(
            f"<li><span>{escape(label)}</span><b>{escape(value)}</b></li>"
            for label, value in def_rows
        )
        parts.append(f'        <ul class="champion-kv">{kv}</ul>')
        if morph_line:
            parts.append(
                f'        <p class="champion-line">{escape(morph_line)}</p>'
            )
    else:
        parts.append(
            '        <p class="champion-line">Tanım verisi yok '
            "(aircraft_def.json / mesh meta bulunamadı).</p>"
        )
    parts.append("      </div>")

    # ---- otopilot değişimi
    auto_lines: list[str] = []
    ap_parts: list[str] = []
    if autopilot:
        if isinstance(autopilot.get("name"), str) and autopilot["name"]:
            extra: list[str] = []
            if isinstance(autopilot.get("family"), str) and autopilot["family"]:
                extra.append(autopilot["family"])
            if isinstance(autopilot.get("source"), str) and autopilot["source"]:
                extra.append(autopilot["source"])
            ap_parts.append(
                autopilot["name"] + (f" ({' · '.join(extra)})" if extra else "")
            )
        blocks = (
            autopilot.get("blocks")
            if isinstance(autopilot.get("blocks"), list)
            else []
        )
        if blocks:
            ap_parts.append("bloklar: " + " → ".join(str(b) for b in blocks))
    if ap_parts:
        auto_lines.append(
            f'<p class="champion-line">{escape(" · ".join(ap_parts))}</p>'
        )
    gains_delta = (
        diff.get("gains_delta")
        if isinstance(diff, dict) and isinstance(diff.get("gains_delta"), dict)
        else {}
    )
    if gains_delta:
        gain_items: list[str] = []
        for key, val in gains_delta.items():
            if not isinstance(val, dict):
                continue
            gain_items.append(
                f"<li><code>{escape(str(key))}</code> "
                f'{escape(_fmt_gain(val.get("before")))} → '
                f'<b>{escape(_fmt_gain(val.get("after")))}</b></li>'
            )
        if gain_items:
            auto_lines.append(
                '<ul class="champion-gains">' + "".join(gain_items) + "</ul>"
            )
    elif autopilot and isinstance(autopilot.get("gains"), dict) and autopilot["gains"]:
        gains_txt = " · ".join(
            f"{escape(str(k))} {escape(_fmt_gain(v))}"
            for k, v in autopilot["gains"].items()
        )
        auto_lines.append(
            f'<p class="champion-line">kazançlar: {gains_txt}</p>'
        )
    actions = (
        diff.get("actions")
        if isinstance(diff, dict) and isinstance(diff.get("actions"), list)
        else []
    )
    if actions:
        action_items: list[str] = []
        for action in actions[:10]:
            if not isinstance(action, dict):
                continue
            fate = str(action.get("fate") or "kayit")
            fcls = "".join(
                ch if (ch.isalnum() or ch == "_") else "_" for ch in fate.lower()
            )
            ftxt = _FATE_TR.get(fate.lower(), fate)
            action_items.append(
                f'<li><span class="fate fate-{escape(fcls, quote=True)}">'
                f"{escape(ftxt)}</span> "
                f'<code>{escape(str(action.get("target_param") or ""))}</code> — '
                f'{escape(str(action.get("detail") or ""))}</li>'
            )
        if action_items:
            auto_lines.append(
                '<ul class="champion-actions">' + "".join(action_items) + "</ul>"
            )
    extra_parts: list[str] = []
    if isinstance(diff, dict):
        blocks_added = (
            diff.get("blocks_added")
            if isinstance(diff.get("blocks_added"), list)
            else []
        )
        if blocks_added:
            extra_parts.append(
                "eklenen blok: " + ", ".join(str(b) for b in blocks_added)
            )
        airframe = (
            diff.get("airframe_changed_fields")
            if isinstance(diff.get("airframe_changed_fields"), list)
            else []
        )
        if airframe:
            extra_parts.append(
                "gövde alanları: " + ", ".join(str(x) for x in airframe)
            )
        profile = (
            diff.get("profile_changes")
            if isinstance(diff.get("profile_changes"), list)
            else []
        )
        prof_parts: list[str] = []
        for change in profile[:4]:
            if isinstance(change, dict) and change.get("phase"):
                prof_parts.append(
                    f"{change['phase']} {_fmt_gain(change.get('before_kt'))} → "
                    f"{_fmt_gain(change.get('after_kt'))} kt"
                )
        if prof_parts:
            extra_parts.append("profil: " + " · ".join(prof_parts))
    if extra_parts:
        auto_lines.append(
            f'<p class="champion-line">{escape(" · ".join(extra_parts))}</p>'
        )
    parts.append('      <div class="champion-block">')
    parts.append("        <h3>Otopilot değişimi</h3>")
    if auto_lines:
        parts.extend("        " + line for line in auto_lines)
    else:
        parts.append(
            '        <p class="champion-line">Otopilot değişim kaydı yok '
            "(evolution_diff.json / autopilot_def.json bulunamadı).</p>"
        )
    parts.append("      </div>")

    # ---- tabana kıyas (gen 0 → şampiyon)
    base_gen = _int_or_none(baseline.get("generation")) if baseline else None
    heading = (
        f"Tabana kıyas (Gen {base_gen} → Gen {gen})"
        if base_gen is not None
        else "Tabana kıyas"
    )
    parts.append('      <div class="champion-block">')
    parts.append(f"        <h3>{escape(heading)}</h3>")
    rows_html: list[str] = []
    base_notes: list[str] = []
    if baseline and base_gen is not None:
        b_full = _finite_num(baseline.get("full_success_rate"))
        if b_full is not None and full is not None:
            delta = (full - b_full) * 100.0
            cls = "up" if delta > 0.05 else ("down" if delta < -0.05 else "")
            rows_html.append(
                _champion_cmp_row(
                    "Tam başarı", _fmt_pct(b_full), _fmt_pct(full), cls,
                    _fmt_signed(delta, 1, " puan"),
                )
            )
        b_span = _finite_num(baseline.get("wing_span_m"))
        if b_span is not None and span is not None:
            rows_html.append(
                _champion_cmp_row(
                    "Kanat açıklığı", _fmt_tr(b_span, 2) + " m",
                    _fmt_tr(span, 2) + " m", "",
                    _fmt_signed(span - b_span, 2, " m"),
                )
            )
        b_area = _finite_num(baseline.get("wing_area_m2"))
        if b_area is not None and area is not None:
            rows_html.append(
                _champion_cmp_row(
                    "Kanat alanı", _fmt_tr(b_area, 2) + " m²",
                    _fmt_tr(area, 2) + " m²", "",
                    _fmt_signed(area - b_area, 2, " m²"),
                )
            )
        b_score = _finite_num(baseline.get("score"))
        if b_score is not None and score is not None:
            delta_score = score - b_score
            cls = (
                "up" if delta_score > 1e-9
                else ("down" if delta_score < -1e-9 else "")
            )
            label = "Skor" + (" (tahmini)" if baseline.get("score_estimated") else "")
            rows_html.append(
                _champion_cmp_row(
                    label, _fmt_tr(b_score, 4),
                    ("≈" if estimated else "") + _fmt_tr(score, 4),
                    cls, _fmt_signed(delta_score, 4),
                )
            )
        b_g = _finite_num(baseline.get("max_g_p99"))
        if b_g is not None and g99 is not None:
            delta_g = g99 - b_g
            cls = (
                "up" if delta_g < -0.0005
                else ("down" if delta_g > 0.0005 else "")
            )
            rows_html.append(
                _champion_cmp_row(
                    "max G p99", _fmt_tr(b_g, 3) + " g",
                    _fmt_tr(g99, 3) + " g", cls,
                    _fmt_signed(delta_g, 3, " g"),
                )
            )
        if baseline.get("score_estimated"):
            base_notes.append("taban skoru metrikten tahminidir (rapor kaydı yok)")
        if base_gen == gen:
            base_notes.append("şampiyon taban neslin kendisi")
        if not rows_html:
            base_notes.append("ortak kıyaslanabilir ölçüt bulunamadı")
    else:
        base_notes.append("Taban (Gen 0) verisi bulunamadı.")
    if rows_html:
        parts.append(
            '        <table class="champion-cmp"><thead><tr><th>Ölçüt</th>'
            f"<th>Taban (Gen {base_gen})</th><th>Şampiyon (Gen {gen})</th>"
            "<th>Fark</th></tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table>"
        )
    for note in base_notes:
        parts.append(f'        <p class="champion-line">{escape(note)}</p>')
    parts.append("      </div>")
    parts.append("    </div>")
    parts.append("  </div>")
    parts.append("</section>")
    return "\n".join(parts)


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


def _series_points(
    picked: Sequence[dict[str, Any]], schema: dict[str, str | None]
) -> list[list[float | None]]:
    """Seçilen satırları ``[t, alt, cross]`` noktalarına çevirir (ortak kural).

    Zaman/irtifa sayısal değilse satır atlanır; yatay sapma yoksa/numaralı
    değilse ``None`` olur. Yuvarlama: t 2 hane, alt 1 hane, cross 2 hane.
    """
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
    return points


def _series_payload(
    schema: dict[str, str | None],
    points: list[list[float | None]],
    raw_rows: int,
    stride: int,
) -> dict[str, Any] | None:
    """Nokta listesini ``_extract_real_series`` çıktı biçimine paketler."""
    if len(points) < 2:
        return None
    span = points[-1][0] - points[0][0]
    rate = round(raw_rows / span, 1) if isinstance(span, float) and span > 0 else None
    t_key, alt_key, cross_key = schema["t"], schema["alt"], schema["cross"]
    fields_note = f"{t_key}, {alt_key}" + (f", {cross_key}" if cross_key else "")
    return {
        "schema": schema,
        "points": points,
        "meta": {
            "raw_rows": raw_rows,
            "sample_rate_hz": rate,
            "fields": fields_note,
            "stride": stride,
        },
    }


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
    points = _series_points(picked, schema)
    return _series_payload(schema, points, len(rows), stride)


def _legacy_real_series(path: Path) -> tuple[dict[str, Any] | None, int]:
    """Eski tam okuma yolu: ``_read_jsonl_rows`` + ``_extract_real_series``."""
    rows = _read_jsonl_rows(path)
    real = _extract_real_series(rows) if rows else None
    return real, len(rows)


def _stream_real_series(path: Path) -> tuple[dict[str, Any] | None, int]:
    """JSONL'i satır satır tarayıp seyreltilmiş gerçek seriyi üretir (W10 ölçek).

    Eski yol (``_read_jsonl_rows`` + ``_extract_real_series``) 17 MB'lık
    ``champion_flight.jsonl`` dosyasının TAMAMINI ``json.loads`` ediyordu
    (~250 ms/nesil; 500 nesilde ~142 s). Burada:

    1. **Geçiş (sayım + sonda):** satırlar okunur, yalnız boşlukları atılmış
       hâli ``{`` ile başlayıp ``}`` ile biten satırlar aday (geçerli sözlük
       satırı) sayılır; ilk 50 aday şema sondası için parse edilir. Sözlük
       olamayacak satırlar (geçerli tekil/liste JSON ise sessizce atlanır;
       bozuk JSON ise eski okuyucudaki uyarı birebir basılır).
    2. **Geçiş (noktalar):** ``stride = max(1, ceil(N / 600))``; yalnız
       ``0, stride, 2*stride, ...`` indekslerindeki adaylar + son satır parse
       edilir (≈600 satır). Nokta kuralı ``_series_points``/``_series_payload``
       ile ortaktır → çıktı eski yolla **birebir aynı** (``schema``, ``points``,
       ``meta`` ve tüm yuvarlamalar dâhil).

    Eşdeğerlik gerekçesi: geçerli bir JSON nesnesi satırı tanım gereği ``{``
    ile başlar ve ``}`` ile biter; bu koşulu sağlamayan satır eski okuyucuda
    da sözlük satırı olamazdı. Aday satırlardan biri bozuksa (ilk 50 adayda
    veya seçilen indekste ``json.loads`` hatası) tüm dosya eski yolla okunur —
    sonuç ve uyarılar o durumda da birebirdir. (Yalnız ilk 50 adayın dışında
    kalıp seçilmeyen bozuk bir ``{...}`` satırı sayımı bir fazla yapabilir;
    üretilen telemetride görülmez, böyle bir dosyada tam okuma eski yoldur.)

    Args:
        path: ``champion_flight.jsonl`` yolu (metin, UTF-8).

    Returns:
        ``(gerçek seri | None, geçerli sözlük satırı sayısı)`` — eski yoldaki
        ``real = _extract_real_series(rows) if rows else None`` ve
        ``len(rows)`` ile aynı.
    """
    probe_limit = 50
    probe_rows: list[dict[str, Any]] = []
    probe_index: dict[int, dict[str, Any]] = {}
    warnings: list[str] = []
    row_count = 0
    with path.open("r", encoding="utf-8") as handle:
        for lineno, raw_line in enumerate(handle, 1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            if not (stripped[0] == "{" and stripped[-1] == "}"):
                # Sözlük adayı değil: eski okuyucu yalnız bozuk JSON'a uyarır.
                try:
                    json.loads(stripped)
                except json.JSONDecodeError as exc:
                    warnings.append(
                        f"UYARI: {path.name}:{lineno} satırı bozuk, atlandı ({exc})."
                    )
                continue
            if len(probe_rows) < probe_limit:
                try:
                    loaded: Any = json.loads(stripped)
                except json.JSONDecodeError:
                    return _legacy_real_series(path)
                if not isinstance(loaded, dict):
                    return _legacy_real_series(path)
                probe_index[row_count] = loaded
                probe_rows.append(loaded)
            row_count += 1
    if row_count == 0:
        for message in warnings:
            print(message, file=sys.stderr)
        return None, 0
    schema = _detect_series_schema(probe_rows)
    if schema is None:
        for message in warnings:
            print(message, file=sys.stderr)
        return None, row_count
    stride = max(1, math.ceil(row_count / _REAL_MAX_POINTS))
    pick_indices = list(range(0, row_count, stride))
    if pick_indices[-1] != row_count - 1:
        pick_indices.append(row_count - 1)
    parsed: dict[int, dict[str, Any]] = dict(probe_index)
    need: set[int] = set(pick_indices) - set(parsed)
    if need:
        with path.open("r", encoding="utf-8") as handle:
            candidate = 0
            for raw_line in handle:
                stripped = raw_line.strip()
                if not stripped or not (
                    stripped[0] == "{" and stripped[-1] == "}"
                ):
                    continue
                if candidate in need:
                    try:
                        loaded = json.loads(stripped)
                    except json.JSONDecodeError:
                        return _legacy_real_series(path)
                    if not isinstance(loaded, dict):
                        return _legacy_real_series(path)
                    parsed[candidate] = loaded
                    need.discard(candidate)
                    if not need:
                        break
                candidate += 1
    if need:
        # Dosya geçişler arasında değişti (satır kayboldu): güvenli yol.
        return _legacy_real_series(path)
    for message in warnings:
        print(message, file=sys.stderr)
    picked = [parsed[index] for index in pick_indices]
    points = _series_points(picked, schema)
    return _series_payload(schema, points, row_count, stride), row_count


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


def _print_run_summary(
    target: Path,
    payloads: Sequence[dict[str, Any]],
    *,
    label: str,
    multi_note: bool,
    extra_note: str | None = None,
) -> None:
    """``--from-run``/``--from-chain`` ortak rapor satırları (stdout).

    Nesil başına panel durumları: tel kafes/şema yer tutucu mu, uçuş gerçek
    satır→nokta seyreltmesi ve tespit edilen alanlar, metrik gerçek.
    """
    size_kb = target.stat().st_size / 1024
    print(f"Timelapse oynatıcı ({label}) üretildi: {target.resolve()} ({size_kb:.1f} KB)")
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
    if multi_note:
        print(
            f"  panel1 çok-nesil modu: {len(payloads)} nesil · nesil seçici + "
            "0.6 sn/nesil morf oynatma"
        )
    if extra_note:
        print(extra_note)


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
    _print_run_summary(
        target,
        payloads,
        label=f"GERÇEK{' · BİRLEŞİK' if not single else ''}",
        multi_note=not single,
    )
    return 0


# ------------------------------------------------- zincir kökü (--from-chain)


def _chain_report(chain_root: Path) -> dict[str, Any] | None:
    """Zincir kökündeki ``run_generations_report.json`` (yoksa/bozuksa None)."""
    data = _safe_json(chain_root / _REPORT_NAME)
    return data if isinstance(data, dict) else None


def _chain_champion_generation(chain_root: Path) -> int | None:
    """Zincir raporundaki şampiyon nesli (``champion.generation``; yoksa None)."""
    report = _chain_report(chain_root)
    if report is None:
        return None
    champion = report.get("champion")
    if not isinstance(champion, dict):
        return None
    return _int_or_none(champion.get("generation"))


def _discover_chain_runs(chain_root: Path) -> list[Path]:
    """``<zincir_kökü>/artifacts/genN_run`` dizinlerini SAYISAL sıralar.

    ``gen2_run``, ``gen10_run``'dan önce gelir (sözlük sırası değil sayı
    sırası). ``artifacts`` alt dizini yoksa (kolaylık) doğrudan kök altı
    denenir. Desene uymayan dizinler (ör. ``incumbent_eval``) alınmaz.

    Raises:
        FileNotFoundError: ``chain_root`` dizini yoksa.
    """
    if not chain_root.is_dir():
        raise FileNotFoundError(
            f"Zincir kök dizini bulunamadı: {chain_root.resolve()}"
        )
    artifacts = chain_root / "artifacts"
    base = artifacts if artifacts.is_dir() else chain_root
    found: list[tuple[int, str, Path]] = []
    for entry in base.iterdir():
        if not entry.is_dir():
            continue
        match = _CHAIN_RUN_RE.match(entry.name)
        if match is None:
            continue
        found.append((int(match.group(1)), entry.name, entry))
    found.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in found]


def _thin_chain_runs(
    runs: Sequence[Path], step: int, champion_gen: int | None
) -> list[Path]:
    """``--step N``: her N. nesil + ilk + son + şampiyon nesli kalır.

    Nesil numarası dizin adındaki sayıdır (``genN_run`` → N); ``gen % N == 0``
    olanlar, ilk ve son koşum ile rapor şampiyonu her zaman seçilir.
    ``step <= 1`` tüm koşumları döndürür.
    """
    ordered = list(runs)
    if step <= 1 or not ordered:
        return ordered
    last_index = len(ordered) - 1
    selected: list[Path] = []
    for index, run in enumerate(ordered):
        match = _CHAIN_RUN_RE.match(run.name)
        gen = int(match.group(1)) if match else _dir_number(run)
        if (
            index == 0
            or index == last_index
            or gen % step == 0
            or (champion_gen is not None and gen == champion_gen)
        ):
            selected.append(run)
    return selected


def _run_from_chain(
    chain_root: Path,
    out: Path | None,
    *,
    step: int = 1,
    compact: bool | None = None,
    max_full_gens: int | None = None,
    fast: bool = False,
) -> int:
    """``--from-chain``: zincir kökünden (``artifacts/genN_run``) oynatıcı üretir.

    500 nesle kadar tek komut (Windows komut satırı sınırı yok): koşum
    dizinleri sayısal sıralanır, ``--step N`` ile seyreltilir (her N. nesil +
    ilk/son + rapor şampiyonu), ``run_generations_report.json`` /
    ``epoch_times.json`` zincir kökünden okunur (``chain_root`` ipucu).
    ``--from-run`` ×N ile aynı birleştirme/render yolu (``build_from_runs``)
    kullanılır; bayraklar kapalıyken çıktı ``--from-run`` ×N ile eşdeğerdir.
    ``--fast`` yalnız SHA-256 bütünlük taramasını atlar (varsayılan doğrular).

    Returns:
        Süreç çıkış kodu: 0 başarı, 2 kullanım/eksik zincir hatası.
    """
    if step < 1:
        print(f"HATA: --step en az 1 olmalı (verilen: {step}).", file=sys.stderr)
        return 2
    if max_full_gens is not None and max_full_gens < 1:
        print(
            "HATA: --max-full-gens en az 1 olmalı "
            f"(verilen: {max_full_gens}).",
            file=sys.stderr,
        )
        return 2
    try:
        runs = _discover_chain_runs(chain_root)
    except FileNotFoundError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 2
    if not runs:
        print(
            f"HATA: {chain_root} altında artifacts/gen*_run dizini yok.",
            file=sys.stderr,
        )
        return 2
    champion_gen = _chain_champion_generation(chain_root)
    selected = _thin_chain_runs(runs, step, champion_gen)
    builder = PlayerBuilder(verify_integrity=not fast)
    try:
        target, payloads = builder.build_from_runs(
            selected,
            out or Path(_RUN_DEFAULT_OUT),
            chain_root=chain_root,
            compact=compact,
            max_full_gens=max_full_gens,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 2
    if step > 1:
        champ_note = (
            f"şampiyon Gen {champion_gen} dâhil"
            if champion_gen is not None
            else "rapor şampiyonu yok"
        )
        print(
            f"  --step {step}: {len(runs)} koşumdan {len(selected)} nesil "
            f"seçildi ({champ_note})."
        )
    use_compact = (
        len(payloads) > _AUTO_COMPACT_GENS if compact is None else bool(compact)
    )
    if max_full_gens is not None:
        use_compact = True
    mode_bits: list[str] = []
    if use_compact:
        mode_bits.append("compact")
    if max_full_gens is not None:
        mode_bits.append(f"max-full-gens={max_full_gens}")
    if fast:
        mode_bits.append("fast — SHA-256 bütünlük taraması atlandı")
    extra = ("  veri modu: " + " · ".join(mode_bits)) if mode_bits else None
    _print_run_summary(
        target,
        payloads,
        label="GERÇEK · BİRLEŞİK · ZİNCİR",
        multi_note=len(payloads) > 1,
        extra_note=extra,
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
        "--from-chain",
        dest="from_chain",
        type=Path,
        default=None,
        metavar="CHAIN_ROOT",
        help=(
            "Zincir kökü (ör. artifacts/w9b_chain): artifacts/gen*_run "
            "dizinleri SAYISAL sıralanır, run_generations_report.json ve "
            "epoch_times.json kökten okunur. --from-run ×N ile aynı çıktıyı "
            "tek komutla üretir (500 nesilde Windows komut satırı sınırına "
            "takılmaz). Varsayılan çıktı: artifacts/preview_a9_real/"
        ),
    )
    parser.add_argument(
        "--step",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Yalnız --from-chain: seyreltme — her N. nesil + ilk + son + "
            "rapor şampiyonu alınır (varsayılan 1 = hepsi)."
        ),
    )
    parser.add_argument(
        "--compact",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Yalnız --from-chain: gömülü veriyi tekilleştir — surf_ref + "
            "küçük EVO_SURFS sözlüğü, demo uçuş eğrileri EVO_FLIGHTS + "
            "flight_ref. Verilmezse 60'tan fazla nesilde otomatik açılır; "
            "--no-compact kapatır."
        ),
    )
    parser.add_argument(
        "--max-full-gens",
        dest="max_full_gens",
        type=int,
        default=None,
        metavar="K",
        help=(
            "Yalnız --from-chain: çapa seyreltmesi — şampiyon/promoted/ilk/son "
            "+ her k. nesil tam, diğerleri hafif (tel kafes özeti + seyreltik "
            "uçuş noktaları). 500 nesilde ≤ ~8 MB hedefi için ör. 24; "
            "--compact'ı örtük açar."
        ),
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help=(
            "Yalnız --from-chain: paket SHA-256 bütünlük taramasını "
            "(verify_hashes) atla — 500 nesilde hız; varsayılan doğrular."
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
    if args.from_run is not None and args.from_chain is not None:
        print(
            "HATA: --from-run ile --from-chain birlikte verilemez.",
            file=sys.stderr,
        )
        return 2
    if args.from_run is not None:
        # --from-run davranışı AYNEN (test_cli stub'ı iki konumsal argüman bekler).
        if (
            args.step is not None
            or args.compact is not None
            or args.max_full_gens is not None
            or args.fast
        ):
            print(
                "UYARI: --step/--compact/--max-full-gens/--fast yalnız "
                "--from-chain ile uygulanır; --from-run davranışı değişmedi.",
                file=sys.stderr,
            )
        return _run_from_run(list(args.from_run), args.out)
    if args.from_chain is not None:
        return _run_from_chain(
            args.from_chain,
            args.out,
            step=args.step if args.step is not None else 1,
            compact=args.compact,
            max_full_gens=args.max_full_gens,
            fast=args.fast,
        )
    builder = PlayerBuilder()
    out = args.out if args.out is not None else Path("timelapse/index.html")
    print(f"Timelapse oynatıcı üretildi: {builder.build(out).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
