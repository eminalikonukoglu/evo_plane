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

## Sekiz panel — 4 sütun × 2 satır (W10)

Ana ızgara geniş ekranda **4 sütun × 2 satır = 8 panel**dir; tüm paneller eşit
yüksekliktedir (`grid-auto-rows: 1fr`). Kırılım: **<1400px → 2 sütun (4 satır)**,
**<800px → 1 sütun (8 satır)**. Mevcut 4 panel (1–4) korunur; 5–8. paneller
gerçek koşum verisiyle doludur, veri yoksa nazik boş durum / metrik-mesh
fallback'i gösterir. Gen kaydırıcı, Oynat ve hız seçici 8 paneli senkron
günceller.

| # | Panel (id) | Konum (geniş) | İçerik | Veri kaynağı |
|---|---|---|---|---|
| 1 | 3D Jet Morfolojisi (`#panel-mesh`) | üst 1 | Dolgulu 3B uçak yüzeyi (gövde, kanat, stabilize, kokpit camı): perspektif projeksiyon, ışıklandırma, zemin ızgarası + gölge, ince tel kafes overlay; önceki nesil hayalet; sürükle-döndür + otomatik turntable | `aircraft_mesh.json` (+ `wing`/`meta`/`morph_genes` türetimi) |
| 2 | Otopilot Mimari Evrimi (`#panel-graph`) | üst 2 | Aktif neslin Mermaid blok şeması; CDN yoksa ham metin | `autopilot_graph.mmd` |
| 3 | Temsili Görev Karşılaştırması (`#panel-flight`) | üst 3 | X=mesafe, Y=irtifa; aktif nesil turuncu, tüm nesiller gri | `champion_flight.jsonl` (`.parquet`: Faz 1) |
| 4 | Performans ve Risk Eğrisi (`#panel-perf`) | üst 4 | X=nesil; yeşil tam başarı, kırmızı max G p99 (ters eksen), dikey imleç | `metrics.json` |
| 5 | Morfoloji Genomu (`#panel-genome`) | alt 1 | Çok çizgili grafik: açıklık (m), kanat alanı (m²), taper, uç burulma (°), kamber (%); her çizgi kendi min–maks aralığına ölçekli, gen 0'a göre değer `#genome-info`'da; şampiyon nesli altın kesikli çizgi + ♛ | `aircraft_def.json` (`geometry` + `morph_genes`) → yoksa mesh `meta`/`wing`/`morph_genes` |
| 6 | Otopilot Kazançları (`#panel-gains`) | alt 2 | Gen 0'a göre en çok değişen 4 kazancın % değişim çizgileri (`fw_throttle_kp`, `fw_approach_speed_kt`, ...), lejantta aktif değer; altında aktif neslin `evolution_diff.json` aksiyonları + kader rozetleri (uygulandı/gradyan/atlandı), eklenen blok ve profil değişimi | `autopilot_def.json` (`gains`), `evolution_diff.json` (`actions`, `blocks_added`, `profile_changes`) |
| 7 | Seçim & Skor (`#panel-selection`) | alt 3 | Yeşil bar = tam başarı %, sarı çizgi = aday skoru, mavi kesik = eşleştirilmiş şampiyon skoru, ★ = terfi (`promoted`); aktif nesil terfi kararı/marjı `#selection-info`'da; rapor yoksa aday skoru metrikten tahmin (işaretli) | `run_generations_report.json` `generations[]` (`score`, `paired_incumbent_score`, `success_rate`, `promotion`) → yoksa `metrics.json` |
| 8 | Nedenler & Uçuş Kalitesi (`#panel-outcomes`) | alt 4 | Nesil başına yığılmış sonuç barı (yeşil tam · sarı kısmi · kırmızı başarısız) + aktif neslin `failure_reasons` çipleri (Türkçe açıklamalı: `no_touchdown_float`, `goaround_abort`, `shear_energy_unmanaged`, `crash`, `hard_landing`); dosya yoksa `metrics.json` oranları + `rca` etiketleri ("metrikten" notuyla) | `flight_summaries.json` → yoksa `metrics.json` |

Çizimler hafiftir: 500 nesil hedefi için çizgiler `sampleIdx` ile en fazla ~160
noktaya, barlar en fazla ~160 örneğe seyreltilir; tüm paneller tek `setIndex`
çağrısında senkron yenilenir.

**Nesil süresi (W8):** kök zincirinde `epoch_times.json` (veya
`run_generations_report.json`) varsa her neslin duvar süresi oynatıcıya gömülür ve
slider etiketi `Gen 5 · 6/30 · süre 71,2 sn` biçiminde gösterilir; dosya yoksa
oynatıcı süre olmadan çalışır.

