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

**Nesil süresi (W8):** kök zincirinde `epoch_times.json` (veya
`run_generations_report.json`) varsa her neslin duvar süresi oynatıcıya gömülür ve
slider etiketi `Gen 5 · 6/30 · süre 71,2 sn` biçiminde gösterilir; dosya yoksa
oynatıcı süre olmadan çalışır.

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
| 1 · 3D Jet Morfolojisi | Paket tel kafesi yer tutucuysa panelde **"yer tutucu — A2/A5 devrede olunca gerçek"** rozeti görünür (kural aşağıdaki rozet matrisinde). Gerçek tel kafes (`points`/`edges` dolu, `source` imzası temiz) rozetsizdir ve `nodes`/`segments` takma adları yedek olarak okunur |
| 2 · Otopilot Mimari Evrimi | Rozet **dosyadan sussuz saptanır** (rozet matrisi aşağıda): metinde açık "yer tutucu" imzası olan eski dosyalarda rozet DURUR; koşumun gerçek autopilot tanımından türeyen bağlı şemada (PX4 zinciri, ≥ 5 Mermaid bağı) rozet GİZLİDİR — `kazançları:` düğümü o türetimin gerçek kazanç notudur, tek başına yer tutucu kanıtı değildir |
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

## Gerçek mesh paneli + çok-nesil evrim animasyonu (W3)

W3-A2 bağlantısından itibaren `aircraft_mesh.json` **gerçek VLM
geometrisidir** (`airframe.mesh_export.export_aircraft_mesh`): `points`
(28) + `edges` (38) birincil anahtarlar, `nodes`/`segments` şema-uyum
takma adları, `wing_span_m`/`wing_area_m2` üst düzey alanlar ve
`source: "airframe.mesh_export (VLM gerçek)"`. Panel1 bu tel kafesi
izometrik projeksiyonla çizer; `--from-run` birden çok kökle üretildiğinde
aynı panel **nesil morfu** moduna geçer.

### Çok-nesil animasyon (`--from-run` birden çok kez)

```bash
# 3 kökü TEK HTML'de birleştir: panel1'de nesil seçici + 0.6 sn/nesil morf
python -m timelapse.build \
  --from-run artifacts/gen0_run \
  --from-run artifacts/gen1_run \
  --from-run artifacts/gen2_run \
  --out artifacts/preview_w3
```

* `--from-run` artık **birden çok kez** verilebilir; kökler
  `PlayerBuilder.collect_from_runs` ile birleştirilir (nesil numarasına göre
  artan sıra; aynı nesil iki kökte de varsa İLK kökteki kazanır, Türkçe
  uyarı basılır). Tek `--from-run` eski davranışın aynısıdır.
* Çoklu nesilde panel1: **nesil seçici çipleri** (Gen 0 / Gen 1 / …), panel
  yerel **Oynat (0.6 sn/nesil)** düğmesi ve CSS geçişli **SVG morf** —
  kanat istasyon düğümleri transform geçişiyle (0.45 s) bir önceki
  nesilden yeni nesle yumuşak kayar; kenarlar da x1/y1/x2/y2 CSS geçişi
  destekleyen tarayıcılarda morflar (desteklemeyenlerde anında konumlanır —
  WebGL gerekmez). Hayalet katman (önceki nesil, gri kesikli) korunur.
* **Metrik etiketi nesil başına değişir**: "Gen N · kanat açıklığı X m ·
  kanat alanı Y m² · tel kafes P nokta/E kesim" (`wing_span_m`,
  `wing_area_m2`; alan yoksa "—").
* Çoklu nesilde alt genel Oynat düğmesi 1.2 sn/nesil hızını korur; panel1
  düğmesi 0.6 sn/nesildir — iki hızdan biri çalışırken diğeri basılırsa
  o hızda yeniden başlar. Tek nesilde panel1 çipleri/oynatıcısı görünmez
  (canvas çizim + eski etiket biçimi aynen).

### Rozet matrisi (gerçek vs yer tutucu)

