# timelapse — A9 Evrim Timelapse Oynatıcısı

plan.md **§9** (Evrim Timelapse Oynatıcısı) ve **§14.1 A9 satırının** modül
karşılığı. A8'in yazdığı `evolution_snapshots/gen_NNN/` paketlerini okuyup
**tek sayfalık interaktif HTML oynatıcı** üretir (plan.md §2 karar #22).
plan.md §3 gereği hiçbir canlı bağlantı kurmaz: nesil sonunda yazılan hafif
snapshot paketlerinden beslenir, izleme hesabı yavaşlatmaz.

Bağımlılık kuralı: Python tarafı **yalnız stdlib** (3.11+); üretilen HTML
tarafında yalnız vanilla JS + Canvas/SVG + **Mermaid 11 CDN** kullanılır.
CDN yüklenmezse (offline) 2. panel `.mmd` metnini `<pre>` içinde gösterir —
oynatıcı çevrimdışı çalışır.

## Dört panel (plan.md §9 eşleşmesi)

| Panel | Konum | İçerik | Veri kaynağı |
|---|---|---|---|
| 1 · 3D Jet Morfolojisi | üst sol | Tel kafesin sabit açılı izometrik çizimi; önceki nesil hayalet (soluk/kesikli) overlay | `aircraft_mesh.json` |
| 2 · Otopilot Mimari Evrimi | üst sağ | Aktif neslin Mermaid blok şeması; CDN yoksa ham metin | `autopilot_graph.mmd` |
| 3 · Temsili Görev Karşılaştırması | alt sol | X=mesafe, Y=irtifa; aktif nesil turuncu, tüm nesiller gri | `champion_flight.jsonl` (`.parquet`: Faz 1) |
| 4 · Performans ve Risk Eğrisi | alt sağ | X=nesil; yeşil tam başarı, kırmızı max G p99 (ters eksen), dikey imleç | `metrics.json` |

Alttaki **Generation Slider** (`input[type=range]`) ve **Oynat/Duraklat**
düğmesi (`setInterval`, ~1.2 s) dört paneli senkron sürer; ok tuşları da
nesil değiştirir.

## Veri akışı

```
A8 snapshot yazıcı → evolution_snapshots/gen_NNN/  (manifest + 4 dosya)
        │  PlayerBuilder.collect()   → nesil payload sözlükleri
        ▼  PlayerBuilder.build(out)  → payload'lar tek HTML'e gömülür
out (index.html)  ← tarayıcıda aç; sunucu/derleme gerekmez
```

Gömme biçimi: metrikler + tel kafes + uçuş satırları
`<script id="evo-data" type="application/json">` bloğuna; her neslin Mermaid
metni ayrı `data-mmd` özniteliklerine gider (HTML kaçışlı, `&#10;` ile
satır korunumlu).

## Snapshot paketi beklentisi (plan.md §8)

```
evolution_snapshots/gen_NNN/
├── aircraft_mesh.json       # {"points": [[x,y,z]...], "edges": [[i,j]...], "meta": {...}}
├── autopilot_graph.mmd      # Mermaid flowchart
├── champion_flight.parquet  # VEYA .jsonl — satırlar {"t","alt","dist","gsat"}
├── metrics.json             # contracts/schemas/metrics.schema.json
└── snapshot_manifest.json   # contracts/schemas/snapshot_manifest.schema.json
```

Eskiy toleransı: `metrics.json` eksik/bozuk nesil **uydurma veriyle
doldurulmaz, uyarıyla tamamen atlanır**; manifest eksikse `metrics.json`'dan
minimum manifest kurulur; mesh/mmd eksikse ilgili panel boş geçilir.

**Parquet notu:** `champion_flight` için yalnızca `.parquet` bulursak satırlar
`[]` bırakılır ve 3. panelde "satır okuma Faz 1'de eklenir" notu gösterilir;
pyarrow okuması Faz 1'de eklenecek (yalnız-stdlib kuralı).

## Sahiplik (plan.md §14.2, §14.4)

Sahip: **a9**. Yazma hakkı yalnızca `timelapse/` klasöründedir; `git`
komutları koordinatöre aittir. `--demo` yalnızca gitignored
`artifacts/preview_a9/` altına uydurma veri yazar (A8 yazıcı mantığı
kopyalanmaz; düz dosyalar elle yazılır).

## Kullanım

```bash
# demo: 3 uydurma nesil + oynatıcı üret, çıktı yolunu yazdır
python -m timelapse.build --demo

# gerçek snapshot arşivinden üret (varsayılan çıktı: timelapse/index.html)
python -m timelapse.build

# çıktı yolu/dizini belirt
python -m timelapse.build --out artifacts/timelapse
```

Doğrulama:

```bash
python -c "import timelapse; print(timelapse.PlayerBuilder)"
```

API özeti: `PlayerBuilder(snapshots_root=Path("evolution_snapshots"))`;
`collect() -> list[dict]`, `build(out_path: Path) -> Path` (payload boşsa
`ValueError`).