Alttaki **Generation Slider** (`input[type=range]`) ve **Oynat/Duraklat**
düğmesi (`setInterval`) sekiz paneli senkron sürer; ok tuşları da nesil
değiştirir (form kontrollerine odaklıyken ok tuşları kontrolü kullanır).

### Oynatma hızı seçici (W10)

Alt çubuktaki **Hız** (`<label for="speed-select">`, `#speed-select`,
`#speed-box`): **0.5× / 1× / 2× / 4×**. Taban süreler 1×'te ana oynatma
`PERIOD_MS = 1200` ms/nesil, panel 1 3B morf `MESH_PERIOD_MS = 600` ms/nesildir;
etkin süre `periodFor(hız)` / `meshPeriodFor(hız)` ile `taban / hız` (en az
30 ms) hesaplanır → 2,4 / 1,2 / 0,6 / 0,3 sn (ana) ve 1,2 / 0,6 / 0,3 / 0,15 sn
(3B morf). Hız hem ana **Oynat** hem 3B **▶ Oynat** için geçerlidir; oynatma
sırasında hız değişirse zamanlayıcı yeni hızla yeniden başlar. `#speed-note`
etkin süreleri gösterir ("1× · ana 1,2 sn/nesil · 3B 0,6 sn/nesil"), 3B düğme
metni etkin süreyi taşır ("▶ Oynat (0,15 sn/nesil)"). Seçim `localStorage`
anahtarı `kovan_timelapse_speed` ile hatırlanır (erişim yoksa sessizce 1×).
Tek nesilde (`N === 1`) `#speed-box` gizlenir ve `<select>` pasifleşir.
`prefers-reduced-motion: reduce` iken otomatik turntable kapalıdır, geçişler
kapatılır, oynatma yalnız elle başlar; hız seçici kullanılabilir kalır.

### 🏆 ŞAMPİYON bölümü (sayfanın en altı, W10)

Tüm paneller ve oynatıcı çubuğundan **sonra**, tam genişlikte `#champion`
bölümü gelir (grid dışı). Başlık `🏆 ŞAMPİYON` + `Gen N — Şampiyon` (rapor yoksa
`Gen N — Şampiyon (tahmini)`). İçerik:

* **İstatistik karoları:** şampiyon skoru (rapor `champion.score`; nesil kaydı
  farklıysa not), tam başarı % (+ kısmi/kaza), max G p99 / sağlam G
  (`max_g_robust`) / zirve, değerlendirme (uçuş sayısı, tohum, aksiyon,
  koşu süresi). Terfi kararı notu (`promotion`) başlık altında.
* **Tanım özeti:** kanat açıklığı, kanat alanı, taper, uç burulma, kamber
  (konum), kalınlık, süpürme ve `morph_genes` satırı (`_derive_genome`;
  `aircraft_def.json` öncelikli, yoksa mesh `meta`/`wing`).
* **Otopilot değişimi:** `autopilot_def.json` (ad, aile, bloklar), `evolution_diff.json`
  (`gains_delta`: önce → sonra, `actions[]` kader rozetli liste, eklenen
  bloklar, gövde alanları, profil değişiklikleri).
* **Tabana kıyas (Gen 0 → Gen N):** tam başarı puanı, kanat açıklığı/alanı,
  skor ve max G p99 için taban → şampiyon → fark tablosu (yeşil iyileşme,
  kırmızı gerileme).
* **Şampiyonun 3B uçağı (`#champion-canvas`):** panel 1'in 3B renderer'ı
  (`buildScene3DFor` + `paint3D` + `makeCamera` + `bindOrbit3D`) şampiyonun
  kendi tek nesillik sahnesiyle **ikinci canvas'ta** aynı stilde çalışır:
  sürükle-döndür, tekerlek zoom, çift tık sıfırla, boştayken otomatik dönüş
  (`prefers-reduced-motion` saygılı), `IntersectionObserver` ile ekran dışıyken
  dönüşü duraklatma. Yüzey `evo-data` içindeki aynı `generation` girdisinin
  `surf` alanından alınır; şampiyon nesli verilen kökler arasında değilse
  Python `derive_surface` ile şampiyonun mesh'inden türetip `champion.surf`
  olarak gömer. Yüzey yoksa aynı stilde boş tuval notu çizilir. Otomasyon
  kancası: `window.Champion3D` (`setView`, `getView`, `setAuto`, `redraw`,
  `getState`).