Rozetler dosyadan **sussuz** saptanır; hangi durumda göründüğü aşağıdadır.
Eski artifacts geriye-uyumlu kalır: yer tutucu JSON'larda rozet DUR, gerçek
exporter çıktısında rozet DÜŞMEZ.

| Girdi | panel1 (mesh) rozeti | panel2 (graph) rozeti |
|---|---|---|
| Gerçek exporter mesh'i (28 nokta/38 kesim, `source` temiz) | **yok** | — |
| `run0` eski stub'u (`nodes`-only, 4 düğüm) | **var** | — |
| Boş/bozuk mesh (`points`+`edges` < 12 geometri kaynağı) | **var** | — |
| `source` içinde "yer tutucu"/"placeholder" imzası | **var** | — |
| Bağlı gerçek şema (≥ 5 Mermaid bağı; PX4 zinciri + gerçek kazanç notu) | — | **yok** |
| Metinde açık "yer tutucu"/"placeholder" imzası | — | **var** |
| `.mmd` yok/boş | — | **var** |
| Dejenere şema (< 5 bağ — çizilemez) | — | **var** |

Tespit fonksiyonları: `_mesh_is_placeholder` (kural 1: `source` imzası,
kural 2: `_MESH_MIN_GEOMETRY = 12` eşik) ve `_mmd_is_placeholder` (kural 1:
boş, kural 2: açık imza, kural 3: `_GRAPH_MIN_EDGES = 5` bağ eşiği). Eski
`_GRAPH_PLACEHOLDER_MARKERS` ("kazançları:", "yer tutucu") sabiti korunur:
"faz2'den beri `kazançları:` imzası koşumun GERÇEK autopilot türetiminde de
geçtiği için tek başına rozet sebebi değildir; açık 'yer tutucu' imzası ise
daima rozetlendirir."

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

# ÇOK-NESİL: 3 kökü birleştir — panel1'de nesil seçici + 0.6 sn/nesil morf
python -m timelapse.build \
  --from-run artifacts/gen0_run \
  --from-run artifacts/gen1_run \
  --from-run artifacts/gen2_run \
  --out artifacts/preview_w3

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
`ValueError`); gerçek koşum için `collect_from_run(run_dir) -> list[dict]`
ve `build_from_run(run_dir, out_path) -> tuple[Path, list[dict]]`; çoklu
kök için `collect_from_runs([run_dir, ...]) -> list[dict]` ve
`build_from_runs([run_dir, ...], out_path) -> tuple[Path, list[dict]]`.

## W5 — 3B Morfoloji Stüdyosu (`showcase.py`, v0.11.0)

`python -m timelapse.showcase --from-run <kökler>... --morph-dir artifacts/w5_morph --out artifacts/preview_w5`
komutu A9 oynatıcı HTML'ini üretir ve içine W5 bölümünü enjekte eder: `showcase_assets.py`
içindeki `W5_CSS` `</head>` öncesine, `W5_HTML` `<main>` hemen sonrasına, veri
(`<script id="morph-data">`) + `W5_JS` `</body>` öncesine girer; eski `#panel-mesh` CSS ile
gizlenir, `#panel-w5` ve `#panel-graph` tam genişlik olur. `morph_gNNN.json` sidecar'ları
yüklenirken şema (`w5_morphology/1`), kanonik SHA-256, ağ sayaçları ve nesil kümesi
timelapse nesilleriyle eşitliği doğrulanır (bozuk iz → açık hata, sessiz atlama yok).

Stüdyo: Canvas2D 3B görüntüleyici (**Yüzey / Basınç ΔCp / Akış / Tel kafes**; orbit, zoom, pan,
ön ayarlar, önceki nesil hayaleti, düğüm-enterpolasyonlu morph oynatma), planform ve airfoil
evrimi, NeuralFoil L/D ve planform J eğrileri, nesil tablosu; alttaki nesil kaydırıcısıyla iki
yönlü senkron. Ek bağımlılık yoktur (stdlib + vanilla JS; morf verisi HTML'e gömülüdür).
Test/otomasyon kancası: `window.W5Studio` (`jump`, `setGen`, `setMode`, `setView`, `setAngles`,
`setGhost`, `state`).
