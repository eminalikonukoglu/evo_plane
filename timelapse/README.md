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

## Gerçek koşum verisi (`--from-run`, Faz 2)

`orchestrator run-gen0` gibi gerçek koşumların çıktı kökü (ör.
`artifacts/gen0_run/`) `--from-run` ile oynatıcıya bağlanır:

```bash
# gerçek Gen 0 koşumundan oynatıcı (varsayılan çıktı: artifacts/preview_a9_real/)
python -m timelapse.build --from-run artifacts/gen0_run --out artifacts/preview_a9_real
```

Keşif **A8 okuma API'siyle** yapılır: her `gen_NNN` paketi
`snapshots.reader.load_manifest` ile doğrulanır, SHA-256 bütünlüğü
`verify_hashes` ile yeniden hesaplanır; manifesti okunamayan, bütünlüğü
bozuk veya `metrics.json`'u okunamayan paket **Türkçe uyarıyla tamamen
atlanır** (uydurma veriyle doldurulmaz). CLI sonunda `index.html` boyutu ve
nesil başına panel durumları raporlanır.

### Panel davranışı gerçek modda

| Panel | Gerçek mod davranışı |
|---|---|
| 1 · 3D Jet Morfolojisi | Paket tel kafesi yer tutucuysa (çizilebilir geometri yok veya `source`'ta "yer tutucu" imzası) panelde **"yer tutucu — A2/A5 devrede olunca gerçek"** rozeti görünür; `nodes` noktaları yine de basit nokta bulutu olarak çizilir |
| 2 · Otopilot Mimari Evrimi | `run0` yer tutucu türetim imzası (`kazançları:` düğümü) bulunursa rozet görünür; A5'in gerçek üreticisi devreye girip imzayı kaldırdığında rozet kendiliğinden kalkar (sezgisel tespit) |
| 3 · Temsili Görev Karşılaştırması | `champion_flight.jsonl` gerçek zaman serisi okunur; **alan adları dosyadan tespit edilir** (zaman: `t_s`→`t`→…, irtifa: `alt_ft`→`alt_m`→`alt`→`agl_ft`→…, sapma: `cross_m`→`cross_track_m`→`x_m`→…). Üst alt grafik **irtifa-zaman**, alt alt grafik **yatay sapma-zaman**; uydurma demo referansı biçim karşılaştırması için üstte ölçekli gri kesikli örtülür. Gerçek dosya yoksa eski tek grafik (uydurma referans) + sarı dürüstlük notu gösterilir |
| 4 · Performans ve Risk Eğrisi | `metrics.json` gerçek sayıları: sonuç yığını çubuğu (tam/kısmi/kaza/diğer başarısız), `max_g_p99` + `tailstrike_rate` + `plateau` rozetleri, **RCA dağılımı** (fiziksel/kontrol sayımları — varsa). Nesil sayısı 1 ise eğri yerine tek nokta + **"Gen 1 bekleniyor"** notu |

Büyük gerçek telemetri (ör. 76.000 satır × 100 Hz) tarayıcıya gömülmeden
önce uniform adımla ≈600 noktaya seyreltilir (ilk ve son satır daima
korunur); panel üst notunda ham satır sayısı, seyreltme ve tespit edilen
alan adları **açıkça** yazılır — verinin gerçekliği sayfalarda iddia
edilmez, kanıtlanır. Örnek Gen 0 kanıtı: iniş anı sapması 17.3 m (A4
`flight_summaries.json`'daki `runway_deviation_m` ile birebir aynı).

HTML çıktısı gitignored `artifacts/` altına yazılır; repoya büyük dosya
girmez.

## Sahiplik (plan.md §14.2, §14.4)

Sahip: **a9**. Yazma hakkı yalnızca `timelapse/` klasöründedir; `git`
komutları koordinatöre aittir. `--demo` yalnızca gitignored
`artifacts/preview_a9/` altına uydurma veri yazar (A8 yazıcı mantığı
kopyalanmaz; düz dosyalar elle yazılır).

## Kullanım

```bash
# demo: 3 uydurma nesil + oynatıcı üret, çıktı yolunu yazdır
python -m timelapse.build --demo

# gerçek koşum verisi: gen0_run paketlerinden oynatıcı (Faz 2)
python -m timelapse.build --from-run artifacts/gen0_run --out artifacts/preview_a9_real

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
`ValueError`); gerçek koşum için `collect_from_run(run_dir) -> list[dict]` ve
`build_from_run(run_dir, out_path) -> tuple[Path, list[dict]]`.