**Şampiyon verisi nereden gelir?** `--from-run` kökleri
`<zincir_kökü>/artifacts/genN_run` biçimindedir; zincir kökünde
`run_generations_report.json` aranır (`run_dir.parent.parent`, sonra
`run_dir.parent`, sonra `run_dir`). Rapor varsa `champion: {generation, score,
snapshot_dir}` + `generations[]` içindeki eşleşen nesil kaydı (`promotion`,
`score`, `success_rate`, `max_g_p99`, `max_g_robust`, ...) kullanılır;
`evolution_diff.json` / `autopilot_def.json` şampiyonun koşum kökünden
(`genN_run`), tanım `aircraft_def.json` + mesh'ten okunur. **Rapor yoksa**
(demo, tek nesil, eski çıktı) her payload'ın `metrics` alanından bileşik skor
tahmini (`orchestrator.selection.CompositeScore` ağırlıklarıyla aynı formül:
tam ×1.0 + yarı ×0.5 + G ×0.2 − tailstrike) hesaplanır, en iyi nesne
`estimated: true` ve "Şampiyon (tahmini)" etiketiyle gösterilir; taban skoru da
tahmini işaretlenir. Ne rapor ne ölçülebilir metrik varsa bölüm `hidden`
işaretlenir (başlık DOM'da kalır, JS/çökme olmaz).

`collect_from_run` / `collect_from_runs` payload'larına `champion` alanı eklenir
(rapor yoksa `estimated: true` sözlük; hiç ölçüm yoksa `None`); `build_from_runs`
çıktısındaki payload'larda bu alan dolu gelir. `_render_and_write` şampiyonu
`<script id="evo-champion" type="application/json">` bloğuna, 5–8. panel
verilerini (`genome`, `autopilot`, `actions`, `blocks_added`, `profile_changes`,
`selection`, `outcomes`) `evo-data` girdilerine gömer. Mevcut `evo-data`
girdileri (`generation`, `metrics`, `mesh`, `flight`, `mode`, `real`, `surf`,
`wall_s`, rozet bayrakları) değişmez.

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
satır korunumlu). `--compact` (60+ nesilde otomatik) ile tekilleştirilmiş
yüzeyler `#evo-surfs`, demo uçuş eğrileri `#evo-flights` JSON bloklarına
gider; kapalıyken bu iki blok `{}` olur ve eski satır içi biçim korunur
(aşağıda "500 nesil ölçekleme" bölümü).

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
| 1 · 3D Jet Morfolojisi | Gerçek mesh iskeleti + `wing`/`meta`/`morph_genes` alanlarından türetilen **dolgulu 3B uçak yüzeyi** çizilir (ayrıntı: aşağıdaki "3B mesh paneli" bölümü). Paket mesh'i yer tutucuysa panelde **"yer tutucu — A2/A5 devrede olunca gerçek"** rozeti görünür (kural aşağıdaki rozet matrisinde); yüzey türetilemeyen stub'da yalnız tel kafes/bilgi mesajı kalır. Gerçek tel kafes (`points`/`edges` dolu, `source` imzası temiz) rozetsizdir ve `nodes`/`segments` takma adları yedek olarak okunur |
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
`source: "airframe.mesh_export (VLM gerçek)"`. Panel1 bu iskeleti **dolgulu
3B uçak yüzeyi** olarak çizer (W9b; `points`/`edges` artık yalnız ince tel
kafes overlay'idir); `--from-run` birden çok kökle üretildiğinde aynı panel
**nesil morfu** moduna geçer (çipler + 0.6 sn/nesil oynatma + hayalet).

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
  yerel **Oynat (0.6 sn/nesil)** düğmesi ve **3B sahne** — aktif neslin
  dolgulu yüzeyi çizilir; önceki neslin yüzeyi yarı saydam gri hayalet +
  kesikli iskelet olarak üstte kalır (aynı ölçek: tüm nesillerin birleşik
  sahne sınırları kullanılır, nesil değişince zıplama olmaz). Canvas 2D
  yoksa eski CSS geçişli **SVG morf** yedeği (kanat istasyon düğümleri
  transform 0.45 s; `#mesh-svg`, `drawMeshMorph`) devreye girer.
* **Metrik etiketi nesil başına değişir**: "Gen N · kanat açıklığı X m ·
  kanat alanı Y m² · taper T · uç burulma B° · kamber … · morf geni: … ·
  tel kafes P nokta/E kesim" (`wing_span_m`, `wing_area_m2`, `taper_ratio`,
  `twist_tip_deg`, `morph_genes`; alan yoksa "—").
* Çoklu nesilde alt genel Oynat düğmesi 1×'te 1,2 sn/nesil, panel1 düğmesi
  1×'te 0,6 sn/nesildir; hız seçici (0.5×/1×/2×/4×) ikisini de ölçekler
  (W10). İki kaynaktan biri çalışırken diğerinin düğmesine basmak o kaynağı
  kendi hızında başlatır. Tek nesilde panel1 çipleri/oynatıcısı ve hız
  seçici görünmez (3B sahne + bilgi satırı yine çizilir).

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

## 3B mesh paneli (W9b — canvas 2D yazılım renderer'ı)

Panel1 düz 28 noktalık tel kafes yerine **dolgulu, ışıklandırmalı 3B uçak**
gösterir; harici CDN/kütüphane yoktur (offline tek HTML, vanilla JS + Canvas 2D).

* **Veri kaynağı ve değişmezlik:** `aircraft_mesh.json` olduğu gibi okunur ve
  `evo-data` içinde değiştirilmeden gömülür (SHA-256 pinleri korunur). Yüzey,
  `build.py` içindeki `_render_and_write` sırasında
  `timelapse.mesh3d.derive_surface(mesh)` ile **deterministik** türetilir ve
  nesil girdisine `surf: {"v": [[x,y,z]...], "q": [[mat,i,j,k,l]...],
  "t": [[mat,i,j,k]...]}` olarak eklenir (iskelet sayısal değilse/eksikse alan
  eklenmez). Malzeme kimlikleri `mesh3d.MATERIAL_NAMES` sırasıyla: gövde,
  kanat, yatay stabilize, dikey stabilize, kokpit camı, nozzle, vurgu.
  **`--compact` istisnası:** aynı içerikli yüzeyler `#evo-surfs` sözlüğünde
  tek kez (`s0`, `s1`, …) tutulur, nesil girdisi `surf` yerine `surf_ref`
  taşır; JS `surfOf(g)` = `g.surf || EVO_SURFS[g.surf_ref]` ile çözer ve
  şampiyon tuvali `CHAMP.surf || EVO_SURFS[CHAMP.surf_ref]` yedeğini kullanır.
  `--no-compact` (veya 60 ve altı nesilde bayraksız) eski satır içi biçimi
  zorlar: `entry["mesh"] == mesh`, `entry["surf"] == derive_surface(mesh)`,
  `set(surf) == {"v", "q", "t"}` pinleri aynen geçerlidir.
* **Türetilen yüzeyler (yaklaşık):** gövde — gövde boyu `fuselage_length_m`
  (yoksa burun-kuyruk iskeleti) üzerine 19 halka × 12 dilim süper-elips kesit;
  omurga z'si iskelet noktaları `0..4`'ten interpole edilir, kuyruk ucu koyu
  nozzle malzemesidir. Kanat — gerçek `wing.stations` (kord, süpürme, `twist_deg`,
  `z_te_m`) istasyonlarından iki aynalı yarım; istasyon yoksa (demo/yalın mesh)
  iskelet uç noktalarından 5 doğrusal istasyon. Kesit NACA 4-dijit benzeridir:
  kalınlık/kamber/kamber konumu `morph_genes` → `wing.airfoil` adı → varsayılan
  sırasıyla belirlenir; negatif uç burulması firar kenarını yukarı kaldırır.
  Yatay stabilize — iskelet kök LE/TE + uç noktalarından (`23..26`; demo
  `11..14`) 3 istasyon, uç kord = 0.42·kök kord. Dikey stabilize — kuyruk
  `3`/`4` + fin tepesi (`27`; demo `15`) üzerinden süpürük düzlem, kök kord =
  0.215·L, uç kord = 0.30·kök kord; fin tepesi vurgu rengindedir. Kokpit camı —
  gövde sırtına oturan, yan kenarları gövdeye gömülen yarım-elips kabarcık.
  Kapalı parçalar (gövde, kanat yarımları, stabilizeler) işaretli hacimle dışa
  bakan sargıya yönlendirilir; kanat ucu ve fin tepesi kapakları turuncu vurgu
  malzemesidir.
* **Renderer (`APP_JS`):** perspektif kamera (dikey FOV 40°; yaw/pitch yörüngesi,
  tüm nesiller için ortak sahne merkezi/yarıçapı → tek ölçek), arka yüz eleme,
  ressam (painter) sıralaması (uzaktan yakına; cam yüzlerine küçük derinlik
  önceliği), görünüm-uzayı ana + dolgu ışığıyla Lambert gölgeleme, Blinn
  speküler + kenar (rim) ışığı; çelik mavi-gri gövde/kanat paleti, koyu cam,
  koyu nozzle, turuncu vurgu. Zemin: yumuşak ışık halesi + perspektif ızgara +
  eğik bulanık gölge (tüm yüzlerin zemin düzlemine izdüşümü tek yol olarak).
  Aktif neslin orijinal 28 nokta/38 kesim iskeleti ince tel kafes overlay +
  sarı noktalar olarak çizilir; çoklu nesilde önceki nesil yarı saydam gri
  yüzey + kesikli iskelet hayaleti olarak kalır. Sol altta X/Y/Z eksen üçlüsü,
  sağ altta ipucu satırı vardır.
* **Etkileşim:** fareyle **sürükle → döndür** (orbit; yatay yaw, dikey pitch
  0.06–1.35 rad), **tekerlek → zoom** (0.55–2.2×), **çift tık → varsayılan
  görünüm**. Boştayken yavaş **turntable** (0.16 rad/s) döner; sürükleme
  sırasında durur, bırakınca 1.8 sn sonra devam eder;
  `prefers-reduced-motion: reduce` ise otomatik dönüş kapalıdır. Tuval
  `devicePixelRatio` (en çok 2×) ve `ResizeObserver` ile keskin kalır; panel
  gizliyken (ör. W5 stüdyosu `#panel-mesh`'i gizler) çizim döngüsü duraklar.
  Otomasyon kancası: `window.Mesh3D` (`setView`, `getView`, `setAuto`,
  `redraw`, `getState`).
* **Morfoloji vurgusu:** nesil çipleri + "Oynat (0,6 sn/nesil)" (hız seçiciyle
  ölçeklenir: 0.5× → 1,2 · 2× → 0,3 · 4× → 0,15 sn/nesil) + önceki nesil
  hayaleti korunur; taper/twist/kamber/kalınlık değişimi yüzeyde görünür,
  `#mesh-info` satırı `wing_span_m`, `wing_area_m2`, `taper_ratio`,
  `twist_tip_deg` ve `morph_genes` özetini (yoksa "morf geni yok") Türkçe
  ondalıkla yazar. Yer tutucu rozeti (`_mesh_is_placeholder`) ve eksik mesh
  mesajı ("Bu nesil için tel kafes verisi yok.") korunur; yüzey türetilemeyen
  sayısal stub'da kamerayla tel kafes çizilir.
* **Yedek SVG:** `#mesh-svg` (hayalet/kenar/düğüm katmanları) ve eski
  `drawMeshCanvas` / `drawMeshMorph` / `buildGhostLayer` / `buildMorphLayers` /
  `updateMorphPositions` fonksiyonları HTML'de kalır; `canvas.getContext("2d")`
  yoksa panel otomatik olarak SVG tel kafes/morf yedeğine düşer.
* **Sınırlar:** uçak geometrisi `wing`/`meta`/`morph_genes` alanlarından
  **yaklaşık** türetilir (gövde profili F-16 referans oranlı çizim kabuğudur;
  VLM gövdeyi modellemez; stabilize/kanopi ölçüleri varsayılan oranlardır;
  kanopi tabanı açıktır). Derinlik sıralaması ressam algoritmasıdır (z-buffer
  yoktur); `mesh3d.py` mesh JSON'unu değiştirmez. Gömme boyutu tam nesilde
  ≈ 16–19 KB'dir (yüzey payı ≈ 24 KB; `--compact` 9 benzersiz yüzeyi tek kez
  tutar, `--max-full-gens` hafif nesli ≈ 3–4 KB'a indirir). Birim testler:
  `tests/test_timelapse_mesh3d.py`.

## 500 nesil ölçekleme (W10 ölçek): `--from-chain`, akışlı okuma, `--compact`

500 epokluk zincirde iki darboğaz vardı: (1) `--from-run`'ı 30 kez yazmak
gerekiyordu (Windows komut satırı sınırı) ve her gen için 16–17 MB'lık
`champion_flight.jsonl` **tamamen** `json.loads` ediliyordu (~250–290 ms/nesil;
500 gen ≈ 130–150 s); (2) gömülü veri tekrarı: 30 nesilde 9 benzersiz `surf`
(her biri ~24 KB, 590 KB'ın çoğu kopya), demo `flight` eğrisi 3 benzersiz
eğriden 30 kez satır içi. W10 ölçek adımları bunları kapatır.

### Yeni bayraklar (yalnız `--from-chain`; `--from-run` davranışı AYNEN kalır)

| Bayrak | İşlev |
|---|---|
| `--from-chain CHAIN_ROOT` | Zincir kökü (ör. `artifacts/w9b_chain`): `artifacts/gen*_run` dizinleri **sayısal** sıralanır (`gen2_run` < `gen10_run`, sözlük sırası değil); `artifacts` alt dizini yoksa kök altındaki `genN_run` dizinleri denenir. `run_generations_report.json` ve `epoch_times.json` **zincir kökünden** okunur (`chain_root` ipucu ilk sırada; şampiyon, seçim/skor, süre etiketleri). `--from-run` ×N ile aynı birleştirme/render yolu (`build_from_runs`). Varsayılan çıktı `artifacts/preview_a9_real/`. Hatalı/boş zincir → çıkış kodu 2. |
| `--step N` | Seyreltme: `gen % N == 0` olan nesiller **+ ilk + son + rapor şampiyonu** (`champion.generation`); `--step 1` (varsayılan) hepsi. Nesil numarası `genN_run` dizin adından alınır. |
| `--compact` / `--no-compact` | Gömülü veri tekilleştirmesi (aşağıda). Bayrak verilmezse **60'tan fazla nesilde otomatik** açılır (`_AUTO_COMPACT_GENS = 60`); `--no-compact` zorla kapatır. |
| `--max-full-gens K` | Çapa seyreltmesi: ilk, son, şampiyon ve `selection.promotion == "promoted"` nesilleri + her `k = ceil(N / K)`'ıncı nesil (indeks 0, k, 2k, …) **tam**; diğerleri **hafif**. Çapalar K'ya dâhil değildir (tam sayısı K'yı çapa kadar aşabilir). `--compact`'ı örtük açar. |
| `--fast` | Yalnız SHA-256 bütünlük taramasını (`verify_hashes`) atlar. **Varsayılan doğrular** (bütünlük tercihi); `--fast` yalnız hız içindir ve çıktı raporunda `veri modu: … fast — SHA-256 bütünlük taraması atlandı` yazar. |

`--step`, `--compact`, `--max-full-gens`, `--fast` yalnız `--from-chain` ile
uygulanır: `--from-run` verilince bu bayraklar Türkçe uyarıyla yok sayılır
(`--from-run` davranışı ve çıktısı değişmez). `--from-run` ile `--from-chain`
birlikte verilemez (çıkış kodu 2).

**Kaynak etiketi:** 60 ve altı koşumda `--from-chain` üst bilgisi
`--from-run` ×N ile birebir aynıdır (`gen0_run + gen1_run + … (GERÇEK koşum —
N nesil birleşik)`) → `--compact` kapalıyken çıktı, damga ve iki yeni boş JSON
etiketi dışında **bayt-eşittir** (evo-data + şampiyon JSON'u bayt-aynı; 30
nesil w9b: 1.72 MB). 60'tan fazla koşumda üst bilgiye 500 dizin yolu dizilmez:
`CHAIN_ROOT (GERÇEK koşum — N nesil · zincir)`.

### Akışlı okuma (champion_flight.jsonl) — `_stream_real_series`

`collect_from_run` artık `champion_flight.jsonl`'un TAMAMINI `json.loads`
etmez; `_read_run_flight_series` → `_stream_real_series(path)`:

1. **Geçiş (sayım + sonda):** satırlar akışla okunur (belleğe tüm dosya
   alınmaz). Yalnız boşlukları atılmış hâli `{` ile başlayıp `}` ile biten
   satırlar aday (geçerli sözlük satırı) sayılır; ilk 50 aday şema sondası
   için parse edilir. Sözlük olamayacak satırlar eski okuyucudaki gibi ele
   alınır: geçerli tekil/liste JSON sessizce atlanır, bozuk JSON eski
   uyarıyla (`UYARI: dosya:satır satırı bozuk, atlandı (...)`) basılır.
2. **Geçiş (noktalar):** `stride = max(1, ceil(N / 600))`; yalnız
   `0, stride, 2·stride, …` indekslerindeki adaylar + son satır parse edilir
   (≈600 satır). Nokta kuralı eski `_extract_real_series` ile ortaktır
   (`_series_points` / `_series_payload`): `schema`, `points`, `meta`
   (`raw_rows`, `sample_rate_hz`, `fields`, `stride`) ve tüm yuvarlamalar
   **birebir aynıdır** — `tests/test_timelapse_build.py` eski
   `_read_jsonl_rows` + `_extract_real_series` ile eşitliği 3…1500 satır,
   boş/bozuk/sözlük-dışı satırlar ve CRLF dâhil kanıtlar; ayrıca `json.loads`
   çağrı sayacı 1500 satırda ≤ 552 parse olduğunu doğrular.
3. **Eşdeğerlik gerekçesi:** geçerli bir JSON nesnesi satırı tanım gereği `{`
   ile başlar, `}` ile biter; bu koşulu sağlamayan satır eski okuyucuda da
   sözlük satırı olamazdı. Aday satırlardan biri bozuksa (ilk 50 adayda veya
   seçilen indekste `json.loads` hatası) tüm dosya **eski yolla**
   (`_read_jsonl_rows` + `_extract_real_series`) okunur — sonuç ve uyarılar o
   durumda da birebirdir. (Yalnız ilk 50 adayın dışında kalıp seçilmeyen bozuk
   bir `{...}` satırı sayımı bir fazla yapabilir; üretilen telemetride
   görülmez, böyle bir dosyada tam okuma eski yoldur.)

**Bütünlük tercihi:** varsayılan `PlayerBuilder(verify_integrity=True)`
her paketin SHA-256'sını `verify_hashes` ile yeniden hesaplar; bozuk paket
Türkçe uyarıyla atlanır. `--fast` (`verify_integrity=False`) **yalnız** bu
taramayı atlar (manifest doğrulaması ve okuma kuralları aynı kalır; bozuk
paket o zaman atlanmaz). `verify_hashes` `champion_flight.jsonl`'u bayt-birebir
özet için tamamen okur (~26 ms / 17 MB) — 500 nesilde ~13–15 s; akışlı
seyreltme parse maliyetini ~6–7× düşürdüğü için varsayılan (doğrulamalı) mod
yine de eski toplu okumadan hızlıdır.

**Ölçümler (w9b_chain 30 nesil, bu makine):**

| İş | Süre |
|---|---|
| Eski toplu okuma (`_read_jsonl_rows` + `_extract_real_series`) | ~287–338 ms/nesil |
| Akışlı seyreltme (`_stream_real_series`) | ~45 ms/nesil (≈6–7×) |
| `verify_hashes` (varsayılan açık) | ~26 ms/nesil |
| Eski `--from-run` ×30 uçtan uca | 14.2 s |
| Yeni `--from-chain` (varsayılan: akışlı + doğrulamalı) | ~3.2–3.5 s (collect ~2.3–2.5 s + render ~0.9 s) |
| Yeni `--from-chain --fast` | ~1.5–1.7 s |
| Sentetik 500 nesil (260 KB uçuş dosyası), `--compact --max-full-gens 24` | collect 7.5 s (`--fast` 6.4 s) + render 1.2–2 s ≈ 8–9.5 s |

Gerçek 17 MB'lık 500 nesil için tahmin: collect ≈ 40 s (akışlı 22.5 s +
doğrulama 13 s; `--fast` ≈ 24 s) + render ≈ 10–15 s → **≈ 40–55 s** (eski tam
parse + doğrulama + render ≈ 3 dk). 500 nesil ilk soğuk okumada disk/hız
sınırına takılabilir; ölçümler sıcak önbellek değerleridir.

### `--compact`: `surf_ref` + `EVO_SURFS`, `flight_ref` + `EVO_FLIGHTS`

`--compact` açıkken (veya 60+ nesilde otomatik):

* **Yüzeyler:** `derive_surface(mesh)` çıktısı içerik özetiyle tekilleştirilir;
  aynı yüzey `#evo-surfs` sözlüğünde tek kez (`s0`, `s1`, …) durur, nesil
  girdisi `surf` yerine `surf_ref` taşır. `entry["mesh"]` tam nesilde aynen
  kalır (mesh JSON'u değişmez); `--compact` kapalıyken `entry["surf"]` satır
  içi gömülür ve mevcut pinler (`entry["mesh"] == mesh`,
  `set(surf) == {"v", "q", "t"}`, `surf == derive_surface(mesh)`) korunur.
* **Demo uçuş eğrileri:** `flight_rows` içerik özetiyle tekilleştirilir; 30
  nesilde 3 benzersiz demo eğri `#evo-flights` sözlüğünde bir kez (`f0`, `f1`,
  `f2`) durur, nesiller `flight_ref` taşır. Kapalıyken her nesilde satır içi
  `flight` vardır (eski davranış).
* **JS çözümü:** `surfOf(g)` = `g.surf || EVO_SURFS[g.surf_ref]` (panel 1 3B
  sahnesi + şampiyon tuvali), `flightOf(g)` = `g.flight` yoksa
  `EVO_FLIGHTS[g.flight_ref]` (panel 3 gerçek/legacy çizimleri). Etiketler
  yoksa (eski HTML) sözlükler `{}` kalır, satır içi veri kullanılır.
* **Şampiyon:** nesli listedeyse `gen` girdisindeki `surf_ref` çözülür; kısmi
  köklerde (şampiyon nesli verilen kökler arasında değilse) gömülen yüzey
  `CHAMP.surf` yerine `CHAMP.surf_ref` + `EVO_SURFS` olur; 3B bilgi satırı
  `CHAMP.definition` (genom) üzerinden türetilir.
* **`--max-full-gens K` hafif nesli:** `surf_ref` + `flight_ref` + `metrics` +
  seyreltik uçuş noktaları (`real.points` en fazla 48 nokta; ilk/son korunur;
  `meta.light = true`, `meta.stride` etkin adım) + tel kafes **özeti**
  (`mesh`: yalnız `points`/`edges`/`meta`/varsa `morph_genes`; kopya
  `nodes`/`segments`/`provenance`/`wing` yok) + `genome`/`autopilot`/
  `selection`/`outcomes`/`wall_s`/`actions` alanları (5–8. paneller ve panel 1
  bilgi satırı hafif nesilde de dolu kalır; JS `meshInfoSource` genomdan
  beslenir). Tam nesil her şeyi aynen taşır.

### Boyut ölçümleri ve 500 nesil hedefi (≤ ~8 MB)

| Senaryo | Boyut | Not |
|---|---|---|
| w9b 30 nesil, `--from-chain` (compact kapalı) | **1.72 MB** | eski `--from-run` ×30 ile evo-data/şampiyon bayt-eşit |
| w9b 30 nesil, `--compact` | **1.02 MB** | evo-surfs 9 yüzey (0.22 MB), evo-flights 3 eğri (17 KB) |
| w9b 30 nesil, `--compact --max-full-gens 6` | **0.64 MB** | 8 tam / 22 hafif |
| w9b 30 nesil, `--compact --max-full-gens 24 --fast` | **0.78 MB** | 14 hafif (30'da k=5) |
| w9b 30 nesil, `--step 5` | **0.55 MB** | 8 nesil (0,2,5,10,15,20,25,29) |
| Sentetik 500 nesil, `--compact --max-full-gens 24` | **4.17 MB** | evo-data 2.50 MB + evo-surfs 60 yüzey 1.46 MB; 44 tam / 456 hafif |
| Sentetik 500 nesil, `--step 5 --compact --max-full-gens 24` | **1.13 MB** | 101 nesil, 13 benzersiz yüzey |

500 nesilde boyutu belirleyen üç kalem: benzersiz yüzey sayısı (× ≈24 KB),
tam nesil sayısı (çapa + K; × ≈22 KB) ve hafif nesil (× ≈3.6 KB). W9b
rejiminde (≈17–30 promosyon) 40–100 benzersiz yüzey beklenir → `--compact
--max-full-gens 24` ile ≈ 3.5–5.5 MB; 8 MB hedefi tutulur. Yalnız `--compact`
(çapa seyreltmesi yok) 500 nesilde ≈ 11–13 MB olur; yalnız `--step 5` ≈ 8–9 MB.
Önerilen 500 komutu:
`python -m timelapse.build --from-chain artifacts/w500_chain --compact --max-full-gens 24 --fast --out artifacts/preview_w500`.

### Kullanım (yeni bayraklar)

```bash
# zincirden tek komut (30 nesil w9b) — --from-run ×30 ile eşdeğer çıktı
python -m timelapse.build --from-chain artifacts/w9b_chain --out artifacts/preview_w9b

# 500 nesil: tekilleştirme + çapa seyreltmesi (≤ ~8 MB hedefi)
python -m timelapse.build --from-chain artifacts/w500_chain \
  --compact --max-full-gens 24 --fast --out artifacts/preview_w500

# seyreltme: her 5. nesil + şampiyon + ilk/son
python -m timelapse.build --from-chain artifacts/w500_chain \
  --step 5 --compact --max-full-gens 24 --out artifacts/preview_w500_step5

# yalnız compact / yalnız step / --no-compact zorla kapatma
python -m timelapse.build --from-chain artifacts/w9b_chain --compact --out artifacts/preview_w9b_compact
python -m timelapse.build --from-chain artifacts/w9b_chain --step 5 --out artifacts/preview_w9b_step5
python -m timelapse.build --from-chain artifacts/w500_chain --no-compact --out artifacts/preview_w500_full
```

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

API özeti: `PlayerBuilder(snapshots_root=Path("evolution_snapshots"),
verify_integrity=True)`; `collect() -> list[dict]`, `build(out_path: Path) ->
Path` (payload boşsa `ValueError`); gerçek koşum için
`collect_from_run(run_dir, *, chain_root=None) -> list[dict]` ve
`build_from_run(run_dir, out_path, *, chain_root=None, compact=None,
max_full_gens=None) -> tuple[Path, list[dict]]`; çoklu kök için
`collect_from_runs([run_dir, ...], *, chain_root=None) -> list[dict]` ve
`build_from_runs([run_dir, ...], out_path, *, chain_root=None, compact=None,
max_full_gens=None) -> tuple[Path, list[dict]]`; `_render_and_write(payloads,
out_path, source_label, *, compact=None, max_full_gens=None) -> Path`.
W10 ölçek yardımcıları: `_discover_chain_runs(chain_root)`,
`_thin_chain_runs(runs, step, champion_gen)`, `_stream_real_series(path) ->
(real | None, satır sayısı)`, `_full_generation_indexes(payloads,
max_full_gens, champion_gen)`.

W10'dan itibaren `collect_from_run`/`collect_from_runs` payload'larına
`champion` (rapor şampiyonu; rapor yoksa `estimated: True` tahmini sözlük;
ölçüm yoksa `None`) ve 5–8. paneller için `genome`, `autopilot`, `actions`,
`blocks_added`, `profile_changes`, `selection`, `outcomes` alanları eklenir.
`_render_and_write` bunları `evo-data` girdilerine + `#evo-champion` bloğuna
gömer. Testler: `tests/test_timelapse_champion.py` (şampiyon, hız seçici,
8 panel/4×2 grid, fallback'ler); mevcut `tests/test_timelapse_build.py` ve
`tests/test_timelapse_mesh3d.py` korunur.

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
